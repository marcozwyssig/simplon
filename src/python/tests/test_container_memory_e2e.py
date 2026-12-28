"""A real container under the kernel's memory limit, and one that takes more than it may (si#1428).

THE LIMIT IS SET LOW HERE through `docker._memory`, the answer kept, so that this test never needs the memory it is about. What the function answers
on this machine is asserted against docker in a test of its own.

Skipped without docker.

AAA throughout.
"""
from __future__ import annotations

import subprocess
import threading
import time

import pytest

from conftest import docker_is_usable
from simplon.adapters import docker

pytestmark = pytest.mark.skipif(not docker_is_usable(), reason="no docker daemon here to run a container on")

IMAGE = "python:3.12-slim"
MIB = 1024 * 1024
EAT = "x = b'1' * (200 * 1024 * 1024)"


def _run(*argv: str, more: tuple[str, ...] = ()):
    name, flags = docker.lifecycle("si1428")
    return docker.run_container(["docker", "run", "--rm", *flags, *more, IMAGE, *argv], name, capture=True), name


def test_a_container_sees_no_more_than_dockers_own_machine_has():
    # arrange
    has = int(subprocess.run(["docker", "info", "--format", "{{.MemTotal}}"], check=True, capture_output=True, text=True).stdout)

    # act
    done, _ = _run("sh", "-c", "cat /sys/fs/cgroup/memory.max; getconf _PHYS_PAGES; getconf PAGESIZE")

    # assert: the limit where there is one, and the memory the container sees where there is none
    limit, pages, size = done.out.split()
    assert (int(pages) * int(size) if limit == "max" else int(limit)) <= has


@pytest.mark.parametrize("argv, rc, reason", [
    (("python", "-c", EAT), 137, "memory"), (("sh", "-c", f'python -c "{EAT}"; sleep 1; exit 3'), 3, "because memory ran out")],
                         ids=["the tool itself", "a child of the tool"])
def test_a_container_that_takes_more_is_ended_and_the_reason_said(monkeypatch, capfd, argv, rc, reason):
    """Docker loses its record in some runs whose container ends with the victim (7 of 40 measured), and then the sentence says "may". A
    container that lives on for a second had it in 40 of 40."""
    # arrange
    monkeypatch.setattr(docker, "_memory", 48 * MIB)

    # act: without swap, which the kernel leaves alone and which would hold the rest
    done, name = _run(*argv, more=("--memory-swap", "48m"))

    # assert
    said = capfd.readouterr()
    assert done.rc == rc
    assert name in said.err and "48 MiB" in said.err and reason in said.err.lower()


def test_a_container_killed_by_somebody_else_is_not_said_to_have_run_out(monkeypatch, capfd):
    # arrange
    monkeypatch.setattr(docker, "_memory", 48 * MIB)

    # act: PID 1's child gets the signal, and the container ends with the same 137
    done, _ = _run("sh", "-c", "sleep 60 & kill -9 $!; wait $!")

    # assert
    said = capfd.readouterr()
    assert done.rc == 137
    assert "docker gives no reason" in said.err and "because memory ran out" not in said.err


def test_a_container_docker_was_told_to_kill_is_not_spoken_of(monkeypatch, capfd):
    # arrange
    monkeypatch.setattr(docker, "_memory", 48 * MIB)
    name, flags = docker.lifecycle("si1428")

    def kill():
        for _ in range(50):
            time.sleep(0.2)
            if subprocess.run(["docker", "kill", name], capture_output=True).returncode == 0:
                return

    killer = threading.Thread(target=kill)

    # act
    killer.start()
    done = docker.run_container(["docker", "run", "--rm", *flags, IMAGE, "sleep", "30"], name, capture=True)
    killer.join()

    # assert
    said = capfd.readouterr()
    assert done.rc == 137 and "memory" not in said.err.lower()
