"""Where a product's tree sits, said instead of assumed (si#250).

WHAT IS PINNED HERE IS THE TRAP, not the vocabulary. `workdir:` looks like it names a directory inside
your tree and does not - it is the path the tree is MOUNTED at - and a product that read it the obvious
way got a scaffolded command that ran at the wrong place and said nothing about it. The one place in this
family where that was written down was a comment in the affected product's own manifest.

The other half is that nothing here refuses a tree. Measured over six repositories in this family, six
different layouts; a kernel that prescribed one would refuse five of them and two could not comply at all.
`test_a_product_that_declares_no_layout_runs_exactly_what_it_ran_before` is that promise.

AAA throughout.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from simplon.manifest import layout
from simplon.tasks import toolchain


def test_a_product_that_declares_no_layout_runs_exactly_what_it_ran_before() -> None:
    """THE COMPATIBILITY PROMISE, and it is the reason this section could be added at all: six products
    predate it and none of them has a line to write."""
    # act
    declared = layout.declared({})

    # assert
    assert declared == layout.Layout(build_root="", tests="tests")
    assert declared.templated is False, "no marker, no template"
    assert (dict(declared.projects), dict(declared.project_tests), dict(declared.outputs)) == ({}, {}, {})
    assert declared.workdir("/work") == "/work", "byte-for-byte the working directory of yesterday"
    assert (declared.acceptance, declared.reports) == ("tests/acceptance", "tests/reports")


def test_the_build_root_descends_where_workdir_relocates() -> None:
    """THE TRAP, stated as a difference. `workdir: /work/kernel` would mount the whole tree AT
    /work/kernel rather than descend into it - the product root is still the root, and Gradle still runs
    beside the wrong build file. `build_root:` is the key that descends."""
    # arrange
    declared = layout.declared({"layout": {"build_root": "kernel"}})

    # act / assert
    assert declared.workdir("/work") == "/work/kernel"


def test_the_runner_mounts_the_root_and_runs_in_the_build_root(tmp_path) -> None:
    """The two ideas joined at the one seam that had conflated them: the mount is still the product root,
    so the whole tree is visible - which a build that walks up to find its fixtures needs - and only the
    working directory moves."""
    # arrange
    cfg = toolchain.Toolchain(image="gradle:jdk21", argv=["gradle", "assemble"], workdir="/work")

    # act
    line = toolchain.docker_argv(cfg, root=Path("/home/dev/firn"), product="firn", instance="",
                                 extra=[], build_root="kernel")

    # assert
    assert "-v" in line and f"{Path('/home/dev/firn')}:/work" in line, "the ROOT is what is mounted"
    assert line[line.index("-w") + 1] == "/work/kernel"


def test_without_a_build_root_the_line_is_the_one_it_always_was(tmp_path) -> None:
    """The half that must not move. Every scaffolded command in every product goes through here."""
    # arrange
    cfg = toolchain.Toolchain(image="python:3.12", argv=["pytest"], workdir="/src")

    # act
    line = toolchain.docker_argv(cfg, root=Path("/home/dev/p"), product="p", instance="", extra=[])

    # assert
    assert line[line.index("-w") + 1] == "/src"


@pytest.mark.parametrize("value", ["/kernel", "../sibling", "kernel/../.."])
def test_a_path_that_leaves_the_product_root_is_refused(value) -> None:
    """The product root is the only tree the runner mounts, so a path outside it is not there to run in -
    and the container would fail with a message about the IMAGE rather than about the manifest."""
    # act / assert
    with pytest.raises(ValueError) as refused:
        layout.declared({"layout": {"build_root": value}})

    assert "under the product root" in str(refused.value)


def test_a_key_this_section_does_not_read_is_refused_rather_than_ignored() -> None:
    """`build-root:` for `build_root:` would be read as declaring nothing, the command would run at the
    product root, and the product would be back in exactly the silent wrongness this ticket is about."""
    # act / assert
    with pytest.raises(ValueError) as refused:
        layout.declared({"layout": {"build-root": "kernel"}})

    message = str(refused.value)
    assert "build-root" in message and "build_root" in message, (
        f"the refusal has to name both what was written and what is taken: {message}")


def test_a_key_set_to_nothing_is_refused_rather_than_read_as_the_default() -> None:
    """"Leave it out" and "set it to empty" look the same afterwards and are two different statements.
    Refusing the second is what keeps the first meaning something."""
    # act / assert
    with pytest.raises(ValueError) as refused:
        layout.declared({"layout": {"tests": "  "}})

    assert "which says nothing" in str(refused.value)


def test_the_tests_directory_the_product_names_is_the_one_both_readers_use() -> None:
    """netctl's root is `test/`, three other products' is `tests/`. The spelling the KERNEL writes is
    `tests`, decided 2026-09-16; a product that differs says so here instead of working around it in
    every command that touches a path."""
    # arrange / act
    declared = layout.declared({"layout": {"tests": "test"}})

    # assert
    assert (declared.acceptance, declared.reports) == ("test/acceptance", "test/reports")


def test_a_section_that_is_not_a_mapping_is_refused_by_name() -> None:
    # act / assert
    with pytest.raises(ValueError) as refused:
        layout.declared({"layout": "kernel"}, "firn.yaml")

    assert "firn.yaml" in str(refused.value) and "must be a mapping" in str(refused.value)


def test_the_template_marker_is_read_and_only_one_is_accepted() -> None:
    """`template: 1` is the one version the kernel knows; anything else would be read as a different
    template than the writer meant."""
    # act / assert
    assert layout.declared({"layout": {"template": 1}}).templated is True
    for bad in ("1", True, 2, 0):
        with pytest.raises(ValueError) as refused:
            layout.declared({"layout": {"template": bad}})
        assert "template: 1" in str(refused.value), f"{bad!r} must be refused in words naming `template: 1`"


@pytest.mark.parametrize("key", ["projects", "project_tests", "outputs"])
def test_a_project_map_is_read_key_by_key(key) -> None:
    """Each map keeps what the product wrote, keyed by `<technology>/<project>`."""
    # act
    declared = layout.declared({"layout": {key: {"java/netctl": "src/netctl/src/java"}}})

    # assert
    assert dict(getattr(declared, key)) == {"java/netctl": "src/netctl/src/java"}


def test_a_project_key_may_be_nested_and_its_value_a_file() -> None:
    """A component stands at any depth below its technology (si#1366), and a changelog is one file."""
    # act
    declared = layout.declared({"layout": {
        "projects": {"java/shop/orders/domain": "services/orders/domain", "markdown/changelog": "CHANGELOG.md"},
        "project_tests": {"java/shop/orders": "test/orders"}, "outputs": {"java/shop/orders": "out/orders"}}})

    # assert
    assert dict(declared.projects) == {"java/shop/orders/domain": "services/orders/domain",
                                       "markdown/changelog": "CHANGELOG.md"}
    assert (dict(declared.project_tests), dict(declared.outputs)) == ({"java/shop/orders": "test/orders"},
                                                                      {"java/shop/orders": "out/orders"})


@pytest.mark.parametrize("technology", layout.TECHNOLOGIES)
def test_every_technology_of_the_template_can_be_declared(technology) -> None:
    # act
    declared = layout.declared({"layout": {"projects": {f"{technology}/x": "elsewhere/x"}}})

    # assert
    assert dict(declared.projects) == {f"{technology}/x": "elsewhere/x"}


@pytest.mark.parametrize("key", ["netctl", "docs/netctl", "java/", "hugo/shop"])
def test_a_project_key_must_name_a_language_and_a_project(key) -> None:
    """A key that is not `<technology>/<project>` names nothing a reader could look up."""
    # act / assert
    with pytest.raises(ValueError) as refused:
        layout.declared({"layout": {"projects": {key: "src/x"}}})
    assert "<technology>/<project>" in str(refused.value)


def test_a_project_key_with_a_bad_project_name_also_says_why() -> None:
    """The generic key message stays, and the specific reason of `validate_project_name` follows it."""
    # act / assert
    with pytest.raises(ValueError) as refused:
        layout.declared({"layout": {"projects": {"java/a//b": "src/x"}}})
    assert "<technology>/<project>" in str(refused.value)
    assert "is not a project name" in str(refused.value)


def test_a_firn_project_can_be_declared() -> None:
    """`firn` is a technology: it owns a model project (si#936 R11)."""
    # act
    declared = layout.declared({"layout": {"projects": {"firn/simplon": "src/firn"}}})

    # assert
    assert declared.projects["firn/simplon"] == "src/firn"


def test_a_project_path_that_leaves_the_root_is_refused() -> None:
    """The same escape `_relative` refuses for `build_root:`, for the same reason."""
    # act / assert
    with pytest.raises(ValueError) as refused:
        layout.declared({"layout": {"projects": {"java/x": "../x"}}})
    assert "plain relative path" in str(refused.value)


@pytest.mark.parametrize("key", ["projects", "project_tests", "outputs"])
@pytest.mark.parametrize("value", [".", "./", "src/./x", "C:/x", "C:x", "..\\b", "a\\b"])
def test_a_map_value_that_is_not_a_plain_directory_is_refused(key, value) -> None:
    """`.` would name the product root, a drive prefix or a backslash an escape: map values go through
    `validate_relative_dir` semantics, not the looser `_relative`."""
    # act / assert
    with pytest.raises(ValueError) as refused:
        layout.declared({"layout": {key: {"java/x": value}}})
    assert "plain relative path" in str(refused.value), f"{value!r}: {refused.value}"


@pytest.mark.parametrize("key", ["java/..", "java/.", "java/a\\b", "java/  ", "java/a/../b", "java/a/./b", "java//b", "java/a/"])
def test_a_project_name_that_climbs_or_doubles_back_is_refused(key) -> None:
    """Each part of a key after the technology is one directory name: never empty, `.` or `..`."""
    # act / assert
    with pytest.raises(ValueError) as refused:
        layout.declared({"layout": {"outputs": {key: "build/x"}}})
    assert "<technology>/<project>" in str(refused.value)


@pytest.mark.parametrize("project", ["", "  ", "\t", ".", "..", "/etc", "a/", "a//b", "a/../b", "a\\b"])
def test_a_project_name_helper_refuses_what_is_not_directory_names(project) -> None:
    """The one helper both the key check and `outputs.for_kind` use."""
    # act / assert
    with pytest.raises(ValueError):
        layout.validate_project_name(project)


def test_the_marker_alone_changes_nothing_layout_answers() -> None:
    """The defaults move in later tasks, where the whole document is read; here the marker is only read."""
    # act
    declared = layout.declared({"layout": {"template": 1}})

    # assert
    assert (declared.reports, declared.acceptance) == ("tests/reports", "tests/acceptance")
    assert declared.workdir("/w") == "/w"
