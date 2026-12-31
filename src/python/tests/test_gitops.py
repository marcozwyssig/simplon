"""Unit tests for gitops.prune_verdict - the squash-aware keep/delete decision behind prune-branches.
No git, no subprocess; AAA throughout. Moved here from netctl - the git wrappers are platform's now."""
import ast
from collections import Counter
from pathlib import Path

from conftest import ROOT
from simplon.tasks import gitops


def test_main_or_current_branch_is_skipped():
    # arrange / act / assert: main and the current branch are never touched
    assert gitops.prune_verdict(is_main_or_current=True, in_worktree=False,
                             is_ancestor=True, in_merged_prs=True) == ("skip", "")


def test_worktree_branch_is_kept_even_if_merged():
    # arrange: a branch checked out in a worktree but also an ancestor of main
    # act
    action, reason = gitops.prune_verdict(is_main_or_current=False, in_worktree=True,
                                       is_ancestor=True, in_merged_prs=True)

    # assert: worktree wins over the merged signals (git would refuse to delete it anyway)
    assert action == "keep"
    assert reason == "worktree"


def test_ancestor_of_main_is_deleted():
    # arrange / act: a normally-merged (ancestor) branch
    action, reason = gitops.prune_verdict(is_main_or_current=False, in_worktree=False,
                                       is_ancestor=True, in_merged_prs=False)

    # assert
    assert action == "delete"
    assert reason == "ancestor"


def test_squash_merged_branch_is_deleted_via_pr_name():
    # arrange: NOT an ancestor (squash merge rewrites history) but its PR is merged
    action, reason = gitops.prune_verdict(is_main_or_current=False, in_worktree=False,
                                       is_ancestor=False, in_merged_prs=True)

    # assert: the gh PR-name signal catches the squash case
    assert action == "delete"
    assert reason == "pr-merged"


def test_unmerged_branch_is_kept():
    # arrange / act: real work in progress
    action, reason = gitops.prune_verdict(is_main_or_current=False, in_worktree=False,
                                       is_ancestor=False, in_merged_prs=False)

    # assert: kept, never silently lost
    assert action == "keep"
    assert reason == "unmerged"


def test_ancestor_takes_precedence_over_pr_merged():
    # arrange: both signals true -> the ancestor reason wins (it is checked first)
    action, reason = gitops.prune_verdict(is_main_or_current=False, in_worktree=False,
                                       is_ancestor=True, in_merged_prs=True)

    # assert
    assert action == "delete"
    assert reason == "ancestor"


# --- #1136: the opt-in that also clears what cannot be PROVEN merged --------------------------------

def test_the_unmerged_bucket_is_deleted_only_when_explicitly_asked_for():
    # arrange / act: the same branch, both ways round
    kept = gitops.prune_verdict(is_main_or_current=False, in_worktree=False,
                             is_ancestor=False, in_merged_prs=False)
    pruned = gitops.prune_verdict(is_main_or_current=False, in_worktree=False,
                               is_ancestor=False, in_merged_prs=False, prune_unmerged=True)

    # assert: the default is unchanged - this flag may never become the quiet default
    assert kept == ("keep", "unmerged")
    assert pruned == ("delete", "unmerged")


def test_main_and_the_current_branch_are_protected_even_with_the_flag():
    # arrange / act: the flag is about the LAST bucket, not about weakening the guards above it
    action, reason = gitops.prune_verdict(is_main_or_current=True, in_worktree=False,
                                       is_ancestor=False, in_merged_prs=False, prune_unmerged=True)

    # assert
    assert action == "skip"
    assert reason == ""


def test_a_worktree_branch_is_protected_even_with_the_flag():
    # arrange / act: git refuses to delete it anyway, so turning this into a delete would only produce a
    # failure the caller has to interpret
    action, reason = gitops.prune_verdict(is_main_or_current=False, in_worktree=True,
                                       is_ancestor=False, in_merged_prs=False, prune_unmerged=True)

    # assert
    assert action == "keep"
    assert reason == "worktree"


def test_a_provably_merged_branch_keeps_its_own_reason_under_the_flag():
    # arrange / act: the flag must not relabel branches the command could already explain, because the
    # reason is what tells the operator which deletions were risk-free
    ancestor = gitops.prune_verdict(is_main_or_current=False, in_worktree=False,
                                 is_ancestor=True, in_merged_prs=False, prune_unmerged=True)
    pr = gitops.prune_verdict(is_main_or_current=False, in_worktree=False,
                           is_ancestor=False, in_merged_prs=True, prune_unmerged=True)

    # assert
    assert ancestor == ("delete", "ancestor")
    assert pr == ("delete", "pr-merged")


# --- init_submodules (netctl#1280, si#1387): git submodule update --init, no real subprocess ----------------------

class _FakeResult:
    def __init__(self, ok, out=""):
        self.ok = ok
        self.err = ""
        self.out = out


def _git_with(monkeypatch, *, listed, ok=True):
    """git replaced: `submodule status` prints `listed`, and `update` answers `ok`. Returns the calls."""
    calls = []

    def run(args, **kw):
        calls.append(args[3:])
        return _FakeResult(True, listed) if args[-1] == "status" else _FakeResult(ok)
    monkeypatch.setattr(gitops, "run", run)
    monkeypatch.setattr(gitops.shutil, "which", lambda tool: "/usr/bin/git")
    return calls


def test_init_submodules_initialises_whatever_gitmodules_lists(monkeypatch, tmp_path):
    # arrange
    gitops.configure(tmp_path)
    (tmp_path / ".gitmodules").write_text("", encoding="utf-8")
    calls = _git_with(monkeypatch, listed="-0123 lib/platform\n")

    # act
    rc = gitops.init_submodules()

    # assert: no path, because which submodules there are is the product's own (si#1387)
    assert rc == 0
    assert calls == [["submodule", "status"], ["submodule", "update", "--init"]]


def test_init_submodules_with_an_empty_gitmodules_is_red(tmp_path, capsys):
    # arrange: the real git, which answers 0 to `submodule update --init` here
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    (tmp_path / ".gitmodules").write_text("# none yet\n", encoding="utf-8")
    gitops.configure(tmp_path)

    # act / assert
    assert gitops.init_submodules() == 1
    assert "no submodule" in "".join(capsys.readouterr())


def test_init_submodules_without_gitmodules_is_red_and_says_why(monkeypatch, tmp_path, capsys):
    # arrange: git itself answers 0 here, which reads as "initialised" (si#1387)
    gitops.configure(tmp_path)
    monkeypatch.setattr(gitops, "run", lambda args, **kw: _FakeResult(True))
    monkeypatch.setattr(gitops.shutil, "which", lambda tool: "/usr/bin/git")

    # act
    rc = gitops.init_submodules()

    # assert
    assert rc == 1
    said = capsys.readouterr()
    assert "no .gitmodules" in said.out + said.err


def test_init_submodules_returns_1_when_git_fails(monkeypatch, tmp_path):
    # arrange
    gitops.configure(tmp_path)
    (tmp_path / ".gitmodules").write_text("", encoding="utf-8")
    _git_with(monkeypatch, listed="-0123 lib/platform\n", ok=False)

    # act
    rc = gitops.init_submodules()

    # assert
    assert rc == 1


# --- the gh token's scopes --------------------------------------------------------------------------

def test_a_gh_that_gave_no_answer_is_not_a_token_without_scopes(monkeypatch, capsys):
    # arrange (si#740): `()` means "the token carries no scopes" and sends `vcs auth-scopes` into the
    # interactive device flow; a timed-out `gh auth status` could not say anything about the token
    monkeypatch.setattr(gitops.shutil, "which", lambda tool: "/usr/bin/gh")
    monkeypatch.setattr(gitops, "run", lambda argv, **kw: gitops.Result(
        -9, "", "`gh auth status` gave no answer within 60 s and was stopped\n", timed_out=True))

    # act / assert
    with pytest.raises(SystemExit):
        gitops.gh_scopes()
    assert "gave no answer within 60 s" in capsys.readouterr().err

def test_the_reported_scopes_are_read_off_the_status_line():
    status = ("github.com\n"
              "  - Active account: true\n"
              "  - Token: gho_************\n"
              "  - Token scopes: 'gist', 'read:org', 'repo', 'workflow'\n")

    scopes = gitops.parse_scopes(status)

    assert scopes == ("gist", "read:org", "repo", "workflow")


def test_a_status_without_a_scope_line_reports_no_scopes():
    # `gh auth status` prints this shape when nobody is logged in - an empty tuple, never a crash.
    scopes = gitops.parse_scopes("You are not logged into any GitHub hosts.\n")

    assert scopes == ()


def test_the_refresh_asks_for_exactly_the_scopes_it_was_given(monkeypatch):
    argv_seen = []
    monkeypatch.setattr(gitops.shutil, "which", lambda tool: "/usr/bin/gh")
    monkeypatch.setattr(gitops, "run", lambda argv, **kw: argv_seen.append(argv) or _FakeResult(True))

    gitops.refresh_scopes(("read:packages", "write:packages"))

    assert argv_seen == [["gh", "auth", "refresh", "-h", "github.com",
                          "-s", "read:packages,write:packages"]]


# --- prune_branches against real repositories: the origin-only case (si#555) -------------------------
#
# A merged branch deleted locally after its merge stays on origin, and `--remote` used to reach origin
# only as a side effect of deleting the LOCAL branch. These run real git against a bare origin in
# tmp_path; gh is replaced by `_pr_heads`, the one seam the PR lists come through.

import subprocess

import pytest


def _sh(cwd, *args):
    subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True, text=True)


def _origin_heads(origin):
    out = subprocess.run(["git", "-C", str(origin), "for-each-ref", "--format=%(refname:short)",
                          "refs/heads/"], check=True, capture_output=True, text=True).stdout
    return set(out.split())


@pytest.fixture
def _repos(tmp_path, monkeypatch):
    """A bare origin with main, `done` (merged into main, deleted locally) and `wip` (pushed, unmerged,
    deleted locally). Returns (clone, origin)."""
    origin, clone = tmp_path / "origin.git", tmp_path / "clone"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(origin)], check=True)
    subprocess.run(["git", "clone", "-q", str(origin), str(clone)], check=True, capture_output=True)
    for k, v in {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
                 "GIT_COMMITTER_EMAIL": "t@t"}.items():
        monkeypatch.setenv(k, v)
    _sh(clone, "commit", "-q", "--allow-empty", "-m", "root")
    _sh(clone, "push", "-q", "origin", "main")
    _sh(clone, "remote", "set-head", "origin", "main")
    _sh(clone, "switch", "-q", "-c", "done")
    _sh(clone, "commit", "-q", "--allow-empty", "-m", "done")
    _sh(clone, "push", "-q", "origin", "done")
    _sh(clone, "switch", "-q", "main")
    _sh(clone, "merge", "-q", "--ff-only", "done")
    _sh(clone, "push", "-q", "origin", "main")
    _sh(clone, "switch", "-q", "-c", "wip")
    _sh(clone, "commit", "-q", "--allow-empty", "-m", "wip")
    _sh(clone, "push", "-q", "origin", "wip")
    _sh(clone, "switch", "-q", "main")
    _sh(clone, "branch", "-q", "-D", "done", "wip")
    monkeypatch.setattr(gitops, "ROOT", clone)
    monkeypatch.setattr(gitops, "_pr_heads", lambda state: set(), raising=False)
    return clone, origin


def test_remote_deletes_a_merged_branch_that_exists_only_on_origin(_repos):
    clone, origin = _repos

    assert gitops.prune_branches(remote=True) == 0

    assert _origin_heads(origin) == {"main", "wip"}


def test_an_origin_that_could_not_be_asked_about_a_branch_is_said_not_read_as_absent(_repos, monkeypatch,
                                                                                    capsys):
    # arrange (si#740): `done` is local and merged, so --remote deletes it locally and then asks origin
    # whether it is there. A timed-out `ls-remote` is "could not ask", not "origin has no such branch".
    clone, origin = _repos
    _sh(clone, "branch", "done", "origin/done")
    real = gitops.git

    def silent_ls_remote(root, *args, **kw):
        if args[0] == "ls-remote":
            return gitops.Result(-9, "", "`git ls-remote origin` gave no answer within 300 s and was stopped\n",
                                 timed_out=True)
        return real(root, *args, **kw)
    monkeypatch.setattr(gitops, "git", silent_ls_remote)

    # act
    gitops.prune_branches(remote=True)

    # assert: the local copy went, origin's stays, and the run says why
    out = capsys.readouterr()
    assert "could not ask origin whether done is there" in out.out + out.err
    assert "gave no answer within 300 s" in out.out + out.err
    assert "done" in _origin_heads(origin)


def test_a_dry_run_names_the_origin_branch_and_deletes_nothing(_repos, capsys):
    clone, origin = _repos

    gitops.prune_branches(dry=True, remote=True)

    assert "would delete origin/done" in capsys.readouterr().out
    assert _origin_heads(origin) == {"main", "done", "wip"}


def test_unmerged_never_reaches_a_branch_that_exists_only_on_origin(_repos):
    clone, origin = _repos

    gitops.prune_branches(remote=True, unmerged=True)

    assert "wip" in _origin_heads(origin)


def test_a_merged_origin_branch_that_heads_an_open_pr_is_kept(_repos, monkeypatch):
    clone, origin = _repos
    monkeypatch.setattr(gitops, "_pr_heads", lambda state: {"done"} if state == "open" else set())

    gitops.prune_branches(remote=True)

    assert "done" in _origin_heads(origin)


def test_without_the_open_pr_list_no_origin_only_branch_is_deleted(_repos, monkeypatch, capsys):
    # A failed `gh pr list --state open` is not "no open PR": it must not license a deletion.
    clone, origin = _repos
    monkeypatch.setattr(gitops, "_pr_heads", lambda state: None if state == "open" else set())

    gitops.prune_branches(remote=True)

    assert "done" in _origin_heads(origin)
    assert "open pull requests" in capsys.readouterr().out


# --- one git wrapper (#670 item 13) ----------------------------------------------------------------------

def test_git_runs_in_the_root_it_is_given_not_the_configured_one(tmp_path, monkeypatch):
    # arrange: ROOT points somewhere else entirely
    subprocess.run(["git", "init", "-q", str(tmp_path / "repo")], check=True)
    monkeypatch.setattr(gitops, "ROOT", tmp_path / "elsewhere")

    # act
    res = gitops.git(tmp_path / "repo", "rev-parse", "--show-toplevel")

    # assert
    assert res.ok and Path(res.out.strip()).resolve() == (tmp_path / "repo").resolve()


#: The git calls beside the wrapper, by module, with how many there are and why. `adapters.modelstart` asks for the
#: commit of a manifest from another job (si#1458): the manifest is read before a command exists, and an adapter may not
#: import `tasks.gitops` (si#390).
BELOW_THE_WRAPPER = {"adapters/modelstart.py": 1}


def test_no_module_runs_git_but_the_one_wrapper():
    """Before #670 item 13 there were three git wrappers and ad-hoc `run(["git", "-C", ...])` calls in
    three more modules. A git call that does not go through `gitops.git` is a second copy of it."""
    # act
    found = []
    src = ROOT / "src" / "python" / "simplon"
    for path in sorted(src.rglob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not (isinstance(node, ast.Call) and node.args and isinstance(node.args[0], ast.List)):
                continue
            name = getattr(node.func, "id", None) or getattr(node.func, "attr", None)
            first = node.args[0].elts[:1]
            if name == "run" and first and isinstance(first[0], ast.Constant) and first[0].value == "git":
                found.append(path.relative_to(src).as_posix())

    # assert: the wrapper builds its argv in a variable, so nothing literal is left anywhere else
    assert Counter(found) == BELOW_THE_WRAPPER
