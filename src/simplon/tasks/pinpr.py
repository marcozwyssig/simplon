"""`release:pin-pr` (si#916, Marco 2026-12-08, decision 4): the pull request that moves a product's pin to the
image `release:image` just published. PUBLISH FIRST, PIN AFTERWARDS (si#313): a pin naming an image that is not
in the registry would send every machine that follows it to a failure, so this runs after the push, on the
record the push wrote of what the registry serves.

WHAT IT DOES, in order, each step red with the way out when it fails:
1. reads the reference and digest from `release:image`'s record; a rehearsal's record pins nothing;
2. makes a worktree of origin's base branch on `pin/<image>-<tag>` (named HERE, from the record and the tag,
   so the one force-push this makes cannot be pointed at a branch somebody works on), outside the checkout it
   runs in, so a person who types it keeps their own branch;
3. runs the product's repin command there with the reference and the digest appended. Its exit code says
   whether it worked; the TREE says whether anything changed. An unchanged tree is "already pinned": said,
   green, and no pull request ("nothing to do" and "done" are two answers);
4. commits, force-pushes the branch with the run's GITHUB_TOKEN (`gitops.push_branch`, which hands git the token
   for that one call: no generated checkout keeps one, si#622);
5. dispatches the CI workflow on the branch, because nothing a GITHUB_TOKEN pushes starts a workflow and the
   pull request would otherwise carry no test result (si#365); `workflow_dispatch` is the documented exception;
6. opens the pull request, or names the open one a rerun finds for the same branch.

It replaces simplon's own `push-pin` and the two `run:` steps around it in the hand-written `image` job.
"""
from __future__ import annotations

import json
import os
import shlex
import shutil
import tempfile
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import requests
from github import GithubException

from simplon.adapters import github
from simplon.kernel import log
from simplon.kernel.run import run
from simplon.manifest import artifactsection, context
from simplon.manifest.context import TaskRefused
from simplon.model import artifactschema
from simplon.tasks import gitops
from simplon.tasks import release as release_rules

COORDINATE = "release:pin-pr"
ARTIFACTS = "artifacts"
#: The repin command edits a file or two; one that hangs is no verdict.
REPIN_TIMEOUT_S = 300
#: The identity the pin commit is made with: the Actions bot's, as the hand-written step made it.
BOT_NAME = "github-actions[bot]"
BOT_EMAIL = "41898282+github-actions[bot]@users.noreply.github.com"


def open_pr(record: str = "", repin: Sequence[str] | str = (), tag: str = "", workflow: str = "",
            base: str = "", dry_run: bool = False) -> int:
    """Move the pin to the image `record` names on `pin/<image>-<tag>` and open its pull request. 0, or 1 after
    saying why."""
    ctx = context.current()
    path = ctx.root / str(_entry(ctx.manifest_data(), record, "record", artifactschema.PublishedEntry).path)
    workflow, base = workflow or "ci.yml", base or "main"
    try:
        argv = _argv(repin)
        if not release_rules.VERSION.fullmatch(tag):
            raise TaskRefused(f"'{tag}' is not a release tag vX.Y.Z, so no pin branch is named")
        ref, digest, rehearsal = _read(path)
    except TaskRefused as refused:
        log.error(f"no pin was moved: {refused}")
        return 1
    branch = f"pin/{ref.rsplit(':', 1)[0].rsplit('/', 1)[-1]}-{tag}"
    if dry_run:
        log.ok(f"dry run: a real run moves the pin to {ref} with `{shlex.join(argv)} {ref} <digest>` on {branch} "
               f"from origin/{base}, dispatches {workflow} on it and opens its pull request; nothing was changed")
        return 0
    if rehearsal or not digest:
        log.error(f"{path.relative_to(ctx.root)} is the record of a rehearsal ({ref}, no digest), so there is "
                  f"nothing published to pin; run `release:image` for real first")
        return 1
    gitops.configure(ctx.root)
    fetched = gitops.git(ctx.root, "fetch", "--quiet", "origin", base, remote=True)
    if not fetched.ok:
        log.error(f"could not fetch {base} from origin (rc {fetched.rc}): {fetched.err.strip()}")
        return 1
    tree = Path(tempfile.mkdtemp(prefix="pin-pr-"))
    try:
        return _pin(ctx.root, tree, argv, ref, digest, branch, base, workflow)
    finally:
        gitops.git(ctx.root, "worktree", "remove", "--force", str(tree))
        shutil.rmtree(tree, ignore_errors=True)


def _pin(root: Path, tree: Path, argv: list[str], ref: str, digest: str, branch: str, base: str,
         workflow: str) -> int:
    """Steps 2 to 6 in the worktree `tree`."""
    made = gitops.git(root, "worktree", "add", "--force", "-B", branch, str(tree), f"origin/{base}")
    if not made.ok:
        log.error(f"could not make {branch} from origin/{base} (rc {made.rc}): {made.err.strip()}")
        return 1
    repinned = run([*argv, ref, digest], cwd=str(tree), timeout=REPIN_TIMEOUT_S, terminal=False)
    for said in (repinned.out, repinned.err):
        if said.strip():
            print(said.rstrip(), flush=True)
    if not repinned.ok:
        log.error(f"`{shlex.join(argv)}` failed (rc {repinned.rc}; what it said is above), so the pin was not moved "
                  f"to {ref}")
        return 1
    changed = gitops.git(tree, "status", "--porcelain")
    if not changed.ok:
        log.error(f"could not read the pin branch's tree (rc {changed.rc}): {changed.err.strip()}")
        return 1
    if not changed.out.strip():
        log.ok(f"origin/{base} already pins {ref}: the repin command changed nothing, so no pull request")
        _summary(f"- **pin**: `{ref}` published; `{base}` already pins it, so no pull request.")
        return 0
    run_id = os.environ.get("GITHUB_RUN_ID", "") or "(by hand)"
    for args in (("add", "--all"),
                 ("-c", f"user.name={BOT_NAME}", "-c", f"user.email={BOT_EMAIL}", "commit", "--quiet",
                  "-m", f"chore: pin {ref}", "-m", f"Published and read back by release run {run_id}: {digest}.")):
        done = gitops.git(tree, *args)
        if not done.ok:
            log.error(f"git {args[-1] if args[0] == 'add' else 'commit'} on {branch} failed (rc {done.rc}): "
                      f"{done.err.strip()}")
            return 1
    # The worktree shares the repository's refs, so the branch is pushed from the checkout `configure` named.
    pushed = gitops.push_branch(branch, force=True)
    if not pushed.ok:
        log.error(f"could not push {branch} to origin (rc {pushed.rc}): {pushed.err.strip()}")
        return 1
    try:
        repo = github.repository(gitops.origin_url())
    except github.Unanswered as unanswered:
        log.error(f"{branch} is pushed, but GitHub could not be asked to test it or open its pull request: "
                  f"{unanswered}")
        return 1
    return _dispatched_and_opened(repo, ref, digest, branch, base, workflow, run_id)


def _dispatched_and_opened(repo: Any, ref: str, digest: str, branch: str, base: str, workflow: str,
                           run_id: str) -> int:
    """Steps 5 and 6: the CI dispatch on the branch, then the pull request, or the open one for the branch."""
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
    body = (f"Published and read back by release run {run_id}: `{ref}@{digest}`. This moves the product's pin to "
            f"it (publish first, pin afterwards).")
    try:
        owner = repo.full_name.split("/", 1)[0]
        open_ = list(repo.get_pulls(state="open", head=f"{owner}:{branch}", base=base))
        pull = open_[0] if open_ else repo.create_pull(base=base, head=branch, title=f"Pin {ref}", body=body)
    except (GithubException, requests.exceptions.RequestException) as failure:
        log.error(f"{ref} is published and {branch} is pushed, but the pull request could not be opened "
                  f"({failure}). Allow it under Settings > Actions > General > 'Allow GitHub Actions to create and "
                  f"approve pull requests', or open it by hand: "
                  f"https://github.com/{repo.full_name}/compare/{base}...{branch}")
        _summary(f"- **pin**: `{ref}` published; pin branch `{branch}` pushed; **pull request NOT opened**.")
        return 1
    log.ok(f"pin pull request {pull.html_url} moves the pin to {ref}@{digest}; {workflow} dispatched on {branch}")
    _summary(f"- **pin**: `{ref}@{digest}` published; pin pull request {pull.html_url} from `{branch}`, "
             f"{workflow} dispatched on it.")
    return 0


def _argv(repin: Sequence[str] | str) -> list[str]:
    """The repin command as argv: a list as written, a string split as a shell would."""
    argv = shlex.split(repin) if isinstance(repin, str) else [str(word) for word in repin]
    if not argv:
        raise TaskRefused("which repin command? pin one with `with: { repin: [<command>, <args>...] }`; it is run "
                          "with the reference and the digest appended")
    return argv


def _read(path: Path) -> tuple[str, str, bool]:
    """(reference, digest, rehearsal) from `release:image`'s record, or a TaskRefused saying what is wrong."""
    try:
        held = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise TaskRefused(f"{path} does not exist: `release:image` writes it when it pushes (or rehearses) with "
                          f"`record` bound, so run it first in this checkout") from None
    except (OSError, ValueError) as unreadable:
        raise TaskRefused(f"{path} is not the record `release:image` writes: {unreadable}") from None
    ref = held.get("reference") if isinstance(held, Mapping) else None
    if not isinstance(ref, str) or ":" not in ref.rsplit("/", 1)[-1]:
        raise TaskRefused(f"{path} names no image reference with a tag (got {ref!r})")
    digest = held.get("digest") or ""
    return ref, str(digest), bool(held.get("rehearsal"))


def _summary(line: str) -> None:
    """One line in the job's summary page, where Actions gives one (GITHUB_STEP_SUMMARY); nothing by hand."""
    target = os.environ.get("GITHUB_STEP_SUMMARY", "")
    if target:
        with open(target, "a", encoding="utf-8") as summary:
            summary.write(line + "\n")


def _entry(document: Mapping[str, Any], name: str, param: str,
           wanted: type[artifactsection.Entry]) -> artifactsection.Entry:
    """The `artifacts:` entry the port binding `param` names, validated as `wanted`'s kind. Handed the
    DOCUMENT, so the refusal census walks it (si#928)."""
    if not name:
        raise TaskRefused(f"which artifact? bind `{param}` with `consumes:` from the `{ARTIFACTS}:` section, or "
                          f"pass --{param}")
    ctx = context.current()
    section = document.get(ARTIFACTS) or {}
    if name not in section:
        raise TaskRefused(f"no artifact '{name}' in {ctx.manifest_path.name}'s `{ARTIFACTS}:` section; "
                          f"declared are: {', '.join(sorted(section)) or '(none)'}")
    return artifactsection.entry(section, name, wanted, ctx.manifest_path.name, COORDINATE, param=param)
