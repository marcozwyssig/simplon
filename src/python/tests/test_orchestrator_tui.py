"""Smoke tests for the shared Textual split-pane app (simplon.ui.tui): drive it headlessly via
run_test() and assert the worker ran every step to its real state, that the LEFT pane is the plan tree and
that the RIGHT pane answers for both kinds of row - a leaf's output, an aggregate's children with their exit
codes. Skipped when Textual is not installed. The pure-data half of the same tree (state derivation, the
fallbacks, the text rendering) is in test_orchestrator_rows.py and needs no terminal.
"""
import asyncio
import time

import pytest

pytest.importorskip("textual")

from simplon.manifest.load import load as manifest_load  # noqa: E402
from simplon.kernel.steps import Outcome, Pipeline, Step, StepState  # noqa: E402
from simplon.kernel import steps as steps_mod  # noqa: E402
from simplon.ui.tui import _StepApp  # noqa: E402

_NESTED_MANIFEST = """
words: 2
commands:
  install: { impl: "demo.impls:install", help: "Install host prereqs." }
  compile: { impl: "demo.impls:compile", help: "Compile the artefacts." }
  up: { impl: "demo.impls:up", help: "Deploy up." }

ci:
  build:
    tasks:
      install: { command: "install" }
      compile: { command: "compile" }
      prep: { help: "Install + compile.", depends_on: ["install", "compile"] }
cd:
  deploy:
    tasks:
      up: { command: "up" }
      bringup: { help: "Full bring-up.", depends_on: ["prep", "up"] }
"""


def _pipeline() -> Pipeline:
    return Pipeline("smoke", [
        Step(label="passes", action=lambda: Outcome(rc=0, output="all good")),
        Step(label="fails", action=lambda: Outcome(rc=1, output="boom")),
    ])


@pytest.fixture(autouse=True)
def frozen_clock(monkeypatch):
    """Every duration this module asserts on comes from a clock the TEST holds still (#68).

    These assertions are about the FORMAT of a row - `<0.1s` for a step too fast to matter - not about
    how fast this machine happened to be. With the real `perf_counter`, a step whose action does nothing
    still measured over `format_duration`'s 0.05s threshold whenever the box was busy, and printed
    `0.1s`. That went red three times, twice while verifying an unrelated merge, and each time it said
    something about the machine's load and nothing about the code.

    A frozen clock does NOT weaken what is checked, which is the point of freezing it here rather than
    dropping the duration from the assertions: the value still travels start -> finish ->
    `format_duration` -> row text. Advance this clock and the rows say `2.4s`; both halves seen red.
    """
    monkeypatch.setattr(steps_mod, "clock", lambda: 0.0)

def _planned_pipeline(rc_by_name: dict[str, int] | None = None) -> Pipeline:
    """A Pipeline shaped exactly as `run_command` builds one: deploy.bringup over build.prep
    (build.install, build.compile) and deploy.up."""
    rc_by_name = rc_by_name or {}
    tree = manifest_load(_NESTED_MANIFEST).plan_tree_for("bringup")
    steps = [Step(label=leaf.name, command=leaf.path,
                  action=lambda name=leaf.name: Outcome(rc=rc_by_name.get(name, 0), output=f"{name} ran"))
             for leaf in tree.leaves()]
    return Pipeline("bringup", steps, False, tree, tree.path)


def _details(app) -> str:
    from textual.widgets import RichLog
    return "\n".join(str(line) for line in app.query_one("#details", RichLog).lines)


def _rows(app) -> list[str]:
    """Every VISIBLE row of the LEFT pane, in display order - so a collapsed node would be missing."""
    from textual.widgets import Tree
    return [str(line.node.label) for line in app.query_one("#steps", Tree)._tree_lines]


def _focus_line(app, line: int) -> None:
    from textual.widgets import Tree
    app.query_one("#steps", Tree).cursor_line = line


def test_tui_app_runs_every_step_and_renders_details():
    # arrange
    pipeline = _pipeline()

    async def _drive():
        app = _StepApp(pipeline)
        async with app.run_test() as pilot:
            await app.workers.wait_for_complete()   # the @work(thread=True) step runner
            await pilot.pause()
            # highlight the first (passing) step - line 0 is the root row, so its leaves start at 1
            _focus_line(app, 1)
            await pilot.pause()
            return _details(app)

    # act
    rendered = asyncio.run(_drive())

    # assert: both steps reached their real states, and the passing step's output rendered
    assert pipeline.steps[0].state.name == "OK"
    assert pipeline.steps[1].state.name == "FAILED"
    assert "all good" in rendered


def test_the_step_list_shows_the_speaking_name_and_the_details_pane_the_exact_command():
    """The left pane is `where am I`, the right pane is `what exactly ran`.

    Regression guard: `_row` used to render `command or label`, so a pipeline whose steps run native
    docker argv turned the step list into a wall of argv while a pipeline built from short shell
    invocations looked fine. That made ONE renderer look like two - the bring-up read well and the image
    build did not - and it is invisible in a test that only uses label-only steps.
    """
    from simplon.kernel.steps import argv_step

    # arrange: exactly the shape that exposed it - a speaking label over a long real command
    real = ("docker run --rm -v /work:/work -e GRADLE_USER_HOME=/home/gradle/.gradle "
            "netctl-builder:local gradle :web:bootJar -Pvaadin.productionMode --no-daemon")
    # a harmless argv carrying the REAL command as its identity: the assertion is about what each pane
    # renders, and running a docker build to find out would make this test need a daemon
    pipeline = Pipeline("smoke", [argv_step("package: web jar", ["sh", "-c", "true"], command=real)])

    async def _drive():
        app = _StepApp(pipeline)
        async with app.run_test() as pilot:
            await pilot.pause()
            _focus_line(app, 1)
            await pilot.pause()
            return app._row(0), _details(app)

    # act
    row, details = asyncio.run(_drive())

    # assert
    assert "package: web jar" in row, f"the step list must show the speaking name, got: {row}"
    assert "docker run" not in row, f"the step list must not render the argv, got: {row}"
    assert "docker run" in details, (
        "the details pane must still carry the exact command - that is what the section-header "
        f"convention is for, got: {details}")


def test_the_left_pane_is_the_plan_tree_fully_expanded_with_dotted_paths():
    # arrange
    pipeline = _planned_pipeline()

    async def _drive():
        app = _StepApp(pipeline)
        async with app.run_test() as pilot:
            await app.workers.wait_for_complete()
            await pilot.pause()
            return _rows(app)      # every node visible = nothing was left collapsed

    # act
    rows = asyncio.run(_drive())

    # assert: the aggregates survive as rows and every row is a dotted path (the #52 duration column is
    # a separate concern, pinned in its own tests, so it is trimmed off here)
    assert [row.split(" ", 1)[1].split("  ")[0] for row in rows] == [
        "deploy.bringup", "build.prep", "build.install", "build.compile", "deploy.up"]


def test_an_aggregate_row_lists_its_children_with_their_exit_codes():
    """An aggregate has no output of its own; what it can answer is what is under it and how it went."""
    # arrange
    pipeline = _planned_pipeline({"compile": 3})

    async def _drive():
        app = _StepApp(pipeline)
        async with app.run_test() as pilot:
            await app.workers.wait_for_complete()
            await pilot.pause()
            _focus_line(app, 1)     # build.prep
            await pilot.pause()
            return _details(app)

    # act
    rendered = asyncio.run(_drive())

    # assert
    assert "build.install" in rendered and "rc 0" in rendered
    assert "build.compile" in rendered and "rc 3" in rendered
    assert "install ran" not in rendered, "an aggregate must not pretend to have the child's output"


def test_the_root_row_explains_a_dependency_that_dedup_left_without_a_row():
    """Finding 2 of netctl#1276: an aggregate whose whole subtree was already planned is absent from the
    tree. The rule is right; the silence is not."""
    # arrange: bringup declares `build`, whose only dependency `prep` is planned before it
    manifest = """
words: 2
commands:
  install: { impl: "demo.impls:install", help: "Install host prereqs." }

ci:
  build:
    tasks:
      install: { command: "install" }
      prep: { help: "Install.", depends_on: ["install"] }
      build: { help: "The full build.", depends_on: ["prep"] }
cd:
  deploy:
    tasks:
      bringup: { help: "Full bring-up.", depends_on: ["prep", "build"] }
"""
    tree = manifest_load(manifest).plan_tree_for("bringup")
    steps = [Step(label=leaf.name, command=leaf.path, action=lambda: Outcome(rc=0, output=""))
             for leaf in tree.leaves()]
    pipeline = Pipeline("bringup", steps, False, tree, tree.path)

    async def _drive():
        app = _StepApp(pipeline)
        async with app.run_test() as pilot:
            await app.workers.wait_for_complete()
            await pilot.pause()
            _focus_line(app, 0)     # the root, deploy.bringup
            await pilot.pause()
            return _rows(app), _details(app)

    # act
    rows, rendered = asyncio.run(_drive())

    # assert: no row for `build` anywhere, and the parent that declared it names it by its BARE name -
    # asserting `"build" in rendered` would pass on the substring of any `build.*` row, including with the
    # bare-name half, which is the case this test exists for, deleted outright
    assert not any("build.build" in row or row.endswith(" build") for row in rows)
    assert "already planned earlier in this run, so it carries no row here: build" in rendered


def test_the_tree_auto_focuses_the_first_failure_when_the_run_is_done():
    # arrange: the SECOND leaf fails, so a working auto-focus has to move off the root
    pipeline = _planned_pipeline({"compile": 1})

    async def _drive():
        app = _StepApp(pipeline)
        async with app.run_test() as pilot:
            await app.workers.wait_for_complete()
            await pilot.pause()
            from textual.widgets import Tree
            return str(app.query_one("#steps", Tree).cursor_node.label), _details(app)

    # act
    label, rendered = asyncio.run(_drive())

    # assert
    assert "build.compile" in label, f"the first failure must be focused, got: {label}"
    assert "compile ran" in rendered


def test_the_tree_does_not_jump_anywhere_when_nothing_failed():
    """The negative case: auto-focus is for FAILURES, and `_on_done` must not move the cursor on a green
    run.

    si#148 changed where a green run leaves the cursor, and this test moved with it rather than being
    weakened. Follow mode takes the cursor to each step as it starts, so a run nobody touched ends on the
    LAST step - which is `_follow_to`'s doing and not `_on_done`'s. What is asserted is therefore that the
    cursor is where following left it, and not on some failure that does not exist."""
    # arrange
    pipeline = _planned_pipeline()

    async def _drive():
        app = _StepApp(pipeline)
        async with app.run_test() as pilot:
            await app.workers.wait_for_complete()
            await pilot.pause()
            from textual.widgets import Tree
            return str(app.query_one("#steps", Tree).cursor_node.label), app._follow

    # act
    label, following = asyncio.run(_drive())

    # assert
    assert following is True, "nobody touched this run, so it never stopped following itself"
    assert "deploy.up" in label, "the last step to run, which is where following left it"


def test_a_row_whose_text_did_not_change_is_not_written_again(monkeypatch):
    """Every finished leaf touches its ancestors, and an ancestor that stays RUNNING has nothing new to
    show. Textual's set_label marks every visible line of the node's subtree dirty, so writing the root
    unconditionally repaints the whole pane twice per step for no gain (measured on a 17-leaf plan: 978
    dirty-line marks against 120 when unchanged rows are elided)."""
    from textual.widgets.tree import TreeNode

    # arrange: 3 leaves under 2 aggregates, so the root stays RUNNING across most transitions
    pipeline = _planned_pipeline()
    # PER NODE, because global label uniqueness is a different claim: it would false-fail the moment two
    # steps share a label, and it would pass a run that repainted one row while eliding another's change
    writes: dict[int, list[str]] = {}
    original = TreeNode.set_label

    def recording(self, label):
        writes.setdefault(id(self), []).append(str(label))
        return original(self, label)

    monkeypatch.setattr(TreeNode, "set_label", recording)

    async def _drive():
        app = _StepApp(pipeline)
        async with app.run_test() as pilot:
            await app.workers.wait_for_complete()
            await pilot.pause()

    # act
    asyncio.run(_drive())

    # assert: no NODE was ever written a text it already showed, and the root went pending -> running -> ok
    # in two writes rather than one per leaf transition
    for node_writes in writes.values():
        assert all(new != previous for previous, new in zip(node_writes, node_writes[1:])), node_writes
    root_writes = [w for w in writes.values() if any("deploy.bringup" in text for text in w)]
    assert root_writes == [["↻ deploy.bringup", "✓ deploy.bringup  <0.1s"]], root_writes


def test_every_row_including_the_derived_ones_repaints_to_ok_when_the_run_finished():
    """Renamed from an "only once" claim it never made: this asserts the END state of the pane. The
    progressive half - an aggregate staying RUNNING until its LAST leaf is done - is the derivation's own
    behaviour and is pinned at the data layer, in test_orchestrator_rows.py."""
    # arrange
    pipeline = _planned_pipeline()

    async def _drive():
        app = _StepApp(pipeline)
        async with app.run_test() as pilot:
            await app.workers.wait_for_complete()
            await pilot.pause()
            return _rows(app)

    # act
    rows = asyncio.run(_drive())

    # assert: the derived rows carry the OK icon, not the pending dot they were mounted with
    assert all(row.startswith("✓") for row in rows), rows
    assert all(step.state == StepState.OK for step in pipeline.steps)


def test_a_pipeline_whose_root_IS_its_only_step_still_paints_and_streams():
    """`plan_tree_for` of an impl-bearing command returns a childless node, so the root row carries the
    step itself. Recording only the chains reached through `children` left that pipeline with no chain at
    all, and every reader no-opped in silence: the row kept its pending dot and the pane said "running"
    over a step that had already exited 0. `run_command` is public kernel API, so this shape is reachable
    without going through an aggregate."""
    # arrange
    manifest = """
words: 2
commands:
  seed: { impl: "demo.impls:seed", help: "Seed the lab." }

cd:
  deploy:
    tasks:
      seed: { command: "seed" }
"""
    tree = manifest_load(manifest).plan_tree_for("seed")
    assert tree.children == () and len(tree.leaves()) == 1, "the shape under test is a leaf-rooted tree"
    step = Step(label="seed", command="deploy.seed",
                stream=lambda emit: (emit("seeding site zh"), Outcome(rc=0, output="seeding site zh"))[1])
    pipeline = Pipeline("seed", [step], False, tree, tree.path)

    async def _drive():
        app = _StepApp(pipeline)
        async with app.run_test() as pilot:
            await app.workers.wait_for_complete()
            await pilot.pause()
            return _rows(app), _details(app)

    # act
    rows, rendered = asyncio.run(_drive())

    # assert: the single row reached OK, and its output is in the pane rather than a stale "(running…)"
    assert rows == ["✓ deploy.seed  <0.1s"], rows
    assert "seeding site zh" in rendered
    assert "(running" not in rendered and "(pending)" not in rendered


def test_the_flat_fallback_still_gives_every_step_a_working_row():
    """The count-mismatch degradation is pinned at the data layer; this pins that the TUI built on that
    shape still repaints and streams for EVERY step, rather than quietly losing the chains."""
    # arrange: the plan's three leaves against two steps, so build_rows drops to the flat shape
    tree = manifest_load(_NESTED_MANIFEST).plan_tree_for("bringup")
    pipeline = Pipeline("bringup", [
        Step(label="install", action=lambda: Outcome(rc=0, output="install ran")),
        Step(label="compile", action=lambda: Outcome(rc=4, output="compile blew up")),
    ], False, tree, tree.path)

    async def _drive():
        app = _StepApp(pipeline)
        async with app.run_test() as pilot:
            await app.workers.wait_for_complete()
            await pilot.pause()
            return _rows(app), _details(app)

    # act
    rows, rendered = asyncio.run(_drive())

    # assert: root plus both steps, each painted with its real outcome, and the failure auto-focused
    assert rows == ["✗ deploy.bringup  <0.1s", "✓ install  <0.1s", "✗ compile  <0.1s"], rows
    assert "compile blew up" in rendered


def test_the_tui_runner_skips_the_aborted_subtree_and_keeps_running_its_siblings():
    """Both runners must reach the same verdict for the same plan (netctl#1317). The headless half of this
    is pinned in test_orchestrator_steps.py; here the Textual worker has its own loop, which used to hold a
    single `stopped` latch and could therefore only express "stop the whole run"."""
    # arrange: `prep` stops on failure, the bring-up around it does not, and prep's first leaf dies
    manifest = """
words: 2
commands:
  install: { impl: "demo.impls:install", help: "Install host prereqs." }
  compile: { impl: "demo.impls:compile", help: "Compile the artefacts." }
  up: { impl: "demo.impls:up", help: "Deploy up." }

ci:
  build:
    tasks:
      install: { command: "install" }
      compile: { command: "compile" }
      prep:
        help: "Install + compile."
        depends_on: ["install", "compile"]
        stop_on_failure: true
cd:
  deploy:
    tasks:
      up: { command: "up" }
      bringup: { help: "Full bring-up.", depends_on: ["prep", "up"] }
"""
    tree = manifest_load(manifest).plan_tree_for("bringup")
    pipeline = Pipeline("bringup", [
        Step(label=leaf.name, command=leaf.path,
             action=lambda name=leaf.name: Outcome(rc=1 if name == "install" else 0, output=f"{name} ran"))
        for leaf in tree.leaves()], False, tree, tree.path)

    async def _drive():
        app = _StepApp(pipeline)
        async with app.run_test() as pilot:
            await app.workers.wait_for_complete()
            await pilot.pause()
            return _rows(app)

    # act
    rows = asyncio.run(_drive())

    # assert: prep's remaining leaf is skipped, prep's SIBLING still ran, and every row paints its
    # verdict - AND the skipped row carries no duration while every row that ran does (#52). `⊘
    # build.compile` bare is the assertion, not an omission: `0.0s` there would claim it finished
    # instantly instead of never starting.
    assert rows == ["✗ deploy.bringup  <0.1s", "✗ build.prep  <0.1s", "✗ build.install  <0.1s",
                    "⊘ build.compile", "✓ deploy.up  <0.1s"]
    assert [step.state for step in pipeline.steps] == [
        StepState.FAILED, StepState.SKIPPED, StepState.OK]


def test_the_details_pane_tells_a_skipped_step_which_subtree_stopped_it():
    """The headless runner prints `deploy.up stopped on a failure` beside every step it skips; the TUI used
    to show a bare ⊘ and nothing else, so the operator watching a forty-minute bring-up on a TTY - the one
    who most needs to know - never learned which subtree decided."""
    # arrange: prep stops on failure, its first leaf dies, and the cursor lands on the skipped row
    manifest = """
words: 2
commands:
  install: { impl: "demo.impls:install", help: "Install host prereqs." }
  compile: { impl: "demo.impls:compile", help: "Compile the artefacts." }
  up: { impl: "demo.impls:up", help: "Deploy up." }

ci:
  build:
    tasks:
      install: { command: "install" }
      compile: { command: "compile" }
      prep:
        help: "Install + compile."
        depends_on: ["install", "compile"]
        stop_on_failure: true
cd:
  deploy:
    tasks:
      up: { command: "up" }
      bringup: { help: "Full bring-up.", depends_on: ["prep", "up"] }
"""
    tree = manifest_load(manifest).plan_tree_for("bringup")
    pipeline = Pipeline("bringup", [
        Step(label=leaf.name, command=leaf.path,
             action=lambda name=leaf.name: Outcome(rc=1 if name == "install" else 0, output=""))
        for leaf in tree.leaves()], False, tree, tree.path)

    async def _drive():
        app = _StepApp(pipeline)
        async with app.run_test() as pilot:
            await app.workers.wait_for_complete()
            await pilot.pause()
            _focus_line(app, 3)     # build.compile, the skipped one
            await pilot.pause()
            return _details(app)

    # act
    rendered = asyncio.run(_drive())

    # assert
    assert "skipped: build.prep stopped on a failure" in rendered
    assert "(pending)" not in rendered, "a step that will never run must not still read as pending"


# --- copy and save: getting the text OUT of a pane that holds the mouse -----------------------------

def test_c_copies_the_focused_steps_output_to_the_clipboard():
    """Textual holds the mouse while it runs, so the terminal's own selection does not work and the
    output is visible and unreachable at once. `c` is the way out that does not involve a file."""
    async def scenario():
        app = _StepApp(_pipeline())
        async with app.run_test() as pilot:
            await pilot.pause()
            while any(s.state in (StepState.PENDING, StepState.RUNNING) for s in app.pipeline.steps):
                await pilot.pause(0.05)
            copied: list[str] = []
            app.copy_to_clipboard = copied.append
            await pilot.press("down", "down")
            await pilot.press("c")
            await pilot.pause()
            return copied, app._details_text(app._cursor_row())

    copied, shown = asyncio.run(scenario())
    # What is COPIED is what is DISPLAYED - asserted against the pane's own text rather than against a
    # guess about which row two `down` presses land on.
    assert copied == [shown]
    assert shown.startswith("$ ")


def test_s_writes_the_focused_steps_output_and_says_where():
    """The same text, for the case where the clipboard is not reachable - an SSH session whose terminal
    does not do OSC 52, a run someone wants to attach to a ticket."""
    async def scenario():
        app = _StepApp(_pipeline())
        async with app.run_test() as pilot:
            await pilot.pause()
            while any(s.state in (StepState.PENDING, StepState.RUNNING) for s in app.pipeline.steps):
                await pilot.pause(0.05)
            saved: list[tuple] = []
            notes: list[str] = []
            app._save_details_to = lambda ident, text: (saved.append((ident, text)), "/tmp/x.log")[1]
            app.notify = lambda message, **kw: notes.append(message)
            await pilot.press("down", "down")
            await pilot.press("s")
            await pilot.pause()
            return saved, notes

    saved, notes = asyncio.run(scenario())
    assert len(saved) == 1
    assert any("/tmp/x.log" in note for note in notes)


# --- the bottom bar: what is ACTIVE, whatever the cursor is doing (si#148 items 2 and 8) -------------

def _status(app) -> str:
    from textual.widgets import Static
    return str(app.query_one("#status", Static).content)


class _Clock:
    """A clock the TEST holds and moves, so an elapsed counter is asserted at a stated instant instead of
    watched with a sleep - `simplon.tasks.allure.report_filename`'s injectable `now`, one layer down."""

    def __init__(self) -> None:
        self.at = 0.0

    def __call__(self) -> float:
        return self.at


def _blocking_pipeline(release: "threading.Event") -> Pipeline:
    """A two-leaf plan whose FIRST step blocks until the test lets it go, so the run can be observed
    mid-flight rather than after the fact."""
    tree = manifest_load(_NESTED_MANIFEST).plan_tree_for("prep")
    steps = []
    for index, leaf in enumerate(tree.leaves()):
        if index == 0:
            def action(event=release) -> Outcome:
                event.wait(5.0)
                return Outcome(rc=0, output="held")
        else:
            def action() -> Outcome:                      # type: ignore[misc]
                return Outcome(rc=0, output="ran")
        steps.append(Step(label=leaf.name, command=leaf.path, action=action))
    return Pipeline("prep", steps, False, tree, tree.path)


async def _until_running(pilot, pipeline: Pipeline, tries: int = 250) -> None:
    """Wait for the worker thread to enter the first step - BOUNDED, and failing with a sentence rather
    than hanging.

    An unbounded `while` here would turn a future regression that stalls the worker into a CI timeout with
    no diagnosis attached, which is the same defect class as a green verdict that lies: the test would
    stop saying anything at all. 250 x 20ms is five seconds, two orders of magnitude above what this
    actually takes, and it is a ceiling rather than a delay - nothing waits for it in the normal case."""
    for _ in range(tries):
        if pipeline.steps[0].state == StepState.RUNNING:
            return
        await pilot.pause(0.02)
    raise AssertionError(f"the worker never entered step 0; it is {pipeline.steps[0].state}")


def test_the_bar_names_the_running_step_while_the_cursor_is_somewhere_else(monkeypatch):
    """THE feature. Both panes follow the cursor, so an operator who navigated away had nothing left that
    said what was running - which is the question asked immediately before someone presses Ctrl-C."""
    import threading

    clock = _Clock()
    monkeypatch.setattr(steps_mod, "clock", clock)
    release = threading.Event()
    pipeline = _blocking_pipeline(release)

    async def scenario():
        app = _StepApp(pipeline)
        async with app.run_test() as pilot:
            await pilot.pause()
            await _until_running(pilot, pipeline)
            # arrange: the operator navigates AWAY from the running step, to the root
            _focus_line(app, 0)
            clock.at = 12.0
            app._tick()
            await pilot.pause()
            shown = _status(app)
            cursor = app._cursor_row()
            release.set()
            await app.workers.wait_for_complete()
            return shown, cursor

    # act
    shown, cursor = asyncio.run(scenario())

    # assert: the cursor really is elsewhere - on the root aggregate, not on the running leaf - and the
    # bar answers anyway
    assert cursor is not None and cursor.label == "build.prep"
    assert "build.install" in shown, f"the bar must name the running step, got: {shown}"
    assert "12.0s…" in shown, f"the bar must say how long it has been running, got: {shown}"
    assert "run 12.0s" in shown, f"the bar must carry the RUN's own clock too, got: {shown}"


def test_the_bar_carries_the_verdict_once_the_run_is_over():
    async def scenario():
        app = _StepApp(_planned_pipeline({"compile": 1}))
        async with app.run_test() as pilot:
            await app.workers.wait_for_complete()
            await pilot.pause()
            return _status(app)

    shown = asyncio.run(scenario())
    assert "1 of 3 steps failed" in shown, shown


def test_the_bar_is_never_blank_not_even_before_the_first_step(monkeypatch):
    """A bar that empties reads as a broken widget, and `on_mount` paints before the worker thread has
    entered the first step."""
    import threading

    release = threading.Event()
    pipeline = _blocking_pipeline(release)

    async def scenario():
        app = _StepApp(pipeline)
        shown_at_mount: list[str] = []
        original = app._repaint_status

        def record() -> None:
            original()
            shown_at_mount.append(_status(app))

        app._repaint_status = record
        async with app.run_test() as pilot:
            await pilot.pause()
            release.set()
            await app.workers.wait_for_complete()
            return shown_at_mount

    shown = asyncio.run(scenario())
    assert shown and all(line.strip() for line in shown), shown


def test_the_running_rows_own_label_counts_up_without_the_test_sleeping(monkeypatch):
    """si#148 item 2: while a step runs its row carried nothing at all, so 'compiling for three minutes'
    and 'hung' looked identical. The counter is driven by the injected clock, never by a sleep."""
    import threading

    clock = _Clock()
    monkeypatch.setattr(steps_mod, "clock", clock)
    release = threading.Event()
    pipeline = _blocking_pipeline(release)

    async def scenario():
        app = _StepApp(pipeline)
        async with app.run_test() as pilot:
            await pilot.pause()
            await _until_running(pilot, pipeline)
            before = app._row(0)
            clock.at = 12.0
            app._tick()
            await pilot.pause()
            after = app._row(0)
            release.set()
            await app.workers.wait_for_complete()
            return before, after

    before, after = asyncio.run(scenario())
    assert before == "↻ build.install  <0.1s…", before
    assert after == "↻ build.install  12.0s…", after
    assert "…" in after, "a running row's number must not be readable as a finished one"


def test_the_bar_follows_the_runs_state_in_its_css_class():
    async def scenario():
        app = _StepApp(_planned_pipeline({"compile": 1}))
        async with app.run_test() as pilot:
            await app.workers.wait_for_complete()
            await pilot.pause()
            from textual.widgets import Static
            return set(app.query_one("#status", Static).classes)

    classes = asyncio.run(scenario())
    assert "-failed" in classes, classes


def test_the_tui_path_leaves_the_same_transcript_behind(tmp_path, monkeypatch):
    """si#148 item 3, the other half of the both-paths decision: `run_pipeline` writes AFTER `App.run()`
    returns, so a run the operator quit half way through still leaves a record of what did happen."""
    from simplon.manifest import context
    from simplon.manifest.context import ProductContext
    from simplon.ui.tui import run_pipeline

    # arrange: a TTY, a registered product, and an app that quits itself the moment the run is done
    monkeypatch.setattr(context, "_current", ProductContext("cleon", tmp_path, tmp_path / "cleon.yaml"))
    monkeypatch.setattr("sys.stdout.isatty", lambda: True)
    pipeline = _planned_pipeline({"compile": 1})
    real_on_done = _StepApp._on_done

    def quit_when_done(self) -> None:
        real_on_done(self)
        self.exit()

    monkeypatch.setattr(_StepApp, "_on_done", quit_when_done)

    # act
    rc = run_pipeline(pipeline)

    # assert
    assert rc == 1
    written = tmp_path / "build" / "logs" / "run-transcript.log"
    assert written.is_file(), "the TUI path must leave the same artefact the headless path does"
    text = written.read_text(encoding="utf-8")
    assert "=== simplon run transcript: bringup ===" in text
    assert "✗ build.compile  rc 1" in text


# --- follow mode (si#148 item 1) ----------------------------------------------------------------------

def test_the_cursor_follows_each_step_as_it_starts():
    """`on_mount` showed the root and the cursor stayed wherever it was, so an operator who touched
    nothing watched an aggregate listing while the interesting output went past unseen - `_on_line` only
    writes a live line when that step's own row is highlighted."""
    seen: list[str] = []

    async def scenario():
        pipeline = _planned_pipeline()
        app = _StepApp(pipeline)
        original = app._follow_to

        def record(index: int) -> None:
            original(index)
            row = app._cursor_row()
            if row is not None:
                seen.append(row.label)

        app._follow_to = record
        async with app.run_test() as pilot:
            await app.workers.wait_for_complete()
            await pilot.pause()

    asyncio.run(scenario())
    assert seen == ["build.install", "build.compile", "deploy.up"], seen


def test_navigating_by_hand_switches_following_off():
    import threading

    release = threading.Event()
    pipeline = _blocking_pipeline(release)

    async def scenario():
        app = _StepApp(pipeline)
        async with app.run_test() as pilot:
            await pilot.pause()
            # mid-run, so there is somewhere below the cursor to navigate TO
            await _until_running(pilot, pipeline)
            before = app._follow
            await pilot.press("down")
            await pilot.pause()
            after = app._follow
            release.set()
            await app.workers.wait_for_complete()
            return before, after

    before, after = asyncio.run(scenario())
    assert before is True, "a run nobody has touched follows itself"
    assert after is False, "the moment the operator navigates, the app stops moving the cursor"


def test_the_follow_key_switches_it_back_on_and_the_cursor_jumps_to_what_is_running(monkeypatch):
    import threading

    release = threading.Event()
    pipeline = _blocking_pipeline(release)

    async def scenario():
        app = _StepApp(pipeline)
        async with app.run_test() as pilot:
            await pilot.pause()
            await _until_running(pilot, pipeline)
            _focus_line(app, 0)                  # the operator navigates away, following stops
            await pilot.pause()
            off = app._follow
            await pilot.press("f")               # ... and asks for it back
            await pilot.pause()
            on, row = app._follow, app._cursor_row()
            release.set()
            await app.workers.wait_for_complete()
            return off, on, row

    off, on, row = asyncio.run(scenario())
    assert off is False
    assert on is True
    assert row is not None and row.label == "build.install", \
        "resuming follow does not wait for the next step - it goes to what is running now"


# --- finding a failure in a tree of forty (si#148 item 5) ---------------------------------------------

def _scattered_pipeline() -> Pipeline:
    """Failures among passes, which is the shape the ticket describes: scanning icons is the only way to
    find them today."""
    return _planned_pipeline({"install": 1, "up": 1})


def test_n_walks_the_failures_and_wraps():
    async def scenario():
        app = _StepApp(_scattered_pipeline())
        async with app.run_test() as pilot:
            await app.workers.wait_for_complete()
            await pilot.pause()
            _focus_line(app, 0)                       # start from the root, deliberately
            await pilot.pause()
            landed = []
            for _ in range(3):
                await pilot.press("n")
                await pilot.pause()
                row = app._cursor_row()
                landed.append(row.label if row is not None else None)
            return landed

    landed = asyncio.run(scenario())
    assert landed == ["build.install", "deploy.up", "build.install"], landed


def test_n_on_a_green_run_says_so_rather_than_moving_the_cursor_somewhere_arbitrary():
    async def scenario():
        app = _StepApp(_planned_pipeline())
        notes: list[str] = []
        app.notify = lambda message, **kw: notes.append(message)
        async with app.run_test() as pilot:
            await app.workers.wait_for_complete()
            await pilot.pause()
            _focus_line(app, 0)
            await pilot.press("n")
            await pilot.pause()
            row = app._cursor_row()
            return notes, row

    notes, row = asyncio.run(scenario())
    assert any("no failure" in note for note in notes), notes
    assert row is not None and row.label == "deploy.bringup", "the cursor stayed where it was"


def test_slash_filters_the_tree_to_the_matching_rows_and_the_rows_that_carry_them():
    async def scenario():
        app = _StepApp(_planned_pipeline())
        async with app.run_test() as pilot:
            await app.workers.wait_for_complete()
            await pilot.pause()
            await pilot.press("/")
            await pilot.press(*"compile")
            await pilot.pause()
            filtered = _rows(app)
            await pilot.press("/")                # toggles the box shut and clears the filter
            await pilot.pause()
            return filtered, _rows(app)

    filtered, restored = asyncio.run(scenario())
    # the match, plus the ancestors that carry it, and nothing else
    assert [row.split(" ", 1)[1].split("  ")[0] for row in filtered] == \
        ["deploy.bringup", "build.prep", "build.compile"], filtered
    assert len(restored) == 5, restored


def test_a_filter_that_matches_nothing_leaves_the_root_rather_than_an_empty_pane():
    async def scenario():
        app = _StepApp(_planned_pipeline())
        async with app.run_test() as pilot:
            await app.workers.wait_for_complete()
            await pilot.pause()
            await pilot.press("/")
            await pilot.press(*"zzz")
            await pilot.pause()
            return _rows(app), app._cursor_row()

    rows, cursor = asyncio.run(scenario())
    assert len(rows) == 1, rows
    assert cursor is not None, "a pane with no cursor has nothing to show on the right"


def test_a_run_keeps_painting_through_a_filter_that_hides_the_running_row(monkeypatch):
    """The filter remounts the tree, so a step finishing while a filter is up finds no node of its own.
    Five readers already tolerate a missing chain by design (`_mount_tree`); this asserts the filter does
    not turn that tolerance into a wrong row."""
    import threading

    release = threading.Event()
    pipeline = _blocking_pipeline(release)

    async def scenario():
        app = _StepApp(pipeline)
        async with app.run_test() as pilot:
            await pilot.pause()
            await _until_running(pilot, pipeline)
            await pilot.press("/")
            await pilot.press(*"zzz")             # hides everything, the running step included
            await pilot.pause()
            release.set()
            await app.workers.wait_for_complete()
            await pilot.pause()
            await pilot.press("/")                # clear it again
            await pilot.pause()
            return _rows(app)

    rows = asyncio.run(scenario())
    assert any("✓ build.install" in row for row in rows), rows


def test_every_new_key_is_in_the_footer():
    """A binding nobody can discover is a binding nobody uses. Asserted against what the footer really
    renders - `Screen.active_bindings` filtered by `show` - rather than against the BINDINGS literal,
    which says what was declared and not what a reader can see."""
    async def scenario():
        app = _StepApp(_planned_pipeline())
        async with app.run_test() as pilot:
            await app.workers.wait_for_complete()
            await pilot.pause()
            return {key for key, active in app.screen.active_bindings.items()
                    if active.binding.show}

    shown = asyncio.run(scenario())
    # `slash` is Textual's own name for the key; what the footer renders is the description beside it.
    assert {"f", "n", "slash"} <= shown, shown


# --- the details pane's scroll (si#148 item 6) --------------------------------------------------------

def _long_output_pipeline() -> Pipeline:
    """Two steps, each printing far more than a pane can hold, so there is somewhere to scroll TO."""
    tree = manifest_load(_NESTED_MANIFEST).plan_tree_for("prep")
    steps = [Step(label=leaf.name, command=leaf.path,
                  action=lambda name=leaf.name: Outcome(
                      rc=0, output="\n".join(f"{name} line {n}" for n in range(200))))
             for leaf in tree.leaves()]
    return Pipeline("prep", steps, False, tree, tree.path)


def _details_log(app):
    from textual.widgets import RichLog
    return app.query_one("#details", RichLog)


async def _settled(pilot, probe, seconds: float = 10.0) -> bool:
    """Pump the app until `probe()` is truthy, bounded, and hand back what it last returned.

    EVERY read of a scroll position in this file that expects one goes through it, and the reason
    was measured out of the pinned Textual (8.2.8) rather than guessed (si#169). `Widget.scroll_to` and
    `Widget.scroll_end` move NOTHING when they are called: both end in
    `call_after_refresh(self._scroll_to, ...)` unless `immediate=True`, and the framework says in that
    branch why - the layout has to settle first, or `max_scroll_y` is not yet the real one. The screen
    drains those callbacks only after a frame, and `Screen._on_idle` declines to drain them at all while
    a repaint is outstanding, which is exactly the state a pane that was just cleared and rewritten is
    in. A bare `await pilot.pause()` sleeps one `SLEEP_GRANULARITY` - 20 ms - and hands back; the
    screen's own update timer runs at 1/60 s. The read on the next line is therefore a 20-against-17
    race, and that is the whole of si#169: on unmodified main under four competing CPU hogs the
    ticket's test went red in 8 of 40 and again in 10 of 40 runs, where the full suite was green 12 of 12
    and this module alone 30 of 30. An instrumented copy found the pane sitting at offset 0 of 61 at the
    instant the test read it in 20 of 50 loaded runs.

    IT IS THE TEST AND NOT THE RUNNER, and that is measured rather than argued, because the brief asks
    for the opposite outcome to be considered: timed under the same four hogs, the pane reached 61 of 61
    between 3.0 and 11.1 ms after the read, every time - inside one 60 Hz frame. Nobody watching a
    terminal sees that, and the alternative in `tui.py` would be `scroll_end(immediate=True)`, which
    Textual's own comment in that branch rules out: the layout has to settle first or `max_scroll_y` is
    not the real one, and landing somewhere that is not the end is exactly the defect si#162 fixed.

    The assertion stays exactly as strong. What a reader asks is "did the pane get there", never "was it
    there within one frame", and a deadline that expires still fails: reverted to the pre-si#162
    behaviour the pane goes to the TOP of the output and stays there, so this waits the full `seconds`
    and the caller's assert fires unchanged."""
    deadline = time.monotonic() + seconds
    result = probe()
    while not result and time.monotonic() < deadline:
        await pilot.pause(0.02)
        result = probe()
    return result


async def _pending_scrolls_applied(log, seconds: float = 10.0) -> None:
    """Return once every scroll the APP has already asked for on `log` has been applied. A test that
    scrolls the pane by hand has to wait for this first, or its own scroll is not the last word.

    A second race and not the same one twice (si#169), and it is the one that survived the first fix.
    `_focus_line` only assigns `Tree.cursor_line`; the highlight is POSTED and bubbles through the tree
    before the app's handler sees it, and `_begin_details` and the one-second `_refresh_open_aggregate`
    repaint the pane on their own account too. Whenever one of those got its `scroll_to` in AFTER the
    test's, both were applied in that order and the pane ended where the APP wanted it. Measured over 120
    loaded runs with only the deferred-scroll wait in place: `..._survives_a_trip_to_another_row_and_back`
    came back at 181 instead of 42 five times, `..._is_not_yanked_back_by_the_next_line` read 182 instead
    of 10 five times, and `..._does_not_drag_a_reader_back_to_the_bottom` went to 21 instead of 5 twice -
    every one of them that pane's maximum offset, which is the signature of the app's own scroll landing
    last.

    Deterministic rather than timed, which is why this one polls nothing: `Widget.wait_for_refresh` queues
    one more `call_after_refresh` BEHIND the ones already waiting and waits for it, and the screen invokes
    them in arrival order. Bounded all the same, so a runner that stops refreshing fails here instead of
    hanging."""
    await asyncio.wait_for(log.wait_for_refresh(), seconds)


def test_a_reader_who_scrolled_up_is_not_yanked_back_by_the_next_line():
    """MEASURED first, from `RichLog.write`: `auto_scroll` defaults to True and its `scroll_end` branch is
    unconditional - it never asks where the reader is. So every line a running step emitted pulled a
    reader who had scrolled up back to the bottom, and following a running step by READING it was
    impossible. This test was red against that before the fix."""
    async def scenario():
        app = _StepApp(_long_output_pipeline())
        async with app.run_test(size=(100, 24)) as pilot:
            await app.workers.wait_for_complete()
            await pilot.pause()
            _focus_line(app, 1)                       # build.install, with 200 lines behind it
            await pilot.pause()
            log = _details_log(app)
            await _pending_scrolls_applied(log)        # so the test's own scroll is the last word
            log.scroll_to(y=10, animate=False)
            await _settled(pilot, lambda: log.scroll_offset.y == 10)
            before = log.scroll_offset.y
            app._on_line(0, "a line arriving while the reader is elsewhere")
            # A bare pause is enough on THIS side, and that is measured rather than assumed: a poll
            # cannot wait for a negative, so the question is whether the read can go green because a
            # wrong scroll had not landed yet. Against the si#148 item 6 regression itself - `auto_scroll`
            # back on and `_on_line` writing without the sticky bottom - this read was red in 10 of 10
            # runs and in 20 of 20 under four CPU hogs. The app is quiet here; the flake above needed a
            # burst of eighty `call_from_thread` messages in flight to lose the frame (si#169).
            await pilot.pause()
            return before, log.scroll_offset.y

    before, after = asyncio.run(scenario())
    assert before == 10, f"the test itself has to have scrolled, got {before}"
    assert after == before, "a line must not move a reader who is not at the bottom"


def test_a_reader_who_is_at_the_bottom_keeps_being_carried_along():
    """The other half, and the reason this is a sticky bottom rather than auto_scroll switched off: an
    operator watching the tail of a running step must go on seeing the tail."""
    async def scenario():
        app = _StepApp(_long_output_pipeline())
        async with app.run_test(size=(100, 24)) as pilot:
            await app.workers.wait_for_complete()
            await pilot.pause()
            _focus_line(app, 1)
            await pilot.pause()
            log = _details_log(app)
            await _pending_scrolls_applied(log)        # so the test's own scroll is the last word
            log.scroll_end(animate=False)
            await _settled(pilot, lambda: log.is_vertical_scroll_end)
            app._on_line(0, "the newest line")
            # The sticky bottom's own `scroll_end` is deferred like every other, and the line it just
            # wrote moved `max_scroll_y` one further away, so the tail is reached a frame later. This is
            # the one of the five that never went red in 40 loaded runs, and it is the same shape as the
            # four that did - see `_settled`.
            return await _settled(pilot, lambda: log.is_vertical_scroll_end)

    assert asyncio.run(scenario()) is True


def test_the_scroll_position_survives_a_trip_to_another_row_and_back():
    """`_show_details` clears the pane and rewrites it, so somebody who found a place in a long step's
    output, looked elsewhere and came back had to find it again."""
    async def scenario():
        app = _StepApp(_long_output_pipeline())
        async with app.run_test(size=(100, 24)) as pilot:
            await app.workers.wait_for_complete()
            await pilot.pause()
            _focus_line(app, 1)                       # build.install
            await pilot.pause()
            log = _details_log(app)
            await _pending_scrolls_applied(log)        # so the test's own scroll is the last word
            log.scroll_to(y=42, animate=False)
            # Before the cursor may move: `_show_details` writes down where the reader was in the row it
            # is LEAVING, so a scroll that has not landed yet would have it remember 0 and this test
            # would then assert that 0 survived a round trip.
            await _settled(pilot, lambda: log.scroll_offset.y == 42)
            found = log.scroll_offset.y
            _focus_line(app, 2)                       # build.compile - a different row entirely
            # Both waits name the ROW the pane must be showing, and that is measured rather than tidy.
            # Written as the offset alone, the second one was satisfied by a pane neither highlight had
            # reached yet - it was still on build.install at 42, so the round trip the test is about had
            # not happened and the read went green: 2 of 20 loaded runs against a `_show_details` with the
            # reader's place taken out of it, which is the one regression this test exists for (si#169).
            await _settled(pilot, lambda: "compile line" in _details(app))
            _focus_line(app, 1)                       # ... and back
            await _settled(pilot, lambda: "install line" in _details(app)
                           and _details_log(app).scroll_offset.y == found)
            return found, _details_log(app).scroll_offset.y

    found, back = asyncio.run(scenario())
    assert found == 42, found
    assert back == found, f"the reader's place must survive the round trip, was {found}, came back {back}"


# --- state as colour, additively (si#148 item 7) ------------------------------------------------------

def _node_style(app, index: int):
    """The Rich style the LEFT pane really rendered step `index`'s row with."""
    return app._chain_nodes[index][-1].label.style


def test_a_failed_row_is_red_and_bold_so_it_is_findable_in_a_tree_of_forty():
    async def scenario():
        app = _StepApp(_planned_pipeline({"compile": 1}))
        async with app.run_test() as pilot:
            await app.workers.wait_for_complete()
            await pilot.pause()
            return _node_style(app, 1), app.current_theme.error

    style, error = asyncio.run(scenario())
    assert style.color is not None and style.color.name.lower() == error.lower(), style
    assert style.bold, "bold as well as red - finding one row among forty is the whole item"


def test_a_passing_row_is_green_and_a_pending_one_is_merely_dim(monkeypatch):
    import threading

    release = threading.Event()
    pipeline = _blocking_pipeline(release)

    async def scenario():
        app = _StepApp(pipeline)
        async with app.run_test() as pilot:
            await pilot.pause()
            await _until_running(pilot, pipeline)
            running, pending = _node_style(app, 0), _node_style(app, 1)
            release.set()
            await app.workers.wait_for_complete()
            await pilot.pause()
            return running, pending, _node_style(app, 0), app.current_theme

    running, pending, done, theme = asyncio.run(scenario())
    assert running.color is not None and running.color.name.lower() == theme.warning.lower()
    assert pending.color is None and pending.dim, "nothing has happened; a colour here spends attention"
    assert done.color is not None and done.color.name.lower() == theme.success.lower()


def test_the_glyphs_stay_so_a_colour_is_never_the_only_channel():
    """A state that is only a colour is invisible to a reader with a colour vision deficiency, to a
    terminal with a broken palette and to a log file."""
    async def scenario():
        app = _StepApp(_planned_pipeline({"compile": 1}))
        async with app.run_test() as pilot:
            await app.workers.wait_for_complete()
            await pilot.pause()
            return _rows(app)

    rows = asyncio.run(scenario())
    assert any(row.startswith("✗ ") for row in rows), rows
    assert any(row.startswith("✓ ") for row in rows), rows


def test_the_plain_text_paths_carry_no_markup_at_all():
    """The other half, and it is the one that would go wrong silently: `STATE_ICON` is shared with the
    HEADLESS renderer, and the run transcript is a file somebody attaches to a ticket. Colour belongs
    where the widget is rendered, never in the shared label helper."""
    from simplon.kernel.steps import build_rows, render_tree, transcript

    # arrange
    pipeline = _planned_pipeline({"compile": 1})
    steps_mod.run_headless(pipeline, verbose=False)
    # act
    text = "\n".join(render_tree(build_rows(pipeline)) + transcript(pipeline, header=[]))
    # assert
    assert "\x1b" not in text, "no ANSI escape reaches a CI log or a transcript"
    assert "[bold" not in text and "[/" not in text, "no rich markup either"


def test_a_row_label_stays_a_plain_string_so_painted_can_still_compare_it():
    """`_refresh_row` writes a node only when the text really changed, and it compares what `_label`
    returned. Comparing objects instead of content would repaint every row on every tick, or none."""
    app = _StepApp(_planned_pipeline())
    label = app._label(app.rows)
    assert isinstance(label, str), type(label)


def test_changing_the_theme_repaints_the_rows_in_the_new_themes_colours():
    async def scenario():
        app = _StepApp(_planned_pipeline({"compile": 1}))
        async with app.run_test() as pilot:
            await app.workers.wait_for_complete()
            await pilot.pause()
            before = _node_style(app, 1).color.name
            # A theme of the test's own, not one of Textual's: several built-in themes happen to share
            # an error colour (textual-light and textual-dark are both #ba3c5b), so a swap between them
            # would assert nothing at all.
            from textual.theme import Theme
            app.register_theme(Theme(name="probe", primary="#112233", error="#ff00ff",
                                     success="#00ff00", warning="#ffaa00"))
            app.theme = "probe"
            await pilot.pause()
            return before, _node_style(app, 1).color.name, app.current_theme.error

    before, after, error = asyncio.run(scenario())
    assert after.lower() == error.lower(), (after, error)
    assert after != before, "the whole point of reading the theme is that it follows the theme"


# --- the command palette (si#148 item 9) --------------------------------------------------------------

def test_every_action_this_runner_has_is_in_the_command_palette():
    """A footer holds about five bindings before it becomes noise. The palette is where somebody FINDS
    an action instead of remembering a key."""
    async def scenario():
        app = _StepApp(_planned_pipeline())
        async with app.run_test() as pilot:
            await app.workers.wait_for_complete()
            await pilot.pause()
            return [command.title for command in app.get_system_commands(app.screen)]

    titles = asyncio.run(scenario())
    for wanted in ("Follow", "Next failure", "Filter", "Copy", "Save", "Transcript"):
        assert any(wanted in title for title in titles), (wanted, titles)


def test_the_theme_picker_comes_free_with_the_palette():
    """Textual's own system commands are kept, so the answer to a terminal whose palette makes our green
    unreadable costs nothing: the operator picks another theme and the rows follow it."""
    async def scenario():
        app = _StepApp(_planned_pipeline())
        async with app.run_test() as pilot:
            await app.workers.wait_for_complete()
            await pilot.pause()
            return [command.title for command in app.get_system_commands(app.screen)]

    titles = asyncio.run(scenario())
    assert "Theme" in titles, titles


def test_the_palette_can_write_the_transcript_before_the_run_is_over(tmp_path, monkeypatch):
    from simplon.manifest import context
    from simplon.manifest.context import ProductContext

    monkeypatch.setattr(context, "_current", ProductContext("cleon", tmp_path, tmp_path / "cleon.yaml"))

    async def scenario():
        app = _StepApp(_planned_pipeline({"compile": 1}))
        notes: list[str] = []
        app.notify = lambda message, **kw: notes.append(message)
        async with app.run_test() as pilot:
            await app.workers.wait_for_complete()
            await pilot.pause()
            app.action_save_transcript()
            await pilot.pause()
            return notes

    notes = asyncio.run(scenario())
    written = tmp_path / "build" / "logs" / "run-transcript.log"
    assert written.is_file(), notes
    assert "✗ build.compile" in written.read_text(encoding="utf-8")


def test_following_puts_the_live_lines_in_front_of_an_operator_who_touched_nothing():
    """si#148 item 1's stated payoff, asserted rather than argued: `_on_line` writes a live line only when
    that step's own row is highlighted (si#144 mechanism A), so an untouched run showed an aggregate
    listing while the output went past unseen. With the cursor following the run, the common case is
    covered - and mechanism A is still there for the operator who navigates away, which is what the bar
    exists for."""
    tree = manifest_load(_NESTED_MANIFEST).plan_tree_for("prep")

    def streaming(emit):
        emit("configure: checking for a C compiler")
        emit("configure: yes")
        return Outcome(rc=0, output="configure: checking for a C compiler\nconfigure: yes")

    steps = [Step(label=leaf.name, command=leaf.path,
                  stream=(streaming if index == 0 else lambda emit: Outcome(rc=0, output="")))
             for index, leaf in enumerate(tree.leaves())]
    pipeline = Pipeline("prep", steps, False, tree, tree.path)

    seen: list[str] = []

    async def scenario():
        app = _StepApp(pipeline)
        original = app._on_line

        def record(index: int, line: str) -> None:
            original(index, line)
            seen.append(_details(app))

        app._on_line = record
        async with app.run_test() as pilot:
            await app.workers.wait_for_complete()
            await pilot.pause()

    asyncio.run(scenario())
    assert seen, "no line was ever streamed - the test is not exercising the path"
    assert "checking for a C compiler" in seen[-1], seen[-1]


def test_a_row_highlighted_mid_run_shows_what_the_step_has_already_produced(tmp_path):
    """si#144 mechanism A, driven the way the ticket specifies: run a step that produces output slowly,
    keep a DIFFERENT row highlighted while it does, then highlight the step's own row and read the pane.

    si#148's follow mode covers the operator who touches nothing - the cursor rides the running step and
    `_on_line` writes each line as it arrives. This is the operator who navigated away and came back,
    for whom the pane used to say `(running…)` and nothing else, however much the step had printed.

    A REAL child through the real `run_stream`, not a fake stream action: what broke here was the
    plumbing between the reader and the pane, and a fake action does not have any. The child waits for a
    file rather than sleeping, so what is asserted is "before it exited" and not "faster than this
    machine".
    """
    from simplon.kernel.steps import argv_step

    release = tmp_path / "release"
    slow = argv_step("slow", ["sh", "-c",
                              f"printf 'compiling one\\ncompiling two\\n'; "
                              f"while [ ! -f {release} ]; do sleep 0.02; done; echo done"],
                     command="build.compile")
    pipeline = Pipeline("smoke", [
        slow,
        Step(label="after", command="deploy.up", action=lambda: Outcome(rc=0, output="up")),
    ])

    async def _drive():
        app = _StepApp(pipeline)
        async with app.run_test() as pilot:
            deadline = time.monotonic() + 10       # a deadline, so a broken backlog FAILS and never hangs
            while len(slow.live) < 2 and time.monotonic() < deadline:
                await pilot.pause()
            _focus_line(app, 2)                    # the OTHER row, while the first step is still running
            await pilot.pause()
            _focus_line(app, 1)                    # ... and back to the running step
            await pilot.pause()
            mid_run = _details(app)
            release.write_text("go", encoding="utf-8")
            await app.workers.wait_for_complete()
            return mid_run

    # act
    rendered = asyncio.run(_drive())

    # assert: the backlog is there, and the pane is not claiming it has nothing
    assert "compiling one" in rendered
    assert "compiling two" in rendered
    assert "(running…)" not in rendered


# --- si#162: the state alphabet and the tree's own alphabet must not overlap ---------------------------

def _tree_own_alphabet() -> set[str]:
    """Every character a Textual `Tree` puts on a row BY ITSELF, read out of the pinned version rather
    than typed here: the two node icons and every guide variant in `Tree.LINES` - the default `│ └─ ├─`,
    the BOLD `┃ ┗━ ┣━` (reachable, because `_state_styles` renders a FAILED row bold) and the double one.
    """
    from textual.widgets import Tree
    chars = set(Tree.ICON_NODE + Tree.ICON_NODE_EXPANDED)
    for variant in Tree.LINES.values():
        chars |= set("".join(variant))
    return {ch for ch in chars if not ch.isspace()}


def test_no_state_icon_is_a_character_the_tree_already_draws():
    """si#162's first half, and the reason it is asserted over the WHOLE table rather than for RUNNING
    alone: `STATE_ICON[RUNNING]` was `▶`, which is exactly `Tree.ICON_NODE`, so a running row with
    children rendered `├── ▶ ▶ win2019   13m51s…` - two identical arrows, two unrelated meanings, on
    precisely the rows that carry work.

    Checking the other four was the ticket's own instruction and not a courtesy: `·`, `✓`, `✗` and `⊘`
    are clear, but "confirm rather than assume" is what this assertion is for, and it is what keeps the
    next glyph anybody adds from re-opening the collision silently.

    IT COVERS BOTH TABLES since si#161, which added the ASCII twin a stream that cannot encode the
    glyphs gets. That table is not rendered in a `Tree` today - it is the headless print's alphabet -
    but the property si#162 protects is about the VOCABULARY, and a second vocabulary nobody asserts on
    is exactly how the first one got `▶`. It is checked per CHARACTER because its spellings are words,
    so a `·` or a `─` sneaking into one would not be caught by asking whether the whole word is in the
    set."""
    from simplon.kernel.steps import STATE_ICON, STATE_ICON_ASCII
    drawn = _tree_own_alphabet()
    for table, name in ((STATE_ICON, "STATE_ICON"), (STATE_ICON_ASCII, "STATE_ICON_ASCII")):
        collisions = {state: icon for state, icon in table.items()
                      if any(ch in drawn for ch in icon)}
        assert not collisions, f"{name}: these are also drawn by the tree itself: {collisions}"


def test_a_running_row_with_children_shows_one_arrow_and_it_is_the_trees(monkeypatch):
    """The screenshot, reproduced: the row REALLY RENDERED for a collapsed aggregate whose child is
    running. Asserted against the strip the widget produced, not against `_label` - the collision only
    exists once the tree has added its own icon, so a test that reads our text alone cannot see it."""
    import threading

    release = threading.Event()
    pipeline = _blocking_pipeline(release)

    async def scenario():
        app = _StepApp(pipeline)
        async with app.run_test(size=(60, 20)) as pilot:
            await pilot.pause()
            await _until_running(pilot, pipeline)
            from textual.widgets import Tree
            tree = app.query_one("#steps", Tree)
            tree.root.collapse()          # the state the screenshot was in: children hidden
            await pilot.pause()
            rendered = "".join(seg.text for seg in tree.render_line(0))
            release.set()
            await app.workers.wait_for_complete()
            return rendered

    rendered = asyncio.run(scenario())
    assert "build.prep" in rendered, rendered
    assert rendered.count("▶") == 1, \
        f"exactly one ▶, the tree's own disclosure marker, belongs on this row: {rendered!r}"
    assert "↻" in rendered, f"and the state has to be visible beside it: {rendered!r}"


# --- si#162: what is on screen must follow the run, not the last time the cursor was there ------------

def _visible(log) -> str:
    """Only the lines the reader can actually SEE - the viewport, not the buffer behind it. The whole of
    si#162's second half is a pane that HELD the newest output and was scrolled somewhere else."""
    top = log.scroll_offset.y
    return "\n".join(str(line) for line in log.lines[top:top + log.size.height])


def test_coming_back_to_a_running_step_lands_on_its_tail_and_goes_on_following_it(tmp_path):
    """si#162 candidate two, driven as the ticket demands: a REAL child through the real `run_stream`,
    the cursor moved away deliberately, output produced while it is away, and the pane read back.

    si#144's backlog is not the hole - it was measured present, all 37 lines of it. What was wrong is
    WHERE the pane was pointed. `_show_details` restored the y offset the row had when it was left, and
    the row was left holding five lines that fitted the pane whole: offset 0, and at the end. Coming back
    to 37 lines, `scroll_to(y=0)` is the TOP. Measured: the pane showed `line 1` while the step was at
    `line 65`, and `_on_line`'s sticky bottom - which asks `is_vertical_scroll_end` before every write -
    never carried it again, so it stayed there for the rest of the step.

    The child is gated on files rather than timed, so every count below is exact and nothing here is a
    race against this machine."""
    from simplon.kernel.steps import argv_step

    gate_one, gate_two, release = (tmp_path / name for name in ("one", "two", "go"))
    slow = argv_step("slow", ["sh", "-c", f"""
        for n in $(seq 1 5); do echo "line $n"; done
        while [ ! -f {gate_one} ]; do sleep 0.02; done
        for n in $(seq 6 80); do echo "line $n"; done
        while [ ! -f {gate_two} ]; do sleep 0.02; done
        for n in $(seq 81 100); do echo "line $n"; done
        while [ ! -f {release} ]; do sleep 0.02; done
    """], command="build.compile")
    pipeline = Pipeline("smoke", [
        slow,
        Step(label="after", command="deploy.up", action=lambda: Outcome(rc=0, output="up")),
    ])

    async def _until(pilot, count: int) -> None:
        deadline = time.monotonic() + 20     # bounded, so a regression FAILS instead of hanging
        while len(slow.live) < count and time.monotonic() < deadline:
            await pilot.pause(0.02)
        assert len(slow.live) >= count, f"the child only produced {len(slow.live)} of {count} lines"

    async def _drive():
        app = _StepApp(pipeline)
        async with app.run_test(size=(100, 24)) as pilot:
            await _until(pilot, 5)
            # arrange: the operator leaves the running step while its output still fits the pane whole
            _focus_line(app, 2)
            await pilot.pause()
            gate_one.write_text("go", encoding="utf-8")
            await _until(pilot, 80)
            # act: ... and comes back to a step that has long outgrown it
            _focus_line(app, 1)
            await pilot.pause()
            log = _details_log(app)
            # Bounded, because the scroll `_show_details` asks for is applied a frame later and nothing
            # about a bare `pause()` covers that frame - see `_settled` for the measurement. What is
            # asserted is unchanged: the pane reaches the tail, or it does not.
            #
            # The predicate names BOTH halves, and that is not belt and braces. `is_vertical_scroll_end`
            # is trivially TRUE of a pane holding three lines, so a highlight that has not been dispatched
            # yet satisfies it: written as the tail alone, this poll returned instantly with `deploy.up`'s
            # `(pending)` still on screen, and the test failed one assert further down instead. What the
            # reader came back to is the tail OF THIS STEP, so the wait says so.
            await _settled(pilot, lambda: log.is_vertical_scroll_end and "line 80" in _visible(log))
            landed_at_the_tail, on_return = log.is_vertical_scroll_end, _visible(log)
            # ... and it has to keep following from there
            gate_two.write_text("go", encoding="utf-8")
            await _until(pilot, 100)
            # `Step.live` is appended to BEFORE the line is handed to `emit`, so reaching 100 there says
            # nothing about the UI thread having processed the hundredth `call_from_thread`.
            await _settled(pilot, lambda: "line 100" in _visible(_details_log(app)))
            still_following = _visible(_details_log(app))
            release.write_text("go", encoding="utf-8")
            await app.workers.wait_for_complete()
            return landed_at_the_tail, on_return, still_following

    # act
    landed_at_the_tail, on_return, still_following = asyncio.run(_drive())

    # assert
    assert landed_at_the_tail, "the reader was at the tail when they left; they have to come back to it"
    assert "line 80" in on_return, f"the newest line has to be ON SCREEN, not merely in the buffer:\n{on_return}"
    assert "line 1'" not in on_return, f"and the pane must not be back at the top:\n{on_return}"
    assert "line 100" in still_following, \
        f"a line arriving after the return has to appear too:\n{still_following}"


def test_an_aggregate_listing_moves_while_the_step_under_it_runs(monkeypatch):
    """si#162 candidate three, and it is a second defect rather than a second symptom of the first.

    Measured on 0.10.0: with the cursor on `build.prep` and its child streaming, the rendered pane was
    BYTE-IDENTICAL over 1.5 seconds in which the child produced 30 more lines. Two causes at once - the
    listing said `(running)`, which cannot change, and nothing repainted it between step boundaries,
    which a long step does not produce. Both had to go, and this test would stay green against a fix for
    either one alone only if the other were already right."""
    import threading

    clock = _Clock()
    monkeypatch.setattr(steps_mod, "clock", clock)
    release = threading.Event()
    pipeline = _blocking_pipeline(release)

    async def scenario():
        app = _StepApp(pipeline)
        async with app.run_test() as pilot:
            await pilot.pause()
            await _until_running(pilot, pipeline)
            _focus_line(app, 0)                 # the operator moves to the root to see the whole shape
            await pilot.pause()
            first = _details(app)
            clock.at = 12.0                     # the clock the TEST holds, never a sleep
            app._tick()
            await pilot.pause()
            later = _details(app)
            release.set()
            await app.workers.wait_for_complete()
            return first, later

    # act
    first, later = asyncio.run(scenario())

    # assert
    assert "build.install" in first, first
    assert first != later, "an aggregate whose child is running may not render the same pane forever"
    assert "12.0s" in later, f"and what changed has to be how long it has been running:\n{later}"


def _wide_manifest(count: int) -> str:
    """A plan of ONE aggregate over `count` leaves, so its details listing is longer than the pane."""
    tasks = "\n".join(f'  t{i}: {{ impl: "demo.impls:t{i}", help: "Task {i}." }}' for i in range(count))
    commands = "\n".join(f'      c{i}: {{ command: "t{i}" }}' for i in range(count))
    depends = ", ".join(f'"c{i}"' for i in range(count))
    return (f"words: 2\ncommands:\n{tasks}\n\nci:\n  build:\n    tasks:\n{commands}\n"
            f'      wide: {{ help: "All of them.", depends_on: [{depends}] }}\n')


def test_the_repaint_of_an_aggregate_does_not_drag_a_reader_back_to_the_bottom(monkeypatch):
    """The regression the si#162 repaint could have introduced, and it is the reason this test exists
    rather than only the one above.

    `_show_details` remembers a place for the row it is LEAVING, so a repaint of the row already on
    screen finds nothing remembered and opens at the BOTTOM. Once a second, over a forty-child listing,
    that is si#148 item 6's defect - a reader yanked out of what they were reading - moved one pane over
    by the fix for a different one. Seen red against the first draft of that fix."""
    import threading

    clock = _Clock()
    monkeypatch.setattr(steps_mod, "clock", clock)
    release = threading.Event()
    tree = manifest_load(_wide_manifest(40)).plan_tree_for("wide")
    steps = []
    for index, leaf in enumerate(tree.leaves()):
        if index == 0:
            def action(event=release) -> Outcome:
                event.wait(5.0)
                return Outcome(rc=0, output="held")
        else:
            def action() -> Outcome:                      # type: ignore[misc]
                return Outcome(rc=0, output="ran")
        steps.append(Step(label=leaf.name, command=leaf.path, action=action))
    pipeline = Pipeline("wide", steps, False, tree, tree.path)

    async def scenario():
        app = _StepApp(pipeline)
        async with app.run_test(size=(100, 24)) as pilot:
            await pilot.pause()
            await _until_running(pilot, pipeline)
            _focus_line(app, 0)                     # the root, whose listing is 40 rows long
            await pilot.pause()
            log = _details_log(app)
            await _pending_scrolls_applied(log)     # so the test's own scroll is the last word
            log.scroll_to(y=5, animate=False)       # ... and the reader is READING it, not tailing it
            await _settled(pilot, lambda: log.scroll_offset.y == 5)
            found = log.scroll_offset.y
            clock.at = 12.0                         # the tick that now repaints the listing
            app._tick()
            # Bare, for the reason given in `..._is_not_yanked_back_by_the_next_line`: measured against
            # the repaint regression this guards - the scroll bookkeeping taken back out of
            # `_refresh_open_aggregate` - it was red in 10 of 10 runs and in 20 of 20 loaded ones.
            await pilot.pause()
            after = _details_log(app).scroll_offset.y
            release.set()
            await app.workers.wait_for_complete()
            return found, after

    # act
    found, after = asyncio.run(scenario())

    # assert
    assert found == 5, f"the test itself has to have scrolled, got {found}"
    assert after == found, f"a repaint must not move a reader who is not at the bottom, went to {after}"


# --- si#147: two steps at once, and what the operator is looking at while they run --------------------

_PARALLEL_MANIFEST = """
words: 2
commands:
  one: { impl: "demo.impls:one", help: "Image one." }
  two: { impl: "demo.impls:two", help: "Image two." }

ci:
  build:
    tasks:
      one: { command: "one" }
      two: { command: "two" }
      pair: { help: "Both images at once.", depends_on: ["one", "two"], parallel: true }
"""


def _parallel_pipeline(release):
    """Two streaming steps that both emit a line of their own and then block until `release` is set - so
    the test can read the screen with BOTH of them genuinely in flight."""
    tree = manifest_load(_PARALLEL_MANIFEST).plan_tree_for("pair")
    steps = []
    for leaf in tree.leaves():
        lines: list[str] = []

        def stream(emit, name=leaf.name, lines=lines) -> Outcome:
            for n in range(3):
                lines.append(f"{name} line {n}")
                emit(f"{name} line {n}")
            release.wait(10)
            return Outcome(rc=0, output="\n".join(lines))

        steps.append(Step(label=leaf.name, command=leaf.path, stream=stream, live=lines))
    return Pipeline("pair", steps, False, tree, tree.path)


async def _until_all_running(pilot, pipeline: Pipeline, tries: int = 250) -> None:
    """Wait until every step of the fan is RUNNING - bounded, failing with a sentence rather than hanging,
    exactly as `_until_running` argues for the single-step case."""
    for _ in range(tries):
        if all(step.state == StepState.RUNNING for step in pipeline.steps):
            return
        await pilot.pause(0.02)
    raise AssertionError(f"not every step started: {[s.state for s in pipeline.steps]}")


def test_a_second_step_starting_beside_the_first_does_not_take_the_cursor_away(monkeypatch):
    """si#148's follow mode moves the cursor to each step as it starts, which reads as one sentence only
    while one step starts at a time. With a fan it would be N cursor moves in a second, each one taking
    the pane away from a stream the reader had just been given."""
    import threading

    release = threading.Event()
    pipeline = _parallel_pipeline(release)

    async def _drive():
        app = _StepApp(pipeline)
        async with app.run_test() as pilot:
            await pilot.pause()
            await _until_all_running(pilot, pipeline)
            await pilot.pause()
            cursor = app._cursor_row()
            following = app._follow
            # ... and `f` still takes an operator who asks for it to one of the running steps
            app.action_follow()
            await pilot.pause()
            after_f = app._cursor_row()
            release.set()
            await app.workers.wait_for_complete()
            return cursor, following, after_f

    # act
    cursor, following, after_f = asyncio.run(_drive())

    # assert: the cursor stayed on the aggregate above the fan, whose pane lists every child with its
    # state - the one view that can show two steps at once - and following is still on, because a fan is
    # not the operator having navigated. Deterministic: the refusal is membership of a fan, not a race
    # between two threads that started microseconds apart.
    assert cursor is not None and cursor.label == "build.pair"
    assert following is True
    assert after_f is not None and after_f.label in ("build.one", "build.two")


def test_two_running_steps_keep_their_own_backlogs_so_the_pane_shows_one_stream_at_a_time(monkeypatch):
    """The output half of si#147, on the TUI side. It needed nothing new: si#144 put a step's own lines in
    `Step.live` and `_on_line` writes only the HIGHLIGHTED step's, so a second stream lands in a second
    backlog. This is the test that says so rather than the comment claiming it."""
    import threading

    release = threading.Event()
    pipeline = _parallel_pipeline(release)

    async def _drive():
        app = _StepApp(pipeline)
        async with app.run_test() as pilot:
            await pilot.pause()
            await _until_all_running(pilot, pipeline)
            # arrange: the operator looks at the SECOND of the two running steps
            _focus_line(app, 2)
            await pilot.pause()
            second = "\n".join(str(line) for line in _details_log(app).lines)
            # act: ... and then at the first
            _focus_line(app, 1)
            await pilot.pause()
            first = "\n".join(str(line) for line in _details_log(app).lines)
            release.set()
            await app.workers.wait_for_complete()
            return first, second

    # act
    first, second = asyncio.run(_drive())

    # assert: each pane holds its own step's lines and none of the other's - interleaved they would be
    # unreadable, and dropped they would be invisible
    assert "one line 2" in first and "two line" not in first
    assert "two line 2" in second and "one line" not in second


# --- si#265: a repaint with no screen is an ordinary moment; a screen with no bar is a broken app ------

def test_a_repaint_before_the_screen_exists_paints_nothing_and_raises_nothing():
    """si#265, the half that was the flake. `_repaint_status` has three callers and two of them are
    clocks - a once-a-second `set_interval` and the worker thread's handovers - so it is reached in
    moments the app did not choose. Before there is a screen there is no bar, and that is an ordinary
    moment in a run rather than a failure.

    SEEN RED against the old shape: a single `self.query_one("#status", Static)` here raised
    `NoMatches: No nodes match '#status' on Screen(id='_default')`, which is how the ticket was found -
    one run of a commit red, two green, and nothing in that commit touching the TUI.
    """
    # arrange: an app that has never been mounted, which is exactly what `_bar is None` means
    app = _StepApp(_pipeline())

    # act
    app._repaint_status()

    # assert: nothing raised, and nothing was painted either
    assert app._bar is None


def test_a_repaint_after_the_app_is_torn_down_paints_nothing_either():
    """The other end of the same life, and the end `run_test()` actually reached. The app is driven to
    completion, the context manager tears the screen down, and a late tick must find nothing to write to
    rather than a widget that is no longer in anybody's tree."""
    # arrange
    pipeline = _pipeline()

    async def _drive():
        app = _StepApp(pipeline)
        async with app.run_test() as pilot:
            await app.workers.wait_for_complete()
            await pilot.pause()
            assert app._bar is not None, "the bar was never found while the app was up"
        return app

    app = asyncio.run(_drive())

    # act: the tick that used to arrive into an empty tree
    app._repaint_status()

    # assert
    assert app._bar is None, "the app kept a widget that is no longer mounted"


def test_a_mounted_screen_with_no_bar_is_still_a_broken_app_and_says_so():
    """The assurance the repair must not spend, and the reason it is not `except NoMatches: pass`.

    Swallowing the lookup would have swallowed this case too - a screen that really is missing its status
    line - and the bar would then be quietly absent instead of loudly missing. The two states get
    different code: this one still raises, at the single query in `on_mount`, naming the selector.
    """
    from textual.app import ComposeResult
    from textual.css.query import NoMatches
    from textual.widgets import Footer, Header

    class _NoBar(_StepApp):
        """Composes everything except `#status` - a broken app, arranged rather than described."""

        def compose(self) -> ComposeResult:
            yield Header()
            yield Footer()

    # arrange
    app = _NoBar(_pipeline())

    async def _drive():
        async with app.run_test():
            pass

    # act + assert: the failure is the lookup, and it names what it could not find
    with pytest.raises(NoMatches) as refused:
        asyncio.run(_drive())
    assert "#status" in str(refused.value), str(refused.value)


def test_the_bar_is_found_once_and_the_clocks_never_query_for_it_again():
    """WHY THE REFERENCE IS HELD rather than looked up each time, stated as a measurement instead of as a
    preference: after mount, no number of ticks costs another tree query, so there is no second place the
    lookup can fail from."""
    # arrange
    pipeline = _pipeline()

    async def _drive():
        app = _StepApp(pipeline)
        async with app.run_test() as pilot:
            await app.workers.wait_for_complete()
            await pilot.pause()
            seen: list[str] = []
            real = app.query_one

            def counted(selector, *args, **kwargs):
                seen.append(str(selector))
                return real(selector, *args, **kwargs)

            app.query_one = counted  # type: ignore[method-assign]
            for _ in range(5):
                app._repaint_status()
            return seen

    # act
    queried = asyncio.run(_drive())

    # assert
    assert queried == [], f"a repaint went back to the tree: {queried}"


# --- si#306: the same moment, one widget over ---------------------------------------------------------


def test_the_run_finishing_after_the_screen_is_gone_focuses_nothing_and_raises_nothing():
    """si#306, and it is si#265's twin rather than a new kind.

    `_on_done` is handed to `call_from_thread` by a `@work(thread=True)` worker, so it arrives when the
    RUN ends and not when the app chooses - including after the screen has been torn down. It no-ops its
    status repaint (si#265 saw to that) and then moves a tree cursor and renders a pane, both of which
    reach widgets that are no longer there.

    WHAT IT COST, which is why this is a test and not a note: the v0.20.0 publish job failed on
    `NoMatches: No nodes match '#steps'` with the tag already cut and pushed - `releasing.md` calls that
    state "cut but not published", and a re-run was needed to finish a release that had already been
    announced as done.
    """
    # arrange: a failed step, so the auto-focus branch is the one that runs
    pipeline = _pipeline()

    async def _drive():
        app = _StepApp(pipeline)
        async with app.run_test() as pilot:
            await app.workers.wait_for_complete()
            await pilot.pause()
            assert app._bar is not None, "the app never had a screen"
        return app

    app = asyncio.run(_drive())

    # act: the handover that used to arrive into an empty tree
    app._on_done()

    # assert
    assert app._bar is None, "the app kept a widget that is no longer mounted"


def test_a_tick_after_the_screen_is_gone_paints_nothing_and_raises_nothing():
    """si#499, the third instance of si#265's moment and the one on a TIMER.

    `set_interval(1.0, self._tick)` keeps firing until Textual stops it, so a tick can land after the screen
    has been torn down. `_tick` repaints running rows and then asks `_refresh_open_aggregate` where the
    cursor is, and both reach `#steps`. The CI run of PR #498 found it: `NoMatches: No nodes match
    '#steps'` from `_tick`, on the push run of a commit whose pull_request run was green.
    """
    # arrange: an app that had a screen and lost it
    pipeline = _pipeline()

    async def _drive():
        app = _StepApp(pipeline)
        async with app.run_test() as pilot:
            await app.workers.wait_for_complete()
            await pilot.pause()
            assert app._bar is not None, "the app never had a screen"
        return app

    app = asyncio.run(_drive())

    # act: the tick that used to arrive into an empty tree
    app._tick()

    # assert
    assert app._bar is None, "the app kept a widget that is no longer mounted"


def test_a_tick_inside_teardown_paints_nothing_and_raises_nothing():
    """si#499 reopened: the WINDOW, not the aftermath. Teardown removes `#steps` before `on_unmount` drops
    `_bar`, so a tick landing between the two passes the `_bar` guard and finds no tree. Measured in a full
    suite run on 2026-10-17 (`test_slash_filters_...`): NoMatches from `_tick` THROUGH the guard #500 added.
    The window is reached here on purpose: the tree is removed while the bar is still set."""
    pipeline = _pipeline()

    async def _drive():
        app = _StepApp(pipeline)
        async with app.run_test() as pilot:
            await app.workers.wait_for_complete()
            await pilot.pause()
            await app.query_one("#steps").remove()
            assert app._bar is not None, "the window needs the bar still set"
            # act: the tick that lands between the tree going and the bar going
            app._tick()
            return True

    assert asyncio.run(_drive())


def test_a_run_that_finishes_while_the_screen_is_up_still_focuses_the_first_failure():
    """The other half, so the guard cannot become an early return that switched the feature off. si#265
    said it in its own words: the repair is not `except NoMatches: pass`, because that swallows the case
    where there IS a screen. Same here - with a screen, `_on_done` must still move the cursor."""
    # A FAILURE THAT IS NOT LAST, and the fixture had to be built for it. `_pipeline()` ends on its
    # failure, so the cursor is already sitting there when the run finishes and `_on_done`'s move is a
    # no-op - a test over it stayed green with the whole branch cut out. The move is only observable
    # when something else ran afterwards.
    pipeline = Pipeline("smoke", [
        Step(label="fails", action=lambda: Outcome(rc=1, output="boom")),
        Step(label="passes", action=lambda: Outcome(rc=0, output="all good")),
    ])

    async def _drive():
        app = _StepApp(pipeline)
        async with app.run_test() as pilot:
            await app.workers.wait_for_complete()
            await pilot.pause()
            # READ INSIDE THE SCREEN'S LIFE, and read the CURSOR. A first draft asserted `_expected_row`
            # and stayed green with the whole branch cut out, because other paths set that attribute
            # during the run - it measured the app having been used, not the failure having been focused.
            cursor = app._tree().cursor_node
            return (cursor.data if cursor is not None else None,
                    [step.state for step in app.pipeline.steps])

    focused, states = asyncio.run(_drive())

    assert StepState.FAILED in states, "the fixture stopped producing a failure to focus"
    assert focused is not None and focused.state == StepState.FAILED, (
        f"the cursor should sit on the first failed step; it is on {focused}")


# --- si#516: a copy says whether it worked, and a selection can be copied ---------------------------

def _copy_with(monkeypatch, result):
    """Run `c` on a finished pipeline with the clipboard adapter answering `result`; return what the app
    said and what it wrote to the terminal. The adapter itself is measured against real processes in
    test_clipboard.py; here only the UI's reading of its three answers is in question."""
    from simplon.ui import clipboard, tui
    handed: list[str] = []
    monkeypatch.setattr(tui.clipboard, "copy", lambda text: (handed.append(text), result)[1])

    async def scenario():
        app = _StepApp(_pipeline())
        async with app.run_test() as pilot:
            await pilot.pause()
            while any(s.state in (StepState.PENDING, StepState.RUNNING) for s in app.pipeline.steps):
                await pilot.pause(0.05)
            notes: list[tuple[str, dict]] = []
            osc: list[str] = []
            app.notify = lambda message, **kw: notes.append((message, kw))
            app._write_osc52 = osc.append
            await pilot.press("down", "down")
            await pilot.press("c")
            await pilot.pause()
            return notes, osc, app._details_text(app._cursor_row())

    notes, osc, shown = asyncio.run(scenario())
    assert handed == [shown]
    return notes, osc, clipboard


def test_a_confirmed_copy_says_copied_and_names_the_tool(monkeypatch):
    from simplon.ui import clipboard
    notes, osc, _ = _copy_with(monkeypatch, clipboard.Result(clipboard.State.CONFIRMED, "wl-copy"))
    assert [m for m, _ in notes] == ["copied to the clipboard (wl-copy)"]
    assert osc == [], "a copy the desktop confirmed needs no terminal escape on top"


def test_a_failed_copy_never_says_copied_and_points_to_s(monkeypatch):
    """The defect si#516 reported: "copied to the clipboard" over a copy that did not happen."""
    from simplon.ui import clipboard
    notes, osc, _ = _copy_with(monkeypatch, clipboard.Result(clipboard.State.FAILED, "xclip",
                                                             "xclip exited 1: Can't open display"))
    (message, kw), = notes
    assert not message.startswith("copied")
    assert "xclip exited 1: Can't open display" in message
    assert "`s`" in message
    assert kw.get("severity") == "error"


def test_an_unconfirmed_copy_goes_out_as_osc52_and_says_it_cannot_be_confirmed(monkeypatch):
    from simplon.ui import clipboard
    notes, osc, _ = _copy_with(monkeypatch, clipboard.Result(clipboard.State.UNCONFIRMED, "osc52"))
    (message, kw), = notes
    assert len(osc) == 1, "with no clipboard tool, the terminal escape is the only route left"
    assert not message.startswith("copied")
    assert "cannot" in message and "`s`" in message
    assert kw.get("severity") == "warning"


def test_a_mouse_drag_over_the_output_pane_selects_exactly_that_text(monkeypatch):
    """si#516's second half: copy PART of the output. Textual's RichLog has no selection; the pane must
    report the dragged span as text, and that text must go out through the same clipboard route as `c`."""
    from simplon.ui import clipboard, tui
    handed: list[str] = []
    monkeypatch.setattr(tui.clipboard, "copy",
                        lambda text: (handed.append(text), clipboard.Result(clipboard.State.CONFIRMED, "x"))[1])

    async def scenario():
        app = _StepApp(_pipeline())
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            while any(s.state in (StepState.PENDING, StepState.RUNNING) for s in app.pipeline.steps):
                await pilot.pause(0.05)
            app.notify = lambda message, **kw: None
            await pilot.press("down", "down")
            await pilot.pause()
            pane = app.query_one("#details")
            first = app._details_text(app._cursor_row()).splitlines()[0]
            await pilot.mouse_down(pane, offset=(0, 0))
            await pilot.hover(pane, offset=(4, 0))
            await pilot.mouse_up(pane, offset=(4, 0))
            await pilot.pause()
            selected = app.screen.get_selected_text()
            app.screen.action_copy_text()
            await pilot.pause()
            return first, selected

    first, selected = asyncio.run(scenario())
    assert selected is not None, "a drag over the output pane selected nothing"
    assert first.startswith(selected) and 3 <= len(selected) <= 5
    assert handed == [selected]
