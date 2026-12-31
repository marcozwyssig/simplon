"""`deploy:compose` (si#1019): the refusals before anything runs, the reading of `docker inspect`, and the
derivation of a gate whose members bring the stack up, run the suite and always take the stack down.

The daemon half is `test_composestack_e2e.py`."""
from __future__ import annotations

import textwrap
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

from simplon.kernel.run import Result
from simplon.manifest import catalogue, context
from simplon.manifest import load as manifest_mod
from simplon.manifest.context import TaskRefused
from simplon.tasks import cipipeline, composestack, workflowgen

CTX = SimpleNamespace(command_path="democtl deploy testlab-up")


def _product(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "democtl.yaml").write_text("product: democtl\nwords: 2\n")
    (tmp_path / "compose.yaml").write_text("services: {}\n")
    monkeypatch.setattr(context, "_current", context.ProductContext("democtl", tmp_path, tmp_path / "democtl.yaml"))


@pytest.mark.parametrize("action, file, fragment", [
    (None, "compose.yaml", "no `action:`"),
    ("restart", "compose.yaml", "`action: restart`"),
    ("up", None, "no `file:`"),
    ("down", "missing.yaml", "the compose file missing.yaml is not there"),
])
def test_a_body_without_its_bindings_is_refused_before_docker_is_asked(tmp_path, monkeypatch, action, file,
                                                                       fragment):
    # arrange
    _product(tmp_path, monkeypatch)
    asked: list[list[str]] = []
    monkeypatch.setattr(composestack, "run", lambda argv, **_: asked.append(argv) or Result(0, "", ""))

    # act
    with pytest.raises(TaskRefused) as refused:
        composestack.compose(CTX, action=action, file=file)

    # assert
    assert fragment in str(refused.value)
    assert str(refused.value).startswith("democtl deploy testlab-up: ")
    assert asked == [], "nothing may run before the bindings are whole"


@pytest.mark.parametrize("route, fragment", [("inside", "DELIVERY_ROUTE=venv"), ("", "")])
def test_a_docker_without_compose_is_refused_by_the_probe(tmp_path, monkeypatch, route, fragment):
    # arrange: the kernel image's static docker CLI answers this way (no compose plugin)
    _product(tmp_path, monkeypatch)
    asked: list[list[str]] = []

    def fake(argv, **_):
        asked.append(argv)
        return Result(1, "", "docker: unknown command: docker compose")

    monkeypatch.setattr(composestack, "run", fake)
    if route:
        monkeypatch.setenv("DELIVERY_ROUTE", route)
    else:
        monkeypatch.delenv("DELIVERY_ROUTE", raising=False)

    # act
    with pytest.raises(TaskRefused) as refused:
        composestack.compose(CTX, action="up", file="compose.yaml")

    # assert
    said = str(refused.value)
    assert "`docker compose version` did not answer (docker: unknown command: docker compose)" in said
    assert (fragment in said) if fragment else "DELIVERY_ROUTE" not in said
    assert asked == [["docker", "compose", "version"]], "nothing past the probe may run"


def _inspected(name: str, *, status: str = "running", exit_code: int = 0, oom: bool = False, health: str = "",
               restarts: int = 0) -> dict:
    state: dict = {"Status": status, "ExitCode": exit_code, "OOMKilled": oom}
    if health:
        state["Health"] = {"Status": health}
    return {"Name": f"/{name}", "State": state, "RestartCount": restarts}


@pytest.mark.parametrize("entry, trouble", [
    (_inspected("a"), ""),
    (_inspected("a", health="healthy"), ""),
    (_inspected("a", status="exited", exit_code=0), ""),
    (_inspected("a", status="exited", exit_code=137, oom=True), "OOMKilled"),
    (_inspected("a", status="exited", exit_code=137), "killed (SIGKILL), OOMKilled not set"),
    (_inspected("a", status="exited", exit_code=1), "exited 1"),
    (_inspected("a", health="unhealthy"), "unhealthy"),
    (_inspected("a", status="restarting"), "restarting"),
    (_inspected("a", restarts=2), "restarted 2 times"),
])
def test_a_container_is_in_trouble_only_when_it_is_not_running_as_it_should(entry, trouble):
    (container,) = composestack.containers_of([entry])
    assert container.name == "a"
    assert container.trouble == trouble


def test_a_document_that_is_not_a_list_is_no_reading_not_no_container():
    assert composestack.containers_of({"message": "no such object"}) is None


def test_an_unreadable_inspect_is_said_as_such_never_as_a_healthy_stack(monkeypatch, capsys):
    # arrange: compose lists a container, and `docker inspect` answers with a document that is not a list
    def fake(argv, **_):
        if argv[-3:] == ["ps", "-a", "-q"]:
            return Result(0, "abc123\n", "")
        return Result(0, '{"message": "no such object"}', "")

    monkeypatch.setattr(composestack, "run", fake)

    # act
    found = composestack.diagnose(["docker", "compose", "-f", "c.yaml"], "c.yaml", "deploy:compose")

    # assert: no verdict, said as one; never "all 0 running as they should"
    said = capsys.readouterr()
    assert found is None
    assert "could not inspect" in said.out + said.err
    assert "running as they should" not in said.out + said.err


# --- the derivation: agile-cockpit's nightly, shaped as a gate ------------------------------------------

#: agile-cockpit's nightly (3feb2091 `systemtests-nightly.yml`), as kernel data: the stack up, the system
#: suite, the report and the always-run teardown, members of one gate with a cadence and the 75 minutes.
_NIGHTLY = """
product: democtl
words: 2
commands:
  ship: { impl: "simplon.test_impls:nullary", help: "Ship." }
suites:
  reports: tests/reports
  runs:
    - { name: system, level: system, suite: tests, results: clear, junit: system.xml }
cd:
  deploy:
    tasks:
      testlab-up:
        command: "deploy:compose"
        with: { action: up, file: deploy/testlab/compose.yaml }
      testlab-down:
        command: "deploy:compose"
        with: { action: down, file: deploy/testlab/compose.yaml }
        after_all: true
ci:
  test:
    tasks:
      unit: { command: ship, level: unit, type: functional, unattended: true }
      system: { command: "test:suite", type: functional, with: { name: system } }
      report: { command: "test:report" }
      nightly:
        depends_on: [testlab-up, system, report, testlab-down]
        help: "Nightly."
        ci: { gate: { label: systemtests }, cadence: nightly, timeout_minutes: 75 }
"""


def _rendered(text: str) -> dict[str, dict]:
    loaded = manifest_mod.load(text, catalogue=catalogue.load(), manifest_path="democtl.yaml")
    out = {}
    data = yaml.safe_load(text)
    for wf in cipipeline.workflows(loaded, data, product="democtl"):
        # `environments`: a step in an env-first group reads the manifest's estates, else from the registered product
        out[wf.path] = yaml.safe_load(workflowgen.render(wf, manifest=loaded, product="democtl",
                                                         source="democtl.yaml", environments=data, artifacts={},
                                                         reports="tests/reports"))
    return out


def test_the_nightly_gate_brings_the_stack_up_runs_the_suite_and_always_takes_it_down():
    # act
    files = _rendered(_NIGHTLY)

    # assert
    nightly = files[".github/workflows/ci-test-nightly.yml"]
    job = nightly["jobs"]["test-nightly"]
    steps = [step for step in job["steps"] if "run" in step and "./democtl.sh" in step["run"]]
    runs = [step["run"].removeprefix("exec ./democtl.sh ") for step in steps]
    assert runs == ["deploy testlab-up", "test system", "test report", "deploy testlab-down"]
    up, system, report, down = steps
    assert "if" not in up and up["id"], "up prepares: it carries an id and runs first"
    assert f"steps.{up['id']}.outcome == 'success'" in system["if"], "the suite waits for the stack"
    assert down["if"] == "${{ always() && steps.prepare_checkout.outcome == 'success' }}", "the teardown runs after a red suite too"
    assert job["timeout-minutes"] == 75
    # `on:` reads as True in YAML 1.1
    assert [cron["cron"] for cron in nightly[True]["schedule"]] == [cipipeline.NIGHTLY_CRON]
    ci = textwrap.dedent(str(files[".github/workflows/ci.yml"]))
    assert "testlab" not in ci and "test system" not in ci, "the stack and its suite stay out of the push run"
