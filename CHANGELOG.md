# Changelog

All notable changes will go here. Dates in `YYYY-MM-DD`. Semver.

## [0.1.0] — 2026-04-17

First public release.

### Token efficiency

- `search_code` now returns a `preview` field (~240 chars) by default instead of the full
  chunk text. Pair it with `Read` when you need more context, or pass `include_text=True`
  to get the full chunk inline. Typical savings: 50-70% of per-call tokens.
- Default `k` for `search_code` lowered from 10 to 5. Still clamped at 50.
- MCP tool docstrings trimmed. The CLAUDE.md / AGENTS.md injected block is shorter too.

### Security

- **Qdrant binary verified by pinned SHA-256.** `michel daemon install` aborts on checksum
  mismatch. Override via `MICHEL_QDRANT_SHA256=<hex>` when bumping versions locally.
- **Atomic writes with backup** for every user-owned config file Michel modifies
  (`~/.claude.json`, `~/.codex/config.toml`, project-local `.claude/settings.json`,
  `CLAUDE.md`, `AGENTS.md`). A `.michel-bak` copy is written on first modification.
- **Parse-error abort** on `~/.claude.json` / `~/.codex/config.toml`: Michel refuses to
  overwrite a file it couldn't parse. Previously a transient JSON corruption would be
  silently replaced with the Michel-only stub, losing the rest of the file.
- **Tarball extraction** uses `tarfile` `data_filter` (Python 3.12+) as defense-in-depth.

### Fixed

- **Indexer/Qdrant drift.** `michel index` now detects a missing Qdrant collection with stale
  SQLite hashes and re-indexes rather than silently reporting "all skipped".
- **Oversized symbol chunking.** `_split_oversized` previously dropped content *between*
  nested children (class-level statements between methods). Now emits gap chunks so nothing
  is lost.
- **Hook `$CLAUDE_FILE_PATHS`.** Left unquoted so the shell word-splits multiple edits
  correctly; `index-file` now accepts multiple path arguments.
- **Registry concurrency.** `PRAGMA busy_timeout = 5000` + `journal_mode = WAL` prevent
  `database is locked` when the watcher and manual `michel index` run concurrently.
- **Registry migrations.** Versioned via `PRAGMA user_version`; existing users pick up new
  columns on next run instead of silently running an old schema.
- **CLI `rm`.** Unknown project id now returns exit 1 with a readable message instead of a
  Python traceback.
- **`_resolve_project` / `index-file`.** Paths outside the registered project root are
  silently skipped instead of crashing with `ValueError`.

### Added

- `michel._atomic` module — `write_text_atomic`, `write_json_atomic`, `read_json_strict`.
- `warmup()` in the embedder, called by the MCP server on startup so the first
  `search_code` query doesn't pay a 10 s+ cold-load cost on the event loop.
- Async handlers for every MCP tool; blocking work is dispatched via `asyncio.to_thread`.
- Bounded `k` / `limit` on all LLM-facing tools.
- `/opt/homebrew/bin` added to the launchd plist PATH for Apple Silicon.
- Expanded test suite: `test_atomic`, `test_block_replace`, `test_chunker_gaps`,
  `test_claude_code_safety`, `test_cli_safety`, `test_indexer_safety`, `test_migrations`.
- `LICENSE`, `CONTRIBUTING.md`, `SECURITY.md`, this `CHANGELOG.md`.

### Added (initial release)

- MCP stdio server with `search_code`, `index_status`, `reindex`.
- Tree-sitter chunking (38 languages) with symbol-aware splits and a line-based fallback.
- Local embeddings via fastembed (`jinaai/jina-embeddings-v2-base-code`, ONNX, CPU).
- Qdrant storage as a native binary (no Docker), one collection per project.
- Watchdog-based re-index with debounced file events.
- launchd auto-install for both Qdrant and the Michel watcher daemon.
- Claude Code and Codex config patching (`~/.claude.json`, `~/.codex/config.toml`,
  per-project `.claude/settings.json`, `CLAUDE.md`, `AGENTS.md`).
- SQLite project registry with WAL mode and versioned migrations.
