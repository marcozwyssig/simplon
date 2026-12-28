"""What earlier jobs left in the temporary directory of a machine that outlives them (si#1437).

A job that is killed cleans up nothing, and a machine's /tmp is often a tmpfs with a size and a number of files of its
own: full of what `pytest`, `pip` and this kernel left there, it stops every later job.

CONSERVATIVE BY RULE, because on a machine with several runners somebody else's work lies beside this job's. An entry
goes only when it is a DIRECTORY of this user, carries a name of a tool in `KNOWN`, and nothing at any depth in it was
touched for a day. Everything else stays, and the largest of it is named, so a person can decide. No link is followed
or removed, and no plain file: it may be a lock a run holds (`tasks.image.BUILDER_LOCK` is one), and with a second file
under its name two builds would no longer wait for each other.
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
#: pytest keeps all runs of a user in one directory, which every run touches, so its runs are judged one by one and the
#: directory itself stays.
PER_RUN, RUN = "pytest-of-*", "pytest-*"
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
        return f"{self.name!r} ({self.amount})"

    @property
    def amount(self) -> str:
        return f"{self.size / 2**20:.0f} MB, {self.files} files"


class Cleaned(NamedTuple):
    removed: int
    freed: int
    #: (which, why)
    failed: list[tuple[str, str]]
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
        return Cleaned(0, 0, [(str(directory), refused.strerror or str(refused))], [])
    removed, freed = 0, 0
    failed: list[tuple[str, str]] = []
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
        try:
            ours = sorted(run for run in path.iterdir() if fnmatch(run.name, RUN)) if fnmatch(path.name, PER_RUN) else [path]
        except OSError as refused:
            failed.append((str(path), refused.strerror or str(refused)))
            continue
        for old in ours:
            entry = _measured(old) if _own(old) and old.is_dir() else None
            if entry is None or now - entry.newest < older_than_s:
                continue
            reason = entry.unread or _remove(old)
            if reason:
                failed.append((str(old), reason))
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
        shutil.rmtree(path)
    except FileNotFoundError:
        return ""
    except OSError as refused:
        return refused.strerror or str(refused)
    return ""
