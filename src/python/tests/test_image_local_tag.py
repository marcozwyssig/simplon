"""si#1056: `build:image` tags the image with the entry's `local:` name, beside the registry reference or alone.

A topology that names its images `<name>:local` needs that tag; some of those images are published too, the others
never leave the machine. Everything docker is a recorded stand-in here; `test_image_per_platform_e2e.py` asks a real
daemon.
"""
from __future__ import annotations

import pytest

from simplon.adapters import docker
from simplon.kernel.run import Result
from simplon.manifest import catalogue, context, load
from simplon.manifest.context import ProductContext
from simplon.tasks import image

_MANIFEST = """
product: demo
words: 2
artifacts:
  both: { kind: image, registry: ghcr.io/owner, repository: demo-frr, dockerfile: Dockerfile, context: ., local: "demo-frr:local" }
  alone: { kind: image, dockerfile: Dockerfile, context: ., local: "demo-side:local" }
  upon: { kind: image, dockerfile: Dockerfile, context: ., local: "demo-upon:local", contexts: [alone] }
  half: { kind: image, registry: ghcr.io/owner, dockerfile: Dockerfile, context: ., local: "demo-half:local" }
  many: { kind: image, dockerfile: Dockerfile, context: ., local: "demo-many:local", platforms: [linux/amd64, linux/arm64] }
"""


@pytest.fixture(autouse=True)
def calls(tmp_path, monkeypatch):
    (tmp_path / "demo.yaml").write_text(_MANIFEST, encoding="utf-8")
    (tmp_path / "Dockerfile").write_text("FROM scratch\n", encoding="utf-8")
    monkeypatch.setattr(context, "_current", ProductContext("demo", tmp_path, tmp_path / "demo.yaml"))
    monkeypatch.setattr(docker, "ensure_docker", lambda: None)
    monkeypatch.setattr(image, "provenance", lambda root: {"VERSION": "v1.2.3", "REVISION": "abc"})
    made: list[list[str]] = []

    def run(argv, **_):
        made.append(list(argv))
        return Result(0, "linux/amd64\n" if argv[:2] == ["docker", "version"] else "", "")

    monkeypatch.setattr(image, "run", run)
    monkeypatch.setattr(image, "stream", lambda argv, **_: made.append(list(argv)) or 0)
    return made


def _tags(calls) -> list[str]:
    build = next(call for call in calls if call[:2] == ["docker", "build"])
    return [build[at + 1] for at, word in enumerate(build) if word == "--tag"]


def test_an_image_with_a_registry_and_a_local_name_is_tagged_with_both(calls):
    assert image.build(name="both", tag="1.0") == 0
    assert _tags(calls) == ["ghcr.io/owner/demo-frr:1.0", "demo-frr:local"]


def test_an_image_with_only_a_local_name_is_built_under_that_name_alone(calls):
    assert image.build(name="alone") == 0
    assert _tags(calls) == ["demo-side:local"]


def test_a_version_handed_to_a_local_only_image_is_stamped_and_said_not_to_name_it(calls, capsys):
    assert image.build(name="alone", tag="v2.0.0") == 0
    assert _tags(calls) == ["demo-side:local"]
    assert "VERSION=v2.0.0" in next(call for call in calls if call[:2] == ["docker", "build"])
    assert "v2.0.0 does not name it" in "".join(capsys.readouterr())


def test_a_local_only_image_is_run_by_test_image_under_its_local_name(calls):
    assert image.smoke(name="alone", argv="--version") == 0
    assert "demo-side:local" in next(call for call in calls if call[:2] == ["docker", "run"])


def test_an_image_built_from_a_local_only_one_finds_it_by_its_local_name(calls):
    assert image.build(name="upon") == 0
    assert any(call[:2] == ["docker", "image"] and "demo-side:local" in call for call in calls)


def test_a_local_only_image_is_not_released(calls):
    with pytest.raises(ValueError, match="no `registry:`"):
        image.release(name="alone", tag="1.0")
    assert not [call for call in calls if "push" in call]


@pytest.mark.parametrize("bound", ["consumes: { image: alone }", "with: { name: alone }"])
def test_a_release_of_a_local_only_image_is_refused_when_the_manifest_is_loaded(bound):
    """At run time it is red after the tag is cut."""
    commands = """
ci:
  build: { tasks: { alone: { command: "build:image", produces: { image: alone } } } }
  release: { tasks: { push: { command: "release:image", BOUND } } }
""".replace("BOUND", bound)
    with pytest.raises(ValueError, match="'release push' publishes 'alone', which has only a `local:` name"):
        load.load(_MANIFEST + commands, catalogue=catalogue.load(), manifest_path="demo.yaml")


def test_one_registry_key_beside_the_local_name_is_a_mistake_and_not_a_local_only_image(calls):
    with pytest.raises(ValueError, match="no `repository:`"):
        image.build(name="half")


def test_the_daemons_own_platform_gets_the_local_name(calls, monkeypatch):
    cfg, _ = image._declared_for("many", "build:image")
    assert image.reference(cfg, "ignored") == "demo-many:local"
    monkeypatch.setattr(image, "prepare_builder", lambda platforms: (True, []))
    assert image.build(name="many", platform="linux/amd64") == 0
    assert ["docker", "tag", "demo-many:local-linux-amd64", "demo-many:local"] in calls


def test_a_published_image_of_several_platforms_gets_the_local_name_too(calls, monkeypatch, tmp_path):
    manifest = _MANIFEST.replace("  both: { kind: image,", "  both: { kind: image, platforms: [linux/amd64],")
    (tmp_path / "demo.yaml").write_text(manifest, encoding="utf-8")
    monkeypatch.setattr(image, "prepare_builder", lambda platforms: (True, []))
    assert image.build(name="both", tag="1.0") == 0
    assert ["docker", "tag", "ghcr.io/owner/demo-frr:1.0-linux-amd64", "demo-frr:local"] in calls
