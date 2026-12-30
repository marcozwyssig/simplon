"""`test:denylist` - no tracked file, and no tracked path, names a word the product has ruled out (si#1211).

WHY THIS IS THE KERNEL'S. A maintainer can rule that no shipped artefact of ANY product may name a word (a
vendor, in the case that raised it, firn#1599). A rule for every product is a mechanism that needs no product
knowledge: which word, how many occurrences are still tolerated and which paths are exempt are the product's
DATA, and arrive through `with:`. A product pytest per repository would be the second copy of one check.

WHAT IS SCANNED without an `artifact` (Marco, 2026-12-15): what `git ls-files` lists - every tracked path NAME
and every tracked file's CONTENT as it is in the work tree. A symlink is scanned as the target `os.readlink`
reads from the work tree (never followed); a submodule (a gitlink) by its path name only, and the run says how
many it did not enter - its files are another repository's tracked files.

WITH AN `artifact` (si#1296), bound by `consumes:`, the entry of `artifacts:` it names, and no tracked file: every layer of
an image on this machine with its labels and environment, or the file or directory at the entry's `path:`, with every
archive in it opened (`artifactscan`). One task per artifact, so the check stands after the build that makes it. What
cannot be opened is red and never 0. Such a test looks at a finished package, so its level is `component`, where the one
over the tracked files is `unit` (the port's `level` in the model). An `allow` pattern gets the text around a match and
not the whole file.

A NEEDLE NEED NOT BE SPELT. The manifest is itself a tracked file, so a needle written out there would trip the
check it configures. Each needle is a string or a LIST OF PIECES, joined with nothing: `[["ac", "me"]]` looks
for `acme`. Matching is case-insensitive. The run does not print a needle either: it refers to needles by count,
and every path it prints has each match masked with `*`, so the word does not reach a CI log by way of the check
that keeps it out.

AN ALLOW PATTERN PER NEEDLE (Marco, 2026-12-22). A needle may be a mapping `{ needle, allow }`: `allow` is a
regular expression, a string or pieces like the needle (a pattern spells the word too), and an occurrence is
not counted when a match of it covers the occurrence WHOLE. The needle ignores case and the pattern does NOT:
`[A-Z_]` after the word would otherwise match lower case as well, and the plural in a sentence would pass as an
identifier. `(?i:...)` around the word gives it any case. A pattern that allows nothing is green, and the run
says how many occurrences were allowed: it is a rule about word forms, not a pointer to a place, and a pattern
that is too narrow shows as a count above the ceiling. An allowed match in a printed path is masked all the same.

THE PATTERN RUNS IN A CHILD PROCESS, WITH A LIMIT. A regular expression can backtrack for longer than anybody
waits, `re` takes no time limit, and a run that hangs is neither green nor red. Past `ALLOW_TIMEOUT_S` per
needle the child is killed and the verdict is red, naming the needle by its number.

HOW IT COUNTS. In an artifact a word is looked for in UTF-8 and in UTF-16, which Windows programs hold their texts in. Each needle's matches are counted without overlap (`aaa` holds `aa` once; with an
`allow`, the matches it does not cover are), and the counts of several needles are summed, so a place two needles
both match counts twice. A path name is counted as well as the content of the file it names.

WHAT IT CANNOT SEE, said rather than discovered. Content of a tracked file is decoded as UTF-8 (a byte that is not UTF-8 is kept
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

THE DECLARATION IS A `with:` VALUE, NOT A MANIFEST SECTION. Only this command reads it - the precedent `test:failures`
set for `not_started` (si#1052) - so its refusals are decided on values handed into the body, which is class B
of the refusal census (si#928) and printed there with the rest of that set.
"""
from __future__ import annotations

import json
import os
import re
import sys
import unicodedata
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import NamedTuple

from simplon.kernel import log
from simplon.kernel.run import run
from simplon.adapters import docker
from simplon.manifest import artifactsection, context
from simplon.model import artifactschema
from simplon.tasks import artifactscan, gitops, image

COORDINATE = "test:denylist"

#: How many files a verdict names, the ones with the most occurrences first.
TOP = 10

#: How long one needle's allow pattern may take over every tracked text that holds the needle, in seconds.
#: Generous: firn's pattern needed well under a second for its whole tree (measured 2026-12-22).
ALLOW_TIMEOUT_S = 60.0

#: The most `limits: { depth: }` may say: each level is several calls deep in Python, which stops at 1000.
DEEPEST = 50

_GITLINK = "160000"
_ESCAPES = {"a": "\a", "b": "\b", "t": "\t", "n": "\n", "v": "\v", "f": "\f", "r": "\r", '"': '"', "\\": "\\"}
_SYMLINK = "120000"

_FORM = ("`with: { needles: [[\"ac\", \"me\"]], ceiling: 0, exclude: [{ path: vendor/, reason: \"...\" }] }` - "
         "each needle a string or a list of pieces joined with nothing, or `{ needle, allow }` with `allow` a "
         "regular expression in the same form")


class Needle(NamedTuple):
    """What is looked for, in any case, and the occurrences of it that do not count (case-sensitive), if any."""
    word: re.Pattern[str]
    allow: re.Pattern[str] | None
    spelt: str = ""      # the word itself, for a search in bytes


def _joined(value: object, what: str, when_empty: str) -> str:
    """A string, or a list of string pieces joined with nothing; `what` names it in a refusal, never its text."""
    pieces = [value] if isinstance(value, str) else value
    if (isinstance(pieces, (str, bytes)) or not isinstance(pieces, Sequence) or not pieces
            or not all(isinstance(piece, str) for piece in pieces)):
        raise context.TaskRefused(f"{COORDINATE}: {what} is neither a string nor a list of string pieces; "
                                  f"write {_FORM}")
    joined = "".join(pieces)
    if not joined:
        raise context.TaskRefused(f"{COORDINATE}: {what} is empty, {when_empty}; write {_FORM}")
    return joined


def _needles(needles: Sequence[object] | None) -> list[Needle]:
    """Each declared needle with its allow pattern; a declaration that names none is refused. No refusal quotes
    a needle or a pattern: both spell the word."""
    if isinstance(needles, (str, bytes)) or not isinstance(needles, Sequence) or not needles:
        raise context.TaskRefused(f"{COORDINATE}: no `needles` were named, so there is nothing to look for; "
                                  f"write {_FORM}")
    out = []
    for number, needle in enumerate(needles, 1):
        entry = needle if isinstance(needle, Mapping) else {"needle": needle}
        if set(entry) - {"needle", "allow"}:
            raise context.TaskRefused(f"{COORDINATE}: needle {number} is a mapping with a key other than `needle` "
                                      f"and `allow`, which nothing reads; write {_FORM}")
        spelt = _joined(entry.get("needle"), f"needle {number}", "and an empty needle is found everywhere")
        word = re.compile(re.escape(spelt), re.IGNORECASE)
        if "allow" not in entry:
            out.append(Needle(word, None, spelt))
            continue
        allowing = entry.get("allow")
        pattern = _joined(allowing, f"the `allow` of needle {number}",
                          "which allows nothing; leave `allow` out if that is meant")
        try:
            allow = re.compile(pattern)
        except (re.error, OverflowError, RecursionError) as exc:
            # The position alone: `re`'s own words can quote the pattern, and with it any needle.
            position = getattr(exc, "pos", None)
            raise context.TaskRefused(f"{COORDINATE}: the `allow` of needle {number} is not a regular expression "
                                      f"Python can read"
                                      + ("" if position is None else f" (position {position} of the joined pattern)")
                                      ) from None
        out.append(Needle(word, allow, spelt))
    return out


def _ceiling(ceiling: object) -> int:
    if isinstance(ceiling, bool) or not isinstance(ceiling, int) or ceiling < 0:
        raise context.TaskRefused(f"{COORDINATE}: `ceiling` is {ceiling!r}; it is the number of occurrences still "
                                  f"tolerated, a whole number of 0 or more")
    return ceiling


def _excluded(exclude: Sequence[object] | None) -> dict[str, str]:
    """`exclude:` as path -> reason. A path is a tracked file or a directory (trailing `/` optional). A refusal
    names an entry by its number: the path may hold the word."""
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
            raise context.TaskRefused(f"{COORDINATE}: exclude entry {number} gives no `reason`; an "
                                      f"exemption nobody explained cannot be reviewed, so each one says why")
        if path.startswith("/") or ".." in Path(path).parts:
            raise context.TaskRefused(f"{COORDINATE}: exclude entry {number} names a `path` that is not relative "
                                      f"to the product root")
        out[path.rstrip("/")] = reason
    return out


def _limits(limits: object) -> artifactscan.Limits:
    """`limits:` over the defaults. One that reads nothing in is refused, since a limit nobody reads limits nothing."""
    known = artifactscan.Limits._fields
    if limits is None:
        return artifactscan.Limits()
    if not isinstance(limits, Mapping) or set(limits) - set(known):
        raise context.TaskRefused(f"{COORDINATE}: `limits` takes {', '.join(f'`{key}`' for key in known)} and nothing else, as in "
                                  f"`limits: {{ gigabytes: 100 }}`")
    for key, value in limits.items():
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            raise context.TaskRefused(f"{COORDINATE}: `limits: {{ {key}: ... }}` is {value!r}; it is a whole number of 1 or more")
    if limits.get("depth", 1) > DEEPEST:
        raise context.TaskRefused(f"{COORDINATE}: `limits: {{ depth: {limits['depth']} }}` is more than {DEEPEST}, which is as deep as this reader goes")
    return artifactscan.Limits(**limits)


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


def _tracked(root: Path, patterns: Sequence[re.Pattern[str]]) -> list[tuple[str, str]] | None:
    """(mode, path) of every tracked entry, or None after saying why git could not list them."""
    # Not `-z`: gitops.git decodes output with `errors="replace"`, which would turn a path that is not UTF-8 into
    # U+FFFD and then into a file that cannot be opened. Quoted, every such byte arrives as ASCII `\ooo`.
    result = gitops.git(root, "-c", "core.quotePath=true", "ls-files", "--stage")
    if not result.ok:
        log.error(f"{COORDINATE}: `git ls-files` failed in {_shown(str(root), patterns)}, so nothing was scanned and there is no count "
                  f"(rc {result.rc}): {_shown((result.err or '').strip(), patterns)}")
        return None
    entries: dict[str, str] = {}
    for record in result.out.split("\n"):
        if not record:
            continue
        meta, _, path = record.partition("\t")
        entries[_unquoted(path)] = meta.split(" ", 1)[0]     # an unmerged path is listed once per stage; one is enough
    if not entries:
        log.error(f"{COORDINATE}: git tracks no file under {_shown(str(root), patterns)}, so nothing was scanned and 0 would not be a "
                  f"count; run it in the product's checkout")
        return None
    return [(mode, path) for path, mode in entries.items()]


def _count(patterns: Sequence[re.Pattern[str]], text: str) -> int:
    """Non-overlapping matches of each needle, summed over the needles."""
    return sum(len(pattern.findall(text)) for pattern in patterns)


def _shown(path: str, patterns: Sequence[re.Pattern[str]]) -> str:
    """`path` as it may be printed: every match masked, a byte that is not UTF-8 shown as U+FFFD, and a character that
    steers a terminal, ends a line or turns the reading direction as its escape. An archive's names are anybody's: one with a
    line end in it could write a line of its own into a log, and GitHub obeys a line that begins with `::`."""
    for pattern in patterns:
        path = pattern.sub(lambda match: "*" * len(match.group()), path)
    shown = path.encode("utf-8", "surrogateescape").decode("utf-8", "replace")
    return "".join(char.encode("unicode_escape").decode() if unicodedata.category(char) in ("Cc", "Cf", "Zl", "Zp") else char
                   for char in shown)


def _split(word: re.Pattern[str], allow: re.Pattern[str], text: str) -> tuple[int, int]:
    """(counted, allowed): the matches of `word` in `text` outside and inside a match of `allow`, each counted
    without overlap. Every match is looked at, overlapping ones too: in `Xananana` the pattern `[A-Z]anana` covers
    the first `anana` and not the one that shares its last letters, which would otherwise be found by nobody."""
    counts, ends = [0, 0], [0, 0]
    hit, match = word.search(text), allow.search(text)
    while hit:
        # Hits only move right, so a match that ends short of this one covers no later one either. The next
        # search starts one character on, not at the match's end: two allowed forms may share a character.
        while match and match.start() <= hit.start() and match.end() < hit.end():
            match = allow.search(text, match.start() + 1)
        inside = bool(match and match.start() <= hit.start())
        if hit.start() >= ends[inside]:
            counts[inside] += 1
            ends[inside] = hit.end()
        hit = word.search(text, hit.start() + 1)
    return counts[0], counts[1]


def _covered(allow: re.Pattern[str], text: str, at: int, length: int) -> tuple[int, int]:
    """(counted, allowed) of the ONE match at `at`: (0, 1) where a match of `allow` covers it whole."""
    match = allow.search(text)
    while match and match.start() <= at:
        if match.end() >= at + length:
            return 0, 1
        match = allow.search(text, match.start() + 1)
    return 1, 0


def _answer() -> None:
    """The child's side of `_decided`: the question as JSON on stdin, a [counted, allowed] per text on stdout."""
    asked = json.load(sys.stdin)
    word, allow = re.compile(asked["word"], re.IGNORECASE), re.compile(asked["allow"])
    if "at" in asked:
        json.dump([_covered(allow, text, *at) for text, at in zip(asked["texts"], asked["at"])], sys.stdout)
        return
    json.dump([_split(word, allow, text) for text in asked["texts"]], sys.stdout)


def _parsed(answer: str, texts: int) -> list[tuple[int, int]] | None:
    """The child's answer, or None when it is not one (counted, allowed) pair for each of `texts`."""
    try:
        pairs = json.loads(answer)
    except ValueError:
        return None
    if not isinstance(pairs, list) or len(pairs) != texts:
        return None
    if not all(isinstance(pair, list) and len(pair) == 2 and all(type(n) is int for n in pair) for pair in pairs):
        return None
    return [(counted, allowed) for counted, allowed in pairs]


def _decided(number: int, needle: Needle, texts: Sequence[str], patterns: Sequence[re.Pattern[str]],
             at: Sequence[tuple[int, int]] | None = None) -> list[tuple[int, int]] | None:
    """(counted, allowed) for each text under the needle's allow pattern, or None after saying why there is no
    answer. With `at`, (place, length) for each text, it is about the one match there. `patterns` is every needle, to mask what the child says."""
    if needle.allow is None or not texts:
        return []
    # -P: the product's checkout is the working directory, and a `json.py` in it is not the one meant.
    result = run([sys.executable, "-P", "-c", "from simplon.tasks import denylist; denylist._answer()"],
                 input_text=json.dumps({"word": needle.word.pattern, "allow": needle.allow.pattern, "texts": texts,
                                         **({} if at is None else {"at": at})}),
                 timeout=ALLOW_TIMEOUT_S, terminal=False)
    if result.timed_out:
        log.error(f"{COORDINATE}: the `allow` of needle {number} did not finish within {ALLOW_TIMEOUT_S:g} s, so "
                  f"there is no count; a repetition inside a repetition is the usual cause - write a narrower pattern")
        return None
    if not result.ok:
        log.error(f"{COORDINATE}: the `allow` of needle {number} could not be applied, so there is no count "
                  f"(rc {result.rc}): {_shown(result.err.strip(), patterns)}")
        return None
    pairs = _parsed(result.out, len(texts))
    if pairs is None:
        log.error(f"{COORDINATE}: the `allow` of needle {number} gave no answer that is a count per text, so there "
                  f"is no count; this is a kernel defect, report it with the manifest's `needles`")
    return pairs


class Subject(NamedTuple):
    """What was read, in the words of the verdict."""

    counts: dict[str, int]       # what is printed of a place -> how often
    allowed: int
    used: set[str]               # the `exclude:` entries that covered something
    unread: list[str]
    read: int                    # how many files or paths, 0 for nothing at all
    said: str                    # the line about it
    where: str                   # "tracked file(s) and path(s)"
    undecided: bool
    left_out: int                # by `exclude:`


def _in_checkout(declared: Sequence[Needle], excluded: Mapping[str, str], root: Path,
                 patterns: Sequence[re.Pattern[str]]) -> Subject | None:
    """What git tracks, or None after saying why it could not be listed."""
    plain = [needle.word for needle in declared if needle.allow is None]
    tracked = _tracked(root, patterns)
    if tracked is None:
        return None

    found: dict[str, int] = {}
    unreadable: list[str] = []
    used: set[str] = set()
    submodules = scanned = 0
    asked: list[list[tuple[str, str]]] = [[] for _ in declared]      # per needle: (path, text) its `allow` decides
    for mode, path in tracked:
        covering = _covering(path, excluded)
        if covering:
            used.update(covering)
            continue
        scanned += 1
        texts = [path]
        try:
            if mode == _GITLINK:
                submodules += 1
            elif mode == _SYMLINK:
                texts.append(os.readlink(root / path))
            else:
                texts.append((root / path).read_bytes().decode("utf-8", "surrogateescape"))
        except OSError as exc:
            unreadable.append(f"{_shown(path, patterns)} ({exc.strerror or exc})")
            continue
        found[path] = sum(_count(plain, text) for text in texts)
        for needle, pending in zip(declared, asked):
            if needle.allow:
                pending += [(path, text) for text in texts if needle.word.search(text)]

    undecided, allowed = False, 0
    for number, (needle, pending) in enumerate(zip(declared, asked), 1):
        pairs = _decided(number, needle, [text for _, text in pending], patterns)
        if pairs is None:
            undecided = True
            continue
        for (path, _), (counted, covered) in zip(pending, pairs):
            found[path] += counted
            allowed += covered
    found = {path: hits for path, hits in found.items() if hits}

    said = (f"{scanned} tracked paths scanned for {len(patterns)} needle(s), case-insensitive; "
            f"{len(tracked) - scanned} excluded by {len(excluded)} `exclude:` entr{'y' if len(excluded) == 1 else 'ies'}"
            + (f"; {submodules} submodule(s) scanned by path name only" if submodules else ""))
    return Subject(found, allowed, used, unreadable, scanned, said, "tracked file(s) and path(s)", undecided, len(tracked) - scanned)


def _artifact(document: Mapping[str, object], name: str, root: Path) -> tuple[str, Path | None]:
    """(kind, path) of the entry `name`; an image has no path."""
    source = str(context.current().manifest_path)
    section = document.get("artifacts")
    if not isinstance(section, Mapping) or name not in section:
        raise ValueError(f"{source}: {COORDINATE} is to read the artifact '{name}', and `artifacts:` declares none of that name")
    entry = artifactsection.entry(section, name, artifactschema.ArtifactEntry, source, COORDINATE, param="artifact")
    kind = type(entry).KIND
    if artifactsection.is_a(kind, "image"):
        return kind, None
    path = getattr(entry, "path", None)
    if not path:
        raise context.TaskRefused(f"{COORDINATE}: the artifact '{name}' is a `{kind}` without a `path:`, so there is nothing on this "
                                  f"machine to read. The check reads an image, and any artifact with a `path:`")
    return kind, root / str(path)


def _references(name: str) -> list[str]:
    """What the image `name` is called on this machine, once for each platform it is built for, as `test:image` finds it."""
    cfg, root = image._declared_for(name, "test:image")
    ref = image.reference(cfg, image.resolve_tag(cfg, "", image.build_arguments(cfg, root, "").get(image.VERSION_ARG, "")))
    return [image.platform_reference(ref, each) for each in cfg.platforms] or [ref]


def _in_artifact(name: str, declared: Sequence[Needle], excluded: Mapping[str, str], root: Path,
                 patterns: Sequence[re.Pattern[str]], limits: artifactscan.Limits) -> Subject | None:
    """What the artifact `name` holds, or None after saying why it could not be read at all."""
    kind, path = _artifact(context.current().manifest_data(), name, root)
    references = [] if path else _references(name)
    used: set[str] = set()
    left_out = 0

    def skips(inside: str) -> bool:
        nonlocal left_out
        covering = _covering(inside, excluded)
        used.update(covering)
        left_out += bool(covering)
        return bool(covering)
    scanner = artifactscan.Scanner([needle.spelt for needle in declared], skips, limits)
    scan = scanner.scan

    def ended(limit: artifactscan.PastALimit) -> None:
        log.error(f"{COORDINATE}: the {kind} '{name}' was not read to its end, so there is no count: {limit}")
    if path is not None:
        if not path.exists():
            log.error(f"{COORDINATE}: there is no {kind} '{name}' at {_shown(str(path), patterns)}, so nothing was read; build it first")
            return None
        try:
            scanner.file(path, "")
        except artifactscan.PastALimit as limit:
            ended(limit)
            return None
    else:
        docker.ensure_docker()
        absent = [each for each in references if not image.present_locally(each)]
        if absent:
            log.error(f"{COORDINATE}: {_shown(', '.join(absent), patterns)} is not on this machine, so nothing was read; build the image first")
            return None
        for each in references:
            try:
                with artifactscan.saved(each) as stream:
                    scanner.image(stream)
            except artifactscan.PastALimit as limit:
                ended(limit)
                return None
            except artifactscan.SaveFailed as failed:
                log.error(f"{COORDINATE}: {_shown(f'{each} could not be read, so there is no count: {failed}', patterns)}")
                return None

    counts: dict[str, int] = {}
    undecided, allowed = False, 0
    for number, needle in enumerate(declared):
        hits = [hit for hit in scan.hits if hit.needle == number]
        if needle.allow is not None and hits:
            pairs = _decided(number + 1, needle, [hit.text for hit in hits], patterns, [(hit.at, hit.length) for hit in hits])
            if pairs is None:
                undecided = True
                continue
            allowed += sum(1 for _ in artifactscan.counted(hit for hit, (_, covered) in zip(hits, pairs) if covered))
            hits = [hit for hit, (counting, _) in zip(hits, pairs) if counting]
        for hit in artifactscan.counted(hits):
            place = f"layer {hit.layer}  {hit.path}" if hit.layer else hit.path
            counts[place] = counts.get(place, 0) + 1
    said = (f"{kind} '{name}': {scan.files} file(s)" + (f" in {len(scan.layers)} layer(s)" if references else "")
            + f" read, {scan.opened} archive(s) opened")
    return Subject(counts, allowed, used, [f"{_shown(where, patterns)} ({why})" for where, why in scan.unread],
                   scan.files + len(scan.unread), said, f"place(s) of the {kind} '{name}'", undecided, left_out)


def check(needles: Sequence[object] | None = None, ceiling: int = 0, exclude: Sequence[object] | None = None, artifact: str = "",
          limits: Mapping[str, object] | None = None) -> int:
    """Fail unless the tracked files and paths name the forbidden words exactly `ceiling` times; with `artifact`, what that
    entry of `artifacts:` holds, read as far as `limits` allow.

    The two lists default to None, not `()`: an unpinned parameter becomes a command-line option typed from its
    default, and a `()` default reached the body as the string '()' (measured on this repository)."""
    declared = _needles(needles)
    patterns = [needle.word for needle in declared]
    plain = [needle.word for needle in declared if needle.allow is None]
    limit = _ceiling(ceiling)
    excluded = _excluded(exclude)
    root = context.current().root
    reach = _limits(limits)
    if limits is not None and not artifact:
        raise context.TaskRefused(f"{COORDINATE}: `limits` is about what an artifact unpacks to, and this task consumes none; leave it out")
    read = _in_artifact(artifact, declared, excluded, root, patterns, reach) if artifact else _in_checkout(declared, excluded, root, patterns)
    if read is None:
        return 1

    found, total = read.counts, sum(read.counts.values())
    log.info(f"{COORDINATE}: {_shown(read.said, patterns)}"
             + (f"; {read.allowed} occurrence(s) allowed by an `allow` pattern" if len(plain) < len(declared) and not read.undecided else ""))
    # A run with an undecided needle has no count, so it lists none: these would leave that needle out.
    for path, hits in [] if read.undecided else sorted(found.items(), key=lambda item: (-item[1], item[0]))[:TOP]:
        log.info(f"  {hits:>7}  {_shown(path, patterns)}")
    if len(found) > TOP and not read.undecided:
        log.info(f"  ... and {len(found) - TOP} more file(s) with {sum(sorted(found.values())[:-TOP])} occurrence(s)")

    red = read.undecided
    if read.unread:
        red = True
        log.error(f"{COORDINATE}: {len(read.unread)} {'file(s) of the artifact' if artifact else 'tracked file(s)'} could not be read, so there is no count: "
                  + "; ".join(read.unread[:TOP]) + (f"; and {len(read.unread) - TOP} more" if len(read.unread) > TOP else "")
                  + ("" if not artifact else ". Check what is in them before they are packed, and name them under `exclude:` with that reason"))
    unused = sorted(set(excluded) - read.used)
    if unused:
        red = True
        log.error(f"{COORDINATE}: `exclude:` names {', '.join(_shown(e, patterns) for e in unused)}, which no "
                  f"{'path in the artifact' if artifact else 'tracked path'} is under; an exemption for nothing still reads as a decision - remove the entry")
    if not read.read:
        red = True
        log.error(f"{COORDINATE}: " + (f"the `exclude:` entries cover all {read.left_out} {'paths in it' if artifact else 'tracked paths'}" if excluded else "there is no file in it") + ", so nothing was "
                  f"scanned and 0 would not be a count" + ("; narrow the exclusions" if excluded else ""))
    if red:
        return 1
    if total > limit:
        log.error(f"{COORDINATE}: {total} occurrence(s) of the forbidden words in {len(found)} {_shown(read.where, patterns)}, "
                  f"above the ceiling of {limit}; the files with the most are listed above")
        return 1
    if total < limit:
        log.error(f"{COORDINATE}: {total} occurrence(s), below the ceiling of {limit}: lower the ceiling to {total}, "
                  f"so the ground the cleanup won stays won")
        return 1
    log.ok(f"{COORDINATE}: {total} occurrence(s) of the forbidden words, exactly the ceiling of {limit}")
    return 0
