"""Pulumi's Proxmox provider against the real release file and the pinned Pulumi image (si#1413).

LIMITS: there is no Proxmox here. The address in the manifest answers nobody, and the provider saying so is the proof that it
was started. The Python packages come from PyPI. AAA throughout.
"""
from __future__ import annotations

import pytest

from conftest import docker_is_usable
from simplon.adapters import cachedir
from simplon.kernel import secrets
from simplon.manifest import context
from simplon.model import carrierspec
from simplon.tasks import carrier

pytestmark = pytest.mark.skipif(not docker_is_usable(), reason="no docker daemon here to run Pulumi on")

MACHINE = carrierspec.Proxmox(kind="lxc", endpoint="https://127.0.0.1:1", node="pve", token_from="PROXMOX", insecure=True,
                              template="local:vztmpl/deb.tar.zst", storage="local-zfs", ssh_key="ssh-ed25519 AAAA notarealkey")
LAB = carrierspec.Carrier(name="lab", proxmox=MACHINE)

#: The container finds no GitHub, as a machine whose requests are used up.
NO_GITHUB = [word for host in ("api.github.com", "github.com", "release-assets.githubusercontent.com", "get.pulumi.com")
             for word in ("--add-host", f"{host}:127.0.0.1")]


def test_the_provider_is_loaded_once_and_pulumi_asks_github_for_nothing(monkeypatch, tmp_path, capfd):
    # arrange
    monkeypatch.setattr(context, "_current", context.ProductContext("p", tmp_path, tmp_path / "p.yaml"))
    monkeypatch.setenv(cachedir.CACHE_ENV, str(tmp_path / "caches"))
    monkeypatch.setenv(carrier.PASSPHRASE_ENV, "a-passphrase-for-the-test")
    monkeypatch.setattr(secrets, "_roles", {})
    monkeypatch.setattr(secrets, "_values", {})
    for name in (carrier.CARRIER_TOKEN_ENV, carrier.PULUMI_PASSPHRASE_ENV):
        monkeypatch.setenv(name, "")  # `_pulumi` sets them for this process
    stream = carrier.run.stream
    monkeypatch.setattr(carrier.run, "stream", lambda argv: stream([*argv[:2], *NO_GITHUB, *argv[2:]]))

    # act
    provider = carrier._provider()
    assert provider is not None
    loaded = provider.stat().st_mtime_ns
    monkeypatch.setattr(carrier.fetch, "download", lambda *a, **k: pytest.fail("loaded a second time"))
    again = carrier._provider()
    rc = carrier._pulumi(LAB, MACHINE, "root@pam!t=00000000-0000-0000-0000-000000000000", carrier.render(LAB, tmp_path),
                         tmp_path / "state", "lab", provider=provider)

    # assert: the provider runs and does not reach Proxmox
    said = "".join(capfd.readouterr())
    assert again == provider and provider.stat().st_mtime_ns == loaded
    assert rc != 0 and "127.0.0.1:1" in said and "connection refused" in said, said[-3000:]
