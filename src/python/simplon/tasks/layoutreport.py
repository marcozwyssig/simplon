"""`support:layout` - where a product's tree follows the directory template and where it declares otherwise
(si#936), over the whole repository since si#1366.

A REPORT, NOT A GATE. Nothing in this kernel refuses a tree (the section's own premise, `manifest.layout`):
products differ, and a refusal would turn the report into the exemption list si#53 struck. The command
states what it finds and exits 0 on every tree it could read, so a product can run it in CI as a migration
counter - the number of undeclared FILES, on the last line, is the work left - without it ever failing a build.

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
_SUITES = tuple(posixpath.basename(layouttemplate.PLACES[name]) for name in ("acceptance", "system"))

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


def listing(root: Path, tests: str) -> Listing:
    """What git tracks or would track below `root` and is on disk; ValueError, with git's words, when `root` is in a
    checkout and git does not answer. A file moved without `git add` counts where it is now, not where it was."""
    if not any((folder / ".git").exists() for folder in (root, *root.parents)):
        return Listing(_walk(root, ("src", tests)), "this is no git checkout")
    listed = gitops.git(root, "ls-files", "-z", "--cached", "--others", "--exclude-standard", without=FOREIGN)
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


def _components(base: str, files: Collection[str], build_files: Collection[str], whole: bool) -> list[str]:
    """The components below `base`, a technology's folder: each topmost folder with a build file, at any depth, and
    the first folder below `base` for files that have none. `base` itself when it holds the build file, when `whole`
    says one project at the root owns it, or when it holds loose files only. How a component nests is not judged."""
    marked = sorted({posixpath.dirname(f) for f in files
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


def _part(key: str, document: str, language: str) -> str:
    """Where the part `key` of `document` stands. `language` is "" where there is one language."""
    return layouttemplate.DOCUMENT_PARTS[key].replace("{language}/", language and language + "/").replace(
        "{document}", document)


def _belongs(name: str, held: Collection[str], document: str, language: str) -> str:
    """Where `name`, a file or a folder of `document` that stands nowhere the template says, belongs by the files it
    holds."""
    if any(f.endswith(".adoc") for f in held):
        entry = _part("entry", document, language)
        if name == posixpath.basename(entry):
            return f"expected at {entry}"
        chapter = name.removesuffix(".adoc")
        numbered = fnmatch.fnmatchcase(name, "[0-9]*_*")
        return f"expected in {posixpath.dirname(entry)}/{chapter if numbered else '<nn>_' + chapter}/"
    if all(f.endswith(_PLANTUML) for f in held):
        return f"expected in {_part('diagrams', document, language)}"
    if name == "images" or all(f.lower().endswith(_PICTURES) for f in held):
        return f"expected in {_part('images', document, language)}"
    return f"expected in a chapter, {_part('images', document, language)} or {_part('diagrams', document, language)}"


def _documents(files: Collection[str], judged: Collection[str]) -> list[Finding]:
    """What of `judged`, the undeclared files below `src/adoc`, stands where no part of an AsciiDoc document does
    (si#1396), one line per file or folder, and each entry that is not there. `files` is the whole tree: a declared
    language is one all the same, and so is a declared entry."""
    found: list[Finding] = []
    decisions = layouttemplate.DOCUMENT_PARTS["decisions"]
    for document in sorted({f.split("/")[2] for f in judged}):
        base = f"{_ADOC}/{document}"
        own = [f for f in judged if _within(f, base)]
        if base in own:
            stem = document.removesuffix(".adoc")
            found.append(Finding(base, "undeclared", f"expected at {_part('entry', stem, '')}" if stem != document
                                 else f"no document; one stands in {_ADOC}/<document>/", 1))
            continue
        if _within(decisions, base):
            found += [Finding(f, "undeclared", f"expected at {decisions}, one decision per file", 1)
                      for f in own if not _stands_at(f, [decisions])]
            continue
        texts = [f for f in files if _within(f, base) and f.endswith(".adoc")]
        if not texts:
            found.append(Finding(base, "undeclared", f"no AsciiDoc document: it holds no {document}.adoc", len(own)))
            continue
        languages = sorted({f.split("/")[3] for f in texts if _stands_at(f, [_part("language", document, "")])})
        if len(languages) == 1:
            single = [f for f in own if _within(f, f"{base}/{languages[0]}")]
            if single:
                found.append(Finding(f"{base}/{languages[0]}", "undeclared",
                                     f"one language has no folder of its own, expected in {base}/", len(single)))
            own = [f for f in own if f not in single]
        several = languages if len(languages) > 1 else [""]
        parts = [_part("diagrams", document, "")] + [_part(key, document, language) for language in several
                                                     for key in ("entry", "chapter", "images")]
        stray: dict[tuple[str, str], list[str]] = {}
        for f in own:
            if not _stands_at(f, parts):
                names = f.split("/")[3:]
                language = names.pop(0) if several[0] and names[0] in several else ""
                stray.setdefault((posixpath.join(base, language, names[0]), language), []).append(f)
        for (path, language), held in stray.items():
            found.append(Finding(path, "undeclared", _belongs(posixpath.basename(path), held, document,
                                                              language or (several[0] and "<language>")), len(held)))
        for language in several if len(languages) != 1 else []:
            entry = _part("entry", document, language)
            if not any(posixpath.dirname(f) == posixpath.dirname(entry) for f in texts):
                found.append(Finding(entry, "undeclared", "the document's entry is not there"))
    return found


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
            stray[f"{tests}/{name}", f"not one of {', '.join(_SUITES)}"] += 1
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


def report() -> int:
    """Print where this product's tree follows the directory template and where it declares otherwise; 1 only when git
    could not list the tree."""
    ctx = context.current()
    data = ctx.manifest_data()
    lay = layout.declared(data, str(ctx.manifest_path))
    reports = _reports_dir(data, lay, str(ctx.manifest_path))
    try:
        listed = listing(ctx.root, lay.tests)
    except ValueError as unread:
        log.error(str(unread))
        return 1
    try:
        block = launchers.launcher_orch_dir(ctx.name, ctx.root, None, who="support layout")
    except ValueError as unread:
        log.warn(f"the orchestrator block is counted like any other folder: {unread}")
        block = ""
    findings = survey(ctx.root, listed.files, lay, outputs.declared(data, str(ctx.manifest_path)), reports,
                      product=ctx.name, block=block)
    log.info(f"layout of {ctx.name} (template {'on' if lay.templated else 'off'})")
    for f in findings:
        print(f"  {f.state:<11} {f.path}  ({f.detail}{', ' + _count(f.files) if f.files else ''})")
    counts = Counter(f.state for f in findings)
    left = _count(sum(f.files for f in findings if f.state == "undeclared"))
    where = f" in src and {lay.tests}; the rest was not looked at, {listed.partial}" if listed.partial else ""
    print(f"{counts['conformant']} conformant, {counts['declared']} declared, "
          f"{counts['undeclared']} undeclared ({left}){where}")
    return 0
