"""`requirements.lock` (si#1403): what `support launchers` writes, and when it says that it does not fit. A real pip resolves against a
small index on this machine. AAA throughout."""
from __future__ import annotations

import hashlib
import re
import subprocess
import sys
import tomllib

import pytest

import wheelindex
from conftest import ROOT
from simplon.manifest import context
from simplon.tasks import launchers, pythonlock

BLOCK = "src/python/orchestrator"
TYPED = "./democtl.sh support launchers"


@pytest.fixture
def index(monkeypatch):
    with wheelindex.serving() as served:
        monkeypatch.setenv("PIP_INDEX_URL", served.url)
        monkeypatch.setenv("PIP_NO_CACHE_DIR", "1")
        monkeypatch.setenv("PIP_RETRIES", "0")
        yield served


@pytest.fixture
def few(monkeypatch):
    """Two targets instead of thirty: a pip runs for each."""
    monkeypatch.setattr(pythonlock, "PLATFORMS", (pythonlock.PLATFORMS[0], pythonlock.PLATFORMS[4]))
    monkeypatch.setattr(pythonlock, "PYTHONS", ("3.11", "3.14"))


@pytest.fixture
def product(tmp_path):
    (tmp_path / BLOCK).mkdir(parents=True)
    _ask(tmp_path, "aa==1.0\n")
    return tmp_path


def _ask(root, text):
    (root / BLOCK / "requirements.txt").write_text(text, encoding="utf-8")


def _run(root, check=False):
    return pythonlock.bring_up_to_date("democtl", root, BLOCK, check=check, typed=TYPED)


def _said(capsys):
    said = capsys.readouterr()
    return said.out + said.err


def _lock(root):
    return (root / BLOCK / "requirements.lock").read_text(encoding="utf-8")


# --- what it holds ----------------------------------------------------------------------------------------------


def test_every_package_stands_there_with_every_wheel_and_where_it_is_for(index, few, product):
    # arrange: one that only Windows needs, one that only an old Python needs, and two wheels of one version
    sums = [index.add("aa", "1.0", needs=('Win_Only; platform_system == "Windows"', 'old; python_version < "3.12"', "bb")),
            index.add("Win_Only", "2.0"), index.add("old", "3.0"), index.add("bb", "4.0", tag="cp311-cp311-win_amd64"),
            index.add("bb", "4.0"), index.add("bb", "3.0")]

    # act
    rc = _run(product)

    # assert: the markers are those of the targets and not of this machine, and the older bb is nowhere
    text = _lock(product)
    assert rc == 0
    assert 'win-only==2.0 ; sys_platform == "win32" \\\n' in text and 'old==3.0 ; python_version == "3.11" \\\n' in text
    assert "aa==1.0 \\\n" in text and "bb==4.0 \\\n" in text
    assert set(re.findall(r"--hash=sha256:(\w+)", text)) == set(sums[:5])
    assert "\n--require-hashes\n--only-binary :all:\n" in text


def test_a_platform_without_a_wheel_is_named_and_the_rest_goes_on(index, few, product, capsys):
    # arrange
    index.add("aa", "1.0", tag="cp311-cp311-win_amd64")

    # act
    rc = _run(product)

    # assert
    assert rc == 0 and "aa==1.0 \\\n" in _lock(product)
    assert "# not for linux x86_64 with python 3.11: No matching distribution found for aa==1.0" in _lock(product)
    assert "is not for linux x86_64 with python 3.14" in _said(capsys)


def test_includes_and_a_tree_of_the_checkout_are_read_in(index, few, product):
    # arrange: the tree is this checkout's own build backend, so that nothing is loaded to read it
    (product / "pyproject.toml").write_text(
        '[build-system]\nrequires = ["tool"]\nbuild-backend = "backend"\nbackend-path = ["."]\n', encoding="utf-8")
    (product / "backend.py").write_text(
        "import pathlib\n"
        "def prepare_metadata_for_build_editable(to, settings=None):\n"
        "    info = pathlib.Path(to, 'mine-1.0.dist-info'); info.mkdir()\n"
        "    (info / 'METADATA').write_text('Metadata-Version: 2.1\\nName: mine\\nVersion: 1.0\\nProvides-Extra: x\\n'\n"
        "                                   'Requires-Dist: aa\\nRequires-Dist: extra; extra == \"x\"\\n')\n"
        "    return info.name\n"
        "def build_editable(*a, **k): raise SystemExit(1)\n", encoding="utf-8")
    _ask(product, "-e .[x]\n-r more.txt\nlibs/own\n")
    (product / "libs/own").mkdir(parents=True)
    for name in ("pyproject.toml", "backend.py"):
        text = (product / name).read_text(encoding="utf-8")
        (product / "libs/own" / name).write_text(text.replace("mine", "own").replace("build_editable", "build_wheel")
                                                 .replace("Requires-Dist: aa", "Requires-Dist: dd"), encoding="utf-8")
    (product / BLOCK / "more.txt").write_text("cc  # a comment\n", encoding="utf-8")
    for name in ("aa", "extra", "tool", "cc", "dd"):
        index.add(name, "1.0")

    # act
    rc = _run(product)

    # assert: what the tree needs to run, by its extra and to be built, and not the tree
    assert rc == 0
    assert re.findall(r"^(\w+)==", _lock(product), re.M) == ["aa", "cc", "dd", "extra", "tool"]
    assert re.findall(r"^# read \w+ (.*)$", _lock(product), re.M) == [
        "requirements.txt", "../../../pyproject.toml", "more.txt", "../../../libs/own/pyproject.toml"]


# --- when it is written -----------------------------------------------------------------------------------------


def test_one_that_fits_is_left_alone_without_the_network(index, few, product):
    # arrange: a newer bb came out since
    index.add("aa", "1.0", needs=("bb",))
    index.add("bb", "1.0")
    _run(product)
    before = _lock(product)
    index.add("bb", "2.0")
    _ask(product, "# a comment\r\n\r\naa==1.0  \r\n")
    index.asked.clear()

    # act
    codes = [_run(product), _run(product, check=True)]

    # assert
    assert codes == [0, 0] and _lock(product) == before and index.asked == []


@pytest.mark.parametrize("change", ["the pin", "the lock", "the Pythons"])
def test_one_that_does_not_fit_is_red_and_then_written_again(index, few, product, change, monkeypatch, capsys):
    # arrange
    index.add("aa", "1.0")
    index.add("aa", "2.0")
    _run(product)
    lock = product / BLOCK / "requirements.lock"
    if change == "the pin":
        _ask(product, "aa==2.0\n")
    elif change == "the lock":
        lock.write_text(_lock(product).replace("aa==1.0", "aa==2.0"), encoding="utf-8")
    else:
        monkeypatch.setattr(pythonlock, "PYTHONS", ("3.11", "3.13", "3.14"))
    changed = lock.read_bytes()
    capsys.readouterr()

    # act
    red, untouched = _run(product, check=True), lock.read_bytes() == changed
    said = _said(capsys)
    written, green = _run(product), _run(product, check=True)

    # assert
    assert (red, untouched, written, green) == (1, True, 0, 0)
    assert f"write it again with `{TYPED}`" in said
    assert ("aa==2.0" in _lock(product)) is (change == "the pin")


def test_a_product_without_one_passes_the_check_and_is_told(product, capsys):
    # act
    rc = _run(product, check=True)

    # assert
    assert rc == 0 and "by version and not by checksum" in _said(capsys)
    assert not (product / BLOCK / "requirements.lock").exists()


# --- when it cannot be written ----------------------------------------------------------------------------------


@pytest.mark.parametrize("there", [False, True])
@pytest.mark.parametrize("line", ["git+https://example.org/x.git@abc", "aa @ https://example.org/aa-1.0.whl", "-e ./gone",
                                  "--no-binary aa", "-c https://example.org/c.txt", "-c gone.txt", "libs/gone"])
def test_what_has_no_checksum_leaves_a_product_as_it_was(index, few, product, line, there, capsys):
    # arrange
    if there:
        (product / BLOCK / "requirements.lock").write_text("old\n", encoding="utf-8")
    _ask(product, f"{line}\n")

    # act
    rc = _run(product)

    # assert: no lock is a warning; one that no longer fits is red, with the way out
    said = _said(capsys)
    assert rc == int(there) and (line in said)
    assert (f"delete {BLOCK}/requirements.lock" in said) is there
    assert (product / BLOCK / "requirements.lock").exists() is there


@pytest.mark.parametrize(("line", "shown"), [
    ("aa @ https://bot:s3cret@example.org/aa-1.0.whl", "`aa @ https://example.org/aa-1.0.whl`"),
    ("aa @ https://s3cret@example.org/aa-1.0.whl", "`aa @ https://example.org/aa-1.0.whl`"),
    ("aa @ https://bot:s3/cret@example.org/aa-1.0.whl", "`aa @ https://example.org/aa-1.0.whl`"),
    ("aa @ https://bot:s3@cret@example.org/aa-1.0.whl", "`aa @ https://example.org/aa-1.0.whl`"),
    ("aa @ https://example.org/aa-1.0.whl?a=b&token=s3cret", "`aa @ https://example.org/aa-1.0.whl?...`"),
    ("git+https://bot:s3cret@example.org/x.git@v1", "`git+https://example.org/x.git@v1`"),
    ("-e git+https://bot:s3cret@example.org/x.git@v1#egg=x", "`-e git+https://example.org/x.git@v1#egg=x`"),
    ("-r https://bot:s3cret@example.org/r.txt", "`-r https://example.org/r.txt`"),
    ("-c https://bot:s3cret@example.org:8443/c.txt", "`-c https://example.org:8443/c.txt`"),
    ("--find-links https://example.org/l?sig=s3cret", "`--find-links https://example.org/l?...`"),
    ("--index-url https://bot:s3cret@example.org/simple", "`--index-url https://example.org/simple`"),
    ("--extra-index-url=https://s3cret@example.org/simple", "`--extra-index-url=https://example.org/simple`"),
    ("-i https://example.org/simple?key=s3cret", "`-i https://example.org/simple?...`")])
def test_a_message_shows_an_address_without_its_login(product, line, shown, capsys):
    # arrange
    _ask(product, f"{line}\n")

    # act
    rc = _run(product)

    # assert
    said = _said(capsys)
    assert rc == 0 and shown in said, said
    assert "s3" not in said and "cret" not in said and "bot" not in said
    assert not (product / BLOCK / "requirements.lock").exists()


def test_what_pip_says_is_shown_without_a_login(index, few, product, monkeypatch, capsys):
    # arrange: pip hides a password itself, and not a login that is one word
    index.add("aa", "1.0")
    monkeypatch.setenv("PIP_INDEX_URL", index.url.replace("//", "//s3cret@").replace("/simple", "/nowhere?key=s3cret"))
    index.down = True

    # act
    rc = _run(product)

    # assert
    said = _said(capsys)
    assert rc == 1 and "is not written" in said and "s3cret" not in said, said


def test_an_index_whose_login_is_named_and_not_written_is_locked(index, few, product, monkeypatch):
    # arrange: pip fills such a name in from the environment
    index.add("aa", "1.0")
    monkeypatch.setenv("MY_TOKEN", "s3cret")
    line = f"--index-url {index.url.replace('//', '//bot:${MY_TOKEN}@')}"
    _ask(product, f"{line}\naa==1.0\n")

    # act
    rc = _run(product)

    # assert
    assert rc == 0 and f"\n{line}\n" in _lock(product) and "s3cret" not in _lock(product)


@pytest.mark.parametrize("there", [False, True])
@pytest.mark.parametrize(("line", "page"), [("nowhere==1.0", b""), ("aa==1.0", b'<a href="/forgot">Please sign in</a>'),
                                            ("cc", b"")])
def test_a_name_no_index_lists_a_file_of_is_a_question_without_an_answer(index, few, product, line, page, there, capsys):
    # arrange: the last one is a dependency of the newer cc, and pip would take the older one instead
    index.add("aa", "1.0")
    index.add("cc", "1.0")
    index.add("cc", "2.0", needs=("nowhere",))
    if page:
        index.pages["aa"] = page
    if there:
        (product / BLOCK / "requirements.lock").write_text("old\n", encoding="utf-8")
    _ask(product, f"{line}\n")

    # act
    rc = _run(product)

    # assert
    said = _said(capsys)
    assert rc == 1 and f"no index lists a file of {'aa' if page else 'nowhere'}" in said and "delete" not in said
    assert (product / BLOCK / "requirements.lock").exists() is there


def test_two_indexes_with_different_sums_for_one_file_give_no_lock(index, few, product, capsys):
    # arrange
    index.add("aa", "1.0")
    with wheelindex.serving() as other:
        other.add("aa", "1.0", "HERE = 'other'\n")
        _ask(product, f"--extra-index-url {other.url}\naa==1.0\n")

        # act
        rc = _run(product)

    # assert
    assert rc == 0 and "aa-1.0-py3-none-any.whl with different sha256" in _said(capsys)
    assert not (product / BLOCK / "requirements.lock").exists()


def test_a_pip_that_keeps_the_markers_of_this_machine_gives_no_lock(index, few, product, monkeypatch, capsys):
    # arrange
    index.add("aa", "1.0")
    own = "markers.default_environment = lambda: {**real(), **target}\n"
    assert own in pythonlock._RESOLVE
    monkeypatch.setattr(pythonlock, "_RESOLVE", pythonlock._RESOLVE.replace(own, ""))

    # act
    rc = _run(product)

    # assert
    assert rc == 1 and "reads the markers of this machine" in _said(capsys)
    assert not (product / BLOCK / "requirements.lock").exists()


def test_a_refusal_of_pip_without_a_reason_is_no_answer(index, few, product, monkeypatch, capsys):
    # arrange
    monkeypatch.setattr(pythonlock, "_pip", lambda *_: (1, "conflicting dependencies", {
        "wheels": [], "unread": [], "unlisted": []}))

    # act / assert
    assert _run(product) == 1 and "pip failed (exit code 1)" in _said(capsys)


@pytest.mark.parametrize("gone", ["more.txt", "less.txt"])
def test_an_included_file_that_is_gone_is_named_by_the_check(index, few, product, gone, capsys):
    # arrange
    index.add("aa", "1.0")
    _ask(product, "aa==1.0\n-r more.txt\n-c less.txt\n")
    for name in ("more.txt", "less.txt"):
        (product / BLOCK / name).write_text("aa==1.0\n", encoding="utf-8")
    assert _run(product) == 0
    (product / BLOCK / gone).unlink()
    capsys.readouterr()

    # act
    rc = _run(product, check=True)

    # assert
    assert rc == 1 and f"{gone} does not exist" in _said(capsys)


@pytest.mark.parametrize("how", ["down", "no pip", "no sums"])
def test_no_answer_is_never_taken_for_no_wheel(index, few, product, how, monkeypatch, capsys):
    # arrange: pip itself says "No matching distribution found" for a server that is down
    index.add("aa", "1.0")
    if how == "down":
        index.down = True
    elif how == "no pip":
        monkeypatch.setattr(pythonlock, "_RESOLVE", "from pip._internal import a_name_that_moved")
    else:
        index.sums = False

    # act
    rc = _run(product)

    # assert
    said = _said(capsys)
    assert rc == (0 if how == "no sums" else 1) and not (product / BLOCK / "requirements.lock").exists()
    assert {"down": "503", "no pip": "a_name_that_moved", "no sums": "gives no sha256"}[how] in said


# --- markers ----------------------------------------------------------------------------------------------------


def test_a_marker_is_true_exactly_where_it_was_asked_for():
    # arrange: every target but one, and what each of a few packages is for
    from pip._vendor.packaging.markers import Marker
    everywhere = {(platform, python) for platform in pythonlock.PLATFORMS for python in pythonlock.PYTHONS}
    covered = everywhere - {(pythonlock.PLATFORMS[5], "3.11")}
    wanted = [{t for t in covered if t[0].sys_platform == "win32"}, {t for t in covered if t[1] == "3.11"},
              {t for t in covered if (t[0].sys_platform, t[0].machine) != ("darwin", "x86_64")},
              {t for t in covered if t[1] == "3.12" or t[0].machine == "aarch64"}, {next(iter(covered))}]

    for where in wanted:
        # act
        said = Marker(pythonlock.marker(where, covered))

        # assert
        assert {t for t in covered if said.evaluate({"sys_platform": t[0].sys_platform, "platform_machine": t[0].machine,
                                                     "python_version": t[1]})} == where
    assert pythonlock.marker(set(covered), covered) == ""


# --- the kernel's own, and the launcher's reading of it -----------------------------------------------------------


def test_the_kernels_own_lock_fits_and_starts_at_the_oldest_python_it_takes():
    # act / assert
    assert pythonlock.fits("simplon", ROOT, ROOT / BLOCK)
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    assert project["requires-python"] == f">={pythonlock.PYTHONS[0]}"


def test_support_launchers_writes_and_checks_it(monkeypatch, tmp_path):
    # arrange
    from simplon.cli import bootstrap
    assert bootstrap.main(["init", "democtl", "--dir", str(tmp_path)]) == 0
    monkeypatch.setattr(context, "_current", context.ProductContext("democtl", tmp_path, tmp_path / "democtl.yaml"))
    asked = []
    monkeypatch.setattr(pythonlock, "bring_up_to_date", lambda *a, check, typed: asked.append((a, check, typed)) or 3)

    # act
    codes = [launchers.generate(), launchers.generate(check=True)]

    # assert
    assert codes == [3, 3]
    assert asked == [(("democtl", tmp_path, BLOCK), False, TYPED), (("democtl", tmp_path, BLOCK), True, TYPED)]


def test_the_launcher_computes_the_same_digest(tmp_path):
    # arrange
    (tmp_path / "requirements.txt").write_bytes("# c\r\n\r\n  aa==1.0 # ü\r\n#x\r\nbb\r\n".encode())
    own = pythonlock.digest(tmp_path / "requirements.txt")
    lock = tmp_path / "requirements.lock"

    # act: a lock with that digest gets as far as pip, one with another does not
    codes = []
    for named in (own, hashlib.sha256(b"").hexdigest()):
        lock.write_text(f"# read {named} requirements.txt\n", encoding="utf-8")
        codes.append(subprocess.run([sys.executable, "-I", "-c", launchers.LOCKED, "pass", "democtl",
                                     str(tmp_path / "requirements.txt"), str(lock), "", str(tmp_path), sys.executable, "-c", "pass"],
                                    capture_output=True, timeout=60).returncode)

    # assert
    assert codes == [launchers.HASHED, 1]
