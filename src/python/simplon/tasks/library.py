"""`build:library` and `release:library`: a product's deployment as a wheel an estate runs (si#1149).

WHAT IS PACKED IS CUT, NOT COPIED. The manifest in the wheel keeps the environments that are named, the kernel's own
deploy and monitor commands, the entry the deployment takes its version from, and of a carrier the name its address is
read under. What a checkout needs (build, test, release, the installation of a carrier) stays out, and so does
everything an estate decides: an environment's `estate:` and `cd: estates:` name files of this checkout, and a
`proxy: host:` is an address, which is refused rather than dropped, since the deployment would not be reached without
it.

A RUN IS THE SAME EVERYWHERE OR IT IS NOT PACKED. The wheel requires one exact simplon version and, with commands of
the product's own, one exact version of each package they need. A range would give two machines two programs.

THE WHEEL IS WRITTEN HERE, with `zipfile`: it holds data and at most a copied package, so there is nothing for a build
backend to decide, and none has to be installed. It carries no version of the product: the version is the tag it is
published under, so what was built once is published unchanged.
"""
from __future__ import annotations

import base64
import csv
import hashlib
import importlib.util
import io
import os
import re
import tempfile
import zipfile
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import Any

import yaml

from simplon.adapters import githubpackages, portainer
from simplon.adapters import library as lib
from simplon.kernel import log, secrets
from simplon.manifest import artifactsection, context, deployment, environments, launcherenv, treeform
from simplon.manifest.layout import validate_relative_dir
from simplon.model import artifactschema, carrierspec
from simplon.tasks import artifact, kernelpins

SECTION = "artifacts"
ENTRY = artifactschema.DirectoryEntry
#: The kernel's tasks a library carries. The rest of `deploy:` starts from a checkout: a carrier's installation, a
#: compose stack, dev servers.
TASKS = ("deploy:up", "deploy:down", "deploy:stop", "deploy:start", "deploy:version", "deploy:run",
         "monitor:status", "monitor:collect-logs")
AREAS = ("deploy", "monitor")
#: The kernel's published image, without a tag: the tag is the simplon the product pins.
KERNEL_REPOSITORY = "ghcr.io/marcozwyssig/simplon"

_EXACT = re.compile(r"^[A-Za-z0-9][\w.-]*(\[[^\]]*\])?==[^\s*;,]+(\s*;.+)?$")
#: `${NAME}`, `${NAME:-text}`, `${NAME:?text}` and `$NAME` of a compose document; `$$` is a plain dollar.
_READ = re.compile(r"\$(?:\$|\{([A-Za-z_]\w*)|([A-Za-z_]\w*))")
#: A fixed date for every entry, so the same input gives the same wheel.
_STAMP = (2020, 1, 1, 0, 0, 0)


def build(library: str = "", environments: list[str] | None = None, describe: list[str] | None = None,
          commands: list[str] | None = None, files: list[str] | None = None) -> int:
    """Pack the wheel and the note beside it into the folder of the artifact `library`."""
    ctx = context.current()
    data = ctx.manifest_data()
    folder = ctx.root / _folder(data, library)
    simplon, requirements = _requirements(bool(commands))
    packed, own = _cut(data, list(environments or ()), list(commands or ()))
    composes = _composes(ctx.root, packed)
    described = _described(packed, describe or [])
    _loads(ctx.name, packed)
    image = _image(simplon)
    roles = lib.roles(packed)
    note = {"product": ctx.name, "kernel": simplon, "image": image, "launcher": lib.LAUNCHER,
            "registry": githubpackages.registry_host(deployment.source_of(packed, ctx.manifest_path.name).registry),
            "secrets": " ".join(sorted({*_passed(packed), *roles}
                                       - {name for name, role in roles.items() if role != secrets.SECRET}))}
    content: dict[str, bytes] = {
        f"{lib.PACKAGE}/{ctx.name}.yaml": _yaml(packed),
        f"{lib.PACKAGE}/{lib.DESCRIPTION}": _yaml({"describe": described})}
    for name in composes:
        content[f"{lib.PACKAGE}/{name}"] = (ctx.root / name).read_bytes()
    for name, body in _files(ctx.root, files or []):
        content[f"{lib.PACKAGE}/{name}"] = body
    for module in own:
        content.update(_code(module))
    folder.mkdir(parents=True, exist_ok=True)
    for old in folder.glob("*"):
        if old.suffix == ".whl" or old.name == lib.NOTE:
            old.unlink()
    wheel = folder / f"{ctx.name.replace('-', '_')}_library-0-py3-none-any.whl"
    _write_wheel(wheel, f"{ctx.name}-library", requirements, content)
    (folder / lib.NOTE).write_text("".join(f"{key}={value}\n" for key, value in note.items()), encoding="utf-8")
    log.ok(f"packed {wheel.name} for {', '.join(packed['cd']['environments'])}, run by simplon {simplon}")
    return 0


def _loads(name: str, packed: Mapping[str, Any]) -> None:
    """Read the packed manifest as a run will, so that what no run could load is refused here."""
    with tempfile.TemporaryDirectory(prefix="simplon-library-") as work:
        path = Path(work) / f"{name}.yaml"
        path.write_bytes(_yaml(packed))
        context.ProductContext(name, Path(work), path).manifest()


def _folder(data: Mapping[str, Any], name: str) -> str:
    section = data.get(SECTION) or {}
    if name not in section:
        raise context.TaskRefused(f"no artifact '{name}' in the `{SECTION}:` section; declared are: "
                                  f"{', '.join(sorted(section)) or '(none)'}")
    return artifactsection.entry(section, name, ENTRY, context.current().manifest_path.name,
                                 "build:library", param="library").path or ""


def _requirements(own_code: bool) -> tuple[str, list[str]]:
    """The simplon version the library runs with, and the wheel's requirements, every one exact."""
    block = os.environ.get("LAUNCH_ORCH_DIR", "").strip()
    if not block:
        raise context.TaskRefused(
            "LAUNCH_ORCH_DIR is not set, so the simplon version cannot be read; run it through the launcher")
    path = Path(block) / "requirements.txt"
    simplon, editable = kernelpins.pinned_in(path)
    if simplon is None:
        raise context.TaskRefused(
            f"{path.name} names no exact simplon version"
            f"{f' but `{editable}`' if editable else ''}, and a library runs with the one it was tested "
            f"with. Write `simplon==<version>` there")
    lines = [line.split("#", 1)[0].strip() for line in path.read_text(encoding="utf-8").splitlines()]
    rest = [line for line in lines if line and not re.match(r"simplon(\[[^\]]*\])?==", line)] if own_code else []
    loose = [line for line in rest if not _EXACT.match(line)]
    if loose:
        raise context.TaskRefused(
            f"{path.name} has {', '.join(f'`{line}`' for line in loose)}, and the packages of a library's own "
            f"commands are installed at an exact version: write `<name>==<version>`")
    return simplon, [f"simplon=={simplon}", *rest]


def _image(simplon: str) -> str:
    """The kernel image that runs the library: the product's own pin where it has one, which must name the version."""
    pin = os.environ.get("LAUNCH_IMAGE_PIN", "").strip()
    reference = context.first_reference(pin)
    if not reference:
        return f"{KERNEL_REPOSITORY}:v{simplon}"
    tagged = kernelpins.tagged_in(Path(pin))
    if tagged != simplon:
        raise context.TaskRefused(
            f"{Path(pin).name} names simplon {tagged or '(no version)'} and requirements.txt {simplon}, and a "
            f"library runs with one. Bring the two together")
    return reference


def _cut(data: Mapping[str, Any], named: list[str], commands: list[str]) -> tuple[dict[str, Any], list[str]]:
    """The manifest of the library, and the modules of the product's own commands it names."""
    matrix = environments.matrix_section(data)["environments"] or {}
    unknown = [name for name in named if name not in matrix]
    if unknown or not named:
        raise context.TaskRefused(f"`environments:` names {', '.join(unknown) or 'none'}; the manifest declares: "
                                  f"{', '.join(matrix) or '(none)'}")
    kept = {name: _environment(name, matrix[name] or {}) for name in named}
    area = data.get("cd") or {}
    default = str(area.get("default") or "")
    wanted, tasks = set(commands), data.get("tasks") or {}
    held: set[tuple[str, ...]] = set()
    modules: list[str] = []
    carried: dict[str, Any] = {}
    deploys = False
    _, flat = treeform.lower(treeform.tree_from_areas(dict(data), {}))
    for group, members in flat.items():
        way = tuple(part for part in group.split(".") if part != "cd")
        for command, spec in (members or {}).items():
            words = " ".join((*way, command))
            if way[0] not in AREAS or not isinstance(spec, Mapping):
                continue
            task = str(spec.get("task") or "")
            if words in wanted:
                wanted.discard(words)
                if isinstance(tasks.get(task), Mapping):
                    carried[task] = tasks[task]
                    modules.append(str(tasks[task].get("impl") or "").partition(":")[0])
            elif task not in TASKS:
                continue
            deploys = deploys or task == "deploy:up"
            held.add((*way, command))
    if wanted:
        raise context.TaskRefused(
            f"`commands:` names {', '.join(sorted(wanted))}, which is no command under `cd: deploy:` or "
            f"`cd: monitor:`")
    if not deploys:
        raise context.TaskRefused(
            "no command under `cd: deploy:` runs `deploy:up`, so the library could deploy nothing")
    cd: dict[str, Any] = {"environments": kept, "default": default if default in kept else named[0],
                          **_held({key: area[key] for key in AREAS if key in area}, held)}
    carriers = {held_by: {"portainer": {"url_from": carrier.portainer.url_from}}
                for held_by, carrier in carrierspec.declared(data).items()
                if carrier.portainer and held_by in {spec.get("carrier") for spec in kept.values()}}
    source = deployment.source_of(dict(data), context.current().manifest_path.name)
    if source.application != deployment.SERVER:
        raise context.TaskRefused(
            "the manifest's `deploy: kind:` is client, which installs a version on the machine in front of "
            "you and reads no value of an estate")
    entry = data[SECTION][source.name]
    packed = {"product": context.current().name, "deploy": data["deploy"], "cd": cd,
              SECTION: {source.name: {key: entry[key] for key in ("kind", "registry", "repository") if key in entry}}}
    if carriers:
        packed["carriers"] = carriers
    if carried:
        packed["tasks"] = carried
    return packed, [module for module in dict.fromkeys(modules) if module and not module.startswith("simplon.")]


def _held(tree: Mapping[str, Any], held: set[tuple[str, ...]], at: tuple[str, ...] = ()) -> dict[str, Any]:
    """`tree` with the commands of `held` and the groups on the way to them; a group's own `help:` stays."""
    out: dict[str, Any] = {}
    for key, value in tree.items():
        way = at if key in ("commands", "groups") else (*at, key)
        if way in held or not isinstance(value, Mapping):
            out[key] = value
        elif any(one[:len(way)] == way for one in held) and (inner := _held(value, held, way)):
            out[key] = inner
    return out


def _environment(name: str, spec: Mapping[str, Any]) -> dict[str, Any]:
    backend = spec.get("backend")
    if backend not in (environments.PORTAINER, environments.DOCKER):
        raise context.TaskRefused(
            f"environment '{name}' has backend `{backend}`, and a library deploys through "
            f"`{environments.PORTAINER}` or `{environments.DOCKER}`; another one needs the checkout")
    if spec.get("proxy"):
        raise context.TaskRefused(
            f"environment '{name}' declares `proxy:`, whose `host:` is an address of one estate, and no value "
            f"of an estate is packed. Read the name from a variable of the compose file instead")
    if backend == environments.PORTAINER and not spec.get("compose"):
        raise context.TaskRefused(
            f"environment '{name}' names no `compose:`"
            f"{', and Portainer would clone the repository' if spec.get('repository') else ''}. A library "
            f"brings its compose file along: name it there, below the product root")
    return {key: value for key, value in spec.items() if key != "estate"}


def _composes(root: Path, packed: Mapping[str, Any]) -> list[str]:
    """The compose files, each checked: it can be sent alone, and it reads no name the manifest does not declare."""
    out: list[str] = []
    for name, env in environments.parse_data(packed).environments.items():
        if not env.compose:
            continue
        text = portainer.sent_document(env)
        declared = {*env.required, *env.optional, environments.KERNEL_VARIABLE}
        undeclared = sorted({a or b for a, b in _READ.findall(text) if a or b} - declared)
        if undeclared:
            raise context.TaskRefused(
                f"{env.compose} reads {', '.join(undeclared)}, which environment '{name}' declares in neither "
                f"`required:` nor `optional:`. An estate could not give the value, and a default in the file "
                f"would be used without a word")
        if env.compose not in out:
            out.append(env.compose)
    return out


def _described(packed: Mapping[str, Any], sentences: list[str]) -> dict[str, str]:
    """One sentence per name an estate gives. What the kernel itself reads has the kernel's own sentence."""
    known = lib.roles(packed)
    given = {name: rest.strip() for name, _, rest in (line.strip().partition(" ") for line in sentences)}
    strangers = sorted(set(given) - set(known))
    if strangers:
        raise context.TaskRefused(f"`describe:` has {', '.join(strangers)}, and no packed environment reads it")
    declared = {name for env in environments.parse_data(packed).environments.values()
                for name in (*env.required, *env.optional)}
    bare = sorted(name for name in declared if not given.get(name))
    if bare:
        raise context.TaskRefused(
            f"`describe:` has no sentence for {', '.join(bare)}. Whoever runs an estate has no checkout to "
            f"look it up in: write `NAME what it is` for each")
    return {**{name: _said_by_the_kernel(name) for name in known if name not in declared}, **given}


def _said_by_the_kernel(name: str) -> str:
    what = {"_URL": "the address of the carrier's Portainer", "_TOKEN": "an API key of the carrier's Portainer"}
    return next((said for end, said in what.items() if name.endswith(end)),
                "the login Portainer pulls a private image with; leave it out where the images are public")


def _passed(packed: Mapping[str, Any]) -> list[str]:
    """The names the packed commands take through `env: pass:`; they are handed on by name, as secrets are."""
    return list(launcherenv.declared(packed, derive=lambda task: ()))


def _files(root: Path, named: list[str]) -> Iterator[tuple[str, bytes]]:
    for name in named:
        path = root / validate_relative_dir(name, "build:library: `files:`", "give a path below the product root",
                                            inside="the product root")
        found = sorted(p for p in path.rglob("*") if p.is_file()) if path.is_dir() else [path]
        if not path.exists() or not found:
            raise context.TaskRefused(f"`files:` names {name}, which is not there or is empty")
        for one in found:
            yield one.relative_to(root).as_posix(), one.read_bytes()


def _code(module: str) -> dict[str, bytes]:
    """The package `module` belongs to, every file of it but the compiled ones."""
    top = module.partition(".")[0]
    spec = importlib.util.find_spec(top)
    if spec is None or not spec.origin and not spec.submodule_search_locations:
        raise context.TaskRefused(f"the package {top} of a command's `impl:` was not found")
    if not spec.submodule_search_locations:
        return {Path(str(spec.origin)).name: Path(str(spec.origin)).read_bytes()}
    base = Path(next(iter(spec.submodule_search_locations)))
    return {f"{top}/{path.relative_to(base).as_posix()}": path.read_bytes()
            for path in sorted(base.rglob("*")) if path.is_file() and "__pycache__" not in path.parts}


def _yaml(document: Mapping[str, Any]) -> bytes:
    return yaml.safe_dump(document, sort_keys=False, allow_unicode=True, width=120).encode()


def _write_wheel(path: Path, name: str, requirements: list[str], content: Mapping[str, bytes]) -> None:
    info = f"{name.replace('-', '_')}-0.dist-info"
    files = {**content,
             f"{info}/METADATA": ("Metadata-Version: 2.1\n" f"Name: {name}\nVersion: 0\n"
                                  + "".join(f"Requires-Dist: {line}\n" for line in requirements)).encode(),
             f"{info}/WHEEL": b"Wheel-Version: 1.0\nGenerator: simplon\nRoot-Is-Purelib: true\nTag: py3-none-any\n"}
    record = io.StringIO()
    rows = csv.writer(record, lineterminator="\n")
    for entry, body in files.items():
        digest = base64.urlsafe_b64encode(hashlib.sha256(body).digest()).rstrip(b"=").decode()
        rows.writerow([entry, f"sha256={digest}", len(body)])
    rows.writerow([f"{info}/RECORD", "", ""])
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as wheel:
        for entry, body in {**files, f"{info}/RECORD": record.getvalue().encode()}.items():
            at = zipfile.ZipInfo(entry, _STAMP)
            at.external_attr, at.compress_type = 0o644 << 16, zipfile.ZIP_DEFLATED
            wheel.writestr(at, body)


def publish(name: str = "", tag: str = "") -> int:
    """Push the wheel and its note under `tag`, the note with the version in it."""
    if not name:
        raise ValueError(f"which library? pin one with `with: {{ name: ... }}` from the `{SECTION}:` section, or pass "
                         f"--name")
    spec, resolved = artifact.to_publish(context.current().manifest_data(), name, tag, "release:library")
    folder = context.current().root / (spec.path or "")
    wheels, note = sorted(folder.glob("*.whl")), folder / lib.NOTE
    if len(wheels) != 1 or not note.is_file():
        raise context.TaskRefused(f"release:library: {spec.path} holds {len(wheels)} wheels and "
                                  f"{'a' if note.is_file() else 'no'} {lib.NOTE}, not what build:library packs")
    registry = spec.registry or ""
    reference = githubpackages.reference(registry, spec.repository or "", resolved)
    with tempfile.TemporaryDirectory(prefix="simplon-library-") as work:
        out = Path(work)
        (out / wheels[0].name).write_bytes(wheels[0].read_bytes())
        (out / lib.NOTE).write_text(note.read_text(encoding="utf-8") + f"version={resolved}\n", encoding="utf-8")
        if githubpackages.is_github_packages(registry):
            with githubpackages.scoped_credentials():
                githubpackages.login(registry)
                githubpackages.push_files(reference, out, lib.MEDIA_TYPE)
        else:
            githubpackages.push_files(reference, out, lib.MEDIA_TYPE)
    log.ok(f"published {reference}. An estate takes it with `./{context.current().name}.sh use {resolved}`")
    return 0
