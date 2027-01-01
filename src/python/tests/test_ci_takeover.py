"""si#1436: `ci: take_over: true` - a push to the default branch takes over a green run of ci.yml for the same content.

The deciding script is run as it is rendered, with bash and the real `jq`, against a `gh` on PATH that answers from files:
a stand-in of GitHub's API, which holds what the four calls answered on 2026-12-28 and no more. What it cannot say is
whether GitHub still answers in that shape; there every filter finds nothing and the run does its own work.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import textwrap
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
import yaml

from ghstub import calls_made, gh_on_path
from simplon.manifest import catalogue, context, load as manifest_mod
from simplon.model import artifactschema
from simplon.tasks import cipipeline
from simplon.tasks import workflows as workflows_task

#: Which steps a manifest gives is said exactly here; the report the kernel adds has `test_placed_report.py`.
pytestmark = pytest.mark.usefixtures("no_placed_report")

_CI = ".github/workflows/ci.yml"

_HEAD = """
words: 2
commands:
  ship: { impl: "simplon.test_impls:nullary", help: "Ship." }
artifacts:
  doc: { kind: file, path: build/doc.txt }
"""
_TREE = """
ci:
  take_over: true
  build:
    tasks:
      app: { command: "toolchain:run", unattended: true, produces: { out: doc } }
  test:
    tasks:
      one: { command: "toolchain:run", level: system, type: functional, unattended: true, consumes: { source: doc } }
      cells: { command: ship, level: system, type: functional, unattended: true, ci: { python: ["3.13", "3.14"] } }
      notes: { command: "test:release-notes" }
"""


def _load(text: str):
    return manifest_mod.load(_HEAD + textwrap.dedent(text), catalogue=catalogue.load(), manifest_path="demo.yaml")


def _ci(tmp_path: Path, monkeypatch, text: str = _TREE) -> tuple[dict, str]:
    tmp_path.mkdir(exist_ok=True)
    manifest = tmp_path / "demo.yaml"
    manifest.write_text(_HEAD + textwrap.dedent(text), encoding="utf-8")
    monkeypatch.setattr(context, "_current", context.ProductContext(name="demo", root=tmp_path, manifest_path=manifest))
    assert workflows_task.generate() == 0
    written = (tmp_path / _CI).read_text(encoding="utf-8")
    return yaml.safe_load(written), written


def _runs(job: dict) -> list[str]:
    return [step["run"].removeprefix("exec ./demo.sh ") for step in job["steps"]
            if str(step.get("run", "")).startswith("exec ./demo.sh ") and " disk" not in step["run"]]


# --- the switch ---------------------------------------------------------------------------------------------------


def test_the_switch_is_off_until_it_is_written(tmp_path, monkeypatch):
    assert _load(_TREE).take_over is True
    assert _load(_TREE.replace("  take_over: true\n", "")).take_over is False
    off, _ = _ci(tmp_path / "off", monkeypatch, _TREE.replace("true\n  build", "false\n  build"))
    unwritten, _ = _ci(tmp_path / "unwritten", monkeypatch, _TREE.replace("  take_over: true\n", ""))
    assert off == unwritten and "takeover" not in off["jobs"] and "history" not in off["jobs"]


@pytest.mark.parametrize("value", ['"true"', "1", "[true]", "push"])
def test_a_switch_that_is_no_boolean_is_refused(value):
    with pytest.raises(ValueError, match=r"`ci: take_over:` is `true` .* or `false`"):
        _load(_TREE.replace("take_over: true", f"take_over: {value}"))


def test_the_switch_beside_a_ci_workflow_of_the_products_own_is_refused(tmp_path, monkeypatch):
    text = _TREE.replace("      notes: { command: \"test:release-notes\" }\n", "") + textwrap.dedent("""
        workflows:
          ci:
            exception: "a test fixture"
            on: [push]
            jobs:
              one: { runs-on: ubuntu-latest, steps: [{ command: test one }] }
        """)
    with pytest.raises(ValueError, match=r"`ci: take_over: true` shapes the derived ci.yml, and the manifest declares"):
        _ci(tmp_path, monkeypatch, text)


# --- the mark of a command ----------------------------------------------------------------------------------------


def test_the_catalogue_marks_the_tasks_that_read_the_history():
    assert artifactschema.READS_HISTORY == {"test:release-notes", "test:stale-branch"}
    assert artifactschema.READS_HISTORY <= set(catalogue.load().commands)


@pytest.mark.parametrize("value", ["false", '"true"', "1"])
def test_a_mark_that_is_not_true_is_refused(value):
    with pytest.raises(ValueError, match=r"'test one' declares `ci: after_take_over: .*is `true`"):
        _load(_TREE.replace('one: { command: "toolchain:run", level: system, type: functional, unattended: true,',
                            f"one: {{ command: 'toolchain:run', level: system, type: functional, unattended: true, ci: {{ after_take_over: {value} }},"))


_MARKED = _TREE.replace('one: { command: "toolchain:run", level: system, type: functional, unattended: true, consumes: { source: doc } }',
                        'one: { command: "toolchain:run", level: system, type: functional, unattended: true, ci: { after_take_over: true } }')


@pytest.mark.parametrize("text", [
    _MARKED.replace("take_over: true\n  build", "take_over: false\n  build"),
    _MARKED.replace("{ after_take_over: true }", "{ after_take_over: true, cadence: nightly }"),
    _MARKED.replace("ci: { after_take_over: true }", "after_all: true, ci: { after_take_over: true }"),
], ids=["switched off", "nightly", "after all"])
def test_a_mark_nothing_reads_is_refused(tmp_path, monkeypatch, text):
    with pytest.raises(ValueError, match=r"'test one' declares `ci: after_take_over: true`, and nothing reads it"):
        _ci(tmp_path, monkeypatch, text)


def test_a_marked_command_that_takes_what_a_job_not_run_makes_is_refused(tmp_path, monkeypatch):
    text = _TREE.replace('one: { command: "toolchain:run", level: system, type: functional, unattended: true,',
                         'one: { command: "toolchain:run", level: system, type: functional, unattended: true, ci: { after_take_over: true },')
    with pytest.raises(ValueError, match=r"'test one' runs even where a run was taken over.*'doc'.*'build app'"):
        _ci(tmp_path, monkeypatch, text)
    # the way out it names: the maker marked too, and both run there
    both = text.replace("unattended: true, produces", "unattended: true, ci: { after_take_over: true }, produces")
    doc, _ = _ci(tmp_path / "both", monkeypatch, both)
    assert _runs(doc["jobs"]["history"]) == ["build app", "test one", "test notes"]


# --- the jobs -----------------------------------------------------------------------------------------------------


def test_the_deciding_job_is_hosted_reads_only_and_cannot_turn_the_run_red(tmp_path, monkeypatch):
    doc, text = _ci(tmp_path, monkeypatch)
    assert next(iter(doc["jobs"])) == "takeover"
    job = doc["jobs"]["takeover"]
    assert job["runs-on"] == "ubuntu-latest"
    assert job["if"] == "github.event_name == 'push' && github.ref == 'refs/heads/main'"
    assert job["permissions"] == {"actions": "read", "contents": "read"}
    assert job["continue-on-error"] is True and job["timeout-minutes"] == 5
    assert not [step for step in job["steps"] if "checkout" in str(step.get("uses", ""))]
    assert "./demo.sh" not in str(job) and "${{" not in job["steps"][0]["run"]
    assert json.loads(job["steps"][0]["env"]["PLANNED"]) == [{"job": "ci", "cells": []}, {"job": "test-cells-python", "cells": ["3.13", "3.14"]}]
    said = " ".join(line.strip().removeprefix("#").strip() for line in text.splitlines() if line.strip().startswith("#"))
    assert "cache" in said and "trigger: push" in said


def test_every_other_job_waits_for_it_and_runs_unless_a_run_was_taken_over(tmp_path, monkeypatch):
    doc, _ = _ci(tmp_path, monkeypatch)
    for key in ("ci", "test-cells-python"):
        assert doc["jobs"][key]["needs"] == "takeover"
        assert doc["jobs"][key]["if"] == "${{ !cancelled() && needs.takeover.outputs.run == '' }}"
    history = doc["jobs"]["history"]
    assert history["needs"] == "takeover" and history["if"] == "${{ !cancelled() && needs.takeover.outputs.run != '' }}"
    assert _runs(history) == ["test release-notes"] or _runs(history) == ["test notes"]
    assert set(doc["jobs"]) == {"takeover", "ci", "test-cells-python", "history"}


def test_a_product_with_nothing_that_reads_the_history_gets_no_job_for_it(tmp_path, monkeypatch):
    doc, _ = _ci(tmp_path, monkeypatch, _TREE.replace("      notes: { command: \"test:release-notes\" }\n", ""))
    assert "takeover" in doc["jobs"] and "history" not in doc["jobs"]


def test_a_marked_command_with_cells_of_its_own_always_runs_and_is_not_asked_of_the_other_run(tmp_path, monkeypatch):
    text = _TREE.replace('ci: { python: ["3.13", "3.14"] }', "ci: { platforms: [macos-arm64], after_take_over: true }")
    doc, _ = _ci(tmp_path, monkeypatch, text)
    cells = next(job for key, job in doc["jobs"].items() if key.startswith("test-cells"))
    assert "needs" not in cells and "if" not in cells
    assert json.loads(doc["jobs"]["takeover"]["steps"][0]["env"]["PLANNED"]) == [{"job": "ci", "cells": []}]
    assert _runs(doc["jobs"]["history"]) == ["test notes"]


_LEVELS = """
ci:
  take_over: true
  build:
    tasks:
      app: { command: "toolchain:run", unattended: true, produces: { out: doc } }
  test:
    tasks:
      suite: { command: "test:suite", level: unit, type: functional, with: { paths: [t], requirements: r.txt, image: host }, ci: { python: ["3.13", "3.14"] } }
      mac: { command: "toolchain:run", level: system, type: functional, unattended: true, consumes: { source: doc }, ci: { platforms: [macos-arm64] } }
      report: { command: "test:report" }
"""


def test_a_job_that_takes_files_still_waits_for_the_job_that_makes_them(tmp_path, monkeypatch):
    doc, _ = _ci(tmp_path, monkeypatch, _LEVELS)
    mac = next(job for key, job in doc["jobs"].items() if key.startswith("test-mac"))
    assert mac["needs"] == ["takeover", "ci"]
    assert mac["if"] == "${{ !cancelled() && needs.takeover.outputs.run == '' && needs.ci.result == 'success' }}"


def test_the_report_job_still_runs_after_a_red_job(tmp_path, monkeypatch):
    doc, _ = _ci(tmp_path, monkeypatch, _LEVELS)
    report = doc["jobs"][cipipeline.REPORT_JOB]
    assert report["needs"][0] == "takeover" and "ci" in report["needs"]
    assert report["if"] == "${{ !cancelled() && needs.takeover.outputs.run == '' }}"
    assert {"job": cipipeline.REPORT_JOB, "cells": []} in json.loads(doc["jobs"]["takeover"]["steps"][0]["env"]["PLANNED"])


def test_the_report_of_the_other_run_is_copied_and_a_copy_that_failed_is_said(tmp_path, monkeypatch):
    doc, _ = _ci(tmp_path, monkeypatch, _LEVELS)
    _, fetch, put, lost = doc["jobs"]["takeover"]["steps"]
    assert fetch["with"]["name"] == put["with"]["name"] == "allure-report"
    assert fetch["with"]["run-id"] == "${{ steps.takeover.outputs.run }}"
    assert fetch["if"] == "steps.takeover.outputs.run != ''" and fetch["continue-on-error"] is True
    assert put["if"] == "steps.report.outcome == 'success'" and put["continue-on-error"] is True
    assert "::warning title=" in lost["run"]
    # without a report in the product's CI there is none to copy
    bare, _ = _ci(tmp_path / "bare", monkeypatch)
    assert len(bare["jobs"]["takeover"]["steps"]) == 1


def test_handoffs_through_the_cache_are_not_cleaned_up_after_a_run_that_made_none(tmp_path, monkeypatch):
    doc, _ = _ci(tmp_path, monkeypatch, "handoffs: cache\n" + _LEVELS)
    last = doc["jobs"][list(doc["jobs"])[-1]]
    assert last["permissions"] == {"actions": "write"}
    for key, job in doc["jobs"].items():
        needs = job.get("needs", [])
        assert isinstance(needs, str) or len(needs) == len(set(needs)), (key, needs)
    assert "needs.takeover.outputs.run == ''" in last["if"] and "needs.ci.result != 'failure'" in last["if"]
    assert "test-report" not in last["if"]  # it only reports (si#1471)


# --- the script ---------------------------------------------------------------------------------------------------

_MINE, _THEIRS, _CONTENT = "a" * 40, "b" * 40, "c" * 40
_REPO = "repos/o/demo"


_PUSHES = f"{_REPO}/actions/workflows/ci.yml/runs?event=push&per_page=100"
_DISPATCHES = _PUSHES.replace("event=push", "event=workflow_dispatch")
_THEIR_JOBS = f"{_REPO}/actions/runs/7/attempts/2/jobs?per_page=100"


def _ago(**past) -> str:
    return (datetime.now(timezone.utc) - timedelta(**past)).strftime("%Y-%m-%dT%H:%M:%SZ")


def _run(**other) -> dict:
    return {"id": 7, "run_attempt": 2, "event": "workflow_dispatch", "status": "completed", "conclusion": "success",
            "path": _CI, "head_sha": _THEIRS, "head_repository": {"full_name": "o/demo"}, "html_url": "https://gh/run/7",
            "run_started_at": _ago(hours=3),
            "head_commit": {"tree_id": _CONTENT}, **other}


def _job(name: str, **other) -> dict:
    return {"name": name, "status": "completed", "conclusion": "success", "started_at": _ago(hours=2), **other}


_JOBS = [_job("ci"), _job("test-cells-python (3.13)"), _job("test-cells-python (3.14)")]


def _asked(tmp_path: Path, monkeypatch, *, runs=(), jobs=None, answers=None, **env):
    """The rendered script, run: `runs` are the hand-started runs GitHub lists, `answers` replaces an answer by its path."""
    doc, _ = _ci(tmp_path / "product", monkeypatch)
    step = doc["jobs"]["takeover"]["steps"][0]
    jobs = _JOBS if jobs is None else jobs
    known = {f"{_REPO}/git/commits/{_MINE}": {"tree": {"sha": _CONTENT}},
             f"{_REPO}/git/commits/{_THEIRS}": {"tree": {"sha": _CONTENT}},
             f"{_REPO}/actions/workflows/ci.yml/runs?event=push&per_page=100": {"workflow_runs": []},
             f"{_REPO}/actions/workflows/ci.yml/runs?event=workflow_dispatch&per_page=100":
                 {"workflow_runs": list(runs)},
             f"{_REPO}/actions/runs/7/attempts/2/jobs?per_page=100": {"total_count": len(jobs), "jobs": jobs},
             **(answers or {})}
    answered = tmp_path / "answers"
    answered.mkdir()
    cases = []
    for at, (path, body) in enumerate(known.items()):
        if body is not None:
            (answered / str(at)).write_text(body if isinstance(body, str) else json.dumps(body), encoding="utf-8")
            cases.append(f"'api {path}') cat '{answered}/{at}' ;;")
    bin_dir, calls = gh_on_path(tmp_path, 'case "$*" in\n' + "\n".join(cases) + "\n*) echo 'HTTP 404' >&2; exit 1 ;;\nesac\n")
    output, summary = tmp_path / "output", tmp_path / "summary"
    output.touch()
    summary.touch()
    done = subprocess.run(
        ["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", step["run"]], capture_output=True, text=True, timeout=60,
        env={"PATH": f"{bin_dir}:{os.environ['PATH']}", "TMPDIR": str(tmp_path), "GITHUB_OUTPUT": str(output),
             "GITHUB_STEP_SUMMARY": str(summary), "GITHUB_REPOSITORY": "o/demo", "GITHUB_SHA": _MINE, "GITHUB_RUN_ID": "9",
             "GITHUB_RUN_ATTEMPT": "1", "PLANNED": step["env"]["PLANNED"], "FORCED": "false", **env})
    assert done.returncode == 0, done.stdout + done.stderr
    return output.read_text(encoding="utf-8"), summary.read_text(encoding="utf-8"), done.stdout, calls_made(calls)


def test_a_green_run_of_the_same_content_is_taken_over_and_named(tmp_path, monkeypatch):
    output, summary, _, _ = _asked(tmp_path, monkeypatch, runs=[_run()])
    assert output == "run=7\nurl=https://gh/run/7\n"
    assert "Taken over" in summary and "https://gh/run/7" in summary and _CONTENT in summary


def test_a_push_run_counts_too(tmp_path, monkeypatch):
    listed = f"{_REPO}/actions/workflows/ci.yml/runs?event=push&per_page=100"
    output, _, _, _ = _asked(tmp_path, monkeypatch, answers={listed: {"workflow_runs": [_run(event="push")]}})
    assert output.startswith("run=7\n")


_JOBS_OF_8 = f"{_REPO}/actions/runs/8/attempts/2/jobs?per_page=100"


@pytest.mark.parametrize(("newer", "why"), [
    ({"conclusion": "failure"}, "ended failure"),
    ({"conclusion": "cancelled"}, "ended cancelled"),
    ({"status": "in_progress", "conclusion": None}, "has not ended"),
    ({"status": "queued", "conclusion": None}, "has not ended"),
    ({"status": None, "conclusion": None}, "has not ended"),
])
def test_an_older_green_run_does_not_outweigh_the_newest_one(tmp_path, monkeypatch, newer, why):
    runs = [_run(), _run(id=8, html_url="https://gh/run/8", run_started_at=_ago(hours=1), **newer)]
    output, summary, log, _ = _asked(tmp_path, monkeypatch, runs=runs)
    assert output == "" and "https://gh/run/8" in summary and why in log


def test_the_newest_run_is_the_one_started_last_and_not_the_one_with_the_highest_number(tmp_path, monkeypatch):
    """Run 7 was started again after run 8 had gone red, and went green. A push run and a run by hand compare too."""
    red = _run(id=8, event="push", conclusion="failure", run_started_at=_ago(hours=5))
    output, _, _, _ = _asked(tmp_path, monkeypatch, runs=[_run()], answers={_PUSHES: {"workflow_runs": [red]}})
    assert output.startswith("run=7\n")


def test_an_unfinished_run_of_the_content_holds_back_a_newer_green_one(tmp_path, monkeypatch):
    waiting = _run(id=8, status="waiting", conclusion=None, html_url="https://gh/run/8", run_started_at=_ago(hours=5))
    output, summary, _, _ = _asked(tmp_path, monkeypatch, runs=[_run(), waiting])
    assert output == "" and "https://gh/run/8" in summary


def test_a_cell_is_asked_by_its_name(tmp_path, monkeypatch):
    twice = [_job("ci"), _job("test-cells-python (3.13)"), _job("test-cells-python (3.13)")]
    output, _, log, _ = _asked(tmp_path, monkeypatch, runs=[_run()], jobs=twice)
    assert output == "" and "'test-cells-python (3.1" in log
    # GitHub names a platform cell by every value of its row, the cell first
    wide = [_job("ci"), _job("test-cells-python (3.13, ubuntu-latest, x86_64)"), _job("test-cells-python (3.14, a, b)")]
    (tmp_path / "wide").mkdir()
    output, _, _, _ = _asked(tmp_path / "wide", monkeypatch, runs=[_run()], jobs=wide)
    assert output.startswith("run=7\n")


def test_every_wait_together_fits_into_the_time_of_the_job(tmp_path, monkeypatch):
    """A slow GitHub ends in "do the work", said in the log, and not in a job that is cut off."""
    doc, _ = _ci(tmp_path / "levels", monkeypatch, _LEVELS)
    job = doc["jobs"]["takeover"]
    asks, fetch, put, _ = job["steps"]
    _, _, _, calls = _asked(tmp_path, monkeypatch, runs=[_run()])
    ends, waits = re.search(r"timeout -k (\d+) (\d+) gh api", asks["run"]).groups()
    seconds = len(calls.splitlines()) * (int(ends) + int(waits)) + 60 * (fetch["timeout-minutes"] + put["timeout-minutes"])
    assert asks["run"].count("gh api") == 1 and seconds < 60 * job["timeout-minutes"]


@pytest.mark.parametrize(("given", "why"), [
    ({"GITHUB_RUN_ATTEMPT": "2"}, "started again by hand"),
    ({"FORCED": "true"}, "forced"),
    ({"FORCED": ""}, "forced"),
    ({"answers": {f"{_REPO}/git/commits/{_MINE}": None}}, "GitHub did not answer"),
    ({"answers": {f"{_REPO}/git/commits/{_MINE}": {}}}, "named no content"),
    ({"answers": {_PUSHES: None}}, "GitHub did not answer"),
    ({"answers": {_DISPATCHES: None}}, "GitHub did not answer"),
    ({"answers": {_DISPATCHES: "<html>"}}, "could not be read"),
    ({"runs": []}, "no run of this content"),
    ({"runs": [_run(head_commit={"tree_id": "d" * 40})]}, "no run of this content"),
    ({"runs": [_run(head_commit=None)]}, "no run of this content"),
    ({"runs": [_run(event="pull_request")]}, "no run of this content"),
    ({"runs": [_run(path=".github/workflows/other.yml")]}, "no run of this content"),
    ({"runs": [_run(head_repository={"full_name": "x/demo"})]}, "no run of this content"),
    ({"runs": [_run(head_repository=None)]}, "no run of this content"),
    ({"runs": [_run(status="in_progress", conclusion=None)]}, "has not ended"),
    ({"runs": [_run(conclusion="failure")]}, "ended failure"),
    ({"runs": [_run(id=9)]}, "no run of this content"),
    ({"runs": [_run()], "answers": {f"{_REPO}/git/commits/{_THEIRS}": {"tree": {"sha": "d" * 40}}}}, "other content"),
    ({"runs": [_run()], "answers": {f"{_REPO}/git/commits/{_THEIRS}": None}}, "GitHub did not answer"),
    ({"runs": [_run()], "answers": {_THEIR_JOBS: None}}, "GitHub did not answer"),
    ({"runs": [_run()], "answers": {_THEIR_JOBS: {"total_count": 101, "jobs": _JOBS}}}, "more than 100 jobs"),
    ({"runs": [_run()], "answers": {_THEIR_JOBS: {"jobs": None}}}, "could not be read"),
    ({"runs": [_run()], "jobs": _JOBS[1:]}, "'ci' is missing"),
    ({"runs": [_run()], "jobs": _JOBS[:2]}, "'test-cells-python (3.14)' is missing"),
    ({"runs": [_run()], "jobs": [_job("ci"), *_JOBS]}, "'ci' is missing, or listed twice"),
    ({"runs": [_run()], "PLANNED": '[{"job": "test-cells-python", "cells": ["3.1"]}]', "jobs": _JOBS[:2]},
     "'test-cells-python (3.1)' is missing"),
    ({"runs": [_run()], "jobs": [_job("ci", conclusion="skipped"), *_JOBS[1:]]}, "'ci' ended skipped"),
    ({"runs": [_run()], "jobs": [_job("ci", conclusion="failure"), *_JOBS[1:]]}, "'ci' ended failure"),
    ({"runs": [_run()], "jobs": [_job("ci", started_at=_ago(hours=25)), *_JOBS[1:]]}, "more than 24 hours ago"),
    ({"runs": [_run()], "jobs": [_job("ci", started_at=None), *_JOBS[1:]]}, "could not be read"),
])
def test_whenever_anything_is_missing_the_run_does_its_own_work_and_says_why(tmp_path, monkeypatch, given, why):
    output, summary, log, _ = _asked(tmp_path, monkeypatch, **given)
    assert output == ""
    assert "Nothing taken over" in summary
    assert why in log


def test_a_run_that_took_over_is_no_source(tmp_path, monkeypatch):
    """Its own jobs were skipped, and GitHub calls the run green."""
    taken = [_job("takeover"), _job("history"), _job("ci", conclusion="skipped"), _job("test-cells-python", conclusion="skipped")]
    output, _, log, _ = _asked(tmp_path, monkeypatch, runs=[_run(event="workflow_dispatch")], jobs=taken)
    assert output == "" and "'ci' ended skipped" in log


def test_a_missing_gh_is_no_run_to_take_over(tmp_path, monkeypatch):
    output, summary, _, _ = _asked(tmp_path, monkeypatch, runs=[_run()], answers={f"{_REPO}/git/commits/{_MINE}": "not json"})
    assert output == "" and "Nothing taken over" in summary
