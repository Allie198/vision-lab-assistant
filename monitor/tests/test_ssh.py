"""The real worker and API against a container with a real sshd."""

from __future__ import annotations

import asyncio
import json
import shutil
import subprocess
import time
from pathlib import Path
from uuid import uuid4

import asyncssh
import pytest
from fastapi.testclient import TestClient

from lab_monitor import commands, ssh, targets, worker
from lab_monitor.app import app
from lab_monitor.config import get_settings
from lab_monitor.db import worker_tx

from .conftest import ids_token

FX = Path(__file__).parent / "fixtures"
A, B, ADMIN = uuid4(), uuid4(), uuid4()


def api(user=A, role="member", **kw) -> TestClient:
    return TestClient(app, headers={"Authorization": f"Bearer {ids_token(user, role, **kw)}"})


@pytest.fixture(autouse=True)
def ranges(monkeypatch):
    monkeypatch.setattr(get_settings(), "allowed_ranges", "127.0.0.0/8")


def body(**kw):
    return {"class": "personal", "name": "box", "host": "127.0.0.1", "port": 22, "ssh_user": "mon"} | kw


# ---------------------------------------------------------------- without a host


@pytest.mark.parametrize("bad", ["8.8.8.8", "::1", "0.0.0.0", "169.254.169.254", "-oProxyCommand=x", "a;id", "no.such.invalid"])
def test_targets_outside_the_ranges_are_refused(bad):
    with pytest.raises(targets.Refused):
        targets.resolve(bad)


def test_empty_or_unlimited_ranges_allow_nothing(monkeypatch):
    for r in ("", "0.0.0.0/0"):
        monkeypatch.setattr(get_settings(), "allowed_ranges", r)
        with pytest.raises(targets.Refused):
            targets.resolve("127.0.0.1")


@pytest.mark.parametrize("words", [("id",), ("once", ";id"), ("dirs", "-rf"), ("dirs", "/a b"), ("sample", "$(id)"), ()])
def test_only_monitoring_commands_exist(words):
    with pytest.raises(ValueError):
        commands.MonitoringCommand(words)


@pytest.mark.parametrize("kw", [{"password": "x"}, {"private_key": "x"}, {"host": "a;id"}, {"ssh_user": "-l x"},
                                {"name": "<script>"}, {"port": 0}])
def test_the_api_takes_no_password_and_no_hostile_field(db, kw):
    assert api().post("/hosts", json=body(**kw)).status_code == 422


def test_who_may_do_what(db):
    assert TestClient(app).get("/hosts").status_code == 401
    assert api().post("/hosts", json=body(**{"class": "pool"})).status_code == 403
    assert api().post("/hosts", json=body(host="8.8.8.8")).status_code == 422
    assert api(auth_time=int(time.time()) - 3600).post("/hosts", json=body()).status_code == 403
    r = api().post("/hosts", json=body())
    assert r.status_code == 200 and "PRIVATE" not in r.text
    h = r.json()["id"]
    assert api(B).get("/hosts").json() == []
    for m, path in (("get", "key-line"), ("post", "test")):
        assert getattr(api(B), m)(f"/hosts/{h}/{path}").status_code == 404
    assert api(ADMIN, "admin").post("/hosts", json=body(**{"class": "pool"})).status_code == 409
    for _ in range(6):
        assert api().post(f"/hosts/{h}/test").status_code == 200
    assert api().post(f"/hosts/{h}/test").status_code == 429
    assert api().delete(f"/hosts/{h}").status_code == 200


def test_command_lines_belong_to_their_owner_and_admins(db):
    h = api(ADMIN, "admin").post("/hosts", json=body(**{"class": "pool"})).json()["id"]
    def proc(pid, user):
        return {"pid": pid, "user": user, "args": f"python /home/{user}/hidden-{user}/train.py", "program": "python train.py", "rss": 9, "cpu": 1}
    data = {"processes": [proc(1, "ali"), proc(2, "bob"), proc(3, "bob")], "smart": "x", "logins": ["ali"], "slurm": [],
            "gpus": [{"index": 0, "processes": [proc(1, "ali"), proc(2, "bob")]}], "gpu_users": []}
    with worker_tx() as c:
        c.execute("insert into samples (host_id, data) values (%s, %s)", (h, json.dumps(data)))
        c.execute("insert into linux_accounts values (%s, 'bob', %s, %s)", (h, B, ADMIN))
    other = api(A).get("/hosts")
    [m] = other.json()
    assert "hidden" not in other.text and "ssh_user" not in m and m["sample"]["processes"] == []
    assert [p["program"] for p in m["sample"]["gpus"][0]["processes"]] == ["python train.py"] * 2
    mine = api(B).get("/hosts")
    assert "hidden-bob" in mine.text and "hidden-ali" not in mine.text
    assert [p["pid"] for p in mine.json()[0]["sample"]["processes"]] == [3]
    assert "hidden-ali" in api(ADMIN, "admin").get("/hosts").text


def test_the_owner_of_a_personal_machine_does_not_read_other_peoples_command_lines(db):
    h = api().post("/hosts", json=body()).json()["id"]
    data = {"processes": [{"pid": 1, "user": "ibo", "args": "python /home/ibo/hidden.py", "rss": 9, "cpu": 1},
                          {"pid": 2, "user": "mon", "args": "python /home/mon/own.py", "rss": 9, "cpu": 1}], "gpus": []}
    with worker_tx() as c:
        c.execute("insert into samples (host_id, data) values (%s, %s)", (h, json.dumps(data)))
    r = api().get("/hosts")
    assert "/home/ibo" not in r.text and "/home/mon/own.py" in r.text and len(r.json()[0]["sample"]["processes"]) == 2


def test_history_is_only_for_hosts_the_caller_sees(db, monkeypatch):
    from lab_monitor import history
    h = api().post("/hosts", json=body()).json()["id"]
    monkeypatch.setattr(get_settings(), "prometheus_url", "http://p.test")
    asked = []
    monkeypatch.setattr(history, "_get", lambda path, **kw: asked.append(kw["query"]) or [])
    assert api(B).get(f"/hosts/{h}/history").status_code == 404 and asked == []
    assert api().get(f"/hosts/{h}/history?span=7d").status_code == 200 and asked and all(h in q for q in asked)
    assert api().get(f"/hosts/{h}/history?span=1y").status_code == 422
    assert api(B).post(f"/hosts/{h}/directories", json={"paths": ["/home"]}).status_code == 404
    for bad in ("home", "/a b", "/a/../b", "/$(id)", "/a;id"):
        assert api().post(f"/hosts/{h}/directories", json={"paths": [bad]}).status_code == 422
    assert api().post(f"/hosts/{h}/directories", json={"paths": ["/home"]}).status_code == 200


# ---------------------------------------------------------------- with a real sshd

IMAGE = "lab-monitor-sshd-test"
DOCKERFILE = b"""FROM debian:12-slim
RUN apt-get update -qq && apt-get install -y -qq openssh-server procps >/dev/null && mkdir -p /run/sshd \\
 && useradd -m -s /bin/bash mon && usermod -p '*' mon && install -d -m 700 -o mon -g mon /home/mon/.ssh
CMD ["/usr/sbin/sshd", "-D", "-e"]
"""
docker = pytest.mark.skipif(shutil.which("docker") is None, reason="needs docker")


def sh(*args: str, **kw) -> str:
    return subprocess.run(args, check=True, capture_output=True, **kw).stdout.decode().strip()


@pytest.fixture(scope="module")
def image():
    sh("docker", "build", "-q", "-t", IMAGE, "-", input=DOCKERFILE)


@pytest.fixture
def box(image):
    cid = sh("docker", "run", "-d", "-p", "127.0.0.1::22", "-v", f"{(FX / 'nvidia-smi').resolve()}:/usr/local/bin/nvidia-smi:ro",
             "-v", f"{FX.resolve()}:/fx:ro", IMAGE)
    time.sleep(1)
    yield cid, int(sh("docker", "port", cid, "22").rsplit(":", 1)[1])
    subprocess.run(["docker", "rm", "-f", cid], capture_output=True)


def put_line(cid: str, line: str) -> None:
    sh("docker", "exec", "-i", "-u", "mon", cid, "sh", "-c", "cat > ~/.ssh/authorized_keys; chmod 600 ~/.ssh/authorized_keys",
       input=line.encode() + b"\n")


def run_jobs() -> None:
    async def go():
        while j := worker._claim():
            await worker.run_job(j)
    asyncio.run(asyncio.wait_for(go(), 90))


def test_it(h) -> dict:
    j = api().post(f"/hosts/{h}/test").json()["job_id"]
    run_jobs()
    return api().get(f"/jobs/{j}").json()


test_it.__test__ = False     # a helper, not a test


def host(h) -> dict:
    return next(x for x in api().get("/hosts").json() if x["id"] == h)


def set_up(box) -> tuple[str, str]:
    cid, port = box
    r = api().post("/hosts", json=body(port=port)).json()
    assert test_it(r["id"])["status"] == "done"
    fp = host(r["id"])["observed_fp"]
    assert fp and host(r["id"])["status"] == "new"
    assert fp in sh("docker", "exec", cid, "ssh-keygen", "-lf", "/etc/ssh/ssh_host_ed25519_key.pub")
    assert api().post(f"/hosts/{r['id']}/confirm", json={"fingerprint": "SHA256:" + "a" * 43}).status_code == 409
    assert api().post(f"/hosts/{r['id']}/confirm", json={"fingerprint": fp}).status_code == 200
    return r["id"], r["key_line"]


@docker
def test_add_confirm_connect_sample(db, box):
    h, line = set_up(box)
    j = test_it(h)                                   # the line is not there yet
    assert j["status"] == "failed" and "refused the key" in j["error"]
    put_line(box[0], line)
    assert test_it(h)["status"] == "done"
    assert api().delete(f"/hosts/{h}").status_code == 409        # it connected: that is an uninstall
    got = host(h)
    assert got["status"] == "active" and got["sample"]["gpus"][0]["state"] == "busy" and got["sample"]["memory"]["MemTotal"]


@docker
def test_a_confirmed_machine_that_never_connected_can_be_removed(db, box):
    h, _line = set_up(box)
    assert api(B).delete(f"/hosts/{h}").status_code == 404
    assert api().delete(f"/hosts/{h}").status_code == 200 and api().get("/hosts").json() == []
    with worker_tx() as c:
        assert c.execute("select 1 from host_keys").fetchone() is None      # its private key is gone too


@docker
def test_a_line_added_for_the_old_collector_keeps_working_and_can_be_renewed(db, box, monkeypatch):
    import hashlib
    monkeypatch.setattr(get_settings(), "password_setup", True)
    h, line = set_up(box)
    sh("docker", "exec", "-i", box[0], "chpasswd", input=b"mon:pw\n")
    old = line.replace(commands.SCRIPT_HASH, hashlib.sha256(commands.OLD).hexdigest())
    assert old != line
    put_line(box[0], "# keep me\n" + old)
    assert test_it(h)["status"] == "done" and host(h)["line_old"] is True
    assert host(h)["sample"]["collector"] == 1
    assert api().post(f"/hosts/{h}/install-key", json={"password": "pw"}).status_code == 200
    assert sh("docker", "exec", box[0], "cat", "/home/mon/.ssh/authorized_keys").splitlines() == ["# keep me", line]
    assert sh("docker", "exec", box[0], "ls", "-A", "/home/mon/.ssh") == "authorized_keys"
    assert test_it(h)["status"] == "done" and host(h)["line_old"] is False and host(h)["sample"]["collector"] == 2


@docker
def test_polling_stores_samples_and_stops_when_paused(db, box):
    h, line = set_up(box)
    put_line(box[0], line)
    test_it(h)
    with worker_tx() as c:
        c.execute("delete from samples")
        hid = c.execute("select id from hosts").fetchone()["id"]

    async def go():
        t = asyncio.create_task(worker.poll(hid))
        for _ in range(100):
            await asyncio.sleep(0.2)
            with worker_tx() as c:
                if c.execute("select 1 from samples").fetchone():
                    break
        with worker_tx() as c:
            assert c.execute("select 1 from samples").fetchone()
            c.execute("update hosts set status = 'paused'")
        await asyncio.wait_for(t, 30)
    asyncio.run(asyncio.wait_for(go(), 90))


@docker
def test_the_key_can_do_nothing_else(db, box):
    h, line = set_up(box)
    put_line(box[0], line)
    with worker_tx() as c:
        from lab_monitor import keys
        pem = keys.load_private(c, h, "pending")

    async def go():
        async with ssh.connect("127.0.0.1", box[1], "mon", pem, host(h)["confirmed_fp"]) as conn:
            async def tried(cmd, data):
                r = await conn.run(cmd, input=data, encoding=None)
                return r.exit_status, r.stdout
            assert await tried("id", b"id\n") == (99, b"")                        # another script
            assert await tried("id", commands.SCRIPT + b"id\n") == (99, b"")      # ours plus something
            for bad in ("once; id", "once $(id)", "once `id`", "once | id", "once\nid", "dirs /x && id", "once > /tmp/x"):
                assert await tried(bad, commands.SCRIPT) == (99, b""), bad
            assert (await tried("dirs *", commands.SCRIPT))[0] == 99

            async def refused(coro):
                with pytest.raises((asyncssh.Error, asyncssh.ChannelListenError, OSError)):
                    await asyncio.wait_for(coro, 15)

            await refused(conn.run("id", term_type="xterm", input=b"\n", encoding=None, check=True))
            await refused(conn.open_connection("127.0.0.1", 22))
            await refused(conn.forward_remote_port("", 0, "127.0.0.1", 22))
            await refused(conn.start_sftp_client())
    asyncio.run(asyncio.wait_for(go(), 90))


@docker
def test_a_key_added_without_restrictions_is_rejected(db, box):
    h, line = set_up(box)
    put_line(box[0], line[line.index("ssh-ed25519"):])
    j = test_it(h)
    assert j["status"] == "failed" and "without its restrictions" in j["error"] and host(h)["status"] == "new"


@docker
def test_a_changed_host_key_stops_everything(db, box):
    h, line = set_up(box)
    put_line(box[0], line)
    test_it(h)
    old = host(h)["confirmed_fp"]
    sh("docker", "exec", box[0], "sh", "-c", "rm /etc/ssh/ssh_host_*; ssh-keygen -A >/dev/null; kill -HUP 1")
    time.sleep(1.5)
    with worker_tx() as c:
        hid = c.execute("select id from hosts").fetchone()["id"]
    asyncio.run(_one_poll(hid))
    got = host(h)
    assert got["status"] == "key_mismatch" and got["confirmed_fp"] == old != got["observed_fp"]
    assert api(B).post(f"/hosts/{h}/confirm", json={"fingerprint": got["observed_fp"]}).status_code == 404
    api().post(f"/hosts/{h}/confirm", json={"fingerprint": got["observed_fp"]})
    assert test_it(h)["status"] == "done" and host(h)["status"] == "active"


async def _one_poll(hid):
    t = asyncio.create_task(worker.poll(hid))
    await asyncio.wait({t}, timeout=12)
    assert t.done()


@docker
def test_a_typed_password_adds_the_line_once_and_is_kept_nowhere(db, box, monkeypatch, caplog):
    pw = "s3cret'; touch /tmp/x; $(id) \"q"
    cid, port = box
    sh("docker", "exec", "-i", cid, "chpasswd", input=f"mon:{pw}\n".encode())
    sh("docker", "exec", "-u", "mon", cid, "sh", "-c", "printf '# mine, no newline' > ~/.ssh/authorized_keys; chmod 640 ~/.ssh/authorized_keys")
    r = api().post("/hosts", json=body(port=port)).json()
    h, url = r["id"], f"/hosts/{r['id']}/install-key"
    assert api().post(url, json={"password": pw}).status_code == 404          # off unless switched on
    monkeypatch.setattr(get_settings(), "password_setup", True)
    assert api().post(url, json={"password": pw}).status_code == 409          # host key not confirmed yet
    test_it(h)
    api().post(f"/hosts/{h}/confirm", json={"fingerprint": host(h)["observed_fp"]})
    assert api(B).post(url, json={"password": pw}).status_code == 404
    assert api(auth_time=int(time.time()) - 3600).post(url, json={"password": pw}).status_code == 403
    long = api().post(url, json={"password": pw * 50})
    assert long.status_code == 422 and "s3cret" not in long.text
    bad = api().post(url, json={"password": "wrong"})
    assert bad.status_code == 422 and "refused" in bad.text
    assert api().post(url, json={"password": pw}).status_code == 200
    assert api().post(url, json={"password": pw}).status_code == 200          # again: no second line
    assert api().post(url, json={"password": pw}).status_code == 429
    assert sh("docker", "exec", cid, "stat", "-c", "%a %U", "/home/mon/.ssh/authorized_keys") == "640 mon"
    assert sh("docker", "exec", cid, "ls", "-A", "/home/mon/.ssh") == "authorized_keys"
    got = sh("docker", "exec", cid, "cat", "/home/mon/.ssh/authorized_keys").splitlines()
    assert got == ["# mine, no newline", r["key_line"]]
    assert test_it(h)["status"] == "done" and host(h)["status"] == "active"
    with worker_tx() as c:
        for t in ("hosts", "jobs", "samples", "audit", "host_keys"):
            assert "s3cret" not in str(c.execute(f"select * from {t}").fetchall())
    assert "s3cret" not in caplog.text


@docker
def test_the_password_is_not_sent_to_a_machine_whose_key_changed(db, box, monkeypatch):
    monkeypatch.setattr(get_settings(), "password_setup", True)
    h, _line = set_up(box)
    sh("docker", "exec", box[0], "sh", "-c", "rm /etc/ssh/ssh_host_*; ssh-keygen -A >/dev/null; kill -HUP 1")
    time.sleep(1.5)
    r = api().post(f"/hosts/{h}/install-key", json={"password": "x"})
    assert r.status_code == 409 and "was not sent" in r.text
    assert "Failed password" not in subprocess.run(["docker", "logs", box[0]], capture_output=True, text=True).stderr


@docker
def test_unreachable(db):
    h = api().post("/hosts", json=body(port=1)).json()["id"]
    j = test_it(h)
    assert j["status"] == "failed" and j["error"] == "The host could not be reached."


def test_the_install_step_replaces_the_file_whole():
    assert 'mv -f "$t" "$f"' in commands.INSTALL_KEY and "cat " not in commands.INSTALL_KEY


@pytest.mark.parametrize("user", ["root", "toor"])
def test_a_root_login_is_not_registered(db, user):
    import psycopg
    assert api().post("/hosts", json=body() | {"ssh_user": user}).status_code == 422
    with pytest.raises(psycopg.errors.CheckViolation), worker_tx() as c:
        c.execute("insert into hosts (class, owner_id, created_by, name, host, addresses, ssh_user) values ('personal', %s, %s, 'x', 'x', '{127.0.0.1}', %s)", (A, A, user))


def test_only_the_owner_confirms_the_key_of_a_personal_machine(db):
    import psycopg

    from lab_monitor.db import caller_tx
    from lab_monitor.identity import Caller
    fp = "SHA256:" + "a" * 43
    boss = uuid4()
    h = api().post("/hosts", json=body()).json()["id"]
    with worker_tx() as c:
        c.execute("update hosts set observed_fp = %s where id = %s", (fp, h))
    r = api(boss, "admin").post(f"/hosts/{h}/confirm", json={"fingerprint": fp})
    assert r.status_code == 403 and "owner" in r.text
    with pytest.raises(psycopg.errors.InsufficientPrivilege), caller_tx(Caller(boss, True)) as c:
        c.execute("update hosts set confirmed_fp = observed_fp where id = %s", (h,))
    assert api().post(f"/hosts/{h}/confirm", json={"fingerprint": fp}).status_code == 200
