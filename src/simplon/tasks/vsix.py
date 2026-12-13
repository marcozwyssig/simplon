"""`test:vsix` - check a VS Code extension the way VS Code reads it on install (si#549, firn#197).

WHY THIS IS THE KERNEL'S. firn wrote the check for itself, in its own tree, because no catalogue task
could do it. Nothing in it is firn's: which file, which source tree and which tag arrive through the
manifest's `artifacts:` section (a `kind: vsix` entry), and what VS Code reads from a .vsix is the same
for every extension. `build:vsix-pack` and `release:open-vsx` join this module, so the three share one
version rule: a release is its tag, any other build is the committed version.

WHAT IT ASKS, WITHOUT VS CODE, which no image here carries: a zip whose every member reads back against
its CRC; `extension.vsixmanifest` naming the identity and the version; `extension/package.json` with the
same name, publisher and version, an `engines.vscode`; and the `main` it names packaged, because a
package without it installs and then never activates.

THE RECORD HAS `test:file`'s SHAPE (si#553), because a release that uploads the .vsix compares the sha256
the record names with the file's own: the verdict is about those bytes and no others. A file that is not
there writes no record and says what builds it; a file that is there writes one either way, red with every
problem in it. An earlier record is removed first, so a refusal never leaves yesterday's verdict standing.
"""
from __future__ import annotations

import contextlib
import json
import os
import re
import shutil
import tempfile
import zipfile
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import Any, NamedTuple
from xml.etree import ElementTree

from simplon.adapters import checksum, docker, openvsx
from simplon.kernel import log, secrets
from simplon.manifest import artifactsection, context, outputs
from simplon.manifest import results as results_mod
from simplon.manifest.layout import validate_relative_dir
from simplon.model import artifactschema
from simplon.tasks import gitops, toolchain
from simplon.tasks.nuget import _inside_the_output_root
from simplon.tasks.release import VERSION as _TAG

SECTION = "artifacts"
ENTRY = artifactschema.VsixEntry

CHECK_COORDINATE = "test:vsix"
PACK_COORDINATE = "build:vsix-pack"
PUBLISH_COORDINATE = "release:open-vsx"
#: si#1122: the port of `release:open-vsx` that binds the entry its registry is read from.
PUBLISH_PORT = "vsix"

#: Where the product root is mounted in the toolchain container: `toolchain.declared`'s own default, so the
#: line `build:vsix-pack` runs is the line `toolchain:run` runs and `--out` is a path under the same mount.
WORKDIR = "/work"


class VersionRefused(ValueError):
    """A tag the extension cannot be stamped with, with the sentence that says why."""


def version_for(tag: str, committed: str) -> str:
    """The version the .vsix is stamped with, and the one `test:vsix` expects.

    A RELEASE IS ITS TAG: `vX.Y.Z` stamps `X.Y.Z`. Anything else given as a tag is refused rather than
    mapped, because a release passes only `vX.Y.Z` and a near miss stamped into a published file cannot
    be taken back. WITHOUT A TAG the version is the committed one, `0.0.0-dev` in package.json: semver,
    lower than every release, and one no registry takes as a release.
    """
    if not tag:
        return committed
    matched = _TAG.fullmatch(tag)
    if matched is None:
        raise VersionRefused(f"'{tag}' is no release tag vX.Y.Z, so the extension has no version to take from it")
    return ".".join(matched.groups())


def entry(document: Mapping[str, Any], name: str, coordinate: str, param: str = "file") -> artifactschema.VsixEntry:
    """The `artifacts:` entry `name` names, or a refusal listing the ones that exist.

    `param` is the body parameter the coordinate's port binds: `file` for `test:vsix`, `name` for the
    tasks that write or upload the file.

    The wording is `tasks.nuget._declared`'s, deliberately: a product reading refusals from two tasks
    should read the same sentence twice. Handed the DOCUMENT, so the refusal census walks it (si#928).
    """
    if not name:
        raise ValueError(f"which artifact? pin one with `with: {{ {param}: ... }}` from the `{SECTION}:` "
                         f"section, or pass --{param}")
    ctx = context.current()
    section = (document.get(SECTION) or {})
    if name not in section:
        raise ValueError(
            f"no artifact '{name}' in {ctx.manifest_path.name}'s `{SECTION}:` section; declared are: "
            f"{', '.join(sorted(section)) or '(none)'}")
    return artifactsection.entry(section, name, ENTRY, ctx.manifest_path.name, coordinate, param=param)


def source_manifest(root: Path, spec: artifactschema.VsixEntry) -> dict:
    """The committed `<source>/package.json` of the extension `spec` names, with its name, publisher and version."""
    where = validate_relative_dir(spec.extension or "", "`extension:` of the vsix entry",
                                  "give the extension's source directory under the product root",
                                  inside="the product root")
    package = root / where / "package.json"
    if not package.is_file():
        raise ValueError(f"{where}/package.json does not exist, so the extension's name, publisher and version "
                         f"are unknown; `extension:` names the directory that holds it")
    try:
        loaded = json.loads(package.read_text(encoding="utf-8"))
    except (UnicodeDecodeError, ValueError) as unreadable:
        raise ValueError(f"{where}/package.json is no JSON: {unreadable}") from unreadable
    if not isinstance(loaded, dict):
        raise ValueError(f"{where}/package.json is no JSON object")
    for key in ("name", "publisher", "version"):
        if not isinstance(loaded.get(key), str) or not loaded[key]:
            raise ValueError(f"{where}/package.json has no `{key}`, which a VS Code extension declares")
    return loaded


def inspect(vsix: Path, version: str, name: str, publisher: str) -> list[str]:
    """What is wrong with `vsix` as the extension `publisher.name` at `version`, or nothing.

    What VS Code reads when it installs a file, asked without VS Code: a zip whose every member reads back
    against its CRC; `extension.vsixmanifest` naming the identity and the version; `extension/package.json`
    with the same name, publisher and version, an `engines.vscode`; and the `main` it names packaged,
    because a package without it installs and then never activates.
    """
    shown = vsix.name
    try:
        archive = zipfile.ZipFile(vsix)
    except (OSError, zipfile.BadZipFile) as unreadable:
        return [f"{shown} is not a zip archive, so it is no VSIX: {unreadable}"]
    with archive:
        try:
            broken = archive.testzip()
        except (OSError, zipfile.BadZipFile, EOFError) as unreadable:
            return [f"{shown} does not read back: {unreadable}"]
        if broken is not None:
            return [f"{shown}'s member {broken} does not match its CRC, so the file is damaged"]
        members = set(archive.namelist())
        problems: list[str] = []
        for wanted in ("[Content_Types].xml", "extension.vsixmanifest", "extension/package.json"):
            if wanted not in members:
                problems.append(f"{shown} has no {wanted}, which every VSIX carries")
        if problems:
            return problems
        problems += _identity(archive.read("extension.vsixmanifest"), version, name, publisher)
        try:
            packaged = json.loads(archive.read("extension/package.json").decode("utf-8"))
        except (UnicodeDecodeError, ValueError) as unreadable:
            return [*problems, f"{shown}'s extension/package.json is no JSON: {unreadable}"]
        if not isinstance(packaged, dict):
            return [*problems, f"{shown}'s extension/package.json is no JSON object"]
        for key, wanted in (("name", name), ("publisher", publisher), ("version", version)):
            if packaged.get(key) != wanted:
                problems.append(f"{shown}'s extension/package.json says {key} {packaged.get(key)!r}, and "
                                f"{wanted!r} was expected")
        if not isinstance(packaged.get("engines"), dict) or not packaged["engines"].get("vscode"):
            problems.append(f"{shown}'s extension/package.json declares no `engines.vscode`, which VS Code "
                            f"refuses to install")
        main = packaged.get("main")
        if isinstance(main, str) and main:
            target = "extension/" + main.removeprefix("./")
            if target not in members and target + ".js" not in members:
                problems.append(f"{shown} does not carry {target}, the `main` its package.json names, so the "
                                f"extension would install and never activate")
        return problems


def _identity(manifest: bytes, version: str, name: str, publisher: str) -> list[str]:
    """What is wrong with `extension.vsixmanifest`'s `Identity`, the version VS Code's gallery reads."""
    try:
        root = ElementTree.fromstring(manifest)
    except ElementTree.ParseError as unreadable:
        return [f"extension.vsixmanifest is no XML: {unreadable}"]
    identity = next((element for element in root.iter() if element.tag.rsplit("}", 1)[-1] == "Identity"), None)
    if identity is None:
        return ["extension.vsixmanifest has no Identity"]
    found = {"Id": identity.get("Id"), "Publisher": identity.get("Publisher"), "Version": identity.get("Version")}
    wanted = {"Id": name, "Publisher": publisher, "Version": version}
    return [f"extension.vsixmanifest's Identity says {key} {found[key]!r}, and {wanted[key]!r} was expected"
            for key in wanted if found[key] != wanted[key]]


def check(file: str = "", tag: str = "", results: str = "") -> int:
    """Inspect the .vsix the `kind: vsix` entry `file` names and write the verdict to `results`.

    The version is `version_for(tag, committed)`. A refusal (an entry or a source that does not read, a tag
    that is no release, a file that is not there) is logged, returns 1 and writes no record; a file that is
    there writes a record either way, and a red one carries every problem.
    """
    record_path = results_mod.path_of(results) if results else None
    if record_path is not None:
        record_path.unlink(missing_ok=True)
    ctx = context.current()
    try:
        spec = entry(ctx.manifest_data(), file, CHECK_COORDINATE)
        reference = validate_relative_dir(spec.path or "", f"{ctx.manifest_path.name}: '{SECTION}.{file}': 'path'",
                                          "give the file's path under the product root, e.g. 'build/ext.vsix'",
                                          inside="the product root")
        committed = source_manifest(ctx.root, spec)
        version = version_for(tag, committed["version"])
    except ValueError as refused:
        log.error(f"{refused}; nothing was checked")
        return 1
    vsix = ctx.root / reference
    if not vsix.is_file():
        log.error(f"'{file}' has nothing at {reference}, so there is nothing to check; write it first "
                  f"(`build:vsix-pack` with `produces: {{ file: {file} }}`)")
        return 1
    digest = "sha256:" + checksum.sha256_of(vsix)
    problems = inspect(vsix, version, committed["name"], committed["publisher"])
    verdict = 1 if problems else 0
    if record_path is not None:
        record_path.parent.mkdir(parents=True, exist_ok=True)
        record_path.write_text(json.dumps({
            "file": file, "verdict": verdict,
            "runs": [{"reference": reference, "id": digest, "version": version, "verdict": verdict,
                      "problems": problems}]}, indent=2) + "\n", encoding="utf-8")
    label = f"{committed['publisher']}.{committed['name']} {version}"
    if problems:
        log.error(f"{reference} is not the extension {label}:\n  " + "\n  ".join(problems))
        return 1
    log.ok(f"{reference} is the extension {label}, {digest}")
    return 0


def node_line(spec: artifactschema.VsixEntry, argv: list[str], where: str, passes: tuple[str, ...] = (),
              name: str = "", home: str = "") -> list[str]:
    """The `docker run` line that runs `argv` in the entry's pinned image, in its `extension:` directory.

    THE KERNEL'S LINE AND NOT A COPY OF IT, the way firn built it (`_in_toolchain`, si#1041): `toolchain.declared`
    refuses an unpinned image and a bad `cwd`, and `toolchain.docker_argv` writes the line `toolchain:run`
    writes: `--rm`, `--init`, the name and the `simplon.run` label, `--user` as the caller, the checkout
    mounted at `WORKDIR` through `hostpath.translate`, and `HOME` under the output directory. No `-i`: the
    container's stdin is closed, so a tool that asks a question fails instead of waiting for one.

    IT RUNS IN `/work/<extension>`, NOT UNDER `layout: build_root:`. Every path a vsix entry names (`path`,
    `extension`, `readme`, `beside`) is relative to the product root, and every check here reads
    `<root>/<extension>`; a line that descended into the build root ran npm in a directory no check had read
    (security review of si#549). One base for all of them, so the directory checked is the directory run.

    `passes` are environment NAMES, each written as `-e NAME` so docker hands over its own value and the
    secret is in no argv and no log. `build:vsix-pack` passes none; the upload does, and it is the only
    caller that may. `home` is a HOME in container coordinates for the line instead of the shared one under
    the output directory: the publish passes a fresh one of its own (see `publish`). PURE apart from the
    product context.
    """
    cfg = toolchain.declared({"image": spec.image, "argv": argv, "workdir": WORKDIR, "cwd": spec.extension}, where)
    ctx = context.current()
    return toolchain.docker_argv(cfg, root=ctx.root, product=ctx.name, instance="",
                                 home=home or outputs.home_in_container(cfg.workdir),
                                 build_root="", extra=[], name=name, passes=passes)


def run_node(spec: artifactschema.VsixEntry, argv: list[str], where: str, passes: tuple[str, ...] = (),
             home: Path | None = None) -> int:
    """Run `argv` in the entry's node container and return its exit code.

    `home` is a directory under the product root the caller made for this line (the publish's fresh one);
    without it the line gets the shared `<output>/home`. The home is created and the tree's ownership checked
    first, as `toolchain:run` does, so a tree another
    uid left behind is refused in a sentence rather than as the tool's "permission denied". The refusal is
    RAISED as a ValueError, not returned as 1: both callers log a refusal once, with what was not done, and
    a returned 1 read as the tool's own exit code and was reported a second time as the tool failing. The
    container is run by `docker.run_container`, which stops it by name on an interrupt (si#409).
    """
    ctx = context.current()
    name = docker.container_name(ctx.name)
    inside = f"{WORKDIR}/{home.relative_to(ctx.root).as_posix()}" if home is not None else ""
    line = node_line(spec, argv, where, passes, name, home=inside)
    if home is None:
        outputs.ensure_home()
    fault = docker.ownership_fault([outputs.root()], ctx.root)
    if fault:
        raise ValueError(fault)
    return docker.run_container(line, name).rc


def pack_argv(version: str, out: str, readme: str) -> list[str]:
    """`vsce package` at `version`, writing `out`.

    THE VERSION AS AN ARGUMENT with `--no-update-package-json` (firn#1437): vsce stamps it into the package's
    `package.json` and `extension.vsixmanifest` and leaves the committed file alone, so a release leaves no
    edit in the checkout. `--no-install` so the vsce that runs is the one `npm ci` installed from the lock.
    """
    return ["npx", "--no-install", "vsce", "package", version, "--no-update-package-json", "--out", out,
            *(["--readme-path", readme] if readme else [])]


def _beside(root: Path, source: Path, spec: artifactschema.VsixEntry) -> None:
    """Copy each `beside:` file next to the source's package.json, where vsce looks for it, or refuse naming it.

    THE LICENCE TRAVELS WITH THE PACKAGE and is copied rather than checked in twice (firn): a second copy in git
    is a second thing to keep right, and a symlink is a file Windows checkouts do not reliably get.

    WHAT IS COPIED IS PUBLISHED (si#943): `release:open-vsx` uploads the package, so a `beside:` file that is
    anything but a regular file inside the checkout would put a host file on a public marketplace. The path is
    relative without `..`, the file itself is no symlink, and it resolves under the root, so a symlinked
    directory on the way cannot lead out either. The destination is held too: the extension directory must
    resolve under the root, and `copyfile` writes through a symlink standing where the copy goes, onto
    whatever file it names.
    """
    inside = root.resolve()
    copies: list[tuple[Path, Path]] = []  # every entry is held before the first one is copied
    if spec.beside and not source.resolve().is_relative_to(inside):
        raise ValueError(f"{source.relative_to(root).as_posix()} resolves to {source.resolve()}, outside the "
                         f"product root, and the `beside:` files would be copied there: name the extension "
                         f"directory in this checkout")
    for relative in spec.beside or []:
        where = validate_relative_dir(relative, "`beside:` of the vsix entry",
                                      "name a file under the product root", inside="the product root")
        found = root / where
        if found.is_symlink():
            raise ValueError(f"{where} is a symlink, and a `beside:` file is published as it is copied: name the "
                             f"regular file it points at")
        if not found.is_file():
            raise ValueError(f"{where} is not in this checkout, and the extension's package.json may declare it. "
                             f"vsce asks about a missing licence on stdin, which a build step cannot answer "
                             f"(firn#315); `beside:` names files that must exist")
        if not found.resolve().is_relative_to(inside):
            raise ValueError(f"{where} resolves to {found.resolve()}, outside the product root, and a `beside:` "
                             f"file is published as it is copied: name a file in this checkout")
        target = source / found.name
        if target.resolve() == found.resolve():  # a file already beside package.json stays put
            continue
        if target.is_symlink():
            raise ValueError(f"{target.relative_to(root).as_posix()} is a symlink, and copying `beside:` "
                             f"{where} there would write through it: remove the link")
        copies.append((found, target))
    for found, target in copies:
        shutil.copyfile(found, target, follow_symlinks=False)


def pack(name: str = "", tag: str = "") -> int:
    """Write the .vsix the `kind: vsix` entry `name` declares, stamped with the version the tag names.

    The order is the refusals' order: entry, version and pinned image, the path inside the output root, the
    `beside:` files and the listing page, all before docker; then the old file removed, `npm ci`, the
    extension's own vsce required, `vsce package`, and the file required. A refusal is logged and returns 1, a
    failed step returns its own code.

    IT COMPILES NOTHING ITSELF (si#549 F1): vsce runs the extension's `vscode:prepublish` script, so an
    extension that is built (TypeScript, a bundler) declares one, e.g. `"vscode:prepublish": "npm run compile"`.

    NO FINGERPRINT SKIP, by ruling: it rebuilds every time. Producers on the tag run once (si#789), so a
    skip buys nothing there, and a cache is one more "nothing to do" that could pass for "packed". The file is
    removed first, so "it is there afterwards" means this run wrote it.
    """
    ctx = context.current()
    try:
        spec = entry(ctx.manifest_data(), name, PACK_COORDINATE, param="name")
        reference = validate_relative_dir(spec.path or "", f"{ctx.manifest_path.name}: '{SECTION}.{name}': 'path'",
                                          "give the file's path under the product root, e.g. 'build/ext.vsix'",
                                          inside="the product root")
        committed = source_manifest(ctx.root, spec)
        version = version_for(tag, committed["version"])
        docker.pinned_image(spec.image or "", f"artifact '{name}'",
                            hint="a published extension names the node it was built with")
        target = _inside_the_output_root(ctx.root, reference, name)
        source = ctx.root / validate_relative_dir(spec.extension or "", "`extension:` of the vsix entry", "",
                                                  inside="the product root")
        _beside(ctx.root, source, spec)
        readme = validate_relative_dir(spec.readme, "`readme:` of the vsix entry",
                                       "name the listing page under the extension directory",
                                       inside="the extension directory") if spec.readme else ""
        if readme and not (source / readme).is_file():
            # Named rather than left to vsce, which does not refuse a missing `--readme-path` file: it fails
            # with a bare ENOENT, and the path alone does not say that the page a marketplace shows went missing.
            raise ValueError(f"{(source / readme).relative_to(ctx.root).as_posix()} is not in this checkout, "
                             f"and it is the page the listing shows")
    except ValueError as refused:
        log.error(f"{refused}; nothing was packaged")
        return 1
    except SystemExit as refused:  # `docker.pinned_image` said why, with log.die
        return int(refused.code) if isinstance(refused.code, int) and refused.code else 1

    target.parent.mkdir(parents=True, exist_ok=True)
    target.unlink(missing_ok=True)
    docker.ensure_docker()
    out = f"{WORKDIR}/{reference}"
    log.info(f"packing {spec.extension} as {version} into {reference}")
    try:
        rc = run_node(spec, ["npm", "ci"], PACK_COORDINATE)
        if rc != 0:
            log.error(f"npm ci failed with {rc}, so {reference} was not packaged; see the output above")
            return rc
        if not (source / "node_modules" / ".bin" / "vsce").exists():
            log.error(f"npm ci installed no vsce in {spec.extension}, so {reference} was not packaged: the pack runs "
                      f"the extension's own pinned vsce; add `@vscode/vsce` to its devDependencies and commit the lock")
            return 1
        rc = run_node(spec, pack_argv(version, out, readme), PACK_COORDINATE)
        if rc != 0:
            # The container's stdin is closed, so a tool that asks a question fails instead of waiting for
            # one (firn#315): `vsce` asks `[y/N]` when it finds no LICENSE, and a prompt in a build hangs it.
            # Said as a possibility only: most failures (a missing `main`, a compile error) are something else.
            log.error(f"npx --no-install vsce failed with {rc}, so {reference} was not packaged; see the output "
                      f"above (if vsce asked a question, it failed because the container's stdin is closed)")
            return rc
    except ValueError as refused:
        log.error(f"{refused}; nothing was packaged")
        return 1
    except SystemExit as refused:
        return int(refused.code) if isinstance(refused.code, int) and refused.code else 1
    if not target.is_file():
        log.error(f"every step succeeded and {reference} is not there - a pack that made nothing is not a pack; "
                  f"check `vsce package --out`")
        return 1
    log.ok(f"packed {reference} {version}, {target.stat().st_size} bytes: {target}")
    return 0


#: The token `ovsx publish` reads from its environment. It reaches the container by NAME only (`-e OVSX_PAT`),
#: and only on the publish line: the publish's `npm ci --ignore-scripts` gets no secret.
TOKEN_VAR = "OVSX_PAT"

#: si#1122 (Marco, 2026-12-12): the `kind: vsix` key that names the Open VSX server a release publishes to, one
#: per release, and the keys it takes. Without it: open-vsx.org with OVSX_PAT, as before.
REGISTRY_KEY = "open_vsx"
URL, URL_FROM, TOKEN_FROM = "url", "url_from", "token_from"

#: A variable or secret name, as GitHub and a POSIX shell both take one.
_VARIABLE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


class Registry(NamedTuple):
    """Where `release:open-vsx` publishes: a literal `url`, or the variable `url_from` the URL is read from at run
    time, and the secret `token` the publish token is read from. Exactly one of `url` and `url_from` is set."""

    url: str
    url_from: str
    token: str


#: The registry of an entry without `open_vsx:`: open-vsx.org, its token OVSX_PAT, and no `--registryUrl`.
OPEN_VSX = Registry(openvsx.REGISTRY, "", TOKEN_VAR)


def registry_of(spec: artifactschema.VsixEntry, where: str) -> Registry:
    """The registry the entry `spec` publishes to, or a refusal naming the key (si#1122).

    `open_vsx: { url_from: <variable or secret> }` reads the URL when the publish runs, so a release can name a
    server per repository and leave it unset where it publishes nowhere: the derived promotion job is skipped
    then (`simplon.tasks.releasepipeline`), and the body refuses rather than publishing to open-vsx.org.
    `open_vsx: { url: <URL> }` names it in the file. Either way `token_from:` names the secret its token is read
    from: the server is not open-vsx.org, so OVSX_PAT, open-vsx.org's token, is not handed to it by default.

    The URL is held to the read-back's rule (`openvsx.scheme_fault`): https, or http to a loopback host."""
    table = spec.open_vsx
    if table is None:
        return OPEN_VSX
    shown = f"{where}: `{REGISTRY_KEY}:`"
    unknown = sorted(set(table) - {URL, URL_FROM, TOKEN_FROM})
    if unknown:
        raise ValueError(f"{shown} takes `{URL}:` or `{URL_FROM}:`, and `{TOKEN_FROM}:`; "
                         f"{', '.join(f'`{key}:`' for key in unknown)} is none of them")
    url, url_from, token = (str(table.get(key) or "").strip() for key in (URL, URL_FROM, TOKEN_FROM))
    if url and url_from:
        raise ValueError(f"{shown} names the server twice, as `{URL}:` and as `{URL_FROM}:`, and a release "
                         f"publishes to one; keep one of them")
    if not url and not url_from:
        raise ValueError(f"{shown} names no server: give `{URL_FROM}:` the repository variable or secret the URL is "
                         f"read from, or `{URL}:` the URL, or take `{REGISTRY_KEY}:` out to publish to open-vsx.org")
    for key, name in ((URL_FROM, url_from), (TOKEN_FROM, token)):
        if name and not _VARIABLE.fullmatch(name):
            raise ValueError(f"{shown} `{key}: {name}` is no variable name (letters, digits and `_`, not starting "
                             f"with a digit): it names the variable, never its value")
    if not token:
        raise ValueError(f"{shown} names a server and no `{TOKEN_FROM}:`, the secret its publish token is read "
                         f"from; {TOKEN_VAR} is open-vsx.org's and is not handed to another server")
    if url and (fault := openvsx.scheme_fault(url)):
        raise ValueError(f"{shown} `{URL}:` {fault}")
    return Registry(url, url_from, token)


def registry_declared(document: Mapping[str, Any], name: str) -> Registry:
    """`registry_of` the `kind: vsix` entry `name` in the manifest `document`, as a derived release reads it before
    any body runs; `OPEN_VSX` where `name` declares no vsix (the hand-off refuses that elsewhere)."""
    section = document.get(SECTION)
    body = section.get(name) if isinstance(section, Mapping) else None
    if not isinstance(body, Mapping) or body.get("kind") != ENTRY.KIND:
        return OPEN_VSX
    return registry_of(ENTRY.model_validate(dict(body)), f"artifact '{name}'")


def registry_url(registry: Registry, environ: Mapping[str, str] | None = None) -> str:
    """The URL `registry` publishes to as this run sees it: the literal, or the value of `url_from`, or a refusal
    when that is unset or empty, or not https. A run asked to publish never falls back to open-vsx.org."""
    if not registry.url_from:
        return registry.url
    value = ((os.environ if environ is None else environ).get(registry.url_from) or "").strip()
    if not value:
        raise ValueError(f"{registry.url_from} is not set, and `{REGISTRY_KEY}: {{ {URL_FROM}: {registry.url_from} }}` "
                         f"reads the registry's URL from it, so there is nowhere to publish to. Set it (the derived "
                         f"release skips this command while the repository's {registry.url_from} is unset), or pass "
                         f"it with `env: {{ pass: [{registry.url_from}] }}` on the publish command")
    fault = openvsx.scheme_fault(value)
    if fault:
        raise ValueError(f"{registry.url_from} names the registry, and {fault}")
    return value


@contextlib.contextmanager
def _token_as_ovsx_pat(token: str) -> Iterator[None]:
    """`ovsx publish` reads its token from OVSX_PAT and no other name, and the container line passes it by name.
    A registry whose token is another secret has its value under OVSX_PAT for the line and no longer, so
    open-vsx.org's OVSX_PAT never reaches another server and the value is in no argv."""
    if token == TOKEN_VAR:
        yield
        return
    before = secrets.read(TOKEN_VAR)  # open-vsx.org's, put back after the line ("" and unset alike: unset)
    os.environ[TOKEN_VAR] = secrets.read(token)
    try:
        yield
    finally:
        if not before:
            if TOKEN_VAR in os.environ:
                del os.environ[TOKEN_VAR]
        else:
            os.environ[TOKEN_VAR] = before


#: Seconds the read-back waits for the published version to show. Open VSX may scan an upload before it
#: lists it, and firn measured the Marketplace's index lagging a minute or two; past this the verdict is red.
READBACK_LIMIT = 300


#: What npm reads from the extension directory on the publish's path: its project config, the manifest and the
#: lock `npm ci` installs from (a shrinkwrap wins over the lock). Each must be byte for byte what HEAD holds.
NPM_INPUTS = (".npmrc", "package.json", "package-lock.json", "npm-shrinkwrap.json")


def npm_inputs_as_committed(root: Path, extension: str) -> None:
    """Refuse, naming each file, unless every one of `NPM_INPUTS` in `root/extension` is exactly what HEAD holds.

    A file HEAD holds must be there with the same blob id; a file HEAD does not hold must not be there, ignored
    or not: an `.npmrc` git does not know is one a build step may have written. A git that cannot answer is a
    refusal, never "unchanged".

    GIT RUNS AT THE PRODUCT ROOT, never in the extension directory, and the extension must belong to the
    product's repository: the top level git finds from the extension must be the one it finds from the root.
    `git -C <extension>` would otherwise find a `.git` planted inside the extension first and compare against
    that repository's own commit (measured in the security review of si#549). The product root itself may sit
    below its repository's top level; `ls-tree` and `hash-object` take paths relative to the directory git runs
    in, so `<extension>/<name>` from the root names the same files from that top level.

    BLOB IDS, NOT `git status`: `git ls-tree HEAD` against `git hash-object --no-filters`, so no index flag (an
    `assume-unchanged` a script could set) has a say, and no filter driver runs. Running filters is not an
    option: a filter driver comes from `.git/config`, which a build step in the same tree can write, and it
    would run on the host, in the kernel's environment, which holds the token. The price, accepted: a checkout
    whose eol or filter attributes (`text eol=crlf`, LFS) rewrite one of these files on checkout is refused,
    because its working bytes are not the committed blob.

    WHAT IT CATCHES AND WHAT IT CANNOT: drift (a file edited, deleted or added after the commit) and an npm input
    planted in the extension directory by something that did not also forge a commit. A product below its
    repository's top level makes the forgery cheap: a pack can `git init` and commit at the product root, and the
    check then compares against that repository. It is no boundary against a hostile build step in the same checkout: a
    pack's install scripts can also write the product's `.git` (HEAD, refs, objects). That boundary is a
    separate checkout no pack ran in (see `publish`).
    """
    shown = extension
    tops = []
    for where in (root, root / extension):
        top = gitops.git(where, "rev-parse", "--show-toplevel")
        if not top.ok:
            said = (top.err or top.out).strip() or f"exit {top.rc}"
            raise ValueError(f"git could not say what HEAD holds in {shown} ({said}), and the publish reads npm's "
                             f"inputs there only as committed; publish from a git checkout")
        tops.append(Path(top.out.strip()).resolve())
    if tops[0] != tops[1]:
        raise ValueError(f"{shown} is a git repository of its own ({tops[1]}), not part of the product's ({tops[0]}), "
                         f"so its HEAD says nothing about what the product committed; remove {shown}/.git, which a "
                         f"build step may have made, or publish from a fresh checkout")
    paths = [f"{extension}/{name}" for name in NPM_INPUTS]
    listed = gitops.git(root, "ls-tree", "-z", "HEAD", "--", *paths)
    if not listed.ok:
        said = (listed.err or listed.out).strip() or f"exit {listed.rc}"
        raise ValueError(f"git could not say what HEAD holds in {shown} ({said}), and the publish reads npm's "
                         f"inputs there only as committed; publish from a git checkout")
    committed: dict[str, str] = {}
    for record in filter(None, listed.out.split("\0")):
        meta, _, path = record.partition("\t")
        committed[path] = meta.split()[-1]
    present = [path for path in paths if (root / path).exists() or (root / path).is_symlink()]
    hashed = gitops.git(root, "hash-object", "--no-filters", "--", *present) if present else None
    if hashed is not None and not hashed.ok:
        said = (hashed.err or hashed.out).strip() or f"exit {hashed.rc}"
        raise ValueError(f"git could not hash {', '.join(present)} ({said}), so nothing says they are what was "
                         f"committed; each must be a regular file as committed")
    found = dict(zip(present, hashed.out.split())) if hashed is not None else {}
    differ = []
    for path in paths:
        if path in committed and path not in found:
            differ.append(f"{path} is committed and missing")
        elif path in found and path not in committed:
            differ.append(f"{path} is not committed")
        elif path in found and found[path] != committed[path]:
            differ.append(f"{path}'s committed bytes differ from the working file (a checkout whose eol or "
                          f"filter attributes rewrite npm's inputs is not supported for publishing)")
    if differ:
        raise ValueError(f"{'; '.join(differ)}. npm reads these on the token's path, and a build step that ran "
                         f"before (a pack's install scripts) may have written them; publish from a fresh checkout, "
                         f"which the release job is, or commit the change")


def fresh_home() -> Path:
    """A new, empty directory under the output root for the publish's lines to use as HOME, or a refusal.

    Unique per call (`mkdtemp`), so no earlier run and no `build:vsix-pack` has written to it. The output root's
    ownership is checked first, as `run_node` does, so a tree another uid left is refused in a sentence rather
    than as a PermissionError.
    """
    ctx = context.current()
    fault = docker.ownership_fault([outputs.root()], ctx.root)
    if fault:
        raise ValueError(fault)
    try:
        outputs.root().mkdir(parents=True, exist_ok=True)
        return Path(tempfile.mkdtemp(prefix="publish-home-", dir=outputs.root()))
    except OSError as failed:
        raise ValueError(f"no fresh home for the publish could be made under {outputs.root()}: {failed}") from failed


def publish_argv(vsix_in_container: str, registry: str = "") -> list[str]:
    """`ovsx publish` of the file at `vsix_in_container`, with the `ovsx` the extension's lock installed.

    `--workspaces=false` keeps npm's prefix at the extension: without it a `package.json` with `workspaces` above
    the extension moves the prefix there, and that directory's `.npmrc` and `node_modules/.bin`, which no check
    reads, drive the line (measured in the security review of si#549: a parent `script-shell` ran with the
    token). As a FLAG: the environment form `npm_config_workspaces=false` makes npm refuse the line.

    `registry` (si#1122) is the server's URL as `--registryUrl`; "" for open-vsx.org, the line as it was.
    """
    return ["npx", "--workspaces=false", "--no-install", "ovsx", "publish", "--packagePath", vsix_in_container,
            *(["--registryUrl", registry] if registry else [])]


def _checked(reference: str, digest: str) -> bool:
    """True when the bound evidence names `reference` with `digest` and with no other digest, else False after
    saying why (`results.untested`, the one rule every release applies)."""
    return not results_mod.refused_untested(
        PUBLISH_COORDINATE, [(reference, {digest})],
        "run test:vsix on it with its result bound to `evidence`, then publish")


def publish(name: str = "", tag: str = "", dry_run: bool = False) -> int:
    """Publish the checked .vsix the `kind: vsix` entry `name` declares to Open VSX, and read it back.

    THE SERVER is open-vsx.org with OVSX_PAT, or the one the entry's `open_vsx:` names with its own token
    (si#1122, `registry_of`): the lookup, `--registryUrl` and the read-back all ask that one. A `url_from:` that is
    unset here is a refusal, never open-vsx.org: the derived release skips the job instead, and says so.

    THE ORDER IS THE REFUSALS' ORDER, and every refusal comes before a container starts: the entry, a release
    tag (no development build reaches a registry), the file, its inspection at the tag's version, and the
    evidence naming these bytes (si#553). Then Open VSX is ASKED before the token is: a version already there
    with these bytes is "present, nothing to do", with other bytes a refusal naming both, and a lookup with no
    answer is a refusal too, never "absent" (a network blip must not publish). So a dry run needs no token and
    still says what the registry holds. Then npm's inputs as committed, the token, a fresh HOME,
    `npm ci --ignore-scripts` with no secret, the extension's
    own `ovsx` required, the .vsix hashed again, and `ovsx publish` with OVSX_PAT passed by name. Last the
    read-back: `ovsx` exiting 0 is not the registry holding these bytes, so the version must show with this
    sha256 within `READBACK_LIMIT` seconds.

    NO INSTALL SCRIPTS ON THE TOKEN'S PATH (security review of si#549): `npm ci` runs every dependency's
    lifecycle scripts in the tree whose `node_modules/.bin/ovsx` then runs with OVSX_PAT, so a compromised
    dependency could replace the tool that is handed the token. `--ignore-scripts` means the token's line runs
    only what npm unpacked from the lock, never code an install script wrote. `build:vsix-pack` keeps plain
    `npm ci`: it holds no secret, and an extension's build may need its scripts. OPEN MEASUREMENT: that `ovsx`
    publishes without its own install scripts is not measured here (no docker e2e on this machine); the first
    acceptance run against Open VSX measures it.

    NOR CONFIG A PACK COULD HAVE WRITTEN (second round of that review): `--ignore-scripts` does not stop npm
    configuration from injecting code (`node-options=--require ...`, a registry, `script-shell`), and the pack's
    install scripts run in the same tree with the shared `<output>/home` as HOME. Three things narrow that:
    the two publish lines get a HOME of their own, new and empty (`fresh_home`) and removed afterwards, so no
    `~/.npmrc`, npm cache or `~/.node_modules` from an earlier run reaches them; both carry `--workspaces=false`,
    so a `package.json` with `workspaces` above the extension cannot move npm's prefix (and its `.npmrc` and
    `node_modules/.bin`) out of the extension; and `NPM_INPUTS` in the extension must be byte for byte what HEAD
    holds (`npm_inputs_as_committed`), checked before the token is asked for, so a dry run says what a real run
    would refuse. The container's environment is HOME, the token by name and the image's own (pinned by
    digest), and npm's global config is the image's, inside a `--rm` container.

    THAT IS NO BOUNDARY AGAINST A HOSTILE PACK IN THE SAME CHECKOUT, and it does not claim to be one. The check
    catches drift and an npm input planted in the extension by something that forged no commit; a pack's install
    scripts can also write the product's `.git` (a forged HEAD, or a repository of their own at a product root
    below the top level), a `node_modules` above the extension that node falls back to for a module
    the extension's install lacks, and `.git/config` that a later host `git status` executes. The boundary is a
    separate checkout no pack ran in: the promotion job that downloads the .vsix and its `test:vsix` record. So
    the derivable shape with pack, test and publish in one `release` job is unsafe for the token, not only for
    reproducibility. Unmeasured: a self-hosted runner that reuses `.git` across jobs keeps what an earlier job
    wrote there.

    THE BYTES ARE HASHED AGAIN right before `ovsx publish`: they were compared with the evidence before
    `npm ci`, and anything that writes to the tree in between could swap them. A changed file is refused,
    naming both digests.
    """
    ctx = context.current()
    try:
        spec = entry(ctx.manifest_data(), name, PUBLISH_COORDINATE, param="name")
        if not tag:
            raise ValueError("no tag given, and no development build reaches a registry: pass the release tag "
                             "vX.Y.Z the package was stamped with")
        reference = validate_relative_dir(spec.path or "", f"{ctx.manifest_path.name}: '{SECTION}.{name}': 'path'",
                                          "give the file's path under the product root, e.g. 'build/ext.vsix'",
                                          inside="the product root")
        committed = source_manifest(ctx.root, spec)
        version = version_for(tag, committed["version"])
        docker.pinned_image(spec.image or "", f"artifact '{name}'",
                            hint="a published extension names the node it was built with")
        registry = registry_of(spec, f"{ctx.manifest_path.name}: '{SECTION}.{name}'")
        url = registry_url(registry)
    except ValueError as refused:
        log.error(f"{refused}; nothing was published")
        return 1
    except SystemExit as refused:  # `docker.pinned_image` said why, with log.die
        return int(refused.code) if isinstance(refused.code, int) and refused.code else 1
    vsix = ctx.root / reference
    if not vsix.is_file():
        log.error(f"'{name}' has nothing at {reference}, so there is nothing to publish; write it first "
                  f"(`build:vsix-pack` with `produces: {{ name: {name} }}`) and check it (`test:vsix`)")
        return 1
    namespace, extension = committed["publisher"], committed["name"]
    label = f"{namespace}.{extension} {version}"
    server = "Open VSX" if registry == OPEN_VSX else f"the Open VSX server {url}"
    problems = inspect(vsix, version, extension, namespace)
    if problems:
        log.error(f"{reference} is not the extension {label}, so nothing was published:\n  " + "\n  ".join(problems))
        return 1
    sha = checksum.sha256_of(vsix)
    digest = "sha256:" + sha
    if not _checked(reference, digest):
        return 1

    held = openvsx.lookup(namespace, extension, version, registry=url)
    if held.state is openvsx.State.UNKNOWN:
        log.error(f"{server} did not say whether it holds {label}, so nothing was published: {held.reason}. "
                  f"Rerun when the registry answers")
        return 1
    if held.state is openvsx.State.PRESENT:
        if held.sha256 == sha:
            log.ok(f"{label} is on {server} with these bytes ({digest}): present, nothing to do")
            return 0
        log.error(f"{label} is on {server} as sha256:{held.sha256}, and {reference} is {digest}: a published "
                  f"version cannot be replaced, so nothing was published. Release a new version")
        return 1

    try:
        npm_inputs_as_committed(ctx.root, validate_relative_dir(spec.extension or "", "`extension:` of the vsix "
                                                                "entry", "", inside="the product root"))
    except ValueError as refused:
        log.error(f"{refused}; nothing was published")
        return 1

    if not dry_run and not secrets.read(registry.token):
        log.error(f"{registry.token} is not set, so {label} cannot be published to {server} and nothing was "
                  f"started: pass it with `env: {{ pass: [{registry.token}] }}` on the publish command, from the "
                  f"repository's secrets")
        return 1

    docker.ensure_docker()
    home: Path | None = None
    try:
        home = fresh_home()
        rc = run_node(spec, ["npm", "ci", "--ignore-scripts", "--workspaces=false"], PUBLISH_COORDINATE, home=home)
        if rc != 0:
            log.error(f"npm ci --ignore-scripts --workspaces=false failed with {rc}, so nothing was published (see the output above)")
            return rc
        source = ctx.root / validate_relative_dir(spec.extension or "", "`extension:` of the vsix entry", "",
                                                  inside="the product root")
        if not (source / "node_modules" / ".bin" / "ovsx").exists():
            log.error(f"npm ci installed no ovsx in {spec.extension}, so nothing was published: the publish runs the "
                      f"extension's own pinned ovsx; add `ovsx` to its devDependencies and commit the lock")
            return 1
        if (now := "sha256:" + checksum.sha256_of(vsix) if vsix.is_file() else "gone") != digest:
            log.error(f"{reference} changed while the publish was being prepared: it was checked as {digest} and is "
                      f"{now} now, so nothing was published; rebuild and check it again")
            return 1
        if dry_run:
            log.ok(f"dry run: would publish {label} ({digest}) from {reference}; {server} does not hold it yet")
            return 0
        log.info(f"publishing {label} ({digest}) from {reference} to {server}")
        with _token_as_ovsx_pat(registry.token):
            rc = run_node(spec, publish_argv(f"{WORKDIR}/{reference}", "" if registry == OPEN_VSX else url),
                          PUBLISH_COORDINATE, passes=(TOKEN_VAR,), home=home)
    except ValueError as refused:
        log.error(f"{refused}; nothing was published")
        return 1
    except SystemExit as refused:
        return int(refused.code) if isinstance(refused.code, int) and refused.code else 1
    finally:
        if home is not None:
            try:
                shutil.rmtree(home)
            except OSError as left:
                log.warn(f"the publish's home {home} was not removed ({left}); no run uses it again, delete it")
    if rc != 0:
        # NOT "was not published": ovsx can fail after the upload landed, or on a previous attempt's upload
        # that is not indexed yet, and the rerun's lookup is what tells the two apart.
        log.error(f"ovsx publish failed with {rc}; see the output above. If {server} shows {label} later, "
                  f"rerunning this job confirms it rather than publishing again")
        return rc

    seen = openvsx.visible(namespace, extension, version, registry=url, limit=READBACK_LIMIT)
    if seen.state is openvsx.State.PRESENT and seen.sha256 == sha:
        log.ok(f"published {label} to {server} and read it back: {digest}")
        return 0
    if seen.state is openvsx.State.PRESENT:
        log.error(f"published {label}, and {server} serves sha256:{seen.sha256} where {reference} is {digest}: "
                  f"the registry does not hold the checked bytes")
        return 1
    detail = f" (last answer: {seen.reason})" if seen.reason else ""
    log.error(f"published (ovsx rc 0) but not visible after {READBACK_LIMIT} s; rerun this job to confirm{detail}")
    return 1
