# GENERATED from src/firn/model/simplon/pipeline/pipeline.firn (the Ci* classes) by `./simplon.sh build model`.
# Edit only inside the protected regions; firn rewrites everything else on every run. If this file is missing
# or empty, every `./simplon.sh` command stops at import: `git checkout -- src/python/simplon/model/work.py`.
# Begin Protected Region [[work.head]]
"""What simplon offers and what a product has of it (si#1422): a `Command` is one operation, with its body and its
ports; a `Task` is a command's instance in a product's tree. Until 0.99 the two words stood the other way round, in
two modules, `simplon.model.task` and `simplon.model.command`. Importing one of those fails and says what each name
is called here (`simplon.kernel.moved.GONE`).

A TASK of a loaded manifest is an object, and the classes mirror `simplon.pipeline` one to one (si#400 4d) - `Task`
and its `Deploy`, `AggregateTask` and its `ReleaseTask`, all deriving `TaskBase` (Marco's choice list, si#400
comment 6219416834).

Each class carries only its own kind's fields. `CommandSpec`, which carried both kinds' fields on every
command, answered `impl` on an aggregate and `depends_on` on a leaf with an empty value, and a consumer
reading the other kind's field could not tell "this kind has none" from "this command declared none".
netctl's tests read exactly that (`assert not spec.impl` on an aggregate, `spec.depends_on` on every
command, measured 2026-10-16), so 0.33 answered the other kind's fields with their empty value and a
warning for one release window. 0.34.0 closed it (si#485): reading another kind's field is an
`AttributeError` now - ask `isinstance(spec, Task)` instead.

What a command's `ci:` says is GENERATED (si#1021): one dataclass per `simplon.pipeline.Ci*` class, a field per
manifest key, between the two protected regions. A leaf's is `Task.ci`, a `CiVariant` (its `skip` too); an
aggregate's is `AggregateTask.ci`, a `CiMatrix` under `ci build` or `ci test`; a release aggregate's is
`ReleaseTask.ci`, a `CiRelease`.

A COMMAND is a class (si#400 part 4), one per command firn generates (`<package>/tasks/<name>.py`). It carries its
coordinate in `KEY`, its ports as `ClassVar[Port]` attributes, and its body as `run`, which until a product moves the
body into the method is the wrapper `run = staticmethod(<impl>)` in the class's protected region (spec decision 3).
The suite holds each one to the catalogue it is generated from (tests/test_task_classes.py). Since 4c every command's
body runs through a class (`body_of`): a catalogue coordinate's generated one, named by `class_ref` and imported only
when it is resolved, or - for a product's own command, until spec step 6 generates its class - one built here around
the function its `impl:` names.
"""
from __future__ import annotations

import builtins
import importlib
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import ClassVar, NamedTuple

from simplon.model.artifactschema import Port

@dataclass(frozen=True)
class EnvValue:
    """A `params:` value that NAMES an environment variable, `{ env: RELEASE_VERSION }` (si#488).

    Rendered as `"$RELEASE_VERSION"`: GitHub interpolates nothing into the script, the shell expands the
    variable, and the double quotes keep whatever it holds one argument. It is how a dispatch input
    reaches a command - through a job's `env:`, never as `${{ inputs.* }}` inside a `run:` line, which is
    the script injection `_rollout` refuses to write. A plain `$NAME` value would not do it: it is
    shell-quoted like any literal and reaches the command as the five characters `$NAME`."""

    name: str


#: What `{ env: NAME }` may name: a shell variable name.
ENV_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


def param_value(value: object, *, where: str) -> "str | EnvValue":
    """One `params:` value: a scalar as its text, or `{ env: NAME }` as an `EnvValue`. A declared workflow
    step's `params:` (workflowgen) and a leaf's `ci: params:` (si#863, the loader) both read with it, so the
    form cannot differ between the two; it sits in the model because both layers may import the model.

    Anything else is REFUSED, and that is a defect si#488 found rather than a rule it added: a list or a
    mapping used to pass through `str()`, so `{ env: X }` written before this form existed rendered as the
    text of a Python dict - a command handed `{'env': 'X'}` as its tag, with the manifest looking right."""
    if isinstance(value, Mapping):
        if set(value) == {"env"}:
            named = value["env"]
            if not isinstance(named, str) or not ENV_NAME.fullmatch(named):
                raise ValueError(f"{where}: `env: {named!r}` is not an environment variable name - letters, "
                                 f"digits and `_`, not starting with a digit")
            return EnvValue(named)
    elif isinstance(value, (str, int, float)):          # bool is an int; it renders as YAML read it
        return str(value)
    raise ValueError(f"{where}: the value must be a scalar or `{{ env: NAME }}`, not {value!r} - a "
                     f"{type(value).__name__} would reach the command as its Python text")


class ParamPresentation(NamedTuple):
    """How a parameter is PRESENTED, never what it is (netctl#1437).

    The signature - name, type, default - is introspected from the body; declaring it in YAML would state
    it twice and let the two drift, which is the failure `impl:` already has. Its help text, its short
    flag, its metavar and the ORDER its decls are declared in are a different kind of thing: user-facing
    copy that exists nowhere in the signature, and the short flag in particular has no docstring form.
    They lived inside `typer.Option(...)` in the command body until the bodies became framework-free,
    and this is where they went.

    `short_first` exists because Click renders a parameter's decls in DECLARATION order and netctl's
    surface uses both: `--watch -w` on one command and `-f --follow` on the next. The long decl is still
    derived from the parameter name - listing both decls here would restate the signature, which is the
    drift this block refuses. What is declared is which of the two comes first.

    Only these presentation keys are accepted, so a `type:` or `default:` cannot bring the drift back
    through this door.
    """
    help: str | None = None
    short: str | None = None
    argument: bool = False
    metavar: str | None = None
    short_first: bool = False


@dataclass(frozen=True)
class TaskBase:
    """A task of a manifest: `simplon.pipeline.TaskBase`. What every kind has.

    `unattended` (si#267): can this command run with nobody watching? `None` is the third state and means
    NOBODY HAS SAID - which is not the same as "no". A derivation that read an unset flag as false would
    quietly drop a command from a pipeline, and a pipeline missing a gate is green for the wrong reason;
    one that read it as true would put `test simplon-acceptance` on a runner, where it waits for an answer nobody is
    there to give. So the value has three meanings and gets three values, and the derivation refuses the
    middle one by name.

    `hidden` (netctl#1277) declares that the command must not appear in any `--help` listing while staying
    fully INVOCABLE - a plan step named in a `depends_on` (loader rule 4) must be a real manifest command,
    but a bring-up PHASE or a raw `-only` leaf ("prefer the aggregate") clutters the listing meant for a
    human. `simplon.cli.assemble` is the sole consumer: it threads the flag onto the command's GROUP
    registration, on top of the flat back-compat alias, which has always been hidden regardless of this
    flag. On a group-default group's NAMESAKE member the flag is meaningless - that member is never a
    listed subcommand or a separate flat command to begin with, it is the sub-app's default callback - so
    `load()` rejects it there, the same reasoning `keep_awake` on a leaf already uses (netctl#1238): a flag
    that does nothing where it is written is worse than no flag.
    """
    #: Whether this kind runs a command itself, which is all the kernel asks to tell the kinds apart
    #: (`simplon.kernel.plan.TaskDecl`): the kernel is the layer below and names no class of this one.
    is_leaf: ClassVar[bool] = False

    help: str = ""
    hidden: bool = False
    unattended: bool | None = None
# End Protected Region   [[work.head]]


@dataclass(frozen=True, kw_only=True)
class CiSection:
    """simplon.pipeline.CiSection: what pipeline.firn says it is, a field per manifest key."""


@dataclass(frozen=True, kw_only=True)
class CiVariant(CiSection):
    """simplon.pipeline.CiVariant: what pipeline.firn says it is, a field per manifest key."""
    skip: str = ""
    cadence: str = ""
    platforms: tuple[str, ...] = ()
    python: tuple[str, ...] = ()
    timeout_minutes: int | None = None
    emulates: tuple[str, ...] = ()
    params: Mapping[str, str | EnvValue] = field(default_factory=dict)
    routes: tuple[str, ...] = ()
    env: Mapping[str, str] = field(default_factory=dict)
    after_take_over: bool | None = None
    registry: bool | None = None


@dataclass(frozen=True, kw_only=True)
class CiGate:
    """simplon.pipeline.CiGate: what pipeline.firn says it is, a field per manifest key."""
    paths: tuple[str, ...] = ()
    label: str = ""
    synchronize: bool | None = None


@dataclass(frozen=True, kw_only=True)
class CiMatrix(CiSection):
    """simplon.pipeline.CiMatrix: what pipeline.firn says it is, a field per manifest key."""
    gate: CiGate | None = None
    platforms: tuple[str, ...] = ()
    python: tuple[str, ...] = ()
    routes: tuple[str, ...] = ()
    cells: tuple[str, ...] = ()
    emulates: tuple[str, ...] = ()
    cadence: str = ""
    timeout_minutes: int | None = None
    env: Mapping[str, str] = field(default_factory=dict)
    runner: CiRunner | None = None


@dataclass(frozen=True, kw_only=True)
class CiRunner:
    """simplon.pipeline.CiRunner: what pipeline.firn says it is, a field per manifest key."""
    kind: str
    labels: tuple[str, ...] = ()


@dataclass(frozen=True, kw_only=True)
class CiRelease(CiSection):
    """simplon.pipeline.CiRelease: what pipeline.firn says it is, a field per manifest key."""
    emulates: tuple[str, ...] = ()
    native: tuple[str, ...] = ()
    timeout_minutes: int | None = None
    artifacts_timeout_minutes: int | None = None
    runner: CiRunner | None = None


# Begin Protected Region [[work.kinds]]
@dataclass(frozen=True)
class Task(TaskBase):
    """A task that runs one command: `simplon.pipeline.Task`.

    `command` is the coordinate or the bare name of the product's own command; the class is resolved only
    when `command_class` is asked, so loading a manifest imports no body. `impl` is the `module:attribute`
    reference to that class (or, for a product's own command until spec step 6, to its function). `produces` and
    `consumes` bind artifacts to the command's `ports` (si#344 C.2). `passthrough_args` forwards unrecognised
    trailing arguments to the underlying tool; `with_` pins parameters; `params` presents them.
    """
    is_leaf: ClassVar[bool] = True

    impl: str = ""
    command: str = ""
    passthrough_args: bool = False
    #: si#490: inherited from the command like `unattended` - `publishes` puts a derived release's dry run
    #: past this leaf, `token: github` puts the run's GITHUB_TOKEN in its step's `env:` and no other step's
    #: (and the release job's checkout persists none, si#507). si#534: `token: app` mints a GitHub App token for
    #: the one repository this leaf's `repository` names instead, or (si#1026) for every repository of its `owner`.
    publishes: bool = False
    #: si#1286: whether `publishes:` was written, `true` or `false`, on the task or its command. A release per platform
    #: asks it of a product's own command that is handed a token or a secret (`releasecells`).
    publishes_said: bool = False
    token: str = ""
    #: si#1451: inherited from the command like `token` - what the run's token may read for this leaf beside the
    #: repository's contents, by GitHub's names, for a command whose needs the catalogue cannot know.
    token_reads: tuple[str, ...] = ()
    #: si#858: inherited from the command like `publishes` - a derived CI job places this leaf after every other
    #: one and runs it `if: always()`, so a failed leaf still leaves its report.
    after_all: bool = False
    #: si#1113: the task's own, never inherited from its command - a derived CI job also runs this leaf first, ahead of
    #: every other leaf, and tolerates its red; beside `after_all` the one command is a pre-clean and a teardown.
    before_all: bool = False
    #: si#1248: the task's own, never inherited from its command - a derived job (ci.yml, a cadence or gate file, a
    #: release host job) runs this leaf where it stands, says its verdict and does not depend on it. CI only.
    advisory: bool = False
    #: si#450: what the test looks at and which quality it looks for, the task's own or its command's. What a run of
    #: `suites:` says for it is not in here (`simplon.manifest.testlevels.of`).
    level: tuple[str, ...] = ()
    type: tuple[str, ...] = ()
    #: si#858, si#860: the leaf's `ci:`. `ci.skip` is why it stays out of the derived CI, "" when it runs there;
    #: the other fields are its variant keys, each empty when unwritten.
    ci: CiVariant = CiVariant()
    with_: Mapping[str, object] = field(default_factory=dict)
    params: Mapping[str, ParamPresentation] = field(default_factory=dict)
    produces: Mapping[str, tuple[str, ...]] = field(default_factory=dict)
    consumes: Mapping[str, tuple[str, ...]] = field(default_factory=dict)
    ports: tuple[Port, ...] = ()
    #: The names this command's `env: pass:` hands BY NAME to its `toolchain:run` line, and to no other
    #: command's (si#492).
    env_pass: tuple[str, ...] = ()
    #: si#1126: what this leaf plans BEFORE its own command, as an aggregate's `depends_on` plans its members - so one
    #: word is both a catalogue command and the chain that ends in it (cleon-firn's `release tag`). Empty for a plain
    #: leaf. The four flags beside it mean what they mean on an aggregate (`AggregateTask`) and are refused
    #: without `depends_on` for its reasons. How a planned run keeps the leaf from planning its dependencies a
    #: second time is `simplon.kernel.product.PLANNED`.
    depends_on: tuple[str, ...] = ()
    passes: tuple[str, ...] = ()
    stop_on_failure: bool = False
    parallel: bool = False
    keep_awake: bool = False

    def command_class(self, *, where: str) -> builtins.type[Command]:
        """The Command class this task runs, resolved now: it is not held, see the function `command_class`."""
        return command_class(self.impl, self.command or where, where=where)


@dataclass(frozen=True)
class Deploy(Task):
    """A task in an env-first group: `simplon.pipeline.Deploy`. No field of its own yet."""


@dataclass(frozen=True)
class AggregateTask(TaskBase):
    """A task that runs other tasks: `simplon.pipeline.AggregateTask`. It moved here from
    `CommandSpec` with si#400 4d; the reasoning for each field is what it was there.

    `depends_on` (#895) names the commands this one depends on: the runner resolves them transitively,
    DEDUPLICATES by name and runs each unique command exactly once per top-level invocation, in dependency
    order (`Manifest.plan_for`). Idempotency is each command's own guarantee - there is no freshness/Make
    tracking, only dedup-once. Until si#1126 `impl` and `depends_on` were mutually exclusive (the v1 lock):
    plan steps execute as `./<product>.sh <leaf>` SUBPROCESSES, so an impl-bearing command that also carried
    deps would re-expand them in the child and break dedup-once. The forward path this docstring named is
    built now: a `Task` may carry `depends_on` too, and a planned step runs its leaf ALONE because
    the plan hands it `simplon.kernel.product.PLANNED`. An aggregate is still the impl-less kind; this class
    is unchanged. `stop_on_failure` (an AGGREGATE's flag, or a leaf's that plans, rejected
    on a plain leaf) makes a failure skip the rest of THIS command's subtree instead of running doomed work
    (default False = run every step below it and take the worst rc). It is scoped to the subtree, not to the
    run (netctl#1317): a failing `up` aborts its own phases while the `test all` that planned it carries on
    to the next gate, which is what a flag declared PER AGGREGATE has to mean. The scope of a failure is the
    OUTERMOST ancestor whose flag is true, so an explicit `false` reads the same as an unset one and cannot
    shield its subtree from a `true` above it. `simplon.kernel.steps.abort_after` owns the walk.
    Because a plan tree is a SPANNING tree, a dependency two aggregates both declare is planned under one
    of them only, and the other's flag would never fire for it; `load()` rule 6 (netctl#1319) rejects that
    ambiguity where the two aggregates sit in ONE plan and their flags disagree.

    `parallel` (an aggregate's flag, si#147) declares that this command's dependencies do NOT have to wait
    for each other: its planned children run at the SAME time instead of in list order, and the command
    itself is the join - whatever follows it in its own parent's list starts only once all of them are
    done. DECLARED rather than derived, and the measurement is why. `depends_on` states ORDER, and across
    the six manifests this kernel could reach then (its own and the five then in `simplon.cli.surface.CONSUMERS`)
    541 pairs of planned leaves have no edge between them - and 466 of those would BREAK if run together, because the order
    between siblings is stated by their POSITION in the list and nowhere else. `build docs` in this very
    file says so in prose ("Siblings execute in list order, so [reference, site] IS the edge"), asbundle's
    build chain says "in the order listed", and the kernel's own #901 leaf/aggregate idiom - an aggregate
    `[builder-image, web-jar-only]` whose two members carry no edge - turns every chained build into such a
    pair. A derived executor would run gradle in an image that does not exist yet, in five products at
    once. So the flag is opt-in and its default is exactly today's behaviour.

    Rejected on a LEAF for the reason `stop_on_failure` and `keep_awake` already are: a leaf has no
    children, so the flag would do nothing where it is written. `parallel` and `stop_on_failure` compose
    without a special case - a failure inside a fan skips what has not STARTED and lets what is already
    running finish (`simplon.kernel.steps.abort_after`, which takes the started set for it).

    `keep_awake` (an aggregate's flag, netctl#1238) declares that the host must not idle-sleep while this
    command's PLAN runs: `run_command` wraps the whole dispatch in `simplon.kernel.awake.keep_awake`. It exists
    because a plan has no product code around it - the callback the CLI binds for an aggregate is
    kernel-synthesized - so an aggregate that replaced a hand-written multi-minute pipeline would silently
    lose the inhibitor that pipeline's command had. Declaring it beats each leaf arming its own: the
    inhibitor then spans the GAPS between steps too, and one line in the manifest replaces the same `with`
    block repeated in every long leaf.

    `passes` (an aggregate's, si#433) names parameters the aggregate takes on its OWN command line and
    hands to every planned leaf whose body takes that parameter unpinned. Each leaf runs as its own
    subprocess, so without it an aggregate could not give its leaves anything: simplon's `release all`
    stopped at its first leaf with "which release?". DECLARED rather than derived from the leaves'
    signatures, because a shared parameter NAME is not a shared meaning - `name` is the notes file on
    one release leaf and the image on the next - and forwarding by name alone would hand one value to
    both. Rejected on a leaf for `parallel`'s reason: a leaf plans nothing to pass it to.
    """
    depends_on: tuple[str, ...] = ()
    stop_on_failure: bool = False
    parallel: bool = False
    keep_awake: bool = False
    passes: tuple[str, ...] = ()
    #: The aggregate's `ci:`, None when it writes none that shapes anything. Under `ci build` or `ci test` a
    #: `CiMatrix`: its `gate` (si#861) or one matrix axis (si#993), never both. A `ReleaseTask`'s is its
    #: `CiRelease`.
    ci: CiSection | None = None


@dataclass(frozen=True)
class ReleaseTask(AggregateTask):
    """An aggregate that names its release bundle: `simplon.pipeline.ReleaseTask` (si#344 C.3).

    Until 4d the bundle WAS `produces: {release: (<bundle>,)}`; it is `release` now, and nothing else."""
    release: str = ""
    #: si#862: the release job's machine, emulation and time limit, from `ci: { emulates:, timeout_minutes:,
    #: runner: }`; every field empty when unwritten, `runner` None.
    ci: CiRelease = field(default_factory=CiRelease)


#: What a firn name may not carry (`mangle`).
_NOT_NAME = re.compile(r"[^A-Za-z0-9_]")


class Command:
    """A command: an instance of `simplon.pipeline.CommandBase` in the model, a class here."""

    KEY: ClassVar[str]
    #: The parameters the body cannot run without (si#887): `CommandParam.required` in the model, written onto a
    #: generated class. None here: a product's own command, whose class is built around its `impl:`, has no model, and
    #: the derived CI reads its body's parameters without a default instead (si#903, `cipipeline`).
    REQUIRED: ClassVar[tuple[str, ...]] = ()
    #: The body: in a generated class the wrapper `run = staticmethod(<impl>)` until the body moves into the
    #: method; its parameters are the command's (`signatures.bindable` reads them).
    run: Callable[..., object]


def mangle(name: str) -> str:
    """`name` as a firn name (firn docs/03 §2; firn#962 will allow `-`): every character outside
    [A-Za-z0-9_] becomes `_`, and a leading digit gets `_`."""
    out = _NOT_NAME.sub("_", name)
    return f"_{out}" if out[:1].isdigit() else out


def class_name(name: str) -> str:
    """A command class's name from its instance name: the Tasks template's `className`, in Python (snake_case
    to PascalCase over `[a-z0-9_]`, which is all `mangle` writes)."""
    return "".join(part[:1].upper() + part[1:] for part in name.split("_"))


def class_ref(coordinate: str) -> str:
    """The generated class of a catalogue coordinate, as a `module:attribute` reference (si#400 4c). The
    class module is imported only when this is resolved, so naming every coordinate costs nothing."""
    name = mangle(coordinate)
    return f"simplon.tasks.{name}:{class_name(name)}"


def command_class(ref: str, key: str, *, where: str) -> type[Command]:
    """The Command class `ref` names: a generated class as it is, or - for a product's own command, until spec step 6
    generates its class - one built here around the callable, keyed by the command's own name (si#420: two
    commands on one function are two classes). Anything else is refused, naming the task.

    A callable that is not a class is a body, as `resolve_ref` has always taken it (a function, a
    `functools.partial`); a class that is no Command, or a value that cannot be called, is not.

    NOT CACHED, measured: with an lru_cache six CLI tests failed in the suite and passed alone - a class
    built once held the function a later test had patched in its place. Resolving is an import lookup and
    building a class is cheap, so each call answers what the reference names NOW."""
    target = resolve_ref(ref, where)
    if isinstance(target, type) and issubclass(target, Command):
        return target
    if callable(target) and not isinstance(target, type):
        return type(class_name(mangle(key)), (Command,), {"KEY": key, "run": staticmethod(target),
                                                        "__module__": __name__})
    raise ValueError(f"{where}: `{ref}` is {type(target).__name__} {target!r:.60}, neither a Command class nor a "
                     f"callable, so there is no body to run")


def body_identity(impl: str) -> str:
    """One spelling per body, for the readers that ask whether two commands run the same one (si#400 4c).

    A catalogue coordinate's `impl` names its generated class, while a product's own command that reaches the same
    kernel body names the function (`simplon.tasks.cidisk:preflight`); comparing the two strings would say
    "two bodies". So a class reference answers the function the model gives its command (`BODIES`), which is
    what the class's wrapper runs, and anything else answers itself."""
    from simplon.model.artifactschema import BODIES
    by_class = {class_ref(coordinate): body for coordinate, body in BODIES.items()}
    return by_class.get(impl, impl)


def body_of(spec: Task, *, where: str) -> Callable[..., object]:
    """The callable a leaf runs: its command class's `run`. The one runtime path (si#400 4c)."""
    # `command_class` by name, not `spec.command_class(...)`: the refusal census follows calls by name, and the
    # method spelling hid `command_class`'s and `resolve_ref`'s refusals from it (measured, 270 -> 266).
    return command_class(spec.impl, spec.command or where, where=where)().run


def _split_impl(impl: str, context: str) -> tuple[str, str]:
    """Split a "module:function" reference into its two parts, failing loudly on a malformed one.

    `context` names what is being validated (a command name, or the impl itself) so the error points at
    the offending declaration.
    """
    module, sep, function = impl.partition(":")
    if sep != ":" or not module or not function or ":" in function:
        raise ValueError(f"{context}: impl must be 'module:function', got '{impl}'")
    return module, function


def resolve_ref(ref: str, where: str) -> Callable[..., object]:
    """Import a "module:function" reference and return the callable - the one place a declarative ref
    becomes real code. `where` labels the errors so a stale ref points at the declaration that carries it.

    A command's `impl:` is the original consumer, but it is not the only kind of ref a manifest carries: a
    product also declares HOOKS a kernel command calls back into (netctl#1406 - the lab preamble and the
    health precondition of a suite gate). Those are data in the manifest exactly as an impl is, so they
    resolve through the same function rather than a second, subtly different importer.
    """
    module_name, function_name = _split_impl(ref, where)
    try:
        module = importlib.import_module(module_name)
    except ImportError as exc:
        raise ValueError(f"{where}: cannot import module '{module_name}': {exc}") from exc
    try:
        return getattr(module, function_name)
    except AttributeError as exc:
        raise ValueError(
            f"{where}: module '{module_name}' has no attribute '{function_name}'") from exc
# End Protected Region   [[work.kinds]]
# Generated by firn, do not edit outside protected regions. id=[Work:,2312d552477300dc]
