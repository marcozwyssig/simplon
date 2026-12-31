"""si#874: `merge: auto` derives `.github/workflows/auto-merge.yml` through the workflow model.

`automerge.derive` builds a `workflowschema.Workflow` (the `workflow_run` trigger, the
workflow's permissions, the job's condition, the kernel step `auto-merge`), and `cipipeline.to_workflow` renders
it, the kernel step as the generated `MERGE_SCRIPT` with its environment. The script itself is
test_automerge_script.py's.
"""
from __future__ import annotations

import pytest
import yaml

from simplon.manifest import catalogue
from simplon.manifest import load as manifest

from conftest import ROOT

#: Which steps a manifest gives is said exactly here; the report the kernel adds has `test_placed_report.py`.
pytestmark = pytest.mark.usefixtures("no_placed_report")

#: netctl-shaped: a self-hosted machine, a push leaf, and a gate on `test lab` with a label.
_NETCTL = """
words: 2
commands:
  ship: { impl: "simplon.test_impls:nullary", help: "Ship." }
runner: { kind: self-hosted-debian, labels: ghr-1 }
%(merge)s
ci:
  test:
    tasks:
      unit: { command: ship, level: unit, type: functional, unattended: true }
      system: { command: ship, level: system, type: functional, unattended: true }
      lab:
        depends_on: [system]
        help: "Lab."
        ci:
          gate: { paths: ["src/**"], label: needs-lab }
%(tail)s"""

_PATH = ".github/workflows/auto-merge.yml"
_GOLDEN = ROOT / "src/python/tests/fixtures/workflows/auto-merge.golden.yml"


def _text(merge: str = "merge: auto", tail: str = "") -> str:
    return _NETCTL % {"merge": merge, "tail": tail}


def _workflows(text: str, root=None):
    from simplon.tasks import cipipeline
    loaded = manifest.load(text, catalogue=catalogue.load(), manifest_path="netctl.yaml")
    return loaded, {wf.path: wf for wf in cipipeline.workflows(loaded, yaml.safe_load(text), product="netctl",
                                                               read=_reader(root))}


def _reader(root):
    """What `support github workflows` hands in: the hand-written trigger workflows read under `root`."""
    from simplon.tasks import automerge
    return None if root is None else (lambda workflow, role: automerge.read_declined(workflow, role, root=root))


def _rendered(text: str | None = None, path: str = _PATH, root=None) -> str:
    from simplon.tasks import workflowgen
    loaded, files = _workflows(text or _text(), root)
    return workflowgen.render(files[path], manifest=loaded, product="netctl", source="netctl.yaml", artifacts={})


def _doc(text: str | None = None, root=None) -> dict:
    return yaml.safe_load(_rendered(text, root=root))


def _merge_step(doc: dict) -> dict:
    from simplon.model import automerge as policy
    return next(step for step in doc["jobs"]["auto-merge"]["steps"] if step.get("run") == policy.MERGE_SCRIPT)


def test_golden():
    assert _rendered() == _GOLDEN.read_text(encoding="utf-8")


def test_derive_is_a_workflow_model():
    from simplon.model import workflowschema
    from simplon.tasks import automerge, cipipeline
    text = _text()
    loaded = manifest.load(text, catalogue=catalogue.load(), manifest_path="netctl.yaml")
    data = yaml.safe_load(text)
    files = {wf.key: wf for wf in cipipeline.workflows(loaded, data, product="netctl")}
    derivation = automerge.derive(loaded, data, files["ci"], {"ci-test-lab": files["ci-test-lab"]})
    assert isinstance(derivation.model, workflowschema.Workflow)
    assert (derivation.model.title, derivation.model.path) == ("auto-merge", _PATH)
    assert [step.kernel_step for job in derivation.model.job for step in job.step] == ["auto-merge"]


def test_triggers():
    doc = _doc()
    on = doc[True]  # YAML 1.1 reads the bare key `on` as a bool
    # si#874, Marco 2026-11-25: no label trigger. GitHub blocks `pull_request_target` by default in public
    # repositories from 2026-12-02; a pull request labelled after its runs are green needs a CI re-run.
    assert on == {"workflow_run": {"workflows": ["ci", "ci-test-lab"], "types": ["completed"]}}
    assert doc["jobs"]["auto-merge"]["if"] == (
        "github.event.workflow_run.conclusion == 'success' && github.event.workflow_run.event != 'schedule'")


def test_permissions():
    doc = _doc()
    assert doc["permissions"] == {"contents": "write", "pull-requests": "write", "actions": "write",
                                  "issues": "write"}


def test_concurrency_is_the_jobs_keyed_on_the_head_commit():
    """Workflow-level concurrency is taken before the job's `if:`, so every labeled event and every completion,
    red ones too, would take the group and could displace a real pending run (GitHub keeps one pending run per
    group). Only a job that passes its `if:` takes a job-level group; one per head branch and commit."""
    from simplon.model import automerge as policy
    doc = _doc()
    given = {name: expression for name, expression, *_ in policy.INPUTS}
    assert "concurrency" not in doc
    # two branches with one head commit must not share a group, so the branch is in the key as well
    assert doc["jobs"]["auto-merge"]["concurrency"] == {"group": f"auto-merge-{given['BRANCH']}-{given['SHA']}",
                                                        "cancel-in-progress": False}
    assert (given["BRANCH"], given["SHA"]) == ("${{ github.event.workflow_run.head_branch }}",
                                               "${{ github.event.workflow_run.head_sha }}")


def test_no_checkout_and_env():
    from simplon.model import automerge as policy
    doc = _doc()
    job = doc["jobs"]["auto-merge"]
    assert job["runs-on"] == "ghr-1"
    assert isinstance(job["timeout-minutes"], int)
    assert not any(str(step.get("uses", "")).startswith("actions/checkout") for step in job["steps"])
    assert not any("netctl.sh" in str(step.get("run", "")) for step in job["steps"])
    env = _merge_step(doc)["env"]
    assert list(env) == [name for name, *_ in policy.INPUTS]
    assert {name: env[name] for name, expression, *_ in policy.INPUTS if expression} == {
        name: expression for name, expression, *_ in policy.INPUTS if expression}
    assert {name: env[name] for name, expression, *_ in policy.INPUTS if not expression} == {
        "CI_WORKFLOW": "ci.yml", "TRIGGERS": "ci.yml ci-test-lab.yml", "GATES": "ci-test-lab.yml needs-lab",
        "DERIVED_GATES": "ci-test-lab.yml"}


def test_a_gate_without_synchronize_keeps_only_the_label_rule():
    """si#1058: a gate with `synchronize: false` runs on no push, so a head after one has no run of it by design and
    rule `derived-gate-ran` would hold every such pull request forever. It leaves DERIVED_GATES and stays a trigger
    and in GATES, so its label still holds a head no run of it looked at."""
    text = _text().replace("label: needs-lab }", "label: needs-lab, synchronize: false }")
    assert text != _text()
    env = _merge_step(_doc(text))["env"]
    assert (env["TRIGGERS"], env["GATES"], env["DERIVED_GATES"]) == (
        "ci.yml ci-test-lab.yml", "ci-test-lab.yml needs-lab", "")


def test_rule_comments_come_from_the_policy():
    from simplon.model import automerge as policy
    flat = " ".join(line.lstrip("# ").strip() for line in _rendered().splitlines() if line.lstrip().startswith("#"))
    for key, reason, source in policy.RULES:
        assert key in flat and source in flat
        assert " ".join(reason.split()) in flat, key


_OWN_CI = """workflows:
  ci:
    exception: "a test fixture"
    path: .github/workflows/build.yml
    name: Build and test
    on: { pull_request: null, %s }
    jobs:
      test: { runs-on: ubuntu-latest, steps: [ { command: test unit } ] }
"""


def test_declared_ci_workflow_is_the_trigger():
    doc = _doc(_text(tail=_OWN_CI % "workflow_dispatch: null"))
    assert doc[True]["workflow_run"]["workflows"] == ["Build and test", "ci-test-lab"]
    env = _merge_step(doc)["env"]
    assert (env["CI_WORKFLOW"], env["TRIGGERS"]) == ("build.yml", "build.yml ci-test-lab.yml")


def test_ci_without_dispatch_is_refused():
    with pytest.raises(ValueError, match=r"merge: auto.*`ci`.*no `workflow_dispatch`.*Add `workflow_dispatch`"):
        _workflows(_text(tail=_OWN_CI % "push: null"))


_HANDWRITTEN_CI = "workflows:\n  ci: { exception: \"ours\" }\n"
_HANDWRITTEN_LAB = "workflows:\n  ci-test-lab: { exception: \"ours\" }\n"


def _own_file(root, name: str, text: str) -> None:
    path = root / ".github/workflows" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def test_handwritten_ci_is_read_from_its_file(tmp_path):
    # `on:` bare, as a hand-written file has it: YAML 1.1 reads the key as True
    _own_file(tmp_path, "ci.yml", "name: CI\non:\n  pull_request:\n  workflow_dispatch:\njobs: {}\n")
    doc = _doc(_text(tail=_HANDWRITTEN_CI), root=tmp_path)
    assert doc[True]["workflow_run"]["workflows"] == ["CI", "ci-test-lab"]
    assert _merge_step(doc)["env"]["CI_WORKFLOW"] == "ci.yml"


def test_handwritten_ci_without_dispatch_is_refused(tmp_path):
    _own_file(tmp_path, "ci.yml", "name: CI\non: [pull_request, push]\njobs: {}\n")
    with pytest.raises(ValueError, match=r"no `workflow_dispatch` trigger"):
        _workflows(_text(tail=_HANDWRITTEN_CI), tmp_path)


def test_handwritten_gate_is_read_from_its_file(tmp_path):
    _own_file(tmp_path, "ci-test-lab.yml", "name: Lab\non: workflow_dispatch\njobs: {}\n")
    doc = _doc(_text(tail=_HANDWRITTEN_LAB), root=tmp_path)
    assert doc[True]["workflow_run"]["workflows"] == ["ci", "Lab"]
    env = _merge_step(doc)["env"]
    assert (env["TRIGGERS"], env["GATES"]) == ("ci.yml ci-test-lab.yml", "ci-test-lab.yml needs-lab")
    # a hand-written gate may run on its label or a schedule only: it is no derived gate, which must have a run
    assert env["DERIVED_GATES"] == ""


def test_handwritten_file_absent_is_refused(tmp_path):
    with pytest.raises(ValueError, match=r"merge: auto.*`ci-test-lab`.*hand-written.*no file at "
                                         r"\.github/workflows/ci-test-lab\.yml"):
        _workflows(_text(tail=_HANDWRITTEN_LAB), tmp_path)


def test_handwritten_file_outside_the_root_is_refused(tmp_path):
    outside = tmp_path / "elsewhere.yml"
    outside.write_text("name: CI\non: workflow_dispatch\njobs: {}\n", encoding="utf-8")
    root = tmp_path / "product"
    (root / ".github/workflows").mkdir(parents=True)
    (root / ".github/workflows/ci.yml").symlink_to(outside)
    with pytest.raises(ValueError, match=r"merge: auto.*`ci`.*\.github/workflows/ci\.yml.*outside the product root"):
        _workflows(_text(tail=_HANDWRITTEN_CI), root)


def test_handwritten_file_without_name_is_refused(tmp_path):
    _own_file(tmp_path, "ci.yml", "on: [pull_request, workflow_dispatch]\njobs: {}\n")
    with pytest.raises(ValueError, match=r"merge: auto.*`ci`.*no `name:`.*Add a `name:`"):
        _workflows(_text(tail=_HANDWRITTEN_CI), tmp_path)


def test_handwritten_file_that_is_no_mapping_is_refused(tmp_path):
    _own_file(tmp_path, "ci.yml", "- just\n- a list\n")
    with pytest.raises(ValueError, match=r"merge: auto.*`ci`.*is not a workflow"):
        _workflows(_text(tail=_HANDWRITTEN_CI), tmp_path)


def test_check_goes_red_when_the_handwritten_name_changes(tmp_path):
    from simplon.tasks import cipipeline, workflowgen
    text = _text(tail=_HANDWRITTEN_CI)
    _own_file(tmp_path, "ci.yml", "name: CI\non: [pull_request, workflow_dispatch]\njobs: {}\n")
    loaded = manifest.load(text, catalogue=catalogue.load(), manifest_path="netctl.yaml")

    def check():
        files = cipipeline.workflows(loaded, yaml.safe_load(text), product="netctl", read=_reader(tmp_path))
        return files, workflowgen.check(files, tmp_path, manifest=loaded, product="netctl", source="netctl.yaml",
                                        artifacts={})

    files, _ = check()
    workflowgen.write(files, tmp_path, manifest=loaded, product="netctl", source="netctl.yaml", artifacts={})
    assert _PATH in check()[1].agreed
    _own_file(tmp_path, "ci.yml", "name: Continuous\non: [pull_request, workflow_dispatch]\njobs: {}\n")
    assert [drift.path for drift in check()[1].drifted] == [_PATH]


def test_the_merge_job_has_no_reap_step():
    from simplon.model import automerge as policy
    from simplon.tasks import workflowgen
    doc = _doc()
    assert not any(step.get("name") == workflowgen.REAP_NAME for step in doc["jobs"]["auto-merge"]["steps"])
    assert [step["name"] for step in doc["jobs"]["auto-merge"]["steps"]] == [policy.STEP_NAME]
    # every other derived job keeps it
    for path in (".github/workflows/ci.yml", ".github/workflows/ci-test-lab.yml"):
        other = yaml.safe_load(_rendered(path=path))
        assert all(job["steps"][0]["name"] == workflowgen.REAP_NAME for job in other["jobs"].values()), path


def test_condition_and_permissions_are_the_policys():
    from simplon.model import automerge as policy
    doc = _doc()
    assert doc["jobs"]["auto-merge"]["if"] == policy.CONDITION
    assert doc["permissions"] == {scope: access for scope, access, _ in policy.PERMISSIONS}


def test_no_ci_workflow_is_refused():
    # Every push leaf is a gate member and another workflow is declared, so no ci.yml is derived and none declared.
    text = _text(tail="workflows:\n  docs:\n    exception: ours\n    jobs:\n      d: { runs-on: ubuntu-latest, steps: [ { command: test system } ] }\n"
                 ).replace("      unit: { command: ship, level: unit, type: functional, unattended: true }\n", "")
    with pytest.raises(ValueError, match=r"merge: auto.*no CI workflow.*nothing gates the merge"):
        _workflows(text)


def test_declared_auto_merge_switches_it_off():
    _, files = _workflows(_text(tail="workflows:\n  auto-merge: { exception: \"ours\" }\n"))
    assert files[_PATH].exception == "ours"
    assert not files[_PATH].derived


def test_no_merge_section_is_byte_identical():
    _, without = _workflows(_text(merge=""))
    assert _PATH not in without
    _, with_merge = _workflows(_text())
    assert set(with_merge) - set(without) == {_PATH}
    for path in without:
        assert _rendered(_text(), path) == _rendered(_text(merge=""), path), path
