from __future__ import annotations

import hashlib
import re
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.llm import ModelUnavailable
from app.main import create_app
from app.monitor import Machine, Monitor, Sample


class FakeOllama:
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
            out.append(v / (np.linalg.norm(v) or 1.0))
        return out

    def chat(self, system, user):
        if not self.up:
            raise ModelUnavailable("down")
        self.chats.append(user)
        return "Answer from sources [1]."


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


@pytest.fixture
def llm():
    return FakeOllama()


@pytest.fixture
def monitor():
    def prober(m: Machine) -> Sample:
        if m.name == "dead":
            return Sample(at=__import__("time").time(), error="timeout")
        return Sample(
            at=__import__("time").time(),
            gpus=[
                {"index": 0, "name": "A100", "util": 0, "mem_used_mb": 10, "mem_total_mb": 81920, "temp": 30},
                {"index": 1, "name": "A100", "util": 97, "mem_used_mb": 70000, "mem_total_mb": 81920, "temp": 70},
            ],
        )

    return Monitor([Machine("gpu1", "u@gpu1"), Machine("dead", "u@dead")], 30, prober=prober)


@pytest.fixture
def client(tmp_path: Path, llm, monitor):
    s = Settings(tmp_path, "http://x", "chat", "embed", tmp_path / "none.toml", 30)
    app = create_app(s, llm=llm, monitor=monitor, start_monitor=False)
    with TestClient(app) as c:
        yield c
