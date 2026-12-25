"""`test:directory` (si#1195, Marco 2026-12-14): the evidence a directory or built site gets before
`release:github-attach` attaches it.

Rule 6 asks for a test result about every artifact a release publishes, and `test:file` runs a bare executable,
which a site is not. This is the check that fits a tree: the directory holds at least one file, and a `site`
holds `index.html` at its root, so an empty or half-built site is red here and nothing is attached.

THE RECORD is the one every evidence reader takes (`results`): an integer `verdict`, 0 for green, and one run
naming the directory by its path in the checkout and the `sha256:` digest of the reproducible tar.gz it packs to
(`simplon.adapters.treearchive`). The attach packs the tree again and holds that digest against this one
(`results.untested`), so a file changed, added or removed after the test is refused there. Written red too, so a
red run says why. An earlier run's record is removed first, so a refused setup leaves none.
"""
from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from simplon.adapters import treearchive
from simplon.kernel import log, secrets
from simplon.manifest import artifactsection, context, outputs
from simplon.manifest import results as results_mod
from simplon.manifest.context import TaskRefused
from simplon.model import artifactschema

COORDINATE = "test:directory"
ARTIFACTS = "artifacts"
#: What a browser opens first in a site read from disk or served from a directory.
INDEX = "index.html"


def check(directory: str = "", results: str = "") -> int:
    """Check the `directory` artifact and write the verdict to `results`: 0 when it holds a file (for a `site`,
    an `index.html` at its root) and packs to an archive."""
    ctx = context.current()
    record = results_mod.path_of(results) if results else None
    if record is not None:
        record.unlink(missing_ok=True)
    entry = _entry(ctx.manifest_data(), directory)
    relative = str(entry.path)
    tree = ctx.root / relative
    digest, why = "", _problem(tree, relative, artifactsection.is_a(entry.kind, "site"))
    if not why:
        scratch = outputs.root() / "test-directory" / f"{directory}.tar.gz"
        try:
            digest = "sha256:" + treearchive.pack(tree, scratch)
        except (treearchive.NotPackable, OSError) as unpacked:
            why = f"it could not be packed: {unpacked}"
        finally:
            scratch.unlink(missing_ok=True)
    verdict = 1 if why else 0
    if record is not None:
        record.parent.mkdir(parents=True, exist_ok=True)
        # Redacted: `problem` can carry an OS error's text, which no rule keeps free of a secret.
        record.write_text(secrets.redact(json.dumps({
            "directory": relative, "verdict": verdict,
            "runs": [{"reference": relative, "id": digest, "verdict": verdict, "problem": why}]}, indent=2) + "\n"),
            encoding="utf-8")
    if verdict == 0:
        log.ok(f"{relative} holds what it should and packs to {digest}")
    else:
        log.error(f"{relative}: {why}")
    return verdict


def _problem(tree: Path, relative: str, site: bool) -> str:
    """Why the tree is no evidence-worthy directory, or "" when it is."""
    if not tree.is_dir():
        return "there is no directory there: run the command that produces it first"
    if not any(path.is_file() and not path.is_symlink() for path in treearchive.members(tree)):
        return "it holds no file, so an archive of it would attach nothing"
    if site and not (tree / INDEX).is_file():
        return (f"it is a `site` and has no {INDEX} at its root, so a reader who unpacks it has no page to open "
                f"(a site built into a subdirectory of {relative}?)")
    return ""


def _entry(document: Mapping[str, Any], name: str) -> artifactschema.DirectoryEntry:
    """The `artifacts:` entry the `directory` port names, validated as a `directory` or a kind refining it. Handed
    the DOCUMENT, so the refusal census walks it (si#928)."""
    if not name:
        raise TaskRefused(f"which artifact? bind `directory` with `consumes:` from the `{ARTIFACTS}:` section, or "
                          f"pass --directory")
    ctx = context.current()
    section = document.get(ARTIFACTS) or {}
    if name not in section:
        raise TaskRefused(f"no artifact '{name}' in {ctx.manifest_path.name}'s `{ARTIFACTS}:` section; "
                          f"declared are: {', '.join(sorted(section)) or '(none)'}")
    return artifactsection.entry(section, name, artifactschema.DirectoryEntry, ctx.manifest_path.name, COORDINATE,
                                 param="directory")
