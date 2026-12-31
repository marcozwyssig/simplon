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

import sitepages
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
    head = _sha(lab.work)
    asked.green.add(head)

    # act
    rc = release.check("v1.0.1")

    # assert: si#1225, main's commit descends from the line's tip, so the way out is a fast-forward
    out = _out(capsys)
    assert rc == 1
    assert "origin/release/v1.0 does not carry this commit" in out
    assert release.FAST_FORWARD.format(line="release/v1.0", sha=head) in out
    assert "cherry-pick" not in out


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

    # assert: si#1193's decision, which runs nothing of the checkout either, may stand between them
    after = 2 if names[at + 1] == releasepipeline.NEWEST_OUTPUT else 1
    assert names.index("Provision the launcher before any step holds a token") == at + after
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


@pytest.mark.parametrize("position", ["first", "middle", "last"])
def test_the_newest_green_commit_is_found_among_several_green_runs(lab, runner, position):
    """si#1198: GitHub lists one head sha per line. With two or more green runs the list held newlines, which the
    space-delimited match never saw, so every release without a named commit was refused (biz-cockpit's dry run
    of v0.2.0). The listing order is GitHub's (newest run first), so the wanted sha is tried at every position."""
    # arrange: three green commits on main, the newest one is HEAD
    old = _commit(lab.work, "one")
    mid = _commit(lab.work, "two")
    head = _commit(lab.work, "three")
    _git(lab.work, "push", "-q", "origin", "main")
    others = [old, mid]
    listed = {"first": [head, *others], "middle": [old, head, mid], "last": [*others, head]}[position]
    runner.green[("main", "push")] = listed

    # act
    done = runner.run("v1.0.0")

    # assert
    assert done.returncode == 0, done.stdout + done.stderr
    assert runner.chosen() == head
    assert "0 newer without one" in done.stdout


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


# --- decision 8 (Marco, 2026-12-13): a GitHub App token with `workflows` cuts the tag, the kernel's default ----------

APP_PRODUCT = """
product: app
words: 2
artifacts:
  app-notes: { kind: release-notes, path: build/release/notes.md }
  app-tag: { kind: tag }
  app-release: { kind: release }
ci:
  test:
    tasks:
      unit: { command: "toolchain:run", level: unit, type: functional, unattended: true, with: { command: "true" } }
  release:
    tasks:
      check: { command: "release:check" }
      notes: { command: "release:notes", produces: { release-notes: app-notes } }
      tag: { command: "release:tag", consumes: { release-notes: app-notes }, produces: { tag: app-tag } }
      all:
        depends_on: [check, notes, tag]
        passes: [tag]
        produces: { release: app-release }
        stop_on_failure: true
        help: "The release."
"""


def _app_release() -> dict:
    from simplon.manifest import catalogue as catalogue_mod
    from simplon.manifest import load as manifest_mod
    from simplon.tasks import cipipeline
    loaded = manifest_mod.load(APP_PRODUCT, catalogue=catalogue_mod.load(), manifest_path="app.yaml")
    (release_wf,) = [w for w in cipipeline.workflows(loaded, yaml.safe_load(APP_PRODUCT), product="app")
                     if w.key == "release"]
    return yaml.safe_load(workflowgen.render(release_wf, manifest=loaded, product="app", source="app.yaml",
                                             artifacts={}))


def _steps(doc: dict) -> list[dict]:
    return doc["jobs"]["release"]["steps"]


def _by_id(steps: list[dict], ident: str) -> dict:
    (step,) = [s for s in steps if s.get("id") == ident]
    return step


def test_a_release_that_declares_nothing_mints_the_app_token_right_before_release_tag():
    """Marco: the kernel's default, no manifest key - APP_PRODUCT says nothing about a token."""
    # act
    steps = _steps(_app_release())

    # assert: the token step, asking contents AND workflows, with the secrets the repository's name gives
    at = next(i for i, s in enumerate(steps) if "./app.sh release tag" in str(s.get("run", "")))
    mint = steps[at - 1]
    assert mint["id"] == releasepipeline.APP_TOKEN_ID and mint["uses"] == workflowgen.APP_TOKEN_ACTION
    assert mint["with"]["client-id"] == "${{ secrets[format('{0}_CLIENT_ID', steps.app-prefix.outputs.prefix)] }}"
    assert mint["with"]["private-key"] == "${{ secrets[format('{0}_APP_KEY', steps.app-prefix.outputs.prefix)] }}"
    assert (mint["with"]["permission-contents"], mint["with"]["permission-workflows"]) == ("write", "write")
    assert mint["if"] == "${{ steps.app.outputs.token == 'app' && !inputs.dry_run }}"
    assert steps[at]["env"][workflowgen.APP_TOKEN_ENV] == "${{ steps.app-token-tag.outputs.token }}"
    # and whether the secrets are there is asked before the commit is even chosen
    names = [s.get("id") for s in steps]
    assert names.index(releasepipeline.APP_PREFIX_ID) < names.index(releasepipeline.APP_ID) < names.index("commit")
    assert _by_id(steps, "commit")["env"][releasepipeline.TAG_TOKEN_ENV] == "${{ steps.app.outputs.token }}"


def test_a_failed_mint_is_red_never_a_silent_fall_back_to_the_runs_token():
    """A present but broken secret: the mint step fails, and nothing lets the job go on to push with GITHUB_TOKEN."""
    # act
    steps = _steps(_app_release())

    # assert
    mint = _by_id(steps, releasepipeline.APP_TOKEN_ID)
    at = steps.index(mint)
    assert "continue-on-error" not in mint
    assert not any(word in str(steps[at + 1].get("if", "")) for word in ("always()", "failure()", "!cancelled()"))


def test_simplons_own_release_yml_mints_for_release_tag_too():
    # act
    steps = yaml.safe_load(RELEASE_YML.read_text(encoding="utf-8"))["jobs"]["release"]["steps"]

    # assert
    assert _by_id(steps, releasepipeline.APP_TOKEN_ID)["with"]["permission-workflows"] == "write"


def test_another_token_app_leaf_is_still_minted_contents_alone():
    """The tap's token writes a formula; `workflows` is the cut's alone."""
    # act
    doc = yaml.safe_load(RELEASE_YML.read_text(encoding="utf-8"))
    mints = [s for job in doc["jobs"].values() for s in job["steps"]
             if s.get("uses") == workflowgen.APP_TOKEN_ACTION and s.get("id") != releasepipeline.APP_TOKEN_ID]

    # assert
    assert mints and all("permission-workflows" not in s["with"] for s in mints)


def _ask(client: bool, key: bool, tmp_path: Path) -> tuple[subprocess.CompletedProcess, str]:
    step = _by_id(yaml.safe_load(RELEASE_YML.read_text(encoding="utf-8"))["jobs"]["release"]["steps"],
                  releasepipeline.APP_ID)
    output = tmp_path / "out"
    output.write_text("")
    env = {**os.environ, "PREFIX": "SIMPLON", "GITHUB_OUTPUT": str(output),
           "SET_CLIENT_ID": str(client).lower(), "SET_APP_KEY": str(key).lower()}
    done = subprocess.run(["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", step["run"]], env=env,
                          capture_output=True, text=True)
    return done, output.read_text()


@pytest.mark.parametrize("client, key, token", [(True, True, "app"), (False, False, "github")])
def test_both_secrets_mean_the_app_and_neither_means_the_runs_token(tmp_path, client, key, token):
    # act
    done, output = _ask(client, key, tmp_path)

    # assert
    assert done.returncode == 0, done.stdout + done.stderr
    assert output == f"token={token}\n"


@pytest.mark.parametrize("client, key", [(True, False), (False, True)])
def test_one_secret_alone_is_a_broken_setup_and_red(tmp_path, client, key):
    # act
    done, output = _ask(client, key, tmp_path)

    # assert
    assert done.returncode == 1
    assert "SIMPLON_CLIENT_ID and SIMPLON_APP_KEY" in done.stdout
    assert output == ""


def test_the_apps_secret_presence_reaches_the_step_as_true_or_false_never_the_value():
    # act
    step = _by_id(yaml.safe_load(RELEASE_YML.read_text(encoding="utf-8"))["jobs"]["release"]["steps"],
                  releasepipeline.APP_ID)

    # assert
    assert all(value.endswith("!= '' }}") for name, value in step["env"].items() if name.startswith("SET_"))


def test_without_an_app_the_workflow_refusal_names_the_secrets_and_the_permissions(lab, runner):
    # arrange: C green; D changes a workflow and has no run yet
    _commit(lab.work, "C")
    _git(lab.work, "push", "-q", "origin", "main")
    green = _sha(lab.work)
    _change_workflow(lab, "D")
    runner.green[("main", "push")] = [green]

    # act
    done = runner.run("v1.0.0", GITHUB_REPOSITORY="owner/my-app.x", **{releasepipeline.TAG_TOKEN_ENV: "github"})

    # assert: the names the App step asks for in this repository - the kernel's own rule, not a copy
    client, key = workflowgen._app_secrets("owner", "my-app.x")
    assert done.returncode == 1
    assert f"{client} and {key}" in done.stdout
    assert "Contents and Workflows read and write" in done.stdout and "nothing in the manifest" in done.stdout
    assert "token: app" not in done.stdout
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


@pytest.mark.parametrize("repository", ["owner/my-app.x", "owner/owner.github.io", "owner/Simplon", "o/a_b-9"])
def test_the_commit_steps_secret_names_are_the_kernels_own_rule(repository):
    """The refusal names the secrets in shell; `workflowgen.secret_prefix` is the rule `token: app` mints by."""
    # arrange
    steps = yaml.safe_load(RELEASE_YML.read_text(encoding="utf-8"))["jobs"]["release"]["steps"]
    lines = {line.strip() for step in (_commit_step(), _by_id(steps, releasepipeline.APP_PREFIX_ID))
             for line in step["run"].splitlines() if line.strip().startswith("prefix=")}
    (line,) = lines

    # act
    said = subprocess.run(["bash", "-c", f'{line}\nprintf %s "$prefix"'], env={**os.environ, "GITHUB_REPOSITORY":
                          repository}, capture_output=True, text=True, check=True).stdout

    # assert
    assert said == workflowgen.secret_prefix(repository)


def test_release_tag_is_told_the_jobs_decision_beside_the_token():
    # act
    steps = _steps(_app_release())

    # assert
    (tag,) = [s for s in steps if "./app.sh release tag" in str(s.get("run", ""))]
    assert tag["env"][release.TAG_TOKEN_ENV] == "${{ steps.app.outputs.token }}"
    assert releasepipeline.TAG_TOKEN_ENV == release.TAG_TOKEN_ENV


# --- si#1225: a patch dispatch of a commit its line does not carry names the way out -------------------------------
#
# The way out is decided by a real ancestry check: a commit that descends from the line's tip is a fast-forward
# away, one that does not is picked onto the line. A git that could not answer is red with its own words and read as
# neither. The git that fails is a wrapper on PATH around the real one, failing exactly one `merge-base` question:
# a real repository cannot be made to fail that question between the step's own `rev-parse` and its ancestry checks.

def _failing_git(tmp_path: Path, asked: str, *, says: str = "", rc: int = 128) -> Path:
    """A `git` that prints `says` and exits `rc` (128: a failure) for the call whose arguments (after `-C <dir>`)
    match the shell pattern `asked`; every other call is the real git's, `-C <dir>` included."""
    real = subprocess.run(["sh", "-c", "command -v git"], capture_output=True, text=True, check=True).stdout.strip()
    stub = tmp_path / "git-stub"
    stub.mkdir()
    shim = stub / "git"
    quoted = asked.replace("'", "'\\''")
    shim.write_text(
        "#!/bin/sh\n"
        f"pat='{quoted}'\n"
        'if [ "$1" = -C ]; then dir="$2"; shift 2; else dir=.; fi\n'
        f'case "$*" in $pat) printf \'%s\' \'{says}\'; [ {rc} = 0 ] || echo "fatal: stand-in failure" >&2; '
        f'exit {rc} ;; esac\n'
        f'exec {real} -C "$dir" "$@"\n', encoding="utf-8")
    shim.chmod(0o755)
    return stub


def _main_fix_after_the_line(lab: Lab) -> str:
    """v1.0.0 opened release/v1.0; a fix then merged to main, which the line has not taken."""
    _open_line(lab, "v1.0.0", "release/v1.0")
    fix = _commit(lab.work, "the-fix")
    _git(lab.work, "push", "-q", "origin", "main")
    _git(lab.work, "fetch", "-q", "origin")
    return fix


def _main_fix_beside_a_moved_line(lab: Lab) -> str:
    """As `_main_fix_after_the_line`, but the line moved on by a pick of its own first: main's fix no longer
    descends from the line's tip. HEAD is main's fix."""
    _open_line(lab, "v1.0.0", "release/v1.0")
    _pick_onto(lab, "release/v1.0", "picked-earlier")
    _git(lab.work, "checkout", "-q", "main")
    fix = _commit(lab.work, "the-fix")
    _git(lab.work, "push", "-q", "origin", "main")
    _git(lab.work, "fetch", "-q", "origin")
    return fix


def _pick_pr_head(lab: Lab, *, line_has_a_pick: bool) -> str:
    """The head of a cherry-pick pull request against release/v1.0: a fix merged to main, picked onto a branch cut
    from the line's tip and pushed for review - not to the line. With `line_has_a_pick`, the line already took a pick
    of an earlier main fix. HEAD is the PR's head. `-x`, as pick bots do: without it a pick onto the fix's own parent
    within the same second is the very same commit, which main then carries."""
    _open_line(lab, "v1.0.0", "release/v1.0")
    if line_has_a_pick:
        _git(lab.work, "checkout", "-q", "main")
        earlier = _commit(lab.work, "earlier-fix")
        _git(lab.work, "push", "-q", "origin", "main")
        _git(lab.work, "checkout", "-q", "--detach", "origin/release/v1.0")
        _git(lab.work, "cherry-pick", "-x", earlier)
        _git(lab.work, "push", "-q", "origin", "HEAD:refs/heads/release/v1.0")
    _git(lab.work, "checkout", "-q", "main")
    fix = _commit(lab.work, "the-fix")
    _git(lab.work, "push", "-q", "origin", "main")
    _git(lab.work, "fetch", "-q", "origin")
    _git(lab.work, "checkout", "-q", "-b", "pick-the-fix", "origin/release/v1.0")
    _git(lab.work, "cherry-pick", "-x", fix)
    _git(lab.work, "push", "-q", "origin", "pick-the-fix")
    _git(lab.work, "fetch", "-q", "origin")
    return _sha(lab.work)


def _clean_pick(lab: Lab) -> str:
    return _pick_pr_head(lab, line_has_a_pick=False)


#: Each question a patch asks git, as a pattern over its arguments, with the arrangement that reaches it.
_QUESTIONS = {
    "carries": ("merge-base --is-ancestor * *origin/release/v1.0", _main_fix_after_the_line),
    "descends": ("merge-base --is-ancestor *origin/release/v1.0 *", _main_fix_after_the_line),
    "merged": ("merge-base --is-ancestor * *origin/main", _main_fix_after_the_line),
    "picks": ("cherry *", _clean_pick),
}


@pytest.mark.parametrize("line_has_a_pick", [False, True], ids=["clean-line", "line-with-a-pick"])
def test_a_patch_dispatch_of_a_pick_pr_head_says_land_it_on_the_line(lab, runner, line_has_a_pick):
    # arrange
    head = _pick_pr_head(lab, line_has_a_pick=line_has_a_pick)

    # act
    done = runner.run("v1.0.1", commit=head)

    # assert
    assert done.returncode == 1
    assert release.LAND_PICKS.format(line="release/v1.0", sha=head) in done.stdout
    assert "merge " + head not in done.stdout and "cherry-pick " + head not in done.stdout
    assert runner.chosen() == ""


@pytest.mark.parametrize("line_has_a_pick", [False, True], ids=["clean-line", "line-with-a-pick"])
def test_release_check_says_land_it_on_the_line_for_a_pick_pr_head(lab, asked, capsys, line_has_a_pick):
    # arrange
    head = _pick_pr_head(lab, line_has_a_pick=line_has_a_pick)
    asked.green.add(head)

    # act
    rc = release.check("v1.0.1")

    # assert
    out = _out(capsys)
    assert rc == 1
    assert release.LAND_PICKS.format(line="release/v1.0", sha=head) in out
    assert "merge " + head not in out and "cherry-pick " + head not in out


def test_a_patch_dispatch_of_a_main_commit_ahead_of_its_line_names_the_fast_forward(lab, runner):
    # arrange
    fix = _main_fix_after_the_line(lab)

    # act
    done = runner.run("v1.0.1", commit=fix)

    # assert
    assert done.returncode == 1
    assert f"origin/release/v1.0 does not carry {fix}" in done.stdout
    assert release.FAST_FORWARD.format(line="release/v1.0", sha=fix) in done.stdout
    assert "cherry-pick" not in done.stdout
    assert runner.chosen() == ""


def test_the_fast_forward_the_refusal_names_is_the_way_out(lab, runner):
    """The command the refusal prints, run as printed, is what makes the next dispatch go through."""
    # arrange
    fix = _main_fix_after_the_line(lab)
    said = runner.run("v1.0.1", commit=fix).stdout
    command = said.split(f"fast-forward release/v1.0 to {fix}: ", 1)[1].split(";", 1)[0]

    # act
    pushed = subprocess.run(command.split(), cwd=lab.work, capture_output=True, text=True)
    done = runner.run("v1.0.1", commit=fix)

    # assert
    assert command == f"git push origin {fix}:refs/heads/release/v1.0"
    assert pushed.returncode == 0, pushed.stderr
    assert done.returncode == 0, done.stdout + done.stderr
    assert runner.chosen() == fix


def test_a_patch_dispatch_of_a_main_commit_beside_its_line_names_the_cherry_pick(lab, runner):
    # arrange
    fix = _main_fix_beside_a_moved_line(lab)

    # act
    done = runner.run("v1.0.1", commit=fix)

    # assert
    assert done.returncode == 1
    assert f"origin/release/v1.0 does not carry {fix}" in done.stdout
    assert release.CHERRY_PICK.format(line="release/v1.0", sha=fix) in done.stdout
    assert "fast-forward" not in done.stdout


@pytest.mark.parametrize("question", sorted(_QUESTIONS))
def test_a_failed_ancestry_check_in_the_commit_step_is_red_and_read_as_neither(lab, runner, tmp_path, question):
    # arrange
    pattern, arrange = _QUESTIONS[question]
    fix = arrange(lab)
    stub = _failing_git(tmp_path, pattern)

    # act
    done = runner.run("v1.0.1", commit=fix, PATH=f"{stub}{os.pathsep}{runner.stub}{os.pathsep}{os.environ['PATH']}")

    # assert
    assert done.returncode == 1
    assert "could not ask git whether" in done.stdout and "exited 128" in done.stdout
    assert "the way out has no answer" in done.stdout or question == "carries"
    assert "fast-forward" not in done.stdout and "cherry-pick" not in done.stdout and "merge " not in done.stdout
    assert ("does not carry" in done.stdout) is (question != "carries"), "only a line that really does not carry it"
    assert runner.chosen() == ""


def test_release_check_names_the_cherry_pick_for_a_commit_beside_its_line(lab, asked, capsys):
    # arrange
    fix = _main_fix_beside_a_moved_line(lab)
    asked.green.add(fix)

    # act
    rc = release.check("v1.0.1")

    # assert
    out = _out(capsys)
    assert rc == 1
    assert release.CHERRY_PICK.format(line="release/v1.0", sha=fix) in out
    assert "fast-forward" not in out


@pytest.mark.parametrize("question", sorted(_QUESTIONS))
def test_a_failed_ancestry_check_in_release_check_is_red_and_read_as_neither(lab, asked, capsys, tmp_path,
                                                                             monkeypatch, question):
    # arrange
    pattern, arrange = _QUESTIONS[question]
    arrange(lab)
    stub = _failing_git(tmp_path, pattern)
    monkeypatch.setenv("PATH", f"{stub}{os.pathsep}{os.environ['PATH']}")

    # act
    rc = release.check("v1.0.1")

    # assert
    out = _out(capsys)
    assert rc == 1
    assert "could not ask git whether" in out
    assert ("the way out has no answer" in out) is (question != "carries")
    assert "fast-forward" not in out and "cherry-pick" not in out and "merge " not in out
    assert asked == [], "nothing is asked of GitHub about a commit whose line has no answer"


def test_releasing_md_quotes_every_way_out_as_the_refusal_says_it():
    # arrange
    page = sitepages.chapter("releasing.md").read_text(encoding="utf-8")

    # assert
    assert release.FAST_FORWARD.format(line="release/vX.Y", sha="<sha>") in page
    assert release.CHERRY_PICK.format(line="release/vX.Y", sha="<sha>") in page
    assert release.MERGE_FIRST.format(line="release/vX.Y", sha="<sha>", main="main") in page
    assert release.LAND_PICKS.format(line="release/vX.Y", sha="<sha>") in page
    assert release.ONLY_MERGES.format(line="release/vX.Y", sha="<sha>", main="main") in page


def _unmerged_ahead_of_the_line(lab: Lab) -> str:
    """v1.0.0 opened release/v1.0; a feature branch on origin then carries a commit main never merged. HEAD is it."""
    _open_line(lab, "v1.0.0", "release/v1.0")
    _git(lab.work, "checkout", "-q", "-b", "feature")
    unmerged = _commit(lab.work, "unmerged")
    _git(lab.work, "push", "-q", "origin", "feature")
    _git(lab.work, "fetch", "-q", "origin")
    return unmerged


def test_a_patch_dispatch_of_an_unmerged_commit_ahead_of_its_line_says_merge_it_first(lab, runner):
    # arrange
    unmerged = _unmerged_ahead_of_the_line(lab)

    # act
    done = runner.run("v1.0.1", commit=unmerged)

    # assert
    assert done.returncode == 1
    assert release.MERGE_FIRST.format(line="release/v1.0", sha=unmerged, main="main") in done.stdout
    assert release.FAST_FORWARD.format(line="release/v1.0", sha=unmerged) not in done.stdout
    assert release.CHERRY_PICK.format(line="release/v1.0", sha=unmerged) not in done.stdout
    assert runner.chosen() == "" and _sha(runner.checkout) != unmerged


def test_release_check_says_merge_it_first_for_an_unmerged_commit_ahead_of_its_line(lab, asked, capsys):
    # arrange
    unmerged = _unmerged_ahead_of_the_line(lab)
    asked.green.add(unmerged)

    # act
    rc = release.check("v1.0.1")

    # assert
    out = _out(capsys)
    assert rc == 1
    assert release.MERGE_FIRST.format(line="release/v1.0", sha=unmerged, main="main") in out
    assert release.FAST_FORWARD.format(line="release/v1.0", sha=unmerged) not in out
    assert release.CHERRY_PICK.format(line="release/v1.0", sha=unmerged) not in out


def test_a_failed_ancestry_check_for_a_minor_is_red_and_not_read_as_not_carried(lab, asked, capsys, tmp_path,
                                                                               monkeypatch):
    # arrange: vX.Y.0 is cut from main, which really carries HEAD
    stub = _failing_git(tmp_path, "merge-base --is-ancestor * *origin/main")
    monkeypatch.setenv("PATH", f"{stub}{os.pathsep}{os.environ['PATH']}")

    # act
    rc = release.check("v2.0.0")

    # assert
    out = _out(capsys)
    assert rc == 1
    assert "could not ask git whether origin/main carries this commit" in out
    assert "does not carry" not in out
    assert asked == []


def test_a_git_that_cannot_say_whether_origin_has_the_default_branch_is_red_for_a_minor(lab, asked, capsys, tmp_path,
                                                                                       monkeypatch):
    # arrange: origin really has main; the look at it fails
    stub = _failing_git(tmp_path, "rev-parse --verify --quiet origin/main^{commit}")
    monkeypatch.setenv("PATH", f"{stub}{os.pathsep}{os.environ['PATH']}")

    # act
    rc = release.check("v2.0.0")

    # assert
    out = _out(capsys)
    assert rc == 1
    assert "could not ask git whether origin has main" in out
    assert "does not carry" not in out
    assert asked == []


def test_the_commit_step_refuses_a_minor_commit_main_does_not_carry_with_merge_it_first(lab, runner):
    # arrange
    _git(lab.work, "checkout", "-q", "-b", "feature")
    unmerged = _commit(lab.work, "unmerged")
    _git(lab.work, "push", "-q", "origin", "feature")

    # act
    done = runner.run("v2.0.0", commit=unmerged)

    # assert
    assert done.returncode == 1
    assert f"origin/main does not carry {unmerged}" in done.stdout and "merge it first" in done.stdout
    assert "could not ask" not in done.stdout and "fast-forward" not in done.stdout
    assert runner.chosen() == ""


def test_a_failed_ancestry_check_for_a_minor_in_the_commit_step_is_red_and_not_read_as_not_carried(lab, runner,
                                                                                                tmp_path):
    # arrange: main really carries its own tip
    stub = _failing_git(tmp_path, "merge-base --is-ancestor * *origin/main")

    # act
    done = runner.run("v2.0.0", commit=_sha(lab.work),
                      PATH=f"{stub}{os.pathsep}{runner.stub}{os.pathsep}{os.environ['PATH']}")

    # assert
    assert done.returncode == 1
    assert "could not ask git whether origin/main carries" in done.stdout and "exited 128" in done.stdout
    assert "does not carry" not in done.stdout
    assert runner.chosen() == ""


def test_a_git_that_cannot_say_whether_origin_has_the_line_is_red_for_a_patch(lab, asked, capsys, tmp_path,
                                                                             monkeypatch):
    # arrange: origin really has release/v1.0; the look at it fails
    _open_line(lab, "v1.0.0", "release/v1.0")
    stub = _failing_git(tmp_path, "rev-parse --verify --quiet origin/release/v1.0^{commit}")
    monkeypatch.setenv("PATH", f"{stub}{os.pathsep}{os.environ['PATH']}")

    # act
    rc = release.check("v1.0.1")

    # assert
    out = _out(capsys)
    assert rc == 1
    assert "could not ask git whether origin has release/v1.0" in out
    assert "origin has no release/v1.0" not in out
    assert asked == []



# --- si#1225 re-review: a pick is told by patch identity OR by its `cherry-pick -x` trailer --------------------------

def _drifted_pick(lab: Lab, *, x: bool) -> str:
    """main changes line 3 of a file, then fixes line 5; the fix is picked onto a branch cut from release/v1.0, where
    line 3 never changed. The pick applies cleanly, but its context differs, so `git cherry` marks it `+` (measured).
    HEAD is the pick, pushed as a pull request's head."""
    (lab.work / "f").write_text("".join(f"{n}\n" for n in range(1, 11)), encoding="utf-8")
    _git(lab.work, "add", "f")
    _git(lab.work, "commit", "-qm", "f")
    _git(lab.work, "push", "-q", "origin", "main")
    _open_line(lab, "v1.0.0", "release/v1.0")
    for old, new in (("3", "three"), ("5", "five")):
        text = (lab.work / "f").read_text(encoding="utf-8").replace(f"\n{old}\n", f"\n{new}\n")
        (lab.work / "f").write_text(text, encoding="utf-8")
        _git(lab.work, "commit", "-qam", f"line {old}")
    fix = _sha(lab.work)
    _git(lab.work, "push", "-q", "origin", "main")
    _git(lab.work, "checkout", "-q", "-b", "pick-the-fix", "origin/release/v1.0")
    picked = _git(lab.work, "cherry-pick", *(["-x"] if x else []), fix)
    assert picked.returncode == 0, picked.stderr
    _git(lab.work, "push", "-q", "origin", "pick-the-fix")
    _git(lab.work, "fetch", "-q", "origin")
    head = _sha(lab.work)
    assert _git(lab.work, "cherry", "origin/main", head, "origin/release/v1.0").stdout.startswith("+ ")
    return head


def _trailer_naming_an_unmerged_commit(lab: Lab) -> str:
    """A commit on a branch cut from release/v1.0 whose `-x` trailer names a feature commit main never merged."""
    _open_line(lab, "v1.0.0", "release/v1.0")
    _git(lab.work, "checkout", "-q", "-b", "feature")
    unmerged = _commit(lab.work, "feature-work")
    _git(lab.work, "push", "-q", "origin", "feature")
    _git(lab.work, "checkout", "-q", "-b", "pick-the-feature", "origin/release/v1.0")
    (lab.work / "picked").write_text("picked", encoding="utf-8")
    _git(lab.work, "add", "picked")
    _git(lab.work, "commit", "-qm", f"the feature\n\n(cherry picked from commit {unmerged})")
    _git(lab.work, "push", "-q", "origin", "pick-the-feature")
    _git(lab.work, "fetch", "-q", "origin")
    return _sha(lab.work)


def _main_merged_into_the_line(lab: Lab) -> str:
    """A pull request that merges main into release/v1.0: its head is a merge, and every other commit since the line's
    tip is one main carries, so `git cherry` lists nothing (rc 0)."""
    fix = _main_fix_after_the_line(lab)
    _git(lab.work, "checkout", "-q", "-b", "merge-main", "origin/release/v1.0")
    _git(lab.work, "merge", "-q", "--no-ff", "-m", "merge main into the line", fix)
    _git(lab.work, "push", "-q", "origin", "merge-main")
    _git(lab.work, "fetch", "-q", "origin")
    head = _sha(lab.work)
    listed = _git(lab.work, "cherry", "origin/main", head, "origin/release/v1.0")
    assert listed.returncode == 0 and listed.stdout == ""
    return head


_X_CASES = {
    "drifted -x pick": (lambda lab: _drifted_pick(lab, x=True), "LAND_PICKS"),
    "drifted plain pick (the recorded limit)": (lambda lab: _drifted_pick(lab, x=False), "MERGE_FIRST"),
    "trailer naming a commit main does not carry": (_trailer_naming_an_unmerged_commit, "MERGE_FIRST"),
    "main merged into the line": (_main_merged_into_the_line, "ONLY_MERGES"),
}
_WAYS = ("LAND_PICKS", "MERGE_FIRST", "ONLY_MERGES")


def _says(text: str, sha: str) -> set[str]:
    return {name for name in _WAYS
            if getattr(release, name).format(line="release/v1.0", sha=sha, main="main") in text}


@pytest.mark.parametrize("case", sorted(_X_CASES))
def test_the_commit_step_tells_a_pick_by_identity_or_by_its_x_trailer(lab, runner, case):
    # arrange
    arrange, way = _X_CASES[case]
    head = arrange(lab)

    # act
    done = runner.run("v1.0.1", commit=head)

    # assert: ONLY_MERGES quotes both of the others, so it is told by its own text
    assert done.returncode == 1
    assert way in _says(done.stdout, head), done.stdout
    assert "could not ask" not in done.stdout
    if way != "ONLY_MERGES":
        assert _says(done.stdout, head) == {way}


@pytest.mark.parametrize("case", sorted(_X_CASES))
def test_release_check_tells_a_pick_by_identity_or_by_its_x_trailer(lab, asked, capsys, case):
    # arrange
    arrange, way = _X_CASES[case]
    head = arrange(lab)
    asked.green.add(head)

    # act
    rc = release.check("v1.0.1")

    # assert
    out = _out(capsys)
    assert rc == 1
    assert way in _says(out, head), out
    assert "could not ask" not in out
    if way != "ONLY_MERGES":
        assert _says(out, head) == {way}


@pytest.mark.parametrize("says", ["? {head}", "+", "+ {head} extra"])
def test_a_git_cherry_listing_neither_mark_nor_commit_is_red_in_both_places(lab, runner, asked, capsys, tmp_path,
                                                                            monkeypatch, says):
    # arrange
    head = _clean_pick(lab)
    asked.green.add(head)
    stub = _failing_git(tmp_path, "cherry *", says=says.format(head=head) + "\n", rc=0)

    # act
    done = runner.run("v1.0.1", commit=head, PATH=f"{stub}{os.pathsep}{runner.stub}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("PATH", f"{stub}{os.pathsep}{os.environ['PATH']}")
    rc = release.check("v1.0.1")

    # assert
    out = _out(capsys)
    for text, code in ((done.stdout, done.returncode), (out, rc)):
        assert code == 1
        assert "could not ask git whether" in text and "the way out has no answer" in text
        assert not _says(text, head)


def test_a_trailer_git_cannot_place_is_red_in_both_places(lab, runner, asked, capsys, tmp_path, monkeypatch):
    # arrange: the drifted -x pick, and the ancestry question about the commit its trailer names fails
    head = _drifted_pick(lab, x=True)
    asked.green.add(head)
    (fix,) = gitops.PICKED_FROM.findall(_git(lab.work, "log", "-1", "--format=%B", head).stdout)
    stub = _failing_git(tmp_path, f"merge-base --is-ancestor {fix} *origin/main")

    # act
    done = runner.run("v1.0.1", commit=head, PATH=f"{stub}{os.pathsep}{runner.stub}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("PATH", f"{stub}{os.pathsep}{os.environ['PATH']}")
    rc = release.check("v1.0.1")

    # assert
    out = _out(capsys)
    for text, code in ((done.stdout, done.returncode), (out, rc)):
        assert code == 1
        assert "could not ask git whether" in text and "cherry-pick -x trailer" in text
        assert not _says(text, head)


def test_a_trailer_naming_a_commit_this_clone_never_had_is_no_pick_in_both_places(lab, runner, asked, capsys):
    """A pick of a pull request's commit that was later squash-merged and deleted: the trailer's sha is in no clone.
    That is a plain "main does not carry it" - merge it first - and never a red that no retry can change."""
    # arrange
    _open_line(lab, "v1.0.0", "release/v1.0")
    _git(lab.work, "checkout", "-q", "-b", "pick-the-gone", "origin/release/v1.0")
    (lab.work / "picked").write_text("picked", encoding="utf-8")
    _git(lab.work, "add", "picked")
    gone = "0123456789abcdef0123456789abcdef01234567"
    _git(lab.work, "commit", "-qm", f"the fix\n\n(cherry picked from commit {gone})")
    _git(lab.work, "push", "-q", "origin", "pick-the-gone")
    _git(lab.work, "fetch", "-q", "origin")
    head = _sha(lab.work)
    asked.green.add(head)
    assert _git(lab.work, "cat-file", "-e", f"{gone}^{{commit}}").returncode != 0

    # act
    done = runner.run("v1.0.1", commit=head)
    rc = release.check("v1.0.1")

    # assert
    out = _out(capsys)
    for text, code in ((done.stdout, done.returncode), (out, rc)):
        assert code == 1
        assert "could not ask" not in text
        assert _says(text, head) == {"MERGE_FIRST"}, text
