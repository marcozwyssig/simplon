"""A real Portainer on this machine's Docker for the e2e files that drive one (si#922, si#1337)."""
from __future__ import annotations

import json
import re
import subprocess
import time
import urllib.error
import urllib.request
from collections.abc import Iterator, Sequence
from contextlib import contextmanager

#: portainer-ce 2.45.0, the version `deploy carrier` installs, by digest (measured 2026-12-08).
PORTAINER = "portainer/portainer-ce@sha256:511f3f06c96fe3b993ebeaafde311c1959cae73a7ef825dba6397d51b450dffa"
PASSWORD = "simplon-e2e-password"


def docker(*args: str, timeout: float = 300) -> str:
    return subprocess.run(["docker", *args], check=True, capture_output=True, text=True, timeout=timeout).stdout


def load(image: str) -> None:
    """The image is on this machine. One that is there is not asked for again: Docker Hub and the way to it are not the subject.
    A stack that is updated asks for its images again (`portainer.deploy`), so a compose text of a test says `pull_policy: missing`."""
    if subprocess.run(["docker", "image", "inspect", image], capture_output=True, timeout=60).returncode != 0:
        docker("pull", "-q", image, timeout=900)


def _call(url: str, method: str, path: str, body: dict | None = None, headers: dict | None = None) -> dict:
    request = urllib.request.Request(f"{url}/api{path}", method=method,
                                     data=None if body is None else json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json", **(headers or {})})
    with urllib.request.urlopen(request, timeout=60) as answer:  # noqa: S310
        return json.loads(answer.read() or b"{}")


@contextmanager
def running_portainer(name: str, stacks: Sequence[str]) -> Iterator[tuple[str, str, int]]:
    """The container `name` with this machine's Docker as its endpoint: (url, API key, endpoint id). Removed at the
    end with the containers, volumes and networks of `stacks`."""
    docker("run", "-d", "--name", name, "-p", "127.0.0.1::9000", "-v", "/var/run/docker.sock:/var/run/docker.sock",
           PORTAINER)
    try:
        port = docker("port", name, "9000/tcp").split()[0].rsplit(":", 1)[1]
        url = f"http://127.0.0.1:{port}"
        deadline = time.monotonic() + 120
        setup = ""
        while not setup:
            assert time.monotonic() < deadline, "Portainer did not print its setup token"
            # Portainer writes its log to stderr
            found = re.search(r"setup_token=([0-9a-f]+)",
                              subprocess.run(["docker", "logs", name], stdout=subprocess.PIPE,
                                             stderr=subprocess.STDOUT, text=True, timeout=30).stdout)
            setup = found.group(1) if found else ""
            if not setup:
                time.sleep(1)
        while True:
            try:
                _call(url, "GET", "/system/status")
                break
            except (urllib.error.URLError, ConnectionError):
                assert time.monotonic() < deadline, "Portainer did not answer"
                time.sleep(1)
        _call(url, "POST", "/users/admin/init", {"Username": "admin", "Password": PASSWORD},
              {"X-Setup-Token": setup})
        jwt = _call(url, "POST", "/auth", {"Username": "admin", "Password": PASSWORD})["jwt"]
        bearer = {"Authorization": f"Bearer {jwt}"}
        form = urllib.request.Request(f"{url}/api/endpoints", method="POST",
                                      data=b"Name=local&EndpointCreationType=1",
                                      headers={**bearer, "Content-Type": "application/x-www-form-urlencoded"})
        with urllib.request.urlopen(form, timeout=60) as answer:  # noqa: S310
            endpoint = json.loads(answer.read())["Id"]
        token = _call(url, "POST", "/users/1/tokens", {"description": "e2e", "password": PASSWORD},
                      bearer)["rawAPIKey"]
        yield url, token, endpoint
    finally:
        for kind, remove in (("container", ["rm", "-f"]), ("volume", ["volume", "rm"]), ("network", ["network", "rm"])):
            for stack in stacks:
                listed = {"container": ["ps", "-aq"], "volume": ["volume", "ls", "-q"], "network": ["network", "ls", "-q"]}
                found = subprocess.run(
                    ["docker", *listed[kind], "--filter", f"label=com.docker.compose.project={stack}"],
                    capture_output=True, text=True, timeout=60).stdout.split()
                if found:
                    subprocess.run(["docker", *remove, *found], capture_output=True, timeout=120)
        subprocess.run(["docker", "rm", "-f", "-v", name], capture_output=True, timeout=120)
