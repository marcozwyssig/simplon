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
    stamp, file = root / BLOCK / ".venv/.deps-stamp", root / BLOCK / name
    if stamp.is_file():
        os.utime(file, (stamp.stat().st_mtime + 0.01,) * 2)


def _write_lock(root):
    assert pythonlock.bring_up_to_date("democtl", root, BLOCK, check=False, typed="x") == 0
    _newer(root, "requirements.lock")


def _run(root, *args, **environ):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("DELIVERY_", "GITHUB_")) and "proxy" not in k.lower()}
    return subprocess.run(["bash", str(root / "democtl.sh"), *args], capture_output=True, text=True, timeout=110,
                          env={**env, "DELIVERY_ROUTE": "venv", "PYTHONPATH": "", **environ})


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
    assert (product / BLOCK / ".venv/.deps-stamp").read_text() == "hashed"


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
    (tmp_path / BLOCK / "requirements.txt").write_text("iniconfig==2.1.0\n", encoding="utf-8")
    lock, stamp = tmp_path / BLOCK / "requirements.lock", tmp_path / "build/container/python/.deps-stamp"

    def launch():
        return subprocess.run(["bash", str(tmp_path / f"{name}.sh")], capture_output=True, text=True, timeout=110,
                              stdin=subprocess.DEVNULL, env={**os.environ, "DELIVERY_ROUTE": "container",
                                                             "DELIVERY_DIST_CACHE": "off", nexusclient.VARIABLE: ""})

    # act: by version, by checksum, and by a checksum that is another one
    plain, plain_stamp = launch(), stamp.read_bytes()
    assert pythonlock.bring_up_to_date(name, tmp_path, BLOCK, check=False, typed="x") == 0
    hashed, hashed_stamp = launch(), stamp.read_bytes()
    text = lock.read_text(encoding="utf-8")
    start = text.index("sha256:") + len("sha256:")
    lock.write_text(text[:start] + "0" * 64 + text[start + 64:], encoding="utf-8")
    shutil.rmtree(tmp_path / "build/container")
    stopped = launch()

    # assert
    assert plain.returncode == 0 and "by version and not by checksum" in plain.stderr, plain.stderr
    assert hashed.returncode == 0 and hashed.stderr == "", hashed.stderr
    assert "ran with /src/build/container/python/" in plain.stdout and hashed.stdout == plain.stdout
    assert (plain_stamp, hashed_stamp) == (b"", b"hashed")
    assert stopped.returncode == 1 and stopped.stdout == "" and "iniconfig==2.1.0 from" in stopped.stderr
    assert "has other bytes than" in stopped.stderr and not stamp.exists()


def test_the_code_of_a_checked_install_is_none_of_pips():
    # act / assert: pip ends with 0, 1, 2 or 23, and docker with 125 and up
    assert launchers.HASHED not in {0, 1, 2, 3, 23, launchers.BAD_ADDRESS}
