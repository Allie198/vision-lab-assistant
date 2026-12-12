"""Use cases for the paper library: add papers and notes, delete them, fill missing embeddings."""

from __future__ import annotations

from dataclasses import dataclass, field

from app.application.graph import GraphService
from app.application.groups import GroupService
from app.domain import library as L
from app.domain.accounts import check_sharing
from app.domain.errors import BadInput, Forbidden, ModelUnavailable, NotFound
from app.ports import ArxivSource, Embedder, PaperRepository, PdfReader


@dataclass(frozen=True)
class Sharing:
    visibility: str = "lab"
    group_ids: list[int] = field(default_factory=list)


class LibraryService:
    def __init__(self, repo: PaperRepository, embedder: Embedder, pdf: PdfReader, arxiv: ArxivSource,
                 groups: GroupService, graph: GraphService) -> None:
        self.repo, self.embedder, self.pdf, self.arxiv, self.groups = repo, embedder, pdf, arxiv, groups
        self.graph = graph

    def _check(self, uid: int, sharing: Sharing) -> None:
        check_sharing(sharing.visibility, sharing.group_ids)
        self.groups.check_postable(uid, sharing.group_ids)

    def _embed_or_none(self, texts: list[str]) -> list[L.Vector | None]:
        if not texts:
            return []
        try:
            return list(self.embedder.embed(texts))
        except ModelUnavailable:
            return [None] * len(texts)  # keyword search still works; reindex fills these later

    def _store(self, uid: int, paper: L.NewPaper, sharing: Sharing) -> L.AddedPaper:
        paper = L.clean_paper(paper)
        rows = L.chunk_pages(paper.pages)
        vectors = self._embed_or_none([c for _, c in rows])
        chunks = [L.ChunkDraft(p, c, v) for (p, c), v in zip(rows, vectors)]
        pid = self.repo.add_paper(uid, paper, chunks, sharing.visibility, sorted(set(sharing.group_ids)))
        self.graph.index(pid, paper.authors)
        return L.AddedPaper(
            id=pid, title=paper.title, pages=len(paper.pages), chunks=len(chunks),
            embedded=sum(v is not None for v in vectors), no_text=not chunks,
        )

    def add_pdf(self, uid: int, data: bytes, title: str, authors: str = "",
                sharing: Sharing = Sharing()) -> L.AddedPaper:
        self._check(uid, sharing)
        L.check_pdf(data)
        return self._store(uid, L.NewPaper(title=title, authors=authors, pages=self.pdf.pages(data)), sharing)

    def add_arxiv(self, uid: int, raw_id: str, sharing: Sharing = Sharing()) -> L.AddedPaper:
        self._check(uid, sharing)
        arxiv_id = L.normalize_arxiv_id(raw_id)
        base = L.arxiv_base(arxiv_id)
        if self.repo.has_arxiv(uid, base):
            raise BadInput(f"arXiv {base} is already in the library")
        meta, pdf = self.arxiv.fetch(arxiv_id)
        L.check_pdf(pdf)
        return self._store(uid, L.NewPaper(
            title=meta.title, authors=meta.authors, abstract=meta.abstract, arxiv_id=base, pages=self.pdf.pages(pdf),
        ), sharing)

    def list_papers(self, uid: int, group_id: int | None = None) -> list[L.PaperSummary]:
        return self.repo.list_papers(uid, group_id)

    def get_paper(self, uid: int, paper_id: int) -> L.Paper:
        p = self.repo.get_paper(uid, paper_id)
        if p is None:  # also when it exists but uid may not see it
            raise NotFound("paper not found")
        return p

    def delete_paper(self, uid: int, paper_id: int) -> None:
        if not self.get_paper(uid, paper_id).mine:
            raise Forbidden("only the person who added a paper can delete it")
        self.repo.delete_paper(uid, paper_id)
        self.graph.remove(paper_id)

    def share(self, uid: int, paper_id: int, sharing: Sharing) -> L.Paper:
        if not self.get_paper(uid, paper_id).mine:
            raise Forbidden("only the person who added a paper can change who sees it")
        self._check(uid, sharing)
        self.repo.set_sharing(uid, paper_id, sharing.visibility, sorted(set(sharing.group_ids)))
        return self.get_paper(uid, paper_id)

    def add_note(self, uid: int, paper_id: int, body: str, page: int | None, visibility: str = "shared") -> L.Note:
        if visibility not in ("private", "shared"):
            raise BadInput("unknown visibility")
        body = L.clean_note(body)
        self.get_paper(uid, paper_id)
        [vec] = self._embed_or_none([body])
        note = self.repo.add_note(uid, paper_id, page, body, visibility, vec)
        if note is None:
            raise NotFound("paper not found")
        return note

    def delete_note(self, uid: int, note_id: int) -> None:
        """The note's author, or the owner of its paper."""
        if not self.repo.delete_note(uid, note_id):
            raise NotFound("note not found")

    def reindex(self, batch: int = 64) -> int:
        """Embeds chunks and notes stored while the model was down. Raises ModelUnavailable."""
        done = 0
        while rows := self.repo.missing_embeddings(batch):
            vecs = self.embedder.embed([text for _, text in rows])
            if len(vecs) != len(rows):  # otherwise the same rows come back forever
                raise ModelUnavailable("the embedding model returned the wrong number of vectors")
            self.repo.set_embeddings([(key, v) for (key, _), v in zip(rows, vecs)])
            done += len(rows)
        if done:  # papers that had no vector now have one: their SIMILAR edges can be made
            self.graph.refresh_all()
        return done
