"""A container build in a throwaway copy of the product tree (si#1311, Marco 2026-12-23).

WHAT IT IS FOR. A build container mounts the product tree writable, because the tools it runs write beside the
sources. In a job whose token can publish, every later step runs from that same tree. So there the container is given
a copy, and only what its command declares as output comes back into the tree.

WHO DECIDES. The generated workflow sets `ENV` in every job that can publish (`workflowgen._can_publish`), and no
manifest key exists for it: whether a job holds such a token is read off the job. Without the variable nothing here
does anything, so a build on a developer's machine writes into the tree as it always did, incremental state included.

WHAT IS COPIED: everything, `.git` included (a build may ask git for its version) and what earlier steps made. A copy
that left something out would fail the build over it, and nothing in it can reach the tree. It lies under the output
root, because on the launcher's container route the daemon can mount nothing outside the product tree
(`adapters.hostpath`). It is removed when the block ends. A run killed from outside leaves it there, where
`actions/checkout` or a product's `clean` takes it with the rest of the output; a later copy leaves it out.

WHAT COMES BACK: each declared path, when it is there, in place of what the tree has at that path. What git
does not track there is taken out of the copy before the build, and a build that changed nothing at the path wrote no
output, so an earlier build's is never taken for this one's. A path that leads through a link, holds anything
but files, directories and links, or holds a link that leads out of it is refused, the rule `workflowgen.UNPACK_SCRIPT`
holds a hand-off to, and setuid and setgid bits are dropped as they are there.

WHAT THIS DOES NOT DO. A build still decides what its own output contains. Named caches (`caches:`) outlive the copy
as they outlive the tree. A task that runs its tool on the host, or a product's own code that starts a container, is
not run in a copy.
"""
from __future__ import annotations

import os
import shutil
import stat
import tempfile
from collections.abc import Iterator, Mapping, Sequence, Set
from contextlib import contextmanager, suppress
from pathlib import Path, PurePosixPath

from simplon.adapters.tools import BIN_DIR
from simplon.kernel import log
from simplon.manifest import artifactsection, context, outputs
from simplon.manifest.layout import validate_relative_dir
from simplon.model.command import TaskCommand
from simplon.tasks import gitops, handoff

#: Set to `ON` by a generated workflow in a job that can publish. The launcher's container route passes every
#: `DELIVERY_*` name on.
ENV = "DELIVERY_BUILD_COPY"
ON = "1"

#: The one task whose output no parameter of its own names, so that only `produces:` says what comes back.
DECLARES_ITS_OUTPUT = "toolchain:run"

#: Where the copies lie, below the output root.
DIRECTORY = "build-copy"


def wanted() -> bool:
    """Whether this process builds in a copy. Any value but `ON` is refused: read as "no", a mistyped one would build
    in the tree with nobody told."""
    value = os.environ.get(ENV, "")
    if value not in ("", ON):
        raise ValueError(f"{ENV} is {value!r}; it is `{ON}`, which builds in a throwaway copy of the tree, or unset")
    return value == ON


class Tree:
    """The tree one command's containers mount: the product root, or a copy of it."""

    def __init__(self, where: str, returns: Sequence[str], copied: bool) -> None:
        self._where, self._copied = where, copied
        self._returns = tuple(validate_relative_dir(path, f"{where}: the output path", "give a path under the "
                                                    "product root", inside="the product root") for path in returns)
        self._path: Path | None = None
        self._before: dict[str, object] = {}
        if copied:
            covering = [path for path in self._returns if handoff.covers_what_runs(path)]
            if covering:
                raise ValueError(f"{where}: its output path '{covering[0]}' covers what later steps of this job run "
                                 f"(`.git`, or {BIN_DIR}, where the kernel keeps the programs it fetched), so it cannot "
                                 f"come back from the copy it is built in; declare the directory or file it writes")
            self._refuse_overlaps()

    def _refuse_overlaps(self) -> None:
        """One output inside another would be moved away with it, and one that holds the copies would delete them."""
        root = context.current().root
        copies = PurePosixPath((outputs.root() / DIRECTORY).relative_to(root).as_posix())
        for at, path in enumerate(self._returns):
            here = PurePosixPath(path)
            if copies.is_relative_to(here) or here.is_relative_to(copies):
                raise ValueError(f"{self._where}: its output path '{path}' covers {copies}, where the throwaway copies "
                                 f"of the tree lie; declare the directory or file it writes below the output root")
            for other in self._returns[at + 1:]:
                if here.is_relative_to(other) or PurePosixPath(other).is_relative_to(here):
                    raise ValueError(f"{self._where}: its output paths '{path}' and '{other}' overlap, so one would "
                                     f"come back inside the other; declare the outer one alone")

    def root(self) -> Path:
        """The directory to mount as the product root. The copy is made on the first call and not before, so that what
        the caller prepares in the tree (a home, an emptied output, a mount point) is in it."""
        product = context.current().root
        if not self._copied:
            return product
        if self._path is None:
            self._path = _copy(product, outputs.root() / DIRECTORY, self._where)
            for relative in self._returns:
                _empty(self._path, relative, self._where)
                self._before[relative] = _state(self._path / relative)
            log.info(f"{self._where}: building in a throwaway copy of the tree; "
                     f"{', '.join(self._returns)} come{'s' if len(self._returns) == 1 else ''} back from it")
        return self._path

    def bring_back(self) -> tuple[str, ...]:
        """Put every declared output the build wrote into the product tree, and return the ones it did not write: no
        file there, or the files that were there before it, untouched. A no-op without a copy. A ValueError names what may not come back,
        and nothing has come back then; one about a file operation that failed says how far it got."""
        if self._path is None:
            return ()
        done: list[str] = []
        try:
            # Compared first: the check below takes setuid and setgid bits off, which is a change of its own.
            wrote = {relative: _state(self._path / relative) != self._before[relative] for relative in self._returns}
            checked = {relative: _checked(self._path, relative, self._where) for relative in self._returns}
            found = {relative: source if wrote[relative] else None for relative, source in checked.items()}
            for relative, source in found.items():
                if source is not None:
                    _put(source, context.current().root / relative)
                    done.append(relative)
        except OSError as failed:
            raise ValueError(f"{self._where}: an output could not be brought back from the copy it was built in: "
                             f"{_one_line(failed)}. Back in the tree: {', '.join(done) or 'none'}") from failed
        return tuple(relative for relative, source in found.items() if source is None)

    def discard(self) -> None:
        if self._path is not None:
            _remove(self._path.parent)


@contextmanager
def tree(where: str, returns: Sequence[str]) -> Iterator[Tree]:
    """The tree `where`'s containers mount while the block runs. `returns` are its outputs, relative to the root."""
    held = Tree(where, returns, wanted())
    try:
        yield held
    finally:
        held.discard()


def _spec(command: str) -> TaskCommand | None:
    """The command typed as `command`, when the manifest has it and it runs a task."""
    ctx = context.current()
    words = tuple(command.split())
    if words and words[0] == context.launcher(ctx.name):
        words = words[1:]
    manifest = ctx.manifest()
    spec = next((spec for group, members in manifest.commands.items() for name, spec in members.items()
                 if words in ((*group.split("."), name), manifest.cli_words(group, name))), None)
    return spec if isinstance(spec, TaskCommand) else None


def declared_by(command: str) -> tuple[str, ...]:
    """The paths `command` declares under `produces:`, or none: outside a job that can publish a command need not say what it
    writes, and a product's own code may start a toolchain without being a command."""
    ctx = context.current()
    spec = _spec(command) if ctx.manifest_path.is_file() else None
    return produced(spec, artifactsection.declared(ctx.manifest_data())) if spec is not None else ()


def outputs_of(command: str) -> tuple[str, ...]:
    """The paths of the artifacts the command typed as `command` declares under `produces:`, which is what comes back
    for a task that takes no output path itself (`toolchain:run`). A ValueError where the command is not found or
    declares none: its work would be thrown away with the copy, and the run would be green."""
    ctx = context.current()
    spec = _spec(command)
    if spec is None:
        raise ValueError(f"'{command}' is no command of {ctx.manifest_path.name} that runs a task, so what it writes is "
                         f"not known, and in this job a build runs in a throwaway copy of the tree ({ENV})")
    found = produced(spec, artifactsection.declared(ctx.manifest_data()))
    if not found:
        raise ValueError(f"'{command}' {NO_OUTPUT}")
    return found


#: Why a command without a declared output does not run in a job that can publish, and the way out: said by the
#: workflow generator, and by the run itself where the job was not generated.
NO_OUTPUT = ("declares no output, and in a job that can publish a container build runs in a throwaway copy of the tree "
             "from which only its declared output comes back: declare what it writes as an artifact with a `path:` "
             "(`kind: directory` or `kind: file`) and bind it with `produces: { out: <artifact> }`")


def produced(spec: TaskCommand, artifacts: Mapping[str, artifactsection.Declared]) -> tuple[str, ...]:
    """The `path:` of every artifact `spec` produces that has one."""
    return tuple(artifacts[name].path for names in spec.produces.values() for name in names
                 if name in artifacts and artifacts[name].path)


def _copy(root: Path, below: Path, where: str) -> Path:
    """A copy of `root` in a new directory of `below`, without the copies that lie there. Files the caller could not
    copy are a ValueError naming the first: a build in half a tree would fail over something else."""
    try:
        below.mkdir(parents=True, exist_ok=True)
        target = Path(tempfile.mkdtemp(dir=below)) / "tree"
    except OSError as failed:
        raise ValueError(f"{where}: this job can publish, so the build runs in a copy of the tree, and no directory "
                         f"could be made for it: {_one_line(failed)}") from failed

    def left_out(directory: str, names: list[str]) -> set[str]:
        at = Path(directory)
        # A socket or a pipe is no source; opening a pipe would wait for its other end.
        return {name for name in names
                if at / name == below or not _is(at / name, stat.S_ISREG, stat.S_ISDIR, stat.S_ISLNK)}

    try:
        shutil.copytree(root, target, symlinks=True, ignore=left_out)
    except (shutil.Error, OSError) as failed:
        _remove(target.parent)
        first = failed.args[0][0] if isinstance(failed, shutil.Error) and failed.args[0] else (str(failed),)
        raise ValueError(f"{where}: this job can publish, so the build runs in a copy of the tree, and the tree could "
                         f"not be copied: {_one_line(': '.join(str(part) for part in first))}") from failed
    return target


def _is(path: Path, *kinds) -> bool:
    mode = path.lstat().st_mode
    return any(kind(mode) for kind in kinds)


def _one_line(said: object) -> str:
    """`said` with every character that does not print written as its escape: a file's name may hold a newline, and a
    CI runner reads a log line that starts with `::` as a command."""
    return "".join(c if c.isprintable() else c.encode("unicode_escape").decode("ascii") for c in str(said))


def _reached(tree_: Path, relative: str, where: str) -> Path | None:
    """`relative` in the copy, or None when it is not there; refused when a part of it is a link."""
    at = tree_
    for part in Path(relative).parts:
        at = at / part
        if at.is_symlink():
            raise ValueError(f"{where}: its output '{relative}' leads through a link, "
                             f"{_one_line(at.relative_to(tree_).as_posix())}, so it does not come back into the tree")
        if not at.exists():
            return None
    return at


def _empty(tree_: Path, relative: str, where: str) -> None:
    """Take out of the copy what git does not track at `relative`: an earlier build's output, which a build that writes
    nothing would otherwise bring back. Tracked files stay, because the product put them there. So does the directory
    itself: the caller may have made it as a mount point."""
    try:
        at = _reached(tree_, relative, where)
        if at is not None:
            _clear(at, {tree_ / path for path in _tracked(relative, where)}, top=True)
    except OSError as failed:
        raise ValueError(f"{where}: an earlier build's output could not be taken out of the copy: "
                         f"{_one_line(failed)}") from failed


def _clear(at: Path, tracked: Set[Path], *, top: bool = False) -> None:
    if at in tracked:
        return
    if at.is_dir() and not at.is_symlink() and (top or any(path.is_relative_to(at) for path in tracked)):
        at.chmod(stat.S_IMODE(at.lstat().st_mode) | stat.S_IRWXU)  # an earlier build may have made it read-only
        for path in at.iterdir():
            _clear(path, tracked)
    else:
        _delete(at)


def _tracked(relative: str, where: str) -> list[str]:
    """The files git tracks at `relative`, relative to the product root; none in a tree that is no checkout."""
    root = context.current().root
    listed = gitops.git(root, "ls-files", "-z", "--recurse-submodules", "--", f":(literal){relative}")
    if not listed.ok and not (root / ".git").exists():
        return []
    if not listed.ok or "\ufffd" in listed.out:  # a name `run` could not decode would be taken for untracked
        raise ValueError(f"{where}: git could not say which files it tracks at '{relative}', so nothing was taken out "
                         f"and nothing was built: {_one_line(listed.err.strip() or 'a name is not UTF-8')}")
    return [path for path in listed.out.split("\0") if path]


def _state(at: Path) -> dict[str, object]:
    """Every file and link at `at`, with what a write to it changes."""
    paths = [Path(top) / name for top, directories, files in os.walk(at) for name in (*directories, *files)]
    return {str(path): (seen.st_mode, seen.st_size, seen.st_ctime_ns, seen.st_ino) for path in (at, *paths)
            if os.path.lexists(path) and not stat.S_ISDIR((seen := path.lstat()).st_mode)}


def _checked(tree_: Path, relative: str, where: str) -> Path | None:
    """`relative` in the copy, or None when it is not there; refused when it reaches out of itself."""
    at = _reached(tree_, relative, where)
    if at is None:
        return None
    if not _is(at, stat.S_ISREG, stat.S_ISDIR):
        raise ValueError(f"{where}: its output '{relative}' is no file and no directory, so it does not come back")
    inside = Path(os.path.realpath(at))
    _plain_mode(at)
    for top, directories, files in os.walk(at, onerror=_raise) if at.is_dir() else ():
        for name in (*directories, *files):
            path = Path(top) / name
            shown = _one_line(path.relative_to(tree_).as_posix())
            if path.is_symlink():
                if os.path.isabs(os.readlink(path)) or not Path(os.path.realpath(path)).is_relative_to(inside):
                    raise ValueError(f"{where}: its output '{relative}' holds the link {shown}, which leads out of it, "
                                     f"so it does not come back into the tree")
            elif not _is(path, stat.S_ISREG, stat.S_ISDIR):
                raise ValueError(f"{where}: its output '{relative}' holds {shown}, which is no file, directory or link, "
                                 f"so it does not come back into the tree")
            else:
                _plain_mode(path)
    return at


def _raise(failed: OSError) -> None:
    """`os.walk` passes over a directory it cannot read; one nobody looked into does not come back."""
    raise failed


def _plain_mode(path: Path) -> None:
    """Drop setuid and setgid: a file that comes back runs as whoever starts it, never as its owner."""
    mode = path.lstat().st_mode
    if mode & (stat.S_ISUID | stat.S_ISGID):
        path.chmod(stat.S_IMODE(mode) & ~(stat.S_ISUID | stat.S_ISGID))


def _put(source: Path, target: Path) -> None:
    """Move `source` to `target`, in place of what is there. A directory its owner may not write to cannot be moved
    into another one, so it gets that permission for the move and loses it again."""
    target.parent.mkdir(parents=True, exist_ok=True)
    if os.path.lexists(target):
        _delete(target)
    mode = stat.S_IMODE(source.lstat().st_mode)
    if source.is_dir():
        source.chmod(mode | stat.S_IRWXU)
    shutil.move(source, target)
    target.chmod(mode)


def _delete(path: Path) -> None:
    """Remove one file, link or directory, the read-only directories a tool made of its own included."""
    if path.is_symlink() or not path.is_dir():
        path.unlink()
        return
    path.chmod(stat.S_IMODE(path.lstat().st_mode) | stat.S_IRWXU)
    for top, directories, _ in os.walk(path):
        for below in (Path(top) / name for name in directories):
            if not below.is_symlink():
                below.chmod(stat.S_IMODE(below.lstat().st_mode) | stat.S_IRWXU)
    shutil.rmtree(path)


def _remove(directory: Path) -> None:
    """Remove `directory`. What stays is said and is no failure: it lies under the output root and nothing reads it."""
    with suppress(OSError):
        _delete(directory)
    with suppress(OSError):  # the directory the copies lie in, unless another build's is still there
        directory.parent.rmdir()
    if directory.exists():
        log.warn(f"the throwaway copy {directory} could not be removed; nothing reads it, and a clean of the output "
                 f"directory takes it")
