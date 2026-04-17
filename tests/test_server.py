from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import Any
from unittest.mock import patch

import pytest

from michel import registry
from michel.server import _make_preview, search_code


def test_preview_short_text_unchanged():
    assert _make_preview("def f(): return 1") == "def f(): return 1"


def test_preview_cuts_on_newline_boundary():
    text = "\n".join(f"line {i}" for i in range(100))
    preview = _make_preview(text, max_chars=80)
    assert len(preview) <= 90  # accommodate "\n…" suffix
    assert preview.endswith("…")
    # Should not end mid-word if a newline is available.
    body = preview.rstrip("…").rstrip()
    assert "\n" in body or len(body) <= 40


def test_preview_adds_ellipsis_marker():
    text = "x" * 1000
    preview = _make_preview(text, max_chars=200)
    assert preview.endswith("…")
    assert len(preview) <= 210


@dataclass
class _FakeHit:
    id: str
    score: float
    payload: dict[str, Any]


@pytest.fixture
def _one_hit_project(tmp_path, monkeypatch):
    root = tmp_path / "proj"
    root.mkdir()
    monkeypatch.chdir(root)
    project = registry.register_project(root)

    def _fake_search(collection, vec, k=10, filter_eq=None):
        body = "\n".join(f"line {i}: the quick brown fox" for i in range(30))
        return [
            _FakeHit(
                id="chunk-1",
                score=0.87,
                payload={
                    "file_path": "src/a.py",
                    "abs_path": str(root / "src" / "a.py"),
                    "start_line": 1,
                    "end_line": 30,
                    "symbol": "foo",
                    "language": "python",
                    "text": body,
                },
            )
        ]

    monkeypatch.setattr("michel.server.qdrant.search", _fake_search)
    monkeypatch.setattr("michel.server.embed_one", lambda q: [0.0] * 768)
    return project


def test_search_code_returns_preview_by_default(_one_hit_project):
    result = asyncio.run(search_code("fox", include_text=False))
    assert len(result) == 1
    hit = result[0]
    assert "preview" in hit
    assert "text" not in hit
    assert hit["file_path"] == "src/a.py"
    assert hit["symbol"] == "foo"
    assert hit["score"] == 0.87
    # Preview is shorter than the full chunk
    assert len(hit["preview"]) < 30 * 40


def test_search_code_returns_full_text_when_requested(_one_hit_project):
    result = asyncio.run(search_code("fox", include_text=True))
    hit = result[0]
    assert "preview" in hit
    assert "text" in hit
    assert hit["text"].count("\n") >= 25
    # The full text is materially longer than the preview.
    assert len(hit["text"]) > len(hit["preview"])


def test_search_code_default_k_is_five(_one_hit_project):
    captured = {}

    def _spy_search(collection, vec, k=10, filter_eq=None):
        captured["k"] = k
        return []

    with patch("michel.server.qdrant.search", _spy_search):
        asyncio.run(search_code("anything"))

    assert captured["k"] == 5


def test_search_code_clamps_large_k(_one_hit_project):
    captured = {}

    def _spy_search(collection, vec, k=10, filter_eq=None):
        captured["k"] = k
        return []

    with patch("michel.server.qdrant.search", _spy_search):
        asyncio.run(search_code("anything", k=99999))

    assert captured["k"] == 50


def test_search_code_drops_low_score_noise(tmp_path, monkeypatch):
    root = tmp_path / "proj"
    root.mkdir()
    monkeypatch.chdir(root)
    registry.register_project(root)

    def _fake_search(collection, vec, k=10, filter_eq=None):
        payload = {
            "file_path": "README.md",
            "abs_path": str(root / "README.md"),
            "start_line": 1,
            "end_line": 2,
            "symbol": None,
            "language": "markdown",
            "text": "# Heading\n",
        }
        return [
            _FakeHit(id="keep", score=0.72, payload=payload),
            _FakeHit(id="drop-high", score=0.39, payload=payload),
            _FakeHit(id="drop-low", score=0.12, payload=payload),
        ]

    monkeypatch.setattr("michel.server.qdrant.search", _fake_search)
    monkeypatch.setattr("michel.server.embed_one", lambda q: [0.0] * 768)

    result = asyncio.run(search_code("lolilol"))
    assert [h["score"] for h in result] == [0.72]
