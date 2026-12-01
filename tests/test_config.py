import json
import stat

import pytest

from brightside_mcp import config as config_module
from brightside_mcp.config import Config, download_dir, env_setting, state_dir


@pytest.fixture
def state_home(tmp_path, monkeypatch):
    monkeypatch.setenv('HOME', str(tmp_path))
    monkeypatch.delenv('BRIGHTSIDE_STATE_DIR', raising=False)
    monkeypatch.delenv('COURSELINK_STATE_DIR', raising=False)
    monkeypatch.delenv('XDG_DATA_HOME', raising=False)
    monkeypatch.setattr(config_module.sys, 'platform', 'linux')
    return tmp_path


def test_state_override_takes_precedence(state_home, monkeypatch):
    legacy = state_home / 'Library/Application Support/CourseLink MCP'
    legacy.mkdir(parents=True)
    monkeypatch.setenv('XDG_DATA_HOME', str(state_home / 'xdg'))
    monkeypatch.setenv('BRIGHTSIDE_STATE_DIR', '~/private-state')
    monkeypatch.setenv('COURSELINK_STATE_DIR', '~/other-state')
    assert state_dir() == state_home / 'private-state'


def test_legacy_state_override_still_works(state_home, monkeypatch):
    monkeypatch.setenv('COURSELINK_STATE_DIR', '~/private-state')
    assert state_dir() == state_home / 'private-state'


def test_macos_state_path_ignores_xdg_data_home(state_home, monkeypatch):
    monkeypatch.setattr(config_module.sys, 'platform', 'darwin')
    monkeypatch.setenv('XDG_DATA_HOME', str(state_home / 'xdg'))
    assert state_dir() == state_home / 'Library/Application Support/Brightside'


@pytest.mark.parametrize('platform, relative_path', [
    ('linux', 'Library/Application Support/CourseLink MCP'),
    ('darwin', 'Library/Application Support/CourseLink MCP'),
    ('darwin', '.local/share/courselink-mcp'),
    ('linux', '.local/share/courselink-mcp'),
    ('linux', 'xdg/courselink-mcp'),
])
def test_reuses_existing_legacy_state_without_moving_it(state_home, monkeypatch, platform, relative_path):
    monkeypatch.setattr(config_module.sys, 'platform', platform)
    legacy = state_home / relative_path
    legacy.mkdir(parents=True)
    (legacy / 'config.json').write_text(json.dumps({'school': str(legacy / 'downloads'),
                                                    'courses': {'123456': 'example-course'}}))
    xdg = state_home / 'xdg'
    monkeypatch.setenv('XDG_DATA_HOME', str(xdg))
    assert state_dir() == legacy
    assert Config.load().courses == {'123456': 'example-course'}
    assert not (xdg / 'brightside').exists()


@pytest.mark.parametrize('xdg', [None, '', 'relative/data', '~/.my-data', 'absolute'])
def test_linux_uses_absolute_xdg_data_home_or_the_default(state_home, monkeypatch, xdg):
    if xdg is not None:
        monkeypatch.setenv('XDG_DATA_HOME', str(state_home / xdg) if xdg == 'absolute' else xdg)
    expected = state_home / ('absolute' if xdg == 'absolute' else '.local/share')
    assert state_dir() == expected / 'brightside'


@pytest.mark.parametrize('name', ['BIND', 'SERVER_URL', 'SERVER_TOKEN', 'REMOTE_HOST',
                                 'REMOTE_STATE_DIR', 'REMOTE_EXECUTABLE'])
def test_environment_prefers_brightside_and_falls_back_to_courselink(monkeypatch, name):
    monkeypatch.delenv('BRIGHTSIDE_' + name, raising=False)
    monkeypatch.delenv('COURSELINK_' + name, raising=False)
    assert env_setting(name, 'default') == 'default'
    monkeypatch.setenv('COURSELINK_' + name, 'legacy')
    assert env_setting(name) == 'legacy'
    monkeypatch.setenv('BRIGHTSIDE_' + name, 'preferred')
    assert env_setting(name) == 'preferred'


def test_download_directory_prefers_existing_legacy_folder(tmp_path):
    assert download_dir(tmp_path) == tmp_path / 'Brightside Downloads'
    legacy = tmp_path / 'CourseLink Downloads'
    legacy.mkdir()
    assert download_dir(tmp_path) == legacy


def test_new_installation_has_no_courses_and_keeps_downloads_in_private_state(tmp_path, monkeypatch):
    state = tmp_path / 'private-state'
    monkeypatch.setenv('BRIGHTSIDE_STATE_DIR', str(state))
    config = Config.load()
    assert config.courses == {}
    assert config.school == state / 'downloads'
    assert stat.S_IMODE(state.stat().st_mode) == 0o700
    assert stat.S_IMODE((state / 'config.json').stat().st_mode) == 0o600
    token = config.token()
    assert len(token) >= 32
    assert config.token() == token
    assert stat.S_IMODE((state / 'server-token').stat().st_mode) == 0o600


def test_existing_user_configuration_survives_upgrade(tmp_path, monkeypatch):
    monkeypatch.setenv('BRIGHTSIDE_STATE_DIR', str(tmp_path))
    path = tmp_path / 'config.json'
    path.write_text(json.dumps({'school': str(tmp_path / 'custom-downloads'),
                                'courses': {'123456': 'example-course'}}))
    original = path.read_bytes()
    config = Config.load()
    assert config.courses == {'123456': 'example-course'}
    assert config.school == tmp_path / 'custom-downloads'
    assert config.base_url == 'https://courselink.uoguelph.ca'
    assert path.read_bytes() == original


def test_school_configuration_normalizes_and_preserves_settings(tmp_path, monkeypatch):
    monkeypatch.setenv('BRIGHTSIDE_STATE_DIR', str(tmp_path))
    config = Config.load()
    config.update_courses({'123456': 'example-course'})
    config.update_school('https://LMS.example.edu:443/d2l/home?query=yes#fragment', ' Example University ')
    path = tmp_path / 'config.json'
    original = path.read_bytes()
    assert Config.load().school_name == 'Example University'
    assert Config.load().courses == {'123456': 'example-course'}
    assert config.base_url == json.loads(original)['base_url'] == 'https://lms.example.edu'
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    for invalid in ('http://lms.example.edu', 'lms.example.edu', 'https://', '',
                    None, 'https://user@lms.example.edu', 'https://bad example.edu', 'https://example.edu:99999'):
        with pytest.raises(ValueError, match='HTTPS'):
            config.update_school(invalid)
    with pytest.raises(ValueError, match='school_name'):
        config.update_school('https://lms.example.edu', '')
    assert path.read_bytes() == original


def test_course_configuration_is_atomic_and_preserves_settings(tmp_path, monkeypatch):
    import pytest
    monkeypatch.setenv('BRIGHTSIDE_STATE_DIR', str(tmp_path))
    config = Config.load()
    config.update_courses({'123456': 'example-course'})
    original = (tmp_path / 'config.json').read_bytes()
    with pytest.raises(ValueError):
        config.update_courses({'123457': '../outside'})
    assert (tmp_path / 'config.json').read_bytes() == original
    config.update_courses({'123457': 'second-course'})
    saved = Config.load()
    assert saved.courses == {'123456': 'example-course', '123457': 'second-course'}
    assert saved.school == config.school and saved.poll_seconds == config.poll_seconds
    assert stat.S_IMODE((tmp_path / 'config.json').stat().st_mode) == 0o600


def test_course_updates_merge_onto_current_config_instead_of_stale_snapshot(tmp_path, monkeypatch):
    monkeypatch.setenv('BRIGHTSIDE_STATE_DIR', str(tmp_path))
    stale = Config.load()
    Config.load().update_courses({'123': 'concurrent-selection'})
    with pytest.raises(ValueError, match='unique folder'):
        stale.update_courses({'456': 'concurrent-selection'})
    stale.update_courses({'456': 'setup-selection'})
    assert stale.courses == Config.load().courses == {
        '123': 'concurrent-selection', '456': 'setup-selection',
    }


def test_existing_private_file_modes_are_repaired_without_replacing_contents(tmp_path, monkeypatch):
    monkeypatch.setenv('BRIGHTSIDE_STATE_DIR', str(tmp_path))
    config = Config.load()
    token = config.token()
    auth = tmp_path / 'browser-auth.json'
    auth.write_text('{"cookies": []}')
    files = [tmp_path / 'config.json', tmp_path / 'server-token', auth]
    original = [p.read_bytes() for p in files]
    for path in files:
        path.chmod(0o644)
    assert Config.load().token() == token
    assert [p.read_bytes() for p in files] == original
    assert all(stat.S_IMODE(p.stat().st_mode) == 0o600 for p in files)


def test_private_file_symlinks_are_rejected_before_writing(tmp_path, monkeypatch):
    import pytest
    monkeypatch.setenv('BRIGHTSIDE_STATE_DIR', str(tmp_path))
    target = tmp_path / 'must-not-create'
    (tmp_path / 'config.json').symlink_to(target)
    with pytest.raises(ValueError, match='regular file'):
        Config.load()
    assert not target.exists()


def test_invalid_persisted_values_fail_at_load(tmp_path, monkeypatch):
    import pytest
    monkeypatch.setenv('BRIGHTSIDE_STATE_DIR', str(tmp_path))
    config = Config.load()
    path = tmp_path / 'config.json'
    original = json.loads(path.read_text())
    for field, value in [('headless', 'false'), ('max_file_bytes', -1), ('port', True),
                         ('poll_seconds', '300'), ('keepalive_seconds', 30.5),
                         ('file_check_seconds', 0), ('download_concurrency', 5)]:
        path.write_text(json.dumps({**original, field: value}))
        with pytest.raises(ValueError):
            Config.load()
    for invalid in [[], {**original, 'school': None}, {**original, 'unknown_setting': 1},
                    {**original, 'courses': {'1': 'same', '2': 'SAME'}}]:
        path.write_text(json.dumps(invalid))
        with pytest.raises(ValueError):
            Config.load()
    path.write_text(json.dumps(original))
    (tmp_path / 'server-token').write_text('')
    with pytest.raises(ValueError, match='empty'):
        config.token()
