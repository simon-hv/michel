<!-- michel:start -->
## Michel — Semantic Code Search

This project is indexed by **Michel** (MCP). Prefer its tools over raw grepping.

- `search_code(query)` — semantic code search. Use BEFORE `grep`/`glob`/reading dirs.
  Returns previews + file_path + line range; open with `Read` if you need more context.
- `index_status()` / `reindex()` — inspect / force rebuild.

Files edited by you or on disk are re-indexed automatically.
<!-- michel:end -->
