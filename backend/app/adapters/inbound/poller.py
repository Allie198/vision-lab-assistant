"""Driving adapter: asks the monitor use case to poll every N seconds on a background thread."""

from __future__ import annotations

import threading

from app.application.monitoring import MonitorService


class Poller:
    def __init__(self, monitor: MonitorService, interval: int) -> None:
        self.monitor, self.interval = monitor, interval
        self._stop = threading.Event()

    def start(self) -> None:
        def loop() -> None:
            while not self._stop.is_set():
                self.monitor.poll_once()
                self._stop.wait(self.interval)

        threading.Thread(target=loop, daemon=True, name="monitor-poller").start()

    def stop(self) -> None:
        self._stop.set()
