"""SQLite store with numbered, apply-once migrations."""

from __future__ import annotations

import sqlite3
from pathlib import Path

MIGRATIONS: list[tuple[str, str]] = [
    (
        "001_papers_notes",
        """
        create table papers (
            id integer primary key,
            title text not null,
            authors text not null default '',
            arxiv_id text unique,
            abstract text not null default '',
            pages integer not null default 0,
            added_at text not null default (datetime('now'))
        );
        create table chunks (
            id integer primary key,
            paper_id integer not null references papers(id) on delete cascade,
            page integer not null,
            content text not null,
            embedding blob
        );
        create index chunks_paper on chunks(paper_id);
        create table notes (
            id integer primary key,
            paper_id integer not null references papers(id) on delete cascade,
            page integer,
            body text not null,
            embedding blob,
            created_at text not null default (datetime('now'))
        );
        create index notes_paper on notes(paper_id);
        create virtual table chunk_fts using fts5(content, content='chunks', content_rowid='id');
        create virtual table note_fts using fts5(body, content='notes', content_rowid='id');
        create trigger chunks_ai after insert on chunks begin
            insert into chunk_fts(rowid, content) values (new.id, new.content);
        end;
        create trigger chunks_ad after delete on chunks begin
            insert into chunk_fts(chunk_fts, rowid, content) values ('delete', old.id, old.content);
        end;
        create trigger notes_ai after insert on notes begin
            insert into note_fts(rowid, body) values (new.id, new.body);
        end;
        create trigger notes_ad after delete on notes begin
            insert into note_fts(note_fts, rowid, body) values ('delete', old.id, old.body);
        end;
        """,
    ),
]


def connect(data_dir: Path) -> sqlite3.Connection:
    data_dir.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(data_dir / "lite.sqlite", check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("pragma journal_mode = wal")
    conn.execute("pragma foreign_keys = on")
    conn.execute("pragma busy_timeout = 5000")
    migrate(conn)
    return conn


def migrate(conn: sqlite3.Connection) -> list[str]:
    conn.execute(
        "create table if not exists schema_migrations "
        "(name text primary key, applied_at text not null default (datetime('now')))"
    )
    done = {r[0] for r in conn.execute("select name from schema_migrations")}
    applied = []
    for name, sql in MIGRATIONS:
        if name in done:
            continue
        conn.executescript("begin;" + sql + f"insert into schema_migrations(name) values ('{name}'); commit;")
        applied.append(name)
    return applied
