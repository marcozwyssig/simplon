"""si#692: one firn run over every project `firn-workspace.toml` lists, with firn's own `firn projects run`.

firn orders the projects by their dependencies, runs independent ones at once, skips what depends on a project that did
not pass, and prints one verdict per project with the end of a red one's log. Its rc is the run's: 0 only when every
project passed, 8 when one did not, 3 when nothing could run - no `firn-workspace.toml`, or one that lists no project,
is not green. So the kernel relays the text and names the rc.

A GREEN RUN'S LOGS ARE READ. firn passes a project it only warned about, and the warning stands in the step's log alone:
a `templates` entry that names no template (W105), and a file or a protected region it kept (W301, W300). `build:model` is
red for these, and for a run that wrote nothing, so the same rules hold here (`firngen.log_fault`). The logs of an earlier
run are removed first, and one that is not there afterwards is red: a rule nobody could apply is not a rule that held.

TWO COORDINATES, ONE BODY. `build:model-projects` may write; `test:model-projects` is a verdict on the committed tree, so
it refuses `gen`, after which `verify` and `fmt` would find in order whatever was committed.

A PROJECT'S JAVA FUNCTIONS need the project's own binary: firn runs a step with it when the same run's `binary` step built
it, and with the image's firn otherwise. That step needs Gradle, so the `firn-builder` image. firn passes it as "not
applicable" for a project without a build script, so a run where that holds for every project built nothing, and is red.
"""
from __future__ import annotations

import posixpath
import sys
from pathlib import Path

import typer

from simplon.adapters import docker, hostpath
from simplon.kernel import log
from simplon.kernel.run import Result
from simplon.manifest import context
from simplon.tasks import firnaggregate, firneditor, firngen, firnscreen, toolchain

BUILD_COMMAND = "build:model-projects"
TEST_COMMAND = "test:model-projects"
#: The steps of `firn projects run` (firn v0.28.1), which firn runs in the order given.
STEPS = ("binary", "validate", "verify", "gen", "fmt")
#: The one that writes the generated files.
WRITES = "gen"

#: Where firn writes a step's log, below the project's folder (firn docs/05 section 7).
_LOGS = "build/firn/projects"

#: firn's rcs of `projects run` where `FIRN_CODES` speaks of one project (measured on v0.28.1).
_CODES = {
    2: "USAGE - firn did not understand the command line; `firn projects run` is in firn v0.17.0 and later",
    3: (f"IO - nothing ran: {firneditor.WORKSPACE_TOML} is not there or lists no project (E529), a project depends on one "
        "it does not list (E533) or on itself (E106), or a folder it lists is no project (E107); see above"),
    8: "PROJECT_FAILED - a project did not pass, or was skipped because one it depends on did not; each is named above",
}


def build(ctx: typer.Context, image: str = "", steps: list[str] | None = None, network: str | None = None,
          jobs: int = 0, timeout: int = firngen.FIRN_TIMEOUT) -> int:
    """`build:model-projects`: `steps` in every firn project of the product."""
    return _run(ctx.command_path or BUILD_COMMAND, image, steps, STEPS, network, jobs, timeout)


def check(ctx: typer.Context, image: str = "", steps: list[str] | None = None, network: str | None = None,
          jobs: int = 0, timeout: int = firngen.FIRN_TIMEOUT) -> int:
    """`test:model-projects`: `steps`, all but `gen`, in every firn project of the product."""
    if WRITES in (steps or ()):
        log.error(f"{ctx.command_path or TEST_COMMAND}: `{WRITES}` writes the files this command is to judge, so it would find "
                  f"them in order whatever was committed; place `{BUILD_COMMAND}` for it (simplon's verdict, rc 1)")
        return 1
    return _run(ctx.command_path or TEST_COMMAND, image, steps, tuple(step for step in STEPS if step != WRITES), network,
                jobs, timeout)


def _run(where: str, image: str, steps: list[str] | None, takes: tuple[str, ...], network: str | None, jobs: int,
         timeout: int) -> int:
    unknown = [step for step in steps or () if step not in takes]
    if unknown or not steps:
        log.error(f"{where}: " + (f"{', '.join(map(repr, unknown))} is no step" if unknown else "`steps:` names no step")
                  + f"; the steps are {', '.join(takes)} (simplon's verdict, rc 1)")
        return 1
    if jobs < 0:
        log.error(f"{where}: `jobs: {jobs}` is no bound; give 1 or more, or leave it out for firn's own")
        return 1
    if firngen.no_limit(where, timeout):
        return 1
    root = context.current().root
    try:
        folders, _ = firneditor.listed(root, [])
        for folder in folders:
            for step in steps:
                (root / folder / _LOGS / f"{step}.log").unlink(missing_ok=True)
    except (ValueError, OSError) as e:
        log.error(f"{where}: {e} (simplon's verdict, rc 1)")
        return 1
    if "binary" in steps and folders and not any((root / folder / script).is_file() for folder in folders
                                                 for script in firnaggregate.BUILD_SCRIPTS):
        log.error(f"{where}: `binary` would build nothing: no project {firneditor.WORKSPACE_TOML} lists has a "
                  f"{firnaggregate.BUILD_SCRIPTS[0]}; leave the step out (simplon's verdict, rc 1)")
        return 1
    # At its own path, as build:model-binary: `binary` writes `lsp.args` with absolute paths.
    # firn's image starts firn; firn-builder names no entrypoint and has firn on its PATH.
    got = toolchain.invocation(where, image=image,
                               argv=["projects", "run", *steps, *(["--jobs", str(jobs)] if jobs else [])],
                               workdir=hostpath.translate(root), env=None, caches=None, network=network or "none",
                               cwd=None, extra=[], entrypoint="firn" if _is_builder(image) else "")
    if got is None:
        return 1
    outside = not firnscreen.shows() and any(firnscreen.builds_on_outside(root, folder) for folder in folders)
    if not outside:
        result = docker.run_container(*got, capture=False, timeout=timeout)
    else:
        same = hostpath.translate(root)
        log.info(f"{where}: a project builds on a library outside this product, so firn's output is shown at the end")

        def screened(said: Result) -> Result:
            return firnscreen.projects(where, said, same, root)

        try:
            result = screened(docker.run_container(*got, capture=True, timeout=timeout, shown=lambda said: screened(said).err))
        finally:
            for folder in folders:
                for step in steps:
                    firnscreen.project_log(root / folder / _LOGS / f"{step}.log", folder, step, same, root)
        print(result.out, end="")
        print(result.err, end="", file=sys.stderr)
    if firngen.past_limit(where, "firn projects run", result, timeout):
        return 1
    firngen.name_rc(result.rc, who=where, meanings=_CODES)
    return result.rc or _ruled(where, root, folders, steps)


def _ruled(where: str, root: Path, folders: list[str], steps: list[str]) -> int:
    """The verdict on what firn passed, read from each project's logs. `binary` is Gradle's, and has none of firn's."""
    worst = 0
    for folder in folders:
        for step in dict.fromkeys(step for step in steps if step != "binary"):
            at = posixpath.join(folder, _LOGS, f"{step}.log")
            try:
                rc, why = firngen.log_fault((root / at).read_text(encoding="utf-8", errors="replace"), gen=step == WRITES)
            except OSError as e:
                rc, why = 1, f"its log cannot be read, so what firn only warned about is not known ({e})"
            if rc:
                log.error(f"{where}: {folder}: {step}: {why}; see {at} (simplon's verdict, rc {rc}: firn said 0)")
                worst = max(worst, rc)
    return worst


def _is_builder(image: str) -> bool:
    name = posixpath.basename(image.split("@", 1)[0])
    return name.split(":", 1)[0] == posixpath.basename(firnaggregate.BUILDER_REPOSITORY)
