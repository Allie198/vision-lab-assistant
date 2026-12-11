"""HTTP API end to end against a real PostgreSQL + pgvector (fake model, fake arXiv)."""

from __future__ import annotations

from tests.conftest import make_pdf


def upload(client, pages, title="Attention paper"):
    return client.post(
        "/api/papers/upload",
        files={"file": ("a.pdf", make_pdf(pages), "application/pdf")},
        data={"title": title},
    )


def test_migrations_apply_once(repo):
    from app.adapters.outbound.postgres import migrate
    from tests.conftest import TEST_DB

    assert migrate(TEST_DB) == []


def test_upload_and_list(client):
    r = upload(client, ["Transformers use self attention", "Results on translation"])
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["pages"] == 2 and body["chunks"] == 2 and body["embedded"] == 2
    assert [p["title"] for p in client.get("/api/papers").json()] == ["Attention paper"]


def test_rejects_non_pdf(client):
    r = client.post("/api/papers/upload", files={"file": ("x.pdf", b"hello", "application/pdf")})
    assert r.status_code == 400


def test_notes_add_list_delete(client):
    pid = upload(client, ["some text"]).json()["id"]
    assert client.post(f"/api/papers/{pid}/notes", json={"body": "check figure 3", "page": 1}).status_code == 200
    paper = client.get(f"/api/papers/{pid}").json()
    assert [n["body"] for n in paper["notes"]] == ["check figure 3"]
    assert client.post(f"/api/papers/{pid}/notes", json={"body": "  "}).status_code == 400
    assert client.post("/api/papers/999/notes", json={"body": "x"}).status_code == 404
    assert client.delete(f"/api/notes/{paper['notes'][0]['id']}").status_code == 200
    assert client.get(f"/api/papers/{pid}").json()["notes"] == []


def test_search_finds_text_and_notes(client):
    pid = upload(client, ["Graph neural networks for molecules"]).json()["id"]
    upload(client, ["Diffusion models generate images"], title="Diffusion")
    client.post(f"/api/papers/{pid}/notes", json={"body": "compare with message passing baselines"})
    hits = client.get("/api/search", params={"q": "message passing"}).json()
    assert hits[0]["kind"] == "note" and hits[0]["paper_id"] == pid
    hits = client.get("/api/search", params={"q": "diffusion images"}).json()
    assert hits[0]["title"] == "Diffusion"


def test_ask_cites_sources(client, model):
    upload(client, ["Adam optimizer uses adaptive learning rates"])
    r = client.post("/api/ask", json={"question": "what does adam use"}).json()
    assert r["answer"] == "Answer from sources [1]."
    assert r["sources"] and "[1]" in model.chats[0]


def test_ask_without_model_returns_sources(client, model):
    upload(client, ["Batch normalization stabilizes training"])
    model.up = False
    r = client.post("/api/ask", json={"question": "batch normalization"}).json()
    assert r["answer"] is None and r["fallback"] == "model_unavailable" and r["sources"]


def test_model_down_at_ingest_then_reindex(client, model):
    model.up = False
    assert upload(client, ["Dropout prevents overfitting"]).json()["embedded"] == 0
    assert client.get("/api/search", params={"q": "dropout"}).json()  # keyword search still works
    assert client.post("/api/reindex").status_code == 503
    model.up = True
    assert client.post("/api/reindex").json() == {"embedded": 1}


def test_delete_paper_removes_chunks_and_notes(client):
    pid = upload(client, ["unique zebra word"]).json()["id"]
    client.post(f"/api/papers/{pid}/notes", json={"body": "zebra note"})
    assert client.delete(f"/api/papers/{pid}").status_code == 200
    assert client.get("/api/search", params={"q": "zebra"}).json() == []
    assert client.delete(f"/api/papers/{pid}").status_code == 404


def test_arxiv_add_and_duplicate(client):
    r = client.post("/api/papers/arxiv", json={"arxiv_id": "2401.01234v2"})
    assert r.status_code == 200 and r.json()["title"] == "Arxiv paper"
    assert client.post("/api/papers/arxiv", json={"arxiv_id": "2401.01234"}).status_code == 400  # same paper
    assert client.post("/api/papers/arxiv", json={"arxiv_id": "../../etc"}).status_code == 400


def test_machines_and_free_gpus(client):
    client.app.state.monitor.poll_once()
    machines = {m["name"]: m for m in client.get("/api/machines").json()}
    assert machines["gpu1"]["state"] == "ok" and machines["dead"]["state"] == "down"
    free = client.get("/api/machines/free-gpus").json()
    assert [(g["machine"], g["index"]) for g in free] == [("gpu1", 0)]
