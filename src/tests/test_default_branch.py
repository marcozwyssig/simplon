"""si#1020: `support:default-branch`, renaming a product's default branch to `main`.

THE GIT HALF RUNS AGAINST REAL REPOSITORIES: a bare repository under `tmp_path` is origin, and the
product is a clone of it. THE GITHUB HALF RUNS AGAINST `githubstandin`, real HTTP on 127.0.0.1 with
PyGithub really speaking it, whose rename route answers as GitHub's REST documentation describes
(docs.github.com/en/rest/branches/branches#rename-a-branch, read 2026-12-08) and renames the bare
repository the way GitHub would rename its own. That is the limit: no real GitHub repository is renamed
here, so what GitHub answers beyond its documentation (the exact 403 and 422 bodies, how long the
background rename takes) is not measured.

The repositories are isolated from the developer's git configuration the way `test_vcs_clean` does it.
"""
from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

import githubstandin
from simplon.manifest import context
from simplon.manifest.context import ProductContext
from simplon.tasks import defaultbranch, gitops


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True,
                          check=True).stdout.strip()


@pytest.fixture
def isolated_git(tmp_path, monkeypatch) -> Path:
    empty = tmp_path / "gitconfig"
    empty.write_text("", encoding="utf-8")
    for name, value in (("GIT_CONFIG_GLOBAL", str(empty)), ("GIT_CONFIG_SYSTEM", str(empty)),
                        ("GIT_CEILING_DIRECTORIES", str(tmp_path)),
                        ("GIT_AUTHOR_NAME", "Test"), ("GIT_AUTHOR_EMAIL", "test@example.invalid"),
                        ("GIT_COMMITTER_NAME", "Test"), ("GIT_COMMITTER_EMAIL", "test@example.invalid")):
        monkeypatch.setenv(name, value)
    return tmp_path


@pytest.fixture
def origin(isolated_git) -> Path:
    """A bare origin on `master` with one commit whose README names the branch."""
    bare = isolated_git / "origin.git"
    seed = isolated_git / "seed"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "master", str(bare)], check=True)
    subprocess.run(["git", "clone", "-q", str(bare), str(seed)], check=True, capture_output=True)
    (seed / "README.md").write_text("![ci](https://x/badge.svg?branch=master)\nthe master key\n", encoding="utf-8")
    _git(seed, "add", "-A")
    _git(seed, "commit", "-qm", "init")
    _git(seed, "push", "-q", "origin", "master")
    return bare


@pytest.fixture
def clone(origin, isolated_git, monkeypatch) -> Path:
    work = isolated_git / "work"
    subprocess.run(["git", "clone", "-q", str(origin), str(work)], check=True)
    monkeypatch.setattr(context, "_current", ProductContext("sample", work, work / "sample.yaml"))
    gitops.configure(work)
    return work


@pytest.fixture
def api(monkeypatch, origin):
    shared = githubstandin.state(
        repo={"full_name": githubstandin.REPO, "default_branch": "master",
              "permissions": {"admin": True, "maintain": True, "push": True, "triage": True, "pull": True}},
        branches={"master"}, bare=origin)
    base, stop = githubstandin.serve(shared)
    monkeypatch.setenv("GITHUB_TOKEN", "fake-token-1020")
    monkeypatch.setenv("GITHUB_API_URL", base)
    monkeypatch.setenv("GITHUB_REPOSITORY", githubstandin.REPO)
    try:
        yield shared
    finally:
        stop()


def _said(capsys) -> str:
    out = capsys.readouterr()
    return out.out + out.err


def _renames(api) -> list:
    return [r for r in api["requests"] if r[0] == "POST" and r[1].endswith("/rename")]


def _rename_origin_elsewhere(origin: Path, old: str = "master") -> None:
    """What a rename from another clone leaves: origin on main, this clone untouched."""
    _git(origin, "branch", "-m", old, "main")
    _git(origin, "symbolic-ref", "HEAD", "refs/heads/main")


# --- the pure verdict -----------------------------------------------------------------------------------

@pytest.mark.parametrize(("remote_default", "target_on_remote", "expected"), [
    (None, None, defaultbranch.OUTCOME_COULD_NOT_READ),
    ("main", None, defaultbranch.OUTCOME_ALREADY),
    ("master", None, defaultbranch.OUTCOME_COULD_NOT_READ),
    ("master", True, defaultbranch.OUTCOME_MAIN_EXISTS),
    ("master", False, defaultbranch.OUTCOME_WOULD),
])
def test_remote_verdict_never_reads_an_unasked_origin_as_absent(remote_default, target_on_remote, expected):
    assert defaultbranch.remote_verdict(remote_default=remote_default,
                                        target_on_remote=target_on_remote) == expected


# --- the check ------------------------------------------------------------------------------------------

def test_the_check_names_what_would_change_and_changes_nothing(clone, origin, api, capsys):
    rc = defaultbranch.rename()

    said = _said(capsys)
    assert rc == 1
    assert "would-rename: origin's default branch is master" in said
    assert "would rename the local branch master to main" in said
    assert "would point origin/HEAD at origin/main" in said
    assert _git(origin, "symbolic-ref", "HEAD") == "refs/heads/master"
    assert _git(clone, "rev-parse", "--abbrev-ref", "HEAD") == "master"
    assert api["requests"] == []


def test_an_explicit_check_is_the_default_and_with_force_it_contradicts(clone, api, capsys):
    assert defaultbranch.rename(check=True) == 1
    capsys.readouterr()

    rc = defaultbranch.rename(check=True, force=True)

    assert rc == 1
    assert "--check and --force contradict" in _said(capsys)
    assert api["requests"] == []


def test_references_to_the_old_branch_are_reported_and_never_rewritten(clone, api, capsys):
    before = (clone / "README.md").read_text(encoding="utf-8")

    defaultbranch.rename(force=True)

    said = _said(capsys)
    assert "2 tracked line(s) name master" in said
    assert "README.md:1:" in said and "README.md:2:" in said
    assert (clone / "README.md").read_text(encoding="utf-8") == before


# --- the rename -----------------------------------------------------------------------------------------

def test_force_renames_on_github_and_fixes_the_clone(clone, origin, api, capsys):
    rc = defaultbranch.rename(force=True)

    said = _said(capsys)
    assert rc == 0, said
    assert "renamed: GitHub renamed master to main" in said
    assert [r[2] for r in _renames(api)] == [{"new_name": "main"}]
    assert _renames(api)[0][1] == f"/repos/{githubstandin.REPO}/branches/master/rename"
    assert _git(origin, "symbolic-ref", "HEAD") == "refs/heads/main"
    assert _git(clone, "rev-parse", "--abbrev-ref", "HEAD") == "main"
    assert _git(clone, "rev-parse", "--abbrev-ref", "main@{upstream}") == "origin/main"
    assert _git(clone, "symbolic-ref", "refs/remotes/origin/HEAD") == "refs/remotes/origin/main"
    assert _git(clone, "branch", "--list", "master") == ""


def test_a_second_run_is_nothing_to_do_and_asks_github_nothing(clone, api, capsys):
    assert defaultbranch.rename(force=True) == 0
    asked = len(api["requests"])
    capsys.readouterr()

    rc_force = defaultbranch.rename(force=True)
    said_force = _said(capsys)
    rc_check = defaultbranch.rename()
    said_check = _said(capsys)

    assert (rc_force, rc_check) == (0, 0)
    assert "already-renamed" in said_force and "nothing to do" in said_force
    assert "already-renamed" in said_check and "nothing to do" in said_check
    assert len(api["requests"]) == asked


def test_origin_renamed_elsewhere_fixes_only_the_clone(clone, origin, api, capsys):
    _rename_origin_elsewhere(origin)

    rc_check = defaultbranch.rename()
    said_check = _said(capsys)
    rc_force = defaultbranch.rename(force=True)
    said_force = _said(capsys)

    assert rc_check == 1
    assert "already-renamed" in said_check and "would rename the local branch master to main" in said_check
    assert rc_force == 0, said_force
    assert "rename the local branch master to main" in said_force
    assert _git(clone, "rev-parse", "--abbrev-ref", "main@{upstream}") == "origin/main"
    assert _renames(api) == []


def test_the_old_name_is_read_from_a_dangling_origin_head(clone, origin, api, capsys):
    # origin renamed elsewhere, then a plain `git fetch --prune` here: origin/master is gone and origin/HEAD
    # still names it. The old name has to come from that stale symref, not from the fallback by luck.
    _git(origin, "branch", "-m", "master", "trunk")
    _git(origin, "symbolic-ref", "HEAD", "refs/heads/trunk")
    _git(clone, "fetch", "-q", "--prune", "origin")
    _git(clone, "branch", "-m", "master", "trunk")
    _git(clone, "remote", "set-head", "origin", "trunk")
    _rename_origin_elsewhere(origin, "trunk")
    _git(clone, "fetch", "-q", "--prune", "origin")

    rc = defaultbranch.rename(force=True)

    said = _said(capsys)
    assert rc == 0, said
    assert "rename the local branch trunk to main" in said
    assert _git(clone, "rev-parse", "--abbrev-ref", "HEAD") == "main"
    assert _git(clone, "symbolic-ref", "refs/remotes/origin/HEAD") == "refs/remotes/origin/main"


def test_a_dirty_tree_is_renamed_with_its_changes_kept(clone, api, capsys):
    (clone / "README.md").write_text("changed\n", encoding="utf-8")

    rc = defaultbranch.rename(force=True)

    assert rc == 0, _said(capsys)
    assert _git(clone, "rev-parse", "--abbrev-ref", "HEAD") == "main"
    assert (clone / "README.md").read_text(encoding="utf-8") == "changed\n"


def test_a_rename_github_has_not_finished_leaves_the_clone_for_the_next_run(clone, origin, api, capsys):
    api["bare"] = None    # GitHub accepted the rename; origin does not show it yet (it renames in the background)

    rc = defaultbranch.rename(force=True)

    said = _said(capsys)
    assert rc == 1
    assert "renamed: GitHub renamed master to main" in said
    assert "origin does not show main yet" in said and "run the same command again" in said
    assert _git(clone, "rev-parse", "--abbrev-ref", "HEAD") == "master"


def test_a_search_that_failed_is_not_reported_as_no_references(clone, api, capsys):
    (clone / ".git" / "index").write_bytes(b"not an index")

    defaultbranch.rename()

    said = _said(capsys)
    assert "could not search the tracked files for master" in said
    assert "no tracked file names master" not in said


# --- the refusals ---------------------------------------------------------------------------------------

def test_a_token_without_admin_rights_is_not_authorised_and_nothing_is_renamed(clone, origin, api, capsys):
    api["repo"]["permissions"]["admin"] = False

    rc = defaultbranch.rename(force=True)

    assert rc == 1
    assert "not-authorised" in _said(capsys)
    assert _renames(api) == []
    assert _git(origin, "symbolic-ref", "HEAD") == "refs/heads/master"
    assert _git(clone, "rev-parse", "--abbrev-ref", "HEAD") == "master"


def test_githubs_own_403_is_not_authorised(clone, origin, api, capsys):
    api["fail"][("POST", f"/repos/{githubstandin.REPO}/branches/")] = 403

    rc = defaultbranch.rename(force=True)

    assert rc == 1
    assert "not-authorised: GitHub refused to rename master to main: HTTP 403" in _said(capsys)
    assert _git(origin, "symbolic-ref", "HEAD") == "refs/heads/master"


def test_main_beside_another_default_is_refused(clone, origin, api, capsys):
    _git(clone, "push", "-q", "origin", "master:main")

    rc = defaultbranch.rename(force=True)

    assert rc == 1
    assert "main-exists: origin's default is master and a branch main exists there" in _said(capsys)
    assert _renames(api) == []


def test_an_origin_that_does_not_answer_could_not_read(clone, api, capsys):
    _git(clone, "remote", "set-url", "origin", str(clone.parent / "nowhere.git"))

    rc = defaultbranch.rename(force=True)

    assert rc == 1
    assert "could-not-read: origin did not say which branch is its default" in _said(capsys)
    assert api["requests"] == []


def test_a_github_that_does_not_answer_could_not_read(clone, origin, api, capsys):
    api["repo"] = None

    rc = defaultbranch.rename(force=True)

    assert rc == 1
    said = _said(capsys)
    assert "could-not-read" in said and "answers 404 for the repository" in said
    assert _renames(api) == []
    assert _git(origin, "symbolic-ref", "HEAD") == "refs/heads/master"


def test_a_clone_with_both_branches_is_refused_without_a_change(clone, origin, api, capsys):
    _rename_origin_elsewhere(origin)
    _git(clone, "fetch", "-q", "origin")
    _git(clone, "branch", "main", "origin/main")

    rc = defaultbranch.rename(force=True)

    assert rc == 1
    assert "this clone has both master and main" in _said(capsys)
    assert _git(clone, "rev-parse", "--abbrev-ref", "HEAD") == "master"


@pytest.mark.parametrize(("status", "words"), [(404, "Branch not found"), (422, "Validation Failed")])
def test_any_other_github_refusal_reaches_the_operator_in_githubs_own_words(clone, origin, api, capsys,
                                                                            status, words):
    # 404: GitHub does not know the branch git named; 422: GitHub has main where ls-remote did not see it
    api["branches"] = set() if status == 404 else {"master", "main"}

    rc = defaultbranch.rename(force=True)

    said = _said(capsys)
    assert rc == 1
    assert f"refused: GitHub refused to rename master to main: HTTP {status}, {words}" in said
    assert "renamed: GitHub renamed" not in said and "nothing to do" not in said
    assert _git(origin, "symbolic-ref", "HEAD") == "refs/heads/master"
    assert _git(clone, "rev-parse", "--abbrev-ref", "HEAD") == "master"


def test_a_github_repository_that_is_not_origin_is_never_renamed(clone, origin, api, capsys):
    # origin names a github.com repository other than the one GITHUB_REPOSITORY names (the stand-in's);
    # `insteadOf` keeps every git call on the local bare repository, so nothing leaves the machine
    _git(clone, "config", f"url.{origin}.insteadOf", "https://github.com/someone/else.git")
    _git(clone, "remote", "set-url", "origin", "https://github.com/someone/else.git")

    rc = defaultbranch.rename(force=True)

    said = _said(capsys)
    assert rc == 1
    assert "someone/else" in said and githubstandin.REPO in said
    assert _renames(api) == []
    assert _git(origin, "symbolic-ref", "HEAD") == "refs/heads/master"
