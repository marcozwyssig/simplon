"""si#1193 (Marco, 2026-12-14, binding for every product, no manifest key): only the newest line publishes "latest".

A release whose version is not the highest release version still builds and publishes its versioned artifacts and its
tag; what moves a "latest" pointer - the website, the Homebrew formula, the pin pull request, an `also:` image tag, the
GitHub Release "Latest" mark - does not run for it, and the run says so. The release job decides it once, from the
tags on origin (`releasepipeline.RELEASE_NEWEST`), and hands it on as its output `newest`.

Against REAL repositories, as `test_release_line.py` is: a bare origin with real tags, and a fresh clone of it as
actions/checkout leaves one, in which the step of simplon's own release.yml runs (held equal to the manifest by `test
generated`). GitHub's job selection is the one stand-in: `_skipped` reads `if:` and `needs:` as GitHub does for a job
with no status function (skipped when its `if:` is false or a job it needs was skipped).

AAA throughout.
"""
from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest
import yaml

from simplon.tasks import release, releasepipeline

from conftest import ROOT
from test_release_promotion import _jobs, _product
from test_release_tag import Lab, _commit, _git, lab  # noqa: F401 - `lab` is a fixture

RELEASE_YML = ROOT / ".github" / "workflows" / "release.yml"


def _workflow_jobs() -> dict:
    return yaml.safe_load(RELEASE_YML.read_text(encoding="utf-8"))["jobs"]


def _tagged(lab: Lab, *tags: str) -> None:
    """Each tag on its own commit of main, pushed to origin."""
    for tag in tags:
        _commit(lab.work, tag)
        _git(lab.work, "tag", tag)
        _git(lab.work, "push", "-q", "origin", "main", tag)


class Step:
    """The newest step of simplon's release.yml, run in a fresh clone of origin with GitHub's shell for `run:`."""

    def __init__(self, lab: Lab, tmp_path: Path):
        self.lab, self.tmp = lab, tmp_path
        self.checkout = tmp_path / "runner"
        self.output = tmp_path / "github_output"
        self.summary = tmp_path / "summary"

    def run(self, version: str, job: str = "release") -> subprocess.CompletedProcess:
        if not self.checkout.exists():
            subprocess.run(["git", "clone", "-q", str(self.lab.origin), str(self.checkout)], check=True)
        self.output.write_text("")
        self.summary.write_text("")
        (step,) = [s for s in _workflow_jobs()[job]["steps"] if s.get("id") == releasepipeline.NEWEST_OUTPUT]
        env = {**os.environ, **step["env"], "GH_TOKEN": "not-a-token", "GITHUB_OUTPUT": str(self.output),
               "GITHUB_STEP_SUMMARY": str(self.summary), "RELEASE_VERSION": version}
        return subprocess.run(["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", step["run"]],
                              cwd=self.checkout, env=env, capture_output=True, text=True, timeout=60)

    def newest(self) -> str:
        lines = [line for line in self.output.read_text().splitlines()
                 if line.startswith(f"{releasepipeline.NEWEST_OUTPUT}=")]
        return lines[-1].split("=", 1)[1] if lines else ""


@pytest.fixture
def step(lab, tmp_path) -> Step:
    return Step(lab, tmp_path)


def _skipped(jobs: dict, newest: str) -> set[str]:
    """The jobs GitHub skips when the release job's output `newest` is `newest`: a job whose `if:` names the decision
    and is false, and every job that needs a skipped one, unless its `if:` asks for a status itself (`!cancelled()`)."""
    skipped: set[str] = set()
    changed = True
    while changed:
        changed = False
        for name, job in jobs.items():
            needs = [job["needs"]] if isinstance(job.get("needs"), str) else job.get("needs", [])
            gated = releasepipeline.NEWEST_IN_JOB in str(job.get("if", ""))
            if name not in skipped and ((gated and newest != "true") or ("cancelled()" not in str(job.get("if", "")) and any(n in skipped for n in needs))):
                skipped.add(name)
                changed = True
    return skipped


#: What simplon's release moves a "latest" pointer with, and nothing else: the pin, the formula, the website.
LATEST_MOVERS = {"pin-pr", "homebrew-tap", "docs", "pages"}


# --- the one test the ticket asks for: v1.0.1 after v1.1.0 ----------------------------------------------------

def test_a_patch_of_an_older_line_skips_what_moves_latest_and_says_why(lab, step):
    # arrange: v1.1.0 is out; v1.0.1 is a patch of the older line
    _tagged(lab, "v1.0.0", "v1.1.0")

    # act
    done = step.run("v1.0.1")

    # assert: decided "not newest", and said in the log and in the summary with the reason and each job
    assert done.returncode == 0, done.stdout + done.stderr
    assert step.newest() == "false"
    notice = [line for line in done.stdout.splitlines() if line.startswith("::notice::")]
    assert len(notice) == 1 and "v1.0.1 is not the newest release - origin has v1.1.0" in notice[0]
    summary = step.summary.read_text()
    assert "v1.0.1 is not the newest release (origin has `v1.1.0`)" in summary
    for job in LATEST_MOVERS:
        assert f"`{job}`" in notice[0] and f"`{job}`" in summary, job
    # and GitHub then skips exactly those jobs; every versioned artifact still publishes
    jobs = _workflow_jobs()
    assert _skipped(jobs, step.newest()) == LATEST_MOVERS
    assert {"artifacts", "pypi", "push-image"} <= set(jobs) - _skipped(jobs, step.newest())


@pytest.mark.parametrize("version", ["v1.2.0", "v1.1.1", "v2.0.0", "v1.1.0"],
                         ids=["next-minor", "patch-of-the-newest", "next-major", "a-rerun-of-the-newest"])
def test_the_newest_release_runs_everything(lab, step, version):
    # arrange
    _tagged(lab, "v1.0.0", "v1.1.0")

    # act
    done = step.run(version)

    # assert
    assert done.returncode == 0, done.stdout + done.stderr
    assert step.newest() == "true"
    assert f"{version} is the newest release" in done.stdout
    assert _skipped(_workflow_jobs(), step.newest()) == set()


def test_versions_are_compared_as_numbers_not_as_text(lab, step):
    # arrange: v1.10.0 is above v1.9.1, which a text comparison would deny
    _tagged(lab, "v1.9.0", "v1.10.0", "v1.10.0-rc1")

    # act
    done = step.run("v1.9.1")

    # assert
    assert step.newest() == "false"
    assert "origin has v1.10.0 " in done.stdout


def test_a_repository_with_no_tag_yet_is_newest(lab, step):
    # act: an empty listing is an answer - origin was asked and carries no version tag
    done = step.run("v0.1.0")

    # assert
    assert done.returncode == 0, done.stderr
    assert step.newest() == "true"


def test_a_failed_listing_is_red_and_decides_nothing(lab, step, tmp_path):
    # arrange: the clone exists, then origin goes away - `ls-remote` cannot be answered
    _tagged(lab, "v1.0.0", "v1.1.0")
    subprocess.run(["git", "clone", "-q", str(lab.origin), str(step.checkout)], check=True)
    lab.origin.rename(tmp_path / "gone.git")

    # act
    done = step.run("v1.0.1")

    # assert: red, said, and no `newest` handed on - neither "true" nor "false"
    assert done.returncode == 1
    assert "::error::could not list the tags on origin" in done.stdout
    assert step.newest() == ""


def test_the_step_decides_after_the_commit_and_hands_its_output_on():
    # arrange
    release_job = _workflow_jobs()["release"]
    ids = [s.get("id") for s in release_job["steps"]]

    # act / assert: right after the commit step, before the launcher is provisioned; the job's output `newest`
    assert ids.index(releasepipeline.NEWEST_OUTPUT) == ids.index(releasepipeline.COMMIT_OUTPUT) + 1
    assert release_job["outputs"][releasepipeline.NEWEST_OUTPUT] == "${{ steps.newest.outputs.newest }}"
    (newest,) = [s for s in release_job["steps"] if s.get("id") == releasepipeline.NEWEST_OUTPUT]
    assert "${{" not in newest["run"], "si#488: every input through env"


# --- si#1322: the jobs GitHub gates on the first attempt's answer ask again ----------------------------------------

#: Each gated job of simplon's release that holds a checkout, with what must not run under a changed answer.
ASKS_AGAIN = {"pin-pr": ["release pin-pr"], "homebrew-tap": ["release homebrew-tap", "create-github-app-token"],
              "docs": ["build docs", "upload-pages-artifact"]}


@pytest.mark.parametrize("job", ASKS_AGAIN)
def test_a_gated_job_re_run_after_a_newer_release_says_so_and_stays_green(lab, step, job):
    # arrange: decided while v1.0.0 was the newest
    _tagged(lab, "v1.0.0")
    before = step.run("v1.0.0", job)
    assert (before.returncode, step.newest(), step.summary.read_text()) == (0, "true", ""), before.stderr

    # act
    _tagged(lab, "v1.1.0")
    done = step.run("v1.0.0", job)

    # assert
    assert done.returncode == 0 and step.newest() == "false", done.stderr
    said = "v1.0.0 was the newest release when the release job decided it, and origin has v1.1.0 since"
    assert f"::warning::{said}" in done.stdout and said in step.summary.read_text()


@pytest.mark.parametrize("job", ASKS_AGAIN)
def test_a_gated_job_that_cannot_ask_again_is_red(lab, step, tmp_path, job):
    # arrange
    subprocess.run(["git", "clone", "-q", str(lab.origin), str(step.checkout)], check=True)
    lab.origin.rename(tmp_path / "gone.git")

    # act
    done = step.run("v1.0.0", job)

    # assert
    assert done.returncode == 1 and step.newest() == ""
    assert "could not list the tags on origin" in done.stdout and "Re-run this job" in done.stdout


@pytest.mark.parametrize("job", ASKS_AGAIN)
def test_what_moves_a_pointer_in_a_gated_job_runs_only_under_the_answer_asked_again(job):
    # act
    steps = _workflow_jobs()[job]["steps"]
    asked = [s.get("id") for s in steps].index(releasepipeline.NEWEST_OUTPUT)

    # assert: asked before anything of the product runs, and every moving step reads that answer
    assert not any("simplon.sh" in str(s.get("run", "")) and "simplon.sh help" not in s["run"] for s in steps[:asked])
    for words in ASKS_AGAIN[job]:
        moving = [s for s in steps if (words in str(s.get("run", "")) and "--dry-run" not in s["run"])
                  or words in str(s.get("uses", ""))]
        assert moving, words
        for each in moving:
            assert releasepipeline.NEWEST_IN_STEP in each["if"], words


def test_pages_deploys_only_what_docs_built_under_the_answer_asked_again():
    # act
    jobs = _workflow_jobs()

    # assert
    assert jobs["docs"]["outputs"] == {"newest": "${{ steps.newest.outputs.newest }}"}
    assert jobs["pages"]["if"] == "needs.docs.outputs.newest == 'true'"


# --- the derivation: who is gated, who is handed the decision -------------------------------------------------

def test_a_versioned_publish_beside_a_pointer_is_handed_the_decision_and_runs():
    """firn's shape: `release:github-publish` in the release job publishes the versioned release and the "Latest"
    mark; it always runs and is handed `newest`."""
    # act
    jobs = _jobs(_product())

    # assert
    steps = jobs["release"]["steps"]
    (publish,) = [s for s in steps if "release gh-publish" in str(s.get("run", "")) and "--dry-run" not in s["run"]]
    assert publish["env"][releasepipeline.NEWEST_ENV] == "${{ steps.newest.outputs.newest }}"
    assert "newest" not in str(publish.get("if", ""))
    (decide,) = [s for s in steps if s.get("id") == releasepipeline.NEWEST_OUTPUT]
    assert "'release gh-publish' in `release` marks no GitHub Release" in decide["env"][releasepipeline.MOVERS_ENV]


def test_a_release_with_nothing_that_moves_latest_asks_nothing_more():
    # arrange: the same release without the GitHub Release
    text = _product("check, notes, extension, vsix, tag")
    text = "".join(line for line in text.splitlines(keepends=True) if "gh-publish:" not in line)

    # act
    jobs = _jobs(text)

    # assert: no step, no output, no gate
    assert all(s.get("id") != releasepipeline.NEWEST_OUTPUT for s in jobs["release"]["steps"])
    assert releasepipeline.NEWEST_OUTPUT not in jobs["release"].get("outputs", {})
    assert not any(releasepipeline.NEWEST_IN_JOB in str(job.get("if", "")) for job in jobs.values())


# --- the task side: `release.newest`, for a step handed the decision or run by hand -------------------------------

def test_a_handed_false_is_final_and_origin_is_not_asked(monkeypatch):
    # arrange
    monkeypatch.setenv(release.NEWEST_ENV, "false")
    monkeypatch.setattr(release.gitops, "remote_tags", lambda: pytest.fail("asked origin"))

    # act / assert
    assert release.newest("v1.0.1") is False


def test_a_handed_true_that_a_newer_release_has_overtaken_moves_nothing_and_says_so(lab, monkeypatch, capsys):
    """si#1322: v1.0.0's publish fails, v1.1.0 is released, and "Re-run failed jobs" on v1.0.0 hands over the first
    attempt's `true`."""
    # arrange
    monkeypatch.setenv(release.NEWEST_ENV, "true")
    release.gitops.configure(lab.work)
    _tagged(lab, "v1.0.0")
    assert release.newest("v1.0.0") is True
    capsys.readouterr()

    # act
    _tagged(lab, "v1.1.0")
    answer = release.newest("v1.0.0")

    # assert
    said = capsys.readouterr()
    assert answer is False
    assert "v1.0.0 was the newest release when the release job decided it, and origin has v1.1.0 since" in (
        said.out + said.err)


def test_a_handed_true_that_cannot_be_asked_again_is_no_answer(lab, monkeypatch, capsys, tmp_path):
    # arrange
    monkeypatch.setenv(release.NEWEST_ENV, "true")
    release.gitops.configure(lab.work)
    lab.origin.rename(tmp_path / "gone.git")

    # act / assert
    assert release.newest("v1.0.0") is None
    assert "could not list the tags on origin" in capsys.readouterr().err


@pytest.mark.parametrize("handed, expected", [("true", True), ("false", False)])
def test_a_dry_run_takes_a_handed_decision_as_it_is(monkeypatch, handed, expected):
    # arrange
    monkeypatch.setenv(release.NEWEST_ENV, handed)
    monkeypatch.setattr(release.gitops, "remote_tags", lambda: pytest.fail("asked origin"))

    # act / assert
    assert release.newest("v1.0.1", dry_run=True) is expected


def test_a_dry_run_that_is_handed_nothing_asks_origin(lab, monkeypatch):
    # arrange: by hand, with the person's own credential
    monkeypatch.delenv(release.NEWEST_ENV, raising=False)
    _tagged(lab, "v1.0.0", "v1.1.0")
    release.gitops.configure(lab.work)

    # act / assert
    assert release.newest("v1.0.1", dry_run=True) is False


def test_a_broken_hand_over_is_no_answer(monkeypatch, capsys):
    # arrange
    monkeypatch.setenv(release.NEWEST_ENV, "True")

    # act / assert
    assert release.newest("v1.0.1") is None
    assert "neither `true` nor `false`" in capsys.readouterr().err


@pytest.mark.parametrize("version, expected", [("v1.0.1", False), ("v1.1.1", True), ("v1.1.0", True)])
def test_without_a_hand_over_origins_tags_decide(lab, monkeypatch, version, expected):
    # arrange: a run by hand, in the work tree whose origin is the lab's
    monkeypatch.delenv(release.NEWEST_ENV, raising=False)
    _tagged(lab, "v1.0.0", "v1.1.0")
    release.gitops.configure(lab.work)

    # act / assert
    assert release.newest(version) is expected


def test_without_a_hand_over_a_failed_listing_is_no_answer(lab, monkeypatch, capsys, tmp_path):
    # arrange
    monkeypatch.delenv(release.NEWEST_ENV, raising=False)
    release.gitops.configure(lab.work)
    lab.origin.rename(tmp_path / "gone.git")

    # act / assert
    assert release.newest("v1.0.1") is None
    assert "could not list the tags on origin" in capsys.readouterr().err


def test_the_token_never_reaches_a_command_line():
    """Security review of si#1193: the runner is a shared self-hosted host, where any process reads another's argv
    from /proc/<pid>/cmdline. The release job's checkout keeps no credential (`persist-credentials: false`, si#622),
    so the step hands git the token itself - through exported `GIT_CONFIG_*` variables, never as arguments of `env`
    or of git, and masked in the log before it is used."""
    # arrange
    (step,) = [s for s in _workflow_jobs()["release"]["steps"] if s.get("id") == releasepipeline.NEWEST_OUTPUT]
    script = step["run"]

    # act
    lines = [line.strip() for line in script.splitlines()]

    # assert
    assert not any(line.startswith("env ") or " env " in f" {line}" for line in lines), "no `env` with arguments"
    assert not any("GIT_CONFIG_VALUE" in line and "git " in line for line in lines), "no value on git's line"
    assert not any(line.startswith("git -c") or " -c http" in line for line in lines)
    assert 'echo "::add-mask::$basic"' in script
    assert script.index('echo "::add-mask::$basic"') < script.index("export GIT_CONFIG_COUNT")
