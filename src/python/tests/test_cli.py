"""Unit tests for the Typer binding layer (simplon.cli.assemble): the manifest -> Typer wiring exercised
on a SYNTHETIC manifest so the assembly is validated independently of any product's command set. Covers
the sub-app-per-group shape, the hidden flat back-compat aliases, the single-member flat-group collapse,
the ambiguous-name no-alias rule, the passthrough context settings, and the product-named CD panel.

The impls are a hermetic in-memory module registered in sys.modules, so `manifest.resolve_impl` resolves
each `module:function` ref to a real, identity-checkable callable without touching the filesystem or any
product. AAA throughout.
"""
import sys
import textwrap
import types

import click
import pytest
import typer
from typer.main import get_command
from typer.testing import CliRunner

from simplon import cli
from simplon.model import work
from simplon.manifest import load as manifest
from simplon.manifest import treeform


def _impls_module():
    """A throwaway module exposing the callables the synthetic manifest's impl refs point at, so identity
    of the registered callback can be asserted."""
    mod = types.ModuleType("demo_impls")
    for fn_name in ("fmt", "lint", "build", "unit", "test_all", "up", "deploy_all"):
        def make(n):
            def _fn():
                return n
            _fn.__name__ = n
            return _fn
        setattr(mod, fn_name, make(fn_name))
    return mod


_MANIFEST = """
product: demo
words: 2
commands:
  fmt: { impl: "demo_impls:fmt", help: "Format the sources." }
  lint: { impl: "demo_impls:lint", help: "Lint the sources." }
  build: { impl: "demo_impls:build", help: "Build the artefacts." }
  unit: { impl: "demo_impls:unit", help: "Unit gate.", passthrough_args: true }
  all: { impl: "demo_impls:test_all", help: "Every test stage." }
  up: { impl: "demo_impls:up", help: "Deploy up." }
  deploy-all: { impl: "demo_impls:deploy_all", help: "Full bring-up." }

ci:
  code:
    tasks:
      fmt: { command: "fmt" }
      lint: { command: "lint", level: system, type: functional }
  build:
    tasks:
      build: { command: "build" }
  test:
    tasks:
      unit: { command: "unit", level: unit, type: functional }
      all: { command: "all", level: system, type: functional }
cd:
  deploy:
    tasks:
      up: { command: "up" }
      all: { command: "deploy-all" }
"""


@pytest.fixture
def assembled():
    """Register the impls module, load the manifest, and assemble a fresh Typer app under product 'demo'."""
    sys.modules["demo_impls"] = _impls_module()
    try:
        import typer

        app = typer.Typer(add_completion=False, no_args_is_help=True, help="demo root")
        cli.assemble(app, manifest.load(_MANIFEST), product="demo")
        yield app
    finally:
        del sys.modules["demo_impls"]


def _flat(app):
    """Map of top-level flat command name -> its CommandInfo (the app-level registrations)."""
    return {c.name: c for c in app.registered_commands}


def _groups(app):
    """Map of sub-app group name -> its TyperInfo (the app-level group registrations)."""
    return {g.name: g for g in app.registered_groups}


def test_a_non_flat_group_becomes_a_sub_app(assembled):
    # arrange / act
    groups = _groups(assembled)

    # assert: code, test and deploy are sub-apps; the single-member 'build' group is NOT (it collapses).
    assert set(groups) == {"code", "test", "deploy"}


def test_a_grouped_command_gets_a_hidden_flat_back_compat_alias_on_the_same_callback(assembled):
    # arrange
    flat = _flat(assembled)

    # act: the deploy group's 'up' also registers as a hidden top-level alias.
    alias = flat["up"]

    # assert: hidden, and bound to the exact same callable resolved from the manifest impl.
    assert alias.hidden is True
    # `is` on the raw impl no longer holds: assemble WRAPS a leaf so the manifest's params:/with: apply
    # and the body's return value becomes the exit code (netctl#1444). `functools.wraps` keeps the
    # binding provable, and the flat alias must still be the SAME wrapper as the grouped registration -
    # two wrappers would mean two callbacks that could drift.
    assert alias.callback.__wrapped__ is sys.modules["demo_impls"].up
    assert alias.callback is _group_command(assembled, "deploy", "up").callback


def test_a_single_member_flat_group_is_one_visible_top_level_command_not_a_sub_app(assembled):
    # arrange
    flat = _flat(assembled)
    groups = _groups(assembled)

    # assert: 'build' is a VISIBLE flat command and has no sub-app.
    assert "build" not in groups
    assert flat["build"].hidden is False
    assert flat["build"].callback.__wrapped__ is sys.modules["demo_impls"].build


def test_a_name_owned_by_several_groups_gets_no_flat_alias(assembled):
    # arrange
    flat = _flat(assembled)

    # assert: 'all' lives in both test and deploy, so it has NO flat top-level form; only its group members
    # exist under each sub-app.
    assert "all" not in flat
    test_members = {c.name for c in _groups(assembled)["test"].typer_instance.registered_commands}
    deploy_members = {c.name for c in _groups(assembled)["deploy"].typer_instance.registered_commands}
    assert "all" in test_members and "all" in deploy_members


def test_a_passthrough_command_carries_the_forwarding_context_settings(assembled):
    # arrange: 'unit' is declared passthrough_args, registered under the test sub-app.
    unit = next(c for c in _groups(assembled)["test"].typer_instance.registered_commands if c.name == "unit")

    # assert: it forwards unknown trailing args to its underlying tool.
    assert unit.context_settings == {"allow_extra_args": True, "ignore_unknown_options": True}


def test_the_panels_are_by_purpose_not_by_environment(assembled):
    # arrange
    groups = _groups(assembled)

    # act / assert (si#1188): the env-first deploy group is on "Per environment", the agnostic code group
    # among the plain commands.
    assert groups["deploy"].rich_help_panel == "Per environment"
    assert groups["code"].rich_help_panel == "Commands"


def test_the_assembled_app_compiles_to_a_click_tree_with_the_expected_top_level_nodes(assembled):
    # arrange / act: compile the Typer app to its Click command tree (what the user actually invokes).
    root = get_command(assembled)
    ctx = click.Context(root, info_name="demo")
    names = set(root.list_commands(ctx))

    # assert: the three sub-apps, the collapsed flat 'build', and the hidden flat aliases are all present;
    # the ambiguous 'all' is absent as a flat node.
    assert {"code", "test", "deploy", "build", "up", "fmt", "lint"} <= names
    assert "all" not in names


# --- group-default-command (#592 D4): a multi-member group named after one of its members ---------------

_GD_MANIFEST = """
product: demo
words: 2
commands:
  build: { impl: "gd_impls:build", help: "Build the images." }
  diff: { impl: "gd_impls:diff", help: "Show the schema diff." }
  docs: { impl: "gd_impls:docs", help: "Render the docs." }
  package: { impl: "gd_impls:package", help: "Package the images." }

ci:
  build:
    tasks:
      build: { command: "build" }
      diff: { command: "diff" }
      docs: { command: "docs" }
  package:
    tasks:
      package: { command: "package" }
"""


def _gd_impls_module(calls: list[str]):
    """Impls that RECORD their invocation, so a bare group token running its namesake member's callback is
    observable end-to-end (via CliRunner), not just by structural introspection."""
    mod = types.ModuleType("gd_impls")
    for fn_name in ("build", "diff", "docs", "package"):
        def make(n):
            def _fn():
                calls.append(n)
            _fn.__name__ = n
            return _fn
        setattr(mod, fn_name, make(fn_name))
    return mod


@pytest.fixture
def gd_assembled():
    """Assemble a demo app whose `build` group is the group-default shape (build/diff/docs), recording
    every impl invocation in `calls`."""
    import typer

    calls: list[str] = []
    sys.modules["gd_impls"] = _gd_impls_module(calls)
    try:
        app = typer.Typer(add_completion=False, no_args_is_help=True, help="demo root")
        cli.assemble(app, manifest.load(_GD_MANIFEST), product="demo")
        yield app, calls
    finally:
        del sys.modules["gd_impls"]


def test_the_words_a_qualified_dependency_runs_reach_its_own_command_on_the_assembled_cli():
    """si#580: a qualified `depends_on` entry names a command whose bare name several groups own, so it has
    no flat alias - the step runs `Manifest.argv_for` its plan word instead. This asks the ASSEMBLED app,
    not the manifest, whether those words run that command and not its namesake: an ordinary member, a
    collapsed flat group's one member and a group-default namesake, each also owned by another group."""
    from simplon.kernel import product

    # arrange: every impl records the name it was registered under
    calls: list[str] = []
    mod = types.ModuleType("q_impls")
    for fn_name in ("toolchain", "pin", "lint", "lint_tests", "pack", "pack_tests", "diff"):
        def make(n):
            def _fn():
                calls.append(n)
            _fn.__name__ = n
            return _fn
        setattr(mod, fn_name, make(fn_name))
    text = """
words: 2
commands:
  toolchain: { impl: "q_impls:toolchain", help: "t" }
  pin: { impl: "q_impls:pin", help: "p" }
  lint: { impl: "q_impls:lint", help: "l" }
  lint-tests: { impl: "q_impls:lint_tests", help: "lt" }
  pack: { impl: "q_impls:pack", help: "k" }
  pack-tests: { impl: "q_impls:pack_tests", help: "kt" }
  diff: { impl: "q_impls:diff", help: "d" }
ci:
  build:
    tasks:
      toolchain: { command: toolchain }
      all: { help: "All.", depends_on: ["build toolchain", "lint lint", "pack pack"] }
  lint:
    tasks:
      lint: { command: lint, level: system, type: functional }
  pack:
    tasks:
      pack: { command: pack }
      diff: { command: diff }
  test:
    tasks:
      lint: { command: lint-tests, level: system, type: functional }
      pack: { command: pack-tests, level: system, type: functional }
support:
  tasks:
    toolchain: { command: pin }
"""
    sys.modules["q_impls"] = mod
    try:
        mf = manifest.load(text)
        app = typer.Typer(add_completion=False, no_args_is_help=True)
        cli.assemble(app, mf, product="demo",
                     step_context=product.StepFactoryContext.for_shim("demo", "/repo/demo.sh", mf))

        # act: run each planned leaf by the words its step would run
        for word in mf.plan_for("all", group="build"):
            result = CliRunner().invoke(app, list(mf.argv_for(word)))
            assert result.exit_code == 0, (word, result.output)
    finally:
        del sys.modules["q_impls"]

    # assert: each reached the command its group path names, never its namesake
    assert calls == ["toolchain", "lint", "pack"]


def test_a_group_default_group_is_registered_as_a_sub_app(gd_assembled):
    # arrange
    app, _ = gd_assembled

    # act / assert: unlike the single-member flat collapse, a group-default group IS a sub-app (so its
    # siblings are reachable as subcommands); the single-member `package` still collapses to a flat command
    groups = _groups(app)
    assert "build" in groups
    assert "package" not in groups


def test_a_bare_group_default_token_runs_the_namesake_member_not_group_help(gd_assembled):
    # arrange
    app, calls = gd_assembled

    # act: invoke the bare group token with no subcommand
    result = CliRunner().invoke(app, ["build"])

    # assert: the namesake `build` member ran as the default action (it did NOT fall through to group help)
    assert result.exit_code == 0, result.output
    assert calls == ["build"]


def test_a_group_default_sibling_dispatches_as_a_subcommand(gd_assembled):
    # arrange
    app, calls = gd_assembled

    # act: `demo build diff` runs the sibling, not the namesake default
    result = CliRunner().invoke(app, ["build", "diff"])

    # assert
    assert result.exit_code == 0, result.output
    assert calls == ["diff"]


def test_a_group_default_sibling_keeps_its_hidden_flat_back_compat_alias(gd_assembled):
    # arrange
    app, calls = gd_assembled
    flat = _flat(app)

    # assert: `diff` is registered as a HIDDEN top-level flat alias on the same callback...
    assert flat["diff"].hidden is True
    assert flat["diff"].callback.__wrapped__ is sys.modules["gd_impls"].diff
    # ...and invoking it runs the sibling
    result = CliRunner().invoke(app, ["diff"])
    assert result.exit_code == 0, result.output
    assert calls == ["diff"]


def test_a_group_default_namesake_is_neither_a_subcommand_nor_a_separate_flat_command(gd_assembled):
    # arrange
    app, _ = gd_assembled
    flat = _flat(app)

    # assert: the namesake `build` is the group's DEFAULT action only - not a top-level flat command, and
    # not registered as a `build build` subcommand (its siblings are the only subcommands)
    assert "build" not in flat
    build_sub = {c.name for c in _groups(app)["build"].typer_instance.registered_commands}
    assert build_sub == {"diff", "docs"}


# --- hidden command (netctl#1277): a plan step need not clutter --help --------------------------------

_HIDDEN_MANIFEST = """
product: demo
words: 2
commands:
  fmt: { impl: "hidden_impls:fmt", help: "Format the sources." }
  lint: { impl: "hidden_impls:lint", help: "Lint the sources." }
  package: { impl: "hidden_impls:package", help: "Package the artefacts." }

ci:
  code:
    tasks:
      fmt: { command: "fmt" }
      lint: { command: "lint", level: system, type: functional, hidden: true }
  package:
    tasks:
      package: { command: "package", hidden: true }
"""


def _hidden_impls_module():
    mod = types.ModuleType("hidden_impls")
    for fn_name in ("fmt", "lint", "package"):
        def make(n):
            def _fn():
                return n
            _fn.__name__ = n
            return _fn
        setattr(mod, fn_name, make(fn_name))
    return mod


@pytest.fixture
def hidden_assembled():
    """Assemble a demo app whose `code` group has one hidden member (lint) beside a visible one (fmt), and
    whose single-member flat group `package` is itself hidden."""
    sys.modules["hidden_impls"] = _hidden_impls_module()
    try:
        import typer

        app = typer.Typer(add_completion=False, no_args_is_help=True, help="demo root")
        cli.assemble(app, manifest.load(_HIDDEN_MANIFEST), product="demo")
        yield app
    finally:
        del sys.modules["hidden_impls"]


def test_a_hidden_grouped_command_is_absent_from_its_group_listing(hidden_assembled):
    # arrange: both members still REGISTER under the group (Typer needs the registration to dispatch the
    # name at all); `hidden` is what Click's listing/`--help` rendering reads to omit a command
    code_members = {c.name: c for c in _groups(hidden_assembled)["code"].typer_instance.registered_commands}

    # assert: fmt is listed, the hidden lint sibling is marked hidden - so it drops out of `code --help`
    assert code_members["fmt"].hidden is False
    assert code_members["lint"].hidden is True


def test_a_hidden_grouped_commands_help_text_omits_it_from_the_group_listing(hidden_assembled):
    # arrange / act: render the group's own --help, the actual listing a human reads
    result = CliRunner().invoke(hidden_assembled, ["code", "--help"])

    # assert: fmt is advertised, lint is not - even though both dispatch fine (checked elsewhere)
    assert result.exit_code == 0, result.output
    assert "fmt" in result.output
    assert "lint" not in result.output


def test_a_hidden_grouped_command_keeps_its_hidden_flat_alias_and_stays_invocable(hidden_assembled):
    # arrange
    flat = _flat(hidden_assembled)

    # assert: the flat alias was always hidden regardless, and dispatches the same callback
    assert flat["lint"].hidden is True
    assert flat["lint"].callback.__wrapped__ is sys.modules["hidden_impls"].lint
    result = CliRunner().invoke(hidden_assembled, ["lint"])
    assert result.exit_code == 0, result.output


def test_a_non_hidden_grouped_commands_flat_alias_is_unaffected_by_the_hidden_flag(hidden_assembled):
    # arrange
    flat = _flat(hidden_assembled)

    # assert: fmt's flat alias is the unrelated, unconditional #147 back-compat hiding - unchanged by
    # this feature (fmt's GROUP listing entry is asserted visible above)
    assert flat["fmt"].hidden is True


def test_a_hidden_single_member_flat_group_hides_its_one_and_only_registration(hidden_assembled):
    # arrange
    flat = _flat(hidden_assembled)
    groups = _groups(hidden_assembled)

    # assert: `package` has no sub-app (collapsed) and its one registration is hidden, yet still invocable
    assert "package" not in groups
    assert flat["package"].hidden is True
    result = CliRunner().invoke(hidden_assembled, ["package"])
    assert result.exit_code == 0, result.output


# --- impl-less aggregate binding (#896): assemble synthesizes the aggregate's callback -----------------
# `bringup` is an impl-less aggregate (deps, no impl); assemble binds it to a kernel-synthesized closure
# that expands the #895 dependency plan through run_command and exits with the pipeline's rc.

_AGG_MANIFEST = """
product: demo
words: 2
commands:
  install: { impl: "agg_impls:install", help: "Install host prereqs." }
  build: { impl: "agg_impls:build", help: "Build the artefacts." }
  up: { impl: "agg_impls:up", help: "Deploy up." }
  seed: { impl: "agg_impls:seed", help: "Seed." }

ci:
  build:
    tasks:
      install: { command: "install" }
      build: { command: "build" }
cd:
  deploy:
    tasks:
      up: { command: "up" }
      seed: { command: "seed" }
      bringup: { help: "Full bring-up.", depends_on: ["build", "up", "seed"] }
"""


def _agg_impls_module():
    mod = types.ModuleType("agg_impls")
    for fn_name in ("install", "build", "up", "seed"):
        def make(n):
            def _fn():
                return n
            _fn.__name__ = n
            return _fn
        setattr(mod, fn_name, make(fn_name))
    return mod


@pytest.fixture
def agg_assembled(monkeypatch):
    """Assemble a demo app whose manifest declares the `bringup` aggregate, injecting a fake
    StepFactoryContext that records every planned command and succeeds - so invoking the aggregate is
    observable end-to-end without a subprocess or the TUI (dispatch is forced headless-free by the fake
    steps; the steps themselves are instant)."""
    import typer

    from simplon.kernel import product
    from simplon.kernel.steps import Outcome, Step, run_headless

    monkeypatch.setattr(product, "dispatch", run_headless)
    built: list[str] = []

    def step_factory(cmd: str) -> Step:
        built.append(cmd)
        return Step(label=cmd, action=lambda: Outcome(rc=0, output=""))

    step_ctx = product.StepFactoryContext("demo", step_factory)
    sys.modules["agg_impls"] = _agg_impls_module()
    try:
        app = typer.Typer(add_completion=False, no_args_is_help=True, help="demo root")
        cli.assemble(app, manifest.load(_AGG_MANIFEST), product="demo", step_context=step_ctx)
        yield app, built
    finally:
        del sys.modules["agg_impls"]


def test_an_impl_less_aggregate_registers_under_its_group_with_a_hidden_flat_alias(agg_assembled):
    # arrange
    app, _ = agg_assembled

    # assert: registration behaviour is unchanged - a subcommand of its group plus a hidden flat alias
    deploy_members = {c.name for c in _groups(app)["deploy"].typer_instance.registered_commands}
    assert "bringup" in deploy_members
    flat = _flat(app)
    assert flat["bringup"].hidden is True


def test_invoking_an_aggregate_runs_its_dependency_plan_and_exits_zero(agg_assembled):
    # arrange
    app, built = agg_assembled

    # act: the hidden flat alias dispatches the synthesized callback
    result = CliRunner().invoke(app, ["bringup"])

    # assert: the plan's leaves were built as steps in dependency order and the run exited 0
    assert result.exit_code == 0, result.output
    assert built == ["build", "up", "seed"]


def test_assemble_fails_loudly_when_an_aggregate_manifest_gets_no_step_context():
    # arrange: the same manifest, but the product forgot to inject its StepFactoryContext
    import typer

    sys.modules["agg_impls"] = _agg_impls_module()
    try:
        app = typer.Typer(add_completion=False, no_args_is_help=True, help="demo root")

        # act / assert: assembly (not first invocation) rejects the unbindable aggregate
        with pytest.raises(ValueError, match="'deploy.bringup' is an impl-less aggregate"):
            cli.assemble(app, manifest.load(_AGG_MANIFEST), product="demo")
    finally:
        del sys.modules["agg_impls"]


def test_the_aggregates_help_line_is_its_synthesized_callbacks_docstring(agg_assembled):
    # arrange
    app, _ = agg_assembled

    # assert: Typer renders the spec's help from the closure docstring
    bringup = next(c for c in _groups(app)["deploy"].typer_instance.registered_commands
                   if c.name == "bringup")
    assert bringup.callback.__doc__ == "Full bring-up."


# --- a leaf's docstring chain: command help, then the body's docstring (netctl#1469 spec 3.7), the same
# chain `taskgen._docstring` renders into the generated module. `_bound` is exercised directly rather
# than through `assemble`, mirroring `test_taskgen.py`'s direct `_docstring` case: `manifest.load()`
# itself never produces a command with empty help (rule 3 requires one somewhere in the chain), so the
# fallback link is only reachable by constructing a `Task` by hand. ------------------------------

def test_bound_renders_the_commands_own_help_over_its_bodys_docstring():
    # arrange: `functools.wraps` copies the body's docstring onto the wrapper unconditionally - the exact
    # drift `test_mechanism_parity` exists to catch. The command's own help must win over it regardless.
    def body():
        """The body's own docstring, which must lose to the command's help."""

    spec = work.Task(impl="demo_impls:body", help="The command's own help.")

    # act
    wrapped = cli._bound(body, spec, where="demo cmd")

    # assert
    assert wrapped.__doc__ == "The command's own help."


def test_bound_falls_back_to_the_bodys_docstring_when_the_command_declares_none():
    # arrange: the shape a task nobody described would take (netctl#1469 spec 3.7's last resort link)
    def body():
        """The body's own docstring, used only when nothing else describes it."""

    spec = work.Task(impl="demo_impls:body", help="")

    # act
    wrapped = cli._bound(body, spec, where="demo cmd")

    # assert
    assert wrapped.__doc__ == "The body's own docstring, used only when nothing else describes it."


def test_bound_turns_a_body_that_exits_0_without_writing_its_test_result_into_rc_1(tmp_path, monkeypatch):
    # arrange: si#344 C.3 - the assembled path holds the same check the generated module wraps its call in
    from simplon.manifest import context
    from simplon.manifest.context import ProductContext
    (tmp_path / "demo.yaml").write_text(
        "product: demo\nwords: 2\nartifacts:\n  checked: { kind: test-result, path: build/test/app.json }\n",
        encoding="utf-8")
    monkeypatch.setattr(context, "_current", ProductContext("demo", tmp_path, tmp_path / "demo.yaml"))

    def body():
        return 0

    spec = work.Task(impl="demo_impls:body", help="h", produces={"test-result": ("checked",)})
    wrapped = cli._bound(body, spec, where="demo cmd")

    # act
    with pytest.raises(typer.Exit) as exited:
        wrapped()

    # assert
    assert exited.value.exit_code == 1


def test_bound_hands_a_body_the_names_bound_to_its_list_port(tmp_path, monkeypatch):
    # arrange: si#553 - a port with no `param` reaches the body through `bound.names`
    from simplon.manifest import bound, context
    from simplon.manifest.context import ProductContext
    from simplon.model.artifactschema import Port
    monkeypatch.setattr(context, "_current", ProductContext("demo", tmp_path, tmp_path / "demo.yaml"))
    seen = []

    def body():
        seen.append(bound.names("files"))
        return 0

    spec = work.Task(impl="demo_impls:body", help="h", consumes={"files": ("a", "b")},
                               ports=(Port("files", "input", "file", "", ()),))
    wrapped = cli._bound(body, spec, where="demo cmd")

    # act
    with pytest.raises(typer.Exit) as exited:
        wrapped()

    # assert
    assert exited.value.exit_code == 0
    assert seen == [("a", "b")]
    assert bound.names("files") is None


# --- one impl bound to several commands (netctl#1406) ---------------------------------------------------


_SHARED_MANIFEST = """
product: demo
words: 2
commands:
  system:
    impl: "demo_impls:unit"
    help: "SYSTEM gate: the system suite against the running lab."
  smoke: { impl: "demo_impls:unit", help: "SMOKE gate: the fastest reachability check." }
  lint: { impl: "demo_impls:lint", help: "Lint the sources." }

ci:
  test:
    tasks:
      system: { command: "system", level: system, type: functional }
      smoke: { command: "smoke", level: system, type: functional }
      lint: { command: "lint", level: system, type: functional }
"""


@pytest.fixture
def shared_impl_app():
    """A manifest where TWO commands point at the SAME impl - the shape a kernel suite runner produces,
    one callback backing every declared test level and identifying itself by the name it was invoked as."""
    sys.modules["demo_impls"] = _impls_module()
    try:
        import typer

        app = typer.Typer(add_completion=False, no_args_is_help=True, help="demo root")
        cli.assemble(app, manifest.load(_SHARED_MANIFEST), product="demo")
        yield app
    finally:
        del sys.modules["demo_impls"]


def _group_command(app, group, name):
    sub = next(g.typer_instance for g in app.registered_groups if g.name == group)
    return next(c for c in sub.registered_commands if c.name == name)


def test_assemble_takes_help_from_the_manifest_for_commands_sharing_one_impl(shared_impl_app):
    # arrange: both commands resolve to the same callable, so its single docstring cannot describe both
    system = _group_command(shared_impl_app, "test", "system")
    smoke = _group_command(shared_impl_app, "test", "smoke")

    # act
    rendered = (get_command(shared_impl_app).commands["test"].commands["system"].get_short_help_str(200),
                get_command(shared_impl_app).commands["test"].commands["smoke"].get_short_help_str(200))

    # assert: each renders its OWN manifest help, not the shared docstring
    # Two commands sharing one impl now get their OWN wrapper each, and that is the stronger property:
    # a wrapper carries that command's `params:` and its `with:` pins, so sharing one would make #1406's
    # `gate(name="system")` next to `gate(name="smoke")` impossible. What must be shared is the BODY.
    assert system.callback is not smoke.callback
    assert system.callback.__wrapped__ is smoke.callback.__wrapped__
    assert rendered[0].startswith("SYSTEM gate")
    assert rendered[1].startswith("SMOKE gate")


def test_assemble_leaves_an_unshared_impls_help_to_its_docstring(shared_impl_app):
    # arrange / act: a command whose impl only IT uses must be untouched by the rule above
    lint = _group_command(shared_impl_app, "test", "lint")

    # assert: no help override was applied, so Typer still reads the callback's own docstring
    assert lint.help is None


# --- assemble(skip=...): the hybrid while the migration runs (netctl#1444) ----------------------------

_HYBRID = """
words: 2
commands:
  unit: { impl: "simplon.test_impls:nullary", help: "One gate." }
  report: { impl: "simplon.test_impls:no_context", help: "Merge the results." }
  commit: { impl: "simplon.test_impls:no_context", help: "Commit." }

ci:
  test:
    tasks:
      unit: { command: "unit", level: unit, type: functional }
      report: { command: "report", level: system, type: functional }
  git:
    tasks:
      commit: { command: "commit" }
"""


def test_a_skipped_group_is_not_registered_at_all():
    # arrange: the product's generated module already owns `test`, so this assembly must leave it alone -
    # both registering it would have two add_typer calls under one name and one would win silently
    mf = manifest.load(_HYBRID)
    app = typer.Typer(add_completion=False)

    # act
    cli.assemble(app, mf, product="sample",
                 skip=frozenset({("test", "unit"), ("test", "report")}))

    # assert: `git` is here, `test` is not, and neither are the skipped flat aliases
    root = get_command(app)
    ctx = click.Context(root)
    assert root.get_command(ctx, "git") is not None
    assert root.get_command(ctx, "test") is None
    assert root.get_command(ctx, "unit") is None
    assert root.get_command(ctx, "commit") is not None


def test_skipping_a_group_only_in_part_is_rejected():
    # arrange: half a group would make both mechanisms register a sub-app under one name; Click keeps one
    # and the other's members vanish with nothing raised
    mf = manifest.load(_HYBRID)

    # act / assert
    with pytest.raises(ValueError, match="in part"):
        cli.assemble(typer.Typer(add_completion=False), mf, product="sample",
                     skip=frozenset({("test", "unit")}))


def test_skipping_a_group_the_manifest_does_not_declare_is_rejected():
    # arrange: a stale entry would silently protect nothing
    mf = manifest.load(_HYBRID)

    # act / assert
    with pytest.raises(ValueError, match="tset"):
        cli.assemble(typer.Typer(add_completion=False), mf, product="sample",
                     skip=frozenset({("tset", "unit")}))


def test_skipping_nothing_is_the_default_and_assembles_everything():
    # arrange / act
    app = typer.Typer(add_completion=False)
    cli.assemble(app, manifest.load(_HYBRID), product="sample")

    # assert
    root = get_command(app)
    assert root.get_command(click.Context(root), "test") is not None


# --- what assemble owes a framework-free body (netctl#1444) -------------------------------------------

_RC_MANIFEST = """
product: demo
words: 2
commands:
  ok: { impl: "rc_impls:ok", help: "Succeed." }
  fail: { impl: "rc_impls:fail", help: "Fail with 3." }
  chatty: { impl: "rc_impls:chatty", help: "Return something that is not an exit code." }

ci:
  code:
    tasks:
      ok: { command: "ok" }
      fail: { command: "fail" }
      chatty: { command: "chatty" }
"""


@pytest.fixture
def rc_app():
    mod = types.ModuleType("rc_impls")
    mod.ok = lambda: None
    mod.fail = lambda: 3
    mod.chatty = lambda: "done"
    for name in ("ok", "fail", "chatty"):
        getattr(mod, name).__name__ = name
    sys.modules["rc_impls"] = mod
    try:
        app = typer.Typer(add_completion=False, no_args_is_help=True)
        cli.assemble(app, manifest.load(_RC_MANIFEST), product="demo")
        yield app
    finally:
        sys.modules.pop("rc_impls", None)


def test_a_body_that_returns_an_exit_code_exits_with_it(rc_app):
    # arrange: Click DISCARDS a callback's return value in standalone mode - only a raised typer.Exit sets
    # the code. A framework-free body (`return rc`) bound raw therefore produced a CLI that always exited
    # 0 however it failed, which is what this coupling exists to stop.
    runner = CliRunner()

    # act
    result = runner.invoke(rc_app, ["code", "fail"])

    # assert
    assert result.exit_code == 3


def test_a_body_that_returns_none_exits_zero(rc_app):
    # arrange / act
    result = CliRunner().invoke(rc_app, ["code", "ok"])

    # assert
    assert result.exit_code == 0


def test_a_body_returning_something_that_is_not_an_exit_code_is_ignored_rather_than_fatal(rc_app):
    # arrange: assemble binds whatever body a product ALREADY wrote, and Click has always thrown those
    # values away - so a body returning a log line is not a defect, it is one written when the return
    # value could not matter. Raising on it would turn a working CLI into a crashing one on upgrade.
    # act
    result = CliRunner().invoke(rc_app, ["code", "chatty"])

    # assert
    assert result.exit_code == 0


_PRESENTED_MANIFEST = """
product: demo
words: 2
commands:
  commit:
    impl: "pres_impls:commit"
    help: "Commit."
    params: { message: { help: "commit message", argument: true }, dry_run: { help: "preview only", short: "-n" } }
  pin: { impl: "pres_impls:pin", help: "Pin a site." }

ci:
  code:
    tasks:
      commit: { command: "commit" }
      pin: { command: "pin", with: { site: "be" } }
"""


@pytest.fixture
def presented_app():
    mod = types.ModuleType("pres_impls")

    def commit(message: str = "", dry_run: bool = False):
        return 0

    def pin(site: str):
        return 0

    mod.commit, mod.pin = commit, pin
    sys.modules["pres_impls"] = mod
    try:
        app = typer.Typer(add_completion=False, no_args_is_help=True)
        cli.assemble(app, manifest.load(_PRESENTED_MANIFEST), product="demo")
        yield app
    finally:
        sys.modules.pop("pres_impls", None)


def test_assemble_applies_the_manifests_params_block(presented_app):
    # arrange: the whole point of making bodies framework-free is that ONE body serves both mechanisms.
    # Until netctl#1444 assemble bound the raw body, so everything the `params:` block carries - help,
    # short flags, positional-ness - was silently absent on this path while the generated module had it.
    cmd = get_command(presented_app).commands["code"].commands["commit"]

    # act
    by_name = {p.name: p for p in cmd.params}

    # assert
    assert isinstance(by_name["message"], click.Argument)
    assert by_name["dry_run"].opts == ["--dry-run"] and by_name["dry_run"].secondary_opts == ["-n"] or \
           by_name["dry_run"].opts == ["--dry-run", "-n"]
    assert by_name["dry_run"].help == "preview only"


def test_a_pinned_parameter_is_absent_from_the_command_line(presented_app):
    # arrange: `with:` FIXES a parameter, so it is not a command-line parameter at all - the same rule the
    # generated module follows. A required parameter pinned this way must not resurface as an argument.
    cmd = get_command(presented_app).commands["code"].commands["pin"]

    # act / assert
    assert [p.name for p in cmd.params] == []


def test_a_with_key_naming_no_parameter_of_the_impl_is_rejected():
    # arrange: a silently ignored pin is the failure this check exists for
    text = _PRESENTED_MANIFEST.replace('with: { site: "be" }', 'with: { sight: "be" }')
    mod = types.ModuleType("pres_impls")
    mod.commit = lambda message="", dry_run=False: 0
    mod.pin = lambda site: 0
    sys.modules["pres_impls"] = mod
    try:
        app = typer.Typer(add_completion=False, no_args_is_help=True)

        # act / assert
        with pytest.raises(ValueError, match="sight"):
            cli.assemble(app, manifest.load(text), product="demo")
    finally:
        sys.modules.pop("pres_impls", None)


_NESTED_MANIFEST = """
product: demo
words: 2
commands:
  doctor: { impl: "demo_impls:lint", help: "Check the host." }
  push: { impl: "demo_impls:up", help: "Push." }

support:
  tasks:
    doctor: { command: "doctor" }
  groups:
    git:
      tasks:
        push: { command: "push" }
"""


def test_a_nested_group_hangs_from_its_parent_not_from_the_root():
    # arrange: assemble used to call add_typer(name="support.git") on the ROOT, producing one shell token
    # containing a dot - invokable only as `demo support.git push`, which no help text ever claimed
    # (netctl#1444). The generated module always nested; this is the two mechanisms agreeing again.
    sys.modules["demo_impls"] = _impls_module()
    try:
        app = typer.Typer(add_completion=False, no_args_is_help=True)
        cli.assemble(app, manifest.load(_NESTED_MANIFEST), product="demo")
        root = get_command(app)
        ctx = click.Context(root)

        # act
        support = root.get_command(ctx, "support")

        # assert
        assert [n for n in root.list_commands(ctx) if "." in n] == []
        assert "git" in support.list_commands(click.Context(support))
        assert support.get_command(click.Context(support), "git").get_short_help_str(60).startswith("git")
    finally:
        sys.modules.pop("demo_impls", None)


def test_a_nested_commands_flat_alias_carries_its_subgroup_and_runs_the_same_callback():
    # arrange: si#1060 - a bare `push` is generic enough to collide with a product's own command, so the
    # shortcut of `support git push` is `git-push`, the spelling a subgroup member had before si#867
    sys.modules["demo_impls"] = _impls_module()
    try:
        app = typer.Typer(add_completion=False, no_args_is_help=True)
        cli.assemble(app, manifest.load(_NESTED_MANIFEST), product="demo")
        flat = _flat(app)

        # act / assert
        assert flat["git-push"].hidden is True
        assert flat["git-push"].callback.__wrapped__ is sys.modules["demo_impls"].up
        assert "push" not in flat
        # a top-level group's member keeps its bare shortcut
        assert flat["doctor"].hidden is True
    finally:
        sys.modules.pop("demo_impls", None)


def test_a_bare_plan_word_naming_a_subgroup_command_runs_it_on_the_assembled_cli():
    # arrange: before si#1060 a bare word WAS its flat alias, so `push` ran as `demo push`. The alias is
    # `git-push` now, and the words a step runs must still reach the command.
    mf = manifest.load(_NESTED_MANIFEST)
    sys.modules["demo_impls"] = _impls_module()
    try:
        app = typer.Typer(add_completion=False, no_args_is_help=True)
        cli.assemble(app, mf, product="demo")

        # act
        argv = list(mf.argv_for("push"))
        result = CliRunner().invoke(app, argv)

        # assert
        assert result.exit_code == 0, (argv, result.output)
        assert argv == ["support", "git", "push"]
    finally:
        sys.modules.pop("demo_impls", None)


def test_a_bare_plan_word_whose_alias_a_subgroup_also_spells_runs_by_its_group_path():
    # arrange: measured on simplon's own manifest - `test manifest-model` is the only owner of its NAME,
    # but `support manifest model`'s shortcut is `manifest-model` too, so neither gets one. The plan word
    # `manifest-model` in `test all` must still run the command, by its group path.
    text = _NESTED_MANIFEST.replace("support:", """ci:
  code:
    tasks:
      git-push: { command: "doctor" }
support:""", 1)
    mf = manifest.load(text)
    sys.modules["demo_impls"] = _impls_module()
    try:
        app = typer.Typer(add_completion=False, no_args_is_help=True)
        cli.assemble(app, mf, product="demo")

        # act
        argv = list(mf.argv_for("git-push"))
        result = CliRunner().invoke(app, argv)

        # assert
        assert "git-push" not in _flat(app)
        assert argv == ["code", "git-push"]
        assert result.exit_code == 0, (argv, result.output)
    finally:
        sys.modules.pop("demo_impls", None)


def test_assembly_does_not_warn_about_a_lost_shortcut_on_every_invocation(capsys):
    # arrange: `code git-push` and `support git push` both spell `git-push`. `assemble` runs on every
    # command, `--help` included, and a warning there would be noise on stdout that a caller may parse;
    # the warning belongs to generate time (`taskgen.render`, decided 2026-12-11)
    text = _NESTED_MANIFEST.replace("support:", """ci:
  code:
    tasks:
      git-push: { command: "doctor" }
support:""", 1)
    sys.modules["demo_impls"] = _impls_module()
    try:
        app = typer.Typer(add_completion=False, no_args_is_help=True)

        # act
        cli.assemble(app, manifest.load(text), product="demo")
        out = capsys.readouterr().out
    finally:
        sys.modules.pop("demo_impls", None)

    # assert: no shortcut, and nothing said about it here
    assert "git-push" not in _flat(app)
    assert "shortcut" not in out


def test_assembly_says_nothing_about_shortcuts_when_none_is_lost(capsys):
    # arrange / act
    sys.modules["demo_impls"] = _impls_module()
    try:
        cli.assemble(typer.Typer(add_completion=False), manifest.load(_NESTED_MANIFEST), product="demo")
        out = capsys.readouterr().out
    finally:
        sys.modules.pop("demo_impls", None)

    # assert
    assert "shortcut" not in out


def test_a_flat_alias_that_would_shadow_a_top_level_group_is_refused_at_assembly():
    # arrange: the top-level group `git-push` and `support git push`'s shortcut are one root word
    text = _NESTED_MANIFEST.replace("support:", """ci:
  git-push:
    tasks:
      doctor: { command: "doctor" }
      push: { command: "push" }
support:""", 1)
    sys.modules["demo_impls"] = _impls_module()
    try:
        app = typer.Typer(add_completion=False, no_args_is_help=True)

        # act / assert
        with pytest.raises(ValueError, match=r"`support git push`.*`git-push`.*top-level group"):
            cli.assemble(app, manifest.load(text), product="demo")
    finally:
        sys.modules.pop("demo_impls", None)


# --- a group's declared `help:` reaches the screen (si#75) ---------------------------------------------
#
# `catalogue.yaml` has described each of its groups since the tree moved onto the platform, and until
# si#75 the two renderings synthesized `"<label> commands."` from the group TOKEN and never asked the
# node. Eight descriptions in the kernel's own catalogue were data no user could reach - the catalogue
# looked maintained, the CLI said something generic, and each half was defensible on its own. That is
# this project's recurring defect in its quietest form, so the assurances below are about the string that
# actually lands on screen, not about the wiring that puts it there.

_DECLARED_HELP_MANIFEST = """
product: demo
words: 2
commands:
  fmt: { impl: "demo_impls:fmt", help: "Format the sources." }
  up: { impl: "demo_impls:up", help: "Bring it up." }
  push: { impl: "demo_impls:up", help: "Push." }

ci:
  code:
    tasks:
      fmt: { command: "fmt" }
cd:
  deploy:
    help: "Put them into an environment."
    env_first: true
    tasks:
      up: { command: "up" }
support:
  help: "Host preflight, environment introspection and host tooling."
  groups:
    git:
      help: "Version-control helpers."
      tasks:
        push: { command: "push" }
"""


def _blurb(app: typer.Typer, *path: str) -> str:
    """The help string a group's sub-app renders, addressed the way a user types it."""
    node = get_command(app)
    for name in path:
        node = node.get_command(click.Context(node), name)
    return node.help or ""


@pytest.fixture
def declared_help_app():
    """A manifest with NO catalogue, so every `help:` below is the product's own - which is the only case
    `treeform.merge` lets a manifest state a group's shape in, and therefore the one that proves a
    product-declared description travels the same path as a platform-declared one."""
    sys.modules["demo_impls"] = _impls_module()
    try:
        app = typer.Typer(add_completion=False, no_args_is_help=True)
        cli.assemble(app, manifest.load(_DECLARED_HELP_MANIFEST), product="demo")
        yield app
    finally:
        sys.modules.pop("demo_impls", None)


def test_a_groups_declared_help_is_the_blurb_its_sub_app_renders(declared_help_app):
    # act
    blurb = _blurb(declared_help_app, "support")

    # assert: the declaration, and NOT the sentence synthesized from the group token
    assert blurb.startswith("Host preflight, environment introspection and host tooling."), blurb
    assert "support commands." not in blurb, \
        f"die Gruppe zeigt weiter den erfundenen Satz statt ihres `help:`: {blurb!r}"


def test_a_nested_groups_declared_help_reaches_its_own_sub_app(declared_help_app):
    # act: addressed as a user types it - `demo support git`, not `demo support.git`
    blurb = _blurb(declared_help_app, "support", "git")

    # assert
    assert blurb.startswith("Version-control helpers."), blurb
    assert "git commands." not in blurb, \
        f"die verschachtelte Gruppe zeigt weiter den erfundenen Satz: {blurb!r}"


def test_a_group_that_declares_no_help_keeps_the_synthesized_blurb(declared_help_app):
    # arrange: `code` declares none, and the synthesized sentence is the only description it can have -
    # dropping it would leave a group on the listing with nothing beside it at all.

    # act
    blurb = _blurb(declared_help_app, "code")

    # assert
    # si#1188: no trailing period, and no "Environment-agnostic (no env)" suffix - the panel says it
    assert blurb == "code commands", blurb


def test_a_declared_help_does_not_swallow_the_addressing_hint(declared_help_app):
    # arrange: the hint is the half no `help:` carries and the half that is not decoration - it is the
    # difference between `demo deploy up` and `demo prod deploy up`. A description that REPLACED it would
    # trade one silence for another, which is why the declaration replaces the synthesized sentence only.

    # act
    blurb = _blurb(declared_help_app, "deploy")

    # assert
    # since si#1188 as the second paragraph, which the group's own --help shows and the listing does not
    assert blurb == ("Put them into an environment.\n\n"
                     "Per environment: `demo <env> deploy <cmd>` (default dev)."), blurb


def test_every_group_the_shipped_catalogue_describes_renders_that_description():
    # arrange: the kernel's OWN catalogue against a manifest that places one command in every group it
    # declares, so all eight sub-apps are actually assembled. This is the assurance that goes red when a
    # description is declared and lands nowhere - it reads the catalogue, not a copy of it, so a group
    # added tomorrow is covered without anybody remembering to add it here.
    from simplon.manifest import catalogue as catalogue_mod

    cat = catalogue_mod.load()
    text = """
    product: demo
    words: 2
    commands:
      one: { impl: "demo_impls:fmt", help: "One." }
    ci:
      build:   { tasks: { one: { command: one, level: system, type: functional } } }
      test:    { tasks: { one: { command: one, level: system, type: functional } } }
      release: { tasks: { one: { command: one, level: system, type: functional } } }
    cd:
      deploy:  { tasks: { one: { command: one, level: system, type: functional } } }
      monitor: { tasks: { one: { command: one, level: system, type: functional } } }
    support:
      groups:
        # si#1194: declared with help and no command, so it renders only where a product places a member
        runner: { tasks: { one: { command: one, level: system, type: functional } } }
        # si#1061: likewise
        firn: { tasks: { one: { command: one, level: system, type: functional } } }
    """
    sys.modules["demo_impls"] = _impls_module()
    try:
        mf = manifest.load(textwrap.dedent(text), catalogue=cat)
        app = typer.Typer(add_completion=False, no_args_is_help=True)
        cli.assemble(app, mf, product="demo")

        # act / assert
        # the groups the command line shows: the transparent `ci`/`cd` have no CLI path (si#344)
        declared = _catalogue_help(treeform.elide_transparent(cat.groups)[0])
        assert declared, "der Katalog beschreibt keine einzige Gruppe - dann prueft dieser Test nichts"
        for path, help_text in declared.items():
            assert help_text, f"Gruppe '{path}' im Katalog traegt kein `help:`"
            blurb = _blurb(app, *path.split("."))
            assert blurb.startswith(help_text), \
                f"'{path}' zeigt {blurb!r} statt der deklarierten Beschreibung {help_text!r}"
    finally:
        sys.modules.pop("demo_impls", None)


@pytest.mark.parametrize("line,rc", [("", 2), ("""
      groups:
        firn: { tasks: { editor: { command: "support:firn-editor" } } }
    """, 0)], ids=["not-placed", "placed"])
def test_support_firn_editor_is_there_only_where_the_product_places_it(line, rc):
    """si#1061: a product that had it from the catalogue and does not place it hears that the word is gone."""
    from simplon.manifest import catalogue as catalogue_mod
    text = textwrap.dedent("""
    product: demo
    words: 2
    support:
      tasks:
        install: { command: "support:install" }
    """) + textwrap.indent(textwrap.dedent(line).strip("\n"), "  ")
    mf = manifest.load(text, catalogue=catalogue_mod.load())
    app = typer.Typer(add_completion=False, no_args_is_help=True)
    cli.assemble(app, mf, product="demo")

    result = CliRunner().invoke(app, ["support", "firn", "editor", "--help"])

    assert result.exit_code == rc, result.output
    assert ("No such command 'firn'" in result.output) == bool(rc)


def _catalogue_help(tree: dict, prefix: str = "") -> dict[str, str]:
    """Every group PATH a catalogue tree declares, mapped to the `help:` on its node."""
    out: dict[str, str] = {}
    for name, node in (tree or {}).items():
        path = f"{prefix}.{name}" if prefix else name
        out[path] = str((node or {}).get("help") or "")
        out.update(_catalogue_help((node or {}).get("groups") or {}, path))
    return out


def test_a_group_default_groups_blurb_stays_its_namesake_members_help():
    # arrange: the one group shape whose description does NOT come from the group node, and deliberately
    # so. Its bare token RUNS the namesake member, and that member's `help:` says what running it does -
    # measured against the real manifests, "Build the container images as a live split-pane pipeline" beats
    # the catalogue's "Produce the artefacts." at the very place a user is about to press return. The
    # loader already refuses a namesake with no `help:`, so this branch can never fall through to nothing.
    sys.modules["demo_impls"] = _impls_module()
    try:
        text = """
        product: demo
        words: 2
        commands:
          build: { impl: "demo_impls:build", help: "Build every image, unit gates first." }
          lint: { impl: "demo_impls:lint", help: "Lint the sources." }
        ci:
          build:
            help: "Produce the artefacts."
            tasks:
              build: { command: "build" }
              lint: { command: "lint", level: system, type: functional }
        """
        app = typer.Typer(add_completion=False, no_args_is_help=True)
        cli.assemble(app, manifest.load(textwrap.dedent(text)), product="demo")

        # act
        blurb = _blurb(app, "build")

        # assert
        assert blurb == "Build every image, unit gates first.", blurb
    finally:
        sys.modules.pop("demo_impls", None)


# --- an annotation the kernel cannot render (si#105) ---------------------------------------------------

def test_an_annotation_the_generator_cannot_write_is_dropped_rather_than_handed_to_typer():
    """`simplon.tasks.taskgen` has always emitted a bare `name=default` for a parameter whose annotation falls
    outside `signatures._ANNOTATIONS`/`_COMPOSITES`; `assemble` handed Typer the raw one, and Typer
    raises `RuntimeError: Type not yet supported: dict[str, str]` while BUILDING the command. So the same
    body assembled in one mechanism and could not be constructed at all in the other, which is the one
    thing this pair exists not to do. `with:` still binds such a parameter - that is how it is meant to
    be supplied - and left on the command line it renders as the text option the generated module
    renders."""
    # arrange
    mod = types.ModuleType("annot_impls")

    def mapped(image: str = "", env: dict[str, str] | None = None):
        return 0

    mod.mapped = mapped
    sys.modules["annot_impls"] = mod
    text = ('product: demo\nwords: 2\n'
            'commands:\n'
            '  mapped: { impl: "annot_impls:mapped", help: "A body with a mapping parameter." }\n'
            'ci:\n'
            '  build:\n'
            '    tasks:\n'
            '      mapped: { command: "mapped" }\n')
    try:
        app = typer.Typer(add_completion=False, no_args_is_help=True, help="demo root")
        cli.assemble(app, manifest.load(text), product="demo")

        # act: BUILDING the click command is the step that used to raise
        root = get_command(app)
        group = root.get_command(click.Context(root), "build")
        command = group.get_command(click.Context(group), "mapped")

        # assert: the parameter survives as the text option the generated module renders
        env = next(p for p in command.params if p.name == "env")
        assert env.opts == ["--env"] and env.type is click.STRING
    finally:
        del sys.modules["annot_impls"]


# --- an aggregate passes its own option to the leaves it plans (si#433) ---------------------------------
# simplon's `release all` stopped at its first leaf with "which release?": every leaf runs as its own
# subprocess, and nothing put the tag on their command lines. `passes: [tag]` makes `tag` an option of
# the aggregate and appends it to every planned leaf that takes it unpinned, in that LEAF's own form.

_PASS_MANIFEST = """
product: demo
words: 2
commands:
  notes: { impl: "pass_impls:notes", help: "Write the notes." }
  push: { impl: "pass_impls:push", help: "Push the image." }
  other: { impl: "pass_impls:other", help: "Takes no tag." }
  cut: { impl: "pass_impls:cut", help: "Cut the tag." }
ci:
  release:
    tasks:
      notes: { command: "notes", with: { name: "kernel-notes" } }
      push: { command: "push" }
      other: { command: "other" }
      cut: { command: "cut" }
      all: { help: "Release.", depends_on: [notes, push, other, cut], passes: [tag], stop_on_failure: true }
"""


def _pass_impls_module():
    mod = types.ModuleType("pass_impls")

    def notes(name: str = "", tag: str = "") -> int:
        return 0

    def push(tag: str = "") -> int:
        return 0

    def other() -> int:
        return 0

    def cut(tag: str) -> int:
        return 0

    for fn in (notes, push, other, cut):
        setattr(mod, fn.__name__, fn)
    return mod


def _assemble_passing(monkeypatch, text: str):
    from simplon.kernel import product
    from simplon.kernel.steps import Outcome, Step, run_headless

    monkeypatch.setattr(product, "dispatch", run_headless)
    built: list[tuple[str, tuple[str, ...]]] = []

    def step_factory(cmd: str, args: tuple[str, ...] = ()) -> Step:
        built.append((cmd, tuple(args)))
        return Step(label=cmd, action=lambda: Outcome(rc=0, output=""))

    monkeypatch.setitem(sys.modules, "pass_impls", _pass_impls_module())
    app = typer.Typer(add_completion=False, no_args_is_help=True, help="demo root")
    cli.assemble(app, manifest.load(text), product="demo",
                 step_context=product.StepFactoryContext("demo", step_factory))
    return app, built


def test_an_aggregate_hands_what_it_passes_to_every_leaf_that_takes_it_in_that_leafs_form(monkeypatch):
    # arrange
    app, built = _assemble_passing(monkeypatch, _PASS_MANIFEST)

    # act
    result = CliRunner().invoke(app, ["release", "all", "--tag", "v1.4.0"])

    # assert: an option where the leaf has one, a positional where the leaf's tag is required, nothing
    # where the leaf takes no tag - and `name`, pinned on `notes`, is not on anybody's command line
    assert result.exit_code == 0, result.output
    assert built == [("notes", ("--tag=v1.4.0",)), ("push", ("--tag=v1.4.0",)), ("other", ()),
                     ("cut", ("--", "v1.4.0"))]


def test_an_aggregate_whose_leaf_requires_what_it_passes_refuses_to_start_without_it(monkeypatch):
    # arrange
    app, built = _assemble_passing(monkeypatch, _PASS_MANIFEST)

    # act
    result = CliRunner().invoke(app, ["release", "all"])

    # assert: refused by the command line before any leaf ran, instead of stopping at the first one
    assert result.exit_code == 2, result.output
    assert built == []


def test_assemble_refuses_a_pass_no_planned_leaf_takes_unpinned(monkeypatch):
    # arrange: `name` is taken by `notes` alone, and `notes` pins it
    text = _PASS_MANIFEST.replace("passes: [tag]", "passes: [tag, name]")

    # act / assert
    with pytest.raises(ValueError, match=r"release all.*passes `name`.*no leaf it plans takes it unpinned"):
        _assemble_passing(monkeypatch, text)


def test_run_command_refuses_a_step_factory_that_cannot_take_arguments():
    # arrange: a product's own factory written before si#433 takes a command name and nothing else
    from simplon.kernel import product
    from simplon.kernel.steps import Outcome, Step

    def old_factory(cmd: str) -> Step:
        return Step(label=cmd, action=lambda: Outcome(rc=0, output=""))

    sys.modules["pass_impls"] = _pass_impls_module()
    try:
        mf = manifest.load(_PASS_MANIFEST)
    finally:
        del sys.modules["pass_impls"]

    # act / assert: said before anything runs, rather than a leaf running without its tag
    with pytest.raises(ValueError, match="step factory takes no arguments"):
        product.run_command("all", mf, product.StepFactoryContext("demo", old_factory), group="release",
                            leaf_args={"cut": ("--", "v1")})


def test_the_kernel_step_factories_append_a_leafs_arguments_to_its_argv():
    # arrange
    from simplon.kernel import product

    sys.modules["pass_impls"] = _pass_impls_module()
    try:
        mf = manifest.load(_PASS_MANIFEST)
    finally:
        del sys.modules["pass_impls"]
    shim = product.StepFactoryContext.for_shim("demo", "echo", mf)

    # act: `echo` as the shim, so the step prints the command line it was really given
    step = shim.step_factory("cut", args=("--", "v1"))
    outcome = step.run()

    # assert: the arguments follow the command name, and the identity stays the command's path, so the
    # leaf-to-step pairing still holds
    assert outcome.output.strip() == "cut -- v1"
    assert step.command == "release.cut"


def test_a_with_value_of_the_wrong_type_is_refused_before_the_body_runs():
    # arrange: cleon-firn on 0.38.0 - `with: { bootstrap: true }` reached firngen.model_binary's
    # `bootstrap: str` as Python True and died in `.strip()` with a traceback. A YAML bool for a str
    # parameter is a diagnosis at assembly, naming the key, the type and the quoted form.
    def pin(site: str) -> int:
        return 0

    text = _PRESENTED_MANIFEST.replace('with: { site: "be" }', 'with: { site: true }')
    mod = types.ModuleType("pres_impls")
    mod.commit = lambda message="", dry_run=False: 0
    mod.pin = pin
    sys.modules["pres_impls"] = mod
    try:
        app = typer.Typer(add_completion=False, no_args_is_help=True)

        # act / assert
        with pytest.raises(ValueError, match=r"site: True.*a bool.*takes a str.*quote it"):
            cli.assemble(app, manifest.load(text), product="demo")
    finally:
        sys.modules.pop("pres_impls", None)
