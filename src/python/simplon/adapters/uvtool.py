"""The uv gate: the host has uv, at the pinned version, in the product's own build/tools/bin (si#921).

WHY A KERNEL GATE. `deploy:dev-servers` runs the product's dev servers on the host, and a Python server
is started with `uv run`. uv is not a thing every developer machine has, and a server that cannot start
because the program is missing is a stopped run. `support install` provisions it, as it does gh and brew.

PINNED RELEASE, NO PACKAGE MANAGER. uv is one static binary per host. Unlike oras it is not tried through
a package manager first: a manager's uv is whatever version that manager ships, and the dev servers are
started with the version the kernel measured. The archive is unpacked into build/tools/bin, which needs
no manager and no administrator, and only the two binaries (`uv`, `uvx`) are taken from it.

EVERY ARCHIVE CARRIES A PINNED SHA256 (si#668), the same way oras does: `_SHA256` holds the digests, which
were measured by downloading each `uv-<target>.tar.gz.sha256` uv publishes beside its assets on
2026-11-28. A table and not the published file at run time: a checksum fetched from the same release it
vouches for says only that the release is consistent with itself. Bump `UV_VERSION` and `_SHA256` together.

PRESENT MEANS THE PINNED VERSION. The probe is the absolute path `build/tools/bin/uv --version`, not a
PATH lookup (a uv found on PATH is somebody else's, at somebody else's version, and `deploy:dev-servers`
runs the one in build/tools/bin). A copy at another version, or one that does not run, is replaced. A
probe that does not answer within its limit is FAILED "could not ask", never "absent": installing over a
binary that merely hung would be the recurring defect.
"""
from __future__ import annotations

import os
import platform
import re
import tarfile
from pathlib import Path
from typing import Mapping

from simplon.adapters import fetch, hostinstall, tools
from simplon.adapters.hostinstall import Outcome, State
from simplon.kernel import log
from simplon.kernel.run import run

UV_VERSION = "0.13.10"
_RELEASES = "https://github.com/astral-sh/uv/releases/download"

#: The binaries taken from the archive; everything else in it (README, licences) stays out of bin.
_MEMBERS = ("uv", "uvx")

# (platform.system(), normalised machine) -> uv's target triple. Linux is musl: static, any libc.
_TARGETS = {
    ("linux", "x86_64"): "x86_64-unknown-linux-musl",
    ("linux", "aarch64"): "aarch64-unknown-linux-musl",
    ("darwin", "x86_64"): "x86_64-apple-darwin",
    ("darwin", "aarch64"): "aarch64-apple-darwin",
}
_MACHINES = {"x86_64": "x86_64", "amd64": "x86_64", "aarch64": "aarch64", "arm64": "aarch64"}

# target -> sha256 of that target's UV_VERSION archive; the content of the release's own `.sha256` files.
_SHA256 = {
    "x86_64-unknown-linux-musl": "5597970380083a340b7983af05a84824b4db1c62b7059c796935b7fd6dc95fd2",
    "aarch64-unknown-linux-musl": "68174084fe40b6300361c5b2038066120dc62c92920c22a0f31f6fc74b066b57",
    "aarch64-apple-darwin": "e419bf07533bdbf48795fc793601c834dd79db57a8c49ce8e25cfe3a8639958d",
    "x86_64-apple-darwin": "153e03197588204c04fc4c81cc4bafbfa4280222a385e4ee36a87aeec0ae63b4",
}

_VERSION_LINE = re.compile(r"^uv (\S+)")


def _target(system: str, machine: str) -> str | None:
    arch = _MACHINES.get(machine.lower())
    return _TARGETS.get((system.lower(), arch)) if arch else None


def asset_name(system: str, machine: str) -> str | None:
    """The release asset for a platform.system() / platform.machine() pair, or None for a host uv's
    pinned table has no row for. Pure."""
    target = _target(system, machine)
    return f"uv-{target}.tar.gz" if target else None


def _probe(binary: Path) -> str:
    """The version `binary --version` reports; "" when it ran and said nothing usable.

    `hostinstall.NoAnswer` when it did not answer within its limit.
    """
    result = run([str(binary), "--version"], timeout=hostinstall.VERSION_TIMEOUT_S)
    if result.timed_out:
        raise hostinstall.NoAnswer(result.err.strip() or f"{binary} --version timed out after "
                                   f"{hostinstall.VERSION_TIMEOUT_S:g} s")
    if not result.ok:
        return ""
    found = _VERSION_LINE.match(result.out.strip())
    return found.group(1) if found else ""


def _install(archive: Path, bin_dir: Path, target: str) -> None:
    """Extract `uv` and `uvx` from the archive into `bin_dir`, each through a temp file and os.replace."""
    bin_dir.mkdir(parents=True, exist_ok=True)
    with tarfile.open(archive) as tar:
        for name in _MEMBERS:
            member = f"uv-{target}/{name}"
            try:
                extracted = tar.extractfile(member)
            except KeyError:
                extracted = None
            if extracted is None:
                raise RuntimeError(f"the uv archive holds no '{member}'")
            staged = bin_dir / f".{name}.part"
            try:
                staged.write_bytes(extracted.read())
                staged.chmod(0o755)
                os.replace(staged, bin_dir / name)
            finally:
                staged.unlink(missing_ok=True)


def ensure(*, env: Mapping[str, str] | None = None, container: bool = False, system: str | None = None,
           machine: str | None = None) -> Outcome:
    """uv PRESENT at UV_VERSION, INSTALLED, or why not. Every parameter defaults to this host; tests pass them."""
    try:
        return _ensure(env=env, container=container, system=system, machine=machine)
    except hostinstall.NoAnswer as silent:
        return Outcome(State.FAILED, f"could not ask uv for its version: {silent}")


def _ensure(*, env: Mapping[str, str] | None, container: bool, system: str | None,
            machine: str | None) -> Outcome:
    env = os.environ if env is None else env
    system = system or platform.system()
    machine = machine or platform.machine()
    skip = hostinstall.machine_skip_reason(env, container)
    if skip:
        return Outcome(State.SKIPPED, skip)
    target = _target(system, machine)
    if target is None:
        return Outcome(State.NO_ROUTE, f"uv {UV_VERSION} has no pinned release for {system}/{machine}; "
                       "install uv by hand from https://github.com/astral-sh/uv/releases")
    bin_dir = tools.bin_dir()
    binary = bin_dir / "uv"
    if binary.is_file():
        have = _probe(binary)
        if have == UV_VERSION:
            return Outcome(State.PRESENT, f"{binary}, {UV_VERSION}")
        log.info(f"uv at {binary} is {have or 'not working'}, not {UV_VERSION}; replacing it")
    asset = f"uv-{target}.tar.gz"
    url = f"{_RELEASES}/{UV_VERSION}/{asset}"
    log.info(f"uv missing; fetching {url}")
    archive = bin_dir.parent / f"{asset}.part"
    try:
        try:
            fetch.download(url, archive, label=f"uv {UV_VERSION}", sha256=_SHA256[target])
            _install(archive, bin_dir, target)
        except (fetch.DownloadError, RuntimeError, tarfile.TarError, OSError) as failure:
            return Outcome(State.FAILED, f"could not provide uv: {failure}")
    finally:
        archive.unlink(missing_ok=True)
    got = _probe(binary)
    if got != UV_VERSION:
        return Outcome(State.FAILED, f"the uv {UV_VERSION} install finished but {binary} reports "
                       f"{got or 'nothing usable'}")
    return Outcome(State.INSTALLED, f"{binary}, {UV_VERSION}")
