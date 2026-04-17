from __future__ import annotations

import threading
import time
from pathlib import Path

from michel import registry
from michel.watcher import WatcherManager, _ProjectHandler


def _wait_for(predicate, timeout: float = 2.0, step: float = 0.02) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if predicate():
            return True
        time.sleep(step)
    return False


def test_handler_debounces_rapid_edits(tmp_path: Path, monkeypatch):
    """Rapid-fire modifications of the same file should coalesce into a single
    `index_single_file` call, not one per event."""
    root = tmp_path / "proj"
    root.mkdir()
    project = registry.register_project(root, name="p")

    # Tighten the debounce so the test finishes quickly.
    monkeypatch.setattr(
        "michel.watcher.load",
        lambda: type("C", (), {"debounce_ms": 50, "ignored_filenames": [],
                                "ignored_extensions": [], "ignored_dirs": []})(),
    )
    # Make `is_ignored` a pure pass-through so we don't need real gitignore state.
    monkeypatch.setattr("michel.watcher.is_ignored", lambda *a, **k: False)

    calls: list[Path] = []
    lock = threading.Lock()

    def _fake_index(p, f):
        with lock:
            calls.append(f)

    monkeypatch.setattr("michel.watcher.index_single_file", _fake_index)
    monkeypatch.setattr("michel.watcher.remove_file", lambda *a, **k: None)

    handler = _ProjectHandler(project)
    target = root / "a.py"
    target.write_text("x")

    for _ in range(20):
        handler._schedule(target, is_delete=False)

    assert _wait_for(lambda: len(calls) >= 1, timeout=2.0)
    # Give any stragglers a moment to NOT fire.
    time.sleep(0.15)
    assert len(calls) == 1, f"expected exactly one coalesced call, got {len(calls)}"
    assert calls[0] == target


def test_handler_reloads_config_each_flush(tmp_path: Path, monkeypatch):
    """Ensure the handler re-reads config on every event (fixes the stale-cfg
    bug from the audit)."""
    root = tmp_path / "proj"
    root.mkdir()
    project = registry.register_project(root)

    reads = [0]

    def _fake_load():
        reads[0] += 1
        # Huge debounce so the timers queued by _schedule() never actually fire
        # during this test (avoids polluting teardown with phantom index calls).
        return type("C", (), {"debounce_ms": 60_000, "ignored_filenames": [],
                              "ignored_extensions": [], "ignored_dirs": []})()

    monkeypatch.setattr("michel.watcher.load", _fake_load)
    monkeypatch.setattr("michel.watcher.is_ignored", lambda *a, **k: False)
    monkeypatch.setattr("michel.watcher.index_single_file", lambda *a, **k: None)

    handler = _ProjectHandler(project)
    before = reads[0]
    handler._schedule(root / "a.py", is_delete=False)
    handler._schedule(root / "b.py", is_delete=False)
    handler._schedule(root / "c.py", is_delete=False)
    # Each schedule call loads config (we're not caching it at handler init).
    assert reads[0] >= before + 3

    # Cancel queued timers so they don't fire after teardown.
    for timer in list(handler._pending.values()):
        timer.cancel()


def test_watcher_manager_sync_adds_and_removes(tmp_path: Path, monkeypatch):
    """_sync() should schedule newly registered projects and unschedule
    deregistered ones without choking."""
    root_a = tmp_path / "a"
    root_b = tmp_path / "b"
    root_a.mkdir()
    root_b.mkdir()

    p_a = registry.register_project(root_a)
    p_b = registry.register_project(root_b)

    mgr = WatcherManager()

    scheduled: dict[str, object] = {}
    unscheduled: list[object] = []

    class _FakeObserver:
        def schedule(self, handler, path, recursive):
            tok = object()
            scheduled[path] = tok
            return tok

        def unschedule(self, watch):
            unscheduled.append(watch)

        def start(self): pass
        def stop(self): pass
        def join(self, timeout=None): pass

    mgr.observer = _FakeObserver()
    mgr._sync()
    assert set(scheduled) == {str(p_a.root_path), str(p_b.root_path)}

    # Deregister one — next _sync should unschedule it.
    registry.unregister_project(p_a.id)
    mgr._sync()
    assert len(unscheduled) == 1


def test_watcher_manager_sync_tolerates_unschedule_error(tmp_path: Path, monkeypatch):
    """If watchdog throws during unschedule (e.g. double-free), _sync() must
    not crash — it should log and move on."""
    root = tmp_path / "a"
    root.mkdir()
    p = registry.register_project(root)

    mgr = WatcherManager()

    class _ExplodingObserver:
        def schedule(self, *a, **kw):
            return object()

        def unschedule(self, watch):
            raise RuntimeError("watchdog internal boom")

        def start(self): pass
        def stop(self): pass
        def join(self, timeout=None): pass

    mgr.observer = _ExplodingObserver()
    mgr._sync()
    registry.unregister_project(p.id)
    mgr._sync()  # must not raise
