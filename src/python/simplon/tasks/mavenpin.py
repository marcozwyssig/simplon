"""`vcs:maven-pin` (si#1190): a pull request that moves a consumer's pin on a library to the newest version released.

THE CONSUMER DECLARES WHAT IT PINS, and a library knows no consumer. The pin is one line of `[versions]` in
`gradle/libs.versions.toml`, and which libraries it stands for is read from the same file: every `[libraries]` entry whose
`version.ref` names it. The pull request changes that one line and no other byte.

THE NEWEST RELEASED VERSION is the highest X.Y.Z that the registry lists for ALL of them, so a release that is only half up
is not taken. A snapshot or a pre-release is none, and a pin is never moved down.

THE REGISTRY IS GITHUB'S, the one `release:maven` publishes to, asked directly with the run's token: the network's Nexus has
no proxy for it (`nexusclient.PROBES`).
"""
from __future__ import annotations

import re
import tomllib
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import NamedTuple

from simplon.adapters import githubpackages
from simplon.kernel import log
from simplon.manifest import context
from simplon.manifest.context import TaskRefused
from simplon.tasks import changepr, maven

CATALOG = "gradle/libs.versions.toml"
_RELEASED = re.compile(r"(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)")


class Pinned(NamedTuple):
    version: str
    #: (group, module) of each library that takes its version from the pin.
    modules: tuple[tuple[str, str], ...]


def bump(pin: str = "", registry: str = "", dry_run: bool = False) -> int:
    """Open or update the pull request `pin/<pin>` that moves the pin to the newest released version. 0, also when there is
    none newer, which it says; 1 after saying why."""
    root = context.current().root

    def change(tree: Path) -> changepr.Change:
        path = tree / CATALOG
        if not path.is_file():
            raise TaskRefused(f"there is no {CATALOG}")
        held = path.read_bytes()
        pinned = read(held, pin)
        version = newest(registry, pinned.modules)
        named = ", ".join(f"`{group}:{module}`" for group, module in pinned.modules)
        if _number(version) > _number(pinned.version) and not dry_run:
            path.write_bytes(moved(held, pin, pinned.version, version))
        return changepr.Change(
            f"Pin {pin} {version}", f"{named}: {pinned.version} -> {version}, the newest version in {registry}, seen by "
            f"run {changepr.run_id()}. The next run writes this branch anew: commit nothing to it.",
            f"{pin} is pinned to {pinned.version}, and the newest released version is {version}",
            lambda held, new: _pinned(held, pin) == _pinned(new, pin))
    if not dry_run:
        return changepr.propose(root, f"pin/{pin}", change)
    try:
        log.ok(f"dry run, on this checkout: {change(root).unchanged}; nothing was changed")
    except TaskRefused as refused:
        log.error(f"nothing to pin: {refused}")
        return 1
    return 0


def _number(version: str) -> tuple[int, ...]:
    return tuple(int(part) for part in version.split("."))


def read(catalog: bytes, pin: str) -> Pinned:
    """The version `pin` holds in the catalog, and the libraries that take theirs from it."""
    data = _parsed(catalog)
    versions, libraries = data.get("versions"), data.get("libraries")
    held = versions.get(pin) if isinstance(versions, Mapping) else None
    if held is None:
        raise TaskRefused(f"`[versions]` in {CATALOG} has no '{pin}'")
    if not isinstance(held, str) or not _RELEASED.fullmatch(held):
        raise TaskRefused(f"'{pin}' in {CATALOG} is {held!r}, and only a version X.Y.Z is moved")
    modules = []
    for library in libraries.values() if isinstance(libraries, Mapping) else ():
        version = library.get("version") if isinstance(library, Mapping) else None
        if isinstance(version, Mapping) and version.get("ref") == pin:
            group, _, module = str(library.get("module") or f"{library.get('group')}:{library.get('name')}").partition(":")
            modules.append((group, module))
    if not modules:
        raise TaskRefused(f"no `[libraries]` entry in {CATALOG} has `version.ref = \"{pin}\"`, so nothing says which library "
                          f"it pins")
    return Pinned(held, tuple(dict.fromkeys(modules)))


def _pinned(catalog: str, pin: str) -> object:
    """What `pin` holds in a catalog somebody may have edited: the text itself where it cannot be read."""
    try:
        return tomllib.loads(catalog)["versions"][pin]
    except (tomllib.TOMLDecodeError, KeyError, TypeError):
        return catalog


def _parsed(catalog: bytes) -> dict[str, object]:
    try:
        return tomllib.loads(catalog.decode("utf-8"))
    except (UnicodeDecodeError, tomllib.TOMLDecodeError) as broken:       # a key written twice is one of these
        raise TaskRefused(f"{CATALOG} cannot be read: {broken}") from None


def newest(registry: str, modules: Sequence[tuple[str, str]]) -> str:
    """The highest X.Y.Z the registry lists for every one of `modules`."""
    token = githubpackages.token()
    lists = [{version for version in maven.published(registry, group, module, token) if _RELEASED.fullmatch(version)}
             for group, module in modules]
    common = set.intersection(*lists)
    if not common:
        raise TaskRefused(f"{registry} lists no released version X.Y.Z of " + ", ".join(":".join(one) for one in modules))
    return max(common, key=_number)


def moved(catalog: bytes, pin: str, old: str, new: str) -> bytes:
    """`catalog` with the version of `pin` replaced and every other byte as it was. Which line that is, is proven and not
    guessed: the result has to read as the same catalog with this one version changed."""
    wanted = _parsed(catalog)
    wanted["versions"] = {**wanted["versions"], pin: new}                  # type: ignore[dict-item]  # `read` has seen it
    line = re.compile(rb"^[ \t]*[\"']?" + re.escape(pin.encode()) + rb"[\"']?[ \t]*=[ \t]*[\"'](" + re.escape(old.encode())
                      + rb")[\"']", re.MULTILINE)
    for found in line.finditer(catalog):
        made = catalog[:found.start(1)] + new.encode() + catalog[found.end(1):]
        if tomllib.loads(made.decode("utf-8")) == wanted:
            return made
    raise TaskRefused(f"{CATALOG} does not hold '{pin}' on a line of its own; write it as `{pin} = \"{old}\"` below `[versions]`")
