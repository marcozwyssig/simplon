"""What the kernel reads from Proxmox around a carrier (si#5): it changes nothing there.

WHY THIS MODULE IS SMALL ON PURPOSE. Making the carrier is Pulumi's job and configuring it is Ansible's;
neither is reimplemented here. What is here is the check that turns a failure arriving three minutes
into a provider run into a refusal that names a line in a file.

THE DEFECT IT EXISTS FOR, MEASURED ON 2026-09-14 against a real cluster. `/nodes/pve-2/storage` lists
`local-lvm`. Creating a container on it answers:

    received an HTTP 500 response - Reason: storage 'local-lvm' is not available on node 'pve-2'

Both are true. The storage is DEFINED cluster-wide and restricted to another node, so the node's own
listing carries it with `active: 0, enabled: 0`. A listing that includes what cannot be used is this
repository's recurring defect wearing an inventory's clothes: the answer cannot tell "this node has it"
from "this node knows of it".

The same call answers the question properly, and it is three fields away: `enabled`, `active`, and
whether `content` carries `rootdir`. Asked here, before anything runs, the operator gets the storages
their node really offers instead of an HTTP 500 out of a provider's belly.

`urllib` FROM THE STANDARD LIBRARY, the same decision `portainer.py` records: the orchestrator has to
run on a host that has nothing but Python.
"""
from __future__ import annotations

import http.client
import json
import re
import ssl
import urllib.error
import urllib.parse
import urllib.request
from typing import NamedTuple

#: What a carrier's disk needs the storage to serve. Proxmox spells a container's root filesystem
#: `rootdir`; `images` is for VM disks and is NOT a substitute - a storage offering only `images` will
#: refuse an LXC.
ROOTDIR = "rootdir"

_TIMEOUT_S = 20.0

#: OpenSSL's X509_V_ERR_HOSTNAME_MISMATCH and X509_V_ERR_IP_ADDRESS_MISMATCH.
_OTHER_NAME = (62, 64)


class ProxmoxError(RuntimeError):
    """A failure the caller can print as a sentence, not as a traceback."""


class Forbidden(ProxmoxError):
    """Proxmox answered, and this token may not see it (403)."""


class Storage(NamedTuple):
    """One storage as the NODE reports it - not as the cluster defines it, which is the difference this
    module exists for."""

    name: str
    content: tuple[str, ...]
    enabled: bool
    active: bool

    @property
    def serves_containers(self) -> bool:
        return self.enabled and self.active and ROOTDIR in self.content


def _context(insecure: bool, ca: str) -> ssl.SSLContext | None:
    """The TLS context, and `None` means the default one WITH verification.

    A fresh Proxmox answers with a self-signed certificate, so `insecure` is real and a carrier may
    declare it. It is never the default: a kernel that turned verification off for everybody would be
    deciding something a product has to say in its own file, where a reviewer sees it.

    `ca` is the file of an authority trusted beside the system's (si#1410). WITHOUT THE STRICT CHECK Python 3.13 made the
    default, measured: it refuses an authority whose certificate has no key usage, and the one Proxmox makes for itself has
    none. The signature, the dates and the name are checked as before.
    """
    if not insecure and not ca:
        return None
    if ca:
        named = ssl.create_default_context()
        named.verify_flags &= ~ssl.VERIFY_X509_STRICT
        named.load_verify_locations(ca)
        return named
    context = ssl.create_default_context()
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    return context


def no_authority(ca: str) -> str:
    """Why this file names no certificate authority, or nothing when it does."""
    try:
        _context(False, ca)
    except (OSError, ValueError) as error:
        return str(error)
    return ""


def _get(endpoint: str, token: str, path: str, *, insecure: bool, ca: str = "") -> object:
    """One authenticated GET against the Proxmox API, with the failure said in words.

    The token NEVER reaches a command line - it is a header on a request this process makes, which is
    `credentials.py`'s rule at the one place in this kernel that talks to Proxmox at all.

    EVERY FAILURE LEAVES AS `ProxmoxError`, because that is all the callers catch (si#657). urllib wraps
    only the sending of the request in `URLError`; a timeout or a broken connection while the answer is
    READ arrives bare (`TimeoutError`, `IncompleteRead`, `ConnectionResetError`), and so does a body
    that is not the API's JSON object. Measured against real local listeners in `test_proxmoxapi.py`.
    """
    url = f"{endpoint.rstrip('/')}/api2/json{path}"
    request = urllib.request.Request(url, headers={"Authorization": f"PVEAPIToken={token}"})
    try:
        with urllib.request.urlopen(request, timeout=_TIMEOUT_S,
                                    context=_context(insecure, ca)) as response:
            body = response.read()
    except urllib.error.HTTPError as error:
        if error.code == 401:
            raise ProxmoxError(
                f"{endpoint} refused the token (401). The token is read from the environment, not from "
                f"the manifest - check the prefix the carrier declares and that both halves are "
                f"exported") from None
        kind = Forbidden if error.code == 403 else ProxmoxError
        raise kind(f"{endpoint} answered {error.code} for {path}: {error.reason}") from None
    except urllib.error.URLError as error:
        if getattr(error.reason, "verify_code", 0) in _OTHER_NAME:
            raise ProxmoxError(
                f"{endpoint} showed a certificate for another name: {error.reason}. Its authority is known; write a name into "
                f"`endpoint:` on the carrier's `proxmox:` that the certificate is for") from None
        raise ProxmoxError(
            f"{endpoint} could not be reached: {error.reason}. If it is the certificate, name the file of the authority "
            f"that signed it with `ca_file:` on the carrier's `proxmox:`; `insecure: true` skips the check") from None
    except TimeoutError:
        raise ProxmoxError(
            f"{endpoint} did not answer within {_TIMEOUT_S}s for {path}. Check that the endpoint is the "
            f"node's API port (8006) and that the node is up, then rerun") from None
    except (http.client.HTTPException, OSError) as error:
        raise ProxmoxError(
            f"{endpoint} broke off its answer for {path} ({type(error).__name__}: {error}). Nothing "
            f"was read; rerun, and if it repeats, check what sits between here and the node") from None
    try:
        answer = json.loads(body)
    except ValueError:
        raise ProxmoxError(
            f"{endpoint} answered {path} with something that is not JSON. The endpoint has to be the "
            f"Proxmox API itself (it serves /api2/json), not a proxy or login page in front of "
            f"it") from None
    if not isinstance(answer, dict):
        raise ProxmoxError(
            f"{endpoint} answered {path} with JSON that is not a JSON object. The endpoint has to be "
            f"the Proxmox API itself (it serves /api2/json)")
    return answer.get("data")


def storages(endpoint: str, token: str, node: str, *, insecure: bool, ca: str = "") -> list[Storage]:
    """Every storage the NODE reports, with the three fields that decide whether it can be used."""
    raw = _get(endpoint, token, f"/nodes/{node}/storage", insecure=insecure, ca=ca)
    if not isinstance(raw, list):
        raise ProxmoxError(f"{endpoint} did not answer with a storage list for node '{node}'")
    found = []
    for entry in raw:
        if not isinstance(entry, dict):
            continue
        found.append(Storage(
            name=str(entry.get("storage", "")),
            content=tuple(str(entry.get("content", "")).split(",")),
            enabled=bool(entry.get("enabled", 0)),
            active=bool(entry.get("active", 0)),
        ))
    return found


def check_storage(endpoint: str, token: str, node: str, storage: str, *, insecure: bool, ca: str = "") -> None:
    """Refuse HERE if the carrier's storage is not one this node can put a container on.

    Named rather than boolean: the operator is told which storages the node really offers, because the
    next thing they have to do is choose one, and a bare "not available" sends them to the web
    interface to find out what is.
    """
    found = storages(endpoint, token, node, insecure=insecure, ca=ca)
    usable = [s.name for s in found if s.serves_containers]
    if storage in usable:
        return
    known = next((s for s in found if s.name == storage), None)
    if known is None:
        raise ProxmoxError(
            f"node '{node}' has no storage '{storage}'. It offers {', '.join(usable) or 'none'} for "
            f"containers")
    raise ProxmoxError(
        f"node '{node}' knows storage '{storage}' but cannot put a container on it "
        f"(enabled={known.enabled}, active={known.active}, content={','.join(known.content)}). A "
        f"storage defined for another node is listed here all the same. It offers "
        f"{', '.join(usable) or 'none'} for containers")


def container_id(endpoint: str, token: str, node: str, name: str, *, insecure: bool, ca: str = "") -> int:
    """The vmid of the container with this hostname on this node, or 0.

    BY NAME AND NOT BY ID, because an id is not something a manifest can carry: Proxmox allocates it.
    The carrier's name is what a person typed, so it is what this looks for. PROXMOX DOES NOT KEEP A NAME UNIQUE: of two
    with the same one this is the first in its list, and `named` is what keeps the kernel from making a second.
    """
    raw = _get(endpoint, token, f"/nodes/{node}/lxc", insecure=insecure, ca=ca)
    if not isinstance(raw, list):
        return 0
    for entry in raw:
        if isinstance(entry, dict) and str(entry.get("name", "")) == name:
            return int(entry.get("vmid", 0))
    return 0


def named(endpoint: str, token: str, node: str, name: str, *, insecure: bool, ca: str = "") -> list[tuple[int, str]]:
    """Every container with this name that the token sees, as its number and its node.

    The node's own list is always asked. The cluster's comes on top when Proxmox gives it: it names the other nodes, and
    lags some seconds behind.
    """
    own = _get(endpoint, token, f"/nodes/{node}/lxc", insecure=insecure, ca=ca)
    if not isinstance(own, list):
        raise ProxmoxError(f"{endpoint} did not answer with the containers of node '{node}'")
    try:
        everywhere = _get(endpoint, token, "/cluster/resources?type=vm", insecure=insecure, ca=ca)
    except ProxmoxError:
        everywhere = None
    found = [{**entry, "node": node} for entry in own if isinstance(entry, dict)]
    if isinstance(everywhere, list):
        found += [entry for entry in everywhere if isinstance(entry, dict) and entry.get("type") == "lxc"]
    return sorted({(int(entry.get("vmid", 0)), str(entry.get("node", ""))) for entry in found if entry.get("name") == name})


def address(endpoint: str, token: str, node: str, vmid: int, *, insecure: bool, ca: str = "") -> str:
    """The container's own IPv4, without the mask, or "".

    A container on DHCP has no address any manifest could carry and the node is the only thing that
    knows it. `lo` is skipped for the obvious reason; an interface that has not come up yet reports
    nothing at all, which is why the empty string is a real answer here rather than a failure - the
    caller says "not yet" and means it.
    """
    raw = _get(endpoint, token, f"/nodes/{node}/lxc/{vmid}/interfaces", insecure=insecure, ca=ca)
    if not isinstance(raw, list):
        return ""
    for entry in raw:
        if not isinstance(entry, dict) or entry.get("name") == "lo":
            continue
        inet = str(entry.get("inet", ""))
        if inet:
            return inet.split("/")[0]
    return ""


#: How Proxmox writes the fingerprint of each host key it makes into the log of the container's creation.
_MADE_KEY = re.compile(r"^done: (SHA256:[0-9A-Za-z+/]{43})(?:\s|$)")


def created_keys(endpoint: str, token: str, node: str, vmid: int, *, insecure: bool, ca: str = "") -> frozenset[str]:
    """The fingerprints of the SSH host keys Proxmox made for this container, from the log of its creation (si#1410).

    None when there is no such log: Proxmox removes old ones, and a token without Sys.Audit on the node is shown only the
    tasks it started itself, or refused. A server that fails is an error and not a missing log. READ OFF PROXMOX'S OWN SOURCE and not measured against one: `PVE::LXC::Setup` makes new keys
    in every container it creates and prints `done: SHA256:... root@<name>` for each.
    """
    query = f"vmid={vmid}&typefilter=vzcreate&source=all"
    try:
        tasks = _get(endpoint, token, f"/nodes/{node}/tasks?{query}", insecure=insecure, ca=ca)
        created = [task for task in tasks if isinstance(task, dict)] if isinstance(tasks, list) else []
        if not created:
            return frozenset()
        last = str(max(created, key=lambda task: int(task.get("starttime") or 0)).get("upid", ""))
        # 50 lines is what Proxmox gives unasked, and the keys stand at the end
        lines = _get(endpoint, token, f"/nodes/{node}/tasks/{urllib.parse.quote(last, safe='')}/log?limit=10000",
                     insecure=insecure, ca=ca)
    except Forbidden:
        return frozenset()
    texts = [str(line.get("t", "")) for line in lines if isinstance(line, dict)] if isinstance(lines, list) else []
    return frozenset(found.group(1) for found in map(_MADE_KEY.match, texts) if found)


class Firewall(NamedTuple):
    """The firewall of one container as Proxmox holds it (si#1409): its options, which interfaces ask for it, its rules."""

    options: dict[str, str]
    interfaces: dict[str, bool]
    rules: tuple[dict, ...]

    @property
    def in_force(self) -> bool:
        """Whether it filters somewhere, as far as the container decides that; the datacenter's switch comes on top."""
        return any(self.interfaces.values()) and self.options.get("enable") == "1"


def firewall(endpoint: str, token: str, node: str, vmid: int, *, insecure: bool, ca: str = "") -> Firewall:
    """What stands in the firewall of this container. Reading it takes VM.Audit on it."""
    at = f"/nodes/{node}/lxc/{vmid}"
    options, rules, config = (_get(endpoint, token, f"{at}{path}", insecure=insecure, ca=ca)
                              for path in ("/firewall/options", "/firewall/rules", "/config"))
    if not isinstance(options, dict) or not isinstance(rules, list) or not isinstance(config, dict):
        raise ProxmoxError(f"{endpoint} did not answer with the firewall of container {vmid} on node '{node}'")
    return Firewall({str(key): str(value) for key, value in options.items() if key != "digest"},
                    {str(key): "firewall=1" in str(value).split(",") for key, value in sorted(config.items())
                     if re.fullmatch(r"net\d+", str(key))}, tuple(rules))


def datacenter_firewall(endpoint: str, token: str, *, insecure: bool, ca: str = "") -> bool:
    """Whether the firewall is on for the datacenter, without which no container's applies. Takes Sys.Audit on `/`."""
    options = _get(endpoint, token, "/cluster/firewall/options", insecure=insecure, ca=ca)
    if not isinstance(options, dict):
        raise ProxmoxError(f"{endpoint} did not answer with the options of the datacenter's firewall")
    return str(options.get("enable", 0)) == "1"
