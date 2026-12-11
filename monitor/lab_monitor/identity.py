"""Who is calling. The website signs a short-lived Ed25519 token; this service holds only the public key, so it can
check identities but not make them."""

from __future__ import annotations

import base64
import time
from dataclasses import dataclass
from uuid import UUID

from authlib.jose import JsonWebToken
from authlib.jose.errors import JoseError

from lab_monitor.config import get_settings

AUDIENCE = "lab-monitor"
AGENT_AUDIENCE = "lab-monitor-agent"
MAX_TTL_S = 120
REAUTH_S = 300   # add, rotate and uninstall need a login this recent


class NotAllowed(Exception):
    pass


@dataclass(frozen=True)
class Caller:
    user_id: UUID
    is_admin: bool = False
    auth_time: int = 0

    def require_recent_login(self, within_s: int = REAUTH_S) -> None:
        if time.time() - self.auth_time > within_s:
            age = f"{within_s // 3600} hours" if within_s >= 7200 else f"{within_s // 60} minutes"
            raise NotAllowed(f"log in again to do this; it needs a login from the last {age}")


def _claims(token: str, audience: str) -> dict:
    key = base64.b64decode(get_settings().identity_public_key)
    if not key:
        raise NotAllowed("identity key is not configured")
    try:
        c = JsonWebToken(["EdDSA"]).decode(token, key)
        now = int(time.time())
        iat, exp, auth = c["iat"], c["exp"], c["auth_time"]
        if any(type(x) is not int for x in (iat, exp, auth)):
            raise NotAllowed("invalid identity token")
        if c["aud"] != audience or exp <= now or iat > now + 5 or exp - iat > MAX_TTL_S or auth > now + 5:
            raise NotAllowed("invalid identity token")
        UUID(c["sub"])
        return dict(c)
    except (JoseError, KeyError, ValueError, TypeError) as e:
        raise NotAllowed("invalid identity token") from e


def verify(token: str, audience: str = AUDIENCE) -> Caller:
    c = _claims(token, audience)
    if not isinstance(c.get("role"), str):
        raise NotAllowed("invalid identity token")
    return Caller(UUID(c["sub"]), c["role"] == "admin", c["auth_time"])


def verify_agent(token: str) -> tuple[Caller, str]:
    """An agent acting for a person: never an admin, never recently logged in, and bound to named model providers."""
    c = _claims(token, AGENT_AUDIENCE)
    if not isinstance(c.get("providers"), str) or not c["providers"]:
        raise NotAllowed("invalid identity token")
    return Caller(UUID(c["sub"])), c["providers"]
