"""Use cases for finding things: hybrid search and question answering with citations."""

from __future__ import annotations

from app.domain import search as S
from app.domain.errors import ModelUnavailable
from app.ports import ChatModel, Embedder, PaperRepository


class SearchService:
    def __init__(self, repo: PaperRepository, embedder: Embedder) -> None:
        self.repo, self.embedder = repo, embedder

    def search(self, uid: int, q: str, k: int = 8) -> list[S.Hit]:
        q = q.strip()[:500]
        if not q:
            return []
        rankings = [self.repo.keyword_search(uid, q, S.POOL)]
        try:
            [qv] = self.embedder.embed([q])
            rankings.append(self.repo.nearest(uid, qv, S.POOL))
        except ModelUnavailable:
            pass  # keyword results alone are still useful
        return self.repo.hits(uid, S.rrf(rankings, max(1, min(k, 50))))


class AskService:
    def __init__(self, search: SearchService, chat: ChatModel) -> None:
        self.search_service, self.chat = search, chat

    def ask(self, uid: int, question: str, k: int = 6) -> S.Answer:
        sources = self.search_service.search(uid, question, k=k)
        if not sources:
            return S.Answer(None, [], "no_sources")
        try:
            text = self.chat.chat(S.ASK_SYSTEM, f"Sources:\n{S.build_context(sources)}\n\nQuestion: {question}")
        except ModelUnavailable:
            return S.Answer(None, sources, "model_unavailable")
        return S.Answer(text, sources, None)
