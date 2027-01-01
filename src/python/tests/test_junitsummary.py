"""si#679: `test:failures` lists the failing tests per suite from the junit every gate in `suites:` left,
says NO VERDICT for a suite with no report and is red only then.

The junit the pytest gates read here is WRITTEN BY PYTEST (`_real_junit`), not typed: a hand-written file
would confirm exactly the shape its author believed pytest writes, and the xfail and skip-reason branches
are the ones where that belief is easiest to get wrong. The ctest file is ctest's real output, borrowed
from `test_suites_results_from`, where it was measured.

AAA throughout.
"""
import importlib.util
import json
import subprocess
import sys
import textwrap

import pytest
import typer
from click.testing import CliRunner
from typer.main import get_command

from simplon.manifest import catalogue as catalogue_mod
from simplon.manifest import context
from simplon.manifest import load as manifest_mod
from simplon.kernel import verdict
from simplon.manifest.context import ProductContext
from simplon.tasks import junitsummary, runreport, taskgen
from test_suites_results_from import CTEST_JUNIT, EMPTY_CTEST_JUNIT

REPORTS = "build/reports"

#: A suite with one of every outcome the list tells apart.
MIXED = '''
import pytest


def test_green():
    pass

def test_red():
    assert 1 == 2

def test_excused():
    pytest.xfail("known")

def test_skipped():
    pytest.skip("not on this host")

def test_cut_short():
    pytest.skip("{mark}: suite budget")
'''

GREEN = '''
def test_green():
    pass
'''

BUDGET = '''
import pytest


def test_green():
    pass

def test_cut_short():
    pytest.skip("{mark}: suite budget")
'''


def _real_junit(tmp_path, name: str, source: str, *, record: bool = True, filtered: bool = False) -> None:
    """Run pytest over `source` and leave its junit at `<reports>/<name>`, as a pytest gate would - and, as the
    gate does since si#1165, its own record beside it, read off pytest's real exit code. The gate is the
    junit's stem (`unit.xml` -> `unit`, `unit-filtered.xml` -> `unit`, filtered)."""
    suite = tmp_path / "suite"
    suite.mkdir(exist_ok=True)
    (suite / "test_it.py").write_text(source.format(mark=junitsummary.NOT_STARTED), encoding="utf-8")
    (tmp_path / REPORTS).mkdir(parents=True, exist_ok=True)
    ran = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", str(suite / "test_it.py"),
                          f"--junit-xml={tmp_path / REPORTS / name}"], cwd=suite, capture_output=True, check=False)
    assert (tmp_path / REPORTS / name).is_file()
    if record:
        gate = name.removesuffix(".xml").removesuffix("-filtered")
        verdict.write_gate_record(str(tmp_path / REPORTS), verdict.of_pytest(gate, ran.returncode),
                                  filtered=name.endswith("-filtered.xml"))


def _recorded(tmp_path, gate: str, rc: int = 0) -> None:
    """The record a command gate leaves for its `results_from` junit (si#1165): passed on 0, failed otherwise."""
    verdict.write_gate_record(str(tmp_path / REPORTS), verdict.GateVerdict(
        gate, verdict.Verdict.PASSED if rc == 0 else verdict.Verdict.FAILED, rc))


def _product(monkeypatch, tmp_path, gates: str):
    (tmp_path / "demo.yaml").write_text(
        f"words: 2\nsuites:\n  reports: {REPORTS}\n  runs:\n{textwrap.indent(gates, '    ')}", encoding="utf-8")
    monkeypatch.setattr(context, "_current", ProductContext("demo", tmp_path, tmp_path / "demo.yaml"))
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    # si#1112: a derived workflow's step sets it; a test that wants check runs sets it itself.
    monkeypatch.delenv(junitsummary.CHECK_SHA_ENV, raising=False)
    monkeypatch.delenv(runreport.HERE_ENV, raising=False)  # si#1462: likewise


def _listed(capsys) -> str:
    """What the task printed as the list, without the log line naming where it was written."""
    return "".join(line for line in capsys.readouterr().out.splitlines(keepends=True)
                   if "failure list written to" not in line and "no check run written" not in line)


PYTEST_GATES = """\
- name: unit
  level: unit
  type: functional
  suite: suite
  junit: unit.xml
  results: clear
- name: system
  level: system
  type: functional
  suite: suite
  junit: system.xml
"""


def test_failures_are_listed_by_id_and_alone_exit_green(monkeypatch, tmp_path, capsys):
    # arrange
    _product(monkeypatch, tmp_path, PYTEST_GATES)
    _real_junit(tmp_path, "unit.xml", MIXED)
    _real_junit(tmp_path, "system.xml", GREEN)

    # act
    rc = junitsummary.summary()

    # assert
    out = _listed(capsys)
    assert rc == 0
    assert "== unit: FAILED - 1 failed, 0 errors, 1 passed, 1 skipped, 1 xfailed, 1 not started (5 total)" in out
    assert "FAILED unit: test_it::test_red" in out
    assert "== system: PASSED - 0 failed, 0 errors, 1 passed, 0 skipped (1 total)" in out
    assert out.endswith("== overall: FAILED (1 failed in unit); INCOMPLETE (1 not started)\n")


def test_a_missing_report_is_no_verdict_and_red(monkeypatch, tmp_path, capsys):
    # arrange
    _product(monkeypatch, tmp_path, PYTEST_GATES)
    _real_junit(tmp_path, "unit.xml", GREEN)

    # act
    rc = junitsummary.summary()

    # assert
    out = _listed(capsys)
    assert rc == 1
    assert f"== system: NO VERDICT - no report at {REPORTS}/system.xml" in out
    assert "== overall: NO VERDICT (system)" in out
    assert "PASSED\n" not in out.splitlines()[-1]


def test_a_test_skipped_with_the_kernels_mark_makes_its_suite_incomplete_not_red(monkeypatch, tmp_path,
                                                                                 capsys):
    # arrange
    _product(monkeypatch, tmp_path, PYTEST_GATES)
    _real_junit(tmp_path, "unit.xml", BUDGET)
    _real_junit(tmp_path, "system.xml", GREEN)

    # act
    rc = junitsummary.summary()

    # assert
    out = _listed(capsys)
    assert rc == 0
    assert "== unit: INCOMPLETE - 0 failed, 0 errors, 1 passed, 0 skipped, 1 not started (2 total)" in out
    assert out.endswith("== overall: INCOMPLETE (1 not started)\n")


def test_the_mark_is_a_published_contract_and_does_not_move_quietly():
    # A product writes this text into its own `pytest.skip(...)`; changing it here breaks every such product.
    assert junitsummary.NOT_STARTED == "simplon: not started"


#: Every shape pytest gives an xfail in its junit: `<skipped type="pytest.xfail" message=...>`, the message
#: the runtime call's or the marker's reason, and empty for a bare marker (measured on pytest's own output).
XFAILS = '''
import pytest


def test_green():
    pass

def test_runtime():
    pytest.xfail("l3s-zh-1 did not converge")

@pytest.mark.xfail(reason="{long}")
def test_static():
    assert 0

@pytest.mark.xfail
def test_bare():
    assert 0
'''


def test_xfails_are_listed_with_their_reason_and_a_long_one_is_cut_visibly(monkeypatch, tmp_path, capsys):
    # arrange
    _product(monkeypatch, tmp_path, PYTEST_GATES)
    long = "word " * 80
    _real_junit(tmp_path, "unit.xml", XFAILS.replace("{long}", long))
    _real_junit(tmp_path, "system.xml", GREEN)

    # act
    rc = junitsummary.summary()

    # assert
    out = _listed(capsys)
    assert rc == 0
    assert "== unit: PASSED - 0 failed, 0 errors, 1 passed, 0 skipped, 3 xfailed (4 total)" in out
    assert "XFAIL unit: test_it::test_runtime - l3s-zh-1 did not converge\n" in out
    cut = long[:junitsummary.REASON_MAX].rstrip() + "..."
    assert f"XFAIL unit: test_it::test_static - {cut}\n" in out
    assert long.strip() not in out
    assert "XFAIL unit: test_it::test_bare\n" in out


MULTILINE = '''
import pytest


def test_two_lines():
    pytest.xfail("first line\\n  second line")

def test_fenced():
    pytest.xfail("see ``` below")
'''


def test_a_multi_line_reason_stays_on_its_xfail_line_and_cannot_close_the_summary_fence(monkeypatch, tmp_path,
                                                                                        capsys):
    # arrange
    _product(monkeypatch, tmp_path, PYTEST_GATES)
    _real_junit(tmp_path, "unit.xml", MULTILINE)
    _real_junit(tmp_path, "system.xml", GREEN)
    step_summary = tmp_path / "step-summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(step_summary))

    # act
    junitsummary.summary()

    # assert
    out = _listed(capsys)
    assert "XFAIL unit: test_it::test_two_lines - first line second line\n" in out
    assert all(line.startswith(("==", "FAILED ", "XFAIL ")) for line in out.splitlines() if line)
    written = step_summary.read_text(encoding="utf-8")
    assert written == f"{junitsummary.SUMMARY_HEADING}\n\n````\n{out}````\n"


BUDGET_OF_ITS_OWN = '''
import pytest


def test_green():
    pass

def test_cut_short():
    pytest.skip("#1935: suite budget of 3000s exhausted, not started")

def test_cut_short_too():
    pytest.skip("#1935: suite budget of 3000s exhausted, not started")

def test_kernel_marked():
    pytest.skip("{mark}: suite budget")
'''


def test_a_product_names_its_own_not_started_mark_and_it_replaces_the_kernels(monkeypatch, tmp_path, capsys):
    # arrange: netctl's suite budget writes its own reason (suite_budget.py), not the kernel's
    _product(monkeypatch, tmp_path, PYTEST_GATES)
    _real_junit(tmp_path, "unit.xml", BUDGET_OF_ITS_OWN)
    _real_junit(tmp_path, "system.xml", GREEN)

    # act
    rc = junitsummary.summary(not_started="#1935: suite budget")

    # assert
    out = _listed(capsys)
    assert rc == 0
    assert "== unit: INCOMPLETE - 0 failed, 0 errors, 1 passed, 1 skipped, 2 not started (4 total)" in out
    assert out.endswith("== overall: INCOMPLETE (2 not started)\n")


def test_without_a_mark_of_its_own_a_products_budget_skip_is_an_ordinary_skip(monkeypatch, tmp_path, capsys):
    # arrange: the default is unchanged - only the kernel's mark makes a test not started
    _product(monkeypatch, tmp_path, PYTEST_GATES)
    _real_junit(tmp_path, "unit.xml", BUDGET_OF_ITS_OWN)
    _real_junit(tmp_path, "system.xml", GREEN)

    # act
    junitsummary.summary()

    # assert
    assert "== unit: INCOMPLETE - 0 failed, 0 errors, 1 passed, 2 skipped, 1 not started (4 total)" in _listed(capsys)


@pytest.mark.parametrize("mark", ["", " ", "\t"], ids=["empty", "space", "tab"])
def test_a_blank_mark_is_refused_before_anything_is_read_or_written(monkeypatch, tmp_path, capsys, mark):
    # arrange: "" is in every skip reason and " " in every one with a space, so either would make ordinary
    # skips NOT STARTED
    _product(monkeypatch, tmp_path, PYTEST_GATES)
    _real_junit(tmp_path, "unit.xml", MIXED)
    _real_junit(tmp_path, "system.xml", GREEN)

    # act
    rc = junitsummary.summary(not_started=mark)

    # assert
    assert rc == 2
    err = capsys.readouterr().err
    assert "`not_started`" in err and "`--not-started`" in err and "is blank" in err
    assert not (tmp_path / REPORTS / "failures.txt").exists()


def test_a_mark_pinned_with_with_reaches_the_body_through_the_generated_command(monkeypatch, tmp_path):
    # arrange: the manifest is the product's only way to say it - render its command and run that, not the body
    _product(monkeypatch, tmp_path, PYTEST_GATES)
    _real_junit(tmp_path, "unit.xml", BUDGET_OF_ITS_OWN)
    _real_junit(tmp_path, "system.xml", GREEN)
    manifest = manifest_mod.load(
        f"product: demo\n{(tmp_path / 'demo.yaml').read_text(encoding='utf-8')}\n"
        "ci:\n  test:\n    tasks:\n"
        "      failures: { command: \"test:failures\", with: { not_started: \"#1935: suite budget\" } }\n",
        catalogue=catalogue_mod.load())
    path = tmp_path / "_generated_cli.py"
    path.write_text(taskgen.render(manifest, source="demo.yaml", product="demo"), encoding="utf-8")
    spec = importlib.util.spec_from_file_location(f"_generated_cli_{abs(hash(str(path)))}", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    app = typer.Typer(add_completion=False)
    module.register(app)

    # act
    ran = CliRunner().invoke(get_command(app), ["test", "failures"])

    # assert
    assert ran.exit_code == 0, ran.output
    assert "== unit: INCOMPLETE - 0 failed, 0 errors, 1 passed, 1 skipped, 2 not started (4 total)" in (
        tmp_path / REPORTS / "failures.txt").read_text(encoding="utf-8")


def test_an_all_green_run_is_passed_and_lands_in_the_reports_dir_and_the_step_summary(monkeypatch, tmp_path,
                                                                                      capsys):
    # arrange
    _product(monkeypatch, tmp_path, PYTEST_GATES)
    _real_junit(tmp_path, "unit.xml", GREEN)
    _real_junit(tmp_path, "system.xml", GREEN)
    step_summary = tmp_path / "step-summary.md"
    step_summary.write_text("earlier step\n", encoding="utf-8")
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(step_summary))

    # act
    rc = junitsummary.summary()

    # assert
    out = _listed(capsys)
    assert rc == 0
    assert out.endswith("== overall: PASSED\n")
    assert (tmp_path / REPORTS / "failures.txt").read_text(encoding="utf-8") == out
    assert step_summary.read_text(encoding="utf-8") == (
        f"earlier step\n{junitsummary.SUMMARY_HEADING}\n\n```\n{out}```\n")


def test_a_filtered_run_reads_the_filtered_reports_and_writes_its_own_list(monkeypatch, tmp_path, capsys):
    # arrange
    _product(monkeypatch, tmp_path, PYTEST_GATES)
    _real_junit(tmp_path, "unit.xml", GREEN)
    _real_junit(tmp_path, "system.xml", GREEN)
    _real_junit(tmp_path, "unit-filtered.xml", MIXED)

    # act
    rc = junitsummary.summary(filtered=True)

    # assert
    out = _listed(capsys)
    assert rc == 1
    assert "FAILED unit: test_it::test_red" in out
    assert f"== system: NO VERDICT - no report at {REPORTS}/system-filtered.xml" in out
    assert (tmp_path / REPORTS / "failures-filtered.txt").read_text(encoding="utf-8") == out
    assert not (tmp_path / REPORTS / "failures.txt").exists()


def test_a_report_with_no_test_case_is_no_verdict(monkeypatch, tmp_path, capsys):
    # arrange
    _product(monkeypatch, tmp_path, PYTEST_GATES)
    _real_junit(tmp_path, "unit.xml", GREEN)
    (tmp_path / REPORTS / "system.xml").write_text(EMPTY_CTEST_JUNIT, encoding="utf-8")

    # act
    rc = junitsummary.summary()

    # assert
    assert rc == 1
    assert f"== system: NO VERDICT - {REPORTS}/system.xml holds no test case" in _listed(capsys)


def test_an_unreadable_report_is_no_verdict(monkeypatch, tmp_path, capsys):
    # arrange
    _product(monkeypatch, tmp_path, PYTEST_GATES)
    _real_junit(tmp_path, "unit.xml", GREEN)
    (tmp_path / REPORTS / "system.xml").write_text("<testsuite", encoding="utf-8")

    # act
    rc = junitsummary.summary()

    # assert
    assert rc == 1
    assert f"== system: NO VERDICT - {REPORTS}/system.xml cannot be read as JUnit XML" in _listed(capsys)


COMMAND_GATES = """\
- name: unit
  level: unit
  type: functional
  command: build unit
  results: clear
  results_from: build/test-results
"""


def test_a_command_gates_results_from_junit_is_read(monkeypatch, tmp_path, capsys):
    # arrange
    _product(monkeypatch, tmp_path, COMMAND_GATES)
    (tmp_path / "build/test-results").mkdir(parents=True)
    (tmp_path / "build/test-results/ctest-junit.xml").write_text(CTEST_JUNIT, encoding="utf-8")
    _recorded(tmp_path, "unit")

    # act
    rc = junitsummary.summary()

    # assert
    out = _listed(capsys)
    assert rc == 0
    assert "== unit: PASSED - 0 failed, 0 errors, 1 passed, 0 skipped (1 total)" in out


def test_a_command_gate_whose_results_from_is_missing_is_no_verdict(monkeypatch, tmp_path, capsys):
    # arrange
    _product(monkeypatch, tmp_path, COMMAND_GATES)

    # act
    rc = junitsummary.summary()

    # assert
    assert rc == 1
    assert "== unit: NO VERDICT - no directory at build/test-results" in _listed(capsys)


def test_trx_is_not_read_and_says_so_without_going_red(monkeypatch, tmp_path, capsys):
    # arrange
    _product(monkeypatch, tmp_path, COMMAND_GATES + """\
- name: system
  level: system
  type: functional
  suite: suite
  junit: system.xml
""")
    (tmp_path / "build/test-results").mkdir(parents=True)
    (tmp_path / "build/test-results/run.trx").write_text("<TestRun/>", encoding="utf-8")
    _real_junit(tmp_path, "system.xml", GREEN)

    # act
    rc = junitsummary.summary()

    # assert
    out = _listed(capsys)
    assert rc == 0
    assert "== unit: NOT READ - build/test-results holds no JUnit XML (found: .trx)" in out
    # PASSED would claim a gate nobody read: the unread one is named in the overall line, and not red
    assert out.endswith("== overall: NOT READ (unit)\n")


def test_a_run_in_which_no_gate_leaves_a_junit_is_not_read_not_passed_and_not_red(monkeypatch, tmp_path, capsys):
    # arrange: nothing here is missing, there is only nothing this command reads. Red would fail every run of
    # such a product for a reason it cannot fix (a .NET product whose gates write TRX); PASSED would claim
    # what was never read.
    _product(monkeypatch, tmp_path, """\
- name: unit
  level: unit
  type: functional
  impl: "simplon.test_impls:ok"
  results: clear
""")

    # act
    rc = junitsummary.summary()

    # assert
    out = _listed(capsys)
    assert rc == 0
    assert "== unit: NOT READ - an 'impl' gate without 'results_from' leaves no junit" in out
    assert out.endswith("== overall: NOT READ (no gate in 'suites:' left a junit report this command reads)\n")


def test_a_product_whose_every_gate_writes_trx_is_not_red(monkeypatch, tmp_path, capsys):
    # arrange: the .NET product, every gate's results present in a format this task does not read
    _product(monkeypatch, tmp_path, COMMAND_GATES)
    (tmp_path / "build/test-results").mkdir(parents=True)
    (tmp_path / "build/test-results/run.trx").write_text("<TestRun/>", encoding="utf-8")

    # act
    rc = junitsummary.summary()

    # assert
    assert rc == 0
    assert _listed(capsys).endswith(
        "== overall: NOT READ (no gate in 'suites:' left a junit report this command reads)\n")


def test_a_missing_pytest_junit_beside_an_unread_gate_stays_no_verdict(monkeypatch, tmp_path, capsys):
    # arrange: the unread gate must not excuse the pytest gate whose declared junit is not there
    _product(monkeypatch, tmp_path, COMMAND_GATES + """\
- name: system
  level: system
  type: functional
  suite: suite
  junit: system.xml
""")
    (tmp_path / "build/test-results").mkdir(parents=True)
    (tmp_path / "build/test-results/run.trx").write_text("<TestRun/>", encoding="utf-8")

    # act
    rc = junitsummary.summary()

    # assert
    out = _listed(capsys)
    assert rc == 1
    assert "== system: NO VERDICT - no report at build/reports/system.xml" in out
    assert out.endswith("== overall: NO VERDICT (system); NOT READ (unit)\n")


def test_the_catalogue_runs_it_after_every_other_leaf():
    # `after_all` is what makes the derived job run it last and `if: always()`: a list that ran only on a
    # green run would have nothing to list.
    assert catalogue_mod.load().commands["test:failures"]["after_all"] is True


def test_an_xml_file_that_is_not_junit_is_not_read_as_an_empty_one(monkeypatch, tmp_path, capsys):
    # arrange: a TRX written under an .xml name is results in a format this task does not read, not a
    # JUnit report with nothing in it
    _product(monkeypatch, tmp_path, COMMAND_GATES)
    (tmp_path / "build/test-results").mkdir(parents=True)
    (tmp_path / "build/test-results/run.xml").write_text("<TestRun/>", encoding="utf-8")

    # act
    junitsummary.summary()

    # assert
    assert "== unit: NOT READ - build/test-results holds no JUnit XML (found: .xml)" in _listed(capsys)


# --- si#1112: one check run per suite, from the same reading --------------------------------------------------

HEAD = "0123456789abcdef0123456789abcdef01234567"


@pytest.fixture
def standin(monkeypatch):
    """The GitHub stand-in, with the variables Actions sets pointed at it and the head commit handed over as the
    derived step hands it (`junitsummary.CHECK_SHA_ENV`)."""
    import githubstandin
    shared = githubstandin.state()
    base, stop = githubstandin.serve(shared)
    monkeypatch.setenv("GITHUB_TOKEN", "t")
    monkeypatch.setenv("GITHUB_API_URL", base)
    monkeypatch.setenv("GITHUB_REPOSITORY", githubstandin.REPO)
    try:
        yield shared
    finally:
        stop()


THREE_GATES = PYTEST_GATES + """\
- name: acceptance
  suite: suite
  junit: acceptance.xml
"""


def test_each_suite_with_a_verdict_is_one_check_run_named_after_its_gate(monkeypatch, tmp_path, capsys, standin):
    # arrange: unit red, system green, acceptance cut short
    _product(monkeypatch, tmp_path, THREE_GATES)
    _real_junit(tmp_path, "unit.xml", MIXED.replace('pytest.skip("{mark}: suite budget")', "pass"))
    _real_junit(tmp_path, "system.xml", GREEN)
    _real_junit(tmp_path, "acceptance.xml", BUDGET)
    monkeypatch.setenv(junitsummary.CHECK_SHA_ENV, HEAD)

    # act
    rc = junitsummary.summary()

    # assert: failures alone stay green, as without check runs; each run is on the handed commit, completed
    assert rc == 0
    runs = {run["name"]: run for run in standin["check_runs"]}
    assert list(runs) == ["unit", "system", "acceptance"]
    assert {run["head_sha"] for run in runs.values()} == {HEAD}
    assert {run["status"] for run in runs.values()} == {"completed"}
    assert {name: run["conclusion"] for name, run in runs.items()} == {
        "unit": "failure", "system": "success", "acceptance": "failure"}
    unit = runs["unit"]["output"]
    assert unit["title"].startswith("FAILED - 1 failed, 0 errors, 2 passed")
    assert "FAILED unit: test_it::test_red" in unit["text"]
    assert "XFAIL unit: test_it::test_excused - known" in unit["text"]
    assert "system" not in unit["text"] and "overall" not in unit["text"]
    assert runs["acceptance"]["output"]["title"].startswith("INCOMPLETE - ")
    assert "check run `unit`: failure on 0123456789ab https://github.example/o/n/runs/1" in capsys.readouterr().out


def test_a_suite_without_a_report_gets_no_check_run_and_the_log_says_so(monkeypatch, tmp_path, capsys, standin):
    """netctl#1380: a check run for a suite that never ran was published green. Absent, said, and red as before."""
    # arrange
    _product(monkeypatch, tmp_path, PYTEST_GATES)
    _real_junit(tmp_path, "unit.xml", GREEN)
    monkeypatch.setenv(junitsummary.CHECK_SHA_ENV, HEAD)

    # act
    rc = junitsummary.summary()

    # assert
    assert rc == 1
    assert [run["name"] for run in standin["check_runs"]] == ["unit"]
    assert "no check run for `system`: NO VERDICT - no report at build/reports/system.xml" in "".join(capsys.readouterr())


def test_a_check_run_github_refuses_is_red_and_names_the_refusal(monkeypatch, tmp_path, capsys, standin):
    """A token without `checks: write` (a fork's pull request, a job without the scope): the verdict did not reach
    the pull request, and this exit code is the only thing that can say so."""
    # arrange
    _product(monkeypatch, tmp_path, PYTEST_GATES)
    _real_junit(tmp_path, "unit.xml", GREEN)
    _real_junit(tmp_path, "system.xml", GREEN)
    monkeypatch.setenv(junitsummary.CHECK_SHA_ENV, HEAD)
    standin["fail"][("POST", "/repos/o/n/check-runs")] = 403

    # act
    rc = junitsummary.summary()

    # assert
    assert rc == 1
    out = "".join(capsys.readouterr())
    assert "the check run of `unit` was not written: GitHub refused the check run 'unit'" in out
    assert "HTTP 403, forced 403" in out


def test_a_repository_that_cannot_be_asked_is_red(monkeypatch, tmp_path, capsys, standin):
    # arrange
    _product(monkeypatch, tmp_path, PYTEST_GATES)
    _real_junit(tmp_path, "unit.xml", GREEN)
    _real_junit(tmp_path, "system.xml", GREEN)
    monkeypatch.setenv(junitsummary.CHECK_SHA_ENV, HEAD)
    standin["repo"] = None

    # act
    rc = junitsummary.summary()

    # assert
    assert rc == 1
    assert standin["check_runs"] == []
    assert "no check run was written, the repository could not be asked" in "".join(capsys.readouterr())


@pytest.mark.parametrize("filtered", [False, True])
def test_without_the_commit_or_on_a_filtered_run_no_check_run_is_written_and_the_log_says_why(
        monkeypatch, tmp_path, capsys, standin, filtered):
    """A workstation, a hand-written workflow that did not ask, a partial run: nothing is asked of GitHub."""
    # arrange
    _product(monkeypatch, tmp_path, PYTEST_GATES)
    suffix = "-filtered" if filtered else ""
    _real_junit(tmp_path, f"unit{suffix}.xml", GREEN)
    _real_junit(tmp_path, f"system{suffix}.xml", GREEN)
    if filtered:
        monkeypatch.setenv(junitsummary.CHECK_SHA_ENV, HEAD)

    # act
    rc = junitsummary.summary(filtered=filtered)

    # assert
    assert rc == 0
    assert standin["requests"] == []
    why = "a filtered run is partial" if filtered else f"{junitsummary.CHECK_SHA_ENV} is not set"
    assert f"no check run written: {why}" in capsys.readouterr().out


def test_a_list_past_githubs_limit_is_cut_visibly():
    suite = junitsummary.Suite("unit", junitsummary.FAILED, failed=[f"t::case_{n:06d}_" + "x" * 80 for n in range(900)])

    title, said, text = junitsummary._check_output(suite)

    assert len(text) <= junitsummary.TEXT_MAX
    assert text.endswith("the whole list is in the step's log and failures.txt\n")
    assert title.startswith("FAILED - 900 failed")


def test_a_gate_this_task_cannot_read_gets_no_check_run_and_the_log_says_so(monkeypatch, tmp_path, capsys, standin):
    """NOT READ is not a verdict: an `impl` gate without `results_from` leaves nothing to rule on, so no check run."""
    # arrange
    _product(monkeypatch, tmp_path, PYTEST_GATES + '- name: ui\n  impl: "simplon.test_impls:nullary"\n')
    _real_junit(tmp_path, "unit.xml", GREEN)
    _real_junit(tmp_path, "system.xml", GREEN)
    monkeypatch.setenv(junitsummary.CHECK_SHA_ENV, HEAD)

    # act
    rc = junitsummary.summary()

    # assert
    assert rc == 0
    assert [run["name"] for run in standin["check_runs"]] == ["unit", "system"]
    assert "no check run for `ui`: NOT READ - an 'impl' gate without 'results_from' leaves no junit" in "".join(
        capsys.readouterr())


# --- the gate's own record, the second witness beside the XML (si#1165) ------------------------------------
#
# The XML alone says PASSED for a pytest that ran every test green and exited red: 6, one warning over
# `--max-warnings 0`. Measured before the fix with the real gate: `== unit: PASSED`, `overall: PASSED`, and a
# check run `unit` with conclusion `success` beside a gate step that exited 6. These run the REAL gate
# (`testrun.assess_gate` over a real pytest), so the record and the XML come from where they come in a run.

WARNS = '''
import warnings


def test_warns():
    warnings.warn("si1165")
'''


def _gated(monkeypatch, tmp_path, source: str, extra: list[str]) -> int:
    """Run the `unit` gate of `PYTEST_GATES` for real over `source`; the gate's rc. Off the machine only the
    venv and the keep-awake window are stubbed, and `--alluredir`, which needs allure-pytest in that venv."""
    from simplon.tasks import testrun
    suite = tmp_path / "suite"
    suite.mkdir(exist_ok=True)
    (suite / "test_it.py").write_text(source, encoding="utf-8")
    monkeypatch.setattr(testrun, "keep_awake", __import__("contextlib").nullcontext)
    monkeypatch.setattr(testrun.pyvenv, "venv_python_pip", lambda d: (sys.executable, "pip"))
    monkeypatch.setattr(testrun.allure, "integration_pytest_argv",
                        lambda py, results, junit, more: [py, "-m", "pytest", "-p", "no:cacheprovider",
                                                          f"--junit-xml={junit}", *more])
    monkeypatch.delenv("PYTEST_ADDOPTS", raising=False)
    cfg = testrun.config()
    return testrun.run_gate(cfg.gate("unit"), cfg, extra, filtered=False)


UNIT_GATE = """\
- name: unit
  level: unit
  type: functional
  suite: suite
  junit: unit.xml
  results: clear
  args: true
"""


def test_a_gate_red_over_an_all_green_report_is_not_passed(monkeypatch, tmp_path, capsys, standin):
    # arrange: every test passes, and the session is red for its warnings
    _product(monkeypatch, tmp_path, UNIT_GATE)
    assert _gated(monkeypatch, tmp_path, WARNS, ["--max-warnings", "0"]) == 6
    monkeypatch.setenv(junitsummary.CHECK_SHA_ENV, HEAD)
    capsys.readouterr()

    # act
    rc = junitsummary.summary()

    # assert: red in the list, in the overall line and in the check run, and it says why
    out = _listed(capsys)
    assert "== unit: FAILED - 0 failed, 0 errors, 1 passed, 0 skipped (1 total) - the gate was red: failed (rc 6)" in out
    assert "== overall: FAILED (unit: the gate was red)" in out
    assert [(run["name"], run["conclusion"]) for run in standin["check_runs"]] == [("unit", "failure")]
    assert rc == 0, "a red gate is already a red step; this list adds the reason, as for a failed test"


def test_a_green_gate_over_a_green_report_stays_passed(monkeypatch, tmp_path, capsys):
    # arrange
    _product(monkeypatch, tmp_path, UNIT_GATE)
    assert _gated(monkeypatch, tmp_path, GREEN, []) == 0
    capsys.readouterr()

    # act
    rc = junitsummary.summary()

    # assert
    out = _listed(capsys)
    assert rc == 0 and out.endswith("== overall: PASSED\n")


def test_a_report_without_its_gates_record_is_no_verdict_and_red(monkeypatch, tmp_path, capsys, standin):
    # arrange: a JUnit file no gate of this kernel wrote a record beside - pytest run by hand, an older kernel,
    # or a gate that raised after pytest wrote it
    _product(monkeypatch, tmp_path, UNIT_GATE)
    _real_junit(tmp_path, "unit.xml", GREEN, record=False)
    monkeypatch.setenv(junitsummary.CHECK_SHA_ENV, HEAD)

    # act
    rc = junitsummary.summary()

    # assert: the XML is green and still not a verdict; no check run is published for it
    out = _listed(capsys)
    assert rc == 1
    assert f"== unit: NO VERDICT - {REPORTS}/unit.xml is there, but the gate's own record" in out
    assert standin["check_runs"] == []


def test_an_unreadable_gate_record_is_no_verdict_and_red(monkeypatch, tmp_path, capsys):
    # arrange
    _product(monkeypatch, tmp_path, UNIT_GATE)
    _real_junit(tmp_path, "unit.xml", GREEN)
    (tmp_path / REPORTS / "gate-verdict-unit.json").write_text("{not json", encoding="utf-8")

    # act
    rc = junitsummary.summary()

    # assert
    assert rc == 1
    assert "== unit: NO VERDICT - " in _listed(capsys)


def test_a_command_gate_red_over_its_green_results_from_junit_is_failed(monkeypatch, tmp_path, capsys):
    # arrange: the runner wrote a green case and returned 1, which only its record says
    _product(monkeypatch, tmp_path, COMMAND_GATES)
    (tmp_path / "build/test-results").mkdir(parents=True)
    (tmp_path / "build/test-results/ctest-junit.xml").write_text(CTEST_JUNIT, encoding="utf-8")
    _recorded(tmp_path, "unit", rc=1)

    # act
    junitsummary.summary()

    # assert
    out = _listed(capsys)
    assert "== unit: FAILED - 0 failed, 0 errors, 1 passed, 0 skipped (1 total) - the gate was red: failed (rc 1)" in out
    assert "overall: PASSED" not in out


# --- si#1462: a derived workflow says which suites its job runs ---------------------------------------------------------


def test_a_suite_the_job_does_not_run_is_named_and_not_red(monkeypatch, tmp_path, capsys, standin):
    # arrange: the lab workflow runs `system`
    _product(monkeypatch, tmp_path, PYTEST_GATES)
    _real_junit(tmp_path, "unit.xml", GREEN)
    monkeypatch.setenv(runreport.HERE_ENV, json.dumps(["unit"]))

    # act
    rc = junitsummary.summary()

    # assert
    out = _listed(capsys)
    assert rc == 0 and "== unit: PASSED" in out
    assert "== system: NOT IN THIS JOB - this job does not run it" in out
    assert out.endswith("== overall: PASSED; NOT IN THIS JOB (system)\n")


def test_a_suite_the_job_runs_and_that_left_nothing_stays_red(monkeypatch, tmp_path, capsys):
    _product(monkeypatch, tmp_path, PYTEST_GATES)
    _real_junit(tmp_path, "unit.xml", GREEN)
    monkeypatch.setenv(runreport.HERE_ENV, json.dumps(["unit", "system"]))
    assert junitsummary.summary() == 1
    assert "== overall: NO VERDICT (system)\n" in _listed(capsys)


@pytest.mark.parametrize("left, rc, said", [
    ("report and record", 0, "== system: FAILED - 1 failed"),
    ("report alone", 1, "== system: NO VERDICT - build/reports/system.xml is there, but the gate's own record"),
    ("record alone", 1, "== system: NO VERDICT - no report at build/reports/system.xml"),
])
def test_what_a_suite_left_is_read_also_where_the_job_was_not_to_run_it(monkeypatch, tmp_path, capsys, left, rc, said):
    """The list says which suites the job runs, and never makes one greener that did run."""
    _product(monkeypatch, tmp_path, PYTEST_GATES)
    _real_junit(tmp_path, "unit.xml", GREEN)
    if left == "record alone":
        _recorded(tmp_path, "system")
    else:
        _real_junit(tmp_path, "system.xml", MIXED, record=left == "report and record")
    monkeypatch.setenv(runreport.HERE_ENV, json.dumps(["unit"]))
    assert junitsummary.summary() == rc
    assert said in _listed(capsys)


def test_a_command_gate_the_job_does_not_run_is_named_too(monkeypatch, tmp_path, capsys):
    _product(monkeypatch, tmp_path, """\
- { name: ui, command: "test ui", results_from: build/ui, results: clear, level: system, type: functional }
""")
    monkeypatch.setenv(runreport.HERE_ENV, "[]")
    assert junitsummary.summary() == 0
    assert _listed(capsys).endswith("== overall: NOT IN THIS JOB (ui)\n")


def test_a_suite_the_job_does_not_run_gets_no_check_run(monkeypatch, tmp_path, capsys, standin):
    # arrange: the workflow that runs it writes its check run
    _product(monkeypatch, tmp_path, PYTEST_GATES)
    _real_junit(tmp_path, "unit.xml", GREEN)
    monkeypatch.setenv(runreport.HERE_ENV, json.dumps(["unit"]))
    monkeypatch.setenv(junitsummary.CHECK_SHA_ENV, "a" * 40)

    # act
    rc = junitsummary.summary()

    # assert
    assert rc == 0 and "no check run for `system`: NOT IN THIS JOB" in "".join(capsys.readouterr())
