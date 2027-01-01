"""`test:suite` with `paths:` and `test:typecheck-python` with `requirements:` in the kernel's image (si#848, si#323), against the real
docker and the real image.

Every run is a process of its own that is not root, since a container of root writes anywhere. One product for the module, each case in a
directory of its own, because a venv belongs to a checkout and a requirements file. NOT HELD HERE: another machine than Linux, a rootless docker.
"""
from __future__ import annotations

import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import NamedTuple

import pytest

import simplon
from simplon.adapters import pins
from test_toolchain_cache_dir import UID, _as_a_caller, needs_docker

pytestmark = needs_docker

CHILD = """
import json, sys
from pathlib import Path
from simplon.manifest import context
from simplon.tasks import typecheck, unittests
root, what, given = Path(sys.argv[1]), sys.argv[2], json.loads(sys.argv[3])
if not (root / "demo.yaml").exists():
    (root / "demo.yaml").write_text('words: 2\\ncommands:\\n  ship: { impl: "simplon.test_impls:nullary", help: "Ship." }\\n'
                                    'ci: { build: { tasks: { app: { command: ship } } } }\\n')
context.set_current(context.ProductContext(sys.argv[4], root, root / "demo.yaml"))
try:
    sys.exit({"suite": unittests.run, "types": typecheck.check}[what](**given))
except (context.TaskRefused, ValueError) as refused:
    sys.exit(f"refused: {refused}")
"""
SOURCE = Path(simplon.__file__).resolve().parents[1]
GREEN = "def test_passes():\n    pass\n"
#: Names a process of this suite must not hand on: a CI run builds its venv fresh each time.
NOT_HERE = ("CI", "GITHUB_ACTIONS", "PYTEST_ADDOPTS", "DELIVERY_HOST_ROOT", "DELIVERY_MOUNT_ROOT", "DELIVERY_DIR_CACHE_HOST")


class Product(NamedTuple):
    base: Path
    root: Path
    name: str

    def caller(self) -> tuple[dict, object]:
        """`_as_a_caller`, and what this process has written since is the caller's. A venv of the image has links that lead nowhere here."""
        if os.getuid() == 0:
            for path in (self.base, *self.base.rglob("*")):
                os.chown(path, UID, UID, follow_symlinks=False)
        nothing = self.base / "nothing"
        nothing.mkdir(exist_ok=True)
        ours, drop = _as_a_caller(nothing)
        return {**ours, **({"HOME": str(self.base)} if ours else {})}, drop

    def write(self, rel: str, text: str) -> None:
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def start(self, what: str, given: dict, root: Path | None = None, **env: str) -> subprocess.Popen:
        ours, drop = self.caller()
        environ = {**{name: value for name, value in os.environ.items() if name not in NOT_HERE}, **ours,
                   "PYTHONPATH": str(SOURCE), "DELIVERY_DIR_CACHE": str(self.base / "caches"), **env}
        return subprocess.Popen([sys.executable, "-c", CHILD, str(root or self.root), what, json.dumps(given), self.name], text=True,
                                env=environ, preexec_fn=drop, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, cwd=self.root)

    def run(self, what: str, given: dict, root: Path | None = None, **env: str) -> tuple[int, str]:
        process = self.start(what, given, root, **env)
        said, _ = process.communicate(timeout=300)
        return process.returncode, said

    def suite(self, path: str, root: Path | None = None, **given: object) -> tuple[int, str]:
        return self.run("suite", {"paths": [path], "requirements": "r.txt", **given}, root)

    def containers(self) -> list[str]:
        return subprocess.run(["docker", "ps", "-aq", "--filter", f"label=simplon.run={self.name}"], capture_output=True, text=True,
                              check=True).stdout.split()


@pytest.fixture(scope="module")
def product() -> Iterator[Product]:
    base = Path(tempfile.mkdtemp(prefix="si848-", dir="/tmp"))
    made = Product(base, base / "tree", f"si848-{uuid.uuid4().hex[:8]}")
    made.write("r.txt", "# nothing\n")
    try:
        yield made
    finally:
        for left in made.containers():
            subprocess.run(["docker", "rm", "-f", left], capture_output=True)
        shutil.rmtree(base, ignore_errors=True)


def test_a_suite_runs_with_the_images_python_and_what_it_writes_is_the_callers(product: Product):
    # arrange: no python3 on PATH, which is what the ticket asks for
    product.write("green/test_it.py", "import getpass, pathlib, sys\n\ndef test_it(tmp_path):\n"
                  "    (pathlib.Path.home() / 'state').write_text(getpass.getuser())\n    (tmp_path / 'x').write_text('x')\n"
                  "    print('runs', sys.version_info[:2])\n")
    tools = product.base / "tools"
    tools.mkdir()
    (tools / "docker").symlink_to(shutil.which("docker") or "")
    for place in os.environ["PATH"].split(os.pathsep):      # a job's docker asks a helper on PATH for its login
        for helper in Path(place).glob("docker-credential-*"):
            if not (tools / helper.name).exists():
                (tools / helper.name).symlink_to(helper)

    # act
    rc, said = product.run("suite", {"paths": ["green"], "requirements": "r.txt", "extra": ["-s", "--junit-xml=out/junit.xml"]},
                           PATH=str(tools))

    # assert
    assert rc == 0 and "runs (3, 14)" in said and "1 passed" in said, said
    written = product.root / "out" / "junit.xml"
    assert 'tests="1"' in written.read_text(encoding="utf-8")
    assert written.stat().st_uid == product.root.stat().st_uid
    assert [path for path in product.root.rglob("*") if path.stat().st_uid != product.root.stat().st_uid] == []
    assert product.containers() == [] and list((product.base / "caches").rglob("run-*")) == []


def test_a_red_test_and_no_test_are_two_answers(product: Product):
    # arrange
    product.write("red/test_it.py", "def test_it():\n    assert False\n")
    product.write("none/helpers.py", "")

    # act
    red, none = product.suite("red"), product.suite("none")

    # assert: and the second run took the venv of the first
    assert red[0] == 1 and "1 failed" in red[1], red[1]
    assert none[0] == 5 and "collected no tests in none" in none[1] and "reused" in none[1], none[1]


def test_a_suite_reaches_no_network_unless_it_says_one(product: Product):
    # arrange: an address of docker's bridge, so that the internet is not asked
    product.write("net/test_it.py", "import pathlib\n\ndef test_it():\n"
                  "    assert sorted(p.name for p in pathlib.Path('/sys/class/net').iterdir() if p.name.startswith('eth'))\n")

    # act
    without, named = product.suite("net"), product.suite("net", network="bridge")

    # assert
    assert without[0] == 1, without[1]
    assert named[0] == 0, named[1]


def test_a_suite_past_its_limit_is_red_and_leaves_no_container(product: Product):
    # arrange
    product.write("slow/test_it.py", "import time\n\ndef test_it():\n    time.sleep(120)\n")

    # act
    rc, said = product.suite("slow", timeout=6)

    # assert
    assert rc == 1 and "did not finish within its timeout of 6 s" in said, said
    assert product.containers() == []


def test_a_cancelled_suite_leaves_no_container_and_still_says_it_was_cancelled(product: Product):
    # arrange
    product.write("stop/test_it.py", "import pathlib, time\n\ndef test_it():\n    pathlib.Path('started').write_text('')\n    time.sleep(120)\n")
    process = product.start("suite", {"paths": ["stop"], "requirements": "r.txt"})
    until = time.monotonic() + 120
    while not (product.root / "started").exists() and process.poll() is None and time.monotonic() < until:
        time.sleep(0.2)

    # act
    process.send_signal(signal.SIGTERM)
    said, _ = process.communicate(timeout=60)

    # assert
    assert (product.root / "started").exists() and process.returncode == -signal.SIGTERM, said
    assert product.containers() == []


def test_a_test_finds_gits_history_in_a_linked_worktree(product: Product):
    # arrange: the worktree's history is in the other checkout, outside the tree
    main, linked = product.base / "main", product.base / "linked"
    main.mkdir()
    (main / "r.txt").write_text("# nothing\n", encoding="utf-8")
    (main / "t").mkdir()
    (main / "t" / "test_it.py").write_text("import subprocess\n\ndef test_it():\n    said = subprocess.run(['git', 'log', '--format=%s'], "
                                           "capture_output=True, text=True)\n    assert said.stdout == 'first\\n', said\n", encoding="utf-8")
    for words in (["init", "-q"], ["add", "-A"], ["-c", "user.name=a", "-c", "user.email=a@example.org", "commit", "-qm", "first"],
                  ["worktree", "add", "-q", str(linked)]):
        subprocess.run(["git", "-C", str(main), *words], check=True, capture_output=True)

    # act
    rc, said = product.suite("t", root=linked)

    # assert
    assert rc == 0, said


def test_a_suites_own_container_gets_the_suites_files(product: Product):
    """The suite had docker through this machine, and a path it hands on has to be one the daemon knows."""
    # arrange
    product.write("dock/test_it.py", "import subprocess\n\ndef test_it(tmp_path):\n    (tmp_path / 'f').write_text('x')\n"
                  f"    said = subprocess.run(['docker', 'run', '--rm', '-v', f'{{tmp_path}}:/x', '{pins.image('busybox')}', 'ls', '/x'], "
                  "capture_output=True, text=True)\n    assert said.stdout == 'f\\n', said\n")

    # act
    rc, said = product.suite("dock")

    # assert
    assert rc == 0, said


def test_on_the_launchers_container_route_the_suite_runs_beside_the_kernels_container(product: Product):
    # arrange: the mounts and variables of `launch.sh.j2`'s container route, this kernel in the place of the image's
    product.write("green/test_it.py", GREEN)
    caches = product.base / "route"
    caches.mkdir(mode=0o700)
    ours, drop = product.caller()
    line = ["docker", "run", "--rm", "--label", f"simplon.run={product.name}", "--user", f"{product.root.stat().st_uid}:{product.root.stat().st_gid}",
            "-v", "/var/run/docker.sock:/var/run/docker.sock", "--group-add", str(os.stat("/var/run/docker.sock").st_gid),
            "-v", f"{product.root}:/src", "-v", f"{caches}:/cache/dirs", "-v", f"{SOURCE / 'simplon'}:/kernel/simplon:ro",
            "-e", "PYTHONPATH=/kernel", "-e", "HOME=/tmp", "-e", f"DELIVERY_HOST_ROOT={product.root}", "-e", "DELIVERY_MOUNT_ROOT=/src",
            "-e", "DELIVERY_DIR_CACHE=/cache/dirs", "-e", f"DELIVERY_DIR_CACHE_HOST={caches}", "-e", "DELIVERY_ROUTE=inside",
            pins.image("simplon"), "python", "-c", CHILD, "/src", "suite",
            json.dumps({"paths": ["green"], "requirements": "r.txt", "extra": ["--junit-xml=route.xml"]}), product.name]

    # act
    done = subprocess.run(line, capture_output=True, text=True, timeout=300, preexec_fn=drop, env={**os.environ, **ours})

    # assert
    assert done.returncode == 0 and "1 passed" in done.stdout, done.stdout + done.stderr
    assert (product.root / "route.xml").stat().st_uid == product.root.stat().st_uid
    assert product.containers() == []


def test_the_type_gate_tells_green_a_type_error_and_a_missing_dependency_apart(product: Product):
    # arrange: mypy and the product's dependency come from its requirements, and not from this suite's interpreter
    product.write("types.txt", "mypy==1.18.2\niniconfig==2.3.0\n")
    product.write("mypy.ini", "[mypy]\nfiles = src\nstrict = True\n")
    product.write("src/it.py", "import iniconfig\n\n\ndef it() -> str:\n    return iniconfig.__name__\n")
    given = {"requirements": "types.txt"}

    # act
    green = product.run("types", given)
    product.write("src/it.py", "def it() -> str:\n    return 42\n")
    wrong = product.run("types", given)
    product.write("src/it.py", "import a_dependency_nobody_named\n\nprint(a_dependency_nobody_named)\n")
    missing = product.run("types", given)

    # assert
    assert green[0] == 0 and "typecheck-python passed" in green[1], green[1]
    assert wrong[0] == 1 and "mypy reported findings" in wrong[1] and "[return-value]" in wrong[1], wrong[1]
    assert missing[0] == 1 and "This is a setup error" in missing[1] and "a_dependency_nobody_named" in missing[1], missing[1]
