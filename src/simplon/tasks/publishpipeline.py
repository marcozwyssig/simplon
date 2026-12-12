"""The publish workflow of a commit that is not a release (si#994), derived through the firn workflow model.

WHAT IT IS (Marco, 2026-12-08, option A). An aggregate under `ci: release:` that names no release bundle and
declares `ci: { publish: [push, dispatch] }` gets a workflow file of its own, named after the aggregate
(`release publish` -> publish.yml). Several may exist, one file each, so no rule has to keep them to one.

- `push`: `workflow_run` on the CI workflow, completed. The jobs run only for a green run on the default branch
  started by a push or a dispatch (si#899: the auto-merge path, `CI_EVENTS`), and check out the commit that run
  verified, not the branch's head, which may have moved.
- `dispatch`: `workflow_dispatch` with an optional `tag` input, which reaches the steps through `env:` only
  (si#488). The `artifacts` job first asks GitHub for a green CI run of the commit on the default branch,
  started by a push or a dispatch (si#899, `CI_EVENTS`): the CI half of `release:check`.

THE TAG. `sha-<7>` of the published commit (Marco: one spelling, no `tag:` key), or the dispatch's `tag`.
A step of each job derives it, refusing what no registry takes, and every leaf that takes `tag` unpinned gets
it as `$PUBLISH_TAG` in its step's `env:`, as `passes: [tag]` hands it on the command line.

THE JOBS are the release's (si#789, si#916), with the tag coming from here instead of a version:
`artifacts` runs the CI producers of what the plan consumes (`releasepipeline._on_tag`) and the plan's
leaves that publish nothing, then one job per publishing leaf, named after its command, with `contents:
read` and the scopes the catalogue gives its task. Nothing is cut and nothing is rehearsed: there is no
version and no dry run. The bytes are built, tested and published in one run under one tag (si#938), and a
second tag of the same bytes is `release:image`'s `also:`.

A leaf a publish aggregate plans is not taken out of release.yml's promotions (Marco, 2026-12-08). Reopens
when a product with a ReleaseCommand declares a publish aggregate.

Every refusal here is a DIAGNOSIS: each names a workflow that would publish nothing, hand a leaf no tag,
wait for a CI workflow that does not exist, stop at a leaf nobody may run unattended, or write a file
another declaration owns.
"""
from __future__ import annotations

import textwrap
from collections.abc import Mapping, Sequence
from dataclasses import replace

from simplon.adapters.github import CI_EVENTS
from simplon.manifest import runners, sources
from simplon.manifest.load import Manifest, on_tag_alone
from simplon.model import artifactschema, workflowschema
from simplon.model.command import AggregateCommand, CiPublish, Command, EnvValue, ReleaseCommand, TaskCommand
from simplon.tasks import cipipeline, releasepipeline, workflowgen

#: The `ci:` triggers, as `load.PUBLISH_TRIGGERS` reads them.
PUSH = "push"
DISPATCH = "dispatch"

#: The variables every job of a publish workflow carries: the commit it publishes, the dispatch's `tag` input
#: (only through `env:`, si#488), and the tag the `publish-tag` step derives from the two.
SHA_ENV = "PUBLISH_SHA"
INPUT_ENV = "PUBLISH_INPUT"
TAG_ENV = "PUBLISH_TAG"
_SHA = "${{ github.event.workflow_run.head_sha || github.sha }}"

#: The kernel steps of a publish workflow, in the model as `Step.kernel_step` and written by `to_workflow`.
PUBLISH_TAG = "publish-tag"
CI_GREEN = "ci-green"
#: Where a command step reads the tag from: the `publish-tag` step's output, in the step's own `env:`.
_TAG_VALUE = workflowschema.RunnerEnv(env_name="PUBLISH_TAG", env_value=f"${{{{ steps.{PUBLISH_TAG}.outputs.tag }}}}")

#: One publish per workflow at a time, never cancelled in progress; a newer pending run replaces an older one,
#: so the last tag set is the newest commit's. Per file, because two publish workflows in one group would drop
#: each other's pending runs.
CONCURRENCY = "publish-{key}"

TAG_SCRIPT = """tag="${PUBLISH_INPUT:-sha-${PUBLISH_SHA:0:7}}"
if [[ ! "$tag" =~ ^[A-Za-z0-9_][A-Za-z0-9._-]{0,127}$ ]]; then
  echo "::error::the tag input is no tag a registry takes (letters, digits, _ . -, at most 128, not starting with . or -)"
  exit 1
fi
echo "tag=$tag" >> "$GITHUB_OUTPUT"
echo "publishing $PUBLISH_SHA as $tag"
"""

TAG_NOTE = """si#994: the tag this run publishes under: the dispatch's `tag` input, else `sha-<7>` of the
commit, as this step's output `tag`, which each command step below reads as `$PUBLISH_TAG` in its own
`env:`. Checked against what a registry takes before it reaches `$GITHUB_OUTPUT`, so an input cannot add a
line of its own there."""

CI_GREEN_NOTE = """si#994, on a DISPATCH only: the CI half of `release:check`. A commit is published once a CI run
of a push of it to {branch} is green; a run started by `workflow_run` was started by exactly that. A failed
question is red, never "no run"."""

ARTIFACTS_NOTE = """si#994: what the publishing jobs consume, built and tested in this run under `$PUBLISH_TAG`:
the CI producers of what `{words}` publishes, and the leaves it plans that publish nothing. The suite and
the other gates do not run again: the green CI run is their evidence. {started}"""
PUSH_STARTED = ("Started by a green CI run of a push to `{branch}` (the job's `if:`), on the commit that run "
                "verified.")
DISPATCH_STARTED = "Started by hand, on the dispatched commit."
BOTH_STARTED = ("Started by a green CI run of a push to `{branch}` (the job's `if:`), on the commit that run "
                "verified, or by hand on the dispatched commit.")

PROMOTION_NOTE = """si#994: `{words}` publishes what `artifacts` built, in a job of its own (si#916's shape). It
waits for {waits}, so what it publishes is handed over and a rerun publishes the same bytes. Its token scopes
are its task's (the catalogue's) beside `contents: read`. A red publish is rerun with "Re-run failed jobs",
which reruns this job alone on what was handed over."""


def triggers_of(spec: Command) -> tuple[str, ...]:
    """The triggers an aggregate's `ci: { publish: }` names (si#994), () when its `ci:` is no `CiPublish`."""
    ci = spec.ci if isinstance(spec, AggregateCommand) else None
    return ci.publish if isinstance(ci, CiPublish) else ()


def publish_commands(manifest: Manifest) -> tuple[tuple[str, AggregateCommand], ...]:
    """Every aggregate that declares `ci: { publish: }`, as `(<command words>, spec)`, in manifest order."""
    return tuple((cipipeline._words(group, name), spec) for group, members in manifest.commands.items()
                 for name, spec in members.items()
                 if isinstance(spec, AggregateCommand) and not isinstance(spec, ReleaseCommand) and triggers_of(spec))


def key_of(words: str) -> str:
    """The workflow key, and file stem, of a publish aggregate: its command's last word."""
    return words.rsplit(" ", 1)[-1]


def refuse_declared(words: str, declared: Sequence[workflowgen.Workflow]) -> None:
    """A `workflows:` entry under the key the publish workflow of `words` is derived under. A DIAGNOSIS (Marco,
    2026-12-08): one file has one owner, and the declared entry, hand-written or not, would be overwritten by
    the derivation or overwrite it."""
    key = key_of(words)
    for entry in declared:
        if entry.key == key:
            said = (f"is an Exception the kernel does not generate ({entry.exception})" if not entry.generated
                    else "is declared there")
            raise ValueError(
                f"aggregate '{words}' declares `ci: publish:`, so the kernel derives {key}.yml for it, and "
                f"`{workflowgen.SECTION}: {key}:` {said} - one file has one owner: take the `{workflowgen.SECTION}: "
                f"{key}:` entry out and let the kernel derive it, or take `ci: publish:` off the aggregate")


def _refuse_tag_alone_producers(left: Sequence[releasepipeline.LeftOut], where: str) -> None:
    """si#1098 (Marco, 2026-12-11): a leaf on the tag alone runs in release.yml only, never in a publish run
    (`releasepipeline._on_tag`). What the publish consumes, nothing in its run builds, no `registry:` holds and such a
    leaf produces is refused, naming the leaf: the consuming step would fail on a missing file, which `handoff.plan`
    refuses later without saying that the producer runs on the tag alone. A DIAGNOSIS."""
    for item in left:
        tagged = [words for words, reason in item.producers if releasepipeline.TAG_ALONE in reason]
        if tagged and not item.registry:
            raise ValueError(
                f"{where} consumes '{item.artifact}' ({', '.join(repr(c) for c in item.consumers)}), and nothing in "
                f"the publish run builds it: '{tagged[0]}' produces it and runs on the tag alone (`ci: {{ skip: }}` "
                f"with `cadence: tag`), in release.yml, never in a publish run - the step would fail on a missing "
                f"file. Let a producer of it run per push, or give it a `registry:` it is fetched from")


def derive(manifest: Manifest, data: Mapping[str, object], words: str, spec: AggregateCommand,
           ci: workflowgen.Workflow | None, ci_name: str) -> workflowschema.Workflow:
    """The publish workflow of the aggregate `words` as the model. `ci` is the product's CI workflow, derived or
    declared, and `ci_name` its `name:`, which `workflow_run` listens to; None when there is none."""
    where = f"publish aggregate '{words}'"
    key = key_of(words)
    if ci is None:
        raise ValueError(
            f"{where} declares `ci: publish:`, and the product has no CI workflow - none is derived (no unattended "
            f"leaf under `ci build` or `ci test`) and none is declared under `{workflowgen.SECTION}: "
            f"{cipipeline.KEY}:` - so nothing says the commit is green and a push publish would never start. "
            f"Place a CI leaf, or declare your CI workflow")
    if "tag" not in spec.passes:
        raise ValueError(
            f"{where} passes no `tag`, so the publish tag (`sha-<7>`, or the dispatch's) would reach no command - "
            f"add `passes: [tag]` to the aggregate")
    leaves = workflowgen._leaves(manifest, workflowgen.Step(command=words), where)
    for line, leaf in leaves:
        if isinstance(leaf, TaskCommand) and on_tag_alone(leaf.ci):
            # si#1098 review: planned here, the leaf would run in this workflow on every green push, which its
            # `cadence: tag` says it does not. The two say opposite things, so neither is chosen silently.
            raise ValueError(
                f"{where} plans '{line}', which declares `ci: {{ skip: }}` with `cadence: tag`: it runs on the tag "
                f"alone, in release.yml, and a publish run may start on every green push - the two contradict. Take "
                f"'{line}' out of '{words}', or drop `cadence: tag` from it")
        workflowgen.require_unattended(leaf, line, where)
        if leaf.unattended is not True:
            raise ValueError(
                f"{where}: '{line}' cannot run in the publish workflow unattended - it declares `unattended: "
                f"false`, and a publish that skipped it would publish past it; take it out of '{words}'")
    publishing = [(line, leaf) for line, leaf in leaves if leaf.publishes]
    if not publishing:
        raise ValueError(
            f"{where} declares `ci: publish:` and plans no leaf whose task publishes, so the derived {key}.yml "
            f"would publish nothing - plan the publishing commands (a `release:image` leaf, say), or take "
            f"`ci: publish:` off")
    runner, labels = cipipeline.runner_of(data)
    machine = workflowschema.Runner(kind=workflowschema.RUNNER_KINDS[runner.kind], labels=labels,
                                    python=cipipeline.python_of(data))
    triggers = triggers_of(spec)
    env = (workflowschema.RunnerEnv(env_name=SHA_ENV, env_value=_SHA),
           *((workflowschema.RunnerEnv(env_name=INPUT_ENV, env_value="${{ inputs.tag }}"),)
             if DISPATCH in triggers else ()))
    ref = _SHA if PUSH in triggers else ""
    branch = workflowgen.DEFAULT_BRANCH
    # si#899 (Marco, 2026-12-12): the events `release check` accepts (`CI_EVENTS`), so the kernel gives one answer to
    # "is this commit green": a run of a push, or the dispatch an auto-merge leaves on the default branch.
    events = " || ".join(f"github.event.workflow_run.event == '{event}'" for event in CI_EVENTS)
    pushed = (f"github.event.workflow_run.conclusion == 'success' && ({events}) "
              f"&& github.event.workflow_run.head_branch == '{branch}'")
    condition = (pushed if triggers == (PUSH,) else
                 f"github.event_name == 'workflow_dispatch' || ({pushed})" if PUSH in triggers else "")

    producers, left = releasepipeline._on_tag(manifest, data, (workflowgen.Step(command=words),), key)
    _refuse_tag_alone_producers(left, where)
    built_where = f"publish job '{releasepipeline.ARTIFACTS_JOB}'"
    steps: list[workflowschema.Step] = []
    if DISPATCH in triggers:
        steps.append(workflowschema.Step(
            kernel_step=CI_GREEN, condition="github.event_name == 'workflow_dispatch'",
            params=(workflowschema.StepParam(param_name="workflow", param_value=ci.path.rsplit("/", 1)[-1]),)))
    # F5 (si#992 beside si#1029): `ci: prepare:` holds every derived job that runs a command, a publish's too.
    steps += [workflowschema.Step(kernel_step=releasepipeline.PROVISION), *releasepipeline._prepare(manifest),
              workflowschema.Step(kernel_step=PUBLISH_TAG)]
    for producer in producers:
        step = releasepipeline._leaf_step(producer.spec, producer.words, built_where, TAG_ENV)
        releasepipeline._refuse_unbound_on_tag(producer, step, built_where)
        steps.append(_tagged(step))
    run = {producer.words for producer in producers}
    steps += [_tagged(releasepipeline._leaf_step(leaf, line, built_where, TAG_ENV))
              for line, leaf in leaves if not leaf.publishes and line not in run]
    scopes = {"contents": "read", **({"actions": "read"} if DISPATCH in triggers else {})}
    artifacts = workflowschema.Job(
        key=releasepipeline.ARTIFACTS_JOB, runner=machine, step=tuple(steps), condition=condition,
        timeout_minutes=workflowgen.RELEASE_TIMEOUT_MINUTES, permission=releasepipeline._permissions(scopes),
        env=env, checkout_ref=ref)
    return workflowschema.Workflow(
        path=f"{workflowgen.DIRECTORY}/{key}.yml", title=key,
        trigger=(*((workflowschema.Trigger(event="workflow_run", workflows=(ci_name,), types=("completed",)),)
                   if PUSH in triggers else ()),
                 *((workflowschema.Trigger(event="dispatch", dispatch_input=(workflowschema.DispatchInput(
                     input_name="tag", description="The tag to publish under; empty is sha-<7> of the commit",
                     input_type="string", required=False),)),) if DISPATCH in triggers else ())),
        job=(artifacts, *_promotion_jobs(manifest, words, publishing, artifacts, producers, leaves)),
        permission=releasepipeline._permissions({"contents": "read"}))


def _promotion_jobs(manifest: Manifest, words: str, publishing: Sequence[tuple[str, TaskCommand]],
                    artifacts: workflowschema.Job, producers: Sequence[cipipeline.Leaf],
                    leaves: Sequence[tuple[str, TaskCommand]]) -> tuple[workflowschema.Job, ...]:
    """One job per publishing leaf, named after its command, on the artifacts job's machine: the launcher
    provisioned with no token, the tag named, then the leaf. It needs `artifacts` and every earlier publishing
    job that produces what it consumes. Its time limit is the leaf's `ci: { timeout_minutes: }` where written
    (si#1064, as a release's promotion job's), else the artifacts job's. A name taken twice, or `artifacts`, is
    refused: GitHub keeps one."""
    jobs: list[workflowschema.Job] = []
    made: dict[str, list[workflowschema.Job]] = {}
    for line, leaf in publishing:
        key = releasepipeline._job_key(cipipeline.Leaf(line, leaf))
        if key == artifacts.key or any(job.key == key for job in jobs):
            raise ValueError(
                f"publish aggregate '{words}': '{line}' publishes, so the kernel derives a job '{key}' for it, and "
                f"the workflow already has a job of that name - rename the command")
        where = f"publish job '{key}'"
        real = replace(releasepipeline._leaf_step(leaf, line, where, TAG_ENV), condition="")
        releasepipeline._refuse_unbound_on_tag(cipipeline.Leaf(line, leaf), real, where)
        consumed = [artifact for names in leaf.consumes.values() for artifact in names]
        needs = [artifacts, *{job.key: job for artifact in consumed for job in made.get(artifact, ())}.values()]
        job = workflowschema.Job(
            key=key, runner=artifacts.runner, needs=tuple(needs), condition=artifacts.condition,
            timeout_minutes=leaf.ci.timeout_minutes or artifacts.timeout_minutes,
            step=(workflowschema.Step(kernel_step=releasepipeline.PROVISION), *releasepipeline._prepare(manifest),
                  workflowschema.Step(kernel_step=PUBLISH_TAG), _tagged(real)),
            permission=releasepipeline._permissions({"contents": "read",
                                                     **artifactschema.PERMISSIONS.get(leaf.task, {})}),
            env=artifacts.env, checkout_ref=artifacts.checkout_ref)
        jobs.append(job)
        for names in leaf.produces.values():
            for artifact in names:
                made.setdefault(artifact, []).append(job)
    return tuple(jobs)


def to_workflow(model: workflowschema.Workflow, words: str, data: Mapping[str, object], *,
                product: str) -> workflowgen.Workflow:
    """The model as the `workflowgen.Workflow` the renderer writes: its triggers, `contents: read`, the
    never-cancelled concurrency, and each job with its kernel steps written out."""
    key = key_of(words)
    jobs = tuple(_to_job(job, words, model, product=product) for job in model.job)
    return workflowgen.Workflow(
        key=key, path=model.path, name=model.title, on=cipipeline._on(model.trigger),
        extras={"permissions": {p.scope: p.access for p in model.permission},
                "concurrency": {"group": CONCURRENCY.format(key=key), "cancel-in-progress": False}},
        jobs=jobs, derived=True, sources=sources.declared(data))


def _to_job(job: workflowschema.Job, words: str, model: workflowschema.Workflow, *, product: str) -> workflowgen.Job:
    """One model job as the renderer's job, as `releasepipeline._to_job` writes a release job."""
    steps: list[workflowgen.Step] = []
    for at, step in enumerate(job.step):
        if step.kernel_step == releasepipeline.PROVISION:
            steps.append(workflowgen.Step(verbatim={"name": "Provision the launcher before any step holds a token",
                                                    "run": f"{workflowgen.launcher(product)} help"},
                                          note=releasepipeline.PROVISION_NOTE))
        elif step.kernel_step == PUBLISH_TAG:
            steps.append(workflowgen.Step(verbatim={"id": PUBLISH_TAG, "name": "Name the tag this run publishes under",
                                                    "run": TAG_SCRIPT}, note=TAG_NOTE))
        elif step.kernel_step == releasepipeline.PREPARE:
            first = not any(other.kernel_step == releasepipeline.PREPARE for other in job.step[:at])
            steps.append(workflowgen.Step(command=next(p.param_value for p in step.params
                                                       if p.param_name == releasepipeline.PREPARE_PARAM),
                                          note=releasepipeline.PREPARE_NOTE if first else ""))
        elif step.kernel_step == CI_GREEN:
            workflow = next(p.param_value for p in step.params if p.param_name == "workflow")
            steps.append(workflowgen.Step(
                verbatim={"name": f"The commit has a green {workflow} run of a push to {workflowgen.DEFAULT_BRANCH}",
                          "if": step.condition, "env": {"GH_TOKEN": "${{ secrets.GITHUB_TOKEN }}"},
                          "run": _ci_green_script(workflow)},
                note=CI_GREEN_NOTE.format(branch=workflowgen.DEFAULT_BRANCH)))
        else:
            modifiers: dict[str, object] = {"id": step.step_id} if step.step_id else {}
            if step.condition:
                modifiers["if"] = step.condition
            if step.env:
                modifiers["env"] = {env.env_name: env.env_value for env in step.env}
            params = {param.param_name: EnvValue(param.param_env) if param.param_env
                      else param.param_value for param in step.params}
            steps.append(workflowgen.Step(command=step.command_words, modifiers=modifiers, params=params))
    kind = next(name for name, known in workflowschema.RUNNER_KINDS.items() if known is job.runner.kind)
    runner = runners.TABLE[kind]
    labels = job.runner.labels
    extras: dict[str, object] = {}
    if job.needs:
        needs = [need.key for need in job.needs]
        extras["needs"] = needs[0] if len(needs) == 1 else needs
    if job.condition:
        extras["if"] = job.condition
    if job.permission:
        extras["permissions"] = {p.scope: p.access for p in job.permission}
    if job.timeout_minutes is not None:
        extras["timeout-minutes"] = job.timeout_minutes
    job_env = {**{env.env_name: env.env_value for env in job.env}, **runner.env}
    if job_env:
        extras["env"] = job_env
    if job.key == releasepipeline.ARTIFACTS_JOB:
        triggers = {trigger.event for trigger in model.trigger}
        started = (BOTH_STARTED if len(triggers) == 2 else PUSH_STARTED if "workflow_run" in triggers
                   else DISPATCH_STARTED).format(branch=workflowgen.DEFAULT_BRANCH)
        note = ARTIFACTS_NOTE.format(words=words, started=started)
    else:
        command = next(step.command_words for step in job.step if step.command is not None)
        note = PROMOTION_NOTE.format(words=command, waits=" and ".join(f"`{need.key}`" for need in job.needs))
    return workflowgen.Job(name=job.key, runs_on=labels[0] if len(labels) == 1 else labels, steps=tuple(steps),
                           python=job.runner.python, runner=runner, note=_wrapped(note), extras=extras,
                           checkout_ref=job.checkout_ref)


def _ci_green_script(workflow: str) -> str:
    """The dispatch's check that the commit has a green CI run on the default branch, started by one of
    `CI_EVENTS` - the question `release check` asks (si#899). One count per event, since the API filters by one
    event a query; each answer must be a count, and a failed question, or an answer that is no count, is red
    and says so."""
    branch = workflowgen.DEFAULT_BRANCH
    events = " ".join(CI_EVENTS)
    said = " or ".join(CI_EVENTS)
    return (f"total=0\n"
            f"for event in {events}; do\n"
            f'  count="$(gh api "repos/$GITHUB_REPOSITORY/actions/workflows/{workflow}/runs?head_sha=$PUBLISH_SHA'
            f'&event=$event&status=success&branch={branch}" --jq .total_count)" || {{\n'
            f'    echo "::error::could not ask GitHub for the {workflow} runs of $PUBLISH_SHA: no verdict, so '
            f'nothing is published"\n'
            f"    exit 1\n"
            f"  }}\n"
            f'  case "$count" in\n'
            f"    ''|*[!0-9]*) echo \"::error::GitHub answered '$count' for the {workflow} runs of $PUBLISH_SHA, "
            f'which is no count: no verdict"; exit 1 ;;\n'
            f"  esac\n"
            f"  total=$((total + count))\n"
            f"done\n"
            f'if [ "$total" -eq 0 ]; then\n'
            f'  echo "::error::$PUBLISH_SHA has no green {workflow} run on {branch} started by a {said}: push it '
            f'to {branch}, let CI pass, then dispatch again"\n'
            f"  exit 1\n"
            f"fi\n"
            f'echo "$PUBLISH_SHA has $total green {workflow} run(s) on {branch}"\n')


def _tagged(step: workflowschema.Step) -> workflowschema.Step:
    """A command step with `$PUBLISH_TAG` in its own `env:`, where a parameter reads it."""
    if not any(param.param_env == TAG_ENV for param in step.params):
        return step
    return replace(step, env=(*step.env, _TAG_VALUE))


def _wrapped(text: str) -> str:
    return "\n".join(textwrap.wrap(text.replace("\n", " "), 104, break_on_hyphens=False))
