"""The only tests that use the package the way a consumer does.

Every other test here runs against the source tree, because conftest.py puts
it on sys.path. That is why nobody noticed the kernel resolved its own
catalogue by walking five directories up to the repo root -- correct when
vendored, nonsense when installed. These build the wheel, install it into a
throwaway venv, and drive it from there.

`simplon init` is checked through the venv's console script for the same
reason. It is the first command every new user runs, and nothing else proves
it against an installed package: test_init_contract.py goes through conftest's
sys.path injection, so it can neither see a missing entry point nor a
templates/*.j2 that failed to make it into the wheel. Both are package-data
by declaration today, but only a check keeps them that way.

The generated-CLI check below goes one step further: it renders a scaffolded product's CLI the way
`support tasks generate` would and runs mypy over it, the same gate a product declaring
`test:typecheck-python` runs. A product's own sources passing that gate proves nothing about the file
the kernel hands it - see the regression this guards (generated-typeclean-report.md).
"""
import hashlib
import io
import re
import subprocess
import sys
import venv
import zipfile
from pathlib import Path

import pytest

import checkoutcopy
from conftest import ROOT  # noqa: E402 - the one product-root anchor (si#283)
from simplon.cli import start
from simplon.kernel.run import without_python_paths
from simplon.manifest import modelwords

PROBE = (
    "import simplon.manifest.catalogue as c, pathlib;"
    "p = pathlib.Path(c.__file__).parent;"
    "assert 'site-packages' in str(p), p;"
    "cat = c.load();"
    "assert cat.commands, 'catalogue loaded but empty';"
    "print(len(cat.commands))"
)

# Renders demo.yaml's CLI exactly the way `support tasks generate` would (taskgen.render, fed by
# manifest.load + catalogue.load - the entry point netctl's defect was reproduced through), from inside
# the scaffolded product. Run with the product dir as cwd.
_GENERATE_CLI = (
    "import sys; sys.path.insert(0, 'src/python/orchestrator');"
    "from simplon.tasks import taskgen; from simplon.manifest import catalogue;"
    "from simplon.manifest import load as manifest;"
    "text = open('demo.yaml', encoding='utf-8').read();"
    "m = manifest.load(text, catalogue=catalogue.load());"
    "src = taskgen.render(m, source='demo.yaml', product='demo');"
    "import os; os.makedirs('src/python/orchestrator/orchestrator');"
    "open('src/python/orchestrator/orchestrator/_generated_cli.py', 'w', "
    "encoding='utf-8').write(src)"
)

# The minimal config simplon.tasks.typecheck.check() requires of a real product (mypy resolves its
# source roots against the CURRENT directory, hence `files`, not against the config's own location).
_MYPY_INI = ("[mypy]\nfiles = src/python/orchestrator\n"
             "mypy_path = src/python/orchestrator\n")


def _installed(argv: list[str], cwd: Path, **options) -> subprocess.CompletedProcess:
    """Run `argv` out of a venv the wheel was installed into, in `test:wheel`'s own environment (si#1304): with
    `PYTHONPATH=src`, as a worktree runs this suite, pip took the checkout's `egg-info` for the installed package and
    installed nothing. `cwd` has no default, because `python -c` imports from it before site-packages."""
    return subprocess.run(argv, cwd=cwd, env=without_python_paths(), capture_output=True, text=True, **options)


def _build_wheel(tmp_path_factory) -> Path:
    """Build the wheel once; each fixture below installs it into its OWN throwaway venv."""
    return checkoutcopy.wheel(tmp_path_factory.mktemp("build"))


def _venv_with_wheel(wheel: Path, tmp_path_factory, *, extra: str = "") -> Path:
    """A throwaway venv with the built wheel installed, optionally pulling in an extras group."""
    env = tmp_path_factory.mktemp("venv") / "venv"
    venv.create(env, with_pip=True)
    bindir = env / ("Scripts" if sys.platform == "win32" else "bin")
    py = bindir / ("python.exe" if sys.platform == "win32" else "python")
    target = f"{wheel}[{extra}]" if extra else str(wheel)
    _installed([str(py), "-m", "pip", "install", "-q", target], bindir, check=True)
    return bindir


@pytest.fixture(scope="module")
def wheel(tmp_path_factory) -> Path:
    """The built wheel itself, for the checks that read what it carries rather than run it."""
    return _build_wheel(tmp_path_factory)


@pytest.fixture(scope="module")
def installed(wheel, tmp_path_factory):
    """Build the wheel and install it into one throwaway venv, shared by the checks below.

    Module-scoped because building a wheel and creating a venv costs seconds, and every check here
    wants the same installed package rather than a fresh one."""
    return _venv_with_wheel(wheel, tmp_path_factory)


@pytest.fixture(scope="module")
def installed_typecheck(wheel, tmp_path_factory):
    """The same wheel, installed with the `typecheck` extra into its OWN venv.

    A separate fixture rather than adding the extra to `installed`: mypy plus its stub is real install
    weight (and the point of the extra being optional), and the two checks that scaffold-and-drive the
    console script above have no reason to pay for it."""
    return _venv_with_wheel(wheel, tmp_path_factory, extra="typecheck")


def test_the_wheel_installs_nothing_beside_simplon(wheel):
    """Every top-level name in the wheel lands in a consumer's site-packages, where it can shadow theirs.

    In a src-layout project `src/` is the package root, so ANY directory placed there ships. It happened
    twice: si#283 shipped `tests` as a top-level package, and si#378 shipped simplon's own firn project
    as `firn/`. Excluding each by name guards the directory that leaked, not the property - this pins
    the property, so the next directory under `src/` turns red here instead of reaching PyPI.
    """
    # arrange
    names = zipfile.ZipFile(wheel).namelist()

    # act
    tops = {name.split("/", 1)[0] for name in names}

    # assert
    assert {t for t in tops if not t.endswith(".dist-info")} == {"simplon"}, sorted(tops)


#: The M2 a product's exported manifest model needs (si#522, measured over the export of simplon.yaml), and
#: `layout`, the directory template (si#1366).
M2 = ("catalogue", "layout", "manifest", "pipeline", "vocabulary")
M2_SOURCE = ROOT / "src" / "firn" / "model" / "simplon"


def test_the_wheel_carries_the_m2_packages_byte_for_byte(wheel):
    """si#522: the M2 ships as package data, copied at build time from its one source (firn refuses a
    model folder inside its `simplon` target, E105, so the source cannot move into the package)."""
    # arrange
    archive = zipfile.ZipFile(wheel)

    # act
    shipped = {name: archive.read(name) for name in archive.namelist() if name.startswith("simplon/m2/")}

    # assert
    expected = {f"simplon/m2/simplon/{path.relative_to(M2_SOURCE).as_posix()}": path.read_bytes()
                for package in M2 for path in sorted((M2_SOURCE / package).rglob("*.firn"))}
    assert expected and shipped == expected, sorted(set(shipped) ^ set(expected))


@pytest.mark.parametrize("archive", modelwords.OLD_KERNELS)
def test_the_wheel_carries_the_metamodel_a_model_is_migrated_from(archive, wheel):
    """si#1422: without it `support:migrate` could prove nothing in an installed kernel, and would say so there alone."""
    name = f"simplon/templates/delivery/{archive}"
    shipped = zipfile.ZipFile(wheel).read(name)
    assert shipped == (ROOT / "src" / "python" / name).read_bytes()
    with zipfile.ZipFile(io.BytesIO(shipped)) as old:
        assert not [member for member in old.namelist() if CLEON_FIRN.search(old.read(member))]


#: What a file that needs cleon-firn says (si#1418): a class of its metamodel, its folder in its image, the image. Prose may
#: name the product: a comment that says who asked for a task does.
CLEON_FIRN = re.compile(rb"\bcleon\.[a-z]\w*\.\w|/opt/cleon-firn|ghcr\.io/[\w.-]+/cleon-firn")
#: The packages of simplon's own architecture model, which build on it.
ARCHITECTURE = re.compile(rb"\bpackage simplon\.(?:architecture|components|arc42)\b")


def test_the_wheel_carries_nothing_that_needs_cleon_firn(wheel):
    """si#1418: simplon's own architecture is modelled with cleon-firn, which is private. A product gets none of it: not its
    classes, not the model that uses them. The m2 library jar is packed from these same files. What `simplon init` offers names its
    image (si#1461), once and in one file: nothing of it is there, and nothing else in the package needs it."""
    # arrange
    archive, offered = zipfile.ZipFile(wheel), f'"{start.APPLICATION.image}"'.encode()
    texts = {name: archive.read(name) for name in archive.namelist()}
    assert texts["simplon/cli/start.py"].count(offered) == 1
    texts["simplon/cli/start.py"] = texts["simplon/cli/start.py"].replace(offered, b"")

    # act
    found = sorted(name for name, text in texts.items()
                   if CLEON_FIRN.search(text) or name.startswith("simplon/m2/") and ARCHITECTURE.search(text))

    # assert
    assert not found, f"the wheel names cleon-firn's classes or simplon's own architecture model: {found}"


@pytest.mark.parametrize("text", [
    b"X typeOf cleon.architecturemethods.arc42.metamodel.spec.Doc {}", b'path = "/opt/cleon-firn/src/firn"',
    b"image: ghcr.io/marcozwyssig/cleon-firn:v0.12.0"])
def test_what_needs_cleon_firn_is_recognised(text):
    assert CLEON_FIRN.search(text)


@pytest.mark.parametrize("text", [b"demand from cleon-firn and netctl", b"`biz-cockpit.yaml` and `cleon.yaml`"])
def test_prose_about_the_product_is_not(text):
    assert not CLEON_FIRN.search(text)


def test_the_kernel_image_takes_only_the_wheel_from_the_checkout():
    """si#1418: the build stage copies the whole repository, so what holds the wheel clean holds the image clean only as long
    as the image takes nothing else."""
    # arrange
    text = (ROOT / "src" / "docker" / "simplon" / "Dockerfile").read_text(encoding="utf-8")

    # act
    last = re.split(r"^FROM ", re.sub(r"^#.*\n", "", text, flags=re.M), flags=re.M)[-1]

    # assert
    assert re.findall(r"^(?:COPY|ADD)\b.*$", last, re.M) == ["COPY --from=build /wheels/*.whl /tmp/wheels/"]
    assert "--mount" not in last, "a mount can bring files of the checkout or of the build stage in as well"


def test_the_wheel_carries_the_editor_aggregates_m2_and_template(wheel):
    """si#930: `support firn editor` stages the M2 and the template it renders the aggregate with from package
    data, so an installed kernel without them could render nothing."""
    # arrange
    archive = zipfile.ZipFile(wheel)
    source = ROOT / "src" / "python" / "simplon" / "templates" / "firn-editor"

    # act
    shipped = {name: archive.read(name) for name in archive.namelist()
               if name.startswith("simplon/templates/firn-editor/")}

    # assert
    expected = {f"simplon/templates/firn-editor/{path.name}": path.read_bytes() for path in sorted(source.iterdir())}
    assert len(expected) == 2 and shipped == expected, sorted(set(shipped) ^ set(expected))


def test_the_installed_kernel_hands_out_the_files_of_a_delivery_model(installed, tmp_path):
    """si#1219: the M2 and the template a product's model is generated with come out of an installed wheel, the same
    bytes the checkout hands out."""
    # arrange
    py = installed / ("python.exe" if sys.platform == "win32" else "python")
    digest = ("import hashlib; from simplon.manifest import modelfiles as m; k = m.kernel_files();"
              "print(m.__file__); print(len(k.files), hashlib.sha256(repr(sorted(k.files.items())).encode()).hexdigest())")

    # act
    out = _installed([str(py), "-c", digest], tmp_path)

    # assert
    from simplon.manifest import modelfiles
    files = modelfiles.kernel_files().files
    assert out.returncode == 0, out.stderr
    where, said = out.stdout.strip().splitlines()
    assert "site-packages" in where, where
    assert said == f"{len(files)} {hashlib.sha256(repr(sorted(files.items())).encode()).hexdigest()}"


def test_the_catalogue_in_the_wheel_is_readable_by_everyone(wheel):
    """firn writes its output 0600 (measured on v0.1.0), and a wheel that carries 0600 installs a
    catalogue only its installer can read. `build model` sets 0644 after `firn gen`; this holds it."""
    # arrange
    info = zipfile.ZipFile(wheel).getinfo("simplon/catalogue.yaml")

    # act
    mode = (info.external_attr >> 16) & 0o777

    # assert
    assert mode & 0o044 == 0o044, (
        f"simplon/catalogue.yaml is {oct(mode)} in the wheel. Run `./simplon.sh build model` (it sets 0644). "
        f"If src/python/simplon/catalogue.yaml is already 0644 on disk, delete build/lib: setuptools reuses a "
        f"stale copy there whose mtime has not changed, and a chmod does not change the mtime.")


def test_every_file_in_the_wheel_is_readable_by_everyone(wheel):
    """A wheel member only its builder can read is a package only the builder can import.

    Measured 2026-10-12 (si#344 B2 Task 1): the two kinds of member take their mode from different places.
    Package data such as catalogue.yaml keeps its mode on disk (so firn's 0600 would ship; `build model`
    sets 0644, and the check above names it), but setuptools gives a .py module the BUILDER's umask: a
    0600 artifactschema.py came out 0o644 under umask 022, and under `umask 077` every module, generated
    or not, came out 0o600. So this holds the general property and goes red on a builder's umask."""
    # arrange
    members = [i for i in zipfile.ZipFile(wheel).infolist() if not i.is_dir()]

    # act
    unreadable = {i.filename: oct((i.external_attr >> 16) & 0o777) for i in members
                  if (i.external_attr >> 16) & 0o044 != 0o044}

    # assert
    assert members and not unreadable, (
        f"not world-readable in the wheel: {unreadable}. A .py module takes the builder's umask, not its "
        f"mode on disk: build with umask 022, and delete build/lib (a stale copy keeps its mode).")


def test_the_wheel_carries_its_catalogue(installed):
    # arrange
    py = installed / ("python.exe" if sys.platform == "win32" else "python")

    # act
    out = _installed([str(py), "-c", PROBE], installed)

    # assert
    assert out.returncode == 0, out.stderr
    assert int(out.stdout.strip()) > 0


def test_the_installed_kernel_finds_and_stages_its_own_m2(installed, tmp_path):
    """si#522 final review: the editable checkout reads the M2's source, so only an installed wheel
    proves that `m2_source()` looks where `setup.py` copies. Two spellings of one path, held here."""
    # arrange
    py = installed / ("python.exe" if sys.platform == "win32" else "python")
    probe = ("import sys, pathlib; from simplon.tasks import manifestcheck as m;"
             "src = m.m2_source(); print(src);"
             "print(m.stage(pathlib.Path(sys.argv[1]), 'p', 'package product.p\\n', src, '0') or 'staged')")

    # act
    out = _installed([str(py), "-c", probe, str(tmp_path / "s")], tmp_path)

    # assert
    assert out.returncode == 0, out.stderr
    source, verdict = out.stdout.strip().splitlines()
    assert "site-packages" in source and source.endswith(str(Path("simplon", "m2", "simplon"))), source
    assert verdict == "staged"


def test_the_installed_console_script_scaffolds_a_product(installed, tmp_path):
    # arrange: the console script, not `python -m simplon.cli.bootstrap` - the entry point is its own piece
    # of packaging metadata and can be missing while the module imports perfectly well
    exe = installed / ("simplon.exe" if sys.platform == "win32" else "simplon")
    assert exe.exists(), f"the wheel installed no console script at {exe}"
    product = tmp_path / "product"

    # act
    out = _installed([str(exe), "init", "demo", "--dir", str(product)], tmp_path)

    # assert: the launcher is rendered from a templates/*.j2 package-data file and the manifest from a
    # module constant, so between them they cover both ways a scaffolded file can be absent from a wheel
    assert out.returncode == 0, out.stderr
    written = sorted(p.name for p in product.glob("*"))
    assert (product / "demo.sh").is_file(), written
    assert (product / "demo.yaml").is_file(), written


def test_the_generated_cli_passes_its_own_type_gate(installed_typecheck, tmp_path):
    """The file the generator hands a product must survive the product's own `test:typecheck-python`.

    Regression for a defect found in netctl: 49 mypy findings of two shapes, both coming from the
    template rather than the product. `_rc`'s parameter was typed `object`, so `int(value)` had no
    overload to match (call-overload); and the scaffolded build/up/down bodies were annotated `-> None`
    while the generated wrapper reads their return value through `_rc`, so mypy flagged each as not
    returning a value (func-returns-value). A product could not fix either without `tasks generate`
    undoing it on the next run - the only available remedy was `ignore_errors = True` on the whole file.
    """
    # arrange: scaffold a product from the installed console script, same as
    # test_the_installed_console_script_scaffolds_a_product above, but in a venv that also has mypy
    exe = installed_typecheck / ("simplon.exe" if sys.platform == "win32" else "simplon")
    py = installed_typecheck / ("python.exe" if sys.platform == "win32" else "python")
    product = tmp_path / "product"
    out = _installed([str(exe), "init", "demo", "--dir", str(product)], tmp_path)
    assert out.returncode == 0, out.stderr

    # act: render demo.yaml's CLI the way `support tasks generate` would, then run the exact gate a
    # product declaring test:typecheck-python runs over it
    out = _installed([str(py), "-c", _GENERATE_CLI], product)
    assert out.returncode == 0, out.stderr

    (product / "mypy.ini").write_text(_MYPY_INI, encoding="utf-8")
    out = _installed([str(py), "-m", "mypy", "--config-file", "mypy.ini"], product)

    # assert
    assert out.returncode == 0, out.stdout + out.stderr


# --- the version, proved against a BUILT and INSTALLED package (#3) ---------------------------------------
#
# The version comes from the git tag now, and every other test in this repository reads it out of a source
# tree that has `.git` sitting right beside it. An installed package has no such thing: the tag has to have
# been baked in at build time, into `_version.py` and into the distribution metadata. Configuration cannot
# be trusted to say so - a wrong `version_file` path, a package-data omission, a build that silently fell
# back - so this builds the wheel, installs it, and asks it.

_VERSION_PROBE = (
    "import simplon, importlib.metadata as md;"
    "print(simplon.__version__);"
    "print(md.version('simplon'));"
    "import simplon._version as v; print(v.version)"
)


def _nearest_tag() -> str:
    """The release this checkout descends from, straight from git, or a skip.

    Deliberately NOT `simplon.__version__`: that is read from `src/python/simplon/_version.py`, which the last
    install of this checkout wrote. It can be commits behind the wheel this module is about to judge - a
    difference that depends on when somebody last reinstalled, which is not a property of the code. `git describe` is the
    same fact the build itself reads, and it does not go stale.
    """
    described = subprocess.run(["git", "describe", "--tags", "--abbrev=0"], cwd=ROOT,
                               capture_output=True, text=True)
    if described.returncode != 0:
        pytest.skip("no tags reachable in this checkout; the wheel's version cannot be joined to one")
    return described.stdout.strip().lstrip("v")


def test_the_installed_package_reports_the_version_the_tag_gives_it(installed):
    """One number, three ways of asking, and it comes from the tag.

    `simplon.__version__` is what the scaffolder's pin is computed from; `importlib.metadata.version` is
    what pip resolves against; `_version.py` is the file that had to make it into the wheel for either to
    work without git. If the three disagree, or if the number is not the tag's, the wheel is mislabelled -
    and PyPI would take it anyway.
    """
    # arrange
    py = installed / ("python.exe" if sys.platform == "win32" else "python")
    tag = _nearest_tag()

    # act: run OUTSIDE the repo, so no stray `.git` and no source tree can answer for the installed package
    out = _installed([str(py), "-c", _VERSION_PROBE], installed)

    # assert
    assert out.returncode == 0, out.stderr
    dunder, metadata, from_file = out.stdout.split()
    assert dunder == metadata == from_file, out.stdout
    assert dunder.startswith(tag), (
        f"the built wheel says {dunder}, which does not descend from the tag {tag}")


def test_a_product_scaffolded_by_the_installed_kernel_pins_an_installable_kernel(installed, tmp_path):
    """The end of the chain the ticket cares about: whatever version the wheel calls itself - and on any
    branch that is a `.postN.devM+g...` one - the requirements.txt it writes for somebody else's product
    must name a version that is on PyPI. A dev pin there is not a cosmetic wart; it is a product that
    cannot install at all, discovered by its author and not by us."""
    # arrange
    exe = installed / ("simplon.exe" if sys.platform == "win32" else "simplon")
    product = tmp_path / "pinned"
    tag = _nearest_tag()

    # act
    out = _installed([str(exe), "init", "demo", "--dir", str(product)], tmp_path)
    assert out.returncode == 0, out.stderr
    text = (product / "src" / "python" / "orchestrator" / "requirements.txt").read_text(
        encoding="utf-8")
    pinned = re.search(r"^simplon==(\S+)", text, re.M).group(1)

    # assert: a plain release, and specifically the last one that was actually cut - identical to the
    # kernel's own version when it was built at a tag, and the tag behind it otherwise
    assert re.fullmatch(r"\d+\.\d+\.\d+", pinned), f"scaffolded pin {pinned!r} is not a released version"
    assert pinned == tag
