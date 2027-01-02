"""si#1482: the kernel places `test layout` in every product, and every product's derived CI runs it."""
import textwrap

import pytest
import yaml

from simplon.manifest import catalogue, load as manifest_mod
from simplon.tasks import cipipeline

HEAD = """\
words: 2
commands:
  ship: { impl: "simplon.test_impls:nullary", help: "Ship.", unattended: true }
"""
BUILD = """\
ci:
  build:
    tasks:
      app: { command: ship }
"""


def _load(body):
    return manifest_mod.load(HEAD + textwrap.dedent(body), catalogue=catalogue.load(), manifest_path="demo.yaml")


def _in_ci(body):
    selection = cipipeline.select(_load(body), artifacts={}, data=yaml.safe_load(HEAD + body))
    return [leaf.words for leaf in selection.leaves]


def test_a_product_that_writes_nothing_has_the_check_in_its_ci():
    """Without a test of its own too: it has a tree all the same, and only the report has nothing to report on."""
    assert _in_ci(BUILD) == ["build app", "test layout"]


def test_a_product_that_places_the_command_itself_has_it_once():
    # act
    loaded = _load(BUILD + "  test:\n    tasks:\n      tree: { command: \"test:layout\" }\n")

    # assert
    assert [name for name, spec in loaded.tasks["test"].items() if spec.command == "test:layout"] == ["tree"]


def test_a_products_own_task_of_that_name_stays_the_products():
    # act
    loaded = _load(BUILD + "  test:\n    tasks:\n      layout: { command: ship, level: unit, type: functional }\n")

    # assert
    assert loaded.tasks["test"]["layout"].command == "ship"


def test_the_check_alone_is_no_ci():
    """It says nothing about what the product makes, so a CI of it alone would be a green tick over nothing (si#858)."""
    # arrange
    body = "ci:\n  build:\n    tasks:\n      app: { command: ship, unattended: false }\n"

    # act / assert
    with pytest.raises(ValueError, match="no leaf a machine may run.*`test layout` - it checks only where the files stand"):
        cipipeline.derive(_load(body), yaml.safe_load(HEAD + body))


def test_a_product_that_only_delivers_still_gets_no_ci_file(capsys):
    """It had none before the check came, and a file nobody asked for is not refused over it (si#1482)."""
    # arrange
    body = "workflows:\n  other: { path: .github/workflows/other.yml, name: other, exception: \"a test\", on: { push: {} }, jobs: { a: { runs-on: x, steps: [{ run: a }] } } }\n"

    # act
    keys = [each.key for each in cipipeline.workflows(_load(body), yaml.safe_load(HEAD + body), product="demo")]

    # assert
    assert keys == ["other"] and "no ci.yml is derived" in "".join(capsys.readouterr())
