"""The `system_packages:` section: the system packages a product's code needs at run time (si#935).

WHY. biz-cockpit (biz-cockpit#395) loads WeasyPrint's C libraries at import time. It typed the Debian
packages twice by hand into two Dockerfiles, and the dev host got none of them, so the backend worker of
`deploy dev` died on a missing `libpango-1.0-0` (si#934). The run-time system packages are a requirement the
product declares once; the kernel meets it on the host (`support install`) and hands it to the image
(`build:image`).

RUN-TIME PACKAGES ONLY. What the product's code loads or runs at run time. A build-time package (a compiler,
`git` for setuptools-scm) belongs to the Dockerfile's build stage, which keeps its own line, and a host never
needs it.

PRODUCT-WIDE. One list per package manager (`apt`, `apk`, `brew`), not per image or per server: the host is
one machine for all of a product's dev servers, and an image whose Dockerfile does not declare the `ARG`
ignores the argument.

ONE READER FOR HOST AND IMAGE. `declared` is the only place the section is read; the host gate and the build
arguments both start from what it returns, so the two cannot read the section differently. An absent
section, a null section, an absent key and an empty list each declare nothing. An apt or apk entry may pin
`name=version`; a brew entry may not, because Homebrew has no such form. Nothing is stripped or case-folded.

A PLAIN NAME, BECAUSE THE GATE HANDS IT TO `sudo apt-get install -y`. apt reads more than names there: a
trailing `-` means "remove" (measured, Debian 13.8, 2026-12-02: `apt-get install -s -y bash-completion-`
plans "REMOVED: bash-completion" and exits 0), `name/release` a release, a `.deb` a file from disk, and a
glob or `name:arch` never matches the probe's row. So an apt or apk entry is a name by Debian policy
(lower-case letters, digits, `+ . -`, two characters or more, starting with a letter or digit) that does not
end in `-` (no package in this host's archive lists does) or `.deb`, and a pin is a version (letters, digits,
`. + ~ : -`, not starting with `-`). A trailing `+` is NOT refused: apt reads it as "install" only when no
package of that name exists, and real packages end in `+` (`g++`, `fact++`; measured 2026-12-02). A
brew entry is a bare formula name, no tap prefix. Each refusal is a diagnosis.

THE HOST GATE (`ensure`). One route per platform: brew on macOS, apt on a Linux with `apt-get` and
`dpkg-query`; an apk host and everything else get NO_ROUTE naming what to run. Linuxbrew is never used for
system packages (its libraries are outside the loader path). A probe decides what is missing, so a host that
is already right runs nothing as root and prompts for no sudo. A probe that cannot answer is never "missing"
(si#740): it is FAILED `could not ask <tool>: <why>`, and nothing is installed over it.
"""
from __future__ import annotations

import os
import platform
import shutil
import re
from dataclasses import dataclass
from typing import Callable, Mapping

from simplon.adapters import hostinstall
from simplon.adapters.hostinstall import NoAnswer, Outcome, State
from simplon.kernel import run as kernel_run
from simplon.kernel.run import Result

SECTION = "system_packages"

#: The package managers the section reads, in the order they are reported and passed.
MANAGERS = ("apt", "apk", "brew")

#: The build argument per declared manager is this prefix and the manager's name upper-cased.
ARG_PREFIX = "SYSTEM_PACKAGES_"

#: A package name by Debian policy; apk names are read by the same rule.
_PLAIN_NAME = re.compile(r"[a-z0-9][a-z0-9+.-]+")
#: A package version: Debian's characters, which also cover apk's `2.37-r5`.
_VERSION = re.compile(r"[A-Za-z0-9.+~:][A-Za-z0-9.+~:-]*")
#: A Homebrew formula name, without a tap prefix.
_FORMULA = re.compile(r"[a-z0-9][a-z0-9@+._-]*")


@dataclass(frozen=True)
class Package:
    name: str
    version: str = ""   # "" when the manifest leaves the version to the package manager

    def __str__(self) -> str:
        return f"{self.name}={self.version}" if self.version else self.name


def declared(data: Mapping[str, object], source: str = "manifest") -> dict[str, tuple[Package, ...]]:
    """The packages the manifest's `system_packages:` section declares, per manager in `MANAGERS` order.

    A manager with an empty list is left out; `{}` when there is no section or a null one. A manager key
    with no value is not a list and is refused, so a half-typed key is never read as "nothing declared"."""
    raw = data.get(SECTION)
    if raw is None:
        return {}
    if not isinstance(raw, Mapping):
        raise ValueError(f"{source}: '{SECTION}:' must be a mapping of package manager to package list "
                         f"({', '.join(MANAGERS)}), got {raw!r}")
    unknown = sorted(str(key) for key in raw if key not in MANAGERS)
    if unknown:
        raise ValueError(f"{source}: '{SECTION}:' declares unknown key(s) {', '.join(unknown)} - it reads "
                         f"{', '.join(MANAGERS)}")
    found: dict[str, tuple[Package, ...]] = {}
    for manager in MANAGERS:
        if manager not in raw:
            continue
        entries = raw[manager]
        if not isinstance(entries, (list, tuple)):
            raise ValueError(f"{source}: '{SECTION}.{manager}' must be a list of package names, got {entries!r}")
        seen: dict[str, Package] = {}
        for entry in entries:
            package = _package(manager, entry, source)
            if package.name in seen:
                raise ValueError(f"{source}: '{SECTION}.{manager}' names '{package.name}' twice")
            seen[package.name] = package
        if seen:
            found[manager] = tuple(seen.values())
    return found


def _package(manager: str, entry: object, source: str) -> Package:
    """One entry of `system_packages.<manager>`, validated: `name` or `name=version`."""
    where = f"{source}: '{SECTION}.{manager}': {entry!r}"
    if not isinstance(entry, str) or not entry:
        raise ValueError(f"{where} is not a package name or name=version")
    name, pinned, version = entry.partition("=")
    if not name or (pinned and not version):
        raise ValueError(f"{where} is not a package name or name=version")
    if any(char.isspace() for char in entry):
        raise ValueError(f"{where} contains whitespace, which would split it into two arguments")
    if entry.startswith("-"):
        raise ValueError(f"{where} starts with '-', which the package manager reads as an option")
    if manager == "brew" and pinned:
        raise ValueError(f"{where} pins a version, and Homebrew has no name=version form - name the formula "
                         f"alone")
    if manager == "brew":
        if not _FORMULA.fullmatch(name):
            raise ValueError(f"{where} is not a Homebrew formula name: lower-case letters, digits and '@', '+', "
                             f"'.', '_', '-', with no tap prefix ('/') - tap the formula outside the manifest and "
                             f"name it alone")
        return Package(name, version)
    if not _PLAIN_NAME.fullmatch(name):
        raise ValueError(f"{where} is not a plain package name: two or more lower-case letters, digits and '+', "
                         f"'.', '-', starting with a letter or digit, so no architecture (':'), release ('/'), "
                         f"glob or path - name the package alone, pinned as name=version if it must be")
    if name.endswith("-"):
        raise ValueError(f"{where} ends in '-', which apt reads as 'remove this package' - drop the trailing "
                         f"'-'")
    if name.endswith(".deb"):
        raise ValueError(f"{where} ends in '.deb', which apt installs as a file from disk - name the package "
                         f"the file holds")
    if pinned and not _VERSION.fullmatch(version):
        raise ValueError(f"{where} pins version {version!r}, which is not a package version (letters, digits and "
                         f"'.', '+', '~', ':', '-', not starting with '-') - pin the version the package manager "
                         f"shows")
    return Package(name, version)


def build_arguments(found: Mapping[str, tuple[Package, ...]]) -> dict[str, str]:
    """One build argument per declared manager, its entries joined by single spaces; `{}` when nothing is
    declared, so an undeclared manager gets no argument at all rather than an empty one."""
    return {ARG_PREFIX + manager.upper(): " ".join(str(package) for package in packages)
            for manager, packages in found.items()}


#: The gate's name in `support install`'s lines and in its `failed` list.
GATE = "system packages"

#: The time limit of one probe, the same as `<tool> --version`'s.
PROBE_TIMEOUT_S = hostinstall.VERSION_TIMEOUT_S

#: `dpkg-query -W`'s format: one `name status version` line per package dpkg knows.
_DPKG_FORMAT = "-f=${Package} ${db:Status-Status} ${Version}\n"


def route(system: str, have: Callable[[str], object]) -> str:
    """The manager this gate goes through on `system` (`platform.system()`): "brew" on macOS, "apt" on a
    Linux with `apt-get` and `dpkg-query`, "apk" on a Linux with `apk` and no apt, "" otherwise. "apk" is a
    route that names `apk add` and runs nothing (no Alpine dev host is known)."""
    if system == "Darwin":
        return "brew"
    if system != "Linux":
        return ""
    if have("apt-get") and have("dpkg-query"):
        return "apt"
    return "apk" if have("apk") else ""


class Unlisted(NoAnswer):
    """The probe answered rc 0 and has no row for a declared name: it was asked, and its answer does not say.
    Still never "missing" (si#740); `ensure` reports it in these words instead of "could not ask"."""


def _no_answer(tool: str, result: Result) -> NoAnswer | None:
    """Why `result` is no answer at all (timed out, did not start, an rc other than 0 and 1), or None."""
    if result.timed_out:
        return NoAnswer(f"{tool} timed out after {PROBE_TIMEOUT_S:g} s")
    if result.not_started:
        return NoAnswer(f"{tool} could not be started: {result.not_started}")
    if result.rc not in (0, 1):
        lines = [line for line in result.err.splitlines() if line.strip()]
        return NoAnswer(f"{tool} exited {result.rc}: {lines[-1] if lines else 'nothing on stderr'}")
    return None


def missing_apt(packages: tuple[Package, ...], runner: Callable[..., Result]) -> tuple[Package, ...]:
    """The declared packages dpkg does not have installed (at the pin, when pinned), in declared order.

    Measured on Debian 13.8 (2026-12-02): an installed package prints `bash installed 5.2.37-2+b10`; each
    absent name prints `dpkg-query: no packages found matching <name>` on stderr, and the run exits 1. A
    declared name the run names in neither way is no answer, at rc 0 as at rc 1: it would otherwise read as
    missing, and a probe misread is not a reason to run apt-get as root. `NoAnswer` carries why."""
    names = [package.name for package in packages]
    result = runner(["dpkg-query", "-W", _DPKG_FORMAT, *names], env={"LC_ALL": "C"}, timeout=PROBE_TIMEOUT_S)
    refused = _no_answer("dpkg-query", result)
    if refused is not None:
        raise refused
    rows = [line.split(" ", 2) for line in result.out.splitlines() if line.strip()]
    unknown = {line.rpartition("no packages found matching ")[2].strip() for line in result.err.splitlines()
               if "no packages found matching " in line}
    for name in names:
        if name not in unknown and not any(row[0] == name for row in rows):
            if result.rc == 0:
                raise Unlisted(f"dpkg-query exited 0 without a row for {name}")
            raise NoAnswer(f"dpkg-query exited {result.rc} without naming {name}")

    def present(package: Package) -> bool:
        return any(len(row) == 3 and row[0] == package.name and row[1] == "installed"
                   and (not package.version or row[2] == package.version) for row in rows)
    return tuple(package for package in packages if not present(package))


def missing_brew(packages: tuple[Package, ...], runner: Callable[..., Result]) -> tuple[Package, ...]:
    """The declared formulae `brew list --versions` does not list, in declared order.

    Read as: rc 0 and a line per name, all present; rc 1, the names without a line are missing; a timeout,
    a run that did not start or any other rc is `NoAnswer`. This reading is NOT measured on a Mac
    (2026-12-02: no Mac at hand); it is si#935's plan's reading, tested with fakes only, and the Mac
    measurement is an open acceptance item.
    A name with no line at rc 0 is no answer, as in `missing_apt`."""
    names = [package.name for package in packages]
    result = runner(["brew", "list", "--versions", *names], timeout=PROBE_TIMEOUT_S)
    refused = _no_answer("brew", result)
    if refused is not None:
        raise refused
    listed = {line.split()[0] for line in result.out.splitlines() if line.strip()}
    if result.rc == 0:
        for name in names:
            if name not in listed:
                raise Unlisted(f"brew exited 0 without a row for {name}")
    return tuple(package for package in packages if package.name not in listed)


def _lists(declared: Mapping[str, tuple[Package, ...]]) -> str:
    return "; ".join(f"{manager}: {' '.join(str(p) for p in packages)}" for manager, packages in declared.items())


def _names(packages: tuple[Package, ...], sep: str = ", ") -> str:
    return sep.join(str(package) for package in packages)


def _unanswered(tool: str, why: NoAnswer, after: str) -> Outcome:
    """FAILED for a probe that gave no answer, in words that say whether it was asked at all."""
    if isinstance(why, Unlisted):
        return Outcome(State.FAILED, f"{why}, so whether it is installed is unknown{after}")
    return Outcome(State.FAILED, f"could not ask {tool}: {why}")


def ensure(declared: Mapping[str, tuple[Package, ...]], *, env: Mapping[str, str] | None = None,
           container: bool = False, system: str | None = None, euid: int | None = None,
           have: Callable[[str], str | None] = shutil.which,
           runner: Callable[..., Result] | None = None) -> Outcome:
    """Meet the declared system packages on this host, in the outcomes of spec si#935 section 6.

    `env`, `system` and `euid` default to this process' own; `runner` to the kernel's `run`, looked up when
    called. Installs go through `hostinstall.privileged` and `hostinstall.act` (uncaptured, so a sudo
    password, a debconf question or Homebrew's prompt reaches the person; no DEBIAN_FRONTEND is passed)."""
    if not declared:
        return Outcome(State.OFF)
    skip = hostinstall.machine_skip_reason(os.environ if env is None else env, container, GATE)
    if skip:
        return Outcome(State.SKIPPED, skip)
    manager = route(platform.system() if system is None else system, have)
    if manager in ("", "apk"):
        detail = ("no package manager this gate installs through on this host; the manifest declares "
                  f"{_lists(declared)}")
        if manager == "apk" and "apk" in declared:
            detail += f"; as root, run: apk add {_names(declared['apk'], ' ')}"
        return Outcome(State.NO_ROUTE, detail)
    packages = declared.get(manager, ())
    if not packages:
        return Outcome(State.SKIPPED, f"the manifest declares no {manager} packages; nothing installed for this "
                                      f"platform")
    if euid is None:
        geteuid = getattr(os, "geteuid", None)
        euid = geteuid() if geteuid is not None else None
    run = runner if runner is not None else kernel_run.run
    probe, tool, installer = ((missing_apt, "dpkg-query", "apt-get") if manager == "apt"
                              else (missing_brew, "brew", "brew"))
    if manager == "brew":
        try:
            if not hostinstall.runs("brew"):
                return Outcome(State.NO_ROUTE, f"Homebrew does not run here; install Homebrew (declare `brew` in "
                                               f"`toolchains:`), then run: brew install {_names(packages, ' ')}")
        except NoAnswer as why:
            return Outcome(State.FAILED, f"could not ask brew: {why}")
    try:
        missing = probe(packages, run)
    except NoAnswer as why:
        return _unanswered(tool, why, "; nothing was installed over it")
    if not missing:
        return Outcome(State.PRESENT, f"{len(packages)} {manager} package{'' if len(packages) == 1 else 's'}")
    if manager == "apt":
        commands = [["apt-get", "update"], ["apt-get", "install", "-y", "--", *(str(p) for p in missing)]]
        if hostinstall.privileged(["true"], euid=euid, have=have) is None:
            return Outcome(State.NO_ROUTE, "installing needs root or sudo, and there is no sudo on PATH; as root, "
                                           f"run: {' && '.join(' '.join(argv) for argv in commands)}")
    else:
        if euid == 0:
            return Outcome(State.NO_ROUTE, "Homebrew refuses to run as root; run support install as your own user "
                                           f"(missing: {_names(missing)})")
        commands = [["brew", "install", *(p.name for p in missing)]]
    for argv in commands:
        command = hostinstall.privileged(argv, euid=euid, have=have) if manager == "apt" else argv
        reason = hostinstall.act(command or argv)
        if reason:
            return Outcome(State.FAILED, f"`{' '.join(argv)}`: {reason}")
    try:
        still = probe(packages, run)
    except NoAnswer as why:
        return _unanswered(tool, why, "")
    if still:
        verb = "is" if len(still) == 1 else "are"
        return Outcome(State.FAILED, f"{installer} exited 0 but {_names(still)} {verb} not installed")
    return Outcome(State.INSTALLED, f"{manager}: {_names(missing)}")
