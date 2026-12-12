"""Use cases for signing up, signing in and inviting people."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timedelta, timezone

from app.domain import accounts as A
from app.domain.errors import BadInput, Forbidden, Unauthorized
from app.ports import AccountRepository

Clock = Callable[[], datetime]


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class AccountService:
    def __init__(self, repo: AccountRepository, clock: Clock = utcnow) -> None:
        self.repo, self.now = repo, clock
        self._failures: dict[str, list[datetime]] = {}

    def needs_invite(self) -> bool:
        return self.repo.count_users() > 0

    def _start_session(self, user_id: int) -> str:
        token = A.new_secret()
        self.repo.create_session(user_id, A.secret_hash(token), self.now() + timedelta(days=A.SESSION_DAYS))
        return token

    def register(self, username: str, display_name: str, password: str, invite: str | None) -> tuple[str, A.User]:
        name = A.clean_username(username)
        A.check_new_password(password)
        code = A.secret_hash(invite.strip()) if invite and invite.strip() else None
        user = self.repo.create_user(name, A.clean_display_name(display_name, name), A.hash_password(password),
                                     code, self.now())
        return self._start_session(user.id), user

    def _locked(self, username: str) -> bool:
        cutoff = self.now() - timedelta(seconds=A.FAILURE_WINDOW_S)
        recent = [t for t in self._failures.get(username, []) if t > cutoff]
        self._failures[username] = recent
        return len(recent) >= A.MAX_FAILURES

    def login(self, username: str, password: str) -> tuple[str, A.User]:
        name = username.strip().lower()
        if self._locked(name):
            raise Unauthorized("too many wrong passwords; try again in 15 minutes")
        found = self.repo.password_of(name)
        ok = A.verify_password(password, found[1] if found else A.DUMMY_HASH)
        if not (found and ok):
            self._failures.setdefault(name, []).append(self.now())
            raise Unauthorized("wrong username or password")
        self._failures.pop(name, None)
        return self._start_session(found[0].id), found[0]

    def session(self, token: str | None) -> A.Session:
        s = self.repo.session(A.secret_hash(token), self.now()) if token else None
        if s is None:
            raise Unauthorized("not signed in")
        return s

    def confirm_password(self, token: str, password: str) -> None:
        """Typing the password again counts as a fresh sign-in (monitoring asks for one before adding a machine)."""
        s = self.session(token)
        found = self.repo.password_of(s.user.username)
        if not found or not A.verify_password(password, found[1]):
            raise Forbidden("wrong password")
        self.repo.touch_auth(A.secret_hash(token), self.now())

    def change_password(self, who: A.User, old: str, new: str) -> str:
        """Signs out every device and returns a new session for this one."""
        found = self.repo.password_of(who.username)
        if not found or not A.verify_password(old, found[1]):
            raise Forbidden("wrong password")
        A.check_new_password(new)
        self.repo.set_password(who.id, A.hash_password(new))
        return self._start_session(who.id)

    def logout(self, token: str | None) -> None:
        if token:
            self.repo.delete_session(A.secret_hash(token))

    def create_invite(self, who: A.User) -> A.Invite:
        if not who.is_admin:
            raise Forbidden("only an admin can invite people")
        code = A.new_secret()
        expires = self.now() + timedelta(days=A.INVITE_DAYS)
        self.repo.create_invite(who.id, A.secret_hash(code), expires)
        return A.Invite(code=code, expires_at=expires)

    def people(self) -> list[A.Person]:
        return self.repo.people()

    def find(self, username: str) -> A.Person:
        p = self.repo.person(username.strip().lower())
        if p is None:
            raise BadInput("no lab member with that username")
        return p
