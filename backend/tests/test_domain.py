"""Pure domain rules: no database, no HTTP."""

from __future__ import annotations

import pytest

from app.domain import library as L
from app.domain import search as S
from app.domain.errors import BadInput


def test_split_text_overlaps_and_covers_everything():
    text = "x" * (L.CHUNK * 2)
    parts = L.split_text(text)
    assert len(parts) == 3 and all(len(p) <= L.CHUNK for p in parts)
    assert L.split_text("   ") == []


def test_chunk_pages_numbers_pages_from_one():
    assert L.chunk_pages(["a", "", "b"]) == [(1, "a"), (3, "b")]


@pytest.mark.parametrize("raw,ok", [
    ("2401.01234", "2401.01234"), ("arXiv:2401.01234v2", "2401.01234v2"),
    ("https://arxiv.org/abs/2401.01234", "2401.01234"), ("hep-th/9901001", "hep-th/9901001"),
])
def test_arxiv_ids_accepted(raw, ok):
    assert L.normalize_arxiv_id(raw) == ok


@pytest.mark.parametrize("raw", ["../../etc", "2401", "2401.01234; rm"])
def test_arxiv_ids_rejected(raw):
    with pytest.raises(BadInput):
        L.normalize_arxiv_id(raw)


def test_arxiv_base_drops_version():
    assert L.arxiv_base("2401.01234v3") == "2401.01234"


def test_clean_note_rules():
    assert L.clean_note("  hi ") == "hi"
    with pytest.raises(BadInput):
        L.clean_note("   ")
    with pytest.raises(BadInput):
        L.clean_note("x" * (L.MAX_NOTE + 1))


def test_check_pdf():
    with pytest.raises(BadInput):
        L.check_pdf(b"hello")
    L.check_pdf(b"%PDF-1.4")


def test_rrf_prefers_items_in_both_rankings():
    both, only_kw, only_sem = ("chunk", 1), ("chunk", 2), ("note", 3)
    fused = S.rrf([[only_kw, both], [only_sem, both]], k=3)
    assert fused[0][0] == both


def test_interleave_alternates():
    assert S.interleave([("chunk", 1), ("chunk", 2)], [("note", 9)]) == [("chunk", 1), ("note", 9), ("chunk", 2)]
