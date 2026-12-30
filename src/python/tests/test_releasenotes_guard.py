"""The `test:release-notes` gate's own verdict, driven end to end (si#89, si#103).

WHY THIS FILE IS SEPARATE FROM `test_tasks_releasenotes.py`. That one pins the mechanism - what a tag
list is, what a merge subject names. This one is the deliverable: it constructs whole repositories with
whole releases pages and asks the GATE, through `check()`, the question a product asks it. The two proofs
si#89 and si#103 are worth are both here, and both are executed rather than asserted about:

  * a merged ticket the notes do not name is REFUSED, and the refusal text is read back;
  * a notes pull request naming its own PR number is ACCEPTED, on a real web-interface merge.

A guard that cannot fail is this repository's recurring defect, and it is expensive precisely because it
looks exactly like a guard that works. So the red half of every rule is here beside the green half, and
each red is produced by breaking the ARTEFACT - deleting a section, dropping a number, leaving a merge
un-numbered - rather than by breaking the rule.

AAA throughout.
"""
from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from simplon.manifest import context
from simplon.tasks import releasenotes

from conftest import ROOT  # noqa: F401  (keeps the src tree on sys.path)


def _git(root: Path, *args: str) -> str:
    out = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, check=True)
    return out.stdout


def _repo(tmp_path: Path) -> Path:
    root = tmp_path / "product"
    root.mkdir()
    _git(root, "init", "-q", "-b", "main")
    _git(root, "config", "user.email", "guard@example.com")
    _git(root, "config", "user.name", "The Guard")
    _git(root, "config", "commit.gpgsign", "false")
    (root / "seed.txt").write_text("seed", encoding="utf-8")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "chore: the root commit")
    return root


def _merge(root: Path, branch: str, subjects: list[str], merge_subject: str) -> str:
    _git(root, "checkout", "-q", "-b", branch)
    for subject in subjects:
        (root / f"{branch.replace('/', '-')}.txt").write_text(subject, encoding="utf-8")
        _git(root, "add", "-A")
        _git(root, "commit", "-q", "-m", subject)
    _git(root, "checkout", "-q", "main")
    _git(root, "merge", "-q", "--no-ff", "-m", merge_subject, branch)
    return _git(root, "rev-parse", "HEAD").strip()


MANIFEST = """
product: sample
words: 2
releases:
  page: "notes.md"
  from: "0.4.0"
  complete_from: "0.5.0"
"""


def _product(monkeypatch, root: Path, page: str, manifest: str = MANIFEST) -> None:
    """Register the repository as the current product, with `page` as its release notes.

    Through `monkeypatch` rather than `set_current`: the latter is a module global and would leak this
    test's product into the next one. pytest reverts a monkeypatched attribute at the end of the test
    that set it, which is the shape `tests/test_tasks_artifact.py` already uses.
    """
    (root / "notes.md").write_text(page, encoding="utf-8")
    (root / "sample.yaml").write_text(manifest, encoding="utf-8")
    monkeypatch.setattr(context, "_current",
                        context.ProductContext("sample", root, root / "sample.yaml"))


def _complete_release(tmp_path: Path) -> Path:
    """A repository whose page is correct: 0.4.0 excused, 0.5.0 released and complete, 0.6.0 prepared."""
    root = _repo(tmp_path)
    _git(root, "tag", "v0.4.0")
    _merge(root, "si40-workflows", ["feat(#40): the workflows"], "merge: si40-workflows")
    _merge(root, "si41-thing", ["feat(#41): the thing"], "merge: the thing (si#41)")
    _git(root, "tag", "v0.5.0")
    _merge(root, "si61-census", ["feat(#61): the census"], "merge: si61-census")
    return root


COMPLETE_PAGE = """---
title: "Releases"
---

Notes start at 0.4.0; every section from 0.5.0 on names its tickets.

## 0.6.0

The release being prepared, and it carries si#61.

## 0.5.0

si#40 brought the workflows and si#41 the thing.

## 0.4.0

Prose written before the rule, naming no numbers at all.
"""


# --- green: the shape a correct page has ---------------------------------------------------------------

def test_a_page_that_names_every_merged_ticket_passes(tmp_path, capsys, monkeypatch):
    """The baseline the reds below are measured against: without it, a red proves only that the gate is
    broken."""
    # arrange
    root = _complete_release(tmp_path)
    _product(monkeypatch, root, COMPLETE_PAGE)

    # act
    rc = releasenotes.check()

    # assert
    said = capsys.readouterr()
    assert rc == 0, said.out + said.err
    assert "the release notes are complete" in said.out


def _landed_twice(root: Path) -> None:
    """si#779's shape, as #767 and #768 made it on 2026-11-18: a pull request whose branch contains
    another's merges first, main is merged into the contained one to rerun its checks, and GitHub's button
    then merges it too. That merge brings a sync merge and no commit of its own (measured at 8722597)."""
    _git(root, "checkout", "-q", "-b", "si62-base")
    (root / "base.txt").write_text("base", encoding="utf-8")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "feat(si#62): the base")
    _git(root, "checkout", "-q", "-b", "si63-top")
    (root / "top.txt").write_text("top", encoding="utf-8")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "feat(si#63): the top, on the base")
    _git(root, "checkout", "-q", "main")
    _git(root, "merge", "-q", "--no-ff", "-m", "Merge pull request #768 from marcozwyssig/si63-top", "si63-top")
    # main merged into the contained branch to rerun its checks, then the button merges it
    _git(root, "checkout", "-q", "si62-base")
    _git(root, "merge", "-q", "--no-ff", "-m", "Merge remote-tracking branch 'origin/main' into si62-base", "main")
    _git(root, "checkout", "-q", "main")
    _git(root, "merge", "-q", "--no-ff", "-m", "Merge pull request #767 from marcozwyssig/si62-base", "si62-base")


def test_a_merge_whose_branch_had_already_landed_is_not_refused(tmp_path, capsys, monkeypatch):
    """si#779: 0.46.0's notes were red on main at #767's merge, read as si#274's "printed nothing". The
    work it carried is named through the merge that landed it first, so the page is complete."""
    # arrange
    root = _complete_release(tmp_path)
    _landed_twice(root)
    _product(monkeypatch, root, COMPLETE_PAGE.replace("it carries si#61.", "it carries si#61, si#62 and si#63."))

    # act
    rc = releasenotes.check()

    # assert
    said = capsys.readouterr()
    assert rc == 0, said.out + said.err
    assert "the release notes are complete" in said.out


# --- red: the failure si#82 was raised for, produced by breaking the page -------------------------------

def test_a_ticket_merged_into_a_release_and_missing_from_its_section_is_refused(tmp_path, capsys, monkeypatch):
    """THE PROOF si#89 IS WORTH. The repository carries a merge for si#41 and the 0.5.0 section does not
    name it, so the section describes less than the release it names - which is exactly the failure that
    shipped once here, a section describing the pull request it was written in rather than the tag.

    Nothing about the prose is judged. The section still reads perfectly well; it is simply not about the
    whole release, and the only derivable half of that - a number appears - is what goes red.
    """
    # arrange: the correct page with ONE number taken out of it
    root = _complete_release(tmp_path)
    _product(monkeypatch, root, COMPLETE_PAGE.replace("si#40 brought the workflows and si#41 the thing.",
                                         "si#40 brought the workflows."))

    # act
    rc = releasenotes.check()

    # assert
    said = capsys.readouterr().err
    assert rc == 1
    assert "the v0.5.0 section names 1 of the 2 changes merged into v0.4.0..v0.5.0" in said
    assert "missing: si#41" in said


def test_a_tagged_release_with_no_section_at_all_is_refused(tmp_path, capsys, monkeypatch):
    """The failure the guard was built for first: a version is tagged, published, and never written up.
    Silent today, and silent forever - nothing else in a repository notices."""
    # arrange
    root = _complete_release(tmp_path)
    _product(monkeypatch, root, COMPLETE_PAGE.replace("## 0.5.0", "## 0.5.1"))

    # act
    rc = releasenotes.check()

    # assert
    said = capsys.readouterr().err
    assert rc == 1
    assert "released but not on the page: v0.5.0" in said


def test_a_section_for_a_version_nobody_can_install_is_refused(tmp_path, capsys, monkeypatch):
    """A section for a version that carries no tag is a promise about a release nobody can install.

    With ONE exception, and it is the workflow rather than a loophole: the notes for a release are
    written BEFORE its tag, because the tag has to carry them. So exactly one undocumented version is
    legitimate - the one above every tag - and it is the release being prepared. Two is either a release
    somebody forgot to cut or a number written down twice.
    """
    # arrange: a second section above every tag, beside the prepared one
    root = _complete_release(tmp_path)
    _product(monkeypatch, root, COMPLETE_PAGE.replace("## 0.6.0", "## 0.7.0\n\nAnother one, si#61.\n\n## 0.6.0"))

    # act
    rc = releasenotes.check()

    # assert
    said = capsys.readouterr().err
    assert rc == 1
    assert "documents versions that carry no tag and are not the one being prepared" in said
    assert "v0.7.0" in said, "the prepared release is the NEXT one after the highest tag, so 0.6.0 is " \
                             "the legitimate one and 0.7.0 is the promise nobody can install"


def test_a_merge_that_names_no_ticket_is_refused_before_completeness_is_judged(tmp_path, capsys, monkeypatch):
    """The precondition the completeness rule rests on, held as its own verdict rather than assumed.

    A rule reading merge subjects is worth exactly what those subjects say. A merge that names nothing is
    a change no section can be asked to describe, so it would be a silent hole in the population - and
    the rule above it would go on passing while the thing it counts got smaller.
    """
    # arrange
    root = _complete_release(tmp_path)
    _merge(root, "aufraeumen", ["chore: tidy up"], "merge: aufraeumen")
    _product(monkeypatch, root, COMPLETE_PAGE)

    # act
    rc = releasenotes.check()

    # assert
    said = capsys.readouterr().err
    assert rc == 1
    assert "these merges name no ticket in their subject" in said
    assert "'merge: aufraeumen'" in said
    assert "write the number into it" in said


def _branch_merged_into_itself(root: Path, merged_in: str, subject: str) -> None:
    """si#1011's shape: work on a branch whose name carries no ticket (`m70`), something merged INTO the
    branch under `subject`, then the branch merged by GitHub's button. `merged_in` is `main` for the sync
    0a8cc18b made in #970's branch, or another branch that never reached main."""
    _git(root, "checkout", "-q", "-b", "m70")
    (root / "m70.txt").write_text("work", encoding="utf-8")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "feat(si#62): the work")
    _git(root, "checkout", "-q", "main")
    _merge(root, "si63-meanwhile", ["feat(si#63): landed meanwhile"], "merge: si63-meanwhile")
    if merged_in != "main":
        _git(root, "checkout", "-q", "-b", merged_in, "m70")
        (root / "helper.txt").write_text("helper", encoding="utf-8")
        _git(root, "add", "-A")
        _git(root, "commit", "-q", "-m", "chore: a helper")
    _git(root, "checkout", "-q", "m70")
    _git(root, "merge", "-q", "--no-ff", "-m", subject, merged_in)
    _git(root, "checkout", "-q", "main")
    _git(root, "merge", "-q", "--no-ff", "-m", "Merge pull request #970 from marcozwyssig/m70", "m70")


SYNC_PAGE = COMPLETE_PAGE.replace("it carries si#61.", "it carries si#61, si#62 and si#63.")


def test_a_sync_of_main_into_a_branch_is_not_a_silent_merge(tmp_path, capsys, monkeypatch):
    """si#1011, decision A: the merge's second parent is on the range's first-parent chain, so it is the
    base synced into a branch. The work it carries arrived through its own merge, which is still read."""
    # arrange
    root = _complete_release(tmp_path)
    _branch_merged_into_itself(root, "main", "Merge remote-tracking branch 'origin/main' into m70")
    _product(monkeypatch, root, SYNC_PAGE)

    # act
    rc = releasenotes.check()

    # assert
    said = capsys.readouterr()
    assert rc == 0, said.out + said.err
    assert "name no ticket" not in said.err


def test_a_sync_of_main_at_the_previous_tag_is_not_a_silent_merge(tmp_path, capsys, monkeypatch):
    """si#1143: a lane synced main into its branch while main stood exactly at the previous release's tag.
    The sync's second parent is the range's START, outside `start..end`, and was read as a merge that names
    nothing (the 0.61.0 notes, three lanes synced at v0.60.0). It is the mainline all the same."""
    # arrange
    root = _repo(tmp_path)
    _git(root, "tag", "v0.4.0")
    _merge(root, "si40-workflows", ["feat(#40): the workflows"], "merge: si40-workflows")
    _merge(root, "si41-thing", ["feat(#41): the thing"], "merge: the thing (si#41)")
    _git(root, "checkout", "-q", "-b", "m80", "main~1")
    (root / "m80.txt").write_text("work", encoding="utf-8")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "feat(si#62): the work")
    _git(root, "checkout", "-q", "main")
    _git(root, "tag", "v0.5.0")
    _git(root, "checkout", "-q", "m80")
    _git(root, "merge", "-q", "--no-ff", "-m", "Merge remote-tracking branch 'origin/main' into m80", "v0.5.0")
    _git(root, "checkout", "-q", "main")
    _merge(root, "si61-census", ["feat(#61): the census"], "merge: si61-census")
    _git(root, "merge", "-q", "--no-ff", "-m", "Merge pull request #971 from marcozwyssig/m80", "m80")
    _product(monkeypatch, root, COMPLETE_PAGE.replace("it carries si#61.", "it carries si#61 and si#62."))

    # act
    rc = releasenotes.check()

    # assert
    said = capsys.readouterr()
    assert rc == 0, said.out + said.err
    assert "name no ticket" not in said.err


def test_the_pull_request_that_carried_a_synced_branch_is_still_held_to_its_ticket(tmp_path, capsys,
                                                                                   monkeypatch):
    """The other half of decision A: only the sync is excused. The PR merge's second parent is the
    branch tip, never on the mainline, so its ticket is demanded exactly as before."""
    # arrange
    root = _complete_release(tmp_path)
    _branch_merged_into_itself(root, "main", "Merge remote-tracking branch 'origin/main' into m70")
    _product(monkeypatch, root, SYNC_PAGE.replace("si#62 and ", ""))

    # act
    rc = releasenotes.check()

    # assert
    said = capsys.readouterr().err
    assert rc == 1
    assert "missing: si#62" in said
    assert "name no ticket" not in said


def test_a_merge_into_a_branch_from_off_the_mainline_that_names_nothing_is_still_silent(tmp_path, capsys,
                                                                                         monkeypatch):
    """Decision A is narrow on purpose: a branch merged into a branch, whose second parent never reached
    the mainline, may carry work no PR merge names, so it is still refused."""
    # arrange
    root = _complete_release(tmp_path)
    _branch_merged_into_itself(root, "helper", "Merge branch 'helper' into m70")
    _product(monkeypatch, root, SYNC_PAGE)

    # act
    rc = releasenotes.check()

    # assert
    said = capsys.readouterr().err
    assert rc == 1
    assert "these merges name no ticket in their subject" in said
    assert "\"Merge branch 'helper' into m70\"" in said


def test_a_section_below_the_completeness_floor_is_not_held_to_naming_its_tickets(tmp_path, capsys, monkeypatch):
    """The exemption, and it is the GAP between the two declared floors rather than a list.

    0.4.0's notes here predate the rule and name no number at all. An exemption list would be the thing
    that grows quietly; a second floor can only be raised in public, and a product that excuses nothing
    writes the same number twice.
    """
    # arrange: a range for 0.4.0 that it does not describe, and a floor that excuses it
    root = _repo(tmp_path)
    _git(root, "tag", "v0.3.0")
    _merge(root, "si1-early", ["feat(#1): from before the rule"], "merge: si1-early")
    _git(root, "tag", "v0.4.0")
    _merge(root, "si40-workflows", ["feat(#40): the workflows"], "merge: si40-workflows")
    _git(root, "tag", "v0.5.0")
    _product(monkeypatch, root, """---
title: "Releases"
---

Notes start at 0.4.0; every section from 0.5.0 on names its tickets.

## 0.5.0

si#40 brought the workflows.

## 0.4.0

Prose written before the rule, naming no numbers at all.
""")

    # act
    rc = releasenotes.check()

    # assert: si#1 is merged into 0.4.0's range and named nowhere, and the run is still green
    said = capsys.readouterr()
    assert rc == 0, said.out + said.err
    assert "not held to completeness" in said.out


# --- si#103: the self-reference, accepted ---------------------------------------------------------------

def test_a_notes_pull_request_naming_its_own_number_is_accepted(tmp_path, capsys, monkeypatch):
    """THE PROOF si#103 IS WORTH, and the case that stopped a release outright.

    The notes for 0.6.0 are written on a branch for si#61 and merged from GitHub's web interface, so the
    merge subject is `Merge pull request #62 from ...`. The number in it is the PULL REQUEST's - it did
    not exist when the notes were written, and a follow-up PR would have brought its own number too, so
    the regress has no floor.

    The page therefore names si#61, the ticket the author knew before the branch existed, and does NOT
    name #62, which nobody could have known. The gate accepts it, because a subject GitHub composed is
    not a statement about the work: the commits the merge brought in are read instead.
    """
    # arrange
    root = _repo(tmp_path)
    _git(root, "tag", "v0.4.0")
    _merge(root, "si40-workflows", ["feat(#40): the workflows"], "merge: si40-workflows")
    _git(root, "tag", "v0.5.0")
    _merge(root, "docs/61-the-0-6-0-notes", ["docs(#61): the 0.6.0 notes"],
           "Merge pull request #62 from marcozwyssig/docs/61-the-0-6-0-notes")
    _product(monkeypatch, root, COMPLETE_PAGE)

    # act
    rc = releasenotes.check()

    # assert
    said = capsys.readouterr()
    assert rc == 0, said.out + said.err
    assert "62" not in said.out.split("HEAD is")[0], "the PR number is not what the section is asked for"


def test_the_same_pull_request_still_has_to_name_the_ticket_its_commits_do(tmp_path, capsys, monkeypatch):
    """The assurance si#103 must not spend. What the author WROTE is still required - it is simply looked
    for where the author wrote it. Take si#61 out of the section and the same merge goes red."""
    # arrange: the identical repository, with the ticket removed from the prepared section
    root = _repo(tmp_path)
    _git(root, "tag", "v0.4.0")
    _merge(root, "si40-workflows", ["feat(#40): the workflows"], "merge: si40-workflows")
    _git(root, "tag", "v0.5.0")
    _merge(root, "docs/61-the-0-6-0-notes", ["docs(#61): the 0.6.0 notes"],
           "Merge pull request #62 from marcozwyssig/docs/61-the-0-6-0-notes")
    _product(monkeypatch, root, COMPLETE_PAGE.replace("The release being prepared, and it carries si#61.",
                                         "The release being prepared."))

    # act
    rc = releasenotes.check()

    # assert
    said = capsys.readouterr().err
    assert rc == 1
    assert "missing: #61" in said, "the commit wrote `#61`, so that is the spelling asked for (si#1138)"


# --- the range, made legible ----------------------------------------------------------------------------

def test_every_run_says_what_head_resolved_to_and_which_range_each_section_answers_for(tmp_path, capsys, monkeypatch):
    """The half that was missing when this guard fired twice in one evening and surprised people twice.

    The range is `<last tag>..HEAD` of the STATE being checked, and which state that is depends on the
    event. Nothing used to say so, so a branch green on its own tip and red on `refs/pull/N/merge` read
    as a flaky gate rather than as two different ranges. Both facts are printed on every run, green ones
    included - a run that explains itself only when it fails teaches nobody why it passed.
    """
    # arrange
    root = _complete_release(tmp_path)
    _product(monkeypatch, root, COMPLETE_PAGE)

    # act
    releasenotes.check()

    # assert
    said = capsys.readouterr().out
    assert "HEAD is " in said and "merge: si61-census" in said
    assert "v0.5.0     v0.4.0..v0.5.0" in said
    assert "v0.6.0     v0.5.0..HEAD" in said


def test_githubs_own_merge_at_head_is_named_as_the_pull_request_checkout(tmp_path, capsys, monkeypatch):
    """The exact surprise, reproduced: a `pull_request` run's HEAD is GitHub's merge of the branch with
    the base, so the range is the branch AS MERGED and carries whatever the base gained meanwhile. That
    sentence is printed instead of left for somebody to reconstruct from a red."""
    # arrange: a real merge commit wearing GitHub's machine-written subject
    root = _complete_release(tmp_path)
    left = _git(root, "rev-parse", "HEAD").strip()
    _merge(root, "pull-62", ["feat(#61): more of the census"],
           f"Merge {'a' * 40} into {left}")
    _product(monkeypatch, root, COMPLETE_PAGE)

    # act
    releasenotes.check()

    # assert
    said = capsys.readouterr().out
    assert "GitHub's own merge, which is what a `pull_request` run checks out" in said
    assert "not at your branch tip" in said


# --- the gate that ruled on nothing ----------------------------------------------------------------------

def test_a_run_that_ruled_on_nothing_is_red_rather_than_green(tmp_path, capsys, monkeypatch):
    """The defect this repository hunts most, in the one place a release-notes gate would hide it well.

    A floor above every release leaves the gate with nothing to measure, and a green there is a report
    that nobody looked. It is red instead, and the message says which of the three causes it is.
    """
    # arrange: a floor above every tag this repository carries
    root = _complete_release(tmp_path)
    _product(monkeypatch, root, COMPLETE_PAGE, manifest=MANIFEST.replace('from: "0.4.0"', 'from: "9.0.0"')
                                                  .replace('complete_from: "0.5.0"', 'complete_from: "9.0.0"'))

    # act
    rc = releasenotes.check()

    # assert
    said = capsys.readouterr().err
    assert rc == 1
    assert "ruled on NOTHING" in said
    assert "9.0.0" in said


def test_a_checkout_with_no_tags_is_diagnosed_as_the_checkout_and_not_as_the_page(tmp_path, capsys, monkeypatch):
    """A red that names the wrong cause costs more than no red at all, and this is where one was found.

    With no tag in the checkout, the rule about sections that promise an uninstallable version fires on
    EVERY section - correctly by its own terms and uselessly, because `git tag` answered nothing. A
    shallow clone does exactly that, and it is `actions/checkout`'s default. So the tag-less checkout is
    diagnosed first, by itself, and names `fetch-depth: 0` as the fix.
    """
    # arrange: a real repository, real merges, real page - and no tags
    root = _repo(tmp_path)
    _merge(root, "si40-workflows", ["feat(#40): the workflows"], "merge: si40-workflows")
    _product(monkeypatch, root, COMPLETE_PAGE)

    # act
    rc = releasenotes.check()

    # assert
    said = capsys.readouterr().err
    assert rc == 1
    assert "no `vX.Y.Z` tag at all" in said
    assert "fetch-depth: 0" in said
    assert "carry no tag and are not the one being prepared" not in said, \
        "the page must not be blamed for what the checkout did not fetch"


def test_a_missing_page_is_refused_by_the_path_the_manifest_named(tmp_path, capsys, monkeypatch):
    """The manifest says where the notes live, so a page that is not there is a broken declaration, and
    the message names the path rather than the mistake."""
    # arrange
    root = _complete_release(tmp_path)
    _product(monkeypatch, root, COMPLETE_PAGE)
    (root / "notes.md").unlink()

    # act
    rc = releasenotes.check()

    # assert
    said = capsys.readouterr().err
    assert rc == 1
    assert "notes.md" in said and "does not exist" in said


def test_a_checkout_git_cannot_read_is_a_failure_and_not_an_empty_answer(tmp_path, capsys, monkeypatch):
    """`git tag` in a directory that is no repository exits non-zero, and an empty answer there would
    read as "no releases" - a broken checkout coming out green. So it is a refusal with git's own words
    in it."""
    # arrange: a product tree that is not a git repository
    root = tmp_path / "product"
    root.mkdir()
    _product(monkeypatch, root, COMPLETE_PAGE)

    # act
    rc = releasenotes.check()

    # assert
    said = capsys.readouterr().err
    assert rc == 1
    assert "git tag" in said


def test_a_legitimate_prepared_release_is_not_blamed_for_a_stray_section_beneath_it(tmp_path, capsys,
                                                                                     monkeypatch):
    """A false positive on exactly the case the rule is supposed to treat as normal (found in review).

    The rule picks ONE documented-but-untagged version as legitimate - the release being prepared - and
    used to pick the lowest of them. That holds only while every untagged section is above the highest
    tag. Put a stray one BELOW it, which is the other half of the same rule's own subject, and the lowest
    is the stray: the legitimate prepared release is pushed to index 1 and reported as a promise nobody
    can install, while the section that really is one is reported beside it and looks like the pair.

    The release being prepared is the next one AFTER the highest tag, so that is what is selected now.
    Both offenders and neither innocent.
    """
    # arrange: v0.4.0 and v0.5.0 exist; the page documents a stray 0.3.0 and a correct prepared 0.6.0
    root = _complete_release(tmp_path)
    _product(monkeypatch, root, COMPLETE_PAGE.replace("## 0.4.0", "## 0.3.0\n\nA section for a release "
                                                      "nobody ever cut, si#40.\n\n## 0.4.0"))

    # act
    rc = releasenotes.check()

    # assert
    said = capsys.readouterr().err
    offenders = said.split("not the one being prepared: ")[1].split(" (highest tag")[0]

    assert rc == 1
    assert offenders == "v0.3.0", (
        "only the stray section promises a release nobody can install; 0.6.0 is the release being "
        f"prepared, which is the one case this rule exists to allow - the offenders were {offenders!r}")
    assert "being prepared: v0.6.0" in said, "and the message says which one it excused, by name"


def test_a_manifest_that_is_not_valid_yaml_is_a_sentence_and_not_a_traceback(tmp_path, capsys,
                                                                             monkeypatch):
    """The contract this module states everywhere: a gate's whole output is a return code and a sentence.

    `ProductContext.manifest_data()` raises on a manifest it cannot parse, and that raise used to travel
    straight out of `check()` - so a typo in a YAML file produced a Python traceback out of a CLI command,
    which is the failure declining to say what it knows. Found in review; no test reached it.
    """
    # arrange
    root = _complete_release(tmp_path)
    _product(monkeypatch, root, COMPLETE_PAGE, manifest="releases: [unclosed\n  page: nope\n")

    # act
    rc = releasenotes.check()

    # assert
    said = capsys.readouterr().err
    assert rc == 1
    assert "sample.yaml" in said


def test_a_page_that_is_not_utf_8_is_a_sentence_and_not_a_traceback(tmp_path, capsys, monkeypatch):
    """Same contract, the other unguarded read. A page written in some other encoding is a product's
    mistake to hear about, not a `UnicodeDecodeError` three frames down."""
    # arrange
    root = _complete_release(tmp_path)
    _product(monkeypatch, root, COMPLETE_PAGE)
    (root / "notes.md").write_bytes(b"## 0.5.0\n\nsi#40 und si#41 \xff\xfe were merged.\n")

    # act
    rc = releasenotes.check()

    # assert
    said = capsys.readouterr().err
    assert rc == 1
    assert "notes.md" in said and "UTF-8" in said


def test_a_page_that_is_a_directory_is_not_reported_as_missing(tmp_path, capsys, monkeypatch):
    """"does not exist" about a path that plainly does is the wrong sentence, and the two need different
    fixes: one is a typo in the manifest, the other is a path pointing one level too high."""
    # arrange
    root = _complete_release(tmp_path)
    _product(monkeypatch, root, COMPLETE_PAGE)
    (root / "notes.md").unlink()
    (root / "notes.md").mkdir()

    # act
    rc = releasenotes.check()

    # assert
    said = capsys.readouterr().err
    assert rc == 1
    assert "is a directory" in said
    assert "does not exist" not in said


def test_a_manifest_without_the_section_stops_the_gate_before_it_touches_git(tmp_path, capsys, monkeypatch):
    """A product that placed the command and declared nothing is told which three values it owes."""
    # arrange
    root = _complete_release(tmp_path)
    _product(monkeypatch, root, COMPLETE_PAGE, manifest="product: sample\nwords: 2\n")

    # act
    rc = releasenotes.check()

    # assert
    said = capsys.readouterr().err
    assert rc == 1
    assert "`releases:` section" in said


# --- si#270: the gate could only ever fail AFTER the merge, and asked for the wrong spelling -----------

def test_a_branch_is_refused_for_its_own_ticket_before_any_merge_commit_carries_it(tmp_path, capsys,
                                                                                   monkeypatch):
    """si#270 cause A, SEEN RED - and red on the branch, which is the whole point.

    Before this, `merges_in` walked `--merges` and a branch's own commits are not merges, so on a
    `pull_request` run they sat inside the range unread: the ticket entered the range the instant a merge
    commit for it existed and not one second earlier. The cost was measured on this repository - of the
    last 40 pushes to `main`, 6 were red and 5 of the 6 were this gate, each for a different number and
    each repaired from the NEXT branch along.

    The arrangement here is the `pull_request` checkout exactly: HEAD is GitHub's own merge of a branch
    that names si#77 with a base that has never heard of it, and the page does not mention 77.
    """
    # arrange: a branch naming a ticket, merged into HEAD the way GitHub's ephemeral merge is
    root = _complete_release(tmp_path)
    base = _git(root, "rev-parse", "HEAD").strip()
    _merge(root, "feat/77", ["feat(si#77): the work the notes forgot"], f"Merge {'b' * 40} into {base}")
    _product(monkeypatch, root, COMPLETE_PAGE)

    # act
    rc = releasenotes.check()

    # assert: refused, naming the ticket the BRANCH carries and no merge commit does
    said = capsys.readouterr().err
    assert rc == 1
    assert "missing: si#77" in said, said


def test_a_branch_whose_own_ticket_the_notes_do_name_is_green_on_the_branch(tmp_path, capsys,
                                                                            monkeypatch):
    """The green half, and it is what makes the red above worth having: writing the note IN the pull
    request that earns it now passes on the branch, instead of passing for the unrelated reason that
    nothing could see the ticket yet."""
    # arrange: the same branch, and a page that names it
    root = _complete_release(tmp_path)
    base = _git(root, "rev-parse", "HEAD").strip()
    _merge(root, "feat/77", ["feat(si#77): the work the notes describe"], f"Merge {'b' * 40} into {base}")
    _product(monkeypatch, root, COMPLETE_PAGE.replace("it carries si#61.", "it carries si#61 and si#77."))

    # act
    rc = releasenotes.check()

    # assert
    assert rc == 0, capsys.readouterr().err


def test_a_released_range_is_untouched_by_the_branch_reading(tmp_path, capsys, monkeypatch):
    """The assurance the repair must not spend. `branch_tickets` reads two parents of GitHub's OWN merge
    and of nothing else - so a range ending at a tag, and a HEAD that is an ordinary authored merge, are
    the populations they always were. A repair that quietly widened every range would refuse pages that
    have been correct for eleven releases."""
    # arrange: a normal, authored merge at HEAD - not GitHub's machine format
    root = _complete_release(tmp_path)
    _merge(root, "feat/78", ["feat(si#78): work nobody has to describe yet"],
           "merge: the branch, as a person would write it")

    # act
    carried = releasenotes.branch_tickets(root, "HEAD", releasenotes.Own("sample"))

    # assert
    assert carried == set(), "an authored merge at HEAD was read as a pull request checkout"
    assert releasenotes.branch_tickets(root, "v0.5.0", releasenotes.Own("sample")) == set(), "a tag was read as a pull request"


def test_a_merge_that_names_only_its_pull_request_is_asked_for_in_that_spelling(tmp_path, capsys,
                                                                                monkeypatch):
    """si#270 cause B, SEEN RED. `si#42` says *simplon issue 42*; a number that exists only in the
    subject GitHub composed is the PULL REQUEST's, and asking for `si#42` asks the author to write down a
    ticket that does not exist. Fourteen of the 109 section headings on this repository's own page did
    exactly that, one of them headed "The release guard asked for notes about pull requests".

    The demand does not weaken - the merge is still work the release carries and still has to be
    described. Only the spelling asked for is true now.
    """
    # arrange: a merge whose commits name nothing, so the only number is the pull request's
    root = _complete_release(tmp_path)
    _merge(root, "chore/tidy", ["chore: the CI job moves, and there is no ticket for it"],
           "Merge pull request #262 from marcozwyssig/chore/tidy")
    _product(monkeypatch, root, COMPLETE_PAGE)

    # act
    rc = releasenotes.check()

    # assert
    said = capsys.readouterr().err
    assert rc == 1
    assert "missing: #262 (pull request)" in said, said
    assert "si#262" not in said, f"the finding still asked for a ticket that does not exist: {said}"
    assert "would assert an issue of that number and there is none" in said, said


def test_naming_the_pull_request_in_that_spelling_satisfies_the_gate(tmp_path, capsys, monkeypatch):
    """The green half: `#262` in the section is accepted, so the honest spelling is a way through and not
    merely a nicer complaint."""
    # arrange
    root = _complete_release(tmp_path)
    _merge(root, "chore/tidy", ["chore: the CI job moves, and there is no ticket for it"],
           "Merge pull request #262 from marcozwyssig/chore/tidy")
    _product(monkeypatch, root, COMPLETE_PAGE.replace("it carries si#61.", "it carries si#61 and #262."))

    # act
    rc = releasenotes.check()

    # assert
    assert rc == 0, capsys.readouterr().err


def test_a_merge_whose_commits_name_a_ticket_is_still_asked_for_as_a_ticket(tmp_path, capsys,
                                                                            monkeypatch):
    """The other side of the same fork, because a rule that spells everything `#N` would be as wrong as
    one that spells everything `si#N`. The author's own number is a ticket and is asked for as one."""
    # arrange
    root = _complete_release(tmp_path)
    _merge(root, "feat/79", ["feat(si#79): the work, with its ticket in the subject"],
           "Merge pull request #263 from marcozwyssig/feat/79")
    _product(monkeypatch, root, COMPLETE_PAGE)

    # act
    rc = releasenotes.check()

    # assert
    said = capsys.readouterr().err
    assert rc == 1
    assert "missing: si#79" in said, said
    assert "#263" not in said, f"the pull request's number reached the finding: {said}"


# --- the spelling a missing ticket is asked for (si#1138) -------------------------------------------------

@pytest.mark.parametrize("subject, asked", [
    ("merge: si77-thing", "missing: si#77"),
    ("feat(si#77): the thing", "missing: si#77"),
    ("feat(#77): the thing", "missing: #77"),
    ("feat(ac#77): the thing", "missing: #77"),
])
def test_a_missing_ticket_is_asked_for_in_the_spelling_its_merge_used(tmp_path, capsys, monkeypatch,
                                                                      subject, asked):
    """No product knowledge: the range's own subjects say whether a number is `si#N` or `#N`. cleon-firn's
    `#199` was asked for as `si#199`, which names simplon's issue 199."""
    # arrange
    root = _repo(tmp_path)
    _git(root, "tag", "v0.4.0")
    _merge(root, "si40-workflows", ["feat(#40): the workflows"], "merge: si40-workflows")
    _git(root, "tag", "v0.5.0")
    _merge(root, "work", ["the work"], subject)
    _product(monkeypatch, root, COMPLETE_PAGE.replace("The release being prepared, and it carries si#61.",
                                                      "The release being prepared."))

    # act
    rc = releasenotes.check()

    # assert
    said = capsys.readouterr().err
    assert rc == 1
    assert asked in said, said
    if asked == "missing: #77":
        assert "si#77" not in said


# --- another repository's ticket (si#1352) --------------------------------------------------------------------

def test_another_repositorys_ticket_is_not_asked_for(tmp_path, capsys, monkeypatch):
    """cleon-firn's v0.3.0 was asked for `#1350` because a commit said `simplon#1350`."""
    # arrange
    root = _complete_release(tmp_path)
    _merge(root, "pin", ["chore: the pin"], "merge: the pin for simplon#1350 and acme/netctl#2174 (#61)")
    _product(monkeypatch, root, COMPLETE_PAGE)

    # act
    rc = releasenotes.check()

    # assert
    said = capsys.readouterr()
    assert rc == 0, said.out + said.err


def test_another_repositorys_ticket_in_the_notes_does_not_stand_for_the_products_own(tmp_path, capsys, monkeypatch):
    """The quiet half: `netctl#61` in the section satisfied the demand for this product's 61."""
    # arrange
    root = _complete_release(tmp_path)
    _product(monkeypatch, root, COMPLETE_PAGE.replace("it carries si#61", "it carries netctl#61"))

    # act
    rc = releasenotes.check()

    # assert
    said = capsys.readouterr().err
    assert rc == 1
    assert "missing: si#61" in said
    assert "The section does write netctl#61, which is read as another repository's ticket" in said


def test_a_merge_that_names_only_another_repositorys_ticket_names_none_and_hears_why(tmp_path, capsys, monkeypatch):
    # arrange
    root = _complete_release(tmp_path)
    _merge(root, "pin", ["chore: the pin"], "merge: the pin for simplon#1350")
    _product(monkeypatch, root, COMPLETE_PAGE)

    # act
    rc = releasenotes.check()

    # assert
    said = capsys.readouterr().err
    assert rc == 1
    assert "these merges name no ticket in their subject" in said
    assert "'merge: the pin for simplon#1350' (it names only another repository's: simplon#1350)" in said


def test_a_pull_request_whose_commits_name_only_another_repositorys_ticket_is_asked_for_by_its_number(
        tmp_path, capsys, monkeypatch):
    """GitHub's button: the commits name nothing of this product, so the pull request's number is what is left,
    as for a pull request whose commits name nothing at all."""
    # arrange
    root = _complete_release(tmp_path)
    _merge(root, "pin", ["chore: the pin (simplon#1350)"], "Merge pull request #90 from acme/pin")
    _product(monkeypatch, root, COMPLETE_PAGE)

    # act
    rc = releasenotes.check()

    # assert
    said = capsys.readouterr().err
    assert rc == 1
    assert "missing: #90 (pull request) (it names only another repository's: simplon#1350)" in said


# --- si#1193: a patch of an older line ------------------------------------------------------------------------

def _older_line(tmp_path: Path) -> Path:
    """v0.4.0 and v0.5.0, then v0.6.0 cut from main; `release/v0.5` opened at v0.5.0 carries a fix for si#70 that is
    the patch 0.5.1 being prepared (si#1170's line branch). HEAD is the line's branch."""
    root = _complete_release(tmp_path)
    _git(root, "tag", "v0.6.0")
    _git(root, "checkout", "-q", "-b", "release/v0.5", "v0.5.0")
    _git(root, "checkout", "-q", "-b", "si70-fix")
    (root / "fix.txt").write_text("fix", encoding="utf-8")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "fix(#70): the fix")
    _git(root, "checkout", "-q", "release/v0.5")
    _git(root, "merge", "-q", "--no-ff", "-m", "merge: si70-fix", "si70-fix")
    return root


LINE_PAGE = """---
title: "Releases"
---

## 0.5.1

The patch being prepared on its line, and it carries si#70.

## 0.5.0

si#40 brought the workflows and si#41 the thing.

## 0.4.0

Prose written before the rule, naming no numbers at all.
"""

MAIN_PAGE = LINE_PAGE.replace("## 0.5.1", "## 0.6.0\n\nThe newest line, si#61.\n\n## 0.5.1")


def test_a_patch_prepared_on_an_older_lines_branch_passes(tmp_path, capsys, monkeypatch):
    """si#1193: on `release/v0.5` after v0.6.0, the page documents the patch 0.5.1 below the highest tag and knows
    nothing of 0.6.0 - both were red before: 0.6.0 "released but not on the page", 0.5.1 "not the one being
    prepared"."""
    # arrange
    root = _older_line(tmp_path)
    _product(monkeypatch, root, LINE_PAGE)

    # act
    rc = releasenotes.check()

    # assert
    said = capsys.readouterr()
    assert rc == 0, said.out + said.err
    assert "HEAD is on an older release line than v0.6.0" in said.out
    assert "v0.5.0..HEAD" in said.out


def test_a_second_untagged_patch_of_an_older_line_is_still_refused(tmp_path, capsys, monkeypatch):
    # arrange
    root = _older_line(tmp_path)
    _product(monkeypatch, root, LINE_PAGE.replace("## 0.5.1", "## 0.5.2\n\nAnother, si#70.\n\n## 0.5.1"))

    # act
    rc = releasenotes.check()

    # assert
    said = capsys.readouterr().err
    assert rc == 1
    assert "not the one being prepared: v0.5.2 (highest tag: v0.6.0, being prepared: v0.5.1)" in said


def test_an_older_lines_patch_carried_to_main_is_measured_over_its_lines_branch(tmp_path, capsys, monkeypatch):
    """si#1193: the default branch's page carries the 0.5.1 section before the tag; its range is the line's branch
    as origin has it, not main's history since v0.5.0 (which holds si#61 and would ask 0.5.1 to name it)."""
    # arrange
    root = _older_line(tmp_path)
    _git(root, "update-ref", "refs/remotes/origin/release/v0.5", "release/v0.5")
    _git(root, "checkout", "-q", "main")
    _product(monkeypatch, root, MAIN_PAGE)

    # act
    rc = releasenotes.check()

    # assert
    said = capsys.readouterr()
    assert rc == 0, said.out + said.err
    assert "v0.5.0..origin/release/v0.5" in said.out
    assert "older release line" not in said.out, "main carries the newest line's tag"


def test_an_older_lines_patch_on_main_without_its_branch_is_refused_and_says_so(tmp_path, capsys, monkeypatch):
    # arrange: the line's branch was never fetched into this checkout
    root = _older_line(tmp_path)
    _git(root, "checkout", "-q", "main")
    _product(monkeypatch, root, MAIN_PAGE)

    # act
    rc = releasenotes.check()

    # assert
    said = capsys.readouterr().err
    assert rc == 1
    assert "v0.5.1 is a patch of release/v0.5, which this checkout does not carry as origin/release/v0.5" in said


# --- squash merges (si#1374) -------------------------------------------------------------------------------

def _push(root: Path, subject: str) -> str:
    """One ordinary commit on `main`: what a squash merge leaves, and what a direct push leaves."""
    with (root / "line.txt").open("a", encoding="utf-8") as line:
        line.write(subject + "\n")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", subject)
    return _git(root, "rev-parse", "HEAD").strip()


def _after_a_release(tmp_path: Path) -> Path:
    """0.5.0 released and complete, and nothing since: each test puts its own commits into 0.6.0's range."""
    root = _repo(tmp_path)
    _git(root, "tag", "v0.4.0")
    _merge(root, "si40-workflows", ["feat(#40): the workflows"], "merge: si40-workflows")
    _merge(root, "si41-thing", ["feat(#41): the thing"], "merge: the thing (si#41)")
    _git(root, "tag", "v0.5.0")
    return root


def _verdict(monkeypatch, capsys, root: Path, says: str) -> tuple[int, str]:
    """The gate's rc and everything it said, with `says` as the 0.6.0 section."""
    _product(monkeypatch, root, COMPLETE_PAGE.replace("The release being prepared, and it carries si#61.", says))
    capsys.readouterr()
    rc = releasenotes.check()
    said = capsys.readouterr()
    return rc, said.out + said.err


def test_a_squash_the_section_leaves_out_is_refused_and_named_it_is_green(tmp_path, capsys, monkeypatch):
    """The ticket's own case: a range of squash merges read as "0 merges, 0 tickets" and was complete."""
    # arrange
    root = _after_a_release(tmp_path)
    _push(root, "chore: the pin (#204)")
    _push(root, "fix: the check (#207)")

    # act
    short, refused = _verdict(monkeypatch, capsys, root, "The pin (#204).")
    full, accepted = _verdict(monkeypatch, capsys, root, "The pin (#204) and the check (#207).")

    # assert
    assert short == 1, refused
    assert "missing: #207 (at the end of 'fix: the check (#207)')" in refused
    assert full == 0, accepted
    assert "0 merges, 2 squashed pull requests, 2 tickets, 2 named" in accepted


def test_a_mixed_range_holds_the_merge_and_the_squash(tmp_path, capsys, monkeypatch):
    # arrange
    root = _after_a_release(tmp_path)
    _merge(root, "si61-census", ["feat(#61): the census"], "merge: si61-census")
    _push(root, "fix: the check (#207)")

    # act
    without_the_squash, one = _verdict(monkeypatch, capsys, root, "si#61.")
    without_the_merge, other = _verdict(monkeypatch, capsys, root, "#207.")
    both, accepted = _verdict(monkeypatch, capsys, root, "si#61 and #207.")

    # assert
    assert without_the_squash == 1 and "missing: #207" in one, one
    assert without_the_merge == 1 and "missing: si#61" in other, other
    assert both == 0, accepted
    assert "1 merge, 1 squashed pull request, 2 tickets, 2 named" in accepted


def test_a_range_of_merge_commits_only_answers_as_before(tmp_path, capsys, monkeypatch):
    # arrange
    root = _complete_release(tmp_path)

    # act
    rc, said = _verdict(monkeypatch, capsys, root, "si#61.")

    # assert
    assert rc == 0, said
    assert "v0.4.0..v0.5.0  2 merges, 2 tickets, 2 named" in said
    assert "v0.5.0..HEAD  1 merge, 1 ticket, 1 named" in said
    assert "squashed" not in said and "names no pull request" not in said
    assert said.rstrip().endswith("names every change its range carries")


@pytest.mark.parametrize("subject, section, rc", [
    ("fix: the check (#12) (#34)", "#34", 0),  # the last number is the pull request
    ("fix: the check (#12) (#34)", "#12", 0),  # and 12 is the ticket its title carries
    ("fix: the check (#12) (#34)", "#99", 1),
    ("fix: the check (#12, #13) (#34)", "#12", 1),  # every ticket, as for a merge
    ('Revert "fix: the check (#12)" (#34)', "#34", 0),
    ('Revert "fix: the check (#12)" (#34)', "#12", 1),  # 12 is the change that was taken back
    ("chore: bump othertool#12 (#34)", "#12", 1),  # another repository's ticket
    ("chore: bump othertool#12 (#34)", "#34", 0),
])
def test_which_number_of_a_squash_subject_names_it(tmp_path, capsys, monkeypatch, subject, section, rc):
    # arrange
    root = _after_a_release(tmp_path)
    _push(root, subject)

    # act
    found, said = _verdict(monkeypatch, capsys, root, f"The change ({section}).")

    # assert
    assert found == rc, said


def test_a_direct_push_beside_a_change_is_said_and_green(tmp_path, capsys, monkeypatch):
    # arrange
    root = _after_a_release(tmp_path)
    _push(root, "fix: the check (#207)")
    sha = _push(root, "docs: a typo")

    # act
    rc, said = _verdict(monkeypatch, capsys, root, "#207.")

    # assert
    assert rc == 0, said
    assert f"{sha[:8]} 'docs: a typo' names no pull request" in said
    assert "not ruled on: 1 commit without a pull request" in said


def test_a_range_the_check_can_read_nothing_in_is_refused_with_the_way_out(tmp_path, capsys, monkeypatch):
    # arrange
    root = _after_a_release(tmp_path)
    _push(root, "docs: a typo")

    # act
    prepared, open_range = _verdict(monkeypatch, capsys, root, "A typo.")
    _git(root, "tag", "v0.6.0")
    released, closed_range = _verdict(monkeypatch, capsys, root, "A typo.")

    # assert
    assert prepared == 1
    assert "v0.5.0..HEAD: this range holds 1 commit and no change this check can read" in open_range
    assert "through a pull request" in open_range
    assert released == 1
    assert "raise `releases: complete_from:` above 0.6.0" in closed_range


def test_an_empty_range_is_green(tmp_path, capsys, monkeypatch):
    # arrange
    root = _after_a_release(tmp_path)

    # act
    rc, said = _verdict(monkeypatch, capsys, root, "Nothing yet.")

    # assert
    assert rc == 0, said
    assert "v0.5.0..HEAD  0 merges, 0 tickets, 0 named" in said


@pytest.mark.parametrize("base", [None, "docs: a typo", "fix: the check (#207)"])
def test_the_branch_behind_githubs_own_merge_is_no_finding(tmp_path, capsys, monkeypatch, base):
    """A `pull_request` checkout: the branch is the ephemeral merge's SECOND parent, so its commits are neither
    squashes nor direct pushes. What stands on the base is read as ever."""
    # arrange
    root = _after_a_release(tmp_path)
    _git(root, "checkout", "-q", "-b", "work")
    (root / "work.txt").write_text("work", encoding="utf-8")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "feat(#62): the work")
    (root / "work.txt").write_text("more", encoding="utf-8")
    _git(root, "commit", "-q", "-a", "-m", "wip")
    tip = _git(root, "rev-parse", "HEAD").strip()
    _git(root, "checkout", "-q", "main")
    if base:
        _push(root, base)
    onto = _git(root, "rev-parse", "HEAD").strip()
    _git(root, "merge", "-q", "--no-ff", "-m", f"Merge {tip} into {onto}", "work")

    # act
    rc, said = _verdict(monkeypatch, capsys, root, "#62 and #207.")

    # assert
    assert rc == 0, said
    assert "'wip'" not in said and "'feat(#62): the work'" not in said
    assert ("1 squashed pull request" in said) == (base == "fix: the check (#207)")
    assert ("'docs: a typo' names no pull request" in said) == (base == "docs: a typo")
