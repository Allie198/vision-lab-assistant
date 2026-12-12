"""Related papers from the AGE graph, and that the graph never shows what a person may not see. Needs TEST_DATABASE_URL."""

from __future__ import annotations

from app.domain.graph import Links, author_key, author_names, rank
from tests.test_sharing import add


def add_by(c, text, title, authors, visibility="lab"):
    from tests.conftest import make_pdf

    r = c.post("/api/papers/upload", files={"file": ("a.pdf", make_pdf([text]), "application/pdf")},
               data={"title": title, "authors": authors, "visibility": visibility})
    assert r.status_code == 200, r.text
    return r.json()["id"]


def related(c, pid):
    r = c.get(f"/api/papers/{pid}/related")
    assert r.status_code == 200, r.text
    return {p["id"]: p for p in r.json()}


def test_author_rules():
    assert author_names("A. Smith, B. Jones and C. Wu") == ["A. Smith", "B. Jones", "C. Wu"]
    assert author_names("") == []
    assert author_key(" Kaiming  He ") == author_key("kaiming he")


def test_rank_prefers_shared_authors():
    order = rank(Links(similar={2: 0.9, 3: 0.5}, authors={3: 1}, neighbour={4: 0.8, 2: 0.99}))
    assert [(pid, reason) for pid, reason, _ in order] == [(3, "author"), (2, "similar"), (4, "neighbour")]


def test_related_by_author_and_similarity(client):
    a = add_by(client, "vision transformer patches attention", "ViT", "Alexey Dosovitskiy, Lucas Beyer")
    b = add_by(client, "big transfer image classification", "BiT", "Lucas Beyer, Xiaohua Zhai")
    c = add_by(client, "vision transformer patches attention scaling", "ViT-22B", "Someone Else")
    found = related(client, a)
    assert found[b]["reason"] == "author" and found[b]["shared_authors"] == ["Lucas Beyer"]
    assert found[c]["reason"] == "similar"


def test_graph_never_shows_hidden_papers(client, member):
    ayse = member("ayse")
    mine = add_by(ayse, "diffusion models denoising", "Mine", "Ayse Yilmaz")
    hidden = add_by(client, "diffusion models denoising score", "Hidden", "Ayse Yilmaz", "private")
    open_ = add_by(client, "diffusion models sampling", "Open", "Other Person")
    found = related(ayse, mine)
    assert hidden not in found and open_ in found
    assert related(client, mine)[hidden]["reason"] == "author"  # the owner does see it
    assert ayse.get(f"/api/papers/{hidden}/related").status_code == 404


def test_deleted_paper_leaves_the_graph(client):
    a = add(client, "graph neural networks", "GNN")
    b = add(client, "graph neural networks message passing", "MPNN")
    assert b in related(client, a)
    client.delete(f"/api/papers/{b}")
    assert related(client, a) == {}


def test_rebuild_is_admin_only(client, member):
    add(client, "x", "X")
    assert member("ayse").post("/api/graph/rebuild").status_code == 403
    assert client.post("/api/graph/rebuild").json() == {"embedded": 1}
