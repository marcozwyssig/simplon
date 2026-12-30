"""`test:plantuml` - every PlantUML diagram in the tree renders, and one that does not is named (si#1328).

WHAT IS CHECKED: every `.puml` file and every `[plantuml...]` block of an `.adoc` file below `cwd`. The command cuts the
diagrams out itself instead of handing PlantUML the files, measured on plantuml/plantuml 1.2026.10: PlantUML passes
over a block without `@startuml` (which AsciiDoc renders), and two diagrams of one `@startuml` name overwrite each
other's image, so neither can be counted. Each diagram becomes a file of its own, and its images are named after it.

THE IMAGES ARE THE EVIDENCE, NOT THE EXIT CODE. PlantUML ends 0 when it could not write an image (measured on an
output directory it may not write to), so a diagram counts as rendered only when its image is there and PlantUML
named no error in it. Every diagram handed over is accounted for, and any other rc than 0 and 200 is no verdict.

A BLOCK THAT NEVER CLOSES is a finding of its own, at the line of the block. AsciiDoc closes a block at a line equal
to the one that opened it, so `....` ended by `...` runs into the next `....`, which is the NEXT diagram's opening
line. A `[plantuml]` line right above a delimiter is therefore read as a new block. (A block without `@startuml`
whose last line is a component spelt exactly `[plantuml]` is misread by that rule.)

`!include` WORKS AS IN PLACE. PlantUML resolves a relative path against the directory of the file that says it, so
each diagram is staged in a mirror of its own directory, where every other entry is a symlink to the real one: `../`,
a name from a variable, a nested include and a relative image all resolve. `<library/...>` comes from the image; a
URL needs a `network`, which is `none` unless the manifest names one. Of an error in an included file PlantUML names
that file, spelt as its `!include` line spells it, and not the diagram; the diagram is then known by its missing image.

READS STAY BELOW THE PRODUCT ROOT, links resolved. A source file, an AsciiDoc `include::` or an `!include` that leads
elsewhere is a finding with file and line. What only PlantUML can see (a name from a variable, a nested include) its
own security profile holds to the same root: ALLOWLIST with the root as its one path, or INTERNET, the same plus
http(s), when a `network` is named. Measured: both resolve every relative include the default profile does. The
container gets none of the environment the launcher passes on. Staging writes new files only: it never writes to a
name that is there already.

WHAT PLANTUML DOES NOT CALL AN ERROR, and this cannot find: an edge to an alias nobody defined (it draws a new
element), an image it cannot load (it draws "Cannot decode"), broken JSON in `@startjson` (it draws a sentence).
"""
from __future__ import annotations

import os
import re
import shutil
import sys
import tempfile
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import typer

from simplon.adapters import docker
from simplon.kernel import log
from simplon.manifest import context, outputs
from simplon.tasks import toolchain

COORDINATE = "test:plantuml"
#: Seconds the container may run when the command names no `timeout`; the pull of a missing image counts. Measured on
#: 2026-12-23: cleon-firn's arc42-sample, the largest set at hand, takes about 2 s.
TIMEOUT = 300
#: The network the container joins when the command names none.
NETWORK = "none"
#: Where the diagrams are staged, under the output root; each run has a directory of its own there.
STAGE = "plantuml"
_WORKDIR = "/workspace"
#: PlantUML's rc for "some diagram has an error". 0 and this are the only ones that say anything about diagrams.
_ERRORS = 200

#: `[plantuml]`, `[plantuml, name, svg]`, `["plantuml", ...]`, `[plantuml#id.role]`, also as an AsciiDoc table cell.
_BLOCK = re.compile(r'^(?:[^\s|\[]*\|\s*)?\[\s*"?plantuml"?\s*(?:[,#.%].*)?\]\s*$')
#: What opens a block that asciidoctor-diagram takes a diagram from: listing, literal, open.
_OPENS = re.compile(r"^(?:-{4,}|\.{4,}|--)\s*$")
#: What may stand between the block line and its delimiter: another attribute line, a title, a comment, nothing.
_BETWEEN = re.compile(r"^(?:\[.*\]|\.[^\s.].*|//(?!/).*|)\s*$")
#: A block whose content is text to AsciiDoc: listing, literal, passthrough, comment, fence.
_VERBATIM = re.compile(r"^(?:-{4,}|\.{4,}|\+{4,}|/{4,}|```.*)\s*$")
_DIRECTIVE = re.compile(r"^(?:include|ifdef|ifndef|ifeval|endif)::")
_INCLUDE = re.compile(r"^include::([^\[{]+)\[\]\s*$")
#: A PlantUML include of a file whose name is written out: no `<library>`, no URL, no variable or function in it.
_PLANTUML_INCLUDE = re.compile(r"^\s*!include(?:_many|_once|sub)?\s+(?!<|https?://)([^$%]+?)\s*$")
#: PlantUML takes a start line behind comment characters as well (measured: `' @startuml`).
_START = re.compile(r"^([^\w@]*@start[a-z0-9]+)")
_END = re.compile(r"^[^\w@]*@end[a-z0-9]+")
#: One error as `-stdrpt:2` prints it: the bare name of a file handed over, or an included file
#: as its `!include` spells it.
_ERROR = re.compile(r"^(?P<file>.+?):(?P<line>\d+):error:(?P<message>.*)$")


@dataclass(frozen=True)
class Line:
    """One line of a diagram and where it stands."""
    text: str
    file: Path
    number: int


@dataclass(frozen=True)
class Diagram:
    """One diagram, from its `@start` to its `@end` line. `number` is the line it is known by in `file`: the block
    line in an `.adoc`, the `@start` line in a `.puml`."""
    file: Path
    number: int
    lines: list[Line]


@dataclass(frozen=True)
class Finding:
    file: Path
    number: int
    message: str


@dataclass(frozen=True)
class Note:
    """Something passed over, said and not red."""
    file: Path
    number: int
    message: str


Cut = Diagram | Finding | Note
_OUTSIDE = "it leads out of the product root, and no file there is read"


def outside(path: Path, root: Path) -> bool:
    """Whether `path`, every link resolved, is not below the product root."""
    return not path.resolve().is_relative_to(root.resolve())


def _read(path: Path) -> list[Line]:
    return [Line(text, path, n) for n, text in enumerate(path.read_text(encoding="utf-8-sig").split("\n"), 1)]


def cut_puml(path: Path) -> Iterator[Cut]:
    """The diagrams of a `.puml` file. One without any is what other diagrams include, so it is noted, not red."""
    found = False
    for each in _split(_read(path), None):
        found = True
        yield each
    if not found:
        yield Note(path, 1, "holds no @start line, so it is no diagram of its own")


def _split(lines: list[Line], block: Line | None) -> Iterator[Diagram | Finding]:
    """Each `@start` to `@end` run in `lines`, known by `block` or else by its own first line."""
    begun: list[Line] = []
    for line in [*lines, None]:
        start = _START.match(line.text) if line else None
        if begun and (line is None or start):
            at = begun[0]
            yield Finding(at.file, at.number, f"`{at.text.strip()}` is never closed by its @end line")
            begun = []
        if line is None:
            return
        if start:
            # The name is dropped: PlantUML would name the image after it.
            begun = [Line(start.group(1), line.file, line.number)]
        elif begun:
            begun.append(line)
            if _END.match(line.text):
                at = block or begun[0]
                if any(each.text.strip() for each in begun[1:-1]):
                    yield Diagram(at.file, at.number, begun)
                else:
                    yield Finding(at.file, at.number, "the diagram is empty")
                begun = []


def cut_adoc(path: Path, root: Path) -> Iterator[Cut]:
    """The diagrams of the `[plantuml...]` blocks of an `.adoc` file."""
    lines = _read(path)
    at = 0
    while at < len(lines):
        line = lines[at]
        if not _BLOCK.match(line.text):
            end = _verbatim_end(lines, at)
            for each in lines[at:end]:
                if _BLOCK.match(each.text):
                    yield Note(path, each.number, f"this [plantuml] line is text of the block opened on line "
                                                  f"{line.number}, so it is no diagram")
            at = end + 1
            continue
        opened = _opening(lines, at)
        if opened is None:
            yield Finding(path, line.number, "no `----`, `....` or `--` line follows this [plantuml] line, so there is "
                                             "no block to read a diagram from")
            at += 1
            continue
        delimiter = lines[opened].text.rstrip()
        close = _closing(lines, opened, diagram=True)
        if close is None:
            yield Finding(path, line.number, f"the [plantuml] block opened here never closes: no line `{delimiter}` "
                                             f"ends it{_near_miss(lines, opened)}")
            at = opened + 1
            continue
        yield from _block(line, lines[opened + 1:close], root)
        at = close + 1


def _opening(lines: list[Line], block: int) -> int | None:
    """The index of the delimiter that opens the block of the `[plantuml]` line at `block`."""
    for at in range(block + 1, len(lines)):
        if _OPENS.match(lines[at].text):
            return at
        if not _BETWEEN.match(lines[at].text):
            return None
    return None


def _closing(lines: list[Line], opened: int, diagram: bool) -> int | None:
    """The index of the line that ends the block opened at `opened`, or None when the file ends first or a new
    `[plantuml]` block opens: with the same delimiter always, with any in a `diagram`. (A listing about AsciiDoc may
    show a whole block inside.)"""
    delimiter = lines[opened].text.rstrip()
    if delimiter.startswith("```"):
        delimiter = "```"
    for at in range(opened + 1, len(lines)):
        text = lines[at].text.rstrip()
        if (diagram or text == delimiter) and _OPENS.match(text) and _BLOCK.match(lines[at - 1].text):
            return None
        if text == delimiter:
            return at
    return None


def _near_miss(lines: list[Line], opened: int) -> str:
    """The first line made of the delimiter's character in another length, which is what usually went wrong."""
    delimiter = lines[opened].text.rstrip()
    for line in lines[opened + 1:]:
        text = line.text.rstrip()
        if _BLOCK.match(text):
            return ""
        if len(text) > 1 and text != delimiter and set(text) == {delimiter[0]}:
            return f" (line {line.number} is `{text}`)"
    return ""


def _verbatim_end(lines: list[Line], at: int) -> int:
    """The index of the line that ends the verbatim block opened at `at`, or `at` itself when none opens there. One
    that never closes is passed line by line: nothing below it may disappear."""
    text = lines[at].text.rstrip()
    if not _VERBATIM.match(text):
        return at
    above = lines[at - 1].text.rstrip() if at else ""
    if text[0] in "-+" and re.match(r"\w", above) and abs(len(above) - len(text)) <= 1:
        return at                       # a two-line title: `Test` underlined with `----`
    end = _closing(lines, at, diagram=False)
    return at if end is None else end


def _block(block: Line, body: list[Line], root: Path) -> Iterator[Diagram | Finding]:
    """The diagram (or the diagrams) of one block, a file it takes in with `include::` put in its place."""
    lines: list[Line] = []
    for line in body:
        if not _DIRECTIVE.match(line.text):
            lines.append(line)
            continue
        target = _INCLUDE.match(line.text)
        included = line.file.parent / target.group(1) if target else None
        if included is None or outside(included, root) or not included.is_file():
            yield Finding(line.file, line.number, f"`{line.text.strip()}` in a [plantuml] block: "
                          + (_OUTSIDE if included and outside(included, root) else
                             "no such file" if included else "this command resolves `include::<path>[]` and no other "
                                                             "AsciiDoc directive")
                          + f", so the diagram of the block on line {block.number} is not checked")
            return
        try:
            lines += _read(included)
        except (OSError, UnicodeDecodeError) as unread:
            yield Finding(line.file, line.number, f"`{line.text.strip()}` cannot be read: {unread}")
            return
    if not any(_START.match(line.text) for line in lines):
        if any(line.text.strip() for line in lines):
            lines = [Line("@startuml", block.file, block.number), *lines, Line("@enduml", block.file, block.number)]
        else:
            yield Finding(block.file, block.number, "the diagram is empty")
            return
    yield from _split(lines, block)


def sources(base: Path, skipped: set[Path]) -> Iterator[Path]:
    """Every `.puml` and `.adoc` file below `base`, sorted: hidden directories and `skipped` are not entered, a
    symlinked directory neither. A directory that cannot be read raises `OSError`."""
    def fail(error: OSError) -> None:
        raise error
    for top, directories, files in os.walk(base, onerror=fail):
        directories[:] = sorted(d for d in directories if not d.startswith(".") and Path(top, d) not in skipped)
        yield from (Path(top, name) for name in sorted(files) if name.endswith((".puml", ".adoc")))


def includes_outside(diagram: Diagram, root: Path) -> Iterator[Finding]:
    """A finding for each `!include` in `diagram` that names a file which is not below the product root. PlantUML
    resolves the name against the directory of the file the diagram stands in; `file!part` names a part of a file."""
    for line in diagram.lines:
        named = _PLANTUML_INCLUDE.match(line.text)
        if named and outside(diagram.file.parent / named[1].partition("!")[0], root):
            yield Finding(line.file, line.number, f"`{line.text.strip()}`: {_OUTSIDE}, so the diagram on line "
                                                  f"{diagram.number} is not checked")


def stage(diagrams: list[Diagram], root: Path, mirror: Path, run: str) -> dict[str, Diagram]:
    """Write each diagram to a file of its own in the mirror of its directory, and return them by path relative to
    `mirror`. The files are named after the `run`, and each is created new: a name that is there raises
    `FileExistsError`, so a link in the mirror is never written through. In every mirrored directory the other
    entries are relative symlinks to the real ones, so what a diagram names by a relative path is found from there as
    from its own place."""
    parents = {d.file.parent.relative_to(root) for d in diagrams}
    mirrored = {each for parent in parents for each in (parent, *parent.parents)}
    for directory in sorted(mirrored):
        (mirror / directory).mkdir(parents=True, exist_ok=True)
    for directory in mirrored:
        here = mirror / directory
        for entry in os.listdir(root / directory):
            if directory / entry not in mirrored:
                (here / entry).symlink_to(os.path.relpath(root / directory / entry, here))
    staged: dict[str, Diagram] = {}
    for n, diagram in enumerate(diagrams, 1):
        name = (diagram.file.parent.relative_to(root) / f"simplon-{run}-{n:05d}.puml").as_posix()
        with (mirror / name).open("x", encoding="utf-8") as file:
            file.write("\n".join(line.text for line in diagram.lines) + "\n")
        staged[name] = diagram
    return staged


def judge(staged: dict[str, Diagram], images: set[str], printed: str, root: Path) -> tuple[list[Finding], list[str]]:
    """What PlantUML said of each staged diagram: a finding per diagram that did not render, and the lines that name
    none. `images` are the names of the files it wrote, without suffix."""
    by_name = {Path(name).name: diagram for name, diagram in staged.items()}
    named: dict[str, Finding] = {}
    included: list[str] = []
    rest: list[str] = []
    for text in printed.splitlines():
        error = _ERROR.match(text)
        diagram = by_name.get(Path(error["file"]).name) if error else None
        if error and diagram:
            line = diagram.lines[min(max(int(error["line"]), 1), len(diagram.lines)) - 1]
            block = f" (the block on line {diagram.number})" if diagram.file.suffix == ".adoc" else ""
            within = "" if line.file == diagram.file else f" (in the diagram of {_shown(diagram.file, root)})"
            named[Path(error["file"]).name] = Finding(line.file, line.number, error["message"].strip() + block + within)
        elif error:
            included.append(f"{error['file']}:{error['line']}: {error['message'].strip()}")
        elif text.strip():
            rest.append(text)
    errors = sorted(set(included))
    why = (f"PlantUML refused it for an error in an included file{', one of' if len(errors) > 1 else ''}: "
           + "; ".join(errors) if included else "PlantUML wrote no image of it and named no error")
    findings = []
    for name, diagram in by_name.items():
        if name in named:
            findings.append(named[name])
        elif Path(name).stem not in images:
            findings.append(Finding(diagram.file, diagram.number, why))
    return findings, rest


def _shown(path: Path, root: Path) -> str:
    return Path(os.path.relpath(path, root)).as_posix()


def _say(findings: list[Finding], root: Path) -> None:
    for each in findings:
        print(f"{_shown(each.file, root)}:{each.number}: {each.message}", file=sys.stderr)


def check(ctx: typer.Context, image: str = "", cwd: str | None = None, network: str | None = None,
          timeout: int = TIMEOUT) -> int:
    """Render every PlantUML diagram below `cwd` in the pinned `image`, and name each one that does not render.

    0 only when there is a diagram and all of them rendered. No diagram, a container that did not start, one past its
    `timeout` and a PlantUML that said nothing about the diagrams are each red, and each says which it is."""
    where = ctx.command_path or COORDINATE
    if timeout <= 0:
        log.error(f"{where}: `timeout: {timeout}` is no limit, and a run without one has no verdict; give `timeout:` "
                  f"in seconds, greater than 0, or leave it out for {TIMEOUT}")
        return 1
    root = context.current().root
    base = root / toolchain._cwd(cwd, where)
    if not base.is_dir() or outside(base, root):
        log.error(f"{where}: `cwd: {cwd}` is no directory below {root}")
        return 1
    work = outputs.root() / STAGE
    diagrams: list[Diagram] = []
    findings: list[Finding] = []
    files = 0
    try:
        for path in sources(base, {outputs.root(), work}):
            files += 1
            if outside(path, root):
                findings.append(Finding(path, 1, f"{_OUTSIDE}, so its diagrams are not checked"))
                continue
            try:
                cut = list(cut_puml(path) if path.suffix == ".puml" else cut_adoc(path, root))
            except (OSError, UnicodeDecodeError) as unread:
                findings.append(Finding(path, 1, f"cannot be read, so its diagrams are not checked: {unread}"))
                continue
            for each in cut:
                if isinstance(each, Diagram):
                    led_out = list(includes_outside(each, root))
                    findings += led_out
                    diagrams += [] if led_out else [each]
                elif isinstance(each, Finding):
                    findings.append(each)
                else:
                    print(f"{_shown(each.file, root)}:{each.number}: {each.message}")
    except OSError as unread:
        log.error(f"{where}: cannot look for diagrams below {cwd or '.'}: {unread}")
        return 1
    _say(findings, root)
    if not diagrams:
        log.error(f"{where}: " + (f"{len(findings)} finding(s) above, and no diagram left to render" if findings else
                                  f"no diagram found: {files} .puml and .adoc file(s) below {cwd or '.'} and no "
                                  "@startuml or [plantuml] block in them, so nothing was checked"))
        return 1
    fault = docker.ownership_fault([outputs.root()], root)
    if fault:
        log.error(fault)
        return 1
    work.mkdir(parents=True, exist_ok=True)
    run = Path(tempfile.mkdtemp(dir=work))
    try:
        drawn = run / "images"
        drawn.mkdir()
        staged = stage(diagrams, root, run / "tree", run.name)
        inside = outputs.in_container(_WORKDIR, STAGE, run.name)
        got = toolchain.invocation(
            where, image=image, workdir=_WORKDIR, caches=None, network=network or NETWORK, cwd=None, extra=[],
            env={"PLANTUML_SECURITY_PROFILE": "ALLOWLIST" if (network or NETWORK) == NETWORK else "INTERNET",
                 "PLANTUML_ALLOWLIST_PATH": _WORKDIR}, launcher_env=False,
            argv=["-charset", "UTF-8", "-tsvg", "-stdrpt:2", "--no-error-image", "-o", f"{inside}/images",
                  *(f"{inside}/tree/{name}" for name in staged)])
        if got is None:
            return 1
        result = docker.run_container(*got, capture=True, timeout=timeout)
        printed = f"{result.out}\n{result.err}"
        if result.timed_out:
            log.error(f"{where}: PlantUML did not finish within {timeout} s and was stopped; the run has no verdict. "
                      "Find what hangs, or raise `timeout:`")
            return 1
        if result.rc not in (0, _ERRORS):
            print(printed.strip(), file=sys.stderr)
            log.error(f"{where}: the container ended with rc {result.rc}, which is no verdict on the diagrams (0 and "
                      f"{_ERRORS} are); what it printed is above")
            return 1
        failed, rest = judge(staged, {each.stem for each in drawn.iterdir()}, printed, root)
    finally:
        shutil.rmtree(run, ignore_errors=True)
    if rest:
        print("\n".join(rest), file=sys.stderr)
    _say(failed, root)
    rendered = len(diagrams) - len(failed)
    if findings or failed:
        log.error(f"{where}: {rendered} diagram(s) rendered, {len(failed)} did not"
                  + (f", and {len(findings)} could not be cut out of their file to be rendered" if findings else "")
                  + "; each is named above")
        return 1
    if result.rc != 0:
        log.error(f"{where}: every diagram has its image, but PlantUML ended with rc {result.rc}, an error it did not "
                  "name (simplon's verdict, rc 1)")
        return 1
    print(f"{where}: all {rendered} diagram(s) rendered, from {files} file(s)")
    return 0
