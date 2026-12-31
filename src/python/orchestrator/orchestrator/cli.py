"""The simplon host CLI (Typer), assembled from its firn model by Simplon.

Scaffolded by `python -m simplon.cli.bootstrap` (netctl#651 strand 4), then filled in with simplon's OWN
commands: this is the kernel building and testing itself with the kernel. It is the product's composition
root: it creates the root Typer app, ships the command-impl callables the manifest's "module:function" refs
resolve to, and hands the app + product context + environments + aliases to Simplon's binding layer
(simplon.cli). The generic assembly (a sub-app per group, hidden flat aliases, the flat-group collapse,
the CI/CD panels) and the env-first dispatch live in the kernel, driven entirely by the manifest - so a
fresh product adds groups/commands in src/firn/delivery/simplon.firn and impl callables HERE, and nowhere else.

build.wheel, test.simplon and support.doctor below are the manifest's BODIES; keep them as
module-level callables so the manifest's impl refs resolve (simplon.manifest.load.resolve_impl
imports THIS module and getattrs the function named after the `:`). Each shells out to the working tree at
ROOT (a subprocess, not an in-process call) so `./simplon.sh build wheel` / `test simplon` / `support doctor`
exercise the exact commands a developer would run by hand.

`test simplon` answered to `test all` until si#156, and to `test suite` until si#450. The name moved to an impl-less aggregate in the
manifest that plans the suite and the release-notes guard, so `test all` is once again what it says it
is; the body here did not change, only what it is called.
"""
from __future__ import annotations

import os
import re
import sys
from pathlib import Path

import typer

from simplon import cli as simplon_cli
from simplon.kernel import log, steps
from simplon.kernel.product import StepFactoryContext
from simplon.kernel.run import run

from . import environments
from . import paths
from . import suiteworkers

app = typer.Typer(add_completion=False, no_args_is_help=True,
                  help="Build, test and release simplon with itself, from this working tree.")

# Back-compat command aliases (old token -> canonical), passed IN so the kernel hardcodes none. Empty for a
# fresh product; add entries here as you rename commands and want the old muscle memory to keep working.
_ALIASES: dict[str, str] = {}

# The repo root, and it is READ from the product context rather than counted out in `parents[n]`.
# There used to be a `parents[4]` here with a comment explaining the count, next to a `paths.ROOT`
# that already carried the answer -- two sources for one path, and the counted one was wrong the
# moment the block moved (si#24): it resolved to `deploy/`, and `test all` went looking for
# `deploy/tests`. It failed loudly, which is the only reason this is a finding and not a silently
# wrong build. `simplon.manifest.context.bootstrap` walks up to the manifest marker, so the derived one is
# right at any depth, and deleting the second source is cheaper than keeping it in step.
ROOT = paths.ROOT


def _head_commit_time() -> str | None:
    """HEAD's commit time in seconds since the epoch, or None when git cannot answer."""
    done = run(["git", "log", "-1", "--format=%ct"], cwd=str(ROOT))
    stamp = done.out.strip()
    return stamp if done.ok and stamp.isdigit() else None


def build_wheel() -> int:
    """Build the wheel, byte-reproducibly (si#537).

    The zip entries' mtimes come from the files unless SOURCE_DATE_EPOCH is set, so two checkouts of one
    commit built different wheels (measured: cf49b3bf... vs 3ace24a3...). A rerun of release.yml's
    `publish` rebuilds in a fresh checkout, PyPI keeps the first upload (`skip-existing`), and `build
    homebrew-formula --source pypi` refuses unless the two digests match - so the epoch is HEAD's commit
    time, for the build subprocess only, and a preset value is kept. Without one, nothing is built: an
    unreproducible wheel is the failure this exists to prevent, discovered a job later.
    """
    env: dict[str, str] = {}
    if not os.environ.get("SOURCE_DATE_EPOCH"):
        stamp = _head_commit_time()
        if stamp is None:
            log.error(f"build wheel: git could not give HEAD's commit time in {ROOT}, so the wheel would not be "
                      f"reproducible (SOURCE_DATE_EPOCH). Build from a git checkout, or set SOURCE_DATE_EPOCH.")
            return 1
        env["SOURCE_DATE_EPOCH"] = stamp
    return run([sys.executable, "-m", "build", "--wheel"], capture=False, cwd=str(ROOT), env=env).rc


#: Where the suite leaves its raw Allure results (si#248), ABSOLUTE because pytest runs with `cwd` inside
#: `tests/` and a relative `--alluredir` would land wherever the runner happened to stand. The manifest's
#: `suites:` gate names the same directory as `results_from:`, relative to the product root - two
#: spellings of one path, which is a second source; what keeps them together is that `test report` says
#: out loud when a declared source directory is not there, rather than merging nothing and reporting
#: green.
ALLURE_RESULTS = ROOT / "build" / "allure-results"

def test_suite() -> int:
    """Run the pytest suite. Runs from src/python/tests/, so conftest applies.

    The pytest run ALONE, which is what the si#156 rename says out loud: `test all` is the aggregate
    over this and `test release-notes`, and a body that quietly ran a second gate would put the kernel's
    own "one implementation per verdict" rule back where si#89 found it.

    THE ONE THING THIS SUITE CANNOT DO ON si#201's CONTAINER ROUTE, said here because it is this
    invocation that meets it. Thirteen tests scaffold a fixture product into pytest's `tmp_path` and then
    really run its gate, which is a `docker run -v <tmp_path>:/src`. With the kernel itself in a
    container the daemon resolves that source against the HOST, where the container's temp directory does
    not exist, so `simplon.adapters.hostpath.translate` refuses by name rather than let the daemon create an empty
    one. Moving pytest's basetemp into the tree was tried and rejected: it makes those thirteen pass and
    breaks four others that must run OUTSIDE a git repository (`init` outside a repo, the two
    self-ignoring caches, the unreadable-checkout guard), which is a worse trade on both routes at once.

    SIDE BY SIDE since si#1435, in as many processes as `suiteworkers` finds room for. pytest-xdist hands out whole files;
    what two files may not share is said at `conftest.pytest_collection_modifyitems`. `SIMPLON_MAX_PARALLEL=1` runs one after another,
    without xdist.
    """
    # A passed test's directory goes at once, and one earlier run is kept: a runner whose /tmp is memory was full after a few runs.
    kept = ["-o", "tmp_path_retention_policy=failed", "-o", "tmp_path_retention_count=1"]
    workers = suiteworkers.count()
    spread = ["-n", str(workers), "--dist", "loadfile", "--no-loadscope-reorder", "--max-worker-restart=1"] if workers > 1 else []
    # The tests are about the kernel's own default, not about the number this run was given.
    env = {steps.MAX_PARALLEL_ENV: ""} if steps.MAX_PARALLEL_ENV in os.environ else {}
    return run([sys.executable, "-m", "pytest", "-q", *spread, *kept, f"--alluredir={ALLURE_RESULTS}"], capture=False,
               cwd=str(ROOT / "src" / "python" / "tests"), env=env).rc


def doctor() -> int:
    """Check the tools and the environment."""
    ok = True
    for mod in ("build", "pytest"):
        try:
            __import__(mod)
        except ImportError:
            log.error(f"missing: {mod}")
            ok = False
    log.info(f"python {sys.version.split()[0]}")
    return 0 if ok else 1


# The parsed manifest, read ONCE: the CLI is assembled from it below, and the step factory resolves each
# planned command's dotted identity through it.
_MANIFEST = paths.CONTEXT.manifest()

# The step-factory seam (#895/#896): it turns an impl-less aggregate's plan into live-streamed
# `./simplon.sh <cmd>` steps. The manifest has two of those - `build docs` and, since si#156, `test all` -
# so this is load-bearing rather than provisional; assemble() takes a step_context either way.
# StepFactoryContext is simplon.kernel.product's step-factory seam (kept
# distinct from the identity context in simplon.manifest.context, netctl#737); `for_shim` is the kernel's own
# factory for this shape, stamping each step with the planned command's exact-command identity so the
# kernel can verify step i really is the step for plan leaf i (#42).
_STEP_CONTEXT = StepFactoryContext.for_shim("simplon", paths.ROOT / "simplon.sh", _MANIFEST)


# Assemble the CLI from the manifest via Simplon's binding layer. Runs at import (like netctl's cli.py):
# resolve_impl imports this module and binds each leaf command's callback (build_wheel, test_suite,
# doctor), so every command above must already be defined. The product name only shapes the usage hints.
simplon_cli.assemble(app, _MANIFEST, product=paths.CONTEXT.name, step_context=_STEP_CONTEXT)


def main() -> None:
    """Entry point (`python -m orchestrator`): env-first dispatch via Simplon's binding layer. The
    product context, the environments module and the alias map are injected, so simplon.cli hardcodes
    nothing product-specific."""
    simplon_cli.main(app=app, context=paths.CONTEXT, environments=environments.PROVIDER,
                      aliases=_ALIASES)
