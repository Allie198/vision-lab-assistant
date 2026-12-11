-- A machine that never connected can be removed, also after its host key was confirmed. Once its key has worked,
-- something exists on the host and it is an uninstall.
drop policy hosts_remove on hosts;
create policy hosts_remove on hosts for delete to monitor_api
    using (status = 'new' and manages(id)
           and not exists (select 1 from host_keys k where k.host_id = hosts.id and k.state <> 'pending'));
