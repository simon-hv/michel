from __future__ import annotations

import re
from pathlib import Path

from michel._atomic import write_text_atomic

MICHEL_SECTION_MARKER_START = "<!-- michel:start -->"
MICHEL_SECTION_MARKER_END = "<!-- michel:end -->"

_SECTION_RE = re.compile(
    re.escape(MICHEL_SECTION_MARKER_START) + r".*?" + re.escape(MICHEL_SECTION_MARKER_END) + r"\n?",
    re.DOTALL,
)

MICHEL_DOC = """## Michel — Semantic Code Search

This project is indexed by **Michel** (MCP). Prefer its tools over raw grepping.

- `search_code(query)` — semantic code search. Use BEFORE `grep`/`glob`/reading dirs.
  Returns previews + file_path + line range; open with `Read` if you need more context.
- `index_status()` / `reindex()` — inspect / force rebuild.

Files edited by you or on disk are re-indexed automatically.
"""


def _block() -> str:
    return f"{MICHEL_SECTION_MARKER_START}\n{MICHEL_DOC}{MICHEL_SECTION_MARKER_END}\n"


def inject_section(doc_path: Path) -> bool:
    """Add or refresh the Michel section in CLAUDE.md/AGENTS.md. Returns True if changed."""
    block = _block()
    if not doc_path.exists():
        write_text_atomic(doc_path, block)
        return True

    content = doc_path.read_text()
    if _SECTION_RE.search(content):
        new_content = _SECTION_RE.sub(block, content, count=1)
    else:
        sep = "" if content.endswith("\n") else "\n"
        new_content = content + sep + "\n" + block

    if new_content == content:
        return False
    write_text_atomic(doc_path, new_content)
    return True


def remove_section(doc_path: Path) -> None:
    if not doc_path.exists():
        return
    content = doc_path.read_text()
    match = _SECTION_RE.search(content)
    if not match:
        return
    start, end = match.span()
    while start > 0 and content[start - 1] == "\n":
        start -= 1
    write_text_atomic(doc_path, content[:start] + content[end:])
