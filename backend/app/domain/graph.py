"""Related papers: the graph's rules, kept apart from how it is stored."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from typing import Literal

NEIGHBOURS = 5   # SIMILAR edges kept per paper
RELATED = 8      # shown on a paper's page
Reason = Literal["author", "similar", "neighbour"]


@dataclass(frozen=True)
class RelatedPaper:
    id: int
    title: str
    owner: str | None
    reason: Reason
    shared_authors: list[str] = field(default_factory=list)


@dataclass
class Links:
    """What the graph found around one paper, by paper id."""

    similar: dict[int, float] = field(default_factory=dict)     # direct SIMILAR edge -> its weight
    authors: dict[int, int] = field(default_factory=dict)       # shared author count
    neighbour: dict[int, float] = field(default_factory=dict)   # via one similar paper -> product of weights


def author_names(authors: str) -> list[str]:
    """'A. Smith, B. Jones and C. Wu' -> the three names. Empty for an empty field."""
    parts = re.split(r",|;|\band\b|&", authors)
    return [p.strip() for p in parts if len(p.strip()) > 1]


def author_key(name: str) -> str:
    """The graph stores this, not the name: case and spacing do not matter, and no name is in the graph."""
    norm = re.sub(r"\s+", " ", name.strip().lower())
    return hashlib.sha256(norm.encode()).hexdigest()[:32]


def rank(links: Links, limit: int = RELATED) -> list[tuple[int, Reason, float]]:
    """A shared author counts most, then a direct similarity, then similarity through one other paper."""
    best: dict[int, tuple[float, Reason]] = {}

    def offer(pid: int, score: float, reason: Reason) -> None:
        if pid not in best or score > best[pid][0]:
            best[pid] = (score, reason)

    for pid, n in links.authors.items():
        offer(pid, 2.0 + n, "author")
    for pid, w in links.similar.items():
        offer(pid, w, "similar")
    for pid, w in links.neighbour.items():
        offer(pid, 0.5 * w, "neighbour")
    order = sorted(best.items(), key=lambda kv: (-kv[1][0], kv[0]))[:limit]
    return [(pid, reason, round(score, 4)) for pid, (score, reason) in order]
