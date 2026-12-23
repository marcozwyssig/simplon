"""`test:manifest-model` (si#522): `firn validate` over this product's manifest, exported fresh, against the
M2 the kernel ships.

A THROWAWAY PROJECT, NOT THE PRODUCT'S. The export and the M2 are staged below the output root as a firn
project of their own: `firn.toml`, `model/<product>.firn`, and the M2 as a path dependency in `m2/` (firn
v0.2.0 reads a dependency outside a project's root, but refuses a model folder outside it, E104; measured
2026-10-24). The product's own `firn.toml` is neither read nor written, so a product with a firn model of
its own (netctl) keeps it. The stage is rebuilt from empty on every run, so an earlier export cannot reach
this verdict.

FRESH, NOT FROM DISK. The model is exported here, exactly as `support manifest model` writes it, so a stale
model on disk can never be validated green.

AGAINST A LIBRARY WHERE ONE IS BOUND (si#1272). A product whose own firn project builds on the M2 reads it from
the `simplon-m2` jar `build:m2-library` writes. With `library` this check validates against that jar, so the model
the product extends and the one its manifest is judged by are the same. The jar must be the installed kernel's: its
version and its files are compared first, and a difference is red, naming both versions. Without `library` the
staged M2 is the installed kernel's own, so there is nothing to compare.

THE VERDICT IS FIRN'S. Its rc passes through: 0 clean, 1 model wrong, 2 usage, 3 no project, 70 firn's own
fault. A manifest that does not load or export is rc 1 with the reason, and firn never starts.
"""
from __future__ import annotations

import os
import shutil
import tomllib
import zipfile
from importlib.resources.abc import Traversable
from importlib.resources import as_file, files
from pathlib import Path

import typer

from simplon import __version__
from simplon.adapters import docker
from simplon.kernel import log
from simplon.manifest import context, layout, outputs
from simplon.tasks import firngen, imagefile, manifestmodel, toolchain

#: What a product's exported manifest model references (measured over the export of simplon.yaml).
M2_PACKAGES = ("catalogue", "manifest", "pipeline", "vocabulary")
#: Where the stage lives, below the output root.
STAGE = "manifest-check"


def m2_source() -> Traversable:
    """The M2: in an installed simplon the package data the wheel carries (`setup.py` copies it there); in
    a source checkout, which is what an editable install runs, its one source in simplon's firn project."""
    shipped = files("simplon") / "m2" / "simplon"
    if shipped.is_dir():
        return shipped
    checkout = Path(str(files("simplon"))).parent / "firn" / "model" / "simplon"
    return checkout if checkout.is_dir() else shipped


#: The staged M2 project's `name`, and so the check project's dependency key: since firn v0.5.0 a key that
#: is not the dependency's own name is refused with E183 before a statement is validated (si#565).
M2_PROJECT = "simplon-m2"


#: The coordinate, and its parameter that names the library.
COORDINATE = "test:manifest-model"
LIBRARY_PARAM = "library"
#: Where a firn library's description and model are inside its jar (firn docs/05 §4; `firn library` writes them).
MARKER = "META-INF/firn/firn.toml"
LIBRARY_MODEL = "META-INF/firn/model"
#: The library's name in the stage.
STAGED_LIBRARY = f"{M2_PROJECT}.jar"


def m2_fault(m2: Traversable) -> str:
    """"" when `m2` holds every package of the M2, else the reason."""
    missing = [package for package in M2_PACKAGES if not (m2 / package).is_dir()]
    return (f"the installed simplon carries no M2 package {', '.join(missing)} at {m2}; reinstall simplon"
            if missing else "")


def stage_m2(directory: Path, m2: Traversable, version: str) -> None:
    """Write the M2 into the empty or absent `directory` as the firn project `simplon-m2`."""
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "firn.toml").write_text(
        f'name = "{M2_PROJECT}"\nversion = "{version}"\nmodel = ["model"]\n', encoding="utf-8")
    for package in M2_PACKAGES:
        with as_file(m2 / package) as source:
            shutil.copytree(source, directory / "model" / "simplon" / package)


def m2_files(m2: Traversable) -> dict[str, bytes]:
    """Each file of the M2 as `<package>/<file>` -> its bytes."""
    found: dict[str, bytes] = {}
    for package in M2_PACKAGES:
        with as_file(m2 / package) as source:
            found.update({f"{package}/{path.relative_to(source).as_posix()}": path.read_bytes()
                          for path in sorted(source.rglob("*")) if path.is_file()})
    return found


def library_fault(jar: Path, m2: Traversable, version: str) -> str:
    """"" when `jar` is the firn library of the installed kernel's M2, else the reason. The version is asked before
    the files, so a jar of another kernel is named by both versions rather than by the files that differ."""
    try:
        with zipfile.ZipFile(jar) as archive:
            names = set(archive.namelist())
            if MARKER not in names:
                return f"{jar} is no firn library: it carries no {MARKER}"
            described = tomllib.loads(archive.read(MARKER).decode("utf-8"))
            prefix = f"{LIBRARY_MODEL}/simplon/"
            held = {name.removeprefix(prefix): archive.read(name) for name in sorted(names)
                    if name.startswith(prefix) and not name.endswith("/")}
    except FileNotFoundError:
        return f"{jar} is not there: write it with the command that runs `build:m2-library`"
    except (OSError, zipfile.BadZipFile, ValueError) as exc:
        return f"{jar} cannot be read as a firn library: {exc}"
    if described.get("name") != M2_PROJECT:
        return f"{jar} is the firn library {described.get('name')!r}, not {M2_PROJECT!r}"
    if described.get("version") != version:
        return (f"{jar} is {M2_PROJECT} {described.get('version')}, and the installed kernel is simplon {version}: "
                f"write it again with the command that runs `build:m2-library`")
    own = m2_files(m2)
    differing = sorted(name for name in {*own, *held} if own.get(name) != held.get(name))
    if differing:
        return (f"{jar} says {M2_PROJECT} {version} and differs from the M2 of the installed simplon {version} in "
                f"{', '.join(differing)}: write it again with the command that runs `build:m2-library`")
    return ""


def stage(directory: Path, name: str, text: str, m2: Traversable, version: str, library: Path | None = None) -> str:
    """Rebuild `directory` as the check project, with the M2 as its dependency or, given `library`, that jar beside
    it for firn's `-cp`; "" when it is staged, else the reason."""
    reason = m2_fault(m2) or (library_fault(library, m2, version) if library is not None else "")
    if reason:
        return reason
    try:
        if directory.exists():
            shutil.rmtree(directory)
        (directory / "model").mkdir(parents=True)
        depends = "" if library is not None else f'\n[dependencies]\n{M2_PROJECT} = {{ path = "m2" }}\n'
        (directory / "firn.toml").write_text(
            f'name = "{name}-manifest-check"\nmodel = ["model"]\n{depends}', encoding="utf-8")
        (directory / "model" / f"{name}.firn").write_text(text, encoding="utf-8")
        if library is not None:
            shutil.copyfile(library, directory / STAGED_LIBRARY)
        else:
            stage_m2(directory / "m2", m2, version)
    except OSError as exc:  # an earlier run's files another uid owns, a full disk: say where
        return f"cannot stage the check project in {directory}: {exc}"
    return ""


def _build_root() -> str:
    return layout.declared(context.current().manifest_data()).build_root


def container_cwd(directory: Path) -> str | None:
    """Where `directory`, below the output root, is for the firn container, which starts in the build root; None,
    logged, when it is outside."""
    start = context.current().root / _build_root()
    if not directory.is_relative_to(start):
        log.error(f"the output root {outputs.root()} is outside the build root {start}, where the container "
                  f"starts, so firn could not be started in {directory}")
        return None
    return os.path.relpath(directory, start).replace(os.sep, "/")


def check(ctx: typer.Context, image: str = "", network: str | None = "none",
          timeout: int = firngen.FIRN_TIMEOUT, library: str = "") -> int:
    """Export, stage, `firn validate` in the pinned `image`; firn's rc, or 1 with the reason. The run has
    firn's time limit, and one past it is named as that rather than as an rc of firn's (si#976). `library` names
    the `kind: file` entry of the `simplon-m2` jar to validate against instead of the installed kernel's M2."""
    where = ctx.command_path or "test:manifest-model"
    if firngen.no_limit(where, timeout):
        return 1
    try:
        name, text = manifestmodel.current()
    except (ValueError, RuntimeError) as exc:
        log.error(f"no model to check: {exc}")
        return 1
    jar = None
    if library:
        entry, root = imagefile.file_entry(context.current().manifest_data(), library, COORDINATE, LIBRARY_PARAM)
        jar = root / str(entry.path)
    directory = outputs.root() / STAGE
    cwd = container_cwd(directory)
    if cwd is None:
        return 1
    reason = stage(directory, name, text, m2_source(), __version__, jar)
    if reason:
        log.error(reason)
        return 1
    argv = ["validate", *(("-cp", STAGED_LIBRARY) if jar is not None else ())]
    got = toolchain.invocation(where, image=image, argv=argv, workdir="/workspace", env=None,
                               caches=None, network=network, cwd=cwd, extra=[])
    if got is None:
        return 1
    result = docker.run_container(*got, timeout=timeout)
    if firngen.past_limit(where, "firn", result, timeout):
        return 1
    rc = result.rc
    if rc == 0:
        log.ok(f"firn found the model of {name} valid against the M2 of simplon {__version__}"
               + (f", read from {jar}" if jar is not None else ""))
    return rc
