"""si#1422: a product that commits its generated CLI module is migrated and works, by the commands the migration prints.

The module imports the class of each command by its path, and the CLI imports the module, so every command of such a product
dies on the first of the six that moved, `support tasks generate` with them. AAA throughout, each run a process of its own.
"""
import os
import re
import shlex
import subprocess
import sys
from pathlib import Path

import pytest

from conftest import docker_is_usable
from simplon.kernel import moved
from simplon.manifest import load as manifest
from simplon.manifest import catalogue, modelfiles, modelwords, yamlwords
from simplon.tasks import taskgen
from test_deliverymodel import _export

SRC = Path(__file__).resolve().parents[1]
MODULE = "democli/generated.py"

#: The six that moved, each at the place its new name allows, and the list of the suites.
PRODUCT = """\
product: demo
words: 2
ci:
  build:
    tasks:
      site: { command: "build:site" }
      reference: { command: "build:cli-reference", with: { output: site/commands.md } }
      page: { command: "build:acceptance-page", with: { output: site/acceptance.md } }
      docs: { command: "build:documents" }
  test:
    tasks:
      system: { command: "test:suite", with: { name: system } }
      price: { command: "test:suite", with: { paths: [tests], requirements: tests/r.txt } }
suites:
  runs:
    - { name: system, suite: tests, results: clear }
support:
  tasks:
    census: { command: "support:workflows-census", with: { output: census.json } }
"""
PINNED = f"""\
  groups:
    tasks:
      tasks:
        generate: {{ with: {{ target: {MODULE} }} }}
"""

#: The composition root as a product writes it: the manifest first, then the module it commits.
CLI = """\
from pathlib import Path
import typer
from simplon import cli
from simplon.kernel import product
from simplon.manifest import context

CONTEXT = context.set_current(context.ProductContext.resolve("demo", Path.cwd(), Path.cwd() / "demo.yaml"))
MANIFEST = CONTEXT.manifest()
from democli import generated

app = typer.Typer(add_completion=False, no_args_is_help=True)
steps = product.StepFactoryContext.for_module("demo", "democli", MANIFEST)
generated.register(app, aggregate=lambda name, group: product.run_command(name, MANIFEST, steps, group=group))
cli.assemble(app, MANIFEST, product="demo", step_context=steps, skip=generated.COVERED)
app()
"""


def _later(one: str, other: str) -> bool:
    return [int(part) for part in one.split(".")] > [int(part) for part in other.split(".")]


#: What a person writes after the migration, for what no name says (si#450).
BY_HAND = {"level: system": "level: system, type: functional", 'level = "system"': 'level = "system"\n      type = "functional"'}


def _described(text: str) -> str:
    """The product as it is once the migration and the person are done: what the generator is asked with."""
    return text.replace("with: { name: system }", "level: system, type: functional, with: { name: system }").replace(
        "with: { paths:", "level: unit, type: functional, with: { paths:")


def _old(module: str, release: str) -> str:
    """The generated module as `release` wrote it: its template is the same, the classes that moved since are not."""
    for old, gone in moved.GONE.items():
        if old.startswith("tasks.") and _later(gone.removed_in, release):
            assert gone.home in module, "the product places each of them"
            lines = module.split("\n")
            for n, line in enumerate(lines):
                # two of them are one command now: the call with directories was `test:unit`
                if old in ("tasks.test_gate", "tasks.test_unit") and ".TestSuite(" in line \
                        and ("paths=" in line) != (old == "tasks.test_unit"):
                    continue
                if line.startswith("import ") and gone.home in line:
                    lines[n] = "\n".join(dict.fromkeys(f"import simplon.{each}" for each, other in moved.GONE.items()
                                                      if other.home == gone.home and _later(other.removed_in, release)))
                    continue
                line = line.replace(gone.home, f"simplon.{old}")
                for before, after in gone.names.items():
                    line = line.replace(f".{after}(", f".{before}(")
                lines[n] = line
            module = "\n".join(lines)
    return module


def _product(root: Path, text: str, *, firn: bool = False, release: str = "0.99.0") -> None:
    source = "demo.firn" if firn else "demo.yaml"
    mf = manifest.load(_described(text), catalogue=catalogue.load())
    package = root / "democli"
    package.mkdir()
    (package / "__init__.py").write_text("", encoding="utf-8")
    (package / "__main__.py").write_text(CLI, encoding="utf-8")
    module = taskgen.render(mf, source=source, product="demo", groups=taskgen.selection(mf).groups)
    (root / MODULE).write_text(_old(module, release), encoding="utf-8")
    launcher = root / "demo.sh"
    launcher.write_text(f'#!/bin/sh\nexec {shlex.quote(sys.executable)} -W ignore -m democli "$@"\n', encoding="utf-8")
    launcher.chmod(0o755)
    if firn:
        model = _export(text).text.replace("    runs system {", "    gates system {")
        before, _, price = model.partition("run price ")
        model = before + "run price " + price.replace("simplon.catalogue.test_suite", "simplon.catalogue.test_unit", 1)
        for old, new in modelwords.NAMES.items():
            if release == "0.99.0" or old == "test_gate":
                model = model.replace(f"simplon.catalogue.{new}\n", f"simplon.catalogue.{old}\n")
        if release == "0.99.0":
            model = model.replace("command = ", "task = ")
        path = root / modelfiles.PROJECT_DIR / "demo.firn"
        path.parent.mkdir(parents=True)
        path.write_text(model, encoding="utf-8")
        return
    text = text.replace("  runs:\n", "  gates:\n").replace('price: { command: "test:suite"', 'price: { command: "test:unit"')
    for old, new in yamlwords.COORDINATES.items():
        if release == "0.99.0" or old == "test:gate":
            text = text.replace(f'command: "{new}"', f'command: "{old}"')
    if release == "0.99.0":
        text = text.replace("command: ", "task: ").replace("words: 2\n", "").replace("    tasks:\n      s", "    commands:\n      s").replace(
            "support:\n  tasks:", "support:\n  commands:").replace("    tasks:\n      tasks:", "    tasks:\n      commands:")
    (root / "demo.yaml").write_text(text, encoding="utf-8")


def _run(root: Path, *argv: str) -> tuple[int, str]:
    env = {**os.environ, "PYTHONPATH": os.pathsep.join([str(SRC), str(root)])}
    done = subprocess.run(argv, cwd=root, env=env, capture_output=True, text=True, timeout=300)
    return done.returncode, done.stdout + done.stderr


def _migrate(root: Path, *manifest: str) -> tuple[int, str]:
    return _run(root, sys.executable, "-W", "ignore", "-c", "import sys; from simplon.cli.bootstrap import main; "
                "sys.exit(main(['manifest', 'migrate', *sys.argv[1:]]))", *manifest)


@pytest.mark.parametrize("release", ["0.99.0", "0.100.0"])
@pytest.mark.parametrize("text, firn", [
    pytest.param(PRODUCT + PINNED, False, id="yaml-target-pinned"),
    pytest.param(PRODUCT, False, id="yaml-target-typed"),
    pytest.param(PRODUCT + PINNED, True, id="firn", marks=pytest.mark.skipif(not docker_is_usable(), reason="no docker daemon here to run firn in")),
])
def test_a_product_with_a_committed_cli_module_works_after_the_commands_the_migration_prints(text, firn, release, tmp_path):
    # arrange: before the migration every command refuses and names it
    _product(tmp_path, text, firn=firn, release=release)
    refused, said = _run(tmp_path, "./demo.sh", "--help")
    assert refused != 0 and "simplon manifest migrate" in said, said
    # act
    rc, said = _migrate(tmp_path, *([] if firn else ["demo.yaml"]))
    # assert: the module names the new classes, what a person has to write is one key of one test, and then each command
    # that is printed runs
    assert rc == 0, said
    to_write = [line.strip() for line in said.splitlines() if line.startswith("  ") and line.rstrip(',"').endswith((":", "`run system`", "| safety"))]
    assert [line.split(" ")[0].rstrip(":") if "|" in line else line for line in to_write] == [
        "test: `run system`" if firn else "ci: test: tasks: system:", "type"], said
    source = tmp_path / (f"{modelfiles.PROJECT_DIR}/demo.firn" if firn else "demo.yaml")
    migrated = source.read_text(encoding="utf-8")
    source.write_text(migrated.replace(*next(pair for pair in BY_HAND.items() if pair[0] in migrated), 1), encoding="utf-8")
    module = (tmp_path / MODULE).read_text(encoding="utf-8")
    assert "simplon.tasks.docs_" not in module and "test_gate" not in module and "test_unit" not in module, said
    printed = [shlex.split(each) for each in dict.fromkeys(re.findall(r"`(\./demo\.sh [^`]+)`", said))]
    assert [each[:4] for each in printed] == [["./demo.sh", "support", "tasks", "generate"]], said
    for command in [*printed, ["./demo.sh", "--help"], ["./demo.sh", "build", "docs", "--help"], [*printed[0], "--check"]]:
        done, out = _run(tmp_path, *command)
        assert done == 0, f"{command}: {out}"


def test_a_module_that_still_has_the_old_names_beside_a_migrated_manifest_is_brought_up_too(tmp_path):
    # arrange: the manifest is done and the module is not, as after a merge that took the older one
    _product(tmp_path, PRODUCT)
    assert _migrate(tmp_path, "demo.yaml")[0] == 0
    source = tmp_path / "demo.yaml"
    source.write_text(source.read_text(encoding="utf-8").replace("level: system", BY_HAND["level: system"]), encoding="utf-8")
    module = tmp_path / MODULE
    module.write_text(_old(module.read_text(encoding="utf-8"), "0.99.0"), encoding="utf-8")
    broken, said = _run(tmp_path, "./demo.sh", "--help")
    assert broken != 0 and "simplon manifest migrate" in said, said
    # act
    rc, said = _migrate(tmp_path, "demo.yaml")
    # assert
    assert rc == 0 and _run(tmp_path, "./demo.sh", "--help")[0] == 0, said
