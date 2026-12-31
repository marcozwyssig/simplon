"""A leaf that plans (si#1126): one command word is both a task and the chain that ends in it.

cleon-firn wanted `release tag` to be the catalogue's `release:tag` AND the release that builds, tests and pushes
its image first. The v1 lock refused `command:` beside `depends_on:` because a plan runs every step as a process of
its own, and a leaf with dependencies, run as such a step, would plan them a second time. The lock's own forward
path was a child-side guard, and these tests hold it - through the real plan runner: every step below is a real
`python -m <module> <words>` process started by `run_command`, not a stub.
"""
from __future__ import annotations

import os
import re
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

#: A product whose step factory starts each step under `env -u DELIVERY_PLANNED`: the shape a factory that scrubs
#: the environment has, so a leaf that plans loses its mark in its own step and plans again.
_SCRUBBING_CLI = '''
import os, sys
import typer
from simplon import cli
from simplon.kernel import product
from simplon.kernel.steps import argv_step
from simplon.manifest import load as manifest

mf = manifest.load(open(os.environ["PLAN_MANIFEST"], encoding="utf-8").read())

def factory(cmd, args=()):
    return argv_step(cmd, ["env", "-u", product.PLANNED, sys.executable, "-u", "-m", "plan_scrub",
                           *mf.argv_for(cmd), *args], command=mf.path_by_name(cmd) or cmd)

app = typer.Typer(add_completion=False, no_args_is_help=True)
cli.assemble(app, mf, product="demo", step_context=product.StepFactoryContext(product="demo", step_factory=factory))
app()
'''

#: si#1155: the same two CLIs from the GENERATED module (`support tasks generate`, `taskgen.render`) - the module is
#: rendered once per test into `plan_generated.py`, as a product commits it, and registered with the dispatcher a
#: product hands it. Every subprocess test below runs against both, so the two mechanisms are held to one behaviour.
_GEN_CLI = '''
import os, sys
import typer
from simplon.kernel import product
from simplon.kernel.steps import argv_step
from simplon.manifest import load as manifest
import plan_generated

mf = manifest.load(open(os.environ["PLAN_MANIFEST"], encoding="utf-8").read())
if __spec__.name == "plan_gen_scrub":
    def factory(cmd, args=()):
        return argv_step(cmd, ["env", "-u", product.PLANNED, sys.executable, "-u", "-m", "plan_gen_scrub",
                               *mf.argv_for(cmd), *args], command=mf.path_by_name(cmd) or cmd)
    context = product.StepFactoryContext(product="demo", step_factory=factory)
else:
    context = product.StepFactoryContext.for_module("demo", "plan_gen", mf)
app = typer.Typer(add_completion=False, no_args_is_help=True)
plan_generated.register(app, aggregate=lambda name, group, leaf_args=None: product.run_command(
    name, mf, context, group=group, leaf_args=leaf_args))
app()
'''

#: Each CLI, and the one whose step factory scrubs the mark.
_SCRUBBING = {"plan_cli": "plan_scrub", "plan_gen": "plan_gen_scrub"}

_MANIFEST = """
product: demo
words: 2
commands:
  build: { impl: "plan_impls:build", help: "Build." }
  check: { impl: "plan_impls:check", help: "Check." }
  push: { impl: "plan_impls:push", help: "Push." }
  cut: { impl: "plan_impls:cut", help: "Cut the tag." }
  fail: { impl: "plan_impls:fail", help: "Fail." }
ci:
  build:
    tasks:
      image: { command: "build" }
  test:
    tasks:
      image: { command: "check", level: system, type: functional }
      broken: { command: "fail", level: system, type: functional }
  release:
    tasks:
      image: { command: "push", depends_on: [build image] }
      tag:
        command: "cut"
        depends_on: [release image, test image]
        passes: [tag]
        stop_on_failure: true
"""


def _product(tmp_path: Path, text: str = _MANIFEST) -> tuple[Path, dict[str, str]]:
    (tmp_path / "plan_impls.py").write_text(_IMPLS, encoding="utf-8")
    (tmp_path / "plan_cli.py").write_text(_CLI, encoding="utf-8")
    (tmp_path / "plan_scrub.py").write_text(_SCRUBBING_CLI, encoding="utf-8")
    (tmp_path / "demo.yaml").write_text(text, encoding="utf-8")
    (tmp_path / "plan_gen.py").write_text(_GEN_CLI, encoding="utf-8")
    (tmp_path / "plan_gen_scrub.py").write_text(_GEN_CLI, encoding="utf-8")
    (tmp_path / "plan_generated.py").write_text(_generated(text), encoding="utf-8")
    log = tmp_path / "plan.log"
    env = {k: v for k, v in os.environ.items() if k not in (product.PLANNED, product.PLAN_DEPTH)}
    env.update({"PYTHONPATH": f"{tmp_path}{os.pathsep}{SRC}", "PLAN_LOG": str(log),
                "PLAN_MANIFEST": str(tmp_path / "demo.yaml"), "SIMPLON_NO_TUI": "1"})
    return log, env


def _generated(text: str) -> str:
    """The module `support tasks generate` writes for `text`, rendered against the real bodies."""
    from simplon.tasks import taskgen

    saved = sys.modules.get("plan_impls")
    sys.modules["plan_impls"] = _impls_module()
    try:
        return taskgen.render(manifest.load(text), source="demo.yaml", product="demo")
    finally:
        if saved is None:
            sys.modules.pop("plan_impls", None)
        else:
            sys.modules["plan_impls"] = saved


@pytest.fixture(params=["plan_cli", "plan_gen"])
def mechanism(request) -> str:
    """The CLI a subprocess test runs: `cli.assemble`, or the generated module (si#1155)."""
    return request.param


def _run(tmp_path: Path, env: dict[str, str], *argv: str, module: str = "plan_cli") -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-m", module, *argv], cwd=tmp_path, env=env,
                          capture_output=True, text=True, timeout=120)


def _lines(log: Path) -> list[str]:
    return log.read_text(encoding="utf-8").splitlines() if log.exists() else []


def test_a_leaf_that_plans_runs_its_dependencies_once_and_then_its_own_task(tmp_path, mechanism):
    # arrange
    log, env = _product(tmp_path)

    # act: `release tag v1.3.0` is the catalogue leaf's own command line
    done = _run(tmp_path, env, "release", "tag", "v1.3.0", module=mechanism)

    # assert: every step once, in plan order, the tag last - `release image` plans `build image` too, and
    # neither it nor `release tag` planned anything a second time in its own step
    assert done.returncode == 0, done.stdout + done.stderr
    assert _lines(log) == ["build", "push v1.3.0", "check", "cut v1.3.0 mark=-"]


def test_a_leaf_run_as_a_plans_step_runs_its_task_alone(tmp_path, mechanism):
    # arrange: what a plan's step, or a derived workflow's, hands the process - the mark naming this command
    log, env = _product(tmp_path)

    # act
    done = _run(tmp_path, {**env, product.PLANNED: "release tag"}, "release", "tag", "v1.3.0", module=mechanism)

    # assert: no dependency ran, the body did not inherit the mark, and the run says why it ran alone
    assert done.returncode == 0, done.stdout + done.stderr
    assert _lines(log) == ["cut v1.3.0 mark=-"]
    assert "release tag: a step of a plan, so it runs its command alone" in done.stdout + done.stderr


@pytest.mark.parametrize("stray", ["1", "0", "", "true"])
def test_a_stray_mark_runs_the_plan_and_says_it_was_ignored(stray, tmp_path, mechanism):
    # arrange: a value exported in a shell, not one a plan set on this command's step
    log, env = _product(tmp_path)

    # act
    done = _run(tmp_path, {**env, product.PLANNED: stray}, "release", "tag", "v1.3.0", module=mechanism)

    # assert: the whole plan, as if nothing were exported, and the run names what it ignored
    assert done.returncode == 0, done.stdout + done.stderr
    assert _lines(log) == ["build", "push v1.3.0", "check", "cut v1.3.0 mark=-"]
    assert f"{product.PLANNED}={stray!r} names another command" in done.stdout + done.stderr


def test_a_mark_leaked_from_another_commands_step_is_not_this_commands(tmp_path, mechanism):
    # arrange: a grandchild of `release image`'s step that inherited that step's mark and runs `release tag`
    log, env = _product(tmp_path)

    # act
    done = _run(tmp_path, {**env, product.PLANNED: "release image"}, "release", "tag", "v1.3.0", module=mechanism)

    # assert: `release tag` plans, and no process it starts reads the mark it took out
    assert done.returncode == 0, done.stdout + done.stderr
    assert _lines(log) == ["build", "push v1.3.0", "check", "cut v1.3.0 mark=-"]


def test_a_step_factory_that_drops_the_mark_is_refused_and_not_left_to_recurse(tmp_path, mechanism):
    # arrange: every step starts under `env -u DELIVERY_PLANNED`, so `release image` plans itself again in its step
    log, env = _product(tmp_path)

    # act: from the top, and from one plan below the bound, so the refusal is the step's own and not cut from
    # the tail of six nested step reports (a CI run shows fewer lines of a failed step)
    deep = _run(tmp_path, env, "release", "tag", "v1.3.0", module=_SCRUBBING[mechanism])
    near = _run(tmp_path, {**env, product.PLAN_DEPTH: str(product.PLAN_DEPTH_MAX - 1)},
                "release", "tag", "v1.3.0", module=_SCRUBBING[mechanism])

    # assert: red and bounded both times, with the reason; the tag was never cut
    assert deep.returncode != 0 and near.returncode != 0
    said = " ".join(re.sub(r"\x1b\[[0-9;]*m", "", near.stdout + near.stderr).split())   # a CI run colours it
    assert f"inside one another (more than {product.PLAN_DEPTH_MAX})" in said
    assert "every DELIVERY_* name kept" in said
    assert not any(line.startswith("cut") for line in _lines(log))


def test_a_failed_dependency_leaves_the_leafs_own_task_unrun(tmp_path, mechanism):
    # arrange: `stop_on_failure` on the leaf scopes its plan as it does an aggregate's
    log, env = _product(tmp_path, _MANIFEST.replace("depends_on: [release image, test image]",
                                                    "depends_on: [release image, test broken]"))

    # act
    done = _run(tmp_path, env, "release", "tag", "v1.3.0", module=mechanism)

    # assert
    assert done.returncode != 0
    assert _lines(log) == ["build", "push v1.3.0", "fail"]


def test_an_aggregate_over_a_leaf_that_plans_runs_each_command_once(tmp_path, mechanism):
    # arrange: the leaf is a step of a plan it does not root
    log, env = _product(tmp_path, _MANIFEST + "      all: { help: \"All.\", depends_on: [tag, build image], "
                                              "passes: [tag] }\n")

    # act
    done = _run(tmp_path, env, "release", "all", "--tag", "v2.0.0", module=mechanism)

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
    assert mf.tasks["release"]["tag"].command == "cut"


def test_the_plan_depth_is_put_back_as_it_was(monkeypatch):
    # arrange
    monkeypatch.setenv(product.PLAN_DEPTH, "2")

    # act
    with product._one_plan_deeper("release tag"):
        inside = os.environ.get(product.PLAN_DEPTH)
    after = os.environ.get(product.PLAN_DEPTH)

    # assert
    assert (inside, after) == ("3", "2")


def test_a_plan_past_the_depth_bound_is_refused(monkeypatch):
    # arrange
    monkeypatch.setenv(product.PLAN_DEPTH, str(product.PLAN_DEPTH_MAX))

    # act
    with pytest.raises(ValueError) as refused, product._one_plan_deeper("release tag"):
        pass

    # assert
    assert "a plan running itself" in str(refused.value)
    assert os.environ[product.PLAN_DEPTH] == str(product.PLAN_DEPTH_MAX)


def test_reading_the_mark_takes_it_out_and_counts_only_for_its_own_command():
    # arrange
    environ = {product.PLANNED: "release tag"}
    other = {product.PLANNED: "release tag"}

    # act / assert
    assert product.planned_step("release tag", environ) is True
    assert product.planned_step("release tag", environ) is False
    assert product.planned_step("release image", other) is False
    assert other == {}


def test_a_plans_mark_goes_only_into_the_step_it_names(tmp_path):
    # arrange: two threads stand for two steps of a fan; only one of them is marked
    import threading

    from simplon.kernel import run

    seen: dict[str, str] = {}

    def step(name: str, marked: bool) -> None:
        argv = [sys.executable, "-c", f"import os; print(os.environ.get('{product.PLANNED}', '-'))"]
        with run.step_environment({product.PLANNED: name} if marked else {}):
            run.run_stream(argv, lambda line: seen.__setitem__(name, line.strip()))

    # act
    threads = [threading.Thread(target=step, args=("release tag", True)),
               threading.Thread(target=step, args=("build image", False))]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    # assert
    assert seen == {"release tag": "release tag", "build image": "-"}
    assert product.PLANNED not in os.environ


def test_a_derived_step_of_a_leaf_that_plans_runs_it_alone_and_no_other_step_is_marked():
    # arrange: a derived job runs its leaves one by one, so it is a plan of its own
    from simplon.tasks import cipipeline

    mf = manifest.load(_MANIFEST)

    # act
    marked = {words: [env.env_value for env in cipipeline.leaf_env(spec, words, "ci.yml")
                      if env.env_name == product.PLANNED]
              for words, spec in (("release tag", mf.tasks["release"]["tag"]),
                                  ("build image", mf.tasks["build"]["image"]))}

    # assert: the mark names the command the step runs, as the CLI asks it to
    assert marked == {"release tag": ["release tag"], "build image": []}


def test_a_workflow_step_naming_a_leaf_that_plans_runs_its_plan():
    # arrange: a step a product writes runs the command as typed - for a leaf that plans, its plan
    from simplon.tasks import workflowgen

    mf = manifest.load(_MANIFEST)

    # act
    leaves = workflowgen._leaves(mf, workflowgen.Step(command="release tag"), "release.yml")

    # assert
    assert [words for words, _ in leaves] == ["build image", "release image", "test image", "release tag"]


def test_a_generated_module_keeps_the_tree_of_a_leaf_that_plans(monkeypatch):
    # arrange: si#1155 - the generated module binds a leaf that plans, so its tree is no longer held back
    from simplon.tasks import taskgen

    monkeypatch.setitem(sys.modules, "plan_impls", _impls_module())

    # act
    chosen = taskgen.selection(manifest.load(_MANIFEST))

    # assert
    assert {"build", "test", "release"} <= chosen.groups
    assert chosen.held_back == {}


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
