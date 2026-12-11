-- ADR 0052: only its owner confirms the key of a personal machine, and nobody registers a root login.
create function hosts_owner_guard() returns trigger language plpgsql as $$
begin
    if tg_op = 'INSERT' and new.ssh_user in ('root', 'toor') then
        raise exception 'a root login is not used for monitoring' using errcode = 'check_violation';
    end if;
    if tg_op = 'UPDATE' and current_user = 'monitor_api' and new.class = 'personal'
       and new.confirmed_fp is distinct from old.confirmed_fp and new.owner_id is distinct from uid() then
        raise exception 'only its owner confirms the key of a personal machine' using errcode = 'insufficient_privilege';
    end if;
    return new;
end $$;
create trigger hosts_owner_guard before insert or update of confirmed_fp on hosts for each row execute function hosts_owner_guard();
revoke all on function hosts_owner_guard() from public;
grant execute on function hosts_owner_guard() to monitor_api, monitor_worker;
