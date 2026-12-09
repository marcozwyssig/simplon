"""The stack operations against a REAL Portainer (si#922): stop, start, the running version, a one-off.

A stub confirms exactly the assumptions written into it, and the first measurement here broke one: Portainer's
stop REMOVES the stack's containers. So this runs portainer-ce, pinned by digest, on this machine's Docker,
puts a stack into it through the kernel's own string route (`portainer.deploy`) and drives every operation
through the kernel's functions. Skipped where there is no Docker daemon.

LIMITS, recorded where the next reader finds them: the stack is a string-route one (the git route's
`GET /stacks/{id}/file` reads the same checkout, unmeasured here); its data is a named volume rather than a
bind mount, so the suite does not depend on the test's paths being the daemon's; the image is already on the
carrier, so the pull path of `_ensure_image` is not reached.

AAA throughout.
"""
from __future__ import annotations

import json
import re
import subprocess
import time
import urllib.error
import urllib.request
import uuid

import pytest

from conftest import docker_is_usable
from simplon.adapters import portainer

pytestmark = pytest.mark.skipif(not docker_is_usable(), reason="no docker daemon here to run Portainer on")

#: portainer-ce 2.45.0, the version `deploy carrier` installs, by digest (measured 2026-12-08).
PORTAINER = "portainer/portainer-ce@sha256:511f3f06c96fe3b993ebeaafde311c1959cae73a7ef825dba6397d51b450dffa"
ALPINE_TAG = "3.20"
PASSWORD = "si922-e2e-password"

COMPOSE = """
name: not-the-project
services:
  backend:
    image: alpine:${SIMPLON_VERSION}
    command: [sleep, "100000"]
    environment:
      MARK: ${MARK:?MARK missing}
    volumes:
      - data:/data
  proxy:
    image: alpine:3.20
    command: [sleep, "100000"]
    depends_on: [backend]
volumes:
  data: {}
"""


def _docker(*args: str, timeout: float = 300) -> str:
    return subprocess.run(["docker", *args], check=True, capture_output=True, text=True, timeout=timeout).stdout


def _call(url: str, method: str, path: str, body: dict | None = None, headers: dict | None = None) -> dict:
    request = urllib.request.Request(f"{url}/api{path}", method=method,
                                     data=None if body is None else json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json", **(headers or {})})
    with urllib.request.urlopen(request, timeout=60) as answer:  # noqa: S310
        return json.loads(answer.read() or b"{}")


@pytest.fixture(scope="module")
def target():
    name = f"si922-e2e-{uuid.uuid4().hex[:8]}"
    stack = f"si922e2e{uuid.uuid4().hex[:6]}"
    _docker("pull", "-q", f"alpine:{ALPINE_TAG}")
    _docker("run", "-d", "--name", name, "-p", "127.0.0.1::9000", "-v", "/var/run/docker.sock:/var/run/docker.sock",
            PORTAINER)
    try:
        port = _docker("port", name, "9000/tcp").split()[0].rsplit(":", 1)[1]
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
        made = portainer.PortainerTarget(url=url, token=token, endpoint_id=endpoint, stack_name=stack)
        portainer.deploy(made, COMPOSE, {portainer.VERSION_VAR: ALPINE_TAG, "MARK": "marked-by-the-stack"})
        portainer._settled(made, portainer.find_stack(made), "created", timeout=180)
        yield made
    finally:
        found = subprocess.run(["docker", "ps", "-aq", "--filter", f"label=com.docker.compose.project={stack}"],
                               capture_output=True, text=True, timeout=60).stdout.split()
        subprocess.run(["docker", "rm", "-f", name, *found], capture_output=True, timeout=120)
        subprocess.run(["docker", "volume", "rm", f"{stack}_data"], capture_output=True, timeout=60)
        subprocess.run(["docker", "network", "rm", f"{stack}_default"], capture_output=True, timeout=60)


def _oneoffs(target: portainer.PortainerTarget) -> list[str]:
    return _docker("ps", "-aq", "--filter", f"label={portainer.ONEOFF_LABEL}={target.stack_name}/backend").split()


def _captured(target, argv, **kwargs) -> tuple[int, str]:
    out: list[str] = []
    rc = portainer.run_once(target, "backend", argv, write=out.append, **kwargs)
    return rc, "".join(out)


# The steps share one stack and run in file order: the second half needs the stack the first half stopped.

def test_the_running_version_is_the_one_the_deployment_sent(target) -> None:
    # act
    version = portainer.running_version(portainer.find_stack(target), target.stack_name)

    # assert
    assert version == ALPINE_TAG


def test_the_project_is_the_stacks_name_and_the_backend_runs(target) -> None:
    """Measured: Portainer's project is the stack name even when the document says `name:`."""
    # act / assert
    assert portainer.running_services(target) == {"backend", "proxy"}


def test_a_one_off_beside_the_running_service_has_its_image_env_and_volume_and_is_removed(target) -> None:
    # act
    rc, out = _captured(target, ["sh", "-c", 'echo "$MARK" > /data/mark; cat /data/mark; cat /etc/alpine-release'])

    # assert
    assert rc == 0
    assert "marked-by-the-stack" in out
    assert out.strip().splitlines()[-1].startswith(ALPINE_TAG)
    assert _oneoffs(target) == []


def test_the_commands_exit_code_is_the_runs(target) -> None:
    # act
    rc, out = _captured(target, ["sh", "-c", "echo failing >&2; exit 3"])

    # assert
    assert (rc, out.strip()) == (3, "failing")
    assert _oneoffs(target) == []


def test_a_one_off_past_its_time_is_killed_removed_and_red(target) -> None:
    # act / assert
    with pytest.raises(portainer.PortainerError, match="ran past 2s"):
        _captured(target, ["sh", "-c", "echo started; sleep 60"], timeout=2)
    assert _oneoffs(target) == []


def test_stop_removes_the_containers_and_keeps_the_stack_and_a_second_stop_changes_nothing(target) -> None:
    # act
    first = portainer.stop(target)
    second = portainer.stop(target)

    # assert
    assert "stopped" in first and "already stopped" in second
    assert portainer.find_stack(target)["Status"] == portainer.STATUS_INACTIVE
    assert _docker("ps", "-aq", "--filter", f"label=com.docker.compose.project={target.stack_name}").split() == []
    assert portainer.running_services(target) == set()


def test_a_one_off_on_the_stopped_stack_reads_what_the_running_one_wrote(target) -> None:
    """The restore case: the service is stopped, so there is no container to copy - and the one-off still has
    the service's image at its version, its environment and its volume."""
    # act
    rc, out = _captured(target, ["cat", "/data/mark"], cwd="/data")

    # assert
    assert (rc, out.strip()) == (0, "marked-by-the-stack")
    assert _oneoffs(target) == []


def test_start_brings_the_stack_back_and_a_second_start_changes_nothing(target) -> None:
    # act
    first = portainer.start(target)
    second = portainer.start(target)

    # assert
    assert first.endswith("started") and "already running" in second
    assert portainer.running_services(target) == {"backend", "proxy"}
