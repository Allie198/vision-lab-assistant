-- Which collector the key line on the host allows, and the nightly directory sizes.
alter table hosts add column line_hash text check (line_hash ~ '^[0-9a-f]{64}$');
create table directories (
    host_id  uuid not null references hosts (id) on delete cascade,
    path     text not null check (length(path) <= 500),
    at       timestamptz not null default now(),
    data     jsonb not null,
    primary key (host_id, path)
);
alter table directories enable row level security;
alter table directories force row level security;
create policy worker_all on directories for all to monitor_worker using (true) with check (true);
-- directory names can say a lot about a person's work: only those who manage the host read them
create policy directories_read on directories for select to monitor_api using (manages(host_id));
grant select on directories to monitor_api;
grant select, insert, update, delete on directories to monitor_worker;
