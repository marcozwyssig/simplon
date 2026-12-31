"""A version's tag stays on the image it was first pushed with (si#1460), against a real docker, a real buildx and a registry:2
on loopback: one image, one for two platforms out of the builder, and one for two platforms from its archive.

What this does not cover: GHCR, and what it answers for a package that does not exist yet. AAA; the name states the behaviour."""
from __future__ import annotations

import base64
import json
import subprocess
import urllib.request
import uuid

import pytest

from conftest import docker_is_usable
from simplon.manifest.context import ProductContext
from test_image_archive_push_e2e import _invoke, registry  # noqa: F401  (a fixture)

pytestmark = pytest.mark.skipif(not docker_is_usable(), reason="no docker daemon here to build an image in")

RUN = uuid.uuid4().hex[:8]
_TWO = "platforms: [linux/amd64, linux/arm64]"

_MANIFEST = """
product: demo
words: 2
artifacts:
  hello:
    kind: image
    registry: {registry}
    repository: si1460-{run}
    dockerfile: Dockerfile
    context: .
    {platforms}
  hello-oci: {{ kind: directory, path: build/oci/hello }}
  hello-checked: {{ kind: test-result, path: build/test/hello.json }}
ci:
  build:
    tasks:
      image: {{ command: "build:image", produces: {{ image: hello{built} }} }}
  test:
    tasks:
      image:
        command: "test:image"
        level: system
        consumes: {{ image: hello }}
        produces: {{ test-result: hello-checked }}
        with: {{ argv: "cat /hello", expect: "hello", timeout: 120 }}
  release:
    tasks:
      image:
        command: "release:image"
        consumes: {{ image: hello{pushed}, evidence: [hello-checked] }}
        with: {{ also: [latest] }}
"""


@pytest.fixture(params=[("", ""), (_TWO, ""), (_TWO, ", archive: hello-oci")], ids=["one", "several", "archive"])
def product(request, registry, tmp_path, monkeypatch):  # noqa: F811
    platforms, archive = request.param
    (tmp_path / "Dockerfile").write_text("FROM busybox:1.36\nCOPY hello /hello\n", encoding="utf-8")
    path = tmp_path / "demo.yaml"
    path.write_text(_MANIFEST.format(registry=registry, run=RUN, platforms=platforms, built=archive, pushed=archive), encoding="utf-8")
    config = tmp_path / "docker-config"
    config.mkdir()
    (config / "config.json").write_text(json.dumps({"auths": {registry: {"auth": base64.b64encode(b"u:p").decode()}}}), encoding="utf-8")
    monkeypatch.setenv("DOCKER_CONFIG", str(config))
    monkeypatch.setattr("simplon.tasks.release.newest", lambda tag, **_: True)      # it asks origin, and there is none here
    yield ProductContext("demo", tmp_path, path)
    listed = subprocess.run(["docker", "image", "ls", "--format", "{{.Repository}}:{{.Tag}}"], capture_output=True, text=True).stdout
    subprocess.run(["docker", "image", "rm", "-f", *(ref for ref in listed.splitlines() if f"si1460-{RUN}" in ref)], capture_output=True)


def _build(product: ProductContext, tag: str, text: str) -> None:
    (product.root / "hello").write_text(f"hello {text}\n", encoding="utf-8")
    _invoke(product, "build", "image", "--tag", tag)
    _invoke(product, "test", "image", "--tag", tag)


def _served(registry: str, tag: str) -> str:  # noqa: F811
    asked = urllib.request.Request(f"http://{registry}/v2/si1460-{RUN}/manifests/{tag}", headers={"Accept": ", ".join(
        f"application/vnd.{kind}+json" for kind in ("oci.image.index.v1", "oci.image.manifest.v1", "docker.distribution.manifest.v2",
                                                    "docker.distribution.manifest.list.v2"))})
    with urllib.request.urlopen(asked, timeout=10) as answer:
        return answer.headers["Docker-Content-Digest"]


def test_the_tag_of_a_version_stays_and_latest_moves(product, registry):  # noqa: F811
    # act: the first release, the same one again, and a second build of the same version
    _build(product, "v1.0.0", "one")
    _invoke(product, "release", "image", "--tag", "v1.0.0", "--dry-run")
    _invoke(product, "release", "image", "--tag", "v1.0.0")
    first = _served(registry, "v1.0.0")
    _invoke(product, "release", "image", "--tag", "v1.0.0")
    again = _served(registry, "v1.0.0")
    _build(product, "v1.0.0", "two")
    refusals = []
    for more in (["--dry-run"], []):
        with pytest.raises(AssertionError) as refused:
            _invoke(product, "release", "image", "--tag", "v1.0.0", *more)
        refusals.append(str(refused.value))

    # assert
    assert again == first == _served(registry, "v1.0.0") == _served(registry, "latest")
    for said in refusals:
        assert first in said and "is another image" in said and "next version" in said

    # act: the next version
    _build(product, "v1.0.1", "two")
    _invoke(product, "release", "image", "--tag", "v1.0.1")

    # assert
    assert _served(registry, "v1.0.0") == first != _served(registry, "v1.0.1") == _served(registry, "latest")
