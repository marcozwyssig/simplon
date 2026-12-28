"""The memory a kernel-started container may use on a machine that is itself a container (si#1428).

What docker and the machine say is stubbed; `test_container_memory_e2e` asks the real ones.

AAA throughout.
"""
from __future__ import annotations

import threading
import time

import pytest

from simplon.adapters import docker
from simplon.kernel.run import Result

HOST, MACHINE = 98_282_948 * 1024, 12_582_912 * 1024
KERNEL = "7.0.14-36-pve"


@pytest.fixture
def machine(monkeypatch):
    """`machine(docker's answer)`: a Linux machine whose kernel sees HOST. Hands back the calls docker got."""
    monkeypatch.setattr(docker, "_memory", None)

    def build(answer: str, *, rc: int = 0, platform: str = "linux", host: int = HOST, timed_out: bool = False) -> list[list[str]]:
        asked: list[list[str]] = []

        def answered(argv, *, timeout):
            assert argv[:2] == ["docker", "info"] and 0 < timeout <= 5
            asked.append(argv)
            time.sleep(0.02)                    # room for a second thread to ask as well
            return Result(rc, answer, "", timed_out=timed_out)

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
    at = first.index("--memory")
    assert first[at:at + 4] == ["--memory", str(MACHINE), "--memory-swap", "-1"]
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


def test_a_question_that_failed_is_asked_again_for_the_next_container(machine):
    # arrange
    machine("", rc=1)
    unlimited = docker.lifecycle_args("n", "demo")
    asked = machine(f"{MACHINE} true {KERNEL}")

    # act
    limited = docker.lifecycle_args("m", "demo")

    # assert
    assert "--memory" not in unlimited and "--memory" in limited
    assert len(asked) == 1


def test_a_docker_that_answers_too_late_is_said_once_on_stderr_and_asked_again_after_a_minute(machine, monkeypatch, capsys):
    # arrange
    asked = machine("", rc=-9, timed_out=True)
    clock = [1000.0]
    monkeypatch.setattr(docker.time, "monotonic", lambda: clock[0])

    # act
    lines, counts = [], []
    for now in (1000.0, 1059.0, 1061.0):
        clock[0] = now
        lines.append(docker.lifecycle_args("n", "demo"))
        counts.append(len(asked))

    # assert
    said = capsys.readouterr()
    assert not any("--memory" in line for line in lines) and counts == [1, 1, 2]
    assert said.err.count("without a memory limit") == 1 and said.out == ""


def test_steps_side_by_side_ask_once_and_say_it_once(machine, capsys):
    # arrange
    asked = machine(f"{MACHINE} false {KERNEL}")
    steps = [threading.Thread(target=docker.lifecycle_args, args=("n", "demo")) for _ in range(4)]

    # act
    for step in steps:
        step.start()
    for step in steps:
        step.join()

    # assert
    assert len(asked) == 1
    assert capsys.readouterr().err.count("cannot limit") == 1


def test_a_docker_that_cannot_limit_is_named_once_and_the_run_goes_on(machine, capsys):
    # arrange
    machine(f"{MACHINE} false {KERNEL}")

    # act
    lines = [docker.lifecycle_args("n", "demo") for _ in range(2)]

    # assert
    said = capsys.readouterr()
    assert not any("--memory" in line for line in lines)
    assert said.err.count("cannot limit") == 1 and said.out == ""


def _events(monkeypatch, limit: int, answer: str, rc: int = 0) -> list[list[str]]:
    asked: list[list[str]] = []

    def answered(argv, *, timeout):
        assert argv[:2] == ["docker", "events"] and 0 < timeout <= 30
        asked.append(argv)
        return Result(rc, answer, "")

    monkeypatch.setattr(docker, "_memory", limit)
    monkeypatch.setattr(docker, "run", answered)
    return asked


def test_a_container_that_ran_out_of_memory_is_named_with_its_limit(monkeypatch, capsys):
    # arrange: docker's record of it outlives the container, which `--rm` removed
    asked = _events(monkeypatch, 4096 * 1024 * 1024, "oom \noom \nkill \ndie 137\n")
    before = time.time()

    # act
    with docker.stopped_on_interrupt("simplon-demo-1"):
        pass

    # assert
    # said on stderr: stdout is the command's own, `manifest show`'s YAML for one
    said = capsys.readouterr()
    assert "simplon-demo-1 because memory ran out" in said.err and "4096 MiB" in said.err and "-Xmx" in said.err
    assert said.out == ""
    line = asked[0]
    assert "container=simplon-demo-1" in line and "event=oom" in line and "event=die" in line and "event=kill" in line
    # without an end `docker events` waits for more
    assert before <= float(line[line.index("--since") + 1]) + 0.001
    assert float(line[line.index("--since") + 1]) <= float(line[line.index("--until") + 1]) <= time.time() + 0.001


def test_a_kill_docker_gives_no_reason_for_is_named_as_that(monkeypatch, capsys):
    # arrange: docker misses the event in some runs whose first process was the victim, and 137 is every SIGKILL
    _events(monkeypatch, 4096 * 1024 * 1024, "die 137\n")

    # act
    with docker.stopped_on_interrupt("simplon-demo-1"):
        pass

    # assert
    said = capsys.readouterr()
    assert "simplon-demo-1 ended with 137, usually a SIGKILL" in said.err and "may have run out" in said.err and "4096 MiB" in said.err
    assert "because memory ran out" not in said.err and said.out == ""


@pytest.mark.parametrize("limit, answer, rc, asks", [(4096, "die 1\n", 0, 1), (4096, "die 0\n", 0, 1), (4096, "", 0, 1), (4096, "kill \ndie 137\n", 0, 1), (0, "oom \n", 0, 0),
                                                     (4096, "oom \n", 1, 1)],
                         ids=["the tool's own failure", "green", "nothing recorded", "docker was told to kill it", "no limit set", "docker's answer failed"])
def test_no_reason_is_given_where_docker_recorded_none(monkeypatch, capsys, limit, answer, rc, asks):
    # arrange
    asked = _events(monkeypatch, limit, answer, rc)

    # act
    with docker.stopped_on_interrupt("simplon-demo-1"):
        pass

    # assert
    said = capsys.readouterr()
    assert said.out + said.err == "" and len(asked) == asks
