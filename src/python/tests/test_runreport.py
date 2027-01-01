"""One report per run over every test level (si#1368): what a level hands in, what the report's input is made of, and
what stands there for a level that did not run, left nothing, or whose job's results did not arrive.

The renderer is stubbed; that the pinned allure groups these files the way the module says was measured and is in its
head. `test_runreport_e2e.py` renders one for real.
"""
from __future__ import annotations

import json
import os
import subprocess
import textwrap

import pytest

from types import SimpleNamespace

from simplon.manifest import context
from simplon.manifest.context import ProductContext
from simplon.tasks import allure, runreport, testrun, unittests

UNIT, SYSTEM = (runreport.Entry(name, name, (name,), ("functional",), (f"test {name}",)) for name in ("unit", "system"))
GREEN = '<testsuite name="x" tests="1"><testcase classname="demo.CalcTest" name="adds"/></testsuite>'
RED = '<testsuite name="x"><testcase classname="demo.CalcTest" name="adds"><failure/></testcase></testsuite>'

MANIFEST = textwrap.dedent("""\
    product: demo
    words: 2
    layout: { template: 1 }
    suites:
      runs:
        - { name: system, level: system, type: functional, suite: tests/system, results: clear, junit: system.xml }
    ci:
      build:
        tasks:
          unit: { command: "toolchain:run", level: unit, type: functional, with: { image: "x:1", argv: [gradle, test] } }
          app: { command: "toolchain:run", with: { image: "x:1", argv: [gradle, build] } }
      test:
        tasks:
          unit: { command: "toolchain:run", level: unit, type: functional, with: { image: "x:1", argv: [gradle, test] } }
          system: { command: "test:suite", type: functional, with: { name: system } }
          report: { command: "test:report" }
    """)


@pytest.fixture
def product(monkeypatch, tmp_path):
    """A product on disk, a run of its own, and the renderer replaced by a copy of what it was given."""
    (tmp_path / "demo.yaml").write_text(MANIFEST, encoding="utf-8")
    monkeypatch.setattr(context, "_current", ProductContext("demo", tmp_path, tmp_path / "demo.yaml"))
    for name in (runreport.RUN_ENV, runreport.PLAN_ENV, runreport.NEEDS_ENV, runreport.JOB_ENV,
                 runreport.ATTEMPT_ENV, "CI", "GITHUB_ACTIONS", "GITHUB_STEP_SUMMARY"):
        monkeypatch.delenv(name, raising=False)
    rendered: list[dict[str, str]] = []

    def render(reports, results, prefix="allure"):
        rendered.append({p.name: p.read_text(encoding="utf-8") for p in runreport.Path(results).iterdir()})
        archive = runreport.Path(reports) / f"allure-{len(rendered)}.html"
        archive.write_text("", encoding="utf-8")
        return allure.Render(report=str(archive), tool="allure")

    monkeypatch.setattr(allure, "render_report", render)
    return tmp_path, rendered


def _typed(argv, body=lambda: None, rc=0):
    """One start of the launcher around `body`."""
    with pytest.raises(SystemExit):
        with runreport.of_run(argv):
            body()
            raise SystemExit(rc)


def _tree(files):
    """{top-level name in the Suites tree: [(test, status)]}, read from the files the way allure's plugins do."""
    tree: dict[str, list[tuple[str, str]]] = {}
    for name, text in files.items():
        if name.endswith("-result.json"):
            body = json.loads(text)
            labels = {label["name"]: label["value"] for label in body["labels"]}
            tree.setdefault(labels.get("parentSuite", labels.get("suite", "")), []).append(
                (body["name"], body["status"]))
        elif name.endswith(".xml"):
            root = allure.ElementTree.fromstring(text)
            for case in root.iter("testcase"):
                tree.setdefault(root.get("name"), []).append((case.get("name"), "failed" if len(case) else "passed"))
    return tree


def _write(path, text=GREEN):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _handin(directory, entry=UNIT, *, state="passed", text=GREEN, **record):
    directory.mkdir(parents=True)
    if text:
        (directory / "junit.xml").write_text(text, encoding="utf-8")
    body = {"slug": entry.slug, "heading": entry.heading, "state": state, "line": state, "cases": int(bool(text)),
            "red": int(text == RED), "started": 1.0, **record}
    (directory / runreport.RECORD).write_text(json.dumps(body), encoding="utf-8")


# --- one level's command ---------------------------------------------------------------------------------


def test_a_gradle_run_is_in_the_report_without_a_merge_line(product):
    # arrange: two modules with one class name, and a result of last week beside them
    root, rendered = product
    _write(root / "old/build/test-results/test/TEST-demo.OldTest.xml")
    os.utime(root / "old/build/test-results/test/TEST-demo.OldTest.xml", (1, 1))

    # act
    _typed(["test", "unit"], lambda: [_write(root / f"{m}/build/test-results/test/TEST-demo.CalcTest.xml")
                                      for m in ("core", "app")])

    # assert: one report, both modules' tests under the level, last week's not, and the gate named as not run
    assert len(rendered) == 1
    tree = _tree(rendered[0])
    assert sorted(tree["unit"]) == [("demo.CalcTest.adds [app]", "passed"), ("demo.CalcTest.adds [core]", "passed")]
    assert tree["system: NOT RUN"][0][1] == "skipped"
    assert not any("OldTest" in name for name in rendered[0])


def test_a_runner_that_wrote_nothing_is_said_and_not_shown_green(product):
    _, rendered = product
    _typed(["test", "unit"])
    ((said, status),) = _tree(rendered[0])["unit: NO RESULTS"]
    assert status == "unknown" and "left no results" in said


def test_a_red_command_without_a_red_test_puts_a_broken_entry_beside_the_green_tests(product):
    root, rendered = product
    _typed(["test", "unit"], lambda: _write(root / "build/test-results/test/TEST-a.xml"), rc=1)
    assert [status for _, status in _tree(rendered[0])["unit"]].count("broken") == 1


def test_a_red_test_is_red_in_the_report_and_the_exit_code_is_the_commands(product):
    root, rendered = product
    with pytest.raises(SystemExit) as ended:
        with runreport.of_run(["test", "unit"]):
            _write(root / "build/test-results/test/TEST-a.xml", RED)
            raise SystemExit(3)
    assert ended.value.code == 3
    assert _tree(rendered[0])["unit"] == [("demo.CalcTest.adds", "failed")]


def test_a_command_that_runs_no_level_makes_no_report(product):
    root, rendered = product
    _typed(["build", "app"], lambda: _write(root / "build/test-results/test/TEST-a.xml"))
    assert rendered == [] and not (root / "build/reports").exists()


def test_a_fault_of_the_report_never_changes_the_verdict(product, monkeypatch, capsys):
    monkeypatch.setattr(runreport, "render", lambda *a, **k: 1 / 0)
    with pytest.raises(SystemExit) as ended:
        with runreport.of_run(["test", "unit"]):
            raise SystemExit(0)
    assert ended.value.code == 0
    captured = capsys.readouterr()
    assert "this run has no test report" in captured.out + captured.err


def test_the_results_of_an_earlier_run_do_not_get_in(product):
    root, rendered = product
    _handin(root / "build/reports/levels/system", SYSTEM, run="1-earlier")
    _typed(["test", "unit"], lambda: _write(root / "build/test-results/test/TEST-a.xml"))
    tree = _tree(rendered[0])
    assert "system" not in tree and "system: NOT RUN" in tree


def test_in_ci_a_step_hands_in_and_renders_nothing(product, monkeypatch):
    root, rendered = product
    monkeypatch.setenv("CI", "true")
    _typed(["test", "unit"], lambda: _write(root / "build/test-results/test/TEST-a.xml"))
    assert rendered == []
    assert json.loads((root / "build/reports/levels/test-unit/level.json").read_text())["state"] == "passed"


def test_a_level_that_was_killed_is_not_green(product):
    root, rendered = product
    _handin(root / "build/reports/levels/test-unit", UNIT, state="started", text="", slug="test-unit")
    assert testrun.report_cmd() == 0
    assert _tree(rendered[0])["unit: NO RESULTS"][0][1] == "broken"


def test_the_products_own_directory_wins_and_no_test_is_there_twice(product):
    root, rendered = product
    (root / "demo.yaml").write_text(MANIFEST.replace("  runs:", "  report: { merge: [mine] }\n  runs:"))
    context._current = ProductContext("demo", root, root / "demo.yaml")
    raw = json.dumps({"uuid": "1", "name": "adds", "status": "passed", "historyId": "h",
                      "labels": [{"name": "suite", "value": "old"}]})

    def body():
        _write(runreport.Path(runreport.junit_file()))
        _write(root / "mine/1-result.json", raw)
    _typed(["test", "unit"], body)
    assert _tree(rendered[0])["unit"] == [("adds", "passed")]


# --- si#450: every test leaves a result ----------------------------------------------------------------------------

MORE = MANIFEST.replace("      report: {", """      backend: { command: "toolchain:run", level: [component, integration], type: [functional, security], with: { image: "x:1", argv: [any] } }
      lint: { command: "toolchain:run", level: unit, type: maintainability, with: { image: "x:1", argv: [lint] } }
      typecheck-python: { command: "test:typecheck-python" }
      report: {""")
assert MORE != MANIFEST


@pytest.fixture
def more(product):
    (product[0] / "demo.yaml").write_text(MORE, encoding="utf-8")
    context._current = ProductContext("demo", product[0], product[0] / "demo.yaml")
    return product


def _record(root, slug):
    return json.loads((root / "build/reports/levels" / slug / runreport.RECORD).read_text(encoding="utf-8"))


def test_every_test_of_the_manifest_is_expected_under_its_levels_and_types(more):
    said = {entry.heading: (entry.level, entry.type, entry.counts) for entry in runreport._expected(runreport._every())}
    assert said == {"system": (("system",), ("functional",), True), "unit": (("unit",), ("functional",), True),
                    "backend": (("component", "integration"), ("functional", "security"), True),
                    "lint": (("unit",), ("maintainability",), True),
                    "typecheck-python": (("unit",), ("maintainability",), False)}


def test_a_test_of_two_levels_is_one_result_with_both(more):
    root, rendered = more
    _typed(["test", "backend"], lambda: _write(root / "build/test-results/test/TEST-a.xml"))
    record = _record(root, "test-backend")
    assert (record["level"], record["type"], record["cases"]) == (["component", "integration"], ["functional", "security"], 1)
    assert _tree(rendered[0])["backend"] == [("demo.CalcTest.adds", "passed")]


@pytest.mark.parametrize("rc, state, status", [(0, "passed", "passed"), (1, "failed", "broken")])
def test_a_check_that_starts_no_runner_is_a_result_by_itself(more, rc, state, status):
    root, rendered = more
    _typed(["test", "typecheck-python"], lambda: _write(root / "build/test-results/test/TEST-a.xml"), rc=rc)
    # assert: it took nobody's files, and nothing is rendered for it alone
    record = _record(root, "test-typecheck-python")
    assert (record["state"], record["cases"], record["searched"]) == (state, 0, False)
    assert rendered == []
    # act
    assert testrun.report_cmd() == 0
    ((said, shown),) = _tree(rendered[0])["typecheck-python"]
    assert shown == status and "one check, with no tests to count" in said


def test_a_check_that_was_stopped_is_not_shown_as_passed(more):
    root, rendered = more
    _handin(root / "build/reports/levels/test-typecheck-python", text="", slug="test-typecheck-python",
            heading="typecheck-python", state="started", counts=False)
    assert testrun.report_cmd() == 0
    assert _tree(rendered[0])["typecheck-python: NO RESULTS"][0][1] == "broken"


@pytest.mark.parametrize("beside", [True, False])
def test_a_linter_does_not_take_the_files_of_the_suite_that_runs_beside_it(more, beside):
    # arrange: `parallel: true`, and the suite has written its first file
    root, _ = more
    unit, lint = (next(e for e in runreport._expected(runreport._every()) if e.heading == name) for name in ("unit", "lint"))
    suite = runreport.begin(unit, cfg=None) if beside else None
    linter = runreport.begin(lint, cfg=None)
    _write(root / "build/test-results/test/TEST-a.xml")
    # act
    runreport.end(linter, runreport.PASSED, "passed")
    runreport.end(suite, runreport.PASSED, "passed")
    # assert: alone, what was written while it ran is its own
    assert _record(root, "test-lint")["cases"] == (0 if beside else 1)
    assert not beside or _record(root, "test-unit")["cases"] == 1


def _entry(name):
    return next(entry for entry in runreport._expected(runreport._every()) if entry.heading == name)


def _file(root, name, text=GREEN):
    _write(root / f"build/test-results/test/TEST-{name}.xml", text)


def test_two_tests_that_run_at_once_do_not_take_each_others_files(more):
    """Whichever ended first took both files, and a check without a file then read "passed (2 tests, 1 red)"."""
    # arrange
    root, rendered = more
    first, second = (runreport.begin(_entry(name), cfg=None) for name in ("unit", "backend"))
    _file(root, "a"), _file(root, "b", RED)
    # act
    runreport.end(second, runreport.PASSED, "passed")
    runreport.end(first, runreport.PASSED, "passed")
    # assert: neither knows which file is its own, and both say so
    assert [_record(root, slug)["cases"] for slug in ("test-unit", "test-backend")] == [0, 0]
    assert testrun.report_cmd() == 0
    tree = _tree(rendered[0])
    assert "backend ran beside it" in tree["unit: NO RESULTS"][0][0] and "unit ran beside it" in tree["backend: NO RESULTS"][0][0]


def test_the_test_after_two_that_ran_at_once_finds_its_own_files(more, monkeypatch):
    root, _ = more
    monkeypatch.setattr(runreport.time, "time", lambda: 1000.0)
    both = [runreport.begin(_entry(name), cfg=None) for name in ("unit", "backend")]
    for handin in both:
        runreport.end(handin, runreport.PASSED, "passed")
    monkeypatch.setattr(runreport.time, "time", lambda: 2000.0)
    later = runreport.begin(_entry("lint"), cfg=None)
    _file(root, "c")
    runreport.end(later, runreport.PASSED, "passed")
    assert _record(root, "test-lint")["cases"] == 1


def test_a_runner_that_is_told_where_to_write_keeps_nobody_from_finding_files(more):
    root, _ = more
    first, told = (runreport.begin(_entry(name), cfg=None) for name in ("backend", "unit"))
    _write(runreport.Path(runreport.junit_file()))
    _file(root, "a")
    runreport.end(told, runreport.PASSED, "passed")
    runreport.end(first, runreport.PASSED, "passed")
    assert [_record(root, slug)["cases"] for slug in ("test-unit", "test-backend")] == [1, 1]
    assert _record(root, "test-unit")["beside"] == ""


def test_a_green_end_over_red_results_does_not_read_as_passed(product, capsys):
    root, rendered = product
    _typed(["test", "unit"], lambda: _file(root, "a", RED))
    assert _tree(rendered[0])["unit"] == [("demo.CalcTest.adds", "failed")]
    said = capsys.readouterr()
    line = next(line for line in (said.out + said.err).splitlines() if "report: unit: " in line)
    assert "ended green with 1 red of 1 tests" in line and "passed" not in line


def test_a_linter_by_itself_makes_no_report(more):
    _, rendered = more
    _typed(["test", "lint"])
    assert rendered == []


# --- a test called like a level (si#450) ------------------------------------------------------------------------------


def test_a_test_called_like_a_level_of_another_level_has_a_line_of_its_own(tmp_path, monkeypatch):
    # arrange: the task `system` looks at acceptance, and nothing looks at the system
    page = tmp_path / "page.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(page))
    entry = SYSTEM._replace(level=("acceptance",))
    # act
    runreport._say([runreport.Line("system", runreport.FAILED, "failed: rc 1", entry.slug)], tmp_path, (entry,))
    # assert
    said = allure.read_environment(str(tmp_path / allure.ENVIRONMENT))
    assert "failed: rc 1" in said["test.system"] and said["level.system"] == "this product has no test of this level"
    assert "level.acceptance" not in said and said["level.unit"] == "this product has no test of this level"
    text = page.read_text(encoding="utf-8")
    assert "| **acceptance** | functional | system | FAILED: failed: rc 1 |" in text
    assert "| **system** | | | this product has no test of this level |" in text


def test_the_tests_that_did_not_run_are_one_line_where_they_are_many(tmp_path, capsys):
    idle = [runreport.Line(f"part-{n}", runreport.NOT_RUN, "not part of this run") for n in range(5)]
    runreport._say([runreport.Line("unit", runreport.PASSED, "passed (1 tests, 0 red)"), *idle], tmp_path, (UNIT,))
    said = capsys.readouterr()
    lines = [line for line in (said.out + said.err).splitlines() if "report: " in line]
    assert len(lines) == 3 and "5 tests did NOT RUN: part-0, part-1, part-2, part-3, part-4" in lines[1]
    assert "component, integration, system, acceptance: this product has no test of this level" in lines[2]


# --- the module of a test two modules both have (si#1373) -------------------------------------------------


@pytest.mark.parametrize("path, module", [
    ("core/build/test-results/test/TEST-a.xml", "core"),
    ("build/test-results/test/TEST-a.xml", ""),
    ("build/libs/core/test-results/test/TEST-a.xml", "libs/core"),
    ("a/core/target/surefire-reports/TEST-a.xml", "a/core"),
    ("tests/Core.Tests/TestResults/a.trx", "tests/Core.Tests"),
    ("core/build/allure-results/1-result.json", "core"),
    ("build/reports/python/unit.xml", None),
])
def test_the_module_is_read_off_where_the_build_tool_wrote_the_file(path, module):
    assert runreport.module_of(path) == module


def test_a_red_test_two_modules_have_names_its_module_and_a_test_of_one_module_keeps_its_name(product):
    # arrange
    root, rendered = product
    other = GREEN.replace("adds", "only")
    files = {"core": ("CalcTest", GREEN), "app": ("CalcTest", RED), "lib": ("Other", other), ".": ("CalcTest", GREEN)}

    # act
    _typed(["test", "unit"], lambda: [_write(root / module / f"build/test-results/test/TEST-demo.{name}.xml", text)
                                      for module, (name, text) in files.items()], rc=1)

    # assert
    assert sorted(_tree(rendered[0])["unit"]) == [
        ("demo.CalcTest.adds [app]", "failed"), ("demo.CalcTest.adds [core]", "passed"),
        ("demo.CalcTest.adds [the product root]", "passed"), ("demo.CalcTest.only", "passed")]


def test_one_module_that_runs_a_test_in_two_tasks_is_numbered_as_before(product):
    root, rendered = product
    _typed(["test", "unit"], lambda: [_write(root / f"core/build/test-results/{task}/TEST-demo.CalcTest.xml")
                                      for task in ("test", "slowTest")])
    assert sorted(_tree(rendered[0])["unit"]) == [("demo.CalcTest.adds", "passed"), ("demo.CalcTest.adds [2]", "passed")]


def test_two_modules_allure_results_of_one_test_do_not_hide_each_other(product):
    # arrange: one history id is one test to allure, so the red one would be a retry of the green one
    root, rendered = product
    dirs = [f"{module}/build/allure-results" for module in ("core", "app")]
    (root / "demo.yaml").write_text(MANIFEST.replace("  runs:", f"  report: {{ merge: {json.dumps(dirs)} }}\n  runs:"))
    context._current = ProductContext("demo", root, root / "demo.yaml")

    # act
    _typed(["test", "unit"], lambda: [_write(root / at / f"{status}-result.json", json.dumps(
        {"uuid": status, "name": "adds", "status": status, "historyId": "h", "labels": []}))
        for at, status in zip(dirs, ("failed", "passed"))], rc=1)

    # assert
    assert sorted(_tree(rendered[0])["unit"]) == [("adds [app]", "passed"), ("adds [core]", "failed")]
    ids = [json.loads(text)["historyId"] for name, text in rendered[0].items() if name.endswith("-result.json")
           and "adds" in text]
    assert len(set(ids)) == 2


def test_two_modules_trx_of_one_test_name_their_module(product):
    root, rendered = product
    trx = ('<TestRun xmlns="http://microsoft.com/schemas/VisualStudio/TeamTest/2010"><Results>'
           '<UnitTestResult testName="Demo.Adds" outcome="Passed"/></Results></TestRun>')
    _typed(["test", "unit"], lambda: [_write(root / f"tests/{module}/TestResults/r.trx", trx)
                                      for module in ("A.Tests", "B.Tests")])
    texts = "".join(text for name, text in rendered[0].items() if name.endswith(".trx"))
    assert "Demo.Adds [tests/A.Tests]" in texts and "Demo.Adds [tests/B.Tests]" in texts


# --- the same test twice in one place -------------------------------------------------------------------

_ONE_TRX = ('<TestRun xmlns="http://microsoft.com/schemas/VisualStudio/TeamTest/2010"><Results>'
            '<UnitTestResult testName="Demo.Adds" outcome="{0}"/></Results></TestRun>')


def test_two_trx_files_of_one_directory_with_the_same_test_are_numbered(product):
    root, rendered = product
    _typed(["test", "unit"], lambda: [_write(root / f"out/{name}.trx", _ONE_TRX.format(outcome))
                                      for name, outcome in (("a", "Failed"), ("b", "Passed"))], rc=1)
    texts = "".join(text for name, text in rendered[0].items() if name.endswith(".trx"))
    assert 'testName="Demo.Adds"' in texts and 'testName="Demo.Adds [2]"' in texts


@pytest.mark.parametrize("rc, names, ids", [(1, ["adds", "adds [2]"], 2), (0, ["adds", "adds"], 1)],
                         ids=["red-level", "green-level"])
def test_one_history_id_twice_is_a_retry_only_where_the_level_is_green(product, rc, names, ids):
    # arrange: allure shows the last result of a history id. A runner that retried says green; a red level has a red
    # test somewhere, which must not be the hidden one
    root, rendered = product
    (root / "demo.yaml").write_text(MANIFEST.replace("  runs:", "  report: { merge: [mine] }\n  runs:"))
    context._current = ProductContext("demo", root, root / "demo.yaml")

    # act
    _typed(["test", "unit"], lambda: [_write(root / f"mine/{at}-result.json", json.dumps(
        {"uuid": at, "name": "adds", "status": status, "historyId": "h", "labels": []}))
        for at, status in (("1", "failed"), ("2", "passed"))], rc=rc)

    # assert
    found = [json.loads(text) for name, text in rendered[0].items() if name.endswith("-result.json") and '"adds' in text]
    assert sorted(each["name"] for each in found) == names
    assert len({each["historyId"] for each in found}) == ids


# --- test:suite over directories --------------------------------------------------------------------------------------------


@pytest.mark.parametrize("configured, asked", [("", True), ("[tool.pytest.ini_options]\naddopts='--junitxml=a.xml'", False)])
def test_unit_asks_pytest_for_a_junit_file_unless_the_product_already_does(product, configured, asked):
    root, _ = product
    (root / "pyproject.toml").write_text(configured)
    handin = runreport.begin(UNIT, cfg=None)
    try:
        assert unittests._junit(root, []) == ([f"--junit-xml={handin.directory / 'junit.xml'}"] if asked else [])
    finally:
        runreport.end(handin, runreport.PASSED, "passed")
    assert unittests._junit(root, []) == []


@pytest.mark.parametrize("fixture, kept", [
    ({"name": "tmp_path", "status": "passed", "start": 1, "stop": 2}, False),
    ({"name": "tmp_path::<lambda>", "start": 1}, False),              # as allure-pytest writes a finalizer
    ({"name": "lab", "status": "broken", "start": 1}, True),
    ({"name": "lab", "status": "passed", "steps": [{"name": "boot"}]}, True),
    ({"name": "lab", "status": "passed", "attachments": [{"source": "a.txt"}]}, True),
])
def test_a_fixture_that_only_went_through_is_not_handed_in(tmp_path, fixture, kept):
    # arrange
    root = tmp_path / "product"
    files = [root / "allure-results" / name for name in ("a-container.json", "b-container.json", "c-result.json")]
    for path, text in zip(files, (json.dumps({"uuid": "a", "children": ["c"], "befores": [], "afters": [fixture]}), "{", "{}")):
        _write(path, text)
    handin = runreport.HandIn(UNIT, tmp_path / "in", root, None, 0.0)
    handin.open()

    # act
    handin._take(files)

    # assert: the one that cannot be read stays, whatever it says
    assert {path.name for path in handin.directory.iterdir()} - {runreport.RECORD} == (
        {"b-container.json", "c-result.json"} | ({"a-container.json"} if kept else set()))


# --- the jobs of one workflow run ---------------------------------------------------------------------------


def _jobs(tmp_path, units, needs, expected=(UNIT, SYSTEM)):
    dst = tmp_path / "out"
    lines = runreport.assemble_jobs(dst, handins=runreport._read(tmp_path / "in"), expected=expected,
                                    units=units, needs=needs)
    return lines, _tree({p.name: p.read_text() for p in dst.iterdir()})


UNITS = (runreport.Unit("ci", "ci", "attempt", ("unit",)), runreport.Unit("nightly", "nightly", "attempt", ("system",)))


def _needs(**jobs):
    return {name: {"result": result, "outputs": {"attempt": attempt}} for name, (result, attempt) in jobs.items()}


def test_every_jobs_results_are_in_one_report(tmp_path):
    _handin(tmp_path / "in/a/unit", UNIT, job="ci", attempt="1")
    _handin(tmp_path / "in/b/system", SYSTEM, job="nightly", attempt="1", text=RED, state="failed")
    _, tree = _jobs(tmp_path, UNITS, _needs(ci=("success", "1"), nightly=("failure", "1")))
    assert tree == {"unit": [("demo.CalcTest.adds", "passed")], "system": [("demo.CalcTest.adds", "failed")]}


def test_a_job_whose_results_did_not_arrive_is_named(tmp_path):
    _handin(tmp_path / "in/a/unit", UNIT, job="ci", attempt="1")
    _, tree = _jobs(tmp_path, UNITS, _needs(ci=("success", "1"), nightly=("failure", "")))
    ((said, status),) = tree["system: NO RESULTS"]
    assert status == "broken" and "no results arrived from job nightly, which ended with 'failure'" in said


def test_a_rerun_of_one_job_replaces_its_results_and_keeps_the_other_jobs(tmp_path):
    # arrange: `ci` ran again and is attempt 2; `nightly` did not and is still attempt 1
    _handin(tmp_path / "in/a1/unit", UNIT, job="ci", attempt="1", text=RED, state="failed")
    _handin(tmp_path / "in/a2/unit", UNIT, job="ci", attempt="2")
    _handin(tmp_path / "in/b/system", SYSTEM, job="nightly", attempt="1")
    _, tree = _jobs(tmp_path, UNITS, _needs(ci=("success", "2"), nightly=("success", "1")))
    assert tree == {"unit": [("demo.CalcTest.adds", "passed")], "system": [("demo.CalcTest.adds", "passed")]}


def test_a_rerun_that_left_nothing_does_not_show_the_attempt_before_it(tmp_path):
    _handin(tmp_path / "in/a1/unit", UNIT, job="ci", attempt="1")
    _handin(tmp_path / "in/b/system", SYSTEM, job="nightly", attempt="1")
    _, tree = _jobs(tmp_path, UNITS, _needs(ci=("failure", "2"), nightly=("success", "1")))
    assert "unit" not in tree
    assert "those of attempt 1 are not this one's" in tree["unit: NO RESULTS"][0][0]


def test_a_skipped_job_and_a_level_no_job_runs_are_not_run(tmp_path):
    lines, tree = _jobs(tmp_path, UNITS[1:], _needs(nightly=("skipped", "")))
    assert set(tree) == {"system: NOT RUN", "unit: NOT RUN"}
    assert {line.state for line in lines} == {runreport.NOT_RUN}


@pytest.mark.parametrize("attempt, other, state, why", [
    ("", False, runreport.NOT_RUN, "its job nightly was cancelled before it started"),
    ("1", True, runreport.NOT_RUN, "its job nightly was cancelled before this test started"),
    ("1", False, runreport.STARTED, "no results arrived from job nightly, which ended with 'cancelled'"),
], ids=["the job never started", "the job left another test's", "nobody knows"])
def test_a_test_a_cancelled_job_did_not_start_did_not_run(tmp_path, attempt, other, state, why):
    if other:
        _handin(tmp_path / "in/b/unit", UNIT, job="nightly", attempt="1")
    lines, _ = _jobs(tmp_path, (UNITS[1]._replace(levels=("unit", "system")),), _needs(nightly=("cancelled", attempt)))
    assert (lines[1].slug, lines[1].state, lines[1].said) == ("system", state, why)


def _last_job(tmp_path, monkeypatch, needs):
    """`test:report` as the last job of a workflow over what lies below `build/reports/jobs`; its lines."""
    (tmp_path / "demo.yaml").write_text(MANIFEST, encoding="utf-8")
    monkeypatch.setattr(context, "_current", ProductContext("demo", tmp_path, tmp_path / "demo.yaml"))
    monkeypatch.setattr(runreport.allure, "render_report", lambda *a, **k: runreport.allure.Render(False))
    monkeypatch.setenv(runreport.PLAN_ENV, json.dumps([unit._asdict() for unit in UNITS]))
    monkeypatch.setenv(runreport.NEEDS_ENV, json.dumps(needs))
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    got = []
    monkeypatch.setattr(runreport, "_say", lambda lines, *a: got.extend(lines))
    runreport.render_jobs()
    return {line.slug: line for line in got}


def _pack(tmp_path, job):
    """What a job's steps make of its hand-ins, run as the workflow runs them; the archive lands as the download puts it."""
    from simplon.tasks import cipipeline
    work = tmp_path / "work" / job
    subprocess.run(["bash", "-e", "-o", "pipefail", "-c", cipipeline.PACK_RESULTS_SCRIPT], check=True, cwd=work, env={
        **os.environ, "RESULTS": f"build/reports/{runreport.HANDINS}", "ARCHIVE": f"build/reports/{runreport.HANDINS_ARCHIVE}"})
    to = tmp_path / "build/reports/jobs" / f"test-results-ci-{job}-1"
    to.mkdir(parents=True)
    (work / "build/reports" / runreport.HANDINS_ARCHIVE).rename(to / runreport.HANDINS_ARCHIVE)
    return to


def test_the_results_a_job_packed_are_in_the_report(tmp_path, monkeypatch, capsys):
    # arrange
    _handin(tmp_path / "work/ci/build/reports/levels/unit", UNIT, job="ci", attempt="1")
    _handin(tmp_path / "work/nightly/build/reports/levels/system", SYSTEM, job="nightly", attempt="1")
    _pack(tmp_path, "ci"), _pack(tmp_path, "nightly")

    # act
    lines = _last_job(tmp_path, monkeypatch, _needs(ci=("success", "1"), nightly=("success", "1")))

    # assert
    assert (lines["unit"].state, lines["system"].state) == (runreport.PASSED, runreport.PASSED)
    assert "::warning" not in capsys.readouterr().out


@pytest.mark.parametrize("lost", ["never uploaded", "cut off", "of the attempt before"])
def test_a_job_whose_results_did_not_arrive_is_a_warning_on_the_runs_page(tmp_path, monkeypatch, capsys, lost):
    # arrange: the job was green, so nothing else of the run says it
    _handin(tmp_path / "work/ci/build/reports/levels/unit", UNIT, job="ci", attempt="1")
    _handin(tmp_path / "work/nightly/build/reports/levels/system", SYSTEM, job="nightly", attempt="1")
    _pack(tmp_path, "ci")
    if lost != "never uploaded":
        archive = _pack(tmp_path, "nightly") / runreport.HANDINS_ARCHIVE
        if lost == "cut off":
            archive.write_bytes(archive.read_bytes()[:60])

    # act
    lines = _last_job(tmp_path, monkeypatch, _needs(
        ci=("success", "1"), nightly=("success", "2" if lost == "of the attempt before" else "1")))

    # assert
    assert lines["unit"].state == runreport.PASSED and lines["system"].state == runreport.STARTED
    (said,) = [line for line in capsys.readouterr().out.splitlines() if line.startswith("::warning")]
    assert "nightly (ended with 'success')" in said and "ci (" not in said


def test_the_page_says_which_red_decides_nothing(tmp_path, monkeypatch):
    # arrange: one test whose task is advisory, and one whose task is not
    (tmp_path / "demo.yaml").write_text(MANIFEST, encoding="utf-8")
    ctx = ProductContext("demo", tmp_path, tmp_path / "demo.yaml")
    monkeypatch.setattr(context, "_current", ctx)
    monkeypatch.setattr(runreport.allure, "render_report", lambda *a, **k: runreport.allure.Render(False))
    every = (UNIT._replace(advisory=True), SYSTEM)
    lines = [runreport.Line(each.heading, runreport.FAILED, "failed (rc 1)", each.slug) for each in every]
    (tmp_path / "out").mkdir()

    # act
    runreport._rendered(tmp_path, tmp_path / "out", lines, every, "", ())

    # assert
    page = next(tmp_path.glob("tests-*.html")).read_text(encoding="utf-8")
    assert page.count("FAILED (advisory): failed (rc 1)") == 1 and page.count("FAILED: failed (rc 1)") == 1


def test_two_cells_of_one_level_stay_two_groups(tmp_path):
    units = tuple(runreport.Unit(f"unit ({v})", "unit", f"attempt-{v}", ("unit",)) for v in ("a", "b"))
    for v, text in (("a", GREEN), ("b", RED)):
        _handin(tmp_path / f"in/{v}/unit", UNIT, job=f"unit ({v})", attempt="1", text=text)
    needs = {"unit": {"result": "failure", "outputs": {"attempt-a": "1", "attempt-b": "1"}}}
    _, tree = _jobs(tmp_path, units, needs, expected=(UNIT,))
    assert tree["unit (unit (a))"] == [("demo.CalcTest.adds", "passed")]
    assert tree["unit (unit (b))"] == [("demo.CalcTest.adds", "failed")]


def test_two_groups_of_one_level_are_two_lines_of_the_environment(tmp_path):
    """A properties file ends a key at the first blank, so the second group's line replaced the first one's."""
    runreport._say([runreport.Line(f"unit ({job})", runreport.PASSED, job) for job in ("ci", "lab")], tmp_path, (UNIT,))
    said = allure.read_environment(str(tmp_path / allure.ENVIRONMENT))
    assert (said["test.unit-(ci)"], said["test.unit-(lab)"]) == ("ci", "lab")


# --- what counts as a level -----------------------------------------------------------------------------------


def test_build_unit_is_not_missed_when_the_product_has_a_unit_level_elsewhere(product):
    assert [entry.slug for entry in runreport._expected(runreport._every())] == ["system", "test-unit"]


def test_a_command_with_arguments_of_its_own_is_partial_and_stays_out(product):
    root, rendered = product
    _typed(["test", "unit", "--tests", "X"], lambda: _write(root / "build/test-results/test/TEST-a.xml"))
    assert rendered == []


OPTIONS = MANIFEST.replace("unit: { command: \"toolchain:run\", level: unit, type: functional, with: { image: \"x:1\", argv: [gradle, test] } }\n      s",
                           "unit: { command: \"toolchain:run\", level: unit, type: functional, with: { argv: [gradle, test] }, "
                           "ci: { params: { image: \"x:1\" } } }\n      s")
assert OPTIONS != MANIFEST


@pytest.mark.parametrize("ci, typed, whole", [
    ("", ["--image", "x:1"], True), ("", ["--image=x:1"], True), ("", ["--image", "x:1", "--tests"], False),
    ("", ["--tests", "X"], False), ("true", ["--image", "x:1", "--anything"], True)])
def test_the_options_the_task_declares_leave_a_run_whole(product, monkeypatch, ci, typed, whole):
    """In CI the line is the workflow's, and what it types is `ci: params:`."""
    root, _ = product
    (root / "demo.yaml").write_text(OPTIONS, encoding="utf-8")
    context._current = ProductContext("demo", root, root / "demo.yaml")
    monkeypatch.setenv("CI", ci)
    _typed(["test", "unit", *typed])
    assert (root / "build/reports/levels/test-unit" / runreport.RECORD).is_file() is whole


def test_the_run_id_is_gone_after_the_run(product):
    _typed(["test", "unit"])
    assert runreport.RUN_ENV not in os.environ


# --- many result files --------------------------------------------------------------------------------------


def test_collecting_many_result_files_does_not_compare_each_with_every_other(tmp_path, monkeypatch):
    """simplon's own suite leaves over 100000 files, and comparing them pairwise took 26 minutes of its CI job."""
    # arrange: a level before this one took half of what lies in the shared directory
    count, shared, handins = 300, tmp_path / "shared", tmp_path / "levels"
    shared.mkdir()
    files = [shared / f"{n}-result.json" for n in range(count)]
    for path in files:
        path.write_text('{"status": "passed"}', encoding="utf-8")
    (handins / "system").mkdir(parents=True)
    (handins / "system" / runreport.RECORD).write_text(json.dumps(
        {"slug": "system", "claims": [runreport._stamp(path) for path in files[:150]]}), encoding="utf-8")
    handin = runreport.HandIn(UNIT, handins / "unit", tmp_path, SimpleNamespace(
        merge=("shared",), runs=(), parent_suite=""), 0.0)
    handin.open()
    compared = 0
    equal = runreport.Path.__eq__

    def counted(self, other):
        nonlocal compared
        compared += 1
        return equal(self, other)

    monkeypatch.setattr(runreport.Path, "__eq__", counted)

    # act
    handin.close(runreport.PASSED, "passed")

    # assert: only what no level took before, looked up and not searched for
    assert handin.record["cases"] == 150
    assert compared < 10 * count
    assert isinstance(runreport._claims(handins), frozenset)


# --- the one job of a derived workflow (si#450) -----------------------------------------------------------------------


def test_a_test_of_another_workflow_is_told_from_one_that_was_stopped(product, monkeypatch, capsys):
    # arrange: the job was to run `system`, and a step before it was red
    _, rendered = product
    monkeypatch.setenv(runreport.HERE_ENV, json.dumps(["system"]))

    # act
    runreport.render(None)

    # assert
    tree = _tree(rendered[0])
    assert set(tree) == {"system: NO RESULTS", "unit: NOT RUN"}
    assert tree["system: NO RESULTS"][0][1] == "broken"
    said = "".join(capsys.readouterr())
    assert "system: its step did not start: one before it failed, or the job was stopped" in said
    assert "unit: NOT RUN - not in this workflow" in said


def test_a_job_that_was_to_run_no_test_says_that_of_each(product, monkeypatch, capsys):
    monkeypatch.setenv(runreport.HERE_ENV, "[]")
    runreport.render(None)
    assert set(_tree(product[1][0])) == {"system: NOT RUN", "unit: NOT RUN"}
    assert "".join(capsys.readouterr()).count("NOT RUN - not in this workflow") == 2


def test_a_second_way_to_a_level_stands_under_it_when_it_ran(product, monkeypatch, tmp_path):
    # arrange: `build backend-unit` beside `test unit` is not missed, and here it is the one that ran
    root, _ = product
    second = UNIT._replace(slug="build-backend-unit", heading="backend-unit", words=("build backend-unit",))
    monkeypatch.setattr(runreport, "_every", lambda *_: (UNIT, second))
    _handin(root / "build/reports/levels/backend", second)
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(tmp_path / "summary.md"))

    # act
    runreport.render(None)

    # assert
    said = (tmp_path / "summary.md").read_text(encoding="utf-8")
    assert "| **unit** | functional | backend-unit | passed |" in said
    assert "no test of the manifest" not in next((root / "build/reports").glob("tests-*.html")).read_text(encoding="utf-8")


def test_a_format_the_page_cannot_count_has_no_number(product, tmp_path, monkeypatch):
    """Two tests counted beside a file that is not read would read as two in all."""
    root, _ = product
    page = tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(page))
    _handin(root / "build/reports/levels/unit", UNIT, cases=2, uncounted=1)
    runreport.render(None)
    said = page.read_text(encoding="utf-8")
    assert "| unit | passed | not known |" in said and "at least 0 tests in them" in said


def test_the_page_with_the_levels_is_written_beside_the_report(product, monkeypatch, tmp_path):
    # arrange
    root, _ = product
    _handin(root / "build/reports/levels/unit", UNIT._replace(slug="test-unit"), ended=4.0)
    page = tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(page))

    # act
    runreport.render(None)

    # assert
    found = list((root / "build/reports").glob("tests-*.html"))
    assert len(found) == 1 and "Tests of demo" in found[0].read_text(encoding="utf-8")
    assert "| **unit** | functional | unit | passed | 1 | 3.0 s |" in page.read_text(encoding="utf-8")


def test_the_page_is_written_where_no_allure_can_be_rendered(product, monkeypatch):
    root, _ = product
    monkeypatch.setattr(runreport.allure, "render_report", lambda *_, **__: runreport.allure.Render())
    runreport.render(None)
    assert "There is no Allure report beside this page" in next((root / "build/reports").glob("tests-*.html")).read_text(encoding="utf-8")
