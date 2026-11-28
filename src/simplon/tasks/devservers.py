"""The `servers:` block of `deploy:dev-servers` (si#921): a product's dev servers, parsed.

PURE, like `toolchain`'s `_mounts` and `_caches`: it reads a value and either returns the servers or raises
`ValueError` naming the server and the key. The caller turns the error into the refusal. Nothing here starts
a process.

THE FORMS, each the one `toolchain:run` already accepts, none invented:
- `env:` is a mapping NAME -> value, `str()` of the value (`toolchain._env`). The names passed through from
  the caller are `env: { pass: [NAME, ...] }` (`launcherenv.of_command`, si#492), by name, in the order
  written. A `NAME: ~` is refused: `_env` would write the string "None" into the server's environment, and
  a value that looks passed through and is not is the "nothing to do or failed" defect.
- `cwd:` is a plain relative path under the product root (`layout._relative`'s rule), default the root.

`run_group` is the supervisor: every server in its own session (so its process group holds everything it
spawns), its stdout and stderr merged and line-prefixed `[<name>] ` onto `sys.stdout`, and the run ends
when the first server ends or on SIGINT/SIGTERM/SIGHUP. Every group then gets SIGTERM, SIGKILL after the grace
period, and the run waits until each GROUP is empty, not only its leader: a reloader's worker that outlives
the server is still holding the port.
"""
from __future__ import annotations

import os
import posixpath
import re
import selectors
import signal
import subprocess
import sys
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from types import FrameType

from simplon.kernel import log

#: A POSIX variable name, the form `launcherenv` accepts for `pass:`.
_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")

_KEYS = ("argv", "cwd", "port", "env", "prepare")


@dataclass(frozen=True)
class Server:
    """One dev server. `passed` is the names handed through from the caller's environment, by name."""
    name: str
    argv: tuple[str, ...]
    cwd: str
    port: int | None
    env: Mapping[str, str]
    passed: tuple[str, ...]
    prepare: tuple[str, ...]


def parse_servers(raw: object, where: str) -> tuple[Server, ...]:
    """The servers in manifest order. `where` is the command as typed (`deploy dev`); every message starts
    with it, then names the server and the key."""
    if not isinstance(raw, Mapping):
        raise ValueError(f"{where}: `servers:` must be a mapping of server name to its settings, "
                         f"got {type(raw).__name__}")
    if not raw:
        raise ValueError(f"{where}: `servers:` needs at least one server")
    out: list[Server] = []
    ports: dict[int, str] = {}
    for key, body in raw.items():
        name = str(key)
        server = _server(name, body, where)
        if server.port is not None:
            if server.port in ports:
                raise ValueError(f"{where}: {name}: `port` is port {server.port}, which {ports[server.port]} "
                                 f"already declares - two servers cannot listen on one port")
            ports[server.port] = name
        out.append(server)
    return tuple(out)


def _server(name: str, body: object, where: str) -> Server:
    if not isinstance(body, Mapping):
        raise ValueError(f"{where}: {name}: must be a mapping with `argv:`, got {type(body).__name__}")
    for key in body:
        if str(key) not in _KEYS:
            raise ValueError(f"{where}: {name}: unknown key `{key}` - a server takes "
                             f"{', '.join(f'`{k}`' for k in _KEYS)}")
    argv = _words(body.get("argv"), name, "argv", where, required=True)
    prepare = _words(body.get("prepare"), name, "prepare", where, required=False)
    env, passed = _env(body.get("env"), name, where)
    return Server(name=name, argv=argv, cwd=_cwd(body.get("cwd"), name, where),
                  port=_port(body.get("port"), name, where), env=env, passed=passed, prepare=prepare)


def _words(raw: object, name: str, key: str, where: str, *, required: bool) -> tuple[str, ...]:
    if raw is None and not required:
        return ()
    # `prepare: []` says "nothing to prepare". An empty word AFTER the first is a real argument
    # (`cmd --opt ""`); only the program itself cannot be empty.
    if (not isinstance(raw, list) or (required and not raw)
            or not all(isinstance(word, str) for word in raw) or (raw and not raw[0])):
        raise ValueError(f"{where}: {name}: `{key}` must be a{'' if required else ' (possibly empty)'} list "
                         f"of strings starting with the program (one word each, no shell), got {raw!r}")
    return tuple(raw)


def _port(raw: object, name: str, where: str) -> int | None:
    if raw is None:
        return None
    # A bool is an int in Python and `port: true` would read as port 1.
    if isinstance(raw, bool) or not isinstance(raw, int) or not 1 <= raw <= 65535:
        raise ValueError(f"{where}: {name}: `port` must be an integer from 1 to 65535, got {raw!r}")
    return raw


def _cwd(raw: object, name: str, where: str) -> str:
    if raw is None:
        return "."
    path = posixpath.normpath(raw.strip()) if isinstance(raw, str) and raw.strip() else ""
    if (not path or "\\" in path or posixpath.isabs(path) or path == ".." or path.startswith("../")):
        raise ValueError(f"{where}: {name}: `cwd` must be a plain relative path under the product root, "
                         f"got {raw!r}")
    return path


def _env(raw: object, name: str, where: str) -> tuple[dict[str, str], tuple[str, ...]]:
    if raw is None:
        return {}, ()
    if not isinstance(raw, Mapping):
        raise ValueError(f"{where}: {name}: `env` must be a mapping of NAME to value, "
                         f"got {type(raw).__name__}")
    env: dict[str, str] = {}
    passed: list[str] = []
    for key, value in raw.items():
        if str(key) == "pass":
            if not isinstance(value, list):
                raise ValueError(f"{where}: {name}: `env` `pass` must be a list of variable names, "
                                 f"got {type(value).__name__}")
            for var in value:
                if not isinstance(var, str) or not _NAME.match(var):
                    raise ValueError(f"{where}: {name}: `env` `pass` names {var!r}, which is not an "
                                     f"environment variable name")
                if var not in passed:
                    passed.append(var)
        elif value is None:
            raise ValueError(f"{where}: {name}: `env` {key} has no value. To pass the caller's value "
                             f"through, list the name under `env: {{ pass: [{key}] }}`")
        else:
            env[str(key)] = str(value)
    both = sorted(set(env) & set(passed))
    if both:
        raise ValueError(f"{where}: {name}: `env` names {both[0]} both with a value and under `pass`; "
                         f"say it once")
    return env, tuple(passed)


#: Seconds a server's group has between SIGTERM and SIGKILL.
GRACE_S = 5.0

#: Seconds the run waits for a group to empty after SIGKILL before it says so instead of hanging.
_KILL_WAIT_S = 2.0

#: How long one turn of the loop waits for output before it looks at the processes and the signal flag.
_TICK_S = 0.05

#: Read size for a server's output pipe.
_CHUNK = 65536

#: The signals that end the run, and how the last line names them. SIGHUP is here because the servers sit
#: in their own sessions: a closed terminal hangs up only this process, and the servers would be orphaned
#: still holding their ports.
_SIGNAL_WHY = {signal.SIGINT: "Ctrl-C", signal.SIGTERM: "SIGTERM", signal.SIGHUP: "hangup"}


@dataclass(frozen=True)
class Ending:
    """Why the run ended. `server` is the server that ended it, None when a signal did; `rc` the task's exit
    code; `why` a short sentence for the last line."""
    server: str | None
    rc: int
    why: str


class _Running:
    """One started server: its process (whose pid is its process group), and its output pump state."""

    def __init__(self, server: Server, proc: subprocess.Popen[bytes]) -> None:
        self.server = server
        self.proc = proc
        self.pending = b""
        self.open = True

    def group_alive(self) -> bool:
        """True while anything in the server's process group exists. The leader is reaped first, because a
        zombie leader still counts as a member."""
        self.proc.poll()
        try:
            os.killpg(self.proc.pid, 0)
        except ProcessLookupError:
            return False
        except PermissionError:
            # A member this user may not signal still exists (Linux) or only zombies are left (macOS).
            return self.proc.returncode is None
        return True


def run_group(servers: Sequence[Server], root: Path, path_prefix: Path, *,
              grace_s: float = GRACE_S) -> Ending:
    """Start every server, pump their output, and end them all as soon as one ends or SIGINT/SIGTERM/SIGHUP
    arrives. Returns how the run ended; the last line is logged here.

    Must be called on the main thread: it installs SIGINT, SIGTERM and SIGHUP handlers for the run (Ctrl-C
    and a hangup reach only this process, because every server sits in its own session) and restores the
    previous ones on the way out, also when starting a server raises. Whatever was started is ended before
    this returns or raises.
    """
    caught: list[int] = []

    def on_signal(signum: int, _frame: FrameType | None) -> None:
        caught.append(signum)

    previous = {sig: signal.getsignal(sig) for sig in _SIGNAL_WHY}
    for sig in previous:
        signal.signal(sig, on_signal)
    running: list[_Running] = []
    ended: list[str] = []
    selector = selectors.DefaultSelector()
    try:
        for server in servers:
            if caught:
                break
            proc = subprocess.Popen(
                list(server.argv), cwd=root / server.cwd, env=_environment(server, path_prefix),
                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                start_new_session=True)
            entry = _Running(server, proc)
            running.append(entry)
            assert proc.stdout is not None
            selector.register(proc.stdout, selectors.EVENT_READ, entry)
        ending: Ending | None = None
        while ending is None:
            if caught:
                ending = Ending(None, 128 + caught[0], _SIGNAL_WHY[signal.Signals(caught[0])])
                break
            _pump(selector, _TICK_S)
            for entry in running:
                if entry.proc.poll() is not None:
                    ending = _ended_by(entry)
                    break
        # Named now, before the groups are ended: the servers the last line can truthfully say it ended.
        ended = [entry.server.name for entry in running
                 if entry.server.name != ending.server and entry.group_alive()]
    finally:
        try:
            _end_all(running, selector, grace_s)
        finally:
            selector.close()
            for sig, handler in previous.items():
                signal.signal(sig, handler if handler is not None else signal.SIG_DFL)
    if ending.server is None:
        log.info(f"dev servers stopped: {ending.why} (rc {ending.rc})")
    else:
        others = f", so {_names(ended)} {'was' if len(ended) == 1 else 'were'} ended" if ended else ""
        log.error(f"dev servers stopped: {ending.why}{others} (rc {ending.rc})")
    return ending


def _names(names: Sequence[str]) -> str:
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"


def _environment(server: Server, path_prefix: Path) -> dict[str, str]:
    """The caller's environment (which already holds the `passed` names), `path_prefix` first on PATH, the
    manifest's fixed `env` over it."""
    env = dict(os.environ)
    path = env.get("PATH", "")
    env["PATH"] = f"{path_prefix}{os.pathsep}{path}" if path else str(path_prefix)
    env.update(server.env)
    return env


def _ended_by(entry: _Running) -> Ending:
    name, rc = entry.server.name, entry.proc.returncode
    if rc < 0:
        return Ending(name, 128 - rc, f"{name} was ended by {signal.Signals(-rc).name}")
    if rc == 0:
        return Ending(name, 1, f"{name} ended on its own (rc 0)")
    return Ending(name, rc, f"{name} exited with rc {rc}")


def _pump(selector: selectors.BaseSelector, timeout: float) -> None:
    """Copy whatever output is ready, one `[<name>] ` line at a time. A signal arriving during the wait
    only shortens it (PEP 475), so the caller's next look at the flag comes within `timeout`."""
    if not selector.get_map():
        time.sleep(timeout)
        return
    for key, _ in selector.select(timeout):
        entry: _Running = key.data
        chunk = os.read(key.fd, _CHUNK)
        if chunk:
            *lines, entry.pending = (entry.pending + chunk).split(b"\n")
            for line in lines:
                _emit(entry, line)
        else:
            _close(entry, selector)
    sys.stdout.flush()


def _emit(entry: _Running, line: bytes) -> None:
    sys.stdout.write(f"[{entry.server.name}] {line.decode('utf-8', 'replace')}\n")


def _close(entry: _Running, selector: selectors.BaseSelector) -> None:
    """End of a server's output: the partial last line goes out with its prefix, nothing is lost."""
    if not entry.open:
        return
    if entry.pending:
        _emit(entry, entry.pending)
        entry.pending = b""
    entry.open = False
    assert entry.proc.stdout is not None
    selector.unregister(entry.proc.stdout)
    entry.proc.stdout.close()


def _signal_group(entry: _Running, sig: signal.Signals) -> None:
    try:
        os.killpg(entry.proc.pid, sig)
    except ProcessLookupError:
        pass  # the group is already gone: nothing left to end, not an error
    except PermissionError:
        if entry.proc.returncode is None:
            log.warn(f"{entry.server.name}: cannot send {sig.name} to process group {entry.proc.pid}; "
                     f"part of it may outlive the run")


def _end_all(running: Sequence[_Running], selector: selectors.BaseSelector, grace_s: float) -> None:
    """SIGTERM every group still holding a process, keep pumping output while they shut down, SIGKILL
    what is left after `grace_s`, then close the pipes. Never waits unbounded: a group that survives
    SIGKILL is named, not waited on."""
    alive = [entry for entry in running if entry.group_alive()]
    for entry in alive:
        _signal_group(entry, signal.SIGTERM)
    alive = _wait_empty(alive, selector, grace_s)
    for entry in alive:
        _signal_group(entry, signal.SIGKILL)
    for entry in _wait_empty(alive, selector, _KILL_WAIT_S):
        log.warn(f"{entry.server.name}: process group {entry.proc.pid} still exists after SIGKILL")
    # Every writer in the groups is gone; read what they left in the pipes. Bounded, because a process
    # that left its group (its own setsid) may still hold one open.
    deadline = time.monotonic() + _TICK_S * 4
    while selector.get_map() and time.monotonic() < deadline:
        _pump(selector, _TICK_S)
    for entry in running:
        _close(entry, selector)


def _wait_empty(alive: Sequence[_Running], selector: selectors.BaseSelector,
                timeout: float) -> list[_Running]:
    deadline = time.monotonic() + timeout
    left = list(alive)
    while left and time.monotonic() < deadline:
        _pump(selector, _TICK_S)
        left = [entry for entry in left if entry.group_alive()]
    return left
