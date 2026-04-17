from __future__ import annotations

import logging
import threading
import time
from pathlib import Path

from watchdog.events import FileSystemEvent, FileSystemEventHandler
from watchdog.observers import Observer

from michel import registry
from michel.config import load
from michel.indexer.indexer import index_single_file, remove_file
from michel.paths import is_ignored
from michel.registry import Project

log = logging.getLogger("michel.watcher")


class _ProjectHandler(FileSystemEventHandler):
    """Per-project file event handler with debouncing. Re-reads config each
    flush so a user can tune `debounce_ms` / ignored_* without restarting the
    daemon — the cost of a TOML parse is trivial vs the cost of a stale cfg."""

    def __init__(self, project: Project):
        self.project = project
        self._pending: dict[Path, threading.Timer] = {}
        self._lock = threading.Lock()

    def _schedule(self, path: Path, is_delete: bool) -> None:
        cfg = load()
        if is_ignored(self.project.root_path, path, cfg):
            return
        debounce_s = cfg.debounce_ms / 1000.0
        with self._lock:
            timer = self._pending.pop(path, None)
            if timer is not None:
                timer.cancel()
            new_timer = threading.Timer(
                debounce_s, self._flush, args=(path, is_delete)
            )
            new_timer.daemon = True
            self._pending[path] = new_timer
            new_timer.start()

    def _flush(self, path: Path, is_delete: bool) -> None:
        with self._lock:
            self._pending.pop(path, None)
        try:
            if is_delete or not path.exists():
                remove_file(self.project, path)
            else:
                index_single_file(self.project, path)
        except Exception as e:
            log.warning("index %s: %s", path, e)

    # Watchdog callbacks
    def on_modified(self, event: FileSystemEvent) -> None:
        if event.is_directory:
            return
        self._schedule(Path(event.src_path), is_delete=False)

    def on_created(self, event: FileSystemEvent) -> None:
        if event.is_directory:
            return
        self._schedule(Path(event.src_path), is_delete=False)

    def on_deleted(self, event: FileSystemEvent) -> None:
        if event.is_directory:
            return
        self._schedule(Path(event.src_path), is_delete=True)

    def on_moved(self, event: FileSystemEvent) -> None:
        if event.is_directory:
            return
        self._schedule(Path(event.src_path), is_delete=True)
        dest = getattr(event, "dest_path", None)
        if dest:
            self._schedule(Path(dest), is_delete=False)


class WatcherManager:
    """Maintains one watchdog Observer across all registered projects,
    re-synchronising when the project registry changes."""

    def __init__(self, poll_registry_s: float = 5.0):
        self.observer = Observer()
        self.poll_registry_s = poll_registry_s
        self._watches: dict[str, tuple[Path, object]] = {}
        self._stopped = threading.Event()

    def start(self) -> None:
        self.observer.start()
        self._sync()
        threading.Thread(target=self._registry_loop, daemon=True).start()

    def stop(self) -> None:
        self._stopped.set()
        self.observer.stop()
        self.observer.join(timeout=5)

    def _sync(self) -> None:
        projects = {p.id: p for p in registry.list_projects()}

        for pid in list(self._watches):
            if pid not in projects:
                _, watch = self._watches.pop(pid)
                try:
                    self.observer.unschedule(watch)
                except Exception as e:
                    log.warning("unschedule %s: %s", pid, e)
                log.info("Unwatched project %s", pid)

        for pid, project in projects.items():
            if pid in self._watches:
                continue
            if not project.root_path.exists():
                log.warning("Project root missing, skipping: %s", project.root_path)
                continue
            handler = _ProjectHandler(project)
            watch = self.observer.schedule(handler, str(project.root_path), recursive=True)
            self._watches[pid] = (project.root_path, watch)
            log.info("Watching project %s at %s", pid, project.root_path)

    def _registry_loop(self) -> None:
        while not self._stopped.wait(self.poll_registry_s):
            try:
                self._sync()
            except Exception as e:
                log.warning("registry sync: %s", e)


def run_forever() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    mgr = WatcherManager()
    mgr.start()
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        pass
    finally:
        mgr.stop()
