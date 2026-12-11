-- ADR 0052: the read-only tools get a role that can only read the few columns they need. Row-level security stays: the
-- pool, shared machines and one's own, never an admin's view.
grant usage on schema monitor to monitor_mcp;
create policy hosts_mcp on hosts for select to monitor_mcp using (uid() is not null and (class = 'pool' or owner_id = uid() or shared));
create policy samples_mcp on samples for select to monitor_mcp using (exists (select 1 from hosts h where h.id = host_id));
create policy la_mcp on linux_accounts for select to monitor_mcp using (user_id = uid() and confirmed_by is not null);
grant select (id, name, class, status, owner_id, ssh_user, shared) on hosts to monitor_mcp;
grant select (host_id, at, data) on samples to monitor_mcp;
grant select (host_id, linux_user, user_id, confirmed_by) on linux_accounts to monitor_mcp;
grant execute on function uid() to monitor_mcp;
