"""Composition root: the only place that knows which adapter fills which port.

    uvicorn app.main:create_app --factory --host 0.0.0.0 --port 8000
"""

from __future__ import annotations

from contextlib import asynccontextmanager
from dataclasses import dataclass

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.adapters.inbound.http.monitor import build_monitor_router
from app.adapters.inbound.http.routes import build_router, install_error_handlers
from app.adapters.outbound.documents import ArxivApi, PypdfReader
from app.adapters.outbound.monitor_service import MonitorService
from app.adapters.outbound.ollama import Ollama
from app.application.library import LibraryService
from app.application.search import AskService, SearchService
from app.config import Settings, get_settings
from app.ports import ArxivSource, ChatModel, Embedder, MonitorGateway, PaperRepository, PdfReader


@dataclass
class Adapters:
    """Everything outside the hexagon. Tests pass their own fakes here."""

    repo: PaperRepository
    embedder: Embedder
    chat: ChatModel
    pdf: PdfReader
    arxiv: ArxivSource
    monitor: MonitorGateway


def default_adapters(s: Settings) -> Adapters:
    from app.adapters.outbound.postgres import PostgresRepository  # imported here so tests need no driver

    model = Ollama(s.ollama_url, s.chat_model, s.embed_model)
    return Adapters(
        repo=PostgresRepository(s.database_url), embedder=model, chat=model, pdf=PypdfReader(),
        arxiv=ArxivApi(), monitor=MonitorService(s.monitor_url, s.monitor_identity_key),
    )


def create_app(settings: Settings | None = None, adapters: Adapters | None = None) -> FastAPI:
    s = settings or get_settings()
    owns_adapters = adapters is None  # close only what we opened; tests keep their repo
    a = adapters or default_adapters(s)

    library = LibraryService(a.repo, a.embedder, a.pdf, a.arxiv)
    search = SearchService(a.repo, a.embedder)
    ask = AskService(search, a.chat)

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        yield
        if owns_adapters and hasattr(a.repo, "close"):
            a.repo.close()

    app = FastAPI(title="ITU Vision Lab Assistant", lifespan=lifespan)
    if s.cors_origins:
        app.add_middleware(CORSMiddleware, allow_origins=s.cors_origins, allow_methods=["*"], allow_headers=["*"])
    install_error_handlers(app)
    app.include_router(build_router(library, search, ask))
    app.include_router(build_monitor_router(a.monitor))
    return app
