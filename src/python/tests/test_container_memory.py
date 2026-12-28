"""The memory a kernel-started container may use on a machine that is itself a container (si#1428).

What docker and the machine say is stubbed; `test_container_memory_e2e` asks the real ones.

AAA throughout.
"""
from __future__ import annotations

import pytest

from simplon.adapters import docker
from simplon.kernel.run import Result

HOST, MACHINE = 98_282_948 * 1024, 12_582_912 * 1024
KERNEL = "7.0.14-36-pve"


@pytest.fixture
def machine(monkeypatch, real_machine_memory):
    """`machine(docker's answer)`: a Linux machine whose kernel sees HOST. Hands back the calls docker got."""
    def build(answer: str, *, rc: int = 0, platform: str = "linux", host: int = HOST) -> list[list[str]]:
        asked: list[list[str]] = []

        def answered(argv, **_):
            asked.append(argv)
            return Result(rc, answer, "")

        monkeypatch.setattr(docker, "run", answered)
        monkeypatch.setattr(docker.sys, "platform", platform)
        monkeypatch.setattr(docker.platform, "release", lambda: KERNEL)
        monkeypatch.setattr(docker.os, "sysconf", {"SC_PHYS_PAGES": host // 4096, "SC_PAGE_SIZE": 4096}.__getitem__, raising=False)
        return asked
    return build


def test_a_container_gets_the_machines_memory_where_docker_would_show_it_the_hosts(machine):
    # arrange
    asked = machine(f"{MACHINE} true {KERNEL}\n")

    # act
    first, second = docker.lifecycle_args("n", "demo"), docker.lifecycle_args("m", "demo")

    # assert: docker is asked once per run
    assert first[first.index("--memory") + 1] == str(MACHINE)
    assert "--memory" in second
    assert len(asked) == 1


@pytest.mark.parametrize("answer, changed", [
    (f"{HOST} true {KERNEL}", {}),
    (f"{MACHINE} true 6.10.14-linuxkit", {}),
    (f"{MACHINE} true {KERNEL}", {"platform": "darwin"}),
    (f"{MACHINE} true {KERNEL}", {"rc": 1}),
    ("0 true " + KERNEL, {}),
    ("", {}),
    ("<no value> true x", {}),
], ids=["ordinary machine", "docker on another kernel", "macOS", "docker does not answer", "docker knows no number", "nothing", "podman"])
def test_nothing_is_set_and_nothing_said_where_the_number_is_not_known_or_not_needed(machine, capsys, answer, changed):
    # arrange
    machine(answer, **changed)

    # act
    line = docker.lifecycle_args("n", "demo")

    # assert
    said = capsys.readouterr()
    assert "--memory" not in line
    assert said.out + said.err == ""


def test_a_docker_that_cannot_limit_is_named_once_and_the_run_goes_on(machine, capsys):
    # arrange
    machine(f"{MACHINE} false {KERNEL}")

    # act
    lines = [docker.lifecycle_args("n", "demo") for _ in range(2)]

    # assert
    said = capsys.readouterr()
    assert not any("--memory" in line for line in lines)
    assert (said.out + said.err).count("cannot limit") == 1


def _events(monkeypatch, limit: int, answer: str) -> list[list[str]]:
    asked: list[list[str]] = []

    def answered(argv, **_):
        asked.append(argv)
        return Result(0, answer, "")

    monkeypatch.setattr(docker, "machine_memory", lambda: limit)
    monkeypatch.setattr(docker, "run", answered)
    return asked


def test_a_container_that_ran_out_of_memory_is_named_with_its_limit(monkeypatch, capsys):
    # arrange: docker's record of it outlives the container, which `--rm` removed
    asked = _events(monkeypatch, 4096 * 1024 * 1024, "oom\noom\n")

    # act
    with docker.stopped_on_interrupt("simplon-demo-1"):
        pass

    # assert
    said = capsys.readouterr()
    text = said.out + said.err
    assert "simplon-demo-1" in text and "4096 MiB" in text and "-Xmx" in text
    assert "container=simplon-demo-1" in asked[0] and "event=oom" in asked[0]


@pytest.mark.parametrize("limit, answer, asks", [(4096, "", 1), (0, "oom\n", 0)], ids=["killed by somebody else", "no limit set"])
def test_no_reason_is_given_where_docker_recorded_none(monkeypatch, capsys, limit, answer, asks):
    # arrange
    asked = _events(monkeypatch, limit, answer)

    # act
    with docker.stopped_on_interrupt("simplon-demo-1"):
        pass

    # assert
    said = capsys.readouterr()
    assert said.out + said.err == "" and len(asked) == asks
