"""si#1469: the rollout file simplon writes for a product, its steps run in order as the runner runs them, against a web
server that stands in for a Portainer and for the Docker behind it.

What it shows is what each step makes of an answer, and that nothing is deployed after a red one. It is no Portainer: how a
real one runs a container is `test_portainer_ops_e2e.py`. GitHub's side - `if:`, `env:`, `$GITHUB_OUTPUT` - is played by
`_job` below, for the few expressions this file has. AAA throughout.
"""
import json
import os
import re
import subprocess
import sys
import threading

import pytest
import yaml

import scaffolds
from conftest import docker_is_usable
from simplon.adapters import modelstart
from simplon.manifest import modelfiles
from simplon.tasks import launchers, workflowgen
from test_deliverymodel import _export
from test_environment_sites_e2e import Portainer, _Handler

MANIFEST = """product: depot
words: 2
artifacts:
  app: { kind: image, registry: registry.example.org/me, repository: depot }
deploy: { kind: server, source: { artifacts: app } }
carriers:
  box: { portainer: { url_from: BOX, endpoint: 1 } }
cd:
  default: test
  environments:
    test: { backend: portainer, carrier: box, stack: depot-test, compose: deploy/compose.yml, deploys: v1.5.0 }
    prod: { backend: portainer, carrier: box, stack: depot-prod, compose: deploy/compose.yml, required: [DEPOT_NAME] }
  deploy:
    tasks:
      up: { command: "deploy:up" }
      version: { command: "deploy:version" }
      snapshot: { command: "deploy:run", with: { service: app, argv: [backup] } }
support:
  tasks:
    workflows: { command: "support:workflows" }
workflows:
  rollout:
    exception: "started by hand"
    on: { workflow_dispatch: {} }
    runs-on: ubuntu-latest
    flow:
      - { to: test }
      - { to: prod, depends_on: [deploy snapshot] }
"""
COMPOSE = 'services: { app: { image: "registry.invalid/depot:${SIMPLON_VERSION:?}" } }\n'


class _Box(_Handler):
    """The stacks of `Portainer`, and as much of Docker as one one-off needs. `server.backup` is its exit code."""

    def _answer(self) -> None:
        path = self.path.partition("?")[0]
        docker = path.removeprefix("/api/endpoints/1/docker")
        if self.server.silent:
            self.close_connection = True
            return
        if path == "/api/stacks/7/file":
            said: object = {"StackFileContent": COMPOSE}
        elif docker == path:
            return super()._answer()
        else:
            self.rfile.read(int(self.headers.get("Content-Length") or 0))
            if docker == "/containers/create":
                self.server.oneoffs += 1
            said = {"/containers/create": {"Id": "c1"},
                    "/containers/c1/json": {"State": {"Running": False, "ExitCode": self.server.backup}}}.get(docker, {})
        body = b"" if docker.endswith("/logs") else json.dumps(said).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    do_GET = do_POST = do_PUT = do_DELETE = _answer


@pytest.fixture
def box():
    server = Portainer()
    server.RequestHandlerClass = _Box
    server.silent, server.backup, server.oneoffs = False, 0, 0
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server
    server.shutdown()
    server.server_close()


@pytest.fixture
def product(tmp_path, monkeypatch):
    monkeypatch.delenv("DELIVERY_ENVIRONMENT", raising=False)   # simplon's own, where its launcher runs this suite
    root = tmp_path / "product"
    (root / "deploy").mkdir(parents=True)
    (root / "deploy/compose.yml").write_text(COMPOSE)
    (root / "depot.yaml").write_text(MANIFEST)
    tools = tmp_path / "tools"
    tools.mkdir()
    (tools / "oras").write_text("#!/bin/sh\necho '{}'\n")       # every version is published
    (tools / "oras").chmod(0o755)
    (root / "depot.sh").write_text(f'#!/bin/sh\nexec "{sys.executable}" -m {launchers.KERNEL_ENTRY} "$@"\n')
    (root / "depot.sh").chmod(0o755)
    written = scaffolds.run(root, "depot", ["support", "workflows"])
    assert written.returncode == 0, written.stdout + written.stderr
    return root


def _job(product, name: str, box, version: str, **more: str):
    """The `run:` steps of one job of the written file, as the runner takes them: (what each step was, its rc, its text)."""
    job = yaml.safe_load((product / ".github/workflows/rollout.yml").read_text())["jobs"][name]
    held = {"vars.BOX_URL": f"http://127.0.0.1:{box.server_port}", "secrets.BOX_TOKEN": "token-of-the-test",
            "vars.DEPOT_NAME": "depot.example.org", "inputs.version": version, **more}
    output, summary = product.parent / "output", product.parent / "summary"
    output.write_text("")
    summary.write_text("")

    def value(expression: str) -> str:
        words = expression.strip()
        if words.endswith(" != ''"):
            return "true" if held.get(words.removesuffix(" != ''")) else "false"
        return held.get(words, "")

    ran = []
    for step in job["steps"]:
        condition = step.get("if", "")
        if "run" not in step or "runner.environment" in condition:      # the clean-up of a machine that outlives the job
            continue
        if condition and condition != f"${{{{ steps.{workflowgen.ROLLOUT_RUNS_ID}.outputs.runs == 'true' }}}}":
            raise AssertionError(f"a condition this test does not play: {condition}")
        if condition and "runs=true" not in output.read_text().splitlines():
            continue
        env = {key: re.sub(r"\$\{\{(.*?)\}\}", lambda found: value(found[1]), str(text)) for key, text in step.get("env", {}).items()}
        done = subprocess.run(
            ["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", step["run"]], cwd=product, text=True, timeout=120,
            capture_output=True, env={
                "PATH": f"{product.parent / 'tools'}{os.pathsep}{os.environ['PATH']}", "HOME": str(product.parent),
                "PYTHONSAFEPATH": "1", "PYTHONPATH": scaffolds.KERNEL, "NO_COLOR": "1", "COLUMNS": "200", "SIMPLON_NO_TUI": "1",
                "LAUNCH_PRODUCT": "depot", "LAUNCH_ROOT": str(product), "LAUNCH_ORCH_DIR": str(product / "deploy/orchestrator"),
                "LAUNCH_MODULE": launchers.KERNEL_ENTRY, "GITHUB_OUTPUT": str(output), "GITHUB_STEP_SUMMARY": str(summary), **env})
        assert "Traceback" not in done.stderr, done.stderr
        ran.append((step.get("name") or step["run"], done.returncode, done.stdout + done.stderr))
        if done.returncode:
            break
    return ran


SNAPSHOT, UP = "exec ./depot.sh deploy snapshot", 'exec ./depot.sh deploy up --version "$ROLLOUT_VERSION"'
CHECKS = [workflowgen.ROLLOUT_VERSION_NAME, workflowgen.ROLLOUT_VALUES_NAME, workflowgen.ROLLOUT_RUNS_NAME]


def _names(ran) -> list[str]:
    return [name for name, _, _ in ran]


def test_the_first_rollout_skips_the_snapshot_and_says_so_and_the_second_takes_it(product, box):
    # act
    first = _job(product, "deploy-prod", box, "v1.4.0")
    summary = (product.parent / "summary").read_text()
    oneoffs = box.oneoffs
    second = _job(product, "deploy-prod", box, "1.5.0")

    # assert
    assert _names(first) == [*CHECKS, UP] and [rc for _, rc, _ in first] == [0, 0, 0, 0], first
    assert "::notice::" in first[2][2] and "deploy snapshot was skipped" in summary and oneoffs == 0
    assert _names(second) == [*CHECKS, SNAPSHOT, UP] and {rc for _, rc, _ in second} == {0}, second
    assert box.oneoffs == 1
    assert box.held()["SIMPLON_VERSION"] in ("1.5.0", "v1.5.0") and box.held()["DEPOT_NAME"] == "depot.example.org"


def test_a_snapshot_that_failed_stops_the_stage(product, box):
    # arrange
    _job(product, "deploy-prod", box, "v1.4.0")
    changes, box.backup = list(box.changes), 3

    # act
    ran = _job(product, "deploy-prod", box, "v1.5.0")

    # assert: the command's own exit code, and the stack is untouched
    assert _names(ran)[-1] == SNAPSHOT and ran[-1][1] == 3, ran
    assert box.changes == changes and "1.4.0" in box.held()["SIMPLON_VERSION"]


def test_a_portainer_that_does_not_answer_is_not_a_first_rollout(product, box):
    # arrange
    box.silent = True

    # act
    ran = _job(product, "deploy-prod", box, "v1.4.0")

    # assert
    assert _names(ran) == CHECKS and ran[-1][1] != 0, ran
    assert "::notice::" not in ran[-1][2] and "runs=" not in (product.parent / "output").read_text()


@pytest.mark.parametrize("version, more, stopped", [("latest", {}, CHECKS[:1]), ("v1.4.0", {"vars.DEPOT_NAME": ""}, CHECKS[:2])])
def test_what_is_missing_or_wrong_stops_the_stage_before_portainer_is_asked(product, box, version, more, stopped):
    # act
    ran = _job(product, "deploy-prod", box, version, **more)

    # assert
    assert _names(ran) == stopped and ran[-1][1] == 1, ran
    assert not more or "variables: DEPOT_NAME" in ran[-1][2]
    assert not box.changes


def test_the_automatic_stage_deploys_what_the_manifest_says(product, box):
    # act
    ran = _job(product, "deploy-test", box, "")

    # assert
    assert {rc for _, rc, _ in ran} == {0}, ran
    assert box.stacks[0]["Name"] == "depot-test" and "1.5.0" in box.held()["SIMPLON_VERSION"]


@pytest.mark.skipif(not docker_is_usable(), reason="no docker daemon here to run firn in")
def test_the_model_and_the_yaml_give_the_same_file(product, tmp_path):
    # arrange
    model = tmp_path / "model" / modelfiles.PROJECT_DIR / "depot.firn"
    model.parent.mkdir(parents=True)
    model.write_text(_export(MANIFEST).text, encoding="utf-8")

    # act
    given = modelstart.generated("depot", tmp_path / "model")

    # assert: the same file, from a stage that is an object of its own
    assert "depends_on = " in model.read_text() and 'to = "prod"' in model.read_text(), model.read_text()
    before = (product / ".github/workflows/rollout.yml").read_text()
    (product / "depot.yaml").write_text(given)
    written = scaffolds.run(product, "depot", ["support", "workflows"])
    assert written.returncode == 0, written.stdout + written.stderr
    assert (product / ".github/workflows/rollout.yml").read_text() == before
