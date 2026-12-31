"""What earlier jobs left in the temporary directory of a machine that outlives them (si#1437).

A job that is killed cleans up nothing, and a machine's /tmp is often a tmpfs with a size and a number of files of its
own: full of what `pytest`, `pip` and this kernel left there, it stops every later job.

CONSERVATIVE BY RULE, because on a machine with several runners somebody else's work lies beside this job's. An entry
goes only when it is a DIRECTORY of this user, carries a name of a tool in `KNOWN`, and nothing at any depth in it was
touched for a day, unless pytest has given it up already (`GIVEN_UP`). An entry with a git checkout in it is somebody's work whatever its name (but for `OWN_CHECKOUTS`),
and one with a mount in it holds what lies elsewhere: both stay whole, and are said. Everything else stays too, and the
largest of it is named, so a person can decide. No link is followed or removed, and no plain file: it may be a lock a run holds
(`tasks.image.BUILDER_LOCK` is one), and with a second file under its name two builds would no longer wait for each
other.
"""
from __future__ import annotations

import os
import re
import shutil
import stat
import sys
from fnmatch import fnmatch
from pathlib import Path
from typing import NamedTuple

#: The names that are cleaned: pytest's runs, pip's scratch directories, and what this kernel makes there itself.
#: `test_tempclean.py` holds that a new prefix in the kernel joins them.
KNOWN = ("pytest-of-*", "pip-*", "simplon-*", "change-pr-*", "test-wheel-*")
#: pytest keeps all runs of a user in one directory, which every run touches, so its runs are judged one by one and the
#: directory itself stays.
PER_RUN, RUN = "pytest-of-*", "pytest-*"
#: What pytest calls a run it is about to delete. A deletion that does not get through leaves it (si#1480), and it is nobody's any
#: more, so its age does not matter: on simplon's runner thirteen of them held 79 % of the files /tmp can hold.
GIVEN_UP = "garbage-*"
#: Where a git checkout is no sign of somebody's work: tests make repositories in pytest's runs, and `tasks.changepr`
#: works in a worktree of its own.
OWN_CHECKOUTS = (PER_RUN, "change-pr-*")
OLDER_THAN_S = 24 * 3600
#: How many of the entries nobody knows are named.
NAMED = 5
#: What is mounted where, as Linux says it. The device number does not say it for a bind mount of the same disk.
MOUNTS = Path("/proc/self/mountinfo")

MOUNTED = "a directory is mounted in it"
OTHER_DISK = "another disk is mounted in it"
CHECKOUT = "it holds a git checkout"
ANOTHERS = "files of another user are in it, all else in it is gone"


class Entry(NamedTuple):
    """One entry of a directory, measured without following a link."""

    name: str
    size: int
    files: int
    #: The newest change anywhere in it. The change time counts beside the modification time: an unpacked archive
    #: brings old modification times along, and nobody can set the change time back.
    newest: float
    #: Why it could not be measured whole, or "".
    unread: str = ""
    #: Why it is to stay although all of it is known, or "".
    keep: str = ""

    def __str__(self) -> str:
        # repr: anybody may name a file there, and a line break in the name would write a line of its own into the log
        return f"{self.name!r} ({self.amount})"

    @property
    def amount(self) -> str:
        return f"{self.size / 2**20:.0f} MB, {self.files} files"


class Cleaned(NamedTuple):
    removed: int
    freed: int
    #: (which, why)
    failed: list[tuple[str, str]]
    #: (which, why): old and of a known name, and not this command's to remove.
    left: list[tuple[str, str]]
    unknown: list[Entry]


def measure(path: Path) -> Entry:
    """`path` with everything below it."""
    top = os.lstat(path)
    size, files, newest, unread, keep = 0, 0, 0.0, "", ""
    todo: list[tuple[str, os.stat_result]] = [(str(path), top)]
    while todo:
        where, found = todo.pop()
        size += found.st_size
        newest = max(newest, found.st_mtime, found.st_ctime)
        if not stat.S_ISDIR(found.st_mode):
            files += 1
            continue
        if found.st_dev != top.st_dev:
            keep = OTHER_DISK
            continue
        try:
            with os.scandir(where) as inside:
                for child in inside:
                    if child.name == ".git":
                        keep = keep or CHECKOUT   # a mount weighs more: it holds for `OWN_CHECKOUTS` too
                    try:
                        todo.append((child.path, child.stat(follow_symlinks=False)))
                    except FileNotFoundError:
                        continue
        except FileNotFoundError:
            continue
        except OSError as refused:
            unread = refused.strerror or str(refused)
    return Entry(path.name, size, files, newest, unread, keep)


def largest(directory: Path) -> list[Entry]:
    """The largest entries of `directory`, for the message about a full disk. Empty when it cannot be read."""
    try:
        names = os.listdir(directory)
    except OSError:
        return []
    return _largest([entry for name in names if (entry := _measured(directory / name)) is not None])


def clean(directory: Path, *, now: float, older_than_s: float = OLDER_THAN_S) -> Cleaned:
    """Remove what the module head allows from `directory`, and say what stayed."""
    try:
        paths, mounts, real = sorted(directory.iterdir()), _mount_points(), directory.resolve()
    except OSError as refused:
        return Cleaned(0, 0, [(str(directory), refused.strerror or str(refused))], [], [])
    removed, freed = 0, 0
    failed: list[tuple[str, str]] = []
    left: list[tuple[str, str]] = []
    unknown: list[Entry] = []
    for path in paths:
        if path.is_symlink():
            continue
        if not path.is_dir() or not any(fnmatch(path.name, known) for known in KNOWN):
            if (entry := _measured(path)) is not None:
                unknown.append(entry)
            continue
        if not _own(path):
            continue
        if str(real / path.name) in mounts:
            left.append((str(path), MOUNTED))
            continue
        try:
            ours = [path] if not fnmatch(path.name, PER_RUN) else sorted(
                run for run in path.iterdir() if fnmatch(run.name, RUN) or fnmatch(run.name, GIVEN_UP))
        except OSError as refused:
            failed.append((str(path), refused.strerror or str(refused)))
            continue
        for old in ours:
            inside = f"{real / old.relative_to(directory)}/"
            if any(f"{mount}/".startswith(inside) for mount in mounts):
                left.append((str(old), MOUNTED))
                continue
            entry = _measured(old) if _own(old) and old.is_dir() else None
            given_up = old != path and fnmatch(old.name, GIVEN_UP)
            if entry is None or now - entry.newest < older_than_s and not given_up:
                continue
            if entry.keep and not (entry.keep == CHECKOUT and any(fnmatch(path.name, own) for own in OWN_CHECKOUTS)):
                left.append((str(old), entry.keep))
                continue
            # What cannot be read whole may hold a checkout; of what pytest gave up that does not matter.
            if entry.unread and not given_up:
                failed.append((str(old), entry.unread))
                continue
            reason = _remove(old)
            rest = _measured(old) if reason else None
            freed += entry.size - (rest.size if rest else 0)
            if not reason:
                removed += 1
            elif _anothers(old):
                left.append((str(old), ANOTHERS))
            else:
                failed.append((str(old), reason))
    return Cleaned(removed, freed, failed, left, _largest(unknown))


def _mount_points() -> set[str]:
    """Where something is mounted. Only Linux has the list; there an unreadable one raises, since without it nothing
    may be removed."""
    if sys.platform != "linux":
        return set()
    # `36 35 98:0 /root /where rw ...`, with space, tab, line break and backslash written as three octal digits.
    lines = MOUNTS.read_text(encoding="utf-8", errors="surrogateescape").split("\n")
    return {re.sub(r"\\([0-7]{3})", lambda code: chr(int(code[1], 8)), line.split(" ")[4]) for line in lines if line}


def _largest(entries: list[Entry]) -> list[Entry]:
    return sorted(entries, key=lambda entry: (entry.size, entry.files), reverse=True)[:NAMED]


def _own(path: Path) -> bool:
    """Whether `path` is this user's and no link."""
    try:
        found = os.lstat(path)
    except OSError:
        return False
    return found.st_uid == os.getuid() and not stat.S_ISLNK(found.st_mode)


def _measured(path: Path) -> "Entry | None":
    """`path` measured, or None when it is gone meanwhile."""
    try:
        return measure(path)
    except OSError:
        return None


def _remove(path: Path) -> str:
    """Why `path` could not be removed whole, or "". `rmtree` follows no link, and what is gone already is fine. One file that refuses,
    as one a container left does, keeps nothing else there."""
    refused: list[OSError] = []

    def on(_: object, __: str, raised: "tuple[type[BaseException], BaseException, object]") -> None:
        if not isinstance(why := raised[1], OSError):
            raise why
        if not isinstance(why, FileNotFoundError):
            refused.append(why)
    shutil.rmtree(path, onerror=on)             # `onexc` came with Python 3.12
    return refused[0].strerror or str(refused[0]) if refused else ""


def _anothers(path: Path) -> bool:
    """Whether something in `path` is another user's."""
    return any(not _is_ours(Path(where) / name) for where, folders, files in os.walk(path) for name in (*folders, *files))


def _is_ours(path: Path) -> bool:
    try:
        return os.lstat(path).st_uid == os.getuid()
    except OSError:
        return True
