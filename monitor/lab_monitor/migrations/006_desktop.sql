-- A member's own computer, where a small program asks for approved work (ADR 0046). Never a pool host, never reached
-- from here: 'client' hosts have no address and no SSH key.
alter table hosts add column transport text not null default 'ssh' check (transport in ('ssh', 'client'));
alter table hosts drop constraint hosts_addresses_check;
alter table hosts add constraint hosts_addresses_check
    check (cardinality(addresses) <= 16 and (cardinality(addresses) = 0) = (transport = 'client'));
alter table hosts add constraint hosts_client_personal
    check (transport = 'ssh' or (class = 'personal' and not shared and status in ('paused', 'new') and confirmed_fp is null));

alter table exec_grants drop constraint exec_grants_directory_check;
alter table exec_grants add constraint exec_grants_directory_check
    check (length(directory) <= 300 and directory !~ '(^|/)\.\.?(/|$)' and directory !~ '//' and directory !~ '/$'
           and (directory ~ '^/[A-Za-z0-9._-]+/[A-Za-z0-9._/-]+$' or directory ~ '^[A-Za-z]:/[^/:*?"<>|\\]+/[^:*?"<>|\\]+$'));

create table exec_devices (
    host_id     uuid primary key references exec_grants (host_id) on delete cascade,
    token_hash  bytea not null unique,
    last_seen   timestamptz
);
alter table exec_devices enable row level security;
alter table exec_devices force row level security;
create policy exec_all on exec_devices for all to monitor_exec using (true) with check (true);
create policy devices_own on exec_devices for all to monitor_api
    using (exists (select 1 from exec_grants g where g.host_id = exec_devices.host_id and g.owner_id = uid()))
    with check (exists (select 1 from exec_grants g where g.host_id = exec_devices.host_id and g.owner_id = uid()));
grant select (host_id, last_seen), insert, delete on exec_devices to monitor_api;
grant select, update on exec_devices to monitor_exec;
grant select (name, transport) on hosts to monitor_exec;
