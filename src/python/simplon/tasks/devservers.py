"""`deploy:dev-servers` (si#921): a product's dev servers, parsed, supervised as one group, and the command body.

`parse_servers` is PURE, like `toolchain`'s `_mounts` and `declared_caches`: it reads a value and either returns the
servers or raises `ValueError` naming the server and the key. The body turns the error into the refusal.
The parser starts no process.

THE FORMS, each the one `toolchain:run` already accepts, none invented:
- `env:` is a mapping NAME -> value, `str()` of the value (`toolchain._env`). The names passed through from
  the caller are `env: { pass: [NAME, ...] }` (`launcherenv.of_command`, si#492), by name, in the order
  written. A `NAME: ~` is refused: `_env` would write the string "None" into the server's environment, and
  a value that looks passed through and is not is the "nothing to do or failed" defect.
- `cwd:` is a plain relative path under the product root (`layout._relative`'s rule), default the root.
- `ready:` is `{ http: <url> }` (si#934): the URL must answer 200 once after start, within `READY_WITHIN_S`.
- `venv:` is `{ path: <dir>, requirements: <file> }` (si#881), both plain relative paths under the server's
  `cwd`: the server's own Python venv, which `pyvenv.ensure_venv` builds (and rebuilds when it moved with
  its repository, si#717), into which the requirements are installed whenever their content changed, and
  whose `bin/` goes first on the server's PATH, so `argv: [python, wsgi.py]` is that venv's python.

`run_group` is the supervisor: every server in its own session (so its process group holds everything it
spawns), its stdout and stderr merged and line-prefixed `[<name>] ` onto `sys.stdout`, and the run ends
when the first server ends or on SIGINT/SIGTERM/SIGHUP. Every group then gets SIGTERM, SIGKILL after the grace
period, and the run waits until each GROUP is empty, not only its leader: a reloader's worker that outlives
the server is still holding the port.

READINESS (si#934), once, right after every server started: a live process group is not a serving server
(uvicorn's `--reload` parent outlives a worker that died at import). A server with `ready:` is knocked on
through `kernel.waits.await_http`, the one prober, until it answers 200 or `READY_WITHIN_S` seconds after
the start have passed; output is pumped meanwhile, and a server that ends or a signal during the wait ends
the run as it would have anyway. One not ready in time ends the group with rc 1, naming it and the last
probe result. A server without `ready:` is said once to have no readiness check: nothing checked is not
"ready".

`dev_servers` is the command body. Its order is the refusal order: the container route, a non-local environment,
a missing `cwd`, every `venv:` (a failed pip install is pip's rc, nothing starts), a program that is missing
(or, for a known toolchain program, does not run), then every `prepare` (under the same supervisor, as a
one-member group), then `ports.free` for every declared port, then the group. Each refusal is a
`TaskRefused` naming the command; a Ctrl-C before the group is rc 130, never a refusal's 1.

`DevServersBackend` is `backend: dev-servers` (si#881, Marco 2026-12-08, option A): the same servers declared
on the environment as `servers:`, reached with `deploy <env> up local`, and run by the same body from the
container route on. Running the source tree IS a deployment of the development environment, so it sits
under `deploy` and not under `support`. It runs in the foreground until stopped, so `down` has nothing to
remove and says so with rc 0, and a published version is refused: there is nothing from a registry here.
"""
from __future__ import annotations

import errno
import os
import posixpath
import re
import selectors
import shlex
import shutil
import signal
import subprocess
import sys
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from types import FrameType

import click
import typer

from simplon.adapters import hostinstall, instancerecord, ports, pyvenv, tools
from simplon.kernel import log, waits
from simplon.kernel.run import run, stream
from simplon.manifest import context, environments
from simplon.manifest.context import TaskRefused
from simplon.manifest.deployment import Version
from simplon.manifest.environments import Environment
from simplon.tasks import unittests

#: A POSIX variable name, the form `launcherenv` accepts for `pass:`.
_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")

_KEYS = ("argv", "cwd", "port", "env", "prepare", "ready", "venv")

#: The file inside a server's venv recording the digest of the requirements it was installed from (si#881).
VENV_STAMP = "simplon-dev-requirements.sha256"


@dataclass(frozen=True)
class Venv:
    """A server's own venv: its directory and the requirements file installed into it, both relative to the
    server's `cwd`."""
    path: str
    requirements: str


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
    #: The URL that must answer 200 once the server started, None for no readiness check.
    ready: str | None = None
    #: The server's own venv, None for none.
    venv: Venv | None = None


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
                  port=_port(body.get("port"), name, where), env=env, passed=passed, prepare=prepare,
                  ready=_ready(body.get("ready"), name, where), venv=_venv(body.get("venv"), name, where))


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


def _ready(raw: object, name: str, where: str) -> str | None:
    if raw is None:
        return None
    url = raw.get("http") if isinstance(raw, Mapping) and [str(key) for key in raw] == ["http"] else None
    if not isinstance(url, str) or not url.startswith(("http://", "https://")):
        raise ValueError(f"{where}: {name}: `ready` must be `{{ http: <url> }}` with an http:// or https:// "
                         f"URL that answers 200 once the server is up, got {raw!r}")
    return url


def _cwd(raw: object, name: str, where: str) -> str:
    if raw is None:
        return "."
    path = _relative(raw)
    # Held inside the product because a server's `venv:` hangs off its `cwd`, and `pyvenv.ensure_venv` deletes
    # the venv it rebuilds: see `_venv` (Marco 2026-12-23, si#1313).
    if not path:
        raise ValueError(f"{where}: {name}: `cwd` must be a plain relative path under the product root, "
                         f"got {raw!r}")
    return path


def _relative(raw: object) -> str:
    """`raw` normalised when it is a plain relative path that stays under where it starts, else ""."""
    path = posixpath.normpath(raw.strip()) if isinstance(raw, str) and raw.strip() else ""
    if (not path or "\\" in path or posixpath.isabs(path) or path == ".." or path.startswith("../")):
        return ""
    return path


def _venv(raw: object, name: str, where: str) -> Venv | None:
    if raw is None:
        return None
    keys = sorted(str(key) for key in raw) if isinstance(raw, Mapping) else []
    path = _relative(raw.get("path")) if isinstance(raw, Mapping) else ""
    requirements = _relative(raw.get("requirements")) if isinstance(raw, Mapping) else ""
    # Both paths stay under the server's `cwd` because `pyvenv.ensure_venv` DELETES a venv that is not healthy
    # before it rebuilds it, and `_provision`'s guard protects only a directory that is no venv: a path that left
    # the product could delete another project's venv (Marco 2026-12-23, si#1313).
    if keys != ["path", "requirements"] or not path or not requirements:
        raise ValueError(f"{where}: {name}: `venv` must be `{{ path: <dir>, requirements: <file> }}`, both plain "
                         f"relative paths under the server's `cwd`, got {raw!r}")
    return Venv(path=path, requirements=requirements)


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


#: Seconds after the start within which every server with `ready:` must answer 200 (si#934). One kernel
#: default, not a per-server key: biz-cockpit's first start, which syncs its venv, measured ~38 s (PR #929).
READY_WITHIN_S = 60.0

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
#: still holding their ports. Only where it exists: Windows has no SIGHUP, and this line is read at import,
#: so naming it unconditionally ended every command of every product there before any of it ran.
_SIGNAL_WHY = {signal.SIGINT: "Ctrl-C", signal.SIGTERM: "SIGTERM",
               **({signal.SIGHUP: "hangup"} if hasattr(signal, "SIGHUP") else {})}


@dataclass(frozen=True)
class Ending:
    """Why the run ended. `server` is the server that ended it, None when a signal did; `rc` the command's exit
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
              grace_s: float = GRACE_S, where: str = "deploy:dev-servers",
              ready_within_s: float | None = None) -> Ending:
    """Start every server, pump their output, and end them all as soon as one ends or SIGINT/SIGTERM/SIGHUP
    arrives. Returns how the run ended; the last line is logged here.

    Must be called on the main thread: it installs SIGINT, SIGTERM and SIGHUP handlers for the run (Ctrl-C
    and a hangup reach only this process, because every server sits in its own session) and restores the
    previous ones on the way out, also when starting a server raises. Whatever was started is ended before
    this returns or raises. A server the system cannot start (a missing `#!` interpreter, a file that is
    neither a binary nor a script, no execute permission) is a `TaskRefused` starting with `where`.
    Every `ready:` is awaited once after the start, within `ready_within_s` (`READY_WITHIN_S` when None).
    """
    within_s = READY_WITHIN_S if ready_within_s is None else ready_within_s
    ending, ended, _ = _supervise(servers, root, path_prefix, grace_s, where, within_s)
    if ending.server is None:
        log.info(f"dev servers stopped: {ending.why} (rc {ending.rc})")
    else:
        others = f", so {_names(ended)} {'was' if len(ended) == 1 else 'were'} ended" if ended else ""
        log.error(f"dev servers stopped: {ending.why}{others} (rc {ending.rc})")
    return ending


def _supervise(servers: Sequence[Server], root: Path, path_prefix: Path, grace_s: float, where: str,
               ready_within_s: float | None) -> tuple[Ending, list[str], int | None]:
    """`run_group` without its last line, so a `prepare` runs under the same supervisor as a one-member
    group: how the run ended, the other servers it ended, and the ending process's own return code (None
    when a signal ended the run): a prepare's success is that code being 0, never the `Ending`'s rc, which
    is 1 for a server that exited with rc 0. `ready_within_s` None skips the readiness check (a prepare
    is not a server)."""
    caught: list[int] = []

    def on_signal(signum: int, _frame: FrameType | None) -> None:
        caught.append(signum)

    previous = {sig: signal.getsignal(sig) for sig in _SIGNAL_WHY}
    for sig in previous:
        signal.signal(sig, on_signal)
    running: list[_Running] = []
    ended: list[str] = []
    returncode: int | None = None
    selector = selectors.DefaultSelector()
    try:
        for server in servers:
            if caught:
                break
            env = _environment(server, root, path_prefix)
            try:
                proc = subprocess.Popen(
                    list(server.argv), cwd=root / server.cwd, env=env,
                    stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                    start_new_session=True)
            except OSError as exc:
                # The probe saw an executable file; exec still failed. Left alone, Python says "No such
                # file or directory: './serve.sh'" about a file that exists. The `finally` below ends what
                # already started.
                raise TaskRefused(_cannot_start(server, root, env, exc, where)) from exc
            entry = _Running(server, proc)
            running.append(entry)
            assert proc.stdout is not None
            selector.register(proc.stdout, selectors.EVENT_READ, entry)
        ending: Ending | None = None
        if ready_within_s is not None and not caught:
            ending = _await_ready(running, selector, caught, ready_within_s)
        not_ready = ending is not None
        while ending is None:
            if caught:
                ending = Ending(None, 128 + caught[0], _SIGNAL_WHY[signal.Signals(caught[0])])
                break
            _pump(selector, _TICK_S)
            for entry in running:
                if entry.proc.poll() is not None:
                    ending, returncode = _ended_by(entry), entry.proc.returncode
                    break
        # Named now, before the groups are ended: the servers the last line can truthfully say it ended.
        # A server that was not ready is still running and is ended with the others.
        ended = [entry.server.name for entry in running
                 if (not_ready or entry.server.name != ending.server) and entry.group_alive()]
    finally:
        try:
            _end_all(running, selector, grace_s)
        finally:
            selector.close()
            for sig, handler in previous.items():
                signal.signal(sig, handler if handler is not None else signal.SIG_DFL)
    return ending, ended, returncode


class _Interrupted(Exception):
    """A server ended or a signal arrived during the readiness wait: the supervisor's loop takes it from
    there, exactly as it would have without the wait."""


def _await_ready(running: Sequence[_Running], selector: selectors.BaseSelector, caught: Sequence[int],
                 within_s: float) -> Ending | None:
    """Knock on every `ready:` URL in manifest order, each against one deadline `within_s` after the start,
    so the order costs no server any budget. None when every server with `ready:` answered (or the wait was
    interrupted); otherwise the ending naming the first server that did not, and the last probe result."""
    deadline = time.monotonic() + within_s

    def wait(seconds: float) -> None:
        until = time.monotonic() + seconds
        while True:
            if caught or any(entry.proc.poll() is not None for entry in running):
                raise _Interrupted
            if time.monotonic() >= until:
                return
            _pump(selector, _TICK_S)

    # Said first, so a run that ends on another server's readiness still said what it did not check.
    for entry in running:
        if entry.server.ready is None:
            log.info(f"{entry.server.name}: no readiness check")
    for entry in running:
        name, url = entry.server.name, entry.server.ready
        if url is None:
            continue
        try:
            ready, detail = waits.await_http(url, budget_s=max(0.0, deadline - time.monotonic()), sleep=wait)
        except _Interrupted:
            return None
        if not ready:
            return Ending(name, 1, f"{name} did not become ready within {within_s:g} s at {url}; "
                                   f"the last probe said {detail}")
        log.info(f"{name}: ready at {url}")
    return None


def _cannot_start(server: Server, root: Path, env: Mapping[str, str], exc: OSError, where: str) -> str:
    """The refusal for a program exec refused. ENOENT for a file that exists means the kernel could not
    find what the file's `#!` line names, and the message says so instead of calling the file missing."""
    program = server.argv[0]
    found = (str(root / server.cwd / program) if "/" in program
             else shutil.which(program, path=env.get("PATH")))
    why = exc.strerror or str(exc)
    if exc.errno == errno.ENOENT and found is not None and Path(found).is_file():
        why += f"; {found} exists, so its `#!` interpreter is missing"
    elif exc.errno == errno.ENOEXEC:
        why += "; it is neither a binary nor a script starting with `#!`"
    return f"{where}: {server.name}: `{program}` could not be started: {why}"


def _names(names: Sequence[str]) -> str:
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"


def _environment(server: Server, root: Path, path_prefix: Path) -> dict[str, str]:
    """The caller's environment (which already holds the `passed` names), the manifest's fixed `env` over
    it, then `path_prefix` first on PATH: applied last, so a manifest that sets PATH cannot drop the
    provisioned tools (spec 4.3). A server's `venv:` goes before even those, with `VIRTUAL_ENV` naming it,
    as its own `bin/activate` would put it (si#881)."""
    env = dict(os.environ)
    env.update(server.env)
    path = env.get("PATH", "")
    first = str(path_prefix)
    if server.venv is not None:
        venv = root / server.cwd / server.venv.path
        env["VIRTUAL_ENV"] = str(venv)
        first = f"{venv / 'bin'}{os.pathsep}{first}"
    env["PATH"] = f"{first}{os.pathsep}{path}" if path else first
    return env


def _ended_by(entry: _Running) -> Ending:
    name, rc = entry.server.name, entry.proc.returncode
    if rc < 0:
        return Ending(name, 128 - rc, f"{name} was ended by {signal.Signals(-rc).name}")
    if rc == 0:
        return Ending(name, 1, f"{name} exited with rc 0")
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


# --- the command body ---------------------------------------------------------------------------------------

#: The toolchain that provides a program, for the refusal's hint. A run-time message, not a load-time rule
#: tying `argv[0]` to a toolchain (spec 4.2): a program this table does not know is refused without a hint.
PROVIDED_BY = {"uv": "uv", "node": "node", "npm": "node", "npx": "node"}

#: The limit on a program's `--version`: `support install`'s, so the two probes cannot disagree.
PROBE_TIMEOUT_S: float = hostinstall.VERSION_TIMEOUT_S


def dev_servers(ctx: typer.Context, servers: list[str] | None = None) -> int:
    """Run the product's dev servers from the source tree on this host as one group; Ctrl-C stops them all.

    THE SERVERS ARE THE ACTIVE ENVIRONMENT'S (si#881, decision F6): `servers:` on the environment is the one
    place a server set is declared, and `servers` here only SELECTS names from it, in the environment's
    order; None runs them all. The si#921 form, a whole `servers:` mapping under the command's `with:`, is
    refused naming the new one, so a manifest still carrying it is not run against a second declaration.

    `ctx` is here for the command's name in every refusal, and for nothing else (`command_path`, as
    `toolchain.run_toolchain` asks of it, so a gate's stand-in context serves too). Must run on the main
    thread: the prepares and the group install their own signal handlers.
    """
    where = ctx.command_path or "deploy:dev-servers"
    wanted = _selected(servers, where)
    env = _refuse_unless_local(context.current().manifest_data(), where)
    if env.servers is None:
        raise TaskRefused(f"{where}: environment '{env.name}' declares no `servers:`, so there is nothing to "
                          f"run; declare them there: `cd: environments: {env.name}: servers: {{ web: "
                          f"{{ argv: [...] }} }}`")
    parsed = _parsed(env.servers, f"{where}: environment '{env.name}'")
    if wanted is not None:
        known = {server.name: server for server in parsed}
        unknown = [name for name in wanted if name not in known]
        if unknown:
            raise TaskRefused(f"{where}: `servers:` selects {', '.join(unknown)}, which environment "
                              f"'{env.name}' does not declare; it declares {', '.join(known)}")
        parsed = tuple(server for server in parsed if server.name in wanted)
    return _serve(parsed, where)


def _selected(servers: object, where: str) -> list[str] | None:
    """The server names a command selects, None for all of them, or the refusal: the retired mapping form
    first, by name and with the form that replaced it."""
    if servers is None:
        return None
    if isinstance(servers, Mapping):
        names = ", ".join(str(name) for name in servers)
        raise TaskRefused(
            f"{where}: `with: servers:` declares servers ({names}), and since si#881 a command only selects "
            f"them: the servers are declared once, on the environment, as `cd: environments: <env>: "
            f"servers: {{ <name>: {{ argv: [...] }} }}`, and the command names the ones it runs as "
            f"`with: {{ servers: [{names}] }}` (or leaves `servers` out to run them all)")
    if (not isinstance(servers, list) or not servers
            or not all(isinstance(name, str) and name for name in servers)):
        raise TaskRefused(f"{where}: `with: servers:` must be a non-empty list of server names from the "
                          f"environment's `servers:`, or left out to run them all; got {servers!r}")
    return list(servers)


def _parsed(servers: object, where: str) -> tuple[Server, ...]:
    """The servers, or the refusal: a malformed block, then the container route."""
    try:
        parsed = parse_servers(servers, where)
    except ValueError as exc:
        raise TaskRefused(str(exc)) from exc
    if hostinstall.container_route(os.environ):
        raise TaskRefused(f"{where}: the dev servers run on this host, and this run is in the kernel's "
                          f"container, which cannot start host processes; run it on the venv route "
                          f"(DELIVERY_ROUTE=venv)")
    return parsed


def _serve(parsed: Sequence[Server], where: str) -> int:
    """Everything after the selection: the checks, the venvs, the prepares, the ports, then the group."""
    root = context.current().root
    path_prefix = tools.bin_dir()
    try:
        _probe_cwds(parsed, root, where)
        for server in parsed:
            if server.venv is not None:
                failed = _provision(server, root, where)
                if failed is not None:
                    return failed
        _probe_all(parsed, root, path_prefix, where)
        for server in parsed:
            if server.prepare:
                failed = _prepare(server, root, path_prefix, where)
                if failed is not None:
                    return failed
        for server in parsed:
            if server.port is not None:
                ports.free(server.port)
    except KeyboardInterrupt:
        # Outside a supervisor (a probe, between prepares, `ports.free`) a Ctrl-C is Python's own. Left to
        # Typer it is "Aborted." and rc 1, a refusal's rc: an interrupt must not read as a failure.
        log.info("dev servers stopped: Ctrl-C before the servers started; nothing was started (rc 130)")
        return 130
    return run_group(parsed, root, path_prefix, where=where, ready_within_s=READY_WITHIN_S).rc


def _refuse_unless_local(document: Mapping[str, object], where: str) -> Environment:
    """The servers serve the local tree and the local data (spec 4.4): refuse unless the active environment's
    backend is `local` or `dev-servers` (si#881), naming it and the command for one that is.

    The active environment is the one `cli.main` selected, read off `context.ENVIRONMENT_ENV` (a kernel leaf
    cannot read the product's own variable, `deploy._environment` says why), and the matrix is read through
    `environments.Provider`, so a manifest with no `environments:` section is the single local environment
    it is everywhere else. Handed the DOCUMENT, so the refusal census walks it (si#928). Returns the active
    environment, whose `servers:` the body runs (si#881).
    """
    provider = environments.Provider(context.ENVIRONMENT_ENV, shim=context.current().name,
                                     valid_backends=environments.declared_backends(document))
    # `dev-servers` (si#881) is local too: it is this very body, reached through `deploy <env> up`.
    serving = (provider.LOCAL, environments.DEV_SERVERS)
    current = provider.current()
    if current.backend in serving:
        return current
    registry = provider.registry()
    local = [name for name, env in registry.environments.items() if env.backend in serving]
    first, _, rest = where.partition(" ")
    instead = (f"select a local one env-first: `{first} {local[0]} {rest}`" if local and rest
               else f"this manifest declares no environment with backend `{provider.LOCAL}`")
    raise TaskRefused(f"{where}: the active environment '{current.name}' has backend '{current.backend}', and "
                      f"the dev servers serve the local tree and local data only; {instead}")


def _probe_cwds(servers: Sequence[Server], root: Path, where: str) -> None:
    for server in servers:
        if not (root / server.cwd).is_dir():
            raise TaskRefused(f"{where}: {server.name}: `cwd` {server.cwd} does not exist under {root}")


def _probe_all(servers: Sequence[Server], root: Path, path_prefix: Path, where: str) -> None:
    """Every server's working directory exists, and every `argv[0]` and `prepare[0]` runs, before anything
    starts: presence is not capability."""
    _probe_cwds(servers, root, where)
    for server in servers:
        cwd = root / server.cwd
        env = _environment(server, root, path_prefix)
        for words in (server.prepare, server.argv):
            if words:
                _probe(server.name, words[0], cwd, env, where)


def _probe(name: str, program: str, cwd: Path, env: Mapping[str, str], where: str) -> None:
    """A bare program must be on the servers' PATH (`build/tools/bin` first). Only the programs in
    `PROVIDED_BY` are also asked `--version`, because only their contract is known: `sh --version` is rc 2
    on dash and `go` has no such flag, so asking any program would refuse working ones. The probed ones run
    with the servers' environment, which `hostinstall.runs` does not hand its child (npm is a
    `#!/usr/bin/env node` script). A path (`./run.sh`) is the product's own file, resolved against the
    server's cwd: it must be an executable file, and it is not run, since it would start the server."""
    if "/" in program:
        path = cwd / program
        if not (path.is_file() and os.access(path, os.X_OK)):
            raise TaskRefused(f"{where}: {name}: `{program}` is not an executable file at {path}")
        return
    found = shutil.which(program, path=env.get("PATH"))
    if found is None:
        raise TaskRefused(f"{where}: {name}: `{program}` is not on the servers' PATH "
                          f"({tools.BIN_DIR} first){_hint(program)}")
    if program not in PROVIDED_BY:
        return
    result = run([found, "--version"], timeout=PROBE_TIMEOUT_S, cwd=str(cwd), env=dict(env), inherit=False)
    if result.timed_out:
        # Not "missing": the tool is there and could not be asked, and installing over it would not help.
        raise TaskRefused(f"{where}: {name}: `{found} --version` gave no answer within {PROBE_TIMEOUT_S} s, "
                          f"so whether `{program}` runs could not be asked; check `{found} --version` by hand")
    if not result.ok:
        raise TaskRefused(f"{where}: {name}: `{program}` was found at {found}, and `{program} --version` "
                          f"exited with rc {result.rc}, so it does not run{_hint(program)}")


def _hint(program: str) -> str:
    toolchain = PROVIDED_BY.get(program)
    if toolchain is None:
        return ""
    return f"; declare `{toolchain}` in `toolchains:` (if it is not) and run `support install`"


def _prepare(server: Server, root: Path, path_prefix: Path, where: str) -> int | None:
    """Run `server.prepare` in the foreground, in the server's cwd and environment, its output prefixed
    `[<name> prepare] `, under the group's own supervisor as a one-member group: a Ctrl-C ends it and its
    process group. None when it succeeded; otherwise the command's rc, after the last line saying so."""
    step = replace(server, name=f"{server.name} prepare", argv=server.prepare, port=None, prepare=(), ready=None)
    log.info(f"{server.name}: prepare: {shlex.join(server.prepare)}")
    ending, _, returncode = _supervise([step], root, path_prefix, GRACE_S, where, None)
    if returncode == 0:
        return None
    if ending.server is None:
        log.info(f"dev servers stopped: {ending.why} during {server.name}'s prepare; nothing was started "
                 f"(rc {ending.rc})")
        return ending.rc
    # `ending.why` names the step ("web prepare exited with rc 7"); a prepare that ends with rc 0 never gets
    # here, so `ending.rc` is its own non-zero rc (128 + n for a signal), never `_ended_by`'s rc-0 rewrite.
    log.error(f"dev servers stopped: {ending.why} (`{shlex.join(server.prepare)}`); nothing was started "
              f"(rc {ending.rc})")
    return ending.rc


def _provision(server: Server, root: Path, where: str) -> int | None:
    """The server's `venv:` (si#881): built by `pyvenv.ensure_venv`, which also rebuilds one that moved with
    its repository (si#717), then the requirements installed into it unless the stamp inside it holds their
    digest. None when the venv is ready; otherwise pip's rc, after pip's own lines and a last line saying
    nothing was started.

    THE STAMP IS THE REQUIREMENTS' CONTENT, the digest of `unittests` (its file and every `-r`/`-c` include),
    rather than a modification time: a rewrite in the same second as the last install, or a checkout that
    carries an older time onto new content, would otherwise read as "unchanged". It is written only after
    pip succeeded, so a failed or interrupted install is tried again on the next start, never taken for a
    finished one; and it lives inside the venv, so a rebuilt venv carries none.
    """
    assert server.venv is not None
    cwd = root / server.cwd
    requirements = cwd / server.venv.requirements
    if not requirements.is_file():
        raise TaskRefused(f"{where}: {server.name}: `venv` requirements {server.venv.requirements} does not "
                          f"exist at {requirements}, so there is nothing to install into "
                          f"{server.venv.path}")
    # `ensure_venv` rebuilds whatever is not a healthy venv by DELETING it first, so a path that names an
    # existing directory which is no venv at all (`path: .`, the server's cwd; a source directory) would
    # cost the product its tree. A venv, even a moved or half-built one, carries `pyvenv.cfg`.
    target = cwd / server.venv.path
    if target.is_dir() and any(target.iterdir()) and not (target / "pyvenv.cfg").is_file():
        raise TaskRefused(f"{where}: {server.name}: `venv` path {server.venv.path} is {target}, an existing "
                          f"directory that is not a venv (it has no pyvenv.cfg), and building the venv there "
                          f"would delete it; name a directory of its own, such as `path: .venv`")
    venv = pyvenv.ensure_venv(target)
    stamp = venv / VENV_STAMP
    digest = unittests._digest(requirements)
    if stamp.is_file() and stamp.read_text(encoding="utf-8").strip() == digest:
        log.info(f"{server.name}: venv {server.venv.path} ready, requirements unchanged")
        return None
    log.info(f"{server.name}: installing {server.venv.requirements} into venv {server.venv.path}")
    rc = stream([str(venv / "bin" / "python"), "-m", "pip", "install", "--disable-pip-version-check",
                 "-r", str(requirements)], cwd=str(cwd))
    if rc != 0:
        log.error(f"dev servers stopped: {server.name}: {server.venv.requirements} did not install into "
                  f"{server.venv.path} (pip rc {rc}); nothing was started (rc {rc})")
        return rc
    stamp.write_text(digest + "\n", encoding="utf-8")
    return None


class DevServersBackend:
    """`backend: dev-servers` (si#881): the lifecycle triad of `simplon.adapters.backend.Backend` over the
    environment's `servers:`."""

    name = environments.DEV_SERVERS

    def deploy(self, env: Environment, version: Version) -> int:
        where = _where(env)
        if not version.builds:
            raise TaskRefused(f"{where}: the dev servers run the source tree on this host, so "
                              f"'{version.selector}' names a published version they cannot run. Say `local`")
        return _serve(_parsed(env.servers, where), where)

    def destroy(self, env: Environment) -> int:
        log.ok(f"environment '{env.name}': its dev servers run only while `up` runs in the foreground and "
               f"stop with it, so nothing stays deployed and there is nothing to remove")
        return 0

    def status(self, env: Environment) -> str:
        return (f"{env.name}: dev servers from the source tree; they run only while `up` runs in the "
                f"foreground, so nothing stays deployed")

    def instance(self, env: Environment) -> instancerecord.Found:
        """Nothing: the servers are processes of the `up` that runs them (si#1015)."""
        return instancerecord.Found((), note="dev servers are processes, not containers")


def _where(env: Environment) -> str:
    """How every refusal of the backend starts: the command as typed when there is one, then the
    environment, since `parse_servers` names only the server and the key after it."""
    current = click.get_current_context(silent=True)
    typed = current.command_path if current is not None else ""
    return f"{typed}: environment '{env.name}'" if typed else f"environment '{env.name}'"
