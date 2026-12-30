"""Running a manifest-declared command as its dependency plan (#895/#896): the product-agnostic runner
that turns a command NAME into a live Pipeline. `run_command` expands the name through
`Manifest.plan_tree_for` (transitive, deduped, each unique command once, in dependency order), maps each
planned leaf through the product's own step factory - typically a streaming `./<product>.sh <cmd>`
subprocess - and dispatches the resulting Pipeline through the shared runner, optionally holding the host
awake for the duration (the `keep_awake` spec flag, netctl#1238). Multi-command pipelines
(bringup, test.all, build, ...) are thereby DATA in the product's manifest (impl-less aggregates carrying
`depends_on`) instead of hand-written product Python, so the next product gets the same runner and its own
aggregates for free. Every product in `simplon.cli.surface.CONSUMERS` already does, and so does the kernel's
own orchestrator - measured (#51), not assumed.

This module is PURE of any product import: the ONLY product-specific thing is the injected `step_factory`
on the `StepFactoryContext`. That name is deliberately DISTINCT from `simplon.manifest.context.ProductContext`
(which carries a product's identity/root/manifest path for the CLI engine): the two used to share the name
`ProductContext`, disambiguated only by a docstring, which was a footgun (netctl#737). This seam is the
step-runner one - a command name -> Step factory - so it is named for what it is.
"""
from __future__ import annotations

import contextlib
import inspect
import os
from collections.abc import Iterator, Mapping, MutableMapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from simplon.kernel.awake import keep_awake
import sys

from simplon.kernel import log, steplog
from simplon.kernel.plan import Plan, aggregate_of
from simplon.kernel.run import step_environment
from simplon.kernel.steps import PLAN_DEPTH, Outcome, Pipeline, Step, TaskRefused, argv_step, dispatch, summary


@dataclass(frozen=True)
class StepFactoryContext:
    """What `run_command` needs from a product: its name and a factory that, given a command NAME, returns
    the Step that runs it (typically a streaming `./<product>.sh <cmd>` subprocess step). Immutable; the
    product builds it once and passes it in, so the runner never imports the product.

    Named `StepFactoryContext` (not `ProductContext`) so it never collides with `simplon.manifest.context`'s
    identity `ProductContext` (netctl#737): the two live in different modules for different jobs, and a
    shared name disambiguated only by a docstring was a footgun."""

    product: str
    #: `(name)` -> Step, or `(name, args=...)` -> Step for a factory that can hand a leaf the arguments
    #: its aggregate `passes:` (si#433). The kernel's own two take both; a product's own written before
    #: si#433 takes the name alone, and `run_command` says so rather than dropping the arguments.
    step_factory: Callable[..., Step]

    @classmethod
    def for_shim(cls, product: str, script: str | Path, manifest: Plan) -> "StepFactoryContext":
        """The context for the shape every shim-backed product has: a command NAME becomes a live-streamed
        `<script> <name>` step, STAMPED with that command's exact-command identity - the dotted
        `group.command` path the manifest gives it, or the bare name when several groups own it (#519) and
        the manifest cannot decide. Both spellings are what `Pipeline.usable_tree` accepts.

        The NAME is a plan word (si#580), and the words the step runs are `manifest.argv_for` it: a bare
        name of a top-level group's command is its own flat CLI alias as it always was, and a qualified one
        (`build toolchain`, a name several groups own and a `depends_on` names by its group) runs by its
        group path, because such a name has no flat alias - as does a bare name of a SUBGROUP's command,
        whose alias carries the subgroup (si#1060: `git-commit`). A product's own factory that puts the
        word on the command line as ONE argument reaches only the bare words of top-level groups.

        The stamp is not decoration, which is why this factory lives HERE rather than being rewritten in
        each product: an unstamped step names its own argv, the kernel cannot verify the leaf-to-step
        pairing, and it drops the whole plan tree - taking every subtree's `stop_on_failure` with it, so a
        gate chain runs on after a failure (#42). Resolving the identity is pure kernel knowledge, so a
        product function doing it would be a shim rather than a seam.

        It stays an INDEPENDENT derivation, deliberately: the identity comes from the manifest by name, not
        from the leaf `run_command` is currently mapping. Handing each step the leaf's own path would make
        the pairing check agree with itself by construction and verify nothing - which is exactly why
        `run_command` does not stamp the steps it receives.

        `manifest` is the parsed manifest the product assembles its CLI from; a product that has none at
        hand reads it back through `simplon.manifest.context.current().manifest()`.
        """
        argv0 = str(script)

        def factory(cmd: str, args: Sequence[str] = ()) -> Step:
            spec = manifest.spec_by_name(cmd)
            return argv_step(cmd, [argv0, *manifest.argv_for(cmd), *args], command=manifest.path_by_name(cmd) or cmd,
                             help=summary(spec.help) if spec is not None else "")

        return cls(product=product, step_factory=factory)


    @classmethod
    def for_module(cls, product: str, module: str, manifest: Plan) -> "StepFactoryContext":
        """The same shape as `for_shim`, spawned as THIS interpreter running `-m <module>`.

        WHY A SECOND FACTORY. A shim exists to BOOTSTRAP: make the venv, install requirements.txt, exec
        `python -u -m <module>`. By the time a plan is being run all of that has happened and this
        process IS the venv's Python - so re-entering through the shell script repeats the bootstrap for
        every step, and forces the product to know which of `<product>.sh` and `<product>.cmd` the host
        can execute. That second thing is not theoretical: cleon's Windows cell died with
        `WinError 193: %1 is not a valid Win32 application` on the first run that ever reached it,
        because a POSIX shim was written into the factory. With this factory the question does not
        arise - there is one interpreter and it is already running.

        `sys.executable`, not `python`: PATH is not guaranteed to resolve to the venv the caller was
        provisioned into, and a step that runs under a different interpreter than its parent is the kind
        of difference that shows up as a missing dependency three steps later.

        The STAMP is identical to `for_shim`'s and deliberately so - it is what lets the kernel verify
        the leaf-to-step pairing, and losing it drops the plan tree with every subtree's
        `stop_on_failure` in it (#42). Changing how a step is spawned must not change what it is.

        `for_shim` stays: a product whose steps must re-do the bootstrap - a self-updating launcher, a
        requirements change mid-plan - still wants the script, and that is a real if rare shape.
        """
        def factory(cmd: str, args: Sequence[str] = ()) -> Step:
            spec = manifest.spec_by_name(cmd)
            return argv_step(cmd, [sys.executable, "-u", "-m", module, *manifest.argv_for(cmd), *args],
                             command=manifest.path_by_name(cmd) or cmd,
                             help=summary(spec.help) if spec is not None else "")

        return cls(product=product, step_factory=factory)


# Back-compat alias for the pre-rename name (netctl#737). netctl's orchestrator still imports
# `simplon.kernel.product.ProductContext`; it keeps working until that consumer bumps its submodule
# pointer and switches to `StepFactoryContext`, after which this alias can be dropped. New code uses the
# explicit name.
ProductContext = StepFactoryContext


#: si#1126: set on the step of a leaf that plans, to that leaf's command words (`release tag`), and read - and taken
#: out - by the command the step runs. Such a leaf (`depends_on` beside its command) runs its whole plan when a person
#: types it; as a STEP of a plan its dependencies have already run before it, in that plan, so it runs its command
#: alone. This is the "child-side skip-deps env guard" the v1 lock named as its forward path. It counts only where
#: it names the command reading it: a stray export (`DELIVERY_PLANNED=0`, a value left in a shell) or a mark meant
#: for another command is ignored, so the worst a wrong value does is run the plan. Set per STEP, not for the whole
#: plan (`simplon.kernel.run.step_environment`), and taken out on reading, so nothing a step starts - a body that
#: calls the launcher again - inherits it. Also written by a derived workflow on the step of such a leaf
#: (`cipipeline.leaf_env`): a derived job runs leaves one by one, so it is a plan of its own.
PLANNED = "DELIVERY_PLANNED"

#: si#1126: the bound on `PLAN_DEPTH`, how many plans this process runs inside of, which `run_command` counts
#: across processes. A plan's step that loses its `PLANNED` mark - a product step factory that starts it with a
#: scrubbed environment - plans again, and its step plans again, without end; this bound turns that into a refusal
#: that says so. Nesting is legitimate (a step's body may run another plan), and no reachable manifest nests more
#: than two deep.
PLAN_DEPTH_MAX = 6


def planned_step(command: str | None = None, environ: MutableMapping[str, str] | None = None) -> bool:
    """Whether this process runs `command` (its words, `release tag`) as a step of a plan (`PLANNED`), taking the
    variable out either way. A mark that names another command, or `command` None, is not this command's."""
    env = os.environ if environ is None else environ
    mark = env.pop(PLANNED, None)
    if mark is None or command is None:
        return False
    if mark == command:
        return True
    log.warn(f"{PLANNED}={mark!r} names another command than `{command}`, so it is ignored and `{command}` runs "
             f"its plan; the kernel sets it only on a plan's own step")
    return False


@contextlib.contextmanager
def _one_plan_deeper(name: str) -> Iterator[None]:
    """`PLAN_DEPTH` one higher for what runs inside, and put back as it was after; refused past `PLAN_DEPTH_MAX`."""
    before = os.environ.get(PLAN_DEPTH)
    if before is not None and not before.isdigit():
        raise TaskRefused(f"{PLAN_DEPTH}={before!r} is not a count; the kernel sets it on a plan's steps - unset it")
    depth = int(before or 0) + 1
    if depth > PLAN_DEPTH_MAX:
        raise TaskRefused(
            f"`{name}` would be plan {depth} inside one another (more than {PLAN_DEPTH_MAX}), which is a plan "
            f"running itself: a leaf that plans has run as a step without its {PLANNED} mark, and so planned "
            f"again. A product step factory must start each step with the environment it is handed - every "
            f"DELIVERY_* name kept - or build it with StepFactoryContext.for_shim/for_module")
    os.environ[PLAN_DEPTH] = str(depth)
    try:
        yield
    finally:
        if before is None:
            os.environ.pop(PLAN_DEPTH, None)
        else:
            os.environ[PLAN_DEPTH] = before


def _marked(step: Step, words: str) -> Step:
    """`step`, run with `PLANNED` naming `words` in its own environment and no other step's."""
    stream, action = step.stream, step.action
    if stream is not None:
        step.stream = lambda emit: _within_step(words, lambda: stream(emit))
    if action is not None:
        step.action = lambda: _within_step(words, action)
    return step


def _within_step(words: str, run: Callable[[], Outcome]) -> Outcome:
    with step_environment({PLANNED: words}):
        return run()


def _takes_args(factory: Callable[..., Step]) -> bool:
    """Whether `factory` accepts the `args=` keyword `run_command` hands a leaf's arguments in (si#433)."""
    try:
        params = inspect.signature(factory).parameters.values()
    except (TypeError, ValueError):
        return False
    return any(p.name == "args" or p.kind is p.VAR_KEYWORD for p in params)


def run_command(name: str, manifest: Plan, ctx: StepFactoryContext, *, group: str | None = None,
                leaf_args: Mapping[str, Sequence[str]] | None = None) -> int:
    """Run the command `name` as its dependency-resolved plan (#895/#896) and return the pipeline's exit
    code (0 iff every planned step passed). `manifest.plan_tree_for` is the whole of transitive + dedup +
    once + order; each planned leaf is mapped through `ctx.step_factory` into a Step (typically a streaming
    `./<product>.sh <leaf>` subprocess), wrapped in a Pipeline and dispatched through the shared
    runner (TUI when available, else headless).

    `stop_on_failure` rides along on the TREE, where it is declared: every node carries its own spec, and
    `simplon.kernel.steps.abort_after` scopes a failure to the OUTERMOST ancestor whose flag is true
    (netctl#1317). The Pipeline's own single flag is still set from the ROOT spec, as the fallback for the
    tree-less / degraded shape - with a usable tree it is the root NODE's flag that is read, and the two
    are the same value by construction.

    The plan is resolved ONCE, as a tree (`Manifest.plan_tree_for`, netctl#1275); the steps are built from
    its leaves, whose names in DFS order are identical to what `plan_for` returns, which the manifest parity
    test pins. Both the tree and the invoked command's dotted path ride along on the Pipeline, so a renderer
    shows the aggregate structure the plan really had instead of a flat list of leaves, and can never show a
    structure whose leaves are not the steps that ran. The tree is NOT decoration: since netctl#1317 it also
    carries the per-node stop flags a failure is scoped by, so this function is the one production builder
    of a Pipeline that decides what does not run. Building the steps and the tree from one traversal is
    therefore load-bearing twice over, and a step factory must stamp each Step with its leaf's exact-command
    identity - `Pipeline.usable_tree` cannot verify a step that names nothing and drops the whole tree,
    loudly, when one appears. `StepFactoryContext.for_shim` is the kernel's factory for the usual
    `./<product>.sh <cmd>` shape and stamps it; a product writing its own owes the same stamp (#42).

    A command that declares `keep_awake` (netctl#1238) has its WHOLE plan wrapped in
    `simplon.kernel.awake.keep_awake`, so a multi-minute aggregate inhibits host idle-sleep exactly as the
    hand-written pipeline it replaced did. The wrap belongs here because an aggregate has no product code
    around it - its CLI callback is kernel-synthesized - and because one inhibitor spanning the plan also
    covers the GAPS between steps, which per-leaf arming does not. Best-effort by keep_awake's own
    contract: a host with no inhibitor warns and runs anyway.

    `group` disambiguates a root name owned by several groups (the #519 `test all` shape); it flows
    through to `plan_tree_for`. Fails loudly with a clear ValueError when `name` does not resolve.

    `leaf_args` (si#433) maps a planned leaf's NAME to the arguments appended to its command line - what
    the aggregate `passes:`, already in that leaf's own form (`simplon.cli` derives it from the leaf's
    body). A leaf it does not name gets none, and its factory is called exactly as before si#433. A
    factory that cannot take them is refused HERE, before anything runs: building the step without them
    would run the leaf without the value its aggregate was given, which is the failure `passes:` exists
    to end."""
    spec = manifest.root_spec_for(name, group=group)
    tree = manifest.plan_tree_for(name, group=group)
    given = {leaf: tuple(args) for leaf, args in (leaf_args or {}).items() if args}
    if given and not _takes_args(ctx.step_factory):
        raise ValueError(
            f"`{name}` passes arguments to {', '.join(sorted(given))}, but {ctx.product}'s step factory "
            f"takes no arguments - it takes a command name only. Give it an `args` keyword that it appends "
            f"to the step's command line, or build it with `StepFactoryContext.for_shim`/`for_module`")
    steps = [ctx.step_factory(leaf.name, args=given[leaf.name]) if leaf.name in given
             else ctx.step_factory(leaf.name)
             for leaf in tree.leaves()]
    # si#1126: a leaf that plans gets its mark on its own step, so it runs its command there and not its plan again.
    steps = [_marked(step, leaf.path.replace(".", " "))
             if getattr(leaf.spec, "is_leaf", False) and getattr(leaf.spec, "depends_on", ()) else step
             for step, leaf in zip(steps, tree.leaves())]
    aggregate = aggregate_of(spec)
    pipeline = Pipeline(name=name, steps=steps,
                        stop_on_failure=aggregate is not None and aggregate.stop_on_failure,
                        tree=tree, root_path=tree.path)
    # Ask the pairing verdict HERE, before anything runs. It is decided by the two lines above and cannot
    # change afterwards, but its consumers ask lazily - `abort_after` at the first FAILURE, `build_rows`
    # after the last step - so the warning for a rejected tree used to surface halfway down a run's own
    # output, or under the TUI, where it reads as one line among many. That is how a voided manifest
    # declaration went unnoticed until a `lint -> check-contract -> test` chain kept going after a failure
    # (#42). The verdict is computed once and remembered, so asking early changes nothing but WHERE the
    # warning lands: above the run, where it is still actionable.
    pipeline.usable_tree()
    with (keep_awake() if aggregate is not None and aggregate.keep_awake else contextlib.nullcontext()), \
            _one_plan_deeper(name):
        rc = dispatch(pipeline)
    # Where the output went, said once per plan. Each step also wrote its own file (simplon.kernel.steplog),
    # which is the only way to read a long step's output back: the TUI that showed it holds the mouse,
    # so nothing in it can be selected.
    directory = steplog.log_directory()
    if directory is not None and directory.is_dir():
        log.info(f"step logs: {directory}")
    return rc
