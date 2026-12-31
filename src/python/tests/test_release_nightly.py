"""si#1167 (release half) and si#1180: release.yml runs the complete test - the nightly file - after the tag and before
anything it publishes, and the kernel derives no publish.yml.

Marco, 2026-12-14, option A: the release calls the SAME nightly file (`workflow_call`), the one 0.63.0 derives for an
aggregate with `ci: { cadence: nightly }` alone, on the commit the `release` job fixed. Every publishing job waits
for it; `artifacts` builds beside it. The nightly still publishes nothing and keeps its own schedule.
"""
from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from simplon.manifest import artifactsection
from simplon.manifest import catalogue as catalogue_mod
from simplon.manifest import load as manifest_mod
from simplon.tasks import workflowgen, workflows

#: Which steps a manifest gives is said exactly here; the report the kernel adds has `test_placed_report.py`.
pytestmark = pytest.mark.usefixtures("no_placed_report")

_PRODUCT = """
product: app
words: 2
commands:
  ship: { impl: "simplon.test_impls:nullary", help: "Ship.", unattended: true }
artifacts:
  app:
    kind: image
    registry: ghcr.io/owner
    repository: app
    dockerfile: Dockerfile
    context: "."
    platforms: [linux/amd64]
  app-oci: { kind: directory, path: build/image }
  app-checked: { kind: test-result, path: build/test/app-checked.json }
  app-release: { kind: release }
ci:
  build:
    tasks:
      build: { command: "build:image", produces: { image: app, archive: app-oci } }
  test:
    tasks:
      unit: { command: ship, level: unit, type: functional }
      image: { command: "test:image", level: system, consumes: { image: app }, produces: { test-result: app-checked },
               with: { argv: "app --help", expect: "usage" } }
      system: { command: ship, level: system, type: functional }
NIGHTLIES
  release:
    tasks:
      check: { command: "release:check" }
      tag: { command: "release:tag" }
      image:
        command: "release:image"
        consumes: { image: app, archive: app-oci, evidence: [app-checked] }
        with: { also: [latest] }
      all: { depends_on: [check, tag], passes: [tag], produces: { release: app-release }, stop_on_failure: true,
             help: p }
"""

_ONE = """      nightly: { depends_on: [system], ci: { cadence: nightly }, help: n }
"""
_TWO = _ONE + """      acceptance: { depends_on: [unit], ci: { cadence: nightly }, help: a }
"""


def _rendered(text: str, tmp_path: Path) -> dict[str, dict]:
    """Every generated workflow of `text`, parsed back, by file name."""
    manifest = manifest_mod.load(text, catalogue=catalogue_mod.load(), manifest_path="app.yaml")
    data = yaml.safe_load(text)
    out = {}
    for workflow in workflows.assemble(manifest, data, product="app", root=tmp_path):
        if workflow.generated:
            out[workflow.path.rsplit("/", 1)[-1]] = yaml.safe_load(workflowgen.render(
                workflow, manifest=manifest, product="app", source="app.yaml", environments=data,
                artifacts=artifactsection.declared(data)))
    return out


def _needs(job: dict) -> list[str]:
    needs = job.get("needs") or []
    return [needs] if isinstance(needs, str) else list(needs)


def test_the_release_runs_the_nightly_after_the_tag_and_before_every_publishing_job(tmp_path):
    # act
    release = _rendered(_PRODUCT.replace("NIGHTLIES\n", _ONE), tmp_path)["release.yml"]

    # assert: one job runs the nightly file, right after `release`, on the commit `release` fixed
    jobs = release["jobs"]
    order = list(jobs)
    assert order[:2] == ["release", "ci-test-nightly"]
    call = jobs["ci-test-nightly"]
    assert call["uses"] == "./.github/workflows/ci-test-nightly.yml"
    assert _needs(call) == ["release"]
    assert call["with"] == {"commit": "${{ needs.release.outputs.commit }}"}
    assert call["secrets"] == "inherit"
    assert "runs-on" not in call and "steps" not in call
    # assert: every job that publishes waits for it; `artifacts` builds beside it
    publishing = [key for key in order[2:] if key != "artifacts"]
    assert publishing == ["image"]
    for key in publishing:
        assert "ci-test-nightly" in _needs(jobs[key]), key
    assert "ci-test-nightly" not in _needs(jobs["artifacts"])


def test_the_nightly_checks_out_the_tagged_commit_when_called_and_writes_nothing(tmp_path):
    # act
    files = _rendered(_PRODUCT.replace("NIGHTLIES\n", _ONE), tmp_path)

    # assert: the nightly keeps its schedule and dispatch, and takes the release's call with the commit
    nightly = files["ci-test-nightly.yml"]
    on = workflowgen.trigger_of(nightly)
    assert set(on) == {"schedule", "workflow_dispatch", "workflow_call"}
    assert on["workflow_call"]["inputs"]["commit"]["required"] is False
    (job,) = nightly["jobs"].values()
    checkout = next(step for step in job["steps"] if str(step.get("uses", "")).startswith("actions/checkout"))
    assert checkout["with"]["ref"] == "${{ inputs.commit || github.sha }}"
    # a release's run queues apart from the schedule's, so neither displaces the other
    assert job["concurrency"]["group"] == "ci-test-nightly-${{ inputs.commit || github.ref }}"
    # assert: no write scope in the nightly, nor on the job that calls it (which bounds what it may have)
    # a job's own `permissions:` replaces the workflow's, so the callee asks for the job's when it has them
    callee = job.get("permissions", nightly.get("permissions", {}))
    caller = files["release.yml"]["jobs"]["ci-test-nightly"]["permissions"]
    assert callee and all(access == "read" for access in callee.values()), callee
    assert caller and all(access == "read" for access in caller.values()), caller
    # GitHub refuses a called workflow that asks for more than its caller grants, so the caller covers every scope
    assert set(callee) <= set(caller), (callee, caller)


def test_every_nightly_is_run_and_every_publishing_job_waits_for_all(tmp_path):
    # act
    jobs = _rendered(_PRODUCT.replace("NIGHTLIES\n", _TWO), tmp_path)["release.yml"]["jobs"]

    # assert
    assert list(jobs)[1:3] == ["ci-test-nightly", "ci-test-acceptance"]
    assert {"ci-test-nightly", "ci-test-acceptance"} <= set(_needs(jobs["image"]))


def test_without_a_nightly_the_release_runs_no_test_job_and_says_why(tmp_path):
    # arrange
    text = _PRODUCT.replace("NIGHTLIES\n", "")
    manifest = manifest_mod.load(text, catalogue=catalogue_mod.load(), manifest_path="app.yaml")

    # act
    release = next(w for w in workflows.assemble(manifest, yaml.safe_load(text), product="app", root=tmp_path)
                   if w.key == "release")

    # assert
    assert not any(job.calls for job in release.jobs)
    assert "no complete test runs before the publishing jobs" in release.jobs[0].note


def test_a_nightly_without_a_release_takes_no_call(tmp_path):
    # arrange: the same product without its release aggregate
    text = _PRODUCT.replace("NIGHTLIES\n", _ONE).replace(
        "      all: { depends_on: [check, tag], passes: [tag], produces: { release: app-release }, "
        "stop_on_failure: true,\n             help: p }\n", "")

    # act
    files = _rendered(text, tmp_path)

    # assert
    assert "release.yml" not in files
    assert "workflow_call" not in workflowgen.trigger_of(files["ci-test-nightly.yml"])


def test_the_publish_shape_is_refused_naming_release_yml():
    # arrange: si#994's shape, which derived publish.yml
    text = _PRODUCT.replace("NIGHTLIES\n", "").replace(
        "      all: { depends_on: [check, tag], passes: [tag], produces: { release: app-release }, "
        "stop_on_failure: true,\n             help: p }\n",
        "      publish: { depends_on: [release image], passes: [tag], ci: { publish: [push, dispatch] }, help: p }\n")

    # act / assert
    with pytest.raises(ValueError, match=r"aggregate 'release publish' declares `ci: publish:`, and the kernel "
                                         r"derives no publish.yml any more \(si#1180\).*release\.yml.*the nightly"):
        manifest_mod.load(text, catalogue=catalogue_mod.load(), manifest_path="app.yaml")
