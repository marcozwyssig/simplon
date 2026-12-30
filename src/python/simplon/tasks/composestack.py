"""`deploy:compose` (si#1019): bring a compose stack up before a suite and take it down after it.

A product whose system suite needs a stack (agile-cockpit's GitLab test lab, `deploy/testlab/compose.yaml`)
used to start it in a hand-written workflow: `docker compose up -d`, the suite, a diagnosis step on failure,
`docker compose down -v` always. This command is the two ends of that, so the stack is a member of a gate
aggregate like any other Deploy member (si#861 decision 6): `up` runs in order and every later member waits
for it, `down` carries `after_all: true` on its command and runs last, `if: always()`. No product code: the
compose file is the product's data, bound with `with: { file: }`.

THE DIAGNOSIS IS PRINTED BY `down`, BEFORE IT REMOVES ANYTHING, and by a failed `up`. `down` cannot know
whether the suite before it went red (the derived step runs `always()` and is handed no verdict), and it
does not need to: it names every container of the stack with its state, so a red suite reads "the stack was
fine" or "gitlab was OOMKilled" next to its own failure, and it prints the logs of every container that is
not running as it should (OOMKilled, exited non-zero, unhealthy, restarting, restarted). After `down -v` there
is nothing left to ask, which is why the order is diagnose, then remove.

`docker compose` IS PROBED, NOT ASSUMED (presence is not capability): the kernel image carries the static
docker CLI and no compose plugin, so on the container route `docker compose` is "not a docker command", and
the refusal says so rather than letting `up` fail on it.
"""
from __future__ import annotations

import json
import os
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

import typer

from simplon.adapters import hostinstall
from simplon.kernel import log
from simplon.kernel.run import run
from simplon.manifest import context
from simplon.manifest.context import TaskRefused

ACTIONS = ("up", "down")

#: The default limit on `up --wait`, in seconds; the other kernel commands that wait on docker default to 900.
WAIT_TIMEOUT_S = 900

#: How long `down -v` may take beyond compose's own stop timeout, and the probes and readings may take.
DOWN_TIMEOUT_S = 300
PROBE_TIMEOUT_S = 30

#: The exit code of a container the kernel killed with SIGKILL (128 + 9), the way a memory limit kills one.
SIGKILLED = 137

#: The lines of each troubled container's log the diagnosis prints.
LOG_TAIL = 200


@dataclass(frozen=True)
class Container:
    """One container of the stack as `docker inspect` reports it."""

    name: str
    status: str
    exit_code: int
    oom_killed: bool
    health: str
    restarts: int

    @property
    def trouble(self) -> str:
        """Why this container is not running as it should, "" when it is."""
        if self.oom_killed:
            return "OOMKilled"
        if self.status in ("exited", "dead") and self.exit_code == SIGKILLED:
            return "killed (SIGKILL), OOMKilled not set"
        if self.status in ("exited", "dead") and self.exit_code != 0:
            return f"exited {self.exit_code}"
        if self.health == "unhealthy":
            return "unhealthy"
        if self.status == "restarting":
            return "restarting"
        if self.restarts:
            return f"restarted {self.restarts} time{'s' if self.restarts != 1 else ''}"
        return ""

    def line(self) -> str:
        health = f" ({self.health})" if self.health else ""
        said = f"{self.name}: {self.status}{health}"
        if self.status in ("exited", "dead"):
            said += f", exit {self.exit_code}"
        if self.trouble:
            said += f" - {self.trouble}"
        return said


def containers_of(inspected: object) -> tuple[Container, ...] | None:
    """The containers a `docker inspect` JSON document describes, in its order. None when the document is not
    the list docker answers with: no reading, never "no container". Pure, for the tests."""
    if not isinstance(inspected, list):
        return None
    out: list[Container] = []
    for entry in inspected:
        if not isinstance(entry, Mapping):
            continue
        state = entry.get("State") or {}
        state = state if isinstance(state, Mapping) else {}
        health = state.get("Health") or {}
        out.append(Container(
            name=str(entry.get("Name") or entry.get("Id") or "?").lstrip("/"),
            status=str(state.get("Status") or "?"),
            exit_code=int(state.get("ExitCode") or 0),
            oom_killed=bool(state.get("OOMKilled")),
            health=str(health.get("Status") or "") if isinstance(health, Mapping) else "",
            restarts=int(entry.get("RestartCount") or 0)))
    return tuple(out)


def compose(ctx: typer.Context, action: str | None = None, file: str | None = None,
            timeout: int | None = None) -> int:
    """Bring the compose stack in `file` up (`up -d --wait`) or take it down (`down -v`), diagnosing it."""
    where = ctx.command_path or "deploy:compose"
    if action not in ACTIONS:
        said = "no `action:`" if action is None else f"`action: {action}`"
        raise TaskRefused(f"{where}: {said} - bind `with: {{ action: up }}` or `with: {{ action: down }}` on the "
                          f"command (`down` with `after_all: true`, so it runs after a red member too)")
    if not file:
        raise TaskRefused(f"{where}: no `file:` - bind the compose file with `with: {{ file: <path> }}`, "
                          f"relative to the product root")
    root = context.current().root
    path = Path(file) if Path(file).is_absolute() else root / file
    if not path.is_file():
        raise TaskRefused(f"{where}: the compose file {file} is not there (looked at {path})")
    _probe(where)
    base = ["docker", "compose", "-f", str(path)]
    if action == "up":
        return _up(base, file, WAIT_TIMEOUT_S if timeout is None else int(timeout), where)
    return _down(base, file, where)


def _probe(where: str) -> None:
    """`docker compose version` answers, or the refusal says why: on the container route the kernel image
    carries no compose plugin."""
    probe = run(["docker", "compose", "version"], timeout=PROBE_TIMEOUT_S)
    if probe.ok:
        return
    answer = (probe.not_started or ("no answer within " f"{PROBE_TIMEOUT_S} s" if probe.timed_out else "")
              or (probe.err or probe.out).strip() or f"rc {probe.rc}")
    route = (" This run is in the kernel's container, whose image carries the docker CLI and no compose plugin; "
             "run it on the venv route (DELIVERY_ROUTE=venv)." if hostinstall.container_route(os.environ) else "")
    raise TaskRefused(f"{where}: `docker compose version` did not answer ({answer}), so the stack cannot be "
                      f"brought up or down here.{route}")


def _up(base: Sequence[str], file: str, wait: int, where: str) -> int:
    log.info(f"{where}: bringing up the stack in {file} (waiting up to {wait} s for it to be running and healthy)")
    result = run([*base, "up", "-d", "--wait", "--wait-timeout", str(wait)], capture=False,
                 timeout=wait + DOWN_TIMEOUT_S)
    if result.ok:
        log.ok(f"{where}: the stack in {file} is up")
        diagnose(base, file, where)
        return 0
    why = (f"did not finish within {wait + DOWN_TIMEOUT_S} s and was stopped" if result.timed_out
           else result.not_started or f"failed (rc {result.rc})")
    log.error(f"{where}: `docker compose up` for {file} {why}")
    diagnose(base, file, where)
    return result.rc or 1


def _down(base: Sequence[str], file: str, where: str) -> int:
    diagnose(base, file, where)
    log.info(f"{where}: taking down the stack in {file} with its volumes")
    result = run([*base, "down", "--volumes", "--remove-orphans"], capture=False, timeout=DOWN_TIMEOUT_S)
    if result.ok:
        log.ok(f"{where}: the stack in {file} is down, its volumes removed")
        return 0
    why = (f"did not finish within {DOWN_TIMEOUT_S} s and was stopped" if result.timed_out
           else result.not_started or f"failed (rc {result.rc})")
    log.error(f"{where}: `docker compose down -v` for {file} {why}")
    return result.rc or 1


def diagnose(base: Sequence[str], file: str, where: str) -> tuple[Container, ...] | None:
    """Name every container of the stack with its state, and print the logs of each one in trouble. None when
    docker could not be asked - said as such, never as "no container"."""
    listed = run([*base, "ps", "-a", "-q"], timeout=PROBE_TIMEOUT_S)
    if not listed.ok:
        log.warn(f"{where}: could not list the containers of {file}: "
                 f"{listed.not_started or (listed.err or listed.out).strip() or f'rc {listed.rc}'}")
        return None
    ids = listed.out.split()
    if not ids:
        log.info(f"{where}: the stack in {file} has no container")
        return ()
    inspected = run(["docker", "inspect", *ids], timeout=PROBE_TIMEOUT_S)
    try:
        found = containers_of(json.loads(inspected.out)) if inspected.ok else None
    except json.JSONDecodeError:
        found = None
    if found is None:
        log.warn(f"{where}: could not inspect the containers of {file}: "
                 f"{inspected.not_started or (inspected.err or inspected.out).strip() or f'rc {inspected.rc}'}")
        return None
    troubled = [c for c in found if c.trouble]
    head = (f"{len(troubled)} of {len(found)} not running as they should" if troubled
            else f"all {len(found)} running as they should")
    log.info(f"{where}: the stack in {file}, {head}:")
    for container in found:
        (log.warn if container.trouble else log.info)(f"  {container.line()}")
    killed = [c.name for c in found if c.trouble.startswith(("OOMKilled", "killed"))]
    if killed:
        # Docker's OOMKilled is not the whole answer: measured on docker 29.10.1 (cgroup v2), a container killed
        # at its memory limit exited 137 every time and carried OOMKilled false in 3 of 8 runs, still false 3 s
        # later. So a SIGKILL is named beside the flag, and the line says which of the two docker gave.
        log.error(f"{where}: OOMKilled or killed - {', '.join(killed)}: the kernel killed them, OOMKilled says "
                  f"for memory, and docker leaves that flag unset for some memory kills; if they hit a memory "
                  f"limit, give the host or the service more")
    for container in troubled:
        log.info(f"--- {container.name}: the last {LOG_TAIL} lines of its log ---")
        logs = run(["docker", "logs", "--tail", str(LOG_TAIL), container.name], capture=False,
                   timeout=PROBE_TIMEOUT_S)
        if not logs.ok:
            log.warn(f"(the log of {container.name} could not be read: {logs.not_started or f'rc {logs.rc}'})")
        log.info(f"--- end of {container.name} ---")
    return found
