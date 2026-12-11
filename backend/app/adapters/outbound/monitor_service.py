"""MonitorGateway over HTTP to the monitoring service (monitor/lab_monitor).

The service trusts only a short-lived Ed25519 token signed with the key in monitor/identity.env. There is no login in
this project yet, so every request is signed as one local admin. The service still enforces everything else itself.
"""

from __future__ import annotations

import base64
import time

import httpx
from authlib.jose import jwt

from app.domain.errors import SourceUnavailable

AUDIENCE = "lab-monitor"
TTL_S = 60
# The one local person while there are no accounts. Changing it hides the machines added under the old id.
LOCAL_USER = "00000000-0000-4000-8000-000000000001"


def sign(private_key_b64: str, *, now: int | None = None) -> str:
    now = int(time.time()) if now is None else now
    claims = {"sub": LOCAL_USER, "role": "admin", "aud": AUDIENCE, "iat": now, "exp": now + TTL_S,
              # no login exists, so "logged in recently" is always true; the app is reachable only from this computer
              "auth_time": now}
    return jwt.encode({"alg": "EdDSA"}, claims, base64.b64decode(private_key_b64)).decode()


class MonitorService:
    def __init__(self, url: str, private_key_b64: str, client: httpx.AsyncClient | None = None) -> None:
        self.url, self.key = url.rstrip("/"), private_key_b64
        self.enabled = bool(url and private_key_b64)
        self.client = client

    async def forward(self, method: str, path: str, query: dict[str, str], body: bytes) -> tuple[int, bytes]:
        headers = {"authorization": f"Bearer {sign(self.key)}", "content-type": "application/json"}
        try:
            if self.client is not None:
                r = await self.client.request(method, f"{self.url}/{path}", params=query, content=body, headers=headers)
            else:
                async with httpx.AsyncClient(timeout=60) as c:
                    r = await c.request(method, f"{self.url}/{path}", params=query, content=body, headers=headers)
        except httpx.HTTPError as e:
            raise SourceUnavailable("the monitoring service is not running") from e
        # its 401 is about the two services' keys, not about the visitor
        return (502 if r.status_code == 401 else r.status_code), r.content
