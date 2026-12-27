"""Images per platform against a real docker, a real buildx and real servers on loopback (si#1360, si#1056, si#675).

What this does not cover, said where the next reader looks: an arm64 machine (linux/arm64 is emulated here), GitHub's
runners and their secrets, and a registry with a login of its own.
"""
from __future__ import annotations

import gzip
import io
import json
import subprocess
import tarfile
import threading
import uuid
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

from conftest import docker_is_usable
from simplon.manifest import context
from simplon.manifest.context import ProductContext
from simplon.tasks import image, imageprovenance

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
    from simplon.tasks import imagefile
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


def test_a_local_only_image_is_built_labelled_and_held_against_its_checkout(product):
    # arrange: a real checkout, and an image the registry never sees
    (product / "demo.yaml").write_text(f"""
product: demo
artifacts:
  lab: {{ kind: image, dockerfile: Dockerfile, context: ., local: "si1056-{RUN}:local" }}
""", encoding="utf-8")
    (product / "Dockerfile").write_text("FROM scratch\nARG REVISION\nLABEL demo.revision=$REVISION\nCOPY demo.yaml /\n",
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
    git("commit", "-q", "--allow-empty", "-m", "two")
    assert imageprovenance.check(name="lab", revision="demo.revision") == 1
