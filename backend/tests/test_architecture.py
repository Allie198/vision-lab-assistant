"""Rules the team agreed on, checked so they cannot drift (see docs/adr)."""

from __future__ import annotations

import ast
import json
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
REPO = BACKEND.parent
MAX_LINES = 500
SOURCE = {".py", ".ts", ".tsx", ".css", ".sql", ".yml", ".yaml", ".md", ".toml"}
SKIP_DIRS = {".venv", "node_modules", "dist", ".git", "__pycache__", ".pytest_cache"}
GENERATED = {REPO / "shared" / "types" / "api.ts"}  # generated from openapi.json, not edited by hand


def imports_of(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    out = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            out |= {a.name for a in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module:
            out.add(node.module)
    return out


def files_in(layer: str) -> list[Path]:
    return list((BACKEND / "app" / layer).rglob("*.py"))


def test_domain_depends_on_nothing_outside_itself():
    for f in files_in("domain"):
        bad = {m for m in imports_of(f) if m.startswith("app.") and not m.startswith("app.domain")}
        bad |= {m for m in imports_of(f) if m.split(".")[0] in {"fastapi", "psycopg", "httpx", "pgvector", "numpy"}}
        assert not bad, f"{f.name} imports {bad}"


def test_application_uses_only_domain_and_ports():
    for f in files_in("application") + files_in("ports"):
        bad = {m for m in imports_of(f) if m.startswith("app.adapters") or m.split(".")[0] in {"fastapi", "psycopg"}}
        assert not bad, f"{f.name} imports {bad}"


def test_no_source_file_over_500_lines():
    long = []
    for f in REPO.rglob("*"):
        if f.suffix in SOURCE and f.is_file() and not SKIP_DIRS & set(f.parts) and f not in GENERATED:
            n = sum(1 for _ in f.open(encoding="utf-8", errors="ignore"))
            if n > MAX_LINES:
                long.append(f"{f.relative_to(REPO)} ({n})")
    assert not long, f"over {MAX_LINES} lines: {long}"


def test_shared_openapi_is_up_to_date():
    """If this fails, run: python scripts/export_openapi.py (then npm run gen:api in frontend)."""
    from scripts.export_openapi import current_schema

    saved = json.loads((REPO / "shared" / "openapi.json").read_text(encoding="utf-8"))
    assert saved == current_schema()
