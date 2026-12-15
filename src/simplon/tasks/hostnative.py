"""`build:native` and `test:host-file` - a native binary built and run ON THE HOST (si#686).

WHY ON THE HOST. GraalVM's native-image does not cross-compile, so a macOS binary is built on macOS and a Windows
binary on Windows, and the GitHub-hosted machines that offer those (`runners.firn`: `github-macos-arm64`,
`github-windows-x64`) have no docker. Every toolchain task the kernel had (`toolchain:run`, `build:model-binary`,
`test:file`) starts a container, so none of them could run there (firn#1133, #1134, #1136 asked for this).

WHAT IS PINNED, AND HOW. Each `toolchains:` name is a `kind: file` entry with `url:` and `sha256:` - the checksum
policy of si#668: nothing downloaded runs unchecked. It is fetched by `build:fetch`'s own body (`fetchfile.fetch`:
the url record, the download cache under RUNNER_TOOL_CACHE on a runner, the checksum before anything is renamed
into place) and unpacked under `<output>/toolchains/<name>/`, once per sha256: a marker beside the tree names the
archive it came from, and a tree whose marker names another archive is unpacked again. Each toolchain's `bin/`
goes on PATH; the one that holds `java` becomes JAVA_HOME and GRAALVM_HOME.

WINDOWS NEEDS MSVC, and native-image needs its environment (cl.exe, the SDK's include and lib paths). The
runner image carries Visual Studio 2026 with the x64 C++ tools (actions/runner-images, Windows2025-VS2026 README,
image 20261207.335.1); `msvc_environment` finds it with vswhere and takes the environment `vcvarsall.bat x64`
sets, the way graalvm/setup-graalvm does (src/msvc.ts, read 2026-12-15). Where no Visual Studio answers, the run
says so and goes on: setup-graalvm's own fallback is that "Native Image on JDK 17+ can detect the Windows
environment automatically", and if it cannot, native-image's own error says why. NOT MEASURED on a Windows runner:
nothing here can run one; the first real release run is the measurement (the PR for si#686 lists what it checks).

THE PLATFORM IS A DIAGNOSIS, BOTH WAYS. A file entry names its `platform:` (`darwin/arm64`, `windows/amd64`), and
both tasks refuse a file whose platform is not this host's: built elsewhere it would be uploaded under another
platform's name, and run elsewhere it would be a green smoke of a binary nobody checked on its own machine.

"NOTHING RAN" IS NEVER GREEN. A build that exits 0 and leaves nothing at `built` is red, naming the path; a smoke
that does not run writes no record, and `release:github-attach` refuses a file no record names (si#553). A run past
`timeout` is red and says so: a run that hangs is no verdict.

si#447 (`build:compile`, the `binary` kind) will own the port this task writes; until it lands the output is a plain
`file`, which `release:github-attach` uploads with its `.sha256` (si#552, si#553) and si#685 moves onto PyGithub.
"""
from __future__ import annotations

import json
import os
import platform as host
import shlex
import shutil
import subprocess
import tarfile
import zipfile
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path, PurePosixPath

from simplon.adapters import checksum
from simplon.kernel import log
from simplon.kernel.run import Result, run
from simplon.manifest import artifactsection, context, outputs
from simplon.manifest import results as results_mod
from simplon.manifest.layout import validate_relative_dir
from simplon.model import artifactschema
from simplon.tasks import fetchfile, image

#: The manifest section both tasks read.
SECTION = "artifacts"
BUILD = "build:native"
CHECK = "test:host-file"

#: `platform.system()` and `platform.machine()` as a file entry's `platform:` spells them (buildx's `os/arch`).
SYSTEMS: Mapping[str, str] = {"Darwin": "darwin", "Windows": "windows", "Linux": "linux"}
MACHINES: Mapping[str, str] = {"arm64": "arm64", "aarch64": "arm64", "x86_64": "amd64", "AMD64": "amd64",
                               "amd64": "amd64"}

#: Where the toolchains are unpacked, under the output root (beside `tools/bin`, not among the kinds), and the
#: marker beside each tree naming the archive's sha256.
TOOLCHAINS = "toolchains"
MARKER = ".simplon-archive-sha256"

#: si#686, setup-graalvm's own lookup (src/msvc.ts): vswhere, asked for an installation with the x64 C++ tools.
VSWHERE = r"C:\Program Files (x86)\Microsoft Visual Studio\Installer\vswhere.exe"
VC_TOOLS = "Microsoft.VisualStudio.Component.VC.Tools.x86.x64"
VCVARSALL = r"VC\Auxiliary\Build\vcvarsall.bat"
#: How long each of the two MSVC questions may take; a hung one is no answer.
MSVC_TIMEOUT = 120

Runner = Callable[..., Result]


def host_platform(system: str | None = None, machine: str | None = None) -> str:
    """This machine as a file entry's `platform:` spells it, e.g. `darwin/arm64`; "" when either half is unknown."""
    os_name = SYSTEMS.get(system if system is not None else host.system(), "")
    arch = MACHINES.get(machine if machine is not None else host.machine(), "")
    return f"{os_name}/{arch}" if os_name and arch else ""


def _file_entry(document: Mapping[str, object], name: str, coordinate: str,
                port: str) -> artifactschema.FileEntry:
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


def _other_platform(entry: artifactschema.FileEntry, name: str, coordinate: str, here: str) -> str:
    """Why `coordinate` may not treat `name` as this host's file, or "" when it may. A missing `platform:` is refused
    before this, by the port's `needs` (`artifactsection.entry`)."""
    if entry.platform != here:
        return (f"file '{name}' is for {entry.platform}, and this host is {here or 'a platform simplon cannot name'}"
                f" ({host.system()} {host.machine()}): "
                + ("a binary built here would be uploaded under another platform's name" if coordinate == BUILD
                   else "a run here would be a smoke of a binary nobody ran on its own machine")
                + " - run it on its own machine (`runner: github-macos-arm64` or `github-windows-x64`)")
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


def cmd_line(line: str, timeout: float) -> Result:
    """Run one cmd command line AS WRITTEN. `run` takes a list, which `subprocess.list2cmdline` joins and quotes with
    backslash escapes cmd does not read; cmd's `/s /c "..."` wants the line exactly as typed. Windows only."""
    try:
        done = subprocess.run(line, capture_output=True, text=True, encoding="utf-8", errors="replace",
                              timeout=timeout, check=False)
    except subprocess.TimeoutExpired:
        return Result(-1, "", "", timed_out=True)
    except OSError as fault:
        return Result(-1, "", str(fault), not_started=str(fault))
    return Result(done.returncode, done.stdout, done.stderr)


def vcvarsall_line(vcvarsall: Path) -> str:
    """The command line that runs `vcvarsall.bat x64` and lists the environment it leaves (`/s`: cmd strips the outer
    quotes and keeps the inner pair around the path, which has spaces)."""
    return f'cmd /d /s /c ""{vcvarsall}" x64 >nul && set"'


def _failed(what: str, result: Result) -> str:
    """How `what` failed, in its own terms - a timeout, a start that did not happen, an rc."""
    if result.timed_out:
        return f"{what} gave no answer within {MSVC_TIMEOUT} s"
    if result.not_started:
        return f"{what} did not start: {result.not_started}"
    return f"{what} failed (rc {result.rc}): {(result.err or result.out).strip() or '(nothing)'}"


def msvc_environment(runner: Runner = run, shell: Callable[[str, float], Result] = cmd_line) -> dict[str, str] | None:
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
    said = shell(vcvarsall_line(vcvarsall), MSVC_TIMEOUT)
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


def _toolchain_env(toolchains: Sequence[tuple[str, fetchfile.File]], base: Path) -> dict[str, str] | None:
    """Fetch and unpack each toolchain, and the environment they give the build: PATH with each `bin/` in front, in
    the order named, and JAVA_HOME and GRAALVM_HOME on the first that holds `java`. None, said, when one cannot be
    fetched. Handed the validated entries, not the document: `fetchfile.declared` has ruled on each already."""
    entries: list[str] = []
    env: dict[str, str] = {}
    for name, spec in toolchains:
        if fetchfile.fetch(name) != 0:
            log.error(f"{BUILD}: toolchain '{name}' could not be fetched (above); nothing was built")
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


def build(file: str = "", toolchains: Sequence[str] = (), argv: str = "", built: str = "", cwd: str = "",
          timeout: int = 0) -> int:
    """Fetch and unpack `toolchains`, run `argv` with them, and copy what it left at `built` to the file artifact."""
    if timeout <= 0:
        log.error(f"{BUILD} has no `timeout`, and a build without a limit has no verdict; give `timeout:` in "
                  f"seconds, greater than 0")
        return 1
    if isinstance(toolchains, str) or not toolchains:
        log.error(f"{BUILD}: `toolchains:` is a list of `kind: file` archives with url and sha256 (GraalVM, Gradle), "
                  f"and it names {'none' if not toolchains else repr(toolchains)}")
        return 1
    if not argv.strip() or not built:
        log.error(f"{BUILD}: `argv:` is the build command and `built:` where it leaves the binary; both are needed")
        return 1
    ctx = context.current()
    document = ctx.manifest_data()
    entry = _file_entry(document, file, BUILD, "produces")
    here = host_platform()
    other = _other_platform(entry, file, BUILD, here)
    if other:
        log.error(other)
        return 1
    root = ctx.root
    workdir = root / validate_relative_dir(cwd, "`cwd`", "give a directory under the product root",
                                           inside="the product root") if cwd else root
    left = root / validate_relative_dir(built, "`built`", "give the binary's path under the product root",
                                        inside="the product root")
    pinned = [(name, fetchfile._from_document(document, name, ctx.manifest_path.name)) for name in toolchains]
    env = _toolchain_env(pinned, outputs.root() / TOOLCHAINS)
    if env is None:
        return 1
    windows = host.system() == "Windows"
    if windows:
        env = with_msvc(env, msvc_environment() or {}, len(pinned))
    words = words_of(argv, windows)
    program = shutil.which(words[0], path=env["PATH"])
    if program is None:
        log.error(f"{BUILD}: '{words[0]}' is on no PATH entry the toolchains put first nor on the runner's: "
                  f"{env['PATH']}")
        return 1
    # A binary left by an earlier run is not this run's answer.
    left.unlink(missing_ok=True)
    log.info(f"building {file} for {here}: {argv} (in {workdir}, at most {timeout} s)")
    result = run([program, *words[1:]], capture=False, timeout=timeout, cwd=str(workdir), env=env)
    if result.timed_out:
        log.error(f"{BUILD}: `{argv}` gave no verdict within {timeout} s; it was stopped")
        return 1
    if result.rc != 0:
        log.error(f"{BUILD}: `{argv}` exited {result.rc}")
        return result.rc
    if not left.is_file():
        log.error(f"{BUILD}: `{argv}` exited 0 and left nothing at {built}, so there is no binary to hand on - "
                  f"is `built:` where the build writes it?")
        return 1
    dest = root / str(entry.path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    staged = dest.with_name(dest.name + ".partial")
    shutil.copyfile(left, staged)
    if host.system() != "Windows":
        os.chmod(staged, 0o755)
    os.replace(staged, dest)
    log.ok(f"{entry.path} for {here}, sha256 {checksum.sha256_of(dest)}")
    return 0


def check(file: str = "", argv: str = "", expect: str = "", rc: int = 0, tag: str = "", stdin: str = "",
          timeout: int = 0, results: str = "") -> int:
    """Run the file `file` names on this host and check its answer, writing `test:file`'s record (si#553): an
    earlier record is removed before any refusal, a refused run writes none, a red run writes its verdict."""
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
    other = _other_platform(entry, file, CHECK, here)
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
    if not (root / path).is_file():
        log.error(f"file '{file}' has nothing at {path}, so there is nothing to run; build it first "
                  f"(`{BUILD}` with `produces: {{ file: {file} }}`)")
        return 1
    expected = expect
    if "{tag}" in expect:
        resolved = tag or image.provenance(root).get(image.VERSION_ARG, "")
        if not resolved:
            log.error("`expect:` says {tag}, and no tag was given and none could be derived (the warning above says "
                      "why); pass `tag:`")
            return 1
        expected = image.expand_tag(expect, resolved)
    subject = "sha256:" + checksum.sha256_of(root / path)
    verdict, got = _run_file(root / path, argv, stdin_text, expected, rc, timeout)
    if record_path is not None:
        record_path.parent.mkdir(parents=True, exist_ok=True)
        record_path.write_text(json.dumps({
            "file": file, "verdict": verdict,
            "runs": [{"reference": path, "id": subject, "platform": entry.platform, "argv": argv, "expected_rc": rc,
                      "rc": got, "verdict": verdict}]}, indent=2) + "\n", encoding="utf-8")
    return verdict


def _run_file(path: Path, argv: str, stdin_text: str, expect: str, rc: int,
              timeout: int) -> tuple[int, int | None]:
    """One run of the file: its verdict and its own rc, None when it gave none."""
    shown = PurePosixPath(path.as_posix()).name
    result = run([str(path), *words_of(argv, host.system() == "Windows")], timeout=timeout, input_text=stdin_text, cwd=str(path.parent))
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
    if expect and expect not in result.out:
        log.error(f"{shown} exited {result.rc} and did not say what was expected.\n"
                  f"  expected to find: {expect}\n" + image._indented(result))
        return (1, result.rc)
    log.ok(f"ran {shown} on {host_platform()}")
    return (0, result.rc)
