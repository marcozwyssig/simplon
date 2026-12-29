"""Unit tests for `release:check` (si#487, part of si#463 D3): the dispatch release refused before anything is cut.

Against REAL repositories - a work tree and a `--bare` origin - for the reason `test_release_tag.py` gives:
the states the check reads (a fetch that fails, a tag origin carries at another commit, a tag at HEAD) do
not exist in a mocked `run()`. The one patch is `remote_tag_commit` returning `None`, because a fetch that
works and an `ls-remote` that fails cannot both be produced against one bare repository.

AAA throughout; each test sets or clears `GITHUB_REF` itself, so the runner's own environment cannot leak in.
"""
from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from types import SimpleNamespace

from simplon.adapters import github
from simplon.manifest import context
from simplon.manifest.context import ProductContext
from simplon.tasks import gitops, release

from conftest import ROOT
from test_release_tag import Lab, _commit, _git, _sha, lab  # noqa: F401 - `lab` is a fixture


@pytest.fixture(autouse=True)
def main_ci_is_green(monkeypatch):
    """Every test but the CI ones below is about another check, so `main`'s CI is answered green for it; the
    seam is the only thing replaced, and the tests of the CI check set their own verdict over this one."""
    monkeypatch.setattr(release, "_ci_verdict",
                        lambda sha, branch, origin="": github.CiVerdict("green", "https://example.invalid/run/1", "success"))


@pytest.fixture
def no_ref(monkeypatch):
    monkeypatch.delenv("GITHUB_REF", raising=False)


def _out(capsys) -> str:
    captured = capsys.readouterr()
    return captured.out + captured.err


# --- the tag itself ------------------------------------------------------------------------------------

def test_an_empty_tag_is_refused_and_asks_which_release(lab, no_ref, capsys):
    # act
    rc = release.check("  ")

    # assert
    assert rc == 1
    assert "which release" in _out(capsys)


@pytest.mark.parametrize("tag", ["0.99.0", "v0.99", "v0.99.0-rc1", "V0.99.0", "v01.2.3", " v1.0.0",
                                 "v1.0.0\n", "v1.0.0; touch pwned", "-v0.99.0"])
def test_a_version_not_spelled_vxyz_is_refused(lab, no_ref, capsys, tag):
    # act
    rc = release.check(tag)

    # assert
    out = _out(capsys)
    assert rc == 1
    assert "vX.Y.Z" in out and repr(tag) in out
    assert not (lab.work / "pwned").exists()


@pytest.mark.parametrize("tag", ["v0.0.0", "v1.4.0", "v10.20.0"])
def test_a_version_spelled_vxyz_passes_the_pattern(lab, no_ref, tag):
    assert release.check(tag) == 0


def test_every_tag_this_repository_carries_matches_the_pattern():
    """The population (moved from simplon's own `release version` test): a pattern that would have refused
    a real release is an expression rule over simplon itself, not a diagnosis. Over every tag, not a sample."""
    tags = subprocess.run(["git", "-C", str(ROOT), "tag", "--list"], capture_output=True, text=True,
                          check=True).stdout.split()

    assert tags, "no tags to measure against"
    assert [t for t in tags if not release.VERSION.fullmatch(t)] == []


# --- where the run was started -------------------------------------------------------------------------

@pytest.mark.parametrize("ref", ["refs/heads/feature", "refs/tags/v1.0.0", "refs/pull/7/merge"])
def test_a_run_started_from_anything_but_the_default_branch_is_refused(lab, monkeypatch, capsys, ref):
    # arrange
    monkeypatch.setenv("GITHUB_REF", ref)

    # act
    rc = release.check("v1.0.0")

    # assert
    out = _out(capsys)
    assert rc == 1
    assert "start the release from main" in out and ref in out


def test_a_run_started_from_main_passes(lab, monkeypatch):
    monkeypatch.setenv("GITHUB_REF", "refs/heads/main")

    assert release.check("v1.0.0") == 0


@pytest.fixture
def master_lab(tmp_path, monkeypatch) -> Lab:
    """`lab`, with `master` as the default branch and origin/HEAD pointing at it."""
    empty = tmp_path / "gitconfig"
    empty.write_text("", encoding="utf-8")
    for name, value in (("GIT_CONFIG_GLOBAL", str(empty)), ("GIT_CONFIG_SYSTEM", str(empty)),
                        ("GIT_AUTHOR_NAME", "Test"), ("GIT_AUTHOR_EMAIL", "test@example.invalid"),
                        ("GIT_COMMITTER_NAME", "Test"), ("GIT_COMMITTER_EMAIL", "test@example.invalid")):
        monkeypatch.setenv(name, value)
    origin, work = tmp_path / "origin.git", tmp_path / "work"
    subprocess.run(["git", "init", "--bare", "-q", "-b", "master", str(origin)], check=True)
    subprocess.run(["git", "init", "-q", "-b", "master", str(work)], check=True)
    _commit(work, "one")
    _git(work, "remote", "add", "origin", str(origin))
    _git(work, "push", "-q", "-u", "origin", "master")
    # NO `remote set-head`: a checkout made the way actions/checkout makes one has no origin/HEAD (final
    # review of si#487, measured on git 2.47), so the default branch must be asked of origin, not read here.
    _git(work, "symbolic-ref", "--delete", "refs/remotes/origin/HEAD")
    monkeypatch.setattr(context, "_current", ProductContext("sample", work, work / "sample.yaml"))
    return Lab(work, origin)


def test_the_default_branch_is_read_not_assumed(master_lab, monkeypatch, capsys):
    # arrange / act
    monkeypatch.setenv("GITHUB_REF", "refs/heads/master")
    on_master = release.check("v1.0.0")
    monkeypatch.setenv("GITHUB_REF", "refs/heads/main")
    on_main = release.check("v1.0.0")

    # assert
    assert (on_master, on_main) == (0, 1)
    assert "start the release from master" in _out(capsys)


def test_without_github_ref_the_branch_is_not_checked_and_it_says_so(lab, no_ref, capsys):
    # act
    rc = release.check("v1.0.0")

    # assert: not red (a local `release all` stays possible) and not silent (a check that did not run is
    # not a pass)
    out = _out(capsys)
    assert rc == 0
    assert "GITHUB_REF" in out and "not checked" in out


# --- origin ---------------------------------------------------------------------------------------------

def test_a_failed_fetch_is_red(lab, no_ref, tmp_path, capsys):
    # arrange
    _git(lab.work, "remote", "set-url", "origin", str(tmp_path / "gone.git"))

    # act
    rc = release.check("v1.0.0")

    # assert
    assert rc == 1
    assert "could not be fetched" in _out(capsys)


def test_no_origin_remote_is_red_at_the_fetch(lab, no_ref, capsys):
    # arrange
    _git(lab.work, "remote", "remove", "origin")

    # act
    rc = release.check("v1.0.0")

    # assert
    out = _out(capsys)
    assert rc == 1
    assert "could not be fetched" in out and "Traceback" not in out


def test_a_commit_the_default_branch_does_not_carry_is_refused(lab, no_ref, capsys):
    # arrange
    _git(lab.work, "checkout", "-q", "-b", "feature")
    _commit(lab.work, "two")

    # act
    rc = release.check("v1.0.0")

    # assert
    out = _out(capsys)
    assert rc == 1
    assert "does not carry" in out and "merge" in out


# --- tags -----------------------------------------------------------------------------------------------

def test_another_version_tag_at_head_is_refused(lab, no_ref, capsys):
    # arrange
    _git(lab.work, "tag", "v0.9.0")

    # act
    rc = release.check("v1.0.0")

    # assert
    out = _out(capsys)
    assert rc == 1
    assert "v0.9.0" in out and "git describe" in out


def test_the_tag_itself_and_a_non_version_tag_at_head_are_no_obstacle(lab, no_ref):
    # arrange: a re-run, with an input tag of another scheme on the same commit
    _git(lab.work, "tag", "v1.0.0")
    _git(lab.work, "tag", "iol-17.18.02")
    _git(lab.work, "push", "-q", "origin", "refs/tags/v1.0.0")

    # act / assert
    assert release.check("v1.0.0") == 0


def test_a_tag_origin_carries_at_another_commit_is_taken(lab, no_ref, capsys):
    # arrange
    first = _sha(lab.work)
    _git(lab.work, "tag", "v1.0.0")
    _git(lab.work, "push", "-q", "origin", "refs/tags/v1.0.0")
    _commit(lab.work, "two")
    _git(lab.work, "push", "-q", "origin", "main")
    _git(lab.work, "tag", "-d", "v1.0.0")

    # act
    rc = release.check("v1.0.0")

    # assert
    out = _out(capsys)
    assert rc == 1
    assert "choose the next version" in out and first[:7] in out


def test_a_tag_origin_carries_at_this_commit_is_an_unfinished_release(lab, no_ref, capsys):
    # arrange
    _git(lab.work, "tag", "v1.0.0")
    _git(lab.work, "push", "-q", "origin", "refs/tags/v1.0.0")

    # act
    rc = release.check("v1.0.0")

    # assert
    assert rc == 0
    assert "unfinished" in _out(capsys)


def test_origin_that_cannot_be_asked_about_the_tag_is_red(lab, no_ref, monkeypatch, capsys):
    # arrange: the fetch works, the ls-remote does not
    monkeypatch.setattr(gitops, "remote_tag_commit", lambda name: None)

    # act
    rc = release.check("v1.0.0")

    # assert
    assert rc == 1
    assert "could not be asked" in _out(capsys)


def test_a_new_version_passes(lab, no_ref):
    assert release.check("v1.0.0") == 0


def test_the_first_red_check_ends_the_run(lab, monkeypatch, capsys):
    # arrange: two reasons to refuse; only the first is reported
    monkeypatch.setenv("GITHUB_REF", "refs/heads/feature")

    # act
    rc = release.check("0.99.0")

    # assert
    out = _out(capsys)
    assert rc == 1
    assert "vX.Y.Z" in out and "start the release from" not in out


def test_a_refused_check_cuts_and_pushes_nothing(lab, no_ref):
    # arrange
    _git(lab.work, "tag", "v0.9.0")

    # act
    release.check("v1.0.0")

    # assert
    assert lab.local_tags() == ["v0.9.0"] and lab.remote_tags() == {}


def test_a_failed_tag_listing_is_not_read_as_no_other_tag(lab):
    """Final review of si#487: `git tag --points-at` failing must not answer "no tag there". Measured: a name
    git cannot parse exits 129 ("malformed object name"); an all-zero sha exits 0 and lists nothing."""
    # arrange
    gitops.configure(lab.work)

    # act / assert
    assert gitops.tags_at("nosuchref") is None
    assert gitops.tags_at(_sha(lab.work)) == []


def test_a_check_whose_tag_listing_fails_is_red(lab, no_ref, monkeypatch, capsys):
    # arrange
    monkeypatch.setattr(gitops, "tags_at", lambda commit: None)

    # act
    rc = release.check("v1.0.0")

    # assert
    assert rc == 1
    assert "could not list the tags" in _out(capsys)


# --- main's CI (si#789): a commit without a green `ci.yml` push run on the default branch is not released ---

def _verdict(monkeypatch, state, url="", conclusion=""):
    monkeypatch.setattr(release, "_ci_verdict", lambda sha, branch, origin="": github.CiVerdict(state, url, conclusion))


def test_check_refuses_a_commit_with_no_main_ci_run(lab, no_ref, monkeypatch, capsys):
    # arrange
    _verdict(monkeypatch, "none")

    # act
    rc = release.check("v1.2.0")

    # assert
    out = _out(capsys)
    assert rc == 1
    assert _sha(lab.work) in out and "no ci.yml run started by a push or a dispatch exists on main" in out


def test_check_refuses_a_red_main_run_naming_it(lab, no_ref, monkeypatch, capsys):
    # arrange
    _verdict(monkeypatch, "red", "https://github.com/o/r/actions/runs/7", "failure")

    # act
    rc = release.check("v1.2.0")

    # assert
    out = _out(capsys)
    assert rc == 1
    assert "https://github.com/o/r/actions/runs/7" in out and "failure" in out


_REPLACED = "release the commit main carries now"


def _cancelled_behind_the_tip(lab, monkeypatch, queue: str | None, *, behind: bool = True) -> str:
    """A cancelled CI run for HEAD, the product's `ci: main_queue:` as given (None: unwritten), and HEAD one commit
    behind origin/main's tip (or at it). Returns what the check printed."""
    _commit(lab.work, "two")
    _git(lab.work, "push", "-q", "origin", "main")
    if behind:
        _git(lab.work, "checkout", "-q", "HEAD~1")
    (lab.work / "sample.yaml").write_text("product: sample\nwords: 2\n" + ("" if queue is None else f"ci:\n  main_queue: {queue}\n"),
                                          encoding="utf-8")
    _verdict(monkeypatch, "red", "https://github.com/o/r/actions/runs/8", "cancelled")
    return "rc=%d" % release.check("v1.2.0")


def test_check_points_a_run_replaced_under_main_queue_single_at_the_tip_not_a_rerun(lab, no_ref, monkeypatch, capsys):
    """si#1075 review: under `ci: main_queue: single` a newer push replaces a waiting run, which ends cancelled; a
    re-run of it joins the default branch's group and may replace the tip's waiting run, so the way out is the
    tip, not a re-run."""
    # act
    rc = _cancelled_behind_the_tip(lab, monkeypatch, "single")

    # assert
    out = _out(capsys)
    assert rc == "rc=1"
    assert "https://github.com/o/r/actions/runs/8" in out
    assert "main_queue: single" in out and _REPLACED in out and "may replace the head's waiting run" in out


@pytest.mark.parametrize("queue", [None, "each", "max"], ids=["unwritten", "each", "max"])
def test_check_calls_a_cancelled_run_red_where_nothing_replaces_one(lab, no_ref, monkeypatch, capsys, queue):
    """si#1075 review: under `each` or `max` no push replaces a waiting run, so a cancel is somebody's (or GitHub's
    overflow past 100 pending runs): the red-run advice, and no word of `main_queue: single`."""
    rc = _cancelled_behind_the_tip(lab, monkeypatch, queue)

    out = _out(capsys)
    assert rc == "rc=1"
    assert "ended in cancelled" in out and "re-run it until it is green" in out
    assert "main_queue" not in out and _REPLACED not in out


def test_check_calls_a_cancelled_run_at_the_tip_red_under_main_queue_single(lab, no_ref, monkeypatch, capsys):
    """si#1075 review: the tip's run is the one `single` keeps, so a cancelled one was not replaced: the red-run
    advice, not a steer to the commit being refused."""
    rc = _cancelled_behind_the_tip(lab, monkeypatch, "single", behind=False)

    out = _out(capsys)
    assert rc == "rc=1"
    assert "ended in cancelled" in out and _REPLACED not in out


def test_check_refuses_a_main_run_still_running(lab, no_ref, monkeypatch, capsys):
    # arrange
    _verdict(monkeypatch, "running", "https://github.com/o/r/actions/runs/8")

    # act
    rc = release.check("v1.2.0")

    # assert
    out = _out(capsys)
    assert rc == 1
    assert "not finished" in out and "https://github.com/o/r/actions/runs/8" in out


def test_check_refuses_when_it_cannot_look(lab, no_ref, monkeypatch, capsys):
    # arrange
    def cannot(sha, branch, origin=""):
        raise github.Unanswered("no token")
    monkeypatch.setattr(release, "_ci_verdict", cannot)

    # act
    rc = release.check("v1.2.0")

    # assert
    out = _out(capsys)
    assert rc == 1
    assert "could not look" in out and "no token" in out
    assert "no " + "ci.yml" not in out


def test_check_passes_on_green(lab, no_ref, monkeypatch):
    # arrange
    _verdict(monkeypatch, "green", "https://github.com/o/r/actions/runs/9", "success")

    # act / assert
    assert release.check("v1.2.0") == 0


def test_check_asks_for_the_head_commit_on_the_default_branch(lab, no_ref, monkeypatch):
    # arrange
    asked = []
    monkeypatch.setattr(release, "_ci_verdict",
                        lambda sha, branch, origin="": asked.append((sha, branch)) or github.CiVerdict("green", "", "success"))

    # act
    release.check("v1.2.0")

    # assert
    assert asked == [(_sha(lab.work), "main")]


@pytest.mark.parametrize("head_state, tip_state, rc", [("green", "none", 0), ("none", "green", 1)],
                         ids=["head-green-tip-unrun", "head-unrun-tip-green"])
def test_check_asks_the_ci_verdict_for_head_not_for_the_default_branchs_tip(lab, no_ref, monkeypatch, capsys,
                                                                           head_state, tip_state, rc):
    """si#1136: the release job checks out the commit it releases before `check` runs, so HEAD can sit behind
    origin/main's tip when main moved meanwhile; the verdict is HEAD's. The test above cannot tell HEAD from the
    tip, because in `lab` they are one commit. Here they differ and each answers its own verdict: the tip's green
    must not release an unrun HEAD, and an unrun tip must not refuse a green HEAD."""
    # arrange
    _commit(lab.work, "two")
    _git(lab.work, "push", "-q", "origin", "main")
    tip = _sha(lab.work)
    _git(lab.work, "checkout", "-q", "HEAD~1")
    head = _sha(lab.work)
    states = {head: head_state, tip: tip_state}
    asked = []
    monkeypatch.setattr(release, "_ci_verdict",
                        lambda sha, branch, origin="": asked.append((sha, branch))
                        or github.CiVerdict(states[sha], "https://github.com/o/r/actions/runs/9", "success"))

    # act
    got = release.check("v1.2.0")

    # assert
    assert head != tip
    assert asked == [(head, "main")]
    assert got == rc, _out(capsys)


def _run(status, conclusion, n):
    return SimpleNamespace(status=status, conclusion=conclusion, html_url=f"https://github.com/o/r/actions/runs/{n}")


def _repo_with(runs, seen=None, by_event=None, files=None):
    """A repository whose workflow answers `runs` for every query, or `by_event[event]` where given. `seen` collects
    each query's keywords and `files` each workflow file asked for."""
    def get_runs(**kw):
        if seen is not None:
            seen.append(kw)
        return list(by_event.get(kw.get("event"), [])) if by_event is not None else runs

    def get_workflow(name):
        if files is not None:
            files.append(name)
        return SimpleNamespace(get_runs=get_runs)
    return SimpleNamespace(get_workflow=get_workflow)


def test_main_ci_verdict_newest_attempt_decides(monkeypatch):
    # arrange: the API lists a run once, with the conclusion of its newest attempt
    monkeypatch.setattr(github, "repository", lambda origin="": _repo_with(
        [], by_event={"push": [_run("completed", "failure", 1), _run("completed", "success", 2)]}))

    # act
    verdict = github.main_ci_verdict("abc", "main")

    # assert
    assert verdict.state == "green" and verdict.url.endswith("/2") and verdict.conclusion == "success"


def test_main_ci_verdict_asks_ci_yml_for_this_commit_by_push_and_by_dispatch_and_nothing_else(monkeypatch):
    """si#899 (Marco, 2026-12-12): the runs of ci.yml on the branch whose head is the commit, started by a push or by
    a dispatch (the auto-merge path, si#874) - those two events, that one file, that one commit, and nothing else."""
    # arrange
    seen, files = [], []
    monkeypatch.setattr(github, "repository", lambda origin="": _repo_with([], seen, files=files))

    # act
    github.main_ci_verdict("abc", "main")

    # assert
    assert seen == [{"head_sha": "abc", "branch": "main", "event": "push"},
                    {"head_sha": "abc", "branch": "main", "event": "workflow_dispatch"}]
    assert set(files) == {"ci.yml"}


def test_main_ci_verdict_a_dispatch_only_commit_is_green(monkeypatch):
    """si#899: an auto-merged commit carries a dispatch run of ci.yml and no push run (netctl 8a98dade, 5ab5316a)."""
    # arrange
    monkeypatch.setattr(github, "repository", lambda origin="": _repo_with(
        [], by_event={"workflow_dispatch": [_run("completed", "success", 7)]}))

    # act
    verdict = github.main_ci_verdict("abc", "main")

    # assert
    assert verdict.state == "green" and verdict.url.endswith("/7")


def test_main_ci_verdict_a_green_run_of_another_commit_does_not_speak_for_this_one(monkeypatch):
    """si#899: widening the events keeps the per-commit question - GitHub is asked for runs whose head is this
    commit, so a green run of another sha, dispatched or pushed, is never among them."""
    # arrange: the stand-in answers like GitHub: only runs whose head_sha matches the query
    other = SimpleNamespace(status="completed", conclusion="success", html_url="https://x/runs/9", head_sha="other")

    def get_runs(**kw):
        return [run for run in [other] if run.head_sha == kw["head_sha"]]
    monkeypatch.setattr(github, "repository", lambda origin="": SimpleNamespace(
        get_workflow=lambda name: SimpleNamespace(get_runs=get_runs)))

    # act
    verdict = github.main_ci_verdict("abc", "main")

    # assert
    assert verdict.state == "none"


def test_main_ci_verdict_states(monkeypatch):
    def state(*runs):
        monkeypatch.setattr(github, "repository", lambda origin="": _repo_with(list(runs)))
        return github.main_ci_verdict("abc", "main")

    assert state(_run("in_progress", None, 1)).state == "running"
    assert state(_run("completed", "failure", 1), _run("in_progress", None, 2)).state == "running"
    red = state(_run("completed", "cancelled", 1))
    assert red.state == "red" and red.conclusion == "cancelled" and red.url.endswith("/1")
    assert state().state == "none"


def test_main_ci_verdict_a_failed_read_is_unanswered_not_none(monkeypatch):
    # arrange
    from github import GithubException
    def refused(name):
        raise GithubException(500, {"message": "boom"}, {})
    monkeypatch.setattr(github, "repository", lambda origin="": SimpleNamespace(get_workflow=refused))

    # act / assert
    with pytest.raises(github.Unanswered):
        github.main_ci_verdict("abc", "main")


def test_check_asks_github_for_ci_yml_alone_by_push_and_dispatch_for_this_commit(lab, no_ref, monkeypatch):
    """si#899: the release's gate is the file ci.yml, whoever writes it (derived, or the product's own declared as
    an `exception:`), its runs on the default branch for this commit started by a push or a dispatch. Driven through
    `release.check` and the real adapter, so a second workflow asked (a gate's lab.yml), another event or a dropped
    event filter turns this red."""
    # arrange
    seen, files = [], []
    monkeypatch.setattr(release, "_ci_verdict", github.main_ci_verdict)
    monkeypatch.setattr(github, "repository", lambda origin="": _repo_with(
        [], seen, by_event={"workflow_dispatch": [_run("completed", "success", 3)]}, files=files))

    # act
    rc = release.check("v1.2.0")

    # assert
    assert rc == 0
    assert set(files) == {"ci.yml"}
    assert seen == [{"head_sha": _sha(lab.work), "branch": "main", "event": event}
                    for event in ("push", "workflow_dispatch")]
