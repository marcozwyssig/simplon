"""si#861: `ci: { gate: { paths, label }, env }` on an aggregate (si#1018 moved `env:` beside `gate:`) under `ci build` or `ci test`.

The gate is read into `AggregateTask.ci`, a `CiMatrix` whose `gate` is a `CiGate` (si#1021); its members run in a
workflow file of their own.
Each refusal here is a diagnosis except the gate on a leaf, which is an expression rule (census).
"""
from __future__ import annotations

import os
import shutil
import subprocess
import textwrap

import pytest

from simplon.manifest import catalogue
from simplon.manifest import load as manifest
from simplon.model.work import AggregateTask, CiGate, CiMatrix, CiRunner

import ownmanifest
from conftest import ROOT
from ghstub import calls_made, gh_on_path

#: Which steps a manifest gives is said exactly here; the report the kernel adds has `test_placed_report.py`.
pytestmark = pytest.mark.usefixtures("no_placed_report")


def _loaded(ci: str, placement: str = "ci:\n  test:\n    tasks:\n      lab: { command: ship, level: system, type: functional }\n"
                                       "      all: { depends_on: [lab], help: \"All.\", %s }\n"):
    text = textwrap.dedent("""
        words: 2
        commands:
          ship: { impl: "simplon.test_impls:nullary", help: "Ship." }
        """) + (placement % ci) + "\n"
    return manifest.load(text, catalogue=catalogue.load())


def _gate(ci: str):
    """The aggregate's `ci:`, a `CiMatrix` holding the gate and, beside it, `cadence:`, `timeout_minutes:`, `env:`."""
    return _loaded(ci).tasks["test"]["all"].ci


def test_gate_reads_paths_label_env():
    gate = _gate('ci: { gate: { paths: ["src/**", "**/Dockerfile"], label: needs-lab }, '
                 'env: { NETCTL_MGMT_SUBNET: 10.128.0.0/24 } }')
    assert gate == CiMatrix(gate=CiGate(paths=("src/**", "**/Dockerfile"), label="needs-lab"),
                            env={"NETCTL_MGMT_SUBNET": "10.128.0.0/24"})


def test_gate_takes_cadence_and_timeout():
    gate = _gate('ci: { gate: { label: needs-lab }, cadence: nightly, timeout_minutes: 95 }')
    assert (gate.cadence, gate.timeout_minutes) == ("nightly", 95)


def test_gate_env_scalars_are_strings_as_github_reads_them():
    gate = _gate('ci: { gate: { label: x }, env: { A: true, B: 10, C: false } }')
    assert gate.env == {"A": "true", "B": "10", "C": "false"}


def test_an_aggregate_without_a_gate_has_none():
    command = _loaded("hidden: false").tasks["test"]["all"]
    assert isinstance(command, AggregateTask) and command.ci is None


def test_gate_on_a_leaf_is_refused_and_names_the_wrapping_form():
    with pytest.raises(ValueError, match=r"`ci: gate:` sits on an aggregate.*depends_on: \[lab\]"):
        _loaded("hidden: false", "ci:\n  test:\n    tasks:\n      lab: { command: ship, level: system, type: functional, ci: { gate: { label: x } } }\n"
                           "      all: { depends_on: [lab], help: \"All.\", %s }\n")


@pytest.mark.parametrize("written", ["timeout_minutes: 5", "env: { A: b }"])
def test_timeout_or_env_on_an_aggregate_without_a_gate_an_axis_or_a_cadence_is_refused(written):
    """si#1018: `env:` too - an aggregate without a gate has no job of its own its env could be. si#1167: a
    `cadence:` alone gives it one, so only the keys with nothing to shape are refused."""
    with pytest.raises(ValueError, match=r"aggregate 'test all'.*without `gate:`, a matrix axis or `cadence:`.*holds "
                                         r"`gate:`, a matrix axis \(`platforms:`, `python:`, `routes:`\) or "
                                         r"`cadence:`, with `timeout_minutes:` and `env:` beside any of them"):
        _loaded(f"ci: {{ {written} }}")


def test_a_cadence_alone_on_an_aggregate_is_a_scheduled_aggregate():
    """si#1167 (Marco, 2026-12-13): the nightly of every product is `ci: { cadence: nightly }` on an aggregate, with
    `timeout_minutes:`, `env:` and `runner:` beside it; si#861/si#993 refused it without a gate or an axis."""
    assert _gate("ci: { cadence: nightly }") == CiMatrix(cadence="nightly")
    ci = _gate("ci: { cadence: \"5 3 * * MON\", timeout_minutes: 75, env: { A: b }, runner: github-ubuntu }")
    assert ci == CiMatrix(cadence="5 3 * * MON", timeout_minutes=75, env={"A": "b"},
                          runner=CiRunner(kind="github-ubuntu", labels=("ubuntu-latest",)))


@pytest.mark.parametrize("written", ["emulates: [linux/arm64]", 'skip: "no"'])
def test_a_leaf_key_on_an_aggregate_is_refused_even_beside_a_gate(written):
    with pytest.raises(ValueError, match=r"aggregate 'test all' declares `ci: " + written.split(":")[0]
                                         + r":`.*holds `gate:`"):
        _loaded("ci: { gate: { label: x }, " + written + " }")


def test_a_gate_outside_ci_build_or_test_is_refused():
    with pytest.raises(ValueError, match=r"'deploy all' declares `ci: gate:`.*only the leaves under `ci build`"):
        _loaded("ci: { gate: { label: x } }",
                "cd:\n  deploy:\n    tasks:\n      lab: { command: ship, level: system, type: functional }\n"
                "      all: { depends_on: [lab], help: \"All.\", %s }\n")


@pytest.mark.parametrize("written", ["{ gate: {} }", "{ gate: {}, env: { A: b } }"])
def test_a_gate_with_neither_paths_nor_label_is_refused(written):
    with pytest.raises(ValueError, match="a gate with neither `paths:` nor `label:` never runs on a pull request"):
        _loaded(f"ci: {written}")


def test_the_retired_gate_env_is_refused_naming_ci_env():
    """si#1018 (F4, Marco 2026-12-08): one env form. The si#861 spelling fails loudly rather than being kept as
    an alias, and says where the mapping goes."""
    with pytest.raises(ValueError, match=r"`ci: gate: env:`, which is retired \(si#1018\).*`ci: env:`, beside `gate:`"):
        _loaded("ci: { gate: { label: y, env: { A: b } } }")


def test_an_unknown_gate_key_is_refused_naming_the_keys():
    with pytest.raises(ValueError, match="key path.*paths, label, synchronize -"):
        _loaded("ci: { gate: { path: [x], label: y } }")


def test_a_gate_reads_its_runner_beside_it():
    """si#1049 (Marco, 2026-12-10, option 2): the gated job's machine is `ci: runner:` beside `gate:`, the release
    aggregate's form, read by `runners.resolve`."""
    gate = _gate("ci: { gate: { label: needs-lab }, timeout_minutes: 140, "
                 "runner: { kind: self-hosted-debian, labels: [self-hosted, lab] } }")
    assert gate.runner == CiRunner(kind="self-hosted-debian", labels=("self-hosted", "lab"))
    assert _gate("ci: { gate: { label: needs-lab } }").runner is None


def test_a_gate_runner_is_refused_as_runners_resolve_refuses_it():
    with pytest.raises(ValueError, match=r"'test all' ci:: 'self-hosted-debian' carries no label of its own"):
        _loaded("ci: { gate: { label: x }, runner: self-hosted-debian }")


@pytest.mark.parametrize("blank", ["runner:", "runner: null", "runner: ~"])
def test_a_gate_runner_written_with_no_value_is_refused_naming_the_way_out(blank):
    """si#1076: a blank `runner:` reached `runners.resolve` as None, which reads it as github-ubuntu, so the gated job
    moved to a hosted machine without a word. Written and blank is not missing; missing keeps the product's runner."""
    with pytest.raises(ValueError, match=r"aggregate 'test all' declares `ci: runner:` with no value.*"
                                         r"name a runner.*or drop the key to run on the product's `runner:`"):
        _loaded(f"ci: {{ gate: {{ label: x }}, {blank} }}")


@pytest.mark.parametrize("written", ["runner: github-ubuntu", "routes: [direct], runner: github-ubuntu",
                                     "platforms: [linux], runner: github-ubuntu",
                                     "platforms: [linux], cadence: nightly, runner: github-ubuntu"])
def test_a_runner_on_an_aggregate_without_a_gate_is_refused(written):
    """si#1049: only a gate's file has a job of the aggregate's own on a machine the product does not name; a matrix
    job's cells run where their axis puts them, so `runner:` there would shape nothing."""
    with pytest.raises(ValueError, match=r"aggregate 'test all' declares `ci: runner:` without `gate:`.*"
                                         r"would shape nothing"):
        _loaded(f"ci: {{ {written} }}")


def test_a_runner_on_an_aggregate_without_a_gate_or_a_cadence_alone_names_both():
    with pytest.raises(ValueError, match=r"the machine of its own job, a gate's or a scheduled aggregate's"):
        _loaded("ci: { runner: github-ubuntu }")


def test_a_gated_matrix_refusal_names_the_gates_machine_and_not_only_the_products():
    """si#1049: with `runner:` beside a gate, the gate's job no longer always runs on the product's machine."""
    with pytest.raises(ValueError, match=r"one job on the gate's machine \(the product's unless `runner:` sits beside "
                                         r"the gate\)"):
        _loaded("ci: { gate: { label: x }, routes: [direct], runner: github-ubuntu }")


@pytest.mark.parametrize("key", ["runner: github-ubuntu", "timeout_minutes: 5"])
def test_a_job_key_inside_the_gate_names_where_it_goes(key):
    """si#1049: the ticket's own example wrote `timeout_minutes:` and `runner:` inside `gate:`; the refusal says
    they sit beside it."""
    with pytest.raises(ValueError, match=r"The keys this kernel reads under a gate are paths, label.*"
                                         r"`" + key.split(":")[0] + r":` sits beside `gate:`"):
        _loaded("ci: { gate: { label: y, " + key + " } }")


def test_a_gate_that_is_not_a_mapping_is_refused():
    with pytest.raises(ValueError, match="`ci: gate:` is a mapping"):
        _loaded("ci: { gate: yes-please }")


@pytest.mark.parametrize("paths", ["x", "[]", '[""]', "[1]", '["a", " "]'])
def test_paths_must_be_a_list_of_non_empty_strings(paths):
    with pytest.raises(ValueError, match="`paths:` is a non-empty list of non-empty globs"):
        _loaded(f"ci: {{ gate: {{ paths: {paths}, label: y }} }}")


@pytest.mark.parametrize(("glob", "char"), [("!docs/**", "!"), ("src/?.py", "?"), ("a+b/**", "+"),
                                           ("a[1]/**", "["), ("a]/**", "]")])
def test_a_glob_outside_the_star_subset_is_refused_naming_the_subset(glob, char):
    """GitHub's filter syntax gives `!`, `?`, `+` and `[...]` a meaning the decide step does not implement, so a
    glob with one would never match what it says: refused at load, naming the subset that is read."""
    with pytest.raises(ValueError) as refused:
        _loaded(f'ci: {{ gate: {{ paths: ["src/**", "{glob}"], label: y }} }}')
    said = str(refused.value)
    assert f'"{glob}"' in said and f"`{char}`" in said
    assert "the `*`/`**` subset of GitHub's filter syntax" in said


def test_a_glob_with_other_punctuation_is_read_literally():
    assert _gate('ci: { gate: { paths: ["x(1)/*", "a.b/**", "a{1}|b^$"] } }').gate.paths == (
        "x(1)/*", "a.b/**", "a{1}|b^$")


@pytest.mark.parametrize("label", ['""', "[a]", "7", '"  "'])
def test_label_must_be_a_non_empty_string(label):
    with pytest.raises(ValueError, match="`label:` is the name of a pull request label"):
        _loaded(f"ci: {{ gate: {{ label: {label} }} }}")


@pytest.mark.parametrize("name", ['"1A"', '"A-B"', '"A B"'])
def test_an_env_name_must_be_a_variable_name(name):
    with pytest.raises(ValueError, match="no environment variable name"):
        _loaded(f"ci: {{ gate: {{ label: y }}, env: {{ {name}: v }} }}")


@pytest.mark.parametrize("value", ["[a]", "{ a: b }", "null"])
def test_an_env_value_must_be_a_scalar(value):
    with pytest.raises(ValueError, match="An env value is a scalar"):
        _loaded(f"ci: {{ gate: {{ label: y }}, env: {{ A: {value} }} }}")


def test_an_env_that_is_not_a_mapping_is_refused():
    with pytest.raises(ValueError, match="`env:` is a mapping of variable names"):
        _loaded("ci: { gate: { label: y }, env: [A] }")


def test_an_env_value_with_an_expression_points_at_the_secrets_module():
    with pytest.raises(ValueError, match=r"secrets reach a job through the secrets module \(si#833\)"):
        _loaded('ci: { gate: { label: y }, env: { A: "${{ secrets.X }}" } }')


def test_the_kernels_own_catalogue_and_manifest_declare_no_gate():
    loaded = ownmanifest.loaded()
    assert all(getattr(command, "gate", None) is None
               for group in loaded.tasks.values() for command in group.values())


def test_an_unquoted_float_env_value_is_refused_and_says_quote_it():
    with pytest.raises(ValueError, match=r"V: 3.1.*read as a number.*quote it"):
        _loaded("ci: { gate: { label: y }, env: { V: 3.10 } }")


def test_an_env_key_yaml_reads_as_a_bool_is_refused_and_says_quote_it():
    with pytest.raises(ValueError, match=r"name true, which YAML read as a bool.*quote it"):
        _loaded("ci: { gate: { label: y }, env: { on: x } }")


@pytest.mark.parametrize(("written", "said"), [("{}", r"`ci: \{\}`"), ("false", "`ci: false`")])
def test_an_empty_or_boolean_ci_on_an_aggregate_names_what_was_written(written, said):
    with pytest.raises(ValueError, match=rf"aggregate 'test all' declares {said}"):
        _loaded(f"ci: {written}")


@pytest.mark.parametrize(("written", "said"), [("{}", r"`ci: \{\}`"), ("false", "`ci: false`"),
                                              ("{ gate: { label: x } }", "`ci: gate:`")])
@pytest.mark.parametrize("command", ["all", "lab"])
def test_ci_outside_ci_build_or_test_names_what_was_written(written, said, command):
    """Outside `ci build`/`ci test` the refusal names the `ci:` as written, not a `skip:` nobody wrote."""
    ci = f", ci: {written}"
    lab, all_ = (ci, "") if command == "lab" else ("", ci)
    placement = (f"cd:\n  deploy:\n    tasks:\n      lab: {{ command: ship, level: system, type: functional{lab} }}\n"
                 f"      all: {{ depends_on: [lab], help: \"All.\"{all_} }}\n# %s")
    with pytest.raises(ValueError, match=rf"'deploy {command}' declares {said}, and ") as refused:
        _loaded("", placement)
    assert "`ci: skip:`" not in str(refused.value)


# --- the members of a gate, and where they run (si#861 task 3) --------------------------------------------

_MEMBERS = """
words: 2
commands:
  ship: { impl: "simplon.test_impls:nullary", help: "Ship." }
artifacts:
  doc: { kind: file, path: build/doc.txt }
  note: { kind: file, path: build/note.txt, registry: ghcr.io/o/note }
cd:
  deploy:
    tasks:
      down: { command: ship, unattended: true }
      up: { command: ship, unattended: true }
      seed: { command: ship, unattended: true }
ci:
  build:
    tasks:
      compile: { command: ship, unattended: true }
      image: { command: ship, unattended: true }
      all: { depends_on: [compile, image], help: "All." }
  test:
    tasks:
      unit: { command: ship, level: unit, type: functional, unattended: true }
      system: { command: ship, level: system, type: functional, unattended: true%(system)s }
      report: { command: ship, level: system, type: functional, unattended: true, after_all: true }
      lab: { depends_on: [down, up, seed, all, compile, system, report], help: "Lab.",
             ci: { gate: { label: needs-lab } } }
%(more)s"""


def _members(system: str = "", more: str = ""):
    return manifest.load(_MEMBERS % {"system": system, "more": more}, catalogue=catalogue.load())


_IN_LAB = "it runs in ci-test-lab.yml, behind the gate of `test lab`"


def test_gate_members_are_its_plan_leaves():
    from simplon.tasks import cipipeline
    (run,) = cipipeline.gates(_members())
    assert run.words == "test lab" and run.ci.gate == CiGate(label="needs-lab")
    # the member aggregate `build all` contributes its leaves; `compile`, named twice, is there once
    assert [leaf.words for leaf in run.members] == [
        "deploy down", "deploy up", "deploy seed", "build compile", "build image", "test system", "test report"]
    assert run.path == ".github/workflows/ci-test-lab.yml"


def test_member_leaves_the_push_run():
    from simplon.tasks import cipipeline
    selection = cipipeline.select(_members(), artifacts={}, data={})
    assert cipipeline.Skipped("test system", _IN_LAB) in selection.skipped
    assert cipipeline.Skipped("build compile", _IN_LAB) in selection.skipped
    assert [leaf.words for leaf in selection.leaves] == ["test unit", "test report"]


def test_member_leaves_the_nightly_run():
    from simplon.tasks import cipipeline
    loaded = _members(more="      late: { command: ship, level: system, type: functional, unattended: true, ci: { cadence: nightly } }\n")
    selection = cipipeline.select(loaded, artifacts={}, data={}, cadence="nightly")
    # named with the gate's file, not with ci.yml's "it has no `cadence:`"
    assert cipipeline.Skipped("test system", _IN_LAB) in selection.skipped
    assert [leaf.words for leaf in selection.leaves] == ["test report", "test late"]  # manifest order


def _system_as(written: str):
    return manifest.load((_MEMBERS % {"system": "", "more": ""}).replace(
        "system: { command: ship, level: system, type: functional, unattended: true }", "system: { command: ship, level: system, type: functional" + written + " }"), catalogue=catalogue.load())


def test_attended_member_refused():
    from simplon.tasks import cipipeline
    with pytest.raises(ValueError, match=r"'test system' is a member of the gate of `test lab`.*unattended: false"):
        cipipeline.gates(_system_as(", unattended: false"))


def test_undecided_member_refused_naming_the_gate():
    from simplon.tasks import cipipeline
    loaded = _system_as("")
    with pytest.raises(ValueError, match=r"the gate of `test lab`: task 'test system' does not say"):
        cipipeline.gates(loaded)


def test_skipped_member_refused():
    from simplon.tasks import cipipeline
    with pytest.raises(ValueError, match=r"'test system'.*membership already keeps it out of the main job"):
        cipipeline.gates(_members(', ci: { skip: "flaky" }'))


@pytest.mark.parametrize(("written", "key"), [("cadence: nightly", "cadence"), ("platforms: [linux-x64]", "platforms"),
                                              ('python: ["3.14"]', "python")])
def test_member_with_cadence_or_cells_refused(written, key):
    from simplon.tasks import cipipeline
    with pytest.raises(ValueError, match=rf"'test system' is a member of the gate of `test lab`.*`ci: {key}:`"
                                         r".*the gate's file decides when and where it runs"):
        cipipeline.gates(_members(f", ci: {{ {written} }}"))


@pytest.mark.parametrize("written", ["timeout_minutes: 30", "emulates: [linux/arm64]"])
def test_member_timeout_and_emulation_are_allowed(written):
    from simplon.tasks import cipipeline
    (run,) = cipipeline.gates(_members(f", ci: {{ {written} }}"))
    assert "test system" in [leaf.words for leaf in run.members]


def _crossing(system: str, unit: str):
    return manifest.load((_MEMBERS % {"system": system, "more": ""}).replace(
        "unit: { command: ship, level: unit, type: functional, unattended: true }", "unit: { command: \"toolchain:run\", level: unit, type: functional, unattended: true" + unit + " }")
        .replace("system: { command: ship, level: system, type: functional,", "system: { command: \"toolchain:run\", level: system, type: functional,"), catalogue=catalogue.load())


def _declared():
    import yaml
    from simplon.manifest import artifactsection
    return artifactsection.declared(yaml.safe_load(_MEMBERS % {"system": "", "more": ""}))


def test_member_consumes_main_job_artifact_refused():
    from simplon.tasks import cipipeline
    loaded = _crossing(", consumes: { source: doc }", ", produces: { out: doc }")
    with pytest.raises(ValueError, match=r"'test system' runs in ci-test-lab.yml, behind the gate of `test lab`, "
                                         r"and consumes 'doc', which 'test unit' produces, and 'test unit' runs in "
                                         r"ci.yml - artifacts do not cross workflow files"):
        cipipeline.select(loaded, artifacts=_declared(), data={})


def test_main_job_consumes_member_artifact_refused():
    from simplon.tasks import cipipeline
    loaded = _crossing(", produces: { out: doc }", ", consumes: { source: doc }")
    with pytest.raises(ValueError, match=r"'test unit' runs in ci.yml and consumes 'doc', which 'test system' "
                                         r"produces, and 'test system' is a member of `test lab` \(" + _IN_LAB
                                         + r"\) - artifacts do not cross workflow files"):
        cipipeline.select(loaded, artifacts=_declared(), data={})


@pytest.mark.parametrize(("system", "unit"), [(", consumes: { source: note }", ", produces: { out: note }"),
                                              (", produces: { out: note }", ", consumes: { source: note }")])
def test_a_registry_artifact_crosses_the_gate(system, unit):
    from simplon.tasks import cipipeline
    selection = cipipeline.select(_crossing(system, unit), artifacts=_declared(), data={})
    assert "test unit" in [leaf.words for leaf in selection.leaves]


def test_every_leaf_gated_names_the_gate_file():
    import yaml
    from simplon.tasks import cipipeline
    text = (_MEMBERS % {"system": "", "more": ""}).replace("      unit: { command: ship, level: unit, type: functional, unattended: true }\n", "")
    loaded = manifest.load(text, catalogue=catalogue.load())
    with pytest.raises(ValueError, match=r"are all members of a gate, so they run in ci-test-lab.yml and the push "
                                         r"path verifies nothing - "):
        cipipeline.derive(loaded, yaml.safe_load(text))


def test_an_after_all_member_consuming_a_member_artifact_is_not_told_to_join():
    from simplon.tasks import cipipeline
    loaded = manifest.load((_MEMBERS % {"system": "", "more": ""})
                           .replace("system: { command: ship, level: system, type: functional, unattended: true }",
                                    'system: { command: "toolchain:run", level: system, type: functional, unattended: true, produces: { out: doc } }')
                           .replace("report: { command: ship, level: system, type: functional, unattended: true, after_all: true }",
                                    'report: { command: "toolchain:run", level: system, type: functional, unattended: true, after_all: true, '
                                    "consumes: { source: doc } }"), catalogue=catalogue.load())
    with pytest.raises(ValueError) as refused:
        cipipeline.select(loaded, artifacts=_declared(), data={})
    said = str(refused.value)
    assert ("'test report' runs after all the others (`after_all`) and ends every run, ci.yml included, so "
            "whatever it consumes must be produced in each run it ends") in said
    assert "Make 'test report' a member" not in said


def test_every_leaf_gated_or_skipped_lists_the_skipped_ones():
    import yaml
    from simplon.tasks import cipipeline
    text = (_MEMBERS % {"system": "", "more": ""}).replace(
        "unit: { command: ship, level: unit, type: functional, unattended: true }", 'unit: { command: ship, level: unit, type: functional, ci: { skip: "flaky on CI" } }')
    with pytest.raises(ValueError, match=r"are all members of a gate, so they run in ci-test-lab.yml and the push "
                                         r"path verifies nothing \(left out besides: `test unit` - flaky on CI\) - "):
        cipipeline.derive(manifest.load(text, catalogue=catalogue.load()), yaml.safe_load(text))


@pytest.mark.parametrize("glob, path, matches", [
    ("src/sidecar/api/grpc/**", "src/sidecar/api/grpc/a/b.proto", True),
    ("src/sidecar/api/grpc/**", "src/sidecar/api/grpcx/a", False),
    ("deploy/env/*/lab.yml", "deploy/env/dev/lab.yml", True),
    ("deploy/env/*/lab.yml", "deploy/env/a/b/lab.yml", False),
    ("deploy/env/*/lab.yml", "deploy/env/dev/labxyml", False),
    ("**/Dockerfile", "Dockerfile", True),
    ("**/Dockerfile", "a/b/Dockerfile", True),
    ("**/Dockerfile", "a/Dockerfile.bak", False),
    ("a.b/**", "a.b/c", True),
    ("a.b/**", "axb/c", False),
    ("x(1)/*", "x(1)/z", True),
    ("x(1)/*", "x1/z", False),
    ("x(1)/*", "x(1)/z/y", False),
    ("a{1}", "a{1}", True),
    ("a{1}", "a", False),
    ("a^b$", "a^b$", True),
    ("**", "a/b/c", True),
    ("**", "a", True),
    ("a/**/b", "a/b", True),
    ("a/**/b", "a/x/y/b", True),
    ("a/**/b", "a/xb", False),
    ("a|b", "a|b", True),
    ("a|b", "a", False),
    ("a|b", "b", False),
    ("a\\b", "a\\b", True),
    ("a\\b", "ab", False),
])
def test_glob_pattern(glob, path, matches):
    import re
    import subprocess
    from simplon.tasks import cipipeline
    pattern = cipipeline.glob_pattern([glob])
    assert (any(re.fullmatch(alt, path) for alt in re.split(r"(?<!\\)\|", pattern)) is matches), pattern
    grep = subprocess.run(["grep", "-qE", "--", pattern], input=path + "\n", text=True)
    assert (grep.returncode == 0) is matches, pattern


def test_glob_pattern_joins_alternatives():
    import subprocess
    from simplon.tasks import cipipeline
    pattern = cipipeline.glob_pattern(["a/**", "b.txt"])
    assert "(?:" not in pattern
    for path, matches in (("a/x", True), ("b.txt", True), ("bxtxt", False), ("c/a/x", False)):
        grep = subprocess.run(["grep", "-qE", "--", pattern], input=path + "\n", text=True)
        assert (grep.returncode == 0) is matches, (path, pattern)


# --- the gate's own workflow file (si#861 task 5) ---------------------------------------------------------

_LAB_GLOBS = ["src/sidecar/api/grpc/**", "src/sidecar/src/python/**",
              "src/netctl/src/java/infrastructure/src/main/java/**/rendering/**", "deploy/env/*/lab.yml",
              "deploy/provision/labgen/**", "**/Dockerfile", "test/system/python/**", "test/acceptance/python/**"]

#: netctl-shaped: a self-hosted machine with its preparation placed and named in `ci: prepare:` (si#1003),
#: toolchains, Deploy members in front of the verifying ones, the report last. `%(gate)s` is the gate's keys, `%(more)s` the rest of the aggregate's `ci:`.
_LAB = """
words: 2
commands:
  ship: { impl: "simplon.test_impls:nullary", help: "Ship." }
runner: { kind: self-hosted-debian, labels: ghr-1 }
toolchains:
  - python
suites:
  reports: tests/reports
  runs:
    - { name: unit, command: "test unit", results: clear }
support:
  groups:
    runner:
      tasks:
        docker-preflight: { command: "runner:docker-preflight" }
        disk-preflight: { command: "runner:disk-preflight" }
        disk-cleanup: { command: "runner:disk-cleanup" }
  tasks:
    install: { command: "support:install" }
cd:
  deploy:
    tasks:
      down: { command: ship, unattended: true }
      up: { command: ship, unattended: true }
      seed: { command: ship, unattended: true }
ci:
  prepare: [support install]
  test:
    tasks:
      unit: { command: ship, level: unit, type: functional, unattended: true }
      system: { command: ship, level: system, type: functional, unattended: true%(system)s }
      acceptance-dataplane: { command: ship, level: acceptance, type: functional, unattended: true }
      report: { command: "test:report" }
      lab:
        depends_on: [down, up, seed, system, acceptance-dataplane, report]
        help: "Lab."
        ci:
          gate: { %(gate)s }
          env: { %(env)s }
          %(more)s
%(tail)s"""

_LAB_GATE = "paths: " + str(_LAB_GLOBS).replace("'", '"') + ", label: needs-lab"
_LAB_PATH = ".github/workflows/ci-test-lab.yml"
_GOLDEN = ROOT / "src/python/tests/fixtures/workflows/ci-test-lab.golden.yml"


def _lab_text(gate: str = _LAB_GATE, more: str = "cadence: nightly\n          timeout_minutes: 95",
              tail: str = "", system: str = "", env: str = "NETCTL_MGMT_SUBNET: 10.128.0.0/24") -> str:
    return _LAB % {"gate": gate, "more": more, "tail": tail, "system": system, "env": env}


def _lab_workflows(text: str):
    import yaml
    from simplon.tasks import cipipeline
    loaded = manifest.load(text, catalogue=catalogue.load(), manifest_path="netctl.yaml")
    return loaded, {wf.path: wf for wf in cipipeline.workflows(loaded, yaml.safe_load(text), product="netctl")}


def _lab_rendered(text: str | None = None, path: str = _LAB_PATH) -> str:
    import yaml
    from simplon.tasks import workflowgen
    text = text or _lab_text()
    loaded, files = _lab_workflows(text)
    # si#883: a `deploy` member's run line reads `cd: estates:` from the manifest; handed here rather than read
    # from whatever ProductContext an earlier test left registered.
    return workflowgen.render(files[path], manifest=loaded, product="netctl", source="netctl.yaml", artifacts={},
                              reports="tests/reports", environments=yaml.safe_load(text))


def _lab_doc(text: str | None = None) -> dict:
    import yaml
    return yaml.safe_load(_lab_rendered(text))


def _gated_steps(doc: dict) -> list[dict]:
    from simplon.tasks import workflowgen
    return [step for step in doc["jobs"]["test-lab"]["steps"] if step.get("name") not in workflowgen.KERNEL_STEP_NAMES]


def _lab_step(doc: dict, words: str) -> dict:
    return next(step for step in _gated_steps(doc) if step.get("run") == f"exec ./netctl.sh {words}")


def test_gate_file_golden():
    assert _lab_rendered() == _GOLDEN.read_text(encoding="utf-8")


def test_gate_triggers():
    on = _lab_doc()[True]  # YAML 1.1 reads the bare key `on` as a bool
    assert on == {"pull_request": {"types": ["opened", "reopened", "synchronize", "labeled"]},
                  "schedule": [{"cron": "17 2 * * *"}], "workflow_dispatch": None}
    assert "push" not in on


def test_gated_job_shape():
    doc = _lab_doc()
    job = doc["jobs"]["test-lab"]
    assert job["needs"] == "decide"
    assert job["if"] == "needs.decide.outputs.run == 'true'"
    assert job["timeout-minutes"] == 95
    assert job["env"]["NETCTL_MGMT_SUBNET"] == "10.128.0.0/24"
    # keyed on the verdict too, so a skipped job only ever shares a group with skipped ones
    assert job["concurrency"] == {"group": "ci-test-lab-${{ github.ref }}-${{ needs.decide.outputs.run }}",
                                  "cancel-in-progress": False}
    assert "concurrency" not in doc


def test_deploy_members_prepare():
    doc = _lab_doc()
    ids = [_lab_step(doc, f"deploy {name}").get("id") for name in ("down", "up", "seed")]
    assert all(ids) and len(set(ids)) == 3
    assert all("if" not in _lab_step(doc, f"deploy {name}") for name in ("down", "up", "seed"))
    system, dataplane = _lab_step(doc, "test system"), _lab_step(doc, "test acceptance-dataplane")
    for step in (system, dataplane):
        assert step["if"].startswith("${{ !cancelled() && ")
        for deploy in ids:
            assert f"steps.{deploy}.outcome == 'success'" in step["if"]
    assert "id" not in system or system["id"] not in dataplane["if"]
    assert "leaf_test_system" not in dataplane["if"]
    assert _lab_step(doc, "test report")["if"] == "${{ always() && steps.prepare_checkout.outcome == 'success' }}"
    runs = [step["run"].removeprefix("exec ./netctl.sh ") for step in _gated_steps(doc) if "run" in step]
    assert runs == ["support runner docker-preflight", "support runner disk-preflight", "support install", "deploy down",
                    "deploy up", "deploy seed", "test system", "test acceptance-dataplane", "test report",
                    "support runner disk-cleanup"]


_LAB_RUNNER = "runner: { kind: self-hosted-debian, labels: [self-hosted, lab] }"


def test_a_gate_runner_moves_the_gated_job_and_not_the_decide_job():
    """si#1049 (Marco, 2026-12-10): the gated job runs on the gate aggregate's `ci: runner:`, the decide job (a
    seconds-long path check) stays on the product's machine."""
    doc = _lab_doc(_lab_text(more="timeout_minutes: 140\n          " + _LAB_RUNNER))
    assert doc["jobs"]["test-lab"]["runs-on"] == ["self-hosted", "lab"]
    assert doc["jobs"]["decide"]["runs-on"] == "ghr-1"
    assert doc["jobs"]["test-lab"]["timeout-minutes"] == 140


def test_a_gated_job_on_a_hosted_runner_gets_that_machines_kernel_steps():
    """si#1049: the docker and disk steps are asked of the gated job's machine: a hosted one keeps nothing between
    jobs, so it gets no disk preflight or cleanup, though the product's self-hosted machine does."""
    doc = _lab_doc(_lab_text(more="runner: github-ubuntu"))
    runs = [step["run"].removeprefix("exec ./netctl.sh ") for step in _gated_steps(doc) if "run" in step]
    assert "support runner disk-preflight" not in runs and "support runner disk-cleanup" not in runs
    assert doc["jobs"]["test-lab"]["runs-on"] == "ubuntu-latest"
    assert doc["jobs"]["decide"]["runs-on"] == "ghr-1"


def _setup_python(job: dict) -> list[str]:
    return [step["with"]["python-version"] for step in job["steps"] if "setup-python" in str(step.get("uses", ""))]


def test_a_gated_job_on_its_own_runner_takes_no_python_from_the_product_runner():
    """si#1049, as si#997 for a release on its own machine: the product runner's `python:` describes that machine."""
    product = 'runner: { kind: github-ubuntu, python: "3.14" }'
    own = _lab_text(more="runner: github-ubuntu").replace("runner: { kind: self-hosted-debian, labels: ghr-1 }",
                                                          product)
    assert _setup_python(_lab_doc(own)["jobs"]["test-lab"]) == []
    shared = _lab_text(more="cadence: nightly").replace("runner: { kind: self-hosted-debian, labels: ghr-1 }",
                                                        product)
    assert _setup_python(_lab_doc(shared)["jobs"]["test-lab"]) == ["3.14"]


def test_decide_job_shape():
    doc = _lab_doc()
    job = doc["jobs"]["decide"]
    assert job["runs-on"] == "ghr-1"
    assert job["permissions"] == {"contents": "read", "pull-requests": "read"}
    assert job["outputs"] == {"run": "${{ steps.decide.outputs.run }}", "why": "${{ steps.decide.outputs.why }}"}
    assert not any("uses" in step and step["uses"].startswith("actions/checkout") for step in job["steps"])
    assert not any("netctl.sh" in str(step.get("run", "")) for step in job["steps"])
    decide = next(step for step in job["steps"] if step.get("id") == "decide")
    assert decide["env"]["GH_TOKEN"] == "${{ github.token }}"
    assert "env" not in job
    assert not any("GH_TOKEN" in step.get("env", {}) for step in job["steps"] if step is not decide)
    assert "GH_TOKEN" not in str(doc["jobs"]["test-lab"])
    assert decide["env"]["LABEL"] == "needs-lab"
    from simplon.tasks import cipipeline
    assert decide["env"]["PATTERN"] == cipipeline.glob_pattern(_LAB_GLOBS)
    assert "${{" not in decide["run"]


# The decide table (decision 7), executed: the rendered `run:` of the decide step, with bash, a `gh` on PATH that
# prints the given changed files, and the event as GitHub hands it over in the step's `env:`.

_MATCH = ["README.md", "src/sidecar/api/grpc/lab.proto"]
_NO_MATCH = ["README.md", "docs/a.md"]


def _decide(tmp_path, *, event: str, action: str = "", added: str = "", labels=(), files=(), gh_rc: int = 0,
            pattern: str | None = None, total: object = None, label: str | None = None, gate: str = _LAB_GATE,
            text: str | None = None):
    """`total` is the pull request's `changed_files` as GitHub counts it, the number of `files` unless given;
    `gate` is the lab's `ci: gate:` body, whose rendered decide step is run; `text` a whole manifest instead."""
    import json
    import os
    import subprocess
    doc = _lab_doc(text or _lab_text(gate=gate))
    step = next(step for step in doc["jobs"]["decide"]["steps"] if step.get("id") == "decide")
    script = tmp_path / "decide.sh"
    script.write_text(step["run"], encoding="utf-8")
    (tmp_path / "files.txt").write_text("".join(f + "\n" for f in files), encoding="utf-8")
    (tmp_path / "total.txt").write_text(f"{len(files) if total is None else total}\n", encoding="utf-8")
    # the files call lists the files, the pull request call answers its `changed_files`
    bin_dir, gh_calls = gh_on_path(
        tmp_path, f'case "$*" in *"/files?"*) cat "{tmp_path}/files.txt" ;; *) cat "{tmp_path}/total.txt" ;; esac\n'
                  f'exit {gh_rc}\n')
    output = tmp_path / "output.txt"
    output.write_text("", encoding="utf-8")
    pr = event == "pull_request"
    env = {"PATH": f"{bin_dir}:{os.environ['PATH']}", "GITHUB_OUTPUT": str(output),
           "GITHUB_REPOSITORY": "o/netctl", "GH_TOKEN": "t",
           "EVENT": event, "ACTION": action, "ADDED_LABEL": added,
           # GitHub's toJSON is indented; a missing pull request is `null`
           "LABELS": json.dumps(list(labels), indent=2) if pr else "null", "PR": "7" if pr else "",
           "PATTERN": step["env"]["PATTERN"] if pattern is None else pattern,
           "LABEL": step["env"]["LABEL"] if label is None else label, "SYNCHRONIZE": step["env"]["SYNCHRONIZE"]}
    done = subprocess.run(["bash", str(script)], env=env, capture_output=True, text=True, timeout=30)
    said = dict(line.split("=", 1) for line in output.read_text(encoding="utf-8").splitlines() if "=" in line)
    return done, said, calls_made(gh_calls)


@pytest.mark.parametrize(("event", "action", "added", "labels", "files", "runs", "why"), [
    ("workflow_dispatch", "", "", (), (), "true", "dispatch"),
    ("schedule", "", "", (), (), "true", "schedule"),
    ("pull_request", "opened", "", (), _MATCH, "true", "src/sidecar/api/grpc/lab.proto"),
    ("pull_request", "opened", "", ("needs-lab",), _NO_MATCH, "false", "labeled"),
    ("pull_request", "labeled", "needs-lab", ("needs-lab",), _NO_MATCH, "true", "needs-lab"),
    ("pull_request", "labeled", "needs-lab", ("needs-lab",), _MATCH, "false", "src/sidecar/api/grpc/lab.proto"),
    ("pull_request", "labeled", "other", ("other",), _MATCH, "false", "other"),
    ("pull_request", "synchronize", "", ("other", "needs-lab"), _NO_MATCH, "true", "needs-lab"),
    ("pull_request", "synchronize", "", ("other",), _NO_MATCH, "false", "needs-lab"),
    ("pull_request", "reopened", "", (), _MATCH, "true", "src/sidecar/api/grpc/lab.proto"),
])
def test_decide_script_table(tmp_path, event, action, added, labels, files, runs, why):
    done, said, calls = _decide(tmp_path, event=event, action=action, added=added, labels=labels, files=files)
    assert done.returncode == 0, done.stdout + done.stderr
    assert said["run"] == runs, said
    assert why in said["why"], said
    if calls:
        files_call, *count_call = calls.strip().splitlines()
        assert files_call == "api --paginate repos/o/netctl/pulls/7/files?per_page=100 --jq .[].filename"
        # the count is asked for only where no listed file matched
        assert count_call == ([] if files == _MATCH else ["api repos/o/netctl/pulls/7 --jq .changed_files"])
    if action in ("opened", "reopened", "synchronize") and runs == "true" and files == _MATCH:
        assert "src/sidecar/api/grpc/lab.proto" in done.stdout  # the changed files are in the log


# si#1058: `synchronize: false`, netctl's lab.yml (`types: [opened, reopened, labeled]`).
_NO_SYNC_GATE = _LAB_GATE + ", synchronize: false"


def test_gate_reads_synchronize_false_and_leaves_it_unset_when_unwritten():
    assert _gate("ci: { gate: { label: needs-lab, synchronize: false } }").gate == CiGate(label="needs-lab",
                                                                                          synchronize=False)
    assert _gate("ci: { gate: { label: needs-lab } }").gate.synchronize is None


@pytest.mark.parametrize("value", ['"false"', "0", "[false]"], ids=["string", "number", "list"])
def test_a_synchronize_that_is_no_boolean_is_refused(value):
    """si#1058: a DIAGNOSIS. The string "false" is true to Python, so the gate would run on the very pushes it was
    written to stop."""
    with pytest.raises(ValueError, match=r"`synchronize:` is `true` .* or `false`"):
        _gate(f"ci: {{ gate: {{ label: needs-lab, synchronize: {value} }} }}")


def test_a_gate_without_synchronize_listens_to_no_push():
    """si#1058: the file's pull request types lose `synchronize` and nothing else; the decide step is told, and its
    note says what a new head needs."""
    doc = _lab_doc(_lab_text(gate=_NO_SYNC_GATE))
    assert doc[True]["pull_request"] == {"types": ["opened", "reopened", "labeled"]}
    decide = next(step for step in doc["jobs"]["decide"]["steps"] if step.get("id") == "decide")
    assert decide["env"]["SYNCHRONIZE"] == "false"
    assert "declares `synchronize: false`" in _lab_rendered(_lab_text(gate=_NO_SYNC_GATE))
    assert "declares `synchronize: false`" not in _lab_rendered()


def test_synchronize_true_says_what_an_unwritten_key_says():
    assert _lab_rendered(_lab_text(gate=_LAB_GATE + ", synchronize: true")) == _lab_rendered()


_ON = "every event with its label on runs it"


@pytest.mark.parametrize(("action", "added", "labels", "files", "runs", "why"), [
    # the label opens it whatever the paths say: no push ran it for the head
    ("labeled", "needs-lab", ("needs-lab",), _MATCH, "true", _ON),
    ("labeled", "needs-lab", ("needs-lab",), _NO_MATCH, "true", _ON),
    # review F1: another label added while the gate's is on runs it too, or its skipped green run would stand in
    # for the label's run on a head nothing verified
    ("labeled", "auto-merge", ("needs-lab", "auto-merge"), _NO_MATCH, "true", _ON),
    ("labeled", "other", ("other",), _MATCH, "false", "not the gate's label"),
    ("opened", "", (), _MATCH, "true", "src/sidecar/api/grpc/lab.proto"),
    ("opened", "", ("needs-lab",), _NO_MATCH, "true", _ON),
    ("reopened", "", ("needs-lab",), _NO_MATCH, "true", _ON),
])
def test_decide_script_without_synchronize(tmp_path, action, added, labels, files, runs, why):
    done, said, calls = _decide(tmp_path, event="pull_request", action=action, added=added, labels=labels,
                                files=files, gate=_NO_SYNC_GATE)
    assert done.returncode == 0, done.stdout + done.stderr
    assert said["run"] == runs and why in said["why"], said
    if runs == "true" and "needs-lab" in labels:
        assert calls == ""  # the label decides alone: no file list is asked for


def test_without_synchronize_a_pushed_labelled_head_is_run_when_any_label_is_added(tmp_path):
    """si#1058 review F1, the sequence: a pull request carries `needs-lab` and its lab ran green for SHA1; a push makes
    SHA2, and the file hears no `synchronize`, so no run of the gate exists for SHA2; CI is green and a maintainer
    adds `auto-merge`. That `labeled` event must run the lab for SHA2: a run the decide job skipped is a green run of
    the gate for SHA2, and `gate-label-needs-run` would take it as the label's run and merge SHA2 unverified."""
    doc = _lab_doc(_lab_text(gate=_NO_SYNC_GATE))
    assert "synchronize" not in doc[True]["pull_request"]["types"]  # the push to SHA2 starts no run
    done, said, _ = _decide(tmp_path, event="pull_request", action="labeled", added="auto-merge",
                            labels=("needs-lab", "auto-merge"), files=_NO_MATCH, gate=_NO_SYNC_GATE)
    assert done.returncode == 0, done.stdout + done.stderr
    assert said["run"] == "true", said


def test_synchronize_false_without_a_label_is_refused():
    """si#1058 review F2, an expression rule (Marco, 2026-12-12): the gate would run on opening and reopening, but a
    later head never could, and a push that brings the gate's paths would merge on CI alone."""
    with pytest.raises(ValueError, match=r"`ci: gate: synchronize: false` with no `label:`.*Name the `label:`"):
        _gate('ci: { gate: { paths: ["src/**"], synchronize: false } }')


@pytest.mark.parametrize("value", ["false", "true"])
def test_synchronize_on_a_product_owned_gate_file_is_refused(value):
    """si#1058 review F3: only a derived gate file reads `synchronize:`; the product's own file has its own `on:`."""
    with pytest.raises(ValueError, match=r"declares `synchronize: " + value + r"`, and its file is the product's own "
                                         r"ci-test-lab.yml"):
        _lab_workflows(_lab_text(gate=_LAB_GATE + f", synchronize: {value}",
                                 tail="workflows:\n  ci-test-lab:\n    exception: the lab, by hand\n"))


# si#1058 (netctl#2042): the estate files `cd: estates: paths:` declares are what a lab deploys, so a gate with `paths:`
# opens on them whatever those say. A pull request that changes only an estate must not read as "nothing to do". A
# label-only gate stays label-only (Marco, 2026-12-16).

_ESTATES = "  estates:\n    paths: { lab: deploy/estates/lab.yml, unifi: './deploy/estates/uni?fi.yml' }\n"


def _with_estates(text: str, estates: str = _ESTATES) -> str:
    assert text.count("\ncd:\n") == 1
    return text.replace("\ncd:\n", "\ncd:\n" + estates, 1)


def _decide_env(text: str) -> dict:
    doc = _lab_doc(text)
    return next(step for step in doc["jobs"]["decide"]["steps"] if step.get("id") == "decide")["env"]


@pytest.mark.parametrize("action", ["opened", "reopened", "synchronize"])
def test_decide_script_opens_a_paths_gate_on_a_changed_estate_file(tmp_path, action):
    done, said, _ = _decide(tmp_path, event="pull_request", action=action,
                            files=["README.md", "deploy/estates/lab.yml"], text=_with_estates(_lab_text()))
    assert done.returncode == 0, done.stdout + done.stderr
    assert said["run"] == "true", said
    assert "deploy/estates/lab.yml" in said["why"], said


@pytest.mark.parametrize("action", ["opened", "synchronize"])
def test_decide_script_keeps_a_label_only_gate_shut_on_a_changed_estate_file(tmp_path, action):
    text = _with_estates(_lab_text(gate="label: needs-lab"))
    done, said, calls = _decide(tmp_path, event="pull_request", action=action,
                                files=["deploy/estates/lab.yml"], text=text)
    assert done.returncode == 0, done.stdout + done.stderr
    assert said["run"] == "false", said
    assert not calls  # a label-only gate asks for no files
    assert _decide_env(text)["PATTERN"] == ""
    assert "estate" not in _lab_rendered(text)


def test_decide_script_reads_an_estate_path_literally(tmp_path):
    """The `?` of a file name is no ERE quantifier: `./deploy/estates/uni?fi.yml` is that one file, from the root."""
    text = _with_estates(_lab_text(gate='paths: ["docs/**"]'))
    for files, runs in ((["deploy/estates/uni?fi.yml"], "true"), (["deploy/estates/unifi.yml"], "false"),
                        (["deploy/estates/unfi.yml"], "false"), (["x/deploy/estates/lab.yml"], "false")):
        done, said, _ = _decide(tmp_path, event="pull_request", action="opened", files=files, text=text)
        assert done.returncode == 0, done.stdout + done.stderr
        assert said["run"] == runs, (files, said)


def test_the_gate_carries_the_estate_files_beside_its_own_paths_and_says_so():
    from simplon.tasks import cipipeline
    assert _decide_env(_with_estates(_lab_text()))["PATTERN"] == (
        cipipeline.glob_pattern(_LAB_GLOBS) + "|^deploy/estates/lab\\.yml$|^deploy/estates/uni\\?fi\\.yml$")
    rendered = " ".join(_lab_rendered(_with_estates(_lab_text())).replace("#", " ").split())
    assert "It opens on: deploy/estates/lab.yml, deploy/estates/uni?fi.yml. Left out" in rendered
    assert "(absolute, or above its root): none." in rendered


def test_an_estate_outside_the_repository_is_left_out_and_the_note_names_it():
    """An absolute path, or one above the root, is no file a pull request of this repository can change."""
    from simplon.tasks import cipipeline
    estates = "  estates:\n    paths: { lab: deploy/estates/lab.yml, op: /srv/estates/op.yml, up: ../op/e.yml }\n"
    text = _with_estates(_lab_text(), estates)
    assert _decide_env(text)["PATTERN"] == cipipeline.glob_pattern(_LAB_GLOBS) + "|^deploy/estates/lab\\.yml$"
    rendered = " ".join(_lab_rendered(text).replace("#", " ").split())
    assert "(absolute, or above its root): /srv/estates/op.yml, ../op/e.yml." in rendered


def test_a_gate_whose_estates_are_all_outside_still_says_so():
    from simplon.tasks import cipipeline
    text = _with_estates(_lab_text(), "  estates:\n    paths: { op: /srv/estates/op.yml }\n")
    assert _decide_env(text)["PATTERN"] == cipipeline.glob_pattern(_LAB_GLOBS)
    rendered = " ".join(_lab_rendered(text).replace("#", " ").split())
    assert "It opens on: none. Left out" in rendered and "/srv/estates/op.yml." in rendered


@pytest.mark.parametrize(("value", "pattern"), [
    ("ops", "^ops/deploy/estates/lab\\.yml$"), ("./ops/", "^ops/deploy/estates/lab\\.yml$"),
    ("/srv/ops", None)], ids=["relative", "dotted", "absolute"])
def test_the_estate_directory_the_gates_own_env_names_is_where_its_files_are(value, pattern):
    """`estates.resolve` reads a relative entry from the directory `env_var` names, and the gate's `ci: env:` is
    rendered into the gated job: the decide job must open on the file that job reads, not on the unprefixed one."""
    from simplon.tasks import cipipeline
    estates = "  estates:\n    env_var: OPS_ESTATES\n    paths: { lab: deploy/estates/lab.yml }\n"
    text = _with_estates(_lab_text(env=f"OPS_ESTATES: {value}"), estates)
    own = cipipeline.glob_pattern(_LAB_GLOBS)
    assert _decide_env(text)["PATTERN"] == (own + "|" + pattern if pattern else own)
    assert cipipeline.estate_paths({"cd": {"estates": {"env_var": "OPS_ESTATES", "paths": {"lab": "e.yml"}}}},
                                   {}).inside == ("e.yml",)


def test_a_manifest_without_estates_keeps_the_gates_own_paths():
    from simplon.tasks import cipipeline
    assert _decide_env(_lab_text())["PATTERN"] == cipipeline.glob_pattern(_LAB_GLOBS)
    assert "estates" not in _lab_rendered()


def test_a_broken_estates_section_refuses_the_gate_file_rather_than_opening_on_nothing():
    """The recurring defect at this seam: a section that cannot be read must not become "no estate files"."""
    from simplon.tasks import cipipeline
    with pytest.raises(ValueError, match="cd: estates: paths"):
        cipipeline.estate_paths({"cd": {"estates": {"paths": {}}}}, {})
    with pytest.raises(ValueError, match="cd: estates: paths"):
        _lab_rendered(_with_estates(_lab_text(gate="label: needs-lab"), "  estates:\n    paths: {}\n"))
    assert cipipeline.estate_paths({"cd": {"default": "dev"}}, {}) == ((), ())


@pytest.mark.parametrize(("action", "labels", "runs", "why"), [
    ("opened", (), "true", "opened, and the pull request changes 3001 files and GitHub lists only the first 2"),
    ("synchronize", (), "true", "synchronize, and the pull request changes 3001 files"),
    # a truncated list is taken as a match, which already ran the gate on `opened` or `synchronize`
    ("labeled", ("needs-lab",), "false", "so opened or synchronize already ran it for this head"),
])
def test_decide_script_a_truncated_file_list_is_not_read_as_no_match(tmp_path, action, labels, runs, why):
    """GitHub lists at most 3000 files: a pull request that changes more is not judged on the ones listed."""
    done, said, calls = _decide(tmp_path, event="pull_request", action=action, labels=labels,
                                added="needs-lab" if action == "labeled" else "", files=_NO_MATCH, total=3001)
    assert done.returncode == 0, done.stdout + done.stderr
    assert said["run"] == runs and why in said["why"], said
    assert "rather than trust a truncated list" in said["why"], said
    assert "api repos/o/netctl/pulls/7 --jq .changed_files" in calls


@pytest.mark.parametrize("total", ["", "null", "3001x"])
def test_decide_script_a_count_that_is_no_number_fails_the_step(tmp_path, total):
    done, said, _ = _decide(tmp_path, event="pull_request", action="opened", files=_NO_MATCH, total=total)
    assert done.returncode != 0 and "run" not in said
    assert "::error::" in done.stdout


def test_decide_script_lists_the_changed_files_with_workflow_commands_stopped(tmp_path):
    """A file name is the pull request author's: one that reads `::add-mask::x` or `::error::x` at the start of a
    line would be a workflow command, so the listing sits between `::stop-commands::<token>` and `::<token>::`."""
    import re
    evil = "::error::pwned"
    done, said, _ = _decide(tmp_path, event="pull_request", action="opened", files=[evil, *_MATCH])
    assert said["run"] == "true", said
    lines = done.stdout.splitlines()
    start = next(i for i, line in enumerate(lines) if line.startswith("::stop-commands::"))
    token = lines[start].removeprefix("::stop-commands::")
    assert re.fullmatch(r"[A-Za-z0-9-]{8,}", token), token
    end = lines.index(f"::{token}::")
    assert start < lines.index(evil) < end
    assert lines[start + 1:end] == [evil, *_MATCH]


def test_decide_script_tokens_differ_between_runs(tmp_path):
    tokens = []
    for n in range(2):
        (tmp_path / str(n)).mkdir()
        done, _, _ = _decide(tmp_path / str(n), event="pull_request", action="opened", files=_MATCH)
        tokens.append(next(line for line in done.stdout.splitlines() if line.startswith("::stop-commands::")))
    assert tokens[0] != tokens[1]


def test_decide_script_opened_on_a_label_only_gate_says_it_opens_on_its_label(tmp_path):
    done, said, calls = _decide(tmp_path, event="pull_request", action="opened", files=_MATCH, pattern="")
    assert (said["run"], calls) == ("false", ""), said
    assert said["why"] == "opened, and the gate has no paths:; it opens on its label needs-lab", said


def test_decide_script_opened_on_a_paths_only_gate_mentions_no_label(tmp_path):
    done, said, _ = _decide(tmp_path, event="pull_request", action="opened", files=_NO_MATCH, label="")
    assert said["run"] == "false", said
    assert said["why"] == "opened, and no changed path matches the gate's paths", said


def test_decide_script_a_failed_gh_fails_the_step(tmp_path):
    """A failed probe is not "nothing changed": a red `gh` is a red decide step, and no verdict is written."""
    done, said, _ = _decide(tmp_path, event="pull_request", action="opened", files=_MATCH, gh_rc=1)
    assert done.returncode != 0
    assert "run" not in said


def test_decide_script_a_label_only_gate_asks_no_files(tmp_path):
    """With no `paths:` the pattern is empty, and an empty ERE would match every file: no file is asked for."""
    done, said, calls = _decide(tmp_path, event="pull_request", action="opened", files=_MATCH, pattern="")
    assert (done.returncode, said["run"], calls) == (0, "false", "")


def test_decide_script_label_named_in_a_longer_label_does_not_count(tmp_path):
    done, said, _ = _decide(tmp_path, event="pull_request", action="synchronize",
                            labels=("needs-lab-later", "pre-needs-lab"), files=_NO_MATCH)
    assert said["run"] == "false", said


def test_gate_env_clashing_with_the_runner_kind_is_refused():
    with pytest.raises(ValueError, match=r"derived workflow 'ci-test-lab', job 'test-lab'.*"
                                         r"'self-hosted-debian' already sets `DELIVERY_DOCKER_BOOTSTRAP: 1`"):
        _lab_workflows(_lab_text(env='DELIVERY_DOCKER_BOOTSTRAP: "0"'))


def test_declared_key_switches_off_the_gate_file():
    _, files = _lab_workflows(_lab_text(tail="workflows:\n  ci-test-lab:\n    exception: the lab, by hand\n"))
    assert _LAB_PATH in files and not files[_LAB_PATH].derived
    assert files[".github/workflows/ci.yml"].derived
    ci = _lab_rendered(_lab_text(tail="workflows:\n  ci-test-lab:\n    exception: the lab, by hand\n"),
                       ".github/workflows/ci.yml")
    # the members are still out of ci.yml: the product's own gate file runs them
    assert "exec ./netctl.sh test unit" in ci and "exec ./netctl.sh test system" not in ci


def test_a_declared_ci_still_rules_on_the_members():
    """Carried from Task 3: with ci.yml the product's own, `gates` still runs, so a member's refusal is reached."""
    text = _lab_text(tail="workflows:\n  ci:\n    exception: our own\n").replace(
        "system: { command: ship, level: system, type: functional, unattended: true }", "system: { command: ship, level: system, type: functional, unattended: false }")
    with pytest.raises(ValueError, match=r"'test system' is a member of the gate of `test lab`.*unattended: false"):
        _lab_workflows(text)


def test_a_declared_ci_does_not_refuse_a_members_timeout():
    """A member's `timeout_minutes:` is read by the gate's file, so ci.yml being the product's own does not make it
    a key that shapes nothing."""
    _, files = _lab_workflows(_lab_text(system=", ci: { timeout_minutes: 30 }",
                                        tail="workflows:\n  ci:\n    exception: our own\n"))
    assert files[_LAB_PATH].derived


def test_gate_without_cadence_has_no_schedule():
    on = _lab_doc(_lab_text(more="timeout_minutes: 95"))[True]
    assert "schedule" not in on and "workflow_dispatch" in on


def test_gate_manual_cadence_has_no_schedule():
    on = _lab_doc(_lab_text(more="cadence: manual"))[True]
    assert "schedule" not in on and "workflow_dispatch" in on


def test_gate_cron_cadence_is_its_cron():
    on = _lab_doc(_lab_text(more='cadence: "0 4 * * 1"'))[True]
    assert on["schedule"] == [{"cron": "0 4 * * 1"}]


def test_gate_without_timeout_has_no_job_limit():
    assert "timeout-minutes" not in _lab_doc(_lab_text(more="cadence: nightly"))["jobs"]["test-lab"]


def test_the_empty_push_line_names_the_gate_file(capsys):
    text = _lab_text(tail="workflows:\n  release:\n    exception: by hand\n").replace(
        "      unit: { command: ship, level: unit, type: functional, unattended: true }\n", "").replace('command: "test unit"', 'command: "test system"')
    _, files = _lab_workflows(text)
    assert ".github/workflows/ci.yml" not in files and _LAB_PATH in files
    captured = capsys.readouterr()
    assert "ci-test-lab.yml" in captured.out + captured.err


def test_a_gate_label_with_an_expression_is_refused():
    with pytest.raises(ValueError, match=r"`ci: gate: label:` with a `\$\{\{` expression.*GitHub would evaluate it"):
        _loaded('ci: { gate: { label: "${{ github.actor }}" } }')


def test_a_gate_whose_members_all_run_after_all_is_refused():
    from simplon.tasks import cipipeline
    text = _lab_text().replace("depends_on: [down, up, seed, system, acceptance-dataplane, report]",
                               "depends_on: [report]")
    loaded = manifest.load(text, catalogue=catalogue.load())
    with pytest.raises(ValueError, match=r"the gate of `test lab` has no member that runs in order.*`test report`.*"
                                         r"ci-test-lab.yml would verify nothing"):
        cipipeline.gates(loaded)


@pytest.mark.parametrize("ci", ["workflows:\n  ci:\n    exception: our own\n", ""])
def test_a_member_variant_key_in_a_product_owned_gate_file_is_refused_naming_that_file(ci):
    tail = ci + ("" if ci else "workflows:\n") + "  ci-test-lab:\n    exception: the lab, by hand\n"
    with pytest.raises(ValueError) as refused:
        _lab_workflows(_lab_text(system=", ci: { timeout_minutes: 30 }", tail=tail))
    said = str(refused.value)
    assert "'test system' declares `ci: timeout_minutes:`" in said
    assert "the product's own ci-test-lab.yml" in said and "runs in ci.yml" not in said


def test_a_member_also_in_a_derived_gate_keeps_its_variant_key():
    """A member of a product-owned gate file that is also a member of a derived one: the derived file reads its
    `timeout_minutes:`, so the key shapes something and is not refused."""
    text = _lab_text(system=", ci: { timeout_minutes: 30 }",
                     tail="workflows:\n  ci-test-lab:\n    exception: the lab, by hand\n").replace(
        '      report: { command: "test:report" }\n',
        '      report: { command: "test:report" }\n'
        '      smoke: { depends_on: [system], help: "Smoke.", ci: { gate: { label: needs-smoke } } }\n')
    _, files = _lab_workflows(text)
    assert not files[_LAB_PATH].derived
    smoke = _lab_rendered(text, ".github/workflows/ci-test-smoke.yml")
    assert "exec ./netctl.sh test system" in smoke and "timeout-minutes: 30" in smoke


def test_an_after_all_deploy_member_tears_down_last_and_always():
    """A teardown is a Deploy member with `after_all: true`: it renders after the report with `if: always()`, so
    it runs after a red member too, and it prepares nothing. A leaf named twice in one plan runs once, so a
    pre-clean `down` and the final teardown are two commands."""
    text = _lab_text().replace(
        "      seed: { command: ship, unattended: true }\n",
        "      seed: { command: ship, unattended: true }\n"
        "      teardown: { command: ship, unattended: true, after_all: true }\n").replace(
        "depends_on: [down, up, seed, system, acceptance-dataplane, report]",
        "depends_on: [down, up, seed, system, acceptance-dataplane, report, teardown]")
    doc = _lab_doc(text)
    runs = [step["run"].removeprefix("exec ./netctl.sh ") for step in _gated_steps(doc) if "run" in step]
    assert runs[-3:] == ["test report", "deploy teardown", "support runner disk-cleanup"]
    teardown = _lab_step(doc, "deploy teardown")
    assert teardown["if"] == "${{ always() && steps.prepare_checkout.outcome == 'success' }}" and "id" not in teardown
    assert "teardown" not in _lab_step(doc, "test system")["if"]
    assert "teardown" not in _lab_rendered(text, ".github/workflows/ci.yml")


def _lab_with_env_param(name: str) -> str:
    """The lab, its `test system` member a body with a parameter that `ci: params:` binds to `$name`."""
    return (_lab_text()
            .replace('commands:\n', 'commands:\n  pick: { impl: "simplon.test_impls:target_and_mode", help: "Pick." }\n', 1)
            .replace("system: { command: ship, level: system, type: functional, unattended: true }",
                     f"system: {{ command: pick, level: system, type: functional, unattended: true, ci: {{ params: {{ target: {{ env: {name} }} }} }} }}"))


def test_a_gate_env_reaches_a_members_env_param():
    """si#863 final review: the gate's `env:` (si#861) is the gated job's, so a member's `ci: params:` may read
    it - `_parameters` asks per job, and the gate's names are that job's."""
    assert _lab_step(_lab_doc(_lab_with_env_param("NETCTL_MGMT_SUBNET")),
                     'test system -- "$NETCTL_MGMT_SUBNET"')


def test_a_members_env_param_the_gate_does_not_set_is_guarded_on_the_runner():
    """The other side of the same seam: a name neither the gate nor GitHub sets may still be set on the runner, so
    generation does not refuse it (si#1024); the line it writes stops the step where it is unset."""
    import yaml
    from simplon.tasks import workflowgen
    text = yaml.safe_load(_lab_rendered(_lab_with_env_param("NOPE")))
    runs = [str(step.get("run", "")) for job in text["jobs"].values() for step in job["steps"]]
    assert any(f'"${{NOPE?{workflowgen.UNSET_NOTE}}}"' in run for run in runs), runs


# --- si#1113: one command first (tolerated) and last ----------------------------------------------------------

_BRACKETED = "down: { command: ship, unattended: true, after_all: true, before_all: true }"


def _bracketed(text: str | None = None) -> str:
    return (text or _lab_text()).replace("down: { command: ship, unattended: true }", _BRACKETED)


def _gated_runs(doc: dict) -> list[str]:
    return [step["run"].removeprefix("exec ./netctl.sh ") for step in _gated_steps(doc)
            if str(step.get("run", "")).startswith("exec ./netctl.sh")]


def test_a_before_all_after_all_command_runs_first_tolerated_and_last_always():
    """netctl's lab.yml: `./netctl.sh down || true` before the build, and again `if: always()` at the end. One
    command; the first run's red is tolerated and said, the last one brackets the job after every other leaf."""
    doc = _lab_doc(_bracketed())
    steps = _gated_steps(doc)
    assert _gated_runs(doc) == ["support runner docker-preflight", "support runner disk-preflight", "support install",
                                "deploy down", "deploy up", "deploy seed", "test system", "test acceptance-dataplane",
                                "test report", "deploy down", "support runner disk-cleanup"]
    early, late = [step for step in steps if step.get("run") == "exec ./netctl.sh deploy down"]
    assert early["continue-on-error"] is True and "if" not in early
    said = steps[steps.index(early) + 1]
    assert said["if"] == f"steps.{early['id']}.outcome == 'failure'"
    assert "::warning" in said["run"] and said["env"] == {"WORDS": "deploy down"}
    assert late["if"] == "${{ always() && steps.prepare_checkout.outcome == 'success' }}"
    assert "id" not in late and "continue-on-error" not in late


def test_a_red_pre_clean_holds_no_member_and_a_red_member_still_reaches_the_teardown():
    """The two halves of si#1113's done-when, read off the conditions GitHub evaluates: no member waits for the
    pre-clean's step (its outcome is in no `if:`, and `continue-on-error` makes its conclusion success, which the
    first member's default `success()` reads), and the teardown is `always()`."""
    doc = _lab_doc(_bracketed())
    early = next(step for step in _gated_steps(doc) if step.get("continue-on-error") is True and "run" in step
                 and "deploy down" in step["run"])
    members = [step for step in _gated_steps(doc) if step.get("run", "").startswith("exec ./netctl.sh ")
               and step is not early and not step.get("continue-on-error")]
    assert all(early["id"] not in str(step.get("if", "")) for step in members)
    # the Deploy members still prepare: the verifying members wait for up and seed, not for the pre-clean
    assert "steps.leaf_deploy_up.outcome == 'success'" in _lab_step(doc, "test system")["if"]
    assert [step["if"] for step in members if step["run"].endswith("deploy down")] == [
        "${{ always() && steps.prepare_checkout.outcome == 'success' }}"]


def test_before_all_alone_runs_first_only():
    doc = _lab_doc(_lab_text().replace("down: { command: ship, unattended: true }",
                                       "down: { command: ship, unattended: true, before_all: true }"))
    assert _gated_runs(doc).count("deploy down") == 1
    assert _gated_runs(doc)[3] == "deploy down"
    assert next(step for step in _gated_steps(doc) if step.get("run") == "exec ./netctl.sh deploy down")[
        "continue-on-error"] is True


def test_before_all_reads_false_when_unwritten_and_the_file_is_as_before():
    from simplon.model.work import Task
    loaded = manifest.load(_lab_text(), catalogue=catalogue.load(), manifest_path="netctl.yaml")
    down = loaded.tasks["deploy"]["down"]
    assert isinstance(down, Task) and down.before_all is False
    assert _lab_rendered() == _GOLDEN.read_text(encoding="utf-8")


@pytest.mark.parametrize("value", ['"false"', "1", "yes please"])
def test_a_before_all_that_is_no_boolean_is_refused(value):
    with pytest.raises(ValueError, match=r"'before_all' is true or false, got"):
        manifest.load(_lab_text().replace("down: { command: ship, unattended: true }",
                                          f"down: {{ command: ship, unattended: true, before_all: {value} }}"),
                      catalogue=catalogue.load(), manifest_path="netctl.yaml")


def test_a_before_all_consumer_of_a_run_artifact_is_refused_naming_both():
    """It would run before its producer and fail on the missing file - tolerated, so nothing would say so."""
    text = (_lab_text()
            .replace('commands:\n', 'commands:\n'
                     '  take: { impl: "simplon.test_impls:nullary", help: "Take.", input: { source: { accepts: directory } } }\n'
                     '  make: { impl: "simplon.test_impls:nullary", help: "Make.", output: { target: { accepts: directory } } }\n', 1)
            .replace("runner:", "artifacts:\n  bundle: { kind: directory, path: build/bundle }\nrunner:", 1)
            .replace("down: { command: ship, unattended: true }",
                     "down: { command: take, unattended: true, before_all: true, consumes: { source: bundle } }")
            .replace("up: { command: ship, unattended: true }",
                     "up: { command: make, unattended: true, produces: { target: bundle } }")
            .replace("depends_on: [down, up, seed,", "depends_on: [up, down, seed,"))
    with pytest.raises(ValueError, match=r"'deploy down' consumes 'bundle', which 'deploy up' produces, and "
                                         r"'deploy down' runs ahead of all the other leaves \(`before_all`\)"):
        _lab_workflows(text)
    _lab_workflows(text.replace("before_all: true, ", ""))


def test_the_first_leaf_waits_for_a_before_all_producer_whose_red_is_tolerated():
    """Review of si#1113: `continue-on-error` makes the producer's conclusion success, so the first leaf's default
    `success()` would run it on a missing file; it reads the producer's outcome instead."""
    text = (_lab_text()
            .replace('commands:\n', 'commands:\n'
                     '  take: { impl: "simplon.test_impls:nullary", help: "Take.", input: { source: { accepts: directory } } }\n'
                     '  make: { impl: "simplon.test_impls:nullary", help: "Make.", output: { target: { accepts: directory } } }\n', 1)
            .replace("runner:", "artifacts:\n  bundle: { kind: directory, path: build/bundle }\nrunner:", 1)
            .replace("down: { command: ship, unattended: true }",
                     "down: { command: make, unattended: true, before_all: true, produces: { target: bundle } }")
            .replace("system: { command: ship, level: system, type: functional, unattended: true }",
                     "system: { command: take, level: system, type: functional, unattended: true, consumes: { source: bundle } }")
            .replace("depends_on: [down, up, seed, system,", "depends_on: [down, system, up, seed,"))
    doc = _lab_doc(text)
    early = next(step for step in _gated_steps(doc) if step.get("continue-on-error") is True and "run" in step)
    assert f"steps.{early['id']}.outcome == 'success'" in _lab_step(doc, "test system")["if"]


# --- si#1248: an advisory leaf runs where it stands, reported and never deciding ------------------------------

def _advisory(text: str | None = None, words: str = "acceptance-dataplane") -> str:
    return (text or _lab_text()).replace(f"{words}: {{ command: ship, level: acceptance, type: functional, unattended: true }}",
                                         f"{words}: {{ command: ship, level: acceptance, type: functional, unattended: true, advisory: true }}")


def test_an_advisory_leaf_runs_where_it_stands_tolerated_and_its_outcome_is_said_always():
    doc = _lab_doc(_advisory())
    steps = _gated_steps(doc)
    assert _gated_runs(doc) == _gated_runs(_lab_doc())  # in its place, nothing moved
    leaf = _lab_step(doc, "test acceptance-dataplane")
    assert leaf["continue-on-error"] is True and leaf["id"] == "leaf_test_acceptance_dataplane"
    assert leaf["if"] == _lab_step(_lab_doc(), "test acceptance-dataplane")["if"]  # it waits as it did
    said = steps[steps.index(leaf) + 1]
    assert said["if"] == "always()" and said["shell"] == "bash"
    assert said["env"] == {"WORDS": "test acceptance-dataplane",
                           "OUTCOME": "${{ steps.leaf_test_acceptance_dataplane.outcome }}"}
    assert all("continue-on-error" not in step for step in steps
               if step is not leaf and str(step.get("run", "")).startswith("exec ./netctl.sh")
               and "disk-cleanup" not in step["run"])  # the cleanup's own tolerance is si#1194's


def test_no_member_waits_for_an_advisory_leaf_in_a_stop_on_failure_aggregate():
    """si#1013 binds each member of a `stop_on_failure` aggregate to the member before it. An advisory member waits
    as any member does, and the one after it waits for the nearest member that decides, never for the advisory one:
    its red is tolerated, so waiting for its success would make it decide after all."""
    stopping = (_lab_text().replace('        help: "Lab."\n', '        help: "Lab."\n        stop_on_failure: true\n')
                .replace("      report: { command: \"test:report\" }\n",
                         "      later: { command: ship, level: system, type: functional, unattended: true }\n      report: { command: \"test:report\" }\n")
                .replace("acceptance-dataplane, report]", "acceptance-dataplane, later, report]"))
    doc = _lab_doc(_advisory(stopping))
    assert "steps.leaf_test_system.outcome == 'success'" in _lab_step(doc, "test acceptance-dataplane")["if"]
    after = str(_lab_step(doc, "test later")["if"])
    assert "steps.leaf_test_system.outcome == 'success'" in after and "leaf_test_acceptance_dataplane.outcome" not in after
    plain = str(_lab_step(_lab_doc(stopping), "test later")["if"])
    assert "steps.leaf_test_acceptance_dataplane.outcome == 'success'" in plain


def test_advisory_reads_false_when_unwritten_and_the_file_is_as_before():
    from simplon.model.work import Task
    loaded = manifest.load(_lab_text(), catalogue=catalogue.load(), manifest_path="netctl.yaml")
    leaf = loaded.tasks["test"]["acceptance-dataplane"]
    assert isinstance(leaf, Task) and leaf.advisory is False
    assert _lab_rendered() == _GOLDEN.read_text(encoding="utf-8")


@pytest.mark.parametrize("value", ['"false"', "1", "yes please"])
def test_an_advisory_that_is_no_boolean_is_refused(value):
    with pytest.raises(ValueError, match=r"'advisory' is true or false, got"):
        manifest.load(_lab_text().replace("seed: { command: ship, unattended: true }",
                                          f"seed: {{ command: ship, unattended: true, advisory: {value} }}"),
                      catalogue=catalogue.load(), manifest_path="netctl.yaml")


def test_advisory_beside_before_all_is_refused():
    with pytest.raises(ValueError, match=r"task 'deploy.down': advisory and before_all together"):
        manifest.load(_lab_text().replace("down: { command: ship, unattended: true }",
                                          "down: { command: ship, unattended: true, before_all: true, advisory: true }"),
                      catalogue=catalogue.load(), manifest_path="netctl.yaml")


def test_advisory_on_an_aggregate_is_refused_as_it_makes_nothing_advisory():
    with pytest.raises(ValueError, match=r"task 'test.lab': advisory applies to a leaf"):
        manifest.load(_lab_text().replace('        help: "Lab."\n', '        help: "Lab."\n        advisory: true\n'),
                      catalogue=catalogue.load(), manifest_path="netctl.yaml")


def test_an_advisory_deploy_is_refused_as_every_later_leaf_depends_on_it():
    """Review of si#1248: a Deploy prepares its job - every later leaf waits for its step's success - so a tolerated
    red deploy would skip every deciding leaf after it and leave the job green. The approved rule, a command that
    decides may not depend on an advisory one, reaches the deploy too."""
    with pytest.raises(ValueError, match=r"task 'deploy up' is a deploy, and every later leaf of its job waits "
                                         r"for it: `advisory` there"):
        manifest.load(_lab_text().replace("up: { command: ship, unattended: true }",
                                          "up: { command: ship, unattended: true, advisory: true }"),
                      catalogue=catalogue.load(), manifest_path="netctl.yaml")


def _produced_by_advisory(consumer: str) -> str:
    return (_lab_text()
            .replace('commands:\n', 'commands:\n'
                     '  take: { impl: "simplon.test_impls:nullary", help: "Take.", input: { source: { accepts: directory } } }\n'
                     '  make: { impl: "simplon.test_impls:nullary", help: "Make.", output: { target: { accepts: directory } } }\n', 1)
            .replace("runner:", "artifacts:\n  bundle: { kind: directory, path: build/bundle }\nrunner:", 1)
            .replace("system: { command: ship, level: system, type: functional, unattended: true }",
                     "system: { command: make, level: system, type: functional, unattended: true, advisory: true, produces: { target: bundle } }")
            .replace("acceptance-dataplane: { command: ship, level: acceptance, type: functional, unattended: true }",
                     f"acceptance-dataplane: {{ command: take, level: acceptance, type: functional, unattended: true{consumer}, consumes: {{ source: bundle }} }}"))


def test_a_leaf_that_decides_may_not_consume_what_an_advisory_leaf_produces():
    with pytest.raises(ValueError, match=r"task 'test acceptance-dataplane' consumes 'bundle', which 'test system' "
                                         r"produces, and 'test system' is `advisory`"):
        manifest.load(_produced_by_advisory(""), catalogue=catalogue.load(), manifest_path="netctl.yaml")
    manifest.load(_produced_by_advisory(", advisory: true"), catalogue=catalogue.load(), manifest_path="netctl.yaml")


@pytest.mark.skipif(shutil.which("bash") is None, reason="the step's script is bash, as on every runner")
@pytest.mark.parametrize(("outcome", "said", "warned"), [
    ("success", "passed", False),
    ("failure", "failed (tolerated)", True),
    ("skipped", "did not run (its step was skipped)", True),
    ("cancelled", "did not run (its step was cancelled)", True),
    ("", "did not run (its step was never started)", True)])
def test_the_step_after_an_advisory_leaf_says_each_outcome_and_never_says_did_not_run_as_passed(tmp_path, outcome,
                                                                                               said, warned):
    """The script, run by bash with the outcome GitHub would hand it: three answers, and the two that are not green
    are annotations as well as summary lines."""
    from simplon.tasks import cipipeline
    summary = tmp_path / "summary.md"
    done = subprocess.run(["bash", "-c", cipipeline.ADVISORY_SCRIPT], capture_output=True, text=True, check=True,
                          env={"PATH": os.environ["PATH"], "WORDS": "test acceptance", "OUTCOME": outcome,
                               "GITHUB_STEP_SUMMARY": str(summary)})
    assert f"test acceptance (advisory): {said}" in done.stdout
    assert ("::warning" in done.stdout) is warned
    assert f"### `test acceptance` (advisory): {said}" in summary.read_text(encoding="utf-8")


# --- si#1114: a gate's report upload carries the junit, the failure list and the logs --------------------------

def _evidenced(failures: bool = True, logs: bool = True) -> str:
    text = _lab_text().replace(
        '    - { name: unit, command: "test unit", results: clear }',
        '    - { name: unit, command: "test unit", results: clear, results_from: build/test-results/ }\n'
        '    - { name: system, suite: tests/system, junit: junit.xml }\n'
        '    - { name: dataplane, level: system, type: functional, suite: tests/acceptance, junit: junit-dataplane.xml }')
    if logs:
        text = text.replace("  reports: tests/reports\n", "  reports: tests/reports\n  logs: tests/reports/logs\n")
    if failures:
        text = (text.replace('      report: { command: "test:report" }',
                             '      report: { command: "test:report" }\n      failures: { command: "test:failures" }')
                .replace("acceptance-dataplane, report]", "acceptance-dataplane, report, failures]"))
    return text


def _uploads(doc: dict, job: str = "test-lab") -> list[dict]:
    return [step for step in doc["jobs"][job]["steps"] if str(step.get("uses", "")).startswith(
        "actions/upload-artifact")]


def _upload(doc: dict, job: str = "test-lab") -> dict:
    """The evidence upload of a gate's file, the last one; ci.yml's only one."""
    return _uploads(doc, job)[-1]


def test_a_gates_upload_carries_every_path_the_manifest_names():
    upload = _upload(_lab_doc(_evidenced()))
    assert upload["with"]["path"].splitlines() == [
        "tests/reports/junit.xml", "tests/reports/junit-dataplane.xml",
        "build/test-results/*.xml",
        # si#1165: each JUnit report's second witness, so a report read in another job is not NO VERDICT
        "tests/reports/gate-verdict-unit.json", "tests/reports/gate-verdict-system.json",
        "tests/reports/gate-verdict-dataplane.json",
        "tests/reports/failures.txt", "tests/reports/logs/"]


def test_the_failure_list_is_archived_where_the_job_writes_it_and_the_logs_where_the_manifest_names_them():
    paths = _upload(_lab_doc(_evidenced(failures=False, logs=False)))["with"]["path"].splitlines()
    assert "tests/reports/failures.txt" not in paths and not any("logs" in path for path in paths)


def test_the_html_stays_required_on_its_own_and_an_upload_that_fails_is_said():
    """si#1402, the maintainer 2026-12-27, instead of si#1114's red: nobody but a person reads these two. Review of #1179: one upload with the junit beside the HTML would go green on a run that rendered no report, so
    the HTML keeps its own upload, `if-no-files-found: error`, exactly as before; the evidence is a second one."""
    html, evidence = _uploads(_lab_doc(_evidenced()))[-2:]
    assert html["with"] == {"name": "allure-report-test-lab", "path": "tests/reports/*.html",
                            "if-no-files-found": "error", "retention-days": 90}
    assert evidence["with"]["name"] == "allure-report-test-lab-evidence"
    assert "tests/reports/*.html" not in evidence["with"]["path"].splitlines()
    for upload in (html, evidence):
        assert upload["continue-on-error"] is True and upload["if"] == "always()"


def test_the_ci_yml_upload_stays_the_html_alone():
    """Only a gate's file carries the rest; ci.yml's archive is as it was (every reachable manifest measured byte-
    identical)."""
    import yaml
    text = _evidenced().replace("      unit: { command: ship, level: unit, type: functional, unattended: true }",
                                '      unit: { command: ship, level: unit, type: functional, unattended: true }\n'
                                '      main-report: { command: "test:report" }')
    ci = yaml.safe_load(_lab_rendered(text, ".github/workflows/ci.yml"))
    assert _upload(ci, "ci")["with"]["path"] == "tests/reports/*.html"


def test_the_logs_dir_is_read_and_is_a_test_output():
    from simplon.tasks import testrun
    import yaml
    cfg = testrun.declared(yaml.safe_load(_evidenced()))
    assert cfg.logs == "tests/reports/logs"
    assert "tests/reports/logs" in cfg.outputs
    assert testrun.declared(yaml.safe_load(_lab_text())).logs == ""


# --- si#1279: each test phase of a lab publishes its results as it finishes ------------------------------------

_PHASE_GATES = ('''    - { name: system, level: system, type: functional, suite: tests/system, junit: junit.xml }
    - { name: acceptance-dataplane, level: acceptance, type: functional, suite: tests/acceptance, junit: junit-dataplane.xml }
    - { name: acceptance-ui, level: acceptance, type: functional, impl: "simplon.test_impls:nullary"%s }
''')


def _phased(text: str = "", ui: str = "", ui_task: str = "ship") -> str:
    """The lab of `_LAB` as netctl has it: two pytest gates run by `test:suite`, and `acceptance-ui`, a gate with a
    body of its own (`ui`: more keys of that gate; `ui_task`: the task its command runs)."""
    text = text or _lab_text()
    for old, new in (
            ('    - { name: unit, command: "test unit", results: clear }\n',
             '    - { name: unit, command: "test unit", results: clear }\n' + _PHASE_GATES % ui),
            ("      system: { command: ship, level: system, type: functional, unattended: true",
             '      system: { command: "test:suite", type: functional, with: { name: system }, unattended: true'),
            ("      acceptance-dataplane: { command: ship, level: acceptance, type: functional, unattended: true }\n",
             '      acceptance-dataplane: { command: "test:suite", type: functional, with: { name: acceptance-dataplane }, unattended: true }\n'
             '      acceptance-ui: { command: "%s", level: acceptance, type: functional, unattended: true }\n' % ui_task),
            ("system, acceptance-dataplane, report]", "system, acceptance-dataplane, acceptance-ui, report]")):
        assert text.count(old) == 1, old
        text = text.replace(old, new)
    return text


def _phase_uploads(doc: dict, job: str = "test-lab") -> dict[str, dict]:
    """Each phase's upload, by the command line of the step right before it."""
    from simplon.tasks import workflowgen
    steps = doc["jobs"][job]["steps"]
    named = workflowgen.PHASE_UPLOAD_NAME.format(words="")
    return {before["run"].removeprefix("exec ./netctl.sh "): step for before, step in zip(steps, steps[1:])
            if str(step.get("name", "")).startswith(named)}


@pytest.mark.parametrize("text", [_lab_text, lambda: _nightly_text()], ids=["gate", "scheduled"])
def test_each_phase_of_a_lab_uploads_its_own_results_right_after_its_step(text):
    # act
    uploads = _phase_uploads(_lab_doc(_phased(text(), ui=", results_from: ui/reports/")))
    # assert
    assert {words: (step["with"]["name"], step["with"]["path"].splitlines()) for words, step in uploads.items()} == {
        "test system": ("allure-report-test-lab-test-system",
                        ["tests/reports/junit.xml", "tests/reports/gate-verdict-system.json"]),
        "test acceptance-dataplane": ("allure-report-test-lab-test-acceptance-dataplane", [
            "tests/reports/junit-dataplane.xml", "tests/reports/gate-verdict-acceptance-dataplane.json"]),
        "test acceptance-ui": ("allure-report-test-lab-test-acceptance-ui",
                               ["ui/reports/*.xml", "tests/reports/gate-verdict-acceptance-ui.json"])}


def test_a_phases_upload_runs_whatever_the_phase_said_and_names_the_phase_that_left_nothing():
    """`warn`, not `error`: a green phase that left no file stays green, and the warning stands at a step named after
    the phase. Not `ignore`, which would say nothing. A phase that was skipped has no results of its own."""
    doc = _lab_doc(_phased())
    uploads = _phase_uploads(doc)
    assert uploads
    for words, step in uploads.items():
        phase = _lab_step(doc, words)["id"]
        assert step["if"] == "${{ always() && steps.%s.outcome != 'skipped' }}" % phase
        assert step["with"]["if-no-files-found"] == "warn"
        assert step["name"] == f"Publish the results of {words}"


def test_a_failed_early_upload_decides_nothing_and_is_said(tmp_path):
    """Red, it would skip a later Deploy, which waits for `success()`, and every member behind that Deploy. The step
    that says it needs `always()` itself: a red phase would hide its own lost upload."""
    # arrange: a Deploy after the first phase
    doc = _lab_doc(_phased().replace("[down, up, seed, system,", "[down, up, system, seed,"))
    steps = doc["jobs"]["test-lab"]["steps"]
    upload = _phase_uploads(doc)["test system"]
    said = steps[steps.index(upload) + 1]
    # assert
    assert upload["continue-on-error"] is True
    assert said["if"] == "${{ always() && steps.%s.outcome == 'failure' }}" % upload["id"]
    summary = tmp_path / "summary"
    done = subprocess.run(["bash", "-e", "-c", said["run"]], capture_output=True, text=True,
                          env={**os.environ, **said["env"], "GITHUB_STEP_SUMMARY": str(summary)})
    assert done.returncode == 0 and done.stdout.startswith("::warning title=The results of test system were not")
    assert "`test system`" in summary.read_text(encoding="utf-8")
    ids = [step["id"] for step in steps if "id" in step]
    assert len(ids) == len(set(ids))


def test_the_uploads_at_the_end_of_the_job_stay_and_no_name_is_taken_twice():
    # act: upload-artifact@v4 refuses a second artifact of one name in a run
    names = [step["with"]["name"] for step in _uploads(_lab_doc(_phased()))]
    # assert
    assert names[-2:] == ["allure-report-test-lab", "allure-report-test-lab-evidence"]
    assert len(names) == len(set(names)) == 4


def _phases_said(text: str, path: str = _LAB_PATH) -> str:
    """The job's comment as one line."""
    return " ".join(_lab_rendered(text, path).replace("# ", " ").split())


def test_a_phase_whose_gate_names_no_file_is_said_in_the_job_rather_than_uploaded_as_nothing():
    """netctl's `test acceptance-ui` today: its own body, so no gate record, and no `results_from:`."""
    assert "test acceptance-ui" not in _phase_uploads(_lab_doc(_phased()))
    assert ("right after its step, nothing is uploaded of `test acceptance-ui`: its suite names no file it leaves"
            in _phases_said(_phased()))
    # `test:suite` leaves the record of any gate it runs, so there the phase has a file
    ran = _phase_uploads(_lab_doc(_phased(ui_task="test:suite")))
    assert ran["test acceptance-ui"]["with"]["path"].splitlines() == ["tests/reports/gate-verdict-acceptance-ui.json"]


def test_the_comment_says_what_is_uploaded_early_and_names_the_uploads_at_the_end_only_where_the_job_has_them():
    early = "the results of `test system`, `test acceptance-dataplane` are uploaded right after the step that made them"
    assert early in _phases_said(_phased()) and "The uploads at the end stay." in _phases_said(_phased())
    unnamed = _phased().replace("acceptance-ui, report]", "acceptance-ui]")
    assert "The uploads at the end stay." in _phases_said(unnamed)     # si#450: the file reports its tests all the same
    without = unnamed.replace('report: { command: "test:report" }', 'report: { command: "test:report", ci: { skip: "read elsewhere" } }')
    assert early in _phases_said(without) and "The uploads at the end stay." not in _phases_said(without)


@pytest.mark.parametrize("change", [
    lambda text: text.replace("junit: junit-dataplane.xml", "junit: junit.xml"),
    lambda text: text.replace("junit: junit-dataplane.xml", "junit: ./junit.xml"),
    lambda text: text.replace("junit: junit-dataplane.xml", "junit: j2.xml, results_from: tests/reports/"),
], ids=["same-junit", "spelt-otherwise", "results_from-over-the-junit"])
def test_a_file_two_phases_may_write_is_uploaded_as_neithers(change):
    """A gate whose preamble is red leaves the earlier gate's junit where it was; under its own name that would be
    another phase's verdict. Its record is its own: `test:suite` clears it first."""
    # act
    uploads = _phase_uploads(_lab_doc(change(_phased())))
    # assert
    assert uploads["test system"]["with"]["path"].splitlines() == ["tests/reports/gate-verdict-system.json"]
    assert "tests/reports/junit.xml" not in uploads["test acceptance-dataplane"]["with"]["path"]
    assert "gate-verdict-acceptance-dataplane.json" in uploads["test acceptance-dataplane"]["with"]["path"]
    said = _phases_said(change(_phased()))
    assert "right after its step, only part of the results is uploaded of `test system`" in said
    assert "another test member of this job may write `tests/reports/junit.xml` too" in said


def test_a_record_a_body_of_its_own_may_not_have_written_is_shared_like_any_file():
    # arrange: `test acceptance-ui` is a body of its own for the gate `test:suite` also runs as `acceptance-dataplane`
    text = _phased(ui=", results_from: ui").replace("with: { name: acceptance-dataplane }", "with: { name: acceptance-ui }")
    uploads = _phase_uploads(_lab_doc(text))
    # assert: only the one that clears the record has it
    assert "test acceptance-ui" not in uploads
    assert uploads["test acceptance-dataplane"]["with"]["path"].splitlines() == [
        "tests/reports/gate-verdict-acceptance-ui.json"]


def test_accept_beside_a_phase_leaves_that_phase_its_record_alone():
    # arrange: one recognised phase, and `test:accept`, which runs every gate in one step
    text = _phased(ui_task="test:accept").replace("system, acceptance-dataplane, acceptance-ui, report]",
                                                  "system, acceptance-ui, report]")
    # act
    uploads = _phase_uploads(_lab_doc(text))
    # assert
    assert {words: step["with"]["path"].splitlines() for words, step in uploads.items()} == {
        "test system": ["tests/reports/gate-verdict-system.json"]}
    assert "right after its step, nothing is uploaded of `test acceptance-ui`: it runs every suite in one step" in (
        _phases_said(text))


def test_one_phase_before_a_test_that_is_no_gate_uploads_and_that_test_is_named():
    """The ticket's own case: a finished phase, and a later test that runs into the job's limit."""
    text = _phased().replace("name: acceptance-ui, level: acceptance, type: functional, impl", "name: acceptance-web, level: acceptance, type: functional, impl").replace(
        "system, acceptance-dataplane, acceptance-ui, report]", "system, acceptance-ui, report]")
    assert list(_phase_uploads(_lab_doc(text))) == ["test system"]
    assert "right after its step, nothing is uploaded of `test acceptance-ui`: no suite of `suites:`" in (
        _phases_said(text))


def test_the_comment_gives_one_reason_once_with_every_member_it_holds_for():
    """netctl's `test all` has eight tests that are no gate; a paragraph each would hide the one that is one."""
    said = _phases_said(_phased().replace("name: system, level", "name: system-x, level").replace(
        "with: { name: system }", "with: { name: system-x }").replace('command: "test:suite", type: functional, with: { name: system-x }',
                                                                      "command: ship, level: system, type: functional").replace(
        "      acceptance-ui: {", "      lint: { command: ship, level: system, type: functional, unattended: true }\n      acceptance-ui: {").replace(
        "acceptance-ui, report]", "acceptance-ui, lint, report]"))
    assert "nothing is uploaded of `test system`, `test lint`: no suite of `suites:`" in said
    assert said.count("no suite of `suites:`") == 1
    assert "nothing is uploaded of `test acceptance-ui`: its suite names no file it leaves" in said


@pytest.mark.parametrize("flags", ["before_all: true", "before_all: true, after_all: true"])
def test_a_before_all_phase_uploads_once_after_its_first_run(flags):
    # act
    doc = _lab_doc(_phased().replace("with: { name: system }, unattended: true",
                                     "with: { name: system }, unattended: true, " + flags))
    # assert: after the step that says its tolerated red
    steps = doc["jobs"]["test-lab"]["steps"]
    names = [step.get("name") for step in steps]
    at = names.index("Publish the results of test system")
    assert names.count("Publish the results of test system") == 1
    assert steps[at - 2]["run"] == "exec ./netctl.sh test system"
    assert steps[at - 2]["id"] in steps[at]["if"]


def test_an_artifact_name_holds_no_character_the_upload_refuses_and_stays_unique():
    from simplon.tasks import cipipeline
    names = cipipeline._artifact_names("r", ["test a:b", "test a/b", "test A-b", 'x\\<>|*?"y', "evidence"])
    assert list(names.values()) == ["r-test-a-b", "r-test-a-b-2", "r-test-A-b-3", "r-x-------y", "r-evidence-2"]
    # and in the file
    text = _phased(ui=", results_from: ui").replace("      acceptance-ui: {", '      "acceptance:ui": {').replace(
        "acceptance-ui, report]", '"acceptance:ui", report]').replace("name: acceptance-ui", 'name: "acceptance:ui"')
    assert _phase_uploads(_lab_doc(text))["test acceptance:ui"]["with"]["name"] == (
        "allure-report-test-lab-test-acceptance-ui")


def test_a_command_gates_own_command_is_its_phase():
    # arrange: the gate is named otherwise than the command it runs
    text = _phased().replace('name: acceptance-ui, level: acceptance, type: functional, impl: "simplon.test_impls:nullary"',
                             'name: ui, command: "test acceptance-ui", results_from: ui/reports')
    # act / assert
    assert _phase_uploads(_lab_doc(text))["test acceptance-ui"]["with"]["path"].splitlines() == [
        "ui/reports/*.xml", "tests/reports/gate-verdict-ui.json"]


def test_a_lab_with_one_phase_uploads_at_the_end_alone():
    text = _phased().replace("system, acceptance-dataplane, acceptance-ui, report]", "system, report]")
    assert _phase_uploads(_lab_doc(text)) == {}
    assert "si#1279" not in _lab_rendered(text)


def test_a_matrix_cell_uploads_nothing_per_phase():
    """Its cells would each upload under one name, which `upload-artifact` refuses."""
    # arrange: the two phases as a chain in platform cells
    text = (_phased(_lab_text(more="cadence: nightly\n          platforms: [linux-x64, linux-arm64]")
                    .replace("          gate: { %s }\n" % _LAB_GATE, "")
                    .replace("          env: { NETCTL_MGMT_SUBNET: 10.128.0.0/24 }\n", "")).replace("depends_on: [down, up, seed, system, acceptance-dataplane, acceptance-ui, report]",
                                          "depends_on: [system, acceptance-dataplane]"))
    # act
    _, files = _lab_workflows(text)
    docs = {path: _lab_rendered(text, path) for path in files}
    # assert
    assert any("matrix.platform" in body or "matrix:" in body for body in docs.values())
    assert not any("Publish the results of" in body or "si#1279" in body for body in docs.values())


def test_ci_yml_and_the_cadence_file_beside_it():
    """The same two phases outside an aggregate: in ci.yml nothing is uploaded per phase, in ci-nightly.yml it is."""
    import yaml
    loose = _phased().replace("depends_on: [down, up, seed, system, acceptance-dataplane, acceptance-ui, report]",
                              "depends_on: [down, up, seed, unit, report]")
    ci = yaml.safe_load(_lab_rendered(loose, ".github/workflows/ci.yml"))
    runs = [step.get("run") for step in ci["jobs"]["ci"]["steps"]]
    assert "exec ./netctl.sh test system" in runs and "exec ./netctl.sh test acceptance-dataplane" in runs
    assert _phase_uploads(ci, "ci") == {}
    nightly = loose
    for gate in ("system", "acceptance-dataplane"):
        nightly = nightly.replace("with: { name: %s }, unattended: true }" % gate,
                                  "with: { name: %s }, unattended: true, ci: { cadence: nightly } }" % gate)
    doc = yaml.safe_load(_lab_rendered(nightly, ".github/workflows/ci-nightly.yml"))
    assert [step["with"]["name"] for step in _phase_uploads(doc, "ci").values()] == [
        "allure-report-test-system", "allure-report-test-acceptance-dataplane"]


# --- si#1324: and the logs, collected after each of them -------------------------------------------------------

def _logged(text: str = "", place: str = "{ command: ship, unattended: true, after_all: true }",
            command: str = "test collect-logs") -> str:
    """`_phased` with netctl's `collect-logs`, a member of the lab that runs after all the others."""
    text = text or _phased()
    for old, new in (("  reports: tests/reports\n",
                      f"  reports: tests/reports\n  logs: tests/reports/logs\n  logs_command: {command}\n"),
                     ("      acceptance-ui: {", f"      collect-logs: {place}\n      acceptance-ui: {{"),
                     ("acceptance-ui, report]", "acceptance-ui, report, collect-logs]")):
        assert text.count(old) == 1, old
        text = text.replace(old, new)
    return text


def _after(doc: dict, words: str) -> list[dict]:
    """The kernel's steps between the step of `words` and the next member's."""
    steps = doc["jobs"]["test-lab"]["steps"]
    at = next(i for i, step in enumerate(steps) if step.get("run") == f"exec ./netctl.sh {words}") + 1
    out = []
    for step in steps[at:]:
        run = step.get("run", "")
        if run.startswith("exec ./netctl.sh") and run != "exec ./netctl.sh test collect-logs":
            break
        out.append(step)
    return out


def test_each_phases_logs_are_collected_and_then_uploaded_behind_its_results():
    # act
    doc = _lab_doc(_logged())
    # assert: the results first, so a collection that hangs cannot cost them
    phase = _lab_step(doc, "test system")["id"]
    results, _, collect, upload, _ = _after(doc, "test system")
    assert results["name"] == "Publish the results of test system"
    assert collect["run"] == "exec ./netctl.sh test collect-logs"
    assert upload["with"]["name"] == "allure-report-test-lab-test-system-logs"
    assert upload["with"]["path"].splitlines() == ["tests/reports/logs/"]
    for step in (collect, upload):
        assert step["if"].startswith("${{ always() && steps.%s.outcome != 'skipped'" % phase)
        assert step["continue-on-error"] is True
    assert collect["timeout-minutes"] == 5
    ids = [step["id"] for step in doc["jobs"]["test-lab"]["steps"] if "id" in step]
    assert len(ids) == len(set(ids)) and not any("-" in ident for ident in ids)
    # and the names stay unique in the run, the end's among them
    names = [step["with"]["name"] for step in _uploads(doc)]
    assert len(names) == len(set(names)) == 7 and names[-1] == "allure-report-test-lab-evidence"


def test_a_phase_that_names_no_file_has_its_logs_all_the_same():
    """netctl's `test acceptance-ui` today: its own body, and no `results_from:`."""
    names = [step.get("name") for step in _after(_lab_doc(_logged()), "test acceptance-ui")]
    assert "Publish the logs up to the end of test acceptance-ui" in names
    assert "Publish the results of test acceptance-ui" not in names


def test_the_command_still_runs_where_the_aggregate_places_it():
    runs = [step for step in _gated_steps(_lab_doc(_logged())) if step.get("run") == "exec ./netctl.sh test collect-logs"]
    assert len(runs) == 4 and "continue-on-error" not in runs[-1]
    assert runs[-1]["if"] == "${{ always() && steps.prepare_checkout.outcome == 'success' }}"


def test_a_collection_between_the_phases_has_the_commands_own_environment_and_limit():
    """What it reads, a secret to redact by included, is what the same command has at the end."""
    doc = _lab_doc(_logged(place='{ command: ship, unattended: true, after_all: true, '
                                 'ci: { timeout_minutes: 9, env: { LAB: one } } }'))
    collects = [step for step in _gated_steps(doc) if step.get("run") == "exec ./netctl.sh test collect-logs"]
    assert [(step["env"], step["timeout-minutes"]) for step in collects] == [({"LAB": "one"}, 9)] * 4


@pytest.mark.parametrize("collected, uploaded", [("failure", "success"), ("success", "failure")])
def test_logs_that_are_not_complete_are_said(tmp_path, collected, uploaded):
    # arrange
    said = _after(_lab_doc(_logged()), "test system")[-1]
    summary = tmp_path / "summary"
    # act
    done = subprocess.run(["bash", "-e", "-c", said["run"]], capture_output=True, text=True, env={
        **os.environ, "WORDS": said["env"]["WORDS"], "COLLECTED": collected, "UPLOADED": uploaded,
        "GITHUB_STEP_SUMMARY": str(summary)})
    # assert
    collect, upload = (step["id"] for step in _after(_lab_doc(_logged()), "test system")[2:4])
    assert said["if"] == ("${{ always() && (steps.%s.outcome == 'failure' || steps.%s.outcome == 'failure') }}"
                          % (collect, upload))
    assert done.returncode == 0 and done.stdout.startswith("::warning title=The logs of test system are not complete::")
    assert f"Collecting: {collected}, uploading: {uploaded}." in done.stdout
    assert "`test system`" in summary.read_text(encoding="utf-8")


def test_the_job_says_where_the_logs_come_from_and_where_they_do_not():
    assert "after each test member that was not skipped, `test collect-logs` runs as well" in _phases_said(_logged())
    without = _logged().replace("report, collect-logs]", "report]")
    assert "`test collect-logs` (`suites: logs_command:`) is not a member of this job" in _phases_said(without)
    assert not any("logs" in step["with"]["name"] for step in _uploads(_lab_doc(without)))
    # a manifest that names no command changes nothing
    assert "si#1324" not in _lab_rendered(_phased())


def test_the_command_that_collects_is_no_phase_wherever_it_stands():
    said = _phases_said(_logged(place="{ command: ship, unattended: true }"))
    assert "uploaded of `test collect-logs`" not in said and "`test collect-logs`: no gate" not in said
    assert _after(_lab_doc(_logged(place="{ command: ship, unattended: true }")), "test system")


def test_a_logs_command_nobody_declared_is_refused():
    with pytest.raises(ValueError, match="`suites: logs_command: test colect-logs` names no command"):
        _lab_doc(_logged(place="{ command: ship, level: system, type: functional, unattended: true }", command="test colect-logs"))


def test_a_logs_command_without_the_directory_is_refused():
    with pytest.raises(ValueError, match="nothing says where it leaves them"):
        _lab_doc(_logged().replace("  logs: tests/reports/logs\n", ""))


# --- si#1112: the failure list's job writes the check runs ---------------------------------------------------

def test_the_failures_step_gets_the_token_and_the_head_commit_and_only_its_job_may_write_checks():
    from simplon.tasks import junitsummary, runreport
    doc = _lab_doc(_evidenced())
    step = _lab_step(doc, "test failures")
    assert step["if"] == "${{ always() && steps.prepare_checkout.outcome == 'success' }}"
    assert step["env"] == {"GITHUB_TOKEN": "${{ secrets.GITHUB_TOKEN }}",
                           junitsummary.CHECK_SHA_ENV: "${{ github.event.pull_request.head.sha || github.sha }}",
                           runreport.HERE_ENV: '["system", "dataplane"]'}  # no task runs `dataplane`
    assert doc["jobs"]["test-lab"]["permissions"] == {"contents": "read", "checks": "write"}
    assert "permissions" not in doc["jobs"]["decide"] or "checks" not in doc["jobs"]["decide"]["permissions"]
    assert doc["permissions"] == {"contents": "read"}
    assert not any("GITHUB_TOKEN" in str(other.get("env", {})) for other in _gated_steps(doc) if other is not step)


def test_the_failure_list_is_told_which_suites_its_job_runs():
    """si#1462: `test failures` is `after_all` and a member of the lab gate, so it ends ci.yml too, which runs none of
    the lab's suites. The report of ci.yml is told the same."""
    import json
    from simplon.tasks import runreport
    text = _evidenced().replace("name: dataplane,", "name: acceptance-dataplane,")

    def told(path: str, job: str, words: str) -> list[str]:
        import yaml
        steps = yaml.safe_load(_lab_rendered(text, path))["jobs"][job]["steps"]
        step = next(step for step in steps if step.get("run") == f"exec ./netctl.sh {words}")
        return json.loads(step["env"][runreport.HERE_ENV])

    for words in ("test failures", "test report"):
        assert told(".github/workflows/ci.yml", "ci", words) == ["unit"]
        assert told(_LAB_PATH, "test-lab", words) == ["system", "acceptance-dataplane"]
    # a suite no task runs is none another workflow answers for: it is asked for wherever the list is made
    text = _evidenced()
    assert told(".github/workflows/ci.yml", "ci", "test failures") == ["unit", "dataplane"]


def test_a_job_without_the_failure_list_names_no_scope_of_its_own():
    assert "permissions" not in _lab_doc(_evidenced(failures=False))["jobs"]["test-lab"]


# --- a scheduled aggregate's own file (si#1167) ------------------------------------------------------------

#: The lab of `_LAB` with its gate taken off: `ci: { cadence: nightly }` alone, the nightly of every product.
def _nightly_text(more: str = "timeout_minutes: 75") -> str:
    return _lab_text(more=more).replace("          gate: { %s }\n" % _LAB_GATE, "          cadence: nightly\n")


def _nightly_doc(more: str = "timeout_minutes: 75") -> dict:
    import yaml
    return yaml.safe_load(_lab_rendered(_nightly_text(more)))


def test_a_scheduled_aggregate_derives_its_file_on_the_schedule_and_a_dispatch_alone():
    assert "gate:" not in _nightly_text()
    on = _nightly_doc()[True]  # YAML 1.1 reads the bare key `on` as a bool
    assert on == {"schedule": [{"cron": "17 2 * * *"}], "workflow_dispatch": None}


def test_a_scheduled_aggregates_job_has_no_decide_job_and_keeps_the_gated_jobs_shape():
    doc = _nightly_doc()
    assert list(doc["jobs"]) == ["test-lab"]
    job = doc["jobs"]["test-lab"]
    assert "needs" not in job and "if" not in job
    assert job["timeout-minutes"] == 75
    assert job["env"]["NETCTL_MGMT_SUBNET"] == "10.128.0.0/24"
    assert job["concurrency"] == {"group": "ci-test-lab-${{ github.ref }}", "cancel-in-progress": False}
    runs = [step["run"].removeprefix("exec ./netctl.sh ") for step in _gated_steps(doc) if "run" in step]
    assert runs == ["support runner docker-preflight", "support runner disk-preflight", "support install", "deploy down",
                    "deploy up", "deploy seed", "test system", "test acceptance-dataplane", "test report",
                    "support runner disk-cleanup"]
    # decision 6 holds here too: a Deploy member prepares, every later member waits for its success
    system = _lab_step(doc, "test system")
    assert all(f"steps.{_lab_step(doc, f'deploy {n}')['id']}.outcome == 'success'" in system["if"]
               for n in ("down", "up", "seed"))


def test_a_scheduled_aggregates_members_leave_ci_yml_naming_its_file():
    import yaml
    ci = yaml.safe_load(_lab_rendered(_nightly_text(), path=".github/workflows/ci.yml"))
    runs = [step.get("run", "") for job in ci["jobs"].values() for step in job["steps"]]
    assert "exec ./netctl.sh test unit" in runs and "exec ./netctl.sh test system" not in runs
    assert "it runs in ci-test-lab.yml, with `test lab` (`cadence: nightly`)" in _lab_rendered(
        _nightly_text(), path=".github/workflows/ci.yml")


def test_a_scheduled_aggregates_runner_moves_its_job():
    doc = _nightly_doc("runner: github-ubuntu")
    assert doc["jobs"]["test-lab"]["runs-on"] == "ubuntu-latest"


@pytest.mark.parametrize(("cadence", "on"), [
    ("manual", {"workflow_dispatch": None}),
    ('"5 3 * * MON"', {"schedule": [{"cron": "5 3 * * MON"}], "workflow_dispatch": None})])
def test_a_scheduled_aggregates_other_cadences(cadence, on):
    import yaml
    text = _nightly_text().replace("cadence: nightly", f"cadence: {cadence}")
    assert yaml.safe_load(_lab_rendered(text))[True] == on


def test_a_scheduled_aggregates_member_with_a_cadence_of_its_own_is_refused():
    text = _nightly_text().replace("system: { command: ship, level: system, type: functional, unattended: true }",
                                   "system: { command: ship, level: system, type: functional, unattended: true, ci: { cadence: manual } }")
    with pytest.raises(ValueError, match=r"'test system' is a member of `test lab` \(`cadence: nightly`\), so it "
                                         r"runs in ci-test-lab.yml, and declares `ci: cadence:`"):
        _lab_workflows(text)


def test_the_merge_does_not_listen_to_a_scheduled_aggregates_file():
    """si#1167: its run says nothing about a pull request's commit, as a cadence file's does not."""
    _, files = _lab_workflows(_nightly_text() + "merge: auto\n")
    merge = next(wf for path, wf in files.items() if path.endswith("auto-merge.yml"))
    assert "ci-test-lab" not in str(merge)


def _writes(doc: dict) -> list[str]:
    """Every write a rendered file could make with a token: its `permissions:`, every job's, and every step's
    `permission-*` input (an App token step's)."""
    found = [f"workflow {k}" for k, v in (doc.get("permissions") or {}).items() if v == "write"]
    for key, job in doc["jobs"].items():
        found += [f"job {key} {k}" for k, v in (job.get("permissions") or {}).items() if v == "write"]
        for step in job.get("steps", []):
            found += [f"step {step.get('id') or step.get('name')} {k}" for k, v in (step.get("with") or {}).items()
                      if k.startswith("permission-") and v == "write"]
    return found


def test_a_scheduled_aggregates_file_has_no_write_scope():
    """si#1167 (Marco's second clarification): the nightly publishes nothing, so nothing in it writes."""
    doc = _nightly_doc()
    assert doc["permissions"] == {"contents": "read"}
    assert _writes(doc) == []


def _with_member(task_line: str, command: str) -> str:
    """The nightly with `test system` replaced by `command`, its task `task_line` declared beside `ship`."""
    return _nightly_text().replace(
        'ship: { impl: "simplon.test_impls:nullary", help: "Ship." }',
        'ship: { impl: "simplon.test_impls:nullary", help: "Ship." }\n  ' + task_line).replace(
        "system: { command: ship, level: system, type: functional, unattended: true }", "system: " + command)


def test_a_cadence_written_with_no_value_is_refused_by_name():
    """si#1167 review: `cadence:` with no value is YAML null; read as "" it bought a dispatch-only file and took the
    members out of ci.yml without a word. A DIAGNOSIS: main refused it too, as a key with no gate or axis."""
    for written in ("cadence:", "cadence: null", "cadence: ~"):
        with pytest.raises(ValueError, match=r"aggregate 'test all' declares `ci: cadence:` with no value.*"
                                             r"`nightly`, `manual` or a five-field cron string"):
            _loaded(f"ci: {{ {written} }}")
    with pytest.raises(ValueError, match=r"`ci: cadence:` with no value"):
        _lab_workflows(_nightly_text().replace("cadence: nightly", "cadence:"))


def test_a_publishing_member_of_a_scheduled_aggregate_is_refused():
    """si#1167: only the release publishes; a nightly member whose task `publishes:` could do it with a secret of its
    own, so it is refused by name, with the way out."""
    text = _nightly_text().replace(
        'ship: { impl: "simplon.test_impls:nullary", help: "Ship." }',
        'ship: { impl: "simplon.test_impls:nullary", help: "Ship." }\n'
        '  push: { impl: "simplon.test_impls:nullary", help: "Push.", publishes: true, unattended: true }').replace(
        "system: { command: ship, level: system, type: functional, unattended: true }", "system: { command: push, level: system, type: functional }")
    with pytest.raises(ValueError, match=r"'test system' publishes, and it is a member of `test lab`, whose file "
                                         r"ci-test-lab.yml runs the complete test on its cadence and publishes "
                                         r"nothing - only the release publishes"):
        _lab_workflows(text)


def test_a_member_with_a_repository_app_token_is_refused():
    """si#1167 review: `token: app` bound to one repository mints contents: write from the App's secrets."""
    text = _with_member('tap: { impl: "test_workflowgen_app_token:tap", help: "Tap.", token: app, unattended: true }',
                        "{ command: tap, level: system, type: functional, with: { repository: marcozwyssig/homebrew-tap } }")
    with pytest.raises(ValueError, match=r"'test system' declares `token: app` for the repository "
                                         r"marcozwyssig/homebrew-tap, which mints a token with contents: write, and "
                                         r"it is a member of `test lab`.*only the release publishes"):
        _lab_workflows(text)


def test_a_prepare_command_with_a_repository_app_token_is_refused():
    """si#1167 re-review: a `ci: prepare:` command runs as a step of the nightly's job, so it may not write either.
    Measured before the fix: it rendered an app-token step with permission-contents: write in ci-test-lab.yml."""
    text = _nightly_text().replace(
        'ship: { impl: "simplon.test_impls:nullary", help: "Ship." }',
        'ship: { impl: "simplon.test_impls:nullary", help: "Ship." }\n'
        '  tap: { impl: "test_workflowgen_app_token:tap", help: "Tap.", token: app, unattended: true }').replace(
        "    install: { command: \"support:install\" }\n",
        "    install: { command: \"support:install\" }\n"
        "    mint: { command: tap, with: { repository: marcozwyssig/homebrew-tap } }\n").replace(
        "prepare: [support install]", "prepare: [support install, support mint]")
    with pytest.raises(ValueError, match=r"'support mint' declares `token: app` for the repository "
                                         r"marcozwyssig/homebrew-tap.*runs in the job of `test lab` as `ci: prepare:` "
                                         r"`support mint`.*only the release publishes.*Take `support mint` out of "
                                         r"`ci: prepare:`"):
        _lab_workflows(text)


def test_a_member_whose_task_needs_a_write_scope_is_refused():
    text = _nightly_text().replace("  test:\n    tasks:\n      unit:",
                                   "  release:\n    tasks:\n      stamp: { command: \"release:tag\" }\n"
                                   "  test:\n    tasks:\n      unit:", 1)
    text = text.replace("depends_on: [down, up, seed, system,", "depends_on: [down, up, seed, stamp, system,")
    with pytest.raises(ValueError, match=r"'release stamp' runs `release:tag`, which needs contents: write.*"
                                         r"only the release publishes"):
        _lab_workflows(text)


def test_a_member_with_an_owner_wide_app_token_stays_and_writes_nothing():
    """The owner-wide App token is read-only (si#1026), so it is allowed, and the rendered steps say so."""
    import yaml
    text = _with_member('census: { impl: "test_workflowgen_app_token:owner_wide", help: "Census.", token: app, '
                        'unattended: true }', "{ command: census, level: system, type: functional, with: { owner: marcozwyssig } }")
    doc = yaml.safe_load(_lab_rendered(text))
    minted = [step for step in _gated_steps(doc) if str(step.get("uses", "")).startswith("actions/create-github-app-token")]
    assert minted and minted[0]["with"]["permission-contents"] == "read"
    assert _writes(doc) == []


def test_a_publishing_member_of_a_gate_is_not_refused_by_the_nightly_rule():
    """The rule binds the nightly only: a gate is a verification a change asks for, and Marco ruled on the nightly."""
    text = _lab_text().replace(
        'ship: { impl: "simplon.test_impls:nullary", help: "Ship." }',
        'ship: { impl: "simplon.test_impls:nullary", help: "Ship." }\n'
        '  push: { impl: "simplon.test_impls:nullary", help: "Push.", publishes: true, unattended: true }').replace(
        "system: { command: ship, level: system, type: functional, unattended: true }", "system: { command: push, level: system, type: functional }")
    _lab_workflows(text)
