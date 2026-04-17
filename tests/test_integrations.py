from __future__ import annotations

import json
from pathlib import Path

import pytest

from michel import registry
from michel.integrations import claude_code, codex


@pytest.fixture
def redirected_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Point ~/.claude.json and ~/.codex at a tmp location."""
    fake_home = tmp_path / "fake-home"
    fake_home.mkdir()
    monkeypatch.setattr(claude_code, "CLAUDE_USER_CONFIG", fake_home / ".claude.json")
    monkeypatch.setattr(codex, "CODEX_CONFIG", fake_home / ".codex" / "config.toml")
    return fake_home


def test_claude_code_install_for_project(redirected_home: Path, tmp_path: Path):
    root = tmp_path / "proj"
    root.mkdir()
    project = registry.register_project(root, name="demo")
    claude_code.install_for_project(project)

    # User-global ~/.claude.json has mcpServers.michel
    user_cfg = json.loads((redirected_home / ".claude.json").read_text())
    assert "michel" in user_cfg["mcpServers"]
    assert user_cfg["mcpServers"]["michel"]["type"] == "stdio"

    # Per-project .claude/settings.json has only the PostToolUse re-index hook
    settings = json.loads((root / ".claude" / "settings.json").read_text())
    post = settings["hooks"]["PostToolUse"]
    assert any(h.get("_tag") == claude_code.HOOK_MARKER for h in post)
    assert "Edit|Write|MultiEdit" in post[0]["matcher"]
    assert "Stop" not in settings["hooks"]

    # CLAUDE.md and AGENTS.md have the michel block
    assert (root / "CLAUDE.md").exists()
    assert "search_code" in (root / "CLAUDE.md").read_text()


def test_claude_code_install_is_idempotent(redirected_home: Path, tmp_path: Path):
    root = tmp_path / "proj"
    root.mkdir()
    project = registry.register_project(root)
    claude_code.install_for_project(project)
    claude_code.install_for_project(project)
    settings = json.loads((root / ".claude" / "settings.json").read_text())
    # Only one michel-tagged PostToolUse hook.
    post = [h for h in settings["hooks"]["PostToolUse"] if h.get("_tag") == claude_code.HOOK_MARKER]
    assert len(post) == 1


def test_claude_code_preserves_existing_hooks(redirected_home: Path, tmp_path: Path):
    root = tmp_path / "proj"
    root.mkdir()
    settings_path = root / ".claude" / "settings.json"
    settings_path.parent.mkdir()
    settings_path.write_text(
        json.dumps(
            {
                "hooks": {
                    "PostToolUse": [
                        {"matcher": "Bash", "hooks": [{"type": "command", "command": "echo hi"}]}
                    ]
                }
            }
        )
    )
    project = registry.register_project(root)
    claude_code.install_for_project(project)
    settings = json.loads(settings_path.read_text())
    matchers = [h["matcher"] for h in settings["hooks"]["PostToolUse"]]
    assert "Bash" in matchers
    assert any("Edit" in m for m in matchers)


def test_codex_register_user_mcp_server_idempotent(redirected_home: Path):
    codex.register_user_mcp_server()
    content1 = codex.CODEX_CONFIG.read_text()
    assert "[mcp_servers.michel]" in content1
    codex.register_user_mcp_server()
    content2 = codex.CODEX_CONFIG.read_text()
    assert content1 == content2


def test_uninstall_project_hooks_strips_only_michel(redirected_home: Path, tmp_path: Path):
    root = tmp_path / "proj"
    root.mkdir()
    settings_path = root / ".claude" / "settings.json"
    settings_path.parent.mkdir()
    settings_path.write_text(
        json.dumps(
            {
                "hooks": {
                    "PostToolUse": [
                        {"matcher": "Bash", "hooks": [{"type": "command", "command": "echo hi"}]}
                    ]
                }
            }
        )
    )
    project = registry.register_project(root)
    claude_code.install_for_project(project)
    # Both michel's hook and the user's Bash hook are present now
    claude_code.uninstall_project_hooks(project)
    settings = json.loads(settings_path.read_text())
    matchers = [h.get("matcher") for h in settings["hooks"]["PostToolUse"]]
    assert "Bash" in matchers
    assert not any(h.get("_tag") == claude_code.HOOK_MARKER for h in settings["hooks"]["PostToolUse"])
    assert "Stop" not in settings["hooks"]  # michel was the only Stop hook


def test_uninstall_removes_settings_file_when_empty(redirected_home: Path, tmp_path: Path):
    root = tmp_path / "proj"
    root.mkdir()
    project = registry.register_project(root)
    claude_code.install_for_project(project)
    settings_path = root / ".claude" / "settings.json"
    assert settings_path.exists()
    claude_code.uninstall_project_hooks(project)
    assert not settings_path.exists()


def test_unregister_user_mcp_server_claude(redirected_home: Path):
    claude_code.register_user_mcp_server()
    assert "michel" in json.loads(claude_code.CLAUDE_USER_CONFIG.read_text())["mcpServers"]
    claude_code.unregister_user_mcp_server()
    data = json.loads(claude_code.CLAUDE_USER_CONFIG.read_text())
    assert "michel" not in data.get("mcpServers", {})


def test_unregister_user_mcp_server_codex_preserves_rest(redirected_home: Path):
    codex.CODEX_CONFIG.parent.mkdir(parents=True, exist_ok=True)
    codex.CODEX_CONFIG.write_text('model = "gpt-5"\n\n[foo]\nbar = 1\n')
    codex.register_user_mcp_server()
    codex.unregister_user_mcp_server()
    content = codex.CODEX_CONFIG.read_text()
    assert 'model = "gpt-5"' in content
    assert "[foo]" in content
    assert "[mcp_servers.michel]" not in content


def test_codex_preserves_existing_content(redirected_home: Path):
    codex.CODEX_CONFIG.parent.mkdir(parents=True, exist_ok=True)
    codex.CODEX_CONFIG.write_text("model = \"gpt-5\"\n\n[foo]\nbar = 1\n")
    codex.register_user_mcp_server()
    content = codex.CODEX_CONFIG.read_text()
    assert 'model = "gpt-5"' in content
    assert "[foo]" in content
    assert "[mcp_servers.michel]" in content
