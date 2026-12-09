"""si#881 end to end: `deploy dev up local` against a `backend: dev-servers` environment starts a real HTTP
server from the source tree, in its own venv built from its requirements, and a Ctrl-C stops it.

THE CHAIN UNDER TEST, none of it stubbed: the manifest's `cd: environments: dev: servers:` through
`environments.parse_data`, the kernel's `deploy:up` bound by `cli.assemble`, `deploy.drivable_backends`
resolving `dev-servers`, `pyvenv.ensure_venv` and a real `pip install -r`, the venv's `python` found on
the server's PATH, the `ready: { http: }` probe, and `run_group` ending the server's process group on
SIGINT. The child process is the kernel's own CLI, so the signal reaches what a person's Ctrl-C reaches.

What it does NOT cover: the product's launcher (`<product>.sh`) in front of the CLI, and a requirements
file that downloads anything (this one installs nothing, so the run needs no network).
"""
from __future__ import annotations

import os
import signal
import socket
import subprocess
import sys
import textwrap
import time
import urllib.request
from pathlib import Path

_CHILD = """
import sys
from pathlib import Path

import typer

from simplon import cli
from simplon.manifest import context

root = Path(sys.argv[1])
context.set_current(context.ProductContext("democtl", root, root / "democtl.yaml"))
app = typer.Typer(add_completion=False, no_args_is_help=True, help="democtl")
cli.assemble(app, context.current().manifest(), product="democtl")
app(["deploy", "up", "--version", "local"])
"""

_SERVER = """
import http.server, os, sys

class Hello(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        body = ("hello from " + sys.prefix).encode()
        self.send_response(200)
        self.end_headers()
        self.wfile.write(body)

print("serving on", sys.argv[1], "pid", os.getpid(), flush=True)
http.server.HTTPServer(("127.0.0.1", int(sys.argv[1])), Hello).serve_forever()
"""

_MANIFEST = """\
product: democtl
artifacts:
  app: {{ kind: image, registry: ghcr.io/example, repository: democtl, dockerfile: Dockerfile, context: "." }}
deploy:
  kind: server
  source: {{ artifacts: app }}
cd:
  default: dev
  environments:
    dev:
      backend: dev-servers
      description: "The app from source."
      servers:
        app:
          argv: [python, server.py, "{port}"]
          port: {port}
          venv: {{ path: env, requirements: requirements.txt }}
          ready: {{ http: "http://127.0.0.1:{port}/" }}
  deploy:
    commands:
      up: {{ task: "deploy:up" }}
      down: {{ task: "deploy:down" }}
"""


def _free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def _gone(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    return False


def test_deploy_dev_up_serves_from_source_and_ctrl_c_stops_it(tmp_path: Path) -> None:
    port = _free_port()
    (tmp_path / "democtl.yaml").write_text(_MANIFEST.format(port=port))
    (tmp_path / "server.py").write_text(textwrap.dedent(_SERVER))
    (tmp_path / "requirements.txt").write_text("# the server needs nothing beyond the standard library\n")
    child = subprocess.Popen([sys.executable, "-c", _CHILD, str(tmp_path)], stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT, text=True,
                             env={**os.environ, "DELIVERY_ROUTE": "venv"})
    lines: list[str] = []
    try:
        assert child.stdout is not None
        deadline = time.monotonic() + 120
        while time.monotonic() < deadline:
            line = child.stdout.readline()
            if not line:
                break
            lines.append(line)
            if "app: ready at" in line:
                break
        transcript = "".join(lines)
        assert "app: ready at" in transcript, transcript
        answer = urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=5).read().decode()
        assert answer == f"hello from {tmp_path / 'env'}"  # the server runs in its own venv
        server_pid = int(next(line for line in lines if "serving on" in line).split()[-1])
        child.send_signal(signal.SIGINT)
        rest, _ = child.communicate(timeout=30)
    finally:
        if child.poll() is None:
            child.kill()
            child.wait()
    transcript = "".join(lines) + rest
    assert child.returncode == 130, transcript
    assert "dev servers stopped: Ctrl-C (rc 130)" in transcript
    assert "installing requirements.txt into venv env" in transcript
    assert _gone(server_pid), transcript
    with socket.socket() as probe:
        assert probe.connect_ex(("127.0.0.1", port)) != 0, "the port is still served after the stop"
