"""The Textual split-pane runner for a step Pipeline: LEFT the plan as a TREE (one row per command, its
state icon in front of its dotted path), RIGHT the details of the highlighted row - a leaf's live output, an
aggregate's children with their exit codes. This is the UX Marco asked for. It degrades to the flat headless
runner (steps.run_headless) when stdout is not a TTY (CI, piped) or when Textual is unavailable - so CI logs
stay clean and the real subprocess exit codes still drive pass/fail. The overall exit code always comes from
steps.overall_rc, never from the UI state.

The tree's ROWS are display only (netctl#1276): an aggregate row is never run - its state is derived from
the children below it (steps.Row.state). The PLAN behind them is not display at all. It decides the ORDER
(`steps.schedule_for`, si#147: one step after another unless a node declares `parallel:`, in which case its
subtrees run at the same time and whatever follows joins them) and it decides what a failure takes down
(`steps.abort_after`, netctl#1317). Both live in `steps`, so this runner and the headless one cannot
disagree about either; what is here is the rendering.

TWO STEPS AT ONCE NEEDED NOTHING NEW IN THE PANE, which is worth stating because it was the half expected
to hurt. si#144 put a step's own lines in `Step.live` and `_on_line` writes only the HIGHLIGHTED step's,
so a second stream lands in a second backlog and the reader picks one - the shape was already per-step.
What did have to change is FOLLOWING: see `_follow_to`.
"""
from __future__ import annotations

import sys
from datetime import datetime
from typing import Iterable, Protocol

from simplon.kernel import steps as steps_module
from simplon.kernel.steps import (
    STATE_ICON,
    Pipeline,
    Row,
    RunHooks,
    Step,
    StepState,
    build_rows,
    failure_report,
    format_duration,
    omitted_note,
    overall_rc,
    parallel_siblings,
    run_headless,
    run_plan,
    schedule_for,
    status_line,
    step_header,
    write_run_transcript,
)


def run_pipeline(pipeline: Pipeline) -> int:
    """Run the pipeline in the Textual UI when attached to a TTY (and Textual imports), else headless.
    Returns the overall exit code (0 iff every step passed)."""
    if not sys.stdout.isatty():
        return run_headless(pipeline)     # which writes its own transcript
    try:
        app = _StepApp(pipeline)
    except ImportError:
        # ABSENCE ONLY, and the narrowing is si#223's point 2. This was `except Exception`, which made a
        # half-installed Textual, an incompatible version and a fault in the app's own construction
        # arrive at exactly the place a deliberate CI redirection arrives at - a clean-looking headless
        # run, announced to nobody. Four causes, one outcome, and this repository's recurring defect is
        # precisely an outcome that cannot tell "chosen" from "failed". Textual being ABSENT stays a
        # fallback because this module's head says it must (the headless path does not hard-require it);
        # everything else is a break and now reads as one.
        return run_headless(pipeline)
    app.run()
    # AFTER the app, not from `_on_done`: quitting is a normal way for `App.run` to return, and a run the
    # operator stopped half way through is exactly the one whose record is worth keeping (si#148 item 3).
    write_run_transcript(pipeline, app.started)
    # The TUI's screen - and with it the details pane that held the reason - is gone the moment the app
    # exits. The same block a CI log gets is therefore printed onto the terminal the operator is left
    # looking at (#49). A run with no failure prints nothing here, so a green run is not one line longer.
    for line in failure_report(pipeline):
        print(line, flush=True)
    return overall_rc(pipeline)


# Textual is imported lazily inside the class module-load so that `from .tui import run_pipeline` does
# not hard-require Textual on the headless path (run_pipeline's isatty check returns before this is
# touched in CI). The import sits at module top but the headless fallback in cli.py catches ImportError.
from rich.style import Style  # noqa: E402
from rich.text import Text  # noqa: E402
from textual import work  # noqa: E402
from textual.binding import Binding  # noqa: E402
from textual.app import App, ComposeResult, SystemCommand  # noqa: E402
from textual.screen import Screen  # noqa: E402
from textual.theme import Theme  # noqa: E402
from textual.containers import Horizontal  # noqa: E402
from textual.widgets import Footer, Header, Input, RichLog, Static, Tree  # noqa: E402

from simplon.kernel import secrets, steplog  # noqa: E402
from simplon.ui import clipboard  # noqa: E402
from textual.selection import Selection  # noqa: E402
from textual.strip import Strip  # noqa: E402
from textual.widgets.tree import TreeNode  # noqa: E402


class _SelectableLog(RichLog):
    """A RichLog a mouse drag can select from (si#516).

    Textual 8's RichLog has no selection: it keeps no plain text a `Selection` can be cut from, and its
    rendered lines carry no `offset` meta, so the screen cannot tell where in the widget a drag started.
    Both are supplied here, as `Log` supplies them for itself, over the lines RichLog already holds - the
    WRAPPED lines, which are exactly the rows on screen, so a drag's coordinates and the text agree.

    EVERY WRITE IS REDACTED HERE (si#839). Textual draws to `sys.__stderr__`, past the wrapper
    `secrets.install` puts on `sys.stderr`, and a step's captured lines reach this pane through no other
    redacting sink. So this pane is one: every line it shows, and so every selection cut from them.
    """

    def write(self, content, *args, **kwargs):
        return super().write(secrets.redact(content) if isinstance(content, str) else content, *args, **kwargs)

    def get_selection(self, selection: Selection) -> tuple[str, str] | None:
        return selection.extract("\n".join(strip.text for strip in self.lines)), "\n"

    def selection_updated(self, selection: Selection | None) -> None:
        self._line_cache.clear()
        self.refresh()

    def render_line(self, y: int) -> Strip:
        scroll_x, scroll_y = self.scroll_offset
        line = scroll_y + y
        strip = super().render_line(y)
        selection = self.text_selection
        span = selection.get_span(line) if selection is not None and line < len(self.lines) else None
        if span is not None:
            start, end = span
            start -= scroll_x
            end = strip.cell_length if end == -1 else end - scroll_x
            start, end = max(start, 0), min(end, strip.cell_length)
            if start < end:
                head, mid, tail = strip.divide([start, end, strip.cell_length])
                style = self.screen.get_component_rich_style("screen--selection")
                strip = Strip.join([head, mid.apply_style(style), tail])
        return strip.apply_offsets(scroll_x, line)

#: The bar's colour, by the RUN's derived state. Three classes for five states, and the two that are
#: missing are deliberate: the bar is one line and its job is the run, so PENDING (nothing has happened)
#: and SKIPPED (a run in which nothing ran at all) leave it in the theme's ordinary foreground rather
#: than spending a colour on the absence of news. The per-ROW mapping, which does have to separate all
#: five, is `_STATE_STYLE`.
_BAR_CLASS = {StepState.RUNNING: "-running", StepState.OK: "-ok", StepState.FAILED: "-failed"}


def _state_styles(theme: Theme) -> dict[StepState, Style]:
    """Each state's style, built from the THEME's own variables (si#148 item 7) - `$success`, `$warning`,
    `$error` - so the result follows the terminal and Textual's own light/dark handling instead of
    fighting it, and follows the theme the operator picks in the command palette.

    FIVE STATES AND THREE COLOURS, and the mapping is an argument rather than a preference:

      - OK is green and FAILED is red, which need no defending. FAILED is also BOLD, because the item's
        whole point is a failure findable at a glance in a tree of forty, and red alone in a column of
        forty short rows is not a glance.
      - RUNNING takes the yellow. Amber means "in flight, outcome unknown", and the running row is the
        one an operator hunts for while the run is live - it is the only row whose state will change.
      - SKIPPED takes the same yellow one brightness down. It is the same *unknown outcome* - the step
        did not run and never will - and dimming it keeps it from competing for attention with the
        FAILURE that caused it, which is what the reader actually has to find.
      - PENDING gets no colour at all, only dim. Nothing has happened there; a colour would spend a
        reader's attention on the rows carrying no information, and in a fresh 40-step plan that is all
        of them.

    ADDITIVE, NEVER SOLE. `STATE_ICON` is untouched and every row keeps its glyph, so a reader with a
    colour vision deficiency, a terminal with a broken palette and a saved log all keep working.
    """
    return {StepState.OK: Style(color=theme.success),
            StepState.FAILED: Style(color=theme.error, bold=True),
            StepState.RUNNING: Style(color=theme.warning),
            StepState.SKIPPED: Style(color=theme.warning, dim=True),
            StepState.PENDING: Style(dim=True)}


class _StepApp(App):
    """Left: the plan tree with state icons. Right: the highlighted row's details."""

    CSS = """
    #steps { width: 38%; border-right: solid $primary; }
    #details { width: 1fr; padding: 0 1; }
    #filter { height: 3; }
    #status { height: 1; padding: 0 1; background: $panel; color: $foreground; }
    #status.-running { color: $warning; }
    #status.-ok { color: $success; }
    #status.-failed { color: $error; }
    """
    # `c` and `s` are not conveniences. A Textual app puts the terminal in raw mode and turns on mouse
    # reporting so it can handle clicks itself, which switches OFF the terminal's own selection. The way
    # out has to come from inside the app: `c` to the clipboard, a mouse drag plus ctrl+c for part of the
    # output pane (`_SelectableLog`, si#516), and `s` to a file for when the clipboard cannot be reached
    # (an SSH session whose terminal does not speak OSC 52, or a log someone wants to attach to a ticket).
    #
    # `f`, `n` and `/` are si#148's three, and the footer is where they are discoverable at all. It is
    # also close to full at eight entries, which is why the command palette (ctrl+p) carries the same
    # actions with a sentence each: a footer is a reminder for someone who already knows, a palette is
    # how somebody finds out.
    BINDINGS = [("q", "quit", "Quit"), ("up", "cursor_up", "Up"), ("down", "cursor_down", "Down"),
                ("f", "follow", "Follow"), ("n", "next_failure", "Next failure"),
                # PRIORITY, so `/` closes the filter box it opened instead of being typed into it. The
                # cost is that a filter cannot contain a literal `/`, and it is nothing: what the filter
                # matches are ROW identities, which are dotted command paths and prose labels. The gain
                # is that the toggle is one key and one footer entry rather than two - the footer is the
                # only place a key is discoverable and it is already full.
                Binding("/", "filter", "Filter", priority=True),
                ("c", "copy_details", "Copy"), ("s", "save_details", "Save")]

    def __init__(self, pipeline: Pipeline) -> None:
        super().__init__()
        self.pipeline = pipeline
        # When this run began, in WALL time, for the transcript header - the app is the one object that
        # exists for exactly the run's lifetime, so `run_pipeline` and the `ctrl+p` action read the same
        # instant instead of each taking their own.
        self.started = datetime.now()
        self.title = pipeline.name
        self.rows = build_rows(pipeline)
        # Per step index, the chain of rows (and their tree nodes) from the ROOT down to that step's own
        # row. A finishing step changes the state of every ancestor, and only of its ancestors, so the
        # chain is both what has to be repainted and the test for "is the highlighted row affected by this
        # step". Filled on mount, when the nodes exist.
        self._chain_nodes: dict[int, tuple[TreeNode, ...]] = {}
        self._chain_rows: dict[int, tuple[Row, ...]] = {}
        # The steps that start BESIDE another one (si#147), read off the schedule before anything runs.
        # Follow mode consults it and nothing else does; see `_follow_to` for why membership rather than
        # "is something else running" is the question, and `steps.parallel_siblings` for how it is built.
        self._fanned = {index for index, beside in parallel_siblings(schedule_for(pipeline)).items()
                        if beside}
        # Per SKIPPED step (by identity), why it will not run - the same `Abort.reason` the headless runner
        # prints. Without it the TTY operator sees a bare ⊘ and never learns which subtree decided, which is
        # the whole content of a subtree-scoped stop (netctl#1317). Keyed by the Step rather than its index
        # because the details pane is reached from a Row.
        self._skipped_because: dict[int, str] = {}
        # The last text written to each node, so an unchanged row is not written again. Textual's
        # `TreeNode.set_label` schedules `_refresh_node`, which marks every VISIBLE line of that node's
        # subtree dirty - for the root that is the whole pane. A 17-leaf plan repaints the root twice per
        # step, and almost all of those repaints are no-ops: the root's derived state is RUNNING from the
        # first leaf to the last. Writing only real changes takes the measured dirty-line marks of such a
        # plan from 978 to 120 and the label writes from 102 to 44, at an unchanged frame count.
        self._painted: dict[int, str] = {}
        # FOLLOW MODE (si#148 item 1): while true, each step that starts takes the cursor with it. On by
        # default, because a run nobody has touched should show what it is doing rather than an aggregate
        # listing - and off the moment the operator navigates, because a cursor that keeps being taken
        # away is worse than one that never moves.
        self._follow = True
        # The ROW this app last moved the cursor to. A remembered target rather than a flag around
        # `move_cursor`, because Textual POSTS `NodeHighlighted` instead of calling the handler: a guard
        # set and cleared around the call is long gone by the time the handler runs, and every one of the
        # app's own moves would then read as the operator navigating.
        #
        # A ROW and not a TreeNode, which is not a detail: `Tree.clear()` builds a NEW root object, so the
        # `/` filter's remount replaces every node in the pane while the `Row` objects are reused. Held by
        # node, the token stopped matching the moment a filter went up - measured, and it switched follow
        # mode off on the app's own repaint.
        self._expected_row: Row | None = None
        # The substring the left pane is filtered by, "" for no filter (si#148 item 5).
        self._filter = ""
        # Where the reader was in each row's output, by row identity (si#148 item 6). `_show_details`
        # clears the pane and rewrites it, so somebody who found a place in a long step's output, looked
        # elsewhere and came back had to find it again. Kept per ROW rather than per pane, because the
        # question is "where was I in THIS step".
        #
        # None means AT THE TAIL, and it is the same answer as "never visited" on purpose (si#162). A y
        # OFFSET is the wrong thing to keep for a row that is still growing: measured on a running step,
        # the operator left it while its five lines fitted the pane whole (offset 0, and at the end),
        # came back to 37 lines, and `scroll_to(y=0)` put them at the TOP of it - showing `line 1` while
        # the step was at `line 65`. Worse than one stale screen: `_on_line`'s sticky bottom asks
        # `is_vertical_scroll_end` before every write, so from that moment the pane never caught up
        # again. The tail is a RELATIONSHIP to output that has not been written yet, so it has to be
        # restored as one and not as the number it happened to have.
        self._scroll_at: dict[int, int | None] = {}
        # The aggregate listing the pane last rendered, or None when it is showing a leaf - the content
        # guard for the once-a-second repaint in `_refresh_open_aggregate`, and `_painted`'s argument one
        # pane to the right.
        self._painted_details: str | None = None
        # Which row the pane is currently rendering, so the offset above can be saved for the row being
        # LEFT. The cursor has already moved by the time a highlight arrives, so the pane has to remember
        # what it was showing itself.
        self._showing: Row | None = None
        # The bottom bar, held from `on_mount` on - si#265. It is None for exactly two stretches of this
        # app's life, before the screen is mounted and after it is torn down, and in both of them there
        # is no bar to repaint. See `_repaint_status`.
        self._bar: Static | None = None

    def compose(self) -> ComposeResult:
        yield Header()
        with Horizontal():
            yield Tree(self._styled(self.rows), id="steps")
            # auto_scroll OFF, and the sticky bottom is `_on_line`'s job instead (si#148 item 6).
            # Measured out of `RichLog.write`: the `auto_scroll` branch calls `scroll_end` on EVERY write
            # without ever asking where the reader is, so one emitted line threw a reader who had
            # scrolled to line 10 down to line 182. Following a running step by reading it was impossible.
            yield _SelectableLog(id="details", wrap=True, highlight=False, markup=False, auto_scroll=False)
        yield Input(placeholder="filter the plan (/ again to clear)", id="filter")
        yield Static(id="status")
        yield Footer()

    def on_mount(self) -> None:
        # ONCE, AND HERE, WHERE ITS ABSENCE MEANS SOMETHING (si#265). `compose` yields this bar, so a
        # screen that is mounted and has no `#status` is a broken app and `query_one` says so with a
        # `NoMatches` naming the selector. Every later repaint writes to the widget this line found, so
        # the timer and the worker never query a tree they did not build.
        self._bar = self.query_one("#status", Static)
        self.query_one("#filter", Input).display = False
        self._mount_tree()
        # The tree keeps the focus, explicitly. Adding the filter box put a second focusable widget on
        # the screen, and with it the `up`/`down`/`c`/`s` keys reached a hidden Input instead of the pane
        # they belong to - measured as two `down` presses that moved nothing.
        self._tree().focus()
        self._show_details(self.rows)
        self._repaint_status()
        # ONE second, and the interval exists for two readers at once: the running row's own counter and
        # the bar's. Both answer "is this compiling or is it hung", which is asked in whole seconds and
        # never in tenths, and a faster beat would repaint forty rows for a number that did not change.
        # `_painted` suppresses the rows whose text is unchanged, so a tick costs one label write per
        # running chain rather than one per row.
        self.set_interval(1.0, self._tick)
        self._run_steps()

    # ---------------------------------------------------------------- the bottom bar (si#148 item 8)

    def _tick(self) -> None:
        """One beat of the two live counters: the bar, and the label of every row that is RUNNING.

        The row counters are refreshed through `_refresh_row`, so an ancestor whose own elapsed changed is
        repainted with the leaf and a row whose text did not change is not written again.

        IT READS WORKER-THREAD STATE WITHOUT A HANDSHAKE, and that is worth naming because it is the one
        reader here that has none. Every other main-thread reader of `Step.state` / `started_at` runs
        inside a callback the worker itself scheduled through `call_from_thread`, so the message queue
        gives it an ordering. This one is on a timer. It is safe because each of those is a single
        attribute and CPython's GIL makes such a read atomic - the worst case is a value one tick stale,
        which the next tick corrects, and never a torn read. If this ever runs on a free-threaded
        interpreter, that argument is the one to revisit.

        `_refresh_open_aggregate` joins it under exactly the same argument and adds no new hazard: it
        reads `rc`, `state` and `started_at`/`ended_at` through `Row`, one attribute at a time, and the
        worst it can render is a listing one tick behind.

        A TICK CAN OUTLIVE THE SCREEN (si#499), the timer's version of si#265's and si#306's moment: the
        interval fires until Textual stops it, and one that lands after `on_unmount` finds no `#steps`.
        `_bar` is the app's one marker for "there is a screen right now", so it answers here too.

        AND THE WINDOW BEFORE IT (si#499 reopened): teardown removes the tree before `on_unmount` drops
        `_bar`, so a tick inside that window passed the marker and found no `#steps` - measured in a full
        suite run, through the guard above. `_bar` says the app was not yet unmounted, not that the panes
        are still there; so the tick also asks for the two it reaches, and a tick racing teardown paints
        nothing."""
        if self._bar is None or not self.query("#steps") or not self.query("#details"):
            return
        for index, step in enumerate(self.pipeline.steps):
            if step.state == StepState.RUNNING:
                self._refresh_row(index)
        self._refresh_open_aggregate()
        self._repaint_status()

    def _refresh_open_aggregate(self) -> None:
        """Repaint the details pane when the cursor is on an AGGREGATE and its listing has changed
        (si#162).

        The pane was written only when a step STARTED (`_begin_details`) or ENDED
        (`_maybe_refresh_details`), so between two step boundaries nothing repainted it - and a step
        boundary is precisely the event a long step does not produce. An operator who moved to the root
        to see the shape of the run was then looking at a frozen listing while the bar beside it counted.

        Guarded on CONTENT, the same way `_painted` guards the tree: a tick that changes no character
        writes nothing, so a run between two boundaries with no running child - or one whose elapsed has
        not ticked over - costs one string comparison and no clear/rewrite. A LEAF is not this method's
        business at all: its live lines arrive through `_on_line`, which appends instead of rewriting and
        must go on doing so.
        """
        row = self._cursor_row()
        if row is None or row.step is not None:
            return
        if self._details_text(row) == self._painted_details:
            return
        # `_show_details` clears and rewrites, and it only remembers a place for the row it is LEAVING -
        # so a repaint of the row already on screen would have found nothing remembered and opened at the
        # bottom, once a second, dragging a reader who had scrolled up in a forty-child listing back down
        # with it. That is si#148 item 6's defect reintroduced one pane over, by the repaint that fixes
        # si#162. The reader's place is therefore recorded here first, in the same vocabulary and under
        # the same rule `_on_line` applies to a leaf: at the tail means stay at the tail, anywhere else
        # means do not move.
        rlog = self.query_one("#details", RichLog)
        self._scroll_at[id(row)] = (None if rlog.is_vertical_scroll_end
                                    else int(rlog.scroll_offset.y))
        self._show_details(row)

    def _repaint_status(self) -> None:
        """Write the bar. The TEXT is `steps.status_line`, computed over the display tree and the clock -
        pure, plain, and asserted without a terminal; this method only places it and colours the whole line
        by the run's derived state, which is the additive half of item 7 for a widget that has no glyph of
        its own."""
        bar = self._bar
        if bar is None:
            # NOTHING TO REPAINT IS NOT A FAILURE, and telling the two apart is the whole of si#265
            # (`tui.py` had a single `query_one` here and this method has three callers, two of which are
            # clocks). A once-a-second timer and a worker thread both reach this, and both can arrive
            # while there is no screen - before `on_mount` has run, and again after the app has been torn
            # down, which is where `run_test()` found it: `NoMatches: No nodes match '#status'`, one run
            # of a commit red and two green.
            #
            # The repair is NOT `except NoMatches: pass`. That would swallow the other case too - a
            # mounted screen with no bar in it - and trade a loud flake for a silent one, leaving the
            # status line quietly missing on a real mount failure. The two states get different code:
            # that case still raises, at the single query in `on_mount`, and this branch means only
            # "there is no screen right now".
            return
        bar.update(status_line(self.rows, steps_module.clock()))
        state = self.rows.state
        bar.set_classes([_BAR_CLASS.get(state, "")] if state in _BAR_CLASS else [])

    def on_unmount(self) -> None:
        """Let the bar go when the screen does (si#265).

        Without this the app would hold a widget that is no longer in anybody's tree, and a repaint
        arriving after teardown - which is exactly how the flake was found - would write to it. Writing
        to a detached widget raises nothing and changes nothing, which is precisely the reason to drop
        the reference instead: a paint that goes nowhere is the silent half of the pair this ticket is
        about.
        """
        self._bar = None

    # ---------------------------------------------------------------- the left pane

    def _label(self, row: Row) -> str:
        """One row of the LEFT pane: the state icon plus the row's IDENTITY - the dotted command path for
        anything the manifest planned, the prose label for the internal probes of a hand-built pipeline.
        Never the argv: `command` is the exact-command identity and belongs to the RIGHT pane's section
        header (netctl#897). Rendering it here turned the step list into a wall of `docker run --rm -v ...`
        where the operator wanted to read `package.web-jar`.

        Since #52 a row that RAN also carries its duration - one column, appended, so the pane gains no
        line. A row that did NOT run carries none: `⊘ deploy.up` stays bare, because `0.0s` there would
        claim the step finished instantly instead of never starting.

        Since si#148 a row that IS RUNNING carries a live counter in the same column, spelled `12.0s…`.
        The trailing ellipsis is one character and it is the whole difference between a step that took
        twelve seconds and one that has taken twelve so far and may take sixty more - without it the two
        rows are byte-identical and the column would answer a question it was not asked. The gap this
        closes: a running row carried NOTHING at all, so "compiling for three minutes" and "hung" looked
        the same, which is the question asked immediately before someone presses Ctrl-C.

        The live counter is a LEAF's only, and the restriction is not a shortcut. An aggregate's duration
        is its SPAN and `Row.duration` defines it only once everything under it is over, so a growing
        number there would be a second quantity in the same column - and the run's own elapsed, which is
        what an aggregate's live span would approximate, is on the bar already. It is also the expensive
        one: `TreeNode.set_label` marks every VISIBLE line of that node's subtree dirty, so a ticking ROOT
        would repaint the whole pane once a second, which is precisely the cost `_painted` exists to
        avoid. A ticking leaf writes one label and its ancestors are suppressed as unchanged.

        It returns a plain `str`, and that is load-bearing rather than incidental (si#148 item 7): the
        colour is applied where the widget is written, so `_painted` goes on comparing CONTENT, `_row`
        goes on handing a test text it can assert, and neither the headless `render_tree` nor the run
        transcript can ever acquire markup from here."""
        duration = row.duration
        if duration is not None:
            shown = f"  {format_duration(duration)}"
        elif row.is_leaf and row.state == StepState.RUNNING:
            elapsed = row.elapsed(steps_module.clock())
            shown = f"  {format_duration(elapsed)}…" if elapsed is not None else ""
        else:
            shown = ""
        return f"{STATE_ICON[row.state]} {row.label}{shown}"

    def _styled(self, row: Row) -> Text:
        """`_label`'s text, wearing its state's colour - the ONE place a row acquires one (si#148 item 7).

        The split is the constraint, not an implementation detail. `_label` stays a plain `str`, so
        `_painted` keeps comparing CONTENT and a repaint is still suppressed when the text did not change;
        `_row` keeps handing a test something it can assert; and the shared `STATE_ICON` vocabulary that
        `render_tree` and the run transcript also render can never pick up markup, because neither of them
        passes through here."""
        return Text(self._label(row), style=_state_styles(self.current_theme)[row.state])

    def _mount_tree(self) -> None:
        """Mount the display tree, fully expanded, and record the row chain of EVERY step, the root's own
        included.

        The root is not always an aggregate: `plan_tree_for` of an impl-bearing command returns a childless
        node, so `build_rows` legitimately hands back a one-row tree whose root carries the single step -
        and `run_command` is public kernel API a product can call with any command name. Recording only the
        chains reached through `children` left that pipeline with no chain at all, and five call sites
        (`_refresh_row`, `_begin_details`, `_on_line`, `_maybe_refresh_details`, `_on_done`) then no-opped
        in silence: the row stayed on its pending dot and the pane said "running" over a step that had
        already exited 0. Five readers tolerating a missing chain was the defect, not the contract.

        SINCE si#148 IT ALSO REMOUNTS. A Textual `TreeNode` cannot be hidden - measured against the pinned
        8.2.8, whose node surface carries no `display` and no `visible` - so the `/` filter has no way to
        mask rows in place and rebuilds the pane instead. That is affordable precisely because this method
        already derives everything (the nodes, the chains, the `_painted` baseline) from `self.rows` in
        one pass, and because the `Row` objects are REUSED: `_painted`'s `id(row)` keys survive the
        rebuild and are re-primed here with each row's current text, so a filter cannot leave a row
        showing a state it has since left.

        A row hidden by a filter simply has no chain, which is the state the five readers above already
        handle by design - and the RUN goes on painting into a pane that is not showing it, so clearing
        the filter mid-run shows the truth rather than a snapshot from when it went up."""
        tree = self._tree()
        tree.clear()
        self._chain_nodes.clear()
        self._chain_rows.clear()
        tree.root.data = self.rows
        # No `set_label` for the root here: the widget is CONSTRUCTED with this text (see `compose`) and
        # `Tree.clear()` carries the current label onto the new root it builds, so writing it again would
        # be the one redundant write `_painted` exists to prevent. A theme change goes through
        # `_repaint_everything`, which clears `_painted` and therefore does write it.
        self._painted[id(self.rows)] = self._label(self.rows)
        index_of_step = {id(step): i for i, step in enumerate(self.pipeline.steps)}

        def record(row: Row, nodes: tuple[TreeNode, ...], rows: tuple[Row, ...]) -> None:
            if row.step is None:
                return
            index = index_of_step.get(id(row.step))
            if index is not None:
                self._chain_nodes[index] = nodes
                self._chain_rows[index] = rows

        def attach(parent: TreeNode, row: Row, nodes: tuple[TreeNode, ...],
                   rows: tuple[Row, ...]) -> None:
            for child in row.children:
                if not self._kept(child):
                    continue
                self._painted[id(child)] = self._label(child)
                node = parent.add(self._styled(child), data=child, expand=True)
                chain_nodes, chain_rows = nodes + (node,), rows + (child,)
                record(child, chain_nodes, chain_rows)
                attach(node, child, chain_nodes, chain_rows)

        record(self.rows, (tree.root,), (self.rows,))
        attach(tree.root, self.rows, (tree.root,), (self.rows,))
        tree.root.expand_all()
        # `Tree.clear()` leaves `cursor_node` pointing into the tree it just discarded, so the cursor is
        # put back on the rebuilt root here. Without it the pane has a cursor line and no cursor NODE,
        # and every reader that starts from `_cursor_row` - the details pane, `c`, `s`, `n` - answers
        # None over a tree that is plainly on screen.
        tree.move_cursor(tree.root)
        # The root is where the cursor starts and Textual announces that as an ordinary highlight. Naming
        # it here keeps `on_tree_node_highlighted` from reading the app's OWN opening frame as the
        # operator navigating, which would switch follow mode off before the first step had run.
        self._expected_row = self.rows

    def _kept(self, row: Row) -> bool:
        """Whether `row` survives the current filter: it matches, or something under it does (si#148 item
        5). An ancestor is kept because it CARRIES a match - a filtered pane that dropped the path to what
        it found would be a flat list, and the shape is the left pane's whole value."""
        if not self._filter:
            return True
        needle = self._filter.lower()
        return needle in row.label.lower() or any(self._kept(child) for child in row.children)

    def _tree(self) -> Tree:
        return self.query_one("#steps", Tree)

    def _row(self, i: int) -> str:
        """The left pane's text for step `i` - the leaf row it runs on. Kept as a named accessor because it
        is what a test can assert the left pane renders without reaching into Textual's node internals."""
        return self._label(self._chain_rows[i][-1])

    def _refresh_row(self, i: int) -> None:
        """Repaint step `i`'s row AND its ancestors: an aggregate's state is derived, so a leaf reaching
        OK/FAILED can change every row above it - but only the rows whose text really changed are written,
        see `_painted`."""
        for node, row in zip(self._chain_nodes.get(i, ()), self._chain_rows.get(i, ())):
            label = self._label(row)
            if self._painted.get(id(row)) != label:
                self._painted[id(row)] = label
                node.set_label(self._styled(row))

    # ---------------------------------------------------------------- the right pane

    def _cursor_row(self) -> Row | None:
        node = self._tree().cursor_node
        return node.data if node is not None else None

    @staticmethod
    def _step_header(step: Step) -> str:
        """The details pane's first line for a step: its exact command, plus the command's own help text
        when the manifest gave it one (#49). One line, and only where a step is ENTERED - the left pane's
        rows stay the dotted paths, which is what makes them scannable.

        The line itself moved down to `steps.step_header` with si#148, because the run transcript renders
        the same sentence and is written on the headless path too. Two spellings of one line is how two
        artefacts of the same run come to disagree; this stays as the pane's own name for it."""
        return step_header(step)

    def _details_text(self, row: Row) -> str:
        """What the right pane shows for `row`, as plain text - the one source `_show_details`, `c` and
        `s` all read, so what is copied is what is displayed rather than a second rendering of it."""
        # `step is not None` rather than `row.is_leaf`, and the two are the SAME test - `is_leaf` is
        # defined as exactly this. Only one of the two spellings narrows `Row.step` from `Step | None` to
        # `Step`, though, and every line below this reaches into the step, so the leaf test is written
        # where it does that work instead of leaving eleven unchecked attribute reads behind a property.
        step = row.step
        if step is not None:
            # `shown_output`, not `output`: a step that is still running has its lines in `Step.live`
            # and its `output` empty until the action returns (si#144). What `c` and `s` hand over is
            # therefore the backlog too, which is the point of this being the ONE source.
            shown = step.shown_output
            body = shown.rstrip("\n") if shown else {
                StepState.RUNNING: "(running…)",
                StepState.SKIPPED: f"(skipped: {self._skipped_because.get(id(step), 'a previous step failed')})",
                StepState.PENDING: "(pending)",
            }.get(step.state, "")
            return f"{self._step_header(step)}\n\n{body}".rstrip("\n")
        lines = [f"$ {row.label}", ""]
        for child in row.children:
            lines.append(f"{STATE_ICON[child.state]} {child.label}  {self._child_verdict(child)}")
        note = omitted_note(row)
        if note:
            lines += ["", note]
        elif not row.children:
            lines.append("(no steps)")
        return "\n".join(lines).rstrip("\n")

    @staticmethod
    def _child_verdict(child: Row) -> str:
        """One child's right-hand column in an aggregate's listing: its exit code once it has one, and
        until then what it is doing.

        A RUNNING child carries its live elapsed, and that is si#162's second half rather than a
        decoration. The listing said `(running)` and nothing else, so an operator sitting on an
        aggregate while a step ran watched a pane that was byte-identical minute after minute -
        measured: 1.5 seconds on `build.prep` during which the child produced 30 more lines and the
        rendered text did not change by one character. That is "you cannot see the current state while
        something is running" exactly, and a repaint alone would not have fixed it, because there was
        nothing in the text for a repaint to change.

        This is the opposite call to `_label`'s, and the difference is what the two columns cost. There,
        a live number on an AGGREGATE row would mark every visible line of its subtree dirty once a
        second - the cost `_painted` exists to avoid - and the run's own elapsed is on the bar anyway.
        Here the aggregate is not a row among forty but the ONE thing on screen, its listing is a handful
        of lines, and the number is the only thing that can tell it apart from a hung run.
        """
        if child.rc is not None:
            return f"rc {child.rc}"
        if child.state != StepState.RUNNING:
            return f"({child.state.value})"
        elapsed = child.elapsed(steps_module.clock())
        return f"(running {format_duration(elapsed)}…)" if elapsed is not None else "(running)"

    def _save_details_to(self, identity: str, text: str):
        """Write one pane's text; separated so a test can substitute it and so the path comes back."""
        return steplog.write(identity, text)

    def action_copy_details(self) -> None:
        row = self._cursor_row()
        if row is None:
            return
        self.copy_to_clipboard(self._details_text(row))

    def copy_to_clipboard(self, text: str) -> None:
        """Every copy out of the app - `c`, and a mouse selection's ctrl+c - and what became of it (si#516).

        Textual's own version only writes OSC 52, which a VTE terminal drops without a word, so "copied"
        was said over copies that never happened. The desktop's clipboard tool is tried first because its
        exit status can be read; OSC 52 is the fallback, and then the notice says nobody can tell.

        Redacted first (si#839): `_details_text` is built from the step, not from the pane.
        """
        text = secrets.redact(text)
        self._clipboard = text
        result = clipboard.copy(text)
        if result.state is clipboard.State.CONFIRMED:
            self.notify(f"copied to the clipboard ({result.route})", timeout=3)
        elif result.state is clipboard.State.FAILED:
            self.notify(f"not copied: {result.detail}. `s` saves the output to a file instead.",
                        severity="error", timeout=8)
        else:
            self._write_osc52(text)
            self.notify("sent to the terminal as OSC 52; whether it reached the clipboard cannot be "
                        "confirmed (VTE terminals such as Tilix drop it). `s` saves the output to a file.",
                        severity="warning", timeout=8)

    def _write_osc52(self, text: str) -> None:
        """Textual's own route; separated so a test can see that it was taken."""
        App.copy_to_clipboard(self, text)

    def action_save_details(self) -> None:
        row = self._cursor_row()
        if row is None:
            return
        step = row.step
        identity = (step.command or step.label) if step is not None else row.label
        path = self._save_details_to(identity, self._details_text(row))
        self.notify(f"saved to {path}" if path else "nowhere to save to (no product context)", timeout=5)

    def _show_details(self, row: Row) -> None:
        """Render `row` into the right pane, remembering where the reader was in the row being LEFT and
        restoring where they were in the row being entered (si#148 item 6).

        A row never visited before opens at the BOTTOM, which is deliberate and is what the pane did
        before: a step's output ends with the thing that decided it - the traceback's last frame, `Found
        3 errors`, `BUILD SUCCESSFUL` - and that is what a reader opening a finished step wants first.
        What changes is only that a place somebody found is not thrown away when they look elsewhere."""
        rlog = self.query_one("#details", RichLog)
        if self._showing is not None and self._showing is not row:
            # None for a reader who was AT THE TAIL - see `_scroll_at` for what keeping the y instead
            # cost on a running step.
            self._scroll_at[id(self._showing)] = (None if rlog.is_vertical_scroll_end
                                                  else int(rlog.scroll_offset.y))
        self._showing = row
        rlog.clear()
        self._render_details(rlog, row)
        self._painted_details = self._details_text(row) if row.step is None else None
        remembered = self._scroll_at.get(id(row))
        if remembered is None:
            rlog.scroll_end(animate=False)
        else:
            rlog.scroll_to(y=remembered, animate=False)

    def _render_details(self, rlog: RichLog, row: Row) -> None:
        """Write `row` into an ALREADY CLEARED pane. Split out of `_show_details` so the scroll bookkeeping
        wraps every branch of it, including the early return a leaf takes."""
        step = row.step
        if step is not None:
            rlog.write(f"{self._step_header(step)}\n")
            shown = step.shown_output       # the backlog while it runs, the outcome once it has (si#144)
            if shown:
                rlog.write(shown.rstrip("\n"))
            elif step.state == StepState.RUNNING:
                rlog.write("(running…)")
            elif step.state == StepState.SKIPPED:
                rlog.write(f"(skipped: {self._skipped_because.get(id(step), 'a previous step failed')})")
            elif step.state == StepState.PENDING:
                rlog.write("(pending)")
            return
        # An aggregate has no output of its own: what it can answer is "what is under me, and how did it
        # go", so the pane lists its children with their exit codes.
        rlog.write(f"$ {row.label}\n")
        for child in row.children:
            rlog.write(f"{STATE_ICON[child.state]} {child.label}  {self._child_verdict(child)}")
        note = omitted_note(row)
        if note:
            rlog.write("")
            rlog.write(note)
        elif not row.children:
            rlog.write("(no steps)")

    def _begin_details(self, i: int) -> None:
        """When a step STARTS: if its own row is highlighted, clear the pane and write its header so the
        streamed lines append below it live; if an ANCESTOR is highlighted, redraw that aggregate's listing
        so the child flips to running there too."""
        cursor = self._cursor_row()
        chain = self._chain_rows.get(i, ())
        if cursor is None or cursor not in chain:
            return
        if cursor is chain[-1]:
            rlog = self.query_one("#details", RichLog)
            rlog.clear()
            # A step that is STARTING has no place a reader could have found yet, so any offset kept for
            # this row belongs to a previous rendering of it and would drop the reader into the middle of
            # a pane holding one line (si#148 item 6).
            self._showing = cursor
            self._scroll_at.pop(id(cursor), None)
            step = self.pipeline.steps[i]
            rlog.write(f"{self._step_header(step)}\n")
        else:
            self._show_details(cursor)

    def _on_line(self, i: int, line: str) -> None:
        """A streamed output line: append it live only if its own step's row is the highlighted one.

        A STICKY BOTTOM rather than Textual's `auto_scroll` (si#148 item 6): where the reader was BEFORE
        the write decides where they are after it. At the bottom means "watching the tail", and the tail
        is what has to keep arriving; anywhere else means "reading", and a reader must not be moved.

        `auto_scroll` cannot express that - its branch in `RichLog.write` is unconditional - which is why
        the widget is constructed with it off. See `compose` for the measurement."""
        chain = self._chain_rows.get(i, ())
        if not (chain and self._cursor_row() is chain[-1]):
            return
        rlog = self.query_one("#details", RichLog)
        following_the_tail = rlog.is_vertical_scroll_end
        rlog.write(line, scroll_end=False)
        if following_the_tail:
            rlog.scroll_end(animate=False)

    def _maybe_refresh_details(self, i: int) -> None:
        cursor = self._cursor_row()
        if cursor is not None and cursor in self._chain_rows.get(i, ()):
            self._show_details(cursor)

    def on_tree_node_highlighted(self, event: Tree.NodeHighlighted) -> None:
        row = event.node.data
        if row is None:
            # A node carrying no Row: the pane's opening frame, before `_mount_tree` has put the root row
            # on it, and any node left over from a tree a remount discarded. Neither is the operator and
            # neither has anything to show, so both are ignored rather than read as navigation - which is
            # what switched follow mode off before the first step had run.
            return
        if row is not self._expected_row:
            # Anything the app did not ask for is the operator: a key, a click, `n`. Following stops,
            # because a cursor that keeps being taken away from where somebody put it is worse than one
            # that never moves. The target is NOT cleared on a match, deliberately: one move can announce
            # itself more than once (a remount posts a highlight of its own), and a one-shot token turned
            # the second announcement into a phantom keypress.
            self._follow = False
        self._show_details(row)

    # ---------------------------------------------------------------- following, finding, filtering

    def _follow_to(self, index: int) -> None:
        """Take the cursor to step `index`'s row as it starts, if following is on and that step is not
        one of several starting together.

        FOLLOWING STOPS AT A FAN, and that is si#147's one change to si#148's follow mode. "The cursor
        goes to each step as it starts" reads as one sentence only while one step starts at a time: with
        eight images starting together it is eight cursor moves inside a second, each one taking the pane
        away from a stream the reader had just been given, and the row it ends on is whichever thread the
        OS scheduled last. A run whose cursor lands somewhere different each time is not a feature.

        Refusing on MEMBERSHIP of a fan rather than on "is anything else running" is what makes it
        deterministic: the second condition is a race between two threads that start microseconds apart,
        so the same plan would follow into the fan on one machine and not on the next. Membership is read
        off the schedule before anything runs.

        So a fan leaves the cursor where it is - which is usually the aggregate above it, whose pane
        lists every child with its state and repaints as they finish, the one view that can show a fan at
        all. The status bar names what is running and has been plural since si#148, and `f`
        (`action_follow`) still goes to a running step on demand. A sequential plan is unaffected: no
        step is in a fan, so every start follows exactly as before.

        A row hidden by the current filter has no chain, so this is a no-op for it rather than a jump to
        something else - the operator filtered it away on purpose, and the bar goes on naming it."""
        if not self._follow or index in self._fanned:
            return
        self._move_cursor_to(index)

    def _move_cursor_to(self, index: int) -> None:
        """Put the cursor on step `index`'s row and record that the app - not the operator - moved it.

        Shared by the automatic follow above and the explicit `f`, because the refusal that belongs to
        automatic following (a fan) must NOT reach the key an operator pressed to see a running step."""
        chain = self._chain_nodes.get(index, ())
        if not chain:
            return
        tree = self._tree()
        if tree.cursor_node is chain[-1]:
            return
        self._expected_row = self._chain_rows[index][-1]
        tree.move_cursor(chain[-1])

    def action_follow(self) -> None:
        """Resume following, and go straight to what is running rather than waiting for the next step -
        an operator asking to follow a run is asking about the step in flight, not the one after it."""
        self._follow = True
        running = next((i for i, step in enumerate(self.pipeline.steps)
                        if step.state == StepState.RUNNING), None)
        if running is not None:
            # `_move_cursor_to`, not `_follow_to`: the latter declines to enter a fan, and an operator who
            # pressed `f` while eight images run is asking to be taken to one of them (si#147).
            self._move_cursor_to(running)
        self.notify("following the running step", timeout=3)

    def action_next_failure(self) -> None:
        """The cursor to the next FAILED step after this one, wrapping (si#148 item 5).

        Three failures among forty steps and the only way to find them was to scan the icons. It walks the
        EXECUTION order rather than the visible rows, so it is the same walk whatever the tree is
        filtered to - and a failure the filter is hiding is still reachable, which is the behaviour that
        keeps `/` and `n` from cancelling each other out.

        A green run notifies instead of moving. Moving the cursor somewhere arbitrary to signal "nothing
        found" is how a UI answers a question it was not asked.
        """
        failed = [i for i, step in enumerate(self.pipeline.steps) if step.state == StepState.FAILED]
        if not failed:
            self.notify("no failure in this run", timeout=3)
            return
        cursor = self._cursor_row()
        # -1 when the cursor is on an aggregate, on nothing, or on a row the filter has taken away, so
        # the walk starts at the first failure. `cursor is not None` is not defensive noise: without it a
        # missing chain answers `(None,)[-1]`, which would MATCH a null cursor and silently pin `here` to
        # step 0.
        here = -1 if cursor is None else next(
            (i for i in range(len(self.pipeline.steps))
             if self._chain_rows.get(i, ()) and self._chain_rows[i][-1] is cursor), -1)
        target = next((i for i in failed if i > here), failed[0])
        chain = self._chain_nodes.get(target, ())
        if not chain:
            # It is hidden by the filter. Showing it means dropping the filter, which is what the operator
            # asked for by pressing `n` - the alternative is a key that silently does nothing.
            self._set_filter("")
            chain = self._chain_nodes.get(target, ())
        if chain:
            self._tree().move_cursor(chain[-1])

    def action_filter(self) -> None:
        """`/` opens the filter box, and `/` again closes it AND clears the filter.

        A toggle rather than a separate escape binding, deliberately: the footer is the only place a key
        is discoverable and it is already at eight entries, so a second key for "undo the last one" is a
        line of footer spent on a reflex the same key can carry."""
        box = self.query_one("#filter", Input)
        if box.display:
            box.display = False
            box.value = ""
            self._set_filter("")
            self._tree().focus()
            return
        box.display = True
        box.focus()

    def on_input_changed(self, event: Input.Changed) -> None:
        if event.input.id == "filter":
            self._set_filter(event.value)

    def on_input_submitted(self, event: Input.Submitted) -> None:
        """Enter leaves the filter in place and gives the tree the cursor back - the operator has found
        what they were looking for and now wants to move around inside it."""
        if event.input.id == "filter":
            event.input.display = False
            self._tree().focus()

    def _set_filter(self, needle: str) -> None:
        """Apply a filter and rebuild the left pane, keeping the cursor where it was."""
        if needle == self._filter:
            return
        self._filter = needle
        self._repaint_everything()

    def _repaint_everything(self) -> None:
        """Rebuild the left pane, keeping the cursor on the row it was on when that row survives - and
        putting it somewhere real when it does not, because a pane with no cursor has nothing to show on
        the right.

        Two callers, and both are RARE by construction: a filter going up or down, and an operator picking
        a theme. Neither is on the per-second path, which is why a full rebuild is the affordable answer
        to both - a `TreeNode` cannot be hidden and its style cannot be changed without rewriting its
        label, so each of them is a rewrite of every row either way."""
        was = self._cursor_row()
        self._painted.clear()      # a theme change alters no TEXT, so the content guard has to be lifted
        self._mount_tree()
        target = next((nodes[-1] for index, nodes in self._chain_nodes.items()
                       if self._chain_rows[index][-1] is was), None)
        if target is not None:
            self._expected_row = was
            self._tree().move_cursor(target)
        row = self._cursor_row()
        if row is not None:
            self._show_details(row)

    def watch_theme(self, theme: str) -> None:
        """Repaint when the operator picks another theme in the command palette.

        The styles are read from `current_theme` at write time, so nothing about them is stale - but a
        `TreeNode` holds the `Text` it was last given, and no row's TEXT changes when a theme does. Hence
        the repaint, and hence `_repaint_everything` clearing `_painted` before it: the content guard
        would otherwise correctly suppress every single write."""
        if self.is_running and self._chain_nodes:
            self._repaint_everything()

    # ---------------------------------------------------------------- the command palette (item 9)

    def get_system_commands(self, screen: Screen) -> Iterable[SystemCommand]:
        """Every action this runner has, discoverable without a key (si#148 item 9, ctrl+p).

        `yield from super()` FIRST and deliberately: Textual's own commands come with the palette, and two
        of them answer questions this ticket raised. `Theme` is the honest answer to a terminal whose
        palette makes our green unreadable - the operator picks another one and `watch_theme` repaints.
        `Keys` opens a panel with help for the focused widget and a summary of the bindings, which is why
        this change adds no F1 of its own: `_step_header` already renders the manifest's `help:` for the
        step on screen, and a second door to a panel Textual already opens would cost a footer slot for
        nothing.
        """
        yield from super().get_system_commands(screen)
        yield SystemCommand("Follow the running step",
                            "Move the cursor to each step as it starts", self.action_follow)
        yield SystemCommand("Next failure", "Jump to the next failed step, wrapping",
                            self.action_next_failure)
        yield SystemCommand("Filter the plan", "Show only the rows matching a substring",
                            self.action_filter)
        yield SystemCommand("Copy this step's output", "To the clipboard", self.action_copy_details)
        yield SystemCommand("Save this step's output", "To a file under build/logs/",
                            self.action_save_details)
        yield SystemCommand("Transcript of this run",
                            "Write build/logs/run-transcript.log now, without waiting for the end",
                            self.action_save_transcript)

    def action_save_transcript(self) -> None:
        """Write the run transcript NOW. It is written again when the app exits; what this adds is the
        long run somebody wants to report on while it is still going."""
        path = write_run_transcript(self.pipeline, self.started)
        self.notify(f"transcript written to {path}" if path
                    else "nowhere to write a transcript to (no product context)", timeout=5)

    # ---------------------------------------------------------------- the runner

    @work(thread=True)
    def _run_steps(self) -> None:
        """Drive the shared walk (si#147) and repaint what it reports.

        The loop this replaced was the SECOND copy of that walk - the abort set, the skip marking, the
        RUNNING/OK/FAILED transitions - and `run_headless` held the first. They agreed only because
        somebody kept them agreeing, and a plan that declares `parallel:` is exactly the change that gets
        made in one of them. What is left here is six callbacks, each one a repaint.

        EVERY CALLBACK MAY ARRIVE ON A DIFFERENT THREAD. This worker is one thread; a fan runs its
        branches on more, and they call these hooks directly. `call_from_thread` is what each of them
        already did, and it is the right call from any thread that is not the UI's - which none of these
        is."""
        try:
            run_plan(self.pipeline, RunHooks(on_start=self._step_started, on_line=self._step_line,
                                             on_finish=self._step_finished, on_skip=self._step_skipped))
        finally:
            # `_on_done` RUNS WHATEVER LEAVES THE WALK (si#182). This is a Textual `@work(thread=True)`
            # worker, and Textual CATCHES a worker's exception - so before this `finally`, anything
            # raising out of `run_plan` did not take the app down, it simply stopped: the operator was
            # left watching a row on `↻` with a timer counting upwards forever and nothing on the screen
            # saying the run had ended. A crash that looks like work in progress is worse than a crash.
            #
            # `Step.run` now turns a body's crash into a verdict, so this covers what is left: a
            # `KeyboardInterrupt`, a `SystemExit`, and a fault in one of the four repaint callbacks
            # above. In all three the plan is incomplete and `_on_done` says so honestly - `overall_rc`
            # reads the states, and steps that never ran are not OK.
            self.call_from_thread(self._on_done)

    def _step_started(self, i: int) -> None:
        self.call_from_thread(self._refresh_row, i)             # -> RUNNING shown
        self.call_from_thread(self._follow_to, i)   # BEFORE the pane: `_begin_details` decides what to
        # write from where the cursor IS, so moving it first is what makes the pane open on the step
        # that just started instead of redrawing the aggregate the operator was left looking at.
        self.call_from_thread(self._begin_details, i)
        self.call_from_thread(self._repaint_status)

    def _step_line(self, i: int, line: str) -> None:
        self.call_from_thread(self._on_line, i, line)

    def _step_finished(self, i: int) -> None:
        self.call_from_thread(self._refresh_row, i)             # -> OK/FAILED
        self.call_from_thread(self._maybe_refresh_details, i)
        self.call_from_thread(self._repaint_status)

    def _step_skipped(self, i: int, reason: str) -> None:
        # The ONE mutation in this class that is not routed through `call_from_thread`, and it is
        # deliberate rather than an oversight (si#147, code review). It writes a dict the UI thread only
        # READS, from the same thread that immediately afterwards calls `call_from_thread` - which blocks
        # on the UI thread's reply, so the write is ordered before every read of it. Routing it through
        # the UI thread as well would buy nothing and would put the reason one frame behind the row that
        # needs it. `dict.setdefault` on an int key is one bytecode under CPython; a free-threaded build
        # is what would end that, exactly as for `Step.live`.
        self._skipped_because.setdefault(id(self.pipeline.steps[i]), reason)
        self.call_from_thread(self._refresh_row, i)
        self.call_from_thread(self._maybe_refresh_details, i)    # -> the pane names the scope
        self.call_from_thread(self._repaint_status)

    def _on_done(self) -> None:
        rc = overall_rc(self.pipeline)
        self.sub_title = "done - all passed" if rc == 0 else "done - failures (press q)"
        self._repaint_status()
        if self._bar is None:
            # SAME MOMENT si#265 NAMED, one widget over (si#306). This method is handed to
            # `call_from_thread` by a `@work(thread=True)` worker, so it arrives when the run ends and
            # not when the app chooses - including after the screen is gone, which is where `run_test()`
            # found it: `NoMatches: No nodes match '#steps'`, and it cost a release publish.
            #
            # THE BAR ANSWERS FOR THE TREE, and that is deliberate rather than indirect. si#265 made
            # `_bar` the one reference this app drops in `on_unmount`, so it is the app's marker for
            # "there is a screen right now" - a second marker for the tree would be a second source for
            # one fact, and the two would disagree the day only one of them is dropped.
            #
            # `_repaint_status` above already no-ops on its own; what follows does not. It moves a
            # cursor and renders a pane, and both reach widgets. Nothing to focus is not a failure: the
            # run is over and its verdict is already in `sub_title`.
            return
        # auto-focus the first failed step's details, if any
        for i, step in enumerate(self.pipeline.steps):
            if step.state == StepState.FAILED and i in self._chain_nodes:
                self._expected_row = self._chain_rows[i][-1]     # the app's own move, not the operator's
                self._tree().move_cursor(self._chain_nodes[i][-1])
                self._show_details(self._chain_rows[i][-1])
                break


# --- a walk: the same app, with a person where the subprocess was (si#205) ---------------------------


class _Answerable(Protocol):
    """What `_WalkApp` needs of the thing on the other side of a keypress - `tasks.walk.Prompt`.

    STRUCTURAL AND NOT AN IMPORT, deliberately. A `tasks` module imports the orchestrator and never the
    other way round, and a walk's vocabulary is a command's business: the runner's business is only that
    something is waiting for a yes or a no. Taking it by shape keeps that layering intact with no
    `TYPE_CHECKING` back-reference.
    """

    @property
    def question(self) -> str: ...

    def answer(self, accepted: bool) -> bool: ...

    def abandon(self) -> None: ...


class _WalkApp(_StepApp):
    """The step runner with two more keys: a person's verdict instead of a subprocess's exit code.

    EVERYTHING ELSE IS INHERITED, and that is the point rather than an economy. The tree, the status bar,
    the details pane the question is written into, follow mode putting the cursor on the step being asked,
    the copy/save keys, the transcript - a walk gets all of it because a walk IS a run. What a person
    changes is where one step's outcome comes from, and that is the `Step` body (`tasks.walk._answering`),
    not the app.

    THE TWO KEYS COST THE SAME, and the arrangement is what makes that true rather than the claim:

      * one key each, `a` and `r`, both unmodified, both single presses;
      * no default and no confirmation on either - nothing happens until one of the two is pressed, so
        neither is the path of least resistance and Enter is not a verdict;
      * FIRST in the footer, before the inherited eight. Textual's footer drops entries from the right on
        a narrow terminal, so the two keys that carry the session survive a width at which `Filter` and
        `Next failure` do not. A refusal that scrolled off the screen would not be as cheap as an
        acceptance that did not.

    `q` still quits, and it releases the question first (`action_quit`): a walk stopped half way is a
    legitimate outcome and it must not leave a worker thread waiting for a key nobody will press.
    """

    BINDINGS = [Binding("a", "accept", "Accept step"), Binding("r", "refuse", "Refuse step"),
                *_StepApp.BINDINGS]

    def __init__(self, pipeline: Pipeline, prompt: _Answerable) -> None:
        super().__init__(pipeline)
        self._prompt = prompt

    def action_accept(self) -> None:
        self._prompt.answer(True)

    def action_refuse(self) -> None:
        self._prompt.answer(False)

    async def action_quit(self) -> None:
        """Stop the walk. The waiting step is released BEFORE the app comes down, because the worker
        thread is what holds the process open: a `@work(thread=True)` worker blocked on an event nobody
        will set outlives `App.run()` and the interpreter waits for it at exit."""
        self._prompt.abandon()
        await super().action_quit()

    def on_unmount(self) -> None:
        """The same release, for every other way this app can end - a crash in a callback, `App.exit`
        from the command palette, the terminal going away. Idempotent, so both paths may run."""
        self._prompt.abandon()


def run_walk(pipeline: Pipeline, prompt: _Answerable) -> int:
    """Drive a walk in the Textual app and return its exit code. NOT a transcript writer.

    THREE THINGS DIFFER FROM `run_pipeline`, and each is the reason this is not that function with a flag.

    IT REFUSES INSTEAD OF FALLING BACK. `run_pipeline` drops to the headless runner when stdout is not a
    TTY or Textual will not import, which is right for a build and catastrophic here: the headless runner
    would call `Step.run` on forty questions with nobody to answer them, block on the first, and hang a
    CI job that thought it was running an acceptance test. `tasks.walk.walk` has already refused the
    non-TTY case; this refuses the other one.

    IT NORMALISES THE STEP THE PERSON WAS ON. Stopping a walk raises `WalkAbandoned` out of the step body,
    which by design is not caught by `Step.run` - so that step is left RUNNING, and a finished record must
    not carry a state that means "in flight". It is set to PENDING here, on the calling thread, after
    `App.run()` has returned and every worker is done: doing it from `_on_done` would race the app's own
    shutdown for the sake of one field.

    IT WRITES NO TRANSCRIPT. A walk's header is only composable once the app is down (the sitting's end
    time, the answers it produced), so `tasks.walk.write_record` writes it one frame later. The failure
    report is still printed here, for `run_pipeline`'s own reason: the pane that held the reason is gone
    the moment the app exits, and a refusal is exactly what somebody wants to read afterwards.
    """
    try:
        app = _WalkApp(pipeline, prompt)
    except Exception as exc:  # noqa: BLE001 - a walk has no headless fallback; say so and refuse
        raise ValueError(
            f"simplon: the acceptance walk needs the Textual runner to ask its questions in and it could "
            f"not be started ({exc}). Install the CLI's own dependencies and run it from a terminal - "
            f"there is no unattended mode, because a walk nobody answers is a record of nothing.") from exc
    app.run()
    settle(pipeline)
    for line in failure_report(pipeline):
        print(line, flush=True)
    return overall_rc(pipeline)


def settle(pipeline: Pipeline) -> None:
    """Give the step the person was stopped on the state it really has.

    A walk stopped mid-question raises `WalkAbandoned` out of the step body, which by design `Step.run`
    does not catch - so the step is left RUNNING and its rc is None. A finished record may not carry a
    state that means "in flight": `transcript` would print `(running)` on a run that is over, and a
    reader would take the one step everybody is asking about for work still going on.

    PENDING and not SKIPPED, and the distinction is the point rather than a nicety. SKIPPED means a
    failure declined to run this step; nothing declined this one, the walk simply ended before it. Both
    are already distinct from OK and FAILED, so `overall_rc` calls neither green either way - what the
    two spellings buy is a record that says which happened.

    Its own function so it can be seen red without a terminal: `run_walk` cannot be called from a test
    without one, and a normalisation only reachable through `App.run()` is a normalisation nothing checks.
    """
    for step in pipeline.steps:
        if step.state is StepState.RUNNING:
            step.state = StepState.PENDING
