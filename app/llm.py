"""Local Ollama client: embeddings and chat. Nothing leaves the machine."""

from __future__ import annotations

import httpx
import numpy as np

from app.config import Settings


class ModelUnavailable(RuntimeError):
    pass


class Ollama:
    def __init__(self, s: Settings, client: httpx.Client | None = None) -> None:
        self.s = s
        self.http = client or httpx.Client(timeout=httpx.Timeout(120, connect=3))

    def embed(self, texts: list[str]) -> list[np.ndarray]:
        out: list[np.ndarray] = []
        for i in range(0, len(texts), 32):
            batch = texts[i : i + 32]
            try:
                r = self.http.post(
                    f"{self.s.ollama_url}/api/embed",
                    json={"model": self.s.embed_model, "input": batch},
                )
                r.raise_for_status()
            except httpx.HTTPError as e:
                raise ModelUnavailable(f"embedding model unavailable: {e}") from e
            for v in r.json()["embeddings"]:
                a = np.asarray(v, dtype=np.float32)
                out.append(a / (np.linalg.norm(a) or 1.0))
        return out

    def chat(self, system: str, user: str) -> str:
        try:
            r = self.http.post(
                f"{self.s.ollama_url}/api/chat",
                json={
                    "model": self.s.chat_model,
                    "stream": False,
                    "think": False,
                    "messages": [
                        {"role": "system", "content": system},
                        {"role": "user", "content": user},
                    ],
                },
            )
            r.raise_for_status()
        except httpx.HTTPError as e:
            raise ModelUnavailable(f"chat model unavailable: {e}") from e
        return r.json()["message"]["content"].strip()


def pack(v: np.ndarray) -> bytes:
    return v.astype(np.float32).tobytes()


def unpack(b: bytes) -> np.ndarray:
    return np.frombuffer(b, dtype=np.float32)
