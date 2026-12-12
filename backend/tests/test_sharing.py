"""Who sees which paper and note. Leak tests: each private thing is looked for through every way of reading.

Needs TEST_DATABASE_URL. `client` is the admin, `member(name)` a newly invited lab member.
"""

from __future__ import annotations

import pytest
from psycopg import errors as pg

from tests.conftest import make_pdf


def add(c, text, title, visibility="lab", group_ids=()):
    r = c.post("/api/papers/upload", files={"file": ("a.pdf", make_pdf([text]), "application/pdf")},
               data={"title": title, "visibility": visibility, "group_ids": [str(g) for g in group_ids]})
    assert r.status_code == 200, r.text
    return r.json()["id"]


def sees(c, pid, word):
    """True if c can reach paper pid, or the word, through any read path."""
    listed = pid in [p["id"] for p in c.get("/api/papers").json()]
    opened = c.get(f"/api/papers/{pid}").status_code == 200
    found = any(h["paper_id"] == pid for h in c.get("/api/search", params={"q": word}).json())
    asked = any(s["paper_id"] == pid for s in c.post("/api/ask", json={"question": word}).json()["sources"])
    return listed or opened or found or asked


def group(c, name, *members):
    gid = c.post("/api/groups", json={"name": name}).json()["id"]
    for m in members:
        assert c.post(f"/api/groups/{gid}/members", json={"username": m}).status_code == 200
    return gid


def test_private_paper_is_seen_only_by_its_owner(client, member):
    ayse = member("ayse")
    pid = add(client, "secret quokka results", "Quokka", "private")
    assert sees(client, pid, "quokka")
    assert not sees(ayse, pid, "quokka")
    assert ayse.post(f"/api/papers/{pid}/notes", json={"body": "x"}).status_code == 404
    assert ayse.delete(f"/api/papers/{pid}").status_code == 404
    assert ayse.put(f"/api/papers/{pid}/sharing", json={"visibility": "lab"}).status_code == 404


def test_group_paper_is_seen_only_by_group_members(client, member):
    ayse, mehmet = member("ayse"), member("mehmet")
    gid = group(client, "Segmentation", "ayse")
    pid = add(client, "okapi segmentation masks", "Okapi", "groups", [gid])
    assert sees(ayse, pid, "okapi")
    assert not sees(mehmet, pid, "okapi")
    assert mehmet.get(f"/api/groups/{gid}").status_code == 404
    assert mehmet.get("/api/papers", params={"group_id": gid}).json() == []
    client.post(f"/api/groups/{gid}/members", json={"username": "mehmet"})
    assert sees(mehmet, pid, "okapi")
    ids = {u["username"]: u["id"] for u in client.get("/api/people").json()}
    assert client.delete(f"/api/groups/{gid}/members/{ids['mehmet']}").status_code == 200
    assert not sees(mehmet, pid, "okapi")


def test_lab_paper_is_seen_by_everyone_but_changed_only_by_its_owner(client, member):
    ayse = member("ayse")
    pid = add(client, "narwhal detection", "Narwhal")
    assert sees(ayse, pid, "narwhal")
    assert ayse.delete(f"/api/papers/{pid}").status_code == 403
    assert ayse.put(f"/api/papers/{pid}/sharing", json={"visibility": "private"}).status_code == 403
    assert client.put(f"/api/papers/{pid}/sharing", json={"visibility": "private"}).status_code == 200
    assert not sees(ayse, pid, "narwhal")


def test_private_note_stays_with_its_author(client, member):
    ayse = member("ayse")
    pid = add(client, "pangolin tracking", "Pangolin")
    ayse.post(f"/api/papers/{pid}/notes", json={"body": "my private axolotl idea", "visibility": "private"})
    ayse.post(f"/api/papers/{pid}/notes", json={"body": "shared capybara remark"})
    bodies = [n["body"] for n in client.get(f"/api/papers/{pid}").json()["notes"]]
    assert bodies == ["shared capybara remark"]
    assert not any("axolotl" in h["text"] for h in client.get("/api/search", params={"q": "axolotl"}).json())
    assert not any("axolotl" in s["text"] for s in client.post("/api/ask", json={"question": "axolotl"}).json()["sources"])
    assert [n["body"] for n in ayse.get(f"/api/papers/{pid}").json()["notes"]] == [
        "shared capybara remark", "my private axolotl idea"]
    assert client.get("/api/papers").json()[0]["notes"] == 1  # the count does not give the private one away


def test_notes_are_deleted_by_their_author_or_the_paper_owner(client, member):
    ayse, mehmet = member("ayse"), member("mehmet")
    pid = add(ayse, "lemur", "Lemur")
    nid = client.post(f"/api/papers/{pid}/notes", json={"body": "admin note"}).json()["id"]
    assert mehmet.delete(f"/api/notes/{nid}").status_code == 404
    assert ayse.delete(f"/api/notes/{nid}").status_code == 200  # owner of the paper


def test_posting_only_to_own_groups(client, member):
    ayse = member("ayse")
    gid = group(client, "Admins only")
    r = ayse.post("/api/papers/upload", files={"file": ("a.pdf", make_pdf(["x"]), "application/pdf")},
                  data={"visibility": "groups", "group_ids": [str(gid)]})
    assert r.status_code == 403
    assert ayse.post("/api/papers/upload", files={"file": ("a.pdf", make_pdf(["x"]), "application/pdf")},
                     data={"visibility": "groups"}).status_code == 400  # no group chosen
    pid = add(client, "x", "X", "private")
    assert client.put(f"/api/papers/{pid}/sharing",
                      json={"visibility": "private", "group_ids": [gid]}).status_code == 400


def test_only_the_owner_manages_a_group(client, member):
    ayse, mehmet = member("ayse"), member("mehmet")
    gid = group(client, "Detection", "ayse")
    ids = {u["username"]: u["id"] for u in client.get("/api/people").json()}
    assert ayse.post(f"/api/groups/{gid}/members", json={"username": "mehmet"}).status_code == 403
    assert ayse.patch(f"/api/groups/{gid}", json={"name": "mine"}).status_code == 403
    assert ayse.delete(f"/api/groups/{gid}").status_code == 403
    assert ayse.delete(f"/api/groups/{gid}/members/{ids['admin']}").status_code == 400  # the owner cannot be removed
    assert mehmet.delete(f"/api/groups/{gid}/members/{ids['ayse']}").status_code == 404  # not even in it
    assert ayse.delete(f"/api/groups/{gid}/members/{ids['ayse']}").status_code == 200  # leaving
    assert ayse.get(f"/api/groups/{gid}").status_code == 404
    assert [g["name"] for g in client.get("/api/groups").json()] == ["Detection"]


def test_feed_shows_posts_and_shared_notes_only(client, member):
    ayse = member("ayse")
    gid = group(client, "Reading group", "ayse")
    pid = add(ayse, "vision transformers", "ViT", "lab", [gid])
    client.post(f"/api/papers/{pid}/notes", json={"body": "shared thought"})
    client.post(f"/api/papers/{pid}/notes", json={"body": "private thought", "visibility": "private"})
    feed = client.get(f"/api/groups/{gid}").json()["feed"]
    assert [(f["kind"], f["actor"], f["excerpt"]) for f in feed] == [
        ("note", "admin", "shared thought"), ("paper", "ayse", None)]
    assert [p["id"] for p in ayse.get("/api/papers", params={"group_id": gid}).json()] == [pid]


def test_database_itself_hides_rows(repo, client, member):
    """The policies hold even for a query with no filter at all, as the request role."""
    member("ayse")
    add(client, "hidden ibis", "Ibis", "private")
    client.post("/api/papers/1/notes", json={"body": "hidden note", "visibility": "private"})
    ayse_id = next(u["id"] for u in client.get("/api/people").json() if u["username"] == "ayse")
    with repo._as(ayse_id) as c:
        assert c.execute("select count(*) as n from papers").fetchone()["n"] == 0
        assert c.execute("select count(*) as n from chunks").fetchone()["n"] == 0
        assert c.execute("select count(*) as n from notes").fetchone()["n"] == 0
    for sql in ("select password_hash from users", "select * from sessions", "select * from invites"):
        with pytest.raises(pg.InsufficientPrivilege):
            with repo._as(ayse_id) as c:
                c.execute(sql)
