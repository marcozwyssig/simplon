"""`release:artifact` - publish a declared DIRECTORY to a registry as an OCI artifact.

WHY THIS IS THE KERNEL'S. Three products publish folders: cleon its p2 update site, asbundle its
bundles, and any product that ships a rendered site could. Each was writing the same sequence - zip the
directory, log in, push it under a tag - and each could get it subtly different, which is the argument
`githubpackages` was created with in the first place. The mechanics belong here; what stays the
product's is DATA, and all of it arrives through the manifest's `artifacts:` section.

WHY THE TAG MAY COME FROM EITHER SIDE. Most products know their tag as a constant ("latest", a release
number in the manifest). cleon does not: its version is generated INTO a feature jar by the model and is
only readable after a build, so a manifest key could not hold it. The task therefore takes `--tag`, and
falls back to the section's own `tag:`. A task that only supported the manifest would have excluded the
product that asked for this.

WHAT IT DOES NOT DO: decide the version, name the media type, or know what a p2 repository is. Those are
the product's, and a kernel task guessing any of them would be simplon's layout imposed on everyone.
"""
from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from simplon.manifest import artifactsection, context
from simplon.model import artifactschema
from simplon.adapters import githubpackages
from simplon.kernel import log

#: The manifest section this task reads: a mapping of NAME -> the four things publishing a directory
#: needs. A section rather than flat keys, because a product may publish several.
SECTION = "artifacts"

#: The kind this task reads, or one that refines it (`site`); si#344 B2. Its keys, their shapes and what
#: `release:artifact` needs are the generated schema's.
ENTRY = artifactschema.DirectoryEntry


def _declared(document: Mapping[str, Any], name: str) -> artifactschema.DirectoryEntry:
    ctx = context.current()
    section = (document.get(SECTION) or {})
    if name not in section:
        raise ValueError(
            f"no artifact '{name}' in {ctx.manifest_path.name}'s `{SECTION}:` section; declared are: "
            f"{', '.join(sorted(section)) or '(none)'}")
    return artifactsection.entry(section, name, ENTRY, ctx.manifest_path.name, "release:artifact")


def _to_publish(document: Mapping[str, Any], name: str, tag: str) -> tuple[artifactschema.DirectoryEntry, str]:
    """`release:artifact`'s manifest half, decided with nothing running (si#928): the entry and its tag."""
    spec = _declared(document, name)
    resolved = tag or spec.tag or ""
    if not resolved:
        raise ValueError(
            f"artifact '{name}' has no tag: declare `tag:` in the `{SECTION}:` section for a constant "
            f"one, or pass --tag for a version that is only known after a build")
    return spec, resolved


def publish(name: str = "", tag: str = "") -> int:
    """Publish the artifact `name` declares, under `tag`.

    `name` is normally pinned per command with `with: { name: ... }`, the same shape `test:gate` uses -
    a product with two artefacts declares two commands rather than making the caller remember a string.
    """
    if not name:
        raise ValueError(f"which artifact? pin one with `with: {{ name: ... }}` from the `{SECTION}:` "
                         f"section, or pass --name")
    spec, resolved = _to_publish(context.current().manifest_data(), name, tag)
    root = context.current().root
    # `registry`, `repository`, `media_type` and `path` are there: `release:artifact` NEEDS them, and
    # `artifactsection.entry` refused the entry otherwise (si#344 B2). `or ""` is for the type checker.
    registry, repository = spec.registry or "", spec.repository or ""
    media_type, path = spec.media_type or "", spec.path or ""
    directory = root / path
    if not directory.is_dir():
        raise ValueError(f"nothing to publish: {path} does not exist under the product root. "
                         f"the artifact is built by the product, not by this task")
    reference = githubpackages.reference(registry, repository, resolved)
    # si#443: the login lives as long as this push, not in the runner's own docker config.
    with githubpackages.scoped_credentials():
        githubpackages.login(registry)
        # `archive:` is optional: without it the archive is named after the directory, which is right
        # when that name says what it holds and misleading when it says where it was built.
        githubpackages.push_directory(reference, directory, media_type, archive_name=spec.archive or "")
    log.ok(f"published {reference}")
    return 0
