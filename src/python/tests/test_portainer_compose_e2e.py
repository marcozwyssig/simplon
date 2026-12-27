"""`compose:` against a REAL Portainer: the kernel sends the file, and Portainer has no repository to clone (si#1149).

LIMITS: one Portainer version, the pinned one, on this machine's Docker. AAA throughout.
"""
from __future__ import annotations

import json
import uuid

import pytest

from conftest import docker_is_usable
from portainerlab import docker, running_portainer
from simplon.adapters import portainer
from simplon.manifest import context, deployment, environments

pytestmark = pytest.mark.skipif(not docker_is_usable(), reason="no docker daemon here to run Portainer on")

COMPOSE = """services:
  app:
    image: alpine:3.20
    command: [sleep, "100000"]
    environment: { MARK: "%s", VERSION: "${SIMPLON_VERSION:?}", PLACE: "${SHOP_PLACE:?}" }
"""


def test_the_file_is_sent_updated_and_removed(tmp_path, monkeypatch):
    # arrange
    stack = f"si1149-e2e-{uuid.uuid4().hex[:8]}"
    document = {"product": "shop", "carriers": {"box": {"portainer": {"url_from": "BOX"}}},
                "cd": {"default": "prod", "environments": {"prod": {
                    "backend": "portainer", "carrier": "box", "stack": stack, "compose": "compose.yml",
                    "required": ["SHOP_PLACE"]}}}}
    (tmp_path / "shop.yaml").write_text(json.dumps(document))
    monkeypatch.setattr(context, "_current", None)
    context.bootstrap("shop", tmp_path)
    env = environments.parse_data(document).environments["prod"]
    backend = portainer.PortainerBackend()

    def up(mark: str, version: str) -> list[str]:
        (tmp_path / "compose.yml").write_text(COMPOSE % mark)
        assert backend.deploy(env, deployment.Version(version, version, False)) == 0
        found = docker("ps", "-q", "--filter", f"label=com.docker.compose.project={stack}").split()
        assert len(found) == 1
        held = docker("inspect", "--format", "{{range .Config.Env}}{{println .}}{{end}}", found[0]).splitlines()
        return [line for line in held if line.split("=")[0] in ("MARK", "VERSION", "PLACE")]

    with running_portainer(f"{stack}-portainer", [stack]) as (url, token, _endpoint):
        monkeypatch.setenv("BOX_URL", url)
        monkeypatch.setenv("BOX_TOKEN", token)
        monkeypatch.setenv("SHOP_PLACE", "here")
        # act
        first, second = up("one", "v1"), up("two", "v2")
        status = backend.status(env)
        backend.destroy(env)
    # assert
    assert sorted(first) == ["MARK=one", "PLACE=here", "VERSION=v1"]
    assert sorted(second) == ["MARK=two", "PLACE=here", "VERSION=v2"]
    assert stack in status and docker("ps", "-aq", "--filter", f"label=com.docker.compose.project={stack}") == ""
