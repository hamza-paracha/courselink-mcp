import base64
import hashlib
from pathlib import Path

import pytest

from brightside_mcp.computer import Computer
from brightside_mcp.config import Config


@pytest.fixture
def setup(tmp_path):
    config = Config(state=tmp_path, school=tmp_path / 'School', courses={'1': 'example-course'})
    item = {'id': '1:content:2', 'course_id': '1', 'kind': 'content'}
    data = b'lab instructions'
    version = {'id': 7, 'sha256': hashlib.sha256(data).hexdigest(), 'size': len(data),
               'path': '/srv/downloads/example-course/Brightside Downloads/content/1_content_2/lab.pdf'}

    async def call(operation, args):
        assert operation == 'read_file'
        return {'base64': base64.b64encode(data).decode(), 'offset': 0,
                'next_offset': len(data), 'eof': True}
    return Computer(config, call), item, version


@pytest.mark.parametrize('legacy', [False, True])
async def test_verified_local_download_reuses_bytes_and_preserves_edits(setup, legacy):
    computer, item, version = setup
    root = computer.config.school / 'example-course' / ('CourseLink Downloads' if legacy else 'Brightside Downloads')
    if legacy:
        root.mkdir(parents=True)
    first = await computer.save(item, version)
    path = Path(first['path'])
    assert path.read_bytes() == b'lab instructions'
    assert path.is_relative_to(root)
    assert not (await computer.save(item, version))['saved']
    path.write_text('my own work')
    second = await computer.save(item, version)
    assert second['saved'] and second['path'] != first['path']
    assert path.read_text() == 'my own work'


async def test_bad_transfer_not_published_and_partial_removed(setup):
    computer, item, version = setup
    with pytest.raises(ValueError, match='mismatch'):
        await computer.save(item, {**version, 'sha256': '0' * 64})
    assert not list(computer.config.school.rglob('*.partial'))
    assert not list(computer.config.school.rglob('*.pdf'))
    retry = await computer.save(item, version)
    assert Path(retry['path']).read_bytes() == b'lab instructions'


async def test_symlink_escape_rejected(setup, tmp_path):
    computer, item, version = setup
    school = computer.config.school
    school.mkdir()
    (school / 'example-course').symlink_to(tmp_path, target_is_directory=True)
    with pytest.raises(ValueError, match='symlink'):
        await computer.save(item, version)


async def test_sync_paginates_all_content_and_saves_metadata(setup):
    computer, item, version = setup
    original_call = computer.call
    item['download_path'] = '/content/lab.pdf'
    page = {'id': '1:content:3', 'course_id': '1', 'kind': 'content', 'description': 'Page instructions'}
    offsets = []

    async def call(operation, args):
        if operation == 'status':
            return {'session': {'state': 'authenticated'}, 'scanning': False,
                    'last_scan': {'complete': True}}
        if operation == 'items':
            assert args['compact'] is False
            offsets.append(args['offset'])
            return {'items': [item if args['offset'] == 0 else page], 'total': 2}
        if operation == 'versions':
            assert args == {'course_id': '1'}
            return {'versions': {item['id']: version}}
        return await original_call(operation, args)
    computer.call = call
    result = await computer.sync(refresh=False)
    assert result['complete'] and result['saved'] == 1
    assert offsets == [0, 1]
    assert 'Page instructions' in (computer.root('1') / 'catalog.json').read_text()


async def test_missing_cached_file_is_reported(setup):
    computer, item, version = setup
    item['download_path'] = '/content/lab.pdf'

    async def call(operation, args):
        if operation == 'status':
            return {'session': {'state': 'login_required'}, 'last_scan': {'complete': True}}
        if operation == 'items':
            return {'items': [item], 'total': 1}
        if operation == 'versions':
            return {'versions': {}}
    computer.call = call
    result = await computer.sync(refresh=False)
    assert not result['complete'] and len(result['errors']) == 2


async def test_remote_bridge_requires_own_connection_settings(monkeypatch):
    from brightside_mcp.computer import connect
    for variable in ('BRIGHTSIDE_REMOTE_HOST', 'BRIGHTSIDE_REMOTE_STATE_DIR', 'BRIGHTSIDE_REMOTE_EXECUTABLE'):
        monkeypatch.delenv(variable, raising=False)
    with pytest.raises(ValueError, match='BRIGHTSIDE_REMOTE_HOST'):
        async with connect():
            pytest.fail('A connection without explicit server settings must not be opened.')


@pytest.mark.parametrize('legacy', [False, True])
async def test_remote_bridge_quotes_paths_and_batches_across_server_versions(monkeypatch, legacy):
    from contextlib import asynccontextmanager
    import shlex
    from types import SimpleNamespace
    import brightside_mcp.computer as module
    captured = []
    calls = []
    monkeypatch.setenv('BRIGHTSIDE_REMOTE_HOST', 'example-host')
    monkeypatch.setenv('BRIGHTSIDE_REMOTE_STATE_DIR', '/srv/private state')
    monkeypatch.setenv('BRIGHTSIDE_REMOTE_EXECUTABLE', '/srv/my clone/.venv/bin/brightside')

    @asynccontextmanager
    async def fake_stdio(parameters):
        captured.append(parameters)
        yield None, None

    class FakeSession:
        def __init__(self, read, write):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

        async def initialize(self):
            pass

        async def list_tools(self):
            return SimpleNamespace(tools=[
                SimpleNamespace(name='courselink_status' if legacy else 'brightside_status', inputSchema={}),
                SimpleNamespace(name='list_items', inputSchema={'properties': {} if legacy else {'compact': {}}}),
                SimpleNamespace(name='list_file_versions',
                                inputSchema={'properties': {} if legacy else {'course_id': {}}}),
            ])

        async def call_tool(self, name, args):
            calls.append((name, args))
            return SimpleNamespace(isError=False, structuredContent={'ok': True})

    monkeypatch.setattr(module, 'stdio_client', fake_stdio)
    monkeypatch.setattr(module, 'ClientSession', FakeSession)
    async with module.connect() as call:
        await call('status', {})
        await call('items', {'course_id': '1', 'compact': False})
        await call('versions', {'course_id': '1'})
    assert calls == [
        ('courselink_status' if legacy else 'brightside_status', {}),
        ('list_items', {'course_id': '1'} if legacy else {'course_id': '1', 'compact': False}),
        ('latest_versions' if legacy else 'list_file_versions', {'course_id': '1'}),
    ]
    assert captured[0].args[-2] == 'example-host'
    assert shlex.split(captured[0].args[-1]) == [
        'env', 'BRIGHTSIDE_STATE_DIR=/srv/private state', 'COURSELINK_STATE_DIR=/srv/private state',
        '/srv/my clone/.venv/bin/brightside', 'stdio']


@pytest.mark.parametrize('scan_complete', [True, False])
async def test_fresh_sync_reuses_scan_downloads_and_reports_partial_coverage(setup, monkeypatch, scan_complete):
    computer, item, version = setup
    original_call = computer.call
    item['download_path'] = '/content/lab.pdf'
    calls = []
    scanned = False

    async def call(operation, args):
        nonlocal scanned
        calls.append(operation)
        if operation == 'status':
            return {'session': {'state': 'authenticated'}, 'scanning': False,
                    'last_scan': {'complete': scan_complete if scanned else True,
                                  'finished_at': 'new' if scanned else 'old'}}
        if operation == 'scan':
            scanned = True
            return {'queued': True}
        if operation == 'items':
            return {'items': [item], 'total': 1}
        if operation == 'versions':
            assert args == {'course_id': '1'}
            return {'versions': {item['id']: version}}
        return await original_call(operation, args)

    async def no_wait(seconds):
        pass

    monkeypatch.setattr('brightside_mcp.computer.asyncio.sleep', no_wait)
    computer.call = call
    result = await computer.sync()
    assert result['complete'] is scan_complete
    assert result['saved'] == 1
    assert calls.count('scan') == 1
    assert 'download' not in calls
    assert calls.count('versions') == 1
    assert len(result['errors']) == (0 if scan_complete else 1)
    # A subsequent sync also avoids transferring unchanged bytes to this computer.
    calls.clear()
    result = await computer.sync(refresh=False)
    assert result['unchanged'] == 1
    assert 'read_file' not in calls and 'download' not in calls


def test_registered_remote_tools_have_forwarding_operations():
    from brightside_mcp.computer import OPERATIONS
    from brightside_mcp.server import register_tools
    class Registry:
        def tool(self, **kwargs):
            def register(function):
                assert function.__name__ in OPERATIONS.values(), function.__name__
                return function
            return register
    register_tools(Registry(), None)


async def test_hash_manifest_survives_restart_and_invalidates_local_edits(setup, monkeypatch):
    computer, item, version = setup
    saved = await computer.save(item, version)
    path = Path(saved['path'])
    assert computer.local_hash(path) == version['sha256']
    other = Computer(computer.config, computer.call)
    original = hashlib.file_digest
    def forbidden(*args):
        pytest.fail('Unchanged file should reuse persistent hash')
    monkeypatch.setattr(hashlib, 'file_digest', forbidden)
    assert other.local_hash(path) == version['sha256']
    monkeypatch.setattr(hashlib, 'file_digest', original)
    path.write_bytes(b'changed contents')  # same size as original
    assert other.local_hash(path) != version['sha256']
