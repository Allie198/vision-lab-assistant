"""Use cases for the paper library: add papers and notes, delete them, fill missing embeddings."""

from __future__ import annotations

from app.domain import library as L
from app.domain.errors import BadInput, ModelUnavailable, NotFound
from app.ports import ArxivSource, Embedder, PaperRepository, PdfReader


class LibraryService:
    def __init__(self, repo: PaperRepository, embedder: Embedder, pdf: PdfReader, arxiv: ArxivSource) -> None:
        self.repo, self.embedder, self.pdf, self.arxiv = repo, embedder, pdf, arxiv

    def _embed_or_none(self, texts: list[str]) -> list[L.Vector | None]:
        if not texts:
            return []
        try:
            return list(self.embedder.embed(texts))
        except ModelUnavailable:
            return [None] * len(texts)  # keyword search still works; reindex fills these later

    def _store(self, paper: L.NewPaper) -> L.AddedPaper:
        paper = L.clean_paper(paper)
        rows = L.chunk_pages(paper.pages)
        vectors = self._embed_or_none([c for _, c in rows])
        chunks = [L.ChunkDraft(p, c, v) for (p, c), v in zip(rows, vectors)]
        pid = self.repo.add_paper(paper, chunks)
        return L.AddedPaper(
            id=pid, title=paper.title, pages=len(paper.pages), chunks=len(chunks),
            embedded=sum(v is not None for v in vectors), no_text=not chunks,
        )

    def add_pdf(self, data: bytes, title: str, authors: str = "") -> L.AddedPaper:
        L.check_pdf(data)
        return self._store(L.NewPaper(title=title, authors=authors, pages=self.pdf.pages(data)))

    def add_arxiv(self, raw_id: str) -> L.AddedPaper:
        arxiv_id = L.normalize_arxiv_id(raw_id)
        base = L.arxiv_base(arxiv_id)
        if self.repo.has_arxiv(base):
            raise BadInput(f"arXiv {base} is already in the library")
        meta, pdf = self.arxiv.fetch(arxiv_id)
        L.check_pdf(pdf)
        return self._store(L.NewPaper(
            title=meta.title, authors=meta.authors, abstract=meta.abstract, arxiv_id=base, pages=self.pdf.pages(pdf),
        ))

    def list_papers(self) -> list[L.PaperSummary]:
        return self.repo.list_papers()

    def get_paper(self, paper_id: int) -> L.Paper:
        p = self.repo.get_paper(paper_id)
        if p is None:
            raise NotFound("paper not found")
        return p

    def delete_paper(self, paper_id: int) -> None:
        if not self.repo.delete_paper(paper_id):
            raise NotFound("paper not found")

    def add_note(self, paper_id: int, body: str, page: int | None) -> L.Note:
        body = L.clean_note(body)
        [vec] = self._embed_or_none([body])
        note = self.repo.add_note(paper_id, page, body, vec)
        if note is None:
            raise NotFound("paper not found")
        return note

    def delete_note(self, note_id: int) -> None:
        if not self.repo.delete_note(note_id):
            raise NotFound("note not found")

    def reindex(self, batch: int = 64) -> int:
        """Embeds chunks and notes stored while the model was down. Raises ModelUnavailable."""
        done = 0
        while rows := self.repo.missing_embeddings(batch):
            vecs = self.embedder.embed([text for _, text in rows])
            self.repo.set_embeddings([(key, v) for (key, _), v in zip(rows, vecs)])
            done += len(rows)
        return done
