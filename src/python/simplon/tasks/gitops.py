"""Version-control commands (commit / push / prune-branches) and the git primitives the release tag is
cut with: git/gh subprocess wrappers.

The two pieces of real logic are pure and unit-tested. `prune_verdict` decides whether a local branch is
obsolete and why (merged into main, a merged PR's head branch, or kept because it is active/unmerged) -
the squash-merge workflow is why it matters, since a squash-merged branch is NOT an ancestor of main, so
the merged-PR-name check (via gh) is the authoritative signal. `tag_verdict` (#32/#23) decides what
`release:tag` may do before it touches the remote.

IT MOVED HERE FROM THE TOP LEVEL (#37). Nothing outside this directory ever imported it - measured
across every repository that installs simplon, the importers are `simplon.tasks.vcs` and
`simplon.tasks.release`, both neighbours - so it was the shared innards of two command bodies sitting where
the kernel lives. It also carried the name `simplon.vcs`, one character of path away from
`simplon.tasks.vcs`, the command body that calls it; `gitops` says which of the two is the mechanism
without anybody having to open both. A tombstone at the old path says where it went (`simplon.cli.surface`).

WHY THE TAG PRIMITIVES ARE HERE AND THE COMMAND IS NOT. This module is the kernel's single `git -C
<ROOT>` seam, and a second one would be the drift every rule in this repository refuses; the pure
verdict belongs beside its primitives for the same reason `prune_verdict` does. The COMMAND, though,
lives in `simplon.tasks.release`, because its coordinate is `release:tag` - a phase command, not one of
the git helpers `simplon.tasks.vcs` places under `support git`.

The tag primitives below are also SILENT, unlike `commit`/`push`/`prune_branches` above, which log as
they go. That is deliberate rather than inconsistent: the message `release:tag` has to produce describes
a COMPOSITE state - whether the tag was cut by this run or left over from an earlier one, and whether it
survived a rejected push - and no single primitive knows it. One caller composes them, so one caller
owns every word about the outcome.

Every git call goes through `git(root, ...)`; the commands here pass ROOT, which a consuming product points
at its repo root via configure().
"""
from __future__ import annotations

import base64
import os
import re
import shutil
import sys
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
from typing import Sequence

from simplon.kernel import limits, log, secrets
from simplon.kernel.run import Result, run

ROOT = Path.cwd()


def configure(root: Path | str) -> None:
    """Point the git wrappers at the product's repo root (they run `git -C <root>`)."""
    global ROOT
    ROOT = Path(root)


#: What git and ssh say when they needed an answer from a person and were not allowed to ask (si#760).
#: Measured on git 2.47 and OpenSSH 10.0: `fatal: could not read Username for '<url>': terminal prompts
#: disabled` (HTTPS), `Host key verification failed.` (an unknown host key) and `Permission denied (publickey,
#: ...)` (a key with a passphrase and no agent).
_NOT_ASKED = ("terminal prompts disabled", "Host key verification failed", "Permission denied (")

#: The way out of a remote operation that needed a credential (si#760).
NO_CREDENTIAL = ("git needed a credential for the remote, and a remote operation here asks nobody for one "
                 "(si#760): over HTTPS, configure a credential helper (`gh auth setup-git` does it for "
                 "GitHub); over SSH, put the host in known_hosts (`ssh-keyscan`) and the key in ssh-agent "
                 "(`ssh-add`)")


def _not_asked(result: Result) -> bool:
    """Whether a failed remote operation failed because it needed an answer it was not allowed to ask for."""
    return not result.ok and any(said in result.err for said in _NOT_ASKED)


def git(root: Path | str, *args: str, capture: bool = True, remote: bool = False,
        env: Mapping[str, str] | None = None, without: Sequence[str] = ()) -> Result:
    """`git -C <root> <args>`: the kernel's one git call (#670 item 13), and a Result, never a raise.

    `root` is explicit, never this module's `ROOT` by default: a caller that names no repository cannot
    run git in whatever the working directory is. The commands below pass `ROOT` (`configure()`); the
    other commands pass their own tree. What a failure MEANS stays with the caller: `releasenotes` raises
    on one, `cli.bootstrap` reads one as "no answer", `generated` refuses an empty listing.

    `remote=True` for a call that talks to origin: it carries `remote_auth()`, and only it does.

    `env` is added to the child's environment for this call alone and wins over what the wrapper sets
    (si#873: `support sources` hands a token and `GIT_CONFIG_GLOBAL` to one `submodule update`).

    `without` names variables of this process's environment the call must not see (si#1292: a git hook's
    `GIT_DIR` would answer for another repository than `root`).

    An operation that talks to a remote (`limits.GIT_REMOTE_OPS`) runs under `limits.GIT_REMOTE` whether
    or not it carries the credential (si#654): a hung remote is a hung run either way.

    It also needs no terminal (si#760, decided by Marco 2026-11-18): `terminal=False`, so its limit kills
    the remote helpers it started (si#739), and `GIT_TERMINAL_PROMPT=0`, because a credential prompt from a
    group of its own is stopped (SIGTTIN) until the limit. A missing credential then fails at once, in git's
    own words, and `NO_CREDENTIAL` says the way out. A credential helper and git's own askpass program
    (`GIT_ASKPASS`, `core.askpass`) still answer as before; only the terminal prompt is gone.

    SSH IS ASKED NOTHING EITHER (Marco, 2026-11-18, option 2). ssh asks on /dev/tty itself, which
    `GIT_TERMINAL_PROMPT` does not reach: measured on OpenSSH 10.0, an unknown host key and a key with a
    passphrase and no agent both stopped the operation until its limit. `SSH_ASKPASS=false`, forced by
    `SSH_ASKPASS_REQUIRE=force`, makes ssh ask a program that says no, and it fails at once (`Host key
    verification failed.`, `Permission denied (publickey, ...)`). In the child's environment only; it
    replaces a person's own `SSH_ASKPASS` for these calls. `SSH_ASKPASS_REQUIRE` needs OpenSSH 8.4 or
    newer: an older ssh ignores it, asks on the terminal, and the operation ends at its limit.

    Such an operation is always captured, because the kernel has to read git's words to know a refused
    credential (a refused `pull --rebase` and a conflicting one both exit 1). `capture=False` hands back
    what git said after it ended, instead of while it ran.
    """
    argv = ["git", "-C", str(root), *args]
    kept = {name: value for name, value in os.environ.items() if name not in without} if without else {}
    if not (args and args[0] in limits.GIT_REMOTE_OPS):
        return run(argv, capture=capture, env={**kept, **(env or {})} if without else env, inherit=not without)
    child_env = {**kept, "GIT_TERMINAL_PROMPT": "0", "SSH_ASKPASS": "false", "SSH_ASKPASS_REQUIRE": "force",
                 **(remote_auth() if remote else {}), **(env or {})}
    result = run(argv, env=child_env, timeout=limits.GIT_REMOTE, terminal=False, inherit=not without)
    if not capture:
        sys.stdout.write(result.out)
        sys.stderr.write(result.err)
        sys.stdout.flush()
        sys.stderr.flush()
    if _not_asked(result):
        log.error(NO_CREDENTIAL)
    return result


#: si#1170 decision 8: the token `authenticated` hands every origin call inside it, in place of GITHUB_TOKEN.
_CREDENTIAL: ContextVar[str] = ContextVar("simplon_gitops_credential", default="")


@contextmanager
def authenticated(token: str) -> Iterator[None]:
    """si#1170 decision 8: every origin call inside carries `token` instead of the run's GITHUB_TOKEN - `release tag`
    pushing with the GitHub App token its `token: app` step minted. An empty `token` changes nothing."""
    reset = _CREDENTIAL.set(token)
    try:
        yield
    finally:
        _CREDENTIAL.reset(reset)


def remote_auth() -> dict[str, str]:
    """si#507: the run's GITHUB_TOKEN (or, inside `authenticated`, the token it was given) as an
    `http.<server>/.extraheader` for ONE git call; `{}` without one.

    Every generated job checks out with `persist-credentials: false` (si#622), so `.git/config` holds no token
    for the build and test steps to read, and a command that talks to origin authenticates itself, the way
    actions/checkout would have: `AUTHORIZATION: basic base64(x-access-token:<token>)`, scoped to the
    server's URL (`GITHUB_SERVER_URL`, github.com when unset). Through git's `GIT_CONFIG_*` environment
    (git 2.31) rather than `git -c`, so the token is in the child's environment and not in its argv,
    which any process on the machine can list. Without GITHUB_TOKEN this adds nothing, and git uses
    whatever credential the person or the checkout already gave it - a missing token is not faked.

    The empty value first is git's documented reset of the multi-valued key: a checkout that DID persist
    its credential would otherwise send two `Authorization` headers, its own and this one.
    """
    token = _CREDENTIAL.get() or secrets.read("GITHUB_TOKEN")
    if not token:
        return {}
    server = os.environ.get("GITHUB_SERVER_URL", "") or "https://github.com"
    basic = base64.b64encode(f"x-access-token:{token}".encode()).decode()
    key = f"http.{server.rstrip('/')}/.extraheader"
    at = int(os.environ.get("GIT_CONFIG_COUNT", "0") or "0")
    return {"GIT_CONFIG_COUNT": str(at + 2),
            f"GIT_CONFIG_KEY_{at}": key, f"GIT_CONFIG_VALUE_{at}": "",
            f"GIT_CONFIG_KEY_{at + 1}": key, f"GIT_CONFIG_VALUE_{at + 1}": f"AUTHORIZATION: basic {basic}"}


def _require(tool: str) -> None:
    if shutil.which(tool) is None:
        log.die(f"missing required tool: {tool}")


def require_git() -> None:
    """The tool gate as a PUBLIC name, for a caller outside this module.

    The commands below reach `_require` directly, but `simplon.tasks.release` composes the primitives
    itself and needs the same gate - and `run()` returns a missing binary as a Result whose `not_started`
    only a caller that asks reads (si#653), so without the gate a missing git reads as a git that said no.
    One named entry point beats either a second `shutil.which` or a sibling module reaching for a private.
    """
    _require("git")


# --- pure decision (unit-tested) --------------------------------------------------------------------

def is_release_line(branch: str) -> bool:
    """Whether `branch` is a release line's branch, `release/vX.Y` (si#1170), which outlives its release."""
    return re.fullmatch(r"release/v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)", branch) is not None


def prune_verdict(*, is_main_or_current: bool, in_worktree: bool,
                  is_ancestor: bool, in_merged_prs: bool,
                  prune_unmerged: bool = False, is_release_line: bool = False) -> tuple[str, str]:
    """Decide what to do with a local branch during prune-branches:

    - ("skip", "")            - it is main or the current branch: never touch.
    - ("keep", "release-line") - a release line's branch, `release/vX.Y` (si#1170): its patches are cut from it,
                                and right after vX.Y.0 it is an ancestor of main, which would read as merged.
    - ("keep", "worktree")    - checked out in some worktree (git refuses to delete it anyway).
    - ("delete", "ancestor")  - its tip is an ancestor of origin/main: a normal (fast-forward/merge) merge.
    - ("delete", "pr-merged") - it is the head branch of a MERGED PR: the squash-merge case (NOT an
                                ancestor of main, so only the PR-name check catches it).
    - ("keep", "unmerged")    - none of the above: keep it, because it cannot be PROVEN merged.

    Order matters: skip > worktree > ancestor > pr-merged > the unmerged bucket.

    `prune_unmerged` turns that last bucket into ("delete", "unmerged"). It exists because the bucket
    never empties on its own: a branch whose PR branch was deleted on the remote, or that never had a PR,
    is indistinguishable from work in progress, so finished work accumulates until someone types a raw
    `git branch -D` loop. It is a PARAMETER rather than a second function so the ordering above has one
    definition and one set of tests.

    The three protections above it are deliberately NOT weakened by the flag: they are about correctness,
    not caution. Deleting the current branch or a worktree's branch is something git refuses anyway, and
    a flag that turned those into silent failures would be worse than no flag.
    """
    if is_main_or_current:
        return ("skip", "")
    if is_release_line:
        return ("keep", "release-line")
    if in_worktree:
        return ("keep", "worktree")
    if is_ancestor:
        return ("delete", "ancestor")
    if in_merged_prs:
        return ("delete", "pr-merged")
    return ("delete", "unmerged") if prune_unmerged else ("keep", "unmerged")


def tag_verdict(*, carried_by_main: bool, local_tag_at: str, head: str) -> tuple[str, str]:
    """Decide what `release:tag` may do BEFORE it touches the remote (#32, guard #23):

    - ("refuse", "off-main")  - HEAD is not carried by the remote's default branch. #23's question, and
                               the state nothing stops anyone from tagging today: the release workflow
                               builds whatever the tag points at, so a feature branch would publish.
    - ("refuse", "moved")     - the tag already exists HERE, naming a different commit. Re-pointing it
                               silently would publish something other than the earlier run promised.
    - ("resume", "unpushed")  - the tag is already cut at HEAD. This is the state a REJECTED PUSH leaves
                               behind, and it is neither "nothing to do" nor "done" - which is exactly
                               why it needs a name (#32 acceptance 5). The answer is to push it, not to
                               read it as a release that already happened.
    - ("cut", "")             - no such tag here yet: the ordinary first run.

    Order matters: off-main > moved > resume > cut. The guard is first because a tag an earlier run cut
    on a feature branch is still a tag on a feature branch - resuming it would walk the guard's own
    refusal straight to the remote.

    WHAT IS NOT DECIDED HERE, deliberately: whether the REMOTE already carries the tag. That question is
    the remote's to answer, and #3's whole mechanism rests on it - a tag is unique on the remote,
    whoever pushes first has the number, and the loser is told by `git push` rather than by a reviewer.
    A pre-flight `ls-remote` would move that decision here, where it would be raced anyway (the answer
    can go stale between the check and the push) and where losing would look like this command's opinion
    rather than a fact about the world.

    `release:check` (si#487) does ask origin about the tag, and that is not this pre-flight: it claims no
    free number - the push still does - but tells a dispatch which situation it is in, a tag origin carries
    at this commit (an unfinished release a re-run may finish) or at another (taken).
    """
    if not carried_by_main:
        return ("refuse", "off-main")
    if not local_tag_at:
        return ("cut", "")
    return ("resume", "unpushed") if local_tag_at == head else ("refuse", "moved")


# --- commands ---------------------------------------------------------------------------------------

def commit(message: str) -> int:
    """git add -A + commit -m, a no-op (warn) when the tree is clean."""
    _require("git")
    if not message:
        log.die("commit message must not be empty")
    git(ROOT, "add", "-A")
    if git(ROOT, "diff", "--cached", "--quiet").ok:
        log.warn("nothing to commit (working tree clean)")
        return 0
    if not git(ROOT, "commit", "-m", message, capture=False).ok:
        log.die("git commit failed")
    short = (git(ROOT, "rev-parse", "--short", "HEAD").out or "").strip()
    log.ok(f"committed {short}: {message}")
    return 0


def init_submodules() -> int:
    """`git submodule update --init`: every submodule `.gitmodules` lists, which a fresh worktree or clone needs.
    On a checkout that has them git puts each back on the commit the repository records, so one that stands on a branch
    leaves it; a submodule's own submodules are not initialised. No path is named (si#1387): which submodules there are
    is the product's own, and `.gitmodules` says it. git answers 0 where that file is missing or names none the
    repository records, which would read as "initialised", so both are red here."""
    _require("git")
    if not (ROOT / ".gitmodules").is_file():
        log.error(f"{ROOT} has no .gitmodules, so there is no submodule to initialise; take the command out of the manifest")
        return 1
    listed = git(ROOT, "submodule", "status")
    if not listed.ok:
        log.error(f"git submodule status failed: {listed.err.strip()}")
        return 1
    if not listed.out.strip():
        log.error(f"{ROOT} records no submodule, whatever its .gitmodules says, so there is none to initialise; add one "
                  f"with `git submodule add`, or take the command out of the manifest")
        return 1
    done = git(ROOT, "submodule", "update", "--init")
    if not done.ok:
        log.error(f"git submodule update --init failed: {done.err.strip()}")
    return 0 if done.ok else 1


def default_branch() -> str:
    """The BARE name of the branch `origin/HEAD` points at, falling back to `main`.

    `prune_branches` asks this question, and only it: `release:check` and `release:tag` ask origin through
    `remote_default_branch()` instead (si#659), because this local ref is unset in an actions/checkout clone
    and stale after origin's default branch moves, and both read as `main`. The fallback earns its place: a
    repository whose remote-tracking symbolic ref was never set - `git remote add` + `git push -u`,
    without a clone - has no `origin/HEAD` at all, which is the ordinary state of a repository created
    rather than cloned.
    """
    named = (git(ROOT, "symbolic-ref", "--quiet", "--short", "refs/remotes/origin/HEAD").out or "").strip()
    return named[len("origin/"):] if named.startswith("origin/") else (named or "main")


def push() -> int:
    """git pull --rebase then push (current branch); abort the rebase + die on conflicts."""
    _require("git")
    branch = (git(ROOT, "rev-parse", "--abbrev-ref", "HEAD").out or "").strip()
    if not branch:
        log.die("not a git repository")
    log.info(f"pull --rebase + push ({branch})")
    pulled = git(ROOT, "pull", "--rebase", capture=False)
    if not pulled.ok:
        git(ROOT, "rebase", "--abort")
        if pulled.timed_out:            # `run` has said which call and after how long; it was no conflict
            log.die("pull --rebase got no answer from the remote; nothing was pushed")
        if _not_asked(pulled):          # `git` has said the way out; it was no conflict either (si#760)
            log.die("pull --rebase could not authenticate to the remote; nothing was pushed")
        log.die("pull --rebase failed (conflicts?); resolve them, then re-run the push")
    if not git(ROOT, "push", capture=False).ok:
        log.die("git push failed")
    log.ok(f"pushed {branch}")
    return 0


def _clean_lines(text: str, prefix: str) -> list[str]:
    """The paths `git clean` reports behind `prefix` ("Would remove ", "Removing ", ...)."""
    return [line[len(prefix):] for line in (text or "").splitlines() if line.startswith(prefix)]


def _entries(n: int) -> str:
    return f"{n} entry" if n == 1 else f"{n} entries"


def _git_failed(res: Result, what: str) -> int:
    """rc 1 with git's own words: a `git clean` that failed is never a silent 0 (si#714)."""
    log.error(f"git clean {what} failed (rc {res.rc}): {(res.err or res.out or '').strip()}")
    return 1


def clean(force: bool = False) -> int:
    """si#714: remove every untracked file, ignored ones included (`git clean -dx`); preview unless `force`.

    NESTED REPOSITORIES ARE NEVER TOUCHED: no `-ff`, so a nested checkout or a worktree (`.claude/worktrees/
    agent-*`) survives, and both runs name it as skipped. git names only the nested repositories it meets
    INSIDE a directory it is clearing; one that sits directly in the untracked set it leaves out without a
    word. Those are found by asking git the same dry-run question with `-ff` - the entries it would then
    add that the plain run neither removes nor reaches into are exactly the repositories it skipped. Both
    questions are dry runs; neither removes anything.

    Three verdicts kept apart: a clean checkout ("nothing to remove", rc 0), a preview or a removal (rc 0,
    every entry listed with the count), and a git that fails (rc 1 with git's message).

    DELETING IS THE LAST THING THIS DOES. On the venv route it removes the venv it is running from, so
    after the removal nothing new is imported, only the finished list printed with the already-loaded
    `log`. The next launcher call re-provisions the venv.
    """
    _require("git")
    preview = git(ROOT, "clean", "-ndx")
    if not preview.ok:
        return _git_failed(preview, "-ndx")
    removes = _clean_lines(preview.out, "Would remove ")
    skipped = _clean_lines(preview.out, "Would skip repository ")
    every = git(ROOT, "clean", "-ndx", "-ff")
    if not every.ok:
        return _git_failed(every, "-ndx -ff")
    reached = removes + skipped
    skipped += [e for e in _clean_lines(every.out, "Would remove ")
                if e not in removes and not any(r.startswith(e) for r in reached)]
    skipped.sort()

    if not removes:
        log.ok("nothing to remove: no untracked or ignored files")
        for path in skipped:
            log.info(f"skipped (nested repository): {path}")
        return 0
    if not force:
        for path in removes:
            log.info(f"would remove {path}")
        for path in skipped:
            log.info(f"skipped (nested repository): {path}")
        log.warn(f"preview: {_entries(len(removes))} would be removed (untracked and ignored), nothing "
                 f"was removed. Run again with --force to remove them.")
        return 0

    done = git(ROOT, "clean", "-dx", "-f")
    # Nothing is imported from here on: the venv this runs from may just have gone.
    removed = _clean_lines(done.out, "Removing ")
    for path in removed:
        log.info(f"removed {path}")
    for path in skipped:
        log.info(f"skipped (nested repository): {path}")
    if not done.ok:
        return _git_failed(done, "-dx -f")
    log.ok(f"removed {_entries(len(removed))} (untracked and ignored)")
    return 0


def _pr_heads(state: str) -> set[str] | None:
    """The head-branch names of this repository's pull requests in `state` (merged / open), or None when
    gh is missing or the query failed. None is not the empty set: "no open PR" licenses deleting a
    branch on origin, "could not ask" must not."""
    if shutil.which("gh") is None:
        return None
    res = run(["gh", "pr", "list", "--state", state, "--limit", "300",
               "--json", "headRefName", "-q", ".[].headRefName"], timeout=limits.GH, terminal=False)
    if not res.ok:
        return None
    return {ln.strip() for ln in (res.out or "").splitlines() if ln.strip()}


def _prune_origin_only(*, main: str, cur: str, local: set[str], worktree_branches: set[str],
                       merged_prs: set[str], dry: bool) -> int:
    """`--remote` for the branches that exist ONLY on origin (si#555): a merged branch deleted locally
    after its merge was never reached, because origin was cleaned only beside a local `branch -D`.

    Proven merged only: `--unmerged` does not reach here. An unproven branch on origin may be someone
    else's work, and with no local ref there is no tip to recover it from. A branch that heads an OPEN
    pull request is kept, since deleting it closes the PR; without that list nothing here is deleted.
    Returns how many it deleted, or would delete on a dry run."""
    done = 0
    refs = (git(ROOT, "for-each-ref", "--format=%(refname:short)", "refs/remotes/origin/").out or "")
    candidates = sorted(r[len("origin/"):] for r in refs.split()
                        if r.startswith("origin/") and r not in ("origin", "origin/HEAD")
                        and r[len("origin/"):] not in local)
    if not candidates:
        return 0
    open_prs = _pr_heads("open")
    if open_prs is None:
        log.warn(f"no list of open pull requests from gh; {len(candidates)} branch(es) that exist only "
                 "on origin are left in place (deleting one would close its PR)")
        return 0
    for b in candidates:
        action, reason = prune_verdict(
            is_main_or_current=(b == main or b == cur), is_release_line=is_release_line(b),
            in_worktree=(b in worktree_branches),
            is_ancestor=git(ROOT, "merge-base", "--is-ancestor", f"origin/{b}", f"origin/{main}").ok,
            in_merged_prs=(b in merged_prs),
        )
        if action != "delete" or b in open_prs:
            continue
        why = f"merged into {main}" if reason == "ancestor" else "PR merged"
        if dry:
            log.info(f"would delete origin/{b} ({why}, only on origin)")
            done += 1
        elif git(ROOT, "push", "origin", "--delete", b).ok:
            log.ok(f"deleted origin/{b} ({why}, only on origin)")
            done += 1
        else:
            log.warn(f"could not delete origin/{b}")
    if done and not dry:
        log.ok(f"pruned {done} merged branch(es) that existed only on origin")
    return done


def prune_branches(dry: bool = False, remote: bool = False, unmerged: bool = False) -> int:
    """Delete local branches already merged into main - including SQUASH-merged ones, detected via the
    merged-PR head-branch names (gh). main + the current branch + any worktree-checked-out branch are kept.
    --dry-run previews; --remote also deletes them on origin, and the merged ones that exist only there
    (si#555, `_prune_origin_only`).

    `unmerged` additionally clears the branches that cannot be PROVEN merged (#1136). That bucket never
    empties on its own, so finished work piles up in it. It is reported separately from the provably
    merged ones and each deletion prints its tip sha, because the two carry completely different risk:
    one is bookkeeping, the other may be the last copy of something. The sha makes it recoverable from
    the reflog by whoever realises a minute later."""
    _require("git")
    log.info("fetching + pruning stale remote-tracking refs")
    if not git(ROOT, "fetch", "--prune", "--quiet").ok:
        log.die("git fetch failed")

    main = default_branch()
    cur = (git(ROOT, "rev-parse", "--abbrev-ref", "HEAD").out or "").strip()

    wt = git(ROOT, "worktree", "list", "--porcelain").out or ""
    worktree_branches = {ln[len("branch refs/heads/"):] for ln in wt.splitlines()
                         if ln.startswith("branch refs/heads/")}

    merged = _pr_heads("merged")
    if merged is None:
        log.warn("no merged-PR list from gh; using the ancestor check only (squash-merged branches may be kept)")
    merged_prs: set[str] = merged or set()

    branches = [ln.strip() for ln in (git(ROOT, "for-each-ref", "--format=%(refname:short)",
                                            "refs/heads/").out or "").splitlines() if ln.strip()]
    kept: list[str] = []
    unproven: list[str] = []   # deleted WITHOUT proof of merge (#1136): reported apart from the rest
    deleted_preview = 0        # what a --dry-run WOULD delete, so its summary can say something
    deleted = 0
    for b in branches:
        action, reason = prune_verdict(
            is_main_or_current=(b == main or b == cur), is_release_line=is_release_line(b),
            in_worktree=(b in worktree_branches),
            is_ancestor=git(ROOT, "merge-base", "--is-ancestor", b, f"origin/{main}").ok,
            in_merged_prs=(b in merged_prs),
            prune_unmerged=unmerged,
        )
        if action == "skip":
            continue
        if action == "keep":
            kept.append(b)
            continue
        # The unmerged bucket carries its tip sha, and only it: for a merged branch the sha is noise, for
        # this one it is the difference between "recoverable from the reflog" and "gone".
        if reason == "unmerged":
            tip = (git(ROOT, "rev-parse", "--short", b).out or "").strip()
            why = f"NOT proven merged - tip {tip}"
        else:
            why = f"merged into {main}" if reason == "ancestor" else "PR merged"
        if dry:
            log.info(f"would delete {b} ({why})")
            deleted_preview += 1
            if reason == "unmerged":
                unproven.append(b)
            continue
        if git(ROOT, "branch", "-D", b).ok:
            log.ok(f"deleted {b} ({why})")
            deleted += 1
            if reason == "unmerged":
                unproven.append(b)
            if remote:
                there = git(ROOT, "ls-remote", "--exit-code", "--heads", "origin", b)
                if there.ok:
                    if git(ROOT, "push", "origin", "--delete", b).ok:
                        log.ok(f"deleted origin/{b}")
                    else:
                        log.warn(f"could not delete origin/{b}")
                elif there.rc != 2 or there.timed_out:
                    # 2 is ls-remote's own "no such ref"; anything else is "could not ask" (si#740)
                    log.warn(f"could not ask origin whether {b} is there; origin/{b} left as it is: "
                             f"{there.err.strip()}")
        else:
            log.warn(f"could not delete {b} (left in place)")

    origin_only = 0
    if remote:
        origin_only = _prune_origin_only(main=main, cur=cur, local=set(branches),
                                         worktree_branches=worktree_branches, merged_prs=merged_prs, dry=dry)

    if dry and not deleted_preview and not origin_only and not kept:
        # A dry run that prints nothing cannot be told apart from a dry run that failed to look.
        log.ok("nothing to prune: no local branch besides main and the current one")
    if not dry:
        log.ok(f"pruned {deleted} obsolete local branch(es)")
    if unproven:
        verb = "would delete" if dry else "deleted"
        log.warn(f"{verb} {len(unproven)} branch(es) that could NOT be proven merged (--unmerged): "
                 f"{', '.join(unproven)}")
        log.warn("  recover one with `git branch <name> <tip-sha>` from the lines above, or `git reflog`")
    if kept:
        log.info(f"kept {len(kept)} active/unmerged branch(es):")
        for b in kept:
            print(f"  {b}")
    return 0


# --- the gh token's scopes --------------------------------------------------------------------------
#
# `gh auth login` requests gist, read:org, repo and workflow - never the package scopes GHCR needs, so
# the first publish from a fresh login fails at the REGISTRY with "permission_denied" and reads like a
# problem with the package rather than with the token. Reading and refreshing them is a git-host chore,
# which is why it lives beside the other gh wrappers; WHICH scopes are wanted is the caller's business
# (simplon.tasks.vcs takes them from githubpackages).

_SCOPE_LINE = re.compile(r"Token scopes:\s*(.+)")


def parse_scopes(status_text: str) -> tuple[str, ...]:
    """The scopes named on `gh auth status`' "Token scopes:" line, in order. Pure.

    An empty tuple when there is no such line: nobody logged in is a state to report, not to crash on.
    """
    match = _SCOPE_LINE.search(status_text)
    if match is None:
        return ()
    return tuple(part.strip().strip("'\"") for part in match.group(1).split(",") if part.strip())


def gh_scopes(host: str = "github.com") -> tuple[str, ...]:
    """The scopes the stored gh token actually carries."""
    _require("gh")
    result = run(["gh", "auth", "status", "-h", host], timeout=limits.GH, terminal=False)
    if result.timed_out or result.not_started:
        # Could not ask (si#740): `()` would read as "no scopes" and start the interactive refresh.
        log.die(f"could not read the gh token's scopes: {result.err.strip()}")
    return parse_scopes(f"{result.out}\n{result.err}")


def refresh_scopes(scopes: Sequence[str], host: str = "github.com") -> int:
    """Ask gh to re-authorise its token WITH `scopes` added; 0 on success.

    Interactive by nature - gh opens a browser and waits for a one-time code - so a caller without a
    terminal must not reach this. capture=False for the same reason: the code has to be visible.
    """
    _require("gh")
    log.info(f"refreshing the gh token with: {', '.join(scopes)}")
    return 0 if run(["gh", "auth", "refresh", "-h", host, "-s", ",".join(scopes)],
                    capture=False).ok else 1


# --- the release tag (#32; the guard it carries is #23) ---------------------------------------------
#
# Silent by design - see this module's head. `simplon.tasks.release` composes them and owns every word
# printed about the outcome, because the outcome is a composite of what these each answer separately.

def head_commit() -> str:
    """The full sha of HEAD, or "" when this is not a git repository (or has no commit yet)."""
    result = git(ROOT, "rev-parse", "--verify", "--quiet", "HEAD")
    return (result.out or "").strip() if result.ok else ""


def describe(commit: str) -> str:
    """`<short sha> ("<subject>")` for a commit, or the bare ref when git cannot resolve it.

    Both messages that report a refusal print two commits against each other, and a bare sha pair does
    not let a human see which is which - the subject line is what makes "this is my feature commit" and
    "this is what main carries" tell themselves apart (#23's third open question).
    """
    result = git(ROOT, "log", "-1", "--format=%h (%s)", commit)
    return (result.out or "").strip() if result.ok else commit


def current_branch() -> str:
    """The branch name HEAD is on, or "HEAD" on a detached checkout - git's own word for it."""
    return (git(ROOT, "rev-parse", "--abbrev-ref", "HEAD").out or "").strip()


def origin_url() -> str:
    """`remote.origin.url` as git has it, or "" when there is no origin."""
    result = git(ROOT, "config", "--get", "remote.origin.url")
    return (result.out or "").strip() if result.ok else ""


def ref_exists(ref: str) -> bool:
    """Whether `ref` resolves here. Used on `origin/<branch>`, where the distinction matters: a ref that
    does not exist is not an ancestor of anything, so without this check a repository with no remote
    would be diagnosed as a feature branch."""
    return git(ROOT, "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}").ok


def ref_commit(ref: str) -> str:
    """The commit `ref` names here (`origin/main`, say), or "" when it does not resolve (si#1075)."""
    result = git(ROOT, "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}")
    return (result.out or "").strip() if result.ok else ""


def valid_tag_name(name: str) -> bool:
    """Whether git itself would accept `name` as a tag - `git check-ref-format`, not a convention.

    `release:tag` validates nothing beyond this. WHICH tags publish is the product's own statement, made
    in its release workflow and in its setuptools-scm configuration; a kernel that enforced a shape on
    every tag would be imposing simplon's convention on every product. The dispatch release is the one
    place a shape is fixed (`release:check`, vX.Y.Z, si#463 D3), and only a product that declares
    `workflows: release:` meets it.
    """
    return bool(name) and git(ROOT, "check-ref-format", f"refs/tags/{name}").ok


def tag_commit(name: str) -> str:
    """The commit a LOCAL tag names, or "" when there is no such tag.

    `^{commit}` peels an annotated tag to the commit it points at, so an annotated and a lightweight tag
    on the same commit compare equal - the verdict is about which commit is being released, not about
    which of the two shapes somebody used.
    """
    result = git(ROOT, "rev-parse", "--verify", "--quiet", f"refs/tags/{name}^{{commit}}")
    return (result.out or "").strip() if result.ok else ""


def tags_at(commit: str) -> list[str] | None:
    """The LOCAL tags pointing at `commit` (`git tag --points-at`), sorted; `[]` when there are none, and
    None when git could not list them - which is not "none there" (final review of si#487)."""
    result = git(ROOT, "tag", "--points-at", commit)
    return sorted((result.out or "").split()) if result.ok else None


def remote_default_branch() -> str | None:
    """The branch origin's HEAD names, ASKED OF ORIGIN (`git ls-remote --symref origin HEAD`); None when origin
    could not be asked or names none.

    Not `default_branch()`, whose `origin/HEAD` a checkout made the way actions/checkout makes one does not
    have (measured on git 2.47 by the final review of si#487): there it falls back to `main`, and a product
    whose default branch is `master` would be told to start its release from a branch it does not have."""
    result = git(ROOT, "ls-remote", "--symref", "origin", "HEAD", remote=True)
    if not result.ok:
        return None
    for line in (result.out or "").splitlines():
        ref, _, name = line.partition("\t")
        if name == "HEAD" and ref.startswith("ref: refs/heads/"):
            return ref[len("ref: refs/heads/"):]
    return None


def carried_by(commit: str, ref: str) -> bool:
    """Whether `ref` contains `commit` - `git merge-base --is-ancestor`, the expression #23 named.

    Note what this is NOT: a check that the tag matches a file. It asks whether the version being cut is
    built from a commit the default branch carries, which is the same question netctl has asked of its
    container images since #1088.
    """
    return git(ROOT, "merge-base", "--is-ancestor", commit, ref).ok


def is_ancestor(commit: str, ref: str) -> bool | None:
    """`git merge-base --is-ancestor commit ref` with git's three answers kept apart: rc 0 yes, rc 1 no, None for
    anything else - a question git could not answer is no "no" (si#1225). `carried_by` reads it as a bool for the
    callers whose either answer refuses."""
    result = git(ROOT, "merge-base", "--is-ancestor", commit, ref)
    if result.rc in (0, 1) and not result.timed_out and not result.not_started:
        return result.rc == 0
    return None


#: si#1251: where GitHub keeps a repository's workflows, which it refuses a token without `workflows` to change.
WORKFLOWS_DIRECTORY = ".github/workflows"


def workflows_differing(commit: str, ref: str) -> list[str] | None:
    """The files under `.github/workflows` in which `commit` and `ref` differ (`git diff --name-only`), sorted; `[]`
    when none do, and None when git could not answer - which is not "none differ" (si#1251). The question of the
    release job's commit step (`releasepipeline._commit_script`), asked here for a rehearsal of `release:tag`."""
    result = git(ROOT, "diff", "--name-only", "-z", commit, ref, "--", WORKFLOWS_DIRECTORY)
    return sorted(name for name in (result.out or "").split("\0") if name) if result.ok else None


def ref_present(ref: str) -> bool | None:
    """Whether `ref` resolves here, with git's three answers kept apart (si#1225): rc 0 yes, rc 1 no (`--quiet`
    says nothing for a ref that is not there), None for anything else - a git that could not look is no "absent"."""
    result = git(ROOT, "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}")
    if result.rc in (0, 1) and not result.timed_out and not result.not_started:
        return result.rc == 0
    return None


def cherry(upstream: str, head: str, limit: str) -> list[tuple[str, str]] | None:
    """si#1225: `git cherry upstream head limit` - each non-merge commit of `limit..head` that `upstream` does not
    carry, with its mark: `-` when `upstream` has a patch-equivalent, `+` when it has none. None when git failed or
    listed a mark that is neither. An EMPTY list is an answer, not a failure: every commit there is a merge or one
    `upstream` carries (a pull request that merged main into the line, say)."""
    result = git(ROOT, "cherry", upstream, head, limit)
    if not result.ok:
        return None
    listed = [line.split() for line in (result.out or "").splitlines() if line.strip()]
    if any(len(entry) != 2 or entry[0] not in ("+", "-") for entry in listed):
        return None
    return [(mark, commit) for mark, commit in listed]


#: `git cherry-pick -x`'s trailer, which names the commit picked.
PICKED_FROM = re.compile(r"^\(cherry picked from commit ([0-9a-f]{40})\)$", re.MULTILINE)


def picked_from(commit: str) -> list[str] | None:
    """si#1225: the commits `commit`'s message names in `cherry-pick -x` trailers, or None when git could not read
    the message."""
    result = git(ROOT, "log", "-1", "--format=%B", commit)
    return PICKED_FROM.findall(result.out or "") if result.ok else None


def fetch_branches() -> bool:
    """Refresh the remote-tracking branches - and NOT the tags.

    `--no-tags` is load-bearing rather than tidy. A plain fetch brings down every tag reachable from
    what it fetched, so a rival's tag would land here as a LOCAL tag, and the collision would then be
    refused by `git tag` ("already exists") instead of by the remote. That is precisely the pre-flight
    check #32's acceptance 3 forbids, arrived at by accident - the remote must be what says no.

    The refresh itself is worth having because the guard judges against `origin/<branch>`: a stale one
    can only make the guard refuse a commit main really does carry (a false red, annoying), never let
    an off-main commit through (a false green, the thing being guarded against). A failure to reach the
    remote is therefore reported and survivable, not fatal.
    """
    return git(ROOT, "fetch", "--quiet", "--no-tags", "origin", remote=True).ok


def create_tag(name: str) -> bool:
    """Cut a LIGHTWEIGHT tag at HEAD.

    Lightweight because that is what `git tag vX.Y.Z` - the two-command route this command replaces, and
    the one the README documents - produces, and what every tag in this repository already is. The
    command and the hand-typed route have to be the same act; a command that produced a different KIND
    of object would make "the freedom is two typed git commands" quietly untrue.
    """
    return git(ROOT, "tag", name).ok


def push_tag(name: str, *, branch: str = "") -> Result:
    """`git push origin <tag>` - ONE tag, named.

    NEVER `--tags`, and the difference is not cosmetic: `--tags` pushes every local tag, including
    whatever somebody cut to try something out. Measured in this repository: 14 local tags, none
    missing from origin, so today it is harmless - and a `--dry-run --tags` in a scratch pair with two
    stray tags offers both of them to the remote. The blast radius is a property of the flag, not of
    today's tag list.

    Captured rather than streamed, unlike the branch `push` above, because the caller must both SHOW
    what git said and read WHY it said it - a rejection because the number is taken needs different
    advice from a rejection because the network is down, and one message for both would say nothing.

    si#1170: with `branch`, the tag and `refs/heads/<branch>` at the tag's commit in ONE `--atomic` push, so origin
    takes both or neither (vX.Y.0 and its line's branch `release/vX.Y`).
    """
    if branch:
        return git(ROOT, "push", "--atomic", "origin", f"refs/tags/{name}",
                   f"refs/tags/{name}^{{commit}}:refs/heads/{branch}", remote=True)
    return git(ROOT, "push", "origin", f"refs/tags/{name}", remote=True)


def push_branch(name: str, *, force: bool = False) -> Result:
    """`git push [--force] origin refs/heads/<name>` - ONE branch, named, authenticated by `remote_auth()`.

    si#622: a generated checkout persists no credential, so a job that pushes a branch it made (simplon's
    `image` job pushes its pin branch) hands git the token itself, the way `push_tag` does. Named in full
    (`refs/heads/`) so a tag of the same name cannot be what is pushed. Captured, like `push_tag`, so the
    caller shows what git said.
    """
    return git(ROOT, "push", *(["--force"] if force else []), "origin", f"refs/heads/{name}", remote=True)


def remote_branch_commit(name: str) -> str | None:
    """What `origin` has under `refs/heads/<name>`, asked of the REMOTE (si#1170): a sha, `""` for no such branch,
    None when origin could not be asked - the three answers of `remote_tag_commit`, for the same reason."""
    result = git(ROOT, "ls-remote", "--heads", "origin", f"refs/heads/{name}", remote=True)
    if not result.ok:
        return None
    for line in (result.out or "").splitlines():
        sha, _, ref = line.partition("\t")
        if ref == f"refs/heads/{name}":
            return sha
    return ""


def remote_tags() -> list[str] | None:
    """Every tag name `origin` carries, asked of the REMOTE (`ls-remote --tags --refs`, so no peeled `^{}` lines), or
    None when origin could not be asked - which is not "no tags" (si#1193)."""
    result = git(ROOT, "ls-remote", "--tags", "--refs", "origin", remote=True)
    if not result.ok:
        return None
    return [ref.strip().removeprefix("refs/tags/") for _, _, ref in
            (line.partition("\t") for line in (result.out or "").splitlines()) if ref.strip()]


def remote_tag_commit(name: str) -> str | None:
    """What `origin` has under this tag, asked of the REMOTE. THREE answers, not two:

      - a commit sha - origin carries the tag, there;
      - `""`         - origin was asked and has no such tag;
      - `None`       - origin could not be asked at all (no remote, no network, no permission).

    The third is not pedantry. Both callers change their mind on it: a read-back that cannot reach the
    remote has not verified anything, and a diagnosis that treats "could not ask" as "origin does not
    have it" would tell somebody a rival's tag is their own leftover. Measured: `ls-remote` exits 0 with
    empty output for a tag that is absent, and 128 when it cannot reach the remote, so `result.ok` is
    exactly this distinction.

    The read-back after the push exists for the reason `release:image` states about its own: a push
    nobody verifies is the same defect as a report nobody reads, and this project has shipped that
    twice. `ls-remote` talks to the remote over the wire and keeps no local store, so it cannot answer
    out of a cache the way a local ref could.

    The peeled `^{}` line wins where there is one: an annotated tag's own line carries the tag OBJECT's
    id, and comparing that with a commit would report a mismatch for a tag that is perfectly correct.
    """
    result = git(ROOT, "ls-remote", "--tags", "origin", f"refs/tags/{name}", remote=True)
    if not result.ok:
        return None
    found = ""
    for line in (result.out or "").splitlines():
        sha, _, ref = line.partition("\t")
        if ref.strip() == f"refs/tags/{name}^{{}}":
            return sha.strip()
        if ref.strip() == f"refs/tags/{name}":
            found = sha.strip()
    return found
