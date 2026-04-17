from __future__ import annotations

import hashlib
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from rich.console import Console
from rich.progress import (
    BarColumn,
    MofNCompleteColumn,
    Progress,
    SpinnerColumn,
    TextColumn,
    TimeElapsedColumn,
    TimeRemainingColumn,
)

from michel.config import load
from michel.indexer.chunker import Chunk, chunk_file, language_for
from michel.indexer.embedder import embed_batch
from michel.paths import is_ignored, iter_project_files
from michel.registry import (
    Project,
    clear_file_hashes,
    delete_file_hash,
    get_file_hash,
    list_indexed_paths,
    touch_project_indexed,
    upsert_file_hash,
)
from michel.storage import qdrant

console = Console()


@dataclass
class IndexStats:
    files_indexed: int = 0
    files_skipped: int = 0
    files_removed: int = 0
    chunks_written: int = 0
    errors: list[str] = field(default_factory=list)


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _payload(project: Project, path: Path, chunk: Chunk) -> dict[str, Any]:
    rel = path.relative_to(project.root_path).as_posix()
    return {
        "project_id": project.id,
        "file_path": rel,
        "abs_path": str(path),
        "start_line": chunk.start_line,
        "end_line": chunk.end_line,
        "symbol": chunk.symbol,
        "kind": chunk.kind,
        "language": language_for(path),
        "text": chunk.text,
    }


def _ensure_code_collection(project: Project) -> None:
    cfg = load()
    qdrant.ensure_collection(
        project.code_collection,
        dim=cfg.embedding_dim,
        payload_indexes=("file_path", "language", "symbol"),
    )


def _chunk_id(project_id: str, rel_path: str, start_line: int, end_line: int, idx: int) -> str:
    # Deterministic UUID derived from (project, path, line range, idx) — so re-indexing
    # the same chunk overwrites rather than duplicates.
    raw = f"{project_id}|{rel_path}|{start_line}-{end_line}|{idx}"
    return str(uuid.uuid5(uuid.NAMESPACE_URL, raw))


def index_single_file(project: Project, file: Path) -> IndexStats:
    stats = IndexStats()
    if not file.exists():
        remove_file(project, file)
        stats.files_removed = 1
        return stats

    cfg = load()
    if is_ignored(project.root_path, file, cfg):
        return stats

    try:
        current_hash = _sha256(file)
    except OSError as e:
        stats.errors.append(f"hash {file}: {e}")
        return stats

    try:
        rel = file.relative_to(project.root_path).as_posix()
    except ValueError:
        # Event raced against a path outside the project root (symlink edge cases).
        return stats
    stored = get_file_hash(project.id, rel)
    if stored == current_hash:
        stats.files_skipped = 1
        return stats

    _ensure_code_collection(project)

    chunks = chunk_file(file, cfg.max_chunk_tokens, cfg.min_chunk_tokens)
    qdrant.delete_by_filter(project.code_collection, "file_path", rel)

    if not chunks:
        delete_file_hash(project.id, rel)
        stats.files_skipped = 1
        return stats

    vectors = embed_batch([c.text for c in chunks])
    ids = [_chunk_id(project.id, rel, c.start_line, c.end_line, i) for i, c in enumerate(chunks)]
    payloads = [_payload(project, file, c) for c in chunks]
    qdrant.upsert_points(project.code_collection, vectors, payloads, ids=ids)

    upsert_file_hash(project.id, rel, current_hash, len(chunks))
    stats.files_indexed = 1
    stats.chunks_written = len(chunks)
    return stats


def remove_file(project: Project, file: Path) -> None:
    try:
        rel = file.relative_to(project.root_path).as_posix()
    except ValueError:
        return
    if qdrant.collection_exists(project.code_collection):
        qdrant.delete_by_filter(project.code_collection, "file_path", rel)
    delete_file_hash(project.id, rel)


def full_index(project: Project, force: bool = False, show_progress: bool = True) -> IndexStats:
    cfg = load()
    # If the Qdrant collection is missing (e.g. user wiped ~/.michel or dropped
    # it manually) but SQLite still has file hashes, incremental index would
    # skip everything and silently keep the code collection empty. Reset the
    # hash table so all files get re-embedded.
    if not qdrant.collection_exists(project.code_collection):
        clear_file_hashes(project.id)
    _ensure_code_collection(project)

    stats = IndexStats()
    seen_rel: set[str] = set()
    files_on_disk = list(iter_project_files(project.root_path, cfg))

    if show_progress:
        console.print(f"[bold]Indexing[/bold] {len(files_on_disk)} files in {project.root_path}")
        progress = Progress(
            SpinnerColumn(),
            TextColumn("[progress.description]{task.description}"),
            BarColumn(bar_width=40),
            MofNCompleteColumn(),
            TextColumn("•"),
            TextColumn("[cyan]{task.fields[chunks]}[/cyan] chunks"),
            TextColumn("•"),
            TimeElapsedColumn(),
            TextColumn("<"),
            TimeRemainingColumn(),
            TextColumn("•"),
            TextColumn("[dim]{task.fields[current]}[/dim]"),
            console=console,
            transient=False,
            refresh_per_second=10,
            expand=False,
        )
        ctx = progress
    else:
        progress = None
        from contextlib import nullcontext

        ctx = nullcontext()

    with ctx:
        task_id = None
        if progress is not None:
            task_id = progress.add_task(
                "Embedding", total=len(files_on_disk), chunks=0, current="starting…"
            )

        for file in files_on_disk:
            rel = file.relative_to(project.root_path).as_posix()
            seen_rel.add(rel)
            if force:
                delete_file_hash(project.id, rel)
            if progress is not None:
                display = rel if len(rel) <= 50 else "…" + rel[-47:]
                progress.update(task_id, current=display)
                progress.refresh()
            result = index_single_file(project, file)
            stats.files_indexed += result.files_indexed
            stats.files_skipped += result.files_skipped
            stats.chunks_written += result.chunks_written
            # Cap the error buffer so a pathological repo can't balloon memory.
            if result.errors and len(stats.errors) < 500:
                stats.errors.extend(result.errors[: 500 - len(stats.errors)])
            if progress is not None:
                progress.update(task_id, advance=1, chunks=stats.chunks_written)
                progress.refresh()

    # Drop files that vanished from disk.
    known = list_indexed_paths(project.id)
    missing = known - seen_rel
    if missing and show_progress:
        console.print(f"[yellow]Removing[/yellow] {len(missing)} files that vanished from disk")
    for rel in missing:
        if qdrant.collection_exists(project.code_collection):
            qdrant.delete_by_filter(project.code_collection, "file_path", rel)
        delete_file_hash(project.id, rel)
        stats.files_removed += 1

    if stats.files_indexed or stats.files_removed:
        touch_project_indexed(project.id)
    return stats
