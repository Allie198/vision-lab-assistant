"""Answer a question from the library with the local chat model, citing sources as [n]."""

from __future__ import annotations

import sqlite3

from app.llm import ModelUnavailable, Ollama
from app.search import search

SYSTEM = (
    "You answer questions about a research lab's paper library. Use only the numbered sources. "
    "Cite every claim with its source number like [1] or [2][3]. If the sources do not contain "
    "the answer, say so plainly. Answer in the language of the question."
)


def ask(conn: sqlite3.Connection, llm: Ollama, question: str, k: int = 6) -> dict:
    sources = search(conn, llm, question, k=k)
    if not sources:
        return {"answer": None, "sources": [], "fallback": "no_sources"}
    context = "\n\n".join(
        f"[{i + 1}] {s['title']} (p. {s['page'] or '-'}, {s['kind']}): {s['text']}" for i, s in enumerate(sources)
    )
    try:
        answer = llm.chat(SYSTEM, f"Sources:\n{context}\n\nQuestion: {question}")
    except ModelUnavailable:
        return {"answer": None, "sources": sources, "fallback": "model_unavailable"}
    return {"answer": answer, "sources": sources, "fallback": None}
