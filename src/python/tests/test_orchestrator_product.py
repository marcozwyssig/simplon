"""Runner tests for simplon.kernel.product: run_command (#896), the product-agnostic runner that
expands a command NAME through the #895 dependency plan (`Manifest.plan_tree_for`), maps each planned leaf
through the product's step factory (`StepFactoryContext`) and dispatches the resulting Pipeline. Fake
step_factory (no real subprocess, no Textual) so the mapping, the stop_on_failure carry-through and the
rc propagation are tested in isolation. run_command calls `dispatch`; the tests either capture the
Pipeline before it runs or force the headless runner, so no TUI is launched. AAA throughout.
"""
from __future__ import annotations

import pytest

from simplon.kernel import product
from simplon.manifest.load import load as manifest_load
from simplon.kernel.steps import Outcome, Step, run_headless


def _factory(rc_by_cmd: dict[str, int] | None = None):
    """A fake step_factory: each command NAME becomes a Step whose action returns the injected rc (default
    0), so no subprocess runs. Records the order it was asked to build steps in."""
    rc_by_cmd = rc_by_cmd or {}
    built: list[str] = []

    def factory(cmd: str) -> Step:
        built.append(cmd)
        return Step(label=cmd, action=lambda cmd=cmd: Outcome(rc=rc_by_cmd.get(cmd, 0), output=""))

    return factory, built


# Manifests are loaded from YAML so the #895 load-time validation is on the path; `bringup` is an
# impl-less aggregate whose plan is (install, build, up, seed).

_DEPS_MANIFEST = """
words: 2
commands:
  install: { impl: "demo.impls:install", help: "Install host prereqs." }
  build: { impl: "demo.impls:build", help: "Build the artefacts." }
  up: { impl: "demo.impls:up", help: "Deploy up." }
  seed: { impl: "demo.impls:seed", help: "Seed." }

ci:
  build:
    tasks:
      install: { command: "install" }
      build: { command: "build" }
      prep: { help: "Install + build.", depends_on: ["install", "build"] }
cd:
  deploy:
    tasks:
      up: { command: "up" }
      seed: { command: "seed" }
      bringup: { help: "Full bring-up.", depends_on: ["prep", "up", "seed"] }
"""


def test_run_command_builds_the_pipeline_from_the_dependency_plan(monkeypatch):
    # arrange: capture the dispatched pipeline instead of running it
    captured = {}
    monkeypatch.setattr(product, "dispatch", lambda p: captured.setdefault("pipeline", p) or 0)
    factory, built = _factory()
    ctx = product.StepFactoryContext("demo", factory)
    mf = manifest_load(_DEPS_MANIFEST)

    # act
    product.run_command("bringup", mf, ctx)

    # assert: one step per PLANNED leaf, in dependency order; the aggregates are not steps
    assert built == ["install", "build", "up", "seed"]
    assert [s.label for s in captured["pipeline"].steps] == ["install", "build", "up", "seed"]
    assert captured["pipeline"].name == "bringup"


@pytest.mark.parametrize("stop_on_failure", [True, False])
def test_run_command_carries_the_commands_stop_on_failure_onto_the_pipeline(monkeypatch, stop_on_failure):
    # arrange: the aggregate declares its own stop_on_failure
    captured = {}
    monkeypatch.setattr(product, "dispatch", lambda p: captured.setdefault("pipeline", p) or 0)
    factory, _ = _factory()
    ctx = product.StepFactoryContext("demo", factory)
    text = _DEPS_MANIFEST.replace('depends_on: ["prep", "up", "seed"]',
                                  f'depends_on: ["prep", "up", "seed"], stop_on_failure: {str(stop_on_failure).lower()}')
    mf = manifest_load(text)

    # act
    product.run_command("bringup", mf, ctx)

    # assert: the Pipeline respects the command's stop_on_failure verbatim
    assert captured["pipeline"].stop_on_failure is stop_on_failure


@pytest.mark.parametrize("declared, wrapped", [(True, True), (False, False)])
def test_run_command_holds_the_host_awake_for_a_plan_that_declares_it(monkeypatch, declared, wrapped):
    # arrange: the aggregate that replaced a hand-written multi-minute pipeline keeps that pipeline's
    # idle-sleep inhibitor (netctl#1238). There is no product code around a plan - the CLI callback is
    # kernel-synthesized - so if the runner does not wrap it, nothing does. Record whether the inhibitor
    # was HELD while the pipeline dispatched, not merely entered at some point.
    import contextlib

    held: list[bool] = []

    @contextlib.contextmanager
    def fake_keep_awake():
        held.append(True)
        try:
            yield
        finally:
            held.append(False)

    monkeypatch.setattr(product, "keep_awake", fake_keep_awake)
    monkeypatch.setattr(product, "dispatch", lambda p: (held.append("dispatch"), 0)[1])
    factory, _ = _factory()
    ctx = product.StepFactoryContext("demo", factory)
    text = _DEPS_MANIFEST.replace('depends_on: ["prep", "up", "seed"]',
                                  f'depends_on: ["prep", "up", "seed"], keep_awake: {str(declared).lower()}')
    mf = manifest_load(text)

    # act
    product.run_command("bringup", mf, ctx)

    # assert: declared -> the dispatch happens INSIDE the with-block and the inhibitor is released after;
    # not declared -> nothing is spawned at all (a 3-second aggregate must not fork caffeinate)
    assert held == ([True, "dispatch", False] if wrapped else ["dispatch"])


def test_run_command_on_a_leaf_runs_just_that_leaf(monkeypatch):
    # arrange
    captured = {}
    monkeypatch.setattr(product, "dispatch", lambda p: captured.setdefault("pipeline", p) or 0)
    factory, built = _factory()
    ctx = product.StepFactoryContext("demo", factory)
    mf = manifest_load(_DEPS_MANIFEST)

    # act
    product.run_command("seed", mf, ctx)

    # assert: a dep-less leaf plans as itself alone
    assert built == ["seed"]


def test_run_command_returns_zero_when_every_planned_step_passes(monkeypatch):
    # arrange: force the headless runner so real rc propagation is exercised (no TUI)
    monkeypatch.setattr(product, "dispatch", run_headless)
    factory, _ = _factory()
    ctx = product.StepFactoryContext("demo", factory)
    mf = manifest_load(_DEPS_MANIFEST)

    # act
    rc = product.run_command("bringup", mf, ctx)

    # assert
    assert rc == 0


def test_run_command_returns_nonzero_when_a_planned_step_fails(monkeypatch):
    # arrange: a middle leaf fails; run headless so the pipeline's worst-rc verdict is real
    monkeypatch.setattr(product, "dispatch", run_headless)
    factory, _ = _factory({"build": 2})
    ctx = product.StepFactoryContext("demo", factory)
    mf = manifest_load(_DEPS_MANIFEST)

    # act
    rc = product.run_command("bringup", mf, ctx)

    # assert
    assert rc != 0


def test_run_command_disambiguates_an_ambiguous_root_via_the_group_keyword(monkeypatch):
    # arrange: `all` is owned by test AND deploy (the #519 shape)
    captured = {}
    monkeypatch.setattr(product, "dispatch", lambda p: captured.setdefault("pipeline", p) or 0)
    factory, built = _factory()
    ctx = product.StepFactoryContext("demo", factory)
    text = """
words: 2
commands:
  unit: { impl: "demo.impls:unit", help: "Unit gate." }
  up: { impl: "demo.impls:up", help: "Deploy up." }

ci:
  test:
    tasks:
      unit: { command: "unit", level: unit, type: functional }
      all: { help: "Every test stage.", depends_on: ["unit"] }
cd:
  deploy:
    tasks:
      up: { command: "up" }
      all: { help: "Full bring-up.", depends_on: ["up"] }
"""
    mf = manifest_load(text)

    # act / assert: the group keyword picks the owner's own plan; the bare name fails loudly
    product.run_command("all", mf, ctx, group="test")
    assert built == ["unit"]
    with pytest.raises(ValueError, match="no unambiguous command named 'all'"):
        product.run_command("all", mf, ctx)


def test_run_command_raises_a_clear_error_for_an_unknown_command():
    # arrange
    factory, _ = _factory()
    ctx = product.StepFactoryContext("demo", factory)
    mf = manifest_load(_DEPS_MANIFEST)

    # act / assert
    with pytest.raises(ValueError, match="no unambiguous command named 'nope'"):
        product.run_command("nope", mf, ctx)


def test_product_context_is_a_back_compat_alias_of_step_factory_context():
    # The class was renamed ProductContext -> StepFactoryContext (netctl#737) to stop colliding with
    # simplon.manifest.context.ProductContext; the old name stays as an alias so a not-yet-bumped consumer keeps
    # importing it until it migrates.
    # act / assert: same class, so `product.ProductContext(...)` still builds a usable step-factory context
    assert product.ProductContext is product.StepFactoryContext
    ctx = product.ProductContext("demo", lambda cmd: Step(label=cmd, action=lambda: Outcome(0, "")))
    assert ctx.product == "demo"


# --- the plan tree reaches the Pipeline (#1275) -------------------------------------------------------


def test_run_command_puts_the_plan_tree_and_the_invoked_path_on_the_pipeline(monkeypatch):
    # arrange: capture the dispatched pipeline instead of running it
    captured = {}
    monkeypatch.setattr(product, "dispatch", lambda p: captured.setdefault("pipeline", p) or 0)
    factory, _ = _factory()
    ctx = product.StepFactoryContext("demo", factory)
    mf = manifest_load(_DEPS_MANIFEST)

    # act
    product.run_command("bringup", mf, ctx)

    # assert: the aggregate structure survives onto the pipeline, and the root is the dotted CLI identity
    pipeline = captured["pipeline"]
    assert pipeline.root_path == "deploy.bringup"
    assert pipeline.tree.name == "bringup"
    assert [child.name for child in pipeline.tree.children] == ["prep", "up", "seed"]


def test_run_command_builds_one_step_per_tree_leaf_in_tree_order(monkeypatch):
    # arrange: the steps that RUN and the tree that is SHOWN must come from one traversal, or a renderer
    # can display a structure whose leaves are not the steps that executed
    captured = {}
    monkeypatch.setattr(product, "dispatch", lambda p: captured.setdefault("pipeline", p) or 0)
    factory, built = _factory()
    ctx = product.StepFactoryContext("demo", factory)
    mf = manifest_load(_DEPS_MANIFEST)

    # act
    product.run_command("bringup", mf, ctx)

    # assert
    pipeline = captured["pipeline"]
    assert built == list(mf.plan_for("bringup"))
    assert [s.label for s in pipeline.steps] == ["install", "build", "up", "seed"]


def test_run_command_lines_up_steps_and_tree_leaves_index_for_index(monkeypatch):
    # arrange: the only thing joining tree.leaves()[i] to steps[i] is that run_command built them in one
    # comprehension (the CONTRACT documented on Pipeline.tree in steps.py). Pin it here: the next slice
    # derives an aggregate's state from its children's steps and would mis-attribute results silently if
    # the two ever desynced.
    captured = {}
    monkeypatch.setattr(product, "dispatch", lambda p: captured.setdefault("pipeline", p) or 0)
    factory, _ = _factory()
    ctx = product.StepFactoryContext("demo", factory)
    mf = manifest_load(_DEPS_MANIFEST)

    # act
    product.run_command("bringup", mf, ctx)

    # assert
    pipeline = captured["pipeline"]
    leaves = pipeline.tree.leaves()
    assert len(pipeline.steps) == len(leaves)
    assert [s.label for s in pipeline.steps] == [leaf.name for leaf in leaves]


# --- #42: the kernel's own shim factory stamps the identity the pairing check needs -------------------


_TWO_ALLS_MANIFEST = """
words: 2
commands:
  unit: { impl: "demo.impls:unit", help: "Unit gate." }
  up: { impl: "demo.impls:up", help: "Deploy up." }

ci:
  test:
    tasks:
      unit: { command: "unit", level: unit, type: functional }
      all: { help: "Every test stage.", depends_on: ["unit"] }
cd:
  deploy:
    tasks:
      up: { command: "up" }
      all: { help: "Full bring-up.", depends_on: ["up"] }
"""


def test_for_shim_stamps_each_step_with_the_planned_commands_dotted_path():
    # arrange: the kernel's factory for the usual `./<product>.sh <cmd>` shape
    ctx = product.StepFactoryContext.for_shim("demo", "/repo/demo.sh", manifest_load(_DEPS_MANIFEST))

    # act
    step = ctx.step_factory("install")

    # assert: the exact-command identity is the manifest's dotted path, not the argv the step happens to run
    assert step.command == "build.install"
    assert step.label == "install"


def test_both_factories_stamp_the_commands_own_help_on_the_step():
    """#49's second question: the manifest makes `help` mandatory on every command and it was reaching
    no runner at all - a reader saw `build.install` and had to look the name up. The factories already
    hold the manifest, so the stamp costs a lookup and nothing else."""
    # arrange
    mf = manifest_load(_DEPS_MANIFEST)
    shim = product.StepFactoryContext.for_shim("demo", "/repo/demo.sh", mf)
    module = product.StepFactoryContext.for_module("demo", "orchestrator", mf)

    # act / assert: one help text, whichever way the step is spawned
    assert shim.step_factory("install").help == "Install host prereqs."
    assert module.step_factory("install").help == "Install host prereqs."


def test_a_step_for_an_ambiguous_name_carries_no_help_rather_than_a_guessed_one():
    """`all` is owned by two groups, so the manifest cannot say WHICH command it is - and a help text
    picked from one of them would describe the other half of the time. No help is the honest answer, and
    the entry line simply stays bare."""
    # arrange
    ctx = product.StepFactoryContext.for_shim("demo", "/repo/demo.sh", manifest_load(_TWO_ALLS_MANIFEST))

    # act / assert
    assert ctx.step_factory("all").help == ""


def test_for_shim_falls_back_to_the_bare_name_when_several_groups_own_the_command():
    # arrange: `all` is owned by test AND deploy (the #519 shape), so the manifest cannot resolve a path
    ctx = product.StepFactoryContext.for_shim("demo", "/repo/demo.sh", manifest_load(_TWO_ALLS_MANIFEST))

    # act
    step = ctx.step_factory("all")

    # assert: the bare name - the second spelling the kernel's pairing guard accepts
    assert step.command == "all"


def test_for_shim_runs_the_products_shim_with_the_command_as_its_argument(monkeypatch):
    # arrange: capture the argv the step really streams, so the stamp is not mistaken for the command run
    argvs: list[list[str]] = []
    monkeypatch.setattr("simplon.kernel.steps.run_stream",
                        lambda argv, on_line: (argvs.append(list(argv)), on_line("building"), 7)[2])
    ctx = product.StepFactoryContext.for_shim("demo", "/repo/demo.sh", manifest_load(_DEPS_MANIFEST))

    # act
    outcome = ctx.step_factory("install").run()

    # assert: `<script> <cmd>`, with the real rc and the streamed output carried back
    assert argvs == [["/repo/demo.sh", "install"]]
    assert outcome.rc == 7
    assert outcome.output == "building"


def test_a_shim_built_plan_keeps_the_tree_that_an_unstamped_factory_loses(monkeypatch):
    """The A/B of #42, in one test: the SAME plan, dispatched with the same runner, keeps or loses its
    tree purely on whether the factory stamped each step. Losing it drops every subtree's
    `stop_on_failure`, which is why the scaffolded factory now uses `for_shim`."""
    # arrange
    captured: list = []
    monkeypatch.setattr(product, "dispatch", lambda p: (captured.append(p), 0)[1])
    mf = manifest_load(_DEPS_MANIFEST)
    unstamped, _ = _factory()

    # act: once through the kernel's stamping factory, once through one that names nothing
    product.run_command("bringup", mf, product.StepFactoryContext.for_shim("demo", "/repo/demo.sh", mf))
    product.run_command("bringup", mf, product.StepFactoryContext("demo", unstamped))

    # assert
    assert captured[0].usable_tree() is not None
    assert captured[1].usable_tree() is None


def test_a_dropped_plan_tree_is_warned_about_before_the_first_step_runs(monkeypatch, capsys):
    """The warning is the only signal that a manifest's stop_on_failure was voided, and it used to surface
    lazily - at the first failure, or after the last step - i.e. buried in the run's own output. The
    verdict is decided when the pipeline is built, so it is asked for there."""
    # arrange: a factory that stamps nothing, and a dispatch that marks where the run begins
    monkeypatch.setattr(product, "dispatch", lambda p: (print("DISPATCHED", flush=True), 0)[1])
    unstamped, _ = _factory()
    ctx = product.StepFactoryContext("demo", unstamped)

    # act
    product.run_command("bringup", manifest_load(_DEPS_MANIFEST), ctx)

    # assert: warned above the run, not inside it
    out = capsys.readouterr().out
    assert "does not pair with the steps that will run" in out
    assert out.index("does not pair") < out.index("DISPATCHED")


# --- si#580: a dependency named by its group path runs THAT command -----------------------------------------
# `toolchain` is owned by `build` and `support`, so it has no flat CLI alias and the step has to reach it by
# its group path. `lint` is a collapsed flat group's one member and `pack` a group-default namesake; each is
# also owned by another group, so each is depended on by its path, and each is invoked by the CLI's own
# spelling of that command rather than by the words of the path.

_QUALIFIED_MANIFEST = """
words: 2
commands:
  t: { impl: "demo.impls:t", help: "Build the toolchain image." }
  p: { impl: "demo.impls:p", help: "Pin the toolchain." }
  l: { impl: "demo.impls:l", help: "Lint." }
  k: { impl: "demo.impls:k", help: "Pack." }

ci:
  build:
    tasks:
      toolchain: { command: t }
  lint:
    tasks:
      lint: { command: l, level: system, type: functional }
  pack:
    tasks:
      pack: { command: k, level: system, type: functional }
      diff: { command: k, help: "Diff." }
  test:
    tasks:
      lint: { command: l, level: system, type: functional, help: "Lint the tests." }
      pack: { command: k, level: system, type: functional, help: "Pack the tests." }
support:
  tasks:
    toolchain: { command: p }
cd:
  deploy:
    tasks:
      dev: { help: "Bring up a dev box.", depends_on: ["build toolchain", "lint lint", "pack pack"] }
"""


@pytest.mark.parametrize("factory", ["shim", "module"])
def test_a_qualified_dependency_runs_the_command_its_group_path_names(monkeypatch, factory):
    # arrange: capture the pipeline and the argv each of its steps really streams
    argvs: list[list[str]] = []
    captured: list = []
    monkeypatch.setattr("simplon.kernel.steps.run_stream",
                        lambda argv, on_line: (argvs.append(list(argv)), 0)[1])
    monkeypatch.setattr(product, "dispatch", lambda p: (captured.append(p), 0)[1])
    monkeypatch.setattr(product.sys, "executable", "/venv/bin/python")
    mf = manifest_load(_QUALIFIED_MANIFEST)
    ctx = (product.StepFactoryContext.for_shim("demo", "/repo/demo.sh", mf) if factory == "shim"
           else product.StepFactoryContext.for_module("demo", "orchestrator", mf))
    head = ["/repo/demo.sh"] if factory == "shim" else ["/venv/bin/python", "-u", "-m", "orchestrator"]

    # act
    product.run_command("dev", mf, ctx, group="deploy")
    for step in captured[0].steps:
        step.run()

    # assert: each step is stamped with, described by and runs the command its group path names
    steps = captured[0].steps
    assert [step.command for step in steps] == ["build.toolchain", "lint.lint", "pack.pack"]
    assert [step.help for step in steps] == ["Build the toolchain image.", "Lint.", "Pack."]
    assert argvs == [[*head, "build", "toolchain"], [*head, "lint"], [*head, "pack"]]
    assert captured[0].usable_tree() is not None


# --- for_module: the steps of a plan are Python, not a second trip through the shim ------------------

def test_for_module_runs_the_products_module_with_this_interpreter(monkeypatch):
    """A shim exists to BOOTSTRAP - make a venv, install requirements, exec Python. By the time a plan
    is being run, all of that has happened and this process IS the venv's Python, so re-entering
    through the shell script repeats the bootstrap and, worse, forces every product to know which of
    `<product>.sh` and `<product>.cmd` this host can execute. cleon's Windows cell died on exactly that
    (`WinError 193: %1 is not a valid Win32 application`) on the first run that ever reached it."""
    argvs: list[list[str]] = []
    monkeypatch.setattr("simplon.kernel.steps.run_stream",
                        lambda argv, on_line: (argvs.append(list(argv)), on_line("building"), 3)[2])
    monkeypatch.setattr(product.sys, "executable", "/venv/bin/python")
    ctx = product.StepFactoryContext.for_module("demo", "orchestrator", manifest_load(_DEPS_MANIFEST))

    outcome = ctx.step_factory("install").run()

    assert argvs == [["/venv/bin/python", "-u", "-m", "orchestrator", "install"]]
    assert outcome.rc == 3
    assert outcome.output == "building"


def test_for_module_stamps_the_step_exactly_as_for_shim_does():
    """The stamp is what lets the kernel verify leaf-to-step pairing; losing it drops the plan tree and
    every subtree's `stop_on_failure` with it (#42). Changing HOW a step is spawned must not change
    what it is."""
    ctx = product.StepFactoryContext.for_module("demo", "orchestrator", manifest_load(_DEPS_MANIFEST))

    step = ctx.step_factory("install")

    assert step.command == "build.install"
    assert step.label == "install"


def test_for_module_falls_back_to_the_bare_name_like_the_shim_factory():
    ctx = product.StepFactoryContext.for_module("demo", "orchestrator",
                                                manifest_load(_TWO_ALLS_MANIFEST))

    assert ctx.step_factory("all").command == "all"
