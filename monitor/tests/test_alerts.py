"""Alerts and free GPUs (ADR 0055): no flapping, nothing stale called free, nobody sees another member's machine."""

from __future__ import annotations

import json
from uuid import uuid4

import psycopg
import pytest
from fastapi.testclient import TestClient

from lab_monitor import alerts, worker
from lab_monitor.app import app
from lab_monitor.collect.derive import Tracker
from lab_monitor.config import get_settings
from lab_monitor.db import caller_tx, worker_tx
from lab_monitor.identity import Caller

from .conftest import ids_token
from .test_derive import CARDS, G, row, sample

A, B, ADMIN = uuid4(), uuid4(), uuid4()
FREE = dict(pmon=row(0, "-", "-", "-") + row(1, "-", "-", "-"),
            cards=CARDS.replace("60, 24000", "0, 12").replace("15, 10500", "0, 10"))


def api(user, role="member") -> TestClient:
    return TestClient(app, headers={"Authorization": f"Bearer {ids_token(user, role)}"})


@pytest.fixture(autouse=True)
def clean():
    alerts.streaks.clear()
    alerts.answering.clear()
    worker.trackers.clear()


def add(cls="pool", owner=ADMIN, ip="10.0.0.1", name="h", s=None, age=0, shared=False, free_s=None):
    s = s or Tracker().update(sample(**FREE), 1)
    alerts.mark_free(s, None, None)
    for g in s["gpus"]:
        if free_s is not None and g["free_s"] is not None:
            g["free_s"] = free_s
    with worker_tx() as c:
        h = c.execute("insert into hosts (class, owner_id, created_by, name, host, addresses, ssh_user, status, shared)"
                      " values (%s, %s, %s, %s, %s, %s::inet[], 'mon', 'active', %s) returning id",
                      (cls, owner, owner, name, ip, [ip], shared)).fetchone()["id"]
        c.execute("insert into samples (host_id, data, at) values (%s, %s, now() - make_interval(secs => %s))", (h, json.dumps(s), age))
    return h


def feed(h, s, n=1):
    for _ in range(n):
        with worker_tx() as c:
            alerts.evaluate(c, h, s)


def sweep(n=1, running=9999.0):
    for _ in range(n):
        with worker_tx() as c:
            alerts.sweep(c, running)


def opened(user=A, role="member"):
    return [(a["kind"], a["subject"], a["value"]) for a in api(user, role).get("/alerts").json()["open"]]


def state(temp=50, pct=10, total=1000 * G, idle=None, util=0, unowned=0, **kw):
    used = total * pct // 100
    procs = [] if idle is None else [{"pid": 1, "mem": 5 * G, "idle_s": idle, "util": util, "active_on": [], "user": "bob", "program": "x"}]
    return {"mounts": [{"mount": "/data", "fstype": "ext4", "size": total, "used": used, "avail": total - used}],
            "gpus": [{"index": 0, "temp": temp, "slowdown": 90, "throttle": [], "processes": procs, "unowned": unowned,
                      "state": "held_idle" if idle and idle >= 600 else "busy" if procs else "free"} | kw]}


def test_a_hot_card_opens_once_and_ends_only_after_it_stays_cool(db):
    h = add()
    feed(h, state(86), 3)
    feed(h, state(50))
    feed(h, state(86), 3)
    assert opened() == []                                   # never four in a row
    feed(h, state(86))
    feed(h, state(87), 3)
    assert opened() == [("hot", "0", 87)]
    feed(h, state(83), 60)                                  # cooler, but not clearly
    feed(h, state(60), 19)
    feed(h, state(86))
    feed(h, state(60), 19)
    assert len(opened()) == 1
    feed(h, state(60))
    assert opened() == []
    got = api(A).get("/alerts").json()["resolved"]
    assert [(x["kind"], x["resolved_at"] is not None) for x in got] == [("hot", True)]
    assert got[0]["value"] == 86                            # how bad it was, not how cool it is now
    feed(h, state(40, throttle=["thermal"]), 4)             # the card itself says it slowed down
    assert len(opened()) == 1


def test_a_full_disk_but_not_a_big_one_with_room(db):
    h = add()
    feed(h, state(pct=97, total=20_000 * G), 9)             # 600 GB left
    assert opened() == []
    feed(h, state(pct=97), 4)
    assert opened() == [("disk", "/data", 97)]
    feed(h, state(pct=92), 60)
    assert opened() == [("disk", "/data", 92)]
    feed(h, {"mounts": [], "gpus": []}, 60)                 # df gave nothing at all, as with a hung network disk
    assert opened() == [("disk", "/data", 92)]
    other = state(pct=1)
    other["mounts"][0]["mount"] = "/"
    feed(h, other, 20)                                      # unmounted
    assert opened() == []
    for kw in ({"mount": "/dev/shm"}, {"fstype": "iso9660"}, {"size": 1000}):
        s = state(pct=99)
        s["mounts"][0] |= kw
        feed(h, s, 9)
    assert opened() == []


def test_idle_memory_survives_a_worker_restart_and_names_nobody(db):
    h = add()
    feed(h, state(idle=3 * 3600), 9)
    assert opened() == []
    feed(h, state(idle=5 * 3600), 2)
    assert opened() == [("idle", "0", 5)]
    feed(h, state(idle=20), 60)                             # the restarted worker counts from zero
    feed(h, state(unowned=None, state="unknown"), 60)       # the process list was not read
    assert opened() == [("idle", "0", 5)]
    assert "bob" not in api(A).get("/alerts").text
    feed(h, state(idle=20, util=80), 20)
    assert opened() == []


def test_the_stored_sample_path_uses_the_existing_idle_rule(db):
    h = add()
    t = worker.trackers[h] = Tracker()
    raw = lambda: json.dumps({"v": 2, "cards": CARDS, "pmon": "# gpu        pid  type    sm   mem   enc   dec    fb   command\n" + row(1, 200, 0, 10400),  # noqa: E731
                              "ps": "200 60 bob 90000 0.0 1.0 1000000 python x.py\n", "static": "", "cgroups": "", "users": ""}).encode()
    worker._store(h, raw())
    t.active_at[(1, 200)] -= 5 * 3600
    worker._store(h, raw())
    worker._store(h, raw())
    assert ("idle", "1", 5) in opened()


def test_not_answering(db):
    h = add(age=170)
    sweep()
    with worker_tx() as c:
        c.execute("update samples set at = now() - interval '200 seconds'")
    sweep(running=60)                                       # the worker has just started: everything is old
    assert opened() == []
    sweep(3)
    assert opened() == [("down", "", None)]
    def answer(n=1):
        for _ in range(n):
            with worker_tx() as c:
                c.execute("update samples set at = now()")
            sweep()

    answer()
    sweep(60)                                               # one sample, and nothing after it
    assert len(opened()) == 1
    with worker_tx() as c:
        c.execute("update samples set at = now() - interval '200 seconds'")
    sweep()
    answer(3)
    assert len(opened()) == 1
    answer()
    assert opened() == []
    feed(h, state(86), 4)
    with worker_tx() as c:
        c.execute("update hosts set status = 'paused' where id = %s", (h,))
    sweep()
    assert opened() == []


def test_one_open_alert_per_subject_and_old_ones_are_deleted(db):
    h = add()
    feed(h, state(86), 4)
    alerts.streaks.clear()
    feed(h, state(86), 9)
    assert len(opened()) == 1
    with pytest.raises(psycopg.errors.UniqueViolation), worker_tx() as c:
        c.execute("insert into alerts (host_id, kind, subject) values (%s, 'hot', '0')", (h,))
    with worker_tx() as c:
        c.execute("update alerts set resolved_at = now() - interval '31 days'")
    sweep()
    with worker_tx() as c:
        assert c.execute("select count(*) as n from alerts").fetchone()["n"] == 0


def test_a_trouble_that_comes_back_is_one_line(db):
    h, h2 = add(), add(ip="10.0.0.2", name="h2")
    for _ in range(3):
        feed(h, state(86), 4)
        feed(h, state(50), 20)
    feed(h2, state(86), 4)
    feed(h2, state(50), 20)
    with worker_tx() as c:
        c.execute("insert into alerts (host_id, kind, subject, opened_at, resolved_at)"
                  " values (%s, 'hot', '0', now() - interval '9 days', now() - interval '8 days')", (h,))
    got = api(A).get("/alerts").json()
    assert [(a["host"], a["times"]) for a in got["resolved"]] == [("h2", 1), ("h", 3)] and got["open"] == []
    feed(h, state(86), 4)
    got = api(A).get("/alerts").json()
    assert [(a["host"], a["times"]) for a in got["open"]] == [("h", 4)] and [a["host"] for a in got["resolved"]] == ["h2"]
    api(A).post("/alerts/mute", json={"host_id": str(h2), "muted": True})
    assert api(A).get("/alerts").json()["resolved"] == []


def test_one_network_disk_on_several_machines_is_one_alert(db):
    def full(device="nas:/data", fstype="nfs4"):
        s = state(pct=97)
        s["mounts"][0] |= {"device": device, "fstype": fstype}
        return s

    h = [add(name=n, ip=f"10.0.0.{i}", s=full(*d) | {"gpus": []}, **kw) for i, (n, d, kw) in enumerate([
        ("a", (), {}), ("b", (), {}), ("hidden", (), dict(cls="personal", owner=B)), ("local", ("/dev/sda", "ext4"), {}), ("local2", ("/dev/sda", "ext4"), {}),
        ("loop", ("localhost:/data",), {}), ("loop2", ("localhost:/data",), {})], 1)]
    for x in h:
        feed(x, full(), 4)

    def seen(user):
        return sorted((a["host"], a["also"]) for a in api(user).get("/alerts").json()["open"])

    single = [(n, []) for n in ("local", "local2", "loop", "loop2")]
    assert seen(A) == [("a", ["b"]), *single]               # nothing about a machine A cannot see
    assert seen(B) == [("a", ["b", "hidden"]), *single]
    assert "nas:" not in api(A).get("/alerts").text
    api(A).post("/alerts/mute", json={"host_id": str(h[0]), "muted": True})
    assert seen(A) == [("a", []), ("b", []), *single]       # muting one machine does not hide the others


def test_mutes_are_ones_own(db):
    h, h2 = add(), add(ip="10.0.0.2", name="h2")
    for x in (h, h2):
        feed(x, state(86), 4)

    def muted(user):
        return sorted(a["host"] for a in api(user).get("/alerts").json()["open"] if a["muted"])

    for _ in range(2):      # twice is not an error
        assert api(A).post("/alerts/mute", json={"host_id": str(h), "muted": True}).status_code == 200
    assert muted(A) == ["h"] and muted(B) == []
    api(A).post("/alerts/mute", json={"kind": "hot", "muted": True})
    assert muted(A) == ["h", "h2"] and len(api(A).get("/alerts").json()["mutes"]) == 2 and api(B).get("/alerts").json()["mutes"] == []
    api(B).post("/alerts/mute", json={"kind": "hot", "muted": False})
    assert muted(A) == ["h", "h2"]
    api(A).post("/alerts/mute", json={"kind": "hot", "muted": False})
    assert muted(A) == ["h"]
    for bad in ({"muted": True}, {"kind": "hot", "host_id": str(h), "muted": True}, {"kind": "ecc", "muted": True}):
        assert api(A).post("/alerts/mute", json=bad).status_code == 422
    with pytest.raises(psycopg.errors.InsufficientPrivilege), caller_tx(Caller(A)) as c:
        c.execute("insert into alert_mutes (user_id, kind) values (%s, 'hot')", (B,))


def test_leak_alerts_and_free_gpus_of_another_members_machine(db):
    mine, theirs = add("personal", A, "10.0.0.2", "mine"), add("personal", B, "10.0.0.3", "secret-b")
    stale = add("personal", B, "10.0.0.4", "stale-b", age=900)
    pool, shared = add(), add("personal", B, "10.0.0.5", "shown-b", shared=True)
    for x in (mine, theirs, pool, shared):
        feed(x, state(86), 4)
    sweep()

    def hosts(user, role="member"):
        r = api(user, role)
        return ({a["host"] for a in r.get("/alerts").json()["open"]},
                {m["name"] for m in r.get("/free-gpus").json()["machines"]}, {m["name"] for m in r.get("/free-gpus").json()["silent"]})

    assert hosts(A) == ({"mine", "h", "shown-b"}, {"mine", "h"}, set())      # shared: seen, but not offered for use
    assert hosts(B) == ({"secret-b", "stale-b", "h", "shown-b"}, {"secret-b", "h", "shown-b"}, {"stale-b"})
    assert hosts(ADMIN, "admin") == ({"mine", "secret-b", "stale-b", "h", "shown-b"}, {"h"}, set())   # sees all, may use the pool
    def close(user, role="member"):      # the "free, but too small" list names only machines one may use
        return {m["name"] for m in api(user, role).get("/free-gpus", params={"memory_gb": 900}).json()["close"]}

    assert close(A) == {"mine", "h"} and close(B) == {"secret-b", "h", "shown-b"} and close(ADMIN, "admin") == {"h"}
    for x in (theirs, stale):
        assert api(A).post("/alerts/mute", json={"host_id": str(x), "muted": True}).status_code == 404
    with pytest.raises(psycopg.errors.InsufficientPrivilege), caller_tx(Caller(A)) as c:
        c.execute("insert into alert_mutes (user_id, host_id) values (%s, %s)", (A, theirs))
    with caller_tx(Caller(A)) as c:
        assert c.execute("select 1 from alerts where host_id = any(%s)", ([theirs, stale],)).fetchall() == []
    for sql in ("update alerts set resolved_at = now()", "delete from alerts", "insert into alerts (host_id, kind) values (gen_random_uuid(), 'hot')"):
        with pytest.raises(psycopg.errors.InsufficientPrivilege), caller_tx(Caller(ADMIN, True)) as c:
            c.execute(sql)
    api(A).post("/alerts/mute", json={"host_id": str(shared), "muted": True})
    with worker_tx() as c:      # sharing ends: its alerts and even its name in one's own mutes are gone
        c.execute("update hosts set shared = false where id = %s", (shared,))
    assert "shown-b" not in api(A).get("/alerts").text
    with psycopg.connect(get_settings().db_mcp_url) as c, pytest.raises(psycopg.errors.InsufficientPrivilege):
        c.execute("select 1 from monitor.alerts")      # the agent's tools have no right to alerts


def test_free_gpus_are_ranked_and_never_stale(db):
    def find(**q):
        r = api(A).get("/free-gpus", params=q)
        assert r.status_code == 200
        return [(m["name"], [g["index"] for g in m["gpus"]]) for m in r.json()["machines"]]

    add(name="new", free_s=10)
    add(name="long", ip="10.0.0.2", free_s=5000)
    add(name="old", ip="10.0.0.3", age=121)
    busy = Tracker().update(sample(row(0, 100, 60, 23000) + row(1, "-", "-", "-"), cards=CARDS.replace("15, 10500", "0, 10")), 1)
    add(name="half", ip="10.0.0.4", s=busy, free_s=99)
    assert find() == [("long", [1, 0]), ("half", [1]), ("new", [1, 0])]           # smallest card that fits, then longest free
    assert find(memory_gb=20) == [("long", [0]), ("new", [0])] and find(memory_gb=30) == []
    assert find(count=2) == [("long", [1, 0]), ("new", [1, 0])] and find(count=2, memory_gb=20) == []
    r = api(A).get("/free-gpus", params={"memory_gb": 20}).json()
    assert r["machines"][0]["gpus"][0]["free_for"] == 5000 and r["machines"][0]["age"] < 30
    assert [s["name"] for s in r["silent"]] == ["old"]
    nominal = int(next(g for g in Tracker().update(sample(**FREE), 1)["gpus"] if g["index"] == 0)["mem_total"] / G)
    assert find(memory_gb=nominal) == [("long", [0]), ("new", [0])]             # sold as this much; the driver keeps a little
    none = api(A).get("/free-gpus", params={"memory_gb": 20, "count": 2}).json()
    assert [(m["name"], m["fit"], m["free"]) for m in none["close"]] == [("long", 1, 2), ("new", 1, 2), ("half", 0, 1)]
    assert r["close"] == [] and "old" not in str(none["close"])
    for bad in ({"count": 0}, {"count": 17}, {"memory_gb": -1}, {"memory_gb": "nan"}, {"memory_gb": "inf"}):
        assert api(A).get("/free-gpus", params=bad).status_code == 422, bad
    text = api(A).get("/free-gpus").text
    assert "ali" not in text and "train.py" not in text


def test_how_long_a_card_is_free():
    def s(**kw):
        return Tracker().update(sample(**(FREE | kw)), 1)

    a, b = s(), s()
    alerts.mark_free(a, None, None)
    alerts.mark_free(b, a, 15.0)
    assert [g["free_s"] for g in a["gpus"] + b["gpus"]] == [0, 0, 15, 15]
    c = s()
    alerts.mark_free(c, b, 500.0)                           # nobody looked for a while
    assert [g["free_s"] for g in c["gpus"]] == [0, 0]
    d = s(cards=CARDS.replace("60, 24000", "80, 12").replace("15, 10500", "0, 10"))   # computing without much memory
    alerts.mark_free(d, b, 15.0)
    assert [g["free_s"] for g in d["gpus"]] == [None, 30]
    e = s(pmon="")                                          # no process list: not known to be free
    alerts.mark_free(e, None, None)
    assert all(g["free_s"] is None for g in e["gpus"])
