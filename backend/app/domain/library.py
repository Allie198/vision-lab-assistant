"""Papers, chunks and notes, and the rules for making them."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime

from app.domain.accounts import GroupRef, NoteVisibility, PaperVisibility
from app.domain.errors import BadInput

CHUNK = 1200
OVERLAP = 200
MAX_PDF = 50 * 1024 * 1024
MAX_NOTE = 10_000
MAX_FIELD = 500
ARXIV_ID = re.compile(r"^(\d{4}\.\d{4,5}|[a-z\-]+(\.[A-Z]{2})?/\d{7})(v\d+)?$")

Vector = list[float]


@dataclass(frozen=True)
class NewPaper:
    title: str
    pages: list[str]
    authors: str = ""
    abstract: str = ""
    arxiv_id: str | None = None


@dataclass(frozen=True)
class ChunkDraft:
    page: int
    content: str
    embedding: Vector | None = None


@dataclass(frozen=True)
class PaperSummary:
    id: int
    title: str
    authors: str
    arxiv_id: str | None
    pages: int
    added_at: datetime
    notes: int
    owner: str | None
    visibility: PaperVisibility
    mine: bool


@dataclass(frozen=True)
class Note:
    id: int
    paper_id: int
    page: int | None
    body: str
    created_at: datetime
    author: str | None
    visibility: NoteVisibility
    mine: bool


@dataclass(frozen=True)
class Paper:
    id: int
    title: str
    authors: str
    arxiv_id: str | None
    abstract: str
    pages: int
    added_at: datetime
    owner: str | None
    visibility: PaperVisibility
    mine: bool
    groups: list[GroupRef]
    notes: list[Note]


@dataclass(frozen=True)
class AddedPaper:
    id: int
    title: str
    pages: int
    chunks: int
    embedded: int
    no_text: bool


def split_text(text: str) -> list[str]:
    """Fixed-size chunks with overlap, so a sentence cut at a border is still found."""
    text = re.sub(r"\s+", " ", text).strip()
    if not text:
        return []
    out, start = [], 0
    while start < len(text):
        out.append(text[start : start + CHUNK])
        if start + CHUNK >= len(text):
            break
        start += CHUNK - OVERLAP
    return out


def chunk_pages(pages: list[str]) -> list[tuple[int, str]]:
    return [(i + 1, c) for i, page in enumerate(pages) for c in split_text(page)]


def clean_paper(p: NewPaper) -> NewPaper:
    return NewPaper(
        title=(p.title.strip() or "Untitled")[:MAX_FIELD],
        authors=p.authors.strip()[:MAX_FIELD],
        abstract=p.abstract.strip(),
        arxiv_id=p.arxiv_id,
        pages=p.pages,
    )


def clean_note(body: str) -> str:
    body = body.strip()
    if not body:
        raise BadInput("note is empty")
    if len(body) > MAX_NOTE:
        raise BadInput(f"note too long ({MAX_NOTE} chars max)")
    return body


def normalize_arxiv_id(raw: str) -> str:
    """Accepts '2401.01234', 'arXiv:2401.01234v2' or an abs URL. Returns the id with version."""
    s = raw.strip().removeprefix("arXiv:").removeprefix("https://arxiv.org/abs/").removeprefix("http://arxiv.org/abs/")
    if not ARXIV_ID.match(s):
        raise BadInput("invalid arXiv id")
    return s


def arxiv_base(arxiv_id: str) -> str:
    """The id without its version, so v1 and v2 count as the same paper."""
    return re.sub(r"v\d+$", "", arxiv_id)


def check_pdf(data: bytes) -> None:
    if len(data) > MAX_PDF:
        raise BadInput("PDF too large (50 MB max)")
    if not data.startswith(b"%PDF"):
        raise BadInput("not a PDF file")
