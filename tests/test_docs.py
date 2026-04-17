from __future__ import annotations

from pathlib import Path

from michel.integrations.docs import (
    MICHEL_SECTION_MARKER_END,
    MICHEL_SECTION_MARKER_START,
    inject_section,
    remove_section,
)


def test_inject_creates_file(tmp_path: Path):
    doc = tmp_path / "CLAUDE.md"
    assert inject_section(doc)
    content = doc.read_text()
    assert MICHEL_SECTION_MARKER_START in content
    assert MICHEL_SECTION_MARKER_END in content
    assert "search_code" in content


def test_inject_appends_to_existing(tmp_path: Path):
    doc = tmp_path / "CLAUDE.md"
    doc.write_text("# Project\n\nExisting content.\n")
    inject_section(doc)
    content = doc.read_text()
    assert content.startswith("# Project")
    assert "search_code" in content


def test_inject_is_idempotent(tmp_path: Path):
    doc = tmp_path / "AGENTS.md"
    inject_section(doc)
    first = doc.read_text()
    # A second inject with no changes returns False
    assert inject_section(doc) is False
    assert doc.read_text() == first


def test_inject_replaces_existing_block(tmp_path: Path):
    doc = tmp_path / "CLAUDE.md"
    inject_section(doc)
    doc.write_text(doc.read_text().replace("search_code", "OUTDATED_TOOL"))
    assert "OUTDATED_TOOL" in doc.read_text()
    inject_section(doc)
    assert "OUTDATED_TOOL" not in doc.read_text()
    assert "search_code" in doc.read_text()


def test_remove_section(tmp_path: Path):
    doc = tmp_path / "CLAUDE.md"
    doc.write_text("# Existing\n\nCustom stuff\n")
    inject_section(doc)
    remove_section(doc)
    content = doc.read_text()
    assert MICHEL_SECTION_MARKER_START not in content
    assert "# Existing" in content
    assert "Custom stuff" in content
