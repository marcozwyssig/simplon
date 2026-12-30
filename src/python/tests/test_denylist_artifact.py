"""`test:denylist` over a shipped artifact (si#1296): what is opened, what counts, and what is red because it cannot be.

Against real archives. The image is what `docker save` would write, built here as a tar, so that the reading needs no
daemon; `test_denylist_artifact_e2e.py` has docker write one.
"""
from __future__ import annotations

import gzip
import io
import json
import tarfile
import zipfile
from contextlib import contextmanager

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


def _zip(files: dict[str, bytes]) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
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


def test_an_archive_that_never_ends_is_red(out, capsys, monkeypatch):
    monkeypatch.setattr(artifactscan, "DEEPEST", 2)
    (out / "app.whl").write_bytes(_zip({"a": _zip({"b": _zip({"c": b"x"})})}))
    rc, said = _check(capsys, "wheel")
    assert rc == 1 and "a!b (an archive inside 2 others)" in said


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
