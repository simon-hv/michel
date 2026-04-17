from __future__ import annotations

import json
from pathlib import Path

import pytest

from michel._atomic import (
    ConfigParseError,
    read_json_strict,
    write_json_atomic,
    write_text_atomic,
)


def test_write_text_atomic_replaces(tmp_path: Path):
    target = tmp_path / "config.json"
    target.write_text("original")
    write_text_atomic(target, "new content")
    assert target.read_text() == "new content"


def test_write_text_atomic_creates_parent(tmp_path: Path):
    target = tmp_path / "sub" / "dir" / "file.txt"
    write_text_atomic(target, "hello")
    assert target.read_text() == "hello"


def test_write_text_atomic_backup(tmp_path: Path):
    target = tmp_path / "config.json"
    target.write_text("original")
    write_text_atomic(target, "new", backup=True)
    bak = target.with_suffix(target.suffix + ".michel-bak")
    assert bak.exists()
    assert bak.read_text() == "original"


def test_write_text_atomic_no_tmp_leftover(tmp_path: Path):
    target = tmp_path / "x.json"
    write_text_atomic(target, "v1")
    write_text_atomic(target, "v2")
    # No .michel-tmp files should remain in the directory.
    leftovers = [p.name for p in tmp_path.iterdir() if "michel-tmp" in p.name]
    assert leftovers == []


def test_read_json_strict_missing(tmp_path: Path):
    assert read_json_strict(tmp_path / "does-not-exist.json") == {}


def test_read_json_strict_empty(tmp_path: Path):
    p = tmp_path / "empty.json"
    p.write_text("")
    assert read_json_strict(p) == {}


def test_read_json_strict_valid(tmp_path: Path):
    p = tmp_path / "ok.json"
    p.write_text(json.dumps({"a": 1}))
    assert read_json_strict(p) == {"a": 1}


def test_read_json_strict_raises_on_malformed(tmp_path: Path):
    p = tmp_path / "bad.json"
    p.write_text("{not json")
    with pytest.raises(ConfigParseError):
        read_json_strict(p)


def test_read_json_strict_raises_on_non_object(tmp_path: Path):
    p = tmp_path / "arr.json"
    p.write_text("[1,2,3]")
    with pytest.raises(ConfigParseError):
        read_json_strict(p)


def test_write_json_atomic_roundtrip(tmp_path: Path):
    p = tmp_path / "data.json"
    write_json_atomic(p, {"k": "v"})
    assert json.loads(p.read_text()) == {"k": "v"}
