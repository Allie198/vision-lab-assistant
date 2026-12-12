"""Settings from environment variables. backend/.env is read for local runs; real env wins."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]


@dataclass(frozen=True)
class Settings:
    database_url: str
    ollama_url: str
    chat_model: str
    embed_model: str
    cors_origins: list[str]
    monitor_url: str = ""           # the monitoring service; empty turns the Machines page off
    monitor_identity_key: str = ""  # base64 Ed25519 private key (PEM) that signs who is calling
    graph_in_ask: bool = True       # questions also use sources from papers the graph links to the best hits
    secure_cookie: bool = False     # true when served over https; the session cookie is then never sent over http


def get_settings() -> Settings:
    load_dotenv(ROOT / ".env", override=False)
    env = os.environ.get
    return Settings(
        database_url=env("DATABASE_URL", "postgresql://lab:lab@127.0.0.1:5432/lab"),
        ollama_url=env("OLLAMA_URL", "http://127.0.0.1:11434"),
        chat_model=env("CHAT_MODEL", "qwen3:8b"),
        embed_model=env("EMBED_MODEL", "qwen3-embedding:0.6b"),
        cors_origins=[o for o in env("CORS_ORIGINS", "").split(",") if o],
        monitor_url=env("MONITOR_URL", ""),
        monitor_identity_key=env("MONITOR_IDENTITY_KEY", ""),
        secure_cookie=env("SECURE_COOKIE", "").lower() in {"1", "true", "yes"},
        graph_in_ask=env("GRAPH_IN_ASK", "true").lower() not in {"0", "false", "no"},
    )
