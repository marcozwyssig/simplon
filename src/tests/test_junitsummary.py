"""si#679: `test:failures` lists the failing tests per suite from the junit every gate in `suites:` left,
says NO VERDICT for a suite with no report and is red only then.

The junit the pytest gates read here is WRITTEN BY PYTEST (`_real_junit`), not typed: a hand-written file
would confirm exactly the shape its author believed pytest writes, and the xfail and skip-reason branches
are the ones where that belief is easiest to get wrong. The ctest file is ctest's real output, borrowed
from `test_suites_results_from`, where it was measured.

AAA throughout.
"""
import importlib.util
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
from simplon.manifest.context import ProductContext
from simplon.tasks import junitsummary, taskgen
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


def _real_junit(tmp_path, name: str, source: str) -> None:
    """Run pytest over `source` and leave its junit at `<reports>/<name>`, as a pytest gate would."""
    suite = tmp_path / "suite"
    suite.mkdir(exist_ok=True)
    (suite / "test_it.py").write_text(source.format(mark=junitsummary.NOT_STARTED), encoding="utf-8")
    (tmp_path / REPORTS).mkdir(parents=True, exist_ok=True)
    subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", str(suite / "test_it.py"),
                    f"--junit-xml={tmp_path / REPORTS / name}"], cwd=suite, capture_output=True, check=False)
    assert (tmp_path / REPORTS / name).is_file()


def _product(monkeypatch, tmp_path, gates: str):
    (tmp_path / "demo.yaml").write_text(
        f"suites:\n  reports: {REPORTS}\n  gates:\n{textwrap.indent(gates, '    ')}", encoding="utf-8")
    monkeypatch.setattr(context, "_current", ProductContext("demo", tmp_path, tmp_path / "demo.yaml"))
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)


def _listed(capsys) -> str:
    """What the task printed as the list, without the log line naming where it was written."""
    return "".join(line for line in capsys.readouterr().out.splitlines(keepends=True)
                   if "failure list written to" not in line)


PYTEST_GATES = """\
- name: unit
  suite: suite
  junit: unit.xml
  results: clear
- name: system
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
        "ci:\n  test:\n    commands:\n"
        "      failures: { task: \"test:failures\", with: { not_started: \"#1935: suite budget\" } }\n",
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
  command: build unit
  results: clear
  results_from: build/test-results
"""


def test_a_command_gates_results_from_junit_is_read(monkeypatch, tmp_path, capsys):
    # arrange
    _product(monkeypatch, tmp_path, COMMAND_GATES)
    (tmp_path / "build/test-results").mkdir(parents=True)
    (tmp_path / "build/test-results/ctest-junit.xml").write_text(CTEST_JUNIT, encoding="utf-8")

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
    # arrange: nothing here is missing, there is only nothing this task reads. Red would fail every run of
    # such a product for a reason it cannot fix (a .NET product whose gates write TRX); PASSED would claim
    # what was never read.
    _product(monkeypatch, tmp_path, """\
- name: unit
  impl: "simplon.test_impls:ok"
  results: clear
""")

    # act
    rc = junitsummary.summary()

    # assert
    out = _listed(capsys)
    assert rc == 0
    assert "== unit: NOT READ - an 'impl' gate without 'results_from' leaves no junit" in out
    assert out.endswith("== overall: NOT READ (no gate in 'suites:' left a junit report this task reads)\n")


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
        "== overall: NOT READ (no gate in 'suites:' left a junit report this task reads)\n")


def test_a_missing_pytest_junit_beside_an_unread_gate_stays_no_verdict(monkeypatch, tmp_path, capsys):
    # arrange: the unread gate must not excuse the pytest gate whose declared junit is not there
    _product(monkeypatch, tmp_path, COMMAND_GATES + """\
- name: system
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
    assert catalogue_mod.load().tasks["test:failures"]["after_all"] is True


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
