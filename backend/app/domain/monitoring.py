"""GPU machines: what a reading looks like and when a GPU or a machine counts as free or down."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

FREE_UTIL = 5  # percent
FREE_MEM_MB = 1024
STALE_AFTER = 120  # seconds


@dataclass(frozen=True)
class Machine:
    name: str
    host: str  # "local" or an ssh destination like user@gpu1


@dataclass(frozen=True)
class Gpu:
    index: int
    name: str
    util: int
    mem_used_mb: int
    mem_total_mb: int
    temp: int


@dataclass(frozen=True)
class Sample:
    at: float
    gpus: list[Gpu] = field(default_factory=list)
    mem_total: int | None = None
    mem_available: int | None = None
    disk_total: int | None = None
    disk_free: int | None = None
    error: str | None = None


@dataclass(frozen=True)
class GpuStatus:
    index: int
    name: str
    util: int
    mem_used_mb: int
    mem_total_mb: int
    temp: int
    free: bool


@dataclass(frozen=True)
class MachineStatus:
    name: str
    state: Literal["waiting", "ok", "down"]
    error: str | None
    seen_ago: int | None
    gpus: list[GpuStatus]
    mem_total: int | None
    mem_available: int | None
    disk_total: int | None
    disk_free: int | None


@dataclass(frozen=True)
class FreeGpu:
    machine: str
    index: int
    name: str
    mem_total_mb: int
    temp: int


def validate_host(name: str, host: str) -> None:
    """Hosts go to ssh as one argument; refuse anything that could be read as an option."""
    if host != "local" and (not host or host.startswith("-") or any(c.isspace() for c in host)):
        raise ValueError(f"bad host for {name}")


def is_free(g: Gpu) -> bool:
    return g.util < FREE_UTIL and g.mem_used_mb < FREE_MEM_MB


def status_of(m: Machine, last: Sample | None, last_ok: float | None, now: float) -> MachineStatus:
    stale = last_ok is None or now - last_ok > STALE_AFTER
    state = "waiting" if last is None else ("down" if stale else "ok")
    gpus = [] if last is None or stale else [
        GpuStatus(g.index, g.name, g.util, g.mem_used_mb, g.mem_total_mb, g.temp, is_free(g)) for g in last.gpus
    ]
    return MachineStatus(
        name=m.name,
        state=state,
        error=last.error if last else None,
        seen_ago=None if last_ok is None else int(now - last_ok),
        gpus=gpus,
        mem_total=last.mem_total if last else None,
        mem_available=last.mem_available if last else None,
        disk_total=last.disk_total if last else None,
        disk_free=last.disk_free if last else None,
    )


def free_gpus(statuses: list[MachineStatus]) -> list[FreeGpu]:
    free = [
        FreeGpu(m.name, g.index, g.name, g.mem_total_mb, g.temp)
        for m in statuses
        if m.state == "ok"
        for g in m.gpus
        if g.free
    ]
    return sorted(free, key=lambda g: g.mem_total_mb)  # smallest card that fits first
