"""What one sample does not say by itself: rates between two samples, how long a GPU process has been idle, memory no
process accounts for, which model servers run, and one line per user."""

from __future__ import annotations

import re
from typing import Any

Data = dict[str, Any]
IDLE_UTIL = 5            # percent; below this a process counts as not computing
IDLE_AFTER_S = 600
MIN_HELD = 200 * 2**20   # smaller GPU memory is a desktop or a tool, not a job
MIN_UNOWNED = 500 * 2**20
GAP_S = 120              # nobody looked for longer than this: that time counts for nothing
SECRET = re.compile(r"((?:token|api[-_]?key|key|password|passwd|secret|auth)[\w-]*[= ]+)(\S+)", re.I)


def redact(args: str) -> str:
    return SECRET.sub(r"\1***", args)


def program(args: str) -> str:
    """A short name without paths or arguments: 'python train.py', 'vllm serve'."""
    w = args.split()
    if not w:
        return ""
    name = w[0].rsplit("/", 1)[-1][:40]
    rest = w[1:]
    if re.fullmatch(r"python[\d.]*|node|bash|sh|perl|ruby", name):
        if "-m" in rest[:4] and rest.index("-m") + 1 < len(rest):
            return f"{name} -m {rest[rest.index('-m') + 1].split('=')[0][:60]}"
        script = next((x for x in rest if not x.startswith("-")), "") if "-c" not in rest[:3] and "-e" not in rest[:3] else ""
        return f"{name} {script.rsplit('/', 1)[-1][:60]}".strip()
    if name in ("vllm", "ollama", "torchrun", "accelerate") and rest and re.fullmatch(r"[a-z]{2,20}", rest[0]):
        return f"{name} {rest[0]}"
    return name


def _flag(args: str, *names: str) -> str | None:
    for n in names:
        m = re.search(rf"(?:^|\s){re.escape(n)}[= ](\S+)", args)
        if m:
            return m[1]
    return None


def server(args: str) -> Data | None:
    """A model server, from its command line. A path is reduced to its last part."""
    kinds = (("vLLM", r"\bvllm(?:\s+serve|\.entrypoints)", ("--served-model-name", "--model"), "8000"),
             ("SGLang", r"\bsglang[.\w]*launch_server", ("--model-path", "--model"), "30000"),
             ("llama.cpp", r"\bllama-server\b", ("--alias", "--model", "-m", "-hf"), "8080"),
             ("Ollama", r"\bollama\s+serve\b", (), "11434"),
             ("TGI", r"\btext-generation-launcher\b", ("--model-id",), "3000"))
    for kind, pattern, flags, port in kinds:
        m = re.search(pattern, args)
        if m:
            model = _flag(args, *flags) if flags else None
            if model is None and kind == "vLLM":
                pos = re.search(r"vllm\s+serve\s+([^\s-]\S*)", args)
                model = pos[1] if pos else None
            if model and (model.startswith(("/", ".", "~")) or model.count("/") > 1):
                model = model.rstrip("/").rsplit("/", 1)[-1]
            p = _flag(args, "--port", "-p") or port
            return {"kind": kind, "model": (model or "")[:100], "port": int(p) if p.isdigit() else None}
    return None


class Tracker:
    """Remembers the previous sample of one host."""

    def __init__(self) -> None:
        self.prev: Data | None = None
        self.prev_at = 0.0
        self.active_at: dict[tuple[int, int], float] = {}    # (gpu, pid) -> last time it computed
        self.resumed: dict[tuple[int, int], int] = {}        # after a restart: how long each process had run

    def update(self, s: Data, now: float) -> Data:
        dt = now - self.prev_at if self.prev_at else 0.0
        usable = self.prev is not None and 1 <= dt <= 600
        self._cpu(s, usable)
        self._disks(s, dt if usable else 0.0)
        self._gpus(s, now, dt)
        s["servers"] = self._servers(s)
        s["users"] = self._users(s)
        self.prev, self.prev_at = {"cpu": s["cpu"], "diskstats": s["diskstats"]}, now
        return s

    def resume(self, before: Data, gap: float, now: float) -> None:
        """After a restart: how long each process was idle, from the sample stored `gap` seconds ago."""
        self.prev_at = now - gap
        for g in before.get("gpus", []):
            for p in g.get("processes", []):
                if p.get("idle_s") is not None and p.get("elapsed") is not None:
                    self.active_at[g["index"], p["pid"]] = self.prev_at - p["idle_s"]
                    self.resumed[g["index"], p["pid"]] = p["elapsed"]

    def _cpu(self, s: Data, usable: bool) -> None:
        s["cores"] = sum(1 for k in s["cpu"] if k != "cpu") or None
        s["cpu_pct"] = s["iowait_pct"] = None
        if usable and self.prev and "cpu" in s["cpu"] and "cpu" in self.prev["cpu"]:
            d = [a - b for a, b in zip(s["cpu"]["cpu"], self.prev["cpu"]["cpu"], strict=False)]
            total = sum(d[:8])
            if total > 0 and len(d) >= 5 and min(d[:8]) >= 0:
                s["cpu_pct"] = round(100 * (total - d[3] - d[4]) / total, 1)
                s["iowait_pct"] = round(100 * d[4] / total, 1)

    def _disks(self, s: Data, dt: float) -> None:
        info = {d["device"]: d for d in s["disks"]}
        out = []
        for dev, n in s["diskstats"].items():
            if dev not in info or info[dev]["size"] == 0:
                continue
            row = {"device": dev, "model": info[dev]["model"], "rotational": info[dev]["rotational"],
                   "read": None, "write": None, "busy": None}
            o = self.prev["diskstats"].get(dev) if dt and self.prev else None
            if o and all(n[k] >= o[k] for k in n):
                row["read"] = round((n["read_bytes"] - o["read_bytes"]) / dt)
                row["write"] = round((n["write_bytes"] - o["write_bytes"]) / dt)
                row["busy"] = min(100.0, round((n["busy_ms"] - o["busy_ms"]) / dt / 10, 1))
            out.append(row)
        s["disk_io"] = out

    def _gpus(self, s: Data, now: float, dt: float) -> None:
        procs = {p["pid"]: p for p in s["processes"]}
        unread = {g["index"] for g in s["gpus"] if not g.get("listed", True)}
        for key in self.active_at:      # time nobody saw is not idle time: keep the count, do not add to it
            if dt > GAP_S or key[0] in unread or not s["gpus"]:
                self.active_at[key] += dt
        seen: set[tuple[int, int]] = set()
        active_jobs: dict[int, set[int]] = {}      # session -> cards it computes on right now
        for g in s["gpus"]:
            for p in g["processes"]:
                q = procs.get(p["pid"])
                sess = q.get("sess") if q else None
                if (p.get("util") or 0) >= IDLE_UTIL and sess:
                    active_jobs.setdefault(sess, set()).add(g["index"])
        for g in s["gpus"]:
            for p in g["processes"]:
                key, q = (g["index"], p["pid"]), procs.get(p["pid"])
                seen.add(key)
                p["user"] = q["user"] if q else None
                p["elapsed"] = q["elapsed"] if q else None
                p["program"] = program(q["args"]) if q else (p.get("name") or "").rsplit("/", 1)[-1][:40]
                p["args"] = q["args"] if q else ""
                p["container"] = s["containers"].get(p["pid"])
                elsewhere = active_jobs.get(q["sess"] if q and q.get("sess") else -1, set()) - {g["index"]}
                p["active_on"] = sorted(elsewhere)
                p["idle_s"] = None
                if key in self.resumed and (q is None or q["elapsed"] < self.resumed[key]):
                    self.active_at.pop(key, None)        # the number belongs to another process now
                if p.get("util") is not None or s.get("has_process_util"):
                    if (p.get("util") or 0) >= IDLE_UTIL:
                        self.active_at[key] = now
                    self.active_at.setdefault(key, now)
                    p["idle_s"] = int(now - self.active_at[key])
            held = [p for p in g["processes"] if (p["mem"] or 0) >= MIN_HELD]
            known = g.pop("listed", True) and all(p["mem"] is not None for p in g["processes"])
            g["unowned"] = None
            if g["mem_used"] is not None and known:
                rest = g["mem_used"] - sum(p["mem"] for p in g["processes"])
                g["unowned"] = rest if rest >= MIN_UNOWNED else 0
            idle = [p for p in held if p["idle_s"] is not None and p["idle_s"] >= IDLE_AFTER_S and not p["active_on"]]
            g["state"] = ("held_idle" if held and len(idle) == len(held) else "busy" if held
                          else "unowned" if g["unowned"] else "free" if g["unowned"] == 0 else "unknown")
        for key in set(self.active_at) - seen:
            if s["gpus"] and key[0] not in unread:
                del self.active_at[key]
        self.resumed = {k: v for k, v in self.resumed.items() if k in self.active_at and k not in seen}

    @staticmethod
    def _servers(s: Data) -> list[Data]:
        cards: dict[int, list[int]] = {}
        for g in s["gpus"]:
            for p in g["processes"]:
                cards.setdefault(p["pid"], []).append(g["index"])
        by_sess: dict[int, set[int]] = {}
        for p in s["processes"]:
            if p["pid"] in cards and p.get("sess"):
                by_sess.setdefault(p["sess"], set()).update(cards[p["pid"]])
        out: dict[tuple, Data] = {}
        for p in s["processes"]:
            v = server(p["args"])
            if v:
                v |= {"user": p["user"], "elapsed": p["elapsed"],
                      "gpus": sorted(set(cards.get(p["pid"], [])) | by_sess.get(p.get("sess") or -1, set()))}
                out.setdefault((v["kind"], v["port"], p["user"]), v)
        return list(out.values())

    @staticmethod
    def _users(s: Data) -> list[Data]:
        out: dict[str, Data] = {}
        for u in s["user_totals"]:
            out[u["user"]] = {"user": u["user"], "cpu": u["cpu"], "ram": u["rss"], "gpus": [], "gpu_mem": 0}
        for g in s["gpus"]:
            for p in g["processes"]:
                if p["user"] and (p["mem"] or 0) >= MIN_HELD:
                    r = out.setdefault(p["user"], {"user": p["user"], "cpu": 0, "ram": 0, "gpus": [], "gpu_mem": 0})
                    r["gpu_mem"] += p["mem"]
                    if g["index"] not in r["gpus"]:
                        r["gpus"].append(g["index"])
        rows = [r for r in out.values() if r["gpus"] or r["ram"] >= 500 * 2**20 or r["cpu"] >= 20]
        return sorted(rows, key=lambda r: (-r["gpu_mem"], -r["ram"]))[:30]
