-- A graph of papers in Apache AGE: which papers are alike (by embedding) and which share an author.
--
-- The graph holds only ids and hashed author names, never titles or text. AGE's tables are outside the row-level
-- security of 002, so every graph query is limited to the papers the asking person can see (a list made under RLS),
-- and what it returns is read back from `papers` under RLS too (adapters/outbound/postgres_graph.py).
create extension if not exists age;
set local search_path = ag_catalog, public;
select create_graph('lab_graph');
reset search_path;

-- the mean of a paper's chunk embeddings; its nearest papers become SIMILAR edges
alter table papers add column embedding vector;
