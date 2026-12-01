import asyncio
from contextlib import contextmanager
from dataclasses import replace
import fcntl
import json
from pathlib import Path
import re
import subprocess
import sys
import time

import httpx

from . import clients, schools


@contextmanager
def profile_lock(config):
    with (config.state / 'service.lock').open('a') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError('The monitor or login already owns this state. Use the open_login MCP '
                             'tool to sign in to a running monitor.') from None
        yield


def choose(prompt, options, multiple=False):
    for index, label in enumerate(options, 1):
        print(f'  {index}. {label}')
    while True:
        value = input(prompt).strip().lower()
        if multiple and not value:
            return []
        if multiple and value == 'all':
            return list(range(len(options)))
        try:
            indices = list(dict.fromkeys(int(part) - 1 for part in value.split(',')))
            if (multiple or len(indices) == 1) and all(0 <= index < len(options) for index in indices):
                return indices
        except ValueError:
            pass
        print('Choose a listed number.' if not multiple else 'Choose listed numbers separated by commas, or all.')


def set_school(config, value, *, noninteractive=False):
    selected = schools.resolve(value)
    if isinstance(selected, list):
        labels = [f'{school.name} ({school.base_url})' for school in selected]
        if noninteractive or not sys.stdin.isatty():
            instruction = ('Rerun setup with --school set to one of these URLs' if noninteractive
                           else 'Run courselink school with one of these URLs')
            raise ValueError(f'Multiple schools matched. {instruction}:\n'
                             + '\n'.join(labels))
        index, = choose('Choose a school by number: ', labels)
        selected = schools.verify(selected[index])
    if selected.base_url != config.base_url:
        with profile_lock(config):
            if config.courses or (config.state / 'catalog.sqlite3').exists():
                raise ValueError('This state already has a course catalog or selections. Use a new '
                                 'COURSELINK_STATE_DIR (and a separate port if both monitors run) for another school.')
            config.update_school(selected.base_url, selected.name)
    elif selected.name != config.school_name:
        config.update_school(selected.base_url, selected.name)


def install_chromium():
    from playwright.sync_api import sync_playwright

    with sync_playwright() as playwright:
        installed = Path(playwright.chromium.executable_path).is_file()
    if not installed:
        subprocess.run([sys.executable, '-m', 'playwright', 'install', 'chromium'], check=True,
                       stdin=subprocess.DEVNULL)


def connect_clients(state, selected, dry_run=False):
    entry = clients.mcp_entry(state)
    seen = set()
    for client in selected:
        path = clients.config_path(client)
        if dry_run:
            print(f'{client}: {path}')
        elif path.resolve() not in seen:
            path, backup = clients.connect(client, entry)
            print(f'Connected {client}: {path}')
            if backup:
                print(f'Backup: {backup}')
            seen.add(path)
    if dry_run:
        print(json.dumps({'mcpServers': {'courselink': entry}}, indent=2))
    elif selected:
        print('Reload the client and verify that its CourseLink tools are visible.')


def _operation(client, method, operation, **kwargs):
    response = client.request(method, '/api/' + operation, **kwargs)
    response.raise_for_status()
    return response.json()


def _wait(check, timeout, error):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = check()
        if value:
            return value
        time.sleep(2)
    raise TimeoutError(error)


def _login_running(client, config):
    if config.headless:
        raise ValueError('This monitor is headless. Use the remote sign-in workflow in docs/setup.md.')

    def ready():
        status = _operation(client, 'GET', 'status')['session']
        if status['state'] == 'connection_error':
            raise ValueError(status.get('message') or 'Browser connection failed.')
        return status if status['state'] != 'starting' else None

    if _wait(ready, 90, 'Browser did not start. Check the monitor status and service.log.')['state'] == 'authenticated':
        return
    _operation(client, 'POST', 'login', json={})
    print(f'Sign in to {config.school_label} in the separate Chromium window and complete MFA.', flush=True)
    _wait(lambda: (ready() or {}).get('state') == 'authenticated', 900,
          'Sign-in was not verified. Complete MFA and rerun setup.')


def _discover_courses(client, *, require_current=False):
    previous = _operation(client, 'GET', 'status').get('last_scan') or {}
    _operation(client, 'POST', 'scan', json={'force_refresh': True})

    def finished():
        status = _operation(client, 'GET', 'status')
        if status['session']['state'] != 'authenticated':
            raise ValueError('Sign-in is no longer authenticated. Sign in and rerun setup.')
        report = status.get('last_scan') or {}
        return report if report.get('finished_at') and report.get('started_at') != previous.get('started_at') else None

    report = _wait(finished, 1800, 'No scan finished. Run courselink status to check progress.')
    errors = report.get('errors', [])
    if errors:
        print('Scan reported incomplete coverage:', file=sys.stderr)
        for error in errors:
            print(f'  {error["section"]}: {error["message"]}', file=sys.stderr)
        if 'enrollment' not in report.get('phases', {}) or any(
            error['section'] in ('scan', 'session') for error in errors
        ):
            raise ValueError('Course discovery did not finish. Run courselink status for details.')
    if require_current and 'enrolled_course_ids' not in report:
        raise ValueError('The running monitor cannot identify current enrollments. '
                         'Restart it with the updated CourseLink, then rerun setup.')
    courses = _operation(client, 'GET', 'courses')['courses']
    if 'enrolled_course_ids' not in report:
        return courses
    enrolled = set(report['enrolled_course_ids'])
    return [course for course in courses if course['id'] in enrolled]


def _course_mappings(config, selected):
    used = {folder.casefold() for folder in config.courses.values()}
    mappings = {}
    for course in selected:
        cid = str(course['id'])
        if cid in config.courses:
            continue
        slug = re.sub(r'[^a-z0-9]+', '-', (course.get('code') or course['name']).lower()).strip('-')
        base = slug or f'course-{cid}'
        folder = base
        suffix = 2
        while folder.casefold() in used:
            folder = f'{base}-{suffix}'
            suffix += 1
        mappings[cid] = folder
        used.add(folder.casefold())
    return mappings


def guided_setup(config, school=None, selected_clients=None, skip_login=False, *,
                 yes=False, course_mappings=None, all_current_courses=False):
    from .login import login
    from .runtime import ensure_service

    interactive = not yes and sys.stdin.isatty()
    if course_mappings:
        try:
            replace(config, courses={**config.courses, **course_mappings}).validate()
        except ValueError as exc:
            raise ValueError(f'Invalid --course selection: {exc}') from exc
    config.token()
    if school is None and interactive:
        school = input(f'School name or Brightspace URL [keep {config.school_label}]: ').strip() or None
    if school is not None:
        set_school(config, school, noninteractive=yes)
    print(f'School: {config.school_label} ({config.base_url})')
    install_chromium()
    with httpx.Client(base_url=f'http://127.0.0.1:{config.port}', timeout=10, trust_env=False,
                      headers={'Authorization': 'Bearer ' + config.token()}) as client:
        try:
            status = _operation(client, 'GET', 'status')
        except httpx.ConnectError:
            status = None
        if not skip_login:
            if status is None:
                if config.headless:
                    raise ValueError('This state is headless. Use the remote sign-in workflow in docs/setup.md.')
                with profile_lock(config):
                    asyncio.run(login())
            elif status['session']['state'] != 'authenticated':
                _login_running(client, config)
        ensure_service(config)
        if skip_login:
            print('Sign-in and course selection skipped. Run courselink setup again after signing in.')
        else:
            _wait(lambda: _operation(client, 'GET', 'status')['session']['state'] == 'authenticated', 120,
                  'Monitor did not verify the session. Run courselink status for details.')
            courses = _discover_courses(client, require_current=course_mappings is not None or all_current_courses)
            mappings = {}
            if course_mappings is not None:
                missing = sorted(course_mappings.keys() - {str(course['id']) for course in courses})
                if missing:
                    raise ValueError('Not currently enrolled in --course IDs: ' + ', '.join(missing))
                mappings = course_mappings
            elif all_current_courses:
                mappings = _course_mappings(config, courses)

            if not courses:
                print('No courses were discovered.')
            elif interactive and course_mappings is None and not all_current_courses:
                labels = [f'{course["name"]} ({course["id"]})'
                          + (' — already monitored' if str(course['id']) in config.courses else '')
                          for course in courses]
                indices = choose('Courses to monitor (comma-separated, all, or Enter to skip): ', labels, multiple=True)
                mappings = _course_mappings(config, [courses[i] for i in indices])
            elif course_mappings is None and not all_current_courses:
                for course in courses:
                    print(f'{course["id"]}: {course["name"]}')
                print('Use courselink configure --course ID=FOLDER to select courses.')
            if mappings:
                config.update_courses(mappings)
                _operation(client, 'POST', 'scan', json={'force_refresh': True})
                print('Course selections saved and a scan queued.')
    if selected_clients is None and (interactive or yes):
        detected = clients.detected_clients()
        if yes:
            selected_clients = detected
            if not detected:
                print('No MCP clients detected. Rerun with --client CLIENT or use courselink mcp-config.')
        elif detected:
            indices = choose('Detected clients (comma-separated, all, or Enter to skip): ', detected, multiple=True)
            selected_clients = [detected[i] for i in indices]
        else:
            print('No MCP clients detected. Register one later with courselink connect --client CLIENT.')
    connect_clients(config.state, selected_clients or [])
