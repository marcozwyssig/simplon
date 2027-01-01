"""The failure list per suite, read back out of the junit every gate in `suites:` left behind (si#679).

The junit files were durable and nobody read them: a red run named a count, and attributing it meant
downloading the report artifact and scraping XML. netctl wrote a script for it beside its own workflow
(`.github/scripts/junit_failures.py`); this is that capability as a kernel command over the `suites:`
section, so the population of reports it reads is the one the manifest declares rather than a list of
paths typed into a workflow.

WHICH REPORTS. A pytest gate's own `junit:` in the reports dir - `<stem>-filtered.xml` when `filtered` asks
for the exploratory run's, the file `testrun` writes for a run carrying passthrough args. A `command:` or
`impl:` gate's `results_from:` directory, for the JUnit XML its runner wrote there (a `ctest --output-junit`
file, a Gradle build's `TEST-*.xml`), at its top level only, the same reach `allure.merge_results` has over
that directory. Any other format there (a `dotnet test` TRX) is not read, and the gate SAYS so.

FOUR VERDICTS PER SUITE, AND ONLY ONE OF THEM IS RED HERE. PASSED; FAILED with the failing test ids, or with
the gate's own line where the gate was red over an all-green report (see TWO WITNESSES below);
INCOMPLETE when nothing failed but tests carry the not-started mark in their skip reason (`NOT_STARTED`, or
the product's own wording pinned with `with: { not_started: ... }`, si#1052); NO VERDICT when there is
no report to read. Failures alone exit 0: the gate's own step is already red, and a second red step for the
same cause says nothing new. A missing report is the opposite - nothing else in the run says "this suite
has no verdict", and a list that printed nothing for it would read as "0 failures", which is the recurring
defect: "nothing to do" and "failed" given one value. So it is NO VERDICT and red, WHATEVER THE CAUSE (a
cancelled run, a killed pytest, a preamble that never let the suite start).

TWO WITNESSES, NOT ONE (si#1165, Marco 2026-12-15). Each gate leaves its own record beside its JUnit report
(`verdict.write_gate_record`: verdict, rc, stage, line), and a suite is read from both (`_witnessed`). The XML
alone said PASSED for a pytest that ran every test green and exited 6 for its warnings - measured: `== unit:
PASSED`, `overall: PASSED` and a `success` check run beside a gate step that exited 6. A red record over an
all-green report is FAILED, with the gate's own line; a record never makes a suite greener than its XML. A report
with NO record beside it is NO VERDICT: the gate writes one in the same run as the XML and clears it first, so a
missing one is a gate that raised before it ended, pytest run by hand, or an older kernel's leftovers. The run's
stamp is still not read: it holds the last invoked gate only.

THERE IS NO SWITCH THAT MAKES A MISSING REPORT EXIT 0 (si#1052, asked for by netctl, whose own reporter
always exited 0 because "the verdict belongs to the suite step"). Weighed: where the suite step is already
red, this red is a second red step on a run that is red anyway, and costs nothing; where it is not - the
reports did not reach this step, a gate never ran in this job, a run nobody started - this exit code is the
ONLY red signal there is, and a 0 there makes "no report" and "no failures" one value at the exit-code seam.
netctl measured the text half of that defect itself (netctl#1935: run 43458633341 said GREEN with the
`system` report missing). An option whose text still says NO VERDICT but exits 0 would be read by everything
downstream of the exit code exactly as that GREEN was.

A SUITE THIS JOB WAS NEVER TO RUN IS NOT IN THIS JOB, AND NOT RED (si#1462). A product measured it: `test:failures` is
`after_all` and a member of its lab gate, so it also ended ci.yml, which runs none of the lab's suites, and was red
there for all of them. A derived workflow knows which suites each job runs and hands them to this step
(`runreport.HERE_ENV`, what `test:report` is told too). One outside them that left nothing here is named and is no red;
one inside them without a report is NO VERDICT as before, one that left anything here is read like any other, and one
that no task of the product runs is among them in every job. Without the variable - by hand, a hand-written workflow -
nothing says what was to run, and every missing report is red.

XFAILS ARE LISTED WITH THEIR REASON (si#1052, netctl#1508), one `XFAIL <suite>: <id> - <reason>` line each
beside the failures: an excused test did not run its assertion, and the reason says why, which a count
cannot. A reason past `REASON_MAX` characters is cut, visibly (`...`): the list exists to be scanned, and
the full text stays in the junit file.

A REPORT WITH NO TEST CASE IN IT IS NO VERDICT TOO, for `testrun._harvested`'s reason: a results file
carrying no case is what a runner whose selection matched nothing writes before it exits 0, and it is not
evidence that anything passed.

A GATE THIS TASK CANNOT READ IS NOT READ, AND NOT RED: an `impl`/`command` gate without `results_from`, or
one whose results are in another format. Nothing is missing there, and red would fail every run of a product
whose runners do not write JUnit, for a reason it cannot fix. That holds when EVERY gate is such a gate too:
the overall line then says NOT READ, never PASSED, and the command exits 0.

WHAT IT DOES NOT KNOW, said rather than discovered. There is no cutoff: a report left by an earlier run on
the same checkout is read as this run's. In CI every run starts from a fresh checkout, so the reports are
the run's own; on a workstation, the file's age is the reader's to judge.

OUTPUT: stdout, `failures.txt` (`failures-filtered.txt`) in the reports dir so two runs diff with plain
`diff`, and `$GITHUB_STEP_SUMMARY` when it is set.

ONE CHECK RUN PER SUITE, FROM THE SAME READING (si#1112, Marco 2026-12-12). Where the step is handed the commit
to report on in `CHECK_SHA_ENV` - a derived workflow's step is, with the pull request's head - each suite with a
verdict becomes one completed check run named after its gate, written through the Checks API with the run's own
token (`token: github`, `checks: write` on that job alone): PASSED is `success`, FAILED `failure`, and INCOMPLETE
`failure` too - tests were not started, and GitHub counts `neutral` as passing for a required check. The
per-level verdict on the pull request's checks tab and the list in the log are one reading, not two tools that
could disagree. A suite with NO VERDICT gets NO check run
(netctl#1380: a check run for a suite that never ran was published green, "No test results found!"; absence is
the safe direction, and this command is red for it anyway); neither does one NOT READ. Both are said in the log. A
check run that could not be written is red: the verdict did not reach the pull request, and nothing else says so.
Without the variable - a workstation, a hand-written workflow that did not ask - no check run is written, and the
log says that too. A filtered run writes none: it is partial by definition.
"""
from __future__ import annotations

import json
import os
import re
import xml.etree.ElementTree as ElementTree
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

from simplon.adapters import github
from simplon.kernel import log, verdict as gate_verdict
from simplon.manifest import context, testlevels, yamlwords
from simplon.manifest.load import Manifest
from simplon.tasks import gitops, runreport, testrun

#: THE SKIP REASON A PRODUCT GIVES A TEST IT NO LONGER STARTS, and the kernel's contract with it: a test
#: skipped with a reason containing this string is NOT STARTED, and its suite is INCOMPLETE rather than
#: PASSED. A product puts it in its own `pytest.skip(...)` (a suite budget that ran out, say), as text or
#: imported from here; a skip for any other reason is an ordinary skip.
NOT_STARTED = "simplon: not started"

#: How much of an xfail reason survives into the list (netctl#1508 measured a 400-character static reason
#: burying the one-line ones beside it); the full text stays in the junit file.
REASON_MAX = 160

PASSED, FAILED, INCOMPLETE, NO_VERDICT, NOT_READ = "PASSED", "FAILED", "INCOMPLETE", "NO VERDICT", "NOT READ"
#: si#1462: a suite this job was not to run, and that left nothing here.
NOT_HERE = "NOT IN THIS JOB"

#: The file the list is written to in the reports dir; a filtered run's carries `-filtered`.
OUT = "failures.txt"

#: The heading of the block appended to `$GITHUB_STEP_SUMMARY`.
SUMMARY_HEADING = "## Test failures per suite"

#: si#1112: the commit the check runs are written on. A derived workflow's step sets it to the pull request's head
#: (GitHub's `GITHUB_SHA` is the merge commit there, whose checks no pull request shows) or the pushed commit. A
#: `DELIVERY_*` name because the launcher's container route hands those across and not `GITHUB_*`.
CHECK_SHA_ENV = "DELIVERY_CHECK_RUN_SHA"
#: What the derived step sets it to.
CHECK_SHA_EXPRESSION = "${{ github.event.pull_request.head.sha || github.sha }}"

#: si#1112: a verdict's check run conclusion; a verdict missing here gets no check run. INCOMPLETE is `failure`: GitHub
#: counts `neutral` as passing for a required check, so "tests were not started" would satisfy one (review of #1179).
CONCLUSIONS = {PASSED: "success", FAILED: "failure", INCOMPLETE: "failure"}

#: GitHub refuses an `output.text` past 65535 characters; a longer list is cut, visibly, and stays whole in the log.
TEXT_MAX = 65535


@dataclass
class Suite:
    """One gate's reading. `why` explains a NO VERDICT or NOT READ; `failed` holds the red test ids,
    `xfailed` the excused ones, each with the reason its junit gave (empty when it gave none)."""

    name: str
    verdict: str = PASSED
    why: str = ""
    failed: list[str] = field(default_factory=list)
    passed: int = 0
    errors: int = 0
    skipped: int = 0
    xfailed: list[tuple[str, str]] = field(default_factory=list)
    not_started: int = 0

    @property
    def total(self) -> int:
        return len(self.failed) + self.passed + self.skipped + len(self.xfailed) + self.not_started


#: The one command that leaves a suite's own record beside its results, and the one that does it for every suite.
ACCEPT, FAILURES = "test:accept", "test:failures"


def without_a_record(manifest: Manifest, cfg: testrun.Suites) -> list[str]:
    """One sentence per suite this command would call NO VERDICT however its run ended, because its task is not
    `test:suite` (si#1467). None for a product without this command, and for a suite it does not read.

    A NOTICE AND NO REFUSAL. An entry no `test:suite` runs is meant in most manifests that have one (measured
    2026-12-31 over every reachable manifest): it names a command of the product's for its level and its results, and
    without this command nothing asks for a record. One started only by `test:accept` or with `--name` is meant too."""
    leaves = testlevels.leaves(manifest.tasks)
    lists = [f"`{leaf.words}`" for leaf in leaves if leaf.spec.command == FAILURES]
    accepted = any(leaf.spec.command == ACCEPT for leaf in leaves)
    said = []
    for run in cfg.runs if lists else ():
        by = [leaf for leaf in leaves if leaf.stands_for(testlevels.Run(run.name, run.command, testlevels.Kind(run.level, run.type)))]
        if not (run.suite or run.results_from) or any(leaf.executes == run.name for leaf in by) or (accepted and not by):
            continue
        runs = (f"{' and '.join(f'`{leaf.words}`' for leaf in by)} runs it without `{testrun.GATE_COORDINATE}`" if by
                else "no task runs it")
        said.append(f"suite `{run.name}`: {runs}, so no record says how it ended, and {' and '.join(lists)} is red with "
                    f"NO VERDICT for it, however its tests end. Run it by a task that is "
                    f'{{ {yamlwords.RUNS}: "{testrun.GATE_COORDINATE}", with: {{ name: {run.name} }} }}')
    return said


def _is_junit(root: ElementTree.Element) -> bool:
    return root.tag in ("testsuite", "testsuites")


def _read(suite: Suite, root: ElementTree.Element, mark: str) -> None:
    """Count one JUnit document's cases into `suite`; a skip whose reason contains `mark` is not started.
    A case id is `classname::name`, so a line diffs cleanly against the same line of another run."""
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
                suite.xfailed.append((nodeid, skip.get("message") or ""))
            elif mark in (skip.get("message") or ""):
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


def _pytest_suite(name: str, path: Path, shown: str, mark: str) -> Suite:
    suite = Suite(name)
    try:
        root = ElementTree.parse(path).getroot()
    except FileNotFoundError:
        suite.verdict, suite.why = NO_VERDICT, f"no report at {shown}"
        return suite
    except (OSError, ElementTree.ParseError) as exc:
        suite.verdict, suite.why = NO_VERDICT, f"{shown} cannot be read as JUnit XML ({exc})"
        return suite
    _read(suite, root, mark)
    return _settled(suite, shown)


def _harvested_suite(name: str, directory: Path, shown: str, mark: str) -> Suite:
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
            _read(suite, root, mark)
            read += 1
    if not read:
        # Results ARE there, in a format this command does not read (a TRX). Not NO VERDICT: the gate has one,
        # its own step said it, and red here would fail every run of a product whose runner is not JUnit.
        kinds = ", ".join(sorted({path.suffix or path.name for path in files}))
        suite.verdict, suite.why = NOT_READ, f"{shown} holds no JUnit XML (found: {kinds})"
        return suite
    return _settled(suite, shown)


def _witnessed(suite: Suite, reports: Path, shown: str, *, filtered: bool) -> Suite:
    """si#1165: the XML's verdict, held against the gate's own record beside it - the second witness.

    A red gate over an all-green report is FAILED: the XML cannot say that pytest exited 6 for its warnings, or
    that a command gate's runner returned non-zero after writing green cases, and a PASSED there publishes a
    `success` check run beside a red gate step. A report with NO record beside it is NO VERDICT: the gate of this
    kernel writes one in the run that writes the XML (`testrun.assess_gate`), so a missing one means a gate that
    raised before it finished, pytest run by hand, or an older kernel's leftovers - none of them a verdict. A
    record never makes a suite greener than its XML."""
    if suite.verdict not in (PASSED, FAILED, INCOMPLETE):
        return suite
    record_name = os.path.basename(gate_verdict.gate_record_path(str(reports), suite.name, filtered=filtered))
    try:
        record = gate_verdict.read_gate_record(str(reports), suite.name, filtered=filtered)
    except ValueError as unreadable:
        return Suite(suite.name, NO_VERDICT, f"{shown} is there, but the gate's own record is not readable: "
                                             f"{unreadable}")
    if record is None:
        return Suite(suite.name, NO_VERDICT, f"{shown} is there, but the gate's own record ({record_name}) is not "
                                             f"beside it, so nothing says how the gate ended; run the gate again")
    if record["verdict"] != gate_verdict.Verdict.PASSED.value and suite.verdict == PASSED:
        suite.verdict, suite.why = FAILED, f"the gate was red: {record.get('line') or record['verdict']}"
    return suite


def _left_nothing(gate: testrun.SuiteRun, root: Path, reports: Path, *, filtered: bool) -> bool:
    """Whether `gate` left no trace here: neither its own record nor a file of results."""
    if os.path.lexists(gate_verdict.gate_record_path(str(reports), gate.name, filtered=filtered)):
        return False
    if gate.suite:
        return not (reports / (f"{os.path.splitext(gate.junit)[0]}-filtered.xml" if filtered else gate.junit)).exists()
    directory = root / gate.results_from
    return not (directory.is_dir() and any(entry.is_file() for entry in directory.iterdir()))


def read(cfg: testrun.Suites, root: Path, *, filtered: bool, mark: str = NOT_STARTED,
         here: "Sequence[str] | None" = None) -> list[Suite]:
    """Every gate of `cfg`, in its declared order, read from the reports it left under `root` and held against
    each gate's own record (`_witnessed`); `mark` is the skip reason that says a test was not started. `here` names the
    suites a derived workflow's job runs (si#1462), None where nothing says it."""
    suites = []
    reports = root / cfg.reports
    for gate in cfg.runs:
        if (here is not None and gate.name not in here and (gate.suite or gate.results_from)
                and _left_nothing(gate, root, reports, filtered=filtered)):
            suites.append(Suite(gate.name, NOT_HERE, "this job does not run it"))
        elif gate.suite:
            name = f"{os.path.splitext(gate.junit)[0]}-filtered.xml" if filtered else gate.junit
            shown = f"{cfg.reports}/{name}"
            suites.append(_witnessed(_pytest_suite(gate.name, reports / name, shown, mark), reports, shown,
                                     filtered=filtered))
        elif gate.results_from:
            suites.append(_witnessed(_harvested_suite(gate.name, root / gate.results_from, gate.results_from, mark),
                                     reports, gate.results_from, filtered=filtered))
        else:
            kind = "an 'impl'" if gate.impl else "a 'command'"
            suites.append(Suite(gate.name, NOT_READ, f"{kind} gate without 'results_from' leaves no junit"))
    return suites


def _tally(suite: Suite) -> str:
    tally = (f"{len(suite.failed) - suite.errors} failed, {suite.errors} errors, {suite.passed} passed, "
             f"{suite.skipped} skipped")
    if suite.xfailed:
        tally += f", {len(suite.xfailed)} xfailed"
    if suite.not_started:
        tally += f", {suite.not_started} not started"
    return f"{tally} ({suite.total} total)"


def _excused(suite: Suite) -> list[str]:
    lines = []
    for nodeid, reason in suite.xfailed:
        # One line per test: a reason written over several lines would otherwise break the list's own format.
        reason = " ".join(reason.split())
        if len(reason) > REASON_MAX:
            reason = reason[:REASON_MAX].rstrip() + "..."
        lines.append(f"XFAIL {suite.name}: {nodeid}" + (f" - {reason}" if reason else ""))
    return lines


def render(suites: list[Suite]) -> str:
    """The list as plain text: per suite its verdict line, one `FAILED <suite>: <id>` line per red test and
    one `XFAIL <suite>: <id> - <reason>` line per excused one, then the overall line."""
    lines = []
    for suite in suites:
        detail = suite.why if suite.verdict in (NO_VERDICT, NOT_READ, NOT_HERE) else (
            _tally(suite) + (f" - {suite.why}" if suite.why else ""))
        lines.append(f"== {suite.name}: {suite.verdict} - {detail}")
        lines += [f"FAILED {suite.name}: {nodeid}" for nodeid in suite.failed]
        lines += _excused(suite)
    lines += ["", f"== overall: {overall(suites)}"]
    return "\n".join(lines) + "\n"


def no_verdict(suites: list[Suite]) -> bool:
    """A suite without a report: the one red outcome. A gate this command cannot read is not one - a run in
    which EVERY gate is NOT READ (a .NET product whose runners write TRX) has nothing missing, and red there
    would fail every run for a reason the product cannot fix."""
    return any(suite.verdict == NO_VERDICT for suite in suites)


def overall(suites: list[Suite]) -> str:
    """Every finding of the run, worst first; PASSED only when every gate of this job was read and none had one. A gate
    not read is named last and is not red; a run of nothing but such gates says so rather than PASSED. So is a gate this
    job does not run, and a job that runs none says that."""
    elsewhere = [suite.name for suite in suites if suite.verdict == NOT_HERE]
    if elsewhere:
        suites = [suite for suite in suites if suite.verdict != NOT_HERE]
        return "; ".join([*([overall(suites)] if suites else []), f"{NOT_HERE} ({', '.join(elsewhere)})"])
    if all(suite.verdict == NOT_READ for suite in suites):
        return f"{NOT_READ} (no gate in 'suites:' left a junit report this command reads)"
    parts = []
    missing = [suite.name for suite in suites if suite.verdict == NO_VERDICT]
    if missing:
        parts.append(f"{NO_VERDICT} ({', '.join(missing)})")
    failed = sum(len(suite.failed) for suite in suites)
    if failed:
        red = [suite.name for suite in suites if suite.failed]
        parts.append(f"{FAILED} ({failed} failed in {', '.join(red)})")
    gate_red = [suite.name for suite in suites if suite.verdict == FAILED and not suite.failed]
    if gate_red:
        parts.append(f"{FAILED} ({', '.join(f'{name}: the gate was red' for name in gate_red)})")
    not_started = sum(suite.not_started for suite in suites)
    if not_started:
        parts.append(f"{INCOMPLETE} ({not_started} not started)")
    unread = [suite.name for suite in suites if suite.verdict == NOT_READ]
    if unread:
        parts.append(f"{NOT_READ} ({', '.join(unread)})")
    return "; ".join(parts) or PASSED


def fenced(text: str) -> str:
    """`text` as a markdown code block whose fence is longer than any backtick run inside it, so a test id or
    an xfail reason carrying ``` cannot close the block early and spill into the step summary as markdown."""
    longest = max((len(run) for run in re.findall("`+", text)), default=0)
    fence = "`" * max(3, longest + 1)
    return f"{fence}\n{text}{fence}\n"


def _check_output(suite: Suite) -> tuple[str, str, str]:
    """(title, summary, text) of one suite's check run: the verdict and its tally, and the suite's lines of the list."""
    tally = _tally(suite)
    text = render([suite]).split("\n\n== overall:", 1)[0] + "\n"
    if len(text) > TEXT_MAX:
        cut = "\n... cut here: GitHub takes 65535 characters; the whole list is in the step's log and failures.txt\n"
        text = text[:TEXT_MAX - len(cut)] + cut
    return f"{suite.verdict} - {tally}", f"`{suite.name}`: {tally}", text


def publish(suites: list[Suite], sha: str) -> int:
    """One check run per suite with a verdict, on `sha` (si#1112, see the module docstring); 1 when one could not be
    written or the repository could not be asked, 0 otherwise. Every suite is said, a written one with its link."""
    try:
        gitops.configure(context.current().root)
        repo = github.repository(gitops.origin_url())
    except github.Unanswered as unanswered:
        log.error(f"test:failures: no check run was written, the repository could not be asked: {unanswered}")
        return 1
    rc = 0
    for suite in suites:
        conclusion = CONCLUSIONS.get(suite.verdict)
        if conclusion is None:
            (log.info if suite.verdict == NOT_HERE else log.warn)(
                f"test:failures: no check run for `{suite.name}`: {suite.verdict} - {suite.why}")
            continue
        title, said, text = _check_output(suite)
        try:
            url = github.check_run(repo, suite.name, sha, conclusion, title, said, text)
        except github.Unanswered as unanswered:
            log.error(f"test:failures: the check run of `{suite.name}` was not written: {unanswered}")
            rc = 1
            continue
        log.info(f"check run `{suite.name}`: {conclusion} on {sha[:12]} {url}".rstrip())
    return rc


def summary(filtered: bool = False, not_started: str = NOT_STARTED) -> int:
    """Print the failures of every suite in `suites:` from the junit each left behind, write them to the
    reports dir and to `$GITHUB_STEP_SUMMARY`; red only when a suite has no verdict.

    `not_started` is the skip reason the product's own suite gives a test it no longer starts, when that is
    not the kernel's `NOT_STARTED` (si#1052: netctl's suite budget writes `#1935: suite budget`)."""
    if not not_started.strip():
        # The mark is matched as a substring: an empty one is in every skip reason, a blank one in every
        # reason with a space, so either would call ordinary skips not started and their suites INCOMPLETE.
        log.error(f"test:failures: `not_started` ({not_started!r}; `--not-started` on the command line) is "
                  "blank, and a blank mark matches ordinary skip reasons; give the text the product's suite "
                  f"puts in a test it no longer starts, or leave it out for '{NOT_STARTED}'")
        return 2
    cfg = testrun.config()
    root = context.current().root
    told = os.environ.get(runreport.HERE_ENV)
    suites = read(cfg, root, filtered=filtered, mark=not_started, here=json.loads(told) if told else None)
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
            stream.write(f"{SUMMARY_HEADING}\n\n{fenced(text)}")
    sha = os.environ.get(CHECK_SHA_ENV, "").strip()
    if filtered or not sha:
        log.info(f"no check run written: {'a filtered run is partial' if filtered else f'{CHECK_SHA_ENV} is not set'}"
                 " (a derived workflow's step sets it to the commit the checks belong to)")
        published = 0
    else:
        published = publish(suites, sha)
    return 1 if no_verdict(suites) or published else 0
