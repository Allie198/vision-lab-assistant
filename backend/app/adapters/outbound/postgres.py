"""PaperRepository on PostgreSQL: full-text search with tsvector, vector search with pgvector.

Migrations are numbered .sql files in backend/migrations, applied once each in name order, under an advisory lock so two
backend containers starting together cannot run them twice.
"""

from __future__ import annotations

import re
from pathlib import Path

import numpy as np
from pgvector.psycopg import register_vector
from psycopg import connect
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from app.domain.library import ChunkDraft, NewPaper, Note, Paper, PaperSummary, Vector
from app.domain.search import Hit, Key, interleave

MIGRATIONS_DIR = Path(__file__).resolve().parents[3] / "migrations"

MIGRATION_LOCK = 7_340_211  # any fixed number; shared by every backend instance


def migrate(dsn: str) -> list[str]:
    with connect(dsn, autocommit=False) as conn:
        conn.execute("select pg_advisory_xact_lock(%s)", (MIGRATION_LOCK,))
        conn.execute(
            "create table if not exists schema_migrations "
            "(name text primary key, applied_at timestamptz not null default now())"
        )
        done = {r[0] for r in conn.execute("select name from schema_migrations")}
        applied = []
        for f in sorted(MIGRATIONS_DIR.glob("*.sql")):
            name = f.stem
            if name not in done:
                conn.execute(f.read_text(encoding="utf-8"))
                conn.execute("insert into schema_migrations(name) values (%s)", (name,))
                applied.append(name)
        conn.commit()
        return applied


def _vec(v: Vector) -> np.ndarray:
    return np.asarray(v, dtype=np.float32)


def _tsquery(q: str) -> str:
    # \w never contains the tsquery operators & | ! ( ) : * ', so the words are safe as-is
    return " | ".join(re.findall(r"\w+", q.lower())[:20])


class PostgresRepository:
    def __init__(self, dsn: str, min_size: int = 1, max_size: int = 8) -> None:
        migrate(dsn)  # the vector type must exist before register_vector runs
        self.pool = ConnectionPool(
            dsn, min_size=min_size, max_size=max_size, open=True,
            kwargs={"row_factory": dict_row}, configure=register_vector,
        )

    def close(self) -> None:
        self.pool.close()

    def _conn(self):
        return self.pool.connection()

    # papers and notes

    def has_arxiv(self, arxiv_id: str) -> bool:
        with self._conn() as c:
            return c.execute("select 1 from papers where arxiv_id = %s", (arxiv_id,)).fetchone() is not None

    def add_paper(self, paper: NewPaper, chunks: list[ChunkDraft]) -> int:
        with self._conn() as c, c.transaction():
            pid = c.execute(
                "insert into papers(title, authors, abstract, arxiv_id, pages) values (%s,%s,%s,%s,%s) returning id",
                (paper.title, paper.authors, paper.abstract, paper.arxiv_id, len(paper.pages)),
            ).fetchone()["id"]
            if chunks:
                with c.cursor() as cur:
                    cur.executemany(
                        "insert into chunks(paper_id, page, content, embedding) values (%s,%s,%s,%s)",
                        [(pid, ch.page, ch.content, None if ch.embedding is None else _vec(ch.embedding))
                         for ch in chunks],
                    )
            return pid

    def list_papers(self) -> list[PaperSummary]:
        with self._conn() as c:
            rows = c.execute(
                "select p.id, p.title, p.authors, p.arxiv_id, p.pages, p.added_at, "
                "(select count(*) from notes n where n.paper_id = p.id)::int as notes "
                "from papers p order by p.id desc"
            ).fetchall()
        return [PaperSummary(**r) for r in rows]

    def get_paper(self, paper_id: int) -> Paper | None:
        with self._conn() as c:
            p = c.execute(
                "select id, title, authors, arxiv_id, abstract, pages, added_at from papers where id = %s",
                (paper_id,),
            ).fetchone()
            if p is None:
                return None
            notes = c.execute(
                "select id, paper_id, page, body, created_at from notes where paper_id = %s order by id desc",
                (paper_id,),
            ).fetchall()
        return Paper(**p, notes=[Note(**n) for n in notes])

    def delete_paper(self, paper_id: int) -> bool:
        with self._conn() as c:
            return c.execute("delete from papers where id = %s", (paper_id,)).rowcount > 0

    def add_note(self, paper_id: int, page: int | None, body: str, embedding: Vector | None) -> Note | None:
        with self._conn() as c:
            r = c.execute(
                "insert into notes(paper_id, page, body, embedding) "
                "select %s, %s, %s, %s where exists (select 1 from papers where id = %s) "
                "returning id, paper_id, page, body, created_at",
                (paper_id, page, body, None if embedding is None else _vec(embedding), paper_id),
            ).fetchone()
        return Note(**r) if r else None

    def delete_note(self, note_id: int) -> bool:
        with self._conn() as c:
            return c.execute("delete from notes where id = %s", (note_id,)).rowcount > 0

    # search

    def keyword_search(self, query: str, limit: int) -> list[Key]:
        tq = _tsquery(query)
        if not tq:
            return []
        sql = (
            "select id from {t} where tsv @@ to_tsquery('simple', %s) "
            "order by ts_rank_cd(tsv, to_tsquery('simple', %s)) desc, id limit %s"
        )
        with self._conn() as c:
            chunks = [("chunk", r["id"]) for r in c.execute(sql.format(t="chunks"), (tq, tq, limit))]
            notes = [("note", r["id"]) for r in c.execute(sql.format(t="notes"), (tq, tq, limit))]
        return interleave(chunks, notes)

    def nearest(self, vector: Vector, limit: int) -> list[Key]:
        v = _vec(vector)
        with self._conn() as c:
            rows = c.execute(
                "select kind, id from ("
                " select 'chunk' as kind, id, embedding <=> %(v)s as d from chunks"
                "  where embedding is not null and vector_dims(embedding) = %(n)s"
                " union all"
                " select 'note', id, embedding <=> %(v)s from notes"
                "  where embedding is not null and vector_dims(embedding) = %(n)s"
                ") x order by d limit %(k)s",
                {"v": v, "n": len(v), "k": limit},
            ).fetchall()
        return [(r["kind"], r["id"]) for r in rows]

    def hits(self, keys: list[tuple[Key, float]]) -> list[Hit]:
        chunk_ids = [i for (k, i), _ in keys if k == "chunk"]
        note_ids = [i for (k, i), _ in keys if k == "note"]
        found: dict[Key, dict] = {}
        with self._conn() as c:
            if chunk_ids:
                for r in c.execute(
                    "select c.id, c.paper_id, c.page, c.content as text, p.title from chunks c "
                    "join papers p on p.id = c.paper_id where c.id = any(%s)", (chunk_ids,)
                ):
                    found[("chunk", r["id"])] = r
            if note_ids:
                for r in c.execute(
                    "select n.id, n.paper_id, n.page, n.body as text, p.title from notes n "
                    "join papers p on p.id = n.paper_id where n.id = any(%s)", (note_ids,)
                ):
                    found[("note", r["id"])] = r
        return [
            Hit(kind=key[0], id=key[1], paper_id=r["paper_id"], title=r["title"], page=r["page"],
                text=r["text"], score=score)
            for key, score in keys
            if (r := found.get(key))
        ]

    # reindex

    def missing_embeddings(self, limit: int) -> list[tuple[Key, str]]:
        with self._conn() as c:
            rows = c.execute(
                "select 'chunk' as kind, id, content as text from chunks where embedding is null "
                "union all select 'note', id, body from notes where embedding is null "
                "order by kind, id limit %s",
                (limit,),
            ).fetchall()
        return [((r["kind"], r["id"]), r["text"]) for r in rows]

    def set_embeddings(self, rows: list[tuple[Key, Vector]]) -> None:
        with self._conn() as c, c.transaction(), c.cursor() as cur:
            for table, kind in (("chunks", "chunk"), ("notes", "note")):
                part = [(_vec(v), i) for (k, i), v in rows if k == kind]
                if part:
                    cur.executemany(f"update {table} set embedding = %s where id = %s", part)

    # used by tests

    def truncate(self) -> None:
        with self._conn() as c:
            c.execute("truncate papers restart identity cascade")
