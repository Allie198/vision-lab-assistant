"""PdfReader with pypdf, and ArxivSource over the public arXiv API."""

from __future__ import annotations

import io
import xml.etree.ElementTree as ET

import httpx
from pypdf import PdfReader as _Pypdf

from app.domain.errors import BadInput, SourceUnavailable
from app.domain.library import NewPaper

ATOM = "{http://www.w3.org/2005/Atom}"


class PypdfReader:
    def pages(self, data: bytes) -> list[str]:
        try:
            return [(p.extract_text() or "").strip() for p in _Pypdf(io.BytesIO(data)).pages]
        except Exception as e:  # pypdf raises many types on broken files
            raise BadInput(f"could not read PDF: {e}") from e


class ArxivApi:
    def __init__(self, client: httpx.Client | None = None) -> None:
        self.http = client or httpx.Client(timeout=60, headers={"User-Agent": "vision-lab-assistant"})

    def fetch(self, arxiv_id: str) -> tuple[NewPaper, bytes]:
        try:
            r = self.http.get("https://export.arxiv.org/api/query", params={"id_list": arxiv_id})
            r.raise_for_status()
            entry = ET.fromstring(r.text).find(f"{ATOM}entry")
            if entry is None or entry.find(f"{ATOM}title") is None:
                raise BadInput("arXiv paper not found")
            pdf = self.http.get(f"https://arxiv.org/pdf/{arxiv_id}", follow_redirects=True)
            pdf.raise_for_status()
        except httpx.HTTPError as e:
            raise SourceUnavailable(f"arXiv unreachable: {e}") from e
        meta = NewPaper(
            title=" ".join((entry.findtext(f"{ATOM}title") or "").split()),
            abstract=" ".join((entry.findtext(f"{ATOM}summary") or "").split()),
            authors=", ".join(a.findtext(f"{ATOM}name") or "" for a in entry.findall(f"{ATOM}author")),
            pages=[],
        )
        return meta, pdf.content
