"""The steps that `release:pin-pr` and `vcs:maven-pin` (si#1190) share to bring a change in through a pull request: a
worktree of origin's base branch, one commit in it, the push and the CI dispatch. What is proposed, and when nothing has to
be done, each decides itself. Neither merges, and neither writes to the checkout it runs in.

THE BRANCH IS THE KERNEL'S: its caller names it from the manifest, and it is force-pushed.

CI IS DISPATCHED ON IT, because nothing the run's own token pushes starts a workflow, and the pull request would carry no
result (si#365).
"""
from __future__ import annotations

import os
import shutil
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import requests
from github import GithubException

from simplon.manifest.context import TaskRefused
from simplon.tasks import gitops

#: The identity the commit is made with: the Actions bot's.
BOT_NAME = "github-actions[bot]"
BOT_EMAIL = "41898282+github-actions[bot]@users.noreply.github.com"


def run_id() -> str:
    return os.environ.get("GITHUB_RUN_ID", "") or "(by hand)"


@contextmanager
def worktree(root: Path, branch: str, base: str) -> Iterator[Path]:
    """A worktree of origin's `base`, fetched now, on `branch`; gone afterwards."""
    gitops.configure(root)
    fetched = gitops.git(root, "fetch", "--quiet", "origin", f"+refs/heads/{base}:refs/remotes/origin/{base}", remote=True)
    if not fetched.ok:
        raise TaskRefused(f"could not fetch {base} from origin (rc {fetched.rc}): {fetched.err.strip()}")
    tree = Path(tempfile.mkdtemp(prefix="change-pr-"))
    try:
        made = gitops.git(root, "worktree", "add", "--force", "-B", branch, str(tree), f"origin/{base}")
        if not made.ok:
            raise TaskRefused(f"could not make {branch} from origin/{base} (rc {made.rc}): {made.err.strip()}")
        yield tree
    finally:
        gitops.git(root, "worktree", "remove", "--force", str(tree))
        shutil.rmtree(tree, ignore_errors=True)


def commit(tree: Path, title: str, why: str) -> bool:
    """Commit everything in `tree` as the bot. False when it is as it was."""
    changed = gitops.git(tree, "status", "--porcelain")
    if not changed.ok:
        raise TaskRefused(f"could not read the branch's tree (rc {changed.rc}): {changed.err.strip()}")
    if not changed.out.strip():
        return False
    for command, args in (("add", ("add", "--all")),
                          ("commit", ("-c", f"user.name={BOT_NAME}", "-c", f"user.email={BOT_EMAIL}", "commit", "--quiet",
                                      "-m", title, "-m", why))):
        done = gitops.git(tree, *args)
        if not done.ok:
            raise TaskRefused(f"git {command} failed (rc {done.rc}): {done.err.strip()}")
    return True


def push(branch: str) -> None:
    """Force-push `branch`. The worktree shares the repository's refs, so it goes from the checkout `worktree` named."""
    pushed = gitops.push_branch(branch, force=True)
    if not pushed.ok:
        raise TaskRefused(f"could not push {branch} to origin (rc {pushed.rc}): {pushed.err.strip()}")


def dispatch(repo: Any, workflow: str, branch: str) -> None:
    try:
        started, why = repo.get_workflow(workflow).create_dispatch(branch), "GitHub answered that it did not start"
    except (GithubException, requests.exceptions.RequestException) as failure:
        started, why = False, str(failure)
    if not started:
        raise TaskRefused(f"{branch} is pushed, but {workflow} could not be dispatched on it ({why}), so its pull request "
                          f"would carry no test result")


def not_opened(repo: Any, base: str, branch: str, failure: Exception) -> str:
    """What is said when GitHub refuses the pull request of a pushed branch."""
    return (f"{branch} is pushed, but the pull request could not be opened ({failure}). Allow it under Settings > Actions > "
            f"General > 'Allow GitHub Actions to create and approve pull requests', or open it by hand: "
            f"https://github.com/{repo.full_name}/compare/{base}...{branch}")


def summary(line: str) -> None:
    """One line in the job's summary page, where Actions gives one (GITHUB_STEP_SUMMARY); nothing by hand."""
    target = os.environ.get("GITHUB_STEP_SUMMARY", "")
    if target:
        with open(target, "a", encoding="utf-8") as page:
            page.write(line + "\n")
