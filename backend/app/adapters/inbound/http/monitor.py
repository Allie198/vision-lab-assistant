"""/api/monitor/*: a thin pass-through to the monitoring service, as in the old platform.

Only a fixed set of paths and query values is forwarded. Writes must come from this site (no cross-site posts).
"""

from __future__ import annotations

import re
from collections.abc import Callable
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel

from app.domain.accounts import Session
from app.ports import MonitorGateway

PATHS = re.compile(
    r"hosts|hosts/[0-9a-f-]{36}(/(key-line|test|confirm|install-key|history|fill|directories))?"
    r"|jobs/\d{1,18}|alerts(/mute)?|free-gpus"
)
QUERY = {"span": re.compile("24h|7d"), "memory_gb": re.compile(r"[0-9]{1,4}(\.[0-9]{1,2})?"),
         "count": re.compile("[0-9]{1,2}")}
LOCAL = {"localhost", "127.0.0.1", "::1"}
MAX_BODY = 20_000


class MonitorStatus(BaseModel):
    enabled: bool


def _same_origin(request: Request) -> None:
    origin = request.headers.get("origin")
    if origin and urlsplit(origin).netloc != request.headers.get("host"):
        raise HTTPException(403, "cross-site request refused")


def build_monitor_router(monitor: MonitorGateway, who: Callable[..., Session]) -> APIRouter:
    r = APIRouter(prefix="/api/monitor")

    @r.get("/status", response_model=MonitorStatus)
    def status(_: Session = Depends(who)):
        return MonitorStatus(enabled=monitor.enabled)

    @r.api_route("/{path:path}", methods=["GET", "POST", "DELETE"], include_in_schema=False)
    async def forward(path: str, request: Request, s: Session = Depends(who)):
        if not monitor.enabled or not PATHS.fullmatch(path):
            raise HTTPException(404)
        if request.method != "GET":
            _same_origin(request)
        if path.endswith("/install-key"):
            https = request.headers.get("x-forwarded-proto", request.url.scheme) == "https"
            if not https and request.url.hostname not in LOCAL:
                raise HTTPException(403, "a password is accepted only over https")
        query = {k: v for k, v in request.query_params.items() if k in QUERY and QUERY[k].fullmatch(v)}
        body = await request.body()
        if len(body) > MAX_BODY:
            raise HTTPException(413)
        code, content = await monitor.forward(s, request.method, path, query, body)
        return Response(content, code, media_type="application/json")

    return r
