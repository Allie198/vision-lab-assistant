-- ADR 0055: alerts about machines, seen exactly where the machine is seen, and what each member has muted. An alert holds
-- no user name, program or command line: only which card or disk, and one number.
create table alerts (
    id           bigserial primary key,
    host_id      uuid not null references hosts (id) on delete cascade,
    kind         text not null check (kind in ('down', 'disk', 'hot', 'idle')),
    subject      text not null default '' check (length(subject) <= 300),    -- a card number or a mount
    value        int,
    opened_at    timestamptz not null default now(),
    resolved_at  timestamptz
);
create unique index alerts_one_open on alerts (host_id, kind, subject) where resolved_at is null;
create index alerts_resolved on alerts (resolved_at);

create table alert_mutes (
    user_id  uuid not null,
    host_id  uuid references hosts (id) on delete cascade,
    kind     text check (kind in ('down', 'disk', 'hot', 'idle')),
    check (num_nonnulls(host_id, kind) = 1),
    unique nulls not distinct (user_id, host_id, kind)
);

alter table alerts enable row level security;
alter table alerts force row level security;
alter table alert_mutes enable row level security;
alter table alert_mutes force row level security;
create policy worker_all on alerts for all to monitor_worker using (true) with check (true);
create policy alerts_read on alerts for select to monitor_api using (exists (select 1 from hosts h where h.id = host_id));
create policy mutes_read on alert_mutes for select to monitor_api using (user_id = uid());
create policy mutes_drop on alert_mutes for delete to monitor_api using (user_id = uid());
create policy mutes_add on alert_mutes for insert to monitor_api
    with check (user_id = uid() and (host_id is null or exists (select 1 from hosts h where h.id = host_id)));
grant select on alerts to monitor_api;
grant select, insert, delete on alert_mutes to monitor_api;
grant select, insert, update, delete on alerts to monitor_worker;
grant usage on sequence alerts_id_seq to monitor_worker;
