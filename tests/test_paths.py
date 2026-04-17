from __future__ import annotations

from pathlib import Path

from michel.config import Config
from michel.paths import is_ignored, iter_project_files


def _mk(root: Path, relpath: str, content: str = "x") -> Path:
    p = root / relpath
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(content)
    return p


def test_iter_project_files_respects_ignored_dirs(tmp_path: Path):
    cfg = Config()
    _mk(tmp_path, "src/a.py")
    _mk(tmp_path, "src/b.py")
    _mk(tmp_path, "node_modules/pkg/index.js")
    _mk(tmp_path, ".git/HEAD")
    files = {p.relative_to(tmp_path).as_posix() for p in iter_project_files(tmp_path, cfg)}
    assert "src/a.py" in files and "src/b.py" in files
    assert not any(f.startswith("node_modules/") for f in files)
    assert not any(f.startswith(".git/") for f in files)


def test_iter_project_files_respects_gitignore(tmp_path: Path):
    cfg = Config()
    _mk(tmp_path, ".gitignore", "build/\n*.log\n")
    _mk(tmp_path, "src/a.py")
    _mk(tmp_path, "build/out.js")
    _mk(tmp_path, "debug.log")
    files = {p.relative_to(tmp_path).as_posix() for p in iter_project_files(tmp_path, cfg)}
    assert "src/a.py" in files
    assert "build/out.js" not in files
    assert "debug.log" not in files


def test_iter_project_files_skips_lockfiles_by_name(tmp_path: Path):
    cfg = Config()
    _mk(tmp_path, "src/app.ts", "export {}")
    _mk(tmp_path, "pnpm-lock.yaml", "lockstuff")
    _mk(tmp_path, "package-lock.json", "{}")
    _mk(tmp_path, "bun.lockb", "binary-ish")
    _mk(tmp_path, "Cargo.lock", "[deps]")
    _mk(tmp_path, "go.sum", "sum")
    # A legit yaml should still be indexed
    _mk(tmp_path, "config.yaml", "key: value")
    files = {p.relative_to(tmp_path).as_posix() for p in iter_project_files(tmp_path, cfg)}
    assert "src/app.ts" in files
    assert "config.yaml" in files
    assert "pnpm-lock.yaml" not in files
    assert "package-lock.json" not in files
    assert "bun.lockb" not in files
    assert "Cargo.lock" not in files
    assert "go.sum" not in files


def test_is_ignored_catches_lockfile_by_name(tmp_path: Path):
    cfg = Config()
    _mk(tmp_path, "pnpm-lock.yaml", "x")
    assert is_ignored(tmp_path, tmp_path / "pnpm-lock.yaml", cfg)


def test_iter_project_files_skips_binaries(tmp_path: Path):
    cfg = Config()
    _mk(tmp_path, "code.py", "print('hi')")
    (tmp_path / "image.png").write_bytes(b"\x89PNG\x00not really")
    # Even if .png weren't in ignored_extensions, the null byte check would catch it.
    files = {p.relative_to(tmp_path).as_posix() for p in iter_project_files(tmp_path, cfg)}
    assert "code.py" in files
    assert "image.png" not in files


def test_is_ignored_for_watcher(tmp_path: Path):
    cfg = Config()
    _mk(tmp_path, ".gitignore", "build/\n")
    _mk(tmp_path, "src/a.py")
    _mk(tmp_path, "build/out.js")
    assert not is_ignored(tmp_path, tmp_path / "src" / "a.py", cfg)
    assert is_ignored(tmp_path, tmp_path / "build" / "out.js", cfg)
    assert is_ignored(tmp_path, tmp_path / "node_modules" / "foo.js", cfg)
    # file outside root
    assert is_ignored(tmp_path, tmp_path.parent / "elsewhere" / "f.py", cfg)
