"""Read-only machine monitor: GPUs, memory and disk, polled over SSH (or locally).

The SSH command is a fixed string; hosts come only from machines.toml. Nothing is ever
run on a machine except this read-only probe.
"""

from __future__ import annotations

import shutil
import subprocess
import threading
import time
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

PROBE = (
    "nvidia-smi --query-gpu=index,name,utilization.gpu,memory.used,memory.total,temperature.gpu "
    "--format=csv,noheader,nounits 2>/dev/null; echo '@@'; "
    "free -b 2>/dev/null | awk '/^Mem:/{print $2, $7}'; echo '@@'; "
    "df -P -B1 / 2>/dev/null | awk 'NR==2{print $2, $4}'"
)
FREE_UTIL = 5  # percent
FREE_MEM_MB = 1024
STALE_AFTER = 120  # seconds


@dataclass
class Machine:
    name: str
    host: str  # "local" or an ssh destination like user@gpu1


@dataclass
class Sample:
    at: float
    gpus: list[dict] = field(default_factory=list)
    mem_total: int | None = None
    mem_available: int | None = None
    disk_total: int | None = None
    disk_free: int | None = None
    error: str | None = None


def load_machines(path: Path) -> list[Machine]:
    if not path.exists():
        return [Machine("local", "local")]
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    out = []
    for m in data.get("machine", []):
        name, host = str(m["name"]), str(m["host"])
        if host != "local" and (host.startswith("-") or any(c.isspace() for c in host)):
            raise ValueError(f"bad host for {name}")
        out.append(Machine(name, host))
    return out


def parse_gpus(text: str) -> list[dict]:
    gpus = []
    for line in text.strip().splitlines():
        parts = [p.strip() for p in line.split(",")]
        if len(parts) != 6:
            continue
        try:
            idx, name, util, used, total, temp = parts
            gpus.append(
                {
                    "index": int(idx),
                    "name": name,
                    "util": int(float(util)),
                    "mem_used_mb": int(float(used)),
                    "mem_total_mb": int(float(total)),
                    "temp": int(float(temp)),
                }
            )
        except ValueError:
            continue
    return gpus


def parse_probe(out: str, at: float) -> Sample:
    parts = (out.split("@@") + ["", "", ""])[:3]
    s = Sample(at=at, gpus=parse_gpus(parts[0]))
    mem = parts[1].split()
    if len(mem) == 2 and all(x.isdigit() for x in mem):
        s.mem_total, s.mem_available = int(mem[0]), int(mem[1])
    disk = parts[2].split()
    if len(disk) == 2 and all(x.isdigit() for x in disk):
        s.disk_total, s.disk_free = int(disk[0]), int(disk[1])
    return s


def probe_local() -> Sample:
    at = time.time()
    s = Sample(at=at)
    if shutil.which("nvidia-smi"):
        try:
            r = subprocess.run(
                ["nvidia-smi", "--query-gpu=index,name,utilization.gpu,memory.used,memory.total,temperature.gpu",
                 "--format=csv,noheader,nounits"],
                capture_output=True, text=True, timeout=10,
            )
            s.gpus = parse_gpus(r.stdout)
        except (subprocess.SubprocessError, OSError) as e:
            s.error = f"nvidia-smi: {e}"
    du = shutil.disk_usage(Path.home().anchor or "/")
    s.disk_total, s.disk_free = du.total, du.free
    return s


def probe_ssh(host: str) -> Sample:
    at = time.time()
    try:
        r = subprocess.run(
            ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=5", "--", host, PROBE],
            capture_output=True, text=True, timeout=20,
        )
    except (subprocess.SubprocessError, OSError) as e:
        return Sample(at=at, error=str(e))
    if r.returncode != 0:
        return Sample(at=at, error=(r.stderr.strip() or f"ssh exit {r.returncode}")[:200])
    return parse_probe(r.stdout, at)


def probe(m: Machine) -> Sample:
    return probe_local() if m.host == "local" else probe_ssh(m.host)


def is_free(g: dict) -> bool:
    return g["util"] < FREE_UTIL and g["mem_used_mb"] < FREE_MEM_MB


class Monitor:
    def __init__(self, machines: list[Machine], interval: int, prober=probe) -> None:
        self.machines = machines
        self.interval = interval
        self.prober = prober
        self.last: dict[str, Sample] = {}
        self.last_ok: dict[str, float] = {}
        self._stop = threading.Event()
        self._lock = threading.Lock()

    def poll_once(self) -> None:
        for m in self.machines:
            s = self.prober(m)
            with self._lock:
                self.last[m.name] = s
                if s.error is None:
                    self.last_ok[m.name] = s.at

    def start(self) -> None:
        def loop() -> None:
            while not self._stop.is_set():
                self.poll_once()
                self._stop.wait(self.interval)

        threading.Thread(target=loop, daemon=True, name="monitor").start()

    def stop(self) -> None:
        self._stop.set()

    def status(self, now: float | None = None) -> list[dict]:
        now = now or time.time()
        out = []
        with self._lock:
            for m in self.machines:
                s = self.last.get(m.name)
                ok_at = self.last_ok.get(m.name)
                stale = ok_at is None or now - ok_at > STALE_AFTER
                out.append(
                    {
                        "name": m.name,
                        "state": "waiting" if s is None else ("down" if stale else "ok"),
                        "error": s.error if s else None,
                        "seen_ago": None if ok_at is None else int(now - ok_at),
                        "gpus": [] if s is None or stale else [{**g, "free": is_free(g)} for g in s.gpus],
                        "mem_total": s.mem_total if s else None,
                        "mem_available": s.mem_available if s else None,
                        "disk_total": s.disk_total if s else None,
                        "disk_free": s.disk_free if s else None,
                    }
                )
        return out

    def free_gpus(self) -> list[dict]:
        free = [
            {"machine": m["name"], **g}
            for m in self.status()
            if m["state"] == "ok"
            for g in m["gpus"]
            if g["free"]
        ]
        return sorted(free, key=lambda g: g["mem_total_mb"])  # smallest card that fits first
