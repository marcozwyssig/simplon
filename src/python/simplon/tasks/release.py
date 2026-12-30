"""`release:tag` - cut the release tag and push it (#32), carrying the release guard of #23.

WHY THIS IS A COMMAND AT ALL. Cutting a release here is two git commands typed by hand, and the README
describes them rather than offering them. That is the one step of the loop simplon does not hold, in a
kernel whose whole argument is that a delivery step declared once beats the same step retyped per
product. Nothing about the MECHANICS changes: the tag still IS the version, `pyproject.toml` still
declares `dynamic = ["version"]`, setuptools-scm still derives the number from the tag, and there is
still no number anywhere to edit first. What changes is that the act has a name, and therefore a place
to put a guard.

WHY THE GUARD LIVES HERE AND NOT IN THE WORKFLOW (#23, and its own comment says so). setuptools-scm
guarantees that a version names ONE commit; it does not guarantee that the commit is one `main` carries,
so a tag on a feature branch publishes without complaint today. A guard in `release.yml` would be
correct and bypassable: `git tag && git push` is a local act, it never runs a workflow step, and it is
the route everybody uses right now. Inside this command the guard sits on the path both routes take -
the only place where "the command everybody types" and "the thing that gets published" are the same
event. The hand-typed route still exists and still works, deliberately: it is the escape hatch, and it
is a better one than a flag, because a person typing raw git has decided something, whereas a flag gets
set once in a script and is never seen again. #23 asked for the exception to be LOUD rather than a
condition someone sets quietly; two typed git commands are as loud as an exception gets.

WHAT THE GUARD DOES NOT DO, and this is the line #32 draws twice. It does not ask the remote whether the
tag is free. A tag is unique on the remote, whoever pushes first owns the number, and the loser is told
by `git push` - that is #3's mechanism, it cost three collisions in one day to arrive at, and a
pre-flight check would replace a fact about the world with this command's opinion of it, raced anyway
between the asking and the pushing. The push IS the claim. (`check` below asks origin about the tag too,
and claims nothing: it tells "unfinished at this commit" from "taken at another", si#487.) So the collision arrives here as a REJECTION,
and this module's job is to say what that rejection left behind.

WHICH IS THE STATE THAT HAD NO NAME. A rejected push leaves the tag cut locally and unpublished: not
"nothing happened", not "released". Left unsaid, the next run reads `git tag` failing with "already
exists" as proof that the release went out. `gitops.tag_verdict` names it `("resume", "unpushed")`, and
every failure path below says in as many words whether the tag is still there and how to get rid of it.

`git push origin <tag>`, never `git push --tags`. `--tags` offers EVERY local tag to the remote,
including whatever somebody cut to try something out; measured here, a repository with two stray tags
offers both. Today's tag list makes it harmless and the flag makes it structural.
"""
from __future__ import annotations

import os
import re

from simplon.adapters import github
from simplon.manifest import context, launcherenv
from simplon.manifest import load as manifest_load
from simplon.manifest.load import MAIN_QUEUE_SINGLE
from simplon.kernel import log, secrets
from simplon.tasks import gitops, workflowgen

#: The dispatch release's version, fixed in the kernel with no manifest key (Marco, si#463 D3): `vX.Y.Z`, no
#: leading zero, no suffix. `release:check` is the only refusal built on it, so only a product with
#: `workflows: release:` meets it; `release:tag` keeps git's own rule and nothing more. It is also the one
#: answer to "is this tag a release version" for every other reader (si#660): `releasenotes.version_of`
#: and `release:pin-pr` (si#916) ask it rather than carrying a looser regex of their own.
VERSION = re.compile(r"v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)")


#: si#1193: the derived release job's decision, handed to a step that publishes a versioned thing beside a "latest"
#: pointer (`releasepipeline.HANDS_NEWEST`): `true` when the version is the highest release version on origin,
#: `false` when it is not. `newest` reads it.
NEWEST_ENV = "RELEASE_NEWEST"
#: The commands whose `also:` names tags every release moves (si#994, si#1163). They are handed `NEWEST_ENV` only where a
#: command sets `also:`: under its version alone, a publish moves no pointer.
TAKES_ALSO: tuple[str, ...] = manifest_load.TAKES_ALSO


#: si#1170 (Marco, 2026-12-13, binding for every product, no manifest key): a release LINE `vX.Y` has a branch of
#: its own, `release/vX.Y`. vX.Y.0 is cut from a commit the default branch carries, and its tag push creates the
#: branch at that commit; every patch vX.Y.Z (Z > 0) is cut from a commit that branch carries, its fixes picked
#: onto it. The branch outlives the release. The branch's name is the kernel's, as the version's spelling is.
LINE_PREFIX = "release/"


#: si#1225: the ways out of a patch dispatch whose commit its line's branch does not carry, each decided by real
#: questions to git:
#: - it descends from the line's tip and the default branch carries it (a fix merged to main after the line's last
#:   release): fast-forward;
#: - it descends, the default branch does not carry it, and every non-merge commit between the line's tip and it is a
#:   pick of a commit the default branch carries (the head of a cherry-pick pull request against the line): land it on
#:   the line. A commit is a pick when `git cherry` finds a patch-equivalent on the default branch (`-`), or when its
#:   message carries a `cherry-pick -x` trailer naming a commit the default branch carries;
#: - it descends and some commit there is neither (an unmerged feature commit): merge it first. A LIMIT: a pick made
#:   WITHOUT `-x` onto context that drifted near the fix, or resolved through a conflict, or squashing several commits
#:   into one, is patch-equivalent to nothing on the default branch and falls here too;
#: - it descends and `git cherry` judges no commit there, because each is a merge or one the default branch carries
#:   (a pull request that merged main into the line): both ways are named, `ONLY_MERGES`;
#: - it does not descend (the line moved on by a pick of its own): cherry-pick, with `-x`.
#: Said by `check` and by the release job's commit step (`releasepipeline._commit_script`, with shell variables for
#: `{line}`, `{sha}` and `{main}`), quoted by how/releasing.md.
FAST_FORWARD = ("fast-forward {line} to {sha}: git push origin {sha}:refs/heads/{line}; ci.yml runs on the push; "
                "dispatch again")
LAND_PICKS = ("land {sha} on {line}: merge its pull request against {line}, or git push origin {sha}:refs/heads/{line} "
              "(a fast-forward of the line); ci.yml runs on the push; dispatch again")
MERGE_FIRST = ("merge {sha} to {main} first, through a pull request against {main}; then fast-forward {line} to the "
               "commit {main} carries it as: git push origin <that commit>:refs/heads/{line}; ci.yml runs on the "
               "push; dispatch again")
CHERRY_PICK = ("cherry-pick {sha} onto {line} with git cherry-pick -x {sha} (a pull request against {line} or a push "
               "to it), let ci.yml go green there, and dispatch again with the picked commit")
ONLY_MERGES = ("if those merges add nothing of their own, " + LAND_PICKS + "; otherwise, " + MERGE_FIRST)


def _unanswered(question: str, head: str, tag: str, *, way: bool,
                asked: str = "git merge-base --is-ancestor") -> int:
    """si#1225: a question git answered neither yes nor no - red, and read as neither. `way` when the question was
    only which way out to name, as the commit step says it."""
    log.error(f"could not ask git whether {question} ({gitops.describe(head)}; `{asked}` failed), so "
              f"{'the way out' if way else f'where {tag} is cut from'} has no answer and none is assumed (si#1225). "
              f"Nothing was cut; start the release again")
    return 1


def line_of(tag: str) -> str:
    """The branch of `tag`'s release line, `release/vX.Y`, or "" for a tag not spelled `vX.Y.Z` (si#1170)."""
    found = VERSION.fullmatch(tag)
    return f"{LINE_PREFIX}v{found[1]}.{found[2]}" if found else ""


def is_patch(tag: str) -> bool:
    """Whether `tag` is a patch release, vX.Y.Z with Z > 0, which is cut from its line's branch (si#1170)."""
    found = VERSION.fullmatch(tag)
    return found is not None and found[3] != "0"


def newest(tag: str, *, dry_run: bool = False) -> bool | None:
    """si#1193 (Marco, 2026-12-14): whether `tag` is the newest release - no `vX.Y.Z` tag on origin is higher - so
    what it publishes beside its versioned artifacts may move a "latest" pointer. None, after saying why, when that
    has no answer: a failed look at origin is never "newest".

    The derived release job decides it and hands it over in `NEWEST_ENV` (`releasepipeline.RELEASE_NEWEST`). A handed
    `false` is final, because a higher version does not go away. A handed `true` is asked again here (si#1322):
    "Re-run failed jobs" hands over the first attempt's answer, and a newer release may be out since. A `dry_run`
    takes it as it is: a rehearsal moves nothing, and its step is handed no token to ask a private repository with.
    The container route carries it because the name is derived for the commands that read it (`newest_roles`), and a
    launcher rendered without it is told it is stale. Without it - a run by hand - origin's tags are asked here, by
    the same rule. A value that is neither `true` nor `false` is a broken hand-over and refused, not read as either."""
    handed = os.environ.get(NEWEST_ENV, "")
    if handed == "false":
        return False
    if handed and handed != "true":
        log.error(f"{NEWEST_ENV} is {handed!r}, neither `true` nor `false`, so whether {tag} is the newest release has "
                  f"no answer and none is assumed (si#1193)")
        return None
    mine = VERSION.fullmatch(tag)
    if mine is None:
        log.error(f"{tag!r} is not a release version (vX.Y.Z), so whether it is the newest release has no answer")
        return None
    if handed and dry_run:
        log.info(f"dry run: {tag} is the newest release by the release job's decision; the real release asks origin "
                 f"again before it moves anything (si#1322)")
        return True
    listed = gitops.remote_tags()
    if listed is None:
        log.error(f"could not list the tags on origin, so whether {tag} is the newest release has no answer, and none "
                  f"is assumed (si#1193); check the remote and the network, then run this again")
        return None
    own = tuple(int(part) for part in mine.groups())
    above = sorted((tuple(int(part) for part in found.groups()), name) for name in listed
                   for found in (VERSION.fullmatch(name),) if found is not None
                   and tuple(int(part) for part in found.groups()) > own)
    if above and handed:
        log.warn(f"{tag} was the newest release when the release job decided it, and origin has {above[-1][1]} since, "
                 f"so it moves nothing that names the newest release (si#1322)")
    elif above:
        log.info(f"{tag} is not the newest release: origin has {above[-1][1]} (si#1193)")
    return not above


#: The order in which verdicts from several branches decide: one green run anywhere is enough (si#1170).
_RANK = {"green": 0, "running": 1, "red": 2, "none": 3}


#: The seam to GitHub's API for main's CI (si#789); tests replace it.
_ci_verdict = github.main_ci_verdict


def _picked_with_x(commit: str, branch: str) -> bool | None:
    """si#1225: whether `commit` carries a `cherry-pick -x` trailer naming a commit origin/`branch` carries; None when
    git could not read the message, look for the named commit, or answer the ancestry of one that is here."""
    named = gitops.picked_from(commit)
    if named is None:
        return None
    answers: list[bool | None] = []
    for source in named:
        # a trailer may name a commit this clone never had (a pull request's commit, squash-merged and deleted):
        # absent is a plain "the default branch does not carry it"; only a git that could not look is red
        present = gitops.ref_present(source)
        answers.append(gitops.is_ancestor(source, f"origin/{branch}") if present else present)
    return None if None in answers else any(answers)


def _way_out(tag: str, head: str, line: str, branch: str) -> int:
    """si#1225: refuse a patch commit `line` does not carry, naming the way out its ancestry decides (`FAST_FORWARD`
    and the phrases beside it). A question git did not answer is red on its own and names no way out."""
    ahead = gitops.is_ancestor(f"origin/{line}", head)
    if ahead is None:
        return _unanswered(f"this commit descends from origin/{line}", head, tag, way=True)
    if not ahead:
        why, way = f"does not descend from {line}'s tip", CHERRY_PICK
    else:
        merged = gitops.is_ancestor(head, f"origin/{branch}")
        if merged is None:
            return _unanswered(f"origin/{branch} carries this commit", head, tag, way=True)
        if merged:
            why, way = f"descends from {line}'s tip and {branch} carries it", FAST_FORWARD
        else:
            listed = gitops.cherry(f"origin/{branch}", head, f"origin/{line}")
            if listed is None:
                return _unanswered(f"the commits between {line}'s tip and this one are picks from {branch}", head,
                                   tag, way=True, asked=f"git cherry origin/{branch} HEAD origin/{line}")
            if not listed:
                why, way = (f"descends from {line}'s tip, and every commit since is a merge or one {branch} carries, "
                            f"which git cherry does not judge", ONLY_MERGES)
            else:
                unpicked = 0
                for mark, commit in listed:
                    picked = mark == "-" or _picked_with_x(commit, branch)
                    if picked is None:
                        return _unanswered(f"{commit}'s cherry-pick -x trailer names a commit {branch} carries", head,
                                           tag, way=True, asked=f"git log -1 {commit} / git merge-base --is-ancestor")
                    unpicked += not picked
                why, way = ((f"descends from {line}'s tip, and every commit since is a pick of one {branch} carries",
                             LAND_PICKS) if unpicked == 0 else
                            (f"descends from {line}'s tip, and {unpicked} commit(s) since are on {branch} neither "
                             f"as they are, nor as a pick git cherry matches, nor with a cherry-pick -x trailer naming "
                             f"a commit {branch} carries", MERGE_FIRST))
    log.error(f"origin/{line} does not carry this commit ({gitops.describe(head)}), and a patch release is cut from "
              f"its line's branch (si#1170). It {why}, so: {way.format(line=line, sha=head, main=branch)}")
    return 1


def check(tag: str) -> int:
    """Refuse a dispatch release before anything is cut (si#487): 0 when every check is green, 1 at the first red one.

    In order, because a later check's message would be about a state an earlier one already condemned:
    the `vX.Y.Z` spelling; origin fetched, and its default branch asked of it; the run started from that branch
    (`GITHUB_REF`, skipped and said so when it is not set); the branch the release is cut from carrying HEAD - the
    default branch for vX.Y.0, whose line branch `release/vX.Y` must not exist anywhere but at HEAD, and the line
    branch for a patch (si#1170); a green `ci.yml` run for HEAD, on the default branch or on the line's branch, started
    by a push or a dispatch (si#789, si#899: a commit without one gets no public tag; a failed look is a refusal, not
    a pass); no OTHER version tag at HEAD, which `git describe` would stamp the build with; and the tag on origin
    free, or at this very commit.

    HEAD IS THE COMMIT THE RELEASE FIXED (si#1170). The derived release job checks out the commit the dispatch's
    `commit:` names, or the newest commit with a green ci.yml run on the branch the release is cut from, before
    this runs; so the default branch's tip is never asked, and a merge to it while the release runs changes
    nothing here.

    THE QUESTION TO ORIGIN IS NOT THE PRE-FLIGHT #32 FORBIDS. That one would decide whether a free number may
    be claimed; the push stays the claim. This asks only which situation a dispatch is in: a tag origin
    carries at THIS commit is a release a re-run may finish, at another commit it is taken. Whether such a
    release is already PUBLISHED is not asked here (Marco, 2026-11-03): `release:github-unpublished` answers
    that, and only a product that keeps GitHub Releases has the question.
    """
    gitops.require_git()
    gitops.configure(context.current().root)
    if not tag.strip():
        log.error("no tag given - which release? The tag IS the version: `release check vX.Y.Z`")
        return 1
    if not VERSION.fullmatch(tag):
        log.error(f"{tag!r} is not a release version - a release started from the button is spelled vX.Y.Z "
                  f"(e.g. v1.4.0: no leading zero, no suffix, nothing around it). Nothing was cut; start the "
                  f"release again with that spelling")
        return 1
    if not gitops.fetch_branches():
        log.error("origin could not be fetched, so 'origin's default branch carries this commit' has no answer, "
                  "and nothing is released on a question that was not answered. Check the remote and the "
                  "network, then start the release again")
        return 1
    # Asked of origin, after the fetch: an Actions checkout has no origin/HEAD to read it from (final review).
    branch = gitops.remote_default_branch()
    if branch is None:
        log.error("origin could not be asked which branch is its default, so where a release may start from has "
                  "no answer. Check the remote and the network, then start the release again")
        return 1
    ref = os.environ.get("GITHUB_REF")
    if ref is None:
        log.info(f"GITHUB_REF is not set, so this is not a run started from Actions: the branch it was started "
                 f"from is not checked. Whether origin/{branch} carries this commit still is")
    elif ref != f"refs/heads/{branch}":
        log.error(f"this run was started from {ref!r} - start the release from {branch}. A release is built from "
                  f"the commit {branch} carries, and a dispatch on another ref would release that ref instead")
        return 1
    head = gitops.head_commit()
    line, patch = line_of(tag), is_patch(tag)
    if patch:
        present = gitops.ref_present(f"origin/{line}")
        if present is None:
            return _unanswered(f"origin has {line}", head, tag, way=False, asked="git rev-parse --verify")
        if not present:
            minor = line[len(LINE_PREFIX):]
            log.error(f"{tag} is a patch release, cut from {line} (si#1170), and origin has no {line}. The release "
                      f"of {minor}.0 creates it; for a line released before that, create it at the line's newest "
                      f"release (`git push origin {minor}.<newest>^{{commit}}:refs/heads/{line}`), pick the fixes "
                      f"onto it, let ci.yml go green there, then start the release again")
            return 1
        carried = gitops.is_ancestor(head, f"origin/{line}")
        if carried is None:
            return _unanswered(f"origin/{line} carries this commit", head, tag, way=False)
        if not carried:
            return _way_out(tag, head, line, branch)
    else:
        # si#1225: git's three answers kept apart here too - a git that answers neither is not "does not carry"
        present = gitops.ref_present(f"origin/{branch}")
        if present is None:
            return _unanswered(f"origin has {branch}", head, tag, way=False, asked="git rev-parse --verify")
        carried = gitops.is_ancestor(head, f"origin/{branch}") if present else False
        if carried is None:
            return _unanswered(f"origin/{branch} carries this commit", head, tag, way=False)
        if not carried:
            log.error(f"origin/{branch} does not carry this commit ({gitops.describe(head)}), so it would be "
                      f"released from outside {branch} - merge it first and release what {branch} then carries")
            return 1
        opened = gitops.ref_commit(f"origin/{line}")
        if opened and opened != head:
            log.error(f"origin already has {line}, at {gitops.describe(opened)}, not at this commit: {tag} opens "
                      f"the line {line} at the commit it is cut from (si#1170), so the line is opened elsewhere. "
                      f"Release that commit, or choose the next minor version")
            return 1
    # si#1170: a commit picked onto the line has its run on the line's branch; one the line shares with the default
    # branch may have its run there. One green run of THIS commit, on either, is enough.
    branches = tuple(dict.fromkeys((line, branch))) if patch else (branch,)
    where = " or ".join(branches)
    try:
        verdict = min((_ci_verdict(head, each, origin=gitops.origin_url()) for each in branches),
                      key=lambda one: _RANK[one.state])
    except github.Unanswered as unanswered:
        log.error(f"could not look up the CI of {gitops.describe(head)} on {where}, and that is not read as green: "
                  f"{unanswered}. Nothing was cut; start the release again once GitHub can be asked")
        return 1
    if verdict.state == "none":
        log.error(f"no ci.yml run started by a push or a dispatch exists on {where} for {head}, so nothing says "
                  f"this commit is green. "
                  f"Let CI run on {branches[0]} for it, then start the release again")
        return 1
    if verdict.state == "running":
        log.error(f"the ci.yml run on {where} for {head} is not finished yet: {verdict.url}. "
                  f"Start the release again once it is green")
        return 1
    if (not patch and verdict.state == "red" and verdict.conclusion == "cancelled"
            and context.current().manifest().main_queue == MAIN_QUEUE_SINGLE
            and gitops.ref_commit(f"origin/{branch}") != head):
        # si#1075 review: only under `ci: main_queue: single` does a newer push replace a waiting run, which then
        # ends cancelled, and only a commit behind the tip can have been replaced. A re-run of it joins the default
        # branch's group and may replace the head's waiting run in turn, so the way out is the tip. Under `each` or
        # `max`, or at the tip, a cancel is somebody's or GitHub's, and the red-run advice below holds.
        log.error(f"the ci.yml run on {branch} for {head} was cancelled: {verdict.url}. Under `ci: main_queue: "
                  f"single` a newer push to {branch} replaced it while it waited, so release the commit {branch} "
                  f"carries now: its run is the one kept. A re-run of this one joins {branch}'s group and may "
                  f"replace the head's waiting run")
        return 1
    if verdict.state == "red":
        log.error(f"the ci.yml run on {where} for {head} ended in {verdict.conclusion}: {verdict.url}. "
                  f"Fix it or re-run it until it is green, then start the release again")
        return 1
    here = gitops.tags_at(head)
    if here is None:
        log.error("git could not list the tags at this commit, so whether `git describe` would stamp the build "
                  "with another version has no answer. Nothing was cut")
        return 1
    others = [t for t in here if t != tag and VERSION.fullmatch(t)]
    if others:
        log.error(f"this commit already carries the version {', '.join(others)}, and `git describe` would stamp "
                  f"the build with it instead of {tag}. Release a new commit, or release {others[0]} again")
        return 1
    theirs = gitops.remote_tag_commit(tag)
    if theirs is None:
        log.error(f"origin could not be asked whether {tag} exists, and that is not read as 'no such tag'. "
                  f"Check the remote and the network, then start the release again")
        return 1
    if theirs and theirs != head:
        log.error(f"{tag} is taken: origin carries it at {gitops.describe(theirs)}, not at this commit - "
                  f"choose the next version")
        return 1
    log.ok(f"{tag} may be released from {gitops.describe(head)}"
           + (": origin carries it here already, so this is an unfinished release this run may finish"
              if theirs else ": a new version"))
    return 0


#: si#1251: the way out of the workflow-diff refusal, ONE text for the release job's commit step
#: (`releasepipeline._commit_script` renders `{prefix}` as the shell's `${prefix}`) and the tag's rehearsal (the
#: repository's own prefix, `workflowgen.secret_prefix`).
WORKFLOWS_WAY = ("Release a commit whose workflows are the default branch's, once it has its green ci.yml run - or let a "
                 "GitHub App cut it: install an App with Contents and Workflows read and write on this repository, and "
                 "store its client id and private key as the secrets {prefix}_CLIENT_ID and {prefix}_APP_KEY; nothing "
                 "in the manifest (how/releasing.md)")


#: si#1170 decision 8: the release job's decision, `app` or `github`, handed to `release tag` beside the token
#: (`releasepipeline.TAG_TOKEN_ENV` is this name).
TAG_TOKEN_ENV = "RELEASE_TAG_TOKEN"


def tag(tag: str, dry_run: bool = False) -> int:
    """Cut the release tag at HEAD and push it to origin - the whole act of choosing a version (`_tag`).

    `dry_run` (si#1251): every check the cut makes, and the questions to origin the push would answer, then the tag,
    the commit and the push it would make; nothing is cut or pushed.

    si#1170 decision 8 (Marco, 2026-12-13, the kernel's default, nothing declared): where the repository holds the
    secrets <PREFIX>_CLIENT_ID and <PREFIX>_APP_KEY, the derived release job mints a GitHub App token with
    `workflows` write right before this step and hands it over as GH_APP_TOKEN (`releasepipeline.APP_NOTE`), and
    every origin call here, the push above all, carries it instead of the run's GITHUB_TOKEN: GitHub refuses the
    run's token every tag and branch at a commit whose workflows differ from the default branch's. Without the
    secrets (or in a run by hand) GH_APP_TOKEN is empty and nothing changes.
    """
    token = secrets.read(workflowgen.APP_TOKEN_ENV).strip()
    if os.environ.get(TAG_TOKEN_ENV, "") == "app" and not token:
        # PR #1178 re-review: the job minted a token and this step holds none - lost on the way (a launcher that does
        # not forward it). Pushing with GITHUB_TOKEN instead would be refused at the end, and blame the commit.
        log.error(f"{tag.strip()} was NOT cut: the release job says the GitHub App cuts the tag ({TAG_TOKEN_ENV}=app), "
                  f"and {workflowgen.APP_TOKEN_ENV} is empty here, so its token did not reach this step. Nothing was "
                  f"pushed with GITHUB_TOKEN in its place. On the container route the launcher forwards it once it is "
                  f"re-rendered with `{launcherenv.FIX}`; check that the mint step before this one ran (si#1170)")
        return 1
    with gitops.authenticated(token):
        return _tag(tag, dry_run=dry_run)


def _rehearsed(name: str, head: str, line: str, cut_here: bool, branch: str) -> int:
    """si#1251: the rest of `_tag` said and not done, past every check before the cut. The push is the claim, and a
    rehearsal makes none, so origin is asked what the push would meet: the tag (taken elsewhere, or here already)
    and, for vX.Y.0, its line's branch. A question origin does not answer is red: a rehearsal that cannot tell what
    the push would do is no rehearsal."""
    theirs = gitops.remote_tag_commit(name)
    if theirs is None:
        log.error(f"dry run: origin could not be asked whether it carries {name}, so this rehearsal cannot tell what "
                  f"the push would do. Check the remote and the network, then run this again")
        return 1
    if theirs and theirs != head:
        log.error(f"dry run: the push would be refused: origin carries {name} at {gitops.describe(theirs)}, not at "
                  f"this commit. The number is taken; choose the next one")
        return 1
    opens = line if line and not is_patch(name) else ""
    if opens:
        opened = gitops.remote_branch_commit(opens)
        if opened is None:
            log.error(f"dry run: origin could not be asked whether {opens} exists, so this rehearsal cannot tell what "
                      f"the push would do. Check the remote and the network, then run this again")
            return 1
        if opened and opened != head:
            log.error(f"dry run: the push would be refused: origin already has {opens}, at {gitops.describe(opened)}, "
                      f"not at this commit, and {name} opens its line at the commit it is cut from (si#1170). Release "
                      f"that commit, or choose the next minor version")
            return 1
    if not workflows_pushable(name, head, branch):
        return 1
    push = (f"git push --atomic origin {name} {name}^{{commit}}:refs/heads/{opens}  (the tag, and its line's branch at "
            f"the same commit, si#1170)" if opens else f"git push origin {name}  (this one tag)")
    if theirs:
        log.ok(f"dry run: origin carries {name} at this commit already, so the push would change nothing: "
               f"{push}; nothing was cut or pushed")
        return 0
    log.ok(f"dry run: would cut {name} at {gitops.describe(head)}"
           + ("" if cut_here else " (it is cut here already)")
           + f" and push it: {push}, then read it back off origin; nothing was cut or pushed")
    return 0


def workflows_pushable(name: str, head: str, branch: str) -> bool:
    """si#1251: the release job's commit step's last question (`releasepipeline._commit_script`), asked for a
    rehearsal, because firn's v0.28.1 met it only in the real run: GitHub refuses a token without `workflows` every
    tag and branch at a commit whose `.github/workflows` differs from the default branch's (measured for si#1170).
    True when the push would not meet it - nothing differs, or the GitHub App's token cuts the tag - else False after
    saying why. A question git does not answer is red."""
    changed = gitops.workflows_differing(head, f"origin/{branch}")
    if changed is None:
        log.error(f"dry run: git could not say whether this commit's {gitops.WORKFLOWS_DIRECTORY} differs from "
                  f"origin/{branch}'s, so this rehearsal cannot tell whether GitHub would let the push through")
        return False
    if not changed:
        return True
    which = ", ".join(changed)
    if os.environ.get(TAG_TOKEN_ENV, "") == "app" or secrets.read(workflowgen.APP_TOKEN_ENV).strip():
        log.info(f"dry run: this commit differs from origin/{branch} in {which}; the push would carry the GitHub App's "
                 f"token, which has `workflows` (si#1170)")
        return True
    if os.environ.get(TAG_TOKEN_ENV, "") == "github" or os.environ.get("GITHUB_ACTIONS") == "true":
        log.error(f"dry run: the push would be refused: this commit differs from origin/{branch} in {which}, and "
                  f"GitHub refuses the run's token every tag and branch at such a commit (si#1170). {_way_out_of(_prefix())}")
        return False
    return _workflows_by_hand(name, which, branch)


def _prefix() -> str:
    """The prefix of the GitHub App's secrets (`workflowgen.secret_prefix` of the repository's name), or "" when no
    GitHub repository can be named here."""
    try:
        return workflowgen.secret_prefix(github.where(gitops.origin_url())[0])
    except github.Unanswered:
        return ""


def _way_out_of(prefix: str) -> str:
    """`WORKFLOWS_WAY` with the repository's own prefix, or with `<PREFIX>` and what it stands for."""
    return (WORKFLOWS_WAY.format(prefix=prefix) if prefix else
            WORKFLOWS_WAY.format(prefix="<PREFIX>") + " - PREFIX is the repository's name")


def _workflows_by_hand(name: str, which: str, branch: str) -> bool:
    """si#1251 (Marco, 2026-12-18, option A): by hand the push here carries the caller's own credentials, and what the
    release job's would meet depends on whether the repository holds the GitHub App's two secrets - so GitHub is asked
    for their NAMES, as the job's `RELEASE_APP` step asks for their presence. Both: the App cuts the tag, a notice.
    Neither, or one alone (a broken setup the job refuses too): red. No answer (a token that may not list the
    repository's secrets): red, because the rehearsal cannot tell what the release job would do."""
    try:
        repo = github.repository(gitops.origin_url())
        prefix = workflowgen.secret_prefix(repo.full_name)
        names = github.secret_names(repo)
    except github.Unanswered as unanswered:
        log.error(f"dry run: this commit differs from origin/{branch} in {which}, and whether the release job could "
                  f"push {name} has no answer: {unanswered}. The job pushes with the run's token, which GitHub refuses "
                  f"at such a commit, unless the repository holds the GitHub App's secrets, and listing their names "
                  f"needs a token that may administer the repository's secrets. Run the rehearsal with such a token "
                  f"- or {_way_out_of(_prefix())[0].lower()}{_way_out_of(_prefix())[1:]}")
        return False
    wanted = (f"{prefix}_CLIENT_ID", f"{prefix}_APP_KEY")
    held = [secret for secret in wanted if secret in names]
    if len(held) == len(wanted):
        log.info(f"dry run: this commit differs from origin/{branch} in {which}; the repository holds {wanted[0]} and "
                 f"{wanted[1]}, so the release job pushes with the GitHub App's token, which has `workflows` "
                 f"(si#1170). Here the push would carry your own credentials")
        return True
    if held:
        log.error(f"dry run: the release job would refuse {name}: the repository holds {held[0]} but not "
                  f"{next(s for s in wanted if s not in held)}, so the GitHub App can mint no token - store both, or "
                  f"remove both to push with the run's token (si#1170). This commit differs from origin/{branch} in "
                  f"{which}, where the run's token is refused")
        return False
    log.error(f"dry run: the release job's push of {name} would be refused: this commit differs from origin/{branch} "
              f"in {which}, the repository holds neither {wanted[0]} nor {wanted[1]}, so the job pushes with the "
              f"run's token, and GitHub refuses it every tag and branch at such a commit (si#1170). {_way_out_of(prefix)}")
    return False


def variable_roles() -> dict[str, str]:
    """si#1170 decision 8: what `release:tag` reads out of its environment that the release job hands it - the App
    token (secret) and the job's decision (plain). Derived onto the launcher's list and the tag command's keep-list
    the way si#810 derives `deploy:up`'s (`simplon.tasks.deploy.variable_roles`), so the container route carries
    them with nothing declared."""
    return {workflowgen.APP_TOKEN_ENV: secrets.SECRET, TAG_TOKEN_ENV: secrets.PLAIN}


def newest_roles() -> dict[str, str]:
    """si#1193: what the commands `releasepipeline.HANDS_NEWEST` names read out of their environment that the release job
    hands them - its decision whether the version is the newest release, plain. Derived onto the launcher's list and
    those commands' keep-lists as `variable_roles` is for `release:tag`, so the container route carries it."""
    return {NEWEST_ENV: secrets.PLAIN}


def _tag(tag: str, *, dry_run: bool = False) -> int:
    """Cut the release tag at HEAD and push it to origin - the whole act of choosing a version.

    `tag` is the tag EXACTLY as it will exist (`v1.4.0`), not a version the kernel decorates into one.
    Which tags publish is the product's statement, made in its release workflow's trigger and its
    setuptools-scm settings; a kernel that turned `1.4.0` into `v1.4.0` would be guessing at a
    convention it cannot see, and would guess wrong for the first product that spells it differently.
    The only shape check HERE is `git check-ref-format` - git's own rule, not one of ours. The dispatch
    release fixes vX.Y.Z, and says so in `check`, which runs before this in that flow (si#463 D3, si#487).
    """
    gitops.require_git()
    gitops.configure(context.current().root)
    product = context.current().name
    name = tag.strip()

    if not name:
        log.error("no tag given. The tag IS the version, so this command needs the one you are "
                  f"choosing: `./{product}.sh release tag v1.4.0`")
        return 1
    if not gitops.valid_tag_name(name):
        log.error(f"'{name}' is not a valid git tag name - `git check-ref-format` refuses it, so "
                  f"nothing was cut. Spaces, `..`, a trailing `.lock` and a leading `-` are the usual "
                  f"causes")
        return 1

    head = gitops.head_commit()
    if not head:
        log.error(f"nothing to tag: {gitops.ROOT} has no commit at HEAD (is it a git checkout?)")
        return 1

    # Asked of origin, as `check` asks it (si#659): a local origin/HEAD is unset in an actions/checkout
    # clone and stale after origin's default branch moves, and both used to read as `main`.
    branch = gitops.remote_default_branch()
    if branch is None:
        log.error("origin could not be asked which branch is its default, or it names none (nothing pushed "
                  "yet), so where a release may be cut from has no answer - and nothing was cut. Check the "
                  "remote (add it if there is none) and the network, push the default branch if origin has "
                  "none, then run this again")
        return 1
    if not gitops.fetch_branches():
        # Survivable, and stated rather than swallowed. A stale origin/<branch> can only make the guard
        # refuse a commit the branch really does carry; it cannot let an off-branch commit through.
        log.warn(f"could not fetch from origin, so origin/{branch} may be out of date. The guard below "
                 f"reads what is here; a stale ref can only make it refuse too much, never too little")
    if not gitops.ref_exists(f"origin/{branch}"):
        # Without this, `merge-base --is-ancestor` against a ref that does not exist answers "no" and
        # the refusal below would diagnose a feature branch where the branch was simply never fetched
        # (origin answered `ls-remote` above, but the fetch failed).
        log.error(f"there is no origin/{branch} here, so the question '{branch} carries this commit' "
                  f"has no answer - and nothing was cut. Origin names {branch} as its default, so "
                  f"fetch it (`git fetch origin {branch}`) and run this again")
        return 1

    # si#1170: a release version may also be cut from its line's branch, `release/vX.Y`, which is how a patch is.
    line = line_of(name)
    carrier = (branch if gitops.carried_by(head, f"origin/{branch}") else
               line if line and gitops.ref_exists(f"origin/{line}") and gitops.carried_by(head, f"origin/{line}")
               else "")
    action, reason = gitops.tag_verdict(carried_by_main=bool(carrier),
                                        local_tag_at=gitops.tag_commit(name),
                                        head=head)

    if reason == "off-main":
        log.error(f"{name} was NOT cut: origin/{branch} does not carry this commit"
                  + (f", nor does origin/{line}, its line's branch (si#1170)." if line else "."))
        log.error(f"    the commit      {gitops.describe(head)}")
        log.error(f"    on branch       {gitops.current_branch()}")
        log.error(f"    origin/{branch}".ljust(20) + gitops.describe(f"origin/{branch}"))
        log.error("a release is built from the TAG, so the workflow would check this commit out and "
                  "publish it under a release number - a branch on PyPI, and a website describing it.")
        log.error(f"the way out is to merge it first and tag what {branch} then carries:")
        log.error(f"    git switch {branch} && git pull && ./{product}.sh release tag {name}")
        log.error(f"  (a squash merge REWRITES the commit, so tag {branch}'s head - the branch tip that "
                  f"went into it stays un-carried forever and will be refused again)")
        return 1

    if reason == "moved":
        # WHOSE TAG IS THIS? A local tag on another commit has two completely different causes, and
        # until this branch asked, it reported the wrong one of them as fact.
        #
        # `fetch_branches` keeps OUR fetch off the tags, but it cannot keep the USER off them: a plain
        # `git pull` brings a rival's tag down as a local tag, and that is the ordinary thing to do
        # before cutting a release - this command's own advice above says to do it. The tag is then
        # sitting here, on their commit, looking exactly like a leftover of ours.
        #
        # Asking origin here is NOT the pre-flight check acceptance 3 forbids. That one would decide
        # whether a FREE number may be claimed, replacing the push as the claim. Nothing is claimable
        # here in any case: the tag this repository holds names the wrong commit, so there is nothing to
        # push that would mean what the caller meant. The refusal is already settled by a local fact,
        # and the remote is asked only to say WHICH situation produced it - after which the advice is
        # either "take the next number" or "decide between two of your own commits", and those are
        # opposite actions.
        here = gitops.tag_commit(name)
        theirs = gitops.remote_tag_commit(name)
        log.error(f"{name} already exists here and names a different commit, so nothing was cut or "
                  f"pushed:")
        log.error(f"    {name} is at   {gitops.describe(here)}")
        log.error(f"    HEAD is at     {gitops.describe(head)}")
        if theirs is None:
            log.error("origin could not be asked, so whether this tag is yours or a copy of someone "
                      "else's cannot be told apart from here - and the two need opposite fixes. Get "
                      f"the remote back, or check by hand: git ls-remote --tags origin {name}")
        elif theirs == here:
            log.error(f"origin carries {name} at that same commit, so this is NOT a tag of yours left "
                      f"behind - it is the number, already claimed by someone else, fetched into this "
                      f"checkout by an ordinary `git pull`.")
            log.error(f"  the number is gone; take the next one:")
            log.error(f"      ./{product}.sh release tag <the next one>")
            log.error(f"  (`git tag -d {name}` would only delete your copy of their tag. The next "
                      f"fetch brings it back, and origin still has it either way.)")
        elif theirs:
            log.error(f"origin carries {name} at {gitops.describe(theirs)} - a third commit again, so the "
                      f"copy here is stale as well as misplaced. Refresh it before deciding anything:")
            log.error(f"      git fetch --force origin refs/tags/{name}:refs/tags/{name}")
        else:
            log.error("origin has no such tag, so this one is yours: cut by an earlier run, at a commit "
                      "the tree has since moved past. Moving it would publish something other than that "
                      "run promised. Decide which commit is the release:")
            log.error(f"    to keep it:     check that commit out and run this command there")
            log.error(f"    to replace it:  git tag -d {name}, then run this command again")
        return 1

    log.info(f"{gitops.describe(head)} is carried by origin/{carrier}")
    if dry_run:
        return _rehearsed(name, head, line, action == "cut", branch)

    cut_here = action == "cut"
    if cut_here:
        if not gitops.create_tag(name):
            log.error(f"git tag {name} failed, so nothing was cut and nothing was pushed")
            return 1
        log.info(f"cut {name} -> {gitops.describe(head)}")
    else:
        # Deliberately NOT "left by a run whose push did not land". That is the interesting case, but it
        # is not the only one reaching here: re-running the command after a SUCCESSFUL release lands on
        # the same verdict, and telling that caller their push failed would be inventing a failure. What
        # is true in both cases is that the tag is here and this run will not treat its existence as
        # proof of anything - the push and the read-back settle it.
        log.warn(f"{name} is already cut here at {head[:7]}. This run does not read that as a release "
                 f"that already happened: it pushes the tag and then asks origin. If an earlier push "
                 f"did not land, this is that push; if it did, origin simply reports it up to date.")

    # si#1170: vX.Y.0 opens its line, so its tag and the branch `release/vX.Y` at the same commit go in ONE atomic
    # push - both or neither, so a refused tag leaves no branch and a branch elsewhere lets no tag through.
    opens = line if line and not is_patch(name) else ""
    if opens:
        # PR #1178 review: the push below would fast-forward a line branch that already exists at an ancestor; vX.Y.0
        # opens its line at its own commit, or finds it there already (a re-run), and nothing else.
        opened = gitops.remote_branch_commit(opens)
        if opened is None:
            log.error(f"origin could not be asked whether {opens} exists, so nothing was pushed; check the remote "
                      f"and the network, then run this again")
            return 1
        if opened and opened != head:
            log.error(f"origin already has {opens}, at {gitops.describe(opened)}, not at this commit: {name} opens "
                      f"its line at the commit it is cut from (si#1170), so nothing was pushed. Release that commit, "
                      f"or choose the next minor version")
            return 1
    if opens:
        log.info(f"git push --atomic origin {name} {name}^{{commit}}:refs/heads/{opens}  (the tag, and its line's "
                 f"branch at the same commit, si#1170; `--tags` would offer every local tag)")
    else:
        log.info(f"git push origin {name}  (this one tag; `--tags` would offer every local tag)")
    pushed = gitops.push_tag(name, branch=opens)
    for stream in (pushed.out, pushed.err):
        if stream.strip():
            print(stream.rstrip(), flush=True)

    if not pushed.ok:
        # WHY IT FAILED, asked of the remote rather than read out of git's prose. A taken number and a
        # dead network are different situations with different ways out, and one message covering both
        # would tell a reader nothing - but the first draft of this decided it with
        # `"already exists" in git's stderr`, which is English, and nothing in `simplon.kernel.run` pins a
        # locale. On a translated git that string never matches and every collision would have been
        # reported as an ordinary failure with "retry the push" underneath it, advice that can only
        # fail again.
        #
        # So the question goes to origin, AFTER the push has been refused. That is not the pre-flight
        # check acceptance 3 forbids: the claim was already staked and already lost. `None` (origin
        # unreachable) is not "free" - it is "cannot say", and it falls through to the generic message
        # rather than promising anything.
        taken = bool(gitops.remote_tag_commit(name))
        provenance = "cut by this run" if cut_here else "already here before this run"
        opened = gitops.remote_branch_commit(opens) if opens and not taken else ""
        if taken:
            log.error(f"origin refused {name}: it already carries that tag. Someone claimed the number "
                      f"first - a tag is unique on the remote, and being told by `git push` instead of "
                      f"by a reviewer is the point rather than a fault.")
        elif opened and opened != head:
            log.error(f"origin refused the push: it has {opens} at {gitops.describe(opened)}, not at this commit, "
                      f"and {name} is pushed with its line's branch or not at all (si#1170).")
        else:
            log.error(f"git push origin {name} failed (rc={pushed.rc}); git's own words are above.")
        log.error(f"THE TAG IS STILL HERE: {name} -> {head[:7]}, {provenance}. Nothing was published.")
        if taken:
            log.error(f"  that number is gone. Drop it and take the next one:")
            log.error(f"      git tag -d {name} && ./{product}.sh release tag <the next one>")
        else:
            log.error(f"  to retry the push:     ./{product}.sh release tag {name}")
            log.error(f"  to abandon it instead: git tag -d {name}")
        return 1

    # The read-back, for the reason `release:image` states about its own push: a push nobody verifies is
    # the same defect as a report nobody reads, and this project has shipped that twice. `ls-remote`
    # asks the REMOTE and keeps no local store, so it cannot answer out of a cache.
    there = gitops.remote_tag_commit(name)
    if there is None:
        log.error(f"git push exited 0, but origin could not be asked whether it really has {name}. "
                  f"The tag is still here locally, and an unverified push is exactly what this "
                  f"read-back exists to stop being reported as done")
        return 1
    if there != head:
        log.error(f"git push exited 0, but origin does not carry {name} at {head[:7]} - it reports "
                  f"{there[:7] or 'no such tag'}. The tag is still here locally and the publish is "
                  f"unproven, which is exactly what this read-back exists to stop being reported as done")
        return 1
    if opens:
        branch_there = gitops.remote_branch_commit(opens)
        if branch_there != head:
            log.error(f"git push exited 0, but origin does not carry {opens} at {head[:7]} - it reports "
                      f"{(branch_there or '')[:7] or ('nothing' if branch_there == '' else 'no answer')}. The "
                      f"line's patches are cut from that branch (si#1170), so the release is not done")
            return 1
        log.ok(f"origin carries {opens} -> {gitops.describe(head)}: the line's patches are cut from it")

    # WHAT THIS DOES NOT SAY, and the first version of it did: what happens next. It claimed "the
    # workflow builds the wheel, publishes it and rebuilds the website" - unconditionally, for every
    # tag and every product. Two things were wrong with that. It is simplon's own convention stated as
    # a fact about somebody else's repository, the exact imposition this command refuses when it
    # declines to turn `1.4.0` into `v1.4.0`; and it is not even reliable here, because a tag this
    # command pushes happily - `0.1.14`, say - is one `tags: ["v*"]` never sees. Reporting a
    # publication that no workflow was ever going to perform is the failure mode this whole project is
    # organised against, dressed up as a success line.
    #
    # So: the fact, and then the honest shape of the unknown.
    log.ok(f"origin carries {name} -> {gitops.describe(head)}")
    log.info("what happens next belongs to your release workflow, not to this command: it pushed the "
             "tag and confirmed origin has it, and that is all it knows. If nothing is watching for a "
             "tag of this shape, nothing further happens - and nothing says so.")
    return 0
