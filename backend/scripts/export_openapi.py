"""Writes the API contract to shared/openapi.json. The frontend generates its types from it.

    python scripts/export_openapi.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
OUT = ROOT.parent / "shared" / "openapi.json"


def current_schema() -> dict:
    from unittest.mock import MagicMock

    from app.config import Settings
    from app.main import Adapters, create_app

    s = Settings("postgresql://unused", "http://unused", "c", "e", ROOT / "none.toml", 30, [])
    fake = Adapters(*(MagicMock() for _ in range(7)))  # schema needs no real adapters
    return create_app(s, fake, poll=False).openapi()


if __name__ == "__main__":
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(current_schema(), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"wrote {OUT}")
