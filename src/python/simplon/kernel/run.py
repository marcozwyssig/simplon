"""The single subprocess seam for the *ctl orchestrators. Every external call (docker, colima,
containerlab, curl, git) goes through `run()`, which returns the REAL exit code instead of relying on
bash's implicit `$?`/`&&` chaining - the class of footgun (#95: `modprobe` without `-a` returning rc 0)
that motivated netctl #102. It also gives the Textual TUI one place to stream per-step output from.

WHEN TO CAPTURE, decided once here rather than per call site (si#143).

    Capture (`run`, the default) when the CALLER INSPECTS the output and reports its own verdict.
    Do not capture (`stream`) when the step's whole content is a transfer somebody is waiting on.

The second half is the one that goes wrong quietly, because capturing never fails - it only makes a
long step silent, and silence looks the same as speed until somebody is four minutes into it wondering
whether the process is alive. An upload by a tool is `oras push`, `gh release upload` or
`docker push`, so the tool's own reporting is the ONLY thing there is, and capturing it leaves the
user with nothing while the tool talks to a string.

There is a second reason, and it is the one that rules out the clever middle - `run_stream` below, which
looks like it would give live output AND a captured reason. It gives neither, measured on one child
that prints `a  17%\r` and then `b 100%\n`:

    run_stream   the child reports PIPE, and the caller receives ['a  17%', 'b 100%']
    stream       the child reports TTY,  and the caller receives b'a  17%\rb 100%\n'

Two things go at once. A repaint ends a SEGMENT, so a bar arrives as a page of lines - si#144 measured
405 carriage returns in one `git clone --progress` coming out as 412 of them. And the child is looking
at a pipe, which is what every tool that renders progress checks before deciding whether to render any;
`gh` writes nothing at all to one. `capture=False` inherits the real descriptors, and that is the only
arrangement in which the tool is even asked.

The two halves sit four lines apart in `simplon/tasks/asset.py`, which is where the rule is easiest to
read. `gh release create` is captured, because `_already_there()` reads "already exists" out of the text
to tell a lost race from a real failure - a verdict nothing else can reach. `gh release upload` is not,
because nobody reads its text and everybody waits for its bytes. A failure there says the rc and points
at the output directly above it, the way `tasks/image.py` and `tasks/nuget.py` already do; quoting text
the kernel no longer holds would be the trade this rule exists to avoid, one silence for another.
"""
from __future__ import annotations

import codecs
import contextlib
import ctypes
import errno
import os
import queue
import re
import signal
import subprocess
import sys
import threading
import time
from ctypes import wintypes
from dataclasses import dataclass
from types import FrameType
from typing import Any, Callable, Iterator, Mapping

from simplon.kernel import log, secrets

#: How long the reader waits for a line to FINISH before handing over what it already has.
#:
#: The measurement that chose it (si#144), on `./simplon.sh test all` - this kernel's own longest step.
#: pytest writes one dot per test and flushes it, and the line completes every 72 tests, so the child's
#: 2865 writes reached `on_line` as 126 lines and a byte waited up to 11.37s. With this flush the worst
#: wait is 1.50s and the mean falls from 0.203s to 0.032s. The price is paid in the step log, in lines
#: the child did not end itself: 126 -> 190 for that step. 0.05s buys 0.65s worst for 210 lines, 0.20s
#: gives 1.76s for 159. This is the knee.
LIVE_FLUSH = 0.1

#: A line break as a WRITER makes one: CRLF FIRST, so a Windows ending is one break rather than a break
#: and an empty line. A bare `\r` is a repaint, and it ends a segment for the same reason a newline
#: does - what came before it is finished text a reader can see.
#:
#: PUBLIC because there are now two readers of it (si#174). `run_stream` segments what a CHILD wrote into
#: a pipe; `simplon.kernel.steps.capturing` segments what an IN-PROCESS body wrote to `sys.stdout`.
#: The rule is the same rule and a second spelling of it is how one run's two artefacts come to disagree
#: about where a line ended.
LINE_BREAK = re.compile(r"\r\n|\r|\n")

#: The reader thread's name. Named rather than anonymous so a test can make `os.read` fail for THIS
#: thread and no other - patching it globally in a test process breaks whatever else is reading a pipe.
_PUMP_THREAD = "run_stream"

#: How long the unwind waits for the reader thread after killing the child. Only the exception path ever
#: waits at all; see `run_stream`'s `finally`.
_UNWIND_GRACE = 5.0

#: Whether closing a pipe waits for a thread that is reading it (si#1302). On Windows `communicate` reads each
#: pipe in a thread, and closing under a read in progress, there or under `run_stream`'s pump, returned only when
#: the read did. Measured on a hosted runner (run 51139503306): a 5 s limit returned after 60 s, when the process
#: holding the pipe ended by itself. So a pipe still being read is left to its reader there, which lets go of it
#: when the read ends. On POSIX `communicate` reads in the calling thread and a close is at once.
_CLOSE_WAITS_FOR_A_READER = os.name == "nt"

#: Whether `communicate` writes the whole input before it looks at the limit (si#1305), as CPython does on Windows. On
#: POSIX it writes under the same `select` that watches the clock.
_LIMIT_STARTS_AFTER_THE_WRITE = os.name == "nt"

#: The stop signals `run` and `run_stream` hand on to their child (si#649, si#1310).
#: SIGHUP is the terminal going away, an SSH session that closed under a release. `nohup` ignores it, and a signal this
#: process ignores is left ignored (`_Stops.install`). Windows has none.
_STOPS = ("SIGINT", "SIGTERM", "SIGHUP")

#: How long both wait, after the first stop signal, for the child they handed the stop to - then they kill
#: the child themselves. Bounded because a run that hangs is neither green nor red. Under 10 s because that is
#: when a GitHub runner's cancel ends with SIGKILL (actions/runner `ProcessInvoker`: SIGINT, 7.5 s,
#: SIGTERM, 2.5 s, then kill) and a kernel killed while it waits would leave the orphan this exists against.
#: The drain after that kill (`_UNWIND_GRACE`) can pass the 10 s: it waits only where something the child started
#: still holds its output, the child itself is dead by then, and what a runner's SIGKILL cuts off is the line
#: that names the survivor.
_STOP_GRACE = 9.0

#: The rc of a child that never started (si#653): the shell's "command not found". Only a number for a
#: caller that prints rc; `Result.not_started` is the answer, and `ok` is false either way.
NOT_STARTED_RC = 127


class _Stopped(BaseException):
    """Raised by `run`'s handler on the FIRST stop signal, only to leave the unbounded wait for a bounded one."""

    def __init__(self, signum: int) -> None:
        super().__init__(signum)
        self.signum = signum


class _Stops:
    """The stop signals of one running child: handed on to it, and delivered HERE once it has ended (si#649).

    Shared by `run` and `run_stream` (si#1310), whose waits differ. `run` waits inside `communicate`, which nothing
    but an exception leaves, so there the first signal raises `_Stopped` while `waiting` holds. `run_stream` never
    waits longer than its flush, and it looks at `received` instead: an exception could fall between taking a chunk
    of output and showing it, or into the middle of the caller's `on_line`.

    Only on POSIX and on the main thread, the one place Python lets a handler be installed. Elsewhere `install` does
    nothing, `received` stays empty, and a stop ends this process without reaching the child.

    INSTALLED BEFORE THE CHILD STARTS (si#1330). `install` used to follow the start, and a stop between the two ended
    this process by the signal's default action with the child just started and left running: seen once in CI, and
    every time when staged there. A stop that comes before `hand_to` names the child is kept and handed on by it.
    """

    def __init__(self, group: bool, *, waiting: bool) -> None:
        self.received: list[int] = []
        self.waiting = False                    # not before there is a child to wait for
        self._raises, self._group = waiting, group
        self._proc: subprocess.Popen | None = None
        self._early: list[int] = []             # what came before there was a child
        self._previous: dict[int, Callable[[int, FrameType | None], Any] | int | signal.Handlers] = {}

    def install(self) -> None:
        if os.name != "posix" or threading.current_thread() is not threading.main_thread():
            return
        for s in [getattr(signal, name) for name in _STOPS if hasattr(signal, name)]:
            # A signal this process IGNORES stays ignored and is not handed on: whoever set that meant it.
            # One whose handler was not set from Python (`None`) cannot be put back, so it is left alone.
            handler = signal.getsignal(s)
            if handler is not None and handler != signal.SIG_IGN:
                self._previous[s] = handler
                signal.signal(s, self._hand_on)

    def hand_to(self, proc: subprocess.Popen) -> None:
        """Name the child, hand it what came while it started, and raise `_Stopped` for that where `run` waits."""
        self._proc = proc                       # from here on `_hand_on` reaches it, and `_early` is complete
        for signum in self._early:
            # A terminal's Ctrl-C too: it may have come before there was a child for the terminal to send it to.
            _signal(proc, signum, self._group)
        self.waiting = self._raises
        if self.waiting and self.received:
            raise _Stopped(self.received[0])

    def _hand_on(self, signum: int, frame: object) -> None:
        if self._proc is None:
            self._early.append(signum)
        elif self._group or not (signum == signal.SIGINT and _terminal_sent_it()):
            _signal(self._proc, signum, self._group)
        self.received.append(signum)
        if len(self.received) == 1 and self.waiting:
            raise _Stopped(signum)              # out of the unbounded wait; later ones are only handed on

    def restore(self) -> None:
        for s, handler in self._previous.items():
            signal.signal(s, handler)

    def deliver(self) -> None:
        """The first stop, to the handler that was there before, which makes the caller's unwind its own."""
        if self.received:
            signal.raise_signal(self.received[0])


def _terminal_sent_it() -> bool:
    """True when this process is in the foreground group of a terminal it is attached to.

    Then a SIGINT is almost always a Ctrl-C, which the terminal sends to the whole group - the child, which
    shares it, already has its own. Handing it on a second time is not harmless: measured on pytest, a
    second SIGINT 1 to 100 ms after the first ends it BY the signal (rc -2) instead of as interrupted (rc 2),
    in the middle of the teardown the first one started.
    """
    for fd in (0, 1, 2):
        try:
            if os.tcgetpgrp(fd) == os.getpgrp():
                return True
        except OSError:
            continue
    return False


def _has_terminal() -> bool:
    """True when this process has a controlling terminal, which is the only thing a child could prompt on."""
    try:
        fd = os.open("/dev/tty", os.O_RDWR | os.O_NOCTTY)
    except OSError:
        return False
    os.close(fd)
    return True


def _own_group(terminal: bool) -> bool:
    """Whether a child starts in a process group of its own (si#739, decided by Marco 2026-11-18).

    ONLY A CHILD THAT NEEDS NO TERMINAL. A killed child leaves behind what it started: measured, a
    `git ls-remote` against a remote that never answers is three processes, and killing `git` left
    `git remote-http` and `git-remote-http` alive, reparented to init, for as long as the remote held the
    connection (past 600 s against a silent one, 136 s against an unroutable address). In a group of its
    own the whole tree is killed at once (`killpg`), and nothing was left a second later.

    The price is the terminal, measured on a real pty: a child in its own group does NOT get the Ctrl-C
    typed there (only the foreground group does), and a child that reads the terminal is STOPPED (SIGTTIN,
    state T) until its limit. So the group is chosen only where neither can matter, by a test that is sure
    rather than a guess: the caller declares `terminal=False`, or this process has no controlling terminal
    at all, and then no child can use one. Everything else - sudo, `gh auth refresh`, Homebrew's prompt -
    keeps the shared group it always had. Never on Windows, which has no groups and gets a job object
    instead (`_Job`), whatever `terminal` says. Who declares, and why each caller that does reads no terminal,
    is si#760 (`tests/test_terminal_declarations.py`): git's remote operations among them,
    which ask for no credential (`GIT_TERMINAL_PROMPT=0`).
    """
    return os.name == "posix" and (not terminal or not _has_terminal())


def _signal(proc: subprocess.Popen, signum: int, group: bool) -> None:
    """`signum` to the child, and to everything it started when it leads a group of its own."""
    if group:
        try:
            os.killpg(proc.pid, signum)
        except (ProcessLookupError, PermissionError):
            pass                                # the whole group has already ended
    proc.send_signal(signum)                    # a no-op once the child has been reaped


class _Job:
    """The Windows job object a child runs in, so that a kill reaches everything it started (si#1302).

    WHY A JOB AND NOT `taskkill /T`, measured on a hosted Windows Server 2025 runner (run 51139503306), a child
    and the 60 s process it started:

        the child is still running             taskkill ends both                 the job ends both
        the child has already exited          "process not found", survivor      the job ends it
        a program between them has exited     the child only, survivor           the job ends it

    `taskkill` walks the parent ids of what is alive at that moment, so one ended link hides everything below
    it. A process belongs to its job whoever started it and whoever has ended since.

    MADE BEFORE THE START AND ASSIGNED RIGHT AFTER IT, because `Popen` offers no way to start a child inside one.
    What a child started before the assignment would be missed; in 40 of 40 starts of `cmd /c ping` the ping was in
    the job (run 51143964761), the assignment taking at most 0.06 ms.

    A CHILD THAT IS NOT KILLED IS LEFT ALONE. The job does not end its processes when its handle closes, so what a
    finished child left running in the background keeps running, as before (measured).

    A PROCESS THAT ASKS TO LEAVE MAY (`CREATE_BREAKAWAY_FROM_JOB`), and is then not reached: on a machine where
    nothing else holds the kernel in a job, a job without that permission would make such a start fail that works
    today. The price, measured (run 51140652936): on the runner, whose own job refused the breakaway before, it now
    succeeds, and the process outlives the limit. The call still returns, bounded by the drain (10 s for a 5 s
    limit), and a captured one says a process was left running; an uncaptured one cannot see it.

    WHAT NO TREE KILL REACHES: work a service does on the child's behalf. `msiexec` hands an installation to the
    Windows Installer service, which goes on after `msiexec` was ended (si#547; not measured here), and a process
    started through WMI (`Win32_Process.Create`) is started by the WMI
    service, not by the child (measured, run 51143964761: it outlived the limit).
    """

    def __init__(self) -> None:
        self._handle: int | None = None
        #: Why this job does not hold the child: the OS's own words, or "" when it does.
        self.why = ""
        if sys.platform == "win32":
            self._api = _job_api()
            self._handle = self._api.CreateJobObjectW(None, None)
            limits = _JobLimits(flags=_BREAKAWAY_OK)
            if not (self._handle
                    and self._api.SetInformationJobObject(self._handle, _EXTENDED_LIMITS, ctypes.byref(limits),
                                                          ctypes.sizeof(limits))):
                self.why = str(ctypes.WinError(ctypes.get_last_error()))

    def hold(self, proc: subprocess.Popen) -> None:
        """Take the just-started child in, and with it everything it starts from here on."""
        if sys.platform == "win32" and not self.why:
            if not self._api.AssignProcessToJobObject(self._handle, int(proc._handle)):
                self.why = str(ctypes.WinError(ctypes.get_last_error()))

    def end(self) -> bool:
        """End every process in the job. False when the job does not hold the child or Windows refused."""
        if sys.platform == "win32" and not self.why:
            if self._api.TerminateJobObject(self._handle, 1):      # 1 is what `Popen.kill` gives there
                return True
            self.why = str(ctypes.WinError(ctypes.get_last_error()))
        return False

    def close(self) -> None:
        if sys.platform == "win32" and self._handle:
            self._api.CloseHandle(self._handle)
            self._handle = None


#: `JobObjectExtendedLimitInformation`, and the one flag set in it: `JOB_OBJECT_LIMIT_BREAKAWAY_OK`.
_EXTENDED_LIMITS = 9
_BREAKAWAY_OK = 0x800


class _JobLimits(ctypes.Structure):
    """`JOBOBJECT_EXTENDED_LIMIT_INFORMATION`, of which only `flags` is ever set."""

    _fields_ = [("process_time", ctypes.c_int64), ("job_time", ctypes.c_int64), ("flags", ctypes.c_uint32),
                ("working_set", ctypes.c_size_t * 2), ("processes", ctypes.c_uint32),
                ("affinity", ctypes.c_size_t), ("priority", ctypes.c_uint32), ("scheduling", ctypes.c_uint32),
                ("io", ctypes.c_uint64 * 6), ("memory", ctypes.c_size_t * 4)]


if sys.platform == "win32":
    def _job_api() -> ctypes.WinDLL:
        """kernel32 with the signatures the job needs: undeclared, a handle would be cut to 32 bits."""
        api = ctypes.WinDLL("kernel32", use_last_error=True)
        api.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
        api.CreateJobObjectW.restype = wintypes.HANDLE
        api.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
        api.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
        api.TerminateJobObject.argtypes = [wintypes.HANDLE, wintypes.UINT]
        api.CloseHandle.argtypes = [wintypes.HANDLE]
        return api


def _job() -> _Job | None:
    """The job a child about to start will run in on Windows; None elsewhere, where the group is the tree."""
    return _Job() if os.name == "nt" else None


def _left_running(held: bool, job: _Job | None) -> str:
    """What is known to have outlived a killed child, as the end of a sentence about it; "" when nothing is."""
    said = "; a process it started still held its output and was left running" if held else ""
    if job is not None and job.why:
        said += f"; what it started may still be running, Windows gave no hold on it: {job.why}"
    return said


def _say_left_running(argv: list[str], held: bool, job: _Job | None) -> None:
    """The same, said where no `Result` carries it: a stopped or an abandoned run (si#1302)."""
    left = _left_running(held, job)
    if left:
        _say(f"`{shown(argv)}` was stopped{left}")


def _say_stopping(argv: list[str]) -> None:
    """Why nothing seems to happen after a stop. Said by the wait, never by the signal handler, which may have
    interrupted a print."""
    _say(f"stopping `{shown(argv)}`, which has up to {_STOP_GRACE:g} s to end")


def _say(text: str) -> None:
    """A line that must not cost the kill or the stop's delivery: after a hangup the terminal takes no more output."""
    with contextlib.suppress(OSError):
        log.warn(text)


def _kill(proc: subprocess.Popen, group: bool, job: _Job | None) -> None:
    if job is not None and job.end():
        return
    if group:
        _signal(proc, signal.SIGKILL, group)
    else:
        proc.kill()


@dataclass(frozen=True)
class Result:
    """The outcome of one subprocess: the real return code and (optionally captured) streams.

    THREE WAYS A CHILD CAN FAIL, AND EACH HAS ITS OWN VALUE (si#653). It answered no (`rc` non-zero); it
    did not answer within its time limit and was killed (`timed_out`, `rc` is the killed child's); or it
    never started (`not_started` is why, the OS's own words, and `err` carries the same text so a caller
    that prints `err` says it). They used to travel on two channels, an rc and an exception, and every
    caller with a timeout re-implemented the catch that merged them. Not started is any `OSError` from
    the start, not only a missing binary: a binary on a `noexec` mount (`PermissionError`, measured on
    ghr-8, see `docker._daemon_reachable`) is the same answer to "did it run".
    """

    rc: int
    out: str
    err: str
    timed_out: bool = False
    not_started: str = ""

    @property
    def ok(self) -> bool:
        return self.rc == 0 and not self.timed_out and not self.not_started

    @property
    def answered(self) -> bool:
        """True when the command succeeded AND said something - si#274's seam.

        `ok` is not the same question, and the difference is this repository's recurring defect wearing a
        subprocess's clothes: a command that exits 0 and writes nothing has SUCCEEDED and has not
        ANSWERED. Every caller that goes on to use `out` as a value needs the second question, and two of
        them did not ask it. `git rev-parse --show-toplevel` answering nothing became `Path("")`, which
        IS `PosixPath('.')`, which resolves to the working directory - so a product tree was reported as
        living inside somebody else's checkout and its image was built with no VERSION at all, green.

        Measured twice on 2026-09-16 on a self-hosted runner, in two unrelated tests, an hour apart. Why
        git answered nothing is a separate question and is still open on si#274; that an empty answer must
        not be usable as an answer is not.

        WHITESPACE IS NOTHING. A command whose entire output is a newline said as little as one that wrote
        no bytes, and every caller here strips before using the value anyway.
        """
        return self.ok and bool(self.out.strip())


#: The variables that make a Python import from outside its own installation.
PYTHON_PATHS = ("PYTHONPATH", "PYTHONHOME")


def without_python_paths() -> dict[str, str]:
    """This process's environment without `PYTHON_PATHS`, with the user site off (PYTHONNOUSERSITE) and otherwise
    unchanged, for `run(..., inherit=False)`: what a built artifact is tested in (si#1304), so that it cannot import
    from the checkout, or from what the caller has installed for itself, what it does not hold."""
    return {**{name: value for name, value in os.environ.items() if name not in PYTHON_PATHS},
            "PYTHONNOUSERSITE": "1"}


#: Where a `capture=False` child of THIS THREAD writes instead of the terminal (si#1335), set by `output_into`.
_OUTPUT = threading.local()


def output_sink() -> Callable[[str], object] | None:
    """What a `capture=False` child on this thread writes into, or None when it has the terminal itself."""
    sink: Callable[[str], object] | None = getattr(_OUTPUT, "write", None)
    return sink


@contextlib.contextmanager
def output_into(write: Callable[[str], object]) -> Iterator[None]:
    """`write` gets the output of every `capture=False` child `run` starts on this thread, inside (si#1335).

    For a phase the TUI draws: such a child inherits the real descriptors and would write across the screen. It
    gets a pipe for both streams, and no stdin, because the UI is reading the keys: a child that asks gets an end
    of file at once and says so, instead of waiting for an answer nobody can give.
    """
    before = output_sink()
    _OUTPUT.write = write
    try:
        yield
    finally:
        _OUTPUT.write = before


class _Relay:
    """The pipe a child writes into under `output_into`, and the thread that hands what arrives to the sink.

    A pipe of its own and not `subprocess.PIPE`, so that `run`'s waiting, its limit and its kill stay as they are:
    `communicate` collects nothing and only waits for the child.
    """

    def __init__(self, write: Callable[[str], object]) -> None:
        self._write = write
        self._read_fd, self.fd = os.pipe()
        self._given_up = False
        self._thread = threading.Thread(target=self._pump, name="run relay", daemon=True)
        self._thread.start()

    def _pump(self) -> None:
        decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
        with contextlib.closing(os.fdopen(self._read_fd, "rb", buffering=0)) as pipe:
            while chunk := pipe.read(65536):
                self._hand_over(decoder.decode(chunk))
            self._hand_over(decoder.decode(b"", True))

    def _hand_over(self, text: str) -> None:
        # The pipe is read to its end whatever the sink does: a child whose pipe is full would wait for ever.
        if text and not self._given_up:
            with contextlib.suppress(Exception):
                self._write(text)

    def started(self) -> None:
        """The child holds its own copy now, so the end of its output is the end of the pipe."""
        os.close(self.fd)

    def finish(self) -> None:
        """Wait until everything the child said is handed over, bounded: something it left running may hold the pipe."""
        self._thread.join(_UNWIND_GRACE)
        self._given_up = True


def run(argv: list[str], *, check: bool = False, capture: bool = True,
        timeout: float | None = None, input_text: str | None = None,
        cwd: str | None = None, env: Mapping[str, str] | None = None, terminal: bool = True,
        inherit: bool = True) -> Result:
    """Run `argv` (a list, never a shell string) and return a Result with the real rc.

    capture=True returns stdout/stderr as text; capture=False streams them to the terminal (used by the
    interactive flows). check=True raises CalledProcessError on any failure, rc or not (use sparingly - the
    point of this wrapper is to inspect rc explicitly, not to let it explode). input_text, when given, is fed to
    the process's stdin (e.g. `tee`-ing a script into the VM). cwd runs the process from that directory
    (e.g. pytest from the test dir so conftest.py is importable). env, when given, is ADDED to this
    process's environment for the child alone (si#507: a credential one git call needs and no other).
    `inherit=False` makes `env` the child's WHOLE environment instead, for a caller that must leave a
    variable out (#670 item 10: `host.context_endpoint` asks docker without DOCKER_HOST/DOCKER_CONTEXT).

    Output is decoded as UTF-8 with `errors="replace"`, whatever the locale says (si#652): the contract
    `run_stream` has, output is shown, never raised on. A strict decode in the locale's codec made one
    byte that is not UTF-8 in git, docker or gh output a `UnicodeDecodeError` from inside this wrapper,
    and under `LC_ALL=C` even an e-acute.

    A STOP THAT REACHES THIS PROCESS REACHES THE CHILD (si#649). `subprocess.run` hands neither SIGINT nor
    SIGTERM on, and measured with a sleeping pytest as the child: a SIGTERM killed this python at once and
    left pytest running, reparented to init, with no junit; a SIGINT became a KeyboardInterrupt here and a
    SIGKILL to pytest 0.25 s later, again with no junit. So while the child runs, a SIGINT, SIGTERM or SIGHUP is
    passed to it (a terminal's Ctrl-C excepted, see `_terminal_sent_it`), the child gets `_STOP_GRACE` to
    finish - for pytest, to write its junit - and is killed if it has not. Then the signal is delivered
    HERE, to whatever handler was in place before, so the caller unwinds exactly as it did: SIGINT as a
    KeyboardInterrupt, SIGTERM by its default action (rc -15, 143 in a shell) or by the handler
    `docker.stopped_on_interrupt` installed. A cancelled run still looks cancelled; what changed is that
    it no longer leaves its child behind.

    Only on POSIX and on the main thread, the one place a handler may be installed. Elsewhere the child is
    started and waited for the same way, with no handler, and is as unprotected as before.

    A CHILD PAST `timeout` OR ONE THAT NEVER STARTED IS A RESULT, NOT AN EXCEPTION (si#653): `timed_out`
    and `not_started` say which, and `ok` is false for both. A child past its limit is killed, what it
    had said is kept, and `err` ends with a line naming the tool, the operation and the limit (si#654). A child that never started has its reason in `err` and `not_started`; with
    capture=False the reason is also written to stderr, where the child's own words would have gone, so a
    caller that streams and reports only the rc does not swallow it.

    `terminal=False` declares that the child needs no terminal, and it then runs in a process group of its
    own (si#739, see `_own_group`), as it does whenever this process has no terminal at all. A stop, the
    limit and the kill then reach the whole tree, and the stop is handed on always, a terminal's Ctrl-C
    included: the terminal sent it to this group, not to the child's.

    ON WINDOWS THE LIMIT ENDS THE WHOLE TREE TOO (si#1302), whatever `terminal` says: `choco.exe` on PATH is a
    small shim that starts the real program, and killing the shim alone left the program running and this call
    waiting for it. The child runs in a job object (`_Job`, which also says what a job does not reach). It holds
    while a large `input_text` is still being written as well (si#1305, `_communicate`).

    INSIDE A PHASE THE TUI DRAWS, `capture=False` writes into the phase and not across the screen (`output_into`).
    """
    secrets.check_argv(argv)      # si#833: a secret crosses by name, never on a command line
    full_env = dict(env or {}) if not inherit else {**os.environ, **env} if env else None
    sink = output_sink()                # si#1335: a phase the TUI draws, see `output_into`
    group = _own_group(terminal)
    job = _job()
    relay = _Relay(sink) if sink is not None and not capture else None
    pipe = subprocess.PIPE if capture else relay.fd if relay is not None else None
    stops = _Stops(group, waiting=True)
    try:
        stops.install()
        proc = subprocess.Popen(argv, stdin=subprocess.PIPE if input_text is not None
                                else subprocess.DEVNULL if sink is not None else None,
                                stdout=pipe, stderr=pipe, text=True, encoding="utf-8", errors="replace",
                                cwd=cwd, env=full_env, process_group=0 if group else None)
    except BaseException as error:
        stops.restore()
        if job is not None:
            job.close()
        if relay is not None:
            relay.started()
            relay.finish()
        stops.deliver()
        if not isinstance(error, OSError):
            raise
        why = str(error)
        if not capture:
            log.error(f"{argv[0]} could not be started: {why}")
        refused = Result(rc=NOT_STARTED_RC, out="", err=why, not_started=why)
        if check:
            raise subprocess.CalledProcessError(refused.rc, argv, "", why) from error
        return refused
    if relay is not None:
        relay.started()
    if job is not None:
        job.hold(proc)
    timed_out = held = False
    try:
        try:
            stops.hand_to(proc)
            out, err = _communicate(proc, input_text, timeout)
            stops.waiting = False
        except _Stopped:
            stops.waiting = False
            # The child has the stop. Wait for it - bounded - and kill it only if it does not end.
            _say_stopping(argv)
            try:
                out, err = proc.communicate(timeout=_STOP_GRACE)
            except subprocess.TimeoutExpired:
                _kill(proc, group, job)
                out, err, held = _drain_killed(proc)
            if group:
                # What outlived the child in its own group is an orphan of a cancelled run: a shell's
                # background job, which starts with SIGINT ignored, survives a Ctrl-C its shell ended on.
                _kill(proc, group, job)
            _say_left_running(argv, held, job)
        except subprocess.TimeoutExpired:
            stops.waiting = False
            # Without captured output there is nothing left to wait for once the child has ended (si#1446).
            timed_out = capture or proc.poll() is None
            if timed_out:
                _kill(proc, group, job)         # what `subprocess.run` does with its own timeout
                out, err, held = _drain_killed(proc)
            else:
                out = err = ""
        except BaseException:
            stops.waiting = False
            _kill(proc, group, job)
            _, _, held = _drain_killed(proc)    # instant, unless something it started still holds its output
            _say_left_running(argv, held, job)
            raise
    finally:
        stops.restore()
        if job is not None:
            job.close()
        if relay is not None:
            relay.finish()
    stops.deliver()
    err = (err or "") if capture else ""
    if timed_out:
        # Which tool, which operation, which limit (si#654): not a bare non-zero. Into `err` for a caller
        # that prints what the child said; to stderr when the child's own words went there.
        stopped = f"`{shown(argv)}` gave no answer within {timeout:g} s and was stopped" \
                  + _left_running(held, job)
        if capture:
            err += ("" if not err or err.endswith("\n") else "\n") + stopped + "\n"
        else:
            log.error(stopped)
    result = Result(rc=proc.returncode, out=(out or "") if capture else "", err=err, timed_out=timed_out)
    if check and not result.ok:
        raise subprocess.CalledProcessError(proc.returncode, argv, out, err)
    return result


def _communicate(proc: subprocess.Popen, input_text: str | None, timeout: float | None) -> tuple[str, str]:
    """`proc.communicate(input_text, timeout)`, with a limit that also holds while the input is being written (si#1305).

    MEASURED on a hosted Windows runner (si#1302): 200000 characters to a child that never reads them, under a 5 s
    limit, returned after 60 s, when the child ended by itself; 1000 characters, which the pipe takes, after 5 s. So
    where the write comes before the clock, a thread writes and `communicate` starts at once. The thread owns the
    pipe: `proc.stdin` is cleared, because a close from here would wait for the write in progress. The kill ends that
    write, and where something outlives the kill holding the pipe, the thread is a daemon and is left to it.
    Measured the same way with the thread (run 51264350907): a 4 s limit returned after 4 s, before that after 25 s.

    Without a limit nothing is different: the write has all the time there is.
    """
    if not (_LIMIT_STARTS_AFTER_THE_WRITE and input_text and timeout is not None):
        return proc.communicate(input_text, timeout=timeout)
    stdin, proc.stdin = proc.stdin, None
    assert stdin is not None
    unwritten: list[OSError] = []
    end = time.monotonic() + timeout

    def feed() -> None:
        for step in (lambda: stdin.write(input_text), stdin.close):
            try:
                step()
            except OSError as error:
                # A child that ended or closed its input is not a failure, by either name Windows has for it. That is
                # `communicate`'s own rule, and so is that anything else is one.
                if not isinstance(error, BrokenPipeError) and error.errno != errno.EINVAL:
                    unwritten.append(error)

    writer = threading.Thread(target=feed, name="run stdin", daemon=True)
    writer.start()
    try:
        said = proc.communicate(timeout=timeout)
        # The child has ended, but one it started may still be reading: `communicate` would have waited for that too.
        writer.join(max(0.0, end - time.monotonic()))
        if writer.is_alive():
            raise subprocess.TimeoutExpired(proc.args, timeout)
    except subprocess.TimeoutExpired:
        if not unwritten:
            raise
    if unwritten:
        raise unwritten[0]
    return said


def _drain_killed(proc: subprocess.Popen) -> tuple[str, str, bool]:
    """What a child killed for its timeout had said, and whether a process it started still holds its pipes.

    MEASURED (si#654): `git ls-remote` against a remote that accepts and never answers is two processes,
    and killing `git` leaves `git-remote-http` blocked on the socket with git's stdout in hand. A plain
    `communicate()` - which is also what `subprocess.run` does after its own timeout - then waits for THAT
    process, and the timeout bought nothing: the run still hung. So the drain is bounded, and past it the
    pipes are closed here and the verdict is returned - except on Windows, where closing them would be the
    unbounded wait again (`_CLOSE_WAITS_FOR_A_READER`, si#1302). A descendant of a child that shares this process's
    group is not killed, because nothing here knows its pid without walking the process table; a child in
    a group of its own (si#739) was killed with its whole tree, and the drain is instant.
    """
    try:
        out, err = proc.communicate(timeout=_UNWIND_GRACE)
        return out or "", err or "", False
    except subprocess.TimeoutExpired:
        for pipe in (proc.stdout, proc.stderr):
            if pipe is not None and not _CLOSE_WAITS_FOR_A_READER:
                pipe.close()
        proc.wait()
        return "", "", True


def shown(argv: list[str]) -> str:
    """The tool and its operation, for a sentence about a call: `git ls-remote origin`, `gh pr list`.

    The program's name and the first two words that are not options, `-C <dir>` and `-c <key=value>`
    skipped with their values - enough to tell which of a tool's calls it was without quoting a token or
    a path a whole argv might carry.

    `docker run` STOPS AT ITS OPERATION (si#976): what follows `run` is options up to the image, and an
    option's value (`--network none`) is not a word that names the call - it read `docker run none`.
    """
    words: list[str] = []
    rest = list(argv[1:])
    program = os.path.basename(argv[0])
    while rest and len(words) < 2:
        word = rest.pop(0)
        if word in ("-C", "-c"):
            rest = rest[1:]
        elif not word.startswith("-"):
            words.append(word)
            if program == "docker" and word == "run":
                break
    return " ".join([program, *words])


def stream(argv: list[str], *, cwd: str | None = None, timeout: float | None = None) -> int:
    """Run one external command with its output going STRAIGHT to the terminal, and return the real rc.

    The shape a command IMPL wants, and the one every adopting product kept rebuilding on top of `run`
    (platform#43): a tool's own output IS the user interface - a test runner's progress, a build's log, a
    compose bring-up - so capturing it would only hide it, and the rc is the single thing the caller needs
    back. `cwd` is where the command runs; a product passes its repo root
    (`simplon.manifest.context.current().root`) to reproduce what a Makefile recipe did from the top of the tree.
    Past `timeout` the command is stopped, which is said, and its rc is not 0 (si#1446).
    """
    ended = run(argv, capture=False, cwd=cwd, timeout=timeout)
    return ended.rc or int(ended.timed_out)     # it can end with 0 between the look and the kill


def chain(*commands: list[str], cwd: str | None = None) -> int:
    """Run commands in order, STOPPING at the first failure, and return ITS rc (0 when all succeed).

    The behaviour a `make` recipe's line-by-line execution had, and the reason a two-step gate cannot just
    run both and take the last rc: what the caller has to report is the step that actually failed, and
    what a developer needs is for the run to stop there rather than pile a second failure on top of the
    first one's cause.
    """
    for argv in commands:
        rc = stream(argv, cwd=cwd)
        if rc != 0:
            return rc
    return 0


#: Names one step's subprocess gets on top of this process's environment, and no other step's (si#1126). Kept per
#: THREAD, because the steps of a `parallel:` fan run side by side in threads of this one process, so a step's own
#: value cannot go into `os.environ`; `step_environment` sets it around the one step that runs on the thread.
_STEP_ENV = threading.local()


@contextlib.contextmanager
def step_environment(names: Mapping[str, str]) -> Iterator[None]:
    """`names` in the environment of every child `run_stream` starts on this thread, inside, and gone after."""
    before = getattr(_STEP_ENV, "names", {})
    _STEP_ENV.names = {**before, **names}
    try:
        yield
    finally:
        _STEP_ENV.names = before


def run_stream(argv: list[str], on_line: Callable[[str], None],
               *, flush_after: float = LIVE_FLUSH, terminal: bool = True, timeout: float | None = None) -> int:
    """Run `argv` and feed each output SEGMENT (stdout+stderr merged) to `on_line` AS IT IS PRODUCED,
    then return the real exit code. This is what lets the TUI show a long step's output live
    (build/up/seed) instead of only on completion.

    A SEGMENT, not a line, and that is the whole of si#144. `for line in proc.stdout` hands over on a
    terminator, and the tools here write output that has none yet: pytest writes one dot per test and
    completes the line every 72 of them. Measured on `./simplon.sh test all`, the child wrote 2865 times
    and the reader handed over 126 times, a byte waiting up to 11.37 seconds - the pane frozen for
    eleven seconds while the child was writing every few milliseconds. So this reads CHUNKS, splits on
    `\r` and `\n`, and hands over the partial line it is holding when the child has written nothing for
    `flush_after` seconds. The same measurement after: 1.50s worst, 0.032s mean.

    The carriage return was the ticket's own first suspect and is NOT the cause: `text=True` used to
    turn on universal newlines, which already made `\r` a terminator, and a `git clone --progress`
    writing 405 of them came out as 412 lines with nothing delayed. It is the un-terminated tail. The
    `\r` split is kept here because dropping `text=True` would otherwise lose it.

    What this is NOT is a pty. A pty is the general answer to a child that BLOCK-BUFFERS, and no child
    here does: docker, containerlab, oras, curl, git and this kernel's own `python -u` child all deliver
    as they write into a plain pipe. What a pty would add is 45x the bytes and 397 carriage returns on
    one `docker build`, into `steplog`'s file and into the run transcript somebody attaches to a ticket.

    A PUMP THREAD rather than `select`, because `select.select` accepts only sockets on Windows and this
    kernel runs there (`simplon.cmd`, and cleon's Windows cell in `product.StepFactoryContext`). It
    reads bytes and nothing else, so `on_line` stays on the CALLER's thread - which is what the TUI's
    `call_from_thread` assumes. The loop ends on a zero-length read and NOT on `proc.poll()`: today's
    reader runs until the pipe closes, so a child that hands stdout to something it spawned is still
    waited for, and ending on the exit status would drop that output silently.

    `terminal` is `run`'s (si#739): a child that needs no terminal, or any child when this process has
    none, runs in a group of its own, and an abandoned run kills the whole group - the grandchild of an
    `sh -c "a; b"` included, which killing the shell alone left running (si#743). On Windows the job object
    does the same for every child (si#1302).

    A STOP REACHES THE CHILD AS `run`'s DOES (si#1310, `_Stops`). A SIGTERM to this python alone used to end it at
    once and leave the child running. Now a SIGINT, SIGTERM or SIGHUP is handed on, what the child still says goes to
    `on_line` while it has `_STOP_GRACE` to end, it is killed if it has not, and then the signal is delivered here to
    whatever handler was in place before. Two limits:

    - OFF THE MAIN THREAD nothing is handed on, because Python lets no handler be installed there: the TUI's worker
      and the branches of a `parallel:` fan. A SIGTERM then ends this python and leaves the child, as before. To be
      reopened when a reachable product declares `parallel:`; measured 2026-12-23, none does.
    - A background process that still holds the output after the child has ended is waited for until the grace is over,
      as `run` does. The loop does not end with the child, because that process may still be writing its last lines.
    - The grace is looked at between calls of `on_line`, so an `on_line` that never returns holds the stop up.

    PAST `timeout` THE CHILD IS KILLED AS `run` DOES IT (si#1446), and that is said; the rc is then never 0. A child that has ended by
    then keeps its own rc: lines `on_line` has not taken yet are still handed over, and what the child started and left on the output
    gets `_UNWIND_GRACE` more, is killed where it is in the child's group, and is named.
    """
    secrets.check_argv(argv)      # si#833: a secret crosses by name, never on a command line
    group = _own_group(terminal)
    names = getattr(_STEP_ENV, "names", {})
    job = _job()
    stops = _Stops(group, waiting=False)
    try:
        stops.install()
        proc = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, bufsize=0,
                                process_group=0 if group else None, env={**os.environ, **names} if names else None)
    except BaseException:
        stops.restore()
        if job is not None:
            job.close()
        stops.deliver()
        raise
    if job is not None:
        job.hold(proc)
    assert proc.stdout is not None
    pipe = proc.stdout                 # held by the pump, so an abandoned one is not closed under its read
    chunks: queue.Queue[bytes] = queue.Queue()
    # What the pump could not read. A read that FAILED is not a stream that ended, and the two are
    # otherwise indistinguishable here: `proc.wait()` still returns the child's real exit code, so a
    # green rc would be reported over half a log. Collected rather than raised in the thread, because a
    # thread cannot raise into its caller, and re-raised below - after the sentinel, so the reader is
    # never left waiting on a queue nothing will fill.
    unread: list[OSError] = []

    def pump() -> None:
        while True:
            try:
                chunk = os.read(pipe.fileno(), 65536)
            except OSError as error:
                unread.append(error)
                chunk = b""
            except ValueError:
                # The unwind below closed the pipe while something the child started kept it open, and that one
                # wrote again: nobody reads this stream any more. Asked for by the FILE each time and never by a
                # number kept from the start, which by now may be another file's.
                chunk = b""
            chunks.put(chunk)
            if not chunk:
                return

    thread = threading.Thread(target=pump, name=_PUMP_THREAD, daemon=True)
    # An INCREMENTAL decoder: a chunk boundary can fall inside a multi-byte character, which `text=True`
    # used to hide. `errors="replace"` keeps the old contract - output is shown, never raised on.
    decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
    pending = ""
    abandoned = killed = held = overdue = False
    until: float | None = None          # once a stop was handed on: when the child's grace, then the drain, is over
    end = None if timeout is None else time.monotonic() + timeout

    def given_up() -> bool:
        """After a stop: kills the child when its grace is over, and is true once the drain after that is over too. At the
        limit a running child is killed at once, and one that has ended leaves only what still holds its output."""
        nonlocal until, killed, overdue
        now = time.monotonic()
        if not stops.received:
            if end is None or now < end:
                return False
            if until is None:
                until = now + _UNWIND_GRACE
                if proc.poll() is None:
                    log.error(f"`{shown(argv)}` was not finished within {timeout:g} s and was stopped")
                    _kill(proc, group, job)
                    killed = overdue = True
                return False
            if now < until or not thread.is_alive():       # all is read, and only `on_line` is behind
                return False
            if not killed:
                log.warn(f"`{shown(argv)}` had ended, and something it started still held its output after {timeout:g} s, "
                         f"so that was not waited for any longer")
        elif until is None:
            until = now + _STOP_GRACE
            _say_stopping(argv)
        if now < until:
            return False
        if killed:
            return True
        _kill(proc, group, job)
        killed, until = True, now + _UNWIND_GRACE
        return False

    try:
        stops.hand_to(proc)
        thread.start()
        while True:
            held = given_up()
            if held:
                break
            try:
                chunk = chunks.get(timeout=flush_after)
            except queue.Empty:
                if pending:                    # the child went quiet holding an unfinished line
                    on_line(pending)
                    pending = ""
                continue
            if not chunk:
                break
            pending += decoder.decode(chunk)
            parts = LINE_BREAK.split(pending)
            pending = parts.pop()              # what follows the last break is not finished yet
            for part in parts:
                on_line(part)
        pending += decoder.decode(b"", True)
        if pending:
            on_line(pending)
        if unread:
            raise unread[0]
        while True:                            # the output has ended, the child perhaps not
            try:
                proc.wait(timeout=flush_after)
                break
            except subprocess.TimeoutExpired:
                given_up()
        if stops.received and group:
            _kill(proc, group, job)            # what outlived the child in its own group, as in `run`
    except BaseException:
        # `on_line` raised (in the TUI it is a `call_from_thread`, which can), or the pipe could not be
        # read. Either way the caller has abandoned this run, and without the kill the child KEEPS
        # RUNNING and is never reaped - measured on both this reader and the one it replaces, `ps
        # --ppid` still showing the child after the exception had propagated.
        _kill(proc, group, job)
        proc.wait()
        abandoned = True
        raise
    finally:
        # Instant on the ordinary path - the pump returned before it sent the sentinel this loop broke
        # on. The grace is for the unwind, where a grandchild holding the write end could otherwise turn
        # a raised exception into a hang; the thread is a daemon, so abandoning it costs nothing. Where a
        # close waits for that read (Windows, si#1302), a pipe still being read is left to the pump.
        # After a stop that gave up, the grace was already spent.
        stops.restore()
        if thread.ident is not None:           # None when it could not be started, which is what is being raised
            thread.join(0 if held else _UNWIND_GRACE)
        if abandoned or overdue or stops.received:
            _say_left_running(argv, thread.is_alive(), job)     # still reading: something holds the pipe
        if not (_CLOSE_WAITS_FOR_A_READER and thread.is_alive()):
            pipe.close()
        if job is not None:
            job.close()
        stops.deliver()                        # here, so that an `on_line` that failed meanwhile does not swallow it
    return proc.returncode or int(overdue)     # it can end with 0 between the look and the kill
