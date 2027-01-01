"""`requirements.lock`: the Python packages of a product's orchestrator, each with version and sha256 (si#1403).

A PERSON OR A BOT EDITS `requirements.txt`, and `support launchers` writes the lock beside it; the launcher installs by
it (`launchers.LOCKED`). Its head names every file it was written from with a digest, so a pin that moved without it is
seen by the launcher before pip runs, and by `support launchers --check`. The first one is `simplon init`'s (`first`). A file
that still fits is left alone, without
the network: writing it again would move every package that released something since.

PIP RESOLVES, and nothing else has to be installed. It resolves for another platform (`--platform`,
`--python-version`), but reads the markers of the machine it runs on: measured with pip 25.1, asked on Linux for Windows it
left out click's `colorama; platform_system == "Windows"`. So `_RESOLVE` puts the target's environment under it, and the
report's own `environment` shows whether that took.

THE CHECKSUMS ARE THOSE OF EVERY WHEEL the index lists for a version, not of the one pip would take here: which one
a machine takes depends on its libc, too.

WHEELS ONLY. Measured: pip checks a source package itself, and then loads what builds it (setuptools, Cython) with no
checksum at all. A LOCAL TREE (`-e .`) has none either, so what the lock holds is what the tree needs, to run and to be built.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import tomllib
import zipfile
from collections.abc import Iterable, Mapping
from concurrent.futures import ThreadPoolExecutor
from importlib.resources import files as packaged
from pathlib import Path
from typing import Any, NamedTuple

from simplon.kernel import log

#: The file the kernel writes, beside the one a person edits.
LOCK, REQUIREMENTS = "requirements.lock", "requirements.txt"

#: Every Python the lock is written for. The first is `requires-python` of the kernel.
PYTHONS = ("3.11", "3.12", "3.13", "3.14", "3.15")

#: Seconds one pip may take for one target.
TIMEOUT_S = 300


class Platform(NamedTuple):
    sys_platform: str
    machine: str
    system: str
    os_name: str
    tags: tuple[str, ...]


def _linux(machine: str) -> Platform:
    """The glibc of 2018 (2.28) and older ones, since pip takes each name as it is given and derives no older one."""
    names = [f"manylinux_2_{minor}" for minor in range(28, 4, -1)] + ["manylinux2014", "manylinux2010", "manylinux1"]
    return Platform("linux", machine, "Linux", "posix", tuple(f"{name}_{machine}" for name in names))


#: Every platform the launchers run on, as Python names it.
PLATFORMS = (_linux("x86_64"), _linux("aarch64"),
             Platform("darwin", "arm64", "Darwin", "posix", ("macosx_11_0_arm64",)),
             Platform("darwin", "x86_64", "Darwin", "posix", ("macosx_11_0_x86_64",)),
             Platform("win32", "AMD64", "Windows", "nt", ("win_amd64",)),
             Platform("win32", "ARM64", "Windows", "nt", ("win_arm64",)))

Target = tuple[Platform, str]
Package = tuple[str, str]

#: pip, with the environment of the target under it. Beside pip's report it writes every wheel the index listed, every
#: list that could not be read, and every name no index listed a file of: pip says "from versions: none" for a server that is
#: down or answers with a page of its own, too, or takes an older version that needs no such name. argv: environment, where to
#: write, pip's arguments. It reaches into pip, so a pip that moved one of these names fails here by that name.
_RESOLVE = """
import json, sys
from pip._internal.cli.main import main
from pip._internal.index import collector, package_finder
from pip._vendor.packaging import markers
from pip._vendor.packaging.utils import canonicalize_name, parse_wheel_filename
target, out, arguments = json.loads(sys.argv[1]), sys.argv[2], sys.argv[3:]
real, evaluate, fail = markers.default_environment, package_finder.LinkEvaluator.evaluate_link, collector._handle_get_simple_fail
find, wheels, unread, asked, listed_names = package_finder.PackageFinder.find_all_candidates, [], [], set(), set()
def found(self, name):
    asked.add(canonicalize_name(name))
    return find(self, name)
def listed(self, link):
    own = canonicalize_name(self.project_name)
    if canonicalize_name(link.filename).startswith(own + "-") and link.filename.endswith((".whl", ".gz", ".zip", ".bz2", ".xz", ".tgz")):
        listed_names.add(own)
    if link.filename.endswith(".whl"):
        try:
            name, version = parse_wheel_filename(link.filename)[:2]
            sha256 = link._hashes.get("sha256") or (link.hash if link.hash_name == "sha256" else None)
            wheels.append([name, str(version), link.filename, sha256])
        except ValueError:
            pass
    return evaluate(self, link)
def failed(link, reason, *rest, **more):
    unread.append(str(reason))
    return fail(link, reason, *rest, **more)
markers.default_environment = lambda: {**real(), **target}
package_finder.LinkEvaluator.evaluate_link = listed
package_finder.PackageFinder.find_all_candidates = found
collector._handle_get_simple_fail = failed
code = main(arguments)
with open(out, "w", encoding="utf-8") as stream:
    json.dump({"wheels": wheels, "unread": unread, "unlisted": sorted(asked - listed_names)}, stream)
sys.exit(code)
"""


#: What stands before an address's host: up to the last @ before a slash, or, when a password holds a slash, up to the last @.
_LOGIN = re.compile(r"(?<=//)(?:[^\s/]*@|[^\s/:]*:(?!\d*/)\S*@)")
#: The query of an address, also of one without its host, up to what closes a quotation after it.
_QUERY = re.compile(r"(/[^\s?]*\?)\S+?(?=[`'\",;:)>\]]*(?:\s|$))")
#: A login pip fills in from the environment: `${TOKEN}@` or `name:${TOKEN}@`. It is written nowhere.
_NAMED = re.compile(r"(?<=//)(?:[^\s/:@]*:)?\$\{[A-Z0-9_]+\}@")


def without_login(text: str) -> str:
    """`text` with every address in it as it may be shown: a login goes, and so does a query, which can hold one."""
    return _QUERY.sub(r"\1...", _LOGIN.sub("", text))


class _Shown(Exception):
    """Its text quotes requirements.txt or pip, and is shown."""

    def __init__(self, text: str) -> None:
        super().__init__(without_login(text))


class CannotBeLocked(_Shown):
    """These requirements have no such file. The product goes on by version."""


class NotResolved(_Shown):
    """pip gave no answer: the network, or pip itself. It says nothing about the requirements."""


class Tree(NamedTuple):
    path: str
    extras: str
    editable: bool


class Asked(NamedTuple):
    """What requirements.txt asks for, its includes read in."""

    lines: list[str]
    options: list[str]
    trees: list[Tree]
    files: list[Path]


#: The options a lock can carry. `--only-binary` is said by every lock.
_OPTIONS = ("-i", "--index-url", "--extra-index-url", "--pre", "--prefer-binary", "--trusted-host")
_TREE = re.compile(r"^(?P<path>[^\[]+?)\s*(?P<extras>\[[^\]]*\])?$")


def digest(path: Path) -> str:
    """What `launchers.LOCKED` computes, too: the lines without blanks at their ends, empty ones and comments, so a comment
    or a checkout with CRLF makes no lock stale."""
    lines = (line.strip() for line in path.read_text(encoding="utf-8", errors="replace").splitlines())
    return hashlib.sha256("\n".join(line for line in lines if line and not line.startswith("#")).encode()).hexdigest()


def read(root: Path, requirements: Path) -> Asked:
    """Everything `requirements` asks for. A tree's path is relative to `root`, where the launcher starts pip."""
    asked = Asked([], [], [], [])
    _read(root, requirements, asked)
    return asked


def _read(root: Path, path: Path, asked: Asked) -> None:
    if path in asked.files:
        return
    if not path.is_file():
        raise CannotBeLocked(f"{path} does not exist")
    asked.files.append(path)
    for raw in path.read_text(encoding="utf-8").replace("\\\n", " ").splitlines():
        line = re.sub(r"(^|\s)#.*$", "", raw).strip()
        if not line:
            continue
        option, _, value = (part.strip() for part in re.sub(r"^(-[rce]|--\w[\w-]*)[ =]*", r"\1 ", line).partition(" "))
        if option in ("-r", "--requirement", "-c", "--constraint") and "://" in value:
            raise CannotBeLocked(f"{path.name} says `{line}`, which may be another file tomorrow")
        if option in ("-r", "--requirement"):
            _read(root, path.parent / value, asked)
        elif option in ("-c", "--constraint"):
            constraint = path.parent / value
            if not constraint.is_file():
                raise CannotBeLocked(f"{path.name} says `{line}`, and {constraint} does not exist")
            asked.files.append(constraint)
            asked.lines.append(f"-c {constraint.resolve()}")
        elif option in ("-e", "--editable") or line.startswith((".", "/")) or (
                "/" in line.partition(";")[0] and "://" not in line and not line.startswith("-")):
            # as pip has it: a name with a slash is a path, and one without is asked of the index
            _add_tree(root, value if option.startswith("-") else line, line, asked)
        elif option in _OPTIONS:
            named = _NAMED.sub("", line)
            if without_login(named) != named:
                raise CannotBeLocked(f"{path.name} says `{line}` with a login or a query in the address, which the lock would "
                                     f"repeat. Name it there as `${{NAME}}`, which pip reads from the environment")
            asked.options.append(line)
        elif option == "--only-binary":
            continue
        elif line.startswith("-") or "://" in line:
            raise CannotBeLocked(f"{path.name} says `{line}`, which pip cannot check against a sha256 of the index")
        else:
            asked.lines.append(line)


def _add_tree(root: Path, value: str, line: str, asked: Asked) -> None:
    found = _TREE.match(value)
    if found is None or "://" in value or not (root / found["path"]).is_dir():
        raise CannotBeLocked(f"`{line}` names no directory of this checkout, and pip can check no sha256 for it")
    tree = root / found["path"]
    asked.trees.append(Tree(found["path"], found["extras"] or "", line.startswith("-e") or line.startswith("--editable")))
    asked.files.extend(file for name in ("pyproject.toml", "setup.cfg", "setup.py") if (file := tree / name).is_file())
    project = tree / "pyproject.toml"
    build = tomllib.loads(project.read_text(encoding="utf-8")).get("build-system", {}) if project.is_file() else {}
    asked.lines.extend(build.get("requires", ["setuptools>=40.8.0"]))


def _head(product: str, block: Path, files: Iterable[Path]) -> str:
    """What the lock says about itself, and all that decides whether it still fits. `# read` is `launchers.LOCKED`'s."""
    platforms = ", ".join(f"{platform.sys_platform} {platform.machine}" for platform in PLATFORMS)
    return "".join(f"{line}\n" for line in (
        f"# The Python packages of {product}'s orchestrator, each with the sha256 of every wheel of its version.",
        f"# GENERATED by `./{product}.sh support launchers` from the files below. Do not edit it: a package goes into {REQUIREMENTS}.",
        *(f"# read {digest(file)} {Path(os.path.relpath(file, block)).as_posix()}" for file in files),
        f"# for {platforms}",
        f"# for python {' '.join(PYTHONS)}"))


def _sealed(head: str, body: str) -> str:
    """The digest makes an edit by hand, or a merge of two locks, one that does not fit."""
    return f"{head}# rest {hashlib.sha256(body.encode()).hexdigest()}\n{body}"


def fits(product: str, root: Path, block: Path) -> bool:
    """Whether the lock is the one these requirements were written to. Reads files and no network."""
    lock = block / LOCK
    if not lock.is_file():
        return False
    text = lock.read_text(encoding="utf-8")
    head = _head(product, block, read(root, block / REQUIREMENTS).files)
    rest = text.partition("\n# rest ")[2].partition("\n")[2]
    return text == _sealed(head, rest)


def _pip(arguments: list[str], root: Path, environment: Mapping[str, str], into: Path) -> tuple[int, str, dict[str, Any]]:
    """(exit code, what pip said, the wheels and the lists not read)."""
    argv = [sys.executable, "-I", "-c", _RESOLVE, json.dumps(environment), str(into), "install", "-q", "--dry-run",
            "--ignore-installed", "--disable-pip-version-check", "--no-input", *arguments]
    try:
        done = subprocess.run(argv, cwd=root, capture_output=True, text=True, errors="replace", timeout=TIMEOUT_S)
    except subprocess.TimeoutExpired:
        raise NotResolved(f"pip gave no answer within {TIMEOUT_S} s") from None
    said = without_login(done.stderr.strip())
    if not into.is_file():
        raise NotResolved(f"pip did not run as it should (exit code {done.returncode}):\n{said}")
    return done.returncode, said, json.loads(into.read_text(encoding="utf-8"))


def _stand_in(tree: Tree, root: Path, scratch: Path) -> str:
    """A wheel that holds only what `tree` needs. pip would build the tree's metadata again for every target, all of
    them at once and in the tree itself."""
    scratch = Path(tempfile.mkdtemp(dir=scratch))
    report = scratch / "tree.json"
    code, said, _ = _pip(["--no-deps", "--report", str(report), *(["-e"] if tree.editable else []), tree.path], root, {}, scratch / "tree.wheels")
    if code:
        raise NotResolved(f"pip could not read what {tree.path} needs:\n{said}")
    meta = json.loads(report.read_text(encoding="utf-8"))["install"][0]["metadata"]
    name, version = re.sub(r"[-_.]+", "_", meta["name"]), meta["version"]
    wheel, info = scratch / f"{name}-{version}-py3-none-any.whl", f"{name}-{version}.dist-info"
    fields = [("Metadata-Version", "2.1"), ("Name", meta["name"]), ("Version", version),
              *(("Provides-Extra", extra) for extra in meta.get("provides_extra", [])),
              *(("Requires-Dist", needed) for needed in meta.get("requires_dist", []))]
    with zipfile.ZipFile(wheel, "w") as packed:
        packed.writestr(f"{info}/METADATA", "".join(f"{key}: {value}\n" for key, value in fields))
        packed.writestr(f"{info}/WHEEL", "Wheel-Version: 1.0\nRoot-Is-Purelib: true\nTag: py3-none-any\n")
        packed.writestr(f"{info}/RECORD", "")
    return f"{wheel}{tree.extras}"


class Resolved(NamedTuple):
    packages: set[Package]
    wheels: list[tuple[str, str, str, str | None]]
    refused: str


def _resolve(target: Target, wanted: Path, root: Path, scratch: Path) -> Resolved:
    """What pip installs on `target`, or why it cannot. The oldest patch release stands for a Python: a package that only an
    old one needs does no harm on a new one."""
    platform, python = target
    environment = {"sys_platform": platform.sys_platform, "platform_machine": platform.machine,
                   "platform_system": platform.system, "os_name": platform.os_name, "python_version": python,
                   "python_full_version": f"{python}.0", "implementation_version": f"{python}.0",
                   "platform_release": "", "platform_version": ""}
    stem = f"{platform.sys_platform}-{platform.machine}-{python}"
    report = scratch / f"{stem}.json"
    code, said, seen = _pip(["--target", str(scratch / "nowhere"), "--only-binary", ":all:", "--python-version", python,
                             *(part for tag in platform.tags for part in ("--platform", tag)),
                             "--report", str(report), "-r", str(wanted)], root, environment, scratch / f"{stem}.wheels")
    unread = [reason for reason in seen["unread"] if not reason.startswith("404 ")]
    if unread:
        raise NotResolved(f"an index could not be read: {unread[0]}")
    if seen["unlisted"]:
        raise NotResolved(f"no index lists a file of {', '.join(seen['unlisted'])}: the name is wrong, or what answered is "
                          f"no package index")
    if code:
        why = [line for line in said.splitlines() if line.startswith("ERROR: ")]
        if not why or not re.search("No matching distribution found|conflicting dependencies", said):
            raise NotResolved(f"pip failed (exit code {code}):\n{said}")
        return Resolved(set(), [], why[-1].removeprefix("ERROR: "))
    answer = json.loads(report.read_text(encoding="utf-8"))
    if any(answer["environment"].get(key) != value for key, value in environment.items()):
        raise NotResolved("this pip reads the markers of this machine and not those it is given")
    packages = {(re.sub(r"[-_.]+", "-", item["metadata"]["name"]).lower(), item["metadata"]["version"])
                for item in answer["install"] if not item["download_info"]["url"].startswith("file:")}
    return Resolved(packages, seen["wheels"], "")


def marker(where: set[Target], covered: set[Target]) -> str:
    """The marker that is true on `where` and on nothing else of `covered`; '' when that is all of it."""
    if where == covered:
        return ""
    parts: dict[str, list[str]] = {}
    pythons = [python for python in PYTHONS if any(python == other for _, other in covered)]
    for python in pythons:
        here, all_here = ({platform for platform, other in some if other == python} for some in (where, covered))
        terms = []
        for system in dict.fromkeys(platform.sys_platform for platform in PLATFORMS):
            mine, all_mine = ([p for p in PLATFORMS if p in some and p.sys_platform == system] for some in (here, all_here))
            if mine and mine == all_mine:
                terms.append(f'sys_platform == "{system}"')
            else:
                terms += [f'(sys_platform == "{system}" and platform_machine == "{p.machine}")' for p in mine]
        if here:
            parts.setdefault("" if here == all_here else " or ".join(terms), []).append(python)
    said = []
    for on, versions in parts.items():
        at = "" if versions == pythons else " or ".join(f'python_version == "{version}"' for version in versions)
        said.append(f"({at}) and ({on})" if at and on else at or on)
    return said[0] if len(said) == 1 else " or ".join(f"({each})" for each in said)


def render(product: str, root: Path, block: Path) -> str:
    """The lock for `block`'s requirements as they are now."""
    asked = read(root, block / REQUIREMENTS)
    targets = [(platform, python) for platform in PLATFORMS for python in PYTHONS]
    with tempfile.TemporaryDirectory(prefix="simplon-lock-") as directory:
        scratch = Path(directory)
        wanted = scratch / "wanted.txt"
        trees = [_stand_in(tree, root, scratch) for tree in asked.trees]
        wanted.write_text("".join(f"{line}\n" for line in (*asked.options, *asked.lines, *trees)), encoding="utf-8")
        with ThreadPoolExecutor(4) as pool:
            answers = dict(zip(targets, pool.map(lambda target: _resolve(target, wanted, root, scratch), targets)))
    covered = {target for target, answer in answers.items() if not answer.refused}
    if not covered:
        raise CannotBeLocked(f"no platform has a wheel for all of it: {answers[targets[0]].refused}")
    body = [f"# not for {platform.sys_platform} {platform.machine} with python {python}: {answer.refused}"
            for (platform, python), answer in answers.items() if answer.refused]
    body += [*asked.options, "--require-hashes", "--only-binary :all:", ""]
    known: dict[Package, dict[str, set[str | None]]] = {}
    for answer in answers.values():
        for name, version, file, sha256 in answer.wheels:
            known.setdefault((name, version), {}).setdefault(file, set()).add(sha256)
    for package in sorted({package for answer in answers.values() for package in answer.packages}):
        files = known.get(package, {})
        for file, several in files.items():
            if len(several) > 1:
                raise CannotBeLocked(f"the indexes list {file} with different sha256, so which one is meant is a guess")
        sums = set().union(*files.values())
        if not sums or None in sums:
            raise CannotBeLocked(f"the index gives no sha256 for a wheel of {package[0]} {package[1]}")
        only = marker({target for target in covered if package in answers[target].packages}, covered)
        body.append(f"{package[0]}=={package[1]}{f' ; {only}' if only else ''} \\")
        body.append(" \\\n".join(f"    --hash=sha256:{each}" for each in sorted(filter(None, sums))))
    return _sealed(_head(product, block, asked.files), "\n".join(body) + "\n")


def carried() -> str:
    """The entries of everything this simplon needs to run, which its wheel carries for the installer (si#1458)."""
    return packaged("simplon").joinpath("install.lock").read_text(encoding="utf-8")


def first(product: str, block: Path, wheel: str) -> str:
    """The lock of a product `simplon init` just wrote (si#1459), without pip and the network. `wheel` is simplon's own line,
    `simplon==<version> --hash=sha256:<sum>`, since no wheel can carry its own checksum. `support launchers` leaves this
    lock alone until requirements.txt asks for something else."""
    options, _, packages = carried().partition("\n\n")
    entries = [*re.split(r"\n(?=\S)", packages.rstrip("\n")), wheel.replace(" --hash=", " \\\n    --hash=")]
    head = [line for line in options.splitlines() if not line.startswith("#") or line.startswith("# not for ")]
    body = [*head, "", *sorted(entries, key=lambda entry: entry.partition("==")[0])]
    return _sealed(_head(product, block, [block / REQUIREMENTS]), "\n".join(body) + "\n")


def bring_up_to_date(product: str, root: Path, orch_dir: str, *, check: bool, typed: str) -> int:
    """Write the lock when it does not fit; `check` only says so. A product that has none and can have none goes on by
    version, so that is a warning and no failure; no answer from pip is a failure either way."""
    block = root / orch_dir
    rel = f"{orch_dir}/{LOCK}"
    there = (block / LOCK).is_file()
    if check and not there:
        log.info(f"there is no {rel}, so the launcher installs by version and not by checksum; `{typed}` writes it")
        return 0
    try:
        if fits(product, root, block):
            log.ok(f"{rel} fits {REQUIREMENTS}")
            return 0
        if check:
            log.error(f"{rel} does not fit {REQUIREMENTS} - write it again with `{typed}` and commit both")
            return 1
        log.info(f"asking pip for every package and its checksums, on {len(PLATFORMS)} platforms with {len(PYTHONS)} "
                 f"versions of Python; this takes about a minute")
        text = render(product, root, block)
    except CannotBeLocked as reason:
        if not there:
            log.warn(f"{rel} is not written, and the launcher goes on installing by version: {reason}")
            return 0
        log.error(f"{rel} does not fit {REQUIREMENTS} and cannot be written again: {reason}. Change that, or delete {rel} "
                  f"to install by version")
        return 1
    except NotResolved as reason:
        log.error(f"{rel} is not written: {reason}")
        return 1
    (block / LOCK).write_text(text, encoding="utf-8", newline="\n")
    for line in text.splitlines():
        if line.startswith("# not for "):
            log.warn(f"{rel} is {line.removeprefix('# ')}")
    log.ok(f"{rel} {'replaced' if there else 'written'} - commit it")
    return 0
