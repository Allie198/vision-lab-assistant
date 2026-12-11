"""Visibility, class separation, keys and identity, all checked against the real database roles."""

from __future__ import annotations

import time
from uuid import uuid4

import psycopg
import pytest
from authlib.jose import jwt
from cryptography.hazmat.primitives import serialization as ser
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from lab_monitor import keys
from lab_monitor.db import caller_tx, worker_tx
from lab_monitor.identity import Caller, NotAllowed, verify

from .conftest import SIGNER

ADMIN, A, B = Caller(uuid4(), True), Caller(uuid4()), Caller(uuid4())
FP = "SHA256:" + "a" * 43
DENIED = (psycopg.errors.InsufficientPrivilege, psycopg.errors.CheckViolation)


def add(who: Caller, cls: str, ip: str, **kw):
    f = {"class": cls, "owner_id": who.user_id, "created_by": who.user_id, "name": "h" + ip.replace(".", "-"),
         "host": ip, "addresses": [ip], "ssh_user": "mon"} | kw
    ph = ", ".join("%s::inet[]" if k == "addresses" else "%s" for k in f)
    with caller_tx(who) as c:
        return c.execute(f"insert into hosts ({', '.join(f)}) values ({ph}) returning id", list(f.values())).fetchone()["id"]


def seen(who: Caller) -> set:
    with caller_tx(who) as c:
        return {r["id"] for r in c.execute("select id from hosts").fetchall()}


def test_members_see_pool_hosts_and_only_their_own_personal_hosts(db):
    pool, mine, theirs = add(ADMIN, "pool", "10.0.0.1"), add(A, "personal", "10.0.0.2"), add(B, "personal", "10.0.0.3")
    assert seen(A) == {pool, mine} and seen(B) == {pool, theirs} and seen(ADMIN) == {pool, mine, theirs}
    with caller_tx(A) as c:
        c.execute("update hosts set shared = true where id = %s", (mine,))
    assert mine in seen(B)
    with caller_tx(B) as c:      # seeing a shared host gives no control over it
        assert c.execute("update hosts set shared = false where id = %s", (mine,)).rowcount == 0
        assert c.execute("update hosts set name = 'x' where id = %s", (pool,)).rowcount == 0
    with pytest.raises(DENIED), caller_tx(B) as c:
        c.execute("insert into jobs (kind, host_id, requested_by) values ('uninstall', %s, %s)", (mine, B.user_id))


def test_no_caller_sees_nothing(db):
    add(ADMIN, "pool", "10.0.0.1")
    import os
    with psycopg.connect(os.environ["MONITOR_DB_API_URL"]) as c:
        assert c.execute("select count(*) from monitor.hosts").fetchone()[0] == 0


def test_a_member_cannot_add_a_pool_host_or_one_for_someone_else(db):
    with pytest.raises(DENIED):
        add(A, "pool", "10.0.0.1")
    with pytest.raises(DENIED):
        add(A, "personal", "10.0.0.1", owner_id=B.user_id)


def test_class_and_owner_never_change_even_for_the_worker(db):
    h = add(A, "personal", "10.0.0.2")
    for stmt in ("update hosts set class = 'pool' where id = %s", "update hosts set owner_id = gen_random_uuid() where id = %s"):
        with pytest.raises(DENIED), caller_tx(ADMIN) as c:
            c.execute(stmt, (h,))
        with pytest.raises(DENIED), worker_tx() as c:
            c.execute(stmt, (h,))


def test_a_pool_machine_is_not_personal_too_unless_an_admin_allows_it(db):
    pool = add(ADMIN, "pool", "10.0.0.1")
    with pytest.raises(psycopg.errors.UniqueViolation):
        add(A, "personal", "10.0.0.1", host="alias.lab")
    mine = add(A, "personal", "10.0.0.9")       # second address of the same machine: its host key gives it away
    with worker_tx() as c:
        c.execute("update hosts set observed_fp = %s where id = %s", (FP, pool))
    with pytest.raises(psycopg.errors.UniqueViolation), worker_tx() as c:
        c.execute("update hosts set observed_fp = %s where id = %s", (FP, mine))
    with caller_tx(A) as c:      # a member cannot flip the switch
        assert c.execute("update hosts set allow_personal = true where id = %s", (pool,)).rowcount == 0
    with caller_tx(ADMIN) as c:
        c.execute("update hosts set allow_personal = true where id = %s", (pool,))
    add(A, "personal", "10.0.0.1")
    add(B, "personal", "10.0.0.7")
    with pytest.raises(psycopg.errors.UniqueViolation):   # and not the other way round either
        add(ADMIN, "pool", "10.0.0.7")


def test_only_the_presented_fingerprint_can_be_confirmed(db):
    h = add(A, "personal", "10.0.0.2")
    with pytest.raises(DENIED), caller_tx(A) as c:
        c.execute("update hosts set confirmed_fp = %s where id = %s", (FP, h))
    with pytest.raises(DENIED), caller_tx(A) as c:
        c.execute("update hosts set observed_fp = %s where id = %s", (FP, h))
    with worker_tx() as c:
        c.execute("update hosts set observed_fp = %s where id = %s", (FP, h))
    with caller_tx(A) as c:
        assert c.execute("update hosts set confirmed_fp = %s where id = %s", (FP, h)).rowcount == 1


@pytest.mark.parametrize("kw", [{"host": "-oProxyCommand=x"}, {"host": "a;id"}, {"host": "a b"}, {"ssh_user": "-l"},
                                {"ssh_user": "a$(id)"}, {"name": "<b>"}, {"name": "a\nb"}, {"project_dir": "/a/../etc"},
                                {"project_dir": "/a b"}, {"jump_host": "`id`", "jump_user": "x"}])
def test_hostile_fields_are_refused_by_the_database(db, kw):
    with pytest.raises(psycopg.errors.CheckViolation):
        add(A, "personal", "10.0.0.2", **kw)


def test_private_keys_are_encrypted_and_unreadable_by_the_api(db):
    h = add(A, "personal", "10.0.0.2")
    with caller_tx(A) as c:
        pub = keys.create(c, h)
    assert pub.startswith("ssh-ed25519 ")
    with pytest.raises(DENIED), caller_tx(ADMIN) as c:
        c.execute("select ciphertext from host_keys")
    with caller_tx(B) as c:
        assert c.execute("select id from host_keys").fetchall() == []
    with worker_tx() as c:
        raw = bytes(c.execute("select ciphertext from host_keys").fetchone()["ciphertext"])
        pem = keys.load_private(c, h, "pending")
    assert b"PRIVATE" not in raw
    got = ser.load_ssh_private_key(pem, None).public_key().public_bytes(ser.Encoding.OpenSSH, ser.PublicFormat.OpenSSH)
    assert got.decode() == pub


def test_no_execution_key_can_exist(db):
    for who, cls, ip in ((ADMIN, "pool", "10.0.0.1"), (A, "personal", "10.0.0.2")):
        h = add(who, cls, ip)
        with pytest.raises(DENIED), worker_tx() as c:
            c.execute("insert into host_keys (host_id, purpose, public_key, key_id, ciphertext)"
                      " values (%s, 'execution', 'ssh-ed25519 AAAA', 'k', 'x')", (h,))


def test_linux_accounts_need_an_admin(db):
    h = add(ADMIN, "pool", "10.0.0.1")
    with caller_tx(A) as c:
        c.execute("insert into linux_accounts (host_id, linux_user, user_id) values (%s, 'ali', %s)", (h, A.user_id))
        assert c.execute("update linux_accounts set confirmed_by = %s", (A.user_id,)).rowcount == 0
    with pytest.raises(DENIED), caller_tx(A) as c:
        c.execute("insert into linux_accounts values (%s, 'bob', %s, %s)", (h, A.user_id, A.user_id))
    with caller_tx(ADMIN) as c:
        assert c.execute("update linux_accounts set confirmed_by = %s", (ADMIN.user_id,)).rowcount == 1


def token(signer=SIGNER, **kw) -> str:
    now = int(time.time())
    claims = {"sub": str(A.user_id), "role": "member", "aud": "lab-monitor", "iat": now, "exp": now + 60, "auth_time": now} | kw
    pem = signer.private_bytes(ser.Encoding.PEM, ser.PrivateFormat.PKCS8, ser.NoEncryption())
    return jwt.encode({"alg": "EdDSA"}, claims, pem).decode()


def test_identity_tokens():
    now = int(time.time())
    assert verify(token()).user_id == A.user_id and not verify(token()).is_admin and verify(token(role="admin")).is_admin
    bad = [token(Ed25519PrivateKey.generate()), token(exp=now - 1), token(exp=now + 9999), token(aud="other"),
           token(sub="x"), token(iat=now + 60), token(exp="never"), "junk", "",
           "eyJhbGciOiJub25lIn0." + token().split(".")[1] + "."]
    for t in bad:
        with pytest.raises(NotAllowed):
            verify(t)
    with pytest.raises(NotAllowed):
        verify(token(auth_time=now - 3600)).require_recent_login()


def test_the_clash_check_runs_with_the_callers_rights(db):
    """014: no definer function and no read-everything policy for the owner; the check still sees what it must."""
    with worker_tx() as c:
        assert c.execute("select prosecdef from pg_proc where proname = 'host_class_clash'").fetchone()["prosecdef"] is False
        assert c.execute("select count(*) n from pg_policies where schemaname = 'monitor' and policyname = 'guard_read'").fetchone()["n"] == 0
    add(ADMIN, "pool", "10.0.0.31")
    with pytest.raises(psycopg.errors.UniqueViolation):     # a member reads pool hosts, so the clash is found with their rights
        add(B, "personal", "10.0.0.31")
