"""The carrier's SSH host key against a REAL SSH server (si#1410): the pinned Ansible image is the client, and the server too.

LIMITS: there is no Proxmox here. What its creation log holds is written by the test, in the form Proxmox's source prints.

AAA throughout.
"""
from __future__ import annotations

import subprocess
import uuid

import pytest

from conftest import docker_is_usable
from portainerlab import docker as _docker
from simplon.manifest import context
from simplon.model import carrierspec
from simplon.tasks import carrier

pytestmark = pytest.mark.skipif(not docker_is_usable(), reason="no docker daemon here to run an SSH server on")

MACHINE = carrierspec.Proxmox(node="node1", kind="lxc", endpoint="https://pve.example.org:8006/", token_from="PROXMOX")
LAB = carrierspec.Carrier("Lab", MACHINE, carrierspec.Portainer("PORTAINER", 1))
PLAY = "- hosts: carrier\n  gather_facts: false\n  vars_files: [manifest_vars.yml]\n  tasks:\n    - ansible.builtin.ping:\n"


@pytest.fixture
def server(monkeypatch, tmp_path):
    """Starts an SSH server with a host key of its own and says where; the one before it goes."""
    name = f"si1410{uuid.uuid4().hex[:6]}"
    made = _docker("run", "--rm", carrier.ANSIBLE_IMAGE, "sh", "-c",
                   "ssh-keygen -q -t ed25519 -N '' -f /k && cat /k && echo ==== && cat /k.pub")
    private, public = made.split("====\n")
    monkeypatch.setenv(carrier.SSH_PRIVATE_KEY_ENV, private.strip())
    monkeypatch.setenv("PORTAINER_PASSWORD", "a-long-enough-password")
    monkeypatch.setattr(context, "_current", context.ProductContext("p", tmp_path, tmp_path / "p.yaml"))
    monkeypatch.setattr(carrier, "playbook", lambda *_: PLAY)
    monkeypatch.setattr(carrier.proxmoxapi, "container_id", lambda *a, **k: 100)

    def start() -> tuple[str, str]:
        subprocess.run(["docker", "rm", "-f", name], capture_output=True, timeout=60)
        _docker("run", "-d", "--name", name, carrier.ANSIBLE_IMAGE, "sh", "-c",
                f"passwd -u root; mkdir -p /root/.ssh && echo '{public.strip()}' > /root/.ssh/authorized_keys && "
                "ssh-keygen -A && exec /usr/sbin/sshd -D -e -o PerSourcePenalties=no")  # so many scans in a row it refuses
        address = _docker("inspect", "-f", "{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}", name).strip()
        carrier._presented_keys(address)
        shown = _docker("exec", name, "ssh-keygen", "-lf", "/etc/ssh/ssh_host_ed25519_key.pub")
        return address, shown.split()[1]

    yield start
    subprocess.run(["docker", "rm", "-f", name], capture_output=True, timeout=60)


def test_the_play_reaches_the_container_it_knows_and_no_other(server, monkeypatch, tmp_path):
    # arrange: a container whose key Proxmox wrote into its log
    address, made = server()
    monkeypatch.setattr(carrier.proxmoxapi, "created_keys", lambda *a, **k: frozenset({made}))

    def run() -> tuple[int, int]:
        return (carrier._recognise(LAB, MACHINE, "tok", "", address, tmp_path, tmp_path),
                carrier._ansible(LAB, address, tmp_path, 9443, mint=False))

    # act / assert: the first run, and a second one
    assert run() == (0, 0)
    assert run() == (0, 0)

    # act: another machine answers there. ssh itself refuses it too, with the key the kernel left
    address, _other = server()
    assert run()[0] == 1
    assert run()[1] != 0

    # act: rebuilt on purpose
    (tmp_path / carrier.STATE_DIR / "Lab.known_hosts").unlink()
    assert run()[0] == 1, "Proxmox made another key than this one"
    monkeypatch.setattr(carrier.proxmoxapi, "created_keys", lambda *a, **k: frozenset({_other}))
    assert run() == (0, 0)
