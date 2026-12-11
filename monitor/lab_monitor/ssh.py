"""SSH with the monitoring key only: no password, no agent, no user config, strict host key."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import asyncssh

from lab_monitor.collect.parse import MAX_DOC
from lab_monitor.commands import INSTALL_KEY, SCRIPT, SCRIPTS, MonitoringCommand, once
from lab_monitor.targets import check_address

CONNECT_S = 15
# the same order as OpenSSH, so a person comparing fingerprints sees the key their own ssh shows
HOST_KEYS = ["ssh-ed25519", "ecdsa-sha2-nistp256", "ecdsa-sha2-nistp384", "ecdsa-sha2-nistp521", "rsa-sha2-512",
             "rsa-sha2-256"]


class KeyChanged(Exception):
    """The host presented another key than the one a person confirmed."""

    def __init__(self, fingerprint: str):
        super().__init__("the host key changed")
        self.fingerprint = fingerprint


class Unrestricted(Exception):
    pass


class _Client(asyncssh.SSHClient):
    def __init__(self, expected: str | None):
        self.expected, self.seen = expected, ""

    def validate_host_public_key(self, host: str, addr: str, port: int, key: asyncssh.SSHKey) -> bool:
        self.seen = key.get_fingerprint()
        return self.expected is not None and self.seen == self.expected


def _options(client: _Client, keys: list[Any], user: str, port: int) -> dict[str, Any]:
    return dict(port=port, username=user, client_factory=lambda: client, client_keys=keys or None, known_hosts=b"",
                server_host_key_algs=HOST_KEYS,
                config=None, agent_path=None, password=None, preferred_auth="publickey", gss_host=None,
                connect_timeout=CONNECT_S, login_timeout=CONNECT_S, keepalive_interval=15, keepalive_count_max=3)


async def fingerprint(address: str, port: int) -> str:
    """What the host presents, read before any authentication."""
    client = _Client(None)
    try:
        conn = await asyncssh.connect(check_address(address), **_options(client, [], "probe", port))
        conn.close()
    except asyncssh.HostKeyNotVerifiable:
        pass
    if not client.seen:
        raise ConnectionError("the host presented no key")
    return client.seen


@asynccontextmanager
async def connect(address: str, port: int, user: str, pem: bytes, expected: str) -> AsyncIterator[asyncssh.SSHClientConnection]:
    client = _Client(expected)
    try:
        conn = await asyncssh.connect(check_address(address),
                                      **_options(client, [asyncssh.import_private_key(pem)], user, port))
    except asyncssh.HostKeyNotVerifiable as e:
        raise KeyChanged(client.seen) from e
    async with conn:
        yield conn


class WrongPassword(Exception):
    pass


async def install_key(address: str, port: int, user: str, password: str, expected: str, line: str) -> None:
    """Log in once with the password its owner just typed and add the key line. The host key is checked first, so the
    password never reaches a machine nobody confirmed."""
    client = _Client(expected)
    opts = _options(client, [], user, port) | {
        "client_keys": None, "password": password, "preferred_auth": "password,keyboard-interactive"}
    try:
        conn = await asyncssh.connect(check_address(address), **opts)
    except asyncssh.HostKeyNotVerifiable as e:
        raise KeyChanged(client.seen) from e
    except asyncssh.PermissionDenied:
        raise WrongPassword from None
    async with conn:
        r = await asyncio.wait_for(conn.run(INSTALL_KEY, input=line.encode() + b"\n", encoding=None), 20)
        if r.exit_status != 0:
            raise ConnectionError("the line could not be added")


async def check_restricted(conn: asyncssh.SSHClientConnection) -> None:
    """`true` must not run: if it does, the key was added without its restrictions."""
    # asyncssh sends end-of-input only after some input
    r = await asyncio.wait_for(conn.run("true", input=b"\n", encoding=None), 20)
    if r.exit_status == 0:
        raise Unrestricted


async def documents(conn: asyncssh.SSHClientConnection, cmd: MonitoringCommand, timeout: float,
                    script: bytes = SCRIPT) -> AsyncIterator[bytes]:
    proc = await conn.create_process(cmd.text(), encoding=None, window=MAX_DOC + 65536, stderr=asyncssh.DEVNULL)
    try:
        proc.stdin.write(script)
        proc.stdin.write_eof()
        while True:
            line = await asyncio.wait_for(proc.stdout.readline(), timeout)
            if not line.endswith(b"\n"):
                return
            yield line
    finally:
        proc.close()


async def allowed_script(conn: asyncssh.SSHClientConnection) -> tuple[str, bytes]:
    """The newest of our scripts that the host's key line accepts, and one sample from it."""
    for digest, script in SCRIPTS.items():
        async for raw in documents(conn, once(), 60, script):
            return digest, raw
    raise ValueError("no sample")
