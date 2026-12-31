"""The verb that makes the workflow generator addressable (si#40), beside `tasks:generate`.

DELIBERATELY THE SAME SHAPE AS `tasks:generate`, down to `--check` returning 1. That is not imitation for
its own sake: the generated files are COMMITTED rather than conjured at run time - the whole point of the
exercise is that a workflow stays greppable, diffable and reviewable - so the manifest and the file can
disagree, and one command has to serve both the pre-commit hook and the CI step that notices. A second
entry point for the gate would be a second thing to remember.

`--check` IS THE VALUE HERE, more than the generating is. A CLI module that has drifted from its manifest
is caught the moment somebody runs a command it no longer registers. A workflow that has drifted is
caught by nothing at all: it runs, it goes green, and it tests whatever it happens to say. That is not
hypothetical - agile-cockpit kept three assertions pointed at a `.gitlab-ci.yml` nothing had executed for
months, and the assertions passed the whole time.

A KERNEL MECHANISM under netctl#1280's rule: nothing here knows a product. The repo root, the manifest
and its filename arrive through `simplon.manifest.context.current()`, and everything that is genuinely the
product's - runner images, triggers, permissions, schedules, secrets - is data in its own manifest
section. What the kernel contributes is the step SEQUENCE, which was already in the manifest, and the
invariants a product should not have to remember.
"""
from __future__ import annotations

import functools
from collections.abc import Mapping
from pathlib import Path

from simplon.manifest import artifactsection, context
from simplon.kernel import log
from simplon.tasks import automerge, cipipeline, junitsummary, runreport, workflowgen


def assemble(manifest, data: Mapping, *, product: str, root: Path,
             start_image: str | None = None) -> tuple[workflowgen.Workflow, ...]:
    """The workflows the verb writes: declared entries plus the derived ci.yml and cadence files, with a
    hand-written trigger workflow read from its file under `root`. One function, so the verb and the own-workflow
    test gate (si#863) cannot assemble different sets.

    The reader is handed on as a `partial`, not called inside a lambda: its refusals are decided by a file on
    disk, and the refusal census follows calls, so a call here would count them (it did, five of them)."""
    return cipipeline.workflows(manifest, data, product=product,
                                read=functools.partial(automerge.read_declined, root=root), root=root,
                                start_image=start_image)


def generate(check: bool = False) -> int:
    """Regenerate the product's GitHub workflows from its manifest; `--check` reports drift, writes nothing.

    `--check` returns 1 when a generated workflow disagrees with the manifest, and ALSO when the workflows
    directory holds a file no manifest entry names. The second case is the one si#40 was raised for: a
    workflow nobody generates and nobody declares is indistinguishable, from the directory, from one
    somebody maintains - and the way it goes wrong is that it keeps running long after it stopped meaning
    anything. Declaring it costs one line, `exception: "<why>"` (si#864).

    Every Exception is REPORTED on every run rather than passed over in silence, a declined one and one whose
    jobs are rendered alike. It is a
    legitimate answer - some files really are hand-work, and simplon's own release workflow is two-thirds
    prose - but it is an answer somebody chose, so it is said out loud each time rather than becoming a
    thing nobody remembers is true.

    si#858: A PRODUCT THAT DECLARES NO `workflows: ci:` GETS ONE DERIVED, `.github/workflows/ci.yml`, built by
    `cipipeline.workflows` from its unattended `ci build` and `ci test` leaves and written and checked like
    any declared workflow. Declaring `workflows: ci:` switches ci.yml's derivation off. A product whose leaves give
    a machine nothing to run gets no ci.yml when it declares other workflows (the run says why) and a refusal
    when it declares none. A file already at a derived path that this kernel did not generate (it lacks the
    `# GENERATED from ` header) is refused on both a write and a `--check`, untouched: it is somebody's own,
    and the way out is to declare it an `exception:` under the file's key (`workflows: ci:` for ci.yml) or
    to delete it.

    si#860: BESIDE ci.yml, A LEAF'S `ci: cadence:` DERIVES A CADENCE WORKFLOW, written and checked the same
    way: `ci-nightly.yml` for `nightly`, `ci-manual.yml` for `manual`, `ci-scheduled.yml` for every cron
    string, each only when a leaf carries that cadence. Their leaves are their own, so they are derived too
    where a product that declares other workflows gets no ci.yml. ONE SWITCH RULE covers all four: a declared
    `workflows:` key switches off the derived workflow of that key and no other, so `workflows: ci:` keeps the
    cadence files, and a hand-written `ci-nightly.yml` is kept by declaring `workflows: ci-nightly:` as
    `exception: "<why>"` (the way out the foreign-file refusal names, with the file's own key).

    si#1467: A SUITE WHOSE RUN LEAVES NO RECORD IS NAMED here, before a run ends red for it
    (`junitsummary.without_a_record`). A notice: it changes neither the files nor the exit code.
    """
    ctx = context.current()
    source = ctx.manifest_path.name
    manifest = ctx.manifest()
    # si#858: the declared workflows, and ci.yml derived from the CI leaves where no entry declares it.
    # si#874: a hand-written trigger workflow of the auto-merge workflow is read from its file under the root.
    workflows = assemble(manifest, ctx.manifest_data(), product=ctx.name, root=ctx.root,
                         start_image=ctx.start_image())

    artifacts = artifactsection.declared(ctx.manifest_data())
    suites = runreport.suites_of(ctx.manifest_data(), source)
    for sentence in junitsummary.without_a_record(manifest, suites) if suites else ():
        log.warn(sentence)
    if not check:
        # si#996: read before the write, which overwrites the only place the lost command was written down.
        lost = workflowgen.lost_support(workflows, ctx.root, manifest=manifest, product=ctx.name, source=source,
                                        artifacts=artifacts)
        changed = workflowgen.write(workflows, ctx.root, manifest=manifest, product=ctx.name,
                                    source=source, artifacts=artifacts)
        _report_lost(lost, ctx.name)
        absent = tuple(w.path for w in workflows
                       if not w.generated and not (ctx.root / w.path).exists())
        _report_exceptions(workflows, absent)
        if changed:
            log.ok(f"regenerated {len(changed)} workflow(s) from {source} - commit them: "
                   f"{', '.join(changed)}")
        else:
            generated = [w.path for w in workflows if w.generated]
            log.ok(f"{len(generated)} workflow(s) already up to date")
        # The scan runs on a WRITE too. Generating is exactly when a file left behind by a rename stops
        # having an owner, and a run that had just rewritten the directory is the cheapest moment to say
        # so - rather than leaving it for whoever next happens to run the gate.
        return 1 if absent else _report_unmanaged(workflowgen.unmanaged(workflows, ctx.root), source)

    report = workflowgen.check(workflows, ctx.root, manifest=manifest, product=ctx.name, source=source,
                              artifacts=artifacts)
    _report_lost(workflowgen.lost_support(workflows, ctx.root, manifest=manifest, product=ctx.name,
                                          source=source, artifacts=artifacts), ctx.name)
    for path in report.agreed:
        log.ok(f"{path} agrees with {source}")
    _report_exceptions(workflows, report.absent)
    for drift in report.drifted:
        log.warn(f"{drift.path} disagrees with {source} - regenerate with "
                 f"`{ctx.name} support github workflows`")
        print(drift.diff)
    rc = _report_unmanaged(report.unmanaged, source)
    return 1 if (report.drifted or report.absent) else rc


def _report_lost(lost: tuple[workflowgen.Lost, ...], product: str) -> None:
    """si#996: name every `support` command a derived file drops, and the way out. Nothing when none is dropped.

    A warning and not an rc: on a write the product asked for the derived file, and on a `--check` the same
    difference is already drift. What was missing is the sentence, not the verdict.
    """
    for each in lost:
        log.warn(workflowgen.lost_sentence(each, product))


def _report_exceptions(workflows: tuple[workflowgen.Workflow, ...],
                       absent: tuple[str, ...] = ()) -> None:
    """Name every Exception, and why, on every run, and how many there are (si#864).

    Said out loud rather than only counted, because the reason is the part that decays: "this one is the
    product's own" is easy to keep believing after it has stopped being true, and a line that repeats the
    stated reason is what gives somebody the chance to notice it no longer holds.

    A declined Exception whose FILE is gone is reported as the error it is, not as an Exception. It is the
    mirror image of an unmanaged file - a name with nothing behind it rather than a file with nobody in front
    of it - and it fails the same way, by looking accounted for.
    """
    counted = workflowgen.exceptions(workflows)
    for workflow in workflows:
        if not workflow.exception:
            continue
        if workflow.path in absent:
            log.error(f"{workflow.path} is declared the product's own and does not exist - the declaration "
                      f"names a file nothing has: restore it, or drop the entry")
        else:
            how = "rendered as written" if workflow.generated else "not generated"
            log.info(f"{workflow.path} is an Exception, {how}: {workflow.exception}")
    if counted:
        log.info(f"{len(counted)} Exception(s) under `{workflowgen.SECTION}:` - every other workflow is derived")


def _report_unmanaged(paths: tuple[str, ...], source: str) -> int:
    """0 when every file in the directory has an owner, 1 when one does not - and it says which.

    The rc is the point. A warning about an unowned workflow is a warning nobody reads; the same fact as
    a non-zero exit is the pre-commit hook and the CI step that stops it being written in the first
    place. What it costs to satisfy is one manifest line, and the message says which two forms that line
    can take, so the fix never requires reading this source.
    """
    if not paths:
        return 0
    log.warn(f"{len(paths)} workflow file(s) in {workflowgen.DIRECTORY}/ that {source} does not name: "
             f"{', '.join(paths)}")
    log.warn("a workflow nothing declares is one nothing keeps honest - delete it so the kernel derives what it "
             "can, or declare it under `workflows:` with `exception: \"<why>\"` if it is deliberately somebody's own")
    return 1
