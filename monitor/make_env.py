"""Makes the secrets of the monitoring service, next to this file (both files are gitignored): monitor.env for the service,
identity.env (the signing key) for the website's API. Prints no secret and never changes a value that is already there,
except the two halves of the identity key when asked to.

    python apps/monitor/make_env.py --ranges 160.75.52.87/32 [--source ADDRESS]     once
    python apps/monitor/make_env.py --add-missing                                   after an update
    python apps/monitor/make_env.py --rotate-identity                               a new identity key pair
"""

from __future__ import annotations

import argparse
import base64
import ipaddress
import os
import re
import secrets
from pathlib import Path

from cryptography.hazmat.primitives import serialization as ser
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

HERE = Path(__file__).parent
ROLES = ("api", "worker", "exec", "mcp")


def identity() -> tuple[str, str]:
    """-> public half, private half"""
    key = Ed25519PrivateKey.generate()
    pub = key.public_key().public_bytes(ser.Encoding.PEM, ser.PublicFormat.SubjectPublicKeyInfo)
    priv = key.private_bytes(ser.Encoding.PEM, ser.PrivateFormat.PKCS8, ser.NoEncryption())
    return base64.b64encode(pub).decode(), base64.b64encode(priv).decode()


def secret() -> str:
    return base64.b64encode(os.urandom(32)).decode()


def names(text: str) -> dict[str, str]:
    return {m[1]: m[2].strip() for m in re.finditer(r"(?m)^([A-Z0-9_]+)=(.*)$", text)}


def put(path: Path, text: str) -> None:
    """Whole or not at all, readable for this account only where the system knows that."""
    new = path.with_name(path.name + ".new")
    new.touch(mode=0o600)
    new.write_bytes(text.encode())
    os.replace(new, path)


def read(path: Path) -> str:
    return path.read_bytes().decode("utf-8") if path.exists() else ""


def add(text: str, new: dict[str, str]) -> str:
    if text and not text.endswith("\n"):
        text += "\n"
    return text + "".join(f"{k}={v}\n" for k, v in new.items())


def missing(have: dict[str, str]) -> dict[str, str]:
    """What monitor.env still needs. A value that is there stays, also when another one is made to fit it."""
    out: dict[str, str] = {}
    for role in ROLES:
        p, u = f"MONITOR_DB_{role.upper()}_PASSWORD", f"MONITOR_DB_{role.upper()}_URL"
        if u in have and p not in have:
            raise SystemExit(f"{u} is there but {p} is not; add it by hand")
        pw = have.get(p) or secrets.token_hex(24)
        if p not in have:
            out[p] = pw
        if u not in have:
            out[u] = f"postgresql://monitor_{role}:{pw}@db:5432/lab"
    for k in ("MONITOR_KEY", "MONITOR_EXEC_KEY"):
        if k not in have:
            out[k] = secret()
    return out


def add_missing() -> None:
    f = HERE / "monitor.env"
    text = read(f)
    have = names(text)
    if "MONITOR_IDENTITY_PUBLIC_KEY" not in have:
        raise SystemExit("monitor.env is missing or incomplete; make it first (--ranges)")
    new = missing(have)
    if new:
        put(f, add(text, new))
    print("added: " + (", ".join(new) or "nothing, all values are there"))


def rotate_identity() -> None:
    files = {HERE / "monitor.env": "MONITOR_IDENTITY_PUBLIC_KEY", HERE / "identity.env": "MONITOR_IDENTITY_KEY"}
    texts = {f: read(f) for f in files}
    for f, k in files.items():
        if k not in names(texts[f]):
            raise SystemExit(f"{f.name} has no {k}; nothing was changed")
    for (f, k), v in zip(files.items(), identity(), strict=True):
        put(f, "".join(f"{k}={v}\n" if x.startswith(f"{k}=") else x for x in texts[f].splitlines(keepends=True)))
    print("new identity key pair in monitor.env and identity.env; restart the api and every monitor service together")


def main(argv: list[str] | None = None) -> None:
    a = argparse.ArgumentParser()
    a.add_argument("--ranges", help="comma-separated CIDRs that may be contacted")
    a.add_argument("--source", default="", help="the address hosts see this server as (from= in the key line)")
    a.add_argument("--add-missing", action="store_true", help="add values a newer version needs; change none")
    a.add_argument("--rotate-identity", action="store_true", help="replace only the identity key pair")
    args = a.parse_args(argv)
    if args.add_missing or args.rotate_identity:
        if args.add_missing:
            add_missing()
        if args.rotate_identity:
            rotate_identity()
        return
    if not args.ranges:
        a.error("--ranges is required")
    for r in args.ranges.split(","):
        if ipaddress.ip_network(r.strip()).prefixlen == 0:
            raise SystemExit("a range that covers every address is not allowed")
    if args.source:
        ipaddress.ip_address(args.source)
    if (HERE / "monitor.env").exists():
        raise SystemExit("monitor.env exists already; edit MONITOR_ALLOWED_RANGES there, or use --add-missing")
    pub, priv = identity()
    put(HERE / "monitor.env", add("", missing({}) | {"MONITOR_IDENTITY_PUBLIC_KEY": pub, "MONITOR_ALLOWED_RANGES": args.ranges,
                                                     "MONITOR_SOURCE_ADDRESS": args.source}))
    put(HERE / "identity.env", add("", {"MONITOR_URL": "http://monitor-api:8000", "MONITOR_MCP_URL": "http://monitor-mcp:8030/mcp",
                                        "MONITOR_IDENTITY_KEY": priv}))
    print("wrote monitor.env and identity.env")


if __name__ == "__main__":
    main()
