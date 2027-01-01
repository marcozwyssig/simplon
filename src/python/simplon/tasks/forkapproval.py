"""`support:fork-approval` (si#1465): a public repository runs no workflow for a pull request from outside before a
maintainer approved that run.

GitHub's own default asks only at a person's first contribution. The setting is the repository's and not a workflow's,
so nothing a pull request changes reaches it, and no workflow file can say it.

A CHECK BY DEFAULT, `--force` sets it: the shape of `support:default-branch`.

FOR A MAINTAINER'S MACHINE. Reading the setting needs the administration of the repository, which GitHub gives no
workflow's own token (`permissions:` has no such key). There the check is red with GitHub's words: "could not ask" is
never "fine".

A PRIVATE REPOSITORY has no pull request from outside, so the check says that it does not apply and is green.
"""
from __future__ import annotations

from simplon.adapters import github
from simplon.kernel import log
from simplon.tasks import gitops

WANTED = "all_external_contributors"
SETTING = "Settings, Actions, General, `Approval for running fork pull request workflows from contributors`"


def check(force: bool = False) -> int:
    """Whether every pull request from outside waits for a maintainer; with `force` it is set first."""
    try:
        repo = github.repository(gitops.origin_url())
        if repo.private:
            log.ok(f"{repo.full_name} is not public: it gets no pull request from outside, so this does not apply")
            return 0
        policy = github.fork_approval(repo)
        if force and policy != WANTED:
            log.info(f"{repo.full_name}: {policy} becomes {WANTED}")
            policy = github.fork_approval(repo, WANTED)
    except github.Unanswered as unanswered:
        log.error(f"NOT CHECKED: {unanswered}. The token needs the administration of the repository, which a workflow's own "
                  f"token never has: run this on your machine, logged in with `gh auth login` as an administrator")
        return 1
    if policy != WANTED:
        log.error(f"{repo.full_name} is public and runs workflows for some pull requests from outside without asking: the "
                  f"setting is {policy}, wanted is {WANTED} (`Require approval for all external contributors`). Run this "
                  f"command again with --force, or change it under {SETTING}")
        return 1
    log.ok(f"{repo.full_name}: no workflow runs for a pull request from outside before a maintainer approved it")
    return 0
