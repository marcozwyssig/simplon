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

The notes are held to the same CLI: a backquoted span in a comment line that starts with a command's step key
(`group name`) must name that command the way the CLI resolves it, or a reader typing what the file says gets
the same rc 2 (asbundle's "Left out: `build build`").

AAA throughout.
"""
from __future__ import annotations

import re
import shlex
import textwrap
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

import ownmanifest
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


def _notes(text: str, product: str, root: Path) -> list[tuple[str, str, list[str]]]:
    """(workflow path, comment line, the command words) for every backquoted span in a comment line of every
    generated workflow that starts with a command's step key; the words are that key, the rest is prose."""
    manifest, data = _load(text, product), yaml.safe_load(text)
    keys = [f"{group.replace('.', ' ')} {name}".split() for group, members in manifest.tasks.items()
            for name in members]
    out = []
    for workflow in workflows.assemble(manifest, data, product=product, root=root):
        if not workflow.generated:
            continue
        rendered = workflowgen.render(workflow, manifest=manifest, product=product, source=f"{product}.yaml",
                                      environments=data, artifacts=artifactsection.declared(data))
        for line in rendered.splitlines():
            if not line.lstrip().startswith("#"):
                continue
            for span in re.findall(r"`([^`]*)`", line):
                tokens = span.removeprefix("exec ").split()
                tokens = tokens[1:] if tokens[:1] == [f"./{product}.sh"] else tokens
                out += [(workflow.path, line.strip(), tokens[:len(key)]) for key in keys
                        if tokens[:len(key)] == key]
    return out


def _resolves(root: click.Group, words: list[str]) -> bool:
    """Whether `words`, and nothing after them, name a command of `root`: each a subcommand of the group before
    it, ending on a command or on a group that runs without one. Parameters are not parsed - a note names a
    command, it does not run it."""
    command: click.Command = root
    ctx = click.Context(root)
    for word in words:
        if not isinstance(command, click.Group) or command.get_command(ctx, word) is None:
            return False
        found = command.get_command(ctx, word)
        assert found is not None
        command = found
    return not isinstance(command, click.Group) or command.invoke_without_command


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
words: 2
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
  app-release: { kind: release }
ci:
  build:
    tasks:
      build: { command: "build:image", produces: { image: app, archive: app-oci } }
  test:
    tasks:
      image: { command: "test:image", level: system, consumes: { image: app }, produces: { test-result: app-checked },
               with: { argv: "app --help", expect: "usage" } }
  release:
    tasks:
      image:
        command: "release:image"
        consumes: { image: app, archive: app-oci, evidence: [app-checked] }
        with: { also: [latest] }
      check: { command: "release:check" }
      tag: { command: "release:tag" }
      all: { depends_on: [check, tag], passes: [tag], produces: { release: app-release }, stop_on_failure: true,
             help: p }
"""
"""agile-cockpit's shape (PR agile-cockpit#184, since si#1180 with release.yml in place of publish.yml): a `build`
group whose one member is `build`, which the CLI collapses into the top-level command `build`, built in ci.yml and
again, tagged, in release.yml's `artifacts` job."""

_GROUP_DEFAULT = """
product: app
words: 2
commands:
  ship: { impl: "simplon.test_impls:nullary", help: "Ship.", unattended: true }
ci:
  build:
    tasks:
      build: { command: ship }
      other: { command: ship }
  test:
    tasks:
      unit: { command: ship, level: unit, type: functional }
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


def test_a_collapsed_groups_member_runs_by_its_own_name_in_ci_and_release(tmp_path):
    # act
    lines = _launcher_lines(_COLLAPSED, "app", tmp_path)

    # assert: the build leaf, in both files, as the CLI registers it
    runs = {(path, line) for path, line, _ in lines}
    assert (".github/workflows/ci.yml", "exec ./app.sh build") in runs
    assert (".github/workflows/release.yml", 'exec ./app.sh build --tag "$RELEASE_VERSION"') in runs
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
    text = ownmanifest.TEXT

    # act
    lines = _launcher_lines(text, "simplon", ROOT)
    refused = _refused(text, "simplon", ROOT)

    # assert: a population, and none of it refused
    assert lines, "no launcher line found in simplon's derived workflows - the oracle checked nothing"
    assert refused == []


_LEFT_OUT = """
product: app
words: 2
commands:
  ship: { impl: "simplon.test_impls:nullary", help: "Ship.", unattended: true }
ci:
  build:
    tasks:
      build: { command: ship, ci: { skip: "a reason" } }
      other: { command: ship }
  test:
    tasks:
      test: { command: ship, level: system, type: functional, ci: { skip: "a reason" } }
"""
"""asbundle's shape, both kinds: a group-default namesake (`build`) and a collapsed group's member (`test`) left
out of CI, so the file's "Left out" note names them."""


def test_a_left_out_namesake_is_named_as_the_cli_types_it(tmp_path):
    # arrange
    root = _assembled(_LEFT_OUT, "app")

    manifest, data = _load(_LEFT_OUT, "app"), yaml.safe_load(_LEFT_OUT)
    ci = next(w for w in workflows.assemble(manifest, data, product="app", root=tmp_path) if w.key == "ci")

    # act
    comments = [line.strip() for line in workflowgen.render(ci, manifest=manifest, product="app", source="app.yaml",
                                                            artifacts={}).splitlines() if line.lstrip().startswith("#")]
    unresolved = [line for _, line, words in _notes(_LEFT_OUT, "app", tmp_path) if not _resolves(root, words)]

    # assert: the note names both, and both by words the CLI takes
    assert {"# `build` - a reason", "# `test` - a reason"} <= set(comments)
    assert unresolved == []


def test_the_notes_oracle_refuses_a_key_the_cli_does_not_take():
    # arrange
    root = _assembled(_LEFT_OUT, "app")

    # act / assert
    assert not _resolves(root, ["build", "build"])
    assert not _resolves(root, ["test", "test"])
    assert _resolves(root, ["build"]) and _resolves(root, ["test"]) and _resolves(root, ["build", "other"])


@pytest.mark.parametrize("text", [_COLLAPSED, _GROUP_DEFAULT], ids=["collapsed", "group-default"])
def test_every_note_of_a_derived_file_names_a_command_the_cli_takes(text, tmp_path):
    # arrange
    root = _assembled(text, "app")

    # act / assert
    assert [line for _, line, words in _notes(text, "app", tmp_path) if not _resolves(root, words)] == []


def test_every_note_of_simplons_own_derived_files_names_a_command_its_cli_takes():
    # arrange
    text = ownmanifest.TEXT
    root = _assembled(text, "simplon")

    # act
    notes = _notes(text, "simplon", ROOT)

    # assert
    assert notes, "no note names a command in simplon's derived workflows - the oracle checked nothing"
    assert [line for _, line, words in notes if not _resolves(root, words)] == []


@pytest.mark.parametrize("text", [_COLLAPSED, _GROUP_DEFAULT], ids=["collapsed", "group-default"])
def test_the_line_and_the_cli_words_agree(text, tmp_path):
    # arrange
    manifest = _load(text, "app")

    # act
    words = {" ".join(manifest.cli_words(group, name)) for group, members in manifest.tasks.items()
             for name in members}

    # assert: `build` is spelt once, whichever shape put it there
    assert "build" in words and "build build" not in words


def test_a_run_block_is_not_a_note_and_keeps_its_words():
    # arrange: a product's own script, its shell comment and a heredoc line both starting with `#`
    manifest = _load(_LEFT_OUT, "app")
    declared = workflowgen.parse(yaml.safe_load(textwrap.dedent("""
        workflows:
          extra:
            exception: "a test fixture"
            on: [push]
            jobs:
              one:
                runs-on: ubuntu-latest
                steps:
                  - run: |
                      # `build build` is a shell comment
                      echo "# `test test`" >> "$GITHUB_STEP_SUMMARY"
                  - command: build other
                    note: "runs after `build build`"
        """)))[0]

    # act
    text = workflowgen.render(declared, manifest=manifest, product="app", source="app.yaml", artifacts={})

    # assert: the script as written, the note respelt
    script = next(step["run"] for step in yaml.safe_load(text)["jobs"]["one"]["steps"] if "shell comment" in str(step.get("run")))
    assert script == '# `build build` is a shell comment\necho "# `test test`" >> "$GITHUB_STEP_SUMMARY"\n'
    assert "      # runs after `build`" in text.splitlines()


class _Deeper:
    """A command tree no manifest can declare today - a product cannot add a subgroup, and the platform has
    none named after its parent - with a collapsed `build build` beside subgroup `build.build`'s `z`. A stub of
    the two things `_respelt` reads, so it holds the matching rule alone: the longest key wins."""

    tasks = {"build": {"build": None}, "build.build": {"z": None}}

    @staticmethod
    def cli_words(group: str, name: str) -> tuple[str, ...]:
        return (name,) if (group, name) == ("build", "build") else (*group.split("."), name)


def test_a_deeper_command_keeps_its_own_spelling():
    # act
    said = workflowgen._respelt("`build build z` and `build build` and `./app.sh build build --x`",
                                _Deeper())  # type: ignore[arg-type]

    # assert
    assert said == "`build build z` and `build` and `./app.sh build --x`"


def test_a_wrapped_span_is_respelt_as_one():
    # arrange
    manifest = _load(_LEFT_OUT, "app")

    # act / assert
    assert workflowgen._respelt("the matrix job of `build\nbuild`", manifest) == "the matrix job of `build`"
