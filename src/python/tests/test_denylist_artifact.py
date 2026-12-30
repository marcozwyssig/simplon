"""`test:denylist` over a shipped artifact (si#1296): what is opened, what counts, and what is red because it cannot be.

Against real archives. The image is what `docker save` would write, built here as a tar, so that the reading needs no
daemon; `test_denylist_artifact_e2e.py` has docker write one.
"""
from __future__ import annotations

import bz2
import gzip
import io
import json
import lzma
import shutil
import tarfile
import zipfile
from contextlib import contextmanager
from pathlib import Path

import pytest

from simplon.manifest import catalogue, context, load as manifest_mod
from simplon.tasks import artifactscan, denylist, image

PIECES = ["zorb", "lax"]
WORD = "".join(PIECES)
STARS = "*" * len(WORD)
MANIFEST = """\
words: 2
artifacts:
  tool:  { kind: binary, path: out/tool, platform: linux/amd64 }
  wheel: { kind: file, path: out/app.whl }
  notes: { kind: release-notes, path: out/notes.md }
  tree:  { kind: directory, path: out/tree }
  setup: { kind: msi, path: out/setup.msi, platform: windows/amd64 }
  bare:  { kind: tag }
  app:   { kind: image, registry: ghcr.io, repository: o/app, dockerfile: Dockerfile, context: ., tag: "1" }
"""


def _zip(files: dict[str, bytes], how: int = zipfile.ZIP_DEFLATED) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", how) as archive:
        for name, body in files.items():
            archive.writestr(name, body)
    return out.getvalue()


def _tar(files: dict[str, bytes]) -> bytes:
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w") as archive:
        for name, body in files.items():
            entry = tarfile.TarInfo(name)
            entry.size = len(body)
            archive.addfile(entry, io.BytesIO(body))
    return out.getvalue()


@pytest.fixture
def out(tmp_path, monkeypatch):
    (tmp_path / "demo.yaml").write_text(MANIFEST, encoding="utf-8")
    monkeypatch.setattr(context, "_current", context.ProductContext("demo", tmp_path, tmp_path / "demo.yaml"))
    (tmp_path / "out").mkdir()
    return tmp_path / "out"


def _check(capsys, artifact: str, **with_values) -> tuple[int, str]:
    rc = denylist.check(**{"needles": [PIECES], "artifact": artifact, **with_values})
    said = capsys.readouterr()
    return rc, said.out + said.err


# --- files ---------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("encoding", ["utf-8", "utf-16-le", "utf-16-be"])
def test_a_binary_is_read_as_utf8_and_as_utf16_and_each_place_counts_once(out, capsys, encoding):
    (out / "tool").write_bytes(b"\x7fELF\x00\x01" + WORD.title().encode(encoding) + b"\xff\xfe\x00")
    rc, said = _check(capsys, "tool", ceiling=1)
    assert rc == 0, said
    assert "binary 'tool': 1 file(s) read, 0 archive(s) opened" in said


def test_a_word_with_a_letter_outside_ascii_is_found_in_either_case(out, capsys):
    (out / "notes.md").write_bytes("Zörb ZÖRB zörb".encode() + b"\n" + "ZÖRB".encode("utf-16-le"))
    assert _check(capsys, "notes", needles=["zörb"], ceiling=4)[0] == 0


def test_another_letter_whose_bytes_differ_only_in_case_is_not_the_word(out, capsys):
    """In UTF-16 one byte of `\u0161` is an `a` and of `\u0141` an `A`."""
    (out / "tool").write_bytes("z\u0141z".encode("utf-16-le"))
    assert _check(capsys, "tool", needles=["z\u0161z"])[0] == 0


def test_places_that_share_letters_count_once(out, capsys):
    (out / "tool").write_bytes(b"anananana.anana")
    assert _check(capsys, "tool", needles=["anana"], ceiling=2)[0] == 0


def test_a_place_a_chunk_ends_in_is_found_once(out, capsys, monkeypatch):
    # arrange: one word across each end of a chunk, and one right at the end of the file
    monkeypatch.setattr(artifactscan, "CHUNK", 5000)
    body = bytearray(b"." * 20000)
    for at in (4996, 9999, 20000 - len(WORD)):
        body[at:at + len(WORD)] = WORD.encode()
    (out / "tool").write_bytes(bytes(body))

    # act / assert
    assert _check(capsys, "tool", ceiling=3)[0] == 0


def test_a_wheel_is_opened_and_its_files_are_named_as_they_stand_in_it(out, capsys):
    # arrange: the bytes of the wheel show no word, since they are compressed
    (out / "app.whl").write_bytes(_zip({f"{WORD}/client.py": f"# {WORD}\n".encode() * 50, "app/x.py": b"clean"}))
    assert WORD.encode() not in (out / "app.whl").read_bytes().replace(f"{WORD}/client.py".encode(), b"")

    # act
    rc, said = _check(capsys, "wheel")

    # assert
    assert rc == 1 and f"     51  {STARS}/client.py" in said and WORD not in said
    assert "51 occurrence(s) of the forbidden words in 1 place(s) of the file 'wheel', above the ceiling of 0" in said


def test_an_archive_in_an_archive_is_opened_whatever_it_is_called(out, capsys):
    (out / "app.whl").write_bytes(_zip({"lib/a.bin": _zip({"x.txt": WORD.encode()}), "b.gz": gzip.compress(WORD.encode()),
                                        "c.tgz": gzip.compress(_tar({"d/y.txt": WORD.encode()}))}))
    rc, said = _check(capsys, "wheel")
    assert rc == 1 and all(f"      1  {path}\n" in said for path in ("lib/a.bin!x.txt", "b.gz", "c.tgz!d/y.txt"))


def test_a_directory_is_read_with_everything_below_it(out, capsys):
    (out / "tree/a").mkdir(parents=True)
    (out / "tree/a" / f"{WORD}.txt").write_text(WORD, encoding="utf-8")
    (out / "tree/link").symlink_to(f"/opt/{WORD}")
    rc, said = _check(capsys, "tree", ceiling=3)
    assert rc == 0 and f"2  a/{STARS}.txt" in said and "1  link" in said


# --- what is left out ----------------------------------------------------------------------------------------------------


def test_an_exclusion_covers_a_path_in_the_artifact_and_what_is_packed_in_it(out, capsys):
    (out / "app.whl").write_bytes(_zip({"lib/a.jar": _zip({"x": WORD.encode()}), "y": b""}))
    assert _check(capsys, "wheel", exclude=[{"path": "lib/a.jar", "reason": "foreign"}])[0] == 0
    rc, said = _check(capsys, "wheel", ceiling=1, exclude=[{"path": "lib/b.jar", "reason": "foreign"}])
    assert rc == 1 and "`exclude:` names lib/b.jar, which no path in the artifact is under" in said


def test_an_allow_pattern_sees_the_text_around_each_place(out, capsys):
    # arrange: one name that may stay in each encoding, and one bare word
    (out / "tool").write_bytes(f"x{WORD}Name {WORD}.".encode() + f"x{WORD}Name ".encode("utf-16-le") + b"\x00" * 900)
    allow = ["zorb", "lax[A-Z]"]
    rc, said = _check(capsys, "tool", needles=[{"needle": PIECES, "allow": allow}], ceiling=1)
    assert rc == 0, said
    assert "2 occurrence(s) allowed by an `allow` pattern" in said


def test_an_allow_pattern_sees_past_the_end_of_a_chunk(out, capsys, monkeypatch):
    monkeypatch.setattr(artifactscan, "CHUNK", 5000)
    (out / "tool").write_bytes(b"." * (5000 - len(WORD)) + f"{WORD}Name".encode() + b"." * 5000)
    assert _check(capsys, "tool", needles=[{"needle": PIECES, "allow": ["zorb", "lax[A-Z]"]}])[0] == 0


def test_a_place_that_shares_letters_with_an_allowed_one_counts(out, capsys):
    (out / "tool").write_bytes(b"Xananana")
    assert _check(capsys, "tool", needles=[{"needle": "anana", "allow": "[A-Z]anana"}], ceiling=1)[0] == 0


# --- never 0 for what was not read ---------------------------------------------------------------------------------------


@pytest.mark.parametrize("name, body, why", [
    ("setup.msi", b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 600, "an MSI"),
    ("app.whl", _zip({"a": b"x" * 5000})[:-30], "it does not open to its end (BadZipFile)"),
    ("app.whl", gzip.compress(b"x" * 99999)[:60], "it does not open to its end (EOFError)"),
    ("app.whl", _zip({"a.tar.zst": b"\x28\xb5\x2f\xfd" + b"\x00" * 9}), "a.tar.zst (a zstd file"),
], ids=["msi", "a zip without its end", "a gzip without its end", "zstd in a zip"])
def test_what_cannot_be_opened_is_red_and_never_clean(out, capsys, name, body, why):
    (out / name).write_bytes(body)
    rc, said = _check(capsys, "setup" if name == "setup.msi" else "wheel")
    assert rc == 1 and why in said and "so there is no count" in said and "exactly the ceiling" not in said


HELD, CLEAN = WORD.encode() * 3, b"clean " * 200


def _damaged(tar: bytes, header: int) -> bytes:
    return tar[:header] + b"\xff" * 40 + tar[header + 40:]


def _ar(files: dict[str, bytes]) -> bytes:
    return b"!<arch>\n" + b"".join(f"{name:<16}{'0':<12}{'0':<6}{'0':<6}{'100644':<8}{len(body):<10}`\n".encode() + body
                                  + b"\n" * (len(body) % 2) for name, body in files.items())


def _v7(tar: bytes) -> bytes:
    """`tar`'s first header in the form from before `ustar`."""
    head = bytearray(tar[:257] + b"\0" * 255)
    head[148:156] = b" " * 8
    head[148:156] = f"{sum(head):06o}\0 ".encode()
    return bytes(head) + tar[512:]


def _unlisted(zipped: bytes, last: bool = False) -> bytes:
    """A zip of two files whose list leaves out the first, or the last."""
    at = zipped.rfind(b"PK\x05\x06")
    first = zipped.find(b"PK\x01\x02")
    second = zipped.find(b"PK\x01\x02", first + 4)
    kept, end = zipped[first:second] if last else zipped[second:at], bytearray(zipped[at:])
    end[8:10] = end[10:12] = (1).to_bytes(2, "little")
    end[12:16] = len(kept).to_bytes(4, "little")
    return zipped[:first] + kept + bytes(end)


def _behind(front: bytes, files: dict[str, bytes]) -> bytes:
    """A zip whose places count from the start of what stands in front, as `zipapp` writes it."""
    out = io.BytesIO(front)
    out.seek(0, io.SEEK_END)
    with zipfile.ZipFile(out, "a", zipfile.ZIP_DEFLATED) as archive:
        for name, body in files.items():
            archive.writestr(name, body)
    return out.getvalue()


_LZMA = lzma.compress(_tar({"a": HELD}), lzma.FORMAT_ALONE)
FOUND = {
    "two tars one after the other": _tar({"a": CLEAN}) + _tar({"b": gzip.compress(HELD)}),
    "two tars in one gzip": gzip.compress(_tar({"a": CLEAN}) + _tar({"b": gzip.compress(HELD)})),
    "two gzips": gzip.compress(CLEAN) + gzip.compress(HELD),
    "two bzip2 streams": bz2.compress(CLEAN) + bz2.compress(HELD),
    "two xz streams with padding": lzma.compress(CLEAN) + b"\0" * 8 + lzma.compress(HELD),
    "an old tar": _v7(_tar({"a": gzip.compress(HELD)})),
    "a deb": _ar({"debian-binary": b"2.0\n", "control.tar.gz": gzip.compress(_tar({"./control": CLEAN})),
                  "data.tar.xz": lzma.compress(_tar({"./usr/x": HELD}))}),
    "an lzma file": _LZMA,
    "a script in front of a zip": b"#!/usr/bin/env python3\n" + _zip({"a.py": HELD}),
    "a program in front of a zip": b"MZ" + bytes(range(256)) * 300 + _zip({"a.py": HELD}),
    "two zips": _zip({"a": HELD}) + _zip({"b": CLEAN}),
    "a packed file behind a zip": _zip({"a": CLEAN}) + gzip.compress(HELD),
}
FOUND |= {
    "a zip with 70 KB behind it": b"MZ" + _zip({"a": HELD}) + b"\1" * 70000,
    "a zip in a program that places its files itself": _behind(b"MZ" * 99, {"a": HELD}),
    "two zips in a program": b"MZ" + _zip({"a": HELD}) + b"\1" * 70000 + _zip({"b": CLEAN}),
    "a packed file between two zips": _zip({"a": CLEAN}) + gzip.compress(HELD) + _zip({"b": CLEAN}),
}
RED = {
    "a zip behind a program, cut off": b"MZ" + _zip({"a": HELD, "b": CLEAN})[:-30],
    "one cut off in front of a whole one": b"MZ" + _zip({"a": HELD})[:-30] + _zip({"b": CLEAN}),
    "a zip that does not list a file, behind a program": b"MZ" + _unlisted(_zip({"a": HELD, "b": CLEAN})),
    "a zstd with a frame to skip first": b"\x50\x2a\x4d\x18" + CLEAN,
    "an old lz4": b"\x02\x21\x4c\x18" + CLEAN,
    "a tar with a damaged header": _damaged(_tar({"a": CLEAN, "b": gzip.compress(HELD), "c": CLEAN}), 512 + 1536),
    "the same in a gzip": gzip.compress(_damaged(_tar({"a": CLEAN, "b": gzip.compress(HELD)}), 512 + 1536)),
    "a tar with bytes behind it": _tar({"a": CLEAN}) + gzip.compress(HELD),
    "a tar that ends in a header": _tar({"a": CLEAN, "b": HELD})[:512 + 1536 + 100],
    "bytes behind a gzip": gzip.compress(CLEAN) + lzma.compress(HELD),
    "bytes behind a bzip2": bz2.compress(CLEAN) + gzip.compress(HELD),
    "bytes behind an xz": lzma.compress(CLEAN) + gzip.compress(HELD),
    "bytes behind an lzma": lzma.compress(CLEAN, lzma.FORMAT_ALONE) + gzip.compress(HELD),
    "half a bzip2": bz2.compress(HELD * 99)[:-12],
    "half an xz": lzma.compress(HELD * 99)[:-12],
    "a zip that does not list a file": _unlisted(_zip({"a": HELD, "b": CLEAN})),
    "nor its last one": _unlisted(_zip({"a": CLEAN, "b": HELD}), last=True),
    "an ar with a damaged header": _ar({"a": CLEAN}) + b"x" * 60,
    "an ar whose header lost its mark": _ar({"a": CLEAN}) + b"x" * 48 + b"0".ljust(10) + b"xx",
    "an ar cut short": _ar({"a": CLEAN})[:-50],
    "a deb with zstd": _ar({"debian-binary": b"2.0\n", "data.tar.zst": b"\x28\xb5\x2f\xfd" + b"\0" * 9}),
    **{what: head + CLEAN for what, head in {
        "an rpm": b"\xed\xab\xee\xdb", "a rar": b"Rar!\x1a\x07\x01\0", "an lz4": b"\x04\x22\x4d\x18", "a .Z": b"\x1f\x9d\x90",
        "an lzip": b"LZIP\x01", "a squashfs": b"hsqs", "a cpio": b"070701", "a vmdk": b"KDMV"}.items()},
    "an iso": b"\0" * 32768 + b"\x01CD001\x01" + CLEAN,
    "a dmg": CLEAN * 9 + b"koly" + b"\0" * 508,
}


@pytest.mark.parametrize("what", FOUND)
def test_content_a_reader_of_pythons_stops_before_is_read(out, capsys, what):
    assert WORD.encode() not in FOUND[what]
    (out / "tool").write_bytes(FOUND[what])
    rc, said = _check(capsys, "tool", ceiling=3)
    assert rc == 0, said


@pytest.mark.parametrize("what", RED)
def test_content_that_cannot_be_reached_is_red(out, capsys, what):
    (out / "tool").write_bytes(RED[what])
    rc, said = _check(capsys, "tool")
    assert rc == 1 and "1 file(s) of the artifact could not be read, so there is no count" in said, said


@pytest.mark.parametrize("body, count, files", [
    (_tar({"a": CLEAN}) + b"\0" * 70000, 0, 1),
    (gzip.compress(_tar({"a": CLEAN})) + b"\0" * 99, 0, 1),
    (b"stub " + WORD.encode() + _zip({"a": HELD}), 4, 2),
    (b"stub " + WORD.encode() + _zip({"a": HELD}, zipfile.ZIP_STORED), 4, 2),
    (b"\x7fELF" + b"PK\x03\x04 PK\x01\x02 PK\x05\x06" + b"\1" * 40 + WORD.encode(), 1, 1),
    (b"MZ" + _zip({"a": _zip({"b": HELD}, zipfile.ZIP_STORED)}, zipfile.ZIP_STORED) + b"\1", 3, 3),
    (b"MZ" + _zip({"a": CLEAN}) + b"\x1f\x8b\x08 a program goes on " + WORD.encode(), 1, 3),
    *((b"MZ" + b"PK\x03\x04" + head + b"\0" * 16 + b"\1\0" + b"\0\0" + name, 0, 1) for head, name in (
        (b"\x74\0\0\0\x08\0", b"a"), (b"\x14\x61\0\0\x08\0", b"a"), (b"\x14\0\x80\0\x08\0", b"a"), (b"\x14\0\0\0\x50\0", b"a"),
        (b"\x14\0\0\0\x08\0", b"\1"))),
    (b"BZh is how a sentence may begin, " + WORD.encode(), 1, 1),
    (b"]" + b"\0" * 20 + WORD.encode(), 1, 1),
    (b"\x1f\x8b\x00\x30" + WORD.encode(), 1, 1),
    (b"\x1f\x9d\x00\x20" + WORD.encode(), 1, 1),
], ids=["padding of a tar", "padding of a gzip", "a stub counts once", "a stub of files not packed counts once", "a program that knows zip", "a zip as it is in a zip", "a program goes on behind its zip",
        *(f"no header of a zip: {what}" for what in ("version", "system", "flags", "method", "name")), "BZh in a text", "] and zeros", "nearly a gzip", "nearly a .Z"])
def test_what_only_looks_broken_is_read(out, capsys, body, count, files):
    (out / "tool").write_bytes(body)
    rc, said = _check(capsys, "tool", ceiling=count)
    assert rc == 0 and f"{files} file(s) read" in said, said


@pytest.mark.parametrize("program", ["python3", "git", "docker", "gh"])
def test_a_zip_behind_a_real_program_that_holds_the_marks_of_a_zip_itself(out, capsys, program):
    # arrange
    if not (found := shutil.which(program)):
        pytest.skip(f"no {program} on this machine")
    front = Path(found).resolve().read_bytes()
    if not front.startswith(b"\x7fELF") or b"PK\x03\x04" not in front:
        pytest.skip(f"this {program} is no program with the mark in it")

    # act / assert: alone, with a clean zip, with one that holds the word, with more behind that one, and with half of it
    for body, ceiling, files, why in [(front, 0, 1, ""), (front + _zip({"a": CLEAN}), 0, 2, ""), (front + _zip({"a": HELD}), 3, 2, ""),
                                      (front + _zip({"a": HELD}) + b"\1" * 70000, 3, 3, ""),
                                      (front + _zip({"a": HELD})[:-30], 0, 1, "it holds the beginning of a zip and not its end")]:
        (out / "tool").write_bytes(body)
        rc, said = _check(capsys, "tool", ceiling=ceiling)
        assert rc == (1 if why else 0) and (why or f"{files} file(s) read") in said, said


@pytest.mark.parametrize("chunk", [5, 6, 7])
def test_a_mark_that_a_chunks_end_divides_is_found(out, capsys, monkeypatch, chunk):
    monkeypatch.setattr(artifactscan, "CHUNK", chunk)
    (out / "tool").write_bytes(b"MZ" + _zip({"a": HELD}))
    rc, said = _check(capsys, "tool", ceiling=3)
    assert rc == 0, said


def test_an_artifact_that_is_a_link_is_read_and_a_link_in_it_is_a_name(out, capsys):
    (out / "built").write_bytes(HELD)
    (out / "tool").symlink_to("built")
    rc, said = _check(capsys, "tool", ceiling=3)
    assert rc == 0, said
    (out / "tree").mkdir()
    (out / "tree/a").write_bytes(CLEAN)
    (out / "tree/link").symlink_to("../built")
    rc, said = _check(capsys, "tree")
    assert rc == 0, said


def test_a_zip_written_as_a_stream_has_nothing_beside_its_files(out, capsys):
    class _OneWay(io.BytesIO):
        def tell(self):
            raise OSError("a pipe")
    packed = _OneWay()
    with zipfile.ZipFile(packed, "w", zipfile.ZIP_DEFLATED) as archive:
        for name in ("a", "b"):
            archive.writestr(name, CLEAN)
            assert archive.getinfo(name).flag_bits & 8
    (out / "app.whl").write_bytes(packed.getvalue())
    rc, said = _check(capsys, "wheel")
    assert rc == 0 and "2 file(s) read, 1 archive(s) opened" in said, said


@pytest.mark.parametrize("limits, body, why", [
    ({"depth": 2}, _zip({"a": _zip({"b": _zip({"c": b"x"})})}), "a!b (an archive inside 2 others; `limits: { depth: ... }`"),
    ({"depth": 1}, _zip({"a": b"stub" + _zip({"c": b"x"})}), "a (an archive inside 1 others"),
    ({"hits": 5}, HELD * 2, "it holds more than 5 matches"),
], ids=["depth", "depth behind a stub", "hits"])
def test_past_a_limit_there_is_no_count_and_a_higher_one_reads_on(out, capsys, limits, body, why):
    (out / "tool").write_bytes(body)
    rc, said = _check(capsys, "tool", limits=limits)
    assert rc == 1 and why in said and "so there is no count" in said and "exactly the ceiling" not in said, said
    rc, said = _check(capsys, "tool", ceiling=body.count(WORD.encode()), limits={key: value + 1 for key, value in limits.items()})
    assert rc == 0, said


def test_a_small_file_that_unpacks_without_end_is_stopped(out, capsys, monkeypatch):
    monkeypatch.setattr(artifactscan, "GIGABYTE", 1_000_000)
    (out / "tool").write_bytes(gzip.compress(b"\0" * 3_000_000))
    rc, said = _check(capsys, "tool", limits={"gigabytes": 2})
    assert rc == 1 and "it unpacks to more than 2 GB" in said and "limits: { gigabytes: ... }" in said
    assert _check(capsys, "tool", limits={"gigabytes": 4})[0] == 0


@pytest.mark.parametrize("limits, why", [
    ({"minutes": 3}, "takes `gigabytes`, `depth`, `hits` and nothing else"), ([], "nothing else"), ({"hits": 0}, "whole number of 1 or more"),
    ({"depth": True}, "whole number"), ({"depth": 51}, "is more than 50")])
def test_a_limit_nobody_reads_is_refused(out, limits, why):
    with pytest.raises(context.TaskRefused, match=why):
        denylist.check(needles=[PIECES], artifact="tool", limits=limits)


def test_a_limit_without_an_artifact_is_refused(out):
    with pytest.raises(context.TaskRefused, match="this task consumes none"):
        denylist.check(needles=[PIECES], limits={"depth": 3})


def test_a_name_in_an_archive_cannot_write_a_line_of_its_own(out, capsys):
    # arrange: one with a hit and one that cannot be opened
    bad = "a\n::error::x\x1b[31m\r\u202e\u2028\u2029b"
    (out / "app.whl").write_bytes(_zip({bad: WORD.encode(), bad + "2": b"MSCF"}))
    # act
    rc, said = _check(capsys, "wheel")
    # assert
    shown = r"a\n::error::x\x1b[31m\r\u202e\u2028\u2029b"
    assert rc == 1 and f"1  {shown}\n" in said and f"{shown}2 (a cabinet" in said, said
    assert not any(line.startswith("::") for line in said.splitlines()) and "\x1b[31m\r" not in said


def test_an_artifact_that_was_not_built_is_red(out, capsys):
    rc, said = _check(capsys, "wheel")
    assert rc == 1 and "there is no file 'wheel' at" in said and "build it first" in said


def test_an_empty_directory_is_not_0_occurrences(out, capsys):
    (out / "tree").mkdir()
    rc, said = _check(capsys, "tree")
    assert rc == 1 and "there is no file in it, so nothing was scanned" in said


def test_an_artifact_with_nothing_on_this_machine_is_refused(out):
    with pytest.raises(context.TaskRefused, match="'bare' is a `tag` without a `path:`"):
        denylist.check(needles=[PIECES], artifact="bare")
    with pytest.raises(ValueError, match="declares none of that name"):
        denylist.check(needles=[PIECES], artifact="gone")


# --- an image ------------------------------------------------------------------------------------------------------------


def _image(monkeypatch, layers: list[bytes], *, config: dict | None = None, broken: bool = False) -> None:
    body = _tar({**{f"blobs/sha256/{n}{'0' * 63}": layer for n, layer in enumerate(layers)},
                 "blobs/sha256/c0": json.dumps(config or {}).encode(),
                 "manifest.json": json.dumps([{"RepoTags": [f"ghcr.io/{WORD}/app:1"]}]).encode()})

    @contextmanager
    def saved(reference):
        assert reference == "ghcr.io/o/app:1"
        yield io.BytesIO(body)
        if broken:
            raise artifactscan.SaveFailed("`docker save` broke off (rc 1): gone")
    monkeypatch.setattr(artifactscan, "saved", saved)
    monkeypatch.setattr(denylist.docker, "ensure_docker", lambda: None)
    monkeypatch.setattr(image, "present_locally", lambda ref: True)


def test_every_layer_of_an_image_is_read_also_what_a_later_one_deletes(out, monkeypatch, capsys):
    # arrange: the wheel a build copied in, taken away by the next layer, and a layer that is packed
    _image(monkeypatch, [_tar({"tmp/app.whl": _zip({"a.py": WORD.encode()})}), gzip.compress(_tar({"tmp/.wh.app.whl": b"", "etc/x": WORD.encode()}))])

    # act
    rc, said = _check(capsys, "app")

    # assert: docker's own wrapping, which holds the name on this machine, is not in the image
    assert rc == 1 and "image 'app': 4 file(s) in 2 layer(s) read" in said
    assert "1  layer 000000000000  tmp/app.whl!a.py" in said and "1  layer 100000000000  etc/x" in said
    assert "2 occurrence(s)" in said


def test_the_settings_of_an_image_are_read(out, monkeypatch, capsys):
    _image(monkeypatch, [_tar({"a": b"x"})], config={"config": {"Labels": {"vendor": WORD}}})
    rc, said = _check(capsys, "app")
    assert rc == 1 and "1  the settings of the image" in said


def test_an_image_docker_did_not_write_to_its_end_has_no_count(out, monkeypatch, capsys):
    _image(monkeypatch, [_tar({"a": b"x"})], broken=True)
    rc, said = _check(capsys, "app")
    assert rc == 1 and "could not be read, so there is no count" in said and "exactly" not in said


def test_an_image_that_is_not_on_this_machine_is_red(out, monkeypatch, capsys):
    _image(monkeypatch, [])
    monkeypatch.setattr(image, "present_locally", lambda ref: False)
    rc, said = _check(capsys, "app")
    assert rc == 1 and "ghcr.io/o/app:1 is not on this machine" in said


# --- the task ------------------------------------------------------------------------------------------------------------


def test_a_check_of_an_artifact_is_a_component_test_and_one_of_the_sources_a_unit_test():
    loaded = manifest_mod.load("""\
words: 2
commands:
  ship: { impl: "simplon.test_impls:nullary", help: "Ship.", unattended: true }
  make: { impl: "simplon.test_impls:nullary", help: "Make.", unattended: true, output: { wheel: { accepts: file } } }
artifacts:
  wheel: { kind: file, path: out/app.whl }
ci:
  build:
    tasks:
      wheel: { command: make, produces: { wheel: wheel } }
  test:
    tasks:
      words: { command: "test:denylist", with: { needles: [["a", "b"]] } }
      words-wheel: { command: "test:denylist", with: { needles: [["a", "b"]] }, consumes: { artifact: wheel } }
      words-all: { command: "test:denylist", level: system, with: { needles: [["a", "b"]] }, consumes: { artifact: wheel } }
""", catalogue=catalogue.load(), manifest_path="demo.yaml")
    assert {name: task.level for name, task in loaded.tasks["test"].items() if name.startswith("words")} == {
        "words": ("unit",), "words-wheel": ("component",), "words-all": ("system",)}
