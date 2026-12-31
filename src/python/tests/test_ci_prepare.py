"""si#992: `ci: prepare:` names the command(s) every derived job runs before its leaves.

Without the key no derived job prepares: si#1003 deleted the install step `toolchains:` used to derive (si#858).
With it, the product's list is the preparation, whatever body the command runs - which is also what a product
overriding `support install` with its own body (netctl) needs.
"""
from __future__ import annotations

import textwrap

import pytest
import yaml

from simplon.manifest import artifactsection, catalogue, load as manifest_mod, manifestmodel
from simplon.tasks import cipipeline, workflowgen

import ownmanifest

#: Which steps a manifest gives is said exactly here; the report the kernel adds has `test_placed_report.py`.
pytestmark = pytest.mark.usefixtures("no_placed_report")

_HEAD = """
product: demo
words: 2
commands:
  ship: { impl: "simplon.test_impls:nullary", help: "Ship." }
  substrate: { impl: "simplon.test_impls:nullary", help: "Install the lab substrate." }
toolchains: [python]
support:
  tasks:
    install: { command: substrate, override: true, help: "Install the host prerequisites." }
    warm: { command: ship }
"""

_LEAVES = """
ci:
  {prepare}
  build:
    tasks:
      one: { command: ship, unattended: true }
  test:
    tasks:
      two: { command: ship, level: system, type: functional, unattended: true, ci: { python: ["3.12"] } }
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


def _catalogue_install(text: str) -> str:
    """`text` with the product's override of `support install` removed, so the catalogue's own body is placed."""
    return text.replace('    install: { command: substrate, override: true, help: "Install the host prerequisites." }\n',
                        "")


@pytest.mark.parametrize("text", [_text(), _catalogue_install(_text())], ids=["overridden", "catalogue"])
def test_without_the_key_no_job_prepares_even_where_toolchains_are_declared(text):
    """si#1003: `toolchains:` and a placed `support:install` no longer derive a step, and nothing in the file says
    one is missing: preparation is only what `ci: prepare:` names."""
    assert yaml.safe_load(text)["toolchains"] == ["python"]
    jobs, out = _jobs(text)
    assert all(_prepared(job) == [] for job in jobs.values())
    assert not any(step.get("run", "").endswith(" support install") for job in jobs.values() for step in job["steps"])
    assert "toolchains:" not in out and "places no command that instantiates" not in out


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


def test_a_route_cell_job_runs_every_named_command_too():
    """si#1018: a route job is prepared as the main job is, so every command `ci: prepare:` names, in order."""
    text = _text("prepare: [support warm, support install]").replace('python: ["3.12"]', "routes: [venv, container]")
    jobs, _ = _jobs(text)
    assert _prepared(jobs["test-two-routes"]) == [("prepare_install", "support warm"),
                                                  ("prepare_install_2", "support install")]


def test_a_cadence_job_runs_the_named_commands_too():
    text = _text("prepare: [support install]").replace(
        'two: { command: ship, level: system, type: functional, unattended: true, ci: { python: ["3.12"] } }',
        "two: { command: ship, level: system, type: functional, unattended: true }\n      three: { command: ship, level: system, type: functional, unattended: true, ci: { cadence: nightly } }")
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
        'two: { command: ship, level: system, type: functional, unattended: true, ci: { python: ["3.12"] } }',
        "x: { command: ship, level: system, type: functional, unattended: true }\n      y: { command: ship, level: system, type: functional, unattended: true }\n"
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


# --- si#1247: a platform cell runs none of them ---------------------------------------------------------------


def _installs(job: dict) -> list[str]:
    """The `ci: prepare:` steps of `job` (`prepare_install`, `prepare_install_2`, ...), by id: a platform cell's
    architecture check is a preparation step too (`prepare_arch`), and is not one of these."""
    return [step["id"] for step in job["steps"] if str(step.get("id", "")).startswith("prepare_install")]


def _file(text: str, name: str) -> dict:
    loaded = _load(text)
    data = yaml.safe_load(text)
    files = {wf.path: wf for wf in cipipeline.workflows(loaded, data, product="demo")}
    return yaml.safe_load(workflowgen.render(files[f".github/workflows/{name}"], manifest=loaded, product="demo",
                                             source="demo.yaml", artifacts={}, reports="tests/reports"))


_HOSTED = """two: { command: ship, level: system, type: functional, unattended: true }
      host-a: { command: ship, level: system, type: functional, unattended: true }
      host-b: { command: ship, level: system, type: functional, unattended: true }
      native: { depends_on: [host-a, host-b], stop_on_failure: true, help: "Native.", ci: { cadence: manual, runner: RUNNER } }"""


@pytest.mark.parametrize(("runner", "entry"), [("github-macos-arm64", "exec ./demo.sh"),
                                               ("github-windows-x64", "demo.cmd")])
def test_a_scheduled_aggregate_on_a_platform_runner_kind_runs_no_named_command(runner, entry):
    """si#1247 (Marco, C1): firn's ci-test-native-macos.yml ran `build toolchain` (a docker build) on macos-latest,
    which has no docker, and every leaf waited for it. A job on a runner kind that is a platform cell runs none of
    the commands `ci: prepare:` names, its first member waits for nothing, and the file says why."""
    text = _text("prepare: [support warm, support install]").replace(
        'two: { command: ship, level: system, type: functional, unattended: true, ci: { python: ["3.12"] } }', _HOSTED.replace("RUNNER", runner))
    (job,) = _file(text, "ci-test-native.yml")["jobs"].values()
    assert _installs(job) == []
    assert not any(step.get("run", "").endswith(("support warm", "support install")) for step in job["steps"])
    first = next(step for step in job["steps"] if step.get("run") == f"{entry} test host-a")
    second = next(step for step in job["steps"] if step.get("run") == f"{entry} test host-b")
    assert "if" not in first
    assert second["if"] == "${{ !cancelled() && steps.leaf_test_host_a.outcome == 'success' }}"
    rendered = workflowgen.render(*[wf for wf in cipipeline.workflows(_load(text), yaml.safe_load(text), product="demo")
                                    if wf.path.endswith("ci-test-native.yml")], manifest=_load(text), product="demo",
                                  source="demo.yaml", artifacts={}, reports="tests/reports")
    assert "si#1247: this job runs on a platform cell" in rendered
    # The product's own machine still prepares.
    assert _installs(_jobs(text)[0]["ci"]) == ["prepare_install", "prepare_install_2"]


def test_a_scheduled_aggregate_on_a_linux_runner_kind_still_runs_the_named_commands():
    """The machine decides, not the `ci: runner:` key: a Linux kind is no platform cell, and prepares."""
    text = _text("prepare: [support install]").replace(
        'two: { command: ship, level: system, type: functional, unattended: true, ci: { python: ["3.12"] } }', _HOSTED.replace("RUNNER", "github-ubuntu"))
    (job,) = _file(text, "ci-test-native.yml")["jobs"].values()
    assert _installs(job) == ["prepare_install"]


@pytest.mark.parametrize("prepare", ["", "prepare: [support install]"], ids=["without", "with"])
def test_a_platform_cell_job_names_the_missing_preparation_only_where_ci_prepare_is_written(prepare):
    """si#1247 review: "no `ci: prepare:`, no note". A platform cell job of a product that writes no `ci: prepare:`
    has nothing left out, so its file says nothing about a preparation (si#1003's rule for the absent key)."""
    text = _text(prepare).replace(
        'two: { command: ship, level: system, type: functional, unattended: true, ci: { python: ["3.12"] } }',
        "two: { command: ship, level: system, type: functional, unattended: true, ci: { platforms: [macos-arm64] } }\n"
        + "      " + _HOSTED.replace("RUNNER", "github-macos-arm64").replace("two: { command: ship, level: system, type: functional, unattended: true }\n      ", ""))
    loaded, data = _load(text), yaml.safe_load(text)
    rendered = "".join(workflowgen.render(wf, manifest=loaded, product="demo", source="demo.yaml", artifacts={},
                                          reports="tests/reports")
                       for wf in cipipeline.workflows(loaded, data, product="demo")
                       if wf.path.endswith(("ci.yml", "ci-test-native.yml")))
    assert rendered.count("si#1247: this job runs on a platform cell") == (2 if prepare else 0)


def test_a_gated_aggregate_on_a_platform_runner_kind_runs_no_named_command():
    """si#1247 review: a gate's file (si#861) with `ci: runner: github-macos-arm64`: the gated job runs on the
    platform cell and runs none of them; the decide job runs on the product's machine and never prepared."""
    text = _text("prepare: [support install]").replace(
        'two: { command: ship, level: system, type: functional, unattended: true, ci: { python: ["3.12"] } }',
        _HOSTED.replace("cadence: manual, runner: RUNNER", "gate: { label: native }, runner: github-macos-arm64"))
    jobs = _file(text, "ci-test-native.yml")["jobs"]
    assert set(jobs) == {"decide", "test-native"}
    assert _installs(jobs["test-native"]) == [] and _installs(jobs["decide"]) == []
    second = next(step for step in jobs["test-native"]["steps"] if step.get("run") == "exec ./demo.sh test host-b")
    assert second["if"] == "${{ !cancelled() && steps.leaf_test_host_a.outcome == 'success' }}"


def test_a_platforms_cell_job_runs_no_named_command_and_a_python_cell_still_does():
    """si#1247 C1: every `ci: platforms:` cell, a Linux one included, runs none of them; a `python:` cell runs on
    GitHub-hosted Ubuntu as the product's stand-in and keeps them."""
    text = _text("prepare: [support install]").replace(
        'two: { command: ship, level: system, type: functional, unattended: true, ci: { python: ["3.12"] } }',
        'two: { command: ship, level: system, type: functional, unattended: true, ci: { python: ["3.12"] } }\n'
        "      three: { command: ship, level: system, type: functional, unattended: true, ci: { platforms: [linux-x64, macos-arm64] } }")
    jobs, out = _jobs(text)
    assert _installs(jobs["test-two-python"]) == ["prepare_install"]
    assert _installs(jobs["test-three-platforms"]) == []
    leaf = next(step for step in jobs["test-three-platforms"]["steps"] if "test three" in step.get("run", ""))
    assert "prepare_install" not in leaf.get("if", "")
    assert "si#1247: this job runs on a platform cell" in out


def test_an_aggregate_platforms_cell_job_runs_no_named_command():
    """si#993's matrix job of an aggregate, on platform cells: the same rule as a leaf's."""
    text = _text("prepare: [support install]").replace(
        'two: { command: ship, level: system, type: functional, unattended: true, ci: { python: ["3.12"] } }',
        "two: { command: ship, level: system, type: functional, unattended: true }\n      x: { command: ship, level: system, type: functional, unattended: true }\n"
        "      y: { command: ship, level: system, type: functional, unattended: true }\n"
        '      cells: { depends_on: [x, y], help: "Cells.", ci: { platforms: [linux-x64, windows-x64] } }')
    jobs, _ = _jobs(text)
    cells = next(job for key, job in jobs.items() if key != "ci")
    assert _installs(cells) == []
    assert all("prepare_install" not in step.get("if", "") for step in cells["steps"])


def test_the_key_prepares_without_toolchains():
    """The product named the command, so it runs whether or not `toolchains:` is declared."""
    text = _text("prepare: [support install]").replace("toolchains: [python]\n", "")
    jobs, _ = _jobs(text)
    assert _prepared(jobs["ci"]) == [("prepare_install", "support install")]


# --- the model ----------------------------------------------------------------------------------------------


def test_the_model_carries_each_named_command_as_a_reference():
    text = _text("prepare: [support warm, support install]")
    out = manifestmodel.export(_load(text), yaml.safe_load(text), "demo", manifestmodel.KERNEL_SECTIONS)
    assert "prepare = product.demo.demo.support.warm, product.demo.demo.support.install\n" in out


def test_the_model_says_nothing_without_the_key():
    text = _text()
    out = manifestmodel.export(_load(text), yaml.safe_load(text), "demo", manifestmodel.KERNEL_SECTIONS)
    assert "prepare =" not in out


def test_an_aggregates_matrix_job_runs_every_named_command_and_its_members_wait_for_them():
    """si#993 beside si#992: an aggregate's matrix job is a cell job too, so it runs the whole list, and a member
    waits for each preparation step's success (review of #1025: the merge kept only the first). A `python:` axis:
    a `platforms:` one runs none of them since si#1247 (`test_an_aggregate_platforms_cell_job_runs_no_named_command`)."""
    text = _text("prepare: [support install, support warm]").replace(
        "      one: { command: ship, unattended: true }\n",
        "      one: { command: ship, unattended: true }\n      also: { command: ship, unattended: true }\n"
        "      chain: { depends_on: [one, also], help: \"The chain.\", ci: { python: [\"3.12\"] } }\n").replace(
        'two: { command: ship, level: system, type: functional, unattended: true, ci: { python: ["3.12"] } }', "two: { command: ship, level: system, type: functional, unattended: true }")
    jobs, _ = _jobs(text)
    job = jobs["build-chain-python"]
    assert [(step["id"], step["run"]) for step in job["steps"]
            if str(step.get("id", "")).startswith("prepare_install")] == [
        ("prepare_install", "exec ./demo.sh support install"),
        ("prepare_install_2", "exec ./demo.sh support warm")]
    member = next(step for step in job["steps"] if step.get("run", "").endswith("build also"))
    assert "steps.prepare_install_2.outcome == 'success'" in member["if"]


# --- F5 (Marco, 2026-12-08): every derived job that runs leaves, release.yml's too ---------------------------


def _release_jobs(text: str, product: str) -> dict:
    """release.yml for `text` as the renderer writes it, parsed, its jobs by key."""
    from simplon.manifest import artifactsection
    from simplon.tasks import releasepipeline
    loaded = manifest_mod.load(text, catalogue=catalogue.load(), manifest_path=f"{product}.yaml")
    data = yaml.safe_load(text)
    entry = next((w for w in workflowgen.parse(data) if w.key == workflowgen.RELEASE_KEY), None)
    release = releasepipeline.to_workflow(releasepipeline.derive(loaded, data, entry), loaded, data, entry,
                                          product=product)
    return yaml.safe_load(workflowgen.render(release, manifest=loaded, product=product, source=f"{product}.yaml",
                                             artifacts=artifactsection.declared(data),
                                             reports=workflowgen.report_dir(data) if "suites" in data else None)
                          )["jobs"]


def _naming(text: str, prepare: str) -> str:
    """`text` with `prepare:` under its top-level `ci:`."""
    assert "\nci:\n" in text
    return text.replace("\nci:\n", f"\nci:\n  {prepare}\n", 1)


def _launcher_runs(job: dict, product: str) -> list[str]:
    prefix = f"exec ./{product}.sh "
    return [step["run"].removeprefix(prefix) for step in job["steps"]
            if isinstance(step.get("run"), str) and step["run"].startswith(prefix)]


def _simplon_text() -> str:
    return ownmanifest.TEXT


def _promotion_text() -> str:
    import test_release_promotion
    return test_release_promotion._product()


@pytest.mark.parametrize("text, product, jobs", [
    (_simplon_text, "simplon", ("release", "artifacts", "docs")),
    (_promotion_text, "app", ("release", "open-vsx")),
], ids=["release-artifacts-docs", "promotion"])
def test_every_release_job_that_runs_leaves_runs_the_named_commands_first(text, product, jobs):
    """F5: `ci: prepare:` holds release.yml's `release`, `artifacts`, promotion and `docs` jobs as it holds ci.yml's:
    the named commands run, in order, before the first command of the job. `pages` runs no command and gets none."""
    rendered = _release_jobs(_naming(text(), "prepare: [support install]"), product)
    for key in jobs:
        runs = _launcher_runs(rendered[key], product)
        assert runs[:1] == ["support install"] and runs.count("support install") == 1, (key, runs)
    for key in ("pages", "rollout"):
        assert key not in rendered or _launcher_runs(rendered[key], product) == []


def test_two_named_commands_run_in_order_in_the_release_job():
    rendered = _release_jobs(_naming(_promotion_text(), "prepare: [support github workflows, support install]"),
                             "app")
    assert _launcher_runs(rendered["release"], "app")[:2] == ["support github workflows", "support install"]


def test_the_preparation_runs_after_the_launcher_is_provisioned_and_before_the_cut():
    """A failed preparation stops the release before the tag exists: it carries no `if:`, and the cut comes after."""
    steps = _release_jobs(_naming(_promotion_text(), "prepare: [support install]"), "app")["release"]["steps"]
    names = [step.get("name") or step.get("run") for step in steps]
    at = names.index("exec ./app.sh support install")
    assert names.index("Provision the launcher before any step holds a token") < at
    assert at < names.index("Cut the tag in this checkout")
    assert "if" not in steps[at] and "continue-on-error" not in steps[at]


def _on_a_platform_runner(text: str) -> str:
    """`text` with its top-level `runner:` the platform kind `github-macos-arm64`, written or replaced."""
    return yaml.safe_dump({**yaml.safe_load(text), "runner": "github-macos-arm64"}, sort_keys=False)


@pytest.mark.parametrize("text, product, hosted", [
    (_simplon_text, "simplon", ()),
    (_promotion_text, "app", ("release", "open-vsx")),
], ids=["release-artifacts-docs", "promotion"])
def test_on_a_platform_runner_neither_ci_yml_nor_release_yml_prepares(text, product, hosted):
    """si#1247 review: the product's own `runner:` a platform kind. ci.yml's main job ran no `ci: prepare:` command
    there (`cipipeline._install`) while release.yml's `release`, `artifacts`, promotion and `docs` jobs still did
    (`releasepipeline._prepare`), which split the two runs of one declaration. Neither prepares now. The machine
    decides, per job: simplon's release aggregate names a Linux `ci: runner:` of its own, so its `release`,
    `artifacts` and `docs` jobs run there and keep their preparation."""
    written = _on_a_platform_runner(_naming(text(), "prepare: [support install]"))
    rendered = _release_jobs(written, product)
    on_cell = {key for key, job in rendered.items() if job.get("runs-on") == "macos-latest"}
    assert set(hosted) <= on_cell
    for key, job in rendered.items():
        runs = [step["run"] for step in job["steps"] if str(step.get("run", "")).endswith(" support install")]
        if key in on_cell:
            assert runs == [], key
        elif key not in ("pages", "rollout", "test-report"):
            assert len(runs) == 1, key
    loaded = _load_as(written, product)
    workflow = cipipeline.to_workflow(cipipeline.derive(loaded, yaml.safe_load(written)), loaded,
                                      yaml.safe_load(written), product=product)
    out = workflowgen.render(workflow, manifest=loaded, product=product, source=f"{product}.yaml",
                             artifacts=artifactsection.declared(yaml.safe_load(written)), reports="tests/reports")
    ci = yaml.safe_load(out)["jobs"]["ci"]
    assert ci["runs-on"] == "macos-latest"
    assert not any(str(step.get("run", "")).endswith(" support install") for step in ci["steps"])
    assert "si#1247: this job runs on a platform cell" in out


def _load_as(text: str, product: str) -> manifest_mod.Manifest:
    return manifest_mod.load(text, catalogue=catalogue.load(), manifest_path=f"{product}.yaml")


@pytest.mark.parametrize("text, product", [(_simplon_text, "simplon"), (_promotion_text, "app")],
                         ids=["release-artifacts-docs", "promotion"])
def test_without_the_key_no_release_job_prepares(text, product):
    rendered = _release_jobs(text(), product)
    assert all("support install" not in _launcher_runs(job, product) for job in rendered.values())


# --- si#1370: the preparation step carries the `env:` of the leaves it runs -----------------------------------

_A, _B = "${{ secrets.A_TOKEN }}", "${{ secrets.B_TOKEN }}"


def _passing(text: str, *, warm: str = "env: { pass: [A_TOKEN] }", more: str = "") -> str:
    """`text` with `support warm` declaring `warm`, and the commands `more` beside it."""
    line = "    warm: { command: ship }\n"
    assert line in text
    return text.replace(line, f"    warm: {{ command: ship, {warm} }}\n{more}")


def _prepare_envs(jobs: dict, words: str) -> dict[str, object]:
    """The `env:` of the step that runs `words`, by job, for each job that has one."""
    return {key: step.get("env") for key, job in jobs.items() for step in job.get("steps", ())
            if str(step.get("run", "")).endswith(f" {words}")}


@pytest.mark.parametrize("runner", ["{ kind: self-hosted-debian, labels: box }", "github-ubuntu"])
def test_the_step_carries_the_commands_secrets_in_the_main_job_and_a_cell(runner):
    text = _passing(_text("prepare: [support warm, support install]")) + f"runner: {runner}\n"
    jobs, _ = _jobs(text)
    assert _prepare_envs(jobs, "support warm") == {"ci": {"A_TOKEN": _A}, "test-two-python": {"A_TOKEN": _A}}
    assert _prepare_envs(jobs, "support install") == {"ci": None, "test-two-python": None}


def test_the_step_carries_them_in_a_cadence_file_and_a_gates_file():
    text = _passing(_text("prepare: [support warm]")).replace(
        'two: { command: ship, level: system, type: functional, unattended: true, ci: { python: ["3.12"] } }',
        "x: { command: ship, level: system, type: functional, unattended: true }\n      y: { command: ship, level: system, type: functional, unattended: true, ci: { cadence: nightly } }\n"
        '      lab: { depends_on: [x], help: "Lab.", ci: { gate: { label: lab } } }')
    for name in ("ci-nightly.yml", "ci-test-lab.yml"):
        envs = _prepare_envs(_file(text, name)["jobs"], "support warm")
        assert list(envs.values()) == [{"A_TOKEN": _A}], name


def test_a_prepared_aggregate_carries_the_secrets_of_every_leaf():
    text = _passing(_text("prepare: [support both]"), more=(
        "    cool: { command: ship, env: { pass: [B_TOKEN, A_TOKEN] } }\n"
        '    both: { depends_on: [warm, cool], help: "Both." }\n'))
    assert _prepare_envs(_jobs(text)[0], "support both")["ci"] == {"A_TOKEN": _A, "B_TOKEN": _B}


def test_a_prepared_leaf_that_plans_runs_its_whole_plan_with_the_secrets_of_all_of_it():
    """No `DELIVERY_PLANNED` (si#1126): nothing ran its dependencies before it, so it is no step of a plan."""
    text = _passing(_text("prepare: [support cool]"),
                    more="    cool: { command: ship, depends_on: [warm], env: { pass: [B_TOKEN] } }\n")
    assert _prepare_envs(_jobs(text)[0], "support cool")["ci"] == {"A_TOKEN": _A, "B_TOKEN": _B}


def test_the_step_carries_the_leafs_ci_env_literals_as_its_derived_step_does():
    text = _text("prepare: [build one]").replace(
        "one: { command: ship, unattended: true }", "one: { command: ship, unattended: true, ci: { env: { MODE: fast } } }")
    steps = [step for step in _jobs(text)[0]["ci"]["steps"] if str(step.get("run", "")).endswith(" build one")]
    assert [step["env"] for step in steps] == [{"MODE": "fast"}] * 2


def test_two_leaves_that_want_one_name_with_two_values_are_refused_naming_the_key():
    text = _text("prepare: [build both]").replace(
        "one: { command: ship, unattended: true }",
        "one: { command: ship, unattended: true, ci: { env: { MODE: fast } } }\n"
        "      also: { command: ship, unattended: true, ci: { env: { MODE: slow } } }\n"
        '      both: { depends_on: [one, also], help: "Both." }')
    with pytest.raises(ValueError, match=r"`ci: prepare:` names `build both`.* MODE .*one step"):
        _jobs(text)


def test_a_secret_no_workflow_could_fill_is_refused_naming_the_key():
    text = _passing(_text("prepare: [support warm]"), warm="env: { pass: [GITHUB_PAT] }")
    with pytest.raises(ValueError, match=r"`ci: prepare:` names `support warm`.*'support warm' passes GITHUB_PAT"):
        _jobs(text)


def _promotion_passing(name: str = "A_TOKEN") -> str:
    data = yaml.safe_load(_promotion_text())
    data["commands"] = {**data.get("commands", {}), "warmer": {"impl": "simplon.test_impls:nullary", "help": "Warm."}}
    data.setdefault("support", {}).setdefault("tasks", {})["warm"] = {"command": "warmer", "env": {"pass": [name]}}
    data["ci"]["prepare"] = ["support warm"]
    return yaml.safe_dump(data, sort_keys=False)


def test_every_release_job_that_prepares_carries_them_and_the_release_job_checks_them_first():
    jobs = _release_jobs(_promotion_passing(), "app")
    envs = _prepare_envs(jobs, "support warm")
    assert {"release", "open-vsx"} <= set(envs) and all(env == {"A_TOKEN": _A} for env in envs.values())
    names = [step.get("name") for step in jobs["release"]["steps"]]
    check = jobs["release"]["steps"][names.index("Check the secrets every `env: pass:` step needs")]
    assert check["env"]["SET_A_TOKEN"] == "${{ secrets.A_TOKEN != '' }}" and "support warm" in check["run"]


def test_a_secret_no_release_could_fill_is_refused_naming_the_key():
    with pytest.raises(ValueError, match=r"`ci: prepare:` names `support warm`.*passes GITHUB_PAT"):
        _release_jobs(_promotion_passing("GITHUB_PAT"), "app")


def test_a_release_per_platform_carries_and_checks_them_too():
    """`releasecells`: the job after the cells prepares; the check stands in `plan`, before a cell costs a minute."""
    import test_release_cells
    text = test_release_cells._text().replace("\nci:\n", (
        "\nsupport:\n  tasks:\n    warm: { command: make, env: { pass: [A_TOKEN] } }\nci:\n  prepare: [support warm]\n"), 1)
    jobs = test_release_cells._release(text)["jobs"]
    envs = _prepare_envs(jobs, "support warm")
    assert envs and all(env == {"A_TOKEN": _A} for env in envs.values())
    assert any("SET_A_TOKEN" in step.get("env", {}) for step in jobs["plan"]["steps"])
