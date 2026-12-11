-- ADR 0052: approvals and device codes run out, a machine can be turned on again without losing its history, and
-- stopping still works after a machine was turned off.
-- a default fills the rows that are there; an update would see none of them (RLS is forced on the owner too)
alter table exec_grants add column granted_at timestamptz not null default now();
grant update (granted_at) on exec_grants to monitor_api;

alter table exec_devices add column expires_at timestamptz not null default now() + interval '30 days';
grant select (expires_at) on exec_devices to monitor_api;

-- the key or device code of a machine that was turned off stays only until its jobs are stopped
grant delete on exec_keys, exec_devices to monitor_exec;

drop policy exec_jobs_add on exec_jobs;
create policy exec_jobs_add on exec_jobs for insert to monitor_api
    with check (owner_id = uid() and state = case when kind in ('run', 'background', 'cancel', 'copy', 'upload') and pattern_id is null
                                             then 'pending' else 'approved' end
                and exists (select 1 from exec_grants g join hosts h on h.id = g.host_id where g.host_id = exec_jobs.host_id
                            and g.owner_id = uid() and (g.revoked_at is null or exec_jobs.kind = 'cancel')
                            and (exec_jobs.kind not in ('find', 'copy', 'stat', 'upload') or h.transport = 'client')));
