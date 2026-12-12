"""Sign-in data: users' password hashes, sessions and invites. Never readable by the request role (see postgres.py)."""

from __future__ import annotations

from datetime import datetime

from psycopg import errors as pg

from app.domain.accounts import FIRST_USER_UUID, Person, Session, User
from app.domain.errors import BadInput

SIGNUP_LOCK = 7_340_212  # so two people signing up at once cannot both become the first admin
USER_COLS = "u.id, u.uuid::text as uuid, u.username, u.display_name, u.is_admin"


class AccountsMixin:
    def count_users(self) -> int:
        with self._system() as c:
            return c.execute("select count(*) as n from users").fetchone()["n"]

    def create_user(self, username: str, display_name: str, password_hash: str, invite_hash: str | None,
                    now: datetime) -> User:
        with self._system() as c:
            c.execute("select pg_advisory_xact_lock(%s)", (SIGNUP_LOCK,))
            first = c.execute("select not exists (select 1 from users) as first").fetchone()["first"]
            if not first:
                if invite_hash is None:
                    raise BadInput("an invite code is needed to sign up")
                ok = c.execute(
                    "select 1 from invites where code_hash = %s and used_by is null and expires_at > %s for update",
                    (invite_hash, now),
                ).fetchone()
                if ok is None:
                    raise BadInput("this invite code is not valid or was already used")
            try:
                with c.transaction():
                    row = c.execute(
                        "insert into users as u (uuid, username, display_name, password_hash, is_admin) "
                        f"values (coalesce(%s::uuid, gen_random_uuid()), %s, %s, %s, %s) returning {USER_COLS}",
                        (FIRST_USER_UUID if first else None, username, display_name, password_hash, first),
                    ).fetchone()
            except pg.UniqueViolation as e:
                raise BadInput("that username is taken") from e
            if first:
                # papers and notes from before accounts existed belong to the first person
                c.execute("update papers set owner_id = %s where owner_id is null", (row["id"],))
                c.execute("update notes set author_id = %s where author_id is null", (row["id"],))
            else:
                c.execute("update invites set used_by = %s, used_at = %s where code_hash = %s",
                          (row["id"], now, invite_hash))
            return User(**row)

    def password_of(self, username: str) -> tuple[User, str] | None:
        with self._system() as c:
            r = c.execute(f"select {USER_COLS}, u.password_hash from users u where u.username = %s",
                          (username,)).fetchone()
        if r is None:
            return None
        h = r.pop("password_hash")
        return User(**r), h

    def set_password(self, user_id: int, password_hash: str) -> None:
        with self._system() as c:
            c.execute("update users set password_hash = %s where id = %s", (password_hash, user_id))
            c.execute("delete from sessions where user_id = %s", (user_id,))

    def create_session(self, user_id: int, token_hash: str, expires_at: datetime) -> None:
        with self._system() as c:
            c.execute("delete from sessions where user_id = %s and expires_at < now()", (user_id,))
            c.execute("insert into sessions(token_hash, user_id, expires_at) values (%s, %s, %s)",
                      (token_hash, user_id, expires_at))

    def session(self, token_hash: str, now: datetime) -> Session | None:
        with self._system() as c:
            r = c.execute(
                f"select {USER_COLS}, s.auth_at from sessions s join users u on u.id = s.user_id "
                "where s.token_hash = %s and s.expires_at > %s", (token_hash, now),
            ).fetchone()
        if r is None:
            return None
        auth_at = r.pop("auth_at")
        return Session(user=User(**r), auth_at=auth_at)

    def touch_auth(self, token_hash: str, now: datetime) -> None:
        with self._system() as c:
            c.execute("update sessions set auth_at = %s where token_hash = %s", (now, token_hash))

    def delete_session(self, token_hash: str) -> None:
        with self._system() as c:
            c.execute("delete from sessions where token_hash = %s", (token_hash,))

    def create_invite(self, user_id: int, code_hash: str, expires_at: datetime) -> None:
        with self._system() as c:
            c.execute("insert into invites(code_hash, created_by, expires_at) values (%s, %s, %s)",
                      (code_hash, user_id, expires_at))

    def people(self) -> list[Person]:
        with self._system() as c:
            return [Person(**r) for r in c.execute(
                "select id, username, display_name from users order by lower(display_name)")]

    def person(self, username: str) -> Person | None:
        with self._system() as c:
            r = c.execute("select id, username, display_name from users where username = %s",
                          (username,)).fetchone()
        return Person(**r) if r else None
