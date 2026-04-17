from __future__ import annotations

import threading
from collections.abc import Iterator
from pathlib import Path

import pathspec

from michel.config import Config

# Cache compiled PathSpec per root, invalidated when either ignore file's mtime
# changes. The watcher's hot path calls `is_ignored` per event, so re-reading
# .gitignore on every disk event was measurable on busy repos.
_IGNORE_CACHE: dict[Path, tuple[tuple[float, float], pathspec.PathSpec]] = {}
_IGNORE_LOCK = threading.Lock()


def _ignore_file_mtimes(root: Path) -> tuple[float, float]:
    def _mtime(p: Path) -> float:
        try:
            return p.stat().st_mtime
        except OSError:
            return 0.0
    return (_mtime(root / ".gitignore"), _mtime(root / ".michelignore"))


def load_ignore_spec(root: Path, extra_patterns: list[str] | None = None) -> pathspec.PathSpec:
    if extra_patterns:
        # Don't cache custom-patterns variants; uncommon path.
        return _build_spec(root, extra_patterns)
    key = _ignore_file_mtimes(root)
    with _IGNORE_LOCK:
        cached = _IGNORE_CACHE.get(root)
        if cached and cached[0] == key:
            return cached[1]
        spec = _build_spec(root, None)
        _IGNORE_CACHE[root] = (key, spec)
        return spec


def _build_spec(root: Path, extra_patterns: list[str] | None) -> pathspec.PathSpec:
    patterns: list[str] = []
    for name in (".gitignore", ".michelignore"):
        p = root / name
        if p.exists():
            patterns.extend(p.read_text().splitlines())
    if extra_patterns:
        patterns.extend(extra_patterns)
    return pathspec.PathSpec.from_lines("gitignore", patterns)


def iter_project_files(root: Path, cfg: Config) -> Iterator[Path]:
    """Yield every non-ignored file under root."""
    spec = load_ignore_spec(root)
    ignored_dirs = set(cfg.ignored_dirs)
    ignored_exts = set(cfg.ignored_extensions)
    ignored_names = set(cfg.ignored_filenames)

    for path in _walk(root, ignored_dirs):
        if path.name in ignored_names:
            continue
        if path.suffix.lower() in ignored_exts:
            continue
        rel = path.relative_to(root).as_posix()
        if spec.match_file(rel):
            continue
        if _is_binary_sample(path):
            continue
        yield path


def _walk(root: Path, ignored_dirs: set[str]) -> Iterator[Path]:
    stack: list[Path] = [root]
    while stack:
        current = stack.pop()
        try:
            entries = list(current.iterdir())
        except (PermissionError, OSError):
            continue
        for entry in entries:
            if entry.is_symlink():
                continue
            if entry.is_dir():
                if entry.name in ignored_dirs:
                    continue
                stack.append(entry)
            elif entry.is_file():
                yield entry


def _is_binary_sample(path: Path, sample_bytes: int = 2048) -> bool:
    try:
        with path.open("rb") as f:
            chunk = f.read(sample_bytes)
    except OSError:
        return True
    return b"\x00" in chunk


def is_ignored(root: Path, path: Path, cfg: Config) -> bool:
    """Fast check used by the watcher."""
    try:
        rel = path.relative_to(root)
    except ValueError:
        return True
    if path.name in set(cfg.ignored_filenames):
        return True
    if path.suffix.lower() in set(cfg.ignored_extensions):
        return True
    parts = set(rel.parts)
    if parts & set(cfg.ignored_dirs):
        return True
    spec = load_ignore_spec(root)
    return spec.match_file(rel.as_posix())
