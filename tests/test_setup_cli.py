import json
from types import SimpleNamespace

import httpx
import pytest

from courselink_mcp import cli, runtime, schools, setup
from courselink_mcp.config import Config


@pytest.fixture
def private_state(tmp_path, monkeypatch):
    monkeypatch.setenv('HOME', str(tmp_path))
    monkeypatch.setenv('COURSELINK_STATE_DIR', str(tmp_path / 'private'))
    return tmp_path / 'private'


def run(monkeypatch, *args):
    monkeypatch.setattr(cli.sys, 'argv', ['courselink', *args])
    cli.main()


def test_school_cli_default_and_change(private_state, monkeypatch, capsys):
    run(monkeypatch, 'school')
    assert capsys.readouterr().out == 'University of Guelph (https://courselink.uoguelph.ca)\n'
    monkeypatch.setattr(schools, 'resolve', lambda value: schools.School(value, 'https://lms.example.edu'))
    run(monkeypatch, 'school', 'Example University')
    assert capsys.readouterr().out == 'Example University (https://lms.example.edu)\n'
    assert Config.load().school_name == 'Example University'
    assert Config.load().base_url == 'https://lms.example.edu'


def test_ambiguous_school_cli_noninteractive(private_state, monkeypatch, capsys):
    monkeypatch.setattr(setup.sys, 'stdin', SimpleNamespace(isatty=lambda: False))
    monkeypatch.setattr(schools, 'resolve', lambda value: [
        schools.School('Example One', 'https://one.example.edu'),
        schools.School('Example Two', 'https://two.example.edu'),
    ])
    with pytest.raises(SystemExit) as exc:
        run(monkeypatch, 'school', 'Example')
    output = capsys.readouterr().err
    assert exc.value.code == 1 and 'Multiple schools matched' in output
    assert 'https://one.example.edu' in output and 'https://two.example.edu' in output
    assert Config.load().school_name is None


def test_school_change_protects_existing_catalog(private_state, monkeypatch, capsys):
    config = Config.load()
    config.update_courses({'123': 'existing-course'})
    monkeypatch.setattr(schools, 'resolve', lambda value: schools.School(value, 'https://lms.example.edu'))
    with pytest.raises(SystemExit) as exc:
        run(monkeypatch, 'school', 'Example')
    assert exc.value.code == 1
    assert 'Use a new COURSELINK_STATE_DIR' in capsys.readouterr().err
    assert Config.load().courses == {'123': 'existing-course'}


def test_connect_preview_matches_mcp_config_and_writes_nothing(private_state, monkeypatch, capsys):
    run(monkeypatch, 'connect', '--client', 'gemini', '--client', 'cursor', '--print')
    first, second, output = capsys.readouterr().out.split('\n', 2)
    assert first.startswith('gemini: ') and second.startswith('cursor: ')
    assert not private_state.exists()
    assert not (private_state.parent / '.gemini').exists()
    assert not (private_state.parent / '.cursor').exists()
    run(monkeypatch, 'mcp-config')
    assert json.loads(output) == json.loads(capsys.readouterr().out)


def test_connect_rejects_unknown_client(monkeypatch, capsys):
    with pytest.raises(SystemExit) as exc:
        run(monkeypatch, 'connect', '--client', 'unknown')
    assert exc.value.code == 2 and 'invalid choice' in capsys.readouterr().err


def test_setup_parses_school_multiple_clients_and_skip_login(private_state, monkeypatch):
    def invoke(config, school, clients, skip_login, *, yes, course_mappings, all_current_courses):
        assert config.state == private_state
        assert school == 'Example' and clients == ['codex', 'gemini'] and skip_login
        assert not yes and course_mappings is None and not all_current_courses

    monkeypatch.setattr(setup, 'guided_setup', invoke)
    run(monkeypatch, 'setup', '--school', 'Example', '--client', 'codex', '--client', 'gemini', '--skip-login')


@pytest.mark.parametrize('args, error', [
    (['--all-current-courses'], '--yes requires --school'),
    (['--school', 'Example'], '--yes requires --course ID=FOLDER or --all-current-courses'),
    (['--school', 'Example', '--skip-login', '--course', '123=example'], '--skip-login cannot be combined'),
    (['--school', 'Example', '--all-current-courses', '--course', '123=example'], 'not allowed with argument'),
    (['--school', 'Example', '--course', '123'], '--course must be ID=FOLDER'),
])
def test_setup_yes_rejects_invalid_options_before_loading_state(private_state, monkeypatch, capsys, args, error):
    with pytest.raises(SystemExit) as exc:
        run(monkeypatch, 'setup', '--yes', *args)
    assert exc.value.code == 2
    assert error in capsys.readouterr().err
    assert not private_state.exists()


def test_setup_yes_lists_ambiguous_school_urls_without_prompting(private_state, monkeypatch, capsys):
    monkeypatch.setattr(setup.sys, 'stdin', SimpleNamespace(isatty=lambda: True))
    monkeypatch.setattr('builtins.input', lambda _: pytest.fail('Unexpected prompt'))
    monkeypatch.setattr(schools, 'resolve', lambda _: [
        schools.School('Example One', 'https://one.example.edu'),
        schools.School('Example Two', 'https://two.example.edu'),
    ])
    with pytest.raises(SystemExit) as exc:
        run(monkeypatch, 'setup', '--yes', '--school', 'Example', '--skip-login')
    assert exc.value.code == 1
    error = capsys.readouterr().err
    assert '--school' in error and 'https://one.example.edu' in error and 'https://two.example.edu' in error


@pytest.mark.parametrize('flags, enrolled, expected', [
    (['--all-current-courses'], ['123', '321'], {'123': 'exam-1000', '321': 'exam-1000-2'}),
    (['--all-current-courses'], [], {}),
    (['--course', '123=first', '--course', '321=second', '--client', 'cursor'], ['123', '321'],
     {'123': 'first', '321': 'second'}),
    (['--course', '456=dropped'], ['123'], None),
    (['--skip-login'], [], {}),
])
def test_setup_yes_selects_courses_and_clients_without_prompting(
        private_state, monkeypatch, capsys, flags, enrolled, expected):
    seen = []
    authenticated = False
    scans = 0
    courses = [{'id': cid, 'name': name, 'code': 'EXAM 1000'} for cid, name in
               [('123', 'Example Course'), ('321', 'Other Course'), ('456', 'Dropped Course')]]

    def handler(request):
        nonlocal authenticated, scans
        operation = request.url.path.removeprefix('/api/')
        seen.append(operation)
        if operation == 'status':
            return httpx.Response(200, json={'session': {'state': 'authenticated' if authenticated else
                                  'login_required'}, 'last_scan': {'started_at': scans, 'finished_at': 'complete',
                                  'enrolled_course_ids': enrolled}})
        if operation == 'login':
            authenticated = True
        if operation == 'scan':
            scans += 1
        if operation == 'courses':
            return httpx.Response(200, json={'courses': courses})
        return httpx.Response(200, json={})

    real_client = httpx.Client
    monkeypatch.setattr(setup.httpx, 'Client',
                        lambda **kwargs: real_client(transport=httpx.MockTransport(handler), **kwargs))
    monkeypatch.setattr(setup, 'install_chromium', lambda: seen.append('install'))
    monkeypatch.setattr(runtime, 'ensure_service', lambda _: seen.append('start'))
    monkeypatch.setattr(schools, 'resolve', lambda name: schools.School(name, 'https://lms.example.edu'))
    monkeypatch.setattr(setup.clients, 'detected_clients', lambda: ['codex', 'gemini'])
    monkeypatch.setattr(setup, 'connect_clients', lambda state, selected: seen.append((state, selected)))
    monkeypatch.setattr(setup.sys, 'stdin', SimpleNamespace(isatty=lambda: True))
    monkeypatch.setattr('builtins.input', lambda _: pytest.fail('Unexpected prompt'))

    args = ['setup', '--yes', '--school', 'Example', *flags]
    if expected is None:
        with pytest.raises(SystemExit) as exc:
            run(monkeypatch, *args)
        assert exc.value.code == 1 and 'Not currently enrolled in --course IDs: 456' in capsys.readouterr().err
        assert Config.load().courses == {} and scans == 1 and isinstance(seen[-1], str)
        return
    run(monkeypatch, *args)
    assert Config.load().courses == expected
    assert seen[-1] == (private_state, ['cursor'] if '--client' in flags else ['codex', 'gemini'])
    if '--skip-login' in flags:
        assert scans == 0 and 'login' not in seen
    else:
        assert 'Sign in to Example in the separate Chromium window and complete MFA.' in capsys.readouterr().out
        assert scans == (2 if expected else 1)


@pytest.mark.parametrize('command, payload', [
    ('status', {'session': {'state': 'authenticated'}, 'last_scan': None}),
    ('courses', {'courses': [{'id': '123'}]}),
])
def test_monitor_cli_json_flag_preserves_response(private_state, monkeypatch, capsys, command, payload):
    def handler(request):
        assert request.method == 'POST' and request.url.path == '/api/' + command
        return httpx.Response(200, json=payload)

    real_client = httpx.Client
    monkeypatch.setattr(httpx, 'Client',
                        lambda **kwargs: real_client(transport=httpx.MockTransport(handler), **kwargs))
    run(monkeypatch, command)
    default = capsys.readouterr().out
    run(monkeypatch, command, '--json')
    assert capsys.readouterr().out == default and json.loads(default) == payload


@pytest.mark.parametrize('courses', [[], [{'id': '123', 'name': 'Example Course', 'code': 'EXAM 1000'}]])
def test_setup_reuses_authenticated_service_and_discovers_courses(private_state, monkeypatch, capsys, courses):
    config = Config.load()
    scan_requests = []
    install_requests = []

    def handler(request):
        if request.url.path == '/api/status':
            return httpx.Response(200, json={'session': {'state': 'authenticated'}, 'last_scan': {
                'started_at': len(scan_requests), 'finished_at': 'complete',
                'enrolled_course_ids': [course['id'] for course in courses]}})
        if request.url.path == '/api/scan':
            scan_requests.append(json.loads(request.content))
            return httpx.Response(200, json={'queued': True})
        assert request.url.path == '/api/courses'
        return httpx.Response(200, json={'courses': [
            *courses, {'id': '456', 'name': 'Dropped Course', 'code': 'OLD 1000'},
        ]})

    real_client = httpx.Client
    monkeypatch.setattr(setup.httpx, 'Client',
                        lambda **kwargs: real_client(transport=httpx.MockTransport(handler), **kwargs))
    monkeypatch.setattr(setup, 'install_chromium', lambda: install_requests.append('chromium'))
    monkeypatch.setattr(runtime, 'ensure_service', lambda current: config is current)
    monkeypatch.setattr(setup.sys, 'stdin', SimpleNamespace(isatty=lambda: True))
    monkeypatch.setattr('builtins.input', lambda prompt: '' if prompt.startswith('School name') else 'all')
    setup.guided_setup(config, selected_clients=[])
    assert install_requests == ['chromium']
    output = capsys.readouterr().out
    assert 'Dropped Course' not in output
    if courses:
        assert Config.load().courses == {'123': 'exam-1000'}
        assert len(scan_requests) == 2
    else:
        assert 'No courses were discovered.' in output
        assert len(scan_requests) == 1


def test_course_discovery_supports_a_running_pre_upgrade_monitor():
    courses = [{'id': '123', 'name': 'Example Course'}]
    queued = False

    def handler(request):
        nonlocal queued
        if request.url.path == '/api/status':
            return httpx.Response(200, json={'session': {'state': 'authenticated'}, 'last_scan': {
                'started_at': 'new' if queued else 'old', 'finished_at': 'complete'}})
        if request.url.path == '/api/scan':
            assert request.method == 'POST'
            queued = True
            return httpx.Response(200, json={'queued': True})
        assert request.url.path == '/api/courses'
        return httpx.Response(200, json={'courses': courses})

    with httpx.Client(base_url='http://127.0.0.1', transport=httpx.MockTransport(handler)) as client:
        assert setup._discover_courses(client) == courses
        queued = False
        with pytest.raises(ValueError, match='cannot identify current enrollments'):
            setup._discover_courses(client, require_current=True)
