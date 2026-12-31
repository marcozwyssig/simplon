"""`simplon init --start`: a whole new product out of an image that starts products (si#1461).

`simplon.adapters.startimage` hands over the files the image made. What is added here is simplon's: launchers, lock files,
completion, CLAUDE.md, workflows. Some of it only the new product's own commands can write, on this machine and with this
machine's packages, so there is a product before the person has one.

THE PERSON'S FOLDER IS TOUCHED ONCE, AT THE END. Everything happens in a folder of its own inside it (inside, because docker on macOS
shares only some folders), which is a git repository of its own. What git tracks there is copied at the end, whole or not at all.
Whatever ends the run before that, a Ctrl-C, a SIGTERM or a closed terminal too, leaves the person's folder as it was. A SIGKILL leaves
the folder of the run, which its own ignore file hides from the person's git and which the next run names.

THE ORDER OF `command`: what costs nothing and can refuse comes first (the options, the target), then docker and the image, the
answers, the access to what the product stands on, and only then the run and the slow commands. At a terminal the access comes before
the first question, so that nobody answers in vain.

AT A TERMINAL IT ASKS for what no option answers (`startdialog`), and only there. When every answer is given it asks nothing, so the
line it prints for "the same again" runs by itself.

THE COMMANDS RUN IN A CLEAN ENVIRONMENT (`environment`), since a library's gate calls this from a launcher, whose variables would
answer for the wrong product. What a person sets for the machine stays (`MACHINE`).
"""
from __future__ import annotations

import contextlib
import os
import re
import shlex
import shutil
import signal
import stat
import sys
import tempfile
import threading
from collections.abc import Collection, Iterable, Iterator, Mapping
from pathlib import Path
from typing import NamedTuple

import yaml

import simplon
from simplon.adapters import docker, github, githubpackages, modelstart, startimage
from simplon.cli import bootstrap, startdialog
from simplon.kernel import secrets
from simplon.kernel.run import PYTHON_PATHS, run
from simplon.manifest import catalogue, context, load, startchoices
from simplon.manifest.startchoices import Combination, Need, StartRefused
from simplon.tasks import fetchfile, gitops, launchers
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

#: The settings of the kernel's namespace that belong to the machine and not to the product a launcher runs: where packages, logins and
#: caches are, and how docker comes. Each is documented for a person or a runner to set, and no launcher outside a container sets one.
MACHINE = ("DELIVERY_NEXUS_URL", "DELIVERY_REGISTRY_CONFIG", "DELIVERY_DIST_CACHE", "DELIVERY_DIR_CACHE", "DELIVERY_DOCKER_BOOTSTRAP",
           "DELIVERY_FIRN_DEPENDENCIES")

#: What simplon and the finishing commands write for the repository. When an ignore file leaves one out, the product lacks it.
_WRITTEN = ("CLAUDE.md", ".claude/settings.json", "deploy/completions/", ".github/workflows/", f"{bootstrap.TEMPLATE_ORCH_DIR}/requirements.")

#: A launcher of simplon's, the bash one and the one for Windows.
_LAUNCHER = re.compile(r"(?m)^(set \"?)?LAUNCH_PRODUCT=")

#: How many of the last lines a failed command said are shown.
_SHOWN = 30


class Application(NamedTuple):
    """What `--start <name>` and the first question offer: `image` is the one simplon names, by its digest, "" as long as there is none."""

    name: str
    label: str
    image: str


#: NAMING THE IMAGE HERE IS ALL IT TAKES for a plain `simplon init` at a terminal to offer it.
APPLICATION = Application("cleon-firn", "an application made with cleon-firn (private: needs access to its image)", "")


class Options(NamedTuple):
    """What a person writes on the command line, as they wrote it."""

    image: str
    directory: str | None = None
    answers: tuple[str, ...] = ()
    answers_file: str | None = None
    replaced: tuple[str, ...] = ()
    packages: tuple[str, ...] = ()


class Made(NamedTuple):
    files: list[str]
    commands: frozenset[str]


def chosen(product: str, target: Path, *, asked: bool) -> str | None:
    """What a `simplon init` without `--start` makes: the name of the application, or None for the empty product. `asked` is `--ask`,
    which wants an answer when there is nothing to ask. KeyboardInterrupt when the person stops,
    StartRefused where neither may lie."""
    if not APPLICATION.image:
        if asked:
            print("simplon init: there is nothing to ask, since this simplon names no application yet: it makes the empty product. "
                  "--start <image> --ask asks what an image asks", file=sys.stderr)
        return None
    if not startdialog.at_a_terminal():
        return None
    try:
        refuse_a_product(product, target)
    except StartRefused:
        return None                 # the scaffold says what is in its way
    if shutil.which("git"):         # the empty product needs none
        refuse_inside(target)
    return APPLICATION.name if startdialog.is_an_application(APPLICATION.label) else None


def questions(image: str) -> int:
    """`--questions`: what `image` asks, on stdout."""
    try:
        print(startchoices.shown(_asked(image)))
    except StartRefused as refused:
        print(f"simplon init: {refused}", file=sys.stderr)
        return 2
    return 0


def command(product: str, target: Path, options: Options) -> int:
    """`simplon init <product> --start <image>`: 0 and a whole product, or nothing written: 2 and why, 130 for a Ctrl-C."""
    try:
        _start(product, target, options)
    except (StartRefused, OSError) as why:
        return refused(why)
    except KeyboardInterrupt as stop:
        return stopped(stop)
    return 0


def stopped(stop: KeyboardInterrupt) -> int:
    """The last note names what was going on, those before it what could not be taken back."""
    *left, where = getattr(stop, "__notes__", []) or ["the start"]
    print(file=sys.stderr)                      # the line the ^C stands in
    _ended(f"stopped at: {where}", left)
    return 130


def refused(why: Exception) -> int:
    _ended(str(why), getattr(why, "__notes__", []))
    return 2


def _ended(why: str, left: list[str]) -> None:
    """`left` is what could not be taken back."""
    print("\n".join([f"simplon init: {why}", *(left or ["Nothing was written."])]), file=sys.stderr)


def _start(product: str, target: Path, options: Options) -> None:
    given, replaced = _answers(options), _pairs("--replace", options.replaced)
    packages = {name: Path(file) for name, file in _pairs("--package", options.packages).items()}
    if absent := [str(file) for file in packages.values() if not file.is_file()]:
        raise StartRefused(f"--package: {', '.join(absent)} is no file")
    refuse_a_place(product, target)
    for folder in left_behind(target):
        print(f"simplon: {folder} is of another run: delete it, unless that is still at work", file=sys.stderr)
    choices = _asked(options.image)
    if newer := startchoices.held_against(choices, bootstrap.released_pin(simplon.__version__)):
        print(f"simplon: {newer}", file=sys.stderr)
    variables = None
    if startdialog.at_a_terminal():
        given, variables = _dialog(product, target, choices, given, replaced, packages)
    answers = startchoices.answered(choices, product=product, image=_image(options.image), given=given, replaced=replaced)
    if replaced:
        print(f"simplon: this combination was not tried: {', '.join(f'{name} = {value}' for name, value in replaced.items())}",
              file=sys.stderr)
    if variables is None:
        variables = access(answers.combination.needs, packages)
    made = make(product, target, startimage.product(_image(options.image), answers.firn, product), finish=answers.combination.finish,
                packages=packages, variables=variables)
    print(_told(product, target, options, answers.given, variables, made))


def _dialog(product: str, target: Path, choices: startchoices.Choices, given: dict[str, str], replaced: Mapping[str, str],
            packages: Mapping[str, Path]) -> tuple[dict[str, str], dict[str, str] | None]:
    """`given` with what a person answers beside it, and the variables of `access` when it was asked."""
    asked = "combination" not in given and len(choices.combinations) > 1
    if asked:
        given = {**given, "combination": startdialog.combination(choices)}
    combination: Combination | None = startchoices.combination_of(choices, given)
    if combination is None or startchoices.faults(combination, given, replaced):
        return given, None          # an option is wrong: `answered` says it, and nobody is asked before
    ahead = startchoices.missing(combination, given)
    if not ahead and not asked:
        return given, None
    variables = access(combination.needs, packages)
    words = " ".join(word.capitalize() for word in product.split("-"))
    given = {**given, **startdialog.answers(ahead, {"": words, "owner": _owner_of(target)})}
    if not startdialog.is_wanted(combination, given):
        raise StartRefused("not made, as you say")
    return given, variables


def _owner_of(target: Path) -> str:
    """The GitHub account the repository around `target` belongs to, "" when it does not say."""
    around = next(place for place in [target, *target.parents] if place.is_dir())
    origin = gitops.git(around, "remote", "get-url", "origin", without=FOREIGN)
    found = github.locate(origin.out) if origin.ok else None
    return found[0].split("/")[0] if found else ""


def _image(start: str) -> str:
    """What `--start` names, as docker knows it."""
    return APPLICATION.image if start == APPLICATION.name else start


def _asked(start: str) -> startchoices.Choices:
    """The choices of the image `start` names, which is loaded when it is not here."""
    image = _image(start)
    if not image and start:
        raise StartRefused(f"this simplon does not know which image of {start} to take: give one, --start <registry>/<repository>:<version>")
    if image.startswith("-"):
        raise StartRefused(f"--start: {image} is no image")
    try:
        docker.pinned_image(image, "--start", hint="name one version, <registry>/<repository>:<version>")
    except ValueError as moving:
        raise StartRefused(str(moving)) from None
    if start != APPLICATION.name:
        print(f"simplon: {image} is not an image simplon names. What it makes runs commands on this machine: take one of somebody you trust",
              file=sys.stderr)
    startimage.get_ready(image)
    return startchoices.read(startimage.choices(image))


def _pairs(option: str, written: Iterable[str]) -> dict[str, str]:
    """`NAME=VALUE`s, each name once."""
    found: dict[str, str] = {}
    for each in written:
        name, equals, value = each.partition("=")
        if not equals or not name:
            raise StartRefused(f"{option}: {each!r} is not NAME=VALUE")
        if name in found:
            raise StartRefused(f"{option}: {name} is given twice")
        found[name] = value
    return found


def _answers(options: Options) -> dict[str, str]:
    """What `--answers` and `--answer` say, which may not both answer one question."""
    given = _pairs("--answer", options.answers)
    if options.answers_file is None:
        return given
    try:
        text = Path(options.answers_file).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as unread:
        raise StartRefused(f"--answers: {options.answers_file} cannot be read as UTF-8 text: {unread}") from None
    listed = _pairs(f"--answers {options.answers_file}", [line for line in text.split("\n") if line.strip()])
    if both := sorted(set(given) & set(listed)):
        raise StartRefused(f"{', '.join(both)} is answered by --answer and in {options.answers_file}")
    return {**listed, **given}


def access(needs: Iterable[Need], packages: Mapping[str, Path]) -> dict[str, str]:
    """The variables the product's commands need and this shell does not have. Every token is shown to GitHub first, so that a missing
    access is said now and not by a download in the middle. What `packages` gives needs none."""
    found, refused = {}, []
    for need in needs:
        if need.artifacts and set(need.artifacts) <= set(packages):
            continue
        token = secrets.read(need.env).strip()
        try:
            if not token:
                token = githubpackages.token()
                secrets.register(need.env, token)
                found[need.env] = token
                print(f"simplon: {need.env} is not set, so your GitHub login is taken for it", file=sys.stderr)
            github.other(need.repository, token)
        except (githubpackages.PackageError, github.Unanswered) as closed:
            refused.append(f"{need.env} has to be a GitHub token that can read {need.repository}: {need.why}. {closed}")
    if refused:
        raise StartRefused("\n".join(refused))
    return found


def _told(product: str, target: Path, options: Options, given: Mapping[str, str], variables: Iterable[str], made: Made) -> str:
    """What the person reads at the end: where it is, how to do it again, and what to type."""
    again = ["simplon", "init", product]
    if options.directory is not None:
        again += ["--dir", options.directory]
    again += ["--start", options.image]
    for option, pairs in (("--answer", [f"{name}={value}" for name, value in given.items()]), ("--replace", options.replaced),
                          ("--package", options.packages)):
        for pair in pairs:
            again += [option, pair]
    windows = os.name == "nt"
    export = "$env:{} = gh auth token" if windows else 'export {}="$(gh auth token)"'
    following = [] if target == Path.cwd() else [f"cd {shlex.quote(str(target))}"]
    following += ['git commit -m "New product"',
                  f"{f'.{os.sep}{product}.cmd' if windows else f'./{product}.sh'} {'test ci' if 'test ci' in made.commands else 'help'}"]
    return "\n".join([f"Made '{product}' under {target}: staged, not committed.", f"The same again: {shlex.join(again)}",
                      *(f"In every new shell: {export.format(name)}" for name in variables), f"Type next:  {' && '.join(following)}"])


def environment(product: str, more: Mapping[str, str]) -> dict[str, str]:
    """What the commands of the new `product` see: this process's environment without what belongs to the caller, and `more`. A caller
    of the same name names its own environment in the variable the new product reads its from, and the new one may not declare it."""
    callers = (*_THE_CALLERS, launchers.env_var_name(product))
    return {**{name: value for name, value in os.environ.items() if name in MACHINE
               or not name.startswith(("LAUNCH_", "DELIVERY_")) and name not in callers}, **more}


def refuse_a_place(product: str, target: Path) -> None:
    """Refuse a `target` that cannot take the new product, by what is there now: asked before anything is loaded and anybody is asked."""
    refuse_a_product(product, target)
    refuse_inside(target)
    refuse_taken(target, [rel for rel in bootstrap.render(product, orch_dir=bootstrap.TEMPLATE_ORCH_DIR) if rel != f"{product}.yaml"])


def refuse_inside(target: Path) -> None:
    """Refuse a `target` below the root of a git repository. The root itself, a fresh clone, is where a product belongs."""
    if outer := repository_around(target):
        raise StartRefused(f"{target} is inside the git repository {outer}, and the new product is a repository of its own, which the outer "
                           "one cannot add. Start outside of it, or name another folder with --dir")


def repository_around(target: Path) -> Path | None:
    """The git repository `target` lies in without being its root."""
    around = next(place for place in [target, *target.parents] if place.is_dir())
    found = gitops.git(around, "rev-parse", "--show-toplevel", env={"LC_ALL": "C"}, without=FOREIGN)
    if not found.ok:
        if "not a git repository (or any" in found.err:           # without the rest it is a `.git` that leads nowhere
            return None
        raise StartRefused(f"git says at {around}: {found.err.strip() or f'exit code {found.rc}'}")
    top = Path(found.out.rstrip("\n"))
    return None if around == target and top.samefile(target) else top


def refuse_a_product(name: str, target: Path) -> None:
    """Refuse a `target` that is a product already, before anything is loaded. `Path.exists` says no to a link that leads nowhere."""
    there = [path.relative_to(target).as_posix() for path in (target / f"{name}.sh", target / f"{name}.cmd", target / f"{name}.yaml")
             if os.path.lexists(path)]
    # One of another name: its files would lie among the new ones.
    there += sorted(path.name for path in [*target.glob("*.sh"), *target.glob("*.cmd")] if path.name not in there and path.is_file()
                    and _LAUNCHER.search(path.read_text(encoding="utf-8", errors="replace")))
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
            if above.is_symlink() or os.path.lexists(above) and not above.is_dir():       # git adds nothing through a link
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
         variables: Mapping[str, str] | None = None) -> Made:
    """Make the product `name` under `target` of the image's `files` and say what it consists of. `packages` are local files for
    artifacts of its delivery model, `variables` what the commands of `finish` see beside the environment. StartRefused, with nothing written, names the step."""
    refuse_taken(target, files)
    made = [place for place in [target, *target.parents] if not place.exists()]
    outer = None
    with _stoppable():
        try:
            target.mkdir(parents=True, exist_ok=True)
            outer = Path(tempfile.mkdtemp(prefix=FOLDER, dir=target))
            outer.chmod(0o755)            # as a checkout has it: a command's container may run as another user
            (outer / bootstrap.GITIGNORE).write_text("*\n", encoding="utf-8")        # for the person's git, should it be left
            folder = outer / name
            folder.mkdir()
            folder.chmod(0o755)
            ours, theirs = environment(name, {}), environment(name, variables or {})
            steps = [*((each, ours) for each in FIRST), *((each, theirs) for each in finish), *((each, ours) for each in LAST)]
            own, commands = _finished(name, folder, files, steps, packages or {})
            with _step("into your folder"):
                tracked = _tracked(folder, {*files, *own})
                refuse_taken(target, tracked)
                _hand_over(folder, target, tracked, (files.get(bootstrap.GITIGNORE, b"").decode("utf-8"), bootstrap.render(name)[bootstrap.GITIGNORE]))
            return Made(tracked, commands)
        finally:
            if outer is not None:
                _remove(outer)
            with contextlib.suppress(OSError):          # a folder that holds something stays: the product, or what somebody else put there
                for place in made:
                    place.rmdir()


class _Stopped(KeyboardInterrupt):
    """A signal that ends this process: it unwinds as a Ctrl-C does."""


@contextlib.contextmanager
def _stoppable() -> Iterator[None]:
    """Have a SIGTERM or a closed terminal unwind the body, so that it cleans up, and then end this process by the same signal. A signal
    somebody else handles, or that is ignored, stays theirs."""
    if threading.current_thread() is not threading.main_thread():
        yield
        return
    modelstart.remove_at_the_end()          # its handler first: ours goes back to it, and it removes the manifest
    came: list[int] = []

    def stop(signum: int, frame: object) -> None:
        if not came:                        # a second one would end the cleaning up
            came.append(signum)
            raise _Stopped
    before = {signum: held for signum in (getattr(signal, each) for each in ("SIGTERM", "SIGHUP") if hasattr(signal, each))
              if (held := signal.getsignal(signum)) == signal.SIG_DFL or getattr(held, "ends_the_process", False)}
    for signum in before:
        signal.signal(signum, stop)
    try:
        yield
    finally:
        for signum, held in before.items():
            signal.signal(signum, held)
        if came:
            os.kill(os.getpid(), came[0])


@contextlib.contextmanager
def _step(what: str) -> Iterator[None]:
    """One line for a step: its name when it begins, for whoever waits, and how it ended. Whatever ends it names it."""
    try:
        print(f"simplon: {what:<26}", end="", file=sys.stderr, flush=True)      # in here: whoever reads the name may stop it at once
        yield
    except KeyboardInterrupt as stopped:
        print("stopped", file=sys.stderr)
        stopped.add_note(what)
        raise
    # A model that cannot be read is a RuntimeError, a manifest or a file that is refused a ValueError.
    except (OSError, ValueError, context.ManifestUnreadable) as failed:
        print("failed", file=sys.stderr)
        refused = StartRefused(f"{what} failed: {failed}")
        for left in getattr(failed, "__notes__", []):           # what could not be taken back
            refused.add_note(left)
        raise refused from failed
    print("ok", file=sys.stderr)


def _finished(name: str, folder: Path, files: Mapping[str, bytes], steps: list[tuple[str, dict[str, str]]],
              packages: Mapping[str, Path]) -> Made:
    """The whole product in `folder`: the files, what simplon adds, and what `steps` write, its own commands with what each sees. Back come
    the files simplon added and every command it has."""
    with _step("the files"):
        _git(folder, "-c", "init.defaultBranch=main", "init", "--quiet", "--template=")     # a template can leave files out
        # simplon writes some files only a product without one needs, a README of tests/ among them: the image's stand.
        rendered = bootstrap.render(name, orch_dir=bootstrap.TEMPLATE_ORCH_DIR)
        both = {rel for rel in files if rel in rendered and rel != bootstrap.GITIGNORE}
        _write(folder, {rel: data for rel, data in files.items() if rel not in both})
    with _step("launchers"):
        # After the model, which names the secrets they hand on.
        written = bootstrap.write(name, folder, orch_dir=bootstrap.TEMPLATE_ORCH_DIR)
        _write(folder, {rel: files[rel] for rel in both})
        text = modelstart.text(name, folder)
        held = load.load(text, catalogue=catalogue.load())
        known = frozenset(" ".join(held.cli_words(group, each)) for group, tasks in held.tasks.items() for each in tasks)
        # The name of a group prints its help and ends with 0, so a run of it would pass for one that did something.
        if unknown := [each for each, _ in steps if each not in known]:
            raise ValueError(f"the new product has no command {', '.join(map(repr, unknown))}, and the image finishes it with that")
    for artifact, file in packages.items():
        with _step(f"package {artifact}"):
            fetchfile.put_in_place(yaml.safe_load(text), artifact, file, folder, "the new product")
    launcher = folder / (f"{name}.cmd" if os.name == "nt" else f"{name}.sh")
    for command, env in steps:
        with _step(command):
            # Its input is empty: `init` may itself be read from a script's.
            result = run([str(launcher), *command.split()], cwd=str(folder), env=env, inherit=False, input_text="", timeout=STEP,
                         terminal=False)
            if not result.ok:
                said = [line for text_ in (result.out, result.err) for line in text_.splitlines()[-_SHOWN:]]
                raise ValueError(secrets.redact("\n".join([f"exit code {result.rc}, and it said last:", *said])))
    return Made([path.relative_to(folder).as_posix() for path in written], known)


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


def _tracked(folder: Path, files: Collection[str]) -> list[str]:
    """What belongs to the product: what git takes of it by the product's own ignore file, and not by one of this machine's."""
    _git(folder, "-c", "core.excludesFile=", "add", "--all")
    tracked = [each for each in _git(folder, "ls-files", "-z").split("\0") if each]
    ignored = _git(folder, "-c", "core.excludesFile=", "ls-files", "-z", "--others", "--ignored", "--exclude-standard").split("\0")
    if lost := sorted(rel for rel in ignored if rel in files or rel.startswith(_WRITTEN)):
        raise ValueError(f"the {bootstrap.GITIGNORE} of the new product leaves out what belongs to it: {', '.join(lost)}")
    return tracked


def _hand_over(folder: Path, target: Path, tracked: list[str], ignores: tuple[str, str]) -> None:
    """Copy `tracked` into the person's folder and stage it, all of it or nothing."""
    ignore, repository = target / bootstrap.GITIGNORE, target / ".git"
    extended = ignore.exists()
    fresh = not repository.exists()
    index = target / _git(target, "rev-parse", "--git-path", "index").rstrip("\n") if not fresh else None
    held = index.read_bytes() if index is not None and index.exists() else None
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
        if index is None:
            if repository.exists():
                _remove(repository)
        elif held is None:
            index.unlink(missing_ok=True)
        elif index.read_bytes() != held:            # git was done already, and what it names is gone again
            index.write_bytes(held)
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
