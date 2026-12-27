"""What a `toolchain:run` command need not do again, and what has to be there before it runs (si#672).

BY CONTENT, NOT BY DATE. After a green run the kernel keeps a digest of the inputs, the image and the line beside the output
root. The next run is up to date when that digest is the same and every output is there. A date would call a fresh checkout
newer than everything, and would miss an input that is gone.

ONE RECORD PER SET OF OUTPUTS and not per command: several commands may prepare the same directory, and each has to see what the last
one left. It is taken away before a run, so a run that failed or was killed leaves none.

NEVER IN A JOB THAT CAN PUBLISH: what is published there is built there (`tasks.buildcopy`).

WHAT THE DIGEST DOES NOT SEE: the value of a variable that crosses by `env: pass:`, and a change somebody made to an output.
"""
from __future__ import annotations

import hashlib
import json
import os
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from simplon.adapters import docker
from simplon.kernel import log
from simplon.kernel.run import run
from simplon.manifest import context, outputs
from simplon.manifest.layout import validate_relative_dir

#: Where the records lie, below the output root, so that a clean of the outputs takes them along.
DIRECTORY = "up-to-date"
PREPARE_KEYS = ("argv", "inputs", "makes")


@dataclass(frozen=True)
class Prepare:
    """What has to be made before the command: a line for the same container, what it reads and what it makes."""

    argv: tuple[str, ...]
    inputs: tuple[str, ...]
    makes: tuple[str, ...]


def paths(raw: object, where: str, key: str) -> tuple[str, ...]:
    """A list of paths under the product root, as `inputs:` and `makes:` take it."""
    if not isinstance(raw, Sequence) or isinstance(raw, str) or not raw or not all(isinstance(one, str) for one in raw):
        raise ValueError(f"{where}: `{key}:` must be a list of paths under the product root, got {raw!r}")
    return tuple(validate_relative_dir(one, f"{where}: `{key}:`", "give a path under the product root",
                                       inside="the product root") for one in raw)


def prepare(raw: object, where: str) -> Prepare:
    if not isinstance(raw, Mapping) or set(raw) != set(PREPARE_KEYS):
        raise ValueError(f"{where}: `prepare:` takes exactly {', '.join(f'`{key}:`' for key in PREPARE_KEYS)}: the line to run "
                         f"first, what it reads and what it makes; got {raw!r}")
    argv = raw["argv"]
    if not isinstance(argv, Sequence) or isinstance(argv, str) or not argv:
        raise ValueError(f"{where}: `prepare: argv:` must be a list of words, got {argv!r}")
    return Prepare(tuple(str(word) for word in argv), paths(raw["inputs"], where, "prepare: inputs"),
                   paths(raw["makes"], where, "prepare: makes"))


def tools(raw: object, where: str) -> tuple[str, ...]:
    if not isinstance(raw, Sequence) or isinstance(raw, str) or not raw or not all(isinstance(one, str) and one for one in raw):
        raise ValueError(f"{where}: `tools:` must be a list of program names, got {raw!r}")
    return tuple(raw)


def digest(where: str, inputs: Sequence[str], made: Sequence[str], line: object) -> str:
    """One word for the content of `inputs` and for `line`, which holds whatever else decides the result. What the command makes itself is no
    input, nor is anything below the output root unless it is named. A LINK COUNTS WITH WHAT IT LEADS TO: its own text stays the same when
    that changes."""
    root = context.current().root
    left_out = {root / path for path in made} | {outputs.root(), root / ".git"}
    total = hashlib.sha256(json.dumps(line, sort_keys=True, default=str).encode())
    for path in inputs:
        at = root / path
        if not os.path.lexists(at):
            raise ValueError(f"{where}: its input '{path}' is not there, so nothing can say whether the output is up to date")
        try:
            for one, content, runs in _files(at, _without(left_out, at), set()):
                name = one.relative_to(root).as_posix().encode(errors="surrogateescape")
                total.update(b"%d:%s%d:" % (len(name), name, runs))
                total.update(hashlib.sha256(content).digest())
        except OSError as error:
            raise ValueError(f"{where}: its input '{path}' could not be read, so nothing can say whether the output is up to date: "
                             f"{error}") from error
        except _Unseen as link:
            raise ValueError(f"{where}: its input '{path}' holds the link {link}. Name inputs without it") from link
    return total.hexdigest()


def _without(left_out: "set[Path]", named: Path) -> "set[Path]":
    """`left_out` without what the input `named` lies in or, being a link, leads into: whoever names it means its content."""
    root = context.current().root
    real, inside = named.resolve(), root.resolve()
    there = root / real.relative_to(inside) if named.is_symlink() and real.is_relative_to(inside) else named
    return {one for one in left_out if one != named and not there.is_relative_to(one)} | {outputs.root() / DIRECTORY}  # its own records


class _Unseen(Exception):
    """A link whose content is not read, by its path and why."""


def _files(at: Path, left_out: "set[Path]", entered: "set[Path]") -> "Iterator[tuple[Path, bytes, bool]]":
    """Each file with its content and whether it can be run, a link by its text and by what it leads to. `entered` are the directories a link
    has led to: each is read once, which also ends a circle."""
    if at in left_out:
        return
    if at.is_symlink():
        yield at, os.readlink(at).encode(errors="surrogateescape"), False
        if not at.exists():  # it leads nowhere, or to itself
            return
        root = context.current().root
        real, inside = at.resolve(), root.resolve()
        if not real.is_relative_to(inside):
            if real.is_dir():
                raise _Unseen(f"{at.relative_to(root).as_posix()}, which leads to a directory outside of the product, and nothing says when "
                              f"that changes")
            if real.is_file():
                yield at, real.read_bytes(), os.access(real, os.X_OK)
            return
        there = root / real.relative_to(inside)
        if there in entered:
            return
        if any(one in left_out for one in (there, *there.parents)):
            raise _Unseen(f"{at.relative_to(root).as_posix()}, which leads to what is built here, and that is no input unless it is named")
        entered.add(there)
        yield from _files(there, left_out, entered)
    elif at.is_dir():
        for below in sorted(at.iterdir()):
            yield from _files(below, left_out, entered)
    elif at.is_file():  # a socket or a pipe has no content to read
        yield at, at.read_bytes(), at.stat().st_mode & 0o111 != 0


def missing(made: Sequence[str]) -> tuple[str, ...]:
    return tuple(path for path in made if not (context.current().root / path).exists())


def _record(made: Sequence[str]) -> Path:
    return outputs.root() / DIRECTORY / hashlib.sha256("\0".join(sorted(made)).encode()).hexdigest()[:32]


def current(made: Sequence[str], wanted: str, image: str) -> bool:
    """Whether the last green run made `made` from what `wanted` stands for, with the image as it is now."""
    record = _record(made)
    return not missing(made) and record.is_file() and record.read_text(encoding="utf-8") == f"{wanted} {_image_id(image)}\n"


def forget(made: Sequence[str]) -> None:
    _record(made).unlink(missing_ok=True)


def remember(made: Sequence[str], wanted: str, image: str) -> None:
    """Keep that `made` is up to date. Asked for the image after the run, because a first run is what loads it. Without the image's id
    nothing is kept: the next run then runs."""
    known = _image_id(image)
    if known:
        record = _record(made)
        record.parent.mkdir(parents=True, exist_ok=True)
        record.write_text(f"{wanted} {known}\n", encoding="utf-8")


@contextmanager
def alone(made: Sequence[str]) -> Iterator[None]:
    """Hold what makes `made` for this process: two gates that start at once would install into one directory together."""
    import fcntl  # POSIX only, as `unittests` holds its venvs
    at = _record(made).with_suffix(".lock")
    at.parent.mkdir(parents=True, exist_ok=True)
    with at.open("w") as held:
        fcntl.flock(held, fcntl.LOCK_EX)
        yield


def _image_id(image: str) -> str:
    asked = run(["docker", "image", "inspect", "--format", "{{.Id}}", image])
    return asked.out.strip() if asked.ok else ""


def not_built(image: str) -> str:
    """Why `image` cannot run here, or "": it is the name an image of this product gets on the machine that builds it (`local:`), and it is
    not here. No registry is asked for such a name, whatever others the image has. The words name the command that builds it."""
    ctx = context.current()
    if not ctx.manifest_path.is_file():
        return ""
    built = _built_as(ctx.manifest_data(), image)
    if built is None or _image_id(image):
        return ""
    from simplon.tasks import image as image_task  # imports `toolchain`, which imports this module
    return f"the image {image} is not on this machine. It is the name '{built}' gets where it is built: {image_task.run_first(built, 'build:image')}"


def _built_as(document: Mapping[str, object], image: str) -> str | None:
    """The artifact of this product that is built under the name `image` on this machine."""
    section = document.get("artifacts")
    return next((str(name) for name, one in section.items() if isinstance(one, Mapping) and one.get("local") == image),
                None) if isinstance(section, Mapping) else None


def lacking(image: str, wanted: Sequence[str]) -> str:
    """Why `image` cannot run the command, or "": a program it has to have is not in it, which is how an image shows
    that it is older than the command expects."""
    asked = docker.run_container(
        ["docker", "run", "--rm", "--network", "none", "--name", (name := docker.container_name(context.current().name)),
         "--entrypoint", "sh", image, "-c", 'for one; do command -v "$one" >/dev/null || echo "$one"; done', "sh", *wanted],
        name, capture=True)
    if asked.rc != 0:
        return f"could not ask the image {image} for its tools, which needs an `sh` in it: {asked.err.strip()[-300:]}"
    absent = asked.out.split()
    return (f"the image {image} has no {', '.join(absent)}, so it is older than this command or another one: build or pin a newer "
            f"one") if absent else ""


def say(where: str, made: Sequence[str]) -> None:
    log.ok(f"{where}: up to date, nothing was run: {', '.join(made)} was made from the same inputs, image and line")
