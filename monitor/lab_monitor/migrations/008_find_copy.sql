-- Finding files on one's own computer and copying them into the project (ADR 0048). Folders to look in are chosen on the
-- website and again at the computer. A copy is a request like a command: pending until its owner approves it.
alter table exec_grants add column look text[] not null default '{}' check (cardinality(look) <= 8);
alter table exec_jobs drop constraint exec_jobs_kind_check;
alter table exec_jobs add constraint exec_jobs_kind_check
    check (kind in ('run', 'background', 'cancel', 'list_dir', 'read_file', 'search', 'status', 'info', 'find', 'copy'));
alter table exec_jobs add constraint exec_jobs_copy_approved
    check (kind <> 'copy' or state in ('pending', 'denied') or (approved_by = owner_id and approved_at is not null and pattern_id is null));

drop policy exec_jobs_add on exec_jobs;
create policy exec_jobs_add on exec_jobs for insert to monitor_api
    with check (owner_id = uid() and state = case when kind in ('run', 'background', 'cancel', 'copy') and pattern_id is null
                                             then 'pending' else 'approved' end
                and exists (select 1 from exec_grants g join hosts h on h.id = g.host_id where g.host_id = exec_jobs.host_id
                            and g.owner_id = uid() and g.revoked_at is null
                            and (exec_jobs.kind not in ('find', 'copy') or h.transport = 'client')));
