from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from tree_sitter import Node, Parser
from tree_sitter_language_pack import get_language

# Heuristic: characters per token for BPE tokenizers on code ≈ 3.5-4.
CHARS_PER_TOKEN = 4


EXT_TO_LANG: dict[str, str] = {
    ".py": "python",
    ".pyi": "python",
    ".ts": "typescript",
    ".tsx": "tsx",
    ".js": "javascript",
    ".jsx": "javascript",
    ".mjs": "javascript",
    ".cjs": "javascript",
    ".go": "go",
    ".rs": "rust",
    ".java": "java",
    ".kt": "kotlin",
    ".kts": "kotlin",
    ".c": "c",
    # `.h` is ambiguous between C and C++; default to cpp grammar which also parses
    # C headers correctly in practice, while the opposite is false.
    ".h": "cpp",
    ".cpp": "cpp",
    ".cxx": "cpp",
    ".cc": "cpp",
    ".hpp": "cpp",
    ".hxx": "cpp",
    ".cs": "csharp",
    ".rb": "ruby",
    ".php": "php",
    ".swift": "swift",
    ".scala": "scala",
    ".sh": "bash",
    ".bash": "bash",
    ".zsh": "bash",
    ".lua": "lua",
    ".r": "r",
    ".ml": "ocaml",
    ".elm": "elm",
    ".ex": "elixir",
    ".exs": "elixir",
    ".erl": "erlang",
    ".hs": "haskell",
    ".clj": "clojure",
    ".sol": "solidity",
    ".dart": "dart",
    ".md": "markdown",
    ".html": "html",
    ".htm": "html",
    ".css": "css",
    ".scss": "scss",
    ".sql": "sql",
    ".yaml": "yaml",
    ".yml": "yaml",
    ".toml": "toml",
    ".json": "json",
}

# Tree-sitter node types worth treating as chunk boundaries.
SYMBOL_KINDS: set[str] = {
    # python / many languages
    "function_definition",
    "function_declaration",
    "method_definition",
    "method_declaration",
    "class_definition",
    "class_declaration",
    "interface_declaration",
    "struct_item",
    "impl_item",
    "trait_item",
    "enum_item",
    "type_alias",
    "module_definition",
    "const_declaration",
    # JS/TS
    "lexical_declaration",
    "variable_declaration",
    "export_statement",
    # Go
    "func_declaration",
    "type_declaration",
    # Markdown
    "atx_heading",
    "setext_heading",
    "section",
}


@dataclass
class Chunk:
    text: str
    start_line: int  # 1-indexed, inclusive
    end_line: int    # 1-indexed, inclusive
    symbol: str | None
    kind: str  # "symbol" | "block" | "line" | "file"


@lru_cache(maxsize=32)
def _parser_for(lang: str) -> Parser | None:
    try:
        language = get_language(lang)
    except Exception:
        return None
    return Parser(language)


def language_for(path: Path) -> str | None:
    return EXT_TO_LANG.get(path.suffix.lower())


def chunk_file(path: Path, max_chunk_tokens: int = 400, min_chunk_tokens: int = 40) -> list[Chunk]:
    try:
        source = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    if not source.strip():
        return []

    lang = language_for(path)
    parser = _parser_for(lang) if lang else None
    if parser is None:
        return _line_chunks(source, max_chunk_tokens)

    max_chars = max_chunk_tokens * CHARS_PER_TOKEN
    min_chars = min_chunk_tokens * CHARS_PER_TOKEN

    try:
        tree = parser.parse(source.encode("utf-8"))
    except Exception:
        return _line_chunks(source, max_chunk_tokens)

    src_bytes = source.encode("utf-8")
    raw = list(_walk_symbols(tree.root_node, src_bytes, max_chars))
    if not raw:
        return _line_chunks(source, max_chunk_tokens)
    return list(_merge_small(raw, min_chars))


def _walk_symbols(root: Node, src: bytes, max_chars: int):
    """Yield Chunk objects from a subtree, splitting oversized symbols."""
    for node in root.children:
        if node.type in SYMBOL_KINDS:
            text = src[node.start_byte : node.end_byte].decode("utf-8", errors="replace")
            symbol = _symbol_name(node, src)
            if len(text) <= max_chars:
                yield Chunk(
                    text=text,
                    start_line=node.start_point[0] + 1,
                    end_line=node.end_point[0] + 1,
                    symbol=symbol,
                    kind="symbol",
                )
            else:
                yield from _split_oversized(node, src, max_chars, symbol)
        else:
            # Recurse into non-symbol containers (module, program, etc.)
            has_symbol_descendant = any(c.type in SYMBOL_KINDS for c in node.children)
            if has_symbol_descendant:
                yield from _walk_symbols(node, src, max_chars)
            else:
                text = src[node.start_byte : node.end_byte].decode("utf-8", errors="replace")
                if text.strip():
                    if len(text) <= max_chars:
                        yield Chunk(
                            text=text,
                            start_line=node.start_point[0] + 1,
                            end_line=node.end_point[0] + 1,
                            symbol=None,
                            kind="block",
                        )
                    else:
                        yield from _split_by_lines_range(
                            text, node.start_point[0] + 1, max_chars
                        )


def _split_oversized(node: Node, src: bytes, max_chars: int, parent_symbol: str | None):
    """Oversized symbol: split by nested symbols while preserving any content
    that sits BETWEEN nested children (e.g. class-level statements between
    methods). Falls back to line-range splitting when no nested symbols exist.
    """
    nested: list[Node] = [c for c in node.children if c.type in SYMBOL_KINDS]
    if not nested:
        text = src[node.start_byte : node.end_byte].decode("utf-8", errors="replace")
        yield from _split_by_lines_range(text, node.start_point[0] + 1, max_chars, parent_symbol)
        return

    def _emit_gap(start_byte: int, start_line_0: int, end_byte: int) -> Iterable[Chunk]:
        if end_byte <= start_byte:
            return
        gap_text = src[start_byte:end_byte].decode("utf-8", errors="replace")
        if not gap_text.strip():
            return
        if len(gap_text) <= max_chars:
            yield Chunk(
                text=gap_text,
                start_line=start_line_0 + 1,
                # Approximate: rely on newline count in the slice.
                end_line=start_line_0 + 1 + gap_text.count("\n"),
                symbol=parent_symbol,
                kind="block",
            )
        else:
            yield from _split_by_lines_range(gap_text, start_line_0 + 1, max_chars, parent_symbol)

    # Header: node.start → first nested.start
    yield from _emit_gap(node.start_byte, node.start_point[0], nested[0].start_byte)

    for i, child in enumerate(nested):
        child_sym = _symbol_name(child, src)
        combined = f"{parent_symbol}.{child_sym}" if parent_symbol and child_sym else (child_sym or parent_symbol)
        text = src[child.start_byte : child.end_byte].decode("utf-8", errors="replace")
        if len(text) <= max_chars:
            yield Chunk(
                text=text,
                start_line=child.start_point[0] + 1,
                end_line=child.end_point[0] + 1,
                symbol=combined,
                kind="symbol",
            )
        else:
            yield from _split_oversized(child, src, max_chars, combined)

        # Gap: current child end → next child start (or node end for the last one)
        next_start = nested[i + 1].start_byte if i + 1 < len(nested) else node.end_byte
        yield from _emit_gap(child.end_byte, child.end_point[0], next_start)


def _split_by_lines_range(
    text: str, start_line: int, max_chars: int, symbol: str | None = None
):
    lines = text.splitlines(keepends=True)
    buf: list[str] = []
    buf_start = start_line
    current_len = 0
    line_no = start_line
    for line in lines:
        if current_len + len(line) > max_chars and buf:
            yield Chunk(
                text="".join(buf),
                start_line=buf_start,
                end_line=line_no - 1,
                symbol=symbol,
                kind="block",
            )
            buf = []
            current_len = 0
            buf_start = line_no
        buf.append(line)
        current_len += len(line)
        line_no += 1
    if buf:
        yield Chunk(
            text="".join(buf),
            start_line=buf_start,
            end_line=line_no - 1,
            symbol=symbol,
            kind="block",
        )


def _merge_small(chunks: list[Chunk], min_chars: int) -> list[Chunk]:
    """Merge consecutive small NON-SYMBOL chunks. Symbol chunks stay separate
    so each function/class remains its own searchable entity."""
    if not chunks:
        return []
    out: list[Chunk] = []
    buf: Chunk | None = None
    for c in chunks:
        if buf is None:
            buf = c
            continue
        both_non_symbol = buf.kind != "symbol" and c.kind != "symbol"
        small_enough = len(buf.text) < min_chars
        adjacent = c.start_line <= buf.end_line + 5
        if both_non_symbol and small_enough and adjacent:
            buf = Chunk(
                text=buf.text + ("\n" if not buf.text.endswith("\n") else "") + c.text,
                start_line=buf.start_line,
                end_line=c.end_line,
                symbol=buf.symbol or c.symbol,
                kind=buf.kind if buf.kind == c.kind else "block",
            )
        else:
            out.append(buf)
            buf = c
    if buf is not None:
        out.append(buf)
    return out


def _symbol_name(node: Node, src: bytes) -> str | None:
    # Try common field names.
    for field in ("name", "identifier"):
        child = node.child_by_field_name(field)
        if child is not None:
            return src[child.start_byte : child.end_byte].decode("utf-8", errors="replace")
    # Fallback: first identifier descendant at depth <= 2.
    for c in node.children:
        if c.type in ("identifier", "type_identifier", "property_identifier"):
            return src[c.start_byte : c.end_byte].decode("utf-8", errors="replace")
    return None


def _line_chunks(source: str, max_chunk_tokens: int) -> list[Chunk]:
    """Fallback chunking for unsupported languages: ~40 lines per chunk."""
    lines = source.splitlines(keepends=True)
    if not lines:
        return []
    # Approximate: max_chunk_tokens tokens ≈ 40 lines of code
    target_lines = max(20, min(60, max_chunk_tokens // 10))
    overlap = 3
    chunks: list[Chunk] = []
    i = 0
    while i < len(lines):
        end = min(i + target_lines, len(lines))
        text = "".join(lines[i:end])
        if text.strip():
            chunks.append(
                Chunk(
                    text=text,
                    start_line=i + 1,
                    end_line=end,
                    symbol=None,
                    kind="line",
                )
            )
        if end >= len(lines):
            break
        i = end - overlap
    return chunks
