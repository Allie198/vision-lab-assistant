"""History: what each part needs, who may read it, and no repeated nightly connections."""

from __future__ import annotations

import asyncio
import json
import time
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from lab_monitor import history, worker
from lab_monitor.app import app
from lab_monitor.config import get_settings
from lab_monitor.db import worker_tx

from .conftest import ids_token
from .test_derive import CARDS, HEAD, row

A, B = uuid4(), uuid4()


def api(user) -> TestClient:
    return TestClient(app, headers={"Authorization": f"Bearer {ids_token(user)}"})


@pytest.fixture
def host(db):
    worker.trackers.clear()
    worker.tried.clear()
    with worker_tx() as c:
        h = c.execute("insert into hosts (class, owner_id, created_by, name, host, addresses, ssh_user, status, watched_dirs)"
                      " values ('personal', %s, %s, 'box', '10.0.0.1', '{10.0.0.1}', 'mon', 'active', '{/home}') returning id", (A, A)).fetchone()["id"]
        for path in ("/home", "/old"):
            c.execute("insert into directories (host_id, path, data) values (%s, %s, %s)", (h, path, json.dumps({"dir": path, "children": []})))
    return h


def boom(*a, **kw):
    raise ConnectionError


def test_directories_do_not_need_the_recorder(host, monkeypatch):
    def get():
        r = api(A).get(f"/hosts/{host}/history")
        return r.status_code, r.json()["state"], [d["dir"] for d in r.json()["directories"]]

    monkeypatch.setattr(get_settings(), "prometheus_url", "")
    assert get() == (200, "off", ["/home"])                 # /old is no longer measured
    monkeypatch.setattr(get_settings(), "prometheus_url", "http://nowhere")
    monkeypatch.setattr(history, "_get", boom)
    assert get() == (200, "unavailable", ["/home"])
    assert api(A).get(f"/hosts/{host}/fill").status_code == 503


def test_leak_fill_and_history_of_another_members_machine(host, monkeypatch):
    monkeypatch.setattr(get_settings(), "prometheus_url", "http://nowhere")
    monkeypatch.setattr(history, "_get", lambda *a, **kw: [{"metric": {"mount": "/secret", "user": "ali", "gpu": "0"}, "value": [0, "1"], "values": []}])
    assert "/secret" in api(A).get(f"/hosts/{host}/fill").text
    for part in ("fill", "history"):
        r = api(B).get(f"/hosts/{host}/{part}")
        assert r.status_code == 404 and "secret" not in r.text


def test_days_until_full_count_what_can_still_be_written(monkeypatch):
    asked = []

    def get(path, query):
        asked.append(query)
        value = time.time() - 86400 if "timestamp" in query else 2**30 / 86400 if "deriv" in query else 10 * 2**30
        return [{"metric": {"mount": "/d"}, "value": [0, str(value)]}]

    monkeypatch.setattr(history, "_get", get)
    assert history.fill(uuid4())["/d"]["days"] == 10
    assert asked[-1].startswith("clamp_min(lab_mount_avail_bytes{") and ", 0) or (lab_mount_size_bytes{" in asked[-1]


def test_a_failed_directory_measurement_is_not_repeated_every_second(host):
    with worker_tx() as c:
        c.execute("update directories set at = now() - interval '2 days'")
    assert worker._due_directories() == [host]
    asyncio.run(worker.directory_sizes(host))               # fails: it has no key
    assert worker._due_directories() == []
    worker.tried[host] -= 3601
    assert worker._due_directories() == [host]


def test_a_restarted_worker_continues_the_idle_time(host):
    raw = json.dumps({"v": 2, "cards": CARDS, "pmon": HEAD + row(1, 200, 0, 10400), "ps": "200 60 bob 90000 0.0 1.0 1000000 python x.py\n",
                      "static": "", "cgroups": "", "users": ""}).encode()
    worker._store(host, raw)
    worker.trackers[host].active_at[(1, 200)] -= 5 * 3600
    worker._store(host, raw)

    def idle():
        with worker_tx() as c:
            return c.execute("select data from samples where host_id = %s", (host,)).fetchone()["data"]["gpus"][1]["processes"][0]["idle_s"]

    worker.trackers.clear()
    worker._store(host, raw)
    assert idle() >= 5 * 3600
    with worker_tx() as c:
        c.execute("update samples set at = now() - interval '10 minutes'")
    worker.trackers.clear()
    worker._store(host, raw)
    assert idle() == 0                                      # too long ago: nobody knows what it did in between
