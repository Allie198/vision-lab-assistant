"""HTTP API of the monitoring service. Called by the website's proxy with a signed identity; never asks for or accepts
a password or a private key."""

from __future__ import annotations

import re
from typing import Literal, Self
from uuid import UUID

import psycopg
from fastapi import Depends, FastAPI, HTTPException, Query
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, SecretStr, model_validator

from lab_monitor import alerts, history, keys, ssh, targets
from lab_monitor.collect.derive import program
from lab_monitor.commands import SCRIPT_HASH, key_line
from lab_monitor.config import get_settings
from lab_monitor.db import Conn, caller_tx
from lab_monitor.deps import caller
from lab_monitor.identity import Caller, NotAllowed

app = FastAPI(title="Lab monitor", docs_url=None, redoc_url=None, openapi_url=None)
MANAGED = ("id, class, owner_id, name, host, port, ssh_user, mode, labels, status, observed_fp, confirmed_fp, shared,"
           " allow_personal, last_error, created_at, line_hash, watched_dirs, transport")


@app.exception_handler(NotAllowed)
def _not_allowed(_, e: NotAllowed):
    return JSONResponse({"detail": str(e)}, 403 if "log in again" in str(e) else 401)


@app.exception_handler(RequestValidationError)
def _invalid(_, e: RequestValidationError):
    # the default answer repeats what was sent; a password must not come back
    return JSONResponse({"detail": [{"loc": list(x["loc"]), "msg": x["msg"]} for x in e.errors()]}, 422)


ROOT = ("root", "toor")


class HostIn(BaseModel):
    model_config = ConfigDict(extra="forbid")    # a password field is an error, not something to ignore
    cls: Literal["pool", "personal"] = Field(alias="class")
    name: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{0,62}$")
    host: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9.:-]{0,252}$")
    port: int = Field(default=22, ge=1, le=65535)
    ssh_user: str = Field(pattern=r"^[a-z_][a-z0-9_-]{0,31}$")


def not_root(user: str) -> None:
    if user in ROOT:
        raise HTTPException(422, "use an ordinary account; a root login is not used for monitoring")


class ConfirmIn(BaseModel):
    fingerprint: str = Field(pattern=r"^SHA256:[A-Za-z0-9+/]{43}$")


class PasswordIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    password: SecretStr = Field(min_length=1, max_length=256)


def _manages(h: dict, who: Caller) -> bool:
    return who.is_admin or (h["class"] == "personal" and h["owner_id"] == who.user_id)


def _managed(c: Conn, host_id: UUID, who: Caller) -> dict:
    h = c.execute(f"select {MANAGED} from hosts where id = %s", (host_id,)).fetchone()
    if h is None or not _manages(h, who):
        raise HTTPException(404, "machine not found")
    return h


def _audit(c: Conn, who: Caller, host_id: UUID | None, action: str) -> None:
    c.execute("insert into audit (user_id, host_id, action) values (%s, %s, %s)", (who.user_id, host_id, action))


def _enqueue(c: Conn, who: Caller, host_id: UUID, kind: str) -> int:
    recent = c.execute("select count(*) as n from jobs where requested_by = %s and created_at > now() - interval '1 minute'",
                       (who.user_id,)).fetchone()
    if recent and recent["n"] >= 6:
        raise HTTPException(429, "too many tries; wait a minute")
    row = c.execute("insert into jobs (kind, host_id, requested_by) values (%s, %s, %s) returning id",
                    (kind, host_id, who.user_id)).fetchone()
    assert row
    return row["id"]


def _view(h: dict, s: dict | None, accounts: set[str], who: Caller) -> dict:
    """Everyone who sees a host sees who holds its cards and the program's short name. The full command line goes to
    the person it belongs to and to admins. Other processes: your own, or all of them on a personal machine you own."""
    mine = _manages(h, who)
    out = {k: h[k] for k in ("id", "class", "name", "status", "shared", "transport")} | {
        "manage": mine, "own": h["owner_id"] == who.user_id, "at": s["at"] if s else None,
        "age": s["age"] if s else None, "sample": None}
    if mine:
        out |= {k: h[k] for k in ("host", "port", "ssh_user", "observed_fp", "confirmed_fp", "last_error", "mode", "watched_dirs")}
        out["line_old"] = h["line_hash"] is not None and h["line_hash"] != SCRIPT_HASH
    if not s:
        return out
    d = {k: v for k, v in s["data"].items() if k not in ("smart", "diskstats", "cpu", "nfs", "containers", "user_totals", "gpu_users")}
    own = accounts | ({h["ssh_user"]} if h["class"] == "personal" and h["owner_id"] == who.user_id else set())
    every = who.is_admin or (h["class"] == "personal" and mine)

    def clean(p: dict) -> dict:
        full = who.is_admin or p.get("user") in own
        return {k: v for k, v in p.items() if k not in ("args", "name", "comm")} | {
            "program": p.get("program") or program(p.get("args", "")), "args": p.get("args", "") if full else None}

    on_gpu = {p["pid"] for g in d.get("gpus", []) for p in g["processes"]}
    d["processes"] = [clean(p) for p in sorted(d.get("processes", []), key=lambda p: (-p.get("cpu", 0), -p.get("rss", 0)))
                      if p["pid"] not in on_gpu and (every or p["user"] in own) and p.get("rss", 1) > 0]
    for g in d.get("gpus", []):
        g["processes"] = [clean(p) for p in sorted(g["processes"], key=lambda p: -(p.get("mem") or 0))]
    if not every:
        d["logins"], d["slurm"] = [], []
    out["sample"] = d
    return out


@app.get("/hosts")
def hosts(who: Caller = Depends(caller)):
    with caller_tx(who) as c:
        rows = c.execute(f"select {MANAGED} from hosts order by class desc, name").fetchall()
        samples = {r["host_id"]: r for r in c.execute("select host_id, at, data, extract(epoch from now() - at)::float8 as age from samples").fetchall()}
        acc: dict[UUID, set[str]] = {}
        for r in c.execute("select host_id, linux_user from linux_accounts where user_id = %s and confirmed_by is not null",
                           (who.user_id,)).fetchall():
            acc.setdefault(r["host_id"], set()).add(r["linux_user"])
    return [_view(h, samples.get(h["id"]), acc.get(h["id"], set()), who) for h in rows]


@app.post("/hosts")
def add(body: HostIn, who: Caller = Depends(caller)):
    who.require_recent_login()
    not_root(body.ssh_user)
    if body.cls == "pool" and not who.is_admin:
        raise HTTPException(403, "only an admin adds a pool machine")
    try:
        addresses = targets.resolve(body.host)
    except targets.Refused as e:
        raise HTTPException(422, str(e)) from e
    try:
        with caller_tx(who) as c:
            row = c.execute(
                "insert into hosts (class, owner_id, created_by, name, host, addresses, port, ssh_user)"
                " values (%s, %s, %s, %s, %s, %s::inet[], %s, %s) returning id",
                (body.cls, who.user_id, who.user_id, body.name, body.host, addresses, body.port, body.ssh_user)).fetchone()
            assert row
            pub = keys.create(c, row["id"])
            _audit(c, who, row["id"], "add")
    except psycopg.errors.UniqueViolation as e:
        raise HTTPException(409, "this machine is already registered in the other class") from e
    return {"id": row["id"], "key_line": key_line(pub, get_settings().source_address)}


@app.get("/hosts/{host_id}/key-line")
def line(host_id: UUID, who: Caller = Depends(caller)):
    with caller_tx(who) as c:
        _managed(c, host_id, who)
        k = c.execute("select public_key from host_keys where host_id = %s and state in ('pending', 'active')"
                      " order by state desc limit 1", (host_id,)).fetchone()
    if k is None:
        raise HTTPException(404, "no key")
    return {"key_line": key_line(k["public_key"], get_settings().source_address),
            "password_setup": get_settings().password_setup}


@app.post("/hosts/{host_id}/install-key")
async def install_key(host_id: UUID, body: PasswordIn, who: Caller = Depends(caller)):
    """Adds the key line with a password typed for this one request. It is never stored, queued or logged."""
    if not get_settings().password_setup:
        raise HTTPException(404)
    who.require_recent_login()
    with caller_tx(who) as c:
        h = _managed(c, host_id, who)
        not_root(h["ssh_user"])
        if h["confirmed_fp"] is None or h["status"] == "key_mismatch":
            raise HTTPException(409, "confirm the machine's key first")
        row = c.execute("select host(addresses[1]) as address, (select public_key from host_keys where host_id = hosts.id"
                        " and state in ('pending', 'active') order by state desc limit 1) as public_key,"
                        " pg_advisory_xact_lock(hashtext('install_key:' || id::text)) from hosts where id = %s", (host_id,)).fetchone()
        tries = c.execute("select count(*) as n from audit where host_id = %s and action = 'install_key'"
                          " and at > now() - interval '10 minutes'", (host_id,)).fetchone()
        if tries and tries["n"] >= 3:
            raise HTTPException(429, "three tries in ten minutes; wait, so the account is not locked")
        _audit(c, who, host_id, "install_key")
    assert row
    try:
        await ssh.install_key(row["address"], h["port"], h["ssh_user"], body.password.get_secret_value(),
                              h["confirmed_fp"], key_line(row["public_key"], get_settings().source_address))
    except ssh.WrongPassword:
        raise HTTPException(422, "the machine refused this password") from None
    except ssh.KeyChanged:
        raise HTTPException(409, "the machine's key changed; the password was not sent") from None
    except Exception:
        raise HTTPException(502, "the line could not be added; the machine may not allow passwords") from None
    return {"ok": True}


@app.post("/hosts/{host_id}/test")
def test(host_id: UUID, who: Caller = Depends(caller)):
    with caller_tx(who) as c:
        _managed(c, host_id, who)
        job = _enqueue(c, who, host_id, "test_connection")
        _audit(c, who, host_id, "test_connection")
    return {"job_id": job}


@app.get("/jobs/{job_id}")
def job(job_id: int, who: Caller = Depends(caller)):
    with caller_tx(who) as c:
        j = c.execute("select id, kind, status, progress, error from jobs where id = %s", (job_id,)).fetchone()
    if j is None:
        raise HTTPException(404, "job not found")
    return j


@app.post("/hosts/{host_id}/confirm")
def confirm(host_id: UUID, body: ConfirmIn, who: Caller = Depends(caller)):
    who.require_recent_login()
    with caller_tx(who) as c:
        h = _managed(c, host_id, who)
        if h["class"] == "personal" and h["owner_id"] != who.user_id:
            raise HTTPException(403, "only its owner confirms the key of a personal machine")
        if h["observed_fp"] != body.fingerprint:
            raise HTTPException(409, "the host now presents another key; test the connection again")
        c.execute("update hosts set confirmed_fp = observed_fp where id = %s", (host_id,))
        _audit(c, who, host_id, "confirm_host_key")
    return {"ok": True}


@app.delete("/hosts/{host_id}")
def discard(host_id: UUID, who: Caller = Depends(caller)):
    who.require_recent_login()
    with caller_tx(who) as c:
        _managed(c, host_id, who)
        if c.execute("delete from hosts where id = %s", (host_id,)).rowcount == 0:
            raise HTTPException(409, "this machine is set up; uninstall it instead")
        _audit(c, who, host_id, "discard")
    return {"ok": True}


def _visible(host_id: UUID, who: Caller) -> None:
    with caller_tx(who) as c:
        if c.execute("select 1 from hosts where id = %s", (host_id,)).fetchone() is None:
            raise HTTPException(404, "machine not found")


@app.get("/hosts/{host_id}/history")
def host_history(host_id: UUID, span: Literal["24h", "7d"] = "24h", who: Caller = Depends(caller)):
    _visible(host_id, who)
    with caller_tx(who) as c:
        dirs = c.execute("select d.at, d.data from directories d join hosts h on h.id = d.host_id and d.path = any (h.watched_dirs)"
                         " where d.host_id = %s order by d.path", (host_id,)).fetchall()
    out = {"state": "off", "gpus": [], "hours": [], "directories": [{"at": x["at"], **x["data"]} for x in dirs]}
    if get_settings().prometheus_url:
        try:
            out |= {"state": "ok", "gpus": history.gpus(host_id, span), "hours": history.week_hours(host_id)}
        except Exception:       # the directory sizes are ours and do not depend on it
            out["state"] = "unavailable"
    return out


@app.get("/hosts/{host_id}/fill")
def host_fill(host_id: UUID, who: Caller = Depends(caller)):
    """When each disk will be full. Every card asks for it, so it is kept apart from the much bigger history."""
    _visible(host_id, who)
    if not get_settings().prometheus_url:
        return {}
    try:
        return history.fill(host_id)
    except Exception as e:
        raise HTTPException(503, "the history is not available right now") from e


@app.get("/alerts")
def list_alerts(who: Caller = Depends(caller)):
    """Open ones, then those that ended in the last 7 days, with how often each came back. Row-level security: only
    machines the caller sees."""
    muted = "exists (select 1 from alert_mutes m where m.user_id = uid() and (m.host_id = a.host_id or m.kind = a.kind))"
    week = "(a.resolved_at is null or a.resolved_at > now() - interval '7 days')"
    cols = ("a.id, a.host_id, h.name as host, a.kind, a.subject, a.value, a.opened_at, a.resolved_at,"
            " extract(epoch from coalesce(a.resolved_at, now()) - a.opened_at)::float8 as lasted, " + muted + " as muted,")
    with caller_tx(who) as c:
        rows = c.execute("select " + cols + " (select count(*) from alerts o where o.host_id = a.host_id and o.kind = a.kind"
                         " and o.subject = a.subject and (o.resolved_at is null or o.resolved_at > now() - interval '7 days')) as times"
                         " from alerts a join hosts h on h.id = a.host_id where a.resolved_at is null"
                         " order by a.opened_at desc limit 200").fetchall()
        disks = c.execute("select s.host_id, m->>'mount' as mount, m->>'device' as device, m->>'size' as size from samples s,"
                          " jsonb_array_elements(s.data->'mounts') m where s.host_id = any (%s) and m->>'device' is not null"
                          " and m->>'fstype' similar to '(nfs|cifs|smb|ceph|lustre|beegfs)%%'",
                          ([r["host_id"] for r in rows if r["kind"] == "disk"],)).fetchall()
        # each trouble once, as it last was; one that is open again is listed above
        ended = c.execute("select * from (select distinct on (a.host_id, a.kind, a.subject) " + cols +
                          " count(*) over (partition by a.host_id, a.kind, a.subject) as times"
                          " from alerts a join hosts h on h.id = a.host_id where " + week + " and not " + muted +
                          " order by a.host_id, a.kind, a.subject, a.resolved_at desc nulls first) x"
                          " where resolved_at is not null order by resolved_at desc limit 20").fetchall()
        mutes = c.execute("select m.host_id, h.name as host, m.kind from alert_mutes m left join hosts h on h.id = m.host_id"
                          " where m.host_id is null or h.id is not null order by h.name, m.kind").fetchall()
    return {"open": alerts.merge(rows, disks), "resolved": ended, "mutes": mutes}


class MuteIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    host_id: UUID | None = None
    kind: Literal["down", "disk", "hot", "idle"] | None = None
    muted: bool

    @model_validator(mode="after")
    def one(self) -> Self:
        if (self.host_id is None) == (self.kind is None):
            raise ValueError("name one machine or one kind")
        return self


@app.post("/alerts/mute")
def mute(body: MuteIn, who: Caller = Depends(caller)):
    """For this person only; the alert itself and everyone else's list stay as they are."""
    with caller_tx(who) as c:
        if body.host_id and c.execute("select 1 from hosts where id = %s", (body.host_id,)).fetchone() is None:
            raise HTTPException(404, "machine not found")
        if body.muted:
            c.execute("insert into alert_mutes (user_id, host_id, kind) values (%s, %s, %s) on conflict do nothing",
                      (who.user_id, body.host_id, body.kind))
        else:
            c.execute("delete from alert_mutes where user_id = %s and host_id is not distinct from %s and kind is not distinct from %s",
                      (who.user_id, body.host_id, body.kind))
    return {"ok": True}


@app.get("/free-gpus")
def free_gpus(memory_gb: float = Query(default=0, ge=0, le=1000), count: int = Query(default=1, ge=1, le=16),
              who: Caller = Depends(caller)):
    """Lab machines and one's own. Sharing a personal machine shows its measurements; it does not invite others to use it."""
    with caller_tx(who) as c:
        rows = c.execute(
            "select h.id, h.name, h.status, (h.owner_id = uid() and h.class = 'personal') as own, s.data,"
            " extract(epoch from now() - s.at)::float8 as age from hosts h left join samples s on s.host_id = h.id"
            " where (h.class = 'pool' or h.owner_id = uid()) and h.transport = 'ssh' and h.status <> 'new' order by h.name").fetchall()
    return alerts.find_free(rows, memory_gb, count)


class DirsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    paths: list[str] = Field(max_length=16)


@app.post("/hosts/{host_id}/directories")
def set_directories(host_id: UUID, body: DirsIn, who: Caller = Depends(caller)):
    if any(not re.fullmatch(r"/[A-Za-z0-9._/-]{0,300}", p) or ".." in p.split("/") for p in body.paths):
        raise HTTPException(422, "a directory is an absolute path of letters, digits, dots, dashes and slashes")
    with caller_tx(who) as c:
        _managed(c, host_id, who)
        c.execute("update hosts set watched_dirs = %s where id = %s", (body.paths, host_id))
        _audit(c, who, host_id, "set_directories")
    return {"ok": True}


def _mount_execution() -> None:
    """Running commands (lab_exec) is not part of this project; mounted only if that package is installed."""
    try:
        from lab_exec.agent_api import router as agent_router
        from lab_exec.api import router  # imported here: it builds on this module
    except ImportError:
        return
    app.include_router(router)
    app.include_router(agent_router)


_mount_execution()
