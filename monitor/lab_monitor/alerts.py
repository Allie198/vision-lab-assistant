"""Alerts about machines, and which GPUs are free (ADR 0055). It only looks at stored samples: nothing here connects to a
machine or changes one. Alerts hold no user names, programs or command lines."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from lab_monitor.collect.derive import IDLE_UTIL, MIN_HELD
from lab_monitor.config import get_settings
from lab_monitor.db import Conn

Data = dict[str, Any]
Key = tuple[str, str]                      # kind, subject
GB = 2**30
IN_A_ROW = {"disk": 4, "hot": 4, "idle": 2}   # this many bad samples open an alert
ANSWERS = 4                                # this many new samples, none of them late, end a "not answering" alert
SPREAD = 5                                 # degrees, or percent of a disk: how far it must recover before it counts as over
KEEP_DAYS = 30
READ_ONLY_FS = ("iso9660", "udf")          # always full
FITS = 0.97                                # a card sold as 24 GB reports a little less, and the driver takes some
FRESH_S = 120                              # the page's own limit for "no recent data"

Finding = tuple[bool | None, int | None]   # True: bad, False: fine, None: in between, change nothing
streaks: dict[UUID, dict[Key, int]] = {}   # >0 bad in a row, <0 fine in a row
answering: dict[UUID, tuple[int, Any]] = {}   # new samples in a row, and the last one's time, while a "not answering" alert is open


def findings(s: Data) -> dict[Key, Finding]:
    c = get_settings()
    out: dict[Key, Finding] = {}
    for m in s["mounts"][:64]:
        if m["mount"] == "/dev/shm" or m["fstype"] in READ_ONLY_FS or (m["size"] or 0) < GB or m["used"] is None or m["avail"] is None:
            continue
        free = max(m["avail"], 0)
        full = 100 * m["used"] / ((m["used"] + free) or 1)          # as df counts it: space kept for root is not free
        bad = full >= c.alert_disk_pct and free < c.alert_disk_free_gb * GB
        fine = full < c.alert_disk_pct - SPREAD or free > 1.2 * c.alert_disk_free_gb * GB
        out["disk", m["mount"].replace("\x00", "")] = (True if bad else False if fine else None, int(full))
    for g in s["gpus"][:32]:
        card = str(g["index"])
        if g["temp"] is not None:
            limit = g["slowdown"] - c.alert_hot_margin if g.get("slowdown") else c.alert_hot_c
            slowed = "thermal" in (g.get("throttle") or [])
            out["hot", card] = (True if slowed or g["temp"] >= limit else False if g["temp"] <= limit - SPREAD else None, int(g["temp"]))
        held = [p for p in g["processes"] if (p["mem"] or 0) >= MIN_HELD]
        idle = min((p.get("idle_s") or 0 for p in held), default=0)
        works = any((p.get("util") or 0) >= IDLE_UTIL or p.get("active_on") for p in held)
        # a restarted worker has forgotten how long a process was idle, so only real work or a freed card ends this one
        over = works or (not held and g.get("unowned") is not None)
        out["idle", card] = (True if g.get("state") == "held_idle" and idle >= c.alert_idle_h * 3600 else False if over else None,
                             idle // 3600 if idle >= 3600 else None)
    return out


def _open(c: Conn, host: UUID, kind: str, subject: str, value: int | None) -> None:
    c.execute("insert into alerts (host_id, kind, subject, value) values (%s, %s, %s, %s)"
              " on conflict (host_id, kind, subject) where resolved_at is null do nothing", (host, kind, subject, value))


def evaluate(c: Conn, host: UUID, s: Data) -> None:
    """After each sample. One bad or one fine sample changes nothing."""
    found = findings(s)
    seen = streaks.setdefault(host, {})
    rows = c.execute("select id, kind, subject, value from alerts where host_id = %s and kind <> 'down' and resolved_at is null",
                     (host,)).fetchall()
    current = {(r["kind"], r["subject"]): r for r in rows}
    for key in set(found) | set(current) | set(seen):
        bad, value = found.get(key, (False, None))      # a card or disk that is gone counts as fine, after a while
        if key[0] == "disk" and not s["mounts"]:        # no disk was read at all (a hung network disk): that says nothing
            bad = None
        n = seen.get(key, 0)
        n = 0 if bad is None else max(n, 0) + 1 if bad else min(n, 0) - 1
        if n <= 0 and key not in current:
            seen.pop(key, None)
            continue
        seen[key] = n
        if key not in current:
            if n >= IN_A_ROW[key[0]]:
                _open(c, host, key[0], key[1], value)
        elif -n >= get_settings().alert_clear_samples:
            c.execute("update alerts set resolved_at = now() where id = %s", (current[key]["id"],))
            del seen[key]
        elif bad is not False and value is not None and value != current[key]["value"]:
            c.execute("update alerts set value = %s where id = %s", (value, current[key]["id"]))


def sweep(c: Conn, running_for: float) -> None:
    """Every few seconds: machines that stopped answering, and alerts of machines nobody watches any more. Right after a
    start every sample is old, so silence counts only once the worker itself has run long enough to hear something."""
    limit = get_settings().alert_down_s
    c.execute("update alerts a set resolved_at = now() from hosts h where h.id = a.host_id and a.resolved_at is null and h.status <> 'active'")
    c.execute("delete from alerts where resolved_at < now() - make_interval(days => %s)", (KEEP_DAYS,))
    rows = c.execute("select h.id, extract(epoch from now() - s.at)::float8 as age, s.at, a.id as alert from hosts h join samples s on s.host_id = h.id"
                     " left join alerts a on a.host_id = h.id and a.kind = 'down' and a.resolved_at is null"
                     " where h.status = 'active' and h.transport = 'ssh'").fetchall()
    for r in rows:
        if r["age"] > limit:
            answering.pop(r["id"], None)
            if r["alert"] is None and running_for > limit:
                _open(c, r["id"], "down", "", None)
        elif r["alert"] is not None and r["age"] < FRESH_S:
            n, last = answering.get(r["id"], (0, None))
            if r["at"] == last:         # one sample and then silence is not an answer
                continue
            answering[r["id"]] = (n + 1, r["at"])
            if n + 1 >= ANSWERS:
                del answering[r["id"]]
                c.execute("update alerts set resolved_at = now() where id = %s", (r["alert"],))


def merge(rows: list[Data], disks: list[Data]) -> list[Data]:
    """One entry for a network disk that several machines report as full. rows: open alerts the caller sees; disks: the
    network disks of the machines the caller sees. Muted alerts are left as they are."""
    same = {(d["host_id"], d["mount"]): (d["device"], d["size"]) for d in disks
            if not d["device"].startswith(("localhost:", "127.", "//localhost", "//127."))}
    first: dict[tuple, Data] = {}
    out = []
    for r in sorted(rows, key=lambda r: r["opened_at"]):
        r["also"] = []
        key = same.get((r["host_id"], r["subject"])) if r["kind"] == "disk" and not r["muted"] else None
        if key is not None and key in first:
            first[key]["also"].append(r["host"])
            continue
        if key is not None:
            first[key] = r
        out.append(r)
    return out[::-1]


def forget(active: set[UUID]) -> None:
    for h in set(streaks) - active:
        del streaks[h]
    for h in set(answering) - active:
        del answering[h]


def is_free(g: Data) -> bool:
    """Nobody holds it, as the machine card says, and nothing small is computing on it either."""
    return g.get("state") == "free" and (g["util"] is None or g["util"] < IDLE_UTIL)


def mark_free(s: Data, before: Data | None, gap: float | None) -> None:
    """How long each card has been free, kept in the sample so a restart does not lose it. A gap in the samples starts
    the count again: nobody looked in between."""
    old = {g.get("uuid") or g["index"]: g for g in (before or {}).get("gpus", [])} if gap is not None and gap <= FRESH_S else {}
    for g in s["gpus"]:
        prev = old.get(g.get("uuid") or g["index"], {}).get("free_s")
        g["free_s"] = None if not is_free(g) else 0.0 if prev is None or gap is None else round(prev + gap, 1)


def find_free(rows: list[Data], need_gb: float, count: int) -> Data:
    """rows: the machines the caller may use, with `age` and `data`. Old data is never called free."""
    found: list[Data] = []
    silent: list[Data] = []
    close: list[Data] = []
    for h in rows:
        if h["data"] is None or h["age"] is None or h["age"] > FRESH_S or h["status"] != "active":
            silent.append({"name": h["name"], "age": h["age"]})
            continue
        free = [{"index": g["index"], "name": g["name"], "free": g["mem_total"] - g["mem_used"], "total": g["mem_total"],
                  "free_for": None if g.get("free_s") is None else int(g["free_s"])}
                for g in h["data"]["gpus"] if is_free(g) and g["mem_total"] is not None and g["mem_used"] is not None]
        cards = [g for g in free if g["free"] >= need_gb * GB * FITS]
        if len(cards) >= count:
            # the smallest cards that fit, so the big ones stay for those who need them; then the longest free
            cards.sort(key=lambda g: (g["total"], -(g["free_for"] or 0), g["index"]))
            found.append({"host_id": h["id"], "name": h["name"], "own": h["own"], "age": h["age"], "gpus": cards})
        elif free:
            close.append({"host_id": h["id"], "name": h["name"], "own": h["own"], "fit": len(cards), "free": len(free),
                          "largest": max(g["free"] for g in free)})
    found.sort(key=lambda m: (max(g["total"] for g in m["gpus"][:count]), -min(g["free_for"] or 0 for g in m["gpus"][:count]), m["name"]))
    close.sort(key=lambda m: (-m["fit"], -m["largest"], -m["free"], m["name"]))
    return {"machines": found, "silent": silent, "close": [] if found else close[:3]}
