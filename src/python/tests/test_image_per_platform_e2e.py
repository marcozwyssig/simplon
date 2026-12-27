"""Images per platform against a real docker, a real buildx and real servers on loopback (si#1321, si#1360, si#1056,
si#675).

What this does not cover, said where the next reader looks: an arm64 machine (linux/arm64 is emulated here), GitHub's
runners, their secrets and their artifact store, and a registry with a login of its own.
"""
from __future__ import annotations

import base64
import gzip
import io
import json
import os
import shlex
import shutil
import subprocess
import tarfile
import threading
import urllib.error
import urllib.request
import uuid
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest
import yaml

import test_release_native_platforms as derived
from conftest import docker_is_usable
from simplon.manifest import context
from simplon.manifest.context import ProductContext
from simplon.tasks import image, imagefile, imageprovenance
from test_image_archive_push_e2e import _invoke, _run_steps, registry  # noqa: F401  (a fixture)

pytestmark = pytest.mark.skipif(not docker_is_usable(), reason="no docker daemon here to build an image in")

RUN = uuid.uuid4().hex[:8]
#: Another architecture than most machines', so the build is one for a foreign platform; `imagefile`'s pinned busybox.
FOREIGN = "linux/arm64"
TOKEN = f"tok-{uuid.uuid4().hex}"


def _docker(*argv: str) -> str:
    return subprocess.run(["docker", *argv], check=True, capture_output=True, text=True).stdout


@pytest.fixture
def private(request) -> Iterator[tuple[str, list[str]]]:
    """(the address of a server that answers only the right token, the answers it gave)."""
    answered: list[str] = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            good = self.headers.get("Authorization") == f"Bearer {TOKEN}"
            answered.append("library" if good else "refused")
            self.send_response(200 if good else 401)
            self.end_headers()
            self.wfile.write(b"the library\n" if good else b"")

        def log_message(self, format: str, *args: object) -> None:
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"127.0.0.1:{server.server_port}", answered
    server.shutdown()


@pytest.fixture
def product(tmp_path, monkeypatch) -> Iterator[Path]:
    monkeypatch.setattr(context, "_current", ProductContext("demo", tmp_path, tmp_path / "demo.yaml"))
    yield tmp_path
    for ref in _docker("image", "ls", "--format", "{{.Repository}}:{{.Tag}}").splitlines():
        if RUN in ref:
            subprocess.run(["docker", "image", "rm", ref], capture_output=True)


def _bytes_of(ref: str) -> bytes:
    """Every byte `docker save` gives of `ref`: the configs with their history, and each layer unpacked."""
    saved = subprocess.run(["docker", "save", ref], check=True, capture_output=True).stdout
    out = [saved]
    with tarfile.open(fileobj=io.BytesIO(saved)) as archive:
        for member in archive.getmembers():
            held = archive.extractfile(member) if member.isfile() else None
            data = held.read() if held is not None else b""
            out.append(gzip.decompress(data) if data[:2] == b"\x1f\x8b" else data)
    return b"".join(out)


def test_a_foreign_platforms_build_reads_a_private_registry_and_leaves_the_secret_nowhere(product, private, monkeypatch,
                                                                                        capfd):
    # arrange
    address, answered = private
    (product / "demo.yaml").write_text(f"""
product: demo
artifacts:
  app:
    kind: image
    registry: localhost:1
    repository: si1360-{RUN}
    dockerfile: Dockerfile
    context: .
    platforms: [{FOREIGN}, linux/amd64]
    build_args: {{ FROM_WHERE: "{address}" }}
    secrets: [DEMO_LIBRARY_TOKEN]
""", encoding="utf-8")
    (product / "Dockerfile").write_text(f"""FROM {imagefile.FILE_TEST_IMAGE}
ARG FROM_WHERE
RUN --mount=type=secret,id=DEMO_LIBRARY_TOKEN wget -q -O /library --header "Authorization: Bearer $(cat /run/secrets/DEMO_LIBRARY_TOKEN)" "http://$FROM_WHERE/lib"
""", encoding="utf-8")
    verdict, said = image.host_runs(FOREIGN)
    if not verdict:
        pytest.skip(f"this host does not run {FOREIGN}: {said}")
    monkeypatch.setenv("DEMO_LIBRARY_TOKEN", TOKEN)
    capfd.readouterr()

    # act
    rc = image.build(name="app", tag="1", platform=FOREIGN)

    # assert: the server saw the token, and the file is in the image
    ref = f"localhost:1/si1360-{RUN}:1-linux-arm64"
    out, err = capfd.readouterr()
    assert rc == 0, out + err
    assert answered == ["library"]
    inside = _bytes_of(ref)
    assert b"the library" in inside
    # assert: and the value is in no layer, no history entry, no output and no file the kernel wrote
    assert TOKEN.encode() not in inside
    assert TOKEN not in _docker("image", "history", "--no-trunc", ref) + _docker("image", "inspect", ref)
    assert TOKEN not in out + err
    written = [path for path in (product / "build").rglob("*") if path.is_file()]
    assert written and all(TOKEN.encode() not in path.read_bytes() for path in written)


def test_a_local_only_image_is_built_labelled_and_held_against_its_checkout(product, monkeypatch):
    # another platform than the daemon's, which `platform: native` overrules
    monkeypatch.setenv("DOCKER_DEFAULT_PLATFORM", FOREIGN)
    # arrange: a real checkout, and an image the registry never sees
    (product / "demo.yaml").write_text(f"""
product: demo
artifacts:
  lab: {{ kind: image, dockerfile: Dockerfile, context: ., local: "si1056-{RUN}:local" }}
""", encoding="utf-8")
    (product / "Dockerfile").write_text("FROM scratch\nARG REVISION\nARG SOURCE_TREE\n"
                                        "LABEL demo.revision=$REVISION demo.tree=$SOURCE_TREE\nCOPY demo.yaml /\n",
                                        encoding="utf-8")
    (product / ".gitignore").write_text("build/\n", encoding="utf-8")

    def git(*argv: str) -> None:
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *argv], cwd=product, check=True,
                       capture_output=True)

    git("init", "-q")
    git("add", ".")
    git("commit", "-q", "-m", "one")

    # act / assert: built and tagged, from this commit, and not from the next one
    assert image.build(name="lab", platform="native") == 0
    assert json.loads(_docker("image", "inspect", f"si1056-{RUN}:local"))[0]["RepoTags"] == [f"si1056-{RUN}:local"]
    assert imageprovenance.check(name="lab", revision="demo.revision") == 0
    assert _docker("image", "inspect", "--format", "{{.Architecture}}", f"si1056-{RUN}:local").strip() == "amd64"

    # act / assert: built with an untracked file in the context, and the file gone again
    tree = {"revision": "demo.revision", "tree": "demo.tree"}
    assert imageprovenance.check(name="lab", **tree) == 0
    (product / "new.txt").write_text("x", encoding="utf-8")
    assert image.build(name="lab", platform="native") == 0
    (product / "new.txt").unlink()
    assert imageprovenance.check(name="lab", **tree) == 1
    git("commit", "-q", "--allow-empty", "-m", "two")
    assert imageprovenance.check(name="lab", revision="demo.revision") == 1


VERSION = "v0.0.1"


def _machine(root: Path, name: str, text: str) -> ProductContext:
    """One job's fresh checkout: the manifest and the Dockerfile, nothing built."""
    root.mkdir()
    (root / "demo.yaml").write_text(text, encoding="utf-8")
    (root / "Dockerfile").write_text(f"FROM {imagefile.FILE_TEST_IMAGE}\nRUN uname -m > /machine\nCMD [\"cat\", \"/machine\"]\n",
                                     encoding="utf-8")
    return ProductContext(name, root, root / "demo.yaml")


def _context_of(root: Path) -> ProductContext:
    """The product in a machine `_machine` made."""
    return ProductContext("demo", root, root / "demo.yaml")


def _run_the_producers(job: dict, ctx: ProductContext, temp: Path) -> None:
    """The commands and the packing steps of a derived job, as release.yml writes them."""
    for step in job["steps"]:
        line = str(step.get("run", ""))
        if line.startswith("exec ./demo.sh "):
            _invoke(ctx, *(VERSION if word == "$RELEASE_VERSION" else word for word in shlex.split(line)[2:]))
        elif line.startswith("tar "):
            _run_steps([step], ctx.root, temp)


def test_two_machines_parts_become_one_index_in_a_registry_and_a_missing_one_is_red(registry, product, tmp_path,  # noqa: F811
                                                                                   monkeypatch):
    # arrange: the release the manifest derives, cut to the image with the native platform
    verdict, said = image.host_runs(FOREIGN)
    if not verdict:
        pytest.skip(f"this host does not run {FOREIGN}: {said}")
    text = (derived.DEMO.replace("registry: ghcr.io/owner", f"registry: {registry}/si1321-{RUN}")
            .replace(", source: lib", "").replace(
                'produces: { test-result: app-check }', 'produces: { test-result: app-check }, with: { user: false }'))
    lines = [line for line in text.splitlines() if not line.strip().startswith(("push-one:", "bin-arm", "lib:"))]
    text = "\n".join(lines) + "\n"
    jobs = yaml.safe_load(derived._text(text))["jobs"]
    config = tmp_path / "docker-config"
    config.mkdir()
    (config / "config.json").write_text(json.dumps(
        {"auths": {registry: {"auth": base64.b64encode(b"any:any").decode()}}}), encoding="utf-8")
    monkeypatch.setenv("PATH", os.environ.get("PATH", ""))

    # arrange: each job on a machine of its own, and what it hands on in a store of its own
    stores = {}
    for job in ("artifacts", derived.NATIVE):
        stores[job] = tmp_path / f"store-{job}"
        stores[job].mkdir()
        _run_the_producers(jobs[job], _machine(tmp_path / job, "demo", text), stores[job])
    monkeypatch.setenv("DOCKER_CONFIG", str(config))
    push = _machine(tmp_path / "push", "demo", text)
    monkeypatch.setattr(context, "_current", push)

    def take(source: str) -> None:
        """GitHub's download, played: the packed file into the directory the step after it reads; then that step."""
        for step in jobs["push-app"]["steps"]:
            env = step.get("env") or {}
            if step.get("working-directory") != f"build/cells/{source}":
                continue
            received = tmp_path / env["HANDOFF_FROM"]
            received.mkdir()
            (stores[source] / env["HANDOFF_ARCHIVE"]).rename(received / env["HANDOFF_ARCHIVE"])
            into = push.root / step["working-directory"]
            into.mkdir(parents=True, exist_ok=True)
            subprocess.run(["bash", "-ec", step["run"]], cwd=into, check=True,
                           env={**os.environ, "RUNNER_TEMP": str(tmp_path), **env})

    # act / assert: with one part alone nothing is pushed, and the missing platform is named
    take("artifacts")
    with pytest.raises(AssertionError, match="exited 1") as red:
        _invoke(push, "release", "push-app", "--tag", VERSION)
    assert f"no job built {FOREIGN}" in str(red.value)
    where = f"http://{registry}/v2/si1321-{RUN}/app"
    with pytest.raises(urllib.error.HTTPError):
        urllib.request.urlopen(f"{where}/tags/list", timeout=10)

    # act: both parts, a rehearsal and the real push
    take(derived.NATIVE)
    _invoke(push, "release", "push-app", "--tag", VERSION, "--dry-run")
    _invoke(push, "release", "push-app", "--tag", VERSION)

    # assert: one tag, one index over both platforms, and each manifest is the one its machine recorded
    with urllib.request.urlopen(f"{where}/tags/list", timeout=10) as answer:
        assert json.load(answer)["tags"] == [VERSION]
    asked = urllib.request.Request(f"{where}/manifests/{VERSION}",
                                   headers={"Accept": "application/vnd.oci.image.index.v1+json"})
    with urllib.request.urlopen(asked, timeout=10) as answer:
        index = json.load(answer)
    served = {f"{each['platform']['os']}/{each['platform']['architecture']}": each["digest"]
              for each in index["manifests"] if each["platform"]["os"] != "unknown"}
    recorded = {}
    for job in stores:
        recorded |= json.loads((tmp_path / job / "build/oci/app/app.digests.json").read_text())["platforms"]
    assert served == recorded and set(served) == {"linux/amd64", FOREIGN}
    # assert: docker pulls each platform by the one tag, and it is that platform's own build
    for platform, machine in (("linux/amd64", "x86_64"), (FOREIGN, "aarch64")):
        ref = f"{registry}/si1321-{RUN}/app@{served[platform]}"
        assert _docker("run", "--rm", "--platform", platform, ref).strip() == machine
        subprocess.run(["docker", "image", "rm", "-f", ref], capture_output=True)

    # act / assert: a machine that built one platform itself takes the other's part and releases the same index, as the
    # `release` job does where the aggregate plans the build
    own = _context_of(tmp_path / "artifacts")
    shutil.copytree(push.root / f"build/cells/{derived.NATIVE}", own.root / f"build/cells/{derived.NATIVE}")
    monkeypatch.setattr(context, "_current", own)
    _invoke(own, "release", "push-app", "--tag", VERSION)
    with urllib.request.urlopen(asked, timeout=10) as answer:
        again = json.load(answer)
    assert {each["digest"] for each in again["manifests"]} == {each["digest"] for each in index["manifests"]}
