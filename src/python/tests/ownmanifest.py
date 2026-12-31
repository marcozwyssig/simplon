"""simplon's own manifest, for every test that asks about this repository's pipeline (si#1345).

It is a firn model, so its text exists only after a start of the kernel. The product context gives it here the way a
command gets it: from the run that started the suite (`./simplon.sh test simplon`), or from firn, once.

AT IMPORT, so once per session and before any test: a test that replaces `docker`, `run` or `PATH` and is the first
to ask would otherwise run firn through its own stand-in, and be green or red by its neighbours.

A test about the YAML form, which products still write, does not belong here: it has a text of its own, or `FROZEN`.
"""
from __future__ import annotations

import yaml

from conftest import FIXTURES, ROOT
from simplon.manifest import catalogue, context
from simplon.manifest.load import Manifest, load
from simplon.tasks.migratewords import swap

PRODUCT = "simplon"
_MODEL = context.model_path(PRODUCT, ROOT)
if _MODEL is None:
    raise RuntimeError(f"{PRODUCT} has no firn model below {ROOT}")

#: The file a person edits, and a generated file names.
PATH = _MODEL
#: simplon's identity, without registering it: which product is current stays each test's own business.
CONTEXT = context.ProductContext(PRODUCT, ROOT, PATH)
#: The manifest as YAML text.
TEXT = CONTEXT.manifest_text()

#: The last YAML simplon was written in, as it stood at v0.80.0: the largest manifest with comments the migration has
#: carried, in the words of si#1422. Not simplon's manifest any more, and not to be refreshed.
FROZEN = swap((FIXTURES / "simplon-v0.80.0.yaml").read_text(encoding="utf-8")).text
#: The image every start of simplon runs, which its derived workflows fetch before the first one.
START_IMAGE = CONTEXT.start_image()


def document() -> dict:
    """The raw manifest, a fresh copy on every call: some tests edit it."""
    return yaml.safe_load(TEXT)


def loaded() -> Manifest:
    """The manifest as the CLI assembles it, against the real catalogue."""
    return load(TEXT, catalogue=catalogue.load(), manifest_path=str(PATH))
