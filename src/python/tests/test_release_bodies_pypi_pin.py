"""si#916 slice 2: the bodies of `release:pypi`, `test:wheel` and `release:pin-pr`, and `release:image`'s record.

Run against real things where the thing is local: a real venv and pip for `test:wheel` (a wheel with no
dependencies, built here, so no index is asked), real git repositories for `release:pin-pr` (a bare one as origin).
GitHub's API is the one stand-in, at `github.repository`, the seam every kernel task reaches it through.

AAA throughout.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sysconfig
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest

from simplon.manifest import context, results
from simplon.tasks import changepr, gitops, image, pinpr, pypi, wheeltest

_MANIFEST = """
product: app
artifacts:
  dist: { kind: directory, path: dist }
  wheel-check: { kind: test-result, path: build/test/wheel.json }
  pypi-out: { kind: published, path: build/release/pypi.json }
  pushed: { kind: pushed, path: build/release/image.json }
"""

WHEEL = "app-1.2.3-py3-none-any.whl"


@pytest.fixture
def product(tmp_path, monkeypatch):
    (tmp_path / "app.yaml").write_text(_MANIFEST, encoding="utf-8")
    monkeypatch.setattr(context, "_current", context.ProductContext("app", tmp_path, tmp_path / "app.yaml"))
    monkeypatch.setattr(gitops, "ROOT", gitops.ROOT)
    return tmp_path


def _said(capsys) -> str:
    out = capsys.readouterr()
    return out.out + out.err


# --- release:pypi -------------------------------------------------------------------------------------------------


def _dist(root: Path, name: str = WHEEL, content: bytes = b"wheel bytes") -> Path:
    path = root / "dist" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    return path


def _evidence(root: Path, reference: str, digest: str, verdict: int = 0) -> None:
    path = root / "build" / "test" / "wheel.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"verdict": verdict, "runs": [{"reference": reference, "id": digest}]}),
                    encoding="utf-8")


def _pypi(tag: str = "v1.2.3", dry_run: bool = False) -> int:
    return results.guarded(("wheel-check",), lambda: pypi.release(wheel="dist", published="pypi-out", tag=tag,
                                                                    dry_run=dry_run))


def test_pypi_records_the_tested_wheel_that_carries_the_tag(product):
    # arrange
    path = _dist(product)
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    _evidence(product, f"dist/{WHEEL}", f"sha256:{digest}")

    # act
    rc = _pypi(dry_run=True)

    # assert
    record = json.loads((product / "build/release/pypi.json").read_text(encoding="utf-8"))
    assert rc == 0
    assert record == {"version": "v1.2.3", "rehearsal": True, "files": [{"filename": WHEEL, "sha256": digest}]}


def test_pypi_refuses_a_wheel_built_as_another_version_and_records_nothing(product, capsys):
    # arrange: an earlier run's record is there
    path = _dist(product, "app-1.2.3.dev4+g1234-py3-none-any.whl")
    _evidence(product, f"dist/{path.name}", "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest())
    stale = product / "build/release/pypi.json"
    stale.parent.mkdir(parents=True)
    stale.write_text("{}", encoding="utf-8")

    # act
    rc = _pypi()

    # assert
    assert rc == 1
    assert not stale.exists()
    assert "was built as another version" in _said(capsys)


def test_pypi_refuses_bytes_the_evidence_did_not_run(product, capsys):
    # arrange
    _dist(product)
    _evidence(product, f"dist/{WHEEL}", "sha256:" + "b" * 64)

    # act
    rc = _pypi()

    # assert
    assert rc == 1
    assert not (product / "build/release/pypi.json").exists()
    assert "changed after it was tested" in _said(capsys)


def test_pypi_refuses_an_sdist_no_test_installed(product, capsys):
    # arrange
    path = _dist(product)
    _dist(product, "app-1.2.3.tar.gz", b"sdist")
    _evidence(product, f"dist/{WHEEL}", "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest())

    # act
    rc = _pypi()

    # assert
    assert rc == 1
    assert "app-1.2.3.tar.gz was never tested" in _said(capsys)


@pytest.mark.parametrize("name, version", [("app-1.2.3-py3-none-any.whl", "1.2.3"),
                                           ("my_app-0.1.0-1-py3-none-any.whl", "0.1.0"),
                                           ("my-app-2.0.0.tar.gz", "2.0.0")])
def test_the_version_is_read_off_the_file_name(name, version):
    # act / assert
    assert pypi.version_of(Path(name)) == version


# --- test:wheel ---------------------------------------------------------------------------------------------------


SOUND = "def main():\n    print('usage: smoke')\n"
BROKEN = "def main():\n    raise SystemExit('the wheel is broken')\n"
MAIN = "from smoke import main\nmain()\n"


def _wheel(root: Path, script: str = "smoke", code: str = SOUND) -> Path:
    """A wheel with no dependencies and one console script that runs `code`'s `main`."""
    path = root / "dist" / "smoke-1.0-py3-none-any.whl"
    path.parent.mkdir(parents=True, exist_ok=True)
    info = "smoke-1.0.dist-info"
    files = {"smoke/__init__.py": code, "smoke/__main__.py": MAIN,
             f"{info}/METADATA": "Metadata-Version: 2.1\nName: smoke\nVersion: 1.0\n",
             f"{info}/WHEEL": "Wheel-Version: 1.0\nGenerator: test\nRoot-Is-Purelib: true\nTag: py3-none-any\n",
             f"{info}/entry_points.txt": f"[console_scripts]\n{script} = smoke:main\n"}
    record = "".join(f"{name},,\n" for name in files) + f"{info}/RECORD,,\n"
    with zipfile.ZipFile(path, "w") as archive:
        for name, text in files.items():
            archive.writestr(name, text)
        archive.writestr(f"{info}/RECORD", record)
    return path


def test_the_wheel_installs_and_answers_and_the_record_names_its_bytes(product):
    # arrange
    path = _wheel(product)

    # act
    rc = wheeltest.check(wheel="dist", results="wheel-check", argv="smoke --help", expect="usage: smoke")

    # assert
    record = json.loads((product / "build/test/wheel.json").read_text(encoding="utf-8"))
    assert rc == 0
    assert record["verdict"] == 0
    assert record["runs"][0]["reference"] == "dist/smoke-1.0-py3-none-any.whl"
    assert record["runs"][0]["id"] == "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()


def test_an_answer_without_the_expected_text_is_a_red_record(product):
    # arrange
    _wheel(product)

    # act
    rc = wheeltest.check(wheel="dist", results="wheel-check", argv="smoke", expect="something else")

    # assert
    assert rc == 1
    assert json.loads((product / "build/test/wheel.json").read_text(encoding="utf-8"))["verdict"] == 1


def test_a_command_the_wheel_does_not_install_is_a_red_record(product):
    # arrange
    _wheel(product, script="other")

    # act
    rc = wheeltest.check(wheel="dist", results="wheel-check", argv="smoke --help")

    # assert
    record = json.loads((product / "build/test/wheel.json").read_text(encoding="utf-8"))
    assert rc == 1
    assert "no 'smoke'" in record["runs"][0]["problem"]


def _sound_checkout(at: Path) -> Path:
    """The same package at the same version, sound, as an importable directory: what a checkout's `src` holds once
    the wheel was built from it, its `egg-info` included."""
    for name, text in {"smoke/__init__.py": SOUND, "smoke/__main__.py": MAIN,
                       "smoke.egg-info/PKG-INFO": "Metadata-Version: 2.1\nName: smoke\nVersion: 1.0\n"}.items():
        (at / name).parent.mkdir(parents=True, exist_ok=True)
        (at / name).write_text(text, encoding="utf-8")
    return at


@pytest.mark.parametrize("egg_info", [True, False], ids=["egg-info", "no-egg-info"])
@pytest.mark.parametrize("way", ["PYTHONPATH", "user-site", "cwd"])
def test_a_broken_wheel_is_red_with_a_sound_checkout_in_reach(product, tmp_path, monkeypatch, way, egg_info):
    """si#1304: with the checkout on PYTHONPATH, the command imported it and the broken wheel was green."""
    # arrange
    _wheel(product, code=BROKEN)
    if way == "user-site":
        monkeypatch.setenv("PYTHONUSERBASE", str(tmp_path / "user"))
        checkout = _sound_checkout(Path(sysconfig.get_path("purelib", f"{os.name}_user",
                                                           {"userbase": str(tmp_path / "user")})))
    else:
        checkout = _sound_checkout(tmp_path / "checkout")
    if way == "PYTHONPATH":
        monkeypatch.setenv("PYTHONPATH", str(checkout))
    if way == "cwd":
        monkeypatch.chdir(checkout)
        for shadow in ("pip.py", "venv.py"):
            (checkout / shadow).write_text("", encoding="utf-8")
    if not egg_info:
        shutil.rmtree(checkout / "smoke.egg-info")

    # act: `python -m` puts the working directory on the path, which a console script does not
    rc = wheeltest.check(wheel="dist", results="wheel-check", argv="python -m smoke", expect="usage: smoke")

    # assert: red for the wheel's own reason, not because nothing was installed
    record = json.loads((product / "build/test/wheel.json").read_text(encoding="utf-8"))
    assert rc == 1 and record["verdict"] == 1
    assert "the wheel is broken" in record["runs"][0]["problem"]


@pytest.mark.parametrize("name", ["PYTHONPATH", "PYTHONHOME"])
def test_a_sound_wheel_is_installed_and_green_whatever_the_callers_python_variables_say(product, tmp_path,
                                                                                        monkeypatch, name):
    """si#1304: pip took the `egg-info` on PYTHONPATH for the installed package, installed nothing and exited 0;
    under a foreign PYTHONHOME no interpreter starts at all."""
    # arrange
    _wheel(product)
    monkeypatch.setenv(name, str(_sound_checkout(tmp_path / "checkout")))

    # act
    rc = wheeltest.check(wheel="dist", results="wheel-check", argv="smoke", expect="usage: smoke")

    # assert
    record = json.loads((product / "build/test/wheel.json").read_text(encoding="utf-8"))
    assert rc == 0, record["runs"][0]["problem"]


@pytest.mark.parametrize("name, value", [("PIP_DRY_RUN", "1"), ("PIP_TARGET", "elsewhere")])
def test_a_wheel_pip_did_not_put_into_the_venv_is_red_even_if_the_command_answers(product, tmp_path, monkeypatch,
                                                                                  name, value):
    """Review of si#1304: pip exits 0 having installed nothing there, and a command that never touches the package
    was green about it."""
    # arrange
    _wheel(product)
    monkeypatch.setenv(name, value if value == "1" else str(tmp_path / value))

    # act
    rc = wheeltest.check(wheel="dist", results="wheel-check", argv="python --version", expect="Python")

    # assert
    record = json.loads((product / "build/test/wheel.json").read_text(encoding="utf-8"))
    assert rc == 1 and record["verdict"] == 1
    assert "pip put it elsewhere or nowhere" in record["runs"][0]["problem"]


def test_another_wheels_bytes_in_the_venv_are_red(product):
    # arrange: what pip recorded is another file's digest
    path = _wheel(product)
    (product / "work").mkdir()

    # act
    verdict, why = wheeltest._run(product / "work", path, "sha256:" + "0" * 64, ["smoke"], "")

    # assert
    assert verdict == 1 and "pip put it elsewhere or nowhere" in why


@pytest.mark.parametrize("hashed, name, expected", [
    ("a", "other.whl", True), ("b", "my wheel.whl", False), (None, "my wheel.whl", True), (None, "other.whl", False)])
def test_what_pip_recorded_decides_by_the_hash_and_without_one_by_the_file(tmp_path, hashed, name, expected):
    """pip before 23.1 records no hash (measured: 23.0.1 and 22.3), and a sound wheel must be green there too."""
    # arrange
    info = tmp_path / "lib" / "smoke-1.0.dist-info"
    info.mkdir(parents=True)
    (info / "direct_url.json").write_text(json.dumps({
        "url": (tmp_path / name).as_uri(),
        "archive_info": {"hashes": {"sha256": hashed * 64}} if hashed else {}}), encoding="utf-8")

    # act / assert
    assert wheeltest._installed(tmp_path, tmp_path / "my wheel.whl", "sha256:" + "a" * 64) is expected


@pytest.mark.parametrize("word", ["/bin/echo", "../../../../../../../../bin/echo", "./smoke"])
def test_a_command_named_by_a_path_is_refused_before_anything_is_installed(product, monkeypatch, capsys, word):
    # arrange: an absolute path or `../` leaves the venv, and what ran was not the wheel's
    _wheel(product)
    monkeypatch.setattr(wheeltest, "_run", lambda *a: pytest.fail("installed"))

    # act
    rc = wheeltest.check(wheel="dist", results="wheel-check", argv=f"{word} usage: smoke", expect="usage: smoke")

    # assert
    assert rc == 1 and not (product / "build/test/wheel.json").exists()
    assert "is a path" in _said(capsys)


def test_a_command_that_fails_is_told_it_ran_in_an_empty_directory(product):
    # arrange
    _wheel(product, code=BROKEN)

    # act
    wheeltest.check(wheel="dist", results="wheel-check", argv="smoke tests/data.yaml")

    # assert
    record = json.loads((product / "build/test/wheel.json").read_text(encoding="utf-8"))
    assert "in an empty directory by design" in record["runs"][0]["problem"]


# --- release:image's record ---------------------------------------------------------------------------------------


def test_a_real_push_records_the_reference_and_digest(tmp_path):
    # arrange
    out = tmp_path / "image.json"

    # act
    rc = image._recorded(out, "ghcr.io/o/app:v1.2.3", "sha256:" + "c" * 64, rehearsal=False)

    # assert
    assert rc == 0
    assert json.loads(out.read_text(encoding="utf-8")) == {
        "reference": "ghcr.io/o/app:v1.2.3", "digest": "sha256:" + "c" * 64, "rehearsal": False}


def test_a_real_push_without_a_digest_read_back_writes_no_record_and_is_red(tmp_path):
    # arrange
    out = tmp_path / "image.json"

    # act
    rc = image._recorded(out, "ghcr.io/o/app:v1.2.3", "", rehearsal=False)

    # assert
    assert rc == 1
    assert not out.exists()


def test_a_rehearsal_records_that_it_is_one(tmp_path):
    # arrange
    out = tmp_path / "image.json"

    # act
    rc = image._recorded(out, "ghcr.io/o/app:v1.2.3", "", rehearsal=True)

    # assert
    assert rc == 0
    assert json.loads(out.read_text(encoding="utf-8"))["rehearsal"] is True


# --- release:pin-pr -----------------------------------------------------------------------------------------------

REF = "ghcr.io/o/app:v1.2.3"
DIGEST = "sha256:" + "d" * 64


def _git(cwd: Path, *args: str) -> str:
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=cwd, check=True,
                          capture_output=True, text=True).stdout


@pytest.fixture
def checkout(product, tmp_path_factory, monkeypatch):
    """`product` as a clone of a bare origin whose main pins `old` in pin.txt, and a GitHub stand-in."""
    origin = tmp_path_factory.mktemp("origin")
    _git(origin, "init", "--bare", "-b", "main")
    _git(product, "init", "-b", "main")
    (product / "pin.txt").write_text("old\n", encoding="utf-8")
    (product / ".gitignore").write_text("build/\napp.yaml\n", encoding="utf-8")
    _git(product, "add", "pin.txt", ".gitignore")
    _git(product, "commit", "-m", "pin old")
    _git(product, "remote", "add", "origin", str(origin))
    _git(product, "push", "origin", "main")
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    calls: dict[str, list] = {"dispatched": [], "opened": []}
    pull = SimpleNamespace(html_url="https://github.com/o/app/pull/7")
    repo = SimpleNamespace(
        full_name="o/app",
        get_workflow=lambda name: SimpleNamespace(
            create_dispatch=lambda ref: calls["dispatched"].append((name, ref)) or True),
        get_pulls=lambda **kwargs: [],
        create_pull=lambda **kwargs: calls["opened"].append(kwargs) or pull)
    monkeypatch.setattr(changepr.github, "repository", lambda origin_url="": repo)
    return SimpleNamespace(root=product, origin=origin, calls=calls)


def _pushed_record(root: Path, rehearsal: bool = False) -> None:
    path = root / "build/release/image.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"reference": REF, "digest": "" if rehearsal else DIGEST, "rehearsal": rehearsal}),
                    encoding="utf-8")


#: The product's repin command: writes the reference into pin.txt.
REPIN = ["sh", "-c", 'printf "%s\\n" "$1" > pin.txt', "repin"]


def test_pin_pr_moves_the_pin_on_its_branch_dispatches_ci_and_opens_the_pull_request(checkout):
    # arrange
    _pushed_record(checkout.root)

    # act
    rc = pinpr.open_pr(record="pushed", repin=REPIN, tag="v1.2.3")

    # assert
    branch = "pin/app-v1.2.3"
    assert rc == 0
    assert _git(checkout.origin, "show", f"{branch}:pin.txt") == f"{REF}\n"
    assert DIGEST in _git(checkout.origin, "log", "-1", "--format=%B", branch)
    assert checkout.calls["dispatched"] == [("ci.yml", branch)]
    assert [(c["base"], c["head"]) for c in checkout.calls["opened"]] == [("main", branch)]
    assert _git(checkout.root, "rev-parse", "--abbrev-ref", "HEAD").strip() == "main"


def test_pin_pr_on_what_main_already_pins_opens_nothing(checkout, capsys):
    # arrange
    (checkout.root / "pin.txt").write_text(f"{REF}\n", encoding="utf-8")
    _git(checkout.root, "commit", "-am", "pinned")
    _git(checkout.root, "push", "origin", "main")
    _pushed_record(checkout.root)

    # act
    rc = pinpr.open_pr(record="pushed", repin=REPIN, tag="v1.2.3")

    # assert: "nothing to do" is green and says so
    assert rc == 0
    assert "already pins" in _said(capsys)
    assert checkout.calls == {"dispatched": [], "opened": []}
    assert "pin/app-v1.2.3" not in _git(checkout.origin, "branch", "--list")


def test_pin_pr_refuses_the_record_of_a_rehearsal_on_a_real_run(checkout, capsys):
    # arrange
    _pushed_record(checkout.root, rehearsal=True)

    # act
    rc = pinpr.open_pr(record="pushed", repin=REPIN, tag="v1.2.3")

    # assert
    assert rc == 1
    assert "record of a rehearsal" in _said(capsys)
    assert checkout.calls == {"dispatched": [], "opened": []}


def test_pin_pr_on_a_rehearsal_changes_nothing(checkout, capsys):
    # arrange
    _pushed_record(checkout.root, rehearsal=True)

    # act
    rc = pinpr.open_pr(record="pushed", repin=REPIN, tag="v1.2.3", dry_run=True)

    # assert
    assert rc == 0
    assert "nothing was changed" in _said(capsys)
    assert checkout.calls == {"dispatched": [], "opened": []}


def test_pin_pr_whose_repin_command_fails_pushes_nothing(checkout, capsys):
    # arrange
    _pushed_record(checkout.root)

    # act
    rc = pinpr.open_pr(record="pushed", repin=["sh", "-c", "exit 2"], tag="v1.2.3")

    # assert
    assert rc == 1
    assert "failed (rc 2" in _said(capsys)
    assert "pin/app-v1.2.3" not in _git(checkout.origin, "branch", "--list")


@pytest.mark.parametrize("tag", ["main", "1.2.3", "v01.2.3"])
def test_pin_pr_refuses_a_tag_that_is_no_release(checkout, capsys, tag):
    # arrange
    _pushed_record(checkout.root)

    # act
    rc = pinpr.open_pr(record="pushed", repin=REPIN, tag=tag)

    # assert
    assert rc == 1
    assert "is not a release tag" in _said(capsys)
