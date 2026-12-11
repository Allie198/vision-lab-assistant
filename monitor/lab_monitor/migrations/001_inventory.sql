-- Lab machine monitoring (ADR 0042). Own schema, own roles. No reference to any paper-platform table: user ids
-- come from a signed identity token. Every table has FORCE'd row-level security.

create function uid() returns uuid language sql stable
    as $$ select nullif(current_setting('monitor.user_id', true), '')::uuid $$;
create function is_admin() returns boolean language sql stable
    as $$ select coalesce(nullif(current_setting('monitor.is_admin', true), '')::boolean, false) $$;

create table hosts (
    id                uuid primary key default gen_random_uuid(),
    class             text not null check (class in ('pool', 'personal')),
    owner_id          uuid not null,
    created_by        uuid not null,
    name              text not null check (name ~ '^[A-Za-z0-9][A-Za-z0-9._-]{0,62}$'),
    host              text not null check (host ~ '^[A-Za-z0-9][A-Za-z0-9.:-]{0,252}$'),
    addresses         inet[] not null check (cardinality(addresses) between 1 and 16),   -- resolved and range-checked
    port              int not null default 22 check (port between 1 and 65535),
    ssh_user          text not null check (ssh_user ~ '^[a-z_][a-z0-9_-]{0,31}$'),
    jump_host         text check (jump_host ~ '^[A-Za-z0-9][A-Za-z0-9.:-]{0,252}$'),
    jump_port         int check (jump_port between 1 and 65535),
    jump_user         text check (jump_user ~ '^[a-z_][a-z0-9_-]{0,31}$'),
    mode              text not null default 'poll' check (mode in ('exporter', 'poll')),
    labels            jsonb not null default '{}' check (jsonb_typeof(labels) = 'object' and pg_column_size(labels) <= 4096),
    watched_mounts    text[] not null default '{}' check (cardinality(watched_mounts) <= 64),
    watched_dirs      text[] not null default '{}' check (cardinality(watched_dirs) <= 64),
    project_dir       text check (length(project_dir) <= 500 and project_dir ~ '^/[A-Za-z0-9._/-]*$' and project_dir !~ '(^|/)\.\.(/|$)'),
    scheduler         text not null default 'none' check (scheduler in ('none', 'slurm')),
    status            text not null default 'new'
                      check (status in ('new', 'confirmed', 'installing', 'active', 'paused', 'key_mismatch', 'error',
                                        'uninstalling')),
    observed_fp       text check (observed_fp ~ '^SHA256:[A-Za-z0-9+/]{43}$'),    -- what the machine showed us
    confirmed_fp      text check (confirmed_fp ~ '^SHA256:[A-Za-z0-9+/]{43}$'),   -- what a person confirmed
    shared            boolean not null default false,   -- a personal host shown in the pool view, monitoring only
    allow_personal    boolean not null default false,   -- pool only: an admin lets this address be registered as personal
    created_at        timestamptz not null default now(),
    check (class = 'personal' or (project_dir is null and not shared)),
    check (class = 'pool' or not allow_personal),
    check ((jump_host is null) = (jump_user is null))
);
create index hosts_owner on hosts (owner_id);

-- One machine is either pool or personal, unless an admin allows it for that pool host. Checked by resolved address
-- and by host key, so an alias or a second address does not get around it. Runs with the caller's rights (014): a
-- member's personal host can only clash with a pool host, which every member reads; admins and the worker read all.
create function host_class_clash(me uuid, cls text, addrs inet[], fps text[]) returns boolean
    language sql stable set search_path = monitor, pg_temp as $$
    select exists (
        select 1 from monitor.hosts h
        where h.id <> me and h.class <> cls
          and (h.addresses && addrs or h.observed_fp = any (fps) or h.confirmed_fp = any (fps))
          and not (h.class = 'pool' and h.allow_personal)
          and not (cls = 'pool' and exists (select 1 from monitor.hosts p where p.id = me and p.allow_personal)))
$$;

create function hosts_guard() returns trigger language plpgsql as $$
begin
    -- two concurrent adds must not both pass the clash check
    perform pg_advisory_xact_lock(hashtext('monitor.hosts_guard'));
    if tg_op = 'UPDATE' and (new.class, new.owner_id, new.created_by) is distinct from
                            (old.class, old.owner_id, old.created_by) then
        raise exception 'a host never changes class or owner' using errcode = 'check_violation';
    end if;
    if new.confirmed_fp is not null and new.confirmed_fp is distinct from new.observed_fp
       and (tg_op = 'INSERT' or new.confirmed_fp is distinct from old.confirmed_fp) then
        raise exception 'only the fingerprint the host presented can be confirmed' using errcode = 'check_violation';
    end if;
    if not new.allow_personal
       and host_class_clash(new.id, new.class, new.addresses, array_remove(array[new.observed_fp, new.confirmed_fp], null)) then
        raise exception 'this machine is already registered in the other class' using errcode = 'unique_violation';
    end if;
    return new;
end $$;
create trigger hosts_guard before insert or update of class, owner_id, created_by, addresses, observed_fp, confirmed_fp,
    allow_personal on hosts for each row execute function hosts_guard();

-- 'monitoring' is the only purpose that exists: no execution key can be stored for any host in stage 1.
create table host_keys (
    id           uuid primary key default gen_random_uuid(),
    host_id      uuid not null references hosts (id) on delete cascade,
    purpose      text not null default 'monitoring' check (purpose = 'monitoring'),
    state        text not null default 'pending' check (state in ('pending', 'active', 'retired')),
    public_key   text not null check (public_key ~ '^ssh-ed25519 [A-Za-z0-9+/=]+$'),
    key_id       text not null,
    ciphertext   bytea not null,
    created_at   timestamptz not null default now()
);
create unique index host_keys_one on host_keys (host_id, state) where state in ('pending', 'active');

-- which platform user a Linux account belongs to: a member asks, an admin confirms
create table linux_accounts (
    host_id       uuid not null references hosts (id) on delete cascade,
    linux_user    text not null check (linux_user ~ '^[a-z_][a-z0-9_.-]{0,31}$'),
    user_id       uuid not null,
    confirmed_by  uuid,
    primary key (host_id, linux_user, user_id)
);
create unique index linux_accounts_one on linux_accounts (host_id, linux_user) where confirmed_by is not null;

create table jobs (
    id            bigserial primary key,
    kind          text not null check (kind in ('test_connection', 'capabilities', 'install', 'verify', 'restart',
                                                'upgrade', 'switch_mode', 'rotate_key', 'uninstall')),
    host_id       uuid not null references hosts (id) on delete cascade,
    requested_by  uuid not null,
    payload       jsonb not null default '{}' check (pg_column_size(payload) <= 8192),
    status        text not null default 'queued' check (status in ('queued', 'running', 'done', 'failed')),
    progress      jsonb not null default '[]',
    error         text,
    locked_by     text,
    created_at    timestamptz not null default now(),
    updated_at    timestamptz not null default now()
);
create index jobs_queue on jobs (id) where status = 'queued';

create table audit (
    id       bigserial primary key,
    at       timestamptz not null default now(),
    user_id  uuid,
    host_id  uuid,          -- no reference: the record outlives the host
    action   text not null,
    detail   jsonb not null default '{}'
);

do $$ declare t text; begin
    foreach t in array array['hosts', 'host_keys', 'linux_accounts', 'jobs', 'audit'] loop
        execute format('alter table %I enable row level security', t);
        execute format('alter table %I force row level security', t);
        execute format('create policy worker_all on %I for all to monitor_worker using (true) with check (true)', t);
    end loop;
end $$;

create policy hosts_read on hosts for select to monitor_api
    using (uid() is not null and (class = 'pool' or owner_id = uid() or is_admin() or shared));
create policy hosts_add on hosts for insert to monitor_api
    with check (created_by = uid() and owner_id = uid() and status = 'new' and observed_fp is null
                and confirmed_fp is null and (class = 'personal' or is_admin()));
create policy hosts_edit on hosts for update to monitor_api
    using (is_admin() or (class = 'personal' and owner_id = uid()))
    with check (is_admin() or (class = 'personal' and owner_id = uid()));

create function manages(h uuid) returns boolean language sql stable as $$
    select exists (select 1 from monitor.hosts x where x.id = h and (monitor.is_admin()
                   or (x.class = 'personal' and x.owner_id = monitor.uid())))
$$;
create policy keys_read on host_keys for select to monitor_api using (manages(host_id));
create policy keys_add on host_keys for insert to monitor_api with check (manages(host_id) and state = 'pending');
create policy la_read on linux_accounts for select to monitor_api using (user_id = uid() or is_admin());
create policy la_add on linux_accounts for insert to monitor_api
    with check (user_id = uid() and confirmed_by is null and exists (select 1 from hosts h where h.id = host_id));
create policy la_confirm on linux_accounts for update to monitor_api
    using (is_admin()) with check (is_admin() and confirmed_by = uid());
create policy la_drop on linux_accounts for delete to monitor_api using (user_id = uid() or is_admin());
create policy jobs_read on jobs for select to monitor_api using (manages(host_id));
create policy jobs_add on jobs for insert to monitor_api
    with check (requested_by = uid() and status = 'queued' and manages(host_id));
create policy audit_read on audit for select to monitor_api
    using (is_admin() or exists (select 1 from hosts h where h.id = host_id and h.class = 'personal' and h.owner_id = uid()));
create policy audit_add on audit for insert to monitor_api with check (user_id = uid());

-- monitor_api: no read of ciphertext, no write of what only the worker observes, no update of class or owner
grant select, insert on hosts, jobs, audit to monitor_api;
grant update (name, labels, mode, watched_mounts, watched_dirs, project_dir, scheduler, confirmed_fp, shared,
              allow_personal) on hosts to monitor_api;
grant select (id, host_id, purpose, state, public_key, key_id, created_at), insert on host_keys to monitor_api;
grant select, insert, delete on linux_accounts to monitor_api;
grant update (confirmed_by) on linux_accounts to monitor_api;
grant select, insert, update, delete on hosts, host_keys, linux_accounts, jobs to monitor_worker;
grant select, insert on audit to monitor_worker;
grant usage on all sequences in schema monitor to monitor_api, monitor_worker;
revoke all on all functions in schema monitor from public;
grant execute on all functions in schema monitor to monitor_api, monitor_worker;
