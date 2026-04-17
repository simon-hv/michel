from __future__ import annotations

import hashlib
import sqlite3
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from michel.config import REGISTRY_PATH, ensure_dirs

# Ordered list of migrations. Each migration is applied once and increments
# `PRAGMA user_version`. NEVER edit or re-order past migrations — only append.
MIGRATIONS: list[str] = [
    # v1 — initial schema
    """
    CREATE TABLE IF NOT EXISTS projects (
        id            TEXT PRIMARY KEY,
        name          TEXT NOT NULL,
        root_path     TEXT NOT NULL UNIQUE,
        registered_at INTEGER NOT NULL,
        last_indexed  INTEGER
    );
    CREATE TABLE IF NOT EXISTS file_hashes (
        project_id   TEXT NOT NULL,
        rel_path     TEXT NOT NULL,
        sha256       TEXT NOT NULL,
        chunk_count  INTEGER NOT NULL DEFAULT 0,
        last_indexed INTEGER NOT NULL,
        PRIMARY KEY (project_id, rel_path),
        FOREIGN KEY (project_id) REFERENCES projects(id) ON DELETE CASCADE
    );
    CREATE INDEX IF NOT EXISTS idx_file_hashes_project ON file_hashes(project_id);
    """,
]


@dataclass
class Project:
    id: str
    name: str
    root_path: Path
    registered_at: int
    last_indexed: int | None

    @property
    def code_collection(self) -> str:
        return f"code_{self.id}"


def project_id_for(root_path: Path) -> str:
    resolved = str(root_path.resolve())
    return hashlib.sha1(resolved.encode()).hexdigest()[:16]


_SCHEMA_INIT = False


@contextmanager
def _conn() -> Iterator[sqlite3.Connection]:
    ensure_dirs()
    c = sqlite3.connect(REGISTRY_PATH, timeout=5.0)
    c.row_factory = sqlite3.Row
    # Wait up to 5s when another process holds the write lock, rather than
    # raising `database is locked` immediately (common when the watcher and a
    # manual `michel index` run concurrently).
    c.execute("PRAGMA busy_timeout = 5000")
    c.execute("PRAGMA foreign_keys = ON")
    c.execute("PRAGMA journal_mode = WAL")
    try:
        yield c
        c.commit()
    finally:
        c.close()


def init_schema() -> None:
    """Apply any pending migrations. Safe to call repeatedly; cheap after first call."""
    global _SCHEMA_INIT
    if _SCHEMA_INIT:
        return
    with _conn() as c:
        version = c.execute("PRAGMA user_version").fetchone()[0]
        for i, migration in enumerate(MIGRATIONS, start=1):
            if i > version:
                c.executescript(migration)
                c.execute(f"PRAGMA user_version = {i}")
    _SCHEMA_INIT = True


def _reset_schema_cache_for_tests() -> None:
    """Called by the test harness when MICHEL_HOME is remapped per-test."""
    global _SCHEMA_INIT
    _SCHEMA_INIT = False


def register_project(root_path: Path, name: str | None = None) -> Project:
    init_schema()
    root_path = root_path.resolve()
    pid = project_id_for(root_path)
    name = name or root_path.name
    now = int(time.time())
    with _conn() as c:
        c.execute(
            """
            INSERT INTO projects(id, name, root_path, registered_at) VALUES (?,?,?,?)
            ON CONFLICT(id) DO UPDATE SET name = excluded.name
            """,
            (pid, name, str(root_path), now),
        )
    return get_project_by_id(pid)


def unregister_project(project_id: str) -> None:
    with _conn() as c:
        c.execute("DELETE FROM projects WHERE id = ?", (project_id,))


def get_project_by_id(project_id: str) -> Project:
    init_schema()
    with _conn() as c:
        row = c.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
    if not row:
        raise KeyError(f"No project with id {project_id}")
    return _row_to_project(row)


def get_project_by_path(path: Path) -> Project | None:
    """Find the project whose root_path is the closest ancestor of `path`."""
    init_schema()
    path = path.resolve()
    with _conn() as c:
        rows = c.execute("SELECT * FROM projects").fetchall()
    best: Project | None = None
    best_len = -1
    for row in rows:
        root = Path(row["root_path"])
        try:
            path.relative_to(root)
        except ValueError:
            continue
        if len(str(root)) > best_len:
            best = _row_to_project(row)
            best_len = len(str(root))
    return best


def list_projects() -> list[Project]:
    init_schema()
    with _conn() as c:
        rows = c.execute("SELECT * FROM projects ORDER BY registered_at").fetchall()
    return [_row_to_project(r) for r in rows]


def touch_project_indexed(project_id: str) -> None:
    now = int(time.time())
    with _conn() as c:
        c.execute("UPDATE projects SET last_indexed = ? WHERE id = ?", (now, project_id))


def _row_to_project(row: sqlite3.Row) -> Project:
    return Project(
        id=row["id"],
        name=row["name"],
        root_path=Path(row["root_path"]),
        registered_at=row["registered_at"],
        last_indexed=row["last_indexed"],
    )


def get_file_hash(project_id: str, rel_path: str) -> str | None:
    with _conn() as c:
        row = c.execute(
            "SELECT sha256 FROM file_hashes WHERE project_id = ? AND rel_path = ?",
            (project_id, rel_path),
        ).fetchone()
    return row["sha256"] if row else None


def upsert_file_hash(project_id: str, rel_path: str, sha256: str, chunk_count: int) -> None:
    now = int(time.time())
    with _conn() as c:
        c.execute(
            """
            INSERT INTO file_hashes(project_id, rel_path, sha256, chunk_count, last_indexed)
            VALUES (?,?,?,?,?)
            ON CONFLICT(project_id, rel_path) DO UPDATE SET
                sha256 = excluded.sha256,
                chunk_count = excluded.chunk_count,
                last_indexed = excluded.last_indexed
            """,
            (project_id, rel_path, sha256, chunk_count, now),
        )


def delete_file_hash(project_id: str, rel_path: str) -> None:
    with _conn() as c:
        c.execute(
            "DELETE FROM file_hashes WHERE project_id = ? AND rel_path = ?",
            (project_id, rel_path),
        )


def clear_file_hashes(project_id: str) -> None:
    """Drop all file_hashes for a project. Used when Qdrant state is known to
    be out of sync (e.g. the code collection was dropped)."""
    with _conn() as c:
        c.execute("DELETE FROM file_hashes WHERE project_id = ?", (project_id,))


def count_indexed_files(project_id: str) -> int:
    with _conn() as c:
        row = c.execute(
            "SELECT COUNT(*) AS n FROM file_hashes WHERE project_id = ?",
            (project_id,),
        ).fetchone()
    return row["n"]


def sum_chunks(project_id: str) -> int:
    with _conn() as c:
        row = c.execute(
            "SELECT COALESCE(SUM(chunk_count), 0) AS n FROM file_hashes WHERE project_id = ?",
            (project_id,),
        ).fetchone()
    return row["n"]


def list_indexed_paths(project_id: str) -> set[str]:
    with _conn() as c:
        rows = c.execute(
            "SELECT rel_path FROM file_hashes WHERE project_id = ?", (project_id,)
        ).fetchall()
    return {r["rel_path"] for r in rows}
