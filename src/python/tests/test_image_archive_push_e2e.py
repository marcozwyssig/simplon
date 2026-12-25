"""si#1094, end to end: an image crosses to its promotion job as its OCI archive, and `release:image` pushes it.

The release's `artifacts` job runs `build image` (both platforms, writing the archive) and `test image`; the
promotion job is another machine, which has the checkout, the two hand-offs and nothing else - no image in its
daemon. Every command here goes through the CLI the launcher assembles (`cli.assemble`), so the evidence guard
and the produced-result check wrap the bodies as on a runner; the hand-off is the `tar` lines `workflowgen.render`
writes for a workflow with the build and the push in two jobs (si#344 C.4), taken from the rendered file and run
for real with `${{ runner.temp }}` pointed at a directory; the registry is a `registry:2` on a free loopback port, reached as
`localhost:<port>` (plain HTTP without being told, measured in test_imagefile_e2e.py).

firn's builder (si#893) is the shape: an image of two platforms, linux/arm64 under QEMU, as ghr-8 has it.

What this does not cover, said where the next reader looks: GHCR's login (`githubpackages.login`) - the registry
here takes a stored credential, the path `_credentialed` takes for every registry that is not GitHub Packages -
and GitHub's upload-artifact/download-artifact between the two tars, which only a workflow run exercises.

AAA; the name states the behaviour under test.
"""
from __future__ import annotations

import base64
import json
import os
import shutil
import socket
import subprocess
import time
import urllib.request
import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest
import typer
import yaml
from typer.testing import CliRunner

from conftest import docker_is_usable
from simplon import cli
from simplon.kernel.run import run
from simplon.manifest import artifactsection, catalogue as catalogue_mod, context, load as manifest_mod
from simplon.manifest.context import ProductContext
from simplon.tasks import image, workflowgen

pytestmark = pytest.mark.skipif(not docker_is_usable(), reason="no docker daemon here to build an image in")

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "imagefile"

#: The registry, pinned by its index digest (read 2026-10-28, test_imagefile_e2e.py).
REGISTRY_IMAGE = "registry:2@sha256:a3d8aaa63ed8681a604f1dea0aa03f100d5895b6a58ace528858a7b332415373"

VERSION = "v0.0.1-si1094"
PLATFORMS = ("linux/amd64", "linux/arm64")
RUN = uuid.uuid4().hex[:8]

_MANIFEST = """
product: {product}
artifacts:
  hello-image:
    kind: image
    registry: {registry}
    repository: hello
    dockerfile: Dockerfile
    context: .
    build_args: {{ VERSION: {version} }}
    platforms: [linux/amd64, linux/arm64]
  hello-oci: {{ kind: directory, path: build/oci/hello }}
  hello-checked: {{ kind: test-result, path: build/test/hello.json }}
ci:
  build:
    commands:
      image:
        task: "build:image"
        produces: {{ image: hello-image, archive: hello-oci }}
        ci: {{ params: {{ platform: linux/amd64 }} }}
  test:
    commands:
      image:
        task: "test:image"
        consumes: {{ image: hello-image }}
        produces: {{ test-result: hello-checked }}
        with: {{ argv: "/hello --version", expect: "hello {{tag}}", timeout: 120 }}
  release:
    commands:
      push-image:
        task: "release:image"
        consumes: {{ image: hello-image, archive: hello-oci, evidence: [hello-checked] }}
"""


def _free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def _checkout(root: Path, name: str, registry: str) -> ProductContext:
    """What a job's checkout holds: the fixture's sources and the manifest, nothing built."""
    shutil.copytree(FIXTURE, root, dirs_exist_ok=True)
    path = root / f"{name}.yaml"
    path.write_text(_MANIFEST.format(product=name, registry=registry, version=VERSION), encoding="utf-8")
    return ProductContext(name, root, path)


def _invoke(ctx: ProductContext, *argv: str) -> None:
    """One command through the CLI the launcher assembles, with `ctx` as the product."""
    from simplon.kernel.product import StepFactoryContext
    previous = context._current
    context._current = ctx
    try:
        app = typer.Typer(add_completion=False, no_args_is_help=True)
        cli.assemble(app, ctx.manifest(), product=ctx.name, step_context=StepFactoryContext(ctx.name, lambda n, **k: None))
        result = CliRunner().invoke(app, list(argv))
    finally:
        context._current = previous
    assert result.exit_code == 0, f"{' '.join(argv)} exited {result.exit_code}:\n{result.output}"


#: Two jobs on two machines: what the release's `artifacts` job and the `push-image` promotion job run.
_SPLIT = """
workflows:
  ci:
    exception: "a test fixture"
    on: [push]
    jobs:
      artifacts:
        runs-on: ubuntu-latest
        steps:
          - command: build image
          - command: test image
      push-image:
        runs-on: ubuntu-latest
        steps:
          - command: release push-image
"""


def _handoff_steps(ctx: ProductContext) -> dict[str, list[dict]]:
    """The hand-off's own steps per job, as `workflowgen.render` writes them for `_SPLIT` over `ctx`'s manifest: the
    line that packs an artifact, and the step that takes one into the checkout (si#1311)."""
    data = yaml.safe_load(ctx.manifest_path.read_text(encoding="utf-8") + _SPLIT)
    loaded = manifest_mod.load(yaml.safe_dump(data), catalogue=catalogue_mod.load(), manifest_path=ctx.manifest_path.name)
    workflow = next(w for w in workflowgen.parse(data) if w.key == "ci")
    text = workflowgen.render(workflow, manifest=loaded, product=ctx.name, source=ctx.manifest_path.name,
                              artifacts=artifactsection.declared(data))
    return {job: [step for step in body["steps"]
                  if str(step.get("run", "")).startswith("tar ") or "HANDOFF_ARCHIVE" in (step.get("env") or {})]
            for job, body in yaml.safe_load(text)["jobs"].items()}


def _run_steps(steps: list[dict], cwd: Path, temp: Path) -> None:
    """Run them as the runner does. Between the jobs stands GitHub's upload and download, played here: the archive
    moves into the directory the download would have put it in."""
    for step in steps:
        env = step.get("env") or {}
        if "HANDOFF_ARCHIVE" in env:
            received = temp / env["HANDOFF_FROM"]
            received.mkdir()
            (temp / env["HANDOFF_ARCHIVE"]).rename(received / env["HANDOFF_ARCHIVE"])
        subprocess.run(["bash", "-ec", step["run"].replace("${{ runner.temp }}", str(temp))], cwd=cwd, check=True,
                       env={**os.environ, "RUNNER_TEMP": str(temp), **env})


@pytest.fixture
def registry() -> Iterator[str]:
    port = _free_port()
    container = f"si1094-registry-{RUN}"
    started = run(["docker", "run", "-d", "--rm", "--name", container, "-p", f"127.0.0.1:{port}:5000",
                   REGISTRY_IMAGE])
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


def test_an_image_built_in_one_job_is_pushed_from_its_archive_in_another(registry, tmp_path, monkeypatch):
    # arrange: the artifacts job builds both platforms with the archive and tests them
    name = f"si1094-{RUN}"
    namespace = f"{registry}/si1094e2e-{RUN}"
    ref = f"{namespace}/hello:{VERSION}"
    built = _checkout(tmp_path / "artifacts", name, namespace)
    path = os.environ.get("PATH", "")
    try:
        _invoke(built, "build", "image", "--tag", VERSION)
        _invoke(built, "test", "image", "--tag", VERSION)
        recorded = json.loads((built.root / "build/oci/hello/hello-image.digests.json").read_text(encoding="utf-8"))

        # arrange: the promotion job - a fresh checkout, the two hand-offs, and no image left in any daemon
        promoted = _checkout(tmp_path / "push-image", name, namespace)
        steps = _handoff_steps(built)
        assert len(steps["artifacts"]) == 2 and len(steps["push-image"]) == 2, steps
        _run_steps(steps["artifacts"], built.root, tmp_path)
        _run_steps(steps["push-image"], promoted.root, tmp_path)
        for platform in PLATFORMS:
            run(["docker", "image", "rm", "-f", image.platform_reference(ref, platform)])
        run(["docker", "image", "rm", "-f", ref])
        assert not run(["docker", "image", "inspect", image.platform_reference(ref, "linux/amd64")]).ok
        # The credential `_credentialed` asks for on a registry that is not GitHub Packages, in a config of its own
        # so the operator's is not touched; registry:2 here takes any.
        config = tmp_path / "docker-config"
        config.mkdir()
        (config / "config.json").write_text(json.dumps(
            {"auths": {registry: {"auth": base64.b64encode(b"si1094:si1094").decode()}}}), encoding="utf-8")
        monkeypatch.setenv("DOCKER_CONFIG", str(config))

        # act
        _invoke(promoted, "release", "push-image", "--tag", VERSION)

        # assert: the registry serves, under the tag, the index the build recorded - read here, not by the kernel
        request = urllib.request.Request(
            f"http://{registry}/v2/si1094e2e-{RUN}/hello/manifests/{VERSION}",
            headers={"Accept": "application/vnd.oci.image.index.v1+json"})
        with urllib.request.urlopen(request, timeout=10) as answer:
            served, index = answer.headers["Docker-Content-Digest"], json.load(answer)
        assert served == recorded["index"]
        assert {f"{m['platform']['os']}/{m['platform']['architecture']}" for m in index["manifests"]
                if m.get("platform", {}).get("os") != "unknown"} == set(PLATFORMS)
    finally:
        os.environ["PATH"] = path
        for platform in PLATFORMS:
            run(["docker", "image", "rm", "-f", image.platform_reference(ref, platform)])
        run(["docker", "image", "rm", "-f", ref])
