"""The failure list per suite, read back out of the junit every gate in `suites:` left behind (si#679).

The junit files were durable and nobody read them: a red run named a count, and attributing it meant
downloading the report artifact and scraping XML. netctl wrote a script for it beside its own workflow
(`.github/scripts/junit_failures.py`); this is that capability as a kernel task over the `suites:`
section, so the population of reports it reads is the one the manifest declares rather than a list of
paths typed into a workflow.

WHICH REPORTS. A pytest gate's own `junit:` in the reports dir - `<stem>-filtered.xml` when `filtered` asks
for the exploratory run's, the file `testrun` writes for a run carrying passthrough args. A `command:` or
`impl:` gate's `results_from:` directory, for the JUnit XML its runner wrote there (a `ctest --output-junit`
file, a Gradle build's `TEST-*.xml`), at its top level only, the same reach `allure.merge_results` has over
that directory. Any other format there (a `dotnet test` TRX) is not read, and the gate SAYS so.

FOUR VERDICTS PER SUITE, AND ONLY ONE OF THEM IS RED HERE. PASSED; FAILED with the failing test ids;
INCOMPLETE when nothing failed but tests carry `NOT_STARTED` in their skip reason; NO VERDICT when there is
no report to read. Failures alone exit 0: the gate's own step is already red, and a second red step for the
same cause says nothing new. A missing report is the opposite - nothing else in the run says "this suite
has no verdict", and a list that printed nothing for it would read as "0 failures", which is the recurring
defect: "nothing to do" and "failed" given one value. So it is NO VERDICT and red, WHATEVER THE CAUSE (a
cancelled run, a killed pytest, a preamble that never let the suite start): the file is the only witness
read here, and the run's stamp is not (it holds the last invoked gate only).

A REPORT WITH NO TEST CASE IN IT IS NO VERDICT TOO, for `testrun._harvested`'s reason: a results file
carrying no case is what a runner whose selection matched nothing writes before it exits 0, and it is not
evidence that anything passed.

A GATE THIS TASK CANNOT READ IS NOT READ, AND NOT RED: an `impl`/`command` gate without `results_from`, or
one whose results are in another format. Nothing is missing there, and red would fail every run of a product
whose runners do not write JUnit, for a reason it cannot fix. That holds when EVERY gate is such a gate too:
the overall line then says NOT READ, never PASSED, and the task exits 0.

WHAT IT DOES NOT KNOW, said rather than discovered. There is no cutoff: a report left by an earlier run on
the same checkout is read as this run's. In CI every run starts from a fresh checkout, so the reports are
the run's own; on a workstation, the file's age is the reader's to judge.

OUTPUT: stdout, `failures.txt` (`failures-filtered.txt`) in the reports dir so two runs diff with plain
`diff`, and `$GITHUB_STEP_SUMMARY` when it is set.
"""
from __future__ import annotations

import os
import xml.etree.ElementTree as ElementTree
from dataclasses import dataclass, field
from pathlib import Path

from simplon.kernel import log
from simplon.manifest import context
from simplon.tasks import testrun

#: THE SKIP REASON A PRODUCT GIVES A TEST IT NO LONGER STARTS, and the kernel's contract with it: a test
#: skipped with a reason containing this string is NOT STARTED, and its suite is INCOMPLETE rather than
#: PASSED. A product puts it in its own `pytest.skip(...)` (a suite budget that ran out, say), as text or
#: imported from here; a skip for any other reason is an ordinary skip.
NOT_STARTED = "simplon: not started"

PASSED, FAILED, INCOMPLETE, NO_VERDICT, NOT_READ = "PASSED", "FAILED", "INCOMPLETE", "NO VERDICT", "NOT READ"

#: The file the list is written to in the reports dir; a filtered run's carries `-filtered`.
OUT = "failures.txt"

#: The heading of the block appended to `$GITHUB_STEP_SUMMARY`.
SUMMARY_HEADING = "## Test failures per suite"


@dataclass
class Suite:
    """One gate's reading. `why` explains a NO VERDICT or NOT READ; `failed` holds the red test ids."""

    name: str
    verdict: str = PASSED
    why: str = ""
    failed: list[str] = field(default_factory=list)
    passed: int = 0
    errors: int = 0
    skipped: int = 0
    xfailed: int = 0
    not_started: int = 0

    @property
    def total(self) -> int:
        return len(self.failed) + self.passed + self.skipped + self.xfailed + self.not_started


def _is_junit(root: ElementTree.Element) -> bool:
    return root.tag in ("testsuite", "testsuites")


def _read(suite: Suite, root: ElementTree.Element) -> None:
    """Count one JUnit document's cases into `suite`. A case id is `classname::name`, so a line diffs
    cleanly against the same line of another run."""
    for case in root.iter("testcase"):
        nodeid = "::".join(part for part in (case.get("classname"), case.get("name")) if part)
        skip = case.find("skipped")
        if case.find("failure") is not None:
            suite.failed.append(nodeid)
        elif case.find("error") is not None:
            suite.failed.append(nodeid)
            suite.errors += 1
        elif skip is not None:
            # pytest writes an XFAIL as `<skipped type="pytest.xfail">`: excused, not a skip nobody meant.
            if skip.get("type") == "pytest.xfail":
                suite.xfailed += 1
            elif NOT_STARTED in (skip.get("message") or ""):
                suite.not_started += 1
            else:
                suite.skipped += 1
        else:
            suite.passed += 1


def _settled(suite: Suite, shown: str) -> Suite:
    """The verdict of a suite whose reports were all read; `shown` names them for a NO VERDICT."""
    if suite.total == 0:
        suite.verdict, suite.why = NO_VERDICT, f"{shown} holds no test case"
    elif suite.failed:
        suite.verdict = FAILED
    elif suite.not_started:
        suite.verdict = INCOMPLETE
    return suite


def _pytest_suite(name: str, path: Path, shown: str) -> Suite:
    suite = Suite(name)
    try:
        root = ElementTree.parse(path).getroot()
    except FileNotFoundError:
        suite.verdict, suite.why = NO_VERDICT, f"no report at {shown}"
        return suite
    except (OSError, ElementTree.ParseError) as exc:
        suite.verdict, suite.why = NO_VERDICT, f"{shown} cannot be read as JUnit XML ({exc})"
        return suite
    _read(suite, root)
    return _settled(suite, shown)


def _harvested_suite(name: str, directory: Path, shown: str) -> Suite:
    """The JUnit XML a product's own runner wrote into `results_from`, every file of it one suite."""
    suite = Suite(name)
    if not directory.is_dir():
        suite.verdict, suite.why = NO_VERDICT, f"no directory at {shown}"
        return suite
    files = sorted(entry for entry in directory.iterdir() if entry.is_file())
    if not files:
        suite.verdict, suite.why = NO_VERDICT, f"{shown} is empty"
        return suite
    read = 0
    for path in files:
        if path.suffix.lower() != ".xml":
            continue
        try:
            root = ElementTree.parse(path).getroot()
        except (OSError, ElementTree.ParseError) as exc:
            suite.verdict, suite.why = NO_VERDICT, f"{shown}/{path.name} cannot be read as JUnit XML ({exc})"
            return suite
        if _is_junit(root):
            _read(suite, root)
            read += 1
    if not read:
        # Results ARE there, in a format this task does not read (a TRX). Not NO VERDICT: the gate has one,
        # its own step said it, and red here would fail every run of a product whose runner is not JUnit.
        kinds = ", ".join(sorted({path.suffix or path.name for path in files}))
        suite.verdict, suite.why = NOT_READ, f"{shown} holds no JUnit XML (found: {kinds})"
        return suite
    return _settled(suite, shown)


def read(cfg: testrun.Suites, root: Path, *, filtered: bool) -> list[Suite]:
    """Every gate of `cfg`, in its declared order, read from the reports it left under `root`."""
    suites = []
    for gate in cfg.gates:
        if gate.suite:
            name = f"{os.path.splitext(gate.junit)[0]}-filtered.xml" if filtered else gate.junit
            shown = f"{cfg.reports}/{name}"
            suites.append(_pytest_suite(gate.name, root / cfg.reports / name, shown))
        elif gate.results_from:
            suites.append(_harvested_suite(gate.name, root / gate.results_from, gate.results_from))
        else:
            kind = "an 'impl'" if gate.impl else "a 'command'"
            suites.append(Suite(gate.name, NOT_READ, f"{kind} gate without 'results_from' leaves no junit"))
    return suites


def _tally(suite: Suite) -> str:
    tally = (f"{len(suite.failed) - suite.errors} failed, {suite.errors} errors, {suite.passed} passed, "
             f"{suite.skipped} skipped")
    if suite.xfailed:
        tally += f", {suite.xfailed} xfailed"
    if suite.not_started:
        tally += f", {suite.not_started} not started"
    return f"{tally} ({suite.total} total)"


def render(suites: list[Suite]) -> str:
    """The list as plain text: per suite its verdict line and one `FAILED <suite>: <id>` line per red test,
    then the overall line."""
    lines = []
    for suite in suites:
        detail = suite.why if suite.verdict in (NO_VERDICT, NOT_READ) else _tally(suite)
        lines.append(f"== {suite.name}: {suite.verdict} - {detail}")
        lines += [f"FAILED {suite.name}: {nodeid}" for nodeid in suite.failed]
    lines += ["", f"== overall: {overall(suites)}"]
    return "\n".join(lines) + "\n"


def no_verdict(suites: list[Suite]) -> bool:
    """A suite without a report: the one red outcome. A gate this task cannot read is not one - a run in
    which EVERY gate is NOT READ (a .NET product whose runners write TRX) has nothing missing, and red there
    would fail every run for a reason the product cannot fix."""
    return any(suite.verdict == NO_VERDICT for suite in suites)


def overall(suites: list[Suite]) -> str:
    """Every finding of the run, worst first; PASSED only when every gate was read and none had one. A gate
    not read is named last and is not red; a run of nothing but such gates says so rather than PASSED."""
    if all(suite.verdict == NOT_READ for suite in suites):
        return f"{NOT_READ} (no gate in 'suites:' left a junit report this task reads)"
    parts = []
    missing = [suite.name for suite in suites if suite.verdict == NO_VERDICT]
    if missing:
        parts.append(f"{NO_VERDICT} ({', '.join(missing)})")
    failed = sum(len(suite.failed) for suite in suites)
    if failed:
        red = [suite.name for suite in suites if suite.failed]
        parts.append(f"{FAILED} ({failed} failed in {', '.join(red)})")
    not_started = sum(suite.not_started for suite in suites)
    if not_started:
        parts.append(f"{INCOMPLETE} ({not_started} not started)")
    unread = [suite.name for suite in suites if suite.verdict == NOT_READ]
    if unread:
        parts.append(f"{NOT_READ} ({', '.join(unread)})")
    return "; ".join(parts) or PASSED


def summary(filtered: bool = False) -> int:
    """Print the failures of every suite in `suites:` from the junit each left behind, write them to the
    reports dir and to `$GITHUB_STEP_SUMMARY`; red only when a suite has no verdict."""
    cfg = testrun.config()
    root = context.current().root
    suites = read(cfg, root, filtered=filtered)
    text = render(suites)
    print(text, end="")
    reports = root / cfg.reports
    reports.mkdir(parents=True, exist_ok=True)
    out = reports / (f"{Path(OUT).stem}-filtered.txt" if filtered else OUT)
    out.write_text(text, encoding="utf-8")
    log.info(f"failure list written to {out}")
    step_summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if step_summary:
        with open(step_summary, "a", encoding="utf-8") as stream:
            stream.write(f"{SUMMARY_HEADING}\n\n```\n{text}```\n")
    return 1 if no_verdict(suites) else 0
