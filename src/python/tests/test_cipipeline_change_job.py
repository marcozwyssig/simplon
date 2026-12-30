"""si#1190: a command that opens pull requests runs in a job of its own, which alone may write to the repository.
Through `support github workflows`, so what is read is the file a product commits."""
from __future__ import annotations

import textwrap

import pytest
import yaml

from simplon.manifest import context
from simplon.tasks import workflows

_HEAD = """
product: demo
words: 2
commands:
  ship: { impl: "simplon.test_impls:nullary", help: "Ship.", unattended: true }
"""
_PIN = """
ci:
  test:
    tasks:
      one: { command: ship, level: system, type: functional }
      pin:
        command: "vcs:maven-pin"
        level: system
        type: functional
        with: { pin: massiv, registry: maven.pkg.github.com/o/massiv }
        ci: { cadence: "0 5 * * 1" }
"""
WRITES = {"contents": "write", "pull-requests": "write", "actions": "write"}


@pytest.fixture
def generate(tmp_path, monkeypatch):
    def run(body: str, head: str = _HEAD) -> dict[str, dict]:
        (tmp_path / "demo.yaml").write_text(head + body, encoding="utf-8")
        monkeypatch.setattr(context, "_current", context.ProductContext("demo", tmp_path, tmp_path / "demo.yaml"))
        assert workflows.generate() == 0
        return {path.name: yaml.safe_load(path.read_text()) for path in (tmp_path / ".github/workflows").glob("*.yml")}
    return run


def _lines(job: dict) -> list[str]:
    return [step["run"].split("./demo.sh ")[1] for step in job["steps"] if "exec ./demo.sh " in step.get("run", "")]


def test_only_the_job_that_opens_the_pull_request_may_write(generate):
    # arrange
    late = _PIN.replace("      pin:\n", '      late: { command: ship, level: system, type: functional, ci: { cadence: nightly } }\n      pin:\n').replace(
        'cadence: "0 5 * * 1"', "cadence: nightly, timeout_minutes: 15")
    alone = late[:late.index("      pin:\n")]

    # act
    without, files = generate(alone)["ci-nightly.yml"], generate(late)

    # assert: every other job is what it is without the pin
    nightly = files["ci-nightly.yml"]
    assert list(nightly["jobs"]) == ["ci", "test-pin"] and nightly["permissions"] == {"contents": "read"}
    assert nightly["jobs"]["ci"] == without["jobs"]["ci"] and "permissions" not in nightly["jobs"]["ci"]
    pin = nightly["jobs"]["test-pin"]
    assert pin["permissions"] == {**WRITES, "packages": "read"} and _lines(pin) == ["test pin"]
    (step,) = [step for step in pin["steps"] if "test pin" in step.get("run", "")]
    assert step["env"]["GITHUB_TOKEN"] == "${{ secrets.GITHUB_TOKEN }}" and step["timeout-minutes"] == 15
    assert list(files["ci.yml"]["jobs"]) == ["ci"] and "write" not in str(files["ci.yml"]["permissions"])


def test_a_run_with_nothing_else_is_that_job_alone(generate):
    # act
    scheduled = generate(_PIN)["ci-scheduled.yml"]

    # assert: on its own schedule, as every job of the file, and it may read packages
    assert list(scheduled["jobs"]) == ["test-pin"]
    job = scheduled["jobs"]["test-pin"]
    assert job["permissions"] == {**WRITES, "packages": "read"}
    assert "github.event.schedule == '0 5 * * 1'" in job["if"]
    assert _lines(job) == ["test pin"]


def test_the_report_of_a_nightly_does_not_wait_for_it(generate):
    # arrange: two test levels in two jobs, so the report is a job of its own
    body = textwrap.dedent("""
        suites:
          reports: build/reports
          runs: [{ name: suite, command: "test suite", results: clear }]
        ci:
          test:
            tasks:
              suite: { command: ship, level: system, type: functional, ci: { cadence: nightly, python: ["3.13"] } }
              one: { command: ship, level: system, type: functional }
              report: { command: "test:report" }
              pin: { command: "vcs:maven-pin", level: system, type: functional, with: { pin: m, registry: maven.pkg.github.com/o/m }, ci: { cadence: nightly } }
        """)

    # act
    jobs = generate(body)["ci-nightly.yml"]["jobs"]

    # assert
    assert "test-pin" in jobs and "test-pin" not in jobs["test-report"]["needs"]
    assert "Hand the test results to the report" not in str(jobs["test-pin"])


def test_on_a_push_or_a_pull_request_it_is_refused(generate):
    with pytest.raises(ValueError, match="opens pull requests, and it has no `cadence:`"):
        generate(_PIN.replace('ci: { cadence: "0 5 * * 1" }', ""))


def test_behind_a_gate_it_is_refused(generate):
    body = _PIN.replace('        ci: { cadence: "0 5 * * 1" }\n',
                        "      asked: { help: Asked., depends_on: [test pin], ci: { gate: { label: pin } } }\n")
    with pytest.raises(ValueError, match="'test pin' opens pull requests, and it is a member of the gate of `test asked`"):
        generate(body)


def test_as_a_preparation_of_every_job_it_is_refused(generate):
    with pytest.raises(ValueError, match="'test pin' opens pull requests, and `ci: prepare:` names it"):
        generate(_PIN.replace("ci:\n", "ci:\n  prepare: [test pin]\n", 1))


@pytest.mark.parametrize("axis", ['python: ["3.13"]', "routes: [venv, container]"])
def test_with_cells_it_is_refused(generate, axis):
    with pytest.raises(ValueError, match="publishes"):
        generate(_PIN.replace("ci: { ", f"ci: {{ {axis}, "))


def test_a_nightly_a_release_runs_cannot_hold_it(generate):
    """The release calls that file and would have to hand it every scope it asks for."""
    body = _PIN.replace('        ci: { cadence: "0 5 * * 1" }\n', '      all: { help: All., depends_on: [test one, test pin], ci: { cadence: nightly } }\n')
    with pytest.raises(ValueError, match="publishes nothing"):
        generate(body)
