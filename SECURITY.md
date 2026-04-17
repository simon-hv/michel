# Security

Michel runs in your home directory, touches dotfiles you rely on, downloads and executes a
native binary, and exposes MCP tools that any agent you connect can call. That's a real
footprint. This document covers the threat model and how to report problems.

## Threat model

### In scope

- **Tampering with Michel's own writes.** Corruption of `~/.claude.json`, `~/.codex/config.toml`,
  `~/.michel/registry.db`, project-local `.claude/settings.json`, `CLAUDE.md`, or `AGENTS.md`.
  Every such write is atomic (`tmp + os.replace`) and backs up the pre-existing file before the
  first modification (`.michel-bak`). Parse errors halt the operation — we will not overwrite a
  JSON/TOML file we couldn't read.
- **Qdrant binary integrity.** The installer pins a per-arch SHA-256 of the release tarball in
  `src/michel/bootstrap/install.py::QDRANT_CHECKSUMS`. A mismatch aborts the install.
  Override (e.g. during a version bump) via `MICHEL_QDRANT_SHA256=<hex>`, which we recommend
  setting only from a checksum you computed locally.
- **Hook-supplied file paths.** `PostToolUse` hooks are invoked by Claude Code with
  `$CLAUDE_FILE_PATHS`. The CLI re-checks that each file path resolves inside the project root
  before touching it, and logs+skips anything outside. Malformed paths cannot make `index-file`
  write outside the registered project tree.
- **Malicious tarball contents.** `bootstrap.install._safe_extract_qdrant` extracts the single
  expected member with a flattened name and applies `tarfile` `data_filter` (Python 3.12+) as
  defense-in-depth.
- **LLM-supplied tool arguments.** `k` arguments to MCP tools are clamped.

### Not in scope

- A malicious MCP **client** you configured yourself. Michel will happily index whatever you
  register and answer queries from any agent that can reach the MCP stdio socket — which is
  exactly the point. If you share `~/.michel` across users on a multi-tenant machine, the
  blast radius is the whole index. Don't.
- Supply-chain attacks on `fastembed`, `qdrant-client`, `tree-sitter`, etc. Standard PyPI/npm
  problems; we pin minor-version floors, not exact versions. Use `pip-audit` or equivalent if
  that matters for your deployment.
- Binary data at rest. Qdrant storage and the SQLite registry are not encrypted. FileVault is
  strongly recommended on macOS.

### Explicit non-goals

- Sandboxing the Qdrant process. It runs as your user under launchd, bound to `127.0.0.1`.
- Authentication on the MCP server. It's stdio-only; if you expose it over a socket, that's
  on you.

## Reporting a vulnerability

Please do **not** open a public GitHub issue for security reports.

Email: **simon12100@pm.me** with `[michel-security]` in the subject, including:

- a minimal reproduction or PoC,
- the impact you believe the issue has,
- your suggested severity.

Response target: within 7 days. If the report involves data loss or remote execution we'll
move faster. If the report is about Qdrant or fastembed themselves, please file upstream; we
can coordinate disclosure if it affects Michel's packaging.

## Disclosure timeline

We aim for:

- 7 days to acknowledge
- 30 days to fix (or to publish a concrete mitigation)
- coordinated disclosure via `CHANGELOG.md` once a fixed release is out

## Hardening checklist for your own installation

- Keep `~/.michel/` on an encrypted filesystem (FileVault / LUKS).
- Review `~/.claude.json` and `~/.codex/config.toml` after the first `michel init`; confirm
  the `command` path under `mcpServers.michel` is the one you expect.
- Back up `~/.michel/registry.db` before running `michel daemon uninstall --purge`.
