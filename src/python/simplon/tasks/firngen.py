"""`build:model` (si#400 4b): run `firn gen` over a product's firn project, and refuse what firn only warns about.

firn v0.1.0 answers rc 0 when it KEEPS a file no template produces any more (W301) and when it appends a
protected region a template no longer produces (W300) - measured in the part 4 spec. The kept file still
defines a command class with a live KEY, so after a rename two classes carry one coordinate: green, and wrong.
`gen --format=json` names both in `diagnostics[].code`, and this reads it (spec decision 6).

It also does what `build model` did by hand-typed lists until 4b: firn v0.1.0 wrote every file 0600, so each
file firn reports is made 0644. The list is firn's own report, so it cannot go stale.

WHAT WENT, AND WHY (si#568, decided by Marco 2026-11-04). Until then this also refused a file holding only
firn's id line and every file firn reported DELETED. Since firn#966 (in docs/04 from v0.2.0 on) firn writes
no file whose template reported an error (rc 1), and refuses a run that would delete every file of a target
(E315, rc 1); an id line alone is now what a template with an empty body legitimately writes, and a partial
deletion is a regeneration firn names. Both refusals had become stricter second sources, measured by firn's
own session against its v0.5.0 tag; W300/W301 had not (rc 0 in firn), so they stay.

RCs (si#568 decisions 2, 5, 6): firn's code reaches the caller unchanged, including when its output is not
the JSON report (a usage text on 2, a product binary's registry refusal on 6). A red verdict that is the
kernel's own - firn said 0 - is 4 for W300/W301 ("output not current" in substance) and 1 for a run that
produced nothing or reported a file that is not there, and its line says the verdict is simplon's.
"""
import json
import os
import posixpath
import re
import shlex
import sys
import tomllib
import zipfile
from pathlib import Path
from typing import NamedTuple

import typer

from simplon.adapters import docker, hostpath
from simplon.kernel import log
from simplon.kernel.run import Result
from simplon.manifest import context
from simplon.model.work import Task
from simplon.tasks import firnscreen, imagefile, toolchain

#: firn's diagnostics that leave a file behind with rc 0 (docs/04 §2.5; still rc 0 in v0.5.0).
#: W301 (and the `kept` list below) stays for a product that pins firn older than v0.3.0 (si#645, Marco
#: 2026-11-13). From v0.3.0 on firn reports a renamed command's old file itself as W305 and exits 4 (measured on
#: v0.3.0..v0.11.0 and v0.21.0). Retire W301 here once no reachable manifest pins firn older than v0.3.0.
REFUSED = ("W300", "W301")
#: The kernel's own verdict for them: firn's OUTPUT_NOT_CURRENT, which is what they are in substance.
KEPT_RC = 4

#: firn's exit codes, as `ExitCode.java` names them in firn v0.21.0 (read for si#926; 7 is new in v0.6.0,
#: firn#1196, ADR 0105; 8 in v0.17.0, firn#1413). firn's `--help` lists none (measured on v0.2.0), so the
#: table cannot be read from the image; a firn release that adds a code is named "unknown" here until the
#: table follows.
FIRN_CODES: dict[int, str] = {
    0: "OK",
    1: "MODEL_ERROR - the model or a template is wrong; firn's diagnostics above say where",
    2: "USAGE - firn did not understand the command line",
    3: ("IO - firn could not read or write a file (no firn.toml where it started?), or, firn v0.20.0 on, the "
        "project calls Java functions and its firn.toml names no `[java] registry` (E118 above)"),
    4: "OUTPUT_NOT_CURRENT - firn kept a file it would have rewritten or deleted (W303/W304/W305/E316); see above",
    5: "RESOURCE_EXHAUSTED - firn ran out of a resource (memory, stack)",
    6: "DUPLICATE_REGISTRY_KEY - a product binary refused two functions under one key",
    7: ("BINARY_BOOTSTRAP - the model's only errors are E181 in the project's own files: its templates call "
        "Java functions only the product's own firn holds; build it with build:model-binary, `bootstrap: true` "
        "for the first build, and run this with `binary:`"),
    8: "PROJECT_FAILED - `firn projects run`: a project of the product failed or was skipped; its report says which",
    70: "INTERNAL - firn's own fault; report it to firn",
}
#: docker's own codes for a container that never ran the command.
DOCKER_CODES: dict[int, str] = {
    125: "docker could not start the container (image missing, or a bad run option)",
    126: "docker found the command but could not execute it",
    127: "docker could not find the command in the image",
}


def name_rc(rc: int, *, who: str, meanings: dict[int, str] | None = None) -> None:
    """One line on stderr saying what a non-zero rc of FIRN'S (or docker's) means, and nothing for 0.
    `meanings` overrides the table for one subcommand whose ordinary red has its own sense (`fmt --check`, `verify`).
    Never handed a code the kernel decided: that line is the verdict's own (final review of si#568)."""
    if rc == 0:
        return
    meaning = (meanings or {}).get(rc) or FIRN_CODES.get(rc)
    if meaning:
        log.error(f"{who}: firn exited {rc}, {meaning}")
    elif rc in DOCKER_CODES:
        log.error(f"{who}: rc {rc} is docker's, not firn's: {DOCKER_CODES[rc]}")
    else:
        log.error(f"{who}: rc {rc} is unknown - not one of firn's codes (v0.21.0) nor docker's")


#: si#976: the seconds one firn container may run when the command names no `timeout`. A run that hangs is
#: neither green nor red, so there is always a limit; a run past it is stopped by name and red, and its line
#: says it hit the limit - the killed client's rc is never read as one of firn's codes. Measured on an
#: 8-core host (2026-12-07): simplon's own `build model` and `test model` 1.2-2.3 s through the launcher,
#: cleon-firn's `build:model-binary` 6 s warm and 144 s cold (the GraalVM native-image build). The bound is
#: that cold build's on a runner a few times slower, with room; a project that needs more says `timeout:`.
FIRN_TIMEOUT = 900


def no_limit(where: str, timeout: int) -> bool:
    """True, said, when `timeout` bounds nothing - the same answer `test:image` gives (si#554)."""
    if timeout > 0:
        return False
    log.error(f"{where}: `timeout: {timeout}` is no limit, and a run without one has no verdict; give "
              f"`timeout:` in seconds, greater than 0, or leave it out for {FIRN_TIMEOUT}")
    return True


def past_limit(where: str, what: str, result: Result, timeout: int) -> bool:
    """True, said, when the container ran past `timeout` and was stopped (`docker.run_container`, which
    removes it by name and says so itself when it cannot: the removal is not this line's to claim)."""
    if not result.timed_out:
        return False
    log.error(f"{where}: {what} did not finish within {timeout} s and was stopped; the run has no verdict "
              f"(simplon's, rc 1). Find what hangs, or raise `timeout:`")
    return True


#: The parameter of every command here that names a library jar, and where a firn library's description is inside its jar
#: (firn docs/05 section 4; `firn library` writes it).
LIBRARY_PARAM = "library"
#: The one that names a directory of them (si#1457).
LIBRARIES_PARAM = "libraries"
MARKER = "META-INF/firn/firn.toml"


def read_library(jar: Path, folder: str = "") -> tuple[dict[str, object], dict[str, bytes]] | str:
    """What the firn library `jar` says of itself, and its files below `folder` (none asked for, none read); a str is
    the reason it is no library. Asked before a run because firn does not say it: a classpath entry that is not there,
    is no archive or carries no description is skipped in silence, and the run is red over each name the library would
    have declared (measured on v0.27.1, si#1341)."""
    try:
        with zipfile.ZipFile(jar) as archive:
            names = set(archive.namelist())
            if MARKER not in names:
                return f"{jar} is no firn library: it carries no {MARKER}"
            described = tomllib.loads(archive.read(MARKER).decode("utf-8"))
            return described, {name.removeprefix(folder): archive.read(name) for name in sorted(names)
                               if folder and name.startswith(folder) and not name.endswith("/")}
    except FileNotFoundError:
        return (f"{jar} is not there: write it first, with the command that `produces:` it (simplon's own metamodel is "
                f"`build:m2-library`'s)")
    except (OSError, zipfile.BadZipFile, ValueError) as exc:
        return f"{jar} cannot be read as a firn library: {exc}"


class Libraries(NamedTuple):
    """The `artifacts:` entries of the libraries a project builds on: one jar (si#1341), and a directory of them (si#1457)."""
    jar: str = ""
    directory: str = ""


def _library(where: str, library: str, command: str) -> str | None:
    """The path under the root of the jar the `kind: file` entry `library` names, "" when none is named, or None,
    said, when what is there is no firn library (si#1341). `command` is the coordinate whose port binds it."""
    if not library:
        return ""
    entry, root = imagefile.file_entry(context.current().manifest_data(), library, command, LIBRARY_PARAM)
    held = read_library(root / str(entry.path))
    if isinstance(held, str):
        log.error(f"{where}: `{LIBRARY_PARAM}: {library}`: {held}")
        return None
    return str(entry.path)


def _jars(where: str, given: Libraries, command: str) -> list[str] | None:
    """The paths under the root of every jar `given` names, or None, said, when one is no library. In a directory a jar that
    cannot be read is red by name. One that reads and is no firn library is only said: Gradle puts a library's other
    dependencies there too."""
    one = _library(where, given.jar, command)
    if one is None:
        return None
    jars = [one] if one else []
    if not given.directory:
        return jars
    entry, root = imagefile.directory_entry(context.current().manifest_data(), given.directory, command, LIBRARIES_PARAM)
    at, said = str(entry.path), f"{where}: `{LIBRARIES_PARAM}: {given.directory}`: "
    found: list[str] = []
    others: list[str] = []
    for jar in sorted((root / at).glob("*.jar")):
        try:
            with zipfile.ZipFile(jar) as archive:
                library = MARKER in archive.namelist()
        except (OSError, zipfile.BadZipFile) as exc:
            log.error(f"{said}{jar} cannot be read: {exc}")
            return None
        if library and isinstance(held := read_library(jar), str):
            log.error(said + held)
            return None
        (found if library else others).append(posixpath.join(at, jar.name))
    if not found:
        log.error(f"{said}{root / at} " + ("holds no firn library" if (root / at).is_dir() else "is not there")
                  + ": write it first, with the command that `produces:` it")
        return None
    if others:
        log.info(f"{said}no firn library, so firn does not read it: {', '.join(others)}")
    return [*jars, *found]


_WORKDIR = "/workspace"
#: Where `firnBinary` leaves the product's own firn, relative to the firn project (firn docs/05 section 6).
BINARY = "build/firn/firn"


def generate(ctx: typer.Context, image: str = "", cwd: str | None = None, network: str | None = None,
             binary: str = "", timeout: int = FIRN_TIMEOUT, library: str = "",
             libraries: str = "") -> int:
    """Run `firn gen --format=json` in the pinned `image`, started in `cwd`, and rule on what it reports.
    With `binary`, the product's own firn (built by `build:model-binary`) runs instead of the image's. `library` names
    the `kind: file` entry of a firn library jar the project builds on, handed to firn as `-cp` (si#1341), and
    `libraries` the `kind: directory` entry of several (si#1457)."""
    where = ctx.command_path or "build:model"
    result = _run(where, image, ["gen", "--format=json"], cwd, network, binary, timeout,
                  Libraries(library, libraries), "build:model")
    if result is None:
        return 1
    name_rc(result.rc, who=where)          # firn's own code only; a verdict of the kernel's says so itself
    return verdict(result.rc, result.out, context.current().root / (cwd or ""))


def validate(ctx: typer.Context, image: str = "", cwd: str | None = None, network: str | None = None,
             binary: str = "", timeout: int = FIRN_TIMEOUT, library: str = "",
             libraries: str = "") -> int:
    """Run `firn validate --format=json` over the product's firn project, and pass firn's rc through, named."""
    return _passed_through(ctx.command_path or "test:model", image, ["validate", "--format=json"], cwd,
                           network, binary, timeout, Libraries(library, libraries), "test:model")


#: What `firn verify`'s ordinary reds mean, where `FIRN_CODES` speaks of `gen` (si#1242). Measured on v0.27.1:
#: E185-E188 and E316 (a protected region marker without its pair) all exit 4.
VERIFY_CODES: dict[int, str] = {
    2: "USAGE - firn did not understand the command line; `verify` is not in firn v0.11.0 and older",
    4: ("DRIFT - the tree is not what the model produces: a generated file differs (E185), is missing (E186), is "
        "produced by no template any more (E187) or has a broken region marker (E316), or a model or template file "
        "is not in canonical form (E188); firn names each above. Generate with your `build:model` command, format "
        "with your `support:firn-fmt` one, and commit the result"),
}


#: The count `firn verify` ends its text report with, on stderr: "1 output file: 0 differ, ...", "336 output files: ..."
#: (measured on v0.27.1, v0.28.1, v0.29.0, v0.30.0 and v0.32.0, which write it alike; a count over a thousand is not grouped).
_COMPARED = re.compile(r"^(\d+) output files?: ", re.M)


def verify(ctx: typer.Context, image: str = "", cwd: str | None = None, network: str | None = None,
           binary: str = "", timeout: int = FIRN_TIMEOUT, library: str = "", libraries: str = "",
           expect_output: bool = False) -> int:
    """Run `firn verify` over the product's firn project, and pass firn's rc through, named (si#1242).

    TEXT, NOT JSON: only the text report counts what was compared, and firn exits 0 for a project that generates
    nothing, so that count is what tells "0 output files" from a clean tree. The JSON report is `[]` for both
    (measured on v0.27.1).

    WITH `expect_output` THE KERNEL READS THAT COUNT (si#1375): the product says that this project generates, so a run
    that compared 0 output files is red, and so is one whose count cannot be read. Without it a project that lost its
    targets stays green, because one that generates nothing is legitimate and firn cannot tell the two apart. A red of
    firn's own comes back unchanged either way."""
    where = ctx.command_path or "test:model-verify"
    result = _relayed(where, image, ["verify"], cwd, network, binary, timeout,
                      Libraries(library, libraries), "test:model-verify",
                      VERIFY_CODES)
    if result is None:
        return 1
    if result.rc != 0 or not expect_output:
        return result.rc
    counts = _COMPARED.findall(result.err)
    if len(counts) != 1:
        log.error(f"{where}: `expect_output: true` declares that this project generates, and firn's count of the "
                  "output files it compared cannot be read from its report above, so it cannot be told whether "
                  "anything was compared. Pin a firn whose `verify` ends with the line `<n> output files: ...` on "
                  "stderr (v0.27.1 to v0.32.0 do), or raise the kernel if firn changed that line "
                  "(simplon's verdict, rc 1: firn said 0)")
        return 1
    if int(counts[0]) == 0:
        log.error(f"{where}: `expect_output: true` declares that this project generates, and firn compared 0 output "
                  "files, so nothing was checked. Look in firn.toml for a [target.*] that is gone or whose templates "
                  "produce no file (firn warns W302 for the latter) and restore it; if the project is meant to "
                  "generate nothing, leave `expect_output` out (simplon's verdict, rc 1: firn said 0)")
        return 1
    return 0


#: The command that writes what `test:model-format` asks for (si#1317).
FORMAT_COMMAND = "support:firn-fmt"
#: How firn begins a diagnostic of its own on `fmt`'s output (measured on v0.27.1 and v0.28.1).
_DIAGNOSTIC = re.compile(r"error\[E\d+\]")
#: An rc 1 without one: firn's rc says MODEL_ERROR, and nothing it printed bears that out.
_UNKNOWN_RED = "and what it printed is not an output this kernel knows, so why it failed cannot be told"


def format_check(ctx: typer.Context, image: str = "", cwd: str | None = None, network: str | None = None,
                 timeout: int = FIRN_TIMEOUT, library: str = "", libraries: str = "") -> int:
    """Run `firn fmt --check` over the product's firn project, and pass firn's rc through, named.
    `library` as in `generate`: `fmt` resolves every name before it writes one, so without the jar it is red over
    each name the library declares (measured on v0.27.1, si#1341)."""
    where = ctx.command_path or "test:model-format"
    got = _fmt(where, image, ["--check"], cwd, network, timeout, Libraries(library, libraries), "test:model-format")
    if got is None:
        return 1
    result, files, rest = got
    if past_limit(where, "firn", result, timeout):
        return 1
    if result.out.strip():
        print(result.out, end="" if result.out.endswith("\n") else "\n")
    # firn exits 1 for an unformatted file and for a model error alike; only its report tells them apart.
    diagnosed = _diagnosed(rest)
    red = None if diagnosed else _UNKNOWN_RED
    if files and result.rc == 1:
        red = (f"{len(files)} file(s) not formatted as `firn fmt` would write them - they are listed above; "
               f"{_format_hint(image, cwd, Libraries(library, libraries))} and commit the result")
        if diagnosed:
            red += "; the model or a template is wrong too, see firn's diagnostics above"
        elif any(line.strip() for line in rest):
            red += "; firn also printed what this kernel does not know, see above"
    name_rc(result.rc, who=where, meanings={1: red} if red else None)
    return result.rc


def format_write(ctx: typer.Context, image: str = "", cwd: str | None = None, network: str | None = None,
                 timeout: int = FIRN_TIMEOUT, library: str = "", libraries: str = "") -> int:
    """`support:firn-fmt`: run `firn fmt` over the product's firn project and name the files it changed (si#1317).

    WHAT firn DOES, measured on v0.27.1 and v0.28.1: it writes the files of the path dependencies too, and
    `--check` reports the same ones. It leaves a file it cannot parse or resolve as it is, writes the others
    and exits 1. It names a file BEFORE it writes it, so on any other red code the last one named may be
    unwritten, and this does not claim it changed; nor on a run past its limit, which may have written files
    all the same. An empty list is "nothing to format" on rc 0 only. firn REPLACES a file it writes: the mode
    stays, the owner becomes whoever runs the command.
    """
    where = ctx.command_path or FORMAT_COMMAND
    got = _fmt(where, image, [], cwd, network, timeout, Libraries(library, libraries), FORMAT_COMMAND)
    if got is None:
        return 1
    result, files, rest = got
    if rest:
        print("\n".join(rest), file=sys.stderr)
    if past_limit(where, "firn", result, timeout):
        log.error(f"{where}: files may have been changed before the stop; firn had named {len(files)}"
                  + (":" if files else " so far"))
        for name in files:
            print(f"  {name}", file=sys.stderr)
        return 1
    diagnosed = _diagnosed(rest)
    if files:
        print(f"{where}: changed {len(files)} file(s):" if result.rc == 0 or (result.rc == 1 and diagnosed) else
              f"{where}: firn named {len(files)} file(s) before it stopped, and may not have written the last:")
        for name in files:
            print(f"  {name}")
    elif result.rc == 0 and any(line.strip() for line in rest):
        log.error(f"{where}: firn said 0 and named no file that is there, so it cannot be told whether anything was "
                  "formatted (simplon's verdict, rc 1); its output is above")
        return 1
    elif result.rc == 0:
        print(f"{where}: nothing to format - every file is as `firn fmt` writes it (firn said 0)")
    name_rc(result.rc, who=where, meanings={
        1: "the model or a template is wrong, and firn left the files its diagnostics above name as they were"
           if diagnosed else _UNKNOWN_RED})
    return result.rc


def _fmt(where: str, image: str, flags: list[str], cwd: str | None, network: str | None,
         timeout: int, library: Libraries, command: str) -> tuple[Result, list[str], list[str]] | None:
    """The one `firn fmt` run behind the check and the fix (si#1317): its outcome, the files it named and the
    other lines it printed, or None when it could not start. A run past its limit comes back too, for the caller
    to name: what it had printed by then is all that says which files the fix may have written. firn prints its diagnostics and the bare paths, relative
    to where it started, on one stream, so a path is a line that names a file there."""
    result = _started(where, image, ["fmt", *flags], cwd, network, "", timeout, library, command)
    if result is None:
        return None
    base = context.current().root / (cwd or "")
    files: list[str] = []
    rest: list[str] = []
    for line in result.out.splitlines():
        (files if os.path.isfile(base / line) else rest).append(line)
    return result, files, rest


def _diagnosed(rest: list[str]) -> bool:
    """Whether firn's other lines hold a diagnostic of its own."""
    return any(_DIAGNOSTIC.match(line) for line in rest)


def _format_hint(image: str, cwd: str | None, given: Libraries) -> str:
    """How this product writes the format: its own command on `support:firn-fmt`, as a person types it, or,
    when it places none that can run on `cwd`, the command to place."""
    here = posixpath.normpath(cwd or ".")
    found = []
    for group, members in context.current().manifest().tasks.items():
        for name, spec in members.items():
            if not isinstance(spec, Task) or spec.command != FORMAT_COMMAND:
                continue
            pinned = spec.with_.get("cwd")
            if pinned is not None and posixpath.normpath(str(pinned) or ".") != here:
                continue
            other = spec.with_.get("image")
            line = (context.typed(group, name)
                    + (f" --image {shlex.quote(image)}" if image and not other else "")
                    + (f" --cwd {shlex.quote(here)}" if here != "." and pinned is None else "")
                    + "".join(f" --{param} {shlex.quote(name)}" for param, name in
                              ((LIBRARY_PARAM, given.jar), (LIBRARIES_PARAM, given.directory))
                              if name and not (spec.with_.get(param) or spec.consumes.get(param))))
            found.append(f"`{line}`" + (f" (it pins {other}, this check {image}: pin the same)"
                                        if other and other != image else ""))
    if found:
        return f"run {' or '.join(found)}"
    return (f"place `{FORMAT_COMMAND}` with this command's `with:`" + (" and `consumes:`" if any(given) else "")
            + " under a command of `support:`, run that")


#: The command that carries a kept file's protected regions over, and the first firn that has the command (si#1351).
REGIONS_COMMAND = "support:firn-regions-move"
REGIONS_SINCE = "v0.29.0"
#: firn's refusals of a move, which exit 4, 2 and 3 (measured on v0.29.0); each leaves the tree as it was.
_REGIONS_REFUSED = re.compile(r"E(191|192|536|537|538)")
_NO_REGIONS = (f"USAGE - this firn has no `regions move`; it is in firn {REGIONS_SINCE} and later, so raise the "
               "`image` (or build the `binary` with that version)")
#: How `firn verify` labels a file no template produces that `firn gen` deletes by itself: it holds nothing to carry.
_GEN_DELETES = "`firn gen` deletes it"


def regions_move(ctx: typer.Context, image: str = "", cwd: str | None = None, network: str | None = None,
                 binary: str = "", timeout: int = FIRN_TIMEOUT, pairs: list[str] | None = None, check: bool = False,
                 library: str = "", libraries: str = "") -> int:
    """`support:firn-regions-move`: run `firn regions move <old> <new>` for each `<old>=<new>` of `pairs`, the files
    relative to `cwd`, and say which of the four outcomes it was: nothing to move, moved, would move, failed (si#1351).

    THE PAIRS ARE GIVEN, NOT DERIVED: firn's reports name the kept file and never its replacement, and they are the
    same for a rename and for a deletion beside a new resource (measured on v0.29.0). firn takes a wrong pair of one
    target without a word, so a guess would put a person's code into another resource's file. Without pairs the command
    therefore only reads `firn verify`: no file kept for its regions is "nothing to move", any other answer is red
    and names the files.

    WITH `check`, rc 4 WHEN SOMETHING WOULD MOVE: firn says 0 there; the verdict is simplon's. More than one pair is
    checked whole before the first is moved, because firn answers for one pair only.
    """
    where = ctx.command_path or REGIONS_COMMAND
    moves = _pairs(where, pairs)
    if moves is None:
        return 1

    def started(*argv: str) -> Result | None:
        return _started(where, image, [*argv, "--format=json"], cwd, network, binary, timeout,
                        Libraries(library, libraries), REGIONS_COMMAND)

    def ran(*argv: str) -> Result | None:
        result = started(*argv)
        return None if result is None or past_limit(where, "firn", result, timeout) else result

    if not moves:
        return _nothing_kept(where, ran("verify"))
    if check or len(moves) > 1:
        red = 0
        for old, new in moves:
            rc = _moved(where, ran("regions", "move", "--check", old, new), old, new, check=True, say=check)
            red = red or rc
        if red:
            if len(moves) > 1:
                log.error(f"{where}: not every pair can be moved, so nothing was moved")
            return red
    if check:
        log.error(f"{where}: {len(moves)} move(s) to make, listed above; run it without --check to make them "
                  f"(simplon's verdict, rc {KEPT_RC}: firn said 0)")
        return KEPT_RC
    for done, (old, new) in enumerate(moves):
        result = started("regions", "move", old, new)
        if result is not None and past_limit(where, "firn", result, timeout):
            log.error(f"{where}: the move from {old} may have been made, or begun, before the stop. Give the pair "
                      "again: firn finishes it, or says E537 when the old file is gone and the move was whole")
            result = None
        rc = _moved(where, result, old, new, check=False)
        if rc:
            if done:
                log.error(f"{where}: {done} of {len(moves)} pair(s) had been moved before this one, listed above; "
                          "leave them out of the next run")
            return rc
    return 0


def _pairs(where: str, pairs: list[str] | None) -> list[tuple[str, str]] | None:
    """The moves `pairs` asks for, or None, said. A file in two pairs is refused here: each pair passes firn's
    `--check` alone, and the second would be red after the first was written."""
    moves: list[tuple[str, str]] = []
    seen: set[str] = set()
    for pair in pairs or []:
        old, _, new = pair.partition("=")
        if not old or not new or "=" in new:
            log.error(f"{where}: `pairs` holds {pair!r}, which is not <old>=<new>: the file firn gen keeps, then the "
                      "file that replaces it, both relative to `cwd`")
            return None
        for name in (old, new):
            if posixpath.normpath(name) in seen:
                log.error(f"{where}: {name} stands in `pairs` twice; give each file one counterpart. Nothing was moved")
                return None
            seen.add(posixpath.normpath(name))
        moves.append((old, new))
    return moves


def _report(out: str) -> object:
    """firn's JSON report, or None when it printed none."""
    try:
        return json.loads(out)
    except ValueError:
        return None


def _place(diagnostic: dict) -> str:
    """`file:line:column: ` of a diagnostic, or nothing where it names none (`firnscreen` holds a library's back)."""
    at = diagnostic.get("primary") or {}
    return f"{at.get('file')}:{at.get('line')}:{at.get('column')}: " if at else ""


def _say_diagnostics(report: object) -> list[str]:
    """Print the diagnostics of a report, or the one error it holds in their place, and return their codes."""
    if isinstance(report, dict):
        for kind in ("usageError", "ioError"):
            error = report.get(kind)
            if isinstance(error, dict):
                print(f"firn {error.get('message')}", file=sys.stderr)
                return [str(error.get("code"))]
        report = report.get("diagnostics")
    codes = []
    for d in report if isinstance(report, list) else []:
        print(f"firn {d.get('code')}: {_place(d)}{d.get('message')}"
              + (f"; {d['label']}" if d.get("label") else ""), file=sys.stderr)
        codes.append(str(d.get("code")))
    return codes


def _moved(where: str, result: Result | None, old: str, new: str, *, check: bool, say: bool = True) -> int:
    """0, with the move named when `say`, when firn made it (or, with `check`, would); else the rc of the failure,
    said. rc 0 alone is no move: firn's report has to say it."""
    if result is None:
        return 1
    report = _report(result.out)
    if result.rc == 0:
        regions = report.get("regions") if isinstance(report, dict) else None
        if not isinstance(report, dict) or not isinstance(regions, list) or report.get("moved") is not (not check):
            log.error(f"{where}: firn said 0 without a report of the move, so it cannot be told whether anything was "
                      f"moved (simplon's verdict, rc 1):\n{result.out}")
            return 1
        if say:
            held = f" ({', '.join(str(r) for r in regions)})" if regions else ""
            print(f"{where}: {'would move' if check else 'moved'} {len(regions)} region(s) from {old} to {new}{held} "
                  f"and {'delete' if check else 'deleted'} {old}")
        return 0
    codes = _say_diagnostics(report)
    if not codes and result.out.strip():
        print(result.out, file=sys.stderr, end="" if result.out.endswith("\n") else "\n")
    meaning = None
    errors = [code for code in codes if code.startswith("E")]      # si#1362: a warning refuses nothing
    if errors and all(_REGIONS_REFUSED.fullmatch(code) for code in errors):
        meaning = f"REFUSED - nothing was moved from {old} to {new}; {', '.join(sorted(set(errors)))} above says why"
    elif result.rc == 2 and "Unmatched argument" in (said := result.out + result.err) and "'regions'" in said:
        meaning = _NO_REGIONS
    name_rc(result.rc, who=where, meanings={result.rc: meaning} if meaning else None)
    return result.rc


def _nothing_kept(where: str, result: Result | None) -> int:
    """The answer without pairs, read from `firn verify`'s report, which writes nothing: 0 when firn keeps no file for
    its regions, and red naming each when it does. Other drift `verify` finds is `test:model-verify`'s to report."""
    if result is None:
        return 1
    report = _report(result.out)
    if result.rc not in (0, 4) or not isinstance(report, list) or (result.rc and not report):
        if not _say_diagnostics(report) and result.out.strip():
            print(result.out, file=sys.stderr, end="" if result.out.endswith("\n") else "\n")
        if result.rc == 0:
            log.error(f"{where}: firn said 0 without its report, so it cannot be told whether it keeps a file "
                      "(simplon's verdict, rc 1)")
        name_rc(result.rc, who=where, meanings={2: _NO_REGIONS})
        return result.rc or 1
    kept = [d for d in report if d.get("code") == "E187" and d.get("label") != _GEN_DELETES]
    if not kept:
        print(f"{where}: nothing to move - firn keeps no file for its protected regions")
        return 0
    _say_diagnostics(kept)
    log.error(f"{where}: {len(kept)} file(s) above hold protected regions and no template produces them any more. firn "
              "does not say which file replaces one, so name it: --pairs <old>=<new>, once for each file, after your "
              f"`build:model` command wrote the new one (simplon's verdict, rc {KEPT_RC}). Nothing was moved")
    return KEPT_RC


#: si#575: the Gradle property a product's own build script reads to go on past firn's rc 7 (firn v0.6.0, ADR
#: 0105). It is the script's, not firn's, so `firnBinary` itself still ends 0 or 1. si#1074: firn v0.22.0
#: (firn#1454, adr/0160) renamed it from `firn.bootstrap`; passed unconditionally, because every reachable
#: manifest that sets `bootstrap: true` pins firn v0.22.0 (measured 2026-12-10: cleon-firn, the only one).
BOOTSTRAP_PROPERTY = "-Pbootstrap=true"
BOOTSTRAP = {"": False, "false": False, "true": True}


def model_binary(ctx: typer.Context, image: str = "", cwd: str | None = None, network: str | None = None,
                 bootstrap: str = "", timeout: int = FIRN_TIMEOUT, library: str = "") -> int:
    """Build the product's own firn - firn with the project's Java functions - in the `firn-builder` image
    (`gradle --offline firnBinary`, firn docs/05 section 6), then run it once (`--version`).

    THE ROOT IS MOUNTED AT ITS OWN PATH: the build writes `build/firn/lsp.args` with absolute paths, which
    must hold on the host too (firn docs/07 section 9). As the caller, no network by default, and
    `GRADLE_USER_HOME` at `<cwd>/.gradle`, the path firn's own reference command uses. Gradle's rc passes
    through; a build that is green and leaves no binary, or one that does not run, is red.

    `library` (si#1341) names the `kind: file` entry of a firn library jar the project builds on. No repository is
    asked for it, so `--offline` holds: its absolute path is the Gradle property `library`, and the project's build
    script puts that file on the classpath, `implementation(files(providers.gradleProperty("library").get()))`. The jar
    is read first, because Gradle and native-image skip a file that is not there and the build is green without it
    (measured on firn-builder v0.28.1).
    """
    where = ctx.command_path or "build:model-binary"
    # case-blind, like `online`: workflowgen renders a step's `params: {bootstrap: true}` as `--bootstrap True`.
    # A `with:` pin arrives as written, so an unquoted YAML bool is refused before this (si#578).
    if bootstrap.strip().lower() not in BOOTSTRAP:
        raise ValueError(f"bootstrap must be 'true' (a product's first binary, firn v0.22.0 on) or 'false', got "
                         f"{bootstrap!r}")
    first = BOOTSTRAP[bootstrap.strip().lower()]
    if no_limit(where, timeout):
        return 1
    jar = _library(where, library, "build:model-binary")
    if jar is None:
        return 1
    same = hostpath.translate(context.current().root)
    built = posixpath.join(same, cwd or "", BINARY)
    got = toolchain.invocation(where, image=image, argv=["gradle", "--offline", *([BOOTSTRAP_PROPERTY] if first else []),
                                     *([f"-P{LIBRARY_PARAM}={posixpath.join(same, jar)}"] if jar else []), "firnBinary"],
                               workdir=same,
                               env={"GRADLE_USER_HOME": posixpath.join(same, cwd or "", ".gradle")},
                               caches=None, network=network or "none", cwd=cwd, extra=[])
    if got is None:
        return 1
    root = context.current().root
    if firnscreen.shows() or not (jar or firnscreen.builds_on_outside(root, cwd or "")):
        result = docker.run_container(*got, capture=False, timeout=timeout)
    else:
        log.info(f"{where}: the project builds on a library outside this product, so Gradle's output is shown at the end")

        def screened(said: Result) -> Result:
            return firnscreen.gradle(where, said, cwd or "", same, root)

        result = screened(docker.run_container(*got, capture=True, timeout=timeout, shown=lambda said: screened(said).err))
        print(result.out, end="")
        print(result.err, end="", file=sys.stderr)
    if past_limit(where, "gradle firnBinary", result, timeout):
        return 1
    if result.rc != 0:
        log.error(f"{where}: gradle firnBinary exited {result.rc}; its output is above")
        return result.rc
    if not (context.current().root / (cwd or "") / BINARY).is_file():
        log.error(f"{where}: gradle was green and left no {BINARY} under {cwd or '.'} - nothing to run "
                  "(simplon's verdict, rc 1)")
        return 1
    got = toolchain.invocation(where, image=image, argv=["--version"], workdir=same, env=None, caches=None,
                               network=network or "none", cwd=cwd, extra=[], entrypoint=built)
    if got is None:
        return 1
    smoke = docker.run_container(*got, capture=True, timeout=timeout)
    if past_limit(where, f"{BINARY} --version", smoke, timeout):
        return 1
    if smoke.out.strip():
        print(smoke.out, end="" if smoke.out.endswith("\n") else "\n")
    if smoke.err.strip():
        print(smoke.err, file=sys.stderr, end="")
    name_rc(smoke.rc, who=f"{where} ({BINARY} --version)")
    return smoke.rc


def decorate(ctx: typer.Context, image: str = "", cwd: str | None = None, network: str | None = None,
             check: bool = False, timeout: int = FIRN_TIMEOUT, library: str = "", libraries: str = "",
             binary: str = BINARY) -> int:
    """Run `firn decorate --format=json` with the product's own firn, and say which of its three outcomes it
    was: nothing to decorate, changed (the files), refused (firn's diagnostics). si#940, for cleon-firn.

    THE PROJECT'S BINARY, UNLESS `binary` IS EMPTY, which runs the image's firn (si#1418): for an image that is itself
    built with the functions the selectors call. That is the product's to know, so it is said and never tried: a pair whose selector needs a Java function the running firn lacks is skipped in
    silence (firn docs/03 section 5.4), so the stock image's firn would under-decorate and say nothing.
    firn exits 0 for "nothing" and for "changed" alike, so the outcome is read from the report, never from the
    rc; firn's rc reaches the caller unchanged (1 under `--check` when a file would change). An rc 0 whose
    report says neither is simplon's rc 1: no verdict is not "nothing to decorate".
    """
    where = ctx.command_path or "build:model-decorate"
    result = _run(where, image, ["decorate", "--format=json", *(["--check"] if check else [])], cwd, network, binary,
                  timeout, Libraries(library, libraries), "build:model-decorate")
    if result is None:
        return 1
    try:
        report = json.loads(result.out)
    except ValueError:
        report = None
    changed = report.get("changed") if isinstance(report, dict) else None
    if isinstance(changed, list):
        for b in report.get("breaks") or []:
            print(f"firn: {b.get('file')}:{b.get('line')}:{b.get('column')}: '{b.get('text')}' names what a removed "
                  "decorator held, and resolves nowhere now", file=sys.stderr)
        if not changed and result.rc != 0:
            # "nothing to decorate" is a green word: a run firn ended red does not earn it, whatever it reported.
            log.error(f"{where}: firn reported no change and exited {result.rc}, so this is not 'nothing to "
                      "decorate'")
            name_rc(result.rc, who=where)
            return result.rc
        if not changed:
            print(f"{where}: nothing to decorate - every decorator is in step (firn said {result.rc})")
        else:
            print(f"{where}: {'would change' if check else 'changed'} {len(changed)} file(s), "
                  f"{report.get('added')} added, {report.get('removed')} removed:")
            for name in changed:
                print(f"  {name}")
        name_rc(result.rc, who=where, meanings={1: "a decorator would be added or removed - the files are listed "
                                                   "above; run it without --check to write them"} if check else None)
        return result.rc
    if result.rc == 0:
        log.error(f"{where}: firn said 0 without a decorate report, so it cannot be told whether anything was "
                  f"decorated (simplon's verdict, rc 1):\n{result.out}")
        return 1
    if isinstance(report, dict) and isinstance(report.get("error"), dict):
        error = report["error"]
        log.error(f"{where}: firn refused the pass: {error.get('message')}"
                  + (f"; {error['label']}" if error.get("label") else ""))
        for u in error.get("unsettled") or []:
            print(f"firn: {u.get('file')}:{u.get('line')}:{u.get('column')}: '{u.get('relation')}' adds or removes "
                  "a decorator in every round", file=sys.stderr)
    elif isinstance(report, list):
        log.error(f"{where}: firn refused the pass - the model does not resolve:")
        for d in report:                    # the diagnostics as `firn validate --format=json` writes them
            print(f"firn {d.get('code')}: {_place(d)}{d.get('message')}", file=sys.stderr)
    elif result.out.strip():
        print(result.out, file=sys.stderr, end="" if result.out.endswith("\n") else "\n")
    name_rc(result.rc, who=where)
    return result.rc


def _passed_through(where: str, image: str, argv: list[str], cwd: str | None, network: str | None,
                    binary: str, timeout: int, library: Libraries, command: str) -> int:
    """No verdict of the kernel's own (si#568 decision 2): firn's report is printed, its rc is the answer."""
    result = _relayed(where, image, argv, cwd, network, binary, timeout, library, command)
    return 1 if result is None else result.rc


def _relayed(where: str, image: str, argv: list[str], cwd: str | None, network: str | None,
             binary: str, timeout: int, library: Libraries, command: str,
             meanings: dict[int, str] | None = None) -> Result | None:
    """`_run` with firn's report printed and its rc named; `meanings` as in `name_rc`."""
    result = _run(where, image, argv, cwd, network, binary, timeout, library, command)
    if result is None:
        return None
    if result.out.strip():
        print(result.out, end="" if result.out.endswith("\n") else "\n")
    name_rc(result.rc, who=where, meanings=meanings)
    return result


def _run(where: str, image: str, argv: list[str], cwd: str | None, network: str | None,
         binary: str, timeout: int, library: Libraries, command: str) -> Result | None:
    """One firn run in its container, or None when it cannot start or ran past `timeout` (the reason is
    printed)."""
    result = _started(where, image, argv, cwd, network, binary, timeout, library, command)
    return None if result is None or past_limit(where, "firn", result, timeout) else result


def _started(where: str, image: str, argv: list[str], cwd: str | None, network: str | None,
             binary: str, timeout: int, library: Libraries, command: str) -> Result | None:
    """`_run` before its limit is ruled on: None only when firn cannot start (the reason is printed)."""
    if no_limit(where, timeout):
        return None
    jars = _jars(where, library, command)
    if jars is None:
        return None
    if jars:
        # `-cp` splits at ':' and firn skips the halves in silence; `--classpath-entry`, newer, takes the path whole
        entries = [posixpath.join(_WORKDIR, jar) for jar in jars]
        argv = [*argv, *(["-cp", ":".join(entries)] if not any(":" in jar for jar in jars)
                         else [word for at in entries for word in ("--classpath-entry", at)])]
    entrypoint = ""
    if binary:
        on_host = context.current().root / (cwd or "") / binary
        if not on_host.is_file():
            log.error(f"{where}: {binary} is not there under {cwd or '.'} - build the product's own firn first, with "
                      f"a command on `build:model-binary`")
            return None
        entrypoint = posixpath.join(_WORKDIR, cwd or "", binary)
    got = toolchain.invocation(where, image=image, argv=argv, workdir=_WORKDIR, env=None, caches=None,
                               network=network, cwd=cwd, extra=[], entrypoint=entrypoint)
    if got is None:
        return None
    # Before anything reads or prints it (si#1418): what firn says about a library outside the product is not the log's.
    def screened(said: Result) -> Result:
        return firnscreen.screen(where, said, cwd or "", _WORKDIR, context.current().root, bool(jars))

    result = screened(docker.run_container(*got, capture=True, timeout=timeout, shown=lambda said: screened(said).err))
    if result.err.strip():
        print(result.err, file=sys.stderr, end="")
    return result


#: The count `firn gen` ends its text report with (measured on v0.28.1, v0.30.0 and v0.32.0, which write it alike).
_GENERATED = re.compile(r"^(\d+) output files?: .*?(\d+) kept; .*?(\d+) templates? run$", re.M)


def log_fault(text: str, *, gen: bool) -> tuple[int, str]:
    """`verdict`'s rules on a run firn ended 0, read from firn's TEXT report: `firn projects run` leaves no other (si#692).
    (rc, why), or (0, ""). `gen`: the report of `firn gen`, whose count is ruled on too."""
    refused = sorted({code for code in REFUSED if re.search(rf"^warning\[{code}\]", text, re.M)})
    if refused:
        return KEPT_RC, f"{', '.join(refused)} - firn left a protected region no template produces"
    count = _GENERATED.search(text) if gen else None
    if count and int(count[2]):
        return KEPT_RC, f"firn kept {count[2]} file(s) no template produces any more, which hold a protected region"
    if re.search(r"^warning\[W105\]", text, re.M):
        return 1, "a templates entry in firn.toml names no template (W105), so what it was meant to generate is not generated"
    if gen and not count:
        return 1, "firn's count of the files it wrote cannot be read, so it cannot be told whether anything was generated"
    if count and not int(count[1]) and int(count[3]):
        return 1, "firn ran a template and generated nothing"
    return 0, ""


def verdict(rc: int, out: str, root: Path) -> int:
    """0 only when firn succeeded, reported at least one file (or ran no template at all, si#594), left nothing
    it only warns about, named no template that matches nothing (W105, si#713), and every file it reported is
    there and is now 0644. `root` is firn's project root,
    which the reported paths are relative to. A non-zero rc is firn's and comes back unchanged."""
    try:
        report = json.loads(out)
        diagnostics, files = report["diagnostics"], report["files"]
    except (ValueError, KeyError, TypeError):
        log.error(f"build:model: firn's output is not its JSON report (rc {rc}), so nothing can be ruled on:\n{out}")
        return rc or 1
    for d in diagnostics:
        print(f"firn {d.get('code')}: {_place(d)}{d.get('message')}", file=sys.stderr)
    for w in report.get("warnings") or []:      # firn v0.10.0 on: W101-W105 here, no longer on stderr (si#594)
        print(f"firn {w.get('sentence')} ({w.get('where')})", file=sys.stderr)
    if rc != 0:
        return rc
    bad = 0
    for path in files.get("kept", []):
        log.error(f"build:model: firn kept {path}, which no template produces any more but which holds a protected "
                  f"region. It still defines what it defined - move its region's content where it belongs, then "
                  f"delete the file (simplon's verdict, rc {KEPT_RC}: firn said 0)")
        bad = KEPT_RC
    refused = sorted({str(d.get("code")) for d in diagnostics if d.get("code") in REFUSED})
    if refused:
        log.error(f"build:model: {', '.join(refused)} - firn left a protected region no template produces, with "
                  f"rc 0; see above (simplon's verdict, rc {KEPT_RC})")
        bad = KEPT_RC
    # si#713: firn counts only the templates that resolve, so a templates entry that matches nothing (W105)
    # also gives `run.templates` 0. Any W105 is red, whatever the other targets produced (the maintainer's
    # decision); the warning is identified by its sentence's prefix, which is all firn's report carries.
    unresolved = [w for w in report.get("warnings") or [] if str(w.get("sentence", "")).startswith("W105")]
    if unresolved:
        log.error("build:model: a templates entry in firn.toml names no template (W105 above), so what it was meant "
                  "to generate is not generated - fix the name in firn.toml (simplon's verdict, rc 1: firn said 0)")
        bad = bad or 1
    produced = [*files.get("written", []), *files.get("unchanged", []), *files.get("upToDate", [])]
    if not produced:
        # si#594: `run.templates` (firn v0.9.0 on) counts the templates the run's targets select. 0 is a project
        # with nothing to generate; a missing count (older firn) is not a zero, so that run stays refused.
        templates = (report.get("run") or {}).get("templates")
        if templates == 0 and unresolved:
            return bad
        if templates == 0:
            log.warn("build:model: firn ran no template - the project selects none, so there is nothing to "
                     "generate (firn said 0)")
            return bad
        unknown = ("" if templates is not None else "; this firn does not say how many templates it ran (v0.9.0 "
                   "on does), so a project with none cannot be told from one whose templates wrote nothing")
        log.error("build:model: firn reported no file at all - nothing was generated, which is not done "
                  f"(simplon's verdict, rc 1: firn said 0){unknown}")
        return 1
    for name in produced:
        path = root / name
        if not path.is_file():
            log.error(f"build:model: firn reported {name}, and it is not there (simplon's verdict, rc 1)")
            bad = bad or 1
            continue
        path.chmod(0o644)
    return bad
