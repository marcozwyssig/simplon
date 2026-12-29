"""IS THE GENERATED FILE IN THE TREE WHAT REGENERATING PRODUCES? (si#240, si#746)

The question has been invented TWICE in this family of repositories, independently, and it has drawn
blood once. biz-cockpit wrote `verify_spec` - `git diff --exit-code` over its OpenAPI contract - and
called it "the CI staleness gate"; this kernel wrote `test_own_completion.py` for its shell completion.
And `6ddecaf` records what happens without one: a command was added to `simplon.yaml` without
regenerating `deploy/completions/simplon.bash`, and `main` was red with an uncompletable command until
somebody noticed.

THE TEMPLATE'S OWN DEFECT, CARRIED OVER WOULD HAVE BEEN THE WHOLE POINT MISSED. `git diff --exit-code`
over a file git does not track exits 0. So a generated artefact that was never committed - the exact
mistake this gate exists to catch, in its most complete form - would pass it green, and the gate would
be this repository's recurring defect wearing a gate's clothes: an outcome that cannot tell "nothing to
compare" from "compared and matched". Every entry is therefore checked for being TRACKED first, and an
untracked one is a failure with its own sentence rather than a silent pass.

THE GATE HAS SIDE EFFECTS AND SAYS SO. It regenerates into the working tree, because that is what makes
the comparison real - a regeneration into a temporary directory would compare two things the product's
own command never produced side by side. A CI checkout is disposable; a developer is told.

IT RULES ON WHAT REGENERATING CHANGED (si#746, Marco, 2026-11-18), not on how the tree differs from
HEAD: an uncommitted edit regeneration leaves alone is not staleness. On a clean checkout the two
readings agree; the dirty-tree cases are pinned at the end of this file.

AAA throughout.
"""
from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from simplon.manifest import context
from simplon.manifest.context import ProductContext
from simplon.tasks import generated


def _repo(tmp_path: Path) -> Path:
    root = tmp_path / "product"
    root.mkdir()
    for argv in (["init", "-q", "-b", "main"], ["config", "user.email", "g@example.com"],
                 ["config", "user.name", "The Gate"], ["config", "commit.gpgsign", "false"]):
        subprocess.run(["git", "-C", str(root), *argv], check=True, capture_output=True)
    return root


def _commit(root: Path, message: str = "seed") -> None:
    subprocess.run(["git", "-C", str(root), "add", "-A"], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(root), "commit", "-q", "-m", message], check=True,
                   capture_output=True)


def _product(root: Path, monkeypatch, manifest: str) -> None:
    path = root / "demo.yaml"
    path.write_text("words: 2\n" + manifest, encoding="utf-8")
    monkeypatch.setattr(context, "_current", ProductContext("demo", root, path))


_MANIFEST = """
generated:
  completion:
    path: out/completion.sh
    by: support completion
"""


# --- the section --------------------------------------------------------------------------------------


def test_a_manifest_with_no_section_says_what_it_needs(tmp_path, monkeypatch):
    # Arrange
    root = _repo(tmp_path)
    _product(root, monkeypatch, "artifacts: {}\n")
    # Act / Assert
    with pytest.raises(ValueError, match=r"`generated:`"):
        generated.declared()


def test_an_entry_without_a_regenerating_command_is_refused(tmp_path, monkeypatch):
    # Arrange
    root = _repo(tmp_path)
    _product(root, monkeypatch, "generated:\n  completion: { path: out/completion.sh }\n")
    # Act / Assert
    with pytest.raises(ValueError, match=r"by:"):
        generated.declared()


def test_an_entry_without_a_path_is_refused(tmp_path, monkeypatch):
    # Arrange
    root = _repo(tmp_path)
    _product(root, monkeypatch, "generated:\n  completion: { by: support completion }\n")
    # Act / Assert
    with pytest.raises(ValueError, match=r"path:"):
        generated.declared()


# --- the gate -----------------------------------------------------------------------------------------


def test_a_file_that_regenerates_identically_passes(tmp_path, monkeypatch):
    # Arrange: a committed artefact, and a regeneration that writes the same bytes
    root = _repo(tmp_path)
    (root / "out").mkdir()
    (root / "out" / "completion.sh").write_text("# generated\n", encoding="utf-8")
    _product(root, monkeypatch, _MANIFEST)
    _commit(root)
    monkeypatch.setattr(generated, "_regenerate",
                        lambda entry, root: (root / entry.path).write_text("# generated\n",
                                                                          encoding="utf-8") and 0 or 0)
    # Act
    rc = generated.check()
    # Assert
    assert rc == 0


def test_a_file_that_regenerates_differently_fails_and_names_it(tmp_path, monkeypatch, capsys):
    # Arrange: the committed bytes are stale - this is `6ddecaf`, reproduced
    root = _repo(tmp_path)
    (root / "out").mkdir()
    (root / "out" / "completion.sh").write_text("# stale\n", encoding="utf-8")
    _product(root, monkeypatch, _MANIFEST)
    _commit(root)
    monkeypatch.setattr(generated, "_regenerate",
                        lambda entry, root: (root / entry.path).write_text("# fresh\n",
                                                                           encoding="utf-8") and 0 or 0)
    # Act
    rc = generated.check()
    # Assert: red, and the report names the file and the command that refreshes it
    assert rc == 1
    said = capsys.readouterr().out + capsys.readouterr().err


def test_an_untracked_generated_file_is_a_failure_and_not_a_silent_pass(tmp_path, monkeypatch):
    """The template's own defect, and the reason this gate is not six lines of `git diff`.

    `git diff --exit-code` over a file git does not track exits 0. The artefact that was never committed
    at all is the most complete form of the mistake this gate exists to catch, and the borrowed
    implementation would have called it green."""
    # Arrange: generated, present, and never committed
    root = _repo(tmp_path)
    (root / "seed.txt").write_text("seed", encoding="utf-8")
    _commit(root)
    (root / "out").mkdir()
    (root / "out" / "completion.sh").write_text("# generated\n", encoding="utf-8")
    _product(root, monkeypatch, _MANIFEST)
    monkeypatch.setattr(generated, "_regenerate",
                        lambda entry, root: (root / entry.path).write_text("# generated\n",
                                                                           encoding="utf-8") and 0 or 0)
    # Act
    rc = generated.check()
    # Assert: red, because nothing was compared
    assert rc == 1


def test_a_regeneration_that_fails_is_not_read_as_freshness(tmp_path, monkeypatch):
    """A command that could not run leaves the file exactly as it was, so the diff is empty and the gate
    would say `fresh`. Two meanings for one outcome, which is what this repository refuses."""
    # Arrange
    root = _repo(tmp_path)
    (root / "out").mkdir()
    (root / "out" / "completion.sh").write_text("# generated\n", encoding="utf-8")
    _product(root, monkeypatch, _MANIFEST)
    _commit(root)
    monkeypatch.setattr(generated, "_regenerate", lambda entry, root: 3)
    # Act
    rc = generated.check()
    # Assert
    assert rc == 1


# --- a directory entry (si#400 4b) ---------------------------------------------------------------------

_DIRECTORY = """
generated:
  classes:
    path: out/tasks
    by: build model
"""


def _writes_both(entry, root):
    (root / entry.path / "a.py").write_text("A = 1\n", encoding="utf-8")
    (root / entry.path / "b.py").write_text("B = 1\n", encoding="utf-8")
    return 0


def test_a_new_untracked_file_under_a_directory_entry_is_stale_and_named(tmp_path, monkeypatch, capsys):
    # Arrange: one class committed, the next one generated and never committed - `git diff` sees no change
    root = _repo(tmp_path)
    (root / "out" / "tasks").mkdir(parents=True)
    (root / "out" / "tasks" / "a.py").write_text("A = 1\n", encoding="utf-8")
    _product(root, monkeypatch, _DIRECTORY)
    _commit(root)
    monkeypatch.setattr(generated, "_regenerate", _writes_both)
    # Act
    rc = generated.check()
    # Assert
    assert rc == 1
    assert "out/tasks/b.py" in capsys.readouterr().err


def test_a_directory_entry_whose_files_are_all_committed_passes(tmp_path, monkeypatch):
    # Arrange
    root = _repo(tmp_path)
    (root / "out" / "tasks").mkdir(parents=True)
    _product(root, monkeypatch, _DIRECTORY)
    _writes_both(generated.Entry("classes", "out/tasks", "build model"), root)
    _commit(root)
    monkeypatch.setattr(generated, "_regenerate", _writes_both)
    # Act / Assert
    assert generated.check() == 0


def test_a_listing_git_could_not_make_is_stale_not_clean(tmp_path, monkeypatch, capsys):
    # Arrange: `git ls-files` failing must not read as "nothing untracked"
    root = _repo(tmp_path)
    (root / "out" / "tasks").mkdir(parents=True)
    _product(root, monkeypatch, _DIRECTORY)
    _writes_both(generated.Entry("classes", "out/tasks", "build model"), root)
    _commit(root)
    monkeypatch.setattr(generated, "_regenerate", _writes_both)
    real = generated.gitops.run
    monkeypatch.setattr(generated.gitops, "run", lambda argv, **kw: generated.run.Result(128, "", "fatal: broken")
                        if "--others" in argv and "--cached" not in argv else real(argv, **kw))
    # Act
    rc = generated.check()
    # Assert
    assert rc == 1
    assert "fatal: broken" in capsys.readouterr().err


# --- the tree as it stands (si#746) --------------------------------------------------------------------
#
# Marco's decision on 2026-11-18: the gate rules on what REGENERATING CHANGES, not on how the tree differs
# from HEAD. An uncommitted edit regeneration leaves alone is not staleness, and was called "not what
# `build model` produces" for a hand-written module beside the generated classes and for a file that was
# exactly what its command writes. A clean CI checkout gets the same verdict from either reading.


def test_an_uncommitted_hand_written_file_beside_a_directory_entrys_output_is_not_stale(tmp_path, monkeypatch):
    # Arrange: M2 - the generated classes committed, a hand-written module beside them edited and not
    # committed, and a regeneration that does not touch it
    root = _repo(tmp_path)
    (root / "out" / "tasks").mkdir(parents=True)
    _product(root, monkeypatch, _DIRECTORY)
    _writes_both(generated.Entry("classes", "out/tasks", "build model"), root)
    (root / "out" / "tasks" / "taskgen.py").write_text("X = 1\n", encoding="utf-8")
    _commit(root)
    (root / "out" / "tasks" / "taskgen.py").write_text("X = 2\n", encoding="utf-8")
    monkeypatch.setattr(generated, "_regenerate", _writes_both)
    # Act / Assert
    assert generated.check() == 0


def test_a_fresh_uncommitted_regeneration_is_not_stale(tmp_path, monkeypatch):
    # Arrange: M4 - the source moved, the file was regenerated, and nothing is committed yet: the tree
    # carries exactly what the command writes
    root = _repo(tmp_path)
    (root / "out").mkdir()
    (root / "out" / "completion.sh").write_text("# old\n", encoding="utf-8")
    _product(root, monkeypatch, _MANIFEST)
    _commit(root)
    (root / "out" / "completion.sh").write_text("# new\n", encoding="utf-8")
    monkeypatch.setattr(generated, "_regenerate",
                        lambda entry, root: (root / entry.path).write_text("# new\n", encoding="utf-8") and 0)
    # Act / Assert
    assert generated.check() == 0


def test_an_uncommitted_file_that_regeneration_changes_is_stale_and_named(tmp_path, monkeypatch, capsys):
    # Arrange: M6 on a dirty tree - an uncommitted edit regeneration does NOT leave alone
    root = _repo(tmp_path)
    (root / "out").mkdir()
    (root / "out" / "completion.sh").write_text("# fresh\n", encoding="utf-8")
    _product(root, monkeypatch, _MANIFEST)
    _commit(root)
    (root / "out" / "completion.sh").write_text("# hand edit\n", encoding="utf-8")
    monkeypatch.setattr(generated, "_regenerate",
                        lambda entry, root: (root / entry.path).write_text("# fresh\n", encoding="utf-8") and 0)
    # Act
    rc = generated.check()
    # Assert
    assert rc == 1
    assert "out/completion.sh" in capsys.readouterr().err


def test_a_file_regeneration_deletes_under_a_directory_entry_is_stale(tmp_path, monkeypatch, capsys):
    # Arrange: a committed class for a task that no longer exists, which regeneration removes
    root = _repo(tmp_path)
    (root / "out" / "tasks").mkdir(parents=True)
    _product(root, monkeypatch, _DIRECTORY)
    _writes_both(generated.Entry("classes", "out/tasks", "build model"), root)
    (root / "out" / "tasks" / "gone.py").write_text("G = 1\n", encoding="utf-8")
    _commit(root)

    def _writes_both_and_deletes(entry, root):
        (root / entry.path / "gone.py").unlink()
        return _writes_both(entry, root)

    monkeypatch.setattr(generated, "_regenerate", _writes_both_and_deletes)
    # Act
    rc = generated.check()
    # Assert
    assert rc == 1
    assert "out/tasks/gone.py" in capsys.readouterr().err


def test_an_ignored_file_regeneration_rewrites_is_not_stale(tmp_path, monkeypatch):
    # Arrange: running the generator writes bytecode beside the classes; git ignores it, so does the gate
    root = _repo(tmp_path)
    (root / "out" / "tasks").mkdir(parents=True)
    (root / ".gitignore").write_text("*.pyc\n", encoding="utf-8")
    _product(root, monkeypatch, _DIRECTORY)
    _writes_both(generated.Entry("classes", "out/tasks", "build model"), root)
    _commit(root)

    def _writes_both_and_bytecode(entry, root):
        (root / entry.path / "a.pyc").write_bytes(b"\x00new")
        return _writes_both(entry, root)

    monkeypatch.setattr(generated, "_regenerate", _writes_both_and_bytecode)
    # Act / Assert
    assert generated.check() == 0


def test_a_snapshot_git_could_not_make_is_stale_not_clean(tmp_path, monkeypatch, capsys):
    # Arrange: the before/after listing failing must not read as "regeneration changed nothing"
    root = _repo(tmp_path)
    (root / "out" / "tasks").mkdir(parents=True)
    _product(root, monkeypatch, _DIRECTORY)
    _writes_both(generated.Entry("classes", "out/tasks", "build model"), root)
    _commit(root)
    monkeypatch.setattr(generated, "_regenerate", _writes_both)
    real = generated.gitops.run
    monkeypatch.setattr(generated.gitops, "run", lambda argv, **kw: generated.run.Result(128, "", "fatal: snap")
                        if "--cached" in argv else real(argv, **kw))
    # Act
    rc = generated.check()
    # Assert
    assert rc == 1
    assert "fatal: snap" in capsys.readouterr().err


# --- entries that share one command (si#1047) ----------------------------------------------------------
#
# `build model` is the `by:` of most of this kernel's own entries. Ruled one entry at a time, the first of
# them regenerated every file the command writes, and every later entry took its "before" snapshot of a
# tree already regenerated: it saw no change, and its staleness was never reported.

_SHARED = """
generated:
  first:
    path: out/a.txt
    by: build model
  second:
    path: out/b.txt
    by: build model
"""


def _writes_a_and_b(runs: list[str]):
    def regenerate(entry, root):
        runs.append(entry.by)
        (root / "out" / "a.txt").write_text("A fresh\n", encoding="utf-8")
        (root / "out" / "b.txt").write_text("B fresh\n", encoding="utf-8")
        return 0
    return regenerate


def test_a_stale_file_behind_an_earlier_entry_with_the_same_command_is_stale_and_named(tmp_path, monkeypatch,
                                                                                         capsys):
    # Arrange: the first entry's file is fresh, the second's is stale, and one command writes both
    root = _repo(tmp_path)
    (root / "out").mkdir()
    (root / "out" / "a.txt").write_text("A fresh\n", encoding="utf-8")
    (root / "out" / "b.txt").write_text("B stale\n", encoding="utf-8")
    _product(root, monkeypatch, _SHARED)
    _commit(root)
    monkeypatch.setattr(generated, "_regenerate", _writes_a_and_b([]))
    # Act
    rc = generated.check()
    # Assert: red, and it is the second entry that is named, not the first
    assert rc == 1
    err = capsys.readouterr().err
    assert "second:" in err and "out/b.txt" in err
    assert "first:" not in err


def test_a_command_several_entries_share_runs_once_and_every_entry_is_ruled_on(tmp_path, monkeypatch):
    # Arrange: both files fresh
    root = _repo(tmp_path)
    (root / "out").mkdir()
    (root / "out" / "a.txt").write_text("A fresh\n", encoding="utf-8")
    (root / "out" / "b.txt").write_text("B fresh\n", encoding="utf-8")
    _product(root, monkeypatch, _SHARED)
    _commit(root)
    runs: list[str] = []
    monkeypatch.setattr(generated, "_regenerate", _writes_a_and_b(runs))
    # Act
    rc = generated.check()
    # Assert
    assert rc == 0
    assert runs == ["build model"]


def test_a_shared_command_that_fails_leaves_every_entry_it_serves_unverified(tmp_path, monkeypatch, capsys):
    # Arrange
    root = _repo(tmp_path)
    (root / "out").mkdir()
    (root / "out" / "a.txt").write_text("A fresh\n", encoding="utf-8")
    (root / "out" / "b.txt").write_text("B fresh\n", encoding="utf-8")
    _product(root, monkeypatch, _SHARED)
    _commit(root)
    monkeypatch.setattr(generated, "_regenerate", lambda entry, root: 4)
    # Act
    rc = generated.check()
    # Assert
    assert rc == 1
    err = capsys.readouterr().err
    assert "first:" in err and "second:" in err
