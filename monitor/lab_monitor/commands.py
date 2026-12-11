"""Everything this service can ever send to a host. A command is a script from this repository plus checked words; the
host runs a script only when its SHA-256 is in the key line (ADR 0042)."""

from __future__ import annotations

import hashlib
import ipaddress
import re
from dataclasses import dataclass
from pathlib import Path


def _script(name: str) -> bytes:
    s = (Path(__file__).parent / "collect" / name).read_bytes().replace(b"\r\n", b"\n")
    assert len(s) < 65536 and s.endswith(b"\n") and not s.endswith(b"\n\n")
    return s


SCRIPT = _script("collect.sh")
SCRIPT_HASH = hashlib.sha256(SCRIPT).hexdigest()
# scripts that key lines added earlier allow; a host keeps its old one until its line is renewed
OLD = _script("collect_v1.sh")
SCRIPTS = {SCRIPT_HASH: SCRIPT, hashlib.sha256(OLD).hexdigest(): OLD}
WORD = re.compile(r"[A-Za-z0-9/._][A-Za-z0-9/._-]{0,500}")


@dataclass(frozen=True)
class MonitoringCommand:
    """Only the constructors below make one."""

    words: tuple[str, ...]

    def __post_init__(self) -> None:
        if self.words[:1] not in (("once",), ("sample",), ("dirs",)) or not all(WORD.fullmatch(w) for w in self.words):
            raise ValueError("not a monitoring command")

    def text(self) -> str:
        return " ".join(self.words)


def once() -> MonitoringCommand:
    return MonitoringCommand(("once",))


def sample(seconds: int) -> MonitoringCommand:
    return MonitoringCommand(("sample", str(int(seconds))))


# Puts one line, given on stdin, into the account's authorized_keys. A line with the same key is replaced: sshd uses the
# first match, so an old one would keep the old script. Other lines are kept as they are. The new file is complete before
# it takes the old one's place, with the old one's mode, so a break in between locks nobody out. Sent as is; nothing is
# ever put into it.
INSTALL_KEY = r"""sh -c 'umask 077; IFS= read -r l || exit 1; d="$HOME/.ssh"; f="$d/authorized_keys"
mkdir -p "$d" || exit 1
k=$(printf "%s\n" "$l" | grep -oE "ssh-ed25519 [A-Za-z0-9+/=]{40,}" | head -n 1); [ -n "$k" ] || exit 1
[ -e "$f" ] || : > "$f" || exit 1
f=$(readlink -f "$f") || exit 1; [ -f "$f" ] || exit 1; m=$(stat -c %a "$f") || exit 1
t=$(mktemp "${f%/*}/.lab-monitor.XXXXXX") || exit 1
grep -vF -- "$k" "$f" > "$t"; r=$?
[ "$r" -le 1 ] && printf "%s\n" "$l" >> "$t" && chmod "$m" "$t" && mv -f "$t" "$f"; r=$?
[ "$r" -eq 0 ] || rm -f "$t"; exit $r'"""


def dirs(paths: list[str]) -> MonitoringCommand:
    return MonitoringCommand(("dirs", *paths))


def key_line(public_key: str, source: str) -> str:
    """The complete authorized_keys line: no pty, no forwarding, and only a script with the known hash runs."""
    check = ('s=$(head -c 65536); h=$(printf "%s\\n" "$s" | sha256sum | cut -c1-64); '
             f'[ "$h" = {SCRIPT_HASH} ] || {{ echo refused >&2; exit 99; }}; set -f; '
             'case "$SSH_ORIGINAL_COMMAND" in *[!A-Za-z0-9/._\\ -]*) exit 99;; esac; '
             'exec sh -c "$s" collect $SSH_ORIGINAL_COMMAND')
    opts = "restrict,"
    if source:
        opts += f'from="{ipaddress.ip_address(source)}",'
    escaped = f"sh -c '{check}'".replace('"', '\\"')
    return f'{opts}command="{escaped}" {public_key} lab-monitor'
