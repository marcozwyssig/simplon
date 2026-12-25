"""si#1365 against the real firn image: the delivery model as a firn project of its own, in a product without another
one and beside one. Each product is a committed git checkout, because `git status` after a start is the claim.
"""
import os
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from conftest import docker_is_usable
from firnrun import firn_result, said
from simplon.manifest import modelfiles

pytestmark = pytest.mark.skipif(not docker_is_usable(), reason="no docker daemon here to run firn in")

SRC = Path(__file__).resolve().parents[1]

_LAUNCHER = f"""#!/bin/sh
export LAUNCH_PRODUCT=demo LAUNCH_ROOT="$(cd "$(dirname "$0")" && pwd)"
exec "{sys.executable}" -m simplon.cli.product "$@"
"""
_MODEL = "package product.demo\n\ndemo typeOf simplon.manifest.Product {\n  toolchains {\n    texts = \"uv\"\n  }\n}\n"
#: The product's other firn model: a metamodel, one instance, and a template that writes a file for it.
_OTHER = {
    "src/firn/other/app.firn": "package app\n\nBase typeOf firn.core.Class extends firn.core.NamedResource {\n"
                               "  allowRoot = true\n}\n\none typeOf Base {\n}\n",
    "src/templates/t.firnt": "template T {\n\n  for b : `app.Base` {\n    file \"${b.name}.md\" language markdown {\n"
                             "      |${b.name}\n    }\n  }\n}\n",
}
_ROOT_PROJECT = ('name = "app"\nmodel = ["{model}"]\ntemplates = ["src/templates"]\n\n[target.gen]\npath = "build/gen"\n'
                 "templates = [\"T\"]\n")


def _git(root: Path, *argv: str) -> str:
    who = ["-c", "user.name=t", "-c", "user.email=t@example.invalid"]
    return subprocess.run(["git", *who, *argv], cwd=root, check=True, capture_output=True, text=True).stdout


def _checkout(root: Path, files: dict[str, str]) -> Path:
    """A fresh clone of a product with `files`, its model, its launcher and NO .gitignore line for `build/`."""
    origin = root / "origin"
    for path, text in {f"{modelfiles.PROJECT_DIR}/demo.firn": _MODEL, "demo.sh": _LAUNCHER,
                       f"{modelfiles.PROJECT_DIR}/firn.toml": modelfiles.EDITOR_PROJECT, **files}.items():
        (origin / path).parent.mkdir(parents=True, exist_ok=True)
        (origin / path).write_text(text, encoding="utf-8")
    (origin / "demo.sh").chmod(0o755)
    _git(origin, "init", "-q")
    _git(origin, "add", "-A")
    _git(origin, "commit", "-qm", "a product")
    _git(root, "clone", "-q", str(origin), "demo")
    return root / "demo"


def _start(root: Path) -> dict:
    env = {k: v for k, v in os.environ.items() if not k.startswith(("LAUNCH_", "DELIVERY_"))}
    done = subprocess.run(["./demo.sh", "support", "model", "show"], cwd=root, env={**env, "PYTHONPATH": str(SRC)},
                          capture_output=True, text=True, timeout=300)
    assert done.returncode == 0, done.stdout + done.stderr
    return yaml.safe_load(done.stdout)


def test_a_fresh_checkout_with_no_firn_of_its_own_starts_and_stays_clean(tmp_path):
    # arrange
    root = _checkout(tmp_path, {})
    before = firn_result(root, "validate", cwd=modelfiles.PROJECT_DIR)

    # act
    manifest = _start(root)

    # assert: the start works, git sees nothing, and the model is a project firn (and so its editor) can open
    assert manifest["product"] == "demo" and manifest["toolchains"] == ["uv"]
    assert _git(root, "status", "--porcelain", "--untracked-files=all") == ""
    assert before.rc != 0 and "E107" in before.out + before.err      # nothing staged yet: firn names the folder
    opened = firn_result(root, "validate", cwd=modelfiles.PROJECT_DIR)
    assert opened.rc == 0 and "W1" not in opened.out + opened.err, said(opened)
    broken = root / modelfiles.PROJECT_DIR / "demo.firn"
    broken.write_text(_MODEL.replace("manifest.Product", "manifest.Produkt"), encoding="utf-8")
    assert "E200" in firn_result(root, "validate", cwd=modelfiles.PROJECT_DIR).out    # and it did read the model


def test_a_product_with_another_firn_model_has_both(tmp_path):
    # arrange: the project at the repository root names its own folder
    root = _checkout(tmp_path, {**_OTHER, "firn.toml": _ROOT_PROJECT.format(model="src/firn/other")})

    # act
    manifest, other = _start(root), firn_result(root, "gen")

    # assert
    assert manifest["toolchains"] == ["uv"]
    assert other.rc == 0 and (root / "build" / "gen" / "one.md").is_file(), said(other)


def test_a_root_project_over_all_of_src_firn_is_red_in_firn_and_the_start_works(tmp_path):
    # arrange: `src/firn` covers the delivery model too, which the root project then reads without its metamodel
    root = _checkout(tmp_path, {**_OTHER, "firn.toml": _ROOT_PROJECT.format(model="src/firn")})

    # act
    manifest, other = _start(root), firn_result(root, "gen")

    # assert: what how/manifest.md says about it; no double load, and nothing written
    assert manifest["toolchains"] == ["uv"]
    assert other.rc == 1 and "cannot resolve 'simplon.manifest.Product'" in other.out, said(other)
    assert f"{modelfiles.PROJECT_DIR}/demo.firn" in other.out and not (root / "build" / "gen").exists()
