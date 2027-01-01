"""si#1485: the firn editor's binary on macOS, built on the Mac itself.

GraalVM's native-image builds for the system it runs on, so firn-builder, a Linux image, gives a Linux binary that the
editor on a Mac cannot start. On macOS with Apple silicon the same `firn projects run binary --only editor` runs on the
host instead, with firn's own macOS binary and the host's Gradle and native-image.

WHAT FIRN'S BUILDER HOLDS COMES OUT OF THE PINNED IMAGE: `/opt/firn`, which is firn's jars, its Gradle plugin and the
init script that names both (firn docs/07 section 9). They are the same files on every system, so the host builds over
what the image builds over, at one version, and asks no Maven registry. firn starts `gradle` by name, `--offline` and
with a Gradle home per project, so the init script and its three properties reach it through a `gradle` of ours, first
on the PATH of that run alone.

Measured on 2027-01-01 with firn v0.36.0 in a Linux container without firn's fixed paths: the editor's binary was built
and answered `--version` in 105 s. On a Mac: see si#1485.
"""
from __future__ import annotations

import os
import platform
import shlex
import shutil
import tempfile
from collections.abc import Mapping
from pathlib import Path

from simplon.adapters import docker, hostinstall, tools
from simplon.kernel import limits, log
from simplon.kernel.run import Result, run

#: The folder of the builder image that holds firn's part of a product's build, and what a copy of it must have.
INSIDE = "/opt/firn"
SCRIPT, JARS, PLUGIN = "firn.gradle", "lib", "gradle-plugin"
#: The first firn-builder whose init script takes the paths from outside the image (`firnBuilder.*`, firn#1136).
SINCE = (0, 29, 0)
#: The first bytes of a program: Linux's ELF, and Mach-O for 64 bits.
_KINDS = {b"\x7fELF": "Linux", b"\xcf\xfa\xed\xfe": "Darwin"}
_NAMES = {"Darwin": "macOS"}


def native(env: Mapping[str, str] | None = None) -> bool:
    """Whether the editor's binary is built on this host and not in the builder image."""
    return hostinstall.host_system(os.environ if env is None else env) != "Linux"


def refusal(env: Mapping[str, str] | None = None) -> str:
    """Why this host cannot build the editor's binary, or "" when it can."""
    env = os.environ if env is None else env
    system = hostinstall.host_system(env)
    if system == "Linux":
        return ""
    if system != "Darwin":
        return (f"simplon builds the editor's product binary on Linux and on macOS with Apple silicon, and this is "
                f"{system}. The builder image would give a Linux binary, which the editor here cannot start")
    if hostinstall.container_route(env):
        return ("the editor's product binary for macOS is built on the Mac itself, and this run is in a Linux container; "
                "run it with DELIVERY_ROUTE=venv")
    if platform.machine() != "arm64":
        return (f"firn has a macOS binary for Apple silicon (arm64) alone, and this is {platform.machine()}. The builder "
                f"image would give a Linux binary, which the editor here cannot start")
    return ""


def foreign(binary: Path, system: str) -> str:
    """The system `binary` was built for when that is not `system`, or "". A file of neither kind is not ruled on."""
    try:
        with binary.open("rb") as file:
            kind = _KINDS.get(file.read(4), "")
    except OSError:
        return ""
    return _NAMES.get(kind, kind) if kind and kind != system else ""


def _home(native_image: str) -> Path | None:
    """The JDK that holds `native_image`, for Gradle's `java` and compiler."""
    return next((above for above in Path(native_image).resolve().parents if (above / "bin" / "java").is_file()), None)


def _native_image(env: Mapping[str, str]) -> str:
    """native-image as firn's Gradle plugin finds it: `GRAALVM_HOME`'s, else the one on the PATH."""
    home = env.get("GRAALVM_HOME", "")
    return f"{home}/bin/native-image" if home else shutil.which("native-image", path=env.get("PATH")) or ""


def _answers(argv: list[str]) -> bool:
    return run(argv, timeout=hostinstall.VERSION_TIMEOUT_S, terminal=False).ok


def missing(env: Mapping[str, str]) -> list[str]:
    """What the host lacks for the build, each with the way to get it. Each tool is run and not only looked for: macOS has
    a `java` and a `clang` that exist and do nothing but say that they are not installed."""
    found = []
    graal = _native_image(env)
    if not graal or not _answers([graal, "--version"]):
        found.append(("GRAALVM_HOME names no JDK whose bin/native-image runs" if env.get("GRAALVM_HOME") else
                      "a JDK with native-image: GRAALVM_HOME is not set, and no native-image on the PATH runs")
                     + ". firn is built with BellSoft Liberica NIK 25 (https://bell-sw.com/pages/downloads/native-image-kit/); "
                       "install it and set GRAALVM_HOME to the folder that holds its bin/")
    if platform.system() == "Darwin" and not _answers(["xcode-select", "-p"]):
        found.append("Xcode's command line tools, whose linker native-image uses: run `xcode-select --install`")
    gradle = shutil.which("gradle", path=env.get("PATH"))
    java = {"JAVA_HOME": str(home)} if graal and (home := _home(graal)) else {}
    if gradle is None or not run([gradle, "--version"], env=java, timeout=limits.GH, terminal=False).ok:
        found.append("Gradle: `gradle --version` does not run; install it with `brew install gradle`")
    if not docker.reachable():
        found.append("docker, which hands over firn's jars from the builder image: the daemon does not answer; start it")
    return found


def builder(image: str, tag: str) -> Path | str:
    """firn's part of the builder `image`, copied out once for each `tag`; a str is the reason there is none."""
    kept = tools.bin_dir() / f"firn-builder-{tag}"
    if _whole(kept):
        return kept
    kept.parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=f".{kept.name}.", dir=kept.parent))
    try:
        container, lifecycle = docker.lifecycle()
        with docker.stopped_on_interrupt(container):
            created = run(["docker", "create", *lifecycle, image, "true"], timeout=limits.DOCKER_PULL, terminal=False)
            if not created.ok:
                return f"`docker create {image}` failed: {(created.err or created.out).strip() or '(it said nothing)'}"
            try:
                copied = run(["docker", "cp", f"{container}:{INSIDE}", str(staged := staging / kept.name)])
            finally:
                run(["docker", "rm", container])
        if not copied.ok:
            return f"copying {INSIDE} out of {image} failed: {(copied.err or copied.out).strip() or '(it said nothing)'}"
        if not _whole(staged):
            return f"{INSIDE} in {image} lacks {SCRIPT}, a jar in {JARS}/, or {PLUGIN}/, which a build on this host needs"
        shutil.rmtree(kept, ignore_errors=True)
        os.replace(staged, kept)
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    return kept


def _whole(folder: Path) -> bool:
    return (folder / SCRIPT).is_file() and any((folder / JARS).glob("*.jar")) and (folder / PLUGIN).is_dir()


def _gradle(gradle: str, held: Path, firn: Path) -> str:
    """The `gradle` firn starts: the host's, with what the builder image gives it from its fixed paths."""
    words = [gradle, "--init-script", str(held / SCRIPT), f"-PfirnBuilder.sdk={held / JARS}",
             f"-PfirnBuilder.executable={firn}", f"-PfirnBuilder.pluginRepository={held / PLUGIN}"]
    return f'#!/bin/sh\nexec {shlex.join(words)} "$@"\n'


def build(where: str, root: Path, image: str, tag: str, firn: Path, argv: list[str], timeout: int) -> Result | None:
    """Run `firn <argv>` on this host at `root`, over what the builder `image` holds; None, said, when it cannot start."""
    env = os.environ
    lacking = missing(env)
    if lacking:
        log.error(f"{where}: the editor's binary is built on this machine, and it lacks:")
        for what in lacking:
            log.error(f"  - {what}")
        return None
    held = builder(image, tag)
    if isinstance(held, str):
        log.error(f"{where}: {held}")
        return None
    graal = _native_image(env)
    home = _home(graal)
    with tempfile.TemporaryDirectory(prefix="firn-gradle-", dir=tools.bin_dir()) as directory:
        shim = Path(directory) / "gradle"
        shim.write_text(_gradle(str(shutil.which("gradle", path=env.get("PATH"))), held, firn), encoding="utf-8")
        shim.chmod(0o755)
        return run([str(firn), *argv], capture=False, cwd=str(root), timeout=timeout, terminal=False,
                   env={"PATH": os.pathsep.join([directory, env.get("PATH", "")]),
                        **({"JAVA_HOME": str(home)} if home else {})})
