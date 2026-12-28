"""`release:pin-pr` (si#916, Marco 2026-12-08, decision 4): the pull request that moves a product's pin to the
image `release:image` just published. PUBLISH FIRST, PIN AFTERWARDS (si#313): a pin naming an image that is not
in the registry would send every machine that follows it to a failure, so this runs after the push, on the
record the push wrote of what the registry serves.

WHAT IT DOES, in order, each step red with the way out when it fails:
1. reads the reference and digest from `release:image`'s record; a rehearsal's record pins nothing;
2. runs the product's repin command, with the reference and the digest appended, in a worktree of origin's base branch on
   `pin/<image>-<tag>` (named HERE, from the record and the tag). Its exit code says whether it worked; the TREE says
   whether anything changed. An unchanged tree is "already pinned": said, green, and no pull request;
3. hands the change to `changepr.propose`, which pushes it, dispatches the CI workflow on it and opens the pull request.

It replaces simplon's own `push-pin` and the two `run:` steps around it in the hand-written `image` job.
"""
from __future__ import annotations

import json
import shlex
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from simplon.kernel import log
from simplon.kernel.run import run
from simplon.manifest import artifactsection, context
from simplon.manifest.context import TaskRefused
from simplon.model import artifactschema
from simplon.tasks import changepr
from simplon.tasks import release as release_rules

COORDINATE = "release:pin-pr"
ARTIFACTS = "artifacts"
#: The repin command edits a file or two; one that hangs is no verdict.
REPIN_TIMEOUT_S = 300


def open_pr(record: str = "", repin: Sequence[str] | str = (), tag: str = "", workflow: str = "",
            base: str = "", dry_run: bool = False) -> int:
    """Move the pin to the image `record` names on `pin/<image>-<tag>` and open its pull request. 0, or 1 after
    saying why."""
    ctx = context.current()
    path = ctx.root / str(_entry(ctx.manifest_data(), record, "record", artifactschema.PushedEntry).path)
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

    def repinned(tree: Path) -> changepr.Change:
        done = run([*argv, ref, digest], cwd=str(tree), timeout=REPIN_TIMEOUT_S, terminal=False)
        for said in (done.out, done.err):
            if said.strip():
                print(said.rstrip(), flush=True)
        if not done.ok:
            raise TaskRefused(f"`{shlex.join(argv)}` failed (rc {done.rc}; what it said is above), so the pin was not "
                              f"moved to {ref}")
        return changepr.Change(f"Pin {ref}", f"Published and read back by release run {changepr.run_id()}: "
                               f"`{ref}@{digest}`. This moves the product's pin to it (publish first, pin afterwards).",
                               f"origin/{base} already pins {ref}")
    return changepr.propose(ctx.root, branch, repinned, base=base, workflow=workflow)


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
