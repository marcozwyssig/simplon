"""Render a committed module of Typer commands from a product manifest (netctl#1434, retargeted #1437).

The manifest is the MODEL: it names each task, its help, its group and any `with:` overrides. Every
SIGNATURE is introspected from the body the command delegates to - declaring it in YAML would state it
twice and let the two drift, which is the failure `impl:` already has today.

Product-agnostic on purpose (netctl#1280): the only product input is the Manifest it is handed.

The target framework is Typer, and the coupling to it lives HERE and in the template, nowhere else.
Invoke was measured during design and rejected: its command listing is a flat dotted list with no panels
and it derives short flags of its own, so netctl's help display would have had to be rebuilt by hand
(design section 0).
"""
from __future__ import annotations

import difflib
import inspect
from collections.abc import Collection, Mapping
from pathlib import Path
from typing import Callable, NamedTuple, cast

import typer

from jinja2 import Environment, FileSystemLoader, StrictUndefined

from simplon.manifest import bound, clitaxonomy, launcherenv, results, signatures, testlevels
from simplon.kernel import log
from simplon.manifest import sources as declared_sources
from simplon.model import work
from simplon.tasks import deploy, testrun
from simplon.model.work import AggregateTask, Task, resolve_ref
from simplon.manifest.context import ManifestRefused
from simplon.manifest.load import Manifest, resolve_impl

_TEMPLATES = Path(__file__).resolve().parents[1] / "templates"

# The rich panels the root listing is split into are `clitaxonomy.panel`'s, the one copy `simplon.cli` lists by
# too, because the generated module IS the assembly now (si#1188: by purpose, not by environment).

# What Click needs so a command forwards its unrecognised trailing args to the tool behind it. Per
# COMMAND, which is the property that matters: an unknown flag stays an error on every other command.
_PASSTHROUGH_CTX = {"allow_extra_args": True, "ignore_unknown_options": True}


class _Param(NamedTuple):
    name: str
    literal: str | None      # None for a REQUIRED parameter: it must not gain a default
    presentation: object = None   # the manifest's `params:` entry, or None when it declares nothing
    type_hint: str | None = None  # the annotation the wrapper carries; None when none can be written
    pinned: bool = False          # fixed by `with:`, so it is not a command-line parameter at all
    declared: str | None = None   # si#1336: its `signatures.Parameter` as source, where the call goes through `handed`


def _params(body: Callable[..., object], overrides: Mapping[str, object], presentation: Mapping,
            *, where: str, left_out: tuple[str, ...] = ()) -> list[_Param]:
    """The body's payload parameters: which reach the command line, and with what default.

    **`with:` PINS** (netctl#1442). A parameter the manifest fixes leaves the wrapper's signature and the
    call passes the literal, so it is not a command-line parameter at all.

    That is one rule rather than two. Substituting the value as a DEFAULT instead reads the same for an
    optional parameter and is wrong for a required one: the body declared it mandatory, and giving it a
    default moves the failure out of the CLI parser into whatever the body does with a value nobody
    passed. Pinning a required parameter is also a designed use - design section 6 replaces
    `typer.Context.info_name` in the suite runner with a generator-supplied `gate(name="system")`, where
    `name` is required - so rejecting the combination would have removed the feature the key exists for.

    A parameter that should stay settable simply does not belong in `with:`. One in `left_out` is neither offered nor
    passed.
    """
    out: list[_Param] = []
    for param in signatures.bindable(body):
        if param.name in left_out:
            continue
        shown, hint = presentation.get(param.name), signatures.annotation(param)
        if param.name in overrides:
            if shown is not None:
                raise ValueError(
                    f"{where}: `{param.name}` is fixed by `with:` and also described in `params:`, but a "
                    f"pinned parameter has no command line to appear on - drop one of the two")
            out.append(_Param(param.name, signatures.literal(overrides[param.name], where=where),
                              shown, hint, pinned=True))
        elif param.required:
            out.append(_Param(param.name, None, shown, hint, declared=_declared(param, "None")))
        else:
            default = signatures.literal(param.default, where=where)
            out.append(_Param(param.name, "None" if signatures.default_as_text(param) else default, shown, hint,
                              declared=_declared(param, default)))
    return out


def _declared(param: signatures.Parameter, default: str) -> str | None:
    """`param` as source for `signatures.handed`, or None where its value needs no handing (si#1336)."""
    if not signatures.needs_handing(param):
        return None
    text = "" if param.annotation is inspect.Parameter.empty else f", {signatures.source(param.annotation)!r}"
    return f"_signatures.Parameter({param.name!r}, {default}, {param.required}{text})"


def _signature(params: list[_Param], *, takes_context: bool) -> str:
    """The wrapper's parameter list as source.

    A pinned parameter is absent here and present in the CALL: `with:` fixes it, so it is not on the
    command line (netctl#1442).

    A body that declares a CLI context gets one: the wrapper takes `ctx: typer.Context` and forwards it,
    which is exactly how `simplon.cli.assemble` binds such a body today (it reads `ctx.args`, which is
    how `passthrough_args` reaches the tool behind the command). Typer does not treat `ctx` as a CLI
    parameter, so it stays invisible on the command line. Moving those bodies to a plain `extra: list[str]`
    parameter is a later step and a separate diff.
    """
    parts = ["ctx: typer.Context"] if takes_context else []
    parts += [signatures.option_decl(p.name, p.literal, p.presentation, p.type_hint)
              for p in params if not p.pinned]
    return ", ".join(parts)


def _call(target: str, params: list[_Param], *, takes_context: bool, impl: str) -> str:
    """The delegation into the body: the context positionally if it wants one, the payload by keyword.

    A PINNED parameter is passed as its literal - it never reached the command line, so there is no
    variable in scope to forward. `target` is what is called, `impl` the function as the manifest names it.
    """
    args = ["ctx"] if takes_context else []
    for p in params:
        value = p.literal if p.pinned else p.name
        if p.declared:
            value = f"_signatures.handed({p.name}, {p.declared}, impl={impl!r})"
        args.append(f"{p.name}={value}")
    return f"{target}({', '.join(args)})"


def _docstring(spec, body: object) -> str:
    """The wrapper's docstring, which is what Typer renders as the command's help summary.

    Task help wins, then the command's, then the body's docstring: an instance's own wording is instance
    data, a template's is the fallback, and the body's is the last resort for a command nobody described
    (netctl#1469 spec 3.7). This replaces the rule where a non-shared body's docstring beat the
    manifest - an artefact of the reflective assembly, which bound the body itself as the callback.
    """
    if spec.help:
        return spec.help
    doc = (getattr(body, "__doc__", None) or "").strip()
    return doc or spec.help


def _kwargs(spec) -> str:
    """The registration kwargs a command carries beyond its name, as source."""
    out = []
    if isinstance(spec, Task) and spec.passthrough_args:
        out.append(f"context_settings={_PASSTHROUGH_CTX!r}")
    return "".join(", " + kw for kw in out)


class Receiver(NamedTuple):
    """One planned leaf that takes a value its aggregate passes (si#433), and how ITS command line spells it."""
    leaf: str
    positional: bool
    flag: str
    required: bool
    help: str | None


def receivers(mf: Manifest, group: str, name: str,
              spec: AggregateTask | Task, *, exclude: str = "") -> dict[str, list[Receiver]]:
    """For each parameter aggregate `group name` passes (si#433): the planned leaves that take it
    UNPINNED, in plan order, each with the form ITS OWN command line gives that parameter.

    The form is the leaf's, not the aggregate's, because the value lands on the leaf's command line:
    `release:tag`'s `tag` is required and so a POSITIONAL, `release:notes`' has a default and so is
    `--tag`. It is decided by `signatures.shape`, the one decision both CLI mechanisms already share.

    Here rather than in `simplon.cli` since si#1155: the generated module binds `passes:` too, and it is rendered
    from these receivers, so both mechanisms hand a value on to the same leaves in the same form.

    Refuses, naming the aggregate: a passed name no planned leaf takes unpinned (the declaration would
    reach nobody - the failure `passes:` exists to end), a FLAG (a value with no text form to hand on),
    and a body whose default is a Typer object (its spelling lives in that object, not in the manifest).
    """
    where = f"{group} {name}"
    tree = mf.plan_tree_for(name, group=group)
    out: dict[str, list[Receiver]] = {passed: [] for passed in spec.passes}
    for leaf in tree.leaves():
        if leaf.name == exclude:      # si#1126: a leaf that plans is handed its own values whole
            continue
        leaf_spec = cast(Task, leaf.spec)
        params = signatures.bindable(resolve_impl(leaf_spec))
        for param in params:
            if param.name not in out or param.name in (*(leaf_spec.with_ or {}), *testlevels.left_out(leaf_spec)):
                continue
            if signatures.is_flag(param):
                raise ManifestRefused(f"{where}: passes `{param.name}`, which `{leaf.path}` takes as a flag - "
                                      f"`passes:` hands on a value, and a flag has none to hand")
            if isinstance(param.default, (typer.models.OptionInfo, typer.models.ArgumentInfo)):
                raise ManifestRefused(f"{where}: passes `{param.name}`, whose spelling `{leaf.path}` declares in "
                                      f"a Typer default - declare it under the command's `params:` instead")
            presentation = (leaf_spec.params or {}).get(param.name)
            form = signatures.shape(param.name, required=param.required, presentation=presentation)
            positional = signatures.positional(param, presentation)
            flag = form.decls[0] if form.decls else f"--{param.name.replace('_', '-')}"
            out[param.name].append(Receiver(leaf.name, positional, flag, param.required,
                                            getattr(presentation, "help", None)))
    for passed, takers in out.items():
        if not takers:
            raise ManifestRefused(f"{where}: passes `{passed}`, but no leaf it plans takes it unpinned - "
                                  f"planned are {', '.join(leaf.path for leaf in tree.leaves())}")
    return out


#: si#1124: the parameter a rehearsal hands a publishing leaf, and the switch a plan is rehearsed with.
DRY_RUN = "dry_run"
DRY_RUN_FLAG = "--dry-run"
DRY_RUN_HELP = ("Rehearse the plan: run every leaf that publishes nothing, hand --dry-run to every leaf that "
                "publishes and takes it, and refuse before anything runs where a publishing leaf takes none.")


#: si#1300: commands that publish nothing and still get their `dry_run` on a rehearsal: they read what
#: `release:github-attach` leaves behind, which a rehearsal does not attach, so run as they are they could only be
#: red. Here for the command line (`rehearsal`) and for the derived release (`releasepipeline`) alike.
REHEARSED_UNPUBLISHED: frozenset[str] = frozenset({"build:homebrew-binary-formula", "test:homebrew-binary-formula"})


class Rehearsal(NamedTuple):
    """What a plan rehearsed with `--dry-run` hands its leaves (si#1124): the flag each publishing leaf that takes
    `dry_run` unpinned gets, by leaf word, and, for each publishing leaf that cannot be rehearsed, why."""
    flags: dict[str, str]
    blocked: tuple[str, ...]


def rehearses(mf: Manifest, group: str, name: str, *, exclude: str = "") -> bool:
    """Whether command `group name` offers `--dry-run` (si#1124, Marco's choice (b)): its plan holds a leaf whose
    command publishes, `exclude` (a leaf that plans) aside. A plan that publishes nothing has nothing to rehearse:
    offered there, `--dry-run` would run it for real - `deploy all --dry-run` deploying - so it is not offered, and
    a `test` or `deploy` aggregate keeps its command line and its generated bytes."""
    return any(cast(Task, leaf.spec).publishes
               for leaf in mf.plan_tree_for(name, group=group).leaves() if leaf.name != exclude)


def rehearsal(mf: Manifest, group: str, name: str, *, exclude: str = "") -> Rehearsal:
    """How command `group name`'s plan is rehearsed (si#1124), decided once for both CLI mechanisms - the rule
    the derived release workflow already reads off `publishes:` (si#490 decision 5, si#916):

    - a leaf whose command does not publish runs as it is: building and testing IS the rehearsal - but for
      `REHEARSED_UNPUBLISHED`, handed `dry_run` unless `with:` pins it (si#1300);
    - a publishing leaf that takes `dry_run` unpinned is handed its own flag for it (`signatures.shape`);
    - one that pins `dry_run: true` with `with:` is rehearsed already and handed nothing;
    - one that takes no `dry_run`, pins it to anything but true, or reads it positionally cannot be rehearsed,
      and is named in `blocked` - the caller refuses the whole rehearsal before a leaf runs, because running it
      for real would be a dry run that published, and skipping it a rehearsal that reads green over a leaf
      nobody rehearsed.

    `exclude` is a leaf that plans (si#1126): its own `--dry-run` reaches its own step through the line it replays.
    Decides; refuses nothing - the refusal is the caller's, at run time, when `--dry-run` was given."""
    flags: dict[str, str] = {}
    blocked: list[str] = []
    for leaf in mf.plan_tree_for(name, group=group).leaves():
        spec = cast(Task, leaf.spec)
        if leaf.name != exclude and spec.command in REHEARSED_UNPUBLISHED and DRY_RUN not in (spec.with_ or {}):
            flags[leaf.name] = DRY_RUN_FLAG
        if leaf.name == exclude or not spec.publishes:
            continue
        what = f"`{leaf.path}` ({spec.command or spec.impl})"
        params = {p.name: p for p in signatures.bindable(resolve_impl(spec))}
        param = params.get(DRY_RUN)
        if param is None:
            blocked.append(f"{what} publishes and takes no `{DRY_RUN}`")
            continue
        pinned = (spec.with_ or {})
        if DRY_RUN in pinned:
            if pinned[DRY_RUN] is not True:
                blocked.append(f"{what} publishes and pins `{DRY_RUN}` to {pinned[DRY_RUN]!r} with `with:`")
            continue
        presentation = (spec.params or {}).get(DRY_RUN)
        if signatures.positional(param, presentation):
            blocked.append(f"{what} publishes and takes `{DRY_RUN}` positionally, not as a flag")
            continue
        form = signatures.shape(DRY_RUN, required=param.required, presentation=presentation)
        flags[leaf.name] = next((d for d in form.decls if d.startswith("--")), DRY_RUN_FLAG) if form.declared \
            else DRY_RUN_FLAG
    return Rehearsal(flags, tuple(blocked))


class Passed(NamedTuple):
    """One option an aggregate that `passes:` takes on its own command line (si#433): its name, whether the
    command line requires it, and its help."""
    name: str
    required: bool
    help: str


def passed_options(takers: Mapping[str, list[Receiver]]) -> list[Passed]:
    """The options of an aggregate that `passes:` (si#433), decided once for both CLI mechanisms (si#1155).

    Required where any receiving leaf requires it: `release all` without `--tag` is refused by the command line
    before a leaf runs, rather than stopping at its first leaf with "which release?". Where every receiver has a
    default the option defaults to None, and None is handed to nobody - each leaf then keeps its own default
    rather than one the aggregate invented.
    """
    return [Passed(passed, any(t.required for t in receivers_of),
                   next((t.help for t in receivers_of if t.help), None)
                   or f"Handed to {', '.join(t.leaf for t in receivers_of)}.")
            for passed, receivers_of in takers.items()]


def planning_receivers(mf: Manifest, group: str, name: str, spec: Task,
                       own: Collection[str]) -> dict[str, list[Receiver]]:
    """What a leaf that plans (si#1126) hands on: for each name it `passes:`, the leaves of its plan that take it.

    What it passes is its OWN parameter - `own`, the names on its command line - so a name its command does not take
    there is refused: there is no value to pass. The leaf itself is excluded, because it is handed its own values
    whole (`simplon.cli.replayed`).
    """
    foreign = [passed for passed in spec.passes if passed not in own]
    if foreign:
        raise ManifestRefused(
            f"{group} {name}: passes {', '.join(f'`{p}`' for p in foreign)}, which its own command does not take on "
            f"its command line - a leaf that plans hands on its own parameters, so there is no value to pass")
    return receivers(mf, group, name, spec, exclude=mf.word_for(group, name)) if spec.passes else {}


def render(manifest: Manifest, *, source: str, product: str,
           groups: frozenset[str] | None = None) -> str:
    """The generated module's text for this manifest. Deterministic: same manifest, same bytes.

    `product` shapes only the usage hints (the CD panel and each group's blurb), exactly as it does in the
    reflective assembly, so a second *ctl product reads in its own voice from the same generator.

    `groups` restricts the render to a subset of the taxonomy, which is how a product migrates off the
    reflective assembly without one all-or-nothing PR (netctl#1444). Per GROUP rather than per command,
    and that is forced rather than chosen: a group registers ONE sub-app, so a group split across the two
    mechanisms would have both of them call `add_typer` under the same name and one would overwrite the
    other's members. `None` renders everything.

    The generated module names what it covers in `COVERED`, so the product can tell the reflective
    assembly to leave those groups alone rather than restating the list on both sides.
    """
    tax = manifest.taxonomy()
    clitaxonomy.check_no_shadowed_alias(tax)
    for line in clitaxonomy.lost_shortcuts(tax):
        log.warn(line)
    selected = _selected(manifest, groups)
    tasks: list[dict[str, object]] = []
    imports: list[str] = []
    body: list[str] = []
    has_aggregate = False
    uses_results = False
    uses_bound = False
    # si#757: a manifest whose commands pass no name has nothing for a launcher to forward, so its module
    # stays as it was; otherwise every command is confined to the names it (or its plan) declares. si#810: a
    # task bound to a command the kernel derives names for (`deploy:up`) makes the launcher forward them, so
    # it counts as passing; what it derives is asked when it runs, so a changed environment needs no render.
    # si#1184: so does a `token: app` command, whose App token the launcher forwards.
    passes_any = any(isinstance(spec, Task) and (spec.env_pass or spec.command in deploy.READS
                                                        or launcherenv.app_token(spec.token))
                     for members in manifest.tasks.values() for spec in members.values())
    # si#873: a `sources:` secret is on the launcher's list too, so every command is confined and only
    # `support sources` keeps it; a manifest without one renders as before.
    passes_any = passes_any or any(source.secret for source in manifest.sources)
    uses_env_pass = passes_any
    uses_derived = False
    uses_sources = False
    uses_plan_args = False
    uses_rehearsal = False
    uses_signatures = False

    # Every function first, so the module reads as a list of what a command IS before how it is wired.
    funcs = _function_names(manifest)
    for group, members in manifest.tasks.items():
        if group not in selected:
            continue
        for name, spec in members.items():
            where = f"`{group} {name}`"
            func = funcs[(group, name)]
            if isinstance(spec, Task):
                module, attribute = spec.impl.split(":", 1)
                if module not in imports:
                    imports.append(module)
                impl_body = work.body_of(spec, where=where)
                takes_ctx = signatures.takes_context(impl_body)
                params = _params(impl_body, spec.with_, spec.params, where=where, left_out=testlevels.left_out(spec))
                # si#400 4c: a catalogue coordinate names its command CLASS; calling the class would only build
                # an instance and run nothing, with rc 0 - so the generated call goes through its `run`
                is_class = isinstance(resolve_ref(spec.impl, where), type)
                target = f"{module}.{attribute}().run" if is_class else f"{module}.{attribute}"
                call = _call(target, params, takes_context=takes_ctx, impl=spec.impl)
                uses_signatures = uses_signatures or any(p.declared for p in params)
                # si#344 C.3: a command bound to produce an artifact has its call wrapped in the result
                # check - `before` is the first argument, so it is evaluated before the body runs, and
                # `held` turns an rc 0 that wrote no test result into 1 (`simplon.manifest.results`).
                produced = tuple(a for names in spec.produces.values() for a in names)
                if produced:
                    uses_results = True
                    wrapped = f"_results.held(_results.before({produced!r}), _rc({call}))"
                else:
                    wrapped = f"_rc({call})"
                # si#434: a command bound to evidence reads it first, and a release whose evidence is not
                # green never calls its body; si#439: the body runs inside the guard, so it can ask what
                # the records ran (`results.tested`).
                evidence = results.evidence_of(spec)
                if evidence:
                    uses_results = True
                    wrapped = f"_results.guarded({evidence!r}, lambda: {wrapped})"
                # si#492: this command's `env: pass:` reaches its own `toolchain:run` line and no other's.
                if spec.env_pass:
                    uses_env_pass = True
                    wrapped = f"_launcherenv.within({spec.env_pass!r}, lambda: {wrapped})"
                # si#553: the names bound to a list port (no `param`) reach the body through `bound.names`;
                # outside `guarded`, so the body sees both.
                listed = bound.of(spec)
                if listed:
                    uses_bound = True
                    wrapped = f"_bound.within({listed!r}, lambda: {wrapped})"
                # si#1184: a `token: app` command is not run in Actions without the App token its step minted.
                if spec.token == "app":
                    words = f"{group} {name}".replace(".", " ")
                    wrapped = f"_launcherenv.app_token_held({words!r}, lambda: {wrapped})"
                # si#757: every name the launcher forwarded that this command did not declare is unset first;
                # a body that runs gates calls other commands' bodies here, so it keeps them all. si#1184: a
                # `token: app` command keeps its App token.
                if passes_any and not testrun._runs_gates(impl_body):
                    keep = repr((*spec.env_pass, *launcherenv.app_token(spec.token)))
                    if spec.command in deploy.READS:
                        uses_derived = True
                        keep = f"{keep} + _deploy.variables_kept({spec.command!r})"
                    # si#873: what the `sources:` section derives is kept by `support sources` alone.
                    if spec.command == declared_sources.COMMAND:
                        uses_sources = True
                        keep = f"{keep} + _sources.variables_kept({spec.command!r})"
                    wrapped = f"_launcherenv.confined({keep}, lambda: {wrapped})"
                if spec.depends_on:
                    # si#1126/si#1155: a leaf that plans runs its command alone as a plan's step - `wrapped` - and its
                    # plan when typed, handing on what it `passes:` and its own line to its own step, as
                    # `simplon.cli._planning_leaf` does: the same receivers, the same mark, the same replay.
                    has_aggregate = uses_plan_args = True
                    takers = planning_receivers(manifest, group, name, spec,
                                                [p.name for p in params if not p.pinned])
                    handed = f"**{_handed(takers)}, " if takers else ""
                    own_line = f"{manifest.word_for(group, name)!r}: _cli.replayed()"
                    given = f"{{{handed}{own_line}}}"
                    if DRY_RUN in [p.name for p in params if not p.pinned] and rehearses(
                            manifest, group, name, exclude=manifest.word_for(group, name)):
                        # si#1124: its own `--dry-run` rehearses its plan too, as `simplon.cli._planning_leaf`
                        uses_rehearsal = True
                        rehearse = _rehearsed(manifest, group, name, given, exclude=manifest.word_for(group, name))
                        given = f"({rehearse} if {DRY_RUN} is True else {given})"
                    plan = f"_plan_with({name!r}, {group!r}, {given})"
                    if passes_any:
                        plan, derived, sourced = _confined_plan(manifest, name, group, plan)
                        uses_derived, uses_sources = uses_derived or derived, uses_sources or sourced
                    tasks.append({"func": func, "help_repr": repr(_docstring(spec, impl_body)),
                                  "signature": _signature(params, takes_context=takes_ctx),
                                  "words": repr(f"{group} {name}".replace(".", " ")), "step": wrapped,
                                  "call": plan})
                    continue
                tasks.append({"func": func, "help_repr": repr(_docstring(spec, impl_body)),
                              "signature": _signature(params, takes_context=takes_ctx),
                              "words": None, "step": None, "call": wrapped})
            else:
                # An impl-less AGGREGATE has no body to wrap: it expands through its dependency plan,
                # which the product dispatches. Skipping it would delete a real, invocable command
                # (`netctl build`, `netctl test all`) from the surface.
                #
                # `passes:` (si#433, si#1155): one option per passed name, decided as `simplon.cli` decides it
                # (`passed_options`), handed on through the dispatcher's `leaf_args`.
                #
                # si#1124: and `--dry-run` where its plan publishes (`rehearses`), as `simplon.cli` gives it.
                rehearsing = rehearses(manifest, group, name)
                signature = _DRY_RUN_DECL if rehearsing else ""
                call = f"_plan({name!r}, {group!r})"
                if rehearsing:
                    uses_rehearsal = True
                    rehearse = _rehearsed(manifest, group, name, "{}")
                    call = f"(_plan_with({name!r}, {group!r}, {rehearse}) if {DRY_RUN} else {call})"
                if isinstance(spec, AggregateTask) and spec.passes:
                    uses_plan_args = True
                    takers = receivers(manifest, group, name, spec)
                    signature = ", ".join([*(_passed_decl(option) for option in passed_options(takers)),
                                           *([_DRY_RUN_DECL] if rehearsing else [])])
                    handed = _handed(takers)
                    if rehearsing:
                        handed = f"{_rehearsed(manifest, group, name, handed)} if {DRY_RUN} else {handed}"
                    call = f"_plan_with({name!r}, {group!r}, {handed})"
                has_aggregate = True
                if passes_any:
                    call, derived, sourced = _confined_plan(manifest, name, group, call)
                    uses_derived, uses_sources = uses_derived or derived, uses_sources or sourced
                tasks.append({"func": func, "help_repr": repr(spec.help), "signature": signature,
                              "words": None, "step": None, "call": call})

    if uses_plan_args:
        # si#1155: these commands hand arguments to their plan, and a dispatcher that cannot take them would run
        # the leaves without them - refused here, before any command runs.
        body.append("if aggregate is not None and not _cli.takes_leaf_args(aggregate):")
        body.append('    raise ValueError("this manifest declares commands that hand arguments to their plan '
                    '(`passes:`, a leaf that plans); register(aggregate=...) must take a `leaf_args` keyword '
                    'and hand it to run_command(..., leaf_args=leaf_args)")')
    if has_aggregate:
        body.append("if aggregate is None:")
        body.append('    raise ValueError("this manifest declares impl-less aggregates; '
                    'register(aggregate=...) is required to bind them")')
        body.append("global _aggregate")
        body.append("if _aggregate is not None and _aggregate is not aggregate:")
        body.append('    raise ValueError("this module is already registered with a different '
                    'aggregate dispatcher; it belongs to one manifest and one product")')
        body.append("_aggregate = aggregate")

    # One sub-app per non-flat group. A collapsed single-member flat group gets none - its member IS the
    # group token, so a sub-app would collide with it.
    apps: dict[str, str] = {}
    for group in _group_paths(manifest):
        if group not in selected or tax.is_flat_command_group(group):
            continue
        # `_g_` prefixed, and not merely for tidiness: a group-default group's sub-app variable would
        # otherwise SHADOW the module-level function of the same name, so its own callback would call the
        # Typer object instead of the command (`build = typer.Typer(...)` over `def build()`).
        var = "_g_" + signatures.identifier(group.replace(".", "_"), where=f"group `{group}`")
        apps[group] = var
        env_first = tax.group_requires_env(group)
        node = tax.resolve_path(group)
        help_text = clitaxonomy.group_help(group, product, env_first=env_first,
                                           declared=node.help if node else "")
        if group not in manifest.groups:
            # An ANCESTOR node: declared in the taxonomy, holding subgroups rather than members of its
            # own (`support` above `support.git`). It still needs a sub-app for its children to hang
            # from, and it renders its OWN `help:` like any other group - the gap this branch used to
            # record ("not carried on TaxonomyNode today") is closed by si#75.
            body.append(f"{var} = typer.Typer(add_completion=False, no_args_is_help=True, cls=_Group, "
                        f"help={help_text!r})")
        elif tax.is_group_default_command(group):
            # #592 D4: the bare token runs the namesake member as the group's DEFAULT action, so
            # `<product> build` still runs the pipeline while `<product> build diff` dispatches a sibling
            # and `--help` renders the listing before the callback runs.
            body.append(f"{var} = typer.Typer(add_completion=False, invoke_without_command=True, "
                        f"no_args_is_help=False, help={manifest.spec_for(group, group).help!r})")
            body.append(f"@{var}.callback(invoke_without_command=True)")
            body.append(f"def {var}_default(ctx: typer.Context) -> None:")
            body.append("    if ctx.invoked_subcommand is None:")
            body.append(f"        {funcs[(group, group)]}()")
        else:
            body.append(f"{var} = typer.Typer(add_completion=False, no_args_is_help=True, cls=_Group, "
                        f"help={help_text!r})")

    for group, var in apps.items():
        panel = clitaxonomy.panel(tax.group_requires_env(group))
        parent, _, leaf = group.rpartition(".")
        target = apps[parent] if parent else "app"
        body.append(f"{target}.add_typer({var}, name={leaf!r}, rich_help_panel={panel!r})")

    # Each command under its group, plus the HIDDEN flat back-compat alias bound to the SAME function.
    for group, names in manifest.groups.items():
        if group not in selected:
            continue
        spec_of = {name: manifest.spec_for(group, name) for name in names}
        panel = clitaxonomy.panel(tax.group_requires_env(group))
        default_member = tax.is_group_default_command(group)
        for name in names:
            if default_member and name == group.rpartition(".")[2]:
                continue      # the namesake is the sub-app's callback, registered above
            spec = spec_of[name]
            func, kw = funcs[(group, name)], _kwargs(spec)
            if tax.is_flat_command_group(group):
                body.append(f"app.command(name={name!r}, rich_help_panel={panel!r}, "
                            f"hidden={spec.hidden!r}{kw})({func})")
            else:
                body.append(f"{apps[group]}.command(name={name!r}, hidden={spec.hidden!r}{kw})({func})")
                # A word owned by SEVERAL groups gets NO flat alias: a bare ambiguous token must fail as
                # unknown rather than silently pick one owner (`test all` vs `<env> deploy all`). The word
                # carries its subgroup (si#1060): `support claude md` is `claude-md`.
                alias = clitaxonomy.flat_alias(group, name)
                if not tax.is_ambiguous(alias):
                    body.append(f"app.command(name={alias!r}, hidden=True{kw})({func})")

    env = Environment(loader=FileSystemLoader(str(_TEMPLATES)), undefined=StrictUndefined,
                      trim_blocks=True, lstrip_blocks=True, keep_trailing_newline=True)
    covered = sorted((group, name) for group in selected
                     for name in manifest.groups.get(group, ()))
    return env.get_template("cli.py.j2").render(source=source, imports=sorted(imports),
                                                tasks=tasks, body=body, covered=covered,
                                                has_aggregate=has_aggregate, uses_results=uses_results, uses_bound=uses_bound,
                                                uses_env_pass=uses_env_pass, uses_derived=uses_derived,
                                                uses_sources=uses_sources, uses_plan_args=uses_plan_args,
                                                uses_rehearsal=uses_rehearsal, uses_signatures=uses_signatures)


def _confined_plan(manifest: Manifest, name: str, group: str, call: str) -> tuple[str, bool, bool]:
    """`call`, a plan's dispatch, confined to what its leaves keep of the launcher's list (si#757): every planned
    leaf's `env: pass:`, what the kernel derives for a planned `deploy:up` (si#810) and for `support:sources`
    (si#873). With whether the module needs `_deploy` and `_sources` for it."""
    tree = manifest.plan_tree_for(name, group=group)
    keep = repr(launcherenv.of_plan(tree))
    derived = tuple(t for t in launcherenv.commands_of_plan(tree) if t in deploy.READS)
    if derived:
        keep = f"{keep} + _deploy.variables_kept({', '.join(map(repr, derived))})"
    sourced = declared_sources.COMMAND in launcherenv.commands_of_plan(tree)
    if sourced:
        keep = f"{keep} + _sources.variables_kept({declared_sources.COMMAND!r})"
    return f"_launcherenv.confined({keep}, lambda: {call})", bool(derived), sourced


def _handed(takers: Mapping[str, list[Receiver]]) -> str:
    """The source that computes, from the command's own parameters, what each planned leaf is handed (si#1155):
    `simplon.cli.leaf_arguments` over the receivers this render found, as the reflective assembly calls it."""
    found = ", ".join(f"{passed!r}: [{', '.join(f'_cli.{taker!r}' for taker in takers_of)}]"
                      for passed, takers_of in takers.items())
    values = ", ".join(f"{passed!r}: {passed}" for passed in takers)
    return f"_cli.leaf_arguments({{{found}}}, {{{values}}})"


#: si#1124: `simplon.cli._dry_run_parameter` as source - `Annotated`, so a direct call is a real run.
_DRY_RUN_DECL = f"{DRY_RUN}: Annotated[bool, typer.Option({DRY_RUN_FLAG!r}, help={DRY_RUN_HELP!r})] = False"


def _rehearsed(manifest: Manifest, group: str, name: str, handed: str, *, exclude: str = "") -> str:
    """The source that hands a rehearsed plan its arguments (si#1124): `handed` through `simplon.cli.rehearsed`, with
    the `rehearsal` this render decided and the dispatcher `register` bound."""
    plan = rehearsal(manifest, group, name, exclude=exclude)
    words = f"{group} {name}".replace(".", " ")
    return f"_cli.rehearsed({words!r}, _cli.{plan!r}, {handed}, _aggregate)"


def _passed_decl(option: Passed) -> str:
    """One option of an aggregate that `passes:`, as source - the twin of `simplon.cli._passing_aggregate`'s."""
    flag = f"--{option.name.replace('_', '-')}"
    if option.required:
        return f'{option.name}: str = typer.Option(..., "{flag}", help={option.help!r}, show_default=False)'
    return f'{option.name}: str | None = typer.Option(None, "{flag}", help={option.help!r}, show_default=True)'


def _selected(manifest: Manifest, groups: frozenset[str] | None) -> frozenset[str]:
    """The group paths this render covers, ancestors included.

    An ancestor is pulled in even when the caller did not name it: `support.git` cannot be registered
    without a `support` sub-app to hang from, and asking a product to list both would be bookkeeping the
    generator can do for it.
    """
    if groups is None:
        return frozenset(_group_paths(manifest))
    unknown = sorted(set(groups) - set(_group_paths(manifest)))
    if unknown:
        raise ValueError(f"cannot generate group(s) the manifest does not declare: {', '.join(unknown)}")
    out: set[str] = set()
    for group in groups:
        parts = group.split(".")
        out.update(".".join(parts[:depth]) for depth in range(1, len(parts) + 1))
    return frozenset(out)


def unrenderable(manifest: Manifest) -> dict[tuple[str, str], str]:
    """Every command whose wrapper cannot be written, and why.

    The blocker is always the same shape: a default that is not a literal, which today means a body still
    carrying `typer.Option` / `typer.Argument` in its signature. A product uses this to prove that the
    groups it has NOT migrated are held back by a real body rather than by forgetfulness - which is what
    keeps the migration a ratchet instead of a list someone stops updating.

    PER COMMAND, and that is the whole of it. `render` can also fail on a manifest-WIDE identifier clash
    (`_function_names`), which belongs to no single command and is a manifest defect rather than migration
    state. A caller that wants both must ask for both - `render(groups=frozenset())` renders nothing and
    still runs that check, which is how a product asserts no clash is hiding behind an empty report here.
    """
    out: dict[tuple[str, str], str] = {}
    for group, members in manifest.tasks.items():
        for name, spec in members.items():
            if not isinstance(spec, Task):
                continue
            where = f"`{group} {name}`"
            try:
                _params(work.body_of(spec, where=where), spec.with_, spec.params, where=where, left_out=testlevels.left_out(spec))
            except ValueError as exc:
                out[(group, name)] = str(exc)
    return out


def _group_paths(manifest: Manifest) -> list[str]:
    """Every group that needs a sub-app, ancestors first.

    `groups:` names only the nodes that HOLD members. A nested group's ancestors (`support` above
    `support.git`) hold none and are declared in the `taxonomy:` block, yet each still needs a sub-app
    for its children to hang from - and it must exist before them, which is why the order matters.

    The walk lives in `clitaxonomy.group_paths` since si#58, shared with `simplon.cli` and
    `simplon.tasks.completiongen`: three mechanisms render the same tree, so the tree is computed once.
    """
    return clitaxonomy.group_paths(manifest.groups)


def _function_names(manifest: Manifest) -> dict[tuple[str, str], str]:
    """One Python identifier per command, proven unique across the whole module.

    A name declared in several groups is qualified with its group, because two `def all(...)` in one
    module would silently shadow each other - the second definition wins and `test all` would run the
    deploy plan.

    Qualifying is not enough on its own, which is why this ends in a uniqueness check rather than in the
    qualification. The invented `test_all` can collide with a command literally NAMED `test_all` in some
    third group: that one is unambiguous by its bare name, so it is not qualified, and the two land on
    one identifier. Python then binds the second `def` over the first and the wrong body is dispatched -
    the exact failure the qualification exists to prevent, one shape further out.

    There is no automatic disambiguation to reach for here. A generated suffix would make the identifier
    depend on manifest ORDER, and the drift gate compares text. So a genuine clash is a manifest error
    with both culprits named.
    """
    out: dict[tuple[str, str], str] = {}
    owners: dict[str, list[str]] = {}
    ambiguous = {name for name in {n for members in manifest.tasks.values() for n in members}
                 if sum(1 for members in manifest.tasks.values() if name in members) > 1}
    for group, members in manifest.tasks.items():
        for name in members:
            where = f"`{group} {name}`"
            candidate = f"{group}_{name}".replace(".", "_") if name in ambiguous else name
            func = signatures.identifier(candidate, where=where)
            owners.setdefault(func, []).append(f"{group} {name}")
            out[(group, name)] = func
    clashes = {func: who for func, who in owners.items() if len(who) > 1}
    if clashes:
        func, who = sorted(clashes.items())[0]
        raise ValueError(
            f"commands {' and '.join(sorted(who))} both render the Python function `{func}`, so one "
            f"would silently shadow the other and dispatch the wrong body - rename one of them")
    return out


class Selection(NamedTuple):
    """The groups a generated module registers, derived rather than listed (si#1059), and the groups it leaves
    to the reflective assembly with the reason for each."""
    groups: frozenset[str]
    held_back: dict[str, tuple[str, ...]]


def _held_back_by(body: Callable[..., object], overrides: Mapping[str, object], *, where: str) -> str | None:
    """Why a command cannot be rendered YET, or None. The one blocker that is migration state (netctl#1444): a
    body default with no literal form, which today means a body still carrying `typer.Option` /
    `typer.Argument` in its signature. A `with:` value is the manifest's and refuses in `_params` instead."""
    for param in signatures.bindable(body):
        if param.name in overrides or param.required:
            continue
        try:
            signatures.literal(param.default, where=where)
        except ValueError as exc:
            return str(exc)
    return None


def selection(manifest: Manifest) -> Selection:
    """Every group holding commands, minus the groups held back (si#1059, decision Marco 2026-12-10).

    A hand-kept list of groups was a second source for the tree, and a kernel bump that moved commands into a
    new subgroup (`support.claude`, netctl#2240) left them out of it: the module dropped them and the drift
    gate agreed with itself. So the selection is computed, and a group the catalogue comes to place is in it
    with no manifest edit.

    HELD BACK is the one exception: a command whose body has a default with no literal form (`_held_back_by`,
    netctl#1444). An aggregate that `passes:` a value and a leaf that plans (si#1126) were held back too until
    si#1155 rendered them. One such command holds back
    its whole TOP-LEVEL tree - the first segment of its group path, `support` for `support.git` - and
    nothing outside it (re-review of si#1059, I1 and I2, decision Marco 2026-12-10). The tree, not the node:
    a group registers one sub-app, `render` pulls every ancestor of a selected group into the module, and
    `simplon.cli.assemble(skip=...)` drops a skipped ancestor, so a tree split between the two mechanisms
    either loses a parent (`KeyError`) or registers one sub-app twice. Each held-back group is named with
    the reasons of its tree, for the caller to say out loud.

    Anything ELSE that stops a command rendering is not migration state and is refused, naming the group, the
    command and the cause: a body that does not import, a `with:` value with no literal, a pinned parameter
    also described in `params:`. Counted as held back it would be dropped without a word (si#1059 review).
    """
    blocked: dict[str, list[str]] = {}
    for group, members in manifest.tasks.items():
        for name, spec in members.items():
            where = f"`{group.replace('.', ' ')} {name}`"
            tree = group.split(".", 1)[0]
            if not isinstance(spec, Task):
                continue
            # A ValueError is not caught: each one already names the command (`where`) and its cause, and is
            # counted where it is raised. Anything else a body module raises at import keeps its type and its
            # traceback, and is told which command it was generating.
            try:
                body = work.body_of(spec, where=where)
            except ValueError:
                raise
            except Exception as exc:
                exc.add_note(f"raised while importing the body of {where} for the generated module")
                raise
            reason = _held_back_by(body, spec.with_ or {}, where=where)
            if reason is None:
                _params(body, spec.with_ or {}, spec.params or {}, where=where, left_out=testlevels.left_out(spec))
            else:
                blocked.setdefault(tree, []).append(reason)
    held_back: dict[str, tuple[str, ...]] = {}
    selected: set[str] = set()
    for group, names in manifest.groups.items():
        if not names:
            continue
        reasons = blocked.get(group.split(".", 1)[0], [])
        if reasons:
            held_back[group] = tuple(reasons)
        else:
            selected.add(group)
    return Selection(frozenset(selected), held_back)


def write(manifest: Manifest, target: Path, *, source: str, product: str,
          groups: frozenset[str] | None = None) -> bool:
    """Render the module to `target`. Returns True iff the bytes changed."""
    text = render(manifest, source=source, product=product, groups=groups)
    if target.exists() and target.read_text() == text:
        return False
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text)
    return True


def check(manifest: Manifest, target: Path, *, source: str, product: str,
          groups: frozenset[str] | None = None) -> str | None:
    """A unified diff when `target` disagrees with the manifest, else None.

    A MISSING target is a diff, not an error: a fresh checkout that never generated must be told what to
    run, and a gate that raises there reads as a broken gate rather than as drift.
    """
    text = render(manifest, source=source, product=product,
                  groups=groups).splitlines(keepends=True)
    current = target.read_text().splitlines(keepends=True) if target.exists() else []
    if current == text:
        return None
    return "".join(difflib.unified_diff(current, text, fromfile=f"{target} (committed)",
                                        tofile="manifest (now)"))
