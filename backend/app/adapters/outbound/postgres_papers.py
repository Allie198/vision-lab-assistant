"""Papers, notes and search, always run as one person (see postgres.py)."""

from __future__ import annotations

import re

import numpy as np
from psycopg import errors as pg

from app.domain.accounts import GroupRef
from app.domain.errors import BadInput
from app.domain.library import ChunkDraft, NewPaper, Note, Paper, PaperSummary, Vector
from app.domain.search import Hit, Key, interleave

PAPER_COLS = (
    "p.id, p.title, p.authors, p.arxiv_id, p.pages, p.added_at, u.display_name as owner, p.visibility, "
    "coalesce(p.owner_id = app_uid(), false) as mine"
)
NOTE_COLS = (
    "n.id, n.paper_id, n.page, n.body, n.created_at, u.display_name as author, n.visibility, "
    "coalesce(n.author_id = app_uid(), false) as mine"
)


def _vec(v: Vector) -> np.ndarray:
    return np.asarray(v, dtype=np.float32)


def _tsquery(q: str) -> str:
    # \w never contains the tsquery operators & | ! ( ) : * ', so the words are safe as-is
    return " | ".join(re.findall(r"\w+", q.lower())[:20])


class PapersMixin:
    def has_arxiv(self, uid: int, arxiv_id: str) -> bool:
        with self._as(uid) as c:  # only papers uid can see; a private copy elsewhere is not revealed
            return c.execute("select 1 from papers where arxiv_id = %s", (arxiv_id,)).fetchone() is not None

    def add_paper(self, uid: int, paper: NewPaper, chunks: list[ChunkDraft], visibility: str,
                  group_ids: list[int]) -> int:
        try:
            with self._as(uid) as c:
                pid = c.execute(
                    "insert into papers(title, authors, abstract, arxiv_id, pages, owner_id, visibility) "
                    "values (%s,%s,%s,%s,%s,%s,%s) returning id",
                    (paper.title, paper.authors, paper.abstract, paper.arxiv_id, len(paper.pages), uid, visibility),
                ).fetchone()["id"]
                if chunks:
                    with c.cursor() as cur:
                        cur.executemany(
                            "insert into chunks(paper_id, page, content, embedding) values (%s,%s,%s,%s)",
                            [(pid, ch.page, ch.content, None if ch.embedding is None else _vec(ch.embedding))
                             for ch in chunks],
                        )
                self._post(c, uid, pid, group_ids)
                return pid
        except pg.UniqueViolation as e:  # the same arXiv paper added twice at once
            raise BadInput(f"arXiv {paper.arxiv_id} is already in the library") from e

    @staticmethod
    def _post(c, uid: int, paper_id: int, group_ids: list[int]) -> None:
        c.execute(
            "insert into paper_groups(paper_id, group_id, shared_by) "
            "select %s, g, %s from unnest(%s::bigint[]) g on conflict do nothing",
            (paper_id, uid, group_ids),
        )

    def list_papers(self, uid: int, group_id: int | None = None) -> list[PaperSummary]:
        where = ""
        if group_id is not None:
            where = "where exists (select 1 from paper_groups pg where pg.paper_id = p.id and pg.group_id = %(g)s) "
        with self._as(uid) as c:
            rows = c.execute(
                f"select {PAPER_COLS}, (select count(*) from notes n where n.paper_id = p.id)::int as notes "
                f"from papers p left join users u on u.id = p.owner_id {where}order by p.id desc",
                {"g": group_id},
            ).fetchall()
        return [PaperSummary(**r) for r in rows]

    def get_paper(self, uid: int, paper_id: int) -> Paper | None:
        with self._as(uid) as c:
            p = c.execute(
                f"select {PAPER_COLS}, p.abstract from papers p left join users u on u.id = p.owner_id "
                "where p.id = %s", (paper_id,),
            ).fetchone()
            if p is None:
                return None
            notes = c.execute(
                f"select {NOTE_COLS} from notes n left join users u on u.id = n.author_id "
                "where n.paper_id = %s order by n.id desc", (paper_id,),
            ).fetchall()
            groups = c.execute(
                "select g.id, g.name from paper_groups pg join groups g on g.id = pg.group_id "
                "where pg.paper_id = %s order by g.name", (paper_id,),
            ).fetchall()
        return Paper(**p, groups=[GroupRef(**g) for g in groups], notes=[Note(**n) for n in notes])

    def delete_paper(self, uid: int, paper_id: int) -> bool:
        with self._as(uid) as c:
            return c.execute("delete from papers where id = %s", (paper_id,)).rowcount > 0

    def set_sharing(self, uid: int, paper_id: int, visibility: str, group_ids: list[int]) -> bool:
        with self._as(uid) as c:
            if c.execute("update papers set visibility = %s where id = %s", (visibility, paper_id)).rowcount == 0:
                return False
            c.execute("delete from paper_groups where paper_id = %s and group_id <> all(%s::bigint[])",
                      (paper_id, group_ids))
            self._post(c, uid, paper_id, group_ids)
            return True

    def add_note(self, uid: int, paper_id: int, page: int | None, body: str, visibility: str,
                 embedding: Vector | None) -> Note | None:
        try:
            with self._as(uid) as c:
                r = c.execute(
                    "with n as (insert into notes(paper_id, page, body, embedding, author_id, visibility) "
                    "  values (%s, %s, %s, %s, %s, %s) returning *) "
                    f"select {NOTE_COLS} from n left join users u on u.id = n.author_id",
                    (paper_id, page, body, None if embedding is None else _vec(embedding), uid, visibility),
                ).fetchone()
        except (pg.InsufficientPrivilege, pg.ForeignKeyViolation):  # a paper uid cannot see, or none at all
            return None
        return Note(**r)

    def delete_note(self, uid: int, note_id: int) -> bool:
        with self._as(uid) as c:
            return c.execute("delete from notes where id = %s", (note_id,)).rowcount > 0

    def visible_ids(self, uid: int) -> list[int]:
        with self._as(uid) as c:
            return [r["id"] for r in c.execute("select id from papers")]

    def best_chunks(self, uid: int, paper_ids: list[int], vector: Vector | None, query: str) -> list[Hit]:
        cols = "select distinct on (c.paper_id) c.id, c.paper_id, c.page, c.content as text, p.title"
        base = "from chunks c join papers p on p.id = c.paper_id where c.paper_id = any(%(ids)s)"
        with self._as(uid) as c:
            rows = []
            if vector is not None:
                v = _vec(vector)
                rows = c.execute(
                    f"{cols}, 1 - (c.embedding <=> %(v)s) as score {base} and c.embedding is not null "
                    "and vector_dims(c.embedding) = %(n)s order by c.paper_id, c.embedding <=> %(v)s",
                    {"ids": paper_ids, "v": v, "n": len(v)},
                ).fetchall()
            missing = [i for i in paper_ids if i not in {r["paper_id"] for r in rows}]
            if missing:  # no vectors: the chunk with most of the question's words, else the first one
                tq = _tsquery(query) or "x"
                rows += c.execute(
                    f"{cols}, ts_rank_cd(c.tsv, to_tsquery('simple', %(tq)s)) as score {base} "
                    "order by c.paper_id, ts_rank_cd(c.tsv, to_tsquery('simple', %(tq)s)) desc, c.page, c.id",
                    {"ids": missing, "tq": tq},
                ).fetchall()
        return [Hit(kind="chunk", id=r["id"], paper_id=r["paper_id"], title=r["title"], page=r["page"],
                    text=r["text"], score=round(float(r["score"]), 5)) for r in rows]

    # search

    def keyword_search(self, uid: int, query: str, limit: int) -> list[Key]:
        tq = _tsquery(query)
        if not tq:
            return []
        sql = (
            "select id from {t} where tsv @@ to_tsquery('simple', %s) "
            "order by ts_rank_cd(tsv, to_tsquery('simple', %s)) desc, id limit %s"
        )
        with self._as(uid) as c:
            chunks = [("chunk", r["id"]) for r in c.execute(sql.format(t="chunks"), (tq, tq, limit))]
            notes = [("note", r["id"]) for r in c.execute(sql.format(t="notes"), (tq, tq, limit))]
        return interleave(chunks, notes)

    def nearest(self, uid: int, vector: Vector, limit: int) -> list[Key]:
        v = _vec(vector)
        with self._as(uid) as c:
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

    def hits(self, uid: int, keys: list[tuple[Key, float]]) -> list[Hit]:
        chunk_ids = [i for (k, i), _ in keys if k == "chunk"]
        note_ids = [i for (k, i), _ in keys if k == "note"]
        found: dict[Key, dict] = {}
        with self._as(uid) as c:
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

    # reindex: background work, not tied to a person

    def missing_embeddings(self, limit: int) -> list[tuple[Key, str]]:
        with self._system() as c:
            rows = c.execute(
                "select 'chunk' as kind, id, content as text from chunks where embedding is null "
                "union all select 'note', id, body from notes where embedding is null "
                "order by kind, id limit %s",
                (limit,),
            ).fetchall()
        return [((r["kind"], r["id"]), r["text"]) for r in rows]

    def set_embeddings(self, rows: list[tuple[Key, Vector]]) -> None:
        with self._system() as c, c.transaction(), c.cursor() as cur:
            for table, kind in (("chunks", "chunk"), ("notes", "note")):
                part = [(_vec(v), i) for (k, i), v in rows if k == kind]
                if part:
                    cur.executemany(f"update {table} set embedding = %s where id = %s", part)
