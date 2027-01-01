"""The three in-job commands are the kernel's to place (si#1437): every product has them, a product that placed one
under a name of its own keeps that name alone, and a name taken by something else is said at load."""
from __future__ import annotations

import pytest
import yaml

from simplon.manifest import catalogue as catalogue_mod
from simplon.manifest import load as manifest_mod
from simplon.tasks import cipipeline, workflowgen

_PRODUCT = """
words: 2
commands:
  suite: {{ impl: "simplon.test_impls:nullary", help: "Run every test." }}
{tasks}
ci:
  test:
    tasks:
      all: {{ command: suite, level: system, type: functional }}
{support}
"""
_JOB = """
workflows:
  ci:
    exception: "a test fixture"
    on: [push]
    permissions: { contents: read }
    jobs:
      build:
        runner: { kind: self-hosted-debian, labels: my-runner }
        steps:
          - command: test all
"""


def _load(commands: str = "", tasks: str = ""):
    support = f"support:\n  groups:\n    runner:\n      tasks:\n{commands}" if commands else ""
    return manifest_mod.load(_PRODUCT.format(support=support, tasks=tasks), catalogue=catalogue_mod.load())


def _shelf(manifest) -> list[str]:
    return sorted(manifest.tasks.get("support.runner", {}))


def _steps(manifest, command: str = "test all") -> list[dict]:
    parsed = workflowgen.parse(yaml.safe_load(_JOB.replace("test all", command)))
    text = "".join(workflowgen.render(w, manifest=manifest, product="sample", source="sample.yaml", artifacts={}) for w in parsed)
    return yaml.safe_load(text)["jobs"]["build"]["steps"]


def test_a_product_that_wrote_nothing_has_all_three_commands():
    assert _shelf(_load()) == ["disk-cleanup", "disk-preflight", "docker-probe"]


def test_a_product_that_wrote_nothing_gets_both_steps_on_a_machine_that_outlives_the_job():
    steps = _steps(_load())
    runs = [step.get("run", "") for step in steps]
    assert "exec ./sample.sh support runner disk-preflight" in runs
    assert steps[-1] == {"if": "${{ always() && steps.prepare_checkout.outcome == 'success' }}", "continue-on-error": True,
                         "run": "exec ./sample.sh support runner disk-cleanup"}


def test_a_product_that_wrote_the_kernels_own_names_has_each_once():
    manifest = _load('        disk-preflight: { command: "runner:disk-preflight" }\n'
                     '        disk-cleanup: { command: "runner:disk-cleanup" }\n')
    assert _shelf(manifest) == ["disk-cleanup", "disk-preflight", "docker-probe"]


def test_a_product_that_named_one_itself_keeps_its_name_and_gets_no_second_command():
    manifest = _load('        room: { command: "runner:disk-preflight" }\n')
    assert _shelf(manifest) == ["disk-cleanup", "docker-probe", "room"]
    runs = [step.get("run", "") for step in _steps(manifest)]
    assert "exec ./sample.sh support runner room" in runs
    assert not any("disk-preflight" in run for run in runs)


def test_a_task_of_the_products_own_over_the_kernels_body_counts_as_its_name():
    manifest = _load("        room: { command: my-room }\n",
                     tasks='  my-room: { impl: "simplon.tasks.cidisk:preflight", help: "Is there room?" }')
    assert _shelf(manifest) == ["disk-cleanup", "docker-probe", "room"]


def test_the_name_taken_by_another_body_is_said_at_load():
    with pytest.raises(ValueError, match=r"'support runner disk-cleanup' redeclares `command:` from "
                                         r"'runner:disk-cleanup' to 'suite'.*override: true"):
        _load("        disk-cleanup: { command: suite }\n")


def test_the_name_is_free_once_the_product_placed_the_kernels_task_under_another():
    manifest = _load('        disk-cleanup: { command: suite }\n        give-back: { command: "runner:disk-cleanup" }\n')
    assert _shelf(manifest) == ["disk-cleanup", "disk-preflight", "docker-probe", "give-back"]
    assert _steps(manifest)[-1]["run"] == "exec ./sample.sh support runner give-back"


def _probes(manifest) -> bool:
    return any("runner docker-" in step.get("run", "") for step in _steps(manifest))


_IMAGE = '''    tasks:
      all: { command: suite, level: system, type: functional }
      lint: { command: "toolchain:run", level: system, type: functional, with: { image: "docker.io/library/busybox:1.36", argv: ["true"] } }
      both: { depends_on: [all, lint], help: "Both" }
'''


def _with_a_container():
    text = _PRODUCT.format(support="", tasks="").replace("    tasks:\n      all: { command: suite, level: system, type: functional }\n", _IMAGE)
    return manifest_mod.load(text, catalogue=catalogue_mod.load())


def test_a_job_that_runs_a_container_gets_the_docker_probe_first():
    runs = [step["run"] for step in _steps(_with_a_container(), "test lint") if step.get("run", "").startswith("exec")]
    assert runs[:2] == ["exec ./sample.sh support runner docker-probe", "exec ./sample.sh support runner disk-preflight"]


@pytest.mark.parametrize("command, probed", [
    ('{ command: "toolchain:run", with: { toolchain: java, argv: [gradle, build] } }', True),
    ('{ command: "build:compile", with: { tool: cmake, target: demo }, produces: { binary: demo } }', True),
    ('{ command: "build:compile", with: { tool: gradle, target: demo }, produces: { binary: demo } }', False)])
def test_a_toolchain_of_the_kernels_is_a_container_too(command, probed):
    """si#345, si#1285: the manifest names no image there, and the command starts one all the same."""
    # arrange
    text = _PRODUCT.format(support="", tasks="") + ("artifacts:\n  demo: { kind: binary, path: build/demo, platform: linux/amd64 }\n")
    text = text.replace("ci:\n", f"ci:\n  build:\n    tasks:\n      made: {command}\n", 1)
    manifest = manifest_mod.load(text, catalogue=catalogue_mod.load())

    # act / assert
    assert any("runner docker-" in step.get("run", "") for step in _steps(manifest, "build made")) is probed


def test_a_product_that_names_no_image_gets_no_probe_so_a_machine_without_docker_stays_green():
    """The probe installs docker or turns red, and a job that needs none must meet neither."""
    manifest = _load()
    assert "docker-probe" in _shelf(manifest)
    assert not _probes(manifest)


def _probed(jobs: dict) -> dict[str, bool]:
    return {name: any("runner docker-" in str(step.get("run", "")) for step in job["steps"]) for name, job in jobs.items()}


_TWO_JOBS = """
workflows:
  ci:
    exception: "a test fixture"
    on: [push]
    permissions: { contents: read }
    jobs:
      plain:
        runner: { kind: self-hosted-debian, labels: my-runner }
        steps: [{ command: test all }]
      image:
        runner: { kind: self-hosted-debian, labels: my-runner }
        steps: [{ command: test lint }]
      plan:
        runner: { kind: self-hosted-debian, labels: my-runner }
        steps: [{ command: test both }]
"""


def test_each_written_job_is_judged_by_its_own_commands():
    """A plain job must not meet a probe that installs docker because another job of the product needs one."""
    manifest = _with_a_container()
    parsed, = workflowgen.parse(yaml.safe_load(_TWO_JOBS))
    written = workflowgen.render(parsed, manifest=manifest, product="sample", source="sample.yaml", artifacts={})
    assert _probed(yaml.safe_load(written)["jobs"]) == {"plain": False, "image": True, "plan": True}
    assert written.count("no command of this job names an image") == 1


def _derived(text: str) -> dict[str, str]:
    data = yaml.safe_load(text)
    manifest = manifest_mod.load(text, catalogue=catalogue_mod.load())
    return {workflow.key: workflowgen.render(workflow, manifest=manifest, product="sample", source="sample.yaml", artifacts={})
            for workflow in cipipeline.workflows(manifest, data, product="sample")}


_DERIVED = """
words: 2
runner: { kind: self-hosted-debian, labels: my-runner }
commands:
  suite: { impl: "simplon.test_impls:nullary", help: "Run every test." }
ci:
%s
  test:
    tasks:
      all: { command: suite, level: system, type: functional, unattended: true }
      lint: { command: "toolchain:run", level: system, type: functional, unattended: true, ci: { cadence: nightly }, with: { image: "docker.io/library/busybox:1.36", argv: ["true"] } }
%s
"""


def test_each_derived_job_is_judged_by_its_own_commands():
    files = _derived(_DERIVED % ("", ""))
    assert {key: _probed(yaml.safe_load(text)["jobs"])["ci"] for key, text in files.items()} == {
        "ci": False, "ci-nightly": True}
    assert "no command of this job names an image" in files["ci"]
    assert "no command of this job names an image" not in files["ci-nightly"]
    assert "prepare_docker" not in files["ci"]   # nothing waits for a step that is not there


def test_a_derived_job_whose_preparation_names_an_image_is_probed():
    files = _derived(_DERIVED % ("  prepare: [test ready]",
                                 '      ready: { command: "toolchain:run", level: system, type: functional, ci: { skip: "a preparation" }, with: '
                                 '{ image: "docker.io/library/busybox:1.36", argv: ["true"] } }'))
    assert _probed(yaml.safe_load(files["ci"])["jobs"])["ci"]


def test_a_product_that_wrote_the_probe_itself_keeps_it_whatever_it_runs():
    assert _probes(_load('        docker-preflight: { command: "runner:docker-preflight" }\n'))


def test_a_bare_docker_preflight_in_a_plan_still_means_the_products_editor_check():
    support = """support:
  tasks:
    docker-preflight: { command: "support:docker-preflight" }
"""
    text = _PRODUCT.format(support=support, tasks="").replace(
        "all: { command: suite, level: system, type: functional }", 'one: { command: suite, level: system, type: functional }\n      all: { depends_on: [docker-preflight, one], help: "All" }')
    manifest = manifest_mod.load(text, catalogue=catalogue_mod.load())
    assert [node.spec.command for node in manifest.plan_tree_for("all", group="test").leaves()] == [
        "support:docker-preflight", "suite"]


def test_a_refined_help_line_beside_a_second_name_keeps_both():
    """`disk-cleanup: { help: ... }` refines the kernel's command, so taking that away would leave it without a body."""
    manifest = _load('        disk-cleanup: { help: "Tidy up" }\n        tidy: { command: "runner:disk-cleanup" }\n')
    assert _shelf(manifest) == ["disk-cleanup", "disk-preflight", "docker-probe", "tidy"]
