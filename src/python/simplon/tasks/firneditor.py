"""si#900: `support install`'s firn editor gates (`editor`): the VS Code extension, the runtime that runs firn's
language server (`local` or `docker`) and the product's code-workspace. Each file they write goes through a
temporary file and `os.replace`, so a symlink at its path is replaced, never followed.

The flag wins and is remembered per host; with no flag the stored choice is used; with neither, the default
comes from the release: `local` when it ships a binary for this host, else `docker`. A default is never stored,
so a later release that gains this host's binary changes it. A release that cannot be read gives no default
(NoToken, ReleaseUnreadable propagate): guessing docker there would turn "could not tell" into an answer.

Whether the host has VS Code at all is remembered the same way (si#924), in a store of its own: `code` (the
default) or `none`, with which the extension and the workspace are SKIPPED and the runtime still runs as chosen.
"""
from __future__ import annotations

import contextlib
import json
import os
import platform
import re
import shlex
import shutil
import tempfile
import tomllib
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path

from simplon.adapters import firnrelease, hostinstall, tools
from simplon.kernel import limits, log
from simplon.kernel.run import run
from simplon.manifest import context
from simplon.tasks import firnaggregate, gitops

RUNTIMES = ("local", "docker")
EDITORS = ("code", "none")
EXTENSION_ID = "zwyssig.firn"


@dataclass(frozen=True)
class Choice:
    runtime: str
    source: str  # "flag", "stored" or "default (<why>)"


def runtime_file(env: Mapping[str, str] | None = None) -> Path:
    env = os.environ if env is None else env
    base = env.get("XDG_CONFIG_HOME")
    if not base:
        try:
            base = str(Path(env.get("HOME") or Path.home()) / ".config")
        except RuntimeError as e:  # no HOME, and a uid without a passwd entry
            raise ValueError(f"no folder for this host's stored choices ({e}); set XDG_CONFIG_HOME") from e
    return Path(base) / "simplon" / "firn-runtime"


def editor_file(env: Mapping[str, str] | None = None) -> Path:
    return runtime_file(env).with_name("firn-editor")


def _replace(path: Path, text: str | bytes, mode: int = 0o644) -> None:
    """Write `text` to `path` through a temporary file in the same directory and `os.replace`: whatever stood at
    `path`, a symlink included, is replaced, never followed. A symlink there may point outside the tree. Written
    as bytes, UTF-8 for a str, with no newline translation: si#930 compares what firn rendered byte for byte."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        try:
            stream = os.fdopen(fd, "wb")
        except BaseException:
            os.close(fd)
            raise
        with stream:
            stream.write(text if isinstance(text, bytes) else text.encode("utf-8"))
        os.chmod(temporary, mode)
        os.replace(temporary, path)
    except BaseException:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(temporary)
        raise


def _current(path: Path) -> str | None:
    """The text of the regular file at `path`, or None: a symlink, anything not a file, or an unreadable file
    counts as differing, so it is rewritten (and a symlink replaced)."""
    if path.is_symlink() or not path.is_file():
        return None
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None


def _stored(path: Path, what: str, values: tuple[str, ...]) -> str | None:
    """The one of `values` that `path` holds for `--firn-<what>`, or None when nothing is stored."""
    if not os.path.lexists(path):
        return None
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as e:
        raise ValueError(f"{path} exists but cannot be read as the stored {what} ({type(e).__name__}: {e}). "
                         f"Delete it or pass --firn-{what} to replace it.") from e
    for value in values:
        if text == f"{value}\n":
            return value
    raise ValueError(f"{path} holds {text!r}; it must hold exactly one of {' | '.join(values)} and a newline. "
                     f"Delete it or pass --firn-{what} to replace it.")


def _store(path: Path, what: str, value: str) -> None:
    try:
        _replace(path, f"{value}\n")
    except OSError as e:
        raise ValueError(f"--firn-{what} {value} could not be stored in {path}: {e}; set XDG_CONFIG_HOME to a "
                         f"folder that can be written") from e


def choose_editor(flag: str, env: Mapping[str, str] | None = None) -> tuple[str, str]:
    """The host's editor (`code` or `none`) and where that was said: "flag", "stored" or "default" (si#924)."""
    path = editor_file(env)
    if flag:
        if flag not in EDITORS:
            raise ValueError(f"unknown firn editor {flag!r}; use one of {' | '.join(EDITORS)}")
        _store(path, "editor", flag)
        return flag, "flag"
    stored = _stored(path, "editor", EDITORS)
    return (stored, "stored") if stored is not None else ("code", "default")


def choose_runtime(flag: str, release_of: Callable[[], firnrelease.Release],
                   env: Mapping[str, str] | None = None) -> Choice:
    path = runtime_file(env)
    if flag:
        if flag not in RUNTIMES:
            raise ValueError(f"unknown firn runtime {flag!r}; use one of {' | '.join(RUNTIMES)}")
        _store(path, "runtime", flag)
        return Choice(flag, "flag")
    stored = _stored(path, "runtime", RUNTIMES)
    if stored is not None:
        return Choice(stored, "stored")
    release = release_of()
    binary = firnrelease.host_binary_name(release.tag)
    if binary is not None and binary in release.assets:
        return Choice("local", f"default ({binary} is in firn {release.tag})")
    if binary is None:
        return Choice("docker", "default (no firn binary exists for this OS and architecture, so docker)")
    return Choice("docker", f"default (firn {release.tag} has no asset {binary}, so docker)")


def docker_script(root: Path, image: str, uid: int, gid: int) -> str:
    """The stdio wrapper an editor runs as `firn.binary`: the product tree is mounted at its own host path, so
    the paths firn reports are the paths the editor knows."""
    mount = shlex.quote(f"{root}:{root}")
    return ("#!/bin/sh\n"
            f"exec docker run -i --rm -u {uid}:{gid} -v {mount} -w {shlex.quote(str(root))} "
            f"{shlex.quote(image)} \"$@\"\n")


def _local_gate(tag: str, release_of: Callable[[], firnrelease.Release]) -> tuple[hostinstall.Outcome, Path | None]:
    name = firnrelease.host_binary_name(tag)
    if name is None:
        return hostinstall.Outcome(hostinstall.State.FAILED,
                                   "no firn binary exists for this OS and architecture; "
                                   "use --firn-runtime docker"), None
    binary = tools.bin_dir() / name
    if binary.is_file() and os.access(binary, os.X_OK):
        return hostinstall.Outcome(hostinstall.State.PRESENT, f"{binary}"), binary
    try:
        firnrelease.fetch_checked(release_of(), name, binary)
        binary.chmod(0o755)
    except firnrelease.AssetMissing as e:
        return hostinstall.Outcome(hostinstall.State.FAILED, f"{e}; or use --firn-runtime docker"), None
    except (firnrelease.NoToken, firnrelease.ReleaseUnreadable, firnrelease.ChecksumMismatch) as e:
        return hostinstall.Outcome(hostinstall.State.FAILED, str(e)), None
    except OSError as e:
        return hostinstall.Outcome(hostinstall.State.FAILED, f"could not write {binary}: {e}"), None
    return hostinstall.Outcome(hostinstall.State.INSTALLED, f"{binary}"), binary


def _could_not_ask(what: str) -> hostinstall.Outcome:
    return hostinstall.Outcome(hostinstall.State.FAILED, f"could not ask docker ({what} gave no answer in time)")


def _docker_ready(image: str) -> hostinstall.Outcome | None:
    """None when the CLI runs, the daemon answers and `image` is local (pulled when it was not); else why not.

    Presence of the CLI is not capability: each step is the smallest real instance of what the script needs.
    """
    try:
        cli = hostinstall.runs("docker")
    except hostinstall.NoAnswer:
        return _could_not_ask("docker --version")
    if not cli:
        return hostinstall.Outcome(hostinstall.State.FAILED,
                                   "the docker CLI is not installed or does not run; "
                                   "install it or use --firn-runtime local")
    daemon = run(["docker", "version"], timeout=hostinstall.VERSION_TIMEOUT_S, terminal=False)
    if daemon.timed_out:
        return _could_not_ask("docker version")
    if not daemon.ok:
        return hostinstall.Outcome(hostinstall.State.FAILED,
                                   f"the docker daemon does not answer: {daemon.err.strip()}")
    inspected = run(["docker", "image", "inspect", image], timeout=hostinstall.VERSION_TIMEOUT_S, terminal=False)
    if inspected.timed_out:
        return _could_not_ask("docker image inspect")
    if inspected.ok:
        return None
    pulled = run(["docker", "pull", image], timeout=limits.DOCKER_PULL, terminal=False)
    if pulled.timed_out:
        return _could_not_ask(f"docker pull {image}")
    if not pulled.ok:
        return hostinstall.Outcome(hostinstall.State.FAILED,
                                   f"docker pull {image} failed: {(pulled.err or pulled.not_started).strip()}")
    return None


def _docker_gate(image: str, root: Path) -> tuple[hostinstall.Outcome, Path | None]:
    if ":" in str(root):
        return hostinstall.Outcome(hostinstall.State.FAILED,
                                   f"the product root {root} contains a colon, and docker's -v cannot mount a "
                                   f"path with a colon; use --firn-runtime local or a root without one"), None
    not_ready = _docker_ready(image)
    if not_ready is not None:
        return not_ready, None
    script = tools.bin_dir() / "firn-docker"
    if script.is_dir() and not script.is_symlink():  # a symlink, even to a directory, is replaced below
        return hostinstall.Outcome(hostinstall.State.FAILED,
                                   f"{script} is a directory, so the docker wrapper cannot be written there; "
                                   f"remove it"), None
    text = docker_script(root, image, os.getuid(), os.getgid())
    state = hostinstall.State.PRESENT
    try:
        if _current(script) != text:
            _replace(script, text, 0o755)
            state = hostinstall.State.INSTALLED
        else:
            script.chmod(0o755)
    except OSError as e:
        return hostinstall.Outcome(hostinstall.State.FAILED, f"could not write {script}: {e}"), None
    return hostinstall.Outcome(state, f"{script}"), script


def runtime_gate(choice: Choice, tag: str, release_of: Callable[[], firnrelease.Release],
                 root: Path, *, image: str) -> tuple[hostinstall.Outcome, Path | None]:
    """Make the chosen runtime ready; the path is the `firn.binary` target, None when the gate left none.
    `image` is the manifest's own reference at `tag` (a digest included), so docker runs what the build runs."""
    if choice.runtime == "local":
        return _local_gate(tag, release_of)
    return _docker_gate(image, root)


def _code_unanswered(what: str) -> hostinstall.Outcome:
    return hostinstall.Outcome(hostinstall.State.FAILED, f"could not ask code ({what})")


def extension_gate(tag: str, release_of: Callable[[], firnrelease.Release], scratch: Path) -> hostinstall.Outcome:
    """firn's VS Code extension at `tag`: PRESENT when `code` lists it at that version, else the release's
    checked `.vsix` (downloaded into `scratch`, which the caller owns) is installed.

    A `code` that cannot list is not "not installed": nothing is installed over a tool that did not answer.
    """
    version = tag.removeprefix("v")
    code = shutil.which("code")
    if code is None:
        return hostinstall.Outcome(hostinstall.State.NO_ROUTE,
                                   "`code` is not on PATH; install VS Code and its `code` command, or say "
                                   "this host has none with --firn-editor none")
    listed = run([code, "--list-extensions", "--show-versions"], timeout=hostinstall.VERSION_TIMEOUT_S,
                 terminal=False)
    if not listed.ok:
        why = "no answer in time" if listed.timed_out else (listed.not_started or listed.err.strip()
                                                            or f"exit code {listed.rc}")
        return _code_unanswered(f"code --list-extensions: {why}")
    if f"{EXTENSION_ID}@{version}" in listed.out.split():
        return hostinstall.Outcome(hostinstall.State.PRESENT, f"{EXTENSION_ID}@{version}")
    name = f"firn-{tag}.vsix"
    vsix = Path(scratch) / name
    try:
        firnrelease.fetch_checked(release_of(), name, vsix)
    except (firnrelease.NoToken, firnrelease.ReleaseUnreadable, firnrelease.AssetMissing,
            firnrelease.ChecksumMismatch) as e:
        return hostinstall.Outcome(hostinstall.State.FAILED, str(e))
    except OSError as e:
        return hostinstall.Outcome(hostinstall.State.FAILED, f"could not write {vsix}: {e}")
    installed = run([code, "--install-extension", str(vsix), "--force"], timeout=hostinstall.INSTALL_TIMEOUT_S,
                    terminal=False)
    if installed.timed_out:
        return _code_unanswered("code --install-extension: no answer in time")
    if not installed.ok:
        return hostinstall.Outcome(hostinstall.State.FAILED,
                                   f"code --install-extension failed: "
                                   f"{(installed.err or installed.not_started).strip() or installed.rc}")
    return hostinstall.Outcome(hostinstall.State.INSTALLED, f"{EXTENSION_ID}@{version}")


WORKSPACE_TOML = "firn-workspace.toml"


def _model_folders(data: Mapping[str, object]) -> list[str]:
    folders: list[str] = []
    for _, with_, _, _ in firnrelease.firn_tasks(data):
        cwd = with_.get("cwd")  # a string or null: firn_tasks refuses any other cwd
        folder = Path("." if cwd is None else str(cwd)).as_posix()
        if folder not in folders:
            folders.append(folder)
    return folders


def listed(root: Path, model_folders: list[str]) -> tuple[list[str], Path | None]:
    """The firn projects of the product as relative POSIX paths, and `firn-workspace.toml` when they come from
    it: its `projects` when the product has one, else `model_folders`, the folder each model command runs in
    (and None). Handed the folders rather than the manifest: what it refuses is decided on disk (si#930)."""
    toml = Path(root) / WORKSPACE_TOML
    if not toml.is_file():
        return model_folders, None
    try:
        entries = tomllib.loads(toml.read_text(encoding="utf-8")).get("projects")
    except (tomllib.TOMLDecodeError, OSError, UnicodeDecodeError) as e:
        raise ValueError(f"{toml} cannot be read ({type(e).__name__}: {e})") from e
    if not isinstance(entries, list) or not all(isinstance(p, str) for p in entries):
        raise ValueError(f"{toml}: `projects` must be a list of folder names, got {entries!r}")
    return [Path(p).as_posix() for p in entries], toml


def exist(root: Path, folders: list[str], workspace: Path | None) -> None:
    """A ValueError naming the first of `folders` that is not a folder under `root`, and where it came from."""
    source = str(workspace) if workspace is not None else "the commands that run firn's image"
    for folder in folders:
        if not (Path(root) / folder).is_dir():
            raise ValueError(f"project folder {folder} (from {source}) does not exist under {root}")


def projects(root: Path, data: Mapping[str, object]) -> list[str]:
    """The firn projects of the product (`listed`), each a folder that exists, or a ValueError naming one."""
    folders, workspace = listed(root, _model_folders(data))
    exist(root, folders, workspace)
    return folders


def _outside(root: Path, folders: list[str]) -> list[str]:
    """The folders that do not lie under `root`, symlinks resolved: absolute elsewhere, or escaping by `..`."""
    real = os.path.realpath(root)
    return [f for f in folders if os.path.commonpath([real, os.path.realpath(root / f)]) != real]


def workspace_gate(root: Path, product: str, binary: Path, data: Mapping[str, object], *,
                   docker: bool = False) -> hostinstall.Outcome:
    """`<product>.code-workspace` at the product root when no project carries Java functions: the firn projects
    as folders, `firn.binary` the runtime gate's target relative to the root. With `docker`, the container sees
    only the product root, so a project outside it fails the gate and nothing is written: the server would
    answer it with nothing (spec 2)."""
    root = Path(root)
    folders = projects(root, data)
    outside = _outside(root, folders) if docker else []
    if outside:
        return hostinstall.Outcome(hostinstall.State.FAILED,
                                   f"project folder {', '.join(outside)} lies outside the product root {root}, "
                                   f"and the docker runtime mounts only that root, so firn would answer it with "
                                   f"nothing; use --firn-runtime local or move the project under the root")
    relative = Path(os.path.relpath(binary, root)).as_posix()
    return _written(root, product, folders, {"firn.mode": "stdio", "firn.binary": relative})


#: A folder's own setting of either key is read before the workspace's (firn docs/05 section 7).
_FOLDER_KEY = re.compile(r'"firn\.(binary|argumentFile)"\s*:')


def _folder_settings(root: Path, folders: list[str]) -> list[str]:
    """`<file>:<line>` for each line of a project folder's `.vscode/settings.json` that sets `firn.binary` or
    `firn.argumentFile`. Read as text, not JSON: VS Code's settings are JSONC, and a comment or a trailing
    comma must not turn into "could not tell". A file that cannot be read raises OSError."""
    found = []
    for folder in folders:
        path = Path(root) / folder / ".vscode" / "settings.json"
        if not path.is_file():
            continue
        for number, line in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
            if _FOLDER_KEY.search(line):
                found.append(f"{Path(folder, '.vscode', 'settings.json').as_posix()}:{number}")
    return found


def aggregate_gate(root: Path, product: str, data: Mapping[str, object], source: str, tag: str,
                   folders: list[str], workspace: Path | None,
                   found: list[firnaggregate.Member]) -> hostinstall.Outcome:
    """The workspace when projects carry Java functions (si#930): `firn.binary` and `firn.argumentFile` name the
    aggregate's product binary and argument file. The settings are written as soon as the aggregate's files
    are there (O3), and the gate stays FAILED until the binary is built: a missing binary is not green."""
    root = Path(root)
    if platform.system() != "Linux":
        return hostinstall.Outcome(hostinstall.State.NO_ROUTE,
                                   f"the editor's product binary is a Linux binary built in firn-builder, and firn "
                                   f"has no native builder for {platform.system()} yet (firn#1133, firn#1136)")
    why = firnaggregate.refusal(root, found, folders, workspace is not None)
    if why:
        return hostinstall.Outcome(hostinstall.State.FAILED, why)
    builders = firnaggregate.placed(data)
    pinned = [where for where, _, _, at in firnrelease.firn_tasks(data) if at == tag]
    why = firnaggregate.pin_refusal(tag, pinned, builders)
    if why:
        return hostinstall.Outcome(hostinstall.State.FAILED, why)
    try:
        exist(root, [f for f in folders if f != firnaggregate.AGGREGATE], workspace)
        settings = _folder_settings(root, folders)
        note = firnaggregate.drift_note(data, source)
    except (ValueError, OSError) as e:
        return hostinstall.Outcome(hostinstall.State.FAILED, str(e))
    if settings:
        return hostinstall.Outcome(hostinstall.State.FAILED,
                                   f"{', '.join(settings)} set(s) firn.binary or firn.argumentFile, which a folder "
                                   f"reads before the workspace's, so that folder's server would not run the "
                                   f"product binary; remove the key there")
    missing = [f"{firnaggregate.AGGREGATE}/{name}" for name in firnaggregate.FILES
               if not (root / firnaggregate.AGGREGATE / name).is_file()]
    if missing:
        return hostinstall.Outcome(hostinstall.State.FAILED,
                                   f"{', '.join(missing)} missing: {firnaggregate.write_hint(data)} and commit what "
                                   f"it writes")
    written = _written(root, product, folders, {"firn.mode": "stdio", "firn.binary": firnaggregate.BINARY,
                                                "firn.argumentFile": firnaggregate.ARGUMENTS})
    if hostinstall.rc(written):
        return written
    if not (root / firnaggregate.BINARY).is_file():
        how = (f"build it with {' or '.join(f'`./{product}.sh {where}`' for where, _ in builders)}"
               if builders else firnaggregate.NO_BUILDER)
        return hostinstall.Outcome(hostinstall.State.FAILED,
                                   f"{written.detail} names {firnaggregate.BINARY}, which is not built yet; {how}. "
                                   f"The editor starts its server when the build writes it")
    if not (root / firnaggregate.ARGUMENTS).is_file():
        return hostinstall.Outcome(hostinstall.State.FAILED,
                                   f"{firnaggregate.BINARY} is there and {firnaggregate.ARGUMENTS} is not: a build "
                                   f"that wrote a binary and no argument file is broken; build it again")
    detail = (f"{written.detail}; the editor runs {firnaggregate.BINARY} over {len(found)} project(s) with Java "
              f"functions")
    return hostinstall.Outcome(written.state, detail + (f"; note: {note}" if note else ""))


#: What the editor's search leaves out, in every folder: a build's copies of a model read like the model (si#1487). Explorer shows
#: them still. Relative to the folder, so a source directory called `build` further down stays in the search.
SEARCH_EXCLUDE = {"build": True}


def _named(folders: list[str]) -> list[dict[str, str]]:
    """The workspace's entry of each folder: with its path below what all projects share as its name, since VS Code shows the last
    part alone and projects may share that (si#1487). The aggregate is no project, so its place says nothing about theirs."""
    projects = [Path(f).as_posix() for f in folders if f != firnaggregate.AGGREGATE]
    shared = Path(os.path.commonpath([Path(f).parent for f in projects])) if len({Path(f).is_absolute() for f in projects}) == 1 else Path()
    return [{"path": f, "name": str(Path(f).relative_to(shared).as_posix() if Path(f).is_relative_to(shared) else f)}
            if len(folders) > 1 and Path(f) != Path() else {"path": f} for f in folders]


def _written(root: Path, product: str, folders: list[str], settings: Mapping[str, str]) -> hostinstall.Outcome:
    """`<product>.code-workspace` with `folders` and `settings`, written when it differs. It is generated per
    host, so it must be git-ignored; it stays written and the outcome is FAILED when it is not."""
    text = json.dumps({"folders": _named(folders), "settings": {**settings, "search.exclude": SEARCH_EXCLUDE}}, indent=2) + "\n"
    name = f"{product}.code-workspace"
    path = root / name
    state = hostinstall.State.PRESENT
    if _current(path) != text:
        try:
            _replace(path, text)
        except OSError as e:
            return hostinstall.Outcome(hostinstall.State.FAILED, f"could not write {path}: {e}")
        state = hostinstall.State.INSTALLED
    asked = gitops.git(root, "check-ignore", "-q", name)
    if asked.timed_out or asked.not_started or asked.rc not in (0, 1):
        why = "no answer in time" if asked.timed_out else (asked.not_started or asked.err.strip() or asked.rc)
        return hostinstall.Outcome(hostinstall.State.FAILED, f"could not ask git whether {name} is ignored ({why})")
    if asked.rc == 1:
        if gitops.git(root, "ls-files", "--error-unmatch", name).rc == 0:
            return hostinstall.Outcome(hostinstall.State.FAILED,
                                       f"{path} is written but tracked by git, which no .gitignore line "
                                       f"overrides; untrack it with: git rm --cached {name}")
        return hostinstall.Outcome(hostinstall.State.FAILED,
                                   f"{path} is written but not git-ignored; add the line /{name} to .gitignore")
    return hostinstall.Outcome(state, str(path))


EDITOR_GATES = ("firn extension", "firn runtime", "firn workspace")


def _once(read: Callable[[], firnrelease.Release]) -> Callable[[], firnrelease.Release]:
    """`read`, asked at most once: its release, or its exception, is the answer for the rest of this run. The
    exception is raised again, never turned into a release, so a failed read stays a failure."""
    answer: list[firnrelease.Release] = []
    failure: list[Exception] = []

    def release_of() -> firnrelease.Release:
        if failure:
            raise failure[0]
        if not answer:
            try:
                answer.append(read())
            except Exception as e:
                failure.append(e)
                raise
        return answer[0]
    return release_of


def _pinned(document: Mapping[str, object], source: str) -> tuple[Mapping[str, object], str, str]:
    """The manifest document, the firn tag its commands run, and the image reference the first of them names
    (a digest included), which the docker runtime runs. The one function `editor` hands the document to, so
    the refusal census walks what is decided on the manifest with nothing run yet: the pin. The workspace
    gate's own refusals come after the runtime gate has consulted docker or the release."""
    tag = firnrelease.pinned_tag(document, source)
    image = next(image for _, _, image, at in firnrelease.firn_tasks(document) if at == tag)
    return document, tag, image


def _extension(tag: str, release_of: Callable[[], firnrelease.Release]) -> hostinstall.Outcome:
    """`extension_gate` in a scratch directory of its own; FAILED when that directory cannot be made."""
    try:
        scratch = tempfile.TemporaryDirectory(prefix="simplon-firn-vsix-", ignore_cleanup_errors=True)
    except OSError as e:
        return hostinstall.Outcome(hostinstall.State.FAILED,
                                   f"could not make a scratch directory for the .vsix: {e}")
    with scratch as directory:
        return extension_gate(tag, release_of, Path(directory))


def editor(container: bool, flag: str, declared: tuple[str, ...], editor_flag: str = "") -> list[str]:
    """`support install`'s firn editor gates (si#900): extension, runtime, workspace, in that order, each
    reported in its own words. Says nothing and reads nothing when `firn` is not declared; on the container
    route and in CI all three are SKIPPED before the manifest's pin or the release is read. On a host whose
    editor is `none` (si#924) extension and workspace are SKIPPED and the runtime runs as chosen. The names of
    the gates that failed, as each reported itself (si#923); empty when none did."""
    given = [f"--firn-{what} {value}" for what, value in (("runtime", flag), ("editor", editor_flag)) if value]
    if "firn" not in declared:
        for option in given:
            log.info(f"{option} ignored: `firn` is not in toolchains:")
        return []
    skip = hostinstall.machine_skip_reason(os.environ, container, "editor tools")
    if skip:
        for option in given:
            log.info(f"{option} ignored: the firn editor gates are skipped ({skip})")
        for name in EDITOR_GATES:
            hostinstall.report(name, hostinstall.Outcome(hostinstall.State.SKIPPED, skip))
        return []
    ctx = context.current()
    try:
        data, tag, image = _pinned(ctx.manifest_data(), str(ctx.manifest_path))
    except (ValueError, RuntimeError) as e:  # RuntimeError: an unreadable manifest (context.py)
        log.error(f"firn editor: {e}; not run: {', '.join(EDITOR_GATES)}")
        return ["firn editor"]
    root = Path(ctx.root)
    # si#930: which projects carry Java functions decides which binary the editor runs, so it is read first.
    # A firn.toml that cannot be read is not "none": the workspace gate fails with it (below).
    unknown = ""
    found: list[firnaggregate.Member] = []
    folders: list[str] = []
    workspace_toml: Path | None = None
    try:
        folders, workspace_toml = listed(root, _model_folders(data))
        found = firnaggregate.members(root, folders, listed=workspace_toml is not None)
    except ValueError as e:
        unknown = f"could not tell which projects carry Java functions: {e}"
    failed: list[str] = []
    no_editor = ""  # why extension and workspace are skipped; empty when they run
    not_chosen = ""  # why neither can run: a flag or a store that is not one of EDITORS
    try:
        host_editor, said = choose_editor(editor_flag)
        log.info(f"firn editor: {host_editor} ({said})")
        if host_editor == "none":
            no_editor = f"{editor_file()} says this host has no VS Code; --firn-editor code changes it"
    except (ValueError, OSError) as e:
        not_chosen = str(e)
        log.error(f"firn editor: could not be chosen: {not_chosen}; not run: firn extension, firn workspace")
        failed.append("firn editor")
    release_of = _once(lambda: firnrelease.read(tag))
    choice: Choice | None = None
    unchosen = ""
    if found:
        if flag:
            log.info(f"--firn-runtime {flag} ignored: the editor runs {firnaggregate.BINARY}, the product binary "
                     f"of the aggregate project")
    else:
        try:
            choice = choose_runtime(flag, release_of)
            log.info(f"firn runtime: {choice.runtime} ({choice.source})")
        except (ValueError, OSError, firnrelease.NoToken, firnrelease.ReleaseUnreadable) as e:
            unchosen = str(e)
    if no_editor:
        hostinstall.report("firn extension", hostinstall.Outcome(hostinstall.State.SKIPPED, no_editor))
    elif not not_chosen:
        extension = _extension(tag, release_of)
        hostinstall.report("firn extension", extension)
        if hostinstall.rc(extension):
            failed.append("firn extension")
    if found:
        # O4: the runtime's binary or docker script would be used by no window, and a green line for an unused
        # binary is presence reported as capability.
        hostinstall.report("firn runtime", hostinstall.Outcome(hostinstall.State.SKIPPED,
                                                               f"the editor runs {firnaggregate.BINARY}"))
        if no_editor:
            hostinstall.report("firn workspace", hostinstall.Outcome(hostinstall.State.SKIPPED, no_editor))
            # Three skips and rc 0 would read as a pass, and nothing here looked at the binary (si#924).
            log.warn(f"firn editor: nothing was checked or installed, all {len(EDITOR_GATES)} gates were skipped: "
                     f"this host has no VS Code, and another editor would need {firnaggregate.BINARY}, which this "
                     f"run did not look for")
        elif not not_chosen:
            workspace = aggregate_gate(root, ctx.name, data, str(ctx.manifest_path), tag, folders, workspace_toml,
                                       found)
            hostinstall.report("firn workspace", workspace)
            if hostinstall.rc(workspace):
                failed.append("firn workspace")
        return failed
    if choice is None:
        # nothing was installed, so not the gate's "install failed": the runtime could not be chosen
        log.error(f"firn runtime: could not be chosen: {unchosen}")
        runtime, binary = hostinstall.Outcome(hostinstall.State.FAILED, unchosen), None
    else:
        runtime, binary = runtime_gate(choice, tag, release_of, ctx.root, image=image)
        hostinstall.report("firn runtime", runtime)
    if hostinstall.rc(runtime):
        failed.append("firn runtime")
    if unknown:
        # Before every other reason the workspace is not written, `none` included: whether the runtime above is
        # the one an editor of this product needs could not be told, and a skip would hide that.
        hostinstall.report("firn workspace", hostinstall.Outcome(hostinstall.State.FAILED, unknown))
        return failed + ["firn workspace"]
    if not_chosen:
        return failed
    if no_editor:
        hostinstall.report("firn workspace", hostinstall.Outcome(hostinstall.State.SKIPPED, no_editor))
        return failed
    if binary is None:
        log.error(f"firn workspace: not written, because the runtime gate left no firn binary to point the editor "
                  f"at ({runtime.state.value})")
        return failed + ["firn workspace"]
    try:
        workspace = workspace_gate(ctx.root, ctx.name, binary, data, docker=choice is not None and choice.runtime == "docker")
    except ValueError as e:
        workspace = hostinstall.Outcome(hostinstall.State.FAILED, str(e))
    hostinstall.report("firn workspace", workspace)
    return failed + (["firn workspace"] if hostinstall.rc(workspace) else [])
