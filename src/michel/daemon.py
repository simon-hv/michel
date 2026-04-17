from __future__ import annotations

import logging
import signal
import threading

from michel.watcher import WatcherManager


def run() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    mgr = WatcherManager()
    mgr.start()

    stop_event = threading.Event()

    def handler(signum, frame):
        stop_event.set()

    signal.signal(signal.SIGTERM, handler)
    signal.signal(signal.SIGINT, handler)
    try:
        stop_event.wait()
    finally:
        mgr.stop()


if __name__ == "__main__":
    run()
