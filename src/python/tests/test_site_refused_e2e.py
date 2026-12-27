"""The real Hugo against a server that refuses once: the next build asks again (si#1424).

Hugo 0.148.2 keeps a 403 in its cache as the answer and does not ask again, so one refusal made every later build red. The server is a
container on docker's default network, as Hugo runs there.

Skipped without docker.

AAA throughout.
"""
from __future__ import annotations

import subprocess
import time
import uuid

import pytest

from conftest import docker_is_usable
from simplon.tasks import site

pytestmark = pytest.mark.skipif(not docker_is_usable(), reason="no docker daemon here to run hugo on")

IMAGE = "hugomods/hugo:exts-0.148.2"
SERVER = """
import http.server
asked = []
class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        asked.append(self.path)
        self.send_response(403 if len(asked) == 1 else 200)
        self.send_header("Content-Type", "application/javascript")
        self.end_headers()
        self.wfile.write(b"var fetched;")
http.server.HTTPServer(("0.0.0.0", 8000), Handler).serve_forever()
"""
PAGE = """{{ with try (resources.GetRemote "%s") }}{{ with .Err }}{{ errorf "refused: %%s" . }}{{ else with .Value }}{{ .Content }}{{ end }}{{ end }}"""


@pytest.fixture
def address():
    name = f"si1424-{uuid.uuid4().hex[:8]}"
    subprocess.run(["docker", "run", "-d", "--rm", "--name", name, "python:3.12-slim", "python", "-c", SERVER], check=True,
                   capture_output=True)
    try:
        time.sleep(2)
        number = subprocess.run(["docker", "inspect", "--format", "{{.NetworkSettings.Networks.bridge.IPAddress}}", name], check=True,
                                capture_output=True, text=True).stdout.strip()
        yield f"http://{number}:8000/a.js"
    finally:
        subprocess.run(["docker", "rm", "-f", name], capture_output=True)


def test_a_build_after_a_refused_download_asks_again(address, tmp_path, capfd):
    # arrange
    (tmp_path / "web" / "layouts").mkdir(parents=True)
    (tmp_path / "web" / "hugo.yaml").write_text('baseURL: "https://example.test/"\n', encoding="utf-8")
    (tmp_path / "web" / "layouts" / "index.html").write_text(PAGE % address, encoding="utf-8")
    declared = site.Site(image=IMAGE, source="web", output="build/website")

    # act
    first = site.build_site(declared, tmp_path)
    said = capfd.readouterr()
    second = site.build_site(declared, tmp_path)

    # assert: the refused address is named, and the refusal does not outlive its build
    assert first.failed and address in said.out + said.err
    assert second.ok
    assert (tmp_path / "build/website/index.html").read_text(encoding="utf-8") == "var fetched;"
