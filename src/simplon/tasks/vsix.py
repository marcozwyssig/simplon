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

import json
import shutil
import zipfile
from pathlib import Path
from xml.etree import ElementTree

from simplon.adapters import checksum, docker
from simplon.kernel import log
from simplon.manifest import artifactsection, context, layout, outputs
from simplon.manifest import results as results_mod
from simplon.manifest.layout import validate_relative_dir
from simplon.model import artifactschema
from simplon.tasks import toolchain
from simplon.tasks.nuget import _inside_the_output_root
from simplon.tasks.release import VERSION as _TAG

SECTION = "artifacts"
ENTRY = artifactschema.VsixEntry

CHECK_COORDINATE = "test:vsix"
PACK_COORDINATE = "build:vsix-pack"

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


def entry(name: str, coordinate: str, param: str = "file") -> artifactschema.VsixEntry:
    """The `artifacts:` entry `name` names, or a refusal listing the ones that exist.

    `param` is the body parameter the coordinate's port binds: `file` for `test:vsix`, `name` for the
    tasks that write or upload the file.

    The wording is `tasks.nuget._declared`'s, deliberately: a product reading refusals from two tasks
    should read the same sentence twice.
    """
    if not name:
        raise ValueError(f"which artifact? pin one with `with: {{ {param}: ... }}` from the `{SECTION}:` "
                         f"section, or pass --{param}")
    ctx = context.current()
    section = (ctx.manifest_data().get(SECTION) or {})
    if name not in section:
        raise ValueError(
            f"no artifact '{name}' in {ctx.manifest_path.name}'s `{SECTION}:` section; declared are: "
            f"{', '.join(sorted(section)) or '(none)'}")
    return artifactsection.entry(section, name, ENTRY, ctx.manifest_path.name, coordinate, param=param)


def source_manifest(root: Path, spec: artifactschema.VsixEntry) -> dict:
    """The committed `<source>/package.json` of the extension `spec` names, with its name, publisher and version."""
    where = validate_relative_dir(spec.source or "", "`source:` of the vsix entry",
                                  "give the extension's source directory under the product root",
                                  inside="the product root")
    package = root / where / "package.json"
    if not package.is_file():
        raise ValueError(f"{where}/package.json does not exist, so the extension's name, publisher and version "
                         f"are unknown; `source:` names the directory that holds it")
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
        spec = entry(file, CHECK_COORDINATE)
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
              name: str = "") -> list[str]:
    """The `docker run` line that runs `argv` in the entry's pinned image, in its `source:` directory.

    THE KERNEL'S LINE AND NOT A COPY OF IT, the way firn built it (`_in_toolchain`, si#1041): `toolchain.declared`
    refuses an unpinned image and a bad `cwd`, and `toolchain.docker_argv` writes the line `toolchain:run`
    writes: `--rm`, `--init`, the name and the `simplon.run` label, `--user` as the caller, the checkout
    mounted at `WORKDIR` through `hostpath.translate`, and `HOME` under the output directory. No `-i`: the
    container's stdin is closed, so a tool that asks a question fails instead of waiting for one.

    `passes` are environment NAMES, each written as `-e NAME` so docker hands over its own value and the
    secret is in no argv and no log. `build:vsix-pack` passes none; the upload does, and it is the only
    caller that may. PURE apart from the product context.
    """
    cfg = toolchain.declared({"image": spec.image, "argv": argv, "workdir": WORKDIR, "cwd": spec.source}, where)
    ctx = context.current()
    return toolchain.docker_argv(cfg, root=ctx.root, product=ctx.name, instance="",
                                 home=outputs.home_in_container(cfg.workdir),
                                 build_root=layout.declared(ctx.manifest_data()).build_root,
                                 extra=[], name=name, passes=passes)


def run_node(spec: artifactschema.VsixEntry, argv: list[str], where: str, passes: tuple[str, ...] = ()) -> int:
    """Run `argv` in the entry's node container and return its exit code.

    The home is created and the tree's ownership checked first, as `toolchain:run` does, so a tree another
    uid left behind is refused in a sentence rather than as the tool's "permission denied". The container
    is run by `docker.run_container`, which stops it by name on an interrupt (si#409).
    """
    ctx = context.current()
    name = docker.container_name(ctx.name)
    line = node_line(spec, argv, where, passes, name)
    outputs.ensure_home()
    fault = docker.ownership_fault([outputs.root()], ctx.root)
    if fault:
        log.error(fault)
        return 1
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
    """
    for relative in spec.beside or []:
        where = validate_relative_dir(relative, "`beside:` of the vsix entry",
                                      "name a file under the product root", inside="the product root")
        found = root / where
        if not found.is_file():
            raise ValueError(f"{where} is not in this checkout, and the extension's package.json may declare it. "
                             f"vsce asks about a missing licence on stdin, which a build step cannot answer "
                             f"(firn#315); `beside:` names files that must exist")
        shutil.copyfile(found, source / found.name)


def pack(name: str = "", tag: str = "") -> int:
    """Write the .vsix the `kind: vsix` entry `name` declares, stamped with the version the tag names.

    The order is the refusals' order: entry, version and pinned image, the path inside the output root, the
    `beside:` files and the listing page, all before docker; then the old file removed, `npm ci`, `vsce package`,
    and the file required. A refusal is logged and returns 1, a failed step returns its own code.

    NO FINGERPRINT SKIP, by ruling: it rebuilds every time. Producers on the tag run once (si#789), so a
    skip buys nothing there, and a cache is one more "nothing to do" that could pass for "packed". The file is
    removed first, so "it is there afterwards" means this run wrote it.
    """
    ctx = context.current()
    try:
        spec = entry(name, PACK_COORDINATE, param="name")
        reference = validate_relative_dir(spec.path or "", f"{ctx.manifest_path.name}: '{SECTION}.{name}': 'path'",
                                          "give the file's path under the product root, e.g. 'build/ext.vsix'",
                                          inside="the product root")
        committed = source_manifest(ctx.root, spec)
        version = version_for(tag, committed["version"])
        docker.pinned_image(spec.image or "", f"artifact '{name}'",
                            hint="a published extension names the node it was built with")
        target = _inside_the_output_root(ctx.root, reference, name)
        source = ctx.root / validate_relative_dir(spec.source or "", "`source:` of the vsix entry", "", inside="the product root")
        _beside(ctx.root, source, spec)
        if spec.readme and not (source / spec.readme).is_file():
            # Named rather than left to vsce, which does not refuse a missing `--readme-path` file: it fails
            # with a bare ENOENT, and the path alone does not say that the page a marketplace shows went missing.
            raise ValueError(f"{(source / spec.readme).relative_to(ctx.root).as_posix()} is not in this checkout, "
                             f"and it is the page the listing shows")
    except ValueError as refused:
        log.error(f"{refused}; nothing was packaged")
        return 1
    except SystemExit as refused:  # `toolchain.declared` said why, with log.die
        return int(refused.code) if isinstance(refused.code, int) and refused.code else 1

    target.parent.mkdir(parents=True, exist_ok=True)
    target.unlink(missing_ok=True)
    docker.ensure_docker()
    out = f"{WORKDIR}/{reference}"
    log.info(f"packing {spec.source} as {version} into {reference}")
    try:
        for argv in (["npm", "ci"], pack_argv(version, out, spec.readme or "")):
            rc = run_node(spec, argv, PACK_COORDINATE)
            if rc != 0:
                # The container's stdin is closed, so a tool that asks a question fails instead of waiting for
                # one (firn#315): `vsce` asks `[y/N]` when it finds no LICENSE, and a prompt in a build hangs it.
                log.error(f"{' '.join(argv[:3] if argv[0] == 'npx' else argv)} failed with {rc}, so {reference} "
                          f"was not packaged (the container's stdin is closed, so a tool that asks a question "
                          f"fails here instead of waiting for an answer; see the output above)")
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
