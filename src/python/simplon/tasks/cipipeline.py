"""What the derived CI workflow of a product contains, decided from its manifest (si#858).

THIS MODULE DECIDES which leaves the workflow runs, in which order, and the model instances that
describe it (spec src/markdown/superpowers/specs/2026-11-22-derived-workflows-design.md, sections 4 and 5).
It LEAVES TO `workflowgen` the text: how an instance is written out as a GitHub workflow file. The
split keeps the decision testable without parsing YAML and the rendering free of manifest knowledge.

This first part reads the one product value the decision needs before any leaf is chosen: the
machine the jobs run on, then chooses the leaves and puts them in order. `derive` builds the workflow as
the generated model (`simplon.model.workflowschema`, #857), and `to_workflow` turns that model into the
`workflowgen.Workflow` the existing renderer writes.
"""
from __future__ import annotations

import dataclasses
import fnmatch
import hashlib
import json
import posixpath
import re
import shlex
import textwrap
from collections.abc import Collection, Iterable, Mapping, Sequence, Set
from typing import TYPE_CHECKING, NamedTuple

from simplon.adapters import estates, githubpackages
from simplon.kernel import log
from simplon.kernel.plan import aggregate_of
from simplon.kernel.product import PLANNED
from simplon.manifest import artifactsection, handoffs, merge, runners, signatures, sources, testlevels
from simplon.manifest.load import (MAIN_QUEUE_MAX, MAIN_QUEUE_SINGLE, ROUTE_VARIABLE, SITE, TRIGGER_PUSH, Manifest,
                                   on_tag_alone)
from simplon.model import automerge as merge_policy
from simplon.model import artifactschema, workflowschema
from simplon.model.work import (AggregateTask, CiMatrix, CiVariant, Deploy, EnvValue, Task, body_of, class_ref,
                                command_class)
from simplon.tasks import generated as generated_section
from simplon.tasks import cachehandoff, handoff, runreport, takeover, workflowgen

if TYPE_CHECKING:
    from pathlib import Path

    from simplon.tasks import automerge
    from simplon.manifest.artifactsection import Declared
    from simplon.kernel.plan import PlanNode


def runner_of(data: Mapping[str, object]) -> tuple[runners.Runner, tuple[str, ...]]:
    """The machine kind and the `runs-on:` labels for the product's top-level `runner:` section.

    An absent section is the normal case and means `github-ubuntu`; `runners.resolve` owns every
    refusal (an unknown kind, a self-hosted kind with no label), so this only reads and delegates.
    The key is the literal `"runner"` and not `runners.KEY`: the refusal census and the firn coverage
    test find a section by its literal key (si#435).

    si#997: the section also takes `python:`, refused here where it cannot be honoured (`python_of`).
    """
    declared = data.get("runner")
    runner, labels = runners.resolve(declared, "runner", also=("python",))
    _python(declared, runner)
    return runner, labels


def python_of(data: Mapping[str, object]) -> str:
    """si#997 (Marco, 2026-12-08, option 1): the interpreter the product's `runner: { python: }` pins for every
    derived job on the product runner that runs the launcher, "" when it pins none. A matrix cell keeps its own
    `ci: python:`, and a job that runs no launcher (a gate's decide job, auto-merge) needs no interpreter."""
    runner, _ = runner_of(data)
    return _python(data.get("runner"), runner)


def _python(declared: object, runner: runners.Runner) -> str:
    """The `python:` of the product runner as written, "" when absent, or the refusal: a version that is no
    string (3.10 unquoted reads as 3.1, as for `ci: python:`), or a kind with no `setup-python`."""
    value = declared.get("python") if isinstance(declared, Mapping) else None
    if value is None:
        return ""
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"runner: declares `python: {value!r}`, and a version is a non-empty string: 3.10 "
                         f"unquoted reads as 3.1: quote the version, as `python: \"3.10\"`")
    workflowgen.refuse_a_pin_it_cannot_honour(runner, value, "runner")
    return value.strip()


#: The phases whose leaves a derived CI runs; `release` is the CD half's business (si#858).
CI_PHASES = ("build", "test")

#: Why a leaf with `unattended: false` is not in the workflow.
ATTENDED = "it needs a person at the terminal (`unattended: false`)"

#: si#1098: added to the `skip:` reason of a leaf on the tag alone (`load.on_tag_alone`), wherever a ci file says why
#: it leaves the leaf out, so a reader learns it does run: in release.yml, where the release consumes what it builds.
ON_TAG_ALONE = "`cadence: tag`: it runs on the tag alone, in release.yml"


def skipped_because(ci: CiVariant) -> str:
    """Why every ci file leaves a `ci: { skip: }` leaf out: the reason as written, and where it runs instead."""
    return f"{ci.skip}; {ON_TAG_ALONE}" if on_tag_alone(ci) else ci.skip

#: The catalogue command that regenerates every `generated:` entry and compares it with the committed tree (si#746).
STALENESS_COMMAND = "test:generated"

#: The catalogue command that compares the committed firn output with its model (si#1242), and the one that rewrites it.
VERIFY_COMMAND, GENERATE_COMMAND = "test:model-verify", "build:model"
#: The two that do so in every firn project, with the step `verify` and the step `gen` among their `steps:` (si#692).
VERIFY_ALL_COMMAND, GENERATE_ALL_COMMAND = "test:model-projects", "build:model-projects"

#: Why a `generated:` producer is not in a run that holds the staleness gate (si#886); `{gate}` is its words.
REGENERATED = ("it is the `by:` of a `generated:` entry, which `{gate}` (`" + STALENESS_COMMAND + "`) regenerates and "
               "compares with the committed tree itself; run before it in the same job, it would leave that gate "
               "comparing the regenerated tree with itself (si#886)")


class Leaf(NamedTuple):
    """One command the CI runs: `words` is the command line as the CLI types it (`test lab smoke` for a
    nested group), `spec` the command's resolved spec."""

    words: str
    spec: Task


class Skipped(NamedTuple):
    """A leaf the CI leaves out, and why: `ci: { skip: }`'s reason, `ATTENDED`, or `REGENERATED` (si#886). The
    reason is kept so the generated file can say where a reader will be standing when they wonder (as
    `workflowgen.derive` does)."""

    words: str
    reason: str


class Selection(NamedTuple):
    leaves: tuple[Leaf, ...]
    skipped: tuple[Skipped, ...]


def _words(group: str, name: str) -> str:
    return f"{group.replace('.', ' ')} {name}"


def generated_of(data: Mapping[str, object]) -> tuple[generated_section.Entry, ...]:
    """The product's `generated:` entries, read by the staleness gate's own reader; () when it declares none."""
    if generated_section.SECTION not in data:
        return ()
    return tuple(generated_section.entries_of(dict(data), "the manifest"))


def select(manifest: Manifest, *, artifacts: "Mapping[str, Declared]", data: Mapping[str, object],
           cadence: str = "") -> Selection:
    """The leaves a derived CI runs, in an order every consumer can be run in (si#858, spec section 4).

    A leaf is a `Task` in a `build` or `test` group (nested groups included) of the CI area, in the
    manifest's own order; an aggregate is passed over because its members are leaves in their own right, and
    a job stops at its first red step, so an aggregate would fold several verdicts into one. A leaf that
    nobody has ruled on is refused (`workflowgen.require_unattended`, one wording for both derivations);
    `unattended: false` and `ci: { skip: }` go to `skipped`, never silently absent.

    A CONSUMER OF A LEAF THE CI DOES NOT RUN IS REFUSED, because the run would fail on a missing file far
    from the cause. `artifacts` carries the product's declarations so an artifact with a `registry:` is
    exempt, as in `handoff.plan`: it is fetched, not produced here. `{}` means the product declares none, so
    every such consumer is refused - the safe reading, since an exemption must be claimed by the caller.

    si#860: `cadence` is the `ci: cadence:` value of the run this selection is for, "" for the push run. A leaf
    with another cadence goes to `skipped`, named with the file it runs in, so the absent-producer check and the
    file's note both see why it is missing here. An `after_all` leaf with no cadence of its own (the report) is
    a verdict over whichever run it ends, so it is chosen for every cadence.

    si#886: `data` is the product's manifest document, passed rather than defaulted so a caller cannot forget its
    `generated:` section and blind the gate. Where this run holds a `test:generated` leaf, every leaf that is the
    `by:` of an entry goes to `skipped`: the gate regenerates and compares, so the producer run before it would
    leave it comparing the regenerated tree with itself, and the leaves after it running on that tree. The section
    is read only then, so a product without the gate generates its workflows whatever the section says, and
    `test generated` stays the one that refuses a malformed one.

    si#993: a member of an aggregate with a matrix axis goes to `skipped` too, named with the file its matrix
    job runs in, as a gate member is; an artifact handed between that job and anything outside it is refused
    first (`_refuse_chain_crossings`).
    """
    runs = gates(manifest)
    gated = _gated(runs)
    for run in runs:
        _refuse_members_consuming_from_outside(manifest, run, gated, artifacts)
    matrices = chains(manifest)
    for chain in matrices:
        _refuse_chain_crossings(manifest, chain, artifacts, matrices)
    chained = _chained(matrices)
    chosen: list[Leaf] = []
    skipped: list[Skipped] = []
    walked: list[str] = []
    for group, members in manifest.tasks.items():
        if group.split(".", 1)[0] not in CI_PHASES or manifest.area_of(group) != "ci":
            continue
        for name, spec in members.items():
            if not isinstance(spec, Task):
                continue
            words = _words(group, name)
            walked.append(words)
            if words in gated:
                # si#861: a gate member runs in its gate's file, and `gates` has ruled on its keys.
                skipped.append(Skipped(words, _behind(gated[words])))
                continue
            if words in chained:
                # si#993: a member runs in its aggregate's matrix job, and `chains` has ruled on its keys.
                skipped.append(Skipped(words, _in_chain(chained[words])))
                continue
            if spec.ci.skip:
                # Opted out by the product: skipped even where `unattended:` is undeclared, which only
                # matters to a leaf that would run.
                skipped.append(Skipped(words, skipped_because(spec.ci)))
                continue
            workflowgen.require_unattended(spec, words, "derived CI")
            if not spec.unattended:
                skipped.append(Skipped(words, ATTENDED))
            elif spec.ci.cadence == cadence or (spec.after_all and not spec.ci.cadence):
                if not spec.ci.cadence:
                    _refuse_opening(Leaf(words, spec), "it has no `cadence:`, so ci.yml would run it on every push and "
                                                       "every pull request")
                chosen.append(Leaf(words, spec))
            else:
                skipped.append(Skipped(words, _elsewhere(spec.ci.cadence)))
    chosen, regenerated = _without_producers_of_compared(chosen, data)
    # "Left out" reads in manifest order whichever rule left a leaf out.
    skipped = sorted(skipped + regenerated, key=lambda s: walked.index(s.words))
    _refuse_consumers_of_absent_producers(manifest, chosen, dict(skipped), artifacts, gated, _path_of(cadence))
    return Selection(order(_verify_before_regenerating(chosen)), tuple(skipped))


def _without_producers_of_compared(chosen: list[Leaf], data: Mapping[str, object]
                                   ) -> tuple[list[Leaf], list[Skipped]]:
    """`chosen` less every `generated:` producer, and those producers as skipped, where a chosen leaf instantiates
    `test:generated` (si#886). The leaf is matched by its command, not its word (biz-cockpit names it
    `check-contract`); a `by:` is matched on its leading words, so arguments after the command still name it.

    `REGENERATED`'s "in the same job" holds for the main job and a gate's gated job. A producer with
    `ci: platforms:` would run in cell jobs of its own, where it could not touch the gate's tree, and is still
    left out: the rule matches on the `by:`, not on the job. Nothing reaches that case today."""
    gate = next((leaf.words for leaf in chosen if leaf.spec.command == STALENESS_COMMAND), None)
    if gate is None:
        return chosen, []
    producers = [shlex.split(entry.by) for entry in generated_of(data)]
    kept: list[Leaf] = []
    left: list[Skipped] = []
    for leaf in chosen:
        words = leaf.words.split()
        if leaf.words != gate and any(by[:len(words)] == words for by in producers):
            left.append(Skipped(leaf.words, REGENERATED.format(gate=gate)))
        else:
            kept.append(leaf)
    return kept, left


def _verify_before_regenerating(leaves: Sequence[Leaf]) -> list[Leaf]:
    """`leaves` with every `test:model-verify` in front of the first leaf that rewrites what it compares (si#1242):
    `test:generated`, `build:model` over the same firn project, and `build:model-projects`; and every
    `test:model-projects` that verifies in front of any of these (si#692). The leaves of a run share one checkout, so after
    either of them it would compare the regenerated tree with itself, green whatever the commit held. Where neither
    stands in front of it, nothing moves."""
    out = list(leaves)
    for leaf in leaves:
        every = _steps_hold(leaf, VERIFY_ALL_COMMAND, "verify")
        if leaf.spec.command != VERIFY_COMMAND and not every:
            continue
        at = out.index(leaf)
        first = next((i for i, other in enumerate(out[:at]) if other.spec.command == STALENESS_COMMAND
                      or _steps_hold(other, GENERATE_ALL_COMMAND, "gen")
                      or (other.spec.command == GENERATE_COMMAND and (every or _firn_project(other) == _firn_project(leaf)))), at)
        out.insert(first, out.pop(at))
    return out


def _steps_hold(leaf: Leaf, command: str, step: str) -> bool:
    """Whether `leaf` runs `command` with `step` among its `steps:`."""
    steps = {**leaf.spec.with_, **leaf.spec.ci.params}.get("steps")
    return leaf.spec.command == command and isinstance(steps, (list, tuple)) and step in steps


def _firn_project(leaf: Leaf) -> str:
    """The directory a firn leaf starts in, as its step binds it."""
    return posixpath.normpath(str({**leaf.spec.with_, **leaf.spec.ci.params}.get("cwd") or "."))


def _refuse_consumers_of_absent_producers(manifest: Manifest, chosen: Sequence[Leaf],
                                          skipped: Mapping[str, str], artifacts: "Mapping[str, Declared]",
                                          gated: "Mapping[str, GateRun]", path: str) -> None:
    running = {leaf.words for leaf in chosen}
    absent: dict[str, list[tuple[str, str]]] = {}
    for group, members in manifest.tasks.items():
        for name, spec in members.items():
            words = _words(group, name)
            if words in running or not isinstance(spec, Task):
                continue
            why = skipped.get(words) or f"it is not a CI leaf (it is in the '{group}' group)"
            for artifact in handoff._bound(spec.produces):
                absent.setdefault(artifact, []).append((words, why))
    for leaf in chosen:
        for artifact in handoff._bound(leaf.spec.consumes):
            declared = artifacts.get(artifact)
            if declared is not None and declared.registry:
                continue
            if any(artifact in handoff._bound(other.spec.produces) for other in chosen):
                continue
            for producer, why in absent.get(artifact, ()):
                if producer in gated:
                    gate = gated[producer].words
                    # An `after_all` consumer ends every run, ci.yml included, so membership would not help it.
                    way = (f"'{leaf.words}' runs after all the others (`after_all`) and ends every run, ci.yml "
                           f"included, so whatever it consumes must be produced in each run it ends; give "
                           f"'{artifact}' a `registry:` it is fetched from, or consume it in a member of `{gate}`"
                           if leaf.spec.after_all else
                           f"Make '{leaf.words}' a member of `{gate}` too, or give '{artifact}' a `registry:` it "
                           f"is fetched from")
                    raise ValueError(
                        f"derived CI: '{leaf.words}' runs in {_key_of(path)}.yml and consumes '{artifact}', which "
                        f"'{producer}' produces, and '{producer}' is a member of `{gate}` ({why}) - "
                        f"artifacts do not cross workflow files, so the run would fail on a missing file. {way}")
                raise ValueError(
                    f"derived CI: '{leaf.words}' consumes '{artifact}', which '{producer}' produces, and "
                    f"'{producer}' is not run by the CI ({why}) - the run would fail on a missing file. "
                    f"Run the producer in CI, or give '{artifact}' a `registry:` it is fetched from")


# --- the gates (si#861) -----------------------------------------------------------------------------------

#: The file each gate's members run in: `stem` is the gated aggregate's command words, dashed (`test lab` ->
#: `ci-test-lab.yml`). The workflow's key and title is the file's stem, as for a cadence file.
GATE_PATH = ".github/workflows/ci-{stem}.yml"

#: The `ci:` keys a gate member may not carry: its gate's file decides when it runs and on which machine (and,
#: si#1018, on which route).
_GATE_DECIDES = ("cadence", "platforms", "python", "routes")


class GateRun(NamedTuple):
    """One `ci: gate:` (si#861): the gated aggregate's command words, its gate, its members (the aggregate's plan
    leaves in plan order, a member aggregate's leaves among them, each once) and the file they run in."""

    words: str
    #: The gated aggregate's `ci:` (si#1021), its `gate` written.
    ci: CiMatrix
    members: tuple[Leaf, ...]
    path: str


def gates(manifest: Manifest) -> tuple[GateRun, ...]:
    """Every gate of the product, in manifest order, its members ruled on (si#861).

    The members are `Manifest.plan_tree_for`'s leaves, so they are what `./<product>.sh <words>` runs locally: a
    `Deploy` of an env-first group (netctl's `down`, `up`, `seed`) included, though no derived CI selects it.
    Each member is a DIAGNOSIS away from a run that would not do what the manifest says: it must have ruled on
    `unattended:` and be `true`, since the gated job runs it with nobody watching; `ci: skip:` would opt it out of
    the main job its membership already keeps it out of; `cadence:`, `platforms:` and `python:` would place a
    run the gate's file already places. `timeout_minutes:` and `emulates:` shape its step there and are read.
    """
    out: list[GateRun] = []
    for prepare in manifest.prepare:
        for leaf in _prepared_leaves(manifest, prepare):
            _refuse_opening(leaf, f"`ci: prepare:` names it (`{prepare}`), so every job would run it")
    for group in _ci_groups(manifest):
        for name, spec in manifest.tasks[group].items():
            if (gated_ci := gate_of(spec) or scheduled_of(spec)) is None:
                continue
            words = _words(group, name)
            path = GATE_PATH.format(stem=words.replace(" ", "-"))
            held = _held_by(words, gated_ci)
            members: dict[str, Leaf] = {}
            tree = manifest.plan_tree_for(name, group=group)
            _refuse_axis_in_gate(tree, words, held)
            for node in tree.leaves():
                assert isinstance(node.spec, Task)  # a plan leaf carries a task (`PlanNode.is_leaf`)
                member = Leaf(node.path.replace(".", " "), node.spec)
                _refuse_member(member, words, path, held)
                if gated_ci.gate is None:
                    _refuse_publishing_member(member, words, path)
                else:
                    _refuse_opening(member, f"it is a member of the gate of `{words}`, which runs the code of a pull request")
                members.setdefault(member.words, member)
            if gated_ci.gate is None:
                _refuse_writing_preparation(manifest, words, path)
            if all(member.spec.after_all for member in members.values()):
                key = "gate" if gated_ci.gate is not None else "cadence"
                raise ValueError(
                    f"derived CI: {held} has no member that runs in order - "
                    f"{', '.join(f'`{m}`' for m in members)} all run after all the others (`after_all`), so its "
                    f"gated job in {_key_of(path)}.yml would verify nothing and only report on it. Make a command "
                    f"that runs in order a member of `{words}`, or take `ci: {key}:` off it")
            out.append(GateRun(words, gated_ci, tuple(members.values()), path))
    return tuple(out)


def _held_by(words: str, ci: CiMatrix) -> str:
    """What runs a member in its own file, in a message: a gate (si#861) or a scheduled aggregate (si#1167)."""
    return f"the gate of `{words}`" if ci.gate is not None else f"`{words}` (`cadence: {ci.cadence}`)"


def glob_pattern(globs: Sequence[str]) -> str:
    """One POSIX ERE for `grep -E` from a gate's `paths:` globs, the `*`/`**` subset of GitHub's filter syntax
    (si#861).

    Each glob is an anchored alternative `^<re>$`, joined by `|` (ERE has no `(?:`). `**/` matches zero or more
    directories (`**/Dockerfile` matches a root `Dockerfile`), a trailing `/**` anything below, any other `**`
    anything; `*` never crosses `/`. Every other character is literal, an ERE metacharacter escaped. The loader
    refuses `paths: []` and a glob with `!`, `?`, `+`, `[` or `]`, which GitHub's syntax reads otherwise.
    """
    return "|".join("^" + _glob_re(glob) + "$" for glob in globs)


class EstateFiles(NamedTuple):
    """The estate files a gate with `paths:` opens on (`inside`), and the entries left out (`outside`)."""

    inside: tuple[str, ...]
    outside: tuple[str, ...]


def estate_paths(data: Mapping[str, object], env: Mapping[str, str]) -> EstateFiles:
    """The product's estate files a gate with `paths:` opens on besides them (si#1058, netctl#2042): every entry of
    `cd: estates: paths:` (si#883), as a path from the product's root the way GitHub lists a changed file.

    EVERY estate, and not only the one a gated deploy's environment names: a run can name another through
    `DELIVERY_ESTATE` or the gate's `ci: env:`, and a narrower set that missed it would read a changed estate as
    "nothing to do". An entry is resolved as `estates.resolve` resolves it on the gated job: relative to the
    directory the section's `env_var` names where the gate's own `ci: env:` sets it (itself relative to the root
    unless absolute), else relative to the root. The gate's `ci: env:` is the one setting of that variable the
    manifest carries; a value the runner's machine or a repository variable gives it is not read here, and is a
    stated limit. An entry that resolves to an absolute path, or above the root, is no file a pull request of
    this repository changes: it is left out and returned in `outside`, which the decide note names. A manifest
    without the section has none; a section that is declared and cannot be read refuses (`estates.declared`),
    because a swallowed one would read as "no estate files" and the gate would stay shut on every estate change.
    """
    spec = estates.declared(data)
    if spec is None:
        return EstateFiles((), ())
    base = env.get(spec.env_var, "").strip() if spec.env_var else ""
    inside: dict[str, None] = {}
    outside: dict[str, None] = {}
    for path in spec.paths.values():
        resolved = path if posixpath.isabs(path) else posixpath.normpath(posixpath.join(base, path))
        if posixpath.isabs(resolved) or resolved == ".." or resolved.startswith("../"):
            outside[resolved] = None
        else:
            inside[resolved] = None
    return EstateFiles(tuple(inside), tuple(outside))


def literal_pattern(paths: Sequence[str]) -> str:
    """One POSIX ERE for `grep -E` matching exactly each of `paths`, every ERE metacharacter escaped (si#1058)."""
    return "|".join("^" + re.sub(r"([.\[\]()*+?{}|^$\\])", r"\\\1", path) + "$" for path in paths)


def _glob_re(glob: str) -> str:
    out: list[str] = []
    i = 0
    while i < len(glob):
        if glob.startswith("**/", i):
            out.append("(.*/)?")
            i += 3
        elif glob.startswith("/**", i) and i + 3 == len(glob):
            out.append("/.*")
            i += 3
        elif glob.startswith("**", i):
            out.append(".*")
            i += 2
        elif glob[i] == "*":
            out.append("[^/]*")
            i += 1
        else:
            out.append("\\" + glob[i] if glob[i] in ".+()|{}[]^$\\" else glob[i])
            i += 1
    return "".join(out)


def _refuse_member(member: Leaf, gate: str, path: str, held: str = "") -> None:
    held = held or f"the gate of `{gate}`"
    where = f"derived CI, {held}"
    workflowgen.require_unattended(member.spec, member.words, where)
    said = f"derived CI: '{member.words}' is a member of {held}, so it runs in {_key_of(path)}.yml"
    if not member.spec.unattended:
        raise ValueError(
            f"{said} with nobody watching, and it declares `unattended: false`. Take it out of `{gate}`, or "
            f"declare `unattended: true` if it can run unwatched")
    if member.spec.ci.skip:
        raise ValueError(
            f"{said}, and declares `ci: skip:` - membership already keeps it out of the main job, and the skip "
            f"would not keep it out of the gated one. Take `ci: skip:` off, or take it out of `{gate}`")
    for key in _GATE_DECIDES:
        if getattr(member.spec.ci, key):
            raise ValueError(
                f"{said}, and declares `ci: {key}:` - the gate's file decides when and where it runs. Take "
                f"`ci: {key}:` off '{member.words}', or take it out of `{gate}`")


def _refuse_publishing_member(member: Leaf, words: str, path: str, prepare: str = "") -> None:
    """si#1167 (Marco, 2026-12-13, second clarification): the nightly runs the complete test and publishes nothing;
    only the release publishes. The file's own token writes nothing (`contents: read`, with `packages: read` where a
    pin is pulled), and its one job is no publish or promotion job. What a member could still write with is refused:
    a command that `publishes:`, a command the catalogue gives a write scope (`artifactschema.PERMISSIONS`, which this
    file's token would not grant), and `token: app` bound to one repository, which mints `contents: write` from the
    App's secrets (an owner-wide App token is read-only and stays allowed).

    NOT ENFORCED: `env: pass:` hands a member the secrets it names, and what a secret can write is not the
    kernel's to know. Measured 2026-12-13 over the ten reachable manifests: one member of an aggregate with a `ci:`
    passes secrets - asbundle's `install-plugins`, in `build cells` (`platforms:`, `cadence: manual`), passes
    a vendor's user and password to download its plugins, a read. Refusing every `env: pass:` would
    refuse that legitimate member; telling a reading secret from a writing one is not possible from the manifest.

    An EXPRESSION RULE: such a run could have worked. What it costs: nothing, since until si#1167 no aggregate could
    hold `cadence:` alone. It reopens if Marco rules that a nightly may publish."""
    spec = member.spec
    scopes = artifactschema.PERMISSIONS.get(spec.command, {})
    writes = sorted(scope for scope, access in scopes.items() if access == "write")
    if writes:
        why = f"runs `{spec.command}`, which needs {', '.join(f'{scope}: write' for scope in writes)}"
    elif spec.publishes:
        why = "publishes"
    elif spec.token == "app" and isinstance(spec.with_.get("repository"), str) and spec.with_.get("repository"):
        why = (f"declares `token: app` for the repository {spec.with_['repository']}, which mints a token with "
               f"contents: write")
    else:
        return
    # si#1167 re-review: a `ci: prepare:` command runs as a step of the job too (`_install`); `prepare` is its words.
    role = (f"it runs in the job of `{words}` as `ci: prepare:` `{prepare}`" if prepare
            else f"it is a member of `{words}`")
    way = (f"Take `{prepare}` out of `ci: prepare:`, or what writes out of it" if prepare
           else f"Take '{member.words}' out of `{words}`")
    raise ValueError(
        f"derived CI: '{member.words}' {why}, and {role}, whose file "
        f"{_key_of(path)}.yml runs the complete test on its cadence and publishes nothing - only the release "
        f"publishes. {way}; a publishing step belongs to the release under `ci release`")


def _refuse_writing_preparation(manifest: Manifest, words: str, path: str) -> None:
    """si#1167 re-review: every `ci: prepare:` command runs as a step of the scheduled aggregate's job (`_install`),
    so its leaves are held to `_refuse_publishing_member` as the members are."""
    for prepare in manifest.prepare:
        for leaf in _prepared_leaves(manifest, prepare):
            _refuse_publishing_member(leaf, words, path, prepare)


def _prepared_leaves(manifest: Manifest, prepare: str) -> list[Leaf]:
    """The leaves the `ci: prepare:` command `prepare` (its words) runs, itself for a leaf."""
    found = next(((group, name) for group, specs in manifest.tasks.items() for name in specs
                  if _words(group, name) == prepare), None)
    if found is None:
        return []  # `load._ci_prepare` has refused a word the tree does not hold
    leaves: list[Leaf] = []
    for node in manifest.plan_tree_for(found[1], group=found[0]).leaves():
        assert isinstance(node.spec, Task)  # a plan leaf carries a task (`PlanNode.is_leaf`)
        leaves.append(Leaf(node.path.replace(".", " "), node.spec))
    return leaves


def prepare_env(manifest: Manifest, prepare: str, where: str, *,
                literals: bool = True) -> tuple[workflowschema.RunnerEnv, ...]:
    """si#1370: the `env:` of the step that runs the `ci: prepare:` command `prepare`: `leaf_env` of every leaf it
    runs and, with `literals`, their `ci: env:`, as `_leaf_step` gives a derived step (release.yml's takes none).
    Two of `leaf_env`'s names never reach it. GITHUB_TOKEN (si#1301): a preparation runs in every derived job, so the
    run's token would reach it with the write scopes of the publishing ones. `PLANNED` (si#1126): nothing ran a
    prepared command's dependencies before it, so the mark would skip them without a word."""
    said = f"{where}: `ci: prepare:` names `{prepare}`, whose step gets no GITHUB_TOKEN of the run (si#1301)"
    env: dict[str, str] = {}
    for leaf in _prepared_leaves(manifest, prepare):
        own = {each.env_name: each.env_value for each in leaf_env(leaf.spec, leaf.words, said)
               if each.env_name not in (_GITHUB_TOKEN, PLANNED)}
        for name, value in {**own, **(leaf.spec.ci.env if literals else {})}.items():
            if env.setdefault(name, value) != value:
                raise ValueError(
                    f"{where}: `ci: prepare:` names `{prepare}`, and its leaves want {name} with two values, "
                    f"{env[name]!r} and, for '{leaf.words}', {value!r} - it runs as one step, which holds one. Name "
                    f"its members in `ci: prepare:` one by one, or give {name} one value")
    return tuple(workflowschema.RunnerEnv(env_name=name, env_value=value) for name, value in env.items())


def _gated(runs: Sequence[GateRun]) -> dict[str, GateRun]:
    """The gate each member leaves the main and cadence runs for, by command words; the first gate where a leaf is
    in two. An `after_all` member (the report) is in none of them: it is a verdict over every run it ends, the
    main and cadence runs included, as si#860 treats it."""
    out: dict[str, GateRun] = {}
    for run in runs:
        for member in run.members:
            if not member.spec.after_all:
                out.setdefault(member.words, run)
    return out


def _behind(run: GateRun) -> str:
    """Why a gate member is not in a main or cadence run, naming the file it runs in (si#861); a scheduled
    aggregate's member (si#1167) is not behind a gate, it runs on that aggregate's cadence."""
    if run.ci.gate is None:
        return f"it runs in {_key_of(run.path)}.yml, with {_held_by(run.words, run.ci)}"
    return f"it runs in {_key_of(run.path)}.yml, behind the gate of `{run.words}`"


def _refuse_members_consuming_from_outside(manifest: Manifest, run: GateRun, gated: Mapping[str, GateRun],
                                           artifacts: "Mapping[str, Declared]") -> None:
    """A gate member that consumes what no member of its gate produces, and some other command does, is refused
    (si#861 Review Focus 1): artifacts do not cross workflow files, so the gated run would fail on a missing file.
    A DIAGNOSIS. An artifact with a `registry:` is exempt, as in `select`: it is fetched, not handed over. The
    reverse, a main or cadence leaf consuming a member's artifact, is `_refuse_consumers_of_absent_producers`'s."""
    inside = {member.words for member in run.members}
    made = {artifact for member in run.members for artifact in handoff._bound(member.spec.produces)}
    for member in run.members:
        for artifact in handoff._bound(member.spec.consumes):
            declared = artifacts.get(artifact)
            if artifact in made or (declared is not None and declared.registry):
                continue
            for group, specs in manifest.tasks.items():
                for name, spec in specs.items():
                    producer = _words(group, name)
                    if (producer in inside or not isinstance(spec, Task)
                            or artifact not in handoff._bound(spec.produces)):
                        continue
                    raise ValueError(
                        f"derived CI: '{member.words}' runs in {_key_of(run.path)}.yml, behind the gate of "
                        f"`{run.words}`, and consumes '{artifact}', which '{producer}' produces, and '{producer}' "
                        f"{_runs_where(manifest, group, spec, producer, gated)} - artifacts do not cross workflow "
                        f"files, so the gated run would fail on a missing file. Make '{producer}' a member of "
                        f"`{run.words}` too, or give '{artifact}' a `registry:` it is fetched from")


def _runs_where(manifest: Manifest, group: str, spec: Task, words: str, gated: Mapping[str, GateRun]) -> str:
    """Where a producer outside a gate runs, in the words of `_refuse_members_consuming_from_outside`."""
    if words in gated:
        return _behind(gated[words]).removeprefix("it ")
    if group not in _ci_groups(manifest):
        return f"is not run by any derived CI (it is in the '{group}' group)"
    if spec.ci.skip:
        return f"is not run by any derived CI ({skipped_because(spec.ci)})"
    if not spec.unattended:
        return f"is not run by any derived CI ({ATTENDED})"
    return f"runs in {_key_of(_path_of(spec.ci.cadence))}.yml"


# --- an aggregate's platform matrix (si#993) ---------------------------------------------------------------

#: The `ci:` keys a member of an aggregate with a matrix axis may not carry (decision F1: no axis, no cadence, no
#: emulates): the aggregate's matrix job decides when it runs and on which machine, and a macOS or Windows cell has
#: no binfmt to register an emulator with. si#1018 adds its `routes` axis here, as the loader's `MATRIX_AXES` does.
_CHAIN_DECIDES = ("cadence", "platforms", "python", "routes", "emulates")


class ChainRun(NamedTuple):
    """One aggregate with a matrix axis (si#993): its command words, its matrix, its members (its plan leaves in
    plan order, a consumer after its producer, each once, the `after_all` ones left to the main run as a gate leaves
    them). Its `stop_on_failure` is read where every job's is, by `_stopping`."""

    words: str
    matrix: CiMatrix
    members: tuple[Leaf, ...]


def chains(manifest: Manifest) -> tuple[ChainRun, ...]:
    """Every aggregate under `ci build` or `ci test` with a matrix axis, in manifest order, its members ruled on.

    The members are `Manifest.plan_tree_for`'s leaves, what `./<product>.sh <words>` runs locally. Each is a
    DIAGNOSIS away from a matrix job that would not do what the manifest says, as a gate member is (`gates`): it
    must have ruled on `unattended:` and be `true`; `ci: skip:` would opt it out of a main job its membership
    already keeps it out of; `cadence:`, `platforms:`, `python:`, `routes:` and `emulates:` would place or prepare
    a run the aggregate's matrix job already places; and on a `routes:` aggregate (si#1018) DELIVERY_ROUTE in the
    member's `ci: env:`, its own step's, would win over the cell's and run it on one route in every cell."""
    out: list[ChainRun] = []
    for group in _ci_groups(manifest):
        for name, spec in manifest.tasks[group].items():
            if (matrix := matrix_of(spec)) is None:
                continue
            words = _words(group, name)
            members: dict[str, Leaf] = {}
            tree = manifest.plan_tree_for(name, group=group)
            _refuse_nested_axis(tree, words, _axis(matrix))
            for node in tree.leaves():
                assert isinstance(node.spec, Task)  # a plan leaf carries a task (`PlanNode.is_leaf`)
                member = Leaf(node.path.replace(".", " "), node.spec)
                _refuse_chain_member(member, words, _axis(matrix))
                if not member.spec.after_all:
                    members.setdefault(member.words, member)
            if not members:
                raise ValueError(
                    f"derived CI: every member of `{words}` runs after all the others (`after_all`), and such a "
                    f"leaf ends the main run rather than a cell, so the matrix job of `{words}` would run nothing. "
                    f"Make a command that runs in order a member of `{words}`, or take `ci: {_axis(matrix)}:` "
                    f"off it")
            out.append(ChainRun(words, matrix, order(tuple(members.values()))))
    return tuple(out)


def gate_of(spec: object) -> CiMatrix | None:
    """The `ci:` of an aggregate that writes `gate:` (si#861), else None."""
    ci = spec.ci if isinstance(spec, AggregateTask) else None
    return ci if isinstance(ci, CiMatrix) and ci.gate is not None else None


def scheduled_of(spec: object) -> CiMatrix | None:
    """The `ci:` of a scheduled aggregate (si#1167): `cadence:` with neither a gate nor a matrix axis, else None.
    Its members run in a file of their own, as a gate's do, on its cadence alone and never on a pull request."""
    ci = spec.ci if isinstance(spec, AggregateTask) else None
    return ci if isinstance(ci, CiMatrix) and ci.gate is None and not _has_axis(ci) and ci.cadence else None


def matrix_of(spec: object) -> CiMatrix | None:
    """The `ci:` of an aggregate that writes a matrix axis (si#993), else None. A `CiMatrix` holds a gate, an
    axis or (si#1167) a cadence alone, never a gate and an axis (`load._ci_skip`)."""
    ci = spec.ci if isinstance(spec, AggregateTask) else None
    return ci if isinstance(ci, CiMatrix) and ci.gate is None and _has_axis(ci) else None


def _has_axis(ci: CiMatrix) -> bool:
    return bool(ci.platforms or ci.python or ci.routes)


def _axis(matrix: CiMatrix) -> str:
    """The `ci:` key an aggregate's matrix is written under (decision F1: one axis per command)."""
    return "platforms" if matrix.platforms else "routes" if matrix.routes else "python"


def _refuse_axis_in_gate(tree: "PlanNode", gate: str, held: str = "") -> None:
    """Marco's ruling on #1025 (option a): an aggregate with a matrix axis is no member of a gate aggregate. Its
    leaves would run in the gated job and again, ungated, in its own matrix job on every run of its file, so the
    gate would not decide when they run. A DIAGNOSIS, `_refuse_nested_axis`'s for a gate."""
    stack = list(tree.children)
    while stack:
        node = stack.pop()
        if (found_matrix := matrix_of(node.spec)) is not None:
            words = node.path.replace(".", " ")
            axis = _axis(found_matrix)
            raise ValueError(
                f"derived CI: '{words}' is a member of {held or f'the gate of `{gate}`'}, and declares `ci: {axis}:` - its "
                f"leaves would run in the gated job and again, ungated, in its own matrix job, so the gate would "
                f"not decide when they run. Take `ci: {axis}:` off '{words}', or take it out of `{gate}`")
        stack.extend(node.children)


def _refuse_nested_axis(tree: "PlanNode", chain: str, axis: str) -> None:
    """Decision F1 for an aggregate member: a member of a matrix aggregate carries no axis, an aggregate among its
    members neither (review of si#993). Its leaves would run in both matrix jobs, and the outer axis would not be
    the one the inner aggregate names. A DIAGNOSIS, as for a leaf member (`_refuse_chain_member`)."""
    stack = list(tree.children)
    while stack:
        node = stack.pop()
        if (found_matrix := matrix_of(node.spec)) is not None:
            words = node.path.replace(".", " ")
            inner = _axis(found_matrix)
            raise ValueError(
                f"derived CI: '{words}' is a member of `{chain}`, which declares `ci: {axis}:`, and declares "
                f"`ci: {inner}:` - a member of an aggregate with a matrix axis carries none of its own, or its "
                f"leaves would run in both matrix jobs. Take `ci: {inner}:` off '{words}', or take it out of "
                f"`{chain}`")
        stack.extend(node.children)


def _refuse_publishing_in_cells(leaf: Leaf, axis: str, chain: str = "") -> None:
    """si#1319: a leaf that publishes in a matrix job of a CI file, a member of the aggregate `chain` or ("") a leaf
    with cells of its own. The job's token only reads (`read_scopes`) and its step is handed no version, so the push
    would be red on the runner, once per cell, and nothing said so before.

    A DIAGNOSIS, so held to what cannot publish: a command the catalogue gives a write scope this token does not have, or
    a publishing command whose one credential is the run's own token. One that passes a secret of its own (`env: pass:`)
    may publish with it and is let stand. NOT SEEN: a product command that publishes without declaring `publishes:`."""
    spec = leaf.spec
    if not spec.publishes:
        return
    writes = [f"{scope}: {access}" for scope, access in artifactschema.PERMISSIONS.get(spec.command, {}).items()
              if access == "write"]
    if writes:
        why = f"needs {', '.join(writes)}"
    elif spec.token == "github" and not spec.env_pass:
        why = "publishes with the run's own token (`token: github`)"
    else:
        return
    at = (f"is a member of `{chain}`, which declares `ci: {axis}:`" if chain else f"declares `ci: {axis}:`")
    way = f"Take '{leaf.words}' out of `{chain}`" if chain else f"Take `ci: {axis}:` off '{leaf.words}'"
    raise ValueError(
        f"derived CI: '{leaf.words}' {at}, and it publishes: it {why}, and a matrix job of a CI file has a token that "
        f"only reads and hands its steps no version, so it would fail in every cell. {way}; a publishing step belongs "
        f"to the release under `ci release`")


def _refuse_chain_member(member: Leaf, chain: str, axis: str) -> None:
    workflowgen.require_unattended(member.spec, member.words, f"derived CI, the matrix job of `{chain}`")
    said = f"derived CI: '{member.words}' is a member of `{chain}`, which declares `ci: {axis}:`"
    if not member.spec.unattended:
        raise ValueError(
            f"{said}, so it runs in a matrix job with nobody watching, and it declares `unattended: false`. Take "
            f"it out of `{chain}`, or declare `unattended: true` if it can run unwatched")
    if member.spec.ci.skip:
        raise ValueError(
            f"{said}, and declares `ci: skip:` - membership already keeps it out of the main job, and the skip "
            f"would not keep it out of the matrix job. Take `ci: skip:` off, or take it out of `{chain}`")
    for key in _CHAIN_DECIDES:
        if getattr(member.spec.ci, key):
            raise ValueError(
                f"{said}, and declares `ci: {key}:` - the aggregate's matrix job decides when and where it runs. "
                f"Take `ci: {key}:` off '{member.words}', or take it out of `{chain}`")
    if not member.spec.after_all:  # such a member runs in the main job, never in a cell (`chains`)
        _refuse_publishing_in_cells(member, axis, chain)
        if axis == "python" and testlevels.in_an_image(member.spec):
            raise ValueError(f"{said}, and {testlevels.ONE_PYTHON}. Write `image: host` in the `with:` of '{member.words}', or "
                             f"take it out of `{chain}`")
    if axis == "routes" and ROUTE_VARIABLE in member.spec.ci.env:
        raise ValueError(
            f"{said}, and sets {ROUTE_VARIABLE} in `ci: env:` - a member's env is its own step's and wins over the "
            f"cell's, so it would run on `{member.spec.ci.env[ROUTE_VARIABLE]}` in every cell. Drop "
            f"{ROUTE_VARIABLE} from its `ci: env:`, or take it out of `{chain}`")


def _chained(runs: Sequence[ChainRun]) -> dict[str, ChainRun]:
    """The aggregate whose matrix job each member leaves the main and cadence runs for, by command words."""
    out: dict[str, ChainRun] = {}
    for run in runs:
        for member in run.members:
            out.setdefault(member.words, run)
    return out


def _chain_key(run: ChainRun) -> str:
    return f"{run.words.replace(' ', '-')}-{_axis(run.matrix)}"


def _in_chain(run: ChainRun) -> str:
    """Why a member of an aggregate's matrix is not in a main or cadence run, naming the file it runs in."""
    return f"it runs in {_key_of(_path_of(run.matrix.cadence))}.yml, in the matrix job of `{run.words}`"


def _refuse_chain_crossings(manifest: Manifest, run: ChainRun, artifacts: "Mapping[str, Declared]",
                            matrices: Sequence[ChainRun] = ()) -> None:
    """An artifact handed between a member of an aggregate's matrix job and a command outside it is refused (si#993
    decision A), unless it has a `registry:`, which is fetched rather than handed over. Into the job: each cell
    would have to fetch it from another job, which the chain was written to keep in one tree. Out of it: the job
    runs once per cell and would produce it once each, and one run hands an artifact over once
    (`_refuse_cell_producers`' reason). Both DIAGNOSES. A consumer that is a member of another aggregate's matrix
    (`matrices`) is that matrix's to rule on: a sibling chain that runs the producer too takes the artifact from
    its own cell, and one that does not is refused there, as an artifact crossing into it."""
    inside = {member.words for member in run.members}
    elsewhere = set(_chained(matrices)) - inside
    made = {artifact for member in run.members for artifact in handoff._bound(member.spec.produces)}

    def fetched(artifact: str) -> bool:
        declared = artifacts.get(artifact)
        return declared is not None and bool(declared.registry)

    for member in run.members:
        for artifact in handoff._bound(member.spec.consumes):
            if artifact in made or fetched(artifact):
                continue
            for group, specs in manifest.tasks.items():
                for name, spec in specs.items():
                    producer = _words(group, name)
                    if (producer not in inside and isinstance(spec, Task)
                            and artifact in handoff._bound(spec.produces)):
                        raise ValueError(
                            f"derived CI: '{member.words}' runs in the matrix job of `{run.words}` and consumes "
                            f"'{artifact}', which '{producer}' produces outside it - an artifact does not cross into "
                            f"a matrix job, whose cells each build on their own tree. Make '{producer}' a member of "
                            f"`{run.words}` too, or give '{artifact}' a `registry:` it is fetched from")
    for group in _ci_groups(manifest):
        for name, spec in manifest.tasks[group].items():
            consumer = _words(group, name)
            # Only a leaf a derived run would run hands anything over: a skipped or attended one runs nowhere here.
            if (consumer in inside or consumer in elsewhere or not isinstance(spec, Task) or spec.ci.skip
                    or spec.unattended is False):
                continue
            for artifact in handoff._bound(spec.consumes):
                if artifact not in made or fetched(artifact):
                    continue
                producer = next(member.words for member in run.members
                                if artifact in handoff._bound(member.spec.produces))
                raise ValueError(
                    f"derived CI: '{consumer}' consumes '{artifact}', which '{producer}' produces in the matrix job "
                    f"of `{run.words}`, once per cell - one run hands an artifact over once. Make '{consumer}' a "
                    f"member of `{run.words}` too, or give '{artifact}' a `registry:` it is fetched from")


def order(leaves: Sequence[Leaf]) -> tuple[Leaf, ...]:
    """A stable topological sort: a consumer comes after the leaves that produce what it consumes.

    Among the leaves with nothing pending the earliest in the given order goes first, so a leaf moves only
    as far as its producers force it and nothing else is reshuffled. A product's own order stays the
    answer wherever it is already right (si#858).
    """
    produced: dict[str, list[int]] = {}
    for at, leaf in enumerate(leaves):
        for artifact in handoff._bound(leaf.spec.produces):
            produced.setdefault(artifact, []).append(at)
    before: list[dict[int, str]] = [{} for _ in leaves]
    for at, leaf in enumerate(leaves):
        for artifact in handoff._bound(leaf.spec.consumes):
            for maker in produced.get(artifact, ()):
                before[at].setdefault(maker, artifact)
    done: set[int] = set()
    out: list[Leaf] = []
    while len(done) < len(leaves):
        ready = next((at for at in range(len(leaves)) if at not in done and all(m in done for m in before[at])), None)
        if ready is None:
            raise ValueError(_cycle(leaves, before, done))
        done.add(ready)
        out.append(leaves[ready])
    return tuple(out)


def _cycle(leaves: Sequence[Leaf], before: Sequence[Mapping[int, str]], done: set[int]) -> str:
    """Name the loop: from the first leaf left over, follow each one's pending producer until one repeats."""
    at = next(i for i in range(len(leaves)) if i not in done)
    walk: list[int] = []
    while at not in walk:
        walk.append(at)
        at = next(m for m in before[at] if m not in done)
    loop = walk[walk.index(at):]
    steps = []
    for consumer in loop:
        maker = next(m for m in before[consumer] if m in loop)
        steps.append(f"'{leaves[consumer].words}' consumes '{before[consumer][maker]}' from '{leaves[maker].words}'")
    return ("derived CI: the leaves form a cycle through their artifacts, so none of them can run first: "
            + "; ".join(steps) + " - break the loop by splitting one of the artifacts")


# --- the derived workflow (si#858 command 6) ------------------------------------------------------------------

#: The `workflows:` key the derived workflow stands in for, the file it is written to, and its one job's id.
KEY = "ci"
PATH = ".github/workflows/ci.yml"
#: A check-in's report is of a commit another one soon follows, and there are many; every other workflow's is kept longer.
CHECK_IN_REPORT_DAYS = 14
#: A report of many results takes a few minutes, most of them to install the kernel and to fetch the image with Allure.
REPORT_TIMEOUT_MINUTES = 20
JOB = "ci"

#: si#860: the file each `ci: cadence:` value is derived into; every cron string goes to `SCHEDULED_PATH`, one
#: job per distinct cron. The workflow's key and title is the file's stem.
NIGHTLY_CRON = "17 2 * * *"  # off the full hour on purpose, as agile-cockpit's hand-written nightly is
SCHEDULED_PATH = ".github/workflows/ci-scheduled.yml"
CADENCE_PATHS: Mapping[str, str] = {"": PATH, "nightly": ".github/workflows/ci-nightly.yml",
                                    "manual": ".github/workflows/ci-manual.yml"}

#: The job gate in `SCHEDULED_PATH`: every cron of the file starts every job, so each job runs only on its own
#: schedule, and every job on a dispatch. The cron is written into a single-quoted expression string unescaped:
#: that is safe because `load._ci_cadence` lets only digits, `*`, `,`, `-`, `/` and month or weekday names into
#: a field (si#860 final review), so no `'` can reach it.
_SCHEDULE_GATE = "${{{{ github.event_name == 'workflow_dispatch' || github.event.schedule == '{cron}' }}}}"


def _path_of(cadence: str) -> str:
    return CADENCE_PATHS.get(cadence, SCHEDULED_PATH)


def _key_of(path: str) -> str:
    return path.rsplit("/", 1)[-1].removesuffix(".yml")


#: Why a leaf without a cadence is missing from a cadence workflow; the note of such a file does not list it.
_PER_PUSH = "it has no `cadence:`, so it runs in ci.yml, per push"


def _elsewhere(cadence: str) -> str:
    """Why a leaf of another cadence is not in this run, naming the file it is in (si#860)."""
    if not cadence:
        return _PER_PUSH
    if cadence in CADENCE_PATHS:
        return f"it has `cadence: {cadence}`, so it runs in {_key_of(_path_of(cadence))}.yml"
    return f'it has `cadence: "{cadence}"`, so it runs in {_key_of(SCHEDULED_PATH)}.yml on that schedule'

#: The steps the kernel owns in the derived job, by the name the model carries (`Step.kernel_step`).
#: si#873: the manifest's `sources:` checked out, the first preparation step.
SOURCES = "sources"
DOCKER_PREFLIGHT = "docker-preflight"
DISK_PREFLIGHT = "disk-preflight"
INSTALL = "install"
REPORT_UPLOAD = "report-upload"
DISK_CLEANUP = "disk-cleanup"
#: si#860: the registration of every platform the job's leaves name in `ci: emulates:`, the last preparation step.
EMULATION = "emulation"
#: si#1130: the step a derived job runs first when the manifest pins an image on `REGISTRY_HOST` (`registry_pins`).
REGISTRY_LOGIN = "registry-login"
#: si#1135: its form that pulls and keeps no login (`REGISTRY_PULL_SCRIPT`).
REGISTRY_PULL = "registry-pull"

#: The step ids of the preparation steps. An `_`, never a `-`: a leaf's condition reads them in an expression,
#: where `steps.prepare-docker` would be a subtraction.
PREPARE = {"sources": "prepare_sources", "docker": "prepare_docker", "disk": "prepare_disk",
           "install": "prepare_install", "emulation": "prepare_emulation", "arch": "prepare_arch",
           "pull": "prepare_pull", "registry": "prepare_registry"}
_PREPARES = {SOURCES: PREPARE["sources"], DOCKER_PREFLIGHT: PREPARE["docker"], DISK_PREFLIGHT: PREPARE["disk"],
             INSTALL: PREPARE["install"], EMULATION: PREPARE["emulation"], REGISTRY_LOGIN: PREPARE["registry"],
             REGISTRY_PULL: PREPARE["registry"]}


def _installs(count: int) -> list[str]:
    """The kernel step names of `count` install steps (si#992): `install`, then `install-2`, `install-3`, ... -
    one per command `ci: prepare:` names, in the order written."""
    return [INSTALL, *(f"{INSTALL}-{at}" for at in range(2, count + 1))] if count else []


def _prepare_id(kernel_step: str) -> str:
    """The step id of a preparation step (`prepare_install_2` for `install-2`), "" for any other kernel step."""
    if kernel_step in _PREPARES:
        return _PREPARES[kernel_step]
    head, _, at = kernel_step.rpartition("-")
    return f"{PREPARE['install']}_{at}" if head == INSTALL and at.isdigit() else ""


def _install_steps(kernel: Mapping[str, object]) -> list[str]:
    """The install steps among `kernel`'s names, in job order."""
    return [name for name in kernel if name == INSTALL or name.startswith(f"{INSTALL}-")]

#: The pull request activity types a gate's file listens to (si#861 decision 2); `synchronize: false` drops that one.
_GATE_TYPES = ("opened", "reopened", "synchronize", "labeled")

#: The model's trigger events, as the `on:` keys and bodies GitHub reads. `derive` names the events and
#: `to_workflow` writes them from here, so the rendered `on:` is the model's and not a second copy; the default
#: set renders exactly `workflowgen._CI_TRIGGER`.
_TRIGGERS: Mapping[str, tuple[str, object]] = {
    "pull_request": ("pull_request", None),
    "push_main": ("push", {"branches": [workflowgen.DEFAULT_BRANCH, workflowgen.RELEASE_LINES]}),
    # si#1058: `ci: trigger: push`, a push to any branch (netctl#935).
    "push": ("push", None),
    "dispatch": ("workflow_dispatch", None),
    # si#861 decision 2: a gate's file, on the pull request events its decide table reads, never on a push.
    "pull_request_gate": ("pull_request", {"types": list(_GATE_TYPES)}),
    # si#874: the auto-merge workflow's one event; the workflows and the types are the model's (`_on`).
    "workflow_run": ("workflow_run", None),
    # si#995, F3: pages.yml, after a run of the CI workflow on the default branch.
    "workflow_run_main": ("workflow_run", {"branches": [workflowgen.DEFAULT_BRANCH]}),
    # si#1167: the nightly, run by the release as one of its jobs; its inputs are the model's (`_on`).
    "workflow_call": ("workflow_call", None),
}

PREPARE_NOTE = """si#992: the product names these commands in `ci: prepare:`, so the job runs them, in that order,
before any leaf, as every derived job not on a platform cell does (si#1247). Every later leaf waits for their
success: a failed preparation would otherwise turn every leaf red."""

#: si#1247 (Marco, 2026-12-17, option C1): a job on a platform cell - a runner kind that is one
#: (`runners.Runner.platform`: `github-macos-arm64`, `github-windows-x64`) or a `ci: platforms:` matrix cell - runs
#: none of the commands `ci: prepare:` names, as release.yml's host jobs never did (si#686). `ci: prepare:` sets up the
#: product's own machine; a platform cell is a GitHub-hosted machine thrown away after the job, macOS and Windows
#: with no Linux docker, where firn's `build toolchain` (a docker image build) failed the job before its first leaf.
#: The kernel cannot tell a docker-bound command from one a host needs (the catalogue says nothing about docker, and a
#: product `impl:` or an aggregate is opaque to it), so the machine decides. A preparation such a job needs is the
#: aggregate's first member (`stop_on_failure: true` holds the rest behind it). Reopens when a reachable product
#: needs a preparation on a platform machine that cannot be an aggregate member.
UNPREPARED_NOTE = """si#1247: this job runs on a platform cell, so it runs none of the commands `ci: prepare:` names:
they prepare the product's own machine, and this one is a GitHub-hosted machine thrown away after the job. A
preparation this job needs is its aggregate's first member."""


class Derivation(NamedTuple):
    """The derived workflow as the generated model, and the selection it was built from.

    The selection travels with the model because the model carries no names (#857): a leaf's command words
    and the leaves left out are read off the selection by `to_workflow`. A gate's file (si#861) carries its
    `GateRun` the same way, for the aggregate's words its notes name."""

    model: workflowschema.Workflow
    selection: Selection
    gate: "GateRun | None" = None
    #: si#993: the aggregates whose matrix jobs the model holds, for the members and words their jobs name.
    chains: tuple[ChainRun, ...] = ()
    #: si#1368: the jobs and cells whose results the last job's report expects; empty where there is no such job.
    units: "tuple[runreport.Unit, ...]" = ()


def _install(manifest: Manifest, runner: runners.Runner) -> "tuple[workflowgen.Step, ...]":
    """The install steps: one per command `ci: prepare:` names (si#992), in that order, whatever body each runs;
    none on a runner kind that is a platform cell (si#1247, `UNPREPARED_NOTE`). Nothing else derives one: si#1003
    deleted the step `toolchains:` with a placed `support:install` derived (si#858), so a product that writes no
    `ci: prepare:` gets no preparation and no note about one. Each carries its leaves' `env:` (`prepare_env`)."""
    if runner.platform:
        return ()
    envs = [prepare_env(manifest, words, "derived CI") for words in manifest.prepare]
    return tuple(workflowgen.Step(command=words, note=PREPARE_NOTE if at == 0 else "", modifiers=(
        {"env": {each.env_name: each.env_value for each in env}} if env else {}))
                 for at, (words, env) in enumerate(zip(manifest.prepare, envs)))


def _kernel_steps(manifest: Manifest, data: Mapping[str, object],
                  runner: runners.Runner) -> "tuple[dict[str, workflowgen.Step], tuple[str, ...]]":
    """The kernel steps the derived job gets, by kernel step name in job order, and what is said instead of each
    one the product has not placed. The docker and disk steps are `workflowgen`'s own (si#327, si#623), asked
    of a job on the same machine, so a derived job and a declared one get the same steps and the same notes."""
    machine = workflowgen.Job(name=JOB, runs_on="", steps=(), runner=runner)
    probe, probe_unplaced = workflowgen._docker_step(machine, manifest)
    pre, post, disk_unplaced = workflowgen._disk_steps(machine, manifest)
    installs = _install(manifest, runner)
    # si#873: on every machine, hosted or not, so a cell job gets it too.
    fetch, fetch_unplaced = workflowgen._sources_step(manifest, sources.declared(data))
    steps = {name: step for name, step in ((SOURCES, fetch), (DOCKER_PREFLIGHT, probe), (DISK_PREFLIGHT, pre),
                                           *zip(_installs(len(installs)), installs), (DISK_CLEANUP, post))
             if step is not None}
    return steps, tuple(note for note in (fetch_unplaced, probe_unplaced, disk_unplaced) if note)


def _ci_groups(manifest: Manifest) -> list[str]:
    return [group for group in manifest.tasks
            if group.split(".", 1)[0] in CI_PHASES and manifest.area_of(group) == "ci"]


def _nothing_to_run(manifest: Manifest, selection: Selection, path: str) -> str:
    """Why a run with no leaf is refused, and the way out. Where the push run is empty because its leaves went to
    cadence files (si#860 final review), it says that: the leaves are not missing, the push path is what
    verifies nothing, and `workflows: ci:` now switches off ci.yml alone, so a push CI of the product's own
    keeps the cadence files."""
    elsewhere = [] if path != PATH else [_key_of(_path_of(group[0])) + ".yml" for group in _cadence_groups(manifest)]
    gone = {s.words for s in selection.skipped}
    behind = [] if path != PATH else [_key_of(run.path) + ".yml" for run in gates(manifest)
                                      if any(member.words in gone for member in run.members)]
    # si#993: and where they went into an aggregate's matrix job, the file that job runs in.
    matrices = [] if path != PATH else [run for run in chains(manifest)
                                        if any(member.words in gone for member in run.members)]
    if behind or matrices:
        # si#861: the same refusal where the leaves went behind a gate, naming the gate files too, and listing the
        # leaves left out for another reason as the plain message does.
        cadenced = {s.words for s in selection.skipped if s.reason in {_elsewhere(c) for c in _cadences(manifest)}}
        cadence = " or carry a `cadence:`" if cadenced else ""
        moved = set(_gated(gates(manifest))) | set(_chained(matrices)) | cadenced
        other = "; ".join(f"`{s.words}` - {s.reason}" for s in selection.skipped if s.words not in moved)
        files = dict.fromkeys([*behind, *(_key_of(_path_of(run.matrix.cadence)) + ".yml" for run in matrices),
                               *elsewhere])
        held = "a gate or of an aggregate with a matrix axis" if matrices else "a gate"
        return (f"derived CI: the leaves of `ci build` and `ci test` a machine may run are all members of "
                f"{held}{cadence}, so they run in {', '.join(files)} and the push path verifies "
                f"nothing" + (f" (left out besides: {other})" if other else "") + " - the derived "
                f"ci.yml would be a green tick over nothing on every push. Place a leaf outside every gate"
                f"{' and without `cadence:`' if elsewhere else ''} under `ci build` or `ci test`, or declare "
                f"`{workflowgen.SECTION}: {KEY}:` with a push CI of your own, which switches off only ci.yml")
    if elsewhere:
        return (f"derived CI: every unattended leaf of `ci build` and `ci test` carries a `cadence:`, so the "
                f"cadence leaves run in {', '.join(elsewhere)} and the push path verifies nothing - the derived "
                f"ci.yml would be a green tick over nothing on every push. Place a leaf without `cadence:` under "
                f"`ci build` or `ci test`, or declare `{workflowgen.SECTION}: {KEY}:` with a push CI of your own, "
                f"which switches off only ci.yml")
    groups = ", ".join(f"`{group.replace('.', ' ')}`" for group in _ci_groups(manifest))
    held = f"it holds {groups}" if groups else "it holds no `ci build` or `ci test` group"
    left = "; ".join(f"`{s.words}` - {s.reason}" for s in selection.skipped)
    alone = ", ".join(f"`{leaf.words}`" for leaf in selection.leaves)
    return (f"derived CI: `ci build` and `ci test` hold no leaf a machine may run ({held}"
            + (f"; left out: {left}" if left else "")
            + (f"; {alone} runs after all the others and has nothing to run after" if alone else "")
            + f"), so the derived {_key_of(path)}.yml would run no step - a green tick over nothing. Place a "
              "leaf with `unattended: true` under `ci build` or `ci test`, or declare `workflows: ci:` yourself")


def _runs(selection: Selection) -> list[Leaf]:
    """The leaves the main job runs in order: every one but the `after_all` and, since si#1113, the `before_all`
    ones and, since si#860, the ones with `ci: platforms:` (or since si#1018 `ci: routes:`), which run only in their
    cells (decision 6). None of them means no main job."""
    return [leaf for leaf in selection.leaves
            if not leaf.spec.after_all and not leaf.spec.before_all and not _replaced(leaf)]


def _firsts(selection: Selection) -> list[Leaf]:
    """The `before_all` leaves (si#1113), in their own order: run after the preparation and ahead of every other leaf,
    their red tolerated. One that is `after_all` too runs again at the end, `if: always()` - netctl's `down`, a
    pre-clean and a teardown from one command."""
    return [leaf for leaf in selection.leaves if leaf.spec.before_all and not _replaced(leaf)]


def _lasts(selection: Selection) -> list[Leaf]:
    """The `after_all` leaves, in their own order, then (si#1113) those that are `before_all` too: a command that runs
    at both ends brackets the job, so it tears down after the other `after_all` leaves (the report, the failure list,
    collecting the logs) have read what it destroys."""
    last = [leaf for leaf in selection.leaves if leaf.spec.after_all and not _replaced(leaf)]
    return [*(leaf for leaf in last if not leaf.spec.before_all), *(leaf for leaf in last if leaf.spec.before_all)]


def _refuse_consumers_moved_first(first: Sequence[Leaf], selection: Selection) -> None:
    """A `before_all` leaf runs ahead of every other leaf, so one that consumes what another leaf of the run produces
    would run before its producer and fail on a missing file - tolerated, so nothing would even say so. Refused,
    naming both: the mirror of `_refuse_producers_moved_last`, a DIAGNOSIS."""
    for early in first:
        for artifact in handoff._bound(early.spec.consumes):
            for leaf in selection.leaves:
                if leaf.words != early.words and artifact in handoff._bound(leaf.spec.produces):
                    raise ValueError(
                        f"derived CI: '{early.words}' consumes '{artifact}', which '{leaf.words}' produces, and "
                        f"'{early.words}' runs ahead of all the other leaves (`before_all`), so before its "
                        f"producer - the run would fail on a missing file, and the failure is tolerated. Take "
                        f"`before_all` off '{early.words}', or give '{artifact}' a `registry:` it is fetched from")


def opens_pull_requests(spec: Task) -> bool:
    """Whether the catalogue gives `spec`'s command what opening a pull request needs (si#1190): it then runs in a job of its
    own, so that no other command of the run holds a token that writes to the repository."""
    return scopes_of(spec).get("pull-requests") == "write"


def _refuse_opening(leaf: Leaf, where: str) -> None:
    """A command that opens pull requests runs on a cadence and nowhere else: `ci.yml` and a gate run the code of a pull
    request, so what it opened would come from code nobody merged, and a `ci: prepare:` command runs in every job. An
    EXPRESSION RULE: a product that wants a pull request per merge cannot say so. No reachable manifest does."""
    if opens_pull_requests(leaf.spec):
        raise ValueError(
            f"derived CI: '{leaf.words}' opens pull requests, and {where}. Run it on a schedule of its own, with "
            f"`ci: {{ cadence: nightly }}` or a cron on the command, or, for a command that is only typed, place it under "
            f"`support`")


def _replaced(leaf: Leaf) -> bool:
    """Whether another job runs `leaf` instead of the main one: `ci: platforms:` and `ci: routes:` name every
    machine or route it runs on, so a main-job run would be one more, on the default; and a command that opens pull
    requests has a job of its own."""
    return bool(leaf.spec.ci.platforms or leaf.spec.ci.routes) or opens_pull_requests(leaf.spec)


def _cells(selection: Selection) -> list[Leaf]:
    """The leaves that get a matrix job of their own (si#860): `ci: python:` adds cells beside the main job's run,
    `ci: platforms:` and `ci: routes:` (si#1018) replace it."""
    return [leaf for leaf in selection.leaves if leaf.spec.ci.python or leaf.spec.ci.platforms or leaf.spec.ci.routes]


def _openers(selection: Selection) -> list[Leaf]:
    """The leaves that open pull requests, a job each (`_opening_job`)."""
    return [leaf for leaf in selection.leaves if opens_pull_requests(leaf.spec)]


def _cell_variant(leaf: Leaf) -> str:
    """The `ci:` key that makes `leaf` a cell leaf; the loader refuses two of them on one leaf."""
    return "platforms" if leaf.spec.ci.platforms else "routes" if leaf.spec.ci.routes else "python"


def _refuse_producers_moved_last(runs: Sequence[Leaf], last: Sequence[Leaf]) -> None:
    """An `after_all` leaf runs after every other leaf, so one that produces what another leaf consumes would run
    after its consumer: `order` put it first, and moving it last undoes that. Refused, naming both, because the
    run would fail on a missing file far from the cause."""
    for late in last:
        for artifact in handoff._bound(late.spec.produces):
            for leaf in runs:
                if artifact in handoff._bound(leaf.spec.consumes):
                    raise ValueError(
                        f"derived CI: '{leaf.words}' consumes '{artifact}', which '{late.words}' produces, and "
                        f"'{late.words}' runs after all the other leaves (`after_all`), so after its consumer - "
                        f"the run would fail on a missing file. Take `after_all` off '{late.words}', or produce "
                        f"'{artifact}' in a leaf that runs in order")


def _refuse_cell_producers(cells: Sequence[Leaf], selection: Selection, artifacts: "Mapping[str, Declared]") -> None:
    """A cell leaf that produces what another leaf of the run consumes is refused (si#860 final review).

    Its job runs it once per cell, and a `python:` leaf once more in the main job, so the artifact would be
    produced several times, and one run uploads an artifact once. `handoff.plan` refuses that too, later and in a
    job's words (`strategy:`, a job key the product never wrote); this says it in the manifest's, before the
    plan. A DIAGNOSIS: the run could not hand the artifact over. An artifact with a `registry:` is exempt, as in
    `handoff.plan`: its consumer fetches it."""
    for cell in cells:
        key = _cell_variant(cell)
        for artifact in handoff._bound(cell.spec.produces):
            declared = artifacts.get(artifact)
            if declared is not None and declared.registry:
                continue
            for leaf in selection.leaves:
                if leaf.words != cell.words and artifact in handoff._bound(leaf.spec.consumes):
                    raise ValueError(
                        f"derived CI: '{cell.words}' declares `ci: {key}:`, so it runs once per cell and would "
                        f"produce '{artifact}' once per cell, and '{leaf.words}' consumes it - one run hands an "
                        f"artifact over once. Take `ci: {key}:` off '{cell.words}' and put it on a leaf that "
                        f"produces nothing another consumes, or give '{artifact}' a `registry:` it is fetched from")


def _cell_key(leaf: Leaf) -> str:
    return f"{leaf.words.replace(' ', '-')}-{_cell_variant(leaf)}"


def _reports(data: Mapping[str, object]) -> str:
    """The directory the report upload archives, with testrun's refusal saying who asked for it."""
    try:
        return runreport.reports_of(data)  # si#1368: a product without `suites:` has a report too
    except ValueError as missing:
        raise ValueError(
            f"derived CI: the report upload after `{workflowgen.REPORT_COMMAND}` archives `suites: reports:`, "
            f"and it cannot be read: {missing}") from missing


#: The command that writes the failure list (si#679) and, since si#1112, one check run per suite.
FAILURES_COMMAND = "test:failures"


def _evidence(data: Mapping[str, object], leaves: Sequence[Leaf]) -> tuple[str, ...]:
    """What a gate's evidence upload carries beside the HTML's (si#1114), each path one the manifest already names:
    every pytest gate's `junit:` in the reports dir, the JUnit XML at the top of every `results_from:` directory
    (the reach `test:failures` reads, si#679), each of those gates' own record beside them (si#1165: the second
    witness `test:failures` holds the XML against, so a report read in another job is not NO VERDICT for want of
    it), the failure list where the job runs `test:failures`, and the
    `suites: logs:` directory where the manifest names one. A file the run did not leave is a warning of that upload
    and not an error - `test:failures` says NO VERDICT for its suite; the HTML keeps its own upload, where a missing
    report is red (`workflowgen.evidence_upload`)."""
    from simplon.kernel import verdict  # lazy with the two below
    from simplon.tasks import junitsummary  # lazy, as `workflowgen.report_dir`: only an archive needs them
    cfg = runreport.suites_of(data)
    if cfg is None:
        return ()
    reports = cfg.reports.rstrip("/")
    paths = [*(f"{reports}/{gate.junit}" for gate in cfg.runs if gate.suite),
             *(f"{gate.results_from.rstrip('/')}/*.xml" for gate in cfg.runs if gate.results_from),
             *(f"{reports}/{verdict.GATE_RECORD.format(gate=gate.name)}"
               for gate in cfg.runs if gate.suite or gate.results_from)]
    if any(leaf.spec.command == FAILURES_COMMAND for leaf in leaves):
        paths.append(f"{reports}/{junitsummary.OUT}")
    if cfg.logs:
        paths.append(f"{cfg.logs.rstrip('/')}/")
    return tuple(dict.fromkeys(paths))


#: The command that runs every gate of `suites:` in one step.
ACCEPT_COMMAND = "test:accept"


class Phase(NamedTuple):
    """A job's test member (si#1279): the files uploaded right after its step, and why some or all are not."""

    paths: tuple[str, ...]
    #: Files its gate leaves that another test member of the job may leave too, so nothing says whose they are.
    shared: tuple[str, ...] = ()
    why: str = ""


def _phases(manifest: Manifest, data: Mapping[str, object], leaves: Sequence[Leaf]) -> dict[str, Phase]:
    """si#1279: the test members among a lab or cadence job's `leaves`, by command words. Empty for a job with fewer
    than two: the uploads at its end come after its one test member and before no other.

    A member's gate is the one its `test:suite` runs, the one whose `command:` it is, or the one it is named after as
    `test <gate>` (netctl's `test acceptance-ui`, a body of its own). Its files are the gate's `junit:`, the JUnit XML
    of its `results_from:` and its record. Only `test:suite` writes the record of a gate that names no other file.

    A file two members may write is uploaded for neither: a gate that stops before its suite leaves the earlier
    member's file where it was. The record alone is a `test:suite` member's own whatever else the job runs, since the
    gate clears it first (`testrun.assess_gate`)."""
    from simplon.kernel import verdict  # lazy with the next, as in `_evidence`
    from simplon.tasks import testrun
    cfg = testrun.declared(data) if data.get("suites") else None
    declared = cfg.runs if cfg else ()

    def record(gate: "testrun.SuiteRun") -> str:
        assert cfg is not None
        return f"{cfg.reports.rstrip('/')}/{verdict.GATE_RECORD.format(gate=gate.name)}"

    def files(gate: "testrun.SuiteRun") -> tuple[str, ...]:
        assert cfg is not None
        return (*((f"{cfg.reports.rstrip('/')}/{gate.junit}",) if gate.suite else ()),
                *((f"{gate.results_from.rstrip('/')}/*.xml",) if gate.results_from else ()))

    tests = {_words(group, name) for group in _ci_groups(manifest) if group.split(".", 1)[0] == "test"
             for name in manifest.tasks[group]}
    gates_of: dict[str, tuple[testrun.SuiteRun, ...]] = {}
    own: dict[str, tuple[str, ...]] = {}  # the record a `test:suite` member clears itself
    for leaf in leaves:
        if cfg and leaf.words == cfg.logs_command:
            continue  # si#1324: it collects what the phases left, wherever it stands
        named = testlevels.suite_of(leaf.spec, leaf.words.split()[-1])
        runs_gate = bool(named)
        found = (declared if leaf.spec.command == ACCEPT_COMMAND else
                 tuple(gate for gate in declared if (gate.name == named if runs_gate else
                                                     leaf.words in (gate.command, f"test {gate.name}")))[:1])
        if found or (not leaf.spec.after_all and (leaf.words in tests or leaf.spec.command.startswith("test:"))):
            gates_of[leaf.words] = found
            own[leaf.words] = tuple(record(gate) for gate in found) if runs_gate else ()
    if len(gates_of) < 2:
        return {}
    out: dict[str, Phase] = {}
    accepts = {leaf.words for leaf in leaves if leaf.spec.command == ACCEPT_COMMAND}
    for words, found in gates_of.items():
        if words in accepts or not found:
            out[words] = Phase((), why="it runs every suite in one step" if words in accepts else
                               "no suite of `suites:`, so the manifest does not say what it leaves")
            continue
        gate = found[0]
        left = (*files(gate), *((record(gate),) if own[words] or files(gate) else ()))
        others = [path for other, theirs in gates_of.items() if other != words
                  for one in theirs for path in (*files(one), record(one))]
        shared = tuple(path for path in left if path not in own[words] and any(_overlap(path, o) for o in others))
        paths = tuple(path for path in left if path not in shared)
        out[words] = Phase(paths, shared, "" if left else "its suite names no file it leaves; `results_from:` does")
    return out


def _overlap(one: str, other: str) -> bool:
    """Whether two paths a gate leaves, each a file or a directory's `*.xml`, can name the same file."""
    (here, mine), (there, theirs) = (posixpath.split(posixpath.normpath(path)) for path in (one, other))
    return here == there and (fnmatch.fnmatchcase(mine, theirs) or fnmatch.fnmatchcase(theirs, mine))


def _artifact_names(archive: str, lines: Sequence[str]) -> dict[str, str]:
    """An artifact name for each phase's command words: `<archive>-` and the words, every character
    `upload-artifact` refuses, and the space, a `-`. Two that spell the same name get `-2`, `-3`, and none takes the
    name of an upload at the end of the job; compared without case, as a download onto a disk may be."""
    taken = {archive.lower(), f"{archive}-evidence".lower()}
    out: dict[str, str] = {}
    for line in lines:
        base = f"{archive}-" + re.sub(r'[\\/:<>|*?"\s]', "-", line)
        candidate, n = base, 1
        while candidate.lower() in taken:
            n += 1
            candidate = f"{base}-{n}"
        taken.add(candidate.lower())
        out[line] = candidate
    return out


#: si#1279: what a job says where its test members each publish their results, and where one does not.
PHASES_NOTE = ("si#1279: the results of {members} are uploaded right after the step that made them, unless it was "
               "skipped. A job that meets its time limit in a step the runner does not end starts no later one, `always()` or not, "
               "and what is uploaded only at the end is lost with it.")
PHASES_END_NOTE = " The uploads at the end stay."


def _logs(manifest: Manifest, data: Mapping[str, object]) -> tuple[str, str]:
    """si#1324: `suites: logs:` and `logs_command:`, both "" where the manifest names no such command."""
    from simplon.tasks import testrun  # lazy, as in `_evidence`
    cfg = testrun.declared(data) if data.get("suites") else None
    if cfg is None or not cfg.logs_command:
        return "", ""
    if cfg.logs_command not in {_words(group, name) for group, specs in manifest.tasks.items() for name in specs}:
        raise ValueError(f"derived CI: `suites: logs_command: {cfg.logs_command}` names no command of the manifest, so "
                         f"the logs would never be collected; it is written as the CLI types it, group and command")
    return cfg.logs, cfg.logs_command


#: si#1324: what a job says about the logs between its test members.
LOGS_NOTE = ("si#1324: after each test member that was not skipped, `{command}` runs as well and `{logs}` is uploaded "
             "under that member's name. The logs reach back to the start of the containers. A failure there is a "
             "warning.")
LOGS_ABSENT_NOTE = ("si#1324: no logs are uploaded between the test members: `{command}` (`suites: logs_command:`) is "
                    "not a member of this job.")


def _step_params(step: workflowschema.Step) -> dict[str, "str | EnvValue"]:
    """A model step's `params`, as a declared step's `params:` holds them."""
    return {param.param_name: EnvValue(param.param_env) if param.param_env else param.param_value
            for param in step.params}


def _phases_note(phases: Mapping[str, Phase], ends: bool) -> str:
    """The job's comment about `phases`: which are uploaded early, and every one that is not, by reason.
    `ends`: the job has uploads at its end."""
    parts = []
    if early := [f"`{words}`" for words, phase in phases.items() if phase.paths]:
        parts.append(PHASES_NOTE.format(members=", ".join(early)) + (PHASES_END_NOTE if ends else ""))
    late: dict[tuple[str, str], list[str]] = {}  # by what is said of them, so one reason is one paragraph
    for words, phase in phases.items():
        why = phase.why or (f"another test member of this job may write {', '.join(f'`{p}`' for p in phase.shared)} too "
                            f"(`{ACCEPT_COMMAND}`, or one whose suite has the same path under `suites:`)" if phase.shared else "")
        if why:
            late.setdefault(("only part of the results" if phase.paths else "nothing", why), []).append(f"`{words}`")
    parts += [f"si#1279: right after its step, {what} is uploaded of {', '.join(members)}: {why}."
              for (what, why), members in late.items()]
    return "\n\n".join(textwrap.fill(part, width=95, break_on_hyphens=False) for part in parts)


def derive(manifest: Manifest, data: Mapping[str, object]) -> Derivation:
    """The derived CI workflow of a product, as the generated model (si#858, spec section 5): the push run,
    `ci.yml`. The cadence workflows are `derive_all`'s (si#860).

    One job on the product's machine (`runner:`), its steps in this order: the docker probe and the disk
    preflight where the machine's disk persists and the product placed them; the commands `ci: prepare:`
    names (si#992, si#1003); the leaves `select` chose, in its order; the `after_all` leaves (the
    report), in their own order, so a verdict over the run comes after the run; the report's
    upload; the disk cleanup. A job with no leaf to run is refused (Review Focus 2): its file would be a green tick over
    nothing. The conditions of the steps are not here: they are GitHub's spelling of the order, and
    `to_workflow` writes them.
    """
    return _derive(manifest, data, ("",))


def _cadences(manifest: Manifest) -> list[str]:
    """Every `ci: cadence:` value a CI leaf that may run carries, and since si#993 an aggregate with
    `ci: platforms:`, in first-written order (si#860)."""
    found: list[str] = []
    for group in _ci_groups(manifest):
        for spec in manifest.tasks[group].values():
            if isinstance(spec, Task) and not spec.ci.skip and spec.unattended and spec.ci.cadence:
                found.append(spec.ci.cadence)
            elif (matrix := matrix_of(spec)) is not None and matrix.cadence:
                found.append(matrix.cadence)
    return list(dict.fromkeys(found))


def _cadence_groups(manifest: Manifest, own: Set[str] = frozenset()) -> list[tuple[str, ...]]:
    """The cadence values of each cadence workflow, one tuple per file, each only where a leaf carries its cadence
    and the product declares no workflow of that file's key (`own`, the one switch rule of `workflows`)."""
    cadences = _cadences(manifest)
    crons = tuple(c for c in cadences if c not in CADENCE_PATHS)
    groups = [*((c,) for c in ("nightly", "manual") if c in cadences), *((crons,) if crons else ())]
    return [group for group in groups if _key_of(_path_of(group[0])) not in own]


def _cadence_derivations(manifest: Manifest, data: Mapping[str, object],
                         own: Set[str] = frozenset()) -> tuple[Derivation, ...]:
    """The nightly, manual and scheduled workflows, each only where a leaf carries its cadence (si#860) and the
    product has not declared the file's key as its own."""
    return tuple(_derive(manifest, data, group) for group in _cadence_groups(manifest, own))


def derive_all(manifest: Manifest, data: Mapping[str, object]) -> tuple[Derivation, ...]:
    """Every derived CI workflow (si#860): `ci.yml` first, then `ci-nightly.yml`, `ci-manual.yml` and
    `ci-scheduled.yml`, each only when a leaf carries its cadence. `derive`'s refusal of a push run with nothing
    to run stands here too (Review Focus 2)."""
    return (derive(manifest, data), *_cadence_derivations(manifest, data))


# --- a gate's own file (si#861 command 5) ---------------------------------------------------------------------

#: The job in front of the gated one, and the kernel step it is: the decide table of decision 7.
DECIDE_JOB = "decide"
GATE_DECIDE = "gate-decide"
#: The decide step's id, which the job's `outputs:` read.
DECIDE_STEP = "decide"
#: A run that hangs is neither green nor red: the decide job asks GitHub for a file list and nothing else.
DECIDE_TIMEOUT_MINUTES = 10
#: The gated job's condition: the decide job's verdict.
GATE_OPEN = f"needs.{DECIDE_JOB}.outputs.run == 'true'"

#: The decide table (decision 7), in bash. It reads ONLY its step's `env:` - the event fields, the gate's label
#: and its pattern - so nothing a pull request author controls is interpolated into the script, and a test runs
#: the rendered text as it stands. A `gh` that fails fails the step under `set -e`: a failed probe is not a pull
#: request that changed nothing. An empty `PATTERN` (a gate with no `paths:`) asks for no files, since the
#: empty ERE matches every one. `has_label` reads GitHub's `toJSON` of the label names, where a name is a quoted
#: JSON string, so the gate's label is quoted the same way and a longer label holding it does not count.
#: GitHub's files endpoint lists at most 3000 files: where no listed file matches, the pull request's own
#: `changed_files` count is asked for, and a list shorter than that count is taken as a match, since a truncated
#: list cannot say "nothing matches". A file name is the author's, so the listing is logged between
#: `::stop-commands::` and its token, where a name that reads as a workflow command is only text. `SYNCHRONIZE` is
#: `false` for a gate with `synchronize: false` (si#1058), whose file hears no `synchronize`: then every pull request
#: event while the gate's label is on the pull request opens it, whatever the paths say and whichever label was just
#: added, since no push ran it for the head. A skipped run there would be a green run of the gate for a head nothing
#: verified, and rule `gate-label-needs-run` would take it as the label's run (si#1058 review F1).
GATE_DECIDE_SCRIPT = r"""set -euo pipefail
decide() {
  why="$(printf '%s' "$2" | tr '\r\n' '  ')"
  echo "run=$1" >> "$GITHUB_OUTPUT"
  echo "why=$why" >> "$GITHUB_OUTPUT"
  echo "run=$1 - $why"
  exit 0
}
has_label() {
  quoted="\"$(printf '%s' "$LABEL" | sed 's/[\\"]/\\&/g')\""
  [ -n "$LABEL" ] && case "$LABELS" in *"$quoted"*) true ;; *) false ;; esac
}
matched=""
changed() {
  if [ -z "$PATTERN" ]; then
    echo "the gate has no paths:, so no changed file opens it"
    return 0
  fi
  files="$(gh api --paginate "repos/$GITHUB_REPOSITORY/pulls/$PR/files?per_page=100" --jq '.[].filename')"
  token="gate-$$-$RANDOM$RANDOM$RANDOM"
  echo "changed files of pull request #$PR:"
  echo "::stop-commands::$token"
  printf '%s\n' "$files"
  echo "::$token::"
  rc=0
  hits="$(printf '%s\n' "$files" | grep -E -- "$PATTERN")" || rc=$?
  if [ "$rc" -gt 1 ]; then
    echo "::error::grep could not match the gate's pattern (exit $rc): $PATTERN"
    exit 1
  fi
  if [ -n "$hits" ]; then
    matched="${hits%%$'\n'*} matches the gate's paths"
    return 0
  fi
  listed="$(printf '%s' "$files" | grep -c '')" || true
  total="$(gh api "repos/$GITHUB_REPOSITORY/pulls/$PR" --jq .changed_files)"
  case "$total" in
    ''|*[!0-9]*) echo "::error::GitHub gave no count of the changed files of pull request #$PR: '$total'"; exit 1 ;;
  esac
  if [ "$total" -gt "$listed" ]; then
    matched="the pull request changes $total files and GitHub lists only the first $listed, which the gate takes as a match rather than trust a truncated list"
  fi
}
case "$EVENT" in
  workflow_dispatch) decide true "the workflow was dispatched" ;;
  schedule) decide true "the schedule fired" ;;
  pull_request) ;;
  *) echo "::error::the gate reads no '$EVENT' event"; exit 1 ;;
esac
if [ "$SYNCHRONIZE" = false ] && has_label; then
  decide true "$ACTION, and the pull request carries the label $LABEL; the gate does not run on synchronize, so every event with its label on runs it"
fi
case "$ACTION" in
  opened)
    if [ -z "$PATTERN" ]; then decide false "opened, and the gate has no paths:; it opens on its label $LABEL"; fi
    changed
    if [ -n "$matched" ]; then decide true "opened, and $matched"; fi
    if [ -z "$LABEL" ]; then decide false "opened, and no changed path matches the gate's paths"; fi
    decide false "opened, and no changed path matches the gate's paths; a gate label set at opening runs it on its own labeled event" ;;
  synchronize|reopened)
    if has_label; then decide true "$ACTION, and the pull request carries the label $LABEL"; fi
    changed
    if [ -n "$matched" ]; then decide true "$ACTION, and $matched"; fi
    decide false "$ACTION, no changed path matches the gate's paths, and the pull request does not carry the label ${LABEL:-(the gate has none)}" ;;
  labeled)
    if [ -z "$LABEL" ] || [ "$ADDED_LABEL" != "$LABEL" ]; then
      decide false "labeled $ADDED_LABEL, which is not the gate's label ${LABEL:-(the gate has none)}"
    fi
    changed
    if [ -n "$matched" ]; then decide false "labeled $LABEL, and $matched, so opened or synchronize already ran it for this head"; fi
    decide true "labeled $LABEL, and no changed path matches the gate's paths" ;;
  *) echo "::error::the gate reads no pull_request action '$ACTION'"; exit 1 ;;
esac
"""
DECIDE_NAME = "Decide whether the gate opens"
#: The event fields the decide step reads, as GitHub hands them over; a missing one is the empty string, and a
#: missing pull request's labels are `null`.
DECIDE_EVENT_ENV: Mapping[str, str] = {
    "EVENT": "${{ github.event_name }}", "ACTION": "${{ github.event.action }}",
    "ADDED_LABEL": "${{ github.event.label.name }}",
    "LABELS": "${{ toJSON(github.event.pull_request.labels.*.name) }}",
    "PR": "${{ github.event.pull_request.number }}"}
VERDICT_NAME = "Say the gate's verdict"
#: The verdict once more, where a reader of the run's page finds it without opening the log.
VERDICT_SCRIPT = 'echo "run=$RUN - $WHY" | tee -a "$GITHUB_STEP_SUMMARY"'

DECIDE_NOTE = (
    "si#861: whether the gate of `{words}` opens, decided once per event from what the event says and the pull "
    "request's changed files, never from earlier runs. A dispatch or the schedule runs it. A pull request "
    "`opened` runs it when a changed path matches the gate's `paths:`; `synchronize` and `reopened` when one "
    "matches or the pull request carries the gate's `label:`; `labeled` when the label just added is the gate's "
    "and no changed path matches, because a match already ran it on `opened` or `synchronize`. Removing the "
    "label and adding it again runs it again, on purpose, when no changed path matches; on a pull request whose "
    "paths match, re-run the workflow run instead. Every verdict says why, in the log and in the job summary.",
    "The decide step reads the event, the label and the pattern from its `env:` and nothing else is written into "
    "its script; the token is in that step's `env:` alone. A `gh` that fails fails the step: a failed probe is "
    "not a pull request that changed nothing. No checkout and no launcher: nothing here runs the product. "
    "GitHub's files endpoint lists at most 3000 files: where the pull request changes more files than are "
    "listed, the gate takes that as a match rather than trust a truncated list. The changed files are logged "
    "with workflow commands stopped, since a file name is the pull request author's.")
#: si#1058 (netctl#2042): what the decide note says of the estate files a gate with `paths:` opens on and leaves out.
DECIDE_NOTE_ESTATES = (
    "si#1058: the gate also opens on the product's estate files, as if its `paths:` named them: an estate is what a "
    "deployment acts on, so a pull request changing only one needs the gate as much as one changing its code. Every "
    "entry of `cd: estates: paths:`, resolved from the product's root (through the directory `env_var` names where "
    "this gate's `ci: env:` sets it), each read literally. It opens on: {inside}. Left out, as no file of this "
    "repository (absolute, or above its root): {outside}.")
#: si#1058: what the decide note says of a gate with `synchronize: false`, after DECIDE_NOTE.
DECIDE_NOTE_WITHOUT_SYNCHRONIZE = (
    "si#1058: the gate of `{words}` declares `synchronize: false`, so this file listens to no `synchronize`: a push to "
    "the pull request starts no run of it, and the new head has no verdict of the gate until a pull request event "
    "arrives while the gate's label is on (adding any label, or the gate's label again, or reopening) or somebody "
    "dispatches the workflow. Every pull request event with the gate's label on runs it, whatever the paths say, since "
    "no push ran it for the head.")

GATED_NOTE = (
    "si#861: the members of `{words}`, behind its gate: this job runs only when the decide job says so. It runs "
    "the members in plan order, a consumer after its producer, and the ones that run after all the others (the "
    "report, a teardown) last and always. A Deploy member in plan order (a command of an env-first group) runs "
    "like a preparation step: every later member waits for its success, so a deployment that did not come up "
    "shows as one red step and the members after it as skipped. Every other member after the first runs unless the run is cancelled or a "
    "preparation step or a Deploy member went red, so one red member hides none of the others.",
    "A run in progress is never cancelled by the next one for the same ref (netctl#513): GitHub keeps one pending "
    "run per group, and a newer one replaces it. The group is the ref and the decide job's verdict, so a run the "
    "gate skipped only ever shares a group with skipped runs and never replaces a pending run that would have run.")


#: si#1167: the note of a scheduled aggregate's job, `{when}` its cadence's (`_scheduled_when`).
SCHEDULED_NOTE = (
    "si#1167: the members of `{words}`, on its `cadence:` alone: this job runs {when}, never on a push or a pull "
    "request. It runs the members in plan order, a consumer after its producer, and the ones that run after all "
    "the others (the report, a teardown) last and always. A Deploy member in plan order (a command of an "
    "env-first group) runs like a preparation step: every later member waits for its success. Every other member "
    "after the first runs unless the run is cancelled or a preparation step or a Deploy member went red, so one "
    "red member hides none of the others.",
    "A run in progress is never cancelled by the next one: GitHub keeps one pending run per group, and a newer one "
    "replaces it.")


#: si#1167 (Marco, 2026-12-14, option A): the input a calling release hands the nightly, the commit it tagged; and the
#: commit the nightly's job checks out - that one when called, else its run's own (a schedule's or a dispatch's).
CALL_INPUT = "commit"
CALLED_REF = f"${{{{ inputs.{CALL_INPUT} || github.sha }}}}"

CALLED_NOTE = (
    "si#1167: release.yml runs this file too, as a job of its own after the tag and before anything it publishes, "
    "handing it the tagged commit as `{input}`; this job checks that commit out, and its run's own commit when the "
    "schedule or a dispatch starts it. A release's run queues in a group of its own commit, so it never displaces "
    "a pending nightly, and no nightly displaces it.")


def nightly_runs(manifest: Manifest, own: Set[str] = frozenset()) -> tuple[GateRun, ...]:
    """si#1167: the files release.yml runs as its complete test - every aggregate with `ci: { cadence: nightly }` and
    no `gate:` (si#1167's nightly), whose file the kernel derives (`own`, the one switch rule: a file the product
    declares is its own and may not take a call). Several are all run, each as a job of its own, and every
    publishing job waits for all of them: the complete test is everything a night runs. () where there is none, and
    the release then publishes after its own job as before, which its note says (`releasepipeline`)."""
    return tuple(run for run in gates(manifest)
                 if run.ci.gate is None and run.ci.cadence == "nightly" and _key_of(run.path) not in own)


def _scheduled_when(cadence: str) -> str:
    """When a scheduled aggregate's file runs, in its note (si#1167)."""
    if cadence == "nightly":
        return f"every night at `{NIGHTLY_CRON}` (UTC) and when dispatched"
    if cadence == "manual":
        return "only when dispatched"
    return f'on the schedule "{cadence}" and when dispatched'


def _gate_cron(cadence: str) -> tuple[str, ...]:
    """The `schedule` a gate's `cadence:` adds to its own file: none for `manual` or no cadence."""
    return (NIGHTLY_CRON,) if cadence == "nightly" else () if cadence in ("", "manual") else (cadence,)


def derive_gate(manifest: Manifest, data: Mapping[str, object], run: GateRun, *, called: bool = False) -> Derivation:
    """A gate's own workflow file (si#861): a decide job, and the gated job behind it.

    The decide job runs on the product's machine with no checkout and no preparation (the gated job on the
    aggregate's `ci: runner:` where it names one, si#1049), and carries the gate as
    data (`Gate`: the globs, the label, the ERE `glob_pattern` makes of them). The gated job is built as `_job`
    builds the main one, over the gate's members in order (preparation, the members, the `after_all` ones, the
    report upload, cleanup), and it waits for the decide job's verdict, carries the gate's `env:` and the
    aggregate's `timeout_minutes:`. The triggers are the four pull request events the decide table reads, the
    `cadence:`'s schedule where there is one, and dispatch; never a push (decision 2).

    `called` (si#1167): a scheduled aggregate's file that release.yml runs (`nightly_runs`) also takes a
    `workflow_call` with the input `commit`, and its job checks that commit out (`CALLED_REF`).
    """
    artifacts = artifactsection.declared(data)
    elsewhere = _gated(gates(manifest))
    _refuse_members_consuming_from_outside(manifest, run, elsewhere, artifacts)
    # si#886: a member that is a `generated:` producer shares the gated job with a `test:generated` member, and a
    # member cannot opt out with `ci: { skip: }` (`_refuse_member`), so the derivation leaves it out here as `select`
    # does in a main or cadence run, and the file names it.
    members, regenerated = _without_producers_of_compared(
        list(order(_verify_before_regenerating(run.members))), data)
    # ... and a member that consumes what a left-out member produces is refused as `select` refuses it, naming why
    # the producer is out. This gate's own members are not "a member of another gate" here, so they are not passed.
    _refuse_consumers_of_absent_producers(manifest, members, dict(regenerated), artifacts,
                                          {words: other for words, other in elsewhere.items() if other.words != run.words},
                                          run.path)
    for member in members:
        # si#887, before `_params_of` asks the same: a member's way out is its gate, not `ci: { skip: }`.
        _refuse_unbound_required(member, gate=run.words)
    selection = _with_its_report(manifest, data, [Selection(tuple(members), tuple(regenerated))])[0]
    runner, labels = runner_of(data)
    ci = run.ci
    gate = ci.gate
    # si#1049 (Marco, 2026-12-10): the gated job runs on the aggregate's `ci: runner:` where it names one, with the
    # kernel steps of that machine; the decide job stays on the product's.
    own = None if ci.runner is None else runners.resolve(
        {"kind": ci.runner.kind, "labels": list(ci.runner.labels)}, f"the gate of `{run.words}` ci:")
    gated_runner, gated_labels = own or (runner, labels)
    kernel, _ = _kernel_steps(manifest, data, gated_runner)
    own_env = tuple(workflowschema.RunnerEnv(env_name=name, env_value=value) for name, value in ci.env.items())
    if gate is None:
        # si#1167: a scheduled aggregate - no pull request reaches this file, so no decide job stands in front: its
        # cadence's schedule and a dispatch run the job, and nothing else does.
        job = dataclasses.replace(
            _job(manifest, data, run.words.replace(" ", "-"), selection, gated_runner, gated_labels, kernel, run.path,
                 own_machine=own is not None),
            timeout_minutes=ci.timeout_minutes, env=own_env, checkout_ref=CALLED_REF if called else "")
        events = (*(workflowschema.Trigger(event="schedule", cron=cron) for cron in _gate_cron(ci.cadence)),
                  workflowschema.Trigger(event="dispatch"),
                  *((workflowschema.Trigger(event="workflow_call", dispatch_input=(workflowschema.DispatchInput(
                      input_name=CALL_INPUT, input_type="string", required=False,
                      description="The commit to test, as the calling release tagged it; empty is the run's own"),)),)
                    if called else ()))
        model = workflowschema.Workflow(path=run.path, title=_key_of(run.path), job=(job,), trigger=events)
        return Derivation(model, selection, run)
    # si#1058: the estate files open a gate that has `paths:` too (Marco, 2026-12-16: a label-only gate stays
    # label-only); read before the decide job, so a broken section refuses here whatever the gate.
    estate = estate_paths(data, ci.env)
    opening = estate.inside if gate.paths else ()
    decide = workflowschema.Job(
        key=DECIDE_JOB, step=(workflowschema.Step(kernel_step=GATE_DECIDE),), timeout_minutes=DECIDE_TIMEOUT_MINUTES,
        runner=workflowschema.Runner(kind=workflowschema.RUNNER_KINDS[runner.kind], labels=labels),
        gate=workflowschema.Gate(paths=gate.paths, label=gate.label, estate_paths=opening,
                                 estate_paths_outside=estate.outside if gate.paths else (),
                                 pattern="|".join(part for part in (glob_pattern(gate.paths) if gate.paths else "",
                                                                    literal_pattern(opening)) if part),
                                 without_synchronize=gate.synchronize is False))
    gated = dataclasses.replace(
        _job(manifest, data, run.words.replace(" ", "-"), selection, gated_runner, gated_labels, kernel, run.path,
             own_machine=own is not None),
        needs=(decide,), condition=GATE_OPEN, timeout_minutes=ci.timeout_minutes, env=own_env)
    # si#1058: `synchronize: false` takes that event off the gate's pull request types, so a push starts no run.
    types = (tuple(kind for kind in _GATE_TYPES if kind != "synchronize") if gate.synchronize is False else ())
    events = (workflowschema.Trigger(event="pull_request_gate", types=types),
              *(workflowschema.Trigger(event="schedule", cron=cron) for cron in _gate_cron(ci.cadence)),
              workflowschema.Trigger(event="dispatch"))
    model = workflowschema.Workflow(path=run.path, title=_key_of(run.path), job=(decide, gated), trigger=events)
    return Derivation(model, selection, run)


def _decide_job(job: workflowschema.Job, run: GateRun) -> workflowgen.Job:
    """The decide job as the renderer's: two verbatim steps, no checkout, `prepared` so no preparation is added.
    The reap step `render` puts in front of every job stays: it starts no launcher."""
    assert job.gate is not None
    kind = next(name for name, known in workflowschema.RUNNER_KINDS.items() if known is job.runner.kind)
    labels = job.runner.labels
    decide = workflowgen.Step(verbatim={
        "name": DECIDE_NAME, "id": DECIDE_STEP, "shell": "bash",
        "env": {"GH_TOKEN": "${{ github.token }}", **DECIDE_EVENT_ENV, "PATTERN": job.gate.pattern,
                "LABEL": job.gate.label, "SYNCHRONIZE": "false" if job.gate.without_synchronize else "true"},
        "run": GATE_DECIDE_SCRIPT})
    verdict = workflowgen.Step(verbatim={
        "name": VERDICT_NAME, "shell": "bash",
        "env": {"RUN": f"${{{{ steps.{DECIDE_STEP}.outputs.run }}}}",
                "WHY": f"${{{{ steps.{DECIDE_STEP}.outputs.why }}}}"},
        "run": VERDICT_SCRIPT})
    extras: dict[str, object] = {
        "timeout-minutes": job.timeout_minutes, "permissions": {"contents": "read", "pull-requests": "read"},
        "outputs": {"run": f"${{{{ steps.{DECIDE_STEP}.outputs.run }}}}",
                    "why": f"${{{{ steps.{DECIDE_STEP}.outputs.why }}}}"}}
    parts = [part.format(words=run.words)
             for part in (*DECIDE_NOTE, *((DECIDE_NOTE_WITHOUT_SYNCHRONIZE,) if job.gate.without_synchronize else ()))]
    if job.gate.estate_paths or job.gate.estate_paths_outside:
        parts.append(DECIDE_NOTE_ESTATES.format(
            inside=", ".join(job.gate.estate_paths) or "none",
            outside=", ".join(job.gate.estate_paths_outside) or "none"))
    note = "\n\n".join(textwrap.fill(part, width=95) for part in parts)
    return workflowgen.Job(name=job.key, runs_on=labels[0] if len(labels) == 1 else labels, steps=(decide, verdict),
                           checkout=False, note=note, runner=runners.TABLE[kind], prepared=True, extras=extras)


# --- the auto-merge workflow's job (si#874) ---------------------------------------------------------------

#: The kernel step that merges: the generated `MERGE_SCRIPT` of the merge policy (`simplon.model.automerge`).
AUTO_MERGE = "auto-merge"


def _merge_job(job: workflowschema.Job) -> workflowgen.Job:
    """The auto-merge job as the renderer's: one verbatim step running `MERGE_SCRIPT`, no checkout, `prepared` so
    no preparation is added, and no si#756 reap step (`starts_no_container`). The step's `env:` is the policy's
    `INPUTS`: an input's GitHub expression as written, or the field of the model's `Merge` its source names. The
    job's own `concurrency:` group is the model's, so only a run that passes the `if:` takes it."""
    assert job.merge is not None
    kind = next(name for name, known in workflowschema.RUNNER_KINDS.items() if known is job.runner.kind)
    labels = job.runner.labels
    given = job.merge
    sources = {"ci_workflow": given.ci_workflow, "triggers": " ".join(given.triggers),
               "labels": "\n".join(f"{gate.workflow} {gate.label}" for gate in given.labels),
               "derived_gates": " ".join(given.derived_gates)}
    env = {name: expression or sources[source] for name, expression, source, _, _ in merge_policy.INPUTS}
    step = workflowgen.Step(verbatim={"name": merge_policy.STEP_NAME, "shell": "bash", "env": env,
                                      "run": merge_policy.MERGE_SCRIPT})
    head, tail = merge_policy.NOTE
    # A rule's key is one word with hyphens in it, which a wrap must not split.
    rules = [textwrap.fill(f"{key} ({source}): {reason}", width=95, subsequent_indent="  ", break_on_hyphens=False)
             for key, reason, source in merge_policy.RULES]
    note = "\n\n".join([textwrap.fill(head, width=95), "\n".join(rules), textwrap.fill(tail, width=95)])
    extras: dict[str, object] = {"if": job.condition, "timeout-minutes": job.timeout_minutes}
    if job.concurrency:
        extras["concurrency"] = {"group": job.concurrency, "cancel-in-progress": False}
    return workflowgen.Job(name=job.key, runs_on=labels[0] if len(labels) == 1 else labels, steps=(step,),
                           checkout=False, note=note, runner=runners.TABLE[kind], prepared=True, extras=extras,
                           reap=not job.starts_no_container)


def _permissions_note(permissions: Sequence[workflowschema.Permission]) -> str:
    """Why the workflow's token has each scope it names (si#874); "" for the kernel's default."""
    said = [p for p in permissions if p.reason]
    if not said:
        return ""
    return "si#874: the token's scopes below, and why each one:\n" + "\n".join(
        textwrap.fill(f"{p.scope}: {p.access} - {p.reason}", width=95, subsequent_indent="  ",
                      break_on_hyphens=False) for p in said)


# --- one test report per workflow run (si#1368) ------------------------------------------------------------

#: The last job of a workflow whose test levels run in more than one job or cell.
REPORT_JOB = "test-report"
#: Its kernel step that fetches every test job's hand-ins, and the last step of a test job, which hands them on.
RESULTS_DOWNLOAD, RESULTS_UPLOAD = "results-download", "results-upload"
RESULTS_ARTIFACT = "test-results"
#: The run and the attempt a job's results are from. A re-run of one job leaves the other jobs' results of the attempt
#: before, so the report asks each job which attempt it last ran in (its output) rather than taking the newest.
_ATTEMPT = "format('{0}.{1}', github.run_id, github.run_attempt)"

REPORT_JOB_NOTE = (
    "si#1368: one report for this run. Its test levels run in several jobs, so each of them hands its results on as an "
    "artifact, and this job, after all of them and also when one is red, renders one report grouped by level. A level "
    "that did not run, and a job whose results did not arrive, stand in it by name.",
    "A report that cannot be made shows this job red and leaves the run's verdict to the tests (`continue-on-error`). "
    "Re-running one failed job runs this one again: it takes that job's new results and the other jobs' old ones, "
    f"which are kept {workflowgen.HANDOFF_RETENTION_DAYS} days.")
RESULTS_NOTE = ("si#1368: the results of the test levels of this job, for the one report the job `test-report` makes. "
                "They cross as one archive (si#1479). A failed upload is named there and never changes this job's verdict.")


def _levels_of(manifest: Manifest, data: Mapping[str, object], words: Collection[str]) -> tuple[str, ...]:
    """The hand-ins the commands `words` leave (`runreport.entries`), `test:accept` standing for every gate."""
    cfg = runreport.suites_of(data)
    everything = any(isinstance(spec, Task) and spec.command == ACCEPT_COMMAND and _words(group, name) in words
                     for group, members in manifest.tasks.items() for name, spec in members.items())
    gates = {gate.name for gate in cfg.runs} if cfg and everything else set()
    return tuple(entry.slug for entry in runreport.entries(manifest, cfg)
                 if entry.slug in gates or set(entry.words) & set(words))


def suites_here(manifest: Manifest, data: Mapping[str, object], words: Collection[str]) -> str:
    """The entries of `suites:` a job that runs the commands `words` answers for, as `test:failures` is told them (si#1462).
    One that no task runs is among them everywhere: no other workflow answers for it, so its missing report stays red."""
    cfg = runreport.suites_of(data)
    here = _levels_of(manifest, data, words)
    accepted = any(isinstance(spec, Task) and spec.command == ACCEPT_COMMAND
                   for members in manifest.tasks.values() for spec in members.values())
    unrun = {entry.slug for entry in runreport.entries(manifest, cfg) if not entry.words and not accepted}
    return json.dumps([run.name for run in (cfg.runs if cfg else ()) if run.name in here or run.name in unrun])


def reporter(manifest: Manifest) -> "Leaf | None":
    """The command that makes a run's one report: the product's `test:report`, or the one the kernel places (si#450). None
    where there is none, and where the product keeps it out of CI (`ci: { skip: }`, `unattended: false`)."""
    return next((Leaf(_words(group, name), spec) for group, members in manifest.tasks.items() for name, spec in members.items()
                 if isinstance(spec, Task) and spec.command == workflowgen.REPORT_COMMAND
                 and not spec.ci.skip and spec.unattended is True), None)


def _with_its_report(manifest: Manifest, data: Mapping[str, object], selections: Sequence[Selection],
                     others: Iterable[Leaf] = ()) -> list[Selection]:
    """The selections of one workflow file with its report (si#450): every file that runs a test ends with one, also where
    the command is a member of none of them. The one nobody asked for (`advisory`, the kernel's) is not run over nothing."""
    leaf = reporter(manifest)
    runs = [one for one in (*(each for selection in selections for each in selection.leaves), *others)
            if one.spec.command != workflowgen.REPORT_COMMAND]
    if _levels_of(manifest, data, [one.words for one in runs]):
        if leaf is None or any(one.spec.command == workflowgen.REPORT_COMMAND for each in selections for one in each.leaves):
            return list(selections)
        at = next((n for n, selection in enumerate(selections) if _runs(selection)), 0)
        return [each._replace(leaves=(*each.leaves, leaf), skipped=tuple(one for one in each.skipped if one.words != leaf.words))
                if n == at else each for n, each in enumerate(selections)]
    return [each._replace(leaves=tuple(one for one in each.leaves
                                       if not (one.spec.command == workflowgen.REPORT_COMMAND and one.spec.advisory)))
            for each in selections]


def report_machine(data: Mapping[str, object], jobs: Sequence[workflowschema.Job]) -> workflowschema.Runner:
    """Where the last job runs: on a GitHub-hosted machine where a job of the workflow runs on one already, so that the
    product's own machine is not kept for it; otherwise where the product's jobs run."""
    hosted = any(job.runner.kind.setup_python for job in jobs)
    runner, labels = runner_of({} if hosted else data)
    return workflowschema.Runner(kind=workflowschema.RUNNER_KINDS[runner.kind], labels=labels,
                                 python="" if hosted else python_of(data))


def report_minutes(leaf: Leaf) -> int:
    """The time limit of the last job: GitHub's own is six hours. A longer one of the product's holds."""
    return max(REPORT_TIMEOUT_MINUTES, leaf.spec.ci.timeout_minutes or 0)


def report_units(jobs: Sequence[workflowschema.Job], levels: Mapping[str, tuple[str, ...]]) -> tuple[runreport.Unit, ...]:
    """What the last job expects of `jobs`, cell by cell."""
    return tuple(runreport.Unit(f"{job.key} ({cell})" if cell else job.key, job.key, _output(cell), levels[job.key])
                 for job in jobs for cell in _cell_values(job)[1])


def _output(cell: str) -> str:
    """The job output that says a cell's attempt. GitHub takes letters, digits, `-` and `_` there, and `3.14` has a dot."""
    return "attempt" + (f"-{re.sub(r'[^A-Za-z0-9_-]', '_', cell)}" if cell else "")


def _cell_values(job: workflowschema.Job) -> tuple[str, tuple[str, ...]]:
    """The `matrix.` key that tells `job`'s cells apart and its values; ("", ("",)) for a job of one cell."""
    if job.matrix is None:
        return "", ("",)
    if job.matrix.python:
        return "python", job.matrix.python
    return ("route", job.matrix.route) if job.matrix.route else ("cell", job.matrix.platform)


def _one_report(manifest: Manifest, data: Mapping[str, object], jobs: Sequence[workflowschema.Job],
                selections: Sequence[Selection], held: Sequence[ChainRun],
                path: str) -> tuple[tuple[workflowschema.Job, ...], tuple[runreport.Unit, ...]]:
    """`jobs` with one report over all of them, and what its job is told to expect. Unchanged where one job of one
    cell runs every test level: its `test:report` step is the run's one report already, and a further job would cost
    a repository with one machine another wait for it. Unchanged too where nothing makes a report (`reporter`)."""
    leaf = next((leaf for selection in selections for leaf in _lasts(selection)
                 if leaf.spec.command == workflowgen.REPORT_COMMAND), None)
    if leaf is None:
        return tuple(jobs), ()
    named = {id(each.spec): each.words for each in (*(one for selection in selections for one in selection.leaves),
                                                    *(member for run in held for member in run.members))}
    levels = {job.key: _levels_of(manifest, data, [named[id(step.task)] for step in job.step
                                                   if step.task is not None and id(step.task) in named])
              for job in jobs}
    testing = [job for job in jobs if levels[job.key]]
    if sum(len(_cell_values(job)[1]) for job in testing) < 2 and all(job.matrix is None for job in testing):
        return tuple(jobs), ()
    units = report_units(testing, levels)
    out: list[workflowschema.Job] = []
    for job in jobs:
        steps = [step for step in job.step if step.kernel_step != REPORT_UPLOAD
                 and not (step.task is not None and isinstance(step.task, Task)
                          and step.task.command == workflowgen.REPORT_COMMAND)]
        # The main job hands on what it has whatever its levels are: a `merge:` directory may be another command's.
        if job in testing or job.matrix is None:
            end = len(steps) - (bool(steps) and steps[-1].kernel_step == DISK_CLEANUP)
            steps.insert(end, workflowschema.Step(kernel_step=RESULTS_UPLOAD))
        out.append(dataclasses.replace(job, step=tuple(steps)))
    out.append(workflowschema.Job(
        key=REPORT_JOB, permission=read_scopes((leaf.spec,)),
        needs_declared=tuple(job.key for job in jobs), condition="${{ !cancelled() }}",
        timeout_minutes=report_minutes(leaf),
        step=(workflowschema.Step(kernel_step=RESULTS_DOWNLOAD),
              _leaf_step(leaf, f"derived workflow '{path}'", timeout_minutes=leaf.spec.ci.timeout_minutes),
              workflowschema.Step(kernel_step=REPORT_UPLOAD)),
        runner=report_machine(data, jobs)))
    _reports(data)  # refused here, at the decision, rather than when a step is written
    return tuple(out), units


def _after_take_over(spec: Task) -> bool:
    """Whether the leaf runs even where another run was taken over (si#1436): it reads more than the commit's content."""
    return bool(spec.ci.after_take_over) or spec.command in artifactschema.READS_HISTORY


def _taking_over(manifest: Manifest, data: Mapping[str, object], jobs: Sequence[workflowschema.Job], selection: Selection,
                 held: Sequence[ChainRun]) -> tuple[workflowschema.Job, ...]:
    """`jobs` behind the job that may take over a green run for the same content (si#1436), and after them the job of the
    main job's marked leaves. A matrix job with a marked leaf always runs, so nothing is asked of the other run about it."""
    marked = [leaf for leaf in _runs(selection) if _after_take_over(leaf.spec)]
    always = {id(leaf.spec) for leaf in (*_cells(selection), *(member for run in held for member in run.members))
              if _after_take_over(leaf.spec)}
    out = [job if job.matrix is not None and any(id(step.task) in always for step in job.step)
           else dataclasses.replace(job, on_takeover=takeover.SKIPPED) for job in jobs]
    if marked:
        runner, labels = runner_of(data)
        kernel, _ = _kernel_steps(manifest, data, runner)
        out.append(dataclasses.replace(
            _job(manifest, data, takeover.HISTORY_JOB, Selection(tuple(marked), ()), runner, labels, kernel, PATH),
            on_takeover=takeover.ONLY))
    _refuse_marks_that_take_from_a_skipped_job(manifest, out)
    planned = tuple(workflowschema.PlannedJob(job_key=job.key, cells=_cell_values(job)[1] if job.matrix else ())
                    for job in out if job.on_takeover == takeover.SKIPPED)
    hosted, machine = runner_of({})
    return (workflowschema.Job(
        key=takeover.JOB, no_checkout=True, starts_no_container=True, timeout_minutes=takeover.TIMEOUT_MINUTES,
        condition=f"github.event_name == 'push' && github.ref == 'refs/heads/{workflowgen.DEFAULT_BRANCH}'",
        permission=(workflowschema.Permission(scope="actions", access="read"),
                    workflowschema.Permission(scope="contents", access="read")),
        step=(workflowschema.Step(kernel_step=takeover.STEP),),
        take_over=workflowschema.TakeOver(planned=planned, reported=any(
            step.kernel_step == REPORT_UPLOAD for job in jobs for step in job.step)),
        runner=workflowschema.Runner(kind=workflowschema.RUNNER_KINDS[hosted.kind], labels=machine)), *out)


def _refuse_marks_that_take_from_a_skipped_job(manifest: Manifest, jobs: Sequence[workflowschema.Job]) -> None:
    """si#1436: a leaf that runs after a takeover and consumes what a leaf that does not run then makes would fail on a
    missing file, on the default branch alone. A DIAGNOSIS, naming both."""
    words = {id(spec): _words(group, name) for group, members in manifest.tasks.items() for name, spec in members.items()}
    ran = [step.task for job in jobs if job.on_takeover != takeover.SKIPPED for step in job.step
           if isinstance(step.task, Task)]
    here = {artifact for spec in ran for artifact in handoff._bound(spec.produces)}
    for spec in ran:
        for artifact in handoff._bound(spec.consumes):
            maker = next((step.task for job in jobs for step in job.step if isinstance(step.task, Task)
                          and artifact in handoff._bound(step.task.produces)), None)
            if maker is not None and artifact not in here:
                raise ValueError(
                    f"derived CI: '{words[id(spec)]}' runs even where a run was taken over (`ci: take_over:`), and it "
                    f"consumes '{artifact}', which '{words[id(maker)]}' makes and does not make then, so it would fail on a "
                    f"missing file. Mark '{words[id(maker)]}' with `ci: {{ after_take_over: true }}` too, or take the mark "
                    f"off '{words[id(spec)]}'")


def _refuse_marks_nobody_reads(manifest: Manifest, data: Mapping[str, object], own: Set[str],
                               matrices: Sequence[ChainRun]) -> None:
    """si#1436: `ci: after_take_over:` is read where the derived ci.yml may take over a run and runs the leaf in its order.
    Anywhere else it would do nothing: a DIAGNOSIS, as a variant key nobody derives is."""
    read: set[str] = set()
    if manifest.take_over and KEY not in own:
        push = select(manifest, artifacts=artifactsection.declared(data), data=data)
        read = {leaf.words for leaf in (*_runs(push), *_cells(push), *(
            member for run in matrices if not run.matrix.cadence for member in run.members))}
    for group in _ci_groups(manifest):
        for name, spec in manifest.tasks[group].items():
            if isinstance(spec, Task) and spec.ci.after_take_over and _words(group, name) not in read:
                raise ValueError(
                    f"'{_words(group, name)}' declares `ci: after_take_over: true`, and nothing reads it: the key is for a "
                    f"command that the derived ci.yml runs on every push, not after all the others, in a product with "
                    f"`ci: take_over: true`. Take the key off, or write `take_over: true` under `ci:`")


def _take_over_job(job: workflowschema.Job) -> workflowgen.Job:
    """The deciding job as the renderer's (si#1436): the script, and the copy of the other run's test report where there is
    one. No checkout and no launcher: nothing here runs the product."""
    assert job.take_over is not None
    planned = [{"job": each.job_key, "cells": list(each.cells)} for each in job.take_over.planned]
    took = f"steps.{takeover.STEP}.outputs"
    steps = [workflowgen.Step(verbatim={
        "name": takeover.NAME, "id": takeover.STEP, "shell": "bash",
        "env": {"GH_TOKEN": "${{ github.token }}", "FORCED": "${{ github.event.forced }}", "PLANNED": json.dumps(planned)},
        "run": takeover.SCRIPT})]
    if job.take_over.reported:
        name, at = workflowgen.RELEASE_ARCHIVE, "taken-over"
        steps += [workflowgen.Step(verbatim=body) for body in (
            {"uses": workflowgen.DOWNLOAD_ACTION, "id": "report", "if": f"{took}.run != ''", "continue-on-error": True,
             "timeout-minutes": 1,
             "with": {"name": name, "path": at, "run-id": f"${{{{ {took}.run }}}}", "github-token": "${{ github.token }}"}},
            {"uses": workflowgen.UPLOAD_ACTION, "id": "copy", "if": "steps.report.outcome == 'success'",
             "continue-on-error": True, "timeout-minutes": 1,
             "with": {"name": name, "path": at, "if-no-files-found": "error", "retention-days": 90}},
            {"name": takeover.LOST_NAME, "if": f"{took}.run != '' && steps.copy.outcome != 'success'", "shell": "bash",
             "env": {"URL": f"${{{{ {took}.url }}}}"}, "run": takeover.LOST_SCRIPT})]
    return workflowgen.Job(
        name=job.key, runs_on=job.runner.labels[0], steps=tuple(steps), checkout=False, reap=False, prepared=True,
        note="\n\n".join(textwrap.fill(part, width=95) for part in takeover.NOTE),
        runner=runners.TABLE[next(name for name, known in workflowschema.RUNNER_KINDS.items() if known is job.runner.kind)],
        extras={"if": job.condition, "continue-on-error": True, "timeout-minutes": job.timeout_minutes,
                "permissions": {each.scope: each.access for each in job.permission},
                "outputs": {"run": f"${{{{ {took}.run }}}}"}})


def _reports_unasked(job: workflowschema.Job) -> bool:
    """Whether `job`'s report is one whose red decides nothing: the kernel's own (si#450), or the product's `advisory` one."""
    return all(step.task.advisory for step in job.step
               if isinstance(step.task, Task) and step.task.command == workflowgen.REPORT_COMMAND)


def _hands_on(job: workflowschema.Job) -> bool:
    return any(step.kernel_step == RESULTS_UPLOAD for step in job.step)


def _results_cached(job: workflowschema.Job) -> str:
    """si#1389: the name `job`'s results cross under through the Actions cache, one entry per job and cell."""
    return f"{RESULTS_ARTIFACT}-{job.key}"


def _results_into_cache(job: workflowschema.Job, key: str, reports: str) -> list[workflowgen.Step]:
    """`_results_steps` for `handoffs: cache`: a failure is a warning, as the upload's is."""
    axis = _cell_values(job)[0]
    return workflowgen._steps_of(cachehandoff.send(
        _results_cached(job), f"{reports}/{runreport.HANDINS}", workflow=key, tolerant=True,
        cell=f"${{{{ matrix.{axis} }}}}" if axis else "", note=textwrap.fill(RESULTS_NOTE, width=95)))


def _results_from_cache(jobs: Sequence[workflowschema.Job], reports: str) -> list[workflowgen.Step]:
    """`_download_step` for `handoffs: cache`: what each job of `jobs` handed on, each into a directory of its own."""
    return [step for job in jobs if _hands_on(job) for cell in _cell_values(job)[1]
            for step in workflowgen._steps_of(cachehandoff.receive(
                _results_cached(job), f"{reports}/{runreport.HANDINS}", job=job.key, unpack=workflowgen.UNPACK_SCRIPT,
                cell=cell, into=f"{reports}/{runreport.JOBS}/{job.key}{f'-{cell}' if cell else ''}", tolerant=True))]


PACK_RESULTS_SCRIPT = r"""rm -f -- "$ARCHIVE"
if [ -d "$RESULTS" ]; then COPYFILE_DISABLE=1 tar -czf "$ARCHIVE" -C "$(dirname -- "$RESULTS")" -- "$(basename -- "$RESULTS")"; fi
"""


def _results_steps(job: workflowschema.Job, key: str, reports: str) -> list[workflowgen.Step]:
    """The upload of a test job's hand-ins, as one archive: a large suite leaves over 100000 files, and
    actions/upload-artifact ends with `Maximum call stack size exceeded` while it lists that many (si#1479). The attempt
    is in the name: an artifact of the attempt before stays, and its name cannot be written twice."""
    cell = _cell_values(job)[0]
    name = "-".join((RESULTS_ARTIFACT, key, job.key, *((f"${{{{ matrix.{cell} }}}}",) if cell else ()),
                     "${{ github.run_attempt }}"))
    archive = f"{reports}/{runreport.HANDINS_ARCHIVE}"
    return [
        workflowgen.Step(note=textwrap.fill(RESULTS_NOTE, width=95), verbatim={
            "name": "Pack the test results", "if": "always()", "continue-on-error": True, "shell": "bash",
            "env": {"RESULTS": f"{reports}/{runreport.HANDINS}", "ARCHIVE": archive}, "run": PACK_RESULTS_SCRIPT}),
        workflowgen.Step(verbatim={
            "name": "Hand the test results to the report", "if": "always()", "continue-on-error": True,
            "uses": workflowgen.UPLOAD_ACTION,
            "with": {"name": name, "path": archive, "if-no-files-found": "warn", "compression-level": 0,
                     "retention-days": workflowgen.HANDOFF_RETENTION_DAYS}})]


def _download_step(key: str, reports: str) -> workflowgen.Step:
    return workflowgen.Step(verbatim={
        "name": "Fetch the test results of every job", "continue-on-error": True,
        "uses": workflowgen.DOWNLOAD_ACTION,
        "with": {"pattern": f"{RESULTS_ARTIFACT}-{key}-*", "path": f"{reports}/{runreport.JOBS}"}})


def _handing_on(job: workflowschema.Job) -> tuple[dict[str, object], dict[str, object]]:
    """The `env:` and `outputs:` of a job that hands its results on: who it is and which attempt this is. A cell sets
    the output of its own name alone, since a matrix job's cells share one set of outputs."""
    key, values = _cell_values(job)
    env: dict[str, object] = {
        runreport.JOB_ENV: f"{job.key} (${{{{ matrix.{key} }}}})" if key else job.key,
        runreport.ATTEMPT_ENV: f"${{{{ {_ATTEMPT} }}}}"}
    outputs: dict[str, object] = (
        {_output(value): f"${{{{ matrix.{key} == '{value}' && {_ATTEMPT} || '' }}}}" for value in values}
        if key else {"attempt": f"${{{{ {_ATTEMPT} }}}}"})
    return env, outputs


def _derive(manifest: Manifest, data: Mapping[str, object], cadences: tuple[str, ...]) -> Derivation:
    """One derived workflow: a job per cadence value, all of them in the one file those values go to. Only a
    cron string shares a file with others, so only `ci-scheduled.yml` has more than one job (si#860).

    Each job is selected and checked on its own: two crons fire apart, so a producer in one job is as absent
    from the other's run as a nightly producer is from the push run (Review Focus 4)."""
    path = _path_of(cadences[0])
    artifacts = artifactsection.declared(data)
    selections = [select(manifest, artifacts=artifacts, data=data, cadence=cadence) for cadence in cadences]
    runner, labels = runner_of(data)
    kernel, _ = _kernel_steps(manifest, data, runner)
    scheduled = path == SCHEDULED_PATH
    jobs: list[workflowschema.Job] = []
    matrices = chains(manifest)
    selections = _with_its_report(manifest, data, selections, [
        member for run in matrices if run.matrix.cadence in cadences for member in run.members])
    held: list[ChainRun] = []
    opening: list[workflowschema.Job] = []
    for at, (cadence, selection) in enumerate(zip(cadences, selections), 1):
        condition = _SCHEDULE_GATE.format(cron=cadence) if scheduled else ""
        cells = _cells(selection)
        for cell in cells:
            _refuse_publishing_in_cells(cell, _cell_variant(cell))
        _refuse_cell_producers(cells, selection, artifacts)
        mine = [run for run in matrices if run.matrix.cadence == cadence]
        # si#860: a run whose every leaf runs in platform cells (cleon's dispatched matrix) is the cell jobs
        # alone, and since si#993 an aggregate's matrix job counts as such a cell; with neither, `_job` refuses the
        # empty run as before.
        openers = _openers(selection)
        opening += [_opening_job(manifest, data, leaf, condition=condition) for leaf in openers]
        if _runs(selection) or not (cells or mine or openers):
            jobs.append(_job(manifest, data, f"{JOB}-{at}" if scheduled else JOB, selection, runner, labels, kernel,
                             path, condition=condition))
        jobs += [_cell_job(manifest, data, leaf, condition=condition) for leaf in cells]
        jobs += [_chain_job(manifest, data, run, condition=condition) for run in mine]
        held += mine
    if path == PATH:
        # si#1058: `ci: trigger: push` runs ci.yml once per push to any branch and on no pull request event.
        starts = ("push", "dispatch") if manifest.trigger == TRIGGER_PUSH else ("pull_request", "push_main", "dispatch")
        events = [workflowschema.Trigger(event=event) for event in starts]
    else:
        crons = [NIGHTLY_CRON] if cadences == ("nightly",) else [] if cadences == ("manual",) else list(cadences)
        events = [*(workflowschema.Trigger(event="schedule", cron=cron) for cron in crons),
                  workflowschema.Trigger(event="dispatch")]
    reported, units = _one_report(manifest, data, jobs, selections, held, path)
    if path == PATH and manifest.take_over:
        reported = _taking_over(manifest, data, reported, selections[0], held)
    model = workflowschema.Workflow(path=path, title=_key_of(path), job=(*reported, *opening), trigger=tuple(events))
    return Derivation(model, _merged(selections), chains=tuple(held), units=units)


def _merged(selections: Sequence[Selection]) -> Selection:
    """One file's selection: every job's leaves once, and what none of its jobs runs."""
    if len(selections) == 1:
        return selections[0]
    leaves = {leaf.words: leaf for selection in selections for leaf in selection.leaves}
    return Selection(tuple(leaves.values()), tuple(s for s in selections[0].skipped if s.words not in leaves))


def _job(manifest: Manifest, data: Mapping[str, object], key: str, selection: Selection, runner: runners.Runner,
         labels: tuple[str, ...], kernel: Mapping[str, object], path: str, *, condition: str = "",
         own_machine: bool = False) -> workflowschema.Job:
    """One derived job over `selection`'s leaves: the preparation, the leaves in order, the `after_all` leaves, the report upload and the cleanup (see `derive`).

    `own_machine` (si#1049): the job runs on a machine its gate names rather than the product's, so the product
    runner's `python:`, which describes that machine, is not its pin (si#997's rule for a release on its own)."""
    runs = _runs(selection)
    first = _firsts(selection)
    last = _lasts(selection)
    if not runs:
        raise ValueError(_nothing_to_run(manifest, selection, path))
    _refuse_producers_moved_last(runs, last)
    _refuse_consumers_moved_first(first, selection)
    kind = workflowschema.RUNNER_KINDS[runner.kind]
    steps = [workflowschema.Step(kernel_step=name)
             for name in (SOURCES, DOCKER_PREFLIGHT, DISK_PREFLIGHT, *_install_steps(kernel)) if name in kernel]
    steps += ([workflowschema.Step(kernel_step=EMULATION)]
              if _emulates((*first, *runs, *last)) and kind.can_emulate else [])
    # si#1113: the `before_all` leaves first, each tolerated; one that is `after_all` too is in `last` again.
    steps += [dataclasses.replace(_leaf_step(leaf, f"derived workflow '{path}'",
                                             timeout_minutes=leaf.spec.ci.timeout_minutes), tolerated=True)
              for leaf in first]
    # si#860 decision 4: in a job other leaves share, the limit is the leaf's own step's.
    # si#1017: a `token: github` leaf's token and its `env: pass:` secrets, in its own step only (`_leaf_step`).
    steps += [_leaf_step(leaf, f"derived workflow '{path}'", timeout_minutes=leaf.spec.ci.timeout_minutes)
              for leaf in (*runs, *last)]
    if any(leaf.spec.command == workflowgen.REPORT_COMMAND for leaf in last):
        _reports(data)  # refused here, at the decision, rather than when the step is written
        steps.append(workflowschema.Step(kernel_step=REPORT_UPLOAD))
    if DISK_CLEANUP in kernel:
        steps.append(workflowschema.Step(kernel_step=DISK_CLEANUP))
    # si#1112: the token scopes the catalogue gives the job's commands (`artifactschema.PERMISSIONS`, si#916), on this
    # job alone - `test:failures`' `checks: write` reaches no other job of the file.
    held: dict[str, str] = {}
    for leaf in (*first, *runs, *last):
        for scope, access in scopes_of(leaf.spec).items():
            held[scope] = "write" if "write" in (access, held.get(scope)) else access
    needs = tuple(workflowschema.Permission(scope=scope, access=access) for scope, access in held.items())
    return workflowschema.Job(key=key, step=tuple(steps), condition=condition, permission=needs,
                              runner=workflowschema.Runner(kind=kind, labels=labels,
                                                           python="" if own_machine else python_of(data)))


def scopes_of(spec: Task) -> Mapping[str, str]:
    """The token scopes a derived job gives `spec`: what the catalogue gives its command (`artifactschema.PERMISSIONS`),
    what the task says its token reads (`token_reads:`, si#1451), and `packages: read` for a `build:site` that holds the run's token - derived where the site includes an artifact
    from GitHub Packages (si#1298, `load._reads_its_includes`), which is what the token is for."""
    said = dict.fromkeys((*spec.token_reads, *(("packages",) if spec.command == SITE and spec.token == "github" else ())), "read")
    return {**said, **artifactschema.PERMISSIONS.get(spec.command, {})}


def read_scopes(specs: Iterable[Task]) -> tuple[workflowschema.Permission, ...]:
    """si#1301: the scopes a matrix job or a release host job gets for the commands it runs: the union of
    `scopes_of` each, and of that only the reads, since such a job publishes
    nothing. A command that needs a write (`test:failures`' `checks: write`, a release command's) gets none here."""
    scopes = {scope: access for spec in specs for scope, access in scopes_of(spec).items()
              if access == "read"}
    return tuple(workflowschema.Permission(scope=scope, access=access) for scope, access in scopes.items())


def unbound_required(leaf: Leaf, bound: Collection[str]) -> list[str]:
    """The parameters `leaf`'s command cannot run without (see `_refuse_unbound_required`) that `bound` does not
    name, in the command's order. Shared with `releasepipeline`, whose `artifacts` job binds a different set (si#789)."""
    command = leaf.spec.command
    # `class_ref(command)`, not `leaf.spec.impl`: a catalogue coordinate always maps to its generated class.
    if ":" in command:
        required = command_class(class_ref(command), command, where=leaf.words).REQUIRED
    else:
        required = tuple(param.name for param in signatures.bindable(body_of(leaf.spec, where=leaf.words))
                         if param.required)
    return [param for param in required if param not in bound]


def _refuse_unbound_required(leaf: Leaf, *, gate: str = "") -> None:
    """si#887: a leaf whose task cannot run without a parameter (`REQUIRED`, the model's `CommandParam.required`)
    that neither its `with:` nor its `ci: { params: }` binds is refused here, at generation: its derived step
    would hand it nothing and be red in every run, and the first anyone would hear of it is a red runner. A
    port's binding (`produces:`/`consumes:`) is in `with:` by now, so it counts. Only a leaf that becomes a step
    reaches this, so one skipped or left out is not asked.

    A catalogue coordinate is resolved to its generated class in the kernel: the model is where `required` is
    said, because a body's signature cannot say it (a parameter may have an empty default the body
    refuses). A product command has no model, so its body's signature says it (si#903): a bindable parameter
    without a default is one the CLI reads as a positional, and the derived step passes none. That imports the
    product's body at generation, the import `workflowgen._parameters` and `releasepipeline` already make: a
    body the generator cannot import is one the step could not run either.

    `gate` is the words of the gate aggregate `leaf` is a member of, "" for a main or cadence leaf: a member's
    `ci: { skip: }` is refused (`_refuse_member`), so the way out offered there is leaving the gate."""
    missing = unbound_required(leaf, {*leaf.spec.with_, *leaf.spec.ci.params})
    if missing:
        names = ", ".join(f"`{param}`" for param in missing)
        out = (f"take it out of `{gate}`: a gate member cannot declare `ci: skip:`" if gate else
               "leave the leaf out of the CI with `ci: { skip: <why> }`")
        raise ValueError(
            f"derived CI: '{leaf.words}' runs `{leaf.spec.command}`, which cannot run without {names}, and neither the "
            f"command's `with:` nor `ci: {{ params: }}` binds it - its step would be red in every run. Bind it for "
            f"the derived run with `ci: {{ params: {{ {missing[0]}: ... }} }}`, or {out}")


_GITHUB_TOKEN = "GITHUB_TOKEN"
_SECRET = "${{{{ secrets.{name} }}}}"


def passed_secrets(leaf: Task, words: str, where: str) -> dict[str, str]:
    """si#836: the `env:` a leaf's `env: pass:` names get - each from the secret of the same name. Since si#1017
    (decision F4) in every derived file, release.yml, ci.yml, a gate's file and a cadence file alike.

    A name the kernel already fills for this leaf keeps that mechanism and is left out here: GITHUB_TOKEN
    for a `token: github` leaf (the run's own token, si#490 decision 4) and GH_APP_TOKEN for a `token: app`
    leaf (the token the derived step mints, si#534). Any other `GITHUB_*` name is refused, a DIAGNOSIS: GitHub
    refuses a secret by that name, so the check would be red on every run with nothing that could be set, and
    GITHUB_TOKEN itself reaches only a leaf that declares `token: github`."""
    filled = {"github": {_GITHUB_TOKEN}, "app": {workflowgen.APP_TOKEN_ENV}}.get(str(leaf.token), set())
    out: dict[str, str] = {}
    for name in leaf.env_pass:
        if name in filled:
            continue
        if name.upper().startswith("GITHUB_"):
            raise ValueError(
                f"{where}: '{words}' passes {name} in `env: pass:`, or fetches an entry "
                f"whose `token_from:` names it, and a derived workflow fills such a name "
                f"from the Actions secret of the same name - but GitHub refuses a secret named GITHUB_*, so "
                f"there is nothing to set. The run's own GITHUB_TOKEN reaches a leaf whose command declares "
                f"`token: github`; take {name} out of `env: pass:`, or declare `token: github` for that")
        out[name] = _SECRET.format(name=name)
    return out


def leaf_env(leaf: Task, words: str, where: str) -> tuple[workflowschema.RunnerEnv, ...]:
    """A leaf's own step's `env:`, and no other step's: the run's GITHUB_TOKEN for a `token: github` leaf (si#490
    decision 4), then its `env: pass:` secrets (`passed_secrets`). The same in release.yml and, since si#1017, in
    ci.yml, a gate's file and a cadence file."""
    token = ((workflowschema.RunnerEnv(env_name=_GITHUB_TOKEN, env_value=_SECRET.format(name=_GITHUB_TOKEN)),)
             if leaf.token == "github" else ())
    # si#1126: a derived job runs its leaves one by one, so a leaf that plans runs its command alone there.
    planned = ((workflowschema.RunnerEnv(env_name=PLANNED, env_value=words),) if leaf.depends_on else ())
    # si#1112: `test:failures` writes its check runs on the commit it is handed, the pull request's head.
    from simplon.tasks import junitsummary  # lazy, as in `_evidence`: it imports the GitHub client
    checked = ((workflowschema.RunnerEnv(env_name=junitsummary.CHECK_SHA_ENV,
                                         env_value=junitsummary.CHECK_SHA_EXPRESSION),)
               if leaf.command == FAILURES_COMMAND else ())
    return token + planned + checked + tuple(workflowschema.RunnerEnv(env_name=name, env_value=value)
                         for name, value in passed_secrets(leaf, words, where).items())


def _params_of(leaf: Leaf) -> tuple[workflowschema.StepParam, ...]:
    """A leaf's `ci: params:` as the model's step holds them (si#863): a literal as its text, a `{ env: NAME }` as
    the variable's name, in the order written. Every derived step of a leaf is built through here, the main job's
    and a cell's alike, so the leaf's required parameters are asked for here (si#887)."""
    _refuse_unbound_required(leaf)
    return tuple(workflowschema.StepParam(param_name=key, param_env=value.name)
                 if isinstance(value, EnvValue) else
                 workflowschema.StepParam(param_name=key, param_value=value)
                 for key, value in leaf.spec.ci.params.items())


def _leaf_step(leaf: Leaf, where: str, *, timeout_minutes: int | None = None) -> workflowschema.Step:
    """A leaf's derived step, the one shape every job builds it in: its `ci: params:` (`_params_of`), its token and
    `env: pass:` secrets (`leaf_env`, si#1017) and, since si#1018, its `ci: env:` literals, in the order written,
    as the step's own `env:`. `where` names the file or job a refused `env: pass:` name is reported in."""
    return workflowschema.Step(task=leaf.spec, timeout_minutes=timeout_minutes, params=_params_of(leaf),
                               advisory=leaf.spec.advisory, env=(*leaf_env(leaf.spec, leaf.words, where),
                                    *(workflowschema.RunnerEnv(env_name=name, env_value=value)
                                      for name, value in leaf.spec.ci.env.items())))


def _emulates(leaves: Sequence[Leaf]) -> tuple[str, ...]:
    """Every platform the leaves name in `ci: emulates:`, once each, in first-written order (si#860): one
    registration serves the whole job, as binfmt is the machine's and not a step's."""
    return tuple(dict.fromkeys(platform for leaf in leaves for platform in leaf.spec.ci.emulates))


#: si#860: what a job says when a leaf of it names `ci: emulates:` and the job's machine cannot register any
#: (`can_emulate = false`, spec 5.4: `self-hosted-container`, an LXC runner, #722). The way out is the machine's,
#: registered once by hand (si#358), so the note names it rather than a step that cannot work there.
EMULATION_GAP = ("si#860: {leaves} {verb} `ci: emulates:` ({platforms}), and this job's runner kind `{kind}` "
                 "cannot register emulation, so no step does it here and a leaf running a foreign binary "
                 "fails with `Exec format error` unless the emulator is registered once on the machine, by "
                 "hand and as root, with `runner:arm64` (si#358, #722).")

EMULATION_NOTE = ("si#860: the leaves' `ci: emulates:`, registered once for the job before any leaf runs; every "
                  "later leaf waits for its success. The image is the kernel's binfmt pin, as the release uses.")


#: si#860: the step a platform cell runs before anything else, and its script. In bash on every cell, Windows
#: included (Git Bash on windows-2025 prints `x86_64`), so one script and one expected value serve every cell.
ARCH_CHECK = "arch-check"
ARCH_CHECK_NAME = "Check the cell runs on the architecture it names"
ARCH_CHECK_SCRIPT = workflowgen.ARCH_CHECK_SCRIPT
ARCH_CHECK_NOTE = """si#860: a cell that silently runs on another architecture than it names (a runner label
GitHub re-pointed, an emulated interpreter) is green and has verified the wrong machine, so the job
checks what `uname -m` prints against the cell's expected value before anything else runs."""


#: si#1130: the registry a derived job logs in to, and only for the images the manifest pins there. GitHub's own,
#: because the token handed over is the run's GITHUB_TOKEN (`githubpackages.is_github_packages`'s reason).
REGISTRY_HOST = "ghcr.io"
REGISTRY_LOGIN_NAME = "Log in to ghcr.io with the run's token for the images the manifest pins there"
#: No docker client: on a self-hosted runner the kernel provisions docker (DELIVERY_DOCKER_BOOTSTRAP) and none may
#: be on PATH yet. So the step writes what docker reads itself, and asks ghcr.io for each pinned image's manifest
#: with the run's token - the smallest real read - so a refusal is red here, naming the image and the way out,
#: rather than a bare `unauthorized` in whichever step pulls first. The token reaches curl over stdin
#: (`--config -`), never argv. A curl that fails is red with curl's own words.
#:
#: THE TOKEN IS HANDED TO DOCKER BY A CREDENTIAL HELPER (review round 3): `docker-credential-simplon-ghcr`, a script
#: of mode 0700 in its own directory under RUNNER_TEMP, put on PATH through GITHUB_PATH, that answers `get` with the
#: run's actor and token and refuses `store` and `erase`. The job's config names it in `credHelpers["ghcr.io"]`.
#: si#1135 (round-3 review, item 1): it answers `get` only for ghcr.io - `ghcr.io` or `https://ghcr.io[/...]`, case
#: blind - and for any other server says what docker's own helpers say for a server they hold nothing for,
#: `credentials not found in native keychain` on stdout with rc 1, so the token is handed to no other host even by
#: a caller that asks this helper for one.
#: The token lives in that script and nowhere else: config.json carries no ghcr.io auth.
#:
#: THE JOB'S CONFIG STARTS FROM THE RUNNER'S (review F3): its `config.json` is copied, its `contexts` and `buildx`
#: are linked, so its other logins, its `credsStore`, proxies, current context and builders stay what they were.
#: Measured 2026-12-12 with docker 29.10.2 and a pull of the private firn: an inline ghcr.io auth beside a
#: `credsStore` whose helper holds nothing for ghcr.io is never read (`unauthorized`, the store asked `get`), which
#: is why the run's token is not inline; with `credHelpers["ghcr.io"]` naming this helper beside that same
#: `credsStore`, `docker manifest inspect` and `docker pull` of the firn succeed, the helper asked `get ghcr.io`,
#: and a pull from Docker Hub still asks the store (`get https://index.docker.io/v1/`). A helper that is not on
#: PATH fails `docker pull` loudly (`executable file not found`), and `docker manifest inspect` falls back to an
#: anonymous read. A runner `config.json` that does not parse is what docker itself only warns about, `Error
#: parsing config file`, and then reads as empty: so this step does the same, with a `::warning::` naming the file,
#: and starts from an empty config. Without python3 the config names the helper alone, and a warning says so.
#:
#: THE KERNEL'S CONTAINER GETS A CONFIG OF ITS OWN (si#1135, Marco's option A): `docker-config-container` under
#: RUNNER_TEMP, a 0700 directory with one 0600 `config.json` that holds the run's token for ghcr.io as an inline
#: `auths` entry and nothing else - no credsStore beside it, so docker reads the entry, and no helper, so nothing
#: depends on the image's PATH. DELIVERY_REGISTRY_CONFIG names it, and the launcher's container route mounts that
#: directory, and only it, at the container's ~/.docker; the job's own config above is a copy of the runner user's
#: and never crosses. The token reaches base64 over a pipe from bash's builtin printf, never an argv.
#:
#: The image's host is taken off by position, whatever its case (`registry_pins` matches it case-blind), and a
#: `<tag>@<digest>` pin (`firnrelease`'s form) is asked by its digest under the repository without the tag.
REGISTRY_LOGIN_SCRIPT = r"""set -euo pipefail
config="$RUNNER_TEMP/docker-config-ghcr"
helper="$RUNNER_TEMP/docker-credential-ghcr"
own="${DOCKER_CONFIG:-${HOME:-}/.docker}"
mkdir -p "$config" "$helper"
(umask 077 && cat > "$helper/docker-credential-simplon-ghcr" <<HELPER
#!/bin/sh
case "\$1" in
  get)
    server="\$(cat)"
    host="\$(printf '%s' "\$server" | tr 'A-Z' 'a-z' | sed -e 's#^[a-z]*://##' -e 's#/.*##')"
    if [ "\$host" != ghcr.io ]; then echo "credentials not found in native keychain"; exit 1; fi
    printf '%s\n' '{"ServerURL":"ghcr.io","Username":"$GITHUB_ACTOR","Secret":"$GITHUB_TOKEN"}' ;;
  list) printf '%s\n' '{"ghcr.io":"$GITHUB_ACTOR"}' ;;
  *) cat >/dev/null; echo "this job's ghcr.io login is the run's token and cannot be changed" >&2; exit 1 ;;
esac
HELPER
)
chmod 700 "$helper/docker-credential-simplon-ghcr"
echo "$helper" >> "$GITHUB_PATH"
export PATH="$helper:$PATH"
for kept in contexts buildx; do
  if [ -d "$own/$kept" ] && [ ! -e "$config/$kept" ]; then
    ln -s "$own/$kept" "$config/$kept"
  fi
done
if command -v python3 >/dev/null 2>&1; then
  (umask 077 && OWN="$own" python3 - > "$config/config.json.new" <<'PY'
import json, os, sys
own = os.environ["OWN"]
path = os.path.join(own, "config.json")
try:
    with open(path, encoding="utf-8") as kept:
        config = json.load(kept)
except FileNotFoundError:
    config = {}
except (OSError, ValueError) as error:
    config = None
    why = error
else:
    why = "it is not a JSON object"
if not isinstance(config, dict):
    print(f"::warning::the runner's docker config {path} could not be read ({why}), so this job's starts empty: "
          "docker itself reads such a file as empty. Fix or remove it on the runner", file=sys.stderr)
    config = {}
helpers = config.setdefault("credHelpers", {})
for server in [server for server in helpers if server.lower() == "ghcr.io"]:
    del helpers[server]
helpers["ghcr.io"] = "simplon-ghcr"
auths = config.get("auths") or {}
for server in [server for server in auths
               if server.lower().removeprefix("https://").removeprefix("http://").split("/")[0] == "ghcr.io"]:
    del auths[server]
plugins = os.path.join(own, "cli-plugins")
extra = config.setdefault("cliPluginsExtraDirs", [])
if os.path.isdir(plugins) and plugins not in extra:
    extra.append(plugins)
if not extra:
    del config["cliPluginsExtraDirs"]
json.dump(config, sys.stdout)
PY
  )
  mv "$config/config.json.new" "$config/config.json"
else
  echo "::warning::no python3 on this machine, so this job's docker config names only the ghcr.io login: the runner's own logins, credential helpers, proxies and current context in $own are not carried into it"
  plugins=""
  if [ -d "$own/cli-plugins" ]; then
    plugins=",\"cliPluginsExtraDirs\":[\"$own/cli-plugins\"]"
  fi
  (umask 077 && printf '{"credHelpers":{"ghcr.io":"simplon-ghcr"}%s}\n' "$plugins" > "$config/config.json")
fi
echo "DOCKER_CONFIG=$config" >> "$GITHUB_ENV"
container="$RUNNER_TEMP/docker-config-container"
(umask 077 && mkdir -p "$container" && printf '{"auths":{"ghcr.io":{"auth":"%s"}}}\n' \
  "$(printf '%s:%s' "$GITHUB_ACTOR" "$GITHUB_TOKEN" | base64 | tr -d '\n')" > "$container/config.json")
chmod 700 "$container"
echo "DELIVERY_REGISTRY_CONFIG=$container" >> "$GITHUB_ENV"
echo "ghcr.io login for $GITHUB_ACTOR through the credential helper in $helper, which the runner empties when the job ends"
if ! command -v curl >/dev/null 2>&1; then
  echo "::warning::no curl on this machine, so whether this run may read $IMAGES was NOT asked"
  exit 0
fi
refused=0
for image in $IMAGES; do
  name="${image#*/}"
  case "$name" in
    *@*) ref="${name#*@}"; name="${name%%@*}"; name="${name%:*}" ;;
    *:*) ref="${name##*:}"; name="${name%:*}" ;;
    *) ref=latest ;;
  esac
  token="$(printf 'user = "%s:%s"\n' "$GITHUB_ACTOR" "$GITHUB_TOKEN" \
    | curl -sS --max-time 30 --config - "https://ghcr.io/token?service=ghcr.io&scope=repository:$name:pull" \
    | sed -n 's/.*"token":"\([^"]*\)".*/\1/p')"
  code="$(printf 'header = "Authorization: Bearer %s"\n' "$token" \
    | curl -sS --max-time 30 --config - --head -o /dev/null -w '%{http_code}' \
      -H 'Accept: application/vnd.oci.image.index.v1+json, application/vnd.oci.image.manifest.v1+json, application/vnd.docker.distribution.manifest.list.v2+json, application/vnd.docker.distribution.manifest.v2+json' \
      "https://ghcr.io/v2/$name/manifests/$ref")"
  if [ "$code" = 200 ]; then
    echo "$image: this run may read it"
    continue
  fi
  echo "::error::ghcr.io answered $code to this run's read of $image, so no step of this job can pull it. Either that tag is not published, or the package does not let $GITHUB_REPOSITORY read it: open the package on GitHub, Package settings, Manage Actions access, and add $GITHUB_REPOSITORY with role Read. This job's token already has packages: read. In a pull request from a fork the change itself may be fine: such a run may be refused a private package, and a maintainer runs the change from a branch of $GITHUB_REPOSITORY."
  refused=1
done
exit "$refused"
"""
REGISTRY_LOGIN_NOTE = """si#1130: the manifest pins images on ghcr.io, and a private one pulls only with a login: anonymously
ghcr.io answers `unauthorized`. So the job logs in with the run's own token (`packages: read`) before
anything pulls, and asks ghcr.io for each image named below: those its own commands run, or every pinned one where a
command of it does not say which it runs (si#1447). So a package that does not grant this repository
Read is red here, named, with the way out. The token is handed to docker by a credential helper, a script
of mode 0700 under RUNNER_TEMP on the job's PATH, named in a docker config under RUNNER_TEMP that
DOCKER_CONFIG points at for the job's later steps only; the runner empties RUNNER_TEMP for every job,
and a login left in the runner's own config outlives its token and breaks every later public pull (si#443).
A second config under RUNNER_TEMP, holding that token for ghcr.io alone, is named in DELIVERY_REGISTRY_CONFIG
for the launcher's container route, which mounts it as the kernel container's ~/.docker (si#1135).
That script and that config WIDEN THE TOKEN'S REACH: every later step of this job can read it, where a `run:` step
otherwise sees GITHUB_TOKEN only when its `env:` hands it in (si#622). The token is this job's, with
the scopes its permissions grant and nothing more."""
#: si#1135 (Marco, option D): release.yml's and pages.yml's form of the login. Those jobs hold write scopes
#: (`contents: write` for a release, more in a pin PR's), and si#622 keeps every job's token off the disk: no
#: generated checkout persists it. So in those jobs the step does not leave a login behind. It writes the run's
#: token into a docker config of its own under RUNNER_TEMP (a 0700 directory from `mktemp -d`, one 0600
#: `config.json` with an inline ghcr.io `auths` entry, beside the runner config's `currentContext` and `proxies`
#: and its linked `contexts`, so the pull reaches the daemon the job's steps reach), pulls exactly the pins the
#: job's leaves name, and deletes that directory on every way out of the step (`trap ... EXIT`). Nothing goes to
#: GITHUB_PATH, GITHUB_ENV or DOCKER_CONFIG: no later step, product build code included, can read the token, and
#: a later step finds each image already on the daemon (a pinned tag or digest is not pulled again). The render
#: puts the job's docker preflight ahead of every model step, so docker is on PATH by then. A pull that fails is
#: red, naming the image and the way out; the token reaches base64 over a pipe from bash's builtin printf.
REGISTRY_PULL_NAME = "Pull the images this job runs from ghcr.io with the run's token, and keep no login"
REGISTRY_PULL_SCRIPT = r"""set -euo pipefail
if [ -z "${IMAGES//[[:space:]]/}" ]; then
  echo "::error::the step \"@NAME@\" was handed no image to pull: the kernel renders it only for a job whose leaves name an image the manifest pins on ghcr.io, so this is a defect of the generated workflow - regenerate it, and report it if it stays"
  exit 1
fi
own="${DOCKER_CONFIG:-${HOME:-}/.docker}"
config="$(mktemp -d "$RUNNER_TEMP/docker-pull-ghcr.XXXXXX")"
trap 'rm -rf "$config"' EXIT
chmod 700 "$config"
if [ -d "$own/contexts" ]; then
  ln -s "$own/contexts" "$config/contexts"
fi
auth="$(printf '%s:%s' "$GITHUB_ACTOR" "$GITHUB_TOKEN" | base64 | tr -d '
')"
if command -v python3 >/dev/null 2>&1; then
  (umask 077 && OWN="$own" AUTH="$auth" python3 - > "$config/config.json" <<'PY'
import json, os, sys
try:
    with open(os.path.join(os.environ["OWN"], "config.json"), encoding="utf-8") as kept:
        runner = json.load(kept)
except (OSError, ValueError):
    runner = {}
config = {key: runner[key] for key in ("currentContext", "proxies") if isinstance(runner, dict) and key in runner}
config["auths"] = {"ghcr.io": {"auth": os.environ["AUTH"]}}
json.dump(config, sys.stdout)
PY
  )
else
  (umask 077 && printf '{"auths":{"ghcr.io":{"auth":"%s"}}}
' "$auth" > "$config/config.json")
fi
unset auth
if ! command -v docker >/dev/null 2>&1; then
  echo "::error::no docker client on PATH, so this job cannot pull $IMAGES, which its steps run. Place the docker preflight for this machine (runner:docker-preflight) or run the job where docker is installed"
  exit 1
fi
refused=0
for image in $IMAGES; do
  if DOCKER_CONFIG="$config" docker pull --quiet "$image"; then
    echo "$image: pulled with this run's token"
    continue
  fi
  echo "::error::this run could not pull $image with its token (docker's words are above). Either that tag is not published, or the package does not let $GITHUB_REPOSITORY read it: open the package on GitHub, Package settings, Manage Actions access, and add $GITHUB_REPOSITORY with role Read. This job's token already has packages: read. In a pull request from a fork the change itself may be fine: such a run may be refused a private package, and a maintainer runs the change from a branch of $GITHUB_REPOSITORY."
  refused=1
done
echo "the login is gone with $config: no later step of this job holds the run's token"
exit "$refused"
"""
#: The step names itself in its own refusal, from the one constant.
REGISTRY_PULL_SCRIPT = REGISTRY_PULL_SCRIPT.replace("@NAME@", REGISTRY_PULL_NAME)
REGISTRY_PULL_NOTE = """si#1135 (Marco, option D): this job's leaves run images the manifest pins on ghcr.io, and a private
one pulls only with a login. This job's token has write scopes, and no step here holds it otherwise (si#622:
no generated checkout persists it), so the step logs in, pulls exactly those images and deletes the login
before it ends: a docker config of its own under RUNNER_TEMP, removed on every way out of the step, and
nothing exported to a later step. The later steps find the images on the daemon. A pull that fails is red
here, named, with the way out. The token is this job's, with the scopes its permissions grant."""
#: si#1334: the pull step's form for the image every launcher start of a product with a firn model runs. It stands
#: before the first start, the docker preflight's included, so no preflight can have brought docker by then and the
#: way out is another one. One step per job: the images the job's leaves run are pulled by it too.
_PREFLIGHT_WAY_OUT = ("Place the docker preflight for this machine (runner:docker-preflight) or run the job where "
                      "docker is installed")
_START_WAY_OUT = ("Every start of the launcher runs a container to read this product's model, so the launcher cannot "
                  "provide docker here: install docker on this runner, or run the job where it is installed")
assert _PREFLIGHT_WAY_OUT in REGISTRY_PULL_SCRIPT
START_PULL_SCRIPT = REGISTRY_PULL_SCRIPT.replace(_PREFLIGHT_WAY_OUT, _START_WAY_OUT)
START_PULL_NOTE = """si#1334: this product's pipeline is a firn model, so every start of the launcher runs the firn image, and a
private image pulls only with a login. So this stands before the job's first start: it logs in with the run's own
token, pulls that image and any the job's leaves run from ghcr.io, and deletes the login before it ends (si#1135):
a docker config of its own under RUNNER_TEMP, removed on every way out of the step, and nothing exported to a later
step. The later steps find the images on the daemon. A pull that fails is red here, named, with the way out."""
START_LOGIN_NOTE = """si#1334: this product's pipeline is a firn model, so every start of the launcher runs the firn image. It is
asked for with the others here, before the job's first start."""
#: The model parameter of a registry step that names one image it asks for.
IMAGE_PARAM = "image"
#: si#1130: why a derived workflow's token reads packages, which its file says (`_permissions_note`).
PACKAGES_READ = ("the registry login step reads the images the manifest pins on ghcr.io with the run's token "
                 "(si#1130)")
PACKAGES_READ_TO_START = ("the registry step reads the firn image every start of the launcher runs, and the images "
                          "the manifest pins on ghcr.io, with the run's token (si#1130, si#1334)")


def registry_pins(manifest: Manifest) -> tuple[str, ...]:
    """The images the manifest's commands pin on `REGISTRY_HOST` in `with: image:`, sorted, each once (si#1130).

    THE MANIFEST'S PINS AND NOT A JOB'S LEAVES. A job pulls more than its leaves name: simplon's test suite pulls
    the firn images its e2e tests name (v0.2.0, v0.21.0, v0.23.0 in run 48960642782) and no leaf of it names one.
    The pins say which registry the product's toolchains live on; a product that pins none there gets no login
    and no `packages:` scope. Since si#1153 a job whose pins are all images it builds itself logs in to nothing
    (`job_pins`): an unpinned private image such a job pulls would go red as `unauthorized` again. No product does
    that today (measured over the ten reachable manifests, 2026-12-13); the first that does reopens si#1153's
    pins-only rule."""
    found = {image for members in manifest.tasks.values() for spec in members.values()
             if isinstance(spec, Task) and isinstance(image := spec.with_.get("image"), str)
             and on_registry_host(image)}
    return tuple(sorted(found))


def _host_folded(image: str) -> str:
    """`image` with its host lowercased, the one part of a reference `registry_pins` matches case-blind."""
    host, _, rest = image.partition("/")
    return f"{host.lower()}/{rest}"


def _image_reference(document: Mapping[str, object], name: str, tag: str = "") -> str:
    """`<registry>/<repository>:<tag>` of the `artifacts:` entry `name`, `tag` else the entry's own `tag:` - the
    joining `image.reference` builds under - or "" when the manifest does not say it: no such entry, no registry
    or repository, or no constant tag (the build then derives VERSION at run time, si#1153)."""
    registry, repository, own = artifactsection.image_coordinates(document, name)
    tag = tag or own
    if not (registry and repository and tag):
        return ""
    return githubpackages.reference(registry, repository, tag)


def _specs_of(manifest: Manifest, job: workflowschema.Job, prepared: Collection[str] = ()) -> list[object]:
    """What `job` runs: its steps' commands, and the plan leaves of the `ci: prepare:` commands its install steps run,
    of `prepared`, and of a step whose command is an aggregate."""
    installs = dict(zip(_installs(len(manifest.prepare)), manifest.prepare))
    prepared = {*prepared, *(installs[step.kernel_step] for step in job.step if step.kernel_step in installs),
                *(step.command_words for step in job.step
                  if step.task is not None and not isinstance(step.task, Task) and step.command_words)}
    return [*(step.task for step in job.step if step.task is not None),
            *(node.spec for group, members in manifest.tasks.items() for name in members
              if _words(group, name) in prepared for node in manifest.plan_tree_for(name, group=group).leaves())]


def job_pins(manifest: Manifest, data: Mapping[str, object], job: workflowschema.Job,
             prepared: Collection[str] = (), *, named: bool = False) -> tuple[str, ...]:
    """`registry_pins` less the images a leaf of `job` builds itself (si#1153): what the job pulls and does not
    make, so ghcr.io is asked only for what some earlier job or release published.

    The job builds what its leaves and the leaves of the `ci: prepare:` commands its install steps run (firn's
    `build toolchain`) build. Such a leaf builds an image when it binds an `image` output port (`build:image`) to
    an artifact whose reference the manifest spells out: `with: tag:` else the entry's `tag:`. A build whose tag is
    derived at run time (VERSION) names no reference here, so a pin of that repository is still asked for, as is a
    pin in a job that pulls the image without building it: 404 there is a real missing image.

    si#1135: `prepared` are further command words whose plan leaves the job runs - a release job's `ci: prepare:`
    steps, which are not install steps - and a step whose command is an aggregate (pages.yml's `website: by:`)
    counts by its plan's leaves as well. `named` keeps only the pins one of those leaves names in `with: image:`:
    release.yml's and pages.yml's jobs run a release's or a site's leaves and not the test suite, so they ask for
    what they run (measured: biz-cockpit's release jobs would otherwise ask for its gate image, which only ci.yml
    builds and nobody publishes - 404, the release red; si#1135)."""
    specs = _specs_of(manifest, job, prepared)
    built = {_host_folded(reference) for spec in specs if isinstance(spec, Task)
             for port in spec.ports if port.direction == "output" and port.accepts == "image"
             for artifact in spec.produces.get(port.name, ())
             if (reference := _image_reference(
                 data, artifact, tag if isinstance(tag := spec.with_.get("tag"), str) else ""))}
    wanted = {_host_folded(image) for spec in specs if isinstance(spec, Task)
              and isinstance(image := spec.with_.get("image"), str)}
    return tuple(pin for pin in registry_pins(manifest)
                 if _host_folded(pin) not in built and (not named or _host_folded(pin) in wanted))


def _registry_pull_step(pins: Sequence[str]) -> workflowgen.Step:
    """The pull step (`REGISTRY_PULL_SCRIPT`) for `pins`, release.yml's and pages.yml's form of the login (si#1135)."""
    return workflowgen.Step(note=REGISTRY_PULL_NOTE, verbatim={
        "name": REGISTRY_PULL_NAME, "id": PREPARE["registry"], "timeout-minutes": 30, "shell": "bash",
        "env": {_GITHUB_TOKEN: _SECRET.format(name=_GITHUB_TOKEN), "IMAGES": " ".join(pins)},
        "run": REGISTRY_PULL_SCRIPT})


def start_pull_step(images: Sequence[str]) -> workflowgen.Step:
    """The pull step before a job's first launcher start (si#1334), for a product with a firn model."""
    pull = _registry_pull_step(images)
    return pull._replace(note=START_PULL_NOTE, verbatim={**(pull.verbatim or {}), "run": START_PULL_SCRIPT})


def on_registry_host(image: str) -> bool:
    """Whether `image` lives on `REGISTRY_HOST`, the one registry the run's token is for."""
    return image.split("/")[0].lower() == REGISTRY_HOST


def _registry_login_step(pins: Sequence[str], *, start: bool = False) -> workflowgen.Step:
    """The login step (`REGISTRY_LOGIN_SCRIPT`) for `pins`, a preparation step every later leaf waits for. `start`:
    the image every launcher start runs is among them (si#1334), which the note then says."""
    return workflowgen.Step(note=f"{REGISTRY_LOGIN_NOTE}\n{START_LOGIN_NOTE}" if start else REGISTRY_LOGIN_NOTE,
                            verbatim={
        "name": REGISTRY_LOGIN_NAME, "id": PREPARE["registry"], "timeout-minutes": 5, "shell": "bash",
        "env": {_GITHUB_TOKEN: _SECRET.format(name=_GITHUB_TOKEN), "IMAGES": " ".join(pins)},
        "run": REGISTRY_LOGIN_SCRIPT})


#: si#1447: the commands that run containers of the image `with: image:` names alone, and give them no docker of their own.
#: The type gate starts its container without docker's socket (`suiteimage.Box.docker`). `test:typecheck-python` without one runs the kernel's own image or none (si#323), and that one needs no login.
IN_ITS_IMAGE = frozenset({
    "toolchain:run", "build:model", "build:model-binary", "build:model-decorate", "build:model-projects", "build:m2-library",
    "build:editor-binary", "test:asciidoc", "test:manifest-model", "test:model", "test:model-format", "test:model-projects",
    "test:model-verify", "test:plantuml", "test:typecheck-python", "support:firn-fmt", "support:firn-regions-move", "support:model-migrate"})
#: And those that start no container with an image of the manifest: they read files, or the machine.
IN_NO_IMAGE = frozenset({
    "test:report", "test:failures", "test:kernel-pins", "test:release-notes", "test:stale-branch",
    "build:acceptance-page", "build:cli-reference", "support:install", "support:sources", "runner:docker-preflight",
    "runner:disk-preflight", "runner:disk-cleanup"})


def _names_its_images(spec: object) -> bool:
    """Whether the manifest says which images the command `spec` runs (si#1447). Not for a body of the product's own, a
    suite, and a command that reads a file of the product's naming images (a Dockerfile, a compose file)."""
    return isinstance(spec, Task) and spec.command in IN_ITS_IMAGE | IN_NO_IMAGE


def _login_pins(manifest: Manifest, data: Mapping[str, object], job: workflowschema.Job) -> tuple[str, ...]:
    """The images `job`'s registry login asks for (`_logged_in`): `job_pins`, and only the named ones on a platform
    cell (si#1257) - a runner kind that is one, or a `ci: platforms:` cell (si#1247) - and in a job of which every command
    says its images (si#1447)."""
    kind = next(name for name, known in workflowschema.RUNNER_KINDS.items() if known is job.runner.kind)
    platform = bool(runners.TABLE[kind].platform or (job.matrix is not None and job.matrix.platform))
    return job_pins(manifest, data, job, named=platform or job.key == REPORT_JOB
                    or all(_names_its_images(spec) for spec in _specs_of(manifest, job)))


def _is_handed_the_model(job: workflowschema.Job) -> bool:
    cells = (job.matrix.platform if job.matrix is not None else ()) or tuple(
        cell for cell, platform in workflowschema.PLATFORMS.items() if platform.label in job.runner.labels)
    return any(workflowschema.PLATFORMS[cell].label.startswith(workflowgen.WITHOUT_LINUX_CONTAINERS) for cell in cells)


def _registry_step(manifest: Manifest, data: Mapping[str, object], job: workflowschema.Job,
                   start_image: str) -> workflowschema.Step | None:
    """The step that gives `job` its images on `REGISTRY_HOST`, None where it needs none.

    si#1334: `start_image`, the image every launcher start of a product with a firn model runs, is one of them in
    every job. A job that needs only that one pulls it and keeps no login (`REGISTRY_PULL`), as a login is kept no
    longer than a job needs it (si#1135). It keeps one where it logs in already for the manifest's pins, or where
    its machine may have no docker client yet to pull with (a runner kind the kernel's docker bootstrap serves):
    the login step needs none.

    si#1458: a job on GitHub's macOS or Windows, a matrix with such a cell included, runs no firn and is handed the
    manifest (`workflowgen._model_jobs`), so it has the step for its pins alone, as on a YAML manifest."""
    pins = _login_pins(manifest, data, job)
    if not start_image or _is_handed_the_model(job):
        return workflowschema.Step(kernel_step=REGISTRY_LOGIN) if pins else None
    brings_docker = any(env.env_name == runners.BOOTSTRAP for env in job.runner.kind.env)
    return workflowschema.Step(kernel_step=REGISTRY_LOGIN if pins or brings_docker else REGISTRY_PULL, params=(
        workflowschema.StepParam(param_name=IMAGE_PARAM, param_value=start_image),))


def _probed(derivation: Derivation, manifest: Manifest) -> Derivation:
    """`derivation` with the docker probe only in the jobs whose own commands need docker (si#1437): it installs docker or
    turns red, and a job that needs none must meet neither."""
    jobs = tuple(job if workflowgen.needs_docker(manifest, _specs_of(manifest, job)) else dataclasses.replace(
        job, step=tuple(step for step in job.step if step.kernel_step != DOCKER_PREFLIGHT)) for job in derivation.model.job)
    return derivation._replace(model=dataclasses.replace(derivation.model, job=jobs))


def _logged_in(derivation: Derivation, manifest: Manifest, data: Mapping[str, object],
               start_image: str = "") -> Derivation:
    """`derivation` with the registry login first in every job that runs the product (si#1130) and pulls an image
    the manifest pins on `REGISTRY_HOST` that it does not build itself (`job_pins`, si#1153), and the workflow's
    token given `packages: read` beside the kernel's default `contents: read` where any job does; unchanged where
    none does. A gate's decide job, the merge job and the takeover job run no product command and
    are left as they are. A route job's container cell then points DOCKER_CONFIG at its empty directory (si#1018),
    since its host docker pulls only the public kernel image.

    si#1257: a job on a platform cell (si#1247) asks only for the pins its leaves name in `with: image:`
    (`_login_pins`, `job_pins(named=True)`, release.yml's and pages.yml's rule, si#1135). It runs no `ci: prepare:` command, so
    an image the preparation builds on the product's machine is built nowhere there: asked for, ghcr.io answered
    404 for firn's never-published toolchain image and every leaf of ci-test-native-macos.yml waited on that red
    step. Narrower than the product's machine, which asks for every pin since a test suite pulls images no leaf
    names (si#1130). No platform cell of a reachable manifest runs such a suite (measured over the ten, 2026-12-17:
    firn's two host aggregates name no image, asbundle's `ci: platforms:` cells pin nothing on ghcr.io); the first
    that pulls a private ghcr.io image none of its leaves names reopens this.

    si#1447: so does a job of which every command says its images: one image that cannot be read is red in the jobs that
    run it, and says nothing in the others. Where one command does not say (a suite, the product's own body), the job asks
    for every pin, as si#1130 has it.

    si#1334: with a `start_image` every such job has the step (`_registry_step`)."""
    steps = {job.key: None if job.gate is not None or job.merge is not None or job.take_over is not None
             else _registry_step(manifest, data, job, start_image) for job in derivation.model.job}
    jobs = tuple(job if (step := steps[job.key]) is None else
                 dataclasses.replace(job, step=(step, *job.step)) for job in derivation.model.job)
    if all(new is old for new, old in zip(jobs, derivation.model.job)):
        return derivation
    model = dataclasses.replace(derivation.model, job=jobs, permission=reading_packages(
        derivation.model.permission, PACKAGES_READ_TO_START if start_image else PACKAGES_READ))
    return derivation._replace(model=model)


def reading_packages(scopes: Sequence[workflowschema.Permission], reason: str = PACKAGES_READ
                     ) -> tuple[workflowschema.Permission, ...]:
    """`scopes` (the kernel's default `contents: read` where empty) with `packages: read` beside them, for a token a
    registry login step hands to docker (si#1130); a `packages:` scope that reads already is kept as it is."""
    scopes = tuple(scopes) or tuple(
        workflowschema.Permission(scope=scope, access=access)
        for scope, access in workflowgen._WORKFLOW_DEFAULT_PERMISSIONS.items())
    if any(scope.scope == "packages" and scope.access in ("read", "write") for scope in scopes):
        return scopes                           # review F6: a `packages: write` already there is kept, not downgraded
    return (*scopes, workflowschema.Permission(scope="packages", access="read", reason=reason))


def _cell_job(manifest: Manifest, data: Mapping[str, object], leaf: Leaf, *, condition: str) -> workflowschema.Job:
    """One leaf's matrix job (si#860): a cell per `ci: python:` version on `github-ubuntu` whatever the product's
    `runner:` is (decision 5), or a cell per `ci: platforms:` name on that cell's hosted machine. Every cell is a
    hosted machine, so it gets no disk preflight and no docker probe (the kind's `disk_persists` decides it, as
    for any job), `support sources` where the product declares `sources:` (si#873) and the commands
    `ci: prepare:` names (si#992), which a platform cell does not get (si#1247, `UNPREPARED_NOTE`). A platform cell
    checks its architecture first. No report: a cell's result is its job's colour.

    si#1018: a cell per `ci: routes:` name runs on the product's own machine instead, since the route is what the
    cell varies and the machine is the one every other leaf runs on; it is prepared as the main job is (`_job`), and
    `_to_job` sets each cell's DELIVERY_ROUTE."""
    if leaf.spec.ci.routes:
        return _route_job(manifest, data, leaf, condition=condition)
    hosted, labels = runner_of({})
    kernel, _ = _kernel_steps(manifest, data, hosted)
    platforms, python = leaf.spec.ci.platforms, leaf.spec.ci.python
    steps = [workflowschema.Step(kernel_step=ARCH_CHECK)] if platforms else []
    steps += [workflowschema.Step(kernel_step=name)
              for name in (SOURCES, *(() if platforms else _install_steps(kernel))) if name in kernel]
    # `emulates:` beside `platforms:` is refused at load, so this is a python cell on github-ubuntu, which can.
    steps += [workflowschema.Step(kernel_step=EMULATION)] if leaf.spec.ci.emulates else []
    steps.append(_leaf_step(leaf, f"derived job '{_cell_key(leaf)}'"))
    if platforms:
        labels = tuple(workflowschema.PLATFORMS[cell].label for cell in platforms)
    return workflowschema.Job(
        key=_cell_key(leaf), step=tuple(steps), permission=read_scopes((leaf.spec,)),
        condition=condition, matrix=workflowschema.Matrix(platform=platforms, python=python),
        # si#860 decision 4: a leaf's own job carries its limit as the job's, the same for every cell.
        timeout_minutes=leaf.spec.ci.timeout_minutes,
        # `github-ubuntu` for a platform job too: what the kind decides holds for every hosted cell - no disk
        # that persists (so no preflight or probe) and no runner env - while the labels are the cells' own.
        runner=workflowschema.Runner(kind=workflowschema.RUNNER_KINDS[hosted.kind], labels=labels))


def _chain_job(manifest: Manifest, data: Mapping[str, object], run: ChainRun, *,
               condition: str) -> workflowschema.Job:
    """An aggregate's matrix job (si#993): a cell per value of its axis, as a leaf's cell job has (`_cell_job`): a
    `platforms:` cell on that cell's hosted machine, a `python:` cell on GitHub-hosted Ubuntu with that interpreter.
    In each cell the aggregate's members run as steps in plan order, so a member sees what the members before it
    left in the cell's checkout. A platform cell checks its architecture first; then `support sources` where the
    product declares it, and the commands `ci: prepare:` names on a python cell only (si#1247, `UNPREPARED_NOTE`).
    Each member keeps its own `timeout_minutes:` as its step's, and the aggregate's is the job's. No report: a
    cell's result is its job's colour.

    si#1018: a `routes:` cell runs on the product's own machine and is prepared as a leaf's route cell is
    (`_route_job`). The aggregate's `ci: env:` is the job's env on every axis (F4)."""
    env = tuple(workflowschema.RunnerEnv(env_name=name, env_value=value) for name, value in run.matrix.env.items())
    members = [_leaf_step(member, f"derived job '{_chain_key(run)}'", timeout_minutes=member.spec.ci.timeout_minutes)
               for member in run.members]
    needs = read_scopes(member.spec for member in run.members)
    if run.matrix.routes:
        runner, labels = runner_of(data)
        kernel, _ = _kernel_steps(manifest, data, runner)
        routes = run.matrix.routes
        steps = _route_preparation(kernel, routes) + members
        if DISK_CLEANUP in kernel:
            steps.append(workflowschema.Step(kernel_step=DISK_CLEANUP))
        return workflowschema.Job(
            key=_chain_key(run), step=tuple(steps), condition=condition, matrix=workflowschema.Matrix(route=routes),
            timeout_minutes=run.matrix.timeout_minutes, env=env, permission=needs,
            runner=workflowschema.Runner(kind=workflowschema.RUNNER_KINDS[runner.kind], labels=labels,
                                         python=python_of(data)))
    hosted, labels = runner_of({})
    kernel, _ = _kernel_steps(manifest, data, hosted)
    platforms = run.matrix.platforms
    steps = [workflowschema.Step(kernel_step=ARCH_CHECK)] if platforms else []
    steps += [workflowschema.Step(kernel_step=name)
              for name in (SOURCES, *(() if platforms else _install_steps(kernel))) if name in kernel]
    steps += members
    if platforms:
        labels = tuple(workflowschema.PLATFORMS[cell].label for cell in platforms)
    return workflowschema.Job(
        key=_chain_key(run), step=tuple(steps), condition=condition,
        matrix=workflowschema.Matrix(platform=platforms, python=run.matrix.python),
        timeout_minutes=run.matrix.timeout_minutes, env=env, permission=needs,
        runner=workflowschema.Runner(kind=workflowschema.RUNNER_KINDS[hosted.kind], labels=labels))


def _chain_note(run: ChainRun) -> str:
    where = ("once on each platform cell its `ci: platforms:` names" if run.matrix.platforms else
             "once on each launcher route its `ci: routes:` names (si#1018), on the product's own machine with the "
             "cell's route as DELIVERY_ROUTE" if run.matrix.routes else
             "once per Python version its `ci: python:` names, on GitHub-hosted Ubuntu")
    check = ("the architecture check or " if run.matrix.platforms else
             "the container cell's anonymous pull or " if "container" in run.matrix.routes else "")
    return textwrap.fill(
        f"si#993: the members of `{run.words}` run here as the steps of one job, {where}, in plan order, so each "
        "member sees what the members before it left in that cell's checkout. Every member after the first runs "
        f"unless the run is cancelled or {check}a preparation step went red; a consumer also waits for its "
        "producer's success. A cell carries no report: its result is this job's colour, one per cell, and "
        "`fail-fast` is off, so one red cell cancels none of the others.", width=95)


#: si#1018: the step a route job runs first on its `container` cell, and only there. On that route the host's docker
#: CLI does one thing, `docker run` of the kernel image the product pins, and the launcher does not forward
#: DOCKER_CONFIG into the kernel's container (HOME is /tmp there); the job's ghcr.io login reaches that container
#: through DELIVERY_REGISTRY_CONFIG instead (si#1135), which this step leaves alone. A
#: login the runner user holds is therefore never needed there, and a stale one breaks the pull of a public image:
#: ghcr.io answers "denied" rather than falling back to an anonymous pull (measured by firn, run 38704282319,
#: firn#1039). So the cell points DOCKER_CONFIG at a directory under RUNNER_TEMP, which the runner empties for
#: every job and a pull never creates. Through GITHUB_ENV rather than an `env:` because a job's `env:` cannot read
#: `runner.temp`, and a `venv` cell must not get it: there the host CLI runs every toolchain container, and a
#: login it holds is the product's. Reopens when a product pins a kernel image that needs a login to pull.
ANONYMOUS_PULL = "anonymous-pull"
ANONYMOUS_PULL_NAME = "Pull the kernel image anonymously on the container route"
ANONYMOUS_PULL_SCRIPT = 'echo "DOCKER_CONFIG=$RUNNER_TEMP/docker-config-anonymous" >> "$GITHUB_ENV"'
ANONYMOUS_PULL_IF = "matrix.route == 'container'"
ANONYMOUS_PULL_NOTE = ("si#1018: on the container route the host's docker only pulls and starts the public kernel "
                       "image, so a login the runner holds is never needed there, and a stale one makes ghcr.io "
                       "deny the pull (firn#1039). This cell points DOCKER_CONFIG at an empty directory.")


def _route_preparation(kernel: Mapping[str, object], routes: Sequence[str]) -> list[workflowschema.Step]:
    """What a route cell runs before its leaves, a leaf's (`_route_job`) and an aggregate's (`_chain_job`) alike:
    the container cell's anonymous pull (`ANONYMOUS_PULL`) first, then `support sources`, the docker probe, the disk
    preflight and the commands `ci: prepare:` names, each where the product's machine and manifest place it."""
    steps = [workflowschema.Step(kernel_step=ANONYMOUS_PULL)] if "container" in routes else []
    return steps + [workflowschema.Step(kernel_step=name)
                    for name in (SOURCES, DOCKER_PREFLIGHT, DISK_PREFLIGHT, *_install_steps(kernel)) if name in kernel]


def _route_job(manifest: Manifest, data: Mapping[str, object], leaf: Leaf, *, condition: str) -> workflowschema.Job:
    """One leaf's route job (si#1018): a cell per `ci: routes:` name on the product's own machine, prepared as the
    main job is - the docker probe and the disk preflight where the machine's disk persists and the product placed
    them, `support sources` where declared and the commands `ci: prepare:` names, emulation where the machine can register it, the
    disk cleanup last - with the container cell's anonymous pull (`ANONYMOUS_PULL`) before all of it. The limit
    is the job's, as for every cell job; no report, as for every cell."""
    runner, labels = runner_of(data)
    kernel, _ = _kernel_steps(manifest, data, runner)
    kind = workflowschema.RUNNER_KINDS[runner.kind]
    routes = leaf.spec.ci.routes
    steps = _route_preparation(kernel, routes)
    steps += [workflowschema.Step(kernel_step=EMULATION)] if leaf.spec.ci.emulates and kind.can_emulate else []
    steps.append(_leaf_step(leaf, f"derived job '{_cell_key(leaf)}'"))
    if DISK_CLEANUP in kernel:
        steps.append(workflowschema.Step(kernel_step=DISK_CLEANUP))
    return workflowschema.Job(key=_cell_key(leaf), step=tuple(steps), condition=condition,
                              permission=read_scopes((leaf.spec,)),
                              matrix=workflowschema.Matrix(route=routes), timeout_minutes=leaf.spec.ci.timeout_minutes,
                              runner=workflowschema.Runner(kind=kind, labels=labels, python=python_of(data)))


def _opening_job(manifest: Manifest, data: Mapping[str, object], leaf: Leaf, *, condition: str) -> workflowschema.Job:
    """The job of a leaf that opens pull requests (si#1190), on the product's machine and prepared as the main job is. It
    alone gets the write scopes. What the leaf consumes crosses from the job that makes it, so it runs only after that
    one is green. The report neither waits for it nor expects anything from it."""
    runner, labels = runner_of(data)
    kernel, _ = _kernel_steps(manifest, data, runner)
    steps = _route_preparation(kernel, ())
    steps.append(_leaf_step(leaf, f"derived job '{_opening_key(leaf)}'", timeout_minutes=leaf.spec.ci.timeout_minutes))
    if DISK_CLEANUP in kernel:
        steps.append(workflowschema.Step(kernel_step=DISK_CLEANUP))
    return workflowschema.Job(
        key=_opening_key(leaf), step=tuple(steps), condition=condition,
        permission=tuple(workflowschema.Permission(scope=scope, access=access)
                         for scope, access in scopes_of(leaf.spec).items()),
        runner=workflowschema.Runner(kind=workflowschema.RUNNER_KINDS[runner.kind], labels=labels, python=python_of(data)))


def _opening_key(leaf: Leaf) -> str:
    return leaf.words.replace(" ", "-")


OPENING_NOTE = ("si#1190: `{words}` opens or updates a pull request and merges none. It has a job of its own, so that no other "
                "job of this file holds a token that may write to the repository. CI is dispatched on the branch, because "
                "what this token pushes starts no workflow.")


#: si#860, recorded rather than refused (review ruling): a platform job with a Windows cell that downloads a hand-off
#: unpacks it in that cell's job shell, `cmd`, with Windows' own tar and a `D:\...` runner temp path. Nobody has
#: run that on a Windows runner; GNU tar would read `D:` as a remote host, bsdtar should not. Said in the file.
WINDOWS_HANDOFF_UNMEASURED = (
    "si#860: on the Windows cell the hand-off is unpacked in `cmd` with Windows' tar from a `D:` path, "
    "and that has not been measured on a Windows runner; a red unpack step there is this gap, not the leaf.")


def _crosses(leaf: Leaf, artifacts: "Mapping[str, Declared]") -> bool:
    """Whether a cell job downloads a hand-off: its one leaf consumes an artifact nobody fetches from a registry,
    and a cell job produces nothing for itself, so `handoff.plan` brings it from another job."""
    return any(not (artifacts.get(a) is not None and artifacts[a].registry) for a in handoff._bound(leaf.spec.consumes))


def _orphan_note(selection: Selection, cadence: str, last: Sequence[Leaf]) -> str:
    """What a run with no main job would otherwise lose without a word (si#860): the derived note's cadence and
    left-out leaves, and each `after_all` leaf that has no main job to end and so does not run."""
    lines = ["si#858: derived from this product's command tree, which declares no `workflows: ci:`. si#860: this "
             "run has no main job, because every leaf it runs is in a matrix job: a leaf's platform or route "
             "cells, or (si#993) an aggregate's matrix axis."]
    lines += [f"`{leaf.words}` runs after all the other leaves (`after_all`), in the main job, so it does not run "
              "here; a cell carries no report." for leaf in last]
    return "\n".join(textwrap.fill(line, width=95) for line in lines) + _left_out(selection, cadence)


def _cell_note(words: str, matrix: workflowschema.Matrix) -> str:
    if matrix.platform:
        what = ("once on each platform cell its `ci: platforms:` names, and nowhere else: its own machine, "
                "shell and launcher per cell")
    elif matrix.route:
        what = ("once on each launcher route its `ci: routes:` names (si#1018), and nowhere else: the product's "
                "own machine, with the cell's route as DELIVERY_ROUTE")
    else:
        what = ("once per Python version its `ci: python:` names, on GitHub-hosted Ubuntu, and once more in the "
                "main job")
    return textwrap.fill(
        f"si#860: `{words}` runs here {what}. A cell carries no report: its result is this job's colour, one per "
        "cell, and `fail-fast` is off, so one red cell cancels none of the others.", width=95)


#: What a platform cell's job reads off its row (`rows`): its machine, its shell and its launcher.
CELL_MACHINE = "${{ matrix.os }}"
CELL_DEFAULTS: Mapping[str, object] = {"run": {"shell": "${{ matrix.shell }}"}}
CELL_ENTRY = "${{ matrix.entry }}"


def windows_among(matrix: workflowschema.Matrix) -> bool:
    return any(workflowschema.PLATFORMS[name].windows for name in matrix.platform)


def arch_check_step(ident: str = "") -> workflowgen.Step:
    """si#860: a platform cell's first step, with the id later steps read where one is given."""
    return workflowgen.Step(note=ARCH_CHECK_NOTE, verbatim={
        "name": ARCH_CHECK_NAME, **({"id": ident} if ident else {}), "shell": "bash",
        "env": {"EXPECTED_ARCH": "${{ matrix.arch }}", "CELL": "${{ matrix.cell }}"}, "run": ARCH_CHECK_SCRIPT})


def _matrix(matrix: workflowschema.Matrix, product: str) -> dict[str, object]:
    """The `strategy:` of a cell job. si#1286: `rows_from` is the job output a run's rows are read from instead."""
    if matrix.rows_from:
        return {"fail-fast": False, "matrix": {"include": f"${{{{ fromJSON({matrix.rows_from}) }}}}"}}
    if matrix.python:
        return {"fail-fast": False, "matrix": {"python": list(matrix.python)}}
    if matrix.route:
        return {"fail-fast": False, "matrix": {"route": list(matrix.route)}}
    return {"fail-fast": False, "matrix": {"include": rows(matrix.platform, product)}}


def rows(cells: Sequence[str], product: str) -> list[dict[str, str]]:
    """A matrix row per platform cell: what the cell differs in. `entry` is the launcher the product's checkout
    carries for that shell, `<product>.cmd` on Windows (scaffolded from launch.cmd.j2)."""
    out = []
    for cell in cells:
        platform = workflowschema.PLATFORMS[cell]
        out.append({"cell": cell, "os": platform.label, "arch": platform.arch, "shell": platform.shell,
                     # si#666's `exec` on every bash row, so the launcher is the step's process and a cancel
                     # reaches the kernel; `cmd` has no exec builtin, so the Windows row is the bare launcher.
                     "entry": f"{product}.cmd" if platform.windows else f"exec {workflowgen.launcher(product)}"})
    return out


def _derived_note(selection: Selection, cadence: str = "") -> str:
    """What the file says about where its steps came from, and every leaf it left out with the reason, where a
    reader of the workflow is standing when they wonder. A cadence file says which cadence it runs and when, and
    does not list the push leaves one by one: they are every leaf without a cadence (si#860)."""
    head = textwrap.fill(
        "si#858: derived from this product's command tree, which declares no `workflows: ci:`. This job runs "
        "every unattended leaf of `ci build` and `ci test` in manifest order, a consumer after its producer. "
        "Every leaf after the first runs unless the run is cancelled or a preparation step went red, so one "
        "red gate hides none of the others; a consumer also waits for its producer's success, so a red "
        "producer shows as one red step and its consumer as skipped. A leaf that runs after all the others "
        "(the report) runs last and always.", width=95)
    return head + _left_out(selection, cadence)


def _left_out(selection: Selection, cadence: str) -> str:
    """The cadence a file runs and every leaf it leaves out, each paragraph led by a blank line; "" for none."""
    out = ""
    skipped = selection.skipped
    if cadence:
        skipped = tuple(s for s in skipped if s.reason != _PER_PUSH)
        out += "\n\n" + textwrap.fill(_cadence_note(cadence), width=95)
    if not skipped:
        return out
    return out + "\n\nLeft out:\n" + "\n".join(
        textwrap.fill(f"`{s.words}` - {s.reason}", width=95, subsequent_indent="  ") for s in skipped)


def _cadence_note(cadence: str) -> str:
    when = {"nightly": f"every night at `{NIGHTLY_CRON}` (UTC) and when dispatched",
            "manual": "only when somebody dispatches the workflow"}
    spelled = cadence if cadence in when else f'"{cadence}"'
    return (f"si#860: this job runs only the leaves with `cadence: {spelled}`, "
            f"{when.get(cadence, 'on that schedule and on every dispatch of this workflow')}, never per push. "
            "Every leaf without a `cadence:` runs in ci.yml; an `after_all` leaf without one (the report) runs "
            "here too, so this run carries its own verdict. "
            + ("A run in progress is never cancelled by the next; GitHub keeps one pending run per schedule "
               "(and one per dispatch), and a newer one replaces it." if cadence not in when else
               "A run in progress is never cancelled by the next; GitHub keeps one pending run, and a newer one "
               "replaces it."))


def _leaf_ids(words: Sequence[str]) -> dict[str, str]:
    """A step id for each leaf's command words: `leaf_` and the words with every character GitHub does not allow
    in an id, and `-`, turned into `_` (a `-` in `steps.<id>` would be a subtraction, as `PREPARE` says). Two
    command lines that spell the same id get `_2`, `_3` in the order given, so each id is unique in the job."""
    out: dict[str, str] = {}
    taken: set[str] = set(PREPARE.values())
    for line in words:
        base = "leaf_" + re.sub(r"[^A-Za-z0-9_]", "_", line)
        if len(base) > workflowgen.MAX_ID - 4:       # room for the `_2` below (si#1411)
            base = f"{base[:workflowgen.MAX_ID - 13]}_{hashlib.sha256(line.encode()).hexdigest()[:8]}"
        candidate, n = base, 1
        while candidate in taken:
            n += 1
            candidate = f"{base}_{n}"
        taken.add(candidate)
        out[line] = candidate
    return out


def _producers(leaves: Sequence[Leaf]) -> dict[str, list[str]]:
    """For each leaf that consumes what another leaf of the job produces, the command words of those producers,
    in job order; a consumer of a fetched artifact (`registry:`) or of nothing is absent."""
    makers: dict[str, list[str]] = {}
    for leaf in leaves:
        for artifact in handoff._bound(leaf.spec.produces):
            makers.setdefault(artifact, []).append(leaf.words)
    out: dict[str, list[str]] = {}
    for leaf in leaves:
        found = [maker for artifact in handoff._bound(leaf.spec.consumes) for maker in makers.get(artifact, ())
                 if maker != leaf.words]
        if found:
            out[leaf.words] = list(dict.fromkeys(found))
    return out


#: si#1113: what the first step of a `before_all` leaf says.
BEFORE_ALL_NOTE = (
    "si#1113: `{words}` is `before_all`, so it runs here, ahead of every other leaf, and its red is tolerated "
    "(`continue-on-error`): a pre-clean that finds nothing to clean, or a half-gone deployment, must not stop the "
    "run. The next step says a red one in the run's annotations; nothing waits for its success.")
#: The name of the step that says a tolerated `before_all` red, and what it says.
TOLERATED_NAME = "Say that {words} failed ahead of the run (tolerated)"
TOLERATED_SCRIPT = r"""echo "::warning title=$WORDS failed ahead of the run::$WORDS ran first (before_all) and failed; the run went on, as its red is tolerated. Its log is in the step above."
{
  echo "### \`$WORDS\` failed ahead of the run"
  echo ""
  echo "It is \`before_all\`: its red is tolerated, so the leaves after it ran."
} >> "$GITHUB_STEP_SUMMARY"
"""


def _tolerated_step(words: str, ident: str) -> workflowgen.Step:
    """The step after a `before_all` leaf's first step (si#1113): only when that step failed, it says so as a run
    annotation and in the job summary. `continue-on-error` alone would leave the red inside a step list a green run
    gives nobody a reason to open - a tolerated failure nobody can see is the same defect wearing the opposite sign
    (netctl#1894). `outcome` is the step's result before the tolerance; `conclusion` would read `success`."""
    return workflowgen.Step(verbatim={
        "name": TOLERATED_NAME.format(words=words), "if": f"steps.{ident}.outcome == 'failure'", "shell": "bash",
        "env": {"WORDS": words}, "run": TOLERATED_SCRIPT})


#: si#1248: what an advisory leaf's step says, and the step after it that says how it went.
ADVISORY_NOTE = ("si#1248: `{words}` is `advisory`: it runs here, and the run's verdict does not depend on it "
                 "(`continue-on-error`). The next step says whether it passed, failed (tolerated) or did not run.")
ADVISORY_NAME = "Say how {words} went (advisory)"
ADVISORY_SCRIPT = r"""case "$OUTCOME" in
  success) said="passed" ;;
  failure) said="failed (tolerated)"
    echo "::warning title=$WORDS failed (advisory)::$WORDS is advisory: it failed, and the run's verdict does not depend on it. Its own lines in the step above say what failed, or that it did not run." ;;
  *) said="did not run (its step was ${OUTCOME:-never started})"
    echo "::warning title=$WORDS did not run (advisory)::$WORDS is advisory and did not run: its step was ${OUTCOME:-never started}, so it has no verdict." ;;
esac
echo "$WORDS (advisory): $said"
{
  echo "### \`$WORDS\` (advisory): $said"
  echo ""
  echo "Advisory: its verdict is reported here, and the run's verdict does not depend on it."
} >> "$GITHUB_STEP_SUMMARY"
"""


def advisory_step(words: str, ident: str, only: str = "") -> workflowgen.Step:
    """si#1248: the step after an advisory leaf's step, `always()`: passed, failed (tolerated) or did not run, as a run
    annotation for the two that are not green and in the job summary for all three. Three answers, because "did not
    run" told as nothing, or as green, is the recurring defect; `outcome` is the step's result before the tolerance
    (`conclusion` would read `success`), and `skipped` or `cancelled` is a step that never ran. Shared with the
    release's jobs (`releasepipeline`), so a host job says it in the same words. `only` is the `if:` expression of a
    leaf that has a step for each kind of run (si#1300): the one whose turn it is not has nothing to say, and "did not
    run" beside the other's "passed" would contradict it."""
    return workflowgen.Step(verbatim={
        "name": ADVISORY_NAME.format(words=words), "if": f"${{{{ always() && {only} }}}}" if only else "always()",
        "shell": "bash", "env": {"WORDS": words, "OUTCOME": f"${{{{ steps.{ident}.outcome }}}}"}, "run": ADVISORY_SCRIPT})


#: si#1013: what a job says where a `stop_on_failure` aggregate binds some of its leaves.
STOP_NOTE = ("si#1013: {members} each wait for the success of the member before them in a `stop_on_failure: "
             "true` aggregate, so a red member skips the rest of its aggregate here as it does in a local run.")


def _stopping(manifest: Manifest) -> list[set[str]]:
    """The plan leaves, by command words, of every `stop_on_failure: true` aggregate under `ci build` or `ci test`
    (si#1013). Locally a red leaf skips the rest of the OUTERMOST flagged aggregate it sits in
    (`steps.abort_after`, netctl#1317), so two leaves sharing any flagged aggregate are bound: the later one does
    not run after the earlier one went red. An aggregate elsewhere plans no derived job's leaves. A leaf that plans
    (si#1126) binds its plan as an aggregate does, so `plan.aggregate_of` asks, not the class."""
    return [{node.path.replace(".", " ") for node in manifest.plan_tree_for(name, group=group).leaves()}
            for group in _ci_groups(manifest) for name, spec in manifest.tasks[group].items()
            if (aggregate := aggregate_of(spec)) is not None and aggregate.stop_on_failure]


def _stops(leaves: Sequence[Leaf], stopping: Sequence[Set[str]]) -> dict[str, list[str]]:
    """For each leaf of a job, the leaves before it that it waits for because a `stop_on_failure` aggregate holds
    both (si#1013): in each such aggregate, the nearest member before it in job order. That member ran only on the
    success of the one before it, so waiting for the nearest one waits for them all. An `after_all` leaf is in no
    chain: it runs last and always, as a report must."""
    out: dict[str, list[str]] = {}
    # si#1113: nor is a `before_all` leaf - it runs first and its red is tolerated, so nothing waits for it.
    ordered = [leaf.words for leaf in leaves if not leaf.spec.after_all and not leaf.spec.before_all]
    advisory = {leaf.words for leaf in leaves if leaf.spec.advisory}
    for at, words in enumerate(ordered):
        for members in stopping:
            if words in members:
                # si#1248: an advisory member is waited for by none: its red is tolerated, so the nearest member
                # before it that decides is the one to wait for. It waits itself, as any member does.
                before = next((w for w in reversed(ordered[:at]) if w in members and w not in advisory), None)
                if before is not None:
                    out.setdefault(words, [])
                    if before not in out[words]:
                        out[words].append(before)
    return out


def to_workflow(derivation: Derivation, manifest: Manifest, data: Mapping[str, object], *,
                product: str) -> workflowgen.Workflow:
    """The model as the `workflowgen.Workflow` the renderer writes (si#858).

    THE CONDITIONS ARE WRITTEN HERE AND NOWHERE ELSE. A preparation step carries its id and no `if:`. The first
    leaf has none either: GitHub's default, `success()`, already waits for every step before it. Every later
    leaf runs `!cancelled()` and the success of each preparation step present, so one red leaf hides none of
    the others while a red preflight skips every leaf after it. A leaf that consumes what another leaf produces
    also waits for that producer's success (the producer carries an id for it): a consumer whose producer went
    red is skipped rather than red on the missing file, so one cause shows as one red step. A member of a
    `stop_on_failure: true` aggregate waits for the member before it the same way (si#1013, `_stops`), so CI skips
    what the plan runner skips. An `after_all` leaf
    and the upload run `always()`, so the report still says what it found; the cleanup keeps `_disk_steps`'s
    `always()` and `continue-on-error`. `on:` is the model's triggers, written through `_TRIGGERS`.

    si#860: every job of the model is written the same way (`_to_job`); a cadence workflow also gets a
    `concurrency:` that queues the next run behind one in progress rather than cancelling it. `product` names
    the launchers a platform cell's matrix rows carry.
    """
    key = derivation.model.title
    # The least-privilege workflow default the release already gets (si#719): with no block, every job gets the
    # repository's default token scopes, which can include write. A model that names its scopes (si#874) gets
    # those instead.
    permissions = ({p.scope: p.access for p in derivation.model.permission} if derivation.model.permission
                   else dict(workflowgen._WORKFLOW_DEFAULT_PERMISSIONS))
    opening = {*(_opening_key(leaf) for leaf in _openers(derivation.selection)), takeover.JOB, takeover.HISTORY_JOB}
    mains = {job.condition for job in derivation.model.job
             if job.matrix is None and job.key != REPORT_JOB and job.key not in opening}
    orphans: set[str] = set()
    jobs = []
    for job in derivation.model.job:
        # si#860: the first cell job of a run with no main job carries that run's note and its unrun reports.
        orphan = job.matrix is not None and job.condition not in mains and job.condition not in orphans
        if orphan:
            orphans.add(job.condition)
        if job.gate is not None and derivation.gate is not None:
            jobs.append(_decide_job(job, derivation.gate))
            continue
        if job.merge is not None:
            jobs.append(_merge_job(job))
            continue
        if job.take_over is not None:
            jobs.append(_take_over_job(job))
            continue
        if job.key == REPORT_JOB:
            jobs.append(dataclasses.replace(_report_job(job, derivation, manifest, data, key, product, permissions),
                                            on_takeover=job.on_takeover))
            continue
        chain = next((run for run in derivation.chains if _chain_key(run) == job.key), None)
        jobs.append(dataclasses.replace(
            _to_job(job, derivation.selection, manifest, data, key, product, orphan=orphan, reported=bool(derivation.units),
                    run=derivation.gate, chain=chain, workflow_permissions=permissions), on_takeover=job.on_takeover))
    # GitHub keeps one pending run per concurrency group and a newer pending run replaces it, so ci-scheduled.yml
    # keys its group on the schedule that fired: one cron's waiting run never displaces another's, and a dispatch
    # queues in a group of its own (si#860 final review).
    group = f"{key}-${{{{ github.event.schedule || 'dispatch' }}}}" if derivation.model.path == SCHEDULED_PATH else key
    # si#861: a gate's file queues its gated job alone, per ref (`_to_job`): the decide job is never queued.
    queued = ({} if key == KEY or derivation.gate is not None else
              {"concurrency": {"group": group, "cancel-in-progress": False}})
    # The runs a newer one supersedes: a pull request's (si#990), or under `ci: trigger: push` (si#1058) a push to
    # a branch other than the default one, which is what a pull request's head is there (netctl#936, netctl#976).
    superseded = (f"github.event_name == 'push' && github.ref != 'refs/heads/{workflowgen.DEFAULT_BRANCH}'"
                  if manifest.trigger == TRIGGER_PUSH else "github.event_name == 'pull_request'")
    if key == KEY and manifest.main_queue in (MAIN_QUEUE_SINGLE, MAIN_QUEUE_MAX):
        # si#1075: a push run shares its ref's group too; a dispatch stays a group of its own, so nobody's dispatch
        # is displaced. `single`: a default-branch run finishes and, of the push runs waiting behind it, GitHub keeps
        # the newest; only a pull-request run cancels the run in progress. `max`: every push waits its turn in order
        # (`queue: max`), which GitHub refuses beside `cancel-in-progress: true`, so in-progress runs are never
        # cancelled there, a pull request's included: the documented form, not an expression GitHub does not
        # document beside `queue: max`.
        group = f"{key}-${{{{ github.event_name == 'workflow_dispatch' && github.run_id || github.ref }}}}"
        queued = {"concurrency": (
            {"group": group, "cancel-in-progress": f"${{{{ {superseded} }}}}"}
            if manifest.main_queue == MAIN_QUEUE_SINGLE else
            {"group": group, "cancel-in-progress": False, "queue": "max"})}
    elif key == KEY:
        # si#990: only a pull-request run shares a group (per ref), so a push to the pull request cancels the run
        # it supersedes. Any other run is its own group (its run id): a default-branch run or a dispatch is never
        # cancelled, and never displaced either, as one pending run per group would be. No branch is named.
        queued = {"concurrency": {
            "group": f"{key}-${{{{ {superseded} && github.ref || github.run_id }}}}",
            "cancel-in-progress": True}}
    if any(job.merge is not None for job in derivation.model.job):
        # si#874: none at workflow level. That group is taken before the job's `if:`, so every labeled event and
        # every completion, red ones too, would take it, and GitHub keeps one pending run per group: a run that
        # does nothing could displace one that would merge. The merge job carries its own group, per head commit
        # (`_merge_job`); runs for different commits race only to `--match-head-commit`.
        queued = {}
    extras = {"permissions": permissions, **queued, **workflowgen._workflow_extras({})}
    return workflowgen.Workflow(key=key, path=derivation.model.path, name=key, on=_on(derivation.model.trigger),
                                jobs=tuple(jobs), extras=extras, derived=True,
                                note=_permissions_note(derivation.model.permission))


def _report_job(job: workflowschema.Job, derivation: Derivation, manifest: Manifest, data: Mapping[str, object],
                key: str, product: str, permissions: Mapping[str, str]) -> workflowgen.Job:
    """The last job (si#1368): written as every job is, then told what to wait for and what to expect."""
    made = _to_job(job, derivation.selection, manifest, data, key, product, workflow_permissions=permissions,
                   testing=derivation.model.job)
    env = made.extras.get("env")
    extras = {"needs": list(job.needs_declared), **made.extras, "continue-on-error": True,
              "env": {**(env if isinstance(env, Mapping) else {}), runreport.ATTEMPT_ENV: f"${{{{ {_ATTEMPT} }}}}",
                      runreport.PLAN_ENV: json.dumps([unit._asdict() for unit in derivation.units]),
                      runreport.NEEDS_ENV: "${{ toJSON(needs) }}"}}
    note = "\n\n".join(textwrap.fill(part, width=95) for part in REPORT_JOB_NOTE)
    return dataclasses.replace(made, extras=extras, note=note)


def _on(triggers: Sequence[workflowschema.Trigger]) -> dict[str, object]:
    """`on:` from the model's triggers; the `schedule` triggers are one list under one key, as GitHub reads it. A
    dispatch's inputs (si#862, the release's) are written in GitHub's key order, a `boolean` input's default as
    the boolean its text names."""
    out: dict[str, object] = {}
    crons: list[dict[str, str]] = []
    for trigger in triggers:
        if trigger.event == "schedule":
            # the list is placed at the first schedule trigger, so `on:` keeps the model's order
            if not crons:
                out["schedule"] = crons
            crons.append({"cron": trigger.cron})
        else:
            event, body = _TRIGGERS[trigger.event]
            said = {**({"inputs": {i.input_name: _input(i) for i in trigger.dispatch_input}}
                       if trigger.dispatch_input else {}),
                    **({"workflows": list(trigger.workflows)} if trigger.workflows else {}),
                    **({"types": list(trigger.types)} if trigger.types else {})}
            out[event] = {**(body if isinstance(body, Mapping) else {}), **said} if said else body
    return out


def _input(given: workflowschema.DispatchInput) -> dict[str, object]:
    """One `workflow_dispatch` input as GitHub reads it (si#862)."""
    out: dict[str, object] = {"description": given.description, "required": given.required, "type": given.input_type}
    if given.default_value:
        out["default"] = given.default_value == "true" if given.input_type == "boolean" else given.default_value
    return out


def _to_job(job: workflowschema.Job, selection: Selection, manifest: Manifest, data: Mapping[str, object],
            key: str, product: str, *, orphan: bool = False, reported: bool = False, run: GateRun | None = None,
            chain: ChainRun | None = None, workflow_permissions: Mapping[str, str] | None = None,
            testing: Sequence[workflowschema.Job] = ()) -> workflowgen.Job:
    """One model job as the renderer's job, its conditions written as `to_workflow` describes.

    si#861 decision 6: in a gated job, a `Deploy` member (a command of an env-first group: netctl's `down`, `up`,
    `seed`) runs like a preparation step - an id, no `if:` of its own - and every later leaf waits for its
    success. A gated job (`needs:` a decide job) also gets its gate's `env:`, the aggregate's `timeout-minutes`
    and a `concurrency:` per ref and verdict that never cancels a run in progress (decision 3).

    si#993: an aggregate's matrix job (`chain`) runs its members, which no selection holds, and its architecture
    check is a preparation step there: it has an id, and every member after the first waits for it."""
    kind = next(name for name, known in workflowschema.RUNNER_KINDS.items() if known is job.runner.kind)
    runner = runners.TABLE[kind]
    kernel, unplaced = _kernel_steps(manifest, data, runner)
    ran = {step.kernel_step for step in job.step}
    if DOCKER_PREFLIGHT in kernel and DISK_PREFLIGHT in ran and DOCKER_PREFLIGHT not in ran:
        unplaced = (*unplaced, workflowgen.DOCKER_UNUSED)
    # si#1247: a platform cell runs no `ci: prepare:` command, and its file says why.
    if manifest.prepare and (runner.platform or (job.matrix is not None and job.matrix.platform)):
        unplaced = (*unplaced, textwrap.fill(" ".join(UNPREPARED_NOTE.split()), width=95))
    held = chain.members if chain is not None else selection.leaves
    words = {id(leaf.spec): leaf.words for leaf in held}
    mine = {id(step.task) for step in job.step if step.task is not None}
    leaves = [leaf for leaf in held if id(leaf.spec) in mine]
    arch = chain is not None  # si#993: a chain's architecture check is a preparation step its members wait for
    # si#1018: so is a route chain's anonymous pull, which only the container cell runs, so a member waits for it not
    # to have failed: on the venv cell it is skipped.
    pulls = [PREPARE["pull"]] if chain is not None and any(step.kernel_step == ANONYMOUS_PULL for step in job.step) else []
    ids = [PREPARE["arch"] if arch and step.kernel_step == ARCH_CHECK else _prepare_id(step.kernel_step)
           for step in job.step if _prepare_id(step.kernel_step) or (arch and step.kernel_step == ARCH_CHECK)]
    producers = _producers(leaves)
    # si#1013: a member of a `stop_on_failure` aggregate waits for the member before it, as the plan runner skips it.
    stops = _stops(leaves, _stopping(manifest))
    # si#861 decision 6, in a gated job only: the loader's `Deploy` is the command of an env-first group.
    # si#1167: so in a scheduled aggregate's job, which has no decide job to need but is a gate's job otherwise.
    own_file = bool(job.needs) or (run is not None and run.ci.gate is None)
    deploys = {leaf.words for leaf in leaves if own_file and isinstance(leaf.spec, Deploy) and not leaf.spec.after_all
               and not leaf.spec.before_all}
    # si#1279: a lab or cadence job with several test members publishes each one's results as it finishes; ci.yml's
    # job and a matrix cell do not.
    archive = workflowgen.RELEASE_ARCHIVE if job.key in (JOB, REPORT_JOB) else f"{workflowgen.RELEASE_ARCHIVE}-{job.key}"
    phases = _phases(manifest, data, leaves) if key != KEY and job.matrix is None else {}
    # si#1324: and its logs, where the command that collects them is a member of the job.
    logs, logs_command = _logs(manifest, data) if phases else ("", "")
    collects = next((step for step in job.step if step.task is not None
                     and words[id(step.task)] == logs_command), None)
    logged = list(phases) if collects is not None else []
    # si#1113: a `before_all` leaf's first step carries an id, which the step saying its tolerated red reads; a
    # consumer of what it produces waits for that step, since it is the one that runs ahead of the consumer.
    leaf_ids = _leaf_ids(list(dict.fromkeys([*(leaf.words for leaf in leaves if leaf.spec.before_all),
                                             *(leaf.words for leaf in leaves if leaf.spec.advisory),
                                             *(leaf.words for leaf in leaves if leaf.words in deploys),
                                             *(maker for makers in producers.values() for maker in makers),
                                             *(member for members in stops.values() for member in members),
                                             *(name for line, phase in phases.items() if phase.paths
                                               for name in (line, f"upload {line}")),
                                             *(name for line in logged for name in (line, f"collect logs of {line}",
                                                                             f"upload logs of {line}"))])))

    def gate(line: str) -> str:
        waits = list(dict.fromkeys([*ids, *(leaf_ids[maker] for maker in producers.get(line, ())),
                                    *(leaf_ids[member] for member in stops.get(line, ()))]))
        return "${{ " + " && ".join(["!cancelled()", *(f"steps.{i}.outcome != 'failure'" for i in pulls),
                                     *(f"steps.{i}.outcome == 'success'" for i in waits)]) + " }}"

    by_spec = {id(leaf.spec): leaf for leaf in leaves}
    emulates = _emulates([by_spec[id(step.task)] for step in job.step if step.task is not None])
    pending = [line for line, phase in phases.items() if phase.paths]
    artifact_names = _artifact_names(archive, [*pending, *(f"{line} logs" for line in logged)])

    def published(line: str) -> tuple[workflowgen.Step, ...]:
        """The early uploads of `line`, its results and then the logs, each once: a `before_all` member that is
        `after_all` too runs twice."""
        out: tuple[workflowgen.Step, ...] = ()
        if line in pending:
            pending.remove(line)
            out += workflowgen.phase_upload(line, artifact_names[line], phases[line].paths, leaf_ids[line],
                                            leaf_ids[f"upload {line}"])
        if line in logged:
            logged.remove(line)
            assert collects is not None
            own: dict[str, object] = {}
            if collects.timeout_minutes is not None:
                own["timeout-minutes"] = collects.timeout_minutes
            if collects.env:
                own["env"] = {env.env_name: env.env_value for env in collects.env}
            out += workflowgen.phase_logs(
                line, artifact_names[f"{line} logs"], logs, leaf_ids[line],
                workflowgen.Step(command=logs_command, modifiers=own, params=_step_params(collects)),
                leaf_ids[f"collect logs of {line}"], leaf_ids[f"upload logs of {line}"])
        return out

    steps: list[workflowgen.Step] = []
    first = True
    for step in job.step:
        if step.kernel_step == EMULATION:
            # si#860: the release's emulation step (si#570), with the id the later leaves' gate reads.
            steps.append(workflowgen.emulation_step(emulates, step_id=PREPARE["emulation"])._replace(
                note=EMULATION_NOTE))
        elif step.kernel_step == REGISTRY_LOGIN:
            start = [param.param_value for param in step.params if param.param_name == IMAGE_PARAM]
            steps.append(_registry_login_step(tuple(dict.fromkeys((*_login_pins(manifest, data, job), *start))),
                                              start=bool(start)))
        elif step.kernel_step == REGISTRY_PULL:
            steps.append(start_pull_step([param.param_value for param in step.params]))
        elif _prepare_id(step.kernel_step):
            prepared = kernel[step.kernel_step]
            steps.append(prepared._replace(modifiers={"id": _prepare_id(step.kernel_step), **prepared.modifiers}))
        elif step.kernel_step == REPORT_UPLOAD:
            # One run of ci-scheduled.yml runs every job on a dispatch, and upload-artifact@v4 refuses a second
            # artifact of one name in a run, so a job other than `ci` names its report after itself (si#860).
            steps += workflowgen.report_upload(_reports(data), archive, required=not _reports_unasked(job),
                                               days=CHECK_IN_REPORT_DAYS if key == KEY else workflowgen.REPORT_DAYS)
            # si#1114: a gate's file also archives what its run's declarations say it left beside the HTML, in an
            # upload of its own so the HTML stays required on its own.
            also = _evidence(data, leaves) if run is not None else ()
            if also:
                steps += workflowgen.evidence_upload(archive, also)
        elif step.kernel_step == RESULTS_UPLOAD:
            steps += (_results_into_cache(job, key, _reports(data)) if handoffs.declared(data)
                      else _results_steps(job, key, _reports(data)))
        elif step.kernel_step == RESULTS_DOWNLOAD:
            steps += (_results_from_cache(testing, _reports(data)) if handoffs.declared(data)
                      else [_download_step(key, _reports(data))])
        elif step.kernel_step == ARCH_CHECK:
            steps.append(arch_check_step(PREPARE["arch"] if chain is not None else ""))
        elif step.kernel_step == ANONYMOUS_PULL:
            steps.append(workflowgen.Step(note=ANONYMOUS_PULL_NOTE, verbatim={
                "name": ANONYMOUS_PULL_NAME, **({"id": PREPARE["pull"]} if pulls else {}), "if": ANONYMOUS_PULL_IF,
                "shell": "bash", "run": ANONYMOUS_PULL_SCRIPT}))
        elif step.kernel_step:
            steps.append(kernel[step.kernel_step])  # DISK_CLEANUP: only `derive` builds the model
        else:
            spec = step.task
            assert isinstance(spec, Task)
            line = words[id(spec)]
            params = _step_params(step)
            if step.tolerated:
                # si#1113: ahead of every other leaf, its red tolerated and said; `first` stays as it is, so the
                # leaves after it read exactly as they would without it.
                early: dict[str, object] = {"id": leaf_ids[line], "continue-on-error": True}
                if step.timeout_minutes is not None:
                    early["timeout-minutes"] = step.timeout_minutes
                if step.env:
                    early["env"] = {env.env_name: env.env_value for env in step.env}
                steps.append(workflowgen.Step(command=line, modifiers=early, params=params,
                                              note=textwrap.fill(BEFORE_ALL_NOTE.format(words=line), width=95)))
                steps.append(_tolerated_step(line, leaf_ids[line]))
                steps += published(line)
                continue
            # A `before_all` leaf's id is its first step's; its second step (`after_all` too) carries none.
            modifiers: dict[str, object] = ({"id": leaf_ids[line]} if line in leaf_ids and not spec.before_all
                                            else {})
            if line in deploys:
                ids.append(leaf_ids[line])  # a Deploy prepares: every later leaf's gate waits for it
            elif spec.after_all:
                modifiers["if"] = "always()"
            elif not first or producers.get(line):
                # si#1113: the first leaf may consume what a `before_all` leaf ahead of it produced, and that step's
                # red is tolerated, so the default `success()` would not wait for it.
                modifiers["if"] = gate(line)
            if step.timeout_minutes is not None:
                modifiers["timeout-minutes"] = step.timeout_minutes
            told = {env.env_name: env.env_value for env in step.env}
            if spec.command == workflowgen.REPORT_COMMAND and not testing:
                told[runreport.HERE_ENV] = json.dumps(_levels_of(manifest, data, [leaf.words for leaf in leaves]))
            elif spec.command == FAILURES_COMMAND:
                told[runreport.HERE_ENV] = suites_here(manifest, data, [leaf.words for leaf in leaves])
            if told:
                # si#1017: a `token: github` leaf's token and its `env: pass:` secrets; si#1018: its `ci: env:`
                # literals - all on its own step. `_parameters` reads them too, so a `{ env: }` param may name one.
                modifiers["env"] = told
            first = False
            if step.advisory:
                # si#1248: where it stands, its red tolerated and its outcome said by the step after it.
                modifiers = {"id": leaf_ids[line], **modifiers, "continue-on-error": True}
            # si#863: the model step's params go through a declared step's `params:` path, so `_parameters`
            # checks and renders them (positional or option, quoted, `{ env: }` against what the job sets) as it
            # would for a step the product wrote.
            steps.append(workflowgen.Step(command=line, modifiers=modifiers, params=params,
                                          note=ADVISORY_NOTE.format(words=line) if step.advisory else ""))
            if step.advisory:
                steps.append(advisory_step(line, leaf_ids[line]))
            steps += published(line)
    labels = job.runner.labels
    gated: dict[str, object] = {"if": job.condition} if job.condition else {}
    if job.needs:
        # si#861: the gated job of a gate's file, behind its decide job.
        needs = [need.key for need in job.needs]
        gated = {"needs": needs[0] if len(needs) == 1 else needs, **gated}
        if job.timeout_minutes is not None:
            gated["timeout-minutes"] = job.timeout_minutes
        # Keyed on the verdict too: whether a job its `if:` skips still enters its group and replaces a pending
        # run is unmeasured, and this way a skipped job only ever shares a group with skipped ones.
        verdict = f"needs.{DECIDE_JOB}.outputs.run"
        gated["concurrency"] = {"group": f"{key}-${{{{ github.ref }}}}-${{{{ {verdict} }}}}",
                                "cancel-in-progress": False}
    elif own_file:
        # si#1167: a scheduled aggregate's job, run by the schedule or a dispatch: it queues behind a run in
        # progress and never cancels it, as a cadence file does.
        if job.timeout_minutes is not None:
            gated["timeout-minutes"] = job.timeout_minutes
        # si#1167: a release's call queues per tagged commit, apart from the schedule's runs on the ref.
        ref = f"inputs.{CALL_INPUT} || github.ref" if job.checkout_ref == CALLED_REF else "github.ref"
        gated["concurrency"] = {"group": f"{key}-${{{{ {ref} }}}}", "cancel-in-progress": False}
    elif job.key == REPORT_JOB and job.timeout_minutes is not None:
        gated["timeout-minutes"] = job.timeout_minutes
    handed: dict[str, object] = {}
    if _hands_on(job):
        handed, gated["outputs"] = _handing_on(job)
        if handoffs.declared(data):
            axis, values = _cell_values(job)
            gated = cachehandoff.handed_over(gated, cachehandoff.outputs(
                _results_cached(job), values if axis else (), axis))
    if job.env or handed:
        gated["env"] = {**{env.env_name: env.env_value for env in job.env}, **handed}
    if job.permission:
        # si#1112: a job-level block replaces the workflow's, so it starts from the workflow's scopes (a `packages:
        # read` si#1130 added included) and raises those its commands need.
        from simplon.tasks import releasepipeline  # it builds on this module; `_raised` is the one raising rule
        gated["permissions"] = releasepipeline._raised(
            dict(workflow_permissions or workflowgen._WORKFLOW_DEFAULT_PERMISSIONS),
            *({p.scope: p.access} for p in job.permission))
    where = f"derived workflow '{key}', job '{job.key}'"
    gap = ""
    if emulates and not job.runner.kind.can_emulate:
        emulating = [f"`{leaf.words}`" for leaf in leaves if leaf.spec.ci.emulates]
        gap = textwrap.fill(EMULATION_GAP.format(leaves=", ".join(emulating),
                                                 verb="names" if len(emulating) == 1 else "name",
                                                 platforms=", ".join(emulates), kind=kind), width=95)
    python = job.runner.python
    machine = workflowgen._note_of({"python": python} if python else {}, runner)
    if job.matrix is not None:
        # si#860: a cell job. A platform job's machine, shell and launcher are the row's; a python job's is
        # github-ubuntu's, with the row's interpreter. si#1018: a route job's is the product's, with the row's
        # route as DELIVERY_ROUTE, which every launcher line of the job reads.
        platform, route = bool(job.matrix.platform), bool(job.matrix.route)
        cell: dict[str, object] = {**gated, "strategy": _matrix(job.matrix, product)}
        if job.timeout_minutes is not None:
            cell["timeout-minutes"] = job.timeout_minutes
        if platform:
            cell["defaults"] = CELL_DEFAULTS
        if route:
            cell["env"] = {**{env.env_name: env.env_value for env in job.env}, **handed, ROUTE_VARIABLE: "${{ matrix.route }}"}
        leaf = leaves[0]
        if chain is not None:
            # si#993: nothing crosses into a chain's job (`_refuse_chain_crossings`), so no hand-off is unpacked.
            parts = [*((machine,) if route else ()), *unplaced, _chain_note(chain)]
            if stops:
                parts.append(textwrap.fill(STOP_NOTE.format(members=", ".join(f"`{w}`" for w in stops)), width=95))
        else:
            parts = [*((machine,) if route else ()), *unplaced, *((gap,) if route else ()),
                     _cell_note(leaf.words, job.matrix)]
            windows = any(workflowschema.PLATFORMS[cell].windows for cell in job.matrix.platform)
            if windows and _crosses(leaf, artifactsection.declared(data)):
                parts.append(textwrap.fill(WINDOWS_HANDOFF_UNMEASURED, width=95))
        if orphan:
            cadence = chain.matrix.cadence if chain is not None else leaf.spec.ci.cadence
            last = [other for other in selection.leaves if other.spec.after_all and not _replaced(other)
                    and not (reported and other.spec.command == workflowgen.REPORT_COMMAND)  # si#1368: the last job runs it
                    and other.spec.ci.cadence in ("", cadence)]
            parts.append(_orphan_note(selection, cadence, last))
        note = "\n\n".join(part for part in parts if part)
        runs_on = (CELL_MACHINE if platform else labels if route and len(labels) > 1 else labels[0])
        return workflowgen.Job(name=job.key, runs_on=runs_on,
                               steps=tuple(steps), note=note, runner=runner, prepared=True,
                               python="" if platform else python if route else "${{ matrix.python }}",
                               entry=CELL_ENTRY if platform else "", windows_cells=windows_among(job.matrix),
                               extras=workflowgen._with_runner_env(runner, cell, where))
    if run is not None:
        notes = GATED_NOTE if run.ci.gate is not None else SCHEDULED_NOTE
        said = "\n\n".join(textwrap.fill(part.format(words=run.words, when=_scheduled_when(run.ci.cadence)), width=95)
                           for part in notes)
        if job.checkout_ref == CALLED_REF:
            said += "\n\n" + textwrap.fill(CALLED_NOTE.format(input=CALL_INPUT), width=95)
        said += _left_out(selection, "")
    elif len(leaves) == 1 and opens_pull_requests(leaves[0].spec):
        said = (textwrap.fill(OPENING_NOTE.format(words=leaves[0].words), width=95)
                + "\n\n" + textwrap.fill(_cadence_note(leaves[0].spec.ci.cadence), width=95))
    elif job.on_takeover == takeover.ONLY:
        said = textwrap.fill(takeover.HISTORY_NOTE, width=95)
    else:
        said = _derived_note(selection, next((leaf.spec.ci.cadence for leaf in leaves if not leaf.spec.after_all), ""))
    if stops:
        said += "\n\n" + textwrap.fill(STOP_NOTE.format(members=", ".join(f"`{w}`" for w in stops)), width=95)
    if phases:
        said += "\n\n" + _phases_note(phases, any(step.kernel_step == REPORT_UPLOAD for step in job.step))
        if logs_command:
            said += "\n\n" + textwrap.fill((LOGS_NOTE if collects is not None else LOGS_ABSENT_NOTE).format(
                command=logs_command, logs=logs), width=95, break_on_hyphens=False)
    note = "\n\n".join(part for part in (machine, *unplaced, gap, said) if part)
    # si#686: a gate's or a scheduled aggregate's job on a runner kind that is a platform cell (`ci: runner:
    # github-macos-arm64`): the cell's arch check, shell and launcher.
    return workflowgen.on_host(workflowgen.Job(
        name=job.key, runs_on=labels[0] if len(labels) == 1 else labels, steps=tuple(steps), note=note, runner=runner,
        prepared=True, python=python, extras=workflowgen._with_runner_env(runner, gated, where),
        checkout_ref=job.checkout_ref), product)


# --- the switch (si#858 command 7) ----------------------------------------------------------------------------


def workflows(manifest: Manifest, data: Mapping[str, object], *, product: str,
              read: "automerge.Reader | None" = None, root: "Path | None" = None,
              start_image: str | None = None) -> tuple[workflowgen.Workflow, ...]:
    """Every workflow `support github workflows` writes or checks: the declared ones, the derived ci.yml, and
    since si#860 a derived ci-nightly.yml, ci-manual.yml and ci-scheduled.yml where a leaf carries that cadence.

    ONE SWITCH RULE (si#860 final review): A DECLARED `workflows:` KEY SWITCHES OFF THE DERIVED WORKFLOW WITH THAT
    KEY, AND ONLY THAT ONE. The release is the one reading of it that differs (si#862, `_with_release`): a declared
    `workflows: release:` adds its jobs to the derived release.yml, and only an `exception:` without jobs switches it off.
    `workflows: ci:` is the product's own push CI, so ci.yml is not derived and nothing else changes; `workflows: ci-nightly:` (and `ci-manual`, `ci-scheduled`) is the product's own cadence file,
    which is the way out `workflowgen._refuse_foreign_files` names for a hand-written one. A switch that took
    the cadence files with it would drop their leaves without a word. Every other product gets the derived
    workflows beside whatever it declares, and `_reject_duplicate_paths` runs over both together, so an entry
    under another key that writes a derived path is refused as two owners of one file (Review Focus 4) rather
    than overwritten by either.

    With ci.yml the product's own, a push leaf's variant key would shape nothing, and is refused
    (`_refuse_variants_nobody_derives`).

    A PRODUCT WITH NO LEAF A MACHINE MAY RUN gets no ci.yml when it declares other workflows: there is something
    to generate, and a refusal would withhold it over a file nobody asked for, so the run says why in one line.
    The cadence workflows are still derived then. With nothing declared, `derive`'s refusal stands, cadence
    leaves or not: the push path would verify nothing (Review Focus 2 of si#860). Where the other workflow is a
    derived release.yml, which asks ci.yml for its verdict, the missing file is refused after all unless the
    product's own ci.yml is on disk under `root` (`releasepipeline.refuse_a_release_no_ci_speaks_for`, si#1234).
    Only that case is told apart, and before deriving, so every other refusal of the derivation still reaches
    the caller.

    si#874: `merge: auto` adds the auto-merge workflow (`automerge.derive`), listening to the CI workflow and every
    gate's workflow as written here, derived or declared, a hand-written one read by `read`
    (`automerge.read_declined` with the product root, handed in by the command body); `workflows: auto-merge:`
    switches it off.

    si#1334: `start_image` is the image every launcher start of a product with a firn model runs
    (`ProductContext.start_image`), None for a product on YAML, whose workflows it leaves as they are. A job that
    starts the launcher then has the image before its first start: the derivations of this module place the step
    themselves (`_logged_in`), because the job's leaves wait for it, and every other job - the release's, the
    site's, a declared one - gets it from the renderer (`workflowgen.Workflow.start_image`).
    """
    from simplon.tasks import automerge  # it builds on this module's Derivation and gates
    reached = start_image if start_image and on_registry_host(start_image) else ""
    declared = _with_release(manifest, data, workflowgen.parse(data), product=product, start_image=reached)
    own = {workflow.key for workflow in declared}
    # si#861: every gate's members are ruled on whoever writes ci.yml, and a gate's file is derived unless the
    # product declares its key (the one switch rule).
    runs = gates(manifest)
    derived_gates = [run for run in runs if _key_of(run.path) not in own]
    # si#1167: the nightlies a derived release.yml runs take its call.
    called = ({run.path for run in nightly_runs(manifest, own)}
              if any(workflow.release and workflow.derived for workflow in declared) else set())
    derivations: list[Derivation] = []
    _refuse_variants_in_owned_gates([run for run in runs if run not in derived_gates], derived_gates)
    matrices = chains(manifest)
    _refuse_chains_nobody_derives(matrices, own)
    _refuse_marks_nobody_reads(manifest, data, own, matrices)
    if KEY in own:
        _refuse_a_takeover_nobody_derives(manifest)
        _refuse_a_main_queue_nobody_derives(manifest)
        _refuse_a_trigger_nobody_derives(manifest)
        _refuse_variants_nobody_derives(manifest, bool(_cadence_groups(manifest, own)),
                                        {member.words for run in runs for member in run.members})
    else:
        push = select(manifest, artifacts=artifactsection.declared(data), data=data)
        if declared and not _runs(push) and not _cells(push) and not any(not m.matrix.cadence for m in matrices):
            gone = {s.words for s in push.skipped}
            behind = [_key_of(run.path) + ".yml" for run in runs if any(m.words in gone for m in run.members)]
            where = f" outside a gate (the gated ones run in {', '.join(behind)})" if behind else ""
            log.info(f"no ci.yml is derived: `ci build` and `ci test` hold no unattended leaf a machine may "
                     f"run{where} - place one with `unattended: true`, or declare `{workflowgen.SECTION}: {KEY}:` "
                     f"yourself")
        else:
            derivations.append(derive(manifest, data))
    derivations += _cadence_derivations(manifest, data, own)
    derivations += [derive_gate(manifest, data, run, called=run.path in called) for run in derived_gates]
    # si#1130: every one of them runs the product, so each logs in where the manifest pins an image on ghcr.io.
    derivations = [_logged_in(_probed(derivation, manifest), manifest, data, reached) for derivation in derivations]
    out = (*declared, *(to_workflow(derivation, manifest, data, product=product) for derivation in derivations))
    # si#995: `website: pages: push` derives pages.yml, unless the product declares `workflows: pages:` itself.
    from simplon.tasks import releasepipeline  # it builds on this module's runner and trigger readers
    releasepipeline.refuse_pages_where_declared(data, own)
    site_model = releasepipeline.derive_pages(manifest, data, {w.key: w for w in out}.get(KEY), read)
    if site_model is not None:
        out = (*out, releasepipeline.pages_workflow(site_model, manifest, data, product=product))
    if merge.declared(data) and automerge.KEY not in own:
        # si#874: the auto-merge workflow listens to the CI workflow and each gate's, whoever writes them.
        keyed = {workflow.key: workflow for workflow in out}
        merging = automerge.derive(manifest, data, keyed.get(KEY),
                                   {_key_of(run.path): keyed[_key_of(run.path)] for run in runs}, read)
        out = (*out, to_workflow(merging, manifest, data, product=product))
    workflowgen._reject_duplicate_paths(out)
    # si#1234: the derived release asks ci.yml's runs by file name, so a workflow must be there, written or on disk
    # under `root`.
    releasepipeline.refuse_a_release_no_ci_speaks_for(out, root)
    if handoffs.declared(data):
        out = tuple(dataclasses.replace(workflow, cached=True) for workflow in out)
    return tuple(dataclasses.replace(workflow, start_image=start_image) for workflow in out) if start_image else out


def _with_release(manifest: Manifest, data: Mapping[str, object], declared: Sequence[workflowgen.Workflow], *,
                  product: str, start_image: str = "") -> tuple[workflowgen.Workflow, ...]:
    """si#862: the declared workflows with the derived release.yml among them, where the manifest has a ReleaseTask.

    `workflows: release:` is the one key the switch rule reads differently: its jobs are ADDED to the derived
    release.yml, beside the `release` job, and only an `exception:` without jobs switches the derivation off (a ReleaseTask
    `ci:` key is then refused as shaping nothing). Jobs rather than a file of their own because PyPI's Trusted
    Publishing is bound to the file name release.yml. Without a ReleaseTask the entry is an ordinary declared
    workflow. The derived file stands where the entry stood, or after the declared ones."""
    from simplon.tasks import releasecells, releasepipeline  # they write their trigger with this module's `_on`
    entry = next((workflow for workflow in declared if workflow.key == workflowgen.RELEASE_KEY), None)
    # An entry of the derived release with a `flow:` is that derivation's to refuse, so it is none of these.
    flows = [workflow.key for workflow in declared if workflow.generated and workflow.flow
             and not (workflow is entry and releasepipeline.release_tasks(manifest))]
    declared = [releasepipeline.started_by_hand(workflow, data) if workflow.key in flows else workflow for workflow in declared]
    # si#786: the rollouts a derived release dispatches once it has published; not one a person starts whole (si#1469).
    rollouts = [workflow for workflow in declared if workflow.key in flows
                and len(workflow.flow) > len(workflowgen.stages_by_hand(workflow, data))]
    # si#1286: or the release per platform, which owns release.yml the same way.
    cells = releasecells.declared(manifest)
    if not releasepipeline.release_tasks(manifest):
        if entry is not None and cells is None:
            releasepipeline.refuse_an_empty_entry(entry)
        if entry is not None and not entry.generated:
            releasecells.refuse_where_declined(manifest, entry)
        releasepipeline.refuse_promotion_limits_nobody_reads(manifest, data, "this manifest declares no ReleaseTask")
        releasepipeline.refuse_tag_leaves_nothing_runs(manifest, data, "this manifest declares no ReleaseTask")
        releasepipeline.refuse_pages_nobody_derives(data, "this manifest declares no ReleaseTask")
        releasepipeline.refuse_untriggered_rollouts(rollouts, "this manifest declares no ReleaseTask")
        if cells is None:
            return tuple(declared)
        return _among(declared, entry, releasecells.to_workflow(
            releasecells.derive(manifest, data, entry, cells,
                                nightlies=_nightlies(manifest, data, declared, start_image)),
            manifest, data, entry, cells, product=product))
    if entry is not None and not entry.generated:
        releasepipeline.refuse_ci_where_declined(manifest, entry)
        why = (f"`{workflowgen.SECTION}: {entry.key}:` is an `{workflowgen.EXCEPTION_KEY}:` without jobs, so the kernel "
               f"derives no release.yml")
        releasepipeline.refuse_promotion_limits_nobody_reads(manifest, data, why)
        releasepipeline.refuse_tag_leaves_nothing_runs(manifest, data, why)
        releasepipeline.refuse_pages_nobody_derives(data, why)
        releasepipeline.refuse_untriggered_rollouts(rollouts, why)
        return tuple(declared)
    releasepipeline.refuse_promotion_limits_nobody_reads(manifest, data)
    releasepipeline.refuse_tag_leaves_nothing_runs(manifest, data)
    release = releasepipeline.to_workflow(
        releasepipeline.derive(manifest, data, entry, rollouts=tuple(w.path for w in rollouts),
                               nightlies=_nightlies(manifest, data, declared, start_image)),
        manifest, data, entry, product=product)
    started = {workflow.key: releasepipeline.started_by_the_release(workflow, release.path) for workflow in rollouts}
    return _among([started.get(workflow.key, workflow) for workflow in declared], entry, release)


def _among(declared: Sequence[workflowgen.Workflow], entry: workflowgen.Workflow | None,
           release: workflowgen.Workflow) -> tuple[workflowgen.Workflow, ...]:
    """The derived release.yml where its entry stood, or after the declared workflows."""
    if entry is None:
        return (*declared, release)
    return tuple(release if workflow.key == entry.key else workflow for workflow in declared)


def _nightlies(manifest: Manifest, data: Mapping[str, object], declared: Sequence[workflowgen.Workflow],
               start_image: str = "") -> tuple[tuple[str, Mapping[str, str]], ...]:
    """si#1167 (Marco, 2026-12-14, option A): the nightlies a derived release runs before it publishes, with the token
    scopes each file's jobs ask for, which the calling job must grant (a called workflow can only lower them)."""
    return tuple((run.path, _called_scopes(manifest, data, run, start_image))
                 for run in nightly_runs(manifest, {workflow.key for workflow in declared}))


def _called_scopes(manifest: Manifest, data: Mapping[str, object], run: GateRun, start_image: str = "") -> dict[str, str]:
    """si#1167: every token scope the nightly of `run` asks for, at workflow and at job level, as `to_workflow` writes
    them - what release.yml's job that runs it must grant, since GitHub lets a called workflow lower its caller's
    scopes and never raise them."""
    from simplon.tasks import releasepipeline  # it builds on this module; `_raised` is the one raising rule
    model = _logged_in(derive_gate(manifest, data, run, called=True), manifest, data, start_image).model
    base = ({p.scope: p.access for p in model.permission} if model.permission
            else dict(workflowgen._WORKFLOW_DEFAULT_PERMISSIONS))
    # si#1389: the job that removes the run's hand-offs, which the renderer adds, asks for this one.
    removes = {"actions": "write"} if handoffs.declared(data) else {}
    # si#1458: and the job that hands the manifest on, which the renderer adds too.
    pulls = {"packages": "read"} if start_image else {}
    return releasepipeline._raised(base, removes, pulls, *({p.scope: p.access for p in job.permission} for job in model.job))


def _refuse_chains_nobody_derives(matrices: Sequence[ChainRun], own: Set[str]) -> None:
    """Refuse an aggregate's matrix axis where the file its matrix job would run in is the product's own
    (si#993): the kernel derives no such file, so the key would shape nothing and the members, which have left
    every other run, would run nowhere. `_refuse_variants_nobody_derives`' DIAGNOSIS, for an aggregate."""
    for run in matrices:
        stem = _key_of(_path_of(run.matrix.cadence))
        if stem in own:
            axis = _axis(run.matrix)
            raise ValueError(
                f"`{run.words}` declares `ci: {axis}:`, and its matrix job would run in {stem}.yml, which the "
                f"manifest declares as its own (`{workflowgen.SECTION}: {stem}:`): the kernel derives no such file, "
                f"so the key would shape nothing and its members would run nowhere. Take `ci: {axis}:` off, give "
                f"it a `cadence:` whose file the kernel derives, or drop `{workflowgen.SECTION}: {stem}:`")


def _refuse_variants_in_owned_gates(owned: Sequence[GateRun], derived: Sequence[GateRun] = ()) -> None:
    """Refuse a member's variant key where its gate's file is the product's own (si#861): the kernel derives no
    such file, so `timeout_minutes:`, `emulates:` or `params:` on a member would shape nothing -
    `_refuse_variants_nobody_derives`'s DIAGNOSIS, in the words of the file the member runs in. An `after_all`
    member also ends the derived runs, which read its keys; and a member of a `derived` gate as well runs in
    that gate's file, which reads them (final review).
    Not built, noted: the mirror case, an `after_all` member's key accepted where every file it ends is the
    product's own. si#1058: the gate's own `synchronize:` is refused there too, for the same reason."""
    read = {member.words for run in derived for member in run.members}
    for run in owned:
        stem = _key_of(run.path)
        if run.ci.gate is not None and run.ci.gate.synchronize is not None:
            # si#1058 review F3: only a derived gate file reads `synchronize:`; the product's own file has its `on:`.
            raise ValueError(
                f"the gate of `{run.words}` declares `synchronize: {str(run.ci.gate.synchronize).lower()}`, and its "
                f"file is the product's own {stem}.yml (`{workflowgen.SECTION}: {stem}:`): the kernel derives no such "
                f"file, and the key would shape nothing in it. Take the key off and write the `on:` in {stem}.yml, or "
                f"drop `{workflowgen.SECTION}: {stem}:` so the kernel derives {stem}.yml and reads it")
        for member in run.members:
            written = [key for key in _VARIANT_KEYS if getattr(member.spec.ci, key) not in ((), {}, None)]
            if written and not member.spec.after_all and member.words not in read:
                raise ValueError(
                    f"'{member.words}' declares `ci: {written[0]}:` and is a member of the gate of `{run.words}`, so "
                    f"it runs in the product's own {stem}.yml (`{workflowgen.SECTION}: {stem}:`): the kernel derives "
                    f"no such file, and the key would shape nothing there. Take the key off, or drop "
                    f"`{workflowgen.SECTION}: {stem}:` so the kernel derives {stem}.yml and reads it")


#: si#860, si#863, si#1018: the `ci:` keys that shape how a leaf runs in a derived workflow, as `_ci_variant` reads
#: them; `cadence` is not one, since it says which derived workflow the leaf is in.
_VARIANT_KEYS = ("python", "platforms", "timeout_minutes", "emulates", "params", "routes", "env")


def _refuse_a_main_queue_nobody_derives(manifest: Manifest) -> None:
    """si#1075 review: `ci: main_queue:` shapes the derived ci.yml's `concurrency:` and nothing else, so with
    `workflows: ci:` declared it would do nothing: a DIAGNOSIS, as a push leaf's variant key there is."""
    if manifest.main_queue:
        raise ValueError(
            f"`ci: main_queue: {manifest.main_queue}` shapes the derived ci.yml, and the manifest declares "
            f"`{workflowgen.SECTION}: {KEY}:`: that file is the product's own, the kernel derives none, and the key "
            f"would do nothing. Take the key off and write the `concurrency:` in your ci.yml, or drop "
            f"`{workflowgen.SECTION}: {KEY}:` so the kernel derives ci.yml and reads it")


def _refuse_a_trigger_nobody_derives(manifest: Manifest) -> None:
    """si#1058: `ci: trigger:` shapes the derived ci.yml's `on:` and `concurrency:` and nothing else, so with
    `workflows: ci:` declared it would do nothing: a DIAGNOSIS, as `ci: main_queue:` there is."""
    if manifest.trigger:
        raise ValueError(
            f"`ci: trigger: {manifest.trigger}` shapes the derived ci.yml, and the manifest declares "
            f"`{workflowgen.SECTION}: {KEY}:`: that file is the product's own, the kernel derives none, and the key "
            f"would do nothing. Take the key off and write the `on:` in your ci.yml, or drop "
            f"`{workflowgen.SECTION}: {KEY}:` so the kernel derives ci.yml and reads it")


def _refuse_a_takeover_nobody_derives(manifest: Manifest) -> None:
    """si#1436: `ci: take_over:` adds jobs to the derived ci.yml and nothing else, so with `workflows: ci:` declared it
    would do nothing: a DIAGNOSIS, as `ci: main_queue:` there is."""
    if manifest.take_over:
        raise ValueError(
            f"`ci: take_over: true` shapes the derived ci.yml, and the manifest declares `{workflowgen.SECTION}: {KEY}:`: "
            f"that file is the product's own, the kernel derives none, and the key would do nothing. Take the key off, or "
            f"drop `{workflowgen.SECTION}: {KEY}:` so the kernel derives ci.yml and reads it")


def _refuse_variants_nobody_derives(manifest: Manifest, cadence_files: bool, gated: Set[str] = frozenset()) -> None:
    """Refuse a push leaf's variant key when ci.yml is the product's own (si#860 final review).

    Such a leaf runs in the product's ci.yml, which the kernel does not write, so `python:`, `platforms:`,
    `timeout_minutes:`, `emulates:` or `params:` (si#863) on it would shape nothing: a DIAGNOSIS, for the reason
    `ci:` on a command no derived CI selects is refused (si#858). A leaf with a `cadence:` is read by its cadence
    file, and an `after_all` leaf without one ends every derived cadence file, so its keys are read wherever one
    is derived. Only leaves a derived CI would run are asked: a skipped or attended leaf is no push leaf of any
    file. A gate member (`gated`, si#861) is no push leaf either: its gate's file reads it, or
    `_refuse_variants_in_owned_gates` rules on it where that file is the product's own.
    """
    for group in _ci_groups(manifest):
        for name, spec in manifest.tasks[group].items():
            if not isinstance(spec, Task) or spec.ci.skip or not spec.unattended or spec.ci.cadence:
                continue
            if (spec.after_all and cadence_files) or _words(group, name) in gated:
                continue
            written = [key for key in _VARIANT_KEYS if getattr(spec.ci, key) not in ((), {}, None)]
            if written:
                raise ValueError(
                    f"'{_words(group, name)}' declares `ci: {written[0]}:` and has no `cadence:`, so it runs in "
                    f"ci.yml, and the manifest declares `{workflowgen.SECTION}: {KEY}:`: that file is the "
                    f"product's own, the kernel derives none, and the key would do nothing. Take the key off, or "
                    f"drop `{workflowgen.SECTION}: {KEY}:` so the kernel derives ci.yml and reads it")
