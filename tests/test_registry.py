from __future__ import annotations

from pathlib import Path

from michel import registry


def test_register_and_list(tmp_path: Path):
    root = tmp_path / "proj"
    root.mkdir()
    p = registry.register_project(root, name="demo")
    assert p.name == "demo"
    assert p.root_path == root.resolve()
    assert registry.list_projects() == [p]


def test_get_project_by_path_closest_ancestor(tmp_path: Path):
    outer = tmp_path / "outer"
    inner = outer / "inner"
    (inner / "src").mkdir(parents=True)
    p_outer = registry.register_project(outer, name="outer")
    p_inner = registry.register_project(inner, name="inner")

    assert registry.get_project_by_path(inner / "src" / "file.py") == p_inner
    assert registry.get_project_by_path(outer / "other.py") == p_outer
    assert registry.get_project_by_path(tmp_path) is None


def test_file_hash_upsert_and_delete(tmp_path: Path):
    root = tmp_path / "p"
    root.mkdir()
    p = registry.register_project(root)
    registry.upsert_file_hash(p.id, "a.py", "h1", chunk_count=3)
    assert registry.get_file_hash(p.id, "a.py") == "h1"
    registry.upsert_file_hash(p.id, "a.py", "h2", chunk_count=4)
    assert registry.get_file_hash(p.id, "a.py") == "h2"
    assert registry.count_indexed_files(p.id) == 1
    assert registry.sum_chunks(p.id) == 4
    registry.delete_file_hash(p.id, "a.py")
    assert registry.get_file_hash(p.id, "a.py") is None


def test_unregister_cascades_file_hashes(tmp_path: Path):
    root = tmp_path / "p"
    root.mkdir()
    p = registry.register_project(root)
    registry.upsert_file_hash(p.id, "a.py", "h", 1)
    registry.unregister_project(p.id)
    assert registry.count_indexed_files(p.id) == 0
