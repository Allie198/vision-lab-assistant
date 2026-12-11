"""The /api/monitor pass-through and the identity token it signs. No database: the repository is a mock."""

from __future__ import annotations

import base64
import time
from unittest.mock import MagicMock
from uuid import UUID

import pytest
from authlib.jose import JsonWebToken
from cryptography.hazmat.primitives import serialization as ser
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi.testclient import TestClient

from app.adapters.outbound.monitor_service import AUDIENCE, LOCAL_USER, sign
from app.config import Settings
from app.main import Adapters, create_app
from tests.conftest import FakeMonitor


def app_with(monitor: FakeMonitor) -> TestClient:
    s = Settings("postgresql://unused", "http://x", "c", "e", [])
    a = Adapters(repo=MagicMock(), embedder=MagicMock(), chat=MagicMock(), pdf=MagicMock(), arxiv=MagicMock(),
                 monitor=monitor)
    return TestClient(create_app(s, a))


def test_status_reports_whether_monitoring_is_configured():
    assert app_with(FakeMonitor(enabled=True)).get("/api/monitor/status").json() == {"enabled": True}
    assert app_with(FakeMonitor(enabled=False)).get("/api/monitor/status").json() == {"enabled": False}


def test_forwards_only_known_paths_and_query_values():
    m = FakeMonitor()
    c = app_with(m)
    assert c.get("/api/monitor/free-gpus", params={"memory_gb": "24", "count": "2", "evil": "x"}).status_code == 200
    assert m.calls[-1] == ("GET", "free-gpus", {"memory_gb": "24", "count": "2"}, b"")
    assert c.get("/api/monitor/hosts/../../etc").status_code == 404
    assert c.get("/api/monitor/exec/jobs").status_code == 404  # running commands is not part of this project
    assert c.get("/api/monitor/free-gpus", params={"memory_gb": "1; drop"}).status_code == 200
    assert m.calls[-1][2] == {}
    assert len(m.calls) == 2


def test_disabled_monitor_answers_404():
    m = FakeMonitor(enabled=False)
    assert app_with(m).get("/api/monitor/hosts").status_code == 404
    assert m.calls == []


def test_writes_from_another_site_are_refused():
    m = FakeMonitor()
    c = app_with(m)
    assert c.post("/api/monitor/alerts/mute", json={}, headers={"origin": "https://evil.example"}).status_code == 403
    assert c.post("/api/monitor/alerts/mute", json={}, headers={"origin": "http://testserver"}).status_code == 200
    assert c.post("/api/monitor/hosts", content=b"x" * 20_001).status_code == 413
    assert [x[1] for x in m.calls] == ["alerts/mute"]


def test_password_only_from_this_computer_or_https():
    m = FakeMonitor()
    host = "hosts/" + "0" * 8 + "-0000-0000-0000-" + "0" * 12 + "/install-key"
    assert app_with(m).post(f"/api/monitor/{host}", json={"password": "x"}).status_code == 403  # testserver, http
    local = TestClient(app_with(m).app, base_url="http://127.0.0.1")
    assert local.post(f"/api/monitor/{host}", json={"password": "x"}).status_code == 200


def test_token_has_what_the_monitoring_service_checks():
    """Mirrors monitor/lab_monitor/identity.py: EdDSA, audience, at most 120 s, uuid subject, int times, a role."""
    key = Ed25519PrivateKey.generate()
    priv = base64.b64encode(key.private_bytes(ser.Encoding.PEM, ser.PrivateFormat.PKCS8, ser.NoEncryption())).decode()
    pub = key.public_key().public_bytes(ser.Encoding.PEM, ser.PublicFormat.SubjectPublicKeyInfo)
    c = JsonWebToken(["EdDSA"]).decode(sign(priv), pub)
    now = int(time.time())
    assert c["aud"] == AUDIENCE and UUID(c["sub"]) == UUID(LOCAL_USER) and c["role"] == "admin"
    assert all(type(c[k]) is int for k in ("iat", "exp", "auth_time"))
    assert c["exp"] - c["iat"] <= 120 and c["exp"] > now and abs(c["auth_time"] - now) <= 5
    with pytest.raises(Exception):
        JsonWebToken(["EdDSA"]).decode(sign(priv), Ed25519PrivateKey.generate().public_key().public_bytes(
            ser.Encoding.PEM, ser.PublicFormat.SubjectPublicKeyInfo))
