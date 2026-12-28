"""A real container under the kernel's memory limit, and one that takes more than it may (si#1428).

THE LIMIT IS SET LOW HERE through `docker.machine_memory`, so that this test never needs the memory it is about. What the function answers
on this machine is asserted against docker in a test of its own.

Skipped without docker.

AAA throughout.
"""
from __future__ import annotations

import subprocess

import pytest

from conftest import docker_is_usable
from simplon.adapters import docker

pytestmark = pytest.mark.skipif(not docker_is_usable(), reason="no docker daemon here to run a container on")

IMAGE = "python:3.12-slim"
MIB = 1024 * 1024
EAT = "x = b'1' * (200 * 1024 * 1024)"


def _run(*argv: str):
    name, flags = docker.lifecycle("si1428")
    return docker.run_container(["docker", "run", "--rm", *flags, IMAGE, *argv], name, capture=True), name


def test_a_container_sees_no_more_than_dockers_own_machine_has():
    # arrange
    has = int(subprocess.run(["docker", "info", "--format", "{{.MemTotal}}"], check=True, capture_output=True, text=True).stdout)

    # act
    done, _ = _run("sh", "-c", "cat /sys/fs/cgroup/memory.max; getconf _PHYS_PAGES; getconf PAGESIZE")

    # assert: the limit where there is one, and the memory the container sees where there is none
    limit, pages, size = done.out.split()
    assert (int(pages) * int(size) if limit == "max" else int(limit)) <= has


@pytest.mark.parametrize("argv, rc", [(("python", "-c", EAT), 137), (("sh", "-c", f'python -c "{EAT}"; exit 3'), 3)],
                         ids=["the tool itself", "a child of the tool"])
def test_a_container_that_takes_more_is_ended_and_the_reason_said(monkeypatch, capfd, argv, rc):
    # arrange
    monkeypatch.setattr(docker, "machine_memory", lambda: 48 * MIB)

    # act
    done, name = _run(*argv)

    # assert
    said = capfd.readouterr()
    assert done.rc == rc
    assert name in said.out + said.err and "48 MiB" in said.out + said.err


def test_a_container_killed_by_somebody_else_gets_no_such_reason(monkeypatch, capfd):
    # arrange
    monkeypatch.setattr(docker, "machine_memory", lambda: 48 * MIB)

    # act: PID 1's child gets the signal, and the container ends with the same 137
    done, _ = _run("sh", "-c", "sleep 60 & kill -9 $!; wait $!")

    # assert
    said = capfd.readouterr()
    assert done.rc == 137
    assert "48 MiB" not in said.out + said.err
