"""si#1321: `release:image` puts the archives several machines built, one platform each, together into one index.

The archives here are written by the test, in the layout buildx writes (read off a real one, `test_image_per_platform_e2e.py`
holds it with real builds and a real registry): one platform's manifest, with or without an index around it.
"""
from __future__ import annotations

import hashlib
import io
import json
import tarfile
from pathlib import Path

import pytest

from simplon.adapters import githubpackages
from simplon.kernel.run import Result
from simplon.manifest import context, results
from simplon.manifest.context import ProductContext
from simplon.tasks import image

INDEX = "application/vnd.oci.image.index.v1+json"
MANIFEST = "application/vnd.oci.image.manifest.v1+json"
_MANIFEST = """
product: demo
words: 2
artifacts:
  app: { kind: image, registry: ghcr.io/owner, repository: app, dockerfile: Dockerfile, context: ., tag: "1", platforms: [linux/amd64, linux/arm64] }
  app-oci: { kind: directory, path: build/oci }
  app-check: { kind: test-result, path: build/check.json }
"""


def _descriptor(raw: bytes, media: str, blobs: dict[str, bytes], **more: object) -> dict:
    digest = "sha256:" + hashlib.sha256(raw).hexdigest()
    blobs[digest] = raw
    return {"mediaType": media, "digest": digest, "size": len(raw), **more}


def _part(root: Path, job: str, platform: str, *, attested: bool = True, layer: bytes = b"shared") -> str:
    """One job's archive of `platform` with its record and a green test record, as the hand-off lays them down; the
    platform manifest's digest."""
    os_, arch = platform.split("/")
    blobs: dict[str, bytes] = {}
    config = _descriptor(json.dumps({"architecture": arch, "os": os_}).encode(), "application/vnd.oci.image.config.v1+json", blobs)
    held = _descriptor(json.dumps({"schemaVersion": 2, "mediaType": MANIFEST, "config": config, "layers": [
        _descriptor(layer, "application/vnd.oci.image.layer.v1.tar", blobs)]}).encode(), MANIFEST, blobs,
        platform={"os": os_, "architecture": arch})
    top = held
    if attested:
        said = _descriptor(json.dumps({"schemaVersion": 2, "mediaType": MANIFEST, "config": config, "layers": [],
                                       "annotations": {"of": held["digest"]}}).encode(), MANIFEST, blobs,
                           platform={"os": "unknown", "architecture": "unknown"},
                           annotations={"vnd.docker.reference.digest": held["digest"]})
        top = _descriptor(json.dumps({"schemaVersion": 2, "mediaType": INDEX, "manifests": [held, said]}).encode(), INDEX, blobs)
    where = root / "build/cells" / job / "build"
    (where / "oci").mkdir(parents=True)
    with tarfile.open(where / "oci/app.oci.tar", "w") as out:
        for name, raw in (("oci-layout", b'{"imageLayoutVersion": "1.0.0"}'),
                          ("index.json", json.dumps({"schemaVersion": 2, "manifests": [
                              {**top, "annotations": {"org.opencontainers.image.ref.name": "1"}}]}).encode()),
                          *((f"blobs/{digest.replace(':', '/')}", raw) for digest, raw in blobs.items())):
            info = tarfile.TarInfo(name)
            info.size = len(raw)
            out.addfile(info, io.BytesIO(raw))
    (where / "oci/app.digests.json").write_text(json.dumps({"index": top["digest"], "platforms": {platform: held["digest"]}}))
    (where / "check.json").write_text(json.dumps({"verdict": 0, "runs": [
        {"reference": f"ghcr.io/owner/app:1-{os_}-{arch}", "id": held["digest"]}]}))
    return str(held["digest"])


@pytest.fixture(autouse=True)
def pushed(tmp_path, monkeypatch):
    (tmp_path / "demo.yaml").write_text(_MANIFEST, encoding="utf-8")
    monkeypatch.setattr(context, "_current", ProductContext("demo", tmp_path, tmp_path / "demo.yaml"))
    monkeypatch.setattr(image, "provenance", lambda root: {})
    monkeypatch.setattr(githubpackages, "require_oras", lambda: None)
    seen: list[tuple[Path, str]] = []
    monkeypatch.setattr(image, "_credentialed", lambda cfg, ref, login, push: push())
    monkeypatch.setattr(image, "_package_holds", lambda cfg, ref: 0)
    monkeypatch.setattr(image, "_push_archive", lambda cfg, ref, tar, index: seen.append((tar, index)) or 0)
    return seen


def _release(**more) -> int:
    return results.guarded(["app-check"], lambda: image.release(name="app", archive="app-oci", **more))


def _index(tar: Path, digest: str) -> tuple[dict, set[str]]:
    with tarfile.open(tar) as archive:
        names = archive.getnames()
        assert len(names) == len(set(names))
        held = archive.extractfile(f"blobs/{digest.replace(':', '/')}")
        assert held is not None
        return json.loads(held.read()), set(names)


def test_the_parts_of_two_machines_are_pushed_as_one_index(tmp_path, pushed):
    amd = _part(tmp_path, "artifacts", "linux/amd64")
    arm = _part(tmp_path, "artifacts-linux-arm64", "linux/arm64", attested=False)
    assert _release() == 0
    (tar, digest), = pushed
    index, names = _index(tar, digest)
    assert index["mediaType"] == INDEX
    assert {"/".join(each["platform"].values()): each["digest"] for each in index["manifests"]
            if each["platform"]["os"] != "unknown"} == {"linux/amd64": amd, "linux/arm64": arm}
    assert len(index["manifests"]) == 3    # and the attestation of the one that had one
    assert {f"blobs/{each['digest'].replace(':', '/')}" for each in index["manifests"]} <= names


def test_the_same_parts_make_the_same_index(tmp_path, pushed):
    _part(tmp_path, "artifacts", "linux/amd64")
    _part(tmp_path, "artifacts-linux-arm64", "linux/arm64")
    assert _release(dry_run=True) == 0 and not pushed
    assert _release() == 0 and _release() == 0
    assert pushed[0] == pushed[1]


def test_a_missing_platform_is_red_and_pushes_nothing(tmp_path, pushed, capsys):
    _part(tmp_path, "artifacts", "linux/amd64")
    assert _release() == 1 and not pushed
    assert "linux/arm64" in "".join(capsys.readouterr())


def test_a_platform_two_machines_built_is_red(tmp_path, pushed, capsys):
    for job, platform in (("a", "linux/amd64"), ("b", "linux/arm64"), ("c", "linux/arm64")):
        _part(tmp_path, job, platform)
    assert _release() == 1 and not pushed
    assert "'b' and 'c'" in "".join(capsys.readouterr())


def test_a_part_that_is_not_what_its_record_says_is_red(tmp_path, pushed, capsys):
    _part(tmp_path, "artifacts", "linux/amd64")
    _part(tmp_path, "artifacts-linux-arm64", "linux/arm64")
    record = tmp_path / "build/cells/artifacts-linux-arm64/build/oci/app.digests.json"
    record.write_text(record.read_text().replace("sha256:", "sha256:0", 1))
    assert _release() == 1 and not pushed
    assert "artifacts-linux-arm64" in "".join(capsys.readouterr())


def test_a_part_without_its_record_is_red(tmp_path, pushed):
    _part(tmp_path, "artifacts", "linux/amd64")
    _part(tmp_path, "artifacts-linux-arm64", "linux/arm64")
    (tmp_path / "build/cells/artifacts-linux-arm64/build/oci/app.digests.json").unlink()
    assert _release() == 1 and not pushed


def _own(root: Path, platform: str) -> None:
    """The part this job built itself: where a build always writes, not under `build/cells/`."""
    _part(root, "own", platform)
    (root / "build/cells/own/build/oci").rename(root / "build/oci")
    (root / "build/cells/own/build/check.json").rename(root / "build/check.json")
    (root / "build/cells/own/build").rmdir()
    (root / "build/cells/own").rmdir()


def test_the_releasing_jobs_own_part_joins_the_other_machines(tmp_path, pushed):
    _own(tmp_path, "linux/amd64")
    _part(tmp_path, "release-linux-arm64", "linux/arm64")
    assert _release() == 0 and len(pushed) == 1


def test_an_archive_left_over_in_that_place_is_a_platform_built_twice_and_red(tmp_path, pushed, capsys):
    """Two answers to what is released, and neither is picked."""
    _own(tmp_path, "linux/amd64")
    _part(tmp_path, "artifacts", "linux/amd64")
    _part(tmp_path, "artifacts-linux-arm64", "linux/arm64")
    assert _release() == 1 and not pushed
    assert "linux/amd64 was built by 'this one' and 'artifacts'" in "".join(capsys.readouterr())


@pytest.mark.parametrize("spoil", ["red", "absent", "other"])
def test_every_machines_test_record_counts(tmp_path, pushed, spoil):
    _part(tmp_path, "artifacts", "linux/amd64")
    _part(tmp_path, "artifacts-linux-arm64", "linux/arm64")
    record = tmp_path / "build/cells/artifacts-linux-arm64/build/check.json"
    if spoil == "red":
        record.write_text(record.read_text().replace('"verdict": 0', '"verdict": 1'))
    elif spoil == "absent":
        record.unlink()
    else:
        record.write_text(record.read_text().replace('"id": "sha256:', '"id": "sha256:0'))
    assert _release() == 1 and not pushed


def test_a_record_nobody_wrote_is_still_not_written(tmp_path, pushed, capsys):
    assert _release() == 1 and not pushed
    assert "has not been written" in "".join(capsys.readouterr())


def test_a_narrowed_build_that_is_a_part_writes_the_archive_of_its_platform(tmp_path):
    (tmp_path / "Dockerfile").write_text("FROM scratch\n", encoding="utf-8")
    cfg, _ = image._declared_for("app", "build:image")
    whole = {name for name in image.bake_definition(cfg, "app", "r:1", {}, tmp_path, "linux/arm64", tmp_path / "oci",
                                                    staging=tmp_path)["target"]}
    assert "app__oci" not in whole
    part = image.bake_definition(cfg, "app", "r:1", {}, tmp_path, "linux/arm64", tmp_path / "oci", staging=tmp_path,
                                 part=True)["target"]["app__oci"]
    assert part["platforms"] == ["linux/arm64"]
    assert part["output"] == [f"type=oci,dest={tmp_path / 'oci/app.oci.tar'}"]


def test_a_part_names_its_platform_and_its_archive(capsys):
    assert image.build(name="app", platform="linux/arm64", part=True) == 1
    assert image.build(name="app", archive="app-oci", part=True) == 1
    assert "".join(capsys.readouterr()).count("`part`") == 2
