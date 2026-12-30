"""si#1335: a single command with phases of its own shows them in the TUI, and prints what it always printed without.

Through the real renderer: `run_phases` -> `dispatch` -> the host the CLI registers -> `run_pipeline` -> the Textual
app. The tests that need a key, a real terminal or a second process run a script on a pseudo terminal.
"""
from __future__ import annotations

import os
import select
import sys
import textwrap
import time
from pathlib import Path

import pytest
from _pytest.capture import CaptureIO, EncodedFile

pytest.importorskip("textual")

from simplon.kernel import log, run, secrets, steps  # noqa: E402
from simplon.kernel.steps import Phase, TaskRefused, run_phases  # noqa: E402
from simplon.ui import tui  # noqa: E402

SOURCE = Path(__file__).resolve().parents[1]


def say(text: str) -> list[str]:
    """A child that writes `text` to its stdout and `err-<text>` to its stderr."""
    return [sys.executable, "-c", f"import sys; print('{text}', flush=True); print('err-{text}', file=sys.stderr)"]


class _Terminal:
    def __init__(self, under) -> None:
        self._under = under

    def isatty(self) -> bool:
        return True

    def __getattr__(self, name: str):
        return getattr(self._under, name)


@pytest.fixture
def product(tmp_path, monkeypatch):
    from simplon.manifest import context
    monkeypatch.setattr(context, "_current", context.ProductContext("demo", tmp_path, tmp_path / "demo.yaml"))
    monkeypatch.delenv(steps.PLAN_DEPTH, raising=False)
    monkeypatch.delenv(steps.NO_TUI_ENV, raising=False)
    return tmp_path


@pytest.fixture
def terminal(product, monkeypatch):
    """A person at a terminal, whose UI closes itself when the run is over; answers the apps that were drawn.

    Patched on pytest's own stream classes, because `capsys` and `capfd` put a new `sys.stdout` in place after the
    fixtures have run, and on the present one, where another test's undone patch may have left an `isatty`."""
    drawn: list[tui._StepApp] = []
    monkeypatch.setattr(sys, "stdin", _Terminal(sys.stdin))
    for stream in (CaptureIO, EncodedFile):
        monkeypatch.setattr(stream, "isatty", lambda self: True, raising=False)
    monkeypatch.setattr("sys.stdout.isatty", lambda: True)
    done = tui._StepApp._on_done

    def quit_when_done(self) -> None:
        done(self)
        drawn.append(self)
        self.exit()

    monkeypatch.setattr(tui._StepApp, "_on_done", quit_when_done)
    return drawn


def _log(product: Path, name: str) -> str:
    return (product / "build" / "logs" / name).read_text(encoding="utf-8")


def _states(app) -> list[tuple[str, str]]:
    return [(step.label, step.state.value) for step in app.pipeline.steps]


# --- drawn ---------------------------------------------------------------------------------------------

def test_the_phases_are_the_steps_and_hand_values_on(terminal, product):
    address = ""

    def machine() -> None:
        nonlocal address
        address = "10.0.0.9"

    def docker() -> int:
        print(f"installing on {address}")
        return 0

    assert run_phases("deploy:x", [Phase("machine", machine), Phase("docker", docker, "Ansible")]) == 0

    [app] = terminal
    assert _states(app) == [("machine", "ok"), ("docker", "ok")]
    assert _log(product, "deploy-x-docker.log") == "installing on 10.0.0.9\n"


def test_a_phase_log_has_everything_the_phase_said_in_order(capfd, terminal, product):
    """stderr is where `log.error` writes, and a `capture=False` child has the real descriptors: Textual swallows the
    one, and the other writes across the screen."""
    def work() -> int:
        log.info("one")
        run.stream(say("two"))
        log.error("three")
        return 0

    assert run_phases("deploy:x", [Phase("a", work), Phase("b", lambda: 0)]) == 0

    said = _log(product, "deploy-x-a.log")
    places = [said.index(word) for word in ("one", "two", "err-two", "three")]
    assert places == sorted(places), said
    out = capfd.readouterr().out       # the UI itself draws on stderr
    assert "two" not in out, "the child wrote to the terminal the UI was drawing on"


def test_a_failed_phase_is_named_with_its_log_and_nothing_after_it_runs(capsys, terminal, product):
    ran: list[str] = []

    def red() -> int:
        log.error("pulumi said no")
        return 7

    assert run_phases("deploy:x", [Phase("machine", red), Phase("docker", lambda: ran.append("docker"))]) == 7

    [app] = terminal
    assert _states(app) == [("machine", "failed"), ("docker", "skipped")] and ran == []
    said = capsys.readouterr().out
    assert "why deploy:x machine failed (rc 7):" in said and "pulumi said no" in said, said
    assert f"full output: {product / 'build' / 'logs' / 'deploy-x-machine.log'}" in said, said


@pytest.mark.parametrize("raised", [TaskRefused("no such stack"), RuntimeError("no answer"), SystemExit(3)])
def test_what_a_phase_raises_leaves_the_command_as_it_was_raised(terminal, raised):
    ran: list[str] = []

    def red() -> None:
        raise raised

    with pytest.raises(type(raised)) as caught:
        run_phases("deploy:x", [Phase("a", red), Phase("b", lambda: ran.append("b"))])

    assert caught.value is raised and ran == []
    assert _states(terminal[0]) == [("a", "failed"), ("b", "skipped")]


def test_log_die_in_a_phase_keeps_its_sentence_and_its_rc(terminal, product):
    with pytest.raises(SystemExit) as caught:
        run_phases("deploy:x", [Phase("a", lambda: log.die("no storage")), Phase("b", lambda: 0)])
    assert caught.value.code == 1
    assert "no storage" in _log(product, "deploy-x-a.log")


def test_a_secret_is_redacted_in_the_log_the_transcript_and_the_report(capsys, terminal, product, monkeypatch):
    monkeypatch.setenv("LAB_TOKEN", "hunter2hunter2")
    secrets.read("LAB_TOKEN")
    secrets.install()      # what `cli.main` does before any command runs
    leaks = [sys.executable, "-c", "import os; print('it is', os.environ['LAB_TOKEN'])"]
    try:
        assert run_phases("deploy:x", [Phase("a", lambda: run.stream(leaks) or 1), Phase("b", lambda: 0)]) == 1
    finally:
        secrets.reset()
    for said in (capsys.readouterr().out, _log(product, "deploy-x-a.log"), _log(product, "run-transcript.log")):
        assert "hunter2" not in said and f"it is {secrets.MASK}" in said, said


# --- not drawn: the phases are plain calls -------------------------------------------------------------

def _body() -> list[Phase]:
    def second() -> int:
        run.stream(say("child"))
        log.warn("second")
        return 4

    return [Phase("a", lambda: print("first")), Phase("b", second), Phase("c", lambda: print("never"))]


@pytest.mark.parametrize("why", ["a pipe", "asked for", "in a plan", "no host", "no stdin", "no textual"])
def test_without_the_ui_the_output_is_the_bodys_own(capfd, terminal, product, monkeypatch, why):
    from simplon.kernel import runhost

    monkeypatch.setattr(log, "_ts", lambda: "00:00:00")
    monkeypatch.setenv("NO_COLOR", "1")
    for phase in _body()[:2]:
        phase.work()
    direct = capfd.readouterr()

    if why == "a pipe":
        monkeypatch.setattr("sys.stdout.isatty", lambda: False)
    elif why == "asked for":
        monkeypatch.setenv(steps.NO_TUI_ENV, "1")
    elif why == "in a plan":
        monkeypatch.setenv(steps.PLAN_DEPTH, "1")
    elif why == "no host":
        runhost.register(None)
    elif why == "no stdin":
        monkeypatch.setattr(sys, "stdin", None)
    else:
        monkeypatch.setitem(sys.modules, "simplon.ui.tui", None)

    assert run_phases("deploy:x", _body()) == 4
    assert capfd.readouterr() == direct and terminal == []
    assert not (product / "build").exists(), "a run without the UI writes no phase logs, as before"


# --- on a pseudo terminal ------------------------------------------------------------------------------

def _on_a_terminal(tmp_path: Path, script: str, *, quit_when: str = "", env: dict[str, str] | None = None,
                   limit: float = 60.0) -> tuple[int, str]:
    """`script` on a pty: its rc and what the terminal received. `q` is typed once the file `quit_when` exists."""
    pty = pytest.importorskip("pty")
    path = tmp_path / "script.py"
    path.write_text(textwrap.dedent(script), encoding="utf-8")
    clean = {k: v for k, v in os.environ.items() if k not in (steps.PLAN_DEPTH, steps.NO_TUI_ENV, "CI", "NO_COLOR")}
    pid, fd = pty.fork()
    if pid == 0:
        os.chdir(tmp_path)
        os.execvpe(sys.executable, [sys.executable, str(path)],
                   {**clean, "PYTHONPATH": str(SOURCE), "TERM": "xterm-256color", "COLUMNS": "120", "LINES": "40",
                    **(env or {})})
    said, typed, until = b"", False, time.monotonic() + limit
    try:
        while time.monotonic() < until:
            if select.select([fd], [], [], 0.05)[0]:
                try:
                    chunk = os.read(fd, 65536)
                except OSError:
                    break
                if not chunk:
                    break
                said += chunk
            if quit_when and not typed and (tmp_path / quit_when).exists():
                os.write(fd, b"q")
                typed = True
        else:
            os.killpg(pid, 9)
            pytest.fail(f"still running after {limit} s")
    finally:
        os.close(fd)
        _, status = os.waitpid(pid, 0)
    return os.waitstatus_to_exitcode(status), said.decode(errors="replace")


ENTERS_THE_UI = "\x1b[?1049h"

_HEAD = """
import sys, time
from pathlib import Path
from simplon import cli
from simplon.kernel import log, run, runhost
from simplon.kernel.steps import Phase, run_phases
from simplon.manifest import context
context.set_current(context.ProductContext("demo", Path.cwd(), Path.cwd() / "demo.yaml"))
runhost.register(cli.run_host())
"""


def test_a_closed_ui_lets_the_phase_finish_and_starts_no_other(tmp_path):
    rc, said = _on_a_terminal(tmp_path, _HEAD + """
def slow():
    Path("running").touch()
    time.sleep(1.5)
    print("after the ui")
    run.stream([sys.executable, "-c", "print('child after the ui')"])
    Path("finished").touch()

sys.exit(run_phases("deploy:x", [Phase("slow", slow), Phase("next", lambda: Path("next").touch())]))
""", quit_when="running")
    assert rc == 1, said
    assert (tmp_path / "finished").exists() and not (tmp_path / "next").exists()
    after = said.rsplit("\x1b[?1049l", 1)[1]
    assert "after the ui" in after and "child after the ui" in after, after
    assert "stopped after 1 of 2 phases" in after and "not started: next" in after, after
    assert "Traceback" not in after, after


def test_a_child_that_asks_gets_an_end_of_file_and_not_the_keys(tmp_path):
    rc, _said = _on_a_terminal(tmp_path, _HEAD + """
ASKS = [sys.executable, "-c", "import sys; print('got', repr(sys.stdin.read()))"]
def last():
    Path("over").touch()
    return 0
sys.exit(run_phases("deploy:x", [Phase("a", lambda: run.stream(ASKS)), Phase("b", last)]))
""", quit_when="over", limit=20.0)
    assert rc == 0
    assert "got ''" in _log(tmp_path, "deploy-x-a.log")


def test_a_command_with_phases_in_a_plan_starts_no_second_ui(tmp_path):
    (tmp_path / "leaf.py").write_text(_HEAD + """
sys.exit(run_phases("deploy:x", [Phase("a", lambda: print("in a")), Phase("b", lambda: print("in b"))]))
""", encoding="utf-8")
    rc, said = _on_a_terminal(tmp_path, _HEAD + """
from simplon.kernel.product import StepFactoryContext, run_command
from simplon.kernel.steps import argv_step
from simplon.manifest.load import load
plan = load('''
words: 2
commands:
  up: { impl: "demo:up", help: "Up." }
  check: { impl: "demo:check", help: "Check." }
cd:
  deploy:
    tasks:
      up: { command: up }
      check: { command: check }
      bringup: { help: "Both.", depends_on: [up, check] }
''')
def factory(name):
    return argv_step(name, [sys.executable, "leaf.py"], command=plan.path_by_name(name))
import threading
def close():
    while not Path("build/logs/deploy.check.log").exists():
        time.sleep(0.05)
    time.sleep(0.5)
    Path("over").touch()
threading.Thread(target=close, daemon=True).start()
sys.exit(run_command("bringup", plan, StepFactoryContext("demo", factory)))
""", quit_when="over")
    assert rc == 0, said
    assert said.count(ENTERS_THE_UI) == 1, "the leaf drew a UI of its own inside the plan's"
    for name in ("deploy.up", "deploy.check"):
        assert (tmp_path / "build" / "logs" / f"{name}.log").read_text(encoding="utf-8") == "in a\nin b\n"
