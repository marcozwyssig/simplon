"""`support:default-branch` (si#1020): rename a product's default branch to `main`, on GitHub and in this clone.

si#1014 made the derived workflows trigger on `main` only, and the products still on `master` rename. By
hand that is the same handful of steps in every repository, with the same chances to get one wrong, so
the kernel does it once.

A CHECK BY DEFAULT. Without `--force` nothing changes, not even a fetch: the run says what it would do
and exits 1 when there is anything to do, 0 when there is nothing, the shape of every `--check` here.
`--check` may be said explicitly; with `--force` it contradicts, and the run refuses.

THREE HALVES, one run:

  origin   `git ls-remote` says which branch origin's HEAD names, and whether `main` exists there. No
           token is needed to read it, so the check works without one.
  GitHub   with `--force` and a default that is not `main`, the repository is asked for (it must answer
           `permissions.admin`, which renaming the default branch needs) and then
           `POST /repos/{owner}/{repo}/branches/{branch}/rename` with `new_name: main`.
  clone    `git fetch --prune origin`, `git branch -m <old> main`, `git branch -u origin/main main` and
           `git remote set-head origin main` - each only when it is still needed, so a second run, or a
           run in a clone whose origin was renamed from another clone, fixes the clone and says so.

WHAT GITHUB DOES ITSELF, and what it does not, per its documentation (read 2026-12-08:
docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-branches-in-
your-repository/renaming-a-branch): it redirects URLs naming the old branch, moves branch protection,
retargets open pull requests (forks included) and draft releases, and closes a pull request whose HEAD
branch was renamed. It does not redirect raw file URLs, a `git pull` of the old name, or an action pinned
at `@<old>`. The REST page (docs.github.com/en/rest/branches/branches#rename-a-branch) says the rename
"might take some extra time to complete in the background", so a clone that does not see `main` yet is
told to run again rather than declared done.

FILE REFERENCES ARE REPORTED, NEVER REWRITTEN. `git grep -w <old>` over the tracked files lists every
line that names the old branch: a workflow `branches:` filter, a badge, a link. Some of them mean another
`master` entirely, which only a person can tell, so they are warnings and never change the exit code.

EVERY OUTCOME HAS A NAME (the `OUTCOME_*` strings below), printed with its reason, so "nothing to do" and
"could not tell" are never the same line.

NO UNCOMMITTED-STATE REFUSAL, though the ticket proposed one: measured on git 2.47, `git branch -m` on the
checked-out branch of a dirty tree renames it and keeps the changes, so the refusal would have forbidden
something that works.
"""
from __future__ import annotations

from github import GithubException

from simplon.adapters import github
from simplon.kernel import log
from simplon.manifest import context
from simplon.tasks import gitops
from simplon.tasks.gitops import git

TARGET = "main"

OUTCOME_ALREADY = "already-renamed"          # origin's default is main
OUTCOME_WOULD = "would-rename"               # the check: origin's default is not main
OUTCOME_RENAMED = "renamed"                  # GitHub accepted the rename
OUTCOME_MAIN_EXISTS = "main-exists"          # origin has main beside a different default: refused
OUTCOME_NOT_AUTHORISED = "not-authorised"    # the token may not rename the default branch
OUTCOME_COULD_NOT_READ = "could-not-read"    # origin or GitHub did not answer


def remote_verdict(*, remote_default: str | None, target_on_remote: bool | None) -> str:
    """What origin's state allows, before anything changes. Pure.

    None for either input means origin was not asked successfully, which is never read as "absent".
    """
    if remote_default is None:
        return OUTCOME_COULD_NOT_READ
    if remote_default == TARGET:
        return OUTCOME_ALREADY
    if target_on_remote is None:
        return OUTCOME_COULD_NOT_READ
    return OUTCOME_MAIN_EXISTS if target_on_remote else OUTCOME_WOULD


def rename(check: bool = False, force: bool = False) -> int:
    """Rename origin's default branch to `main` and fix this clone; a check unless `--force`."""
    if check and force:
        log.error("--check and --force contradict each other: --check changes nothing, --force renames. "
                  "Give one (without either, the run is a check)")
        return 1
    gitops.require_git()
    root = context.current().root
    gitops.configure(root)
    if not git(root, "rev-parse", "--git-dir").ok:
        log.error(f"{root} is not a git repository, so there is no default branch to rename")
        return 1

    remote_default = gitops.remote_default_branch()
    target_on_remote = _on_origin(TARGET) if remote_default not in (None, TARGET) else None
    verdict = remote_verdict(remote_default=remote_default, target_on_remote=target_on_remote)
    old = remote_default if remote_default is not None and remote_default != TARGET else _stale_default()

    if verdict == OUTCOME_COULD_NOT_READ:
        log.error(f"{OUTCOME_COULD_NOT_READ}: origin did not say "
                  + ("which branch is its default" if remote_default is None else f"whether {TARGET} exists")
                  + " (`git ls-remote --symref origin HEAD` above); nothing was changed")
        return 1
    if verdict == OUTCOME_MAIN_EXISTS:
        log.error(f"{OUTCOME_MAIN_EXISTS}: origin's default is {old} and a branch {TARGET} exists there "
                  f"too, so a rename would collide. Decide which of the two is the product's line, delete "
                  f"or rename the other, and run again; nothing was changed")
        return 1

    rc = (_force(verdict, old) if force else _check(verdict, old))
    _report_references(old)
    return rc


def _check(verdict: str, old: str) -> int:
    steps = _clone_steps(old, after_rename=verdict == OUTCOME_WOULD)
    if verdict == OUTCOME_WOULD:
        log.info(f"{OUTCOME_WOULD}: origin's default branch is {old}; --force would ask GitHub to rename "
                 f"it to {TARGET} (the token needs admin rights on the repository)")
    else:
        log.ok(f"{OUTCOME_ALREADY}: origin's default branch is {TARGET}")
    if isinstance(steps, str):
        log.error(steps)
        return 1
    for what, _args in steps:
        log.info(f"would {what}")
    if verdict == OUTCOME_ALREADY and not steps:
        log.ok(f"this clone is on {TARGET} already: nothing to do")
        return 0
    log.warn("check only: nothing was changed. Run again with --force to do it")
    return 1


def _force(verdict: str, old: str) -> int:
    if verdict == OUTCOME_WOULD:
        renamed = _rename_on_github(old)
        if renamed != 0:
            return renamed
    else:
        log.ok(f"{OUTCOME_ALREADY}: origin's default branch is {TARGET}; GitHub is not asked")
    if not git(gitops.ROOT, "fetch", "--prune", "origin", remote=True).ok:
        log.error(f"{OUTCOME_COULD_NOT_READ}: `git fetch --prune origin` failed (above), so this clone was "
                  f"not changed" + ("; origin itself is renamed already" if verdict == OUTCOME_WOULD else ""))
        return 1
    if not gitops.ref_exists(f"origin/{TARGET}"):
        log.error(f"origin does not show {TARGET} yet: GitHub renames in the background. This clone was not "
                  f"changed; run the same command again in a minute and it fixes the clone")
        return 1
    steps = _clone_steps(old, after_rename=False)
    if isinstance(steps, str):
        log.error(steps)
        return 1
    for what, args in steps:
        done = git(gitops.ROOT, *args)
        if not done.ok:
            log.error(f"could not {what}: {(done.err or done.out).strip()}")
            return 1
        log.ok(what)
    if not steps:
        log.ok(f"this clone is on {TARGET} already: nothing to do")
    return 0


def _rename_on_github(old: str) -> int:
    """Ask GitHub to rename `old` to `TARGET`; 0 when it accepted, 1 with the outcome's name otherwise."""
    origin = gitops.origin_url()
    try:
        repo = github.repository(origin)
    except github.Unanswered as unanswered:
        log.error(f"{OUTCOME_COULD_NOT_READ}: {unanswered}; nothing was renamed")
        return 1
    # `github.repository` reads GITHUB_REPOSITORY before origin; a rename must hit the repository git read
    located = github.locate(origin)
    if located is not None and located[0].lower() != repo.full_name.lower():
        log.error(f"{OUTCOME_COULD_NOT_READ}: origin is {located[0]} on GitHub, GITHUB_REPOSITORY names "
                  f"{repo.full_name}; nothing was renamed on a question with two answers")
        return 1
    if repo.default_branch != old:
        log.error(f"{OUTCOME_COULD_NOT_READ}: git says origin's default is {old}, GitHub says "
                  f"{repo.default_branch}; nothing was renamed on a question with two answers")
        return 1
    permissions = repo.permissions
    if permissions is None or not permissions.admin:
        log.error(f"{OUTCOME_NOT_AUTHORISED}: the token has no admin rights on {repo.full_name}, which renaming "
                  f"the default branch needs (a fine-grained token also needs administration:write); "
                  f"nothing was renamed")
        return 1
    try:
        github.rename_branch(repo, old, TARGET)
    except github.Unanswered as unanswered:
        log.error(f"{OUTCOME_COULD_NOT_READ}: {unanswered}")
        return 1
    except GithubException as refused:
        name = OUTCOME_NOT_AUTHORISED if refused.status == 403 else "refused"
        log.error(f"{name}: GitHub refused to rename {old} to {TARGET}: {github.said(refused)}; nothing was "
                  f"renamed")
        return 1
    log.ok(f"{OUTCOME_RENAMED}: GitHub renamed {old} to {TARGET} on {repo.full_name}; it retargets open pull "
           f"requests and moves branch protection itself")
    return 0


def _clone_steps(old: str, *, after_rename: bool) -> list[tuple[str, list[str]]] | str:
    """What this clone still needs, as (what, git arguments); a string when it cannot be done.

    `after_rename` is the check's view of a clone whose origin is not renamed yet: every step is still to
    come, whatever the clone looks like now."""
    heads = set((git(gitops.ROOT, "for-each-ref", "--format=%(refname:short)", "refs/heads/").out or "").split())
    steps: list[tuple[str, list[str]]] = []
    if after_rename:
        steps.append(("fetch origin, dropping what it no longer has", ["fetch", "--prune", "origin"]))
    has_target = TARGET in heads
    if old != TARGET and old in heads:
        if has_target:
            return (f"this clone has both {old} and {TARGET}: which one carries the work is not the kernel's "
                    f"to guess. Merge or delete one and run again; the clone was not changed")
        steps.append((f"rename the local branch {old} to {TARGET}", ["branch", "-m", old, TARGET]))
        has_target = True
    upstream = (git(gitops.ROOT, "for-each-ref", "--format=%(upstream:short)", f"refs/heads/{TARGET}").out
                or "").strip()
    if has_target and (after_rename or upstream != f"origin/{TARGET}"):
        steps.append((f"set {TARGET} to track origin/{TARGET}", ["branch", "-u", f"origin/{TARGET}", TARGET]))
    head = (git(gitops.ROOT, "symbolic-ref", "--quiet", "--short", "refs/remotes/origin/HEAD").out or "").strip()
    if after_rename or head != f"origin/{TARGET}":
        steps.append((f"point origin/HEAD at origin/{TARGET}", ["remote", "set-head", "origin", TARGET]))
    return steps


def _on_origin(branch: str) -> bool | None:
    """Whether origin has `branch`; None when it could not be asked (ls-remote's 2 is its own "no such ref")."""
    asked = git(gitops.ROOT, "ls-remote", "--exit-code", "--heads", "origin", branch, remote=True)
    if asked.ok:
        return True
    return False if asked.rc == 2 and not asked.timed_out else None


def _stale_default() -> str:
    """The old name, once origin is on main: what this clone's origin/HEAD still names, else `master`."""
    head = (git(gitops.ROOT, "symbolic-ref", "--quiet", "--short", "refs/remotes/origin/HEAD").out or "").strip()
    named = head[len("origin/"):] if head.startswith("origin/") else ""
    return named if named and named != TARGET else "master"


def _report_references(old: str) -> None:
    """Every tracked line that names `old` as a word, as warnings; never rewritten, never the exit code."""
    found = git(gitops.ROOT, "grep", "-n", "-I", "-w", "-e", old)
    if found.rc == 1 and not found.err.strip():
        log.ok(f"no tracked file names {old}")
        return
    if not found.ok:
        log.warn(f"could not search the tracked files for {old}: {(found.err or found.out).strip()}")
        return
    lines = [ln for ln in found.out.splitlines() if ln.strip()]
    log.warn(f"{len(lines)} tracked line(s) name {old}; GitHub rewrites none of them. Check each, change "
             f"the ones that mean the branch (workflow `branches:` filters, badges, links), by hand:")
    for line in lines:
        print(f"  {line}")
