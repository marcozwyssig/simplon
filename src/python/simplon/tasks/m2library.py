"""`build:m2-library` (si#1272): the kernel's M2 as a firn library jar, `simplon-m2` at the kernel's version.

WHO READS IT. A firn project of a product's own that extends the M2: cleon-firn's blueprint decorates
`simplon.manifest.Product`. Its `firn.toml` cannot name the M2 by version (firn's E106: a dependency is a path), so
it reads a jar on the classpath, `firn ... -cp <jar>` or Gradle's.

THE JAR IS THE INSTALLED KERNEL'S. Its files are the M2 this kernel carries (`manifestcheck.m2_source`), and its
version is this kernel's, so it cannot be another version's by being built. `test:manifest-model` with `library`
holds a jar on disk against the installed kernel again, because a kernel bump leaves the old jar where it was.

`tag` IS THE KERNEL'S OWN RELEASE. simplon's release publishes the jar (`build:maven-pack`, `release:maven`), and its
release job installs the kernel before it cuts the tag, so there the installed version is not yet the release's. Only
simplon's own checkout reads `tag`: a product's release tag names the product's version, never the metamodel's, and an
aggregate that passes its tag to every leaf must not relabel it.

THE LAYOUT IS FIRN'S. `firn library` writes the payload, its description and its fingerprint included; the kernel
only packs it, and compares the packed model with its own before the jar takes its place. The archive carries no
time and is written in name order, so one kernel and one firn give the same bytes.
"""
from __future__ import annotations

import os
import shutil
import zipfile
from pathlib import Path

import typer

from simplon import __version__
from simplon.adapters import docker
from simplon.kernel import log
from simplon.manifest import context, outputs
from simplon.tasks import buildcopy, firngen, imagefile, manifestcheck, toolchain
from simplon.tasks.vsix import release_version

COORDINATE = "build:m2-library"
LIBRARY_PARAM = "library"
#: Where the project is staged, below the output root, and where firn stages the payload in it.
STAGE = "m2-library"
PAYLOAD = "payload"
MANIFEST = "META-INF/MANIFEST.MF"
#: The oldest time a zip entry can carry, on every entry.
EPOCH = (1980, 1, 1, 0, 0, 0)


def pack(payload: Path, jar: Path) -> None:
    """Write the files of `payload` as `jar`, the same files always as the same bytes."""
    files = {path.relative_to(payload).as_posix(): path.read_bytes() for path in payload.rglob("*") if path.is_file()}
    with zipfile.ZipFile(jar, "w") as archive:
        for name, data in ((MANIFEST, b"Manifest-Version: 1.0\r\n\r\n"), *sorted(files.items())):
            entry = zipfile.ZipInfo(name, EPOCH)
            entry.compress_type = zipfile.ZIP_DEFLATED
            entry.external_attr = 0o644 << 16
            archive.writestr(entry, data)


def version_of(tag: str, root: Path) -> str:
    """The library's version: the installed kernel's, or `tag`'s where the product at `root` is the kernel itself."""
    if tag and Path(__file__).resolve() == (root / "src" / "python" / "simplon" / "tasks" / "m2library.py").resolve():
        return release_version(tag, manifestcheck.M2_PROJECT)
    return __version__


def build(ctx: typer.Context, image: str = "", library: str = "", tag: str = "", network: str | None = "none",
          timeout: int = firngen.FIRN_TIMEOUT) -> int:
    """Stage the M2, `firn library` in the pinned `image`, and pack what it staged into the path of the file entry
    `library`; firn's rc, or 1 with the reason. A red run leaves no jar of its own, and an older one as it was. In a
    job that can publish firn runs in a throwaway copy of the tree (si#1311, `tasks.buildcopy`)."""
    where = ctx.command_path or COORDINATE
    if firngen.no_limit(where, timeout):
        return 1
    entry, root = imagefile.file_entry(context.current().manifest_data(), library, COORDINATE, LIBRARY_PARAM)
    version = version_of(tag, root)
    m2 = manifestcheck.m2_source()
    reason = manifestcheck.m2_fault(m2)
    if reason:
        log.error(reason)
        return 1
    directory = outputs.root() / STAGE
    cwd = manifestcheck.container_cwd(directory)
    if cwd is None:
        return 1
    try:
        if directory.exists():
            shutil.rmtree(directory)
        manifestcheck.stage_m2(directory, m2, version)
    except OSError as exc:
        log.error(f"cannot stage the metamodel in {directory}: {exc}")
        return 1
    with buildcopy.tree(where, [(directory / PAYLOAD).relative_to(root).as_posix()]) as tree:
        got = toolchain.invocation(where, image=image, argv=["library", "--into", PAYLOAD], workdir="/workspace",
                                   env=None, caches=None, network=network, cwd=cwd, extra=[], tree=tree.root)
        if got is None:
            return 1
        result = docker.run_container(*got, timeout=timeout)
        if firngen.past_limit(where, "firn", result, timeout):
            return 1
        if result.rc != 0:
            firngen.name_rc(result.rc, who=where)
            return result.rc
        tree.bring_back()
    jar = root / str(entry.path)
    staged = directory / manifestcheck.STAGED_LIBRARY
    try:
        pack(directory / PAYLOAD, staged)
        fault = manifestcheck.library_fault(staged, m2, version)
        if fault:
            log.error(f"firn answered 0 and what it staged is not the metamodel: {fault}")
            return 1
        jar.parent.mkdir(parents=True, exist_ok=True)
        beside = jar.with_name(f".{jar.name}.new")
        shutil.copyfile(staged, beside)
        os.replace(beside, jar)
    except OSError as exc:
        log.error(f"cannot write {jar}: {exc}")
        return 1
    log.ok(f"wrote {jar.relative_to(root)}: {manifestcheck.M2_PROJECT} {version}, "
           f"{', '.join(manifestcheck.M2_PACKAGES)}")
    return 0
