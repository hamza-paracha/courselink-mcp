import argparse
import json
import logging
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from . import clients
from .config import Config, state_dir


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description='CourseLink monitor and MCP server')
    sub = parser.add_subparsers(dest='command', required=True)
    sub.add_parser('serve', help='Run the monitor, authenticated REST API and HTTP MCP server')
    bridge = sub.add_parser('stdio', help='MCP stdio bridge to the monitor')
    bridge.add_argument('--start-service', action='store_true', help='Start the local monitor if needed')
    sub.add_parser('start', help='Start the local monitor in the background if needed')
    courses = sub.add_parser('courses', help='List discovered courses and IDs')
    courses.add_argument('--json', action='store_true', help='Print JSON (the default)')
    grades = sub.add_parser('grades', help='Read grades through the running service; never starts it')
    grades.add_argument('--course', default=None, help='Monitored course ID or folder abbreviation')
    grades.add_argument('--json', action='store_true', help='Print the complete structured result')
    grades.add_argument('--refresh', action='store_true', help='Bypass the grades cache using the existing session')
    configure = sub.add_parser('configure', help='Add course mappings without editing JSON')
    configure.add_argument('--course', action='append', required=True, metavar='ID=FOLDER')
    sub.add_parser('mcp-config', help='Print a ready-to-use private MCP client entry')
    sub.add_parser('computer-stdio', help='Local MCP bridge with downloads into local course folders')
    sync = sub.add_parser('sync', help='Sync remote files and course metadata onto this computer')
    sync.add_argument('--course', default=None)
    sub.add_parser('sync-results', help='Download completed cloud ZIPs while this computer is online')
    sub.add_parser('login', help='Sign in once before starting the service')
    status = sub.add_parser('status', help='Read service health')
    status.add_argument('--json', action='store_true', help='Print JSON (the default)')
    check = sub.add_parser('check', help='Queue a fresh scan')
    check.add_argument('--verify-files', action='store_true', help='Recheck every downloadable file, including unchanged metadata')
    fetch = sub.add_parser('fetch', help='Download an item from the server to this machine')
    fetch.add_argument('item_id')
    fetch.add_argument('--output', type=Path, required=True)
    sub.add_parser('init', help='Create config and protected server token')
    school = sub.add_parser('school', help='Show or select a Brightspace school')
    school.add_argument('school', nargs='?', metavar='NAME_OR_URL')
    connect = sub.add_parser('connect', help='Register the local monitor with an MCP client')
    connect.add_argument('--client', choices=clients.CLIENTS, action='append', required=True)
    connect.add_argument('--print', action='store_true', dest='dry_run', help='Show the entry without writing anything')
    setup = sub.add_parser('setup', help='Install the browser, sign in, choose courses, and connect MCP clients')
    setup.add_argument('--school', metavar='NAME_OR_URL')
    setup.add_argument('--client', choices=clients.CLIENTS, action='append')
    setup.add_argument('--skip-login', action='store_true', help='Skip sign-in and course selection')
    setup.add_argument('--yes', action='store_true', help='Never prompt in the terminal; browser sign-in is still required')
    selection = setup.add_mutually_exclusive_group()
    selection.add_argument('--course', action='append', metavar='ID=FOLDER', help='Select a course and folder (repeatable)')
    selection.add_argument('--all-current-courses', action='store_true', help='Select all current enrollments')
    args = parser.parse_args()
    mappings = None
    if args.command == 'setup':
        if args.yes and not (args.school or '').strip():
            setup.error('--yes requires --school NAME_OR_URL.')
        if args.skip_login and (args.course or args.all_current_courses):
            setup.error('--skip-login cannot be combined with --course or --all-current-courses.')
        if args.yes and not (args.skip_login or args.course or args.all_current_courses):
            setup.error('--yes requires --course ID=FOLDER or --all-current-courses (or --skip-login).')
        if args.course:
            try:
                mappings = dict(pair.split('=', 1) for pair in args.course)
            except ValueError:
                setup.error('--course must be ID=FOLDER.')
    if args.command == 'connect' and args.dry_run:
        from .setup import connect_clients
        connect_clients(state_dir(), args.client, dry_run=True)
        return
    config = Config.load()
    if args.command == 'school' and args.school is None:
        print(f'{config.school_label} ({config.base_url})')
        return
    if args.command in ('school', 'connect', 'setup'):
        import httpx
        from . import setup

        try:
            if args.command == 'school':
                setup.set_school(config, args.school)
                print(f'{config.school_label} ({config.base_url})')
            elif args.command == 'connect':
                setup.connect_clients(config.state, args.client)
            else:
                setup.guided_setup(config, args.school, args.client, args.skip_login, yes=args.yes,
                                   course_mappings=mappings, all_current_courses=args.all_current_courses)
        except (ValueError, RuntimeError, OSError, EOFError, subprocess.SubprocessError, httpx.HTTPError) as exc:
            parser.exit(1, f'{args.command}: {exc}\n')
        except KeyboardInterrupt:
            parser.exit(130, '\nCancelled. Any steps already saved still apply.\n')
        return
    if args.command == 'configure':
        try:
            mappings = dict(pair.split('=', 1) for pair in args.course)
            config.update_courses(mappings)
        except (ValueError, TypeError) as exc:
            parser.error(str(exc))
        print('Courses saved. The next scan will apply them; run courselink check to scan now.')
        return
    if args.command == 'mcp-config':
        entry = clients.mcp_entry(config.state)
        print(json.dumps({'mcpServers': {'courselink': entry}}, indent=2))
        return
    if args.command == 'start' or (args.command == 'stdio' and args.start_service):
        import httpx
        from .runtime import ensure_service
        try:
            ensure_service(config)
        except (ValueError, RuntimeError, TimeoutError, httpx.HTTPError) as exc:
            sys.exit('Monitor startup failed: ' + str(exc))
        if args.command == 'start':
            print('Monitor is running. Use courselink status to check login and scan progress.')
            return
    if args.command == 'computer-stdio':
        import asyncio
        from .computer import computer_stdio
        asyncio.run(computer_stdio(config))
        return
    if args.command in ('sync', 'sync-results'):
        import asyncio
        from .computer import sync_command, result_sync_command
        try:
            report = asyncio.run(result_sync_command(config) if args.command == 'sync-results'
                                 else sync_command(config, args.course))
            print(json.dumps(report, indent=2))
            if not report['complete']:
                sys.exit(1)
        except Exception as exc:
            print('Computer sync failed: ' + str(exc), file=sys.stderr)
            sys.exit(1)
        return
    if args.command == 'init':
        config.token()
        print('Configuration: ' + str(config.state / 'config.json'))
        return
    if args.command == 'stdio':
        from .server import stdio
        stdio(config)
        return
    if args.command in ('serve', 'login'):
        from .setup import profile_lock

        try:
            with profile_lock(config):
                if args.command == 'login':
                    import asyncio
                    from .login import login
                    asyncio.run(login())
                else:
                    import uvicorn
                    from .server import create_app
                    logging.basicConfig(level=logging.INFO)
                    config = Config.load()
                    uvicorn.run(create_app(config), host=os.environ.get('COURSELINK_BIND', '127.0.0.1'),
                                port=config.port, access_log=False)
        except ValueError as exc:
            sys.exit(str(exc))
        return
    import httpx

    base = os.environ.get('COURSELINK_SERVER_URL', f'http://127.0.0.1:{config.port}').rstrip('/')
    token = os.environ.get('COURSELINK_SERVER_TOKEN') or config.token()
    with httpx.Client(headers={'Authorization': 'Bearer ' + token}, timeout=180, trust_env=False) as client:
        if args.command == 'grades':
            params = {'refresh': str(args.refresh).lower()}
            if args.course is not None:
                params['course_id'] = args.course
            response = client.get(base + '/api/grades', params=params)
            response.raise_for_status()
            result = response.json()
            if args.json:
                print(json.dumps(result, indent=2))
            else:
                for course in result['courses']:
                    print(f"{course['folder']} ({course['course_id']}) — checked {course['checked_at'] or 'never'}")
                    for item in course['items']:
                        print(f"  {item['name']}: {item['display'] or 'unreleased/unknown'} "
                              f"(points {item['points_earned']}/{item['points_max']}; "
                              f"weight {item['weight_achieved']}/{item['weight_max']})")
                    final = course['final_calculated_grade']
                    print('  Final calculated grade: ' + (final['display'] or str(final['percent']) if final else 'unreleased/unknown'))
                    for error in course['coverage']['errors']:
                        print(f"  Coverage: {error['section']}: {error['message']}")
                    for warning in course['coverage']['warnings']:
                        print('  Coverage: ' + warning)
            if not result['coverage']['complete']:
                sys.exit(1)
        elif args.command in ('status', 'check', 'courses'):
            operation = {'status': 'status', 'check': 'scan', 'courses': 'courses'}[args.command]
            arguments = {'verify_files': args.verify_files, 'force_refresh': True} if args.command == 'check' else {}
            response = client.post(base + '/api/' + operation, json=arguments)
            response.raise_for_status()
            print(json.dumps(response.json(), indent=2))
        else:
            response = client.post(base + '/api/download', json={'item_id': args.item_id})
            response.raise_for_status()
            version = response.json()['version']
            if args.output.exists():
                sys.exit('Output already exists; choose a new filename to preserve it.')
            with client.stream('GET', base + f'/api/files/{version["id"]}') as download:
                download.raise_for_status()
                import hashlib
                digest = hashlib.sha256()
                temporary = None
                try:
                    with tempfile.NamedTemporaryFile(dir=args.output.parent, prefix=args.output.name + '.', suffix='.partial', delete=False) as handle:
                        temporary = Path(handle.name)
                        for chunk in download.iter_bytes():
                            digest.update(chunk)
                            handle.write(chunk)
                    if digest.hexdigest() != version['sha256']:
                        raise ValueError('Downloaded file hash did not match.')
                    os.link(temporary, args.output)
                finally:
                    if temporary and temporary.exists():
                        temporary.unlink()
            print(str(args.output.resolve()))


if __name__ == '__main__':
    main()
