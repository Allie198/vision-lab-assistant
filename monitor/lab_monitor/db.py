"""monitor_api behind row-level security, monitor_mcp the same but only reading, monitor_worker for the SSH side. Context is set only inside a
transaction, never for the session."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import psycopg
from psycopg.rows import dict_row

from lab_monitor.config import get_settings
from lab_monitor.identity import Caller

Conn = psycopg.Connection[dict[str, Any]]


@contextmanager
def _tx(url: str) -> Iterator[Conn]:
    with psycopg.connect(url, row_factory=dict_row) as c, c.transaction():
        c.execute("set local search_path = monitor, pg_temp")
        yield c


@contextmanager
def caller_tx(caller: Caller) -> Iterator[Conn]:
    with _tx(get_settings().db_api_url) as c:
        c.execute("select set_config('monitor.user_id', %s, true), set_config('monitor.is_admin', %s, true)",
                  (str(caller.user_id), str(caller.is_admin).lower()))
        yield c


@contextmanager
def mcp_tx(caller: Caller) -> Iterator[Conn]:
    """Read only, and never an admin (ADR 0052)."""
    url = get_settings().db_mcp_url
    if not url:
        raise RuntimeError("MONITOR_DB_MCP_URL is not set; run apps/monitor/make_env.py --add-missing")
    with _tx(url) as c:
        c.execute("set transaction read only")
        c.execute("select set_config('monitor.user_id', %s, true)", (str(caller.user_id),))
        yield c


@contextmanager
def worker_tx() -> Iterator[Conn]:
    with _tx(get_settings().db_worker_url) as c:
        yield c
