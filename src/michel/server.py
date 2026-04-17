from __future__ import annotations

import asyncio
import logging
import os
from pathlib import Path
from typing import Any

from mcp.server.fastmcp import FastMCP

from michel import registry
from michel.indexer.embedder import embed_one, warmup
from michel.indexer.indexer import full_index as _full_index
from michel.registry import Project
from michel.storage import qdrant

log = logging.getLogger("michel.server")

mcp = FastMCP("michel")

_MAX_SEARCH_K = 50
_PREVIEW_CHARS = 240
# Scores below this floor are considered noise and not returned by `search_code`.
# Cosine similarity on the jina-code embeddings drifts into 0.3-0.5 on unrelated
# queries (short markdown headings pair weakly with everything), so a query with
# no real hit still surfaces misleading "results" without this cutoff.
_SEARCH_CODE_MIN_SCORE = 0.4


def _resolve_project(project: str | None) -> Project:
    if project:
        p = Path(project).expanduser()
        if p.exists():
            found = registry.get_project_by_path(p)
            if found:
                return found
        try:
            return registry.get_project_by_id(project)
        except KeyError as e:
            raise ValueError(f"No registered project matches {project!r}.") from e
    cwd = Path(os.getcwd())
    found = registry.get_project_by_path(cwd)
    if not found:
        raise ValueError(
            f"No registered project at or above {cwd}. Run `michel init` in the project root."
        )
    return found


def _make_preview(text: str, max_chars: int = _PREVIEW_CHARS) -> str:
    """Return a short preview of a chunk: first non-blank line plus enough
    context to hit ~max_chars, cut on a newline boundary when possible."""
    if len(text) <= max_chars:
        return text
    head = text[:max_chars]
    last_nl = head.rfind("\n")
    if last_nl >= max_chars // 2:
        head = head[:last_nl]
    return head.rstrip() + "\n…"


@mcp.tool()
async def search_code(
    query: str,
    project: str | None = None,
    k: int = 5,
    language: str | None = None,
    include_text: bool = False,
) -> list[dict[str, Any]]:
    """Semantic code search. Call BEFORE grep/glob/read when locating functionality.

    Returns hits with file_path, abs_path, start_line, end_line, symbol, language,
    preview (first ~240 chars of the chunk), and score. Use preview to decide
    whether to open the file with Read. Pass include_text=True only when you
    need the full chunk inline (costs tokens).

    Args:
      query: Natural language or code snippet.
      project: Project root or id (defaults to cwd).
      k: Max results (default 5, capped at 50).
      language: Optional language filter (e.g. "python").
      include_text: If True, include the full chunk text alongside preview.
    """
    proj = _resolve_project(project)
    k = max(1, min(k, _MAX_SEARCH_K))

    def _run() -> list[qdrant.Hit]:
        vec = embed_one(query)
        filter_eq = {"language": language} if language else None
        return qdrant.search(proj.code_collection, vec, k=k, filter_eq=filter_eq)

    hits = await asyncio.to_thread(_run)
    hits = [h for h in hits if h.score is None or h.score >= _SEARCH_CODE_MIN_SCORE]
    results: list[dict[str, Any]] = []
    for h in hits:
        text = h.payload.get("text") or ""
        item = {
            "file_path": h.payload.get("file_path"),
            "abs_path": h.payload.get("abs_path"),
            "start_line": h.payload.get("start_line"),
            "end_line": h.payload.get("end_line"),
            "symbol": h.payload.get("symbol"),
            "language": h.payload.get("language"),
            "preview": _make_preview(text),
            "score": round(h.score, 4) if h.score is not None else None,
        }
        if include_text:
            item["text"] = text
        results.append(item)
    return results


@mcp.tool()
async def index_status(project: str | None = None) -> dict[str, Any]:
    """Indexing stats for a project: files_indexed, chunks, last_indexed."""
    proj = _resolve_project(project)
    return {
        "project_id": proj.id,
        "name": proj.name,
        "root_path": str(proj.root_path),
        "files_indexed": registry.count_indexed_files(proj.id),
        "chunks": registry.sum_chunks(proj.id),
        "last_indexed": proj.last_indexed,
    }


@mcp.tool()
async def reindex(project: str | None = None, force: bool = False) -> dict[str, Any]:
    """Re-index a project (incremental). force=True re-embeds unchanged files."""
    proj = _resolve_project(project)
    stats = await asyncio.to_thread(_full_index, proj, force, False)
    return {
        "files_indexed": stats.files_indexed,
        "files_skipped": stats.files_skipped,
        "files_removed": stats.files_removed,
        "chunks_written": stats.chunks_written,
        "errors": stats.errors[:20],
    }


def run() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    try:
        warmup()
    except Exception as e:
        log.warning("Embedder warmup failed (continuing): %s", e)
    mcp.run()


if __name__ == "__main__":
    run()
