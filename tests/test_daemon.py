from __future__ import annotations

import contextlib
from unittest.mock import MagicMock, patch


def test_daemon_run_starts_and_stops_manager():
    """`daemon.run()` should start the WatcherManager, block on the stop event,
    then stop it when the event fires. We short-circuit the wait."""
    fake_mgr = MagicMock()

    def _immediate_wait(self, *args, **kwargs):
        # Make the internal Event.wait return right away so run() exits cleanly.
        return True

    with (
        patch("michel.daemon.WatcherManager", return_value=fake_mgr),
        # signal.signal only works on the main thread; no-op it here so the
        # test is threadsafe.
        patch("michel.daemon.signal.signal"),
        patch("threading.Event.wait", _immediate_wait),
    ):
        from michel import daemon

        daemon.run()

    fake_mgr.start.assert_called_once()
    fake_mgr.stop.assert_called_once()


def test_daemon_stops_manager_even_on_wait_exception():
    """Even if the wait raises, `mgr.stop()` must run (the finally block)."""
    fake_mgr = MagicMock()

    def _raise(self, *args, **kwargs):
        raise KeyboardInterrupt

    with (
        patch("michel.daemon.WatcherManager", return_value=fake_mgr),
        patch("michel.daemon.signal.signal"),
        patch("threading.Event.wait", _raise),
    ):
        from michel import daemon

        with contextlib.suppress(KeyboardInterrupt):
            daemon.run()

    fake_mgr.stop.assert_called_once()
