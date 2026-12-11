"""Samples as Prometheus text. Every series carries host, class and owner. No process names or command lines."""

from __future__ import annotations

import re
import time
from typing import Any

from lab_monitor.collect.derive import MIN_HELD

Data = dict[str, Any]


def _esc(v: object) -> str:
    return re.sub(r"[\x00-\x1f\x7f]", " ", str(v))[:200].replace("\\", "\\\\").replace('"', '\\"')


def render(hosts: dict[str, tuple[Data, Data, float]]) -> str:
    """hosts: id -> (labels, sample, received at). A sample older than 2 minutes is left out, so gaps show as gaps."""
    out: dict[str, list[str]] = {}

    for hid, (labels, s, at) in hosts.items():
        base = {"host": hid, "class": labels["class"], "owner": labels["owner"]}

        def put(name: str, value: float | int | None, b: dict = base, **kw: object) -> None:
            if value is not None:
                lab = ",".join(f'{k}="{_esc(v)}"' for k, v in (b | kw).items())
                out.setdefault(name, []).append(f"{name}{{{lab}}} {float(value):g}" if abs(value) < 1e6
                                                else f"{name}{{{lab}}} {int(value)}")

        fresh = time.time() - at < 120
        put("lab_up", int(fresh))
        if not fresh:
            continue
        for g in s["gpus"]:
            put("lab_gpu_util", g["util"], gpu=g["index"])
            put("lab_gpu_memory_used_bytes", g["mem_used"], gpu=g["index"])
            put("lab_gpu_memory_total_bytes", g["mem_total"], gpu=g["index"])
            put("lab_gpu_temperature", g["temp"], gpu=g["index"])
            put("lab_gpu_power_watts", g["power"], gpu=g["index"])
            put("lab_gpu_unowned_bytes", g.get("unowned"), gpu=g["index"])
            put("lab_gpu_throttled", int("thermal" in (g.get("throttle") or [])), gpu=g["index"])
            held = [p for p in g["processes"] if (p["mem"] or 0) >= MIN_HELD]
            for user in {p["user"] for p in held if p["user"]}:
                put("lab_gpu_held", 1, gpu=g["index"], user=user)
            put("lab_gpu_held_idle", int(g.get("state") == "held_idle"), gpu=g["index"])
        for m in s["mounts"]:
            put("lab_mount_size_bytes", m["size"], mount=m["mount"])
            put("lab_mount_used_bytes", m["used"], mount=m["mount"])
            put("lab_mount_avail_bytes", m["avail"], mount=m["mount"])
            put("lab_mount_inodes", m["inodes"], mount=m["mount"])
            put("lab_mount_inodes_used", m["inodes_used"], mount=m["mount"])
        for d in s["disk_io"]:
            put("lab_disk_busy_percent", d["busy"], device=d["device"])
            put("lab_disk_read_bytes_per_second", d["read"], device=d["device"])
            put("lab_disk_write_bytes_per_second", d["write"], device=d["device"])
        for r in s["raid"]:
            put("lab_raid_degraded", int(r["degraded"]), array=r["array"])
        put("lab_cpu_percent", s["cpu_pct"])
        put("lab_iowait_percent", s["iowait_pct"])
        put("lab_load1", s["load"][0] if s["load"] else None)
        put("lab_cores", s["cores"])
        put("lab_memory_available_bytes", s["memory"].get("MemAvailable"))
        put("lab_memory_total_bytes", s["memory"].get("MemTotal"))
        put("lab_oom_kills", s["oom_kills"])
    return "".join(f"# TYPE {n} gauge\n" + "\n".join(v) + "\n" for n, v in out.items())
