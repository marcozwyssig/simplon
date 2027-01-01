"""The `requirements.lock` that `simplon init` writes (si#1459), so that a new product installs by checksum from its first run
on. The installer's part of it is in test_installer.py and test_installer_e2e.py. AAA throughout."""
from __future__ import annotations

import re
from pathlib import Path

import pytest

import simplon
from simplon.adapters import pypi
from simplon.cli import bootstrap
from simplon.tasks import pythonlock
from test_python_lock_e2e import _fill, _run, _stamps, index  # noqa: F401 - the fixture

SUM = "c" * 64
WHEEL = f"simplon==9.0 --hash=sha256:{SUM}"
LOCK = f"{bootstrap.TEMPLATE_ORCH_DIR}/requirements.lock"


@pytest.fixture
def released(monkeypatch):
    """This simplon is the release 9.0, and PyPI, which nobody named the wheel's checksum of, is `asked`."""
    asked: "list[tuple]" = []

    def files(*args, **named):
        asked.append((*args, named))
        return (pypi.File("simplon-9.0.tar.gz", "", "d" * 64, "sdist"), pypi.File("simplon-9.0-py3-none-any.whl", "", SUM, "bdist_wheel"))
    monkeypatch.setattr(simplon, "__version__", "9.0")
    monkeypatch.setattr(pypi, "files", files)
    monkeypatch.delenv(bootstrap.WHEEL_ENV, raising=False)
    return asked


def _init(root: Path, *more: str) -> int:
    return bootstrap.main(["init", "democtl", "--dir", str(root), *more])


def test_init_writes_a_lock_that_support_launchers_leaves_alone(tmp_path, released, capsys):
    # act
    assert _init(tmp_path) == 0

    # assert: simplon by the sha256 of PyPI's wheel, everything it needs by those simplon carries, in order
    text = (tmp_path / LOCK).read_text(encoding="utf-8")
    assert f"simplon==9.0 \\\n    --hash=sha256:{SUM}\n" in text and "d" * 64 not in text
    names = re.findall(r"^([a-z0-9._-]+)==", text, re.MULTILINE)
    assert {"simplon", "typer", "pyyaml", "colorama"} <= set(names) and names == sorted(names)
    assert "\n--require-hashes\n--only-binary :all:\n" in text
    assert pythonlock.fits("democtl", tmp_path, tmp_path / bootstrap.TEMPLATE_ORCH_DIR)
    assert released == [("simplon", "9.0", {"timeout": 10.0, "once": True})]
    assert "no requirements.lock" not in capsys.readouterr().err


def test_the_lock_names_the_platforms_without_a_wheel():
    held = (Path(simplon.__file__).parent / "install.lock").read_text(encoding="utf-8")
    full = (Path(__file__).resolve().parents[1] / "orchestrator/requirements.lock").read_text(encoding="utf-8")
    left_out = [line for line in full.splitlines() if line.startswith("# not for ")]
    assert left_out and [line for line in held.splitlines() if line.startswith("# not for ")] == left_out


def test_the_installer_names_the_wheel_and_then_nobody_is_asked(tmp_path, released, monkeypatch):
    # arrange
    monkeypatch.setenv(bootstrap.WHEEL_ENV, WHEEL.replace("c", "e"))

    # act / assert
    assert _init(tmp_path) == 0 and released == []
    assert "e" * 64 in (tmp_path / LOCK).read_text(encoding="utf-8")


@pytest.mark.parametrize("named", [WHEEL.replace("9.0", "8.0"), "simplon==9.0", WHEEL + "0", "x"])
def test_a_wheel_that_is_not_the_pinned_one_is_refused(tmp_path, released, monkeypatch, capsys, named):
    monkeypatch.setenv(bootstrap.WHEEL_ENV, named)
    assert _init(tmp_path) == 2
    assert bootstrap.WHEEL_ENV in capsys.readouterr().err and not list(tmp_path.iterdir())


def _fails(*_, **__):
    raise pypi.PyPIError("GET https://pypi.org/x failed: no route to host.")


@pytest.mark.parametrize(("version", "answer", "why"), [
    ("9.0", _fails, "no route to host"),
    ("9.0", lambda *_, **__: (), "PyPI lists no wheel of simplon 9.0"),
    ("9.0.post1.dev3+gabc", _fails, "this simplon is 9.0.post1.dev3+gabc"),
])
def test_without_a_checksum_of_simplon_there_is_no_lock_and_it_says_why(tmp_path, released, monkeypatch, capsys, version, answer, why):
    # arrange
    monkeypatch.setattr(simplon, "__version__", version)
    monkeypatch.setattr(pypi, "files", answer)

    # act / assert: the product is whole, and nothing takes the place of the checksum
    assert _init(tmp_path) == 0
    said = capsys.readouterr().err
    assert why in said and "installs by version" in said and "support launchers` writes it" in said
    assert not (tmp_path / LOCK).exists() and (tmp_path / "democtl.sh").is_file()


def test_force_leaves_the_lock_that_is_there_and_without_it_nothing_is_written(tmp_path, released, capsys):
    # arrange: a lock written since, for the same requirements
    _init(tmp_path)
    (tmp_path / LOCK).write_text("the product's own\n", encoding="utf-8")
    (tmp_path / "democtl.sh").unlink()

    # act / assert
    assert _init(tmp_path) == 2 and LOCK in capsys.readouterr().err
    assert _init(tmp_path, "--force") == 0 and (tmp_path / "democtl.sh").is_file()
    assert (tmp_path / LOCK).read_text(encoding="utf-8") == "the product's own\n"


def test_the_first_run_installs_by_checksum_and_a_package_added_right_after_init_says_what_to_do(
        tmp_path, released, index, monkeypatch):  # noqa: F811
    # arrange: an index with a small simplon 9.0 and the one package it needs
    sums = {name: index.add(*args, **more) for name, args, more in (
        ("aa", ("aa", "1.0", "HERE = '1.0'\n"), {}),
        ("simplon", ("simplon", "9.0"), {"needs": ("aa",), "files": {
            "simplon/__init__.py": "", "simplon/cli/__init__.py": "",
            "simplon/cli/product.py": "import aa, sys; print('ran', *sys.argv[1:], 'with aa', aa.HERE)\n"}}))}
    monkeypatch.setattr(pythonlock, "carried", lambda: (
        f"# head\n--require-hashes\n--only-binary :all:\n\naa==1.0 \\\n    --hash=sha256:{sums['aa']}\n"))
    monkeypatch.setenv(bootstrap.WHEEL_ENV, WHEEL.replace(SUM, sums["simplon"]))
    assert _init(tmp_path, "--orch-dir", bootstrap.DEFAULT_ORCH_DIR) == 0

    # act
    first = _run(tmp_path, "help")
    requirements = tmp_path / bootstrap.DEFAULT_ORCH_DIR / "requirements.txt"
    requirements.write_text(requirements.read_text(encoding="utf-8") + "bb\n", encoding="utf-8")
    after = _run(tmp_path, "help")

    # assert
    assert (first.returncode, first.stdout, first.stderr) == (0, "ran help with aa 1.0\n", "")
    assert after.returncode == 1 and "support launchers" in after.stderr and "commit both" in after.stderr
    assert _stamps(tmp_path) == [".deps-hashed"]
