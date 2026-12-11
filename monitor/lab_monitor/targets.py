"""Which addresses may be contacted. A name is resolved once, every address must be inside the configured ranges, and
connections go to the stored address, so a name that later points elsewhere changes nothing."""

from __future__ import annotations

import ipaddress
import re
import socket

from lab_monitor.config import get_settings

HOST = re.compile(r"[A-Za-z0-9][A-Za-z0-9.:-]{0,252}")


class Refused(ValueError):
    pass


def check_address(address: str) -> str:
    ip = ipaddress.ip_address(address)
    mapped = getattr(ip, "ipv4_mapped", None)
    ip = mapped or ip
    for text in get_settings().allowed_ranges.split(","):
        if text.strip():
            net = ipaddress.ip_network(text.strip())
            if net.prefixlen == 0:
                raise Refused("a range that covers every address is not allowed")
            if ip.version == net.version and ip in net:
                return str(ip)
    raise Refused("this address is outside the lab's ranges")


def resolve(host: str) -> list[str]:
    if not HOST.fullmatch(host):
        raise Refused("not a valid host name or address")
    try:
        found = sorted({str(x[4][0]) for x in socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)})
    except OSError as e:
        raise Refused("this name cannot be resolved") from e
    if len(found) > 16:
        raise Refused("this name has too many addresses")
    return [check_address(a) for a in found]
