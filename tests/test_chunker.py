from __future__ import annotations

from pathlib import Path

from michel.indexer.chunker import chunk_file, language_for


def test_language_detection():
    assert language_for(Path("foo.py")) == "python"
    assert language_for(Path("foo.ts")) == "typescript"
    assert language_for(Path("foo.rs")) == "rust"
    assert language_for(Path("foo.unknownext")) is None


def test_chunk_python_produces_symbol_chunks(tmp_path: Path):
    src = tmp_path / "m.py"
    src.write_text(
        '''
def login(user, password):
    """Authenticate."""
    if verify(user, password):
        return issue_token(user)
    return None


class AuthManager:
    def __init__(self):
        self.sessions = {}

    def start(self, user):
        self.sessions[user] = True
'''.strip()
    )
    chunks = chunk_file(src)
    assert chunks, "expected at least one chunk"
    symbols = {c.symbol for c in chunks if c.symbol}
    assert "login" in symbols
    assert "AuthManager" in symbols


def test_chunk_unknown_extension_falls_back_to_lines(tmp_path: Path):
    src = tmp_path / "data.weirdfmt"
    src.write_text("\n".join(f"row {i}" for i in range(120)))
    chunks = chunk_file(src)
    assert chunks
    assert all(c.kind == "line" for c in chunks)
    # Overlapping line chunks should cover the whole file.
    covered = set()
    for c in chunks:
        covered.update(range(c.start_line, c.end_line + 1))
    assert covered == set(range(1, 121))


def test_chunk_empty_file(tmp_path: Path):
    src = tmp_path / "empty.py"
    src.write_text("")
    assert chunk_file(src) == []


def test_chunk_oversized_class_splits(tmp_path: Path):
    # Build a class that's obviously bigger than max_chunk_tokens
    big_body = "\n    ".join([f"self.x{i} = {i}" for i in range(400)])
    src = tmp_path / "big.py"
    src.write_text(
        f'''
class Big:
    def __init__(self):
        {big_body}

    def method_a(self):
        return 1

    def method_b(self):
        return 2
'''
    )
    chunks = chunk_file(src, max_chunk_tokens=200)
    # Should produce multiple chunks, not one massive one
    assert len(chunks) > 1
    # Individual chunks should be within budget (chars ~ 4 * tokens)
    assert max(len(c.text) for c in chunks) <= 200 * 4 + 200  # small slack
