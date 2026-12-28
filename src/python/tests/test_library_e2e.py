"""A library from the product to a running stack, on real docker (si#1149).

The kernel of this checkout is put into an image, a neutral product's library is built with it and pushed to a registry
on this machine, and a "machine" runs it: an empty directory, an empty home, and a PATH with docker, curl and the tools
a shell script calls, without a python. The deployment goes to a real Portainer.

LIMITS: the registries are local, one of them with a login, so a private package on ghcr.io itself and a credential
helper are not run here. The versions are the ones `ghcr.io/oras-project/oras` really has, because `deploy up` asks the registry for the
version it deploys; so this needs the internet, as the first start of a library does. AAA throughout.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import uuid
from pathlib import Path

import pytest

from conftest import docker_is_usable
from portainerlab import docker, running_portainer
from simplon.manifest import context
from simplon.tasks import library as task
from test_library import DESCRIBE, build, document, product     # noqa: F401 (`product` is a fixture)

pytestmark = pytest.mark.skipif(not docker_is_usable(), reason="no docker daemon here to run a library on")

REPOSITORY = Path(__file__).resolve().parents[3]
KERNEL = "0.93.0"
FIRST, SECOND = "v1.2.0", "v1.2.1"
TOOLS = ("bash", "sh", "env", "docker", "curl", "tar", "gzip", "sed", "cut", "wc", "tr", "cat", "mkdir", "mktemp", "mv",
         "rm", "uname", "dirname", "id", "stat", "sha256sum", "printenv")
COMPOSE = """services:
  app:
    image: alpine:3.20
    pull_policy: missing
    command: [sleep, "100000"]
    environment: { VERSION: "${SIMPLON_VERSION:?}", NAME: "${SHOP_NAME:?}", PASSWORD: "${SHOP_PASSWORD:?}" }
"""


@pytest.fixture(scope="module")
def kernel(tmp_path_factory):
    """An image with this checkout's simplon in it."""
    work, tag = tmp_path_factory.mktemp("kernel"), f"localhost/si1149-e2e-{uuid.uuid4().hex[:8]}:v{KERNEL}"
    # a copy, since a build leaves its `egg-info` beside the sources, and other tests read the version from there
    source = work / "simplon"
    listed = subprocess.run(["git", "ls-files", "-co", "--exclude-standard"], cwd=REPOSITORY, check=True, text=True,
                            capture_output=True).stdout.splitlines()
    for name in listed:
        if (REPOSITORY / name).is_file():
            (source / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(REPOSITORY / name, source / name)
    subprocess.run([sys.executable, "-m", "build", "--wheel", "--outdir", str(work), str(source)], check=True,
                   capture_output=True, timeout=300, env={**os.environ, "SETUPTOOLS_SCM_PRETEND_VERSION": KERNEL})
    base = context.first_reference(str(REPOSITORY / "deploy/image/image.pin"))
    (work / "Dockerfile").write_text(f"FROM {base}\nCOPY *.whl /tmp/\nRUN pip install -q --no-deps --force-reinstall /tmp/*.whl\n")
    docker("build", "-q", "-t", tag, str(work), timeout=600)
    yield tag
    subprocess.run(["docker", "rmi", "-f", tag], capture_output=True, timeout=120)


@pytest.fixture
def registry():
    name = f"si1149-registry-{uuid.uuid4().hex[:8]}"
    docker("run", "-d", "--name", name, "-p", "127.0.0.1::5000", "registry:2")
    yield name, "localhost:" + docker("port", name, "5000/tcp").split()[0].rsplit(":", 1)[1]
    subprocess.run(["docker", "rm", "-f", "-v", name], capture_output=True, timeout=120)


def _digest(reference: str) -> str:
    return subprocess.run(["oras", "resolve", reference], check=True, capture_output=True, text=True, timeout=60).stdout


@pytest.fixture
def published(product, registry, kernel, monkeypatch):     # noqa: F811
    """The library in both versions; the name of its stack is this run's own. The image it asks for is public, so nobody logs in
    to ghcr.io: the job that runs the suite has no token."""
    monkeypatch.setattr(task.githubpackages, "login", lambda registry: None)
    data = document()
    stack = f"si1149-e2e-{uuid.uuid4().hex[:8]}"
    data["cd"]["environments"]["prod"].update({"stack": stack, "optional": []})
    data["artifacts"]["app"].update({"registry": "ghcr.io/oras-project", "repository": "oras"})
    data["artifacts"]["shop-library"]["registry"] = registry[1]
    product(data, compose=COMPOSE, requirements=f"simplon=={KERNEL}\n", pin=f"{kernel}\n")
    build(describe=DESCRIBE[:2])
    for version in (FIRST, SECOND):
        assert task.publish("shop-library", version) == 0
    first = _digest(f"{registry[1]}/shop-commands:{FIRST}")
    build(describe=DESCRIBE[:2])
    assert task.publish("shop-library", FIRST) == 0 and _digest(f"{registry[1]}/shop-commands:{FIRST}") == first
    return f"{registry[1]}/shop-commands", stack


class Machine:
    def __init__(self, at: Path, kernel: str) -> None:
        self.estate, self.home, self.bin = at / "estate", at / "home", at / "bin"
        for directory in (self.estate, self.home, self.bin):
            directory.mkdir(parents=True)
        for tool in TOOLS:
            (self.bin / tool).symlink_to(str(shutil.which(tool)))
        self.kernel = kernel
        self.held = {"PATH": str(self.bin), "HOME": str(self.home), "NO_COLOR": "1", "TERM": "dumb"}

    def init(self, library: str) -> None:
        docker("run", "--rm", "--user", f"{os.getuid()}:{os.getgid()}", "-v", f"{self.estate}:/here", self.kernel,
               "python", "-m", "simplon.cli.bootstrap", "init", "shop", "--estate", library, "--dir", "/here")

    def run(self, line: str, **environ: str) -> tuple[int, str]:
        done = subprocess.run([str(self.bin / "bash"), "./shop.sh", *line.split()], cwd=self.estate, capture_output=True,
                              text=True, timeout=300, env={**self.held, **environ}, stdin=subprocess.DEVNULL)
        said = done.stdout + done.stderr
        assert "Traceback" not in said, said
        return done.returncode, said

    def write(self, values: dict[str, str]) -> None:
        library = (self.estate / "estate.yaml").read_text().splitlines()[0]
        (self.estate / "estate.yaml").write_text(f"{library}\nestates:\n  home:\n    values:\n" + "".join(
            f"      {name}: {value}\n" for name, value in values.items()))

    def cached(self) -> dict[str, str]:
        """Every file of the installed libraries, with its content's digest."""
        root = self.home / ".cache/simplon/libraries"
        return {str(path.relative_to(root)): hashlib.sha256(path.read_bytes()).hexdigest()
                for path in root.rglob("*") if path.is_file()}


@pytest.fixture
def machine(tmp_path, kernel):
    return Machine(tmp_path / "machine", kernel)


def test_an_empty_directory_and_docker_deploy_a_version(machine, published, registry):
    # arrange
    library, stack = published
    machine.init(library)
    secrets = {"SHOP_PASSWORD": "password-of-the-test"}
    with running_portainer(f"{stack}-portainer", [stack]) as (_url, token, endpoint):
        address = docker("inspect", "-f", "{{.NetworkSettings.Networks.bridge.IPAddress}}", f"{stack}-portainer").strip()
        secrets["BOX_TOKEN"] = token
        # act: take the version, look at what is asked for, deploy
        used = machine.run(f"use {FIRST}")
        example = machine.run("estate example")
        machine.write({"BOX_URL": f"http://{address}:9000", "BOX_ENDPOINT": str(endpoint), "SHOP_NAME": "0123"})
        up = machine.run("prod deploy --estate home up", **secrets)
        # assert
        assert used[0] == 0, used[1]
        assert re.fullmatch(rf"library: {library}:{FIRST}@sha256:[0-9a-f]{{64}}",
                            (machine.estate / "estate.yaml").read_text().splitlines()[0])
        assert example[0] == 0 and "SHOP_NAME:" in example[1], example[1]
        assert up[0] == 0, up[1]
        running = docker("ps", "-q", "--filter", f"label=com.docker.compose.project={stack}").split()
        held = json.loads(docker("inspect", *running))[0]["Config"]["Env"]
        assert {f"VERSION={FIRST}", "NAME=0123", "PASSWORD=password-of-the-test"} <= set(held)
        assert "password-of-the-test" not in up[1] and token not in up[1]

        # act: a second estate in the file, on the same Portainer
        file = machine.estate / "estate.yaml"
        file.write_text(file.read_text() + "".join(["  cabin:\n", *file.read_text().splitlines(keepends=True)[3:]]))
        others = [machine.run(f"prod deploy --estate cabin {word}", **secrets) for word in ("up", "down")]
        # assert
        assert all(rc == 1 and "home's and not cabin's" in " ".join(said.replace("│", " ").split())
                   for rc, said in others), others
        assert docker("ps", "-q", "--filter", f"label=com.docker.compose.project={stack}").split() == running

        # act: the registry is gone, the version stays
        before = machine.cached()
        docker("rm", "-f", "-v", registry[0])
        status = machine.run("prod monitor --estate home status", **secrets)
        down = machine.run("prod deploy --estate home down", **secrets)
        # assert: what ran came from the library, and nothing was written into it or beside the work directory
        assert status[0] == 0 and f"from {library}:{FIRST}@sha256:" in status[1], status[1]
        assert down[0] == 0, down[1]
        assert docker("ps", "-aq", "--filter", f"label=com.docker.compose.project={stack}") == ""
        assert before and machine.cached() == before
        assert sorted(path.name for path in machine.estate.iterdir()) == [".simplon", "estate.yaml", "shop.sh"]


def test_what_must_not_start_is_refused(machine, published, registry):
    # arrange
    library, _stack = published
    machine.init(library)
    values = {"BOX_URL": "http://portainer.invalid", "BOX_ENDPOINT": "1", "SHOP_NAME": "shop"}
    secrets = {"SHOP_PASSWORD": "password-of-the-test", "BOX_TOKEN": "token-of-the-test"}
    up = "prod deploy --estate home up"

    # act / assert: no version yet, and one the registry does not have
    rc, said = machine.run(up)
    assert rc == 1 and "use <version>" in said
    rc, said = machine.run("use v9.9.9")
    assert rc == 1 and "v9.9.9" in said and "docker login" in said
    assert (machine.estate / "estate.yaml").read_text().splitlines()[0] == f"library: {library}"

    # act / assert: a value is missing, plain and secret
    assert machine.run(f"use {FIRST}")[0] == 0
    machine.write({"BOX_URL": values["BOX_URL"]})
    rc, said = machine.run(up, BOX_TOKEN="token-of-the-test")
    assert rc == 1 and "SHOP_NAME" in said and "SHOP_PASSWORD" in said and "nothing was started" in said

    # act / assert: a secret in the file
    machine.write({**values, "SHOP_PASSWORD": "password-of-the-test"})
    rc, said = machine.run(up, **secrets)
    assert rc == 1 and "estate.yaml:8" in said and "password-of-the-test" not in said

    # act / assert: the version beside the digest is another one, cached or not, and `--version` asks for another
    machine.write(values)
    rc, said = machine.run(f"{up} --version {SECOND}", **secrets)
    assert rc == 1 and f"use {SECOND}" in said
    file = machine.estate / "estate.yaml"
    good = file.read_text()
    file.write_text(good.replace(FIRST, SECOND, 1))
    rc, said = machine.run(up, **secrets)
    assert rc == 1 and "names two versions" in said
    shutil.rmtree(machine.home / ".cache/simplon/libraries")
    rc, said = machine.run(up, **secrets)
    assert rc == 1 and "names two versions" in said and machine.cached() == {}

    # act / assert: the registry does not answer and the version is not on this machine
    file.write_text(good)
    docker("rm", "-f", "-v", registry[0])
    rc, said = machine.run(up, **secrets)
    assert rc == 1 and "could not be fetched" in said and machine.cached() == {}


def test_a_library_whose_image_is_private_is_published(product, registry, tmp_path, monkeypatch):     # noqa: F811
    """The image lies in a registry that hides it without a login, the library in another one. The kernel logs in to
    ghcr.io alone, so the first is taken for it; everything else, the scope and oras included, is real."""
    # arrange
    from simplon.adapters import githubpackages
    name, word = f"si1149-private-{uuid.uuid4().hex[:8]}", uuid.uuid4().hex
    hashed = subprocess.run(["docker", "run", "--rm", "--entrypoint", "htpasswd", "httpd:2.4-alpine", "-Bbn", "somebody", word],
                            check=True, capture_output=True, text=True, timeout=300).stdout
    (tmp_path / "htpasswd").write_text(hashed)
    docker("create", "--name", name, "-p", "127.0.0.1::5000", "-e", "REGISTRY_AUTH=htpasswd", "-e", "REGISTRY_AUTH_HTPASSWD_REALM=x",
           "-e", "REGISTRY_AUTH_HTPASSWD_PATH=/htpasswd", "registry:2")
    try:
        docker("cp", str(tmp_path / "htpasswd"), f"{name}:/htpasswd")
        docker("start", name)
        private = "localhost:" + docker("port", name, "5000/tcp").split()[0].rsplit(":", 1)[1]
        monkeypatch.setenv("GITHUB_TOKEN", word)
        monkeypatch.setenv("GITHUB_ACTOR", "somebody")
        monkeypatch.setattr(githubpackages, "is_github_packages", lambda asked: asked.startswith(private))
        data = document()
        data["artifacts"]["app"].update({"registry": private, "repository": "shop"})
        data["artifacts"]["shop-library"]["registry"] = registry[1]
        product(data)
        build()
        (tmp_path / "layer").write_text("x")
        with githubpackages.scoped_credentials():
            githubpackages.login(private)
            subprocess.run(["oras", "push", f"{private}/shop:{FIRST}", "layer"], cwd=tmp_path, check=True, capture_output=True,
                           timeout=60)
        # act
        rc = task.publish("shop-library", FIRST)
        # assert: and a version whose image is not there is refused as that
        assert rc == 0 and _digest(f"{registry[1]}/shop-commands:{FIRST}")
        with pytest.raises(context.TaskRefused, match="does not serve"):
            task.publish("shop-library", SECOND)
    finally:
        subprocess.run(["docker", "rm", "-f", "-v", name], capture_output=True, timeout=120)
