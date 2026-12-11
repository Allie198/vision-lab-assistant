"""Settings of the monitoring service (MONITOR_* variables). Nothing is shared with the paper platform."""

from __future__ import annotations

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="MONITOR_", env_file=".env", extra="ignore")

    db_admin_url: str = ""
    db_api_url: str = ""
    db_worker_url: str = ""
    db_api_password: str = ""
    db_worker_password: str = ""
    db_exec_url: str = ""          # stage 2 only
    db_exec_password: str = ""
    db_mcp_url: str = ""           # the read-only tools (ADR 0052)
    db_mcp_password: str = ""
    key: str = ""                  # base64 of 32 bytes; encrypts private keys at rest
    key_id: str = "k1"
    exec_key: str = ""             # base64 of 32 bytes; encrypts execution keys, never the same as key
    decide_login_s: int = 8 * 3600   # ADR 0052: approving a command needs a login this recent
    execution: bool = False        # ADR 0045: commands on personal hosts, owner only
    identity_public_key: str = ""  # base64 of the Ed25519 PEM; the website signs, this service only verifies
    source_address: str = ""       # the address hosts see us from; goes into from= of the key line
    prometheus_url: str = ""       # history; empty turns the charts off
    password_setup: bool = False   # ADR 0043: a typed password may add the key line, once
    # alerts (ADR 0055)
    alert_down_s: int = 180        # no sample for this long: the machine is not answering (samples come every 15 s)
    alert_disk_pct: int = 95       # this full, and
    alert_disk_free_gb: int = 100  # less than this free
    alert_hot_margin: int = 5      # degrees below the card's own slowdown temperature
    alert_hot_c: int = 88          # for a card that does not say its slowdown temperature
    alert_idle_h: int = 4          # memory held this long by processes that compute nothing
    alert_clear_samples: int = 20  # this many fine samples in a row end an alert (5 minutes)
    allowed_ranges: str = ""       # comma-separated CIDRs; empty refuses every target


@lru_cache
def get_settings() -> Settings:
    return Settings()
