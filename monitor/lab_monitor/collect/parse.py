"""Turns one collector document into plain data. Everything here comes from a host, so it is untrusted text: a section
that is missing, cut off or malformed gives an empty result, never an exception."""

from __future__ import annotations

import json
import re
from typing import Any

from lab_monitor.collect.derive import redact

MAX_DOC = 4_000_000
Data = dict[str, Any]


def document(raw: bytes) -> dict[str, str]:
    """-> sections by name. Raises ValueError when it is not a collector document at all."""
    if len(raw) > MAX_DOC:
        raise ValueError("collector document too large")
    d = json.loads(raw.decode("utf-8", "replace"))
    if not isinstance(d, dict) or d.get("v") not in (1, 2):
        raise ValueError("not a collector document")
    return {k: v for k, v in d.items() if isinstance(v, str)}


def _num(s: str | None) -> float | None:
    """'586 MiB' -> 586.0; 'N/A', '[Not Supported]' and junk -> None."""
    m = re.match(r"\s*(-?\d+(?:\.\d+)?)", s or "")
    return float(m.group(1)) if m else None


def gpus(text: str) -> list[Data]:
    """`nvidia-smi -q`, drivers 470 to 620: newer ones renamed and added power and utilisation lines."""
    out: list[Data] = []
    f: dict[tuple[str, str], str] = {}
    procs: list[dict[str, str]] = []
    section = ""

    def close(bus: str) -> None:
        def get(sec: str, *names: str) -> str | None:
            return next((f[(sec, n)] for n in names if (sec, n) in f), None)

        power = next((p for sec in ("GPU Power Readings", "Power Readings")
                      for n in ("Instantaneous Power Draw", "Power Draw", "Average Power Draw")
                      if (p := _num(get(sec, n))) is not None), None)
        mib = 1024 * 1024
        used, total = _num(get("FB Memory Usage", "Used")), _num(get("FB Memory Usage", "Total"))
        out.append({
            "bus": bus, "uuid": get("", "GPU UUID") or "", "index": len(out), "name": get("", "Product Name") or "",
            "util": _num(get("Utilization", "GPU", "Gpu")), "temp": _num(get("Temperature", "GPU Current Temp")),
            "fan": _num(get("", "Fan Speed")), "power": power,
            "mem_used": None if used is None else int(used * mib),      # None on unified-memory machines
            "mem_total": None if total is None else int(total * mib),
            "processes": [{"pid": int(p["Process ID"]), "type": p.get("Type", ""), "name": p.get("Name", "")[:200],
                           "mem": None if (m := _num(p.get("Used GPU Memory"))) is None else int(m * mib)}
                          for p in procs if p.get("Process ID", "").isdigit()],
        })

    bus = None
    for line in text.splitlines():
        head = re.match(r"^GPU ([0-9A-Fa-f]{4,8}:[0-9A-Fa-f]{2}:[0-9A-Fa-f]{2}\.\d)\s*$", line)
        if head:
            if bus:
                close(bus)
            bus, f, procs, section = head.group(1), {}, [], ""
            continue
        if bus is None or not line.strip():
            continue
        indent = len(line) - len(line.lstrip())
        key, sep, value = line.strip().partition(" : ")
        key, value = key.strip(), value.strip()
        if not sep and line.rstrip().endswith(":"):      # "Name   :" with an empty value
            key, sep = line.strip()[:-1].strip(), ":"
        if indent <= 4:
            section = "" if sep else key
            if sep:
                f.setdefault(("", key), value)
        elif section == "Processes":
            if key == "Process ID":
                procs.append({})
            if procs and sep:
                procs[-1].setdefault(key, value)
        elif sep:
            f.setdefault((section, key), value)
    if bus:
        close(bus)
    return out


def processes(text: str) -> list[Data]:
    out = []
    for line in text.splitlines():
        p = line.split(None, 7)
        if len(p) < 7:
            continue
        try:
            out.append({"pid": int(p[0]), "user": p[1][:64], "elapsed": int(p[2]), "cpu": float(p[3]),
                        "mem_pct": float(p[4]), "rss": int(p[5]) * 1024, "comm": p[6][:64],
                        "args": redact(p[7][:200]) if len(p) > 7 else ""})
        except ValueError:
            continue
    return out


def gpu_users(cards: list[Data], procs: list[Data]) -> list[Data]:
    """GPU memory per card and user. A pid whose owner we cannot see counts as user None, not as nobody."""
    owner = {p["pid"]: p["user"] for p in procs}
    acc: dict[tuple[int, str | None], Data] = {}
    for g in cards:
        for p in g["processes"]:
            user = owner.get(p["pid"])
            row = acc.setdefault((g["index"], user), {"gpu": g["index"], "user": user, "mem": 0, "pids": 0})
            row["mem"] += p["mem"] or 0
            row["pids"] += 1
    return list(acc.values())


def keyed(text: str) -> dict[str, float]:
    """/proc/meminfo in bytes."""
    return {m[1]: float(m[2]) * (1024 if m[3] else 1)
            for m in re.finditer(r"^([\w()]+):\s+(\d+)( kB)?", text, re.M)}


def cpu(text: str) -> dict[str, list[int]]:
    """Cumulative jiffies: {'cpu': [...], 'cpu0': [...]}."""
    return {m[1]: [int(x) for x in m[2].split()] for m in re.finditer(r"^(cpu\d*)((?: +\d+){4,})", text, re.M)}


def pressure(text: str) -> dict[str, float]:
    """{'io_some': 1.25} from the avg10 values; empty where the kernel has no pressure files."""
    return {f"{m[1]}_{m[2]}": float(m[3])
            for m in re.finditer(r"^(cpu|memory|io) (some|full) avg10=(\d+\.\d+)", text, re.M)}


def mounts(df: str, dfi: str) -> list[Data]:
    def rows(text: str) -> dict[str, list[str]]:
        out = {}
        for line in text.splitlines():
            m = re.match(r"^(.+?)\s+(\S+)\s+(\d+|-)\s+(\d+|-)\s+(-?\d+|-)\s+(\d+%|-)\s+(/.*)$", line)
            if m:
                out[m[7]] = [m[1], m[2], m[3], m[4], m[5]]
        return out

    ino = rows(dfi)

    def val(x: str, k: int = 1) -> int | None:
        return None if x == "-" else int(x) * k

    skip = {"devtmpfs", "squashfs", "overlay", "efivarfs", "ramfs"}
    return [{"mount": mp[:300], "device": r[0][:300], "fstype": r[1], "size": val(r[2], 1024), "used": val(r[3], 1024),
             "avail": val(r[4], 1024), "inodes": val(ino[mp][2]) if mp in ino else None,
             "inodes_used": val(ino[mp][3]) if mp in ino else None}
            for mp, r in rows(df).items() if r[1] not in skip and (r[1] != "tmpfs" or mp == "/dev/shm")]


def diskstats(text: str) -> dict[str, Data]:
    """Cumulative counters per whole device; sectors are 512 bytes."""
    out = {}
    for line in text.splitlines():
        p = line.split()
        if len(p) < 14 or not p[0].isdigit() or not all(x.isdigit() for x in p[3:14]) \
                or re.match(r"^(loop|ram|zram|sr)\d|^(sd|vd|hd|xvd)[a-z]+\d+$|^(nvme|mmcblk)\d+.*p\d+$", p[2]):
            continue
        n = [int(x) for x in p[3:14]]
        out[p[2]] = {"reads": n[0], "read_bytes": n[2] * 512, "read_ms": n[3], "writes": n[4],
                     "write_bytes": n[6] * 512, "write_ms": n[7], "busy_ms": n[9]}
    return out


def disks(text: str) -> list[Data]:
    out = []
    for line in text.splitlines():
        p = line.split("|", 3)
        if len(p) == 4 and p[2].isdigit() and not re.match(r"(loop|ram|zram)\d", p[0]):
            out.append({"device": p[0], "rotational": p[1] == "1", "size": int(p[2]) * 512, "model": p[3].strip()[:100]})
    return out


def temps(text: str) -> list[Data]:
    return [{"sensor": m[1], "celsius": int(m[2]) / 1000, "device": m[3] or None}
            for m in re.finditer(r"^(hwmon\d+)\|(-?\d+)\|(\w*)$", text, re.M)]


def raid(text: str) -> list[Data]:
    """/proc/mdstat. Degraded: fewer disks up than expected, or a disk marked failed."""
    out: list[Data] = []
    for line in text.splitlines():
        m = re.match(r"^(md\w+) : (active|inactive)\s*(.*)$", line)
        if m:
            out.append({"array": m[1], "active": m[2] == "active", "want": None, "up": None,
                        "degraded": m[2] != "active" or "(F)" in m[3], "rebuilding": False})
        elif out and (n := re.search(r"\[(\d+)/(\d+)\]", line)):
            out[-1].update(want=int(n[1]), up=int(n[2]), degraded=out[-1]["degraded"] or int(n[2]) < int(n[1]))
        elif out and re.search(r"\b(recovery|resync|reshape)\b", line):
            out[-1]["rebuilding"] = True
    return out


def zpools(text: str) -> list[Data]:
    out = []
    for line in text.splitlines():
        p = line.split()      # tabs arrive as spaces; pool names contain none
        if len(p) == 4:
            out.append({"pool": p[0], "health": p[3], "degraded": p[3] != "ONLINE"})
    return out


def nfs(text: str) -> list[Data]:
    """Cumulative operations and total execution time per NFS mount and operation."""
    out: list[Data] = []
    mount = None
    for line in text.splitlines():
        m = re.match(r"^device (.+) mounted on (.+) with fstype nfs\S*", line)
        if m:
            mount = m[2][:300]
            continue
        p = line.split()
        if mount and len(p) >= 9 and p[0] in ("READ:", "WRITE:", "GETATTR:") and all(x.isdigit() for x in p[1:9]):
            out.append({"mount": mount, "op": p[0][:-1], "ops": int(p[1]), "exec_ms": int(p[8])})
    return out


def network(text: str) -> dict[str, Data]:
    return {m[1]: {"rx": int(m[2]), "tx": int(m[3])}
            for m in re.finditer(r"^\s*([\w.@-]+):\s*(\d+)(?:\s+\d+){7}\s+(\d+)", text, re.M) if m[1] != "lo"}


def logins(text: str) -> list[str]:
    return sorted({line.split()[0][:64] for line in text.splitlines() if line.split()})


def slurm(text: str) -> list[Data]:
    out = []
    for line in text.splitlines():
        p = line.split("|", 7)
        if len(p) == 8:
            out.append(dict(zip(("id", "user", "state", "elapsed", "nodes", "where", "gres", "name"),
                                (x[:200] for x in p), strict=True)))
    return out


def directory(raw: bytes) -> Data:
    """One line of `dirs`: the directory and what is directly in it. Unreadable paths are skipped, with a note."""
    d = document(raw)
    path = d.get("dir", "").rstrip("\n")[:500]
    rc: str | None = None
    own: int | None = None
    children: list[Data] = []
    for line in d.get("result", "").splitlines():
        if line.startswith("rc "):
            rc = line[3:].strip()
            continue
        parts = line.split("|", 2)
        if len(parts) == 3 and parts[1].isdigit():
            size = int(parts[1]) * 1024
            if parts[2] == path:
                own = size
            else:
                children.append({"path": parts[2][:500], "owner": parts[0][:64], "bytes": size})
    if rc == "124":
        error: str | None = "time limit"
    elif own is None:
        error = "not readable"
    else:
        error = None if rc == "0" else "some paths could not be read"
    return {"dir": path, "bytes": own, "error": error,
            "children": sorted(children, key=lambda c: -c["bytes"])[:50]}


def cards(text: str) -> list[Data]:
    """`nvidia-smi --query-gpu`, one line per card; only as many fields as the collector asks for."""
    out = []
    mib = 1024 * 1024
    for line in text.splitlines():
        f = [x.strip() for x in line.split(",", 9)]
        if len(f) != 10 or not f[0].startswith("GPU-") or not f[1].isdigit():
            continue
        used, total = _num(f[3]), _num(f[4])
        out.append({"uuid": f[0], "index": int(f[1]), "name": f[9][:100], "util": _num(f[2]), "temp": _num(f[5]),
                    "power": _num(f[6]), "fan": _num(f[7]), "throttle": throttle(f[8]), "processes": [],
                    "mem_used": None if used is None else int(used * mib),
                    "mem_total": None if total is None else int(total * mib)})
    return out


def throttle(mask: str) -> list[str]:
    """Why a card runs below its clock. Idle and application limits are normal and left out."""
    try:
        m = int(mask, 16)
    except ValueError:
        return []
    return ((["thermal"] if m & 0x60 else []) + (["power"] if m & 0x84 else [])
            + (["hardware"] if m & 0x8 and not m & 0x40 else []))


def pmon(text: str) -> dict[int, list[Data]]:
    """`nvidia-smi pmon -s um` by card. There can be several rounds in one text: utilisation is their average and the
    process list is the last round's."""
    cols: dict[str, int] = {}
    rounds: dict[int, list[dict[int, Data]]] = {}
    for line in text.splitlines():
        f = line.split()
        if line.startswith("# gpu"):
            cols = {n: i for i, n in enumerate(f[1:])}
            continue
        if not cols or len(f) < 4 or not f[0].isdigit() or not {"sm", "fb", "pid", "type"} <= set(cols):
            continue
        r = rounds.setdefault(int(f[0]), [{}])
        pid = f[cols["pid"]]
        if not pid.isdigit():            # "-": no process on this card in this round
            r.append({})
            continue
        if int(pid) in r[-1]:
            r.append({})
        if len(f) > cols["fb"]:
            sm, fb = _num(f[cols["sm"]]), _num(f[cols["fb"]])
            r[-1][int(pid)] = {"pid": int(pid), "type": f[cols["type"]], "util": sm,
                               "mem": None if fb is None else int(fb * 1024 * 1024)}
    out = {}
    for gpu, r in rounds.items():
        while len(r) > 1 and not r[0]:
            r.pop(0)
        last = r[-1]
        for num, row in last.items():
            seen = [x[num]["util"] or 0 for x in r if num in x]
            row["util"] = round(sum(seen) / len(seen), 1)
        out[gpu] = list(last.values())
    return out


def static(text: str) -> Data:
    out: Data = {"driver": None, "cuda": None, "cards": {}}
    uuid = None
    for line in text.splitlines():
        k, _, v = (x.strip() for x in line.partition(" : "))
        if k == "Driver Version":
            out["driver"] = v[:20]
        elif k == "CUDA Version":
            out["cuda"] = v.split()[0][:10] if v else None
        elif k == "GPU UUID":
            uuid = v
        elif uuid and k in ("GPU Slowdown Temp", "GPU Shutdown Temp"):
            out["cards"].setdefault(uuid, {})[k.split()[1].lower()] = _num(v)
    return out


def processes2(text: str) -> list[Data]:
    out = []
    for line in text.splitlines():
        p = line.split(None, 7)
        if len(p) < 8:
            continue
        try:
            out.append({"pid": int(p[0]), "sess": int(p[1]), "user": p[2][:64], "elapsed": int(p[3]), "cpu": float(p[4]),
                        "mem_pct": float(p[5]), "rss": int(p[6]) * 1024, "args": redact(p[7][:200])})
        except ValueError:
            continue
    return out


def user_totals(text: str) -> list[Data]:
    out = []
    for line in text.splitlines():
        p = line.split("|")
        try:
            if len(p) == 4 and p[0]:
                out.append({"user": p[0][:64], "processes": int(p[1]), "cpu": round(float(p[2]), 1), "rss": int(float(p[3]) * 1024)})
        except ValueError:
            continue
    return out


def containers(text: str) -> dict[int, str]:
    return {int(m[1]): m[2][:12] for m in re.finditer(r"^(\d+)\|.*?([0-9a-f]{64})$", text, re.M)}


def sample(raw: bytes) -> Data:
    s = document(raw)

    def t(k: str) -> str:
        return s.get(k, "")

    new = "cards" in s
    if new:
        gpu_list, st = cards(t("cards")), static(t("static"))
        per = pmon(t("pmon"))
        for g in gpu_list:
            g["processes"] = per.get(g["index"], [])
            g["listed"] = g["index"] in per
            g["slowdown"] = st["cards"].get(g["uuid"], {}).get("slowdown")
        procs = processes2(t("ps"))
    else:                                   # collector 1, still allowed by key lines added before
        gpu_list, procs, st = gpus(t("gpu")), processes(t("ps")), {"driver": None, "cuda": None}
    oom = re.search(r"^oom_kill (\d+)", t("vmstat"), re.M)
    return {
        "time": _num(t("time")), "kernel": t("uname").strip()[:200], "uptime": _num(t("uptime")),
        "gpus": gpu_list, "processes": procs, "gpu_users": gpu_users(gpu_list, procs), "collector": 2 if new else 1,
        "driver": st["driver"], "cuda": st["cuda"], "has_process_util": new,
        "containers": containers(t("cgroups")), "user_totals": user_totals(t("users")),
        "oom_kills": int(oom[1]) if oom else None,
        "cpu_temp": max((int(x) / 1000 for x in re.findall(r"^\d{3,6}$", t("cputemp"), re.M)), default=None),
        "load": [float(x) for x in re.findall(r"\d+\.\d+", t("loadavg"))[:3]], "cpu": cpu(t("stat")),
        "memory": keyed(t("meminfo")), "pressure": pressure(t("pressure")), "mounts": mounts(t("df"), t("dfi")),
        "diskstats": diskstats(t("diskstats")), "disks": disks(t("disks")), "disk_temps": temps(t("temps")),
        "raid": raid(t("mdstat")), "zpools": zpools(t("zpool")), "nfs": nfs(t("nfs")), "network": network(t("netdev")),
        "logins": logins(t("who")), "slurm": slurm(t("slurm")), "smart": t("smart"),
    }
