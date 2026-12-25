"""`test:stale-branch` - does this branch delete or rewind work the default branch already holds? (si#678)

Moved here from netctl's `orchestrator/staleguard.py` (netctl#1737, netctl#1760), which needed no product
knowledge. Two incidents, one family: netctl PR #1716 removed two merged features it had never seen, and the
removal was SELF-CONSISTENT - views, routes, nav entries and their tests went out together - so every check
measured a tree that agreed with itself and passed. netctl PR #1752 carried a submodule pointer backwards,
which no file check can see: a gitlink is a MODIFIED entry of mode 160000, never a deletion.

TWO QUESTIONS, BOTH ASKED OF HISTORY, which a branch cannot rewrite (a counter in the tree can be edited in the
same commit as the thing it guards, and in #1716 it was):

  1. For every file the branch deletes since the fork point, which commit on the default branch last
     touched it? When that commit is not an ancestor of the fork point, the branch deletes work it never saw.
     A file the default branch never had was created and deleted inside the branch, and is nobody else's.
  2. For every submodule whose pointer differs between the default branch and HEAD, is the branch's commit an
     ANCESTOR of the default branch's, asked inside the submodule? Then the branch rewinds it. Compared with
     the default branch's CURRENT pointer, not the fork point's: the question is where a run from this
     branch leaves the pointer, and a branch that rewinds on its own never touches the default's history.

THE BASE is the branch origin names as its default (`gitops.remote_default_branch`, si#659), fetched first.
Not a hard-coded `main` (Marco, 2026-12-08).

THREE OUTCOMES, each with its own verdict line: STALE (rc 1, every offender named with its commits), FRESH
(rc 0, both questions answered and nothing found), and COULD NOT TELL (rc 1). The last is the one netctl's
guard lacked: it answered a shallow clone and an uninitialised submodule with rc 0 after printing a warning,
which is a guard that cannot fail. Here a shallow clone, a missing fork point, a fetch that failed, an origin
that names no default branch, any git call that failed and a moved submodule whose objects are absent are no
verdict, and no verdict is never green. The rc stays one bit, as `simplon.kernel.verdict` argues: the line
says which red it is.

Committed history only, as netctl's guard: what the work tree holds uncommitted is not asked about.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from simplon.kernel import log
from simplon.kernel.run import Result
from simplon.manifest import context
from simplon.tasks import gitops

STALE, FRESH, COULD_NOT_TELL = "STALE", "FRESH", "COULD NOT TELL"

#: A gitlink, git's mode for a submodule pointer.
_GITLINK = "160000"


@dataclass
class Reading:
    """What the two questions found. `deleted` holds (path, the default branch's last commit to it, with its
    subject);
    `rewound` holds (path, the branch's commit, the default branch's commit); `unknown` holds why a part of
    the question had no answer."""

    base: str = ""
    deleted: list[tuple[str, str]] = field(default_factory=list)
    rewound: list[tuple[str, str, str]] = field(default_factory=list)
    unknown: list[str] = field(default_factory=list)

    @property
    def verdict(self) -> str:
        if self.deleted or self.rewound:
            return STALE
        return COULD_NOT_TELL if self.unknown else FRESH


def _why(result: Result) -> str:
    """What git said about a failure, on one line."""
    said = " ".join(line.strip() for line in (result.err or result.out or "").splitlines() if line.strip())
    return said or f"exit {result.rc}"


def _gitlink_moves(raw: str) -> list[tuple[str, str, str]]:
    """The submodules `git diff --raw -z --no-abbrev <default> HEAD` reports as MOVED: (path, ours, theirs).

    A `-z` record is `:<mode a> <mode b> <sha a> <sha b> <status>` NUL `<path>` NUL. A submodule added or
    removed carries mode 000000 on one side and is not a rollback; only a move (M, 160000 on both sides) is.
    """
    fields = raw.split("\0")
    moved = []
    for meta, path in zip(fields[0::2], fields[1::2]):
        parts = meta.split()
        if len(parts) == 5 and parts[0] == f":{_GITLINK}" and parts[1] == _GITLINK and parts[4] == "M":
            moved.append((path, parts[3], parts[2]))
    return moved


def _is_ancestor(root: Path, a: str, b: str) -> bool | None:
    """`git merge-base --is-ancestor a b` with git's three answers kept apart: rc 0 yes, rc 1 no, anything
    else (128 for a missing object) None - the question could not be asked, which is not a No."""
    result = gitops.git(root, "merge-base", "--is-ancestor", a, b)
    if result.rc in (0, 1) and not result.timed_out and not result.not_started:
        return result.rc == 0
    return None


def _moved_backwards(sub: Path, path: str, ours: str, theirs: str) -> tuple[bool | None, str]:
    """Whether the submodule at `sub` points at an ancestor of the default branch's commit, asked inside it,
    or None and why it could not be asked.

    A commit missing here is fetched from the submodule's own origin once, then asked again: a checkout that
    is merely behind holds the branch's pointer and not the default branch's newer one, and that is the
    ordinary case rather than a broken one. The superproject's own fetch does not recurse for it, so a
    submodule that cannot be fetched costs only its own answer, not the deletions'. A shallow submodule is
    no answer either, for the superproject's reason.
    """
    if not (sub / ".git").exists():
        return None, (f"is not initialised, so whether it moved backwards was not asked. "
                      f"`git submodule update --init {path}`")
    shallow = gitops.git(sub, "rev-parse", "--is-shallow-repository")
    if not shallow.ok or shallow.out.strip() != "false":
        return None, (f"its clone is shallow (or could not be read: {_why(shallow)}), so its history is not "
                      f"all here. `git -C {path} fetch --unshallow`")
    back = _is_ancestor(sub, ours, theirs)
    if back is not None:
        return back, ""
    fetched = gitops.git(sub, "fetch", "--quiet", "--no-tags", "origin", remote=True)
    back = _is_ancestor(sub, ours, theirs) if fetched.ok else None
    if back is not None:
        return back, ""
    why = _why(fetched) if not fetched.ok else "its origin does not carry it either"
    return None, (f"one of the two commits is not in it, and fetching the submodule did not bring it ({why}). "
                  f"`git -C {path} fetch`, or check its origin")


def read(root: Path) -> Reading:
    """Ask both questions of HEAD in `root` against origin's default branch."""
    reading = Reading()
    shallow = gitops.git(root, "rev-parse", "--is-shallow-repository")
    if not shallow.ok:
        reading.unknown.append(f"{root} is not a git checkout git can read ({_why(shallow)})")
        return reading
    if shallow.out.strip() == "true":
        reading.unknown.append("this is a shallow clone, so the fork point and the default branch's history "
                               "are not all here. Fetch the whole history (`git fetch --unshallow`, or "
                               "`fetch-depth: 0` in actions/checkout)")
        return reading
    gitops.configure(root)
    branch = gitops.remote_default_branch()
    if branch is None:
        reading.unknown.append("origin could not be asked which branch is its default, so there is no base "
                               "to compare with. Check the remote and the network")
        return reading
    reading.base = base_ref = f"origin/{branch}"
    fetched = gitops.git(root, "fetch", "--quiet", "--no-tags", "--no-recurse-submodules", "origin",
                         f"+refs/heads/{branch}:refs/remotes/{base_ref}", remote=True)
    if not fetched.ok:
        reading.unknown.append(f"origin's {branch} could not be fetched ({_why(fetched)}), and a stale "
                               f"{base_ref} would answer for a history that has moved on. Check the remote "
                               f"and the network")
        return reading
    fork = gitops.git(root, "merge-base", base_ref, "HEAD")
    if not fork.ok or not fork.out.strip():
        reading.unknown.append(f"HEAD has no fork point with {base_ref} ({_why(fork)}): it shares no history "
                               f"with the default branch, so nothing can be said about what it removes")
        return reading
    fork_point = fork.out.strip()

    deletions = gitops.git(root, "diff", "--find-renames", "--diff-filter=D", "--name-only", "-z",
                           fork_point, "HEAD")
    if not deletions.ok:
        reading.unknown.append(f"the files this branch deletes could not be listed ({_why(deletions)})")
    for path in filter(None, deletions.out.split("\0") if deletions.ok else []):
        last = gitops.git(root, "log", "-1", "--format=%H", base_ref, "--", f":(literal){path}")
        if not last.ok:
            reading.unknown.append(f"{path}: {base_ref}'s history of it could not be read ({_why(last)})")
            continue
        if not last.out.strip():
            continue
        seen = _is_ancestor(root, last.out.strip(), fork_point)
        if seen is None:
            reading.unknown.append(f"{path}: whether the branch saw {last.out.strip()} could not be asked")
        elif not seen:
            named = gitops.git(root, "log", "-1", "--format=%H (%s)", last.out.strip())
            reading.deleted.append((path, named.out.strip() if named.ok else last.out.strip()))

    # `--ignore-submodules=none`: a `submodule.<name>.ignore = all` (in .gitmodules or .git/config) or a
    # `diff.ignoreSubmodules` hides a moved gitlink from this diff, and its empty answer would read as "no
    # submodule moved" - a rewind passed as FRESH.
    raw = gitops.git(root, "diff", "--raw", "-z", "--no-abbrev", "--no-renames", "--ignore-submodules=none",
                     base_ref, "HEAD")
    if not raw.ok:
        reading.unknown.append(f"the submodule pointers could not be compared ({_why(raw)})")
    for path, ours, theirs in _gitlink_moves(raw.out) if raw.ok else []:
        back, why = _moved_backwards(root / path, path, ours, theirs)
        if back is None:
            reading.unknown.append(f"the submodule {path} moved ({ours[:12]} here, {theirs[:12]} on {base_ref}) "
                                   f"and {why}")
        elif back:
            reading.rewound.append((path, ours, theirs))
    return reading


def report(reading: Reading) -> int:
    """Print the reading, ending in its verdict line, and return its rc: 0 only for FRESH."""
    base = reading.base or "the default branch"
    for path, last in reading.deleted:
        log.error(f"  deletes {path}, which {base} changed after the fork in {last}")
    for path, ours, theirs in reading.rewound:
        log.error(f"  points the submodule {path} at {ours[:12]}, an ancestor of {base}'s {theirs[:12]}")
    for why in reading.unknown:
        (log.warn if reading.verdict == STALE else log.error)(f"  could not tell: {why}")
    verdict = reading.verdict
    if verdict == STALE:
        log.error(f"test:stale-branch: {STALE} against {base}: this branch removes or rewinds work {base} "
                  f"holds and the branch never saw. Rebase onto {base}, then check the removals above are "
                  f"still intended")
        return 1
    if verdict == COULD_NOT_TELL:
        log.error(f"test:stale-branch: {COULD_NOT_TELL} against {base}: the branch was NOT checked, and that "
                  f"is not green")
        return 1
    log.ok(f"test:stale-branch: {FRESH} against {base}: no deletion of work it did not see, no submodule "
           f"moved backwards")
    return 0


def check() -> int:
    """Fail if HEAD deletes a file origin's default branch changed after the fork, rewinds a submodule
    pointer, or cannot be checked."""
    gitops.require_git()
    return report(read(context.current().root))
