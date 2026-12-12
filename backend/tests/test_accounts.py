"""Signing up, in and out, and invites. Needs TEST_DATABASE_URL."""

from __future__ import annotations

from fastapi.testclient import TestClient

from tests.conftest import PASSWORD


def test_everything_but_sign_in_needs_a_session(app):
    c = TestClient(app)
    for method, path in [("GET", "/api/papers"), ("GET", "/api/search?q=x"), ("POST", "/api/ask"),
                         ("GET", "/api/groups"), ("GET", "/api/people"), ("POST", "/api/invites")]:
        assert c.request(method, path, json={"question": "x"}).status_code == 401, path
    assert c.get("/api/health").status_code == 200
    assert c.get("/api/auth/status").json() == {"user": None, "needs_invite": False}


def test_first_account_is_admin_and_later_ones_need_an_invite(app, client):
    me = client.get("/api/auth/status").json()
    assert me["user"]["username"] == "admin" and me["user"]["is_admin"] and me["needs_invite"]
    other = TestClient(app)
    assert other.post("/api/auth/register", json={"username": "x1", "password": PASSWORD}).status_code == 400
    bad = {"username": "x1", "password": PASSWORD, "invite": "made-up"}
    assert other.post("/api/auth/register", json=bad).status_code == 400
    code = client.post("/api/invites").json()["code"]
    ok = {"username": "x1", "password": PASSWORD, "invite": code}
    r = other.post("/api/auth/register", json=ok)
    assert r.status_code == 200 and r.json()["is_admin"] is False
    again = {"username": "x2", "password": PASSWORD, "invite": code}
    assert TestClient(app).post("/api/auth/register", json=again).status_code == 400  # invites are single use
    assert other.post("/api/invites").status_code == 403  # only admins invite


def test_register_rules(app, client):
    code = client.post("/api/invites").json()["code"]
    c = TestClient(app)
    assert c.post("/api/auth/register", json={"username": "admin", "password": PASSWORD,
                                              "invite": code}).status_code == 400  # taken
    assert c.post("/api/auth/register", json={"username": "Bad Name!", "password": PASSWORD,
                                              "invite": code}).status_code == 400
    assert c.post("/api/auth/register", json={"username": "short", "password": "123",
                                              "invite": code}).status_code == 400


def test_login_logout_and_wrong_password(app, client):
    c = TestClient(app)
    assert c.post("/api/auth/login", json={"username": "admin", "password": "wrong password"}).status_code == 401
    assert c.post("/api/auth/login", json={"username": "nobody", "password": PASSWORD}).status_code == 401
    assert c.post("/api/auth/login", json={"username": "ADMIN", "password": PASSWORD}).status_code == 200
    assert c.get("/api/papers").status_code == 200
    assert c.post("/api/auth/logout").status_code == 200
    assert c.get("/api/papers").status_code == 401


def test_session_cookie_is_httponly_and_lax(app):
    r = TestClient(app).post("/api/auth/register", json={"username": "first", "password": PASSWORD})
    cookie = r.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=lax" in cookie


def test_too_many_wrong_passwords_lock_the_name(app, client):
    c = TestClient(app)
    for _ in range(10):
        c.post("/api/auth/login", json={"username": "admin", "password": "wrong password"})
    assert c.post("/api/auth/login", json={"username": "admin", "password": PASSWORD}).status_code == 401


def test_cross_site_writes_are_refused(client):
    r = client.post("/api/groups", json={"name": "g"}, headers={"origin": "https://evil.example"})
    assert r.status_code == 403
    assert client.post("/api/groups", json={"name": "g"}, headers={"origin": "http://testserver"}).status_code == 200


def test_confirm_and_change_password(app, client):
    assert client.post("/api/auth/confirm", json={"password": "wrong password"}).status_code == 403
    assert client.post("/api/auth/confirm", json={"password": PASSWORD}).status_code == 200
    other = TestClient(app)
    other.post("/api/auth/login", json={"username": "admin", "password": PASSWORD})
    new = "a whole new password"
    assert client.post("/api/auth/password", json={"old": PASSWORD, "new": new}).status_code == 200
    assert client.get("/api/papers").status_code == 200  # this device got a fresh session
    assert other.get("/api/papers").status_code == 401   # every other one was signed out


def test_reindex_is_admin_only(client, member):
    assert member("ayse").post("/api/reindex").status_code == 403
    assert client.post("/api/reindex").status_code == 200
