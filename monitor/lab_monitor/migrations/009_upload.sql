-- Sending one file of the project to the website (ADR 0049). Only its size, date and fingerprint are read before the owner
-- approves; the bytes wait here for the website to take them, seen by the owner only, and are removed when taken.
alter table exec_jobs drop constraint exec_jobs_kind_check;
alter table exec_jobs add constraint exec_jobs_kind_check
    check (kind in ('run', 'background', 'cancel', 'list_dir', 'read_file', 'search', 'status', 'info', 'find', 'copy', 'stat', 'upload'));
alter table exec_jobs drop constraint exec_jobs_copy_approved;
alter table exec_jobs add constraint exec_jobs_copy_approved
    check (kind not in ('copy', 'upload') or state in ('pending', 'denied')
           or (approved_by = owner_id and approved_at is not null and pattern_id is null));

drop policy exec_jobs_add on exec_jobs;
create policy exec_jobs_add on exec_jobs for insert to monitor_api
    with check (owner_id = uid() and state = case when kind in ('run', 'background', 'cancel', 'copy', 'upload') and pattern_id is null
                                             then 'pending' else 'approved' end
                and exists (select 1 from exec_grants g join hosts h on h.id = g.host_id where g.host_id = exec_jobs.host_id
                            and g.owner_id = uid() and g.revoked_at is null
                            and (exec_jobs.kind not in ('find', 'copy', 'stat', 'upload') or h.transport = 'client')));

create table exec_files (
    job_id      uuid primary key references exec_jobs (id) on delete cascade,
    owner_id    uuid not null,
    data        bytea not null check (octet_length(data) <= 26214400),
    created_at  timestamptz not null default now()
);
alter table exec_files enable row level security;
alter table exec_files force row level security;
create policy files_own on exec_files for all to monitor_api using (owner_id = uid()) with check (false);
create policy exec_all on exec_files for all to monitor_exec using (true) with check (true);
grant select, delete on exec_files to monitor_api;
grant select, insert, delete on exec_files to monitor_exec;
