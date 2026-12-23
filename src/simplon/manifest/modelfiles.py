"""The firn project a product's manifest is made of: the product's model, and what the kernel adds (si#1219).

STAND-IN of si#1333 with the agreed interface; the module of si#1219 replaces it. Until then a product on a
firn model is refused, by name.
"""
from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import NamedTuple

#: The firn project below a product's root, and the folder of its model in it.
PROJECT_DIR = "delivery"
MODEL_DIR = "model"


class KernelFiles(NamedTuple):
    files: Mapping[str, bytes]
    output: str


def kernel_files() -> KernelFiles:
    """The files by their path relative to the project, and the path of the manifest firn writes."""
    raise RuntimeError("this kernel carries no metamodel and no template for a product's model yet")


def model_files(root: Path) -> dict[str, bytes]:
    """The product's own model, `model/<...>.firn` below the project -> bytes, sorted; empty when it has none."""
    project = root / PROJECT_DIR
    return {name: (project / name).read_bytes()
            for name in sorted(path.relative_to(project).as_posix()
                               for path in (project / MODEL_DIR).rglob("*.firn"))}
