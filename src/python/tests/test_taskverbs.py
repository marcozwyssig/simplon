"""Unit tests for simplon.tasks.taskverbs (netctl#1444): the two verbs that make the task machinery
addressable - `generate` (write the product's committed CLI module) and `catalogue` (print the coordinate
space).

The generator itself is covered by test_taskgen.py. What is asserted here is the seam: that the verbs read
the product's root, manifest and manifest FILENAME from `simplon.manifest.context` rather than knowing a product,
that `--check` reports drift as a non-zero exit so one command serves both a gate and a hook, and that the
listing survives a product importing nothing.

AAA throughout, including the negative cases.
"""
import textwrap

import pytest

from simplon.manifest import context
from simplon.tasks import taskverbs

# `stamp` rather than any of the catalogue's own git verbs: the catalogue PLACES commit/push/... under
# `support.git`, so reusing one of those names here would be a second body under a placed name - which
# `treeform.merge` refuses by design, and which has nothing to do with what these tests are about.
_MANIFEST = """
words: 2
commands:
  stamp: { impl: "simplon.test_impls:nullary", help: "Stamp the tree." }

support:
  groups:
    git:
      tasks:
        stamp: { command: "stamp" }
generate: [support.git]
"""


@pytest.fixture
def product(tmp_path, monkeypatch):
    """A throwaway product: a repo root, a manifest with a name of its own, and a registered context."""
    manifest_path = tmp_path / "sample.yaml"
    manifest_path.write_text(_MANIFEST, encoding="utf-8")
    ctx = context.ProductContext(name="sample", root=tmp_path, manifest_path=manifest_path)
    monkeypatch.setattr(context, "_current", ctx)
    return ctx


# --- generate -----------------------------------------------------------------------------------------

def test_generate_writes_the_module_at_the_target_the_manifest_pinned(product):
    # arrange: `target` is a manifest-pinned parameter (`with:`), resolved against the product's ROOT -
    # the kernel must not know where a product keeps its generated module
    # act
    rc = taskverbs.generate("pkg/_generated_cli.py")

    # assert
    assert rc == 0
    assert (product.root / "pkg" / "_generated_cli.py").exists()


def test_generate_names_the_manifest_file_in_the_module_it_writes(product):
    # arrange: the header says which manifest the module came from, and that filename is the CONTEXT's,
    # not a constant - a second product's module must not claim it was generated from netctl.yaml
    # act
    taskverbs.generate("pkg/_generated_cli.py")

    # assert
    assert "sample.yaml" in (product.root / "pkg" / "_generated_cli.py").read_text(encoding="utf-8")


def test_generate_is_idempotent(product):
    # arrange: a second run must not rewrite an identical file - the drift gate compares TEXT, so a render
    # that varied between runs would make it a permanent false green
    taskverbs.generate("pkg/_generated_cli.py")
    first = (product.root / "pkg" / "_generated_cli.py").read_text(encoding="utf-8")

    # act
    rc = taskverbs.generate("pkg/_generated_cli.py")

    # assert
    assert rc == 0
    assert (product.root / "pkg" / "_generated_cli.py").read_text(encoding="utf-8") == first


def test_check_passes_on_a_module_that_agrees_with_the_manifest(product):
    # arrange
    taskverbs.generate("pkg/_generated_cli.py")

    # act
    rc = taskverbs.generate("pkg/_generated_cli.py", check=True)

    # assert
    assert rc == 0


def test_check_reports_drift_as_a_failing_exit_code_and_writes_nothing(product):
    # arrange: one command serving both a unit gate and a pre-commit hook is why this returns 1 rather
    # than printing and succeeding
    taskverbs.generate("pkg/_generated_cli.py")
    target = product.root / "pkg" / "_generated_cli.py"
    target.write_text("# hand-edited\n", encoding="utf-8")

    # act
    rc = taskverbs.generate("pkg/_generated_cli.py", check=True)

    # assert
    assert rc == 1
    assert target.read_text(encoding="utf-8") == "# hand-edited\n"


def test_a_group_the_catalogue_places_is_generated_with_no_manifest_edit(product):
    # arrange: the manifest names `support.git` only; the catalogue places `support.claude` (si#867), which a
    # hand-kept list left out and a kernel bump therefore dropped (si#1059, netctl#2240)
    # act
    rc = taskverbs.generate("pkg/_generated_cli.py")

    # assert
    assert rc == 0
    module = (product.root / "pkg" / "_generated_cli.py").read_text(encoding="utf-8")
    assert '("support.claude", "md")' in module
    assert '("support.git", "stamp")' in module


@pytest.mark.parametrize("check", [False, True])
def test_a_generate_list_still_present_is_said_to_be_unread(product, capsys, check):
    # arrange: the fixture still carries `generate: [support.git]`, as netctl's manifest does (si#1059: option A,
    # accepted and no longer read; retiring it with a load diagnosis reopens once no reachable manifest has it)
    # act
    taskverbs.generate("pkg/_generated_cli.py", check=check)

    # assert
    assert "`generate:` is no longer read: the groups are derived; delete it" in capsys.readouterr().out


def test_a_manifest_without_a_generate_list_is_not_warned_about_one(product, capsys):
    # arrange
    product.manifest_path.write_text(_MANIFEST.replace("generate: [support.git]\n", ""), encoding="utf-8")

    # act
    taskverbs.generate("pkg/_generated_cli.py")

    # assert
    assert "generate:" not in capsys.readouterr().out


@pytest.mark.parametrize("check", [False, True])
def test_a_held_back_group_is_named_on_generate_and_on_check(product, capsys, check):
    # arrange: a command whose body still carries Typer in its signature (netctl#1444's migration state)
    import typer as _typer
    import simplon.test_impls as impls

    def legacy(dry_run: bool = _typer.Option(False, "--dry-run")):
        """A body that still has Typer in it."""

    impls.legacy = legacy
    try:
        product.manifest_path.write_text(_MANIFEST.replace(
            '  stamp: { impl: "simplon.test_impls:nullary", help: "Stamp the tree." }\n',
            '  stamp: { impl: "simplon.test_impls:nullary", help: "Stamp the tree." }\n'
            '  old: { impl: "simplon.test_impls:legacy", help: "Old." }\n').replace(
            '        stamp: { command: "stamp" }\n',
            '        stamp: { command: "stamp" }\n        old: { command: "old" }\n'), encoding="utf-8")
        if check:
            taskverbs.generate("pkg/_generated_cli.py")
            capsys.readouterr()

        # act
        taskverbs.generate("pkg/_generated_cli.py", check=check)

        # assert: the group left out is said, with the body that holds it back
        out = capsys.readouterr().out
        assert "`support git` is held back from pkg/_generated_cli.py" in out
        assert "OptionInfo" in out
    finally:
        del impls.legacy


def test_check_reports_a_module_that_was_never_generated_rather_than_creating_it(product):
    # arrange: a missing file is drift, not a reason to silently succeed - a gate that generates what it
    # was asked to verify can never fail
    # act
    rc = taskverbs.generate("pkg/_generated_cli.py", check=True)

    # assert
    assert rc == 1
    assert not (product.root / "pkg" / "_generated_cli.py").exists()




# --- catalogue ----------------------------------------------------------------------------------------

def test_catalogue_prints_every_namespace_the_kernel_offers(product, capsys):
    # arrange / act: the real shipped catalogue, not a fixture - a listing that disagrees with the file is
    # worse than no listing
    rc = taskverbs.catalogue()

    # assert
    out = capsys.readouterr().out
    assert rc == 0
    for namespace in ("support", "tasks", "test", "vcs"):
        assert namespace in out
    assert "prune-branches" in out


def test_catalogue_marks_the_namespace_a_task_coordinate_reaches(tmp_path, monkeypatch, capsys, no_placed_report):
    # arrange: a new-form command tree naming a platform coordinate under `command:` (netctl#1469 plan 2)
    manifest_path = tmp_path / "sample.yaml"
    manifest_path.write_text(textwrap.dedent("""
        words: 2
        support:
          tasks:
            push: { command: "vcs:push", help: "Push." }
        generate: [support]
    """), encoding="utf-8")
    monkeypatch.setattr(context, "_current", context.ProductContext(
        name="sample", root=tmp_path, manifest_path=manifest_path))

    # act
    taskverbs.catalogue()

    # assert
    out = capsys.readouterr().out
    assert "vcs (reached)" in out
    assert "test (reached)" not in out


def test_catalogue_marks_a_namespace_the_platform_places_with_no_task_ref_anywhere_in_the_product(
        tmp_path, monkeypatch, capsys, no_placed_report):
    # arrange: this product's manifest names not a single platform coordinate - the one command it
    # declares refers to a task it defines ITSELF (no colon, no namespace). But `build` is written as a
    # command TREE, so loading it merges the platform's OWN `groups:` (netctl#1444) onto it - and that
    # block PLACES `support.git.*` and `taskverbs.catalogue`/`taskverbs.generate` itself, unconditionally, in
    # every product that has migrated even one group. `vcs` and `tasks` are therefore reached even though
    # this manifest's own text never says so; a walk over the RAW manifest (the bug) cannot see that,
    # because the reference lives in the KERNEL's catalogue.yaml, never in this file.
    manifest_path = tmp_path / "sample.yaml"
    manifest_path.write_text(textwrap.dedent("""
        words: 2
        commands:
          lab-image: { impl: "demo.tooling:image", help: "Build an image." }
        ci:
          build:
            tasks:
              frr-image: { command: lab-image, help: "Build the FRR image." }
        generate: [build]
    """), encoding="utf-8")
    monkeypatch.setattr(context, "_current", context.ProductContext(
        name="sample", root=tmp_path, manifest_path=manifest_path))

    # act
    rc = taskverbs.catalogue()

    # assert: the platform-placed namespaces are marked, but the bare task itself introduces none of its
    # own - a fix that marked everything once any group migrated would also pass the two lines above, so
    # the two lines below are what actually pin the behaviour down
    out = capsys.readouterr().out
    assert rc == 0
    assert "vcs (reached)" in out
    assert "tasks (reached)" in out
    # `support` joins them, and for the same reason: the kernel's own groups block now PLACES
    # `support:install`. `docs` is the namespace that stays unreached - the kernel declares `build:documents`
    # as a task and places no command for it - so it is what pins the behaviour down here: a fix that
    # marked everything once any group migrated would light `docs` up too.
    assert "support (reached)" in out
    assert "docs (reached)" not in out
    assert "test (reached)" not in out


def test_catalogue_marks_a_namespace_reached_via_a_raw_impl_naming_a_kernel_module(
        tmp_path, monkeypatch, capsys):
    # arrange: a product task that inlines the kernel's module path as its own `impl:` rather than
    # naming `command: "test:report"`. There is no coordinate anywhere for `report` - `test` is reached only
    # because the ASSEMBLED command resolves to the same impl the catalogue's `test:report` coordinate
    # names, which is the case that keeps this listing honest about what a product actually runs.
    manifest_path = tmp_path / "sample.yaml"
    manifest_path.write_text(textwrap.dedent("""
        words: 2
        commands:
          local-task: { impl: "demo.tooling:noop", help: "Do nothing." }
          report: { impl: "simplon.tasks.testrun:report_cmd", help: "Merge results." }

        ci:
          build:
            tasks:
              noop: { command: "local-task", help: "Do nothing." }
          test:
            tasks:
              report: { command: "report", level: system, type: functional }
        generate: [test]
    """), encoding="utf-8")
    monkeypatch.setattr(context, "_current", context.ProductContext(
        name="sample", root=tmp_path, manifest_path=manifest_path))

    # act
    rc = taskverbs.catalogue()

    # assert
    out = capsys.readouterr().out
    assert rc == 0
    assert "test (reached)" in out
    assert "docs (reached)" not in out


def test_catalogue_marks_a_namespace_a_command_names_a_coordinate_from(tmp_path, monkeypatch, capsys):
    # arrange: the one remaining way in - a command names a coordinate with `command: "vcs:push"`. It is
    # marked because the coordinate is actually PLACED, not merely offered.
    manifest_path = tmp_path / "sample.yaml"
    manifest_path.write_text(textwrap.dedent("""
        words: 2
        commands:
          frr-image: { impl: "simplon.test_impls:nullary", help: "Build the FRR image." }

        ci:
          build:
            tasks:
              frr-image: { command: "frr-image" }
        support:
          tasks:
            push: { command: "vcs:push" }
        generate: [build]
    """), encoding="utf-8")
    monkeypatch.setattr(context, "_current", context.ProductContext(
        name="sample", root=tmp_path, manifest_path=manifest_path))

    # act
    rc = taskverbs.catalogue()

    # assert: `vcs` is reached because a command names one of its coordinates. `docs` is what pins the
    # behaviour down - the kernel declares `build:documents`/`build:site` and places no command for either, so
    # a fix that marked everything the catalogue offers would light it up too.
    out = capsys.readouterr().out
    assert rc == 0
    assert "vcs (reached)" in out
    assert "docs (reached)" not in out


def test_catalogue_leaves_a_namespace_nothing_reaches_unmarked(product, capsys, no_placed_report):
    # arrange: this manifest names not one coordinate - its single command runs a body of its own. What
    # it still reaches is what the CATALOGUE places into every product by merging its own tree (`vcs`,
    # `tasks`, `support`, `release`), and that is the point of the loop being the platform's. So the
    # honest negative is a namespace the catalogue offers and places nothing from: `docs` declares
    # `build:documents`/`build:site` as tasks only, and `test` likewise. A fix that marked every namespace
    # would light both up.
    # act
    rc = taskverbs.catalogue()

    # assert
    out = capsys.readouterr().out
    assert rc == 0
    assert "docs (reached)" not in out
    assert "test (reached)" not in out
    assert "vcs (reached)" in out
