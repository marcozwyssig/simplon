"""si#1170 (Marco, 2026-12-13, binding for every product, no manifest key): a release is cut from one fixed commit.

The dispatch's `commit:` names it, else it is the newest commit with a green ci.yml run on the branch the release is
cut from: the default branch for vX.Y.0, the line's branch `release/vX.Y` for a patch. The release job's commit step
fixes it and checks it out, every later job checks out the commit it hands on, `release check` rules on that commit
and on the line's branch, and `release tag` pushes vX.Y.0 together with `release/vX.Y` at the same commit.

Against REAL repositories, as `test_release_check.py` and `test_release_tag.py` are: a bare origin, the work tree that
pushes to it, and for the commit step a fresh clone of origin, which is what actions/checkout hands a job. The stand-
ins are the two GitHub questions: `release._ci_verdict` (the runs of ci.yml for one commit) and, for the commit step,
a `gh` on PATH that answers the runs listing from files the test writes. Each stand-in records what it was asked, and
the tests assert on the question as well as on the answer.

AAA throughout.
"""
from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest
import yaml

from simplon.adapters import github
from simplon.manifest import context
from simplon.manifest.context import ProductContext
from simplon.model import workflowschema
from simplon.tasks import gitops, release, releasepipeline, workflowgen

from conftest import ROOT
from test_release_tag import Lab, _commit, _git, _sha, lab  # noqa: F401 - `lab` is a fixture

RELEASE_YML = ROOT / ".github" / "workflows" / "release.yml"


class Asked(list):
    """Every (sha, branch) `release._ci_verdict` was asked about; it answers green for the commits in `green`."""

    def __init__(self) -> None:
        super().__init__()
        self.green: set[str] = set()


@pytest.fixture
def asked(monkeypatch) -> Asked:
    calls = Asked()

    def verdict(sha: str, branch: str, origin: str = "") -> github.CiVerdict:
        calls.append((sha, branch))
        return (github.CiVerdict("green", "https://example.invalid/run/1", "success") if sha in calls.green
                else github.CiVerdict("none", "", ""))

    monkeypatch.setattr(release, "_ci_verdict", verdict)
    monkeypatch.delenv("GITHUB_REF", raising=False)
    return calls


def _out(capsys) -> str:
    captured = capsys.readouterr()
    return captured.out + captured.err


def _open_line(lab: Lab, tag: str, line: str) -> str:
    """The line `release/vX.Y` opened as vX.Y.0's release opens it: the tag and the branch at HEAD, on origin."""
    _git(lab.work, "tag", tag)
    _git(lab.work, "push", "-q", "origin", tag, f"HEAD:refs/heads/{line}")
    _git(lab.work, "fetch", "-q", "origin")
    return _sha(lab.work)


def _pick_onto(lab: Lab, line: str, name: str) -> str:
    """A fix picked onto the line's branch and pushed there; HEAD is then that commit, detached."""
    _git(lab.work, "checkout", "-q", "--detach", f"origin/{line}")
    picked = _commit(lab.work, name)
    _git(lab.work, "push", "-q", "origin", f"HEAD:refs/heads/{line}")
    _git(lab.work, "fetch", "-q", "origin")
    return picked


# --- release check: the branch a version is cut from ----------------------------------------------------------

def test_a_patch_of_a_line_with_no_branch_is_refused_with_the_way_out(lab, asked, capsys):
    # act
    rc = release.check("v1.0.1")

    # assert
    out = _out(capsys)
    assert rc == 1
    assert "origin has no release/v1.0" in out
    assert "git push origin v1.0.<newest>^{commit}:refs/heads/release/v1.0" in out
    assert asked == [], "nothing is asked of GitHub about a commit that cannot be released anyway"


def test_a_patch_is_cut_from_the_lines_branch_and_its_green_run_there_is_asked(lab, asked, capsys):
    # arrange: v1.0.0 opened the line; a fix is picked onto it, and its run is on the line's branch
    _open_line(lab, "v1.0.0", "release/v1.0")
    _commit(lab.work, "main-moves-on")
    _git(lab.work, "push", "-q", "origin", "main")
    picked = _pick_onto(lab, "release/v1.0", "the-fix")
    asked.green.add(picked)

    # act
    rc = release.check("v1.0.1")

    # assert
    assert rc == 0, _out(capsys)
    assert asked == [(picked, "release/v1.0"), (picked, "main")]


def test_a_patch_commit_the_lines_branch_does_not_carry_is_refused(lab, asked, capsys):
    # arrange: the line exists, but HEAD is a commit of main the line never took
    _open_line(lab, "v1.0.0", "release/v1.0")
    _commit(lab.work, "only-on-main")
    _git(lab.work, "push", "-q", "origin", "main")
    asked.green.add(_sha(lab.work))

    # act
    rc = release.check("v1.0.1")

    # assert
    out = _out(capsys)
    assert rc == 1
    assert "origin/release/v1.0 does not carry this commit" in out and "pick the fix onto release/v1.0" in out


def test_a_minor_whose_line_branch_is_elsewhere_is_refused(lab, asked, capsys):
    # arrange: someone pushed release/v2.0 at the first commit; HEAD is a later commit of main
    _git(lab.work, "push", "-q", "origin", "HEAD:refs/heads/release/v2.0")
    _commit(lab.work, "two")
    _git(lab.work, "push", "-q", "origin", "main")
    _git(lab.work, "fetch", "-q", "origin")
    asked.green.add(_sha(lab.work))

    # act
    rc = release.check("v2.0.0")

    # assert
    out = _out(capsys)
    assert rc == 1
    assert "origin already has release/v2.0" in out and "not at this commit" in out


def test_a_minor_whose_line_branch_is_at_this_commit_is_a_rerun_and_passes(lab, asked, capsys):
    # arrange: an earlier run pushed the tag and the branch at HEAD
    head = _open_line(lab, "v2.0.0", "release/v2.0")
    asked.green.add(head)

    # act / assert
    assert release.check("v2.0.0") == 0, _out(capsys)
    assert asked == [(head, "main")]


def test_a_minor_asks_the_default_branch_alone(lab, asked):
    # arrange
    head = _sha(lab.work)
    asked.green.add(head)

    # act
    release.check("v3.0.0")

    # assert
    assert asked == [(head, "main")]


# --- the one test the ticket asks for: a merge to main during the release changes nothing --------------------------

def _commit_step() -> dict:
    """The commit step of the release job as simplon's own release.yml ships it (held equal to the manifest by
    `test generated`)."""
    jobs = yaml.safe_load(RELEASE_YML.read_text(encoding="utf-8"))["jobs"]
    (step,) = [step for step in jobs["release"]["steps"] if step.get("id") == releasepipeline.COMMIT_OUTPUT]
    return step


class Runner:
    """A fresh clone of origin, as actions/checkout leaves one (every branch as refs/remotes/origin/*, every tag),
    and a `gh` that answers the runs listing of ci.yml from `green[(branch, event)]`."""

    def __init__(self, lab: Lab, tmp_path: Path):
        self.lab, self.tmp = lab, tmp_path
        self.checkout = tmp_path / "runner"
        self.stub = tmp_path / "gh-stub"
        self.stub.mkdir()
        self.green: dict[tuple[str, str], list[str]] = {}
        self.fail = False
        gh = self.stub / "gh"
        gh.write_text(
            "#!/bin/sh\n"
            'echo "$*" >> "$GH_STUB/asked"\n'
            '[ -f "$GH_STUB/fail" ] && { echo "HTTP 502" >&2; exit 1; }\n'
            'url="$2"\n'
            "branch=$(printf '%s' \"$url\" | sed -n 's/.*[?&]branch=\\([^&]*\\).*/\\1/p' | tr / _)\n"
            "event=$(printf '%s' \"$url\" | sed -n 's/.*[?&]event=\\([^&]*\\).*/\\1/p')\n"
            'f="$GH_STUB/$branch.$event"\n'
            '[ -f "$f" ] && cat "$f"\n'
            "exit 0\n", encoding="utf-8")
        gh.chmod(0o755)

    def run(self, version: str, commit: str = "", **extra: str) -> subprocess.CompletedProcess:
        if self.checkout.exists():
            subprocess.run(["rm", "-rf", str(self.checkout)], check=True)
        subprocess.run(["git", "clone", "-q", str(self.lab.origin), str(self.checkout)], check=True)
        for (branch, event), shas in self.green.items():
            (self.stub / f"{branch.replace('/', '_')}.{event}").write_text("".join(f"{s}\n" for s in shas))
        (self.stub / "fail").unlink(missing_ok=True)
        if self.fail:
            (self.stub / "fail").write_text("")
        self.output = self.tmp / "github_output"
        self.output.write_text("")
        step = _commit_step()
        env = {**os.environ, "PATH": f"{self.stub}{os.pathsep}{os.environ['PATH']}", "GH_STUB": str(self.stub),
               "GITHUB_REPOSITORY": "owner/product", "GITHUB_OUTPUT": str(self.output),
               "GITHUB_STEP_SUMMARY": str(self.tmp / "summary"), "RELEASE_VERSION": version,
               releasepipeline.COMMIT_ENV: commit, releasepipeline.DEFAULT_BRANCH_ENV: "main", **extra}
        # GitHub's own default for a `run:` step on Linux: bash, errexit and pipefail
        return subprocess.run(["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", step["run"]],
                              cwd=self.checkout, env=env, capture_output=True, text=True)

    def chosen(self) -> str:
        lines = [line for line in self.output.read_text().splitlines() if line.startswith("commit=")]
        return lines[-1].split("=", 1)[1] if lines else ""

    def asked(self) -> list[str]:
        path = self.stub / "asked"
        return path.read_text().splitlines() if path.exists() else []


@pytest.fixture
def runner(lab, tmp_path) -> Runner:
    return Runner(lab, tmp_path)


def test_a_merge_to_main_during_the_release_changes_nothing(lab, runner, asked, capsys, monkeypatch):
    """The release fixes C, the newest commit with a green ci.yml run. D was merged before the dispatch and has no
    run yet; E is merged while the release runs. Neither is checked out, asked about or tagged, and every later job
    checks out what the release job handed on - not the run's own commit, which is main's tip at the dispatch."""
    # arrange: C green on main, D merged after it with no run
    green = _commit(lab.work, "C")
    _git(lab.work, "push", "-q", "origin", "main")
    _commit(lab.work, "D")
    _git(lab.work, "push", "-q", "origin", "main")
    runner.green[("main", "push")] = [green]
    asked.green.add(green)

    # act 1: the release job's commit step
    done = runner.run("v1.0.0")

    # assert 1: C is fixed and checked out, and handed on
    assert done.returncode == 0, done.stdout + done.stderr
    assert runner.chosen() == green
    assert _sha(runner.checkout) == green
    assert "1 newer without one" in done.stdout

    # act 2: E lands on main while the release runs; then the check and the tag, in the job's checkout
    _git(lab.work, "checkout", "-q", "main")
    _commit(lab.work, "E")
    _git(lab.work, "push", "-q", "origin", "main")
    monkeypatch.setattr(context, "_current", ProductContext("sample", runner.checkout, runner.checkout / "sample.yaml"))
    checked = release.check("v1.0.0")
    tagged = release.tag("v1.0.0")

    # assert 2: only C was asked about, and the tag and the line's branch are at C
    assert (checked, tagged) == (0, 0), _out(capsys)
    assert asked == [(green, "main")]
    assert lab.remote_tags() == {"v1.0.0": green}
    assert _git(lab.work, "ls-remote", str(lab.origin), "refs/heads/release/v1.0").stdout.split()[0] == green
    # assert 3: every later job checks out the commit `release` hands on, and can read it
    jobs = yaml.safe_load(RELEASE_YML.read_text(encoding="utf-8"))["jobs"]
    later = {name: job for name, job in jobs.items() if name != "release"}
    for name, job in later.items():
        checkouts = [s for s in job["steps"] if str(s.get("uses", "")).startswith("actions/checkout")]
        for checkout in checkouts:
            assert checkout["with"]["ref"] == releasepipeline.COMMIT_REF, name
        if checkouts:
            needs = [job["needs"]] if isinstance(job["needs"], str) else job["needs"]
            assert "release" in needs, name
    assert jobs["release"]["outputs"][releasepipeline.COMMIT_OUTPUT] == "${{ steps.commit.outputs.commit }}"


# --- the commit step ---------------------------------------------------------------------------------------------

def test_the_commit_step_runs_before_the_launcher_is_provisioned():
    # arrange
    steps = yaml.safe_load(RELEASE_YML.read_text(encoding="utf-8"))["jobs"]["release"]["steps"]
    names = [step.get("id") or step.get("name") or step.get("uses") or step.get("run") for step in steps]

    # act
    at = names.index(releasepipeline.COMMIT_OUTPUT)

    # assert
    assert names.index("Provision the launcher before any step holds a token") == at + 1
    assert all(not str(step.get("run", "")).startswith("exec ./") for step in steps[:at])


def test_the_commit_step_reads_every_input_through_env():
    # act
    step = _commit_step()

    # assert: si#488, never `${{ inputs.* }}` in `run:`
    assert "${{" not in step["run"]
    assert step["env"][releasepipeline.COMMIT_ENV] == "${{ inputs.commit }}"
    assert step["env"][releasepipeline.DEFAULT_BRANCH_ENV] == "${{ github.event.repository.default_branch }}"


def test_a_named_commit_is_taken_as_it_is(lab, runner):
    # arrange: two commits, the older one named; neither has a run
    named = _commit(lab.work, "named")
    _commit(lab.work, "newer")
    _git(lab.work, "push", "-q", "origin", "main")

    # act
    done = runner.run("v1.0.0", commit=named[:9])

    # assert
    assert done.returncode == 0, done.stderr
    assert runner.chosen() == named
    assert runner.asked() == [], "a named commit asks GitHub nothing here; release check asks for its run"


@pytest.mark.parametrize("version, line", [("v1.0.0", "main"), ("v1.0.1", "release/v1.0")])
def test_a_named_commit_the_source_branch_does_not_carry_is_refused_before_its_code_runs(lab, runner, version, line):
    """Security review of si#1170: the step checks the commit out before the launcher is provisioned and
    `release check` runs with the job's token, so a commit no reviewed branch carries (a feature branch's, which
    the full-history checkout fetches) must stop here, before any of its code runs."""
    # arrange: the line exists; a feature branch on origin carries an unmerged commit
    _open_line(lab, "v1.0.0", "release/v1.0")
    _git(lab.work, "checkout", "-q", "-b", "feature")
    unmerged = _commit(lab.work, "unmerged")
    _git(lab.work, "push", "-q", "origin", "feature")

    # act
    done = runner.run(version, commit=unmerged)

    # assert
    assert done.returncode == 1
    assert f"origin/{line} does not carry {unmerged}" in done.stdout
    assert runner.chosen() == "" and _sha(runner.checkout) != unmerged


@pytest.mark.parametrize("commit", ["main", "-x", "HEAD~1", "1234"])
def test_a_named_commit_that_is_no_sha_is_refused(lab, runner, commit):
    # act
    done = runner.run("v1.0.0", commit=commit)

    # assert
    assert done.returncode == 1
    assert "is not a commit sha" in done.stdout
    assert runner.chosen() == ""


def test_a_patch_takes_the_newest_green_commit_of_its_lines_branch(lab, runner):
    # arrange: the line at v1.0.0, two fixes picked onto it, the first green on the line, the second still running
    _open_line(lab, "v1.0.0", "release/v1.0")
    first = _pick_onto(lab, "release/v1.0", "fix-one")
    _pick_onto(lab, "release/v1.0", "fix-two")
    runner.green[("release/v1.0", "push")] = [first]

    # act
    done = runner.run("v1.0.1")

    # assert: the line's runs and main's are asked, by push and by dispatch
    assert done.returncode == 0, done.stderr
    assert runner.chosen() == first
    asked = runner.asked()
    for branch in ("release/v1.0", "main"):
        for event in github.CI_EVENTS:
            assert any(f"branch={branch}&event={event}&status=success" in line for line in asked), (branch, event)
    assert all("actions/workflows/ci.yml/runs" in line for line in asked)


def test_a_patch_of_a_line_with_no_branch_is_refused_by_the_step(lab, runner):
    # act
    done = runner.run("v1.0.1")

    # assert
    assert done.returncode == 1
    assert "origin has no branch release/v1.0" in done.stdout
    assert runner.asked() == []


def test_a_rerun_finishes_the_release_at_the_tags_commit(lab, runner):
    # arrange: v1.0.0 is on origin at C; main moved on and its tip went green since
    tagged = _open_line(lab, "v1.0.0", "release/v1.0")
    _git(lab.work, "checkout", "-q", "main")
    newer = _commit(lab.work, "newer")
    _git(lab.work, "push", "-q", "origin", "main")
    runner.green[("main", "push")] = [newer, tagged]

    # act
    done = runner.run("v1.0.0")

    # assert
    assert done.returncode == 0, done.stderr
    assert runner.chosen() == tagged
    assert "finishes that release" in done.stdout


def test_no_green_commit_is_refused_and_nothing_is_guessed(lab, runner):
    # arrange: no run at all
    _commit(lab.work, "two")
    _git(lab.work, "push", "-q", "origin", "main")

    # act
    done = runner.run("v1.0.0")

    # assert
    assert done.returncode == 1
    assert "has a green ci.yml run" in done.stdout and "no commit to release" in done.stdout
    assert runner.chosen() == ""


def test_a_question_github_did_not_answer_is_red_not_no_green_run(lab, runner):
    # arrange: a green run exists, but GitHub fails the listing
    runner.green[("main", "push")] = [_sha(lab.work)]
    runner.fail = True

    # act
    done = runner.run("v1.0.0")

    # assert
    assert done.returncode == 1
    assert "could not ask GitHub" in done.stdout and "none is guessed" in done.stdout
    assert runner.chosen() == ""


@pytest.mark.parametrize("version", ["1.0.0", "v1.0", "v01.0.0", "v1.0.0-rc1"])
def test_a_version_not_spelled_vxyz_is_refused_before_anything_is_chosen(lab, runner, version):
    # act
    done = runner.run(version)

    # assert
    assert done.returncode == 1
    assert "is not a release version" in done.stdout
    assert runner.asked() == []


# --- release tag: vX.Y.0 opens its line -------------------------------------------------------------------------

def _remote_branch(lab: Lab, name: str) -> str:
    out = _git(lab.work, "ls-remote", str(lab.origin), f"refs/heads/{name}").stdout.split()
    return out[0] if out else ""


def test_a_minor_tag_pushes_its_lines_branch_at_the_same_commit(lab, capsys):
    # act
    rc = release.tag("v1.0.0")

    # assert
    head = _sha(lab.work)
    assert rc == 0, _out(capsys)
    assert lab.remote_tags() == {"v1.0.0": head}
    assert _remote_branch(lab, "release/v1.0") == head


def test_a_patch_tag_is_cut_on_the_lines_branch_and_moves_no_branch(lab, capsys):
    # arrange
    opened = _open_line(lab, "v1.0.0", "release/v1.0")
    picked = _pick_onto(lab, "release/v1.0", "the-fix")

    # act
    rc = release.tag("v1.0.1")

    # assert
    assert rc == 0, _out(capsys)
    assert lab.remote_tags()["v1.0.1"] == picked
    assert _remote_branch(lab, "release/v1.0") == picked
    assert _remote_branch(lab, "release/v1.0") != opened
    assert _remote_branch(lab, "main") == opened


def test_a_minor_tag_whose_line_branch_is_elsewhere_lands_neither(lab, capsys):
    # arrange: release/v2.0 already on origin at a commit HEAD does not descend from
    _git(lab.work, "checkout", "-q", "-b", "elsewhere")
    elsewhere = _commit(lab.work, "elsewhere")
    _git(lab.work, "push", "-q", "origin", "HEAD:refs/heads/release/v2.0")
    _git(lab.work, "checkout", "-q", "main")
    _commit(lab.work, "two")
    _git(lab.work, "push", "-q", "origin", "main")

    # act
    rc = release.tag("v2.0.0")

    # assert: atomic - no tag either
    out = _out(capsys)
    assert rc == 1
    assert "v2.0.0" not in lab.remote_tags()
    assert _remote_branch(lab, "release/v2.0") == elsewhere
    assert "release/v2.0" in out and "nothing was pushed" in out


def test_a_line_branch_created_between_the_look_and_the_push_lets_no_tag_through(lab, capsys, monkeypatch):
    """The race the look before the push cannot close: the branch appears after it. The atomic push is what
    keeps the tag out then."""
    # arrange: release/v2.0 elsewhere on origin, and the look answering "no such branch"
    _git(lab.work, "checkout", "-q", "-b", "elsewhere")
    elsewhere = _commit(lab.work, "elsewhere")
    _git(lab.work, "push", "-q", "origin", "HEAD:refs/heads/release/v2.0")
    _git(lab.work, "checkout", "-q", "main")
    _commit(lab.work, "two")
    _git(lab.work, "push", "-q", "origin", "main")
    monkeypatch.setattr(gitops, "remote_branch_commit", lambda name: "")

    # act
    rc = release.tag("v2.0.0")

    # assert
    assert rc == 1
    assert "v2.0.0" not in lab.remote_tags()
    assert _remote_branch(lab, "release/v2.0") == elsewhere


def test_a_tag_off_both_branches_names_the_line_in_its_refusal(lab, capsys):
    # arrange
    _git(lab.work, "checkout", "-q", "-b", "feature")
    _commit(lab.work, "feature")

    # act
    rc = release.tag("v1.0.1")

    # assert
    assert rc == 1
    assert "nor does origin/release/v1.0" in _out(capsys)


# --- the derivation ----------------------------------------------------------------------------------------------

def test_a_declared_job_beside_the_release_checks_out_the_commit_and_needs_release():
    # arrange: firn's `builder` shape - its own job under `workflows: release:`, with a generated checkout
    own = workflowgen.Job(name="builder", runs_on="x", steps=(), extras={"timeout-minutes": 5})
    told = workflowgen.Job(name="after", runs_on="x", steps=(), extras={"needs": ["release", "builder"]})
    mine = workflowgen.Job(name="mine", runs_on="x", steps=(), checkout=False)

    # act
    moved = [releasepipeline._declared_on_the_commit(job) for job in (own, told, mine)]

    # assert
    assert (moved[0].checkout_ref, moved[0].extras) == (releasepipeline.COMMIT_REF,
                                                        {"needs": "release", "timeout-minutes": 5})
    assert (moved[1].checkout_ref, moved[1].extras["needs"]) == (releasepipeline.COMMIT_REF, ["release", "builder"])
    assert moved[2] == mine


def test_a_derived_job_with_no_checkout_is_left_alone():
    # arrange
    runner = workflowschema.Runner(kind=workflowschema.RUNNER_KINDS["github-ubuntu"], labels=("ubuntu-latest",))
    release_job = workflowschema.Job(key="release", runner=runner)
    pages = workflowschema.Job(key="pages", runner=runner, no_checkout=True)
    docs = workflowschema.Job(key="docs", runner=runner, needs=(release_job,))

    # act
    left, moved = (releasepipeline._on_the_commit(job, release_job) for job in (pages, docs))

    # assert
    assert left == pages
    assert (moved.checkout_ref, [need.key for need in moved.needs]) == (releasepipeline.COMMIT_REF, ["release"])


def test_the_derived_ci_runs_on_a_push_to_a_release_line():
    # act
    trigger = yaml.safe_load((ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8"))[True]

    # assert: a patch commit's green run is on release/vX.Y
    assert trigger["push"]["branches"] == ["main", workflowgen.RELEASE_LINES]


# --- the branch outlives the release: `prune branches` keeps it ----------------------------------------------------

@pytest.mark.parametrize("unmerged", [False, True])
def test_prune_keeps_a_release_lines_branch_that_reads_as_merged(unmerged):
    """Right after vX.Y.0 the line's branch is an ancestor of main, which is what `prune branches --remote` deletes as
    merged; its patches are cut from it, so it is kept whatever the flags say."""
    # act
    verdict = gitops.prune_verdict(is_main_or_current=False, in_worktree=False, is_ancestor=True,
                                   in_merged_prs=True, prune_unmerged=unmerged,
                                   is_release_line=gitops.is_release_line("release/v1.4"))

    # assert
    assert verdict == ("keep", "release-line")


@pytest.mark.parametrize("branch", ["release/v1", "release/v1.4.0", "release/foo", "releases/v1.4", "release/v01.4"])
def test_only_the_kernels_line_spelling_is_a_release_line(branch):
    assert not gitops.is_release_line(branch)


# --- review of PR #1178 --------------------------------------------------------------------------------------------

def _change_workflow(lab: Lab, name: str) -> str:
    """A commit on main that changes a file under .github/workflows, pushed."""
    path = lab.work / ".github" / "workflows" / "ci.yml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"# {name}\n", encoding="utf-8")
    _git(lab.work, "add", "-A")
    _git(lab.work, "commit", "-qm", name)
    _git(lab.work, "push", "-q", "origin", "main")
    return _sha(lab.work)


def test_a_commit_whose_workflows_differ_from_the_default_branch_is_refused_before_anything_runs(lab, runner):
    """Measured on a scratch repository with a real Actions GITHUB_TOKEN (PR #1178 review): GitHub refuses that
    token every tag or branch at a commit whose .github/workflows differs from the default branch's - `git push`,
    atomic or not, and the refs and releases APIs alike - and accepts one whose workflows are equal, on the default
    branch or not. So such a commit could never be tagged by the run; the step says so before anything is built."""
    # arrange: C green; D changes a workflow and has no run yet
    green = _commit(lab.work, "C")
    _git(lab.work, "push", "-q", "origin", "main")
    tip = _change_workflow(lab, "D")
    runner.green[("main", "push")] = [green]

    # act
    done = runner.run("v1.0.0")

    # assert
    assert done.returncode == 1
    assert ".github/workflows/ci.yml" in done.stdout and "without `workflows` permission" in done.stdout
    assert f"HEAD {tip} has no green ci.yml run yet (1 newer skipped)" in done.stdout
    assert runner.chosen() == ""


def test_a_skipped_tip_is_said_as_a_warning_not_only_in_the_summary(lab, runner):
    # arrange: C green, D (no workflow change) without a run
    green = _commit(lab.work, "C")
    _git(lab.work, "push", "-q", "origin", "main")
    tip = _commit(lab.work, "D")
    _git(lab.work, "push", "-q", "origin", "main")
    runner.green[("main", "push")] = [green]

    # act
    done = runner.run("v1.0.0")

    # assert
    assert done.returncode == 0, done.stdout + done.stderr
    assert runner.chosen() == green
    assert f"::warning::HEAD {tip} has no green ci.yml run yet (1 newer skipped)" in done.stdout


def test_a_rerun_whose_tag_the_source_branch_does_not_carry_is_refused(lab, runner):
    # arrange: the line exists; someone pushed v1.0.1 by hand at an unmerged feature commit
    _open_line(lab, "v1.0.0", "release/v1.0")
    _git(lab.work, "checkout", "-q", "-b", "feature")
    unmerged = _commit(lab.work, "unmerged")
    _git(lab.work, "tag", "v1.0.1")
    _git(lab.work, "push", "-q", "origin", "feature", "v1.0.1")

    # act
    done = runner.run("v1.0.1")

    # assert
    assert done.returncode == 1
    assert f"origin/release/v1.0 does not carry {unmerged}" in done.stdout
    assert runner.chosen() == "" and _sha(runner.checkout) != unmerged


def test_every_handed_on_checkout_refuses_an_empty_commit_first():
    # arrange
    jobs = yaml.safe_load(RELEASE_YML.read_text(encoding="utf-8"))["jobs"]

    # act / assert: right before each checkout of the handed-on commit, a step that is red when it is empty
    for name, job in jobs.items():
        steps = job["steps"]
        for at, step in enumerate(steps):
            if str(step.get("uses", "")).startswith("actions/checkout") and step["with"].get("ref"):
                guard = steps[at - 1]
                assert guard["env"] == {"CHECKOUT_REF": step["with"]["ref"]}, name
                done = subprocess.run(["bash", "-eo", "pipefail", "-c", guard["run"]], capture_output=True, text=True,
                                      env={**os.environ, "CHECKOUT_REF": ""})
                assert done.returncode == 1 and "::error::" in done.stdout, name
                ok = subprocess.run(["bash", "-eo", "pipefail", "-c", guard["run"]], capture_output=True, text=True,
                                    env={**os.environ, "CHECKOUT_REF": "abc123"})
                assert ok.returncode == 0, name


def test_a_minor_tag_does_not_fast_forward_a_line_branch_that_exists(lab, capsys):
    # arrange: release/v2.0 at an ancestor of HEAD, so a push would fast-forward it
    behind = _sha(lab.work)
    _git(lab.work, "push", "-q", "origin", "HEAD:refs/heads/release/v2.0")
    _commit(lab.work, "two")
    _git(lab.work, "push", "-q", "origin", "main")

    # act
    rc = release.tag("v2.0.0")

    # assert
    out = _out(capsys)
    assert rc == 1
    assert "v2.0.0" not in lab.remote_tags()
    assert _remote_branch(lab, "release/v2.0") == behind
    assert "origin already has release/v2.0" in out


def test_the_provision_note_says_the_commit_step_holds_the_token_before_it():
    # act
    jobs = yaml.safe_load(RELEASE_YML.read_text(encoding="utf-8"))["jobs"]
    text = RELEASE_YML.read_text(encoding="utf-8")

    # assert: the note is said once, above the release job's provisioning, which follows the commit step
    assert "commit step" in releasepipeline.COMMIT_PROVISION_NOTE and "si#1170" in releasepipeline.COMMIT_PROVISION_NOTE
    assert text.count("# The commit step before it (si#1170)") == 1
    assert len([job for job in jobs.values() if any(s.get("id") == "commit" for s in job["steps"])]) == 1


# --- decision 8 (Marco, 2026-12-13): a GitHub App token with `workflows` cuts the tag and the line's branch -------

APP_PRODUCT = """
product: app
artifacts:
  app-notes: { kind: release-notes, path: build/release/notes.md }
  app-tag: { kind: tag }
  app-release: { kind: release }
ci:
  release:
    commands:
      check: { task: "release:check" }
      notes: { task: "release:notes", produces: { release-notes: app-notes } }
      tag: { task: "release:tag", consumes: { release-notes: app-notes }, produces: { tag: app-tag }TOKEN }
      all:
        depends_on: [check, notes, tag]
        passes: [tag]
        produces: { release: app-release }
        stop_on_failure: true
        help: "The release."
"""
APP = ", token: app, with: { repository: owner/my-app.x }"


def _app_release(token: str) -> dict:
    from simplon.manifest import catalogue as catalogue_mod
    from simplon.manifest import load as manifest_mod
    from simplon.tasks import cipipeline
    text = APP_PRODUCT.replace("TOKEN", token)
    loaded = manifest_mod.load(text, catalogue=catalogue_mod.load(), manifest_path="app.yaml")
    (release_wf,) = [w for w in cipipeline.workflows(loaded, yaml.safe_load(text), product="app") if w.key == "release"]
    return yaml.safe_load(workflowgen.render(release_wf, manifest=loaded, product="app", source="app.yaml",
                                             artifacts={}))


def _steps(doc: dict) -> list[dict]:
    return doc["jobs"]["release"]["steps"]


def test_a_release_tag_with_token_app_is_minted_a_token_with_workflows_write_right_before_it():
    # act
    steps = _steps(_app_release(APP))

    # assert: the `token: app` path's own step, asking contents AND workflows, then the tag with its token
    at = next(i for i, s in enumerate(steps) if "./app.sh release tag" in str(s.get("run", "")))
    mint = steps[at - 1]
    assert mint["uses"] == workflowgen.APP_TOKEN_ACTION
    assert mint["with"]["client-id"] == "${{ secrets.MY_APP_X_CLIENT_ID }}"
    assert mint["with"]["private-key"] == "${{ secrets.MY_APP_X_APP_KEY }}"
    assert (mint["with"]["permission-contents"], mint["with"]["permission-workflows"]) == ("write", "write")
    assert steps[at]["env"][workflowgen.APP_TOKEN_ENV] == f"${{{{ steps.{mint['id']}.outputs.token }}}}"
    # and the secrets are checked before anything is cut
    check = next(s for s in steps if s.get("name") == workflowgen.APP_SECRETS_CHECK_NAME)
    assert set(check["env"]) == {"SET_MY_APP_X_CLIENT_ID", "SET_MY_APP_X_APP_KEY"}
    assert steps.index(check) < at


def test_another_token_app_leaf_is_still_minted_contents_alone():
    """The tap's token writes a formula; `workflows` is the cut's alone."""
    # act
    doc = yaml.safe_load(RELEASE_YML.read_text(encoding="utf-8"))
    mints = [s for job in doc["jobs"].values() for s in job["steps"] if s.get("uses") == workflowgen.APP_TOKEN_ACTION]

    # assert
    assert mints and all("permission-workflows" not in s["with"] for s in mints)


@pytest.mark.parametrize("token, said", [(APP, "app"), ("", "github")])
def test_the_commit_step_is_told_which_token_cuts_the_tag(token, said):
    # act
    (step,) = [s for s in _steps(_app_release(token)) if s.get("id") == releasepipeline.COMMIT_OUTPUT]

    # assert
    assert step["env"][releasepipeline.TAG_TOKEN_ENV] == said


def test_without_an_app_the_workflow_refusal_names_the_secrets_that_are_the_way_out(lab, runner):
    # arrange: C green; D changes a workflow and has no run yet
    _commit(lab.work, "C")
    _git(lab.work, "push", "-q", "origin", "main")
    green = _sha(lab.work)
    _change_workflow(lab, "D")
    runner.green[("main", "push")] = [green]

    # act
    done = runner.run("v1.0.0", GITHUB_REPOSITORY="owner/my-app.x")

    # assert: the names `token: app` would mint from for this repository - the kernel's own rule, not a copy
    client, key = workflowgen._app_secrets("owner", "my-app.x")
    assert done.returncode == 1
    assert f"{client} and {key}" in done.stdout
    assert "token: app" in done.stdout and "workflows" in done.stdout
    assert runner.chosen() == ""


def test_with_an_app_a_commit_whose_workflows_differ_is_released(lab, runner):
    # arrange
    _commit(lab.work, "C")
    _git(lab.work, "push", "-q", "origin", "main")
    green = _sha(lab.work)
    _change_workflow(lab, "D")
    runner.green[("main", "push")] = [green]

    # act
    done = runner.run("v1.0.0", **{releasepipeline.TAG_TOKEN_ENV: "app"})

    # assert
    assert done.returncode == 0, done.stdout + done.stderr
    assert runner.chosen() == green
    assert "::notice::" in done.stdout and ".github/workflows/ci.yml" in done.stdout


def _header_token(auth: dict[str, str]) -> str:
    import base64
    value = auth[f"GIT_CONFIG_VALUE_{int(auth['GIT_CONFIG_COUNT']) - 1}"]
    return base64.b64decode(value.split("basic ")[1]).decode().split(":", 1)[1]


def test_inside_authenticated_origin_is_asked_with_the_token_given(monkeypatch):
    # arrange
    monkeypatch.setenv("GITHUB_TOKEN", "run-token")

    # act
    with gitops.authenticated("app-token"):
        inside = gitops.remote_auth()
    after = gitops.remote_auth()

    # assert
    assert (_header_token(inside), _header_token(after)) == ("app-token", "run-token")


@pytest.mark.parametrize("app, expected", [("app-token", "app-token"), ("", "run-token")])
def test_release_tag_pushes_with_the_app_token_when_its_step_holds_one(lab, capsys, monkeypatch, app, expected):
    # arrange
    monkeypatch.setenv("GITHUB_TOKEN", "run-token")
    monkeypatch.setenv(workflowgen.APP_TOKEN_ENV, app)
    seen: list[str] = []
    real = gitops.push_tag

    def push_tag(name: str, *, branch: str = ""):
        seen.append(_header_token(gitops.remote_auth()))
        return real(name, branch=branch)

    monkeypatch.setattr(gitops, "push_tag", push_tag)

    # act
    rc = release.tag("v1.0.0")

    # assert
    assert rc == 0, _out(capsys)
    assert seen == [expected]


def test_release_tag_refuses_an_app_minted_for_another_repository(lab, capsys, monkeypatch):
    # arrange
    monkeypatch.setenv("GITHUB_REPOSITORY", "owner/product")

    # act
    rc = release.tag("v1.0.0", repository="owner/elsewhere")

    # assert
    out = _out(capsys)
    assert rc == 1
    assert "owner/elsewhere" in out and "owner/product" in out
    assert lab.remote_tags() == {}


@pytest.mark.parametrize("repository", ["owner/my-app.x", "owner/owner.github.io", "owner/Simplon", "o/a_b-9"])
def test_the_commit_steps_secret_names_are_the_kernels_own_rule(repository):
    """The refusal names the secrets in shell; `workflowgen.secret_prefix` is the rule `token: app` mints by."""
    # arrange
    (line,) = [line.strip() for line in _commit_step()["run"].splitlines() if line.strip().startswith("prefix=")]

    # act
    said = subprocess.run(["bash", "-c", f'{line}\nprintf %s "$prefix"'], env={**os.environ, "GITHUB_REPOSITORY":
                          repository}, capture_output=True, text=True, check=True).stdout

    # assert
    assert said == workflowgen.secret_prefix(repository)
