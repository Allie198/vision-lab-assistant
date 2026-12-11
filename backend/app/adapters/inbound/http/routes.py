"""HTTP adapter: turns requests into use-case calls and domain errors into status codes.

Response types are the domain dataclasses themselves, so the OpenAPI schema (and the
TypeScript types generated from it into shared/) always match what the code returns.
"""

from __future__ import annotations

from fastapi import APIRouter, FastAPI, File, Form, Query, Request, UploadFile
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from app.application.library import LibraryService
from app.application.monitoring import MonitorService
from app.application.search import AskService, SearchService
from app.domain import errors
from app.domain.library import MAX_FIELD, MAX_NOTE, MAX_PDF, AddedPaper, Note, Paper, PaperSummary
from app.domain.monitoring import FreeGpu, MachineStatus
from app.domain.search import Answer, Hit


class NoteIn(BaseModel):
    body: str = Field(max_length=MAX_NOTE)
    page: int | None = Field(default=None, ge=1)


class ArxivIn(BaseModel):
    arxiv_id: str = Field(max_length=64)


class AskIn(BaseModel):
    question: str = Field(min_length=1, max_length=2000)


class Deleted(BaseModel):
    deleted: int


class Reindexed(BaseModel):
    embedded: int


class Health(BaseModel):
    ok: bool


STATUS = {
    errors.BadInput: 400,
    errors.NotFound: 404,
    errors.SourceUnavailable: 502,
    errors.ModelUnavailable: 503,
}


def install_error_handlers(app: FastAPI) -> None:
    for exc, code in STATUS.items():
        def handler(_: Request, e: Exception, code: int = code) -> JSONResponse:
            return JSONResponse({"detail": str(e)}, status_code=code)
        app.add_exception_handler(exc, handler)


def build_router(library: LibraryService, search: SearchService, ask: AskService, monitor: MonitorService) -> APIRouter:
    r = APIRouter(prefix="/api")

    @r.get("/health", response_model=Health)
    def health() -> Health:
        return Health(ok=True)

    @r.get("/papers", response_model=list[PaperSummary])
    def list_papers():
        return library.list_papers()

    @r.get("/papers/{paper_id}", response_model=Paper)
    def get_paper(paper_id: int):
        return library.get_paper(paper_id)

    @r.delete("/papers/{paper_id}", response_model=Deleted)
    def delete_paper(paper_id: int):
        library.delete_paper(paper_id)
        return Deleted(deleted=paper_id)

    @r.post("/papers/upload", response_model=AddedPaper)
    async def upload(file: UploadFile = File(...), title: str = Form(""), authors: str = Form("")):
        data = await file.read(MAX_PDF + 1)
        name = title or (file.filename or "").rsplit(".", 1)[0]
        return library.add_pdf(data, title=name[:MAX_FIELD], authors=authors[:MAX_FIELD])

    @r.post("/papers/arxiv", response_model=AddedPaper)
    def add_arxiv(body: ArxivIn):
        return library.add_arxiv(body.arxiv_id)

    @r.post("/papers/{paper_id}/notes", response_model=Note)
    def add_note(paper_id: int, body: NoteIn):
        return library.add_note(paper_id, body.body, body.page)

    @r.delete("/notes/{note_id}", response_model=Deleted)
    def delete_note(note_id: int):
        library.delete_note(note_id)
        return Deleted(deleted=note_id)

    @r.get("/search", response_model=list[Hit])
    def do_search(q: str = Query(max_length=500), k: int = Query(10, ge=1, le=50)):
        return search.search(q, k)

    @r.post("/ask", response_model=Answer)
    def do_ask(body: AskIn):
        return ask.ask(body.question)

    @r.post("/reindex", response_model=Reindexed)
    def reindex():
        return Reindexed(embedded=library.reindex())

    @r.get("/machines", response_model=list[MachineStatus])
    def machines():
        return monitor.status()

    @r.get("/machines/free-gpus", response_model=list[FreeGpu])
    def free_gpus():
        return monitor.free_gpus()

    return r
