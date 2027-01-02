"""Tests over the release workflow itself (#2, task 4) - .github/workflows/release.yml.

WHY A TEST OVER A CI FILE, twice over.

FIRST, the acceptance this task had to meet is an ABSENCE: a release that changes no documentation must
still rebuild and republish the site, which means the workflow must carry no `paths:` filter and no
changed-files condition. An absence is the one thing a reviewer cannot see. Worse, adding one later would
look like an optimisation, would pass every run that happens to touch the docs, and would be found out by
the first release that does not - months later, by somebody who was not here.

SECOND, and it is the decision the whole job rests on: the site is BUILT by the same command in CI as by
hand. Deploying is the workflow's - `upload-pages-artifact` and `deploy-pages` talk to services that
exist only inside an Actions run - but building must not be. A workflow that called hugo itself, or that
reproduced the reference-then-site order as two `run:` lines, would be a second route to the same end,
and the one nobody runs by hand is the one that silently goes wrong. So this asserts that the job runs
exactly one build command AND that the command it runs is a real command in this repository's manifest
whose plan is the reference and then the site. That is the join: it fails if the workflow invents a step,
and it fails if the manifest stops planning what the workflow assumes.

WHAT IS DELIBERATELY NOT TESTED: that a tag actually deploys. That takes a real Actions run against a
repository whose Pages source is set, and nothing here can stand in for it. What can be held is
everything that would make such a run do the wrong thing quietly.
"""
import itertools
import re
import tomllib

import pytest
import yaml

from simplon.adapters import pins
from simplon.tasks import site as site_task
from simplon.tasks import cipipeline, releasepipeline, workflowgen, workflows

from simplon.manifest import artifactsection

import ownmanifest
from conftest import ROOT

#: Which steps a manifest gives is said exactly here; the report the kernel adds has `test_placed_report.py`.
pytestmark = pytest.mark.usefixtures("no_placed_report")

WORKFLOW = ROOT / ".github" / "workflows" / "release.yml"
MANIFEST = ownmanifest.PATH

#: si#1345: simplon starts from its firn model, so every job that starts the launcher pulls the firn image first, and
#: its token reads packages for that. test_own_workflows.py holds the order.
START_IMAGE_PULL = cipipeline.REGISTRY_PULL_NAME
START_IMAGE_SCOPE = {"packages": "read"}
PYPROJECT = ROOT / "pyproject.toml"

#: The job that publishes the website, the one command it is allowed to run, and what that command must
#: plan. Spelled out rather than derived from the files under test - a test that read the command out of
#: the workflow and the plan out of the manifest, and then asserted each file says what it says, would
#: hold nothing.
DOCS_JOB = "docs"
#: si#851: the job that deploys what `docs` uploaded, alone - so a failed deploy is rerun without a second upload.
PAGES_JOB = "pages"
THE_ONE_COMMAND = "exec ./simplon.sh build docs"
#: si#204 added `acceptance` between them - a second page written into the content tree before Hugo runs.
#: si#1418 added the architecture document, which the site serves beside its page.
EXPECTED_PLAN = ("reference", "acceptance", "architecture-document", "build installer", "site")

#: Actions whose whole purpose is to answer "which files changed". Any of them in this workflow would be
#: the `paths:` filter wearing a different hat.
CHANGED_FILES_ACTIONS = ("dorny/paths-filter", "tj-actions/changed-files", "technote-space/get-diff-action")

#: What the workflow may reach for to make the site. Anything else here - a hugo call, a docker run, a
#: script beside the manifest - would be the second route this job exists to not have.
FORBIDDEN_IN_RUNS = ("hugo", "docker run", "build site", "build reference", "build acceptance")


@pytest.fixture(scope="module")
def workflow():
    """The release workflow, parsed. `on:` is read back as the boolean True, because YAML 1.1 says so."""
    return yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def docs_job(workflow):
    return workflow["jobs"][DOCS_JOB]


@pytest.fixture(scope="module")
def pages_job(workflow):
    return workflow["jobs"][PAGES_JOB]


@pytest.fixture(scope="module")
def product():
    """This repository's own manifest, loaded the way the CLI loads it."""
    return ownmanifest.loaded()


def _walk(node):
    """Every (key, value) pair anywhere in the parsed document - the only way to assert that something is
    absent EVERYWHERE rather than absent from the one place a test remembered to look."""
    if isinstance(node, dict):
        for key, value in node.items():
            yield key, value
            yield from _walk(value)
    elif isinstance(node, list):
        for item in node:
            yield from _walk(item)


def _runs(node):
    return [str(value) for key, value in _walk(node) if key == "run"]


#: si#862 task 5: simplon's release.yml as it stood with the hand-written `docs` and `pages` jobs, stored as a
#: fixture so the pin holds while the file is regenerated, after a squash and in a shallow clone alike.
HANDWRITTEN_SITE = ROOT / "src" / "python" / "tests" / "fixtures" / "workflows" / "release-handwritten-site.yml"
#: si#862: the jobs that must not move when the site's two jobs become derived - the kernel's release job; the
#: three D12 exceptions beside it became derived jobs in si#916 and are pinned job by job below.
UNMOVED_JOBS = ("release",)
REAP_STEP = "Remove the containers a cancelled job left running"


def _old_release_jobs() -> dict:
    """The fixture's jobs, with the si#991 reclaim step the kernel now emits after every reap step and the reap
    step as si#1140 left it: the fixture predates both, and what it pins is everything else."""
    jobs = yaml.safe_load(HANDWRITTEN_SITE.read_text(encoding="utf-8"))["jobs"]
    reap = dict(workflowgen._reap_step("simplon").verbatim or {})
    reclaim = dict(workflowgen._reclaim_step().verbatim or {})
    for job in jobs.values():
        for step in job["steps"]:  # si#1399: the fixture names actions by tag and the emulation image without a digest
            name = str(step.get("uses", "")).partition("@")[0]
            if name in pins.ACTIONS:
                step["uses"] = pins.action(name)
            if name == "docker/setup-qemu-action":
                step["with"]["image"] = pins.IMAGES["binfmt"]
        at = next((i for i, step in enumerate(job["steps"]) if step.get("name") == REAP_STEP), None)
        if at is not None:
            job["steps"][at] = reap
            job["steps"].insert(at + 1, reclaim)
    return jobs


#: si#1322: the `if:` of a step that runs only where origin, asked again, still has no newer release.
UNDER_THE_ANSWER = "${{ %s }}" % releasepipeline.NEWEST_IN_STEP


#: si#1272: the release's commands for the metamodel, in order.
METAMODEL = ("simplon.sh build m2-library", "simplon.sh build maven-pack", "simplon.sh test maven-m2",
             "simplon.sh release maven")


def test_the_metamodel_is_built_checked_and_uploaded_before_the_tag_is_pushed(workflow):
    """si#1272: at the release's version, and a rehearsal runs everything but the upload."""
    # arrange
    runs = [(str(step.get("run", "")), step.get("if")) for step in workflow["jobs"]["release"]["steps"]]

    # act
    found = [(run.removeprefix("exec ./simplon.sh "), when) for run, when in runs
             if any(line in run for line in (*METAMODEL, "simplon.sh release tag"))]

    # assert
    assert found == [
        ('build m2-library --tag "$RELEASE_VERSION"', None),
        ('build maven-pack --tag "$RELEASE_VERSION"', None),
        ('test maven-m2 --tag "$RELEASE_VERSION"', None),
        ('release maven --tag "$RELEASE_VERSION" --dry-run', "${{ inputs.dry_run }}"),
        ('release maven --tag "$RELEASE_VERSION"', "${{ !inputs.dry_run }}"),
        ('release tag -- "$RELEASE_VERSION"', "${{ !inputs.dry_run }}")]


def test_simplons_release_yml_is_derived():
    """si#862: simplon declares no `release:` under `workflows: release:` and no `docs` or `pages` job there; the
    release job and the three declared jobs render as they did with the site hand-written, and the derived `docs`
    and `pages` differ from the hand-written pair by exactly what the kernel's derivation changes: `docs` needs
    `release` beside `pypi`, the job that writes the `published` record (si#916; it was `publish`), sets up no python of its own and carries the release job's
    `timeout-minutes`, and `pages`, which starts no container, carries no reap step."""
    # arrange
    data = ownmanifest.document()
    loaded = ownmanifest.loaded()
    (release,) = [w for w in workflows.assemble(loaded, data, product="simplon", root=ROOT)
                  if w.path == ".github/workflows/release.yml"]
    old = _old_release_jobs()
    expected_docs = dict(old["docs"], needs=["release", "pypi", "push-image", "artifacts"], **{"if": releasepipeline.NEWEST_IN_JOB},
                         **{"timeout-minutes": old["release"]["timeout-minutes"]},
                         steps=[s for s in old["docs"]["steps"]
                                if not str(s.get("uses", "")).startswith("actions/setup-python")])
    expected_pages = dict(old["pages"], steps=[s for s in old["pages"]["steps"]
                                                   if s.get("name") not in workflowgen.KERNEL_STEP_NAMES])

    # act
    text = workflowgen.render(release, manifest=loaded, product="simplon", source=MANIFEST.name,
                              artifacts=artifactsection.declared(data), reports=workflowgen.report_dir(data))
    jobs = yaml.safe_load(text)["jobs"]

    # assert
    entry = data["workflows"]["release"]
    assert "release" not in entry and "jobs" not in entry   # si#916: every job is derived
    # si#789: the derived release job also reads main's CI runs, so it alone gains `actions: read`
    old["release"]["permissions"] = {**old["release"]["permissions"], "actions": "read"}
    # si#984: its scopes are its tasks'. `packages: write` went with the image push and is back since si#1272, for the
    # metamodel's upload
    assert old["release"]["permissions"]["packages"] == "write"
    # si#1170: the release job fixes its commit before the launcher is provisioned, and hands it on as its output
    # si#1193: and decides right after it whether the version is the newest release, which it hands on too
    old["release"] = {"runs-on": old["release"]["runs-on"],
                      "outputs": {"commit": "${{ steps.commit.outputs.commit }}",
                                  "newest": "${{ steps.newest.outputs.newest }}"},
                      **{key: value for key, value in old["release"].items() if key != "runs-on"}}
    provision = next(i for i, step in enumerate(old["release"]["steps"])
                     if step.get("name") == "Provision the launcher before any step holds a token")
    (commit,) = [step for step in jobs["release"]["steps"] if step.get("id") == "commit"]
    (newest,) = [step for step in jobs["release"]["steps"] if step.get("id") == releasepipeline.NEWEST_OUTPUT]
    old["release"]["steps"][provision:provision] = [commit, newest]
    # si#1170 decision 8: whether the App's secrets are there is asked before the commit, the token minted right
    # before `release tag`, and handed to it as GH_APP_TOKEN
    new = jobs["release"]["steps"]
    asks = [step for step in new if step.get("id") in (releasepipeline.APP_PREFIX_ID, releasepipeline.APP_ID)]
    old["release"]["steps"][provision:provision] = asks
    at = next(i for i, step in enumerate(old["release"]["steps"]) if "simplon.sh release tag" in str(step.get("run", "")))
    old["release"]["steps"][at] = next(step for step in new if "simplon.sh release tag" in str(step.get("run", "")))
    old["release"]["steps"].insert(at, next(step for step in new if step.get("id") == releasepipeline.APP_TOKEN_ID))
    # si#1272: the metamodel's four commands, whose order and conditions are the next test's, and the pull of firn's image
    metamodel = [step for step in new if any(line in str(step.get("run", "")) for line in METAMODEL)]
    assert len(metamodel) == 5
    old["release"]["steps"][at:at] = metamodel
    pull = next(step for step in new if step.get("name") == cipipeline.REGISTRY_PULL_NAME)
    old["release"]["steps"].insert(1 + next(i for i, step in enumerate(old["release"]["steps"])
                                            if step.get("name") == PROVISION), pull)
    # si#1311: it can publish, so it starts from an empty workspace, right after the two steps every job starts with
    old["release"]["steps"].insert(len(workflowgen.PRE_CHECKOUT_NAMES), next(
        step for step in new if step.get("name") == workflowgen.EMPTY_NAME))
    # and its container builds run in a throwaway copy
    old["release"]["env"] = {**old["release"]["env"], "DELIVERY_BUILD_COPY": "1", "DELIVERY_TEST_JOB": "release",
                             "DELIVERY_TEST_ATTEMPT": "${{ format('{0}.{1}', github.run_id, github.run_attempt) }}"}
    # si#450: it hands the result of its one test to the report of the whole release
    old["release"]["outputs"]["attempt"] = "${{ format('{0}.{1}', github.run_id, github.run_attempt) }}"
    old["release"]["steps"].extend(
        step for step in new if step.get("name") in ("Pack the test results", "Hand the test results to the report"))
    assert {name: jobs[name] for name in UNMOVED_JOBS} == {name: old[name] for name in UNMOVED_JOBS}
    assert len(expected_docs["steps"]) == len(old["docs"]["steps"]) - 1
    # si#1170: `docs` checks out the commit the release job fixed, not the run's own
    expected_docs["steps"] = [dict(step, **{"with": {"fetch-depth": 0, "ref": "${{ needs.release.outputs.commit }}",
                                                     **{k: v for k, v in step["with"].items() if k != "fetch-depth"}}})
                              if str(step.get("uses", "")).startswith("actions/checkout") else step
                              for step in expected_docs["steps"]]
    (guard,) = [step for step in jobs["docs"]["steps"] if step.get("name") == workflowgen.EMPTY_REF_NAME]
    checkout = next(i for i, step in enumerate(expected_docs["steps"])
                    if str(step.get("uses", "")).startswith("actions/checkout"))
    expected_docs["steps"].insert(checkout, guard)
    # si#1322: `docs` asks again whether the release is the newest once the tag is checked, builds and uploads under
    # that answer, and hands it to `pages`
    (again,) = [step for step in jobs["docs"]["steps"] if step.get("id") == releasepipeline.NEWEST_OUTPUT]
    at = next(i for i, step in enumerate(expected_docs["steps"])
              if step.get("name") == "The tag is on origin at this commit") + 1
    expected_docs["steps"][at:] = [again, *(dict(step, **{"if": UNDER_THE_ANSWER}) for step in expected_docs["steps"][at:])]
    expected_docs["outputs"] = {"newest": "${{ steps.newest.outputs.newest }}"}
    expected_pages["if"] = releasepipeline.NEWEST_IN_DOCS
    assert len(expected_pages["steps"]) == len(old["pages"]["steps"]) - len(workflowgen.PRE_CHECKOUT_NAMES)
    # si#1384: `pages` publishes what `docs` builds, so `docs` starts from an empty workspace too
    expected_docs["steps"].insert(len(workflowgen.PRE_CHECKOUT_NAMES), next(
        step for step in jobs["docs"]["steps"] if step.get("name") == workflowgen.EMPTY_NAME))
    # si#1458: the installer on the site names the wheel and the image of this run, so `docs` takes both over from `artifacts`
    received = [step for step in jobs["docs"]["steps"] if str(step.get("uses", "")).startswith("actions/download-artifact")
                or str(step.get("name", "")).endswith("into the checkout")]
    assert [step.get("with", {}).get("name") or step["name"] for step in received] == [
        "dist", "Take dist into the checkout", "kernel-oci", "Take kernel-oci into the checkout"]
    at = jobs["docs"]["steps"].index(received[0])
    expected_docs["steps"][at:at] = received
    # si#1499: it writes simplon's own document, in the image of simplon's that holds docToolchain
    expected_docs["permissions"] = {**expected_docs["permissions"], "packages": "read"}
    (pull,) = [step for step in jobs["docs"]["steps"] if step.get("name") == cipipeline.REGISTRY_PULL_NAME]
    assert pull["env"]["IMAGES"] == pins.image("documents")
    expected_docs["steps"].insert(jobs["docs"]["steps"].index(pull), pull)
    assert jobs["docs"] == expected_docs
    assert jobs["pages"] == expected_pages


# --- the trigger, and the acceptance that hangs off it ---------------------------------------------------


def test_the_release_is_started_from_the_button_and_by_nothing_else(workflow):
    """si#491: the release is a dispatch with a version and a rehearsal switch, and nothing else starts it.
    A `push: tags:` trigger beside it would be a second route to a release - the hand-pushed tag that
    skips the gate in front of the tag, which is the whole point of moving to the button."""
    # Arrange / Act
    trigger = workflow[True]                      # `on:` - YAML 1.1 reads the bare word as a boolean

    # Assert
    assert set(trigger) == {"workflow_dispatch"}
    assert set(trigger["workflow_dispatch"]["inputs"]) == {"version", "dry_run", "commit"}


def test_a_release_that_changes_no_documentation_still_rebuilds_the_site(workflow):
    """THE uncomfortable acceptance, checked rather than assumed.

    A `paths:` or `paths-ignore:` anywhere in this file would tie the publication to a changed file
    instead of to the tag. It would work for every release that happens to touch the documentation and
    fail silently for the first one that does not - leaving the previous release's site up while the
    project page links to it as the new version's.
    """
    # Arrange / Act
    keys = [key for key, _ in _walk(workflow)]
    docs = workflow["jobs"][DOCS_JOB]

    # Assert
    assert "paths" not in keys
    assert "paths-ignore" not in keys
    # si#862: the site the release rebuilds is the derived `docs` job's, after the release and the wheel, built by
    # the one command and uploaded from the build directory as its last step
    assert docs["needs"] == ["release", "pypi", "push-image", "artifacts"]
    assert THE_ONE_COMMAND in _runs(docs)
    assert docs["steps"][-1] == {"if": UNDER_THE_ANSWER, "uses": workflowgen.UPLOAD_PAGES_ACTION,
                                 "with": {"path": "build/site"}}


def test_nothing_in_the_workflow_asks_which_files_changed(workflow):
    """The same requirement from the other side: a changed-files ACTION would reintroduce the filter
    without using the word, and a conditional step is how it would be spent."""
    # Arrange / Act
    uses = [str(value) for key, value in _walk(workflow) if key == "uses"]

    # Assert
    assert not [u for u in uses if any(u.startswith(bad) for bad in CHANGED_FILES_ACTIONS)]


def test_the_documentation_job_runs_unconditionally(docs_job, pages_job):
    """On their steps only the rehearsal guard on the deploy (si#491) and si#1322's answer on the build and the upload,
    which a re-run after a newer release must not repeat: a dry run builds the site and uploads it into
    the run, and only the deploy waits for a real release. `needs:` is a different thing - it orders the job after
    the upload, it does not decide whether it happens. The jobs' `if:` is si#1193's: only the newest line
    publishes the website, and `pages` reads the answer `docs` got when it asked again."""
    # Arrange / Act
    opening = ("Cut the tag in this checkout", "The tag is on origin at this commit",  # held below
               *workflowgen.PRE_CHECKOUT_NAMES,  # si#756 and si#991, held in test_workflow_reap.py and _reclaim.py
               workflowgen.EMPTY_NAME,  # si#1384, held in test_workflow_cachehandoff.py
               workflowgen.EMPTY_REF_NAME)  # si#1170, held in test_release_line.py
    conditions = [(step.get("uses"), step["if"]) for job in (docs_job, pages_job) for step in job["steps"]
                  if "if" in step and step.get("name") not in opening]

    # Assert
    assert conditions == [(None, UNDER_THE_ANSWER), (workflowgen.UPLOAD_PAGES_ACTION, UNDER_THE_ANSWER),
                          (workflowgen.DEPLOY_PAGES_ACTION, "${{ !inputs.dry_run }}")]
    assert docs_job["if"] == releasepipeline.NEWEST_IN_JOB
    assert pages_job["if"] == releasepipeline.NEWEST_IN_DOCS and pages_job["needs"] == "docs"


# --- one command, and the same one a human types ---------------------------------------------------------


def test_the_documentation_job_runs_exactly_one_build_command(docs_job):
    """One `run:` besides the local cut every product job opens with (si#491) and the two hand-offs the installer names
    (si#1458), and it is the command a
    developer types in a checkout."""
    # Arrange / Act
    opening = ("Cut the tag in this checkout", "The tag is on origin at this commit",
               *workflowgen.PRE_CHECKOUT_NAMES,  # si#756 and si#991, held in test_workflow_reap.py and _reclaim.py
               workflowgen.EMPTY_NAME,  # si#1384, held in test_workflow_cachehandoff.py
               workflowgen.EMPTY_REF_NAME, START_IMAGE_PULL,  # si#1170, held in test_release_line.py
               "Take dist into the checkout", "Take kernel-oci into the checkout")
    commands = [str(step["run"]).strip() for step in docs_job["steps"]
                if "run" in step and step.get("name") not in opening
                and step.get("id") != releasepipeline.NEWEST_OUTPUT]  # si#1322, held in test_release_newest.py

    # Assert
    assert commands == [THE_ONE_COMMAND]


def test_the_workflow_builds_the_site_no_other_way(workflow):
    """No hugo, no docker run, and neither of the two steps `build docs` already plans.

    This is the agile-cockpit defect stated as a check: a pipeline that read a list and called
    `python -m tests.<name>` while a human called the launcher had two routes to one end, and they drifted.
    A release job that ran `build reference` and `build site` itself would be that shape exactly - the
    order would then live in two places, and the manifest's edge would stop being the truth.
    """
    # Arrange / Act
    runs = " ".join(_runs(workflow))

    # Assert
    assert not [bad for bad in FORBIDDEN_IN_RUNS if bad in runs]


def test_the_command_the_workflow_runs_is_a_real_command_that_plans_the_whole_build(docs_job, product):
    """THE join between the two files: the workflow's command resolves in the manifest, and its plan is
    the reference and then the site.

    Read off the workflow rather than assumed, so it fails if either side moves: a workflow that called
    `build site` would be caught here even though `build site` exists, because its plan is one step and
    the site would carry the previous run's reference.
    """
    # Arrange
    command = next(run.strip() for run in _runs(docs_job) if run.startswith("exec ./simplon.sh"))

    # Act
    _, _, group, name = command.split()

    # Assert
    assert (group, name) in [(g, n) for g, members in product.tasks.items() for n in members]
    assert product.plan_for(name, group=group) == EXPECTED_PLAN


def test_the_site_goes_up_only_after_the_wheel_did(workflow, docs_job):
    """Why the trigger is a tag at all: the page describes the version it was cut from, so it must not
    appear before that version can be installed."""
    # Arrange / Act / Assert: si#916 - the derived job needs `release` and every job that writes a `published`
    # record, which is `pypi` alone (si#638: a red tap or image must not hold the site back). si#1458: and `artifacts`,
    # which built the wheel and the image the installer names
    assert docs_job["needs"] == ["release", "pypi", "push-image", "artifacts"]
    assert "pypi" in workflow["jobs"]


def _uses(job) -> list[str]:
    return [str(value) for key, value in _walk(job) if key == "uses"]


def test_the_deployment_is_the_workflows_and_carries_the_rights(docs_job, pages_job):
    """The line the owner drew: building is simplon's, deploying is CI/CD's.

    Both actions below talk to services that exist only inside an Actions run, which is why they are here
    rather than in a task. Since si#851 they sit in two jobs, and the two write permissions the deploy
    needs are scoped to the deploying job alone (si#719): the job that builds and uploads reads the
    checkout and writes nothing outside its own run.
    """
    # Arrange / Act
    uploads, deploys = _uses(docs_job), _uses(pages_job)

    # Assert
    assert any(u.startswith("actions/upload-pages-artifact") for u in uploads)
    assert any(u.startswith("actions/deploy-pages") for u in deploys)
    assert docs_job["permissions"] == {"contents": "read", **START_IMAGE_SCOPE}
    assert pages_job["permissions"] == {"pages": "write", "id-token": "write"}
    assert pages_job["environment"]["name"] == "github-pages"
    assert "environment" not in docs_job


def test_a_failed_deploy_is_rerun_without_a_second_upload(workflow, docs_job, pages_job):
    """si#851, measured twice (runs 44901604309 and 44938156739): `deploy-pages` listed the run's artifacts
    one second after `upload-pages-artifact` made `github-pages`, found none, and failed. With both in one
    job, "Re-run failed jobs" re-ran the upload too, and the deploy then refused two `github-pages`
    artifacts - the way out was deleting them by hand.

    So the upload and the deploy are in two jobs, the deploy `needs:` the upload, and nothing else does
    either. GitHub re-runs the failed jobs and the jobs that depend on them, not a job upstream that
    succeeded: a red deploy is rerun alone and finds the one artifact its run already holds. And the
    upload is the last step of its job, so no step after it can turn that job red with the artifact
    already made - which would bring the duplicate back through a rerun of the upload job.
    """
    # Arrange
    jobs = workflow["jobs"]

    # Act
    uploading = {name for name, job in jobs.items()
                 if any(u.startswith("actions/upload-pages-artifact") for u in _uses(job))}
    deploying = {name for name, job in jobs.items() if any(u.startswith("actions/deploy-pages") for u in _uses(job))}

    # Assert
    assert uploading == {DOCS_JOB}
    assert deploying == {PAGES_JOB}
    assert pages_job["needs"] == DOCS_JOB
    assert str(docs_job["steps"][-1].get("uses", "")).startswith("actions/upload-pages-artifact")


def test_the_artifact_is_taken_from_the_directory_the_manifest_builds_into(docs_job):
    """The upload reads the directory the site is really built into. Two spellings of one path is the
    shape that rots quietly, so this is where they are held together.

    Read through `site.declared` rather than off the `site:` section since si#314: the manifest no longer
    names an output at all, the site is a KIND under the product's output directory, and what this test
    must hold is that the workflow uploads what the build WRITES - not that two literals match.
    """
    # Arrange
    manifest = ownmanifest.document()
    upload = next(step for step in docs_job["steps"]
                  if str(step.get("uses", "")).startswith("actions/upload-pages-artifact"))

    # Act
    path = upload["with"]["path"]

    # Assert
    assert path == site_task.declared(manifest, source=str(MANIFEST)).output


def test_no_step_gates_on_a_clean_working_tree(workflow):
    """`hugo mod get` WRITES src/site/go.mod and src/site/go.sum on every build - idempotent while the pin and
    the file agree, which is the committed state, but a real diff the first time the pin moves ahead.

    Pinning the dependency is what makes the build reproducible. Asserting afterwards that the build
    changed nothing would assert something else entirely - that somebody had run it locally first - and
    would go red on the mechanism working correctly. So there is no such gate, and this holds the absence
    the way the `paths:` test above does.
    """
    # Arrange / Act
    runs = " ".join(_runs(workflow))

    # Assert
    assert "diff --exit-code" not in runs
    assert "status --porcelain" not in runs


# --- the version the release publishes, and what still has to be checked about it (#3) --------------------
#
# The workflow used to carry a step titled "The tag must name the version being published", which compared
# `${GITHUB_REF_NAME#v}` with `project.version` out of pyproject.toml. With setuptools-scm that comparison
# is a tautology - the version IS derived from the tag - and pyproject.toml no longer holds a number for it
# to read. So the step is gone.
#
# It does NOT follow that nothing needs checking. setuptools-scm has one precondition, and
# actions/checkout's default breaks it: a shallow clone (`fetch-depth: 1`) has the tag but not the history
# behind it, and setuptools-scm then derives a version that is merely wrong - it does not fail. That is
# strictly worse than the old failure mode, because the old one was loud. Two things below replace the
# step: the full history the derivation needs, and an assertion that what came out equals the tag, which
# now checks the MECHANISM (depth, dirty tree, a tag that is not where the build thinks it is) rather than
# what a human typed into a file.

#: si#916: the derived job that uploads the wheel to PyPI (it was the hand-written `publish`).
PUBLISH_JOB = "pypi"

#: si#638: the tap commit has a job of its own after the PyPI upload, so a failed tap stops nothing but itself.
TAP_JOB = "homebrew-tap"


@pytest.fixture(scope="module")
def publish_job(workflow):
    return workflow["jobs"][PUBLISH_JOB]


def test_no_step_compares_the_tag_to_a_version_in_a_file(workflow):
    """The absence the ticket asked for. A step reading `project.version` back out of pyproject.toml would
    mean somebody had put a static number there again - the three-places defect returning by the back
    door, and this time wearing a green check."""
    # Arrange / Act
    runs = " ".join(_runs(workflow))

    # Assert
    assert "pyproject.toml" not in runs, "the workflow is reading a version out of a file again (#3)"
    assert "tomllib" not in runs, "the workflow is reading a version out of a file again (#3)"


def test_the_publishing_checkout_fetches_the_whole_history(publish_job):
    """THE precondition, and the real replacement for the deleted step.

    actions/checkout defaults to depth 1. setuptools-scm on such a clone cannot see the tag's distance from
    anything and produces a wrong version SILENTLY - no error, a bad wheel, and PyPI accepts it. `0` is the
    setting that makes the derivation possible at all, so it is asserted rather than left to a default that
    is not ours.
    """
    # Arrange
    checkout = next(step for step in publish_job["steps"]
                    if str(step.get("uses", "")).startswith("actions/checkout"))

    # Act
    depth = checkout.get("with", {}).get("fetch-depth")

    # Assert
    assert depth == 0, "actions/checkout defaults to a shallow clone, which setuptools-scm cannot read (#3)"


def test_the_version_that_was_built_is_asserted_against_the_tag(publish_job):
    """Not tag-against-a-file (that number is gone) but tag-against-what-the-build-DERIVED. It catches the
    things that make the derivation go wrong quietly: a shallow clone, an unclean tree adding a local
    `+...` segment PyPI would reject, a tag that does not point where the build is standing.

    Read off the built artefact rather than recomputed, so it cannot pass by doing the same wrong thing
    twice. Since si#916 the check is `release pypi`'s body (pinned on the body in `test_release_bodies_pypi_pin`:
    `test_pypi_refuses_a_wheel_built_as_another_version_and_records_nothing`); here, that the job runs it with the
    tag before the upload.
    """
    # Arrange
    runs = _runs(publish_job)
    names = [step.get("name", "") for step in publish_job["steps"]]

    # Assert
    checked = runs.index('exec ./simplon.sh release pypi --tag "$RELEASE_VERSION"')
    assert checked >= 0, "nothing in the publish job looks at the tag at all"
    assert names.index("Upload to PyPI by Trusted Publishing") > [
        i for i, step in enumerate(publish_job["steps"]) if step.get("run", "").startswith("exec ./simplon.sh release pypi")][-1]


def test_the_documentation_checkout_also_carries_the_history(docs_job):
    """UNIFORMITY, and it is worth saying that plainly rather than inventing a mechanism.

    No page carries the kernel's version - `simplon.__version__` has exactly one consumer, the pin in
    `bootstrap.render` - so this job would go green on a shallow clone. It would not be silent, though:
    the site build installs the kernel with `-e .`, so setuptools-scm runs, warns that the checkout is
    shallow and derives its no-tag sentinel.

    What is actually held here is that every checkout in this repository takes the same setting: one rule
    to state, one rule to assert, and no exception whose reasoning a later reader has to reconstruct.
    """
    # Arrange
    checkout = next(step for step in docs_job["steps"]
                    if str(step.get("uses", "")).startswith("actions/checkout"))

    # Act / Assert
    assert checkout.get("with", {}).get("fetch-depth") == 0


def test_the_project_page_links_the_documentation_website():
    """The address appears in two files that cannot read each other - pyproject.toml, where PyPI reads it,
    and simplon.firn, where Hugo needs it to write absolute links. Neither is derivable from the other, so
    what holds them together is this."""
    # Arrange
    project = tomllib.loads(PYPROJECT.read_text(encoding="utf-8"))["project"]
    manifest = ownmanifest.document()

    # Act
    linked = project["urls"]["Documentation"]

    # Assert
    assert linked == manifest["website"]["base_url"]
    assert linked.startswith("https://")


# --- the dispatch release (si#491) ------------------------------------------------------------------------
#
# The on-main REPORT of #23 is gone, with the four tests that held it. It existed because a hand-pushed tag
# skipped the command's refusal and still triggered this workflow. The dispatch has no tag-push route, and
# `release tag` - which refuses a commit `main` does not carry - is the step that cuts the tag, so the
# question is now decided rather than reported. A hotfix merges first (si#491 decision 3).

#: The jobs the product writes beside the derived `release` job, each of which cuts the tag locally first.
#: si#916: every job of release.yml but the release job is derived; these are the ones that take the tag.
PRODUCT_JOBS = ("pypi", "push-image", "pin-pr", "homebrew-tap", "docs")


def _publishing(step) -> bool:
    """A step that reaches PyPI, Pages, the registry or the remote - what a rehearsal must not do."""
    uses, run = str(step.get("uses", "")), str(step.get("run", ""))
    return (uses.startswith(("pypa/gh-action-pypi-publish", "actions/deploy-pages"))
            or (any(word in run for word in ("release push-image", "release pypi", "release pin-pr"))
                and "--dry-run" not in run)
            or any(word in run for word in ("release homebrew-tap", "git push")))


#: si#537: what a real run passes the formula steps. They read the version from PyPI, which a dry run never
#: uploaded, so they are real-run steps without publishing anything; `local`/`false` are their dry-run twins.
READS_PYPI = ("--source pypi", "--online true")
REHEARSES_LOCALLY = ("--source local", "--online false")


def _reads_pypi(step) -> bool:
    return any(flag in str(step.get("run", "")) for flag in READS_PYPI)


def _mints_a_token(step) -> bool:
    """si#534's derived step: the tap's token, minted only where the tap commit runs."""
    return str(step.get("uses", "")).startswith(workflowgen.APP_TOKEN_ACTION.split("@")[0])


def test_the_release_job_runs_no_test_leaf_ci_has_run(workflow):
    """si#789: the green `ci.yml` run on `main` (`release check` looks it up) stands in for the tests, so the
    release aggregate runs none of them, and the order is check, notes, tag. The one test step checks what the job itself stages at the release's version (si#1272)."""
    # Arrange
    steps = workflow["jobs"]["release"]["steps"]
    runs = [str(step.get("run", "")) for step in steps]

    # Act
    tests = [run for run in runs if run.startswith("exec ./simplon.sh test ")]
    order = [next(i for i, run in enumerate(runs) if run.startswith(f"exec ./simplon.sh release {leaf}"))
             for leaf in ("check", "notes", "tag")]

    # Assert
    assert tests == ['exec ./simplon.sh test maven-m2 --tag "$RELEASE_VERSION"']
    assert order == sorted(order)
    # si#450: its result goes to the report of the whole release, and nothing else is uploaded here
    assert [step["with"]["name"] for step in steps if str(step.get("uses", "")).startswith("actions/upload-artifact@")] == [
        "test-results-release-release-${{ github.run_attempt }}"]


def test_the_release_check_runs_before_anything_is_cut(workflow):
    """si#487: the kernel's check, first in `release all`, runs before the cut and the stamp."""
    # arrange
    steps = workflow["jobs"]["release"]["steps"]

    # act
    check = next(i for i, step in enumerate(steps) if step.get("run") == 'exec ./simplon.sh release check -- "$RELEASE_VERSION"')
    cut = next(i for i, step in enumerate(steps) if step.get("name") == "Cut the tag in this checkout")

    # assert
    assert check < cut


def test_in_the_release_job_only_a_token_github_step_can_reach_the_token(workflow, product):
    """si#507: the release job's token can write, so the checkout leaves none in `.git/config`, and the
    token is in the `env:` of exactly the steps whose leaf declares `token: github`. A build or test step
    has no route to it, and `release tag` - which pushes - is one of the steps that does."""
    # arrange
    job = workflow["jobs"]["release"]
    checkout = next(step for step in job["steps"] if str(step.get("uses", "")).startswith("actions/checkout@"))

    # act
    seen, wanted = [], []
    for step in job["steps"]:
        run = str(step.get("run", ""))
        handed = "GITHUB_TOKEN" in (step.get("env") or {})
        if run.startswith("exec ./simplon.sh "):
            words = list(itertools.takewhile(lambda w: not w.startswith(("-", '"')), run.split()[2:]))
            declares = product.tasks[".".join(words[:-1])][words[-1]].token == "github"
            seen.append((run, handed))
            wanted.append((run, declares))
        else:
            # the pull of the images the job runs is the kernel's own and leaves no login (si#1135)
            seen.append((step.get("name") or step.get("uses"), handed))
            wanted.append((step.get("name") or step.get("uses"), step.get("name") == cipipeline.REGISTRY_PULL_NAME))

    # assert
    assert checkout["with"].get("persist-credentials") is False
    assert "GITHUB_TOKEN" not in (job.get("env") or {})
    assert seen == wanted
    assert ('exec ./simplon.sh release tag -- "$RELEASE_VERSION"', True) in seen


#: The step a real run takes instead of the cut: the tag the release job pushed must be here, at HEAD.
TAG_REQUIRED = "The tag is on origin at this commit"


#: si#916: the derived promotion jobs provision the launcher before any step holds a token, ahead of the cut.
PROVISION = "Provision the launcher before any step holds a token"


def _opening(steps):
    """A product job's steps after si#756's reap, the checkout, the interpreter, the start image (si#1345), the hand-off
    (si#789) and the launcher's provisioning (si#916)."""
    return [step for step in steps if step.get("name") not in (*workflowgen.KERNEL_STEP_NAMES, PROVISION,
                                                                workflowgen.EMPTY_REF_NAME, START_IMAGE_PULL)
            and not str(step.get("uses", "")).startswith(("actions/checkout", "actions/setup-python",
                                                           workflowgen.DOWNLOAD_ACTION))
            and step.get("run") != workflowgen.UNPACK_SCRIPT + "\n"]


def test_every_product_job_rehearses_with_the_cut_and_requires_the_pushed_tag(workflow):
    """Decision 5, and the final review's Important 2. A dry run pushes no tag, so the job cuts one locally -
    the release job's own script, held equal here - or it would build a `.devN` wheel and `docs` and `image`
    would never rehearse. A REAL run must not cut: a tag deleted from origin after a failed publish, then
    "Re-run failed jobs", would otherwise be re-created here and the wheel, the site and the image would go
    out for a version origin does not carry. "The tag is already here" and "the tag is missing" are told
    apart by the switch, not by the cut."""
    for name in PRODUCT_JOBS:
        # Arrange
        cut, required = _opening(workflow["jobs"][name]["steps"])[:2]

        # Assert
        assert (cut.get("run"), cut.get("if")) == (workflowgen.RELEASE_CUT, "${{ inputs.dry_run }}"), name
        assert (required.get("name"), required.get("if")) == (TAG_REQUIRED, "${{ !inputs.dry_run }}"), name


def _required_script(workflow) -> str:
    scripts = {step["run"] for name in PRODUCT_JOBS for step in workflow["jobs"][name]["steps"]
               if step.get("name") == TAG_REQUIRED}
    assert len(scripts) == 1, "the product jobs must require the tag in one way"
    return scripts.pop()


@pytest.mark.parametrize("case, rc", [("missing", 1), ("here", 0), ("elsewhere", 1)])
def test_a_real_run_refuses_a_tag_that_is_not_here_at_this_commit(workflow, tmp_path, case, rc):
    # Arrange: a checkout with two commits, the tag where the case puts it
    import subprocess
    git = lambda *a: subprocess.run(["git", "-C", str(tmp_path), *a], check=True, capture_output=True)
    git("init", "-q")
    for n in ("1", "2"):
        git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", n)
    if case == "here":
        git("tag", "v9.9.9")
    if case == "elsewhere":
        git("tag", "v9.9.9", "HEAD~1")

    # Act
    done = subprocess.run(["bash", "-c", _required_script(workflow)], cwd=tmp_path, capture_output=True,
                          text=True, env={"PATH": "/usr/bin:/bin", "RELEASE_VERSION": "v9.9.9"})

    # Assert
    assert done.returncode == rc, done.stdout + done.stderr
    if rc:
        assert "::error::v9.9.9" in done.stdout


def test_a_dry_run_publishes_nothing(workflow):
    """Over every step of every product job, not a named list: a publishing step added later without the
    guard turns this red. And the guard is on exactly those steps - a rehearsal still builds and checks. Every
    job but the derived release job, so a job of the product's own added later is held too (si#638's tap)."""
    product_jobs = [name for name in workflow["jobs"] if name != workflowgen.RELEASE_JOB]
    assert set(PRODUCT_JOBS) | {TAP_JOB} <= set(product_jobs)
    for name in product_jobs:
        for step in workflow["jobs"][name]["steps"]:
            # A condition that ANDs more onto `!inputs.dry_run` is guarded too (si#622: the pin's push and its
            # pull request run only when there is a commit to push).
            guarded = re.fullmatch(r"\$\{\{ !inputs\.dry_run( && [^}]+)? \}\}", step.get("if", "")) is not None
            expected = (_publishing(step) or _reads_pypi(step) or _mints_a_token(step)
                        or step.get("name") == TAG_REQUIRED)
            assert guarded == expected, f"{name}: {step.get('uses') or step.get('run', '')[:60]!r}"


def _tap_step(steps) -> int:
    return next(i for i, step in enumerate(steps) if "./simplon.sh release homebrew-tap" in str(step.get("run", "")))


def test_a_rerun_of_publish_passes_the_upload_it_already_made(workflow):
    """si#537: "rerun the failed job, never a second tag" must reach the formula steps, so the upload skips a
    file PyPI already has. Safe because the `source pypi` build after it refuses unless PyPI's sha256 equals
    the local wheel's: different bytes under an existing name stop before the tap. Since si#916 that build runs
    in the tap's job, which waits for the upload's."""
    # Arrange
    jobs = workflow["jobs"]
    steps = jobs[PUBLISH_JOB]["steps"]

    # Act
    pypi = next(step for step in steps if str(step.get("uses", "")).startswith("pypa/gh-action-pypi-publish"))
    compared = [step for step in jobs[TAP_JOB]["steps"]
                if "./simplon.sh build homebrew-formula --source pypi" in str(step.get("run", ""))]

    # Assert
    assert pypi.get("with", {}).get("skip-existing") is True
    assert len(compared) == 1 and PUBLISH_JOB in _upstream(jobs, TAP_JOB)


def test_the_tap_follows_pypi(workflow):
    """si#537: the formula names PyPI's URL, so the tap commit comes after the upload, never before it. Since
    si#638 the commit is in a job of its own, which waits for the upload's job (`pypi` since si#916)."""
    # Arrange
    jobs = workflow["jobs"]

    # Act
    uploads = [step for step in jobs[PUBLISH_JOB]["steps"]
               if str(step.get("uses", "")).startswith("pypa/gh-action-pypi-publish")]

    # Assert
    assert len(uploads) == 1
    assert PUBLISH_JOB in _upstream(jobs, TAP_JOB)
    _tap_step(jobs[TAP_JOB]["steps"])


def _upstream(jobs, name: str) -> set[str]:
    """Every job `name` waits for, directly or through another job's `needs:`."""
    seen: set[str] = set()
    todo = [name]
    while todo:
        needs = jobs[todo.pop()].get("needs") or []
        for need in [needs] if isinstance(needs, str) else needs:
            if need not in seen:
                seen.add(need)
                todo.append(need)
    return seen


def test_a_failed_tap_holds_back_neither_the_image_nor_the_site(workflow):
    """si#638: run 42514180931 (v0.43.0) went red in `publish` at the tap's App token (si#574), after PyPI, and
    `image` and `docs` were skipped because they needed the job the tap ran in. Neither consumes anything the
    tap makes. Read off the generated file, over the `needs:` closure, so a tap moved back into any job either
    one waits for turns this red - and the tap must still run somewhere, or the check would be vacuous."""
    # Arrange
    jobs = workflow["jobs"]

    # Act
    tapping = {name for name, job in jobs.items()
               if any("./simplon.sh release homebrew-tap" in str(step.get("run", "")) for step in job["steps"])}

    # Assert
    assert tapping == {TAP_JOB}
    for name in ("push-image", "pin-pr", "docs"):
        assert not ({name} | _upstream(jobs, name)) & tapping, f"{name} waits for the tap"


def test_a_dry_run_reads_nothing_from_pypi_and_commits_nothing(workflow):
    """si#537: a dry run uploads nothing, so a step reading PyPI would go red on a version PyPI does not list.
    Each formula step comes twice - PyPI on a real run, the local wheel on a dry run - and the switch picks."""
    # Arrange
    steps = [*workflow["jobs"][PUBLISH_JOB]["steps"], *workflow["jobs"][TAP_JOB]["steps"]]
    real = [s for s in steps if _reads_pypi(s) or "./simplon.sh release homebrew-tap" in str(s.get("run", ""))]
    rehearsal = [s for s in steps if any(flag in str(s.get("run", "")) for flag in REHEARSES_LOCALLY)]

    # Assert: the build and the test on each side, the tap on the real side only
    assert len(real) == 3 and len(rehearsal) == 2
    # si#1322: the tap moves the formula everyone installs, so it also waits for the answer asked again
    assert {s.get("if") for s in real} == {
        "${{ !inputs.dry_run }}", "${{ !inputs.dry_run && steps.newest.outputs.newest == 'true' }}"}
    assert {s.get("if") for s in rehearsal} == {"${{ inputs.dry_run }}"}


def test_the_tap_step_has_its_app_token(workflow):
    """si#534 derives the token step from `token: app`; si#537 is the first manifest that binds one."""
    # Arrange
    steps = workflow["jobs"][TAP_JOB]["steps"]

    # Act
    token = steps[_tap_step(steps) - 1]

    # Assert
    assert token["uses"] == workflowgen.APP_TOKEN_ACTION
    assert token["with"]["client-id"] == "${{ secrets.HOMEBREW_PUBLIC_CLIENT_ID }}"
    assert token["with"]["private-key"] == "${{ secrets.HOMEBREW_PUBLIC_APP_KEY }}"
    assert token.get("if") == steps[_tap_step(steps)]["if"]
    assert token["if"] == "${{ !inputs.dry_run && steps.newest.outputs.newest == 'true' }}"


def test_no_aggregate_runs_homebrew(product):
    """si#537: a developer's `test all` must not pull the 3.2 GB brew image, and `release all` typed in a
    checkout must not commit to the tap. Over every aggregate, not a named list."""
    # Arrange
    aggregates = [(group, name) for group, commands in product.tasks.items()
                  for name, spec in commands.items() if getattr(spec, "depends_on", None)]

    # Act
    planned = {(group, name): product.plan_for(name, group=group) for group, name in aggregates}

    # Assert: the homebrew leaves exist, and no aggregate plans one
    assert {"homebrew-formula", "homebrew-tap"} <= {n for commands in product.tasks.values() for n in commands}
    assert ("release", "all") in planned and ("test", "all") in planned
    assert {key: plan for key, plan in planned.items() if any("homebrew" in leaf for leaf in plan)} == {}


def test_no_script_reads_an_input_or_the_ref_name(workflow):
    """No `${{ inputs. }}` in a script (si#490's injection rule, in the product's own steps too), and no
    GITHUB_REF_NAME: on a dispatch from `main` it is `main`, and the pin branch would be named after it."""
    for run in _runs(workflow):
        assert "${{ inputs." not in run
        assert "GITHUB_REF_NAME" not in run


def _job_runs(workflow, name) -> list[str]:
    return [str(step.get("run", "")) for step in workflow["jobs"][name]["steps"]]


def test_the_release_tests_the_image_between_building_and_publishing_it(workflow):
    """si#344 C.3, si#789: `artifacts` builds and tests the image on the tag; `push-image`, which waits for it,
    pushes what was tested."""
    # arrange
    built = _job_runs(workflow, "artifacts")
    pushing = _job_runs(workflow, "push-image")

    # act
    build = next(i for i, r in enumerate(built) if r.startswith("exec ./simplon.sh build image --tag"))
    test = next(i for i, r in enumerate(built) if r.startswith("exec ./simplon.sh test image --tag"))

    # assert
    assert build < test
    assert any(r.startswith("exec ./simplon.sh release push-image --tag") for r in pushing)
    assert "artifacts" in _upstream(workflow["jobs"], "push-image")


#: What the derived `artifacts` job builds and tests (si#789), and so what no promotion job may build again.
BUILT_ONCE = ("build wheel", "build image", "test image", "test wheel")
#: si#916: the derived jobs that promote what `artifacts` built.
PROMOTION_JOBS = ("pypi", "push-image", "pin-pr", "homebrew-tap")


def test_no_promotion_job_builds_what_artifacts_built(workflow):
    # act
    again = {name: [r for r in _job_runs(workflow, name) for leaf in BUILT_ONCE
                    if r.startswith(f"exec ./simplon.sh {leaf}")]
             for name in PROMOTION_JOBS}

    # assert
    assert again == {name: [] for name in PROMOTION_JOBS}
    assert all(any(r.startswith(f"exec ./simplon.sh {leaf}") for r in _job_runs(workflow, "artifacts"))
               for leaf in BUILT_ONCE)


def test_the_pypi_job_holds_what_trusted_publishing_and_its_evidence_need(workflow):
    """si#916, review of #1043: the derived `pypi` job, read off the committed file. PyPI's trusted publisher is
    bound to the `pypi` environment and takes the OIDC token, the check reads the `test wheel` record, and the
    `published` record is handed on only after the upload, so a failed upload releases nothing downstream."""
    # arrange
    job = workflow["jobs"][PUBLISH_JOB]
    steps = job["steps"]

    # act
    upload = next(i for i, s in enumerate(steps) if str(s.get("uses", "")).startswith("pypa/gh-action-pypi-publish"))
    handed_on = next(i for i, s in enumerate(steps)
                     if str(s.get("uses", "")).startswith("actions/upload-artifact")
                     and s.get("with", {}).get("name") == "pypi-published")
    fetched = [s.get("with", {}).get("name") for s in _downloads(workflow, PUBLISH_JOB)]

    # assert
    assert job["environment"] == "pypi"
    assert job["permissions"] == {"contents": "read", "id-token": "write", **START_IMAGE_SCOPE}
    assert upload < handed_on
    assert {"dist", "wheel-checked"} <= set(fetched)


def test_the_pin_pr_job_can_push_open_its_pull_request_and_rehearse(workflow):
    """si#916, review of #1043: the derived `pin-pr` job, read off the committed file. It pushes a branch
    (contents), opens a pull request (pull-requests) and dispatches ci.yml (actions) with the run's token, which
    only the real run holds; a rehearsal still runs the body with --dry-run on the record push-image handed on."""
    # arrange
    job = workflow["jobs"]["pin-pr"]
    runs = [str(s.get("run", "")) for s in job["steps"]]

    # act
    real = job["steps"][runs.index('exec ./simplon.sh release pin-pr --tag "$RELEASE_VERSION"')]
    rehearsal = job["steps"][runs.index('exec ./simplon.sh release pin-pr --tag "$RELEASE_VERSION" --dry-run')]
    fetched = [s.get("with", {}).get("name") for s in _downloads(workflow, "pin-pr")]

    # assert
    assert job["permissions"] == {"contents": "write", "pull-requests": "write", "actions": "write",
                                  **START_IMAGE_SCOPE}
    assert real["env"] == {"GITHUB_TOKEN": "${{ secrets.GITHUB_TOKEN }}"}
    assert rehearsal["if"] == "${{ inputs.dry_run }}" and "env" not in rehearsal
    assert fetched == ["kernel-pushed"]


def _downloads(workflow, name) -> list[dict]:
    return [step for step in workflow["jobs"][name]["steps"]
            if str(step.get("uses", "")) == workflowgen.DOWNLOAD_ACTION]


def test_publish_downloads_dist_from_artifacts_before_it_reads_it(workflow):
    """The tag check (`release pypi`, si#916) and the PyPI upload read `dist/`, so the wheel `artifacts` built
    arrives before them, and `pypi` does not start when `artifacts` is red."""
    # arrange
    steps = workflow["jobs"][PUBLISH_JOB]["steps"]

    # act
    fetched = next(i for i, s in enumerate(steps)
                   if s.get("uses") == workflowgen.DOWNLOAD_ACTION and s["with"]["name"] == "dist")
    checked = next(i for i, s in enumerate(steps)
                   if str(s.get("run", "")).startswith("exec ./simplon.sh release pypi"))
    uploaded = next(i for i, s in enumerate(steps) if str(s.get("uses", "")).startswith("pypa/gh-action-pypi-publish"))

    # assert
    assert "artifacts" in workflow["jobs"][PUBLISH_JOB]["needs"]
    assert fetched < checked < uploaded


def test_push_image_consumes_the_evidence_the_artifacts_job_produced(workflow):
    # act
    names = [step["with"]["name"] for step in _downloads(workflow, "push-image")]

    # assert: the archive and its test record, from `artifacts`, which `push-image` waits for, and the
    # `published` record from `pypi` (si#916: the image follows the wheel)
    assert names == ["kernel-oci", "kernel-checked", "pypi-published"]
    assert "artifacts" in workflow["jobs"]["push-image"]["needs"]


def test_a_missing_artifact_fails_naming_it(workflow):
    """A promotion job whose artifact is not in the run goes red at the download, which names it
    (download-artifact@v4: "Artifact not found for name: <name>"), never a fallback build: no download step may
    carry `continue-on-error`, and no job-level one may mask it."""
    for name in PROMOTION_JOBS:
        # arrange
        job = workflow["jobs"][name]

        # act
        fetched = _downloads(workflow, name)

        # assert
        assert fetched, name
        assert all("continue-on-error" not in step for step in fetched), name
        assert "continue-on-error" not in job, name


def test_the_readme_releases_from_the_button():
    """si#491 acceptance 3: the docs describe the button, not `git tag && git push`. Read off the README's
    own section, so a second, older recipe left beside the new one is caught too."""
    # Arrange
    text = (ROOT / "README.md").read_text(encoding="utf-8")
    section = text.split("\n## Releasing\n", 1)[1].split("\n## ", 1)[0]

    # Assert
    assert "workflow_dispatch" in section and "dry_run" in section
    assert "./simplon.sh release tag v" not in section
    assert "git push origin v" not in section


def test_every_page_showing_simplons_typed_tag_says_the_button_replaced_it():
    """Final review of si#491, Important 3. A page that shows `./simplon.sh release tag v...` describes
    simplon's own loop, and since si#491 a typed tag releases nothing. Over the whole site, not a list of
    pages: the miss this test exists for was a page nobody listed."""
    # Arrange
    pages = sorted((ROOT / "src" / "site" / "content").rglob("*.md"))

    # Act
    stale = [p.relative_to(ROOT) for p in pages
             if "./simplon.sh release tag v" in (text := p.read_text(encoding="utf-8")) and "si#491" not in text]

    # Assert
    assert stale == []


def test_release_all_says_that_typed_in_a_checkout_it_pushes_the_tag(product):
    """Final review of si#491, Important 4. Typed locally, `release all` ends by pushing a public tag that no
    workflow watches any more - and if `main` then moves, the button refuses that version. Its help says so."""
    help_text = product.spec_for("release", "all").help
    assert "pushes the tag" in help_text and "button" in help_text
