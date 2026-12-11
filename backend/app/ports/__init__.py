"""Ports: what the application needs from the outside world. Adapters implement these."""

from __future__ import annotations

from typing import Protocol

from app.domain.library import AddedPaper, ChunkDraft, NewPaper, Note, Paper, PaperSummary, Vector
from app.domain.search import Hit, Key


class PaperRepository(Protocol):
    def has_arxiv(self, arxiv_id: str) -> bool: ...
    def add_paper(self, paper: NewPaper, chunks: list[ChunkDraft]) -> int: ...
    def list_papers(self) -> list[PaperSummary]: ...
    def get_paper(self, paper_id: int) -> Paper | None: ...
    def delete_paper(self, paper_id: int) -> bool: ...
    def add_note(self, paper_id: int, page: int | None, body: str, embedding: Vector | None) -> Note | None: ...
    def delete_note(self, note_id: int) -> bool: ...

    # search
    def keyword_search(self, query: str, limit: int) -> list[Key]: ...
    def nearest(self, vector: Vector, limit: int) -> list[Key]: ...
    def hits(self, keys: list[tuple[Key, float]]) -> list[Hit]: ...

    # embeddings filled in later when the model was down at ingest
    def missing_embeddings(self, limit: int) -> list[tuple[Key, str]]: ...
    def set_embeddings(self, rows: list[tuple[Key, Vector]]) -> None: ...


class Embedder(Protocol):
    def embed(self, texts: list[str]) -> list[Vector]:
        """Unit-length vectors. Raises ModelUnavailable."""


class ChatModel(Protocol):
    def chat(self, system: str, user: str) -> str:
        """Raises ModelUnavailable."""


class PdfReader(Protocol):
    def pages(self, data: bytes) -> list[str]:
        """Text of each page. Raises BadInput for broken files."""


class ArxivSource(Protocol):
    def fetch(self, arxiv_id: str) -> tuple[NewPaper, bytes]:
        """Metadata and PDF bytes. Raises BadInput if not found, SourceUnavailable if unreachable."""


class MonitorGateway(Protocol):
    """The separate monitoring service (monitor/). Requests pass through unchanged; it decides who may see what."""

    enabled: bool

    async def forward(self, method: str, path: str, query: dict[str, str], body: bytes) -> tuple[int, bytes]:
        """-> status and JSON body. Raises SourceUnavailable when the service is not running."""


__all__ = [
    "AddedPaper", "ArxivSource", "ChatModel", "Embedder", "MonitorGateway", "PaperRepository", "PdfReader",
]
