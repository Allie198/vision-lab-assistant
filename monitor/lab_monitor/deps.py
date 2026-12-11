"""Who is calling, for every router."""

from __future__ import annotations

from fastapi import Header

from lab_monitor.identity import Caller, verify


def caller(authorization: str = Header(default="")) -> Caller:
    return verify(authorization.removeprefix("Bearer "))
