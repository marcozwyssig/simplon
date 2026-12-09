"""`release:pypi` (si#916, Marco 2026-12-08, decisions 1 and 5): the check before a PyPI upload, and its record.

THE BODY UPLOADS NOTHING. PyPI's Trusted Publishing binds the publisher to the workflow file, the GitHub
environment and an OIDC token the run mints, so the upload is the derived promotion job's kernel step that
`uses:` `pypa/gh-action-pypi-publish` after this body, in the environment `pypi`, on a real run only
(`releasepipeline`). What the body does is what must hold before that step and what the jobs after it read:

- EVERY DISTRIBUTION CARRIES THE TAG'S VERSION (si#3). The version is derived from git by setuptools-scm, so
  comparing the tag with it would be a tautology. What is not tautological is whether the derivation saw the
  inputs it needs: a shallow clone, an unclean tree (a `+local` segment) or a tag that is not where the build
  stands all show in ONE place, the file name of what was built, so that is what is read. It cannot catch a
  mistyped version: one number cannot falsify itself.
- ONLY TESTED BYTES (si#938's one rule): every distribution must be what the bound `test:wheel` record ran, by
  path and sha256 (`results.untested`); an sdist no test installed is refused, not uploaded untested.
- THE `published` RECORD, written on a rehearsal too (decision 5), so the hand-off to the jobs that consume it
  (the image push, the Homebrew formula) holds on a dry run. An earlier run's record is removed first, so a
  refused check leaves none behind; a rehearsal's says so (`"rehearsal": true`).
"""
from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from simplon.kernel import log
from simplon.manifest import artifactsection, context
from simplon.manifest import results as results_mod
from simplon.manifest.context import TaskRefused
from simplon.model import artifactschema
from simplon.tasks import release as release_rules

COORDINATE = "release:pypi"
ARTIFACTS = "artifacts"


def release(wheel: str = "", published: str = "", tag: str = "", dry_run: bool = False) -> int:
    """Check that every distribution in the `wheel` directory carries `tag`'s version, and record them in the
    `published` artifact. 0, or 1 after saying why."""
    ctx = context.current()
    document = ctx.manifest_data()
    out = ctx.root / str(_entry(document, published, "published", artifactschema.PublishedEntry).path)
    out.unlink(missing_ok=True)
    directory = ctx.root / str(_entry(document, wheel, "wheel", artifactschema.DirectoryEntry).path)
    try:
        files = _checked(directory, tag)
    except TaskRefused as refused:
        log.error(f"nothing is recorded for PyPI: {refused}")
        return 1
    digests = {path: hashlib.sha256(path.read_bytes()).hexdigest() for path in files}
    if results_mod.refused_untested(
            COORDINATE, [(_reference(path, ctx.root), {f"sha256:{digest}"}) for path, digest in digests.items()],
            "run test:wheel on these distributions with its result bound to `evidence`, then release"):
        return 1
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({
        "version": tag, "rehearsal": bool(dry_run),
        "files": [{"filename": path.name, "sha256": digest} for path, digest in digests.items()]},
        indent=2) + "\n", encoding="utf-8")
    what = ", ".join(path.name for path in files)
    if dry_run:
        log.ok(f"dry run: {what} carry {tag}; recorded in {out.relative_to(ctx.root)}, and nothing goes to PyPI")
    else:
        log.ok(f"{what} carry {tag}; recorded in {out.relative_to(ctx.root)} for the upload that follows")
    return 0


def _checked(directory: Path, tag: str) -> list[Path]:
    """The distributions in `directory`, each carrying `tag`'s version, or a TaskRefused naming what is wrong."""
    if not release_rules.VERSION.fullmatch(tag):
        raise TaskRefused(f"'{tag}' is not a release tag vX.Y.Z; pass the tag the release cut")
    if not directory.is_dir():
        raise TaskRefused(f"{directory} does not exist or is not a directory; build the distributions first")
    files = sorted(path for path in directory.iterdir()
                   if path.is_file() and (path.suffix == ".whl" or path.name.endswith(".tar.gz")))
    if not files:
        raise TaskRefused(f"{directory} holds no wheel and no sdist, so there is nothing to publish")
    version = tag[1:]
    wrong = [f"{path.name} is {found!r}" for path in files for found in (version_of(path),) if found != version]
    if wrong:
        raise TaskRefused(
            f"tag {tag} was built as another version ({'; '.join(wrong)}, not {version!r}). The version is "
            f"derived from git by setuptools-scm, so a mismatch means the derivation saw something other than a "
            f"clean checkout standing exactly on the tag: a shallow clone (fetch-depth), an unclean working tree "
            f"(a '+local' segment), or a tag that does not point at this commit")
    return files


def _reference(path: Path, root: Path) -> str:
    """The name `test:wheel` records a distribution under: its path in the checkout."""
    return path.relative_to(root).as_posix() if path.is_relative_to(root) else str(path)


def version_of(path: Path) -> str:
    """The version a distribution's file name carries: `<name>-<version>-...whl` or `<name>-<version>.tar.gz`."""
    if path.suffix == ".whl":
        parts = path.name.split("-")
        return parts[1] if len(parts) >= 5 else ""
    stem = path.name[:-len(".tar.gz")]
    return stem.rsplit("-", 1)[1] if "-" in stem else ""


def _entry(document: Mapping[str, Any], name: str, param: str,
           wanted: type[artifactsection.Entry]) -> artifactsection.Entry:
    """The `artifacts:` entry the port binding `param` names, validated as `wanted`'s kind. Handed the
    DOCUMENT, so the refusal census walks it (si#928)."""
    if not name:
        raise TaskRefused(f"which artifact? bind `{param}` with `consumes:` or `produces:` from the "
                          f"`{ARTIFACTS}:` section, or pass --{param}")
    ctx = context.current()
    section = document.get(ARTIFACTS) or {}
    if name not in section:
        raise TaskRefused(f"no artifact '{name}' in {ctx.manifest_path.name}'s `{ARTIFACTS}:` section; "
                          f"declared are: {', '.join(sorted(section)) or '(none)'}")
    return artifactsection.entry(section, name, wanted, ctx.manifest_path.name, COORDINATE, param=param)
