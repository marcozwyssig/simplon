"""What the documentation site is made of, read off its sources - the one place the site's own shape is
described, shared by every suite that holds a page against something (si#66, si#67).

WHY THIS IS A MODULE AND NOT A COPY IN EACH SUITE. Three suites now read the same pages: the chapter
tests hold one page against the catalogue, the count tests hold three pages against a fourth, and the
link checker walks every page there is. Each of them needs the same four facts - which files are pages,
what URL a page is served at, what a heading's id is, and which targets are GENERATED rather than
written - and each of them would otherwise state those facts again. That is the second source this
repository spends most of its time removing, and a helper duplicated across suites is the worst kind:
it drifts silently, because both copies stay green.

THE URL BASE IS THE PART THAT WAS ALREADY WRONG ONCE (si#67). Hugo serves `what/examples.md` at
`what/examples/`, so a relative link written on that page resolves against `what/examples/` and NOT
against `what/`. The first anchor check written for the Python chapter assumed the second, and with the
wrong base almost every relative link on that page fails to resolve - a checker that checks wrongly,
which is worse than none. `url_dir` is that rule, written once. `_index.md` is the exception and the
reason the rule needs a function at all: a section index IS its directory, so it resolves against
`what/` itself.

(si#67 states that count as "58 of the chapter's 60 links". Measured here rather than carried over: the
chapter carried sixteen markdown links, twelve of them relative, in 27ada9e - the commit that wrote it.
The ticket's scope number is itself a typed number that was never read back, which is the class of
defect si#66 is about, so it is recorded here rather than repeated.)

NOTHING HERE RETURNS AN EMPTY RESULT FOR A MISSING THING. `pages()` raises on an empty content tree and
`headings()` raises on a page that is not there, because a helper that answers "nothing" for "I could
not look" is the defect this repository hunts, one level below the suites that use it.

WHERE A PAGE LIVES IS ALSO PART OF THE SHAPE (si#170). The site is divided by the five questions a
reader arrives with - why, what, how, with what, when - and a page's section is the half of its path
that the division decides. Twelve suites used to spell that half into a path constant of their own, so
si#170's move made twelve unrelated suites red and each of them had to be told the new answer
separately: the same second source this module was written to remove, in the one shape it still had.
`chapter()` is the repair. A suite names the page by its FILE, which is the part a re-division does not
touch, and the section is looked up here once.
"""
from __future__ import annotations

import functools
import re
from pathlib import Path
from typing import NamedTuple

from simplon.manifest import catalogue as catalogue_mod
from simplon.model import work
from simplon.manifest import load as manifest_mod

import ownmanifest
from conftest import ROOT

#: The Hugo content tree - every page the site renders lives under it.
CONTENT = ROOT / "src" / "site" / "content"

#: The product manifest, which is where a GENERATED content page is declared.
MANIFEST = ownmanifest.PATH

#: The catalogue coordinates whose tasks write a Markdown page INTO the content tree. Named rather than
#: matched on an impl string: a coordinate is the kernel's own vocabulary, the impl behind it is an
#: implementation detail that `catalogue.yaml` may change without changing what the task does.
#:
#: A SET SINCE si#204, and the plural is what the ticket cost this helper. `build:acceptance-page` writes
#: `with-what/acceptance.md` exactly the way `build:cli-reference` writes `with-what/commands.md`, and with one
#: coordinate named here the second page would have been a dead link on every card that points at it -
#: green in a working tree where the build had run, red in a fresh clone, which is the order-dependent
#: verdict this whole function exists to rule out.
GENERATING_TASKS = ("build:cli-reference", "build:acceptance-page")

#: The `with:` key those tasks take for the file they write.
REFERENCE_OUTPUT = "output"

#: The five sections the site is divided into (si#170), in the order the navigation offers them: one per
#: question a reader arrives with. The QUESTIONS are the structure; these are the directories they are
#: served at, and the site is written in English, so they are the English wording of them.
SECTIONS = ("why", "what", "how", "with-what", "when")


# --- the pages ------------------------------------------------------------------------------------------


def pages() -> list[Path]:
    """Every Markdown page under the content tree, in a stable order.

    Raises on an empty tree rather than returning an empty list: every caller below iterates this, so a
    content directory that moved would turn every suite that uses it green over nothing.
    """
    found = sorted(CONTENT.rglob("*.md"))
    if not found:
        raise ValueError(f"{CONTENT} holds no Markdown page, so nothing could be read")
    return found


@functools.lru_cache(maxsize=None)
def chapter(name: str) -> Path:
    """The one page served under this file name, whichever section it sits in.

    `chapter("case-java.md")` rather than `ROOT / "src" / "site" / "content" / "what" / "case-java.md"`: the
    name is what a chapter IS, the section is what si#170 decided about it, and a suite that holds a
    chapter against the code has no business restating the second.

    Raises on a name that matches nothing - a helper answering "not there" for "it moved" is exactly the
    silence this module exists below - and on a name that matches twice, which is what `_index.md` does:
    six sections carry one, so a lookup by file name cannot say which, and `index()` below is the way to
    ask for one.
    """
    found = [page for page in pages() if page.name == name]
    if not found:
        raise FileNotFoundError(
            f"no page under {CONTENT} is named {name!r}; the site carries "
            f"{sorted(page.name for page in pages())}")
    if len(found) > 1:
        raise ValueError(f"{name!r} names {len(found)} pages "
                         f"({sorted(str(page.relative_to(CONTENT)) for page in found)}), so a lookup by "
                         f"file name cannot say which one a caller means")
    return found[0]


def section_of(name: str) -> str:
    """The section one page is served from, as its directory name - the half of a URL si#170 decided."""
    return chapter(name).parent.name


def index(section: str) -> Path:
    """One section's `_index.md`, named by the section rather than by a path.

    Raises on a section this site does not have, so a suite pointed at a name si#170 did not create says
    so instead of reading an empty page.
    """
    if section not in SECTIONS:
        raise ValueError(f"{section!r} is not a section of this site; it has {list(SECTIONS)}")
    found = CONTENT / section / "_index.md"
    if not found.is_file():
        raise FileNotFoundError(f"{found} is not a page, so section {section!r} has no framing text")
    return found


def url_dir(page: Path) -> Path:
    """The directory a page's own URL sits in, as a path in the content tree.

    `with-what/phases.md` is served at `with-what/phases/`, so `../rules/` written on it means
    `with-what/rules/` and not `rules/`. A section index is its own directory, so `what/_index.md` is
    served at `what/` and resolves one level higher than its siblings. So is a page in a directory of its own, `index.md`.
    """
    return page.parent if page.name in ("_index.md", "index.md") else page.parent / page.stem


def without_code(text: str) -> str:
    """The page with its fenced blocks removed.

    A transcript holds strings that LOOK like links and coordinates and are neither - Hugo renders none
    of them - so reading them as claims would make a checker rule on the wrong text.
    """
    return re.sub(r"^( *)```.*?^\1```", "", text, flags=re.S | re.M)      # indented too: a block inside a list item


# --- headings and their ids -----------------------------------------------------------------------------


def anchor(heading: str) -> str:
    """The id Hugo's markdown renderer gives a heading: inline code and emphasis dropped, lowercased,
    punctuation removed, spaces hyphenated.

    Derived rather than guessed: it was run over every internal link the site carries and all of them
    resolve, which is what makes it usable as a measure.
    """
    text = re.sub(r"[`*]", "", heading).strip().lower()
    text = re.sub(r"[^a-z0-9 _\-]", "", text)
    return re.sub(r"\s", "-", text)


def headings(page: Path) -> set[str]:
    """The heading ids one page offers, or a raised error if the page is not there."""
    if not page.is_file():
        raise FileNotFoundError(f"{page} is not a page, so its headings could not be read")
    return {anchor(match.group(1))
            for match in re.finditer(r"^#{1,6}\s+(.*?)\s*$", page.read_text(encoding="utf-8"), re.M)}


# --- the links ------------------------------------------------------------------------------------------


class Link(NamedTuple):
    """One internal reference: the page that writes it and the target as written.

    The page is carried with the target because the target alone cannot be resolved - `../examples/`
    means something different on every page that writes it.
    """

    page: Path
    target: str

    def __str__(self) -> str:
        return f"{self.page.relative_to(CONTENT)} -> {self.target}"


#: A markdown inline link's target. Whitespace ends it, which drops an optional title: `](x "y")`.
_MARKDOWN = re.compile(r"\]\(([^)\s]+)[^)]*\)")

#: A Hextra shortcode's target: `{{< card link="phases/" ... >}}`, `{{< hextra/feature-card link=... >}}`.
#: Written as `link="..."` in every shortcode this theme offers that points anywhere.
_SHORTCODE = re.compile(r'\blink="([^"]*)"')

#: What is not this site's to resolve.
_EXTERNAL = ("http://", "https://", "mailto:", "//")


def internal_links(page: Path) -> list[Link]:
    """Every reference on one page that points INTO this site - markdown links and theme shortcodes both.

    The shortcodes are not an afterthought: the two section indexes and the home page carry their whole
    navigation as `card link=` and nothing else, so a checker that read only markdown links would walk
    past a quarter of the site's references and report on a site whose front door it never opened.
    """
    body = without_code(page.read_text(encoding="utf-8"))
    found: list[Link] = []
    for pattern in (_MARKDOWN, _SHORTCODE):
        for match in pattern.finditer(body):
            target = match.group(1).strip()
            if not target or target.startswith(_EXTERNAL):
                continue
            found.append(Link(page=page, target=target))
    return found


def all_internal_links() -> list[Link]:
    """Every internal reference the site carries, in a stable order."""
    return [link for page in pages() for link in internal_links(page)]


def resolve(link: Link) -> Path | None:
    """The content file a link points at, or None when it points at nothing.

    None is the ONE ambiguous answer this module returns, and it is safe here because the caller does
    not have to tell it from "I did not look": every input is a link that was really written on a page
    that was really read, so None means exactly "no page under content/ is served at that URL".
    """
    path, _, _fragment = link.target.partition("#")
    if not path:
        return link.page                       # a bare '#anchor' is a link into the page it is written on
    resolved = (url_dir(link.page) / path).resolve()
    if not resolved.is_relative_to(CONTENT.resolve()):
        return None                            # a '../../..' that climbs out of the site is a dead link
    # A GENERATED page counts as present whether or not it has been built. That is si#67's decision, and
    # without it this function would answer differently depending on whether `build:cli-reference` had run -
    # the order-dependent verdict the checker exists to avoid. `generated_pages()` is what makes the
    # answer a statement about the SOURCES rather than about the state of the working tree.
    promised = generated_pages()
    for candidate in (resolved.with_suffix(".md"), resolved / "_index.md"):
        if candidate.is_file() or candidate in promised:
            return candidate
    static = CONTENT.parent.resolve() / "static" / resolved.relative_to(CONTENT.resolve())
    return static if static in generated_files() else None


def fragment_of(link: Link) -> str:
    """The `#anchor` part of a link, or an empty string."""
    return link.target.partition("#")[2]


# --- the pages that are generated rather than written ----------------------------------------------------


@functools.lru_cache(maxsize=1)
def generated_files() -> frozenset[Path]:
    """The files a command writes below `src/site/static/`, which Hugo serves as they are (si#1418): each is the `path:` of
    an artifact that a command `produces:`. Read from the manifest for the reason `generated_pages` gives."""
    data = ownmanifest.document()
    static = CONTENT.parent.resolve() / "static"
    parsed = manifest_mod.load(ownmanifest.TEXT, catalogue=catalogue_mod.load())
    made = {name for members in parsed.tasks.values() for spec in members.values() if isinstance(spec, work.Task)
            for names in spec.produces.values() for name in names}
    paths = {(ROOT / str(data["artifacts"][name]["path"])).resolve() for name in made if "path" in data["artifacts"][name]}
    return frozenset(path for path in paths if path.is_relative_to(static))


@functools.lru_cache(maxsize=1)
def generated_pages() -> frozenset[Path]:
    """The content pages this product's manifest GENERATES, as paths in the content tree.

    THIS IS si#67'S DECISION, and it is the whole reason the function exists. `src/site/content/with-what/
    commands.md` is written by `build:cli-reference` during the build and is gitignored, so a link checker
    that walked the built tree would be green or red DEPENDING ON WHETHER THE REFERENCE HAD BEEN BUILT -
    an outcome that says nothing, which is the one shape this repository refuses everywhere else. The
    other two ways out are worse: exempting the target by name puts a blind spot in the checker, and
    building the site first makes a unit suite depend on docker.

    So a generated target is checked against its SOURCE instead. The manifest is what promises the page:
    a command that instantiates one of `GENERATING_TASKS` and pins `output:` with `with:` is the
    declaration that the file will exist, and it is read here rather than remembered. Delete that
    command, rename the coordinate or move the output, and every link to `../commands/` or
    `../acceptance/` goes red with the reason - which is exactly what a link checker owes its reader, and
    what "exempt it" would never have said.
    """
    catalogue = catalogue_mod.load()
    missing = [task for task in GENERATING_TASKS if task not in catalogue.commands]
    if missing:
        raise ValueError(f"the catalogue carries no {missing}, so no generated page could be "
                         f"identified from the manifest")
    impls = {catalogue.commands[task]["impl"] for task in GENERATING_TASKS}
    parsed = manifest_mod.load(ownmanifest.TEXT, catalogue=catalogue)
    found: set[Path] = set()
    for members in parsed.tasks.values():
        for spec in members.values():
            output = (spec.with_.get(REFERENCE_OUTPUT)
                      if isinstance(spec, work.Task) and spec.impl in impls else None)
            if isinstance(output, str) and output:
                page = (ROOT / output).resolve()
                if page.is_relative_to(CONTENT.resolve()):
                    found.add(page)
    return frozenset(found)


# --- numbers, spelled the way this site spells them ------------------------------------------------------

#: The number words 0-999, built rather than listed (99 until si#686 took the catalogue past a hundred). The site spells its counts out in words, so a count
#: read off a source has to be spelled out too - and building them means the range cannot quietly run out
#: the way a hand-written list does at whatever number somebody stopped typing.
_ONES = ("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen "
         "sixteen seventeen eighteen nineteen").split()
_TENS = ("", "", "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety")


def number_word(number: int) -> str:
    """`24` -> `twenty-four`, `101` -> `one hundred and one`. Raises above 999, because a silent wrong answer is
    what this is about."""
    assert 0 <= number < 1000, f"no word for {number}"
    if number >= 100:
        hundreds, rest = divmod(number, 100)
        return f"{_ONES[hundreds]} hundred" + (f" and {number_word(rest)}" if rest else "")
    if number < 20:
        return _ONES[number]
    tens, ones = divmod(number, 10)
    return _TENS[tens] + (f"-{_ONES[ones]}" if ones else "")
