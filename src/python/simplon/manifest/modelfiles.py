"""The firn project a product's manifest is generated from: the product's model, and what the kernel adds (si#1219).

A product keeps `src/firn/delivery/**/*.firn` (si#1365): the M2 and the template that writes the YAML are the
kernel's and ship in the wheel. `kernel_files` returns them and `model_files` the product's own, both by their path
below the root of the project a start puts together, which mirrors the checkout, so firn's messages name the files a
person edits. Bytes and paths, no file written: who starts firn decides where they go (`simplon.adapters.modelstart`).

THE EDITOR NEEDS A SECOND PROJECT. firn's language server finds a file's project as the nearest `firn.toml` above
it, and a project may not read a model folder outside its own (E104), through a link neither. So no project below
`build/` can hold the model: with v0.27.1 every such one gave an editor that resolves nothing and says nothing (measured
2026-12-25). What may lie elsewhere is a dependency. Hence `EDITOR_PROJECT`, a file that never changes and is committed
beside the model, and `stage`, which puts the M2 it depends on below `build/`.

NO TIMESTAMP, NO PRODUCT NAME, NO KERNEL VERSION in any of them, so one kernel hands out the same bytes on every run and
a digest over them is a cache key.
"""
from __future__ import annotations

import os
import tempfile
from collections.abc import Mapping
from importlib.resources import files
from importlib.resources.abc import Traversable
from pathlib import Path
from typing import NamedTuple

from simplon.model import layouttemplate

#: The folder of a product's delivery model, below its root: `src/<technology>/<project>`, and a firn project of its
#: own. No reachable product has a folder of that name (measured 2026-12-25).
PROJECT_DIR = layouttemplate.PLACES["delivery"]
#: Where it was until 0.85.0. Read by nothing but the refusals that name the new place.
OLD_PROJECT_DIR = "delivery"
OLD_MODEL_DIR = f"{OLD_PROJECT_DIR}/model"
#: Where `stage` puts the M2 for the editor. `build/` and not the product's `output:`, because `EDITOR_PROJECT` names
#: the place and a model that is wrong gives no manifest to read `output:` from. It ignores itself in git.
STAGED = "build/firn/delivery"
#: The manifest firn writes, below the project.
OUTPUT = "out/manifest.yaml"
#: The packages of the M2 a product's model names (measured over the export of simplon's manifest, si#522), and
#: `layout`, the directory template a blueprint reads (si#1366).
M2_PACKAGES = ("catalogue", "layout", "manifest", "pipeline", "vocabulary")
#: The staged M2 project's `name`, and so the dependency's key: firn refuses a key that is not the dependency's own
#: name (E183, si#565).
M2_PROJECT = "simplon-m2"

_PROJECT = f'''name = "delivery"
model = ["{PROJECT_DIR}"]
templates = ["templates"]

[dependencies]
{M2_PROJECT} = {{ path = "m2" }}

[target.manifest]
path = "out"
templates = ["Manifest"]
'''
_M2_PROJECT = f'name = "{M2_PROJECT}"\nversion = "0"\nmodel = ["model"]\n'

#: `firn.toml` beside a product's model, for its editor and for `firn fmt` or `validate` by hand. No start reads it. No
#: target, so nothing can be generated from it; `support model migrate` writes it.
EDITOR_PROJECT = f'''# The delivery model as a firn project, for firn's editor. The kernel does not read this file.
# The metamodel is the kernel's: every start of a command puts it below build/.
name = "delivery"
model = ["."]
templates = []

[dependencies]
{M2_PROJECT} = {{ path = "../../../{STAGED}/m2" }}
'''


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
    checkout = Path(str(files("simplon"))).parents[1] / "firn" / "model" / "simplon"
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
    """The product's own model: path below `root` -> bytes, sorted. EMPTY IS THE ANSWER "this product has no
    delivery model": one file below `src/firn/delivery/` makes one, a folder left over without any does not. A file
    that is there and cannot be read raises its OSError, so it is never taken for no model."""
    paths = sorted(path.relative_to(root).as_posix() for path in (root / PROJECT_DIR).rglob("*.firn"))
    return {path: (root / path).read_bytes() for path in paths}


def stage(root: Path) -> None:
    """Put the M2 the product's `EDITOR_PROJECT` depends on below `build/`, so an editor resolves the model's names.

    Every start calls it, so it writes only what differs, each file whole: two starts at once and an editor that is
    reading find no half file. A `.firn` file of an earlier kernel goes, because firn would read it with the rest."""
    staged = root / STAGED
    wanted = {path: content for path, content in kernel_files().files.items() if path.startswith("m2/")}
    wanted[".gitignore"] = b"*\n"
    for path, content in wanted.items():
        target = staged / path
        if target.is_file() and target.read_bytes() == content:
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        handle, name = tempfile.mkstemp(prefix=f"{target.name}.", suffix=".tmp", dir=target.parent)
        try:
            with os.fdopen(handle, "wb") as stream:
                stream.write(content)
            os.chmod(name, 0o644)
            os.replace(name, target)
        except OSError:
            Path(name).unlink(missing_ok=True)
            raise
    for found in staged.rglob("*.firn"):
        if found.relative_to(staged).as_posix() not in wanted:
            found.unlink(missing_ok=True)
