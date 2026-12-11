-- Papers, their text chunks and notes. Keyword search uses tsvector, semantic search pgvector.
create extension if not exists vector;
create table papers (
    id bigserial primary key,
    title text not null,
    authors text not null default '',
    arxiv_id text unique,
    abstract text not null default '',
    pages integer not null default 0,
    added_at timestamptz not null default now()
);
create table chunks (
    id bigserial primary key,
    paper_id bigint not null references papers(id) on delete cascade,
    page integer not null,
    content text not null,
    embedding vector,
    tsv tsvector generated always as (to_tsvector('simple', content)) stored
);
create index chunks_paper on chunks(paper_id);
create index chunks_tsv on chunks using gin(tsv);
create table notes (
    id bigserial primary key,
    paper_id bigint not null references papers(id) on delete cascade,
    page integer,
    body text not null,
    embedding vector,
    created_at timestamptz not null default now(),
    tsv tsvector generated always as (to_tsvector('simple', body)) stored
);
create index notes_paper on notes(paper_id);
create index notes_tsv on notes using gin(tsv);

