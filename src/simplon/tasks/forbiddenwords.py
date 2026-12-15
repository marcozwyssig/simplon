"""`test:forbidden-words` - no tracked file, and no tracked path, names a word the product has ruled out (si#1211).

WHY THIS IS THE KERNEL'S. A maintainer can rule that no shipped artefact of ANY product may name a word (a
vendor, in the case that raised it, firn#1599). A rule for every product is a mechanism that needs no product
knowledge: which word, how many occurrences are still tolerated and which paths are exempt are the product's
DATA, and arrive through `with:`. A product pytest per repository would be the second copy of one check.

WHAT IS SCANNED, in this first version (Marco, 2026-12-15): what `git ls-files` lists - every tracked path NAME
and every tracked file's CONTENT as it is in the work tree. A symlink is scanned as the target `os.readlink`
reads from the work tree (never followed); a submodule (a gitlink) by its path name only, and the run says how
many it did not enter - its files are another repository's tracked files. Declared artefacts (an image's filesystem, a binary read as `strings` reads
it, the release notes) are the ticket's second step and not read here.

A NEEDLE NEED NOT BE SPELT. The manifest is itself a tracked file, so a needle written out there would trip the
check it configures. Each needle is a string or a LIST OF PIECES, joined with nothing: `[["ac", "me"]]` looks
for `acme`. Matching is case-insensitive. The run does not print a needle either: it refers to needles by count,
and every path it prints has each match masked with `*`, so the word does not reach a CI log by way of the check
that keeps it out.

HOW IT COUNTS. Each needle's matches are counted without overlap (`aaa` holds `aa` once), and the counts of
several needles are summed, so a place two needles both match counts twice. A path name is counted as well as
the content of the file it names.

WHAT IT CANNOT SEE, said rather than discovered. Content is decoded as UTF-8 (a byte that is not UTF-8 is kept
and matches nothing), so a needle written in another encoding - UTF-16, Latin-1 with a non-ASCII letter - or in
another Unicode normal form (NFD, a letter followed by its combining accent) is not found in a file that WAS
read. A path that is not UTF-8 is read and scanned the same way: it is opened under its own bytes, so it is never
"unreadable" for its name. These are limits of a text match, not refusals.

THE VERDICT IS AN EQUALITY, NOT A BOUND. `ceiling` (default 0) is the number of occurrences still tolerated
while a cleanup runs in phases. Above it is red, naming the files and paths with the most. BELOW it is red too,
saying "lower the ceiling to N": a ceiling nobody lowers stops guarding the ground the cleanup already won, and
the next occurrence would be green. Exactly at it is green.

NOTHING IS EVER COUNTED AS 0 THAT WAS NOT READ (CLAUDE.md, the recurring defect). A tracked file that cannot be
read - gone from the work tree, unreadable, a directory where a file was - is red, naming it, whatever the count
says; so is a `git ls-files` that fails, a root under which git tracks nothing, and exclusions that leave
nothing to scan. An `exclude:` entry that matches no tracked path is red as well: it exempts nothing, and like a
ceiling nobody lowers it would go on looking like a decision.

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
from simplon.manifest import context
from simplon.tasks import gitops

COORDINATE = "test:forbidden-words"

#: How many files a verdict names, the ones with the most occurrences first.
TOP = 10

_GITLINK = "160000"
_ESCAPES = {"a": "\a", "b": "\b", "t": "\t", "n": "\n", "v": "\v", "f": "\f", "r": "\r", '"': '"', "\\": "\\"}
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


def _covering(path: str, excluded: Mapping[str, str]) -> list[str]:
    """Every `exclude:` entry that covers `path` - all of them, so an entry inside another is not "unused"."""
    return [entry for entry in excluded if path == entry or path.startswith(entry + "/")]


def _unquoted(text: str) -> str:
    """A path as `git ls-files` prints it with `core.quotePath` on: plain, or in double quotes with C escapes and
    every byte outside ASCII as `\\ooo`. Back to its bytes, then to a str with `surrogateescape`, which is how
    Python names a file whose name is not UTF-8 - so the path opens under its own bytes."""
    if not (len(text) >= 2 and text[0] == text[-1] == '"'):
        return text
    raw, body, i = bytearray(), text[1:-1], 0
    while i < len(body):
        char = body[i]
        if char != "\\":
            raw += char.encode("utf-8")
            i += 1
        elif body[i + 1:i + 4].isdigit() and len(body[i + 1:i + 4]) == 3:
            raw.append(int(body[i + 1:i + 4], 8))
            i += 4
        else:
            raw += _ESCAPES.get(body[i + 1], body[i + 1]).encode("utf-8")
            i += 2
    return raw.decode("utf-8", "surrogateescape")


def _tracked(root: Path) -> list[tuple[str, str]] | None:
    """(mode, path) of every tracked entry, or None after saying why git could not list them."""
    # Not `-z`: gitops.git decodes output with `errors="replace"`, which would turn a path that is not UTF-8 into
    # U+FFFD and then into a file that cannot be opened. Quoted, every such byte arrives as ASCII `\ooo`.
    result = gitops.git(root, "-c", "core.quotePath=true", "ls-files", "--stage")
    if not result.ok:
        log.error(f"{COORDINATE}: `git ls-files` failed in {root}, so nothing was scanned and there is no count "
                  f"(rc {result.rc}): {(result.err or '').strip()}")
        return None
    entries: dict[str, str] = {}
    for record in result.out.split("\n"):
        if not record:
            continue
        meta, _, path = record.partition("\t")
        entries[_unquoted(path)] = meta.split(" ", 1)[0]     # an unmerged path is listed once per stage; one is enough
    if not entries:
        log.error(f"{COORDINATE}: git tracks no file under {root}, so nothing was scanned and 0 would not be a "
                  f"count; run it in the product's checkout")
        return None
    return [(mode, path) for path, mode in entries.items()]


def _count(patterns: Sequence[re.Pattern[str]], text: str) -> int:
    """Non-overlapping matches of each needle, summed over the needles."""
    return sum(len(pattern.findall(text)) for pattern in patterns)


def _shown(path: str, patterns: Sequence[re.Pattern[str]]) -> str:
    """`path` as it may be printed: every match masked, and a byte that is not UTF-8 shown as U+FFFD."""
    for pattern in patterns:
        path = pattern.sub(lambda match: "*" * len(match.group()), path)
    return path.encode("utf-8", "surrogateescape").decode("utf-8", "replace")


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
        covering = _covering(path, excluded)
        if covering:
            used.update(covering)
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
            unreadable.append(f"{_shown(path, patterns)} ({exc.strerror or exc})")
            continue
        if hits:
            found[path] = hits

    total = sum(found.values())
    log.info(f"{COORDINATE}: {scanned} tracked paths scanned for {len(patterns)} needle(s), case-insensitive; "
             f"{len(tracked) - scanned} excluded by {len(excluded)} `exclude:` entr{'y' if len(excluded) == 1 else 'ies'}"
             + (f"; {submodules} submodule(s) scanned by path name only" if submodules else ""))
    for path, hits in sorted(found.items(), key=lambda item: (-item[1], item[0]))[:TOP]:
        log.info(f"  {hits:>7}  {_shown(path, patterns)}")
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
        log.error(f"{COORDINATE}: `exclude:` names {', '.join(_shown(e, patterns) for e in unused)}, which no "
                  f"tracked path is under; an exemption for nothing still reads as a decision - remove the entry")
    if not scanned:
        red = True
        log.error(f"{COORDINATE}: the `exclude:` entries cover all {len(tracked)} tracked paths, so nothing was "
                  f"scanned and 0 would not be a count; narrow the exclusions")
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
