from __future__ import annotations

from pathlib import Path

from michel.indexer.chunker import chunk_file


def test_oversized_class_preserves_inter_method_content(tmp_path: Path):
    """When a class is too big to fit as one chunk, content between methods
    (class-level statements, inner constants) must still make it into the index."""
    body_blow = "\n    ".join(f"x{i} = {i}" for i in range(300))  # forces oversize
    src = tmp_path / "m.py"
    src.write_text(
        f'''
class Big:
    """Class docstring."""
    {body_blow}

    UNIQUE_CLASS_CONSTANT = "marker-alpha"

    def method_a(self):
        return 1

    INTERSPERSED_MARKER = "marker-beta"

    def method_b(self):
        return 2

    trailing_class_attr = "marker-gamma"
'''
    )
    chunks = chunk_file(src, max_chunk_tokens=150)
    combined = "\n".join(c.text for c in chunks)
    assert "marker-alpha" in combined
    assert "marker-beta" in combined
    assert "marker-gamma" in combined
