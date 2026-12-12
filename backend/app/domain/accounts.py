"""People, groups, sharing and sign-in rules."""

from __future__ import annotations

import hashlib
import hmac
import re
import secrets
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from app.domain.errors import BadInput

PaperVisibility = Literal["private", "groups", "lab"]
NoteVisibility = Literal["private", "shared"]

USERNAME = re.compile(r"^[a-z0-9][a-z0-9._-]{1,31}$")
MIN_PASSWORD = 10
MAX_PASSWORD = 200
MAX_NAME = 80
SESSION_DAYS = 30
INVITE_DAYS = 7
MAX_FAILURES = 10        # wrong passwords for one username ...
FAILURE_WINDOW_S = 900   # ... within this many seconds lock it for the rest of the window

# The first account keeps the id every machine was added under before accounts existed, so they stay visible.
FIRST_USER_UUID = "00000000-0000-4000-8000-000000000001"

_SCRYPT = {"n": 2**14, "r": 8, "p": 1}


@dataclass(frozen=True)
class User:
    id: int
    uuid: str
    username: str
    display_name: str
    is_admin: bool


@dataclass(frozen=True)
class Session:
    user: User
    auth_at: datetime  # when the password was last typed


@dataclass(frozen=True)
class Person:
    """What others see of a lab member."""

    id: int
    username: str
    display_name: str


@dataclass(frozen=True)
class GroupRef:
    id: int
    name: str


@dataclass(frozen=True)
class GroupSummary:
    id: int
    name: str
    owner_id: int
    members: int
    papers: int
    created_at: datetime


@dataclass(frozen=True)
class FeedItem:
    kind: Literal["paper", "note"]
    at: datetime
    actor: str | None
    paper_id: int
    title: str
    excerpt: str | None


@dataclass(frozen=True)
class Group:
    id: int
    name: str
    owner_id: int
    created_at: datetime
    members: list[Person]
    feed: list[FeedItem]


@dataclass(frozen=True)
class Invite:
    code: str
    expires_at: datetime


def clean_username(raw: str) -> str:
    name = raw.strip().lower()
    if not USERNAME.match(name):
        raise BadInput("username: 2-32 characters, lowercase letters, digits, dot, dash or underscore")
    return name


def clean_display_name(raw: str, fallback: str) -> str:
    return (raw.strip() or fallback)[:MAX_NAME]


def check_new_password(password: str) -> None:
    if len(password) < MIN_PASSWORD:
        raise BadInput(f"password must be at least {MIN_PASSWORD} characters")
    if len(password) > MAX_PASSWORD:
        raise BadInput("password too long")


def clean_group_name(raw: str) -> str:
    name = raw.strip()
    if not name:
        raise BadInput("group name is empty")
    return name[:MAX_NAME]


def check_sharing(visibility: str, group_ids: list[int]) -> None:
    if visibility not in ("private", "groups", "lab"):
        raise BadInput("unknown visibility")
    if visibility == "private" and group_ids:
        raise BadInput("a private paper cannot be posted to groups")
    if visibility == "groups" and not group_ids:
        raise BadInput("choose at least one group")


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, dklen=32, **_SCRYPT)
    return f"scrypt${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        scheme, salt, digest = stored.split("$")
    except ValueError:
        return False
    if scheme != "scrypt":
        return False
    got = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), dklen=32, **_SCRYPT)
    return hmac.compare_digest(got.hex(), digest)


# compared against when the username does not exist, so a wrong name takes as long as a wrong password
DUMMY_HASH = hash_password(secrets.token_hex(8))


def new_secret() -> str:
    return secrets.token_urlsafe(32)


def secret_hash(secret: str) -> str:
    """Sessions and invites are stored only as this hash; a leaked table cannot be used to sign in."""
    return hashlib.sha256(secret.encode()).hexdigest()
