from __future__ import annotations

from pathlib import Path

import httpx
import typer
from rich.console import Console
from rich.table import Table

from michel import config, registry
from michel.config import load as load_config

app = typer.Typer(
    name="michel",
    help="Local-first semantic code search for AI coding agents, exposed via MCP.",
    no_args_is_help=True,
)
daemon_app = typer.Typer(help="Manage the background Qdrant + Michel daemon.")
app.add_typer(daemon_app, name="daemon")

console = Console()


def _assert_qdrant_reachable() -> None:
    cfg = load_config()
    url = f"http://{cfg.qdrant_host}:{cfg.qdrant_port}/readyz"
    try:
        httpx.get(url, timeout=2.0).raise_for_status()
    except httpx.HTTPError:
        console.print(
            f"[red]Qdrant is not reachable[/red] at {cfg.qdrant_host}:{cfg.qdrant_port}.\n"
            "Run [bold]michel daemon start[/bold] (or `michel daemon install` if this is the first time)."
        )
        raise typer.Exit(1) from None


def _print_index_summary(stats) -> None:
    bits = [f"[green]{stats.files_indexed} indexed[/green]"]
    if stats.files_skipped:
        bits.append(f"[dim]{stats.files_skipped} unchanged[/dim]")
    if stats.files_removed:
        bits.append(f"[yellow]{stats.files_removed} removed[/yellow]")
    bits.append(f"[cyan]{stats.chunks_written} chunks[/cyan]")
    console.print("  ".join(bits))
    if stats.errors:
        console.print(f"[red]{len(stats.errors)} error(s):[/red]")
        for e in stats.errors[:5]:
            console.print(f"  - {e}")
        if len(stats.errors) > 5:
            console.print(f"  ... and {len(stats.errors) - 5} more")


@app.command()
def init(
    path: Path | None = typer.Argument(None, help="Project root (defaults to cwd)."),
    name: str | None = typer.Option(None, "--name", "-n"),
    skip_index: bool = typer.Option(False, "--skip-index", help="Register without running a full index."),
    skip_config_patch: bool = typer.Option(False, "--skip-config-patch", help="Don't patch Claude/Codex configs."),
) -> None:
    """Register the current project and run a full index."""
    root = (path or Path.cwd()).resolve()
    if not root.is_dir():
        console.print(f"[red]Not a directory:[/red] {root}")
        raise typer.Exit(1)

    project = registry.register_project(root, name=name)
    console.print(f"[green]Registered[/green] {project.name} ({project.id}) at {project.root_path}")

    if not skip_config_patch:
        from michel._atomic import ConfigParseError
        from michel.integrations import claude_code, codex

        try:
            claude_code.install_for_project(project)
            codex.install_for_project(project)
        except ConfigParseError as e:
            console.print(f"[red]Aborting config patch:[/red] {e}")
            console.print(
                "[yellow]The project is still registered.[/yellow] Fix the file above and "
                "re-run `michel init --skip-index` to retry config patching."
            )
            raise typer.Exit(2) from e
        console.print("[green]Patched[/green] Claude Code + Codex configs")

    if not skip_index:
        _assert_qdrant_reachable()
        from michel.indexer.indexer import full_index

        stats = full_index(project)
        _print_index_summary(stats)
        console.print(
            "[dim]The watcher will pick up further changes automatically. "
            "Use `michel daemon status` to check.[/dim]"
        )


@app.command(name="list")
def list_cmd() -> None:
    """List registered projects."""
    projects = registry.list_projects()
    if not projects:
        console.print("[yellow]No projects registered.[/yellow] Run `michel init` in a project.")
        return
    table = Table(title="Registered projects")
    table.add_column("ID")
    table.add_column("Name")
    table.add_column("Path")
    table.add_column("Files")
    table.add_column("Chunks")
    for p in projects:
        table.add_row(
            p.id,
            p.name,
            str(p.root_path),
            str(registry.count_indexed_files(p.id)),
            str(registry.sum_chunks(p.id)),
        )
    console.print(table)


@app.command()
def rm(
    project_id: str = typer.Argument(..., help="Project ID (see `michel list`)."),
    yes: bool = typer.Option(False, "--yes", "-y"),
) -> None:
    """Unregister a project and drop its Qdrant collections."""
    try:
        p = registry.get_project_by_id(project_id)
    except KeyError:
        console.print(f"[red]No project with id[/red] {project_id}. Run `michel list`.")
        raise typer.Exit(1) from None
    if not yes:
        typer.confirm(f"Remove {p.name} ({p.root_path}) and all its indexes?", abort=True)

    from michel.integrations import claude_code
    from michel.storage.qdrant import drop_collection

    # Drop indexes FIRST so a Qdrant hiccup doesn't leave orphaned vectors
    # behind a missing registry entry.
    drop_collection(p.code_collection)
    claude_code.uninstall_project_hooks(p)
    registry.unregister_project(project_id)
    console.print(f"[green]Removed[/green] {p.name}")


@app.command()
def index(
    path: Path | None = typer.Argument(None),
    force: bool = typer.Option(False, "--force", help="Re-index all files regardless of hash."),
) -> None:
    """Re-index a project (incremental by default)."""
    root = (path or Path.cwd()).resolve()
    project = registry.get_project_by_path(root)
    if not project:
        console.print(f"[red]No project registered at or above[/red] {root}. Run `michel init`.")
        raise typer.Exit(1)
    _assert_qdrant_reachable()
    from michel.indexer.indexer import full_index

    stats = full_index(project, force=force)
    _print_index_summary(stats)


@app.command(name="index-file")
def index_file(
    files: list[Path] = typer.Argument(..., help="One or more files to re-index."),
    project_path: Path | None = typer.Option(None, "--project", help="Project root (defaults: resolved from first file)."),
) -> None:
    """Re-index one or more files. Used by the Claude Code PostToolUse hook, which
    passes $CLAUDE_FILE_PATHS (space-separated) as positional arguments."""
    if not files:
        return
    from michel.indexer.indexer import index_single_file

    # Resolve project once from the project_path flag or the first file's parent,
    # then batch-index. Files outside the resolved project are silently skipped
    # (they belong to a different project, or none at all).
    first = files[0].resolve()
    root = (project_path or first.parent).resolve()
    project = registry.get_project_by_path(root)
    if not project:
        console.print(f"[yellow]No registered project for[/yellow] {root}")
        raise typer.Exit(0)
    for f in files:
        resolved = f.resolve()
        if not resolved.exists():
            continue
        try:
            resolved.relative_to(project.root_path)
        except ValueError:
            continue
        index_single_file(project, resolved)


@daemon_app.command("install")
def daemon_install() -> None:
    """Download Qdrant binary and install launchd services."""
    from michel.bootstrap.install import install as do_install

    do_install()


@daemon_app.command("start")
def daemon_start() -> None:
    from michel.bootstrap.install import start

    start()


@daemon_app.command("stop")
def daemon_stop() -> None:
    from michel.bootstrap.install import stop

    stop()


@daemon_app.command("status")
def daemon_status() -> None:
    from michel.bootstrap.install import status

    status()


@daemon_app.command("uninstall")
def daemon_uninstall(
    purge: bool = typer.Option(False, "--purge", help="Also delete ~/.michel (index, config, Qdrant data)."),
    yes: bool = typer.Option(False, "--yes", "-y"),
) -> None:
    """Stop services, delete launchd plists, remove MCP entries from Claude/Codex, clean hooks."""
    if not yes:
        msg = "Uninstall michel?"
        if purge:
            msg += " This WILL delete ~/.michel (all indexes + Qdrant data)."
        typer.confirm(msg, abort=True)
    from michel.bootstrap.install import uninstall as do_uninstall

    do_uninstall(purge=purge)


@app.command(name="mcp")
def mcp() -> None:
    """Run the MCP server (stdio). Usually invoked by an agent, not manually."""
    from michel.server import run

    run()


def main() -> None:
    config.ensure_dirs()
    app()


if __name__ == "__main__":
    main()
