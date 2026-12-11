-- The agent reads one's own project folder and proposes commands (ADR 0047). Reading needs the owner's consent, which
-- names the model providers that will get the text. A proposal is a pending job like any other, always for its own approval.
create table exec_consents (
    host_id     uuid primary key references exec_grants (host_id) on delete cascade,
    owner_id    uuid not null,
    providers   text not null check (length(providers) between 1 and 1000),
    granted_at  timestamptz not null default now()
);
alter table exec_consents enable row level security;
alter table exec_consents force row level security;
create policy consents_own on exec_consents for all to monitor_api using (owner_id = uid())
    with check (owner_id = uid() and exists (select 1 from exec_grants g where g.host_id = exec_consents.host_id
                                             and g.owner_id = uid() and g.revoked_at is null));
grant select, insert, delete on exec_consents to monitor_api;

alter table exec_jobs add column agent boolean not null default false;
alter table exec_jobs add constraint exec_jobs_agent_external check (not agent or external);
alter table exec_jobs drop constraint exec_jobs_kind_check;
alter table exec_jobs add constraint exec_jobs_kind_check
    check (kind in ('run', 'background', 'cancel', 'list_dir', 'read_file', 'search', 'status', 'info'));
create index exec_jobs_agent on exec_jobs (owner_id, session_id) where agent;

create function exec_agent_guard() returns trigger language plpgsql as $$
begin
    if tg_op = 'UPDATE' and new.agent is distinct from old.agent then
        raise exception 'a request never changes' using errcode = 'check_violation';
    end if;
    if tg_op = 'INSERT' and new.agent and not exists (
        select 1 from exec_consents c where c.host_id = new.host_id and c.owner_id = new.owner_id) then
        raise exception 'the owner has not let the agent in' using errcode = 'check_violation';
    end if;
    return new;
end $$;
create trigger exec_agent_guard before insert or update on exec_jobs for each row execute function exec_agent_guard();
revoke all on function exec_agent_guard() from public;
grant execute on function exec_agent_guard() to monitor_api, monitor_exec;
