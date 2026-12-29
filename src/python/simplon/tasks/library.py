"""`build:library` and `release:library`: a product's deployment as a wheel an estate runs (si#1149).

WHAT IS PACKED IS CUT, NOT COPIED. The manifest in the wheel keeps the environments that are named, the kernel's own
deploy and monitor commands, the entry the deployment takes its version from, and of a carrier the name its address is
read under. What a checkout needs (build, test, release, the installation of a carrier) stays out, and so does
everything an estate decides: an environment's `estate:` and `cd: estates:` name files of this checkout, and a
`proxy: host:` is an address, which is refused rather than dropped, since the deployment would not be reached without
it.

ONLY WHAT GIT TRACKS IS PACKED, AND OF THE CODE ONLY WHAT IS IMPORTED (`tasks.librarycode`), and the build prints each
file. The library is started once before the wheel is written: a wheel is no proof that a run can load it.

A PLACE BELONGS TO AN ESTATE. A host address, a path on the host and a `directories:` path without a variable are
refused with the way out: read from the library they would be a value of an estate, and the wrong one on every other.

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
import sys
import tempfile
import zipfile
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import Any

import yaml

from simplon.adapters import githubpackages, portainer
from simplon.adapters import library as lib
from simplon.kernel import log, secrets
from simplon.kernel.run import run
from simplon.manifest import artifactsection, context, deployment, environments, launcherenv, treeform, yamlwords
from simplon.manifest.layout import validate_relative_dir
from simplon.model import artifactschema, carrierspec
from simplon.tasks import artifact, image, kernelpins, librarycode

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
#: How long the packed library may take to print its help.
_START_S = 60.0
#: The addresses that mean the same on every host, and the paths every Linux host has.
_ANY_HOST = ("0.0.0.0", "127.0.0.1", "::", "::1", "localhost")
_EVERY_HOST = ("/var/run/docker.sock", "/run/docker.sock", "/etc/localtime", "/etc/timezone", "/dev", "/proc", "/sys")
_OF_AN_ESTATE = ("which is a place of one estate, and no value of an estate is packed. Read it from a variable, "
                 "`${NAME:?}`, and declare that under `required:`")
_READ_ONLY = "a folder of this checkout, which is read-only in a library. Use a named volume"
#: A fixed date for every entry, so the same input gives the same wheel.
_STAMP = (2020, 1, 1, 0, 0, 0)


def build(library: str = "", environments: list[str] | None = None, describe: list[str] | None = None,
          commands: list[str] | None = None, files: list[str] | None = None, secret: list[str] | None = None) -> int:
    """Pack the wheel and the note beside it into the folder of the artifact `library`."""
    ctx = context.current()
    data = ctx.manifest_data()
    folder = ctx.root / _folder(data, library)
    simplon, requirements = _requirements(bool(commands))
    packed, own = _cut(data, list(environments or ()), list(commands or ()))
    composes = _composes(packed)
    roles = _roles(packed, secret or [])
    described = _described(packed, describe or [], roles)
    _loads(ctx.name, packed)
    runs_in = _image(simplon)
    note = {"product": ctx.name, "kernel": simplon, "image": runs_in, "launcher": lib.LAUNCHER,
            "registry": githubpackages.registry_host(deployment.source_of(packed, ctx.manifest_path.name).registry),
            "secrets": " ".join(sorted(name for name, role in roles.items() if role == secrets.SECRET))}
    content: dict[str, bytes] = {
        f"{lib.PACKAGE}/{lib.MANIFEST}": _yaml(packed),
        f"{lib.PACKAGE}/{lib.DESCRIPTION}": _yaml({"describe": described, "secret": sorted(secret or [])})}
    tracked = librarycode.tracked(ctx.root)
    code = librarycode.imported(ctx.root, tracked, own)
    beside = {path.parent: Path(name).parent for name, path in code.items()}    # a module's folder, and where it is packed
    content.update({name: path.read_bytes() for name, path in code.items()})
    for name in [*composes, *_files(ctx.root, tracked, files or [])]:
        path = librarycode.taken(ctx.root, tracked, ctx.root / name)
        content[f"{lib.PACKAGE}/{lib.ROOT}/{name}"] = path.read_bytes()
        # code may read it through its own path: beside the module, or below the nearest folder of one
        near = next((folder for folder in (ctx.root / name).parents if folder in beside), None)
        if near is not None:
            content[(beside[near] / (ctx.root / name).relative_to(near)).as_posix()] = path.read_bytes()
    _starts(content, ctx.name)
    _say_what_fell_away(packed, data)
    for name in content:
        log.info(f"packed: {name.removeprefix(f'{lib.PACKAGE}/')}")
    plain = [name for name, role in roles.items() if role != secrets.SECRET]
    log.info(f"an estate writes into its file: {', '.join(plain) or '(nothing)'}")
    log.info(f"an estate sets in the environment, as a secret: {note['secrets'] or '(nothing)'}")
    folder.mkdir(parents=True, exist_ok=True)
    for old in folder.glob("*"):
        if old.suffix == ".whl" or old.name == lib.NOTE:
            old.unlink()
    wheel = folder / f"{ctx.name.replace('-', '_')}_library-0-py3-none-any.whl"
    _write_wheel(wheel, f"{ctx.name}-library", requirements, content)
    (folder / lib.NOTE).write_text("".join(f"{key}={value}\n" for key, value in note.items()), encoding="utf-8")
    log.ok(f"packed {wheel.name} for {', '.join(packed['cd']['environments'])}, run by simplon {simplon}")
    return 0


def _say_what_fell_away(packed: Mapping[str, Any], data: Mapping[str, Any]) -> None:
    """si#1419: a library holds no `sites:`, so a run from it cannot say what a site lost, and whoever packs it can change it."""
    for name in packed["cd"]["environments"]:
        if lost := environments.said_to_fall_away(name, data):
            print(f"warning: {lost}", file=sys.stderr)


def _loads(name: str, packed: Mapping[str, Any]) -> None:
    """Read the packed manifest as a run will, so that what no run could load is refused here."""
    with tempfile.TemporaryDirectory(prefix="simplon-library-") as work:
        path = Path(work) / f"{name}.yaml"
        path.write_bytes(_yaml(packed))
        context.ProductContext(name, Path(work), path).manifest()


def _starts(content: Mapping[str, bytes], name: str) -> None:
    """Start the library as an estate does, from what is packed alone, or refuse with what it said: loading a manifest
    does not load a command, and a command that cannot be loaded ends every call of the library."""
    with tempfile.TemporaryDirectory(prefix="simplon-library-") as work:
        site = Path(work) / "site"
        for entry, body in content.items():
            (site / entry).parent.mkdir(parents=True, exist_ok=True)
            (site / entry).write_bytes(body)
        (Path(work) / lib.ESTATE_FILE).write_text("", encoding="utf-8")
        kernel = Path(str(importlib.util.find_spec("simplon.cli").origin)).parents[2]  # type: ignore[union-attr]
        held = {key: value for key, value in os.environ.items() if key in ("PATH", "LANG", "TMPDIR", "SYSTEMROOT")}
        for words in (["help"], ["estate", "example"]):
            done = run([sys.executable, "-m", "simplon.cli.library", *words], cwd=work, timeout=_START_S, terminal=False,
                       inherit=False, env={**held, "HOME": work, "PYTHONDONTWRITEBYTECODE": "1", "NO_COLOR": "1",
                                           "PYTHONPATH": os.pathsep.join((str(site), str(kernel))),
                                           context.WORK_ENV: work, "DELIVERY_LIBRARY_ESTATES": work})
            if not done.ok:
                raise context.TaskRefused(f"the packed library does not start: `{name}.sh {' '.join(words)}` ended with "
                                          f"{done.rc}. It said:\n{(done.err or done.out or '').strip()[-2000:]}")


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
    wanted, tasks = set(commands), data.get(yamlwords.BODIES) or {}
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
            task = str(spec.get(yamlwords.RUNS) or "")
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
    carriers = {held_by: {"portainer": {"url_from": carrier.portainer.url_from, "from_estate": True}}
                for held_by, carrier in carrierspec.declared(data).items()
                if carrier.portainer and held_by in {spec.get("carrier") for spec in kept.values()}}
    source = deployment.source_of(dict(data), context.current().manifest_path.name)
    if source.application != deployment.SERVER:
        raise context.TaskRefused(
            "the manifest's `deploy: kind:` is client, which installs a version on the machine in front of "
            "you and reads no value of an estate")
    entry = data[SECTION][source.name]
    packed = {"product": context.current().name, yamlwords.KEY: yamlwords.VERSION, "deploy": data["deploy"], "cd": cd,
              SECTION: {source.name: {key: entry[key] for key in ("kind", "registry", "repository") if key in entry}}}
    if carriers:
        packed["carriers"] = carriers
    if carried:
        packed[yamlwords.BODIES] = carried
    return packed, [module for module in dict.fromkeys(modules) if module and not module.startswith("simplon.")]


def _held(tree: Mapping[str, Any], held: set[tuple[str, ...]], at: tuple[str, ...] = ()) -> dict[str, Any]:
    """`tree` with the commands of `held` and the groups on the way to them; a group's own `help:` stays."""
    out: dict[str, Any] = {}
    for key, value in tree.items():
        way = at if key in (yamlwords.MEMBERS, "groups") else (*at, key)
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
    for entry in spec.get("directories") or []:
        path = str(entry.get("path") or "") if isinstance(entry, Mapping) else str(entry)
        if "$" not in path:
            raise context.TaskRefused(f"environment '{name}': `directories:` names {path}, {_OF_AN_ESTATE}")
    container = spec.get("container")
    if isinstance(container, Mapping):
        _places(f"environment '{name}': `container:`", container, relative=True)
    return {key: value for key, value in spec.items() if key != "estate"}


def _places(where: str, service: Mapping[str, Any], *, relative: bool = False) -> None:
    """Refuse a host address and a path on the host that a service or a `container:` has written down."""
    for port in service.get("ports") or []:
        if isinstance(port, Mapping):
            address = str(port.get("host_ip") or "")
        else:
            split = portainer.parts(str(port))
            address = ":".join(split[:-2])
        address = portainer.stands_for(address).strip("[]")
        if address and address not in _ANY_HOST:
            raise context.TaskRefused(f"{where} publishes a port on {address}, {_OF_AN_ESTATE}")
    for volume in service.get("volumes") or []:
        source = portainer.volume_place(volume)
        if source.startswith("/") and source not in _EVERY_HOST or relative and source.startswith((".", "~")):
            raise context.TaskRefused(f"{where} mounts {source}, {_OF_AN_ESTATE if source.startswith('/') else _READ_ONLY}")


def _composes(packed: Mapping[str, Any]) -> list[str]:
    """The compose files, each checked: it can be sent alone, and it reads no name the manifest does not declare."""
    out: list[str] = []
    for name, env in environments.parse_data(packed).environments.items():
        if not env.compose:
            continue
        try:
            text = portainer.sent_document(env)
        except portainer.PortainerError as error:
            raise context.TaskRefused(str(error)) from error
        for service, spec in yaml.safe_load(text)["services"].items():
            _places(f"{env.compose}: service {service}", spec if isinstance(spec, dict) else {})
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


def _roles(packed: Mapping[str, Any], hidden: list[str]) -> dict[str, str]:
    """Every name the library reads with its role; `hidden` says which ones of the packed commands are secret."""
    passed = launcherenv.declared(packed, derive=lambda task: ())
    kernels = lib.roles(packed)
    wrong = sorted(name for name in hidden if name not in passed or name in kernels)
    if wrong:
        raise context.TaskRefused(
            f"`secret:` has {', '.join(wrong)}, and it takes the names of `env: pass:` that no environment declares. A name "
            f"in `required:` or `optional:` is secret by the `secret:` of its environment")
    return lib.known(packed, hidden)


def _described(packed: Mapping[str, Any], sentences: list[str], known: Mapping[str, str]) -> dict[str, str]:
    """One sentence per name an estate gives. What the kernel itself reads has the kernel's own sentence."""
    given = {name: rest.strip() for name, _, rest in (line.strip().partition(" ") for line in sentences)}
    strangers = sorted(set(given) - set(known))
    if strangers:
        raise context.TaskRefused(f"`describe:` has {', '.join(strangers)}, and nothing that is packed reads it")
    declared = {name for env in environments.parse_data(packed).environments.values()
                for name in (*env.required, *env.optional)}
    declared |= set(launcherenv.declared(packed, derive=lambda task: ()))
    bare = sorted(name for name in declared if not given.get(name))
    if bare:
        raise context.TaskRefused(
            f"`describe:` has no sentence for {', '.join(bare)}. Whoever runs an estate has no checkout to "
            f"look it up in: write `NAME what it is` for each")
    return {**{name: _said_by_the_kernel(name) for name in known if name not in declared}, **given}


def _said_by_the_kernel(name: str) -> str:
    what = {portainer.URL_SUFFIX: "the address of the Portainer this is deployed to, https://...",
            portainer.TOKEN_SUFFIX: "an API key of that Portainer",
            portainer.ENDPOINT_SUFFIX: "the number of the Docker environment in that Portainer; its address in the browser "
                                       "shows it",
            portainer.INSECURE_SUFFIX: "true for a Portainer whose certificate nobody signed",
            f"{portainer.REGISTRY_SUFFIX}_USER": "the GitHub account Portainer pulls private images of ghcr.io with",
            f"{portainer.REGISTRY_SUFFIX}_PASSWORD": "a token of that account with read:packages"}
    return next(said for end, said in what.items() if name.endswith(end))


def _files(root: Path, tracked: frozenset[str], named: list[str]) -> Iterator[str]:
    """The tracked files `files:` names, a folder with everything git tracks in it."""
    for name in named:
        at = Path(validate_relative_dir(name, "build:library: `files:`", "give a path below the product root",
                                        inside="the product root")).as_posix()
        found = [at] if at in tracked else sorted(one for one in tracked if one.startswith(f"{at}/"))
        if not found:
            raise context.TaskRefused(f"`files:` names {name}, and git tracks nothing there below {root}")
        yield from found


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


def _image_is_there(tag: str) -> None:
    """The library of a version deploys the image of that version, so it is not published before it (si#1149): an estate
    could take it, and its `up` would be refused."""
    source = deployment.declared()
    reference = f"{source.reference}:{tag}"
    if githubpackages.is_github_packages(source.registry):
        # a private image is "not there" for whoever asks without a login, and it may lie elsewhere than the library
        with githubpackages.scoped_credentials():
            githubpackages.login(source.registry)
            there = image.published(reference)
    else:
        there = image.published(reference)
    if not there:
        login = "" if githubpackages.is_github_packages(source.registry) else (
            f". Or it wants a login, which some registries answer the same way: `docker login {source.registry}`")
        raise context.TaskRefused(f"release:library: the registry does not serve {reference}, which this library would "
                                  f"deploy. Publish the image first: in the release, its command stands before this one"
                                  f"{login}")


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
    _image_is_there(resolved)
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
