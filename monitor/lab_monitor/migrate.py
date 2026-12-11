"""Creates the monitor roles and schema and applies migrations as monitor_owner.

    python -m lab_monitor.migrate
"""

from __future__ import annotations

from pathlib import Path

import psycopg
from psycopg import sql

from lab_monitor.config import get_settings

DIR = Path(__file__).parent / "migrations"


def migrate() -> list[str]:
    s = get_settings()
    if not (s.db_admin_url and s.db_api_password and s.db_worker_password and s.db_exec_password):
        raise SystemExit("MONITOR_DB_ADMIN_URL, MONITOR_DB_API_PASSWORD, MONITOR_DB_WORKER_PASSWORD and MONITOR_DB_EXEC_PASSWORD are required")
    applied = []
    with psycopg.connect(s.db_admin_url, autocommit=True) as c:
        c.execute("select pg_advisory_lock(hashtext('monitor_migrate'))")
        for role, pw in (("monitor_owner", None), ("monitor_api", s.db_api_password),
                         ("monitor_worker", s.db_worker_password), ("monitor_exec", s.db_exec_password),
                         ("monitor_mcp", s.db_mcp_password)):      # without a password nobody can log in as it
            exists = c.execute("select 1 from pg_roles where rolname = %s", (role,)).fetchone()
            login = sql.SQL("login password {}").format(sql.Literal(pw)) if pw else sql.SQL("nologin")
            c.execute(sql.SQL("{} role {} with nosuperuser nocreatedb nocreaterole noinherit nobypassrls {}").format(
                sql.SQL("alter" if exists else "create"), sql.Identifier(role), login))
        c.execute("create schema if not exists monitor authorization monitor_owner")
        c.execute("grant usage on schema monitor to monitor_api, monitor_worker, monitor_exec")
        c.execute("create table if not exists monitor.migrations (name text primary key)")
        done = {r[0] for r in c.execute("select name from monitor.migrations").fetchall()}
        for path in sorted(DIR.glob("*.sql")):
            if path.name in done:
                continue
            with c.transaction():
                c.execute("set local role monitor_owner")
                c.execute("set local search_path = monitor")
                c.execute(path.read_text(encoding="utf-8"))
                c.execute("reset role")
                c.execute("insert into monitor.migrations values (%s)", (path.name,))
            applied.append(path.name)
        c.execute("select pg_advisory_unlock(hashtext('monitor_migrate'))")
    return applied


if __name__ == "__main__":
    print("applied:", ", ".join(migrate()) or "(nothing new)")
