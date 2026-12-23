"""si#1302: on Windows the limit ends everything a child started, and no drain waits for a pipe's reader.

TWO HALVES, KEPT APART. The tests under `on_windows` run the real thing and are skipped on every other system. This
kernel's own CI has no Windows cell, so they were run by hand on a hosted Windows runner (the pull request of si#1302
names the runs) and a change to the job object has to be measured there again. The rest runs here: what the job is
asked and when, against a stand-in, and the bounded drain against the reader-thread pattern `communicate` has on
Windows, with real processes. The stand-in confirms only that the kernel asks, never that Windows does it.

THE LIMIT DURING A LONG WRITE (si#1305) is asked of both: the same tests run against the real `communicate` on Windows
(its pull request names the runs) and, elsewhere, against a copy of it that writes the input first.
"""
from __future__ import annotations

import contextlib
import ctypes
import errno
import os
import signal
import subprocess
import sys
import textwrap
import threading
import time

import pytest

from simplon.kernel import run as run_module
from simplon.kernel.run import run, run_stream

on_windows = pytest.mark.skipif(os.name != "nt", reason="the job object is Windows'; run by hand on a Windows runner")
on_posix = pytest.mark.skipif(os.name != "posix", reason="stages Windows' behaviour with POSIX processes")

#: How long the process under a child lives: far past every limit here, and it ends by itself if a test is red.
SURVIVES = 25

#: The child: starts the process that holds its output, writes that one's pid, says a word, then waits or ends.
CHILD = textwrap.dedent("""
    import subprocess, sys, time
    kind, pidfile = sys.argv[1:]
    quiet = dict(stdin=-3, stdout=-3, stderr=-3) if kind == "background" else {}
    if kind == "between":
        middle = "import subprocess, sys; p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(%d)'])"
        middle += "; open(sys.argv[1], 'w').write(str(p.pid))"
        subprocess.run([sys.executable, "-c", middle, pidfile])
    else:
        flags = 0x01000000 if kind == "leaves" else 0      # CREATE_BREAKAWAY_FROM_JOB
        p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(%d)"], creationflags=flags, **quiet)
        open(pidfile, "w").write(str(p.pid))
    print("a word", flush=True)
    if kind in ("running", "between", "leaves"):
        time.sleep(%d)
""") % (SURVIVES, SURVIVES, SURVIVES)


def _child(kind: str, pidfile) -> list[str]:
    return [sys.executable, "-c", CHILD, kind, str(pidfile)]


def _alive(pid: int) -> bool:
    if sys.platform != "win32":
        from procalive import alive
        return alive(pid)
    api = ctypes.WinDLL("kernel32")
    api.OpenProcess.restype = ctypes.c_void_p
    api.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
    api.CloseHandle.argtypes = [ctypes.c_void_p]
    handle = api.OpenProcess(0x00100000, False, pid)      # SYNCHRONIZE
    if not handle:
        return False
    try:
        return api.WaitForSingleObject(handle, 0) == 0x102     # WAIT_TIMEOUT: not ended
    finally:
        api.CloseHandle(handle)


def _gone(pidfile, seconds: float = 3) -> bool:
    pid = int(pidfile.read_text())
    deadline = time.monotonic() + seconds
    while _alive(pid):
        if time.monotonic() > deadline:
            return False
        time.sleep(0.05)
    return True


@pytest.fixture
def pidfile(tmp_path):
    path = tmp_path / "pid"
    yield path
    if path.exists() and _alive(int(path.read_text())):
        os.kill(int(path.read_text()), getattr(signal, "SIGKILL", signal.SIGTERM))


# --- the real thing, on Windows -----------------------------------------------------------------------------

@on_windows
@pytest.mark.parametrize("capture", [True, False])
@pytest.mark.parametrize("kind", ["running", "between"])
def test_the_limit_ends_what_the_child_started(pidfile, kind, capture):
    # act
    started = time.monotonic()
    res = run(_child(kind, pidfile), timeout=4, capture=capture)

    # assert
    assert time.monotonic() - started < 8
    assert res.timed_out and not res.ok
    assert res.out.strip() == ("a word" if capture else ""), "what the child had said is kept"
    assert "still" not in res.err
    assert _gone(pidfile)


@on_windows
def test_the_limit_ends_a_process_whose_parent_has_already_exited(pidfile):
    # act: the child is long gone, and what it started still holds the output
    started = time.monotonic()
    res = run(_child("ended", pidfile), timeout=4)

    # assert
    assert time.monotonic() - started < 8
    assert res.timed_out and not res.ok and res.out.strip() == "a word"
    assert _gone(pidfile)


@on_windows
@pytest.mark.parametrize("kind", ["running", "ended"])
def test_an_abandoned_stream_ends_what_the_child_started(pidfile, kind):
    # arrange
    def on_line(line: str) -> None:
        time.sleep(1)
        raise RuntimeError("abandoned")

    # act
    started = time.monotonic()
    with pytest.raises(RuntimeError, match="abandoned"):
        run_stream(_child(kind, pidfile), on_line)

    # assert
    assert time.monotonic() - started < 6
    assert _gone(pidfile)


@on_windows
def test_a_background_process_of_a_finished_child_is_left_alone(pidfile):
    # act
    res = run(_child("background", pidfile), timeout=20)

    # assert: closing the job is not a kill
    assert res.ok
    time.sleep(1)
    assert _alive(int(pidfile.read_text()))


@on_windows
def test_a_process_that_leaves_the_job_is_not_reached_and_the_call_says_so(pidfile, monkeypatch):
    # act
    monkeypatch.setattr(run_module, "_UNWIND_GRACE", 1.0)
    started = time.monotonic()
    res = run(_child("leaves", pidfile), timeout=4)

    # assert: its start did not fail, and the drain is what brought us back
    assert time.monotonic() - started < 8
    assert res.timed_out and "still held its output and was left running" in res.err
    assert _alive(int(pidfile.read_text()))


@on_windows
@pytest.mark.parametrize("stream", [False, True])
def test_without_a_job_the_call_still_returns_and_says_so(pidfile, monkeypatch, capsys, stream):
    # arrange: Windows gave no job, so what the child started survives and keeps the pipe
    class Refused(run_module._Job):
        def __init__(self):
            self._handle, self.why = None, "refused"
    monkeypatch.setattr(run_module, "_job", Refused)
    monkeypatch.setattr(run_module, "_UNWIND_GRACE", 1.0)

    def on_line(line: str) -> None:
        raise RuntimeError("abandoned")

    # act
    started = time.monotonic()
    if stream:
        with pytest.raises(RuntimeError, match="abandoned"):
            run_stream(_child("running", pidfile), on_line)
        assert "still held its output" in (out := capsys.readouterr().out) and "refused" in out
    else:
        res = run(_child("running", pidfile), timeout=4)
        assert res.timed_out and "still held its output" in res.err and "refused" in res.err

    # assert: bounded, with the pipe still in somebody's hand
    assert time.monotonic() - started < 10
    assert _alive(int(pidfile.read_text()))


# --- what the kernel asks of the job, against a stand-in ----------------------------------------------------

class _FakeJob:
    """Ends the child as a job would, or refuses with `why`, and records what it was asked."""

    def __init__(self, refuses: str = "") -> None:
        self.refuses, self.why, self.asked = refuses, "", []

    def hold(self, proc: subprocess.Popen) -> None:
        self.proc = proc
        self.asked.append("hold")
        self.why = self.refuses

    def end(self) -> bool:
        self.asked.append("end")
        if not self.refuses:
            self.proc.kill()
        return not self.refuses

    def close(self) -> None:
        self.asked.append("close")


@pytest.fixture
def jobs(monkeypatch):
    made: list[_FakeJob] = []
    refuses = {"why": ""}

    def job():
        made.append(_FakeJob(refuses["why"]))
        return made[-1]

    monkeypatch.setattr(run_module, "_job", job)
    return made, refuses


@on_posix
def test_a_child_past_its_limit_is_ended_through_its_job(jobs):
    made, _ = jobs
    res = run(["sleep", "20"], timeout=0.2)
    assert res.timed_out and made[0].asked == ["hold", "end", "close"]
    assert "may still be running" not in res.err


@on_posix
def test_a_child_that_ends_by_itself_only_has_its_job_closed(jobs):
    made, _ = jobs
    assert run(["true"]).ok
    assert run_stream(["true"], lambda line: None) == 0
    assert [job.asked for job in made] == [["hold", "close"], ["hold", "close"]]


@on_posix
def test_a_job_windows_refused_kills_the_child_alone_and_says_so(jobs):
    # arrange
    made, refuses = jobs
    refuses["why"] = "[WinError 5] Access is denied"

    # act
    started = time.monotonic()
    res = run(["sleep", "20"], timeout=0.2)

    # assert
    assert time.monotonic() - started < 10 and res.timed_out
    assert "what it started may still be running, Windows gave no hold on it: [WinError 5] Access is denied" in res.err


@on_posix
def test_an_abandoned_stream_is_ended_through_its_job(jobs):
    made, _ = jobs

    def on_line(line: str) -> None:
        raise RuntimeError("abandoned")

    with pytest.raises(RuntimeError, match="abandoned"):
        run_stream(["sh", "-c", "echo x; exec sleep 20"], on_line)
    assert made[0].asked == ["hold", "end", "close"]


@on_posix
@pytest.mark.parametrize("start", [run, lambda argv: run_stream(argv, print)])
def test_a_child_that_never_started_leaves_no_job_open(jobs, start):
    made, _ = jobs
    with contextlib.suppress(OSError):
        start(["/nowhere/no-such-tool"])
    assert made[0].asked == ["close"]


@on_posix
def test_an_abandoned_stream_windows_gave_no_hold_on_says_what_may_still_run(jobs, capsys):
    # arrange
    _, refuses = jobs
    refuses["why"] = "[WinError 5] Access is denied"

    def on_line(line: str) -> None:
        raise RuntimeError("abandoned")

    # act
    with pytest.raises(RuntimeError, match="abandoned"):
        run_stream(["sh", "-c", "echo x; exec sleep 20"], on_line)

    # assert
    assert "`sh` was stopped; what it started may still be running, Windows gave no hold " \
           "on it: [WinError 5] Access is denied" in capsys.readouterr().out


@on_posix
def test_off_windows_there_is_no_job():
    assert run_module._job() is None


@pytest.mark.skipif(ctypes.sizeof(ctypes.c_void_p) != 8, reason="the size on a 64-bit Windows")
def test_the_limits_structure_has_the_size_windows_expects():
    # 144 bytes with DWORD = 4: SetInformationJobObject refuses any other length
    assert ctypes.sizeof(run_module._JobLimits) == 144
    assert run_module._JobLimits.flags.offset == 16


# --- the drain, bounded -------------------------------------------------------------------------------------

def _threaded_communicate(self, input=None, timeout=None):
    """`Popen._communicate` as CPython has it on Windows: one reader thread per pipe, kept across calls, and the whole
    input written before the limit is looked at."""
    if not hasattr(self, "_readers"):
        self._said = {}

        def read(name, pipe):
            self._said[name] = pipe.read()
            pipe.close()

        self._readers = [threading.Thread(target=read, args=(name, pipe), daemon=True)
                         for name, pipe in (("out", self.stdout), ("err", self.stderr)) if pipe is not None]
        for reader in self._readers:
            reader.start()
    if self.stdin:
        self._stdin_write(input)
    for reader in self._readers:
        reader.join(timeout)
        if reader.is_alive():
            raise subprocess.TimeoutExpired(self.args, timeout)
    self.wait(timeout)
    return self._said.get("out"), self._said.get("err")


@pytest.fixture
def shared_group(monkeypatch):
    """A child that keeps this process's group, so a kill reaches it alone, as it does on Windows without a job."""
    monkeypatch.setattr(run_module, "_has_terminal", lambda: True)
    monkeypatch.setattr(run_module, "_UNWIND_GRACE", 0.5)


@on_posix
def test_the_drain_does_not_wait_for_a_reader_a_survivor_keeps_busy(pidfile, monkeypatch, shared_group):
    # arrange: a pipe read by a thread, whose close waits for that read
    monkeypatch.setattr(run_module, "_CLOSE_WAITS_FOR_A_READER", True)
    monkeypatch.setattr(subprocess.Popen, "communicate", _threaded_communicate)

    # act
    started = time.monotonic()
    res = run(_child("running", pidfile), timeout=2)

    # assert: the survivor is still there, so nothing but the bound brought us back
    assert time.monotonic() - started < 10
    assert res.timed_out and "still held its output" in res.err
    assert _alive(int(pidfile.read_text()))


@on_posix
def test_an_abandoned_stream_leaves_a_pipe_still_being_read_to_its_pump(pidfile, monkeypatch, shared_group):
    # arrange
    monkeypatch.setattr(run_module, "_CLOSE_WAITS_FOR_A_READER", True)
    pipes = []
    real = subprocess.Popen

    def popen(*args, **kwargs):
        proc = real(*args, **kwargs)
        pipes.append(proc.stdout)
        return proc

    monkeypatch.setattr(subprocess, "Popen", popen)

    def on_line(line: str) -> None:
        raise RuntimeError("abandoned")

    # act
    with pytest.raises(RuntimeError, match="abandoned"):
        run_stream(_child("running", pidfile), on_line)

    # assert
    assert _alive(int(pidfile.read_text()))
    assert not pipes[0].closed, "closing it here is the wait without a limit on Windows"


@on_posix
def test_a_survivor_that_writes_after_the_pipe_was_closed_ends_the_pump_quietly(monkeypatch, shared_group, capsys):
    """Review of si#1302: the pump asks the pipe for its number before every read, and a closed one raises
    ValueError there, a traceback in the middle of somebody's output."""
    # arrange
    faults: list[object] = []
    monkeypatch.setattr(threading, "excepthook", faults.append)
    pumps: list[threading.Thread] = []
    before = set(threading.enumerate())

    def on_line(line: str) -> None:
        pumps.extend(t for t in threading.enumerate() if t not in before)
        raise RuntimeError("abandoned")

    # act: the grace is 0.5 s, and the survivor writes at 1.5 s
    with pytest.raises(RuntimeError, match="abandoned"):
        run_stream(["sh", "-c", "(sleep 1.5; echo late) & echo x; wait"], on_line)
    assert pumps and pumps[0].is_alive(), "the pump should still be in its read"
    pumps[0].join(10)

    # assert
    assert not pumps[0].is_alive() and faults == []
    assert "a process it started still held its output and was left running" in capsys.readouterr().out


@on_posix
def test_an_exception_out_of_a_run_says_what_it_left_running(pidfile, monkeypatch, shared_group, capsys):
    # arrange: an exception out of the wait that is neither the limit nor a stop, as a KeyboardInterrupt on Windows
    real = subprocess.Popen.communicate
    calls = []

    def communicate(self, input=None, timeout=None):
        calls.append(timeout)
        if len(calls) == 1:
            with contextlib.suppress(subprocess.TimeoutExpired):
                real(self, input, timeout=2)
            raise KeyboardInterrupt
        return real(self, input, timeout=timeout)

    monkeypatch.setattr(subprocess.Popen, "communicate", communicate)

    # act
    with pytest.raises(KeyboardInterrupt):
        run(_child("running", pidfile))

    # assert
    assert _alive(int(pidfile.read_text()))
    assert "was stopped; a process it started still held its output and was left running" in capsys.readouterr().out


@on_posix
@pytest.mark.parametrize("call", ["r.run({})", "r.run_stream({}, print)"], ids=["run", "run_stream"])
def test_a_stopped_run_does_not_wait_for_a_process_that_outlives_its_child(tmp_path, pidfile, call):
    """The same unbounded drain on every system: a stop, a child that ends on it, and one that holds the pipe."""
    # arrange: a kernel of its own, because the stop ends it
    script = tmp_path / "kernel.py"
    script.write_text(textwrap.dedent(f"""
        import sys
        from simplon.kernel import run as r
        r._has_terminal = lambda: True
        r._STOP_GRACE = r._UNWIND_GRACE = 0.5
        {call.format(repr(_child("running", pidfile)))}
    """))
    src = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(run_module.__file__))))
    kernel = subprocess.Popen([sys.executable, str(script)], env={**os.environ, "PYTHONPATH": src},
                              stdout=subprocess.PIPE, text=True)
    try:
        deadline = time.monotonic() + 15
        while not (pidfile.exists() and pidfile.read_text()):
            assert time.monotonic() < deadline
            time.sleep(0.05)

        # act
        kernel.send_signal(signal.SIGTERM)

        # assert: ended by the stop, while the survivor lives
        said, _ = kernel.communicate(timeout=8)
        assert kernel.returncode == -signal.SIGTERM
        assert _alive(int(pidfile.read_text()))
        assert "was stopped; a process it started still held its output and was left running" in said
    finally:
        kernel.kill()
        kernel.wait()


# --- the limit while the input is being written (si#1305) ---------------------------------------------------

#: More than any pipe takes at once, so the write waits for a reader.
LARGE = 200_000


@pytest.fixture
def written_first(monkeypatch):
    """Windows' own order, write then clock: the real one there, staged with real processes elsewhere."""
    if os.name != "nt":
        monkeypatch.setattr(run_module, "_LIMIT_STARTS_AFTER_THE_WRITE", True)
        monkeypatch.setattr(subprocess.Popen, "communicate", _threaded_communicate)


@pytest.mark.parametrize("capture", [True, False])
def test_the_limit_holds_for_a_child_that_never_reads_a_large_input(written_first, capture):
    # act
    started = time.monotonic()
    res = run([sys.executable, "-c", f"import time; print('a word', flush=True); time.sleep({SURVIVES})"],
              input_text="x" * LARGE, timeout=4, capture=capture)

    # assert
    assert time.monotonic() - started < 9
    assert res.timed_out and not res.ok
    assert res.out.strip() == ("a word" if capture else "")


@pytest.mark.parametrize("timeout", [None, 60])
def test_a_large_input_arrives_whole_with_and_without_a_limit(written_first, timeout):
    # act: more output than a pipe takes as well, so both directions have to move at once
    text = "line \u00e9\n" * LARGE
    res = run([sys.executable, "-c", "import sys; sys.stdout.buffer.write(sys.stdin.buffer.read())"],
              input_text=text, timeout=timeout)

    # assert
    assert res.ok, res.err
    assert res.out == text


def test_a_child_that_ends_without_reading_its_input_is_no_failure(written_first):
    res = run([sys.executable, "-c", "raise SystemExit(3)"], input_text="x" * LARGE, timeout=20)
    assert (res.rc, res.err, res.timed_out) == (3, "", False)


def test_the_call_waits_for_the_input_a_process_behind_the_child_still_reads(written_first, tmp_path):
    # arrange: the child ends at once, and what it started reads its input a second later
    read = tmp_path / "read"
    late = "import sys, time; time.sleep(1); n = len(sys.stdin.read()); open(sys.argv[1], 'w').write(str(n))"
    child = ("import subprocess, sys; "
             f"subprocess.Popen([sys.executable, '-c', {late!r}, sys.argv[1]], stdout=-3, stderr=-3)")

    # act
    res = run([sys.executable, "-c", child, str(read)], input_text="x" * LARGE, timeout=20)

    # assert: nothing was cut off, and nobody is still writing
    assert res.ok, res.err
    assert "run stdin" not in [thread.name for thread in threading.enumerate()]
    deadline = time.monotonic() + 10
    while not (read.exists() and read.read_text()):
        assert time.monotonic() < deadline
        time.sleep(0.05)
    assert read.read_text() == str(LARGE)


def test_an_input_that_could_not_be_written_is_raised_and_not_a_limit(written_first, monkeypatch):
    # arrange: neither of the two ways a child stops reading
    real = subprocess.Popen

    class Unwritable:
        def write(self, text):
            raise OSError(errno.EIO, "simulated")

        def close(self):
            pass

    def popen(*args, **kwargs):
        proc = real(*args, **kwargs)
        proc.stdin.close()
        proc.stdin = Unwritable()
        return proc

    monkeypatch.setattr(subprocess, "Popen", popen)

    # act / assert
    with pytest.raises(OSError, match="simulated"):
        run([sys.executable, "-c", "import time; time.sleep(20)"], input_text="x", timeout=1)


@on_windows
def test_a_process_that_outlives_the_limit_holding_the_input_holds_neither_the_call_nor_the_exit(tmp_path, pidfile):
    # arrange: an interpreter of its own, because its end with a write still waiting is half of the question
    script = tmp_path / "kernel.py"
    script.write_text(textwrap.dedent(f"""
        from simplon.kernel import run as r
        r._UNWIND_GRACE = 1.0
        res = r.run({_child("leaves", pidfile)!r}, input_text="x" * {LARGE}, timeout=4)
        print(res.timed_out, res.err)
    """), encoding="utf-8")

    # act
    started = time.monotonic()
    kernel = subprocess.run([sys.executable, str(script)], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)

    # assert
    assert time.monotonic() - started < 12
    assert kernel.returncode == 0, kernel.stderr
    assert kernel.stdout.startswith("True ") and "still held its output and was left running" in kernel.stdout
    assert _alive(int(pidfile.read_text()))
