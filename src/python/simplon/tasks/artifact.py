"""`release:artifact` - publish a declared DIRECTORY to a registry as an OCI artifact.

WHY THIS IS THE KERNEL'S. Three products publish folders: cleon its p2 update site, asbundle its
bundles, and any product that ships a rendered site could. Each was writing the same sequence - zip the
directory, log in, push it under a tag - and each could get it subtly different, which is the argument
`githubpackages` was created with in the first place. The mechanics belong here; what stays the
product's is DATA, and all of it arrives through the manifest's `artifacts:` section.

WHY THE TAG MAY COME FROM EITHER SIDE. Most products know their tag as a constant ("latest", a release
number in the manifest). cleon does not: its version is generated INTO a feature jar by the model and is
only readable after a build, so a manifest key could not hold it. The command therefore takes `--tag`, and
falls back to the section's own `tag:`, or to `tag_from: { file:, key: }` (si#1286), the `KEY=value` line a build
wrote it on. A command that only supported the manifest would have excluded the
product that asked for this.

A MOVING TAG BESIDE THE VERSION (si#1163). `with: { also: [latest] }` names further tags of the same bytes, by
`release:image`'s own mechanism (`image.movable_aliases`, `image.set_aliases`): set on the digest just pushed, read
back, and moved by the newest line only (si#1193). It is what lets a consumer with one fixed `tag:`, such as
`website: include:`, follow a product whose version is only known after its build.

WHAT IT DOES NOT DO: decide the version, name the media type, or know what a p2 repository is. Those are
the product's, and a kernel command guessing any of them would be simplon's layout imposed on everyone.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from simplon.manifest import artifactsection, context
from simplon.model import artifactschema
from simplon.adapters import githubpackages
from simplon.kernel import log
from simplon.tasks import image

#: The manifest section this command reads: a mapping of NAME -> the four things publishing a directory
#: needs. A section rather than flat keys, because a product may publish several.
SECTION = "artifacts"

#: The kind this command reads, or one that refines it (`site`); si#344 B2. Its keys, their shapes and what
#: `release:artifact` needs are the generated schema's.
ENTRY = artifactschema.DirectoryEntry


def _declared(document: Mapping[str, Any], name: str,
              coordinate: str = "release:artifact") -> artifactschema.DirectoryEntry:
    ctx = context.current()
    section = (document.get(SECTION) or {})
    if name not in section:
        raise ValueError(
            f"no artifact '{name}' in {ctx.manifest_path.name}'s `{SECTION}:` section; declared are: "
            f"{', '.join(sorted(section)) or '(none)'}")
    return artifactsection.entry(section, name, ENTRY, ctx.manifest_path.name, coordinate)


def to_publish(document: Mapping[str, Any], name: str, tag: str,
               coordinate: str = "release:artifact") -> tuple[artifactschema.DirectoryEntry, str]:
    """`release:artifact`'s (and, si#1149, `release:library`'s) manifest half, decided with nothing running (si#928): the entry and its tag."""
    spec, ctx = _declared(document, name, coordinate), context.current()
    given = artifactsection.tag_from(spec.tag, spec.tag_from, f"{ctx.manifest_path.name}: '{SECTION}.{name}'")
    resolved = tag or spec.tag or (artifactsection.read_tag(given, ctx.root) if given is not None else "")
    if not resolved:
        raise ValueError(
            f"artifact '{name}' has no tag: declare `tag:` in the `{SECTION}:` section for a constant "
            f"one, or `tag_from: {{ file:, key: }}` or --tag for a version that is only known after a build")
    return spec, resolved


def publish(name: str = "", tag: str = "", also: list[str] | None = None) -> int:
    """Publish the artifact `name` declares, under `tag`.

    `name` is normally pinned per command with `with: { name: ... }`, the same shape `test:suite` uses -
    a product with two artefacts declares two commands rather than making the caller remember a string.

    `also` (si#1163) names further tags set on the digest just pushed, after its read-back: the same bytes, not a
    second push. A tag vX.Y.Z of an older line leaves them where they are (si#1193); any other tag always moves them.
    """
    if not name:
        raise ValueError(f"which artifact? pin one with `with: {{ name: ... }}` from the `{SECTION}:` "
                         f"section, or pass --name")
    spec, resolved = to_publish(context.current().manifest_data(), name, tag)
    root = context.current().root
    # `registry`, `repository`, `media_type` and `path` are there: `release:artifact` NEEDS them, and
    # `artifactsection.entry` refused the entry otherwise (si#344 B2). `or ""` is for the type checker.
    registry, repository = spec.registry or "", spec.repository or ""
    media_type, path = spec.media_type or "", spec.path or ""
    directory = root / path
    if not directory.is_dir():
        raise ValueError(f"nothing to publish: {path} does not exist under the product root. "
                         f"the artifact is built by the product, not by this command")
    aliases = image.movable_aliases("release:artifact", name, resolved, also)
    if aliases is None or not image.aliases_hold("release:artifact", name, resolved, aliases):
        return 1
    reference = githubpackages.reference(registry, repository, resolved)
    if githubpackages.is_github_packages(registry):
        # si#443: the login lives as long as this push, not in the runner's own docker config.
        with githubpackages.scoped_credentials():
            githubpackages.login(registry)
            aliased = _push(reference, directory, media_type, spec, aliases)
    else:
        # si#983: a GITHUB token goes to GITHUB and nowhere else. `registry:` is a manifest key, so any
        # other host would otherwise be handed the run's token; `release:conan` and `release:image` already
        # refuse that. No scope either: it would hide the login the operator stored for that host.
        host = githubpackages.registry_host(registry)
        log.info(f"{host} is not GitHub Packages, so no GitHub token is minted for it - the push uses "
                 f"the credential `oras login {host}` has already stored")
        aliased = _push(reference, directory, media_type, spec, aliases)
    if aliased != 0:
        return aliased
    log.ok(f"published {reference}")
    return 0


def _push(reference: str, directory: Path, media_type: str, spec: artifactschema.DirectoryEntry,
          aliases: Sequence[str]) -> int:
    """The push, then its `also:` tags, inside the caller's credential scope; 1 when a tag could not be set."""
    # `archive:` is optional: without it the archive is named after the directory, which is right when
    # that name says what it holds and misleading when it says where it was built.
    githubpackages.push_directory(reference, directory, media_type, archive_name=spec.archive or "")
    return image.set_aliases(reference, aliases)
