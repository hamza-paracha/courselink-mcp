import json
import sys
import tomllib

import pytest

from brightside_mcp import clients


@pytest.fixture(autouse=True)
def private_home(tmp_path, monkeypatch):
    monkeypatch.setenv('HOME', str(tmp_path))
    monkeypatch.delenv('CODEX_HOME', raising=False)
    monkeypatch.setattr(clients.shutil, 'which', lambda name: None)


@pytest.mark.parametrize('client', ('claude-desktop', 'claude-code', 'gemini', 'cursor'))
@pytest.mark.parametrize('legacy', [False, True])
def test_json_connect_merges_and_backs_up(tmp_path, monkeypatch, client, legacy):
    path = clients.config_path(client)
    path.parent.mkdir(parents=True, exist_ok=True)
    servers = {'other': {'command': 'other'}}
    if legacy:
        servers['courselink'] = {'command': 'old'}
        monkeypatch.setattr(clients.shutil, 'which', lambda name: '/fake/claude')
        monkeypatch.setattr(clients.subprocess, 'run', lambda *a, **kw: pytest.fail('must migrate in place'))
    original = json.dumps({'theme': 'dark', 'mcpServers': servers}).encode() + b'\n'
    path.write_bytes(original)
    entry = clients.mcp_entry(tmp_path)
    saved, backup = clients.connect(client, entry)
    assert saved == path and backup.read_bytes() == original
    assert json.loads(path.read_text()) == {
        'theme': 'dark', 'mcpServers': {'other': {'command': 'other'}, 'brightside': entry}}
    assert clients.connect(client, entry) == (path, None)


def test_connect_new_json_and_keeps_venv_interpreter(tmp_path, monkeypatch):
    executable = tmp_path / 'tool-env' / 'python'
    executable.parent.mkdir()
    executable.symlink_to(sys.executable)
    monkeypatch.setattr(clients.sys, 'executable', str(executable))
    entry = clients.mcp_entry(tmp_path)
    path, backup = clients.connect('cursor', entry)
    assert backup is None
    assert json.loads(path.read_text())['mcpServers']['brightside']['command'] == str(executable)


def test_codex_toml_replaces_only_brightside_and_ignores_fake_multiline_header(tmp_path):
    path = clients.config_path('codex')
    assert path == clients.config_path('chatgpt')
    path.parent.mkdir()
    beginning = "notes = '''\n[mcp_servers.brightside]\ninside multiline\n'''\n"
    end = '[mcp_servers.other]\ncommand = "other"\n'
    original = (beginning + '\n[mcp_servers."brightside"]\ncommand = "old"\n'
                '[mcp_servers.brightside.env]\nOLD = "old"\n\n' + end)
    path.write_text(original)
    entry = clients.mcp_entry(tmp_path)
    _, backup = clients.connect('chatgpt', entry)
    assert backup.read_text() == original
    saved = path.read_text()
    assert beginning in saved and end in saved
    assert tomllib.loads(saved)['mcp_servers']['brightside'] == entry
    assert clients.connect('codex', entry) == (path, None)


@pytest.mark.parametrize('already_registered', [False, True])
def test_codex_toml_removes_legacy_registration(tmp_path, already_registered):
    path = clients.config_path('codex')
    path.parent.mkdir()
    entry = clients.mcp_entry(tmp_path)
    original = '[mcp_servers.other]\ncommand = "other"\n'
    if already_registered:
        original = clients._toml_config(original, entry)
    original += ('\n[mcp_servers."courselink"]\ncommand = "old"\n'
                 '[mcp_servers.courselink.env]\nOLD = "old"\n')
    path.write_text(original)
    _, backup = clients.connect('codex', entry)
    assert backup.read_text() == original
    assert tomllib.loads(path.read_text()) == {
        'mcp_servers': {'other': {'command': 'other'}, 'brightside': entry}}


@pytest.mark.parametrize(('client', 'original'), [('cursor', '{"mcpServers": []}'), ('codex', '[unclosed')])
def test_invalid_client_config_is_not_replaced(tmp_path, client, original):
    path = clients.config_path(client)
    path.parent.mkdir()
    path.write_text(original)
    with pytest.raises(ValueError):
        clients.connect(client, clients.mcp_entry(tmp_path))
    assert path.read_text() == original
    assert list(path.parent.iterdir()) == [path]
