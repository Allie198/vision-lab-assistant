"""Monitoring keys: made here, stored encrypted, never returned, logged or shown. Only the worker role can read the
ciphertext."""

from __future__ import annotations

import base64
import os
from uuid import UUID

from cryptography.hazmat.primitives import serialization as ser
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from lab_monitor.config import get_settings
from lab_monitor.db import Conn


def _key() -> bytes:
    key = base64.b64decode(get_settings().key)
    if len(key) != 32:
        raise RuntimeError("MONITOR_KEY must be base64 of exactly 32 bytes")
    return key


def _aad(host_id: UUID, public_key: str) -> bytes:
    return f"monitoring:{host_id}:{public_key}".encode()


def create(c: Conn, host_id: UUID) -> str:
    """Store a pending monitoring key for the host and return its public half only."""
    priv = Ed25519PrivateKey.generate()
    pub = priv.public_key().public_bytes(ser.Encoding.OpenSSH, ser.PublicFormat.OpenSSH).decode()
    pem = priv.private_bytes(ser.Encoding.PEM, ser.PrivateFormat.OpenSSH, ser.NoEncryption())
    nonce = os.urandom(12)
    c.execute("insert into host_keys (host_id, public_key, key_id, ciphertext) values (%s, %s, %s, %s)",
              (host_id, pub, get_settings().key_id, nonce + AESGCM(_key()).encrypt(nonce, pem, _aad(host_id, pub))))
    return pub


def load_private(c: Conn, host_id: UUID, state: str = "active") -> bytes:
    """Worker only: the API role has no right to read the ciphertext column."""
    r = c.execute("select public_key, key_id, ciphertext from host_keys where host_id = %s and state = %s",
                  (host_id, state)).fetchone()
    if r is None:
        raise LookupError("no such key")
    if r["key_id"] != get_settings().key_id:
        raise RuntimeError("this key was stored with another MONITOR_KEY")
    blob = bytes(r["ciphertext"])
    return AESGCM(_key()).decrypt(blob[:12], blob[12:], _aad(host_id, r["public_key"]))
