from __future__ import annotations

from pathlib import Path

from michel.integrations import codex
from michel.integrations.docs import (
    MICHEL_SECTION_MARKER_END,
    MICHEL_SECTION_MARKER_START,
    inject_section,
    remove_section,
)


def test_inject_replaces_nearest_pair_not_across_stray_markers(tmp_path: Path):
    doc = tmp_path / "CLAUDE.md"
    # A stray start marker appears earlier, but without a matching end before the real block.
    # The regex uses DOTALL + non-greedy, so it finds the first complete pair.
    doc.write_text(
        "## Tutorial\n"
        f"Escaped example: {MICHEL_SECTION_MARKER_START} old-block-placeholder {MICHEL_SECTION_MARKER_END}\n\n"
        "## User notes (must be preserved)\n"
    )
    inject_section(doc)
    content = doc.read_text()
    # The stray example block is what got replaced (first match wins, non-greedy).
    assert "## User notes (must be preserved)" in content
    assert "old-block-placeholder" not in content
    assert "search_code" in content


def test_inject_idempotent_with_regex_path(tmp_path: Path):
    doc = tmp_path / "a.md"
    inject_section(doc)
    first = doc.read_text()
    assert inject_section(doc) is False
    assert doc.read_text() == first


def test_remove_is_noop_when_no_block(tmp_path: Path):
    doc = tmp_path / "a.md"
    doc.write_text("# hello\n")
    remove_section(doc)
    assert doc.read_text() == "# hello\n"


def test_codex_register_preserves_preceding_content(tmp_path: Path, monkeypatch):
    cfg = tmp_path / "config.toml"
    monkeypatch.setattr(codex, "CODEX_CONFIG", cfg)
    cfg.write_text('model = "gpt-5"\n')
    codex.register_user_mcp_server()
    content = cfg.read_text()
    assert 'model = "gpt-5"' in content
    assert "[mcp_servers.michel]" in content


def test_codex_register_replaces_existing_block(tmp_path: Path, monkeypatch):
    cfg = tmp_path / "config.toml"
    monkeypatch.setattr(codex, "CODEX_CONFIG", cfg)
    codex.register_user_mcp_server()
    first = cfg.read_text()
    codex.register_user_mcp_server()
    assert cfg.read_text() == first
