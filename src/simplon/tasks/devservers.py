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
"""
from __future__ import annotations

import posixpath
import re
from collections.abc import Mapping
from dataclasses import dataclass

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
