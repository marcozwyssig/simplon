"""A program at a terminal of its own, and somebody who types (si#1461)."""
import fcntl
import os
import pty
import select
import subprocess
import termios
import time
from collections.abc import Sequence
from pathlib import Path


def _own_terminal() -> None:
    os.setsid()
    fcntl.ioctl(0, termios.TIOCSCTTY, 0)        # so that /dev/tty is this one, and a ^C reaches the program


def at_a_terminal(argv: "Sequence[str]", cwd: Path, env: "dict[str, str]", talk: "Sequence[tuple[str, str | None]]", *,
                  limit: float = 600) -> "tuple[int, str]":
    """Run `argv` and answer each prompt of `talk` in order, None with a Ctrl-C. The exit code, and all that stood on the screen."""
    screen, terminal = pty.openpty()
    try:
        running = subprocess.Popen(argv, cwd=cwd, env=env, stdin=terminal, stdout=terminal, stderr=terminal, preexec_fn=_own_terminal)
    finally:
        os.close(terminal)
    said, read, ahead, until = b"", 0, list(talk), time.monotonic() + limit
    try:
        while True:
            if time.monotonic() > until:
                raise AssertionError(f"no end after {limit:g} s; it said:\n{said.decode(errors='replace')}")
            if select.select([screen], [], [], 1)[0]:
                try:
                    more = os.read(screen, 65536)
                except OSError:                 # Linux says so when the last program let go of the terminal
                    more = b""
                if not more:
                    break
                said += more
            if ahead and (at := said.find(ahead[0][0].encode(), read)) >= 0:
                read = at + len(ahead[0][0].encode())
                answer = ahead.pop(0)[1]
                os.write(screen, b"\x03" if answer is None else f"{answer}\n".encode())
        text = said.decode(errors="replace").replace("\r\n", "\n")
        assert not ahead, f"never asked {ahead[0][0]!r}; it said:\n{text}"
        return running.wait(timeout=60), text
    finally:
        if running.poll() is None:
            running.kill()
            running.wait()
        os.close(screen)
