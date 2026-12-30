"""si#371: the firn profile against the published firn image - the contract a gate reads.

firn's exit codes are 0 clean, 1 model wrong, 2 usage, 3 no project and 70 internal, and a gate has to
compare against 0, never against 1. What this file holds is that `toolchain:run`'s line - the profile's
own body, `cwd:` included - starts firn where its `firn.toml` is and hands every code back UNCHANGED:
a "no project" that came back as 1 would read as "the model is wrong", and one that came back as 0 would
be the recurring defect this repository hunts, a run that cannot tell "nothing to check" from "clean".

The project is simplon's own (`firn.toml`, `src/firn/`), copied, so a model that stops checking takes this file with it.

AAA throughout.
"""
import re
import shutil
from pathlib import Path

import pytest
import yaml

from conftest import docker_is_usable
from firnrun import FIRN_IMAGE
from simplon.manifest import catalogue
from simplon.kernel.run import run
from simplon.tasks import toolchain

#: The `toolchain:run` bodies the firn profile wrote before si#568, which moved the profile onto the kernel's
#: `build:model`/`test:model`. They are kept here because what this file holds - firn's codes come back
#: through `toolchain:run` unchanged - is still the contract for every product that kept those lines.
BODIES = {"validate": {"workdir": "/workspace", "network": "none", "argv": ["validate"]},
          "gen": {"workdir": "/workspace", "network": "none", "argv": ["gen"]}}
OWN_MODEL = Path(__file__).resolve().parents[2] / "firn"

needs_docker = pytest.mark.skipif(not docker_is_usable(), reason="no docker daemon here to run firn in")


def _rc(root: Path, command: str, extra: list[str] | None = None) -> int:
    cfg = toolchain.declared({"image": FIRN_IMAGE, **BODIES[command], "cwd": "project"},
                             where=f"firn.{command}")
    line = toolchain.docker_argv(cfg, root=root, product="firn-e2e", instance="", extra=extra or [],
                                 network=str(BODIES[command]["network"]))
    return run(line, capture=True).rc


@pytest.fixture
def tree(tmp_path):
    """A product tree with simplon's own firn project in a folder below its root, so that `cwd:` has to be right."""
    shutil.copytree(OWN_MODEL, tmp_path / "project" / "src" / "firn", ignore=shutil.ignore_patterns(".firn-cache", "gen"))
    shutil.copy(OWN_MODEL.parents[1] / "firn.toml", tmp_path / "project" / "firn.toml")
    return tmp_path


@needs_docker
def test_a_clean_model_checks_clean(tree):
    # arrange / act
    rc = _rc(tree, "validate")

    # assert
    assert rc == 0


@needs_docker
def test_a_broken_model_comes_back_as_1(tree):
    # arrange
    model = tree / "project" / "src" / "firn" / "model" / "simplon" / "catalogue" / "groups.firn"
    model.write_text(model.read_text() + "\nbroken {{{\n")

    # act
    rc = _rc(tree, "validate")

    # assert
    assert rc == 1


@needs_docker
def test_no_project_comes_back_as_3_and_not_as_a_wrong_model(tree):
    # arrange: the directory is there, the firn.toml is not
    (tree / "project" / "firn.toml").unlink()

    # act
    rc = _rc(tree, "validate")

    # assert
    assert rc == 3


@needs_docker
def test_a_usage_error_comes_back_as_2(tree):
    # arrange / act: the caller's tail is appended to the profile's argv
    rc = _rc(tree, "validate", extra=["--no-such-option"])

    # assert
    assert rc == 2


@needs_docker
def test_gen_writes_both_targets_and_the_fresh_catalogue_is_the_committed_one(tree):
    # arrange: the kinds the model declares, each by its `word`, the kernel's spelling (si#647)
    kinds_model = tree / "project" / "src" / "firn" / "model" / "simplon" / "vocabulary" / "kinds.firn"
    model = re.findall(r'^\w+ typeOf simplon\.pipeline\.ArtifactKind extends \S+ \{\n  word = "([^"]+)"',
                       kinds_model.read_text(), re.M)
    expected = set(model)
    catalogue_file = tree / "project" / "src" / "python" / "simplon" / "catalogue.yaml"
    page = tree / "project" / "src" / "site" / "content" / "with-what" / "kinds.md"

    # act: the copy carries no catalogue, so gen writes one from nothing - since si#561 the whole of it
    rc = _rc(tree, "gen")

    # assert: both targets written, every kind present
    assert rc == 0
    assert catalogue_file.is_file() and page.is_file()
    assert len(model) > 0, "the model regex found no kinds - this test would pass over nothing"
    assert set(yaml.safe_load(catalogue_file.read_text(encoding="utf-8"))["kinds"]) == expected
    # ...and since si#561 that is the whole catalogue, groups and tasks too: it loads, and it is the committed one
    committed = catalogue.load()
    fresh = catalogue.load(catalogue_file)
    assert fresh.commands and fresh.commands == committed.commands and fresh.groups == committed.groups
