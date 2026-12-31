"""Unit tests for the manifest-driven CLI assembly engine (simplon.manifest.load): the pure
YAML load + schema validation of the nested group -> command -> spec TREE (#729), the impl-reference
resolution, and the shared-taxonomy build - exercised on a SYNTHETIC manifest so the engine is validated
independently of any product's command set. No Typer, no product impls; AAA throughout.
"""
import dataclasses
import json
import os
import pathlib
import subprocess
import sys
import textwrap

import pytest

from simplon.model import work
from simplon.manifest import catalogue as catalogue_mod
from simplon.manifest import load as manifest

_OK = """
product: demo
words: 2
commands:
  fmt: { impl: "demo.impls:fmt", help: "Format the sources." }
  lint: { impl: "demo.impls:lint", help: "Lint the sources." }
  build: { impl: "demo.impls:build", help: "Build the artefacts." }
  up: { impl: "demo.impls:up", help: "Deploy up.", passthrough_args: true }
  down: { impl: "demo.impls:down", help: "Tear down." }

ci:
  code:
    tasks:
      fmt: { command: "fmt" }
      lint: { command: "lint" }
  build:
    tasks:
      build: { command: "build" }
cd:
  deploy:
    tasks:
      up: { command: "up" }
      down: { command: "down" }
"""


def test_load_reads_the_groups_tree_as_membership_and_specs():
    # arrange / act
    mf = manifest.load(_OK)

    # assert: `groups` is the membership projection (each group's ordered command names) ...
    assert mf.groups == {"code": ("fmt", "lint"), "build": ("build",), "deploy": ("up", "down")}
    # ... which of them are env-first, read off the tree: `deploy` stands under `cd:` ...
    assert mf.taxonomy().env_groups == frozenset({"deploy"})
    # ... and the field the deleted `env_groups:` key used to fill says the same, derived from that tree
    assert mf.env_groups == frozenset({"deploy"})
    # ... and `commands` is the nested spec tree, resolved via spec_for(group, name)
    assert set(mf.tasks) == {"code", "build", "deploy"}
    assert set(mf.tasks["code"]) == {"fmt", "lint"}
    assert mf.spec_for("code", "fmt").impl == "demo.impls:fmt"
    assert mf.spec_for("code", "fmt").help == "Format the sources."


def test_load_reads_the_passthrough_args_flag_defaulting_to_false():
    # arrange / act
    mf = manifest.load(_OK)

    # assert: only the command that declared it is a passthrough command
    assert mf.spec_for("deploy", "up").passthrough_args is True
    assert mf.spec_for("code", "fmt").passthrough_args is False


def test_taxonomy_reuses_the_shared_env_gate_built_from_the_manifest():
    # arrange
    mf = manifest.load(_OK)

    # act
    tax = mf.taxonomy()

    # assert: the flat single-member group, the env requirement, and the verdicts come from the shared engine
    assert tax.is_flat_command_group("build") is True
    assert tax.is_flat_command_group("code") is False
    assert tax.group_requires_env("deploy") is True
    assert tax.env_verdict("fmt", env_explicit=True) == "reject-env"
    assert tax.env_verdict("up", env_explicit=False) == "gate-backend"
    assert tax.env_verdict("fmt", env_explicit=False) == "ok"


def test_load_rejects_a_manifest_with_no_commands():
    # arrange / act / assert: a manifest placing no command under `ci:`, `cd:` or `support:` (unknown
    # top-level keys are ignored)
    with pytest.raises(ValueError, match="declares no commands under ci:, cd: or support:"):
        manifest.load("product: demo\nwords: 2\n")


def test_load_refuses_a_document_that_does_not_parse_by_naming_the_mark():
    # arrange: the si#222 shape - two stray characters in front of the opening `#`, so line 1 stops
    # being a comment and the mapping below it is a parse error rather than a section
    text = "00# the header comment\n\nproduct: demo\nwords: 2\n"

    # act / assert: a refusal carrying the parser's OWN mark and problem, not a `yaml.YAMLError`
    # eight frames deep (a YAMLError is not a ValueError, so this raises clause is the assertion)
    with pytest.raises(ValueError) as caught:
        manifest.load(text)
    message = str(caught.value)
    assert "is not valid YAML" in message
    assert "line 3, column 8" in message
    assert "mapping values are not allowed here" in message
    # and with no file name to print, the sentence still stands on its own
    assert message.startswith("the manifest is not valid YAML")


def test_load_names_the_construct_the_parser_was_inside_when_it_gave_up():
    # arrange: a tab where the indentation should be - the slip a human makes in a file they are
    # editing, and the shape whose `problem` alone ("found character '\t'") says nothing about WHERE
    text = "words: 2\nci:\n\tcode: {}\n"

    # act / assert: yaml's own context clause is carried, not dropped
    with pytest.raises(ValueError) as caught:
        manifest.load(text)
    message = str(caught.value)
    assert "while scanning for the next token" in message
    assert "cannot start any token" in message


def test_load_refuses_a_document_with_a_control_character_without_printing_a_placeholder():
    # arrange: a stray control character (a bad paste, a half-written file) - the ONE parse failure
    # that carries no mark, and whose `str()` embeds yaml's "<unicode string>" stream name
    text = "product: demo\nwords: 2\n\x01ci: {}\n"

    # act
    with pytest.raises(ValueError) as caught:
        manifest.load(text, manifest_path="/repo/swi.yaml")

    # assert: the file is named and yaml's placeholder for a string it was handed never appears - it
    # is the thing `manifest_path` exists to replace, so printing both would answer with two names
    message = str(caught.value)
    assert "<unicode string>" not in message
    assert "/repo/swi.yaml" in message
    assert "special characters are not allowed" in message
    assert "position 23" in message


# A name owned by two groups, each nesting its OWN spec - the #519 shape (netctl: `test all` runs every test
# stage, `deploy all` stays the full e2e bring-up). Nesting resolves the collision; no dotted keys.
_DUPLICATE_OK = """
words: 2
commands:
  unit: { impl: "demo.impls:unit", help: "Unit gate." }
  all: { impl: "demo.impls:test_all", help: "Run every test stage." }
  up: { impl: "demo.impls:up", help: "Deploy up." }
  deploy-all: { impl: "demo.impls:deploy_all", help: "Full e2e bring-up." }

ci:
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


def test_load_resolves_a_name_owned_by_several_groups_by_nesting():
    # arrange / act
    mf = manifest.load(_DUPLICATE_OK)

    # assert: each group resolves ITS own spec for the shared name; unique names resolve too
    assert mf.spec_for("test", "all").impl == "demo.impls:test_all"
    assert mf.spec_for("deploy", "all").impl == "demo.impls:deploy_all"
    assert mf.spec_for("test", "unit").impl == "demo.impls:unit"


def test_spec_by_name_resolves_an_unambiguous_command_but_not_an_ambiguous_one():
    # arrange: `unit` is owned by exactly one group; `all` is owned by two
    mf = manifest.load(_DUPLICATE_OK)

    # act / assert: the bare-name flat view returns the sole owner's spec, and None for the ambiguous name
    assert mf.spec_by_name("unit").impl == "demo.impls:unit"
    assert mf.spec_by_name("all") is None
    assert mf.spec_by_name("nonesuch") is None


def test_path_by_name_returns_the_dotted_path_for_a_unique_owner_only():
    # arrange: `unit` is owned by exactly one group; `all` is owned by two
    mf = manifest.load(_DUPLICATE_OK)

    # act / assert: the sole owner yields the dotted group.command path; ambiguous and unknown yield None
    assert mf.path_by_name("unit") == "test.unit"
    assert mf.path_by_name("all") is None
    assert mf.path_by_name("nonesuch") is None


def test_load_rejects_a_group_member_with_an_empty_spec():
    # arrange: `lint` is a member of code but carries no impl/help (an empty spec body)
    text = ("""
words: 2
commands:
  fmt: { impl: "m:f", help: "x" }

ci:
  code:
    tasks:
      fmt: { command: "fmt" }
      lint: {}
""")

    # act / assert: an empty spec fails loudly, naming the owning group + command. A command is an
    # instance of a task, so "empty" now means it names neither one nor a plan.
    with pytest.raises(ValueError, match="task 'code lint' declares neither `command:` nor `depends_on:`"):
        manifest.load(text)


def test_load_rejects_a_command_with_a_missing_help():
    # arrange: fmt has an impl but no help
    text = """
words: 2
commands:
  fmt: { impl: "m:f" }

ci:
  code:
    tasks:
      fmt: { command: "fmt" }
"""

    # act / assert
    with pytest.raises(ValueError, match="missing help"):
        manifest.load(text)


@pytest.mark.parametrize("bad_impl", ["nocolon", ":func", "module:", "a:b:c"])
def test_load_rejects_a_malformed_impl_reference(bad_impl):
    # arrange: an impl that is not a clean "module:function"
    text = f"words: 2\ncommands:\n  fmt: {{ impl: '{bad_impl}', help: 'x' }}\nci:\n  code:\n    tasks:\n      fmt: {{ command: fmt }}\n"

    # act / assert
    with pytest.raises(ValueError, match="module:function"):
        manifest.load(text)


def test_resolve_impl_imports_the_module_and_returns_the_function():
    # arrange: an impl reference to a real importable function (stdlib, so the test needs no product code)
    spec = work.Task(impl="json:dumps", help="x")

    # act
    fn = manifest.resolve_impl(spec)

    # assert: it is exactly json.dumps and is callable
    assert fn is json.dumps
    assert fn([1, 2]) == "[1, 2]"


def test_resolve_impl_raises_a_clear_error_on_a_missing_module():
    # arrange
    spec = work.Task(impl="no_such_module_xyz:foo", help="x")

    # act / assert
    with pytest.raises(ValueError, match="cannot import module"):
        manifest.resolve_impl(spec)


def test_resolve_impl_raises_a_clear_error_on_a_missing_function():
    # arrange
    spec = work.Task(impl="json:no_such_function_xyz", help="x")

    # act / assert
    with pytest.raises(ValueError, match="has no attribute"):
        manifest.resolve_impl(spec)


# --- removed composites (#898): a leftover `composites:` key fails loudly ---------------------------

def test_load_rejects_a_leftover_composites_key_loudly():
    # arrange: a manifest still carrying the removed `composites:` section
    text = _OK + "composites:\n  bringup: { steps: [fmt, lint] }\n"

    # act / assert: it is NOT silently dropped by the unknown-key tolerance; the error points at depends_on
    with pytest.raises(ValueError, match="'composites', which has been removed.*depends_on"):
        manifest.load(text)


def test_load_ignores_other_unknown_top_level_keys():
    # arrange: product build data in extra top-level sections - `images:` was the example until si#344 B2
    # folded it into `artifacts:` (the backward-compatible tolerance)
    text = _OK + "volumes:\n  build_cache: demo-cache\nlab:\n  sites: 2\n"

    # act
    mf = manifest.load(text)

    # assert: only `composites` gets the targeted rejection; everything else stays ignored
    assert set(mf.tasks) == {"code", "build", "deploy"}


# --- depends_on (#895): the command dependency model -------------------------------------------------
# Under the v1 impl-XOR-depends_on lock a LEAF never carries deps, so every chain flows through impl-less
# AGGREGATES. A diamond on purpose: bringup reaches `prep` both directly and via `stage`, so prep's
# leaves are reachable twice - the plan must still run each exactly once.

# `prep` is a diamond: `bringup` reaches it directly AND through `stage`. Both declarers therefore carry
# the same stop_on_failure, which loader rule 6 (netctl#1319) requires of two aggregates in ONE plan.
_DEPS = """
product: demo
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
      stage:
        help: "Prep + deploy up."
        depends_on: ["prep", "up"]
        stop_on_failure: true
      bringup:
        help: "Full bring-up."
        depends_on: ["stage", "prep", "seed"]
        stop_on_failure: true
"""


def test_load_reads_depends_on_and_stop_on_failure_defaulting_to_empty_and_false():
    # arrange / act
    mf = manifest.load(_DEPS)

    # assert: declared deps come through as tuples; a leaf defaults to () / False
    assert mf.spec_for("build", "prep").depends_on == ("install", "build")
    assert mf.spec_for("deploy", "bringup").depends_on == ("stage", "prep", "seed")
    assert mf.spec_for("deploy", "bringup").stop_on_failure is True
    # since si#400 4d a leaf is a Task and has neither field; an aggregate's flag defaults to False
    assert isinstance(mf.spec_for("build", "install"), work.Task)
    assert mf.spec_for("build", "prep").stop_on_failure is False


def test_plan_for_resolves_transitively_in_dependency_order_and_dedups_the_diamond():
    # arrange: bringup reaches prep twice (directly and via stage), so its leaves are reachable twice
    mf = manifest.load(_DEPS)

    # act
    plan = mf.plan_for("bringup")

    # assert: every transitive dep before its dependant, each unique command exactly once
    assert plan == ("install", "build", "up", "seed")


def test_plan_for_never_emits_an_impl_less_aggregate_only_its_leaves():
    # arrange / act
    mf = manifest.load(_DEPS)
    plan = mf.plan_for("bringup")

    # assert: the aggregates contribute their leaves, never themselves
    assert "bringup" not in plan and "stage" not in plan and "prep" not in plan


def test_plan_for_a_nested_aggregate_and_a_bare_leaf():
    # arrange / act
    mf = manifest.load(_DEPS)

    # assert: a nested aggregate expands to its transitive leaves; a leaf plans as just itself
    assert mf.plan_for("stage") == ("install", "build", "up")
    assert mf.plan_for("install") == ("install",)


def test_plan_for_rejects_an_unknown_command_name():
    # arrange
    mf = manifest.load(_DEPS)

    # act / assert
    with pytest.raises(ValueError, match="no unambiguous command named 'nope'"):
        mf.plan_for("nope")


def test_plan_for_disambiguates_an_ambiguous_root_via_the_group_keyword():
    # arrange: `all` is owned by test AND deploy (the #519 shape), so the bare name cannot resolve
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
    mf = manifest.load(text)

    # act / assert: the group keyword resolves each owner's own aggregate; the bare name fails loudly
    assert mf.plan_for("all", group="test") == ("unit",)
    assert mf.plan_for("all", group="deploy") == ("up",)
    with pytest.raises(ValueError, match="no unambiguous command named 'all'"):
        mf.plan_for("all")


def test_load_rejects_a_dependency_naming_an_unknown_command():
    # arrange: prep depends on a command that is not in the manifest
    text = _DEPS.replace('depends_on: ["install", "build"]', 'depends_on: ["nope", "build"]')

    # act / assert: the error names the owning command and the bad dependency
    with pytest.raises(ValueError, match="task 'build.prep': dependency 'nope' is not a task"):
        manifest.load(text)


def test_load_rejects_a_dependency_naming_an_ambiguous_command():
    # arrange: `all` is owned by two groups, so no bare dependency can name it
    text = """
words: 2
commands:
  all: { impl: "demo.impls:test_all", help: "Every test stage." }
  deploy-all: { impl: "demo.impls:deploy_all", help: "Full bring-up." }

ci:
  test:
    tasks:
      all: { command: "all", level: system, type: functional }
cd:
  deploy:
    tasks:
      all: { command: "deploy-all" }
      combo: { help: "Aggregate over an ambiguous name.", depends_on: ["all"] }
"""

    # act / assert
    with pytest.raises(ValueError, match="task 'deploy.combo': dependency 'all' is ambiguous"):
        manifest.load(text)


def test_load_rejects_a_dependency_cycle_naming_its_path():
    # arrange: a -> b -> a
    text = """
words: 2
ci:
  code:
    tasks:
      a: { help: "A.", depends_on: ["b"] }
      b: { help: "B.", depends_on: ["a"] }
"""

    # act / assert: the 3-colour DFS reports the cycle path
    with pytest.raises(ValueError, match="dependency cycle: a -> b -> a"):
        manifest.load(text)


# --- si#580: a dependency named by its group path ----------------------------------------------------------
# firn's case, against the REAL catalogue: the product's `build toolchain` and the kernel-placed `support
# toolchain` share a bare name, so a bare `depends_on: [toolchain]` cannot say which one it means.

_FIRN_TOOLCHAIN = """
product: p
words: 2
commands:
  t: { impl: "m:f" }
ci:
  build:
    tasks:
      toolchain: { command: t, help: "Build the toolchain image." }
      compile: { command: t, help: "Compile." }
cd:
  deploy:
    tasks:
      dev: { depends_on: [%s], help: "Bring up a dev box." }
"""


def _firn(deps: str) -> "manifest.Manifest":
    return manifest.load(_FIRN_TOOLCHAIN % deps, catalogue=catalogue_mod.load())


def test_a_dependency_named_by_its_group_path_plans_that_groups_command():
    # act
    mf = _firn('"build toolchain"')

    # assert: the plan names the build group's command, by the spelling that tells it from support's
    assert mf.plan_for("dev", group="deploy") == ("build toolchain",)
    assert mf.spec_by_name("build toolchain") is mf.spec_for("build", "toolchain")
    assert mf.path_by_name("build toolchain") == "build.toolchain"
    leaves = mf.plan_tree_for("dev", group="deploy").leaves()
    assert [(leaf.name, leaf.path) for leaf in leaves] == [("build toolchain", "build.toolchain")]
    assert leaves[0].spec is mf.spec_for("build", "toolchain")


def test_firns_own_manifest_loads_with_its_toolchain_named_by_its_group_path():
    """The frozen firn fixture as firn would write it after si#580: no rename (`realmanifests.HAND_EDITS`
    stands one in for the rename it needed before), the dependency qualified instead."""
    import realmanifests
    from simplon.tasks.migrate import migrate_text

    # arrange
    raw = (realmanifests.FIXTURES / "firn.yaml").read_text(encoding="utf-8")
    for anchor, edited in realmanifests.HAND_EDITS["firn"][2:]:  # si#1194: firn's own move to `support runner`
        raw = raw.replace(anchor, edited)
    raw = raw.replace("depends_on: [preflight, toolchain, extension, devcontainer-only]",
                      "depends_on: [preflight, build toolchain, extension, devcontainer-only]")
    text = realmanifests.answer_release_rule("firn", migrate_text(raw).text)

    # act
    mf = manifest.load(text, catalogue=catalogue_mod.load())

    # assert: the devcontainer plan builds the toolchain image, and does not rewrite the pin
    paths = [leaf.path for leaf in mf.plan_tree_for("devcontainer", group="deploy").leaves()]
    assert "build.toolchain" in paths and "support.toolchain" not in paths
    assert "build toolchain" in mf.plan_for("devcontainer", group="deploy")


def test_plan_for_and_plan_tree_for_agree_over_qualified_and_bare_spellings_of_one_command():
    # arrange: `compile` has one owner, so `build compile` and `compile` are the SAME command - planned once,
    # under the one spelling, by both planners
    mf = _firn('"build toolchain", "build compile", compile')

    # act
    flat = mf.plan_for("dev", group="deploy")
    tree = mf.plan_tree_for("dev", group="deploy")

    # assert
    assert flat == ("build toolchain", "compile")
    assert tuple(leaf.name for leaf in tree.leaves()) == flat
    assert mf.spec_for("deploy", "dev").depends_on == ("build toolchain", "compile", "compile")


def test_a_qualified_dependency_naming_no_command_is_refused_with_what_the_group_holds():
    # act / assert: a member the group does not hold
    with pytest.raises(ValueError, match=r"task 'deploy.dev': dependency 'build nope' names no task - "
                                         r"group 'build' holds: compile, toolchain"):
        _firn('"build nope"')
    # act / assert: a group the manifest does not declare
    with pytest.raises(ValueError, match=r"task 'deploy.dev': dependency 'nogroup toolchain' names no "
                                         r"task - the manifest has no group 'nogroup'"):
        _firn('"nogroup toolchain"')


def test_a_bare_ambiguous_dependency_is_still_refused_and_names_the_qualified_spellings():
    # act / assert
    with pytest.raises(ValueError) as refused:
        _firn("toolchain")
    said = str(refused.value)
    assert "task 'deploy.dev': dependency 'toolchain' is ambiguous (owned by groups ['build', 'support'])" in said
    assert "'build toolchain'" in said and "'support toolchain'" in said


def test_a_cycle_through_qualified_dependencies_is_refused():
    # arrange: two `all`s, each depending on the other by its group path
    text = """
words: 2
ci:
  test:
    tasks:
      all: { help: "A.", depends_on: ["deploy all"] }
cd:
  deploy:
    tasks:
      all: { help: "B.", depends_on: ["test all"] }
"""

    # act / assert
    with pytest.raises(ValueError, match=r"dependency cycle: (test all -> deploy all -> test all|"
                                         r"deploy all -> test all -> deploy all)"):
        manifest.load(text)


def test_a_qualified_dependency_into_a_nested_group_is_spelt_with_every_segment():
    # arrange: `generate` in `support.tasks` and in `build` - the path is two words, as the CLI types it
    text = """
words: 2
commands:
  g: { impl: "m:g", help: "G." }
ci:
  build:
    tasks:
      generate: { command: g }
      all: { help: "All.", depends_on: ["support tasks generate"] }
support:
  groups:
    tasks:
      tasks:
        generate: { command: g }
"""

    # act
    mf = manifest.load(text)

    # assert
    assert mf.plan_for("all", group="build") == ("support tasks generate",)
    assert mf.path_by_name("support tasks generate") == "support.tasks.generate"


def test_load_takes_a_command_that_both_instantiates_a_task_and_plans_others():
    # arrange: si#1126 lifted the v1 lock - a leaf may plan its dependencies before its own task
    text = ("""
words: 2
commands:
  fmt: { impl: "m:f", help: "x" }
  fix: { impl: "m:g", help: "y" }

ci:
  code:
    tasks:
      fmt: { command: "fmt" }
      fix: { command: "fix", depends_on: ["fmt"] }
""")

    # act
    spec = manifest.load(text).tasks["code"]["fix"]

    # assert: the leaf it was, carrying the plan
    assert isinstance(spec, work.Task)
    assert (spec.command, spec.depends_on) == ("fix", ("fmt",))


def test_load_still_rejects_a_command_with_neither_a_task_nor_depends_on():
    # arrange: a command that names no body and plans nothing is neither a leaf nor an aggregate
    text = """
words: 2
ci:
  code:
    tasks:
      fmt: { help: "x" }
"""

    # act / assert: it is refused by name, and the message says which of the two it has to pick
    with pytest.raises(ValueError, match="task 'code fmt' declares neither `command:` nor `depends_on:`"):
        manifest.load(text)


def test_load_rejects_an_aggregate_declaring_passthrough_args():
    # arrange: a passthrough command forwards trailing args to ONE tool; an aggregate's plan runs each
    # leaf as its own subprocess, so there is no single forwarding target (#896)
    text = ("""
words: 2
commands:
  fmt: { impl: "m:f", help: "x" }

ci:
  code:
    tasks:
      fmt: { command: "fmt" }
      fix: { help: "y", depends_on: ["fmt"], passthrough_args: true }
""")

    # act / assert
    with pytest.raises(ValueError, match="task 'code.fix': passthrough_args cannot combine with depends_on"):
        manifest.load(text)


def test_load_reads_keep_awake_defaulting_to_false():
    # arrange: an aggregate whose plan runs for many minutes declares that the host must not idle-sleep
    # while it runs (netctl#1238); everything else defaults to False
    text = ("""
words: 2
commands:
  jar: { impl: "m:f", help: "x" }

ci:
  build:
    tasks:
      jar: { command: "jar" }
      images: { help: "y", depends_on: ["jar"], keep_awake: true }
""")

    # act
    mf = manifest.load(text)

    # assert
    assert mf.spec_for("build", "images").keep_awake is True
    assert isinstance(mf.spec_for("build", "jar"), work.Task)   # a leaf has no `keep_awake` (si#400 4d)


def test_load_rejects_keep_awake_on_a_leaf():
    # arrange: `run_command` is the flag's only consumer and it only ever runs an AGGREGATE's plan - the
    # CLI binds a leaf straight to its impl - so on a leaf the flag would do nothing at all (netctl#1238)
    text = """
words: 2
commands:
  jar: { impl: "m:f", help: "x" }

ci:
  build:
    tasks:
      jar: { command: "jar", keep_awake: true }
"""

    # act / assert: a flag that does nothing where it is written fails loudly instead
    with pytest.raises(ValueError, match="task 'build.jar': keep_awake applies to an aggregate's plan"):
        manifest.load(text)


def test_load_rejects_stop_on_failure_on_a_leaf():
    # arrange: the flag scopes to the SUBTREE of the command that declares it (netctl#1317), and a leaf's
    # subtree is the leaf - by the time it has failed there is nothing below it left to skip. Someone
    # writing it on a preflight guard expecting the bring-up to stop would get a clean load and no effect.
    text = """
words: 2
commands:
  jar: { impl: "m:f", help: "x" }

ci:
  build:
    tasks:
      jar: { command: "jar", stop_on_failure: true }
"""

    # act / assert: a flag that does nothing where it is written fails loudly instead, exactly as
    # keep_awake and hidden already do
    with pytest.raises(ValueError,
                       match="task 'build.jar': stop_on_failure applies to an aggregate"):
        manifest.load(text)


def test_load_allows_stop_on_failure_on_an_aggregate():
    # arrange: the negative half - the rejection must not swallow the case the flag exists for
    text = ("""
words: 2
commands:
  jar: { impl: "m:f", help: "x" }

ci:
  build:
    tasks:
      jar: { command: "jar" }
      images: { help: "y", depends_on: ["jar"], stop_on_failure: true }
""")

    # act
    mf = manifest.load(text)

    # assert
    assert mf.spec_for("build", "images").stop_on_failure is True


def test_load_rejects_parallel_on_a_leaf():
    # arrange: `parallel` says a command's DEPENDENCIES need not wait for each other (si#147), and a leaf
    # has none - so the flag would be inert where it is written, the trap stop_on_failure and keep_awake
    # are already rejected for
    text = """
words: 2
commands:
  jar: { impl: "m:f", help: "x" }

ci:
  build:
    tasks:
      jar: { command: "jar", parallel: true }
"""

    # act / assert
    with pytest.raises(ValueError, match="task 'build.jar': parallel applies to an aggregate"):
        manifest.load(text)


def test_load_reads_parallel_on_an_aggregate_and_defaults_it_to_false():
    # arrange: the negative half. The DEFAULT is the load-bearing one here - 466 of the 541 unordered leaf
    # pairs across the reachable manifests would break if run together (si#147), so a manifest that says
    # nothing has to keep meaning exactly what it meant.
    text = ("""
words: 2
commands:
  a: { impl: "m:a", help: "x" }
  b: { impl: "m:b", help: "x" }

ci:
  build:
    tasks:
      a: { command: "a" }
      b: { command: "b" }
      images: { help: "y", depends_on: ["a", "b"], parallel: true }
      chain:  { help: "z", depends_on: ["a", "b"] }
""")

    # act
    mf = manifest.load(text)

    # assert
    assert mf.spec_for("build", "images").parallel is True
    assert mf.spec_for("build", "chain").parallel is False


# --- rule 6: in-plan agreement on stop_on_failure (netctl#1319) -------------------------------------
# The shape the ticket names: `first` (unflagged) and `guarded` (flagged) both declare `shared`, and one
# plan - `run.root` - reaches both. The spanning tree plans `shared` under whichever of the two the DFS
# reaches first, so the other's stop_on_failure never fires for its OWN dependency. The two fixtures
# differ only in the order that decides that race, because the verdict must not depend on it.
_IN_PLAN_GUARD_SECOND = """
words: 2
commands:
  shared: { impl: "demo:shared", help: "The contested dependency." }
  other: { impl: "demo:other", help: "What the guard protects." }
  later: { impl: "demo:later", help: "A step after the guard." }

ci:
  gate:
    tasks:
      shared: { command: "shared" }
      other: { command: "other" }
      later: { command: "later" }
      first: { help: "Reaches shared first.", depends_on: ["shared"] }
      guarded:
        help: "Wants to stop."
        depends_on: ["shared", "other"]
        stop_on_failure: true
  run:
    tasks:
      root:
        help: "The plan that reaches both."
        depends_on: ["first", "guarded", "later"]
"""

_IN_PLAN_GUARD_FIRST = """
words: 2
commands:
  shared: { impl: "demo:shared", help: "The contested dependency." }
  other: { impl: "demo:other", help: "What the guard protects." }
  later: { impl: "demo:later", help: "A step after the guard." }

ci:
  gate:
    tasks:
      shared: { command: "shared" }
      other: { command: "other" }
      later: { command: "later" }
      guarded:
        help: "Wants to stop."
        depends_on: ["shared", "other"]
        stop_on_failure: true
      first: { help: "Reaches shared second.", depends_on: ["shared"] }
  run:
    tasks:
      root:
        help: "The plan that reaches both."
        depends_on: ["guarded", "first", "later"]
"""


@pytest.mark.parametrize("text", [_IN_PLAN_GUARD_SECOND, _IN_PLAN_GUARD_FIRST],
                         ids=["guard-declared-second", "guard-declared-first"])
def test_load_rejects_in_plan_aggregates_disagreeing_on_stop_on_failure(text):
    # arrange: both orders of the same diamond - the flagged aggregate as the FIRST and as the SECOND
    # parent of `shared`, which is what decides who wins the spanning tree's dedup

    # act / assert: the dedup order must not decide whether the manifest loads, so both are rejected
    with pytest.raises(ValueError,
                       match="both declare dependency 'shared' but disagree on stop_on_failure"):
        manifest.load(text)


def test_load_accepts_disagreeing_aggregates_that_live_in_different_plans():
    # arrange: netctl's real shape as a regression fixture - `deploy bringup` (a strict chain, flagged) and
    # `test all` (a collection, unflagged) share `up` and `seed`, but they are separate ENTRY POINTS that
    # never appear in one plan. A manifest-wide rule would reject five such commands in netctl today; that
    # their failure policy over the same command differs is exactly right and must keep loading.
    text = """
words: 2
commands:
  up: { impl: "demo:up", help: "Bring the lab up." }
  seed: { impl: "demo:seed", help: "Seed the lab." }
  unit: { impl: "demo:unit", help: "Unit tests." }

ci:
  test:
    tasks:
      unit: { command: "unit", level: unit, type: functional }
      all:
        help: "The complete e2e."
        depends_on: ["up", "seed", "unit"]
        stop_on_failure: false
cd:
  deploy:
    tasks:
      up: { command: "up" }
      seed: { command: "seed" }
      bringup:
        help: "Cold-host bring-up."
        depends_on: ["up", "seed"]
        stop_on_failure: true
"""

    # act
    mf = manifest.load(text)

    # assert: both keep their own policy over the two shared commands
    assert mf.spec_for("deploy", "bringup").stop_on_failure is True
    assert mf.spec_for("test", "all").stop_on_failure is False
    assert [leaf.name for leaf in mf.plan_tree_for("bringup").leaves()] == ["up", "seed"]
    assert [leaf.name for leaf in mf.plan_tree_for("all", group="test").leaves()] == ["up", "seed", "unit"]


def test_load_accepts_in_plan_aggregates_agreeing_on_stop_on_failure():
    # arrange: netctl's two genuine in-plan diamonds have this shape - `aot` and `web-image` both declare
    # `jar` from inside one plan, and both stop on failure. Whoever catches the failure catches it with the
    # same policy, so the relocation is harmless and the rule must not touch it.
    text = """
words: 2
commands:
  jar: { impl: "demo:jar", help: "The shared artefact." }

ci:
  build:
    tasks:
      jar: { command: "jar" }
      aot: { help: "AOT image.", depends_on: ["jar"], stop_on_failure: true }
      web-image: { help: "Web image.", depends_on: ["jar"], stop_on_failure: true }
      images:
        help: "Every image."
        depends_on: ["aot", "web-image"]
        stop_on_failure: true
"""

    # act
    mf = manifest.load(text)

    # assert: the diamond still collapses to one occurrence of the shared leaf
    assert mf.plan_for("images") == ("jar",)
    assert mf.spec_for("build", "aot").stop_on_failure is True


# Two entry points reach both declarers, so the message has to CHOOSE which plan it names. `zulu` is
# declared first, so insertion order cannot pass for the alphabetical tie-break.
_TWO_PLANS_COLLIDE = """
words: 2
commands:
  shared: { impl: "demo:shared", help: "The contested dependency." }

ci:
  gate:
    tasks:
      shared: { command: "shared" }
      first: { help: "Reaches shared first.", depends_on: ["shared"] }
      guarded: { help: "Wants to stop.", depends_on: ["shared"], stop_on_failure: true }
  run:
    tasks:
      zulu: { help: "One plan over both.", depends_on: ["first", "guarded"] }
      alpha: { help: "Another plan over both.", depends_on: ["first", "guarded"] }
"""


def test_the_named_plan_is_the_alphabetically_first_candidate_whatever_the_hash_seed():
    # arrange: the candidate plans arrive as a SET, whose iteration order Python randomises per process, so
    # a single in-process assertion would pass half the time even if the tie-break were dropped. Run the
    # load under several PYTHONHASHSEEDs instead and require ONE message out of all of them.
    source = str(pathlib.Path(manifest.__file__).parents[2])
    probe = (f"import sys; sys.path.insert(0, {source!r})\n"
             "from simplon.manifest import load as manifest\n"
             "try:\n"
             f"    manifest.load({_TWO_PLANS_COLLIDE!r})\n"
             "except ValueError as exc:\n"
             "    print(exc)\n")

    # act
    messages = {subprocess.run([sys.executable, "-c", probe], capture_output=True, text=True,
                               env={**os.environ, "PYTHONHASHSEED": str(seed)}).stdout.strip()
                for seed in range(4)}

    # assert: one message across every seed, naming the alphabetically first of the two candidate plans
    assert len(messages) == 1
    assert "plan 'run.alpha' reaches both" in messages.pop()


def test_the_in_plan_disagreement_message_names_both_aggregates_the_dependency_and_the_plan():
    # arrange: without all three the reader cannot act - the SAME pair of aggregates is legal in a
    # different plan, so the plan is what makes the message a diagnosis instead of a complaint
    with pytest.raises(ValueError) as caught:
        manifest.load(_IN_PLAN_GUARD_SECOND)

    # act
    message = str(caught.value)

    # assert
    assert "gate.first" in message
    assert "gate.guarded" in message
    assert "'shared'" in message
    assert "run.root" in message


def test_load_reads_hidden_defaulting_to_false():
    # arrange: a plan step named by a depends_on entry (loader rule 4) must be a real command, but need
    # not clutter --help (netctl#1277); everything else defaults to False
    text = ("""
words: 2
commands:
  jar: { impl: "m:f", help: "x" }
  step: { impl: "m:g", help: "y" }

ci:
  build:
    tasks:
      jar: { command: "jar" }
      step: { command: "step", hidden: true }
""")

    # act
    mf = manifest.load(text)

    # assert
    assert mf.spec_for("build", "step").hidden is True
    assert mf.spec_for("build", "jar").hidden is False


def test_load_rejects_a_nested_group_default_namesake_because_the_cli_cannot_assemble_it():
    """si#60, decided as DIAGNOSIS: say that it does not work, and where. The capability stays unbuilt.

    The seam is a name mismatch across two readings of the same group. `is_group_default_command` matches
    on a group's LEAF - `git` in `support.git` - and `cli.assemble` then asks `mf.spec_for(group, group)`
    with the DOTTED path, which membership is never keyed by. Measured before this refusal existed, on a
    manifest declaring `support.git` with a `git` member and one sibling: `KeyError: 'support.git'` out of
    `assemble`, a stacktrace where a sentence belongs.

    No reachable manifest declares such a group - this kernel's own and the five then in `surface.CONSUMERS`,
    zero of six - so a floor stated once is worth more than a feature nobody asked for.
    """
    # arrange: `support.git` is nested, has a `git` member and a sibling - the group-default shape
    text = ("""
words: 2
commands:
  git: { impl: "m:f", help: "x" }
  commit: { impl: "m:g", help: "y" }

support:
  groups:
    git:
      tasks:
        git: { command: "git" }
        commit: { command: "commit" }
""")

    # act / assert: it names the group, the member, and both halves of the mismatch
    with pytest.raises(ValueError) as exc:
        manifest.load(text)
    message = str(exc.value)
    assert "a NESTED group cannot have a group-default namesake member" in message
    assert "support.git" in message and "'git'" in message
    assert "si#60" in message


def test_load_allows_a_nested_group_whose_members_do_not_repeat_its_leaf():
    """The other side of si#60, so the refusal above is a rule about ONE shape rather than about nesting.

    Without this, a refusal that had swallowed every nested group would pass its own test: nothing in the
    assertion above distinguishes "the namesake case is refused" from "nesting is refused".
    """
    # arrange: same nested group, no member repeating the leaf
    text = ("""
words: 2
commands:
  commit: { impl: "m:f", help: "x" }
  push: { impl: "m:g", help: "y" }

support:
  groups:
    git:
      tasks:
        commit: { command: "commit" }
        push: { command: "push" }
""")

    # act
    mf = manifest.load(text)

    # assert: the nested group is there with both members, and neither is a default action
    assert mf.groups["support.git"] == ("commit", "push")
    assert mf.taxonomy().is_group_default_command("support.git") is False


def test_load_rejects_hidden_on_a_group_default_namesake():
    # arrange: `build` is the group-default namesake of the multi-member `build` group (#592 D4) - it is
    # bound as the sub-app's default callback, never a listed subcommand or a separate flat command, so
    # `hidden` there would do nothing (the same reasoning that rejects keep_awake on a leaf)
    text = ("""
words: 2
commands:
  build: { impl: "m:f", help: "x" }
  diff: { impl: "m:g", help: "y" }

ci:
  build:
    tasks:
      build: { command: "build", hidden: true }
      diff: { command: "diff" }
""")

    # act / assert: a flag that does nothing where it is written fails loudly instead
    with pytest.raises(ValueError, match="task 'build.build': hidden has no effect on a group-default "
                                          "namesake member"):
        manifest.load(text)


def test_load_allows_hidden_on_a_group_default_sibling():
    # arrange: only the NAMESAKE is rejected; a sibling in the same group-default group is an ordinary
    # grouped command, so hidden is meaningful there
    text = ("""
words: 2
commands:
  build: { impl: "m:f", help: "x" }
  diff: { impl: "m:g", help: "y" }

ci:
  build:
    tasks:
      build: { command: "build" }
      diff: { command: "diff", hidden: true }
""")

    # act
    mf = manifest.load(text)

    # assert
    assert mf.spec_for("build", "diff").hidden is True


def test_load_allows_hidden_on_a_single_member_flat_group():
    # arrange: `package` collapses to ONE visible flat top-level command (is_flat_command_group) - hidden
    # there is meaningful too, it hides that one and only registration
    text = """
words: 2
commands:
  package: { impl: "m:f", help: "x" }

ci:
  package:
    tasks:
      package: { command: "package", hidden: true }
"""

    # act
    mf = manifest.load(text)

    # assert
    assert mf.spec_for("package", "package").hidden is True


def test_load_rejects_an_aggregate_with_a_missing_help():
    # arrange: an impl-less aggregate still owes its help line
    text = ("""
words: 2
commands:
  fmt: { impl: "m:f", help: "x" }

ci:
  code:
    tasks:
      fmt: { command: "fmt" }
      fix: { depends_on: ["fmt"] }
""")

    # act / assert
    with pytest.raises(ValueError, match="task 'code.fix': missing help"):
        manifest.load(text)


# --- plan_tree_for (#1275): the same plan, keeping the structure plan_for drops -----------------------
# `plan_for` returns the flat leaf tuple, so an aggregate contributes its leaves and never itself - which
# is why `build` disappears as a concept inside `bringup`'s step list. The tree keeps the aggregates as
# nodes while resolving to exactly the same leaves, and THAT equality is the property both the runner and
# the TUI depend on: display and execution can never disagree if they come from one traversal.

_SHARED = """
words: 2
commands:
  a: { impl: "demo.impls:a", help: "A leaf." }

ci:
  build:
    tasks:
      a: { command: "a" }
      x: { help: "X.", depends_on: ["a"] }
      y: { help: "Y.", depends_on: ["a"] }
      top: { help: "Top.", depends_on: ["x", "y"] }
"""


def test_plan_tree_for_keeps_the_aggregates_that_the_flat_plan_drops():
    # arrange
    mf = manifest.load(_DEPS)

    # act
    tree = mf.plan_tree_for("bringup")

    # assert: the root is the aggregate itself, and `stage` survives as an intermediate node
    assert tree.name == "bringup"
    assert tree.is_leaf is False
    stage = tree.children[0]
    assert stage.name == "stage"
    assert [child.name for child in stage.children] == ["prep", "up"]
    assert [grandchild.name for grandchild in stage.children[0].children] == ["install", "build"]


def test_plan_tree_for_shows_a_diamond_once_at_its_first_occurrence():
    # arrange: bringup depends on [stage, prep, seed] and stage already pulls prep in
    mf = manifest.load(_DEPS)

    # act
    tree = mf.plan_tree_for("bringup")

    # assert: the SECOND reach of prep contributes nothing, so it is not a direct child of bringup
    assert [child.name for child in tree.children] == ["stage", "seed"]


def test_plan_tree_for_omits_an_aggregate_whose_whole_subtree_was_already_planned():
    # arrange: x and y both depend on the single leaf a, so y contributes nothing once x has been walked
    mf = manifest.load(_SHARED)

    # act
    tree = mf.plan_tree_for("top")

    # assert: y is dropped rather than rendered as an empty node, and the leaf still appears once
    assert [child.name for child in tree.children] == ["x"]
    assert [leaf.name for leaf in tree.leaves()] == ["a"]


def test_plan_tree_for_a_leaf_root_is_a_childless_node_that_is_its_own_leaf():
    # arrange / act
    mf = manifest.load(_DEPS)
    tree = mf.plan_tree_for("install")

    # assert
    assert tree.name == "install"
    assert tree.children == ()
    assert tree.is_leaf is True
    assert [leaf.name for leaf in tree.leaves()] == ["install"]


@pytest.mark.parametrize("root", ["bringup", "stage", "prep", "install"])
def test_the_trees_leaves_in_dfs_order_are_exactly_the_flat_plan(root):
    # arrange: the invariant the whole slice rests on - one plan, two views. plan_for is an INDEPENDENT
    # implementation, so this really compares two traversals rather than one against itself.
    mf = manifest.load(_DEPS)

    # act
    tree = mf.plan_tree_for(root)

    # assert
    assert tuple(leaf.name for leaf in tree.leaves()) == mf.plan_for(root)


@pytest.mark.parametrize("root", ["top", "x", "y"])
def test_the_trees_leaves_in_dfs_order_are_exactly_the_flat_plan_for_an_omitted_aggregate(root):
    # arrange: _SHARED is the one shape _DEPS never exercises - `top` reaches the leaf `a` via both `x`
    # and `y`, so `y` contributes nothing and is OMITTED from the tree entirely. plan_for is an INDEPENDENT
    # implementation, so this still compares two traversals rather than one against itself.
    mf = manifest.load(_SHARED)

    # act
    tree = mf.plan_tree_for(root)

    # assert
    assert tuple(leaf.name for leaf in tree.leaves()) == mf.plan_for(root)


def test_plan_tree_for_carries_the_dotted_group_command_path_on_every_node():
    # arrange
    mf = manifest.load(_DEPS)

    # act
    tree = mf.plan_tree_for("bringup")

    # assert: the path is the CLI identity the TUI renders, not the bare name
    assert tree.path == "deploy.bringup"
    assert tree.children[0].path == "deploy.stage"
    assert tree.children[0].children[0].path == "build.prep"
    assert tree.children[0].children[0].children[0].path == "build.install"


def test_plan_tree_for_disambiguates_an_ambiguous_root_via_the_group_keyword():
    # arrange: `all` is owned by test AND deploy (the #519 shape), so path_by_name cannot decide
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
    mf = manifest.load(text)

    # act / assert: the group keyword resolves the owner's own plan AND its path; the bare name fails loudly
    assert mf.plan_tree_for("all", group="test").path == "test.all"
    assert mf.plan_tree_for("all", group="deploy").path == "deploy.all"
    assert [leaf.name for leaf in mf.plan_tree_for("all", group="test").leaves()] == ["unit"]
    with pytest.raises(ValueError, match="no unambiguous command named 'all'"):
        mf.plan_tree_for("all")

    # assert: the parity property holds for EACH group's own disambiguated root too, not only the
    # unambiguous shape _DEPS exercises
    assert (tuple(leaf.name for leaf in mf.plan_tree_for("all", group="test").leaves())
            == mf.plan_for("all", group="test"))
    assert (tuple(leaf.name for leaf in mf.plan_tree_for("all", group="deploy").leaves())
            == mf.plan_for("all", group="deploy"))


def test_plan_tree_for_rejects_an_unknown_command_name():
    # arrange
    mf = manifest.load(_DEPS)

    # act / assert: the same message plan_for gives, so the two views fail identically
    with pytest.raises(ValueError, match="no unambiguous command named 'nope'"):
        mf.plan_tree_for("nope")


# --- the taxonomy TREE (netctl#1431): an optional nested `taxonomy:` block, merged with `groups:` ----

def test_a_manifest_without_a_taxonomy_key_yields_the_flat_groups_as_a_depth_one_tree():
    # arrange: netctl's shape throughout netctl#1431 - no taxonomy block at all
    text = """
words: 2
commands:
  build: { impl: "m:f", help: "Build it." }
  up: { impl: "m:g", help: "Bring it up." }

ci:
  build:
    tasks:
      build: { command: "build" }
cd:
  deploy:
    tasks:
      up: { command: "up" }
"""

    # act
    m = manifest.load(text)

    # assert: identical to what the flat constructor produced before the rewrite
    assert sorted(m.tree) == ["build", "deploy"]
    assert m.tree["deploy"].env_first is True
    assert m.tree["build"].groups == {}
    assert m.taxonomy().resolve_group("up") == "deploy"


def test_a_group_can_hold_both_its_own_members_and_a_nested_child():
    # arrange: the shape netctl#1444 plan 5 needs. `support` holds eight commands of its own AND parents
    # `support.git`, so it must appear in the taxonomy block while keeping its bare `groups:` key. That
    # used to raise "declared in BOTH the catalogue and the product manifest" - reported against a
    # catalogue that was not involved, with both halves coming from the same file.
    text = """
words: 2
commands:
  doctor: { impl: "simplon.test_impls:nullary", help: "Check the host." }
  commit: { impl: "simplon.test_impls:no_context", help: "Commit." }

support:
  tasks:
    doctor: { command: "doctor" }
  groups:
    git:
      tasks:
        commit: { command: "commit" }
"""

    # act
    m = manifest.load(text)

    # assert: the parent keeps its OWN members and gains the child - the skip must not lose either
    assert m.tree["support"].tasks == ("doctor",)
    assert sorted(m.tree["support"].groups) == ["git"]
    assert m.tree["support"].groups["git"].tasks == ("commit",)
    assert m.taxonomy().resolve_path("support.git") is not None


def test_a_nested_taxonomy_block_places_a_group_beneath_another():
    # arrange: what a catalogue will declare, exercised here through the product manifest
    text = """
words: 2
commands:
  commit: { impl: "m:f", help: "Commit." }

support:
  groups:
    git:
      tasks:
        commit: { command: "commit" }
"""

    # act
    m = manifest.load(text)

    # assert
    assert m.taxonomy().resolve_path("support.git") is not None
    assert m.taxonomy().resolve_group("git-commit") == "support.git"  # si#1060: the shortcut carries its subgroup


def test_a_group_named_in_the_taxonomy_block_keeps_its_own_members_from_groups():
    # arrange: this used to be rejected as "declared in BOTH the catalogue and the product manifest". It is
    # not a contradiction: both halves come from ONE file, and it is the only way a group can have members
    # AND children (netctl#1444, plan 5). The catalogue-vs-product clash the message describes is still
    # guarded, on merge_trees itself, where a catalogue tree really is one of the inputs
    # (test_clitaxonomy.py) - the loader merges no catalogue tree, so it could never produce that case.
    text = """
words: 2
commands:
  build: { impl: "simplon.test_impls:nullary", help: "Build it." }

ci:
  build:
    tasks:
      build: { command: "build" }
"""

    # act
    m = manifest.load(text)

    # assert
    assert m.tree["build"].tasks == ("build",)
    assert m.tree["build"].groups == {}


def test_a_nested_group_is_declared_by_the_very_tree_that_places_its_commands():
    """The tree form closed the hole the loader's dotted-path check was written for.

    The flat form let `groups:` carry a DOTTED key (`support.git`) whose taxonomy node nobody declared:
    the commands stayed registered and runnable while the tree never knew them, so they were never
    env-gated and never counted towards ambiguity. A nested group now exists only by being written
    inside its parent, which is the same statement that puts it in the taxonomy - one declaration, so
    there is no second one to forget. The loader's check survives as a guard; this pins the shape that
    makes it unreachable from a manifest.
    """
    # arrange
    text = """
words: 2
commands:
  commit: { impl: "m:f", help: "Commit." }

support:
  groups:
    git:
      tasks:
        commit: { command: "commit" }
"""

    # act
    m = manifest.load(text)

    # assert: the members are registered under the dotted path AND the taxonomy resolves that path
    assert m.groups["support.git"] == ("commit",)
    assert m.taxonomy().resolve_path("support.git") is not None


def test_a_group_declared_env_first_on_its_node_gates_every_member_of_its_subtree():
    # arrange: the SUPPORTED way to make a subtree env-first - `env_first:` on the node that roots it,
    # declared once and never restated on a child
    text = """
words: 2
commands:
  reset: { impl: "m:f", help: "Reset it." }

cd:
  deploy:
    env_first: true
    groups:
      rescue:
        tasks:
          reset: { command: "reset" }
"""

    # act
    m = manifest.load(text)

    # assert: inherited from the subtree root, never restated on the child
    assert m.taxonomy().group_requires_env("deploy.rescue") is True
    assert m.taxonomy().env_verdict("deploy", env_explicit=False) == "gate-backend"


# --- `with:` (netctl#1434): bind defaults, and reject a key the impl has no parameter for ------------

def test_a_command_can_bind_defaults_with_the_with_key():
    # arrange
    text = """
words: 2
commands:
  build: { impl: "simplon.test_impls:seed", help: "Build it." }

ci:
  build:
    tasks:
      build: { command: "build", with: { sites: "zh" } }
"""

    # act
    m = manifest.load(text)

    # assert: the YAML key is `with`, the field is `with_` (keyword clash)
    assert m.spec_for("build", "build").with_ == {"sites": "zh"}


def test_a_command_without_a_with_key_binds_nothing():
    # arrange
    text = """
words: 2
commands:
  build: { impl: "simplon.test_impls:seed", help: "Build it." }

ci:
  build:
    tasks:
      build: { command: "build" }
"""

    # act / assert: an absent block is an empty mapping, never None - callers must not branch
    assert manifest.load(text).spec_for("build", "build").with_ == {}


def test_a_with_key_that_is_not_a_parameter_of_the_impl_is_rejected():
    # arrange: a typo must fail at LOAD, not become a silently ignored override
    text = """
words: 2
commands:
  build: { impl: "simplon.test_impls:seed", help: "Build it." }

ci:
  build:
    tasks:
      build: { command: "build", with: { site: "zh" } }
"""

    # act / assert: the message names the bad key AND the parameters that exist
    with pytest.raises(ValueError, match="site"):
        manifest.load(text, validate_with=True)


def test_a_with_key_on_an_unimportable_impl_is_rejected():
    # arrange
    text = """
words: 2
commands:
  build: { impl: "simplon.nope:missing", help: "Build it." }

ci:
  build:
    tasks:
      build: { command: "build", with: { sites: "zh" } }
"""

    # act / assert
    with pytest.raises(ValueError):
        manifest.load(text, validate_with=True)


# --- `params:` - presentation, never signature (netctl#1437) ------------------------------------------

_PRUNER = """
words: 2
commands:
  prune-branches:
    impl: "simplon.test_impls:pruner"
    help: "Delete merged branches."
    params:
%s

ci:
  git:
    tasks:
      prune-branches: { command: "prune-branches" }
"""


def test_a_params_block_carries_help_and_a_short_flag():
    # arrange
    text = _PRUNER % '      dry_run: { help: "preview only", short: "-n" }'

    # act
    spec = manifest.load(text).spec_for("git", "prune-branches")

    # assert
    assert spec.params["dry_run"].help == "preview only"
    assert spec.params["dry_run"].short == "-n"


def test_a_params_block_carries_a_metavar():
    # arrange: presentation like the other two - the placeholder Click prints in the usage line, which
    # exists nowhere in the signature. It moved here out of a `typer.Argument(..., metavar=...)` body
    # declaration in netctl#1444.
    text = _PRUNER % '      dry_run: { metavar: "[yes|no]" }'

    # act
    spec = manifest.load(text).spec_for("git", "prune-branches")

    # assert
    assert spec.params["dry_run"].metavar == "[yes|no]"


def test_short_first_without_a_short_flag_is_rejected():
    # arrange: ordering nothing is not a harmless no-op - it reads to its author as if the decls had been
    # reordered, while the rendered help silently disagrees with the manifest
    text = _PRUNER % '      dry_run: { help: "preview only", short_first: true }'

    # act / assert
    with pytest.raises(ValueError, match="short"):
        manifest.load(text)


def test_a_params_block_carries_the_decl_order():
    # arrange: Click renders the decls in DECLARATION order and netctl's surface uses both
    text = _PRUNER % '      dry_run: { short: "-n", short_first: true }'

    # act
    spec = manifest.load(text).spec_for("git", "prune-branches")

    # assert
    assert spec.params["dry_run"].short_first is True


def test_a_command_without_a_params_block_has_an_empty_one():
    # arrange: the generator asks every command, so absence must be an empty map rather than None
    text = """
words: 2
commands:
  push: { impl: "simplon.test_impls:nullary", help: "Push." }

ci:
  git:
    tasks:
      push: { command: "push" }
"""

    # act / assert
    assert manifest.load(text).spec_for("git", "push").params == {}


def test_a_params_key_naming_no_parameter_of_the_body_is_rejected():
    # arrange: the same failure mode an unknown `with:` key has - a typo that would otherwise render a
    # wrapper silently missing the help its author wrote, with nothing anywhere saying so.
    text = _PRUNER % '      dryrun: { help: "preview only" }'

    # act / assert
    with pytest.raises(ValueError, match="dryrun"):
        manifest.load(text, validate_with=True)


def test_the_same_walk_of_the_signature_validates_with_and_params():
    # arrange: both maps wrong at once - one message must name both, or the second typo survives the
    # fix of the first and comes back as a new failure.
    text = """
words: 2
commands:
  prune-branches:
    impl: "simplon.test_impls:pruner"
    help: "Delete merged branches."
    params: { remot: { help: "typo" } }

ci:
  git:
    tasks:
      prune-branches: { command: "prune-branches", with: { drirun: true } }
"""

    # act / assert
    with pytest.raises(ValueError) as exc:
        manifest.load(text, validate_with=True)
    assert "drirun" in str(exc.value) and "remot" in str(exc.value)


@pytest.mark.parametrize("bad", ["n", "--dry-run", "-nn", "", "-1"])
def test_a_short_flag_that_is_not_a_single_dashed_letter_is_rejected(bad):
    # arrange: Click accepts more than this and renders some of it unrecognisably; `--dry-run` in the
    # SHORT slot would silently duplicate the long decl the generator derives from the parameter name.
    text = _PRUNER % f'      dry_run: {{ short: "{bad}" }}'

    # act / assert
    with pytest.raises(ValueError, match="short"):
        manifest.load(text)


@pytest.mark.parametrize("key", ["default", "type", "required"])
def test_a_params_block_rejects_any_key_that_would_restate_the_signature(key):
    # arrange: a `type:`, `default:` or `required:` here would restate the signature, which the design
    # keeps introspected on purpose. Ignoring the key - what every other spec model does - would read to
    # its author as if it had been honoured.
    text = _PRUNER % f'      dry_run: {{ {key}: true }}'

    # act / assert
    with pytest.raises(ValueError, match=key):
        manifest.load(text)


def test_generate_names_every_unknown_group_rather_than_only_the_first(): 
    # arrange: every neighbouring check in the loader joins and reports all offenders; this one used to
    # name `sorted(unknown)[0]`, so fixing one typo revealed the next as a fresh failure
    text = """
words: 2
commands:
  unit: { impl: "simplon.test_impls:nullary", help: "One gate." }

ci:
  test:
    tasks:
      unit: { command: "unit", level: unit, type: functional }
generate: [tset, biuld]
"""

    # act / assert
    with pytest.raises(ValueError) as exc:
        manifest.load(text)
    assert "tset" in str(exc.value) and "biuld" in str(exc.value)


def test_a_new_form_manifest_and_its_old_form_twin_load_identically():
    # arrange: the SAME surface written both ways. This is the oracle for the whole migration - if the
    # two Manifests differ, some product's CLI is about to change without anyone deciding to.
    #
    # The twin restates every `help:` the catalogue declares, and it has to since si#75: a group's
    # description is part of the surface now (it is the blurb its `--help` renders), so a twin that left
    # it out would be a DIFFERENT CLI and this oracle would be comparing two surfaces rather than two
    # spellings of one. Restating it is exactly what the old form permits - with no catalogue to own the
    # group, `treeform.merge` lets the manifest state its own shape - so the two halves below also show
    # that a product-declared description and a platform-declared one build the same node.
    catalogue = catalogue_mod.loads(textwrap.dedent("""
        words: 2
        commands:
          vcs:push: { impl: simplon.tasks.vcs:push, help: "push it." }
        groups:
          ci:
            transparent: true
            groups:
              build: { help: "Produce the artefacts." }
          support:
            help: "Host tooling."
            groups:
              git:
                help: "VCS helpers."
                tasks:
                  push: { command: "vcs:push" }
    """))
    new_form = textwrap.dedent("""
        product: demo
        words: 2
        commands:
          lab-image: { impl: "demo.tooling:lab_image", help: "Build an image." }
        ci:
          build:
            tasks:
              frr-image: { command: lab-image, with: { key: frr }, help: "Build the FRR image." }
    """)
    old_form = textwrap.dedent("""
        product: demo
        words: 2
        commands:
          frr-image: { impl: "demo.tooling:lab_image", help: "Build the FRR image." }
          push: { impl: "simplon.tasks.vcs:push", help: "push it." }

        ci:
          build:
            help: "Produce the artefacts."
            tasks:
              frr-image: { command: "frr-image", with: { key: "frr" } }
        support:
          help: "Host tooling."
          groups:
            git:
              help: "VCS helpers."
              tasks:
                push: { command: "push" }
    """)

    # act
    new = manifest.load(new_form, catalogue=catalogue)
    old = manifest.load(old_form)

    # assert
    assert new.groups == old.groups
    # `task` is the name the command was written against (`lab-image` here, `frr-image` in the twin) - a
    # spelling, not the surface (si#344 C.2 keeps it for the model and the port rules)
    def spelled_out(c):
        return dataclasses.replace(c, command="") if isinstance(c, work.Task) else c
    assert ({g: {n: spelled_out(s) for n, s in m.items()} for g, m in new.tasks.items()}
            == {g: {n: spelled_out(s) for n, s in m.items()} for g, m in old.tasks.items()})
    assert new.tree == old.tree


def test_a_new_form_manifest_cannot_invent_a_group():
    # arrange
    catalogue = catalogue_mod.loads('words: 2\ncommands: {}\ngroups:\n  ci:\n    transparent: true\n'
                                    '    groups:\n      build: { help: "Produce." }\n')
    text = 'product: demo\nwords: 2\ncommands: {}\nci:\n  wildwest:\n    tasks: {}\n'

    # act / assert
    with pytest.raises(ValueError) as caught:
        manifest.load(text, catalogue=catalogue)
    # assert: named where it is written, its siblings named as what stands beside it there (si#344)
    message = str(caught.value)
    assert message.startswith("`ci: wildwest:` names a group the platform's tree does not declare.")
    assert "Available under `ci:`: build." in message


def test_a_coordinate_keyed_entry_under_a_new_form_tasks_block_is_rejected():
    # arrange: the shape a migration leaves behind - the tree was written but a coordinate placement was
    # never moved out of `commands:`. Filtering it out used to make it vanish: not resolved, not rejected,
    # and invisible to the orphan check because that check only ever saw the filtered map.
    catalogue = catalogue_mod.loads('words: 2\ncommands: {}\ngroups:\n  ci:\n    transparent: true\n'
                                    '    groups:\n      build: { help: "Produce." }\n')
    text = textwrap.dedent("""
        product: demo
        words: 2
        commands:
          vcs:push: { impl: "demo.tooling:push", help: "push it." }
          noop: { impl: "demo.tooling:noop", help: "does nothing." }
        ci:
          build:
            tasks:
              noop: { command: noop }
    """)

    # act / assert
    with pytest.raises(ValueError, match="keyed by a platform coordinate"):
        manifest.load(text, catalogue=catalogue)


def test_a_new_form_tasks_block_that_is_not_a_mapping_is_rejected():
    # arrange: `commands:` given as a list - a raw AttributeError from `.items()` would name no path. `build`
    # carries a real command so the (unrelated) empty-group check does not pre-empt the one under test.
    catalogue = catalogue_mod.loads('words: 2\ncommands: {}\ngroups:\n  ci:\n    transparent: true\n'
                                    '    groups:\n      build: { help: "Produce." }\n')
    text = 'product: demo\nwords: 2\ncommands: [lab-image]\nci:\n  build:\n    tasks:\n      noop: { command: lab-image }\n'

    # act / assert
    with pytest.raises(ValueError, match="`commands:` is not a mapping"):
        manifest.load(text, catalogue=catalogue)


def test_load_rejects_passes_on_a_leaf():
    # arrange: `passes:` hands an aggregate's own option to the leaves it plans (si#433). A leaf plans
    # nothing, so the key would be inert where it is written - the trap parallel is rejected for
    text = """
words: 2
commands:
  jar: { impl: "m:f", help: "x" }

ci:
  build:
    tasks:
      jar: { command: "jar", passes: [tag] }
"""

    # act / assert
    with pytest.raises(ValueError, match="task 'build.jar': passes applies to an aggregate"):
        manifest.load(text)


def test_load_keeps_what_an_aggregate_passes():
    # arrange
    text = """
words: 2
commands:
  jar: { impl: "m:f", help: "x" }

ci:
  build:
    tasks:
      jar: { command: "jar" }
      all: { help: "y", depends_on: ["jar"], passes: [tag] }
"""

    # act
    mf = manifest.load(text)

    # assert
    assert mf.spec_for("build", "all").passes == ("tag",)
    assert isinstance(mf.spec_for("build", "jar"), work.Task)   # a leaf passes nothing (si#400 4d)


@pytest.mark.parametrize("value, said", [("true", "a bool"), ("7", "an int")])
def test_a_with_value_whose_type_contradicts_the_body_is_rejected(value, said):
    # arrange: si#578 - `pinned_rc(rc: int = 0, tag: str = "", ...)`; an unquoted YAML scalar for `tag`
    text = f"""
words: 2
commands:
  toolchain: {{ impl: "simplon.test_impls:pinned_rc", help: "Run." }}

ci:
  build:
    tasks:
      unit: {{ command: "toolchain", level: unit, type: functional, with: {{ tag: {value} }} }}
"""

    # act / assert
    with pytest.raises(ValueError, match=rf"`build unit` pins tag: .*{said}.*takes a str.*quote it"):
        manifest.load(text, validate_with=True)


@pytest.mark.parametrize("pins", ['tag: "true"', "rc: 3", 'tag: "x", rc: 0, marker: ""'])
def test_a_with_value_of_the_type_the_body_takes_loads(pins):
    # arrange: the refusal must not catch the forms that work
    text = f"""
words: 2
commands:
  toolchain: {{ impl: "simplon.test_impls:pinned_rc", help: "Run." }}

ci:
  build:
    tasks:
      unit: {{ command: "toolchain", level: unit, type: functional, with: {{ {pins} }} }}
"""

    # act / assert
    manifest.load(text, validate_with=True)
