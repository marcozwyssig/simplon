"""A release per platform, derived into release.yml (si#1286, Marco 2026-12-23).

THE SHAPE. A ReleaseCommand (`releasepipeline`) cuts one tag and publishes from one job. A product whose artifact is
native to its platform and whose version is computed by its own build has neither: each platform builds, tests and
publishes its own files, under a tag nobody knows before the build. So an aggregate under `ci release` with
`ci: { platforms: [...] }` is the release's CELLS: one job per platform that runs the aggregate's members in plan order,
the build ones and the publishing ones. An aggregate with `ci: { cells: [...] }` is a LATER JOB: it runs once, after the
cells, and what its members consume of the named cells' files is handed to it (`handoff.plan`).

WHAT STARTS IT. A dispatch with the platforms and a dry run. `cells` has no default (a macOS minute costs ten Linux
ones, so which platforms run is said each time) and there is no `version`: nothing here checks, cuts or orders
versions, so there is no release line and no "newest" either. The tag is the publishing task's: `tag_from:` on its
`artifacts:` or `assets:` entry reads what the build wrote (`artifactsection.read_tag`).

A DRY RUN publishes nothing because every publishing step is skipped on it. Which one publishes the catalogue says of its
tasks, and a product says of its own (`_refuse_an_unsaid_publish`).

THE COMMIT is the run's own for every job, and the `plan` job is red unless ci.yml is green on it. Every platform of a
version, over however many runs, is started from the commit the person picked.

A RED CELL STOPS NEITHER THE OTHERS NOR WHAT THEY PUBLISHED: `fail-fast` is off, a later job is skipped, and a new run
with that cell alone finishes the release. `derive` builds the generated model (`simplon.model.workflowschema`) and
`to_workflow` turns it into what the renderer writes, as `releasepipeline`'s two do.
"""
from __future__ import annotations

import json
import textwrap
from collections.abc import Mapping, Sequence
from dataclasses import replace
from typing import NamedTuple

from simplon.adapters.github import CI_EVENTS, CI_WORKFLOW
from simplon.manifest import artifactsection, runners, signatures, sources
from simplon.manifest.load import Manifest, release_commands
from simplon.model import task, workflowschema
from simplon.model.command import AggregateCommand, CiMatrix, TaskCommand
from simplon.tasks import asset, cipipeline, releasepipeline, workflowgen

PLAN_JOB = "plan"
CELLS_JOB = "cells"
#: The kernel step of the `plan` job, and its inputs and outputs.
PLAN = "release-cells-plan"
CELLS_INPUT = "cells"
ALL = "all"
ROWS_OUTPUT = "rows"
NAMES_OUTPUT = "names"
PLAN_TIMEOUT_MINUTES = 10

_COMMIT = "${{ github.sha }}"
_NAMES = f"needs.{PLAN_JOB}.outputs.{NAMES_OUTPUT}"
#: One run at a time, whatever it selects, never cancelled in progress: two selections may share a cell, and both may
#: write one release.
_CONCURRENCY: Mapping[str, object] = {"group": "${{ github.workflow }}", "cancel-in-progress": False}
#: The publishing tasks whose tag is their entry's alone. `release:image` has the derived VERSION behind it.
_ENTRY_TAGGED = ("release:artifact", "release:library", asset.COORDINATE)

PLAN_NOTE = """si#1286: this release is per platform. The job decides which of its cells run - the ones the dispatch
named, or `all` - and is red before anything is built when a name is no cell, when none is named, or when {ci} is
not green on this run's commit, which every job below builds. The rows it hands on are the kernel's own, picked by
name; what was typed reaches the script as data, through `env:`."""

CELLS_NOTE = """si#1286: the members of `{words}`, once on each platform the dispatch named, in plan order; a red one stops the
rest of its cell. A publishing step is skipped on a dry run. `fail-fast` is off, so a red cell stops none of the
others and takes back nothing they published: start the release again with that cell alone. {commit} is the
commit these cells build: `release:asset` cuts the tag of a release it creates there."""

LATER_NOTE = """si#1286: the members of `{words}`, once, after every cell is green. It takes files from {cells}
(`ci: cells:`), so it is skipped when the dispatch leaves one of them out; the `plan` job's summary says so."""

LEFT_NOTE = """si#1286: publishing commands of `ci release` no job here runs, because neither the release's cells nor a job after
them plans them: {words}."""


class Planned(NamedTuple):
    """An aggregate of the release per platform: its command words, its `ci:` and its plan's leaves."""

    words: str
    ci: CiMatrix
    leaves: tuple[tuple[str, TaskCommand], ...]

    @property
    def key(self) -> str:
        return self.words.replace(" ", "-")


def _aggregates(manifest: Manifest, key: str) -> list[Planned]:
    """The aggregates under `ci release` whose `ci:` writes `key` (`platforms` or `cells`), in manifest order."""
    return [Planned(words, spec.ci, workflowgen._leaves(manifest, workflowgen.Step(command=words), f"`{words}`"))
            for group, members in manifest.commands.items()
            if group.split(".", 1)[0] == releasepipeline.RELEASE_PHASE and manifest.area_of(group) == "ci"
            for name, spec in members.items() for words in (cipipeline._words(group, name),)
            if isinstance(spec, AggregateCommand) and isinstance(spec.ci, CiMatrix) and getattr(spec.ci, key)]


def declared(manifest: Manifest) -> tuple[Planned, tuple[Planned, ...]] | None:
    """The release's cells and the jobs after them, or None where the manifest declares neither.

    Two refusals are EXPRESSION rules (`_refuse_a_second_release`). The rest are DIAGNOSES: `cells:` with no cells to
    take files from, or naming one the release does not build, is a job that would never run."""
    cells, later = _aggregates(manifest, "platforms"), _aggregates(manifest, "cells")
    if not cells and not later:
        return None
    _refuse_a_second_release(cells, [words for words, _ in release_commands(manifest)])
    if not cells:
        raise ValueError(
            f"'{later[0].words}' declares `ci: cells:`, and no aggregate under `ci release` declares `ci: platforms:`, so "
            f"there are no cells to take files from and the job would never run - declare the release's cells, or take "
            f"`cells:` off")
    release = cells[0]
    for job in later:
        absent = [name for name in job.ci.cells if name not in release.ci.platforms]
        if absent:
            raise ValueError(
                f"'{job.words}' declares `ci: cells:` {', '.join(absent)}, which '{release.words}' does not build (its "
                f"`ci: platforms:` are {', '.join(release.ci.platforms)}), so the job would never run - name cells of "
                f"'{release.words}'")
    for planned, runs in ((release, "in the job of each cell"), *((job, "in one job after the cells") for job in later)):
        releasepipeline.refuse_what_folds(manifest, planned.words, cells=runs)
        _refuse_a_member_that_cannot_run(planned)
        _refuse_an_unsaid_publish(planned)
    return release, tuple(later)


def _refuse_a_second_release(cells: Sequence[Planned], commands: Sequence[str]) -> None:
    """Two releases in one manifest, EXPRESSION rules both (si#1286): each would work by itself, and each derives
    release.yml, whose name is fixed (`releasepipeline._the_release`). Measured before it shipped: no reachable
    manifest declares `ci: platforms:` under `ci release` at all, so none declares it twice or beside a
    ReleaseCommand. Reopens when a product publishes one part per platform and another under one version."""
    if cells and commands:
        raise ValueError(
            f"'{cells[0].words}' declares `ci: platforms:`, a release per platform (si#1286), and '{commands[0]}' is a "
            f"release aggregate (`produces: {{ release: }}`): each derives release.yml, and a file has one owner - keep "
            f"one of the two")
    if len(cells) > 1:
        raise ValueError(
            f"more than one aggregate under `ci release` declares `ci: platforms:` "
            f"({', '.join(repr(each.words) for each in cells)}), and each would derive release.yml (si#1286) - keep one, "
            f"with every platform and every publishing member in it")


def _refuse_a_member_that_cannot_run(planned: Planned) -> None:
    """A member whose step would be skipped or red on every run. DIAGNOSES: one that needs a person, which the release
    would run past, and one whose task needs a value nothing hands it. In a release that is the version, for
    `release:check`, `release:tag` and the `release:github-*` tasks: this one is started without a version."""
    for words, leaf in planned.leaves:
        if leaf.unattended is not True:
            said = "(nothing)" if leaf.unattended is None else str(leaf.unattended).lower()
            raise ValueError(
                f"'{planned.words}': '{words}' cannot run in the release unattended - it declares `unattended: {said}`, "
                f"and a member that is skipped would release past it; declare `unattended: true` or take it out of "
                f"'{planned.words}'")
        # Both readings of "required": the model's (`unbound_required`), and the body's signature, where a `tag` is said.
        signed = [param.name for param in signatures.bindable(task.body_of(leaf, where=f"{planned.words}, '{words}'"))
                  if param.required and param.name not in leaf.with_]
        missing = dict.fromkeys((*cipipeline.unbound_required(cipipeline.Leaf(words, leaf), leaf.with_), *signed))
        if missing:
            raise ValueError(
                f"'{planned.words}': '{words}' runs `{leaf.task}`, which cannot run without "
                f"{', '.join(f'`{name}`' for name in missing)}, and a release per platform is started with no version "
                f"to hand it (si#1286) - bind it with `with:`, or take '{words}' out of '{planned.words}'")


def _the_products_own(leaf: TaskCommand) -> bool:
    """Whether what `leaf` runs is the product's: its own task, or its own line in a toolchain image."""
    return ":" not in leaf.task or leaf.task == "toolchain:run"


def _refuse_an_unsaid_publish(planned: Planned) -> None:
    """si#1286: a product's own command that is handed a token or a secret, and says nothing about publishing. The kernel
    cannot see what it does with them, and a dry run would run it. A DIAGNOSIS: neither reading is right for both kinds,
    a download with the token and a push with it. One that is handed neither needs to say nothing."""
    for words, leaf in planned.leaves:
        if not _the_products_own(leaf) or leaf.publishes_said or not (leaf.token or leaf.env_pass):
            continue
        handed = f"`token: {leaf.token}`" if leaf.token else f"`env: pass:` ({', '.join(leaf.env_pass)})"
        raise ValueError(
            f"'{planned.words}': '{words}' runs `{leaf.task}`, which is handed {handed} and does not say whether it "
            f"publishes, so whether a dry run may run it is not known (si#1286) - write `publishes: false` on it if it "
            f"only reads, or `publishes: true` if it publishes, and a dry run skips it")


def _entry_of(leaf: TaskCommand, data: Mapping[str, object]) -> tuple[str, Mapping[str, object]] | None:
    """Where a publishing leaf's entry stands, `<section>.<name>`, and the entry; None for a leaf that names none."""
    section, entries = ((asset.SECTION, data.get("assets")) if leaf.task == asset.COORDINATE else
                        (artifactsection.SECTION, data.get("artifacts")))
    port = {"release:artifact": "directory", "release:library": "directory", "release:image": "image"}.get(leaf.task, "")
    name = str(next(iter(leaf.consumes.get(port, ())), leaf.with_.get("name", "")))
    entry = entries.get(name) if isinstance(entries, Mapping) else None
    return (f"{section}.{name}", entry) if isinstance(entry, Mapping) else None


def _refuse_a_tag_nobody_says(planned: Planned, data: Mapping[str, object]) -> None:
    """si#1286: a publishing member whose entry has neither `tag:` nor `tag_from:`, and whose command binds none. A
    DIAGNOSIS: this release hands no version, so the step would be red on the real run and skipped on the dry one."""
    for words, leaf in planned.leaves:
        found = _entry_of(leaf, data) if leaf.task in _ENTRY_TAGGED and not leaf.with_.get("tag") else None
        if found is not None and not found[1].get("tag") and not found[1].get("tag_from"):
            raise ValueError(
                f"'{planned.words}': '{words}' publishes `{found[0]}`, which declares neither `tag:` nor `tag_from:`, and "
                f"a release per platform is started with no version to hand it (si#1286) - give the entry `tag_from: "
                f"{{ file:, key: }}` for a tag the build writes, or `tag:` for a constant one")


def _refuse_one_path_for_several(planned: Planned, release: Planned, data: Mapping[str, object]) -> None:
    """si#1286: a kernel task that takes from several cells an artifact the cells make. It reads the artifact at its
    `path:`, and there each cell's lies in a directory of its own. A DIAGNOSIS: it would find nothing. A product's own
    command knows where to look, and what a member before it makes again lies at the `path:`."""
    if len(planned.ci.cells) < 2:
        return
    declared_ones = artifactsection.declared(data)
    made = {name for _, leaf in release.leaves for names in leaf.produces.values() for name in names}
    for words, leaf in planned.leaves:
        for name in (name for names in leaf.consumes.values() for name in names):
            if name in made and not _the_products_own(leaf) and name in declared_ones and declared_ones[name].path:
                raise ValueError(
                    f"'{planned.words}': '{words}' runs `{leaf.task}` on '{name}', and takes it from several cells "
                    f"({', '.join(planned.ci.cells)}): it reads `{declared_ones[name].path}`, and each cell's lies under "
                    f"{workflowgen.CELLS_DIRECTORY}/<cell>/ (si#1286) - let a command of yours make one of them first, "
                    f"under an artifact of its own, or name one cell")
        made -= {name for names in leaf.produces.values() for name in names}


def refuse_where_declined(manifest: Manifest, entry: workflowgen.Workflow) -> None:
    """si#1286: the release's cells beside a `workflows: release:` that is an `exception:` without jobs. A DIAGNOSIS,
    `releasepipeline.refuse_ci_where_declined`'s for the cells: the file is the product's own, so `platforms:` and
    `cells:` would shape nothing."""
    found = declared(manifest)
    if found is None:
        return
    raise ValueError(
        f"'{found[0].words}' declares `ci: platforms:`, the release's cells (si#1286), and `{workflowgen.SECTION}: "
        f"{entry.key}:` is an `{workflowgen.EXCEPTION_KEY}:` without jobs, so the kernel derives no release.yml and the "
        f"key would shape nothing. Take the key off, or drop the `{workflowgen.EXCEPTION_KEY}:` entry")


def _refuse_beside_the_cells(entry: workflowgen.Workflow, words: str, keys: Sequence[str]) -> None:
    """What `workflows: release:` may not say beside the cells: `releasepipeline.refuse_a_second_shape`, and a DIAGNOSIS,
    a job under a derived job's name, of which one would be lost."""
    releasepipeline.refuse_a_second_shape(entry, words, started="a dispatch with the platforms and a dry run",
                                          queued="one run per selection of platforms")
    taken = [job.name for job in entry.jobs if job.name in keys]
    if taken:
        raise ValueError(
            f"workflow '{entry.key}': declares a job '{taken[0]}', the name of a job derived from '{words}' (si#1286) - "
            f"rename yours; it can still `needs: {taken[0]}`")


def _plan_script() -> str:
    """The `plan` job's step. Every input reaches it through `env:` and is compared, never run: a typed name picks one of
    the kernel's own rows or is red. The four answers about ci.yml - not asked, no run, running, red - stay apart."""
    events = " or a ".join(f"`{event}`" for event in CI_EVENTS)
    asks = json.dumps(list(CI_EVENTS))
    return f"""known="$(jq -r 'map(.cell) | join(" ")' <<< "$DECLARED")"
read -r -a asked <<< "$(printf '%s' "$ASKED" | tr ',\\n\\r\\t' '    ')"
if [ "${{#asked[@]}}" = 0 ]; then
  echo "::error::{CELLS_INPUT} names no platform, and which ones to release is not assumed. Name them ($known), or {ALL}"
  exit 1
fi
if [ "${{asked[*]}}" = {ALL} ]; then
  chosen="$known"
else
  chosen="${{asked[*]}}"
  for name in "${{asked[@]}}"; do
    case " $known " in
      *" $name "*) ;;
      *) echo "::error::{CELLS_INPUT} names '$name', which is no platform of this release. They are $known; {ALL} stands alone"
         exit 1 ;;
    esac
  done
fi
if ! runs="$(gh api "repos/$GITHUB_REPOSITORY/actions/workflows/{CI_WORKFLOW}/runs?head_sha=$GITHUB_SHA&per_page=100" \\
    --jq '[.workflow_runs[] | select(.event as $event | {asks} | index($event)) | {{status, conclusion, html_url}}]')"; then
  echo "::error::could not ask GitHub for the {CI_WORKFLOW} runs of $GITHUB_SHA, so whether it is green has no answer. Start the release again"
  exit 1
fi
if [ "$(jq 'any(.conclusion == "success")' <<< "$runs")" != true ]; then
  if [ "$(jq length <<< "$runs")" = 0 ]; then
    echo "::error::no {CI_WORKFLOW} run started by a {events.replace('`', '')} speaks for $GITHUB_SHA: none was found. Start one on this commit, or release from a commit that has one"
  elif [ "$(jq 'any(.status != "completed")' <<< "$runs")" = true ]; then
    echo "::error::{CI_WORKFLOW} is still running on $GITHUB_SHA: $(jq -r 'map(select(.status != "completed"))[0].html_url' <<< "$runs"). Start the release again once it is green"
  else
    echo "::error::{CI_WORKFLOW} is red on $GITHUB_SHA: $(jq -r '.[0] | "\\(.conclusion), \\(.html_url)"' <<< "$runs"). A red commit is not released"
  fi
  exit 1
fi
rows="$(jq -c --arg chosen "$chosen" '($chosen | split(" ")) as $names | map(select(.cell as $cell | $names | index($cell)))' <<< "$DECLARED")"
names="$(jq -c 'map(.cell)' <<< "$rows")"
echo "{ROWS_OUTPUT}=$rows" >> "$GITHUB_OUTPUT"
echo "{NAMES_OUTPUT}=$names" >> "$GITHUB_OUTPUT"
{{
  if [ "$DRY_RUN" = true ]; then echo "**Dry run**: everything is built and checked, nothing is published."; echo; fi
  echo "- **commit**: \\`$GITHUB_SHA\\`, green in {CI_WORKFLOW}"
  jq -r '"- **platforms**: " + join(", ")' <<< "$names"
  jq -r --argjson names "$names" '.[] | (.cells - $names) as $left | "- **\\(.words)**: " + (if $left == [] then "runs after \\(.cells | join(", "))" else "skipped, it takes files from \\($left | join(", ")), which this run leaves out" end)' <<< "$LATER"
  jq -r --argjson names "$names" 'map(select(.cells - $names != []) | .words) | select(. != []) | "- **website**: not built again after this run, because \\(join(", ")) is skipped. If another job published what the site includes, start {releasepipeline.PAGES_KEY}.yml"' <<< "$REFRESH"
}} >> "$GITHUB_STEP_SUMMARY"
"""


def _trigger(release: Planned) -> workflowschema.Trigger:
    return workflowschema.Trigger(event="dispatch", dispatch_input=(
        workflowschema.DispatchInput(
            input_name=CELLS_INPUT, input_type="string", required=True,
            description=f"The platforms to release, separated by spaces: {', '.join(release.ci.platforms)}; or {ALL}"),
        workflowschema.DispatchInput(
            input_name="dry_run", input_type="boolean", required=True, default_value="true",
            description="Rehearse: build and check everything, publish nothing")))


def _steps(planned: Planned, data: Mapping[str, object]) -> list[workflowschema.Step]:
    """The aggregate's leaves as steps: the release job's (`releasepipeline._leaf_step`), handed no version."""
    where = f"release aggregate '{planned.words}'"
    out: list[workflowschema.Step] = []
    for at, (words, leaf) in enumerate(planned.leaves):
        step = releasepipeline._with_registry(releasepipeline._leaf_step(leaf, words, where, versioned=False),
                                              releasepipeline.registry_of(leaf, data))
        out += _tag_read(step, leaf, data)
        out += releasepipeline.rehearsed(step, leaf, [each for _, each in planned.leaves[:at]], where, words)
    return out


def _tag_read(step: workflowschema.Step, leaf: TaskCommand,
              data: Mapping[str, object]) -> tuple[workflowschema.Step, ...]:
    """On a dry run, in the place of a publishing `step` whose entry says `tag_from:`: the tag it would read is there."""
    found = _entry_of(leaf, data) if leaf.publishes and not leaf.with_.get("tag") else None
    spec = artifactsection.tag_from(found[1].get("tag"), found[1].get("tag_from"), found[0]) if found else None
    if spec is None:
        return ()
    return (workflowschema.Step(
        kernel_step=releasepipeline.TAG_FROM, condition=releasepipeline._DRY_RUN, command_words=step.command_words,
        params=tuple(workflowschema.StepParam(param_name=name, param_value=value)
                     for name, value in (("WHERE", spec.where), ("FILE", spec.file), ("KEY", spec.key)))),)


def _env(ci: CiMatrix) -> tuple[workflowschema.RunnerEnv, ...]:
    return (workflowschema.RunnerEnv(env_name=asset.COMMIT_ENV, env_value=_COMMIT),
            *(workflowschema.RunnerEnv(env_name=name, env_value=value) for name, value in ci.env.items()))


def _hosted(kind: str, labels: Sequence[str] = ()) -> workflowschema.Runner:
    return workflowschema.Runner(kind=workflowschema.RUNNER_KINDS[kind],
                                 labels=tuple(labels) or tuple(runners.TABLE[kind].labels))


def derive(manifest: Manifest, data: Mapping[str, object], entry: workflowgen.Workflow | None,
           found: tuple[Planned, tuple[Planned, ...]], *,
           nightlies: Sequence[tuple[str, Mapping[str, str]]] = ()) -> workflowschema.Workflow:
    """release.yml as the model: `plan`, a job per nightly file (si#1167, the complete test before anything is
    published), the cells behind them, the jobs after the cells, and the one that refreshes the website.

    A job's token starts from the entry's `permissions:` (else `contents: read`) and is raised to what the catalogue
    gives its tasks, as the release job's is (si#984). The entry's writes reach only a job with a command of the product's
    own that may need one: it is handed the token or a secret, or it publishes, which with `id-token: write` takes no
    `token:` (the runner hands that scope to every step). Elsewhere the catalogue knows each task's needs.
    `plan` reads, whatever the entry says."""
    release, later = found
    for each in (release, *later):
        _refuse_a_tag_nobody_says(each, data)
    for each in later:
        _refuse_one_path_for_several(each, release, data)
    declared_scopes = entry.extras.get("permissions") if entry is not None else None
    scopes = ({str(k): str(v) for k, v in declared_scopes.items()} if isinstance(declared_scopes, Mapping)
              else dict(workflowgen._WORKFLOW_DEFAULT_PERMISSIONS))

    def token(planned: Planned) -> tuple[workflowschema.Permission, ...]:
        whole = any(_the_products_own(leaf) and (leaf.token == "github" or leaf.publishes or leaf.env_pass)
                    for _, leaf in planned.leaves)
        base = {scope: access if whole or access != "write" else "read" for scope, access in scopes.items()
                if whole or scope != "id-token"}  # which has no `read`
        return releasepipeline._permissions(releasepipeline._raised(
            {"contents": "read", **base}, *(cipipeline.scopes_of(leaf) for _, leaf in planned.leaves)))

    plan = workflowschema.Job(
        key=PLAN_JOB, runner=_hosted("github-ubuntu"), no_checkout=True, starts_no_container=True,
        step=(workflowschema.Step(kernel_step=PLAN, step_id=PLAN_JOB),), timeout_minutes=PLAN_TIMEOUT_MINUTES,
        permission=releasepipeline._permissions({"contents": "read", "actions": "read"}))
    tested = tuple(replace(job, call=replace(job.call, inputs=(workflowschema.StepParam(
        param_name=cipipeline.CALL_INPUT, param_value=_COMMIT),)))
        for job in releasepipeline._nightly_jobs(nightlies, plan) if job.call is not None)
    platforms = release.ci.platforms
    cells = workflowschema.Job(
        key=CELLS_JOB, needs=(plan, *tested), env=_env(release.ci), permission=token(release),
        runner=_hosted("github-ubuntu", tuple(workflowschema.PLATFORMS[cell].label for cell in platforms)),
        matrix=workflowschema.Matrix(platform=platforms, rows_from=f"needs.{PLAN_JOB}.outputs.{ROWS_OUTPUT}"),
        timeout_minutes=release.ci.timeout_minutes or workflowgen.RELEASE_TIMEOUT_MINUTES,
        step=(workflowschema.Step(kernel_step=cipipeline.ARCH_CHECK),
              workflowschema.Step(kernel_step=releasepipeline.PROVISION), *_steps(release, data)))
    jobs = [plan, *tested, cells]
    for planned in later:
        own = planned.ci.runner
        runner, labels = (cipipeline.runner_of(data) if own is None else
                          runners.resolve({"kind": own.kind, "labels": list(own.labels)}, f"'{planned.words}' ci:"))
        workflowgen._refuse_emulates_where_it_cannot_register(runner, planned.ci.emulates, f"'{planned.words}'")
        jobs.append(workflowschema.Job(
            key=planned.key, needs=(plan, cells), env=_env(planned.ci), permission=token(planned),
            takes_cells=planned.ci.cells,
            condition=" && ".join(f"contains(fromJSON({_NAMES}), '{cell}')" for cell in planned.ci.cells),
            runner=workflowschema.Runner(kind=workflowschema.RUNNER_KINDS[runner.kind], labels=labels,
                                         python="" if own is not None else cipipeline.python_of(data)),
            timeout_minutes=planned.ci.timeout_minutes or workflowgen.RELEASE_TIMEOUT_MINUTES,
            step=(*((workflowschema.Step(kernel_step=releasepipeline.EMULATION),) if planned.ci.emulates else ()),
                  workflowschema.Step(kernel_step=releasepipeline.PROVISION),
                  *releasepipeline._prepare(manifest, runner.platform), *_steps(planned, data))))
    jobs += _pages_refresh(manifest, data, entry, jobs[1 + len(tested):])
    if entry is not None:
        _refuse_beside_the_cells(entry, release.words, [job.key for job in jobs])
    return releasepipeline.logged_in(workflowschema.Workflow(
        path=entry.path if entry is not None else f"{workflowgen.DIRECTORY}/{workflowgen.RELEASE_KEY}.yml",
        title=entry.name if entry is not None else workflowgen.RELEASE_KEY, trigger=(_trigger(release),),
        job=tuple(jobs), permission=releasepipeline._permissions(scopes)), manifest, data)


def _pages_refresh(manifest: Manifest, data: Mapping[str, object], entry: workflowgen.Workflow | None,
                   jobs: Sequence[workflowschema.Job]) -> tuple[workflowschema.Job, ...]:
    """si#1223: the job that starts pages.yml once `jobs`, the cells and the ones after them, or a declared job published
    what the website includes; none where nothing does. It needs the cells and every job that publishes an include, so it
    is skipped with one the dispatch left out, which the `plan` job's summary says (`_refresh_waits`), and by a red cell."""
    publishers = releasepipeline.include_publishers(manifest, data, entry, jobs, versioned=False)
    publishing = {publisher.job for publisher in publishers}
    return releasepipeline.refresh_job(
        data, publishers, [job for job in jobs if job.key == CELLS_JOB or job.key in publishing],
        needs_declared=releasepipeline._declared_that_publish(publishers), condition=releasepipeline._NOT_DRY_RUN)


def _refresh_waits(model: workflowschema.Workflow, later: Sequence[Planned]) -> list[dict[str, object]]:
    """The jobs after the cells the website's refresh waits for, with the cells each takes, for the summary."""
    waits = {need.key for job in model.job if job.key == releasepipeline.REFRESH_JOB for need in job.needs}
    return [{"words": each.words, "cells": list(each.ci.cells)} for each in later if each.key in waits]


def _secrets_check(model: workflowschema.Workflow) -> tuple[workflowgen.Step, ...]:
    """si#836's check of every secret an `env: pass:` step is handed, in `plan`: red before a cell costs a minute."""
    needed: dict[str, list[str]] = {}
    for step in (step for job in model.job for step in job.step if releasepipeline._runs_the_product(step)):
        for env in step.env:
            if releasepipeline._is_passed_secret(env):
                needed.setdefault(env.env_name, []).append(step.command_words)
    return (releasepipeline._pass_secrets_check(needed),) if needed else ()


def _left(manifest: Manifest, planned: Sequence[Planned]) -> str:
    """The note naming each publishing command of `ci release` no derived job runs, "" for none: such a command publishes
    nothing here, and nothing else would say so."""
    run = {words for each in planned for words, _ in each.leaves}
    left = [words for group, members in manifest.commands.items()
            if group.split(".", 1)[0] == releasepipeline.RELEASE_PHASE and manifest.area_of(group) == "ci"
            for name, spec in members.items() for words in (cipipeline._words(group, name),)
            if isinstance(spec, TaskCommand) and spec.publishes and words not in run]
    return LEFT_NOTE.format(words=", ".join(f"`{words}`" for words in left)) if left else ""


def _plan_job(model: workflowschema.Workflow, release: Planned, later: Sequence[Planned], product: str,
              left: str) -> workflowgen.Job:
    """The `plan` job as the renderer's: the secrets check and one verbatim step, no checkout and no container."""
    job = model.job[0]
    decide = workflowgen.Step(verbatim={
        "name": "Choose the platforms, and ask whether this commit is green", "id": job.step[0].step_id, "shell": "bash",
        "env": {"GH_TOKEN": "${{ github.token }}", "ASKED": f"${{{{ inputs.{CELLS_INPUT} }}}}",
                "DRY_RUN": "${{ inputs.dry_run }}",
                "DECLARED": json.dumps(cipipeline.rows(release.ci.platforms, product)),
                "LATER": json.dumps([{"words": each.words, "cells": list(each.ci.cells)} for each in later]),
                "REFRESH": json.dumps(_refresh_waits(model, later))},
        "run": _plan_script()})
    extras: dict[str, object] = {
        "timeout-minutes": job.timeout_minutes, "permissions": {p.scope: p.access for p in job.permission},
        "outputs": {name: f"${{{{ steps.{job.step[0].step_id}.outputs.{name} }}}}" for name in (ROWS_OUTPUT, NAMES_OUTPUT)}}
    return workflowgen.Job(name=job.key, runs_on=job.runner.labels[0], steps=(*_secrets_check(model), decide),
                           checkout=False, reap=False, prepared=True, extras=extras,
                           runner=runners.TABLE["github-ubuntu"],
                           note="\n\n".join(part for part in (PLAN_NOTE.format(ci=CI_WORKFLOW), left) if part))


def to_workflow(model: workflowschema.Workflow, manifest: Manifest, data: Mapping[str, object],
                entry: workflowgen.Workflow | None, found: tuple[Planned, tuple[Planned, ...]], *,
                product: str) -> workflowgen.Workflow:
    """The model as the `workflowgen.Workflow` the renderer writes, the entry's own jobs after the derived ones.
    `release` is set, so ci.yml is held to exist (si#1234) and a `token: app` leaf's secrets are asked for in `plan`."""
    release, later = found
    base = entry if entry is not None else workflowgen.Workflow(key=workflowgen.RELEASE_KEY, path=model.path,
                                                               sources=sources.declared(data))
    notes = {CELLS_JOB: CELLS_NOTE.format(words=release.words, commit=asset.COMMIT_ENV)
             + ("\n\n" + textwrap.fill(" ".join(cipipeline.UNPREPARED_NOTE.split()), width=95) if manifest.prepare else ""),
             **{each.key: LATER_NOTE.format(words=each.words, cells=", ".join(each.ci.cells)) for each in later}}
    emulates = {each.key: each.ci.emulates for each in later}
    jobs = [_plan_job(model, release, later, product, _left(manifest, (release, *later)))]
    for job in model.job[1:]:
        if job.call is not None:
            jobs.append(releasepipeline._call_job(job))
            continue
        made = releasepipeline._to_job(job, manifest, data, None, product=product, emulates=emulates.get(job.key, ()))
        # GitHub titles a matrix job with every value of its row; the platform is what tells the cells apart.
        title = {"name": f"{CELLS_JOB} (${{{{ matrix.cell }}}})"} if job.key == CELLS_JOB else {}
        jobs.append(replace(made, note=notes.get(job.key, made.note), extras={**title, **made.extras}))
    extras = {"permissions": {p.scope: p.access for p in model.permission}, "concurrency": dict(_CONCURRENCY),
              **{key: value for key, value in base.extras.items() if key != "permissions"}}
    return replace(base, name=model.title, path=model.path, on=cipipeline._on(model.trigger), extras=extras,
                   jobs=(*jobs, *base.jobs), release=release.words, derived=True)
