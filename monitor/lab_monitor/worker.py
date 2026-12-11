"""Runs jobs and keeps one polling session per active host.

    python -m lab_monitor.worker
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from typing import Any
from uuid import UUID

import asyncssh

from lab_monitor import alerts, commands, keys, metrics, ssh
from lab_monitor.collect import parse
from lab_monitor.collect.derive import GAP_S, Tracker
from lab_monitor.db import worker_tx

log = logging.getLogger("lab_monitor")
INTERVAL = 15
STARTED = time.monotonic()
DIRS_HOUR = 3             # UTC; directory sizes once per night
latest: dict[str, tuple[dict[str, Any], dict[str, Any], float]] = {}      # for /metrics
trackers: dict[UUID, Tracker] = {}
tried: dict[UUID, float] = {}      # when directory sizes were last tried; once per night, also when it fails


def _message(e: BaseException) -> str:
    """A fixed text per failure: nothing a host sends ends up in a message."""
    if isinstance(e, asyncssh.PermissionDenied):
        return "The host refused the key. Check that the line was added for this user."
    if isinstance(e, ssh.KeyChanged):
        return "The host key changed. Nothing will connect until someone confirms the new one."
    if isinstance(e, ssh.Unrestricted):
        return "The key works, but without its restrictions. Add the complete line and remove the other one."
    if isinstance(e, (TimeoutError, OSError, asyncssh.Error)):
        return "The host could not be reached."
    if isinstance(e, ValueError):
        return "The host answered with something that is not a sample."
    return "Something went wrong on our side."


def _host(host_id: UUID) -> dict[str, Any] | None:
    with worker_tx() as c:
        return c.execute("select id, host(addresses[1]) as address, port, ssh_user, confirmed_fp, status, class, owner_id,"
                         " line_hash, watched_dirs from hosts"
                         " where id = %s", (host_id,)).fetchone()


def _fail(host_id: UUID, e: BaseException) -> None:
    with worker_tx() as c:
        if isinstance(e, ssh.KeyChanged):
            c.execute("update hosts set status = 'key_mismatch', last_error = %s where id = %s", (_message(e), host_id))
            try:
                with c.transaction():
                    c.execute("update hosts set observed_fp = %s where id = %s", (e.fingerprint, host_id))
            except Exception:
                log.warning("host %s presents the key of a host of the other class", host_id)
            c.execute("insert into audit (host_id, action) values (%s, 'key_mismatch')", (host_id,))
        else:
            c.execute("update hosts set last_error = %s where id = %s", (_message(e), host_id))


def _store(host_id: UUID, raw: bytes) -> None:
    now = time.time()
    parsed = parse.sample(raw)
    with worker_tx() as c:
        h = c.execute("select class, owner_id from hosts where id = %s", (host_id,)).fetchone()
        if h is None:
            return
        old = c.execute("select data, extract(epoch from now() - at)::float8 as gap from samples where host_id = %s", (host_id,)).fetchone()
        if host_id not in trackers:
            trackers[host_id] = Tracker()
            if old and 0 < old["gap"] <= GAP_S:
                trackers[host_id].resume(old["data"], old["gap"], now)
        data = trackers[host_id].update(parsed, now)
        alerts.mark_free(data, old["data"] if old else None, old["gap"] if old else None)
        c.execute("insert into samples (host_id, data) values (%s, %s)"
                  " on conflict (host_id) do update set data = excluded.data, at = now()", (host_id, json.dumps(data).replace("\\u0000", "")))
        c.execute("update hosts set last_error = null where id = %s and last_error is not null", (host_id,))
    try:      # a mistake here must not cost us the sample
        with worker_tx() as c:
            alerts.evaluate(c, host_id, data)
    except Exception:
        log.exception("alerts of %s", host_id)
    latest[str(host_id)] = ({"class": h["class"], "owner": str(h["owner_id"])}, data, now)


async def test_connection(host_id: UUID) -> list[str]:
    """First time: read the host key for a person to confirm. After that: log in, check the restriction, one sample."""
    h = _host(host_id)
    if h is None:
        return []
    if h["confirmed_fp"] is None or h["status"] == "key_mismatch":
        fp = await ssh.fingerprint(h["address"], h["port"])
        if fp != h["confirmed_fp"]:
            with worker_tx() as c:
                c.execute("update hosts set observed_fp = %s where id = %s", (fp, host_id))
            return ["The host answered. Compare its fingerprint and confirm it."]
    with worker_tx() as c:
        state = "pending" if c.execute("select 1 from host_keys where host_id = %s and state = 'pending'",
                                       (host_id,)).fetchone() else "active"
        pem = keys.load_private(c, host_id, state)
    async with ssh.connect(h["address"], h["port"], h["ssh_user"], pem, h["confirmed_fp"]) as conn:
        await ssh.check_restricted(conn)
        digest, raw = await ssh.allowed_script(conn)
        _store(host_id, raw)
    with worker_tx() as c:
        if state == "pending":
            c.execute("update host_keys set state = 'retired' where host_id = %s and state = 'active'", (host_id,))
            c.execute("update host_keys set state = 'active' where host_id = %s and state = 'pending'", (host_id,))
        c.execute("update hosts set status = 'active', last_error = null, line_hash = %s where id = %s", (digest, host_id))
    return ["Connected. First sample received."]


async def poll(host_id: UUID) -> None:
    delay = 5
    while True:
        h = _host(host_id)
        if h is None or h["status"] != "active":
            return
        try:
            with worker_tx() as c:
                pem = keys.load_private(c, host_id)
            async with ssh.connect(h["address"], h["port"], h["ssh_user"], pem, h["confirmed_fp"]) as conn:
                digest, raw = await ssh.allowed_script(conn)
                _store(host_id, raw)
                with worker_tx() as c:
                    c.execute("update hosts set line_hash = %s where id = %s and line_hash is distinct from %s",
                              (digest, host_id, digest))
                async for raw in ssh.documents(conn, commands.sample(INTERVAL), INTERVAL * 6, commands.SCRIPTS[digest]):
                    _store(host_id, raw)
                    delay = 5
                    now = _host(host_id)
                    if now is None or now["status"] != "active":
                        return
            raise ConnectionError("session ended")
        except asyncio.CancelledError:
            raise
        except Exception as e:
            log.warning("host %s: %s", host_id, type(e).__name__)
            _fail(host_id, e)
        await asyncio.sleep(delay)
        delay = min(delay * 2, 300)


async def directory_sizes(host_id: UUID) -> None:
    """Nightly, on its own connection, at idle priority on the host."""
    tried[host_id] = time.monotonic()
    h = _host(host_id)
    if h is None or h["status"] != "active" or not h["watched_dirs"] or h["line_hash"] != commands.SCRIPT_HASH:
        return
    try:
        with worker_tx() as c:
            pem = keys.load_private(c, host_id)
        async with ssh.connect(h["address"], h["port"], h["ssh_user"], pem, h["confirmed_fp"]) as conn:
            async for raw in ssh.documents(conn, commands.dirs(h["watched_dirs"]), 1900):
                d = parse.directory(raw)
                with worker_tx() as c:
                    c.execute("insert into directories (host_id, path, data) values (%s, %s, %s)"
                              " on conflict (host_id, path) do update set data = excluded.data, at = now()",
                              (host_id, d["dir"], json.dumps(d).replace("\\u0000", "")))
    except Exception as e:
        log.warning("directory sizes of %s: %s", host_id, type(e).__name__)


def _due_directories() -> list[UUID]:
    with worker_tx() as c:
        rows = c.execute(
            "select id from hosts h where status = 'active' and cardinality(watched_dirs) > 0 and not exists"
            " (select 1 from directories d where d.host_id = h.id and d.at > now() - interval '20 hours')").fetchall()
    now = time.monotonic()
    return [r["id"] for r in rows if now - tried.get(r["id"], float("-inf")) > 3600]


async def serve_metrics(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    try:
        line = await asyncio.wait_for(reader.readline(), 5)
        ok = line.startswith(b"GET /metrics ")
        body = metrics.render(latest).encode() if ok else b""
        writer.write(b"HTTP/1.0 " + (b"200 OK" if ok else b"404 Not Found") + b"\r\nContent-Type: text/plain; version=0.0.4\r\n"
                     + f"Content-Length: {len(body)}\r\n\r\n".encode() + body)
        await writer.drain()
    except Exception as e:
        log.warning("metrics: %s", type(e).__name__)
    finally:
        writer.close()


def _claim() -> dict[str, Any] | None:
    with worker_tx() as c:
        return c.execute(
            "update jobs set status = 'running', updated_at = now() where id = (select id from jobs"
            " where status = 'queued' and kind = 'test_connection' order by id for update skip locked limit 1)"
            " returning id, host_id").fetchone()


async def run_job(job: dict[str, Any]) -> None:
    try:
        progress, error = await test_connection(job["host_id"]), None
    except Exception as e:
        log.warning("job %s: %s", job["id"], type(e).__name__)
        _fail(job["host_id"], e)
        progress, error = [], _message(e)
    with worker_tx() as c:
        c.execute("update jobs set status = %s, progress = %s, error = %s, updated_at = now() where id = %s",
                  ("failed" if error else "done", json.dumps(progress), error, job["id"]))


async def main() -> None:
    pollers: dict[UUID, asyncio.Task] = {}
    running: set[asyncio.Task] = set()
    nightly: dict[UUID, asyncio.Task] = {}
    swept = 0.0
    await asyncio.start_server(serve_metrics, "0.0.0.0", 9200)
    with worker_tx() as c:   # a restart leaves no job hanging
        c.execute("update jobs set status = 'failed', error = 'The service restarted. Try again.' where status = 'running'")
    while True:
        try:
            while len(running) < 8 and (job := _claim()):
                t = asyncio.create_task(run_job(job))
                running.add(t)
                t.add_done_callback(running.discard)
            with worker_tx() as c:
                active = {r["id"] for r in c.execute("select id from hosts where status = 'active'").fetchall()}
            for hid in active:
                if hid not in pollers or pollers[hid].done():
                    pollers[hid] = asyncio.create_task(poll(hid))
            for hid in set(pollers) - active:
                pollers.pop(hid).cancel()
            for hid in set(trackers) - active - set(pollers):
                trackers.pop(hid, None)
                latest.pop(str(hid), None)
            if time.monotonic() - swept >= INTERVAL:
                swept = time.monotonic()
                alerts.forget(active)
                with worker_tx() as c:
                    alerts.sweep(c, swept - STARTED)
            if time.gmtime().tm_hour == DIRS_HOUR and time.gmtime().tm_min < 30:
                for hid in _due_directories():
                    if hid not in nightly or nightly[hid].done():
                        nightly[hid] = asyncio.create_task(directory_sizes(hid))
        except Exception:
            log.exception("worker loop")
        await asyncio.sleep(1)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    logging.getLogger("asyncssh").setLevel(logging.ERROR)
    asyncio.run(main())
