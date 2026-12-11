"""MachineProber over SSH (or on this host), the machines.toml catalog, and the system clock.

The SSH command is a fixed string in this file; hosts come only from machines.toml.
Nothing is ever run on a machine except this read-only probe.
"""

from __future__ import annotations

import shutil
import subprocess
import time
import tomllib
from pathlib import Path

from app.domain.monitoring import Gpu, Machine, Sample, validate_host

GPU_QUERY = "--query-gpu=index,name,utilization.gpu,memory.used,memory.total,temperature.gpu"
PROBE = (
    f"nvidia-smi {GPU_QUERY} --format=csv,noheader,nounits 2>/dev/null; echo '@@'; "
    "free -b 2>/dev/null | awk '/^Mem:/{print $2, $7}'; echo '@@'; "
    "df -P -B1 / 2>/dev/null | awk 'NR==2{print $2, $4}'"
)


def load_machines(path: Path) -> list[Machine]:
    if not path.exists():
        return [Machine("local", "local")]
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    out = []
    for m in data.get("machine", []):
        name, host = str(m["name"]), str(m["host"])
        validate_host(name, host)
        out.append(Machine(name, host))
    return out


def parse_gpus(text: str) -> list[Gpu]:
    gpus = []
    for line in text.strip().splitlines():
        parts = [p.strip() for p in line.split(",")]
        if len(parts) != 6:
            continue
        try:
            idx, name, util, used, total, temp = parts
            gpus.append(Gpu(int(idx), name, int(float(util)), int(float(used)), int(float(total)), int(float(temp))))
        except ValueError:
            continue
    return gpus


def parse_probe(out: str, at: float) -> Sample:
    gpu_part, mem_part, disk_part = (out.split("@@") + ["", "", ""])[:3]
    mem, disk = mem_part.split(), disk_part.split()
    ok = lambda xs: len(xs) == 2 and all(x.isdigit() for x in xs)  # noqa: E731
    return Sample(
        at=at,
        gpus=parse_gpus(gpu_part),
        mem_total=int(mem[0]) if ok(mem) else None,
        mem_available=int(mem[1]) if ok(mem) else None,
        disk_total=int(disk[0]) if ok(disk) else None,
        disk_free=int(disk[1]) if ok(disk) else None,
    )


class ShellProber:
    def probe(self, machine: Machine) -> Sample:
        return self._local() if machine.host == "local" else self._ssh(machine.host)

    def _local(self) -> Sample:
        at, gpus, error = time.time(), [], None
        if shutil.which("nvidia-smi"):
            try:
                r = subprocess.run(["nvidia-smi", GPU_QUERY, "--format=csv,noheader,nounits"],
                                   capture_output=True, text=True, timeout=10)
                gpus = parse_gpus(r.stdout)
            except (subprocess.SubprocessError, OSError) as e:
                error = f"nvidia-smi: {e}"
        du = shutil.disk_usage(Path.home().anchor or "/")
        return Sample(at=at, gpus=gpus, disk_total=du.total, disk_free=du.free, error=error)

    def _ssh(self, host: str) -> Sample:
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


class SystemClock:
    def now(self) -> float:
        return time.time()
