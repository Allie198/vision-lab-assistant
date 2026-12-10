from __future__ import annotations

from app import db
from app.monitor import parse_probe
from tests.conftest import make_pdf


def upload(client, pages, title="Attention paper"):
    return client.post(
        "/api/papers/upload",
        files={"file": ("a.pdf", make_pdf(pages), "application/pdf")},
        data={"title": title},
    )


def test_migrations_apply_once(tmp_path):
    conn = db.connect(tmp_path)
    assert db.migrate(conn) == []
    assert conn.execute("select count(*) from schema_migrations").fetchone()[0] == len(db.MIGRATIONS)


def test_upload_and_list(client):
    r = upload(client, ["Transformers use self attention", "Results on translation"])
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["pages"] == 2 and body["chunks"] == 2 and body["embedded"] == 2
    papers = client.get("/api/papers").json()
    assert [p["title"] for p in papers] == ["Attention paper"]


def test_rejects_non_pdf(client):
    r = client.post("/api/papers/upload", files={"file": ("x.pdf", b"hello", "application/pdf")})
    assert r.status_code == 400


def test_notes_add_list_delete(client):
    pid = upload(client, ["some text"]).json()["id"]
    r = client.post(f"/api/papers/{pid}/notes", json={"body": "check figure 3", "page": 1})
    assert r.status_code == 200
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


def test_ask_cites_sources(client, llm):
    upload(client, ["Adam optimizer uses adaptive learning rates"])
    r = client.post("/api/ask", json={"question": "what does adam use"}).json()
    assert r["answer"] == "Answer from sources [1]."
    assert r["sources"] and "[1]" in llm.chats[0]


def test_ask_without_model_returns_sources(client, llm):
    upload(client, ["Batch normalization stabilizes training"])
    llm.up = False
    r = client.post("/api/ask", json={"question": "batch normalization"}).json()
    assert r["answer"] is None and r["fallback"] == "model_unavailable" and r["sources"]


def test_model_down_at_ingest_then_reindex(client, llm):
    llm.up = False
    body = upload(client, ["Dropout prevents overfitting"]).json()
    assert body["embedded"] == 0
    assert client.get("/api/search", params={"q": "dropout"}).json()  # keyword search still works
    assert client.post("/api/reindex").status_code == 503
    llm.up = True
    assert client.post("/api/reindex").json() == {"embedded": 1}


def test_delete_paper_removes_chunks_and_notes(client):
    pid = upload(client, ["unique zebra word"]).json()["id"]
    client.post(f"/api/papers/{pid}/notes", json={"body": "zebra note"})
    assert client.delete(f"/api/papers/{pid}").status_code == 200
    assert client.get("/api/search", params={"q": "zebra"}).json() == []


def test_arxiv_rejects_bad_id(client):
    assert client.post("/api/papers/arxiv", json={"arxiv_id": "../../etc"}).status_code == 400


def test_machines_and_free_gpus(client, monitor):
    monitor.poll_once()
    machines = {m["name"]: m for m in client.get("/api/machines").json()}
    assert machines["gpu1"]["state"] == "ok" and machines["dead"]["state"] == "down"
    free = client.get("/api/machines/free-gpus").json()
    assert [(g["machine"], g["index"]) for g in free] == [("gpu1", 0)]


def test_parse_probe():
    out = "0, RTX 4090, 3, 500, 24564, 41\n@@\n67000000000 50000000000\n@@\n1000000000000 400000000000\n"
    s = parse_probe(out, 0)
    assert s.gpus[0]["name"] == "RTX 4090" and s.mem_available == 50000000000 and s.disk_free == 400000000000
