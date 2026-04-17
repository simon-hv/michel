from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

MICHEL_HOME = Path(os.environ.get("MICHEL_HOME", Path.home() / ".michel"))
CONFIG_PATH = MICHEL_HOME / "config.toml"
REGISTRY_PATH = MICHEL_HOME / "registry.db"
QDRANT_DIR = MICHEL_HOME / "qdrant"
QDRANT_STORAGE = QDRANT_DIR / "storage"
QDRANT_BIN = MICHEL_HOME / "bin" / "qdrant"
LOG_DIR = MICHEL_HOME / "logs"


@dataclass
class Config:
    qdrant_host: str = "127.0.0.1"
    qdrant_port: int = 6333
    embedding_model: str = "jinaai/jina-embeddings-v2-base-code"
    embedding_dim: int = 768
    max_chunk_tokens: int = 400
    min_chunk_tokens: int = 40
    debounce_ms: int = 500
    ignored_extensions: list[str] = field(
        default_factory=lambda: [
            ".png", ".jpg", ".jpeg", ".gif", ".webp", ".ico", ".svg",
            ".pdf", ".zip", ".tar", ".gz", ".bz2", ".xz", ".7z",
            ".exe", ".dll", ".so", ".dylib", ".o", ".a", ".class",
            ".pyc", ".pyo", ".woff", ".woff2", ".ttf", ".eot",
            ".mp3", ".mp4", ".mov", ".avi", ".wav",
            ".lock", ".min.js", ".min.css",
        ]
    )
    ignored_dirs: list[str] = field(
        default_factory=lambda: [
            ".git", "node_modules", ".venv", "venv", "__pycache__",
            ".mypy_cache", ".pytest_cache", ".ruff_cache", ".next",
            "dist", "build", "target", ".idea", ".vscode",
        ]
    )
    ignored_filenames: list[str] = field(
        default_factory=lambda: [
            # Lockfiles — huge, generated, not useful for search
            "pnpm-lock.yaml", "package-lock.json", "npm-shrinkwrap.json",
            "bun.lockb", "yarn.lock", "composer.lock", "Gemfile.lock",
            "Cargo.lock", "poetry.lock", "Pipfile.lock", "flake.lock",
            "mix.lock", "pubspec.lock", "go.sum",
            # OS / editor noise
            ".DS_Store", "Thumbs.db", ".gitkeep", ".keep",
            # Large compiled assets that sometimes ship in-repo
            "yarn-error.log",
        ]
    )


def load() -> Config:
    if not CONFIG_PATH.exists():
        return Config()
    with CONFIG_PATH.open("rb") as f:
        raw = tomllib.load(f)
    cfg = Config()
    for key, val in raw.items():
        if not hasattr(cfg, key):
            continue
        default = getattr(cfg, key)
        # Best-effort type check: refuse to silently accept a string for an int.
        if default is not None and not isinstance(val, type(default)):
            raise ValueError(
                f"{CONFIG_PATH}: `{key}` has wrong type "
                f"(expected {type(default).__name__}, got {type(val).__name__})."
            )
        setattr(cfg, key, val)
    return cfg


def ensure_dirs() -> None:
    MICHEL_HOME.mkdir(parents=True, exist_ok=True)
    QDRANT_DIR.mkdir(parents=True, exist_ok=True)
    QDRANT_STORAGE.mkdir(parents=True, exist_ok=True)
    (MICHEL_HOME / "bin").mkdir(parents=True, exist_ok=True)
    LOG_DIR.mkdir(parents=True, exist_ok=True)


def write_default_config() -> None:
    from michel._atomic import write_text_atomic

    ensure_dirs()
    if CONFIG_PATH.exists():
        return
    write_text_atomic(
        CONFIG_PATH,
        'qdrant_host = "127.0.0.1"\n'
        "qdrant_port = 6333\n"
        'embedding_model = "jinaai/jina-embeddings-v2-base-code"\n'
        "embedding_dim = 768\n"
        "max_chunk_tokens = 400\n"
        "min_chunk_tokens = 40\n"
        "debounce_ms = 500\n",
    )
