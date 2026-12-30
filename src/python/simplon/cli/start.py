"""`simplon init --start`: a whole new product out of an image that starts products (si#1461).

`simplon.adapters.startimage` hands over the files the image made. What is added here is simplon's: launchers, lock files,
completion, CLAUDE.md, workflows. Some of it only the new product's own commands can write, on this machine and with this
machine's packages, so there is a product before the person has one.

THE PERSON'S FOLDER IS TOUCHED ONCE, AT THE END. Everything happens in a folder of its own inside it (inside, because docker on macOS
shares only some folders), which is a git repository of its own. What git tracks there is copied at the end, whole or not at all.
Whatever ends the run before that, a Ctrl-C too, leaves the person's folder as it was. A SIGKILL leaves the folder, which the
next run names.

THE COMMANDS RUN IN A CLEAN ENVIRONMENT (`environment`), since a library's gate calls this from a launcher, whose variables would
answer for the wrong product.
"""
from __future__ import annotations

import contextlib
import os
import shutil
import stat
import sys
import tempfile
from collections.abc import Iterable, Iterator, Mapping
from pathlib import Path

import yaml

from simplon.adapters import modelstart
from simplon.cli import bootstrap
from simplon.kernel import secrets
from simplon.kernel.run import PYTHON_PATHS, run
from simplon.manifest import catalogue, context, load
from simplon.manifest.startchoices import StartRefused
from simplon.tasks import fetchfile, gitops
from simplon.tasks.hostnative import FOREIGN

#: The folder of a run, below the person's.
FOLDER = ".simplon-init-"

#: simplon's own commands around the image's: the first makes the new product's environment, which the others run in, and the last
#: write what depends on what those made. The kernel's catalogue places each of them in every product.
FIRST = ("support launchers",)
LAST = ("support completion", "support claude md", "support github workflows")

#: How long one of these commands may take, in seconds. Chosen: the slowest measured took 64 s, and packages may come slowly.
STEP = 1800.0

#: What a calling launcher sets beside its `LAUNCH_*` and `DELIVERY_*`, an activated environment, and what makes git answer for another
#: repository.
_THE_CALLERS = (*PYTHON_PATHS, "VIRTUAL_ENV", "SIMPLON_PLUGIN_STEP", *FOREIGN)

#: How many of the last lines a failed command said are shown.
_SHOWN = 30


def environment(more: Mapping[str, str]) -> dict[str, str]:
    """What the new product's commands see: this process's environment without what belongs to the caller, and `more`."""
    return {**{name: value for name, value in os.environ.items()
               if not name.startswith(("LAUNCH_", "DELIVERY_")) and name not in _THE_CALLERS}, **more}


def refuse_a_product(name: str, target: Path) -> None:
    """Refuse a `target` that is a product already, before anything is loaded. `Path.exists` says no to a link that leads nowhere."""
    there = [path.relative_to(target).as_posix() for path in (target / f"{name}.sh", target / f"{name}.cmd", target / f"{name}.yaml")
             if os.path.lexists(path)]
    model = target / context.modelfiles.PROJECT_DIR
    there += sorted(path.relative_to(target).as_posix() for path in model.rglob("*.firn"))[:1]
    if there:
        raise StartRefused(f"{target} is a product already: it has {', '.join(there)}. --start makes a new one")


def refuse_taken(target: Path, files: Iterable[str]) -> None:
    """Refuse when `target` has one of `files`, or a file where one of them needs a folder. The ignore file is extended instead."""
    taken = set()
    for rel in files:
        path = target / rel
        if rel != bootstrap.GITIGNORE and os.path.lexists(path):
            taken.add(rel)
        above = path.parent
        while above != target:
            if os.path.lexists(above) and not above.is_dir():
                taken.add(above.relative_to(target).as_posix())
            above = above.parent
    if taken:
        raise StartRefused(f"the new product has files that are already under {target}: {', '.join(sorted(taken))}. Move them aside")
    ignore = target / bootstrap.GITIGNORE
    try:
        if os.path.lexists(ignore):
            ignore.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as unread:
        raise StartRefused(f"{ignore} has to be extended and cannot be read as UTF-8 text ({unread}). Move it aside") from None


def left_behind(target: Path) -> list[Path]:
    """The folders of runs that were killed, or of one that is at work."""
    return sorted(target.glob(f"{FOLDER}*")) if target.is_dir() else []


def make(name: str, target: Path, files: Mapping[str, bytes], *, finish: Iterable[str] = (), packages: Mapping[str, Path] | None = None,
         variables: Mapping[str, str] | None = None) -> list[str]:
    """Make the product `name` under `target` of the image's `files` and say which it consists of. `packages` are local files for
    artifacts of its delivery model, `variables` what its commands need beside the environment. StartRefused, with nothing written, names the step."""
    refuse_taken(target, files)
    made = [place for place in [target, *target.parents] if not place.exists()]
    folder = None
    try:
        target.mkdir(parents=True, exist_ok=True)
        folder = Path(tempfile.mkdtemp(prefix=FOLDER, dir=target))
        folder.chmod(0o755)               # as a checkout has it: a command's container may run as another user
        _finished(name, folder, files, [*FIRST, *finish, *LAST], packages or {}, environment(variables or {}))
        with _step("into your folder"):
            tracked = _tracked(folder, files)
            refuse_taken(target, tracked)
            _hand_over(folder, target, tracked, (files.get(bootstrap.GITIGNORE, b"").decode("utf-8"), bootstrap.render(name)[bootstrap.GITIGNORE]))
        return tracked
    finally:
        if folder is not None:
            _remove(folder)
        with contextlib.suppress(OSError):          # a folder that holds something stays: the product, or what somebody else put there
            for place in made:
                place.rmdir()


@contextlib.contextmanager
def _step(what: str) -> Iterator[None]:
    """One line for a step: its name when it begins, for whoever waits, and how it ended. Whatever ends it names it."""
    print(f"simplon: {what:<26}", end="", file=sys.stderr, flush=True)
    try:
        yield
    except KeyboardInterrupt as stopped:
        print("stopped", file=sys.stderr)
        stopped.add_note(what)
        raise
    # A model that cannot be read is a RuntimeError, a manifest or a file that is refused a ValueError.
    except (OSError, ValueError, context.ManifestUnreadable) as failed:
        print("failed", file=sys.stderr)
        raise StartRefused(f"{what} failed: {failed}") from failed
    print("ok", file=sys.stderr)


def _finished(name: str, folder: Path, files: Mapping[str, bytes], commands: list[str], packages: Mapping[str, Path],
              env: Mapping[str, str]) -> None:
    """The whole product in `folder`: the files, what simplon adds, and what its own commands write."""
    with _step("the files"):
        _git(folder, "-c", "init.defaultBranch=main", "init", "--quiet")
        # simplon writes some files only a product without one needs, a README of tests/ among them: the image's stand.
        rendered = bootstrap.render(name, orch_dir=bootstrap.TEMPLATE_ORCH_DIR)
        both = {rel for rel in files if rel in rendered and rel != bootstrap.GITIGNORE}
        _write(folder, {rel: data for rel, data in files.items() if rel not in both})
    with _step("launchers"):
        # After the model, which names the secrets they hand on.
        bootstrap.write(name, folder, orch_dir=bootstrap.TEMPLATE_ORCH_DIR)
        _write(folder, {rel: files[rel] for rel in both})
        text = modelstart.text(name, folder)
        held = load.load(text, catalogue=catalogue.load())
        known = {" ".join(held.cli_words(group, each)) for group, tasks in held.tasks.items() for each in tasks}
        # The name of a group prints its help and ends with 0, so a run of it would pass for one that did something.
        if unknown := [each for each in commands if each not in known]:
            raise ValueError(f"the new product has no command {', '.join(map(repr, unknown))}, and the image finishes it with that")
    for artifact, file in packages.items():
        with _step(f"package {artifact}"):
            fetchfile.put_in_place(yaml.safe_load(text), artifact, file, folder, "the new product")
    launcher = folder / (f"{name}.cmd" if os.name == "nt" else f"{name}.sh")
    for command in commands:
        with _step(command):
            # Its input is empty: `init` may itself be read from a script's.
            result = run([str(launcher), *command.split()], cwd=str(folder), env=env, inherit=False, input_text="", timeout=STEP,
                         terminal=False)
            if not result.ok:
                said = [line for text_ in (result.out, result.err) for line in text_.splitlines()[-_SHOWN:]]
                raise ValueError(secrets.redact("\n".join([f"exit code {result.rc}, and it said last:", *said])))


def _write(folder: Path, files: Mapping[str, bytes]) -> None:
    for rel, data in files.items():
        path = folder / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)


def _git(root: Path, *args: str) -> str:
    result = gitops.git(root, *args, without=FOREIGN)
    if not result.ok:
        raise OSError(f"git says: {result.err.strip() or f'exit code {result.rc}'}")
    return result.out


def _tracked(folder: Path, files: Iterable[str]) -> list[str]:
    """What belongs to the product: what git takes of it by the product's own ignore file, and not by one of this machine's."""
    _git(folder, "-c", "core.excludesFile=", "add", "--all")
    tracked = [each for each in _git(folder, "ls-files", "-z").split("\0") if each]
    if lost := sorted(rel for rel in files if (folder / rel).exists() and rel not in tracked):
        raise ValueError(f"the image made {', '.join(lost)}, and the {bootstrap.GITIGNORE} of the product leaves that out")
    return tracked


def _hand_over(folder: Path, target: Path, tracked: list[str], ignores: tuple[str, str]) -> None:
    """Copy `tracked` into the person's folder and stage it, all of it or nothing."""
    ignore, repository = target / bootstrap.GITIGNORE, target / ".git"
    extended = ignore.exists()
    fresh = not repository.exists()
    listed = folder / ".git" / "handed-over"
    listed.write_bytes(b"\0".join(os.fsencode(rel) for rel in tracked))
    try:
        with bootstrap.whole_or_nothing(target, tracked):
            for rel in tracked:
                path = target / rel
                path.parent.mkdir(parents=True, exist_ok=True)
                if rel == bootstrap.GITIGNORE and extended:
                    _extend(ignore, *ignores)
                else:
                    shutil.copy(folder / rel, path, follow_symlinks=False)
            if fresh:
                _git(target, "-c", "init.defaultBranch=main", "init", "--quiet")
            # By force: an ignore file the person has had does not know the product. One call, so git's index is whole too.
            _git(target, "--literal-pathspecs", "add", "--force", f"--pathspec-from-file={listed}", "--pathspec-file-nul")
    except BaseException:
        if fresh and repository.exists():
            _remove(repository)
        raise


def _extend(ignore: Path, own: str, block: str) -> None:
    """The product's lines and simplon's below what the person's ignore file says."""
    if own.strip():
        with ignore.open("a", encoding="utf-8", newline="\n") as handle:
            handle.write(("\n" if ignore.stat().st_size else "") + own)
    bootstrap.apply_ignore_block(ignore, block)


def _remove(folder: Path) -> None:
    if os.name == "nt":
        for path in folder.rglob("*"):
            with contextlib.suppress(OSError):
                path.chmod(stat.S_IWRITE)           # git's objects are read-only, which Windows does not delete
    try:
        shutil.rmtree(folder)
    except OSError as failed:
        print(f"simplon: {folder} could not be removed ({failed}); delete it", file=sys.stderr)
