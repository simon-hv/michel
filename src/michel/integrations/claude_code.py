from __future__ import annotations

import shlex
import shutil
import sys
from pathlib import Path

from michel._atomic import ConfigParseError, read_json_strict, write_json_atomic
from michel.integrations.docs import inject_section
from michel.registry import Project

CLAUDE_USER_CONFIG = Path.home() / ".claude.json"
HOOK_MARKER = "michel:auto"


def _michel_exe() -> str:
    exe = shutil.which("michel")
    if exe:
        return exe
    return str(Path(sys.executable).parent / "michel")


def _michel_mcp_exe() -> str:
    exe = shutil.which("michel-mcp")
    if exe:
        return exe
    return str(Path(sys.executable).parent / "michel-mcp")


def _load_settings(path: Path) -> dict:
    return read_json_strict(path)


def register_user_mcp_server() -> None:
    """Add michel to the user-global Claude Code MCP servers list."""
    data = read_json_strict(CLAUDE_USER_CONFIG)
    data.setdefault("mcpServers", {})
    data["mcpServers"]["michel"] = {
        "type": "stdio",
        "command": _michel_mcp_exe(),
        "args": [],
        "env": {},
    }
    write_json_atomic(CLAUDE_USER_CONFIG, data, backup=True)


def _hook_command_index() -> str:
    # $CLAUDE_FILE_PATHS is a space-separated list. We deliberately leave it
    # unquoted so the shell word-splits it into individual arguments to
    # `michel index-file`. Project paths with spaces are supported via the
    # quoted --project flag. Paths with spaces inside $CLAUDE_FILE_PATHS are a
    # known limitation — Claude Code does not escape them. Keep hook resilient
    # with `|| true` so an agent edit never appears to fail because of us.
    return f"{shlex.quote(_michel_exe())} index-file $CLAUDE_FILE_PATHS --project {{project}} || true"


def install_project_hooks(project: Project) -> Path:
    """Add the PostToolUse re-index hook to <project>/.claude/settings.json."""
    settings_path = project.root_path / ".claude" / "settings.json"
    data = _load_settings(settings_path)
    hooks = data.setdefault("hooks", {})

    proj_arg = shlex.quote(str(project.root_path))

    post = hooks.setdefault("PostToolUse", [])
    post[:] = [h for h in post if h.get("_tag") != HOOK_MARKER]
    post.append(
        {
            "_tag": HOOK_MARKER,
            "matcher": "Edit|Write|MultiEdit",
            "hooks": [
                {
                    "type": "command",
                    "command": _hook_command_index().replace("{project}", proj_arg),
                }
            ],
        }
    )

    write_json_atomic(settings_path, data)
    return settings_path


def install_for_project(project: Project) -> None:
    register_user_mcp_server()
    install_project_hooks(project)
    for name in ("CLAUDE.md", "AGENTS.md"):
        inject_section(project.root_path / name)


def unregister_user_mcp_server() -> None:
    """Remove michel from user-global Claude Code MCP servers list."""
    if not CLAUDE_USER_CONFIG.exists():
        return
    try:
        data = read_json_strict(CLAUDE_USER_CONFIG)
    except ConfigParseError:
        # Uninstall must not fail on a corrupted user config; leave it alone.
        return
    servers = data.get("mcpServers") or {}
    if "michel" in servers:
        servers.pop("michel")
        data["mcpServers"] = servers
        write_json_atomic(CLAUDE_USER_CONFIG, data, backup=True)


def uninstall_project_hooks(project: Project) -> None:
    """Strip michel-tagged hooks from <project>/.claude/settings.json.

    CLAUDE.md/AGENTS.md are deliberately left untouched — the block is inert once
    hooks + MCP server are gone.
    """
    settings_path = project.root_path / ".claude" / "settings.json"
    if not settings_path.exists():
        return
    try:
        data = _load_settings(settings_path)
    except ConfigParseError:
        # Don't block uninstall on a user-corrupted settings.json; skip silently.
        return
    hooks = data.get("hooks") or {}
    if "PostToolUse" in hooks:
        hooks["PostToolUse"] = [h for h in hooks["PostToolUse"] if h.get("_tag") != HOOK_MARKER]
        if not hooks["PostToolUse"]:
            hooks.pop("PostToolUse")
    if hooks:
        data["hooks"] = hooks
    else:
        data.pop("hooks", None)
    if data:
        write_json_atomic(settings_path, data)
    else:
        settings_path.unlink()
