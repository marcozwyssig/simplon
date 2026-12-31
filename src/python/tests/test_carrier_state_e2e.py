"""A carrier made with an earlier Pulumi goes on with the pinned one (si#1473): both real images, the real provider, one state.

LIMITS: there is no Proxmox here. `proxmoxstandin` answers in its place, so what a real one says otherwise is not seen: this
is about Pulumi reading its own state again, not about Proxmox. The state is one container old and was made here. Only the
image of this machine's processor runs. The images, the packages and the provider come from the network; the containers use
the network of the machine, so this needs Linux. AAA throughout.
"""
from __future__ import annotations

import json
import shutil
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import NamedTuple

import pytest

import proxmoxstandin
from conftest import docker_is_usable
from simplon.adapters import cachedir
from simplon.kernel import secrets
from simplon.manifest import context
from simplon.model import carrierspec
from simplon.tasks import carrier

pytestmark = pytest.mark.skipif(not docker_is_usable(), reason="no docker daemon here to run Pulumi on")

#: What made the carriers of simplon until 0.101.0. The packages by that version too, or both runs would have the newest.
BEFORE = "pulumi/pulumi-python:3.262.0@sha256:2151f086158d82034f869443e1514c48d7be515a9341cd85a1a525e2999d0ea4"
BEFORE_PACKAGES = f"pulumi==3.262.0\npulumi-proxmoxve=={carrier.PROVIDER_VERSION}\n"

RULES = ((22, "192.0.2.0/24"), (9443, "192.0.2.0/24"))


class Made(NamedTuple):
    """A carrier and the folders its states are in."""

    root: Path
    machine: carrierspec.Proxmox
    authority: Path
    provider: Path

    def run(self, name: str, **changed: object) -> list[tuple[str, str, dict[str, int]]]:
        """`_pulumi` over the state in this folder, and what Pulumi's own history says each of its runs did."""
        machine = self.machine._replace(**changed)
        lab = carrierspec.Carrier(name="lab", proxmox=machine)
        program = carrier.render(lab, self.root / f"{name}-work")
        rc = carrier._pulumi(lab, machine, "root@pam!t=00000000-0000-0000-0000-000000000000", program, self.root / name, "lab",
                             provider=self.provider, ca=str(self.authority))
        assert rc == 0, f"{name}: pulumi exited {rc}"
        runs = [json.loads(file.read_text()) for file in sorted((self.root / name / ".pulumi/history").rglob("*.history.json"))]
        return [(run["kind"], run["result"], run["resourceChanges"]) for run in runs]

    def container(self, name: str) -> dict:
        return carrier._resource(self.root / name, "lab", carrier.CONTAINER)


@pytest.mark.parametrize("firewall, resources", [(None, 3), (RULES, 5)], ids=["without a firewall", "with a firewall"])
def test_a_carrier_made_with_the_earlier_pulumi_is_left_alone_and_a_change_still_reaches_it(monkeypatch, tmp_path, firewall, resources):
    # arrange: the carrier made by the earlier image, and its state twice
    monkeypatch.setattr(context, "_current", context.ProductContext("p", tmp_path, tmp_path / "p.yaml"))
    monkeypatch.setenv(cachedir.CACHE_ENV, str(tmp_path / "caches"))
    monkeypatch.setenv(carrier.PASSPHRASE_ENV, "a-passphrase-for-the-test")
    monkeypatch.setattr(secrets, "_roles", {})
    monkeypatch.setattr(secrets, "_values", {})
    for name in (carrier.CARRIER_TOKEN_ENV, carrier.PULUMI_PASSPHRASE_ENV):
        monkeypatch.setenv(name, "")  # `_pulumi` sets them for this process
    stream = carrier.run.stream
    monkeypatch.setattr(carrier.run, "stream", lambda argv: stream([*argv[:2], "--network", "host", *argv[2:]]))
    provider = carrier._provider()
    assert provider is not None
    proxmox = proxmoxstandin.Proxmox()
    with proxmoxstandin.serve(tmp_path, proxmox) as (endpoint, authority):
        made = Made(tmp_path, carrierspec.Proxmox(
            kind="lxc", endpoint=endpoint, node="pve", token_from="PROXMOX", template="local:vztmpl/deb.tar.zst",
            storage="local-zfs", ssh_key="ssh-ed25519 AAAA notarealkey", firewall=firewall), authority, provider)
        with monkeypatch.context() as earlier:
            earlier.setattr(carrier, "PULUMI_IMAGE", BEFORE)
            earlier.setattr(carrier, "REQUIREMENTS", BEFORE_PACKAGES)
            assert made.run("same") == [("update", "succeeded", {"create": resources})]
        shutil.copytree(tmp_path / "same", tmp_path / "changed")
        before, container = len(proxmox.writes()), made.container("same")

        # act: the pinned image over it, once as it is and once with more memory
        with ThreadPoolExecutor(2) as both:
            same, changed = both.submit(made.run, "same"), both.submit(made.run, "changed", memory=4096)
        written = proxmox.writes()[before:]

    # assert: nothing done without a change, and the same container changed with one
    # the refresh looks at the two of the firewall, and counts the stack and the provider with them
    refreshed = [("refresh", "succeeded", {"same": 4})] if firewall else []
    assert same.result()[1:] == [*refreshed, ("update", "succeeded", {"same": resources})]
    assert made.container("same")["created"] == container["created"]
    assert changed.result()[1:] == [*refreshed, ("update", "succeeded", {"same": resources - 1, "update": 1})]
    assert made.container("changed")["created"] == container["created"]
    assert written == [("PUT", "/nodes/pve/lxc/100/config"), ("POST", "/nodes/pve/lxc/100/status/reboot")]      # the change's own
    assert not proxmox.unknown
