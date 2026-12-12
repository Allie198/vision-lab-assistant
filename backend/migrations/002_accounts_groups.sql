-- Accounts, groups and who may see which paper and note.
--
-- Visibility is enforced by row-level security, not only by the queries: the backend runs every request as the role
-- vla_app with app.user_id set for that transaction (see adapters/outbound/postgres.py). Sign-in tables (users'
-- passwords, sessions, invites) are never readable by that role.

create table users (
    id bigserial primary key,
    uuid uuid not null unique default gen_random_uuid(),  -- the id the monitoring service knows this person by
    username text not null unique,
    display_name text not null,
    password_hash text not null,
    is_admin boolean not null default false,
    created_at timestamptz not null default now()
);

create table sessions (
    token_hash text primary key,
    user_id bigint not null references users(id) on delete cascade,
    created_at timestamptz not null default now(),
    auth_at timestamptz not null default now(),  -- last time the password was typed (monitoring asks for a recent one)
    expires_at timestamptz not null
);
create index sessions_user on sessions(user_id);

create table invites (
    code_hash text primary key,
    created_by bigint not null references users(id) on delete cascade,
    created_at timestamptz not null default now(),
    expires_at timestamptz not null,
    used_by bigint references users(id) on delete set null,
    used_at timestamptz
);

create table groups (
    id bigserial primary key,
    name text not null,
    owner_id bigint not null references users(id) on delete cascade,
    created_at timestamptz not null default now()
);

create table group_members (
    group_id bigint not null references groups(id) on delete cascade,
    user_id bigint not null references users(id) on delete cascade,
    added_at timestamptz not null default now(),
    primary key (group_id, user_id)
);
create index group_members_user on group_members(user_id);

-- Papers added before accounts existed have no owner; the first account to sign up takes them over.
alter table papers add column owner_id bigint references users(id) on delete set null;
alter table papers add column visibility text not null default 'lab'
    check (visibility in ('private', 'groups', 'lab'));
alter table papers drop constraint papers_arxiv_id_key;
create unique index papers_owner_arxiv on papers(owner_id, arxiv_id);

-- A paper posted to a group: who can see it when visibility = 'groups', and the group's feed in every case.
create table paper_groups (
    paper_id bigint not null references papers(id) on delete cascade,
    group_id bigint not null references groups(id) on delete cascade,
    shared_by bigint references users(id) on delete set null,
    shared_at timestamptz not null default now(),
    primary key (paper_id, group_id)
);
create index paper_groups_group on paper_groups(group_id);

alter table notes add column author_id bigint references users(id) on delete set null;
alter table notes add column visibility text not null default 'shared' check (visibility in ('private', 'shared'));

-- The person this transaction acts for; null outside a request (migrations, reindex).
create function app_uid() returns bigint language sql stable as
$$ select nullif(current_setting('app.user_id', true), '')::bigint $$;

-- Helpers the policies call. SECURITY DEFINER so a policy on one table can look at another without that table's own
-- policy calling back into the first (which Postgres rejects as infinite recursion).
create function is_member(gid bigint) returns boolean language sql stable security definer set search_path = public as
$$ select exists (select 1 from group_members where group_id = gid and user_id = app_uid()) $$;

create function owns_group(gid bigint) returns boolean language sql stable security definer set search_path = public as
$$ select exists (select 1 from groups where id = gid and owner_id = app_uid()) $$;

create function owns_paper(pid bigint) returns boolean language sql stable security definer set search_path = public as
$$ select exists (select 1 from papers where id = pid and owner_id = app_uid()) $$;

create function can_see_paper(pid bigint) returns boolean language sql stable security definer
set search_path = public as
$$ select exists (
     select 1 from papers p where p.id = pid and (
       p.visibility = 'lab' or p.owner_id = app_uid()
       or (p.visibility = 'groups' and exists (
             select 1 from paper_groups pg join group_members m on m.group_id = pg.group_id
             where pg.paper_id = p.id and m.user_id = app_uid())))) $$;

do $$ begin
    if not exists (select 1 from pg_roles where rolname = 'vla_app') then
        create role vla_app nologin;
    end if;
end $$;
grant vla_app to current_user;
grant usage on schema public to vla_app;
grant select, insert, update, delete on papers, chunks, notes, groups, group_members, paper_groups to vla_app;
grant select (id, uuid, username, display_name, is_admin) on users to vla_app;
grant usage, select on all sequences in schema public to vla_app;

alter table papers enable row level security;
-- written out instead of can_see_paper(id): the function cannot see a row its own statement is inserting
create policy papers_read on papers for select using (
    visibility = 'lab' or owner_id = app_uid()
    or (visibility = 'groups' and exists (
          select 1 from paper_groups pg where pg.paper_id = papers.id and is_member(pg.group_id))));
create policy papers_add on papers for insert with check (owner_id = app_uid());
create policy papers_change on papers for update using (owner_id = app_uid()) with check (owner_id = app_uid());
create policy papers_remove on papers for delete using (owner_id = app_uid());

alter table chunks enable row level security;
create policy chunks_read on chunks for select using (can_see_paper(paper_id));
create policy chunks_add on chunks for insert with check (owns_paper(paper_id));

alter table notes enable row level security;
create policy notes_read on notes for select using (
    author_id = app_uid() or (visibility = 'shared' and can_see_paper(paper_id)));
create policy notes_add on notes for insert with check (author_id = app_uid() and can_see_paper(paper_id));
create policy notes_remove on notes for delete using (author_id = app_uid() or owns_paper(paper_id));

alter table groups enable row level security;
create policy groups_read on groups for select using (owner_id = app_uid() or is_member(id));
create policy groups_add on groups for insert with check (owner_id = app_uid());
create policy groups_change on groups for update using (owner_id = app_uid()) with check (owner_id = app_uid());
create policy groups_remove on groups for delete using (owner_id = app_uid());

alter table group_members enable row level security;
create policy members_read on group_members for select using (is_member(group_id) or owns_group(group_id));
create policy members_add on group_members for insert with check (owns_group(group_id));
create policy members_remove on group_members for delete using (owns_group(group_id) or user_id = app_uid());

alter table paper_groups enable row level security;
create policy shared_read on paper_groups for select using (is_member(group_id) or owns_paper(paper_id));
create policy shared_add on paper_groups for insert with check (
    owns_paper(paper_id) and is_member(group_id) and shared_by = app_uid());
create policy shared_remove on paper_groups for delete using (owns_paper(paper_id) or owns_group(group_id));
