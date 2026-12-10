"""Adding papers (PDF upload or arXiv id) and notes."""

from __future__ import annotations

import io
import re
import sqlite3
import xml.etree.ElementTree as ET

import httpx
from pypdf import PdfReader

from app.llm import ModelUnavailable, Ollama, pack

CHUNK = 1200
OVERLAP = 200
MAX_PDF = 50 * 1024 * 1024
ARXIV_ID = re.compile(r"^(\d{4}\.\d{4,5}|[a-z\-]+(\.[A-Z]{2})?/\d{7})(v\d+)?$")
ATOM = "{http://www.w3.org/2005/Atom}"


class BadInput(ValueError):
    pass


def pdf_pages(data: bytes) -> list[str]:
    if len(data) > MAX_PDF:
        raise BadInput("PDF too large (50 MB max)")
    if not data.startswith(b"%PDF"):
        raise BadInput("not a PDF file")
    try:
        reader = PdfReader(io.BytesIO(data))
        return [(p.extract_text() or "").strip() for p in reader.pages]
    except Exception as e:  # pypdf raises many types on broken files
        raise BadInput(f"could not read PDF: {e}") from e


def split(text: str) -> list[str]:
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


def _embed_or_none(llm: Ollama, texts: list[str]) -> list[bytes | None]:
    try:
        return [pack(v) for v in llm.embed(texts)]
    except ModelUnavailable:
        return [None] * len(texts)  # FTS still works; /api/reindex fills these later


def add_paper(
    conn: sqlite3.Connection,
    llm: Ollama,
    *,
    title: str,
    pages: list[str],
    authors: str = "",
    abstract: str = "",
    arxiv_id: str | None = None,
) -> dict:
    title = title.strip() or "Untitled"
    if arxiv_id and conn.execute("select 1 from papers where arxiv_id = ?", (arxiv_id,)).fetchone():
        raise BadInput(f"arXiv {arxiv_id} is already in the library")
    rows = [(i + 1, c) for i, page in enumerate(pages) for c in split(page)]
    vectors = _embed_or_none(llm, [c for _, c in rows])
    with conn:
        cur = conn.execute(
            "insert into papers(title, authors, abstract, arxiv_id, pages) values (?,?,?,?,?)",
            (title, authors, abstract, arxiv_id, len(pages)),
        )
        pid = cur.lastrowid
        conn.executemany(
            "insert into chunks(paper_id, page, content, embedding) values (?,?,?,?)",
            [(pid, p, c, v) for (p, c), v in zip(rows, vectors)],
        )
    return {
        "id": pid,
        "title": title,
        "pages": len(pages),
        "chunks": len(rows),
        "embedded": sum(v is not None for v in vectors),
        "no_text": not rows,
    }


def fetch_arxiv(http: httpx.Client, arxiv_id: str) -> dict:
    arxiv_id = arxiv_id.strip().removeprefix("arXiv:").removeprefix("https://arxiv.org/abs/")
    if not ARXIV_ID.match(arxiv_id):
        raise BadInput("invalid arXiv id")
    r = http.get("https://export.arxiv.org/api/query", params={"id_list": arxiv_id})
    r.raise_for_status()
    entry = ET.fromstring(r.text).find(f"{ATOM}entry")
    if entry is None or entry.find(f"{ATOM}title") is None:
        raise BadInput("arXiv paper not found")
    meta = {
        "title": " ".join((entry.findtext(f"{ATOM}title") or "").split()),
        "abstract": " ".join((entry.findtext(f"{ATOM}summary") or "").split()),
        "authors": ", ".join(a.findtext(f"{ATOM}name") or "" for a in entry.findall(f"{ATOM}author")),
    }
    pdf = http.get(f"https://arxiv.org/pdf/{arxiv_id}", follow_redirects=True)
    pdf.raise_for_status()
    meta["pages"] = pdf_pages(pdf.content)
    meta["arxiv_id"] = re.sub(r"v\d+$", "", arxiv_id)
    return meta


def add_note(conn: sqlite3.Connection, llm: Ollama, paper_id: int, body: str, page: int | None) -> dict:
    body = body.strip()
    if not body:
        raise BadInput("note is empty")
    if len(body) > 10_000:
        raise BadInput("note too long (10000 chars max)")
    if not conn.execute("select 1 from papers where id = ?", (paper_id,)).fetchone():
        raise LookupError("paper not found")
    [vec] = _embed_or_none(llm, [body])
    with conn:
        cur = conn.execute(
            "insert into notes(paper_id, page, body, embedding) values (?,?,?,?)",
            (paper_id, page, body, vec),
        )
    return {"id": cur.lastrowid, "paper_id": paper_id, "page": page, "body": body}


def reindex(conn: sqlite3.Connection, llm: Ollama) -> int:
    """Embed chunks and notes that were stored while the model was down."""
    done = 0
    for table, col in (("chunks", "content"), ("notes", "body")):
        rows = conn.execute(f"select id, {col} from {table} where embedding is null").fetchall()
        for i in range(0, len(rows), 64):
            part = rows[i : i + 64]
            vecs = llm.embed([r[1] for r in part])
            with conn:
                conn.executemany(
                    f"update {table} set embedding = ? where id = ?",
                    [(pack(v), r[0]) for v, r in zip(vecs, part)],
                )
            done += len(part)
    return done
