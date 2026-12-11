"""Read-only tools for the lab's agent (ADR 0044): who holds which GPU, what is free, disks, the caller's own jobs.

It reads stored measurements under the caller's row-level security. It opens no SSH connection, holds no key and has no
write tool. The caller is named by a signed token that the gateway adds; without one no tool answers.

    python -m lab_monitor.mcp_server     # 0.0.0.0:8030, endpoint /mcp
"""

from __future__ import annotations

import math
import os
from contextvars import ContextVar
from typing import Any

from mcp.server import MCPServer
from mcp.types import ToolAnnotations

from lab_monitor import alerts
from lab_monitor.collect.derive import program
from lab_monitor.db import mcp_tx
from lab_monitor.identity import Caller, NotAllowed, verify

AUDIENCE = "lab-monitor-mcp"
HEADER = b"x-lab-caller"
STALE_S = alerts.FRESH_S      # the page's own limit
_caller: ContextVar[Caller | None] = ContextVar("caller", default=None)
Data = dict[str, Any]


class NoCaller(ValueError):
    pass


def _hosts(name: str = "") -> list[Data]:
    """The machines the caller may see. An admin gets the same view as a member here: an agent needs no more."""
    who = _caller.get()
    if who is None:
        raise NoCaller("the request does not say who is asking")
    who = Caller(who.user_id)
    with mcp_tx(who) as c:
        rows = c.execute(
            "select h.id, h.name, h.class, h.status, h.owner_id, h.ssh_user, s.data,"
            " extract(epoch from now() - s.at)::float8 as age from hosts h"
            " left join samples s on s.host_id = h.id order by h.class desc, h.name").fetchall()
        linked = c.execute("select host_id, linux_user from linux_accounts where user_id = %s and confirmed_by is not null",
                           (who.user_id,)).fetchall()
    out = []
    for r in rows:
        # a machine that was never connected, or a member's own computer, has no measurements to miss
        if r["name"].lower() != name.strip().lower() if name else r["status"] == "new" and r["data"] is None:
            continue
        age = r["age"]          # measured by the database, whose clock also stamped the sample
        mine = {x["linux_user"] for x in linked if x["host_id"] == r["id"]}
        if r["class"] == "personal" and r["owner_id"] == who.user_id:
            mine.add(r["ssh_user"])
        out.append({"name": r["name"], "data": r["data"] if r["status"] == "active" and age is not None and age <= STALE_S else None,
                    "age": age, "mine": mine, "status": r["status"], "id": r["id"],
                    "own": r["class"] == "personal" and r["owner_id"] == who.user_id, "pool": r["class"] == "pool"})
    return out


def _gb(b: float | None) -> str:
    return "unknown" if b is None else f"{b / 2**30:.1f} GB"


def _dur(s: float | None) -> str:
    if s is None:
        return "unknown time"
    return f"{s / 60:.0f} min" if s < 7200 else f"{s / 3600:.0f} h" if s < 172800 else f"{s / 86400:.0f} days"


def _clean(x: object) -> str:
    """Text from a machine: one line, no control characters, short."""
    return "".join(ch if ch.isprintable() else " " for ch in str(x))[:80]


def _missing(h: Data) -> str:
    return f"{h['name']}: no recent measurement" + (f" (last one {_dur(h['age'])} ago)" if h["age"] is not None else "")


STATE = {"free": "free", "busy": "in use", "held_idle": "held by a process that is not computing",
         "unowned": "memory taken but no visible process owns it", "unknown": "state not known"}


def _card(g: Data) -> str:
    text = (f"GPU {g['index']} {_clean(g['name'])}: {STATE.get(g.get('state', ''), 'state not known')}, use "
            f"{'unknown' if g['util'] is None else str(g['util']) + '%'}, memory {_gb(g['mem_used'])} of {_gb(g['mem_total'])}")
    for p in g["processes"]:
        if (p.get("mem") or 0) >= 200 * 2**20:
            text += (f"; user {_clean(p.get('user') or 'unknown')} holds {_gb(p['mem'])} with"
                     f" {_clean(p.get('program') or 'an unknown program')}, running for {_dur(p.get('elapsed'))}")
    return text


def gpu_status() -> str:
    """Every GPU of the machines you can see: use, memory, who holds it, with which program and for how long."""
    lines = []
    for h in _hosts():
        if h["data"] is None:
            lines.append(_missing(h))
        elif not h["data"]["gpus"]:
            lines.append(f"{h['name']}: no GPU")
        else:
            lines += [f"{h['name']}: {_card(g)}" for g in h["data"]["gpus"]]
    return "\n".join(lines) or "You can see no machine."


def free_gpus(min_memory_gb: float = 0) -> str:
    """GPUs nobody is using now, with about this much memory in GB, on lab machines and your own. Says so when none fits."""
    need = max(0.0, min_memory_gb) if math.isfinite(min_memory_gb) else 0.0
    # the page's own rule (ADR 0055): a shared personal machine is shown, not offered; room next to someone's job is not free
    r = alerts.find_free([h for h in _hosts() if h["pool"] or h["own"]], need, 1)
    lines = [f"{m['name']} GPU {g['index']} {_clean(g['name'])}: {_gb(g['free'])} of {_gb(g['total'])} free, "
             + ("just seen free" if g["free_for"] is None or g["free_for"] < 60 else f"free for at least {_dur(g['free_for'])}")
             for m in r["machines"] for g in m["gpus"]]
    text = "\n".join(lines) or (f"No GPU with {need:g} GB is free right now." if need else "No GPU is free right now.")
    if r["close"]:
        text += "\nFree, but smaller: " + ", ".join(f"{m['name']} (up to {_gb(m['largest'])})" for m in r["close"]) + "."
    return text + (f"\nNo recent measurement from: {', '.join(h['name'] for h in r['silent'])}." if r["silent"] else "")


def _unknown() -> str:
    names = [h["name"] for h in _hosts()]
    return "You can see no machine with that name." + (f" You can see: {', '.join(names[:40])}." if names else "")


def host_status(host: str) -> str:
    """One machine by name: GPUs, RAM, CPU load, shared memory, swap, driver, and the models it serves."""
    lines = []
    for h in _hosts(host):
        d = h["data"]
        if d is None:
            lines.append(_missing(h))
            continue
        m = d["memory"]
        lines.append(f"{h['name']}: on for {_dur(d.get('uptime'))}, RAM available {_gb(m.get('MemAvailable'))} of {_gb(m.get('MemTotal'))}")
        if d["load"] and d.get("cores"):
            lines.append(f"CPU load {d['load'][0]} on {d['cores']} cores")
        if m.get("SwapTotal"):
            lines.append(f"swap used {_gb(m['SwapTotal'] - m.get('SwapFree', 0))} of {_gb(m['SwapTotal'])}")
        lines += [f"shared memory /dev/shm {_gb(x['used'])} of {_gb(x['size'])}" for x in d["mounts"] if x["mount"] == "/dev/shm"]
        if d.get("driver"):
            lines.append(f"driver {_clean(d['driver'])}, CUDA up to {_clean(d.get('cuda') or 'unknown')}")
        lines += [_card(g) for g in d["gpus"]]
        lines += [f"serves {_clean(v['model'] or 'a model')} with {_clean(v['kind'])} on port {v['port']}, by {_clean(v['user'])}"
                  for v in d.get("servers", [])]
    return "\n".join(lines) or _unknown()


def disk_status(host: str) -> str:
    """Disks of one machine by name: space, number of files, activity, degraded RAID."""
    lines = []
    for h in _hosts(host):
        d = h["data"]
        if d is None:
            lines.append(_missing(h))
            continue
        for x in d["mounts"]:
            if x["size"] and x["used"] is not None:
                files = f", files {100 * x['inodes_used'] / x['inodes']:.0f}% used" if x.get("inodes") and x.get("inodes_used") is not None else ""
                full = 100 * x["used"] / ((x["used"] + max(x["avail"], 0)) or 1) if x.get("avail") is not None else 100 * x["used"] / x["size"]
                lines.append(f"{h['name']} {_clean(x['mount'])}: {_gb(x['used'])} of {_gb(x['size'])} used ({full:.0f}%){files}")
        lines += [f"{_clean(x['device'])} ({_clean(x['model'])}): busy {x['busy']}%" for x in d.get("disk_io", []) if x["busy"] is not None]
        lines += [f"RAID {_clean(r['array'])} is degraded" for r in d["raid"] if r["degraded"]]
    return "\n".join(lines) or _unknown()


def my_jobs() -> str:
    """Your own processes on GPUs and your largest other processes. Needs your Linux account linked to you."""
    lines = []
    linked = False
    for h in _hosts():
        linked = linked or bool(h["mine"])
        if h["data"] is None or not h["mine"]:
            continue
        on_gpu = set()
        for g in h["data"]["gpus"]:
            for p in g["processes"]:
                if p.get("user") in h["mine"]:
                    on_gpu.add(p["pid"])
                    idle = p.get("idle_s") or 0
                    lines.append(f"{h['name']} GPU {g['index']}: {_clean(p.get('program'))}, {_gb(p['mem'])}, running for {_dur(p.get('elapsed'))}"
                                 + (f", not computing for {_dur(idle)}" if idle >= 600 and not p.get("active_on") else ""))
        rest = [p for p in h["data"]["processes"] if p["user"] in h["mine"] and p["pid"] not in on_gpu and p["rss"] >= 100 * 2**20]
        lines += [f"{h['name']}: {_clean(program(p.get('args', '')))}, RAM {_gb(p['rss'])}, CPU {p['cpu']}% on average, running for {_dur(p['elapsed'])}"
                  for p in sorted(rest, key=lambda p: -p["rss"])[:10]]
    if not linked:
        return "No Linux account is linked to you, so your jobs cannot be told apart from others'."
    return "\n".join(lines) or "You have no job running on the machines you can see."


TOOLS = (gpu_status, free_gpus, host_status, disk_status, my_jobs)


def build_server() -> MCPServer:
    server = MCPServer("lab-machines", instructions="Read-only state of the lab's machines, as the caller may see it.")
    for f in TOOLS:
        server.add_tool(f, annotations=ToolAnnotations(read_only_hint=True))
    return server


class Gate:
    """Puts the verified caller in the request's context. A bad token is refused; none means listing only."""

    def __init__(self, app: Any):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        token = dict(scope.get("headers") or []).get(HEADER, b"").decode("latin-1")
        who = None
        if token:
            try:
                who = verify(token, AUDIENCE)
            except NotAllowed:
                await send({"type": "http.response.start", "status": 401, "headers": [(b"content-type", b"text/plain")]})
                await send({"type": "http.response.body", "body": b"invalid caller"})
                return
        mark = _caller.set(who)
        try:
            await self.app(scope, receive, send)
        finally:
            _caller.reset(mark)


def app():
    return Gate(build_server().streamable_http_app(stateless_http=True, json_response=True, host="0.0.0.0"))


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app(), host="0.0.0.0", port=int(os.environ.get("MONITOR_MCP_PORT", "8030")))
