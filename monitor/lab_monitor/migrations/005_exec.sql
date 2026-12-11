-- Stage 2: execution on personal hosts, owner only (ADR 0045). Own role (monitor_exec), own keys, own process.
-- The composite reference makes the database refuse an execution key or job for a pool host: the class column can only
-- be 'personal' here, and a host's class never changes.

alter table hosts add constraint hosts_id_class_owner unique (id, class, owner_id);

create table exec_grants (
    host_id      uuid primary key,
    class        text not null default 'personal' check (class = 'personal'),
    owner_id     uuid not null,
    directory    text not null check (length(directory) <= 300 and directory ~ '^/[A-Za-z0-9._/-]+$'
                                      and directory !~ '(^|/)\.\.?(/|$)' and directory !~ '//' and directory ~ '^/[^/]+/.'
                                      and directory !~ '/$'),
    sandbox      text not null default 'bwrap' check (sandbox in ('bwrap', 'none')),
    readonly     text[] not null default '{}' check (cardinality(readonly) <= 10),
    verified_at  timestamptz,
    revoked_at   timestamptz,
    created_at   timestamptz not null default now(),
    foreign key (host_id, class, owner_id) references hosts (id, class, owner_id) on delete cascade
);
create table exec_keys (
    host_id     uuid primary key references exec_grants (host_id) on delete cascade,
    public_key  text not null check (public_key ~ '^ssh-ed25519 [A-Za-z0-9+/=]+$'),
    key_id      text not null,
    ciphertext  bytea not null
);
create table exec_patterns (
    id          uuid primary key default gen_random_uuid(),
    host_id     uuid not null references exec_grants (host_id) on delete cascade,
    owner_id    uuid not null,
    session_id  text not null check (length(session_id) between 8 and 100),
    argv        jsonb not null check (jsonb_typeof(argv) = 'array'),
    expires_at  timestamptz not null default now() + interval '8 hours'
);
create table exec_jobs (
    id            uuid primary key default gen_random_uuid(),
    host_id       uuid not null references exec_grants (host_id) on delete cascade,
    owner_id      uuid not null,
    session_id    text not null check (length(session_id) between 8 and 100),
    external      boolean not null default false,     -- the session saw web or connector content, or an agent asked
    kind          text not null check (kind in ('run', 'background', 'cancel', 'list_dir', 'read_file', 'status', 'info')),
    request       jsonb not null check (pg_column_size(request) <= 65536),
    dangers       text[] not null default '{}',
    state         text not null default 'pending'
                  check (state in ('pending', 'approved', 'denied', 'running', 'done', 'failed', 'cancelled', 'lost')),
    target_job    uuid references exec_jobs (id) on delete cascade,
    approved_by   uuid,
    approved_at   timestamptz,
    pattern_id    uuid references exec_patterns (id) on delete set null,
    exit_status   int,
    result        jsonb,
    error         text check (length(error) <= 300),
    log_path      text,
    created_at    timestamptz not null default now(),
    started_at    timestamptz,
    ended_at      timestamptz,
    -- what starts, changes or stops something never leaves 'pending' without the owner's recorded approval
    check (kind not in ('run', 'background', 'cancel') or state in ('pending', 'denied')
           or (approved_by = owner_id and approved_at is not null))
);
create index exec_jobs_queue on exec_jobs (created_at) where state = 'approved';
create index exec_jobs_owner on exec_jobs (owner_id, created_at desc);

-- What a job is does not change after it was created; an approval is for exactly that.
create function exec_jobs_guard() returns trigger language plpgsql as $$
begin
    if (new.host_id, new.owner_id, new.session_id, new.external, new.kind, new.request, new.dangers, new.target_job)
       is distinct from
       (old.host_id, old.owner_id, old.session_id, old.external, old.kind, old.request, old.dangers, old.target_job) then
        raise exception 'a request never changes' using errcode = 'check_violation';
    end if;
    if old.state in ('denied', 'done', 'failed', 'cancelled') and new.state <> old.state then
        raise exception 'a finished request stays finished' using errcode = 'check_violation';
    end if;
    return new;
end $$;
create trigger exec_jobs_guard before update on exec_jobs for each row execute function exec_jobs_guard();

-- Pattern approval covers only harmless commands of a session without outside content.
create function exec_pattern_guard() returns trigger language plpgsql as $$
begin
    if new.pattern_id is not null and (new.external or cardinality(new.dangers) > 0) then
        raise exception 'this command needs its own approval' using errcode = 'check_violation';
    end if;
    return new;
end $$;
create trigger exec_pattern_guard before insert or update of pattern_id on exec_jobs for each row
    when (new.pattern_id is not null) execute function exec_pattern_guard();

do $$ declare t text; begin
    foreach t in array array['exec_grants', 'exec_keys', 'exec_patterns', 'exec_jobs'] loop
        execute format('alter table %I enable row level security', t);
        execute format('alter table %I force row level security', t);
        execute format('create policy exec_all on %I for all to monitor_exec using (true) with check (true)', t);
    end loop;
end $$;

-- owner only: an admin sees no command, output or log of someone's machine
create policy grants_own on exec_grants for all to monitor_api using (owner_id = uid()) with check (owner_id = uid());
create policy keys_own on exec_keys for select to monitor_api
    using (exists (select 1 from exec_grants g where g.host_id = exec_keys.host_id and g.owner_id = uid()));
create policy keys_put on exec_keys for insert to monitor_api
    with check (exists (select 1 from exec_grants g where g.host_id = exec_keys.host_id and g.owner_id = uid()));
create policy keys_drop on exec_keys for delete to monitor_api
    using (exists (select 1 from exec_grants g where g.host_id = exec_keys.host_id and g.owner_id = uid()));
create policy patterns_own on exec_patterns for all to monitor_api using (owner_id = uid())
    with check (owner_id = uid() and exists (select 1 from exec_grants g where g.host_id = exec_patterns.host_id
                                             and g.owner_id = uid() and g.revoked_at is null));
create policy exec_jobs_read on exec_jobs for select to monitor_api using (owner_id = uid());
create policy exec_jobs_add on exec_jobs for insert to monitor_api
    with check (owner_id = uid() and state = case when kind in ('run', 'background', 'cancel') and pattern_id is null
                                             then 'pending' else 'approved' end
                and exists (select 1 from exec_grants g where g.host_id = exec_jobs.host_id and g.owner_id = uid()
                            and g.revoked_at is null));
create policy exec_jobs_decide on exec_jobs for update to monitor_api using (owner_id = uid() and state = 'pending')
    with check (owner_id = uid() and state in ('approved', 'denied'));

grant select, insert, delete on exec_grants to monitor_api;
grant update (directory, sandbox, readonly, revoked_at, verified_at) on exec_grants to monitor_api;
grant select (host_id, public_key), insert, delete on exec_keys to monitor_api;
grant select, insert, delete on exec_patterns to monitor_api;
grant select, insert on exec_jobs to monitor_api;
grant update (state, approved_by, approved_at) on exec_jobs to monitor_api;

-- the execution process sees personal hosts only, and no monitoring key at all
create policy exec_hosts on hosts for select to monitor_exec using (class = 'personal');
grant select (id, class, owner_id, addresses, port, ssh_user, status, confirmed_fp) on hosts to monitor_exec;
grant select, update on exec_grants, exec_jobs to monitor_exec;
grant select on exec_keys, exec_patterns to monitor_exec;
create policy exec_audit on audit for insert to monitor_exec with check (true);
grant insert on audit to monitor_exec;
grant usage on sequence audit_id_seq to monitor_exec;
revoke all on function exec_jobs_guard(), exec_pattern_guard() from public;
grant execute on function exec_jobs_guard(), exec_pattern_guard() to monitor_api, monitor_exec;
grant execute on function uid(), is_admin() to monitor_exec;
