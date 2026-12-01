import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import tomllib


CLIENTS = ('claude-desktop', 'claude-code', 'codex', 'chatgpt', 'gemini', 'cursor')


def mcp_entry(state):
    return {'command': os.path.abspath(sys.executable),
            'args': ['-m', 'brightside_mcp.cli', 'stdio', '--start-service'],
            'env': {'BRIGHTSIDE_STATE_DIR': str(state.resolve())}}


def config_path(client):
    home = Path.home()
    if client == 'claude-desktop':
        support = home / ('Library/Application Support' if sys.platform == 'darwin' else '.config')
        return support / 'Claude/claude_desktop_config.json'
    if client in ('codex', 'chatgpt'):
        return Path(os.environ.get('CODEX_HOME', home / '.codex')).expanduser() / 'config.toml'
    return home / {'claude-code': '.claude.json', 'gemini': '.gemini/settings.json',
                   'cursor': '.cursor/mcp.json'}[client]


def detected_clients():
    binaries = {'claude-code': 'claude', 'codex': 'codex', 'gemini': 'gemini', 'cursor': 'cursor'}
    apps = {'claude-desktop': ('Claude.app',), 'chatgpt': ('ChatGPT.app', 'Codex.app'),
            'cursor': ('Cursor.app',)}
    app_dirs = (Path('/Applications'), Path.home() / 'Applications') if sys.platform == 'darwin' else ()
    found = []
    for client in CLIENTS:
        if client == 'chatgpt':
            installed = any((directory / name).exists() for directory in app_dirs for name in apps[client])
        else:
            binary = binaries.get(client)
            installed = (config_path(client).exists() or (binary and shutil.which(binary))
                         or any((d / name).exists() for d in app_dirs for name in apps.get(client, ())))
        if installed and not (client == 'chatgpt' and 'codex' in found):
            found.append(client)
    return found


def _json_config(original, entry):
    data = json.loads(original) if original.strip() else {}
    if not isinstance(data, dict) or not isinstance(data.get('mcpServers', {}), dict):
        raise ValueError('Client config and mcpServers must both be JSON objects.')
    servers = data.setdefault('mcpServers', {})
    present = 'brightside' in servers or 'courselink' in servers
    servers.pop('courselink', None)
    servers['brightside'] = entry
    return json.dumps(data, indent=2, ensure_ascii=False) + '\n', present


def _toml_string(value):
    return json.dumps(value, ensure_ascii=False).replace(chr(127), '\\u007f')


def _toml_config(original, entry):
    data = tomllib.loads(original)
    servers = data.get('mcp_servers', {})
    if not isinstance(servers, dict):
        raise ValueError('mcp_servers must be a TOML table.')
    if servers.get('brightside') == entry and 'courselink' not in servers:
        return original
    body = ('[mcp_servers.brightside]\n'
            f'command = {_toml_string(entry["command"])}\n'
            'args = [' + ', '.join(map(_toml_string, entry['args'])) + ']\n'
            '\n[mcp_servers.brightside.env]\n'
            + ''.join(f'{key} = {_toml_string(value)}\n' for key, value in entry['env'].items()))
    if not {'brightside', 'courselink'}.intersection(servers):
        updated = original + ('\n\n' if original else '') + body
    else:
        lines = original.splitlines(keepends=True)
        sections = []
        for index, line in enumerate(lines):
            if not line.lstrip().startswith('['):
                continue
            try:
                header = tomllib.loads(line + '\n__brightside_marker__ = true')
                tomllib.loads(''.join(lines[:index]))
            except tomllib.TOMLDecodeError:
                continue
            table = header.get('mcp_servers')
            target = isinstance(table, dict) and bool({'brightside', 'courselink'}.intersection(table))
            sections.append((index, target))
        kept = lines[:sections[0][0]] if sections else lines
        for (start, target), (end, _) in zip(sections, sections[1:] + [(len(lines), False)]):
            if not target:
                kept.extend(lines[start:end])
        updated = ''.join(kept) + ('\n\n' if kept else '') + body
    servers.pop('courselink', None)
    data.setdefault('mcp_servers', {})['brightside'] = entry
    if tomllib.loads(updated) != data:
        raise ValueError('Could not replace only the Brightside TOML table; use a dedicated '
                         '[mcp_servers.brightside] section.')
    return updated


def _write_private(path, content):
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=path.name + '.', delete=False) as handle:
        temporary = Path(handle.name)
        try:
            handle.write(content.encode('utf-8'))
            handle.close()
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)


def connect(client, entry):
    path = config_path(client).resolve()
    exists = path.exists()
    original_bytes = path.read_bytes() if exists else b''
    original = original_bytes.decode('utf-8')
    if client in ('codex', 'chatgpt'):
        updated = _toml_config(original, entry)
        binary = None
    else:
        updated, present = _json_config(original, entry)
        binary = shutil.which('claude') if client == 'claude-code' and not present else None
    if updated == original:
        return path, None
    path.parent.mkdir(parents=True, exist_ok=True)
    backup = None
    if exists:
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix=path.name + '.backup-', delete=False) as handle:
            handle.write(original_bytes)
            backup = Path(handle.name)
    if binary:
        subprocess.run([binary, 'mcp', 'add-json', '--scope', 'user', 'brightside',
                        json.dumps(entry)], check=True, stdin=subprocess.DEVNULL)
    else:
        _write_private(path, updated)
    return path, backup
