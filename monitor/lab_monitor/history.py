"""History from Prometheus. The caller's right to see the host is checked before; the only value put into a query is
that host's id, which is a UUID."""

from __future__ import annotations

import time
from typing import Any
from uuid import UUID

import httpx

from lab_monitor.config import get_settings

RANGES = {"24h": (86400, 300), "7d": (7 * 86400, 1800)}
MIN_FILL_S = 6 * 3600       # less history than this gives no forecast


def _get(path: str, **params: Any) -> list[dict]:
    r = httpx.get(f"{get_settings().prometheus_url.rstrip('/')}/api/v1/{path}", params=params, timeout=15)
    r.raise_for_status()
    return r.json()["data"]["result"]


def gpus(host: UUID, span: str) -> list[dict]:
    seconds, step = RANGES[span]
    end = int(time.time())
    out: dict[str, dict] = {}
    for key, q in (("util", f'avg_over_time(lab_gpu_util{{host="{host}"}}[{step}s])'),
                   ("mem", f'100 * avg_over_time(lab_gpu_memory_used_bytes{{host="{host}"}}[{step}s])'
                           f' / avg_over_time(lab_gpu_memory_total_bytes{{host="{host}"}}[{step}s])')):
        for r in _get("query_range", query=q, start=end - seconds, end=end, step=step):
            g = r["metric"].get("gpu", "0")
            out.setdefault(g, {"gpu": int(g), "start": end - seconds, "end": end, "step": step, "util": [], "mem": []})
            out[g][key] = [[int(t), round(float(v), 1)] for t, v in r["values"]]
    return sorted(out.values(), key=lambda x: x["gpu"])


def week_hours(host: UUID) -> list[dict]:
    """Card-hours held per user in the last 7 days: one card for one hour is 1."""
    rows = _get("query", query=f'sum by (user) (sum_over_time(lab_gpu_held{{host="{host}"}}[7d:1m])) / 60')
    return sorted(({"user": r["metric"]["user"], "hours": round(float(r["value"][1]), 1)} for r in rows),
                  key=lambda x: -x["hours"])


def fill(host: UUID) -> dict[str, dict]:
    """Per mount: growth per day and days until full, or None with too little history or no growth."""
    def q(expr: str) -> dict[str, float]:
        return {r["metric"]["mount"]: float(r["value"][1]) for r in _get("query", query=expr)}

    sel = f'{{host="{host}"}}'
    first = q(f"min_over_time(timestamp(lab_mount_used_bytes{sel})[3d:10m])")
    rate = q(f"deriv(lab_mount_used_bytes{sel}[3d])")
    # what a user can still write, as df counts it; older recordings do not have it
    left = q(f"clamp_min(lab_mount_avail_bytes{sel}, 0) or (lab_mount_size_bytes{sel} - lab_mount_used_bytes{sel})")
    out = {}
    for m, free in left.items():
        enough = m in first and time.time() - first[m] >= MIN_FILL_S and m in rate
        per_day = rate[m] * 86400 if enough else None
        out[m] = {"per_day": per_day,
                  "days": round(free / per_day, 1) if per_day is not None and per_day > 50 * 2**20 else None}
    return out
