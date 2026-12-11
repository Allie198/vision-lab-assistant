-- The latest sample of each host (history goes to Prometheus), visible exactly where the host is.
create table samples (
    host_id  uuid primary key references hosts (id) on delete cascade,
    at       timestamptz not null default now(),
    data     jsonb not null
);
alter table hosts add column last_error text check (length(last_error) <= 300);

alter table samples enable row level security;
alter table samples force row level security;
create policy worker_all on samples for all to monitor_worker using (true) with check (true);
create policy samples_read on samples for select to monitor_api
    using (exists (select 1 from hosts h where h.id = host_id));
grant select on samples to monitor_api;
grant select, insert, update, delete on samples to monitor_worker;

create policy hosts_remove on hosts for delete to monitor_api
    using (status in ('new', 'error') and confirmed_fp is null and (is_admin() or (class = 'personal' and owner_id = uid())));
grant delete on hosts to monitor_api;   -- only before anything was ever set up; later it is an uninstall
