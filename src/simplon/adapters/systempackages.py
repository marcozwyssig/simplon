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
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping

SECTION = "system_packages"

#: The package managers the section reads, in the order they are reported and passed.
MANAGERS = ("apt", "apk", "brew")

#: The build argument per declared manager is this prefix and the manager's name upper-cased.
ARG_PREFIX = "SYSTEM_PACKAGES_"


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
    return Package(name, version)


def build_arguments(declared: Mapping[str, tuple[Package, ...]]) -> dict[str, str]:
    """One build argument per declared manager, its entries joined by single spaces; `{}` when nothing is
    declared, so an undeclared manager gets no argument at all rather than an empty one."""
    return {ARG_PREFIX + manager.upper(): " ".join(str(package) for package in packages)
            for manager, packages in declared.items()}
