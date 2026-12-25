"""Unit tests for simplon.tasks.layoutreport (si#936): the survey of a tree against the directory
template. A REPORT: it states what it finds and never refuses. AAA throughout, trees built in tmp_path."""
from simplon.manifest import context, layout
from simplon.manifest.context import ProductContext
from simplon.tasks import layoutreport


def _tree(root, *dirs):
    for d in dirs:
        (root / d).mkdir(parents=True, exist_ok=True)


def _undeclared(findings):
    return [f for f in findings if f.state == "undeclared"]


def test_a_conformant_tree_reports_only_conformant(tmp_path):
    """`src/<technology>/<project>` and the two suites need no declaration."""
    # arrange
    _tree(tmp_path, "src/java/netctl", "src/python/sidecar", "tests/acceptance", "tests/system")

    # act
    found = layoutreport.survey(tmp_path, layout.Layout(template=1), "build", "tests/reports")

    # assert
    assert {f.state for f in found} == {"conformant"}, f"unexpected findings: {found}"
    assert [f.path for f in found] == ["src/java/netctl", "src/python/sidecar"]


def test_netctl_today_declared_has_no_undeclared(tmp_path):
    """netctl's shape, declared path by path, leaves nothing undeclared."""
    # arrange
    _tree(tmp_path, "src/netctl/src/java/domain", "src/sidecar/src/python", "test/system",
          "src/netctl/test", "src/sidecar/test")
    lay = layout.declared({"layout": {
        "tests": "test",
        "projects": {"java/netctl": "src/netctl", "python/sidecar": "src/sidecar"},
        "project_tests": {"java/netctl": "src/netctl/test", "python/sidecar": "src/sidecar/test"}}})

    # act
    found = layoutreport.survey(tmp_path, lay, "build", "tests/reports")

    # assert
    assert _undeclared(found) == [], f"netctl's declared shape must be clean: {_undeclared(found)}"
    assert any(f.state == "declared" and f.path == "test" for f in found)


def test_an_undeclared_component_dir_is_reported(tmp_path):
    """A `src/<x>` that is neither a technology nor declared is the work left."""
    # arrange
    _tree(tmp_path, "src/netctl/src", "src/java/ok")

    # act
    found = layoutreport.survey(tmp_path, layout.Layout(), "build", "tests/reports")

    # assert
    assert [(f.path, f.state) for f in _undeclared(found)] == [("src/netctl", "undeclared")]


def test_a_parent_projects_value_covers_all_children(tmp_path):
    """A project declared at `src` covers every directory below it."""
    # arrange
    _tree(tmp_path, "src/a", "src/b/c")
    lay = layout.declared({"layout": {"projects": {"java/all": "src"}}})

    # act
    found = layoutreport.survey(tmp_path, lay, "build", "tests/reports")

    # assert
    assert _undeclared(found) == [], f"children of a declared parent are covered: {found}"


def test_a_tree_without_src_or_tests_reports_nothing(tmp_path):
    """docs/, deploy/, lib/ and root files are never inspected."""
    # arrange
    _tree(tmp_path, "docs/x", "deploy/y", "lib/z")
    (tmp_path / "README.md").write_text("x", encoding="utf-8")

    # act
    found = layoutreport.survey(tmp_path, layout.Layout(), "build", "tests/reports")

    # assert
    assert found == [], f"nothing is inspected outside src/ and the tests directory: {found}"


def test_a_declared_path_that_is_missing_is_reported(tmp_path):
    """A declaration pointing nowhere is flagged beside the declaration itself."""
    # arrange
    lay = layout.declared({"layout": {"projects": {"java/netctl": "src/gone"}}})

    # act
    found = layoutreport.survey(tmp_path, lay, "build", "tests/reports")

    # assert
    assert ("src/gone", "undeclared", "declared but missing") in found, f"got {found}"
    assert ("src/gone", "declared", "src/java/netctl") in found, f"got {found}"


def test_a_declared_output_that_is_not_built_yet_is_not_undeclared(tmp_path):
    """Build output legitimately does not exist in a fresh checkout; a missing source dir does not get that excuse."""
    # arrange
    _tree(tmp_path, "src/java/netctl")
    lay = layout.declared({"layout": {"outputs": {"java/netctl": "build/java/netctl"},
                                      "projects": {"python/x": "src/x"}}})

    # act
    found = layoutreport.survey(tmp_path, lay, "build", "tests/reports")

    # assert
    assert ("build/java/netctl", "declared", "not built yet") in found, f"got {found}"
    assert ("build/java/netctl", "undeclared", "declared but missing") not in found
    assert ("src/x", "undeclared", "declared but missing") in found, f"got {found}"


def test_a_project_tests_dir_at_src_is_accounted_for_once(tmp_path):
    """simplon's own shape until si#1366: `src/simplon` and `src/tests` are declared, so neither is also undeclared."""
    # arrange
    _tree(tmp_path, "src/simplon", "src/tests")
    lay = layout.declared({"layout": {"projects": {"python/simplon": "src/simplon"},
                                      "project_tests": {"python/simplon": "src/tests"}}})

    # act
    found = layoutreport.survey(tmp_path, lay, "build", "tests/reports")

    # assert
    assert _undeclared(found) == [], f"declared paths must not also be undeclared: {_undeclared(found)}"


def test_a_declared_reports_dir_in_the_tests_dir_is_declared(tmp_path):
    """netctl: `suites.reports: test/reports` under `tests: test` with the marker on."""
    # arrange
    _tree(tmp_path, "test/system", "test/reports")
    lay = layout.declared({"layout": {"template": 1, "tests": "test"}})

    # act
    found = layoutreport.survey(tmp_path, lay, "build", "test/reports")

    # assert
    assert _undeclared(found) == [], f"a declared reports dir is not a stray: {_undeclared(found)}"
    assert ("test/reports", "declared", "reports") in found, f"got {found}"


def test_a_stray_reports_dir_in_a_templated_product_is_undeclared(tmp_path):
    """The template writes reports to build/reports, so `tests/reports` there is leftover."""
    # arrange
    _tree(tmp_path, "tests/reports")

    # act
    found = layoutreport.survey(tmp_path, layout.Layout(template=1), "build", "build/reports")

    # assert
    assert [f.path for f in _undeclared(found)] == ["tests/reports"], f"got {found}"


def test_report_exits_zero_even_with_undeclared(monkeypatch, tmp_path, capsys):
    """It is a report: undeclared findings are printed and counted, never a failure."""
    # arrange
    _tree(tmp_path, "src/stray")
    ctx = ProductContext("sample", tmp_path, tmp_path / "sample.yaml")
    monkeypatch.setattr(context, "_current", ctx)
    monkeypatch.setattr(ProductContext, "manifest_data", lambda self: {})

    # act
    rc = layoutreport.report()

    # assert
    assert rc == 0
    assert "0 conformant, 0 declared, 1 undeclared" in capsys.readouterr().out


def _run_report(monkeypatch, tmp_path, data):
    ctx = ProductContext("sample", tmp_path, tmp_path / "sample.yaml")
    monkeypatch.setattr(context, "_current", ctx)
    monkeypatch.setattr(ProductContext, "manifest_data", lambda self: data)
    return layoutreport.report()


def test_report_without_suites_uses_the_templated_reports_default(monkeypatch, tmp_path, capsys):
    """No `suites:` section: a templated product's reports are `<output>/reports`, so `tests/reports` is a stray."""
    # arrange
    _tree(tmp_path, "tests/reports")

    # act
    rc = _run_report(monkeypatch, tmp_path, {"layout": {"template": 1}})

    # assert
    out = capsys.readouterr().out
    assert rc == 0
    assert "undeclared  tests/reports" in out, f"the stray must be reported: {out}"


def test_report_honours_an_explicit_suites_reports(monkeypatch, tmp_path, capsys):
    """A valid `suites.reports` is the reports dir the survey accepts."""
    # arrange
    _tree(tmp_path, "qa/out")
    data = {"layout": {"template": 1, "tests": "qa"},
            "suites": {"reports": "qa/out", "gates": [{"name": "unit", "suite": "x", "junit": "u.xml"}]}}

    # act
    rc = _run_report(monkeypatch, tmp_path, data)

    # assert
    out = capsys.readouterr().out
    assert rc == 0
    assert "declared    qa/out  (reports)" in out, f"qa/out must be declared: {out}"
    assert "undeclared" not in out.replace("0 undeclared", ""), out


def test_report_warns_on_malformed_suites_and_still_honours_the_explicit_reports(monkeypatch, tmp_path, capsys):
    """A malformed `suites:` is said out loud, not swallowed, and an explicit `reports` string still counts."""
    # arrange
    _tree(tmp_path, "qa/out")
    data = {"layout": {"template": 1, "tests": "qa"},
            "suites": {"reports": "qa/out", "gates": [{"name": "unit", "suite": "x"}]}}

    # act
    rc = _run_report(monkeypatch, tmp_path, data)

    # assert
    out = capsys.readouterr().out
    assert rc == 0, "a report exits 0 on a readable manifest"
    assert "junit" in out, f"the refusal text must be surfaced as a warning: {out}"
    assert "declared    qa/out  (reports)" in out, f"qa/out must still be honoured: {out}"
