"""An image that starts products (si#1461): what is refused of the tar it gives back, and each way a run can fail in docker's own
words. The real run is `test_startimage_e2e.py`. AAA throughout."""
import base64
import io
import os
import tarfile

import pytest

from simplon.adapters import hostpath, startimage
from simplon.kernel import limits
from simplon.manifest.startchoices import StartRefused
from test_modelstart import client  # noqa: F401 - a docker that is a script

MODEL = "src/firn/delivery/ledger.firn"


def _tar(*entries, model: bool = True) -> bytes:
    """A tar of (path, bytes or a change to the entry)."""
    packed = io.BytesIO()
    with tarfile.open(fileobj=packed, mode="w") as tar:
        for path, what in [*([(MODEL, b"package x\n")] if model else []), *entries]:
            entry = tarfile.TarInfo(path)
            data = what if isinstance(what, bytes) else b""
            if callable(what):
                what(entry)
            entry.size = len(data)
            tar.addfile(entry, io.BytesIO(data))
    return packed.getvalue()


def _a(**fields):
    def change(entry: tarfile.TarInfo) -> None:
        for name, value in fields.items():
            setattr(entry, name, value)
    return change


def test_plain_files_and_folders_come_through_by_their_path():
    # act
    files = startimage.checked(_tar(("./", _a(type=tarfile.DIRTYPE)), ("./src/", _a(type=tarfile.DIRTYPE)), ("./src/a b/ü.txt", "ü\n".encode()),
                                    ("./.github/", _a(type=tarfile.DIRTYPE)), ("./.gitignore", b"/x/\n"),
                                    ("src/python/backend/requirements.txt", b"")), "ledger")

    # assert
    assert files == {MODEL: b"package x\n", "src/a b/ü.txt": "ü\n".encode(), ".gitignore": b"/x/\n",
                     "src/python/backend/requirements.txt": b""}


@pytest.mark.parametrize("entry, says", [
    (("link", _a(type=tarfile.SYMTYPE, linkname="/etc/passwd")), "'link' is neither a file nor a folder"),
    (("hard", _a(type=tarfile.LNKTYPE, linkname=MODEL)), "'hard' is neither a file nor a folder"),
    (("dev", _a(type=tarfile.CHRTYPE)), "'dev' is neither a file nor a folder"),
    (("../out.txt", b""), "'../out.txt' is no path inside the product"),
    (("a/../../out.txt", b""), "is no path inside the product"),
    (("/etc/out.txt", b""), "'/etc/out.txt' is no path inside the product"),
    (("..\\out.txt", b""), "is no path inside the product"),
    (("C:out.txt", b""), "'C:out.txt' is no path inside the product"),
    (("a\x1b[2J", b""), "is no path inside the product"),
    ((".git/hooks/pre-commit", b""), "'.git/hooks/pre-commit' belongs to git"),
    (("src/.GIT/config", b""), "belongs to git"),
    (("ledger.sh", b""), "'ledger.sh' is a file simplon writes itself"),
    (("Ledger.CMD", b""), "is a file simplon writes itself"),
    (("ledger.yaml", b""), "is a file simplon writes itself"),
    (("src/python/orchestrator/requirements.lock", b""), "is a file simplon writes itself"),
    ((".github/workflows/ci.yml", b""), "is a file simplon writes itself"),
    (("deploy/completions/ledger.bash", b""), "is a file simplon writes itself"),
    ((".claude/settings.json", b"{}"), "is a file simplon writes itself"),
    (("run.py", _a(mode=0o755)), "'run.py' is executable"),
    (("logo.png", b"\x89PNG\xff"), "'logo.png' is no UTF-8 text"),
    ((MODEL, b""), f"'{MODEL}' is there twice"),
    (("SRC/a.txt", b""), "'SRC' and 'src' are one name on macOS and Windows"),
    (("src/firn/delivery/Ledger.firn", b""), "are one name on macOS and Windows"),
    (("src/firn", b""), "'src/firn' is a file and a folder"),
])
def test_what_no_product_may_begin_with_is_refused_by_its_name(entry, says):
    with pytest.raises(StartRefused) as refused:
        startimage.checked(_tar(entry), "ledger")
    assert says in str(refused.value)


def test_a_product_without_a_delivery_model_is_refused():
    with pytest.raises(StartRefused, match="has no delivery model below src/firn/delivery/"):
        startimage.checked(_tar(("README.md", b""), model=False), "ledger")
    with pytest.raises(StartRefused, match="has no delivery model"):
        startimage.checked(_tar(model=False), "ledger")


def test_too_many_files_and_too_many_bytes_are_refused(monkeypatch):
    # arrange
    monkeypatch.setattr(startimage, "MOST_FILES", 3)
    monkeypatch.setattr(startimage, "MOST_BYTES", 100)

    # act / assert: what is just allowed goes through
    assert len(startimage.checked(_tar(("a", b""), ("b", b"")), "ledger")) == 3
    with pytest.raises(StartRefused, match="more than 3 files"):
        startimage.checked(_tar(("a", b""), ("b", b""), ("c", b"")), "ledger")
    with pytest.raises(StartRefused, match="more than 3 files or"):
        startimage.checked(_tar(("a", b"x" * 101)), "ledger")


@pytest.mark.parametrize("data", [b"", b"no tar at all", _tar()[:700]])
def test_what_is_no_tar_is_refused(data):
    with pytest.raises(StartRefused, match="what the image made cannot be a product"):
        startimage.checked(data, "ledger")


# ---- docker --------------------------------------------------------------------------------------------


def test_an_image_that_is_here_is_not_loaded(client):
    # act
    startimage.get_ready("starter:1")

    # assert
    assert client.lines("image") == ["image inspect starter:1"] and client.lines("pull") == []


def test_an_image_that_is_not_here_is_loaded_and_that_is_said(client, capsys):
    # arrange
    client.says("image", "exit 1")

    # act
    startimage.get_ready("ghcr.io/acme/starter:1")

    # assert
    assert client.lines("pull") == ["pull --quiet ghcr.io/acme/starter:1"]
    assert "simplon: loading ghcr.io/acme/starter:1" in capsys.readouterr().err


@pytest.mark.parametrize("words, says", [
    ("Error response from daemon: error from registry: unauthorized", r"ghcr.io refused the pull of ghcr.io/acme/starter:1 .*docker login"),
    ("dial tcp: lookup ghcr.io: no such host", "could not be loaded. docker says: dial tcp: lookup ghcr.io: no such host"),
])
def test_an_image_that_cannot_be_loaded_names_the_way_out(client, monkeypatch, tmp_path, words, says):
    # arrange
    monkeypatch.setenv("DOCKER_CONFIG", str(tmp_path))
    client.says("image", "exit 1")
    client.says("pull", f"echo '{words}' >&2; exit 1")

    # act / assert
    with pytest.raises(StartRefused, match=f"(?s){says}"):
        startimage.get_ready("ghcr.io/acme/starter:1")


def test_a_docker_that_does_not_answer_is_named_in_its_own_words(client):
    # arrange
    client.says("version", "echo 'permission denied while trying to connect' >&2; exit 1")

    # act / assert
    with pytest.raises(StartRefused, match="docker does not answer.*permission denied while trying to connect"):
        startimage.get_ready("starter:1")


@pytest.mark.parametrize("inside, says", [(False, "Install docker, or Colima on macOS"), (True, "needs Python 3.11 or newer on this machine")])
def test_without_docker_the_way_out_depends_on_where_simplon_runs(monkeypatch, tmp_path, inside, says):
    # arrange
    monkeypatch.setenv("PATH", str(tmp_path))
    monkeypatch.setattr(hostpath, "in_a_container", lambda: inside)

    # act / assert
    with pytest.raises(StartRefused, match=f"docker is missing.*{says}"):
        startimage.get_ready("starter:1")


def test_the_container_sees_nothing_of_this_machine(client):
    # arrange
    client.says("run", f"printf %s {base64.b64encode(_tar()).decode()}")

    # act
    files = startimage.product("starter:1", "package answers\n", "ledger")

    # assert: the answers are the one thing handed in
    line, = client.lines("run")
    assert files == {MODEL: b"package x\n"}
    assert line.startswith("run --rm -i --pull never --network none --read-only --cap-drop ALL --tmpfs /tmp ")
    assert " -v " not in line and " -e " not in line and "--mount" not in line and "--privileged" not in line
    with tarfile.open(fileobj=io.BytesIO(base64.b64decode((client.home / "stdin").read_text()))) as tar:
        assert [each.name for each in tar] == ["answers.firn"]


@pytest.mark.parametrize("script, says", [
    ("exit 97", "starter:1 cannot start a product: it has no /opt/start/choices.json"),
    ("echo 'exec: \"/bin/sh\": not found' >&2; exit 127", "starter:1 cannot start a product"),
    ("echo 'No such image' >&2; exit 125", r"the container ended with exit code 125 \(starter:1\):\nNo such image"),
    ("printf %s /w==", "are not UTF-8"),
    (f"head -c {64 * 1024 + 1} /dev/zero | base64", "longer than 64 KB"),
])
def test_choices_that_cannot_be_had_are_refused(client, script, says):
    # arrange
    client.says("run", script)

    # act / assert
    with pytest.raises(StartRefused, match=says):
        startimage.choices("starter:1")


@pytest.mark.parametrize("script, says", [
    ("echo 'error[E025]: a name has one hyphen' >&2; exit 101",
     r"^starter:1 does not take these answers:\nerror\[E025\]: a name has one hyphen$"),
    ("echo boom >&2; exit 103", r"firn ended with exit code 3 \(starter:1\):\nboom"),
    ("exit 98", "the container ended with exit code 98"),
    ("exit 96", "is larger than 20 MB"),
    ("exit 0", "what the image made cannot be a product"),
])
def test_a_run_that_fails_says_what_ended_it(client, script, says):
    # arrange
    client.says("run", script)

    # act / assert
    with pytest.raises(StartRefused, match=says):
        startimage.product("starter:1", "", "ledger")


@pytest.mark.skipif(os.name != "posix", reason="the staged docker is a shell script")
def test_a_run_that_hangs_is_stopped_and_its_container_removed(client, monkeypatch):
    # arrange
    monkeypatch.setattr(limits, "FIRN_START", 0.5)
    client.says("run", "sleep 30")

    # act / assert
    with pytest.raises(StartRefused, match="gave no answer after 0.5 s and was stopped"):
        startimage.product("starter:1", "", "ledger")
    assert client.lines("rm")[0].startswith("rm -f simplon-init-")


def test_a_warning_of_firn_is_shown_and_a_remark_is_not(client, capsys):
    # arrange
    packed = base64.b64encode(_tar()).decode()

    # act
    client.says("run", f"echo 'info[I300]: is yours from now on' >&2; printf %s {packed}")
    startimage.product("starter:1", "", "ledger")
    quiet = capsys.readouterr().err
    client.says("run", f"echo 'warning[W200]: an old name' >&2; printf %s {packed}")
    startimage.product("starter:1", "", "ledger")

    # assert
    assert quiet == "" and "warning[W200]: an old name" in capsys.readouterr().err
