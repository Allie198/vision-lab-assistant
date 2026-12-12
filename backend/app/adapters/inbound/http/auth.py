"""Signing in and out, invites, lab members and groups.

The session lives in an HttpOnly cookie. Writes from another site are refused by `same_site_only` (main.py), and the
cookie is SameSite=Lax, so a page elsewhere cannot act for a signed-in person.
"""

from __future__ import annotations

from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from app.application.accounts import AccountService
from app.application.groups import GroupService
from app.domain.accounts import MAX_NAME, MAX_PASSWORD, Group, GroupSummary, Invite, Person, Session, User

COOKIE = "vla_session"
SAFE = {"GET", "HEAD", "OPTIONS"}


class RegisterIn(BaseModel):
    username: str = Field(max_length=32)
    display_name: str = Field("", max_length=MAX_NAME)
    password: str = Field(max_length=MAX_PASSWORD)
    invite: str | None = Field(None, max_length=200)


class LoginIn(BaseModel):
    username: str = Field(max_length=64)
    password: str = Field(max_length=MAX_PASSWORD)


class PasswordIn(BaseModel):
    password: str = Field(max_length=MAX_PASSWORD)


class ChangePasswordIn(BaseModel):
    old: str = Field(max_length=MAX_PASSWORD)
    new: str = Field(max_length=MAX_PASSWORD)


class AuthStatus(BaseModel):
    user: User | None
    needs_invite: bool


class Ok(BaseModel):
    ok: bool = True


class GroupIn(BaseModel):
    name: str = Field(max_length=MAX_NAME)


class MemberIn(BaseModel):
    username: str = Field(max_length=64)


class Removed(BaseModel):
    removed: int


async def same_site_only(request: Request, call_next):
    """Refuses writes whose Origin is another site, before any route runs."""
    origin = request.headers.get("origin")
    if request.method not in SAFE and origin and urlsplit(origin).netloc != request.headers.get("host"):
        return JSONResponse({"detail": "cross-site request refused"}, status_code=403)
    return await call_next(request)


def build_auth(accounts: AccountService, groups: GroupService, secure_cookie: bool):
    """-> (router, dependency that gives the signed-in Session or answers 401)."""

    def who(request: Request) -> Session:
        return accounts.session(request.cookies.get(COOKIE))


    def set_cookie(response: Response, token: str) -> None:
        response.set_cookie(COOKIE, token, max_age=30 * 86400, httponly=True, samesite="lax",
                            secure=secure_cookie, path="/")

    r = APIRouter(prefix="/api")

    @r.get("/auth/status", response_model=AuthStatus)
    def status(request: Request):
        token = request.cookies.get(COOKIE)
        try:
            user = accounts.session(token).user if token else None
        except PermissionError:
            user = None
        return AuthStatus(user=user, needs_invite=accounts.needs_invite())

    @r.post("/auth/register", response_model=User)
    def register(body: RegisterIn, response: Response):
        token, user = accounts.register(body.username, body.display_name, body.password, body.invite)
        set_cookie(response, token)
        return user

    @r.post("/auth/login", response_model=User)
    def login(body: LoginIn, response: Response):
        token, user = accounts.login(body.username, body.password)
        set_cookie(response, token)
        return user

    @r.post("/auth/logout", response_model=Ok)
    def logout(request: Request, response: Response):
        accounts.logout(request.cookies.get(COOKIE))
        response.delete_cookie(COOKIE, path="/")
        return Ok()

    @r.post("/auth/confirm", response_model=Ok)
    def confirm(body: PasswordIn, request: Request):
        accounts.confirm_password(request.cookies.get(COOKIE) or "", body.password)
        return Ok()

    @r.post("/auth/password", response_model=Ok)
    def change_password(body: ChangePasswordIn, response: Response, s: Session = Depends(who)):
        set_cookie(response, accounts.change_password(s.user, body.old, body.new))
        return Ok()

    @r.post("/invites", response_model=Invite)
    def invite(s: Session = Depends(who)):
        return accounts.create_invite(s.user)

    @r.get("/people", response_model=list[Person])
    def people(_: Session = Depends(who)):
        return accounts.people()

    @r.get("/groups", response_model=list[GroupSummary])
    def my_groups(s: Session = Depends(who)):
        return groups.mine(s.user.id)

    @r.post("/groups", response_model=Group)
    def create_group(body: GroupIn, s: Session = Depends(who)):
        return groups.create(s.user.id, body.name)

    @r.get("/groups/{group_id}", response_model=Group)
    def get_group(group_id: int, s: Session = Depends(who)):
        return groups.get(s.user.id, group_id)

    @r.patch("/groups/{group_id}", response_model=Group)
    def rename_group(group_id: int, body: GroupIn, s: Session = Depends(who)):
        return groups.rename(s.user.id, group_id, body.name)

    @r.delete("/groups/{group_id}", response_model=Removed)
    def delete_group(group_id: int, s: Session = Depends(who)):
        groups.delete(s.user.id, group_id)
        return Removed(removed=group_id)

    @r.post("/groups/{group_id}/members", response_model=Group)
    def add_member(group_id: int, body: MemberIn, s: Session = Depends(who)):
        return groups.add_member(s.user.id, group_id, accounts.find(body.username))

    @r.delete("/groups/{group_id}/members/{user_id}", response_model=Removed)
    def remove_member(group_id: int, user_id: int, s: Session = Depends(who)):
        groups.remove_member(s.user.id, group_id, user_id)
        return Removed(removed=user_id)

    return r, who
