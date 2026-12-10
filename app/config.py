"""Settings from environment variables. Everything runs locally by default."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Settings:
    data_dir: Path
    ollama_url: str
    chat_model: str
    embed_model: str
    machines_file: Path
    monitor_interval: int


def get_settings() -> Settings:
    root = Path(__file__).resolve().parents[1]
    return Settings(
        data_dir=Path(os.environ.get("LITE_DATA_DIR", root / ".data")),
        ollama_url=os.environ.get("LITE_OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/"),
        chat_model=os.environ.get("LITE_CHAT_MODEL", "qwen3:8b"),
        embed_model=os.environ.get("LITE_EMBED_MODEL", "qwen3-embedding:0.6b"),
        machines_file=Path(os.environ.get("LITE_MACHINES", root / "machines.toml")),
        monitor_interval=int(os.environ.get("LITE_MONITOR_INTERVAL", "30")),
    )
