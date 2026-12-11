"""A fresh database of its own on the compose Postgres; the paper platform's tables do not exist here."""

from __future__ import annotations

import base64
import os
import time

import psycopg
import pytest
from cryptography.hazmat.primitives import serialization as ser
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

HOST = os.environ.get("TEST_DB_HOST", "127.0.0.1:55432")
DB = "monitor_test"
SIGNER = Ed25519PrivateKey.generate()
os.environ.update({
    "MONITOR_DB_ADMIN_URL": f"postgresql://postgres:postgres@{HOST}/{DB}",
    "MONITOR_DB_API_URL": f"postgresql://monitor_api:monitor_api@{HOST}/{DB}",
    "MONITOR_DB_WORKER_URL": f"postgresql://monitor_worker:monitor_worker@{HOST}/{DB}",
    "MONITOR_DB_API_PASSWORD": "monitor_api",
    "MONITOR_DB_EXEC_URL": f"postgresql://monitor_exec:monitor_exec@{HOST}/{DB}",
    "MONITOR_DB_MCP_URL": f"postgresql://monitor_mcp:monitor_mcp@{HOST}/{DB}",
    "MONITOR_DB_MCP_PASSWORD": "monitor_mcp",
    "MONITOR_DB_EXEC_PASSWORD": "monitor_exec",
    "MONITOR_EXEC_KEY": "YWJjZGVmZ2hpamtsbW5vcHFyc3R1dnd4eXowMTIzNDU=",
    "MONITOR_DB_WORKER_PASSWORD": "monitor_worker",
    "MONITOR_KEY": "MDEyMzQ1Njc4OWFiY2RlZjAxMjM0NTY3ODlhYmNkZWY=",
    "MONITOR_IDENTITY_PUBLIC_KEY": base64.b64encode(SIGNER.public_key().public_bytes(
        ser.Encoding.PEM, ser.PublicFormat.SubjectPublicKeyInfo)).decode(),
})


def ids_token(user, role="member", signer=SIGNER, **kw) -> str:
    from authlib.jose import jwt

    now = int(time.time())
    claims = {"sub": str(user), "role": role, "aud": "lab-monitor", "iat": now, "exp": now + 60, "auth_time": now} | kw
    pem = signer.private_bytes(ser.Encoding.PEM, ser.PrivateFormat.PKCS8, ser.NoEncryption())
    return jwt.encode({"alg": "EdDSA"}, claims, pem).decode()


@pytest.fixture(scope="session")
def database():
    with psycopg.connect(f"postgresql://postgres:postgres@{HOST}/postgres", autocommit=True) as c:
        c.execute(f"drop database if exists {DB} with (force)")
        c.execute(f"create database {DB}")
    from lab_monitor.migrate import migrate

    assert migrate() and migrate() == []


@pytest.fixture
def folder():
    """A folder outside AppData, where pytest's own would be: the desktop program refuses to work in there."""
    import shutil
    import uuid
    from pathlib import Path

    d = Path(os.path.realpath(Path(__file__).parents[1] / ".data" / f"t-{uuid.uuid4().hex[:8]}"))
    d.mkdir(parents=True)
    yield d
    shutil.rmtree(d, ignore_errors=True)


@pytest.fixture
def db(database):
    yield
    with psycopg.connect(os.environ["MONITOR_DB_ADMIN_URL"], autocommit=True) as c:
        for _ in range(60):      # a request that is still open (the desktop's long wait) must not block the cleanup
            try:
                c.execute("set lock_timeout = '500ms'")
                c.execute("truncate monitor.hosts, monitor.host_keys, monitor.linux_accounts, monitor.jobs, monitor.audit cascade")
                break
            except (psycopg.errors.LockNotAvailable, psycopg.errors.DeadlockDetected):
                continue
        else:
            raise RuntimeError("the test database could not be cleaned")
