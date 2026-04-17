# Contributing

Thanks for your interest. Michel is small on purpose — the goal is a tool you can read
end-to-end in an afternoon. Keep patches in that spirit.

## Dev setup

```bash
git clone https://github.com/simon-hv/michel
cd michel
uv venv --python 3.12
source .venv/bin/activate
uv pip install -e ".[dev,llm]"
pytest                       # no Qdrant needed for the unit suite
ruff check
```

`ruff format` is not run by CI; please mimic the surrounding style rather than auto-reformatting
unrelated files in your PR.

## Ground rules

- **One concern per PR.** "Fix bug X" is a PR; "fix bug X and also rename Y and refactor Z"
  is three.
- **No barrel re-exports.** Import from the concrete module.
- **No drive-by refactors** of files your patch doesn't already touch.
- **Atomic writes for anything under `~/`.** If you modify a user-owned file, go through
  `michel._atomic.write_text_atomic` / `write_json_atomic` with `backup=True`. We will never
  trade correctness for a shorter diff on dotfile handling.
- **Tests for behavior, not implementation.** If you add a code path, add a test that fails
  without it.

## What we're happy to accept

- Linux `bootstrap/install.py` code path (systemd unit generator + binary download).
- Additional integrations (Cursor, Cline, Zed) behind the same
  `integrations.<agent>.install_for_project(project)` contract.
- Language coverage in `indexer/chunker.py` — new entries in `EXT_TO_LANG` / `SYMBOL_KINDS`
  with a test in `tests/test_chunker.py` showing symbol names are extracted.
- Additional payload indexes on Qdrant if you have a real query pattern that needs them.

## What we're unlikely to merge

- A new embedding backend unless it ships fully local and is ONNX-compatible.
- Anything that adds a network round-trip to the MCP tool hot path.
- "Rewrite in X" PRs.

## Bumping the pinned Qdrant version

`src/michel/bootstrap/install.py` pins SHA-256 per arch. When upgrading `QDRANT_VERSION`:

```bash
V=v1.18.0  # target version
for arch in aarch64-apple-darwin x86_64-apple-darwin; do
  url="https://github.com/qdrant/qdrant/releases/download/${V}/qdrant-${arch}.tar.gz"
  curl -fsSL "$url" | shasum -a 256 | awk -v a="$arch" '{print a": "$1}'
done
```

Paste the values into `QDRANT_CHECKSUMS`. Do **not** accept a checksum you haven't computed
yourself from a fresh download.

If you need to install a Qdrant build whose checksum isn't pinned (e.g. you're testing a new
version locally), set `MICHEL_QDRANT_SHA256=<hex>` in your shell before `michel daemon install`.

## Linux systemd sample

Untested in CI, provided as a starting point. Run under your user, not root.

```ini
# ~/.config/systemd/user/michel-daemon.service
[Unit]
Description=Michel code indexer watcher
After=michel-qdrant.service
Requires=michel-qdrant.service

[Service]
Type=simple
Environment=MICHEL_HOME=%h/.michel
ExecStart=%h/.local/bin/michel-daemon
Restart=on-failure
RestartSec=3

[Install]
WantedBy=default.target
```

```bash
systemctl --user daemon-reload
systemctl --user enable --now michel-daemon
```

A companion `michel-qdrant.service` that runs `~/.michel/bin/qdrant --config-path
~/.michel/qdrant/config.yaml` completes the picture.

## Release flow

1. Bump `version` in `pyproject.toml` and `src/michel/__init__.py`.
2. Update `CHANGELOG.md` with a new section dated today.
3. Tag `vX.Y.Z` and push.
4. CI (when it exists) will build the wheel and publish. Until then, `uv build && twine
upload dist/*`.

## Reporting bugs

Minimum viable bug report:

- `michel --version`
- `michel daemon status`
- the command that failed and the full stderr
- `~/.michel/logs/daemon.err.log` tail, if relevant

Security issues: see [SECURITY.md](SECURITY.md) — do not open a public issue.
