"""`deploy:compose` (si#1019) against a real daemon and a real compose file: a stack comes up healthy, a
container OOMKilled after `up` is named with its log by the teardown, a failed `up` prints the same
diagnosis, and `down -v` leaves no container and no volume of the stack behind.

The memory hog is a busybox shell doubling a string under `mem_limit: 8m`; measured on docker 29.10.1 with
compose v5.8.1 (cgroup v2), its container ends exit 137 every time and `OOMKilled: true` only in 5 of 8 runs,
so the assertions read the line that names both, never the flag alone (it failed 2 of 9 runs when they did).
"""
from __future__ import annotations

import subprocess
import textwrap
import uuid
from pathlib import Path
from types import SimpleNamespace

import pytest

from conftest import docker_is_usable
from simplon.manifest import context
from simplon.tasks import composestack

needs_compose = pytest.mark.skipif(
    not docker_is_usable() or subprocess.run(["docker", "compose", "version"], capture_output=True).returncode != 0,
    reason="no docker daemon with the compose plugin here to bring a stack up in")

IMAGE = "busybox:1.36"
CTX = SimpleNamespace(command_path="democtl deploy testlab")

#: A service that is healthy within a second and holds a named volume, so `down -v` has one to remove.
_WEB = f"""
  web:
    image: {IMAGE}
    command: ["sh", "-c", "echo web started; sleep 3600"]
    volumes: ["data:/data"]
    healthcheck: {{ test: ["CMD", "true"], interval: 1s, timeout: 2s, retries: 3 }}
"""


def _hog(delay: int) -> str:
    """A service that prints a line, waits `delay` seconds and then eats memory past its 8m limit."""
    return f"""
  hog:
    image: {IMAGE}
    mem_limit: 8m
    memswap_limit: 8m
    restart: "no"
    command: ["sh", "-c", "echo hog allocating; sleep {delay}; x=a; while true; do x=$$x$$x; done"]
"""


def _stack(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, services: str) -> str:
    """A product rooted at `tmp_path` whose compose file holds `services`; returns the project name."""
    project = f"si1019-{uuid.uuid4().hex[:8]}"
    (tmp_path / "testlab").mkdir()
    (tmp_path / "testlab" / "compose.yaml").write_text(
        f"name: {project}\nservices:{textwrap.indent(services, '')}\nvolumes:\n  data: {{}}\n")
    (tmp_path / "democtl.yaml").write_text("product: democtl\nwords: 2\n")
    monkeypatch.setattr(context, "_current", context.ProductContext("democtl", tmp_path, tmp_path / "democtl.yaml"))
    monkeypatch.delenv("DELIVERY_ROUTE", raising=False)
    return project


def _left(project: str) -> tuple[list[str], list[str]]:
    """The containers and volumes of `project` still on the daemon."""
    label = f"label=com.docker.compose.project={project}"
    ps = subprocess.run(["docker", "ps", "-aq", "--filter", label], capture_output=True, text=True, check=True)
    vols = subprocess.run(["docker", "volume", "ls", "-q", "--filter", label], capture_output=True, text=True,
                          check=True)
    return ps.stdout.split(), vols.stdout.split()


@pytest.fixture
def cleanup():
    projects: list[str] = []
    yield projects
    for project in projects:
        subprocess.run(["docker", "compose", "-p", project, "down", "-v", "--remove-orphans"], capture_output=True)


@needs_compose
def test_a_healthy_stack_comes_up_and_goes_down_with_its_volume(tmp_path, monkeypatch, capfd, cleanup):
    # arrange
    project = _stack(tmp_path, monkeypatch, _WEB)
    cleanup.append(project)

    # act
    up = composestack.compose(CTX, action="up", file="testlab/compose.yaml", timeout=60)
    containers, volumes = _left(project)
    down = composestack.compose(CTX, action="down", file="testlab/compose.yaml")
    said = capfd.readouterr()
    text = said.out + said.err

    # assert
    assert up == 0 and len(containers) == 1 and len(volumes) == 1, "the stack must be up with its volume"
    assert down == 0
    assert _left(project) == ([], []), "down -v must leave no container and no volume of the stack"
    assert "all 1 running as they should" in text and "running (healthy)" in text
    assert "OOMKilled" not in text, "a healthy stack must not be diagnosed as killed"


@needs_compose
def test_a_container_killed_for_memory_after_up_is_named_with_its_log_by_down(tmp_path, monkeypatch, capfd,
                                                                              cleanup):
    # arrange: the hog is up long enough for `up --wait` to see it running, then eats its limit
    project = _stack(tmp_path, monkeypatch, _WEB + _hog(4))
    cleanup.append(project)
    assert composestack.compose(CTX, action="up", file="testlab/compose.yaml", timeout=60) == 0
    for _ in range(30):
        state = subprocess.run(["docker", "inspect", "--format", "{{.State.Status}}", f"{project}-hog-1"],
                               capture_output=True, text=True).stdout.strip()
        if state == "exited":
            break
        subprocess.run(["sleep", "1"])
    capfd.readouterr()

    # act
    down = composestack.compose(CTX, action="down", file="testlab/compose.yaml")
    said = capfd.readouterr()
    text = said.out + said.err

    # assert
    assert down == 0, "the teardown's verdict is the teardown's: the stack is gone"
    assert f"OOMKilled or killed - {project}-hog-1" in text, text
    assert "1 of 2 not running as they should" in text
    assert "hog allocating" in text, "the killed container's log must be printed"
    assert "web started" not in text, "a healthy container's log is not printed"
    assert _left(project) == ([], [])


@needs_compose
def test_a_failed_up_prints_the_diagnosis_and_is_red(tmp_path, monkeypatch, capfd, cleanup):
    # arrange: the hog dies at once, so `up --wait` fails
    project = _stack(tmp_path, monkeypatch, _WEB + _hog(0))
    cleanup.append(project)

    # act
    up = composestack.compose(CTX, action="up", file="testlab/compose.yaml", timeout=60)
    said = capfd.readouterr()
    text = said.out + said.err

    # assert
    assert up != 0
    assert "`docker compose up` for testlab/compose.yaml failed" in text
    assert f"OOMKilled or killed - {project}-hog-1" in text, text
    assert "hog allocating" in text


@needs_compose
def test_down_of_a_stack_that_is_not_up_says_so_and_is_green(tmp_path, monkeypatch, capfd, cleanup):
    project = _stack(tmp_path, monkeypatch, _WEB)
    cleanup.append(project)

    down = composestack.compose(CTX, action="down", file="testlab/compose.yaml")
    said = capfd.readouterr()

    assert down == 0
    assert "the stack in testlab/compose.yaml has no container" in said.out + said.err
