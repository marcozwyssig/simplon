"""Typer binding layer for the manifest-driven CLI (netctl#592 Train D).

The framework-free engine (simplon.manifest.load + simplon.manifest.clitaxonomy + simplon.manifest.environments)
stays Typer-free on purpose - it parses, validates and decides, but binds to no CLI framework. THIS is the
one delivery module that imports Typer: it turns a validated Manifest into a Typer app (`assemble`) and
runs the env-first dispatch (`main`). Both are product-AGNOSTIC - the product name, its environments and
its command aliases all flow IN as parameters, never hardcoded here - so a product inherits the CLI
assembly for free ("gleiche Maschine, anderer Katalog"). Measured rather than hoped for (#51): every
product in `simplon.cli.surface.CONSUMERS` assembles its CLI here, each from its own `orchestrator/cli.py`,
and so does the kernel's own orchestrator.

Product responsibilities that stay OUTSIDE this module:
  - creating the ROOT Typer app (its help blurb is the product's voice) and registering any product-only
    internal commands on it via `@app.command`, THEN calling `assemble(app, manifest, product=...)`;
  - shipping the command impl callables the manifest's `module:function` refs resolve to;
  - providing the environments module (backend names, the ENV var, the deployment gate) injected into
    `main(environments=...)` and the alias map injected into `main(aliases=...)`.
"""
from __future__ import annotations

import functools
import inspect
import contextlib
import os
import sys
from typing import (Annotated, Any, Callable, Collection, Iterable, Mapping, Protocol, Sequence, TypedDict,
                    cast)

import click
import typer
import typer.core

import simplon
from simplon.manifest import bound, clitaxonomy, outputs, signatures, testlevels
from simplon.adapters import estates, labinstance
from simplon.kernel import log, runhost, secrets
from simplon.manifest.context import (ENVIRONMENT_ENV, ManifestRefused, ProductContext, TaskRefused,
                                      current, environment_name, launcher)
from simplon.manifest import environments as matrix, launcherenv, load as manifest, results
from simplon.model import work
from simplon.model.work import AggregateTask, Task, TaskBase
from simplon.kernel.product import StepFactoryContext, planned_step, run_command
from simplon.kernel.steps import NO_TUI_ENV, Pipeline
from simplon.kernel.provenance import version_line
from simplon.tasks import testrun
from simplon.tasks.taskgen import (DRY_RUN, DRY_RUN_FLAG, DRY_RUN_HELP, Receiver, Rehearsal, _docstring,
                                   passed_options, planning_receivers, receivers, rehearsal, rehearses)

# The passthrough context settings: a passthrough command forwards unrecognised trailing args to its
# underlying tool (e.g. accept -> pytest). The manifest declares the intent (passthrough_args); this maps
# it to Typer's context settings - a generic mechanism, product-neutral.
_PASSTHROUGH_CTX = {"allow_extra_args": True, "ignore_unknown_options": True}


class _Introspectable(Protocol):
    """A callable that carries the two attributes Typer reads a command's surface from.

    `inspect.signature()` honours a `__signature__` attribute on any callable, and Typer builds every
    option, argument, default and annotation from what `inspect` answers - so for `_bound`'s wrapper that
    attribute IS the command line, not a decoration on it. Typeshed models neither it nor a writable
    `__doc__` on `functools.wraps`' `_Wrapped`, so this names the contract the wrapper actually has.
    """

    __doc__: str | None
    __signature__: inspect.Signature

    def __call__(self, *args: object, **kwargs: object) -> None: ...


class _DeclKwargs(TypedDict, total=False):
    """The Typer keyword arguments `_declaration` may build, spelled out rather than left as a bag.

    `total=False` is the point: each key is present only when the manifest declared it, which is what
    "undeclared means untouched" means one function down. A plain `dict[str, object]` cannot be splatted
    into `typer.Argument`/`typer.Option` at all - their parameters are heterogeneous, so no single value
    type fits them - and naming the two keys costs less than the `Any` that would otherwise buy silence.
    """
    metavar: str
    help: str


class _CommandKwargs(TypedDict, total=False):
    """The per-registration keyword arguments `assemble` may add to `Typer.command()`.

    Same shape, same reason. `help` is here because a callback shared by several commands cannot carry
    per-command help in its docstring; `context_settings` because a passthrough command needs Click's
    two flags. Both are optional and independent, which is exactly what `total=False` says.
    """
    context_settings: dict[str, bool]
    help: str

class EnvironmentProvider(Protocol):
    """The environments seam `main` needs from the product - `environments.Provider`, or an
    `orchestrator/environments.py` of its own. Structural: any module/object exposing these members satisfies it, so nothing
    named is imported here - the coupling flows product -> kernel, never the reverse.

    ``ENV_VAR`` is the process env var the active environment rides in; ``LOCAL`` is the backend name a
    product's own body gates on when it only works against one. ``names``/``default`` drive env-first
    token selection.

    NO BACKEND GATE IS DRIVEN FROM HERE ANY MORE (si#298). `main` used to ask this object whether the
    active backend could be driven, for every command in an env-first group - and measured over this
    family, five of eight products have only their OWN commands in those groups, which the kernel does
    not dispatch and has no registry for. The question belonged to the one place the kernel resolves a
    backend to an instance, and that is `tasks.deploy`. ``is_local`` and ``require_backend`` stay on this
    protocol because a product's own body still calls them when it works against one backend only.
    """

    ENV_VAR: str
    LOCAL: str

    def names(self) -> list[str]: ...
    def default(self) -> str: ...
    def is_local(self, name: str | None = ...) -> bool: ...
    def require_backend(self, backend: str = ...) -> None: ...


def _help_on_stderr(ctx: click.Context) -> None:
    """Print `ctx`'s help on STDERR. Typer's rich help writes to whatever `sys.stdout` is at the moment it
    prints, so the redirect is what moves it; plain Click hands the text back instead, and it is echoed."""
    with contextlib.redirect_stdout(sys.stderr):
        text = ctx.get_help()
    if text:
        click.echo(text, err=True, color=ctx.color)


class GroupNeedsACommand(typer.core.TyperGroup):
    """A command group whose bare call is INCOMPLETE: the help on stderr, exit 2 (si#716).

    Click's `no_args_is_help` printed the help on stdout and exited 0, so `<product> build` with the
    subcommand dropped was green and had done nothing. That is the same mistake as an unknown subcommand,
    which Click already answers with 2, and it gets the same answer here - with the help, because a group
    called bare is most likely somebody asking what is in it. `--help` is a question and stays 0.

    Every group the kernel builds uses it, and so does the module `simplon.tasks.taskgen` renders. A
    group-default group (`invoke_without_command=True`) does not reach this: its bare call runs the
    namesake member, which is doing something.
    """

    def parse_args(self, ctx: click.Context, args: list[str]) -> list[str]:
        if not args and self.no_args_is_help and not ctx.resilient_parsing:
            _help_on_stderr(ctx)
            ctx.exit(2)
        return super().parse_args(ctx, args)


def _group_default_app(help_text: str, default_fn: Callable[..., object]) -> typer.Typer:
    """A sub-app whose bare token runs `default_fn` as the group's DEFAULT action (#592 D4). Used for a
    group whose name equals one of its (several) members: `<product> build` runs the build pipeline while
    `<product> build diff` still dispatches the `diff` sibling and `<product> build --help` lists them.

    Implemented with Typer's invoke-without-command callback: with no subcommand Click invokes the callback
    (which runs the namesake member), a subcommand short-circuits it, and `--help` renders the group listing
    before the callback runs. The namesake member is parameterless in this role (its bare token takes no
    args); a namesake needing options would declare them on this callback, out of scope here."""
    ga = typer.Typer(add_completion=False, invoke_without_command=True, no_args_is_help=False,
                     help=help_text)

    @ga.callback(invoke_without_command=True)
    def _default(ctx: typer.Context) -> None:
        if ctx.invoked_subcommand is None:
            default_fn()

    return ga


def _rc(value: object) -> int:
    """A body's return value as a process exit code.

    `None` and an int are exit codes; ANYTHING ELSE IS IGNORED, deliberately differing from the generated
    module's stricter `_rc`, which raises there. The two are not serving the same contract: a generated
    module is rendered against bodies whose shape the product controls, while `assemble` binds whatever
    body an arbitrary product already wrote - and Click has always discarded those return values, so a
    body returning a log line or a result object is not a defect, it is a body written when the return
    value could not matter. Raising would turn a working CLI into a crashing one on upgrade.

    A bool is excluded on purpose: `return True` from such a body means success, and `int(True)` would
    exit 1.
    """
    if value is None:
        return 0
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    return 0


def _declaration(name: str, param, presentation) -> object:
    """One parameter's LIVE Typer declaration, or its plain default when the manifest describes none.

    The runtime twin of `signatures.option_decl`, which renders the same decision as SOURCE for the
    generated module. Both ask `signatures.shape` so they cannot disagree: a body is meant to behave
    identically under either mechanism, and until netctl#1444 it did not - `assemble` bound the raw body,
    so a framework-free one lost every help text, every short flag and the positional-ness of its
    arguments, silently turning `<product> support git commit some words` into `--message TEXT`.

    Undeclared means UNTOUCHED: the body's own default is returned as-is. That is what keeps a product
    whose bodies still carry `typer.Option(...)` defaults assembling exactly as before - their defaults
    ARE those objects, and they pass through here unchanged. Two do today, measured (#51): biz-cockpit
    (three such parameters) and netctl (two).
    """
    form = signatures.shape(name, required=param.required, presentation=presentation)
    if not form.declared:
        return param.default
    kwargs: _DeclKwargs = {}
    if getattr(presentation, "metavar", None):
        kwargs["metavar"] = presentation.metavar
    if presentation.help:
        kwargs["help"] = presentation.help
    default = ... if param.required else param.default
    if form.positional:
        return typer.Argument(default, **kwargs)
    return typer.Option(default, *form.decls, **kwargs)


def _annotation(param: signatures.Parameter) -> object:
    """The annotation Typer may see for `param` - the body's own, or NOTHING where the kernel cannot
    render it (si#105).

    The generated module has always dropped such an annotation: `signatures.annotation` answers None for
    anything outside the narrow set it may write into source, and `option_decl` then emits a bare
    `name=default`. `assemble` handed Typer the raw annotation instead, and the two mechanisms therefore
    did not agree - which is the one thing this pair is written not to do. The disagreement is not
    cosmetic: Typer raises `RuntimeError: Type not yet supported: dict[str, str]` while BUILDING the
    command, so a body with a mapping parameter that a command leaves unpinned assembled into a CLI that
    could not be constructed at all, while the same body in a generated module worked.

    An unrenderable parameter is not lost - `with:` still binds it, which is how such a parameter is
    meant to be supplied. Left on the command line it renders exactly as the generated module renders
    it, as a text option, and `signatures.handed` refuses a text its annotation does not take (si#1336).
    """
    return signatures.typed(param)


def _bound(fn: Callable[..., object], spec: Task,
           *, where: str) -> Callable[..., object]:
    """`fn` as a Typer callback: the manifest's `params:` applied, its `with:` pinned, its return value
    coerced into the process exit code.

    The wrapper carries an explicit `__signature__` rather than `*args/**kwargs` because Typer derives the
    whole command line from it - every option, argument, default and annotation. A pinned parameter is
    absent from that signature and supplied at call time, which is what `with:` means: the manifest fixes
    it, so it is not on the command line at all (netctl#1442).
    """
    pinned = dict(spec.with_ or {})
    presentation = spec.params or {}
    params = signatures.bindable(fn)
    known = {p.name for p in params}
    unknown = sorted((set(pinned) | set(presentation)) - known)
    if unknown:
        raise ManifestRefused(f"{where}: `with:`/`params:` name parameter(s) the impl does not take: "
                              f"{', '.join(unknown)}{signatures.instead(spec.impl, unknown)}")
    # MANIFESTREFUSED, not ValueError (si#585): assembly runs at IMPORT in a product's own cli.py, so only
    # the hook `set_current` installs stands above it, and it drops the traceback for this type alone.
    try:
        signatures.check_pinned_types(params, pinned, where=where, impl=spec.impl)
    except ValueError as exc:
        raise ManifestRefused(str(exc)) from None

    sig = inspect.signature(fn)
    keep = [p for p in sig.parameters.values()
            if p.name not in pinned and p.name not in testlevels.left_out(spec) and not (p.kind in (p.VAR_POSITIONAL, p.VAR_KEYWORD))]
    by_name = {p.name: p for p in params}
    annotations = {p.name: _annotation(by_name[p.name]) for p in keep if p.name in by_name}
    # si#1336: what the command line offers only as a text goes through `signatures.handed` before the body.
    handing = {name: by_name[name] for name in annotations if signatures.needs_handing(by_name[name])}
    new_params = [
        p.replace(annotation=annotations[p.name],
                  default=_declaration(p.name, by_name[p.name]._replace(default=None)
                                       if signatures.default_as_text(by_name[p.name]) else by_name[p.name],
                                       presentation.get(p.name)))
        if p.name in by_name else p
        for p in keep
    ]

    # si#344 C.3: a command bound to produce a test result fails when its body exits 0 without writing it
    # (`simplon.manifest.results`) - the same check the generated module wraps its call in.
    produced = tuple(a for names in (spec.produces or {}).values() for a in names)
    # si#434: a command bound to evidence runs its body only when every record it is bound to is green,
    # and si#439: the body learns what those records ran (`results.tested`).
    evidence = results.evidence_of(spec)
    # si#553: the names bound to a list port (no `param`) reach the body through `bound.names`.
    listed = bound.of(spec)
    # si#757: a body that RUNS GATES calls other commands' bodies in this process, each with its own
    # `env: pass:`, so it keeps every forwarded name rather than strip one a gated command needs.
    keeps_all = testrun._runs_gates(fn)

    @functools.wraps(fn)
    def _wrapped(*args: object, **kwargs: object) -> None:
        # si#1126: a plan's step mark ends here, so nothing this body starts inherits it.
        planned_step()
        for name, param in handing.items():
            if name in kwargs:
                kwargs[name] = signatures.handed(kwargs[name], param, impl=spec.impl)

        def body() -> int:
            if not produced:
                return _rc(fn(*args, **{**kwargs, **pinned}))
            snapshot = results.before(produced)
            return results.held(snapshot, _rc(fn(*args, **{**kwargs, **pinned})))
        guarded = (lambda: results.guarded(evidence, body)) if evidence else body
        # si#492: this command's `env: pass:` reaches its own `toolchain:run` line and no other command's.
        run = (lambda: launcherenv.within(spec.env_pass, guarded)) if spec.env_pass else guarded
        listed_run = (lambda: bound.within(listed, run)) if listed else run
        # si#1184: a `token: app` command is not run in Actions without the App token its step minted.
        if spec.token == "app":
            listed_run = functools.partial(launcherenv.app_token_held, where.replace(".", " "), listed_run)
        # si#757: and every name the launcher forwarded that this command did not declare is unset first;
        # si#810: beside what the kernel derives for its command (`deploy:up` reads its carrier's names), and
        # si#1184: the App token of a `token: app` command.
        if keeps_all:
            raise typer.Exit(code=listed_run())
        keep = (*spec.env_pass, *launcherenv.app_token(spec.token), *_derived(spec.command))
        raise typer.Exit(code=launcherenv.confined(keep, listed_run))

    # `_Introspectable` rather than a bare assignment, because `__signature__` is a CPython protocol that
    # the type system does not model: `inspect.signature()` reads it off ANY callable that carries it, and
    # that is the entire reason this wrapper works - Typer derives the command line from what `inspect`
    # answers, not from the wrapper's real `*args/**kwargs`. Typeshed types `functools.wraps`' result as
    # `_Wrapped`, which declares no such attribute, so the assignment below has to be made against a type
    # that states the protocol instead of against one that merely tolerates it.
    #
    # `functools.wraps` copied `fn.__doc__` onto `_wrapped` unconditionally, which is the OLD rule (the
    # body's docstring always renders). The chain is now the same one `taskgen._docstring` renders into
    # the generated module: the manifest's resolved `help` (task, then command) wins, the body's
    # docstring is only the last resort - so this must run AFTER `wraps`, overwriting what it copied.
    callback = cast(_Introspectable, _wrapped)
    callback.__doc__ = _docstring(spec, fn)
    callback.__signature__ = sig.replace(parameters=new_params)
    # `__annotations__` has to be corrected TOO, not just the signature (si#105). Typer reads a
    # parameter's type from `get_type_hints()` and only falls back to the signature, and
    # `functools.wraps` copied the body's whole annotation dict onto this wrapper - so an annotation
    # dropped from the signature above came straight back in through that door and Typer raised on it
    # anyway. So every parameter's annotation is the one decided above (si#1336: a quoted one is replaced by
    # its type); the return annotation is left exactly as `wraps` copied it.
    callback.__annotations__ = {name: annotations.get(name, ann) for name, ann in callback.__annotations__.items()
                                if annotations.get(name) is not inspect.Parameter.empty}
    return callback


def _derived(*commands: str) -> tuple[str, ...]:
    """The names the kernel derives for `tasks` from the running product's manifest (si#810): what a command
    bound to `deploy:up` keeps of the launcher's list although it declares no `env: pass:`. Imported when a
    command runs rather than at the top, so assembling the CLI does not load the deploy module's adapters."""
    from simplon.tasks import deploy, sources

    # si#873: and what the `sources:` section derives for `support:sources`, which the catalogue places.
    return (*deploy.variables_kept(*commands), *sources.variables_kept(*commands))


def _plan_keep(mf: manifest.Manifest, name: str, group: str) -> tuple[str, ...]:
    """What an aggregate keeps (si#757): every planned leaf's `env: pass:` and what the kernel derives for
    every planned leaf's command (si#810)."""
    tree = mf.plan_tree_for(name, group=group)
    return (*launcherenv.of_plan(tree), *_derived(*launcherenv.commands_of_plan(tree)))


def _command_callback(mf: manifest.Manifest, group: str, name: str, spec: TaskBase,
                      step_context: StepFactoryContext | None) -> Callable[..., object]:
    """The Typer callback for one manifest command. A leaf resolves to its own impl callable, unchanged.
    An impl-less AGGREGATE (#895/#896) has no callable of its own, so the kernel synthesizes one: it
    expands the command through the dependency plan (`run_command`) and exits with the pipeline's rc via
    `typer.Exit`. The closure is GROUP-scoped, so an aggregate name owned by several groups still resolves
    its own plan (`test all` vs `deploy all`). Binding an aggregate requires the product's
    `StepFactoryContext` (the `step_context` kwarg on `assemble`); a manifest that declares an aggregate
    while the product supplied none fails loudly at ASSEMBLY time, not at first invocation. The spec's
    help becomes the closure's docstring, which Typer renders as the command help.

    A leaf's impl is WRAPPED rather than bound raw (netctl#1444). Click discards a callback's return
    value in standalone mode - only a raised `typer.Exit` sets the process exit code - so a
    framework-free body (`simplon.tasks.*`: plain parameters, `return rc`) bound directly here
    produced a CLI that always exited 0, however the body failed. The generated module has always
    coerced (`_rc` + `typer.Exit` in the template); this is the same coercion, so one body behaves
    identically under either mechanism. A body that raises `typer.Exit` itself never reaches the
    coercion, so the older style is untouched."""
    if isinstance(spec, Task):
        leaf = _bound(manifest.resolve_impl(spec), spec, where=f"{group} {name}")
        if not spec.depends_on:
            return leaf
        if step_context is None:
            raise ValueError(f"task '{group}.{name}' plans its depends_on before its command; "
                             "assemble(step_context=...) is required to bind it")
        return _planning_leaf(mf, group, name, spec, leaf, step_context)
    if step_context is None:
        raise ValueError(f"task '{group}.{name}' is an impl-less aggregate; "
                         "assemble(step_context=...) is required to bind it")

    if isinstance(spec, AggregateTask) and spec.passes:
        return _passing_aggregate(mf, group, name, spec, step_context)

    if rehearses(mf, group, name):
        return _rehearsing_aggregate(mf, group, name, spec, step_context)

    def _aggregate() -> None:
        # si#757: the plan's leaves run as processes that inherit this one's environment, so it keeps theirs.
        keep = _plan_keep(mf, name, group)
        raise typer.Exit(code=launcherenv.confined(keep, lambda: run_command(name, mf, step_context,
                                                                             group=group)))

    _aggregate.__name__ = name.replace("-", "_")
    _aggregate.__doc__ = spec.help
    return _aggregate


def _rehearsing_aggregate(mf: manifest.Manifest, group: str, name: str, spec: TaskBase,
                          step_context: StepFactoryContext) -> Callable[..., object]:
    """An aggregate whose plan publishes (`taskgen.rehearses`), with the `--dry-run` that rehearses it (si#1124)."""
    words = f"{group} {name}".replace(".", " ")

    def _aggregate(dry_run: bool = False) -> None:
        keep = _plan_keep(mf, name, group)     # si#757, as `_command_callback`
        if dry_run:
            handed = rehearsed(words, rehearsal(mf, group, name), {})
            raise typer.Exit(code=launcherenv.confined(keep, lambda: run_command(
                name, mf, step_context, group=group, leaf_args=handed)))
        raise typer.Exit(code=launcherenv.confined(keep, lambda: run_command(name, mf, step_context,
                                                                             group=group)))

    _aggregate.__name__ = name.replace("-", "_")
    callback = cast(_Introspectable, _aggregate)
    callback.__doc__ = spec.help
    callback.__signature__ = inspect.Signature([_dry_run_parameter()])
    return callback


def _dry_run_parameter() -> inspect.Parameter:
    """The `--dry-run` a plan is rehearsed with (si#1124), as the generated module declares it too: `Annotated`, so
    a direct call - a group's default member, `_group_default_app` - is a real run and not an OptionInfo's truth."""
    return inspect.Parameter(DRY_RUN, inspect.Parameter.KEYWORD_ONLY, default=False,
                             annotation=Annotated[bool, typer.Option(DRY_RUN_FLAG, help=DRY_RUN_HELP)])


def rehearsed(words: str, plan: Rehearsal, leaf_args: Mapping[str, Sequence[str]],
              dispatcher: object = None) -> dict[str, tuple[str, ...]]:
    """What each leaf of a plan rehearsed with `--dry-run` is handed (si#1124): `leaf_args`, with each publishing
    leaf's own dry-run flag among its options (before a `--`). The one run-time decision both CLI mechanisms take.

    Refuses the rehearsal, naming every publishing leaf it cannot reach, with exit 1 and before a leaf runs: run
    for real it would publish under a dry run, skipped it would leave a rehearsal that reads green over a leaf
    nobody rehearsed. A DIAGNOSIS: the way out is said. `dispatcher` is a generated module's (`register(aggregate=
    ...)`): one that cannot take `leaf_args` cannot hand the flag on, so the rehearsal is refused as well."""
    if plan.blocked:
        log.error(f"{words} --dry-run: cannot rehearse this plan, so nothing ran - "
                  + "; ".join(plan.blocked)
                  + ". Give each a `dry_run` (or pin `with: { dry_run: true }`), or rehearse the leaves that take "
                    "one by themselves.")
        raise typer.Exit(code=1)
    out = {leaf: tuple(args) for leaf, args in leaf_args.items()}
    for leaf, flag in plan.flags.items():
        args = out.get(leaf, ())
        cut = args.index("--") if "--" in args else len(args)
        out[leaf] = (*args[:cut], flag, *args[cut:])
    if out and dispatcher is not None and not takes_leaf_args(dispatcher):
        log.error(f"{words} --dry-run: the product's dispatcher (register(aggregate=...)) takes no `leaf_args`, so "
                  f"the dry-run flag cannot reach {', '.join(sorted(plan.flags))}; nothing ran")
        raise typer.Exit(code=1)
    rehearsed_by = ", ".join(sorted(plan.flags)) or "no leaf"
    log.info(f"{words}: a rehearsal - {rehearsed_by} gets --dry-run; every other leaf publishes nothing and runs")
    return out


def _planning_leaf(mf: manifest.Manifest, group: str, name: str, spec: Task,
                   leaf: Callable[..., object], step_context: StepFactoryContext) -> Callable[..., object]:
    """The callback of a leaf that plans (si#1126): typed by a person, it runs its plan - its `depends_on`,
    then itself as the plan's last step; run as that step (`simplon.kernel.product.planned_step`), it runs its
    command alone. Its command line is its command's own (`leaf`'s signature), so `release tag v1.3.0` stays the
    catalogue's `release:tag` line.

    What it `passes:` is its OWN parameter, handed to the leaves it plans that take it unpinned (`receivers`, as
    for an aggregate); its own step gets back every value the command line was given (`replayed`), so the step
    is the line that was typed."""
    word = mf.word_for(group, name)
    words = f"{group} {name}".replace(".", " ")     # what `run_command` marks its step with: the plan node's path
    takers = planning_receivers(mf, group, name, spec, set(inspect.signature(leaf).parameters))
    rehearsing = rehearses(mf, group, name, exclude=word)

    @functools.wraps(leaf)
    def _planning(*args: object, **kwargs: object) -> None:
        if runs_as_step(words):
            leaf(*args, **kwargs)
            return
        leaf_args = {**leaf_arguments(takers, kwargs), word: replayed()}
        if kwargs.get(DRY_RUN) is True and rehearsing:     # si#1124: its own flag rehearses its plan too
            leaf_args = rehearsed(words, rehearsal(mf, group, name, exclude=word), leaf_args)
        keep = _plan_keep(mf, name, group)     # si#757, as `_command_callback`
        raise typer.Exit(code=launcherenv.confined(keep, lambda: run_command(
            name, mf, step_context, group=group, leaf_args=leaf_args)))

    return _planning


def runs_as_step(words: str) -> bool:
    """Whether the leaf that plans named by `words` runs here as a step of a plan (`planned_step`), said out loud
    when it does - the one decision both CLI mechanisms take for such a leaf (si#1126, si#1155)."""
    if not planned_step(words):
        return False
    log.info(f"{words}: a step of a plan, so it runs its command alone - its dependencies ran before it")
    return True


def takes_leaf_args(dispatcher: object) -> bool:
    """Whether an aggregate dispatcher a product hands a generated module (`register(aggregate=...)`) accepts the
    `leaf_args` keyword `run_command` takes (si#1155) - asked by a module whose commands hand arguments to their
    plan, so a dispatcher that would drop them is refused at registration, not at the leaf that missed them."""
    try:
        params = inspect.signature(cast(Callable[..., object], dispatcher)).parameters.values()
    except (TypeError, ValueError):
        return False
    return any(p.name == "leaf_args" or p.kind is p.VAR_KEYWORD for p in params)


def replayed() -> tuple[str, ...]:
    """The current command's arguments as a command line that gives the same values: every option the caller
    SET (a default is left for the step to take itself), then `--` and the positionals (`signatures.command_line`)."""
    context = click.get_current_context()
    options: list[str] = []
    positionals: list[str] = []
    for param in context.command.params:
        if param.name is None or param.name not in context.params:
            continue
        value = context.params[param.name]
        values = list(value) if isinstance(value, (list, tuple)) else [value]
        if isinstance(param, click.Argument):
            positionals += [str(v) for v in values if v is not None]
            continue
        if not isinstance(param, click.Option) or param.expose_value is False:
            continue
        if context.get_parameter_source(param.name) in (None, click.core.ParameterSource.DEFAULT):
            continue
        if param.is_flag:
            chosen = param.opts if value else param.secondary_opts
            options += chosen[:1]
        else:
            options += [f"{param.opts[0]}={v}" for v in values if v is not None]
    return signatures.command_line(options, positionals)


def leaf_arguments(takers: Mapping[str, list[Receiver]],
                   values: Mapping[str, object]) -> dict[str, tuple[str, ...]]:
    """The arguments each leaf's command line gets for `values` (si#433): options as `--flag=value`,
    which cannot be misread whatever the value starts with, then positionals after a `--`, in the order
    the leaf's body declares them. A value left unset (None) is handed to nobody."""
    options: dict[str, list[str]] = {}
    positionals: dict[str, list[str]] = {}
    for passed, receivers_of in takers.items():
        value = values.get(passed)
        if value is None:
            continue
        for taker in receivers_of:
            if taker.positional:
                positionals.setdefault(taker.leaf, []).append(str(value))
            else:
                options.setdefault(taker.leaf, []).append(f"{taker.flag}={value}")
    return {leaf: signatures.command_line(options.get(leaf, []), positionals.get(leaf, []))
            for leaf in {*options, *positionals}}


def _passing_aggregate(mf: manifest.Manifest, group: str, name: str, spec: AggregateTask,
                       step_context: StepFactoryContext) -> Callable[..., object]:
    """An aggregate's callback with one OPTION per name it `passes:` (si#433), handed on to its leaves; which
    options, and whether each is required, is `taskgen.passed_options`, which the generated module renders too."""
    takers = receivers(mf, group, name, spec)
    params = [inspect.Parameter(
        option.name, inspect.Parameter.KEYWORD_ONLY,
        default=typer.Option(... if option.required else None, f"--{option.name.replace('_', '-')}",
                             help=option.help, show_default=not option.required),
        annotation=str if option.required else (str | None))
        for option in passed_options(takers)]
    rehearsing = rehearses(mf, group, name)     # si#1124
    if rehearsing:
        params.append(_dry_run_parameter())
    words = f"{group} {name}".replace(".", " ")

    def _aggregate(dry_run: bool = False, **values: object) -> None:
        keep = _plan_keep(mf, name, group)     # si#757, as `_command_callback`
        handed = leaf_arguments(takers, values)
        if dry_run:     # si#1124
            handed = rehearsed(words, rehearsal(mf, group, name), handed)
        raise typer.Exit(code=launcherenv.confined(keep, lambda: run_command(
            name, mf, step_context, group=group, leaf_args=handed)))

    _aggregate.__name__ = name.replace("-", "_")
    callback = cast(_Introspectable, _aggregate)
    callback.__doc__ = spec.help
    callback.__signature__ = inspect.Signature(params)
    return callback


# `version_line`, which simplon is answering (si#125, one line since si#1188), lives in `simplon.kernel.provenance`
# (si#391) beside the run transcript header's longer `provenance_line`, and the kernel may not import the cli.


def assemble(app: typer.Typer, mf: manifest.Manifest, *, product: str,
             step_context: StepFactoryContext | None = None,
             skip: frozenset[tuple[str, str]] = frozenset()) -> None:
    """Assemble a product's Typer app from its loaded manifest (#437). One sub-app per non-flat group
    (rich-panelled CI vs CD); each command is registered under its group AND again as a HIDDEN flat
    back-compat alias bound to the SAME callback, so `<product> <env> deploy up` and the bare `<product> up`
    dispatch identically (the #147 pattern, extended to the full taxonomy). A single-member flat group
    (#424: `package`) has no sub-app - its member is registered ONCE as a VISIBLE flat top-level command, so
    a bare `<product> package` runs the pipeline instead of printing group help. A MULTI-member group whose
    name equals one of its members (#592 D4: `build` = build/diff/docs) becomes a sub-app whose bare token
    runs that namesake member as the DEFAULT action (so `<product> build` still runs the pipeline) while its
    siblings register as subcommands (`<product> build diff`) plus their hidden flat aliases (`<product>
    diff`). Env-first vs agnostic panelling comes from the shared taxonomy; each callback is resolved from
    its manifest impl ("module:function"). Per-command `--help` is unchanged: help stays with each callback's
    docstring, which Typer renders. The product name only shapes the usage hints (panel + group help), so a
    second product reads in its own voice.

    `skip` names (group, command) pairs a product has already registered from its GENERATED module
    (netctl#1444), so the two mechanisms can run side by side while the migration is under way. Whole
    GROUPS are skipped, never single commands within one: a group registers exactly one sub-app, so a
    group split across both mechanisms would have each of them call `add_typer` under the same name and
    one would overwrite the other's members. A partial group is rejected here rather than producing that
    silently.

    An impl-less AGGREGATE (#896) binds a kernel-synthesized callback that runs its #895 dependency plan
    (`run_command`) instead of a resolved impl; `step_context` injects the product's `StepFactoryContext`
    for that binding and is only required when the manifest declares aggregates. Registration behaviour is
    unchanged: an aggregate registers under its group plus the hidden flat alias unless its name is
    ambiguous, exactly like a leaf.

    Help normally comes from each callback's DOCSTRING. The one exception is an impl bound to several
    commands (netctl#1406: one kernel suite-runner callback backs every declared test level, identifying
    itself by the name it was invoked as): a shared function has one docstring, so all of them would render
    the same blurb. There the manifest's per-command `help:` is used instead, which is the product's own
    wording either way.

    The assembled ROOT app also gets the kernel's footer in its epilog, one line (si#1188): the console flag
    and which simplon assembled this CLI (si#125, `version_line`), appended below any epilog the product
    declared. Group sub-apps do not get it.

    A command whose spec declares `hidden: true` (netctl#1277) stays reachable exactly as above but is
    additionally hidden from ITS GROUP's listing (the flat alias has always been hidden, unconditionally):
    a plan step named by a `depends_on` entry must be a real manifest command, yet need not clutter `--help`
    meant for a human. See the loop below for how each registration shape threads the flag.
    """
    tax = mf.taxonomy()
    clitaxonomy.check_no_shadowed_alias(tax)
    # No `lost_shortcuts` warning here: this runs on every command, `--help` included, so it would be noise on
    # stdout a caller may parse. `taskgen.render` warns at generate time instead (si#1060).
    skipped_groups = _skipped_groups(mf, skip)
    # impl refs bound to MORE than one command (see the help override in the registration loop below).
    seen: dict[str, int] = {}
    for specs in mf.tasks.values():
        for spec in specs.values():
            if isinstance(spec, Task):
                # by body, not by spelling: a coordinate names its class, a product command the function (si#400 4c)
                seen[work.body_identity(spec.impl)] = seen.get(work.body_identity(spec.impl), 0) + 1
    shared_impls = {ref for ref, count in seen.items() if count > 1}

    # a sub-app per non-flat group, in manifest order (a collapsed flat group is skipped - no sub-app, so
    # no name collision with its same-named flat command). A group-default group (D4) is a sub-app too, but
    # its bare token runs the namesake member instead of printing group help.
    group_apps: dict[str, typer.Typer] = {}
    for group in _group_paths(mf, tax, skipped_groups):
        env_first = tax.group_requires_env(group)
        if tax.is_group_default_command(group):
            ga = _group_default_app(mf.spec_for(group, group).help,
                                    _command_callback(mf, group, group, mf.spec_for(group, group),
                                                      step_context))
        else:
            # The node's DECLARED `help:` where it has one, the synthesized "<label> commands." where it
            # has not, plus the addressing hint either way - `clitaxonomy.group_help`, which the generated
            # module renders through as well so the two mechanisms cannot drift (si#75).
            node = tax.resolve_path(group)
            ga = typer.Typer(add_completion=False, no_args_is_help=True, cls=GroupNeedsACommand,
                             help=clitaxonomy.group_help(group, product, env_first=env_first,
                                                         declared=node.help if node else ""))
        group_apps[group] = ga

    # A nested group hangs from its PARENT's sub-app under its LEAF name, not from the root under its
    # dotted path (netctl#1444). Registering `support.git` on the root produced one shell token literally
    # containing a dot - invokable only as `<product> support.git <cmd>`, which is not what any help text
    # here or in the generated module claims. `_group_paths` yields ancestors first, so a parent's sub-app
    # always exists by the time its child is attached.
    for group, ga in group_apps.items():
        parent, _, leaf = group.rpartition(".")
        target = group_apps[parent] if parent else app
        panel = clitaxonomy.panel(tax.group_requires_env(group))
        target.add_typer(ga, name=leaf, rich_help_panel=panel)

    # each command under its group + a HIDDEN flat alias (same callback), spelt `clitaxonomy.flat_alias` -
    # `support claude md` is `claude-md` (si#1060); a collapsed flat group's member is
    # registered ONCE as a VISIBLE flat top-level command. The callback comes from the manifest impl
    # (spec_for: the group-scoped declaration wins, #519). A name owned by SEVERAL groups gets NO flat
    # alias - it is addressable only via its group token (`test all` vs `<env> deploy all`), so a bare
    # ambiguous token fails as unknown instead of silently picking a group. In a group-default group the
    # namesake member is the sub-app's DEFAULT action (registered on its callback above), so it is neither a
    # subcommand nor a separate top-level flat command - only its siblings register here.
    #
    # `spec.hidden` (netctl#1277) is threaded through per registration SHAPE, deliberately, because each
    # shape means something different for "absent from --help while still invocable":
    #   - a collapsed flat single-member group has exactly ONE registration (its group IS the command), so
    #     `hidden` there hides that one and only top-level entry;
    #   - an ordinary grouped command has TWO registrations, and only the GROUP one changes: the flat alias
    #     has always been hidden (the #147 back-compat pattern, unconditional), so a hidden command simply
    #     stops being the one exception that was visible somewhere;
    #   - a group-default namesake never reaches this loop (the `continue` above) and `load()` already
    #     rejects `hidden` there, so there is nothing to thread for it here.
    for group, cmds in mf.groups.items():
        if group in skipped_groups:
            continue
        panel = clitaxonomy.panel(tax.group_requires_env(group))
        default_member = tax.is_group_default_command(group)
        for name in cmds:
            if default_member and name == group:
                continue
            spec = mf.spec_for(group, name)
            fn = _command_callback(mf, group, name, spec, step_context)
            kw: _CommandKwargs = ({"context_settings": _PASSTHROUGH_CTX}
                                  if isinstance(spec, Task) and spec.passthrough_args else {})
            if isinstance(spec, Task) and work.body_identity(spec.impl) in shared_impls:
                # A callback several commands share cannot carry per-command help in its docstring, which
                # is where Typer otherwise reads it from - all of them would render the same blurb. The
                # manifest's `help:` is the canonical short summary and is per command, so it wins here
                # (netctl#1406, where one kernel suite-runner callback backs every declared test level).
                kw["help"] = spec.help
            if tax.is_flat_command_group(group):
                app.command(name=name, rich_help_panel=panel, hidden=spec.hidden, **kw)(fn)
            else:
                group_apps[group].command(name=name, hidden=spec.hidden, **kw)(fn)
                # The shortcut carries its subgroup (si#1060): `support claude md` is `claude-md`.
                alias = clitaxonomy.flat_alias(group, name)
                if not tax.is_ambiguous(alias):
                    app.command(name=alias, hidden=True, **kw)(fn)

    # The provenance line, on the ROOT app only (si#125). Twenty group screens repeating it would be
    # noise, and the top level is where a reader looks for it. The epilog is the PRODUCT's slot, so a
    # product that wrote one keeps it and the kernel's line goes below: adopting a new kernel must not
    # silently delete a line somebody wrote on purpose.
    declared = app.info.epilog
    declared = declared.strip() if isinstance(declared, str) else ""
    # The console-mode line (si#517) goes between them: `--no-tui` is stripped before Click sees the
    # argv, so Click lists it nowhere, and a person who wanted it asked for it as a new feature.
    # si#1188: the kernel's part is ONE line, the console flag and which simplon answers, joined by a dot.
    lines = [declared] if declared else []
    app.info.epilog = "\n\n".join([*lines, f"{NO_TUI_LINE} · {version_line()}"])


def _group_paths(mf: manifest.Manifest, tax, skipped: frozenset[str]) -> list[str]:
    """Every group that needs a sub-app, ANCESTORS FIRST.

    `groups:` names only the nodes that hold members, so a nested group's ancestors (`support` above
    `support.git`) can be declared in the `taxonomy:` block alone and still need a sub-app for their
    children to hang from. Ordering matters because a child is attached to its parent's app.

    A collapsed flat group is skipped: it has no sub-app, its single member is a top-level command. So is
    a group the product registered from its generated module.

    The ancestor walk itself is `clitaxonomy.group_paths` (si#58), which `simplon.tasks.taskgen` and
    `simplon.tasks.completiongen` also call - what used to be this docstring's "mirrors taskgen._group_paths"
    is now one function rather than a promise about two.
    """
    return clitaxonomy.group_paths(
        (group for group in mf.groups if group not in skipped and not tax.is_flat_command_group(group)),
        exclude=skipped)


def _skipped_groups(mf: manifest.Manifest, skip: frozenset[tuple[str, str]]) -> frozenset[str]:
    """The groups `skip` covers ENTIRELY, or a ValueError naming the ones it covers only in part.

    Half a group is the failure this exists to prevent: both mechanisms would register a sub-app under
    the same name and Click keeps one of them, so the other's members vanish from the surface with
    nothing raised. Rejecting is cheap; diagnosing that is not.
    """
    named = {group for group, _ in skip}
    partial = sorted(group for group in named
                     if set(mf.groups.get(group, ())) - {n for g, n in skip if g == group})
    if partial:
        raise ValueError(
            f"skip covers group(s) {', '.join(partial)} only in part; a group registers ONE sub-app, so "
            f"it belongs entirely to the generated module or entirely to this assembly")
    unknown = sorted(named - set(mf.groups))
    if unknown:
        raise ValueError(f"skip names group(s) the manifest does not declare: {', '.join(unknown)}")
    return frozenset(named)


#: Set by the launcher right after it refreshed the venv's dependencies (si#525): run the `claude`
#: toolchain's plugin step once, before the command. Taken off the environment when read, so the
#: `./<product>.sh <leaf>` processes a plan is made of do not each repeat it.
PLUGIN_STEP_ENV = "SIMPLON_PLUGIN_STEP"


def plugin_step_after_refresh() -> None:
    """The launcher's plugin step: once per deps refresh, reported, and NEVER a failed command.

    OFF says nothing, as in `support install`. Any other outcome is one line, FAILED included, and the
    command then runs as asked - a plugin that would not install must not cost somebody their build. An
    error the step did not foresee is a warning for the same reason.
    """
    from simplon.tasks import claudeplugins

    if os.environ.pop(PLUGIN_STEP_ENV, "") != "1":
        return
    if not _auto_install():
        return              # the product turned the automatic step off (si#583), and asked for silence
    # ON STDERR, all of it: this runs before the command a person typed, and `V=$(./<product>.sh
    # release version)` right after a deps refresh must capture the version and nothing else.
    # si#757: and with no command's `env: pass:` name set - none has been picked yet, and `claude plugin`
    # installs third-party code. Dispatch gets them back, and the command's own `confine` decides then.
    with contextlib.redirect_stdout(sys.stderr), launcherenv.withheld():
        try:
            outcome = claudeplugins.step()
        except Exception as exc:     # noqa: BLE001 - the launcher's promise is that this never stops a command
            log.warn(f"Claude Code plugins were not checked: {exc}")
            return
        if outcome.state is not claudeplugins.State.OFF:
            claudeplugins.report(outcome)


def _auto_install() -> bool:
    """False only when the product's manifest READS `claude: { auto_install: false }` (si#583).

    Anything unreadable is True, so that the step runs and reports the manifest's diagnosis as FAILED,
    as it does today. Read as False, a malformed key would silence the very line that names it.
    """
    from simplon.manifest import context as _context
    from simplon.tasks import claudeplugins

    try:
        ctx = _context.current()
        eff = claudeplugins.effective(ctx.manifest_data(), source=str(ctx.manifest_path))
    except Exception:   # noqa: BLE001 - see the docstring: the step reports it
        return True
    return eff is None or eff.auto_install


#: What a person types to ask for the headless runner; `simplon.kernel.steps.NO_TUI_ENV` is what
#: actually travels (si#223 point 3).
NO_TUI_FLAG = "--no-tui"

#: The help screen's words for it, on the root app only: the flag is read before the first command
#: word and nowhere else, so a group screen naming it would be saying something false. Since si#1188 the
#: footer is one line, so the environment spelling (`SIMPLON_NO_TUI=1`) is documented beside
#: `SIMPLON_MAX_PARALLEL` and no longer here.
NO_TUI_LINE = f"{NO_TUI_FLAG}: console instead of the UI"


def consume_no_tui(argv: list[str]) -> bool:
    """Take `--no-tui` off the argv IN PLACE and say whether it was there.

    CONSUMED HERE RATHER THAN REGISTERED ON A ROOT CALLBACK, deliberately. The root app belongs to the
    PRODUCT - `assemble` is handed one and registers no callback on it - so declaring a global option the
    Typer way would mean writing `app.callback(...)`, which silently REPLACES a callback a product wrote
    for itself. A flag that costs a product its own root callback on a kernel upgrade is not worth its
    discoverability, so the flag is stripped before Click ever sees the line and documented where
    `SIMPLON_MAX_PARALLEL` is documented.

    THE LEADING OPTION RUN AND NOTHING ELSE. A `passthrough_args` command forwards its unrecognised
    trailing args to an underlying tool, so `<product> test unit --no-tui` is pytest's token and not this
    kernel's - taking it would silently change what somebody's test runner was asked to do. Scanning only
    the options BEFORE the first ordinary token also has to happen before the env-first dispatch pops its
    own leading token, which is why this runs first in `main`: `<product> --no-tui dev build` must still
    leave `dev` where that code looks for it.

    Never UNSETS: the flag can only add to what the environment already said, so the two cannot contradict
    each other and there is no precedence rule to remember.
    """
    asked = False
    index = 1
    while index < len(argv) and argv[index].startswith("-"):
        if argv[index] == NO_TUI_FLAG:
            del argv[index]
            asked = True
            continue
        index += 1
    return asked


def consume_estate(argv: list[str], taxonomy: clitaxonomy.CommandTaxonomy, context: ProductContext,
                   environ: "os._Environ[str] | dict[str, str]") -> str | None:
    """Take `--estate <name>` off the argv IN PLACE, right after an env-first group, and export it (si#883).

    A KERNEL OPTION AT GROUP LEVEL: `<product> dev deploy --estate lab up`. Taken off the line rather than
    registered on the group's sub-app, because a group's sub-app is not always the kernel's: a product that
    renders its CLI with `taskgen` owns its groups in a module of its own (netctl's is), and an option on one
    mechanism only would be an option half the products do not have. `consume_no_tui` is the same choice.

    Exported as the name and as the resolved file, so the `./<product>.sh <leaf>` subprocesses a plan is made
    of read the same estate without being told again - each of them resolves the file again for itself
    (`hand_off_estate`), from the name. Returns the name, or None when the line names none - which is not a
    refusal here: a command that never reads the estate needs none, and the one that does refuses in
    `estates.current`.

    The manifest is read here only when the flag is there; `hand_off_estate` reads it on every run. A flag after an
    agnostic group is left to Click, whose "No such option" is already the diagnosis.
    """
    index = 1
    if index >= len(argv) or taxonomy.resolve_path(argv[index]) is None:
        return None
    path = argv[index]
    while index + 1 < len(argv) and taxonomy.resolve_path(f"{path}.{argv[index + 1]}") is not None:
        index += 1
        path = f"{path}.{argv[index]}"
    at = index + 1
    if at >= len(argv) or not taxonomy.group_requires_env(path):
        return None
    token = argv[at]
    if token == estates.FLAG:
        if at + 1 >= len(argv) or argv[at + 1].startswith("-"):
            raise TaskRefused(f"{estates.FLAG} needs an estate name after it")
        name, taken = argv[at + 1], 2
    elif token.startswith(estates.FLAG + "="):
        name, taken = token.split("=", 1)[1], 1
    else:
        return None
    document = context.manifest_data()
    spec = estates.declared(document)
    if spec is None:
        raise TaskRefused(f"{estates.FLAG} names an estate, and {context.manifest_path} declares no "
                          f"'{estates.SAID}:'")
    # si#1224: refused here, not only where a command reads it, because the file is exported below and a body
    # that reads `ESTATE_FILE_ENV` itself would otherwise deploy the flag's estate past the contradiction.
    estates.named(document, spec, environ.get(ENVIRONMENT_ENV, ""), {**environ, estates.ESTATE_ENV: name.strip()})
    resolved = estates.resolve(name.strip(), spec, context.root, environ)
    del argv[at:at + taken]
    environ[estates.ESTATE_ENV] = name.strip()
    environ[estates.ESTATE_FILE_ENV] = str(resolved)
    return name.strip()


def hand_off_estate(context: ProductContext, environment: str,
                    environ: "os._Environ[str] | dict[str, str]") -> None:
    """Export the file of the estate this run applies, for a body that is not Python and reads
    `estates.ESTATE_FILE_ENV` instead of asking `estates.current` (si#1224 review).

    Called once the environment is selected and `--estate` is taken, so the file always matches THIS run's
    estate: the explicit name, else the selected environment's `estate:`. With none, the variable stays
    unset. NEVER A REFUSAL: the command may read no estate at all, so a name that does not resolve, or two
    that contradict each other, leave it unset with a warning naming why, and a command that reads the estate
    refuses with the same reason in `estates.current`. A manifest without `cd: estates:` reads nothing."""
    document = context.manifest_data()
    spec = estates.declared(document)
    if spec is None:
        return
    try:
        name, _ = estates.named(document, spec, environment, environ)
        if name:
            environ[estates.ESTATE_FILE_ENV] = str(estates.resolve(name, spec, context.root, environ))
    except ValueError as unresolved:
        log.warn(f"{estates.ESTATE_FILE_ENV} is not set for this run: {unresolved}")


def _render(pipeline: Pipeline) -> int:
    """Draw `pipeline` in the Textual UI. The import is here, inside the call, because Textual is optional:
    a missing install raises ImportError, which `steps.dispatch` answers with the headless runner."""
    from simplon.ui.tui import run_pipeline
    return run_pipeline(pipeline)


def _walk(pipeline: Pipeline, prompt: Any) -> int:
    """Draw an acceptance walk in the Textual UI (si#394). `tui.run_walk` refuses a missing Textual itself,
    because a walk has no headless fallback."""
    from simplon.ui.tui import run_walk
    return run_walk(pipeline, prompt)


def run_host() -> runhost.RunHost:
    """What this CLI tells the kernel about a run (si#391): the product's log directory, the selected
    environment and the lab instance, each answered by the module that owns it, and the Textual UI for a
    run and for a walk."""
    return runhost.RunHost(log_directory=outputs.log_directory, environment=environment_name,
                           instance=labinstance.declared_id, render=_render, walk=_walk)


def env_token(argv: Sequence[str], environments: EnvironmentProvider, groups: Collection[str]) -> str:
    """The leading env token of a command line (`argv[0]` the program), or "" when it has none.

    A leading `--no-tui` is looked past, on a copy, so a caller before dispatch can hand the raw line.
    A word that names a GROUP is the command layer, never an env token: `netctl test unit` dispatches the
    `test` group, although `test` is also one of netctl's environments (and biz-cockpit's). Such an
    environment is reachable only through a variable - see `resolve_environment`."""
    line = list(argv)
    consume_no_tui(line)
    word = line[1] if len(line) >= 2 else ""
    return word if word in environments.names() and word not in groups else ""


def _refuse_an_environment_with_sites(name: str, where: str = "") -> None:
    """si#1419: with one site too, so that a second one breaks no script. A line for all of them does not exist."""
    try:
        product = current()
    except RuntimeError:        # a product's own test of its provider registers none, and there is no manifest to ask
        return
    if several := matrix.one_of_its_sites(name, product.manifest_data()):
        log.die(f"{where}{several}")


def resolve_environment(argv: Sequence[str], environments: EnvironmentProvider,
                        groups: Collection[str]) -> str:
    """The environment a command line targets, by THE one precedence of a run (si#1037); `main` selects
    through this function, and a product's own gate before dispatch calls it rather than copying the rule
    (netctl#2246). Reads `argv` and the process environment; changes neither.

        env token on the line  >  `DELIVERY_ENVIRONMENT` / the product's ENV_VAR  >  `environments.default()`

    ``groups`` are the manifest's group names (`context.manifest().taxonomy().groups`): a leading word
    that is a group is read as the group, never as an environment, exactly as `env_token` says.

    `DELIVERY_ENVIRONMENT` IS AN INPUT TOO. A derived rollout names each stage's environment there, in the
    kernel's own namespace, because the kernel does not know the product's variable's name when it writes a
    workflow - and a stage whose name is also a group name cannot be named by a token at all. `main` used to
    read the product's provider alone and overwrite the variable with its answer, so every stage of a
    rollout ran against the default.

    A RUN THAT CANNOT TELL REFUSES (exit 1, through `log.die`). With no token, a variable naming no declared
    environment, or the two naming different ones, is refused with both values: falling back to the default
    would deploy somewhere nobody named. A token wins over inherited variables without a check, because it
    is the line's own word. A nested run of the same product is no conflict: `main` exports both variables
    with one answer.
    """
    token = env_token(argv, environments, groups)
    if token:
        return token
    line = list(argv)
    consume_no_tui(line)
    word = line[1] if len(line) >= 2 else ""
    if word and word not in groups:
        _refuse_an_environment_with_sites(word)
    known = environments.names()
    named = {var: os.environ.get(var, "").strip() for var in (ENVIRONMENT_ENV, environments.ENV_VAR)}
    for var, name in named.items():
        if name and name not in known:
            _refuse_an_environment_with_sites(name, f"{var}={name}: ")
            log.die(f"{var}={name} names no declared environment (declared: {', '.join(sorted(known))}); "
                    f"name one of them, or unset {var} for the default")
    handed = {name for name in named.values() if name}
    if len(handed) > 1:
        said = " and ".join(f"{var}={name}" for var, name in named.items())
        log.die(f"this run is handed two environments, {said}; it cannot tell which to target. "
                f"Unset one of them, or set both to the same environment")
    return handed.pop() if handed else environments.default()


def main(*, app: typer.Typer, context: ProductContext,
         environments: EnvironmentProvider, aliases: Mapping[str, str],
         before: Callable[[str], None] | None = None) -> None:
    """Env-first dispatch for an assembled product app. Consumes a leading `dev|test|uat|prod` env token,
    applies the product's command aliases + the `help` -> `--help` shim, runs the env-gate off the manifest
    taxonomy, then hands control to Typer. Everything product-specific is injected: `app` is the assembled
    root app (with any product-only internal commands already on it), `context` yields the manifest/taxonomy,
    `environments` is the product's environments module, and `aliases` is its back-compat alias map.

    The engine hardcodes no product name, no env list and no alias table; that is why a second product runs
    the same dispatcher unchanged.

    `before` is called with the selected environment once the line is known to run a command, not to ask for help; a
    `ValueError` out of it ends the run with its message (si#1149, `cli.library`).
    """
    # BEFORE the env token is popped, because `<product> --no-tui dev build` has to leave `dev` where the
    # selection below looks for it. Setting the VARIABLE rather than passing a flag down is what makes it
    # reach the `./<product>.sh <leaf>` subprocesses a plan is made of (si#223).
    if consume_no_tui(sys.argv):
        os.environ[NO_TUI_ENV] = "1"
    # Every run starts here, a product's and simplon's own, so this is where the layers above the kernel
    # tell it what they know (si#391). Before the env token is read, because nothing below asks yet.
    runhost.register(run_host())
    # si#833: from here on every write to stdout and stderr is redacted, and the forwarded fixed names that
    # are secret (`gh`'s tokens) are registered. A command's own names are registered at its dispatch.
    secrets.install()
    secrets.register_present(launcherenv.FORWARDED_ROLES)
    # si#1224: the estate FILE is the kernel's own resolution of the estate NAME, never an input. Inherited,
    # it is a path resolved somewhere else - on the container route a host path this container cannot see,
    # forwarded with the rest of `DELIVERY_*` - so it is dropped here, on both routes, and `hand_off_estate`
    # below resolves it again for THIS run once the environment is selected. The name (`ESTATE_ENV`) is the
    # input and stays.
    os.environ.pop(estates.ESTATE_FILE_ENV, None)
    plugin_step_after_refresh()

    taxonomy = context.manifest().taxonomy()
    # si#467/si#492: ON THE CONTAINER ROUTE ONLY, the launcher that started this container has to forward the
    # union of the commands' `env: pass:` lists. The launcher is bash and carries its own rendered copy of
    # the list, so a launcher not re-rendered after the list changed would hand this kernel a variable
    # unset - indistinguishable from one the host never set. `DELIVERY_ROUTE=inside` is the launcher's
    # own statement that this is that route; the venv route has no container and nothing to compare.
    if os.environ.get("DELIVERY_ROUTE") == "inside":
        from simplon.tasks import deploy     # si#810: the names it derives are on the launcher's list too

        data = context.manifest_data()
        stale = launcherenv.stale_launcher(
            launcherenv.declared(data, str(context.manifest_path),
                                 derive=lambda command: deploy.variables_read(data, command), product=context.name),
            os.environ, launcher(context.name))
        if stale:
            log.die(stale)

    # Environment-first selection (#15): a leading `dev|test|uat|prod` token picks the target
    # environment and is consumed here; with none, the environment the run was handed applies (see
    # `resolve_environment`). So Typer only ever sees `<command> ...`, and `<product> up` == `<product> dev up`.
    # capture whether an env was given EXPLICITLY before consuming it, so an agnostic group can reject it.
    # A leading token that names a GROUP is the command layer, never an env token (`env_token`) - this
    # resolves the env/group name collision (`test` is BOTH netctl's exoscale env and the CI gate group):
    # `netctl test unit` dispatches the test GROUP, not env=test, so the whole taxonomy stays reachable.
    env = resolve_environment(sys.argv, environments, taxonomy.groups)
    env_explicit = bool(env_token(sys.argv, environments, taxonomy.groups))
    if env_explicit:
        sys.argv.pop(1)
    os.environ[environments.ENV_VAR] = env
    # ... and again in the kernel's own namespace, because the variable above is the PRODUCT's and its
    # name arrives through the injected provider - so no kernel leaf can read the answer back out of it.
    # See `context.ENVIRONMENT_ENV`; the run transcript is its first reader (si#148 item 4).
    os.environ[ENVIRONMENT_ENV] = env

    # Preserve the bash dispatcher's UX: `<product> help` -> Typer help, and the command aliases.
    if len(sys.argv) >= 2:
        if sys.argv[1] == "help":
            sys.argv[1] = "--help"
        elif sys.argv[1] in aliases:
            sys.argv[1] = aliases[sys.argv[1]]
    else:
        # si#716: no command at all - after `--no-tui` and an env token are consumed - is as incomplete
        # as a group called without one, and answers the same: the help on stderr, exit 2. A product's root
        # app is its own (`no_args_is_help=True` in every one measured), so the kernel decides it here, on
        # the argv it is handed, rather than asking each product to change its root's class.
        root = typer.main.get_command(app)
        _help_on_stderr(root.make_context(launcher(context.name), [], resilient_parsing=True))
        raise SystemExit(2)

    # si#883: `--estate` after an env-first group, once the env token is gone and the group token is first.
    # A ValueError here is the `cd: estates:` section's own refusal or the name's, each the whole diagnosis.
    try:
        consume_estate(sys.argv, taxonomy, context, os.environ)
    except ValueError as refused:
        log.die(str(refused))
    hand_off_estate(context, env, os.environ)

    # The env-gate reads the command's GROUP (from the manifest taxonomy): an agnostic group rejects an
    # explicit env; a CD group (deploy/operate/monitor) gates on the active backend so a non-local target
    # fails clean (#11) instead of mis-running the local containerlab path. `--help` is informational -> passes.
    cmd = sys.argv[1] if len(sys.argv) >= 2 else None
    asking_help = "--help" in sys.argv or "-h" in sys.argv
    verdict = taxonomy.env_verdict(cmd, env_explicit)
    if verdict == "reject-env" and not asking_help:
        log.die(f"'{cmd}' is environment-agnostic and takes no env prefix; "
                f"run '{launcher(context.name)} {cmd}'")
    if before is not None and not asking_help:
        try:
            before(env)
        except ValueError as refused:
            log.die(str(refused))
    # NO BACKEND GATE HERE, and si#298 is the measurement that ended it. `gate-backend` fires for every
    # command in an env-first group, and for five of the eight products in this family those are their
    # OWN `up`, `down` and `install` - bodies the kernel does not dispatch and has no registry for.
    # Exactly one product resolves a task to a `deploy:*` command, and one calls `backend.register`.
    #
    # So a gate here asked a question about the KERNEL's dispatch and applied it to commands the kernel
    # never dispatches. Both of this week's failures are that mismatch from either end: si#288 killed
    # four of a consumer's own commands, and si#293 had to widen the accepted set until the gate could
    # not close at all - `registry()` parses the matrix against `valid_backends`, so `env.backend` was in
    # the accepted set by construction.
    #
    # The check did not disappear; it moved to where the kernel actually needs an instance, which is
    # `tasks.deploy` - see `_environment` and `backend.resolve`. #11's concern is met there and nowhere
    # else is governed.

    # `prog_name`, and without it Click derives one nobody can type (si#58). `_detect_program_name()`
    # sees `python -m orchestrator`, because that is literally how the launcher execs the module - so
    # every usage line and every Click error message named an invocation that works only with the
    # launcher's own PYTHONPATH already exported. The product IS driven through its launcher, so that is
    # the name; it comes off `simplon.manifest.context.launcher`, the same spelling the generated workflows call
    # and the generated completion registers on.
    from simplon.adapters import nexusclient  # si#1054: and with what it loaded past the package server
    from simplon.tasks import runreport  # si#1368: a run that executed tests ends with one report over them

    with nexusclient.said_again(), runreport.of_run(sys.argv[1:]):
        run_app(app, prog_name=launcher(context.name))


def run_app(app: typer.Typer, *, prog_name: str) -> None:
    """Hand control to Typer, with a command body's refusal printed as its message alone (si#544).

    Typer installs its own excepthook whenever the app is called, so the hook `set_current` installs for
    `ManifestRefused` is gone by the time a body runs: the refusal is caught here instead, and the exit is 1,
    never "nothing to do". Every other exception keeps Typer's traceback, a genuine bug's above all, but
    without the locals of each frame, which printed every parameter value of the run.
    """
    app.pretty_exceptions_show_locals = False
    try:
        app(prog_name=prog_name)
    except TaskRefused as refused:
        sys.stderr.write(f"{refused}\n")
        raise SystemExit(1) from None
