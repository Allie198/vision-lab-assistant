"""Test fakes for the outer ports, and a real PostgreSQL for the repository.

Repository and API tests need TEST_DATABASE_URL (see README); without it they are skipped,
the domain and architecture tests still run.
"""

from __future__ import annotations

import hashlib
import os
import re
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

from app.adapters.outbound.documents import PypdfReader
from app.config import Settings
from app.domain.errors import BadInput, ModelUnavailable
from app.domain.library import NewPaper
from app.domain.monitoring import Gpu, Machine, Sample
from app.main import Adapters, create_app

TEST_DB = os.environ.get("TEST_DATABASE_URL")


class FakeModel:
    """Bag-of-words hashing embeddings; deterministic and offline."""

    def __init__(self) -> None:
        self.up = True
        self.chats: list[str] = []

    def embed(self, texts):
        if not self.up:
            raise ModelUnavailable("down")
        out = []
        for t in texts:
            v = np.zeros(64, dtype=np.float32)
            for w in re.findall(r"\w+", t.lower()):
                v[int(hashlib.md5(w.encode()).hexdigest(), 16) % 64] += 1
            out.append((v / (np.linalg.norm(v) or 1.0)).tolist())
        return out

    def chat(self, system, user):
        if not self.up:
            raise ModelUnavailable("down")
        self.chats.append(user)
        return "Answer from sources [1]."


class FakeArxiv:
    def fetch(self, arxiv_id):
        if arxiv_id.startswith("0000"):
            raise BadInput("arXiv paper not found")
        return NewPaper(title="Arxiv paper", authors="A. Author", abstract="abs", pages=[]), make_pdf(["arxiv body"])


class FakeProber:
    def probe(self, m: Machine) -> Sample:
        if m.name == "dead":
            return Sample(at=FakeClock.t, error="timeout")
        return Sample(at=FakeClock.t, gpus=[
            Gpu(0, "A100", 0, 10, 81920, 30),
            Gpu(1, "A100", 97, 70000, 81920, 70),
        ])


class FakeClock:
    t = 1_000_000.0

    def now(self) -> float:
        return FakeClock.t


def make_pdf(pages: list[str]) -> bytes:
    """A tiny valid PDF with one text line per page (Helvetica)."""
    objs: list[bytes] = []
    n = len(pages)
    kids = " ".join(f"{3 + 2 * i} 0 R" for i in range(n))
    objs.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    objs.append(f"<< /Type /Pages /Kids [{kids}] /Count {n} >>".encode())
    font_id = 3 + 2 * n
    for i, text in enumerate(pages):
        content = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode()
        objs.append(
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents {4 + 2 * i} 0 R "
            f"/Resources << /Font << /F1 {font_id} 0 R >> >> >>".encode()
        )
        objs.append(b"<< /Length %d >>\nstream\n" % len(content) + content + b"\nendstream")
    objs.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for i, o in enumerate(objs):
        offsets.append(len(out))
        out += f"{i + 1} 0 obj\n".encode() + o + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
    for off in offsets:
        out += f"{off:010d} 00000 n \n".encode()
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF".encode()
    return bytes(out)


@pytest.fixture(scope="session")
def repo():
    if not TEST_DB:
        pytest.skip("TEST_DATABASE_URL not set")
    from app.adapters.outbound.postgres import PostgresRepository

    r = PostgresRepository(TEST_DB)
    yield r
    r.close()


@pytest.fixture
def model():
    return FakeModel()


@pytest.fixture
def client(tmp_path: Path, repo, model):
    repo.truncate()
    machines = tmp_path / "machines.toml"
    machines.write_text('[[machine]]\nname="gpu1"\nhost="u@gpu1"\n[[machine]]\nname="dead"\nhost="u@dead"\n')
    s = Settings(TEST_DB, "http://x", "chat", "embed", machines, 30, [])
    a = Adapters(repo=repo, embedder=model, chat=model, pdf=PypdfReader(), arxiv=FakeArxiv(),
                 prober=FakeProber(), clock=FakeClock())
    app = create_app(s, a, poll=False)
    with TestClient(app) as c:
        yield c
