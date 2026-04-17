from __future__ import annotations

import contextlib
import json
import os
from pathlib import Path


class ConfigParseError(RuntimeError):
    """Raised when we refuse to overwrite a config file we couldn't parse."""


def write_text_atomic(path: Path, content: str, backup: bool = False) -> None:
    """Write `content` to `path` atomically.

    Uses a sibling tmp file + `os.replace` so a crash mid-write cannot truncate
    the destination. If `backup=True` and the destination exists, a `.michel-bak`
    copy is written (once) before the first modification — useful for user-owned
    files like `~/.claude.json` where a mistake would cost real data.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    if backup and path.exists():
        bak = path.with_suffix(path.suffix + ".michel-bak")
        if not bak.exists():
            bak.write_bytes(path.read_bytes())
    tmp = path.with_name(f".{path.name}.michel-tmp.{os.getpid()}")
    try:
        tmp.write_text(content)
        os.replace(tmp, path)
    finally:
        if tmp.exists():
            with contextlib.suppress(OSError):
                tmp.unlink()


def read_json_strict(path: Path) -> dict:
    """Load JSON, raising ConfigParseError if the file exists but is malformed.

    Returning `{}` on parse errors is dangerous when the caller will re-serialize
    and overwrite — a transient corruption becomes permanent data loss. Callers
    that legitimately want "empty if missing or corrupt" can catch this.
    """
    if not path.exists():
        return {}
    raw = path.read_text()
    if not raw.strip():
        return {}
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as e:
        raise ConfigParseError(
            f"Refusing to overwrite {path}: file exists but is not valid JSON ({e}). "
            f"Fix or remove the file and re-run."
        ) from e
    if not isinstance(data, dict):
        raise ConfigParseError(
            f"Refusing to overwrite {path}: expected a JSON object at the top level."
        )
    return data


def write_json_atomic(path: Path, data: dict, backup: bool = False) -> None:
    write_text_atomic(path, json.dumps(data, indent=2) + "\n", backup=backup)
