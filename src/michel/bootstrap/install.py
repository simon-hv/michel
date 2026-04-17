from __future__ import annotations

import hashlib
import io
import os
import platform
import plistlib
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path

import httpx
from rich.console import Console

from michel._atomic import write_text_atomic
from michel.config import (
    LOG_DIR,
    MICHEL_HOME,
    QDRANT_BIN,
    QDRANT_DIR,
    QDRANT_STORAGE,
    ensure_dirs,
    load,
    write_default_config,
)

QDRANT_VERSION = "v1.17.1"
LAUNCH_AGENTS = Path.home() / "Library" / "LaunchAgents"
LABEL_QDRANT = "com.michel.qdrant"
LABEL_DAEMON = "com.michel.daemon"

# Pinned SHA-256 of Qdrant release tarballs. Qdrant does not publish a
# SHA256SUMS file with its releases, so we pin the values computed locally
# and commit them here. When bumping QDRANT_VERSION, also update these.
QDRANT_CHECKSUMS: dict[str, str] = {
    "aarch64-apple-darwin": "adf795d7c2ac9d93677517fd58b119e9bb5bc8fc5143ac9b581a6f8264def8da",
    "x86_64-apple-darwin": "d7308c504afa58eb4aa2bd0c655252c324aea04891ac079b6b8764b33fa7dc15",
}

console = Console()


def _supported_arch() -> str:
    system = platform.system()
    machine = platform.machine()
    if system != "Darwin":
        raise RuntimeError(
            f"Auto-install supports macOS only for now (got {system}). "
            "Install Qdrant manually and configure ~/.michel/config.toml. "
            "See README for Linux manual setup."
        )
    if machine == "arm64":
        return "aarch64-apple-darwin"
    if machine in ("x86_64", "amd64"):
        return "x86_64-apple-darwin"
    raise RuntimeError(f"Unsupported macOS architecture: {machine}")


def _qdrant_download_url() -> str:
    return f"https://github.com/qdrant/qdrant/releases/download/{QDRANT_VERSION}/qdrant-{_supported_arch()}.tar.gz"


def _verify_sha256(data: bytes, expected: str) -> None:
    got = hashlib.sha256(data).hexdigest()
    if got != expected:
        raise RuntimeError(
            f"Qdrant tarball SHA-256 mismatch.\n"
            f"  expected: {expected}\n"
            f"  got:      {got}\n"
            f"Refusing to install. If you trust the download, update QDRANT_CHECKSUMS in "
            f"src/michel/bootstrap/install.py and re-run."
        )


def _safe_extract_qdrant(tar_bytes: bytes) -> None:
    """Extract just the `qdrant` binary from the tarball into QDRANT_BIN.parent.

    Uses tarfile's `data` filter (Python 3.12+) as defense-in-depth against
    path traversal, even though we flatten the member name ourselves.
    """
    with tarfile.open(fileobj=io.BytesIO(tar_bytes), mode="r:gz") as tar:
        members = [m for m in tar.getmembers() if Path(m.name).name == "qdrant" and m.isfile()]
        if not members:
            raise RuntimeError("No `qdrant` binary inside archive.")
        member = members[0]
        member.name = "qdrant"  # flatten path
        kwargs = {}
        if hasattr(tarfile, "data_filter"):
            kwargs["filter"] = "data"
        tar.extract(member, QDRANT_BIN.parent, **kwargs)


def _download_qdrant() -> None:
    if QDRANT_BIN.exists():
        console.print(f"[yellow]Qdrant binary already present at[/yellow] {QDRANT_BIN}")
        return
    arch = _supported_arch()
    expected_sha = os.environ.get("MICHEL_QDRANT_SHA256") or QDRANT_CHECKSUMS.get(arch)
    if not expected_sha:
        raise RuntimeError(
            f"No pinned SHA-256 for Qdrant {QDRANT_VERSION} on {arch}. "
            f"Set MICHEL_QDRANT_SHA256=<hex> after verifying the tarball yourself."
        )

    url = _qdrant_download_url()
    console.print(f"Downloading Qdrant {QDRANT_VERSION}: {url}")
    with httpx.Client(follow_redirects=True, timeout=120.0) as client:
        resp = client.get(url)
        resp.raise_for_status()
        data = resp.content

    _verify_sha256(data, expected_sha)
    _safe_extract_qdrant(data)
    QDRANT_BIN.chmod(0o755)
    console.print(f"[green]Installed[/green] Qdrant at {QDRANT_BIN} (sha256 verified)")


def _write_qdrant_config() -> Path:
    cfg_path = QDRANT_DIR / "config.yaml"
    app_cfg = load()
    content = (
        f"storage:\n"
        f"  storage_path: {QDRANT_STORAGE}\n"
        f"  snapshots_path: {QDRANT_DIR}/snapshots\n"
        f"  on_disk_payload: true\n"
        f"\n"
        f"service:\n"
        f"  host: {app_cfg.qdrant_host}\n"
        f"  http_port: {app_cfg.qdrant_port}\n"
        f"  grpc_port: {app_cfg.qdrant_port + 1}\n"
        f"  enable_cors: false\n"
        f"\n"
        f"log_level: INFO\n"
        f"\n"
        f"telemetry_disabled: true\n"
    )
    write_text_atomic(cfg_path, content)
    return cfg_path


def _daemon_entrypoint() -> str:
    """Absolute path to the michel-daemon script installed in the active venv."""
    exe = shutil.which("michel-daemon")
    if exe and Path(exe).exists() and os.access(exe, os.X_OK):
        return exe
    candidate = Path(sys.executable).parent / "michel-daemon"
    if candidate.exists() and os.access(candidate, os.X_OK):
        return str(candidate)
    raise RuntimeError(
        "Cannot locate an executable `michel-daemon`. "
        "Install the package with `pipx install -e .` or `uv tool install -e .` "
        "and re-run `michel daemon install`."
    )


def _plist_path_env() -> str:
    """PATH string for the launchd plist. Adds Homebrew locations on macOS so
    subprocesses spawned by the daemon (e.g. future git invocations) resolve.
    """
    entries = [str(Path(sys.executable).parent), "/opt/homebrew/bin", "/usr/local/bin", "/usr/bin", "/bin"]
    return ":".join(entries)


def _write_plist(label: str, program: list[str], log_stem: str) -> Path:
    LAUNCH_AGENTS.mkdir(parents=True, exist_ok=True)
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    plist = {
        "Label": label,
        "ProgramArguments": program,
        "RunAtLoad": True,
        "KeepAlive": True,
        "StandardOutPath": str(LOG_DIR / f"{log_stem}.log"),
        "StandardErrorPath": str(LOG_DIR / f"{log_stem}.err.log"),
        "EnvironmentVariables": {
            "MICHEL_HOME": str(MICHEL_HOME),
            "PATH": _plist_path_env(),
        },
    }
    path = LAUNCH_AGENTS / f"{label}.plist"
    with path.open("wb") as f:
        plistlib.dump(plist, f)
    return path


def _launchctl(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["launchctl", *args], capture_output=True, text=True)


def _is_loaded(label: str) -> bool:
    r = _launchctl("list", label)
    return r.returncode == 0


def _load(plist: Path) -> None:
    _launchctl("unload", str(plist))  # best-effort
    r = _launchctl("load", "-w", str(plist))
    if r.returncode != 0:
        raise RuntimeError(f"launchctl load {plist.name} failed: {r.stderr.strip() or r.stdout.strip()}")


def _unload(plist: Path) -> None:
    r = _launchctl("unload", "-w", str(plist))
    if r.returncode != 0:
        msg = r.stderr.strip() or r.stdout.strip()
        # Not-loaded is fine; anything else we surface.
        if msg and "could not find" not in msg.lower() and "not loaded" not in msg.lower():
            console.print(f"[yellow]launchctl unload {plist.name}:[/yellow] {msg}")


def install() -> None:
    """Download Qdrant binary and install both launchd services (inactive until start)."""
    ensure_dirs()
    write_default_config()
    _daemon_entrypoint()  # fail fast if the script isn't installed
    _download_qdrant()
    cfg_path = _write_qdrant_config()
    qdrant_plist = _write_plist(
        LABEL_QDRANT,
        [str(QDRANT_BIN), "--config-path", str(cfg_path)],
        "qdrant",
    )
    daemon_plist = _write_plist(
        LABEL_DAEMON,
        [_daemon_entrypoint()],
        "daemon",
    )
    console.print(f"[green]Wrote[/green] {qdrant_plist}")
    console.print(f"[green]Wrote[/green] {daemon_plist}")
    console.print("Run [bold]michel daemon start[/bold] to load both services.")


def start() -> None:
    qdrant_plist = LAUNCH_AGENTS / f"{LABEL_QDRANT}.plist"
    daemon_plist = LAUNCH_AGENTS / f"{LABEL_DAEMON}.plist"
    if not qdrant_plist.exists() or not daemon_plist.exists():
        console.print("[red]Services not installed.[/red] Run `michel daemon install` first.")
        raise SystemExit(1)
    _load(qdrant_plist)
    _load(daemon_plist)
    console.print("[green]Loaded[/green] com.michel.qdrant and com.michel.daemon")


def stop() -> None:
    for label in (LABEL_DAEMON, LABEL_QDRANT):
        plist = LAUNCH_AGENTS / f"{label}.plist"
        if plist.exists():
            _unload(plist)
            console.print(f"[green]Unloaded[/green] {label}")


def uninstall(purge: bool = False) -> None:
    """Remove launchd services, Qdrant binary, and optionally all data.

    Always:
      - unload + delete both plists
      - remove the michel MCP entry from ~/.claude.json and ~/.codex/config.toml
      - strip michel hooks from each registered project's .claude/settings.json
    With purge=True:
      - wipe ~/.michel/ entirely (binary, config, Qdrant data, registry, logs)

    CLAUDE.md / AGENTS.md are deliberately never touched — the block is inert
    once hooks + MCP server are gone.
    """
    from michel import registry
    from michel.integrations import claude_code, codex

    for label in (LABEL_DAEMON, LABEL_QDRANT):
        plist = LAUNCH_AGENTS / f"{label}.plist"
        if plist.exists():
            _unload(plist)
            plist.unlink()
            console.print(f"[green]Removed[/green] {plist}")

    try:
        projects = registry.list_projects()
    except Exception:
        projects = []
    for p in projects:
        claude_code.uninstall_project_hooks(p)
        console.print(f"[green]Cleaned hooks[/green] in {p.root_path}")

    claude_code.unregister_user_mcp_server()
    codex.unregister_user_mcp_server()
    console.print("[green]Removed[/green] michel from ~/.claude.json and ~/.codex/config.toml")

    if purge:
        if MICHEL_HOME.exists():
            shutil.rmtree(MICHEL_HOME)
            console.print(f"[green]Purged[/green] {MICHEL_HOME}")
    else:
        console.print(
            f"[yellow]Kept[/yellow] {MICHEL_HOME} "
            f"(registry, Qdrant data). Pass --purge to wipe it too."
        )


def status() -> None:
    for label in (LABEL_QDRANT, LABEL_DAEMON):
        loaded = _is_loaded(label)
        marker = "[green]running[/green]" if loaded else "[red]stopped[/red]"
        console.print(f"{label}: {marker}")

    try:
        app_cfg = load()
        resp = httpx.get(f"http://{app_cfg.qdrant_host}:{app_cfg.qdrant_port}/readyz", timeout=2.0)
        if resp.status_code == 200:
            console.print(f"[green]Qdrant HTTP OK[/green] at {app_cfg.qdrant_host}:{app_cfg.qdrant_port}")
        else:
            console.print(f"[yellow]Qdrant HTTP returned {resp.status_code}[/yellow]")
    except httpx.HTTPError as e:
        console.print(f"[yellow]Qdrant HTTP unreachable:[/yellow] {e}")
