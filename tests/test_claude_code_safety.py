from __future__ import annotations

import json
from pathlib import Path

import pytest

from michel import registry
from michel._atomic import ConfigParseError
from michel.integrations import claude_code


@pytest.fixture
def redirected_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    fake_home = tmp_path / "fake-home"
    fake_home.mkdir()
    monkeypatch.setattr(claude_code, "CLAUDE_USER_CONFIG", fake_home / ".claude.json")
    return fake_home


def test_install_refuses_to_overwrite_malformed_claude_json(redirected_home: Path, tmp_path: Path):
    (redirected_home / ".claude.json").write_text("{this is not valid json")
    proj_root = tmp_path / "proj"
    proj_root.mkdir()
    project = registry.register_project(proj_root)
    with pytest.raises(ConfigParseError):
        claude_code.install_for_project(project)


def test_install_creates_backup_of_user_config(redirected_home: Path, tmp_path: Path):
    existing = {"projects": {"foo": {}}, "theme": "dark"}
    (redirected_home / ".claude.json").write_text(json.dumps(existing))

    proj_root = tmp_path / "proj"
    proj_root.mkdir()
    project = registry.register_project(proj_root)
    claude_code.install_for_project(project)

    bak = (redirected_home / ".claude.json").with_suffix(".json.michel-bak")
    assert bak.exists()
    assert json.loads(bak.read_text()) == existing
    # Actual file now contains michel + preserves theme
    cur = json.loads((redirected_home / ".claude.json").read_text())
    assert cur["theme"] == "dark"
    assert "michel" in cur["mcpServers"]


def test_hook_command_uses_unquoted_claude_file_paths(redirected_home: Path, tmp_path: Path):
    proj_root = tmp_path / "proj"
    proj_root.mkdir()
    project = registry.register_project(proj_root)
    claude_code.install_project_hooks(project)
    settings = json.loads((proj_root / ".claude" / "settings.json").read_text())
    cmd = settings["hooks"]["PostToolUse"][0]["hooks"][0]["command"]
    # Unquoted so the shell splits multiple paths into separate args.
    assert "$CLAUDE_FILE_PATHS" in cmd
    assert '"$CLAUDE_FILE_PATHS"' not in cmd
    assert "index-file" in cmd


def test_uninstall_tolerates_malformed_settings(redirected_home: Path, tmp_path: Path):
    proj_root = tmp_path / "proj"
    proj_root.mkdir()
    settings_path = proj_root / ".claude" / "settings.json"
    settings_path.parent.mkdir()
    settings_path.write_text("{not json")
    project = registry.register_project(proj_root)
    claude_code.uninstall_project_hooks(project)
    assert settings_path.exists()
