"""si#692: one firn run over every project `firn-workspace.toml` lists, with firn's own `firn projects run`.

firn orders the projects by their dependencies, runs independent ones at once, skips what depends on a project that did
not pass, and prints one verdict per project with the end of a red one's log. Its rc is the run's: 0 only when every
project passed, 8 when one did not, 3 when nothing could run - no `firn-workspace.toml`, or one that lists no project,
is not green. So the kernel relays the text and names the rc, and counts nothing a second time.

TWO COORDINATES, ONE BODY. `build:model-projects` may write; `test:model-projects` is a verdict on the committed tree, so
it refuses `gen`, after which `verify` and `fmt` would find in order whatever was committed.

A PROJECT'S JAVA FUNCTIONS need the project's own binary: firn runs a step with it when the same run's `binary` step built
it, and with the image's firn otherwise. That step needs Gradle, so the `firn-builder` image. firn passes it as "not
applicable" for a project without a build script, so a run where that holds for every project built nothing, and is red.
"""
from __future__ import annotations

import posixpath

import typer

from simplon.adapters import docker, hostpath
from simplon.kernel import log
from simplon.manifest import context
from simplon.tasks import firnaggregate, firneditor, firngen, toolchain

BUILD_TASK = "build:model-projects"
TEST_TASK = "test:model-projects"
#: The steps of `firn projects run` (firn v0.28.1), which firn runs in the order given.
STEPS = ("binary", "validate", "verify", "gen", "fmt")
#: The one that writes the generated files.
WRITES = "gen"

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
    return _run(ctx.command_path or BUILD_TASK, image, steps, STEPS, network, jobs, timeout)


def check(ctx: typer.Context, image: str = "", steps: list[str] | None = None, network: str | None = None,
          jobs: int = 0, timeout: int = firngen.FIRN_TIMEOUT) -> int:
    """`test:model-projects`: `steps`, all but `gen`, in every firn project of the product."""
    if WRITES in (steps or ()):
        log.error(f"{ctx.command_path or TEST_TASK}: `{WRITES}` writes the files this command is to judge, so it would find "
                  f"them in order whatever was committed; place `{BUILD_TASK}` for it (simplon's verdict, rc 1)")
        return 1
    return _run(ctx.command_path or TEST_TASK, image, steps, tuple(step for step in STEPS if step != WRITES), network,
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
    if "binary" in steps:
        try:
            folders, _ = firneditor.listed(root, [])
        except ValueError as e:
            log.error(f"{where}: {e} (simplon's verdict, rc 1)")
            return 1
        if folders and not any((root / folder / script).is_file() for folder in folders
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
    result = docker.run_container(*got, capture=False, timeout=timeout)
    if firngen.past_limit(where, "firn projects run", result, timeout):
        return 1
    firngen.name_rc(result.rc, who=where, meanings=_CODES)
    return result.rc


def _is_builder(image: str) -> bool:
    name = posixpath.basename(image.split("@", 1)[0])
    return name.split(":", 1)[0] == posixpath.basename(firnaggregate.BUILDER_REPOSITORY)
