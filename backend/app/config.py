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
    machines_file: Path
    monitor_interval: int
    cors_origins: list[str]


def get_settings() -> Settings:
    load_dotenv(ROOT / ".env", override=False)
    env = os.environ.get
    return Settings(
        database_url=env("DATABASE_URL", "postgresql://lab:lab@127.0.0.1:5432/lab"),
        ollama_url=env("OLLAMA_URL", "http://127.0.0.1:11434"),
        chat_model=env("CHAT_MODEL", "qwen3:8b"),
        embed_model=env("EMBED_MODEL", "qwen3-embedding:0.6b"),
        machines_file=Path(env("MACHINES_FILE", str(ROOT / "machines.toml"))),
        monitor_interval=int(env("MONITOR_INTERVAL", "30")),
        cors_origins=[o for o in env("CORS_ORIGINS", "").split(",") if o],
    )
