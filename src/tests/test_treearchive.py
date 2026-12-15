"""si#1195: `treearchive.pack` gives the same bytes for the same tree, whatever the disk adds to it."""
from __future__ import annotations

import gzip
import hashlib
import io
import os
import tarfile
from pathlib import Path

import pytest

from simplon.adapters import treearchive

#: name -> content, in an order that is not the archive's
TREE = {"index.html": b"<html>home</html>\n", "zeta.css": b"z{}\n", "docs/b.html": b"b\n", "docs/a.html": b"a\n",
        "docs/deep/x.js": b"x()\n", "été.txt": b"summer\n"}


def _build(root: Path, order, stamp: int, umask_bits: int) -> Path:
    root.mkdir(parents=True)
    for name in order:
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(TREE[name])
        os.chmod(path, 0o644 | umask_bits)
        os.utime(path, (stamp, stamp))
    (root / "empty").mkdir()
    return root


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_the_same_tree_packs_to_the_same_bytes_whatever_its_order_times_and_group_bits(tmp_path):
    one = _build(tmp_path / "one", list(TREE), 1_700_000_000, 0)
    two = _build(tmp_path / "two", list(reversed(TREE)), 1_800_000_000, 0o020)
    first = treearchive.pack(one, tmp_path / "one.tar.gz")
    again = treearchive.pack(one, tmp_path / "again.tar.gz")
    other = treearchive.pack(two, tmp_path / "two.tar.gz")
    assert first == again == other == _sha(tmp_path / "two.tar.gz")
    assert (tmp_path / "one.tar.gz").read_bytes() == (tmp_path / "two.tar.gz").read_bytes()


def test_a_changed_byte_a_new_file_or_an_executable_bit_changes_the_digest(tmp_path):
    tree = _build(tmp_path / "t", list(TREE), 1_700_000_000, 0)
    seen = {treearchive.pack(tree, tmp_path / "0.tar.gz")}
    (tree / "docs" / "a.html").write_bytes(b"A\n")
    seen.add(treearchive.pack(tree, tmp_path / "1.tar.gz"))
    (tree / "new.html").write_bytes(b"new\n")
    seen.add(treearchive.pack(tree, tmp_path / "2.tar.gz"))
    os.chmod(tree / "new.html", 0o755)
    seen.add(treearchive.pack(tree, tmp_path / "3.tar.gz"))
    assert len(seen) == 4


def test_the_members_carry_fixed_time_owner_and_mode_in_path_order_with_no_prefix(tmp_path):
    tree = _build(tmp_path / "t", list(TREE), 1_700_000_000, 0o020)
    os.chmod(tree / "docs" / "deep" / "x.js", 0o750)
    archive = tmp_path / "t.tar.gz"
    treearchive.pack(tree, archive)
    raw = archive.read_bytes()
    assert raw[4:8] == b"\0\0\0\0", "the gzip header carries a time"
    assert raw[3] & 0x08 == 0, "the gzip header carries a file name"
    with tarfile.open(fileobj=io.BytesIO(gzip.decompress(raw))) as tar:
        found = tar.getmembers()
    assert [m.name for m in found] == sorted(m.name for m in found)
    assert [m.name for m in found] == ["docs", "docs/a.html", "docs/b.html", "docs/deep", "docs/deep/x.js", "empty",
                                       "index.html", "zeta.css", "été.txt"]
    for member in found:
        assert (member.mtime, member.uid, member.gid, member.uname, member.gname) == (treearchive.MTIME, 0, 0, "", "")
        assert member.mode == (0o755 if member.isdir() or member.name == "docs/deep/x.js" else 0o644), member.name


def test_a_symlink_is_stored_as_the_link_and_not_followed(tmp_path):
    tree = _build(tmp_path / "t", ["index.html"], 1_700_000_000, 0)
    (tree / "outside").symlink_to("/etc")
    archive = tmp_path / "t.tar.gz"
    treearchive.pack(tree, archive)
    with tarfile.open(archive) as tar:
        link = tar.getmember("outside")
        assert link.issym() and link.linkname == "/etc"
        assert [m.name for m in tar.getmembers()] == ["empty", "index.html", "outside"]


def test_a_fifo_is_refused_by_name_rather_than_left_out(tmp_path):
    tree = _build(tmp_path / "t", ["index.html"], 1_700_000_000, 0)
    os.mkfifo(tree / "pipe")
    with pytest.raises(treearchive.NotPackable, match="pipe is neither a file"):
        treearchive.pack(tree, tmp_path / "t.tar.gz")


def test_no_directory_is_refused(tmp_path):
    with pytest.raises(treearchive.NotPackable, match="is not a directory"):
        treearchive.pack(tmp_path / "missing", tmp_path / "t.tar.gz")


def test_an_archive_written_inside_the_tree_it_packs_is_refused_naming_both(tmp_path):
    """si#1195 review: a directory whose `path:` holds the output root (`path: build`) would pack its own
    half-written archive."""
    tree = _build(tmp_path / "build", ["index.html"], 1_700_000_000, 0)
    target = tree / "release-assets" / "x.tar.gz"
    with pytest.raises(treearchive.NotPackable, match="would be written inside") as refused:
        treearchive.pack(tree, target)
    assert str(target) in str(refused.value) and str(tree) in str(refused.value)
    assert not target.exists()
