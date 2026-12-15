"""`test:forbidden-words` - no tracked file, and no tracked path, names a word the product has ruled out (si#1211).

WHY THIS IS THE KERNEL'S. A maintainer can rule that no shipped artefact of ANY product may name a word (a
vendor, in the case that raised it, firn#1599). A rule for every product is a mechanism that needs no product
knowledge: which word, how many occurrences are still tolerated and which paths are exempt are the product's
DATA, and arrive through `with:`. A product pytest per repository would be the second copy of one check.

WHAT IS SCANNED, in this first version (Marco, 2026-12-15): what `git ls-files` lists - every tracked path NAME
and every tracked file's CONTENT as it is in the work tree. A symlink is scanned as the target text git stores;
a submodule (a gitlink) by its path name only, and the run says how many it did not enter - its files are
another repository's tracked files. Declared artefacts (an image's filesystem, a binary read as `strings` reads
it, the release notes) are the ticket's second step and not read here.

A NEEDLE NEED NOT BE SPELT. The manifest is itself a tracked file, so a needle written out there would trip the
check it configures. Each needle is a string or a LIST OF PIECES, joined with nothing: `[["ac", "me"]]` looks
for `acme`. Matching is case-insensitive. The run does not print a needle either: it refers to them by count, so
the word reaches a CI log only where a tracked PATH names it, because naming the files is the verdict.

THE VERDICT IS AN EQUALITY, NOT A BOUND. `ceiling` (default 0) is the number of occurrences still tolerated
while a cleanup runs in phases. Above it is red, naming the files and paths with the most. BELOW it is red too,
saying "lower the ceiling to N": a ceiling nobody lowers stops guarding the ground the cleanup already won, and
the next occurrence would be green. Exactly at it is green.

NOTHING IS EVER COUNTED AS 0 THAT WAS NOT READ (CLAUDE.md, the recurring defect). A tracked file that cannot be
read - gone from the work tree, unreadable, a directory where a file was - is red, naming it, whatever the count
says; so is a `git ls-files` that fails. An `exclude:` entry that matches no tracked path is red as well: it
exempts nothing, and like a ceiling nobody lowers it would go on looking like a decision.

THE DECLARATION IS A `with:` VALUE, NOT A MANIFEST SECTION. Only this task reads it - the precedent `test:failures`
set for `not_started` (si#1052) - so its refusals are decided on values handed into the body, which is class B
of the refusal census (si#928) and printed there with the rest of that set.
"""
from __future__ import annotations

import os
import re
from collections.abc import Mapping, Sequence
from pathlib import Path

from simplon.kernel import log
from simplon.kernel.run import run
from simplon.manifest import context

COORDINATE = "test:forbidden-words"

#: How many files a verdict names, the ones with the most occurrences first.
TOP = 10

#: Seconds `git ls-files` may take; a listing that hangs is neither green nor red.
LIST_TIMEOUT = 300

_GITLINK = "160000"
_SYMLINK = "120000"

_FORM = ("`with: { needles: [[\"ac\", \"me\"]], ceiling: 0, exclude: [{ path: vendor/, reason: \"...\" }] }` - "
         "each needle a string or a list of pieces joined with nothing")


def _needles(needles: Sequence[object] | None) -> list[re.Pattern[str]]:
    """Each declared needle as a case-insensitive pattern; a declaration that names none is refused."""
    if isinstance(needles, (str, bytes)) or not isinstance(needles, Sequence) or not needles:
        raise context.TaskRefused(f"{COORDINATE}: no `needles` were named, so there is nothing to look for; "
                                  f"write {_FORM}")
    patterns = []
    for number, needle in enumerate(needles, 1):
        pieces = [needle] if isinstance(needle, str) else needle
        if (isinstance(pieces, (str, bytes)) or not isinstance(pieces, Sequence) or not pieces
                or not all(isinstance(piece, str) for piece in pieces)):
            raise context.TaskRefused(f"{COORDINATE}: needle {number} is neither a string nor a list of string "
                                      f"pieces; write {_FORM}")
        joined = "".join(pieces)
        if not joined:
            raise context.TaskRefused(f"{COORDINATE}: needle {number} is empty, and an empty needle is found "
                                      f"everywhere; write {_FORM}")
        patterns.append(re.compile(re.escape(joined), re.IGNORECASE))
    return patterns


def _ceiling(ceiling: object) -> int:
    if isinstance(ceiling, bool) or not isinstance(ceiling, int) or ceiling < 0:
        raise context.TaskRefused(f"{COORDINATE}: `ceiling` is {ceiling!r}; it is the number of occurrences still "
                                  f"tolerated, a whole number of 0 or more")
    return ceiling


def _excluded(exclude: Sequence[object] | None) -> dict[str, str]:
    """`exclude:` as path -> reason. A path is a tracked file or a directory (trailing `/` optional)."""
    if exclude is None:
        return {}
    if isinstance(exclude, (str, bytes)) or not isinstance(exclude, Sequence):
        raise context.TaskRefused(f"{COORDINATE}: `exclude` is a list of {{ path, reason }} entries; write {_FORM}")
    out: dict[str, str] = {}
    for number, entry in enumerate(exclude, 1):
        path = entry.get("path") if isinstance(entry, Mapping) else None
        reason = entry.get("reason") if isinstance(entry, Mapping) else None
        if not isinstance(path, str) or not path.strip("/"):
            raise context.TaskRefused(f"{COORDINATE}: exclude entry {number} names no `path`; write {_FORM}")
        if not isinstance(reason, str) or not reason.strip():
            raise context.TaskRefused(f"{COORDINATE}: exclude entry {number} ({path}) gives no `reason`; an "
                                      f"exemption nobody explained cannot be reviewed, so each one says why")
        if path.startswith("/") or ".." in Path(path).parts:
            raise context.TaskRefused(f"{COORDINATE}: exclude entry {number} ({path}) is not a path relative "
                                      f"to the product root")
        out[path.rstrip("/")] = reason
    return out


def _covered(path: str, excluded: Mapping[str, str]) -> str | None:
    """The `exclude:` entry that covers `path`, or None."""
    for entry in excluded:
        if path == entry or path.startswith(entry + "/"):
            return entry
    return None


def _tracked(root: Path) -> list[tuple[str, str]] | None:
    """(mode, path) of every tracked entry, or None after saying why git could not list them."""
    result = run(["git", "-C", str(root), "ls-files", "-z", "--stage"], timeout=LIST_TIMEOUT)
    if not result.ok:
        log.error(f"{COORDINATE}: `git ls-files` failed in {root}, so nothing was scanned and there is no count "
                  f"(rc {result.rc}): {(result.err or '').strip()}")
        return None
    entries: dict[str, str] = {}
    for record in result.out.split("\0"):
        if not record:
            continue
        meta, _, path = record.partition("\t")
        entries[path] = meta.split(" ", 1)[0]     # an unmerged path is listed once per stage; one is enough
    if not entries:
        log.error(f"{COORDINATE}: git tracks no file under {root}, so nothing was scanned and 0 would not be a "
                  f"count; run it in the product's checkout")
        return None
    return [(mode, path) for path, mode in entries.items()]


def _count(patterns: Sequence[re.Pattern[str]], text: str) -> int:
    return sum(len(pattern.findall(text)) for pattern in patterns)


def check(needles: Sequence[object] | None = None, ceiling: int = 0, exclude: Sequence[object] | None = None) -> int:
    """Fail unless the tracked files and paths name the forbidden words exactly `ceiling` times.

    The two lists default to None, not `()`: an unpinned parameter becomes a command-line option typed from its
    default, and a `()` default reached the body as the string '()' (measured on this repository)."""
    patterns = _needles(needles)
    limit = _ceiling(ceiling)
    excluded = _excluded(exclude)
    root = context.current().root
    tracked = _tracked(root)
    if tracked is None:
        return 1

    found: dict[str, int] = {}
    unreadable: list[str] = []
    used: set[str] = set()
    submodules = scanned = 0
    for mode, path in tracked:
        entry = _covered(path, excluded)
        if entry is not None:
            used.add(entry)
            continue
        scanned += 1
        hits = _count(patterns, path)
        try:
            if mode == _GITLINK:
                submodules += 1
            elif mode == _SYMLINK:
                hits += _count(patterns, os.readlink(root / path))
            else:
                hits += _count(patterns, (root / path).read_bytes().decode("utf-8", "surrogateescape"))
        except OSError as exc:
            unreadable.append(f"{path} ({exc.strerror or exc})")
            continue
        if hits:
            found[path] = hits

    total = sum(found.values())
    log.info(f"{COORDINATE}: {scanned} tracked paths scanned for {len(patterns)} needle(s), case-insensitive; "
             f"{len(tracked) - scanned} excluded by {len(excluded)} `exclude:` entr{'y' if len(excluded) == 1 else 'ies'}"
             + (f"; {submodules} submodule(s) scanned by path name only" if submodules else ""))
    for path, hits in sorted(found.items(), key=lambda item: (-item[1], item[0]))[:TOP]:
        log.info(f"  {hits:>7}  {path}")
    if len(found) > TOP:
        log.info(f"  ... and {len(found) - TOP} more file(s) with {sum(sorted(found.values())[:-TOP])} occurrence(s)")

    red = False
    if unreadable:
        red = True
        log.error(f"{COORDINATE}: {len(unreadable)} tracked file(s) could not be read, so {total} is not a count: "
                  + "; ".join(unreadable[:TOP]) + (f"; and {len(unreadable) - TOP} more" if len(unreadable) > TOP else ""))
    unused = sorted(set(excluded) - used)
    if unused:
        red = True
        log.error(f"{COORDINATE}: `exclude:` names {', '.join(unused)}, which no tracked path is under; an "
                  f"exemption for nothing still reads as a decision - remove the entry")
    if red:
        return 1
    if total > limit:
        log.error(f"{COORDINATE}: {total} occurrence(s) of the forbidden words in {len(found)} tracked file(s) and "
                  f"path(s), above the ceiling of {limit}; the files with the most are listed above")
        return 1
    if total < limit:
        log.error(f"{COORDINATE}: {total} occurrence(s), below the ceiling of {limit}: lower the ceiling to {total}, "
                  f"so the ground the cleanup won stays won")
        return 1
    log.ok(f"{COORDINATE}: {total} occurrence(s) of the forbidden words, exactly the ceiling of {limit}")
    return 0
