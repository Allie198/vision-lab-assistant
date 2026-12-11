"""Use case: keep the latest reading of each machine and report status and free GPUs."""

from __future__ import annotations

import threading

from app.domain import monitoring as M
from app.ports import Clock, MachineProber


class MonitorService:
    def __init__(self, machines: list[M.Machine], prober: MachineProber, clock: Clock) -> None:
        self.machines, self.prober, self.clock = machines, prober, clock
        self._last: dict[str, M.Sample] = {}
        self._last_ok: dict[str, float] = {}
        self._lock = threading.Lock()

    def poll_once(self) -> None:
        for m in self.machines:
            s = self.prober.probe(m)
            with self._lock:
                self._last[m.name] = s
                if s.error is None:
                    self._last_ok[m.name] = s.at

    def status(self) -> list[M.MachineStatus]:
        now = self.clock.now()
        with self._lock:
            return [M.status_of(m, self._last.get(m.name), self._last_ok.get(m.name), now) for m in self.machines]

    def free_gpus(self) -> list[M.FreeGpu]:
        return M.free_gpus(self.status())
