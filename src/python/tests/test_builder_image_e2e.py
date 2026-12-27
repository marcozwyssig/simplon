"""A builder of an older kernel is made again with the pinned BuildKit, against a real docker (si#1399).

A builder of its own name, so the one the products of this machine share is not touched.
"""
from __future__ import annotations

import subprocess
import uuid
from pathlib import Path

import pytest

from simplon.adapters import pins
from simplon.tasks import image

pytestmark = pytest.mark.skipif(subprocess.run(["docker", "buildx", "version"], capture_output=True).returncode != 0,
                                reason="no buildx here")


def _docker(*argv: str) -> "subprocess.CompletedProcess[str]":
    return subprocess.run(["docker", *argv], capture_output=True, text=True, timeout=300)


@pytest.fixture
def old(monkeypatch, tmp_path):
    """A builder as the kernel made it before the pin, with one build in its cache."""
    name = f"si1399-{uuid.uuid4().hex[:8]}"
    monkeypatch.setattr(image, "BUILDER", name)
    (tmp_path / "Dockerfile").write_text(f"FROM {pins.IMAGES['busybox']}\nRUN echo {name}\n", encoding="utf-8")
    made = _docker("buildx", "create", "--name", name, "--driver", "docker-container", "--driver-opt", "network=host",
                   "--bootstrap")
    assert made.returncode == 0, made.stderr
    try:
        assert _build(name, tmp_path).returncode == 0
        yield name, tmp_path
    finally:
        _docker("buildx", "rm", name)


def _build(name: str, where: Path) -> "subprocess.CompletedProcess[str]":
    return _docker("buildx", "build", "--builder", name, "--progress", "plain", str(where))


def _runs(name: str) -> str:
    return _docker("inspect", "--format", "{{.Config.Image}}", f"buildx_buildkit_{name}0").stdout.strip()


def test_it_is_made_again_with_the_pin_and_its_cache(old, capsys):
    # arrange
    name, where = old
    before = _runs(name)

    # act
    ready = image.ensure_builder()

    # assert
    assert ready and before != pins.IMAGES["buildkit"] and _runs(name) == pins.IMAGES["buildkit"]
    assert before in "".join(capsys.readouterr())
    assert "CACHED" in _build(name, where).stderr


def test_while_a_build_runs_it_is_named_and_left(old, capsys):
    # arrange
    name, where = old
    before = _runs(name)
    (where / "Dockerfile").write_text(f"FROM {pins.IMAGES['busybox']}\nRUN echo ready-{name}; sleep 20\n", encoding="utf-8")
    building = subprocess.Popen(["docker", "buildx", "build", "--builder", name, "--progress", "plain", str(where)],
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    assert any(f" ready-{name}" in line and "RUN" not in line for line in building.stdout)

    # act
    ready = image.ensure_builder()

    # assert: and the build of the other one ends well
    building.stdout.read()
    assert ready and _runs(name) == before and "a build is running on it" in "".join(capsys.readouterr())
    assert building.wait(timeout=60) == 0
