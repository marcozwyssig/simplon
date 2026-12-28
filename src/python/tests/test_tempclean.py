"""What `runner:disk-cleanup` takes out of the temporary directory, and above all what it leaves (si#1437).

The age is asked with a clock two days ahead instead of old files: a change time cannot be set back by a test, and that
is why the code asks for it."""
from __future__ import annotations

import ast
import os
import time
from fnmatch import fnmatch
from pathlib import Path

import pytest

import simplon
from simplon.adapters import tempclean
from simplon.tasks import image

DAY = 24 * 3600
LATER = 2 * DAY


def _tree(root: Path, name: str, size: int = 10) -> Path:
    (root / name / "deep").mkdir(parents=True)
    (root / name / "deep" / "file").write_bytes(b"x" * size)
    return root / name


def _clean(root: Path, ahead: float = LATER) -> tempclean.Cleaned:
    return tempclean.clean(root, now=time.time() + ahead)


@pytest.mark.parametrize("name", ["pip-unpack-abc", "simplon-library-x", "change-pr-1", "test-wheel-1"])
def test_an_old_entry_of_a_known_tool_goes(tmp_path, name):
    entry = _tree(tmp_path, name)
    done = _clean(tmp_path)
    assert not entry.exists()
    assert done.removed == 1 and done.failed == []


def test_an_entry_younger_than_a_day_stays(tmp_path):
    entry = _tree(tmp_path, "pip-unpack-abc")
    assert _clean(tmp_path, ahead=DAY - 60).removed == 0
    assert entry.exists()


def test_one_young_file_deep_inside_keeps_the_whole_entry(tmp_path):
    entry = _tree(tmp_path, "simplon-library-x")
    os.utime(entry / "deep" / "file", (time.time() + LATER, time.time() + LATER))
    assert _clean(tmp_path).removed == 0
    assert (entry / "deep" / "file").exists()


def test_a_file_that_only_claims_to_be_old_stays(tmp_path):
    """An unpacked archive brings its files' old times with it; the change time says when they came here."""
    entry = _tree(tmp_path, "pip-unpack-abc")
    for path in (entry / "deep" / "file", entry / "deep", entry):
        os.utime(path, (1, 1))
    assert _clean(tmp_path, ahead=0).removed == 0
    assert entry.exists()


def test_pytest_runs_go_one_by_one_because_their_directory_never_gets_old(tmp_path):
    runs = tmp_path / "pytest-of-ci"
    old, young = _tree(runs, "pytest-1"), _tree(runs, "pytest-2")
    os.utime(young, (time.time() + LATER, time.time() + LATER))
    (runs / "pytest-current").symlink_to(young)
    assert _clean(tmp_path).removed == 1
    assert not old.exists() and young.exists() and (runs / "pytest-current").is_symlink()


def test_in_pytests_directory_only_its_runs_go(tmp_path):
    runs = tmp_path / "pytest-of-ci"
    run, other = _tree(runs, "pytest-1"), _tree(runs, "notes")
    (runs / "pytest-7").write_bytes(b"x")
    assert _clean(tmp_path).removed == 1
    assert not run.exists() and other.exists() and (runs / "pytest-7").exists()


def test_the_pytest_directory_itself_stays_when_its_last_run_went(tmp_path):
    _tree(tmp_path / "pytest-of-ci", "pytest-1")
    assert _clean(tmp_path).removed == 1
    assert (tmp_path / "pytest-of-ci").is_dir()


@pytest.mark.parametrize("name", ["simplon-other.lock", "pip-abc", "pytest-of-ci"])
def test_a_plain_file_stays_whatever_its_name_and_is_named(tmp_path, name):
    """It may be a lock somebody holds, and a lock file's times say nothing about that."""
    (tmp_path / name).write_bytes(b"x")
    done = _clean(tmp_path)
    assert (tmp_path / name).exists() and done.removed == 0
    assert [found.name for found in done.unknown] == [name]


def test_an_unknown_name_stays_and_is_named_with_its_size(tmp_path):
    entry = _tree(tmp_path, "somebody-elses", size=300_000)
    done = _clean(tmp_path)
    assert entry.exists() and done.removed == 0
    assert [(found.name, found.files) for found in done.unknown] == [("somebody-elses", 1)]
    assert done.unknown[0].size >= 300_000


def test_only_the_largest_unknown_ones_are_named(tmp_path):
    for index in range(tempclean.NAMED + 3):
        _tree(tmp_path, f"other-{index}", size=100_000 * (index + 1))
    named = [found.name for found in _clean(tmp_path).unknown]
    assert named == [f"other-{index}" for index in range(tempclean.NAMED + 2, 2, -1)]


def test_an_entry_of_another_user_stays(tmp_path, monkeypatch):
    entry = _tree(tmp_path, "pip-unpack-abc")
    monkeypatch.setattr(tempclean.os, "getuid", lambda: os.stat(entry).st_uid + 1)
    assert _clean(tmp_path).removed == 0
    assert entry.exists()


def test_a_link_with_a_known_name_is_neither_followed_nor_removed(tmp_path):
    outside = _tree(tmp_path, "keep")
    temp = tmp_path / "temp"
    temp.mkdir()
    (temp / "pip-link").symlink_to(outside)
    assert _clean(temp).removed == 0
    assert (temp / "pip-link").is_symlink() and (outside / "deep" / "file").exists()


def test_a_link_inside_an_old_entry_goes_and_what_it_points_at_stays(tmp_path):
    outside = _tree(tmp_path, "keep")
    temp = tmp_path / "temp"
    entry = _tree(temp, "pip-unpack-abc")
    (entry / "link").symlink_to(outside)
    assert _clean(temp).removed == 1
    assert not entry.exists() and (outside / "deep" / "file").exists()


def test_what_could_not_be_removed_is_named(tmp_path, monkeypatch):
    _tree(tmp_path, "pip-unpack-abc")

    def refuse(path):
        raise PermissionError(13, "Permission denied", str(path))
    monkeypatch.setattr(tempclean.shutil, "rmtree", refuse)
    done = _clean(tmp_path)
    assert done.removed == 0
    assert len(done.failed) == 1 and "pip-unpack-abc" in done.failed[0][0] and done.failed[0][1] == "Permission denied"


def test_an_entry_that_vanishes_meanwhile_is_no_failure(tmp_path, monkeypatch):
    """Another runner's cleanup on the same machine may be faster."""
    _tree(tmp_path, "pip-unpack-abc")

    def gone(path):
        raise FileNotFoundError(2, "No such file or directory", str(path))
    monkeypatch.setattr(tempclean.shutil, "rmtree", gone)
    assert _clean(tmp_path).failed == []


def test_a_directory_that_cannot_be_listed_is_a_failure_and_not_an_empty_one(tmp_path):
    assert _clean(tmp_path / "absent").failed


def test_the_builders_lock_stays_however_old_it_is(tmp_path):
    """Two runs that lock two different files of one name do not wait for each other."""
    lock = tmp_path / image.BUILDER_LOCK.name
    lock.touch()
    assert _clean(tmp_path).removed == 0
    assert lock.exists()


def test_every_name_the_kernel_gives_a_temporary_directory_is_a_known_one():
    """A new `mkdtemp(prefix=...)` in the kernel that no pattern covers would be left behind for good."""
    found: list[str] = []
    for source in Path(simplon.__file__).parent.rglob("*.py"):
        for node in ast.walk(ast.parse(source.read_text(encoding="utf-8"))):
            if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                    and node.func.attr in ("mkdtemp", "TemporaryDirectory")):
                continue
            given = {word.arg: word.value for word in node.keywords}
            if "dir" not in given and isinstance(given.get("prefix"), ast.Constant):
                found.append(given["prefix"].value)
    assert found, "the walk found no temporary directory at all"
    assert [name for name in found if not any(fnmatch(name + "x", known) for known in tempclean.KNOWN)] == []
