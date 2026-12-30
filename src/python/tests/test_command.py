"""si#400 4d: a command is an object of a Command class mirroring simplon.pipeline (Task, Deploy,
AggregateTask, ReleaseTask). AAA."""
import dataclasses
import pickle
import re
from pathlib import Path

import pytest

from simplon.model import work

import ownmanifest


@pytest.mark.parametrize("made, field", [
    # si#1126: a leaf may plan, so `depends_on` is a leaf's field too; a release bundle is still an aggregate's alone
    (lambda: work.Task(help="h", impl="m:f", command="build:image"), "release"),
    (lambda: work.AggregateTask(help="h", depends_on=("a",)), "impl"),
    (lambda: work.AggregateTask(), "with_"),
    (lambda: work.ReleaseTask(depends_on=("a",), release="kernel-release"), "produces"),
])
def test_a_command_does_not_answer_the_other_kinds_fields(made, field):
    """si#485: the 0.33 window that read another kind's field as empty, with a warning, is closed. A read
    of one is an AttributeError like any unknown name - ask `isinstance(command, Task)` instead.
    netctl's three tests that read through it were measured for 4d; at the 0.34.0 cut no consumer on 0.33
    read through it (biz-cockpit, firn - measured 2026-10-18)."""
    with pytest.raises(AttributeError):
        getattr(made(), field)


def test_an_unknown_field_is_still_an_attribute_error():
    # act / assert
    with pytest.raises(AttributeError):
        work.Task(help="h").nonsense


def test_a_command_is_frozen_and_round_trips():
    # arrange
    agg = work.ReleaseTask(help="h", depends_on=("a",), release="bundle")

    # act / assert
    with pytest.raises(dataclasses.FrozenInstanceError):
        agg.release = "other"  # type: ignore[misc]
    assert pickle.loads(pickle.dumps(agg)) == agg


def test_the_hierarchy_mirrors_the_pipeline_model():
    # act / assert
    assert issubclass(work.Deploy, work.Task) and issubclass(work.Task, work.TaskBase)
    assert issubclass(work.ReleaseTask, work.AggregateTask)
    assert issubclass(work.AggregateTask, work.TaskBase)
    assert not issubclass(work.AggregateTask, work.Task)


def test_task_class_is_resolved_only_when_asked():
    # arrange: holding the name keeps manifest loading free of body imports (Marco's choice 2)
    leaf = work.Task(help="h", impl="simplon.tasks.vcs_push:VcsPush", command="vcs:push")

    # act
    cls = leaf.command_class(where="build push")

    # assert
    assert cls.KEY == "vcs:push"


def test_a_release_aggregate_is_a_release_command_naming_its_bundle():
    # arrange: simplon's own manifest releases through `release all` with `produces: { release: kernel-release }`
    from simplon.manifest import catalogue, load as manifest
    mf = ownmanifest.loaded()

    # act
    releases = {f"{g} {n}": c for g, cs in mf.tasks.items() for n, c in cs.items()
                if isinstance(c, work.ReleaseTask)}

    # assert
    assert releases and all(c.release for c in releases.values())


def test_a_task_command_in_an_env_first_group_is_a_deploy_and_an_aggregate_there_is_not():
    # arrange: test_manifest's dependency fixture places leaves and aggregates under `cd: deploy:` and `ci: build:`
    from test_manifest import _DEPS
    from simplon.manifest import load as manifest
    mf = manifest.load(_DEPS)

    # act
    up, stage, build = mf.spec_for("deploy", "up"), mf.spec_for("deploy", "stage"), mf.spec_for("build", "build")

    # assert: only a TASK command in an env-first group is a Deploy (simplon.pipeline)
    assert isinstance(up, work.Deploy)
    assert isinstance(stage, work.AggregateTask) and not isinstance(stage, work.Task)
    assert type(build) is work.Task


# --- final review of 4d ------------------------------------------------------------------------------

def test_a_misplaced_aggregate_naming_two_outputs_is_told_where_it_stands_first():
    # arrange: the fix is to drop `produces:`, not to reshape it - so placement is said before shape,
    # as `ports._check_bundles` said it before 4d moved the shape half into the loader
    from test_manifest import _DEPS
    from simplon.manifest import load as manifest
    text = _DEPS.replace('depends_on: ["prep", "up"]', 'depends_on: ["prep", "up"]\n'
                         '        produces: { release: rel, image: thing }')

    # act / assert
    with pytest.raises(ValueError, match=r"only an aggregate under `ci: release:` does"):
        manifest.load(text)


def test_a_task_command_in_a_nested_env_first_group_is_a_deploy_as_the_cli_gates_it():
    # arrange: env-first inherited from a node below the top level, which the CLI's gate honours
    from simplon.manifest import load as manifest
    text = """
words: 2
commands:
  fix: { impl: "m:f", help: "Fix it." }

support:
  groups:
    cluster:
      env_first: true
      tasks:
        fix: { command: "fix" }
"""
    mf = manifest.load(text)
    assert mf.taxonomy().group_requires_env("support.cluster")

    # act / assert
    assert isinstance(mf.spec_for("support.cluster", "fix"), work.Deploy)


#: The Ci* classes work.firnt writes no dataclass for: entries the loader holds as a mapping by name.
_ENTRIES = {"CiParam", "CiEnv"}
_PIPELINE = Path(__file__).resolve().parents[2] / "firn" / "model" / "simplon" / "pipeline" / "pipeline.firn"


def test_every_ci_property_is_a_field_of_its_generated_dataclass():
    """si#1021: work.firnt writes a field only for the ranges and cardinalities it has a branch for, and drops
    any other property with rc 0 - `test generated` stays green, because regenerating writes the same short class.
    So every Ci* class's fields are held to pipeline.firn's own property list, as test_generated_workflowschema
    holds workflowschema's."""
    # arrange
    blocks = re.split(r"^(?=\w+ typeOf firn\.core\.Class)", _PIPELINE.read_text(encoding="utf-8"), flags=re.M)[1:]
    model = {block.split()[0]: re.findall(r"^\s+property (\w+) typeOf", block, re.M) for block in blocks
             if block.startswith("Ci") and block.split()[0] not in _ENTRIES}
    assert {"CiVariant", "CiMatrix", "CiRelease", "CiGate", "CiRunner"} <= set(model)

    # act
    generated = {name: [f.name for f in dataclasses.fields(getattr(work, name))] for name in model}

    # assert
    assert generated == model
