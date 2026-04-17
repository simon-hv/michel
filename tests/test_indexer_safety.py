from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

from michel import registry
from michel.indexer.indexer import full_index


def test_full_index_clears_hashes_when_collection_missing(tmp_path: Path, monkeypatch):
    root = tmp_path / "proj"
    (root / "src").mkdir(parents=True)
    (root / "src" / "a.py").write_text("def f():\n    return 1\n")

    project = registry.register_project(root)
    # Pre-seed a stale hash that doesn't reflect reality
    registry.upsert_file_hash(project.id, "src/a.py", "stale-hash", chunk_count=1)

    # Mock Qdrant: collection does not exist, and all index-time ops no-op.
    with (
        patch("michel.indexer.indexer.qdrant.collection_exists", return_value=False),
        patch("michel.indexer.indexer.qdrant.ensure_collection"),
        patch("michel.indexer.indexer.qdrant.upsert_points", return_value=["id1"]),
        patch("michel.indexer.indexer.qdrant.delete_by_filter", return_value=True),
        patch(
            "michel.indexer.indexer.embed_batch",
            return_value=[[0.0] * 768],
        ),
    ):
        stats = full_index(project, show_progress=False)

    # The stale hash was wiped; file was re-indexed instead of silently skipped.
    assert stats.files_skipped == 0
    assert stats.files_indexed >= 1
