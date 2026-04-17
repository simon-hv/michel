from __future__ import annotations

import re
import shutil
import sys
from pathlib import Path

from michel._atomic import write_text_atomic
from michel.registry import Project

CODEX_CONFIG = Path.home() / ".codex" / "config.toml"

# We manage a single TOML block demarcated with markers appended to config.toml.
# This avoids needing a full TOML parser/writer — simple idempotent replace.
BLOCK_START = "# michel:start (managed by `michel init`) — do not edit inside this block"
BLOCK_END = "# michel:end"

_BLOCK_RE = re.compile(
    re.escape(BLOCK_START) + r".*?" + re.escape(BLOCK_END) + r"\n?",
    re.DOTALL,
)


def _michel_mcp_exe() -> str:
    exe = shutil.which("michel-mcp")
    if exe:
        return exe
    return str(Path(sys.executable).parent / "michel-mcp")


def _desired_block() -> str:
    return (
        f"{BLOCK_START}\n"
        f"[mcp_servers.michel]\n"
        f'command = "{_michel_mcp_exe()}"\n'
        f"args = []\n"
        f"{BLOCK_END}\n"
    )


def register_user_mcp_server() -> None:
    CODEX_CONFIG.parent.mkdir(parents=True, exist_ok=True)
    content = CODEX_CONFIG.read_text() if CODEX_CONFIG.exists() else ""
    block = _desired_block()

    if _BLOCK_RE.search(content):
        new_content = _BLOCK_RE.sub(block, content, count=1)
    else:
        sep = "" if (not content or content.endswith("\n")) else "\n"
        prefix = "\n" if content else ""
        new_content = content + sep + prefix + block

    write_text_atomic(CODEX_CONFIG, new_content, backup=True)


def install_for_project(project: Project) -> None:
    # Codex has no per-project hooks mechanism yet; user-scope registration is enough.
    register_user_mcp_server()


def unregister_user_mcp_server() -> None:
    """Remove the michel block from Codex config.toml."""
    if not CODEX_CONFIG.exists():
        return
    content = CODEX_CONFIG.read_text()
    match = _BLOCK_RE.search(content)
    if not match:
        return
    start, end = match.span()
    # Also trim a leading blank line we may have inserted.
    while start > 0 and content[start - 1] == "\n":
        start -= 1
    new_content = content[:start] + content[end:]
    if new_content and not new_content.endswith("\n"):
        new_content += "\n"
    write_text_atomic(CODEX_CONFIG, new_content, backup=True)
