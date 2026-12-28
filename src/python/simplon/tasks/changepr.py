"""The one way the kernel brings a change in through a pull request (si#1022, si#1190): `release:pin-pr`,
`vcs:pull-request` and `vcs:maven-pin` each say what to change, and `propose` does the rest.

It never merges, and it never writes to the checkout it runs in: the change is made in a worktree of origin's base branch.
THE BRANCH IS THE KERNEL'S. Its caller names it from the manifest, always the same for the same thing, so a second run finds
the pull request of the first and changes that one. It is force-pushed: what somebody committed on it is gone.

CI IS DISPATCHED ON THE BRANCH, because nothing the run's own token pushes starts a workflow, and the pull request would
carry no result (si#365).
"""
from __future__ import annotations

import os
import shutil
import tempfile
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any, NamedTuple

import requests
from github import GithubException

from simplon.adapters import github
from simplon.kernel import log
from simplon.manifest import artifactsection, context
from simplon.manifest.context import TaskRefused
from simplon.model import artifactschema
from simplon.tasks import gitops, workflowgen

COORDINATE = "vcs:pull-request"
ARTIFACTS = "artifacts"
BASE = workflowgen.DEFAULT_BRANCH
WORKFLOW = "ci.yml"
#: The identity the commit is made with: the Actions bot's.
BOT_NAME = "github-actions[bot]"
BOT_EMAIL = "41898282+github-actions[bot]@users.noreply.github.com"


class Change(NamedTuple):
    """What a caller made of the base branch's tree."""

    title: str
    #: Why, in the commit and in the pull request.
    why: str
    #: What is said when the tree is as it was.
    unchanged: str


def run_id() -> str:
    return os.environ.get("GITHUB_RUN_ID", "") or "(by hand)"


def propose(root: Path, branch: str, change: Callable[[Path], Change], *, base: str = BASE,
            workflow: str = WORKFLOW) -> int:
    """Make `change` in a worktree of origin's `base` on `branch`, push it, dispatch `workflow` on it and open its pull
    request, or update the open one. 0, also when nothing changed, which it says; 1 after saying why. `change` raises
    `TaskRefused` when it cannot be made."""
    gitops.configure(root)
    fetched = gitops.git(root, "fetch", "--quiet", "origin", f"+refs/heads/{base}:refs/remotes/origin/{base}", remote=True)
    if not fetched.ok:
        log.error(f"could not fetch {base} from origin (rc {fetched.rc}): {fetched.err.strip()}")
        return 1
    tree = Path(tempfile.mkdtemp(prefix="change-pr-"))
    try:
        return _proposed(root, tree, branch, change, base, workflow)
    except TaskRefused as refused:
        log.error(f"no pull request: {refused}")
        return 1
    finally:
        gitops.git(root, "worktree", "remove", "--force", str(tree))
        shutil.rmtree(tree, ignore_errors=True)


def _done(tree: Path, *args: str) -> str:
    """What a git command in `tree` said, or a TaskRefused with why it failed."""
    done = gitops.git(tree, *args)
    if not done.ok:
        command = next(arg for arg in args if arg in ("worktree", "add", "status", "commit", "diff-tree"))
        raise TaskRefused(f"git {command} failed (rc {done.rc}): {done.err.strip()}")
    return done.out


def _proposed(root: Path, tree: Path, branch: str, change: Callable[[Path], Change], base: str, workflow: str) -> int:
    _done(root, "worktree", "add", "--force", "-B", branch, str(tree), f"origin/{base}")
    made = change(tree)
    if not _done(tree, "status", "--porcelain").strip():
        log.ok(f"{made.unchanged}, so no pull request")
        _summary(f"- **{branch}**: {made.unchanged}, so no pull request.")
        return 0
    _done(tree, "add", "--all")
    _done(tree, "-c", f"user.name={BOT_NAME}", "-c", f"user.email={BOT_EMAIL}", "commit", "--quiet",
          "-m", made.title, "-m", made.why)
    try:
        repo = github.repository(gitops.origin_url())
        head = f"{repo.full_name.split('/', 1)[0]}:{branch}"
        pull = next(iter(repo.get_pulls(state="open", head=head, base=base)), None)
    except (github.Unanswered, GithubException, requests.exceptions.RequestException) as failure:
        log.error(f"nothing was pushed: GitHub could not be asked for the pull request of {branch}: {failure}")
        return 1
    if pull is not None and _already_there(root, tree, branch):
        log.ok(f"{pull.html_url} is open and already holds this change; nothing was pushed")
        _summary(f"- **{branch}**: {pull.html_url} already holds this change.")
        return 0
    # The worktree shares the repository's refs, so the branch is pushed from the checkout `configure` named.
    pushed = gitops.push_branch(branch, force=True)
    if not pushed.ok:
        log.error(f"could not push {branch} to origin (rc {pushed.rc}): {pushed.err.strip()}")
        return 1
    return _dispatched_and_opened(repo, pull, made, branch, base, workflow)


def _already_there(root: Path, tree: Path, branch: str) -> bool:
    """Whether origin's `branch` holds the files of the commit just made in `tree` as they are there."""
    if not gitops.git(root, "fetch", "--quiet", "origin", f"refs/heads/{branch}", remote=True).ok:
        return False    # it cannot be told, so it is pushed
    files = _done(tree, "diff-tree", "-r", "-z", "--no-commit-id", "--name-only", "HEAD").rstrip("\0").split("\0")
    fetched = gitops.git(root, "rev-parse", "FETCH_HEAD").out.strip()
    return gitops.git(tree, "diff", "--quiet", fetched, "HEAD", "--", *files).ok


def _dispatched_and_opened(repo: Any, pull: Any, made: Change, branch: str, base: str, workflow: str) -> int:
    """The CI dispatch on the branch, then the pull request: `pull`, the open one, gets the new title and text."""
    try:
        dispatched = repo.get_workflow(workflow).create_dispatch(branch)
    except (GithubException, requests.exceptions.RequestException) as failure:
        dispatched, why = False, str(failure)
    else:
        why = "GitHub answered that it did not start"
    if not dispatched:
        log.error(f"{branch} is pushed, but {workflow} could not be dispatched on it ({why}), so its pull request "
                  f"would carry no test result")
        return 1
    try:
        if pull is None:
            pull, verb = repo.create_pull(base=base, head=branch, title=made.title, body=made.why), "opened"
        else:
            pull.edit(title=made.title, body=made.why)
            verb = "updated"
    except (GithubException, requests.exceptions.RequestException) as failure:
        log.error(f"{branch} is pushed, but its pull request could not be opened or updated "
                  f"({failure}). Allow it under Settings > Actions > General > 'Allow GitHub Actions to create and "
                  f"approve pull requests', or open it by hand: "
                  f"https://github.com/{repo.full_name}/compare/{base}...{branch}")
        _summary(f"- **{branch}**: pushed; **pull request NOT opened**.")
        return 1
    log.ok(f"{verb} {pull.html_url}: {made.title}; {workflow} dispatched on {branch}")
    _summary(f"- **{branch}**: {verb} {pull.html_url}, {made.title}; {workflow} dispatched on it.")
    return 0


def _summary(line: str) -> None:
    """One line in the job's summary page, where Actions gives one (GITHUB_STEP_SUMMARY); nothing by hand."""
    target = os.environ.get("GITHUB_STEP_SUMMARY", "")
    if target:
        with open(target, "a", encoding="utf-8") as summary:
            summary.write(line + "\n")


# --- vcs:pull-request: a file another command wrote ----------------------------------------------------------------

def open_pr(file: str = "", title: str = "", dry_run: bool = False) -> int:
    """Bring the file artifact `file` in as it lies in this checkout, on `renew/<file>` (si#1022)."""
    ctx = context.current()
    path = str(_entry(ctx.manifest_data(), file).path)
    source = ctx.root / path
    if not source.is_file():
        log.error(f"no pull request: {path} is not there; run the command that produces '{file}' first")
        return 1
    branch, title = f"renew/{file}", title or f"Renew {path}"
    if dry_run:
        log.ok(f"dry run: a real run puts {path} on {branch} from origin/{BASE} and, when it differs, opens the pull "
               f"request '{title}'; nothing was changed")
        return 0
    content = source.read_bytes()

    def change(tree: Path) -> Change:
        target = tree / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
        if gitops.git(tree, "check-ignore", "--quiet", path).ok:
            raise TaskRefused(f"git ignores {path}, so a pull request cannot carry it")
        return Change(title, f"`{path}` as run {run_id()} wrote it. The next run writes this branch anew: commit nothing "
                             f"to it.", f"{path} on {BASE} is as this run wrote it")
    return propose(ctx.root, branch, change)


def _entry(document: Mapping[str, Any], name: str) -> artifactschema.FileEntry:
    """The `artifacts:` entry the port binds, validated as a file. Handed the DOCUMENT, so the refusal census walks it
    (si#928)."""
    if not name:
        raise TaskRefused(f"which file? bind `file` with `consumes:` from the `{ARTIFACTS}:` section, or pass --file")
    ctx = context.current()
    section = document.get(ARTIFACTS) or {}
    if name not in section:
        raise TaskRefused(f"no artifact '{name}' in {ctx.manifest_path.name}'s `{ARTIFACTS}:` section; "
                          f"declared are: {', '.join(sorted(section)) or '(none)'}")
    return artifactsection.entry(section, name, artifactschema.FileEntry, ctx.manifest_path.name, COORDINATE, param="file")
