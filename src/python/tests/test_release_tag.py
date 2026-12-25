"""Unit tests for `release:tag` (#32) and the release guard it carries (#23).

TWO SUITES IN ONE FILE, and the split is deliberate.

`tag_verdict` is the pure decision, tested the way `prune_verdict` is: primitives in, a named state out.
It is where the ORDER of the rules is pinned, and the order is the part a reader has to be able to check
without a repository.

Everything below `--- against a real remote ---` runs against REAL git repositories: a work tree and a
`--bare` origin it pushes to, both under `tmp_path`. Nothing here is monkeypatched, and that is the
point. The two states #32's acceptance names - a push the remote REFUSES, and the local tag that push
leaves behind - do not exist in a mocked `run()`; a suite that faked them would assert the wording of a
message about a situation it had never produced. They cost about a second in total and buy the only
proof that matters.

No network: the remote is a bare repository on disk, which speaks the same protocol as origin does and
refuses a taken tag with the same words.

AAA throughout.
"""
from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from simplon.manifest import context
from simplon.manifest.context import ProductContext
from simplon.tasks import gitops, release

import sitepages
from conftest import ROOT


# --- the pure decision -------------------------------------------------------------------------------

def test_the_verdict_cuts_a_tag_that_does_not_exist_yet():
    # arrange / act
    action, reason = gitops.tag_verdict(carried_by_main=True, local_tag_at="", head="abc1234")

    # assert
    assert (action, reason) == ("cut", "")


def test_the_verdict_refuses_a_commit_the_default_branch_does_not_carry():
    # arrange / act: #23's whole question, and the answer is a refusal rather than a warning
    action, reason = gitops.tag_verdict(carried_by_main=False, local_tag_at="", head="abc1234")

    # assert
    assert (action, reason) == ("refuse", "off-main")


def test_the_verdict_resumes_a_tag_already_cut_at_head():
    # arrange / act: the state a rejected push leaves behind - neither "nothing to do" nor "done"
    action, reason = gitops.tag_verdict(carried_by_main=True, local_tag_at="abc1234", head="abc1234")

    # assert
    assert (action, reason) == ("resume", "unpushed")


def test_the_verdict_refuses_a_tag_that_already_names_another_commit_here():
    # arrange / act
    action, reason = gitops.tag_verdict(carried_by_main=True, local_tag_at="0000111", head="abc1234")

    # assert
    assert (action, reason) == ("refuse", "moved")


def test_the_guard_outranks_a_tag_that_is_already_cut():
    # arrange / act: a tag cut on a feature branch by an earlier run is still a tag on a feature branch,
    # so the resume must not be the answer that reaches the remote
    action, reason = gitops.tag_verdict(carried_by_main=False, local_tag_at="abc1234", head="abc1234")

    # assert
    assert (action, reason) == ("refuse", "off-main")


# --- against a real remote ---------------------------------------------------------------------------

def _git(repo: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True)


def _sha(repo: Path, rev: str = "HEAD") -> str:
    return _git(repo, "rev-parse", rev).stdout.strip()


def _commit(repo: Path, name: str) -> str:
    (repo / name).write_text(name, encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", name)
    return _sha(repo)


class Lab:
    """A work tree, the bare repository it calls `origin`, and a second clone to play the rival with."""

    def __init__(self, work: Path, origin: Path):
        self.work, self.origin = work, origin

    def remote_tags(self) -> dict[str, str]:
        out = _git(self.work, "ls-remote", "--tags", str(self.origin)).stdout
        return {line.split("refs/tags/")[1]: line.split("\t")[0]
                for line in out.splitlines() if "refs/tags/" in line and not line.endswith("^{}")}

    def local_tags(self) -> list[str]:
        return sorted(t for t in _git(self.work, "tag", "-l").stdout.split())


@pytest.fixture
def lab(tmp_path, monkeypatch) -> Lab:
    """A real repository pair, isolated from the developer's own git configuration.

    GIT_CONFIG_GLOBAL/SYSTEM point at an empty file so a machine that signs every commit, rewrites
    author identities or sets `push.followTags` cannot change what this suite measures - the last of
    those would push tags this suite asserts are still unpushed.
    """
    empty = tmp_path / "gitconfig"
    empty.write_text("", encoding="utf-8")
    for name, value in (("GIT_CONFIG_GLOBAL", str(empty)), ("GIT_CONFIG_SYSTEM", str(empty)),
                        ("GIT_AUTHOR_NAME", "Test"), ("GIT_AUTHOR_EMAIL", "test@example.invalid"),
                        ("GIT_COMMITTER_NAME", "Test"), ("GIT_COMMITTER_EMAIL", "test@example.invalid")):
        monkeypatch.setenv(name, value)

    origin, work = tmp_path / "origin.git", tmp_path / "work"
    subprocess.run(["git", "init", "--bare", "-q", "-b", "main", str(origin)], check=True)
    subprocess.run(["git", "init", "-q", "-b", "main", str(work)], check=True)
    _commit(work, "one")
    _git(work, "remote", "add", "origin", str(origin))
    _git(work, "push", "-q", "-u", "origin", "main")

    monkeypatch.setattr(context, "_current", ProductContext("sample", work, work / "sample.yaml"))
    return Lab(work, origin)


def _rival_claims(lab: Lab, tmp_path: Path, tag: str) -> str:
    """Someone else pushes `tag` first, from their own clone - the collision #3 relies on, produced
    rather than described. Returns the commit they claimed it for.

    They then commit ONCE MORE and push `main` past the tagged commit, which is what makes this a real
    collision rather than a coincidence: without it our head would land on the very commit their tag
    names, and git answers `Everything up-to-date` to a tag push that changes nothing.
    """
    rival = tmp_path / "rival"
    subprocess.run(["git", "clone", "-q", str(lab.origin), str(rival)], check=True)
    claimed = _commit(rival, "theirs")
    _git(rival, "tag", tag)
    _commit(rival, "and-more")
    _git(rival, "push", "-q", "origin", "main")
    _git(rival, "push", "-q", "origin", tag)
    return claimed


# Acceptance 2: a tag on a commit `main` does not carry is refused, loudly, with the reason and the way out.

def test_a_tag_on_a_commit_the_default_branch_does_not_carry_is_refused(lab, capsys):
    # arrange: a feature branch, exactly the state nothing stops anyone from tagging today
    _git(lab.work, "checkout", "-q", "-b", "feature")
    _commit(lab.work, "two")

    # act
    rc = release.tag("v1.0.0")

    # assert: refused, and NOTHING was cut - a refusal that left a tag behind would be the very
    # half-done state acceptance 5 is about
    assert rc == 1
    assert lab.local_tags() == []
    assert lab.remote_tags() == {}


def test_the_refusal_names_the_commit_the_branch_and_the_head_of_main(lab, capsys):
    # arrange: #23's third open question - the message has to let a human see the situation, not read
    # "protection rule failed"
    _git(lab.work, "checkout", "-q", "-b", "feature")
    head = _commit(lab.work, "two")
    main_head = _sha(lab.work, "main")

    # act
    release.tag("v1.0.0")

    # assert
    err = capsys.readouterr().err
    assert head[:7] in err
    assert main_head[:7] in err
    assert "feature" in err
    assert "origin/main" in err


def test_the_refusal_names_a_way_out_that_does_not_weaken_the_guard(lab, capsys):
    # arrange
    _git(lab.work, "checkout", "-q", "-b", "feature")
    _commit(lab.work, "two")

    # act
    release.tag("v1.0.0")

    # assert: merging first is the way out, and it is the only one offered - a flag that switched the
    # guard off would be the "silently set condition" #23 asks for it not to be
    err = capsys.readouterr().err
    assert "merge" in err.lower()


# Acceptance 3: a tag the remote already has fails AT THE REMOTE, not at a pre-check of our own.

def test_a_tag_the_remote_already_has_is_refused_by_the_remote(lab, tmp_path, capsys):
    # arrange: a rival claims the number first, from their own clone, and we never learn of it - which
    # is the real case: the number a stranger reserved is in no tag and no commit we can see
    _rival_claims(lab, tmp_path, "v1.0.0")
    _git(lab.work, "fetch", "-q", "--no-tags", "origin")
    _git(lab.work, "merge", "-q", "--ff-only", "origin/main")

    # act
    rc = release.tag("v1.0.0")

    # assert: it got as far as the push - the tag was CUT locally, which is the proof that no
    # pre-check of ours decided this. The remote did.
    assert rc == 1
    assert lab.local_tags() == ["v1.0.0"]
    out = capsys.readouterr()
    assert "already exists" in (out.out + out.err)


def test_nothing_asks_the_remote_whether_the_tag_is_taken_before_cutting_it(lab, tmp_path, capsys):
    # arrange: the same collision. What this pins is the ABSENCE of a pre-flight check - `ls-remote`
    # before the push would let this task decide the collision itself, and #3's whole point is that the
    # remote decides it. If a pre-check were ever added, the tag would not be cut and this goes red.
    _rival_claims(lab, tmp_path, "v1.0.0")
    _git(lab.work, "fetch", "-q", "--no-tags", "origin")
    _git(lab.work, "merge", "-q", "--ff-only", "origin/main")

    # act
    release.tag("v1.0.0")

    # assert
    assert _sha(lab.work, "v1.0.0") == _sha(lab.work, "HEAD")


# Acceptance 5: a rejected push says whether the tag stayed behind.

def test_a_rejected_push_says_the_tag_was_left_behind(lab, tmp_path, capsys):
    # arrange
    _rival_claims(lab, tmp_path, "v1.0.0")
    _git(lab.work, "fetch", "-q", "--no-tags", "origin")
    _git(lab.work, "merge", "-q", "--ff-only", "origin/main")

    # act
    release.tag("v1.0.0")

    # assert: the state has a name in the output, and the two ways out of it are both named. Without
    # this the next run reads "tag already exists" as "already released".
    err = capsys.readouterr().err
    assert "v1.0.0" in err
    assert "still" in err.lower() or "left" in err.lower()
    assert "git tag -d v1.0.0" in err
    assert "nothing was published" in err.lower()


def test_a_second_run_resumes_the_cut_tag_instead_of_reading_it_as_done(lab, tmp_path, capsys):
    # arrange: the first run is refused by the remote and leaves the tag behind; the rival's tag is then
    # deleted, so the second run's push can land. A body that treated "tag exists" as "already released"
    # would report OK here and publish nothing.
    _rival_claims(lab, tmp_path, "v1.0.0")
    _git(lab.work, "fetch", "-q", "--no-tags", "origin")
    _git(lab.work, "merge", "-q", "--ff-only", "origin/main")
    release.tag("v1.0.0")
    subprocess.run(["git", "-C", str(lab.origin), "tag", "-d", "v1.0.0"], capture_output=True)
    capsys.readouterr()

    # act
    rc = release.tag("v1.0.0")

    # assert
    assert rc == 0
    assert lab.remote_tags()["v1.0.0"] == _sha(lab.work, "HEAD")
    assert "resume" in capsys.readouterr().out.lower()


# H1: a plain `git pull` brings a rival's tag down as a LOCAL tag, and the refusal must not then
# describe someone else's claim as a leftover of ours.

def _pull_including_tags(lab: Lab) -> None:
    """What a person actually types before cutting a release - and what this command's own off-main
    advice tells them to type. `git pull` fetches tags; `--no-tags` protects only the fetch INSIDE the
    command, never the user's own."""
    _git(lab.work, "pull", "-q")


def test_a_plain_git_pull_brings_the_rivals_tag_and_it_is_not_mistaken_for_our_own(lab, tmp_path, capsys):
    # arrange: the rival holds v1.0.0; the user pulls before releasing, exactly as advised
    _rival_claims(lab, tmp_path, "v1.0.0")
    _pull_including_tags(lab)
    assert lab.local_tags() == ["v1.0.0"], "the pull really did bring the tag down"

    # act
    rc = release.tag("v1.0.0")

    # assert: refused, and named as someone else's claim rather than as our own leftover
    err = capsys.readouterr().err
    assert rc == 1
    assert "already claimed by someone else" in err
    assert "not a tag of yours" in err.lower()


def test_the_remote_is_asked_before_that_refusal_is_diagnosed(lab, tmp_path, capsys):
    # arrange: the advice must be the OPPOSITE of the leftover case - take the next number, and do not
    # bother deleting a copy the next fetch restores
    _rival_claims(lab, tmp_path, "v1.0.0")
    _pull_including_tags(lab)

    # act
    release.tag("v1.0.0")

    # assert
    err = capsys.readouterr().err
    assert "take the next one" in err
    assert "would only delete your copy of their tag" in err


def test_our_own_leftover_on_another_commit_still_reads_as_ours(lab, capsys):
    # arrange: the same verdict, the opposite cause - origin has no such tag, so it really is ours
    _git(lab.work, "tag", "v1.0.0")
    _commit(lab.work, "two")
    _git(lab.work, "push", "-q", "origin", "main")

    # act
    release.tag("v1.0.0")

    # assert
    err = capsys.readouterr().err
    assert "origin has no such tag, so this one is yours" in err
    assert "git tag -d v1.0.0" in err


def test_a_tag_that_already_names_another_commit_here_is_refused_before_the_push(lab, capsys):
    # arrange: the tag was cut on an earlier commit and the tree has moved on. Re-pointing it silently
    # would publish something other than what the earlier run promised.
    earlier = _sha(lab.work)
    _git(lab.work, "tag", "v1.0.0")
    _commit(lab.work, "two")
    _git(lab.work, "push", "-q", "origin", "main")

    # act
    rc = release.tag("v1.0.0")

    # assert
    assert rc == 1
    assert _sha(lab.work, "v1.0.0") == earlier
    assert lab.remote_tags() == {}
    assert "git tag -d v1.0.0" in capsys.readouterr().err


# The push itself.

def test_the_happy_path_cuts_the_tag_pushes_it_and_reads_it_back_off_the_remote(lab, capsys):
    # arrange / act
    rc = release.tag("v1.0.0")

    # assert
    assert rc == 0
    assert lab.remote_tags() == {"v1.0.0": _sha(lab.work, "HEAD")}
    assert "v1.0.0" in capsys.readouterr().out


def test_the_push_names_the_one_tag_and_leaves_every_other_local_tag_alone(lab, capsys):
    # arrange: the measured difference between `git push origin <tag>` and `git push --tags`. A stray
    # local tag is not hypothetical - it is what anyone trying something out leaves behind, and `--tags`
    # would publish it.
    _git(lab.work, "tag", "scratch-experiment")

    # act
    release.tag("v1.0.0")

    # assert
    assert sorted(lab.remote_tags()) == ["v1.0.0"]
    assert lab.local_tags() == ["scratch-experiment", "v1.0.0"]


# M1: the success line reports what happened, and does not promise what a workflow will do with it.

def test_the_success_line_states_the_fact_and_promises_no_publication(lab, capsys):
    # arrange / act
    rc = release.tag("v1.0.0")

    # assert
    out = capsys.readouterr().out
    assert rc == 0
    assert "origin carries v1.0.0" in out
    # The first version of this message said "the workflow builds the wheel, publishes it, and rebuilds
    # the website" - unconditionally, for every product this catalogue reaches. It is simplon's own
    # convention stated as a fact about somebody else's repository, and it is not even reliable here.
    for promise in ("wheel", "PyPI", "website", "publishes it"):
        assert promise not in out, f"the success line must not promise {promise!r}"


def test_a_tag_no_workflow_may_be_watching_for_is_still_reported_honestly(lab, capsys):
    # arrange: `0.1.14` - no `v`. The command pushes it, because which tags publish is the product's
    # statement and not the kernel's; what it must not do is call that a release.
    rc = release.tag("0.1.14")

    # act
    out = capsys.readouterr().out

    # assert
    assert rc == 0
    assert lab.remote_tags() == {"0.1.14": _sha(lab.work, "HEAD")}
    assert "nothing further happens" in out and "nothing says so" in out


def test_a_rerun_after_a_successful_release_does_not_invent_a_failed_push(lab, capsys):
    # arrange: the resume verdict is reached by two roads - a push that did not land, and a release that
    # went out fine. Telling the second caller their push failed would be inventing a failure.
    release.tag("v1.0.0")
    capsys.readouterr()

    # act
    rc = release.tag("v1.0.0")

    # assert
    out = capsys.readouterr().out
    assert rc == 0
    assert "did not land" not in out.split("If an earlier push")[0]
    assert "origin carries v1.0.0" in out


def test_a_push_that_fails_for_no_collision_is_not_reported_as_a_taken_number(lab, capsys):
    # arrange: the reason is asked OF ORIGIN rather than parsed out of git's English. Here origin
    # refuses every push through a pre-receive hook - a failure with no collision behind it - and the
    # advice must be "retry", never "the number is gone". Not an unreachable origin: since si#659 that
    # is refused before anything is cut, because the default branch is asked of origin first.
    hook = lab.origin / "hooks" / "pre-receive"
    hook.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
    hook.chmod(0o755)

    # act
    rc = release.tag("v1.0.0")

    # assert
    err = capsys.readouterr().err
    assert rc == 1
    assert "that number is gone" not in err
    assert "to retry the push" in err
    assert "THE TAG IS STILL HERE" in err


def test_nothing_in_the_body_classifies_a_failure_by_reading_gits_english(lab):
    # arrange: `simplon.kernel.run` pins no locale, so a translated git would have made every collision read as
    # an ordinary failure with "retry the push" underneath - advice that can only fail again. This is the
    # absence that keeps it out.
    body = (ROOT / "src" / "python" / "simplon" / "tasks" / "release.py").read_text(
        encoding="utf-8")
    code = "\n".join(line for line in body.splitlines() if not line.strip().startswith("#"))

    # act / assert
    for english in ('"already exists"', "'already exists'", '"rejected"', '"up to date"'):
        assert english not in code, f"a decision must not hang on git printing {english}"


def test_a_tag_name_git_would_refuse_is_caught_before_anything_happens(lab, capsys):
    # arrange / act: `git check-ref-format`'s own rules, not a convention of ours - the kernel does not
    # know which tag shape a product's release workflow listens for
    rc = release.tag("v1.0 0")

    # assert
    assert rc == 1
    assert lab.local_tags() == []
    assert "not a valid" in capsys.readouterr().err.lower()


def test_an_empty_tag_is_refused(lab, capsys):
    # arrange / act
    rc = release.tag("   ")

    # assert
    assert rc == 1
    assert lab.local_tags() == []


def test_the_guard_reads_the_branch_origin_head_names_rather_than_assuming_main(tmp_path, monkeypatch,
                                                                                capsys):
    # arrange: a remote whose default branch is `trunk`. Assuming `main` would judge every commit
    # against a branch that does not exist and refuse every release.
    empty = tmp_path / "gitconfig"
    empty.write_text("", encoding="utf-8")
    for name, value in (("GIT_CONFIG_GLOBAL", str(empty)), ("GIT_CONFIG_SYSTEM", str(empty)),
                        ("GIT_AUTHOR_NAME", "Test"), ("GIT_AUTHOR_EMAIL", "test@example.invalid"),
                        ("GIT_COMMITTER_NAME", "Test"), ("GIT_COMMITTER_EMAIL", "test@example.invalid")):
        monkeypatch.setenv(name, value)
    origin, work = tmp_path / "origin.git", tmp_path / "work"
    subprocess.run(["git", "init", "--bare", "-q", "-b", "trunk", str(origin)], check=True)
    subprocess.run(["git", "init", "-q", "-b", "trunk", str(work)], check=True)
    _commit(work, "one")
    _git(work, "remote", "add", "origin", str(origin))
    _git(work, "push", "-q", "-u", "origin", "trunk")
    _git(work, "remote", "set-head", "origin", "-a")
    monkeypatch.setattr(context, "_current", ProductContext("sample", work, work / "sample.yaml"))

    # act
    rc = release.tag("v1.0.0")

    # assert
    assert rc == 0
    assert "trunk" in capsys.readouterr().out


def test_a_repository_with_no_remote_branch_to_judge_against_is_refused_rather_than_guessed(
        tmp_path, monkeypatch, capsys):
    # arrange: no origin at all. `merge-base --is-ancestor` against a ref that does not exist answers
    # "not an ancestor", which reads exactly like a feature branch - a wrong diagnosis for a repository
    # that simply has no remote yet.
    empty = tmp_path / "gitconfig"
    empty.write_text("", encoding="utf-8")
    for name, value in (("GIT_CONFIG_GLOBAL", str(empty)), ("GIT_CONFIG_SYSTEM", str(empty)),
                        ("GIT_AUTHOR_NAME", "Test"), ("GIT_AUTHOR_EMAIL", "test@example.invalid"),
                        ("GIT_COMMITTER_NAME", "Test"), ("GIT_COMMITTER_EMAIL", "test@example.invalid")):
        monkeypatch.setenv(name, value)
    work = tmp_path / "work"
    subprocess.run(["git", "init", "-q", "-b", "main", str(work)], check=True)
    _commit(work, "one")
    monkeypatch.setattr(context, "_current", ProductContext("sample", work, work / "sample.yaml"))

    # act
    rc = release.tag("v1.0.0")

    # assert
    err = capsys.readouterr().err
    assert rc == 1
    assert sorted(_git(work, "tag", "-l").stdout.split()) == []
    assert "origin could not be asked" in err


# si#659: the default branch is asked OF ORIGIN, as `release:check` asks it. A local origin/HEAD is unset in
# a clone made the way actions/checkout makes one, and stale after origin's default branch moves; both used
# to read as `main` and refused a release from the branch origin really names.

def _origin_on_trunk(tmp_path: Path, monkeypatch) -> Path:
    """A bare origin whose default branch is `trunk`, seeded with one commit; git isolated as `lab` is."""
    empty = tmp_path / "gitconfig"
    empty.write_text("", encoding="utf-8")
    for name, value in (("GIT_CONFIG_GLOBAL", str(empty)), ("GIT_CONFIG_SYSTEM", str(empty)),
                        ("GIT_AUTHOR_NAME", "Test"), ("GIT_AUTHOR_EMAIL", "test@example.invalid"),
                        ("GIT_COMMITTER_NAME", "Test"), ("GIT_COMMITTER_EMAIL", "test@example.invalid")):
        monkeypatch.setenv(name, value)
    origin, seed = tmp_path / "origin.git", tmp_path / "seed"
    subprocess.run(["git", "init", "--bare", "-q", "-b", "trunk", str(origin)], check=True)
    subprocess.run(["git", "init", "-q", "-b", "trunk", str(seed)], check=True)
    _commit(seed, "one")
    _git(seed, "push", "-q", str(origin), "trunk")
    return origin


def test_an_actions_checkout_clone_tags_from_the_branch_origin_names(tmp_path, monkeypatch, capsys):
    # arrange: the clone actions/checkout makes - init, add origin, fetch the one ref - has no origin/HEAD
    origin = _origin_on_trunk(tmp_path, monkeypatch)
    work = tmp_path / "work"
    subprocess.run(["git", "init", "-q", str(work)], check=True)
    _git(work, "remote", "add", "origin", str(origin))
    _git(work, "fetch", "-q", "--no-tags", "origin", "+refs/heads/trunk:refs/remotes/origin/trunk")
    _git(work, "checkout", "-q", "-B", "trunk", "refs/remotes/origin/trunk")
    assert _git(work, "symbolic-ref", "-q", "refs/remotes/origin/HEAD").returncode != 0
    monkeypatch.setattr(context, "_current", ProductContext("sample", work, work / "sample.yaml"))

    # act
    rc = release.tag("v1.0.0")

    # assert
    assert rc == 0
    assert "carried by origin/trunk" in capsys.readouterr().out
    assert Lab(work, origin).remote_tags() == {"v1.0.0": _sha(work)}


def test_a_stale_origin_head_does_not_outvote_origin(tmp_path, monkeypatch, capsys):
    # arrange: cloned while origin's default was `main`; origin then moved to `trunk`, so the clone's
    # origin/HEAD still names a branch origin no longer has
    origin = _origin_on_trunk(tmp_path, monkeypatch)
    _git(origin, "branch", "-q", "main", "trunk")
    _git(origin, "symbolic-ref", "HEAD", "refs/heads/main")
    work = tmp_path / "work"
    subprocess.run(["git", "clone", "-q", str(origin), str(work)], check=True)
    _git(origin, "symbolic-ref", "HEAD", "refs/heads/trunk")
    _git(origin, "branch", "-q", "-D", "main")
    _git(work, "fetch", "-q", "--prune", "origin")
    _git(work, "checkout", "-q", "-B", "trunk", "origin/trunk")
    assert _git(work, "symbolic-ref", "-q", "refs/remotes/origin/HEAD").stdout.strip() == "refs/remotes/origin/main"
    monkeypatch.setattr(context, "_current", ProductContext("sample", work, work / "sample.yaml"))

    # act
    rc = release.tag("v1.0.0")

    # assert
    assert rc == 0
    assert "carried by origin/trunk" in capsys.readouterr().out


def test_an_origin_that_cannot_be_asked_is_refused_before_anything_is_cut(lab, tmp_path, capsys):
    # arrange: origin/main is here and carries HEAD, so a fallback to `main` would cut the tag and fail
    # only at the push. A failed probe is not a result: nothing is cut on a question that had no answer.
    _git(lab.work, "remote", "set-url", "origin", str(tmp_path / "gone.git"))

    # act
    rc = release.tag("v1.0.0")

    # assert
    assert rc == 1
    assert lab.local_tags() == []
    assert "origin could not be asked which branch is its default" in capsys.readouterr().err


# --- what the site says about it (#32 acceptance 4) ---------------------------------------------------

_SITE = ROOT / "src" / "site" / "content"
_README = ROOT / "README.md"


def _pages() -> dict[str, str]:
    """Every page under `src/site/content/`, plus the README.

    `with-what/commands.md` is generated and gitignored, so it is present here and absent in a fresh
    checkout; the glob simply takes what is there, which is why nothing below asserts a page COUNT.
    """
    pages = {str(p.relative_to(_SITE)): p.read_text(encoding="utf-8") for p in _SITE.rglob("*.md")}
    pages["README.md"] = _README.read_text(encoding="utf-8")
    return pages


def test_the_site_carries_the_four_things_a_reader_has_to_be_told_about_a_release():
    # arrange: the acceptance list of #32, and the page is part of the deliverable rather than a
    # follow-up - a command whose reasoning lives only in a docstring is a command nobody knows to type
    page = sitepages.chapter("releasing.md").read_text(encoding="utf-8")

    # act / assert: the tag IS the version, and there is no number to edit
    assert "no version to edit first" in page
    assert "dynamic" in page and "setuptools-scm" in page
    # why one tag by name and not every local tag
    assert "push origin <tag>" in page and "--tags" in page
    # what the guard checks, and what it deliberately does not
    assert "ancestor" in page and "does *not* check" in page
    # and the one that is learned the hard way: a push to main publishes nothing
    assert 'tags: ["v*"]' in page
    assert "does **not** publish the package" in page


def test_the_page_states_the_price_of_the_kernel_not_adding_the_v():
    # arrange: the command pushes `0.1.14` happily, and no workflow watching `v*` will ever see it - a
    # green command and no package. Saying "the kernel does not add the v" is not saying that; the
    # CONSEQUENCE is the part a reader needs, and claiming it was documented when only the rule was is
    # how a trap gets shipped with a success message on top.
    page = sitepages.chapter("releasing.md").read_text(encoding="utf-8")

    # act / assert
    assert "release tag 0.1.14" in page
    assert "Nothing fails." in page and "no package" in page


def test_the_page_covers_the_tag_a_plain_git_pull_brings_down():
    # arrange: the situation the page's own advice leads into - pull before releasing, and a rival's tag
    # is suddenly a local tag
    page = sitepages.chapter("releasing.md").read_text(encoding="utf-8")

    # act / assert
    assert "git pull` fetches tags" in page
    assert "already claimed by someone else" in page


def test_the_page_says_a_button_started_release_has_no_escape_hatch():
    # arrange: si#491 decision 3. The hatch was reported by simplon's tag-triggered workflow; that workflow
    # starts from the button now, so a hand-pushed tag releases nothing and the report went with the trigger.
    # An exception nobody hears about is not a loud one - and a page still promising the report would be one.
    page = sitepages.chapter("releasing.md").read_text(encoding="utf-8")

    # act / assert
    assert "there is no such hatch" in page
    assert "reports and never blocks" not in page


def _fenced_lines(text: str):
    """Every line inside a ``` fence, with its number - the lines a reader COPIES.

    Prose is deliberately not searched. `--tags` has to be sayable: the release page explains the
    difference between it and `push origin <tag>`, and `building/manifest.md` mentions
    `git describe --tags`, which is a different flag on a different command. What must never appear is an
    instruction to run it.
    """
    fenced, inside = [], False
    for number, line in enumerate(text.splitlines(), 1):
        if line.lstrip().startswith("```"):
            inside = not inside
            continue
        if inside:
            fenced.append((number, line))
    return fenced


def test_no_code_block_tells_a_reader_to_type_git_push_tags():
    # arrange: an ABSENCE, which is what a reviewer cannot see. `examples.md` carried exactly such a
    # line until #32 - `$ git tag v0.1.13 && git push --tags`.
    #
    # THE EARLIER VERSION OF THIS TEST ONLY LOOKED AT LINES STARTING WITH `$ `, which made the README
    # structurally unreachable: it writes its commands in ```sh blocks with no prompt, so the one file
    # most likely to be copied from was the one file the rule could not see. Fences, not prompts.
    pages = _pages()

    # act
    offenders = [f"{name}:{number}: {line.strip()}"
                 for name, text in pages.items()
                 for number, line in _fenced_lines(text)
                 if "git push" in line and "--tags" in line]

    # assert
    assert offenders == []


def test_the_release_page_is_reachable_rather_than_only_present():
    # arrange: a page nothing links to is a page nobody reads, and Hugo renders an unlinked page just as
    # happily as a linked one
    index = sitepages.index(sitepages.section_of("releasing.md")).read_text(encoding="utf-8")
    examples = sitepages.chapter("examples.md").read_text(encoding="utf-8")

    # act / assert
    assert "releasing/" in index
    assert "releasing/" in examples


# --- si#1251: a rehearsal - every check, every question to origin, and nothing cut or pushed -----------------

def _remote_heads(lab: Lab) -> list[str]:
    return sorted(line.split("\t")[1] for line in
                  _git(lab.work, "ls-remote", "--heads", str(lab.origin)).stdout.splitlines())


def test_a_dry_run_says_the_tag_the_commit_and_the_push_and_cuts_nothing(lab, capsys):
    # arrange
    heads = _remote_heads(lab)

    # act
    rc = release.tag("v1.0.0", dry_run=True)

    # assert: green, nothing here or on origin, and the whole act said
    assert rc == 0
    assert lab.local_tags() == [] and lab.remote_tags() == {} and _remote_heads(lab) == heads
    out = capsys.readouterr().out
    assert "dry run: would cut v1.0.0" in out and _sha(lab.work)[:7] in out, out
    assert "git push --atomic origin v1.0.0" in out and "release/v1.0" in out, out
    assert "nothing was cut or pushed" in out


def test_a_dry_run_of_a_patch_says_the_one_tag_push(lab, capsys):
    # arrange: the line's branch the .0 release opened, and a patch cut from it
    _git(lab.work, "push", "-q", "origin", "HEAD:refs/heads/release/v1.0")

    # act
    rc = release.tag("v1.0.1", dry_run=True)

    # assert
    assert rc == 0 and lab.local_tags() == [] and lab.remote_tags() == {}
    assert "git push origin v1.0.1  (this one tag" in capsys.readouterr().out


def test_a_dry_run_is_refused_where_the_real_run_is_and_cuts_nothing(lab, capsys):
    # arrange
    _git(lab.work, "checkout", "-q", "-b", "feature")
    _commit(lab.work, "two")

    # act / assert
    assert release.tag("v1.0.0", dry_run=True) == 1
    assert lab.local_tags() == [] and lab.remote_tags() == {}


def test_a_dry_run_asks_origin_the_question_the_push_would_answer(lab, tmp_path, capsys):
    # arrange: a rival holds the number; the real run learns it from the refused push, which a rehearsal never
    # makes, so the rehearsal asks
    claimed = _rival_claims(lab, tmp_path, "v1.0.0")
    _git(lab.work, "fetch", "-q", "--no-tags", "origin")
    _git(lab.work, "merge", "-q", "--ff-only", "origin/main")

    # act
    rc = release.tag("v1.0.0", dry_run=True)

    # assert: red, said, and nothing cut here
    assert rc == 1
    assert lab.local_tags() == []
    err = capsys.readouterr().err
    assert "would be refused" in err and claimed[:7] in err, err


def test_a_dry_run_of_a_tag_origin_carries_here_says_the_push_changes_nothing(lab, capsys):
    # arrange: an earlier real run pushed it
    assert release.tag("v1.0.0") == 0
    capsys.readouterr()

    # act
    rc = release.tag("v1.0.0", dry_run=True)

    # assert
    assert rc == 0
    assert "origin carries v1.0.0 at this commit already" in capsys.readouterr().out


def test_a_dry_run_whose_origin_cannot_be_asked_is_red(lab, monkeypatch, capsys):
    # arrange: no answer about the tag is not "free"
    monkeypatch.setattr(gitops, "remote_tag_commit", lambda name: None)

    # act / assert
    assert release.tag("v1.0.0", dry_run=True) == 1
    assert lab.local_tags() == []
    assert "cannot tell" in capsys.readouterr().err


def _workflows_moved_on_main(lab: Lab) -> None:
    """The line release/v1.0 at a commit with one workflow, and main past it with that workflow changed - firn's
    v0.28.1 (run 50001220824), whose patch commit differed from main in five workflow files."""
    flows = lab.work / ".github" / "workflows"
    flows.mkdir(parents=True)
    (flows / "ci.yml").write_text("on: push\n", encoding="utf-8")
    _git(lab.work, "add", "-A")
    _git(lab.work, "commit", "-qm", "ci")
    _git(lab.work, "push", "-q", "origin", "main", "HEAD:refs/heads/release/v1.0")
    (flows / "ci.yml").write_text("on: [push, workflow_dispatch]\n", encoding="utf-8")
    _git(lab.work, "commit", "-qam", "ci moves on")
    _git(lab.work, "push", "-q", "origin", "main")
    _git(lab.work, "checkout", "-q", "-b", "line", "origin/release/v1.0")
    _git(lab.work, "fetch", "-q", "origin")


def test_a_dry_run_in_the_release_job_shows_the_workflow_refusal_before_the_real_run(lab, monkeypatch, capsys):
    # arrange: the release job says the run's token cuts the tag
    _workflows_moved_on_main(lab)
    monkeypatch.setenv("RELEASE_TAG_TOKEN", "github")
    monkeypatch.delenv("GH_APP_TOKEN", raising=False)
    monkeypatch.setenv("GITHUB_REPOSITORY", "o/n")
    monkeypatch.setenv("GITHUB_API_URL", "https://api.example.invalid")

    # act
    rc = release.tag("v1.0.1", dry_run=True)

    # assert: red, with the files and the way out the commit step names, and nothing cut
    assert rc == 1 and lab.local_tags() == [] and lab.remote_tags() == {}
    err = capsys.readouterr().err
    assert ".github/workflows/ci.yml" in err and "would be refused" in err, err
    assert release.WORKFLOWS_WAY.format(prefix="N") in err, "the way out names the repository's own secrets"


def test_a_dry_run_whose_push_carries_the_app_token_lets_the_workflow_change_through(lab, monkeypatch, capsys):
    # arrange
    _workflows_moved_on_main(lab)
    monkeypatch.setenv("RELEASE_TAG_TOKEN", "app")
    monkeypatch.setenv("GH_APP_TOKEN", "fake-app-token-1251")

    # act / assert
    assert release.tag("v1.0.1", dry_run=True) == 0
    assert "the GitHub App's token" in capsys.readouterr().out


def test_a_dry_run_where_git_cannot_compare_the_workflows_is_red(lab, monkeypatch, capsys):
    # arrange
    _workflows_moved_on_main(lab)
    monkeypatch.setattr(gitops, "workflows_differing", lambda commit, ref: None)

    # act / assert
    assert release.tag("v1.0.1", dry_run=True) == 1
    assert "cannot tell" in capsys.readouterr().err


@pytest.fixture
def secrets_api(monkeypatch):
    """GitHub's API as a local stand-in, which names the repository's secrets (si#1251)."""
    import githubstandin
    shared = githubstandin.state()
    base, stop = githubstandin.serve(shared)
    monkeypatch.setenv("GITHUB_TOKEN", "fake-token-1251")
    monkeypatch.setenv("GITHUB_API_URL", base)
    monkeypatch.setenv("GITHUB_REPOSITORY", githubstandin.REPO)
    for name in ("RELEASE_TAG_TOKEN", "GH_APP_TOKEN", "GITHUB_ACTIONS"):
        monkeypatch.delenv(name, raising=False)
    try:
        yield shared
    finally:
        stop()


# the stand-in's repository is o/n, so the App's secrets are N_CLIENT_ID and N_APP_KEY
@pytest.mark.parametrize("held, rc, said", [
    ([], 1, "holds neither N_CLIENT_ID nor N_APP_KEY"),
    (["N_CLIENT_ID"], 1, "holds N_CLIENT_ID but not N_APP_KEY"),
    (["N_CLIENT_ID", "N_APP_KEY", "OTHER"], 0, "pushes with the GitHub App's token"),
])
def test_a_dry_run_by_hand_asks_github_whether_the_app_cuts_the_tag(lab, secrets_api, capsys, held, rc, said):
    # arrange: by hand the push carries the caller's credentials; the release job's depends on the App's secrets
    _workflows_moved_on_main(lab)
    secrets_api["secrets"] = held

    # act / assert
    assert release.tag("v1.0.1", dry_run=True) == rc
    out = capsys.readouterr()
    assert said in out.out + out.err, out
    assert lab.local_tags() == [] and lab.remote_tags() == {}
    assert all(method == "GET" for method, _, _ in secrets_api["requests"])


def test_a_dry_run_by_hand_that_cannot_list_the_secrets_is_red(lab, secrets_api, capsys):
    # arrange: a token that may not administer the repository's secrets
    _workflows_moved_on_main(lab)
    secrets_api["fail"][("GET", "/repos/o/n/actions/secrets")] = 403

    # act / assert: "could not ask" is not "no App"
    assert release.tag("v1.0.1", dry_run=True) == 1
    err = capsys.readouterr().err
    assert "has no answer" in err and "could not list the Actions secrets" in err, err


def test_a_dry_run_by_hand_whose_workflows_match_asks_github_nothing(lab, secrets_api):
    # arrange: a patch whose workflows are main's
    _git(lab.work, "push", "-q", "origin", "HEAD:refs/heads/release/v1.0")

    # act / assert
    assert release.tag("v1.0.1", dry_run=True) == 0
    assert secrets_api["requests"] == []


def test_the_way_out_by_hand_names_the_repositorys_own_secrets(lab, secrets_api, capsys):
    # arrange: review of si#1251 - the commit step names `${prefix}_CLIENT_ID`; by hand the prefix is known
    _workflows_moved_on_main(lab)

    # act
    release.tag("v1.0.1", dry_run=True)

    # assert
    err = capsys.readouterr().err
    assert release.WORKFLOWS_WAY.format(prefix="N") in err, err
    assert "<PREFIX>" not in err


def test_the_release_jobs_commit_step_and_the_rehearsal_say_one_way_out():
    # arrange: one constant, two renderings - the shell's `${prefix}` and Python's format
    from simplon.tasks import releasepipeline

    # act
    script = releasepipeline._commit_script()

    # assert
    assert release.WORKFLOWS_WAY.format(prefix="${prefix}") in script


def test_a_workflow_whose_name_holds_a_space_is_named_whole(lab):
    # arrange: review of si#1251 - a split on whitespace named two files that do not exist
    flows = lab.work / ".github" / "workflows"
    flows.mkdir(parents=True)
    (flows / "my flow.yml").write_text("on: push\n", encoding="utf-8")
    _git(lab.work, "add", "-A")
    _git(lab.work, "commit", "-qm", "a flow")

    gitops.configure(lab.work)

    # act / assert
    assert gitops.workflows_differing("HEAD", "origin/main") == [".github/workflows/my flow.yml"]
