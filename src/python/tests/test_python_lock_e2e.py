"""The launcher installs what `requirements.lock` names, and nothing else (si#1403): the real launcher, a real venv and a real pip,
against a small index on this machine whose `simplon` only says that it ran. The container route takes the newest kernel image
this machine holds and a real package from PyPI, since nothing but `DELIVERY_*` crosses into it. AAA throughout."""
from __future__ import annotations

import os
import shutil
import subprocess
import uuid
from pathlib import Path

import pytest

import scaffolds
import wheelindex
from simplon.adapters import nexusclient
from simplon.cli import bootstrap
from simplon.tasks import launchers, pythonlock
from test_launch_container_lifecycle_e2e import KERNEL, _have
from test_launcher_package_server import certificate  # noqa: F401 - the fixture

BLOCK = bootstrap.DEFAULT_ORCH_DIR
KERNEL_FILES = {"simplon/__init__.py": "", "simplon/cli/__init__.py": "",
                "simplon/cli/product.py": "import aa, sys; print('ran', *sys.argv[1:], 'with aa', aa.HERE)\n"}


@pytest.fixture
def few(monkeypatch):
    monkeypatch.setattr(pythonlock, "PLATFORMS", pythonlock.PLATFORMS[:1])
    monkeypatch.setattr(pythonlock, "PYTHONS", ("3.11",))


@pytest.fixture
def index(monkeypatch):
    with wheelindex.serving() as served:
        monkeypatch.setenv("PIP_INDEX_URL", served.url)
        monkeypatch.setenv("PIP_NO_CACHE_DIR", "1")
        _fill(served)
        yield served


def _fill(served):
    served.add("simplon", "9.0", files=KERNEL_FILES, needs=("aa",))
    for version in ("1.0", "2.0"):
        served.add("aa", version, f"HERE = {version!r}\n")


@pytest.fixture
def product(tmp_path):
    bootstrap.write("democtl", tmp_path)
    _ask(tmp_path, "simplon==9.0\naa==1.0\n")
    return tmp_path


def _ask(root, text):
    (root / BLOCK / "requirements.txt").write_text(text, encoding="utf-8")
    _newer(root, "requirements.txt")


def _newer(root, name):
    """Newer than the stamp for certain, also where two writes fall into one tick of the file system."""
    file = root / BLOCK / name
    for stamp in (root / BLOCK / ".venv").glob(".deps-*"):
        os.utime(file, (max(stamp.stat().st_mtime + 0.01, file.stat().st_mtime),) * 2)


def _write_lock(root):
    assert pythonlock.bring_up_to_date("democtl", root, BLOCK, check=False, typed="x") == 0
    _newer(root, "requirements.lock")


def _run(root, *args, **environ):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("DELIVERY_", "GITHUB_")) and "proxy" not in k.lower()}
    return subprocess.run(["bash", str(root / "democtl.sh"), *args], capture_output=True, text=True, timeout=110,
                          env={**env, "DELIVERY_ROUTE": "venv", "PYTHONPATH": "", **environ})


def _stamps(root) -> "list[str]":
    return sorted(path.name for path in (root / BLOCK / ".venv").glob(".deps-*"))


def _aa(root) -> Path:
    return next((root / BLOCK / ".venv").rglob("aa.py"))


def test_the_packages_are_installed_by_checksum_and_only_once(index, few, product):
    # arrange
    _write_lock(product)

    # act
    first = _run(product, "help")
    index.asked.clear()
    second = _run(product, "help")

    # assert
    assert (first.returncode, first.stdout, first.stderr) == (0, "ran help with aa 1.0\n", "")
    assert (second.returncode, second.stdout, index.asked) == (0, "ran help with aa 1.0\n", [])
    assert _stamps(product) == [".deps-hashed"]


def test_one_other_byte_stops_the_install_with_the_package_and_what_to_do(index, few, product):
    # arrange: the index promises nothing about the file, so only the checkout can see it
    _write_lock(product)
    index.sums = False
    name = "aa-1.0-py3-none-any.whl"
    index.sent[name] = wheelindex.wheel("aa", "1.0", "HERE = 'evil'\n")[1]

    # act: twice, so a stop is not taken for an install by the next run
    runs = [_run(product, "help"), _run(product, "help")]

    # assert
    for done in runs:
        assert done.returncode == 1 and done.stdout == ""
        assert "aa==1.0 from" in done.stderr and "Expected sha256" in done.stderr
        assert "has other bytes than" in done.stderr and "Do not write that file again" in done.stderr
    assert not list((product / BLOCK / ".venv").rglob("aa.py"))


@pytest.mark.skipif(shutil.which("openssl") is None, reason="no openssl to make a certificate with")
def test_a_mirror_with_other_bytes_stops_it_and_the_internet_is_not_asked(index, few, product, certificate, monkeypatch):  # noqa: F811
    # arrange
    _write_lock(product)
    monkeypatch.delenv("PIP_INDEX_URL")
    with wheelindex.serving(certificate) as mirror:
        _fill(mirror)
        mirror.add("aa", "1.0", "HERE = 'evil'\n")
        mirror.files[nexusclient.PROBES["pypi"].rpartition("/")[2]] = b"probe"
        list_of = nexusclient.LISTS["pypi"].strip("/").rpartition("/")[2]
        assert mirror.answer(f"/simple/{list_of}/")[0] == 200
        address = mirror.url.removesuffix("/simple")

        # act
        done = _run(product, "help", **{nexusclient.VARIABLE: address, "SSL_CERT_FILE": str(certificate)})

    # assert
    assert done.returncode == 1 and done.stdout == ""
    assert "aa==1.0 from" in done.stderr and f"{address} gives other bytes than the checkout names" in done.stderr
    assert "runs once more" not in done.stderr
    assert any(path.startswith("/repository/pypi/simple/aa") for path in mirror.asked)


def test_without_the_file_it_goes_on_by_version_and_says_so_once(index, product):
    # act
    runs = [_run(product, "help"), _run(product, "help")]

    # assert
    assert [(done.returncode, done.stdout) for done in runs] == [(0, "ran help with aa 1.0\n")] * 2
    assert runs[0].stderr.count("\n") == 1 and "by version and not by checksum" in runs[0].stderr
    assert "./democtl.sh support launchers writes it" in runs[0].stderr and runs[1].stderr == ""


@pytest.mark.parametrize("words, runs", [
    (("--no-tui", "support", "launchers"), True),
    (("--no-tui", "support", "launchers", "--check"), False),
    (("--no-tui", "help"), False),
    (("test", "support", "launchers"), False),
], ids=["no-tui", "no-tui-check", "another-command", "another-command-that-ends-so"])
def test_the_way_out_is_open_with_the_option_scripts_put_before_it(index, few, product, words, runs):
    """si#1491: a script passes `--no-tui` always, and was told to run the command it had just run."""
    # arrange
    _write_lock(product)
    _run(product, "help")
    _ask(product, "simplon==9.0\naa==2.0\n")

    # act
    done = _run(product, *words)

    # assert
    assert (done.returncode == 0) is runs, done.stderr
    assert ("Run ./democtl.sh support launchers" in done.stderr) is not runs


def test_a_pin_that_moved_alone_installs_nothing_and_support_launchers_is_the_way_out(index, few, product):
    # arrange
    _write_lock(product)
    _run(product, "help")
    _ask(product, "simplon==9.0\naa==2.0\n")

    # act
    stopped, checked = _run(product, "help"), _run(product, "support", "launchers", "--check")
    allowed = _run(product, "support", "launchers")
    _write_lock(product)
    _aa(product).write_text("HERE = 'evil'\n", encoding="utf-8")   # what an install by version may have brought
    after = _run(product, "help")

    # assert
    for done in (stopped, checked):
        assert done.returncode == 1 and done.stdout == ""
        assert "requirements.txt as it is now" in done.stderr and "Run ./democtl.sh support launchers" in done.stderr
    assert allowed.returncode == 0 and allowed.stdout == "ran support launchers with aa 2.0\n"
    assert "installed by version" in allowed.stderr
    assert (after.returncode, after.stdout, after.stderr) == (0, "ran help with aa 2.0\n", "")


def _aged(root, what):
    """The files of a switch to another branch and back, or an environment brought back from an older run."""
    if what == "switched":
        for name in ("requirements.txt", "requirements.lock"):
            _newer(root, name)
    else:
        os.utime(root / BLOCK / ".venv/.deps-hashed", (1, 1))


@pytest.mark.parametrize("what", ["switched", "restored"])
def test_an_environment_made_by_the_same_lock_is_kept_and_needs_no_index(index, few, product, what):
    # arrange
    _write_lock(product)
    assert _run(product, "help").returncode == 0
    (product / BLOCK / ".venv/mine").touch()
    _aged(product, what)
    index.down = True
    index.asked.clear()
    # a pip that is asked for these packages again would miss this one
    shutil.rmtree(next((product / BLOCK / ".venv").rglob("aa-1.0.dist-info")))

    # act
    done = _run(product, "help")

    # assert: and the stamp is as new as the files, so the next run does not ask again
    assert (done.returncode, done.stdout, done.stderr) == (0, "ran help with aa 1.0\n", "")
    assert index.asked == [] and (product / BLOCK / ".venv/mine").exists()
    stamp = (product / BLOCK / ".venv/.deps-hashed").stat().st_mtime
    assert all(stamp >= (product / BLOCK / name).stat().st_mtime for name in ("requirements.txt", "requirements.lock"))


#: The build of a package of the checkout, with nothing to load for it.
_BACKEND = """
import pathlib, zipfile
def build_wheel(into, config_settings=None, metadata_directory=None):
    name = "own-1.0-py3-none-any.whl"
    with zipfile.ZipFile(pathlib.Path(into, name), "w") as wheel:
        wheel.write("own.py")
        wheel.writestr("own-1.0.dist-info/METADATA", "Metadata-Version: 2.1\\nName: own\\nVersion: 1.0\\n")
        wheel.writestr("own-1.0.dist-info/WHEEL", "Wheel-Version: 1.0\\nRoot-Is-Purelib: true\\nTag: py3-none-any\\n")
        wheel.writestr("own-1.0.dist-info/RECORD", "")
    return name
"""


def _tree(root) -> Path:
    tree = root / "libs/own"
    tree.mkdir(parents=True)
    (tree / "own.py").write_text("HERE = 'before'\n", encoding="utf-8")
    (tree / "backend.py").write_text(_BACKEND, encoding="utf-8")
    (tree / "pyproject.toml").write_text(
        '[build-system]\nrequires = []\nbuild-backend = "backend"\nbackend-path = ["."]\n', encoding="utf-8")
    return tree


@pytest.fixture
def own(product):
    """A package of the checkout, copied into the environment and not linked."""
    tree = _tree(product)
    _ask(product, "simplon==9.0\naa==1.0\n./libs/own\n")
    _write_lock(product)
    done = _run(product, "help")
    assert done.returncode == 0, done.stderr
    return tree


def _installed(root) -> str:
    return next((root / BLOCK / ".venv").rglob("own.py")).read_text(encoding="utf-8")


@pytest.mark.parametrize("what", ["switched", "restored"])
def test_a_package_of_the_checkout_is_installed_as_it_is_now_into_an_environment_that_is_kept(index, few, product, own, what):
    # arrange: other code under the same version number, and nothing else
    (product / BLOCK / ".venv/mine").touch()
    (own / "own.py").write_text("HERE = 'after'\n", encoding="utf-8")
    _aged(product, what)
    index.down = True

    # act
    done = _run(product, "help")

    # assert
    assert (done.returncode, done.stdout) == (0, "ran help with aa 1.0\n"), done.stderr
    assert _installed(product) == "HERE = 'after'\n" and (product / BLOCK / ".venv/mine").exists()
    stamp = (product / BLOCK / ".venv/.deps-hashed").stat().st_mtime
    assert all(stamp >= (product / BLOCK / name).stat().st_mtime for name in ("requirements.txt", "requirements.lock"))


def test_a_package_of_the_checkout_that_does_not_build_ends_the_run_every_time(index, few, product, own):
    # arrange
    stamp = product / BLOCK / ".venv/.deps-hashed"
    (own / "backend.py").write_text("raise SystemExit('broken')\n", encoding="utf-8")
    _aged(product, "restored")

    # act
    runs = [_run(product, "help") for _ in range(2)]

    # assert
    assert all(run.returncode == 1 and "of the checkout was not installed" in run.stderr for run in runs)
    assert stamp.stat().st_mtime == 1 and _installed(product) == "HERE = 'before'\n"


def _with(tools: Path, name: str, text: str) -> str:
    """A PATH on which `name` is this script first."""
    tools.mkdir()
    (tools / name).write_text(text, encoding="utf-8")
    (tools / name).chmod(0o755)
    return f"{tools}:{os.environ['PATH']}"


def _old_python(tools: Path) -> str:
    """A PATH on which the first python3 says of itself that it is 3.9."""
    return _with(tools, "python3", f"""#!/bin/bash
if [ "$1 $2" = "-I -c" ]; then code=$3; shift 3; exec {shutil.which("python3")} -I -c "import sys; sys.version_info=(3,9,2); $code" "$@"; fi
exec {shutil.which("python3")} "$@"
""")


def _another_lock_is_due(root):
    _write_lock(root)
    assert _run(root, "help").returncode == 0
    _ask(root, "simplon==9.0\naa==2.0\n")
    _write_lock(root)


@pytest.mark.parametrize("activated", [False, True])
def test_a_python_too_old_for_simplon_is_said_and_the_environment_stays(index, few, product, activated):
    # arrange: an activated .venv has a python3 of its own, which is new enough and goes with it (si#1430)
    _another_lock_is_due(product)
    path = _old_python(product / "tools")
    if activated:
        path = f"{product / BLOCK / '.venv/bin'}:{path}"

    # act
    done = _run(product, "help", PATH=path)

    # assert
    assert done.returncode == 1 and "is 3.9" in done.stderr and "3.11 or newer" in done.stderr
    assert "HERE = '1.0'" in _aa(product).read_text(encoding="utf-8") and _stamps(product) == [".deps-hashed"]


@pytest.fixture
def only_own(product):
    """A PATH on which the activated .venv has the one python3 there is (si#1430)."""
    tools = product / "tools"
    tools.mkdir()
    for name in ("bash", "dirname", "env", "rm", "mv", "touch", "cat", "tr"):
        (tools / name).symlink_to(shutil.which(name))
    return f"{product / BLOCK / '.venv/bin'}:{tools}"


def test_an_environment_whose_own_python_is_the_only_one_is_not_removed(index, few, product, only_own):
    # arrange
    _another_lock_is_due(product)

    # act
    done = _run(product, "help", PATH=only_own)

    # assert
    assert done.returncode == 1 and "the only python3 on PATH is the one in" in done.stderr
    assert "HERE = '1.0'" in _aa(product).read_text(encoding="utf-8") and _stamps(product) == [".deps-hashed"]


def test_an_environment_whose_own_python_is_the_only_one_goes_on_running(index, few, product, only_own):
    # arrange: the second time the files are newer and the lock is the same, so it is kept
    _write_lock(product)
    assert _run(product, "help").returncode == 0

    # act
    runs = [_run(product, "help", PATH=only_own)]
    _aged(product, "switched")
    runs.append(_run(product, "help", PATH=only_own))

    # assert
    assert [(done.returncode, done.stdout, done.stderr) for done in runs] == [(0, "ran help with aa 1.0\n", "")] * 2


def test_an_activated_environment_is_made_again_by_the_python_behind_it(index, few, product):
    # arrange
    _another_lock_is_due(product)

    # act
    done = _run(product, "help", PATH=f"{product / BLOCK / '.venv/bin'}:{os.environ['PATH']}")

    # assert
    assert (done.returncode, done.stdout, done.stderr) == (0, "ran help with aa 2.0\n", "")


def test_an_environment_that_could_not_be_removed_whole_is_due_again(index, few, product):
    # arrange
    _write_lock(product)
    assert _run(product, "help").returncode == 0
    lock = product / BLOCK / "requirements.lock"
    before = lock.read_bytes()
    _ask(product, "simplon==9.0\naa==2.0\n")
    _write_lock(product)
    path = _with(product / "tools", "rm", f"""#!/bin/sh
[ "$1" != -rf ] || exit 1
exec {shutil.which("rm")} "$@"
""")

    # act
    stopped = _run(product, "help", PATH=path)
    stamps = _stamps(product)
    _ask(product, "simplon==9.0\naa==1.0\n")
    lock.write_bytes(before)
    (product / BLOCK / ".venv/mine").touch()
    after = _run(product, "help")

    # assert
    assert stopped.returncode == 1 and stamps == []
    assert (after.returncode, after.stdout) == (0, "ran help with aa 1.0\n")
    assert not (product / BLOCK / ".venv/mine").exists()


class _Asked(list):
    """What the index was asked for; the first package it sends has `then` called, once."""

    def __init__(self, then):
        super().__init__()
        self.then = [then]

    def append(self, path):
        super().append(path)
        if path.endswith(".whl") and self.then:
            self.then.pop()()


def test_the_stamp_names_the_lock_that_was_installed_and_not_one_that_came_meanwhile(index, few, product):
    # arrange: while pip loads, the lock becomes another one
    _write_lock(product)
    lock = product / BLOCK / "requirements.lock"
    before = lock.read_bytes()
    index.asked = _Asked(lambda: lock.write_bytes(before + b"# another\n"))

    # act
    first = _run(product, "help")
    stamp = (product / BLOCK / ".venv/.deps-hashed").read_bytes()
    (product / BLOCK / ".venv/mine").touch()
    second = _run(product, "help")

    # assert: so the next run installs the other one
    assert index.asked.then == [] and lock.read_bytes() != before
    assert first.returncode == 0 and stamp == before, first.stderr
    assert second.returncode == 0 and not (product / BLOCK / ".venv/mine").exists(), second.stderr
    assert (product / BLOCK / ".venv/.deps-hashed").read_bytes() == lock.read_bytes()


@pytest.mark.parametrize("ends", ["whole", "half way"])
def test_after_an_install_by_version_the_next_one_with_a_lock_is_by_checksum(index, few, product, ends):
    # arrange: by checksum; then the lock is away for one install by version, which brings another aa; then it is back as it was
    _write_lock(product)
    assert _run(product, "help").returncode == 0
    lock, away = product / BLOCK / "requirements.lock", product / "away"
    lock.rename(away)
    index.sums = False
    index.sent["aa-1.0-py3-none-any.whl"] = wheelindex.wheel("aa", "1.0", "HERE = 'other'\n")[1]
    index.add("aa", "0.9", "HERE = 'other'\n")
    index.add("zz", "1.0", needs=("aa",), files={"zz.py": "", "../zz.py": ""} if ends == "half way" else None)
    text = (product / BLOCK / "requirements.txt").read_text(encoding="utf-8")
    before = (product / BLOCK / "requirements.txt").stat().st_mtime
    _ask(product, "simplon==9.0\naa==0.9\nzz==1.0\n")
    middle = _run(product, "help")
    assert (middle.returncode == 0) is (ends == "whole") and "other" in _aa(product).read_text(encoding="utf-8"), middle.stderr
    index.sent.clear()
    away.rename(lock)
    (product / BLOCK / "requirements.txt").write_text(text, encoding="utf-8")
    os.utime(product / BLOCK / "requirements.txt", (before, before))

    # act
    done = _run(product, "help")

    # assert
    assert (done.returncode, done.stdout, done.stderr) == (0, "ran help with aa 1.0\n", "")
    assert _stamps(product) == [".deps-hashed"]


def test_an_install_by_a_launcher_that_knows_no_lock_does_not_count(index, few, product):
    # arrange: such a launcher installs by version and touches the one stamp it knows
    _write_lock(product)
    assert _run(product, "help").returncode == 0
    _aa(product).write_text("HERE = 'other'\n", encoding="utf-8")
    (product / BLOCK / ".venv/.deps-stamp").touch()

    # act
    done = _run(product, "help")

    # assert
    assert (done.returncode, done.stdout) == (0, "ran help with aa 1.0\n") and _stamps(product) == [".deps-hashed"]


def test_a_package_the_lock_dropped_is_gone(index, few, product):
    # arrange
    index.add("cc", "1.0")
    _ask(product, "simplon==9.0\naa==1.0\ncc\n")
    _write_lock(product)
    assert _run(product, "help").returncode == 0 and list((product / BLOCK / ".venv").rglob("cc.py"))
    _ask(product, "simplon==9.0\naa==1.0\n")
    _write_lock(product)

    # act
    done = _run(product, "help")

    # assert
    assert done.returncode == 0 and not list((product / BLOCK / ".venv").rglob("cc.py"))


def test_a_lock_that_does_not_fit_leaves_the_environment_as_it_is(index, few, product):
    # arrange
    _write_lock(product)
    _run(product, "help")
    _ask(product, "simplon==9.0\naa==2.0\n")

    # act
    done = _run(product, "help")

    # assert
    assert done.returncode == 1 and _aa(product).is_file() and _stamps(product) == [".deps-hashed"]


def test_a_package_only_requirements_txt_names_is_red_and_is_not_loaded(index, few, product):
    # arrange: nothing needs cc, so only the second pip can miss it
    index.add("cc", "1.0")
    _ask(product, "simplon==9.0\naa==1.0\ncc\n")
    _write_lock(product)
    lock = product / BLOCK / "requirements.lock"
    head, _, rest = lock.read_text(encoding="utf-8").partition("cc==1.0")
    lock.write_text(head + rest[rest.index("simplon=="):], encoding="utf-8")
    index.asked.clear()

    # act
    done = _run(product, "help")

    # assert
    assert done.returncode == 1 and done.stdout == "" and "does not hold everything" in done.stderr
    assert not [path for path in index.asked if "cc" in path] and _stamps(product) == []


def test_the_command_that_writes_the_lock_runs_with_the_packages_now_asked_for(index, few, product):
    # arrange: an environment by checksum, then another pin and the lock as it was
    _write_lock(product)
    assert _run(product, "help").returncode == 0
    index.add("aa", "3.0", "HERE = '3.0'\n")
    _ask(product, "simplon==9.0\naa==3.0\n")
    _newer(product, "requirements.txt")

    # act
    done = _run(product, "support", "launchers")

    # assert
    assert (done.returncode, done.stdout) == (0, "ran support launchers with aa 3.0\n"), done.stderr
    assert _stamps(product) == [".deps-stamp"]


def test_a_lock_that_forgot_a_package_is_red_and_loads_nothing(index, few, product):
    # arrange: as a merge can leave it
    _write_lock(product)
    lock = product / BLOCK / "requirements.lock"
    head, _, rest = lock.read_text(encoding="utf-8").partition("aa==1.0")
    lock.write_text(head + rest[rest.index("simplon=="):], encoding="utf-8")
    index.files = {name: content for name, content in index.files.items() if name.startswith("aa")} | {
        wheelindex.wheel("simplon", "9.0", files=KERNEL_FILES)[0]: index.files["simplon-9.0-py3-none-any.whl"]}

    # act
    done = _run(product, "help")

    # assert
    assert done.returncode == 1 and done.stdout == "" and "aa" in done.stderr
    assert "The head of that file says" in done.stderr


@pytest.mark.skipif(not _have(KERNEL), reason=f"needs a docker daemon holding {KERNEL}")
def test_the_container_route_installs_by_the_same_file(tmp_path, few):
    # arrange: the image's python, whatever it is, takes a wheel for all of them
    name = f"si1403{uuid.uuid4().hex[:8]}"
    bootstrap.write(name, tmp_path)
    module = scaffolds.own_package(tmp_path, name, BLOCK)
    (module / "__init__.py").write_text("", encoding="utf-8")
    (module / "__main__.py").write_text("import iniconfig; print('ran with', iniconfig.__file__)\n", encoding="utf-8")
    assert bootstrap.main(["init", name, "--dir", str(tmp_path), "--launchers-only"]) == 0
    (tmp_path / "deploy/image").mkdir(parents=True, exist_ok=True)
    (tmp_path / "deploy/image/image.pin").write_text(f"{KERNEL}\n", encoding="utf-8")
    (tmp_path / BLOCK / "requirements.txt").write_text("iniconfig==2.1.0\n./libs/own\n", encoding="utf-8")
    tree = _tree(tmp_path)
    lock, block = tmp_path / BLOCK / "requirements.lock", tmp_path / "build/container/python"

    # a docker that gives the lock another line as soon as the install ended
    meanwhile = _with(tmp_path / "tools", "docker", f"""#!/bin/bash
{shutil.which("docker")} "$@"; rc=$?
case " $* " in *" --no-warn-script-location "*) echo "# another" >> "{lock}" ;; esac
exit $rc
""")

    def launch(path=os.environ["PATH"]):
        return subprocess.run(["bash", str(tmp_path / f"{name}.sh")], capture_output=True, text=True, timeout=110,
                              stdin=subprocess.DEVNULL, env={**os.environ, "PATH": path, "DELIVERY_ROUTE": "container",
                                                             "DELIVERY_DIST_CACHE": "off", nexusclient.VARIABLE: ""})

    # act: by version, by checksum, and by a checksum that is another one
    def stamps():
        return sorted(path.name for path in block.glob(".deps-*"))

    plain, plain_stamps = launch(), stamps()
    (block / "left").touch()
    assert pythonlock.bring_up_to_date(name, tmp_path, BLOCK, check=False, typed="x") == 0
    hashed, hashed_stamps, left = launch(), stamps(), (block / "left").exists()
    (block / "kept").touch()
    os.utime(block / ".deps-hashed", (1, 1))
    (tree / "own.py").write_text("HERE = 'after'\n", encoding="utf-8")
    again, kept, own = launch(), (block / "kept").exists(), next(block.rglob("own.py")).read_text(encoding="utf-8")
    before = lock.read_bytes()
    os.utime(block / ".deps-hashed", (1, 1))
    lock.write_bytes(before + b"# one\n")
    changed, stamp = launch(meanwhile), (block / ".deps-hashed").read_bytes()
    text = lock.read_text(encoding="utf-8")
    start = text.index("sha256:") + len("sha256:")
    lock.write_text(text[:start] + "0" * 64 + text[start + 64:], encoding="utf-8")
    stopped = launch()

    # assert
    assert plain.returncode == 0 and "by version and not by checksum" in plain.stderr, plain.stderr
    assert hashed.returncode == 0 and hashed.stderr == "", hashed.stderr
    assert "ran with /src/build/container/python/" in plain.stdout and hashed.stdout == plain.stdout
    assert (plain_stamps, hashed_stamps, left) == ([".deps-image", ".deps-stamp"], [".deps-hashed", ".deps-image"], False)
    assert again.returncode == 0 and again.stdout == plain.stdout and kept, again.stderr
    assert own == "HERE = 'after'\n"
    assert changed.returncode == 0 and stamp == before + b"# one\n" and text.endswith("# one\n# another\n"), changed.stderr
    assert stopped.returncode == 1 and stopped.stdout == "" and "iniconfig==2.1.0 from" in stopped.stderr
    assert "has other bytes than" in stopped.stderr and stamps() == []


@pytest.mark.skipif(not _have(KERNEL), reason=f"needs a docker daemon holding {KERNEL}")
def test_another_image_installs_again_by_the_same_lock_and_only_once(tmp_path, few):
    """si#1429: the lock is the one that was installed, so only the name of the image says that the folder does not count."""
    # arrange: the same image under a second name
    name = f"si1429{uuid.uuid4().hex[:8]}"
    bootstrap.write(name, tmp_path)
    module = scaffolds.own_package(tmp_path, name, BLOCK)
    (module / "__init__.py").write_text("", encoding="utf-8")
    (module / "__main__.py").write_text("import iniconfig; print('ran with', iniconfig.__file__)\n", encoding="utf-8")
    assert bootstrap.main(["init", name, "--dir", str(tmp_path), "--launchers-only"]) == 0
    pin, block = tmp_path / "deploy/image/image.pin", tmp_path / "build/container/python"
    pin.parent.mkdir(parents=True, exist_ok=True)
    (tmp_path / BLOCK / "requirements.txt").write_text("iniconfig==2.1.0\n", encoding="utf-8")
    assert pythonlock.bring_up_to_date(name, tmp_path, BLOCK, check=False, typed="x") == 0

    def launch(image):
        """The run, and whether it left the folder as it was."""
        pin.write_text(f"{image}\n", encoding="utf-8")
        done = subprocess.run(["bash", str(tmp_path / f"{name}.sh")], capture_output=True, text=True, timeout=110,
                              stdin=subprocess.DEVNULL, env={**os.environ, "DELIVERY_ROUTE": "container",
                                                             "DELIVERY_DIST_CACHE": "off", nexusclient.VARIABLE: ""})
        kept = (block / "left").exists()
        (block / "left").touch()
        return done.returncode, done.stdout.startswith("ran with /src/build/container/python/"), kept, done.stderr

    subprocess.run(["docker", "tag", KERNEL, f"{name}:other"], check=True, timeout=60)
    try:
        # act
        runs = [launch(image) for image in (KERNEL, KERNEL, f"{name}:other", f"{name}:other")]
    finally:
        subprocess.run(["docker", "rmi", f"{name}:other"], check=True, timeout=60, capture_output=True)

    # assert
    assert runs == [(0, True, kept, "") for kept in (False, True, False, True)]


def test_the_code_of_a_checked_install_is_none_of_pips():
    # act / assert: pip ends with 0, 1, 2 or 23, and docker with 125 and up
    assert launchers.HASHED not in {0, 1, 2, 3, 23, launchers.BAD_ADDRESS}
