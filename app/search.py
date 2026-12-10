"""Hybrid search: FTS5 keywords + embedding cosine, fused with reciprocal rank fusion."""

from __future__ import annotations

import re
import sqlite3

import numpy as np

from app.llm import ModelUnavailable, Ollama, unpack

RRF_K = 60
POOL = 50


def _fts_query(q: str) -> str:
    words = re.findall(r"\w+", q.lower())
    return " OR ".join(f'"{w}"' for w in words[:20])


def _keyword(conn: sqlite3.Connection, q: str) -> list[tuple[str, int]]:
    fq = _fts_query(q)
    if not fq:
        return []
    chunks = conn.execute(
        "select rowid from chunk_fts where chunk_fts match ? order by bm25(chunk_fts) limit ?", (fq, POOL)
    ).fetchall()
    notes = conn.execute(
        "select rowid from note_fts where note_fts match ? order by bm25(note_fts) limit ?", (fq, POOL)
    ).fetchall()
    # interleave so notes are not always ranked after every chunk
    out: list[tuple[str, int]] = []
    for i in range(max(len(chunks), len(notes))):
        if i < len(chunks):
            out.append(("chunk", chunks[i][0]))
        if i < len(notes):
            out.append(("note", notes[i][0]))
    return out


def _semantic(conn: sqlite3.Connection, llm: Ollama, q: str) -> list[tuple[str, int]]:
    try:
        [qv] = llm.embed([q])
    except ModelUnavailable:
        return []
    keys: list[tuple[str, int]] = []
    vecs: list[np.ndarray] = []
    for kind, table in (("chunk", "chunks"), ("note", "notes")):
        for r in conn.execute(f"select id, embedding from {table} where embedding is not null"):
            v = unpack(r[1])
            if v.shape == qv.shape:
                keys.append((kind, r[0]))
                vecs.append(v)
    if not vecs:
        return []
    sims = np.vstack(vecs) @ qv
    top = np.argsort(-sims)[:POOL]
    return [keys[i] for i in top]


def search(conn: sqlite3.Connection, llm: Ollama, q: str, k: int = 8) -> list[dict]:
    q = q.strip()
    if not q:
        return []
    scores: dict[tuple[str, int], float] = {}
    for ranking in (_keyword(conn, q), _semantic(conn, llm, q)):
        for rank, key in enumerate(ranking):
            scores[key] = scores.get(key, 0.0) + 1.0 / (RRF_K + rank + 1)
    best = sorted(scores, key=lambda key: -scores[key])[:k]
    return [_hit(conn, kind, rid, scores[(kind, rid)]) for kind, rid in best]


def _hit(conn: sqlite3.Connection, kind: str, rid: int, score: float) -> dict:
    if kind == "chunk":
        r = conn.execute(
            "select c.paper_id, c.page, c.content as text, p.title from chunks c "
            "join papers p on p.id = c.paper_id where c.id = ?",
            (rid,),
        ).fetchone()
    else:
        r = conn.execute(
            "select n.paper_id, n.page, n.body as text, p.title from notes n "
            "join papers p on p.id = n.paper_id where n.id = ?",
            (rid,),
        ).fetchone()
    return {
        "kind": kind,
        "id": rid,
        "paper_id": r["paper_id"],
        "title": r["title"],
        "page": r["page"],
        "text": r["text"],
        "score": round(score, 5),
    }
