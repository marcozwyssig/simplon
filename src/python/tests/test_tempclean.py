"""What `runner:disk-cleanup` takes out of the temporary directory, and above all what it leaves (si#1437).

The age is asked with a clock two days ahead instead of old files: a change time cannot be set back by a test, and that
is why the code asks for it."""
from __future__ import annotations

import ast
import os
import subprocess
import time
from fnmatch import fnmatch
from pathlib import Path
from types import SimpleNamespace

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


def test_a_run_pytest_gave_up_goes_however_young_it_is(tmp_path):
    # arrange: a test may have left a time in the future there
    runs = tmp_path / "pytest-of-ci"
    given_up, elsewhere, young = _tree(runs, "garbage-1b2c"), _tree(tmp_path, "garbage-1b2c"), _tree(runs, "pytest-2")
    for path in (given_up, given_up / "deep" / "file"):
        os.utime(path, (time.time() + 10 * LATER, time.time() + 10 * LATER))

    # act / assert
    assert _clean(tmp_path, ahead=0).removed == 1
    assert not given_up.exists() and elsewhere.exists() and young.exists()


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

    def refuse(path, onerror):
        onerror(os.unlink, str(path), (PermissionError, PermissionError(13, "Permission denied", str(path)), None))
    monkeypatch.setattr(tempclean.shutil, "rmtree", refuse)
    done = _clean(tmp_path)
    assert done.removed == 0
    assert len(done.failed) == 1 and "pip-unpack-abc" in done.failed[0][0] and done.failed[0][1] == "Permission denied"


@pytest.mark.parametrize("anothers", [True, False])
def test_one_file_that_refuses_keeps_nothing_else_there(tmp_path, monkeypatch, anothers):
    """si#1480: a container leaves root's files in a run, and the first of them ended the removal of 200000 others."""
    # arrange
    entry = _tree(tmp_path / "pytest-of-ci", "garbage-1b2c", size=300_000)
    for name in ("a", "z"):
        (entry / name).mkdir()
        (entry / name / "ours").write_bytes(b"x")
    (entry / "m").mkdir()
    (entry / "m" / "theirs").write_bytes(b"x")
    real = os.unlink

    def unlink(path, *, dir_fd=None):
        if os.path.basename(path) == "theirs":
            raise PermissionError(13, "Permission denied", path)
        real(path, dir_fd=dir_fd)
    monkeypatch.setattr(os, "unlink", unlink)
    monkeypatch.setattr(tempclean, "_is_ours", lambda path: not (anothers and path.name == "theirs"))

    # act
    done = _clean(tmp_path)

    # assert
    assert [path.name for path in entry.rglob("*")] == ["m", "theirs"]
    assert done.removed == 0 and done.freed >= 300_000
    assert (done.left, done.failed) == (([(str(entry), tempclean.ANOTHERS)], []) if anothers else ([], [(str(entry), "Permission denied")]))


def test_a_file_of_another_user_is_seen(tmp_path, monkeypatch):
    entry = _tree(tmp_path, "pip-unpack-abc")
    assert not tempclean._anothers(entry)
    monkeypatch.setattr(tempclean.os, "getuid", lambda: os.stat(entry).st_uid + 1)
    assert tempclean._anothers(entry)


def test_an_entry_that_vanishes_meanwhile_is_no_failure(tmp_path, monkeypatch):
    """Another runner's cleanup on the same machine may be faster."""
    _tree(tmp_path, "pip-unpack-abc")

    def gone(path, onerror):
        onerror(os.unlink, str(path), (FileNotFoundError, FileNotFoundError(2, "No such file or directory", str(path)), None))
    monkeypatch.setattr(tempclean.shutil, "rmtree", gone)
    assert _clean(tmp_path).failed == []


def _with(found: os.stat_result, **changed) -> SimpleNamespace:
    return SimpleNamespace(**{name: getattr(found, name) for name in dir(found) if name.startswith("st_")} | changed)


@pytest.mark.parametrize("where", ["", "/deep"])
def test_an_entry_a_directory_is_mounted_at_or_in_stays_whole(tmp_path, monkeypatch, where):
    """A bind mount of the same disk has the same device number, so only the list of mounts tells it."""
    entry = _tree(tmp_path, "pip-unpack-abc")
    monkeypatch.setattr(tempclean, "_mount_points", lambda: {"/", f"{entry}{where}"})
    done = _clean(tmp_path)
    assert (entry / "deep" / "file").exists() and done.removed == 0 and done.failed == []
    assert done.left == [(str(entry), "a directory is mounted in it")]


def test_a_mount_is_found_when_the_temporary_directory_is_reached_through_a_link(tmp_path, monkeypatch):
    entry = _tree(tmp_path / "real", "pip-unpack-abc")
    (tmp_path / "link").symlink_to(tmp_path / "real")
    monkeypatch.setattr(tempclean, "_mount_points", lambda: {str(entry / "deep")})
    assert _clean(tmp_path / "link").removed == 0
    assert (entry / "deep" / "file").exists()


def test_pytests_directory_that_is_a_mount_stays_and_a_mount_in_one_run_keeps_only_that_run(tmp_path, monkeypatch):
    one, two = _tree(tmp_path / "pytest-of-ci", "pytest-1"), _tree(tmp_path / "pytest-of-ci", "pytest-2")
    monkeypatch.setattr(tempclean, "_mount_points", lambda: {str(tmp_path / "pytest-of-ci")})
    assert _clean(tmp_path).removed == 0 and one.exists() and two.exists()
    monkeypatch.setattr(tempclean, "_mount_points", lambda: {str(one / "deep")})
    assert _clean(tmp_path).removed == 1 and one.exists() and not two.exists()


def test_a_name_that_only_begins_like_a_mount_goes(tmp_path, monkeypatch):
    entry = _tree(tmp_path, "pip-a")
    monkeypatch.setattr(tempclean, "_mount_points", lambda: {f"{entry}bc"})
    assert _clean(tmp_path).removed == 1


def test_the_mounts_are_read_with_their_escapes(tmp_path, monkeypatch):
    table = tmp_path / "mountinfo"
    table.write_text("36 35 98:0 /mnt1 /tmp/pip\\040a\\134b rw,noatime master:1 - ext3 /dev/root rw\n"
                     "37 35 98:0 / /tmp/\u00fc rw - ext3 /dev/root rw\n", encoding="utf-8")
    monkeypatch.setattr(tempclean, "MOUNTS", table)
    assert tempclean._mount_points() == {"/tmp/pip a\\b", "/tmp/\u00fc"}


def test_nothing_goes_when_linux_does_not_say_what_is_mounted(tmp_path, monkeypatch):
    entry = _tree(tmp_path, "pip-unpack-abc")
    monkeypatch.setattr(tempclean, "MOUNTS", tmp_path / "absent")
    monkeypatch.setattr(tempclean.sys, "platform", "linux")
    done = _clean(tmp_path)
    assert entry.exists() and done.failed


def test_an_entry_with_another_disk_in_it_stays_whole(tmp_path, monkeypatch):
    """The device number is what says it where there is no list of mounts."""
    entry, real = _tree(tmp_path, "pip-unpack-abc"), os.lstat
    monkeypatch.setattr(tempclean, "_mount_points", lambda: set())
    monkeypatch.setattr(tempclean.os, "lstat", lambda path, **kw: _with(real(path, **kw), st_dev=-1)
                        if str(path) == str(entry) else real(path, **kw))
    done = _clean(tmp_path)
    assert (entry / "deep" / "file").exists() and done.removed == 0
    assert done.left == [(str(entry), "another disk is mounted in it")]


def test_an_entry_that_cannot_be_read_whole_stays_and_is_a_failure(tmp_path, monkeypatch):
    """What could not be read may be young."""
    entry, real = _tree(tmp_path, "pip-unpack-abc"), os.scandir

    def refuse(path):
        if str(path) == str(entry / "deep"):
            raise PermissionError(13, "Permission denied", str(path))
        return real(path)
    monkeypatch.setattr(tempclean.os, "scandir", refuse)
    done = _clean(tmp_path)
    assert (entry / "deep" / "file").exists() and done.removed == 0
    assert done.failed == [(str(entry), "Permission denied")]


@pytest.mark.parametrize("where", ["", "deep"])
@pytest.mark.parametrize("a_file", [True, False])
def test_an_entry_that_holds_a_checkout_stays_and_is_counted(tmp_path, where, a_file):
    """A worktree and a submodule have a file of that name, a clone has a directory."""
    entry = _tree(tmp_path, "simplon-experiment")
    git = entry / where / ".git"
    git.write_text("gitdir: /elsewhere\n") if a_file else git.mkdir()
    done = _clean(tmp_path)
    assert (entry / "deep" / "file").exists() and done.removed == 0 and done.failed == []
    assert done.left == [(str(entry), "it holds a git checkout")]


def test_a_pytest_run_with_a_checkout_in_it_goes(tmp_path):
    """pytest made the directory itself, and tests make repositories in it."""
    run = _tree(tmp_path / "pytest-of-ci", "pytest-1")
    (run / "deep" / ".git").mkdir()
    done = _clean(tmp_path)
    assert not run.exists() and done.removed == 1 and done.left == []


def test_a_left_over_worktree_of_the_kernels_own_change_goes_and_its_repository_stays(tmp_path):
    """`changepr` works in a `git worktree add`, which always has a `.git` file."""
    repo, temp = tmp_path / "repo", tmp_path / "temp"
    temp.mkdir()
    git = ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "-C", str(repo)]
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    subprocess.run([*git, "commit", "-q", "--allow-empty", "-m", "one"], check=True)
    tree = temp / "change-pr-x"
    subprocess.run([*git, "worktree", "add", "-q", "--detach", str(tree)], check=True)
    assert (tree / ".git").is_file()
    assert _clean(temp, ahead=0).removed == 0 and tree.exists()   # the age holds for it as well
    done = _clean(temp)
    assert not tree.exists() and done.removed == 1 and done.left == []
    assert (repo / ".git" / "HEAD").exists()


def test_a_pytest_run_with_a_checkout_and_another_disk_in_it_stays(tmp_path, monkeypatch):
    run, real = _tree(tmp_path / "pytest-of-ci", "pytest-1"), os.lstat
    (run / ".git").mkdir()
    monkeypatch.setattr(tempclean, "_mount_points", lambda: set())
    monkeypatch.setattr(tempclean.os, "lstat", lambda path, **kw: _with(real(path, **kw), st_dev=-1)
                        if str(path) == str(run) else real(path, **kw))
    done = _clean(tmp_path)
    assert (run / "deep" / "file").exists() and done.left == [(str(run), "another disk is mounted in it")]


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
