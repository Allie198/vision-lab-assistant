"""Ports: what the application needs from the outside world. Adapters implement these.

Every PaperRepository and GroupRepository call that takes `uid` runs as that person: the database itself hides what
they may not see (row-level security), so a forgotten filter in a query cannot leak another group's papers.
"""

from __future__ import annotations

from datetime import datetime
from typing import Protocol

from app.domain.accounts import FeedItem, Group, GroupRef, GroupSummary, Person, Session, User
from app.domain.graph import Links
from app.domain.library import AddedPaper, ChunkDraft, NewPaper, Note, Paper, PaperSummary, Vector
from app.domain.search import Hit, Key


class PaperRepository(Protocol):
    def has_arxiv(self, uid: int, arxiv_id: str) -> bool: ...
    def add_paper(self, uid: int, paper: NewPaper, chunks: list[ChunkDraft], visibility: str,
                  group_ids: list[int]) -> int: ...
    def list_papers(self, uid: int, group_id: int | None = None) -> list[PaperSummary]: ...
    def get_paper(self, uid: int, paper_id: int) -> Paper | None: ...
    def delete_paper(self, uid: int, paper_id: int) -> bool: ...
    def set_sharing(self, uid: int, paper_id: int, visibility: str, group_ids: list[int]) -> bool:
        """False if the paper is not this person's."""
    def add_note(self, uid: int, paper_id: int, page: int | None, body: str, visibility: str,
                 embedding: Vector | None) -> Note | None: ...
    def delete_note(self, uid: int, note_id: int) -> bool: ...
    def visible_ids(self, uid: int) -> list[int]: ...
    def best_chunks(self, uid: int, paper_ids: list[int], vector: Vector | None, query: str) -> list[Hit]:
        """The chunk of each paper that best fits the question (by vector, else by words, else its first one)."""

    # search, limited to what uid may see
    def keyword_search(self, uid: int, query: str, limit: int) -> list[Key]: ...
    def nearest(self, uid: int, vector: Vector, limit: int) -> list[Key]: ...
    def hits(self, uid: int, keys: list[tuple[Key, float]]) -> list[Hit]: ...

    # embeddings filled in later when the model was down at ingest (not tied to a person)
    def missing_embeddings(self, limit: int) -> list[tuple[Key, str]]: ...
    def set_embeddings(self, rows: list[tuple[Key, Vector]]) -> None: ...


class GraphRepository(Protocol):
    """The paper graph (Apache AGE). It knows only ids and author keys; callers limit reads to visible papers."""

    def index_paper(self, paper_id: int, author_keys: list[str]) -> None:
        """Adds or refreshes the paper's node, its authors and its SIMILAR edges to its nearest papers."""
    def remove_paper(self, paper_id: int) -> None: ...
    def links(self, paper_id: int, visible: list[int]) -> Links:
        """Edges from paper_id that pass only through papers in `visible`."""
    def all_papers(self) -> list[tuple[int, str]]:
        """(id, authors) of every paper, for a rebuild. Background work, not tied to a person."""


class GroupRepository(Protocol):
    def my_groups(self, uid: int) -> list[GroupSummary]: ...
    def my_group_ids(self, uid: int) -> set[int]: ...
    def create_group(self, uid: int, name: str) -> int: ...
    def get_group(self, uid: int, group_id: int) -> Group | None: ...
    def rename_group(self, uid: int, group_id: int, name: str) -> bool: ...
    def delete_group(self, uid: int, group_id: int) -> bool: ...
    def add_member(self, uid: int, group_id: int, member_id: int) -> None: ...
    def remove_member(self, uid: int, group_id: int, member_id: int) -> bool: ...
    def feed(self, uid: int, group_id: int, limit: int) -> list[FeedItem]: ...
    def group_refs(self, uid: int, paper_id: int) -> list[GroupRef]: ...


class AccountRepository(Protocol):
    """Sign-in data. Runs outside any person's view: these tables are never open to the request role."""

    def count_users(self) -> int: ...
    def create_user(self, username: str, display_name: str, password_hash: str, invite_hash: str | None,
                    now: datetime) -> User:
        """The first account becomes admin and needs no invite; later ones need a live, unused invite.
        Raises BadInput if the username is taken or the invite is not valid."""
    def password_of(self, username: str) -> tuple[User, str] | None: ...
    def set_password(self, user_id: int, password_hash: str) -> None: ...
    def create_session(self, user_id: int, token_hash: str, expires_at: datetime) -> None: ...
    def session(self, token_hash: str, now: datetime) -> Session | None: ...
    def touch_auth(self, token_hash: str, now: datetime) -> None: ...
    def delete_session(self, token_hash: str) -> None: ...
    def create_invite(self, user_id: int, code_hash: str, expires_at: datetime) -> None: ...
    def people(self) -> list[Person]: ...
    def person(self, username: str) -> Person | None: ...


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

    async def forward(self, who: Session, method: str, path: str, query: dict[str, str],
                      body: bytes) -> tuple[int, bytes]:
        """-> status and JSON body, sent as `who`. Raises SourceUnavailable when the service is not running."""


__all__ = [
    "AccountRepository", "AddedPaper", "ArxivSource", "ChatModel", "Embedder", "GraphRepository", "GroupRepository",
    "MonitorGateway",
    "PaperRepository", "PdfReader",
]
