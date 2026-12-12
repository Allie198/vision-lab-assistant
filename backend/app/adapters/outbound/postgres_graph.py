"""GraphRepository on Apache AGE, in the same PostgreSQL as everything else.

AGE takes no bound parameters inside a Cypher text here, so a query is built from values that cannot carry anything
else: integers (paper ids, made with int()), floats (round()) and hex author keys (checked by HEX). Graph work runs
outside any person's view; reads are limited by the `visible` id list the caller made under row-level security.
"""

from __future__ import annotations

import json
import re

from app.domain.graph import NEIGHBOURS, Links

GRAPH = "lab_graph"
HEX = re.compile(r"[0-9a-f]{1,64}")


def _ids(ids: list[int]) -> str:
    return "[" + ", ".join(str(int(i)) for i in ids) + "]"


class GraphMixin:
    def _cypher(self, c, query: str, columns: tuple[str, ...] = ("x",)) -> list[tuple]:
        assert "$$" not in query
        cols = ", ".join(f"{name} ag_catalog.agtype" for name in columns)
        rows = c.execute(f"select * from ag_catalog.cypher('{GRAPH}', $$ {query} $$) as ({cols})").fetchall()
        return [tuple(json.loads(str(r[name])) for name in columns) for r in rows]

    def _graph(self):
        """A system connection with AGE's catalog on the search path (its functions need it)."""
        conn = self._system()
        return _GraphConn(conn)

    def index_paper(self, paper_id: int, author_keys: list[str]) -> None:
        pid = int(paper_id)
        keys = [k for k in author_keys if HEX.fullmatch(k)]
        with self._graph() as c:
            # the paper's own vector: the mean of its chunks', so papers can be compared with each other
            c.execute("update papers set embedding = (select avg(embedding) from chunks "
                      "where paper_id = %s and embedding is not null) where id = %s", (pid, pid))
            near = c.execute(
                "select q.id, 1 - (q.embedding <=> p.embedding) as w from papers p join papers q on q.id <> p.id "
                "where p.id = %s and p.embedding is not null and q.embedding is not null "
                "and vector_dims(q.embedding) = vector_dims(p.embedding) "
                "order by q.embedding <=> p.embedding limit %s", (pid, NEIGHBOURS),
            ).fetchall()
            self._cypher(c, f"MERGE (p:Paper {{pid: {pid}}})")
            self._cypher(c, f"MATCH (p:Paper {{pid: {pid}}})<-[r:WROTE]-() DELETE r")
            self._cypher(c, f"MATCH (p:Paper {{pid: {pid}}})-[r:SIMILAR]->() DELETE r")
            for k in keys:
                self._cypher(c, f"MATCH (p:Paper {{pid: {pid}}}) MERGE (a:Author {{key: '{k}'}}) MERGE (a)-[:WROTE]->(p)")
            for r in near:
                q, w = int(r["id"]), round(float(r["w"]), 4)
                self._cypher(c, f"MATCH (p:Paper {{pid: {pid}}}) MERGE (q:Paper {{pid: {q}}}) "
                                f"CREATE (p)-[:SIMILAR {{w: {w}}}]->(q)")

    def remove_paper(self, paper_id: int) -> None:
        with self._graph() as c:
            self._cypher(c, f"MATCH (p:Paper {{pid: {int(paper_id)}}}) DETACH DELETE p")

    def links(self, paper_id: int, visible: list[int]) -> Links:
        pid, seen = int(paper_id), _ids(visible)
        out = Links()
        with self._graph() as c:
            for q, w in self._cypher(
                c, f"MATCH (p:Paper {{pid: {pid}}})-[r:SIMILAR]-(q:Paper) WHERE q.pid IN {seen} RETURN q.pid, max(r.w)",
                ("pid", "w"),
            ):
                out.similar[int(q)] = float(w)
            for q, n in self._cypher(
                c, f"MATCH (p:Paper {{pid: {pid}}})<-[:WROTE]-(a:Author)-[:WROTE]->(q:Paper) "
                   f"WHERE q.pid IN {seen} AND q.pid <> {pid} RETURN q.pid, count(DISTINCT a)", ("pid", "n"),
            ):
                out.authors[int(q)] = int(n)
            for q, w in self._cypher(
                c, f"MATCH (p:Paper {{pid: {pid}}})-[r1:SIMILAR]-(m:Paper)-[r2:SIMILAR]-(q:Paper) "
                   f"WHERE m.pid IN {seen} AND q.pid IN {seen} AND q.pid <> {pid} RETURN q.pid, max(r1.w * r2.w)",
                ("pid", "w"),
            ):
                out.neighbour[int(q)] = float(w)
        return out

    def all_papers(self) -> list[tuple[int, str]]:
        with self._system() as c:
            return [(r["id"], r["authors"]) for r in c.execute("select id, authors from papers order by id")]


class _GraphConn:
    def __init__(self, cm) -> None:
        self.cm = cm

    def __enter__(self):
        c = self.cm.__enter__()
        c.execute("set local search_path = ag_catalog, public")
        return c

    def __exit__(self, *exc):
        return self.cm.__exit__(*exc)
