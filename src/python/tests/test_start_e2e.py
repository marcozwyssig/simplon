"""`simplon init --start` from the command line to a product that runs (si#1461): the stand-in starter of `starterimage` in the real firn,
the new product's own launcher, and a wheel of this tree on a server on this machine, since the product pins a simplon that has to know the
words of its delivery model. What simplon needs comes from PyPI. AAA throughout.

NOT PROVEN HERE: macOS, Windows, an image real products come from, and a token that GitHub is asked about: the package is a local one."""
import functools
import hashlib
import http.server
import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import threading
from pathlib import Path

import pytest

import simplon
import starterimage
import typed
from conftest import docker_is_usable
from simplon.cli import bootstrap
from simplon.tasks import homebrewformula

pytestmark = pytest.mark.skipif(not docker_is_usable(), reason="no docker answers here")

ROOT = Path(__file__).resolve().parents[3]
TITLE = "Kassenbuch \"Süd\" $HOME \\ `id`"


class _Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, format, *args):  # noqa: A002 - the base class's name for it
        pass


@pytest.fixture(scope="module")
def index(tmp_path_factory):
    """The address of a package index with this tree's simplon, as the release a new product pins."""
    site = tmp_path_factory.mktemp("site")
    page, source = site / "simple" / "simplon", tmp_path_factory.mktemp("source") / "simplon"
    page.mkdir(parents=True)
    # A clone, so that a build leaves nothing in the checkout, with what is not committed yet.
    subprocess.run(["git", "clone", "-q", "--no-hardlinks", str(ROOT), str(source)], check=True, timeout=120)
    shutil.copytree(ROOT / "src" / "python" / "simplon", source / "src/python/simplon", dirs_exist_ok=True,
                    ignore=shutil.ignore_patterns("__pycache__", "_version.py"))
    subprocess.run([sys.executable, "-m", "build", "--wheel", "--outdir", str(page), str(source)], check=True, timeout=600,
                   capture_output=True, env={**os.environ, "SETUPTOOLS_SCM_PRETEND_VERSION": bootstrap.released_pin(simplon.__version__)})
    wheel = homebrewformula.wheel_meta(homebrewformula.the_wheel(page))
    # With the checksum, as PyPI's page has it: pip then takes this one of two files with one version.
    (page / "index.html").write_text(f'<a href="{wheel.filename}#sha256={wheel.sha256}">{wheel.filename}</a>', encoding="utf-8")
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(_Quiet, directory=str(site)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}/simple/"
    server.shutdown()


@pytest.fixture(scope="module")
def image():
    with starterimage.built(lambda choices: choices["simplon"].update({"from": "0.1.0"})) as tag:
        yield tag


class Here:
    def __init__(self, folder: Path, env: "dict[str, str]", args: "list[str]") -> None:
        self.folder, self.env, self.args = folder, env, args
        self.target = folder / "ledger"

    def init(self, *more: str, name: str = "ledger") -> subprocess.CompletedProcess:
        return self.run([sys.executable, "-m", "simplon.cli.bootstrap", "init", name, *self.args, *more], self.folder)

    def run(self, argv: "list[str]", cwd: Path) -> subprocess.CompletedProcess:
        return subprocess.run(argv, cwd=cwd, env=self.env, capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=900)


@pytest.fixture
def here(image, index, tmp_path):
    """A folder with a local wheel, called as from another product's launcher."""
    library = tmp_path / "library.whl"
    library.write_bytes(b"a wheel")
    env = {name: value for name, value in os.environ.items() if not name.startswith(("GIT_", "DELIVERY_", "LAUNCH_"))}
    env |= {"PYTHONPATH": str(ROOT / "src" / "python"), "LAUNCH_ROOT": "/elsewhere", "LAUNCH_PRODUCT": "other", "DELIVERY_ROUTE": "container",
            "VIRTUAL_ENV": "/elsewhere/venv", "PIP_INDEX_URL": index, "PIP_EXTRA_INDEX_URL": "https://pypi.org/simple/",
            "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid"}
    return Here(tmp_path, env, ["--start", image, "--answer", f"title={TITLE}", "--answer", "login=gitlab", "--answer", "owner=acme",
                                "--package", f"library={library}", "--replace", f"librarySha256={hashlib.sha256(b'a wheel').hexdigest()}"])


def test_a_product_is_made_committed_and_runs(here):
    # act
    made = here.init()

    # assert: everything is staged, and the commands that finished it saw nothing of the caller
    assert made.returncode == 0, made.stderr
    files = starterimage.files(here.target)
    assert files["src/text/title.txt"].decode() == f"{TITLE}\n"
    assert {"ledger.sh", "ledger.cmd", "src/text/note.json"} < set(files)
    assert any(path.startswith("deploy/completions/") for path in files) and any(path.startswith(".github/workflows/") for path in files)
    assert not [path.name for path in here.target.iterdir() if path.name in ("build", "ledger.yaml") or path.name.startswith(".simplon-init")]
    saw = json.loads(files["src/text/note.json"])
    assert "PIP_INDEX_URL" in saw and "VIRTUAL_ENV" not in saw and "DELIVERY_ROUTE" not in saw

    # act: what the last line says, in a shell of its own
    mine = Here(here.folder, {name: value for name, value in here.env.items()
                              if not name.startswith(("LAUNCH_", "DELIVERY_")) and name not in ("PYTHONPATH", "VIRTUAL_ENV")}, [])
    following = re.search("Type next:  (.*)", made.stdout)[1]
    ran = mine.run(["bash", "-c", following], here.folder)

    # assert
    assert ran.returncode == 0, ran.stdout + ran.stderr
    assert here.run(["git", "status", "--porcelain"], here.target).stdout == ""
    again = mine.run(["./ledger.sh", "build", "note"], here.target)
    assert again.returncode == 0, again.stdout + again.stderr

    # arrange: a branch on which the product is deleted, beside what git did not track of it
    line = [sys.executable, "-m", "simplon.cli.bootstrap", "init", "ledger",
            *shlex.split(re.search("The same again: simplon init ledger (.*)", made.stdout)[1]), "--dir", "."]
    assert "is a product already: it has ledger.sh, ledger.cmd" in here.run(line, here.target).stderr
    for command in (["switch", "-q", "-c", "new"], ["rm", "-r", "-q", "."], ["commit", "-q", "-m", "the old files go"]):
        gone = here.run(["git", *command], here.target)
        assert gone.returncode == 0, gone.stderr
    left = starterimage.files(here.target)
    assert any("/.venv/" in path for path in left) and any(path.startswith("build/") for path in left)

    # act: the same again, in its place
    second = here.run(line, here.target)

    # assert: the old environment and the old build are as they were, and the new launcher gets along with them
    assert second.returncode == 0, second.stderr
    now = starterimage.files(here.target)
    assert {path: now.get(path) for path in left} == left and files.keys() == now.keys() - left.keys()
    assert set(here.run(["git", "diff", "--cached", "--name-only"], here.target).stdout.split()) == files.keys()
    assert here.run(["git", "merge-base", "main", "HEAD"], here.target).stdout == here.run(["git", "rev-parse", "main"], here.target).stdout
    ran = mine.run(["./ledger.sh", "build", "note"], here.target)
    assert ran.returncode == 0, ran.stdout + ran.stderr


def test_a_person_at_a_terminal_answers_and_gets_the_same_product(here):
    # arrange
    here.args = [each for at, each in enumerate(here.args) if "--answer" not in (each, here.args[at - 1])]
    argv = [sys.executable, "-m", "simplon.cli.bootstrap", "init", "ledger", *here.args]

    # act
    rc, said = typed.at_a_terminal(argv, here.folder, here.env, [
        ("Title people read [Ledger]: ", "S\u00fcd"), ("Choose [2]: ", ""), ("GitHub account of the repository: ", "a b"),
        ("GitHub account of the repository: ", "acme"), ("Make it? [Y/n] ", "")])

    # assert
    assert rc == 0, said
    assert "'a b' is no account on GitHub" in said and "title = S\u00fcd, login = gitlab, owner = acme" in said
    assert (here.target / "src/text/title.txt").read_text(encoding="utf-8") == "S\u00fcd\n" and "Made 'ledger' under" in said


def test_a_ctrl_c_at_a_question_leaves_nothing(here):
    # act
    rc, said = typed.at_a_terminal([sys.executable, "-m", "simplon.cli.bootstrap", "init", "ledger", *here.args[:2], *here.args[8:]],
                                   here.folder, here.env, [("Title people read [Ledger]: ", None)])

    # assert
    assert rc == 130 and "stopped at: the question 'Title people read [Ledger]'" in said, said
    assert [path.name for path in here.folder.iterdir()] == ["library.whl"]


@pytest.mark.parametrize("name, more, says", [
    ("led--ger", (), "error[E025]: a product's name has single hyphens only, and none at its end"),
    ("ledger", ("--replace", "libraryVersion="), "--replace libraryVersion: '' is empty"),
    ("ledger", ("--replace", "login=x"), "--replace login: nothing would read it"),
    ("ledger", ("--answer", "tone=x"), "there is no question 'tone'"),
])
def test_what_is_refused_leaves_nothing(here, name, more, says):
    # act
    refused = here.init(*more, name=name)

    # assert: firn's own words reach the person as they are
    assert refused.returncode == 2 and says in refused.stderr and refused.stderr.endswith("Nothing was written.\n")
    assert [path.name for path in here.folder.iterdir()] == ["library.whl"]


def test_an_answer_with_a_line_break_is_refused(here):
    # act
    here.args[here.args.index(f"title={TITLE}")] = "title=one\ntwo"
    refused = here.init()

    # assert
    assert refused.returncode == 2 and "title: 'one\\ntwo' holds a line break" in refused.stderr
    assert [path.name for path in here.folder.iterdir()] == ["library.whl"]


def test_a_package_with_other_bytes_leaves_nothing(here):
    # arrange
    (here.folder / "library.whl").write_bytes(b"another wheel")

    # act
    refused = here.init()

    # assert
    assert refused.returncode == 2 and "package library failed" in refused.stderr and "has the sha256" in refused.stderr
    assert [path.name for path in here.folder.iterdir()] == ["library.whl"]


def test_a_ctrl_c_in_a_command_leaves_nothing(here):
    # arrange: the signal goes to the whole group, as a terminal sends it
    running = subprocess.Popen([sys.executable, "-u", "-m", "simplon.cli.bootstrap", "init", "ledger", *here.args], cwd=here.folder, env=here.env,
                               stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, start_new_session=True)
    assert running.stderr is not None
    said = b""
    while b"support launchers" not in said:
        one = os.read(running.stderr.fileno(), 4096)
        assert one, said.decode()
        said += one

    # act
    os.killpg(running.pid, signal.SIGINT)
    _, rest = running.communicate(timeout=120)

    # assert
    assert running.returncode == 130, (said + rest).decode()
    assert "stopped at: support launchers\nNothing was written.\n" in rest.decode()
    assert [path.name for path in here.folder.iterdir()] == ["library.whl"]
