"""An upload that only a person reads does not decide a run (si#1402); one that a later job reads does."""
from __future__ import annotations

import fnmatch
import os
import re
import subprocess
from pathlib import Path

import pytest
import yaml

from simplon.tasks import workflowgen
from test_ci_gate import _evidenced, _lab_doc, _phased

#: Which steps a manifest gives is said exactly here; the report the kernel adds has `test_placed_report.py`.
pytestmark = pytest.mark.usefixtures("no_placed_report")

ROOT = Path(__file__).resolve().parents[3]


def _own(name: str) -> dict:
    return yaml.safe_load((ROOT / ".github" / "workflows" / name).read_text(encoding="utf-8"))


def _steps(doc: dict, action: str) -> "list[tuple[list[dict], int]]":
    """(the job's steps, where) of each step of `actions/<action>`."""
    return [(steps, at) for job in doc["jobs"].values() for steps in [job.get("steps", [])]
            for at, step in enumerate(steps) if str(step.get("uses", "")).startswith(f"actions/{action}@")]


def _literal(name: str) -> str:
    """A name with every expression in it as `*`."""
    return re.sub(r"\$\{\{.*?\}\}", "*", name)


@pytest.mark.parametrize("doc", [_own("ci.yml"), _own("release.yml"), _lab_doc(_evidenced()), _lab_doc(_phased())],
                         ids=["ci", "release", "gate", "phases"])
def test_an_upload_is_red_exactly_when_a_later_job_needs_it(doc):
    # arrange: what the jobs fetch; the test results are fetched too, and the report names one that is missing (si#1368)
    fetched = [_literal(step["with"].get("name") or step["with"]["pattern"])
               for steps, at in _steps(doc, "download-artifact") for step in [steps[at]]
               if not step.get("continue-on-error")]

    # act
    wrong = []
    for steps, at in _steps(doc, "upload-artifact"):
        name, tolerated = _literal(steps[at]["with"]["name"]), bool(steps[at].get("continue-on-error"))
        read = any(fnmatch.fnmatch(name, one) or fnmatch.fnmatch(one, name) for one in fetched)
        if read == tolerated:
            wrong.append(name)

    # assert
    assert _steps(doc, "upload-artifact") and wrong == []


@pytest.mark.parametrize("doc", [_own("ci.yml"), _lab_doc(_evidenced())], ids=["ci", "gate"])
def test_after_each_upload_of_a_report_a_step_says_when_it_failed(doc):
    # act
    reports = [(steps[at], steps[at + 1]) for steps, at in _steps(doc, "upload-artifact")
               if steps[at]["with"]["retention-days"] in (14, 90) and steps[at].get("id", "").startswith("upload_")]

    # assert
    assert reports
    for upload, said in reports:
        assert said["if"] == "${{ always() && steps.%s.outcome == 'failure' }}" % upload["id"]
        assert said["env"]["ARCHIVE"] == upload["with"]["name"]


def _run(step: workflowgen.Step, cwd: Path) -> "tuple[subprocess.CompletedProcess[str], str]":
    said = dict(step.verbatim or {})
    summary = cwd / "summary"
    done = subprocess.run(["bash", "-e", "-c", str(said["run"])], capture_output=True, text=True, cwd=cwd,
                          env={**os.environ, **said["env"], "GITHUB_STEP_SUMMARY": str(summary)})  # type: ignore[dict-item]
    return done, summary.read_text(encoding="utf-8")


def test_a_report_that_could_not_be_uploaded_is_a_warning_that_names_it(tmp_path):
    # arrange
    _, said = workflowgen.report_upload("build/my reports", "allure-report-x")
    (tmp_path / "build/my reports").mkdir(parents=True)
    (tmp_path / "build/my reports/allure-1.html").touch()

    # act
    done, summary = _run(said, tmp_path)

    # assert
    assert done.returncode == 0 and done.stdout.startswith("::warning title=allure-report-x was not uploaded::")
    assert "`allure-report-x`" in summary and "upload failed" in summary


def test_no_report_to_upload_is_red_and_says_so(tmp_path):
    # arrange
    _, said = workflowgen.report_upload("build/reports", "allure-report-x")

    # act
    done, summary = _run(said, tmp_path)

    # assert
    assert done.returncode == 1 and done.stdout.startswith("::error title=There is no allure-report-x::")
    assert "build/reports/allure-*.html" in done.stdout and "no file" in summary and "upload failed" not in summary


def test_the_page_with_the_levels_does_not_stand_for_the_report(tmp_path):
    """si#450: it is written without a renderer too, so a run that rendered nothing would be green over it."""
    _, said = workflowgen.report_upload("build/reports", "allure-report-x")
    (tmp_path / "build/reports").mkdir(parents=True)
    (tmp_path / "build/reports/tests-1.html").touch()
    assert _run(said, tmp_path)[0].returncode == 1


def test_a_report_nobody_asked_for_only_warns(tmp_path):
    _, said = workflowgen.report_upload("build/reports", "allure-report-x", required=False)
    done, summary = _run(said, tmp_path)
    assert done.returncode == 0 and done.stdout.startswith("::warning") and "`allure-report-x`" in summary


def test_the_other_files_of_a_gate_only_warn(tmp_path):
    """A missing one is no failure of the upload: the action warns, and `test:failures` gives the verdict."""
    # arrange
    _, said = workflowgen.evidence_upload("allure-report-x", ["a.xml", "logs/"])

    # act
    done, summary = _run(said, tmp_path)

    # assert
    assert done.returncode == 0 and done.stdout.startswith("::warning title=allure-report-x-evidence was not uploaded::")
    assert "`allure-report-x-evidence`" in summary
