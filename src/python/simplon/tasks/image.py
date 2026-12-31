"""`build:image` and `release:image` - build a product's CONTAINER image and publish it (#31).

WHY THIS IS THE KERNEL'S, AND WHY IT IS NOT `release:artifact`. `simplon.tasks.artifact` publishes a
DIRECTORY as an OCI artifact and its own head states why it is not this: "a container image carries a
filesystem for one platform". That remains true and this is its missing neighbour, not its replacement.
What made it the kernel's is the same argument as everywhere else here: `docker build` with a
`-f`/`-t`/`--build-arg`/context line, `docker login`, `docker push` and a check that the push landed are
the same six commands in every product, and every product that wrote them itself got the last one wrong.
What stays the product's is DATA - which registry, which package, which Dockerfile, which context
directory, which extra build arguments, which tag - and all of it arrives through an `artifacts:` entry of
`kind: image`. A kernel default for any of them would be simplon's own directory layout imposed on
every other product.

A MISSING DOCKER IS A FAILURE HERE, AND THAT IS THE OPPOSITE OF `tasks/site.py`. The site build
deliberately does NOT call `docker.ensure_docker()`, and says why: "that gate is right for a step whose
output is the point, and wrong here" - a machine that runs the loop is not always the one that publishes
the page, so a tool that was never installed cannot be the reason a run goes red. Both halves of that
sentence apply in reverse to these two commands. The output IS the point: `build:image` exists solely to
produce an image and `release:image` solely to put it into a registry, so a host without docker has not
"skipped an optional render", it has failed to do the only thing it was asked. The gate that DIES is
therefore the right one here, and the asymmetry is a decision rather than an oversight in one of the two.

WHERE VERSION AND REVISION COME FROM. The kernel derives both from git itself and passes them on every
build, local and in Actions alike, so the image that survives is the one that carries its provenance -
the defect #31 describes is a local build without `--build-arg` and a CI build with one, which stamps
only the image that gets thrown away.

NOT from setuptools-scm, although this repository has it: `simplon._version` is SIMPLON's release number,
read out of the installed kernel wheel, and stamping it into a product's image would label agile-cockpit
with the version of its build tool. A product has its own version, and the place it keeps it is its own
git checkout - `simplon.manifest.context.current().root`, never this package's `__file__`. The derivation is the
same one setuptools-scm performs (`git describe`), pointed at the product instead of at the kernel.

    VERSION  = git describe --tags --always --dirty   (a release tag when there is one; else the short
                                                       commit, which is what a shallow CI clone leaves)
    REVISION = git rev-parse HEAD                     (the full sha - the OCI convention, and the one
                                                       thing that is identical in both environments)

A `--tag` that is a release version (`vX.Y.Z`) replaces the described VERSION with itself (si#1125,
`stamped`): a release chain builds and pushes before it cuts the tag, so `describe` still names the
release before, and the image would carry that number under the new one's reference.

Both are DEFAULTS, not overrides: a product that declares `VERSION` in its own `build_args:` means it,
and a kernel that silently discarded a manifest statement would be worse than one that does not derive
anything. A tree that is not a git checkout at all (an exported tarball) gets neither argument and a
warning, rather than the literal string "unknown" presented as if it had been derived - the Dockerfile's
own `ARG VERSION=dev` default is the product's considered answer for that case, and overriding it with a
kernel placeholder would replace a real statement with an invented one.

A Dockerfile that declares neither ARG ignores both, at no cost: measured, `docker build --build-arg
VERSION=1.2.3 --build-arg REVISION=abc` against a Dockerfile with no `ARG` lines exits 0.

THE THIRD DERIVED SET: `SYSTEM_PACKAGES_<MANAGER>` (si#935). The product's `system_packages:` section
becomes one build argument per declared manager (`SYSTEM_PACKAGES_APT`, `_APK`, `_BREW`), its entries
joined by single spaces, passed on every build exactly as VERSION and REVISION are and through the same
derivation (`derived_arguments`); a `build_args:` entry of the same name wins, and a manager the section
does not declare gets no argument at all. The same silence is a hazard here, not a convenience: measured
(Debian 13, docker 29.10.1, 2026-12-02), an argument the Dockerfile does not declare arrives empty, rc 0,
with no warning, and `apt-get install -y` with no package exits 0 - so a Dockerfile that forgot its `ARG`
line would build green without the packages. That is why the documented line carries the guard
`${SYSTEM_PACKAGES_APT:?declared in system_packages.apt}`; the guard is the Dockerfile's, and the kernel
never looks inside a Dockerfile.

THE PUSH IS READ BACK, WHICH IS THE WHOLE POINT (#31 acceptance 3). This project has twice shipped a step
that reported rc 0 and left nothing behind: `allure.render_report` did it for two releases, and hugo
still exits 0 on an empty content tree - `tasks/site.py` wipes its destination and looks for a home page
for exactly that reason. A `docker push` whose result nobody reads is the same defect wearing a registry
for a costume, so `release:image` asks the REGISTRY whether the tag is there before it says OK.

THE REGISTRY, AND NOTHING THAT KEEPS A COPY. The read-back is worth exactly as much as its inability to
answer from local state, and that is a harder requirement than it looks. Three clients were measured
against a local `registry:2`, and two of them fail it:

  - `docker image inspect` - answers about the daemon, so it says yes for the image that never left the
    machine. The failure being guarded against, obviously excluded;
  - `docker manifest inspect` - reads `~/.docker/manifests/` FIRST and answers out of it. Measured:
    after `docker manifest create localhost:5555/probe:cached ...`, `docker manifest inspect` returned
    rc 0 for `:cached` while the registry's own tag list held only `t1`. FALSE GREEN, and not a curiosity
    - hand-rolled multi-arch publishing is `docker manifest create` + `docker manifest push`, so a failed
    push leaves precisely that entry behind for the next release to read as proof. It also reports `no
    such manifest` for a tag that IS there when the registry speaks plain HTTP and `--insecure` is not
    passed, in the same words it uses for real absence. Wrong in both directions, excluded;
  - `docker buildx imagetools inspect` - correct in every case measured, including the cached one. But it
    is a PLUGIN: the static CLI `simplon.adapters.docker` can bootstrap onto a bare runner does not carry it, so on
    the very host the bootstrap exists for there would have to be a fallback - and a rarely-walked
    fallback with different semantics from the main path is exactly how the false green above got in.

So the probe is `oras manifest fetch --descriptor <ref>`, and it is the ONLY probe. oras talks to the
registry over HTTP(S) and keeps no local manifest store at all, so it cannot answer from a cache the way
`docker manifest inspect` does; it needs no daemon and no plugin; and it is the one tool this kernel
PROVIDES rather than hopes for (`simplon.adapters.oras.ensure_oras`, `support:install`), so there is no host where
the check is merely optimistic. Measured: rc 0 for a tag that is there, rc 1 with `not found` for one
that is not, and rc 1 for the very `:cached` entry `docker manifest inspect` called present.

One probe rather than a chain, deliberately. A fallback means the answer depends on which host asked,
and "the answer depends on the host" is the whole shape of this defect.

Credentials for the probe come from the push's own login: measured, oras 1.3.4 reads `~/.docker/config.json`,
so a `docker login` is enough and no second authentication step exists to drift.

A probe that cannot answer goes RED, and the message names both readings ("not stored" / "could not be
asked"). Parsing the client's wording to separate them would be reading formatted text for a decision -
the mistake `tasks/cliref.py` is written to avoid - and here the two readings mean the same thing anyway:
an unverified push is not a publish.

WHAT THIS DOES NOT REUSE, AND WHY IT IS NOT AN OVERSIGHT. `simplon.adapters.imagenames` already holds `image_ref`,
`registry_prefix` and `require_registry`, and this module uses none of them. They are the netctl-extracted
shape, where a registry arrives from an `IMAGE_REGISTRY` environment variable that may be unset and the
refusal is a `log.die` at the point of use. Here the registry is a REQUIRED manifest key, so the same
refusal has to happen at declaration time and as a `ValueError` like every other manifest fault in this
file - a `log.die` inside `declared()` would exit the process out of a validator. `require_registry` is
cited above for the failure it records, which is the argument for making the key required; the code path
is genuinely a different one.
"""
from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import tomllib
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from contextlib import contextmanager
import dataclasses
from dataclasses import dataclass, field
from pathlib import Path
from time import monotonic, sleep
from typing import Any

from simplon.manifest import artifactsection, context, outputs, ports
from simplon.model import artifactschema
from simplon.model.work import Task
from simplon.manifest import results as results_mod
from simplon.adapters import docker, github, githubpackages, hostpath, labinstance, nexusclient, pins, systempackages
from simplon.kernel import limits, log, secrets
from simplon.tasks import gitops, packageserver, release as release_task, testrun, toolchain
from simplon.adapters.labhost import BINFMT_IMAGE
from simplon.manifest.layout import validate_relative_dir
from simplon.kernel.run import Result, run, run_stream, stream

#: The manifest section this module reads (si#344 B2: `images:` folded into it). An entry is an image when
#: its `kind:` is `image` or a kind that refines it; a product may build more than one.
SECTION = "artifacts"

#: The generated model of the kind this module reads. `test_generated_schema.py` holds it to the model's
#: `build:image`, `test:image` and `release:image` readers.
ENTRY = artifactschema.ImageEntry

#: The two build arguments the kernel derives and passes itself. Spelled as the OCI label pair a
#: Dockerfile writes them into (`org.opencontainers.image.version` / `.revision`), which is the naming
#: agile-cockpit's Dockerfile already uses and the only reason these two names rather than any others.
VERSION_ARG = "VERSION"
REVISION_ARG = "REVISION"
#: si#675: how the tree was that the image is built from, `TREE_CLEAN` or `TREE_DIRTY`. REVISION names the commit whatever
#: was changed on top of it. Handed only to a Dockerfile that asks for it (`_asks_for`), so no other build changes.
TREE_ARG = "SOURCE_TREE"
TREE_CLEAN, TREE_DIRTY = "clean", "dirty"
#: What such a Dockerfile is handed when git did not say: its own default would speak for a tree nobody asked about.
TREE_UNKNOWN = "unknown"


@dataclass(frozen=True)
class Image:
    """The image data a product's manifest declares: where it is published (registry + repository), what
    is built (dockerfile + context, both relative to the product root), plus optional extra build
    arguments and a constant tag."""

    registry: str
    repository: str
    dockerfile: str
    context: str
    build_args: dict[str, str] = field(default_factory=dict)
    tag: str = ""
    #: si#1286. Where a build writes the tag, `tag_from:`, beside no `tag:`; read when a tag is asked for.
    tag_from: artifactsection.TagFrom | None = None
    #: si#347. Empty is the single-platform image this module always built, with the argv it always had.
    platforms: tuple[str, ...] = ()
    #: si#347. The declared images this one is built FROM, as (name, image) pairs in declaration order,
    #: each already validated - including its own contexts, so a cycle never reaches a build.
    contexts: tuple[tuple[str, "Image"], ...] = ()
    #: si#343. The declared `kind: file` entries `contexts:` names, as (name, path under the product root)
    #: pairs: each is passed as `--build-context <name>=<the file's directory>`, so the Dockerfile reads the
    #: file from there and never downloads it.
    files: tuple[tuple[str, str], ...] = ()
    #: si#664. The declared `build_contexts:`, as (name, directory under the product root) pairs: each is
    #: passed as `--build-context <name>=<the directory>` - biz-cockpit hands its frontend the backend's
    #: published contract this way.
    directories: tuple[tuple[str, str], ...] = ()
    #: si#935. The `SYSTEM_PACKAGES_<MANAGER>` build arguments the product's `system_packages:` section
    #: derives, one per declared manager. Set by `declared` alone: an image read as a context of another
    #: carries none of its own, and its bake target gets them from the top image's `derived_arguments`.
    system_packages: dict[str, str] = field(default_factory=dict)
    #: si#1127. `private` or `public`: what `release:image` holds the ghcr.io package's visibility to after the
    #: push. Empty: reported, not judged.
    visibility: str = ""
    #: si#1056. A further name `build:image` tags the image with on this machine, never pushed. With no registry and
    #: no repository beside it the image's only name (`local_only`).
    local: str = ""
    #: si#1360. The names of the secrets this image's build mounts, each read from the variable of its name.
    secrets: tuple[str, ...] = ()

    @property
    def local_only(self) -> bool:
        """Built and run under `local:` alone, with nowhere to push it (si#1056)."""
        return bool(self.local) and not self.registry


def _for_a_local_image(coordinate: str) -> bool:
    """si#1056: whether the command is one an image with only a `local:` name is for: its build and its two tests.
    `release:image` has nowhere to push it."""
    return coordinate == "build:image" or coordinate.startswith("test:image")


#: si#1127: the one registry whose packages have a linked repository and a visibility to ask about.
GHCR = "ghcr.io"
#: The values GitHub's packages API answers for `visibility`, and so the only ones a declaration can be held to.
VISIBILITIES = ("private", "public")


def _image_names(section: Mapping) -> list[str]:
    """The entries of `section` this module reads: `kind: image`, or a kind that refines it."""
    return sorted(str(name) for name, body in section.items()
                  if isinstance(body, Mapping)
                  and artifactsection.accepts(artifactschema.REFINES, ENTRY.KIND, str(body.get("kind", ""))))


def _inside_the_product(value: str, key: str, where: str) -> str:
    """A manifest path that must stay UNDER the product root, normalised - with '.' allowed, because the
    build context normally IS the product root.

    The rule and its reasoning are `layout.validate_relative_dir`'s, shared rather than restated: an
    absolute or climbing value would land outside the tree the manifest is talking about, and here that
    means handing docker a build context somewhere else on the disk - `context: /` would stream the whole
    filesystem to the daemon. The one relaxation is the bare '.', which that validator refuses because
    its other callers scaffold into the path or hand it to `rmtree`; naming the product root is a normal
    and unambiguous thing for a build context to do, and it resolves to the root and nowhere else.
    """
    if value.strip() in (".", "./"):
        return "."
    return validate_relative_dir(
        value, f"{where}: '{key}'",
        "give a plain relative path under the product root, e.g. 'Dockerfile', 'docker/app.Dockerfile' "
        "or '.' for the root itself",
        inside="the product root")


#: `<os>/<arch>[/<variant>]`, lower case - the spelling buildx accepts and an OCI index records. Checked at
#: the declaration because buildx's own answer to `linux-arm64` arrives after the context has been sent.
_PLATFORM = re.compile(r"[a-z0-9]+/[a-z0-9_]+(?:/[a-z0-9]+)?\Z")

#: What a buildx bake target may be called. An image name becomes one the moment it is built with
#: `platforms:` or named as a context, and bake refuses anything else - after the build has started.
_BAKE_TARGET = re.compile(r"[A-Za-z0-9_-]+\Z")


def _platforms(declared: tuple[str, ...], where: str) -> tuple[str, ...]:
    """The declared `platforms:`, in order, each one buildx's `<os>/<arch>[/<variant>]`.

    THE SHAPE IS THE SCHEMA'S since si#344 B2: a LIST and never a string (`linux/amd64,linux/arm64` is
    buildx's CLI spelling, and accepting it would make two ways to say one thing), stripped and
    deduplicated - a platform listed twice is a restatement, and an empty list reads as no key. What is
    left here is what only buildx knows: whether each string names a platform. Checked at the declaration
    because buildx's own answer arrives after the context has been sent.
    """
    for entry in declared:
        if not _PLATFORM.match(entry):
            raise ValueError(f"{where}: platform {entry!r} is not '<os>/<arch>[/<variant>]', "
                             f"e.g. linux/arm64 or linux/arm/v7")
    return declared


def _visibility(value: str, registry: str, where: str) -> str:
    """The declared `visibility:` (si#1127), "" when there is none.

    Refused when it names a visibility GitHub's packages API never answers (it answers `private` or `public`,
    measured 2026-12-14), and on a registry that is not ghcr.io: there is no package there to ask, so the
    declaration would stand unheld with no word said."""
    if not value:
        return ""
    if value not in VISIBILITIES:
        raise ValueError(f"{where}: `visibility: {value}` is not private or public, the two visibilities GitHub "
                         f"answers for a ghcr.io package")
    if githubpackages.registry_host(registry) != GHCR:
        raise ValueError(f"{where}: `visibility: {value}` can be held only on {GHCR}, and the registry is "
                         f"{registry} - there is no package there whose visibility could be asked; drop the key")
    return value


def _bake_name(name: str, where: str) -> str:
    """`name`, when it can be a buildx bake target - which an image becomes once it has `platforms:` or is
    another image's context."""
    if not _BAKE_TARGET.match(name):
        raise ValueError(f"{where}: the image name '{name}' cannot name a buildx bake target, which it "
                         f"becomes with `platforms:` or as a context - rename the entry using letters, "
                         f"digits, '-' and '_' only")
    return name


def _is_file(section: Mapping, name: str) -> bool:
    """Whether the entry `name` is a `kind: file` (si#343) - or of a kind that refines it."""
    body = section.get(name)
    return isinstance(body, Mapping) and artifactsection.accepts(
        artifactschema.REFINES, artifactschema.FileEntry.KIND, str(body.get("kind", "")))


def _file_contexts(section: Mapping, declared: tuple[str, ...], where: str) -> tuple[tuple[str, str], ...]:
    """The `kind: file` entries among `contexts:` (si#343), each with its `path:`.

    The context is the file's DIRECTORY, under the entry's name, so the path is written once - in the entry -
    and a Dockerfile names the file by its own name inside that context. The entry's keys and shapes were
    checked at load; what is left is the one key a build needs of it."""
    out: list[tuple[str, str]] = []
    for dep in (d for d in declared if _is_file(section, d)):
        _bake_name(dep, where)
        path = section[dep].get("path")
        if not isinstance(path, str) or not path.strip():
            raise ValueError(f"{where}: context '{dep}' is a `file` and declares no `path:` - the build is handed "
                             f"the directory the file lies in, so name where it lies")
        out.append((dep, validate_relative_dir(path, f"{where}: context '{dep}' path",
                                               "give the file's path under the product root",
                                               inside="the product root")))
    return tuple(out)


def _directory_contexts(declared: Mapping[str, str], contexts: tuple[str, ...],
                        where: str) -> tuple[tuple[str, str], ...]:
    """The `build_contexts:` (si#664), each a directory under the product root - '.' included, as for
    `context:`.

    A name `contexts:` already supplies is refused: both would reach the build under one name, and one of
    them would be dropped with no word said - the defect this key itself had until si#664."""
    out: list[tuple[str, str]] = []
    for name, path in declared.items():
        if name in contexts:
            raise ValueError(f"{where}: '{name}' is named by both `contexts:` and `build_contexts:` - the build "
                             f"takes one context per name, so rename one of the two")
        out.append((name, _inside_the_product(path, f"build_contexts.{name}", where)))
    return tuple(out)


def _contexts(section: Mapping, declared: tuple[str, ...], chain: tuple[str, ...], where: str,
              source: str, coordinate: str) -> tuple[tuple[str, Image], ...]:
    """The declared images `body` is built FROM, each validated as an image in its own right.

    A LIST OF NAMES, NOT A MAP OF REFERENCES (si#347), and that is the design decision of this key. A
    Dockerfile's `FROM ghcr.io/owner/toolchain:25` has to meet the image that supplies it under that exact
    string, and the string already exists in this section: it is the dependency's own registry,
    repository and tag. A map from a typed reference to an image name would be a second place to keep
    those three values, and the first time the toolchain's tag moves the two would disagree in a way that
    no build reports - buildx would simply pull whatever the registry holds under the stale name. So the
    name is derived (`context_name`), under the tag the dependency would be built under anyway: its
    constant `tag:`, which is firn's case, or else the derived VERSION, which a Dockerfile can name with
    a global `ARG VERSION` before its FROM.

    Its SHAPE - a list of names, stripped and deduplicated - is the schema's (si#344 B2).
    """
    out: list[tuple[str, Image]] = []
    for dep in (d for d in declared if not _is_file(section, d)):
        if dep in chain:
            raise ValueError(f"{where}: contexts form a cycle: {' -> '.join((*chain, dep))} - an image "
                             f"cannot be built from itself")
        if dep not in section:
            raise ValueError(f"{where}: context '{dep}' is not an image in the '{SECTION}:' section; "
                             f"declared are: {', '.join(_image_names(section)) or '(none)'}")
        _bake_name(dep, where)
        out.append((dep, declared_image(section, dep, source, chain, coordinate)))
    return tuple(out)


def declared(data: Mapping[str, object], name: str, source: str = "manifest",
             coordinate: str = "build:image") -> Image:
    """The image `name` declares, validated LOUDLY.

    The four required keys are required to BE declared rather than defaulted, for the reason every
    catalogue command states: each is a statement about a product's own tree or its own publishing target,
    and a kernel that assumed `Dockerfile` at the root would build the wrong thing - or nothing - for the
    next product. `registry` is required of every image a release may push, deliberately: the reference a
    build tags is the reference a release pushes, and an unqualified one is what docker resolves against
    Docker Hub (`simplon.adapters.imagenames.require_registry` records that failure in full). Building under one name
    and publishing under another is how an image gets pushed somewhere nobody meant. An image that never leaves the
    machine says so with `local:` and neither registry key (si#1056), and `release:image` refuses it.

    `coordinate` is the catalogue command asking - its NEEDS apply; a product's own call keeps `build:image`'s,
    the four keys it was always held to.
    """
    section, blame, _ = context.section(data, SECTION)
    if blame:
        raise ValueError(f"{source}: the '{SECTION}' section is missing or is not a mapping - declare "
                         f"the registry, the repository, the Dockerfile and the build context of every "
                         f"image this product builds, as an entry of `kind: image`")
    if name not in section:
        raise ValueError(f"{source}: no image '{name}' in the '{SECTION}:' section; declared are: "
                         f"{', '.join(_image_names(section)) or '(none)'}")
    packages = systempackages.build_arguments(systempackages.declared(data, source))
    return dataclasses.replace(declared_image(section, name, source, (), coordinate), system_packages=packages)


def declared_image(section: Mapping, name: str, source: str, chain: tuple[str, ...],
                   coordinate: str = "build:image") -> Image:
    """One entry of the section, validated - `declared`'s body, split out so a context is validated by the
    very same reading as the image that names it (si#347). `chain` is the path of names that led here.

    The entry's kind, every key's shape and the four keys `coordinate` NEEDS are `artifactsection.entry`'s
    (si#344 B2); what is left here is what only a BUILD can judge: two paths that stay under the product root,
    platforms buildx can name, contexts that form no cycle. `or ""` is for the type checker - the needs are
    there."""
    # si#1056: an entry with `local:` and neither registry key never leaves the machine, so building and running it
    # needs neither, nor does an image built from it (`chain`), whatever is done with that one.
    body = section[name]
    local = (isinstance(body, Mapping) and bool(body.get("local")) and "registry" not in body
             and "repository" not in body and (_for_a_local_image(coordinate) or bool(chain)))
    entry = artifactsection.entry(section, name, ENTRY, source, coordinate,
                                  spared=("registry", "repository") if local else ())
    where = f"{source}: '{SECTION}.{name}'"
    platforms = _platforms(entry.platforms or (), where)
    if platforms:
        _bake_name(name, where)
    return Image(
        registry=entry.registry or "",
        repository=entry.repository or "",
        dockerfile=_inside_the_product(entry.dockerfile or "", "dockerfile", where),
        context=_inside_the_product(entry.context or "", "context", where),
        build_args=dict(entry.build_args or {}),
        tag=entry.tag or "",
        tag_from=artifactsection.tag_from(entry.tag, entry.tag_from, where),
        platforms=platforms,
        contexts=_contexts(section, entry.contexts or (), (*chain, name), where, source, coordinate),
        files=_file_contexts(section, entry.contexts or (), where),
        directories=_directory_contexts(entry.build_contexts or {}, entry.contexts or (), where),
        visibility=_visibility(entry.visibility or "", entry.registry or "", where),
        local=entry.local or "",
        secrets=entry.secrets or (),
    )


def _archive_directory(document: Mapping[str, Any], archive: str, root: Path,
                       coordinate: str = "build:image") -> Path:
    """The directory the `archive` artifact declares, under the product root (si#789). Handed the DOCUMENT,
    so the refusal census walks it (si#928)."""
    ctx = context.current()
    section = document.get(SECTION) or {}
    if archive not in section:
        raise ValueError(f"no artifact '{archive}' in {ctx.manifest_path.name}'s `{SECTION}:` section; "
                         f"declared are: {', '.join(sorted(section)) or '(none)'}")
    entry = artifactsection.entry(section, archive, artifactschema.DirectoryEntry, ctx.manifest_path.name,
                                  coordinate, param="archive")
    return root / str(entry.path)


def _declared_for(name: str, coordinate: str) -> tuple[Image, Path]:
    """The declared image and the product root, or a ValueError that says which pin is missing."""
    if not name:
        raise ValueError(f"which image? pin one with `with: {{ name: ... }}` from the `{SECTION}:` "
                         f"section, or pass --name")
    ctx = context.current()
    return declared(ctx.manifest_data(), name, source=str(ctx.manifest_path), coordinate=coordinate), ctx.root


@dataclass(frozen=True)
class MissingPath:
    """One line of `missing_declared_paths`, and the manifest key that may be wrong (si#826).

    `key` is None when the path is a `contexts:` file a command produces: the entry is right and nothing has
    to move, so the way out is that command and not an edit. The line carries the advice either way; `key`
    is what the caller needs to say "fix the entry" only about the lines where that is the way out."""
    line: str
    key: str | None


def missing_declared_paths(cfg: Image, root: Path) -> list[MissingPath]:
    """The declared paths that point at nothing, as ready-made lines with their key - `dockerfile:` first.

    WHY BOTH, AND WHY THE ANSWER SAYS WHICH (si#74). An image declaration carries two paths into the
    product's tree and either can go stale on its own; the one that actually moved is the whole content of
    the answer. The finding that opened the ticket is exactly this shape - agile-cockpit's Dockerfile moved
    from the root into `deploy/` (ac#28) and nothing in the kernel noticed - and a message that said only
    "the build failed" would have left the reader to guess which of two lines to look at.

    WHY HERE AND NOT IN THE LOADER, which is the other half of si#74's question. `declared()` is handed the
    manifest DOCUMENT and nothing else: these paths are relative to the PRODUCT ROOT, which it has no way
    to know, and giving it one would make the manifest's parser touch the disk - it is used by tests and by
    the completion generator against manifests whose tree is not checked out. So the look belongs where the
    root is resolved, and `build` asks it BEFORE `ensure_docker`: a manifest that points at nothing is wrong
    on a host with no docker too, and "docker is missing" must not be the answer to a question about a path.

    A list rather than a bool: a caller that only wanted "is it broken" would have thrown away the half
    that makes the message worth printing.
    """
    missing = []
    if not (root / cfg.dockerfile).is_file():
        missing.append(MissingPath(f"dockerfile: {cfg.dockerfile} - no file under the product root answers to it",
                                   "dockerfile"))
    # `root / "."` IS `root`, so the normal `context: .` asks whether the product root is a directory and
    # gets yes. A context that named a file rather than a directory would fail in docker with a message
    # about tar, so `is_dir` is the question and not `exists`.
    if not (root / cfg.context).is_dir():
        missing.append(MissingPath(f"context: {cfg.context} - no directory under the product root answers to it",
                                   "context"))
    # si#343: a file context is fetched, not committed, so its absence is the step that has not run yet.
    for name, path in cfg.files:
        if not (root / path).is_file():
            made = bool(ports.producers(context.current().manifest(), name))
            missing.append(MissingPath(f"contexts: {name} - no file at {path}; {run_first(name, 'build:fetch')}",
                                       None if made else "contexts"))
    # si#664: a directory context is the product's own tree, like `context:`, so `is_dir` again.
    for name, path in cfg.directories:
        if not (root / path).is_dir():
            missing.append(MissingPath(f"build_contexts: {name} - no directory under the product root answers to "
                                       f"{path}", "build_contexts"))
    return missing


def _outdated(cfg: Image, root: Path) -> list[str]:
    """si#1128: each `contexts:` file that is the firn editor's binary and was built from other sources than these, with
    the command that builds it. A file another command makes is asked nothing: a fetched one is held to its sha256."""
    from simplon.tasks import firnaggregate    # imports this module through imagefile
    manifest = context.current().manifest()
    lines = []
    for name, path in cfg.files:
        makers = [manifest.tasks[group][command] for group, command in ports.producers(manifest, name)]
        if any(isinstance(spec, Task) and spec.command == firnaggregate.COMMAND for spec in makers):
            why = firnaggregate.stale(name, root)
            if why:
                lines.append(f"contexts: {name} - {path}: {why}; {run_first(name, firnaggregate.COMMAND)}")
    return lines


def run_first(artifact: str, coordinate: str) -> str:
    """The way out for an artifact a step has not made yet, in the PRODUCT's words (si#494).

    A user types `./firn.sh build gradle`; nothing on their command line is called `build:fetch`. The kernel
    cites coordinates because it cannot know the product's words, but here the manifest says them: the
    command that produces `artifact` is the one to run. Only when no command produces it is the coordinate
    the answer, and then the message says that too, since it is the actual finding."""
    ctx = context.current()
    typed = _typed(ports.producers(ctx.manifest(), artifact))
    if len(typed) == 1:
        return f"run {typed[0]} first, which makes it"
    if typed:
        return f"run one of {', '.join(typed)} first - each makes it"
    return (f"no command in {ctx.manifest_path.name} produces it: place `{coordinate}` with "
            f"`with: {{ name: {artifact} }}` under a command, and run that")


def _typed(commands: Iterable[tuple[str, str]]) -> list[str]:
    """Each (group, name) as the user types it, backquoted: `./firn.sh build gradle`."""
    return [f"`{context.typed(group, name)}`" for group, name in commands]


def run_platforms(name: str, declared: Sequence[str]) -> dict[str, list[tuple[str, str]]]:
    """{platform: the `test:image` commands that run image `name` there}, read off the manifest (si#546).

    THE DECLARATION IS DERIVED, NOT WRITTEN (Marco, 2026-11-11, option B). A `test:image` command that
    consumes the image says the product will RUN it - and on which platform: its `platform:`, or, without
    one, every declared platform, because that is what `smoke` then starts (`platform` is "default every
    declared one"). A new image key would be a second source for what these commands already say.
    Reopens when a product runs an emulated image outside `test:image`."""
    out: dict[str, list[tuple[str, str]]] = {}
    for group, members in context.current().manifest().tasks.items():
        for command, spec in members.items():
            if not (isinstance(spec, Task) and spec.command == "test:image"
                    and name in spec.consumes.get("image", ())):
                continue
            pinned = str(spec.with_.get("platform") or "")
            if pinned == NATIVE:
                pinned = next(iter(_carrying(declared, _native_platform())), "")
                if not pinned:
                    continue    # the daemon did not say, or the image has none for it: `smoke` answers that
            for platform in ((pinned,) if pinned else declared):
                out.setdefault(platform, []).append((group, command))
    return out


def resolve_tag(cfg: Image, tag: str, derived: str = "") -> str:
    """The tag to build and publish under: the argument, else the section's own `tag:`, else the VERSION
    the image is being STAMPED with.

    The first two, for the reason `release:artifact` gives and then reuses here: most products know their
    tag as a constant and should not retype it on every call, while some only learn it after a build and
    could not have declared one. A command that supported only the manifest would exclude the second kind.

    THE THIRD IS si#200's, and it is what makes a product that declares neither work at all. This module
    already derives a VERSION from the product's own `git describe` and stamps it into the image; taking
    the TAG from a different statement would be two sources for one number, which is the shape this
    repository removes wherever it finds it - simplon's own version is derived from the git tag by
    setuptools-scm for exactly that reason, and release.yml carries a step whose only job is to catch the
    two drifting apart. So the tag is the version, verbatim: `v0.13.0` stays `v0.13.0`, because stripping
    the 'v' would be a third rule about the same number and the reader would then have to know which of
    the three they are looking at.

    `derived` is passed in rather than computed here because the caller has already computed it -
    `build_arguments` runs `provenance` once, and running git a second time to answer the same question
    would also print its warnings twice.

    Precedence is `build_arguments`': anything DECLARED beats anything derived. It follows that a product
    stating `build_args: { VERSION: ... }` moves the tag with it, which is the property that keeps one
    number in one place whichever place that turns out to be.
    """
    if cfg.local_only:
        return tag or cfg.tag or derived    # `local:` is the whole name; this is what `{tag}` in an `expect:` reads
    # si#1286: `tag_from:` stands where `tag:` does, before the derived VERSION, and is red rather than falling to it.
    read = (artifactsection.read_tag(cfg.tag_from, context.current().root)
            if cfg.tag_from is not None and not tag else "")
    resolved = tag or cfg.tag or read or derived
    if not resolved:
        raise ValueError(
            f"no tag: declare `tag:` in the `{SECTION}:` section for a constant one, or `tag_from:` or --tag for a "
            f"version that is only known after a build. None is needed in a git checkout - the tag "
            f"then defaults to the derived {VERSION_ARG} - and this tree is not one, or has no commit "
            f"yet (the warning above says which)")
    return resolved


def provenance(root: Path) -> dict[str, str]:
    """VERSION and REVISION derived from the PRODUCT's OWN git checkout, or an empty mapping with a
    warning when there is no such checkout to ask.

    Empty rather than a placeholder: see the module head.

    THE ROOT HAS TO BE THE REPOSITORY'S OWN, and checking that is the whole reason this is not two
    `git -C` calls. `git -C <dir>` CLIMBS: run in a directory with no `.git` of its own it answers out of
    the nearest enclosing repository, with rc 0 and no hint that it did. Measured - a product tree
    created inside this kernel's checkout returned `VERSION=v0.2.0-1-ga24eaf2` and simplon's own HEAD,
    which is the exact mislabelling the head above promises not to do, arriving through the back door.
    `rev-parse --show-toplevel` is the question that catches it, and both sides are resolved because a
    checkout reached through a symlink is still that checkout.

    A product that genuinely lives in a subdirectory of a larger repository is refused too, and gets a
    warning naming the repository that was found. That is the honest reading: from here a monorepo member
    and a stray directory inside somebody else's checkout look identical, so the kernel declines to guess
    and the product states its own values in `build_args:`, which already win over anything derived.
    """
    if shutil.which("git") is None:
        log.warn("git is not on PATH, so the image is built without VERSION/REVISION build arguments; "
                 "the Dockerfile's own ARG defaults apply")
        return {}
    toplevel = gitops.git(root, "rev-parse", "--show-toplevel")
    if not toplevel.ok:
        log.warn(f"{root} is not a git checkout, so the image is built without VERSION/REVISION build "
                 f"arguments; the Dockerfile's own ARG defaults apply")
        return {}
    # AN EMPTY ANSWER IS A THIRD STATE (si#274), and it is the one that used to be invisible. `Path("")`
    # is `PosixPath('.')` and resolves to the WORKING DIRECTORY, so an empty `--show-toplevel` walked
    # into the branch below, compared the cwd with the product root, found them different and reported
    # this tree as living inside somebody else's checkout - naming that checkout as `.`, which is what
    # the message read on the day: "the nearest one is .". Measured 2026-09-16 on a self-hosted runner.
    if not toplevel.answered:
        log.warn(f"`git rev-parse --show-toplevel` succeeded in {root} and printed nothing, which is "
                 f"neither an answer nor an error, so no VERSION/REVISION could be derived and none is "
                 f"guessed. The Dockerfile's own ARG defaults apply; if this repeats, it is si#274")
        return {}
    found = Path(toplevel.out.strip())
    if found.resolve() != Path(root).resolve():
        log.warn(f"{root} has no git checkout of its own - the nearest one is {found}, and stamping ITS "
                 f"version onto this image would label the product with somebody else's. Built without "
                 f"VERSION/REVISION; declare them in the image's `build_args:` if that repository is "
                 f"in fact this product's")
        return {}
    described = gitops.git(root, "describe", "--tags", "--always", "--dirty")
    revision = gitops.git(root, "rev-parse", "HEAD")
    if not (described.ok and revision.ok):
        log.warn(f"{root} is a git checkout with no commit yet, so the image is built without "
                 f"VERSION/REVISION build arguments; the Dockerfile's own ARG defaults apply")
        return {}
    # The same third state one line down, and this one has never been seen to fire - which is exactly
    # why it is here rather than after it has (si#274). An empty `describe` would stamp `VERSION=""`
    # into the image: a label that is present, empty and wrong, which is worse than the absent one the
    # branch above produces, because a reader of the image cannot tell it from a build that declined to
    # say. `ok` asks whether git succeeded; `answered` asks whether it said anything.
    if not (described.answered and revision.answered):
        log.warn(f"git succeeded in {root} and printed nothing for "
                 + " and ".join(name for name, res in (("`describe`", described), ("`rev-parse HEAD`", revision))
                                if not res.answered)
                 + ", so the image is built without VERSION/REVISION rather than with an empty one; "
                   "the Dockerfile's own ARG defaults apply (si#274)")
        return {}
    return {VERSION_ARG: described.out.strip(), REVISION_ARG: revision.out.strip()}


def stamped(tag: str, described: str) -> str:
    """The VERSION an image built under `tag` is stamped with, given what `git describe` answered (si#1125).

    `described` unless `tag` is a release version (`release:tag`'s `vX.Y.Z`, the kernel's one answer to "is
    this tag a release version", si#660); then the release version, with `-dirty` kept when the tree is.
    That is what `git describe --tags --always --dirty` answers once the tag is cut at this HEAD, so a chain
    that builds and pushes BEFORE it cuts the tag (`ports` rule 8 orders it so) stamps the release it builds
    rather than the one before it, and the derived release.yml, which cuts first, stamps what it stamped.

    ONLY A RELEASE VERSION. agile-cockpit builds `--tag sha-<7>` beside `latest` and relies on the two being
    one build (measured 2026-12-13: its ci.yml says the second build is a cache hit because "die
    Build-Argumente sind dieselben"); a tag that is not a version keeps the derived VERSION. No checkout, no
    stamp: `described` empty means `provenance` declined, and a tag cannot be cut where there is no git."""
    if not described or not release_task.VERSION.fullmatch(tag):
        return described
    return tag + ("-dirty" if described.endswith("-dirty") else "")


def tree_state(root: Path) -> str:
    """Whether the checkout at `root` is its commit: `TREE_DIRTY` with a changed or an untracked file, which a build
    context holds as well, `TREE_CLEAN` without one, "" when git did not say. An ignored file does not count."""
    asked = gitops.git(root, "status", "--porcelain", "--untracked-files=normal")
    return "" if not asked.ok else TREE_DIRTY if asked.out.strip() else TREE_CLEAN


def _asks_for(cfg: Image, root: Path, argument: str) -> bool:
    """Whether the image's Dockerfile declares `ARG <argument>`; False for one that cannot be read, which the build says."""
    try:
        text = (root / cfg.dockerfile).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return False
    return any(argument == word.partition("=")[0]
               for line in re.findall(r"(?im)^\s*ARG\s+(.+)$", text) for word in line.split())


def derived_arguments(cfg: Image, root: Path, tag: str = "") -> dict[str, str]:
    """The build arguments the kernel derives: VERSION and REVISION (`provenance`, VERSION `stamped` for a
    release `tag`, si#1125) and the `SYSTEM_PACKAGES_<MANAGER>` the product's `system_packages:` declares
    (si#935). The one derivation: every build, bake and release in this module starts from it, so no path
    builds an image without the list - and build and release, given one `--tag`, stamp one VERSION, which
    a multi-platform release needs because it bakes the push again from these arguments."""
    found = provenance(root)
    if VERSION_ARG in found:
        found[VERSION_ARG] = stamped(tag, found[VERSION_ARG])
    return {**found, **cfg.system_packages}


def _tree_argument(cfg: Image, root: Path, derived: Mapping[str, str]) -> dict[str, str]:
    """si#675: SOURCE_TREE for the one image `cfg`, or nothing where its own Dockerfile does not declare it. Apart from
    `derived`, which one bake hands to every image it builds. Where git named no commit of this product (no REVISION in
    `derived`), the tree has no answer either."""
    if not _asks_for(cfg, root, TREE_ARG):
        return {}
    return {TREE_ARG: (tree_state(root) if REVISION_ARG in derived else "") or TREE_UNKNOWN}


def build_arguments(cfg: Image, root: Path, tag: str = "") -> dict[str, str]:
    """Every `--build-arg` the build passes: the derived ones (`derived_arguments`) first, the product's
    declared ones over it.

    That precedence is the decision, not an accident of dict ordering: a `build_args:` entry naming
    VERSION is a product saying where its version really comes from, and the kernel's derivation is a
    default for the products that have not said. Silently winning over a manifest would make the manifest
    a suggestion.
    """
    derived = derived_arguments(cfg, root, tag)
    return {**derived, **_tree_argument(cfg, root, derived), **cfg.build_args}


def reference(cfg: Image, tag: str) -> str:
    """`ghcr.io/owner/repo:tag` - the same joining `release:artifact` publishes under, from
    `githubpackages.reference`, so an image and an artifact of one product cannot end up spelled
    differently. An image with only a `local:` name is that name, whatever the tag (si#1056)."""
    return cfg.local if cfg.local_only else githubpackages.reference(cfg.registry, cfg.repository, tag)


# --- si#964: the build context leaves out what the manifest already says is output ---------------------
#
# A local build of simplon's own image streamed ~15 GB of context: `tests/allure-results/` and
# `tests/reports/`, both declared in the manifest as test outputs and listed in `.gitignore`. Writing them
# into `.dockerignore` by hand would be a third copy of paths two files already carry, so the kernel derives
# the exclusions instead (decision, Marco, 2026-12-07).
#
# HOW THEY REACH THE BUILD. Neither `docker build` nor `buildx bake` has a context-exclusion flag. What both
# honour is `<Dockerfile>.dockerignore` beside the file `--file` names, even outside the context, and it
# REPLACES the context's own `.dockerignore` rather than merging with it (measured, docker 29.10.1, buildx
# 0.39.1). So the kernel writes a VERBATIM copy of the Dockerfile under `<output>/docker/<image>/` - a copy,
# because a symlinked Dockerfile measured wrong (docker build ignores the sibling, buildx fails) - and the
# ignore file beside it: the derived lines first, rebased onto the image's context, then the file BuildKit
# would have read without ours, verbatim, so a product's own lines and its `!` re-includes keep working. The
# copy keeps the source's basename, so docker's error messages name the file they always named.
#
# WHAT IS DERIVED. The declared test outputs (`Suites.outputs`) and the output kinds no Dockerfile copies
# from: `logs`, `reports`, `site` and `docker`. The artefact kinds (`<output>/python`, ...) stay in the
# context, because a Dockerfile may COPY a built artefact - netctl's does, with a `!` re-include.
#
# NOT MODELLED IN FIRN, and that is not an exception to "generated always through firn": these two files are
# run-time artefacts of one build under the gitignored output root, beside the bake file `write_bake` has
# always written there, not a model output anybody commits or reviews.

#: The output kinds an image's build context leaves out: what a run writes, as opposed to what it builds.
#: `reports` is not one of `outputs.KINDS`, but it is where a templated manifest's test reports go.
UNBUILT_KINDS = ("logs", "reports", "site", "docker")


def derived_exclusions(root: Path) -> list[Path]:
    """The directories no image's build context needs: the declared test outputs and `UNBUILT_KINDS` under
    the output root, absolute, in that order. A product without a `suites:` section has no test outputs."""
    ctx = context.current()
    tests = testrun.declared_outputs(ctx.manifest_data(), str(ctx.manifest_path))
    output = outputs.root()
    return list(dict.fromkeys([*(root / path for path in tests), *(output / kind for kind in UNBUILT_KINDS)]))


#: The characters a `.dockerignore` line reads as pattern syntax rather than as part of a path: glob
#: (`* ? [ ]`), the escape itself, and a leading `!` (re-include) or `#` (comment).
_IGNORE_SYNTAX = re.compile(r"([\\*?\[\]!#])")


def ignore_lines(context_dir: Path, excluded: Iterable[Path]) -> list[str]:
    """`excluded` as `.dockerignore` lines relative to `context_dir`. Pure. A path outside the context, or
    the context itself, says nothing about what is sent and is dropped.

    Each line is escaped, because a declared path is a path and the file reads patterns: unescaped,
    `tests/st*r` also dropped `tests/stXr`, `a[1]` dropped `a1` and not itself, and `!x` / `#x` became a
    re-include and a comment (measured, BuildKit with docker 29.10.1; a backslash made each literal)."""
    lines = []
    for path in excluded:
        relative = os.path.relpath(os.path.normpath(path), os.path.normpath(context_dir))
        if relative != os.curdir and relative != os.pardir and not relative.startswith(os.pardir + os.sep):
            lines.append(_IGNORE_SYNTAX.sub(r"\\\1", Path(relative).as_posix()))
    return lines


def product_ignore(cfg: Image, root: Path) -> Path | None:
    """The ignore file BuildKit reads for `cfg` when the kernel stages nothing: `<Dockerfile>.dockerignore`
    beside the source Dockerfile, else `<context>/.dockerignore`, else none."""
    dockerfile = root / cfg.dockerfile
    for candidate in (dockerfile.with_name(dockerfile.name + ".dockerignore"), root / cfg.context / ".dockerignore"):
        if candidate.is_file():
            return candidate
    return None


def staged_dockerfile(directory: Path, name: str, cfg: Image) -> Path:
    """Where `stage` copies `cfg`'s Dockerfile: `<directory>/<name>/<the source's basename>`. Pure."""
    return directory / name / Path(cfg.dockerfile).name


def stage(images: Iterable[tuple[str, Image]], root: Path) -> Path | None:
    """Write each image's Dockerfile copy and its `.dockerignore` under `<output>/docker/`, and return that
    directory - or say why it could not be and return None. A failure is red: the build reads these files,
    and building from the source instead would send the very context this exists to keep out. The manifest
    is read outside the `try`, so a fault in it is not reported as a file that could not be written."""
    directory = outputs.for_kind("docker")
    excluded = derived_exclusions(root)
    try:
        for name, cfg in images:
            copy = staged_dockerfile(directory, name, cfg)
            copy.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(root / cfg.dockerfile, copy)
            own = product_ignore(cfg, root)
            then = own.relative_to(root).as_posix() if own else "nothing: the product has no ignore file"
            text = (f"# written by simplon for image '{name}' (si#964): the declared outputs first, then {then}\n"
                    + "".join(f"{line}\n" for line in ignore_lines(root / cfg.context, excluded)))
            if own is not None:
                body = own.read_text(encoding="utf-8")
                text += body if body.endswith("\n") or not body else body + "\n"
            copy.with_name(copy.name + ".dockerignore").write_text(text, encoding="utf-8")
        return directory
    except (OSError, RuntimeError, ValueError) as broken:
        log.error(f"the Dockerfile copy that keeps declared outputs out of the build context could not be "
                  f"written, so nothing was built: {broken}")
        return None


#: The GitHub Packages host a Dockerfile can resolve an image from: the one container registry of
#: `githubpackages.GITHUB_PACKAGE_HOSTS` (the other two serve NuGet and Maven, which docker never asks).
GITHUB_CONTAINER_HOST = "ghcr.io"

#: The host as a reference names it: `ghcr.io/o/x`, `ghcr.io:443/o/x`, or bare (`ARG REGISTRY=ghcr.io`, which a
#: `FROM ${REGISTRY}/o/x` expands). Never inside another host name (`myghcr.io`, `ghcr.io.example`) or after a
#: `/` (a URL's host or a path).
_GITHUB_REFERENCE = re.compile(r"(?<![\w.:/-])" + re.escape(GITHUB_CONTAINER_HOST) + r"(?![\w.-])", re.IGNORECASE)

#: A BuildKit parser directive, `# syntax=<image>`: a comment to the Dockerfile and an image reference to the
#: builder, which resolves the frontend with the client's credentials.
_SYNTAX_DIRECTIVE = re.compile(r"\s*#\s*syntax\s*=", re.IGNORECASE)

#: The package scopes a build's login reads with: it pulls, never pushes.
_READ_SCOPES = githubpackages.READ_SCOPES


class BuildSecretMissing(Exception):
    """A secret an image's `secrets:` names has no value here, so nothing is built (si#1360)."""


def secret_specs(cfg: Image) -> list[str]:
    """The build's `--secret` values: names only, so no argv and no bake file holds a value (si#1360)."""
    return [f"id={name},env={name}" for name in cfg.secrets]


@contextmanager
def build_secrets(images: Iterable[Image]) -> Iterator[None]:
    """The build with every secret of `images` in this process's environment, where docker reads it (si#1360).

    AN UNSET ONE IS REFUSED HERE BECAUSE DOCKER DOES NOT. Measured 2026-12-27 with buildx 0.39.1, `docker build` and
    `buildx bake` alike: `--secret id=X,env=X` with X unset mounts an EMPTY secret, `required=true` accepts it, and the
    build is green. GITHUB_TOKEN is the token every kernel command uses (`githubpackages.token`: the variable, then `gh`),
    set for the build alone where only `gh` had it."""
    added: list[str] = []
    try:
        for name in dict.fromkeys(name for one in images for name in one.secrets):
            if name == "GITHUB_TOKEN":
                try:
                    value = githubpackages.token()
                except githubpackages.PackageError as absent:
                    raise BuildSecretMissing(f"the build needs the secret {name}, and nothing was built: {absent}") from absent
                if not os.environ.get(name):
                    os.environ[name] = value
                    added.append(name)
            elif not secrets.read(name).strip():
                raise BuildSecretMissing(
                    f"the build needs the secret {name}, which the image's `secrets:` names, and the variable {name} is "
                    f"not set or empty, so nothing was built: docker would mount an empty secret and say nothing. In a "
                    f"derived workflow it comes from the Actions secret of the same name")
        yield
    finally:
        for name in added:
            os.environ.pop(name, None)


def github_references(images: Iterable[Image], root: Path, args: Mapping[str, str]) -> list[str]:
    """Why this build may resolve an image from ghcr.io: one line per Dockerfile or build argument that names
    it, or the Dockerfile that could not be read; [] when nothing does (si#1235).

    A TEXT SEARCH, NOT A `FROM` PARSER. `FROM`, an `ARG` default a `FROM $BASE` expands, `COPY --from=`,
    `RUN --mount=from=` and the `# syntax=` directive all resolve an image, and a build argument can carry the
    reference in; a parser that knew only `FROM` would miss the rest and leave the build anonymous. Other
    full-line comments are skipped, the only comments a Dockerfile has. Matching too much costs a login the
    build did not need; matching too little costs a 401. A Dockerfile that cannot be read counts as naming
    the host, because "could not look" is not "nothing there"."""
    found: list[str] = []
    for one in images:
        try:
            text = (root / one.dockerfile).read_text(encoding="utf-8")
        except (OSError, ValueError) as unreadable:
            found.append(f"{one.dockerfile} (could not be read: {unreadable})")
            continue
        if any(_GITHUB_REFERENCE.search(line) for line in text.splitlines()
               if _SYNTAX_DIRECTIVE.match(line) or not line.lstrip().startswith("#")):
            found.append(one.dockerfile)
    found += [f"build argument {key}" for key in sorted(args) if _GITHUB_REFERENCE.search(args[key])]
    return list(dict.fromkeys(found))


class RegistryLoginRefused(Exception):
    """The GitHub token exists and its ghcr.io login was refused or did not finish: the build does not run
    (si#1235)."""


@contextmanager
def registry_login(images: Iterable[Image], root: Path, args: Mapping[str, str]) -> Iterator[str]:
    """The build inside a ghcr.io login that ends with it, when the build names ghcr.io (si#1235).

    WHY. A release job's pull step (si#1135, option D) leaves no credential behind, and buildx's
    docker-container builder resolves `FROM` against the registry, never the daemon's store. Measured on
    cleon-firn's private `FROM ghcr.io/marcozwyssig/firn:v0.27.1`: anonymous, both `buildx bake` and a
    single-platform `docker build` answer 401. The plain build reads the daemon's store only for an image
    held under its tag, and the pull step pulls the pins a leaf names, never a `FROM`. With a login written
    into `githubpackages.scoped_credentials` both build, and the next anonymous build answers 401 again, so
    the builder keeps nothing.

    ONLY WHEN THE BUILD NAMES GHCR.IO (`github_references`). The scope drops every login the caller stored
    (`auths`, `credsStore`, `credHelpers`) for the whole build, a Docker Hub login and its rate limit
    included, so a build of a `FROM` on another private registry would lose its own, and a build that names
    no GitHub host has nothing to gain. That one says so, in case the search missed a form.

    A MISSING TOKEN IS ABSENT, NEVER FAKED. Without one the build runs in the caller's own docker config,
    exactly as before, and says so: a public image still builds. A token ghcr.io refuses, or whose login does
    not finish, raises `RegistryLoginRefused` before anything is built (Marco, si#1235): a build must not go
    green on whatever credentials the caller happens to hold instead of the one it was handed. The yielded
    text is the line a failed build appends: what the build ran with, and the way out.
    """
    images = list(images)
    named = github_references(images, root, args)
    if not named:
        log.info(f"nothing this build reads ({', '.join(one.dockerfile for one in images)} and its build "
                 f"arguments) names {GITHUB_CONTAINER_HOST}, so no GitHub login was attempted")
        yield ""
        return
    why = f"{', '.join(named)} name{'s' if len(named) == 1 else ''} {GITHUB_CONTAINER_HOST}"
    try:
        secret = githubpackages.token()
    except githubpackages.PackageError as absent:
        log.info(f"{why}, and this build runs with no GitHub login, in this host's own docker config: {absent}")
        yield (f"\n  {why} and the build ran with no GitHub login; if the registry refused a private image, "
               f"{_github_login_advice()}")
        return
    with githubpackages.scoped_credentials() as scope:
        try:
            githubpackages.docker_login(GITHUB_CONTAINER_HOST, secret=secret, scopes=_READ_SCOPES)
        except githubpackages.LoginTimedOut as unfinished:
            raise RegistryLoginRefused(
                f"{why}, and the login to {GITHUB_CONTAINER_HOST} did not finish, so nothing was built: "
                f"{unfinished}") from unfinished
        except githubpackages.PackageError as refused:
            raise RegistryLoginRefused(
                f"{why}, and {GITHUB_CONTAINER_HOST} refused the GitHub token's login, so nothing was built: "
                f"{refused}") from refused
        log.info(f"{why}, so this build runs logged in to {GITHUB_CONTAINER_HOST} with the GitHub token, "
                 f"in a docker config that ends with it ({scope})")
        try:
            yield (f"\n  {why} and the build ran logged in to {GITHUB_CONTAINER_HOST} with the GitHub token; if "
                   f"the registry still refused a private image (denied, 401), the token may not read it: "
                   f"{githubpackages.scope_advice(_READ_SCOPES)}")
        finally:
            log.info(f"the {GITHUB_CONTAINER_HOST} login of this build is gone with {scope}")


def _github_login_advice() -> str:
    """The way to a token `registry_login` can use: in a workflow the step's GITHUB_TOKEN, by hand gh's."""
    if os.getenv("GITHUB_ACTIONS", "").strip().lower() == "true":
        return ("the step needs the run's GITHUB_TOKEN in its `env:` and its job `permissions: packages: read`, "
                "and the package has to grant this repository Actions access: the package's Package settings "
                "-> Manage Actions access -> add the repository with role Read")
    return ("set GITHUB_TOKEN, or run `gh auth login` and `gh auth refresh -h github.com -s read:packages`")


def _served(server: packageserver.Server, images: Iterable[tuple[str, Image]], root: Path, network: "str | None") -> dict[str, list[str]]:
    """The `--secret` values that lead each image's npm, Maven, Gradle and NuGet to the network's package server (si#1054). `network` is
    where the build's RUN lines are, and so where the question is asked from."""
    return server.for_build({name: (root / one.dockerfile).read_text(encoding="utf-8", errors="replace") for name, one in images}, network)


def build_image(cfg: Image, tag: str, root: Path, args: dict[str, str], dockerfile: Path, platform: str = "",
                served: Sequence[str] = ()) -> int:
    """Build the declared image under `root` and return docker's real rc.

    `--file` and the context are joined onto the product root rather than passed as the manifest wrote
    them, so the command means the same thing whatever directory the CLI was invoked from.

    `args` is handed in rather than computed here since si#200: the tag may BE the derived VERSION, so
    the caller has to hold the arguments before it can name the reference to build.

    `platform` is what `platform: native` stands for, "" to leave it to docker (si#675).

    `dockerfile` is the copy `stage` wrote (si#964), whose sibling `.dockerignore` keeps the declared outputs
    out of the context.

    `served` are the `--secret` values of the package server (si#1054).
    """
    ref = reference(cfg, tag)
    argv = ["docker", "build", *(["--platform", platform] if platform else []), "--file", str(dockerfile), "--tag", ref]
    if cfg.local and not cfg.local_only:
        argv += ["--tag", cfg.local]
    for key in sorted(args):
        argv += ["--build-arg", f"{key}={args[key]}"]
    for spec in (*secret_specs(cfg), *served):
        argv += ["--secret", spec]
    for name, directory in {**file_contexts(cfg, root), **directory_contexts(cfg, root)}.items():
        argv += ["--build-context", f"{name}={directory}"]
    # `root / "."` IS `root` - pathlib drops the segment - so the '.' the manifest may carry needs no
    # branch here, and a branch that can never take its second arm is a claim about the code that is
    # false.
    argv.append(str(root / cfg.context))
    log.info(f"building {ref} from {cfg.dockerfile} "
             f"({', '.join(f'{k}={args[k]}' for k in sorted(args)) or 'no build arguments'})")
    return stream(argv, cwd=str(root))


def published(ref: str) -> bool:
    """Whether the REGISTRY serves `ref` - the read-back that makes a push a publish.

    One client, and it is deliberately not a docker one: the module head carries the measurements,
    including the `docker manifest inspect` answer that came back rc 0 for a tag no registry held. oras
    keeps no manifest store, so it has nothing local to answer from; it authenticates off the same
    `~/.docker/config.json` the push's own login wrote.

    `require_oras` PROVIDES the tool rather than demanding it, and raises `PackageError` when even that
    could not - which the caller turns into a red release, because a push nobody could verify is not a
    publish.

    COULD NOT ASK IS NOT "NOT PUBLISHED" (si#740). An oras that timed out or never started said nothing
    about the registry, and False would let `deploy` report "does not serve" for a tag that may well be
    there. Those two come back as `PackageError`, told apart by the Result rather than by oras' wording;
    a non-zero answer stays False, whether the tag is missing or the registry refused (see
    `test_a_probe_that_cannot_answer_is_not_a_publish`).
    """
    githubpackages.require_oras()
    result = run(["oras", "manifest", "fetch", "--descriptor", ref], timeout=limits.ORAS, terminal=False)
    if result.timed_out or result.not_started:
        raise githubpackages.PackageError(f"could not ask the registry whether it serves {ref}: "
                                          f"{result.err.strip()}")
    return result.ok


def present_locally(ref: str) -> bool:
    """Whether the local daemon already holds `ref`. Asked before a push so that "you have not built it
    yet" is answered as itself, rather than as docker's `An image does not exist locally`."""
    return run(["docker", "image", "inspect", ref]).ok


#: The file `build:image` leaves behind, under `<output>/docker/` (si#314).
RECORD = "image.txt"

#: The seconds a `test:image` run may take when the command names no `timeout` (si#554). A DEFAULT, not
#: required as `test:file` requires it: every reachable manifest with `test image` would otherwise go red
#: for a run that works today. Measured 2026-10-29 over the last six green CI runs of firn and
#: agile-cockpit, every `test:image` step took 1-3 s; this is two orders above that, and nothing is pulled
#: inside it, because the verb never pulls.
SMOKE_TIMEOUT = 300

#: What `env:` may name: a POSIX environment variable, which is also all `docker run -e` passes unchanged.
_ENV_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\Z")


def local_id(ref: str) -> str:
    """The daemon's id for `ref`, or '' when it cannot be read. NOT a registry digest, and the two are
    not interchangeable: a freshly built image has no `RepoDigests` entry at all - that one comes into
    being when something is pushed or pulled - so calling this a digest would be a word that is wrong on
    the one day somebody relies on it."""
    result = run(["docker", "image", "inspect", "--format", "{{.Id}}", ref])
    return result.out.strip() if result.ok else ""


def record(ref: str, image_id: str, root: Path,
           platforms: Mapping[str, tuple[str, str]] | None = None) -> Path | None:
    """Write what the build produced into `<output>/docker/image.txt`, returning the path or None.

    A POINTER RATHER THAN CONTENT, which is the whole of si#314's answer for the one output that is not
    a file: a container image lives in a daemon, not in a directory, and what a deployment redeems is
    the reference. `docker save` was measured and rejected - about a gigabyte per build for a toolchain
    image, written by something nobody reads.

    A write that fails does NOT make the build red, and that is deliberate: the image exists, and
    reporting a built image as a failed build would be the opposite lie to the one this ticket is
    about. It is reported instead, because a promise quietly not kept is the defect this repository
    hunts - `tasks/docs.py` records the real case, a `build/` owned by root.
    """
    try:
        directory = outputs.for_kind("docker")
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / RECORD
        path.write_text(
            f"# What `build:image` produced, and where to find it (si#314). A POINTER, not the image:\n"
            f"# a container image lives in a daemon rather than in a directory, and a deployment\n"
            f"# redeems this reference. Written on every build; this file is a build output like the\n"
            f"# rest of `{outputs.KEY}:` and dies with a clean.\n"
            f"reference: {ref}\n"
            f"image-id: {image_id or 'not readable'}\n"
            f"# `image-id` is the DAEMON's id, not a registry digest. A registry digest exists only\n"
            f"# once something has been pushed, which is `release:image` and not this command.\n"
            + _platform_lines(platforms or {}),
            encoding="utf-8")
        return path
    except (OSError, RuntimeError, ValueError) as broken:
        log.warn(f"{ref} was built, but {RECORD} could not be written: {broken}")
        return None


def _platform_lines(platforms: Mapping[str, tuple[str, str]]) -> str:
    """The record's lines for a multi-platform build (si#347): one per platform, naming the per-platform
    reference the daemon holds it under and that image's id."""
    if not platforms:
        return ""
    lines = ["# One image per declared platform, each loaded into the daemon under its own reference: the\n"
             "# daemon cannot hold a manifest list, the registry can, and `release:image` assembles it.\n"]
    lines += [f"{platform}: {ref} image-id: {image_id or 'not readable'}\n"
              for platform, (ref, image_id) in platforms.items()]
    return "".join(lines)


def build(name: str = "", tag: str = "", platform: str = "", archive: str = "", part: bool = False) -> int:
    """Build the container image `name` declares, tagged with the reference it will be published under.

    `name` is normally pinned per command with `with: { name: ... }`, the shape `test:suite` and
    `release:artifact` both use - a product with two images declares two commands rather than making the
    caller remember a string.

    `platform` builds ONE of the declared `platforms:` (si#347, fix round 1). Without it a multi-platform
    image is built for every declared platform, which is what a release needs; with it, the everyday
    "build the image I can run here" stays one native build on a host with no emulator, and a product
    pins it per command - firn's CI and devcontainer with `platform: linux/amd64`. `platform: native` (si#675) is
    the docker daemon's own platform, so one command serves an amd64 and an arm64 machine.

    `archive` names the `directory` artifact (bound with `produces: { archive: ... }`) a build of every
    declared platform also writes the OCI archive of the index into, with its digests (si#789). A
    `platform:` build writes none, and an image without `platforms:` has no index to archive.

    `part` (si#1321) is a `platform:` build that does write one, of its platform alone: one of the parts
    `release:image` puts together when each platform was built on a machine of its own.
    """
    cfg, root = _declared_for(name, "build:image")
    archive_dir = _archive_directory(context.current().manifest_data(), archive, root) if archive else None
    if platform != NATIVE and not _platform_declared(cfg, name, platform):
        return 1
    if archive and not cfg.platforms:
        log.error(f"`archive: {archive}` was bound, but image '{name}' declares no `platforms:` - a "
                  f"single-platform build makes no index to archive. Declare `platforms:` on "
                  f"`{SECTION}.{name}`, or drop the `archive` binding")
        return 1
    if part and not (platform and archive):
        log.error(f"`part` is one platform's archive, so it needs `platform:` and a bound `archive`; image '{name}' was "
                  f"asked for one without")
        return 1
    # si#74, and the order is the point: the manifest's own paths are checked BEFORE the tool is demanded,
    # so a declaration that points at nothing is answered as itself on a host that has no docker either.
    # si#347 widened it to the images a multi-platform build bakes alongside this one, because their
    # Dockerfiles are read in the same run; a single-platform build does not build its contexts, so their
    # paths are not this run's business.
    checked = [(name, cfg), *dependencies(cfg)] if cfg.platforms else [(name, cfg)]
    missing = [(entry, line) for entry, one in checked for line in missing_declared_paths(one, root)]
    if missing:
        # si#829: the count is computed - the header said "two" for any count above one.
        count = f"{len(missing)} paths that do not exist" if len(missing) > 1 else "a path that does not exist"
        # si#826: a `contexts:` file a command makes is not a stale declaration - its line already names the
        # command, and "fix the entry" would send the reader to edit a correct manifest. The tail is said only
        # about the keys that may be wrong, and named by key when a made file stands beside them.
        # si#829: and about the entry that DECLARES the path - on a multi-platform build a dependency's own
        # path is checked too, and naming the built image's entry for it sent the reader to a correct entry.
        fixes = []
        for entry in dict.fromkeys(entry for entry, _ in missing):
            own = [one for named, one in missing if named == entry]
            keys = list(dict.fromkeys(one.key for one in own if one.key))
            if not keys:
                continue
            which = f"`{SECTION}.{entry}:` entry"
            if any(one.key is None for one in own):
                lines = " and ".join(f"`{key}:`" for key in keys)
                which = f"{lines} line{'s' if len(keys) > 1 else ''} of the {which}"
            fixes.append(f"the {which}")
        tail = ""
        if fixes:
            what = "what it names" if len(fixes) == 1 else "what they name"
            tail = (f"\n  fix {' and '.join(fixes)}, or move {what} - docker would have failed later, about "
                    f"something else")
        # si#829: the header's subject is the entry that declares the paths too - "image 'multi' declares"
        # was false when only `base`'s path is gone.
        declaring = list(dict.fromkeys(entry for entry, _ in missing))
        if declaring == [name]:
            header = f"image '{name}' declares {count} under {root}"
        else:
            images = " and ".join(f"'{entry}'" for entry in declaring)
            header = (f"building image '{name}' found {count} under {root}, declared by "
                      f"image{'s' if len(declaring) > 1 else ''} {images}")
        log.error(f"{header}:\n  "
                  + "\n  ".join(one.line for _, one in missing) + tail)
        return 1
    outdated = [line for _, one in checked for line in _outdated(one, root)]
    if outdated:
        log.error(f"image '{name}' would hold a file that is not current:\n  " + "\n  ".join(outdated))
        return 1
    docker.ensure_docker()
    if cfg.local_only and tag:
        log.info(f"image '{name}' is only ever {cfg.local}: {tag} does not name it, and is only its VERSION if it is a "
                 f"release version")
    chosen = _said_platform(cfg, name, platform)
    if chosen is None:
        return 1
    platform = chosen
    if cfg.platforms:
        if not _runnable_where_it_is_run(cfg, name, (platform,) if platform else cfg.platforms):
            return 1
        return _build_platforms(cfg, name, tag, root, platform, archive_dir, part=part)
    args = build_arguments(cfg, root, tag)
    if not _contexts_in_the_daemon(cfg, name, args.get(VERSION_ARG, "")):
        return 1
    resolved = resolve_tag(cfg, tag, args.get(VERSION_ARG, ""))
    staging = stage([(name, cfg)], root)
    if staging is None:
        return 1
    try:
        with build_secrets([cfg]), registry_login([cfg], root, args) as unauthenticated, \
                packageserver.of(f"image '{name}'", root) as server:
            rc = build_image(cfg, resolved, root, args, staged_dockerfile(staging, name, cfg), platform,
                             _served(server, [(name, cfg)], root, None)[name])
    except (RegistryLoginRefused, BuildSecretMissing, nexusclient.AddressError) as refused:
        log.error(str(refused))
        return 1
    if rc != 0:
        log.error(f"docker build failed (rc={rc}); {reference(cfg, resolved)} was not built "
                  f"(see output above)" + unauthenticated)
        if server.used:
            log.error(server.blamed(rc))
        return rc
    ref = reference(cfg, resolved)
    if not present_locally(ref):
        # The 0.1.7 shape again: a builder that reports success and leaves nothing behind. It is one
        # cheap question, and it is the only thing between here and a release step that pushes a
        # reference the daemon does not have.
        log.error(f"docker build exited 0 but the daemon does not hold {ref}; nothing was built")
        return 1
    written = record(ref, local_id(ref), root)
    log.ok(f"built {ref}" + (f" ({written.relative_to(root)})" if written else ""))
    return 0


def expand_tag(text: str, tag: str) -> str:
    """`text` with every `{tag}` replaced by the resolved tag (si#552).

    A plain replace and not `str.format`: the text is a product's expectation about its own output, and
    output is full of braces (JSON, templates) that would be read as fields.
    """
    return text.replace("{tag}", tag)


def smoke(name: str = "", tag: str = "", argv: str = "", mount: str = "", expect: str = "",
          rc: int = 0, user: bool = True, platform: str = "", results: str = "",
          timeout: int = SMOKE_TIMEOUT, env: Mapping[str, object] | None = None,
          caches: list[dict[str, str]] | None = None) -> int:
    """Run the container image `name` declares and check that it answers (si#301).

    `rc` IS AN EXPECTATION AND NOT A TOLERANCE (si#303), which is the whole of why it takes a value
    rather than a list or a flag. `rc: 2` means "exactly 2, and 0 would then be red" - so a system level
    can say *the image REFUSES a broken input*, which is the other half of what it wants to say about a
    shipped artefact and which `rc != 0 is red` could not express at all. A tolerance would widen what
    counts as green; an expectation moves it, and only the second is still a gate. The wording is the
    consumer's who asked for it (firn), and it is better than the one this ticket opened with.

    The third verb over one image, and the one that was missing: `build:image` produces,
    `release:image` publishes, and until now nothing RAN what was produced. A product could therefore
    build an image, push it, and never once execute the runtime stage of its own Dockerfile - the
    directives that copy the binary into a base and set the entrypoint - which is exactly the half a
    unit test cannot reach.

    **It builds nothing and pulls nothing.** It runs what the daemon holds under the reference the
    build would have produced, so a missing image is a refusal that names `build image` rather than a
    silent pull of something older. The tag is resolved the way `build` and `release` resolve it, so
    the three verbs cannot end up naming three references.

    `mount` is `<product-relative dir>:<absolute path in the container>`, which is what makes a smoke
    test about a workspace rather than about `--version`: a product mounts a fixture, runs its own
    command over it, and the run proves the image can READ a bind mount as the invoking user.

    **Reading, and not writing, and that limit is measured rather than modest** (si#303). This
    sentence claimed both until the first consumer tried it: `mount` takes a product-relative
    directory, so the only thing a product can bind is a directory of its own checkout, and a
    command that wrote into it would leave the tree dirty. firn#110 therefore proves its image's
    runtime stage with a read-only `check` and says in its own notes that the write path stays
    unproven. A scratch mount would close it; until there is one, the claim is not this command's to
    make.

    **Every declared platform starts once** (si#347). For an image with `platforms:` the run is repeated
    per platform, each under `--platform` against the reference `build:image` loaded that platform under,
    so an arm64 image that cannot start is found before it is published rather than by an arm64 user.
    Every platform runs even after one has failed, because which of them failed is the whole content of
    the answer; `platform:` narrows the run to one.

    **`results` is the test result the verdict record goes to** (si#344 C.3): the command binds it with
    `produces: { test-result: <artifact> }`. The record is written on a red run too, because a release
    bound to it reads its `verdict` before publishing (si#434, `simplon.manifest.results.guarded`): a missing
    record means the test did not run, and a red one means it failed. Those are two answers. A run refused before it runs writes none, and
    removes the record an earlier run left there, so no stale verdict outlives the refusal.

    **Each run records the daemon `id` of what it ran** (si#439), read before the container starts. A
    reference names bytes only until the next build under the same tag; the id is what `release` compares
    with the reference it pushes, so a green record about yesterday's build is not evidence about today's.

    **`{tag}` in `expect` is the resolved tag** (si#552): an image that prints its version is expected to
    print the tag it was built under, which the product would otherwise have to restate beside the one
    it already declared.

    **Every run is bounded** (si#554). A server image whose `CMD` never exits would otherwise hang the gate
    with no verdict at all, so `timeout` has a default, `SMOKE_TIMEOUT`, and a run past it is red, its
    container removed, and its record says `rc: null` - the run gave no exit code, which is not the same
    answer as any number it could have given.

    **`env` is the environment the container starts in** (si#554), a mapping of names to values passed as
    `-e NAME=value`. A name without a value (`SECRET_KEY: ~`) is forwarded from the caller's environment as
    `-e NAME`, so a secret stays out of the manifest; one the caller does not have is refused, because
    docker would start the image without it and the run would look configured when it is not.

    **`user` defaults to the caller's uid for the bind mount's sake.** An image with no `mount` that writes
    to a volume owned by its own `USER` fails to start under it (agile-cockpit#157: "unable to open database
    file"), and usually wants `user: false`.

    **`caches` is `toolchain:run`'s key, parsed, prepared and named by the same code** (si#866): a `dir:`
    entry is a host directory outside the tree, made as the caller before the run and refused by name when
    it cannot be, a `volume:` entry the volume `<product>-<volume>-<instance>`. It is what `mount` cannot
    be: firn's builder job resolved every dependency from the network on every run, because `mount` binds
    under the tree and actions/checkout empties it. The `dir:` guarantee is about the CALLER's uid, so it
    holds with `user` left true; under `user: false` the image's own `USER` writes into it, which only works
    when that is root or the caller.
    """
    cfg, root = _declared_for(name, "test:image")
    # Resolved before docker starts, so an entry that is not a test result is refused before anything runs.
    # And an earlier run's record goes BEFORE any refusal below (final review of si#344 C.3): a run that
    # stops at an absent image or a bad mount must not leave yesterday's `"verdict": 0` beside today's rc 1.
    record_path = results_mod.path_of(results) if results else None
    if record_path is not None:
        record_path.unlink(missing_ok=True)
    # After the unlink, for the same reason: a malformed `env` raises, and that is a run that did not happen.
    environment = _env_argv(env)
    declared_caches = toolchain.declared_caches(caches, "test:image")
    docker.ensure_docker()
    resolved = resolve_tag(cfg, tag, build_arguments(cfg, root, tag).get(VERSION_ARG, ""))
    ref = reference(cfg, resolved)
    expected = expand_tag(expect, resolved)
    chosen = _said_platform(cfg, name, platform)
    if chosen is None or (platform != NATIVE and not _platform_declared(cfg, name, chosen)):
        return 1
    platform = chosen
    if timeout <= 0:
        log.error(f"`timeout: {timeout}` is no limit, and a run without one has no verdict; give `timeout:` "
                  f"in seconds, greater than 0, or leave it out for {SMOKE_TIMEOUT}")
        return 1
    if environment is None:
        return 1
    runs = ([(each, platform_reference(ref, each)) for each in ([platform] if platform else cfg.platforms)]
            if cfg.platforms else [(platform, ref)])
    absent = [each for _, each in runs if not present_locally(each)]
    if absent:
        log.error(f"the daemon does not hold {', '.join(absent)}; nothing was run.\n"
                  f"  this verb runs what a build produced and never pulls: build it first "
                  f"(`build image`), or name the tag you mean with `tag:`")
        return 1
    options: list[str] = []
    if user:
        options += docker.user_args()
    if mount:
        bound = _mount_argv(mount, root)
        if bound is None:
            return 1
        options += bound
    if declared_caches:
        product = context.current().name
        # The instance only where a cache needs it, as `toolchain.invocation` reads it (si#105).
        instance = labinstance.resolve()
        cache_dirs, fault = toolchain.prepare_cache_dirs(declared_caches, product, instance, f"test:image {name}")
        if fault:
            log.error(fault)
            return 1
        options += toolchain.cache_argv(declared_caches, product, instance, cache_dirs)
    options += environment
    outcomes = [(one, each, local_id(each),
                 *_run_once(each, [*(["--platform", one] if one else []), *options], argv, expected, rc,
                            timeout))
                for one, each in runs]
    verdict = next((v for _, _, _, v, _ in outcomes if v != 0), 0)
    if record_path is not None:
        record_path.parent.mkdir(parents=True, exist_ok=True)
        record_path.write_text(json.dumps({
            "image": name, "verdict": verdict,
            "runs": [{"reference": each, "id": id_, "platform": one, "argv": argv, "expected_rc": rc,
                      "rc": got, "verdict": v} for one, each, id_, v, got in outcomes]}, indent=2) + "\n",
            encoding="utf-8")
    return verdict


def _run_once(ref: str, options: list[str], argv: str, expect: str, rc: int,
              timeout: int) -> tuple[int, int | None]:
    """One `docker run` of `ref`: its verdict - 0, or the code `smoke` hands back - and the container's own
    rc, which the verdict record carries (si#344 C.3), None when a run past `timeout` gave none (si#554).

    Named and labelled `simplon.run=<product>`, and removed if the run is interrupted (si#412): an image
    under test is exactly the container nobody knows the lifetime of, and a cancelled job must not leave
    it running into the next one - `docker.stopped_on_interrupt` says why the client dying is not enough.
    The flags sit after `options`, so a line still starts `docker run --rm --platform <p>`.
    """
    name, lifecycle = docker.lifecycle()
    command = ["docker", "run", "--rm", *options, *lifecycle, ref, *shlex.split(argv)]
    with docker.stopped_on_interrupt(name):
        result = run(command, timeout=timeout)
    if result.timed_out:
        docker.remove(name)
        log.error(f"{ref} gave no answer within {timeout} s; its container {name} was removed. An image whose "
                  f"command does not exit (a server) needs an `argv` that does, or a longer `timeout:`")
        return (1, None)
    if result.rc != rc:
        log.error(f"{ref} exited {result.rc}" + (f", and {rc} was expected" if rc else "") + "\n"
                  + _indented(result))
        # `result.rc or 1` and not `result.rc`: when a REFUSAL was expected and the image exited 0, the
        # container's own code is the success this test is refusing to accept, and handing it back would
        # report the failure as green.
        return (result.rc or 1, result.rc)
    if refused := unsaid(ref, result, expect):
        log.error(refused)
        return (1, result.rc)
    log.ok(f"ran {ref}")
    return (0, result.rc)


def _env_argv(env: object) -> list[str] | None:
    """`-e` arguments for `env`, or None after saying which forwarded name the caller does not have.

    A malformed `env` is a ValueError, raised before anything is asked: it is the manifest's shape, and no
    run could have answered it. A value is a string or an integer (YAML reads `0` as one); anything else is
    refused rather than spelled, because `yes` arrives as True and a list has no spelling docker would read.
    """
    if env is None:
        return []
    if not isinstance(env, Mapping):
        raise ValueError(f"env must be a mapping of variable names to values, e.g. `env: {{ NAME: value }}`, "
                         f"got {env!r}")
    out: list[str] = []
    for key, value in env.items():
        if not isinstance(key, str) or not _ENV_NAME.match(key):
            raise ValueError(f"env names {key!r}, which is not an environment variable name "
                             f"(letters, digits and `_`, not starting with a digit)")
        if value is None:
            if key not in os.environ:
                log.error(f"`env:` forwards {key} from the caller's environment, and it is not set there; "
                          f"nothing was run. Set {key}, or give it a value in `env:`")
                return None
            out += ["-e", key]
        elif isinstance(value, str) or (isinstance(value, int) and not isinstance(value, bool)):
            out += ["-e", f"{key}={value}"]
        else:
            raise ValueError(f"env gives {key} the value {value!r}; a value is a string (quote it) or an "
                             f"integer, and a name with no value (`{key}: ~`) is forwarded from the caller")
    return out


def _mount_argv(mount: str, root: Path) -> list[str] | None:
    """`-v <host>:<container>` for a declared mount, or `None` after saying why it is not one.

    The host half is product-relative for `_inside_the_product`'s reason: a manifest that could name an
    absolute path would let one product's command reach into another's tree, and a smoke test is the
    last place that should be possible.
    """
    host, _, target = mount.partition(":")
    if not target or not target.startswith("/"):
        log.error(f"mount '{mount}' is not `<directory>:<absolute path in the container>`")
        return None
    try:
        inside = _inside_the_product(host, "mount", "a smoke run")
    except ValueError as refused:
        log.error(str(refused))
        return None
    path = root / inside
    if not path.is_dir():
        log.error(f"mount '{mount}' names {path}, which is not a directory under {root}")
        return None
    # The line is `hostpath.mount_argv`'s (si#495), which keeps si#201's rule: on the container route
    # an untranslated source mounts an empty directory the daemon creates on the HOST -- rc 0, no
    # message, and a smoke test that proves nothing over a workspace that is not the workspace.
    try:
        return hostpath.mount_argv(root, inside, target)
    except ValueError as refused:
        log.error(str(refused))
        return None


def _indented(result: Result) -> str:
    """What the container said, under the line that reports it - both streams, because an image that
    fails usually says why on the one nobody printed."""
    said = "\n".join(part for part in (result.out.strip(), result.err.strip()) if part)
    return "\n".join(f"  {line}" for line in said.splitlines()) if said else "  (it said nothing)"


def unsaid(subject: str, result: Result, expect: str) -> str | None:
    """si#1264: the refusal when `expect` is not on `result`'s stdout; None when it is, or when none was given.

    `expect:` SEARCHES STDOUT, AND ONLY STDOUT, in all three run-and-expect commands (`test:image`, `test:file`,
    `test:host-file`), and this is the one wording they share. The refusal names the stream it searched, shows
    each stream under its own name, and says so when the text stood on stderr: firn's `gen` prints its summary
    there, and the refusal used to show that text among both streams, unlabelled, while saying it was missing.
    A refusal that shows what it claims is absent, without saying why it did not count, is decoration.

    Matching stays on stdout (Marco, 2026-12-18): matching both streams and an `expect_stream:` parameter were
    not taken, because no product needs them (firn compares the tree `gen` writes, si#1249). Reopened by a
    product whose tool prints its only success text on stderr and leaves no tree or file to compare.
    """
    if not expect or expect in result.out:
        return None
    where = "\n  found on stderr; `expect:` searches stdout" if expect in result.err else ""
    return (f"{subject} exited {result.rc} and did not print what was expected on stdout, the stream `expect:` "
            f"searches.\n  expected to find: {expect}{where}\n" + _streams(result))


def _streams(result: Result) -> str:
    """Both streams, each under its own name, so a reader sees which one a line came from."""
    def shown(text: str) -> str:
        return "\n".join(f"    {line}" for line in text.strip("\n").rstrip().splitlines()) or "    (nothing)"
    return f"  stdout:\n{shown(result.out)}\n  stderr:\n{shown(result.err)}"


def release(name: str = "", tag: str = "", archive: str = "", dry_run: bool = False,
            also: list[str] | None = None, record: str = "") -> int:
    """Publish the container image `name` declares: log in, push, and CHECK THE REGISTRY HAS IT.

    Builds nothing. `build` and `release` are two of the five verbs and stay two commands, so a product
    that builds an image for a smoke test never accidentally publishes it; a product that wants both in
    one step declares an aggregate over them, which is where an ordering belongs.

    `archive` (si#789) names the `directory` artifact an un-narrowed `build:image` wrote the OCI archive of the
    index and its digests into: the release then publishes that archive as it is (`_release_archive`), with no
    daemon and no second bake, so it can run in a job of its own on a machine that built nothing.

    THE TAG OF A RELEASE VERSION STAYS (si#1460, `_kept`): `vX.Y.Z` that the registry has already is not pushed again, and is red
    when what is here is another image. Every other tag moves.

    `dry_run` runs every check a push needs, and pushes nothing and logs in nowhere.

    `also` (si#994, Marco 2026-12-08, sub-choice ii) names further tags of the SAME bytes: once the push under
    the resolved tag is read back, each is set in the registry on the digest that reference serves (`set_aliases`),
    so `latest` beside `sha-<7>` is one build, one test and one evidence check, not a second bake whose
    platform digests would differ (si#789's measurement). The evidence rule (si#938) is asked about the one
    reference it ran; an alias names no new bytes.

    `record` (si#916) names the `file` artifact the reference and the index digest the registry holds are
    written to once the push is read back, for `release:pin-pr`. A rehearsal writes it too, marked as one and
    without a digest, so the hand-off to the next job holds on a dry run. An earlier run's record is removed
    first, so a failed push leaves none behind.
    """
    aliases = movable_aliases("release:image", name, tag.strip(), also, dry_run=dry_run)
    if aliases is None:
        return 1
    out = _record_path(context.current().manifest_data(), record) if record else None
    if out is not None:
        out.unlink(missing_ok=True)
    if archive:
        cfg, root = _declared_for(name, "release:image")
        archive_dir = _archive_directory(context.current().manifest_data(), archive, root, "release:image")
        return _release_archive(cfg, name, root, tag, archive_dir, dry_run, aliases, out)
    docker.ensure_docker()
    cfg, root = _declared_for(name, "release:image")
    # The same derivation the build used, so the two commands name one reference without the number being
    # typed twice - and a checkout that has moved since the build says so, by naming a tag that is not on
    # this machine, rather than by publishing the wrong one.
    derived = derived_arguments(cfg, root, tag)
    resolved = resolve_tag(cfg, tag, {**derived, **cfg.build_args}.get(VERSION_ARG, ""))
    ref = reference(cfg, resolved)
    if not aliases_hold("release:image", name, resolved, aliases):
        return 1

    if cfg.platforms:
        # si#347: the manifest list is pushed out of the builder, not out of the daemon, but the daemon
        # holding every platform is what proves the build ran for this tag - and what keeps the push an
        # export from a warm cache rather than a build nobody asked this command to do.
        absent = [platform for platform in cfg.platforms
                  if not present_locally(platform_reference(ref, platform))]
        if absent:
            log.error(f"{ref} has not been built on this machine for {', '.join(absent)}, so there is "
                      f"nothing to push - run `build image` WITHOUT `platform:`, so every declared "
                      f"platform is built, with the same --tag. A release publishes all of "
                      f"{', '.join(cfg.platforms)} or none of them")
            return 1
        if not _recorded_for_every_platform(cfg, name, ref):
            return 1
    elif not present_locally(ref):
        log.error(f"{ref} is not on this machine, so there is nothing to push - run the build first "
                  f"(`build:image`, with the same --tag)")
        return 1
    if _untested(name, [platform_reference(ref, each) for each in cfg.platforms] if cfg.platforms else [ref]):
        return 1

    # The read-back's tool is provisioned BEFORE anything is pushed. A host that cannot get oras must
    # learn it here, not after an image is in a registry with no way to confirm that it is.
    try:
        githubpackages.require_oras()
    except githubpackages.PackageError as failure:
        log.error(f"the push would not be verifiable, so it was not attempted: {failure}")
        return 1

    if dry_run:
        if _kept(ref, lambda there: _other_in_the_daemon(cfg, name, ref, there), rehearsal=True):
            return 1
        log.ok(f"dry run: {ref} is built, recorded and tested as a push needs it; nothing was pushed"
               + _also_said(cfg, aliases))
        return _recorded(out, ref, "", rehearsal=True)
    pushed = _credentialed(cfg, ref, githubpackages.docker_login,
                           lambda: _push(cfg, name, root, ref, derived) or set_aliases(ref, aliases)
                           or _package_holds(cfg, ref))
    if pushed != 0 or out is None:
        return pushed
    return _recorded(out, ref, _read_back_digest(ref), rehearsal=False)


#: si#994: an OCI tag (the distribution spec's grammar), which is what each `also:` entry is set as.
_TAG = re.compile(r"[A-Za-z0-9_][A-Za-z0-9._-]{0,127}\Z")


def movable_aliases(coordinate: str, name: str, tag: str, also: Sequence[str] | None, *,
                    dry_run: bool = False) -> list[str] | None:
    """The `also:` tags this publish of `tag` may set, each once: all of them, none, or None after saying why the
    question has no answer, before anything is pushed. `release:image` and `release:artifact` (si#1163) ask it.

    si#1193: an `also:` name is a constant, so every release moves it - a "latest" pointer, which only the newest
    line moves. The versioned tag is published either way; for a tag that is no release version (vX.Y.Z) there is no
    line to compare, so it always moves them."""
    aliases = list(dict.fromkeys(also or ()))
    if not aliases or not release_task.VERSION.fullmatch(tag):
        return aliases
    latest = release_task.newest(tag, dry_run=dry_run)
    if latest is None:
        log.error(f"{coordinate} '{name}': whether {tag} may move {', '.join(aliases)} has no answer, so "
                  f"nothing was pushed")
        return None
    if not latest:
        log.warn(f"{coordinate} '{name}': {tag} is not the newest release, so {', '.join(aliases)} "
                 f"{'is' if len(aliases) == 1 else 'are'} not moved - only the newest line publishes latest "
                 f"(si#1193); {tag} itself is published")
        return []
    return aliases


def aliases_hold(coordinate: str, name: str, resolved: str, aliases: Sequence[str]) -> bool:
    """True when every `also:` entry can be set as a tag beside `resolved`; False after saying which cannot,
    before anything is pushed. The resolved tag itself is refused, because the alias would set nothing and a
    reader of the manifest would take it for a second tag."""
    wrong = [alias for alias in aliases if not isinstance(alias, str) or not _TAG.match(alias)]
    if wrong:
        log.error(f"{coordinate} '{name}': `also:` names {', '.join(repr(a) for a in wrong)}, which is no tag a "
                  f"registry takes (letters, digits, `_`, `.`, `-`, at most 128, not starting with `.` or `-`), so "
                  f"nothing was pushed")
        return False
    if resolved in aliases:
        log.error(f"{coordinate} '{name}': `also:` names '{resolved}', the tag this release publishes under "
                  f"anyway, so the alias would set nothing - take it out of `also:`; nothing was pushed")
        return False
    return True


def _also_said(cfg: Image, aliases: Sequence[str]) -> str:
    """The dry run's word on the aliases it would set, "" for none."""
    if not aliases:
        return ""
    return f", and {', '.join(reference(cfg, alias) for alias in aliases)} would name the same digest"


def _record_path(document: Mapping[str, Any], record: str) -> Path:
    """The path of the `pushed` artifact `record` names (si#916). Handed the DOCUMENT, so the refusal census walks
    it (si#928)."""
    ctx = context.current()
    section = document.get(SECTION) or {}
    if record not in section:
        raise ValueError(f"no artifact '{record}' in {ctx.manifest_path.name}'s `{SECTION}:` section; "
                         f"declared are: {', '.join(sorted(section)) or '(none)'}")
    entry = artifactsection.entry(section, record, artifactschema.PushedEntry, ctx.manifest_path.name,
                                  "release:image", param="record")
    return ctx.root / str(entry.path)


def _read_back_digest(ref: str) -> str:
    """The digest the registry serves for `ref`, asked with oras (provisioned before the push); "" when it could
    not be read, which `_recorded` refuses rather than writing a record without one (si#916) and `set_aliases` refuses
    rather than setting an alias by tag (si#994)."""
    return _descriptor_digest(run(["oras", "manifest", "fetch", "--descriptor", ref], timeout=limits.ORAS, terminal=False))


def _descriptor_digest(fetched: Result) -> str:
    """The digest in what `oras manifest fetch --descriptor` answered; "" when there is none to read."""
    try:
        return str(json.loads(fetched.out).get("digest") or "") if fetched.ok else ""
    except (ValueError, AttributeError):
        return ""


def set_aliases(ref: str, aliases: Sequence[str]) -> int:
    """si#994: tag the digest `ref` serves, as read back from the registry, under each alias, and read every
    alias back against that digest. Run inside the push's credential scope, after its read-back, so an alias
    is only ever set on bytes that are published, tested and checked.

    By digest, not by `ref`: between the push and the tag another run could move `ref`, and an alias set by
    tag would follow it. A red alias leaves the primary published: the message says so and names the command
    that sets the alias by hand."""
    if not aliases:
        return 0
    digest = _read_back_digest(ref)
    if not digest:
        log.error(f"{ref} is published, but its digest could not be read back, so {', '.join(aliases)} was not "
                  f"set - an alias set by tag could name other bytes")
        return 1
    repository = ref.rsplit(":", 1)[0]
    pinned = f"{repository}@{digest}"
    log.info(f"tagging {pinned} as {', '.join(aliases)}")
    # Bounded like every oras call here: a tag that hangs is no verdict.
    tagged = run(["oras", "tag", pinned, *aliases], timeout=limits.ORAS, terminal=False)
    if not tagged.ok:
        log.error(f"{ref} is published, but `oras tag` failed ({tagged.err.strip() or f'rc={tagged.rc}'}), so "
                  f"{', '.join(aliases)} may not name it - set them by hand: oras tag {pinned} {' '.join(aliases)}")
        return 1
    for alias in aliases:
        aliased = f"{repository}:{alias}"
        there = _read_back_digest(aliased)
        if there != digest:
            log.error(f"`oras tag` exited 0, but {aliased} names {there or 'nothing readable'}, not {digest} - the "
                      f"alias does not serve what was published under {ref}")
            return 1
    log.ok(f"{', '.join(f'{repository}:{alias}' for alias in aliases)} name {digest}, the bytes of {ref}")

    return 0


def _package_holds(cfg: Image, ref: str) -> int:
    """si#1127 (Marco, 2026-12-14): after the push, ask GitHub which repository the ghcr.io package is linked to
    and what its visibility is; 0, or 1 after saying why.

    THE LINK, ALWAYS, with no manifest key. A package takes the access of the repository it is linked to, and
    GHCR links it through `org.opencontainers.image.source` - which an image built FROM another inherits (firn's
    names marcozwyssig/firn). The package must be linked to THIS repository: `GITHUB_REPOSITORY`, else origin's,
    as `github.where` reads it. An answer naming no repository is refused for a public package. For a PRIVATE one
    GitHub names none to the run's own GITHUB_TOKEN even when it is linked (firn's v0.27.0 release, run 49426352391,
    refused a package linked to marcozwyssig/firn), so there the link is NOT judged: a warning, never reported as
    held, and a declared visibility is still held. The cost, accepted by Marco on 2026-12-15: a private package
    linked to nothing (cleon-firn's of 2026-12-12) is only a warning now.

    THE VISIBILITY only when the entry declares `visibility:`; without it the visibility is reported and not
    judged. A question GitHub did not answer is red, never fine: the publish is unproven.

    Asked with GitHub's packages API and not with ghcr.io's anonymous token endpoint (`portainer.ghcr_visibility`):
    the link is only in the API, and the one answer that carries it carries the visibility too, so a second probe
    would be a second source that could disagree. Measured 2026-12-14 with simplon's GITHUB_TOKEN in Actions
    (`packages: write`): 200 with `visibility` and `repository` for its own package.

    A registry that is not ghcr.io has no such package: said, and 0."""
    host = githubpackages.registry_host(cfg.registry)
    if host != GHCR:
        log.info(f"{host} is not {GHCR}, so {ref} has no GitHub package whose linked repository or visibility "
                 f"could be checked")
        return 0
    path = f"{cfg.registry.rstrip('/')}/{cfg.repository.strip('/')}".split("/", 1)[1]
    owner, _, package = path.partition("/")
    try:
        expected, api = github.where(gitops.origin_url())
        found = github.container_package(owner, package, api)
    except github.Unanswered as why:
        log.error(f"{ref} is published, but which repository the package {GHCR}/{path} is linked to could not be "
                  f"read, so the publish is unproven: {why}")
        return 1
    page = found.html_url or f"the package {GHCR}/{path} on GitHub"
    label = f"org.opencontainers.image.source=https://github.com/{expected}"
    unnamed = not found.repository and found.visibility == "private"
    if unnamed:
        # si#1127 follow-up (firn v0.27.0, run 49426352391): for a PRIVATE package GitHub names no repository to the
        # run's own GITHUB_TOKEN even when the package is linked, so none named is unknown here, not "linked to
        # nothing" - said as such, never reported as held, and the declared visibility is still held below
        log.warn(f"{ref} is published; which repository the private package {GHCR}/{path} is linked to is NOT "
                 f"judged: GitHub names none to this run's token for a private package, linked or not. Check once "
                 f"that {page} names {expected} under Package settings, or set `LABEL {label}` in the Dockerfile")
    elif (found.repository or "").lower() != expected.lower():
        said = (f"linked to {found.repository}, not {expected} - a label naming another repository is usually "
                f"inherited from a base image" if found.repository else
                f"linked to no repository this run's token can see, and this release is {expected}'s")
        log.error(f"{ref} is published, but the package {GHCR}/{path} is {said}. A package takes the access of the "
                  f"repository it is linked to.\n"
                  f"  connect it once: open {page}, Package settings, and connect the repository {expected}.\n"
                  f"  so the image names its repository itself: set `LABEL {label}` in the Dockerfile, or pass "
                  f"`--label {label}` at build")
        return 1
    if cfg.visibility and found.visibility != cfg.visibility:
        log.error(f"{ref} is published, but the package {GHCR}/{path} is {found.visibility}, and the entry declares "
                  f"`visibility: {cfg.visibility}` - open {page}, Package settings, and change its visibility to "
                  f"{cfg.visibility}, or change the entry if {found.visibility} is meant")
        return 1
    judged = "as declared" if cfg.visibility else "not judged: declare `visibility:` on the entry to hold it"
    link = "linked to a repository not judged" if unnamed else f"linked to {found.repository}"
    log.ok(f"the package {GHCR}/{path} is {link} and {found.visibility} ({judged})")
    return 0


def _recorded(out: Path | None, ref: str, digest: str, *, rehearsal: bool) -> int:
    """si#916: write the `record` artifact after a push or a rehearsal that succeeded; 0, or 1 after saying why.

    A real push whose digest could not be read back writes no record and is red: a pin moved to "some digest" is
    the defect the record exists to prevent. Nothing to write (`out` None) is 0."""
    if out is None:
        return 0
    if not rehearsal and not digest:
        log.error(f"{ref} is published, but its digest could not be read back, so no record was written for the "
                  f"pin - read it with `oras manifest fetch --descriptor {ref}` and rerun")
        return 1
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"reference": ref, "digest": digest, "rehearsal": rehearsal}, indent=2) + "\n",
                   encoding="utf-8")
    log.info(f"recorded {'the rehearsal of ' if rehearsal else ''}{ref}{'@' + digest if digest else ''} in {out}")
    return 0


def _credentialed(cfg: Image, ref: str, login: Callable[..., None], push: Callable[[], int]) -> int:
    """`push()` inside the credential the registry takes: for GitHub Packages, `login` with this kernel's token
    in a config that ends with the push; for any other registry, the credential the operator stored."""
    host = githubpackages.registry_host(cfg.registry)
    if githubpackages.is_github_packages(cfg.registry):
        # si#443: the job's token is logged in to a config that ends with this publish, so no expired
        # credential is left in the runner's own config to deny the next public pull.
        with githubpackages.scoped_credentials():
            try:
                login(cfg.registry)
            except githubpackages.PackageError as failure:
                # Caught rather than allowed to propagate: this message is the fix (it names `gh auth
                # refresh` and the two scopes), and a traceback would bury it under a stack from a wrapper
                # the reader did not write. Acceptance 4's second half - a missing scope names the command
                # that sets it.
                log.error(str(failure))
                return 1
            return push()
    else:
        # A GITHUB token goes to GITHUB and nowhere else. `registry:` is a manifest key, so a product
        # writing `registry: registry.example.com/team` would otherwise have this command mint a GitHub PAT
        # and hand it to a third party - and then answer the 401 with `gh auth refresh`, advice that
        # means nothing there. The module this credential comes from exists because a token leaked once;
        # sending it to whatever host a YAML file names is the same mistake with more steps.
        #
        # si#200 added the second half of that sentence. Refusing to MINT a credential left the push with
        # none, and it went out anyway: docker answered `denied: requested access to the resource is
        # denied`, which names neither the host nor the account nor the fix. So the stored credential is a
        # PRECONDITION now, checked before anything is pushed and answered by naming the host and the one
        # command that authorises it. The kernel still holds no secret for this host - it reads no token,
        # writes no config and logs nobody in; it only declines to push into a registry that is going to
        # refuse it. Rejected on the way: a DOCKERHUB_TOKEN read here. It would put a second registry
        # secret into the process that `is_github_packages` exists to keep down to one, for no gain over
        # `docker login`, which every CI already has an action for.
        if not docker.has_stored_login(host):
            log.error(f"no credential for {host}, so {ref} was not pushed - the push would have been "
                      f"answered by `denied: requested access to the resource is denied`.\n"
                      f"  run `docker login {host}` first (in CI: log in with the registry's own token, "
                      f"never with a GitHub one).\n"
                      f"  this kernel mints a token for GitHub Packages and for nothing else, on "
                      f"purpose - see simplon.adapters.githubpackages.is_github_packages")
            return 1
        log.info(f"{host} is not GitHub Packages, so no GitHub token is minted for it - the push uses "
                 f"the credential `docker login {host}` has already stored")
    return push()


def _untested(name: str, refs: Sequence[str]) -> bool:
    """True, after saying which, when a reference about to be pushed is not what the bound evidence ran
    (si#439), by the one rule every release applies (`results.untested`, si#938): no evidence bound refuses,
    and every run naming a reference must carry the daemon id it has NOW. Both are compared in one daemon, so
    the id means the same on either image store."""
    return results_mod.refused_untested(
        f"release:image '{name}'", [(ref, {local_id(ref)} - {""}) for ref in refs],
        "run `test image` with the same --tag, then release again")


def _kept(ref: str, other: Callable[[str], str | None], *, rehearsal: bool = False) -> int | None:
    """si#1460: the tag of a release version stays on the image it was first pushed with, as PyPI keeps a version's first
    wheel. None when `ref` is to be pushed: the registry does not have it, or it is no release version (`latest`, `sha-<7>`)
    and goes on moving. 0 when the registry has it with this very image, so nothing is pushed; 1, after saying why, when it
    has another one, or when it does not say.

    `other` is asked with the digest the registry names: "" when that is the image at hand, what is at hand when it is
    another, None when that could not be found out. A `rehearsal` is logged in nowhere, so an answer it does not get
    is said and is not red: the release asks again."""
    if not release_task.VERSION.fullmatch(ref.rpartition(":")[2]):
        return None
    asked = run(["oras", "manifest", "fetch", "--descriptor", ref], timeout=limits.ORAS, terminal=False)
    if not asked.ok and not asked.timed_out and asked.err.strip().endswith(f"{ref}: not found"):
        if rehearsal:
            log.info(f"{ref} is not in the registry yet, so the release pushes it")
        return None
    digest = _descriptor_digest(asked)
    here = other(digest) if digest else None
    if here is None:
        said = f"whether the registry has another image under {ref} already has no answer ({asked.err.strip() or 'nothing readable'})"
        if rehearsal:
            log.warn(f"{said}. A rehearsal is logged in nowhere; the release asks again, logged in")
            return None
        log.error(f"{said}, so nothing was pushed: the tag of a version stays on the image it was first pushed with")
        return 1
    if not here:
        log.ok(f"{ref} is in the registry already as {digest}, with the image that is here, so "
               f"{'the release pushes nothing' if rehearsal else 'nothing is pushed'} and the tag stays")
        return 0
    log.error(f"{ref} is in the registry already as {digest}, and what is here is another image: {here}.\n"
              f"  The tag of a version stays on the image it was first pushed with, so "
              f"{'the release would push nothing' if rehearsal else 'nothing was pushed'}. A build gives other bytes each time: "
              f"re-run the failed jobs only of the run that pushed it, where the build is a job of its own and is not made again, or "
              f"release the next version")
    return 1


def _other_in_the_daemon(cfg: Image, name: str, ref: str, digest: str) -> str | None:
    """`_kept`'s question about an image in the daemon. The daemon's id is the digest of its config or of its manifest, by
    image store. Of several platforms each one's manifest is compared and not the index, which names when it was baked."""
    fetched = run(["oras", "manifest", "fetch", f"{ref.rpartition(':')[0]}@{digest}"], timeout=limits.ORAS, terminal=False)
    if not fetched.ok:
        return None
    if cfg.platforms:
        there = index_manifests(fetched.out) or {}
        return "; ".join([*digest_mismatches(cfg.platforms, there, read_built(name, ref)),
                          *(f"{each}: the registry holds it, and it is not declared here" for each in sorted(there)
                            if not any(each == own or each.startswith(own + "/") for own in cfg.platforms))])
    try:
        config = json.loads(fetched.out).get("config") or {}
    except (ValueError, AttributeError):
        return None
    here = local_id(ref)
    return "" if here and here in (digest, config.get("digest")) else here or "one whose id the daemon does not say"


def _size(ref: str) -> int:
    """The bytes of a local image, more than a push of it sends. Where the daemon does not say, those of a large one: the push says why."""
    said = run(["docker", "image", "inspect", "--format", "{{.Size}}", ref], timeout=60.0, terminal=False)
    return int(said.out) if said.ok and said.out.strip().isdigit() else 4_000_000_000


def _push(cfg: Image, name: str, root: Path, ref: str, derived: Mapping[str, str]) -> int:
    """`release`'s push and its read-back, run inside whatever credential scope the caller opened."""
    kept = _kept(ref, lambda there: _other_in_the_daemon(cfg, name, ref, there))
    if kept is not None:
        return kept
    if cfg.platforms:
        return _push_platforms(cfg, name, root, ref, derived)

    log.info(f"pushing {ref}")
    rc = stream(["docker", "push", ref], cwd=str(root), timeout=limits.upload(_size(ref)))
    if rc != 0:
        # The scope advice is a HINT, tied to a host and a condition, not a diagnosis appended to every
        # failure. A push fails on a full disk and a dead network too, and a message that says the same
        # thing whatever happened says nothing at all.
        advice = ("\nif the registry refused it rather than the network, the usual cause on GHCR is a "
                  "token without the package scopes:\n" + githubpackages.scope_advice()
                  if githubpackages.is_github_packages(cfg.registry) else "")
        log.error(f"docker push {ref} failed (rc={rc}; see output above){advice}")
        return rc

    try:
        there = published(ref)
    except githubpackages.PackageError as failure:
        log.error(f"{ref} was pushed, but the publish could not be verified: {failure}")
        return 1
    if not there:
        log.error(f"docker push exited 0 but {ref} is not in the registry. either the tag was not "
                  f"stored or the registry could not be asked - both mean the publish is unproven, and "
                  f"an unproven publish is what this check exists to stop being reported as done")
        return 1
    log.ok(f"published {ref}")
    return 0


# --- si#347: one image, several platforms, one manifest list -------------------------------------------
#
# WHY BUILDX BAKE, AND NOT `docker buildx build`. firn's Dockerfile starts `FROM` an image the same manifest
# declares and nobody publishes. The classic builder resolves that in the daemon; a buildx builder with the
# docker-container driver - the only kind that can produce a manifest list on a daemon without the
# containerd image store - cannot see the daemon at all, so the dependency has to be SUPPLIED, per
# platform. `docker buildx build --build-context name=...` takes a registry image, a directory or an OCI
# layout, and each of those means building and exporting the dependency once per platform by hand. A bake
# target can instead name another target (`target:toolchain`), and bake then builds the dependency for
# exactly the platforms the dependent asks for, inside the same builder, with no tag and no output - so
# it is never pushed anywhere. Measured 2026-10-10 against a local registry:2 with buildx v0.38.0: a
# `FROM ghcr.io/example/demo-toolchain:25` resolved through `contexts:` without a single request to ghcr,
# and the arm64 stage ran on the arm64 toolchain.
#
# WHY THE BUILD LOADS ONE IMAGE PER PLATFORM. A daemon with the classic image store cannot hold a manifest
# list, and whether a host has the containerd store is the host's business - an answer that depends on
# which host asked is the shape this module refuses everywhere else. So `build:image` loads each platform
# into the daemon under its own reference (`<ref>-linux-arm64`), which every daemon can hold; `test:image`
# runs each of those under `--platform`; and the host's own platform is also tagged under the plain
# reference, so everything that runs the image by name keeps running it. `release:image` then pushes the
# manifest list out of the builder, where the cache from the build makes it an export rather than a
# second build. Measured 2026-10-10 through these very functions, on an x86_64 host with a fresh
# `simplon` builder: `build:image` for linux/amd64 + linux/arm64 with the dependency baked alongside took
# 7.6s cold; `test:image` ran both platforms in 0.5s (`uname -m` said x86_64 and aarch64); `release:image`
# pushed the list in 1.0s, every step CACHED, and the dependency's repository was never created in the
# registry. An index re-tagged with only amd64 was read back as missing linux/arm64 - the tag-only probe
# answers rc 0 for that same reference.
#
# EMULATION IS WARNED ABOUT AND NEVER REGISTERED - AND REFUSED ONLY WHERE THE PRODUCT RUNS THE IMAGE.
# Registering binfmt handlers is a privileged `docker run` that changes the host KERNEL for every process on
# it until reboot - on a shared self-hosted runner that is a decision for whoever owns the machine, of the
# same kind as `runner:disk-hygiene`, which this catalogue also leaves to a person. A blanket refusal
# would be an expression rule with no measured cause: a Dockerfile that cross-compiles with
# `FROM --platform=$BUILDPLATFORM` needs no emulator at all and would be refused for nothing. So the
# builder's own platform list is read, a platform it cannot run is named with the one command that
# registers it, and a failed build repeats that command.
# si#546 measured the cause the blanket refusal lacked: firn's arm64 bake PASSED without a registration and
# the first run of the image failed 46 minutes later. So an image a `test:image` command runs on a platform
# (`run_platforms`) is probed with a real run before the build, and refused when the host cannot run it.
# For arm64 that command is `runner:arm64` (si#358): the same person, the same root, but a recipe that
# survives a reboot on a VM and an LXC alike instead of a paragraph each runner owner re-derives.

#: The buildx builder the kernel creates and uses BY NAME, so it never changes which builder is a
#: developer's current one (`docker buildx use` is never run).
BUILDER = "simplon"


def context_name(cfg: Image, version: str = "") -> str:
    """The name a Dockerfile's FROM uses for a declared image: its own reference, under the tag it would
    be built under - its constant `tag:`, else the derived VERSION (`resolve_tag`'s order)."""
    return reference(cfg, resolve_tag(cfg, "", version))


def platform_reference(ref: str, platform: str) -> str:
    """`ghcr.io/o/app:1.0-linux-arm64` - where the daemon holds ONE platform of a multi-platform image."""
    return f"{ref}-{platform.replace('/', '-')}"


def platform_target(name: str, platform: str) -> str:
    """The bake target that builds `platform` alone and loads it into the daemon."""
    return f"{name}__{platform.replace('/', '_')}"


def dependencies(cfg: Image) -> list[tuple[str, Image]]:
    """Every image `cfg` is built from, transitively, each once, dependencies before their dependents."""
    out: list[tuple[str, Image]] = []

    def visit(image_: Image) -> None:
        for dep_name, dep in image_.contexts:
            visit(dep)
            if dep_name not in (name for name, _ in out):
                out.append((dep_name, dep))

    visit(cfg)
    return out


def file_contexts(cfg: Image, root: Path) -> dict[str, str]:
    """{name: the file's directory} for each `kind: file` context (si#343)."""
    return {name: str((root / path).parent) for name, path in cfg.files}


def directory_contexts(cfg: Image, root: Path) -> dict[str, str]:
    """{name: the directory} for each `build_contexts:` entry (si#664)."""
    return {name: str(root / path) for name, path in cfg.directories}


def _target_contexts(cfg: Image, version: str, root: Path) -> dict[str, str]:
    return {**{context_name(dep, version): f"target:{dep_name}" for dep_name, dep in cfg.contexts},
            **file_contexts(cfg, root), **directory_contexts(cfg, root)}


def archive_target(name: str) -> str:
    """The bake target that writes every platform of `name` into one OCI archive (si#789)."""
    return f"{name}__oci"


def bake_definition(cfg: Image, name: str, ref: str, derived: Mapping[str, str], root: Path,
                    platform: str = "", archive: Path | None = None, *, staging: Path, part: bool = False,
                    served: Mapping[str, Sequence[str]] | None = None) -> dict:
    """The bake file for `cfg`: its dependencies, the pushing target `name`, and one loading target per
    platform. Pure.

    Every target is written out in full rather than through bake's `inherits`, so the file in
    `<output>/docker/` reads as what ran without its reader knowing bake's merge rules. A dependency is
    built for THE DEPENDENT's platforms, not for any it declares itself, and carries no tag and no output:
    it exists only as an input, so nothing can publish it.

    `platform` narrows EVERY target - the dependencies too - to that one platform (si#355): a narrowed
    build that still baked its contexts for each declared platform paid for, and needed an emulator for,
    exactly what `platform:` exists to avoid. Without it every declared platform is baked, as a release needs.

    `archive` is the directory an un-narrowed build writes `<name>.oci.tar` into (si#789): one more target,
    every platform, `type=oci`, baked in the same invocation as the loading targets so the archive and the
    images `test image` runs are one build. A narrowed build writes none - it is not the image a release
    publishes - unless it is a `part` of it (si#1321), and then of its own platform.

    `staging` is the directory `stage` wrote each target's Dockerfile copy into (si#964): every target bakes
    from its copy, whose sibling `.dockerignore` keeps the declared outputs out of its context.

    `served` are the `--secret` values of the package server by image (si#1054). They name files, never the address.
    """
    chosen = [platform] if platform else list(cfg.platforms)
    trees = {name_: _tree_argument(image_, root, derived) for name_, image_ in ((name, cfg), *dependencies(cfg))}

    def target(name_: str, image_: Image) -> dict:
        body: dict = {"context": str(root / image_.context),
                      "dockerfile": str(staged_dockerfile(staging, name_, image_)),
                      "platforms": list(chosen), "args": {**derived, **trees[name_], **image_.build_args}}
        if image_.contexts or image_.files or image_.directories:
            body["contexts"] = _target_contexts(image_, derived.get(VERSION_ARG, ""), root)
        if specs := [*secret_specs(image_), *(served or {}).get(name_, ())]:
            body["secret"] = specs
        return body

    targets = {dep_name: target(dep_name, dep) for dep_name, dep in dependencies(cfg)}
    targets[name] = {**target(name, cfg), "tags": [ref], "output": ["type=registry"]}
    for each in chosen:
        targets[platform_target(name, each)] = {
            **target(name, cfg), "platforms": [each],
            "output": [f"type=docker,name={platform_reference(ref, each)}"]}
    if archive is not None and (part or not platform):
        targets[archive_target(name)] = {**target(name, cfg), "tags": [ref],
                                         "output": [f"type=oci,dest={archive / ARCHIVE.format(name=name)}"]}
    return {"target": targets}


def write_bake(definition: dict, name: str) -> Path | None:
    """Write the bake file under `<output>/docker/`, or say why it could not be and return None. Unlike
    `record`, a failure here IS red: the build reads this file."""
    try:
        directory = outputs.for_kind("docker")
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / f"bake-{name}.json"
        path.write_text(json.dumps(definition, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        return path
    except (OSError, RuntimeError, ValueError) as broken:
        log.error(f"the bake file for image '{name}' could not be written, so nothing was built: {broken}")
        return None


def builder_platforms(text: str) -> set[str] | None:
    """The platforms builder `BUILDER` can run, out of `docker buildx ls --format json` (one JSON object
    per line), or None when the answer does not say."""
    for line in text.splitlines():
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if isinstance(entry, dict) and entry.get("Name") == BUILDER:
            found = {str(platform) for node in entry.get("Nodes") or [] if isinstance(node, dict)
                     for platform in node.get("Platforms") or []}
            return found or None
    return None


def missing_platforms(declared: Iterable[str], found: Iterable[str]) -> list[str]:
    """The declared platforms `found` does not carry, in declared order. Pure.

    A declared `linux/arm64` is carried by a `linux/arm64/v8`: a registry or a builder may add the variant
    the declaration left implicit. The reverse does not hold - `linux/arm/v7` is not `linux/arm/v6`.
    """
    have = set(found)
    return [platform for platform in declared
            if not any(f == platform or f.startswith(platform + "/") for f in have)]


def _emulation_command(platforms: Iterable[str]) -> str:
    """The command that registers an emulator for `platforms`. For arm64 alone it is the support command
    (si#358), which survives a reboot on a VM and an LXC alike; otherwise the one-boot `docker run`."""
    arches = ",".join(dict.fromkeys(platform.split("/")[1] for platform in platforms))
    if arches == "arm64":
        return (f"sudo <product>.sh support runner arm64   (for this boot only: "
                f"docker run --privileged --rm {BINFMT_IMAGE} --install arm64)")
    return f"docker run --privileged --rm {BINFMT_IMAGE} --install {arches}"


def _emulation_advice(unrunnable: list[str]) -> str:
    if not unrunnable:
        return ""
    return (f"\n  the builder could not run {', '.join(unrunnable)} before the build started, so if the "
            f"output above says `exec format error` this host has no emulator for it. Register one - a "
            f"privileged act on the whole host, which is why simplon does not do it for you:\n"
            f"    {_emulation_command(unrunnable)}\n"
            f"  then `docker buildx rm {BUILDER}`, so the builder is created again and sees it")


def ensure_builder() -> bool:
    """Builder `BUILDER` exists and is bootstrapped, creating it when it does not; False, said, when not.

    buildx is DEMANDED, not provided. Unlike oras it is a docker CLI plugin and has to sit where that
    CLI looks; the static CLI `simplon.adapters.docker` bootstraps carries none, so the refusal names the two
    places one comes from.

    Shared with `runner:arm64` (si#358), which has to ask the SAME builder a build uses - a check
    against any other builder would answer a question nobody's build asks.
    """
    if not run(["docker", "buildx", "version"]).ok:
        log.error("a multi-platform image is built with `docker buildx`, and this docker has no buildx "
                  "plugin. Install it: the `docker-buildx-plugin` package from Docker's repository, or "
                  "docker/setup-buildx-action in a workflow. The static docker CLI simplon can bootstrap "
                  "carries no plugins.")
        return False
    if not run(["docker", "buildx", "inspect", "--bootstrap", BUILDER]).ok:
        log.info(f"no buildx builder '{BUILDER}' yet; creating it with the docker-container driver, the "
                 f"one that can produce a manifest list on any daemon")
        create = _create_builder()
        created = run(create)
        # TWO RUNS CAN GET HERE AT ONCE - two jobs on one daemon that both found no builder - and the one
        # that loses the race is told `existing instance`. That is not a failure of anything this run
        # needs, so the builder is asked about once more before the answer is red.
        if not created.ok and not run(["docker", "buildx", "inspect", "--bootstrap", BUILDER]).ok:
            log.error(f"`{' '.join(create)}` failed, so nothing was built: "
                      f"{(created.err or created.out).strip() or '(it said nothing)'}")
            return False
        if not created.ok:
            log.info(f"builder '{BUILDER}' was created meanwhile by another run; using it")
    ready = _runs_the_pinned_image() and _resolver_passed_through()
    if ready:
        _let_others_in()
    return ready


def _create_builder(*more: str) -> list[str]:
    """The command that makes the builder, with BuildKit at the kernel's pin (si#1399): without `image=` buildx takes
    `moby/buildkit:buildx-stable-1`, which names another BuildKit after each of its releases."""
    return ["docker", "buildx", "create", "--name", BUILDER, "--driver", "docker-container", "--driver-opt", "network=host",
            "--driver-opt", f"image={pins.image('buildkit')}", "--bootstrap", *more]


#: Every build of this machine holds this file while it uses the builder. Who finds nobody there holds it alone until the
#: builder is right, so of two builds that start together one makes it and the other waits.
#: Below /tmp and not in a cache, because the daemon's users and runners each have a cache of their own. A run inside a
#: container has its own /tmp and shares nothing here; for it there are `_in_use` and the second look in `_recreated`.
BUILDER_LOCK = Path("/tmp/simplon-builder.lock")  # noqa: S108
#: How long one replacement of the builder may keep the others waiting.
BUILDER_LOCK_S = 300.0
_held: "int | None" = None
#: Whether nobody else on this machine uses the builder now, as far as the lock tells.
_sole = True


def _open_lock() -> "int | None":
    """The lock file, or None where there is no such lock. Read-only and without following a link, since /tmp is everybody's."""
    for flags in (0, os.O_CREAT | os.O_EXCL, 0):  # the kernel refuses O_CREAT on another user's file there
        try:
            return os.open(BUILDER_LOCK, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | flags, 0o644)
        except OSError:
            continue
    return None


def _join(fd: int) -> bool:
    """Hold the lock: alone (True) when nobody has it, together with the builds that run otherwise. A run that holds it alone
    is making the builder right, and is waited for."""
    import fcntl
    deadline, said = monotonic() + BUILDER_LOCK_S, False
    while True:
        for how in (fcntl.LOCK_EX, fcntl.LOCK_SH):
            try:
                fcntl.flock(fd, how | fcntl.LOCK_NB)
                return how == fcntl.LOCK_EX
            except BlockingIOError:
                continue
        if monotonic() >= deadline:
            log.warn(f"{BUILDER_LOCK} is still held after {BUILDER_LOCK_S:.0f} s, so this build goes on without it")
            return False
        if not said:
            log.info(f"another run is preparing builder '{BUILDER}'; waiting for it")
            said = True
        sleep(1)


@contextmanager
def builder_held() -> Iterator[None]:
    """From the first question about the builder to the end of the build, no other run on this machine replaces it."""
    global _held, _sole
    fd = _open_lock() if os.name == "posix" else None
    if fd is None:
        yield
        return
    try:
        _sole, _held = _join(fd), fd
        yield
    finally:
        _sole, _held = True, None
        os.close(fd)


def _let_others_in() -> None:
    """The builder is right, so other builds may use it beside this one; replacing it is over for this run."""
    global _sole
    if _held is not None and _sole:
        import fcntl
        fcntl.flock(_held, fcntl.LOCK_SH)
        _sole = False


def _recreated(create: list[str], right: "Callable[[], bool]") -> bool:
    """The builder taken away, its layer cache kept, and made again with `create`; False, said, when that fails. One that
    another run made in the same moment is as good when it is `right`."""
    run(["docker", "buildx", "rm", "--keep-state", BUILDER])
    created = run(create)
    if created.ok:
        return True
    if run(["docker", "buildx", "inspect", "--bootstrap", BUILDER]).ok and right():
        log.info(f"builder '{BUILDER}' was made again meanwhile by another run; using it")
        return True
    log.error(f"`{' '.join(create)}` failed, so nothing was built: "
              f"{(created.err or created.out).strip() or '(it said nothing)'}")
    return False


def _builder_image() -> str:
    """The image the builder runs, or "" when that cannot be read."""
    found = run(["docker", "inspect", "--format", "{{.Config.Image}}", f"buildx_buildkit_{BUILDER}0"])
    return found.out.strip() if found.ok else ""


def _in_use() -> str:
    """Why the builder may not be taken away now, or "" when no build runs on it. Not knowing is a reason too: every
    product on a machine shares the builder, and taking it away ends their builds."""
    if not _sole:
        return "another build on this machine uses it"
    listed = run(["docker", "buildx", "history", "ls", "--builder", BUILDER, "--format", "json"])
    try:
        states = [json.loads(line)["status"] for line in listed.out.splitlines() if line.strip()]
    except (ValueError, KeyError, TypeError):
        states = None
    if not listed.ok or states is None:
        return "whether a build is running on it could not be asked"
    return "a build is running on it" if "Running" in states else ""


def _runs_the_pinned_image() -> bool:
    """The builder runs the BuildKit the kernel pins, made again when it runs another (si#1399). One that may be in use, or
    whose image cannot be read, is named and used as it is; the next build asks again."""
    wanted, running = pins.image("buildkit"), _builder_image()
    if running == wanted:
        return True
    if not running:
        log.warn(f"could not read which image builder '{BUILDER}' runs, so whether it is {wanted} is not known")
        return True
    busy = _in_use()
    if busy:
        log.warn(f"builder '{BUILDER}' runs {running} and not {wanted}. It is used as it is, because {busy}. The next build "
                 f"tries again, or type `docker buildx rm --keep-state {BUILDER}`")
        return True
    log.info(f"builder '{BUILDER}' runs {running} and not {wanted}; making it again, its layer cache kept")
    return _recreated(_create_builder(), lambda: _builder_image() == wanted)


# A LOOPBACK RESOLVER IS DROPPED FROM EVERY RUN STEP, AND GOOGLE'S PUT IN ITS PLACE (si#518). The builder
# runs with `network=host`, so it reads the host's `/etc/resolv.conf` - under systemd-resolved that names
# the stub, `127.0.0.53`. When BuildKit writes a RUN step's `resolv.conf` it strips loopback nameservers
# and, left with none, writes 8.8.8.8, 8.8.4.4 and their IPv6 pair - although the step runs in the host's
# network namespace and could reach the stub. Measured 2026-10-20 on BuildKit v0.33.1: a network that only
# answers through its own resolvers then fails `apk add` with "temporary error", while `docker run` and
# the builder container itself resolve. `--oci-worker-net=host` changes nothing (the steps already run in
# the host netns); a `[dns] nameservers` entry in buildkitd's config is passed through as written.
# The STUB is what is passed, not the upstreams behind it: resolved forwards to whatever network the
# host is on now, so a laptop that moves keeps a working builder.

#: Where buildx puts the file `--buildkitd-config` names, inside the builder's container.
_BUILDKITD_CONFIG = "/etc/buildkit/buildkitd.toml"


def loopback_nameservers(resolv_conf: str) -> list[str]:
    """The nameservers in `resolv_conf` that BuildKit would drop from a RUN step: 127/8 and ::1."""
    found = []
    for line in resolv_conf.splitlines():
        fields = line.split()
        if len(fields) >= 2 and fields[0] == "nameserver" and (fields[1].startswith("127.")
                                                               or fields[1] == "::1"):
            found.append(fields[1])
    return found


def buildkitd_dns(nameservers: Sequence[str]) -> str:
    """The buildkitd config that hands `nameservers` to every RUN step unchanged."""
    return "[dns]\n  nameservers = [" + ", ".join(json.dumps(n) for n in nameservers) + "]\n"


def configured_nameservers(buildkitd_toml: str) -> list[str]:
    """The `[dns] nameservers` a builder was created with; [] when it has no config or none in it.

    Parsed rather than compared: buildx re-serialises the file it copies in (measured: `["127.0.0.53"]`
    arrives as `['127.0.0.53']`, unindented), so the bytes simplon wrote are never the bytes it reads.
    """
    try:
        dns = tomllib.loads(buildkitd_toml).get("dns", {})
    except tomllib.TOMLDecodeError:
        return []
    found = dns.get("nameservers", []) if isinstance(dns, dict) else []
    return [str(n) for n in found] if isinstance(found, list) else []


def _resolver_passed_through() -> bool:
    """The builder's RUN steps reach the resolver its container uses; recreating it when they would not.

    Read from the builder's own container, not from this process: on the container route simplon runs in
    a container whose `resolv.conf` docker wrote, which says nothing about the daemon host's. A container
    that cannot be read is warned about and the build goes on - the build may well resolve, and that is
    a different outcome from "nothing to pass through", so it is said rather than taken for one.
    """
    node = f"buildx_buildkit_{BUILDER}0"
    resolv = run(["docker", "exec", node, "cat", "/etc/resolv.conf"])
    if not resolv.ok:
        log.warn(f"could not read the resolver of builder '{BUILDER}' (`docker exec {node}` failed), so a "
                 f"loopback resolver such as systemd-resolved's 127.0.0.53 is not passed to its RUN steps; "
                 f"if one fails with 'temporary error' while `docker run` resolves, that is si#518")
        return True
    nameservers = loopback_nameservers(resolv.out)
    if not nameservers:
        return True
    if _hands_on(nameservers):
        return True
    busy = _in_use()
    if busy:
        log.warn(f"builder '{BUILDER}' resolves through {', '.join(nameservers)}, which BuildKit replaces with Google's DNS "
                 f"in every RUN step (si#518). It is used as it is, because {busy}. If a step fails with 'temporary error', "
                 f"run this again")
        return True
    wanted = buildkitd_dns(nameservers)
    try:
        directory = outputs.for_kind("docker")
        directory.mkdir(parents=True, exist_ok=True)
        config = directory / "buildkitd.toml"
        config.write_text(wanted, encoding="utf-8")
    except (OSError, RuntimeError, ValueError) as broken:
        log.error(f"builder '{BUILDER}' resolves through {', '.join(nameservers)}, which BuildKit replaces "
                  f"with Google's DNS in every RUN step (si#518), and the config that passes it through "
                  f"could not be written, so nothing was built: {broken}")
        return False
    log.info(f"builder '{BUILDER}' resolves through {', '.join(nameservers)}, a loopback address BuildKit "
             f"would replace with Google's DNS in every RUN step (si#518); recreating it with that resolver "
             f"passed through, its layer cache kept")
    return _recreated(_create_builder("--buildkitd-config", str(config)),
                      lambda: _builder_image() == pins.image("buildkit") and _hands_on(nameservers))


def _hands_on(nameservers: list[str]) -> bool:
    """Whether the builder was made with these resolvers for its RUN steps."""
    said = run(["docker", "exec", f"buildx_buildkit_{BUILDER}0", "cat", _BUILDKITD_CONFIG]).out
    return configured_nameservers(said) == nameservers


def prepare_builder(platforms: tuple[str, ...]) -> tuple[bool, list[str]]:
    """The builder, ready: (whether it is, the declared platforms it cannot run)."""
    if not ensure_builder():
        return False, []
    runnable = builder_platforms(run(["docker", "buildx", "ls", "--format", "json"]).out)
    if runnable is None:
        log.warn(f"could not read which platforms builder '{BUILDER}' can run; building anyway")
        return True, []
    unrunnable = missing_platforms(platforms, runnable)
    if unrunnable:
        # si#546: what was measured, not what was expected. firn v0.3.0's arm64 bake passed on a runner with
        # no registration (firn#1124) - BuildKit emulated the RUNs itself - and the first `docker run` of the
        # image failed 46 minutes later.
        log.warn(f"builder '{BUILDER}' cannot run {', '.join(unrunnable)} (it can run "
                 f"{', '.join(sorted(runnable))}). The build may still pass - BuildKit can emulate its RUNs "
                 f"on its own - but running the image on {', '.join(unrunnable)} (`docker run --platform`, a "
                 f"`test:image` command) then fails with `exec format error`. A Dockerfile that "
                 f"cross-compiles needs no emulator to build. To register one:\n"
                 f"    {_emulation_command(unrunnable)}")
    return True, unrunnable


#: Seconds the run probe may take (si#546): a pull of `imagefile.FILE_TEST_IMAGE` for the platform, then `true`.
PROBE_TIMEOUT = 300


def host_runs(platform: str) -> tuple[bool | None, str]:
    """Whether this daemon can RUN `platform`: (True, ""), (False, what it said), or (None, why there is no
    verdict) (si#546).

    A real `docker run --platform` of a small pinned image, and not `/proc/sys/fs/binfmt_misc`: on cai-2
    (an LXC) that directory is not visible while arm64 runs fine (measured 2026-11-11), so a file check
    would refuse a host that works. Nor the builder's platform list: firn#1124 shows the builder and a
    plain `docker run` can disagree.

    Only `exec format error` - the answer firn measured - is read as "cannot". Anything else (no network
    for the pull, a daemon error) is a failed probe, and a failed probe is not a verdict."""
    from simplon.tasks import imagefile    # imagefile imports this module; its pin is the one used here

    name, lifecycle_flags = docker.lifecycle()
    argv = ["docker", "run", "--rm", "--platform", platform, *lifecycle_flags, imagefile.FILE_TEST_IMAGE, "true"]
    with docker.stopped_on_interrupt(name):
        result = run(argv, timeout=PROBE_TIMEOUT)
    if result.timed_out:
        docker.remove(name)
        return None, f"no answer within {PROBE_TIMEOUT} s"
    if result.ok:
        return True, ""
    said = (result.err or result.out).strip()
    # Case-blind, and the one line: with `--init` it is tini that says it, after the pull's progress -
    # `[FATAL tini (6)] exec true failed: Exec format error` (measured, linux/s390x on cai-2, 2026-11-11).
    line = next((each for each in said.splitlines() if "exec format error" in each.lower()), "")
    return (False, line.strip()) if line else (None, f"rc {result.rc}: {said}")


def _runnable_where_it_is_run(cfg: Image, name: str, chosen: Sequence[str]) -> bool:
    """For an image a `test:image` command runs on a platform being built here: the host can run that
    platform, or a refusal BEFORE the build (si#546).

    A run-time DIAGNOSIS, not an expression rule: the manifest already says the image will be run there,
    and without this the answer arrives as `exec format error` at the first run, after the whole build -
    46 minutes for firn's arm64. An image no test runs on a platform keeps the warning alone, so a
    Dockerfile that only cross-compiles (si#353) is not refused. The daemon's own platform is not probed."""
    native = _native_platform()
    runs = run_platforms(name, cfg.platforms)
    for platform in chosen:
        if platform not in runs or not missing_platforms([platform], [native] if native else []):
            continue
        verdict, said = host_runs(platform)
        if verdict is None:
            log.warn(f"could not ask whether this host runs {platform} ({said}); building anyway - "
                     f"{', '.join(_typed(runs[platform]))} will answer it")
        elif not verdict:
            log.error(f"image '{name}' is run on {platform} by {', '.join(_typed(runs[platform]))}, and this "
                      f"host cannot run {platform}: `docker run --platform {platform}` answered\n"
                      f"    {said}\n"
                      f"  The build could still pass - BuildKit emulates on its own - and those commands would "
                      f"then fail the same way, after the whole build. Register an emulator first (a "
                      f"privileged act on the whole host, which is why simplon does not do it for you):\n"
                      f"    {_emulation_command([platform])}\n"
                      f"  or build the other platforms alone with `platform:`")
            return False
    return True


def _native_platform() -> str:
    """The daemon's own platform, `linux/amd64`, or '' when it does not say."""
    result = run(["docker", "version", "--format", "{{.Server.Os}}/{{.Server.Arch}}"])
    return result.out.strip() if result.answered else ""


def _contexts_in_the_daemon(cfg: Image, name: str, version: str) -> bool:
    """For a SINGLE-platform image built from another: the dependency is in the daemon, or a refusal.

    The plain `docker build` resolves FROM in the daemon and, failing that, PULLS - from a registry that
    for firn's toolchain never had the image. The argv is untouched; this only answers the missing
    dependency as itself, before docker answers it as somebody else's registry.
    """
    for dep_name, dep in cfg.contexts:
        if not present_locally(context_name(dep, version)):
            log.error(f"image '{name}' is built FROM {context_name(dep, version)}, which the daemon does "
                      f"not hold.\n"
                      f"  {run_first(dep_name, 'build:image')}. Without "
                      f"`platforms:` the build resolves FROM in the daemon, and docker would otherwise "
                      f"try to pull an image that was never published")
            return False
    return True


#: si#675: the `platform:` that stands for the docker daemon's own.
NATIVE = "native"


def _carrying(declared: Iterable[str], native: str) -> list[str]:
    """The declared platforms a daemon of platform `native` runs by itself: that one, or, because a daemon names no
    variant, those that add one to it. Pure."""
    return [each for each in declared if native and (each == native or each.startswith(native + "/"))]


def _said_platform(cfg: Image, name: str, platform: str) -> str | None:
    """`platform`, with `native` read as the daemon's own (si#675), which is said; None after saying why there is no
    answer. Of an image without `platforms:` too: it is handed to docker, which else takes DOCKER_DEFAULT_PLATFORM."""
    if platform != NATIVE:
        return platform
    native = _native_platform()
    if not native:
        log.error(f"image '{name}': `platform: {NATIVE}` is the docker daemon's own platform, and the daemon did not "
                  f"say which it has (`docker version`), so nothing was done. Name the platform")
        return None
    if not cfg.platforms:
        log.info(f"image '{name}': `platform: {NATIVE}` is {native} on this docker daemon")
        return native
    found = _carrying(cfg.platforms, native)
    if len(found) != 1:
        log.error(f"image '{name}' is not built for {native}, the platform `platform: {NATIVE}` stands for on this "
                  f"docker daemon; its declared platforms are {', '.join(cfg.platforms)}" if not found else
                  f"image '{name}': `platform: {NATIVE}` is {native} on this docker daemon, and {', '.join(found)} "
                  f"are declared: name the one you mean")
        return None
    log.info(f"image '{name}': `platform: {NATIVE}` is {native} on this docker daemon"
             + (f", built as {found[0]}" if found[0] != native else ""))
    return found[0]


def _platform_declared(cfg: Image, name: str, platform: str) -> bool:
    """Whether `platform` - '' for "all of them" - is one this image can be asked for, or a refusal that
    names the declared list. Shared by `build` and `smoke`, so the two answer one question in one way."""
    if platform and not cfg.platforms:
        log.error(f"`platform: {platform}` was given, but image '{name}' declares no `platforms:` - it is "
                  f"built for this host's platform only. Declare `platforms:` on `{SECTION}.{name}`, or "
                  f"drop `platform:`")
        return False
    if platform and platform not in cfg.platforms:
        log.error(f"image '{name}' is not built for {platform}; its declared platforms are "
                  f"{', '.join(cfg.platforms)}")
        return False
    return True


#: What `build:image` produced per platform, beside `image.txt` (si#347, fix round 1). A file the release
#: READS, unlike `image.txt`: it carries the manifest digest buildx reported for each platform it loaded,
#: and `release:image` holds the pushed index against it.
BUILT = "built-{name}.json"


def built_digests(text: str, name: str, platforms: Iterable[str]) -> dict[str, str]:
    """The manifest digest bake reported per platform, out of its `--metadata-file`. Pure.

    `containerimage.digest` of a `type=docker` target is the digest of that platform's image manifest.
    Measured 2026-10-10: after a warm build, the child manifests of the index `release:image` pushed
    carried exactly these digests, platform for platform.
    """
    try:
        document = json.loads(text)
    except ValueError:
        return {}
    out: dict[str, str] = {}
    for platform in platforms:
        entry = document.get(platform_target(name, platform)) if isinstance(document, dict) else None
        digest = entry.get("containerimage.digest") if isinstance(entry, dict) else None
        if isinstance(digest, str) and digest:
            out[platform] = digest
    return out


def _built_path(name: str) -> Path:
    return outputs.for_kind("docker") / BUILT.format(name=name)


def read_built(name: str, ref: str) -> dict[str, str]:
    """The recorded digests for `ref`, or {} - a record about another reference says nothing about this one."""
    try:
        document = json.loads(_built_path(name).read_text(encoding="utf-8"))
    except (OSError, RuntimeError, ValueError):
        return {}
    if not isinstance(document, dict) or document.get("reference") != ref:
        return {}
    platforms = document.get("platforms")
    return {str(k): str(v) for k, v in platforms.items()} if isinstance(platforms, dict) else {}


def _write_built(name: str, ref: str, digests: Mapping[str, str]) -> None:
    """Merge `digests` into the record for `ref`: a one-platform build replaces its own platform's entry
    and keeps the others, so `build image platform: linux/amd64` after a full build does not make the
    release forget arm64."""
    try:
        path = _built_path(name)
        merged = {**read_built(name, ref), **digests}
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"reference": ref, "platforms": merged}, indent=2, sort_keys=True) + "\n",
                        encoding="utf-8")
    except (OSError, RuntimeError, ValueError) as broken:
        log.warn(f"{ref} was built, but {BUILT.format(name=name)} could not be written ({broken}); "
                 f"`release:image` will refuse until a build can record what it produced")


def _recorded_for_every_platform(cfg: Image, name: str, ref: str) -> bool:
    """Before a push: the build recorded a digest for every platform, or a refusal naming the fix."""
    unrecorded = [platform for platform in cfg.platforms if platform not in read_built(name, ref)]
    if unrecorded:
        log.error(f"no record of what `build image` produced for {', '.join(unrecorded)} under {ref} "
                  f"({BUILT.format(name=name)} in the `docker` output), so the push could not be held "
                  f"against what was built and smoked. Run `build image` WITHOUT `platform:`, with the "
                  f"same --tag, then release")
        return False
    return True


#: What an un-narrowed `build:image` bound to an `archive` writes into that directory (si#789): the
#: multi-platform index as an OCI archive, and the digests bake reported for it - the index and each
#: platform's manifest - which a release's `image` job holds the push against.
ARCHIVE = "{name}.oci.tar"
DIGESTS = "{name}.digests.json"


def archive_digests(text: str, name: str, platforms: Iterable[str]) -> dict | None:
    """`{"index": ..., "platforms": {...}}` out of bake's `--metadata-file`, or None when it lacks the
    index or a platform: a record that cannot hold the push is no record. Pure."""
    try:
        document = json.loads(text)
    except ValueError:
        return None
    entry = document.get(archive_target(name)) if isinstance(document, dict) else None
    index = entry.get("containerimage.digest") if isinstance(entry, dict) else None
    chosen = list(platforms)
    digests = built_digests(text, name, chosen)
    if not isinstance(index, str) or not index or len(digests) < len(chosen):
        return None
    return {"index": index, "platforms": digests}


def _write_archive_digests(archive: Path, name: str, held: Mapping[str, object]) -> bool:
    """Write `<archive>/<name>.digests.json`, or say why not: an archive without its record is red."""
    try:
        (archive / DIGESTS.format(name=name)).write_text(json.dumps(held, indent=2, sort_keys=True) + "\n",
                                                         encoding="utf-8")
        return True
    except OSError as broken:
        log.error(f"{archive / ARCHIVE.format(name=name)} was written, but its record could not be: {broken}")
        return False


def _held_record(record: Path, tar: Path, platforms: Sequence[str]) -> dict | None:
    """The record beside the archive, or None after saying why it cannot hold a push (si#789).

    The record is REQUIRED, never inferred from the archive: a build that failed after the bake leaves a tar and
    no record, and an archive nobody recorded is never pushed. Every declared platform must be in it, as
    `archive_digests` writes it."""
    if not record.is_file():
        log.error(f"{tar} has no record beside it ({record.name} is missing), so nothing was pushed: an archive is "
                  f"never pushed unrecorded. Run `build image` WITHOUT `platform:`, bound to the archive, with the "
                  f"same --tag")
        return None
    if not tar.is_file():
        log.error(f"{record} names an archive, but {tar.name} is not beside it, so there is nothing to push. Run "
                  f"`build image` WITHOUT `platform:`, bound to the archive, with the same --tag")
        return None
    try:
        held = json.loads(record.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        held = None
    index = held.get("index") if isinstance(held, dict) else None
    recorded = held.get("platforms") if isinstance(held, dict) else None
    if (not isinstance(index, str) or not index or not isinstance(recorded, dict)
            or set(recorded) != set(platforms) or not all(isinstance(d, str) and d for d in recorded.values())):
        log.error(f"{record} is not a record of an index and its platforms {', '.join(platforms)}, so nothing "
                  f"was pushed. Run `build image` WITHOUT `platform:`, bound to the archive, with the same --tag")
        return None
    return {"index": index, "platforms": dict(recorded)}


def archive_problems(tar: Path, held: Mapping[str, object]) -> tuple[list[str], dict[str, tuple[str, str]]]:
    """The offline check of an OCI archive against its record (si#789): one line per way it is not the index the
    record names, and each platform's (manifest digest, config digest) as the archive holds them.

    Read straight out of the tar, nothing extracted: index.json names ONE descriptor, that is the recorded index,
    its blob hashes to it, and its platform children are exactly the recorded ones (`unknown/unknown`
    attestations aside, as in `index_manifests`). A one-platform build has no nested index (si#1168): the one
    descriptor is that platform's manifest, and its own `platform` says which. The config digest is what the
    classic image store reports as a loaded image's id; the containerd store reports the manifest digest
    (measured 2026-11-27)."""
    import hashlib
    import tarfile

    def blob(archive: "tarfile.TarFile", digest: str) -> bytes | None:
        try:
            member = archive.extractfile(f"blobs/{digest.replace(':', '/', 1)}")
        except KeyError:
            return None
        return member.read() if member is not None else None

    try:
        archive = tarfile.open(tar)
    except (OSError, tarfile.TarError) as broken:
        return [f"{tar} cannot be read as a tar: {broken}"], {}
    with archive:
        try:
            member = archive.extractfile("index.json")
            layout = member.read() if member is not None else b""
            roots = json.loads(layout).get("manifests") if member is not None else None
        except (KeyError, ValueError, AttributeError):
            roots = None
        if not isinstance(roots, list):
            return [f"{tar} holds no readable index.json, so it is not an OCI layout"], {}
        if len(roots) != 1:
            return [f"{tar}'s index.json names {len(roots)} manifests; a release pushes one index"], {}
        root = str(roots[0].get("digest") or "") if isinstance(roots[0], dict) else ""
        if root != held["index"]:
            return [f"the archive's index.json names {root or 'nothing'}, the record {held['index']}"], {}
        raw = blob(archive, root)
        if raw is None:
            return [f"{tar} does not hold the blob of its index {root}"], {}
        if "sha256:" + hashlib.sha256(raw).hexdigest() != root:
            return [f"the blob of the index {root} does not hash to it"], {}
        found = index_manifests(raw.decode("utf-8", errors="replace"))
        if found is None and _is_manifest(raw):
            # si#1168: buildx lists a ONE-platform image's manifest in index.json itself, its platform on that
            # descriptor and no nested index; the root is then the platform's manifest, as the record names it.
            found = index_manifests(layout.decode("utf-8", errors="replace"))
        found = found or {}
        recorded = held["platforms"]
        assert isinstance(recorded, Mapping)
        problems = [f"{platform}: the archive holds {found.get(platform) or 'nothing'}, the record "
                    f"{recorded.get(platform) or 'nothing'}"
                    for platform in sorted({*found, *recorded}) if found.get(platform) != recorded.get(platform)]
        children: dict[str, tuple[str, str]] = {}
        for platform, digest in found.items():
            try:
                config = json.loads(blob(archive, digest) or b"{}").get("config") or {}
            except (ValueError, AttributeError):
                config = {}
            children[platform] = (digest, str(config.get("digest") or "") if isinstance(config, dict) else "")
    return problems, children


#: What a message calls the job that builds one part and publishes them all.
OWN_PART = "this one"


def _assembled(name: str, parts: Mapping[str, Path], platforms: Sequence[str]) -> Path | None:
    """The directory of ONE archive and record made of the archives several jobs wrote, a platform or more each
    (si#1321), or None after saying why there is none. The path of si#789 then runs over it as over any other.

    Offline, before any push, so a dry run proves it. Each part is held against its OWN record first. The parts'
    blobs are taken as they are and only the index is new: every platform's manifest, and the attestation beside it,
    keeps the digest its test ran. A platform no part holds is red, and so is one that two hold, because which of the
    two would be published is a guess: an archive left over where this checkout writes its own is found that way."""
    tars, owner = {job: part / ARCHIVE.format(name=name) for job, part in parts.items()}, dict[str, str]()
    digests: dict[str, str] = {}
    problems: list[str] = []
    for job, part in parts.items():
        try:
            held = json.loads((part / DIGESTS.format(name=name)).read_text(encoding="utf-8"))
            recorded = {str(each): str(digest) for each, digest in held["platforms"].items()}
            index = str(held["index"])
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as broken:
            problems.append(f"job '{job}' handed on no readable record of its archive: {broken}")
            continue
        problems += [f"job '{job}': {line}" for line in archive_problems(tars[job], {"index": index, "platforms": recorded})[0]]
        for platform in recorded:
            if platform not in platforms:
                problems.append(f"job '{job}' built {platform}, which image '{name}' does not declare")
            elif platform in owner:
                problems.append(f"{platform} was built by '{owner[platform]}' and '{job}'")
            owner.setdefault(platform, job)
        digests.update(recorded)
    absent = [platform for platform in platforms if platform not in owner]
    if absent and not problems:
        problems.append(f"no job built {', '.join(absent)}; the jobs {', '.join(parts)} built {', '.join(owner)}")
    if problems:
        log.error(f"image '{name}' cannot be put together, so nothing was pushed:\n  " + "\n  ".join(problems))
        return None
    into = outputs.for_kind("docker") / "assembled"
    try:
        into.mkdir(parents=True, exist_ok=True)
        index = _merge([tars[job] for job in dict.fromkeys(owner[platform] for platform in platforms)],
                       into / ARCHIVE.format(name=name))
    except (OSError, ValueError, KeyError) as broken:
        log.error(f"image '{name}' could not be put together under {into}, so nothing was pushed: {broken}")
        return None
    log.info(f"put {name} together from {', '.join(f'{platform} ({owner[platform]})' for platform in platforms)}")
    return into if _write_archive_digests(into, name, {"index": index, "platforms": digests}) else None


def _merge(tars: Sequence[Path], target: Path) -> str:
    """Write the OCI archive `target`: every blob of `tars` once, and one index over what each `index.json` names; that
    index's digest. The same archives in the same order make the same index."""
    import hashlib
    import io
    import tarfile

    media = "application/vnd.oci.image.index.v1+json"
    children: list[dict] = []
    with tarfile.open(target, "w") as out:
        def add(path: str, raw: bytes) -> None:
            member = tarfile.TarInfo(path)
            member.size = len(raw)
            out.addfile(member, io.BytesIO(raw))

        written: set[str] = set()
        for tar in tars:
            with tarfile.open(tar) as archive:
                def read(path: str, archive: "tarfile.TarFile" = archive) -> dict:
                    held = archive.extractfile(path)
                    return json.loads(held.read()) if held is not None else {}

                top = read("index.json")["manifests"][0]
                under = read(f"blobs/{top['digest'].replace(':', '/', 1)}").get("manifests")
                # si#1168: a one-platform archive may name the manifest itself, and then its platform stands there.
                children += under if under else [{key: top[key] for key in ("mediaType", "digest", "size", "platform")}]
                for each in archive:
                    if each.isfile() and each.name.startswith("blobs/") and each.name not in written:
                        written.add(each.name)
                        member = tarfile.TarInfo(each.name)
                        member.size = each.size
                        out.addfile(member, archive.extractfile(each))
        raw = json.dumps({"schemaVersion": 2, "mediaType": media, "manifests": children}, separators=(",", ":")).encode()
        digest = "sha256:" + hashlib.sha256(raw).hexdigest()
        add(f"blobs/{digest.replace(':', '/', 1)}", raw)
        add("oci-layout", b'{"imageLayoutVersion":"1.0.0"}')
        add("index.json", json.dumps({"schemaVersion": 2, "mediaType": media, "manifests": [
            {"mediaType": media, "digest": digest, "size": len(raw)}]}).encode())
    return digest


def _is_manifest(raw: bytes) -> bool:
    """True when `raw` is an image manifest (it names a config), not an index. Pure."""
    try:
        document = json.loads(raw)
    except ValueError:
        return False
    return isinstance(document, dict) and isinstance(document.get("config"), dict)


def _untested_in_archive(name: str, ref: str, platforms: Sequence[str],
                         children: Mapping[str, tuple[str, str]]) -> bool:
    """True, after saying which, when the bound evidence did not run the images the archive holds (si#439 for the
    archive): every platform's reference under this tag, with the archive's manifest or config digest for it -
    the daemon id a run records is one or the other, by image store (`results.untested`, si#938)."""
    return results_mod.refused_untested(
        f"release:image '{name}'",
        [(platform_reference(ref, platform), {digest for digest in children.get(platform, ()) if digest})
         for platform in platforms],
        "run `build image` (without `platform:`) and `test image` with the same --tag, then release again")


def _release_archive(cfg: Image, name: str, root: Path, tag: str, directory: Path, dry_run: bool,
                     aliases: Sequence[str] = (), out: Path | None = None) -> int:
    """`release` from the archive `build:image` wrote (si#789, design 4.4): check it offline, then push it as it
    is with oras and hold the registry's index against the recorded one.

    `oras cp --to-distribution-spec v1.1-referrers-api` because plain `oras cp` leaves one `sha256-<digest>` tag
    per platform image on ghcr, which has no referrers API, and the flag leaves none (si#789 spike 2, measured on
    ghcr with oras 1.3.4). The archive is pushed straight from the tar (`--from-oci-layout <tar>@<index>`,
    measured 2026-11-27 into a local registry:2: the index digest is preserved, no extra tag)."""
    if not cfg.platforms:
        log.error(f"`archive` was bound, but image '{name}' declares no `platforms:` - a single-platform build "
                  f"makes no index to archive, so there is nothing to push from one")
        return 1
    derived = derived_arguments(cfg, root, tag)
    resolved = resolve_tag(cfg, tag, {**derived, **cfg.build_args}.get(VERSION_ARG, ""))
    ref = reference(cfg, resolved)
    if not aliases_hold("release:image", name, resolved, aliases):
        return 1
    parts = results_mod.copies(directory)
    if parts:
        # A job that builds a part itself (the release aggregate's own, si#1321) has it where it always is.
        if directory.exists() and any(directory.iterdir()):
            parts = {OWN_PART: directory, **parts}
        assembled = _assembled(name, parts, cfg.platforms)
        if assembled is None:
            return 1
        directory = assembled
    tar, record = directory / ARCHIVE.format(name=name), directory / DIGESTS.format(name=name)
    held = _held_record(record, tar, cfg.platforms)
    if held is None:
        return 1
    problems, children = archive_problems(tar, held)
    if problems:
        log.error(f"{tar} is not the index its record names, so nothing was pushed:\n  " + "\n  ".join(problems)
                  + "\n  run `build image` (without `platform:`) with the same --tag, then release again")
        return 1
    if _untested_in_archive(name, ref, cfg.platforms, children):
        return 1
    index = str(held["index"])
    # Before the dry-run return, so a rehearsal proves oras reaches this runner: provisioning only, no login.
    try:
        githubpackages.require_oras()
    except githubpackages.PackageError as failure:
        log.error(f"oras pushes the archive and reads it back, and it could not be provided, so nothing was "
                  f"pushed: {failure}")
        return 1
    if dry_run:
        if _kept(ref, lambda there: "" if there == index else index, rehearsal=True):
            return 1
        log.ok(f"dry run: {tar} holds {index} for {', '.join(cfg.platforms)}, as recorded and as "
               f"tested, and oras is here to push it; nothing was pushed to {ref}" + _also_said(cfg, aliases))
        return _recorded(out, ref, "", rehearsal=True)
    pushed = _credentialed(cfg, ref, githubpackages.login,
                           lambda: _push_archive(cfg, ref, tar, index) or set_aliases(ref, aliases)
                           or _package_holds(cfg, ref))
    # `_push_archive` read the index back and held it equal to this one, so it is what the registry serves.
    return pushed if pushed != 0 else _recorded(out, ref, index, rehearsal=False)


#: si#1306: what `oras cp` says when ghcr.io takes a manifest and then denies knowing it. After each manifest it
#: pushed, oras 1.3.4 GETs it from the destination, only to print the `Skipped` lines, and a 404 there fails the
#: copy. No option avoids that GET: the plain and the terminal output both do it, and so do `--no-tty`, `--debug`
#: and `--verbose=false` (measured through a proxy answering 404 to it, which gives this very line). oras 1.3.4 words a refused push ("denied: ..."), an unknown repository ("name unknown: ...")
#: and a blob the archive lacks ("Error from source oci-layout for ...") differently, and none of them may match.
_NOT_YET_THERE = re.compile(r"Error response from registry: (sha256:[0-9a-f]{64}): not found")

#: The seconds before each repeat for ONE digest. Together 230 s: the one measured interval after which ghcr.io
#: served a manifest it had denied is 199 s (nobody asked earlier), and the short first steps are for a registry
#: that is quicker, which is not measured.
_SETTLE_PAUSES = (5, 15, 30, 60, 120)


def _copy_archive(argv: list[str], ref: str, manifests: int, size: int) -> tuple[int, str]:
    """Run the `oras cp` in `argv`, repeating it only on `_NOT_YET_THERE` (si#1306); its rc, and what to add to the
    error when that answer was the last one.

    PROGRESS, NOT ONE COUNT. A copy skips what is there, so each one gets as far as the next new manifest, and every
    manifest can be hit: v0.75.1 needed four copies, for its two attestation manifests and the index. So each DIGEST has
    `_SETTLE_PAUSES` of its own, and a digest that stays not found ends red however few others there were.
    `manifests`, what the archive holds, bounds the whole, and `size` in bytes the time of each copy (si#1446)."""
    tries: dict[str, int] = {}
    most = manifests * len(_SETTLE_PAUSES) + 1
    for attempt in range(1, most + 1):
        errors: list[str] = []

        def shown(line: str, errors: list[str] = errors) -> None:
            print(line, flush=True)
            if line.startswith("Error"):
                errors.append(line.strip())

        rc = run_stream(argv, shown, timeout=limits.upload(size))
        lagging = _NOT_YET_THERE.fullmatch(errors[0]) if rc != 0 and len(errors) == 1 else None
        if lagging is None:
            return rc, ""
        digest = lagging.group(1)
        tries[digest] = tries.get(digest, 0) + 1
        said = f"oras cp {ref}, attempt {attempt}: the registry answered `not found` for {digest}"
        if tries[digest] > len(_SETTLE_PAUSES) or attempt == most:
            break
        pause = _SETTLE_PAUSES[tries[digest] - 1]
        log.warn(f"{said}, which it was just sent; copying again in {pause} s (what is there is skipped)")
        sleep(pause)
    return rc, (f"\n{digest} was `not found` {tries[digest]} times in {attempt} attempts, right after it was pushed. "
                f"That is not how a registry refuses a push, so do not look for a missing package scope. A copy skips "
                f"what is there: run this step again once the registry serves that digest")


def _push_archive(cfg: Image, ref: str, tar: Path, index: str) -> int:
    kept = _kept(ref, lambda there: "" if there == index else index)
    if kept is not None:
        return kept
    log.info(f"pushing {ref} from {tar}, {index}")
    # Each platform's manifest, buildx's attestation manifest beside it, and the index.
    rc, unsettled = _copy_archive(["oras", "cp", "--to-distribution-spec", "v1.1-referrers-api", "--from-oci-layout",
                                   f"{tar}@{index}", ref], ref, 2 * len(cfg.platforms) + 1, tar.stat().st_size)
    if rc != 0:
        advice = unsettled or (
            "\nif the registry refused it rather than the network, the usual cause on GHCR is a token without the "
            "package scopes:\n" + githubpackages.scope_advice()
            if githubpackages.is_github_packages(cfg.registry) else "")
        log.error(f"oras cp {ref} failed (rc={rc}; see output above)" + advice)
        return rc
    fetched = run(["oras", "manifest", "fetch", "--descriptor", ref], timeout=limits.ORAS, terminal=False)
    try:
        there = json.loads(fetched.out).get("digest") if fetched.ok else None
    except (ValueError, AttributeError):
        there = None
    if not fetched.ok:
        log.error(f"oras cp exited 0 but {ref} could not be read back: either the tag was not stored or the "
                  f"registry could not be asked - both mean the publish is unproven")
        return 1
    if there != index:
        log.error(f"{ref} is published, but the registry names {there or 'nothing readable'}, and the archive "
                  f"holds {index} - the tag does not serve what was built and tested")
        return 1
    log.ok(f"published {ref} for {', '.join(cfg.platforms)} as {index}, as the build recorded it and as the "
           f"test ran its images")
    return 0


@builder_held()
def _build_platforms(cfg: Image, name: str, tag: str, root: Path, platform: str = "",
                     archive: Path | None = None, *, part: bool = False) -> int:
    """`build` for an image with `platforms:` - see the block above for the shape and why. `platform`
    narrows it to one declared platform; `archive` is where an un-narrowed build writes the OCI archive.
    si#1094: a `platform` that IS every declared platform narrows nothing, so it builds - and archives - as
    the un-narrowed build it is."""
    if platform and tuple(cfg.platforms) == (platform,):
        platform = ""
    chosen = (platform,) if platform else cfg.platforms
    derived = derived_arguments(cfg, root, tag)
    resolved = resolve_tag(cfg, tag, {**derived, **cfg.build_args}.get(VERSION_ARG, ""))
    ref = reference(cfg, resolved)
    ready, unrunnable = prepare_builder(chosen)
    if not ready:
        return 1
    if archive is not None and platform and not part:
        log.info(f"built for {platform} alone, so no OCI archive is written to {archive}: only a build of every "
                 f"declared platform is the image a release publishes")
        archive = None
    if archive is not None:
        try:
            archive.mkdir(parents=True, exist_ok=True)
            # A record from an earlier build must never stand beside this build's archive.
            (archive / DIGESTS.format(name=name)).unlink(missing_ok=True)
        except OSError as broken:
            log.error(f"the archive directory {archive} could not be prepared, so nothing was built: {broken}")
            return 1
    staging = stage([(name, cfg), *dependencies(cfg)], root)
    if staging is None:
        return 1
    log.info(f"building {ref} for {', '.join(chosen)}"
             + (", from " + ", ".join(context_name(dep, derived.get(VERSION_ARG, ""))
                                      for _, dep in cfg.contexts) + " built alongside"
                if cfg.contexts else ""))
    baked = [cfg, *(dep for _, dep in dependencies(cfg))]
    try:
        with build_secrets(baked), registry_login(baked, root, {f"{one.dockerfile}: {key}": value for one in baked
                                          for key, value in {**derived, **one.build_args}.items()}) as unauthenticated, \
                packageserver.of(f"image '{name}'", root) as server:
            served = _served(server, [(name, cfg), *dependencies(cfg)], root, "host")  # the builder's network
            path = write_bake(bake_definition(cfg, name, ref, derived, root, platform, archive, staging=staging, part=part,
                                              served=served), name)
            if path is None:
                return 1
            metadata = path.parent / f"bake-{name}.metadata.json"
            rc = stream(["docker", "buildx", "bake", "--builder", BUILDER, "--file", str(path),
                         "--metadata-file", str(metadata),
                         *(platform_target(name, each) for each in chosen),
                         *([archive_target(name)] if archive is not None else [])], cwd=str(root))
    except (RegistryLoginRefused, BuildSecretMissing, nexusclient.AddressError) as refused:
        log.error(str(refused))
        return 1
    if rc != 0:
        log.error(f"docker buildx bake failed (rc={rc}); {ref} was not built for "
                  f"{', '.join(chosen)} (see output above)" + _emulation_advice(unrunnable) + unauthenticated)
        if server.used:
            log.error(server.blamed(rc))
        return rc
    loaded = {each: platform_reference(ref, each) for each in chosen}
    absent = [each for each in loaded.values() if not present_locally(each)]
    if absent:
        log.error(f"docker buildx bake exited 0 but the daemon does not hold {', '.join(absent)}; "
                  f"nothing was built for that platform")
        return 1
    native = _native_platform()
    if native in loaded:
        if not run(["docker", "tag", loaded[native], ref]).ok:
            log.warn(f"{loaded[native]} was built but could not be tagged {ref}")
        # si#1056: red, unlike the line above: whoever names the image by its `local:` name would get yesterday's.
        if cfg.local and not run(["docker", "tag", loaded[native], cfg.local]).ok:
            log.error(f"{loaded[native]} was built but could not be tagged {cfg.local}, its `local:` name")
            return 1
    else:
        why = ("is not among the platforms built here" if native in cfg.platforms
               else "is not among the declared platforms")
        log.info(f"this host ({native or 'platform not readable'}) {why} ({', '.join(chosen)}), "
                 f"so nothing is tagged {ref}{f' or {cfg.local}' if cfg.local and not cfg.local_only else ''} here; each platform is under its own reference")
    try:
        reported = metadata.read_text(encoding="utf-8")
    except OSError:
        reported = ""
    digests = built_digests(reported, name, chosen)
    if len(digests) < len(chosen):
        log.warn(f"bake reported no image digest for "
                 f"{', '.join(each for each in chosen if each not in digests)}; `release:image` will "
                 f"refuse to publish until a build records one")
    _write_built(name, ref, digests)
    if archive is not None:
        held = archive_digests(reported, name, chosen)
        if held is None:
            log.error(f"bake reported no index digest for {archive_target(name)}, or not every platform's, so "
                      f"{archive / ARCHIVE.format(name=name)} has no record a release could hold its push "
                      f"against; the build is red (bake's metadata: {metadata})")
            return 1
        if not _write_archive_digests(archive, name, held):
            return 1
    written = record(ref, local_id(ref) if native in loaded else "", root,
                     platforms={each: (loaded_ref, local_id(loaded_ref)) for each, loaded_ref in loaded.items()})
    log.ok(f"built {ref} for {', '.join(chosen)}"
           + (f" ({written.relative_to(root)})" if written else ""))
    return 0


def index_platforms(text: str) -> set[str] | None:
    """The platforms a manifest LIST carries, `os/arch[/variant]`, or None when `text` is not one. Pure."""
    manifests = index_manifests(text)
    return None if manifests is None else set(manifests)


def index_manifests(text: str) -> dict[str, str] | None:
    """Platform -> child manifest digest of a manifest LIST, or None when `text` is not one. Pure.

    `unknown/unknown` is not a platform: it is how buildx marks the attestation manifests it adds beside
    the images, measured in the index it pushed to a local registry:2.
    """
    try:
        document = json.loads(text)
    except ValueError:
        return None
    manifests = document.get("manifests") if isinstance(document, dict) else None
    if not isinstance(manifests, list):
        return None
    found: dict[str, str] = {}
    for entry in manifests:
        platform = entry.get("platform") if isinstance(entry, dict) else None
        if not isinstance(platform, dict):
            continue
        parts = [str(platform.get(key) or "") for key in ("os", "architecture", "variant")]
        if "unknown" in parts[:2] or not all(parts[:2]):
            continue
        found["/".join(part for part in parts if part)] = str(entry.get("digest") or "")
    return found


def digest_mismatches(declared: Iterable[str], published: Mapping[str, str],
                      built: Mapping[str, str], where: str = "the registry") -> list[str]:
    """One line per declared platform whose published manifest is not the one the build loaded. Pure. `where` holds it.

    A published `linux/arm64/v8` answers for a declared `linux/arm64`, as in `missing_platforms`.
    """
    lines = []
    for platform in declared:
        there = next((digest for found, digest in published.items()
                      if found == platform or found.startswith(platform + "/")), "")
        if there != built.get(platform, ""):
            lines.append(f"{platform}: {where} holds {there or 'nothing'}, the build loaded "
                         f"{built.get(platform) or 'nothing recorded'}")
    return lines


@builder_held()
def _push_platforms(cfg: Image, name: str, root: Path, ref: str, derived: Mapping[str, str]) -> int:
    """`release` for an image with `platforms:`: push the manifest list out of the builder, then ask the
    registry for the INDEX and find every declared platform in it.

    The single-platform probe asks only whether a tag resolves, and for a manifest list that is the wrong
    question: an index that lost a platform still resolves. So this fetches the index itself - with oras,
    for the reasons the module head gives - and reads which platforms it carries.

    BUILT FIRST, PUSHED APART (si#1448), so that the push has the limit of its size like every upload and a build never runs
    into it. The first bake has the builder make each platform's image without sending it: out of the cache, or again where
    that is gone. It reports the digests, and other ones than the build recorded are images nobody tested: nothing is pushed.
    NO LIMIT ON SILENCE: measured with buildx 0.39.1, neither the plain output nor `rawjson` has a line between the start of
    "pushing layers" and its end, so a large layer on a slow line looks like a push that hangs. Without provenance the
    digest of a one-platform target is its image's, as in the build's own targets; with it, that of an index around it.
    """
    ready, unrunnable = prepare_builder(cfg.platforms)
    if not ready:
        return 1
    staging = stage([(name, cfg), *dependencies(cfg)], root)
    if staging is None:
        return 1
    path = write_bake(bake_definition(cfg, name, ref, derived, root, staging=staging), name)
    if path is None:
        return 1
    bake = ["docker", "buildx", "bake", "--builder", BUILDER, "--file", str(path)]
    targets = [platform_target(name, each) for each in cfg.platforms]
    metadata = path.parent / f"bake-{name}.push.metadata.json"
    metadata.unlink(missing_ok=True)
    size = sum(_size(platform_reference(ref, each)) for each in cfg.platforms)
    log.info(f"pushing {ref} for {', '.join(cfg.platforms)}")
    try:
        with build_secrets([cfg, *(dep for _, dep in dependencies(cfg))]):
            rc = stream([*bake, "--provenance=false",
                         *(part for each in targets for part in ("--set", f"{each}.output=type=image,push=false")),
                         "--metadata-file", str(metadata), *targets], cwd=str(root))
            if rc == 0:
                try:
                    made = built_digests(metadata.read_text(encoding="utf-8"), name, cfg.platforms)
                except OSError:
                    made = {}
                if other := digest_mismatches(cfg.platforms, made, read_built(name, ref), "the builder"):
                    log.error(f"the builder no longer has {ref} as it was built and tested, so nothing was pushed:\n  "
                              + "\n  ".join(other) + "\n  run `build image` (without `platform:`) and the smoke checks again, "
                                                     "then release again")
                    return 1
                rc = stream([*bake, name], cwd=str(root), timeout=limits.upload(size))
    except BuildSecretMissing as missing_secret:
        log.error(f"{missing_secret}. The push takes the build out of the builder's cache, and builds again what is "
                  f"gone from it")
        return 1
    if rc != 0:
        advice = ("\nif the registry refused it rather than the network, the usual cause on GHCR is a "
                  "token without the package scopes:\n" + githubpackages.scope_advice()
                  if githubpackages.is_github_packages(cfg.registry) else "")
        log.error(f"docker buildx bake {name} failed (rc={rc}; see output above)" + advice
                  + _emulation_advice(unrunnable))
        return rc
    try:
        githubpackages.require_oras()
        fetched = run(["oras", "manifest", "fetch", ref], timeout=limits.ORAS, terminal=False)
    except githubpackages.PackageError as failure:
        log.error(f"{ref} was pushed, but the publish could not be verified: {failure}")
        return 1
    if not fetched.ok:
        log.error(f"docker buildx bake exited 0 but {ref} could not be read back: either the tag was not "
                  f"stored or the registry could not be asked - both mean the publish is unproven")
        return 1
    manifests = index_manifests(fetched.out)
    if manifests is None:
        log.error(f"{ref} is in the registry but is not a manifest list, so it carries one platform at "
                  f"most and {', '.join(cfg.platforms)} were declared")
        return 1
    found = set(manifests)
    missing = missing_platforms(cfg.platforms, found)
    if missing:
        log.error(f"{ref} is in the registry without {', '.join(missing)}: its index carries "
                  f"{', '.join(sorted(found)) or 'no platform at all'}, and "
                  f"{', '.join(cfg.platforms)} were declared")
        return 1
    # WHAT WAS PUSHED IS WHAT WAS SMOKED, checked rather than assumed (fix round 1). The push re-runs bake,
    # and while the builder's cache holds the build that is an export of the very images `build:image`
    # loaded and `test:image` ran. If the cache was pruned in between, the push BUILT AGAIN - for firn a
    # second native-image compile - and published bytes nothing ever ran. The manifest digest names the
    # config and every layer, so it is the stricter equality of the two a registry can be asked about.
    mismatched = digest_mismatches(cfg.platforms, manifests, read_built(name, ref))
    if mismatched:
        log.error(f"{ref} is published, but not as built: the push rebuilt what the builder's cache no "
                  f"longer held, so the registry now serves images `test:image` never ran.\n  "
                  + "\n  ".join(mismatched)
                  + ("\n  the tag of a version stays on what it was first pushed with (si#1460), so release the next version"
                     if release_task.VERSION.fullmatch(ref.rpartition(":")[2]) else
                     "\n  run `build image` (without `platform:`) and the smoke checks again, then release "
                     "again - the same tag is overwritten with the images that were checked"))
        return 1
    log.ok(f"published {ref} for {', '.join(cfg.platforms)}, each found in the registry's index as the "
           f"image the build loaded")
    return 0
