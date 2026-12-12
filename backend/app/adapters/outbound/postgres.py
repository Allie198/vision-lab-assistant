"""The repositories on PostgreSQL: full-text search with tsvector, vector search with pgvector.

Migrations are numbered .sql files in backend/migrations, applied once each in name order, under an advisory lock so two
backend containers starting together cannot run them twice.

Anything done for a person runs inside `_as(uid)`: the transaction switches to the role vla_app and records who it acts
for, and the row-level security policies in 002_accounts_groups.sql decide what exists for them. Sign-in tables and
background work (filling embeddings) use `_system()`.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from pgvector.psycopg import register_vector
from psycopg import Connection, connect
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from app.adapters.outbound.postgres_accounts import AccountsMixin
from app.adapters.outbound.postgres_graph import GraphMixin
from app.adapters.outbound.postgres_groups import GroupsMixin
from app.adapters.outbound.postgres_papers import PapersMixin

MIGRATIONS_DIR = Path(__file__).resolve().parents[3] / "migrations"

MIGRATION_LOCK = 7_340_211  # any fixed number; shared by every backend instance


def migrate(dsn: str) -> list[str]:
    with connect(dsn, autocommit=False) as conn:
        conn.execute("select pg_advisory_xact_lock(%s)", (MIGRATION_LOCK,))
        conn.execute(
            "create table if not exists schema_migrations "
            "(name text primary key, applied_at timestamptz not null default now())"
        )
        done = {r[0] for r in conn.execute("select name from schema_migrations")}
        applied = []
        for f in sorted(MIGRATIONS_DIR.glob("*.sql")):
            name = f.stem
            if name not in done:
                conn.execute(f.read_text(encoding="utf-8"))
                conn.execute("insert into schema_migrations(name) values (%s)", (name,))
                applied.append(name)
        conn.commit()
        return applied


class PostgresRepository(PapersMixin, GroupsMixin, AccountsMixin, GraphMixin):
    def __init__(self, dsn: str, min_size: int = 1, max_size: int = 8) -> None:
        migrate(dsn)  # the vector type must exist before register_vector runs
        self.pool = ConnectionPool(
            dsn, min_size=min_size, max_size=max_size, open=True,
            kwargs={"row_factory": dict_row}, configure=register_vector,
        )

    def close(self) -> None:
        self.pool.close()

    @contextmanager
    def _as(self, uid: int) -> Iterator[Connection]:
        with self.pool.connection() as c:
            # both are undone when the transaction ends, before the connection goes back to the pool
            c.execute("select set_config('app.user_id', %s, true)", (str(int(uid)),))
            c.execute("set local role vla_app")
            yield c

    def _system(self):
        return self.pool.connection()

    # used by tests

    def truncate(self) -> None:
        with self._system() as c:
            c.execute("truncate papers, users, groups restart identity cascade")
        with self._graph() as c:
            self._cypher(c, "MATCH (n) DETACH DELETE n")
