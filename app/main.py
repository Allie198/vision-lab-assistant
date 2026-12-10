"""HTTP API and the single-page UI.

    .venv/Scripts/python -m uvicorn app.main:create_app --factory --host 127.0.0.1 --port 4400
"""

from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path

import httpx
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from app import db, papers, rag, search
from app.config import Settings, get_settings
from app.llm import ModelUnavailable, Ollama
from app.monitor import Monitor, load_machines

STATIC = Path(__file__).parent / "static"


class NoteIn(BaseModel):
    body: str = Field(max_length=10_000)
    page: int | None = Field(default=None, ge=1)


class ArxivIn(BaseModel):
    arxiv_id: str = Field(max_length=64)


class AskIn(BaseModel):
    question: str = Field(min_length=1, max_length=2000)


def create_app(settings: Settings | None = None, *, llm: Ollama | None = None, monitor: Monitor | None = None,
               http: httpx.Client | None = None, start_monitor: bool = True) -> FastAPI:
    s = settings or get_settings()
    conn = db.connect(s.data_dir)
    llm = llm or Ollama(s)
    mon = monitor or Monitor(load_machines(s.machines_file), s.monitor_interval)
    web = http or httpx.Client(timeout=60, headers={"User-Agent": "vision-lab-assistant"})

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        if start_monitor:
            mon.start()
        yield
        mon.stop()

    app = FastAPI(title="İTÜ Vision Lab Assistant", lifespan=lifespan)

    @app.get("/")
    def index() -> FileResponse:
        return FileResponse(STATIC / "index.html")

    @app.get("/api/papers")
    def list_papers() -> list[dict]:
        rows = conn.execute(
            "select p.id, p.title, p.authors, p.arxiv_id, p.pages, p.added_at, "
            "(select count(*) from notes n where n.paper_id = p.id) as notes "
            "from papers p order by p.id desc"
        ).fetchall()
        return [dict(r) for r in rows]

    @app.get("/api/papers/{paper_id}")
    def get_paper(paper_id: int) -> dict:
        p = conn.execute("select * from papers where id = ?", (paper_id,)).fetchone()
        if not p:
            raise HTTPException(404, "paper not found")
        notes = conn.execute(
            "select id, page, body, created_at from notes where paper_id = ? order by id desc", (paper_id,)
        ).fetchall()
        return {**dict(p), "notes": [dict(n) for n in notes]}

    @app.delete("/api/papers/{paper_id}")
    def delete_paper(paper_id: int) -> dict:
        with conn:
            n = conn.execute("delete from papers where id = ?", (paper_id,)).rowcount
        if not n:
            raise HTTPException(404, "paper not found")
        return {"deleted": paper_id}

    @app.post("/api/papers/upload")
    async def upload(file: UploadFile = File(...), title: str = Form(""), authors: str = Form("")) -> dict:
        data = await file.read(papers.MAX_PDF + 1)
        try:
            pages = papers.pdf_pages(data)
            name = title or Path(file.filename or "").stem
            return papers.add_paper(conn, llm, title=name[:500], authors=authors[:500], pages=pages)
        except papers.BadInput as e:
            raise HTTPException(400, str(e)) from e

    @app.post("/api/papers/arxiv")
    def add_arxiv(body: ArxivIn) -> dict:
        try:
            meta = papers.fetch_arxiv(web, body.arxiv_id)
            return papers.add_paper(conn, llm, **meta)
        except papers.BadInput as e:
            raise HTTPException(400, str(e)) from e
        except httpx.HTTPError as e:
            raise HTTPException(502, f"arXiv unreachable: {e}") from e

    @app.post("/api/papers/{paper_id}/notes")
    def add_note(paper_id: int, body: NoteIn) -> dict:
        try:
            return papers.add_note(conn, llm, paper_id, body.body, body.page)
        except papers.BadInput as e:
            raise HTTPException(400, str(e)) from e
        except LookupError as e:
            raise HTTPException(404, str(e)) from e

    @app.delete("/api/notes/{note_id}")
    def delete_note(note_id: int) -> dict:
        with conn:
            n = conn.execute("delete from notes where id = ?", (note_id,)).rowcount
        if not n:
            raise HTTPException(404, "note not found")
        return {"deleted": note_id}

    @app.get("/api/search")
    def do_search(q: str, k: int = 10) -> list[dict]:
        return search.search(conn, llm, q[:500], k=max(1, min(k, 50)))

    @app.post("/api/ask")
    def ask(body: AskIn) -> dict:
        return rag.ask(conn, llm, body.question)

    @app.post("/api/reindex")
    def reindex() -> dict:
        try:
            return {"embedded": papers.reindex(conn, llm)}
        except ModelUnavailable as e:
            raise HTTPException(503, str(e)) from e

    @app.get("/api/machines")
    def machines() -> list[dict]:
        return mon.status()

    @app.get("/api/machines/free-gpus")
    def free_gpus() -> list[dict]:
        return mon.free_gpus()

    app.state.conn = conn
    return app
