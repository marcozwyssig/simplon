"""What earlier jobs left in the temporary directory of a machine that outlives them (si#1437).

A job that is killed cleans up nothing, and a machine's /tmp is often a tmpfs with a size and a number of files of its
own: full of what `pytest`, `pip` and this kernel left there, it stops every later job.

CONSERVATIVE BY RULE, because on a machine with several runners somebody else's work lies beside this job's. An entry
goes only when it belongs to this user, carries a name of a tool in `KNOWN`, and nothing in it was touched for a day.
Everything else stays, and the largest of it is named, so a person can decide. No link is followed or removed.
"""
from __future__ import annotations

import os
import shutil
import stat
from fnmatch import fnmatch
from pathlib import Path
from typing import NamedTuple

#: The names that are cleaned: pytest's runs, pip's scratch directories, and what this kernel makes there itself.
#: `test_tempclean.py` holds that a new prefix in the kernel joins them.
KNOWN = ("pytest-of-*", "pip-*", "simplon-*", "change-pr-*", "test-wheel-*")
#: Known by name and never to be removed: the lock the builds of a machine share (`tasks.image.BUILDER_LOCK`). With a
#: second file under its name two builds would no longer wait for each other.
KEPT = ("simplon-builder.lock",)
#: pytest keeps all runs of a user in one directory, which every run touches, so its runs are judged one by one.
PER_RUN = "pytest-of-*"
OLDER_THAN_S = 24 * 3600
#: How many of the entries nobody knows are named.
NAMED = 5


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

    def __str__(self) -> str:
        # repr: anybody may name a file there, and a line break in the name would write a line of its own into the log
        return f"{self.name!r} ({self.size / 2**20:.0f} MB, {self.files} files)"


class Cleaned(NamedTuple):
    removed: int
    freed: int
    failed: list[str]
    unknown: list[Entry]


def measure(path: Path) -> Entry:
    """`path` with everything below it."""
    top = os.lstat(path)
    size, files, newest, unread = 0, 0, 0.0, ""
    todo: list[tuple[str, os.stat_result]] = [(str(path), top)]
    while todo:
        where, found = todo.pop()
        size += found.st_size
        newest = max(newest, found.st_mtime, found.st_ctime)
        if not stat.S_ISDIR(found.st_mode):
            files += 1
            continue
        if found.st_dev != top.st_dev:
            unread = "another disk is mounted in it"
            continue
        try:
            with os.scandir(where) as inside:
                for child in inside:
                    try:
                        todo.append((child.path, child.stat(follow_symlinks=False)))
                    except FileNotFoundError:
                        continue
        except FileNotFoundError:
            continue
        except OSError as refused:
            unread = refused.strerror or str(refused)
    return Entry(path.name, size, files, newest, unread)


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
        paths = sorted(directory.iterdir())
    except OSError as refused:
        return Cleaned(0, 0, [f"{directory}: {refused.strerror or refused}"], [])
    removed, freed = 0, 0
    failed: list[str] = []
    unknown: list[Entry] = []
    for path in paths:
        if path.name in KEPT or path.is_symlink():
            continue
        if not any(fnmatch(path.name, known) for known in KNOWN):
            if (entry := _measured(path)) is not None:
                unknown.append(entry)
            continue
        if not _own(path):
            continue
        try:
            ours = sorted(path.iterdir()) if fnmatch(path.name, PER_RUN) and path.is_dir() else [path]
        except OSError as refused:
            failed.append(f"{str(path)!r}: {refused.strerror or refused}")
            continue
        for old in ours:
            entry = _measured(old) if _own(old) else None
            if entry is None or now - entry.newest < older_than_s:
                continue
            reason = entry.unread or _remove(old)
            if reason:
                failed.append(f"{str(old)!r}: {reason}")
            else:
                removed, freed = removed + 1, freed + entry.size
    return Cleaned(removed, freed, failed, _largest(unknown))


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
    """Why `path` could not be removed, or "". `rmtree` follows no link, and one that is gone already is fine."""
    try:
        if path.is_dir():
            shutil.rmtree(path)
        else:
            path.unlink()
    except FileNotFoundError:
        return ""
    except OSError as refused:
        return refused.strerror or str(refused)
    return ""
