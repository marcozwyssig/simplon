"""`test:release-notes` and `release:notes` - a product's releases page against the tags and merges its repository carries, and the notes generated from the same walk.

WHY THIS IS THE KERNEL'S (si#89). The rule was written here, as `tests/test_releases_page.py`, and it
worked: it caught v0.7.1 going out with notes that described ONE of the seven merges the tag carried,
and it caught a section that described a pull request instead of a release. But a test in a product's
own `tests/` guards that product and nothing else, so netctl, cleon and agile-cockpit can tag, publish
and never write a word, and nothing says anything. That is the exact case netctl#1280 generalises: an
`impl:` belongs in the platform as soon as it needs no product knowledge.

And this needs none. Which versions EXIST is `git tag`; which ones the page DOCUMENTS is its headings;
which tickets landed between two tags is `git log`; and the verdicts over those three are the same
in every repository. What is a product's own is DATA, and there are exactly three values of it - which
page holds the notes, from which release there has to be a section at all, and from which release a
section has to name every ticket in its range. All three arrive through the manifest's `releases:`
section and none of them is imported.

WHY A GATE AND NOT A RELEASE STEP. Folding this into `release:tag` was the live alternative, and it
would sit exactly where the damage is: one command, no bypass. It is rejected because the notes are
written BEFORE the tag - the tag points at a tree that already carries them (si#3) - so a guard that
only speaks when `release tag` is typed speaks after every cheap chance to fix it has passed. It would
also have caught neither of the two cases that prompted this work, both of which were pull requests days
away from a tag. The prepared release's range already ends at `HEAD`, so the same question is answerable
on every push, and being answerable continuously is what makes this a gate rather than a ceremony.

WHAT IS AND IS NOT CHECKED, and the line between them is the point. The PROSE of a release note cannot
be derived - it says what a change MEANT, which no tool knows - so nothing here reads a word of it. What
IS derivable is completeness: the merges between one tag and the next are a fact, and whether a section
mentions each of their numbers is a string search. That is the whole claim - a number appears - and it is
deliberately the weakest claim that would have caught the failure this exists for.

THE RANGE IS `<last tag>..HEAD` OF THE STATE BEING CHECKED, AND THAT IS SAID OUT LOUD. This guard fired
twice in one evening, both times correctly and both times as a surprise, because which state `HEAD` is
depends on the event: a `pull_request` run checks out `refs/pull/N/merge`, the branch merged with the
base, so a branch whose own tip is green goes red the moment the base moves; a `push` to the default
branch has the merge that just landed as `HEAD`, so a pull request's own ticket is in range from the
second it merges. Neither fact was hidden - neither was ever stated either. So every run of this gate
names what `HEAD` resolved to before it names anything else.

GENERATING IS THE SAME WALK (si#344 C.3, decision 16). `release:notes` writes, for the tag being cut, one
line per merge since the previous `vX.Y.Z` tag with the tickets it names, through `merges_in`, `commits_in` and
`tickets_of` - the functions the guard reads with. It does not grow a second walk, and the hand-written
page stays: generated notes name every ticket in their range by construction, which is what the guard
enforces on prose, but they do not say what a change MEANT.

OR THE PAGE ITSELF (si#1137). `release:notes` with `source: page` writes the tag's own `## X.Y.Z` section of
the page `releases:` declares, read through `declared` and `sections` - the reader and the split the gate
uses, so the notes and the gate agree on what a section is. It is also the check the gate cannot be: the
gate rules on a version only once its tag exists, and a release chain that builds and pushes before
`release:tag` has published by then. Placed before the build, this leaf refuses an undocumented version
first, naming the page and the heading it looked for.

THE REFUSALS HERE ARE RUN-TIME, and that is a deliberate placement rather than an accident. The
`releases:` section is read inside the body, the shape `tasks.artifact` reads `artifacts:` with, so no
load-time refusal is added and the kernel's refusal census keeps its counts. A product meets these
messages only by asking for the gate.

GIT GOES THROUGH `gitops.git(root, ...)` WITH THE ROOT NAMED (#670 item 13), never through `gitops`'
module-global `ROOT`, which is state this module has no use for: every function below takes the root it
reads, so two repositories can be asked about in one process - which is exactly what this module's own
tests do. What a failure means here (it raises) stays here, in `_git`.
"""
from __future__ import annotations

import os
import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from simplon.model import artifactschema
from simplon.manifest import artifactsection, context
from simplon.kernel import log
from simplon.tasks import gitops
from simplon.tasks import release
from simplon.tasks import surfacediff

#: The manifest section this command reads. Three values, and a product that declares none of them does not
#: place the command - which is the right outcome, and why this coordinate is offered and not placed.
SECTION = "releases"

#: The section `release:notes` WRITES into: the artifact whose `path:` the notes go to, same section as every
#: other publishing command reads (`tasks.nuget.SECTION`).
ARTIFACTS = "artifacts"
ENTRY = artifactschema.Release_notesEntry


#: A `## X.Y.Z` heading, which is what gives a version a section.
#:
#: THE LIMIT, recorded rather than implied: this is a line match, not a Markdown parse, so a line that
#: says exactly `## 0.4.0` inside a fenced code block or a blockquote counts as a section. A page
#: documenting its own heading convention by example would therefore invent a release. No page reached by
#: this kernel does that today; a product whose notes show the convention should indent the example or
#: write the number differently.
_HEADING = re.compile(r"^## (\d+\.\d+\.\d+)\s*$", re.MULTILINE)

#: The three spellings a merge subject names a ticket in, and it is MEASURED which source is complete
#: rather than chosen. Over `v0.4.0..v0.5.0` in the kernel's own repository - fourteen merges, the
#: population any candidate source has to produce whole:
#:
#:   | source                          | numbers | verdict                                        |
#:   | merge SUBJECTS, both spellings  |      14 | exactly the fourteen                           |
#:   | merge subjects, `#N` only       |      14 | but leaves one merge naming nothing            |
#:   | merge subjects AND bodies       |      19 | adds five tickets from EARLIER releases         |
#:   | every commit, subject and body  |      27 | adds eight more, and a foreign project's issue |
#:
#: The third row is why bodies are not read. A merge body argues, and arguing cites tickets from earlier
#: releases - demanding those in this section would make the rule overbroad in the direction hardest to
#: notice, because it would fail against notes that are correct.
#:
#: THE LIMIT IS RECORDED RATHER THAN IMPLIED. A subject is what the rule can read, so a ticket closed
#: inside another ticket's merge is invisible to it. That is a floor on what the notes must say, not a
#: claim that it is the ceiling.
#:
#: WHAT STANDS BEFORE THE `#` DECIDES WHOSE TICKET IT IS (si#1352): `netctl#12` and `owner/repo#12` are another
#: repository's. The first group takes that word, `_references` judges it.
_TICKET = re.compile(r"([\w./-]*)#(\d+)\b")

#: A house prefix, `si#N` here and `ac#N` in agile-cockpit: two letters and nothing else. A RULE BY LENGTH,
#: because no product declares its prefix, so there is no value to compare with. What it costs, both ways: a
#: product whose own prefix is longer has it read as another repository's and writes `#N` or its own name,
#: `<product>#N`, which always count; and `si#N` in another product's text is still read as that product's ticket.
_PREFIX = re.compile(r"[A-Za-z]{2}")
_BRANCH = re.compile(r"\bsi(\d+)-")

#: The two spellings of the kernel's own house, `si#N` and a `si<N>-` branch (si#1138). A missing number is
#: asked for in the spelling the range itself used: a product whose subjects say `#199` is asked for `#199`,
#: and `si#199` would name simplon's issue 199 in its notes. Nothing here knows which product it is.
_HOUSE = re.compile(r"\bsi#(\d+)\b|\bsi(\d+)-")

#: The subject GitHub composes when a pull request is merged from its web interface (si#103). The number
#: in it is the PULL REQUEST's, which is a statement about the vorgang and not about the work - and when
#: the notes PR is merged that way it names ITSELF, which no notes could have anticipated. So this
#: subject is not read for tickets; the commits it brought in are read instead.
_GITHUB_PR_MERGE = re.compile(r"Merge pull request #\d+ from \S+")

#: The subject GitHub gives a squash-merged pull request (si#1374): the title, then the pull request's number in
#: brackets as the last thing. Only the LAST one is it: in `foo (#12) (#34)` the 12 is part of the title.
_SQUASH = re.compile(r"(.*)\(#(\d+)\)")

#: The title GitHub gives a pull request that reverts another. What it quotes is the OTHER change's title, so the
#: numbers in it are not this change's: demanding them would be answered by the section's line about that change,
#: and the revert itself would go out undescribed.
_REVERT = re.compile(r'Revert ".*"\s*')

#: The subject GitHub composes for the merge it builds ITSELF - two full hashes and not one word more
#: (si#97). Matched in that EXACT machine format on purpose: a subject a person wrote is a subject a
#: person can put the number into, so a short hash, a branch name, or anything past the second hash is
#: still held to the rule.
_GITHUB_MERGE = re.compile(r"Merge [0-9a-f]{40} into [0-9a-f]{40}")

#: Exactly three parts, not `tuple[int, ...]`. Only `version_of` builds one, and its regex has exactly
#: three groups - but Python compares tuples of different lengths silently rather than refusing, so a
#: future two- or four-part version would MISORDER releases instead of failing. The narrower type is what
#: makes mypy say so.
Version = tuple[int, int, int]


@dataclass(frozen=True)
class Declared:
    """The product's three values, validated. The kernel knows nothing else about its release notes."""

    page: Path
    first: Version
    complete_from: Version


@dataclass(frozen=True)
class Own:
    """What a `name#N` may say before the `#` and still mean this product's ticket (si#1352): the product's name,
    and its repository as the origin URL spells it, `github.com/owner/repo` - "" when there is no origin."""

    product: str
    origin: str = ""

    def named(self, name: str) -> bool:
        """`repo` and `owner/repo` are both ends of the origin's path; GitHub reads them in any case."""
        said = name.casefold()
        return said == self.product.casefold() or f"/{self.origin}".casefold().endswith(f"/{said}")


def version_of(text: str) -> Version | None:
    """`0.4.0` -> `(0, 4, 0)`; anything else -> None (a release candidate, a stray tag, a typo).

    A version as the PAGE spells one: three parts, no `v`. The tag carries the `v` and the heading does
    not, so a product that wrote the tag into the manifest would get a floor matching no section at all -
    which is why `v0.4.0` is refused here rather than helpfully stripped. What a version IS beyond that is
    `release.VERSION`'s, the one rule (si#660): a second regex here read `01.2.3` as `(1, 2, 3)` and spelled
    it back as `v1.2.3`, a tag that does not exist.
    """
    match = release.VERSION.fullmatch("v" + text.strip())
    if match is None:
        return None
    major, minor, patch = match.groups()
    return (int(major), int(minor), int(patch))


def spell(version: Version) -> str:
    """`(0, 4, 0)` -> `0.4.0`, the spelling a heading uses."""
    return ".".join(str(part) for part in version)


def tag_of(version: Version) -> str:
    """`(0, 4, 0)` -> `v0.4.0`, the spelling `git` knows the version by."""
    return "v" + spell(version)


# --- the product's declaration -----------------------------------------------------------------------

def declared(document: Mapping[str, object]) -> Declared | None:
    """The `releases:` section, or None with the reason already said.

    None rather than a raise, because the caller is a gate whose whole output is a return code and a
    sentence: a traceback out of a manifest typo would be the failure declining to say what it knows.
    Handed the DOCUMENT, so the refusal census walks it (si#928).
    """
    ctx = context.current()
    where = ctx.manifest_path.name
    section, blame, _ = context.section(document, SECTION)
    if blame or not section:
        log.error(
            f"{where} has no `{SECTION}:` section, so this gate has nothing to measure. It needs three "
            f"values: `page:` (where the notes live, relative to the product root), `from:` (the first "
            f"release that must have a section at all) and `complete_from:` (the first section that "
            f"must name every ticket merged into its range)")
        return None

    page = str(section.get("page", "") or "").strip()
    if not page:
        log.error(f"{where}'s `{SECTION}:` section declares no `page:` - the kernel cannot guess where "
                  f"a product keeps its release notes, and a default would be one product's layout "
                  f"imposed on every other")
        return None
    resolved = (ctx.root / page).resolve()
    if Path(page).is_absolute() or not resolved.is_relative_to(ctx.root.resolve()):
        log.error(f"{where}'s `{SECTION}: page:` is '{page}', which is outside the product root "
                  f"({ctx.root}). The notes of a product are a file in its own checkout")
        return None

    floors: dict[str, Version] = {}
    for key in ("from", "complete_from"):
        raw = str(section.get(key, "") or "").strip()
        parsed = version_of(raw)
        if parsed is None:
            log.error(
                f"{where}'s `{SECTION}: {key}:` is '{raw}', which is not a version. It is spelled the "
                f"way the page spells a heading - three parts, no `v` and no leading zero, e.g. `0.4.0` - because that "
                f"is what it is compared against")
            return None
        floors[key] = parsed

    if floors["complete_from"] < floors["from"]:
        log.error(
            f"{where} declares `complete_from: {spell(floors['complete_from'])}` below "
            f"`from: {spell(floors['from'])}`, which would mean nothing: a release below `from:` is not "
            f"required to have a section at all, so requiring one to name every ticket is a statement "
            f"about a section the same manifest says may be absent")
        return None

    return Declared(page=resolved, first=floors["from"], complete_from=floors["complete_from"])


# --- the repository ----------------------------------------------------------------------------------

def _git(root: Path, *args: str, must_answer: bool = False) -> str:
    """`git -C <root> ...`, refusing to turn a broken checkout into an empty answer.

    An empty string here would read as "no tags" or "no merges" and make a repository git cannot even
    open come out GREEN, which is this project's recurring defect wearing a release note as a hat. So a
    non-zero rc raises, and the gate turns it into one sentence naming the command that failed.

    `must_answer` IS THE HALF THIS STOPPED ONE STEP SHORT OF (si#274). rc 0 with no output is a third
    state: git succeeded and said nothing. It cannot be refused for every call - `log --merges` over a
    range carrying none legitimately prints nothing, and so does `tag` in a checkout with no tags - so
    the caller says which of its questions has an answer by construction. `<sha>^1..<sha>^2` over a
    two-parent merge is one: the merge exists, so its second parent brought at least one commit, and no
    lines back means the question was not answered rather than answered with a shrug.

    Measured 2026-09-16 on a self-hosted runner: that read came back empty and `tickets_of` fell through
    to its fallback, reporting a merge's ticket as {94} where the author had written si#92 - a green run
    away from a release note about the wrong number.
    """
    result = gitops.git(root, *args)
    if not result.ok:
        raise RuntimeError(f"`git {' '.join(args)}` failed in {root} (rc={result.rc}): "
                           f"{result.err.strip() or 'no output'}")
    if must_answer and not result.answered:
        raise RuntimeError(f"`git {' '.join(args)}` succeeded in {root} and printed nothing, which is "
                           f"neither an answer nor an error. This gate will not read that as an empty "
                           f"answer - see si#274")
    return result.out


def released_versions(root: Path) -> list[Version]:
    """Every `vX.Y.Z` tag in the checkout, oldest first. The tag IS the version (si#3), so this is the
    authority the page is measured against - not a list maintained beside it."""
    found = [version_of(line.strip()[1:]) for line in _git(root, "tag").splitlines()
             if line.strip().startswith("v")]
    return sorted(version for version in found if version is not None)


def versions_here(root: Path) -> list[Version]:
    """Every `vX.Y.Z` tag HEAD's history carries (`git tag --merged HEAD`), oldest first (si#1193)."""
    found = [version_of(line.strip()[1:]) for line in _git(root, "tag", "--merged", "HEAD").splitlines()
             if line.strip().startswith("v")]
    return sorted(version for version in found if version is not None)


def on_an_older_line(released: list[Version], here: list[Version]) -> bool:
    """Whether HEAD sits on an OLDER release line than the newest one (si#1193): some tag belongs to a line above
    the line of the highest tag HEAD carries - `release/v0.64` after v0.65.0 was cut from the default branch. The
    default branch is never one: it carries the newest line's vX.Y.0, and a patch of that line (cut from
    `release/vX.Y`, so not in HEAD's history) is of the same line, not a newer one."""
    if not released or not here:
        return False
    return any(version[:2] > here[-1][:2] for version in released)


def prepared_versions(released: list[Version], ahead: list[Version]) -> list[Version]:
    """The untagged documented versions that are releases being PREPARED, oldest first (si#1193).

    The notes are written before the tag (si#3), so a section may be ahead of every tag: the next one after the
    highest tag. And since si#1170 a patch of an OLDER line is cut from `release/vX.Y` while a newer line exists,
    so its section is ahead of its own line's tags without being ahead of the highest one: the next one in a line
    that already carries a tag, as a patch (Z > 0). One per line; a second untagged version in a line, or one in a
    line no tag opened, is still a promise nobody can install."""
    if not released:
        return []
    found: list[Version] = []
    above = next((version for version in ahead if version > released[-1]), None)
    if above is not None:
        found.append(above)
    lines = {version[:2] for version in released}
    for line in sorted(lines):
        top = max(version for version in released if version[:2] == line)
        patch = next((version for version in ahead if version[:2] == line and version > top), None)
        if patch is not None and patch[2] > 0 and patch < released[-1] and patch not in found:
            found.append(patch)
    return sorted(found)


def line_end(root: Path, released: list[Version], version: Version) -> str | None:
    """Where an untagged `version`'s range ends: `HEAD`, unless `version` is the patch of an older line and HEAD is
    not on that line (the default branch, where the section was carried over before the tag) - then the line's
    branch as this checkout has it from origin, `origin/release/vX.Y`, which is what the patch is cut from
    (si#1170, si#1193). None when that branch is not here, which the gate says rather than measuring the default
    branch's history in its place."""
    if not released or version > released[-1]:
        return "HEAD"
    here = versions_here(root)
    if here and here[-1][:2] == version[:2]:
        return "HEAD"
    branch = f"origin/{release.line_of(tag_of(version))}"
    return branch if gitops.git(root, "rev-parse", "--verify", "--quiet", f"refs/remotes/{branch}^{{commit}}").ok else None


def is_githubs_own_merge(subject: str) -> bool:
    """True for the ephemeral merge GitHub builds for a `pull_request` run, and for nothing else.

    That commit exists on no branch and is never pushed; it is `HEAD` in the `pull_request` checkout, so
    it lands inside the prepared release's range, and its subject is machine-written - there is no author
    to ask for a ticket and no place to write one. It is not a change the release carries.
    """
    return _GITHUB_MERGE.fullmatch(subject) is not None


def merges_in(root: Path, start: str, end: str) -> list[tuple[str, str]]:
    """`(sha, subject)` for every merge commit in `start..end`, newest first (an empty `start` is the whole history).

    MERGES AND NOT COMMITS, because a merge is the unit a release is assembled from: work happens on a
    branch and arrives in one commit whose subject says which ticket arrived. Counting commits instead
    would count a branch's internal history, which nobody promised to describe.
    """
    out = _git(root, "log", "--merges", "--format=%H\t%s", f"{start}..{end}" if start else end)
    found = []
    for line in out.splitlines():
        sha, _, subject = line.partition("\t")
        subject = subject.strip()
        if subject and not is_githubs_own_merge(subject):
            found.append((sha, subject))
    return found


def commits_in(root: Path, start: str, end: str) -> tuple[list[tuple[str, str]], list[tuple[str, str]]]:
    """The ordinary commits on `start..end`'s first-parent line, newest first: the squash-merged pull requests, and
    the commits that name none (si#1374), each as `(sha, subject)`.

    A squash merge leaves no merge commit, so `merges_in` cannot see it: a range of three squashes read as "0
    merges, 0 tickets" and was reported complete. THE FIRST-PARENT LINE ONLY, because a branch's own commits
    belong to the merge that brought them. That also keeps GitHub's ephemeral merge harmless: it is a merge, so it
    is not here, and the branch under test is its SECOND parent.

    A subject is all that tells a squash, so a commit pushed directly with an issue's `(#N)` at its end is read as
    one, and the finding does not claim the number is a pull request's. The committer would tell the two apart on
    github.com only, and not once a squash is picked onto a release branch.
    """
    squashes: list[tuple[str, str]] = []
    direct: list[tuple[str, str]] = []
    for line in _git(root, "log", "--first-parent", "--no-merges", "--format=%H\t%s",
                     f"{start}..{end}" if start else end).splitlines():
        sha, _, subject = line.partition("\t")
        subject = subject.strip()
        (squashes if _SQUASH.fullmatch(subject) else direct).append((sha, subject))
    return squashes, direct


def squash_names(subject: str, own: Own) -> tuple[int, set[int], dict[str, int]]:
    """What a squash-merged pull request's subject says: its own number, the product's tickets its title names, and
    the other repositories'. A section names the change by the number, or by the tickets like any merge.

    The number is accepted here although a merge that names a ticket is not satisfied by it: the subject carries it
    from the start, and `checks from the #205 review (#207)` is described by #207 and not by #205. The BODY is not
    read, as a merge's is not: GitHub puts the branch's commit messages there, or whatever the person merging
    typed, and nothing tells a ticket carried from one argued about.
    """
    squash = _SQUASH.fullmatch(subject)
    if squash is None:
        raise ValueError(f"not a squash merge's subject: {subject!r}")  # `commits_in` hands on nothing else
    title = "" if _REVERT.fullmatch(squash[1]) else squash[1]
    return int(squash[2]), tickets_in(title, own), _references(title, own)[1]


def syncs_in(root: Path, start: str, end: str) -> set[str]:
    """The merges in `start..end` that synced the base into a branch (si#1011, decision A).

    `merges_in` reads every merge in the range, not only the mainline's, so a merge of `main` into a pull
    request's branch, made to resolve a conflict, arrives as a merge of its own. Its subject is git's
    (`Merge remote-tracking branch 'origin/main' into m970`, 0a8cc18b) and names nothing, and no release
    section could fix that. Such a merge is OFF the range's first-parent chain and its second parent is ON
    it: what it brought in is the mainline, whose work arrived through its own merges. A merge into a
    branch from anywhere else may carry work nobody named, so it is not one of these.
    """
    # No `must_answer`: an empty range is a legitimate empty chain, and a chain read short can only leave a
    # sync reported as silent - a louder gate, never a quieter one.
    #
    # The range's own chain decides which merges are OFF it; the END's whole first-parent history decides
    # what counts as the mainline brought in (si#1143). A lane that synced main while main stood exactly at
    # the previous tag has `start` itself as the second parent, which `start..end` leaves out.
    span = f"{start}..{end}" if start else end
    chain = set(_git(root, "rev-list", "--first-parent", span).split())
    mainline = set(_git(root, "rev-list", "--first-parent", end).split())
    found = set()
    for line in _git(root, "log", "--merges", "--format=%H %P", span).splitlines():
        sha, _, parents = line.partition(" ")
        rest = parents.split()
        if sha not in chain and len(rest) > 1 and rest[1] in mainline:
            found.add(sha)
    return found


def own_of(root: Path, product: str) -> Own:
    """The product's own names: `product` from its context, the repository from `remote.origin.url` in `root`.

    Said on every run, because it decides which references are asked for at all. Without an origin the
    repository's name is unknown and only the product's counts, which is a warning and not a quiet guess. Read
    here and not through `github.where`: this needs a name, not an API, so any host will do.
    """
    result = gitops.git(root, "config", "--get", "remote.origin.url")
    if result.rc not in (0, 1):  # 1 is git's "not set"; anything else is a question it did not answer
        raise RuntimeError(f"`git config --get remote.origin.url` failed in {root} (rc={result.rc}): "
                           f"{result.err.strip() or 'no output'}")
    # The URL without its scheme and its credentials, which must not reach a log; `host:owner/repo` is one path.
    path = re.sub(r"^(?:[A-Za-z+]+://)?(?:[^/]*@)?", "", result.out.strip()).replace(":", "/").rstrip("/")
    path = path.removesuffix(".git").strip("/") if result.ok else ""
    if path:
        repository = "/".join(path.split("/")[-2:])
        log.info(f"own tickets: `#N`, two letters before it (`si#N`), `{product}#N` and `{repository}#N`; any other "
                 f"name before the `#` is another repository's ticket")
    else:
        log.warn(f"this checkout has no `origin` URL, so its repository's name is unknown: `#N`, two letters before "
                 f"it (`si#N`) and `{product}#N` are its own tickets, and every other `name#N` or `owner/repo#N` is "
                 f"read as another repository's, this one's included")
    return Own(product, path)


def _references(text: str, own: Own) -> tuple[set[int], dict[str, int]]:
    """The product's own `#N` in `text`, and the other repositories' as written (`netctl#12`) with their number."""
    mine: set[int] = set()
    foreign: dict[str, int] = {}
    for before, digits in _TICKET.findall(text):
        # `si#1/si#2` is two tickets, so what joins one reference to the last is no part of a name; and a word
        # that ends in a joint (`pre-#12`) names no repository.
        name = before.lstrip("._/-")
        if not name or name[-1] in "._/-" or _PREFIX.fullmatch(name) or own.named(name):
            mine.add(int(digits))
        else:
            foreign[f"{name}#{digits}"] = int(digits)
    return mine, foreign


def tickets_in(text: str, own: Own) -> set[int]:
    """Every ticket of this product a piece of text names, in any spelling."""
    return _references(text, own)[0] | {int(n) for n in _BRANCH.findall(text)}


def foreign_of(root: Path, sha: str, subject: str, own: Own) -> dict[str, int]:
    """The other repositories' tickets a merge names, read where `tickets_of` reads (si#1352): the reason a
    finding gives for a merge that names something and still names no ticket of this product."""
    if not _GITHUB_PR_MERGE.fullmatch(subject):
        return _references(subject, own)[1]
    return _references(_git(root, "log", "--no-merges", "--format=%s", f"{sha}^1..{sha}^2"), own)[1]


def tickets_of(root: Path, sha: str, subject: str, own: Own) -> set[int]:
    """The tickets a merge NAMES, reading one level down when GitHub wrote the subject (si#103).

    An authored merge subject is a statement about the work, and it is read as one. GitHub's
    `Merge pull request #N from <branch>` is not: the number in it is the pull request's, so a notes PR
    merged that way names ITSELF and nothing could have anticipated it - a release died on exactly that,
    and no follow-up PR could have fixed it, because it would have brought its own number too.

    The assurance does not weaken. What the author wrote is still required; it is simply looked for where
    the author wrote it, which for a web-interface merge is the commits the merge brought in.
    """
    if not _GITHUB_PR_MERGE.fullmatch(subject):
        return tickets_in(subject, own)
    if brought_nothing(root, sha, subject):
        return set()
    # `^1..^2` names the first two parents, so an octopus merge's third branch would be invisible here.
    # That is an accepted assumption rather than an oversight: this branch is reached only for a subject
    # GitHub's own merge button composed, and that button produces a two-parent merge and nothing else.
    written = {number
               for line in _git(root, "log", "--no-merges", "--format=%s", f"{sha}^1..{sha}^2",
                                must_answer=True).splitlines()
               for number in tickets_in(line, own)}
    # The author's statement if there is one, else the only number there is. The fallback keeps the older
    # ranges honest - several merges from before the convention name nothing in their commits either, and
    # dropping them would excuse work rather than describe it.
    return written or tickets_in(subject, own)


def brought_nothing(root: Path, sha: str, subject: str) -> bool:
    """True when GitHub's button merged a branch whose own commits had already landed elsewhere.

    si#274 reads an empty `--no-merges <sha>^1..<sha>^2` as "git did not answer", on the premise that a
    merge's second parent brought at least one commit of its own. It need not (si#779, measured on main
    at 8722597): #768's branch contained #767's and merged first; #767's branch then had main merged into
    it, so its second parent was that sync merge, and the button merged a range holding merges and no
    work - which stopped the 0.46.0 notes. The work is named through the merge that carried it, so this
    one names nothing.

    Only git's own word counts, so the si#274 refusal stands for every other empty read: the range read
    WITH merges is non-empty (git answered, and every commit in it is a merge), or it is empty and
    `merge-base --is-ancestor <sha>^2 <sha>^1` proves the second parent was already in (rc 0). rc 1 there
    is "no proof", and any other rc is a failed question, not a no.
    """
    if not _GITHUB_PR_MERGE.fullmatch(subject):
        return False
    if _git(root, "log", "--format=%H", f"{sha}^1..{sha}^2").strip():
        return not _git(root, "log", "--no-merges", "--format=%H", f"{sha}^1..{sha}^2").strip()
    result = gitops.git(root, "merge-base", "--is-ancestor", f"{sha}^2", f"{sha}^1")
    if result.rc in (0, 1):
        return result.rc == 0
    raise RuntimeError(f"`git merge-base --is-ancestor {sha}^2 {sha}^1` failed in {root} (rc={result.rc}): "
                       f"{result.err.strip() or 'no output'}")


def fell_back_to_the_pull_request(root: Path, sha: str, subject: str, own: Own) -> bool:
    """True when the only number `tickets_of` could find is the PULL REQUEST's own (si#270).

    The distinction is not pedantry, it is what the notes end up asserting. `si#262` is this house's
    spelling for *simplon issue 262*, and on GitHub a number is either an issue or a pull request and
    never both - so a section headed `(si#262)` sends its reader to a merge rather than to the reason for
    it. Measured when this was raised: **14 of 109 section headings on the releases page name a pull
    request rather than a ticket**, one of them headed "The release guard asked for notes about pull
    requests". Every one of them was written by an author doing exactly what the finding told them to.

    So the finding tells them something else now. The demand itself does not change - the merge is still
    work a release carries, and completeness is still the point - only the spelling it asks for, `#262`
    rather than `si#262`, which is true and which `tickets_in` has always accepted.
    """
    if not _GITHUB_PR_MERGE.fullmatch(subject) or brought_nothing(root, sha, subject):
        return False
    return not {number
                for line in _git(root, "log", "--no-merges", "--format=%s",
                                 f"{sha}^1..{sha}^2", must_answer=True).splitlines()
                for number in tickets_in(line, own)}


def branch_tickets(root: Path, end: str, own: Own) -> set[int]:
    """The tickets the branch under test names, when `end` is GitHub's own merge - si#270's cause A.

    THE GATE COULD ONLY EVER FAIL AFTER THE MERGE, and that is what this repairs. `merges_in` walks
    `--merges`, and the branch's own commits are not merges, so on a `pull_request` run they sit inside
    the range unread: the ticket appeared the instant a merge commit for it existed and not one second
    earlier. Measured over the last 40 pushes to this repository's default branch, 6 were red and **5 of
    the 6 were this gate**, each for a different number, each repaired from the NEXT branch along.

    The information was there the whole time. Measured over every merge since v0.12.0: **36 of 41 - the
    number the gate demands is already named in a commit SUBJECT on the branch**, before any merge commit
    exists. This reads those subjects, so those 36 fail on the branch, where a red costs a push.

    THE EPHEMERAL MERGE STAYS OUT OF `merges_in`, and si#97's reason still holds - it is scaffolding, no
    author can put a ticket in its subject, and asking a section to describe it would be asking about the
    run rather than about the work. What this adds is the other half: it is scaffolding *over a branch*,
    and the branch is the work.

    WHAT THIS DOES NOT REACH, stated rather than discovered later: a run on a developer's machine, where
    `HEAD` is an ordinary commit and there is no merge to read two parents of. The repository is the only
    source here and a branch tip does not say what it would be merged into, so the local run stays as
    blind as it was; CI is where this is enforced, and CI is where it now fires.
    """
    subject = _git(root, "log", "-1", "--format=%s", end, must_answer=True).strip()
    if not is_githubs_own_merge(subject):
        return set()
    return {number
            for line in _git(root, "log", "--no-merges", "--format=%s",
                             f"{end}^1..{end}^2", must_answer=True).splitlines()
            for number in tickets_in(line, own)}


def head_note(root: Path) -> str:
    """What `HEAD` is, in one line, and it is the line this gate exists to stop surprising people.

    The range every prepared section is measured over ends at `HEAD`, and which commit that is depends on
    the EVENT, not on the branch: a `pull_request` run checks out `refs/pull/N/merge`, so `HEAD` is
    GitHub's own merge of the branch with the base, and the range therefore carries whatever the base has
    gained since the branch was cut - a branch that is green on its own tip goes red here, correctly, and
    for a reason nothing used to state.
    """
    sha = _git(root, "rev-parse", "--short", "HEAD", must_answer=True).strip()
    subject = _git(root, "log", "-1", "--format=%s", "HEAD", must_answer=True).strip()
    if is_githubs_own_merge(subject):
        return (f"HEAD is {sha} {subject!r} - GitHub's own merge, which is what a `pull_request` run "
                f"checks out. Every range below therefore ends at your branch AS MERGED with the base, "
                f"not at your branch tip, and can carry merges your tip does not")
    return f"HEAD is {sha} {subject!r}"


# --- the page ------------------------------------------------------------------------------------------

def sections(body: str) -> dict[Version, str]:
    """Each `## X.Y.Z` heading's text, up to the next heading of the same level."""
    parts = _HEADING.split(body)
    found = {}
    for name, text in zip(parts[1::2], parts[2::2]):
        version = version_of(name)
        if version is not None:
            found[version] = text
    return found


def documented_versions(body: str) -> list[Version]:
    """Every version the page gives a section to, oldest first."""
    return sorted(sections(body))


def ranges_under_test(root: Path, body: str, first: Version) -> dict[Version, tuple[str, str]]:
    """Every documented version at or above the floor, with the `git` range its section describes.

    A RELEASED version's range ends at its own tag. The one version that is documented and NOT tagged is
    the release being prepared, and its range ends at `HEAD`, because that is what the tag will point at.
    Writing the notes before the tag is the workflow (si#3), so the prepared section has to be measurable
    before there is anything to measure it against.

    A version with no earlier tag is skipped: its range has no lower end, so there is nothing to compute.
    """
    released = released_versions(root)
    found: dict[Version, tuple[str, str]] = {}
    for version in documented_versions(body):
        if version < first:
            continue
        start, end = range_of(released, version)
        if not start:
            continue
        if end == "HEAD":
            # si#1193: a patch of an older line is measured over its line's branch, not over the default branch's
            # history since its line's last tag; a line whose branch is not here has no range to measure.
            end = line_end(root, released, version) or ""
            if not end:
                continue
        found[version] = (start, end)
    return found


def range_of(released: list[Version], version: Version) -> tuple[str, str]:
    """The `git` range `version` describes: from the newest tag BELOW it to its own tag, or to `HEAD`
    while it is not tagged yet. An empty start means no earlier tag - the whole history.

    ONE RULE FOR THE GATE AND FOR THE NOTES (si#477). `release:notes` used to start at the newest tag
    overall, which is the same thing only while `version` is not tagged. Once it is - cut before the
    notes, or a rerun - it was its own starting point, the range was empty, and the notes said "no merge
    since" the very release they were written for, green.
    """
    earlier = [other for other in released if other < version]
    return (tag_of(earlier[-1]) if earlier else "", tag_of(version) if version in released else "HEAD")


# --- the gate --------------------------------------------------------------------------------------

def check() -> int:
    """Measure the product's releases page against the tags and merges its repository carries.

    Five verdicts, and each one exists for a failure that was silent before it:

      1. a release is tagged, published, and never written up;
      2. the page promises a version nobody can install;
      3. a merge lands naming no ticket, so no section can be asked to describe it - the precondition
         the fourth rests on, held as its own verdict rather than assumed, because a rule reading merge
         subjects is worth exactly what those subjects say;
      4. a section describes the pull request it was written in instead of the release it names;
      5. a range holds commits and no change this check can read, so 3 and 4 ruled on nothing (si#1374).

    Every one of them reports EVERY offender rather than the first, because a gate that stops at one
    finding turns a five-minute fix into five runs.
    """
    try:
        spec = declared(context.current().manifest_data())
        if spec is None:
            return 1
        return _assess(context.current().root, spec, context.current().name)
    except RuntimeError as exc:
        # `ProductContext.manifest_data()` raises this for a manifest it cannot read or parse, and `_git`
        # raises it for a repository git refuses to open. Both are inside the try for the same reason:
        # this module promises everywhere that a gate's whole output is a return code and a sentence, and
        # a YAML typo answered with a Python traceback is that promise broken at the first opportunity.
        log.error(str(exc))
        return 1


def house_spelled(root: Path, start: str, end: str) -> set[int]:
    """The numbers some commit subject in `start..end` (merges and the work alike) spells `si#N` or `si<N>-`."""
    lines = _git(root, "log", "--format=%s", f"{start}..{end}" if start else end).splitlines()
    return {int(a or b) for line in lines for a, b in _HOUSE.findall(line)}


def _spell(number: int, is_a_pull_request: bool, house: bool) -> str:
    """How a missing number is asked for, and the spellings are not interchangeable (si#270, si#1138).

    `si#42` says *simplon issue 42*; `#42` says *whatever GitHub has under 42*. When the only place a
    merge names a number is the subject GitHub composed, that number is the pull request's, and asking
    for `si#42` is asking the author to write down a ticket that does not exist. They did, fourteen times.
    A ticket is asked for as the range spelled it (`house_spelled`): `si#42` where a subject wrote `si#42`
    or `si42-`, `#42` where it wrote `#42` - which every product but this kernel does.
    """
    if is_a_pull_request:
        return f"#{number} (pull request)"
    return f"si#{number}" if house else f"#{number}"


def _why_foreign(foreign: Mapping[str, int]) -> str:
    """What to say beside a merge that names another repository's tickets and none of this product's (si#1352)."""
    return f" (it names only another repository's: {', '.join(foreign)})" if foreign else ""


def _plural(count: int, noun: str) -> str:
    """`1 merge` rather than `1 merges`. A report is read by people, and this one is read while somebody
    is already annoyed at it."""
    return f"{count} {noun}" + ("" if count == 1 else "s")


def _page_text(spec: Declared) -> str | None:
    """The declared page's text, or None after saying which of three mistakes kept it out of reach."""
    # THREE DIFFERENT MISTAKES, and they need three different fixes - "the notes could not be read" would
    # send a reader looking in the wrong place for two of them.
    if not spec.page.exists():
        log.error(f"the declared release notes are not there: {spec.page} does not exist. The manifest "
                  f"says this is where they live, so either the path is wrong or the page is missing")
        return None
    if not spec.page.is_file():
        log.error(f"the declared release notes are not a file: {spec.page} is a directory. `page:` names "
                  f"the page itself, not the directory it sits in")
        return None
    try:
        return spec.page.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        log.error(f"the declared release notes could not be read: {spec.page} ({exc}). The page is "
                  f"Markdown in UTF-8, which is what its headings are looked for in")
        return None


def _assess(root: Path, spec: Declared, product: str) -> int:
    """The verdicts over one product, separated from `check` so the manifest and the git failures
    are handled once, at the seam, rather than in the middle of the rule."""
    body = _page_text(spec)
    if body is None:
        return 1

    released = released_versions(root)
    documented = documented_versions(body)

    # A CHECKOUT WITH NO TAGS IS NOT A PAGE PROBLEM, and saying so is the difference between a red that
    # helps and a red that misleads. Without this the rules below blame the page for documenting versions
    # that "carry no tag" - which is true of every section, and true because `git tag` answered nothing.
    # A shallow clone or one fetched without tags does exactly that, and it is the ordinary CI default:
    # `actions/checkout` fetches one commit and no tags unless the workflow asks for the history.
    if not released:
        log.error(
            f"this checkout carries no `vX.Y.Z` tag at all, so there is no released version to measure "
            f"{spec.page.name} against. That is a fact about the CHECKOUT rather than about the page: a "
            f"shallow clone, or one fetched without tags, answers `git tag` with nothing. Fetch the full "
            f"history (`fetch-depth: 0` on actions/checkout) - or, if this product really has cut no "
            f"release yet, it has nothing for this gate to guard and should not place it yet")
        return 1

    log.info(f"{spec.page.name}: {len(documented)} documented, {len(released)} tagged, notes from "
             f"{spell(spec.first)}, complete from {spell(spec.complete_from)}")
    log.info(head_note(root))
    own = own_of(root, product)

    findings: list[str] = []
    ruled = 0
    # si#1193: on an older line's branch (`release/v0.64` after v0.65.0), the page is held to the releases HEAD's
    # history carries; the newer lines, and the patches cut from other branches since, are the default branch's
    # page's to describe.
    here = versions_here(root)
    older = on_an_older_line(released, here)
    if older:
        log.info(f"HEAD is on an older release line than {tag_of(released[-1])} (the highest tag it carries is "
                 f"{tag_of(here[-1])}), so the page is held to the {len(here)} tags HEAD's history carries")
    scope = [version for version in (here if older else released) if version >= spec.first]
    ranges = ranges_under_test(root, body, spec.first)

    # RED WHEN THERE IS NOTHING, because a gate that ruled on nothing passes exactly like one that ruled
    # on fifty - this repository's most-hunted defect, and a release-notes gate is a place it would hide
    # well. The two populations that MATTER are asked for: the releases held to having a section, and the
    # ranges held to naming their tickets. Rule 2 below is deliberately not counted here - it rules on a
    # page's own headings and would keep this branch quiet while nothing about any RELEASE was checked.
    if not scope and not ranges:
        log.error(
            f"this gate ruled on NOTHING and is therefore not reporting a pass. No release at or above "
            f"{spell(spec.first)} carries a tag here (the highest is {tag_of(released[-1])}) and no "
            f"documented section has a measurable range. Either `from:` is above every release this "
            f"product has cut, or the page's headings are not spelled `## X.Y.Z`")
        return 1

    # 1. A release at or above the floor with no section at all.
    ruled += len(scope)
    absent = [version for version in scope if version not in documented]
    if absent:
        findings.append("released but not on the page: "
                        + ", ".join(tag_of(version) for version in absent))

    # 2. A section for a version that carries no tag. Exactly ONE of those is legitimate and it is the
    #    release being prepared - the notes are written before the tag, so one documented version may be
    #    ahead of every tag. Two is either a release somebody forgot to cut or a number written down
    #    twice, and both promise a release nobody can install.
    #
    #    THE PREPARED ONE IS THE NEXT AFTER THE HIGHEST TAG, and this was a false positive until review.
    #    The rule used to excuse the LOWEST untagged section, which is the same thing only while every
    #    untagged section sits above the highest tag. Put a stray one BELOW it - a `## 0.3.0` nobody ever
    #    cut, which is the other half of this rule's own subject - and the stray takes the excuse while
    #    the release genuinely being prepared is reported as a promise nobody can install.
    #
    #    si#1193: the next patch of an OLDER line is prepared too (`prepared_versions`): since si#1170 it is cut from
    #    `release/vX.Y` while a newer line exists, so it is ahead of its own line's tags and below the highest.
    ahead = sorted(version for version in documented if version not in released)
    highest = released[-1]
    prepared = prepared_versions(released, ahead)
    ruled += len(ahead)
    unexplained = [version for version in ahead if version not in prepared]
    if unexplained:
        findings.append(
            "the page documents versions that carry no tag and are not the one being prepared: "
            + ", ".join(tag_of(version) for version in unexplained)
            + f" (highest tag: {tag_of(highest)}"
            + (f", being prepared: {', '.join(tag_of(version) for version in prepared)})" if prepared else ")"))
    # A prepared patch of an older line is measured over its line's branch (`line_end`); without that branch here
    # it has no range, and that is said rather than left out of the count quietly.
    for version in prepared:
        if version >= spec.first and version not in ranges and range_of(released, version)[0]:
            findings.append(
                f"{tag_of(version)} is a patch of {release.line_of(tag_of(version))}, which this checkout does not "
                f"carry as origin/{release.line_of(tag_of(version))}, so its section has no range to be measured "
                f"over. Fetch the branch (`git fetch origin {release.line_of(tag_of(version))}`), or write the "
                f"section on that branch, which the patch is cut from (si#1170)")

    # 3 and 4 share the ranges, and each range is REPORTED whether or not it has a finding: the range
    #   and what HEAD resolved to are the two facts that make a red legible, and a run that prints them
    #   only on failure teaches nobody why a green run was green either.
    body_of = sections(body)
    unnamed = 0
    for version, (start, end) in sorted(ranges.items()):
        merges = merges_in(root, start, end)
        squashes, direct = commits_in(root, start, end)
        syncs = syncs_in(root, start, end)
        silent = [(sha, subject) for sha, subject in merges
                  if sha not in syncs
                  and not tickets_of(root, sha, subject, own) and not brought_nothing(root, sha, subject)]
        merged = {number for sha, subject in merges for number in tickets_of(root, sha, subject, own)}
        # si#270 cause A: on a `pull_request` run the branch's own commits are in range and are not
        # merges, so nothing read them and the branch could not fail on its own ticket.
        branch = branch_tickets(root, end, own)
        merged |= branch
        # si#270 cause B: which of these numbers are a pull request's rather than a ticket's, so the
        # finding can ask for the spelling that is true.
        vorgang = {number: foreign_of(root, sha, subject, own)
                   for sha, subject in merges if fell_back_to_the_pull_request(root, sha, subject, own)
                   for number in tickets_of(root, sha, subject, own)}
        named = tickets_in(body_of[version], own)
        # si#1374: a squash is named by its own number, or by every ticket its title carries.
        asked: dict[int, str] = {}
        for _, subject in squashes:
            number, tickets, foreign = squash_names(subject, own)
            merged |= {number} if number in named or not tickets else tickets
            asked |= {ticket: f" (or #{number})" for ticket in tickets} or {
                number: f" (at the end of {subject!r})" + _why_foreign(foreign)}
        held = version >= spec.complete_from
        missing = sorted(merged - named) if held else []
        house = house_spelled(root, start, end) if missing else set()
        lookalike = {name: number for name, number in _references(body_of[version], own)[1].items()
                     if number in missing}
        ruled += len(merges) + len(squashes)
        unnamed += len(direct)
        log.info(f"  {tag_of(version):<10} {start}..{end}  {_plural(len(merges), 'merge')}, "
                 + (f"{_plural(len(squashes), 'squashed pull request')}, " if squashes else "") +
                 f"{_plural(len(merged), 'ticket')}, "
                 + (f"{len(merged & named)} named" if held else "not held to completeness"))
        # Said and not red: a direct push is legitimate, and it leaves no number a section could be asked for.
        for sha, subject in direct:
            log.info(f"    {sha[:8]} {subject!r} names no pull request, so no section is asked to describe it")
        # Red all the same when there is nothing else: this range holds work and the check read none of it. A
        # branch under test that names its ticket is something it read, so that branch is not blamed for the base.
        if held and direct and not merges and not squashes and not branch:
            findings.append(
                f"{start}..{end}: this range holds {_plural(len(direct), 'commit')} and no change this check can "
                f"read, so the {tag_of(version)} section is not known to be complete. It reads merge commits, and "
                f"squash merges whose subject ends in the pull request's number, `(#42)`. "
                + (f"Bring the work in through a pull request, merged or squashed (on a branch whose pull request is "
                   f"not merged yet, the run on that pull request is the one that counts)" if version not in released
                   else f"That range is released and cannot change: raise `{SECTION}: complete_from:` above "
                        f"{spell(version)}"))
        if silent:
            findings.append(
                f"{start}..{end}: these merges name no ticket in their subject, so no release section "
                f"can be asked to describe them: " + "; ".join(repr(subject) + _why_foreign(foreign_of(root, sha, subject, own))
                                                              for sha, subject in silent)
                + ". A merge subject is where a release range says what it carries - write the number "
                  "into it (`#42`, `si#42`, or a `si42-` branch name), or this gate cannot see the "
                  "change at all")
        if missing:
            findings.append(
                f"the {tag_of(version)} section names {len(merged) - len(missing)} of the {len(merged)} "
                f"changes merged into {start}..{end}; missing: "
                + ", ".join(_spell(number, number in vorgang, number in house)
                            + _why_foreign(vorgang.get(number, {})) + asked.get(number, "") for number in missing)
                + (". A `#N` there is a PULL REQUEST and not a ticket - write it in that spelling, "
                   "because `si#N` would assert an issue of that number and there is none"
                   if vorgang.keys() & set(missing) else "")
                + (f". The section does write {', '.join(lookalike)}, which is read as another repository's ticket: "
                   f"write `#N` or `{own.product}#N` for this product's" if lookalike else ""))

    if findings:
        for finding in findings:
            log.error(finding)
        return 1

    log.ok(f"the release notes are complete: {ruled} tags, sections and merges ruled on, and every "
           f"section from {spell(spec.complete_from)} on names every change its range carries"
           + (f"; not ruled on: {_plural(unnamed, 'commit')} without a pull request, listed above" if unnamed else ""))
    return 0


# --- release:notes - the notes generated from the same walk (si#344 C.3, decision 16) ---------------------

def render(root: Path, tag: str, own: Own) -> str:
    """The notes for `tag`: one bullet per merge, or squash-merged pull request (si#1374), in the range `range_of`
    gives it, newest first. Pure over git.

    A `tag` that is not a `vX.Y.Z` version cannot be placed among the tags, so it is measured from the
    newest one to `HEAD`, as every tag was before si#477. `write` refuses only an empty tag, and that is
    kept: a new refusal here would be a change to what a product may pass, not part of this fix.
    """
    previous, end = _notes_range(root, tag)
    merges = merges_in(root, previous, end)
    lines = [f"## {tag}", ""]
    squashes, _ = commits_in(root, previous, end)
    if not merges and not squashes:
        lines.append(f"no merge since {previous}." if previous else "no merge in this repository yet.")
    squashed = {sha for sha, _ in squashes}
    if squashes:
        span = f"{previous}..{end}" if previous else end
        place = {sha: at for at, sha in enumerate(_git(root, "log", "--format=%H", span).split())}
        merges = sorted(merges + squashes, key=lambda one: place[one[0]])
    for sha, subject in merges:
        # A squash's subject carries every number it has already, its pull request's at the end.
        tickets = [] if sha in squashed else sorted(tickets_of(root, sha, subject, own))
        lines.append(f"- {subject}" + (f" ({', '.join(f'#{n}' for n in tickets)})" if tickets else ""))
    return "\n".join(lines) + "\n"


def _notes_range(root: Path, tag: str) -> tuple[str, str]:
    """The range `render` writes `tag`'s notes over, and `write` diffs the promised surface over."""
    released = released_versions(root)
    version = version_of(tag[1:]) if tag.startswith("v") else None
    if version is not None:
        return range_of(released, version)
    return (tag_of(released[-1]) if released else ""), "HEAD"


def _notes_entry(document: Mapping[str, Any], name: str) -> artifactschema.Release_notesEntry:
    """The `release-notes` entry `release:notes` writes to. Handed the DOCUMENT, so the refusal census walks
    it (si#928)."""
    if not name:
        raise ValueError(f"which artifact? pin one with `with: {{ name: ... }}` from the "
                         f"`{ARTIFACTS}:` section, or pass --name")
    ctx = context.current()
    section = document.get(ARTIFACTS) or {}
    if name not in section:
        raise ValueError(f"no artifact '{name}' in {ctx.manifest_path.name}'s `{ARTIFACTS}:` "
                         f"section; declared are: {', '.join(sorted(section)) or '(none)'}")
    return artifactsection.entry(section, name, ENTRY, ctx.manifest_path.name,
                                 "release:notes")


def page_section(spec: Declared, tag: str) -> str | None:
    """`tag`'s `## X.Y.Z` section of the declared page, stripped, or None after saying why there is none.

    `sections` is the gate's own split, so a section here ends where the gate says it ends: at the next
    `## X.Y.Z` heading. The heading itself is not written - the GitHub Release that takes this text as its
    body is titled by the tag already - and a section with nothing under it is refused like a missing one,
    because a release whose notes say nothing is the undocumented version this exists to stop.
    """
    version = version_of(tag[1:]) if tag.startswith("v") else None
    if version is None:
        log.error(f"'{tag}' is no release tag vX.Y.Z, so it names no `## X.Y.Z` section of {spec.page.name}; "
                  f"nothing was written")
        return None
    body = _page_text(spec)
    if body is None:
        return None
    heading = f"## {spell(version)}"
    found = sections(body)
    if version not in found:
        # A heading with text after the version (`## 0.1.0 - 2026-12-12`) is no section to the gate either,
        # so it is none here; but it is the likeliest reason for this red, so it is named.
        near = re.search(rf"^{re.escape(heading)}(?![\d.]).*\S.*$", body, re.MULTILINE)
        log.error(f"{spec.page} has no section `{heading}` for {tag}: write it, under that heading, before "
                  f"the release; nothing was written"
                  + (f". The line '{near.group(0).strip()}' starts with it but carries more text: a section "
                     f"heading is exactly `{heading}`, the spelling `test:release-notes` reads too"
                     if near else ""))
        return None
    text = found[version].strip()
    if not text:
        log.error(f"{spec.page}'s section `{heading}` is empty: write what {tag} changed under it before the "
                  f"release; nothing was written")
        return None
    return text + "\n"


#: Where `release:notes` takes the notes from (si#1137): the merges since the previous tag, or the tag's
#: section of the declared page.
SOURCES = ("merges", "page")


def _remove_stale(ctx: context.ProductContext, target: Path, path: str, spec: Declared | None, tag: str) -> None:
    """Remove the file at the notes path, unless it may be something other than stale notes.

    `path:` is the product's string, so a refused tag must not become a deleted file the kernel never wrote.
    Kept, and named: a symbolic link (never followed - `build/notes.md -> README` must not cost the README),
    a file outside the product root or under `.git/`, the releases page or the manifest (compared by device
    and inode, so case-insensitive file systems and hard links count), and any file git tracks. A git that
    cannot answer is a reason to keep, never a "not tracked".
    """
    if not target.is_symlink() and not target.is_file():
        return
    root = ctx.root.resolve()
    where = target.parent.resolve() / target.name
    keep = [ctx.manifest_path] + ([spec.page] if spec is not None else [])
    reason = ""
    if target.is_symlink():
        reason = "it is a symbolic link, which this command never follows"
    elif not where.is_relative_to(root) or ".git" in where.relative_to(root).parts:
        reason = f"it is {where}, outside the product root or under .git"
    elif any(other.exists() and os.path.samefile(target, other) for other in keep):
        reason = "it is the releases page or the manifest"
    else:
        tracked = gitops.git(ctx.root, "ls-files", "--error-unmatch", "--", str(where.relative_to(root)))
        if tracked.rc != 1:
            reason = ("git tracks it" if tracked.ok
                      else f"git could not say whether it tracks it (rc={tracked.rc})")
    if reason:
        log.warn(f"left {path} in place: {reason}; it is not the notes of {tag}")
        return
    target.unlink()
    log.info(f"removed {path}, the file at the notes path: it is not the notes of {tag}")


def write(name: str = "", tag: str = "", source: str = "merges") -> int:
    """`release:notes`: write the notes for `tag` to the `release-notes` artifact `name`'s `path:`.

    `source: merges` writes `render(root, tag)`; `source: page` writes `page_section`, and a missing or empty
    section is red with nothing written.
    """
    if not tag.strip():
        raise ValueError("which release? pass the tag being cut, exactly as it will exist (e.g. v1.4.0)")
    if source not in SOURCES:
        raise ValueError(f"source '{source}' is not one of {', '.join(SOURCES)}: `merges` lists the merges "
                         f"since the previous tag, `page` writes the tag's section of `{SECTION}: page:`")
    ctx = context.current()
    document = ctx.manifest_data()
    entry = _notes_entry(document, name)
    target = ctx.root / str(entry.path)
    origin = "the merges since the previous tag"
    if source == "page":
        spec = declared(document)
        text = page_section(spec, tag.strip()) if spec is not None else None
        if spec is None or text is None:
            # Notes an earlier run left for another tag are not this tag's: left in place, the next leaf
            # (`release:github-draft`, a rerun's dry-run tail) would read them as these.
            _remove_stale(ctx, target, str(entry.path), spec, tag.strip())
            return 1
        origin = f"its section of {spec.page.name}"
    else:
        text = render(ctx.root, tag.strip(), own_of(ctx.root, ctx.name))
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")
    log.ok(f"wrote the notes for {tag.strip()} from {origin} to {entry.path}")
    # si#1062: the promised names a caller may break on, printed for the releaser and kept out of the
    # notes file; a list to read, never a refusal (see `surfacediff`).
    # A bug in the diff is said as one, never as a changed exit code: the notes are written either way.
    try:
        outcome: surfacediff.Diff | surfacediff.Absent | surfacediff.Unknown = surfacediff.diff(
            ctx.root, *_notes_range(ctx.root, tag.strip()))
    except Exception as exc:  # noqa: BLE001 - every failure becomes Unknown, said by name below
        outcome = surfacediff.Unknown(f"{type(exc).__name__}: {exc}")
    for level, text in surfacediff.lines(outcome):
        {"ok": log.ok, "info": log.info, "warn": log.warn}[level](text)
    return 0
