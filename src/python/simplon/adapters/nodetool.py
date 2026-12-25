"""The Node gate: the host has Node, at the product's declared version, in the product's own build/tools (si#921).

WHY A KERNEL GATE. `deploy:dev-servers` runs the product's dev servers on the host, and a JavaScript server
is started with `node`, `npm` or `npx`. `support install` provisions them, as it does uv, gh and brew.

THE VERSION IS THE PRODUCT'S. Unlike uv, Node is not pinned in the kernel: the product says which release
its servers need in `node: { version: "<x.y.z>" }`, and a Node declared without one is a diagnosis
(`declared_version`), because the kernel has no version of its own to fall back on.

THE CHECKSUM COMES FROM THE RELEASE. With no version in the kernel there is no digest table either, so the
digest is the line for the archive in the `SHASUMS256.txt` that nodejs.org publishes in the same directory.
The limit is named: a digest fetched from the release it vouches for says that the archive is the one that
list describes (it catches a corrupted or truncated download and a substituted archive behind the same
host), not that the release is the one its maintainers signed. A list with no line for the archive is
FAILED naming the archive, never a download without a check.

PRESENT MEANS THE DECLARED VERSION. The probe is the absolute path `build/tools/bin/node --version`, not a
PATH lookup (a node found on PATH is somebody else's). `npm` and `npx` are not probed: they are scripts run
through `#!/usr/bin/env node`, so they need node on PATH, which this gate does not set. A probe that does not
answer within its limit is FAILED "could not ask", never "absent".

LAYOUT. The whole tree is extracted under `build/tools/node-v<ver>/`, because npm lives in
`lib/node_modules` and finds itself relative to its own path; `node`, `npm` and `npx` are symlinks from
`build/tools/bin` into it. The tree is extracted beside its target and renamed into place, so a failed
extract leaves no half tree.
"""
from __future__ import annotations

import os
import platform
import re
import shutil
import tarfile
import tempfile
from pathlib import Path
from typing import Mapping

from simplon.adapters import fetch, hostinstall, tools
from simplon.adapters.hostinstall import Outcome, State
from simplon.kernel import log
from simplon.kernel.run import run

TOOLCHAIN = "node"
_DIST = "https://nodejs.org/dist"
#: The programs linked into build/tools/bin; each is a path inside the extracted tree.
_LINKS = ("node", "npm", "npx")

_SYSTEMS = {"linux": "linux", "darwin": "darwin"}
_MACHINES = {"x86_64": "x64", "amd64": "x64", "aarch64": "arm64", "arm64": "arm64"}
_VERSION = re.compile(r"^\d+\.\d+\.\d+$")


def declared_version(data: Mapping[str, object], toolchains: tuple[str, ...], source: str) -> str | None:
    """The Node version the manifest declares; None when Node is not a declared toolchain.

    Diagnosis, each of them: Node declared without `node: { version: }`, a `node:` section for a product
    that does not declare the toolchain (the section would be read by nothing), a version that is not x.y.z.
    """
    section = data.get(TOOLCHAIN)
    if TOOLCHAIN not in toolchains:
        if section is not None:
            raise ValueError(f"{source}: `node:` is set but `node` is not in `toolchains:`; declare the "
                             "toolchain (support toolchain node) or remove the section")
        return None
    version = section.get("version") if isinstance(section, Mapping) else None
    if version is None:
        raise ValueError(f"{source}: `node` is a declared toolchain but there is no `node: {{ version: "
                         "\"<x.y.z>\" }}`; the kernel carries no Node version of its own")
    if not isinstance(version, str) or not _VERSION.match(version):
        raise ValueError(f"{source}: `node: {{ version: {version!r} }}` is not a release of the form "
                         "x.y.z (for example \"26.13.0\")")
    return version


def archive_name(version: str, system: str, machine: str) -> str | None:
    """The release archive for a platform.system() / platform.machine() pair, or None for a host Node
    publishes no archive this gate takes. Pure."""
    os_name = _SYSTEMS.get(system.lower())
    arch = _MACHINES.get(machine.lower())
    return f"node-v{version}-{os_name}-{arch}.tar.xz" if os_name and arch else None


def _tree(version: str) -> Path:
    return tools.bin_dir().parent / f"node-v{version}"


def _probe(binary: Path) -> str:
    """What `binary --version` prints; "" when it ran and said nothing usable.

    `hostinstall.NoAnswer` when it did not answer within its limit.
    """
    result = run([str(binary), "--version"], timeout=hostinstall.VERSION_TIMEOUT_S)
    if result.timed_out:
        raise hostinstall.NoAnswer(result.err.strip() or f"{binary} --version timed out after "
                                   f"{hostinstall.VERSION_TIMEOUT_S:g} s")
    return result.out.strip() if result.ok else ""


def _digest(listing: Path, archive: str) -> str | None:
    """The sha256 SHASUMS256.txt carries for `archive`, or None when it has no line for it."""
    for line in listing.read_text().splitlines():
        parts = line.split()
        if len(parts) == 2 and parts[1].lstrip("*") == archive:
            return parts[0]
    return None


def _install(archive: Path, name: str, version: str) -> None:
    """Extract the whole tree beside its target, rename it into place, then link the programs."""
    target = _tree(version)
    bin_dir = tools.bin_dir()
    top = name.removesuffix(".tar.xz")
    stage = Path(tempfile.mkdtemp(prefix=f".{target.name}.", dir=target.parent))
    try:
        with tarfile.open(archive) as tar:
            tar.extractall(stage, filter="data")
        if not (stage / top / "bin" / "node").is_file():
            raise RuntimeError(f"the Node archive holds no '{top}/bin/node'")
        old = stage / ".old"
        if target.exists():
            os.replace(target, old)
        os.replace(stage / top, target)
    finally:
        shutil.rmtree(stage, ignore_errors=True)
    bin_dir.mkdir(parents=True, exist_ok=True)
    for program in _LINKS:
        link = bin_dir / program
        staged = bin_dir / f".{program}.part"
        staged.unlink(missing_ok=True)
        try:
            os.symlink(os.path.relpath(target / "bin" / program, bin_dir), staged)
            os.replace(staged, link)
        finally:
            staged.unlink(missing_ok=True)


def ensure(version: str, *, env: Mapping[str, str] | None = None, container: bool = False,
           system: str | None = None, machine: str | None = None) -> Outcome:
    """Node PRESENT at `version`, INSTALLED, or why not. Every keyword defaults to this host; tests pass them."""
    try:
        return _ensure(version, env=env, container=container, system=system, machine=machine)
    except hostinstall.NoAnswer as silent:
        return Outcome(State.FAILED, f"could not ask node for its version: {silent}")


def _ensure(version: str, *, env: Mapping[str, str] | None, container: bool, system: str | None,
            machine: str | None) -> Outcome:
    env = os.environ if env is None else env
    system = system or platform.system()
    machine = machine or platform.machine()
    skip = hostinstall.machine_skip_reason(env, container)
    if skip:
        return Outcome(State.SKIPPED, skip)
    name = archive_name(version, system, machine)
    if name is None:
        return Outcome(State.NO_ROUTE, f"Node publishes no archive this gate takes for {system}/{machine}; "
                       "install Node by hand from https://nodejs.org/en/download")
    bin_dir = tools.bin_dir()
    binary = bin_dir / "node"
    if binary.exists():
        have = _probe(binary)
        if have == f"v{version}":
            return Outcome(State.PRESENT, f"{binary}, v{version}")
        log.info(f"node at {binary} is {have or 'not working'}, not v{version}; replacing it")
    base = f"{_DIST}/v{version}"
    scratch = bin_dir.parent
    scratch.mkdir(parents=True, exist_ok=True)
    listing, archive = scratch / "SHASUMS256.txt.part", scratch / f"{name}.part"
    log.info(f"node {version} missing; fetching {base}/{name}")
    try:
        try:
            fetch.download(f"{base}/SHASUMS256.txt", listing, label=f"node {version} checksums")
            digest = _digest(listing, name)
            if digest is None:
                return Outcome(State.FAILED, f"{base}/SHASUMS256.txt has no line for {name}; "
                               f"is {version} a Node release for this host?")
            fetch.download(f"{base}/{name}", archive, label=f"node {version}", sha256=digest)
            _install(archive, name, version)
        except (fetch.DownloadError, RuntimeError, tarfile.TarError, OSError) as failure:
            return Outcome(State.FAILED, f"could not provide node {version}: {failure}")
    finally:
        listing.unlink(missing_ok=True)
        archive.unlink(missing_ok=True)
    got = _probe(binary)
    if got != f"v{version}":
        return Outcome(State.FAILED, f"the node {version} install finished but {binary} reports "
                       f"{got or 'nothing usable'}")
    return Outcome(State.INSTALLED, f"{binary}, v{version}")
