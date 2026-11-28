"""The `servers:` block of `deploy:dev-servers` (si#921): a pure parser (a malformed entry is a diagnosis
naming the server and the key before anything starts) and the supervisor that runs them as one group."""
from __future__ import annotations

import os
import signal
import socket
import subprocess
import sys
import textwrap
import time
from pathlib import Path

import pytest

from simplon.tasks import devservers
from simplon.tasks.devservers import Ending, Server, run_group

WHERE = "deploy dev"


def test_two_servers_parse_in_manifest_order() -> None:
    got = devservers.parse_servers({
        "backend": {"argv": ["uv", "run", "uvicorn", "app:app"], "cwd": "backend", "port": 8000},
        "frontend": {"argv": ["npm", "run", "dev"], "port": 3000},
    }, WHERE)
    assert [s.name for s in got] == ["backend", "frontend"]
    assert got[0] == Server(name="backend", argv=("uv", "run", "uvicorn", "app:app"), cwd="backend",
                            port=8000, env={}, passed=(), prepare=())
    assert got[1].argv == ("npm", "run", "dev")
    assert got[1].cwd == "."
    assert [s.port for s in got] == [8000, 3000]


def test_prepare_and_env_are_read() -> None:
    (got,) = devservers.parse_servers({"web": {
        "argv": ["npm", "run", "dev"], "prepare": ["npm", "ci"],
        "env": {"DYLD_FALLBACK_LIBRARY_PATH": "/opt/homebrew/lib", "N": 1}}}, WHERE)
    assert got.prepare == ("npm", "ci")
    assert got.env == {"DYLD_FALLBACK_LIBRARY_PATH": "/opt/homebrew/lib", "N": "1"}
    assert got.port is None


def test_env_pass_through_matches_toolchain_run() -> None:
    # toolchain:run: `env:` is a mapping NAME -> value (str() of it), and names passed from the caller are
    # `env: { pass: [NAME, ...] }` (launcherenv.of_command), by name, in the order written, once each.
    (got,) = devservers.parse_servers({"web": {
        "argv": ["x"], "env": {"A": "1", "pass": ["TOKEN", "OTHER", "TOKEN"]}}}, WHERE)
    assert got.env == {"A": "1"}
    assert got.passed == ("TOKEN", "OTHER")


@pytest.mark.parametrize("raw, fragment", [
    ({}, "at least one server"), ([], "mapping"), ({"b": {}}, "b: `argv`"),
    ({"b": {"argv": "uv run"}}, "b: `argv`"), ({"b": {"argv": []}}, "b: `argv`"),
    ({"b": {"argv": ["x"], "port": "8000"}}, "b: `port`"),
    ({"b": {"argv": ["x"], "port": True}}, "b: `port`"),
    ({"b": {"argv": ["x"], "port": 70000}}, "b: `port`"),
    ({"b": {"argv": ["x"], "port": 0}}, "b: `port`"),
    ({"b": {"argv": ["x"], "cwd": "/abs"}}, "b: `cwd`"), ({"b": {"argv": ["x"], "cwd": "../out"}}, "b: `cwd`"),
    ({"b": {"argv": ["x"], "prepare": "npm ci"}}, "b: `prepare`"),
    ({"b": {"argv": ["x"], "colour": 1}}, "b: unknown key `colour`"),
    ({"b": "x"}, "b:"),
    ({"b": {"argv": ["x"], "env": ["A"]}}, "b: `env`"),
    ({"b": {"argv": ["x"], "env": {"A": None}}}, "b: `env`"),
    ({"b": {"argv": ["x"], "env": {"pass": "TOKEN"}}}, "b: `env`"),
    ({"b": {"argv": ["x", 1]}}, "b: `argv`"), ({"b": {"argv": [""]}}, "b: `argv`"),
    ({"b": {"argv": ["x"], "cwd": "  "}}, "b: `cwd`"), ({"b": {"argv": ["x"], "cwd": "a\\b"}}, "b: `cwd`"),
    ({"b": {"argv": ["x"], "cwd": "a/../.."}}, "b: `cwd`"),
    ({"b": {"argv": ["x"], "env": {"T": "1", "pass": ["T"]}}}, "b: `env`"),
    ({"b": {"argv": ["x"], "env": {"pass": ["not a name"]}}}, "b: `env`"),
    ({"a": {"argv": ["x"], "port": 1}, "b": {"argv": ["y"], "port": 1}}, "port 1"),
])
def test_a_malformed_block_names_server_and_key(raw: object, fragment: str) -> None:
    with pytest.raises(ValueError) as caught:
        devservers.parse_servers(raw, WHERE)
    assert str(caught.value).startswith(WHERE)
    assert fragment in str(caught.value)


def test_empty_words_after_argv0_are_allowed_and_prepare_may_be_empty() -> None:
    (got,) = devservers.parse_servers({"b": {"argv": ["cmd", "--opt", ""], "prepare": []}}, WHERE)
    assert got.argv == ("cmd", "--opt", "")
    assert got.prepare == ()


@pytest.mark.parametrize("cwd, want", [("a/./b", "a/b"), ("a//b", "a/b"), ("a/../b", "b"), ("./a/", "a")])
def test_cwd_is_returned_normalised(cwd: str, want: str) -> None:
    (got,) = devservers.parse_servers({"b": {"argv": ["x"], "cwd": cwd}}, WHERE)
    assert got.cwd == want


# --- run_group: supervising the group (si#921 Task 2). Real processes, no subprocess stubs. ---------------

def _py(name: str, code: str) -> Server:
    """A server that is `python -c <code>`."""
    return Server(name=name, argv=(sys.executable, "-c", textwrap.dedent(code)), cwd=".", port=None,
                  env={}, passed=(), prepare=())


def _gone(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    return False


def _wait_for(path: Path, timeout: float = 5.0) -> str:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if path.exists() and path.read_text().strip():
            return path.read_text().strip()
        time.sleep(0.02)
    raise AssertionError(f"{path} never appeared")


def test_output_is_prefixed_per_server(tmp_path: Path, capfd: pytest.CaptureFixture[str]) -> None:
    # a ends only after b has printed both lines and said so, so no line can be lost to a race.
    printed = tmp_path / "printed"
    ending = run_group([
        _py("a", f"""
            import os, time
            print('hello', flush=True)
            while not os.path.exists({str(printed)!r}): time.sleep(0.02)
        """),
        _py("b", f"""
            import time
            print('world', flush=True); print('again', flush=True)
            open({str(printed)!r}, 'w').write('1')
            time.sleep(60)
        """),
    ], tmp_path, tmp_path / "bin", grace_s=0.5)
    out = capfd.readouterr().out
    assert "[a] hello\n" in out
    assert "[b] world\n[b] again\n" in out
    assert ending.server == "a"


def test_a_partial_last_line_is_flushed_with_its_prefix(tmp_path: Path,
                                                        capfd: pytest.CaptureFixture[str]) -> None:
    # Review Focus 3: no trailing newline, and a line split over two writes.
    run_group([_py("a", """
        import sys, time
        sys.stdout.write('first half '); sys.stdout.flush(); time.sleep(0.2)
        sys.stdout.write('second half\\nno newline'); sys.stdout.flush()
        sys.exit(2)
    """)], tmp_path, tmp_path / "bin", grace_s=0.5)
    out = capfd.readouterr().out
    assert "[a] first half second half\n" in out
    assert "[a] no newline\n" in out


def test_stderr_is_prefixed_too(tmp_path: Path, capfd: pytest.CaptureFixture[str]) -> None:
    run_group([_py("a", "import sys; print('oops', file=sys.stderr); sys.exit(4)")],
              tmp_path, tmp_path / "bin", grace_s=0.5)
    assert "[a] oops\n" in capfd.readouterr().out


def test_first_server_to_end_ends_the_others(tmp_path: Path, capfd: pytest.CaptureFixture[str]) -> None:
    # Review Focus 4: a dies as soon as b is up (b writes its pid first), b would sleep a minute.
    pid = tmp_path / "b.pid"
    start = time.monotonic()
    ending = run_group([
        _py("a", f"""
            import os, sys, time
            while not (os.path.exists({str(pid)!r}) and open({str(pid)!r}).read()): time.sleep(0.02)
            sys.exit(3)
        """),
        _py("b", f"import os, time; open({str(pid)!r}, 'w').write(str(os.getpid())); time.sleep(60)"),
    ], tmp_path, tmp_path / "bin", grace_s=2.0)
    assert time.monotonic() - start < 10
    assert ending == Ending("a", 3, "a exited with rc 3")
    assert _gone(int(pid.read_text()))
    assert "dev servers stopped: a exited with rc 3, so b was ended (rc 3)" in capfd.readouterr().err


def test_a_lone_server_does_not_claim_to_have_ended_others(tmp_path: Path,
                                                           capfd: pytest.CaptureFixture[str]) -> None:
    run_group([_py("a", "import sys; sys.exit(3)")], tmp_path, tmp_path / "bin", grace_s=0.5)
    err = capfd.readouterr().err
    assert "dev servers stopped: a exited with rc 3 (rc 3)" in err
    assert "ended (rc" not in err


def test_a_server_that_ends_with_zero_gives_rc_1(tmp_path: Path, capfd: pytest.CaptureFixture[str]) -> None:
    ending = run_group([_py("a", "pass"), _py("b", "import time; time.sleep(60)")],
                       tmp_path, tmp_path / "bin", grace_s=0.5)
    assert ending == Ending("a", 1, "a ended on its own (rc 0)")
    assert "a ended on its own (rc 0)" in capfd.readouterr().err


def test_a_server_killed_by_a_signal_gives_128_plus_n(tmp_path: Path) -> None:
    ending = run_group([_py("a", "import os, signal; os.kill(os.getpid(), signal.SIGKILL)")],
                       tmp_path, tmp_path / "bin", grace_s=0.5)
    assert ending == Ending("a", 128 + signal.SIGKILL, "a was ended by SIGKILL")


@pytest.mark.parametrize("ender", ["parent", "other"])
def test_sigterm_reaches_a_grandchild(tmp_path: Path, ender: str) -> None:
    # Review Focus 2: the server spawns a child (uvicorn --reload, next dev) that holds a listening socket.
    # Whether the server itself ends the run (its group still holds the child) or another one does, the
    # child is gone and the port is bindable afterwards.
    port_file, gpid_file = tmp_path / "port", tmp_path / "gpid"
    child = textwrap.dedent(f"""
        import os, socket, time
        s = socket.socket(); s.bind(('127.0.0.1', 0)); s.listen()
        open({str(gpid_file)!r}, 'w').write(str(os.getpid()))
        open({str(port_file)!r}, 'w').write(str(s.getsockname()[1]))
        time.sleep(60)
    """)
    imports = "import os, sys, subprocess, time\n"
    wait_port = (f"while not (os.path.exists({str(port_file)!r}) and open({str(port_file)!r}).read()):\n"
                 f"    time.sleep(0.02)\n")
    parent = (imports + f"subprocess.Popen([sys.executable, '-c', {child!r}])\n" + wait_port
              + ("sys.exit(3)\n" if ender == "parent" else "time.sleep(60)\n"))
    other = imports + wait_port + ("sys.exit(5)\n" if ender == "other" else "time.sleep(60)\n")
    ending = run_group([_py("a", parent), _py("b", other)], tmp_path, tmp_path / "bin", grace_s=2.0)
    assert ending.server == ("a" if ender == "parent" else "b")
    assert _gone(int(gpid_file.read_text()))
    with socket.socket() as s:
        s.bind(("127.0.0.1", int(port_file.read_text())))


def test_a_server_ignoring_sigterm_is_killed_after_grace(tmp_path: Path) -> None:
    ready, pid = tmp_path / "ready", tmp_path / "b.pid"
    start = time.monotonic()
    ending = run_group([
        _py("a", f"""
            import os, sys, time
            while not os.path.exists({str(ready)!r}): time.sleep(0.02)
            sys.exit(3)
        """),
        _py("b", f"""
            import os, signal, time
            signal.signal(signal.SIGTERM, signal.SIG_IGN)
            open({str(pid)!r}, 'w').write(str(os.getpid()))
            open({str(ready)!r}, 'w').write('1')
            time.sleep(60)
        """),
    ], tmp_path, tmp_path / "bin", grace_s=0.5)
    took = time.monotonic() - start
    assert ending.server == "a"
    assert 0.5 <= took < 5
    assert _gone(int(pid.read_text()))


def test_path_prefix_comes_first_and_env_goes_over_the_callers(tmp_path: Path,
                                                                capfd: pytest.CaptureFixture[str],
                                                                monkeypatch: pytest.MonkeyPatch) -> None:
    prefix, later = tmp_path / "prefix", tmp_path / "later"
    for d in (prefix, later):
        d.mkdir()
        tool = d / "tool"
        tool.write_text(f"#!/bin/sh\necho from-{d.name} \"$FIXED\" \"$PASSED\" \"$CALLER\"\n")
        tool.chmod(0o755)
    with monkeypatch.context() as m:
        m.setenv("PATH", f"{later}{os.pathsep}{os.environ['PATH']}")
        m.setenv("PASSED", "handed")
        m.setenv("CALLER", "kept")
        m.setenv("FIXED", "caller-value")
        server = Server(name="t", argv=("tool",), cwd=".", port=None, env={"FIXED": "manifest-value"},
                        passed=("PASSED",), prepare=())
        run_group([server], tmp_path, prefix, grace_s=0.5)
    assert "[t] from-prefix manifest-value handed kept\n" in capfd.readouterr().out


def test_cwd_is_under_the_root(tmp_path: Path, capfd: pytest.CaptureFixture[str]) -> None:
    (tmp_path / "backend").mkdir()
    server = Server(name="c", argv=(sys.executable, "-c", "import os; print(os.getcwd())"), cwd="backend",
                    port=None, env={}, passed=(), prepare=())
    run_group([server], tmp_path, tmp_path / "bin", grace_s=0.5)
    assert f"[c] {tmp_path / 'backend'}\n" in capfd.readouterr().out


def test_signal_handlers_are_restored(tmp_path: Path) -> None:
    before = signal.getsignal(signal.SIGINT), signal.getsignal(signal.SIGTERM)
    run_group([_py("a", "pass")], tmp_path, tmp_path / "bin", grace_s=0.5)
    assert (signal.getsignal(signal.SIGINT), signal.getsignal(signal.SIGTERM)) == before


def test_a_server_that_cannot_start_ends_the_ones_already_started(tmp_path: Path,
                                                                 monkeypatch: pytest.MonkeyPatch) -> None:
    # b's start fails only once a is provably up (its pid file written), so the test cannot pass by a
    # never having started.
    pid = tmp_path / "a.pid"
    missing = str(tmp_path / "no-such-program")
    real_popen = subprocess.Popen

    def popen(argv: list[str], **kw: object) -> subprocess.Popen[bytes]:
        if argv[0] == missing:
            _wait_for(pid)
        return real_popen(argv, **kw)  # type: ignore[call-overload]

    before = signal.getsignal(signal.SIGINT)
    with monkeypatch.context() as m:
        m.setattr(devservers.subprocess, "Popen", popen)
        with pytest.raises(FileNotFoundError):
            run_group([
                _py("a", f"import os, time; open({str(pid)!r}, 'w').write(str(os.getpid())); time.sleep(60)"),
                Server(name="b", argv=(missing,), cwd=".", port=None, env={}, passed=(), prepare=()),
            ], tmp_path, tmp_path / "bin", grace_s=0.5)
    assert signal.getsignal(signal.SIGINT) == before
    assert _gone(int(pid.read_text()))


_DRIVER = """
import sys
from pathlib import Path
from simplon.tasks.devservers import Server, run_group
tmp = Path(sys.argv[1])
code = "import os, sys, time; open(sys.argv[1], 'w').write(str(os.getpid())); time.sleep(60)"
servers = [Server(name=n, argv=(sys.executable, "-c", code, str(tmp / f"{n}.pid")), cwd=".", port=None,
                  env={}, passed=(), prepare=()) for n in ("a", "b")]
ending = run_group(servers, tmp, tmp / "bin", grace_s=1.0)
print("ENDING", ending.server, ending.rc, ending.why, flush=True)
sys.exit(ending.rc)
"""


@pytest.mark.parametrize("sig, rc, why", [(signal.SIGINT, 130, "Ctrl-C"), (signal.SIGTERM, 143, "SIGTERM"),
                                          (signal.SIGHUP, 129, "hangup")])
def test_a_signal_ends_all_with_128_plus_n(tmp_path: Path, sig: int, rc: int, why: str) -> None:
    # run_group installs its handlers on the main thread of the process that calls it, so the test drives
    # it in a child Python and signals that child, never the pytest process.
    driver = tmp_path / "driver.py"
    driver.write_text(_DRIVER)
    src = Path(__file__).resolve().parents[1]
    env = {**os.environ, "PYTHONPATH": f"{src}{os.pathsep}{os.environ.get('PYTHONPATH', '')}"}
    proc = subprocess.Popen([sys.executable, str(driver), str(tmp_path)], env=env,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        pids = [int(_wait_for(tmp_path / f"{n}.pid")) for n in ("a", "b")]
        proc.send_signal(sig)
        out, err = proc.communicate(timeout=8)
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
    assert proc.returncode == rc, (out, err)
    assert f"ENDING None {rc} {why}" in out
    assert f"dev servers stopped: {why} (rc {rc})" in out  # the last line, from simplon.kernel.log
    assert all(_gone(pid) for pid in pids)
