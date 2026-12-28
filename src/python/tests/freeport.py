"""A port for something a test starts a moment later. Not the kernel's own choice (`bind` to 0): that lies in the range every outgoing
connection of the machine takes its port from, and one took it before the container was there (si#1433)."""
from __future__ import annotations

import random
import socket
from contextlib import closing
from pathlib import Path

_RANGE = Path("/proc/sys/net/ipv4/ip_local_port_range")
_given: set[int] = set()


def free() -> int:
    """A port below that range which nothing listens on now and which this process has not been given yet."""
    first = int(_RANGE.read_text().split()[0]) if _RANGE.is_file() else 32768
    for port in random.sample(range(min(20000, first - 10000), first), 200):
        if port in _given:
            continue
        with closing(socket.socket()) as probe:
            try:
                probe.bind(("0.0.0.0", port))
            except OSError:
                continue
        _given.add(port)
        return port
    raise RuntimeError(f"no free port below {first}")
