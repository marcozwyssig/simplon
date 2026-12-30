"""si#993: `ci: { platforms:, cadence:, timeout_minutes: }` on an aggregate under `ci build` or `ci test`.

The aggregate renders as ONE matrix job: a cell per platform, and in each cell its plan leaves as steps in plan
order, so a leaf sees what the leaves before it left in that cell's checkout (cleon's and asbundle's build chains).
`stop_on_failure` is honoured as si#1013 honours it in the main job. The members leave the main and cadence runs.
"""
from __future__ import annotations

import textwrap

import pytest
import yaml

from simplon.manifest import catalogue, context
from simplon.manifest import load as manifest
from simplon.model.work import AggregateTask, CiMatrix
from simplon.model import workflowschema
from simplon.tasks import cipipeline, workflowgen
from simplon.tasks import workflows as workflows_task

#: Which steps a manifest gives is said exactly here; the report the kernel adds has `test_placed_report.py`.
pytestmark = pytest.mark.usefixtures("no_placed_report")

_HEAD = """
words: 2
commands:
  ship: { impl: "simplon.test_impls:nullary", help: "Ship." }
artifacts:
  tree: { kind: file, path: build/tree.txt }
  note: { kind: file, path: build/note.txt, registry: ghcr.io/o/note }
"""

#: cleon-shaped: a chain of leaves on one tree, `%(ci)s` the aggregate's `ci:` and `%(more)s` its other keys.
_CHAIN = """
ci:
  build:
    tasks:
      fetch: { command: "toolchain:run", unattended: true, produces: { out: tree } }
      compile: { command: "toolchain:run", unattended: true, consumes: { source: tree } }
      package: { command: ship, unattended: true%(package)s }
      build: { depends_on: [fetch, compile, package], help: "The chain."%(more)s, ci: { %(ci)s } }
  test:
    tasks:
      unit: { command: ship, level: unit, type: functional, unattended: true }
"""

_CELLS = "platforms: [linux-x64, windows-x64]"
_JOB = "build-build-platforms"
_CI = ".github/workflows/ci.yml"
_MANUAL = ".github/workflows/ci-manual.yml"


def _text(ci: str = _CELLS + ", cadence: manual", more: str = ", stop_on_failure: true", package: str = "",
          tail: str = "") -> str:
    return _HEAD + _CHAIN % {"ci": ci, "more": more, "package": package} + textwrap.dedent(tail)


def _load(text: str):
    return manifest.load(text, catalogue=catalogue.load(), manifest_path="demo.yaml")


def _files(text: str) -> dict[str, tuple[dict, str]]:
    """Every derived workflow of `text`, rendered and read back by path."""
    loaded = _load(text)
    out = {}
    for workflow in cipipeline.workflows(loaded, yaml.safe_load(text), product="demo"):
        rendered = workflowgen.render(workflow, manifest=loaded, product="demo", source="demo.yaml",
                                      artifacts={}, reports="tests/reports")
        out[workflow.path] = (yaml.safe_load(rendered), rendered)
    return out


def _steps(doc: dict, job: str) -> list[dict]:
    return [step for step in doc["jobs"][job]["steps"] if step.get("name") not in workflowgen.KERNEL_STEP_NAMES]


def _member(doc: dict, job: str, words: str) -> dict:
    (step,) = [step for step in _steps(doc, job) if step.get("run") == f"${{{{ matrix.entry }}}} {words}"]
    return step


def _comments(text: str) -> str:
    return " ".join(line.strip().removeprefix("#").strip() for line in text.splitlines()
                    if line.strip().startswith("#"))


# --- the loader -----------------------------------------------------------------------------------------------

def test_platforms_cadence_and_timeout_on_an_aggregate_are_read():
    command = _load(_text(_CELLS + ", cadence: manual, timeout_minutes: 90")).tasks["build"]["build"]
    assert isinstance(command, AggregateTask)
    assert command.ci == CiMatrix(platforms=("linux-x64", "windows-x64"), cadence="manual", timeout_minutes=90)


def test_an_aggregate_without_platforms_has_no_matrix():
    command = _load(_text("gate: { label: x }")).tasks["build"]["build"]
    assert cipipeline.matrix_of(command) is None and cipipeline.gate_of(command) is not None


def test_platforms_beside_a_gate_is_refused():
    with pytest.raises(ValueError, match=r"aggregate 'build build' declares `ci: gate:` and `ci: platforms:`.*no "
                                         r"derived workflow runs a gated matrix"):
        _load(_text("gate: { label: x }, " + _CELLS))


def test_an_unknown_platform_on_an_aggregate_has_the_leafs_message():
    with pytest.raises(ValueError, match=r"'build build' declares `ci: platforms:` amiga, which is no platform cell"):
        _load(_text("platforms: [amiga]"))


@pytest.mark.parametrize("written", ["emulates: [linux/arm64]", 'skip: "no"'])
def test_a_leaf_key_beside_platforms_on_an_aggregate_is_refused(written):
    with pytest.raises(ValueError, match=r"aggregate 'build build' declares `ci: " + written.split(":")[0]
                                         + r":`.*holds `gate:`, a matrix axis"):
        _load(_text(_CELLS + ", " + written))


def test_two_axes_on_one_aggregate_are_the_leafs_expression_rule():
    """Decision F1: one matrix-axis rule for a leaf and an aggregate, so si#860's cross-product refusal holds."""
    with pytest.raises(ValueError, match=r"'build build' declares `ci: platforms:` and `ci: python:`"):
        _load(_text(_CELLS + ', python: ["3.14"]'))


def test_python_beside_a_gate_is_refused():
    with pytest.raises(ValueError, match=r"declares `ci: gate:` and `ci: python:`.*gated matrix"):
        _load(_text('gate: { label: x }, python: ["3.14"]'))


def test_a_python_axis_runs_the_chain_once_per_version_on_hosted_ubuntu():
    """Decision F1: `python:` is an axis on an aggregate as on a leaf. Its cells are GitHub-hosted Ubuntu with the
    row's interpreter, so there is no architecture check; the members still run in plan order in one job."""
    files = _files(_text('python: ["3.12", "3.13"], cadence: manual'))
    manual, _ = files[_MANUAL]
    job = manual["jobs"]["build-build-python"]
    assert job["runs-on"] == "ubuntu-latest"
    assert job["strategy"] == {"fail-fast": False, "matrix": {"python": ["3.12", "3.13"]}}
    assert not any("uname -m" in step.get("run", "") for step in job["steps"])
    runs = [step["run"] for step in _steps(manual, "build-build-python") if "run" in step]
    assert runs == ["exec ./demo.sh build fetch", "exec ./demo.sh build compile", "exec ./demo.sh build package"]
    package = next(step for step in _steps(manual, "build-build-python") if step.get("run", "").endswith("package"))
    assert package["if"] == "${{ !cancelled() && steps.leaf_build_compile.outcome == 'success' }}"
    assert _load(_text('python: ["3.12"]')).tasks["build"]["build"].ci == CiMatrix(python=("3.12",))


# --- the matrix job ---------------------------------------------------------------------------------------------

def test_the_chain_runs_in_one_matrix_job_per_cell_in_plan_order():
    """The ticket's Done-when: every leaf of the chain in a cell sees what the earlier leaves of that cell
    produced, because they are the steps of one job, and that job runs once per cell."""
    files = _files(_text())
    manual, _ = files[_MANUAL]
    assert list(manual["jobs"]) == [_JOB]
    job = manual["jobs"][_JOB]
    assert job["runs-on"] == "${{ matrix.os }}"
    assert job["strategy"]["fail-fast"] is False
    assert [row["cell"] for row in job["strategy"]["matrix"]["include"]] == ["linux-x64", "windows-x64"]
    runs = [step["run"] for step in _steps(manual, _JOB) if "run" in step and "uname -m" not in step["run"]]
    assert runs == ["${{ matrix.entry }} build fetch", "${{ matrix.entry }} build compile",
                    "${{ matrix.entry }} build package"]
    # one tree per cell: the artifact is neither uploaded nor downloaded, it never leaves the job
    uses = [step.get("uses") for step in job["steps"]]
    assert workflowgen.UPLOAD_ACTION not in uses and workflowgen.DOWNLOAD_ACTION not in uses
    assert "needs" not in job


def test_the_members_leave_the_main_job_and_are_named_there():
    push, text = _files(_text())[_CI]
    assert list(push["jobs"]) == ["ci"]
    runs = [step["run"] for step in _steps(push, "ci") if "run" in step]
    assert runs == ["exec ./demo.sh test unit"]
    # si#1169: `build` is the group-default namesake, which the CLI runs by the bare group token
    assert "`build fetch` - it runs in ci-manual.yml, in the matrix job of `build`" in _comments(text)


def test_stop_on_failure_makes_each_member_wait_for_the_one_before_it():
    """si#1013's rule in the matrix job: with the flag a later member runs on the success of the steps before it,
    the architecture check included."""
    manual, _ = _files(_text())[_MANUAL]
    check = next(step for step in _steps(manual, _JOB) if "uname -m" in step.get("run", ""))
    assert check["id"] == "prepare_arch"
    fetch = _member(manual, _JOB, "build fetch")
    assert "if" not in fetch and fetch["id"] == "leaf_build_fetch"
    assert _member(manual, _JOB, "build compile")["if"] == (
        "${{ !cancelled() && steps.prepare_arch.outcome == 'success' && "
        "steps.leaf_build_fetch.outcome == 'success' }}")
    assert _member(manual, _JOB, "build package")["if"] == (
        "${{ !cancelled() && steps.prepare_arch.outcome == 'success' && "
        "steps.leaf_build_compile.outcome == 'success' }}")


def test_without_stop_on_failure_a_member_runs_unless_cancelled_or_unprepared():
    """Without the flag a red member hides none of the others; a consumer still waits for its producer, and every
    member for the architecture check, since a cell on the wrong machine verifies nothing."""
    manual, _ = _files(_text(more=""))[_MANUAL]
    assert _member(manual, _JOB, "build compile")["if"] == (
        "${{ !cancelled() && steps.prepare_arch.outcome == 'success' && "
        "steps.leaf_build_fetch.outcome == 'success' }}")
    assert _member(manual, _JOB, "build package")["if"] == (
        "${{ !cancelled() && steps.prepare_arch.outcome == 'success' }}")


def test_a_chain_without_cadence_runs_in_ci_yml_beside_the_main_job():
    push, _ = _files(_text(_CELLS))[_CI]
    assert list(push["jobs"]) == ["ci", _JOB]
    assert _MANUAL not in _files(_text(_CELLS))


def test_a_chain_of_every_leaf_is_the_push_run_alone():
    text = _text(_CELLS).replace("  test:\n    tasks:\n      unit: { command: ship, level: unit, type: functional, unattended: true }\n", "")
    push, text_out = _files(text)[_CI]
    assert list(push["jobs"]) == [_JOB]
    assert "this run has no main job" in _comments(text_out)


def test_a_manual_chain_of_every_leaf_leaves_the_push_path_refused_naming_the_chain():
    text = _text().replace("  test:\n    tasks:\n      unit: { command: ship, level: unit, type: functional, unattended: true }\n", "")
    with pytest.raises(ValueError, match=r"are all members of a gate or of an aggregate with a matrix axis, so "
                                         r"they run in ci-manual.yml and the push path verifies nothing"):
        cipipeline.derive(_load(text), yaml.safe_load(text))


def test_the_job_carries_the_aggregates_timeout_and_cron_gate():
    files = _files(_text(_CELLS + ', cadence: "0 3 * * *", timeout_minutes: 120'))
    scheduled, _ = files[".github/workflows/ci-scheduled.yml"]
    job = scheduled["jobs"][_JOB]
    assert job["timeout-minutes"] == 120
    assert job["if"] == "${{ github.event_name == 'workflow_dispatch' || github.event.schedule == '0 3 * * *' }}"


def test_the_job_says_what_it_runs():
    _, text = _files(_text())[_MANUAL]
    said = _comments(text)
    assert "si#993: the members of `build` run here as the steps of one job" in said


def test_the_model_carries_the_matrix_and_every_member():
    text = _text(_CELLS)
    (_, chain) = cipipeline.derive(_load(text), yaml.safe_load(text)).model.job
    assert chain.key == _JOB
    assert chain.matrix == workflowschema.Matrix(platform=("linux-x64", "windows-x64"))
    assert [step.kernel_step for step in chain.step if step.kernel_step] == [cipipeline.ARCH_CHECK]
    assert len([step for step in chain.step if step.task is not None]) == 3


def test_an_after_all_member_stays_in_the_main_job():
    """A cell carries no report (si#860): a report the aggregate plans ends the main run, as for a gate."""
    text = _text(_CELLS, tail="""
        suites:
          reports: tests/reports
          runs:
            - { name: unit, command: "test unit", results: clear }
        """).replace("depends_on: [fetch, compile, package]", "depends_on: [fetch, compile, package, report]") \
        .replace("      unit: { command: ship, level: unit, type: functional, unattended: true }\n",
                 "      unit: { command: ship, level: unit, type: functional, unattended: true }\n      report: { command: \"test:report\" }\n")
    push, _ = _files(text)[_CI]
    runs = [step["run"] for step in _steps(push, "ci") if "run" in step]
    assert "exec ./demo.sh test report" in runs
    assert all("test report" not in step.get("run", "") for step in _steps(push, _JOB))


# --- the diagnoses, mirroring the gate's ------------------------------------------------------------------------

@pytest.mark.parametrize("written, key", [("ci: { platforms: [linux-x64] }", "platforms"),
                                          ('ci: { python: ["3.14"] }', "python"),
                                          ("ci: { cadence: nightly }", "cadence"),
                                          ("ci: { emulates: [linux/arm64] }", "emulates")])
def test_a_member_carrying_its_own_placement_is_refused(written, key):
    text = _text(package=", " + written)
    with pytest.raises(ValueError, match=rf"'build package' is a member of `build build`, which declares "
                                         rf"`ci: platforms:`, and declares `ci: {key}:` - the aggregate's matrix "
                                         rf"job decides when and where it runs"):
        cipipeline.select(_load(text), artifacts={}, data={})


@pytest.mark.parametrize("written, said", [(", unattended: false", "declares `unattended: false`"),
                                           (', unattended: true, ci: { skip: "no" }', "declares `ci: skip:`")])
def test_a_member_that_may_not_run_unwatched_or_skips_is_refused(written, said):
    text = _text().replace("package: { command: ship, unattended: true }", "package: { command: ship" + written + " }")
    with pytest.raises(ValueError, match=rf"'build package' is a member of `build build`.*{said}"):
        cipipeline.select(_load(text), artifacts={}, data={})


def test_a_member_consuming_from_outside_the_chain_is_refused():
    text = _text().replace("      unit: { command: ship, level: unit, type: functional, unattended: true }\n",
                           "      unit: { command: \"toolchain:run\", level: unit, type: functional, unattended: true, produces: { out: tree } }\n") \
        .replace('fetch: { command: "toolchain:run", unattended: true, produces: { out: tree } }',
                 "fetch: { command: ship, unattended: true }")
    with pytest.raises(ValueError, match=r"'build compile' runs in the matrix job of `build build` and consumes "
                                         r"'tree', which 'test unit' produces outside it - an artifact does not "
                                         r"cross into a matrix job"):
        cipipeline.select(_load(text), artifacts={}, data={})


def test_a_member_producing_for_outside_the_chain_is_refused():
    text = _text().replace("      unit: { command: ship, level: unit, type: functional, unattended: true }\n",
                           "      unit: { command: \"toolchain:run\", level: unit, type: functional, unattended: true, consumes: { source: tree } }\n")
    with pytest.raises(ValueError, match=r"'test unit' consumes 'tree', which 'build fetch' produces in the matrix "
                                         r"job of `build build`, once per cell - one run hands an artifact over once"):
        cipipeline.select(_load(text), artifacts={}, data={})


def test_a_registry_artifact_crosses_the_chain():
    text = _text().replace("produces: { out: tree }", "produces: { out: note }") \
        .replace("consumes: { source: tree }", "consumes: { source: note }") \
        .replace("      unit: { command: ship, level: unit, type: functional, unattended: true }\n",
                 "      unit: { command: \"toolchain:run\", level: unit, type: functional, unattended: true, consumes: { source: note } }\n")
    selection = cipipeline.select(_load(text), artifacts=_declared(text), data={})
    assert "test unit" in [leaf.words for leaf in selection.leaves]


_SIBLINGS = _HEAD + """
ci:
  build:
    tasks:
      fetch: { command: "toolchain:run", unattended: true, produces: { out: tree } }
      compile: { command: "toolchain:run", unattended: true, consumes: { source: tree } }
      build: { depends_on: [fetch, compile], help: "x", ci: { platforms: [linux-x64] } }
  test:
    tasks:
      unit: { command: "toolchain:run", level: unit, type: functional, unattended: true, consumes: { source: tree } }
      check: { depends_on: [%(members)s], help: "y", ci: { python: ["3.14"] } }
      other: { command: ship, level: system, type: functional, unattended: true }
"""


def test_a_sibling_chain_that_runs_the_producer_itself_takes_its_artifact():
    """Review finding: two chains that share a producer each run it in their own cells, so neither hands the
    artifact to the other - the consumer's own chain rules on what crosses into it."""
    loaded = _load(_SIBLINGS % {"members": "fetch, unit"})
    assert [run.words for run in cipipeline.chains(loaded)] == ["build build", "test check"]
    cipipeline.select(loaded, artifacts={}, data={})


def test_a_sibling_chain_without_the_producer_is_still_refused():
    """The consumer's own chain refuses what crosses into it: the review fix must not let it through."""
    with pytest.raises(ValueError, match=r"'test unit' runs in the matrix job of `test check` and consumes 'tree', "
                                         r"which 'build fetch' produces outside it"):
        cipipeline.select(_load(_SIBLINGS % {"members": "unit"}), artifacts={}, data={})


def test_an_aggregate_with_its_own_axis_as_a_member_is_refused():
    """Decision F1: a member of a matrix aggregate carries no axis - an aggregate member neither, or its leaves
    would run in both matrix jobs and the outer axis would not be the one they run on."""
    text = _text(_CELLS).replace(
        "      build: { depends_on: [fetch, compile, package]",
        "      inner: { depends_on: [fetch, compile], help: \"Inner.\", ci: { python: [\"3.14\"] } }\n"
        "      build: { depends_on: [inner, package]")
    with pytest.raises(ValueError, match=r"'build inner' is a member of `build build`, which declares "
                                         r"`ci: platforms:`, and declares `ci: python:`"):
        cipipeline.chains(_load(text))


def _declared(text: str):
    from simplon.manifest import artifactsection
    return artifactsection.declared(yaml.safe_load(text))


def test_a_chain_in_a_ci_yml_the_product_writes_is_refused(tmp_path, monkeypatch):
    """With `workflows: ci:` the product's own, a chain without a cadence would run nowhere: the key would shape
    nothing, which `_refuse_variants_nobody_derives` says for a leaf's `platforms:` too."""
    text = _text(_CELLS) + textwrap.dedent("""
        workflows:
          ci: { exception: "ours" }
        """)
    with pytest.raises(ValueError, match=r"`build build` declares `ci: platforms:`, and its matrix job would run in "
                                         r"ci.yml, which the manifest declares as its own \(`workflows: ci:`\)"):
        cipipeline.workflows(_load(text), yaml.safe_load(text), product="demo")


def test_generate_writes_the_chain_through_the_task(tmp_path, monkeypatch):
    """The real path, `support github workflows`, writes the manual file with the matrix job."""
    text = _text()
    (tmp_path / "demo.yaml").write_text(text, encoding="utf-8")
    monkeypatch.setattr(context, "_current",
                        context.ProductContext(name="demo", root=tmp_path, manifest_path=tmp_path / "demo.yaml"))
    assert workflows_task.generate() == 0
    assert workflows_task.generate(check=True) == 0
    written = yaml.safe_load((tmp_path / _MANUAL).read_text(encoding="utf-8"))
    assert list(written["jobs"]) == [_JOB]


@pytest.mark.parametrize("axis, written", [("platforms", "platforms: [linux-x64]"), ("python", 'python: ["3.14"]')])
def test_an_aggregate_with_an_axis_as_a_gate_member_is_refused(axis, written):
    """Marco's ruling on #1025 (option a): a matrix aggregate inside a gate aggregate would run its leaves both in
    the gated job and, ungated, in its own matrix job - refused, as `_refuse_nested_axis` refuses one in a chain."""
    text = _HEAD + textwrap.dedent(f"""
        ci:
          build:
            tasks:
              a: {{ command: ship, unattended: true }}
              inner: {{ depends_on: [a], help: "Inner.", ci: {{ {written} }} }}
              lab: {{ depends_on: [inner], help: "Lab.", ci: {{ gate: {{ label: needs-lab }} }} }}
          test:
            tasks:
              unit: {{ command: ship, level: unit, type: functional, unattended: true }}
        """)
    with pytest.raises(ValueError, match=rf"'build inner' is a member of the gate of `build lab`, and declares "
                                         rf"`ci: {axis}:`"):
        cipipeline.gates(_load(text))


def test_a_python_chain_alone_says_its_run_has_no_main_job_for_its_matrix_job():
    """Review minor: the orphan note named only platform cells, which a `python:` chain is not."""
    text = _HEAD + textwrap.dedent("""
        ci:
          build:
            tasks:
              a: { command: ship, unattended: true }
              b: { command: ship, unattended: true }
              build: { depends_on: [a, b], help: "The chain.", ci: { python: ["3.14"] } }
        """)
    _, rendered = _files(text)[_CI]
    said = _comments(rendered)
    assert "every leaf it runs is a platform cell" not in said
    assert "this run has no main job, because every leaf it runs is in a matrix job" in said


# --- a publishing leaf in a matrix (si#1319) ------------------------------------------------------------------

#: The product tasks a publishing leaf of the tests below instantiates: one pushes with the run's own token, one with a
#: secret the command passes.
_PUSHERS = """
  pusher: { impl: "simplon.test_impls:nullary", help: "Push.", publishes: true, token: github, unattended: true }
  uploader: { impl: "simplon.test_impls:nullary", help: "Upload.", publishes: true, unattended: true }
"""


def _publishing(task: str, keys: str = "") -> str:
    """The chain with `release zip`, an instance of `task`, as its last member: asbundle's and cleon's cells."""
    text = _text().replace("\ncommands:\n", "\ncommands:" + _PUSHERS, 1)
    text = text.replace("depends_on: [fetch, compile, package]", "depends_on: [fetch, compile, package, release zip]")
    # Product builds, since a container build in a job that can publish declares its output (si#1311).
    text = text.replace('"toolchain:run"', "ship").replace(", produces: { out: tree }", "").replace(
        ", consumes: { source: tree }", "")
    return text + f"  release:\n    tasks:\n      zip: {{ command: {task}{keys} }}\n"


@pytest.mark.parametrize(("task", "keys", "why"), [
    ('"release:asset"', ", with: { name: zip }", "needs contents: write"),
    ("pusher", "", "publishes with the run's own token"),
])
@pytest.mark.parametrize("cadence", [", cadence: manual", ""])
def test_a_publishing_member_of_a_matrix_is_refused_naming_it_and_the_release(task, keys, why, cadence):
    text = _publishing(task, keys).replace(", cadence: manual", cadence)

    with pytest.raises(ValueError, match="'release zip' is a member of `build build`") as refused:
        _files(text)

    assert why in str(refused.value)
    assert "Take 'release zip' out of `build build`" in str(refused.value) and "`ci release`" in str(refused.value)


def test_a_publishing_member_with_a_secret_of_its_own_is_let_stand():
    text = _publishing("uploader", ", env: { pass: [STORE_TOKEN] }")

    doc, _ = _files(text)[_MANUAL]

    assert _member(doc, _JOB, "release zip")["env"] == {"STORE_TOKEN": "${{ secrets.STORE_TOKEN }}"}


def test_a_publishing_leaf_with_cells_of_its_own_is_refused():
    text = _text().replace("\ncommands:\n", "\ncommands:" + _PUSHERS, 1).replace(
        "      build: {", "      zip: { command: pusher, ci: { platforms: [linux-x64, windows-x64] } }\n      build: {", 1)

    with pytest.raises(ValueError, match="'build zip' declares `ci: platforms:`, and it publishes"):
        _files(text)
