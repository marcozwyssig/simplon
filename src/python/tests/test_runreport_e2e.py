"""The one report of si#1368 rendered by the pinned allure: that it groups by level is allure's doing, so only allure can
say it. What goes into it is `test_runreport.py`'s subject."""
from __future__ import annotations

import json
import textwrap

import pytest

from conftest import docker_is_usable
from simplon.manifest import context, testlevels
from simplon.manifest.context import ProductContext
from simplon.tasks import runreport
from test_suites_results_from_e2e import _archive, _embedded

pytestmark = pytest.mark.skipif(not docker_is_usable(), reason="no docker daemon here to render in")

MANIFEST = textwrap.dedent("""\
    product: demo
    words: 2
    layout: { template: 1 }
    suites:
      runs:
        - { name: system, level: system, type: functional, suite: tests/system, results: clear, junit: system.xml }
        - { name: acceptance, level: acceptance, type: functional, suite: tests/acceptance, junit: acceptance.xml }
    ci:
      test:
        tasks:
          unit: { command: "toolchain:run", level: unit, type: functional, with: { image: "x:1", argv: [any] } }
    """)

TRX = ('<TestRun xmlns="http://microsoft.com/schemas/VisualStudio/TeamTest/2010"><Results><UnitTestResult executionId="1" testId="1" '
       'testName="T.Net" outcome="Passed" startTime="2026-01-01T00:00:00Z" endTime="2026-01-01T00:00:01Z"/></Results>'
       '<TestDefinitions><UnitTest name="T.Net" id="1"><Execution id="1"/><TestMethod className="T" name="Net"/>'
       '</UnitTest></TestDefinitions></TestRun>')


def test_the_rendered_report_has_one_group_per_level_and_names_what_did_not_run(monkeypatch, tmp_path):
    # arrange: JUnit from two classes, a TRX and a raw result with a parentSuite of its own; acceptance never ran
    (tmp_path / "demo.yaml").write_text(MANIFEST, encoding="utf-8")
    monkeypatch.setattr(context, "_current", ProductContext("demo", tmp_path, tmp_path / "demo.yaml"))
    monkeypatch.delenv(runreport.RUN_ENV, raising=False)
    monkeypatch.delenv(runreport.PLAN_ENV, raising=False)
    levels = tmp_path / "build/reports/levels"
    raw = {"uuid": "1", "historyId": "1", "name": "logs in", "status": "passed", "start": 1, "stop": 2,
           "labels": [{"name": "parentSuite", "value": "Mine"}, {"name": "suite", "value": "login"}]}
    for slug, name, files in (
            ("test-unit", "unit", {"TEST-a.xml": '<testsuite name="A"><testcase classname="A" name="x"/></testsuite>',
                                   "TEST-b.xml": '<testsuite name="B"><testcase classname="B" name="x"><failure/>'
                                                 '</testcase></testsuite>', "net.trx": TRX}),
            ("system", "system", {"1-result.json": json.dumps(raw)})):
        (levels / slug).mkdir(parents=True)
        for file, text in files.items():
            (levels / slug / file).write_text(text, encoding="utf-8")
        (levels / slug / runreport.RECORD).write_text(json.dumps(
            {"slug": slug, "heading": name, "state": "passed", "line": "passed", "cases": 1, "started": 1}))

    # act
    from simplon.tasks import testrun
    assert testrun.report_cmd() == 0

    # assert
    archive = _archive(tmp_path / "build/reports")
    groups = {item["name"]: item["statistic"] for item in _embedded(archive, "widgets/suites.json")["items"]}
    assert set(groups) == {"unit", "system", "acceptance: NOT RUN"}
    assert (groups["unit"]["total"], groups["unit"]["failed"]) == (3, 1)
    assert groups["system"]["passed"] == 1
    assert groups["acceptance: NOT RUN"]["skipped"] == 1
    said = {item["name"]: item["values"] for item in _embedded(archive, "widgets/environment.json")}
    assert said["test.acceptance"][0].startswith("NOT RUN") and said["level.component"]
    # si#450: the page in front names the five levels and links each test into the archive by the id it has there
    page = next((tmp_path / "build/reports").glob("tests-*.html")).read_text(encoding="utf-8")
    ids = {child["name"]: child["uid"] for child in _embedded(archive, "data/suites.json")["children"]}
    assert f'<a href="{archive.name}#suites/{ids["unit"]}">unit</a>' in page
    assert [level for level in testlevels.LEVELS if f">{level}</th>" in page] == list(testlevels.LEVELS)


def test_a_red_test_of_one_module_is_not_hidden_by_the_same_green_test_of_another(monkeypatch, tmp_path):
    # arrange: si#1373 - the same test in two modules, in each of the three formats, red in `core` alone
    (tmp_path / "demo.yaml").write_text(MANIFEST, encoding="utf-8")
    monkeypatch.setattr(context, "_current", ProductContext("demo", tmp_path, tmp_path / "demo.yaml"))
    monkeypatch.delenv(runreport.RUN_ENV, raising=False)
    monkeypatch.delenv(runreport.PLAN_ENV, raising=False)
    level = tmp_path / "build/reports/levels/test-unit"
    level.mkdir(parents=True)
    modules = {}
    for at, (module, red) in enumerate((("core", True), ("app", False))):
        raw = {"uuid": module, "historyId": "h", "name": "logs in", "status": "failed" if red else "passed",
               "start": 1 + at, "stop": 2 + at, "labels": []}
        for name, text in {
                f"{module}.xml": f'<testsuite name="A"><testcase classname="A" name="x">{"<failure/>" if red else ""}'
                                 '</testcase></testsuite>',
                f"{module}.trx": TRX.replace("Passed", "Failed") if red else TRX,
                f"{module}-result.json": json.dumps(raw)}.items():
            (level / name).write_text(text, encoding="utf-8")
            modules[name] = module
    (level / runreport.RECORD).write_text(json.dumps(
        {"slug": "test-unit", "heading": "unit", "state": "failed", "line": "failed (rc 1)", "cases": 6, "red": 3,
         "started": 1, "modules": modules}))

    # act
    from simplon.tasks import testrun
    assert testrun.report_cmd() == 0

    # assert
    items = _embedded(_archive(tmp_path / "build/reports"), "widgets/suites.json")["items"]
    (unit,) = [item["statistic"] for item in items if item["name"] == "unit"]
    assert (unit["total"], unit["failed"], unit["passed"]) == (6, 3, 3)


def test_the_report_on_a_release_is_the_one_allure_rendered_and_it_opens(monkeypatch, tmp_path):
    """si#1476: from the results of a release job to the asset, with the real renderer; GitHub is the stand-in."""
    import githubstandin
    from simplon.tasks import githubrelease, gitops, testrun

    # arrange: what the derived job has before its publish
    (tmp_path / "demo.yaml").write_text(MANIFEST, encoding="utf-8")
    monkeypatch.setattr(context, "_current", ProductContext("demo", tmp_path, tmp_path / "demo.yaml"))
    for name, value in ((runreport.RELEASE_ENV, "true"), (runreport.HERE_ENV, '["test-unit"]'), ("GITHUB_ACTIONS", "true"),
                        ("GITHUB_TOKEN", "fake-token-839"), ("GITHUB_REPOSITORY", githubstandin.REPO)):
        monkeypatch.setenv(name, value)
    monkeypatch.delenv(runreport.RUN_ENV, raising=False)
    monkeypatch.delenv(runreport.PLAN_ENV, raising=False)
    level = tmp_path / "build/reports/levels/test-unit"
    level.mkdir(parents=True)
    (level / "TEST-a.xml").write_text('<testsuite name="A"><testcase classname="A" name="x"/></testsuite>', encoding="utf-8")
    (level / runreport.RECORD).write_text(json.dumps(
        {"slug": "test-unit", "heading": "unit", "state": "passed", "line": "passed", "cases": 1, "started": 1}), encoding="utf-8")
    monkeypatch.setattr(gitops, "ROOT", tmp_path)
    monkeypatch.setattr(gitops, "remote_tag_commit", lambda name: "a" * 40)
    monkeypatch.setattr(gitops, "remote_tags", lambda: ["v1.0.0"])
    shared = githubstandin.state(repo={"full_name": githubstandin.REPO, "visibility": "private"})
    shared["releases"].append(githubstandin.release(7, "v1.0.0", draft=True))
    base, stop = githubstandin.serve(shared)
    monkeypatch.setenv("GITHUB_API_URL", base)

    # act
    try:
        assert testrun.report_cmd() == 0 and githubrelease.publish("v1.0.0") == 0
    finally:
        stop()

    # assert
    (asset,) = shared["assets"]
    got = tmp_path / "downloaded.html"
    got.write_bytes(shared["asset_bytes"][asset["id"]])
    groups = {item["name"]: item["statistic"] for item in _embedded(got, "widgets/suites.json")["items"]}
    assert asset["name"] == "allure-report-v1.0.0.html" and groups["unit"]["passed"] == 1
    assert list((tmp_path / "build/reports").glob("*.html")) == [], "the run's own report is another step's"
