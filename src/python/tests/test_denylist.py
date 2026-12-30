"""`test:denylist` (si#1211): no tracked file or path names a word the product has ruled out.

Against REAL git repositories under `tmp_path`, because what the task reads - the listing, a file's mode, a
gitlink, a file git tracks and the work tree lost - is git's, and a stubbed `run()` would only confirm what it
was told. The planted word is a neutral one and is never spelt in this file either: it is `PIECES` joined, the
same form a product's manifest uses, so this module does not name what it plants.

Each verdict was seen red: the planted occurrence by itself, "lower the ceiling" and the unreadable file by
turning the check they rest on off.
"""
from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest
import typer
import yaml
from typer.testing import CliRunner

from simplon.kernel.run import Result
from simplon.manifest import catalogue, context, load as manifest_mod
from simplon.tasks import cipipeline, denylist, workflowgen

PIECES = ["zorb", "lax"]
WORD = "".join(PIECES)


def _git(repo: Path, *args: str) -> str:
    result = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True)
    assert result.returncode == 0, f"git {' '.join(args)}: {result.stderr}"
    return result.stdout.strip()


def _repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, files: dict[str, str | bytes]) -> Path:
    """A git repository holding `files`, all committed, and the current product rooted in it."""
    config = tmp_path / "gitconfig"
    config.write_text("", encoding="utf-8")
    for name, value in (("GIT_CONFIG_GLOBAL", str(config)), ("GIT_CONFIG_SYSTEM", str(config)),
                        ("GIT_AUTHOR_NAME", "Test"), ("GIT_AUTHOR_EMAIL", "test@example.invalid"),
                        ("GIT_COMMITTER_NAME", "Test"), ("GIT_COMMITTER_EMAIL", "test@example.invalid")):
        monkeypatch.setenv(name, value)
    root = tmp_path / "product"
    subprocess.run(["git", "init", "-q", "-b", "main", str(root)], check=True)
    for rel, text in files.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        if isinstance(text, bytes):
            (root / rel).write_bytes(text)
        else:
            (root / rel).write_text(text, encoding="utf-8")
    _git(root, "add", "-A")
    _git(root, "commit", "-qm", "seed")
    monkeypatch.setattr(context, "_current", context.ProductContext("sample", root, root / "sample.yaml"))
    return root


def _check(capsys, **with_values) -> tuple[int, str]:
    rc = denylist.check(**{"needles": [PIECES], **with_values})
    out = capsys.readouterr()
    return rc, out.out + out.err


# --- the verdict -----------------------------------------------------------------------------------------

def test_a_planted_occurrence_is_red_naming_the_file_and_green_once_removed(tmp_path, monkeypatch, capsys):
    # arrange
    root = _repo(tmp_path, monkeypatch, {"README.md": "clean\n", "src/app.py": f"# made by {WORD}\n"})

    # act
    red, said = _check(capsys)
    (root / "src/app.py").write_text("# made here\n", encoding="utf-8")
    green, after = _check(capsys)

    # assert
    assert red == 1
    assert "1 occurrence(s) of the forbidden words in 1 tracked file(s) and path(s), above the ceiling of 0" in said
    assert "1  src/app.py" in said
    assert green == 0
    assert "0 occurrence(s) of the forbidden words, exactly the ceiling of 0" in after


def test_a_needle_is_never_printed(tmp_path, monkeypatch, capsys):
    """The run refers to its needles by count, so the word does not reach a CI log by way of its own check
    (a PATH that names it is printed: naming the files is the verdict)."""
    # arrange
    _repo(tmp_path, monkeypatch, {"a.txt": WORD.upper()})

    # act
    rc, said = _check(capsys)

    # assert
    assert rc == 1
    assert WORD not in said.lower()


def test_matching_is_case_insensitive_and_counts_every_occurrence(tmp_path, monkeypatch, capsys):
    # arrange
    _repo(tmp_path, monkeypatch, {"a.txt": f"{WORD.upper()} {WORD.title()}\n{WORD}\n"})

    # act
    rc, said = _check(capsys, ceiling=3)

    # assert
    assert rc == 0
    assert "3 occurrence(s) of the forbidden words, exactly the ceiling of 3" in said


def test_a_path_name_is_counted_as_well_as_the_content(tmp_path, monkeypatch, capsys):
    # arrange
    _repo(tmp_path, monkeypatch, {f"docs/{WORD.title()}-notes/index.md": "clean\n", "b.txt": WORD})

    # act
    rc, said = _check(capsys, ceiling=2)

    # assert: the path is named with the match masked
    assert rc == 0
    assert f"1  docs/{'*' * len(WORD)}-notes/index.md" in said
    assert "1  b.txt" in said


def test_a_needle_between_bytes_that_are_not_utf8_is_found(tmp_path, monkeypatch, capsys):
    # arrange: real undecodable bytes around it, as in a binary
    _repo(tmp_path, monkeypatch, {"b.bin": b"\x00\xff\xfe" + WORD.encode() + b"\x80\xc3\x00"})

    # act
    rc, said = _check(capsys, ceiling=1)

    # assert
    assert rc == 0, said
    assert "1  b.bin" in said


def test_a_path_that_is_not_utf8_is_read_under_its_own_bytes(tmp_path, monkeypatch, capsys):
    """A Latin-1 name used to reach the scan as U+FFFD, a file that does not exist, and so red for good."""
    # arrange
    root = _repo(tmp_path, monkeypatch, {"a.txt": "clean\n"})
    with open(os.fsencode(root) + b"/caf\xe9-" + WORD.encode() + b".txt", "wb") as handle:
        handle.write(WORD.encode())
    _git(root, "add", "-A")
    _git(root, "commit", "-qm", "latin-1 name")

    # act
    rc, said = _check(capsys, ceiling=2)

    # assert: name and content both counted, and printed masked with the odd byte shown as U+FFFD
    assert rc == 0, said
    assert f"2  caf\ufffd-{'*' * len(WORD)}.txt" in said


def test_several_needles_are_summed(tmp_path, monkeypatch, capsys):
    # arrange
    _repo(tmp_path, monkeypatch, {"a.txt": f"{WORD} quux{WORD}quux\n"})

    # act
    rc, said = _check(capsys, needles=[PIECES, ["qu", "ux"]], ceiling=4)

    # assert
    assert rc == 0
    assert "for 2 needle(s)" in said


def test_a_count_below_the_ceiling_is_red_and_says_what_to_lower_it_to(tmp_path, monkeypatch, capsys):
    # arrange
    _repo(tmp_path, monkeypatch, {"a.txt": f"{WORD} {WORD}\n"})

    # act
    rc, said = _check(capsys, ceiling=5)

    # assert
    assert rc == 1
    assert "2 occurrence(s), below the ceiling of 5: lower the ceiling to 2" in said


def test_a_count_above_a_nonzero_ceiling_is_red(tmp_path, monkeypatch, capsys):
    # arrange
    _repo(tmp_path, monkeypatch, {"a.txt": f"{WORD} {WORD}\n", "b.txt": WORD})

    # act
    rc, said = _check(capsys, ceiling=2)

    # assert
    assert rc == 1
    assert "3 occurrence(s) of the forbidden words in 2 tracked file(s) and path(s), above the ceiling of 2" in said
    assert said.index("2  a.txt") < said.index("1  b.txt")


def test_the_verdict_names_the_top_files_and_counts_the_rest(tmp_path, monkeypatch, capsys):
    # arrange
    files = {f"f{n:02}.txt": " ".join([WORD] * (n + 1)) for n in range(denylist.TOP + 3)}
    _repo(tmp_path, monkeypatch, files)

    # act
    rc, said = _check(capsys)

    # assert
    assert rc == 1
    listed = [line for line in said.splitlines() if line.rstrip().endswith(".txt")]
    assert len(listed) == denylist.TOP
    assert "... and 3 more file(s) with 6 occurrence(s)" in said


# --- nothing that was not read is counted as 0 -----------------------------------------------------------

def test_a_tracked_file_that_cannot_be_read_is_red_never_zero(tmp_path, monkeypatch, capsys):
    # arrange: tracked, gone from the work tree - the scan cannot read what it would count
    root = _repo(tmp_path, monkeypatch, {"a.txt": "clean\n", "gone.txt": WORD})
    (root / "gone.txt").unlink()

    # act
    rc, said = _check(capsys, ceiling=0)

    # assert
    assert rc == 1
    assert "1 tracked file(s) could not be read, so there is no count: gone.txt" in said


def test_a_directory_where_a_tracked_file_was_is_red(tmp_path, monkeypatch, capsys):
    # arrange
    root = _repo(tmp_path, monkeypatch, {"a.txt": "clean\n", "was-a-file": "clean\n"})
    (root / "was-a-file").unlink()
    (root / "was-a-file").mkdir()

    # act
    rc, said = _check(capsys)

    # assert
    assert rc == 1
    assert "1 tracked file(s) could not be read, so there is no count: was-a-file" in said


def test_a_failed_listing_is_red(tmp_path, monkeypatch, capsys):
    # arrange: a product root git does not know
    root = tmp_path / "not-a-repo"
    root.mkdir()
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path))
    monkeypatch.setattr(context, "_current", context.ProductContext("sample", root, root / "sample.yaml"))

    # act
    rc, said = _check(capsys)

    # assert
    assert rc == 1
    assert "`git ls-files` failed" in said
    assert "nothing was scanned" in said


def test_a_root_with_no_tracked_file_is_red(tmp_path, monkeypatch, capsys):
    # arrange
    root = _repo(tmp_path, monkeypatch, {"a.txt": "clean\n"})
    (root / "empty").mkdir()
    monkeypatch.setattr(context, "_current", context.ProductContext("sample", root / "empty", root / "x.yaml"))

    # act
    rc, said = _check(capsys)

    # assert
    assert rc == 1
    assert "git tracks no file under" in said


def test_a_symlink_is_scanned_as_the_target_git_stores(tmp_path, monkeypatch, capsys):
    # arrange: one link names the word in its target, one points at a directory and must not be "unreadable"
    root = _repo(tmp_path, monkeypatch, {"d/a.txt": "clean\n"})
    os.symlink(f"../{WORD}/x", root / "link")
    os.symlink("d", root / "dirlink")
    _git(root, "add", "-A")
    _git(root, "commit", "-qm", "links")

    # act
    rc, said = _check(capsys, ceiling=1)

    # assert
    assert rc == 0, said
    assert "1  link" in said


def test_a_submodule_is_scanned_by_path_name_and_said_so(tmp_path, monkeypatch, capsys):
    # arrange: a gitlink, recorded straight into the index - its directory is not in the work tree
    root = _repo(tmp_path, monkeypatch, {"a.txt": "clean\n"})
    sha = _git(root, "rev-parse", "HEAD")
    _git(root, "update-index", "--add", "--cacheinfo", f"160000,{sha},vendor/{WORD}")

    # act
    rc, said = _check(capsys, ceiling=1)

    # assert
    assert rc == 0, said
    assert "1 submodule(s) scanned by path name only" in said


# --- exclude ---------------------------------------------------------------------------------------------

def test_an_excluded_directory_is_not_scanned(tmp_path, monkeypatch, capsys):
    # arrange
    _repo(tmp_path, monkeypatch, {"gen/a.java": WORD, "gen/b.java": WORD, "src/c.py": "clean\n"})

    # act
    rc, said = _check(capsys, exclude=[{"path": "gen/", "reason": "generated by an upstream tool"}])

    # assert
    assert rc == 0, said
    assert "2 excluded by 1 `exclude:` entry" in said


@pytest.mark.parametrize("order", [("gen", "gen/sub"), ("gen/sub", "gen")], ids=["outer-first", "inner-first"])
def test_an_exclude_entry_inside_another_is_used_too(tmp_path, monkeypatch, capsys, order):
    # arrange
    _repo(tmp_path, monkeypatch, {"gen/sub/x.java": WORD, "gen/y.java": WORD, "src/c.py": "clean\n"})

    # act
    rc, said = _check(capsys, exclude=[{"path": path, "reason": "generated"} for path in order])

    # assert
    assert rc == 0, said
    assert "no tracked path is under" not in said


def test_exclusions_that_cover_every_tracked_path_are_red(tmp_path, monkeypatch, capsys):
    # arrange
    _repo(tmp_path, monkeypatch, {"gen/a.java": WORD, "gen/b.java": "clean\n"})

    # act
    rc, said = _check(capsys, exclude=[{"path": "gen", "reason": "generated"}])

    # assert
    assert rc == 1
    assert "the `exclude:` entries cover all 2 tracked paths, so nothing was scanned" in said


def test_a_needle_in_a_path_or_an_exclude_entry_is_never_printed(tmp_path, monkeypatch, capsys):
    # arrange: the word in an excluded path and its entry, in a scanned path, and in an entry that covers nothing
    _repo(tmp_path, monkeypatch, {f"vendor/{WORD}/x.txt": WORD, f"docs/{WORD.upper()}.md": "clean\n"})
    exclude = [{"path": f"vendor/{WORD}", "reason": "upstream"}, {"path": f"old/{WORD.title()}", "reason": "gone"}]

    # act
    rc, said = _check(capsys, exclude=exclude)

    # assert: red for both, and the word appears in none of it
    assert rc == 1
    assert f"docs/{'*' * len(WORD)}.md" in said
    assert f"`exclude:` names old/{'*' * len(WORD)}, which no tracked path is under" in said
    assert WORD not in said.lower()


def test_an_exclude_entry_that_covers_nothing_is_red(tmp_path, monkeypatch, capsys):
    # arrange
    _repo(tmp_path, monkeypatch, {"src/c.py": "clean\n"})

    # act
    rc, said = _check(capsys, exclude=[{"path": "gone", "reason": "was generated once"}])

    # assert
    assert rc == 1
    assert "`exclude:` names gone, which no tracked path is under" in said


@pytest.mark.parametrize(("entry", "said"), [
    ({"path": "gen"}, "exclude entry 1 gives no `reason`"),
    ({"path": "gen", "reason": "  "}, "exclude entry 1 gives no `reason`"),
    ({"reason": "why"}, "exclude entry 1 names no `path`"),
    ("gen", "exclude entry 1 names no `path`"),
    ({"path": "/gen", "reason": "why"}, "names a `path` that is not relative to the product root"),
    ({"path": "../gen", "reason": "why"}, "names a `path` that is not relative to the product root"),
], ids=["no-reason", "blank-reason", "no-path", "bare-string", "absolute", "parent"])
def test_an_exclude_entry_needs_a_path_and_a_reason(tmp_path, monkeypatch, entry, said):
    # arrange
    _repo(tmp_path, monkeypatch, {"gen/a.txt": "clean\n"})

    # act / assert
    with pytest.raises(context.TaskRefused, match=said.replace("(", r"\(").replace(")", r"\)")):
        denylist.check(needles=[PIECES], exclude=[entry])


@pytest.mark.parametrize("entry", [{"path": f"gen/{WORD}"}, {"path": f"/gen/{WORD}", "reason": "why"}],
                         ids=["no-reason", "absolute"])
def test_a_refused_exclude_entry_is_named_by_number_never_by_its_path(tmp_path, monkeypatch, entry):
    # arrange
    _repo(tmp_path, monkeypatch, {"a.txt": "clean\n"})

    # act / assert
    with pytest.raises(context.TaskRefused, match="exclude entry 1") as refused:
        denylist.check(needles=[PIECES], exclude=[entry])
    assert WORD not in str(refused.value)


@pytest.mark.parametrize("tracked", [True, False], ids=["git-fails", "nothing-tracked"])
def test_a_listing_that_gives_nothing_does_not_print_a_needle_in_the_checkouts_path(
        tmp_path, monkeypatch, capsys, tracked):
    # arrange: the checkout itself sits under the word; without `git init` the listing fails and git says where
    _repo(tmp_path, monkeypatch, {"a.txt": "clean\n"})
    root = tmp_path / f"{WORD}-checkout"
    root.mkdir()
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path))
    if tracked:
        (root / ".git").write_text(f"gitdir: {root}/gone\n", encoding="utf-8")
    else:
        _git(root, "init", "-q")
    monkeypatch.setattr(context, "_current", context.ProductContext("sample", root, root / "sample.yaml"))

    # act
    rc, said = _check(capsys)

    # assert
    assert rc == 1
    assert ("`git ls-files` failed" if tracked else "git tracks no file") in said
    assert WORD not in said.lower()


@pytest.mark.parametrize(("needles", "said"), [
    ([], "no `needles` were named"),
    (WORD, "no `needles` were named"),
    ([[""]], "needle 1 is empty"),
    ([PIECES, ""], "needle 2 is empty"),
    ([3], "needle 1 is neither a string nor a list of string pieces"),
    ([["a", 3]], "needle 1 is neither a string nor a list of string pieces"),
], ids=["none", "bare-string", "empty-pieces", "empty-second", "number", "mixed-pieces"])
def test_a_needle_declaration_that_names_nothing_is_refused(tmp_path, monkeypatch, needles, said):
    # arrange
    _repo(tmp_path, monkeypatch, {"a.txt": "clean\n"})

    # act / assert
    with pytest.raises(context.TaskRefused, match=said):
        denylist.check(needles=needles)


# --- the allow pattern ---------------------------------------------------------------------------------------

#: `[A-Za-z]<word>|<word>[A-Z_]` with the word in any case: identifiers stay, the bare word does not.
ALLOW = ["[A-Za-z](?i:zorb", "lax)|(?i:zorb", "lax)[A-Z_]"]


def test_an_allow_pattern_leaves_identifiers_out_and_still_counts_the_bare_word(tmp_path, monkeypatch, capsys):
    # arrange: four identifiers, one of them a path, and three uses in prose
    _repo(tmp_path, monkeypatch, {
        f"src/{WORD.title()}Namespace.java": f"{WORD}Name = my{WORD.title()};\n",
        "a.txt": f"{WORD.upper()}_NAME {WORD} {WORD.title()} {WORD}s\n"})

    # act
    rc, said = _check(capsys, needles=[{"needle": PIECES, "allow": ALLOW}], ceiling=3)

    # assert: the plural in prose is not an identifier
    assert rc == 0, said
    assert "4 occurrence(s) allowed by an `allow` pattern" in said
    assert "3  a.txt" in said
    assert "src/" not in said


def test_an_allow_pattern_is_case_sensitive(tmp_path, monkeypatch, capsys):
    # arrange
    _repo(tmp_path, monkeypatch, {"a.txt": f"{WORD}Name {WORD.title()}Name {WORD}s\n"})

    # act
    rc, said = _check(capsys, needles=[{"needle": PIECES, "allow": [*PIECES, "[A-Z_]"]}], ceiling=2)

    # assert
    assert rc == 0, said
    assert "1 occurrence(s) allowed" in said


def test_an_occurrence_is_allowed_only_when_one_match_covers_it_whole(tmp_path, monkeypatch, capsys):
    """Two forms that share a character are both allowed, and a match of half the word allows nothing."""
    # arrange
    _repo(tmp_path, monkeypatch, {"a.txt": f"{WORD}X{WORD}\n"})

    # act
    shared, both = _check(capsys, needles=[{"needle": PIECES, "allow": [*PIECES, "X|X", *PIECES]}])
    half, none = _check(capsys, needles=[{"needle": PIECES, "allow": PIECES[0]}], ceiling=2)

    # assert
    assert shared == 0, both
    assert "2 occurrence(s) allowed" in both
    assert half == 0, none
    assert "0 occurrence(s) allowed" in none


def test_a_needle_that_overlaps_itself_is_counted_where_the_pattern_does_not_reach(tmp_path, monkeypatch, capsys):
    """`Xananana` holds `anana` twice, sharing a character; the pattern covers the first and not the second."""
    # arrange
    _repo(tmp_path, monkeypatch, {"a.txt": "Xananana\n", "b.txt": "Xanana ananana\n"})

    # act: b.txt holds one covered and two overlapping uncovered, which count once
    rc, said = _check(capsys, needles=[{"needle": "anana", "allow": "[A-Z]anana"}], ceiling=2)

    # assert
    assert rc == 0, said
    assert "2 occurrence(s) allowed" in said
    assert "1  a.txt" in said
    assert "1  b.txt" in said


def test_an_allow_pattern_sees_the_whole_file_so_a_line_anchor_needs_the_multiline_flag(tmp_path, monkeypatch, capsys):
    # arrange
    _repo(tmp_path, monkeypatch, {"a.txt": f"{WORD}\n{WORD}\n"})

    # act
    plain, first = _check(capsys, needles=[{"needle": PIECES, "allow": ["^", *PIECES]}], ceiling=1)
    flagged, every = _check(capsys, needles=[{"needle": PIECES, "allow": ["(?m)^", *PIECES]}])

    # assert
    assert plain == 0, first
    assert flagged == 0, every


def test_an_allow_pattern_belongs_to_its_own_needle(tmp_path, monkeypatch, capsys):
    # arrange
    _repo(tmp_path, monkeypatch, {"a.txt": f"{WORD}Name otherName\n"})

    # act
    rc, said = _check(capsys, needles=["other", {"needle": PIECES, "allow": "[a-z]+Name"}], ceiling=1)

    # assert
    assert rc == 0, said
    assert "1 occurrence(s) allowed" in said


def test_an_allowed_match_in_a_printed_path_is_masked(tmp_path, monkeypatch, capsys):
    # arrange: the path is allowed, its content is not
    _repo(tmp_path, monkeypatch, {f"{WORD}Name.txt": WORD})

    # act
    rc, said = _check(capsys, needles=[{"needle": PIECES, "allow": ALLOW}])

    # assert
    assert rc == 1
    assert f"1  {'*' * len(WORD)}Name.txt" in said
    assert WORD not in said.lower()


def test_an_allow_pattern_that_does_not_finish_is_red_and_no_count(tmp_path, monkeypatch, capsys):
    """A real runaway: a repetition inside a repetition over a long line, stopped at the limit."""
    # arrange
    plain = {f"plain{number}.txt": "otherword\n" for number in range(denylist.TOP + 2)}
    _repo(tmp_path, monkeypatch, {"a.txt": "a" * 64 + f"!{WORD}\n", **plain})
    monkeypatch.setattr(denylist, "ALLOW_TIMEOUT_S", 3.0)

    # act
    rc, said = _check(capsys, needles=[{"needle": PIECES, "allow": ["(a+)+", *PIECES]}, "otherword"],
                      ceiling=denylist.TOP + 2)

    # assert: red although the other needle alone meets the ceiling
    assert rc == 1
    assert "the `allow` of needle 1 did not finish within 3 s, so there is no count" in said
    assert "exactly the ceiling" not in said
    assert ".txt" not in said and "occurrence(s)" not in said      # no uncorrected count, and no "0 allowed"
    assert WORD not in said.lower()


def test_an_allow_pattern_that_could_not_be_applied_is_red_and_no_count(tmp_path, monkeypatch, capsys):
    # arrange
    _repo(tmp_path, monkeypatch, {"a.txt": WORD})
    monkeypatch.setattr(denylist.sys, "executable", str(tmp_path / "no-python"))

    # act
    rc, said = _check(capsys, needles=[{"needle": PIECES, "allow": ALLOW}], ceiling=1)

    # assert
    assert rc == 1
    assert "the `allow` of needle 1 could not be applied, so there is no count" in said


@pytest.mark.parametrize("answer", ["", "not json", "[]", "[[1, 0], [1, 0]]", "[1]", '{"a": 1}'],
                         ids=["nothing", "no-json", "too-short", "too-long", "wrong-shape", "no-list"])
def test_a_child_answer_that_is_no_count_per_text_is_red_and_no_count(tmp_path, monkeypatch, capsys, answer):
    # arrange: the child's answer alone is staged; one text is asked about
    _repo(tmp_path, monkeypatch, {"a.txt": WORD})
    monkeypatch.setattr(denylist, "run", lambda *args, **kwargs: Result(rc=0, out=answer, err=""))

    # act
    rc, said = _check(capsys, needles=[{"needle": PIECES, "allow": ALLOW}], ceiling=1)

    # assert
    assert rc == 1
    assert "the `allow` of needle 1 gave no answer that is a count per text" in said


def test_what_a_failed_child_says_is_masked_for_every_needle(tmp_path, monkeypatch, capsys):
    # arrange
    _repo(tmp_path, monkeypatch, {"a.txt": WORD})
    monkeypatch.setattr(denylist, "run", lambda *args, **kwargs: Result(rc=1, out="", err=f"broke on otherword {WORD}"))

    # act
    rc, said = _check(capsys, needles=[{"needle": PIECES, "allow": ALLOW}, "otherword"], ceiling=1)

    # assert
    assert rc == 1
    assert "broke on" in said
    assert "otherword" not in said and WORD not in said


@pytest.mark.parametrize(("entry", "said"), [
    ({"needle": PIECES, "allow": ""}, "the `allow` of needle 1 is empty"),
    ({"needle": PIECES, "allow": None}, "the `allow` of needle 1 is neither a string"),
    ({"needle": PIECES, "allow": ["a", 3]}, "the `allow` of needle 1 is neither a string"),
    ({"needle": PIECES, "allow": f"({WORD}"}, "is not a regular expression Python can read"),
    ({"needle": PIECES, "allow": f"(?P={WORD})"}, "is not a regular expression Python can read"),
    ({"needle": "other", "allow": f"(?P={WORD})"}, r"Python can read \(position 4 of the joined pattern\)"),
    ({"needle": PIECES, "allow": "(" * 5000 + ")" * 5000}, "is not a regular expression Python can read"),
    ({"needle": PIECES, "alow": "x"}, "a key other than `needle` and `allow`"),
    ({"allow": "x"}, "needle 1 is neither a string nor a list of string pieces"),
], ids=["empty", "null", "mixed-pieces", "invalid", "invalid-naming-the-word", "invalid-naming-another", "too-deep", "misspelt-key", "no-needle"])
def test_an_allow_declaration_that_cannot_work_is_refused_without_quoting_it(tmp_path, monkeypatch, entry, said):
    # arrange
    _repo(tmp_path, monkeypatch, {"a.txt": "clean\n"})

    # act / assert
    with pytest.raises(context.TaskRefused, match=said) as refused:
        denylist.check(needles=[entry])
    assert WORD not in str(refused.value)


@pytest.mark.parametrize("ceiling", [-1, True, "3"])
def test_a_ceiling_is_a_whole_number_of_zero_or_more(tmp_path, monkeypatch, ceiling):
    # arrange
    _repo(tmp_path, monkeypatch, {"a.txt": "clean\n"})

    # act / assert
    with pytest.raises(context.TaskRefused, match="`ceiling` is"):
        denylist.check(needles=[PIECES], ceiling=ceiling)


# --- placed by a product ---------------------------------------------------------------------------------

_PLACED = f"""
words: 2
ci:
  test:
    tasks:
      denylist:
        command: "test:denylist"
        with:
          needles: [{PIECES!r}]
          ceiling: 1
          exclude:
            - {{ path: gen, reason: "generated by an upstream tool" }}
"""


def test_a_product_that_places_it_under_test_gets_it_in_its_derived_ci():
    # arrange
    loaded = manifest_mod.load(_PLACED, catalogue=catalogue.load(), manifest_path="demo.yaml")
    data = yaml.safe_load(_PLACED)

    # act
    workflow = cipipeline.to_workflow(cipipeline.derive(loaded, data), loaded, data, product="demo")
    doc = yaml.safe_load(workflowgen.render(workflow, manifest=loaded, product="demo", source="demo.yaml",
                                            artifacts={}, reports="tests/reports"))

    # assert: on every push and pull request, as a step whose red fails the job
    triggers = doc.get("on", doc.get(True))
    assert {"push", "pull_request"} <= set(triggers)
    steps = [step for job in doc["jobs"].values() for step in job["steps"]
             if step.get("run") == "exec ./demo.sh test denylist"]
    assert len(steps) == 1
    assert "continue-on-error" not in steps[0]


def test_the_pinned_with_values_reach_the_body_through_the_assembled_command(tmp_path, monkeypatch):
    """The manifest form above, as a command line: the pieces, the ceiling and the exclusion arrive as the
    manifest wrote them, and the verdict is the body's rc."""
    from simplon import cli

    # arrange: one occurrence outside `gen`, two inside it
    _repo(tmp_path, monkeypatch, {"gen/a.java": f"{WORD} {WORD}", "src/b.py": WORD})
    app = typer.Typer(add_completion=False, no_args_is_help=True)
    cli.assemble(app, manifest_mod.load(_PLACED, catalogue=catalogue.load(), manifest_path="demo.yaml"),
                 product="demo")

    # act
    green = CliRunner().invoke(app, ["test", "denylist"])
    (tmp_path / "product" / "src" / "b.py").write_text(f"{WORD} {WORD}", encoding="utf-8")
    red = CliRunner().invoke(app, ["test", "denylist"])

    # assert
    assert green.exit_code == 0, green.output
    assert red.exit_code == 1, red.output


def test_a_needle_with_an_allow_pattern_reaches_the_body_and_the_manifest_does_not_trip_itself(tmp_path, monkeypatch):
    from simplon import cli

    # arrange: the manifest that configures the check is tracked beside an allowed and a counted occurrence
    text = _PLACED.replace(f"needles: [{PIECES!r}]", f"needles: [{{ needle: {PIECES!r}, allow: {ALLOW!r} }}]")
    _repo(tmp_path, monkeypatch, {"gen/a.java": "clean\n", "src/b.py": f"{WORD}Name {WORD}", "demo.yaml": text})
    app = typer.Typer(add_completion=False, no_args_is_help=True)
    cli.assemble(app, manifest_mod.load(text, validate_with=True, catalogue=catalogue.load(),
                                        manifest_path="demo.yaml"), product="demo")

    # act
    result = CliRunner().invoke(app, ["test", "denylist"])

    # assert
    assert result.exit_code == 0, result.output


def test_a_command_that_pins_only_the_needles_runs_with_no_exclusion(tmp_path, monkeypatch):
    """The two optional values left unpinned reach the body as their defaults, not as the text of one: a
    `()` default became the string '()' on the assembled command line, measured on this repository."""
    from simplon import cli

    # arrange
    _repo(tmp_path, monkeypatch, {"src/b.py": "clean\n"})
    text = f"""
words: 2
ci:
  test:
    tasks:
      denylist: {{ command: "test:denylist", with: {{ needles: [{PIECES!r}] }} }}
"""
    app = typer.Typer(add_completion=False, no_args_is_help=True)
    cli.assemble(app, manifest_mod.load(text, catalogue=catalogue.load(), manifest_path="demo.yaml"), product="demo")

    # act
    result = CliRunner().invoke(app, ["test", "denylist"])

    # assert
    assert result.exit_code == 0, result.output


@pytest.mark.parametrize(("change", "said"), [
    (("ceiling: 1", 'ceiling: "1"'), "pins ceiling: '1', a str, but .* takes an int"),
    (("needles:", "needle:"), r"binds key\(s\) needle that are not parameters"),
], ids=["ceiling-as-text", "misspelt-key"])
def test_a_pinned_value_the_body_cannot_take_is_refused_when_the_manifest_loads(change, said):
    """The kernel's existing `with:` checks (si#105, si#578), seen to reach this body's signature."""
    # arrange
    text = _PLACED.replace(*change)

    # act / assert
    with pytest.raises(ValueError, match=said):
        manifest_mod.load(text, validate_with=True, catalogue=catalogue.load(), manifest_path="demo.yaml")
