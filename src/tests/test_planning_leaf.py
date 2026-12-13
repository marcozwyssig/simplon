"""A leaf that plans (si#1126): one command word is both a task and the chain that ends in it.

cleon-firn wanted `release tag` to be the catalogue's `release:tag` AND the release that builds, tests and pushes
its image first. The v1 lock refused `task:` beside `depends_on:` because a plan runs every step as a process of
its own, and a leaf with dependencies, run as such a step, would plan them a second time. The lock's own forward
path was a child-side guard, and these tests hold it - through the real plan runner: every step below is a real
`python -m <module> <words>` process started by `run_command`, not a stub.
"""
from __future__ import annotations

import os
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

from simplon.kernel import product
from simplon.manifest import load as manifest

SRC = Path(__file__).resolve().parents[1]

_IMPLS = '''
import os
from pathlib import Path

def _log(line: str) -> int:
    with open(os.environ["PLAN_LOG"], "a", encoding="utf-8") as out:
        out.write(line + "\\n")
    return 0

def build() -> int:
    return _log("build")

def check() -> int:
    return _log("check")

def push(tag: str = "") -> int:
    return _log(f"push {tag}")

def cut(tag: str) -> int:
    # what this body would hand on to anything it starts: the plan's mark must not reach it
    return _log(f"cut {tag} mark={os.environ.get('DELIVERY_PLANNED', '-')}")

def fail() -> int:
    _log("fail")
    return 3
'''

_CLI = '''
import os, sys
import typer
from simplon import cli
from simplon.kernel import product
from simplon.manifest import load as manifest

mf = manifest.load(open(os.environ["PLAN_MANIFEST"], encoding="utf-8").read())
app = typer.Typer(add_completion=False, no_args_is_help=True)
cli.assemble(app, mf, product="demo", step_context=product.StepFactoryContext.for_module("demo", "plan_cli", mf))
app()
'''

_MANIFEST = """
product: demo
tasks:
  build: { impl: "plan_impls:build", help: "Build." }
  check: { impl: "plan_impls:check", help: "Check." }
  push: { impl: "plan_impls:push", help: "Push." }
  cut: { impl: "plan_impls:cut", help: "Cut the tag." }
  fail: { impl: "plan_impls:fail", help: "Fail." }
ci:
  build:
    commands:
      image: { task: "build" }
  test:
    commands:
      image: { task: "check" }
      broken: { task: "fail" }
  release:
    commands:
      image: { task: "push", depends_on: [build image] }
      tag:
        task: "cut"
        depends_on: [release image, test image]
        passes: [tag]
        stop_on_failure: true
"""


def _product(tmp_path: Path, text: str = _MANIFEST) -> tuple[Path, dict[str, str]]:
    (tmp_path / "plan_impls.py").write_text(_IMPLS, encoding="utf-8")
    (tmp_path / "plan_cli.py").write_text(_CLI, encoding="utf-8")
    (tmp_path / "demo.yaml").write_text(text, encoding="utf-8")
    log = tmp_path / "plan.log"
    env = {k: v for k, v in os.environ.items() if k != product.PLANNED}
    env.update({"PYTHONPATH": f"{tmp_path}{os.pathsep}{SRC}", "PLAN_LOG": str(log),
                "PLAN_MANIFEST": str(tmp_path / "demo.yaml"), "SIMPLON_NO_TUI": "1"})
    return log, env


def _run(tmp_path: Path, env: dict[str, str], *argv: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-m", "plan_cli", *argv], cwd=tmp_path, env=env,
                          capture_output=True, text=True, timeout=120)


def _lines(log: Path) -> list[str]:
    return log.read_text(encoding="utf-8").splitlines() if log.exists() else []


def test_a_leaf_that_plans_runs_its_dependencies_once_and_then_its_own_task(tmp_path):
    # arrange
    log, env = _product(tmp_path)

    # act: `release tag v1.3.0` is the catalogue leaf's own command line
    done = _run(tmp_path, env, "release", "tag", "v1.3.0")

    # assert: every step once, in plan order, the tag last - `release image` plans `build image` too, and
    # neither it nor `release tag` planned anything a second time in its own step
    assert done.returncode == 0, done.stdout + done.stderr
    assert _lines(log) == ["build", "push v1.3.0", "check", "cut v1.3.0 mark=-"]


def test_a_leaf_run_as_a_plans_step_runs_its_task_alone(tmp_path):
    # arrange: what a plan's step, or a derived workflow's, hands the process
    log, env = _product(tmp_path)

    # act
    done = _run(tmp_path, {**env, product.PLANNED: "1"}, "release", "tag", "v1.3.0")

    # assert: no dependency ran, and the body did not inherit the mark
    assert done.returncode == 0, done.stdout + done.stderr
    assert _lines(log) == ["cut v1.3.0 mark=-"]


def test_a_failed_dependency_leaves_the_leafs_own_task_unrun(tmp_path):
    # arrange: `stop_on_failure` on the leaf scopes its plan as it does an aggregate's
    log, env = _product(tmp_path, _MANIFEST.replace("depends_on: [release image, test image]",
                                                    "depends_on: [release image, test broken]"))

    # act
    done = _run(tmp_path, env, "release", "tag", "v1.3.0")

    # assert
    assert done.returncode != 0
    assert _lines(log) == ["build", "push v1.3.0", "fail"]


def test_an_aggregate_over_a_leaf_that_plans_runs_each_command_once(tmp_path):
    # arrange: the leaf is a step of a plan it does not root
    log, env = _product(tmp_path, _MANIFEST + "      all: { help: \"All.\", depends_on: [tag, build image], "
                                              "passes: [tag] }\n")

    # act
    done = _run(tmp_path, env, "release", "all", "--tag", "v2.0.0")

    # assert
    assert done.returncode == 0, done.stdout + done.stderr
    assert _lines(log) == ["build", "push v2.0.0", "check", "cut v2.0.0 mark=-"]


def test_the_plan_of_a_leaf_that_plans_ends_in_the_leaf():
    # arrange
    mf = manifest.load(_MANIFEST)

    # act
    plan = mf.plan_for("tag", group="release")
    tree = mf.plan_tree_for("tag", group="release")

    # assert: by plan word - `image` is owned by three groups, so the qualified spellings
    assert plan == ("build image", "release image", "test image", "tag")
    assert tuple(leaf.name for leaf in tree.leaves()) == plan
    assert mf.commands["release"]["tag"].task == "cut"


def test_the_plan_mark_is_put_back_as_it_was(monkeypatch):
    # arrange
    monkeypatch.delenv(product.PLANNED, raising=False)

    # act
    with product._steps_are_planned():
        inside = os.environ.get(product.PLANNED)
    after = os.environ.get(product.PLANNED)

    # assert
    assert (inside, after) == ("1", None)


def test_reading_the_mark_takes_it_out():
    # arrange
    environ = {product.PLANNED: "1"}

    # act / assert
    assert product.planned_step(environ) is True
    assert product.planned_step(environ) is False


def test_a_derived_step_of_a_leaf_that_plans_runs_it_alone_and_no_other_step_is_marked():
    # arrange: a derived job runs its leaves one by one, so it is a plan of its own
    from simplon.tasks import cipipeline

    mf = manifest.load(_MANIFEST)

    # act
    marked = {words: any(env.env_name == product.PLANNED for env in cipipeline.leaf_env(spec, words, "ci.yml"))
              for words, spec in (("release tag", mf.commands["release"]["tag"]),
                                  ("build image", mf.commands["build"]["image"]))}

    # assert
    assert marked == {"release tag": True, "build image": False}


def test_a_workflow_step_naming_a_leaf_that_plans_runs_its_plan():
    # arrange: a step a product writes runs the command as typed - for a leaf that plans, its plan
    from simplon.tasks import workflowgen

    mf = manifest.load(_MANIFEST)

    # act
    leaves = workflowgen._leaves(mf, workflowgen.Step(command="release tag"), "release.yml")

    # assert
    assert [words for words, _ in leaves] == ["build image", "release image", "test image", "release tag"]


def test_a_generated_module_leaves_a_leaf_that_plans_to_the_assembly(monkeypatch):
    # arrange: the generated dispatcher runs a body or a plan, and this command is both
    from simplon.tasks import taskgen

    monkeypatch.setitem(sys.modules, "plan_impls", _impls_module())

    # act
    chosen = taskgen.selection(manifest.load(_MANIFEST))

    # assert: its whole top-level tree is held back, with the reason; the others are generated
    assert "release" not in chosen.groups and {"build", "test"} <= chosen.groups
    assert any("plans" in reason for reason in chosen.held_back["release"])


def test_a_root_that_plans_is_its_own_step_under_its_plan_word():
    # arrange: `image` is owned by three groups, so a step runs it by its qualified word
    mf = manifest.load(_MANIFEST)

    # act / assert
    assert mf.plan_for("image", group="release") == ("build image", "release image")


def _impls_module():
    import types

    mod = types.ModuleType("plan_impls")
    exec(compile(_IMPLS, "plan_impls", "exec"), mod.__dict__)
    return mod
