"""`test suite` runs its tests in several processes (si#1435): how many, which files stay together, and what a dead one means.

The suites below are real pytest runs with this suite's own conftest. AAA; the name states the behaviour under test.
"""
import os
import re
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

import conftest
from conftest import ROOT  # noqa: E402 - the one product-root anchor (si#283)

sys.path.insert(0, str(ROOT / "src" / "python" / "orchestrator"))
from orchestrator import cli, suiteworkers  # noqa: E402 - the product's own modules, only reachable from here


@pytest.fixture
def argv(monkeypatch):
    """What `test suite` starts, with nothing started: the line and the names it adds to the environment."""
    calls = []
    monkeypatch.setattr(cli, "run", lambda argv, **how: calls.append((argv, how["env"])) or SimpleNamespace(rc=0))

    def asked() -> "tuple[list[str], dict[str, str]]":
        cli.test_suite()
        return calls[-1]
    return asked


def _machine(root: Path, *, free_mb: int, cpu: str = "max 100000", memory: "tuple[str, int, int] | None" = None) -> Path:
    """A `/proc` and a `/sys` of a process in the cgroup `/a/b`, its limits set on `/a`."""
    group = root / "sys/fs/cgroup/a"
    (group / "b").mkdir(parents=True)
    (root / "proc/self").mkdir(parents=True)
    (root / "proc/self/cgroup").write_text("0::/a/b\n")
    (root / "proc/meminfo").write_text(f"MemTotal: 99999999 kB\nMemAvailable: {free_mb * 1024} kB\n")
    (group / "cpu.max").write_text(cpu + "\n")
    if memory:
        most, now, files = memory
        (group / "memory.max").write_text(f"{most}\n")
        (group / "memory.current").write_text(f"{now}\n")
        (group / "memory.stat").write_text(f"anon 5\ninactive_file {files}\n")
    return root


def _suite(where: Path, files: "dict[str, str]", *more: str) -> "tuple[int, str]":
    """A run of `files` side by side, as `test suite` starts one: (rc, what it said)."""
    for name, text in files.items():
        (where / name).write_text(text, encoding="utf-8")
    env = {**os.environ, "PYTHONPATH": os.pathsep.join([str(Path(conftest.__file__).parent), str(ROOT / "src/python")])}
    done = subprocess.run([sys.executable, "-m", "pytest", "-p", "conftest", "-p", "no:cacheprovider", "-v", "--rootdir", str(where),
                           "-n", "2", "--dist", "loadfile", "--no-loadscope-reorder", "--basetemp", str(where / "t"), *more],
                          cwd=where, env=env, capture_output=True, text=True, timeout=120)
    return done.returncode, done.stdout + done.stderr


# --- how many ---------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize(("free", "cores", "expected"), [
    (suiteworkers.CONTAINERS_MB + 9 * suiteworkers.WORKER_MB, 3, 3),
    (suiteworkers.CONTAINERS_MB + 99 * suiteworkers.WORKER_MB, 64, suiteworkers.MOST),
    (suiteworkers.CONTAINERS_MB + 3 * suiteworkers.WORKER_MB, 8, 3),
    (500, 8, 1),
])
def test_the_processes_follow_the_cores_and_the_free_memory(monkeypatch, tmp_path, free, cores, expected):
    # arrange
    monkeypatch.delenv("SIMPLON_MAX_PARALLEL", raising=False)
    monkeypatch.setattr(os, "sched_getaffinity", lambda _: set(range(cores)), raising=False)

    # act / assert
    assert suiteworkers.count(_machine(tmp_path, free_mb=free)) == expected


def test_a_limit_of_a_cgroup_above_counts(monkeypatch, tmp_path):
    # arrange: the machine shows 64 GB and 8 cores; the group above allows 2.5 cores and 4 GB, 3 of them used, 1 of that by files
    monkeypatch.setattr(os, "sched_getaffinity", lambda _: set(range(8)), raising=False)
    root = _machine(tmp_path, free_mb=64000, cpu="250000 100000", memory=(str(4 * 2**30), 3 * 2**30, 2**30))

    # act / assert
    assert suiteworkers.cores(root) == 2
    assert suiteworkers.free_mb(root) == 2048


def test_a_group_without_a_limit_leaves_the_machines_own_numbers(monkeypatch, tmp_path):
    # arrange
    monkeypatch.setattr(os, "sched_getaffinity", lambda _: set(range(8)), raising=False)
    root = _machine(tmp_path, free_mb=7000, memory=("max", 2**30, 0))

    # act / assert
    assert (suiteworkers.cores(root), suiteworkers.free_mb(root)) == (8, 7000)


def test_a_machine_that_does_not_say_its_memory_gets_one_process(monkeypatch, tmp_path, capsys):
    # arrange
    monkeypatch.delenv("SIMPLON_MAX_PARALLEL", raising=False)

    # act / assert
    assert suiteworkers.free_mb(tmp_path) is None and suiteworkers.count(tmp_path) == 1
    assert "cannot be read here" in capsys.readouterr().out


def test_the_switch_runs_the_suite_in_one_process_without_xdist(monkeypatch, argv):
    # arrange
    monkeypatch.setenv("SIMPLON_MAX_PARALLEL", "1")

    # act
    line, env = argv()

    # assert: and the tests do not see the switch, which is this run's and not theirs
    assert "-n" not in line and "--dist" not in line and env == {"SIMPLON_MAX_PARALLEL": ""}


def test_side_by_side_keeps_the_report_and_the_tidy_temporary_directory(monkeypatch, argv):
    # arrange
    monkeypatch.setenv("SIMPLON_MAX_PARALLEL", "3")

    # act
    line, _ = argv()

    # assert
    assert line[line.index("-n") + 1] == "3" and line[line.index("--dist") + 1] == "loadfile"
    assert "tmp_path_retention_policy=failed" in line and any(one.startswith("--alluredir=") for one in line)


# --- what stays together ----------------------------------------------------------------------------------------------------------

_WHERE = "import os\ndef test_{0}(): pass\ndef test_{0}_again(): pass\n"


def _processes(said: str) -> "dict[str, set[str]]":
    """Which processes ran the tests of each file."""
    found: "dict[str, set[str]]" = {}
    for worker, file in re.findall(r"^\[(gw\d+)\] .*PASSED (\w+\.py)::", said, re.MULTILINE):
        found.setdefault(file, set()).add(worker)
    return found


def test_a_file_stays_in_one_process_and_every_test_runs_once(tmp_path):
    # act
    rc, said = _suite(tmp_path, {f"test_{one}.py": _WHERE.format(one) for one in "abcdef"})

    # assert
    ran = _processes(said)
    assert rc == 0 and "12 passed" in said, said
    assert len(ran) == 6 and all(len(one) == 1 for one in ran.values()), said


def test_the_files_with_containers_come_first(tmp_path):
    # act
    rc, said = _suite(tmp_path, {f"test_{one}.py": _WHERE.format(one) for one in ("a", "b", "c", "d_e2e", "e_e2e")})

    # assert: the first test each of the two processes ends is one of theirs
    ended = re.findall(r"^\[gw\d+\] .*PASSED (\w+\.py)::", said, re.MULTILINE)
    assert rc == 0 and {ended[0], ended[1]} <= {"test_d_e2e.py", "test_e_e2e.py"}, said


# --- a process that dies ----------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize(("dies", "named"), [
    ("import os, signal\ndef test_dies(): os.kill(os.getpid(), signal.SIGKILL)\n", "test_dies"),
    # after its last test, where xdist has no test to blame
    ("import os, signal\nclass End:\n    def pytest_sessionfinish(self): os.kill(os.getpid(), signal.SIGKILL)\n"
     "def test_one(request): request.config.pluginmanager.register(End())\n", "a process of this run died"),
])
def test_a_process_that_is_killed_is_red_and_the_other_tests_still_run(tmp_path, dies, named):
    # act
    rc, said = _suite(tmp_path, {"test_dies.py": dies, **{f"test_{one}.py": _WHERE.format(one) for one in "abcd"}})

    # assert
    assert rc == 1 and named in said, said
    assert set(_processes(said)) >= {f"test_{one}.py" for one in "abcd"}, said


def test_a_passed_tests_directory_goes_at_once_in_every_process(tmp_path):
    # arrange
    one = "def test_{0}(tmp_path):\n    (tmp_path / 'much').write_text('x')\n"

    # act
    rc, said = _suite(tmp_path, {**{f"test_{name}.py": one.format(name) for name in "abc"},
                                 "test_red.py": one.format("red") + "    assert False\n"}, "-o", "tmp_path_retention_policy=failed")

    # assert: what a failed test left stays, to be looked at
    assert rc == 1 and [file.parent.name for file in tmp_path.glob("t/**/much")] == ["test_red0"], said
