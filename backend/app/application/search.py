"""Use cases for finding things: hybrid search and question answering with citations."""

from __future__ import annotations

from app.application.graph import GraphService
from app.domain import search as S
from app.domain.errors import ModelUnavailable
from app.domain.library import Vector
from app.ports import ChatModel, Embedder, PaperRepository


class SearchService:
    def __init__(self, repo: PaperRepository, embedder: Embedder) -> None:
        self.repo, self.embedder = repo, embedder

    def search(self, uid: int, q: str, k: int = 8) -> list[S.Hit]:
        return self.run(uid, q, k)[0]

    def run(self, uid: int, q: str, k: int = 8) -> tuple[list[S.Hit], Vector | None]:
        """Hits and the question's vector (None when the model is down), so the vector is made only once."""
        q = q.strip()[:500]
        if not q:
            return [], None
        rankings = [self.repo.keyword_search(uid, q, S.POOL)]
        qv = None
        try:
            [qv] = self.embedder.embed([q])
            rankings.append(self.repo.nearest(uid, qv, S.POOL))
        except ModelUnavailable:
            pass  # keyword results alone are still useful
        return self.repo.hits(uid, S.rrf(rankings, max(1, min(k, 50)))), qv


class AskService:
    """Plain RAG, plus (when use_graph) sources from papers the graph links to the best hits: GraphRAG step 1."""

    def __init__(self, search: SearchService, chat: ChatModel, graph: GraphService | None = None,
                 use_graph: bool = True) -> None:
        self.search_service, self.chat, self.graph, self.use_graph = search, chat, graph, use_graph

    def ask(self, uid: int, question: str, k: int = 6) -> S.Answer:
        sources, qv = self.search_service.run(uid, question, k=k)
        if sources and self.graph is not None and self.use_graph:
            sources = sources + self.graph.expand(uid, sources, qv, question)
        if not sources:
            return S.Answer(None, [], "no_sources")
        try:
            text = self.chat.chat(S.ASK_SYSTEM, f"Sources:\n{S.build_context(sources)}\n\nQuestion: {question}")
        except ModelUnavailable:
            return S.Answer(None, sources, "model_unavailable")
        return S.Answer(text, sources, None)
