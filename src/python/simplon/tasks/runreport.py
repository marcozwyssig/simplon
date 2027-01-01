"""One Allure report per run, over every test level the run executed (si#1368).

HOW THE RESULTS GET THERE. Every command that runs a test level leaves a HAND-IN, a directory of its own below
`<reports>/levels/`: its result files and `level.json`, the record that says which level, which run, how it ended.
The record is written BEFORE the level starts ("started") and again when it ended, so a level that was killed is
told from one nobody ran. One function (`assemble`) makes a report out of hand-ins, whoever collected them: the end
of a run on a workstation, `test:report`, `test:accept`, or the last job of a derived workflow, which gets every
other job's hand-ins as artifacts.

WHAT IS IN IT (`entries`): each run of `suites:`, whichever task executes it, and every other test the manifest declares
(`simplon.manifest.testlevels`, which also says the level and the type). Nothing of it is declared twice.

WHERE A RUNNER'S RESULTS ARE. `test:suite` with `paths:` hands pytest a JUnit path inside the hand-in, which needs no plugin. For any
other runner the kernel knows result FORMATS (`allure.COUNTABLE`) and not places: after the command it takes every
JUnit or TRX file below the product root written since the command started - Gradle's `build/test-results/*/TEST-*.xml`
in any module, Maven's surefire reports, a `ctest --output-junit` or `jest-junit` file. A directory the product names
itself (`suites: report: merge:`, a gate's `results_from:`) wins: when one holds fresh files, nothing is searched. A
runner that writes no file leaves nothing to find, and the report says that instead of showing the level green.

GROUPED BY LEVEL, measured on the pinned allure 2.44.0. An allure raw result takes `parentSuite`, so its own one moves
one level down. A JUnit XML cannot (si#79: its plugin sets resultFormat, suite, host, testClass and package and nothing
adds a sixth), but its `suite` IS the `<testsuite name>`: the copy in the report carries the level there and the class
in front of the test's name. A TRX's `suite` is the class name of its `<TestMethod>`, treated the same. The file is still read by allure's own plugin, nothing is converted, and the runner's own
file is not touched.

WHAT DID NOT RUN is a top-level entry of the report beside the levels, `system: NOT RUN`, with one test marked skipped
(broken where something was lost), so the overview is never all green with a level missing. The entry says it is
simplon's and why.

THE RUN is what one start of the launcher does, its plan's steps included: `RUN_ENV` carries its id to them. A report
at the end of a run takes the hand-ins of that id and no other (si#70). `test:report` typed on its own has no run
behind it and takes what is there, as it always did, with the time of each.

IN CI every step is a start of its own, so nothing is rendered at the end of each: `test:report` does it, in the one
job or in a last one (`cipipeline`). The derived workflow says which tests it runs (`HERE_ENV`, `NEEDS_ENV`), so that one
another workflow runs reads "not in this workflow" (si#450).

THE FIVE LEVELS are a page of their own beside allure's (`testoverview`, si#450), made of the same lines: a level nobody
tested is a line with its reason there, which allure has no place for.

A REPORT NEVER CHANGES A VERDICT. A hand-in or an automatic report that cannot be written is said loudly and the
command keeps its exit code; `test:report` and `test:accept` stay red on a failed render (si#6), since that is their
own job.
"""
from __future__ import annotations

import contextlib
import hashlib
import json
import os
import posixpath
import re
import shutil
import tarfile
import time
import uuid
import zlib
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple
from xml.etree import ElementTree

from simplon.adapters import hostinstall
from simplon.kernel import log, secrets
from simplon.manifest import context, outputs, signatures, testlevels
from simplon.model import work
from simplon.model.work import Task
from simplon.tasks import allure, testoverview

if TYPE_CHECKING:
    from simplon.manifest.load import Manifest
    from simplon.tasks.testrun import Suites

#: Below the reports directory: the hand-ins, the directory a report is assembled in, and where the last job of a
#: workflow finds the other jobs' hand-ins.
HANDINS, ASSEMBLED, JOBS = "levels", "allure-run", "jobs"
#: One job's hand-ins as they cross to the last job, beside `HANDINS` (si#1479).
HANDINS_ARCHIVE = f"{HANDINS}.tar.gz"
RECORD = "level.json"
#: What `test:suite` with `paths:` lets pytest write into its hand-in.
JUNIT = "junit.xml"
#: Beside the hand-ins: which run rendered a report, and from which of them.
RENDERED = "report.json"
#: What the name of the page with the levels begins with, beside `allure-<stamp>.html`.
OVERVIEW = "tests"

#: The id of the run this process belongs to, `<epoch second>-<random>`; the outermost start of the launcher sets it.
RUN_ENV = "DELIVERY_RUN"
#: In a derived workflow with several test jobs: this job's name (a matrix cell's included) and its attempt.
JOB_ENV = "DELIVERY_TEST_JOB"
ATTEMPT_ENV = "DELIVERY_TEST_ATTEMPT"
#: Its last job: what each job was to run (`Unit` as JSON), and GitHub's `needs` context.
PLAN_ENV = "DELIVERY_TEST_PLAN"
NEEDS_ENV = "DELIVERY_TEST_NEEDS"
#: In a workflow whose one job runs every test: the hand-ins the job was to leave, as a JSON list. Any other test is none of
#: this workflow, and one of these without a hand-in was stopped before it.
HERE_ENV = "DELIVERY_TEST_HERE"
#: Set on the report a derived release makes right before it publishes its GitHub Release (si#1476): it covers what ran so far
#: and lands in `for_the_release()`. The same name on the publish says that the workflow made one, or tried to.
RELEASE_ENV = "DELIVERY_TEST_RELEASE"

STARTED, PASSED, FAILED, NOT_RUN = testoverview.STARTED, testoverview.PASSED, testoverview.FAILED, testoverview.NOT_RUN
Line = testoverview.Line
#: Why a test has no result in the report of a workflow that does not run it.
NOT_IN_THIS_WORKFLOW = "not in this workflow"
#: The same in the report of a release, which is made while other jobs of the workflow have not started yet.
NOT_BEFORE_THE_RELEASE = "it did not run before the release was published"

#: Directories no runner leaves its results in, and where a search would cost the most or find another tool's files.
_NOT_SEARCHED = frozenset({".git", "node_modules", ".venv", "venv", "__pycache__", "site-packages", ".gradle"})

#: Where a module's build tool puts its results: Gradle, Maven (two), dotnet, allure's adapters.
_RESULT_DIRS = frozenset({"test-results", "surefire-reports", "failsafe-reports", "TestResults", "allure-results"})
#: The directories of build output, which are no part of a module's name.
_OUTPUT_DIRS = frozenset({"build", "target", "bin", "out"})
#: What the report calls the module that is the product itself.
ROOT_MODULE = "the product root"

BESIDE_HINT = ("Two tests that leave their files anywhere cannot run at once and be told apart: run one after the other (no "
               "`parallel:`), or make it an entry of `suites: runs:` with `results_from:`")
NO_FILE_HINT = ("No JUnit or TRX file was written while it ran. Let the runner write one (pytest `--junit-xml=`, ctest "
                "`--output-junit`, dotnet test `--logger trx`), or name its directory under `suites: report: merge:`. "
                "A runner that found everything up to date (Gradle) writes none either")


class Entry(NamedTuple):
    """One test of the product: its hand-in's directory name, what the report calls it, its levels and types, and the
    command words that run it. `counts`: whether its runner is expected to leave result files; a check of the kernel's
    that starts no runner is its own verdict."""

    slug: str
    heading: str
    level: tuple[str, ...] = ()
    type: tuple[str, ...] = ()
    words: tuple[str, ...] = ()
    counts: bool = True
    advisory: bool = False      # every task that runs it is one whose red decides nothing

    @property
    def finds(self) -> bool:
        """Whether it may write result files whose place nobody declared: not a check of the kernel's, and not a linter."""
        return self.counts and self.type != ("maintainability",)


#: The kernel's tests that run a product's test runner, whose result files the report takes.
RUNS_A_RUNNER = frozenset({testlevels.SUITE, "test:host-gradle"})


def _advisory(leaf: testlevels.Leaf) -> bool:
    return bool(getattr(leaf.spec, "advisory", False))


def entries(mf: "Manifest", cfg: "Suites | None") -> tuple[Entry, ...]:
    """Every test the manifest declares (`testlevels.is_test`), the suites first and in their order."""
    runs = [testlevels.Run(run.name, run.command, testlevels.Kind(run.level, run.type)) for run in (cfg.runs if cfg else ())]
    kinds = testlevels.of(mf.tasks, runs, cfg.logs_command if cfg else "")
    leaves = testlevels.leaves(mf.tasks)
    out: list[Entry] = []
    taken: set[str] = set()
    for run in runs:
        by = [leaf for leaf in leaves if leaf.stands_for(run)]
        words = tuple(leaf.words for leaf in by)
        taken.update(words)
        out.append(Entry(run.name, run.name, *kinds.runs[run.name], words, advisory=bool(by) and all(_advisory(leaf) for leaf in by)))
    for leaf in leaves:
        if leaf.words in kinds.tasks and leaf.words not in taken:
            counts = not leaf.spec.command.startswith("test:") or leaf.spec.command in RUNS_A_RUNNER
            out.append(Entry(re.sub(r"[^A-Za-z0-9._-]", "-", leaf.words), leaf.name, *kinds.tasks[leaf.words],
                             (leaf.words,), counts, _advisory(leaf)))
    # Two tasks of one name are two entries and need two names in the report: a suite or the `test` group keeps it.
    plain: dict[str, str] = {}
    for entry in sorted(out, key=lambda entry: entry.slug.startswith("build-")):
        plain.setdefault(entry.heading, entry.slug)
    return tuple(entry if plain[entry.heading] == entry.slug
                 else entry._replace(heading=f"{entry.heading} ({' '.join(entry.words)})") for entry in out)


def suites_of(data: Mapping[str, object], source: str = "manifest") -> "Suites | None":
    from simplon.tasks import testrun
    return testrun.declared(data, source) if data.get("suites") else None


def reports_of(data: Mapping[str, object], source: str = "manifest") -> str:
    """The reports directory, relative to the product root: `suites: reports:` and its defaults, and for a product
    without `suites:` the one below the build output, which every product ignores in git."""
    cfg = suites_of(data, source)
    return cfg.reports if cfg else posixpath.join(outputs.declared(data, source), "reports")


def _reports(cfg: "Suites | None" = None) -> Path:
    ctx = context.current()
    return ctx.root / cfg.reports if cfg else ctx.root / reports_of(ctx.manifest_data(), str(ctx.manifest_path))


# --- a hand-in ---------------------------------------------------------------------------------------------------


def _tally(path: Path) -> tuple[int | None, int]:
    """The test cases in a result file (None: a format the kernel cannot count) and how many of them are red."""
    if path.name.endswith("-result.json"):
        try:
            status = json.loads(path.read_text(encoding="utf-8")).get("status")
        except (OSError, ValueError, AttributeError):
            return None, 0
        return 1, int(status in ("failed", "broken"))
    cases = allure._cases_in(str(path))
    if cases is None:
        return None, 0
    red = 0
    for element in ElementTree.parse(path).getroot().iter():
        tag = allure._tag(element)
        red += (tag in ("failure", "error") or (tag == "UnitTestResult" and element.get("outcome") == "Failed")
                or (tag == "test" and element.get("result") == "Fail"))
    return cases, red


def _says_nothing(path: Path) -> bool:
    """Whether a file is pytest's word that a fixture went through and nothing else (si#1479): one for each fixture of each
    test, 189364 of the 209833 files of simplon's own suite, and more than half of its report. One with a step, an
    attachment, a link, a description or a fixture that did not pass is kept, and so is one that cannot be read."""
    if not path.name.endswith("-container.json"):
        return False
    try:
        container = json.loads(path.read_text(encoding="utf-8"))
        fixtures = [*(container.get("befores") or []), *(container.get("afters") or [])]
        return not (container.get("links") or container.get("description") or any(
            set(fixture) - {"name", "status", "start", "stop", "stage"} or fixture.get("status", "passed") != "passed"
            for fixture in fixtures))
    except (OSError, ValueError, AttributeError, TypeError):
        return False


def _stamp(path: Path) -> tuple[str, int]:
    """A result file as a hand-in claims it, so a lookup and never a search: a suite leaves over 100000 of them."""
    return str(path), path.stat().st_mtime_ns


def module_of(relative: str) -> "str | None":
    """The module a result file was written in, read off its path below the product root (si#1373): "" for the root,
    None where no build tool's own directory for results is in the path, which then names no module."""
    parts = posixpath.dirname(relative).split("/")
    at = next((n for n, part in enumerate(parts) if part in _RESULT_DIRS), None)
    return None if at is None else "/".join(part for part in parts[:at] if part not in _OUTPUT_DIRS)


def _named_dirs(cfg: "Suites | None", root: Path) -> list[Path]:
    """The directories the product itself names as holding results."""
    if cfg is None:
        return []
    named = [*cfg.merge, *(gate.results_from for gate in cfg.runs if gate.results_from)]
    return [root / name for name in dict.fromkeys(named)]


def _files(directory: Path) -> list[Path]:
    return sorted(path for path in directory.glob("*") if path.is_file() and path.name != allure.ENVIRONMENT)


def _written_since(root: Path, since: float, passed_over: Sequence[Path]) -> list[Path]:
    """Every result file below `root` written since `since`: recognised by its content, not by its place."""
    over = {str(path) for path in passed_over}
    found: list[Path] = []
    for here, dirs, names in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in _NOT_SEARCHED and os.path.join(here, d) not in over)
        for name in sorted(names):
            path = Path(here, name)
            if name.lower().endswith((".xml", ".trx")):
                with contextlib.suppress(OSError):  # gone, or a dangling link: not a result
                    if path.stat().st_mtime >= since and allure._cases_in(str(path)) is not None:
                        found.append(path)
    return found


@dataclass
class HandIn:
    """One level's hand-in while its command runs. Nothing here raises: `_guarded` says what went wrong."""

    entry: Entry
    directory: Path
    root: Path
    cfg: "Suites | None"
    since: float
    #: Whether to search the product for result files: not for a gate whose pytest the kernel starts itself.
    search: bool = True
    #: What lay in the shared results directory before a gate ran (name -> mtime), None for a plain command.
    before: "dict[str, int] | None" = None
    record: dict[str, object] = field(default_factory=dict)

    def open(self) -> None:
        shutil.rmtree(self.directory, ignore_errors=True)
        self.directory.mkdir(parents=True)
        self.record = {"slug": self.entry.slug, "level": self.entry.level, "type": self.entry.type, "heading": self.entry.heading,
                       "run": os.environ.get(RUN_ENV, ""), "job": os.environ.get(JOB_ENV, ""),
                       "attempt": os.environ.get(ATTEMPT_ENV, ""), "started": self.since, "state": STARTED,
                       "line": "started, and did not end", "cases": 0, "red": 0, "uncounted": 0, "claims": [],
                       "counts": self.entry.counts, "finds": self.search and self.entry.finds}
        self._write()

    def _write(self) -> None:
        (self.directory / RECORD).write_text(secrets.redact(json.dumps(self.record, indent=1)) + "\n",
                                             encoding="utf-8")

    def own_place(self) -> str:
        """Where the runner is told to write its JUnit XML. Nobody has to look for its files then."""
        self.record["finds"] = False
        self._write()
        return str(self.directory / JUNIT)

    def _beside(self) -> str:
        """The other test that ran while this one did (`parallel: true`) and whose files could be the ones found here, ""
        for none. A test that has its own place for them is none, and neither is one whose files are taken already. A
        linter, which writes none as a rule, stands back from every other test."""
        for _, other in _read(self.directory.parent):
            if other.get("run") != self.record["run"] or other.get("slug") == self.entry.slug or not (
                    other.get("finds") or not self.entry.finds):
                continue
            if other.get("state") == STARTED or (other.get("beside") and float(str(other.get("ended") or 0)) >= self.since):
                return str(other.get("heading"))
        return ""

    def _take(self, files: Sequence[Path]) -> None:
        modules: dict[str, str] = {}
        for path in files:
            if _says_nothing(path):
                continue
            name, n = path.name, 1
            while (self.directory / name).exists():  # two modules with a test class of one name
                n += 1
                name = f"{n}-{path.name}"
            shutil.copy2(path, self.directory / name)
            module = module_of(path.relative_to(self.root).as_posix()) if path.is_relative_to(self.root) else None
            if module is not None:
                modules[name] = module or ROOT_MODULE
        if len(set(modules.values())) > 1:  # with one module there is nothing to tell apart
            self.record["modules"] = modules

    def close(self, state: str, line: str, results: "Path | None" = None) -> None:
        """Collect the level's result files and write how it ended. `results` is a gate's shared directory."""
        claimed = _claims(self.directory.parent)
        declared = [path for directory in _named_dirs(self.cfg, self.root) if directory.is_dir()
                    for path in _files(directory)
                    if path.stat().st_mtime >= self.since and _stamp(path) not in claimed]
        mine: list[Path] = []
        searched, beside = False, ""
        if state != NOT_RUN:
            if beside := self._beside():
                declared = []
            if results is not None and results.is_dir() and self.before is not None:
                mine = [path for path in _files(results) if self.before.get(path.name) != path.stat().st_mtime_ns]
            own = self.directory / JUNIT
            if not mine and declared:  # the product says where they are; the kernel's JUnit would show each twice
                own.unlink(missing_ok=True)
                mine = declared
            elif not mine and not own.is_file():
                searched = self.search and bool(self.entry.heading) and self.entry.counts and not beside
                if searched:
                    mine = [path for path in _written_since(self.root, self.since, [
                        self.directory.parent.parent, outputs.root() / outputs.HOME, outputs.root() / "cache"])
                        if _stamp(path) not in claimed]
            if mine or own.is_file():
                beside = ""
        self._take(mine)
        names = {path.name for path in mine}  # every one of `mine` is in it, and a declared copy of one
        self.record["claims"] = [_stamp(path) for path in dict.fromkeys((*mine, *declared)) if path.name in names]
        for path in _files(self.directory):
            if path.name.endswith("-result.json") or path.suffix.lower() in (".xml", ".trx"):
                cases, red = _tally(path)
                for key, more in (("cases", cases or 0), ("red", red), ("uncounted", int(cases is None))):
                    self.record[key] = int(str(self.record[key])) + more
        self.record.update(state=state, line=line, searched=searched, beside=beside if self.entry.finds else "",
                           ended=time.time(), parent=self.cfg.parent_suite if self.cfg else "")
        self._write()


def _claims(handins: Path) -> frozenset[tuple[str, int]]:
    """The files hand-ins already took, as (path, mtime): a file is one level's result and no other's."""
    return _claimed(record for _, record in _read(handins))


def _claimed(records: Iterable[Mapping[str, object]]) -> frozenset[tuple[str, int]]:
    """What `records` claim, as `_stamp` spells it; JSON gives a pair back as a list."""
    return frozenset((str(claim[0]), int(claim[1])) for record in records for claim in _list(record.get("claims"))
                     if isinstance(claim, (list, tuple)) and len(claim) == 2)


def _list(value: object) -> list[object]:
    return value if isinstance(value, list) else []


def _read(directory: Path) -> list[tuple[Path, dict[str, object]]]:
    """Every hand-in below `directory`, oldest first. An unreadable record is a level with no word on how it ended."""
    out: list[tuple[Path, dict[str, object]]] = []
    for path in directory.rglob(RECORD):
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            record = None
        if not isinstance(record, dict):
            log.warn(f"{path} cannot be read, so its level is in the report as one that did not end")
            record = {"slug": path.parent.name, "heading": path.parent.name, "state": STARTED,
                      "line": "its record cannot be read"}
        out.append((path.parent, record))
    return sorted(out, key=lambda pair: (float(str(pair[1].get("started") or 0)), str(pair[0])))


@contextlib.contextmanager
def _guarded(what: str) -> Iterator[None]:
    """The report is not the verdict: whatever goes wrong with it is said, and the command keeps its exit code."""
    try:
        yield
    except Exception as exc:  # noqa: BLE001 - reported, and never the reason a test command changes its verdict
        log.error(f"{what}: {type(exc).__name__}: {exc}. The verdict of the tests is not touched by this")


_open: list[HandIn] = []


def begin(entry: Entry, *, cfg: "Suites | None", results: "Path | None" = None,
          search: bool = True) -> "HandIn | None":
    """Open `entry`'s hand-in, or None after saying why not."""
    with _guarded(f"the results of {entry.heading} will be missing in the test report"):
        root = context.current().root
        handin = HandIn(entry, _reports(cfg) / HANDINS / entry.slug, root, cfg, float(int(time.time())), search)
        if results is not None:
            handin.before = ({path.name: path.stat().st_mtime_ns for path in _files(results)}
                             if results.is_dir() else {})
        handin.open()
        _open.append(handin)
        return handin
    return None


def end(handin: "HandIn | None", state: str, line: str, results: "Path | None" = None) -> None:
    if handin is None:
        return
    if handin in _open:
        _open.remove(handin)
    with _guarded(f"the results of {handin.entry.heading} are missing in the test report"):
        handin.close(state, line, results)


def junit_file() -> "str | None":
    """Where the level now running writes its JUnit XML, or None when nothing collects it. Asked by who will write there."""
    return _open[-1].own_place() if _open else None


# --- the report --------------------------------------------------------------------------------------------------


class Unit(NamedTuple):
    """One job of a workflow (one cell of a matrix job) as its last job expects it: the name its records carry, the
    job's key in `needs`, the output holding the attempt it ran in, and the hand-ins it was to leave."""

    name: str
    needs: str
    output: str
    levels: tuple[str, ...]


def _junit_name(element: ElementTree.Element) -> str:
    owner, name = element.get("classname", ""), element.get("name", "")
    return name if not owner or name.startswith(owner) else f"{owner}.{name}"


def _tests_in(path: Path) -> set[tuple[str, str]]:
    """What the report tells one test of a result file from another by; nothing for a file it cannot read."""
    with contextlib.suppress(OSError, ValueError, AttributeError, ElementTree.ParseError):
        if path.name.endswith("-result.json"):
            ident = json.loads(path.read_text(encoding="utf-8")).get("historyId")
            return {("", str(ident))} if ident else set()
        if path.suffix.lower() in (".xml", ".trx"):
            elements = list(ElementTree.parse(path).getroot().iter())
            return ({(each.get("classname", ""), _junit_name(each)) for each in elements if allure._tag(each) == "testcase"}
                    | {("", each.get("testName", "")) for each in elements if allure._tag(each) == "UnitTestResult"})
    return set()


def _in_several(directory: Path, modules: Mapping[str, str]) -> frozenset[tuple[str, str]]:
    """The tests of a hand-in that more than one of its `modules` (file name -> module) has (si#1373)."""
    first: dict[tuple[str, str], str] = {}
    return frozenset(test for name, module in modules.items() for test in _tests_in(directory / name)
                     if first.setdefault(test, module) != module)


def _numbered(heading: str, owner: str, said: str, seen: set[tuple[str, str, str]]) -> tuple[str, str, str]:
    """The key of a test an earlier file may have too, its name numbered until it is new: allure would hide one of them."""
    key, n = (heading, owner, said), 1
    while key in seen:
        n += 1
        key = (heading, owner, f"{said} [{n}]")
    return key


def _grouped(path: Path, dst: Path, heading: str, parent: str, seen: set[tuple[str, str, str]],
             module: str = "", several: frozenset[tuple[str, str]] = frozenset(), retries: bool = False) -> None:
    """Copy one result file into the report, under `heading` where its format can say so. A test in `several` gets the
    file's `module` behind its name, and one an earlier file has too a number. `retries`: a history id that raw Allure
    results repeat is one test run again, which allure shows as such."""
    target = dst / f"{uuid.uuid4().hex[:8]}-{path.name}"
    if path.name.endswith("-result.json"):
        try:
            result = json.loads(path.read_text(encoding="utf-8"))
            labels = [label for label in result.get("labels") or [] if isinstance(label, dict)]
        except (ValueError, AttributeError):
            shutil.copy2(path, target)
            return
        above = [str(label.get("value")) for name in ("parentSuite", "suite") for label in labels
                 if label.get("name") == name]
        if heading:
            labels = [label for label in labels if label.get("name") not in ("parentSuite", "suite")]
            labels += [{"name": "parentSuite", "value": heading}]
            labels += [{"name": "suite", "value": " / ".join(above)}] if above else []
            # One history id is one test to allure, which shows its last result and hides the others as retries: a
            # test that is red in one matrix cell and green in the next would be green.
            if ("", str(result.get("historyId"))) in several:
                result = {**result, "name": f"{result.get('name')} [{module}]",
                          "historyId": f"{module}:{result['historyId']}"}
            if result.get("historyId") and not retries:
                key = _numbered(heading, "history id", str(result["historyId"]), seen)
                if key[2] != result["historyId"]:
                    number = key[2].removeprefix(str(result["historyId"]))
                    result = {**result, "name": f"{result.get('name')}{number}", "historyId": key[2]}
                seen.add(key)
            if result.get("historyId"):
                result["historyId"] = hashlib.md5(f"{heading}:{result['historyId']}".encode()).hexdigest()
        elif not any(label.get("name") == "parentSuite" for label in labels) and parent:
            labels.append({"name": "parentSuite", "value": parent})
        target.write_text(json.dumps({**result, "labels": labels}), encoding="utf-8")
        return
    if heading and path.suffix.lower() in (".xml", ".trx"):
        with contextlib.suppress(ElementTree.ParseError):
            tree = ElementTree.parse(path)
            if tree.getroot().tag.startswith("{"):  # a TRX: allure reads no result from one written with a prefix
                ElementTree.register_namespace("", tree.getroot().tag[1:].split("}")[0])
            if allure._tag(tree.getroot()) == "TestRun":  # its result already names the class before the test
                ran: set[tuple[str, str, str]] = set()
                for element in tree.getroot().iter():
                    if allure._tag(element) == "TestMethod":
                        element.set("className", heading)
                    elif allure._tag(element) == "UnitTestResult":
                        said = element.get("testName", "")
                        key = _numbered(heading, "trx", f"{said} [{module}]" if ("", said) in several else said, seen)
                        ran.add(key)
                        element.set("testName", key[2])
                seen |= ran
                tree.write(target, encoding="utf-8", xml_declaration=True)
                return
            if allure.COUNTABLE.get(allure._tag(tree.getroot())) == "testcase":
                here: set[tuple[str, str, str]] = set()
                for element in tree.getroot().iter():
                    if allure._tag(element) == "testsuite":
                        element.set("name", heading)
                    elif allure._tag(element) == "testcase":
                        owner, said = element.get("classname", ""), _junit_name(element)
                        if (owner, said) in several:
                            said = f"{said} [{module}]"
                        key = _numbered(heading, owner, said, seen)
                        here.add(key)
                        element.set("name", key[2])
                seen |= here
                tree.write(target, encoding="utf-8", xml_declaration=True)
                return
    # Everything else as it is. An attachment keeps its name, by which its result refers to it.
    shutil.copy2(path, dst / path.name if path.suffix.lower() not in (".xml", ".trx") else target)


def _statement(dst: Path, heading: str, status: str, said: str, hint: str = "") -> None:
    """simplon's own entry in the report, for what no test result can say."""
    now = int(time.time() * 1000)
    ident = uuid.uuid4().hex
    (dst / f"{ident}-result.json").write_text(secrets.redact(json.dumps({
        "uuid": ident, "historyId": ident, "name": f"simplon: {said}", "status": status, "stage": "finished",
        "start": now, "stop": now, "statusDetails": {"message": f"{said}. {hint}(an entry of simplon's, not a test)"},
        "labels": [{"name": "parentSuite", "value": heading}]})), encoding="utf-8")


def _place(directory: Path, record: Mapping[str, object], dst: Path, heading: str,
           seen: set[tuple[str, str, str]], dated: bool) -> Line:
    """One hand-in into the report: its files under `heading`, and simplon's entry where they do not carry the
    verdict on their own."""
    state, line = str(record.get("state")), str(record.get("line"))
    if dated:
        when = time.strftime("%Y-%m-%d %H:%M", time.localtime(float(str(record.get("started") or 0))))
        line = f"{line}, at {when}"
    uncounted = bool(record.get("uncounted"))
    ended, began = record.get("ended"), record.get("started")
    base = Line(heading, state, line, slug=str(record.get("slug")), group=heading, red=int(str(record.get("red") or 0)),
                cases=int(str(record["cases"])) if record.get("cases") and not uncounted else None,
                seconds=float(str(ended)) - float(str(began)) if ended and began else None, whole=not uncounted)
    if state == NOT_RUN:
        _statement(dst, f"{heading}: NOT RUN", "skipped", line)
        return base
    said = record.get("modules")
    modules = {str(name): str(module) for name, module in said.items()} if isinstance(said, dict) else {}
    several = _in_several(directory, modules)
    for path in _files(directory):
        if path.name != RECORD:
            module = modules.get(path.name, "")
            # A green level had its red result run again: its runner says so. In a red one the hidden result may be the red.
            _grouped(path, dst, heading, str(record.get("parent") or ""), seen, module, several if module else frozenset(),
                     retries=state == PASSED)
    if not heading:  # `merge:` files of a command that is no level: they come under their own names
        return base
    if not record.get("counts", True) and state in (PASSED, FAILED) and not (record.get("cases") or record.get("uncounted")):
        _statement(dst, heading, "passed" if state == PASSED else "broken", f"{line}; one check, with no tests to count")
        return base
    if not (record.get("cases") or record.get("uncounted")):
        why = line if state == STARTED else f"{line}, and left no results"
        if record.get("beside"):
            why = f"{line}; {record['beside']} ran beside it, so no file written meanwhile is known to be its own"
        hint = ((f"{BESIDE_HINT}. " if record.get("beside") else f"{NO_FILE_HINT}. " if record.get("searched") else "")
                if state == PASSED else "")
        _statement(dst, f"{heading}: NO RESULTS", "unknown" if state == PASSED else "broken", why, hint)
        if hint:
            log.info(f"{heading}: {hint.strip()}")
        return base._replace(state=FAILED if state == FAILED else STARTED, said=why, group=f"{heading}: NO RESULTS")
    if state != PASSED and not record.get("red"):
        # Every test that reported is green and the level is not: killed half way, or red for another reason.
        _statement(dst, heading, "broken", line)
    if state == PASSED and record.get("red"):
        return base._replace(state=FAILED, said=f"ended green with {record.get('red')} red of {record.get('cases')} tests: one that "
                                                f"was run again, or one its runner does not count")
    return base._replace(said=f"{line} ({record.get('cases')} tests, {record.get('red')} red)")


def assemble(dst: Path, *, handins: Sequence[tuple[Path, Mapping[str, object]]], expected: Sequence[Entry],
             run: str = "", since: "float | None" = None) -> list[Line]:
    """The report's input from local hand-ins: those of `run`, without one those started since `since`, and without
    either all of them, each with its time. In a derived workflow the job's own list (`HERE_ENV`) tells a test that was
    stopped before it began from one the workflow does not run."""
    shutil.rmtree(dst, ignore_errors=True)
    dst.mkdir(parents=True)
    seen: set[tuple[str, str, str]] = set()
    taken = [(path, record) for path, record in handins if _belongs(record, run, since)]
    placed = [_place(path, record, dst, str(record.get("heading") or ""), seen, dated=not run and since is None)
              for path, record in taken]
    lines = [line for line in placed if line.heading]
    there = {record.get("slug") for _, record in taken}
    said_here = os.environ.get(HERE_ENV)
    here = json.loads(said_here) if said_here else None
    for entry in expected:
        if entry.slug in there:
            continue
        if here is not None and entry.slug in here:
            said = "its step did not start: one before it failed, or the job was stopped"
            _statement(dst, f"{entry.heading}: NO RESULTS", "broken", said)
            lines.append(Line(entry.heading, STARTED, said, entry.slug, group=f"{entry.heading}: NO RESULTS"))
            continue
        said = (_elsewhere() if here is not None else "not run in this run" if run or since is not None else
                "there are no results of it")
        _statement(dst, f"{entry.heading}: NOT RUN", "skipped", said)
        lines.append(Line(entry.heading, NOT_RUN, said, entry.slug))
    return lines


def _elsewhere() -> str:
    return NOT_BEFORE_THE_RELEASE if os.environ.get(RELEASE_ENV) else NOT_IN_THIS_WORKFLOW


def for_the_release() -> Path:
    """The report a GitHub Release carries (si#1476). A place of its own, which only a derived release writes, so that no
    report of another run is ever taken for it."""
    return outputs.root() / "release-report" / "allure.html"


def _belongs(record: Mapping[str, object], run: str, since: "float | None") -> bool:
    if run:
        return record.get("run") == run
    return since is None or float(str(record.get("started") or 0)) >= since


def _ended(unit: Unit, needs: Mapping[str, object]) -> tuple[str, str, str]:
    """How the job of `unit` ended, the attempt it says it ran in, and the attempt whose results count."""
    if os.environ.get(RELEASE_ENV) and unit.name == os.environ.get(JOB_ENV):
        mine = os.environ.get(ATTEMPT_ENV, "")      # the job that asks: no `needs` says anything about it
        return "still running", mine, mine
    need = needs.get(unit.needs)
    body = need if isinstance(need, Mapping) else {}
    given = body.get("outputs")
    said = str((given if isinstance(given, Mapping) else {}).get(unit.output) or "")
    # In a run's first attempt there is only one to ask for, whatever a job managed to say about itself.
    this = os.environ.get(ATTEMPT_ENV, "")
    return str(body.get("result") or "unknown"), said, said or (this if this.endswith(".1") else "")


def assemble_jobs(dst: Path, *, handins: Sequence[tuple[Path, Mapping[str, object]]], expected: Sequence[Entry],
                  units: Sequence[Unit], needs: Mapping[str, object]) -> list[Line]:
    """The report's input from the hand-ins of a workflow's jobs. Each job counts with the attempt it last ran in
    (`needs`), so the results of an attempt a re-run replaced are not taken, and are named."""
    shutil.rmtree(dst, ignore_errors=True)
    dst.mkdir(parents=True)
    seen: set[tuple[str, str, str]] = set()
    headings = {entry.slug: entry.heading for entry in expected}
    often = [slug for unit in units for slug in unit.levels]
    lines: list[Line] = []
    for unit in units:
        result, attempt_said, attempt = _ended(unit, needs)
        of_job = [(path, record) for path, record in handins if record.get("job") == unit.name]
        mine = {str(record.get("slug")): (path, record) for path, record in of_job
                if attempt and record.get("attempt") == attempt}
        for slug in (*unit.levels, *(slug for slug in mine if slug not in unit.levels)):
            heading = headings.get(slug) or str(mine[slug][1].get("heading") or "" if slug in mine else slug)
            if heading and often.count(slug) > 1:
                heading = f"{heading} ({unit.name})"
            if slug in mine:
                path, record = mine[slug]
                line = _place(path, record, dst, heading, seen, dated=False)
                lines += [line] if heading else []
            elif result == "skipped":
                said = f"its job {unit.name} was skipped"
                _statement(dst, f"{heading}: NOT RUN", "skipped", said)
                lines.append(Line(heading, NOT_RUN, said, slug))
            elif result == "cancelled" and (mine or not attempt_said):
                # A test writes its record before it starts, and a job that was never started says no attempt.
                said = f"its job {unit.name} was cancelled before {'this test' if mine else 'it'} started"
                _statement(dst, f"{heading}: NOT RUN", "skipped", said)
                lines.append(Line(heading, NOT_RUN, said, slug))
            else:
                old = sorted({str(record.get("attempt")).rsplit(".", 1)[-1] for _, record in of_job if record.get("slug") == slug})
                said = (f"no results arrived from job {unit.name}, which ended with '{result}'"
                        + (f"; those of attempt {', '.join(old)} are not this one's and were left out" if old else "")
                        if not mine else
                        f"job {unit.name} ended with '{result}' without starting it")
                _statement(dst, f"{heading}: NO RESULTS", "broken", said)
                lines.append(Line(heading, STARTED, said, slug, group=f"{heading}: NO RESULTS"))
    for entry in expected:
        if entry.slug not in often:
            _statement(dst, f"{entry.heading}: NOT RUN", "skipped", _elsewhere())
            lines.append(Line(entry.heading, NOT_RUN, _elsewhere(), entry.slug))
    return lines


def _unpacked(jobs: Path) -> None:
    """Take every job's archive apart where it was downloaded. One that cannot be read is said, and its job is then one
    whose results did not arrive."""
    for archive in sorted(jobs.rglob(HANDINS_ARCHIVE)):
        try:
            with tarfile.open(archive) as tar:
                tar.extractall(archive.parent, filter="data")
        except (OSError, tarfile.TarError, EOFError, zlib.error) as broken:
            log.error(f"the test results in {archive} cannot be read: {type(broken).__name__}: {broken}")
            shutil.rmtree(archive.parent / HANDINS, ignore_errors=True)


def _not_arrived(handins: Sequence[tuple[Path, Mapping[str, object]]], units: Sequence[Unit],
                 needs: Mapping[str, object]) -> list[str]:
    """The jobs that ran and left nothing of the attempt that counts, each with how it ended."""
    arrived = {(record.get("job"), record.get("attempt")) for _, record in handins}
    out: list[str] = []
    for unit in units:
        result, _, attempt = _ended(unit, needs)
        if unit.levels and result not in ("skipped", "cancelled") and (not attempt or (unit.name, attempt) not in arrived):
            out.append(f"{unit.name} (ended with '{result}')")
    return out


def warn_on_the_page(title: str, said: str) -> None:
    """A warning on the page of the workflow run, and nothing outside one. `title` holds no `:` and no `,`."""
    if os.environ.get("GITHUB_ACTIONS") == "true":
        said = secrets.redact(said).replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
        print(f"::warning title={title}::{said}", flush=True)


def _warn_on_the_page(jobs: Sequence[str]) -> None:
    """si#1479: on the run's page, and not in this job's log alone, that the report lacks whole jobs."""
    if jobs:
        warn_on_the_page("The test report is not complete",
                         f"No test results arrived from {', '.join(jobs)}. The report has none of their tests; the log of "
                         "that job says why, at the step that hands them on. The verdict of the tests is not affected.")


def _say(lines: Sequence[Line], dst: Path, expected: Sequence[Entry]) -> None:
    """The same sentences in the report's Environment, on the terminal and on the workflow run's page."""
    held = {level for entry in expected for level in entry.level}
    said = {line.heading: ("NOT RUN - " if line.state == NOT_RUN else "") + line.said for line in lines}
    none = {level: testoverview.NO_TEST for level in testlevels.LEVELS if level not in held}
    idle = [line for line in lines if line.state == NOT_RUN]
    for line in lines:
        if line.state != NOT_RUN or len(idle) < 3:
            (log.ok if line.state == PASSED else log.warn)(f"report: {line.heading}: {said[line.heading]}")
    if len(idle) > 2:   # one test alone, in a product with many
        log.warn(f"report: {len(idle)} tests did NOT RUN: {', '.join(line.heading for line in idle)}")
    if none:
        log.info(f"report: {', '.join(none)}: {testoverview.NO_TEST}")
    # A test may be called like a level, so each has a key of its own. A properties file ends a key at the first blank, so
    # `unit (ci)` and `unit (nightly)` would be one line.
    allure.write_environment(str(dst), {
        **{f"level.{level}": text for level, text in none.items()},
        **{"test." + re.sub(r"[\s=:]+", "-", name): text for name, text in said.items()}})
    page = os.environ.get("GITHUB_STEP_SUMMARY")
    if page and not os.environ.get(RELEASE_ENV):    # the run's own report, which comes later, writes it
        with _guarded("the run's summary page has no list of the test levels"), open(page, "a", encoding="utf-8") as stream:
            stream.write(secrets.redact(testoverview.markdown(lines, expected)))


def _every(cfg: "Suites | None" = None) -> tuple[Entry, ...]:
    ctx = context.current()
    return entries(ctx.manifest(), cfg or suites_of(ctx.manifest_data(), str(ctx.manifest_path)))


def _expected(every: Sequence[Entry]) -> tuple[Entry, ...]:
    """The tests a report answers for. One of the `build` group beside a test of its level elsewhere is a second way to
    the same tests, so it is not missed when the other one ran."""
    second = [entry for entry in every if entry.words and entry.slug.startswith("build-")
              and any(other.level == entry.level and not other.slug.startswith("build-") for other in every)]
    return tuple(entry for entry in every if entry not in second)


def render(cfg: "Suites | None", *, run: str = "", since: "float | None" = None) -> allure.Render:
    """The one report of a run: every hand-in of `run` (all of them without one), what lies in the shared results
    directory that no hand-in holds (`merge:`, a product's own runner), and what did not run."""
    root = context.current().root
    reports = _reports(cfg)
    dst = reports / ASSEMBLED
    every = _every(cfg)
    expected = _expected(every)
    handins = _read(reports / HANDINS)
    lines = assemble(dst, handins=handins, expected=expected, run=run, since=since)
    shared = reports / "allure-results"
    # After a merge a file lies in the shared directory AND in the hand-in that took it from the same source.
    claimed = _claimed(record for _, record in handins if _belongs(record, run, since))
    names = {Path(path).name for path, _ in claimed}
    unclaimed = {path.name for directory in _named_dirs(cfg, root) if directory.is_dir() for path in _files(directory)
                 if _stamp(path) not in claimed and (since is None or path.stat().st_mtime >= since)}
    if shared.is_dir():
        for path in _files(shared):
            if (since is None or path.stat().st_mtime >= since) and (path.name not in names or path.name in unclaimed):
                shutil.copy2(path, dst / path.name)
        environment = shared / allure.ENVIRONMENT
        if environment.is_file() and (since is None or environment.stat().st_mtime >= since):
            allure.write_environment(str(dst), allure.read_environment(str(environment)))
    return _rendered(reports, dst, lines, every, run,
                     [str(record.get("slug")) for _, record in handins if record.get("run") == run])


def _rendered(reports: Path, dst: Path, lines: Sequence[Line], every: Sequence[Entry], run: str,
              slugs: Sequence[str]) -> allure.Render:
    advisory = {entry.slug for entry in every if entry.advisory}
    lines = [line._replace(advisory=line.slug in advisory) for line in lines]
    _say(lines, dst, every)
    got = allure.render_report(str(reports), str(dst))
    if os.environ.get(RELEASE_ENV):
        kept = for_the_release()
        kept.unlink(missing_ok=True)
        if got.report:
            kept.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(got.report, kept)
            shutil.rmtree(dst, ignore_errors=True)
            log.ok(f"the report for the GitHub Release: {kept}")
        return got
    with _guarded("the report has no page with the levels of test"):
        _overview(reports, got, lines, every)
    if got.ok:
        shutil.rmtree(dst, ignore_errors=True)
        (reports / HANDINS).mkdir(parents=True, exist_ok=True)
        (reports / HANDINS / RENDERED).write_text(json.dumps({"run": run, "levels": sorted(slugs)}), encoding="utf-8")
    return got


def _overview(reports: Path, got: allure.Render, lines: Sequence[Line], expected: Sequence[Entry]) -> None:
    """The page in front (`testoverview`), written whether or not there is an Allure file to link to."""
    file = Path(got.report) if got.report else None
    page = reports / (f"{OVERVIEW}{file.name.removeprefix('allure')}" if file else allure.report_filename(prefix=OVERVIEW))
    groups = testoverview.groups_of(file.read_text(encoding="utf-8", errors="replace")) if file else {}
    page.write_text(secrets.redact(testoverview.html(
        lines, expected, title=f"Tests of {context.current().name}", allure=file.name if file else "", groups=groups)),
        encoding="utf-8")
    log.ok(f"tests by level: {page}")


def of_jobs() -> bool:
    """Whether this `test:report` is the last job of a derived workflow, over the other jobs' hand-ins."""
    return bool(os.environ.get(PLAN_ENV))


def render_jobs() -> allure.Render:
    """The report of a workflow run, in its last job."""
    reports = _reports()
    units = [Unit(str(body["name"]), str(body["needs"]), str(body["output"]), tuple(body["levels"]))
             for body in json.loads(os.environ[PLAN_ENV])]
    needs = json.loads(os.environ.get(NEEDS_ENV) or "{}")
    dst = reports / ASSEMBLED
    every = _every()
    expected = _expected(every)
    _unpacked(reports / JOBS)
    handins = _read(reports / JOBS)
    if os.environ.get(RELEASE_ENV):
        handins += _read(reports / HANDINS)     # this job's own, which it has not handed on yet
    _warn_on_the_page(_not_arrived(handins, units, needs))
    lines = assemble_jobs(dst, handins=handins, expected=expected, units=units, needs=needs)
    return _rendered(reports, dst, lines, every, "", ())


# --- a run -------------------------------------------------------------------------------------------------------


def run_of() -> tuple[str, "float | None"]:
    """The run whose results a `test:report` reports: the plan it is a step of, or ("", None) typed on its own."""
    run = os.environ.get(RUN_ENV, "")
    if not run or _outermost:
        return "", None
    return run, float(run.split("-", 1)[0])


#: Whether this process is the start of the run rather than a step of it.
_outermost = False


def _command_of(argv: Sequence[str], mf: "Manifest") -> str:
    """The command words `argv` starts with (`test unit`), also from a flat alias (`unit`); "" for none."""
    said = {f"{group.replace('.', ' ')} {name}" for group, members in mf.tasks.items() for name in members}
    for n in range(len(argv), 1, -1):
        if " ".join(argv[:n]) in said:
            return " ".join(argv[:n])
    return (mf.path_by_name(argv[0]) or "").replace(".", " ") if argv else ""


def _spec(mf: "Manifest", words: str) -> object:
    *group, name = words.split(" ")
    return mf.tasks.get(".".join(group), {}).get(name)


@contextlib.contextmanager
def of_run(argv: Sequence[str]) -> Iterator[None]:
    """Around ONE start of the launcher: a level's command hands its results in, and the outermost start makes the
    report of everything the run executed. Every command passes here; one that runs no test pays a manifest lookup."""
    global _outermost
    if {"--help", "-h"} & set(argv):
        yield
        return
    was, inherited = _outermost, os.environ.get(RUN_ENV)
    _outermost = not inherited
    if _outermost:
        os.environ[RUN_ENV] = f"{int(time.time())}-{uuid.uuid4().hex[:8]}"
    run = os.environ[RUN_ENV]
    handin: HandIn | None = None
    state, line, interrupted = FAILED, "failed", False
    try:
        with _guarded("this run's test results are not collected"):
            handin = _begun(argv)
        try:
            yield
            state, line = PASSED, "passed"
        except SystemExit as ended:
            rc = ended.code if isinstance(ended.code, int) else int(ended.code is not None)
            state, line = (PASSED, "passed") if rc == 0 else (FAILED, f"failed (rc {rc})")
            raise
        except BaseException as raised:
            line, interrupted = f"ended by {type(raised).__name__}", isinstance(raised, KeyboardInterrupt)
            raise
        finally:
            if handin is not None:
                end(handin, state, line)
                if not handin.entry.heading and not handin.record.get("claims"):
                    shutil.rmtree(handin.directory, ignore_errors=True)  # it left nothing in a `merge:` directory
            if _outermost and not interrupted:
                with _guarded("this run has no test report"):
                    _finish(run)
    finally:
        _outermost = was
        if inherited is None:
            os.environ.pop(RUN_ENV, None)


def _beyond(typed: Sequence[str], spec: Task, words: str) -> list[str]:
    """What was typed for the tool behind the task. Its own options narrow nothing, and in CI the line is the one the manifest
    writes (`ci: params:`)."""
    if not typed or (spec.ci.params and hostinstall.ci_variable(os.environ)):
        return []
    hidden = {*(spec.with_ or {}), *testlevels.left_out(spec)}
    params = [param for param in signatures.bindable(work.body_of(spec, where=words)) if param.name not in hidden]
    return signatures.typed_beyond(typed, params, spec.params or {})


def _begun(argv: Sequence[str]) -> "HandIn | None":
    """The hand-in of the command `argv` types, or None when it is none this wrapper collects for."""
    from simplon.tasks import testrun
    ctx = context.current()
    mf = ctx.manifest()
    words = _command_of(argv, mf)
    spec = _spec(mf, words) if words else None
    if not isinstance(spec, Task) or testlevels.suite_of(spec, words.rpartition(" ")[2]) \
            or spec.command in ("test:accept", "test:report"):
        return None  # a gate hands in by itself (`testrun.assess_gate`)
    cfg = suites_of(ctx.manifest_data(), str(ctx.manifest_path))
    entry = next((entry for entry in entries(mf, cfg) if words in entry.words), None)
    if entry is None:
        if cfg is None or not cfg.merge or words.split(" ", 1)[0] not in ("build", "test"):
            return None
        entry = Entry("merge-" + re.sub(r"[^A-Za-z0-9._-]", "-", words), "", words=(words,))
    elif spec.passthrough_args and argv[0] == words.split(" ")[0] and _beyond(argv[len(words.split(" ")):], spec, words):
        log.info(f"`{words}` got arguments of its own, so it may run a part of its tests: it is not in the report")
        return None
    return begin(entry, cfg=cfg)


def _finish(run: str) -> None:
    """The report at the end of a run, unless a step of it made one over the same levels, or nothing ran."""
    reports = _reports()
    records = [record for _, record in _read(reports / HANDINS) if record.get("run") == run and record.get("heading")]
    mine = {str(record.get("slug")) for record in records}
    if not any(record.get("counts", True) and (record.get("cases") or record.get("uncounted")
                                               or record.get("type") != ["maintainability"]) for record in records):
        return  # a type checker or a linter by itself has said everything on the terminal
    done = reports / HANDINS / RENDERED
    if done.is_file():
        made = json.loads(done.read_text(encoding="utf-8"))
        if made.get("run") == run and mine <= set(made.get("levels") or ()):
            return
    if hostinstall.ci_variable(os.environ):
        log.info("in CI the test report is made by the `test:report` command, not at the end of every step")
        return
    ctx = context.current()
    cfg = suites_of(ctx.manifest_data(), str(ctx.manifest_path))
    render(cfg, run=run, since=float(run.split("-", 1)[0]))
