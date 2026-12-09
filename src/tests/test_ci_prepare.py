"""si#992: `ci: prepare:` names the command(s) every derived job runs before its leaves.

Without the key the preparation stays the catalogue's `support:install` where the product declares `toolchains:`
and places it (si#858). With it, the product's list is the preparation, whatever body the command runs - which is
what a product overriding `support install` with its own body (netctl) needs.
"""
from __future__ import annotations

import textwrap

import pytest
import yaml

from simplon.manifest import catalogue, load as manifest_mod, manifestmodel
from simplon.tasks import cipipeline, workflowgen

_HEAD = """
product: demo
tasks:
  ship: { impl: "simplon.test_impls:nullary", help: "Ship." }
  substrate: { impl: "simplon.test_impls:nullary", help: "Install the lab substrate." }
toolchains: [python]
support:
  commands:
    install: { task: substrate, override: true, help: "Install the host prerequisites." }
    warm: { task: ship }
"""

_LEAVES = """
ci:
  {prepare}
  build:
    commands:
      one: { task: ship, unattended: true }
  test:
    commands:
      two: { task: ship, unattended: true, ci: { python: ["3.12"] } }
"""


def _text(prepare: str = "") -> str:
    return _HEAD + textwrap.dedent(_LEAVES).replace("{prepare}", prepare)


def _load(text: str) -> manifest_mod.Manifest:
    return manifest_mod.load(text, catalogue=catalogue.load(), manifest_path="demo.yaml")


def _jobs(text: str) -> dict:
    loaded = _load(text)
    data = yaml.safe_load(text)
    workflow = cipipeline.to_workflow(cipipeline.derive(loaded, data), loaded, data, product="demo")
    out = workflowgen.render(workflow, manifest=loaded, product="demo", source="demo.yaml",
                             artifacts={}, reports="tests/reports")
    return yaml.safe_load(out)["jobs"], out


def _prepared(job: dict) -> list[tuple[str, str]]:
    return [(step["id"], step["run"].removeprefix("exec ./demo.sh ")) for step in job["steps"]
            if str(step.get("id", "")).startswith("prepare_") and "run" in step]


# --- the load -----------------------------------------------------------------------------------------------


def test_the_key_is_read_as_the_command_words_it_names():
    assert _load(_text("prepare: [support install]")).prepare == ("support install",)


def test_without_the_key_nothing_is_named():
    assert _load(_text()).prepare == ()


def test_the_key_is_no_phase_group():
    """`prepare` stands beside the phase groups under `ci:`, and is not read as a group called `prepare`."""
    assert "prepare" not in _load(_text("prepare: [support install]")).groups


def test_a_command_the_merged_tree_does_not_hold_is_refused_naming_it():
    with pytest.raises(ValueError, match=r"`ci: prepare:` names `support instal`, which is no command"):
        _load(_text("prepare: [support instal]"))


def test_a_catalogue_placed_command_resolves_against_the_merged_tree():
    """`support github workflows` is the catalogue's own placement; the product never wrote it."""
    assert _load(_text("prepare: [support github workflows]")).prepare == ("support github workflows",)


@pytest.mark.parametrize("value", ["support install", "{ install: x }", "[]", "[3]", "[\"\"]"])
def test_a_value_that_is_not_a_non_empty_list_of_command_words_is_refused(value):
    with pytest.raises(ValueError, match=r"`ci: prepare:` is a non-empty list of commands"):
        _load(_text(f"prepare: {value}"))


# --- the derived job ----------------------------------------------------------------------------------------


def test_without_the_key_an_overridden_install_still_gets_no_step_and_the_note():
    """Behaviour unchanged: the override is not the catalogue's body, so no step, and the note says why - and
    names the key as the way out for an overridden install."""
    jobs, out = _jobs(_text())
    assert _prepared(jobs["ci"]) == []
    assert "places no command that instantiates" in out
    assert "#     ci: { prepare: [support install] }" in out


def test_the_named_command_runs_first_in_the_main_job_and_every_leaf_waits_for_it():
    jobs, out = _jobs(_text("prepare: [support install]"))
    assert _prepared(jobs["ci"]) == [("prepare_install", "support install")]
    two = next(step for step in jobs["ci"]["steps"] if step.get("run") == "exec ./demo.sh test two")
    assert two["if"] == "${{ !cancelled() && steps.prepare_install.outcome == 'success' }}"
    assert "places no command that instantiates" not in out
    assert "`ci: prepare:`" in out


def test_two_named_commands_run_in_the_order_written_and_each_gates_the_leaves():
    jobs, _ = _jobs(_text("prepare: [support warm, support install]"))
    assert _prepared(jobs["ci"]) == [("prepare_install", "support warm"), ("prepare_install_2", "support install")]
    two = next(step for step in jobs["ci"]["steps"] if step.get("run") == "exec ./demo.sh test two")
    assert two["if"] == ("${{ !cancelled() && steps.prepare_install.outcome == 'success' && "
                         "steps.prepare_install_2.outcome == 'success' }}")


def test_a_failed_preparation_fails_the_job_and_skips_every_leaf():
    """No step after a preparation step outlives its failure: the preparation carries neither `if:` nor
    `continue-on-error`, so it fails the job; the first leaf keeps GitHub's implicit `success()`, every later one
    the gate on its outcome."""
    jobs, _ = _jobs(_text("prepare: [support warm, support install]"))
    steps = jobs["ci"]["steps"]
    for step in steps:
        if str(step.get("id", "")).startswith("prepare_"):
            assert "continue-on-error" not in step and "if" not in step, step
    first = next(step for step in steps if step.get("run") == "exec ./demo.sh build one")
    assert "if" not in first and "continue-on-error" not in first


def test_a_cell_job_runs_the_named_commands_too():
    jobs, _ = _jobs(_text("prepare: [support install]"))
    cell = next(job for key, job in jobs.items() if key != "ci")
    assert _prepared(cell) == [("prepare_install", "support install")]


def test_a_cadence_job_runs_the_named_commands_too():
    text = _text("prepare: [support install]").replace(
        'two: { task: ship, unattended: true, ci: { python: ["3.12"] } }',
        "two: { task: ship, unattended: true }\n      three: { task: ship, unattended: true, ci: { cadence: nightly } }")
    loaded = _load(text)
    data = yaml.safe_load(text)
    files = {wf.path: wf for wf in cipipeline.workflows(loaded, data, product="demo")}
    nightly = yaml.safe_load(workflowgen.render(files[".github/workflows/ci-nightly.yml"], manifest=loaded,
                                                product="demo", source="demo.yaml", artifacts={},
                                                reports="tests/reports"))
    (job,) = nightly["jobs"].values()
    assert _prepared(job) == [("prepare_install", "support install")]


def test_a_gate_job_runs_the_named_commands_too_and_its_later_members_wait_for_them():
    """A gate's file (si#861): the gated job runs the preparation before its members, the decide job does not."""
    text = _text("prepare: [support install]").replace(
        'two: { task: ship, unattended: true, ci: { python: ["3.12"] } }',
        "x: { task: ship, unattended: true }\n      y: { task: ship, unattended: true }\n"
        '      lab: { depends_on: [x, y], help: "Lab.", ci: { gate: { label: lab } } }')
    loaded = _load(text)
    data = yaml.safe_load(text)
    files = {wf.path: wf for wf in cipipeline.workflows(loaded, data, product="demo")}
    gated = yaml.safe_load(workflowgen.render(files[".github/workflows/ci-test-lab.yml"], manifest=loaded,
                                              product="demo", source="demo.yaml", artifacts={},
                                              reports="tests/reports"))["jobs"]
    assert _prepared(gated["test-lab"]) == [("prepare_install", "support install")]
    assert _prepared(gated["decide"]) == []
    y = next(step for step in gated["test-lab"]["steps"] if step.get("run") == "exec ./demo.sh test y")
    assert y["if"] == "${{ !cancelled() && steps.prepare_install.outcome == 'success' }}"


def test_the_key_prepares_without_toolchains():
    """The product named the command, so it runs whether or not `toolchains:` is declared."""
    text = _text("prepare: [support install]").replace("toolchains: [python]\n", "")
    jobs, _ = _jobs(text)
    assert _prepared(jobs["ci"]) == [("prepare_install", "support install")]


# --- the model ----------------------------------------------------------------------------------------------


def test_the_model_carries_each_named_command_as_a_reference():
    text = _text("prepare: [support warm, support install]")
    out = manifestmodel.export(_load(text), yaml.safe_load(text), "demo", manifestmodel.KERNEL_SECTIONS)
    assert "prepare = product.demo.demo.support.warm\n" in out
    assert out.index("prepare = product.demo.demo.support.warm") < out.index(
        "prepare = product.demo.demo.support.install")


def test_the_model_says_nothing_without_the_key():
    text = _text()
    out = manifestmodel.export(_load(text), yaml.safe_load(text), "demo", manifestmodel.KERNEL_SECTIONS)
    assert "prepare =" not in out


def test_an_aggregates_matrix_job_runs_every_named_command_and_its_members_wait_for_them():
    """si#993 beside si#992: an aggregate's matrix job is a cell job too, so it runs the whole list, and a member
    waits for each preparation step's success (review of #1025: the merge kept only the first)."""
    text = _text("prepare: [support install, support warm]").replace(
        "      one: { task: ship, unattended: true }\n",
        "      one: { task: ship, unattended: true }\n      also: { task: ship, unattended: true }\n"
        "      chain: { depends_on: [one, also], help: \"The chain.\", ci: { platforms: [linux-x64] } }\n").replace(
        'two: { task: ship, unattended: true, ci: { python: ["3.12"] } }', "two: { task: ship, unattended: true }")
    jobs, _ = _jobs(text)
    job = jobs["build-chain-platforms"]
    assert [(step["id"], step["run"]) for step in job["steps"]
            if str(step.get("id", "")).startswith("prepare_install")] == [
        ("prepare_install", "${{ matrix.entry }} support install"),
        ("prepare_install_2", "${{ matrix.entry }} support warm")]
    member = next(step for step in job["steps"] if step.get("run", "").endswith("build also"))
    assert "steps.prepare_install_2.outcome == 'success'" in member["if"]
