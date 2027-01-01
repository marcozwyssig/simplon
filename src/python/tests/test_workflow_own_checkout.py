"""A step that runs whatever the steps before it did starts the launcher only on the run's own checkout (si#1464)."""
from __future__ import annotations

import re
import textwrap

import pytest
import yaml

from simplon.manifest import artifactsection, catalogue, load as manifest_mod
from simplon.tasks import cipipeline, workflowgen

OWN = "steps.prepare_checkout.outcome == 'success'"

HEAD = """\
words: 2
commands:
  ship: { impl: "simplon.test_impls:nullary", help: "Ship.", unattended: true }
"""

#: A check-in, a gate with a stack, a cadence, a matrix, a report and a release.
BODY = """\
suites:
  runs:
    - { name: lab, suite: t, level: system, type: functional, junit: lab.xml, results: clear }
ci:
  build:
    tasks:
      app: { command: ship }
      late: { command: ship }
      down: { command: ship, after_all: true }
  test:
    tasks:
      price: { command: ship, level: unit, type: functional }
      cells: { command: ship, level: unit, type: functional, ci: { python: ['3.12'] } }
      shop: { command: ship, level: system, type: functional, ci: { cadence: nightly } }
      lab: { command: "test:suite", level: system, type: functional }
      failures: { command: "test:failures", after_all: true }
      evening: { depends_on: [lab, failures, down], help: "The lab.", ci: { gate: { label: needs-lab } } }
  release:
    tasks:
      check: { command: "release:check" }
      tag: { command: "release:tag", produces: { tag: tag } }
      all: { depends_on: [check, test price, tag], passes: [tag], stop_on_failure: true, help: "The release.", produces: { release: release } }
artifacts:
  tag: { kind: tag }
  release: { kind: release }
"""


#: A machine of the product's own, whose jobs begin with the preparation steps and end with a clean-up; and GitHub's.
MACHINES = pytest.mark.parametrize("machine", [
    "runner: { kind: self-hosted-debian, labels: [self-hosted, own] }\n", ""], ids=["own", "hosted"])


def _jobs(body: str) -> dict[str, dict]:
    text = HEAD + textwrap.dedent(body)
    data = yaml.safe_load(text)
    loaded = manifest_mod.load(text, catalogue=catalogue.load(), manifest_path="demo.yaml")
    return {f"{each.key}/{name}": job for each in cipipeline.workflows(loaded, data, product="demo")
            for name, job in yaml.safe_load(workflowgen.render(
                each, manifest=loaded, product="demo", source="demo.yaml",
                artifacts=artifactsection.declared(data)))["jobs"].items()}


def _starts(job: dict) -> list[dict]:
    return [step for step in job.get("steps", ()) if re.search(r"demo\.(sh|cmd)|matrix\.entry", str(step.get("run")))]


def _regardless(job: dict) -> list[dict]:
    """The launcher steps whose condition holds after a red step, so also after a checkout that was not done."""
    return [step for step in _starts(job) if re.search(r"\b(always|cancelled|failure)\(\)", str(step.get("if", "")))]


def _held(step: dict, job: dict) -> bool:
    """By the checkout itself, or by a step that is green only after a green checkout: a preparation step, or a start of
    the launcher before this one."""
    before = job["steps"][:job["steps"].index(step)]
    named = [each for each in before if f"steps.{each.get('id')}.outcome == 'success'" in step["if"]]
    return "||" not in step["if"] and any(
        str(each.get("uses", "")).startswith("actions/checkout@") or each["id"].startswith("prepare_") or each in _starts(job)
        for each in named)


@MACHINES
def test_no_step_of_a_derived_workflow_starts_the_launcher_without_the_runs_own_checkout(machine):
    # act
    jobs = _jobs(machine + BODY)
    found = {name: _regardless(job) for name, job in jobs.items()}

    # assert: every kind of such a step is there, or the test would hold over nothing
    runs = " ".join(str(step["run"]) for steps in found.values() for step in steps)
    assert ("disk-cleanup" in runs) is bool(machine)
    assert all(words in runs for words in ("test report", "test failures", "build down", "build late"))
    assert [(name, step) for name, steps in found.items() for step in steps if not _held(step, jobs[name])] == []


@MACHINES
def test_the_condition_names_the_checkout_of_its_own_job(machine):
    for name, job in _jobs(machine + BODY).items():
        named = [step["id"] for step in job.get("steps", ()) if str(step.get("uses", "")).startswith("actions/checkout@")
                 and "id" in step]
        assert named == (["prepare_checkout"] if OWN in str(job) else []), name


def _declared(steps: str, extra: str = "") -> list[dict]:
    body = f"""\
workflows:
  mine:
    path: .github/workflows/mine.yml
    exception: "a job of the test's own (si#1464)"
    on: {{ workflow_dispatch: null }}
    jobs:
      one:
        runs_on: ubuntu-latest
{textwrap.indent(textwrap.dedent(extra), " " * 8)}
        steps:
{textwrap.indent(textwrap.dedent(steps), " " * 10)}
ci:
  build:
    tasks:
      app: {{ command: ship }}
"""
    return _jobs(body)["mine/one"]["steps"]


@pytest.mark.parametrize("said, rendered", [
    ("always()", f"${{{{ always() && {OWN} }}}}"),
    ("${{ failure() }}", f"${{{{ failure() && {OWN} }}}}"),
    ("${{ always() || inputs.x }}", f"${{{{ (always() || inputs.x) && {OWN} }}}}"),
    ("!success()", f"${{{{ !success() && {OWN} }}}}"),
    ("ALWAYS( )", f"${{{{ ALWAYS( ) && {OWN} }}}}"),
    # text beside the expression: GitHub reads the whole as always true, so nothing that is put in would hold
    ("always() && ${{ inputs.x }}", "always() && ${{ inputs.x }}"),
    ("${{ always() }} && ${{ inputs.x }}", "${{ always() }} && ${{ inputs.x }}"),
    ("github.ref == 'refs/heads/main'", "github.ref == 'refs/heads/main'"),
])
def test_a_condition_a_product_wrote_is_kept_and_holds_the_checkout_too(said, rendered):
    steps = _declared(f"- {{ command: build app, if: \"{said}\" }}\n")
    assert steps[-1]["if"] == rendered


def test_a_script_of_a_product_that_starts_the_launcher_is_held_too():
    steps = _declared("- { run: ./demo.sh build app, if: always() }\n- { run: echo done, if: always() }\n")
    assert [step["if"] for step in steps[-2:]] == [f"${{{{ always() && {OWN} }}}}", "always()"]


def test_a_checkout_a_product_writes_itself_is_the_one_that_counts():
    # arrange: one without an id, one with an id of the product's
    own = "- {{ uses: actions/checkout@v4{} }}\n- {{ command: build app, if: always() }}\n"

    # act
    plain = _declared(own.format(""), "checkout: false")
    named = _declared(own.format(", id: mine"), "checkout: false")

    # assert
    assert plain[-1]["if"] == f"${{{{ always() && {OWN} }}}}" and plain[-2]["id"] == "prepare_checkout"
    assert named[-1]["if"] == "${{ always() && steps.mine.outcome == 'success' }}" and named[-2]["id"] == "mine"


def test_a_job_without_a_checkout_stays_as_it_is():
    steps = _declared("- { command: build app, if: always() }\n", "checkout: false")
    assert steps[-1]["if"] == "always()"
