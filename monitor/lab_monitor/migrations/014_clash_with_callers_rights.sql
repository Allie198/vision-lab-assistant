-- host_class_clash ran with the table owner's rights (a definer function), which the platform forbids. It needs no more rights than
-- its callers: a member's personal host can only clash with a pool host, and every member reads pool hosts (hosts_read);
-- only admins add or edit pool hosts, and they read every host; the worker reads every host. So it runs with the
-- caller's rights now, and the owner's read-everything policy that existed only for it goes.
create or replace function host_class_clash(me uuid, cls text, addrs inet[], fps text[]) returns boolean
    language sql stable security invoker set search_path = monitor, pg_temp as $$
    select exists (
        select 1 from monitor.hosts h
        where h.id <> me and h.class <> cls
          and (h.addresses && addrs or h.observed_fp = any (fps) or h.confirmed_fp = any (fps))
          and not (h.class = 'pool' and h.allow_personal)
          and not (cls = 'pool' and exists (select 1 from monitor.hosts p where p.id = me and p.allow_personal)))
$$;
drop policy if exists guard_read on hosts;
