"""`test:release-notes` - the product's declaration, and the mechanism it is measured with (si#89, si#103).

WHAT IS UNDER TEST HERE, and the split is the whole of si#89. `declared()` is the seam the PRODUCT
reaches through: three values in a `releases:` section, refused by name when they are missing or
malformed. Everything below it is MECHANISM - which versions a repository has, which a page documents,
what lies in the range between two tags, and what a merge subject names - and none of it knows a product.

THE REPOSITORIES ARE REAL. Every mechanism test builds a git repository in `tmp_path` with real commits,
real merges made by `git merge --no-ff -m <subject>` and real tags, and asks the mechanism about it. A
test that handed `tickets_of` a string it had just written would prove that a regex matches a literal,
which is not the claim: the claim is about what `git log` says of a merge GitHub made, and only a merge
can answer that. si#103 in particular is unprovable any other way - its whole subject is the relationship
between a merge commit's SUBJECT and the commits it brought in, and a string has no second parent.

AAA throughout, per the house convention.
"""
from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from simplon.manifest import context
from simplon.tasks import release, releasenotes
from simplon.kernel.run import Result

from conftest import ROOT  # noqa: F401  (keeps the src tree on sys.path)

#: The product every test here is, as its context and its origin URL would name it.
OWN = releasenotes.Own("sample", "github.com/marcozwyssig/sample")


# --- a real repository, built for each test ---------------------------------------------------------

def _git(root: Path, *args: str) -> str:
    out = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, check=True)
    return out.stdout


def _repo(tmp_path: Path) -> Path:
    """An empty git repository with an identity, so commits and merges can actually be made."""
    root = tmp_path / "product"
    root.mkdir()
    _git(root, "init", "-q", "-b", "main")
    _git(root, "config", "user.email", "guard@example.com")
    _git(root, "config", "user.name", "The Guard")
    _git(root, "config", "commit.gpgsign", "false")
    return root


def _commit(root: Path, subject: str, *, path: str = "work.txt") -> str:
    (root / path).write_text(subject, encoding="utf-8")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", subject)
    return _git(root, "rev-parse", "HEAD").strip()


def _merge(root: Path, branch: str, subjects: list[str], merge_subject: str) -> str:
    """A real branch carrying `subjects`, merged back with `merge_subject` as the merge commit's own.

    `--no-ff` is what makes it a merge commit with two parents, which is the only shape `tickets_of` can
    read one level down through.
    """
    _git(root, "checkout", "-q", "-b", branch)
    for subject in subjects:
        _commit(root, subject, path=f"{branch.replace('/', '-')}.txt")
    _git(root, "checkout", "-q", "main")
    _git(root, "merge", "-q", "--no-ff", "-m", merge_subject, branch)
    return _git(root, "rev-parse", "HEAD").strip()


def _manifest(monkeypatch, root: Path, body: str) -> None:
    """Register the tree as the process' product, through `monkeypatch` rather than `set_current`.

    `set_current` is a module global and would leak the product built for one test into the next; pytest
    reverts a monkeypatched attribute at the end of the test that set it. Same shape as
    `tests/test_tasks_artifact.py` and `tests/test_buildfiles_e2e.py`.
    """
    (root / "sample.yaml").write_text(body, encoding="utf-8")
    monkeypatch.setattr(context, "_current",
                        context.ProductContext("sample", root, root / "sample.yaml"))


THREE_KEYS = """
product: sample
words: 2
releases:
  page: "notes.md"
  from: "0.4.0"
  complete_from: "0.5.0"
"""


# --- the product's declaration ----------------------------------------------------------------------

def test_the_three_declared_values_are_read_back_as_the_product_wrote_them(tmp_path, monkeypatch):
    """The whole of what a product says, and the whole of what the kernel may know about it."""
    # arrange
    root = _repo(tmp_path)
    _manifest(monkeypatch, root, THREE_KEYS)

    # act
    spec = releasenotes.declared(context.current().manifest_data())

    # assert
    assert spec is not None
    assert spec.page == root / "notes.md"
    assert spec.first == (0, 4, 0)
    assert spec.complete_from == (0, 5, 0)


def test_a_manifest_with_no_releases_section_is_refused_naming_the_three_keys(tmp_path, capsys, monkeypatch):
    """A product that placed the command and declared nothing gets a sentence, not a traceback.

    The refusal is at RUN time rather than at load, deliberately: the section is read inside the body,
    the same shape `tasks.artifact` reads `artifacts:` with, so no load-time refusal is added and the
    kernel's refusal census keeps its counts. A product only meets this by asking for the gate.
    """
    # arrange
    root = _repo(tmp_path)
    _manifest(monkeypatch, root, "product: sample\nwords: 2\n")

    # act
    spec = releasenotes.declared(context.current().manifest_data())

    # assert
    captured = capsys.readouterr()
    said = captured.out + captured.err
    assert spec is None
    assert "releases" in said
    assert "page" in said and "from" in said and "complete_from" in said


@pytest.mark.parametrize("missing", ["page", "from", "complete_from"])
def test_each_missing_key_is_refused_by_its_own_name(tmp_path, capsys, monkeypatch, missing):
    """Three values and three refusals: "something is wrong with your manifest" is not a diagnosis."""
    # arrange
    root = _repo(tmp_path)
    _manifest(monkeypatch, root, "\n".join(line for line in THREE_KEYS.splitlines()
                              if not line.strip().startswith(f"{missing}:")))

    # act
    spec = releasenotes.declared(context.current().manifest_data())

    # assert
    assert spec is None
    captured = capsys.readouterr()
    assert missing in captured.out + captured.err


@pytest.mark.parametrize("value", ["0.4", "v0.4.0", "latest", "0.4.0.1", ""])
def test_a_floor_that_is_not_a_three_part_version_is_refused_with_the_value_in_it(tmp_path, capsys,
                                                                                    monkeypatch, value):
    """`from:` is a VERSION, spelled the way the page spells its headings - not the tag, not a range.

    `v0.4.0` is refused too, and that is the interesting one: the tag carries the `v`, the heading does
    not, and a product that wrote the tag here would get a floor that matches no section at all.
    """
    # arrange
    root = _repo(tmp_path)
    _manifest(monkeypatch, root, THREE_KEYS.replace('from: "0.4.0"', f'from: "{value}"'))

    # act
    spec = releasenotes.declared(context.current().manifest_data())

    # assert
    captured = capsys.readouterr()
    said = captured.out + captured.err
    assert spec is None
    assert "from" in said
    assert (value in said) if value else True


def test_a_completeness_floor_below_the_notes_floor_is_refused(tmp_path, capsys, monkeypatch):
    """It would excuse nothing and mean nothing: a section below `from` is not required to exist at all,
    so requiring it to be COMPLETE is a statement about a section the same manifest says may be absent."""
    # arrange
    root = _repo(tmp_path)
    _manifest(monkeypatch, root, THREE_KEYS.replace('complete_from: "0.5.0"', 'complete_from: "0.3.0"'))

    # act
    spec = releasenotes.declared(context.current().manifest_data())

    # assert
    captured = capsys.readouterr()
    said = captured.out + captured.err
    assert spec is None
    assert "complete_from" in said and "0.3.0" in said and "0.4.0" in said


def test_the_two_floors_may_be_equal_and_then_nothing_is_excused(tmp_path, monkeypatch):
    """A product adopting the guard from its first release excuses nothing, and says so by writing the
    same number twice. The excused set is the GAP between the two floors, so an empty gap is the normal
    state rather than a special case - which is the reason there is no exemption LIST to grow quietly."""
    # arrange
    root = _repo(tmp_path)
    _manifest(monkeypatch, root, THREE_KEYS.replace('complete_from: "0.5.0"', 'complete_from: "0.4.0"'))

    # act
    spec = releasenotes.declared(context.current().manifest_data())

    # assert
    assert spec is not None
    assert spec.first == spec.complete_from == (0, 4, 0)


@pytest.mark.parametrize("page", ["/etc/passwd", "../outside/notes.md"])
def test_a_page_outside_the_product_root_is_refused(tmp_path, capsys, monkeypatch, page):
    """The path is only ever READ, so this is diagnosis rather than protection: a manifest naming a file
    outside its own checkout as its release notes is broken, and saying so costs a product nothing."""
    # arrange
    root = _repo(tmp_path)
    _manifest(monkeypatch, root, THREE_KEYS.replace('page: "notes.md"', f'page: "{page}"'))

    # act
    spec = releasenotes.declared(context.current().manifest_data())

    # assert
    captured = capsys.readouterr()
    said = captured.out + captured.err
    assert spec is None
    assert "page" in said


# --- the mechanism: what the repository says ---------------------------------------------------------

def test_only_a_three_part_v_tag_counts_as_a_released_version(tmp_path):
    """The tag IS the version (si#3), so `git tag` is the authority - but not every tag is a release.

    A release candidate and a stray local tag are neither released versions nor mistakes; they are
    simply not what the page documents, and counting them would demand a section for each.
    """
    # arrange
    root = _repo(tmp_path)
    _commit(root, "feat(#1): the first thing")
    for name in ("v0.4.0", "v0.5.0", "v0.5.0-rc1", "scratch", "0.6.0"):
        _git(root, "tag", name)

    # act
    found = releasenotes.released_versions(root)

    # assert
    assert found == [(0, 4, 0), (0, 5, 0)]


@pytest.mark.parametrize("tag", ["v01.2.3", "v1.02.3", "v1.2.03", "v00.1.0", "v١.2.3"])
def test_a_tag_release_check_refuses_is_no_released_version_either(tmp_path, tag):
    """si#660: `release.VERSION` is the one rule for a version. The notes once read `v01.2.3` as `(1, 2, 3)`
    and spelled it back as `v1.2.3`, a tag that does not exist, so the range named nothing git knows."""
    # arrange
    root = _repo(tmp_path)
    _commit(root, "feat(#1): the first thing")
    _git(root, "tag", "v0.4.0")
    _git(root, "tag", tag)

    # act
    found = releasenotes.released_versions(root)

    # assert
    assert release.VERSION.fullmatch(tag) is None
    assert found == [(0, 4, 0)]
    assert releasenotes.version_of(tag[1:]) is None


def test_merges_in_a_range_are_the_merge_commits_and_not_the_work_behind_them(tmp_path):
    """A merge is the unit a release is assembled from: work happens on a branch and ARRIVES in one
    commit. Counting the commits instead would count a branch's internal history, which nobody promised
    to describe."""
    # arrange
    root = _repo(tmp_path)
    _commit(root, "chore: the root commit")
    _git(root, "tag", "v0.4.0")
    _merge(root, "si40-workflows", ["feat(#40): one", "feat(#40): two"], "merge: si40-workflows")
    _merge(root, "si41-thing", ["feat(#41): one"], "merge: the thing (si#41)")

    # act
    found = releasenotes.merges_in(root, "v0.4.0", "HEAD")

    # assert: two merges, newest first, and neither of the three authored commits among them
    assert [subject for _, subject in found] == ["merge: the thing (si#41)", "merge: si40-workflows"]


def test_githubs_own_ephemeral_merge_is_out_of_the_population(tmp_path):
    """The one merge in a range that no author wrote and no author can fix (si#97).

    CI runs on `pull_request`, and that event checks out `refs/pull/N/merge` - a
    commit GitHub creates on the fly to test the branch against the base. It is HEAD in that checkout, so
    it lands inside the prepared release's range, and its subject is machine-written with no place to put
    a ticket. It is not a change the release carries; it is the scaffolding the run is built on.
    """
    # arrange: the exact machine format, on a real merge commit
    root = _repo(tmp_path)
    _commit(root, "chore: the root commit")
    _git(root, "tag", "v0.4.0")
    ephemeral = ("Merge 528027af46caeab8a57bad0e9f8ce41852b67599 into "
                 "d128e1bcba34a7f6d4f9c5dd24cd37fbcd116d38")
    _merge(root, "si42-work", ["feat(#42): the work"], ephemeral)

    # act
    found = releasenotes.merges_in(root, "v0.4.0", "HEAD")

    # assert
    assert releasenotes.is_githubs_own_merge(ephemeral)
    assert found == []


def test_a_subject_a_person_wrote_is_never_mistaken_for_githubs_own(tmp_path):
    """The assurance the skip must not spend. The skip is the EXACT machine format and nothing near it:
    a short hash, a branch name, or any word past the second hash means a human wrote the subject, and a
    human can write the number in."""
    # arrange
    written_by_a_human = [
        "Merge branch 'main' into aufraeumen",
        "merge: aufraeumen",
        "Merge 528027a into d128e1b",
        ("Merge 528027af46caeab8a57bad0e9f8ce41852b67599 into "
         "d128e1bcba34a7f6d4f9c5dd24cd37fbcd116d38 (manual)"),
        ("Merge 528027af46caeab8a57bad0e9f8ce41852b67599 into "
         "zzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzz"),
    ]

    # act
    skipped = [subject for subject in written_by_a_human
               if releasenotes.is_githubs_own_merge(subject)]

    # assert
    assert not any(releasenotes.tickets_in(subject, OWN) for subject in written_by_a_human), \
        "the premise: none of these names a ticket, so each one is a merge the rule has to catch"
    assert skipped == []


@pytest.mark.parametrize("subject, expected", [
    ("merge: die Gruppenmitgliedschaft gehoert zum Install (#87)", {87}),
    ("merge: the thing (si#87)", {87}),
    ("Merge remote-tracking branch 'origin/main' into si40-workflows", {40}),
    ("merge: si51-modulkoepfe", {51}),
])
def test_the_three_spellings_a_subject_names_a_ticket_in(subject, expected):
    """`#40`, `si#40` and the `si40-` branch name GitHub writes into a default merge subject. It is
    MEASURED which source is complete rather than chosen: over `v0.4.0..v0.5.0` in this repository, both
    spellings together produce exactly the fourteen merges, `#N` alone leaves one merge naming nothing,
    and reading BODIES adds five tickets from earlier releases that the section correctly never names."""
    # arrange / act / assert
    assert releasenotes.tickets_in(subject, OWN) == expected


@pytest.mark.parametrize("text, expected", [
    ("fix(#12): it", {12}),
    ("fix(si#12): it", {12}),
    ("fix(ac#12): it", {12}),
    ("fix(AC#12): it", {12}),
    ("si#1/si#2", {1, 2}),
    ("#1/#2, #3-#4", {1, 2, 3, 4}),
    ("the pre-#12 state", {12}),
    ("sample#12", {12}),
    ("Sample#12", {12}),
    ("marcozwyssig/sample#12", {12}),
    ("netctl#12", set()),
    ("fix(netctl#12): it", set()),
    ("cleon-firn#12", set()),
    ("marcozwyssig/netctl#12", set()),
    ("someone/sample#12", set()),
    ("not-sample#12", set()),
    ("cfn#12", set()),
    ("[netctl#12](https://github.com/marcozwyssig/netctl/issues/12)", set()),
    ("si#1/netctl#2", {1}),
    ("netctl#2/si#1", {1}),
])
def test_what_stands_before_the_number_says_whose_ticket_it_is(text, expected):
    """si#1352: another repository's ticket is not this product's, in a subject and in the notes alike."""
    # arrange / act / assert
    assert releasenotes.tickets_in(text, OWN) == expected


@pytest.mark.parametrize("url", [
    "https://github.com/acme/widgets.git",
    "https://github.com/acme/widgets/",
    "https://bot:s3cret@github.com/acme/widgets",
    "git@github.com:acme/widgets.git",
    "ssh://git@ghe.example.com:22/acme/widgets.git",
])
def test_the_repository_is_an_own_name_beside_the_products(tmp_path, capsys, url):
    """A product `sample` in the repository `acme/widgets`: both names are its own, and the run says which."""
    # arrange
    root = _repo(tmp_path)
    _git(root, "remote", "add", "origin", url)

    # act
    own = releasenotes.own_of(root, "sample")

    # assert
    said = capsys.readouterr()
    assert releasenotes.tickets_in("sample#1 widgets#2 acme/widgets#3 other/widgets#4 gets#5", own) == {1, 2, 3}
    assert "`acme/widgets#N`" in said.out + said.err
    assert "s3cret" not in said.out + said.err


def test_a_checkout_without_an_origin_says_which_names_it_cannot_know(tmp_path, capsys):
    # arrange
    root = _repo(tmp_path)

    # act
    own = releasenotes.own_of(root, "sample")

    # assert
    said = capsys.readouterr()
    assert releasenotes.tickets_in("sample#1 #2 acme/sample#3", own) == {1, 2}
    assert "no `origin` URL" in said.out + said.err


def test_an_origin_git_could_not_read_is_no_missing_origin(tmp_path, monkeypatch):
    # arrange
    monkeypatch.setattr(releasenotes.gitops, "git", lambda root, *args: Result(rc=128, out="", err="fatal: bad config"))

    # act / assert
    with pytest.raises(RuntimeError, match="bad config"):
        releasenotes.own_of(tmp_path, "sample")


def test_the_generated_notes_do_not_list_another_repositorys_ticket_as_an_own_one(tmp_path):
    # arrange
    root = _repo(tmp_path)
    _commit(root, "start")
    _git(root, "tag", "v0.1.0")
    _merge(root, "work", ["the work"], "Merge the pin (#12, netctl#34)")

    # act
    text = releasenotes.render(root, "v0.2.0", OWN)

    # assert
    assert "- Merge the pin (#12, netctl#34) (#12)\n" in text


def test_a_web_merge_is_read_from_the_commits_it_brought_and_not_from_its_pull_request_number(tmp_path):
    """si#103, and it is proven on a real merge because nothing else can prove it.

    A pull request merged from GitHub's web interface gets `Merge pull request #N from <branch>`. The
    number there is the PULL REQUEST's - a statement about the vorgang, not about the work - so the
    notes PR names ITSELF, and no notes could have anticipated their own merge. A follow-up PR would
    bring its own number too; the regress has no floor. v0.8.0 died on exactly this.

    So a subject GitHub composed is not read as a statement. The commits it brought in are, because that
    is where the author wrote what the work was.
    """
    # arrange: the real shape - a notes branch for si#92, merged as pull request #94
    root = _repo(tmp_path)
    _commit(root, "chore: the root commit")
    sha = _merge(root, "docs/92-the-0-8-0-notes", ["docs(#92): the 0.8.0 notes"],
                 "Merge pull request #94 from marcozwyssig/docs/92-the-0-8-0-notes")
    subject = "Merge pull request #94 from marcozwyssig/docs/92-the-0-8-0-notes"

    # act
    named = releasenotes.tickets_of(root, sha, subject, OWN)

    # assert
    assert 94 in releasenotes.tickets_in(subject, OWN), "the premise: the PR number IS in the subject"
    assert named == {92}, "the author's own number, and not the one GitHub wrote"


def test_a_web_merge_whose_commits_name_nothing_falls_back_to_its_number(tmp_path):
    """Several merges from before the convention name nothing in their commits either. Dropping them
    would EXCUSE work rather than describe it, so the number in the subject is the floor."""
    # arrange
    root = _repo(tmp_path)
    _commit(root, "chore: the root commit")
    sha = _merge(root, "feat/release-asset", ["wip", "more wip"],
                 "Merge pull request #72 from marcozwyssig/feat/release-asset")

    # act
    named = releasenotes.tickets_of(root, sha, "Merge pull request #72 from marcozwyssig/feat/release-asset", OWN)

    # assert
    assert named == {72}


def test_an_authored_merge_subject_is_still_read_exactly_as_written(tmp_path):
    """The assurance does not weaken. What a person wrote is still what the range is measured against;
    it is simply looked for where the author wrote it."""
    # arrange
    root = _repo(tmp_path)
    _commit(root, "chore: the root commit")
    sha = _merge(root, "si87-install", ["chore: something nobody numbered"],
                 "merge: die Gruppenmitgliedschaft gehoert zum Install (#87)")

    # act
    named = releasenotes.tickets_of(root, sha, "merge: die Gruppenmitgliedschaft gehoert zum Install (#87)", OWN)

    # assert: the subject wins, and the un-numbered commit behind it is never consulted
    assert named == {87}


# --- the mechanism: what the page says ---------------------------------------------------------------

PAGE = """---
title: "Releases"
---

Notes start at 0.4.0, and every section from 0.5.0 on names its tickets.

## 0.6.0

The one being prepared, naming si#61.

## 0.5.0

Naming si#40 and si#41.

## 0.4.0

Prose, and no numbers at all.
"""


def test_a_section_is_a_heading_and_everything_under_it_up_to_the_next():
    """Each `## X.Y.Z` heading's body. What is in it is never judged - only searched for numbers."""
    # arrange / act
    found = releasenotes.sections(PAGE)

    # assert
    assert sorted(found) == [(0, 4, 0), (0, 5, 0), (0, 6, 0)]
    assert "si#40" in found[(0, 5, 0)] and "si#61" not in found[(0, 5, 0)]


def test_a_released_range_ends_at_its_own_tag_and_the_prepared_one_at_head(tmp_path):
    """A RELEASED version's range ends at its own tag. The one documented version that is NOT tagged is
    the release being prepared, and its range ends at `HEAD`, because that is what the tag will point at.
    Writing the notes before the tag is the workflow (si#3), so the prepared section has to be measurable
    before there is anything to measure it against.

    A version with no earlier tag is skipped: its range has no lower end, so there is nothing to compute.
    """
    # arrange
    root = _repo(tmp_path)
    _commit(root, "chore: the root commit")
    _git(root, "tag", "v0.4.0")
    _merge(root, "si40-workflows", ["feat(#40): a thing"], "merge: si40-workflows")
    _git(root, "tag", "v0.5.0")
    _merge(root, "si61-census", ["feat(#61): another"], "merge: si61-census")

    # act
    ranges = releasenotes.ranges_under_test(root, PAGE, (0, 4, 0))

    # assert: 0.4.0 has no earlier tag, so it is not measurable and is absent
    assert ranges == {(0, 5, 0): ("v0.4.0", "v0.5.0"), (0, 6, 0): ("v0.5.0", "HEAD")}


def test_the_floor_keeps_an_older_section_out_of_the_ranges(tmp_path):
    """A section below the floor is out of scope by the product's own statement, so no range is computed
    for it even when one could be."""
    # arrange
    root = _repo(tmp_path)
    _commit(root, "chore: the root commit")
    _git(root, "tag", "v0.3.0")
    _merge(root, "si1-a", ["feat(#1): a"], "merge: si1-a")
    _git(root, "tag", "v0.4.0")
    _merge(root, "si40-workflows", ["feat(#40): a thing"], "merge: si40-workflows")
    _git(root, "tag", "v0.5.0")

    # act
    above = releasenotes.ranges_under_test(root, PAGE, (0, 5, 0))

    # assert
    assert sorted(above) == [(0, 5, 0), (0, 6, 0)]
    assert (0, 4, 0) not in above


# --- si#274: a read that has an answer by construction may not come back empty ------------------------

def test_a_branch_read_that_answers_nothing_is_refused_rather_than_read_as_no_ticket(tmp_path,
                                                                                     monkeypatch):
    """si#274, SEEN RED against the real consequence rather than against a flag.

    `<sha>^1..<sha>^2` over a two-parent merge has an answer BY CONSTRUCTION: the merge exists, so its
    second parent brought at least one commit. Empty therefore means git did not answer, and `tickets_of`
    read it as "the commits name no ticket" and fell through to the pull request's number - reporting
    {94} where the author had written si#92. Measured on a self-hosted runner on 2026-09-16, one run of a
    commit red and the re-run green.

    A release note about the wrong number is what that would have produced, and it would have been green.
    """
    # arrange: a real web merge, and a git whose branch read succeeds and says nothing
    root = _repo(tmp_path)
    _commit(root, "chore: the root commit")
    subject = "Merge pull request #94 from marcozwyssig/docs/92-the-notes"
    sha = _merge(root, "docs/92-the-notes", ["docs(#92): the notes"], subject)
    real = releasenotes.gitops.run

    def mute(argv, **kwargs):
        if any("^1.." in str(part) for part in argv):
            return Result(rc=0, out="", err="")
        return real(argv, **kwargs)

    monkeypatch.setattr(releasenotes.gitops, "run", mute)

    # act
    with pytest.raises(RuntimeError) as refused:
        releasenotes.tickets_of(root, sha, subject, OWN)

    # assert: it says which command, and that this is not an empty answer
    said = str(refused.value)
    assert "printed nothing" in said, said
    assert "neither an answer nor an error" in said, said
    assert "si#274" in said, said


def test_a_read_that_may_legitimately_be_empty_is_left_alone(tmp_path):
    """The assurance the refusal must not spend, and it is the reason `must_answer` is per call rather
    than the rule. A range carrying no merges legitimately prints nothing, and so does `git tag` in a
    checkout with no tags - refusing those would turn two ordinary states into a broken tool."""
    # arrange: a repository with a tag and no merges after it
    root = _repo(tmp_path)
    _commit(root, "chore: the root commit")
    _git(root, "tag", "v0.4.0")
    _commit(root, "chore: work with no merge behind it")

    # act
    found = releasenotes.merges_in(root, "v0.4.0", "HEAD")

    # assert
    assert found == []


def test_a_merge_that_really_names_no_ticket_still_falls_back_rather_than_raising(tmp_path):
    """The other half of the same fork: commits that came back and named nothing is an ANSWER, and the
    fallback it feeds is si#103's and is untouched."""
    # arrange
    root = _repo(tmp_path)
    _commit(root, "chore: the root commit")
    subject = "Merge pull request #72 from marcozwyssig/feat/release-asset"
    sha = _merge(root, "feat/release-asset", ["wip", "more wip"], subject)

    # act
    named = releasenotes.tickets_of(root, sha, subject, OWN)

    # assert
    assert named == {72}


@pytest.mark.parametrize("synced", [True, False], ids=["main-merged-in", "already-an-ancestor"])
def test_a_merge_that_brought_nothing_names_nothing_and_is_not_refused(tmp_path, synced):
    """si#779: `--no-merges ^1..^2` is empty when the merged branch's own commits had already landed
    through another pull request (#767 after #768, measured at 8722597). That is an answer git proves -
    the range holds only a sync merge, or the second parent is already an ancestor - and it names no
    ticket: the work is named through the merge that carried it."""
    # arrange: #768's branch contains #767's; #768 merges first, then GitHub merges #767 anyway
    root = _repo(tmp_path)
    _commit(root, "chore: the root commit")
    _git(root, "checkout", "-q", "-b", "si62-base")
    _commit(root, "feat(si#62): the base", path="base.txt")
    _git(root, "checkout", "-q", "-b", "si63-top")
    _commit(root, "feat(si#63): the top", path="top.txt")
    _git(root, "checkout", "-q", "main")
    _git(root, "merge", "-q", "--no-ff", "-m", "Merge pull request #768 from marcozwyssig/si63-top", "si63-top")
    subject = "Merge pull request #767 from marcozwyssig/si62-base"
    if synced:
        _git(root, "checkout", "-q", "si62-base")
        _git(root, "merge", "-q", "--no-ff", "-m", "Merge branch 'main' into si62-base", "main")
        _git(root, "checkout", "-q", "main")
        _git(root, "merge", "-q", "--no-ff", "-m", subject, "si62-base")
        sha = _git(root, "rev-parse", "HEAD").strip()
    else:
        sha = _git(root, "commit-tree", "HEAD^{tree}", "-p", "HEAD", "-p", "si62-base", "-m", subject).strip()

    # act / assert
    assert releasenotes.brought_nothing(root, sha, subject) is True
    assert releasenotes.tickets_of(root, sha, subject, OWN) == set()
    assert releasenotes.fell_back_to_the_pull_request(root, sha, subject, OWN) is False


def test_a_merge_that_brought_commits_did_bring_something(tmp_path):
    # arrange
    root = _repo(tmp_path)
    _commit(root, "chore: the root commit")
    subject = "Merge pull request #94 from marcozwyssig/docs/92-the-notes"
    sha = _merge(root, "docs/92-the-notes", ["docs(#92): the notes"], subject)

    # act / assert
    assert releasenotes.brought_nothing(root, sha, subject) is False
    assert releasenotes.tickets_of(root, sha, subject, OWN) == {92}


# --- release:notes - generating the notes from the same walk (si#344 C.3, spec decision 16) -------------

def test_the_notes_list_every_merge_since_the_previous_tag_with_its_tickets(tmp_path):
    # arrange
    root = _repo(tmp_path)
    _commit(root, "start")
    _merge(root, "si10-old", ["feat(si#10): old"], "Merge si10-old (si#10)")
    _git(root, "tag", "v0.1.0")
    _merge(root, "si12-thing", ["feat(si#12): a thing"], "Merge si12-thing (si#12)")
    _merge(root, "si13-other", ["fix(si#13): another"], "Merge si13-other (si#13, si#14)")

    # act
    text = releasenotes.render(root, "v0.2.0", OWN)

    # assert
    assert text.splitlines()[0] == "## v0.2.0"
    assert "- Merge si13-other (si#13, si#14) (#13, #14)" in text
    assert "- Merge si12-thing (si#12) (#12)" in text
    assert text.index("si13-other") < text.index("si12-thing")
    assert "si10-old" not in text


def test_the_notes_list_a_squash_merge_beside_the_merges_newest_first(tmp_path):
    """si#1374: over squash merges only, the notes said "no merge since" the very changes they were written for."""
    # arrange
    root = _repo(tmp_path)
    _commit(root, "chore: the root commit")
    _git(root, "tag", "v0.4.0")
    _commit(root, "fix: the older one (#204)")
    _merge(root, "si41-thing", ["feat(#41): the thing"], "merge: the thing (si#41)")
    _commit(root, "fix: the newer one (#12) (#207)")

    # act
    notes = releasenotes.render(root, "v0.5.0", OWN)

    # assert
    assert [line for line in notes.splitlines() if line.startswith("- ")] == [
        "- fix: the newer one (#12) (#207)", "- merge: the thing (si#41) (#41)", "- fix: the older one (#204)"]


def test_without_a_previous_tag_the_notes_cover_the_whole_history(tmp_path):
    # arrange
    root = _repo(tmp_path)
    _commit(root, "start")
    _merge(root, "si12-thing", ["feat(si#12): a thing"], "Merge si12-thing (si#12)")

    # act
    text = releasenotes.render(root, "v0.1.0", OWN)

    # assert
    assert "- Merge si12-thing (si#12) (#12)" in text


def test_a_range_with_no_merge_says_so_rather_than_writing_an_empty_section(tmp_path):
    # arrange
    root = _repo(tmp_path)
    _commit(root, "start")
    _git(root, "tag", "v0.1.0")

    # act
    text = releasenotes.render(root, "v0.1.1", OWN)

    # assert
    assert "no merge since v0.1.0" in text


def test_a_tag_already_cut_at_head_is_not_its_own_starting_point(tmp_path):
    """si#477: the tag being released already exists - cut before the notes, or a rerun. Its range
    starts at the tag BEFORE it; measured against itself it was empty, and the run said "no merge
    since v0.2.0" in green over a release carrying two merges."""
    # arrange
    root = _repo(tmp_path)
    _commit(root, "start")
    _merge(root, "si10-old", ["feat(si#10): old"], "Merge si10-old (si#10)")
    _git(root, "tag", "v0.1.0")
    _merge(root, "si12-thing", ["feat(si#12): a thing"], "Merge si12-thing (si#12)")
    _merge(root, "si13-other", ["fix(si#13): another"], "Merge si13-other (si#13)")
    _git(root, "tag", "v0.2.0")

    # act
    text = releasenotes.render(root, "v0.2.0", OWN)

    # assert
    assert "no merge since" not in text
    assert "- Merge si13-other (si#13) (#13)" in text
    assert "- Merge si12-thing (si#12) (#12)" in text
    assert "si10-old" not in text


def test_an_older_release_rendered_again_ends_at_its_own_tag_and_not_at_head(tmp_path):
    """The range a released version's notes describe is the one the gate measures its section over
    (`ranges_under_test`): from the tag before it to its OWN tag. Ending at HEAD would hand v0.2.0's
    notes the merges of v0.3.0 and of whatever is not released yet."""
    # arrange
    root = _repo(tmp_path)
    _commit(root, "start")
    _git(root, "tag", "v0.1.0")
    _merge(root, "si12-thing", ["feat(si#12): a thing"], "Merge si12-thing (si#12)")
    _git(root, "tag", "v0.2.0")
    _merge(root, "si13-later", ["fix(si#13): later"], "Merge si13-later (si#13)")
    _git(root, "tag", "v0.3.0")
    _merge(root, "si14-unreleased", ["fix(si#14): unreleased"], "Merge si14-unreleased (si#14)")

    # act
    text = releasenotes.render(root, "v0.2.0", OWN)

    # assert
    assert "- Merge si12-thing (si#12) (#12)" in text
    assert "si13-later" not in text
    assert "si14-unreleased" not in text


def test_the_first_release_already_tagged_still_covers_the_whole_history(tmp_path):
    # arrange
    root = _repo(tmp_path)
    _commit(root, "start")
    _merge(root, "si12-thing", ["feat(si#12): a thing"], "Merge si12-thing (si#12)")
    _git(root, "tag", "v0.1.0")

    # act
    text = releasenotes.render(root, "v0.1.0", OWN)

    # assert
    assert "- Merge si12-thing (si#12) (#12)" in text


def test_the_first_release_with_no_merge_keeps_its_own_wording_once_tagged(tmp_path):
    # arrange
    root = _repo(tmp_path)
    _commit(root, "start")
    _git(root, "tag", "v0.1.0")

    # act
    text = releasenotes.render(root, "v0.1.0", OWN)

    # assert
    assert "no merge in this repository yet." in text


def test_a_tag_that_is_not_a_version_keeps_the_newest_tag_as_its_start(tmp_path):
    """`write` refuses only an empty tag, and that stays so: a tag the module cannot place among the
    versions is measured from the newest released one to HEAD, exactly as before si#477."""
    # arrange
    root = _repo(tmp_path)
    _commit(root, "start")
    _merge(root, "si10-old", ["feat(si#10): old"], "Merge si10-old (si#10)")
    _git(root, "tag", "v0.1.0")
    _merge(root, "si12-thing", ["feat(si#12): a thing"], "Merge si12-thing (si#12)")

    # act
    text = releasenotes.render(root, "release-next", OWN)

    # assert
    assert "- Merge si12-thing (si#12) (#12)" in text
    assert "si10-old" not in text


def test_write_puts_the_notes_where_the_artifact_says(tmp_path, monkeypatch):
    # arrange
    root = _repo(tmp_path)
    _commit(root, "start")
    _manifest(monkeypatch, root, "product: sample\nwords: 2\nartifacts:\n  notes: { kind: release-notes, path: build/release/notes.md }\n")

    # act
    rc = releasenotes.write("notes", "v0.1.0")

    # assert
    assert rc == 0
    assert (root / "build" / "release" / "notes.md").read_text(encoding="utf-8").startswith("## v0.1.0")


def test_write_without_a_tag_is_refused_by_name(tmp_path, monkeypatch):
    # arrange
    root = _repo(tmp_path)
    _manifest(monkeypatch, root, "product: sample\nwords: 2\nartifacts:\n  notes: { kind: release-notes, path: build/notes.md }\n")

    # act / assert
    with pytest.raises(ValueError, match="which release\\? pass the tag"):
        releasenotes.write("notes", "")


# --- release:notes source: page - the tag's own section of the declared page (si#1137) -----------------

PAGE_NOTES = THREE_KEYS + "artifacts:\n  notes: { kind: release-notes, path: build/release/notes.md }\n"

SECTIONED = """# Releases

Prose above the first section is nobody's notes.

## 0.5.0

- **The new thing** (#12).

### Fixed

- the old thing (#11).

## 0.4.0

- the first release.
"""


def _page_product(tmp_path: Path, monkeypatch, page: str = SECTIONED) -> Path:
    root = _repo(tmp_path)
    (root / "notes.md").write_text(page, encoding="utf-8")
    _commit(root, "start")
    _manifest(monkeypatch, root, PAGE_NOTES)
    return root


def test_the_page_source_writes_the_tags_section_before_the_tag_exists(tmp_path, monkeypatch):
    """The version being prepared has no tag yet; its section is the notes, heading and all else left out."""
    # arrange
    root = _page_product(tmp_path, monkeypatch)

    # act
    rc = releasenotes.write("notes", "v0.5.0", source="page")

    # assert
    assert rc == 0
    assert _git(root, "tag") == ""
    assert (root / "build" / "release" / "notes.md").read_text(encoding="utf-8") == (
        "- **The new thing** (#12).\n\n### Fixed\n\n- the old thing (#11).\n")


def test_a_section_ends_at_the_next_version_heading(tmp_path, monkeypatch):
    """The last section runs to the end of the page; no earlier one reaches into the next."""
    # arrange
    root = _page_product(tmp_path, monkeypatch)

    # act
    rc = releasenotes.write("notes", "v0.4.0", source="page")

    # assert
    assert rc == 0
    assert (root / "build" / "release" / "notes.md").read_text(encoding="utf-8") == "- the first release.\n"


def test_an_undocumented_version_is_refused_naming_the_page_and_the_heading(tmp_path, capsys, monkeypatch):
    """The check the gate cannot be before the tag: no section, red, and the absent notes stay absent."""
    # arrange
    root = _page_product(tmp_path, monkeypatch)

    # act
    rc = releasenotes.write("notes", "v0.6.0", source="page")

    # assert
    captured = capsys.readouterr()
    said = captured.out + captured.err
    assert rc == 1
    assert "notes.md has no section `## 0.6.0` for v0.6.0" in said
    assert not (root / "build" / "release" / "notes.md").exists()


def test_an_empty_section_is_refused_like_a_missing_one(tmp_path, capsys, monkeypatch):
    # arrange
    root = _page_product(tmp_path, monkeypatch, SECTIONED.replace("## 0.5.0", "## 0.6.0\n\n  \n\n## 0.5.0"))

    # act
    rc = releasenotes.write("notes", "v0.6.0", source="page")

    # assert
    captured = capsys.readouterr()
    assert rc == 1
    assert "section `## 0.6.0` is empty" in captured.out + captured.err
    assert not (root / "build" / "release" / "notes.md").exists()


def test_a_tag_that_is_no_version_names_no_section(tmp_path, capsys, monkeypatch):
    # arrange
    root = _page_product(tmp_path, monkeypatch)

    # act
    rc = releasenotes.write("notes", "nightly", source="page")

    # assert
    captured = capsys.readouterr()
    assert rc == 1
    assert "'nightly' is no release tag vX.Y.Z" in captured.out + captured.err
    assert not (root / "build" / "release" / "notes.md").exists()


def test_the_page_source_without_a_releases_section_writes_nothing(tmp_path, capsys, monkeypatch):
    """No `releases:`, no page: the reason is the gate's own sentence, and no notes are invented."""
    # arrange
    root = _repo(tmp_path)
    _commit(root, "start")
    _manifest(monkeypatch, root, "product: sample\nwords: 2\nartifacts:\n  notes: { kind: release-notes, path: build/notes.md }\n")

    # act
    rc = releasenotes.write("notes", "v0.1.0", source="page")

    # assert
    captured = capsys.readouterr()
    assert rc == 1
    assert "no `releases:` section" in captured.out + captured.err
    assert not (root / "build" / "notes.md").exists()


def test_a_source_the_task_does_not_know_is_refused_naming_both(tmp_path, monkeypatch):
    # arrange
    root = _repo(tmp_path)
    _manifest(monkeypatch, root, PAGE_NOTES)

    # act / assert
    with pytest.raises(ValueError, match="source 'changelog' is not one of merges, page"):
        releasenotes.write("notes", "v0.5.0", source="changelog")


@pytest.mark.parametrize("page, manifest, tag", [
    (SECTIONED, PAGE_NOTES, "v0.6.0"),                                                         # no section
    (SECTIONED.replace("## 0.5.0", "## 0.6.0\n\n## 0.5.0"), PAGE_NOTES, "v0.6.0"),           # empty section
    (SECTIONED, PAGE_NOTES, "nightly"),                                                        # no vX.Y.Z
    (SECTIONED, "product: sample\nwords: 2\nartifacts:\n  notes: { kind: release-notes, path: build/release/notes.md }\n",
     "v0.5.0"),                                                                                # no releases:
])
def test_every_refusal_removes_notes_an_earlier_run_left(tmp_path, monkeypatch, page, manifest, tag):
    """An old notes file must not stand in for this tag's: a later `release:github-draft` would take it."""
    # arrange
    root = _page_product(tmp_path, monkeypatch, page)
    _manifest(monkeypatch, root, manifest)
    planted = root / "build" / "release" / "notes.md"
    planted.parent.mkdir(parents=True)
    planted.write_text("the notes of another release\n", encoding="utf-8")

    # act
    rc = releasenotes.write("notes", tag, source="page")

    # assert
    assert rc == 1
    assert not planted.exists()


def test_a_heading_with_text_after_the_version_is_named_as_the_near_miss(tmp_path, capsys, monkeypatch):
    """`## 0.6.0 - 2026-12-12` is no section, as for the gate; the refusal says which line nearly was."""
    # arrange
    root = _page_product(tmp_path, monkeypatch, SECTIONED.replace("## 0.5.0", "## 0.6.0 - 2026-12-12\n\n- a thing.\n\n## 0.5.0"))

    # act
    rc = releasenotes.write("notes", "v0.6.0", source="page")

    # assert
    captured = capsys.readouterr()
    said = captured.out + captured.err
    assert rc == 1
    assert "has no section `## 0.6.0`" in said
    assert "The line '## 0.6.0 - 2026-12-12' starts with it but carries more text" in said
    assert not (root / "build" / "release" / "notes.md").exists()


def test_a_longer_version_is_no_near_miss(tmp_path, capsys, monkeypatch):
    """`## 0.6.01` and `## 0.6.0.1` are other numbers, not this heading with text after it."""
    # arrange
    _page_product(tmp_path, monkeypatch, SECTIONED.replace("## 0.5.0", "## 0.6.01\n\n## 0.6.0.1\n\n## 0.5.0"))

    # act
    rc = releasenotes.write("notes", "v0.6.0", source="page")

    # assert
    captured = capsys.readouterr()
    assert rc == 1
    assert "starts with it" not in captured.out + captured.err


@pytest.mark.parametrize("case", ["parent", "absolute", "symlinked-build", "symlink", "hardlinked-page",
                                  "manifest", "tracked", "git-dir"])
def test_a_refusal_removes_no_file_the_kernel_did_not_write(tmp_path, monkeypatch, case):
    """The stale-notes removal keeps every file that may be something other than stale notes, and each case
    is caught by exactly one of its reasons: outside the root (`../x`, an absolute path, a symlinked build/),
    a symbolic link (never followed), the page or the manifest by inode, a file git tracks, `.git/`."""
    # arrange
    root = _page_product(tmp_path, monkeypatch)
    outside = tmp_path / "victim.txt"
    outside.write_text("not yours\n", encoding="utf-8")
    (root / "README").write_text("read me\n", encoding="utf-8")
    (root / "build").mkdir()
    path, victim = {
        "parent": ("../victim.txt", outside),
        "absolute": (str(outside), outside),
        "symlinked-build": ("out/victim.txt", outside),
        "symlink": ("build/notes.md", root / "README"),
        "hardlinked-page": ("build/page.md", root / "notes.md"),
        "manifest": ("sample.yaml", root / "sample.yaml"),
        "tracked": ("work.txt", root / "work.txt"),
        "git-dir": (".git/description", root / ".git" / "description"),
    }[case]
    if case == "symlinked-build":
        (root / "out").symlink_to(tmp_path, target_is_directory=True)
    if case == "symlink":
        (root / "build" / "notes.md").symlink_to(root / "README")
    if case == "hardlinked-page":
        (root / "build" / "page.md").hardlink_to(root / "notes.md")
    _manifest(monkeypatch, root, THREE_KEYS + f"artifacts:\n  notes: {{ kind: release-notes, path: '{path}' }}\n")
    before = victim.read_text(encoding="utf-8")

    # act
    rc = releasenotes.write("notes", "v0.6.0", source="page")

    # assert
    assert rc == 1
    assert victim.read_text(encoding="utf-8") == before
    assert (root / path).exists() or Path(path).is_absolute() and Path(path).exists()
    if case == "symlink":
        assert (root / "build" / "notes.md").is_symlink()
