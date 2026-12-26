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

import uuid

import pytest

from conftest import docker_is_usable
from portainerlab import docker as _docker
from portainerlab import running_portainer
from simplon.adapters import instancerecord, portainer

pytestmark = pytest.mark.skipif(not docker_is_usable(), reason="no docker daemon here to run Portainer on")

ALPINE_TAG = "3.20"
RECORD = instancerecord.Record("p", "prod", "portainer", ALPINE_TAG, "2026-12-26T10:00:00Z")

COMPOSE = """
name: not-the-project
services:
  backend:
    image: alpine:${SIMPLON_VERSION}
    command: [sh, -c, "echo one; echo two >&2; exec sleep 100000"]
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


@pytest.fixture(scope="module")
def target():
    stack = f"si922e2e{uuid.uuid4().hex[:6]}"
    _docker("pull", "-q", f"alpine:{ALPINE_TAG}")
    with running_portainer(f"si922-e2e-{uuid.uuid4().hex[:8]}", [stack]) as (url, token, endpoint):
        made = portainer.PortainerTarget(url=url, token=token, endpoint_id=endpoint, stack_name=stack)
        portainer.deploy(made, COMPOSE, {**RECORD.variables(), "MARK": "marked-by-the-stack"})
        portainer._settled(made, portainer.find_stack(made), "created", timeout=180)
        yield made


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


def test_the_stacks_record_containers_and_logs_come_back(target) -> None:
    """si#1015, si#684."""
    # act
    found = portainer.stack_instance(target)
    backend = next(one for one in found.containers if "backend" in one.name)
    text = found.read(backend)

    # assert
    assert found.record == RECORD and len(found.containers) == 2
    assert {line.split(" ", 1)[1] for line in text.splitlines()} == {"one", "two"}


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


def test_a_stopped_stack_keeps_its_record_and_has_no_containers(target) -> None:
    # act
    found = portainer.stack_instance(target)

    # assert
    assert (found.containers, found.record) == ((), RECORD) and "stopped" in found.note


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
