"""Embedder and ChatModel backed by a local Ollama server. Nothing leaves the lab."""

from __future__ import annotations

import httpx
import numpy as np

from app.domain.errors import ModelUnavailable
from app.domain.library import Vector


class Ollama:
    def __init__(self, url: str, chat_model: str, embed_model: str, client: httpx.Client | None = None) -> None:
        self.url, self.chat_model, self.embed_model = url.rstrip("/"), chat_model, embed_model
        self.http = client or httpx.Client(timeout=httpx.Timeout(120, connect=3))

    def embed(self, texts: list[str]) -> list[Vector]:
        out: list[Vector] = []
        for i in range(0, len(texts), 32):
            try:
                r = self.http.post(f"{self.url}/api/embed", json={"model": self.embed_model, "input": texts[i : i + 32]})
                r.raise_for_status()
            except httpx.HTTPError as e:
                raise ModelUnavailable(f"embedding model unavailable: {e}") from e
            for v in r.json()["embeddings"]:
                a = np.asarray(v, dtype=np.float32)
                out.append((a / (np.linalg.norm(a) or 1.0)).tolist())
        return out

    def chat(self, system: str, user: str) -> str:
        try:
            r = self.http.post(
                f"{self.url}/api/chat",
                json={
                    "model": self.chat_model, "stream": False, "think": False,
                    "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
                },
            )
            r.raise_for_status()
        except httpx.HTTPError as e:
            raise ModelUnavailable(f"chat model unavailable: {e}") from e
        return r.json()["message"]["content"].strip()
