"""What every host-install gate of `support install` shares (si#526): six outcomes, and one way to run a
command that may need root.

SIX OUTCOMES, BECAUSE FIVE OF THEM ARE DIFFERENT ANSWERS. OFF (the product does not use the tool) says
nothing. PRESENT, INSTALLED and SKIPPED (the container route, CI, a platform the tool does not run on) are
fine and exit 0. NO_ROUTE (declared, missing, and this machine offers no way to install it) and FAILED (an
install command failed, timed out, or left a tool that does not run) exit 1. "Cannot here" exiting 0 would
be the recurring defect: a green setup and a red first release.

PRESENCE IS NOT CAPABILITY. A tool counts as there only when `<tool> --version` exits 0, so a broken
binary on PATH is not PRESENT.

UNCAPTURED ON PURPOSE. `support install` is a command a person runs on a terminal, not a pipeline, so no
TUI is in the way. A sudo password prompt, apt's progress and Homebrew's RETURN prompt reach that person.
Every command still has a time limit: a run that hangs is neither green nor red.
"""
from __future__ import annotations

import os
import platform
import shutil
from dataclasses import dataclass
from enum import Enum
from typing import Callable, Mapping

from simplon.kernel import log
from simplon.kernel.run import run

#: The time limit of one install command. A sudo prompt is inside it, so it is generous.
INSTALL_TIMEOUT_S = 600
#: The time limit of `<tool> --version`.
VERSION_TIMEOUT_S = 30

#: PATH as this process inherited it, before any gate prepended a directory. A later command (`release
#: asset`, `vcs auth-scopes`) starts with the person's shell PATH, not this process', so a tool only this
#: process can reach is not provisioned for them (final review of si#526).
INHERITED_PATH = os.environ.get("PATH", "")


class State(Enum):
    OFF = "off"
    PRESENT = "present"
    INSTALLED = "installed"
    SKIPPED = "skipped"
    NO_ROUTE = "no route"
    FAILED = "failed"


@dataclass(frozen=True)
class Outcome:
    state: State
    detail: str = ""


def rc(outcome: Outcome) -> int:
    """1 for NO_ROUTE and FAILED, 0 for everything else."""
    return 1 if outcome.state in (State.NO_ROUTE, State.FAILED) else 0


def report(name: str, outcome: Outcome) -> None:
    """One line per gate, in words no other outcome uses; nothing at all for OFF."""
    suffix = f" ({outcome.detail})" if outcome.detail else ""
    if outcome.state is State.PRESENT:
        log.ok(f"{name} is present{suffix}")
    elif outcome.state is State.INSTALLED:
        log.ok(f"{name} installed{suffix}")
    elif outcome.state is State.SKIPPED:
        log.info(f"{name} skipped: {outcome.detail}")
    elif outcome.state is State.NO_ROUTE:
        log.error(f"{name}: no way to install it here: {outcome.detail}")
    elif outcome.state is State.FAILED:
        log.error(f"{name}: install failed: {outcome.detail}")


#: Why the container route provisions nothing, and where to go instead (si#710). One wording for every gate
#: `support install` drives, the claude plugins included.
CONTAINER_ROUTE_SKIP = ("the container route installs nothing on the host; run support install on the venv "
                        "route")


def container_route(env: Mapping[str, str]) -> bool:
    """Whether this kernel runs in the container the launcher started (si#710).

    `DELIVERY_ROUTE=inside` is the launcher's own statement: it passes it into the kernel container and a
    user never types it. Without this, every gate below provisioned the throwaway container and reported
    it as the host (measured by firn on 0.44.0: gh PRESENT, gh-stack `installed` on every run).
    """
    return env.get("DELIVERY_ROUTE") == "inside"


def host_system(env: Mapping[str, str]) -> str:
    """The system of the machine somebody works on, as `platform.system()` names it (si#1485).

    Inside the kernel container that is not the container's: a Mac runs it in a Linux machine, and the launcher says in
    `DELIVERY_HOST_SYSTEM` where it was started. A launcher older than that says nothing, and the answer is Linux."""
    return (env.get("DELIVERY_HOST_SYSTEM", "") if container_route(env) else "") or platform.system()


def machine_skip_reason(env: Mapping[str, str], container: bool, what: str = "host tools") -> str:
    """Why this machine is not one to provision, or "" when it is. `what` is what the gate installs, for the
    sentence: every gate `support install` drives asks this one rule (#670 item 15)."""
    if container:
        return CONTAINER_ROUTE_SKIP
    variable = ci_variable(env)
    if variable:
        return f"{variable}=true: {what} are for a machine somebody develops on"
    return ""


def ci_variable(env: Mapping[str, str]) -> str:
    """The variable that says this is a CI run (`CI`, then `GITHUB_ACTIONS`, set to `true`), or "".

    `CI` is the one the launcher forwards into its container (`launcherenv.FORWARDED`), so the answer is the
    same on both routes; `tasks.unittests` asks it too (si#1069), to rebuild its venv in every CI job."""
    for variable in ("CI", "GITHUB_ACTIONS"):
        if env.get(variable, "").lower() == "true":
            return variable
    return ""


class NoAnswer(RuntimeError):
    """`<tool> --version` gave no answer within its limit: the tool is there and could not be asked (si#740).

    Not False, because every caller reads False as "missing, so install it" and would install over a tool
    that merely hung. The message is the run's own line naming the tool and the limit.
    """


def runs(tool: str, env: Mapping[str, str] | None = None) -> bool:
    """True when `tool --version` exits 0 within the time limit, with `env`'s PATH (default: this process').

    False when it is not on that PATH, did not start, or answered non-zero; `NoAnswer` when it timed out.
    """
    path = (env if env is not None else os.environ).get("PATH")
    found = shutil.which(tool, path=path)
    if found is None:
        return False
    result = run([found, "--version"], timeout=VERSION_TIMEOUT_S)
    if result.timed_out:
        raise NoAnswer(result.err.strip())
    return result.ok


def reachable_later(tool: str) -> bool:
    """True when a new shell with the inherited PATH finds `tool`."""
    return shutil.which(tool, path=INHERITED_PATH) is not None


def privileged(argv: list[str], *, euid: int | None = None,
               have: Callable[[str], str | None] = shutil.which) -> list[str] | None:
    """`argv` as root would run it: as-is for root (and on Windows, which has no euid), behind `sudo`
    otherwise, None when there is no sudo to go through."""
    if euid is None:
        geteuid = getattr(os, "geteuid", None)
        if geteuid is None:
            return list(argv)
        euid = geteuid()
    if euid == 0:
        return list(argv)
    if have("sudo") is None:
        return None
    return ["sudo", *argv]


def act(argv: list[str], timeout_s: float = INSTALL_TIMEOUT_S, env: Mapping[str, str] | None = None) -> str:
    """Run one install command uncaptured; "" on success, else why, in words a person can act on.

    `env` is ADDED to this process's environment for the command, as `run` takes it. Through `run` (#670
    item 7), so a stop reaches the command (si#649) instead of leaving an installer running under init. It
    stays on the terminal's process group: a sudo password or Homebrew's RETURN prompt may need it (si#760).
    """
    result = run(argv, capture=False, timeout=timeout_s, env=env)
    if result.timed_out:
        return f"{argv[0]} timed out after {timeout_s:g} s"
    if result.not_started:
        return f"{argv[0]} could not be started: {result.not_started}"
    return "" if result.ok else f"{argv[0]} exited {result.rc}"
