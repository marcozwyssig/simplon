"""si#1469: what a derived rollout needs to deliver a product - a stage started by hand with a version, what must succeed
before it, the values its deployment reads, and the machine the release starts it from.

The files are rendered from a real manifest, and the scripts of the steps run in bash. AAA throughout.
"""
import subprocess
from dataclasses import replace

import pytest
import yaml

from simplon.manifest import artifactsection
from simplon.manifest import catalogue as catalogue_mod
from simplon.manifest import load as manifest_mod
from simplon.tasks import cipipeline, releasepipeline, workflowgen

from test_releasepipeline import NO_RELEASE, RELEASED

CARRIER = """carriers:
  haus: { portainer: { url_from: HAUS } }
"""
SOURCE = "deploy: { kind: server, source: { artifacts: app } }\n"
ENVIRONMENTS = """cd:
  default: test
  deploy:
    tasks:
      up: { command: "deploy:up" }
      version: { command: "deploy:version" }
      snapshot: { command: "deploy:run", with: { service: backend, argv: [backup] } }
  environments:
    test: { backend: portainer, carrier: haus, stack: app-test, compose: compose.yml, deploys: latest,
            required: [TEST_NAME, TEST_KEY], secret: [TEST_KEY], optional: [TEST_COLOUR] }
    prod: { backend: portainer, carrier: haus, stack: app-prod,
            repository: { url: github.com/me/app, credential_from: CLONE }, required: [PROD_NAME] }
"""
WORKFLOWS = """workflows:
  rollout:
    runner: { kind: github-ubuntu }
    flow:
"""
FLOW = "      - { to: test }\n      - { to: prod, depends_on: [deploy snapshot] }\n"
IMAGE = "  app: { kind: image, registry: ghcr.io/me, repository: app }\n"


def _manifest(flow: str = FLOW, *, product: str = RELEASED, environments: str = ENVIRONMENTS, more: str = "") -> str:
    return (product.replace("artifacts:\n", "artifacts:\n" + IMAGE) + CARRIER + (SOURCE if IMAGE in product.replace(
        "artifacts:\n", "artifacts:\n" + IMAGE) else "") + environments + WORKFLOWS + flow + more)


def _files(text: str) -> dict[str, dict]:
    loaded = manifest_mod.load(text, catalogue=catalogue_mod.load(), manifest_path="app.yaml")
    data = yaml.safe_load(text)
    return {w.key: yaml.safe_load(workflowgen.render(w, manifest=loaded, product="app", source="app.yaml",
                                                     environments=data, artifacts=artifactsection.declared(data)))
            for w in cipipeline.workflows(loaded, data, product="app") if w.key in ("rollout", "release")}


def _rollout(text: str) -> dict:
    return _files(text)["rollout"]


def _named(job: dict, name: str) -> dict:
    return next(step for step in job["steps"] if step.get("name") == name)


def _line(job: dict, words: str) -> dict:
    return next(step for step in job["steps"] if f"./app.sh {words}" in step.get("run", ""))


def _bash(script: str, tmp_path, **env: str) -> subprocess.CompletedProcess:
    files = {name: str(tmp_path / name) for name in ("GITHUB_OUTPUT", "GITHUB_STEP_SUMMARY")}
    return subprocess.run(["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", script], cwd=tmp_path, text=True,
                          capture_output=True, timeout=60, env={"PATH": "/usr/bin:/bin", **files, **env})


# --- a stage by hand ------------------------------------------------------------------------------------------------


def test_an_environment_that_declares_no_version_is_started_by_hand_with_one():
    # act
    doc = _rollout(_manifest())

    # assert: the environment is chosen from a list, the default is what the release starts, and a version is typed
    inputs = doc[True]["workflow_dispatch"]["inputs"]
    assert list(inputs) == ["environment", "version"]
    assert inputs["environment"]["options"] == [workflowgen.ROLLOUT_AUTOMATIC, "prod"]
    assert inputs["environment"]["default"] == workflowgen.ROLLOUT_AUTOMATIC
    assert inputs["version"]["required"] is False
    # only that stage runs, and it waits for no other
    test, prod = doc["jobs"]["deploy-test"], doc["jobs"]["deploy-prod"]
    assert test["if"] == "${{ inputs.environment != 'prod' }}"
    assert prod["if"] == "${{ inputs.environment == 'prod' }}"
    assert "needs" not in prod


@pytest.mark.parametrize("flow", [FLOW, FLOW.replace("to: test", "to: test, approval: true")], ids=["plain", "approval"])
def test_every_stage_starts_from_an_empty_workspace(flow):
    """si#1493: on a machine that outlives the job, nothing the last job left is there when a stage deploys."""
    # act
    jobs = _rollout(_manifest(flow))["jobs"]

    # assert: the stage the release starts and the one by hand, before the checkout
    assert list(jobs) == ["deploy-test", "deploy-prod"]
    for name, job in jobs.items():
        steps = [step.get("name") or step.get("uses") for step in job["steps"]]
        at = steps.index(workflowgen.RECLAIM_NAME)
        assert steps[at + 1:at + 3] == [workflowgen.EMPTY_NAME, workflowgen.CHECKOUT_ACTION], name


def test_latest_is_the_release_whose_tag_the_run_is_on_and_a_pinned_version_stays():
    """si#1495: measured on 0.103.0, the rollout of v0.19.1 deployed v0.19.0, the newest the registry had by then."""
    # act
    latest = _line(_rollout(_manifest())["jobs"]["deploy-test"], "deploy up")
    pinned = _line(_rollout(_manifest(environments=ENVIRONMENTS.replace("deploys: latest", "deploys: 1.4.0")))[
        "jobs"]["deploy-test"], "deploy up")

    # assert: GitHub evaluates it, a tag of a release first
    assert latest["run"] == 'exec ./app.sh deploy up --version "$ROLLOUT_VERSION"'
    assert latest["env"]["ROLLOUT_VERSION"] == "${{ startsWith(github.ref, 'refs/tags/v') && github.ref_name || 'latest' }}"
    assert pinned["run"] == "exec ./app.sh deploy up --version 1.4.0" and "ROLLOUT_VERSION" not in pinned["env"]


def test_the_typed_version_reaches_the_command_through_env_alone():
    # act
    text = _manifest()
    prod = _rollout(text)["jobs"]["deploy-prod"]

    # assert
    up = _line(prod, "deploy up")
    assert up["run"] == 'exec ./app.sh deploy up --version "$ROLLOUT_VERSION"'
    assert up["env"]["ROLLOUT_VERSION"] == "${{ inputs.version }}"
    assert not [step for step in prod["steps"] if "${{" in step.get("run", "")]


def test_the_automatic_stages_are_chained_past_one_by_hand():
    # arrange
    environments = ENVIRONMENTS + "    uat: { backend: portainer, carrier: haus, stack: app-uat, compose: compose.yml, deploys: latest }\n"

    # act
    jobs = _rollout(_manifest(FLOW + "      - { to: uat }\n", environments=environments))["jobs"]

    # assert
    assert jobs["deploy-uat"]["needs"] == "deploy-test"
    assert jobs["deploy-uat"]["if"] == "${{ inputs.environment != 'prod' }}"


@pytest.mark.parametrize("version, taken", [
    ("1.4.0", True), ("v1.4.0", True), ("", False), ("latest", False), ("1.4", False), ("1.4.0-rc1", False),
    ("1.4.0; id", False), ("$(id)", False), ("1.4.0\n1.4.0", False), ("--help", False)])
def test_what_is_typed_is_a_version_before_anything_uses_it(tmp_path, version, taken):
    # arrange
    prod = _rollout(_manifest())["jobs"]["deploy-prod"]
    names = [step.get("name") for step in prod["steps"]]
    step = _named(prod, workflowgen.ROLLOUT_VERSION_NAME)

    # act
    ran = _bash(step["run"], tmp_path, ROLLOUT_VERSION=version)

    # assert: checked before the first step that starts the product, and what was typed is not repeated
    assert (ran.returncode == 0) is taken, ran.stdout
    assert step["env"] == {"ROLLOUT_VERSION": "${{ inputs.version }}"}
    assert names.index(workflowgen.ROLLOUT_VERSION_NAME) < min(
        at for at, one in enumerate(prod["steps"]) if one.get("run", "").startswith("exec ./app.sh deploy"))
    if not taken:
        assert "::error::" in ran.stdout and "v1.4.0" in ran.stdout and "$(id)" not in ran.stdout


def test_a_flow_with_only_stages_by_hand_is_not_started_by_the_release():
    # act
    files = _files(_manifest("      - { to: prod }\n"))

    # assert: a dispatch that names no stage would run nothing and be green
    inputs = files["rollout"][True]["workflow_dispatch"]["inputs"]
    assert inputs["environment"]["options"] == ["prod"] and "default" not in inputs["environment"]
    assert inputs["environment"]["required"] is True and inputs["version"]["required"] is True
    assert releasepipeline.ROLLOUT_JOB not in files["release"]["jobs"]


def test_a_stage_by_hand_needs_no_release_and_no_trigger_of_its_own():
    # act
    doc = _rollout(_manifest("      - { to: prod }\n", product=NO_RELEASE))

    # assert
    assert list(doc[True]) == ["workflow_dispatch"]


def test_a_trigger_the_product_wrote_is_kept_beside_the_two_inputs():
    # arrange
    more = "    exception: ours\n    on: { push: { tags: ['v*'] }, workflow_dispatch: { inputs: { why: { type: string } } } }\n"

    # act
    doc = _rollout(_manifest(more=more))

    # assert
    assert doc[True]["push"] == {"tags": ["v*"]}
    assert list(doc[True]["workflow_dispatch"]["inputs"]) == ["why", "environment", "version"]


def test_an_input_of_the_product_by_one_of_the_two_names_is_refused():
    # arrange
    more = "    exception: ours\n    on: { workflow_dispatch: { inputs: { version: { type: string } } } }\n"

    # act / assert
    with pytest.raises(ValueError, match="input 'version'.*the kernel writes"):
        _rollout(_manifest(more=more))


def test_a_flow_of_automatic_stages_has_no_inputs():
    # act
    doc = _rollout(_manifest("      - { to: test }\n"))

    # assert
    assert doc[True] == {"workflow_dispatch": None}
    assert "if" not in doc["jobs"]["deploy-test"]


# --- what must succeed before a stage ---------------------------------------------------------------------------------


def test_what_a_stage_depends_on_runs_before_it_in_the_same_job_for_the_same_environment():
    # act
    prod = _rollout(_manifest())["jobs"]["deploy-prod"]

    # assert
    runs = [step["run"] for step in prod["steps"] if step.get("run", "").startswith("exec ./app.sh deploy")]
    assert runs == ["exec ./app.sh deploy snapshot", 'exec ./app.sh deploy up --version "$ROLLOUT_VERSION"']
    snapshot = _line(prod, "deploy snapshot")
    assert snapshot["env"]["DELIVERY_ENVIRONMENT"] == "prod"
    assert snapshot["if"] == f"${{{{ steps.{workflowgen.ROLLOUT_RUNS_ID}.outputs.runs == 'true' }}}}"
    assert "if" not in _line(prod, "deploy up")                  # success(): a red snapshot stops the stage


@pytest.mark.parametrize("product, rc, runs", [
    ("echo '[10:00:00] ==> asking'; echo 1.3.0", 0, "runs=true\n"), ("echo none", 0, "runs=false\n"),
    ("echo 'Portainer did not answer' >&2; exit 1", 1, ""), ("true", 1, ""), ("echo none; exit 3", 3, "")],
    ids=["runs", "nothing", "failed", "silent", "failed-after-an-answer"])
def test_whether_anything_runs_is_an_answer_or_the_stage_stops(tmp_path, product, rc, runs):
    # arrange
    prod = _rollout(_manifest())["jobs"]["deploy-prod"]
    step = next(step for step in prod["steps"] if step.get("id") == workflowgen.ROLLOUT_RUNS_ID)
    (tmp_path / "app.sh").write_text(f"#!/bin/bash\n[ \"$*\" = 'deploy version --or-none' ] || exit 9\n{product}\n")
    (tmp_path / "app.sh").chmod(0o755)
    (tmp_path / "GITHUB_OUTPUT").touch()

    # act
    ran = _bash(step["run"], tmp_path)

    # assert
    assert ran.returncode == rc, ran.stdout + ran.stderr
    assert (tmp_path / "GITHUB_OUTPUT").read_text() == runs
    skipped = "::notice::" in ran.stdout and "deploy snapshot" in ran.stdout and "prod" in ran.stdout
    assert skipped is (runs == "runs=false\n")
    if skipped:
        assert "deploy snapshot" in (tmp_path / "GITHUB_STEP_SUMMARY").read_text()


def test_a_product_without_a_command_that_asks_what_runs_is_told_to_add_one():
    # arrange
    environments = ENVIRONMENTS.replace('      version: { command: "deploy:version" }\n', "")

    # act / assert
    with pytest.raises(ValueError, match='`version: { command: "deploy:version" }`'):
        _rollout(_manifest(environments=environments))


def test_a_backend_that_cannot_say_what_runs_is_refused():
    # arrange
    environments = ENVIRONMENTS.replace("prod: { backend: portainer, carrier: haus, stack: app-prod,\n            repository: "
                                        "{ url: github.com/me/app, credential_from: CLONE }, ", "prod: { backend: ours, ")

    # act / assert
    with pytest.raises(ValueError, match="'prod'.*backend 'ours'.*whether anything runs"):
        _rollout(_manifest(environments=environments))


@pytest.mark.parametrize("bad, said", [("deploy snapshot", "is a list"), ("[]", "is a list"), ("[7]", "is a list"),
                                       ("[deploy nothing]", "deploy nothing")])
def test_a_depends_on_that_names_no_commands_is_refused(bad, said):
    # act / assert
    with pytest.raises(ValueError, match=said):
        _rollout(_manifest(f"      - {{ to: prod, depends_on: {bad} }}\n"))


@pytest.mark.parametrize("start_image", ["ghcr.io/x/kernel:1", "docker.io/x/kernel:1", ""])
def test_no_job_has_two_steps_of_one_id(start_image):
    # arrange: a product whose launcher starts on a model pulls that image in every job
    text = _manifest()
    loaded = manifest_mod.load(text, catalogue=catalogue_mod.load(), manifest_path="app.yaml")
    data = yaml.safe_load(text)

    # act
    jobs = {f"{w.key}/{name}": job for w in cipipeline.workflows(loaded, data, product="app") for name, job in yaml.safe_load(
        workflowgen.render(replace(w, start_image=start_image), manifest=loaded, product="app", source="app.yaml",
                           environments=data, artifacts=artifactsection.declared(data)))["jobs"].items()}

    # assert
    ids = {name: [step["id"] for step in job.get("steps", ()) if "id" in step] for name, job in jobs.items()}
    assert "rollout/deploy-prod" in ids
    assert {name: each for name, each in ids.items() if len(each) != len(set(each))} == {}


# --- the values a deployment reads ------------------------------------------------------------------------------------


def test_each_step_gets_the_names_its_own_environment_reads_and_no_others():
    # act
    jobs = _rollout(_manifest())["jobs"]

    # assert: a secret from the secrets, a plain value from the variables
    target = {"HAUS_URL": "${{ vars.HAUS_URL }}", "HAUS_TOKEN": "${{ secrets.HAUS_TOKEN }}"}
    test, prod = (_line(jobs[f"deploy-{name}"], "deploy up")["env"] for name in ("test", "prod"))
    assert target.items() <= test.items() and target.items() <= prod.items()
    assert test["TEST_NAME"] == "${{ vars.TEST_NAME }}" and test["TEST_KEY"] == "${{ secrets.TEST_KEY }}"
    assert test["TEST_COLOUR"] == "${{ vars.TEST_COLOUR }}"
    assert prod["PROD_NAME"] == "${{ vars.PROD_NAME }}"
    assert prod["CLONE_USER"] == "${{ vars.CLONE_USER }}" and prod["CLONE_PASSWORD"] == "${{ secrets.CLONE_PASSWORD }}"
    assert not {"PROD_NAME", "CLONE_PASSWORD"} & set(test) and not {"TEST_NAME", "TEST_KEY"} & set(prod)
    # the snapshot asks Portainer and reads nothing the deployment is given
    snapshot = _line(jobs["deploy-prod"], "deploy snapshot")["env"]
    assert snapshot == {"DELIVERY_ENVIRONMENT": "prod", **target}


def _check(job: dict) -> dict:
    return _named(job, workflowgen.ROLLOUT_VALUES_NAME)


def test_every_missing_value_is_named_at_once_before_the_first_stage(tmp_path):
    # arrange: a second automatic stage, whose values the first one's job checks too
    environments = ENVIRONMENTS + ("    uat: { backend: portainer, carrier: haus, stack: app-uat, compose: compose.yml, "
                                   "deploys: latest, required: [UAT_NAME] }\n")
    jobs = _rollout(_manifest(FLOW + "      - { to: uat }\n", environments=environments))["jobs"]
    step = _check(jobs["deploy-test"])
    given = {name: "true" for name in step["env"]}

    # act
    green = _bash(step["run"], tmp_path, **given)
    red = _bash(step["run"], tmp_path, **{**given, "SET_HAUS_TOKEN": "false", "SET_TEST_KEY": "false", "SET_UAT_NAME": "false"})

    # assert: an optional value and the registry's login may be missing, a value never reaches the step
    assert {"SET_HAUS_URL", "SET_HAUS_TOKEN", "SET_TEST_NAME", "SET_TEST_KEY", "SET_UAT_NAME", "SET_TEST_COLOUR"} <= set(step["env"])
    assert all(value.startswith("${{ ") and value.endswith(" != '' }}") for value in step["env"].values())
    assert step["env"]["SET_HAUS_TOKEN"] == "${{ secrets.HAUS_TOKEN != '' }}"
    assert step["env"]["SET_HAUS_URL"] == "${{ vars.HAUS_URL != '' }}"
    assert green.returncode == 0, green.stdout
    assert red.returncode == 1
    assert "secrets: HAUS_TOKEN TEST_KEY" in red.stdout and "variables: UAT_NAME" in red.stdout
    # and the later stage does not ask again
    assert workflowgen.ROLLOUT_VALUES_NAME not in [step.get("name") for step in jobs["deploy-uat"]["steps"]]


def test_a_value_the_deployment_runs_without_is_a_notice_and_not_red(tmp_path):
    # arrange
    step = _check(_rollout(_manifest())["jobs"]["deploy-test"])
    given = {name: "true" for name in step["env"]}

    # act
    told = _bash(step["run"], tmp_path, **{**given, "SET_TEST_COLOUR": "false"})
    silent = _bash(step["run"], tmp_path, **given)

    # assert
    assert told.returncode == 0 and "runs without: TEST_COLOUR" in told.stdout
    assert silent.returncode == 0 and "::notice::" not in silent.stdout


def test_a_stage_by_hand_checks_its_own_values():
    # act
    jobs = _rollout(_manifest())["jobs"]

    # assert: the release's run is not stopped by what only prod needs
    assert set(_check(jobs["deploy-prod"])["env"]) == {"SET_HAUS_URL", "SET_HAUS_TOKEN", "SET_CLONE_USER", "SET_CLONE_PASSWORD",
                                                       "SET_PROD_NAME", "SET_HAUS_GHCR_USER", "SET_HAUS_GHCR_PASSWORD"}
    assert "SET_PROD_NAME" not in _check(jobs["deploy-test"])["env"]


def test_a_stage_with_an_approval_checks_its_own_values():
    """GitHub's `environment:` may hold them, and no other job can read that."""
    # arrange
    environments = ENVIRONMENTS.replace("stack: app-prod,", "stack: app-prod, deploys: latest,")

    # act
    jobs = _rollout(_manifest("      - { to: test }\n      - { to: prod, approval: true }\n", environments=environments))["jobs"]

    # assert
    assert "SET_PROD_NAME" not in _check(jobs["deploy-test"])["env"]
    assert "SET_PROD_NAME" in _check(jobs["deploy-prod"])["env"]


def test_a_name_github_keeps_for_itself_is_refused():
    # arrange
    environments = ENVIRONMENTS.replace("CLONE", "GITHUB")

    # act / assert
    with pytest.raises(ValueError, match="GITHUB_USER.*GitHub refuses"):
        _rollout(_manifest(environments=environments))


def test_the_job_logs_in_for_the_image_it_asks_ghcr_for():
    """Without a login ghcr.io answers for a private image as for one that is not there."""
    # act
    job = _rollout(_manifest())["jobs"]["deploy-test"]
    elsewhere = _rollout(_manifest().replace("ghcr.io/me", "registry.example.org/me"))["jobs"]["deploy-test"]

    # assert
    names = [step.get("name") for step in job["steps"]]
    assert job["permissions"] == {"contents": "read", "packages": "read"}
    assert names.index(workflowgen.ROLLOUT_LOGIN_NAME) < job["steps"].index(_line(job, "deploy up"))
    assert workflowgen.ROLLOUT_LOGIN_NAME not in [step.get("name") for step in elsewhere["steps"]]
    assert "permissions" not in elsewhere


# --- the release's side ------------------------------------------------------------------------------------------------


def test_the_release_starts_the_rollout_from_the_products_own_runner():
    # act
    own = _files(_manifest(more="runner: { kind: self-hosted-debian, labels: box }\n"))["release"]["jobs"]
    hosted = _files(_manifest())["release"]["jobs"]

    # assert
    assert own[releasepipeline.ROLLOUT_JOB]["runs-on"] == "box"
    assert hosted[releasepipeline.ROLLOUT_JOB]["runs-on"] == "ubuntu-latest"


def test_the_job_that_starts_the_rollout_starts_no_launcher_on_a_machine_that_keeps_its_disk():
    """The job takes no checkout, so the launcher it would find is whatever the last job on that machine left there,
    or none. It calls GitHub once and needs neither the disk steps nor the docker probe."""
    # arrange
    manifest = _manifest(more="runner: { kind: self-hosted-debian, labels: box }\n")

    # act
    jobs = _files(manifest)["release"]["jobs"]

    # assert
    (step,) = jobs[releasepipeline.ROLLOUT_JOB]["steps"]
    assert "gh workflow run" in step["run"]
    assert any("disk-preflight" in str(step.get("run")) for step in jobs["release"]["steps"])
