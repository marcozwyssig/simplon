"""`build:compile`, `test:host-file` and `test:host-gradle` - a binary built and run ON THE HOST (si#447, si#686, merged by
si#1233), and its tests run there (si#1248).

ONE TASK, THE TOOLCHAIN PINNED OR NOT (Marco, si#1233, 2026-12-16). `build:compile` runs the toolchain `tool:` names,
`target:` and `args:` after it, and holds the file at the `binary` entry's `path:` to its `platform:`. Without
`toolchains:` the host's toolchain runs: the build's own `gradlew` when there is one, else `gradle` on the PATH. With
`toolchains:` each one named is fetched, checked and put first on PATH; a `gradle` in a pinned toolchain's `bin/` runs
even where a wrapper exists, because pinning it is what was asked, and a pin with no Gradle in it (a JDK alone) leaves
the order above as it is. The log line says which gradle ran, so a run never claims a pin it did not use. `tool:` names the toolchain and this module holds one line per
toolchain (si#447: "the catalogue decides the ports and the toolchain decides how"). A free `argv` is not offered (si#1233):
reopened when a reachable product needs a toolchain the kernel does not run.

CMAKE AND DOTNET COMPILE IN A CONTAINER (si#1285), the kernel's toolchain of their language (`toolchain.named`, si#345), for
Linux on a host of the binary's architecture. What surrounds the compile is the same for every tool: the old file removed
first, the platform read off the new one. `dotnet publish` and not `dotnet build`: a build leaves a small ELF file of the
right platform that starts a .dll beside it and cannot run alone, and the header check would call it green. Rejected: both on
macOS and Windows, where nothing has measured them; reopened by a product that ships such a binary there.

WHY ON THE HOST. GraalVM's native-image does not cross-compile, so a macOS binary is built on macOS and a Windows
binary on Windows, and the GitHub-hosted machines that offer those (`runners.firn`: `github-macos-arm64`,
`github-windows-x64`) have no docker. Every toolchain command the kernel had (`toolchain:run`, `build:model-binary`,
`test:file`) starts a container, so none of them could run there (firn#1133, #1134, #1136 asked for this).

WHAT IS PINNED, AND HOW. Each `toolchains:` name is a `kind: file` entry with `url:` and `sha256:` - the checksum
policy of si#668: nothing downloaded runs unchecked. It is fetched by `build:fetch`'s own body, without its token (`without_token`:
the url record, the download cache under RUNNER_TOOL_CACHE on a runner, the checksum before anything is renamed
into place) and unpacked under `<output>/toolchains/<name>/`, once per sha256: a marker beside the tree names the
archive it came from, and a tree whose marker names another archive is unpacked again. Each toolchain's `bin/`
goes on PATH; the one that holds `java` becomes JAVA_HOME and GRAALVM_HOME.

WINDOWS NEEDS MSVC, and native-image needs its environment (cl.exe, the SDK's include and lib paths). The
runner image carries Visual Studio 2026 with the x64 C++ tools (actions/runner-images, Windows2025-VS2026 README,
image 20261207.335.1); `msvc_environment` finds it with vswhere and takes the environment `vcvarsall.bat x64`
sets, the way graalvm/setup-graalvm does (src/msvc.ts, read 2026-12-15), on every Windows build, pinned or not.
Where no Visual Studio answers, the run says so and goes on: setup-graalvm's own fallback is that "Native Image on
JDK 17+ can detect the Windows environment automatically", and if it cannot, native-image's own error says why. NOT
MEASURED on a Windows runner: nothing here can run one; the first real release run is the measurement.

THE PLATFORM IS A DIAGNOSIS, BOTH WAYS. An entry names its `platform:` (`darwin/arm64`, `windows/amd64`), and
both commands refuse one whose platform is not this host's: built elsewhere it would be uploaded under another
platform's name, and run elsewhere it would be a green smoke of a binary nobody checked on its own machine.

"NOTHING TO DO" AND "FAILED" ARE TWO ANSWERS, and a compile has a third way to look green. The entry's `path:` is
where the toolchain writes the binary, and the file there is REMOVED before the build: a file found there
afterwards is this run's, never the last one's left behind by a build that now writes elsewhere. A toolchain that
fails, does not answer within `timeout`, or cannot be started is red; a green toolchain that left no file at `path`
is red; and a file that is not an executable for the declared platform (`binary.file_platform`, read off its ELF,
Mach-O or PE header, not off its name) is red. Only a file that is all of that is green, with its size and sha256
said. A smoke that does not run writes no record, and `release:github-attach` refuses a file no record names
(si#553).

A WRITTEN TREE, COMPARED BYTE FOR BYTE (si#1249). With `written:` and `expected:` (both or neither) `test:host-file`
removes the written directory before the run and, after a green run, compares it with the checked-in expected one
(si#1273: a green compare removes the tree again, so no later step picks up its output as its own input; a tree that
cannot be removed then, or is still there after the removal, is red; a red compare or a red run keeps it, as the
evidence; two Windows limits of that removal are unmeasured, see `_cleared`):
every file that differs, is missing or is extra is named, an entry that is not a regular file is a difference, and an
empty or missing tree on either side is red, never "no differences". A written directory that would take anything
else with it (the expected tree, the file to run, its stdin, a file git tracks, git's own directory, a path out of the root through a
symlink) is refused before anything is removed, on the resolved paths. The bytes are compared as they are on every system; on a Windows checkout, which converts text
files to CRLF (core.autocrlf=true, si#1250), an expected tree is marked `-text` in the product's .gitattributes, and
a file that differs only in its line endings is said so. A parameter rather than a sibling command, so the tree
compared is the one this run wrote; a `test:tree` of its own is reopened when a product wants a tree compared that no
`test:host-file` run writes.

WHAT ELSE A RUN LEAVES (si#1292, Marco 2026-12-22). `removes:` lists the paths beside `written:` a run leaves behind
(firn's `.firn-cache/`): each is removed before the run and again after a green one, under `written:`'s guards, which
are asked again then, since the run may have moved what a path leads to; a red run keeps them. A listed path that is a symlink is removed as the link, never what it leads to. One the run did not
leave is said, not red. It needs no `written:`: a run that is not compared leaves things too. Rejected: everything the
run created, read off git (a git-ignored cache does not show, and with ignored files included unrelated ones go too),
and only what is new beside `written:` (a leftover of an earlier run stays). Reopened when a product cannot name what
its run leaves behind.

A GRADLE TEST TASK ON THE HOST (si#1248, `test:host-gradle`, `gradle_test`). The same preparation as `build:compile`
(`_stamped`, `_workdir`, `_toolchain`), then every test case of the JUnit XML the run wrote, said with its verdict;
no report is "did not run", never green. Its command is typically `advisory: true`, so a derived job reports it and
does not depend on it (`cipipeline.advisory_step`).

The output is si#447's `binary` kind (#1226); `test:host-file` and `release:github-attach` read it as the `file` it
refines, the attach with its `.sha256` (si#552, si#553). The entry and the host's platform are `binary`'s, the one
reader and the one mapping.
"""
from __future__ import annotations

import json
import os
import platform as host
import shlex
import shutil
import stat
import tarfile
import zipfile
from collections.abc import Callable, Iterable, Mapping, Sequence
from pathlib import Path, PurePosixPath
from typing import TypeVar, cast

from simplon.adapters import checksum, docker
from simplon.kernel import log
from simplon.kernel.run import Result, run, without_python_paths
from simplon.manifest import artifactsection, context, outputs
from simplon.manifest import results as results_mod
from simplon.manifest.layout import validate_relative_dir
from simplon.model import artifactschema
from simplon.tasks import binary, buildcopy, fetchfile, gitops, image, nuget, packageserver, profiles, toolchain

#: The manifest section both commands read, and the kind `build:compile` writes (`binary`'s reader).
SECTION = "artifacts"
ENTRY = binary.ENTRY
BUILD = "build:compile"
CHECK = "test:host-file"
TEST = "test:host-gradle"

#: si#1248: the JUnit files `test:host-gradle` reads and clears in its `results_from:` directory, at its top level: the
#: name Gradle's (and Surefire's) XML reports carry, so no other XML a directory holds is ever read or removed.
REPORT_GLOB = "TEST-*.xml"
#: Review of si#1248: last on Gradle's line, so a task Gradle would restore FROM-CACHE (an earlier run's reports, an
#: earlier run's verdict) runs instead.
NO_BUILD_CACHE = "--no-build-cache"
#: si#1248: a case's verdict, as the command says it and records it.
PASSED, FAILED, SKIPPED = "passed", "failed", "skipped"
#: si#1248: the heading the command's lines open with in `$GITHUB_STEP_SUMMARY`.
SUMMARY_HEADING = "### `{where}` on {platform}"

#: Where the toolchains are unpacked, under the output root (beside `tools/bin`, not among the kinds), and the
#: marker beside each tree naming the archive's sha256.
TOOLCHAINS = "toolchains"
MARKER = ".simplon-archive-sha256"

#: The toolchains `tool:` names that run on the host; `test:host-gradle` takes these alone.
TOOLS = ("gradle",)
#: si#1285: those that run in a container, each with the kernel's toolchain it is (`profiles.SETTINGS`), and the platforms they
#: compile for, as .NET names them.
CONTAINED = {"cmake": "cpp", "dotnet": "dotnet"}
RIDS = {"linux/amd64": "linux-x64", "linux/arm64": "linux-arm64"}
#: Where the tree is mounted for them: as in the scaffolded C++ commands, because CMake refuses a build directory it made elsewhere.
WORKDIR = "/src"

#: The seconds a compile may run when the command names no `timeout`. A native-image build of firn takes
#: minutes; a compile that hangs is neither green nor red, so there is always a limit.
DEFAULT_TIMEOUT = 3600

#: si#686, setup-graalvm's own lookup (src/msvc.ts): vswhere, asked for an installation with the x64 C++ tools.
VSWHERE = r"C:\Program Files (x86)\Microsoft Visual Studio\Installer\vswhere.exe"
VC_TOOLS = "Microsoft.VisualStudio.Component.VC.Tools.x86.x64"
VCVARSALL = r"VC\Auxiliary\Build\vcvarsall.bat"
#: How long each of the two MSVC questions may take; a hung one is no answer.
MSVC_TIMEOUT = 120

Runner = Callable[..., Result]


def host_platform() -> str:
    """This host as `<os>/<arch>`, "" for one no file can be declared for: `binary.host_platform`, the one mapping
    (si#447), so this module keeps no table of its own."""
    return binary.host_platform() or ""


def windows() -> bool:
    """Whether this host is Windows, by the same mapping."""
    return host_platform().startswith("windows/")


def _file_entry(document: Mapping[str, object], name: str, coordinate: str, port: str) -> artifactschema.FileEntry:
    """The `kind: file` entry `name` with its `path` validated. Handed the DOCUMENT, so the refusal census walks it
    (si#928). `imagefile.file_entry`'s reading, not imported: that module imports `pwd`, which Windows has not."""
    if not name:
        raise ValueError(f"which file? bind one with `{port}: {{ file: ... }}` from the `{SECTION}:` section, or "
                         f"pass --file")
    section = document.get(SECTION)
    section = section if isinstance(section, Mapping) else {}
    source = context.current().manifest_path.name
    if name not in section:
        raise ValueError(f"{source}: no artifact '{name}' in the `{SECTION}:` section; declared are: "
                         f"{', '.join(sorted(str(k) for k in section)) or '(none)'}")
    entry = artifactsection.entry(section, name, artifactschema.FileEntry, source, coordinate, param="file")
    path = validate_relative_dir(entry.path or "", f"{source}: '{SECTION}.{name}': 'path'",
                                 "give the file's path under the product root, e.g. 'build/release/files/x'",
                                 inside="the product root")
    return entry.model_copy(update={"path": path})


def _other_platform(entry: artifactschema.FileEntry, name: str, here: str) -> str:
    """Why `test:host-file` may not run `name` on this host, or "" when it may. A missing `platform:` is refused
    before this, by the port's `needs` (`artifactsection.entry`)."""
    if entry.platform != here:
        return (f"file '{name}' is for {entry.platform}, and this host is {here or 'a platform simplon cannot name'}"
                f" ({host.system()} {host.machine()}): a run here would be a smoke of a binary nobody ran on its own "
                f"machine - run it on its own machine (`runner: github-macos-arm64` or `github-windows-x64`)")
    return ""


# --- the toolchains ----------------------------------------------------------------------------------------


def unpack(archive: Path, sha256: str, dest: Path) -> None:
    """Unpack `archive` into `dest` unless `dest`'s marker already names `sha256`. Staged beside `dest` and renamed
    into place, so an interrupted unpack leaves no tree that looks finished."""
    marker = dest / MARKER
    if marker.is_file() and marker.read_text(encoding="utf-8").strip() == sha256:
        log.ok(f"{dest} already holds the archive {sha256[:12]}; nothing to unpack")
        return
    staged = dest.with_name(dest.name + ".unpacking")
    shutil.rmtree(staged, ignore_errors=True)
    staged.mkdir(parents=True)
    name = archive.name.lower()
    if name.endswith(".zip"):
        _unzip(archive, staged)
    elif name.endswith((".tar.gz", ".tgz", ".tar.xz", ".tar.bz2", ".tar")):
        with tarfile.open(archive) as tar:
            # The `data` filter: no absolute path, no `..`, no link out of the tree, no device - what an
            # archive from the internet may not do to this machine.
            tar.extractall(staged, filter="data")
    else:
        shutil.rmtree(staged, ignore_errors=True)
        raise ValueError(f"{archive.name} is not an archive {BUILD} unpacks (.zip, .tar.gz, .tgz, .tar.xz, .tar.bz2, "
                         f".tar)")
    (staged / MARKER).write_text(sha256 + "\n", encoding="utf-8")
    shutil.rmtree(dest, ignore_errors=True)
    os.replace(staged, dest)
    log.ok(f"unpacked {archive.name} to {dest}")


def _unzip(archive: Path, dest: Path) -> None:
    """A zip, with the unix mode each member carries: `zipfile` drops it, and Gradle's `bin/gradle` is then not
    executable on macOS. A member that would land outside `dest` is refused."""
    root = dest.resolve()
    with zipfile.ZipFile(archive) as zipped:
        for member in zipped.infolist():
            target = (dest / member.filename).resolve()
            if target != root and root not in target.parents:
                raise ValueError(f"{archive.name}: member {member.filename!r} would land outside {dest}")
            zipped.extract(member, dest)
            mode = (member.external_attr >> 16) & 0o777
            if mode and not member.is_dir():
                os.chmod(target, mode)


def bin_of(home: Path) -> tuple[Path, bool] | None:
    """The `bin/` directory of an unpacked toolchain, and whether it holds `java`: the shallowest one that holds
    `java` (a JDK's, under `Contents/Home` on macOS), else the shallowest one at all. None when there is none."""
    found: list[tuple[int, str, Path]] = []
    for path in home.rglob("bin"):
        relative = path.relative_to(home)
        if path.is_dir() and len(relative.parts) <= 5:
            found.append((len(relative.parts), str(relative), path))
    found.sort()
    for _, _, path in found:
        if (path / "java").is_file() or (path / "java.exe").is_file():
            return path, True
    return (found[0][2], False) if found else None


def vcvarsall_argv(vcvarsall: Path) -> list[str]:
    """The command that runs `vcvarsall.bat x64` and lists the environment it leaves, for a run IN THE SCRIPT'S OWN
    DIRECTORY. Its path has spaces, and a quoted path inside a list is escaped with backslashes cmd does not read; by
    its name alone the line needs no inner quotes, so it goes through `run` and its limit ends the whole tree."""
    return ["cmd", "/d", "/s", "/c", f".\\{vcvarsall.name} x64 >nul && set"]


def _failed(what: str, result: Result) -> str:
    """How `what` failed, in its own terms - a timeout, a start that did not happen, an rc."""
    if result.timed_out:
        return f"{what} gave no answer within {MSVC_TIMEOUT} s"
    if result.not_started:
        return f"{what} did not start: {result.not_started}"
    return f"{what} failed (rc {result.rc}): {(result.err or result.out).strip() or '(nothing)'}"


def msvc_environment(runner: Runner = run) -> dict[str, str] | None:
    """The environment `vcvarsall.bat x64` sets, as setup-graalvm takes it; None, said, when no Visual Studio with
    the x64 C++ tools answers or vswhere itself fails (said as its failure, not as an absence). Only what differs from
    this process's environment is returned; `with_msvc` merges it."""
    if not Path(VSWHERE).is_file():
        log.warn(f"no {VSWHERE}, so no Visual Studio was looked for; native-image may find MSVC itself "
                 f"(GraalVM for JDK 17 and later), and says so if it cannot")
        return None
    asked = runner([VSWHERE, "-products", "*", "-requires", VC_TOOLS, "-property", "installationPath", "-latest"],
                   timeout=MSVC_TIMEOUT)
    if not asked.ok:
        log.warn(f"{_failed('vswhere', asked)}; so MSVC was not set up, and native-image may find it itself, and "
                 f"says so if it cannot")
        return None
    installation = asked.out.strip().splitlines()[0].strip() if asked.out.strip() else ""
    vcvarsall = Path(installation) / VCVARSALL if installation else None
    if vcvarsall is None or not vcvarsall.is_file():
        log.warn(f"vswhere found no Visual Studio with {VC_TOOLS}"
                 + (f" ({vcvarsall} is missing)" if vcvarsall else "")
                 + "; native-image may find MSVC itself, and says so if it cannot")
        return None
    said = runner(vcvarsall_argv(vcvarsall), timeout=MSVC_TIMEOUT, cwd=str(vcvarsall.parent))
    if not said.ok:
        raise ValueError(f"{_failed(f'{vcvarsall} x64', said)}")
    return environment_delta(said.out, os.environ)


def with_msvc(env: Mapping[str, str], msvc: Mapping[str, str], toolchains: int) -> dict[str, str]:
    """`env` with MSVC's environment merged in, and exactly ONE `PATH`: the first `toolchains` entries of `env`'s
    (each toolchain's `bin/`) in front of the PATH vcvarsall printed, whatever case `set` spelt it in (`Path` on
    Windows). vcvarsall's PATH already holds the runner's, so nothing of it is lost."""
    merged = {**env, **{name: value for name, value in msvc.items() if name.upper() != "PATH"}}
    printed = [value for name, value in msvc.items() if name.upper() == "PATH"]
    if printed:
        merged["PATH"] = os.pathsep.join([*env["PATH"].split(os.pathsep)[:toolchains], printed[-1]])
    return merged


def words_of(argv: str, windows: bool) -> list[str]:
    """`argv` as words. On Windows a backslash is a path separator, not an escape (POSIX `shlex` reads `C:\\src` as
    `C:src`), so it is split in shlex's non-POSIX mode, which keeps backslashes and quotes, and the quotes around a
    word are then taken off."""
    if not windows:
        return shlex.split(argv)
    return [word[1:-1] if len(word) > 1 and word[0] == word[-1] and word[0] in "\"'" else word
            for word in shlex.split(argv, posix=False)]


def environment_delta(listing: str, before: Mapping[str, str]) -> dict[str, str]:
    """What `set`'s `NAME=value` lines say that `before` does not, names compared as Windows compares them."""
    known = {name.upper(): value for name, value in before.items()}
    delta: dict[str, str] = {}
    for line in listing.splitlines():
        name, sep, value = line.partition("=")
        if sep and name and known.get(name.upper()) != value:
            delta[name] = value
    return delta


def _toolchain_env(toolchains: Sequence[tuple[str, fetchfile.File]], base: Path,
                   where: str = BUILD) -> dict[str, str] | None:
    """Fetch and unpack each toolchain, and the environment they give the build: PATH with each `bin/` in front, in
    the order named, and JAVA_HOME and GRAALVM_HOME on the first that holds `java`. None, said, when one cannot be
    fetched. Handed the validated entries, not the document: `fetchfile.declared` has ruled on each already."""
    entries: list[str] = []
    env: dict[str, str] = {}
    for name, spec in toolchains:
        if fetchfile.without_token(name, where) != 0:
            log.error(f"{where}: toolchain '{name}' could not be fetched (above); nothing ran")
            return None
        root = context.current().root
        dest = base / name
        unpack(root / spec.path, spec.sha256, dest)
        found = bin_of(dest)
        if found is None:
            raise ValueError(f"{BUILD}: toolchain '{name}' unpacked to {dest} has no `bin/` directory, so nothing of "
                             f"it could go on PATH - is `{SECTION}.{name}` the archive of a toolchain?")
        directory, java = found
        entries.append(str(directory))
        if java and "JAVA_HOME" not in env:
            env["JAVA_HOME"] = env["GRAALVM_HOME"] = str(directory.parent)
        log.info(f"toolchain '{name}': {directory} on PATH" + (", JAVA_HOME and GRAALVM_HOME" if java else ""))
    env["PATH"] = os.pathsep.join([*entries, os.environ.get("PATH", "")])
    return env


def _gradle(workdir: Path, pinned: Sequence[tuple[str, str]]) -> tuple[str, str] | None:
    """The gradle that builds, and which one it is in words a log line can say. A Gradle among the pinned toolchains
    (`pinned`: each name with its `bin/`) first, so a pinned Gradle runs even where the build has a wrapper - pinning
    it is what was asked. Otherwise exactly what runs with nothing pinned: the build's own wrapper in `workdir`, else
    gradle on the host's PATH. A pinned JDK alone does not drop the wrapper. None when there is none."""
    for name, directory in pinned:
        found = shutil.which("gradle", path=directory)
        if found:
            return found, f"the pinned toolchain '{name}'"
    wrapper = workdir / ("gradlew.bat" if os.name == "nt" else "gradlew")
    if wrapper.is_file():
        return str(wrapper), "the build's own wrapper"
    found = shutil.which("gradle")
    return (found, "gradle on the host's PATH") if found else None


def _stamped(where: str, root: Path, args: Sequence[str] | None, tag: str) -> list[str] | None:
    """`args` with every `{tag}` replaced (si#1253): `tag`, else the checkout's derived version. None, said, when an
    item says `{tag}` and neither gives one."""
    stamped: list[str] = list(args or [])
    if any(isinstance(arg, str) and "{tag}" in arg for arg in stamped):
        version = resolved_tag(root, tag)
        if not version:
            log.error(f"{where}: {no_tag('`args:`')}")
            return None
        stamped = [image.expand_tag(arg, version) if isinstance(arg, str) else arg for arg in stamped]
    return stamped


def _workdir(where: str, root: Path, cwd: str) -> Path | None:
    """The directory the toolchain runs in: `cwd` under the root, or the root. None, said, when it is no directory."""
    workdir = root / validate_relative_dir(cwd, f"{where}: 'cwd'", "give a directory under the product root",
                                           inside="the product root") if cwd else root
    if not workdir.is_dir():
        log.error(f"{where}: `cwd: {cwd}` is no directory under the product root")
        return None
    return workdir


def _toolchain(where: str, pinned: Sequence[tuple[str, fetchfile.File]], workdir: Path,
               cwd: str) -> tuple[str, str, dict[str, str]] | None:
    """The gradle that runs and the environment it runs in, the one preparation `build:compile` and
    `test:host-gradle` share (si#1248): each pinned toolchain fetched, checked and put first on PATH, MSVC on
    Windows, then `_gradle`'s choice. None, said, when a toolchain cannot be fetched or no gradle is found. Handed the
    entries the caller read off the document, as `_toolchain_env` is."""
    env: dict[str, str] = {}
    bins: list[tuple[str, str]] = []
    if pinned:
        fetched = _toolchain_env(pinned, outputs.root() / TOOLCHAINS, where)
        if fetched is None:
            return None
        env = fetched
        # Each toolchain's `bin/`, in the order named: the first entries of the PATH `_toolchain_env` built.
        bins = list(zip((n for n, _ in pinned), env["PATH"].split(os.pathsep)))
    if windows():
        env = with_msvc({"PATH": os.environ.get("PATH", ""), **env}, msvc_environment() or {}, len(pinned))
    chosen = _gradle(workdir, bins)
    if chosen is None:
        log.error(f"{where}: " + (f"no gradle in the `bin/` of the pinned {', '.join(n for n, _ in pinned)}, " if pinned
                                  else "") +
                  f"no gradlew in {cwd or 'the product root'} and no gradle on the host's PATH, so nothing can "
                  f"run; pin a Gradle in `toolchains:`, check in the build's wrapper, or install Gradle on this "
                  f"host")
        return None
    return chosen[0], chosen[1], env


def _contained_line(tool: str, target: str, args: Sequence[str], path: str, platform: str) -> list[str]:
    """What compiles `target` in the container (si#1285). Pure.

    cmake: the scaffolded `configure` and `compile`, in one container, so both have one build directory; `args` go to the
    configure step, which is where a build type or a version is said. dotnet: one file that needs no .NET where it runs, written
    to `path`'s directory, so `path` does not name the framework."""
    if tool == "cmake":
        commands = profiles.PROFILES[CONTAINED[tool]].commands
        configure, compile_ = (cast("list[str]", commands[step]["argv"]) for step in ("configure", "compile"))
        return ["sh", "-c", f"{shlex.join([*configure, *args])} && {shlex.join([*compile_, '--target', target])}"]
    return ["dotnet", "publish", target, "-c", "Release", "-r", RIDS[platform], "--self-contained", "true",
            "-p:PublishSingleFile=true", "-o", f"{WORKDIR}/{PurePosixPath(path).parent}", *args]


def _contained(where: str, tool: str, argv: list[str], path: str, cwd: str, timeout: int) -> Result | None:
    """Run `argv` in the kernel's toolchain for `tool` over the tree, or over a throwaway copy of it in a job that can publish
    (si#1311), from which `path` comes back. None, said, when it was refused before it ran."""
    try:
        image_, env = toolchain.named(CONTAINED[tool], where, WORKDIR, env=nuget.DOTNET_ENV if tool == "dotnet" else None)
        with buildcopy.tree(where, [path]) as tree, packageserver.of(where, context.current().root) as server:
            line = toolchain.invocation(where, image=image_, argv=argv, workdir=WORKDIR, env=env, caches=None, network=None,
                                        cwd=cwd or None, extra=[], tree=tree.root, server=server)
            if line is None:
                return None
            result = docker.run_container(*line, timeout=timeout)
            if result.rc != 0 and server.used:
                log.error(server.blamed(result.rc))
            if result.ok:
                tree.bring_back()
            left = server.left_behind()
    except ValueError as refused:
        log.error(str(refused))
        return None
    if left:
        log.error(left)
        return None
    return result


def resolved_tag(root: Path, tag: str) -> str:
    """What `{tag}` stands for: `tag` when one was given, else the version the product's own checkout derives
    (`image.provenance`, the describe `build:image` stamps as VERSION), else "" - said by provenance's warning. The one
    resolution both commands use (si#1253): `test:host-file`'s `expect:` and `build:compile`'s `args:`."""
    return tag or image.provenance(root).get(image.VERSION_ARG, "")


def no_tag(said: str) -> str:
    """The refusal both commands give when `said` holds `{tag}` and `resolved_tag` found nothing: one wording, naming
    `--tag` and the `with:` key alike, since either sets the one parameter. `image.provenance` has just warned what
    git answered, in an image build's words; this says which of them do not apply here (`walk.run_key` does the
    same for a walk)."""
    return (f"{said} says {{tag}}, and no tag was given and no version could be derived from the product's own git "
            f"checkout (the warning above says what git answered; its words about VERSION/REVISION build arguments "
            f"and the Dockerfile are build:image's, not this command's); pass --tag, or `tag:` under `with:`")


def build(name: str = "", tool: str = "", target: str = "", args: Sequence[str] | None = None,
          toolchains: Sequence[str] | None = None, cwd: str = "", timeout: int = DEFAULT_TIMEOUT, tag: str = "") -> int:
    """Compile `target` with `tool` in `cwd` - with the host's toolchain, or with `toolchains` fetched, checked and put
    first - and hold the file at the binary entry `name`'s `path` to its `platform:`. rc 1, said, for every way the
    binary is not there and right.

    si#1253: every `{tag}` in an `args:` item is replaced with `tag`, else with the checkout's derived version
    (`resolved_tag`), so a host-built binary can carry the version its smoke expects (`-PfirnVersion={tag}`). Args
    without `{tag}` need neither. With `{tag}` and neither, it is refused naming `--tag`: an unstamped binary would
    say a version nobody released."""
    ctx = context.current()
    document = ctx.manifest_data()
    entry, path = binary.declared(document, name)
    platform = entry.platform or ""
    where = f"{BUILD} '{name}'"
    if tool not in (*TOOLS, *CONTAINED):
        log.error(f"{where}: `tool: {tool}` is {'empty' if not tool else 'no toolchain this kernel runs'}; "
                  f"the toolchains are {', '.join((*TOOLS, *CONTAINED))}")
        return 1
    if not target.strip():
        log.error(f"{where}: no `target:`, so there is nothing to build; give the {tool} "
                  + {"cmake": "target that writes {0}, e.g. `demo`", "dotnet": "project that writes {0}, e.g. `src/Demo/Demo.csproj`"}.get(
                      tool, "task that writes {0}, e.g. `:cli:nativeCompile`").format(path))
        return 1
    if timeout <= 0:
        log.error(f"{where}: `timeout: {timeout}` is no limit, and a compile without one has no verdict; give "
                  f"`timeout:` in seconds, greater than 0, or leave it out for {DEFAULT_TIMEOUT}")
        return 1
    if isinstance(args, str):
        log.error(f"{where}: `args:` is a list, one item per argument, and it is the string {args!r}; write "
                  f"`args: [{args}]`, splitting it where the words part")
        return 1
    if isinstance(toolchains, str):
        log.error(f"{where}: `toolchains:` is a list of `kind: file` archives with url and sha256 (GraalVM, "
                  f"Gradle), and it is the string {toolchains!r}; write `toolchains: [{toolchains}]`")
        return 1
    if tool in CONTAINED and toolchains:
        log.error(f"{where}: `toolchains:` puts programs on this host's PATH, and {tool} runs in the kernel's own image, which "
                  f"would not see them; leave `toolchains:` out")
        return 1
    if tool in CONTAINED and platform not in RIDS:
        log.error(f"{where}: the kernel has no {tool} toolchain for {platform}; it compiles for {' and '.join(RIDS)}")
        return 1
    here = host_platform()
    if not here:
        log.error(f"{where}: this host is {host.system()}/{host.machine()}, which is no `<os>/<arch>` a binary "
                  f"declares, so nothing can be compiled for {platform} here")
        return 1
    if here != platform:
        log.error(f"{where}: the binary is declared for {platform} and this host is {here}; a native compiler "
                  f"builds for the host it runs on, so run this command on a {platform} host (`runner: "
                  f"github-macos-arm64` or `github-windows-x64`), or bind the binary built for this one")
        return 1
    root = ctx.root
    stamped = _stamped(where, root, args, tag)
    if stamped is None:
        return 1
    workdir = _workdir(where, root, cwd)
    if workdir is None:
        return 1
    out = root / path
    if out.is_dir():
        log.error(f"{where}: {path} is a directory, and a binary is one file; give the file's path in `path:`")
        return 1
    # Removed first, so a file there afterwards is this run's (the module docstring); by the host's tool once it was found.
    if tool in CONTAINED:
        argv = _contained_line(tool, target, stamped, path, platform)
        out.unlink(missing_ok=True)
        log.info(f"{where}: {shlex.join(argv)} in {cwd or '.'} for {platform}, in the kernel's toolchain '{CONTAINED[tool]}'")
        ran = _contained(where, tool, argv, path, cwd, timeout)
        if ran is None:
            return 1
        starts, result = "docker", ran
    else:
        pinned = [(each, fetchfile._from_document(document, each, ctx.manifest_path.name)) for each in toolchains or ()]
        chosen = _toolchain(where, pinned, workdir, cwd)
        if chosen is None:
            return 1
        starts, which, env = chosen
        out.unlink(missing_ok=True)
        argv = [starts, target, *stamped]
        # The whole argv after `{tag}` (si#1253), not `shown`'s first words: the args are the manifest's own text, and
        # which version was stamped is what the line is read for.
        said = shlex.join([Path(starts).name, *map(str, argv[1:])])
        log.info(f"{where}: {said} in {cwd or '.'} for {platform}: {tool} is {which}"
                 + (f", with {', '.join(n for n, _ in pinned)} pinned first on PATH" if pinned else ""))
        result = run(argv, capture=False, cwd=str(workdir), timeout=timeout, env=env or None)
    if result.timed_out:
        log.error(f"{where}: {tool} did not finish within {timeout} s and was stopped; the compile has no "
                  f"verdict. Find what hangs, or raise `timeout:`")
        return 1
    if result.not_started:
        log.error(f"{where}: {starts} could not be started: {result.not_started}")
        return 1
    if result.rc != 0:
        log.error(f"{where}: {tool} {target} failed with rc {result.rc}; nothing was compiled")
        return 1
    if not out.is_file():
        log.error(f"{where}: {tool} {target} was green and left nothing at {path}, so no binary was compiled "
                  f"(simplon's verdict, rc 1); point `path:` at the file {target} writes")
        return 1
    found = binary.file_platform(out)
    if found != platform:
        log.error(f"{where}: {path} is {found}, and the entry declares {platform} (simplon's verdict, rc 1)")
        return 1
    log.ok(f"{where}: compiled {path} for {platform}, {out.stat().st_size} bytes, sha256 "
           f"{checksum.sha256_of(out)}")
    return 0


def check(file: str = "", argv: str = "", expect: str = "", rc: int = 0, tag: str = "", stdin: str = "",
          timeout: int = 0, results: str = "", written: str = "", expected: str = "",
          removes: Sequence[str] | None = None) -> int:
    """Run the file `file` names on this host and check its answer, writing `test:file`'s record (si#553): an
    earlier record is removed before any refusal, a refused run writes none, a red run writes its verdict. With
    `written` and `expected` (si#1249) the tree the run writes is removed first and compared byte for byte with the
    expected one after a green run (`compare_trees`), and removed again after a green compare (si#1273). Each path
    of `removes` (si#1292) is removed before the run and after a green one."""
    record_path = results_mod.path_of(results) if results else None
    if record_path is not None:
        record_path.unlink(missing_ok=True)
    if timeout <= 0:
        log.error(f"{CHECK} has no `timeout`, and a run without a limit has no verdict; give `timeout:` in seconds, "
                  f"greater than 0, e.g. `with: {{ timeout: 30 }}`")
        return 1
    ctx = context.current()
    entry = _file_entry(ctx.manifest_data(), file, CHECK, "consumes")
    here = host_platform()
    other = _other_platform(entry, file, here)
    if other:
        log.error(other)
        return 1
    root, path = ctx.root, str(entry.path)
    stdin_text = ""
    if stdin:
        fed = root / validate_relative_dir(stdin, "`stdin`", "give the file under the product root",
                                           inside="the product root")
        if not fed.is_file():
            log.error(f"`stdin:` names {fed}, which is not a file under {root}; give the file to feed the run")
            return 1
        with open(fed, encoding="utf-8", newline="") as stream:  # as written: LSP frames with \r\n
            stdin_text = stream.read()
    guarded = (("file", path), *((("stdin", stdin),) if stdin else ()))
    trees = _looked(lambda: _trees(root, written, expected, guarded))
    if isinstance(trees, str):
        log.error(f"{CHECK}: {trees}")
        return 1
    wants = trees[1] if trees is not None else None
    leftovers = _leftovers(root, removes, wants, guarded)
    if isinstance(leftovers, str):
        log.error(f"{CHECK}: {leftovers}")
        return 1
    if not (root / path).is_file():
        log.error(f"file '{file}' has nothing at {path}, so there is nothing to run; build it first "
                  f"(`{BUILD}` with `produces: {{ binary: {file} }}`)")
        return 1
    wanted = expect
    if "{tag}" in expect:
        resolved = resolved_tag(root, tag)
        if not resolved:
            log.error(f"{CHECK}: {no_tag('`expect:`')}")
            return 1
        wanted = image.expand_tag(expect, resolved)
    if trees is not None:
        # si#1249: the run's own tree or none: a tree an earlier run left would compare green without this one.
        _, cleared = _cleared(trees[0], "before the run",
                              "what an earlier run left there would be compared as this run's")
        if cleared:
            log.error(f"{CHECK}: {cleared}")
            return 1
    for shown, left_at in leftovers.items():
        there, cleared = _cleared(left_at, "before the run", "the run would start from what an earlier one left",
                                  f"`removes: {shown}` at")
        if cleared:
            log.error(f"{CHECK}: {cleared}")
            return 1
        if there:
            log.info(f"{CHECK}: removed `removes: {shown}` before the run; an earlier run had left it")
    subject = "sha256:" + checksum.sha256_of(root / path)
    verdict, got = _run_file(root / path, argv, stdin_text, wanted, rc, timeout)
    tree: dict[str, object] | None = None
    uncompared = {"written": written, "expected": expected, "compared": False, "verdict": None, "removed": False}
    if trees is not None and verdict == 0:
        # si#1292: the run may have moved what the paths lead to (a parent replaced by a symlink, a link repointed), so
        # both are resolved and guarded again; a tree at another place was not cleared, and may be an earlier run's.
        now = _looked(lambda: _trees(root, written, expected, guarded, AFTER))
        if now != trees:
            log.error(f"{CHECK}: " + (now if isinstance(now, str) else
                      f"the run moved `written: {written}` or `expected: {expected}`: they led to {trees[0]} and "
                      f"{trees[1]} before it and lead elsewhere now, so what is there may not be this run's; nothing "
                      f"was compared or removed"))
            verdict, tree = 1, uncompared
        else:
            compared = _looked(lambda: compare_trees(*trees, written=written, expected=expected))
            if isinstance(compared, str):  # a process the run left behind may still write there
                log.error(f"{CHECK}: `written: {written}` and `expected: {expected}` could not be compared: {compared}")
                verdict, tree = 1, uncompared
            else:
                tree = {**compared, "removed": False}
                verdict = 0 if tree["verdict"] == 0 else 1
            if verdict:
                log.info(f"{CHECK}: kept `written: {written}` as the evidence of the difference")
    elif trees is not None:
        log.error(f"{CHECK}: the run was red, so `written: {written}` was not compared with `expected: {expected}`")
        tree = uncompared
    swept: dict[str, str] = {}
    if verdict == 0:
        # Every `removes:` path is looked at before anything goes: one under `written:` was there, and one refused stops
        # all of it. Each is guarded once more directly before its own removal, `written:` too.
        def aim(name: str) -> tuple[Path, bool] | str:
            return _looked(lambda: _aim(root, name, leftovers[name], wants, guarded))

        aims = {name: aim(name) for name in leftovers}
        refused = any(isinstance(each, str) for each in aims.values())
        if tree is not None and trees is not None and not refused:
            # si#1273: a tree left after a green compare is picked up by a later step (firn's acceptance level copied
            # a fixture whole and saw gen/). `_trees` already made it the run's own: no tracked file, not the file,
            # its stdin or the expected tree. A red compare keeps it: it is the evidence of the difference.
            now = _looked(lambda: _trees(root, written, expected, guarded, AFTER))
            if now != trees:
                refused = True
                verdict = 1
                log.error(f"{CHECK}: `written: {written}` was not removed: "
                          + (now if isinstance(now, str) else "what it leads to was moved after the compare"))
            else:
                _, left = _cleared(trees[0], "after the green compare",
                                   "a later step would pick it up as its own input")
                if left:
                    log.error(f"{CHECK}: {left}")
                    verdict = 1
                else:
                    tree["removed"] = True
                    log.ok(f"{CHECK}: removed `written: {written}` after the green compare")
        swept = _sweep(aims, aim, refused)
        verdict = 1 if "failed" in swept.values() else verdict
    elif leftovers:
        swept = _kept(leftovers)
    if record_path is not None:
        record_path.parent.mkdir(parents=True, exist_ok=True)
        record_path.write_text(json.dumps({
            "file": file, "verdict": verdict,
            "runs": [{"reference": path, "id": subject, "platform": entry.platform, "argv": argv, "expected_rc": rc,
                      "rc": got, "verdict": verdict}],
            **({"tree": tree} if tree is not None else {}),
            **({"removes": swept} if swept else {})}, indent=2) + "\n", encoding="utf-8")
    return verdict


def _run_file(path: Path, argv: str, stdin_text: str, expect: str, rc: int,
              timeout: int) -> tuple[int, int | None]:
    """One run of the file: its verdict and its own rc, None when it gave none. Without the caller's Python paths
    (si#1304): a zipapp that forgot to bundle its module was green, because it found it on `PYTHONPATH`
    or in the user site."""
    shown = PurePosixPath(path.as_posix()).name
    result = run([str(path), *words_of(argv, windows())], timeout=timeout, input_text=stdin_text, cwd=str(path.parent),
                 env=without_python_paths(), inherit=False)
    if result.timed_out:
        log.error(f"{shown} gave no answer within {timeout} s; it was stopped")
        return (1, None)
    if result.not_started:
        log.error(f"{shown} could not be started: {result.not_started}")
        return (1, None)
    if result.rc != rc:
        log.error(f"{shown} exited {result.rc}" + (f", and {rc} was expected" if rc else "") + "\n"
                  + image._indented(result))
        return (result.rc or 1, result.rc)
    if refused := image.unsaid(shown, result, expect):
        log.error(refused)
        return (1, result.rc)
    log.ok(f"ran {shown} on {host_platform()}")
    return (0, result.rc)


#: When a `written:` or `removes:` path is removed, as the refusals say it.
BEFORE, AFTER = "before the run", "after the green run"

#: The variables that make git answer for another repository or another index, or read a pathspec another way. A git
#: hook hands the first ones to what it runs, and each of them made a tracked file read as untracked (si#1292).
FOREIGN = ("GIT_DIR", "GIT_COMMON_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY",
           "GIT_LITERAL_PATHSPECS", "GIT_GLOB_PATHSPECS", "GIT_NOGLOB_PATHSPECS", "GIT_ICASE_PATHSPECS")

T = TypeVar("T")


def _looked(look: Callable[[], T]) -> T | str:
    """What `look` finds, or why the disk did not answer, as a refusal: a path nobody could look at is not absent."""
    try:
        return look()
    except (OSError, RuntimeError) as exc:  # RuntimeError: `Path.resolve` on a symlink loop before Python 3.13
        return f"a path could not be looked at ({exc}), and nothing is removed that was not looked at first"


def _trees(root: Path, written: str, expected: str, guarded: Sequence[tuple[str, str]] = (),
           when: str = BEFORE) -> tuple[Path, Path] | str | None:
    """si#1249: the written and the expected tree, resolved, None when neither is named, or what is wrong.

    Both or neither: a written tree with nothing to compare it with, or the reverse, would be a check that checks
    nothing. The written tree is removed before the run, so it is refused before anything is removed when it would
    take something else with it: the expected tree, a path `guarded` names (the file to run, the stdin to feed), or
    anything git tracks. Each check is on the RESOLVED paths, so a symlinked component can neither alias the two trees
    (compared with itself, green) nor point the removal out of the product root. The expected tree must hold a file
    before anything runs, since an empty one would make "wrote nothing" equal."""
    if not written and not expected:
        return None
    if not (written and expected):
        given, absent = ("written", "expected") if written else ("expected", "written")
        return (f"`{given}:` is given without `{absent}:`, and a tree is compared only with another; give both, "
                f"e.g. `written: tests/case/gen, expected: tests/case/expected`, or neither")
    hint = "give a directory under the product root, e.g. `tests/case/gen`"
    try:
        out = validate_relative_dir(written, "`written:`", hint, inside="the product root")
        want = validate_relative_dir(expected, "`expected:`", hint, inside="the product root")
    except ValueError as exc:
        return str(exc)
    base = root.resolve()
    out_r, want_r = (root / out).resolve(), (root / want).resolve()
    for word, given, real in (("written", out, out_r), ("expected", want, want_r)):
        if real == base or not real.is_relative_to(base):
            return (f"`{word}: {given}` resolves to {real}, which is not a directory under the product root {base} "
                    f"(a symlink on the way leads out); {hint}")
    if _holds(out_r, want_r) or _holds(want_r, out_r):
        return (f"`written: {out}` and `expected: {want}` overlap ({out_r} and {want_r}), and the written tree is "
                f"removed {when}, so the expected one would go with it; give two separate directories")
    if taken := _taken(base, "written", out, "the written tree", (out_r,), root, guarded, when):
        return taken
    if not any(kind == "file" for kind, _ in _entries(want_r).values()):
        return (f"`expected: {want}` holds no file under {root}, so nothing could differ from it; check in the "
                f"expected tree, or check out the commit that has it")
    return (out_r, want_r)


def _taken(base: Path, word: str, given: str, what: str, places: Sequence[Path], root: Path,
           guarded: Sequence[tuple[str, str]], when: str) -> str:
    """What the removal of `places` would take with it that is not the run's - a path `guarded` names, a git directory,
    or anything git tracks - or "". `word: given` is the declaration, `what` the name of the thing removed, `when` the
    removal asked about. One guard for `written:` and `removes:`; a git that cannot answer is a refusal, never "nothing
    tracked".

    GIT'S OWN DIRECTORY IS ASKED FOR (si#1292): `git ls-files -- .git` answers nothing with rc 0. In a worktree `.git`
    is a file, and the checkout's and the common directory lie elsewhere. A path with a `.git` component is refused in
    whatever repository it lies.

    WHAT GIT LISTS IS HELD TO THE DISK. Git matches a path by its spelling, and a disk that folds case (macOS, Windows)
    finds `tests/case` under `Tests/case` too, so git is asked for every spelling (`:(icase)`), and a match counts when
    `_holds` finds it at the path: on a disk that keeps case, `gen/` beside a tracked `Gen/` is another path. Git folds
    ASCII only.

    THE INNER REPOSITORY IS ASKED TOO: the product's index names a submodule, and a nested clone not at all, and none of
    their files. Asked from the parent of the path, so an inner repository named as a whole is not asked about itself:
    a clone the run made (CMake's `build/_deps`) can be named, a submodule is in the product's index."""
    shown = f"`{word}: {given}`"
    for need, path in guarded:
        if any(_holds(place, (root / path).resolve()) for place in places):
            return (f"{shown} holds {path}, the {need} this run needs, and {what} is removed {when}; give a path the "
                    f"run writes and nothing else lives in")
    own_dir = (f"{shown} would take git's own directory or a part of it (%s), and {what} is removed {when}; give a "
               f"path the run writes and nothing else lives in")
    for inside in (given, *(place.relative_to(base).as_posix() for place in places)):
        if any(part.casefold() == ".git" for part in inside.split("/")):
            return own_dir % inside
    asked: list[Path] = []
    for at in (base, *(_directory_above(place) for place in places)):
        repository = _repository(at)
        if not isinstance(repository, str) and not _holds(repository[0], at):
            repository = f"it answers for {repository[0]}, which does not hold {at}"
        if isinstance(repository, str):
            return (f"git could not say whether {shown} holds tracked files ({repository}), and {what} is removed "
                    f"{when}; run it in the product's git checkout")
        top, directories = repository
        if top in asked:
            continue
        asked.append(top)
        for own in directories:
            if any(_holds(place, own) or _holds(own, place) for place in places):
                return own_dir % own
        tracked = _tracked_in(top, places)
        if isinstance(tracked, str):
            return (f"git could not say whether {shown} holds tracked files ({tracked}), and {what} is removed {when}; "
                    f"run it in the product's git checkout")
        if tracked:
            first = tracked[0].relative_to(base).as_posix() if tracked[0].is_relative_to(base) else str(tracked[0])
            return (f"{shown} holds {len(tracked)} file(s) git tracks (first: {first}), and {what} is removed {when}; "
                    f"give a path the run writes and git does not track")
    return ""


def _directory_above(place: Path) -> Path:
    """The nearest directory above `place` that is there: where git is asked which repository `place` lies in."""
    for each in place.parents:
        found = _lstat(each)
        if found is not None and stat.S_ISDIR(found.st_mode):
            return each
    return place.parent


def _answer(result: Result) -> str:
    return f"rc {result.rc}: {(result.err or result.not_started or 'no answer').strip()}"


def _repository(at: Path) -> tuple[Path, tuple[Path, ...]] | str:
    """The repository git finds from `at`: its top directory and its own directories; or why it gave no answer.

    An index that is not there is no answer once something was committed: `git ls-files` lists nothing with rc 0 then."""
    said = gitops.git(at, "rev-parse", "--show-toplevel", "--git-dir", "--git-common-dir", "--git-path", "index",
                      without=FOREIGN)
    lines = said.out.splitlines()
    if not said.ok or len(lines) != 4:
        return _answer(said)
    top, own, common, index = ((at / line).resolve() for line in lines)
    if _lstat(index) is None:
        head = gitops.git(at, "rev-parse", "--verify", "--quiet", "HEAD", without=FOREIGN)
        if head.rc != 1:  # 1: no commit yet, so nothing can be missing from the index
            return f"its index {index} is not there, and it has commits"
    return (top, (own, common))


def _tracked_in(top: Path, places: Sequence[Path]) -> list[Path] | str:
    """The files the repository at `top` tracks at or under `places`, or why git gave no answer."""
    asked = []
    for place in places:
        above = next((each for each in (place, *place.parents) if each == top or _same_entry(each, top)), None)
        if above is not None:  # none: the place lies outside this repository
            asked.append(f":(icase){place.relative_to(above).as_posix()}")
    if not asked:
        return []
    listed = gitops.git(top, "ls-files", "-z", "--", *asked, without=FOREIGN)
    if not listed.ok:
        return _answer(listed)
    return [top / name for name in listed.out.split("\0")
            if name and any(_holds(place, top / name) for place in places)]


def _leftovers(root: Path, removes: Sequence[str] | None, expected: Path | None,
               guarded: Sequence[tuple[str, str]]) -> dict[str, Path] | str:
    """si#1292: each path of `removes:` with the place it is removed at, or what is wrong, before anything is removed."""
    example = "`removes: [tests/case/.cache]`"
    if removes is None:
        return {}
    if not isinstance(removes, (list, tuple)) or not all(isinstance(each, str) for each in removes):
        return f"`removes:` is a list of paths under the product root, and it is {removes!r}; write it as {example}"
    found: dict[str, Path] = {}
    for given in removes:
        try:
            name = validate_relative_dir(given, "`removes:`", f"give a path under the product root, e.g. {example}",
                                         inside="the product root")
        except ValueError as exc:
            return str(exc)
        place = _looked(lambda: _leftover(root, name, expected, guarded, BEFORE))
        if isinstance(place, str):
            return place
        found[name] = place
    return found


def _place(root: Path, name: str) -> Path:
    """Where the path itself is, its parent resolved: a symlink is removed as the link and what it leads to stays."""
    return (root / name).parent.resolve() / PurePosixPath(name).name


def _leftover(root: Path, name: str, expected: Path | None, guarded: Sequence[tuple[str, str]],
              when: str) -> Path | str:
    """The place `removes: name` is removed at `when`, or why it is not. The guards are `written:`'s, asked of the path
    itself and of what it leads to."""
    base, shown = root.resolve(), f"`removes: {name}`"
    places = tuple(dict.fromkeys((_place(root, name), (root / name).resolve())))
    for each in places:
        if each == base or not each.is_relative_to(base):
            return (f"{shown} resolves to {each}, which is not a path under the product root {base} (a symlink on "
                    f"the way leads out), and it is removed {when}; name what the run leaves inside it")
        if expected is not None and (_holds(each, expected) or _holds(expected, each)):
            return (f"{shown} and the `expected:` tree overlap ({each} and {expected}), and what `removes:` names "
                    f"is removed {when}; name only what the run leaves")
    return _taken(base, "removes", name, "what it names", places, root, guarded, when) or places[0]


def _aim(root: Path, name: str, before: Path, expected: Path | None,
         guarded: Sequence[tuple[str, str]]) -> tuple[Path, bool] | str:
    """`_leftover` asked again after the run, with whether anything is there. The place must be the one from `before`
    the run: another one was never cleared, so what is there may be somebody else's."""
    place = _leftover(root, name, expected, guarded, AFTER)
    if isinstance(place, str):
        return place
    if place != before:
        return (f"the run moved `removes: {name}`: it led to {before} before the run and leads to {place} now, which "
                f"was not cleared before the run, so what is there may not be this run's")
    return (place, _lstat(place) is not None)


def _deepest_first(names: Iterable[str]) -> list[str]:
    """The order to remove in: a path through a link before the link, or it would lead elsewhere once the link is
    gone."""
    return sorted(names, key=lambda name: -name.count("/"))


def _sweep(aims: Mapping[str, tuple[Path, bool] | str], again: Callable[[str], tuple[Path, bool] | str],
           stopped: bool) -> dict[str, str]:
    """Remove what a green run left at each `removes:` path, each said: `removed`, `absent` when the run left nothing
    there, or `failed`, refused or still there, which is red like a written tree that stays.

    `stopped`: one of `aims` or the `written:` tree was refused, so nothing is removed and the others are `kept`.
    Each path is asked `again` directly before its own removal, since a process the run left behind may move a parent
    in between; a refusal then stops what is still to go."""
    said: dict[str, str] = {}
    for name, aim in aims.items():
        if isinstance(aim, str):
            log.error(f"{CHECK}: `removes: {name}` was refused, so nothing was removed: {aim}")
            said[name] = "failed"
    for name in _deepest_first(aims):
        aim = aims[name]
        if isinstance(aim, str):
            continue
        place, there = aim
        now = aim if stopped else again(name)
        if isinstance(now, str):
            log.error(f"{CHECK}: `removes: {name}` was refused, so it and what was still to go stay: {now}")
            said[name] = "failed"
            stopped = True
            continue
        if stopped:
            said[name] = _state(name, place)
            continue
        found, left = _cleared(place, AFTER, "a later step would pick it up as its own input", f"`removes: {name}` at")
        if left:
            log.error(f"{CHECK}: {left}")
        elif there or found:
            log.ok(f"{CHECK}: removed `removes: {name}` after the green run")
        else:
            log.info(f"{CHECK}: `removes: {name}` was not there after the run, so there was nothing to remove")
        said[name] = "failed" if left else "removed" if there or found else "absent"
    if kept := [name for name in aims if said[name] == "kept"]:
        log.info(f"{CHECK}: kept what `removes:` names: {', '.join(kept)}")
    return {name: said[name] for name in aims}


def _state(name: str, place: Path) -> str:
    """What is at a `removes:` path nothing removes: `kept`, `absent`, or `unknown` when the disk did not answer."""
    there = _looked(lambda: _lstat(place) is not None)
    if isinstance(there, str):
        log.warn(f"{CHECK}: whether the run left `removes: {name}` is not known: {there}")
        return "unknown"
    return "kept" if there else "absent"


def _kept(leftovers: Mapping[str, Path]) -> dict[str, str]:
    """What a red run left at each `removes:` path, which stays as the evidence."""
    said = {name: _state(name, place) for name, place in leftovers.items()}
    if kept := [name for name, state in said.items() if state == "kept"]:
        log.info(f"{CHECK}: the run was red, so what `removes:` names is kept as the evidence: {', '.join(kept)}")
    if absent := [name for name, state in said.items() if state == "absent"]:
        log.info(f"{CHECK}: `removes:` names what was not there after the red run: {', '.join(absent)}")
    return said


def _lstat(path: Path) -> os.stat_result | None:
    """What is at `path`, a symlink taken as itself, None when nothing is. Any other answer of the disk is raised, never
    read as nothing (`Path.exists` answers False for a directory nobody may look into)."""
    try:
        return os.lstat(path)
    except (FileNotFoundError, NotADirectoryError):
        return None


def _holds(tree: Path, path: Path) -> bool:
    """Whether `path` is `tree` or lies under it, by its spelling (both resolved) or, where both are on the disk, as
    the same entry under another spelling (si#1292): a disk that folds case has one directory for both."""
    return any(each == tree or _same_entry(each, tree) for each in (path, *path.parents))


def _same_entry(one: Path, other: Path) -> bool:
    """Whether both paths are one entry on the disk, a symlink taken as itself; False when either is not there."""
    first, second = _lstat(one), _lstat(other)
    return first is not None and second is not None and os.path.samestat(first, second)


def _cleared(out: Path, when: str, harm: str, what: str = "the written tree") -> tuple[bool, str]:
    """Remove what is at `out`: whether anything was there, and "" when nothing is left, else why not and the `harm` a
    tree that stayed does.

    Nothing left is observed after the removal, not assumed from it returning. Two Windows limits are UNMEASURED
    (si#1273): a handle another process holds on a fresh file (Defender, the indexer) fails the removal with
    WinError 32, so a green compare turns red; and `shutil.rmtree` does not remove a read-only file. No retry and
    no `onexc` handler until a Windows host-cell run measures either."""
    found = None
    try:
        found = _lstat(out)
        if found is not None and stat.S_ISDIR(found.st_mode):
            shutil.rmtree(out)
        elif found is not None:
            out.unlink()
        stays = _lstat(out) is not None
    except OSError as exc:
        return (found is not None, f"{what} {out} could not be removed {when} ({exc}), and {harm}")
    return (found is not None, f"{what} {out} is still there after it was removed {when}, and {harm}" if stays else "")


def _entries(tree: Path) -> dict[str, tuple[str, Path]]:
    """Every entry under `tree` but a non-empty directory, by its `/`-separated path relative to it, with its kind:
    `file` for a regular file, else `symlink`, `empty directory` or `special file`. No symlink is followed, so a loop
    or a link out of the tree is one entry. Empty for no directory."""
    found: dict[str, tuple[str, Path]] = {}
    if tree.is_symlink() or not tree.is_dir():
        return found

    def walk(directory: Path) -> None:
        with os.scandir(directory) as listing:
            children = sorted(listing, key=lambda each: each.name)
        if not children and directory != tree:
            found[directory.relative_to(tree).as_posix()] = ("empty directory", directory)
        for child in children:
            path = Path(child.path)
            name = path.relative_to(tree).as_posix()
            if child.is_symlink():
                found[name] = ("symlink", path)
            elif child.is_dir(follow_symlinks=False):
                walk(path)
            elif child.is_file(follow_symlinks=False):
                found[name] = ("file", path)
            else:
                found[name] = ("special file", path)

    walk(tree)
    return found


def compare_trees(out: Path, want: Path, *, written: str, expected: str) -> dict[str, object]:
    """si#1249: the comparison of the tree at `out` with `want` as the record's `tree`: `verdict` 0 when `out` holds
    exactly the files of `want`, each byte for byte, else 1, every file that differs, is missing or is extra named.

    STRICT BYTES ON EVERY SYSTEM. A comparison that folded line endings would pass a `gen` that writes CRLF where
    the expected file pins LF, and a fixture that is CRLF on purpose would lose its meaning. A file that differs
    only in its line endings is said so, because on a Windows checkout (core.autocrlf=true, si#1250) that is the
    checkout's doing, not the run's: the way out is `-text` for the expected tree in .gitattributes.

    ONLY REGULAR FILES COMPARE EQUAL. A symlink, an empty directory or a special file in either tree is a difference,
    named with its kind and its side: it has no bytes to compare, and leaving it out would let it pass unseen."""
    got, wanted = _entries(out), _entries(want)
    files = {name for name, (kind, _) in got.items() if kind == "file"}
    expected_files = {name for name, (kind, _) in wanted.items() if kind == "file"}
    tree: dict[str, object] = {"written": written, "expected": expected, "compared": True}
    if not files:
        log.error(f"{CHECK}: the run wrote no file under `written: {written}`, and `expected: {expected}` holds "
                  f"{len(expected_files)}; an empty tree is not \"no differences\"")
        return {**tree, "verdict": 1, "differing": 0, "missing": len(expected_files), "extra": 0, "irregular": 0}
    irregular = sorted([(name, kind, "written") for name, (kind, _) in got.items() if kind != "file"]
                       + [(name, kind, "expected") for name, (kind, _) in wanted.items() if kind != "file"])
    differ = [name for name in sorted(files & expected_files)
              if got[name][1].read_bytes() != wanted[name][1].read_bytes()]
    missing, extra = sorted(expected_files - files), sorted(files - expected_files)
    counts = {"differing": len(differ), "missing": len(missing), "extra": len(extra), "irregular": len(irregular)}
    if not (differ or missing or extra or irregular):
        log.ok(f"{CHECK}: `written: {written}` holds the {len(files)} file(s) of `expected: {expected}`, byte for byte")
        return {**tree, "verdict": 0, **counts}
    lines = [f"{CHECK}: `written: {written}` is not `expected: {expected}` byte for byte "
             f"({len(differ)} differ, {len(missing)} missing, {len(extra)} extra, "
             f"{len(irregular)} not a regular file):"]
    for name in differ:
        mine, theirs = got[name][1].read_bytes(), wanted[name][1].read_bytes()
        folded = mine.replace(b"\r\n", b"\n") == theirs.replace(b"\r\n", b"\n")
        lines.append(f"  differs: {name}" + (" (only in its line endings: a checkout converted one side; mark the "
                                            "expected tree `-text` in .gitattributes so none does)" if folded else ""))
    lines += [f"  missing: {name}" for name in missing]
    lines += [f"  extra:   {name}" for name in extra]
    lines += [f"  not a regular file: {name} is {'an' if kind[0] in 'aeiou' else 'a'} {kind} in the {side} tree"
              for name, kind, side in irregular]
    log.error("\n".join(lines))
    return {**tree, "verdict": 1, **counts}



def gradle_test(tool: str = "", target: str = "", args: Sequence[str] | None = None,
                toolchains: Sequence[str] | None = None, cwd: str = "", timeout: int = DEFAULT_TIMEOUT, tag: str = "",
                results_from: str = "", results: str = "") -> int:
    """si#1248: run a Gradle test task on this host - firn's `acceptanceTest -PnativeStatic=false` on a macOS or
    Windows cell - with `build:compile`'s preparation (the toolchain pinned or the host's, MSVC, `{tag}`), and say every
    test case of the JUnit XML it wrote into `results_from` with its verdict: on stdout, in `$GITHUB_STEP_SUMMARY`, and
    in the record `results` names.

    THREE ANSWERS, NOT TWO. Some case passed, none failed, and Gradle was green: 0. A case failed, or Gradle was red
    over a report: rc 1 with every case said, the failing ones named. Everything else is DID NOT RUN, rc 1 and `ran:
    false` in the record and the summary: a refused parameter or preparation, Gradle that could not start or did not
    finish, no report, a report that is not JUnit XML, no case, or only skipped cases. Never green, and never "0
    failed", which is what an empty list would print (the recurring defect). The reports an earlier run left
    (`REPORT_GLOB`, at the directory's top level only) are removed first, and Gradle runs with `--no-build-cache`, last
    on its line: a task restored FROM-CACHE would restore an earlier run's reports, an earlier run's verdict."""
    where = f"{TEST} {target}".strip()
    record_path = results_mod.path_of(results) if results else None
    if record_path is not None:
        record_path.unlink(missing_ok=True)
    here = host_platform() or f"{host.system()}/{host.machine()}"

    def did_not_run(why: str, cases: Sequence[tuple[str, str]] = (), rc: int | None = None, said: bool = False) -> int:
        """Said once (unless the line above already said it), in the summary and in a `ran: false` record."""
        if not said:
            log.error(f"{where}: did not run - {why}. No test case has a verdict, so none is green")
        _summarise(where, here, cases, "", why, rc)
        _record(record_path, target, here, 1, False, rc, why, cases)
        return 1

    if tool not in TOOLS:
        return did_not_run(f"`tool: {tool}` is {'empty' if not tool else 'no toolchain this kernel runs'}; the "
                           f"toolchains are {', '.join(TOOLS)}")
    if not target.strip():
        return did_not_run(f"no `target:`, so there is nothing to run; give the {tool} test task, e.g. "
                           f"`acceptanceTest`")
    if timeout <= 0:
        return did_not_run(f"`timeout: {timeout}` is no limit, and a test run without one has no verdict; give "
                           f"`timeout:` in seconds, greater than 0, or leave it out for {DEFAULT_TIMEOUT}")
    if not results_from.strip():
        return did_not_run(f"no `results_from:`, so no test case could be said; give the directory the {tool} task "
                           f"writes its JUnit XML into, e.g. `build/test-results/{target.strip()}`")
    if isinstance(args, str):
        return did_not_run(f"`args:` is a list, one item per argument, and it is the string {args!r}; write "
                           f"`args: [{args}]`, splitting it where the words part")
    if isinstance(toolchains, str):
        return did_not_run(f"`toolchains:` is a list of `kind: file` archives with url and sha256 (GraalVM, Gradle), "
                           f"and it is the string {toolchains!r}; write `toolchains: [{toolchains}]`")
    ctx = context.current()
    root = ctx.root
    prepared = "its preparation was refused, as the line above says"
    try:
        reports = root / validate_relative_dir(results_from, "'results_from'", "give the directory under the product "
                                               "root the JUnit XML is written to", inside="the product root")
        stamped = _stamped(where, root, args, tag)
        workdir = _workdir(where, root, cwd) if stamped is not None else None
    except ValueError as exc:
        return did_not_run(str(exc))
    if stamped is None or workdir is None:
        return did_not_run(prepared, said=True)
    document = ctx.manifest_data()
    pinned = [(each, fetchfile._from_document(document, each, ctx.manifest_path.name)) for each in toolchains or ()]
    chosen = _toolchain(where, pinned, workdir, cwd)
    if chosen is None:
        return did_not_run(prepared, said=True)
    gradle, which, env = chosen
    if reports.is_dir():
        for stale in reports.glob(REPORT_GLOB):
            stale.unlink()
    argv = [gradle, target, *stamped, NO_BUILD_CACHE]
    said = shlex.join([Path(gradle).name, *map(str, argv[1:])])
    log.info(f"{where}: {said} in {cwd or '.'} on {here}: {tool} is {which}"
             + (f", with {', '.join(n for n, _ in pinned)} pinned first on PATH" if pinned else ""))
    result = run(argv, capture=False, cwd=str(workdir), timeout=timeout, env=env or None)
    if result.timed_out:
        return did_not_run(f"{tool} did not finish within {timeout} s and was stopped")
    if result.not_started:
        return did_not_run(f"{gradle} could not be started: {result.not_started}")
    rc = result.rc
    read = read_cases(reports, results_from)
    if isinstance(read, str):
        return did_not_run(read + (f"; {tool} exited {rc}" if rc else ""), rc=rc)
    cases = read
    for case, verdict_of in cases:
        log.info(f"  {verdict_of.upper():<7} {case}")
    failed = [case for case, v in cases if v == FAILED]
    passed = sum(v == PASSED for _, v in cases)
    skipped = sum(v == SKIPPED for _, v in cases)
    if not failed and not passed:
        return did_not_run(f"every one of its {skipped} test cases was skipped" + (f"; {tool} exited {rc}" if rc else ""),
                           cases, rc)
    counts = f"{passed} passed, {len(failed)} failed" + (f", {skipped} skipped" if skipped else "")
    verdict = 0 if not failed and rc == 0 else 1
    if failed:
        log.error(f"{where}: {counts}; failed: {', '.join(failed)}")
    elif rc != 0:
        log.error(f"{where}: {counts}, and {tool} {target} failed with rc {rc}, so the run is red over a green report")
    else:
        log.ok(f"{where}: {counts}")
    _summarise(where, here, cases, counts, "", rc)
    _record(record_path, target, here, verdict, True, rc, "", cases)
    return verdict


def _record(path: Path | None, target: str, here: str, verdict: int, ran: bool, rc: int | None, why: str,
            cases: Sequence[tuple[str, str]]) -> None:
    """si#1248: `test:host-gradle`'s record, where `results` names one: what ran where, whether it ran, and every case."""
    if path is None:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({
        "task": TEST, "target": target, "platform": here, "verdict": verdict, "ran": ran, "rc": rc,
        **({"why": why} if why else {}),
        "cases": [{"id": case, "verdict": v} for case, v in cases]}, indent=2) + "\n", encoding="utf-8")


def read_cases(reports: Path, shown: str) -> list[tuple[str, str]] | str:
    """si#1248: every test case of the JUnit files (`REPORT_GLOB`) at the top of `reports`, as (`classname::name`,
    verdict) in file and document order; an error is `failed`. A str, saying why, where there is no case to say: no
    directory, no report, a report that is not JUnit XML, or reports that hold no case."""
    from xml.etree import ElementTree  # lazy: only this command reads XML

    if not reports.is_dir():
        return f"no directory at {shown}"
    files = sorted(reports.glob(REPORT_GLOB))
    if not files:
        return f"no {REPORT_GLOB} report in {shown}"
    cases: list[tuple[str, str]] = []
    for path in files:
        try:
            document = ElementTree.parse(path).getroot()
        except (OSError, ElementTree.ParseError) as exc:
            return f"{shown}/{path.name} cannot be read as JUnit XML ({exc})"
        for case in document.iter("testcase"):
            ident = "::".join(part for part in (case.get("classname"), case.get("name")) if part)
            verdict = (FAILED if case.find("failure") is not None or case.find("error") is not None
                       else SKIPPED if case.find("skipped") is not None else PASSED)
            cases.append((ident, verdict))
    return cases or f"the reports in {shown} hold no test case"


def _summarise(where: str, here: str, cases: Sequence[tuple[str, str]], counts: str, why: str,
               rc: int | None) -> None:
    """si#1248: the run's cases as a table in `$GITHUB_STEP_SUMMARY`, where Actions gives one; nothing by hand. A run
    that did not run (`why`) says so there first, with the skipped cases it read, if any; never an empty table."""
    target = os.environ.get("GITHUB_STEP_SUMMARY", "")
    if not target:
        return
    lines = [SUMMARY_HEADING.format(where=where, platform=here), ""]
    if why:
        lines += [f"**did not run**: {why}. No test case has a verdict.", ""]
    if cases:
        lines += [*([f"{counts}" + (f"; the {where.split()[0]} run exited {rc}" if rc else ""), ""] if counts else []),
                  "| test case | verdict |", "|---|---|", *(f"| `{case}` | {verdict} |" for case, verdict in cases)]
    with open(target, "a", encoding="utf-8") as stream:
        stream.write("\n".join(lines) + "\n\n")


#: si#1261 (Marco, 2026-12-19, Q4 = R3): the comparison of the advisory `test:host-gradle` records across host cells,
#: as release.yml's job after the host jobs runs it: `shell: python` on ubuntu-latest, with no checkout, so no kernel
#: to import; it reads the records `_record` writes and nothing else. `COMPARE` is a JSON document,
#: `{"groups": [{"target": ..., "cells": [{"cell": <job>, "words": <command words>, "result": <the job's result>,
#: "dir": <where the record was downloaded>, "record": <its file name>}]}]}`, one group per `target:`. THREE THINGS ARE SAID, per group, on stdout
#: and in `$GITHUB_STEP_SUMMARY`: every cell whose record is missing, unreadable or `ran: false`, as such and never as
#: passed (the recurring defect); every case failed on some cells and passed on others; every case one record holds
#: and another does not. It always exits 0, its own failure included, which it says: like the advisory step it
#: reads, it never decides (si#1248); what it found is in its warnings and the summary.
ACROSS_CELLS_SCRIPT = r'''import json, os


def escape(text):
    return text.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")


def warn(title, text):
    # A property's value ends at `,` and the properties at `:`, so the title escapes both.
    print(f"::warning title={escape(title).replace(':', '%3A').replace(',', '%2C')}::{escape(text)}")


def cases_word(count, verb, plural_verb):
    return f"{count} case {verb}" if count == 1 else f"{count} cases {plural_verb}"


def cell_of(cell):
    """The cell's cases by id where its record ran, else None, and what is said about it."""
    path = os.path.join(cell["dir"], cell["record"])
    if not os.path.isfile(path):
        return None, f"no record (its job's result: {cell['result'] or 'none, it never started'})"
    try:
        with open(path, encoding="utf-8") as stream:
            record = json.load(stream)
        if record.get("ran") is not True:
            return None, f"did not run: {record.get('why') or 'its record says ran: false'}"
        cases = {case["id"]: case["verdict"] for case in record["cases"]}
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        return None, f"its record cannot be read ({type(exc).__name__}: {exc})"
    return cases, f"{len(cases)} cases on {record.get('platform') or 'an unnamed platform'}"


def group_lines(group):
    target, cells = group["target"], group["cells"]
    lines = [f"### `{target}` across {len(cells)} cells (advisory)", ""]
    read = {}
    for cell in cells:
        cases, said = cell_of(cell)
        lines.append(f"- `{cell['cell']}` (`{cell['words']}`): {said}")
        if cases is None:
            warn(f"{cell['words']}: no record to compare (advisory)",
                 f"{cell['words']} in {cell['cell']}: {said}. Its cases are compared with no other cell's, and none "
                 f"of them reads as passed.")
        else:
            read[cell["cell"]] = cases
    lines.append("")
    if len(read) < 2:
        lines.append(f"**Not compared**: {len(read)} of {len(cells)} cells hold a record that ran, and a case can "
                     f"fail on one system only beside another system that ran it.")
        return lines
    ids = sorted(set().union(*read.values()))
    differ = []
    for case in ids:
        failed = [cell for cell, cases in read.items() if cases.get(case) == "failed"]
        passed = [cell for cell, cases in read.items() if cases.get(case) == "passed"]
        if failed and passed:
            differ.append((case, failed, passed))
    absent = [(case, [cell for cell, cases in read.items() if case not in cases])
              for case in ids if any(case not in cases for cases in read.values())]
    scope = (f"all {len(cells)} cells" if len(read) == len(cells) else
             f"the {len(read)} of {len(cells)} cells that hold a record; the others are not compared, so a case may "
             f"fail there unseen")
    if differ:
        said = cases_word(len(differ), "fails on some cells and passes on others",
                          "fail on some cells and pass on others")
        lines += [f"**{said}**, across {scope}:", "",
                  "| test case | failed on | passed on |", "|---|---|---|",
                  *(f"| `{case}` | {', '.join(failed)} | {', '.join(passed)} |" for case, failed, passed in differ),
                  ""]
        warn(f"{target}: {cases_word(len(differ), 'fails', 'fail')} on some cells only (advisory)",
             "; ".join(f"{case} failed on {', '.join(failed)}" for case, failed, _ in differ[:10])
             + ("; and more, in the job summary" if len(differ) > 10 else ""))
    else:
        lines += [f"No case fails on some cells and passes on others, across {scope}.", ""]
    if absent:
        lines += [f"**{cases_word(len(absent), 'is', 'are')} not in every record**, each compared only where a "
                  f"record holds it:", "",
                  "| test case | not in the record of |", "|---|---|",
                  *(f"| `{case}` | {', '.join(missing)} |" for case, missing in absent), ""]
    return lines


lines = []
try:
    for group in json.loads(os.environ["COMPARE"])["groups"]:
        lines += group_lines(group)
except Exception as exc:  # it reports; it never decides, its own failure included
    warn("The comparison across cells failed (advisory)", f"{type(exc).__name__}: {exc}")
    lines.append(f"**The comparison itself failed** ({type(exc).__name__}: {exc}), so nothing above is complete.")
lines += ["", "Advisory: this comparison reports, and the run's verdict does not depend on it."]
print("\n".join(lines))
summary = os.environ.get("GITHUB_STEP_SUMMARY", "")
if summary:
    with open(summary, "a", encoding="utf-8") as stream:
        stream.write("\n".join(lines) + "\n")
'''
