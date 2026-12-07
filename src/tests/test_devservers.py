"""The `servers:` block of `deploy:dev-servers` (si#921): a pure parser (a malformed entry is a diagnosis
naming the server and the key before anything starts) and the supervisor that runs them as one group."""
from __future__ import annotations

import os
import shutil
import signal
import socket
import subprocess
import sys
import textwrap
import time
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from simplon.adapters import ports as ports_mod
from simplon.manifest import context
from simplon.manifest.context import TaskRefused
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
    # si#934: `ready:` is `{ http: <url> }` and nothing else.
    ({"b": {"argv": ["x"], "ready": "http://localhost:8000/health"}}, "b: `ready`"),
    ({"b": {"argv": ["x"], "ready": {"tcp": 8000}}}, "b: `ready`"),
    ({"b": {"argv": ["x"], "ready": {"http": 8000}}}, "b: `ready`"),
    ({"b": {"argv": ["x"], "ready": {"http": "localhost:8000/health"}}}, "b: `ready`"),
    ({"b": {"argv": ["x"], "ready": {"http": "file:///etc/hosts"}}}, "b: `ready`"),
    ({"b": {"argv": ["x"], "ready": {"http": "http://h/x", "within_s": 5}}}, "b: `ready`"),
    ({"b": {"argv": ["x"], "ready": {}}}, "b: `ready`"),
])
def test_a_malformed_block_names_server_and_key(raw: object, fragment: str) -> None:
    with pytest.raises(ValueError) as caught:
        devservers.parse_servers(raw, WHERE)
    assert str(caught.value).startswith(WHERE)
    assert fragment in str(caught.value)


def test_ready_is_read_and_absent_is_none() -> None:
    a, b = devservers.parse_servers({"a": {"argv": ["x"], "ready": {"http": "http://localhost:8000/health"}},
                                     "b": {"argv": ["y"]}}, WHERE)
    assert a.ready == "http://localhost:8000/health"
    assert b.ready is None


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
    # Order is per server: under load a's line may land between b's two, which are separate writes.
    assert [line for line in out.splitlines() if line.startswith("[b] ")] == ["[b] world", "[b] again"]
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
    assert ending == Ending("a", 1, "a exited with rc 0")
    assert "a exited with rc 0" in capfd.readouterr().err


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
        with pytest.raises(TaskRefused, match=r"^deploy:dev-servers: b: `.*no-such-program` could not be started"):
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


# --- the task body: deploy:dev-servers -------------------------------------------------------------------


COMMAND = "democtl deploy dev"


def _product(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, manifest: str = "") -> SimpleNamespace:
    """A product rooted at `tmp_path` with `manifest` as its whole manifest, registered for this test only,
    and the stand-in context a body is handed: `command_path` is all it asks of one."""
    (tmp_path / "democtl.yaml").write_text(manifest or "product: democtl\n")
    monkeypatch.setattr(context, "_current",
                        context.ProductContext("democtl", tmp_path, tmp_path / "democtl.yaml"))
    monkeypatch.delenv("DELIVERY_ROUTE", raising=False)
    monkeypatch.delenv(context.ENVIRONMENT_ENV, raising=False)
    return SimpleNamespace(command_path=COMMAND)


def _code(code: str) -> list[str]:
    return [sys.executable, "-c", textwrap.dedent(code)]


def _no_ports_freed(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    freed: list[int] = []
    monkeypatch.setattr(devservers.ports, "free", lambda port: freed.append(port) or [])
    return freed


def test_container_route_refuses_naming_the_venv_route(tmp_path: Path,
                                                       monkeypatch: pytest.MonkeyPatch) -> None:
    ctx = _product(tmp_path, monkeypatch)
    monkeypatch.setenv("DELIVERY_ROUTE", "inside")
    with pytest.raises(TaskRefused, match=r"^democtl deploy dev: .*container.*DELIVERY_ROUTE=venv"):
        devservers.dev_servers(ctx, {"web": {"argv": _code("pass")}})


def test_no_servers_bound_is_refused_naming_the_key(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    ctx = _product(tmp_path, monkeypatch)
    with pytest.raises(TaskRefused, match=r"no `servers:`.*with:"):
        devservers.dev_servers(ctx, None)


def test_a_malformed_block_is_refused_by_the_body(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    ctx = _product(tmp_path, monkeypatch)
    with pytest.raises(TaskRefused, match=r"^democtl deploy dev: web: `port`"):
        devservers.dev_servers(ctx, {"web": {"argv": ["x"], "port": "eighty"}})


_MATRIX = """\
product: democtl
cd:
  default: dev
  environments:
    dev: { backend: local }
    prod: { backend: portainer }
"""


def test_a_non_local_environment_refuses_naming_it(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    ctx = _product(tmp_path, monkeypatch, _MATRIX)
    monkeypatch.setenv(context.ENVIRONMENT_ENV, "prod")
    with pytest.raises(TaskRefused) as refused:
        devservers.dev_servers(ctx, {"web": {"argv": _code("pass")}})
    message = str(refused.value)
    assert "'prod'" in message and "portainer" in message
    assert "`democtl dev deploy dev`" in message  # the command for the local one


def test_the_local_environment_of_a_matrix_passes_the_check(tmp_path: Path,
                                                            monkeypatch: pytest.MonkeyPatch) -> None:
    ctx = _product(tmp_path, monkeypatch, _MATRIX)
    monkeypatch.setenv(context.ENVIRONMENT_ENV, "dev")
    _no_ports_freed(monkeypatch)
    assert devservers.dev_servers(ctx, {"web": {"argv": _code("raise SystemExit(4)")}}) == 4


def _empty_path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    empty = tmp_path / "empty-path"
    empty.mkdir()
    monkeypatch.setenv("PATH", str(empty))


def test_a_missing_program_names_server_program_and_toolchain(tmp_path: Path,
                                                             monkeypatch: pytest.MonkeyPatch) -> None:
    ctx = _product(tmp_path, monkeypatch)
    _empty_path(tmp_path, monkeypatch)
    with pytest.raises(TaskRefused) as refused:
        devservers.dev_servers(ctx, {"frontend": {"argv": ["npm", "run", "dev"]}})
    message = str(refused.value)
    assert "frontend" in message and "`npm`" in message
    assert "declare `node` in `toolchains:`" in message and "support install" in message


def test_a_missing_prepare_program_is_named_too(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    ctx = _product(tmp_path, monkeypatch)
    _empty_path(tmp_path, monkeypatch)
    with pytest.raises(TaskRefused, match=r"web: .*`uv`.*declare `uv` in `toolchains:`"):
        devservers.dev_servers(ctx, {"web": {"argv": _code("pass"), "prepare": ["uv", "sync"]}})


def test_an_unknown_missing_program_names_no_toolchain(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    ctx = _product(tmp_path, monkeypatch)
    _empty_path(tmp_path, monkeypatch)
    with pytest.raises(TaskRefused) as refused:
        devservers.dev_servers(ctx, {"web": {"argv": ["no-such-tool-si921"]}})
    message = str(refused.value)
    assert "web" in message and "`no-such-tool-si921`" in message
    assert "toolchains:" not in message and "support install" not in message


def _tool(directory: Path, name: str, script: str) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    tool = directory / name
    tool.write_text(f"#!/bin/sh\n{script}\n")
    tool.chmod(0o755)
    return tool


def test_a_program_that_does_not_answer_version_is_refused(tmp_path: Path,
                                                          monkeypatch: pytest.MonkeyPatch) -> None:
    # Presence is not capability: found on the PATH, `--version` exits 3.
    ctx = _product(tmp_path, monkeypatch)
    _empty_path(tmp_path, monkeypatch)
    _tool(tmp_path / "build" / "tools" / "bin", "uv", "exit 3")
    with pytest.raises(TaskRefused, match=r"web: `uv`.*--version"):
        devservers.dev_servers(ctx, {"web": {"argv": ["uv", "run", "app"]}})


def test_a_program_that_hangs_on_version_is_could_not_ask_not_missing(tmp_path: Path,
                                                                     monkeypatch: pytest.MonkeyPatch) -> None:
    ctx = _product(tmp_path, monkeypatch)
    _empty_path(tmp_path, monkeypatch)
    _tool(tmp_path / "build" / "tools" / "bin", "uv", f"exec {sys.executable} -c 'import time; time.sleep(30)'")
    monkeypatch.setattr(devservers, "PROBE_TIMEOUT_S", 0.5)
    with pytest.raises(TaskRefused) as refused:
        devservers.dev_servers(ctx, {"web": {"argv": ["uv", "run", "app"]}})
    message = str(refused.value)
    assert "no answer" in message and "could not be asked" in message and "by hand" in message
    assert "support install" not in message


def test_the_probe_finds_build_tools_bin_first_and_runs_the_tool_with_it_on_path(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]) -> None:
    # npm is a `#!/usr/bin/env node` script: its `--version` works only with node on ITS PATH as well.
    ctx = _product(tmp_path, monkeypatch)
    _empty_path(tmp_path, monkeypatch)
    bin_dir = tmp_path / "build" / "tools" / "bin"
    _tool(bin_dir, "node", "echo v26")
    _tool(bin_dir, "npm", 'node --version >/dev/null || exit 9\n[ "$1" = --version ] && exit 0\necho served')
    _no_ports_freed(monkeypatch)
    assert devservers.dev_servers(ctx, {"web": {"argv": ["npm", "run", "dev"]}}) == 1
    assert "[web] served" in capfd.readouterr().out


def test_a_relative_program_resolves_against_the_server_cwd(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                           capfd: pytest.CaptureFixture[str]) -> None:
    ctx = _product(tmp_path, monkeypatch)
    _tool(tmp_path / "app", "run.sh", "echo from-run; exit 5")
    _no_ports_freed(monkeypatch)
    assert devservers.dev_servers(ctx, {"web": {"argv": ["./run.sh"], "cwd": "app"}}) == 5
    assert "[web] from-run" in capfd.readouterr().out


def test_a_missing_relative_program_is_refused_naming_where_it_looked(tmp_path: Path,
                                                                     monkeypatch: pytest.MonkeyPatch) -> None:
    ctx = _product(tmp_path, monkeypatch)
    (tmp_path / "app").mkdir()
    with pytest.raises(TaskRefused, match=r"web: `\./run\.sh`.*app/run\.sh"):
        devservers.dev_servers(ctx, {"web": {"argv": ["./run.sh"], "cwd": "app"}})


def test_a_missing_cwd_is_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    ctx = _product(tmp_path, monkeypatch)
    with pytest.raises(TaskRefused, match=r"web: `cwd` frontend .*does not exist"):
        devservers.dev_servers(ctx, {"web": {"argv": _code("pass"), "cwd": "frontend"}})


def test_prepare_runs_before_any_server_in_order(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                capfd: pytest.CaptureFixture[str]) -> None:
    ctx = _product(tmp_path, monkeypatch)
    log_file = tmp_path / "order"
    (tmp_path / "back").mkdir()

    def note(word: str) -> str:
        return f"import os; open({str(log_file)!r}, 'a').write({word!r} + ' ' + os.getcwd() + '\\n'); print('hi')"

    _no_ports_freed(monkeypatch)
    rc = devservers.dev_servers(ctx, {
        # back ends the run only once front's note is written, so no timing margin decides the order.
        "back": {"argv": _code(note("back-server") + "\nimport time\nfor _ in range(500):\n"
                               f"    if 'front-server' in open({str(log_file)!r}).read(): break\n"
                               "    time.sleep(0.02)\n"),
                 "prepare": _code(note("back-prepare")), "cwd": "back", "env": {"WHO": "b"}},
        "front": {"argv": _code(note("front-server") + "; import time; time.sleep(30)"),
                  "prepare": _code(note("front-prepare") + "; import os; assert os.environ['FRONT'] == 'f'"),
                  "env": {"FRONT": "f"}},
    })
    lines = log_file.read_text().splitlines()
    assert [line.split()[0] for line in lines[:2]] == ["back-prepare", "front-prepare"]
    assert sorted(line.split()[0] for line in lines[2:]) == ["back-server", "front-server"]
    assert lines[0].split()[1] == str(tmp_path / "back")  # the prepare runs in its server's cwd
    assert rc == 1  # back exited with rc 0, and the run gives 1
    out = capfd.readouterr().out
    assert "[back prepare] hi" in out and "[front prepare] hi" in out


def test_a_failing_prepare_starts_nothing_and_names_it(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                      capfd: pytest.CaptureFixture[str]) -> None:
    ctx = _product(tmp_path, monkeypatch)
    started = tmp_path / "started"
    freed = _no_ports_freed(monkeypatch)
    rc = devservers.dev_servers(ctx, {
        "back": {"argv": _code(f"open({str(started)!r}, 'w')"), "prepare": _code("raise SystemExit(7)"),
                 "port": 8000},
        "front": {"argv": _code(f"open({str(started)!r}, 'w')"), "prepare": _code(f"open({str(started)!r}, 'w')")},
    })
    assert rc == 7
    assert not started.exists()  # neither server, nor the second prepare
    assert freed == []
    err = capfd.readouterr().err.strip().splitlines()
    assert "back" in err[-1] and "prepare" in err[-1] and "rc 7" in err[-1] and "nothing was started" in err[-1]


_PREPARE_DRIVER = """
import sys
from pathlib import Path
from types import SimpleNamespace
from simplon.manifest import context
from simplon.tasks import devservers
tmp = Path(sys.argv[1])
(tmp / "democtl.yaml").write_text("product: democtl\\n")
context.set_current(context.ProductContext("democtl", tmp, tmp / "democtl.yaml"))
devservers.ports.free = lambda port: (open(tmp / "freed", "w"), [])[1]
prep = "import os, sys, time; open(sys.argv[1], 'w').write(str(os.getpid())); time.sleep(60)"
rc = devservers.dev_servers(SimpleNamespace(command_path="democtl deploy dev"), {
    "web": {"argv": [sys.executable, "-c", "open(sys.argv[1], 'w')", str(tmp / "started")],
            "prepare": [sys.executable, "-c", prep, str(tmp / "prepare.pid")], "port": 8000},
})
print("RC", rc, flush=True)
sys.exit(rc)
"""


def test_sigint_during_prepare_starts_nothing_rc_130(tmp_path: Path) -> None:
    # Review Focus 1: Ctrl-C while `npm ci` runs. Driven in a child Python, as the signal tests above.
    driver = tmp_path / "driver.py"
    driver.write_text(_PREPARE_DRIVER)
    src = Path(__file__).resolve().parents[1]
    env = {**os.environ, "PYTHONPATH": f"{src}{os.pathsep}{os.environ.get('PYTHONPATH', '')}"}
    env.pop("DELIVERY_ROUTE", None)
    proc = subprocess.Popen([sys.executable, str(driver), str(tmp_path)], env=env,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        pid = int(_wait_for(tmp_path / "prepare.pid"))
        proc.send_signal(signal.SIGINT)
        out, err = proc.communicate(timeout=8)
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
    assert proc.returncode == 130, (out, err)
    assert "RC 130" in out
    assert _gone(pid)
    assert not (tmp_path / "started").exists() and not (tmp_path / "freed").exists()
    assert "Ctrl-C" in out + err and "nothing was started" in out + err


def test_ports_are_freed_before_start(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    ctx = _product(tmp_path, monkeypatch)
    started = tmp_path / "started"
    order: list[str] = []
    monkeypatch.setattr(devservers.ports, "free",
                        lambda port: order.append(f"free {port} started={started.exists()}") or [])
    rc = devservers.dev_servers(ctx, {
        "backend": {"argv": _code(f"open({str(started)!r}, 'w')"), "port": 8000,
                    "prepare": _code(f"open({str(tmp_path / 'prepared')!r}, 'w')")},
        "worker": {"argv": _code("import time; time.sleep(30)")},
        "frontend": {"argv": _code("import time; time.sleep(30)"), "port": 3000},
    })
    assert order == ["free 8000 started=False", "free 3000 started=False"]
    assert (tmp_path / "prepared").exists() and started.exists()
    assert rc == 1


def test_a_held_port_ends_the_group_with_the_bind_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                       capfd: pytest.CaptureFixture[str]) -> None:
    # Review Focus 5: a port held by a process this user may not signal. The test process holds it and
    # stands in for that process: `ports.free` really runs (lsof sees the holder) and its signal is refused.
    ctx = _product(tmp_path, monkeypatch)
    held = socket.socket()
    held.bind(("127.0.0.1", 0))
    held.listen()
    port = held.getsockname()[1]
    real_kill = os.kill
    signalled: list[int] = []

    def kill(pid: int, sig: int) -> None:
        if pid == os.getpid():
            signalled.append(sig)
            raise PermissionError(1, "Operation not permitted")
        real_kill(pid, sig)

    try:
        with monkeypatch.context() as m:
            m.setattr(ports_mod.os, "kill", kill)
            rc = devservers.dev_servers(ctx, {
                "web": {"argv": _code(f"import socket; socket.socket().bind(('127.0.0.1', {port}))"),
                        "port": port},
                "other": {"argv": _code("import time; time.sleep(30)")},
            })
    finally:
        held.close()
    captured = capfd.readouterr()
    # With lsof, `ports.free` saw the holder and its SIGTERM was refused; without it, free is a no-op.
    assert signal.SIGTERM in signalled if shutil.which("lsof") else not signalled
    assert rc == 1
    assert "[web] " in captured.out and "Address already in use" in captured.out
    last = captured.err.strip().splitlines()[-1]
    assert "web exited with rc 1" in last and "other was ended" in last


def test_the_last_line_names_who_ended_the_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                              capfd: pytest.CaptureFixture[str]) -> None:
    ctx = _product(tmp_path, monkeypatch)
    _no_ports_freed(monkeypatch)
    rc = devservers.dev_servers(ctx, {
        "backend": {"argv": _code("import time; time.sleep(30)")},
        "frontend": {"argv": _code("import time; time.sleep(0.2); raise SystemExit(3)")},
    })
    assert rc == 3
    last = capfd.readouterr().err.strip().splitlines()[-1]
    assert "dev servers stopped: frontend exited with rc 3, so backend was ended (rc 3)" in last


def test_provided_by_is_the_hint_table() -> None:
    assert devservers.PROVIDED_BY == {"uv": "uv", "node": "node", "npm": "node", "npx": "node"}


_CLI_MANIFEST = """\
product: democtl
cd:
  default: dev
  environments:
    dev: { backend: local, description: "Local." }
  deploy:
    commands:
      dev:
        task: "deploy:dev-servers"
        with:
          servers:
            web:
              argv: [PYTHON, "-c", "print('up'); raise SystemExit(6)"]
              port: 8765
"""


def test_the_with_block_binds_to_the_body_through_the_assembled_cli(tmp_path: Path,
                                                                    monkeypatch: pytest.MonkeyPatch) -> None:
    # The seam a unit test over the body cannot see: `with: { servers: ... }` -> the catalogue task -> the
    # body's `servers` parameter, through `ProductContext.manifest()` and `cli.assemble`.
    import typer
    from typer.testing import CliRunner

    from simplon import cli

    _product(tmp_path, monkeypatch, _CLI_MANIFEST.replace("PYTHON", sys.executable))
    freed = _no_ports_freed(monkeypatch)
    app = typer.Typer(add_completion=False, no_args_is_help=True, help="democtl root")
    cli.assemble(app, context.current().manifest(), product="democtl")
    result = CliRunner().invoke(app, ["deploy", "dev"])
    assert result.exit_code == 6, result.output
    assert "[web] up" in result.output
    assert freed == [8765]


def test_an_unprobed_program_only_has_to_resolve(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                 capfd: pytest.CaptureFixture[str]) -> None:
    # `sh --version` is rc 2 on dash ("Illegal option"), `go --version` is not a flag either: a program
    # outside PROVIDED_BY has no known `--version` contract, so only its presence on the PATH is checked.
    ctx = _product(tmp_path, monkeypatch)
    _empty_path(tmp_path, monkeypatch)
    _tool(tmp_path / "build" / "tools" / "bin", "sh", '[ "$1" = --version ] && exit 2\necho shell-ran; exit 4')
    _no_ports_freed(monkeypatch)
    assert devservers.dev_servers(ctx, {"web": {"argv": ["sh", "-c", "exit 0"]}}) == 4
    assert "[web] shell-ran" in capfd.readouterr().out


def test_the_real_sh_passes_the_check(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    ctx = _product(tmp_path, monkeypatch)
    _no_ports_freed(monkeypatch)
    assert devservers.dev_servers(ctx, {"web": {"argv": ["sh", "-c", "exit 0"]}}) == 1  # exited with rc 0, the run gives 1


def test_a_missing_unprobed_program_is_still_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    ctx = _product(tmp_path, monkeypatch)
    with pytest.raises(TaskRefused, match=r"web: `nosuchtool` is not on the servers' PATH"):
        devservers.dev_servers(ctx, {"web": {"argv": ["nosuchtool"]}})


def _assembled(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, started: Path):
    import typer

    from simplon import cli

    manifest = _CLI_MANIFEST.replace("PYTHON", sys.executable).replace(
        "print('up'); raise SystemExit(6)", f"open({str(started)!r}, 'w')")
    _product(tmp_path, monkeypatch, manifest)
    app = typer.Typer(add_completion=False, no_args_is_help=True, help="democtl root")
    cli.assemble(app, context.current().manifest(), product="democtl")
    return app


def _interrupt(*_args: object, **_kw: object) -> list[int]:
    raise KeyboardInterrupt


def test_ctrl_c_during_ports_free_is_130_and_starts_nothing(tmp_path: Path,
                                                            monkeypatch: pytest.MonkeyPatch) -> None:
    from typer.testing import CliRunner

    started = tmp_path / "started"
    app = _assembled(tmp_path, monkeypatch, started)
    monkeypatch.setattr(devservers.ports, "free", _interrupt)
    result = CliRunner().invoke(app, ["deploy", "dev"])
    assert result.exit_code == 130, result.output
    assert "Ctrl-C before the servers started; nothing was started (rc 130)" in result.output
    assert not started.exists()


def test_ctrl_c_during_a_probe_is_130_and_starts_nothing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from typer.testing import CliRunner

    started = tmp_path / "started"
    app = _assembled(tmp_path, monkeypatch, started)
    freed = _no_ports_freed(monkeypatch)
    with monkeypatch.context() as m:
        m.setattr(devservers, "_probe", _interrupt)
        result = CliRunner().invoke(app, ["deploy", "dev"])
    assert result.exit_code == 130, result.output
    assert "Ctrl-C before the servers started" in result.output
    assert not started.exists() and freed == []


# --- final review: a program the kernel cannot exec is a refusal naming it, not a traceback -------------

def _file(directory: Path, name: str, text: str) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / name
    path.write_text(text)
    path.chmod(0o755)
    return path


@pytest.mark.parametrize("text, fragment", [
    ("#!/no/such/interpreter-si921\necho hi\n", "its `#!` interpreter is missing"),
    ("echo hi\n", "Exec format error; it is neither a binary nor a script starting with `#!`"),
])
def test_a_server_that_cannot_be_executed_is_refused_naming_it(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                              text: str, fragment: str) -> None:
    ctx = _product(tmp_path, monkeypatch)
    _file(tmp_path, "serve.sh", text)
    _no_ports_freed(monkeypatch)
    with pytest.raises(TaskRefused) as refused:
        devservers.dev_servers(ctx, {"web": {"argv": ["./serve.sh"]}})
    message = str(refused.value)
    assert message.startswith(f"{COMMAND}: web: `./serve.sh` could not be started: ")
    assert fragment in message


def test_a_prepare_that_cannot_be_executed_is_refused_and_starts_nothing(tmp_path: Path,
                                                                        monkeypatch: pytest.MonkeyPatch) -> None:
    ctx = _product(tmp_path, monkeypatch)
    _file(tmp_path, "prep.sh", "#!/no/such/interpreter-si921\n")
    started = tmp_path / "started"
    _no_ports_freed(monkeypatch)
    with pytest.raises(TaskRefused) as refused:
        devservers.dev_servers(ctx, {"web": {"argv": _code(f"open({str(started)!r}, 'w')"),
                                             "prepare": ["./prep.sh"]}})
    message = str(refused.value)
    assert message.startswith(f"{COMMAND}: web prepare: `./prep.sh` could not be started: ")
    assert "its `#!` interpreter is missing" in message
    assert not started.exists()


def test_a_manifest_path_cannot_drop_the_provisioned_tools(tmp_path: Path,
                                                            capfd: pytest.CaptureFixture[str]) -> None:
    # Ruling (final review): the build/tools/bin prefix applies after the manifest's env, so the
    # provisioned tools win (spec 4.3) even when the manifest sets PATH itself.
    prefix, own = tmp_path / "prefix", tmp_path / "own"
    for d in (prefix, own):
        d.mkdir()
        tool = d / "tool"
        tool.write_text(f"#!/bin/sh\necho from-{d.name} \"$PATH\"\n")
        tool.chmod(0o755)
    server = Server(name="t", argv=("tool",), cwd=".", port=None, env={"PATH": f"{own}:/usr/bin:/bin"},
                    passed=(), prepare=())
    run_group([server], tmp_path, prefix, grace_s=0.5)
    assert f"[t] from-prefix {prefix}:{own}:/usr/bin:/bin\n" in capfd.readouterr().out


# --- readiness (si#934): `ready: { http: <url> }`, once after start, within the kernel's default budget ------

def _free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def _http_server(name: str, directory: Path, port: int, ready: str | None) -> Server:
    """A real HTTP server, `python -m http.server`, serving `directory`."""
    return Server(name=name, argv=(sys.executable, "-m", "http.server", "--bind", "127.0.0.1",
                                   "--directory", str(directory), str(port)),
                  cwd=".", port=port, env={}, passed=(), prepare=(), ready=ready)


def test_the_kernel_default_budget_is_named() -> None:
    # biz-cockpit's first start measured ~38 s (PR #929): the default leaves it room.
    assert devservers.READY_WITHIN_S == 60.0


def test_a_server_whose_readiness_url_fails_ends_the_group_rc_1(tmp_path: Path,
                                                                capfd: pytest.CaptureFixture[str]) -> None:
    # The defect's shape: the process is alive and listening, and the readiness path does not answer 200
    # (here 404 from a real http.server; biz-cockpit's was a 500 behind a live reloader).
    served = tmp_path / "served"
    served.mkdir()
    port = _free_port()
    url = f"http://127.0.0.1:{port}/health"
    pid = tmp_path / "other.pid"
    start = time.monotonic()
    ending = run_group([
        _http_server("backend", served, port, url),
        _py("other", f"import os, time; open({str(pid)!r}, 'w').write(str(os.getpid())); time.sleep(60)"),
    ], tmp_path, tmp_path / "bin", grace_s=1.0, ready_within_s=2.0)
    assert time.monotonic() - start < 15
    assert ending.server == "backend" and ending.rc == 1
    assert ending.why.startswith(f"backend did not become ready within 2 s at {url}; the last probe said ")
    assert "404" in ending.why
    assert _gone(int(pid.read_text()))
    captured = capfd.readouterr()
    err = captured.err
    assert captured.out.count("other: no readiness check") == 1
    last = err.strip().splitlines()[-1]
    assert "backend did not become ready within 2 s" in last
    assert "so backend and other were ended (rc 1)" in last
    with socket.socket() as again:  # the not-ready server was stopped: nothing listens (TIME_WAIT allowed)
        again.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        again.bind(("127.0.0.1", port))


def test_a_ready_server_is_said_and_the_group_runs_on(tmp_path: Path,
                                                      capfd: pytest.CaptureFixture[str]) -> None:
    served = tmp_path / "served"
    served.mkdir()
    (served / "health").write_text("ok")
    port = _free_port()
    url = f"http://127.0.0.1:{port}/health"
    ending = run_group([
        _http_server("backend", served, port, url),
        _py("frontend", f"""
            import sys, time, urllib.request
            deadline = time.monotonic() + 20
            while time.monotonic() < deadline:
                try:
                    urllib.request.urlopen({url!r}, timeout=1); break
                except OSError: time.sleep(0.05)
            time.sleep(1.5)
            sys.exit(3)
        """),
    ], tmp_path, tmp_path / "bin", grace_s=1.0, ready_within_s=10.0)
    assert ending == Ending("frontend", 3, "frontend exited with rc 3")
    out = capfd.readouterr().out
    assert f"backend: ready at {url}" in out
    assert out.count("frontend: no readiness check") == 1


def test_a_server_that_dies_while_awaited_ends_the_run_at_once(tmp_path: Path,
                                                               capfd: pytest.CaptureFixture[str]) -> None:
    # The wait is not a blind minute: a server that ends during it ends the run as it would have anyway,
    # and its output is pumped meanwhile.
    port = _free_port()
    dying = _py("backend", "import time, sys; print('dying', flush=True); time.sleep(0.5); sys.exit(5)")
    start = time.monotonic()
    ending = run_group([replace(dying, ready=f"http://127.0.0.1:{port}/health")],
                       tmp_path, tmp_path / "bin", grace_s=0.5, ready_within_s=30.0)
    assert time.monotonic() - start < 10
    assert ending == Ending("backend", 5, "backend exited with rc 5")
    assert "[backend] dying\n" in capfd.readouterr().out


_READY_DRIVER = """
import socket, sys
from pathlib import Path
from simplon.tasks.devservers import Server, run_group
tmp = Path(sys.argv[1])
with socket.socket() as s:
    s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]
code = "import os, sys, time; open(sys.argv[1], 'w').write(str(os.getpid())); time.sleep(60)"
server = Server(name="a", argv=(sys.executable, "-c", code, str(tmp / "a.pid")), cwd=".", port=None, env={},
                passed=(), prepare=(), ready=f"http://127.0.0.1:{port}/health")
ending = run_group([server], tmp, tmp / "bin", grace_s=1.0, ready_within_s=60.0)
print("ENDING", ending.server, ending.rc, ending.why, flush=True)
sys.exit(ending.rc)
"""


def test_ctrl_c_during_the_readiness_wait_is_130(tmp_path: Path) -> None:
    driver = tmp_path / "driver.py"
    driver.write_text(_READY_DRIVER)
    src = Path(__file__).resolve().parents[1]
    env = {**os.environ, "PYTHONPATH": f"{src}{os.pathsep}{os.environ.get('PYTHONPATH', '')}"}
    proc = subprocess.Popen([sys.executable, str(driver), str(tmp_path)], env=env,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        pid = int(_wait_for(tmp_path / "a.pid"))
        time.sleep(0.3)  # inside the readiness wait: the URL never answers and the budget is a minute
        start = time.monotonic()
        proc.send_signal(signal.SIGINT)
        out, err = proc.communicate(timeout=10)
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
    assert time.monotonic() - start < 8
    assert proc.returncode == 130, (out, err)
    assert "ENDING None 130 Ctrl-C" in out
    assert _gone(pid)


def test_readiness_uses_the_shared_prober_with_the_kernel_default(tmp_path: Path,
                                                                  monkeypatch: pytest.MonkeyPatch,
                                                                  capfd: pytest.CaptureFixture[str]) -> None:
    # A fake for the one seam: the body hands `kernel.waits.await_http` the kernel's budget, and its last
    # probe result is what the run names.
    ctx = _product(tmp_path, monkeypatch)
    _no_ports_freed(monkeypatch)
    calls: list[tuple[str, float]] = []

    def await_http(url: str, *, budget_s: float, **_kw: object) -> tuple[bool, str]:
        calls.append((url, budget_s))
        return False, "HTTP 500"

    monkeypatch.setattr(devservers.waits, "await_http", await_http)
    rc = devservers.dev_servers(ctx, {
        "backend": {"argv": _code("import time; time.sleep(30)"),
                    "ready": {"http": "http://localhost:8000/health"}},
        "frontend": {"argv": _code("import time; time.sleep(30)")},
    })
    assert rc == 1
    assert [url for url, _ in calls] == ["http://localhost:8000/health"]
    assert devservers.READY_WITHIN_S - 5 < calls[0][1] <= devservers.READY_WITHIN_S
    captured = capfd.readouterr()
    err = captured.err
    assert captured.out.count("frontend: no readiness check") == 1
    last = err.strip().splitlines()[-1]
    assert ("dev servers stopped: backend did not become ready within 60 s at http://localhost:8000/health; "
            "the last probe said HTTP 500, so backend and frontend were ended (rc 1)") in last


def test_every_ready_server_shares_one_deadline(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # One budget after the start, not one per server: the time the first knock took comes out of the
    # second's budget, so the whole wait stays within `ready_within_s`.
    calls: list[tuple[str, float]] = []

    def await_http(url: str, *, budget_s: float, **_kw: object) -> tuple[bool, str]:
        calls.append((url, budget_s))
        time.sleep(1.0)
        return True, "ok"

    monkeypatch.setattr(devservers.waits, "await_http", await_http)
    servers = [Server(name=name, argv=tuple(_code("import time; time.sleep(30)")), cwd=".", port=None, env={},
                      passed=(), prepare=(), ready=f"http://localhost/{name}") for name in ("a", "b")]
    await_ready = devservers._await_ready

    def then_end(*args: Any, **kwargs: Any) -> Ending:
        # `_await_ready`, then an ending, so the group does not run on for the servers' 30 s.
        return await_ready(*args, **kwargs) or Ending("a", 1, "test over")

    with monkeypatch.context() as m:
        m.setattr(devservers, "_await_ready", then_end)
        run_group(servers, tmp_path, tmp_path, grace_s=0.5, ready_within_s=10.0)
    assert [url for url, _ in calls] == ["http://localhost/a", "http://localhost/b"]
    assert calls[0][1] <= 10.0
    assert calls[1][1] <= 10.0 - 1.0


def test_a_prepare_is_not_asked_for_readiness(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                              capfd: pytest.CaptureFixture[str]) -> None:
    ctx = _product(tmp_path, monkeypatch)
    _no_ports_freed(monkeypatch)
    rc = devservers.dev_servers(ctx, {"web": {"argv": _code("raise SystemExit(4)"), "prepare": _code("pass")}})
    assert rc == 4
    out = capfd.readouterr().out
    assert "web prepare: no readiness check" not in out
    assert out.count("web: no readiness check") == 1
