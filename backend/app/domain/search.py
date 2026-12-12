"""Search results and how keyword and semantic rankings are combined."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

RRF_K = 60
POOL = 50
GRAPH_SEEDS = 3   # papers of the best search hits the graph starts from
GRAPH_EXTRA = 3   # at most this many sources added from related papers

Kind = Literal["chunk", "note"]
Key = tuple[Kind, int]


@dataclass(frozen=True)
class Hit:
    kind: Kind
    id: int
    paper_id: int
    title: str
    page: int | None
    text: str
    score: float
    via: Literal["search", "graph"] = "search"
    why: str | None = None  # for a graph source: how it is linked ("author", "similar", "neighbour")


def interleave(a: list[Key], b: list[Key]) -> list[Key]:
    """Merges chunk and note rankings so notes are not always placed after every chunk."""
    out: list[Key] = []
    for i in range(max(len(a), len(b))):
        if i < len(a):
            out.append(a[i])
        if i < len(b):
            out.append(b[i])
    return out


def rrf(rankings: list[list[Key]], k: int) -> list[tuple[Key, float]]:
    """Reciprocal rank fusion: items ranked high in any list rise; needs no score calibration."""
    scores: dict[Key, float] = {}
    for ranking in rankings:
        for rank, key in enumerate(ranking):
            scores[key] = scores.get(key, 0.0) + 1.0 / (RRF_K + rank + 1)
    best = sorted(scores, key=lambda key: -scores[key])[:k]
    return [(key, round(scores[key], 5)) for key in best]


@dataclass(frozen=True)
class Answer:
    answer: str | None
    sources: list[Hit]
    fallback: Literal["no_sources", "model_unavailable"] | None


ASK_SYSTEM = (
    "You answer questions about a research lab's paper library. Use only the numbered sources. "
    "Cite every claim with its source number like [1] or [2][3]. If the sources do not contain "
    "the answer, say so plainly. Answer in the language of the question."
)


def build_context(sources: list[Hit]) -> str:
    return "\n\n".join(
        f"[{i + 1}] {s.title} (p. {s.page or '-'}, {s.kind}{', a related paper' if s.via == 'graph' else ''}): {s.text}"
        for i, s in enumerate(sources)
    )
