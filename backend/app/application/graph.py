"""Use cases for the paper graph: keep it in step with the library, and find a paper's related papers."""

from __future__ import annotations

import logging

from app.domain import graph as G
from app.domain.errors import Forbidden, NotFound
from app.ports import GraphRepository, PaperRepository

log = logging.getLogger(__name__)


class GraphService:
    def __init__(self, repo: PaperRepository, graph: GraphRepository) -> None:
        self.repo, self.graph = repo, graph

    def index(self, paper_id: int, authors: str) -> None:
        """Never fails the caller: a paper is added even if the graph cannot be updated (rebuild fixes it)."""
        try:
            self.graph.index_paper(paper_id, [G.author_key(n) for n in G.author_names(authors)])
        except Exception:  # noqa: BLE001
            log.exception("graph: could not index paper %s", paper_id)

    def remove(self, paper_id: int) -> None:
        try:
            self.graph.remove_paper(paper_id)
        except Exception:  # noqa: BLE001
            log.exception("graph: could not remove paper %s", paper_id)

    def refresh_all(self) -> int:
        """Twice over: on the first pass a paper's nearest ones may not have their own vector yet."""
        papers = self.graph.all_papers()
        for _ in range(2):
            for pid, authors in papers:
                self.graph.index_paper(pid, [G.author_key(n) for n in G.author_names(authors)])
        return len(papers)

    def rebuild(self, is_admin: bool) -> int:
        if not is_admin:
            raise Forbidden("only an admin can rebuild the graph")
        return self.refresh_all()

    def related(self, uid: int, paper_id: int) -> list[G.RelatedPaper]:
        paper = self.repo.get_paper(uid, paper_id)
        if paper is None:
            raise NotFound("paper not found")
        visible = self.repo.visible_ids(uid)
        ranked = G.rank(self.graph.links(paper_id, visible))
        by_id = {p.id: p for p in self.repo.list_papers(uid)}  # read back under RLS: only what uid may see
        mine = {G.author_key(n) for n in G.author_names(paper.authors)}
        out = []
        for pid, reason, _ in ranked:
            p = by_id.get(pid)
            if p is None:
                continue
            shared = [n for n in G.author_names(p.authors) if G.author_key(n) in mine]
            out.append(G.RelatedPaper(id=p.id, title=p.title, owner=p.owner, reason=reason, shared_authors=shared))
        return out
