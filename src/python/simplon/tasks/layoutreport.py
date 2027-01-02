"""`support:layout` and `test:layout` - where a product's tree follows the directory template and where it declares
otherwise (si#936), over the whole repository since si#1366.

A REPORT AND A GATE OVER ONE SURVEY. `support:layout` shows the whole tree and exits 0 on every tree it could read.
`test:layout` is red while one file is neither where the template puts it nor declared in `layout:`, and every product's
CI runs it. Until si#1482 there was only the report, because products differ and a refusal would have become the
exemption list si#53 struck. The maintainer decided otherwise on 2027-01-01: a count nobody has to read stops going
down. What keeps the rule cheap is that a deviation is one line for a whole folder, which the gate's message writes out.

THE GATE JUDGES WHAT GIT TRACKS, so that its verdict is the same in a fresh checkout and after a build that left a file
lying about. An untracked file it would be red for is said, so that nobody learns it from CI after `git add`. Where it
cannot see the whole tree it is red: a part without a finding is not a tree without one.

THE FILES ARE GIT'S. What git ignores is no finding, and a file not yet added is one. In a checkout where git does not
answer there is no report and the rc is 1: "0 undeclared" would read as "nothing left to move". Without a checkout
only `src` and the tests directory are walked, and the last line says so.

EVERY FILE IS ACCOUNTED FOR ONCE, in this order: declared in `layout:` or by the launcher (the orchestrator block), in
the tests directory, in `src/`, on the root list (`simplon.layout`, the firn package), and otherwise outside.
Inside `src/adoc` a file that stands where no part of a document does is undeclared, with the place it belongs to (si#1396).
A path another section names, `website: source:` say, is not declared by that: the counter would reach zero while
nothing has moved.
"""
from __future__ import annotations

import fnmatch
import os
import posixpath
from collections import Counter
from collections.abc import Collection, Iterable, Mapping
from pathlib import Path
from typing import Literal, NamedTuple

from simplon.kernel import log
from simplon.manifest import context, layout, outputs
from simplon.model import layouttemplate
from simplon.tasks import gitops, launchers, testrun
from simplon.tasks.hostnative import FOREIGN

State = Literal["conformant", "declared", "undeclared"]

#: The only folders the template lets live directly under the top-level tests directory, besides a
#: reports directory the product has declared (the template itself writes reports under `build/`).
_SUITES = tuple(posixpath.basename(layouttemplate.PLACES[name]) for name in ("acceptance", "system", "integration"))
#: The two levels that stand with the component they test (si#450), and where that is.
_WITH_THE_COMPONENT = ("unit", "component")
_PARTS = ("tests", "pkg")

TEMPLATE = "src/<technology>/<project>"


class Finding(NamedTuple):
    path: str
    state: State
    detail: str
    #: The files behind the line; 0 where the line is not about files.
    files: int = 0


class Listing(NamedTuple):
    """The product's files, relative and posix, and why only `src` and the tests directory were read ("" when git
    answered for the whole tree)."""

    files: frozenset[str]
    partial: str = ""


def _within(path: str, ancestor: str) -> bool:
    """Whether `path` is `ancestor` or sits below it (both normalised, relative, posix)."""
    return path == ancestor or path.startswith(ancestor + "/")


def _walk(root: Path, tops: Iterable[str]) -> frozenset[str]:
    """The files below each of `tops` on disk, minus hidden names, `__pycache__` and `*.egg-info`, which are tool
    litter in every tree rather than structure."""
    found: set[str] = set()
    for top in tops:
        for folder, folders, names in os.walk(root / top):
            folders[:] = [f for f in folders
                          if not f.startswith(".") and f != "__pycache__" and not f.endswith(".egg-info")]
            found.update((Path(folder) / name).relative_to(root).as_posix() for name in names if name[0] != ".")
    return frozenset(found)


def listing(root: Path, tests: str, *, untracked: bool = True) -> Listing:
    """What git tracks and, with `untracked`, would track below `root` and is on disk; ValueError, with git's words, when `root` is in a
    checkout and git does not answer. A file moved without `git add` counts where it is now, not where it was."""
    if not any((folder / ".git").exists() for folder in (root, *root.parents)):
        return Listing(_walk(root, ("src", tests)), "this is no git checkout")
    others = ("--others", "--exclude-standard") if untracked else ()
    listed = gitops.git(root, "ls-files", "-z", "--cached", *others, without=FOREIGN)
    if not listed.ok:
        raise ValueError(f"`git ls-files` failed in {root} (rc {listed.rc}), so there is no count: {listed.err.strip()}")
    files = frozenset(name for name in listed.out.split("\0") if name and os.path.lexists(root / name))
    if not files:   # a product below a repository that ignores it: git answers, about nothing
        return Listing(_walk(root, ("src", tests)), "git lists no file here")
    return Listing(files)


def _on_root_list(path: str, product: str, build_root: str) -> bool:
    """Whether a tool looks for `path` where it stands (the root list of `simplon.layout`)."""
    prefix = build_root + "/" if build_root else ""
    entries = [entry.replace("{product}", product) for entry, _ in layouttemplate.ROOT_ENTRIES]
    return _stands_at(path, entries + [prefix + entry for entry, _ in layouttemplate.BUILD_ROOT_ENTRIES])


def _stands_at(path: str, entries: Iterable[str]) -> bool:
    """Whether the file `path` is one of `entries`, or below one that ends in `/`."""
    parts = path.split("/")
    for entry in entries:
        wanted = entry.rstrip("/").split("/")
        depth_fits = len(parts) > len(wanted) if entry.endswith("/") else len(parts) == len(wanted)
        if depth_fits and all(map(fnmatch.fnmatchcase, parts, wanted)):
            return True
    return False


def _component_of(base: str, folder: str) -> str:
    """The component the build file in `folder` marks: a project file in the tests or the packaging of a component
    (`<component>/tests/requirements.txt`, `<component>/pkg/nuget/x.csproj`) marks what they belong to."""
    parts = folder[len(base) + 1:].split("/")
    inside = next((n for n, part in enumerate(parts) if n and part in _PARTS), len(parts))
    return posixpath.join(base, *parts[:inside]) if parts != [""] else base


def _components(base: str, files: Collection[str], build_files: Collection[str], whole: bool) -> list[str]:
    """The components below `base`, a technology's folder: each topmost folder with a build file, at any depth, and
    the first folder below `base` for files that have none. `base` itself when it holds the build file, when `whole`
    says one project at the root owns it, or when it holds loose files only. How a component nests is not judged."""
    marked = sorted({_component_of(base, posixpath.dirname(f)) for f in files
                     if any(fnmatch.fnmatchcase(posixpath.basename(f), wanted) for wanted in build_files)})
    if whole or base in marked:
        return [base]
    found: list[str] = []
    for folder in marked:   # sorted, so a parent comes before what is below it
        if not any(_within(folder, top) for top in found):
            found.append(folder)
    first = {posixpath.join(base, f[len(base) + 1:].split("/")[0]) for f in files if "/" in f[len(base) + 1:]}
    found += [folder for folder in sorted(first) if not any(_within(top, folder) for top in found)]
    return found or [base]


_ADOC = "src/adoc"
_PICTURES = (".png", ".svg", ".jpg", ".jpeg", ".gif", ".webp")
_PLANTUML = (".puml", ".plantuml", ".iuml", ".pu")
#: The name of a chapter's folder, as the template writes it.
_CHAPTER = posixpath.basename(layouttemplate.DOCUMENT_PARTS["chapter"].rstrip("/"))
_DECISIONS = layouttemplate.DOCUMENT_PARTS["decisions"]
_TO_DECISIONS = f"expected in {posixpath.dirname(_DECISIONS)}/, one decision per file"

#: ISO 639-1, every two-letter language code: `ui` or `db` is none.
_LANGUAGES = frozenset(
    "aa ab ae af ak am an ar as av ay az ba be bg bh bi bm bn bo br bs ca ce ch co cr cs cu cv cy da de dv dz ee el en eo "
    "es et eu fa ff fi fj fo fr fy ga gd gl gn gu gv ha he hi ho hr ht hu hy hz ia id ie ig ii ik io is it iu ja jv ka kg "
    "ki kj kk kl km kn ko kr ks ku kv kw ky la lb lg li ln lo lt lu lv mg mh mi mk ml mn mr ms mt my na nb nd ne ng nl nn "
    "no nr nv ny oc oj om or os pa pi pl ps pt qu rm rn ro ru rw sa sc sd se sg si sk sl sm sn so sq sr ss st su sv sw ta "
    "te tg th ti tk tl tn to tr ts tt tw ty ug uk ur uz ve vi vo wa wo xh yi yo za zh zu".split())


def _part(key: str, document: str, language: str) -> str:
    """Where the part `key` of `document` stands. `language` is "" where there is one language."""
    return layouttemplate.DOCUMENT_PARTS[key].replace("{language}/", language and language + "/").replace(
        "{document}", document)


def _inside(files: Collection[str], folder: str) -> list[list[str]]:
    """The parts of each path below `folder`."""
    return [f[len(folder) + 1:].split("/") for f in files if f.startswith(folder + "/")]


def _loose(files: Collection[str], folder: str) -> list[str]:
    """The AsciiDoc files directly in `folder`, by path."""
    return sorted(f"{folder}/{parts[0]}" for parts in _inside(files, folder)
                  if len(parts) == 1 and parts[0].endswith(".adoc"))


def _chapters(files: Collection[str], folder: str) -> bool:
    return any(len(parts) > 1 and fnmatch.fnmatchcase(parts[0], _CHAPTER) for parts in _inside(files, folder))


def _holds_document(files: Collection[str], folder: str, document: str) -> bool:
    """Whether `folder` looks like `document` in one language: its entry, a numbered chapter or `images/` is in it. Where
    the folder above has neither a text nor a chapter, one text of another name is taken for the entry."""
    loose, above = _loose(files, folder), posixpath.dirname(folder)
    return (f"{folder}/{document}.adoc" in loose or _chapters(files, folder)
            or any(len(parts) > 1 and parts[0] == "images" for parts in _inside(files, folder))
            or len(loose) == 1 and not _loose(files, above) and not _chapters(files, above))


def _belongs(name: str, held: Collection[str], document: str, language: str) -> str:
    """Where `name`, a file or a folder of `document` that stands nowhere the template says, belongs by the files it
    holds."""
    if any(f.endswith(".adoc") for f in held):
        entry = _part("entry", document, language)
        if name == posixpath.basename(entry):
            return f"expected at {entry}"
        if name == posixpath.basename(posixpath.dirname(_DECISIONS)):
            return _TO_DECISIONS
        chapter = name.removesuffix(".adoc")
        numbered = fnmatch.fnmatchcase(name, _CHAPTER)
        return f"expected in {posixpath.dirname(entry)}/{chapter if numbered else '<nn>_' + chapter}/"
    if all(f.endswith(_PLANTUML) for f in held):
        return f"expected in {_part('diagrams', document, language)}"
    if name == "images" or all(f.lower().endswith(_PICTURES) for f in held):
        return f"expected in {_part('images', document, language)}"
    return f"expected in a chapter, {_part('images', document, language)} or {_part('diagrams', document, language)}"


def _entry(level: str, entry: str, files: Collection[str], own: Collection[str]) -> list[Finding]:
    """The findings on the entry of the document whose texts stand in the folder `level`: none where it is there or
    another text is declared for it, one text of another name is sent to its place, and else it is not there."""
    loose = _loose(files, level)
    if f"{level}/{posixpath.basename(entry)}" in loose or any(f not in own for f in loose):
        return []
    if len(loose) == 1:
        return [Finding(loose[0], "undeclared", f"expected at {entry}", 1)]
    return [Finding(f, "undeclared", f"no part of a document, and {entry} is not there", 1) for f in loose] + [
        Finding(entry, "undeclared", "the document's entry is not there")]


def _language_first(files: Collection[str], own: Collection[str], language: str) -> list[Finding]:
    """The findings on `src/adoc/<language>/<document>/`, a tree by language first."""
    found: dict[str, list[str]] = {}
    for f in own:
        found.setdefault("/".join(f.split("/")[:4]), []).append(f)
    lines = []
    for path, held in found.items():
        name = posixpath.basename(path)
        detail = f"expected with a document, in {_ADOC}/<document>/{language}/"
        if path not in held and any(f.endswith(".adoc") for f in held):
            detail = _TO_DECISIONS if path == f"{_ADOC}/{language}/adr" else (
                f"expected in {_ADOC}/{name}/{language}/, without {language}/ where there is one language")
        lines.append(Finding(path, "undeclared", detail, len(held)))
    return lines


def _documents(files: Collection[str], judged: Collection[str]) -> list[Finding]:
    """What of `judged`, the undeclared files below `src/adoc`, stands where no part of an AsciiDoc document does
    (si#1396), one line per file or folder, and each entry that is not there. `files` is the whole tree: a declared
    language is one all the same, and so is a declared entry."""
    found: list[Finding] = []
    for document in sorted({f.split("/")[2] for f in judged}):
        base = f"{_ADOC}/{document}"
        own = [f for f in judged if _within(f, base)]
        if base in own:
            stem = document.removesuffix(".adoc")
            found.append(Finding(base, "undeclared", f"expected at {_part('entry', stem, '')}" if stem != document
                                 else f"no document; one stands in {_ADOC}/<document>/", 1))
        elif _within(_DECISIONS, base):
            found += [Finding(f, "undeclared", f"expected at {_DECISIONS}, one decision per file", 1)
                      for f in own if not _stands_at(f, [_DECISIONS])]
        elif not any(f.endswith(".adoc") for f in files if _within(f, base)):
            found.append(Finding(base, "undeclared", f"no AsciiDoc document: it holds no {document}.adoc", len(own)))
        else:
            found += _document(files, own, document)
    return found


def _document(files: Collection[str], own: Collection[str], document: str) -> list[Finding]:
    """`_documents` for the folder `document`, whose undeclared files are `own`."""
    base = f"{_ADOC}/{document}"
    folders = sorted({parts[0] for parts in _inside(files, base) if len(parts) > 1})
    if document in _LANGUAGES and not _loose(files, base) and not _chapters(files, base) and any(
            _holds_document(files, f"{base}/{name}", name) for name in folders if name not in _LANGUAGES):
        return _language_first(files, own, document)

    languages = [name for name in folders if name in _LANGUAGES and _holds_document(files, f"{base}/{name}", document)]
    if len(languages) == 1 and _part("entry", document, "") in files:   # the first language has no folder yet
        languages = [name for name in languages if _part("entry", document, name) in files]
    elif len(languages) == 1:
        folder = f"{base}/{languages[0]}"
        found = _entry(folder, _part("entry", document, ""), files, own)
        named = {f.path for f in found}
        inside = [f for f in own if _within(f, folder) and f not in named]
        if inside:
            found.append(Finding(folder, "undeclared", f"one language has no folder of its own, expected in {base}/",
                                 len(inside)))
        return found + _strays([f for f in own if not _within(f, folder)], document, [])

    found = []
    for language in languages or [""]:
        entry = _part("entry", document, language)
        found += _entry(posixpath.dirname(entry), entry, files, own)
    named = {f.path for f in found}
    return found + _strays([f for f in own if f not in named], document, languages)


def _strays(own: Collection[str], document: str, languages: Collection[str]) -> list[Finding]:
    """One finding for each file or folder of `document` among `own` that is no part of it."""
    parts = [_part("diagrams", document, "")] + [_part(key, document, language) for language in languages or [""]
                                                 for key in ("entry", "chapter", "images")]
    stray: dict[tuple[str, str], list[str]] = {}
    for f in own:
        if not _stands_at(f, parts):
            names = f.split("/")[3:]
            language = names.pop(0) if names[0] in languages else ""
            stray.setdefault((posixpath.join(_ADOC, document, language, names[0]), language), []).append(f)
    return [Finding(path, "undeclared", _belongs(posixpath.basename(path), held, document,
                                                 language or ("<language>" if languages else "")), len(held))
            for (path, language), held in stray.items()]


def _outside(path: str) -> str:
    """The folder a file outside the template is counted under: at most two levels, and a root file itself."""
    parts = path.split("/")
    return "/".join(parts[:-1][:2]) or path


def survey(root: Path, files: Collection[str], lay: layout.Layout, output: str, reports: str, *,
           product: str, block: str = "") -> list[Finding]:
    """Every finding over `files`, sorted by path. `output` is the product's build output root, so a build directory
    that happens to sit under `src/` is not mistaken for a component; `reports` is the EFFECTIVE reports directory
    (an explicit `suites.reports` or the layout's), so a reports directory the product has said where it is, is not
    mistaken for a stray suite; `block` is the orchestrator block the launcher names. `root` is asked only whether a
    declared path is there: a build output is, and git does not list it."""
    found: list[Finding] = []

    def below(path: str) -> int:
        return sum(_within(f, path) for f in files)

    # 1. everything the manifest declares, with the template path it stands for, and the block the launcher declares
    templates = ((lay.projects, "src/{}"), (lay.project_tests, "src/{}/tests"), (lay.outputs, output + "/{}"))
    accounted = [posixpath.normpath(output)]
    if below(accounted[0]):   # committed output: rare, and said rather than passed over
        found.append(Finding(accounted[0], "declared", "build output", below(accounted[0])))
    for mapping, template in templates:
        for key, value in mapping.items():
            path = posixpath.normpath(value)
            accounted.append(path)
            found.append(Finding(path, "declared", template.format(key), below(path)))
            if not (root / path).exists():
                # build output legitimately does not exist in a fresh checkout; a source does not
                # get that excuse (si#936 ruling R7)
                found.append(Finding(path, "declared", "not built yet") if mapping is lay.outputs
                             else Finding(path, "undeclared", "declared but missing"))
    if block and not _within(block, "src/python"):
        accounted.append(block)
        found.append(Finding(block, "declared", f"{layouttemplate.PLACES['orchestrator']}, by the launcher", below(block)))
    rest = [f for f in files if not any(_within(f, path) for path in accounted)]

    # 2. the top-level tests directory: its suites, the declared reports, and files directly in it
    tests = posixpath.normpath(lay.tests)
    if tests != layout.DEFAULT_TESTS:
        found.append(Finding(tests, "declared", f"tests directory is not {layout.DEFAULT_TESTS}", below(tests)))
    declared_reports = posixpath.normpath(reports)
    stray: Counter[tuple[str, str]] = Counter()
    for f in (f for f in rest if _within(f, tests)):
        name, _, deeper = f[len(tests) + 1:].partition("/")
        if _within(f, declared_reports):
            continue
        if deeper and name not in _SUITES:
            stray[f"{tests}/{name}", "expected beside the component, in src/<technology>/<component>/tests"
                  if name in _WITH_THE_COMPONENT else f"not one of {', '.join(_SUITES)}"] += 1
    if _within(declared_reports, tests) and below(declared_reports):
        found.append(Finding(declared_reports, "declared", "reports", below(declared_reports)))
    rest = [f for f in rest if not _within(f, tests)]

    # 3. src/<technology>/, one line per component, and what stands beside the technologies
    for technology, build_files in layouttemplate.BUILD_FILES.items():
        base = f"src/{technology}"
        own = [f for f in rest if f.startswith(base + "/")]
        if own:
            whole = technology == "firn" and "firn.toml" in files
            deviating = _documents(files, own) if base == _ADOC else []
            found += [Finding(path, "conformant", TEMPLATE) for path in _components(base, own, build_files, whole)
                      if not any(_within(f.path, path) for f in deviating)]
            found += deviating
    for f in (f for f in rest if f.startswith("src/") and f != "src/README.md"):
        top = f.split("/")[1]
        if top not in layout.TECHNOLOGIES or f == f"src/{top}":
            stray[f"src/{top}", f"not {TEMPLATE}"] += 1

    # 4. everything else stands on the root list or outside
    for f in (f for f in rest if not f.startswith("src/")):
        if not _on_root_list(f, product, lay.build_root):
            stray[_outside(f), f"outside src, {tests} and the root list"] += 1

    found += [Finding(path, "undeclared", detail, count) for (path, detail), count in stray.items()]
    return sorted(set(found))


def _reports_dir(data: Mapping[str, object], lay: layout.Layout, source: str) -> str:
    """The effective reports directory, the answer `testrun` itself gives: with no `suites:` section, the
    layout's (`<output>/reports` for a templated product, `<tests>/reports` otherwise); with one, whatever
    `testrun.declared` reads. A `suites:` section it refuses is SAID, not swallowed - this is a report,
    so it still goes on, using an explicit `suites.reports` string when there is one."""
    fallback = (posixpath.join(outputs.declared(data, source), "reports") if lay.templated else lay.reports)
    section, blame, _ = context.section(data, "suites")
    if blame:
        return fallback
    try:
        return testrun.declared(data, source).reports
    except ValueError as refused:
        log.warn(f"{source}: the 'suites' section is refused ({refused}); the survey reads its "
                 f"reports directory without it")
        explicit = section.get("reports")
        return explicit if isinstance(explicit, str) and explicit.strip() else fallback


def _count(files: int) -> str:
    return f"{files} file" if files == 1 else f"{files} files"


class _Survey(NamedTuple):
    product: str
    lay: layout.Layout
    source: str
    findings: list[Finding]
    files: frozenset[str]
    partial: str


def _surveyed(who: str, *, untracked: bool) -> _Survey | None:
    """The survey of this product's tree; None, said, when git could not list it."""
    ctx = context.current()
    data = ctx.manifest_data()
    source = str(ctx.manifest_path)
    lay = layout.declared(data, source)
    reports = _reports_dir(data, lay, source)
    try:
        listed = listing(ctx.root, lay.tests, untracked=untracked)
    except ValueError as unread:
        log.error(str(unread))
        return None
    try:
        block = launchers.launcher_orch_dir(ctx.name, ctx.root, None, who=who)
    except ValueError as unread:
        log.warn(f"the orchestrator block is counted like any other folder: {unread}")
        block = ""
    return _Survey(ctx.name, lay, source, survey(ctx.root, listed.files, lay, outputs.declared(data, source), reports,
                                                 product=ctx.name, block=block), listed.files, listed.partial)


def report() -> int:
    """Print where this product's tree follows the directory template and where it declares otherwise; 1 only when git
    could not list the tree."""
    seen = _surveyed("support layout", untracked=True)
    if seen is None:
        return 1
    log.info(f"layout of {seen.product} (template {'on' if seen.lay.templated else 'off'})")
    for f in seen.findings:
        print(f"  {f.state:<11} {f.path}  ({f.detail}{', ' + _count(f.files) if f.files else ''})")
    counts = Counter(f.state for f in seen.findings)
    left = _count(sum(f.files for f in seen.findings if f.state == "undeclared"))
    where = f" in src and {seen.lay.tests}; the rest was not looked at, {seen.partial}" if seen.partial else ""
    print(f"{counts['conformant']} conformant, {counts['declared']} declared, "
          f"{counts['undeclared']} undeclared ({left}){where}")
    return 0


#: The technology a suffix belongs to, for the line the gate proposes where no build file says it.
_BY_SUFFIX = {".md": "markdown", ".adoc": "adoc", ".sh": "shell", ".py": "python", ".java": "java", ".firn": "firn",
              ".ts": "typescript", ".js": "typescript", ".cs": "dotnet", ".cpp": "cpp", ".h": "cpp"}


def _technology(files: Collection[str]) -> str:
    """The technology most likely to own `files`: the one whose build file is among them, else the one most suffixes name,
    else the placeholder a person fills in."""
    names = [posixpath.basename(f) for f in files]
    for technology, build_files in layouttemplate.BUILD_FILES.items():
        if any(fnmatch.fnmatchcase(name, wanted) for name in names for wanted in build_files):
            return technology
    named = Counter(_BY_SUFFIX[suffix] for name in names if (suffix := posixpath.splitext(name)[1]) in _BY_SUFFIX)
    return named.most_common(1)[0][0] if named else "<technology>"


def _key(path: str, files: Collection[str]) -> str:
    """The key of `layout: projects:` that declares `path` where it is."""
    own = path.removeprefix("src/")
    if own != path and own.split("/")[0] in layout.TECHNOLOGIES:
        return own
    return f"{_technology([f for f in files if _within(f, path)])}/{own}"


def _as_model(keys: Mapping[str, str]) -> str:
    """The entries `keys`, key to path, as a firn manifest writes them."""
    lines = ["layout typeOf Layout {", "  entry projects typeOf Value {"]
    for number, (key, path) in enumerate(keys.items(), 1):
        lines += [f"    entry kept{number} typeOf Value {{", f'      key = "{key}"', f'      text = "{path}"', "    }"]
    return "\n".join([*lines, "  }", "}"])


def _as_yaml(keys: Mapping[str, str]) -> str:
    return "\n".join(["layout:", "  projects:", *(f"    {key}: {path}" for key, path in keys.items())])


def _folders(paths: Iterable[str], seen: _Survey) -> list[str]:
    """`paths` without those another covers, and with those of one top folder replaced by that folder, where there are
    several and no file in it is in its place or declared: a tree of a hundred plugins is one line."""
    kept = {f.path for f in seen.findings if f.state != "undeclared"}
    wrong = set(paths)
    counted = Counter(path.split("/")[0] for path in wrong if "/" in path)

    def whole(top: str) -> bool:
        return (top not in ("src", posixpath.normpath(seen.lay.tests)) and not any(_within(path, top) for path in kept)
                and all(_outside(f) in wrong for f in seen.files if _within(f, top)))

    tops = {top for top, number in counted.items() if number > 1 and whole(top)}
    lines = {path.split("/")[0] if path.split("/")[0] in tops else path for path in wrong}
    return sorted(path for path in lines if not any(path != other and _within(path, other) for other in lines))


def check() -> int:
    """`test:layout`: 1 while a file git tracks is neither where the template puts it nor declared, or while the tree could
    not be read as a whole."""
    seen = _surveyed("test layout", untracked=False)
    if seen is None:
        return 1
    if seen.partial:
        log.error(f"test layout: the tree was not read as a whole, so there is no verdict: {seen.partial}")
        return 1
    wrong = [f for f in seen.findings if f.state == "undeclared"]
    everything = _surveyed("test layout", untracked=True)
    if everything is None:
        return 1
    named = {f.path for f in wrong}
    for f in everything.findings:
        if f.state == "undeclared" and f.path not in named:
            log.warn(f"{f.path} is not tracked by git yet; once it is, this check is red for it: {f.detail}")
    if not wrong:
        log.ok(f"test layout: every one of the {_count(len(seen.files))} git tracks is where the template or `layout:` says")
        return 0
    log.error(f"test layout: {_count(sum(f.files for f in wrong))} neither where the directory template puts them nor "
              f"declared in `layout:` of the manifest:")
    for f in wrong:
        log.error(f"  {f.path}{f' ({_count(f.files)})' if f.files else ''}: {f.detail}")
    movable = _folders((f.path for f in wrong if f.files), seen)
    if movable:
        log.error("Move each to its place, or declare it where it is, one line for a folder. These lines declare all of them:")
        keys = {_key(path, seen.files): path for path in movable}
        print(_as_model(keys) if context.current().from_model() else _as_yaml(keys))
    return 1
