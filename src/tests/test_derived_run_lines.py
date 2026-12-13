"""Every run line a derived workflow hands the product's launcher is a command the assembled CLI takes (si#1169).

`test generated` and `support github workflows --check` hold a derived file against what the manifest generates,
so a run line the CLI rejects is green there: agile-cockpit's collapsed `build` group (one member, also named
`build`) was rendered `build build`, which the CLI answers with "Got unexpected extra argument (build)", rc 2. The
oracle here is not the renderer's own helper but the CLI `cli.assemble` builds from the same manifest, walked the
way Click resolves a command line, without invoking anything.

What `cli.main` does to the argv before Click sees it is mirrored, not called, because `main` needs a registered
product, its environments and its estate files: `help` becomes `--help`, and `--estate <name>` after an env-first
group is taken off (`cli.consume_estate`). `--no-tui` is not written by any derived line and is dropped the same
way. A line that pipes or chains is read up to the first shell operator.

AAA throughout.
"""
from __future__ import annotations

import shlex
from pathlib import Path

import click
import pytest
import typer
import yaml

from simplon import cli
from simplon.kernel import product as kernel_product
from simplon.manifest import artifactsection
from simplon.manifest import catalogue as catalogue_mod
from simplon.manifest import load as manifest_mod
from simplon.tasks import workflowgen, workflows

from conftest import ROOT


def _load(text: str, product: str):
    return manifest_mod.load(text, catalogue=catalogue_mod.load(), manifest_path=f"{product}.yaml")


def _launcher_lines(text: str, product: str, root: Path) -> list[tuple[str, str, list[str]]]:
    """(workflow path, run line, the argv the launcher hands the CLI) for every launcher line of every workflow
    the kernel generates from `text`."""
    manifest, data = _load(text, product), yaml.safe_load(text)
    out = []
    for workflow in workflows.assemble(manifest, data, product=product, root=root):
        if not workflow.generated:
            continue
        doc = yaml.safe_load(workflowgen.render(workflow, manifest=manifest, product=product,
                                                source=f"{product}.yaml", environments=data,
                                                artifacts=artifactsection.declared(data)))
        for job in (doc.get("jobs") or {}).values():
            for step in job.get("steps") or []:
                for line in str(step.get("run") or "").splitlines():
                    bare = line.strip().removeprefix("exec ").strip()
                    if not bare.startswith(f"./{product}.sh"):
                        continue
                    for operator in ("|", "&&", ";", ">"):
                        bare = bare.split(operator)[0]
                    out.append((workflow.path, line.strip(), shlex.split(bare)[1:]))
    return out


def _assembled(text: str, product: str) -> click.Group:
    manifest = _load(text, product)
    app = typer.Typer(add_completion=False, no_args_is_help=True)
    cli.assemble(app, manifest, product=product,
                 step_context=kernel_product.StepFactoryContext.for_shim(product, f"/repo/{product}.sh", manifest))
    root = typer.main.get_command(app)
    assert isinstance(root, click.Group)
    return root


def _as_main_hands_it_on(argv: list[str]) -> list[str]:
    args = [token for token in argv if token != cli.NO_TUI_FLAG]
    if args[:1] == ["help"]:
        args[0] = "--help"
    while "--estate" in args:
        at = args.index("--estate")
        del args[at:at + 2]
    return args


def _refusal(root: click.Group, argv: list[str]) -> str | None:
    """Click's refusal of `argv`, or None when it resolves to a command that takes it. Nothing is invoked."""
    command: click.Command = root
    parent, name, args = None, "launcher", _as_main_hands_it_on(argv)
    try:
        while True:
            ctx = command.make_context(name, list(args), parent=parent)
            if not isinstance(command, click.Group):
                return None
            rest = [*ctx.protected_args, *ctx.args]
            if not rest:
                return None if command.invoke_without_command else f"`{name}` needs a command"
            found, sub, args = command.resolve_command(ctx, rest)
            if sub is None:
                return f"no command {found!r}"
            command, parent, name = sub, ctx, str(found)
    except click.exceptions.Exit as done:   # `--help`: Click prints and exits 0
        return None if done.exit_code == 0 else f"exit {done.exit_code}"
    except click.UsageError as refused:
        return refused.format_message()


def _refused(text: str, product: str, root: Path) -> list[str]:
    cli_root = _assembled(text, product)
    return [f"{path}: {line} -> {why}" for path, line, argv in _launcher_lines(text, product, root)
            for why in (_refusal(cli_root, argv),) if why is not None]


# --- the oracle itself -------------------------------------------------------------------------------------------


_COLLAPSED = """
product: app
artifacts:
  app:
    kind: image
    registry: ghcr.io/owner
    repository: app
    dockerfile: Dockerfile
    context: "."
    platforms: [linux/amd64]
  app-oci: { kind: directory, path: build/image }
  app-checked: { kind: test-result, path: build/test/app-checked.json }
ci:
  build:
    commands:
      build: { task: "build:image", produces: { image: app, archive: app-oci } }
  test:
    commands:
      image: { task: "test:image", consumes: { image: app }, produces: { test-result: app-checked },
               with: { argv: "app --help", expect: "usage" } }
  release:
    commands:
      image:
        task: "release:image"
        consumes: { image: app, archive: app-oci, evidence: [app-checked] }
        with: { also: [latest] }
      publish: { depends_on: [release image], passes: [tag], ci: { publish: [push, dispatch] }, help: p }
"""
"""agile-cockpit's shape (PR agile-cockpit#184): a `build` group whose one member is `build`, which the CLI
collapses into the top-level command `build`, built in ci.yml and again, tagged, in publish.yml."""

_GROUP_DEFAULT = """
product: app
tasks:
  ship: { impl: "simplon.test_impls:nullary", help: "Ship.", unattended: true }
ci:
  build:
    commands:
      build: { task: ship }
      other: { task: ship }
  test:
    commands:
      unit: { task: ship }
"""
"""A group-default namesake: `build` beside a sibling, so the bare `build` token runs it."""


def test_the_oracle_refuses_the_words_agile_cockpits_ci_was_red_on():
    # arrange
    root = _assembled(_COLLAPSED, "app")

    # act / assert: the line the issue measured, and the one it should have been
    assert "unexpected extra argument (build)" in str(_refusal(root, ["build", "build"]))
    assert _refusal(root, ["build"]) is None
    assert "unexpected extra argument (build)" in str(_refusal(root, ["build", "build", "--tag", "x"]))
    assert _refusal(root, ["build", "--tag", "x"]) is None


def test_the_oracle_refuses_a_group_default_namesake_spelt_twice():
    # arrange
    root = _assembled(_GROUP_DEFAULT, "app")

    # act / assert
    assert _refusal(root, ["build", "build"]) is not None
    assert _refusal(root, ["build"]) is None
    assert _refusal(root, ["build", "other"]) is None


# --- the derived files ---------------------------------------------------------------------------------------


def test_a_collapsed_groups_member_runs_by_its_own_name_in_ci_and_publish(tmp_path):
    # act
    lines = _launcher_lines(_COLLAPSED, "app", tmp_path)

    # assert: the build leaf, in both files, as the CLI registers it
    runs = {(path, line) for path, line, _ in lines}
    assert (".github/workflows/ci.yml", "exec ./app.sh build") in runs
    assert (".github/workflows/publish.yml", 'exec ./app.sh build --tag "$PUBLISH_TAG"') in runs
    assert _refused(_COLLAPSED, "app", tmp_path) == []


def test_a_group_default_namesake_runs_by_its_groups_bare_token(tmp_path):
    # act
    runs = [line for _, line, _ in _launcher_lines(_GROUP_DEFAULT, "app", tmp_path)]

    # assert: the namesake by the bare token, its sibling by the group path
    assert "exec ./app.sh build" in runs
    assert "exec ./app.sh build other" in runs
    assert _refused(_GROUP_DEFAULT, "app", tmp_path) == []


def test_every_derived_run_line_of_simplons_own_manifest_is_a_command_its_cli_takes():
    # arrange
    text = (ROOT / "simplon.yaml").read_text(encoding="utf-8")

    # act
    lines = _launcher_lines(text, "simplon", ROOT)
    refused = _refused(text, "simplon", ROOT)

    # assert: a population, and none of it refused
    assert lines, "no launcher line found in simplon's derived workflows - the oracle checked nothing"
    assert refused == []


@pytest.mark.parametrize("text", [_COLLAPSED, _GROUP_DEFAULT], ids=["collapsed", "group-default"])
def test_the_line_and_the_cli_words_agree(text, tmp_path):
    # arrange
    manifest = _load(text, "app")

    # act
    words = {" ".join(manifest.cli_words(group, name)) for group, members in manifest.commands.items()
             for name in members}

    # assert: `build` is spelt once, whichever shape put it there
    assert "build" in words and "build build" not in words
