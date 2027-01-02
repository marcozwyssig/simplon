"""The `test report` the kernel places in a product with a test, and what it makes of a derived workflow (si#450)."""
from __future__ import annotations

import json
import textwrap

import pytest
import yaml

from simplon.manifest import artifactsection, catalogue, load as manifest_mod
from simplon.tasks import cipipeline, runreport, workflowgen

HEAD = """\
words: 2
commands:
  ship: { impl: "simplon.test_impls:nullary", help: "Ship.", unattended: true }
"""
ONE = """\
ci:
  build:
    tasks:
      app: { command: ship }
  test:
    tasks:
      price: { command: ship, level: unit, type: functional }
"""


def _load(body: str):
    return manifest_mod.load(HEAD + textwrap.dedent(body), catalogue=catalogue.load(), manifest_path="demo.yaml")


def _workflows(body: str) -> dict[str, dict]:
    data = yaml.safe_load(HEAD + textwrap.dedent(body))
    loaded = _load(body)
    return {each.key: yaml.safe_load(workflowgen.render(each, manifest=loaded, product="demo", source="demo.yaml",
                                                    artifacts=artifactsection.declared(data)))["jobs"]
            for each in cipipeline.workflows(loaded, data, product="demo")}


def _runs(job: dict) -> list[str]:
    return [str(step["run"]).removeprefix("exec ./demo.sh ") for step in job["steps"] if "./demo.sh " in str(step.get("run"))]


def _of_report(loaded) -> list[str]:
    return [f"{group} {name}" for group, members in loaded.tasks.items() for name, spec in members.items()
            if getattr(spec, "command", "") == "test:report"]


# --- which product has it ------------------------------------------------------------------------------------------------


def test_a_product_with_a_test_has_the_report_and_its_red_decides_nothing():
    loaded = _load(ONE)
    assert _of_report(loaded) == ["test report"] and loaded.tasks["test"]["report"].advisory is True


@pytest.mark.parametrize("tests", ["", "  test:\n    tasks:\n      failures: { command: \"test:failures\" }\n"],
                         ids=["no test group", "only a report about tests"])
def test_a_product_without_a_test_does_not_have_it(tests):
    assert _of_report(_load("ci:\n  build:\n    tasks:\n      app: { command: ship }\n" + tests)) == []


@pytest.mark.parametrize("body", [
    "ci:\n  build:\n    tasks:\n      unit: { command: ship, level: unit, type: functional }\n",
    "ci:\n  build:\n    tasks:\n      lint: { command: ship, level: unit, type: maintainability }\n",
], ids=["build unit", "a level says it is a test"])
def test_a_test_outside_the_test_group_is_one_too(body):
    assert _of_report(_load(body)) == ["test report"]


def test_a_product_that_places_the_command_keeps_its_word_and_its_verdict():
    loaded = _load(ONE + '      archive: { command: "test:report" }\n')
    assert _of_report(loaded) == ["test archive"] and loaded.tasks["test"]["archive"].advisory is False


def test_a_task_of_that_name_that_does_something_else_keeps_the_name():
    loaded = _load(ONE + "      report: { command: ship, level: system, type: functional }\n")
    assert loaded.tasks["test"]["report"].command == "ship"


def test_a_product_may_say_more_about_it_without_naming_the_command():
    loaded = _load(ONE + '      report: { ci: { skip: "read elsewhere" } }\n')
    assert _of_report(loaded) == ["test report"] and cipipeline.reporter(loaded) is None


# --- the workflows -------------------------------------------------------------------------------------------------------


def test_one_job_ends_with_the_report_and_is_told_what_runs_in_it():
    # act
    job = _workflows(ONE)["ci"]["ci"]

    # assert
    assert _runs(job)[-4:] == ["build app", "test layout", "test price", "test report"]
    step = next(step for step in job["steps"] if "test report" in str(step.get("run")))
    assert step["continue-on-error"] is True and step["if"] == "${{ always() && steps.prepare_checkout.outcome == 'success' }}"
    assert json.loads(step["env"]["DELIVERY_TEST_HERE"]) == ["test-price"]
    upload = next(step for step in job["steps"] if step.get("id") == "upload_report")
    assert upload["with"]["path"] == "build/reports/*.html"
    lost = next(step for step in job["steps"] if step.get("env", {}).get("ARCHIVE") == "allure-report")
    assert lost["env"]["NEEDED"] == ""


def test_a_report_the_product_asked_for_is_red_when_it_is_missing():
    job = _workflows(ONE + '      report: { command: "test:report" }\n')["ci"]["ci"]
    step = next(step for step in job["steps"] if "test report" in str(step.get("run")))
    lost = next(step for step in job["steps"] if step.get("env", {}).get("ARCHIVE") == "allure-report")
    assert "continue-on-error" not in step and lost["env"]["NEEDED"] == "build/reports/allure-*.html"


def test_several_jobs_hand_their_results_to_a_last_one():
    # act
    jobs = _workflows(ONE.replace("price: { command: ship,", "price: { command: ship, ci: { python: ['3.12'] },"))["ci"]

    # assert
    assert _runs(jobs["test-report"])[-1] == "test report" and "test report" not in _runs(jobs["ci"])
    assert set(jobs["test-report"]["needs"]) == set(jobs) - {"test-report"}


def test_the_last_job_has_a_time_limit_which_a_longer_one_of_the_products_raises():
    several = ONE.replace("price: { command: ship,", "price: { command: ship, ci: { python: ['3.12'] },")
    asked = several + '      report: { command: "test:report", ci: { timeout_minutes: 45 } }\n'
    assert [_workflows(text)["ci"]["test-report"]["timeout-minutes"] for text in (several, asked)] == [20, 45]


def test_the_report_of_a_check_in_is_kept_two_weeks_and_every_other_one_longer():
    body = ONE + "      shop: { command: ship, level: system, type: functional, ci: { cadence: nightly } }"
    kept = {key: step["with"]["retention-days"] for key, jobs in _workflows(body + RELEASE).items() for job in jobs.values()
            for step in job["steps"] if step.get("id") == "upload_report"}
    assert kept == {"ci": 14, "ci-nightly": 90, "release": 90}


def test_a_test_knows_whether_its_red_decides_anything():
    loaded = _load(ONE + "      shop: { command: ship, level: system, type: functional, advisory: true }\n")
    assert {entry.heading: entry.advisory for entry in runreport.entries(loaded, None)} == {"price": False, "shop": True}


@pytest.mark.parametrize("second, said", [("true", True), ("false", False)])
def test_a_suite_is_advisory_when_every_task_that_runs_it_is(second, said):
    body = f"""\
suites:
  runs: [{{ name: app, suite: t, level: unit, type: functional, junit: j.xml, results: clear }}]
ci:
  test:
    tasks:
      app: {{ command: "test:suite", advisory: true }}
      again: {{ command: "test:suite", with: {{ name: app }}, advisory: {second} }}
"""
    data = yaml.safe_load(HEAD + body)
    assert [entry.advisory for entry in runreport.entries(_load(body), runreport.suites_of(data))] == [said]


def test_a_nightly_of_its_own_ends_with_its_own_report():
    # arrange: ci.yml runs `price`, the nightly file runs `shop`
    body = ONE + "      shop: { command: ship, level: system, type: functional, ci: { cadence: nightly } }\n"

    # act
    said = {key: next(json.loads(step["env"]["DELIVERY_TEST_HERE"]) for job in jobs.values() for step in job["steps"]
                      if "test report" in str(step.get("run"))) for key, jobs in _workflows(body).items()}

    # assert
    assert said == {"ci": ["test-price"], "ci-nightly": ["test-shop"]}


def test_an_aggregate_with_a_schedule_need_not_name_the_report():
    # act
    jobs = _workflows(ONE + "      shop: { command: ship, level: system, type: functional }\n"
                            "      night: { depends_on: [shop], help: \"Night.\", ci: { cadence: nightly } }\n")

    # assert
    assert _runs(jobs["ci-test-night"]["test-night"])[-2:] == ["test shop", "test report"]


def test_a_workflow_that_runs_no_test_has_no_report():
    # act: the one test is the nightly's
    jobs = _workflows(ONE.replace("price: { command: ship,", "price: { command: ship, ci: { cadence: nightly },"))

    # assert
    assert "test report" not in _runs(jobs["ci"]["ci"]) and "test report" in _runs(jobs["ci-nightly"]["ci"])


def test_a_product_may_keep_it_out_of_ci():
    assert "test report" not in str(_workflows(ONE + '      report: { ci: { skip: "read elsewhere" } }\n')["ci"])


def test_a_group_a_product_derives_into_its_own_job_does_not_get_it():
    """There it would stand among the tests, and a red one before it would leave it out."""
    derived = workflowgen.derive(_load(ONE), ["test"], where="w")
    assert [step.command for step in derived.steps] == ["test layout", "test price"]


RELEASE = """
      wheel: { command: ship, level: component, type: portability }
  release:
    tasks:
      check: { command: "release:check" }
      tag: { command: "release:tag", produces: { tag: tag } }
      all: { depends_on: [check, test wheel, tag], passes: [tag], stop_on_failure: true, help: "The release.", produces: { release: release } }
artifacts:
  tag: { kind: tag }
  release: { kind: release }
"""


def test_a_release_that_runs_a_test_ends_with_its_report():
    # act
    job = _workflows(ONE.rstrip("\n") + RELEASE)["release"]["release"]

    # assert
    assert _runs(job)[-1] == "test report" and json.loads(job["env"]["DELIVERY_TEST_HERE"]) == ["test-wheel"]
    assert next(step for step in job["steps"] if "test report" in str(step.get("run")))["continue-on-error"] is True


def test_the_report_a_product_asked_for_can_stop_its_release():
    text = ONE + '      report: { command: "test:report" }' + RELEASE.replace("test wheel, ", "test wheel, test report, ")
    job = _workflows(text)["release"]["release"]
    assert "continue-on-error" not in next(step for step in job["steps"] if "test report" in str(step.get("run")))


def test_a_release_that_runs_none_says_nothing_of_a_report():
    text = str(_workflows(ONE.rstrip("\n") + RELEASE.replace("test wheel, ", ""))["release"])
    assert "test report" not in text and "DELIVERY_TEST_HERE" not in text


def test_the_last_job_of_a_release_stops_nothing_where_nobody_asked_for_the_report():
    from test_release_native_platforms import REPORTED, _jobs
    unasked = REPORTED.replace("test report, ", "").replace('      report: { command: "test:report" }\n', "")
    assert _jobs(unasked)["test-report"]["continue-on-error"] is True
    assert "continue-on-error" not in _jobs(REPORTED)["test-report"]


def test_the_failure_list_of_a_release_is_told_which_suites_its_job_runs():
    """si#1462: `lab` is the nightly's, so its missing report is no red of the release."""
    text = """suites:
  runs:
    - { name: wheel, suite: t, level: component, type: portability, junit: wheel.xml, results: clear }
    - { name: lab, suite: l, level: system, type: functional, junit: lab.xml }
""" + ONE + """      lab: { command: "test:suite", ci: { cadence: nightly } }
      failures: { command: "test:failures" }
""" + RELEASE.lstrip("\n").replace("{ command: ship, level: component, type: portability }", '{ command: "test:suite" }').replace(
        "test wheel, ", "test wheel, test failures, ")
    said = {key: json.loads(step["env"]["DELIVERY_TEST_HERE"]) for key, jobs in _workflows(text).items()
            for job in jobs.values() for step in job["steps"] if "test failures" in str(step.get("run"))}
    assert said["release"] == ["wheel"] and said["ci"] == ["wheel"]
