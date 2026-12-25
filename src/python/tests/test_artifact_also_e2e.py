"""si#1163, end to end against a real registry: `release:artifact` with `also:` moves a tag, and the website's
`include:` at that tag fetches what was published last.

What a stub cannot say: whether `oras tag` takes a digest of an artifact that is no image, whether the read-back answers
for its manifest, and whether what `latest` then serves is the zip the include unpacks. The registry is a `registry:2`
on a free loopback port, reached as `localhost:<port>` (plain HTTP without being told, as test_image_archive_push_e2e.py
has it).

NOT COVERED, said where the next reader looks: ghcr.io itself, its login, and an include fetched with a workflow run's
own GITHUB_TOKEN.

AAA; the name states the behaviour under test.
"""
from __future__ import annotations

import json
import socket
import time
import urllib.request
import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest
import typer
from typer.testing import CliRunner

from conftest import docker_is_usable
from simplon import cli
from simplon.kernel.product import StepFactoryContext
from simplon.kernel.run import run
from simplon.manifest import context
from simplon.manifest.context import ProductContext
from simplon.tasks import artifact, release, site

pytestmark = pytest.mark.skipif(not docker_is_usable(), reason="no docker daemon here to run a registry in")

#: The registry, pinned by its index digest (read 2026-10-28, test_imagefile_e2e.py).
REGISTRY_IMAGE = "registry:2@sha256:a3d8aaa63ed8681a604f1dea0aa03f100d5895b6a58ace528858a7b332415373"

_MANIFEST = """
product: demo
artifacts:
  updatesite: {{ kind: directory, registry: "{registry}/team", repository: demo-updatesite, path: build/p2,
                 media_type: application/vnd.demo.updatesite.v1+zip, tag: latest }}
  checked: {{ kind: test-result, path: build/test/u.json }}
tasks:
  probe: {{ impl: "simplon.test_impls:nullary", help: probe, unattended: true,
           input: {{ dir: {{ accepts: directory }} }}, output: {{ res: {{ accepts: test-result }} }} }}
ci:
  test:
    commands:
      p2: {{ task: probe, consumes: {{ dir: updatesite }}, produces: {{ res: checked }} }}
  release:
    commands:
      updatesite: {{ task: "release:artifact", with: {{ also: [latest] }},
                    consumes: {{ directory: updatesite, evidence: [checked] }} }}
website: {{ image: "hugomods/hugo:exts-0.148.2", include: {{ p2: updatesite }} }}
"""


@pytest.fixture
def registry() -> Iterator[str]:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    container = f"si1163-registry-{uuid.uuid4().hex[:8]}"
    started = run(["docker", "run", "-d", "--rm", "--name", container, "-p", f"127.0.0.1:{port}:5000", REGISTRY_IMAGE])
    assert started.ok, f"registry:2 did not start: {started.err}"
    try:
        deadline = time.monotonic() + 30
        while True:
            try:
                with urllib.request.urlopen(f"http://localhost:{port}/v2/", timeout=2):
                    break
            except OSError:
                assert time.monotonic() < deadline, "registry:2 never answered /v2/"
                time.sleep(0.3)
        yield f"localhost:{port}"
    finally:
        run(["docker", "rm", "-f", container])


@pytest.fixture
def product(registry, tmp_path, monkeypatch) -> ProductContext:
    (tmp_path / "demo.yaml").write_text(_MANIFEST.format(registry=registry), encoding="utf-8")
    ctx = ProductContext("demo", tmp_path, tmp_path / "demo.yaml")
    monkeypatch.setattr(context, "_current", ctx)
    return ctx


def _publish(ctx: ProductContext, tag: str) -> int:
    site_dir = ctx.root / "build" / "p2"
    site_dir.mkdir(parents=True, exist_ok=True)
    (site_dir / "content.xml").write_text(tag, encoding="utf-8")
    return artifact.publish(name="updatesite", tag=tag, also=["latest"])


def _included(ctx: ProductContext, into: Path) -> str:
    """What `docs:site` puts under p2/, by its own reader and its own fetch."""
    (include,) = site.includes(ctx.manifest_data())
    assert site._include(include, into)
    return (into / "p2" / "content.xml").read_text(encoding="utf-8")


def test_the_include_follows_the_newest_publish_and_not_an_older_lines_patch(registry, product, tmp_path, monkeypatch):
    # act / assert: a release moves `latest`, and the next one moves it again
    monkeypatch.setenv(release.NEWEST_ENV, "true")
    monkeypatch.setattr(release.gitops, "remote_tags", lambda: ["v1.0.0"])
    assert _publish(product, "v1.0.0") == 0
    assert _included(product, tmp_path / "first") == "v1.0.0"
    assert _publish(product, "v1.1.0") == 0
    assert _included(product, tmp_path / "second") == "v1.1.0"

    # si#1322: v1.0.0's job re-run after v1.1.0 is out is handed the first attempt's `true`, and moves nothing back
    monkeypatch.setattr(release.gitops, "remote_tags", lambda: ["v1.0.0", "v1.1.0"])
    assert _publish(product, "v1.0.0") == 0
    assert _included(product, tmp_path / "again") == "v1.1.0"

    # a patch of the older line is published and leaves it
    monkeypatch.setenv(release.NEWEST_ENV, "false")
    assert _publish(product, "v1.0.1") == 0
    assert _included(product, tmp_path / "third") == "v1.1.0"

    # a tag that is no release version is on no line, so it always moves it
    assert _publish(product, "0.4.149") == 0
    assert _included(product, tmp_path / "fourth") == "0.4.149"

    with urllib.request.urlopen(f"http://{registry}/v2/team/demo-updatesite/tags/list", timeout=5) as answer:
        assert sorted(json.load(answer)["tags"]) == ["0.4.149", "latest", "v1.0.0", "v1.0.1", "v1.1.0"]


def _by_hand(ctx: ProductContext, *argv: str):
    """One command through the CLI the launcher assembles."""
    app = typer.Typer(add_completion=False, no_args_is_help=True)
    cli.assemble(app, ctx.manifest(), product=ctx.name,
                 step_context=StepFactoryContext(ctx.name, lambda name, **kw: None))
    return CliRunner().invoke(app, list(argv))


def test_the_include_is_red_until_the_tag_exists_and_one_publish_by_hand_creates_it(product, tmp_path, monkeypatch):
    """The bootstrap how/manifest.md describes: the site includes `latest` before anything published it, and
    `--tag bootstrap`, which is no release version, sets it with no release and no question to origin."""
    # arrange
    monkeypatch.delenv(release.NEWEST_ENV, raising=False)
    monkeypatch.setattr(release.gitops, "remote_tags", lambda: pytest.fail("origin is asked about no release version"))
    (product.root / "build" / "p2").mkdir(parents=True)
    (product.root / "build" / "p2" / "content.xml").write_text("by hand", encoding="utf-8")
    # what the product's own test would have written: a release by hand needs its evidence as every release does
    (product.root / "build" / "test").mkdir()
    (product.root / "build" / "test" / "u.json").write_text(json.dumps(
        {"verdict": 0, "runs": [{"reference": "build/p2", "id": "x"}]}), encoding="utf-8")
    (include,) = site.includes(product.manifest_data())

    # act / assert
    assert not site._include(include, tmp_path / "before")
    refused = _by_hand(product, "release", "updatesite", "--tag", "latest")
    assert refused.exit_code == 1 and "the tag this release publishes under anyway" in refused.output
    done = _by_hand(product, "release", "updatesite", "--tag", "bootstrap")
    assert done.exit_code == 0, done.output
    assert _included(product, tmp_path / "after") == "by hand"
