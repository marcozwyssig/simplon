"""`test:stale-branch` (si#678): netctl's two history questions, asked of HEAD against origin's default branch.

Against REAL repositories - a `--bare` origin, the work tree that calls it `origin`, a second clone that moves
the default branch behind the work tree's back, and a submodule - because every state the task reads (a fork
point, a shallow clone, a fetch that fails, a submodule whose objects are missing) is git's, and a mocked
`run()` would only confirm what it was told.

Each outcome has its own verdict line, and each was seen red: STALE and COULD NOT TELL by turning the check
they rest on off, FRESH by the fixture alone.
"""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from simplon.manifest import context
from simplon.manifest.context import ProductContext
from simplon.tasks import stalebranch


def _git(repo: Path, *args: str) -> str:
    result = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True)
    assert result.returncode == 0, f"git {' '.join(args)}: {result.stderr}"
    return result.stdout.strip()


def _write(repo: Path, name: str, text: str) -> None:
    (repo / name).parent.mkdir(parents=True, exist_ok=True)
    (repo / name).write_text(text, encoding="utf-8")


def _commit(repo: Path, message: str) -> str:
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", message)
    return _git(repo, "rev-parse", "HEAD")


class Lab:
    """`origin` (bare), `work` (the checkout the task runs in) and `other` (a second clone that lands work
    on the default branch after `work` forked)."""

    def __init__(self, root: Path, branch: str):
        self.root, self.branch = root, branch
        self.origin, self.work, self.other = root / "origin.git", root / "work", root / "other"

    def clone(self, dest: Path, *extra: str) -> None:
        subprocess.run(["git", "clone", "-q", *extra, f"file://{self.origin}", str(dest)], check=True)

    def land_on_default(self, change) -> str:
        """Apply `change(other)` in the second clone, commit it and push it to the default branch."""
        _git(self.other, "pull", "-q", "origin", self.branch)
        change(self.other)
        sha = _commit(self.other, "lands on the default branch")
        _git(self.other, "push", "-q", "origin", f"HEAD:{self.branch}")
        return sha


def _isolate(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """GIT_CONFIG_GLOBAL/SYSTEM point at one file of our own, so the developer's configuration (signing,
    `diff.renames`, a default branch name) cannot change what is measured. `protocol.file.allow` lets a
    submodule be added from a local path, which git refuses by default since 2.38.1."""
    config = tmp_path / "gitconfig"
    config.write_text('[protocol "file"]\n\tallow = always\n', encoding="utf-8")
    for name, value in (("GIT_CONFIG_GLOBAL", str(config)), ("GIT_CONFIG_SYSTEM", str(config)),
                        ("GIT_AUTHOR_NAME", "Test"), ("GIT_AUTHOR_EMAIL", "test@example.invalid"),
                        ("GIT_COMMITTER_NAME", "Test"), ("GIT_COMMITTER_EMAIL", "test@example.invalid")):
        monkeypatch.setenv(name, value)


def _make_lab(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, branch: str = "main") -> Lab:
    _isolate(tmp_path, monkeypatch)
    lab = Lab(tmp_path, branch)
    seed = tmp_path / "seed"
    subprocess.run(["git", "init", "--bare", "-q", "-b", branch, str(lab.origin)], check=True)
    subprocess.run(["git", "init", "-q", "-b", branch, str(seed)], check=True)
    _write(seed, "kept.txt", "kept\n")
    _write(seed, "doomed.txt", "one\n")
    _commit(seed, "seed")
    _git(seed, "push", "-q", f"file://{lab.origin}", branch)
    lab.clone(lab.work)
    lab.clone(lab.other)
    _git(lab.work, "checkout", "-qb", "feature")
    monkeypatch.setattr(context, "_current", ProductContext("sample", lab.work, lab.work / "sample.yaml"))
    return lab


@pytest.fixture
def lab(tmp_path, monkeypatch) -> Lab:
    return _make_lab(tmp_path, monkeypatch)


def _said(capsys) -> str:
    captured = capsys.readouterr()
    return captured.out + captured.err


# --- FRESH ---------------------------------------------------------------------------------------------

def test_a_branch_with_its_own_work_and_nothing_removed_is_fresh(lab, capsys):
    # arrange
    _write(lab.work, "new.txt", "new\n")
    _commit(lab.work, "feature work")
    lab.land_on_default(lambda repo: _write(repo, "theirs.txt", "theirs\n"))

    # act
    rc = stalebranch.check()

    # assert
    said = _said(capsys)
    assert rc == 0
    assert "FRESH" in said and "origin/main" in said


def test_deleting_a_file_the_default_branch_last_changed_before_the_fork_is_fresh(lab, capsys):
    """The ordinary intentional deletion: the work it removes is work the branch has seen."""
    # arrange
    (lab.work / "doomed.txt").unlink()
    _commit(lab.work, "remove doomed")
    lab.land_on_default(lambda repo: _write(repo, "theirs.txt", "theirs\n"))

    # act
    rc = stalebranch.check()

    # assert
    assert rc == 0
    assert "FRESH" in _said(capsys)


def test_a_file_created_and_deleted_inside_the_branch_is_nobody_elses_work(lab, capsys):
    # arrange
    _write(lab.work, "scratch.txt", "scratch\n")
    _commit(lab.work, "add scratch")
    (lab.work / "scratch.txt").unlink()
    _commit(lab.work, "drop scratch")

    # act
    rc = stalebranch.check()

    # assert
    assert rc == 0
    assert "FRESH" in _said(capsys)


def test_the_default_branch_is_asked_of_origin_not_assumed_to_be_main(tmp_path, monkeypatch, capsys):
    # arrange
    lab = _make_lab(tmp_path, monkeypatch, branch="trunk")
    theirs = lab.land_on_default(lambda repo: _write(repo, "doomed.txt", "two\n"))
    (lab.work / "doomed.txt").unlink()
    _commit(lab.work, "remove doomed")

    # act
    rc = stalebranch.check()

    # assert
    said = _said(capsys)
    assert rc == 1
    assert "origin/trunk" in said and theirs[:12] in said


# --- STALE: a deletion of work the branch never saw -------------------------------------------------------

def test_deleting_a_file_the_default_branch_changed_after_the_fork_is_stale(lab, capsys):
    # arrange: the second clone changes doomed.txt on main AFTER work forked; work never fetched it
    theirs = lab.land_on_default(lambda repo: _write(repo, "doomed.txt", "two\n"))
    (lab.work / "doomed.txt").unlink()
    _commit(lab.work, "remove doomed")

    # act
    rc = stalebranch.check()

    # assert
    said = _said(capsys)
    assert rc == 1
    assert "STALE" in said
    assert "doomed.txt" in said and theirs[:12] in said
    assert "kept.txt" not in said


def test_every_offending_deletion_is_named_not_only_the_first(lab, capsys):
    # arrange
    def change(repo: Path) -> None:
        _write(repo, "doomed.txt", "two\n")
        _write(repo, "kept.txt", "changed\n")
    lab.land_on_default(change)
    (lab.work / "doomed.txt").unlink()
    (lab.work / "kept.txt").unlink()
    _commit(lab.work, "remove both")

    # act
    rc = stalebranch.check()

    # assert
    said = _said(capsys)
    assert rc == 1
    assert "doomed.txt" in said and "kept.txt" in said


# --- STALE: a submodule pointer moved backwards -----------------------------------------------------------

@pytest.fixture
def sub_lab(lab) -> tuple[Lab, Path, list[str]]:
    """`lab` with a submodule `lib/sub` whose repository carries three commits; the default branch points
    at the second, and the work tree's branch is up to date with it."""
    sub = lab.root / "sub"
    subprocess.run(["git", "init", "-q", "-b", "main", str(sub)], check=True)
    commits = []
    for n in range(3):
        _write(sub, "s.txt", f"{n}\n")
        commits.append(_commit(sub, f"sub {n}"))

    def add(repo: Path) -> None:
        _git(repo, "submodule", "add", "-q", f"file://{sub}", "lib/sub")
        _git(repo / "lib" / "sub", "checkout", "-q", commits[1])
    lab.land_on_default(add)
    _git(lab.work, "pull", "-q", "--no-rebase", "origin", "main")
    _git(lab.work, "submodule", "update", "-q", "--init")
    return lab, lab.work / "lib" / "sub", commits


def test_a_submodule_pointed_at_an_ancestor_of_the_default_branchs_is_stale(sub_lab, capsys):
    # arrange
    lab, sub, commits = sub_lab
    _git(sub, "checkout", "-q", commits[0])
    _commit(lab.work, "rewind lib/sub")

    # act
    rc = stalebranch.check()

    # assert
    said = _said(capsys)
    assert rc == 1
    assert "STALE" in said
    assert "lib/sub" in said and commits[0][:12] in said and commits[1][:12] in said


def test_a_submodule_moved_forward_is_fresh(sub_lab, capsys):
    # arrange
    lab, sub, commits = sub_lab
    _git(sub, "checkout", "-q", commits[2])
    _commit(lab.work, "bump lib/sub")

    # act
    rc = stalebranch.check()

    # assert
    assert rc == 0
    assert "FRESH" in _said(capsys)


def test_a_moved_submodule_that_is_not_initialised_could_not_be_told(sub_lab, capsys):
    """netctl's guard printed this and exited 0; here it is no verdict, and red."""
    # arrange
    lab, sub, commits = sub_lab
    _git(sub, "checkout", "-q", commits[0])
    _commit(lab.work, "rewind lib/sub")
    _git(lab.work, "submodule", "--quiet", "deinit", "-f", "lib/sub")

    # act
    rc = stalebranch.check()

    # assert
    said = _said(capsys)
    assert rc == 1
    assert "COULD NOT TELL" in said and "FRESH" not in said
    assert "lib/sub" in said and "not initialised" in said


# --- COULD NOT TELL: never rc 0 -------------------------------------------------------------------------

def test_a_shallow_clone_could_not_be_told(lab, monkeypatch, capsys):
    # arrange
    lab.land_on_default(lambda repo: _write(repo, "theirs.txt", "theirs\n"))
    shallow = lab.root / "shallow"
    lab.clone(shallow, "--depth", "1")
    monkeypatch.setattr(context, "_current", ProductContext("sample", shallow, shallow / "sample.yaml"))

    # act
    rc = stalebranch.check()

    # assert
    said = _said(capsys)
    assert rc == 1
    assert "COULD NOT TELL" in said and "shallow" in said and "FRESH" not in said


def test_a_branch_with_no_fork_point_could_not_be_told(lab, capsys):
    # arrange: an orphan branch shares no history with the default branch
    _git(lab.work, "checkout", "-q", "--orphan", "island")
    _write(lab.work, "island.txt", "island\n")
    _commit(lab.work, "island")

    # act
    rc = stalebranch.check()

    # assert
    said = _said(capsys)
    assert rc == 1
    assert "COULD NOT TELL" in said and "fork point" in said


def test_an_origin_that_cannot_be_reached_could_not_be_told(lab, capsys):
    # arrange
    _git(lab.work, "remote", "set-url", "origin", f"file://{lab.root / 'gone.git'}")

    # act
    rc = stalebranch.check()

    # assert
    said = _said(capsys)
    assert rc == 1
    assert "COULD NOT TELL" in said and "FRESH" not in said


def test_a_fetch_that_fails_could_not_be_told(lab, monkeypatch, capsys):
    """origin answers which branch is its default and then refuses the fetch: the one seam patched, because
    a bare repository that answers `ls-remote` and refuses `fetch` cannot be built from git alone."""
    # arrange
    real = stalebranch.gitops.git

    def git(root, *args, **kwargs):
        if args and args[0] == "fetch":
            return real(root, "fetch", "--quiet", "file:///nonexistent/origin.git", **kwargs)
        return real(root, *args, **kwargs)
    monkeypatch.setattr(stalebranch.gitops, "git", git)

    # act
    rc = stalebranch.check()

    # assert
    said = _said(capsys)
    assert rc == 1
    assert "COULD NOT TELL" in said and "fetch" in said


def _bump_default(lab: Lab) -> str:
    """Land a new submodule commit and point the default branch's `lib/sub` at it; return it."""
    sub_origin = lab.root / "sub"
    _write(sub_origin, "s.txt", "3\n")
    newer = _commit(sub_origin, "sub 3")

    def bump(repo: Path) -> None:
        _git(repo / "lib" / "sub", "fetch", "-q", "origin")
        _git(repo / "lib" / "sub", "checkout", "-q", newer)
    lab.land_on_default(bump)
    return newer


def _unfetchable_bump(lab: Lab, sub: Path) -> str:
    """Point the work tree's submodule at a copy of its origin made before `_bump_default`, then bump."""
    stale_copy = lab.root / "sub-copy"
    subprocess.run(["git", "clone", "-q", "--bare", str(lab.root / "sub"), str(stale_copy)], check=True)
    _git(sub, "remote", "set-url", "origin", f"file://{stale_copy}")
    return _bump_default(lab)


def test_a_branch_merely_behind_on_a_submodule_is_stale_once_the_submodule_fetches(sub_lab, capsys):
    """The default branch moved the submodule on and this checkout's submodule has not fetched that commit:
    it is fetched from the submodule's own origin, and a run from here would leave the pointer behind."""
    # arrange
    lab, sub, commits = sub_lab
    newer = _bump_default(lab)

    # act
    rc = stalebranch.check()

    # assert
    said = _said(capsys)
    assert rc == 1
    assert "STALE" in said and "lib/sub" in said and commits[1][:12] in said and newer[:12] in said


def test_a_moved_submodule_whose_commit_cannot_be_fetched_could_not_be_told(sub_lab, capsys):
    """The submodule's own remote is a copy from before the bump, so the default branch's commit is not to be
    had: no answer for the submodule."""
    # arrange
    lab, sub, _ = sub_lab
    newer = _unfetchable_bump(lab, sub)

    # act
    rc = stalebranch.check()

    # assert
    said = _said(capsys)
    assert rc == 1
    assert "COULD NOT TELL" in said and "FRESH" not in said
    assert "lib/sub" in said and newer[:12] in said and "git -C lib/sub fetch" in said


def test_a_submodule_that_cannot_be_fetched_does_not_hide_a_stale_deletion(sub_lab, capsys):
    """The superproject's fetch does not recurse, so one submodule out of reach costs its own answer only."""
    # arrange
    lab, sub, _ = sub_lab
    _unfetchable_bump(lab, sub)
    theirs = lab.land_on_default(lambda repo: _write(repo, "doomed.txt", "two\n"))
    (lab.work / "doomed.txt").unlink()
    _commit(lab.work, "remove doomed")

    # act
    rc = stalebranch.check()

    # assert
    said = _said(capsys)
    assert rc == 1
    assert "STALE" in said and "doomed.txt" in said and theirs[:12] in said
    assert "could not tell: the submodule lib/sub" in said


def test_a_shallow_submodule_could_not_be_told(sub_lab, capsys):
    # arrange
    lab, sub, commits = sub_lab
    _git(lab.work, "submodule", "--quiet", "deinit", "-f", "lib/sub")
    shutil.rmtree(lab.work / ".git" / "modules" / "lib" / "sub")
    _git(lab.work, "submodule", "--quiet", "update", "--init", "--depth", "1", "lib/sub")
    _git(sub, "fetch", "-q", "--depth", "1", "origin", commits[0])
    _git(sub, "checkout", "-q", commits[0])
    _commit(lab.work, "rewind lib/sub")

    # act
    rc = stalebranch.check()

    # assert
    said = _said(capsys)
    assert rc == 1
    assert "COULD NOT TELL" in said and "FRESH" not in said
    assert "lib/sub" in said and "shallow" in said


@pytest.mark.parametrize("where", [".gitmodules", ".git/config"])
def test_a_submodule_set_to_be_ignored_is_still_asked_about(sub_lab, capsys, where):
    """`submodule.<name>.ignore = all` hides a moved gitlink from the porcelain `git diff`; read as "no
    submodule moved", it would make a rewind FRESH. The question is asked of the trees, not of that setting."""
    # arrange
    lab, sub, commits = sub_lab
    _git(sub, "checkout", "-q", commits[0])
    _git(lab.work, "config", "-f", str(lab.work / where), "submodule.lib/sub.ignore", "all")
    _git(lab.work, "add", "-f", "lib/sub", ".gitmodules")
    _git(lab.work, "commit", "-qm", "rewind lib/sub, ignored")

    # act
    rc = stalebranch.check()

    # assert
    said = _said(capsys)
    assert rc == 1
    assert "STALE" in said and "lib/sub" in said


def test_a_stale_deletion_with_a_name_git_would_quote_is_still_named(lab, capsys):
    """netctl's guard read `--name-only` without `-z`: git quotes a non-ASCII name (`"caf\\303\\251.txt"`),
    the history lookup of the quoted name finds nothing, and "nothing" reads as "the default branch never
    had it" - a stale deletion passed. Read with `-z`, the name is the file's own."""
    # arrange
    name = "café [1].txt"
    lab.land_on_default(lambda repo: _write(repo, name, "seed\n"))
    _git(lab.work, "pull", "-q", "--no-rebase", "origin", "main")
    theirs = lab.land_on_default(lambda repo: _write(repo, name, "changed after the fork\n"))
    (lab.work / name).unlink()
    _commit(lab.work, "remove it")

    # act
    rc = stalebranch.check()

    # assert
    said = _said(capsys)
    assert rc == 1
    assert "STALE" in said and name in said and theirs[:12] in said
