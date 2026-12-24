"""The firn project a product's manifest is generated from: the product's model, and what the kernel adds (si#1219).

A product keeps `delivery/model/**/*.firn` and nothing else of it: the M2 and the template that writes the YAML are the
kernel's and ship in the wheel. `kernel_files` returns them by their path below the project, `model_files` the
product's own, and together they are all firn needs. Bytes and paths, no file written: who starts firn decides where
they go (`simplon.adapters.modelstart`), except for `stage`, which puts the kernel's part into the checkout for an
editor.

NO TIMESTAMP, NO PRODUCT NAME, NO KERNEL VERSION in any of them, so one kernel hands out the same bytes on every run and
a digest over them is a cache key.
"""
from __future__ import annotations

import shutil
from collections.abc import Mapping
from importlib.resources import files
from importlib.resources.abc import Traversable
from pathlib import Path
from typing import NamedTuple

#: The firn project below a product's root, and the folder of its model in it. No reachable product has a folder of
#: that name (measured 2026-12-23).
PROJECT_DIR = "delivery"
MODEL_DIR = "model"
#: The manifest firn writes, below the project.
OUTPUT = "out/manifest.yaml"
#: The packages of the M2 a product's model names (measured over the export of simplon's manifest, si#522).
M2_PACKAGES = ("catalogue", "manifest", "pipeline", "vocabulary")
#: The staged M2 project's `name`, and so the dependency's key: firn refuses a key that is not the dependency's own
#: name (E183, si#565).
M2_PROJECT = "simplon-m2"

_PROJECT = f'''name = "delivery"
model = ["{MODEL_DIR}"]
templates = ["templates"]

[dependencies]
{M2_PROJECT} = {{ path = "m2" }}

[target.manifest]
path = "out"
templates = ["Manifest"]
'''
_M2_PROJECT = f'name = "{M2_PROJECT}"\nversion = "0"\nmodel = ["model"]\n'

#: What `stage` keeps out of git: all it writes, and what a firn run leaves. The model, the
#: pin file and this file itself are the product's to commit.
IGNORED = "/.firn-cache/\n/firn.toml\n/m2/\n/out/\n/templates/\n"


class KernelFiles(NamedTuple):
    """What the kernel adds to a product's model: path below the project -> bytes, and where firn writes the manifest."""

    files: Mapping[str, bytes]
    output: str


def m2_source() -> Traversable:
    """The M2: in an installed simplon the package data the wheel carries (`setup.py` copies it there); in
    a source checkout, which is what an editable install runs, its one source in simplon's firn project."""
    shipped = files("simplon") / "m2" / "simplon"
    if shipped.is_dir():
        return shipped
    checkout = Path(str(files("simplon"))).parent / "firn" / "model" / "simplon"
    return checkout if checkout.is_dir() else shipped


def _below(source: Traversable, path: str) -> dict[str, bytes]:
    found: dict[str, bytes] = {}
    for child in source.iterdir():
        if child.is_dir():
            found |= _below(child, f"{path}/{child.name}")
        elif child.name.endswith(".firn"):
            found[f"{path}/{child.name}"] = child.read_bytes()
    return found


def kernel_files() -> KernelFiles:
    """The kernel's part of the project, sorted by path. RuntimeError, naming the place, when the installed simplon
    does not carry it: a project without its M2 would fail in firn with an error about the product's model."""
    found = {"firn.toml": _PROJECT.encode(), "m2/firn.toml": _M2_PROJECT.encode()}
    source = m2_source()
    for package in M2_PACKAGES:
        folder = source / package
        got = _below(folder, f"m2/model/simplon/{package}") if folder.is_dir() else {}
        if not got:
            raise RuntimeError(f"the installed simplon carries no M2 package {package} at {folder}; reinstall simplon")
        found |= got
    template = files("simplon") / "templates" / "delivery" / "manifest.firnt"
    if not template.is_file():
        raise RuntimeError(f"the installed simplon carries no manifest template at {template}; reinstall simplon")
    found["templates/manifest.firnt"] = template.read_bytes()
    return KernelFiles(dict(sorted(found.items())), OUTPUT)


def model_files(root: Path) -> dict[str, bytes]:
    """The product's own model: path below the project -> bytes, sorted. EMPTY IS THE ANSWER "this product has no
    delivery model": one file under `delivery/model/` makes one, a folder left over without any does not. A file that
    is there and cannot be read raises its OSError, so it is never taken for no model."""
    project = root / PROJECT_DIR
    paths = sorted(path.relative_to(project).as_posix() for path in (project / MODEL_DIR).rglob("*.firn"))
    return {path: (project / path).read_bytes() for path in paths}


def stage(root: Path) -> Path:
    """Write the kernel's part into the product's `delivery/`, so an editor resolves the model's names, and return that
    directory. Rebuilt from empty, and ignored by git (`IGNORED`): a committed copy would age behind the kernel."""
    project = root / PROJECT_DIR
    for folder in ("m2", "templates"):
        if (project / folder).exists():
            shutil.rmtree(project / folder)
    for path, content in kernel_files().files.items():
        (project / path).parent.mkdir(parents=True, exist_ok=True)
        (project / path).write_bytes(content)
    (project / ".gitignore").write_text(IGNORED, encoding="utf-8")
    return project
