"""The product's `runner:` section, read by `simplon.tasks.cipipeline` (si#858)."""
from __future__ import annotations

import dataclasses
import json
import textwrap

import pytest
import yaml

from simplon.manifest import artifactsection, catalogue, context, load as manifest_mod
from simplon.model import workflowschema
from simplon.model.work import CiMatrix
from simplon.tasks import cipipeline, workflowgen
from simplon.tasks import workflows as workflows_task

#: Which steps a manifest gives is said exactly here; the report the kernel adds has `test_placed_report.py`.
pytestmark = pytest.mark.usefixtures("no_placed_report")


def test_no_runner_means_github_ubuntu() -> None:
    runner, labels = cipipeline.runner_of({})
    assert runner.kind == "github-ubuntu"
    assert labels == ("ubuntu-latest",)


def test_a_self_hosted_runner_names_its_labels() -> None:
    runner, labels = cipipeline.runner_of({"runner": {"kind": "self-hosted-debian", "labels": "ghr-8"}})
    assert runner.kind == "self-hosted-debian"
    assert labels == ("ghr-8",)


def test_a_self_hosted_runner_without_labels_is_refused() -> None:
    with pytest.raises(ValueError, match="carries no label of its own"):
        cipipeline.runner_of({"runner": "self-hosted-debian"})


# --- the leaves, and their order (si#858 task 5) ---------------------------------------------------------

_HEAD = """
words: 2
commands:
  ship: { impl: "simplon.test_impls:nullary", help: "Ship." }
artifacts:
  doc: { kind: file, path: build/doc.txt }
  note: { kind: file, path: build/note.txt, registry: ghcr.io/o/note }
  img: { kind: image, dockerfile: Dockerfile, context: ., registry: ghcr.io/o, repository: img }
"""


def _text(body: str) -> str:
    return _HEAD + textwrap.dedent(body)


def _load(body: str):
    return manifest_mod.load(_text(body), catalogue=catalogue.load(), manifest_path="demo.yaml")


_DECLARED = artifactsection.declared(yaml.safe_load(_HEAD))


def _words(selection) -> list[str]:
    return [leaf.words for leaf in selection.leaves]


def test_leaves_come_in_manifest_order():
    loaded = _load("""
        ci:
          build:
            tasks:
              one: { command: ship, level: system, type: functional, unattended: true }
              two: { command: ship, level: system, type: functional, unattended: true }
          test:
            tasks:
              three: { command: ship, level: system, type: functional, unattended: true }
        """)
    assert _words(cipipeline.select(loaded, artifacts=_DECLARED, data={})) == ["build one", "build two", "test three"]


_PORTS = """
        ci:
          build:
            tasks:
              t-consume: { command: "toolchain:run", unattended: true, consumes: { source: doc } }
              a: { command: ship, level: system, type: functional, unattended: true }
              b-produce: { command: "toolchain:run", unattended: true, produces: { out: doc } }
              c: { command: ship, level: system, type: functional, unattended: true }
        """


def test_a_consumer_moves_after_its_producer_and_nothing_else_moves():
    loaded = _load(_PORTS)
    assert _words(cipipeline.select(loaded, artifacts=_DECLARED, data={})) == [
        "build a", "build b-produce", "build t-consume", "build c"]


def test_aggregates_are_not_leaves():
    loaded = _load("""
        ci:
          test:
            tasks:
              one: { command: ship, level: system, type: functional, unattended: true }
              all: { depends_on: [one], help: "All." }
        """)
    assert _words(cipipeline.select(loaded, artifacts=_DECLARED, data={})) == ["test one"]


def test_an_attended_leaf_is_skipped_with_the_reason():
    loaded = _load("""
        ci:
          test:
            tasks:
              one: { command: ship, level: system, type: functional, unattended: true }
              walk: { command: ship, level: system, type: functional, unattended: false }
        """)
    selection = cipipeline.select(loaded, artifacts=_DECLARED, data={})
    assert _words(selection) == ["test one"]
    assert [(s.words, s.reason) for s in selection.skipped] == [("test walk", cipipeline.ATTENDED)]


def test_a_ci_skip_is_skipped_with_its_reason():
    loaded = _load("""
        ci:
          test:
            tasks:
              lab: { command: ship, level: system, type: functional, unattended: true, ci: { skip: "needs the lab" } }
              walk: { command: ship, level: system, type: functional, unattended: false }
              one: { command: ship, level: system, type: functional, unattended: true }
        """)
    selection = cipipeline.select(loaded, artifacts=_DECLARED, data={})
    assert _words(selection) == ["test one"]
    assert [(s.words, s.reason) for s in selection.skipped] == [
        ("test lab", "needs the lab"), ("test walk", cipipeline.ATTENDED)]


def test_an_undeclared_unattended_is_refused():
    loaded = _load("""
        ci:
          test:
            tasks:
              one: { command: ship, level: system, type: functional }
        """)
    with pytest.raises(ValueError, match="'test one' does not say whether it can run with nobody watching"):
        cipipeline.select(loaded, artifacts=_DECLARED, data={})


def test_a_nested_group_leaf_is_selected():
    nested = catalogue.loads(textwrap.dedent("""
        groups:
          ci:
            transparent: true
            groups:
              build: { help: "Produce the artefacts." }
              test:
                help: "Verify them."
                groups:
                  lab: { help: "Needs the lab." }
        """))
    loaded = manifest_mod.load(_text("""
        ci:
          test:
            tasks:
              one: { command: ship, level: system, type: functional, unattended: true }
            groups:
              lab:
                tasks:
                  smoke: { command: ship, level: system, type: functional, unattended: true }
        """), catalogue=nested, manifest_path="demo.yaml")
    assert _words(cipipeline.select(loaded, artifacts=_DECLARED, data={})) == ["test one", "test lab smoke"]


def test_cd_groups_are_not_selected():
    loaded = _load("""
        ci:
          test:
            tasks:
              one: { command: ship, level: system, type: functional, unattended: true }
        cd:
          deploy:
            tasks:
              up: { command: ship, unattended: true }
              walk: { command: ship, level: system, type: functional, unattended: false }
        """)
    selection = cipipeline.select(loaded, artifacts=_DECLARED, data={})
    assert _words(selection) == ["test one"]
    assert selection.skipped == ()


def test_a_port_cycle_is_refused_naming_the_loop():
    loaded = _load("""
        ci:
          build:
            tasks:
              pack: { command: "toolchain:run", unattended: true, consumes: { source: img }, produces: { out: doc } }
              image: { command: "toolchain:run", unattended: true, consumes: { source: doc }, produces: { out: img } }
        """)
    with pytest.raises(ValueError, match="cycle") as raised:
        cipipeline.select(loaded, artifacts=_DECLARED, data={})
    for named in ("'build pack'", "'build image'", "'doc'", "'img'"):
        assert named in str(raised.value)


_SKIPPED_PRODUCER = """
        ci:
          test:
            tasks:
              t-consume: { command: "test:file", level: system, unattended: true, consumes: { file: doc } }
          build:
            tasks:
              b-produce:
                { command: "build:fetch", unattended: true, produces: { file: doc }, ci: { skip: "needs the lab" } }
        """


def test_a_consumer_of_a_skipped_producer_is_refused():
    loaded = _load(_SKIPPED_PRODUCER)
    with pytest.raises(ValueError, match="'test t-consume' consumes 'doc'.*'build b-produce'.*needs the lab"):
        cipipeline.select(loaded, artifacts=_DECLARED, data={})


def test_an_artifact_with_a_registry_is_exempt_when_the_registry_is_known():
    body = _SKIPPED_PRODUCER.replace("file: doc", "file: note")
    loaded = _load(body)
    artifacts = artifactsection.declared(yaml.safe_load(_text(body)))
    assert _words(cipipeline.select(loaded, artifacts=artifacts, data={})) == ["test t-consume"]
    with pytest.raises(ValueError, match="consumes 'note'"):
        cipipeline.select(loaded, artifacts={}, data={})


def test_a_skip_wins_over_an_undeclared_unattended():
    loaded = _load("""
        ci:
          test:
            tasks:
              lab: { command: ship, level: system, type: functional, ci: { skip: "needs the lab" } }
              one: { command: ship, level: system, type: functional, unattended: true }
        """)
    selection = cipipeline.select(loaded, artifacts=_DECLARED, data={})
    assert _words(selection) == ["test one"]
    assert [(s.words, s.reason) for s in selection.skipped] == [("test lab", "needs the lab")]


def test_a_consumer_whose_only_producer_is_in_cd_is_refused():
    loaded = _load("""
        ci:
          test:
            tasks:
              t-consume: { command: "test:file", level: system, unattended: true, consumes: { file: doc } }
        cd:
          deploy:
            tasks:
              b-produce: { command: "toolchain:run", unattended: true, produces: { out: doc } }
        """)
    with pytest.raises(ValueError, match="'test t-consume' consumes 'doc'.*'deploy b-produce'.*not a CI leaf "
                                         r"\(it is in the 'deploy' group\)"):
        cipipeline.select(loaded, artifacts=_DECLARED, data={})


def test_a_leaf_that_consumes_what_it_produces_is_a_one_leaf_cycle():
    loaded = _load("""
        ci:
          build:
            tasks:
              loop: { command: "toolchain:run", unattended: true, consumes: { source: doc }, produces: { out: doc } }
        """)
    with pytest.raises(ValueError, match="cycle.*'build loop' consumes 'doc' from 'build loop'"):
        cipipeline.select(loaded, artifacts=_DECLARED, data={})


# --- the derived workflow, as a model and as a rendered file (si#858 task 6) -----------------------------

_SUITES = """
suites:
  reports: tests/reports
  runs:
    - { name: unit, level: unit, type: functional, command: "test one", results: clear }
"""

_SELF_HOSTED = """
runner: { kind: self-hosted-debian, labels: ghr-8 }
support:
  groups:
    runner:
      tasks:
        docker-preflight: { command: "runner:docker-preflight" }
        disk-preflight: { command: "runner:disk-preflight" }
        disk-cleanup: { command: "runner:disk-cleanup" }
"""

_TOOLCHAINS = """
toolchains:
  - python
"""


def _preparing(body: str) -> str:
    """`body` dedented, its top-level `ci:` naming `support install` in `ci: prepare:` (si#992), the one way a
    derived job prepares since si#1003."""
    text = textwrap.dedent(body)
    assert "\nci:\n" in text, text
    return text.replace("\nci:\n", "\nci:\n  prepare: [support install]\n", 1)


def _rendered(body: str, *extra: str) -> tuple[dict, str]:
    """The derived ci.yml for `_HEAD` + `body` + `extra`, rendered and read back."""
    text = _text(body) + "".join(textwrap.dedent(part) for part in extra)
    loaded = manifest_mod.load(text, catalogue=catalogue.load(), manifest_path="demo.yaml")
    data = yaml.safe_load(text)
    workflow = cipipeline.to_workflow(cipipeline.derive(loaded, data), loaded, data, product="demo")
    out = workflowgen.render(workflow, manifest=loaded, product="demo", source="demo.yaml",
                             artifacts={}, reports="tests/reports")
    return yaml.safe_load(out), out


def _steps(doc: dict) -> list[dict]:
    return [step for step in doc["jobs"]["ci"]["steps"] if step.get("name") not in workflowgen.KERNEL_STEP_NAMES]


def _runs(doc: dict) -> list[str]:
    return [step["run"].removeprefix("exec ./demo.sh ") for step in _steps(doc) if "run" in step]


def _step(doc: dict, words: str) -> dict:
    return next(step for step in _steps(doc) if step.get("run") == f"exec ./demo.sh {words}")


_THREE = """
        ci:
          build:
            tasks:
              one: { command: ship, level: system, type: functional, unattended: true }
          test:
            tasks:
              two: { command: ship, level: system, type: functional, unattended: true }
              three: { command: ship, level: system, type: functional, unattended: true }
        """


def test_the_derived_job_runs_every_leaf_in_order():
    loaded = _load(_PORTS)
    doc, _ = _rendered(_PORTS)
    assert _runs(doc) == _words(cipipeline.select(loaded, artifacts=_DECLARED, data={}))


def test_every_leaf_after_the_first_runs_unless_cancelled():
    doc, _ = _rendered(_THREE)
    assert _runs(doc) == ["build one", "test two", "test three"]
    assert "if" not in _step(doc, "build one")
    assert _step(doc, "test two")["if"] == "${{ !cancelled() && steps.prepare_checkout.outcome == 'success' }}"
    assert _step(doc, "test three")["if"] == "${{ !cancelled() && steps.prepare_checkout.outcome == 'success' }}"


def test_a_red_preparation_stops_the_leaves():
    doc, _ = _rendered(_preparing(_THREE), _SELF_HOSTED)
    assert _runs(doc)[:3] == ["support runner docker-preflight", "support runner disk-preflight", "support install"]
    prepared = [_step(doc, words) for words in _runs(doc)[:3]]
    assert [step["id"] for step in prepared] == ["prepare_docker", "prepare_disk", "prepare_install"]
    assert all("if" not in step for step in prepared)
    assert "if" not in _step(doc, "build one")
    gate = ("${{ !cancelled() && steps.prepare_docker.outcome == 'success' && "
            "steps.prepare_disk.outcome == 'success' && steps.prepare_install.outcome == 'success' }}")
    assert _step(doc, "test two")["if"] == gate
    assert _step(doc, "test three")["if"] == gate
    cleanup = _step(doc, "support runner disk-cleanup")
    assert cleanup["if"] == "${{ always() && steps.prepare_checkout.outcome == 'success' }}"
    assert cleanup["continue-on-error"] is True
    assert _runs(doc)[-1] == "support runner disk-cleanup"


def test_a_consumer_is_skipped_when_its_producer_went_red():
    """si#858 final review: a consumer whose producer failed would go red on the missing file, so one cause
    showed as two red steps. The producer carries an id and the consumer waits for its success; a leaf that
    consumes nothing keeps the plain gate."""
    doc, _ = _rendered(_PORTS)
    assert _runs(doc) == ["build a", "build b-produce", "build t-consume", "build c"]
    assert _step(doc, "build b-produce")["id"] == "leaf_build_b_produce"
    assert "id" not in _step(doc, "build a") and "id" not in _step(doc, "build c")
    assert _step(doc, "build t-consume")["if"] == (
        "${{ !cancelled() && steps.leaf_build_b_produce.outcome == 'success' }}")
    assert _step(doc, "build c")["if"] == "${{ !cancelled() && steps.prepare_checkout.outcome == 'success' }}"


def test_a_consumer_waits_for_the_preparation_and_its_producer():
    doc, _ = _rendered(_preparing(_PORTS))
    assert _step(doc, "build t-consume")["if"] == (
        "${{ !cancelled() && steps.prepare_install.outcome == 'success' && "
        "steps.leaf_build_b_produce.outcome == 'success' }}")


_CHAIN = """
        ci:
          build:
            tasks:
              fetch: { command: ship, level: system, type: functional, unattended: true }
              compile: { command: ship, unattended: true }
              package: { command: ship, unattended: true }
              chain: { depends_on: [fetch, compile, package], help: "The chain."%s }
          test:
            tasks:
              unit: { command: ship, level: unit, type: functional, unattended: true }
        """


def test_a_member_of_a_stop_on_failure_aggregate_waits_for_the_member_before_it():
    """si#1013: locally a red member of a `stop_on_failure: true` aggregate skips the members after it, so the
    derived job does too: each later member waits for the success of the member before it, which ran only on the
    success of the one before that. A leaf outside the aggregate keeps the plain gate (the flag scopes to its
    subtree, netctl#1317)."""
    doc, _ = _rendered(_CHAIN % ", stop_on_failure: true")
    assert _runs(doc) == ["build fetch", "build compile", "build package", "test unit"]
    assert "if" not in _step(doc, "build fetch")
    assert _step(doc, "build fetch")["id"] == "leaf_build_fetch"
    assert _step(doc, "build compile")["if"] == "${{ !cancelled() && steps.leaf_build_fetch.outcome == 'success' }}"
    assert _step(doc, "build package")["if"] == (
        "${{ !cancelled() && steps.leaf_build_compile.outcome == 'success' }}")
    assert _step(doc, "test unit")["if"] == "${{ !cancelled() && steps.prepare_checkout.outcome == 'success' }}"
    assert "id" not in _step(doc, "test unit")


def test_a_member_of_a_stop_on_failure_aggregate_also_waits_for_the_preparation():
    doc, _ = _rendered(_preparing(_CHAIN % ", stop_on_failure: true"))
    assert _step(doc, "build compile")["if"] == (
        "${{ !cancelled() && steps.prepare_install.outcome == 'success' && "
        "steps.leaf_build_fetch.outcome == 'success' }}")


def test_an_aggregate_without_stop_on_failure_leaves_its_members_independent():
    """si#1013: the flag's default, and an explicit `false`, keep every member's plain gate and add no id."""
    for flag in ("", ", stop_on_failure: false"):
        doc, _ = _rendered(_CHAIN % flag)
        for words in ("build compile", "build package", "test unit"):
            assert _step(doc, words)["if"] == "${{ !cancelled() && steps.prepare_checkout.outcome == 'success' }}"
        assert not any("id" in step for step in _steps(doc) if "run" in step)


def test_a_stop_on_failure_aggregate_outside_ci_build_and_test_changes_nothing():
    """The derived job runs the leaves of `ci build` and `ci test`; a flagged aggregate elsewhere (a `cd` one that
    plans build leaves) is not what the job runs, so it decides nothing there."""
    body = (_CHAIN % "") + """
        cd:
          deploy:
            tasks:
              up: { depends_on: [fetch, compile], help: "Up.", stop_on_failure: true }
        """
    doc, _ = _rendered(body)
    assert _step(doc, "build compile")["if"] == "${{ !cancelled() && steps.prepare_checkout.outcome == 'success' }}"


def test_a_leaf_that_plans_chains_its_plan_in_ci_as_the_aggregate_it_folds():
    """si#1126: `package` with `depends_on:` and `stop_on_failure:` beside its task is the fold of the `chain`
    aggregate over the same three, so the derived job gates each step exactly as it does for the aggregate."""
    folded = """
        ci:
          build:
            tasks:
              fetch: { command: ship, level: system, type: functional, unattended: true }
              compile: { command: ship, unattended: true }
              package: { command: ship, unattended: true, depends_on: [fetch, compile], stop_on_failure: true }
          test:
            tasks:
              unit: { command: ship, level: unit, type: functional, unattended: true }
        """

    def gates(doc: dict) -> dict[str, tuple[str | None, str | None]]:
        return {words: (_step(doc, words).get("if"), _step(doc, words).get("id")) for words in _runs(doc)}

    assert gates(_rendered(folded)[0]) == gates(_rendered(_CHAIN % ", stop_on_failure: true")[0])


def test_a_stop_on_failure_member_that_also_consumes_waits_for_both_once():
    body = """
        ci:
          build:
            tasks:
              make: { command: "toolchain:run", level: system, type: functional, unattended: true, produces: { out: doc } }
              use: { command: "toolchain:run", level: system, type: functional, unattended: true, consumes: { source: doc } }
              chain: { depends_on: [make, use], help: "Chain.", stop_on_failure: true }
        """
    doc, _ = _rendered(body)
    assert _step(doc, "build use")["if"] == "${{ !cancelled() && steps.leaf_build_make.outcome == 'success' }}"


def test_a_gated_member_of_a_stop_on_failure_gate_waits_for_the_member_before_it():
    """si#1013 in a gate's file: the gated aggregate's own flag chains its members."""
    body = """
        ci:
          test:
            tasks:
              one: { command: ship, level: system, type: functional, unattended: true }
              x: { command: ship, level: system, type: functional, unattended: true }
              y: { command: ship, level: system, type: functional, unattended: true }
              lab: { depends_on: [x, y], help: "Lab.", stop_on_failure: true, ci: { gate: { label: lab } } }
        """
    doc, _ = _gate_file(body)
    (y,) = [step for step in doc["jobs"]["test-lab"]["steps"] if step.get("run") == "exec ./demo.sh test y"]
    assert y["if"] == "${{ !cancelled() && steps.leaf_test_x.outcome == 'success' }}"
    plain, _ = _gate_file(body.replace(" stop_on_failure: true,", ""))
    (y,) = [step for step in plain["jobs"]["test-lab"]["steps"] if step.get("run") == "exec ./demo.sh test y"]
    assert y["if"] == "${{ !cancelled() && steps.prepare_checkout.outcome == 'success' }}"


def test_an_after_all_consumer_still_runs_always():
    body = """
        ci:
          build:
            tasks:
              make: { command: "toolchain:run", level: system, type: functional, unattended: true, produces: { out: doc } }
              late: { command: "toolchain:run", unattended: true, after_all: true, consumes: { source: doc } }
        """
    doc, _ = _rendered(body)
    assert _step(doc, "build late")["if"] == "${{ always() && steps.prepare_checkout.outcome == 'success' }}"


def test_a_leaf_id_is_unique_in_the_job_and_valid_in_an_expression():
    ids = cipipeline._leaf_ids(["build b-produce", "build b_produce", "test lab.x"])
    assert ids == {"build b-produce": "leaf_build_b_produce", "build b_produce": "leaf_build_b_produce_2",
                   "test lab.x": "leaf_test_lab_x"}


def test_the_trigger_is_rendered_from_the_model():
    """si#858 final review: `derive` stores the triggers in the model, and the file says what the model says,
    so there is one source. The default set renders the kernel's `_CI_TRIGGER` unchanged."""
    text = _text(_THREE)
    loaded = manifest_mod.load(text, catalogue=catalogue.load(), manifest_path="demo.yaml")
    data = yaml.safe_load(text)
    derivation = cipipeline.derive(loaded, data)
    assert cipipeline.to_workflow(derivation, loaded, data, product="demo").on == workflowgen._CI_TRIGGER
    only_pr = derivation._replace(model=dataclasses.replace(
        derivation.model, trigger=(workflowschema.Trigger(event="pull_request"),)))
    assert cipipeline.to_workflow(only_pr, loaded, data, product="demo").on == {"pull_request": None}


def test_the_report_runs_last_and_always():
    body = """
        ci:
          test:
            tasks:
              report: { command: "test:report" }
              one: { command: ship, level: system, type: functional, unattended: true }
              two: { command: ship, level: system, type: functional, unattended: true }
        """
    doc, _ = _rendered(body, _SUITES)
    assert _runs(doc) == ["test one", "test two", "test report"]
    steps = _steps(doc)
    report = steps.index(_step(doc, "test report"))
    upload = steps[report + 1]
    assert steps[report]["if"] == "${{ always() && steps.prepare_checkout.outcome == 'success' }}"
    assert upload["uses"] == workflowgen.UPLOAD_ACTION
    assert upload["if"] == "always()"
    assert upload["with"]["name"] == "allure-report"
    assert upload["with"]["if-no-files-found"] == "error"
    assert upload["with"]["path"] == "tests/reports/*.html"


def test_install_comes_first_when_the_product_names_it():
    doc, _ = _rendered(_preparing(_THREE))
    assert _runs(doc)[0] == "support install"
    assert _step(doc, "support install")["id"] == "prepare_install"
    assert _step(doc, "test two")["if"] == "${{ !cancelled() && steps.prepare_install.outcome == 'success' }}"


def test_no_install_from_toolchains_alone():
    """si#1003: declared `toolchains:` and the catalogue's placed `support install` derive no step any more."""
    doc, text = _rendered(_THREE, _TOOLCHAINS)
    assert "support install" not in _runs(doc)
    assert "toolchains:" not in text


def test_every_skipped_leaf_is_named_with_its_reason_in_the_file():
    body = """
        ci:
          test:
            tasks:
              lab: { command: ship, level: system, type: functional, unattended: true, ci: { skip: "needs the lab" } }
              walk: { command: ship, level: system, type: functional, unattended: false }
              one: { command: ship, level: system, type: functional, unattended: true }
        """
    doc, text = _rendered(body)
    assert _runs(doc) == ["test one"]
    comment = " ".join(line.strip().removeprefix("#").strip() for line in text.splitlines()
                       if line.strip().startswith("#"))
    assert "`test lab` - needs the lab" in comment
    assert f"`test walk` - {cipipeline.ATTENDED}" in comment
    assert comment.index("`test lab`") < comment.index("`test walk`")
    assert "manifest order" in comment


# --- a `generated:` producer and the staleness gate (si#886) ---------------------------------------------

_PRODUCER = """
        ci:
          build:
            tasks:
              x: { command: ship, level: system, type: functional, unattended: true }
              other: { command: ship, unattended: true }
          test:
            tasks:
              one: { command: ship, level: system, type: functional, unattended: true }
              walk: { command: ship, level: system, type: functional, unattended: false }
%s
        """

#: The `test:generated` leaf, named by a word of the product's own so the derivation has to match the task.
_STALENESS = "              check-contract: { command: \"test:generated\", unattended: true }"


def _generated_by(by: str) -> str:
    return f"""
        generated:
          spec:
            path: build/spec.json
            by: {by}
        """


def test_a_generated_producer_leaves_ci_when_the_staleness_gate_runs():
    """si#886: `test:generated` regenerates every `generated:` entry and compares it with the committed tree, so a
    producer run before it in the same job leaves it comparing the regenerated tree with itself. The derivation
    leaves the producer out and says why under "Left out"."""
    doc, text = _rendered(_PRODUCER % _STALENESS, _generated_by("build x"))
    assert _runs(doc) == ["build other", "test one", "test check-contract"]
    assert ("`build x` - it is the `by:` of a `generated:` entry, which `test check-contract` (`test:generated`) "
            "regenerates and compares with the committed tree itself; run before it in the same job, it would "
            "leave that gate comparing the regenerated tree with itself (si#886)") in _comments(text)
    # "Left out" keeps the manifest's order, as it does for every other reason.
    assert _comments(text).index("`build x`") < _comments(text).index("`test walk`")


def test_a_generated_producer_still_runs_without_the_staleness_gate():
    """si#886: with no `test:generated` leaf nothing compares the tree, so the producer is nothing's blind spot."""
    doc, text = _rendered(_PRODUCER % "", _generated_by("build x"))
    assert _runs(doc) == ["build x", "build other", "test one"]
    assert "si#886" not in text


def test_a_generated_producer_outside_the_ci_leaves_changes_nothing():
    """si#886: a `by:` naming no CI leaf (simplon's `support ...` entries) leaves every leaf where it was."""
    doc, text = _rendered(_PRODUCER % _STALENESS, _generated_by("support completion"))
    assert _runs(doc) == ["build x", "build other", "test one", "test check-contract"]
    assert "si#886" not in text


_VERIFIED = """
        ci:
          build:
            tasks:
              binary: { command: ship, unattended: true }
              model: { command: "build:model", unattended: true, with: { image: "ghcr.io/o/firn:v1", cwd: %s } }
          test:
            tasks:
              one: { command: ship, level: system, type: functional, unattended: true }
              check: { command: "test:generated", unattended: true }
              drift: { command: "test:model-verify", unattended: true, with: { image: "ghcr.io/o/firn:v1", cwd: src } }
        """


@pytest.mark.parametrize("cwd,runs", [
    ("src/.", ["build binary", "test drift", "build model", "test one", "test check"]),
    ("other", ["build binary", "build model", "test one", "test drift", "test check"]),
], ids=["the-same-firn-project", "another-firn-project"])
def test_model_verify_runs_before_what_regenerates(cwd, runs):
    """si#1242: one job is one checkout, so after `build:model` over its project, or after `test:generated`,
    `test:model-verify` would compare the regenerated tree with itself."""
    doc, _ = _rendered(_VERIFIED % cwd, _generated_by("support completion"))
    assert _runs(doc) == runs


@pytest.mark.parametrize("steps,runs", [
    ("[verify, fmt]", ["build binary", "test every", "build all", "build model", "test one", "test check"]),
    ("[validate]", ["build binary", "build all", "build model", "test one", "test every", "test check"]),
], ids=["verifies", "verifies-nothing"])
def test_a_check_of_every_firn_project_runs_before_what_regenerates_one_of_them(steps, runs):
    """si#692: `test:model-projects` with `verify` compares what `build:model-projects` with `gen`, and `build:model` in
    any directory, write."""
    text = _VERIFIED % "other"
    text = text.replace("              model:", """              all: { command: "build:model-projects", unattended: true, with: { image: "ghcr.io/o/firn:v1", steps: [gen] } }
              model:""")
    text = text[:text.index("              drift:")] + f"""              every: {{ command: "test:model-projects", unattended: true, with: {{ image: "ghcr.io/o/firn:v1", steps: {steps} }} }}
              check: {{ command: "test:generated", unattended: true }}
        """
    text = text.replace("""              check: { command: "test:generated", unattended: true }
              every""", "              every")
    doc, _ = _rendered(text, _generated_by("support completion"))
    assert _runs(doc) == runs


def test_model_verify_runs_before_what_regenerates_in_a_gates_file():
    """si#1242: a gate's members share one checkout too."""
    doc, _ = _gate_file(_GATED_PRODUCER.replace("""              lab:""", """              drift: { command: "test:model-verify", unattended: true, with: { image: "ghcr.io/o/firn:v1" } }
              lab:""").replace("[x, check]", "[x, check, drift]"), _generated_by("support completion"))
    runs = [words for words in _job_runs(doc, "test-lab") if words.startswith("test ")]
    assert runs == ["test x", "test drift", "test check"]


_GATED_PRODUCER = """
        ci:
          test:
            tasks:
              one: { command: ship, level: system, type: functional, unattended: true }
              x: { command: ship, level: system, type: functional, unattended: true }
              check: { command: "test:generated", unattended: true }
              lab: { depends_on: [x, check], help: "Lab.", ci: { gate: { label: lab } } }
        """


def _gate_file(body: str, *extra: str) -> tuple[dict, str]:
    """The derived ci-test-lab.yml for `_HEAD` + `body` + `extra`, rendered and read back."""
    text = _text(body) + "".join(textwrap.dedent(part) for part in extra)
    loaded = manifest_mod.load(text, catalogue=catalogue.load(), manifest_path="demo.yaml")
    files = {wf.path: wf for wf in cipipeline.workflows(loaded, yaml.safe_load(text), product="demo")}
    out = workflowgen.render(files[".github/workflows/ci-test-lab.yml"], manifest=loaded, product="demo",
                             source="demo.yaml", artifacts={}, reports="tests/reports")
    return yaml.safe_load(out), out


def test_a_generated_producer_leaves_a_gate_file_when_the_staleness_gate_is_a_member():
    """si#886 in a gate's file: a member that is a `by:` runs in the same gated job as the `test:generated` member,
    so it is left out there too, and named. Membership leaves no other way out: `ci: { skip: }` on a member is
    refused (`_refuse_member`)."""
    doc, text = _gate_file(_GATED_PRODUCER, _generated_by("test x"))
    assert _job_runs(doc, "test-lab") == ["test check"]
    assert ("`test x` - it is the `by:` of a `generated:` entry, which `test check` (`test:generated`) regenerates "
            "and compares with the committed tree itself") in _comments(text)


def test_a_gate_member_consuming_from_a_left_out_member_is_refused():
    """si#886 in a gate's file: leaving a producer member out must not leave its consumer member running on a
    missing file; the gate file refuses it as `select` does in ci.yml, naming why the producer is out."""
    body = """
        ci:
          test:
            tasks:
              one: { command: ship, level: system, type: functional, unattended: true }
              x: { command: "toolchain:run", level: system, type: functional, unattended: true, produces: { out: doc } }
              use: { command: "toolchain:run", level: system, type: functional, unattended: true, consumes: { source: doc } }
              check: { command: "test:generated", unattended: true }
              lab: { depends_on: [x, use, check], help: "Lab.", ci: { gate: { label: lab } } }
        """
    with pytest.raises(ValueError) as refused:
        _gate_file(body, _generated_by("test x"))
    message = str(refused.value)
    assert "'test use' consumes 'doc', which 'test x' produces, and 'test x' is not run by the CI" in message
    assert "it is the `by:` of a `generated:` entry" in message
    assert "a member of `test lab`" not in message


def test_a_gate_file_without_a_producer_member_says_nothing_left_out():
    doc, text = _gate_file(_GATED_PRODUCER, _generated_by("support completion"))
    assert _job_runs(doc, "test-lab") == ["test x", "test check"]
    assert "Left out" not in text


@pytest.mark.parametrize("section", ["generated: {}\n", "generated:\n  spec: { path: build/spec.json }\n"])
def test_a_malformed_generated_section_is_not_read_without_the_staleness_gate(section):
    """si#886: the section is read only where a `test:generated` leaf runs, so a product without one generates its
    workflows as before, and `test generated` stays the one that refuses the section, at run time."""
    doc, _ = _rendered(_PRODUCER % "", section)
    assert _runs(doc) == ["build x", "build other", "test one"]


# --- a required parameter nothing binds (si#887) -----------------------------------------------------------

#: `build:model-binary` cannot run without `image` and `bootstrap` (`CommandParam.required` in the catalogue).
_BINARY = """
        ci:
          build:
            tasks:
              one: { command: ship, level: system, type: functional, unattended: true }
              binary: { command: "build:model-binary"%s }
        """


def test_a_leaf_whose_required_parameter_nothing_binds_is_refused():
    """si#887: the body refuses an empty `bootstrap`, so a derived step without it is red on every run. The
    refusal names the command, the parameter and both ways out."""
    with pytest.raises(ValueError) as refused:
        _rendered(_BINARY % ', with: { image: "ghcr.io/o/firn:1" }')
    message = str(refused.value)
    assert "'build binary'" in message and "`build:model-binary`" in message
    assert "`bootstrap`" in message and "`image`" not in message
    assert "`ci: { params: { bootstrap: ... } }`" in message and "`ci: { skip: <why> }`" in message


def test_every_unbound_required_parameter_is_named():
    with pytest.raises(ValueError, match=r"`image`, `bootstrap`"):
        _rendered(_BINARY % "")


def test_a_required_parameter_bound_by_with_renders():
    doc, _ = _rendered(_BINARY % ', with: { image: "ghcr.io/o/firn:1", bootstrap: "false" }')
    assert _runs(doc) == ["build one", "build binary"]


def test_a_required_parameter_bound_by_ci_params_renders():
    doc, _ = _rendered(_BINARY % ', with: { image: "ghcr.io/o/firn:1" }, ci: { params: { bootstrap: "false" } }')
    assert _runs(doc) == ["build one", "build binary --bootstrap false"]


def test_a_required_parameter_bound_only_through_a_port_renders():
    """si#887: `build:image` cannot run without `name`, and `produces: { image: img }` hands it the artifact's
    name; the loader writes that binding into `with:`, which is where the check reads it."""
    doc, _ = _rendered("""
        ci:
          build:
            tasks:
              image: { command: "build:image", produces: { image: img } }
        """)
    assert _runs(doc) == ["build image"]


def test_a_skipped_leaf_is_not_asked_for_its_required_parameters():
    """si#887: `ci: { skip: }` is one of the two ways out, so it must be one."""
    doc, _ = _rendered(_BINARY % ', ci: { skip: "built by hand" }')
    assert _runs(doc) == ["build one"]


def test_a_leaf_the_derivation_leaves_out_is_not_asked_for_its_required_parameters():
    """si#887 over si#886: a `generated:` producer the derivation leaves out runs nowhere, so nothing is asked of it."""
    doc, _ = _rendered(_BINARY % "" + """
          test:
            tasks:
              check: { command: "test:generated", unattended: true }
        """, _generated_by("build binary"))
    assert _runs(doc) == ["build one", "test check"]


def test_a_suite_task_with_nothing_to_run_is_refused():
    """si#887, from si#859's review: such a step would refuse in every run."""
    with pytest.raises(ValueError, match=r"(?s)unit: `test:suite` runs either.*and this one says no `paths:`, while the manifest has no `suites: runs:`"):
        _rendered("""
            ci:
              test:
                tasks:
                  unit: { command: "test:suite", level: unit, type: functional }
            """)


def test_a_gate_member_whose_required_parameter_nothing_binds_is_refused():
    """si#887: a gate's members run in its own file, and the same step would refuse there."""
    loaded = _load("""
        ci:
          build:
            tasks:
              one: { command: ship, level: system, type: functional, unattended: true }
          test:
            tasks:
              unit: { command: "test:file", level: unit }
              all: { depends_on: [unit], help: "All.", ci: { gate: { label: lab } } }
        """)
    (run,) = cipipeline.gates(loaded)
    with pytest.raises(ValueError, match=r"'test unit'.*`file`") as refused:
        cipipeline.derive_gate(loaded, {}, run)
    # A member's `ci: { skip: }` is refused (`_refuse_member`), so the way out offered is leaving the gate.
    message = str(refused.value)
    assert "ci: { skip: <why> }" not in message
    assert "take it out of `test all`" in message and "`ci: { params: { file: ... } }`" in message


# --- a product task's parameter without a default (si#903) ---------------------------------------------------

#: `pick` runs `target_and_mode(target, mode="fast")`: the body cannot run without `target`, and `mode` has a
#: default. A product task has no model to say `required`, so its body's signature says it.
_PRODUCT_PICK = """
        ci:
          test:
            tasks:
              one: { command: ship, level: system, type: functional, unattended: true }
              pick: { command: pick, level: system, type: functional, unattended: true%s }
        """


def _rendered_pick(body: str, *extra: str) -> tuple[dict, str]:
    """`_rendered` over `_PICK`'s head, which declares the product task `pick`."""
    text = _PICK + textwrap.dedent(body) + "".join(textwrap.dedent(part) for part in extra)
    loaded = manifest_mod.load(text, catalogue=catalogue.load(), manifest_path="demo.yaml")
    data = yaml.safe_load(text)
    workflow = cipipeline.to_workflow(cipipeline.derive(loaded, data), loaded, data, product="demo")
    out = workflowgen.render(workflow, manifest=loaded, product="demo", source="demo.yaml",
                             artifacts={}, reports="tests/reports")
    return yaml.safe_load(out), out


def test_a_product_task_whose_parameter_without_a_default_nothing_binds_is_refused():
    """si#903: the CLI reads `target` as a positional the derived step never passes, so the step is red on every
    run. The refusal is #887's: the command, the parameter, both ways out; `mode` has a default and is not named."""
    with pytest.raises(ValueError) as refused:
        _rendered_pick(_PRODUCT_PICK % "")
    message = str(refused.value)
    assert "'test pick'" in message and "`pick`" in message
    assert "`target`" in message and "`mode`" not in message
    assert "`ci: { params: { target: ... } }`" in message and "`ci: { skip: <why> }`" in message


def test_a_product_task_parameter_bound_by_ci_params_renders():
    doc, _ = _rendered_pick(_PRODUCT_PICK % ', ci: { params: { target: "a" } }')
    assert _runs(doc) == ["test one", "test pick -- a"]


def test_a_skipped_product_task_is_not_asked_for_its_parameters():
    doc, _ = _rendered_pick(_PRODUCT_PICK % ', ci: { skip: "picked by hand" }')
    assert _runs(doc) == ["test one"]


def test_a_product_task_whose_parameters_all_have_defaults_renders():
    """si#903: only a parameter without a default is asked for; `pruner(dry_run=False, remote=False)` runs bare."""
    text = _HEAD.replace("commands:\n", 'commands:\n  prune: { impl: "simplon.test_impls:pruner", help: "Prune." }\n')
    loaded = manifest_mod.load(text + textwrap.dedent("""
        ci:
          test:
            tasks:
              prune: { command: prune, level: system, type: functional, unattended: true }
        """), catalogue=catalogue.load(), manifest_path="demo.yaml")
    selection = cipipeline.derive(loaded, {}).selection
    assert _words(selection) == ["test prune"]


def test_a_gate_member_running_a_product_task_whose_parameter_nothing_binds_is_refused():
    """si#903: a gate's members run in its own file, and the same step would refuse there."""
    text = _PICK + textwrap.dedent("""
        ci:
          build:
            tasks:
              one: { command: ship, level: system, type: functional, unattended: true }
          test:
            tasks:
              pick: { command: pick, level: system, type: functional, unattended: true }
              all: { depends_on: [pick], help: "All.", ci: { gate: { label: lab } } }
        """)
    loaded = manifest_mod.load(text, catalogue=catalogue.load(), manifest_path="demo.yaml")
    (run,) = cipipeline.gates(loaded)
    with pytest.raises(ValueError, match=r"'test pick'.*`target`") as refused:
        cipipeline.derive_gate(loaded, {}, run)
    assert "take it out of `test all`" in str(refused.value)


def test_the_job_is_keyed_ci_and_runs_on_the_product_runner():
    doc, _ = _rendered(_THREE, _SELF_HOSTED)
    assert list(doc["jobs"]) == ["ci"]
    assert doc["jobs"]["ci"]["runs-on"] == "ghr-8"
    assert doc["jobs"]["ci"]["env"]["DELIVERY_DOCKER_BOOTSTRAP"] == "1"


def test_the_derived_jobs_note_announces_no_setup_python_it_does_not_run():
    # arrange: si#997 - every derived ci.yml on github-ubuntu announced `actions/setup-python` and ran none
    doc, out = _rendered(_THREE)
    lines = out.splitlines()
    at = lines.index("  ci:")
    note = []
    while lines[at - 1].startswith("  #"):
        at -= 1
        note.insert(0, lines[at].removeprefix("  #").strip())
    said = " ".join(note)

    # act
    setup = [step for step in _steps(doc) if "setup-python" in str(step.get("uses", ""))]

    # assert: no step, so the note says what runs instead
    assert setup == []
    assert "setup-python" not in said, said
    assert "runner's own python3" in said, said


#: si#997 (Marco, 2026-12-08, option 1): the product runner's interpreter, agile-cockpit's pin (si#896).
_PINNED = """
runner: { kind: github-ubuntu, python: "3.14" }
"""


def _setup_python(job: dict) -> list[dict]:
    return [step for step in job["steps"] if "setup-python" in str(step.get("uses", ""))]


def test_the_product_runners_python_puts_a_setup_python_step_in_the_derived_job():
    # arrange: si#997 - agile-cockpit pins 3.14 with `setup-python`; the derived job ran the runner's python3
    doc, out = _rendered(_THREE, _PINNED)

    # act
    setup = _setup_python(doc["jobs"]["ci"])

    # assert: the step, the version as written, and a note that reads against it
    assert setup == [{"uses": workflowgen.SETUP_PYTHON_ACTION, "with": {"python-version": "3.14"}}]
    lines = out.splitlines()
    at = lines.index("  ci:")
    note = []
    while lines[at - 1].startswith("  #"):
        at -= 1
        note.insert(0, lines[at].removeprefix("  #").strip())
    assert "puts Python 3.14 here" in " ".join(note), note


def test_the_product_runners_python_reaches_a_gated_job_and_not_its_decide_job():
    # arrange: a gate's job runs the launcher on the product runner; its decide job runs a bash script only
    text = _text(_THREE.replace("three: { command: ship, level: system, type: functional, unattended: true }",
                                "three: { command: ship, level: system, type: functional, unattended: true }\n"
                                "              all: { depends_on: [three], help: \"All.\", "
                                "ci: { gate: { label: lab } } }"))
    text += textwrap.dedent(_PINNED)
    loaded = manifest_mod.load(text, catalogue=catalogue.load(), manifest_path="demo.yaml")
    data = yaml.safe_load(text)
    (run,) = cipipeline.gates(loaded)

    # act
    workflow = cipipeline.to_workflow(cipipeline.derive_gate(loaded, data, run), loaded, data, product="demo")
    doc = yaml.safe_load(workflowgen.render(workflow, manifest=loaded, product="demo", source="demo.yaml",
                                            artifacts={}, reports="tests/reports"))

    # assert
    jobs = {key: _setup_python(job) for key, job in doc["jobs"].items()}
    assert jobs.pop(cipipeline.DECIDE_JOB) == []
    assert [len(setup) for setup in jobs.values()] == [1], jobs


def test_a_python_cell_keeps_its_own_version_beside_the_product_runners():
    # arrange: matrix cells keep their own `ci: python:` (the decision)
    doc, _ = _rendered(_THREE.replace("two: { command: ship, level: system, type: functional, unattended: true }",
                                      'two: { command: ship, level: system, type: functional, unattended: true, ci: { python: ["3.12"] } }'), _PINNED)

    # act
    cells = {key: job for key, job in doc["jobs"].items() if key != "ci"}

    # assert
    assert [_setup_python(job) for job in cells.values()] == [
        [{"uses": workflowgen.SETUP_PYTHON_ACTION, "with": {"python-version": "${{ matrix.python }}"}}]]
    assert _setup_python(doc["jobs"]["ci"])[0]["with"]["python-version"] == "3.14"


def test_a_python_pin_on_a_runner_without_setup_python_is_refused_as_a_declared_jobs_is():
    # arrange: the existing refusal, reused (the decision): setup-python carries no Debian archive
    data = yaml.safe_load('runner: { kind: self-hosted-debian, labels: ghr-8, python: "3.14" }')

    # act / assert
    with pytest.raises(ValueError, match="'self-hosted-debian' cannot be handed an interpreter by"):
        cipipeline.runner_of(data)


@pytest.mark.parametrize("version", ["3.10", "3"], ids=["float", "int"])
def test_an_unquoted_python_version_on_the_product_runner_is_refused(version):
    # arrange: 3.10 unquoted reads as 3.1
    data = yaml.safe_load(f"runner: {{ kind: github-ubuntu, python: {version} }}")

    # act / assert
    with pytest.raises(ValueError, match="quote the version"):
        cipipeline.runner_of(data)


def test_an_unknown_key_in_the_product_runner_names_python_among_what_it_takes():
    # arrange: a typo of the new key
    data = {"runner": {"kind": "github-ubuntu", "pyhton": "3.14"}}

    # act / assert
    with pytest.raises(ValueError, match=r"takes `kind:`, `labels:` and `python:`, not 'pyhton'"):
        cipipeline.runner_of(data)


@pytest.mark.parametrize("section", [
    {"kind": "github-ubuntu", "pyhton": "3.14"},
    {"kind": "self-hosted-debian", "labels": "ghr-8", "python": "3.14"},
    {"kind": "nowhere"},
], ids=["unknown-key", "pin-it-cannot-honour", "unknown-kind"])
def test_a_product_runner_refusal_names_its_section_with_one_colon(section):
    # arrange: the section's name was handed in with its colon and the refusals add one ("runner:: ...")
    data = {"runner": section}

    # act
    with pytest.raises(ValueError) as refused:
        cipipeline.runner_of(data)

    # assert
    assert str(refused.value).startswith("runner: "), str(refused.value)
    assert "runner::" not in str(refused.value), str(refused.value)


def test_a_declared_jobs_runner_takes_no_python_of_its_own():
    # arrange: a declared job pins with its own `python:` beside `runner:`, so one spelling per job
    from simplon.manifest import runners

    # act / assert
    with pytest.raises(ValueError, match=r"takes `kind:` and `labels:`, not 'python'"):
        runners.resolve({"kind": "github-ubuntu", "python": "3.14"}, "job:")


def test_the_model_carries_the_steps_and_no_conditions():
    text = _text(_THREE)
    loaded = manifest_mod.load(text, catalogue=catalogue.load(), manifest_path="demo.yaml")
    derivation = cipipeline.derive(loaded, yaml.safe_load(text))
    assert derivation.model.path == cipipeline.PATH
    (job,) = derivation.model.job
    assert job.key == cipipeline.JOB
    assert job.runner.kind is workflowschema.RUNNER_KINDS["github-ubuntu"]
    assert [step.task for step in job.step] == [leaf.spec for leaf in derivation.selection.leaves]
    assert [t.event for t in derivation.model.trigger] == ["pull_request", "push_main", "dispatch"]


@pytest.mark.parametrize("body", [
    """
        ci:
          test:
            tasks:
              walk: { command: ship, level: system, type: functional, unattended: false }
              lab: { command: ship, level: system, type: functional, unattended: true, ci: { skip: "needs the lab" } }
              all: { depends_on: [walk], help: "All." }
        """,
    """
        cd:
          deploy:
            tasks:
              up: { command: ship, unattended: true }
        """,
])
def test_a_product_with_no_runnable_leaf_is_refused(body):
    text = _text(body)
    loaded = manifest_mod.load(text, catalogue=catalogue.load(), manifest_path="demo.yaml")
    with pytest.raises(ValueError, match="no leaf a machine may run") as raised:
        cipipeline.derive(loaded, yaml.safe_load(text))
    assert "green tick over nothing" in str(raised.value)
    if "walk" in body:
        assert "`test`" in str(raised.value) and "`test walk`" in str(raised.value)


def test_the_release_archive_uploads_with_report_upload():
    """The release's own archive goes through the extracted `report_upload`; that release.yml's bytes did not
    move is `test_own_workflows.py::test_the_committed_workflows_agree_with_the_manifest`."""
    loaded = _load("""
        ci:
          test:
            tasks:
              report: { command: "test:report" }
        """)
    archive, _ = workflowgen._release_archive(loaded, "tests/reports/")
    assert archive[-2:] == workflowgen.report_upload("tests/reports/")
    assert archive[-2].verbatim["with"]["path"] == "tests/reports/*.html"


def test_a_templated_manifest_uploads_its_report_from_the_output_root():
    """si#936: the derived CI's `report_upload` follows the templated reports default, `build/reports`."""
    # arrange
    data = {"layout": {"template": 1},
            "suites": {"runs": [{"name": "unit", "command": "test one", "results": "clear"}]}}

    # act
    upload, _ = workflowgen.report_upload(workflowgen.report_dir(data))

    # assert
    assert upload.verbatim["with"]["path"] == "build/reports/*.html", "the upload must read the templated dir"


def test_the_derived_workflow_reads_the_repository_and_writes_nothing():
    doc, _ = _rendered(_THREE)
    assert doc["permissions"] == {"contents": "read"}
    assert "permissions" not in doc["jobs"]["ci"]


def test_an_after_all_leaf_that_produces_for_a_leaf_is_refused():
    loaded = _load("""
        ci:
          build:
            tasks:
              late: { command: "toolchain:run", unattended: true, after_all: true, produces: { out: doc } }
              use: { command: "toolchain:run", level: system, type: functional, unattended: true, consumes: { source: doc } }
        """)
    with pytest.raises(ValueError, match="'build use' consumes 'doc', which 'build late' produces.*after_all"):
        cipipeline.derive(loaded, {})


def test_a_report_without_suites_is_uploaded_from_the_build_output():
    """si#1368: `test:report` is over every test level, so a product without `suites:` has one too."""
    doc, _ = _rendered("""
        ci:
          test:
            tasks:
              one: { command: ship, level: system, type: functional, unattended: true }
              report: { command: "test:report" }
        """)
    (upload,) = [step for step in _steps(doc) if step.get("uses") == workflowgen.UPLOAD_ACTION]
    assert upload["with"]["path"] == "build/reports/*.html"


# --- one test report per workflow run (si#1368) -------------------------------------------------------------

_UNIT_ON_TWO = """
        ci:
          test:
            tasks:
              unit: { command: "test:suite", level: unit, type: functional, with: { paths: [t], requirements: r.txt, image: host }, unattended: true, ci: { python: ["3.12", "3.13"] } }
              report: { command: "test:report" }
        """


def test_a_run_whose_levels_are_in_several_jobs_gets_one_report_job():
    """The main job and two cells run `test unit`: each hands its results on, and one job renders one report."""
    doc, _ = _rendered(_UNIT_ON_TWO)
    jobs = doc["jobs"]
    last = jobs["test-report"]

    # the report is in the last job alone, and one artifact of that name is written in a run
    reports = [name for name, job in jobs.items() for step in job["steps"]
               if (step.get("with") or {}).get("name") == "allure-report"]
    rendered = [name for name, job in jobs.items() for step in job["steps"]
                if str(step.get("run", "")).endswith("test report")]
    assert reports == rendered == ["test-report"]

    # it waits for every other job, runs when one is red, and its own red is not the run's verdict
    assert set(last["needs"]) == set(jobs) - {"test-report"}
    assert last["if"] == "${{ !cancelled() }}" and last["continue-on-error"] is True
    assert last["runs-on"] == "ubuntu-latest"
    assert "concurrency" not in last

    # it is told which job, cell and level to expect, by the names the jobs give themselves
    plan = {unit["name"]: unit for unit in json.loads(last["env"]["DELIVERY_TEST_PLAN"])}
    (cells,) = [name for name in jobs if name not in ("ci", "test-report")]
    assert set(plan) == {"ci", f"{cells} (3.12)", f"{cells} (3.13)"}
    assert jobs[cells]["env"]["DELIVERY_TEST_JOB"] == f"{cells} (${{{{ matrix.python }}}})"
    for unit in plan.values():
        assert unit["output"] in jobs[unit["needs"]]["outputs"]
        assert "." not in unit["output"]         # GitHub refuses a dot in an output's name
        assert unit["levels"] == ["test-unit"]


def test_a_test_job_hands_its_results_on_when_it_is_red_and_under_a_name_of_its_attempt():
    doc, _ = _rendered(_UNIT_ON_TWO)
    fetched = doc["jobs"]["test-report"]["steps"]
    pattern = next(step["with"]["pattern"] for step in fetched if step.get("uses") == workflowgen.DOWNLOAD_ACTION)
    names = set()
    for name, job in doc["jobs"].items():
        for step in job["steps"]:
            if step.get("name") == "Hand the test results to the report":
                assert step["if"] == "always()" and step["continue-on-error"] is True
                assert step["with"]["path"] == "build/reports/levels.tar.gz"     # one file, not 100000 (si#1479)
                (pack,) = [each for each in job["steps"] if each.get("name") == "Pack the test results"]
                assert job["steps"].index(pack) == job["steps"].index(step) - 1
                assert pack["if"] == "always()" and pack["continue-on-error"] is True and pack["shell"] == "bash"
                assert pack["env"] == {"RESULTS": "build/reports/levels", "ARCHIVE": step["with"]["path"]}
                assert step["with"]["name"].startswith(pattern.removesuffix("*"))
                assert step["with"]["name"].endswith("${{ github.run_attempt }}")
                names.add(step["with"]["name"])
    assert len(names) == 2                       # the main job's and the cells', whose name carries the cell
    assert sum("matrix.python" in name for name in names) == 1


def test_a_run_whose_levels_are_in_one_job_keeps_its_report_step_there():
    """No further job where nothing has to be brought together: on one machine it would only be another wait."""
    doc, _ = _rendered(_UNIT_ON_TWO.replace(', ci: { python: ["3.12", "3.13"] }', ""))
    assert list(doc["jobs"]) == ["ci"]
    assert _runs(doc)[-1] == "test report"


def test_a_product_without_a_report_command_gets_no_report_job():
    doc, _ = _rendered(_UNIT_ON_TWO.replace('              report: { command: "test:report" }\n', ""))
    assert "test-report" not in doc["jobs"]
    assert "DELIVERY_TEST_JOB" not in yaml.safe_dump(doc)


# --- the switch: `support github workflows` derives ci.yml where no entry declares it (si#858 task 7) -----

_CI_PATH = ".github/workflows/ci.yml"

_DECLARED_CI = """
        workflows:
          ci:
            exception: "a test fixture"
            on: [push]
            jobs:
              build:
                runs-on: ubuntu-latest
                steps:
                  - command: build one
        """


def _product(tmp_path, monkeypatch, body: str) -> context.ProductContext:
    """`tmp_path` as a product's repository root, `_HEAD` + `body` as its manifest, registered as current."""
    manifest_path = tmp_path / "demo.yaml"
    manifest_path.write_text(_text(body), encoding="utf-8")
    ctx = context.ProductContext(name="demo", root=tmp_path, manifest_path=manifest_path)
    monkeypatch.setattr(context, "_current", ctx)
    return ctx


def test_a_product_with_no_workflows_section_gets_ci(tmp_path, monkeypatch):
    _product(tmp_path, monkeypatch, _THREE)

    rc = workflows_task.generate()

    assert rc == 0
    text = (tmp_path / _CI_PATH).read_text(encoding="utf-8")
    assert text.startswith("# GENERATED from demo.yaml")
    assert workflows_task.generate(check=True) == 0


def test_a_declared_ci_switches_the_derivation_off(tmp_path, monkeypatch):
    ctx = _product(tmp_path, monkeypatch, _THREE + _DECLARED_CI)
    (declared,) = workflowgen.parse(ctx.manifest_data())

    assert workflows_task.generate() == 0

    expected = workflowgen.render(declared, manifest=ctx.manifest(), product="demo", source="demo.yaml",
                                  artifacts=artifactsection.declared(ctx.manifest_data()))
    assert (tmp_path / _CI_PATH).read_text(encoding="utf-8") == expected
    assert not declared.derived


@pytest.mark.parametrize("check", [False, True])
def test_a_hand_written_ci_file_is_not_overwritten(tmp_path, monkeypatch, check):
    """Review Focus 3: a product that wrote its own ci.yml and never declared it loses nothing to an upgrade."""
    _product(tmp_path, monkeypatch, _THREE)
    target = tmp_path / _CI_PATH
    target.parent.mkdir(parents=True)
    own = b"name: mine\non: [push]\njobs: {}\n"
    target.write_bytes(own)

    with pytest.raises(ValueError) as refused:
        workflows_task.generate(check=check)

    said = str(refused.value)
    assert _CI_PATH in said
    assert "exception:" in said and "workflows: ci:" in said
    assert "delete" in said
    assert target.read_bytes() == own


def test_another_entry_writing_ci_yml_is_refused(tmp_path, monkeypatch):
    """Review Focus 4: an entry under another key that writes ci.yml would collide with the derived one."""
    _product(tmp_path, monkeypatch, _THREE + """
        workflows:
          checks:
            exception: "a test fixture"
            path: .github/workflows/ci.yml
            on: [push]
            jobs:
              build:
                runs-on: ubuntu-latest
                steps:
                  - command: build one
        """)

    with pytest.raises(ValueError, match=r"workflows 'checks' and 'ci' both declare '\.github/workflows/ci\.yml'"):
        workflows_task.generate()


def test_check_reports_a_stale_derived_file(tmp_path, monkeypatch, capsys):
    _product(tmp_path, monkeypatch, _THREE)
    assert workflows_task.generate() == 0
    target = tmp_path / _CI_PATH
    target.write_text(target.read_text(encoding="utf-8") + "# edited by hand\n", encoding="utf-8")
    capsys.readouterr()

    rc = workflows_task.generate(check=True)

    assert rc == 1
    captured = capsys.readouterr()
    assert f"{_CI_PATH} disagrees with demo.yaml" in captured.out + captured.err


_NO_LEAF = """
        ci:
          test:
            tasks:
              walk: { command: ship, level: system, type: functional, unattended: false }
        """

_OTHER_WORKFLOW = """
        workflows:
          release:
            exception: two shell scripts and a great deal of reasoning
        """


def test_declared_workflows_and_no_runnable_leaf_derive_no_ci(tmp_path, monkeypatch, capsys):
    """Fix round 1: a product that declares other workflows and has no leaf a machine may run gets its declared
    workflows and no ci.yml, and the run says why in one line rather than refusing what it can generate."""
    _product(tmp_path, monkeypatch, _NO_LEAF + _OTHER_WORKFLOW)
    release = tmp_path / ".github/workflows/release.yml"
    release.parent.mkdir(parents=True)
    release.write_text("name: release\n", encoding="utf-8")

    rc = workflows_task.generate()

    assert rc == 0
    assert not (tmp_path / _CI_PATH).exists()
    captured = capsys.readouterr()
    said = captured.out + captured.err
    assert "no ci.yml is derived" in said and "workflows: ci:" in said


def test_no_workflows_section_and_no_runnable_leaf_is_refused(tmp_path, monkeypatch):
    """With nothing declared there would be nothing to generate at all: the refusal stays."""
    _product(tmp_path, monkeypatch, _NO_LEAF)

    with pytest.raises(ValueError, match="hold no leaf a machine may run"):
        workflows_task.generate()
    assert not (tmp_path / _CI_PATH).exists()


def test_declared_workflows_do_not_swallow_the_other_refusals_of_the_derivation(tmp_path, monkeypatch):
    """Only the no-runnable-leaf case is told apart; a cycle stays a refusal beside declared workflows."""
    _product(tmp_path, monkeypatch, """
        ci:
          build:
            tasks:
              loop: { command: "toolchain:run", unattended: true, consumes: { source: doc }, produces: { out: doc } }
        """ + _OTHER_WORKFLOW)

    with pytest.raises(ValueError, match="cycle"):
        workflows_task.generate()


def test_check_before_any_generate_reports_the_absent_derived_file(tmp_path, monkeypatch, capsys):
    _product(tmp_path, monkeypatch, _THREE)

    rc = workflows_task.generate(check=True)

    assert rc == 1
    assert not (tmp_path / _CI_PATH).exists()
    captured = capsys.readouterr()
    assert f"{_CI_PATH} disagrees with demo.yaml" in captured.out + captured.err


# --- a `support` command the file at the derived path runs, and the derived file does not (si#996) ----------
#
# The three shapes are the measured population: firn's generated ci.yml (`exec ./firn.sh support
# workflows-check` in job `build`, beside the kernel's own support steps), swi's generated ci.yml (a bare
# `- run: ./swi.sh support completion-check`) and asbundle's hand-written ci.yml (`./asbundle.sh support tasks
# generate --check` after `./asbundle.sh help`). The product is `demo` here, so the launcher is `./demo.sh`.

_FIRN_LIKE = """\
# GENERATED from demo.yaml by `demo support github workflows`. Do not edit.
#
# and names `./demo.sh support only-in-a-comment`.
name: ci
on:
  push:
    branches: [main]
jobs:
  build:
    runs-on: [self-hosted, ghr-7]
    steps:
      - uses: actions/checkout@v4
      - name: support runner disk-preflight
        run: exec ./demo.sh support runner disk-preflight
      - name: support install
        run: exec ./demo.sh support install
      - name: build one
        run: exec ./demo.sh build one
      - name: support workflows-check
        if: ${{ !cancelled() }}
        run: exec ./demo.sh support workflows-check
      - name: support runner disk-cleanup
        if: always()
        continue-on-error: true
        run: exec ./demo.sh support runner disk-cleanup
"""

_SWI_LIKE = """\
# GENERATED from demo.yaml by `demo support workflows`. Do not edit.
#
name: ci
on: [push]
jobs:
  check:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - run: ./demo.sh test two
      - run: ./demo.sh support completion-check
"""

_ASBUNDLE_LIKE = """\
# demo CI - VERIFICATION ONLY.
name: ci
on: [push]
jobs:
  check:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - name: Launcher provisions itself
        run: ./demo.sh help
      - name: Install
        run: ./demo.sh support install
      - name: Generated tasks are in sync
        run: ./demo.sh support tasks generate --check
"""


def _said(capsys) -> str:
    captured = capsys.readouterr()
    return captured.out + captured.err


@pytest.mark.parametrize("check", [False, True])
def test_a_generated_ci_that_ran_a_support_command_names_it_on_overwrite(tmp_path, monkeypatch, capsys, check):
    """firn's shape: the kernel's own support steps are not reported, the product's check is, with the way out."""
    _product(tmp_path, monkeypatch, _THREE)
    target = tmp_path / _CI_PATH
    target.parent.mkdir(parents=True)
    target.write_text(_FIRN_LIKE, encoding="utf-8")

    rc = workflows_task.generate(check=check)

    # The diagnosis lines only: `--check` also prints the diff, which quotes every old step.
    said = "\n".join(line for line in _said(capsys).splitlines() if "si#996" in line)
    assert rc == (1 if check else 0)
    assert "./demo.sh support workflows-check" in said
    assert "`generated:`" in said and "`test:generated`" in said
    for kernel_written in ("support install", "support runner disk-preflight", "support runner disk-cleanup"):
        assert f"./demo.sh {kernel_written}" not in said, kernel_written
    assert "only-in-a-comment" not in said, "a comment is not a step"
    assert (target.read_text(encoding="utf-8") == _FIRN_LIKE) is check


@pytest.mark.parametrize("check", [False, True])
def test_a_bare_run_step_is_read_like_a_named_one(tmp_path, monkeypatch, capsys, check):
    """swi's shape: `- run: ./swi.sh support completion-check`, no `exec`, no `name:`."""
    _product(tmp_path, monkeypatch, _THREE)
    target = tmp_path / _CI_PATH
    target.parent.mkdir(parents=True)
    target.write_text(_SWI_LIKE, encoding="utf-8")

    workflows_task.generate(check=check)

    said = _said(capsys)
    assert "./demo.sh support completion-check" in said
    assert "`test:generated`" in said


@pytest.mark.parametrize("check", [False, True])
def test_a_foreign_ci_refusal_lists_the_support_commands_it_runs(tmp_path, monkeypatch, check):
    """asbundle's shape: the refusal that keeps the file also names what deleting it would drop."""
    _product(tmp_path, monkeypatch, _THREE)
    target = tmp_path / _CI_PATH
    target.parent.mkdir(parents=True)
    target.write_text(_ASBUNDLE_LIKE, encoding="utf-8")

    # a TaskRefused (si#1166), so the launcher prints it as the diagnosis alone and not inside a traceback
    with pytest.raises(context.TaskRefused) as refused:
        workflows_task.generate(check=check)

    said = str(refused.value)
    assert "./demo.sh support tasks generate --check" in said
    assert "`generated:`" in said and "`test:generated`" in said
    assert "./demo.sh support install" not in said
    assert "./demo.sh help" not in said
    assert target.read_text(encoding="utf-8") == _ASBUNDLE_LIKE


def test_a_foreign_ci_with_no_support_command_is_refused_without_a_list(tmp_path, monkeypatch):
    _product(tmp_path, monkeypatch, _THREE)
    target = tmp_path / _CI_PATH
    target.parent.mkdir(parents=True)
    target.write_text("name: mine\non: [push]\njobs: {}\n", encoding="utf-8")

    with pytest.raises(context.TaskRefused) as refused:
        workflows_task.generate()

    assert "test:generated" not in str(refused.value)


def _launched(monkeypatch, capsys, check: bool) -> tuple[object, str]:
    """`support github workflows` as the launcher runs it: through `simplon.cli.run_app`, which prints a task's
    refusal as its message alone and leaves every other exception its traceback (si#544)."""
    import typer

    from simplon import cli
    monkeypatch.setattr("sys.argv", ["demo"])
    app = typer.Typer()

    @app.command()
    def body() -> None:
        raise SystemExit(workflows_task.generate(check=check))

    with pytest.raises(SystemExit) as exited:
        cli.run_app(app, prog_name="demo")
    return exited.value.code, _said(capsys)


@pytest.mark.parametrize("shape", ["foreign-ci", "retired-jobs", "retired-handwritten"])
@pytest.mark.parametrize("check", [False, True])
def test_a_load_refusal_reaches_the_launcher_as_its_diagnosis_alone(tmp_path, monkeypatch, capsys, check, shape):
    """si#1166: the two shapes measured on swi and agile-cockpit (and `handwritten:`, the other retired si#864
    word) printed a traceback before the diagnosis, which reads as a crash. Rc 1 and the message alone."""
    declared = _DECLARED_CI.replace('            exception: "a test fixture"\n', "")
    body = {"foreign-ci": _THREE, "retired-jobs": _THREE + declared,
            "retired-handwritten": _THREE + declared.replace("          ci:\n", "          ci:\n            handwritten: yes\n")}[shape]
    _product(tmp_path, monkeypatch, body)
    if shape == "foreign-ci":
        (tmp_path / _CI_PATH).parent.mkdir(parents=True)
        (tmp_path / _CI_PATH).write_text("name: mine\non: [push]\njobs: {}\n", encoding="utf-8")

    rc, said = _launched(monkeypatch, capsys, check)

    assert rc == 1
    assert "Traceback" not in said and "ValueError" not in said
    assert {"foreign-ci": "exists and was not generated", "retired-jobs": "is no Exception (si#864)",
            "retired-handwritten": "`handwritten:` is retired (si#864)"}[shape] in said


@pytest.mark.parametrize("check", [False, True])
def test_a_run_that_loses_nothing_says_nothing_about_it(tmp_path, monkeypatch, capsys, check):
    """The kernel's own file, overwritten or checked again: no support command is lost, so no line says one is."""
    _product(tmp_path, monkeypatch, _THREE)
    assert workflows_task.generate() == 0
    capsys.readouterr()

    assert workflows_task.generate(check=check) == 0

    assert "test:generated" not in _said(capsys)


def test_a_generated_ci_that_does_not_parse_says_it_was_not_compared(tmp_path, monkeypatch, capsys):
    """An unreadable file is no file that ran nothing: the run says it could not look."""
    _product(tmp_path, monkeypatch, _THREE)
    target = tmp_path / _CI_PATH
    target.parent.mkdir(parents=True)
    target.write_text("# GENERATED from demo.yaml\njobs: [unclosed\n", encoding="utf-8")

    workflows_task.generate()

    said = _said(capsys)
    assert _CI_PATH in said and "not compared" in said


@pytest.mark.parametrize("check", [False, True])
def test_a_product_command_at_a_kernel_coordinates_words_is_still_named(tmp_path, monkeypatch, capsys, check):
    """The product's own `support install` (its own task, not the catalogue's) is no kernel step: dropping it is named."""
    _product(tmp_path, monkeypatch, _THREE + """
        support:
          tasks:
            install: { command: ship, unattended: true, override: true }
        """)
    target = tmp_path / _CI_PATH
    target.parent.mkdir(parents=True)
    target.write_text(_SWI_LIKE.replace("support completion-check", "support install"), encoding="utf-8")

    workflows_task.generate(check=check)

    said = "\n".join(line for line in _said(capsys).splitlines() if "si#996" in line)
    assert "./demo.sh support install" in said


@pytest.mark.parametrize("check", [False, True])
def test_a_kernel_step_placed_under_the_products_own_name_is_not_named(tmp_path, monkeypatch, capsys, check):
    """The kernel's preflight placed as `support runner disk-check` is still the kernel's step: its name is the
    product's."""
    _product(tmp_path, monkeypatch, _THREE + """
        support:
          groups:
            runner:
              tasks:
                disk-check: { command: "runner:disk-preflight" }
        """)
    target = tmp_path / _CI_PATH
    target.parent.mkdir(parents=True)
    target.write_text(_SWI_LIKE.replace("support completion-check", "support runner disk-check"), encoding="utf-8")

    workflows_task.generate(check=check)

    assert "si#996" not in _said(capsys)


def test_platform_cells_are_the_measured_five() -> None:
    # act: the cells cleon ci.yml and asbundle build-matrix.yml carry (si#860, measured 2026-11-23); macos-arm64 and
    # windows-x64 on the moving labels since si#686 (Marco 2026-12-15)
    cells = workflowschema.PLATFORMS

    # assert
    assert tuple(cells) == ("linux-x64", "linux-arm64", "macos-x64", "macos-arm64", "windows-x64")
    assert [c.label for c in cells.values()] == [
        "ubuntu-24.04", "ubuntu-24.04-arm", "macos-15-intel", "macos-latest", "windows-latest"]
    assert [c.arch for c in cells.values()] == ["x86_64", "aarch64", "x86_64", "arm64", "x86_64"]
    assert [c.shell for c in cells.values()] == ["bash", "bash", "bash", "bash", "cmd"]
    assert [name for name, c in cells.items() if c.windows] == ["windows-x64"]


def test_a_step_may_carry_a_time_limit() -> None:
    # assert: absent by default, an int when set
    assert workflowschema.Step().timeout_minutes is None
    assert workflowschema.Step(timeout_minutes=75).timeout_minutes == 75


# --- one workflow per `cadence:` (si#860 task 3) ---------------------------------------------------------

_NIGHTLY_PATH = ".github/workflows/ci-nightly.yml"
_MANUAL_PATH = ".github/workflows/ci-manual.yml"
_SCHEDULED_PATH = ".github/workflows/ci-scheduled.yml"


def _generated(tmp_path, monkeypatch, body: str) -> dict[str, tuple[dict, str]]:
    """Every workflow `support github workflows` writes for `_HEAD` + `body`, read back by path: the real
    path, so the `on:` trap and the notes are the renderer's, not a model's."""
    _product(tmp_path, monkeypatch, body)
    assert workflows_task.generate() == 0
    out = {}
    for path in sorted((tmp_path / ".github/workflows").iterdir()):
        text = path.read_text(encoding="utf-8")
        out[f".github/workflows/{path.name}"] = (yaml.safe_load(text), text)
    return out


def _job_runs(doc: dict, job: str) -> list[str]:
    return [step["run"].removeprefix("exec ./demo.sh ") for step in doc["jobs"][job]["steps"]
            if step.get("name") not in workflowgen.KERNEL_STEP_NAMES and "run" in step]


def _comments(text: str) -> str:
    return " ".join(line.strip().removeprefix("#").strip() for line in text.splitlines()
                    if line.strip().startswith("#"))


_NIGHTLY = """
        ci:
          test:
            tasks:
              one: { command: ship, level: system, type: functional, unattended: true }
              late: { command: ship, level: system, type: functional, unattended: true, ci: { cadence: nightly } }
        """


def test_nightly_leaf_leaves_the_push_workflow(tmp_path, monkeypatch):
    # act
    files = _generated(tmp_path, monkeypatch, _NIGHTLY)

    # assert: the push file lost the leaf, the nightly file has it, on the kernel's cron and on dispatch
    assert set(files) == {_CI_PATH, _NIGHTLY_PATH}
    push, _ = files[_CI_PATH]
    nightly, _ = files[_NIGHTLY_PATH]
    assert _job_runs(push, "ci") == ["test one"]
    assert _job_runs(nightly, "ci") == ["test late"]
    assert nightly["name"] == "ci-nightly"
    assert nightly[True] == {"schedule": [{"cron": cipipeline.NIGHTLY_CRON}], "workflow_dispatch": None}
    assert cipipeline.NIGHTLY_CRON == "17 2 * * *"
    assert push[True] == workflowgen._CI_TRIGGER


def test_manual_cadence_is_dispatch_only(tmp_path, monkeypatch):
    files = _generated(tmp_path, monkeypatch, _NIGHTLY.replace("cadence: nightly", "cadence: manual"))

    assert set(files) == {_CI_PATH, _MANUAL_PATH}
    manual, _ = files[_MANUAL_PATH]
    assert manual["name"] == "ci-manual"
    assert manual[True] == {"workflow_dispatch": None}
    assert _job_runs(manual, "ci") == ["test late"]


def test_cron_strings_share_one_file_one_job_each(tmp_path, monkeypatch):
    """Review Focus 5: the same cron is one job, a different cron another, each gated on its own schedule and
    both run on dispatch."""
    body = """
        ci:
          test:
            tasks:
              one: { command: ship, level: system, type: functional, unattended: true }
              a: { command: ship, level: system, type: functional, unattended: true, ci: { cadence: "0 3 * * *" } }
              b: { command: ship, level: system, type: functional, unattended: true, ci: { cadence: "*/30 4 * * 1" } }
              c: { command: ship, level: system, type: functional, unattended: true, ci: { cadence: "0  3 * * *" } }
        """
    files = _generated(tmp_path, monkeypatch, body)

    assert set(files) == {_CI_PATH, _SCHEDULED_PATH}
    scheduled, _ = files[_SCHEDULED_PATH]
    assert scheduled["name"] == "ci-scheduled"
    assert list(scheduled["jobs"]) == ["ci-1", "ci-2"]
    assert _job_runs(scheduled, "ci-1") == ["test a", "test c"]
    assert _job_runs(scheduled, "ci-2") == ["test b"]
    assert scheduled["jobs"]["ci-1"]["if"] == (
        "${{ github.event_name == 'workflow_dispatch' || github.event.schedule == '0 3 * * *' }}")
    assert scheduled["jobs"]["ci-2"]["if"] == (
        "${{ github.event_name == 'workflow_dispatch' || github.event.schedule == '*/30 4 * * 1' }}")
    assert scheduled[True] == {"schedule": [{"cron": "0 3 * * *"}, {"cron": "*/30 4 * * 1"}],
                               "workflow_dispatch": None}
    push, _ = files[_CI_PATH]
    assert _job_runs(push, "ci") == ["test one"]


def test_cadence_workflow_carries_the_report_last(tmp_path, monkeypatch):
    """A report with no cadence of its own is a verdict over whichever run it ends: it closes every workflow."""
    body = """
        ci:
          test:
            tasks:
              report: { command: "test:report" }
              one: { command: ship, level: system, type: functional, unattended: true }
              late: { command: ship, level: system, type: functional, unattended: true, ci: { cadence: nightly } }
        """ + textwrap.indent(textwrap.dedent(_SUITES), " " * 8)
    files = _generated(tmp_path, monkeypatch, body)

    for path, leaf in ((_CI_PATH, "test one"), (_NIGHTLY_PATH, "test late")):
        doc, _ = files[path]
        assert _job_runs(doc, "ci") == [leaf, "test report"]
        steps = [step for step in doc["jobs"]["ci"]["steps"] if step.get("name") not in workflowgen.KERNEL_STEP_NAMES]
        report = next(at for at, step in enumerate(steps) if step.get("run") == "exec ./demo.sh test report")
        assert steps[report]["if"] == "${{ always() && steps.prepare_checkout.outcome == 'success' }}"
        assert steps[report + 1]["uses"] == workflowgen.UPLOAD_ACTION
        assert steps[report + 1]["if"] == "always()"


def test_cadence_workflow_does_not_cancel_in_progress(tmp_path, monkeypatch):
    files = _generated(tmp_path, monkeypatch, _NIGHTLY)

    nightly, _ = files[_NIGHTLY_PATH]
    assert nightly["concurrency"] == {"group": "ci-nightly", "cancel-in-progress": False}
    assert nightly["permissions"] == {"contents": "read"}
    push, _ = files[_CI_PATH]
    assert push["concurrency"]["cancel-in-progress"] is True


def test_push_ci_cancels_a_superseded_pull_request_run_only(tmp_path, monkeypatch):
    """si#990 (Marco's option C): only a pull-request run shares a group, per ref, so the next push to the pull
    request cancels the run in progress; a run on the default branch or a dispatch takes a group of its own
    (its run id), so it is never cancelled and never displaces a waiting one. No branch name is written."""
    files = _generated(tmp_path, monkeypatch, _NIGHTLY)

    push, _ = files[_CI_PATH]
    assert push["concurrency"] == {
        "group": "ci-${{ github.event_name == 'pull_request' && github.ref || github.run_id }}",
        "cancel-in-progress": True}
    assert "main" not in push["concurrency"]["group"]


_MAIN_GROUP = "ci-${{ github.event_name == 'workflow_dispatch' && github.run_id || github.ref }}"


def _with_main_queue(queue: str) -> str:
    """`_NIGHTLY` with `ci: main_queue:` beside its groups."""
    return textwrap.dedent(_NIGHTLY).replace("ci:\n", f"ci:\n  main_queue: {queue}\n", 1)


def test_main_queue_single_collapses_waiting_push_runs_and_cancels_only_a_pull_request_run(tmp_path, monkeypatch):
    """si#1075: `ci: main_queue: single` puts a push run in its ref's group, so of the push runs waiting behind one in
    progress GitHub keeps the newest; only a pull-request run cancels the run in progress, and a dispatch keeps a
    group of its own. The cadence file keeps its own group. Still no branch name."""
    # act
    files = _generated(tmp_path, monkeypatch, _with_main_queue("single"))

    # assert
    push, _ = files[_CI_PATH]
    assert push["concurrency"] == {"group": _MAIN_GROUP,
                                   "cancel-in-progress": "${{ github.event_name == 'pull_request' }}"}
    assert "main" not in push["concurrency"]["group"]
    nightly, _ = files[_NIGHTLY_PATH]
    assert nightly["concurrency"] == {"group": "ci-nightly", "cancel-in-progress": False}


def test_main_queue_max_queues_every_push_in_order_and_never_cancels(tmp_path, monkeypatch):
    """si#1075: `ci: main_queue: max` is GitHub's `queue: max`, which GitHub refuses beside `cancel-in-progress:
    true`: every push runs in order, and no run in progress is cancelled, a pull request's included."""
    files = _generated(tmp_path, monkeypatch, _with_main_queue("max"))

    push, _ = files[_CI_PATH]
    assert push["concurrency"] == {"group": _MAIN_GROUP, "cancel-in-progress": False, "queue": "max"}


def test_main_queue_each_is_the_default_one_run_per_push(tmp_path, monkeypatch):
    """si#1075: `main_queue: each` says what an unwritten key says (si#990), so the default did not move."""
    (tmp_path / "each").mkdir()
    (tmp_path / "none").mkdir()
    written = _generated(tmp_path / "each", monkeypatch, _with_main_queue("each"))[_CI_PATH][0]
    unwritten = _generated(tmp_path / "none", monkeypatch, _NIGHTLY)[_CI_PATH][0]

    assert written["concurrency"] == unwritten["concurrency"] == {
        "group": "ci-${{ github.event_name == 'pull_request' && github.ref || github.run_id }}",
        "cancel-in-progress": True}


@pytest.mark.parametrize("value", ["newest", "true", "[single]"], ids=["word", "bool", "list"])
def test_a_main_queue_that_names_no_queue_is_refused(value):
    # arrange: a typo or a boolean would otherwise keep one run per push without a word
    text = textwrap.dedent(_NIGHTLY).replace("ci:\n", f"ci:\n  main_queue: {value}\n", 1)

    # act / assert
    with pytest.raises(ValueError, match=r"`ci: main_queue:` is `each` .* `single` .* or `max`"):
        _load(text)


def test_a_main_queue_beside_a_declared_ci_workflow_is_refused(tmp_path, monkeypatch):
    """si#1075 review: with `workflows: ci:` declared the kernel derives no ci.yml, so the key would do nothing."""
    _product(tmp_path, monkeypatch, """
        ci:
          main_queue: single
          build:
            tasks:
              one: { command: ship, level: system, type: functional, unattended: true }
        """ + _DECLARED_CI)

    with pytest.raises(ValueError, match=r"`ci: main_queue: single` shapes the derived ci.yml, and the manifest "
                                         r"declares `workflows: ci:`"):
        workflows_task.generate()


def _with_trigger(trigger: str, queue: str = "") -> str:
    """`_NIGHTLY` with `ci: trigger:` (and `ci: main_queue:` where given) beside its groups."""
    said = f"ci:\n  trigger: {trigger}\n" + (f"  main_queue: {queue}\n" if queue else "")
    return textwrap.dedent(_NIGHTLY).replace("ci:\n", said, 1)


_SUPERSEDED_PUSH = "github.event_name == 'push' && github.ref != 'refs/heads/main'"


def test_trigger_push_runs_ci_on_every_push_and_on_no_pull_request(tmp_path, monkeypatch):
    """si#1058 (netctl#935): `ci: trigger: push` starts ci.yml on a push to any branch and on a dispatch, never on a
    pull request event, so a pull request's head is verified once per push and not twice."""
    files = _generated(tmp_path, monkeypatch, _with_trigger("push"))

    push, _ = files[_CI_PATH]
    assert push[True] == {"push": None, "workflow_dispatch": None}  # YAML 1.1 reads the bare key `on` as a bool
    nightly, _ = files[_NIGHTLY_PATH]
    assert "push" not in nightly[True] and "pull_request" not in nightly[True]


def test_trigger_push_cancels_a_superseded_branch_run_and_never_a_default_branch_run(tmp_path, monkeypatch):
    """si#1058: under `ci: trigger: push` a branch's head is what a pull request's is under the default trigger, so a
    push to a branch other than the default one shares its ref's group and cancels the run it supersedes (netctl#936);
    a default-branch push or a dispatch takes its run id and is never cancelled (netctl#976, si#990)."""
    files = _generated(tmp_path, monkeypatch, _with_trigger("push"))

    push, _ = files[_CI_PATH]
    assert push["concurrency"] == {"group": f"ci-${{{{ {_SUPERSEDED_PUSH} && github.ref || github.run_id }}}}",
                                   "cancel-in-progress": True}


def test_trigger_push_with_main_queue_single_cancels_only_a_branch_run(tmp_path, monkeypatch):
    """si#1058 beside si#1075: the queue keeps its group; what cancels a run in progress is a branch push, as a pull
    request run does under the default trigger."""
    files = _generated(tmp_path, monkeypatch, _with_trigger("push", queue="single"))

    push, _ = files[_CI_PATH]
    assert push["concurrency"] == {"group": _MAIN_GROUP, "cancel-in-progress": f"${{{{ {_SUPERSEDED_PUSH} }}}}"}


def test_trigger_pull_request_is_the_default(tmp_path, monkeypatch):
    """si#1058: `ci: trigger: pull_request` says what an unwritten key says, so the default did not move."""
    (tmp_path / "said").mkdir()
    (tmp_path / "none").mkdir()
    written = _generated(tmp_path / "said", monkeypatch, _with_trigger("pull_request"))[_CI_PATH][0]
    unwritten = _generated(tmp_path / "none", monkeypatch, _NIGHTLY)[_CI_PATH][0]

    assert written[True] == unwritten[True] == {"pull_request": None, "push": {"branches": ["main", "release/v*"]},
                                                "workflow_dispatch": None}
    assert written["concurrency"] == unwritten["concurrency"]


@pytest.mark.parametrize("value", ["pull-request", "true", "[push]"], ids=["word", "bool", "list"])
def test_a_trigger_that_names_no_trigger_is_refused(value):
    # arrange: a typo would otherwise keep the pull request trigger without a word
    text = textwrap.dedent(_NIGHTLY).replace("ci:\n", f"ci:\n  trigger: {value}\n", 1)

    # act / assert
    with pytest.raises(ValueError, match=r"`ci: trigger:` is `pull_request` .* or `push`"):
        _load(text)


def test_a_trigger_beside_a_declared_ci_workflow_is_refused(tmp_path, monkeypatch):
    """si#1058: with `workflows: ci:` declared the kernel derives no ci.yml, so the key would do nothing."""
    _product(tmp_path, monkeypatch, """
        ci:
          trigger: push
          build:
            tasks:
              one: { command: ship, level: system, type: functional, unattended: true }
        """ + _DECLARED_CI)

    with pytest.raises(ValueError, match=r"`ci: trigger: push` shapes the derived ci.yml, and the manifest "
                                         r"declares `workflows: ci:`"):
        workflows_task.generate()


def test_consumer_of_a_nightly_producer_is_refused():
    """Review Focus 4: the push run has no producer, so the consumer would fail on a missing file."""
    loaded = _load("""
        ci:
          build:
            tasks:
              b-produce:
                { command: "toolchain:run", unattended: true, produces: { out: doc }, ci: { cadence: nightly } }
              t-consume: { command: "toolchain:run", unattended: true, consumes: { source: doc } }
        """)
    with pytest.raises(ValueError, match=r"'build t-consume' consumes 'doc', which 'build b-produce' produces.*"
                                         r"cadence: nightly"):
        cipipeline.derive(loaded, {})


def test_consumers_on_different_crons_are_refused():
    """The same check per job: two crons fire apart, so a producer on one is absent from the other's run."""
    loaded = _load("""
        ci:
          build:
            tasks:
              one: { command: ship, level: system, type: functional, unattended: true }
              b-produce:
                { command: "toolchain:run", unattended: true, produces: { out: doc }, ci: { cadence: "0 3 * * *" } }
              t-consume:
                { command: "toolchain:run", unattended: true, consumes: { source: doc }, ci: { cadence: "0 4 * * *" } }
        """)
    with pytest.raises(ValueError, match=r"'build t-consume' consumes 'doc'.*'build b-produce'.*0 3 \* \* \*"):
        cipipeline.derive_all(loaded, {})


def test_all_leaves_scheduled_refuses_the_push_workflow():
    """Review Focus 2: ci.yml would verify nothing on a push, and the refusal says where the leaves went."""
    loaded = _load("""
        ci:
          test:
            tasks:
              late: { command: ship, level: system, type: functional, unattended: true, ci: { cadence: nightly } }
        """)
    with pytest.raises(ValueError, match="the push path verifies nothing") as raised:
        cipipeline.derive(loaded, {})
    assert "ci-nightly.yml" in str(raised.value)


def test_skipped_and_cadence_notes(tmp_path, monkeypatch):
    files = _generated(tmp_path, monkeypatch, _NIGHTLY)

    _, push = files[_CI_PATH]
    _, nightly = files[_NIGHTLY_PATH]
    assert "Left out:" in push
    assert "`test late` - it has `cadence: nightly`, so it runs in ci-nightly.yml" in _comments(push)
    said = _comments(nightly)
    assert "`cadence: nightly`" in said and cipipeline.NIGHTLY_CRON in said
    assert "`test one`" not in said  # a push leaf is not listed in every cadence file


def test_derive_all_puts_the_push_workflow_first():
    loaded = _load("""
        ci:
          test:
            tasks:
              d: { command: ship, level: system, type: functional, unattended: true, ci: { cadence: "0 3 * * *" } }
              m: { command: ship, level: system, type: functional, unattended: true, ci: { cadence: manual } }
              one: { command: ship, level: system, type: functional, unattended: true }
              n: { command: ship, level: system, type: functional, unattended: true, ci: { cadence: nightly } }
        """)
    derivations = cipipeline.derive_all(loaded, {})
    assert [d.model.path for d in derivations] == [
        cipipeline.CADENCE_PATHS[""], cipipeline.CADENCE_PATHS["nightly"], cipipeline.CADENCE_PATHS["manual"],
        _SCHEDULED_PATH]
    assert [d.model.title for d in derivations] == ["ci", "ci-nightly", "ci-manual", "ci-scheduled"]
    assert cipipeline.derive(loaded, {}).model == derivations[0].model


def test_declared_workflows_and_only_cadence_leaves_still_derive_them(tmp_path, monkeypatch):
    """With other workflows declared and no push leaf, no ci.yml is derived (#858), and the nightly file still
    is: it has something to run."""
    _product(tmp_path, monkeypatch, """
        ci:
          test:
            tasks:
              late: { command: ship, level: system, type: functional, unattended: true, ci: { cadence: nightly } }
        """ + _OTHER_WORKFLOW)
    release = tmp_path / ".github/workflows/release.yml"
    release.parent.mkdir(parents=True)
    release.write_text("name: release\n", encoding="utf-8")

    assert workflows_task.generate() == 0
    assert not (tmp_path / _CI_PATH).exists()
    assert (tmp_path / _NIGHTLY_PATH).exists()


def test_the_scheduled_jobs_have_one_report_of_both(tmp_path, monkeypatch):
    """A dispatch runs every job of ci-scheduled.yml in one run, and each hands its results to the one report under a name
    of its own (upload-artifact@v4 refuses a second artifact of one name in a run)."""
    body = """
        ci:
          test:
            tasks:
              report: { command: "test:report" }
              one: { command: ship, level: system, type: functional, unattended: true }
              a: { command: ship, level: system, type: functional, unattended: true, ci: { cadence: "0 3 * * *" } }
              b: { command: ship, level: system, type: functional, unattended: true, ci: { cadence: "0 4 * * *" } }
        """ + textwrap.indent(textwrap.dedent(_SUITES), " " * 8)
    files = _generated(tmp_path, monkeypatch, body)

    def uploaded(doc: dict, job: str) -> list[str]:
        return [step["with"]["name"] for step in doc["jobs"][job]["steps"]
                if step.get("uses") == workflowgen.UPLOAD_ACTION]

    scheduled, _ = files[_SCHEDULED_PATH]
    assert uploaded(scheduled, "ci-1") == ["test-results-ci-scheduled-ci-1-${{ github.run_attempt }}"]
    assert uploaded(scheduled, "ci-2") == ["test-results-ci-scheduled-ci-2-${{ github.run_attempt }}"]
    assert uploaded(scheduled, "test-report") == ["allure-report"]
    assert set(scheduled["jobs"]["test-report"]["needs"]) >= {"ci-1", "ci-2"}
    push, _ = files[_CI_PATH]
    assert uploaded(push, "ci") == ["allure-report"]


# --- matrix cells: `ci: { python: }` and `ci: { platforms: }` (si#860 task 4) ----------------------------

_PYTHON = """
        ci:
          test:
            tasks:
              one: { command: ship, level: system, type: functional, unattended: true }
              suite: { command: ship, level: system, type: functional, unattended: true, ci: { python: ["3.12", "3.13"] } }
        """

_PLATFORMS = """
        ci:
          test:
            tasks:
              one: { command: ship, level: system, type: functional, unattended: true }
              suite: { command: ship, level: system, type: functional, unattended: true, ci: { platforms: [linux-x64, macos-arm64, windows-x64] } }
        """


def _top(*parts: str) -> str:
    """Top-level manifest sections, indented to sit beside an 8-space-indented body before `_text` dedents."""
    return "".join(textwrap.indent(textwrap.dedent(part), " " * 8) for part in parts)


def _cell_steps(doc: dict, job: str) -> list[dict]:
    return [step for step in doc["jobs"][job]["steps"] if step.get("name") not in workflowgen.KERNEL_STEP_NAMES]


def _cell_runs(doc: dict, job: str) -> list[str]:
    return [step["run"] for step in _cell_steps(doc, job) if "run" in step]


def test_python_cells_add_a_job_and_keep_the_main_run(tmp_path, monkeypatch):
    # act
    files = _generated(tmp_path, monkeypatch, _PYTHON)

    # assert: decision 5, the leaf runs in the main job AND once per version in a job of its own
    push, text = files[_CI_PATH]
    assert list(push["jobs"]) == ["ci", "test-suite-python"]
    assert _job_runs(push, "ci") == ["test one", "test suite"]
    cell = push["jobs"]["test-suite-python"]
    assert cell["runs-on"] == "ubuntu-latest"
    assert cell["strategy"] == {"fail-fast": False, "matrix": {"python": ["3.12", "3.13"]}}
    setup = [step for step in cell["steps"] if step.get("uses") == workflowgen.SETUP_PYTHON_ACTION]
    assert setup == [{"uses": workflowgen.SETUP_PYTHON_ACTION, "with": {"python-version": "${{ matrix.python }}"}}]
    assert any(step.get("uses") == workflowgen.CHECKOUT_ACTION for step in cell["steps"])
    assert _job_runs(push, "test-suite-python") == ["test suite"]
    # a cell carries no report: its result is its job's colour, and the file says so
    assert not any(step.get("uses") == workflowgen.UPLOAD_ACTION for step in cell["steps"])
    assert "carries no report" in _comments(text)


def test_python_cell_runs_on_github_ubuntu_under_a_self_hosted_runner(tmp_path, monkeypatch):
    """A cell is a hosted machine whatever the product's `runner:` is: no disk preflight, no docker probe, no
    bootstrap env; `support install` it does get, like the main job, where the product names it in `ci: prepare:`."""
    files = _generated(tmp_path, monkeypatch, _preparing(_PYTHON + _top(_SELF_HOSTED)))

    push, _ = files[_CI_PATH]
    assert push["jobs"]["ci"]["runs-on"] == "ghr-8"
    assert "support runner disk-preflight" in _job_runs(push, "ci")
    cell = push["jobs"]["test-suite-python"]
    assert cell["runs-on"] == "ubuntu-latest"
    assert "env" not in cell
    assert _job_runs(push, "test-suite-python") == ["support install", "test suite"]


def test_platform_cells_replace_the_main_run(tmp_path, monkeypatch):
    files = _generated(tmp_path, monkeypatch, _PLATFORMS)

    # assert: decision 6, the leaf runs only in its cells
    push, text = files[_CI_PATH]
    assert list(push["jobs"]) == ["ci", "test-suite-platforms"]
    assert _job_runs(push, "ci") == ["test one"]
    cell = push["jobs"]["test-suite-platforms"]
    assert cell["runs-on"] == "${{ matrix.os }}"
    assert cell["defaults"] == {"run": {"shell": "${{ matrix.shell }}"}}
    rows = cell["strategy"]["matrix"]["include"]
    assert cell["strategy"]["fail-fast"] is False
    assert [row["cell"] for row in rows] == ["linux-x64", "macos-arm64", "windows-x64"]
    for row in rows:
        platform = workflowschema.PLATFORMS[row["cell"]]
        assert (row["os"], row["arch"], row["shell"]) == (platform.label, platform.arch, platform.shell)
    assert rows[0]["entry"] == f"exec {context.launcher('demo')}"
    assert _cell_runs(push, "test-suite-platforms")[-1] == "${{ matrix.entry }} test suite"
    assert not any(step.get("uses") == workflowgen.UPLOAD_ACTION for step in cell["steps"])
    assert "carries no report" in _comments(text)


def test_a_workflow_of_only_platform_cells_runs_no_main_job(tmp_path, monkeypatch):
    """cleon's and asbundle's measured shape: the cells run by dispatch alone. The manual workflow has no leaf
    for a main job, and the cells are something to run, so it is the cell job alone rather than a refusal."""
    body = _PLATFORMS.replace("platforms: [", "cadence: manual, platforms: [")

    files = _generated(tmp_path, monkeypatch, body)

    manual, _ = files[_MANUAL_PATH]
    assert list(manual["jobs"]) == ["test-suite-platforms"]
    push, _ = files[_CI_PATH]
    assert list(push["jobs"]) == ["ci"]


def test_a_platform_job_with_a_windows_cell_configures_git_there_alone_before_the_checkout(tmp_path, monkeypatch):
    """si#1250: the matrix job's cells share one step list, so the step is the Windows cell's by its `if:`."""
    files = _generated(tmp_path, monkeypatch, _PLATFORMS)

    push, _ = files[_CI_PATH]
    steps = push["jobs"]["test-suite-platforms"]["steps"]
    at = next(i for i, step in enumerate(steps) if step.get("name") == workflowgen.WINDOWS_GIT_NAME)
    assert steps[at] == {"name": "Configure git for a Windows checkout", "if": "runner.os == 'Windows'",
                         "shell": "bash",
                         "run": "git config --global core.autocrlf true\ngit config --global core.longpaths true\n"}
    assert steps[at + 1]["uses"] == workflowgen.CHECKOUT_ACTION
    # a job with no Windows cell, and the main job, get no such step
    (tmp_path / "unix").mkdir()
    files = _generated(tmp_path / "unix", monkeypatch, _PLATFORMS.replace(", windows-x64", ""))
    push, _ = files[_CI_PATH]
    assert not any(step.get("name") == workflowgen.WINDOWS_GIT_NAME
                   for job in push["jobs"].values() for step in job["steps"])


def test_windows_cell_runs_the_cmd_launcher(tmp_path, monkeypatch):
    files = _generated(tmp_path, monkeypatch, _PLATFORMS)

    push, _ = files[_CI_PATH]
    rows = {row["cell"]: row for row in push["jobs"]["test-suite-platforms"]["strategy"]["matrix"]["include"]}
    assert rows["windows-x64"]["shell"] == "cmd"
    assert rows["windows-x64"]["entry"] == "demo.cmd"
    # si#666: every bash row execs the launcher; cmd has no exec builtin
    assert rows["linux-x64"]["entry"] == "exec ./demo.sh"
    assert rows["macos-arm64"]["entry"] == "exec ./demo.sh"


def test_platform_job_asserts_the_architecture(tmp_path, monkeypatch):
    """A cell that silently runs the wrong architecture looks complete: the job checks `uname -m` against the
    cell's expected value before the leaf, in bash on every cell (Git Bash on windows-2025 prints x86_64)."""
    files = _generated(tmp_path, monkeypatch, _PLATFORMS)

    push, _ = files[_CI_PATH]
    steps = _cell_steps(push, "test-suite-platforms")
    (check,) = [step for step in steps if "uname -m" in step.get("run", "")]
    assert check["shell"] == "bash"
    assert "${{ matrix.arch }}" in str(check.get("env", {})) + check["run"]
    assert "::error::" in check["run"] and "exit 1" in check["run"]
    assert steps.index(check) < steps.index(next(s for s in steps if s.get("run", "").endswith("test suite")))


def test_platform_arch_check_fails_on_a_mismatch_and_passes_on_a_match(tmp_path, monkeypatch):
    """The assertion's script, run in bash with the cell's value and a wrong one: see it red."""
    import subprocess
    files = _generated(tmp_path, monkeypatch, _PLATFORMS)
    push, _ = files[_CI_PATH]
    (check,) = [s for s in _cell_steps(push, "test-suite-platforms") if "uname -m" in s.get("run", "")]
    here = subprocess.run(["uname", "-m"], capture_output=True, text=True, check=True).stdout.strip()

    def run(arch: str) -> subprocess.CompletedProcess[str]:
        env = {name: str(value).replace("${{ matrix.arch }}", arch).replace("${{ matrix.cell }}", "x")
               for name, value in check.get("env", {}).items()}
        script = check["run"].replace("${{ matrix.arch }}", arch).replace("${{ matrix.cell }}", "x")
        return subprocess.run(["bash", "-c", script], capture_output=True, text=True,
                              env={"PATH": "/usr/bin:/bin", **env})

    assert run(here).returncode == 0
    wrong = run("not-" + here)
    assert wrong.returncode == 1
    assert "::error::" in wrong.stdout


@pytest.mark.parametrize("variant, job", [('python: ["3.12"]', "test-t-consume-python"),
                                          ("platforms: [linux-x64]", "test-t-consume-platforms")])
def test_cell_consumer_of_a_main_job_artifact(tmp_path, monkeypatch, variant, job):
    """Review Focus 1: a cell leaf that consumes what a main-job leaf produces.

    MEASURED FIRST (2026-11-23, `handoff.plan` read and run): a matrix CONSUMER is not refused - only a matrix
    PRODUCER is ("runs once per matrix entry"). The plan gives the consumer's job `needs:` on the producer's
    job and a download before the consuming step, and the producer's job an upload after its producing step;
    every cell downloads the same archive, which download-artifact allows. So the cell job gets `needs: ci`
    and the download, rather than a refusal, and never fails on a missing file."""
    body = f"""
        ci:
          build:
            tasks:
              b-produce: {{ command: "toolchain:run", unattended: true, produces: {{ out: doc }} }}
          test:
            tasks:
              t-consume: {{ command: "test:file", level: system, unattended: true, consumes: {{ file: doc }}, ci: {{ {variant} }} }}
        """

    files = _generated(tmp_path, monkeypatch, body)

    push, _ = files[_CI_PATH]
    cell = push["jobs"][job]
    assert cell["needs"] == "ci"
    steps = _cell_steps(push, job)
    download = next(at for at, s in enumerate(steps)
                    if s.get("uses") == workflowgen.DOWNLOAD_ACTION and s["with"]["name"] == "doc")
    leaf = next(at for at, s in enumerate(steps) if s.get("run", "").endswith("test t-consume"))
    assert download < leaf
    uploads = [s["with"]["name"] for s in push["jobs"]["ci"]["steps"] if s.get("uses") == workflowgen.UPLOAD_ACTION]
    assert uploads == ["doc"]


def test_a_cell_job_on_a_cron_carries_its_schedule_gate(tmp_path, monkeypatch):
    body = """
        ci:
          test:
            tasks:
              one: { command: ship, level: system, type: functional, unattended: true }
              a: { command: ship, level: system, type: functional, unattended: true, ci: { cadence: "0 3 * * *" } }
              suite: { command: ship, level: system, type: functional, unattended: true, ci: { cadence: "0 3 * * *", python: ["3.13"] } }
        """
    files = _generated(tmp_path, monkeypatch, body)

    scheduled, _ = files[_SCHEDULED_PATH]
    assert list(scheduled["jobs"]) == ["ci-1", "test-suite-python"]
    assert scheduled["jobs"]["test-suite-python"]["if"] == scheduled["jobs"]["ci-1"]["if"]


def test_the_model_carries_the_cell_matrix():
    loaded = _load(_PLATFORMS)
    (main, cell) = cipipeline.derive(loaded, {}).model.job
    assert main.matrix is None
    assert cell.key == "test-suite-platforms"
    assert cell.matrix == workflowschema.Matrix(platform=("linux-x64", "macos-arm64", "windows-x64"))
    loaded = _load(_PYTHON)
    (_, cell) = cipipeline.derive(loaded, {}).model.job
    assert cell.matrix == workflowschema.Matrix(python=("3.12", "3.13"))


def test_a_run_with_no_main_job_names_what_it_does_not_run(tmp_path, monkeypatch):
    """Review fix: with every leaf in platform cells there is no main job, and the file still says what the
    derived note says (the left-out leaves). The report has a job of its own (si#450: the cells run a test)."""
    body = """
        ci:
          test:
            tasks:
              report: { command: "test:report" }
              idle: { command: ship, level: system, type: functional, unattended: false }
              suite: { command: ship, level: system, type: functional, unattended: true, ci: { platforms: [linux-x64] } }
        """ + _top(_SUITES)

    files = _generated(tmp_path, monkeypatch, body)

    push, text = files[_CI_PATH]
    assert list(push["jobs"]) == ["test-suite-platforms", "test-report"]
    said = _comments(text)
    assert "does not run here" not in said
    assert "`test idle` - " + cipipeline.ATTENDED in said


def test_a_windows_cell_that_downloads_a_handoff_says_the_unpack_is_unmeasured(tmp_path, monkeypatch):
    """Review ruling: recorded, not refused. Only a job with a Windows cell AND a download says it."""
    body = """
        ci:
          build:
            tasks:
              b-produce: { command: "toolchain:run", unattended: true, produces: { out: doc } }
          test:
            tasks:
              t-consume:
                { command: "test:file", level: system, unattended: true, consumes: { file: doc }, ci: { platforms: [PLATS] } }
        """
    unmeasured = " ".join(cipipeline.WINDOWS_HANDOFF_UNMEASURED.split())
    for sub in "wln":
        (tmp_path / sub).mkdir()

    with_windows = _generated(tmp_path / "w", monkeypatch, body.replace("PLATS", "linux-x64, windows-x64"))
    assert unmeasured in _comments(with_windows[_CI_PATH][1])
    linux_only = _generated(tmp_path / "l", monkeypatch, body.replace("PLATS", "linux-x64"))
    assert unmeasured not in _comments(linux_only[_CI_PATH][1])
    no_download = _generated(tmp_path / "n", monkeypatch, _PLATFORMS)
    assert unmeasured not in _comments(no_download[_CI_PATH][1])


# --- `ci: { timeout_minutes: }` and `ci: { emulates: }` (si#860 task 5) -----------------------------------

_TIMEOUT = """
        ci:
          test:
            tasks:
              one: { command: ship, level: system, type: functional, unattended: true }
              lab: { command: ship, level: system, type: functional, unattended: true, ci: { timeout_minutes: 95 } }
        """

_EMULATES = """
        ci:
          build:
            tasks:
              one: { command: ship, level: system, type: functional, unattended: true }
          test:
            tasks:
              arm: { command: ship, level: system, type: functional, unattended: true, ci: { emulates: [linux/arm64] } }
              more: { command: ship, level: system, type: functional, unattended: true, ci: { emulates: [linux/arm64, linux/arm/v7] } }
        """


def _emulations(doc: dict, job: str) -> list[dict]:
    return [step for step in doc["jobs"][job]["steps"] if step.get("uses") == workflowgen.QEMU_ACTION]


def test_timeout_is_a_step_limit_in_a_shared_job(tmp_path, monkeypatch):
    files = _generated(tmp_path, monkeypatch, _TIMEOUT)

    # assert: decision 4, the leaf's own step carries the limit, the job and the other leaves none
    push, _ = files[_CI_PATH]
    steps = _cell_steps(push, "ci")
    lab = next(step for step in steps if step.get("run", "").endswith("test lab"))
    assert lab["timeout-minutes"] == 95
    one = next(step for step in steps if step.get("run", "").endswith("test one"))
    assert "timeout-minutes" not in one
    assert "timeout-minutes" not in push["jobs"]["ci"]
    lab_step = next(s for s in cipipeline.derive(_load(_TIMEOUT), {}).model.job[0].step
                    if s.task is not None and s.task.ci.timeout_minutes)
    assert lab_step.timeout_minutes == 95


def test_timeout_is_the_job_limit_in_a_cell_job(tmp_path, monkeypatch):
    body = """
        ci:
          test:
            tasks:
              one: { command: ship, level: system, type: functional, unattended: true }
              suite: { command: ship, level: system, type: functional, unattended: true, ci: { timeout_minutes: 40, platforms: [linux-x64, macos-arm64] } }
        """
    files = _generated(tmp_path, monkeypatch, body)

    # assert: decision 4, the same limit for every cell, as the job's; the step carries none of its own
    push, _ = files[_CI_PATH]
    cell = push["jobs"]["test-suite-platforms"]
    assert cell["timeout-minutes"] == 40
    assert not any("timeout-minutes" in step for step in _cell_steps(push, "test-suite-platforms"))
    (_, model_cell) = cipipeline.derive(_load(body), {}).model.job
    assert model_cell.timeout_minutes == 40


def test_emulation_registered_once_before_the_leaves(tmp_path, monkeypatch):
    from simplon.adapters.labhost import BINFMT_IMAGE

    files = _generated(tmp_path, monkeypatch, _preparing(_EMULATES + _top(_SELF_HOSTED)))

    # assert: decision 7, one step for the job, every platform once in first-written order, the release's shape
    push, _ = files[_CI_PATH]
    (emulation,) = _emulations(push, "ci")
    assert emulation["with"] == {"image": BINFMT_IMAGE, "platforms": "linux/arm64,linux/arm/v7"}
    assert emulation["id"] == cipipeline.PREPARE["emulation"]
    # after every preparation step, before the first leaf
    steps = _cell_steps(push, "ci")
    at = steps.index(emulation)
    assert [s.get("id") for s in steps[:at] if s.get("id")] == [
        workflowgen.CHECKOUT_ID, cipipeline.PREPARE["docker"], cipipeline.PREPARE["disk"], cipipeline.PREPARE["install"]]
    assert steps[at + 1]["run"].endswith("build one")
    # and a red registration skips every later leaf, like any preparation step
    arm = next(step for step in steps if step.get("run", "").endswith("test arm"))
    assert f"steps.{cipipeline.PREPARE['emulation']}.outcome == 'success'" in arm["if"]


def test_no_emulation_step_where_no_leaf_asks(tmp_path, monkeypatch):
    push, _ = _generated(tmp_path, monkeypatch, _THREE)[_CI_PATH]
    assert _emulations(push, "ci") == []


def test_emulation_in_the_python_cell_job(tmp_path, monkeypatch):
    """simplon's hand-written `suite-python-3-14`: a python cell whose leaf runs linux/arm64 files."""
    body = """
        ci:
          test:
            tasks:
              one: { command: ship, level: system, type: functional, unattended: true }
              suite: { command: ship, level: system, type: functional, unattended: true, ci: { python: ["3.14"], emulates: [linux/arm64] } }
        """
    files = _generated(tmp_path, monkeypatch, body)

    push, _ = files[_CI_PATH]
    (emulation,) = _emulations(push, "test-suite-python")
    assert emulation["with"]["platforms"] == "linux/arm64"
    steps = _cell_steps(push, "test-suite-python")
    assert steps.index(emulation) < next(i for i, s in enumerate(steps) if s.get("run", "").endswith("test suite"))
    # the main job runs the leaf too (decision 5), so it registers there as well
    assert len(_emulations(push, "ci")) == 1


def test_no_emulation_on_a_kind_that_cannot(tmp_path, monkeypatch):
    """#722, si#863: `self-hosted-container` (an LXC runner, `can_emulate = false`) registers nothing, and the
    file names the gap rather than a step that cannot work there."""
    container = _SELF_HOSTED.replace("self-hosted-debian", "self-hosted-container")

    files = _generated(tmp_path, monkeypatch, _preparing(_EMULATES + _top(container)))

    push, text = files[_CI_PATH]
    assert push["jobs"]["ci"]["runs-on"] == "ghr-8"
    assert _emulations(push, "ci") == []
    assert not any(str(step.get("uses", "")).startswith("docker/setup-qemu-action@")
                   for job in push["jobs"].values() for step in job["steps"])
    said = _comments(text)
    assert "self-hosted-container" in said and "cannot register emulation" in said, said
    assert "`runner:arm64`" in said, said
    assert "#722" in said and "linux/arm64, linux/arm/v7" in said
    # two leaves, so the plural verb; simplon's own ci.yml holds the singular (test_own_workflows)
    assert "`test arm`, `test more` name `ci: emulates:`" in said, said


# --- the final review of si#860: one switch rule, inert keys, the empty push run ---------------------------

_HANDWRITTEN_NIGHTLY = """
        workflows:
          ci-nightly: { exception: "ours" }
        """


def test_a_declared_cadence_key_switches_off_only_that_derived_file(tmp_path, monkeypatch):
    """Final review item 1: `workflows: ci-nightly:` is the product's own nightly file, so the derived one is not
    written and nothing is refused as two owners; ci.yml is still derived beside it."""
    _product(tmp_path, monkeypatch, _NIGHTLY + _HANDWRITTEN_NIGHTLY)
    own = tmp_path / _NIGHTLY_PATH
    own.parent.mkdir(parents=True)
    own.write_text("name: mine\n", encoding="utf-8")

    assert workflows_task.generate() == 0

    assert own.read_text(encoding="utf-8") == "name: mine\n"
    assert (tmp_path / _CI_PATH).read_text(encoding="utf-8").startswith("# GENERATED from demo.yaml")
    keys = [w.key for w in cipipeline.workflows(_load(_NIGHTLY + _HANDWRITTEN_NIGHTLY),
                                                yaml.safe_load(_text(_NIGHTLY + _HANDWRITTEN_NIGHTLY)),
                                                product="demo")]
    assert keys == ["ci-nightly", "ci"]
    assert workflows_task.generate(check=True) == 0


def test_a_declared_ci_keeps_the_derived_cadence_files(tmp_path, monkeypatch):
    """Final review item 1: `workflows: ci:` switches off ci.yml and only ci.yml, so a nightly leaf still gets
    its ci-nightly.yml rather than being dropped without a word."""
    body = """
        ci:
          build:
            tasks:
              one: { command: ship, level: system, type: functional, unattended: true }
              late: { command: ship, level: system, type: functional, unattended: true, ci: { cadence: nightly } }
        """ + _DECLARED_CI
    ctx = _product(tmp_path, monkeypatch, body)
    (declared,) = workflowgen.parse(ctx.manifest_data())

    assert workflows_task.generate() == 0

    assert not declared.derived
    assert "cipipeline" not in (tmp_path / _CI_PATH).read_text(encoding="utf-8")
    nightly = yaml.safe_load((tmp_path / _NIGHTLY_PATH).read_text(encoding="utf-8"))
    assert _job_runs(nightly, "ci") == ["build late"]


@pytest.mark.parametrize("key", ['python: ["3.14"]', "platforms: [linux-arm64]", "timeout_minutes: 30",
                                 "emulates: [linux/arm64]"])
def test_a_variant_key_on_a_push_leaf_under_a_declared_ci_is_refused(tmp_path, monkeypatch, key):
    """Final review item 2: ci.yml is the product's own, so a variant key on a leaf that would run there shapes
    nothing - a diagnosis, as `ci:` on a command no derived CI selects is (si#858)."""
    name = key.split(":", 1)[0]
    _product(tmp_path, monkeypatch, f"""
        ci:
          build:
            tasks:
              one: {{ command: ship, level: system, type: functional, unattended: true, ci: {{ {key} }} }}
        """ + _DECLARED_CI)

    with pytest.raises(ValueError) as refused:
        workflows_task.generate()

    said = str(refused.value)
    assert "'build one'" in said and f"`ci: {name}:`" in said
    assert "workflows: ci:" in said and "Take the key off" in said


def test_a_cadence_leaf_keeps_its_variant_keys_under_a_declared_ci(tmp_path, monkeypatch):
    """The refusal is for a key nothing reads: a nightly leaf's keys shape ci-nightly.yml, and an `after_all`
    leaf without a cadence ends every cadence file, so its keys are read there."""
    body = """
        ci:
          build:
            tasks:
              one: { command: ship, level: system, type: functional, unattended: true }
              late: { command: ship, level: system, type: functional, unattended: true, ci: { cadence: nightly, timeout_minutes: 20 } }
          test:
            tasks:
              report: { command: "test:report", ci: { timeout_minutes: 5 } }
        """ + textwrap.indent(textwrap.dedent(_SUITES), " " * 8) + _DECLARED_CI
    _product(tmp_path, monkeypatch, body)

    assert workflows_task.generate() == 0

    nightly = yaml.safe_load((tmp_path / _NIGHTLY_PATH).read_text(encoding="utf-8"))
    assert _job_runs(nightly, "ci") == ["build late", "test report"]


def test_a_push_run_emptied_by_cadences_says_where_the_leaves_went():
    """Final review item 3: the leaves are not missing, they run on a cadence; the push path verifies nothing,
    and the way out is a leaf without `cadence:` or a push CI of the product's own."""
    loaded = _load("""
        ci:
          test:
            tasks:
              late: { command: ship, level: system, type: functional, unattended: true, ci: { cadence: nightly } }
              weekly: { command: ship, level: system, type: functional, unattended: true, ci: { cadence: "0 3 * * 1" } }
        """)

    with pytest.raises(ValueError) as refused:
        cipipeline.derive(loaded, {})

    said = str(refused.value)
    assert "run in ci-nightly.yml, ci-scheduled.yml" in said
    assert "the push path verifies nothing" in said
    assert "without `cadence:`" in said
    assert "`workflows: ci:`" in said and "switches off only ci.yml" in said
    assert "hold no leaf a machine may run" not in said


def test_scheduled_concurrency_is_keyed_on_the_schedule(tmp_path, monkeypatch):
    """Final review item 9: GitHub keeps one pending run per concurrency group, so with one group a pending run
    of one cron would replace another cron's; each schedule, and dispatch, queues in a group of its own."""
    body = """
        ci:
          test:
            tasks:
              one: { command: ship, level: system, type: functional, unattended: true }
              a: { command: ship, level: system, type: functional, unattended: true, ci: { cadence: "0 3 * * *" } }
              b: { command: ship, level: system, type: functional, unattended: true, ci: { cadence: "0 4 * * *" } }
        """
    files = _generated(tmp_path, monkeypatch, body)

    scheduled, text = files[_SCHEDULED_PATH]
    assert scheduled["concurrency"] == {"group": "ci-scheduled-${{ github.event.schedule || 'dispatch' }}",
                                        "cancel-in-progress": False}
    assert "one pending run per schedule" in _comments(text)
    (tmp_path / "n").mkdir()
    nightly = _generated(tmp_path / "n", monkeypatch, _NIGHTLY)[_NIGHTLY_PATH][0]
    assert nightly["concurrency"] == {"group": "ci-nightly", "cancel-in-progress": False}


_DATA = yaml.safe_load(_HEAD)

_CELL_PRODUCER = """
        ci:
          build:
            tasks:
              b-produce: {{ command: "toolchain:run", unattended: true, produces: {{ out: {artifact} }}, ci: {{ {variant} }} }}
          test:
            tasks:
              t-consume: {{ command: "test:file", level: system, unattended: true, consumes: {{ file: {artifact} }}{consumer} }}
        """


@pytest.mark.parametrize(("variant", "consumer", "key"), [
    ("platforms: [linux-x64]", "", "platforms"),
    ('python: ["3.14"]', ', ci: { python: ["3.14"] }', "python"),
])
def test_a_cell_leaf_that_produces_for_another_leaf_is_refused(variant, consumer, key):
    """Final review item 5: a cell job runs its leaf once per cell, so its artifact would be produced once per cell
    (and once more in the main job for `python:`), and the run uploads an artifact once. Refused before the
    hand-off plan, in the manifest's words."""
    loaded = _load(_CELL_PRODUCER.format(artifact="doc", variant=variant, consumer=consumer))

    with pytest.raises(ValueError) as refused:
        cipipeline.derive(loaded, _DATA)

    said = str(refused.value)
    assert said.startswith("derived CI: 'build b-produce' declares `ci: " + key + ":`")
    assert "'doc'" in said and "'test t-consume'" in said
    assert "Take `ci: " + key + ":` off 'build b-produce'" in said and "`registry:`" in said


def test_a_cell_leaf_producing_a_fetched_artifact_is_not_refused():
    """An artifact with a `registry:` is fetched by its consumer, not handed over from the cell job."""
    loaded = _load(_CELL_PRODUCER.format(artifact="note", variant="platforms: [linux-x64]", consumer=""))

    derivation = cipipeline.derive(loaded, _DATA)

    assert [job.key for job in derivation.model.job] == ["ci", "build-b-produce-platforms"]


# --- si#863: `ci: params:`, a parameter bound where the kernel derives the leaf -----------------------------

_PICK = _HEAD.replace("commands:\n", 'commands:\n  pick: { impl: "simplon.test_impls:target_and_mode", help: "Pick." }\n')


def _rendered_with_pick(body: str) -> tuple[dict, manifest_mod.Manifest]:
    text = _PICK + textwrap.dedent(body)
    loaded = manifest_mod.load(text, catalogue=catalogue.load(), manifest_path="demo.yaml", validate_with=True)
    data = yaml.safe_load(text)
    workflow = cipipeline.to_workflow(cipipeline.derive(loaded, data), loaded, data, product="demo")
    out = workflowgen.render(workflow, manifest=loaded, product="demo", source="demo.yaml",
                             artifacts={}, reports="tests/reports")
    return yaml.safe_load(out), loaded


def test_ci_params_render_as_a_declared_step_s_params_in_every_job_the_leaf_runs_in():
    """Task 2b (a): the derived step hands the command what a declared step's `params:` would, by the same
    function, so `target` (no default in the body) is positional and `mode` an option - in the main job and in
    the python cell alike. The command's interactive form is untouched: `ci:` is read by no CLI."""
    doc, loaded = _rendered_with_pick("""
        ci:
          test:
            tasks:
              one: { command: ship, level: system, type: functional, unattended: true }
              pick: { command: pick, level: system, type: functional, unattended: true, ci: { params: { mode: slow, target: "a b" }, python: ["3.14"] } }
        """)

    declared = workflowgen._parameters(loaded, "test", "pick", {"mode": "slow", "target": "a b"}, where="declared")
    assert declared == " --mode slow -- 'a b'"
    assert _runs(doc) == ["test one", "test pick" + declared]
    assert _job_runs(doc, "test-pick-python") == ["test pick" + declared]


def test_a_leaf_without_ci_params_renders_bare():
    """`target` has no default, so since si#903 something must bind it; `with:` does, and adds nothing to the line."""
    doc, _ = _rendered_with_pick("""
        ci:
          test:
            tasks:
              pick: { command: pick, level: system, type: functional, unattended: true, with: { target: "a" } }
        """)
    assert _runs(doc) == ["test pick"]


def test_ci_params_on_a_push_leaf_under_a_declared_ci_is_refused(tmp_path, monkeypatch):
    """`_refuse_variants_nobody_derives` over the new key: the product's own ci.yml reads no `ci:`."""
    _product(tmp_path, monkeypatch, """
        ci:
          build:
            tasks:
              one: { command: ship, level: system, type: functional, unattended: true, ci: { params: { anything: x } } }
        """ + _DECLARED_CI)

    with pytest.raises(ValueError, match=r"'build one' declares `ci: params:` and has no `cadence:`"):
        workflows_task.generate()


def test_an_env_ci_param_naming_a_variable_github_sets_renders_as_the_shell_expands_it():
    """Task 2b review: `{ env: NAME }` takes a declared step's form and its rendering (si#488)."""
    doc, _ = _rendered_with_pick("""
        ci:
          test:
            tasks:
              pick: { command: pick, level: system, type: functional, unattended: true, ci: { params: { target: { env: GITHUB_SHA } } } }
        """)
    assert _runs(doc) == ['test pick -- "$GITHUB_SHA"']


def test_an_env_ci_param_naming_a_variable_nothing_sets_is_guarded_on_the_runner():
    """Asked per job: nothing in the derived job sets `NOPE`, and the runner may (si#1024), so the line is written
    guarded - unset on the runner, the step stops instead of running as if no value were given."""
    doc, _ = _rendered_with_pick("""
        ci:
          test:
            tasks:
              pick: { command: pick, level: system, type: functional, unattended: true, ci: { params: { target: { env: NOPE } } } }
        """)
    runs = [str(step.get("run", "")) for job in doc["jobs"].values() for step in job["steps"]]
    assert any(f'"${{NOPE?{workflowgen.UNSET_NOTE}}}"' in run for run in runs), runs


def test_the_model_step_carries_the_params():
    """The firn model's `Step.params` (si#863) is what the renderer reads, not the spec behind it."""
    loaded = manifest_mod.load(_PICK + textwrap.dedent("""
        ci:
          test:
            tasks:
              pick: { command: pick, level: system, type: functional, unattended: true, ci: { params: { mode: slow, target: { env: GITHUB_SHA } } } }
        """), catalogue=catalogue.load(), manifest_path="demo.yaml")
    (job,) = cipipeline.derive(loaded, {}).model.job
    (step,) = [step for step in job.step if step.task is not None]
    assert step.params == (workflowschema.StepParam(param_name="mode", param_value="slow"),
                           workflowschema.StepParam(param_name="target", param_env="GITHUB_SHA"))



def test_the_job_says_which_members_a_stop_on_failure_aggregate_binds():
    """si#1013: the derived note's "one red leaf hides none of the others" no longer holds for a flagged
    aggregate's members, so the file names them; a job without one says nothing new."""
    _, text = _rendered(_CHAIN % ", stop_on_failure: true")
    assert ("si#1013: `build compile`, `build package` each wait for the success of the member before them in a "
            "`stop_on_failure: true` aggregate") in _comments(text)
    _, plain = _rendered(_CHAIN % "")
    assert "si#1013" not in plain

# --- si#1017: `token: github` reaches the leaf's own step outside release.yml too ------------------------

_TOKENED = """
        ci:
          test:
            tasks:
              one: { command: ship, level: system, type: functional, unattended: true }
              fetch: { command: ship, level: system, type: functional, unattended: true, token: github }
              late: { command: ship, level: system, type: functional, unattended: true, token: github, ci: { cadence: nightly } }
              cell: { command: ship, level: system, type: functional, unattended: true, token: github, ci: { python: ["3.12", "3.13"] } }
              plain: { command: ship, level: system, type: functional, unattended: true }
              gated: { command: ship, level: system, type: functional, unattended: true, token: github }
              lab: { depends_on: [plain, gated], help: "Lab.", ci: { gate: { label: lab } } }
        """

#: What release.yml hands a `token: github` leaf (si#490 decision 4), now in every derived file.
_TOKEN_ENV = {"GITHUB_TOKEN": "${{ secrets.GITHUB_TOKEN }}"}


def _step_env(doc: dict, job: str, words: str) -> object:
    (step,) = [step for step in doc["jobs"][job]["steps"] if step.get("run") == f"exec ./demo.sh {words}"]
    return step.get("env")


def test_a_token_github_leaf_gets_the_runs_token_in_its_own_step_in_every_derived_file(tmp_path, monkeypatch):
    # act
    files = _generated(tmp_path, monkeypatch, _TOKENED)

    # assert: ci.yml - the leaf's step and its python cell, and no other step
    push, _ = files[_CI_PATH]
    assert _step_env(push, "ci", "test fetch") == _TOKEN_ENV
    assert _step_env(push, "test-cell-python", "test cell") == _TOKEN_ENV
    assert _step_env(push, "ci", "test one") is None
    # assert: the cadence file
    nightly, _ = files[_NIGHTLY_PATH]
    assert _step_env(nightly, "ci", "test late") == _TOKEN_ENV
    # assert: the gate's file, the member that declares it and not its sibling
    gate, _ = files[".github/workflows/ci-test-lab.yml"]
    assert _step_env(gate, "test-lab", "test gated") == _TOKEN_ENV
    assert _step_env(gate, "test-lab", "test plain") is None


def test_env_pass_follows_the_token_into_every_derived_file(tmp_path, monkeypatch):
    """si#1017 decision F4: `env: pass:` reaches the leaf's own step in ci.yml, a gate's file and a cadence file,
    beside the token, as it does in release.yml - so both secret paths reach the same jobs."""
    # arrange
    passing = _TOKENED.replace("token: github", "token: github, env: { pass: [LAB_KEY] }")
    both = {**_TOKEN_ENV, "LAB_KEY": "${{ secrets.LAB_KEY }}"}

    # act
    files = _generated(tmp_path, monkeypatch, passing)

    # assert
    push, _ = files[_CI_PATH]
    assert _step_env(push, "ci", "test fetch") == both
    assert _step_env(push, "test-cell-python", "test cell") == both
    assert _step_env(push, "ci", "test one") is None
    nightly, _ = files[_NIGHTLY_PATH]
    assert _step_env(nightly, "ci", "test late") == both
    gate, _ = files[".github/workflows/ci-test-lab.yml"]
    assert _step_env(gate, "test-lab", "test gated") == both
    assert _step_env(gate, "test-lab", "test plain") is None


def test_a_github_name_in_env_pass_is_refused_in_a_derived_ci_file(tmp_path, monkeypatch):
    # arrange: GitHub refuses a secret named GITHUB_*, in ci.yml as in release.yml
    _product(tmp_path, monkeypatch, _TOKENED.replace(
        "one: { command: ship, level: system, type: functional, unattended: true }", "one: { command: ship, level: system, type: functional, unattended: true, env: { pass: [GITHUB_PAT] } }"))

    # act / assert
    with pytest.raises(ValueError, match=r"'test one' passes GITHUB_PAT in `env: pass:`.*GitHub refuses a secret"):
        workflows_task.generate()


# --- route cells and a leaf's literal env: `ci: { routes: }`, `ci: { env: }` (si#1018) --------------------------

_ROUTES = """
        ci:
          test:
            tasks:
              one: { command: ship, level: system, type: functional, unattended: true }
              suite: { command: ship, level: system, type: functional, unattended: true, ci: { routes: [venv, container] } }
        """


def test_route_cells_replace_the_main_run_on_the_product_machine(tmp_path, monkeypatch):
    """firn's `container-route` job, measured 2026-12-08: the leaf runs once per route, each cell on the product's own
    machine with its DELIVERY_ROUTE, and not once more in the main job, where the launcher's `auto` would pick venv.
    Since si#1003 a cell prepares only through `ci: prepare:`, so the product names `support install` there."""
    files = _generated(tmp_path, monkeypatch, _ROUTES.replace("        ci:\n", "        ci:\n          prepare: [support install]\n", 1)
                       + _top(_SELF_HOSTED))

    push, text = files[_CI_PATH]
    assert list(push["jobs"]) == ["ci", "test-suite-routes"]
    assert "test suite" not in _job_runs(push, "ci")
    cell = push["jobs"]["test-suite-routes"]
    assert cell["runs-on"] == "ghr-8"
    assert cell["strategy"] == {"fail-fast": False, "matrix": {"route": ["venv", "container"]}}
    assert cell["env"] == {"DELIVERY_ROUTE": "${{ matrix.route }}", "DELIVERY_DOCKER_BOOTSTRAP": "1"}
    # prepared as the main job is: the product's machine keeps its disk, so the preflight and cleanup are there
    assert _job_runs(push, "test-suite-routes") == [
        'echo "DOCKER_CONFIG=$RUNNER_TEMP/docker-config-anonymous" >> "$GITHUB_ENV"',
        "support runner docker-preflight", "support runner disk-preflight", "support install", "test suite",
        "support runner disk-cleanup"]
    assert "once on each launcher route its `ci: routes:` names" in _comments(text)


def test_the_container_cell_alone_points_docker_config_at_an_empty_directory(tmp_path, monkeypatch):
    """firn#1039: a stale login the runner holds makes ghcr.io deny the public kernel image. The container cell pulls
    it with no login; the venv cell keeps the runner's, which its toolchain containers may need."""
    files = _generated(tmp_path, monkeypatch, _ROUTES)

    push, _ = files[_CI_PATH]
    steps = _cell_steps(push, "test-suite-routes")
    (anonymous,) = [step for step in steps if "DOCKER_CONFIG" in step.get("run", "")]
    assert anonymous["if"] == "matrix.route == 'container'"
    assert "$RUNNER_TEMP" in anonymous["run"] and "$GITHUB_ENV" in anonymous["run"]
    launched = [step for step in steps if "./demo.sh" in step.get("run", "")]
    assert launched and all(steps.index(anonymous) < steps.index(step) for step in launched)


def test_a_venv_only_route_cell_pulls_with_the_runners_login(tmp_path, monkeypatch):
    files = _generated(tmp_path, monkeypatch, _ROUTES.replace("[venv, container]", "[venv]"))

    push, _ = files[_CI_PATH]
    assert not [step for step in _cell_steps(push, "test-suite-routes") if "DOCKER_CONFIG" in str(step)]
    assert push["jobs"]["test-suite-routes"]["strategy"]["matrix"] == {"route": ["venv"]}


def test_the_model_carries_the_route_matrix():
    loaded = _load(_ROUTES)
    jobs = {job.key: job for job in cipipeline.derive(loaded, {}).model.job}
    assert jobs["test-suite-routes"].matrix == workflowschema.Matrix(route=("venv", "container"))
    assert [step.kernel_step for step in jobs["test-suite-routes"].step if step.kernel_step] == [
        cipipeline.ANONYMOUS_PULL]


def test_a_route_cell_producing_for_another_leaf_is_refused():
    """Once per cell, so once per route: one run hands an artifact over once (si#860's rule, now naming `routes`)."""
    loaded = _load("""
        ci:
          test:
            tasks:
              make: { command: "toolchain:run", level: system, type: functional, unattended: true, produces: { out: doc }, ci: { routes: [venv, container] } }
              use: { command: "toolchain:run", level: system, type: functional, unattended: true, consumes: { source: doc } }
        """)
    with pytest.raises(ValueError, match=r"declares `ci: routes:`, so it runs once per cell"):
        cipipeline.derive(loaded, {})


_ENV = """
        ci:
          test:
            tasks:
              one: { command: ship, level: system, type: functional, unattended: true, ci: { env: { COCKPIT_TESTLAB_READY_MINUTES: "35" } } }
              two: { command: ship, level: system, type: functional, unattended: true }
        """


def test_a_leaf_env_is_its_own_steps_env(tmp_path, monkeypatch):
    files = _generated(tmp_path, monkeypatch, _ENV)

    push, _ = files[_CI_PATH]
    steps = {step["run"].removeprefix("exec ./demo.sh "): step for step in _cell_steps(push, "ci") if "run" in step}
    assert steps["test one"]["env"] == {"COCKPIT_TESTLAB_READY_MINUTES": "35"}
    assert "env" not in steps["test two"]
    assert "COCKPIT_TESTLAB_READY_MINUTES" not in str(push["jobs"]["ci"].get("env", {}))


def test_a_nightly_leafs_env_reaches_the_nightly_file(tmp_path, monkeypatch):
    """agile-cockpit's `systemtests-nightly.yml`, measured 2026-12-08: `test system` with
    `COCKPIT_TESTLAB_READY_MINUTES: "35"`."""
    body = _ENV.replace("ci: { env:", "ci: { cadence: nightly, env:")

    files = _generated(tmp_path, monkeypatch, body)

    nightly, _ = files[_NIGHTLY_PATH]
    (one,) = [step for step in _cell_steps(nightly, "ci") if step.get("run", "").endswith("test one")]
    assert one["env"] == {"COCKPIT_TESTLAB_READY_MINUTES": "35"}


def test_a_leaf_env_reaches_its_cells_too(tmp_path, monkeypatch):
    body = _ROUTES.replace("ci: { routes: [venv, container] }", 'ci: { routes: [venv, container], env: { K: "v" } }')

    files = _generated(tmp_path, monkeypatch, body)

    push, _ = files[_CI_PATH]
    (suite,) = [step for step in _cell_steps(push, "test-suite-routes") if step.get("run", "").endswith("test suite")]
    assert suite["env"] == {"K": "v"}


def test_a_leaf_env_reaches_its_own_env_param():
    """The leaf's env is its step's, and `_parameters` asks per step: a `{ env: }` param may read it."""
    doc, _ = _rendered_with_pick("""
        ci:
          test:
            tasks:
              pick: { command: pick, level: system, type: functional, unattended: true, ci: { env: { WHICH: "a" }, params: { target: { env: WHICH } } } }
        """)
    assert _runs(doc) == ['test pick -- "$WHICH"']


def _ci_leaf(ci: str):
    return _load(f"""
        ci:
          test:
            tasks:
              one: {{ command: ship, level: system, type: functional, unattended: true, ci: {ci} }}
        """)


@pytest.mark.parametrize("ci, match", [
    ("{ routes: [] }", r"`ci: routes:` is a non-empty list of distinct launcher routes"),
    ("{ routes: venv }", r"`ci: routes:` is a non-empty list of distinct launcher routes"),
    ("{ routes: [venv, venv] }", r"`ci: routes:` is a non-empty list of distinct launcher routes"),
    ("{ routes: [auto] }", r"auto, which is no route a cell can name"),
    ("{ routes: [venv], platforms: [linux-x64] }", r"`ci: routes:` and `ci: platforms:` on one command.*on a leaf of their own"),
    ('{ routes: [venv], python: ["3.13"] }', r"`ci: routes:` and `ci: python:` on one command.*on a leaf of their own"),
    ("{ routes: [venv, container], env: { DELIVERY_ROUTE: venv } }",
     r"sets DELIVERY_ROUTE in `ci: env:`, .*every cell would run on `venv`"),
    ("{ env: [K] }", r"declares `ci: env: \[\"K\"\]`. `env:` is a mapping"),
    ('{ env: { "1K": v } }', r"`ci: env:` name \"1K\", which is no environment variable name"),
    ("{ env: { K: 3.10 } }", r"`ci: env: K: 3.1`, which YAML read as a number"),
    ("{ env: { K: [a] } }", r"An env value is a scalar"),
    ('{ env: { K: "${{ secrets.K }}" } }', r"`ci: env: K` with a `\$\{\{` expression"),
    ("{ envs: { K: v } }", r"`ci:` key envs\..* routes, env, after_take_over, registry -"),
])
def test_a_routes_or_env_value_with_no_reading_is_refused(ci, match):
    with pytest.raises(ValueError, match=match):
        _ci_leaf(ci)


def test_a_leaf_env_reads_scalars_as_github_does():
    loaded = _ci_leaf('{ env: { A: "35", B: 3, C: true } }')
    assert loaded.tasks["test"]["one"].ci.env == {"A": "35", "B": "3", "C": "true"}


def test_a_gate_member_with_routes_is_refused():
    loaded = _load("""
        ci:
          test:
            tasks:
              lab: { command: ship, level: system, type: functional, unattended: true, ci: { routes: [container] } }
              gated: { depends_on: [lab], help: "Gated.", ci: { gate: { label: lab } } }
        """)
    with pytest.raises(ValueError, match=r"declares `ci: routes:` - the gate's file decides when and where it runs"):
        cipipeline.gates(loaded)


@pytest.mark.parametrize("key", ['routes: [venv]', 'env: { K: "v" }'])
def test_routes_or_env_on_a_push_leaf_of_a_handwritten_ci_is_refused(tmp_path, monkeypatch, key):
    body = f"""
        ci:
          build:
            tasks:
              one: {{ command: ship, level: system, type: functional, unattended: true, ci: {{ {key} }} }}
        """ + _DECLARED_CI
    _product(tmp_path, monkeypatch, body)
    with pytest.raises(ValueError, match=r"`ci: (routes|env):` and has no `cadence:`.*the key would do nothing"):
        workflows_task.generate()


# --- batch-m2-1: si#993's matrix job beside si#1017's token and si#1018's env ---------------------------------


def test_an_aggregates_matrix_job_hands_a_member_its_token_and_literal_env():
    """A member of an aggregate's matrix job (si#993) is built by `_leaf_step` like every other leaf step, so its
    `token: github` (si#1017) and its `ci: env:` literals (si#1018) reach its own step there too."""
    body = (_CHAIN % ', ci: { platforms: [linux-x64] }').replace(
        "compile: { command: ship, unattended: true }",
        'compile: { command: ship, unattended: true, token: github, ci: { env: { K: "v" } } }')
    doc, _ = _rendered(body)
    steps = doc["jobs"]["build-chain-platforms"]["steps"]
    (compile_,) = [step for step in steps if str(step.get("run", "")).endswith("build compile")]
    assert compile_["env"] == {**_TOKEN_ENV, "K": "v"}
    (fetch,) = [step for step in steps if str(step.get("run", "")).endswith("build fetch")]
    assert "env" not in fetch


# --- si#1018 F1 and F4 on an aggregate: `routes:` joins si#993's matrix axes, `env:` its matrix job -------------

_ROUTE_CHAIN = """
        ci:
          prepare: [support install]
          build:
            tasks:
              fetch: { command: ship, level: system, type: functional, unattended: true }
              compile: { command: ship, unattended: true }
              package: { command: ship, unattended: true }
              chain: { depends_on: [fetch, compile, package], help: "The chain."%s }
          test:
            tasks:
              unit: { command: ship, level: unit, type: functional, unattended: true }
        """


def test_routes_on_an_aggregate_load_into_its_matrix():
    loaded = _load(_CHAIN % ', ci: { routes: [venv, container], env: { K: "v" } }')
    assert loaded.tasks["build"]["chain"].ci == CiMatrix(routes=("venv", "container"), env={"K": "v"})


def test_an_aggregates_route_cells_run_its_members_on_the_product_machine(tmp_path, monkeypatch):
    """firn's `container-route` job (measured 2026-12-08): its five leaves run as the steps of one job per launcher
    route, on the product's own machine with the cell's DELIVERY_ROUTE, prepared as the main job is, the container
    cell pulling the kernel image anonymously first. The members leave the main run, as for every axis (si#993)."""
    files = _generated(tmp_path, monkeypatch, _ROUTE_CHAIN % ", ci: { routes: [venv, container] }"
                       + _top(_SELF_HOSTED))

    push, text = files[_CI_PATH]
    assert list(push["jobs"]) == ["ci", "build-chain-routes"]
    assert _job_runs(push, "ci") == ["support runner docker-preflight", "support runner disk-preflight", "support install",
                                     "test unit", "support runner disk-cleanup"]
    cell = push["jobs"]["build-chain-routes"]
    assert cell["runs-on"] == "ghr-8"
    assert cell["strategy"] == {"fail-fast": False, "matrix": {"route": ["venv", "container"]}}
    assert cell["env"] == {"DELIVERY_ROUTE": "${{ matrix.route }}", "DELIVERY_DOCKER_BOOTSTRAP": "1"}
    assert _job_runs(push, "build-chain-routes") == [
        'echo "DOCKER_CONFIG=$RUNNER_TEMP/docker-config-anonymous" >> "$GITHUB_ENV"',
        "support runner docker-preflight", "support runner disk-preflight", "support install",
        "build fetch", "build compile", "build package", "support runner disk-cleanup"]
    (pull,) = [step for step in _cell_steps(push, "build-chain-routes") if "DOCKER_CONFIG" in step.get("run", "")]
    assert pull["if"] == cipipeline.ANONYMOUS_PULL_IF
    assert "once on each launcher route its `ci: routes:` names" in _comments(text)


def test_a_red_anonymous_pull_stops_every_member_of_a_route_chain(tmp_path, monkeypatch):
    """The pull is a preparation step of the chain (`_chain_note`): every member after the first waits for it not to
    have failed. Not for its success: the venv cell skips it, and a skipped pull must not stop that cell."""
    files = _generated(tmp_path, monkeypatch, _ROUTE_CHAIN % ", ci: { routes: [venv, container] }")

    push, text = files[_CI_PATH]
    steps = _cell_steps(push, "build-chain-routes")
    (pull,) = [step for step in steps if "DOCKER_CONFIG" in step.get("run", "")]
    assert pull["id"] == "prepare_pull"
    members = [step for step in steps if "./demo.sh build" in step.get("run", "")]
    assert "if" not in members[0]
    assert all("steps.prepare_pull.outcome != 'failure'" in step["if"] for step in members[1:])
    assert "the container cell's anonymous pull or a preparation step went red" in _comments(text)


def test_an_aggregates_venv_only_route_cell_keeps_the_runners_login(tmp_path, monkeypatch):
    files = _generated(tmp_path, monkeypatch, _ROUTE_CHAIN % ", ci: { routes: [venv] }")

    push, _ = files[_CI_PATH]
    assert push["jobs"]["build-chain-routes"]["strategy"]["matrix"] == {"route": ["venv"]}
    assert not [step for step in _cell_steps(push, "build-chain-routes") if "DOCKER_CONFIG" in str(step)]


@pytest.mark.parametrize("axis, job, env", [
    ("routes: [venv, container]", "build-chain-routes", {"K": "v", "DELIVERY_ROUTE": "${{ matrix.route }}"}),
    ("platforms: [linux-x64]", "build-chain-platforms", {"K": "v"}),
    ('python: ["3.13"]', "build-chain-python", {"K": "v"}),
])
def test_an_aggregates_env_is_its_matrix_jobs_env(tmp_path, monkeypatch, axis, job, env):
    """F4 (Marco, 2026-12-08): one env form, `ci: env:` of literals, on an aggregate as on a leaf. An aggregate's is
    the env of the one job it runs in, its matrix job, for every axis; a member's own steps carry none of it."""
    files = _generated(tmp_path, monkeypatch, _ROUTE_CHAIN % f', ci: {{ {axis}, env: {{ K: "v" }} }}')

    push, _ = files[_CI_PATH]
    assert push["jobs"][job]["env"] == env
    assert all("env" not in step for step in _cell_steps(push, job) if "./demo.sh build" in step.get("run", ""))
    assert "K" not in str(push["jobs"]["ci"].get("env", {}))


def test_an_aggregates_nightly_env_reaches_the_nightly_file(tmp_path, monkeypatch):
    """agile-cockpit's `systemtests-nightly.yml` as an aggregate (measured 2026-12-09): `test system` and its report
    on Python 3.14, at 02:17, with `COCKPIT_TESTLAB_READY_MINUTES: "35"` on the job."""
    body = _ROUTE_CHAIN % (', ci: { python: ["3.14"], cadence: nightly, timeout_minutes: 75, '
                           'env: { COCKPIT_TESTLAB_READY_MINUTES: "35" } }')

    files = _generated(tmp_path, monkeypatch, body)

    nightly, _ = files[_NIGHTLY_PATH]
    assert nightly["jobs"]["build-chain-python"]["env"] == {"COCKPIT_TESTLAB_READY_MINUTES": "35"}


@pytest.mark.parametrize("ci, match", [
    ('{ routes: [venv], env: { K: "${{ secrets.K }}" } }', r"`ci: env: K` with a `\$\{\{` expression"),
    ('{ platforms: [linux-x64], env: { K: "${{ github.sha }}" } }', r"`ci: env: K` with a `\$\{\{` expression"),
    ("{ routes: [venv, container], env: { DELIVERY_ROUTE: venv } }",
     r"sets DELIVERY_ROUTE in `ci: env:`, .*every cell would run on `venv`"),
    ("{ routes: [venv], platforms: [linux-x64] }",
     r"`ci: routes:` and `ci: platforms:` on one command.*on an aggregate of their own over the same members"),
    ('{ platforms: [linux-x64], python: ["3.13"] }',
     r"`ci: platforms:` and `ci: python:` on one command.*on an aggregate of their own over the same members"),
    ("{ routes: [auto] }", r"auto, which is no route a cell can name"),
    ("{ routes: [venv], gate: { label: lab } }", r"declares `ci: gate:` and `ci: routes:`"),
])
def test_an_aggregates_routes_or_env_with_no_reading_is_refused(ci, match):
    with pytest.raises(ValueError, match=match):
        _load(_CHAIN % f", ci: {ci}")


def test_a_member_of_a_route_aggregate_setting_the_route_is_refused():
    """A member's own `ci: env:` is its step's, and a step's env wins over its job's: DELIVERY_ROUTE there would run
    that member on one route in every cell of its aggregate."""
    loaded = _load((_CHAIN % ", ci: { routes: [venv, container] }").replace(
        "compile: { command: ship, unattended: true }",
        "compile: { command: ship, unattended: true, ci: { env: { DELIVERY_ROUTE: venv } } }"))
    with pytest.raises(ValueError, match=r"'build compile' is a member of `build chain`, which declares "
                                         r"`ci: routes:`, and sets DELIVERY_ROUTE in `ci: env:`"):
        cipipeline.chains(loaded)


def test_a_member_of_a_python_aggregate_that_takes_its_python_from_an_image_is_refused():
    """si#848: every cell would test with the image's one Python, whatever its name says."""
    body = """
        ci:
          test:
            tasks:
              types: { command: "test:typecheck-python", level: unit, type: functional, with: { requirements: r.txt%s } }
              all: { depends_on: [types], help: "All.", ci: { python: ["3.13", "3.14"] } }
        """
    with pytest.raises(ValueError, match=r"'test types' is a member of `test all`.*the one Python of the command's image"):
        cipipeline.chains(_load(body % ""))
    assert cipipeline.chains(_load(body % ", image: host"))


def test_a_member_of_a_route_aggregate_with_routes_of_its_own_is_refused():
    loaded = _load((_CHAIN % ", ci: { routes: [container] }").replace(
        "compile: { command: ship, unattended: true }", "compile: { command: ship, unattended: true, ci: { routes: [venv] } }"))
    with pytest.raises(ValueError, match=r"'build compile' is a member of `build chain`.*declares `ci: routes:` - "
                                         r"the aggregate's matrix job decides"):
        cipipeline.chains(loaded)


def test_a_route_aggregate_in_a_gate_is_refused():
    loaded = _load("""
        ci:
          build:
            tasks:
              fetch: { command: ship, level: system, type: functional, unattended: true }
              chain: { depends_on: [fetch], help: "The chain.", ci: { routes: [container] } }
          test:
            tasks:
              lab: { depends_on: [build chain], help: "Lab.", ci: { gate: { label: lab } } }
        """)
    with pytest.raises(ValueError, match=r"'build chain' is a member of the gate of `test lab`, and declares "
                                         r"`ci: routes:`"):
        cipipeline.gates(loaded)

# --- the registry login (si#1130) --------------------------------------------------------------------------

#: A product whose `test model` pins an image on ghcr.io, with a python cell and a route cell beside the main run.
_GHCR_PINNED = """
        ci:
          test:
            tasks:
              one: { command: ship, level: system, type: functional, unattended: true }
              model: { command: "test:model", unattended: true, with: { image: "%s" } }
              suite: { command: ship, level: system, type: functional, unattended: true, ci: { python: ["3.13"], registry: true } }
              routed: { command: ship, level: system, type: functional, unattended: true, ci: { routes: [venv, container], registry: true } }
        """


def _login_steps(doc: dict, job: str) -> list[dict]:
    return [step for step in doc["jobs"][job]["steps"] if step.get("name") == cipipeline.REGISTRY_LOGIN_NAME]


def test_a_pinned_ghcr_image_logs_every_derived_job_in_before_its_first_pull(tmp_path, monkeypatch):
    """si#1130: firn's images went private and simplon's suite was red with a bare `unauthorized` in the python cell,
    a job whose leaf names no image. Since si#1486 such a leaf says `ci: registry: true`, and its job logs in first after the checkout."""
    files = _generated(tmp_path, monkeypatch, _GHCR_PINNED % "ghcr.io/o/firn:v1")

    push, text = files[_CI_PATH]
    assert push["permissions"] == {"contents": "read", "packages": "read"}
    assert "packages: read - the registry login step" in _comments(text)
    for job in ("ci", "test-suite-python", "test-routed-routes"):
        steps = _cell_steps(push, job)
        (login,) = _login_steps(push, job)
        launched = [step for step in steps if "./demo.sh" in step.get("run", "")]
        assert launched and all(steps.index(login) < steps.index(step) for step in launched), job
        assert login["id"] == "prepare_registry"
        assert login["env"] == {"GITHUB_TOKEN": "${{ secrets.GITHUB_TOKEN }}", "IMAGES": "ghcr.io/o/firn:v1"}
        assert login["timeout-minutes"] == 5
    # a leaf after the first waits for the login: one cause, one red step
    gated = [step for step in _cell_steps(push, "ci") if "./demo.sh test model" in step.get("run", "")]
    assert gated and "steps.prepare_registry.outcome == 'success'" in gated[0]["if"]


def test_a_route_cells_anonymous_pull_comes_after_the_login(tmp_path, monkeypatch):
    """si#1018 still holds on the container cell: its host docker pulls only the public kernel image, so its
    DOCKER_CONFIG ends up the empty one, which the anonymous pull sets after the login."""
    files = _generated(tmp_path, monkeypatch, _GHCR_PINNED % "ghcr.io/o/firn:v1")

    push, _ = files[_CI_PATH]
    steps = _cell_steps(push, "test-routed-routes")
    (login,) = _login_steps(push, "test-routed-routes")
    (anonymous,) = [step for step in steps if step.get("name") == cipipeline.ANONYMOUS_PULL_NAME]
    assert steps.index(login) < steps.index(anonymous)


@pytest.mark.parametrize("image", ["docker.io/library/alpine:3.20", "ghcr.io.evil.example/o/firn:v1"])
def test_no_ghcr_pin_no_login_and_no_packages_scope(tmp_path, monkeypatch, image):
    """A product that pins nothing on ghcr.io gets neither the step nor the scope; a host that merely starts with
    `ghcr.io` is somebody else's and is never handed the run's token."""
    files = _generated(tmp_path, monkeypatch, _GHCR_PINNED.replace("registry: true", "") % image)

    push, text = files[_CI_PATH]
    assert push["permissions"] == {"contents": "read"}
    assert cipipeline.REGISTRY_LOGIN_NAME not in text and "packages" not in text


#: si#1153: biz-cockpit's gates run in an image the same job builds first (`artifacts: ci`, never published), and
#: pin it beside an image some release publishes. `alone` pins only the built one, in a python cell that does not
#: build it.
_GATE_IMAGE = """
        ci:
          build:
            tasks:
              gate-image: { command: "build:image", produces: { image: img }, with: { tag: "0.1.0" }, unattended: true }
          test:
            tasks:
              lint: { command: "test:model", unattended: true, with: { image: "ghcr.io/o/img:0.1.0" } }
              model: { command: "test:model", unattended: true, with: { image: "ghcr.io/o/firn:v1" } }
              alone: { command: "test:model", unattended: true, with: { image: "ghcr.io/o/img:0.1.0" },
                       ci: { python: ["3.13"] } }
        """


def test_an_image_the_job_builds_itself_is_not_probed(tmp_path, monkeypatch):
    """si#1153: the probe asked ghcr.io for biz-cockpit's gate image, which the job builds in `build build-ci-image`
    and nobody ever published: 404, and every step skipped. A job asks only for what it pulls; a job that pulls the
    image without building it still asks, so a really missing one stays red there."""
    files = _generated(tmp_path, monkeypatch, _GATE_IMAGE)

    push, _ = files[_CI_PATH]
    (login,) = _login_steps(push, "ci")
    assert login["env"]["IMAGES"] == "ghcr.io/o/firn:v1"
    (cell,) = _login_steps(push, "test-alone-python")
    assert cell["env"]["IMAGES"] == "ghcr.io/o/img:0.1.0"  # and for no image another job runs (si#1447)


def test_an_image_a_ci_prepare_aggregate_builds_is_not_probed(tmp_path, monkeypatch):
    """si#1153: firn builds its toolchain image in `ci: prepare: [build toolchain]`, an aggregate whose member
    `build:image` is skipped as a leaf, before every derived job's leaves - built in the job all the same."""
    files = _generated(tmp_path, monkeypatch, """
        ci:
          prepare: [build toolchain]
          build:
            tasks:
              toolchain: { depends_on: [toolchain-image], help: "Toolchain." }
              toolchain-image: { command: "build:image", produces: { image: img }, with: { tag: "25" },
                                 ci: { skip: "a preparation" } }
          test:
            tasks:
              lint: { command: "test:model", unattended: true, with: { image: "ghcr.io/o/img:25" } }
              model: { command: "test:model", unattended: true, with: { image: "ghcr.io/o/firn:v1" } }
        """)

    push, _ = files[_CI_PATH]
    (login,) = _login_steps(push, "ci")
    assert login["env"]["IMAGES"] == "ghcr.io/o/firn:v1"


def test_a_job_that_pulls_only_what_it_builds_gets_no_login(tmp_path, monkeypatch):
    """si#1153: with nothing left to ask for, the job logs in nowhere, and the workflow's token reads no packages."""
    files = _generated(tmp_path, monkeypatch, """
        ci:
          build:
            tasks:
              gate-image: { command: "build:image", produces: { image: img }, with: { tag: "0.1.0" }, unattended: true }
          test:
            tasks:
              lint: { command: "test:model", unattended: true, with: { image: "GHCR.IO/o/img:0.1.0" } }
        """)

    push, text = files[_CI_PATH]
    assert push["permissions"] == {"contents": "read"}
    assert cipipeline.REGISTRY_LOGIN_NAME not in text


@pytest.mark.parametrize("tag, pinned", [("0.1.0", "ghcr.io/o/img:0.2.0"), ("", "ghcr.io/o/img:0.1.0")])
def test_a_built_image_of_another_tag_or_of_no_constant_tag_is_still_probed(tmp_path, monkeypatch, tag, pinned):
    """si#1153: a pin is left out only when the manifest says the job builds exactly that reference. Another tag
    of the same repository is one an earlier release published, and a tag the build derives at run time (VERSION)
    cannot be told from the manifest, so both are asked for as before."""
    with_tag = f', with: {{ tag: "{tag}" }}' if tag else ""
    files = _generated(tmp_path, monkeypatch, f"""
        ci:
          build:
            tasks:
              gate-image: {{ command: "build:image", produces: {{ image: img }}{with_tag}, unattended: true }}
          test:
            tasks:
              lint: {{ command: "test:model", unattended: true, with: {{ image: "{pinned}" }} }}
        """)

    push, _ = files[_CI_PATH]
    (login,) = _login_steps(push, "ci")
    assert login["env"]["IMAGES"] == pinned


#: si#1257: firn's shape. Its toolchain image is built by `ci: prepare: [build toolchain]` (`prepare`), every Linux
#: leaf runs in it, and two hand-run aggregates build the native binary on a macOS and a Windows host, where no
#: member names an image.
_FIRN_SHAPED = """
        ci:
          {prepare}
          build:
            tasks:
              toolchain: {{ depends_on: [toolchain-image], help: "Toolchain." }}
              toolchain-image: {{ command: "build:image", produces: {{ image: img }}, with: {{ tag: "25" }},
                                 ci: {{ skip: "a preparation" }} }}
          test:
            tasks:
              all: {{ command: "test:model", unattended: true, with: {{ image: "ghcr.io/o/img:25" }} }}
              host-a: {{ command: ship, level: system, type: functional, unattended: true }}
              host-b: {{ command: ship, level: system, type: functional, unattended: true }}
              native-macos: {{ depends_on: [host-a, host-b], stop_on_failure: true, help: "Native.",
                              ci: {{ cadence: manual, runner: github-macos-arm64 }} }}
              native-windows: {{ depends_on: [host-a, host-b], stop_on_failure: true, help: "Native.",
                                ci: {{ cadence: manual, runner: github-windows-x64 }} }}
        """


@pytest.mark.parametrize("prepare", ["prepare: [build toolchain]", ""], ids=["firn", "unprepared"])
def test_a_platform_runner_kind_asks_only_for_the_images_its_leaves_name(tmp_path, monkeypatch, prepare):
    """si#1257: since si#1247 a job on a platform cell runs no `ci: prepare:` command, so nothing there builds firn's
    toolchain image and `job_pins` no longer took it off: ci-test-native-macos.yml logged in for it, ghcr.io answered
    404 (firn never publishes it), and every member waited on that failed step. A platform cell asks only for the
    images its leaves name (`job_pins(named=True)`, as release.yml's jobs do, si#1135), and these name none. ci.yml
    is unchanged: no login where the preparation builds the pin (si#1153), the login where nothing does (si#1130)."""
    files = _generated(tmp_path, monkeypatch, _FIRN_SHAPED.format(prepare=prepare))

    for name in ("ci-test-native-macos.yml", "ci-test-native-windows.yml"):
        doc, text = files[f".github/workflows/{name}"]
        assert cipipeline.REGISTRY_LOGIN_NAME not in text and "prepare_registry" not in text, name
        assert doc["permissions"] == {"contents": "read"}, name
        (job,) = doc["jobs"].values()
        assert all("prepare_registry" not in str(step.get("if", "")) for step in job["steps"]), name
    push, _ = files[_CI_PATH]
    if prepare:
        assert _login_steps(push, "ci") == []
    else:
        (login,) = _login_steps(push, "ci")
        assert login["env"]["IMAGES"] == "ghcr.io/o/img:25"


def test_a_platforms_cell_asks_only_for_the_images_its_leaf_names(tmp_path, monkeypatch):
    """si#1257: a `ci: platforms:` cell, a Linux one included, is a platform cell too (si#1247): it logs in for the
    pin its leaf names in `with: image:` and for none it does not, and so does the main job (si#1486)."""
    files = _generated(tmp_path, monkeypatch, """
        ci:
          test:
            tasks:
              one: { command: ship, level: system, type: functional, unattended: true }
              model: { command: "test:model", unattended: true, with: { image: "ghcr.io/o/firn:v1" } }
              named: { command: "test:model", unattended: true, with: { image: "ghcr.io/o/img:25" },
                       ci: { platforms: [linux-x64] } }
              bare: { command: ship, level: system, type: functional, unattended: true, ci: { platforms: [linux-x64, macos-arm64] } }
        """)

    push, _ = files[_CI_PATH]
    (login,) = _login_steps(push, "ci")
    assert login["env"]["IMAGES"] == "ghcr.io/o/firn:v1"
    (cell,) = _login_steps(push, "test-named-platforms")
    assert cell["env"]["IMAGES"] == "ghcr.io/o/img:25"
    assert _login_steps(push, "test-bare-platforms") == []


#: si#1447: a further command of the job `lint` is in stands in for `%s`.
_TWO_IMAGES = """
        ci:
          build:
            tasks: { %s }
          test:
            tasks:
              lint: { command: "toolchain:run", level: system, type: functional, unattended: true,
                      with: { image: "ghcr.io/o/tools:1", argv: ["true"] } }
              failures: { command: "test:failures" }
              model: { command: "test:model", unattended: true, with: { image: "ghcr.io/o/firn:v1" }, ci: { cadence: nightly } }
              alpine: { command: "toolchain:run", level: system, type: functional, unattended: true,
                        with: { image: "docker.io/library/alpine:3.20", argv: ["true"] }, ci: { python: ["3.14"] } }
        """


@pytest.mark.parametrize("beside, asked", [
    ('made: { command: "toolchain:run", unattended: true, with: { image: "docker.io/library/alpine:3.20", argv: ["true"] } }',
     "ghcr.io/o/tools:1"),
    ("own: { command: ship, unattended: true }", "ghcr.io/o/tools:1"),
    ("own: { command: ship, unattended: true, ci: { registry: true } }", "ghcr.io/o/firn:v1 ghcr.io/o/tools:1"),
], ids=["every image is in the manifest", "a body of the product's own", "one that says it pulls more"])
def test_a_job_asks_for_the_images_its_own_commands_run_and_for_all_where_one_says_it_pulls_more(
        tmp_path, monkeypatch, beside, asked):
    """si#1447: one image that could not be read made every job red, also those none of whose commands runs it."""
    # act
    files = _generated(tmp_path, monkeypatch, _TWO_IMAGES % beside)
    push, nightly = files[_CI_PATH][0], files[".github/workflows/ci-nightly.yml"][0]

    # assert
    (login,) = _login_steps(push, "ci")
    assert login["env"]["IMAGES"] == asked
    (other,) = _login_steps(nightly, "ci")
    assert other["env"]["IMAGES"] == "ghcr.io/o/firn:v1"
    assert _login_steps(push, "test-alpine-python") == []


@pytest.mark.parametrize("image", ["ghcr.io/o/firn:v1", "docker.io/library/alpine:3.20"])
def test_a_command_of_the_products_own_has_a_login_only_where_it_says_so(tmp_path, monkeypatch, image):
    """si#1486: its job held a login it had no use for, because another job's command names an image there."""
    # act
    files = _generated(tmp_path, monkeypatch, """
        ci:
          test:
            tasks:
              model: { command: "test:model", unattended: true, with: { image: "%s" }, ci: { cadence: nightly } }
              lab: { command: ship, level: system, type: functional, unattended: true, ci: { python: ["3.13"] } }
              pulls: { command: ship, level: system, type: functional, unattended: true, ci: { python: ["3.13"], registry: true } }
        """ % image)
    push = files[_CI_PATH][0]

    # assert: the one that says so has it also where no command of the manifest names an image there
    assert _login_steps(push, "test-lab-python") == []
    (login,) = _login_steps(push, "test-pulls-python")
    assert login["env"]["IMAGES"] == (image if image.startswith("ghcr.io/") else "")


@pytest.mark.parametrize("value", ["false", "'true'", "ghcr.io"])
def test_the_registry_key_is_true_or_left_out(value):
    with pytest.raises(ValueError, match=r"'test one' declares `ci: registry: .*The key is `true` or left out"):
        _load("""
        ci:
          test:
            tasks:
              one: { command: ship, level: system, type: functional, unattended: true, ci: { registry: %s } }
        """ % value)


def test_a_built_reference_is_the_with_tag_else_the_entrys_own_else_none():
    """si#1153: biz-cockpit's gate image names its tag on the entry (`tag: "0.1.0"`), not on the build command."""
    document = {"artifacts": {"ci": {"kind": "image", "registry": "ghcr.io/", "repository": "/o/ci", "tag": "0.1.0"},
                              "app": {"kind": "image", "registry": "ghcr.io", "repository": "o/app"}}}
    assert cipipeline._image_reference(document, "ci") == "ghcr.io/o/ci:0.1.0"
    assert cipipeline._image_reference(document, "ci", "0.2.0") == "ghcr.io/o/ci:0.2.0"
    assert cipipeline._image_reference(document, "app") == ""
    assert cipipeline._image_reference(document, "gone", "0.1.0") == ""


def test_the_pins_are_each_image_once_and_sorted():
    loaded = _load("""
        ci:
          test:
            tasks:
              b: { command: "test:model", unattended: true, with: { image: "ghcr.io/o/firn:v2" } }
              a: { command: "test:model", unattended: true, with: { image: "GHCR.io/o/firn:v1" } }
              c: { command: "test:model", unattended: true, with: { image: "ghcr.io/o/firn:v2" } }
              d: { command: "test:model", unattended: true, with: { image: "quay.io/o/firn:v2" } }
        """)
    assert cipipeline.registry_pins(loaded) == ("GHCR.io/o/firn:v1", "ghcr.io/o/firn:v2")


# The step's script, run in bash with a curl on PATH that answers as ghcr.io would. A stub: it proves what the
# script does with an answer, not that ghcr.io gives it; CI on ghr-8 is the real run.
_FAKE_CURL = """#!/bin/sh
printf '%s\\n' "$*" >> "$CURL_ARGV"
cat >> "$CURL_STDIN"
case "$*" in
  *ghcr.io/token*) printf '{"token":"bearer-xyz"}' ;;
  *) printf '%s' "$CURL_CODE" ;;
esac
"""


def _run_login(tmp_path, code: str, *, curl: bool = True, images: str = "ghcr.io/o/firn:v1", python: bool = True,
               own: dict | str | None = None):
    import base64
    import os
    import subprocess
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for tool in ("bash", "base64", "tr", "mkdir", "sed", "cat", "ln", "mv", "chmod", *(("python3",) if python else ())):
        found = subprocess.run(["sh", "-c", f"command -v {tool}"], capture_output=True, text=True).stdout.strip()
        (bin_dir / tool).symlink_to(found)
    if curl:
        (bin_dir / "curl").write_text(_FAKE_CURL, encoding="utf-8")
        (bin_dir / "curl").chmod(0o755)
    home = tmp_path / "home"
    (home / ".docker" / "cli-plugins").mkdir(parents=True)
    if own is not None:
        import json
        (home / ".docker" / "config.json").write_text(own if isinstance(own, str) else json.dumps(own), encoding="utf-8")
        (home / ".docker" / "contexts" / "meta").mkdir(parents=True)
    (tmp_path / "temp").mkdir()
    env = {"PATH": str(bin_dir), "RUNNER_TEMP": str(tmp_path / "temp"), "GITHUB_ENV": str(tmp_path / "env"),
           "GITHUB_PATH": str(tmp_path / "path"), "HOME": str(home), "GITHUB_ACTOR": "someone", "GITHUB_TOKEN": "tok-secret", "IMAGES": images,
           "GITHUB_REPOSITORY": "o/product", "CURL_ARGV": str(tmp_path / "argv"),
           "CURL_STDIN": str(tmp_path / "stdin"), "CURL_CODE": code}
    done = subprocess.run([str(bin_dir / "bash"), "-c", cipipeline.REGISTRY_LOGIN_SCRIPT], env=env,
                          capture_output=True, text=True, timeout=30)
    config = tmp_path / "temp" / "docker-config-ghcr" / "config.json"
    return done, config, base64, os


def _helper(tmp_path):
    return tmp_path / "temp" / "docker-credential-ghcr" / "docker-credential-simplon-ghcr"


def test_the_login_script_writes_a_job_scoped_docker_config(tmp_path):
    done, config, base64, os = _run_login(tmp_path, "200")

    assert done.returncode == 0, done.stdout + done.stderr
    assert (tmp_path / "env").read_text() == (f"DOCKER_CONFIG={config.parent}\n"
                                              f"DELIVERY_REGISTRY_CONFIG={tmp_path / 'temp' / 'docker-config-container'}\n")
    assert (tmp_path / "path").read_text() == f"{_helper(tmp_path).parent}\n"
    import json
    written = json.loads(config.read_text())
    assert written["credHelpers"] == {"ghcr.io": "simplon-ghcr"} and "auths" not in written
    assert "tok-secret" not in config.read_text()
    assert written["cliPluginsExtraDirs"] == [str(tmp_path / "home" / ".docker" / "cli-plugins")]
    assert oct(os.stat(config).st_mode & 0o777) == "0o600"
    assert "ghcr.io/o/firn:v1: this run may read it" in done.stdout
    # the token reaches curl over stdin, never argv
    argv = (tmp_path / "argv").read_text()
    assert "tok-secret" not in argv and "bearer-xyz" not in argv
    assert "repository:o/firn:pull" in argv and "/v2/o/firn/manifests/v1" in argv
    assert "someone:tok-secret" in (tmp_path / "stdin").read_text()


def test_the_kernel_containers_config_holds_the_runs_ghcr_login_and_nothing_else(tmp_path):
    """si#1135 F4 (Marco, option A): the launcher's container route mounts this directory as the kernel container's
    ~/.docker, so it holds the run's token for ghcr.io alone - no copy of the runner's config, no credsStore, no
    helper - in a 0700 directory and a 0600 file, and the token reaches base64 over a pipe, never an argv."""
    import json
    done, _, base64, os = _run_login(tmp_path, "200", own={"auths": {"quay.io": {"auth": "cXVheTpw"}},
                                                           "credsStore": "desktop"})
    container = tmp_path / "temp" / "docker-config-container"

    assert done.returncode == 0, done.stdout + done.stderr
    assert sorted(path.name for path in container.iterdir()) == ["config.json"]
    written = json.loads((container / "config.json").read_text())
    assert written == {"auths": {"ghcr.io": {"auth": base64.b64encode(b"someone:tok-secret").decode()}}}
    assert oct(os.stat(container).st_mode & 0o777) == "0o700"
    assert oct(os.stat(container / "config.json").st_mode & 0o777) == "0o600"
    assert f"DELIVERY_REGISTRY_CONFIG={container}\n" in (tmp_path / "env").read_text()
    assert "tok-secret" not in (tmp_path / "argv").read_text()


def test_the_credential_helper_hands_docker_the_runs_token_and_nothing_else(tmp_path):
    """Review round 3: the token lives in a 0700 helper that `credHelpers["ghcr.io"]` names, so the runner's
    `credsStore` stays for every other registry. Its answers are the credential-helper protocol docker speaks."""
    import json
    import subprocess
    done, _, _, os = _run_login(tmp_path, "200")
    helper = _helper(tmp_path)

    assert done.returncode == 0, done.stdout + done.stderr
    assert oct(os.stat(helper).st_mode & 0o777) == "0o700"
    got = subprocess.run([str(helper), "get"], input="ghcr.io", capture_output=True, text=True, timeout=10)
    assert got.returncode == 0 and json.loads(got.stdout) == {"ServerURL": "ghcr.io", "Username": "someone",
                                                              "Secret": "tok-secret"}
    listed = subprocess.run([str(helper), "list"], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=10)
    assert json.loads(listed.stdout) == {"ghcr.io": "someone"}
    for verb in ("store", "erase"):
        refused = subprocess.run([str(helper), verb], input="{}", capture_output=True, text=True, timeout=10)
        assert refused.returncode == 1 and "cannot be changed" in refused.stderr


@pytest.mark.parametrize("server, handed", [
    ("ghcr.io", True), ("GHCR.IO", True), ("https://ghcr.io", True), ("https://GHCR.io/v2/o/firn", True),
    ("https://index.docker.io/v1/", False), ("ghcr.io.evil.example", False), ("https://quay.io/ghcr.io", False),
    ("", False)])
def test_the_credential_helper_answers_get_for_ghcr_io_alone(tmp_path, server, handed):
    """si#1135 (round-3 review, item 1): fed `https://index.docker.io/v1/`, the helper handed over the ghcr.io token.
    It answers for ghcr.io alone, case-blind, and otherwise as docker's own helpers do for a server they hold
    nothing for."""
    import json
    import subprocess
    done, _, _, _ = _run_login(tmp_path, "200")
    assert done.returncode == 0, done.stdout + done.stderr

    got = subprocess.run([str(_helper(tmp_path)), "get"], input=server, capture_output=True, text=True, timeout=10)
    if handed:
        assert got.returncode == 0 and json.loads(got.stdout)["Secret"] == "tok-secret"
    else:
        assert got.returncode == 1 and "tok-secret" not in got.stdout + got.stderr
        assert got.stdout.strip() == "credentials not found in native keychain"


# si#1135 option D: release.yml's and pages.yml's pull step, run in bash with a docker on PATH that records what
# it was asked and the config it was handed. A stub: it proves what the script leaves behind, not that ghcr.io
# serves the pull; a real release run is the measurement.
_FAKE_DOCKER = """#!/bin/sh
printf '%s\\n' "$*" >> "$DOCKER_ARGV"
cat "$DOCKER_CONFIG/config.json" >> "$DOCKER_SEEN"
printf '\\n' >> "$DOCKER_SEEN"
case "$*" in *"$DOCKER_REFUSE"*) [ -n "$DOCKER_REFUSE" ] && exit 1 ;; esac
exit 0
"""


def _run_pull(tmp_path, *, images: str = "ghcr.io/o/firn:v1 ghcr.io/o/builder@sha256:abc", refuse: str = "",
              docker: bool = True, own: dict | None = None, script: str = cipipeline.REGISTRY_PULL_SCRIPT):
    import json
    import subprocess
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for tool in ("bash", "base64", "tr", "mkdir", "mktemp", "chmod", "ln", "rm", "cat", "python3"):
        found = subprocess.run(["sh", "-c", f"command -v {tool}"], capture_output=True, text=True).stdout.strip()
        (bin_dir / tool).symlink_to(found)
    (bin_dir / "sh").symlink_to(subprocess.run(["sh", "-c", "command -v sh"], capture_output=True,
                                               text=True).stdout.strip())
    if docker:
        (bin_dir / "docker").write_text(_FAKE_DOCKER, encoding="utf-8")
        (bin_dir / "docker").chmod(0o755)
    home = tmp_path / "home"
    (home / ".docker" / "contexts").mkdir(parents=True)
    if own is not None:
        (home / ".docker" / "config.json").write_text(json.dumps(own), encoding="utf-8")
    (tmp_path / "temp").mkdir()
    env = {"PATH": str(bin_dir), "RUNNER_TEMP": str(tmp_path / "temp"), "GITHUB_ENV": str(tmp_path / "env"),
           "GITHUB_PATH": str(tmp_path / "path"), "HOME": str(home), "GITHUB_ACTOR": "someone",
           "GITHUB_TOKEN": "tok-secret", "IMAGES": images, "GITHUB_REPOSITORY": "o/product",
           "DOCKER_ARGV": str(tmp_path / "argv"), "DOCKER_SEEN": str(tmp_path / "seen"), "DOCKER_REFUSE": refuse}
    return subprocess.run([str(bin_dir / "bash"), "-c", script], env=env,
                          capture_output=True, text=True, timeout=30)


def test_the_pull_step_pulls_exactly_the_jobs_pins_and_leaves_no_login_behind(tmp_path):
    """si#1135 option D (Marco): a release job's token has write scopes and si#622 keeps it off the disk, so the
    step logs in for its own pulls only - the pins it was handed, each once - and when it ends no file holds the
    token and nothing is exported to a later step."""
    import base64
    import json
    done = _run_pull(tmp_path, own={"currentContext": "rootless", "auths": {"quay.io": {"auth": "cXVheTpw"}},
                                    "credsStore": "desktop"})

    assert done.returncode == 0, done.stdout + done.stderr
    assert (tmp_path / "argv").read_text().splitlines() == [
        "pull --quiet ghcr.io/o/firn:v1", "pull --quiet ghcr.io/o/builder@sha256:abc"]
    seen = [json.loads(line) for line in (tmp_path / "seen").read_text().splitlines()]
    assert seen[0] == {"currentContext": "rootless",
                       "auths": {"ghcr.io": {"auth": base64.b64encode(b"someone:tok-secret").decode()}}}
    assert list((tmp_path / "temp").iterdir()) == []
    assert not (tmp_path / "env").exists() and not (tmp_path / "path").exists()
    assert "tok-secret" not in (tmp_path / "argv").read_text() + done.stdout + done.stderr


def test_a_refused_pull_is_red_names_the_image_and_still_leaves_no_login(tmp_path):
    """See it red: the package does not grant the repository Read."""
    done = _run_pull(tmp_path, refuse="ghcr.io/o/firn:v1")

    assert done.returncode == 1
    assert "::error::this run could not pull ghcr.io/o/firn:v1 with its token" in done.stdout
    assert "Manage Actions access, and add o/product with role Read" in done.stdout
    assert "In a pull request from a fork the change itself may be fine" in done.stdout
    assert "pull --quiet ghcr.io/o/builder@sha256:abc" in (tmp_path / "argv").read_text()
    assert list((tmp_path / "temp").iterdir()) == []


@pytest.mark.parametrize("images", ["", "   "])
def test_a_pull_step_handed_no_image_is_red_and_names_itself(tmp_path, images):
    """si#1135 review: the kernel renders the step only for a job whose leaves name a pin, so an empty list is a
    defect of the generated file, and a green no-op would hide it."""
    done = _run_pull(tmp_path, images=images)

    assert done.returncode == 1
    assert f'::error::the step "{cipipeline.REGISTRY_PULL_NAME}" was handed no image to pull' in done.stdout
    assert not (tmp_path / "argv").exists() and list((tmp_path / "temp").iterdir()) == []


def test_without_docker_the_pull_step_is_red_and_leaves_no_login(tmp_path):
    done = _run_pull(tmp_path, docker=False)

    assert done.returncode == 1
    assert "::error::no docker client on PATH, so this job cannot pull ghcr.io/o/firn:v1" in done.stdout
    assert list((tmp_path / "temp").iterdir()) == []


def test_the_pull_before_the_first_start_is_red_with_a_way_out_of_its_own(tmp_path):
    """si#1334: it runs before any start of the launcher, so placing the docker preflight, which is one, is no way
    out there. A refused read names the image and where to grant it, and no login stays behind either way."""
    (tmp_path / "none").mkdir()
    (tmp_path / "refused").mkdir()
    absent = _run_pull(tmp_path / "none", docker=False, script=cipipeline.START_PULL_SCRIPT)
    refused = _run_pull(tmp_path / "refused", refuse="ghcr.io/o/firn:v1", script=cipipeline.START_PULL_SCRIPT)

    assert absent.returncode == refused.returncode == 1
    assert "install docker on this runner" in absent.stdout and "docker-preflight" not in absent.stdout
    assert "Manage Actions access, and add o/product with role Read" in refused.stdout
    assert [*(tmp_path / "none" / "temp").iterdir(), *(tmp_path / "refused" / "temp").iterdir()] == []


def test_a_refused_read_is_red_and_names_the_image_and_the_way_out(tmp_path):
    """See it red: the package does not grant the repository Read, and ghcr.io answers 403 for its manifest."""
    done, _, _, _ = _run_login(tmp_path, "403", images="ghcr.io/o/firn:v1 ghcr.io/o/other@sha256:abc")

    assert done.returncode == 1
    assert "::error::ghcr.io answered 403 to this run's read of ghcr.io/o/firn:v1" in done.stdout
    assert "Manage Actions access, and add o/product with role Read" in done.stdout
    assert "In a pull request from a fork the change itself may be fine" in done.stdout
    assert "packages: read" in done.stdout
    # every pin is asked, a digest by its digest
    assert "/v2/o/other/manifests/sha256:abc" in (tmp_path / "argv").read_text()


def test_without_curl_the_login_stands_and_says_it_asked_nothing(tmp_path):
    done, config, _, _ = _run_login(tmp_path, "", curl=False)

    assert done.returncode == 0
    assert config.is_file()
    assert "::warning::no curl on this machine, so whether this run may read ghcr.io/o/firn:v1 was NOT asked" in done.stdout


@pytest.mark.parametrize("image, scope, url", [
    # review F2a: a `<tag>@<digest>` pin (firnrelease's form) kept the tag in the repository, and real ghcr.io
    # answered 404 to `/v2/o/firn:v1/manifests/sha256:...` where the digest under `o/firn` answered 200
    ("ghcr.io/o/firn:v1@sha256:abc", "repository:o/firn:pull", "/v2/o/firn/manifests/sha256:abc"),
    # review F2b: `registry_pins` matches the host case-blind, so the script must take an upper-case one off too
    ("GHCR.io/o/firn:v1", "repository:o/firn:pull", "/v2/o/firn/manifests/v1"),
    ("ghcr.io/o/firn", "repository:o/firn:pull", "/v2/o/firn/manifests/latest"),
])
def test_every_pin_form_is_asked_under_its_repository(tmp_path, image, scope, url):
    done, _, _, _ = _run_login(tmp_path, "200", images=image)

    assert done.returncode == 0, done.stdout + done.stderr
    argv = (tmp_path / "argv").read_text()
    assert f"scope={scope}" in argv and argv.rstrip().endswith(url), argv


def test_the_jobs_config_keeps_the_runners_and_lets_nothing_override_the_ghcr_login(tmp_path):
    """Review F3: the job's config was the ghcr.io login alone, so the runner's other logins, proxies, current context
    and builders were gone for the whole job. It starts from the runner's now, its `credsStore` included (round 3):
    `credHelpers["ghcr.io"]` names the job's helper, which docker asks before the store (measured, see
    `REGISTRY_LOGIN_SCRIPT`), and a stale inline ghcr.io auth is taken out."""
    own = {"auths": {"registry.example.com": {"auth": "b3RoZXI="}, "https://ghcr.io": {"auth": "c3RhbGU="}},
           "credsStore": "desktop", "credHelpers": {"GHCR.io": "gh", "quay.io": "quay"},
           "proxies": {"default": {"httpProxy": "http://proxy:3128"}}, "currentContext": "remote"}
    done, config, base64, os = _run_login(tmp_path, "200", own=own)

    assert done.returncode == 0, done.stdout + done.stderr
    import json
    written = json.loads(config.read_text())
    assert set(written["auths"]) == {"registry.example.com"}
    assert written["credsStore"] == "desktop"
    assert written["credHelpers"] == {"quay.io": "quay", "ghcr.io": "simplon-ghcr"}
    assert written["proxies"] == own["proxies"] and written["currentContext"] == "remote"
    assert written["cliPluginsExtraDirs"] == [str(tmp_path / "home" / ".docker" / "cli-plugins")]
    assert (config.parent / "contexts").resolve() == tmp_path / "home" / ".docker" / "contexts"
    assert oct(os.stat(config).st_mode & 0o777) == "0o600"
    # the runner's own file is untouched (si#443)
    assert json.loads((tmp_path / "home" / ".docker" / "config.json").read_text()) == own


@pytest.mark.parametrize("text", ['{"auths": {', "[1, 2]"])
def test_a_runner_config_that_does_not_parse_is_named_and_read_as_empty(tmp_path, text):
    """Review round 3: a corrupt runner config.json died in a traceback. docker itself warns `Error parsing config file`
    and reads it as empty (measured, docker 29.10.2), so the step does the same and names the file."""
    import json
    done, config, _, _ = _run_login(tmp_path, "200", own=text)

    assert done.returncode == 0, done.stdout + done.stderr
    assert "Traceback" not in done.stderr
    assert f"::warning::the runner's docker config {tmp_path / 'home' / '.docker' / 'config.json'} could not be read" \
        in done.stderr
    assert json.loads(config.read_text())["credHelpers"] == {"ghcr.io": "simplon-ghcr"}


def test_without_python_the_config_is_the_login_alone_and_says_so(tmp_path):
    done, config, base64, _ = _run_login(tmp_path, "200", python=False, own={"auths": {"quay.io": {"auth": "eA=="}}})

    assert done.returncode == 0, done.stdout + done.stderr
    import json
    written = json.loads(config.read_text())
    assert written["credHelpers"] == {"ghcr.io": "simplon-ghcr"} and "auths" not in written
    assert "::warning::no python3 on this machine" in done.stdout


def test_a_packages_write_already_there_is_kept(tmp_path, monkeypatch):
    """Review F6a: the login appended `packages: read` after the scopes there, downgrading a `packages: write`."""
    import dataclasses
    from simplon.model import workflowschema
    loaded = _load(_GHCR_PINNED % "ghcr.io/o/firn:v1")
    derivation = cipipeline.derive(loaded, {})
    held = (workflowschema.Permission(scope="contents", access="read"),
            workflowschema.Permission(scope="packages", access="write"))
    derivation = derivation._replace(model=dataclasses.replace(derivation.model, permission=held))

    assert cipipeline._logged_in(derivation, loaded, {}).model.permission == held
    fresh = cipipeline._logged_in(cipipeline.derive(loaded, {}), loaded, {}).model.permission
    assert [(p.scope, p.access) for p in fresh] == [("contents", "read"), ("packages", "read")]
