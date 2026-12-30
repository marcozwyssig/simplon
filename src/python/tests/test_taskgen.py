"""Unit tests for the CLI generator (simplon.tasks.taskgen, netctl#1434, retargeted to Typer in #1437):
signature introspection, `with:` binding, determinism, the drift gate, and the negative cases. Exercised
against REAL importable bodies (simplon.test_impls), because introspecting a mock would verify the mock.

Several tests import the RENDERED text and register it onto a Typer app. Asserting on the text says what
was written; asserting on the assembled Click tree says what Click made of it, and the tree is what
netctl's cli_surface golden compares. AAA throughout."""
import dataclasses
import importlib.util
import os
import sys
import textwrap

import click
import pytest
import typer
from click.testing import CliRunner
from typer.main import get_command
from typer.testing import CliRunner as TyperRunner

from simplon.model import work
from simplon.manifest import catalogue as catalogue_mod
from simplon.tasks import taskgen
from simplon.manifest import load as manifest

import ownmanifest

_MANIFEST = """
words: 2
commands:
  seed: { impl: "simplon.test_impls:seed", help: "Seed the lab." }

ci:
  lab:
    tasks:
      seed: { command: "seed", with: { sites: "zh" } }
"""


def _load(text=_MANIFEST):
    return manifest.load(text)


def _module(m, tmp_path, source="demo.yaml", product="sample", groups=None):
    """Render and import the generated module."""
    path = tmp_path / "_generated_cli.py"
    path.write_text(taskgen.render(m, source=source, product=product, groups=groups))
    spec = importlib.util.spec_from_file_location(f"_generated_cli_{abs(hash(str(path)))}", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _assembled(m, tmp_path, source="demo.yaml", product="sample", groups=None):
    """Render, import and register the module onto a fresh root app; return the Click tree.

    Asserting on the TREE rather than only on the rendered text is deliberate: the text says what was
    written, the tree says what Click made of it, and the tree is what netctl's cli_surface golden
    compares.
    """
    module = _module(m, tmp_path, source, product, groups)
    app = typer.Typer(add_completion=False)
    module.register(app, aggregate=lambda name, group: 0)
    return get_command(app)


def _sub(cmd, name):
    return cmd.get_command(click.Context(cmd), name)



# --- render: the manifest is the model, the signature comes from the body ---------------------------

def test_the_rendered_module_declares_a_command_per_manifest_entry():
    # arrange / act
    text = taskgen.render(_load(), source="demo.yaml", product="sample")

    # assert: a plain function plus its registration under the manifest's name, carrying the manifest's
    # own help as the help summary (see the docstring rule below - command help wins over the body's)
    assert "def seed(" in text
    assert "_g_lab.command(name='seed', hidden=False)(seed)" in text
    assert "'Seed the lab.'" in text


def test_the_generated_module_registers_onto_a_caller_supplied_app():
    # arrange: the product owns its ROOT app - its help blurb is its voice, and its own internal
    # commands live on it. The generated module only ADDS, which is what keeps netctl's
    # `wireguard-guard` and its `Internal` panel untouched by a regeneration.
    text = taskgen.render(_load(), source="demo.yaml", product="sample")

    # assert
    assert "def register(app: typer.Typer, *, aggregate: object = None) -> None:" in text
    assert "from invoke" not in text
    assert "@task" not in text


def test_the_signature_comes_from_the_body_not_from_the_manifest():
    # arrange: the manifest names neither `sites` nor `dry_run`
    text = taskgen.render(_load(), source="demo.yaml", product="sample")

    # assert: introspected and typed from the body - an UNANNOTATED default makes Typer read a bool as a
    # text option. `sites` is fixed by `with:`, so it is not on the command line at all (netctl#1442).
    assert "def seed(ctx: typer.Context, dry_run: bool = False)" in text
    assert "sites" not in text.split("def register")[0].split("def seed")[1].split(")")[0]


def test_the_wrapper_delegates_to_the_impl_by_keyword_and_raises_the_rc():
    # arrange / act
    text = taskgen.render(_load(), source="demo.yaml", product="sample")

    # assert: the body returns an int; the WRAPPER is what knows about process exit codes. The pinned
    # `sites` is passed as its LITERAL - it never reached the command line, so there is no variable in
    # scope to forward (netctl#1442).
    assert ("raise typer.Exit(_rc(simplon.test_impls.seed(ctx, sites='zh', dry_run=dry_run)))"
            in text)


def test_rendering_twice_is_byte_identical():
    # arrange: the drift gate compares TEXT, so a non-deterministic render makes it useless
    m = _load()

    # act / assert
    assert taskgen.render(m, source="demo.yaml", product="sample") == taskgen.render(m, source="demo.yaml", product="sample")


def test_the_rendered_module_imports_and_assembles_a_real_click_tree(tmp_path):
    # arrange / act: the point of committing generated code is that it IS code - so prove it runs
    root = _assembled(_load(), tmp_path)

    # assert: reachable as `lab seed`, with the introspected parameters on it - minus the one `with:`
    # pinned
    group = root.get_command(click.Context(root), "lab")
    leaf = group.get_command(click.Context(group), "seed")
    assert [p.name for p in leaf.params] == ["dry_run"]


def test_a_command_name_with_a_dash_becomes_a_legal_identifier(tmp_path):
    # arrange: `disk-guard` is not a Python name, but the TASK must keep the dashed name
    m = _load("""
words: 2
commands:
  disk-guard: { impl: "simplon.test_impls:seed", help: "Guard the disk." }

support:
  tasks:
    disk-guard: { command: "disk-guard" }
""")

    # act
    text = taskgen.render(m, source="demo.yaml", product="sample")

    # assert
    assert "def disk_guard(" in text
    assert "command(name='disk-guard', hidden=False)(disk_guard)" in text


def test_a_variadic_body_renders_a_command_with_no_declared_parameters():
    # arrange: neither Click nor Typer binds *args to a parameter. Such a command is `passthrough_args`
    # and its raw tail reaches the body through `ctx.args`, which the per-command context settings allow.
    m = _load("""
words: 2
commands:
  gradle: { impl: "simplon.test_impls:gradle", help: "Run gradle.", passthrough_args: true }

ci:
  build:
    tasks:
      gradle: { command: "gradle" }
""")

    # act
    text = taskgen.render(m, source="demo.yaml", product="sample")

    # assert
    assert "def gradle(ctx: typer.Context) -> None:" in text
    assert "*args" not in text


def test_a_command_whose_impl_cannot_be_imported_fails_at_render():
    # arrange: a typo must fail HERE, not forty minutes into a deploy
    m = _load("""
words: 2
commands:
  seed: { impl: "simplon.nope:missing", help: "Seed the lab." }

ci:
  lab:
    tasks:
      seed: { command: "seed" }
""")

    # act / assert
    with pytest.raises(Exception):
        taskgen.render(m, source="demo.yaml", product="sample")


def test_an_impl_less_aggregate_is_rendered_and_dispatches_through_the_product():
    # arrange: a depends_on aggregate has no body to wrap, but it IS a real invocable command
    # (`netctl build`, `netctl test all`). Skipping it would delete it from the surface. It expands
    # through its dependency plan, which only the product can dispatch, so the wrapper calls the hook
    # `register(aggregate=...)` binds.
    m = _load("""
words: 2
commands:
  seed: { impl: "simplon.test_impls:seed", help: "Seed the lab." }

ci:
  build:
    tasks:
      build: { depends_on: ["seed"], help: "Build it." }
      seed: { command: "seed" }
""")

    # act
    text = taskgen.render(m, source="demo.yaml", product="sample")

    # assert
    assert "def seed(" in text
    assert "def build() -> None:" in text
    assert "raise typer.Exit(_plan('build', 'build'))" in text



def test_an_aggregate_that_passes_a_value_no_leaf_takes_is_refused_naming_it():
    # arrange: si#1155 renders `passes:`, and a name no planned leaf takes would be handed to nobody - the
    # diagnosis `simplon.cli.assemble` gives, now reached when the module is generated too
    m = _load("""
words: 2
commands:
  seed: { impl: "simplon.test_impls:seed", help: "Seed the lab." }

ci:
  build:
    tasks:
      build: { depends_on: ["seed"], help: "Build it.", passes: [tag] }
      seed: { command: "seed" }
""")

    # act / assert
    with pytest.raises(ValueError, match=r"build build: passes `tag`, but no leaf it plans takes it unpinned"):
        taskgen.render(m, source="demo.yaml", product="sample")


# --- si#1155: `passes:` and a leaf that plans, rendered as `simplon.cli.assemble` binds them ----------------

_PASSING = """
product: demo
words: 2
commands:
  notes: { impl: "si1155_impls:notes", help: "Write the notes." }
  push: { impl: "si1155_impls:push", help: "Push the image." }
  other: { impl: "si1155_impls:other", help: "Takes no tag." }
  cut: { impl: "si1155_impls:cut", help: "Cut the tag." }
ci:
  test:
    tasks:
      unit: { command: "other", level: unit, type: functional }
  release:
    tasks:
      notes: { command: "notes", with: { name: "kernel-notes" }, params: { tag: { help: "the version to write" } } }
      push: { command: "push", params: { tag: { help: "the image version", short: "-t" } } }
      other: { command: "other" }
      cut: { command: "cut", depends_on: [push, other], passes: [tag], stop_on_failure: true }
      all: { help: "Release.", depends_on: [notes, push, other, cut], passes: [tag], stop_on_failure: true }
"""


def _si1155_impls():
    import types

    mod = types.ModuleType("si1155_impls")

    def notes(name: str = "", tag: str = "") -> int:
        return 0

    def push(tag: str = "") -> int:
        return 0

    def other() -> int:
        return 0

    def cut(tag: str, dry_run: bool = False) -> int:
        mod.CUT.append((tag, dry_run))
        return 0

    mod.CUT = []
    for fn in (notes, push, other, cut):
        setattr(mod, fn.__name__, fn)
    return mod


@pytest.fixture
def both(monkeypatch, tmp_path):
    """One manifest bound by both CLI mechanisms, each with a step factory that records what it was handed."""
    from simplon import cli
    from simplon.kernel import product
    from simplon.kernel.steps import Outcome, Step, run_headless

    monkeypatch.setattr(product, "dispatch", run_headless)
    monkeypatch.delenv(product.PLANNED, raising=False)
    monkeypatch.delenv(product.PLAN_DEPTH, raising=False)
    impls = _si1155_impls()
    monkeypatch.setitem(sys.modules, "si1155_impls", impls)
    m = _load(_PASSING)
    built: dict[str, list[tuple[str, tuple[str, ...]]]] = {"assembled": [], "generated": []}

    def context(key):
        def step_factory(cmd: str, args: tuple[str, ...] = ()) -> Step:
            built[key].append((cmd, tuple(args)))
            return Step(label=cmd, action=lambda: Outcome(rc=0, output=""))
        return product.StepFactoryContext("demo", step_factory)

    assembled = typer.Typer(add_completion=False, no_args_is_help=True)
    cli.assemble(assembled, m, product="demo", step_context=context("assembled"))
    generated = typer.Typer(add_completion=False, no_args_is_help=True)
    gen_context = context("generated")
    _module(m, tmp_path, product="demo").register(
        generated, aggregate=lambda name, group, leaf_args=None: product.run_command(
            name, m, gen_context, group=group, leaf_args=leaf_args))
    return {"assembled": assembled, "generated": generated}, built, impls


def _shape(app, *path):
    """What a person sees of one command: its help and every parameter's spelling, requiredness, default, help."""
    node = get_command(app)
    for name in path:
        node = node.get_command(click.Context(node), name)
    return (node.help, [(p.name, tuple(p.opts), tuple(getattr(p, "secondary_opts", ())), p.required, p.default,
                         getattr(p, "help", None), type(p).__name__) for p in node.params])


@pytest.mark.parametrize("path", [("release", "all"), ("release", "cut"), ("release", "push")])
def test_both_mechanisms_give_a_passing_command_the_same_help_and_parameters(both, path):
    # arrange
    apps, _, _ = both

    # act / assert
    assert _shape(apps["generated"], *path) == _shape(apps["assembled"], *path)


def test_the_generated_module_takes_release_into_its_selection(both):
    # arrange / act
    chosen = taskgen.selection(_load(_PASSING))

    # assert: nothing is held back by `passes:` or by a leaf that plans any more
    assert chosen.groups == frozenset({"test", "release"})
    assert chosen.held_back == {}


@pytest.mark.parametrize("argv", [["release", "all", "--tag", "v1.4.0"], ["release", "all", "--tag=-x"],
                                  ["release", "cut", "v1.4.0"], ["release", "cut", "--dry-run", "v1.4.0"],
                                  ["release", "all"], ["release", "cut"]])
def test_both_mechanisms_plan_the_same_steps_with_the_same_arguments(both, argv):
    # arrange
    apps, built, _ = both

    # act
    results = {key: TyperRunner().invoke(app, argv) for key, app in apps.items()}

    # assert: the same exit code and the same steps, each handed the same command line - the passed value in
    # the leaf's own form, and a leaf that plans handed its own line back whole
    assert results["generated"].exit_code == results["assembled"].exit_code, results["generated"].output
    assert built["generated"] == built["assembled"]
    # and the comparison is about something: a run either refused on its command line or built its plan
    assert (results["assembled"].exit_code == 2) == (built["assembled"] == []), results["assembled"].output


def test_the_generated_module_hands_the_passed_value_in_each_leafs_form(both):
    # arrange: one run spelled out, so the equivalence above cannot be two mechanisms agreeing on nothing
    apps, built, _ = both

    # act
    result = TyperRunner().invoke(apps["generated"], ["release", "cut", "v1.4.0"])

    # assert: `push` gets `-t`'s long form as an option, `other` nothing, and the leaf its own line back
    assert result.exit_code == 0, result.output
    assert built["generated"] == [("push", ("--tag=v1.4.0",)), ("other", ()), ("cut", ("--", "v1.4.0"))]


def test_a_leaf_that_plans_run_as_its_plans_step_runs_its_task_alone_in_the_generated_module(both, monkeypatch):
    # arrange: the mark a plan sets on the leaf's own step names its command words
    from simplon.kernel import product

    apps, built, impls = both
    monkeypatch.setenv(product.PLANNED, "release cut")

    # act
    result = TyperRunner().invoke(apps["generated"], ["release", "cut", "v1.4.0"])

    # assert: no plan, the body ran, and the mark was taken out so nothing it starts inherits it
    assert result.exit_code == 0, result.output
    assert built["generated"] == [] and impls.CUT == [("v1.4.0", False)]
    assert product.PLANNED not in os.environ


def test_a_generated_module_refuses_a_dispatcher_that_cannot_take_leaf_args(tmp_path, monkeypatch):
    # arrange: the dispatcher a product wrote before si#1155 takes a name and a group only - bound, it would run
    # `release all`'s leaves without the tag it was given
    monkeypatch.setitem(sys.modules, "si1155_impls", _si1155_impls())
    module = _module(_load(_PASSING), tmp_path)

    # act / assert
    with pytest.raises(ValueError, match="must take a `leaf_args` keyword"):
        module.register(typer.Typer(add_completion=False), aggregate=lambda name, group: 0)


def test_a_module_without_passing_commands_renders_as_before():
    # arrange / act: the plan-argument plumbing is rendered only where a command hands arguments on, so every
    # other product's committed module keeps its bytes
    text = taskgen.render(_load(), source="demo.yaml", product="sample")

    # assert
    assert "_plan_with" not in text and "_cli" not in text


# --- si#1124: a plan rehearsed with `--dry-run`, by both CLI mechanisms ---------------------------------------
# A release chain that pushes before it tags could not be rehearsed: `passes:` hands on values, and
# `release:image`'s `dry_run` is a flag. The kernel's own `--dry-run` on the aggregate runs every leaf that
# publishes nothing, hands `--dry-run` to every publishing leaf that takes it unpinned, and refuses, by name and
# before anything runs, where a publishing leaf takes none or pins it false.

_REHEARSING = """
product: demo
words: 2
commands:
  make: { impl: "si1124_impls:make", help: "Build." }
  scrub: { impl: "si1124_impls:scrub", help: "Takes a dry_run, publishes nothing." }
  push: { impl: "si1124_impls:push", help: "Push.", publishes: true }
  cut: { impl: "si1124_impls:cut", help: "Cut the tag.", publishes: true }
ci:
  release:
    tasks:
      make: { command: "make" }
      scrub: { command: "scrub" }
      push: { command: "push" }
      cut: { command: "cut" }
      push-dry: { command: "push", with: { dry_run: true } }
      push-wet: { command: "push", with: { dry_run: false } }
      chain: { help: "Rehearsable.", depends_on: [make, scrub, push], passes: [tag], stop_on_failure: true }
      plain: { help: "Passes nothing.", depends_on: [make, push] }
      checks: { help: "Publishes nothing.", depends_on: [make, scrub] }
      tagged: { help: "Cuts a tag.", depends_on: [make, push, cut], passes: [tag], stop_on_failure: true }
      pinned-dry: { help: "Pinned true.", depends_on: [make, push-dry] }
      pinned-wet: { help: "Pinned false.", depends_on: [make, push-wet] }
      ship: { command: "push", depends_on: [make, scrub] }
      ship-cut: { command: "push", depends_on: [make, cut] }
      ship-push: { command: "push", depends_on: [make, push] }
      cut-chain: { command: "cut", depends_on: [make, push] }
"""


def _si1124_impls():
    import types

    mod = types.ModuleType("si1124_impls")

    def make() -> int:
        return 0

    def scrub(dry_run: bool = False) -> int:
        return 0

    def push(tag: str = "", dry_run: bool = False) -> int:
        mod.PUSH.append((tag, dry_run))
        return 0

    def cut(tag: str) -> int:
        return 0

    mod.PUSH = []
    for fn in (make, scrub, push, cut):
        setattr(mod, fn.__name__, fn)
    return mod


@pytest.fixture
def rehearsing(monkeypatch, tmp_path):
    """`_REHEARSING` bound by both CLI mechanisms, each with a step factory that records what it was handed."""
    from simplon import cli
    from simplon.kernel import product
    from simplon.kernel.steps import Outcome, Step, run_headless

    monkeypatch.setattr(product, "dispatch", run_headless)
    monkeypatch.delenv(product.PLANNED, raising=False)
    monkeypatch.delenv(product.PLAN_DEPTH, raising=False)
    monkeypatch.setitem(sys.modules, "si1124_impls", _si1124_impls())
    m = _load(_REHEARSING)
    built: dict[str, list[tuple[str, tuple[str, ...]]]] = {"assembled": [], "generated": []}

    def context(key):
        def step_factory(cmd: str, args: tuple[str, ...] = ()) -> Step:
            built[key].append((cmd, tuple(args)))
            return Step(label=cmd, action=lambda: Outcome(rc=0, output=""))
        return product.StepFactoryContext("demo", step_factory)

    assembled = typer.Typer(add_completion=False, no_args_is_help=True)
    cli.assemble(assembled, m, product="demo", step_context=context("assembled"))
    generated = typer.Typer(add_completion=False, no_args_is_help=True)
    gen_context = context("generated")
    _module(m, tmp_path, product="demo").register(
        generated, aggregate=lambda name, group, leaf_args=None: product.run_command(
            name, m, gen_context, group=group, leaf_args=leaf_args))
    return {"assembled": assembled, "generated": generated}, built


_MECHANISMS = ["assembled", "generated"]


@pytest.mark.parametrize("key", _MECHANISMS)
def test_a_rehearsal_hands_dry_run_to_the_publishing_leaf_and_runs_the_rest(rehearsing, key):
    # arrange
    apps, built = rehearsing

    # act
    result = TyperRunner().invoke(apps[key], ["release", "chain", "--tag", "v1.4.0", "--dry-run"])

    # assert: `make` and `scrub` publish nothing and run as they are (scrub's own dry_run is not touched), `push`
    # publishes and gets the flag beside the passed tag
    assert result.exit_code == 0, result.output
    assert built[key] == [("make", ()), ("scrub", ()), ("push", ("--tag=v1.4.0", "--dry-run"))]


@pytest.mark.parametrize("key", _MECHANISMS)
def test_without_dry_run_the_plan_runs_as_it_did(rehearsing, key):
    # arrange
    apps, built = rehearsing

    # act
    result = TyperRunner().invoke(apps[key], ["release", "chain", "--tag", "v1.4.0"])

    # assert
    assert result.exit_code == 0, result.output
    assert built[key] == [("make", ()), ("scrub", ()), ("push", ("--tag=v1.4.0",))]


@pytest.mark.parametrize("key", _MECHANISMS)
def test_an_aggregate_that_passes_nothing_rehearses_too(rehearsing, key):
    # arrange
    apps, built = rehearsing

    # act
    result = TyperRunner().invoke(apps[key], ["release", "plain", "--dry-run"])

    # assert
    assert result.exit_code == 0, result.output
    assert built[key] == [("make", ()), ("push", ("--dry-run",))]


@pytest.mark.parametrize("key", _MECHANISMS)
def test_a_rehearsal_over_a_publishing_leaf_without_dry_run_is_refused_by_name_before_anything_runs(
        rehearsing, key):
    # arrange
    apps, built = rehearsing

    # act
    result = TyperRunner().invoke(apps[key], ["release", "tagged", "--tag", "v1.4.0", "--dry-run"])

    # assert: not run for real, not skipped - refused, naming the leaf and its task, and nothing ran
    assert result.exit_code == 1, result.output
    assert built[key] == []
    assert "release tagged --dry-run" in result.output
    assert "`release.cut` (cut) publishes and takes no `dry_run`" in result.output
    assert "`release.push`" not in result.output


@pytest.mark.parametrize("key", _MECHANISMS)
def test_a_publishing_leaf_pinned_dry_run_true_counts_as_rehearsed(rehearsing, key):
    # arrange
    apps, built = rehearsing

    # act
    result = TyperRunner().invoke(apps[key], ["release", "pinned-dry", "--dry-run"])

    # assert: its `with:` already says dry run, so it is handed nothing more
    assert result.exit_code == 0, result.output
    assert built[key] == [("make", ()), ("push-dry", ())]


@pytest.mark.parametrize("key", _MECHANISMS)
def test_a_publishing_leaf_pinned_dry_run_false_refuses_the_rehearsal(rehearsing, key):
    # arrange
    apps, built = rehearsing

    # act
    result = TyperRunner().invoke(apps[key], ["release", "pinned-wet", "--dry-run"])

    # assert
    assert result.exit_code == 1, result.output
    assert built[key] == []
    assert "`release.push-wet` (push) publishes and pins `dry_run` to False with `with:`" in result.output


@pytest.mark.parametrize("key", _MECHANISMS)
def test_a_leaf_that_plans_rehearses_its_plan_with_its_own_dry_run(rehearsing, key):
    # arrange
    apps, built = rehearsing

    # act
    result = TyperRunner().invoke(apps[key], ["release", "ship", "--tag", "v1.4.0", "--dry-run"])

    # assert: its own step is the line that was typed, its plan publishes nothing else
    assert result.exit_code == 0, result.output
    assert built[key] == [("make", ()), ("scrub", ()), ("ship", ("--tag=v1.4.0", "--dry-run"))]


@pytest.mark.parametrize("key", _MECHANISMS)
def test_a_leaf_that_plans_refuses_a_rehearsal_its_plan_cannot_give(rehearsing, key):
    # arrange: before si#1124 its own `--dry-run` reached its own step only, and `cut` ran for real
    apps, built = rehearsing

    # act
    result = TyperRunner().invoke(apps[key], ["release", "ship-cut", "--tag", "v1.4.0", "--dry-run"])

    # assert
    assert result.exit_code == 1, result.output
    assert built[key] == []
    assert "`release.cut` (cut) publishes and takes no `dry_run`" in result.output


def test_a_rehearsal_through_a_dispatcher_without_leaf_args_is_refused_where_it_needs_them(tmp_path, monkeypatch):
    # arrange: a module whose commands pass nothing registers a dispatcher written before si#1155; it cannot hand
    # `push` its flag, and running `push` without it would publish under a dry run
    monkeypatch.setitem(sys.modules, "si1124_impls", _si1124_impls())
    text = "\n".join(line for line in _REHEARSING.splitlines()
                     if "passes:" not in line and "ship" not in line and "cut-chain" not in line)
    dispatched: list[str] = []
    app = typer.Typer(add_completion=False, no_args_is_help=True)
    _module(_load(text), tmp_path, product="demo").register(
        app, aggregate=lambda name, group: dispatched.append(name) or 0)

    # act
    needs = TyperRunner().invoke(app, ["release", "plain", "--dry-run"])
    needs_none = TyperRunner().invoke(app, ["release", "pinned-dry", "--dry-run"])

    # assert: refused where a flag must be handed, dispatched where none is
    assert needs.exit_code == 1, needs.output
    assert "takes no `leaf_args`" in needs.output
    assert needs_none.exit_code == 0, needs_none.output
    assert dispatched == ["pinned-dry"]


@pytest.mark.parametrize("key", _MECHANISMS)
def test_a_plan_that_publishes_nothing_offers_no_dry_run(rehearsing, key, tmp_path):
    # arrange: Marco's choice (b) - offered there, `--dry-run` would run the plan for real (`deploy all` deploying)
    apps, built = rehearsing

    # act
    result = TyperRunner().invoke(apps[key], ["release", "checks", "--dry-run"])

    # assert: the command line refuses the option, nothing ran, and the command has no such parameter
    assert result.exit_code == 2, result.output
    assert built[key] == []
    assert all(opts != ("--dry-run",) for _, opts, *_ in _shape(apps[key], "release", "checks")[1])


def test_a_plan_that_publishes_nothing_keeps_its_generated_bytes():
    # arrange / act
    sys.modules.setdefault("si1124_impls", _si1124_impls())
    text = taskgen.render(_load(_REHEARSING), source="demo.yaml", product="demo")

    # assert: as before si#1124, while the publishing `plain` beside it is rehearsable
    assert "def checks() -> None:" in text
    assert "raise typer.Exit(_plan('checks', 'release'))" in text
    assert "if dry_run else _plan('plain', 'release'))" in text


@pytest.mark.parametrize("key", _MECHANISMS)
def test_a_leaf_that_plans_a_publisher_runs_its_plan_unchanged_without_dry_run(rehearsing, key):
    # arrange: `ship-push`'s plan publishes, so it rehearses - but only when asked
    apps, built = rehearsing

    # act
    real = TyperRunner().invoke(apps[key], ["release", "ship-push", "--tag", "v1.4.0"])
    real_steps, built[key][:] = list(built[key]), []
    rehearsed = TyperRunner().invoke(apps[key], ["release", "ship-push", "--tag", "v1.4.0", "--dry-run"])

    # assert: no flag anywhere on a real run; on a rehearsal `push` gets one and its own line carries its own
    assert real.exit_code == 0, real.output
    assert real_steps == [("make", ()), ("push", ()), ("ship-push", ("--tag=v1.4.0",))]
    assert rehearsed.exit_code == 0, rehearsed.output
    assert built[key] == [("make", ()), ("push", ("--dry-run",)), ("ship-push", ("--tag=v1.4.0", "--dry-run"))]


@pytest.mark.parametrize("key", _MECHANISMS)
def test_a_leaf_that_plans_a_publisher_but_takes_no_dry_run_is_offered_none(rehearsing, key):
    # arrange: `cut-chain`'s plan publishes, but its own task (`cut`) takes no `dry_run` - its command line is its
    # task's, so there is no switch to rehearse with
    apps, built = rehearsing

    # act
    result = TyperRunner().invoke(apps[key], ["release", "cut-chain", "--dry-run", "v1.4.0"])

    # assert: refused by the command line, nothing ran, and no such parameter
    assert result.exit_code == 2, result.output
    assert built[key] == []
    assert all(opts != ("--dry-run",) for _, opts, *_ in _shape(apps[key], "release", "cut-chain")[1])


@pytest.mark.parametrize("path", [("release", "chain"), ("release", "plain"), ("release", "ship")])
def test_both_mechanisms_give_a_rehearsable_command_the_same_parameters(rehearsing, path):
    # arrange
    apps, _ = rehearsing

    # act
    shapes = {key: _shape(app, *path) for key, app in apps.items()}

    # assert: the same, and the same about something - `--dry-run` is there
    assert shapes["generated"] == shapes["assembled"]
    assert any(opts == ("--dry-run",) for _, opts, *_ in shapes["assembled"][1])


# --- the drift gate ----------------------------------------------------------------------------------

def test_check_returns_no_diff_when_the_file_matches_the_manifest(tmp_path):
    # arrange
    m = _load()
    target = tmp_path / "_generated.py"
    taskgen.write(m, target, source="demo.yaml", product="sample")

    # act / assert
    assert taskgen.check(m, target, source="demo.yaml", product="sample") is None


def test_check_returns_a_diff_when_the_manifest_moved_on(tmp_path):
    # arrange: the file was generated from an OLDER manifest
    target = tmp_path / "_generated.py"
    taskgen.write(_load(), target, source="demo.yaml", product="sample")
    moved = _load(_MANIFEST.replace('sites: "zh"', 'sites: "be"'))

    # act
    diff = taskgen.check(moved, target, source="demo.yaml", product="sample")

    # assert: readable enough to act on without regenerating first
    assert diff is not None
    assert "sites='be'" in diff


def test_check_reports_a_diff_when_the_manifests_help_is_reworded(tmp_path):
    # arrange: command help wins the chain regardless of sharing (netctl#1469 spec 3.7), so a reworded
    # `help:` now DOES move the generated file - the opposite of the old rule, where a non-shared impl's
    # summary came from the body's docstring and this gate stayed blind to a `help:` edit.
    target = tmp_path / "_generated.py"
    taskgen.write(_load(), target, source="demo.yaml", product="sample")
    reworded = _load(_MANIFEST.replace("Seed the lab.", "Seed it and smoke-test it."))

    # act
    diff = taskgen.check(reworded, target, source="demo.yaml", product="sample")

    # assert
    assert diff is not None
    assert "Seed it and smoke-test it." in diff


def test_check_reports_a_missing_target_as_a_diff_rather_than_crashing(tmp_path):
    # arrange: a fresh checkout that never generated - the gate must SAY so, not raise
    # act
    diff = taskgen.check(_load(), tmp_path / "absent.py", source="demo.yaml", product="sample")

    # assert
    assert diff is not None


def test_write_is_idempotent_and_reports_whether_it_changed_anything(tmp_path):
    # arrange
    m = _load()
    target = tmp_path / "_generated.py"

    # act
    first = taskgen.write(m, target, source="demo.yaml", product="sample")
    second = taskgen.write(m, target, source="demo.yaml", product="sample")

    # assert
    assert first is True
    assert second is False


# --- what the review found: generated source must be safe, valid and honest -------------------------

def test_a_help_text_containing_triple_quotes_cannot_escape_the_docstring(tmp_path):
    # arrange: interpolating help into \"\"\"...\"\"\" let a manifest close the docstring and have the rest
    # of its text EXECUTED on import - arbitrary code execution from manifest content alone
    m = _load('''
words: 2
commands:
  seed:
    impl: "simplon.test_impls:seed"
    help: "Seed it.\\"\\"\\"\\nimport os\\nBREACH = os.getcwd()\\nx = \\"\\"\\""

ci:
  lab:
    tasks:
      seed: { command: "seed" }
''')

    # act
    path = tmp_path / "gen.py"
    path.write_text(taskgen.render(m, source="demo.yaml", product="sample"))
    spec = importlib.util.spec_from_file_location("gen_escape", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    # assert: the payload stayed data
    assert not hasattr(module, "BREACH")


def test_a_command_name_containing_a_quote_cannot_escape_the_task_decorator():
    # arrange
    m = _load('''
words: 2
commands:
  seed: { impl: "simplon.test_impls:seed", help: "Seed it." }

ci:
  lab:
    tasks:
      'se"ed': { command: "seed" }
''')

    # act / assert: rejected as an illegal identifier rather than rendered into broken source
    with pytest.raises(ValueError, match="identifier"):
        taskgen.render(m, source="demo.yaml", product="sample")


def test_a_command_named_after_a_python_keyword_is_rejected():
    # arrange: `def import(c):` does not parse
    m = _load('''
words: 2
commands:
  import: { impl: "simplon.test_impls:seed", help: "Import it." }

ci:
  lab:
    tasks:
      import: { command: "import" }
''')

    # act / assert
    with pytest.raises(ValueError, match="identifier"):
        taskgen.render(m, source="demo.yaml", product="sample")


def test_a_with_value_yaml_typed_into_a_datetime_is_rejected():
    # arrange: an UNQUOTED date is a datetime.date to PyYAML. repr() of it is valid Python that needs an
    # import the generated module does not have, so the file failed only when imported - while the drift
    # gate stayed green, because the broken text rendered identically every time.
    m = _load('''
words: 2
commands:
  seed: { impl: "simplon.test_impls:seed", help: "Seed it." }

ci:
  lab:
    tasks:
      seed: { command: "seed", with: { sites: 2026-01-01 } }
''')

    # act / assert
    with pytest.raises(ValueError, match="datetime|cannot be written"):
        taskgen.render(m, source="demo.yaml", product="sample")


def test_a_required_parameter_stays_required(tmp_path):
    # arrange: rendering it as =None turned a mandatory argument optional and moved the failure out of
    # the CLI parser into whatever the body does with None
    m = _load('''
words: 2
commands:
  pin: { impl: "simplon.test_impls:needs_site", help: "Pin a site." }

ci:
  lab:
    tasks:
      pin: { command: "pin" }
''')

    # act
    text = taskgen.render(m, source="demo.yaml", product="sample")

    # assert
    assert "def pin(ctx: typer.Context, site) -> None:" in text
    assert "site=None" not in text


def test_a_body_without_a_context_parameter_is_not_handed_one(tmp_path):
    # arrange: simplon.tasks.vcs:commit takes its payload FIRST and no Context at all. Dropping
    # parameter 0 by position discarded the payload and passed a Context object in its place.
    m = _load('''
words: 2
commands:
  commit: { impl: "simplon.test_impls:no_context", help: "Commit." }

ci:
  git:
    tasks:
      commit: { command: "commit" }
''')

    # act
    text = taskgen.render(m, source="demo.yaml", product="sample")

    # assert: no context parameter at all, and the payload forwarded by keyword
    assert "def commit(message=None) -> None:" in text
    assert "no_context(message=message)" in text


def test_a_body_with_no_parameters_at_all_is_called_with_none(tmp_path):
    # arrange: simplon.tasks.vcs:push takes nothing; `push(c)` raised TypeError at call time
    m = _load('''
words: 2
commands:
  push: { impl: "simplon.test_impls:nullary", help: "Push." }

ci:
  git:
    tasks:
      push: { command: "push" }
''')

    # act
    text = taskgen.render(m, source="demo.yaml", product="sample")

    # assert
    assert "def push() -> None:" in text
    assert "nullary()" in text


def test_binding_the_context_parameter_by_name_is_rejected():
    # arrange: the context IS a signature parameter, so validating against every name in the signature
    # accepted it - and the generator then discarded it silently. Binding it is the likeliest real typo
    # of all, so the fixture names the body's ACTUAL context parameter rather than a name it lacks.
    text = '''
words: 2
commands:
  seed: { impl: "simplon.test_impls:seed", help: "Seed it." }

ci:
  lab:
    tasks:
      seed: { command: "seed", with: { ctx: "nonsense" } }
'''

    # act / assert
    with pytest.raises(ValueError, match="ctx"):
        manifest.load(text, validate_with=True)


# --- `params:` presentation in the rendered wrapper (netctl#1437) -------------------------------------

def test_a_param_declaring_a_short_flag_renders_an_explicit_typer_option():
    # arrange
    m = _load("""
words: 2
commands:
  prune-branches:
    impl: "simplon.test_impls:pruner"
    help: "Delete merged branches."
    params: { dry_run: { help: "preview only", short: "-n" } }

ci:
  git:
    tasks:
      prune-branches: { command: "prune-branches" }
""")

    # act
    text = taskgen.render(m, source="demo.yaml", product="sample")

    # assert
    assert ('dry_run: bool = typer.Option(False, "--dry-run", "-n", help=\'preview only\')' in text)


def test_a_nested_group_is_named_by_its_own_segment_and_addressed_by_its_path():
    # arrange: `support.git` is not a string anyone can type. The blurb names the node ("git commands.")
    # and any usage hint spells the PATH with spaces (netctl#1444, plan 5).
    m = _load("""
words: 2
commands:
  push: { impl: "simplon.test_impls:nullary", help: "Push." }

support:
  groups:
    git:
      tasks:
        push: { command: "push" }
""")

    # act
    text = taskgen.render(m, source="demo.yaml", product="sample")

    # assert
    assert "help='git commands'" in text
    assert "support.git commands" not in text


def test_a_nested_env_first_group_spells_its_usage_hint_with_spaces():
    # arrange: the hint is a command line, so a dotted path there would be unusable. A NESTED group takes
    # its env-first flag from the tree - here from `cd:`, which is env-first as a whole (si#344).
    m = _load("""
words: 2
commands:
  up: { impl: "simplon.test_impls:nullary", help: "Bring it up." }

cd:
  cloud:
    groups:
      stack:
        tasks:
          up: { command: "up" }
""")

    # act
    text = taskgen.render(m, source="demo.yaml", product="sample")

    # assert
    assert "`sample <env> cloud stack <cmd>`" in text


def test_a_param_declaring_short_first_puts_the_short_decl_before_the_long_one():
    # arrange: Click renders the decls in DECLARATION order, so this is what a user reads in `--help`.
    # netctl's surface uses both orders - `--watch -w` on one command, `-f --follow` on the next - so the
    # order is not a house style the generator may pick (netctl#1444).
    m = _load("""
words: 2
commands:
  logs:
    impl: "simplon.test_impls:pruner"
    help: "Show logs."
    params: { dry_run: { help: "follow the log", short: "-f", short_first: true } }

cd:
  monitor:
    tasks:
      logs: { command: "logs" }
""")

    # act
    text = taskgen.render(m, source="demo.yaml", product="sample")

    # assert
    assert 'dry_run: bool = typer.Option(False, "-f", "--dry-run", help=\'follow the log\')' in text


def test_a_param_without_short_first_keeps_the_long_decl_in_front():
    # arrange: the default, and the shape every other declared parameter in netctl's surface has
    m = _load("""
words: 2
commands:
  logs:
    impl: "simplon.test_impls:pruner"
    help: "Show logs."
    params: { dry_run: { help: "follow the log", short: "-f" } }

cd:
  monitor:
    tasks:
      logs: { command: "logs" }
""")

    # act
    text = taskgen.render(m, source="demo.yaml", product="sample")

    # assert
    assert 'dry_run: bool = typer.Option(False, "--dry-run", "-f", help=\'follow the log\')' in text


def test_a_param_declaring_only_help_still_names_its_long_decl():
    # arrange: naming the long decl is what SUPPRESSES the `--no-x` secondary Typer derives for a bare
    # bool, and not one parameter in netctl's whole surface carries one. A bool that wanted the secondary
    # stays out of `params:` entirely - which is consistent, since `params:` is where a command departs
    # from the derivation.
    m = _load("""
words: 2
commands:
  prune-branches:
    impl: "simplon.test_impls:pruner"
    help: "Delete merged branches."
    params: { dry_run: { help: "preview only" } }

ci:
  git:
    tasks:
      prune-branches: { command: "prune-branches" }
""")

    # act
    text = taskgen.render(m, source="demo.yaml", product="sample")

    # assert
    assert 'dry_run: bool = typer.Option(False, "--dry-run", help=\'preview only\')' in text


def test_an_undeclared_param_is_left_to_typers_own_derivation():
    # arrange: emitting an explicit decl for EVERY parameter would suppress the `--no-remote` secondary
    # Typer derives for a bare bool, which is a working flag disappearing from the surface.
    m = _load("""
words: 2
commands:
  prune-branches:
    impl: "simplon.test_impls:pruner"
    help: "Delete merged branches."
    params: { dry_run: { help: "preview only" } }

ci:
  git:
    tasks:
      prune-branches: { command: "prune-branches" }
""")

    # act
    text = taskgen.render(m, source="demo.yaml", product="sample")

    # assert
    assert "remote: bool = False" in text
    assert '"--remote"' not in text


def test_a_param_declaring_a_metavar_carries_it_into_the_rendered_argument():
    # arrange: the metavar names the placeholder Click prints in the usage line, so
    # `[up|down|status|repos|cleanup]` is the difference between an argument that lists its members and a
    # bare `[MEMBER]`. netctl's CLI-surface golden does not capture it, so nothing else would notice a
    # body losing it on the way into generated source (netctl#1444).
    m = _load("""
words: 2
commands:
  nexus:
    impl: "simplon.test_impls:member_dispatch"
    help: "Drive the proxy."
    params: { member: { help: "the group member to run; omit to list them", argument: true, metavar: "[up|down|status|repos|cleanup]" } }

support:
  tasks:
    nexus: { command: "nexus" }
""")

    # act
    text = taskgen.render(m, source="demo.yaml", product="sample")

    # assert: an optional POSITIONAL - `typer.Option` would have made it `--member`, a different command
    # line - carrying both the metavar and the help.
    assert ("member: str | None = typer.Argument(None, "
            "metavar='[up|down|status|repos|cleanup]', "
            "help='the group member to run; omit to list them')") in text


def test_a_param_declaring_only_a_metavar_is_declared_enough_to_leave_typers_derivation():
    # arrange: a metavar alone must count as a declaration. Treating it as "nothing declared" would render
    # `member: str | None = None` and drop the metavar without a word - the exact silent loss this key
    # exists to prevent.
    m = _load("""
words: 2
commands:
  nexus:
    impl: "simplon.test_impls:member_dispatch"
    help: "Drive the proxy."
    params: { member: { argument: true, metavar: "[up|down]" } }

support:
  tasks:
    nexus: { command: "nexus" }
""")

    # act
    text = taskgen.render(m, source="demo.yaml", product="sample")

    # assert
    assert "member: str | None = typer.Argument(None, metavar='[up|down]')" in text


def test_a_declared_required_parameter_renders_a_typer_argument():
    # arrange: a required parameter has no default to carry, and `typer.Option(...)` with an Ellipsis
    # default would render it as a required OPTION - a different command line.
    m = _load("""
words: 2
commands:
  pin:
    impl: "simplon.test_impls:needs_site"
    help: "Pin a site."
    params: { site: { help: "site name (e.g. be)" } }

ci:
  lab:
    tasks:
      pin: { command: "pin" }
""")

    # act
    text = taskgen.render(m, source="demo.yaml", product="sample")

    # assert
    assert "site=typer.Argument(..., help='site name (e.g. be)')" in text


def test_every_parameter_is_annotated_from_the_body(tmp_path):
    # arrange: this is the one that bites. Typer infers a parameter's TYPE from its annotation, and an
    # unannotated `dry_run=False` becomes a text option - `--dry-run TEXT` instead of a boolean flag -
    # while every string assertion about decls and help still passes.
    m = _load("""
words: 2
commands:
  prune-branches: { impl: "simplon.test_impls:pruner", help: "Delete merged branches." }
  other: { impl: "simplon.test_impls:nullary", help: "Other." }

ci:
  git:
    tasks:
      prune-branches: { command: "prune-branches" }
      other: { command: "other" }
""")

    # act
    root = _assembled(m, tmp_path)
    group = root.get_command(click.Context(root), "git")
    leaf = group.get_command(click.Context(group), "prune-branches")

    # assert
    assert [(p.name, p.type.name, p.is_flag) for p in leaf.params] == [
        ("dry_run", "boolean", True), ("remote", "boolean", True)]


# --- the registration shapes simplon.cli.assemble performs (netctl#1437) -----------------------------

_SHAPES = """
words: 2
commands:
  diff: { impl: "simplon.test_impls:nullary", help: "Diff it." }
  all: { impl: "simplon.test_impls:nullary", help: "Every gate." }
  unit: { impl: "simplon.test_impls:nullary", help: "One gate." }
  internal: { impl: "simplon.test_impls:nullary", help: "A plan step." }
  deploy-all: { impl: "simplon.test_impls:nullary", help: "Every step." }
  gradle: { impl: "simplon.test_impls:gradle", help: "Run gradle.", passthrough_args: true }
  package: { impl: "simplon.test_impls:nullary", help: "Package it." }

ci:
  build:
    tasks:
      build: { depends_on: ["diff"], help: "Build it." }
      diff: { command: "diff" }
  test:
    tasks:
      all: { command: "all", level: system, type: functional }
      unit: { command: "unit", level: unit, type: functional }
      internal: { command: "internal", level: system, type: functional, hidden: true }
  package:
    tasks:
      package: { command: "package" }
cd:
  deploy:
    tasks:
      all: { command: "deploy-all" }
      gradle: { command: "gradle" }
"""


def test_a_grouped_command_also_registers_a_hidden_flat_alias(tmp_path):
    # arrange / act
    root = _assembled(_load(_SHAPES), tmp_path)

    # assert: reachable as `test unit` AND as the bare `unit`, the second one hidden - the #147
    # back-compat pattern, so `./netctl.sh unit-java` keeps working
    assert _sub(_sub(root, "test"), "unit") is not None
    assert _sub(root, "unit").hidden is True


def test_an_ambiguous_leaf_gets_no_flat_alias(tmp_path):
    # arrange: `all` is owned by both test and deploy - a bare `all` must fail as unknown rather than
    # silently pick one owner
    root = _assembled(_load(_SHAPES), tmp_path)

    # act / assert
    assert _sub(_sub(root, "test"), "all") is not None
    assert _sub(_sub(root, "deploy"), "all") is not None
    assert _sub(root, "all") is None


def test_two_groups_owning_one_name_get_two_distinct_functions(tmp_path):
    # arrange: two `def all(...)` in one module would silently shadow each other and `test all` would
    # run the deploy plan. The COMMAND names stay `all`; only the identifiers differ.
    text = taskgen.render(_load(_SHAPES), source="demo.yaml", product="sample")

    # act / assert
    assert "def test_all() -> None:" in text
    assert "def deploy_all() -> None:" in text
    assert "_g_test.command(name='all'" in text and "(test_all)" in text
    assert "_g_deploy.command(name='all'" in text and "(deploy_all)" in text


def test_a_collapsed_single_member_flat_group_is_one_visible_top_level_command(tmp_path):
    # arrange: `package` is its own only member, so a sub-app would collide with the command; a bare
    # `<product> package` must RUN it rather than print group help
    root = _assembled(_load(_SHAPES), tmp_path)

    # act
    cmd = _sub(root, "package")

    # assert
    assert not isinstance(cmd, click.Group)
    assert cmd.hidden is False


def test_a_group_default_namesake_runs_on_the_bare_group_token(tmp_path):
    # arrange: `<product> build` runs the pipeline, `<product> build diff` dispatches the sibling, and
    # `<product> build --help` still lists them
    root = _assembled(_load(_SHAPES), tmp_path)

    # act
    group = _sub(root, "build")

    # assert: a group whose callback fires with no subcommand, and the namesake is NOT a subcommand
    assert isinstance(group, click.Group)
    assert group.invoke_without_command is True
    assert _sub(group, "build") is None
    assert _sub(group, "diff") is not None


def test_a_hidden_command_stays_invocable_but_leaves_its_group_listing(tmp_path):
    # arrange: a plan step named by a depends_on entry must be a real command yet need not clutter a
    # --help meant for a human
    root = _assembled(_load(_SHAPES), tmp_path)

    # act
    inside = _sub(_sub(root, "test"), "internal")

    # assert
    assert inside is not None and inside.hidden is True


def test_a_passthrough_command_carries_the_context_settings_and_its_neighbour_does_not(tmp_path):
    # arrange
    root = _assembled(_load(_SHAPES), tmp_path)

    # act
    loose = _sub(_sub(root, "deploy"), "gradle")
    tight = _sub(_sub(root, "test"), "unit")

    # assert
    assert loose.context_settings == {"allow_extra_args": True, "ignore_unknown_options": True}
    assert tight.context_settings == {}


def test_an_env_first_group_is_listed_under_the_per_environment_panel(tmp_path):
    # arrange / act: the panels are by purpose, not by environment (si#1188), the same two `simplon.cli` uses
    root = _assembled(_load(_SHAPES), tmp_path, product="sample")

    # assert
    assert _sub(root, "deploy").rich_help_panel == "Per environment"
    assert _sub(root, "test").rich_help_panel == "Commands"


def test_a_manifest_with_an_aggregate_and_no_dispatcher_fails_at_register(tmp_path):
    # arrange: the reflective assembly failed at ASSEMBLY time for this, not at first invocation
    path = tmp_path / "_gen.py"
    path.write_text(taskgen.render(_load(_SHAPES), source="demo.yaml", product="sample"))
    spec = importlib.util.spec_from_file_location("_gen_noagg", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    # act / assert
    with pytest.raises(ValueError, match="aggregate"):
        module.register(typer.Typer(add_completion=False))


def test_a_nested_group_registers_beneath_its_parent(tmp_path):
    # arrange: `support git commit` is the first intended use of nesting (Plan 5); the capability ships
    # here and is exercised there, so shipping and exercising stay separable in the golden diff.
    m = _load("""
words: 2
commands:
  commit: { impl: "simplon.test_impls:no_context", help: "Commit." }

support:
  groups:
    git:
      tasks:
        commit: { command: "commit" }
""")

    # act
    root = _assembled(m, tmp_path)

    # assert: reachable at depth 2, and the flat alias carries its subgroup (si#1060): `git-commit`, while
    # the bare `commit` is no root token at all
    assert _sub(_sub(_sub(root, "support"), "git"), "commit") is not None
    assert _sub(root, "git-commit").hidden is True
    assert _sub(root, "commit") is None


def test_render_warns_when_two_commands_spell_one_shortcut_and_neither_gets_it(capsys):
    # arrange: `lab git-commit` and `support git commit` both spell `git-commit`
    m = _load("""
words: 2
commands:
  commit: { impl: "simplon.test_impls:no_context", help: "Commit." }

ci:
  lab:
    tasks:
      git-commit: { command: "commit" }
support:
  groups:
    git:
      tasks:
        commit: { command: "commit" }
""")

    # act
    text = taskgen.render(m, source="demo.yaml", product="sample")
    out = capsys.readouterr().out

    # assert: warned, and the module really registers no root `git-commit`
    assert "`git-commit`" in out and "`lab git-commit`" in out and "`support git commit`" in out
    assert "app.command(name='git-commit'" not in text


def test_a_flat_alias_that_would_shadow_a_top_level_group_is_refused_at_render():
    # arrange: `support git commit`'s shortcut is `git-commit`, which a top-level group already is - the
    # generated module would register one root word twice and Click would keep only one of them
    m = _load("""
words: 2
commands:
  commit: { impl: "simplon.test_impls:no_context", help: "Commit." }

ci:
  git-commit:
    tasks:
      run: { command: "commit" }
      again: { command: "commit" }
support:
  groups:
    git:
      tasks:
        commit: { command: "commit" }
""")

    # act / assert
    with pytest.raises(ValueError, match=r"`support git commit`.*`git-commit`.*top-level group"):
        taskgen.render(m, source="demo.yaml", product="sample")


# --- where a command's help summary comes from: command help, then task help, then the docstring
# (netctl#1469 spec 3.7, replacing #1437's non-shared-docstring-wins rule) -------------------------------

def test_a_commands_own_help_wins_over_its_bodys_docstring_even_when_the_impl_is_unshared(tmp_path):
    # arrange: this is the exact case the OLD rule got backwards - an impl bound to only ONE command let
    # the body's docstring beat the manifest. The new chain puts the command's own `help:` first,
    # regardless of how many commands share the body.
    m = _load("""
words: 2
commands:
  seed: { impl: "simplon.test_impls:seed", help: "A DIFFERENT summary." }
  other: { impl: "simplon.test_impls:nullary", help: "Other." }

ci:
  lab:
    tasks:
      seed: { command: "seed" }
      other: { command: "other" }
""")

    # act
    group = _sub(_assembled(m, tmp_path), "lab")

    # assert: the manifest's own help renders, NOT "Seed the lab and run the smoke test." (the body's
    # docstring) - the old rule would have asserted the opposite here.
    assert _sub(group, "seed").get_short_help_str(limit=250) == "A DIFFERENT summary."


def test_a_task_help_wins_over_the_body_docstring_when_the_command_declares_none(tmp_path):
    # arrange: a command that instantiates a task and states no `help:` of its own inherits the task's
    # (netctl#1469 spec 3.7's second link in the chain) - a distinction the old rule, which only ever
    # compared the manifest against the docstring, could not express at all.
    cat = catalogue_mod.loads(textwrap.dedent("""
        words: 2
        groups:
          ci:
            transparent: true
            groups:
              lab: {}
    """))
    m = manifest.load(textwrap.dedent("""
        product: demo
        words: 2
        commands:
          seed: { impl: "simplon.test_impls:seed", help: "Seed every declared site." }
        ci:
          lab:
            tasks:
              seed: { command: seed }
    """), catalogue=cat)

    # act
    group = _sub(_assembled(m, tmp_path), "lab")

    # assert: the TASK's help renders, not the body's own "Seed the lab and run the smoke test."
    assert _sub(group, "seed").get_short_help_str(limit=250) == "Seed every declared site."


def test_the_body_docstring_is_the_last_resort_when_neither_command_nor_task_declares_help():
    # arrange: `load()` itself never produces a command with empty help (rule 3 requires one somewhere in
    # the chain), so this exercises `_docstring` directly - the shape a task nobody described would take
    # (netctl#1469 spec 3.7's third link) and the negative the two tests above cannot cover.
    spec = work.Task(impl="simplon.test_impls:seed", help="")

    def body():
        """A body's own docstring, used only when nothing else describes it."""

    # act
    result = taskgen._docstring(spec, body)

    # assert
    assert result == "A body's own docstring, used only when nothing else describes it."


def test_an_impl_shared_by_several_commands_takes_each_summary_from_the_manifest(tmp_path):
    # arrange: one body has ONE docstring, so all of them would render the same blurb (netctl#1406,
    # where one kernel suite-runner backs every declared test level)
    m = _load("""
words: 2
commands:
  system: { impl: "simplon.test_impls:nullary", help: "The SYSTEM gate." }
  acceptance: { impl: "simplon.test_impls:nullary", help: "The ACCEPTANCE gate." }

ci:
  test:
    tasks:
      system: { command: "system", level: system, type: functional }
      acceptance: { command: "acceptance", level: acceptance, type: functional }
""")

    # act
    group = _sub(_assembled(m, tmp_path), "test")

    # assert
    assert _sub(group, "system").get_short_help_str(limit=250) == "The SYSTEM gate."
    assert _sub(group, "acceptance").get_short_help_str(limit=250) == "The ACCEPTANCE gate."


def test_an_aggregate_takes_its_summary_from_the_manifest_because_it_has_no_body(tmp_path):
    # arrange
    m = _load("""
words: 2
commands:
  diff: { impl: "simplon.test_impls:nullary", help: "Diff it." }

ci:
  build:
    tasks:
      build: { depends_on: ["diff"], help: "Build the images." }
      diff: { command: "diff" }
""")

    # act
    root = _assembled(m, tmp_path)

    # assert
    assert _sub(root, "build").get_short_help_str(limit=250) == "Build the images."


# --- collisions the generator must refuse rather than resolve (netctl#1440) ---------------------------

def test_a_qualified_name_colliding_with_a_literal_command_name_is_rejected():
    # arrange: `test all` and `deploy all` are ambiguous, so both are qualified - and `test_all` is then
    # the identifier of a command literally NAMED test_all in a third group, which is unambiguous by its
    # bare name and therefore NOT qualified. Two `def test_all` in one module: Python binds the second
    # over the first and `test all` dispatches the wrong body.
    m = _load("""
words: 2
commands:
  all: { impl: "simplon.test_impls:nullary", help: "Every test." }
  deploy-all: { impl: "simplon.test_impls:no_context", help: "Every deploy step." }
  test_all: { impl: "simplon.test_impls:seed", help: "Something else entirely." }

ci:
  test:
    tasks:
      all: { command: "all", level: system, type: functional }
  misc:
    tasks:
      test_all: { command: "test_all" }
cd:
  deploy:
    tasks:
      all: { command: "deploy-all" }
""")

    # act / assert: named, both culprits, rather than silently shadowed
    with pytest.raises(ValueError) as exc:
        taskgen.render(m, source="demo.yaml", product="sample")
    assert "test all" in str(exc.value) and "misc test_all" in str(exc.value)


def test_two_dashed_names_rendering_one_identifier_are_rejected():
    # arrange: `disk-guard` and `disk_guard` are different COMMANDS and one Python name
    m = _load("""
words: 2
commands:
  disk-guard: { impl: "simplon.test_impls:nullary", help: "Guard the disk." }
  disk_guard: { impl: "simplon.test_impls:no_context", help: "Guard it differently." }

support:
  tasks:
    disk-guard: { command: "disk-guard" }
    disk_guard: { command: "disk_guard" }
""")

    # act / assert
    with pytest.raises(ValueError, match="shadow"):
        taskgen.render(m, source="demo.yaml", product="sample")


def test_registering_a_second_dispatcher_onto_one_module_is_rejected(tmp_path):
    # arrange: the dispatcher is MODULE state, so a second register() would rebind it under the commands
    # the first call already registered - they would start dispatching through the new one
    path = tmp_path / "_gen.py"
    path.write_text(taskgen.render(_load(_SHAPES), source="demo.yaml", product="sample"))
    spec = importlib.util.spec_from_file_location("_gen_twice", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.register(typer.Typer(add_completion=False), aggregate=lambda name, group: 0)

    # act / assert
    with pytest.raises(ValueError, match="different aggregate dispatcher"):
        module.register(typer.Typer(add_completion=False), aggregate=lambda name, group: 1)


def test_registering_the_same_dispatcher_twice_is_allowed(tmp_path):
    # arrange: idempotence is not the failure - rebinding to something ELSE is
    path = tmp_path / "_gen.py"
    path.write_text(taskgen.render(_load(_SHAPES), source="demo.yaml", product="sample"))
    spec = importlib.util.spec_from_file_location("_gen_same", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    dispatcher = lambda name, group: 0

    # act / assert: no raise
    module.register(typer.Typer(add_completion=False), aggregate=dispatcher)
    module.register(typer.Typer(add_completion=False), aggregate=dispatcher)


def test_an_aggregate_invoked_before_register_says_so(tmp_path):
    # arrange: `_aggregate(...)` on None was a TypeError about NoneType, which names neither the command
    # nor the missing call
    path = tmp_path / "_gen.py"
    path.write_text(taskgen.render(_load(_SHAPES), source="demo.yaml", product="sample"))
    spec = importlib.util.spec_from_file_location("_gen_unbound", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    # act / assert
    with pytest.raises(RuntimeError, match="no dispatcher is bound"):
        module.build()


# --- `with:` pins (netctl#1442) -----------------------------------------------------------------------

def test_a_with_override_on_a_required_parameter_does_not_give_it_a_default(tmp_path):
    # arrange: the defect. Substituting the value as a DEFAULT turned a mandatory argument into an
    # optional one and moved the failure out of the CLI parser into whatever the body does with a value
    # nobody passed - the exact failure the required-parameter branch exists to prevent, reached through
    # the branch above it.
    m = _load("""
words: 2
commands:
  pin: { impl: "simplon.test_impls:needs_site", help: "Pin a site." }
  other: { impl: "simplon.test_impls:nullary", help: "Other." }

ci:
  lab:
    tasks:
      pin: { command: "pin", with: { site: "be" } }
      other: { command: "other" }
""")

    # act
    text = taskgen.render(m, source="demo.yaml", product="sample")
    root = _assembled(m, tmp_path)

    # assert: no default, because no parameter - and the body still receives the value
    assert "def pin(ctx: typer.Context) -> None:" in text
    assert "needs_site(ctx, site='be')" in text
    leaf = _sub(_sub(root, "lab"), "pin")
    assert [p.name for p in leaf.params] == []


def test_a_pinned_parameter_cannot_be_set_from_the_command_line(tmp_path):
    # arrange: this is what "pins" has to mean to be worth the name - the suite runner's gate name is the
    # motivating case, and a user redirecting it would run one suite under another's identity
    m = _load("""
words: 2
commands:
  pin: { impl: "simplon.test_impls:needs_site", help: "Pin a site." }
  other: { impl: "simplon.test_impls:nullary", help: "Other." }

ci:
  lab:
    tasks:
      pin: { command: "pin", with: { site: "be" } }
      other: { command: "other" }
""")
    root = _assembled(m, tmp_path)

    # act
    result = CliRunner().invoke(root, ["lab", "pin", "--site", "zh"])

    # assert
    assert result.exit_code != 0


def test_an_optional_parameter_is_pinned_by_with_too_rather_than_merely_redefaulted(tmp_path):
    # arrange: one rule for one key. "sets the default" for an optional parameter and "pins" for a
    # required one is a distinction a reader has to open the body to predict.
    m = _load("""
words: 2
commands:
  seed: { impl: "simplon.test_impls:seed", help: "Seed." }
  other: { impl: "simplon.test_impls:nullary", help: "Other." }

ci:
  lab:
    tasks:
      seed: { command: "seed", with: { sites: "zh" } }
      other: { command: "other" }
""")

    # act
    leaf = _sub(_sub(_assembled(m, tmp_path), "lab"), "seed")

    # assert: `dry_run` stays settable, `sites` is gone
    assert [p.name for p in leaf.params] == ["dry_run"]


def test_describing_a_pinned_parameter_in_params_is_rejected():
    # arrange: a pinned parameter has no command line to appear on, so help text for it would be written
    # and never shown. On the COMMAND's own `params:`, which is where the contradiction lives - a
    # parameter the TASK documents and this instance pins is the design's canonical shape (one template
    # documents it once, every instance may pin it), so that half is dropped rather than refused.
    text = """
words: 2
commands:
  pin:
    impl: "simplon.test_impls:needs_site"
    help: "Pin a site."

ci:
  lab:
    tasks:
      pin:
        command: "pin"
        with: { site: "be" }
        params: { site: { help: "which site" } }
"""

    # act / assert: at LOAD, which is earlier than the render this rule used to be caught by - a
    # contradiction inside one command is a manifest error, and there is no reason to carry it as far as
    # the generator
    with pytest.raises(ValueError, match="pinned"):
        _load(text)


# --- a partial render, and the hybrid it enables (netctl#1444) ----------------------------------------

def test_rendering_a_subset_of_groups_covers_only_those(tmp_path):
    # arrange: how a product migrates off the reflective assembly without one all-or-nothing PR
    m = _load(_SHAPES)

    # act
    root = _assembled(m, tmp_path, groups=frozenset({"test"}))

    # assert: the chosen group and its flat aliases, nothing else
    assert _sub(root, "test") is not None
    assert _sub(root, "deploy") is None
    assert _sub(root, "unit").hidden is True


def test_the_generated_module_names_what_it_covers(tmp_path):
    # arrange: the product hands COVERED to the reflective assembly rather than restating the list
    m = _load(_SHAPES)

    # act
    module = _module(m, tmp_path, groups=frozenset({"test"}))

    # assert
    assert module.COVERED == frozenset({("test", "all"), ("test", "unit"), ("test", "internal")})


def test_covering_everything_is_the_default():
    # arrange / act
    full = taskgen.render(_load(_SHAPES), source="demo.yaml", product="sample")

    # assert
    assert '("deploy", "gradle")' in full and '("test", "unit")' in full


def test_generating_a_group_the_manifest_does_not_declare_is_rejected():
    # arrange: a typo in the migration list would otherwise generate nothing and read as "not migrated yet"
    # act / assert
    with pytest.raises(ValueError, match="tset"):
        taskgen.render(_load(_SHAPES), source="demo.yaml", product="sample",
                       groups=frozenset({"tset"}))


def test_a_nested_group_pulls_its_ancestor_into_the_render(tmp_path):
    # arrange: `support.git` cannot be registered without a `support` sub-app to hang from, and asking a
    # product to list both would be bookkeeping the generator can do
    m = _load("""
words: 2
commands:
  commit: { impl: "simplon.test_impls:no_context", help: "Commit." }
  unit: { impl: "simplon.test_impls:nullary", help: "One gate." }

ci:
  test:
    tasks:
      unit: { command: "unit", level: unit, type: functional }
support:
  groups:
    git:
      tasks:
        commit: { command: "commit" }
""")

    # act
    root = _assembled(m, tmp_path, groups=frozenset({"support.git"}))

    # assert
    assert _sub(_sub(_sub(root, "support"), "git"), "commit") is not None
    assert _sub(root, "test") is None


# --- si#1059: the groups a module registers are derived, and every group left out is named ----------------

# The bump netctl#2240 measured: the kernel moved two commands into a NEW subgroup `support.claude`, the
# product's hand-kept `generate:` list did not name it, and both commands vanished with the drift gate green.
_BUMPED = """
words: 2
commands:
  commit: { impl: "simplon.test_impls:no_context", help: "Commit." }
  md: { impl: "simplon.test_impls:nullary", help: "Write CLAUDE.md." }
  plugins: { impl: "simplon.test_impls:nullary", help: "Install the plugins." }
  unit: { impl: "simplon.test_impls:nullary", help: "One gate." }

ci:
  test:
    tasks:
      unit: { command: "unit", level: unit, type: functional }
support:
  groups:
    git:
      tasks:
        commit: { command: "commit" }
    claude:
      tasks:
        md: { command: "md" }
        plugins: { command: "plugins" }
"""


@pytest.fixture
def legacy_body():
    """`simplon.test_impls:legacy`, a body still carrying Typer in its signature (netctl#1444's state)."""
    import typer as _typer
    import simplon.test_impls as impls

    def legacy(dry_run: bool = _typer.Option(False, "--dry-run")):
        """A body that still has Typer in it."""

    impls.legacy = legacy
    yield
    del impls.legacy


def test_the_selection_is_every_group_holding_commands_with_nothing_listed():
    # arrange: no list anywhere - the selection is computed, so a subgroup the kernel adds is simply in it
    # act
    chosen = taskgen.selection(_load(_BUMPED))

    # assert
    assert chosen.groups == frozenset({"test", "support.git", "support.claude"})
    assert chosen.held_back == {}


def test_a_held_back_parent_holds_its_subtree_back_and_the_rest_still_writes(tmp_path, legacy_body):
    # arrange: the review's B1 probe - `support` holds a Typer-default body, `support.git` a clean one. The
    # guard refused this; derived, the module writes `test`, and `support` takes `support.git` with it, because
    # the module cannot hang `support git` from a `support` sub-app it does not register.
    m = _load("""
words: 2
commands:
  old: { impl: "simplon.test_impls:legacy", help: "Old." }
  commit: { impl: "simplon.test_impls:no_context", help: "Commit." }
  unit: { impl: "simplon.test_impls:nullary", help: "One gate." }

ci:
  test:
    tasks:
      unit: { command: "unit", level: unit, type: functional }
support:
  tasks:
    old: { command: "old" }
  groups:
    git:
      tasks:
        commit: { command: "commit" }
""")
    target = tmp_path / "_generated_cli.py"

    # act
    chosen = taskgen.selection(m)
    taskgen.write(m, target, source="demo.yaml", product="sample", groups=chosen.groups)

    # assert: written, and each group left out is named with the body that holds it back
    assert chosen.groups == frozenset({"test"})
    assert set(chosen.held_back) == {"support", "support.git"}
    assert all("OptionInfo" in reasons[0] for reasons in chosen.held_back.values())
    assert '("test", "unit")' in target.read_text()


def test_a_blocked_child_holds_back_its_whole_top_level_tree_and_the_assembly_takes_it(tmp_path, legacy_body):
    # arrange: re-review I1 - `support` clean, `support.git` on Typer defaults. Selecting `support` alone left
    # `simplon.cli.assemble(skip=COVERED)` hanging `support git` from a parent it never built (`KeyError:
    # 'support'`). One blocked node holds back its top-level group with everything under it; `test` is a
    # separate tree and stays generated.
    from simplon import cli as simplon_cli
    m = _load("""
words: 2
commands:
  doctor: { impl: "simplon.test_impls:nullary", help: "Doctor." }
  old: { impl: "simplon.test_impls:legacy", help: "Old." }
  unit: { impl: "simplon.test_impls:nullary", help: "One gate." }

ci:
  test:
    tasks:
      unit: { command: "unit", level: unit, type: functional }
support:
  tasks:
    doctor: { command: "doctor" }
  groups:
    git:
      tasks:
        old: { command: "old" }
""")

    # act
    chosen = taskgen.selection(m)
    module = _module(m, tmp_path, groups=chosen.groups)
    app = typer.Typer(add_completion=False)
    module.register(app, aggregate=lambda name, group: 0)
    simplon_cli.assemble(app, m, product="sample", skip=module.COVERED)
    root = get_command(app)

    # assert: the whole support tree is held back and named, and both halves hang where they belong
    assert chosen.groups == frozenset({"test"})
    assert set(chosen.held_back) == {"support", "support.git"}
    assert all("`support git old`" in reasons[0] for reasons in chosen.held_back.values())
    assert _sub(_sub(root, "support"), "doctor") is not None
    assert _sub(_sub(_sub(root, "support"), "git"), "old") is not None
    assert _sub(_sub(root, "test"), "unit") is not None


def test_a_blocked_subgroup_leaves_a_separate_top_level_tree_generated(legacy_body):
    # arrange: sibling trees are independent - `support.git` blocked does not hold back `test`
    m = _load(_BUMPED.replace('commit: { impl: "simplon.test_impls:no_context"',
                              'commit: { impl: "simplon.test_impls:legacy"'))

    # act
    chosen = taskgen.selection(m)

    # assert
    assert chosen.groups == frozenset({"test"})
    assert set(chosen.held_back) == {"support.git", "support.claude"}


def test_a_body_module_that_fails_to_import_with_another_error_names_the_command(tmp_path, monkeypatch):
    # arrange: N2 - a module raising something other than ImportError at import keeps its cause and says which
    # command it was generating
    (tmp_path / "si1059_broken.py").write_text("raise RuntimeError('boom at import')\n")
    monkeypatch.syspath_prepend(str(tmp_path))
    m = _load(_BUMPED.replace('md: { impl: "simplon.test_impls:nullary"', 'md: { impl: "si1059_broken:md"'))

    # act / assert
    with pytest.raises(RuntimeError, match="boom at import") as raised:
        taskgen.selection(m)
    assert "`support claude md`" in "\n".join(getattr(raised.value, "__notes__", []))


def test_a_body_that_does_not_import_is_refused_naming_the_command_and_the_cause():
    # arrange: an import failure is not migration state; counted as held back it would be dropped silently
    m = _load(_BUMPED.replace('md: { impl: "simplon.test_impls:nullary"',
                              'md: { impl: "simplon.no_such_module:md"'))

    # act / assert
    with pytest.raises(ValueError) as refused:
        taskgen.selection(m)
    assert "`support claude md`" in str(refused.value)
    assert "cannot import module 'simplon.no_such_module'" in str(refused.value)


def test_a_with_value_with_no_literal_is_refused_rather_than_held_back():
    # arrange: a manifest defect, not a body still migrating
    import datetime
    m = _load(_MANIFEST)
    spec = m.tasks["lab"]["seed"]
    m.tasks["lab"]["seed"] = dataclasses.replace(spec, with_={"sites": datetime.date(2026, 1, 1)})

    # act / assert
    with pytest.raises(ValueError, match=r"`lab seed`: .* cannot be written into generated source"):
        taskgen.selection(m)


# --- unrenderable(): which bodies still hold the migration back ---------------------------------------

def test_unrenderable_names_the_commands_whose_bodies_cannot_be_written():
    # arrange: a body carrying a typer.Option default, as the unmigrated kernel bodies do
    import typer as _typer

    def legacy(dry_run: bool = _typer.Option(False, "--dry-run")):
        """A body that still has Typer in it."""

    import simplon.test_impls as impls
    impls.legacy = legacy
    try:
        m = _load("""
words: 2
commands:
  legacy: { impl: "simplon.test_impls:legacy", help: "Legacy." }
  push: { impl: "simplon.test_impls:nullary", help: "Push." }

ci:
  git:
    tasks:
      legacy: { command: "legacy" }
      push: { command: "push" }
""")

        # act
        blocked = taskgen.unrenderable(m)

        # assert: named, with the reason, and the clean neighbour absent
        assert set(blocked) == {("git", "legacy")}
        assert "OptionInfo" in blocked[("git", "legacy")]
    finally:
        del impls.legacy


def test_unrenderable_is_empty_for_a_fully_migrated_manifest():
    # arrange / act / assert
    assert taskgen.unrenderable(_load(_SHAPES)) == {}


# --- import order (netctl#1446) -----------------------------------------------------------------------

def test_the_impl_imports_come_after_register_so_either_import_order_works():
    # arrange: the product's CLI module imports THIS one and calls register() from its own body, while
    # this one imports the product's CLI module back for its impls. Whichever is imported first, the
    # other's body runs to completion inside it - so `register` must be DEFINED by then, or importing
    # this module first raises AttributeError on `register`.
    text = taskgen.render(_load(_SHAPES), source="demo.yaml", product="sample")

    # act
    lines = text.splitlines()
    register_at = next(i for i, line in enumerate(lines) if line.startswith("def register("))
    imports_at = [i for i, line in enumerate(lines)
                  if line.startswith("import simplon.test_impls")]

    # assert
    assert imports_at, "the impl import is missing entirely"
    assert min(imports_at) > register_at


def test_rendering_no_groups_at_all_still_runs_the_manifest_wide_clash_check():
    # arrange: `unrenderable()` reports per COMMAND, so a manifest-wide identifier clash is invisible to
    # it. This is how a product asserts none is hiding behind an empty report - render nothing, and the
    # check that belongs to no single command still runs.
    m = _load("""
words: 2
commands:
  all: { impl: "simplon.test_impls:nullary", help: "Every test." }
  deploy-all: { impl: "simplon.test_impls:no_context", help: "Every deploy step." }
  test_all: { impl: "simplon.test_impls:seed", help: "Something else." }

ci:
  test:
    tasks:
      all: { command: "all", level: system, type: functional }
  misc:
    tasks:
      test_all: { command: "test_all" }
cd:
  deploy:
    tasks:
      all: { command: "deploy-all" }
""")

    # act / assert: nothing is rendered and the clash is still found
    assert taskgen.unrenderable(m) == {}
    with pytest.raises(ValueError, match="shadow"):
        taskgen.render(m, source="demo.yaml", product="sample", groups=frozenset())


# --- a group's declared `help:` reaches the generated module too (si#75) --------------------------------
#
# Two mechanisms render this tree - `simplon.cli.assemble` at run time and this generator into a committed
# file - and a description that arrived in one of them only would be a new place for the same defect to
# hide. The blurb is one function (`clitaxonomy.group_help`) since si#75; the second test below is what
# holds the two to it rather than trusting that they still call it.
#
# THEY ARE TWO OF FOUR, which si#77 found the hard way: the generated command reference showed no
# description for another release, because nothing said how many surfaces there were. The population lives
# in `tests/test_group_blurb_surfaces.py` now. These two tests stay here because this is also the only
# arrangement in which a PRODUCT declares the description itself - with no catalogue to own the groups -
# and the census over there runs on the locked arrangement every real product is in.

_DECLARED_HELP_MANIFEST = """
words: 2
commands:
  fmt: { impl: "simplon.test_impls:nullary", help: "Format the sources." }
  up: { impl: "simplon.test_impls:nullary", help: "Bring it up." }
  push: { impl: "simplon.test_impls:nullary", help: "Push." }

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


def test_the_generated_module_carries_each_groups_declared_help(tmp_path):
    # arrange
    m = _load(_DECLARED_HELP_MANIFEST)

    # act
    text = taskgen.render(m, source="demo.yaml", product="sample")

    # assert: the declaration, and for an env-first group the addressing hint as its second paragraph (si#1188)
    assert "help='Host preflight, environment introspection and host tooling.'" in text
    assert "help='Version-control helpers.'" in text
    assert "help='Put them into an environment.\\n\\n" \
           "Per environment: `sample <env> deploy <cmd>` (default dev).'" in text
    # a group that declares none keeps the sentence synthesized from its token
    assert "help='code commands'" in text
    assert "support commands." not in text, \
        "die generierte Datei zeigt weiter den erfundenen Satz statt des deklarierten `help:`"


def test_both_mechanisms_render_the_same_group_blurb(tmp_path):
    # arrange: the generated module and the run-time assembly, from ONE manifest. The ticket that raised
    # si#75 asked for exactly this - a declared description that reached one renderer and not the other
    # would be the defect moved, not removed.
    from simplon import cli

    m = _load(_DECLARED_HELP_MANIFEST)
    generated = _module(m, tmp_path, product="sample")
    gen_app = typer.Typer(add_completion=False, no_args_is_help=True)
    generated.register(gen_app)
    live_app = typer.Typer(add_completion=False, no_args_is_help=True)
    cli.assemble(live_app, m, product="sample")

    def blurb(app, *path):
        node = get_command(app)
        for name in path:
            node = node.get_command(click.Context(node), name)
        return node.help or ""

    # act / assert
    for path in (("code",), ("deploy",), ("support",), ("support", "git")):
        assert blurb(gen_app, *path) == blurb(live_app, *path), \
            f"die beiden Mechanismen beschreiben '{' '.join(path)}' verschieden"
    assert blurb(live_app, "support").startswith("Host preflight"), \
        "beide Mechanismen sind einig - und beide zeigen den erfundenen Satz"


# --- si#344 C.3: a command that produces is wrapped in the result check ------------------------------

def _render_with_produces(produces):
    """The default manifest's one leaf, bound to produce `produces`, rendered."""
    m = _load()
    spec = dataclasses.replace(m.tasks["lab"]["seed"], produces=produces)
    return taskgen.render(m._replace(tasks={"lab": {"seed": spec}}), source="m.yaml", product="demo")


def test_a_command_that_produces_wraps_its_call_in_the_result_check():
    # arrange: a leaf bound to produce `checked`
    text = _render_with_produces({"test-result": ("checked",)})

    # assert
    assert "_results.held(_results.before(('checked',)), _rc(" in text
    assert "from simplon.manifest import results as _results" in text


def test_a_command_that_produces_nothing_has_no_result_check():
    # arrange
    text = _render_with_produces({})

    # assert
    assert "_results" not in text


def test_a_command_bound_to_evidence_reads_it_before_its_body_runs():
    # arrange: si#434 - a refused release never calls its body; si#439 - the body runs inside the guard
    from simplon.model.artifactschema import PORTS

    m = _load()
    spec = dataclasses.replace(m.tasks["lab"]["seed"], consumes={"evidence": ("checked",)},
                               ports=PORTS["release:image"])

    # act
    text = taskgen.render(m._replace(tasks={"lab": {"seed": spec}}), source="m.yaml", product="demo")

    # assert
    assert "_results.guarded(('checked',), lambda: _rc(" in text
    assert "from simplon.manifest import results as _results" in text


def test_a_command_with_a_bound_list_port_runs_its_call_within_the_bound_names():
    # arrange: si#553 - a port with no `param` hands its names to the body through `bound.names`
    from simplon.model.artifactschema import Port

    m = _load()
    spec = dataclasses.replace(m.tasks["lab"]["seed"], consumes={"files": ("a", "b")},
                               ports=(Port("files", "input", "file", "", ()),))

    # act
    text = taskgen.render(m._replace(tasks={"lab": {"seed": spec}}), source="m.yaml", product="demo")

    # assert
    assert "_bound.within({'files': ('a', 'b')}, lambda: _rc(" in text
    assert "from simplon.manifest import bound as _bound" in text


def test_a_command_with_no_bound_list_port_has_no_bound_wrapper():
    text = _render_with_produces({})
    assert "_bound" not in text


def test_a_generated_cli_runs_a_catalogue_coordinates_class_not_just_builds_it():
    # arrange: si#400 4c - a coordinate's impl names its task class; `Class(...)` would build an instance and
    # run nothing, with rc 0, so the generated call must go through `run`
    from simplon.manifest import catalogue as catalogue_mod, load as manifest_mod
    from simplon.tasks import taskgen as taskgen_mod
    text = "product: demo\nwords: 2\nci:\n  build:\n    tasks:\n      push: { command: \"vcs:push\" }\n"
    mf = manifest_mod.load(text, catalogue=catalogue_mod.load())

    # act
    out = taskgen_mod.render(mf, source="demo.yaml", product="demo")

    # assert
    assert "simplon.tasks.vcs_push.VcsPush().run(" in out


# --- si#1251: the kernel's own release is rehearsable now that release:tag takes a dry_run -------------------------

def test_this_kernels_own_release_all_is_rehearsed_with_no_leaf_refused():
    # arrange: si#1124 refused it by name at `release.tag`, which took no `dry_run`
    mf = ownmanifest.loaded()

    # act
    planned = taskgen.rehearsal(mf, "release", "all")

    # assert: nothing blocks it, and the tag is handed its own flag
    assert planned.blocked == ()
    assert planned.flags.get("tag") == "--dry-run", planned.flags
