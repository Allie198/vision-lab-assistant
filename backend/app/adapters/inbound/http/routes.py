"""HTTP adapter: turns requests into use-case calls and domain errors into status codes.

Response types are the domain dataclasses themselves, so the OpenAPI schema (and the
TypeScript types generated from it into shared/) always match what the code returns.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Literal

from fastapi import APIRouter, Depends, FastAPI, File, Form, Query, Request, UploadFile
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from app.application.graph import GraphService
from app.application.library import LibraryService, Sharing
from app.application.search import AskService, SearchService
from app.domain import errors
from app.domain.accounts import Session
from app.domain.graph import RelatedPaper
from app.domain.library import MAX_FIELD, MAX_NOTE, MAX_PDF, AddedPaper, Note, Paper, PaperSummary
from app.domain.search import Answer, Hit


class NoteIn(BaseModel):
    body: str = Field(max_length=MAX_NOTE)
    page: int | None = Field(default=None, ge=1)
    visibility: Literal["private", "shared"] = "shared"


class SharingIn(BaseModel):
    visibility: Literal["private", "groups", "lab"] = "lab"
    group_ids: list[int] = Field(default_factory=list, max_length=50)

    def sharing(self) -> Sharing:
        return Sharing(self.visibility, self.group_ids)


class ArxivIn(SharingIn):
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
    errors.Unauthorized: 401,
    errors.Forbidden: 403,
    errors.SourceUnavailable: 502,
    errors.ModelUnavailable: 503,
}


def install_error_handlers(app: FastAPI) -> None:
    for exc, code in STATUS.items():
        def handler(_: Request, e: Exception, code: int = code) -> JSONResponse:
            return JSONResponse({"detail": str(e)}, status_code=code)
        app.add_exception_handler(exc, handler)


def build_router(library: LibraryService, search: SearchService, ask: AskService,
                 who: Callable[..., Session], graph: GraphService) -> APIRouter:
    r = APIRouter(prefix="/api")

    @r.get("/health", response_model=Health)
    def health() -> Health:
        return Health(ok=True)

    @r.get("/papers", response_model=list[PaperSummary])
    def list_papers(s: Session = Depends(who), group_id: int | None = None):
        return library.list_papers(s.user.id, group_id)

    @r.get("/papers/{paper_id}", response_model=Paper)
    def get_paper(paper_id: int, s: Session = Depends(who)):
        return library.get_paper(s.user.id, paper_id)

    @r.delete("/papers/{paper_id}", response_model=Deleted)
    def delete_paper(paper_id: int, s: Session = Depends(who)):
        library.delete_paper(s.user.id, paper_id)
        return Deleted(deleted=paper_id)

    @r.get("/papers/{paper_id}/related", response_model=list[RelatedPaper])
    def related(paper_id: int, s: Session = Depends(who)):
        return graph.related(s.user.id, paper_id)

    @r.post("/graph/rebuild", response_model=Reindexed)
    def rebuild_graph(s: Session = Depends(who)):
        return Reindexed(embedded=graph.rebuild(s.user.is_admin))

    @r.put("/papers/{paper_id}/sharing", response_model=Paper)
    def share_paper(paper_id: int, body: SharingIn, s: Session = Depends(who)):
        return library.share(s.user.id, paper_id, body.sharing())

    @r.post("/papers/upload", response_model=AddedPaper)
    def upload(s: Session = Depends(who), file: UploadFile = File(...), title: str = Form(""), authors: str = Form(""),
               visibility: Literal["private", "groups", "lab"] = Form("lab"), group_ids: list[int] = Form([])):
        # a plain def runs in the thread pool: reading the PDF and embedding it must not stop other requests
        data = file.file.read(MAX_PDF + 1)
        name = title or (file.filename or "").rsplit(".", 1)[0]
        return library.add_pdf(s.user.id, data, title=name[:MAX_FIELD], authors=authors[:MAX_FIELD],
                               sharing=Sharing(visibility, group_ids[:50]))

    @r.post("/papers/arxiv", response_model=AddedPaper)
    def add_arxiv(body: ArxivIn, s: Session = Depends(who)):
        return library.add_arxiv(s.user.id, body.arxiv_id, body.sharing())

    @r.post("/papers/{paper_id}/notes", response_model=Note)
    def add_note(paper_id: int, body: NoteIn, s: Session = Depends(who)):
        return library.add_note(s.user.id, paper_id, body.body, body.page, body.visibility)

    @r.delete("/notes/{note_id}", response_model=Deleted)
    def delete_note(note_id: int, s: Session = Depends(who)):
        library.delete_note(s.user.id, note_id)
        return Deleted(deleted=note_id)

    @r.get("/search", response_model=list[Hit])
    def do_search(s: Session = Depends(who), q: str = Query(max_length=500), k: int = Query(10, ge=1, le=50)):
        return search.search(s.user.id, q, k)

    @r.post("/ask", response_model=Answer)
    def do_ask(body: AskIn, s: Session = Depends(who)):
        return ask.ask(s.user.id, body.question)

    @r.post("/reindex", response_model=Reindexed)
    def reindex(s: Session = Depends(who)):
        if not s.user.is_admin:
            raise errors.Forbidden("only an admin can rebuild the index")
        return Reindexed(embedded=library.reindex())

    return r
