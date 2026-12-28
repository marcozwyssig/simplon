"""si#1022, si#1190: a command that opens pull requests runs in a job of its own, which alone may write to the repository.
Through `support github workflows`, so what is read is the file a product commits."""
from __future__ import annotations

import textwrap

import pytest
import yaml

from simplon.manifest import context
from simplon.tasks import workflows

_HEAD = """
product: demo
tasks:
  ship: { impl: "simplon.test_impls:nullary", help: "Ship.", unattended: true }
artifacts:
  table: { kind: file, path: site/table.json }
"""
_TABLE = """
ci:
  test:
    commands:
      one: { task: ship }
      late: { task: ship, ci: { cadence: nightly } }
      table:
        task: "docs:workflows-census"
        token: app
        with: { owner: marco }
        produces: { file: table }
        ci: { cadence: nightly }
      table-pr: { task: "vcs:pull-request", consumes: { file: table }, ci: { cadence: nightly, timeout_minutes: 15 } }
"""
_PIN = """
ci:
  test:
    commands:
      one: { task: ship }
      pin:
        task: "vcs:maven-pin"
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
    # act
    files = generate(_TABLE)

    # assert: the reading job is what it is without the other one, and the table crosses between them
    nightly = files["ci-nightly.yml"]
    reads, writes = nightly["jobs"]["ci"], nightly["jobs"]["test-table-pr"]
    assert list(nightly["jobs"]) == ["ci", "test-table-pr"] and nightly["permissions"] == {"contents": "read"}
    assert "permissions" not in reads and writes["permissions"] == WRITES
    assert _lines(reads) == ["test late", "test table"] and _lines(writes) == ["test table-pr"]
    assert writes["needs"] == "ci" and "if" not in writes
    assert [step["with"]["name"] for step in writes["steps"] if "download-artifact" in step.get("uses", "")] == ["table"]
    assert "GITHUB_TOKEN" not in str(reads) and "GH_APP_TOKEN" not in str(writes)
    (step,) = [step for step in writes["steps"] if "test table-pr" in step.get("run", "")]
    assert step["env"]["GITHUB_TOKEN"] == "${{ secrets.GITHUB_TOKEN }}" and step["timeout-minutes"] == 15
    assert "write" not in str(files["ci.yml"]["permissions"]) and list(files["ci.yml"]["jobs"]) == ["ci"]


def test_the_reading_job_is_the_same_with_and_without_it(generate):
    alone = generate(_TABLE[:_TABLE.index("      table-pr")])["ci-nightly.yml"]["jobs"]["ci"]
    beside = generate(_TABLE)["ci-nightly.yml"]["jobs"]["ci"]

    assert [step for step in beside["steps"] if step in alone["steps"]] == alone["steps"]
    assert {key: value for key, value in beside.items() if key != "steps"} == {
        key: value for key, value in alone.items() if key != "steps"}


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
          gates: [{ name: suite, command: "test suite", results: clear }]
        ci:
          test:
            commands:
              suite: { task: ship, ci: { cadence: nightly, python: ["3.13"] } }
              one: { task: ship }
              report: { task: "test:report" }
              pin: { task: "vcs:maven-pin", with: { pin: m, registry: maven.pkg.github.com/o/m }, ci: { cadence: nightly } }
        """)

    # act
    jobs = generate(body)["ci-nightly.yml"]["jobs"]

    # assert
    assert "test-pin" in jobs and "test-pin" not in jobs["test-report"]["needs"]
    assert "Hand the test results to the report" not in str(jobs["test-pin"])


def test_on_a_push_or_a_pull_request_it_is_refused(generate):
    with pytest.raises(ValueError, match="opens pull requests, and it has no `cadence:`"):
        generate(_PIN.replace('ci: { cadence: "0 5 * * 1" }', ""))


@pytest.mark.parametrize("axis", ['python: ["3.13"]', "routes: [venv, container]"])
def test_with_cells_it_is_refused(generate, axis):
    with pytest.raises(ValueError, match="publishes"):
        generate(_PIN.replace("ci: { ", f"ci: {{ {axis}, "))


def test_a_nightly_a_release_runs_cannot_hold_it(generate):
    """The release calls that file and would have to hand it every scope it asks for."""
    body = _PIN.replace('        ci: { cadence: "0 5 * * 1" }\n', '      all: { help: All., depends_on: [test one, test pin], ci: { cadence: nightly } }\n')
    with pytest.raises(ValueError, match="publishes nothing"):
        generate(body)
