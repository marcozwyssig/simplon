"""`deploy:carrier` - make the thing an environment stands on (si#5).

WHAT THIS IS AND WHAT IT IS NOT. It is a translation, not an invention: two programs that were driven
by hand against a real Proxmox on 2026-09-14/15 are rendered here from the `carriers:` section and run
in pinned containers. Nothing below was written ahead of a measurement.

    pulumi/pulumi-python  ->  the LXC on Proxmox              (the goal, and its state)
    alpine/ansible        ->  Docker and a pinned Portainer,  (the steps, over SSH)
                             and/or a pinned actions runner (si#781)

WHY TWO TOOLS AND NOT ONE, which is the owner's decision of 2026-09-14 and worth the sentence: Pulumi
describes a GOAL and keeps state, so idempotence is the tool's problem rather than ours; Ansible
describes STEPS and keeps none, which is what configuring a running machine actually is. Each was chosen
for the half it is good at.

WHY PULUMI AND NOT TERRAFORM, also decided rather than assumed: `pulumi-proxmoxve` is the bridged
`bpg/proxmox` provider - the same resources - but the program is PYTHON, so `test typecheck-python`,
the suite and `surface.py` reach it. HCL would be a second language in the tree that no check here can
read.

WHY BOTH TOOLS COME IN CONTAINERS: the guiding idea recorded on si#5 - *"auf Docker-Basis, so wie
docs:render und docs:site ihre Werkzeuge mitbringen, statt sie auf der Maschine vorauszusetzen"*. Both
images are PINNED for `docker.pinned_image`'s reason, one level up: an unpinned toolchain means the same
command builds something different next month.

THE COMMAND SITS UNDER `deploy` AND NOT UNDER `support` (owner, 2026-09-14), which took back an earlier
placement and dissolved the whole conflict: setting a carrier up needs the environment, `support` is
environment-less by taxonomy, and `deploy` is already environment-first. No taxonomy change, no
environment variable as a back door, no seventh group.

WHAT THE STATE IS AND WHY IT IS COMMITTED. Pulumi's self-managed backend writes one JSON file, and it
goes into the product's tree (owner decision, "in git, mit Messung"). The measurement was taken against
a real run: the provider marks `apiToken` and `password` secret, so both are `v1:...` ciphertext in the
file, while the LXC resource marks NOTHING - so a container created with a PASSWORD would put it there
in clear text. `check_no_password` holds the condition the decision rests on.
"""
from __future__ import annotations

import base64
import contextlib
import hashlib
import json
import os
import re
import shutil
import socket
import sys
import time
from dataclasses import replace
from pathlib import Path
from typing import Callable, Iterator, Mapping

from simplon.model import carrierspec
from simplon.manifest import context, environments
from simplon.adapters import (cachedir, carriernexus, carrierproxy, checksum, docker, fetch, hostpath, nexusapi, nexusclient,
                              pins, portainer)
from simplon.kernel import log, run, secrets, steps
from simplon.tasks import proxmoxapi

#: The two toolchains, pinned. Bump them deliberately, the way `DOCKER_CLI_VERSION` is bumped.
PULUMI_IMAGE = pins.image("pulumi")
ANSIBLE_IMAGE = pins.image("ansible")

#: Pulumi's Proxmox provider (si#1413): one version for its package in `REQUIREMENTS` and for its program, whose release file
#: is pinned per platform of the container. Both digests are what GitHub and the release's own checksum file name. Bump all
#: three together.
PROVIDER_VERSION = "8.6.0"
PROVIDER_SHA256 = {"amd64": "889155ff911be2adc36e16dac1a379325e82269b2a601ee09f80e59b4f44b9cc",
                   "arm64": "692b5c8a09faef9f3616a2d2ad93280f2596db1f78f76ba9e31d77ab4f33736a"}
PROVIDER_RELEASES = "https://github.com/muhlba91/pulumi-proxmoxve/releases/download"

#: Where the Pulumi container finds that file.
PROVIDER_MOUNT = "/provider"

#: What Ansible puts on the carrier. Pinned here rather than fetched: the community addon downloads its
#: compose file from `downloads.portainer.io/ce-sts/`, a moving channel, which is exactly the thing a
#: pin exists to stop.
PORTAINER_IMAGE = pins.image("portainer")

#: The port Portainer answers on. A CONSTANT and not a manifest field: it is what the image listens on,
#: the same for every carrier, and a product that wanted another would be changing the image's own
#: contract. The `endpoint:` a carrier declares is Portainer's id for the Docker environment it manages,
#: which is a different number entirely - naming them apart here is what stops them being confused.
PORTAINER_PORT = carrierspec.PORTAINER_PORT

#: Where the rendered programs go - an OUTPUT, regenerated on every run, under the directory every other
#: kernel output lives in and every product already ignores.
PROGRAM_DIR = "build/carrier"

#: Where Pulumi's state goes - committed, which is the whole of the decision above. Beside the
#: deployment configuration rather than under `build/`, because it is the one thing here that must
#: survive a clean.
STATE_DIR = "deploy/carriers"

#: The passphrase Pulumi encrypts marked values with. A kernel-level variable rather than a manifest
#: field: it is about how the kernel keeps state, not about any product's Proxmox.
PASSPHRASE_ENV = "SIMPLON_STATE_PASSPHRASE"

#: The CONTENT of the private key Ansible reaches the carrier with (si#819). A content and not a path,
#: because a path is the host's and this kernel may run in a container that sees only the product root:
#: measured, `~/.ssh/id_ed25519` arrived as `/tmp/.ssh/id_ed25519` and any host path outside the root as
#: "not a file". The value crosses into the Ansible container by NAME and is written there to a tmpfs,
#: so no copy of the key lands on the host's disk.
SSH_PRIVATE_KEY_ENV = "SIMPLON_CARRIER_SSH_PRIVATE_KEY"

#: The PATH variable `SSH_PRIVATE_KEY_ENV` replaced, read only to refuse it by name (si#819). Retired
#: loudly rather than kept as an alias: one name meaning "a path or a content" is a value whose meaning
#: depends on which side of the container boundary reads it.
RETIRED_SSH_KEY_ENV = "SIMPLON_CARRIER_SSH_KEY"

#: Where the key is written INSIDE the Ansible container: a tmpfs, mode 0700, gone with the container.
KEY_DIR = "/run/simplon"

#: How the kernel knows its own rules in Proxmox (si#1409): their comment. A rule without it was made by hand.
FIREWALL_MARK = "simplon: declared in the manifest"

#: What the provider sets beside a declared firewall, measured on what it sends: it sends every option, also one nobody
#: declared. `dhcp` and `ndp` let the container keep its address.
FIREWALL_OPTIONS = {"dhcp": "1", "ndp": "1", "radv": "0", "macfilter": "1", "ipfilter": "0", "policy_out": "ACCEPT",
                    "log_level_in": "nolog", "log_level_out": "nolog"}

#: How long a changed firewall may take to apply: Proxmox looks for a change every 10 seconds (`pve-firewall`'s own source).
FIREWALL_APPLIES_S = 15.0

#: The container's SSH host key as the kernel knows it (si#1410): `<carrier>.known_hosts` beside the state, committed with it,
#: and the copy the play reads. A public key, so nothing in it is a secret.
KNOWN_HOSTS = "known_hosts"

#: How long the container's SSH may take to show its key: a container made just now is still starting.
SSH_START_S = 60.0

#: Proxmox's own suffix. `token_from: PROXMOX` therefore means `PROXMOX_API_TOKEN`, which is
#: `credentials.py`'s convention with the suffix the API's header name asks for.
TOKEN_SUFFIX = "_API_TOKEN"

#: The names the two containers read their secrets under. They are set in THIS process's environment
#: and passed through with a bare `docker run -e NAME`, so no value is ever written into a file or onto
#: a command line - `credentials.py`'s two rules, applied to the one place this kernel starts a tool
#: that needs a credential.
CARRIER_TOKEN_ENV = "CARRIER_TOKEN"
PULUMI_PASSPHRASE_ENV = "PULUMI_CONFIG_PASSPHRASE"

#: Portainer's, read off the SAME prefix its `url_from:` names: `url_from: PORTAINER` means
#: `PORTAINER_PASSWORD`. One prefix, the credentials beside it - which is what keeps a carrier from
#: needing a second field for every secret it touches.
PASSWORD_SUFFIX = "_PASSWORD"

#: What Portainer 2.45 refuses to start with. Checked here rather than left to the container, because a
#: password the daemon rejects leaves a Portainer that never initialises and then locks itself - the
#: exact trap this whole half exists to close, arriving by a different door.
MIN_PASSWORD = 12

#: The actions/runner release the runner half installs (si#781), and the sha256 of each bundle the pin
#: covers, keyed by the runner's own architecture name - the si#668 rule for every pinned download. Source
#: of the digests: measured, by downloading both bundles on 2026-11-20; they equal the digests the release
#: notes of v2.338.2 publish. Bump the version AND both digests together.
RUNNER_VERSION = "2.338.2"
RUNNER_SHA256 = {
    "x64": "baebf204307bac6193480852732f0aba2ae97b6c5597c244f4d5558390147c40",
    "arm64": "670adb2f268fe21dcbb58b3db0e0aa9d5b3bddfe2c651481336e561ff86de945",
}

#: The registration token's suffix: `runner: token_from: COCKPIT` reads `COCKPIT_RUNNER_TOKEN`.
RUNNER_TOKEN_SUFFIX = "_RUNNER_TOKEN"

#: Who the runner runs as, and where it lives. Not root: `config.sh` refuses root unless told otherwise,
#: and a job's user is the runner's user.
RUNNER_USER = "actions-runner"
RUNNER_DIR = "/opt/actions-runner"

#: The vars file beside the plays that carries every string read from the manifest, each tagged `!unsafe`
#: so Ansible takes it literally (si#782 for the directories, si#815 for the rest - `unsafe_vars`).
VARS_FILE = "manifest_vars.yml"


def _carrier_of(document: dict, env_name: str = "") -> ("tuple[environments.Environment, carrierspec.Carrier, "
                                                        "carrierspec.Proxmox | None]"):
    """The environment being targeted and the carrier it points at, or a refusal that says which is
    missing. Both halves are read from the ONE manifest, so nothing here can disagree with `support
    environments`. Handed the DOCUMENT, so the refusal census walks it (si#928). The machine is None on a carrier
    somebody else built that declares a `proxy:` (si#1338) or a `nexus:` (si#1393), which is then all there is to set up."""
    where = context.current().manifest_path.name
    declared = carrierspec.declared(document, where)

    registry = environments.parse_data(document, _backends(document))
    name = env_name or os.environ.get(context.ENVIRONMENT_ENV, "") or registry.default
    environment = registry.environments.get(name)
    if environment is None:
        log.die(f"'{name}' is not a declared environment - {where} declares: "
                f"{', '.join(sorted(registry.environments))}")
        raise SystemExit(1)
    if not environment.carrier:
        log.die(f"environment '{name}' declares no `carrier:`, so nothing says what it stands on. A "
                f"carrier is declared once under `{carrierspec.SECTION}:` and pointed at from here")
        raise SystemExit(1)
    carrier = declared[environment.carrier]
    if carrier.proxmox is None and not carrier.proxy and carrier.nexus is None:
        # si#280: a carrier may now be a Portainer somebody else built. Every other command reaching a
        # carrier goes through `carrier.portainer`; this one is the machine-maker, so it is the one
        # place the absence has to be a refusal - and it names the alternative, because the reader is
        # here by accident rather than by mistake.
        log.die(f"carrier '{carrier.name}' declares no `proxmox:`, so there is no machine for this "
                f"command to make - it names a Portainer that already exists. Deploy to it with "
                f"`deploy up` and leave the machine to whoever built it; add `proxmox:` only if you "
                f"want the kernel to create one, or `proxy: {{}}` or `nexus:` to have the shared proxy or the package server set up there")
        raise SystemExit(1)
    # The machine travels with the carrier rather than being read off it again downstream. That is
    # what makes the refusal above a NARROWING and not an assertion nobody can ever see fail: every
    # caller of this function holds a `Proxmox`, because there is no way to hold one without having
    # come past those four lines.
    return environment, carrier, carrier.proxmox


def _backends(document: dict) -> tuple[str, ...]:
    """Every backend name the document itself uses. The kernel does not own this list - a product
    registers its own implementations - so the set is read off the matrix rather than fixed here."""
    declared = environments.matrix_section(document)["environments"] or {}
    names = {str((spec or {}).get("backend", "")).strip()
             for spec in declared.values() if isinstance(spec, dict)}
    return tuple(sorted(n for n in names if n)) or ("local",)


def variables_read(document: dict) -> tuple[str, ...]:
    """Every variable NAME `up` reads out of the environment it runs in, derived from the manifest - the names
    the launcher has to forward for `deploy:carrier` on the container route (si#812, si#810's mechanism).
    They are `variable_roles`' names, so each arrives with whether it is secret (si#833)."""
    return tuple(variable_roles(document))


def variable_roles(document: dict) -> dict[str, str]:
    """Every variable NAME `up` reads, each with its role (si#812, si#833).

    Each from its reader's own helper or constant: `password_variable` (`portainer_password`),
    `runner_token_variable` (`runner_token`), `token_variable` (`_token`), `PASSPHRASE_ENV` (`_pulumi`) and
    `SSH_PRIVATE_KEY_ENV` (`private_key`, only for a carrier with something to install on the machine) -
    every one of them a secret. The
    retired `RETIRED_SSH_KEY_ENV` is not forwarded: a launcher rendered before si#819 still forwards it, and
    that is exactly the launcher whose operator needs to hear it is gone. Every environment's
    carrier counts, whatever backend drives the environment, because the launcher is rendered once for all
    of them; a carrier with no `proxmox:` reads its Portainer's address and token when it declares a `proxy:`
    (si#1338) or a `nexus:` (si#1393), and nothing otherwise, since `_carrier_of` refuses it. A carrier this document does not declare is left to `_carrier_of` to refuse.
    """
    if environments.matrix_section(document)["environments"] is None:
        return {}
    declared = carrierspec.declared(document)
    registry = environments.parse_data(document, _backends(document))
    roles: dict[str, str] = {}
    for environment in registry.environments.values():
        carrier = declared.get(environment.carrier) if environment.carrier else None
        if carrier is not None and carrier.portainer is not None and (carrier.proxy or carrier.nexus is not None):
            roles.update(portainer.target_roles(carrier.portainer.url_from))
        if carrier is not None and carrier.certificates is not None:
            roles.update({name: secrets.SECRET for name in carrier.certificates.dns_variables})
        if carrier is not None and carrier.nexus is not None:
            roles.update(carriernexus.variable_roles(carrier.nexus))
        if carrier is None or carrier.proxmox is None:
            continue
        if carrier.portainer is not None:
            roles[password_variable(carrier)] = secrets.SECRET
        if carrier.runner is not None:
            roles[runner_token_variable(carrier)] = secrets.SECRET
        if carrier.proxmox.token_from:
            roles[token_variable(carrier.proxmox)] = secrets.SECRET
        roles[PASSPHRASE_ENV] = secrets.SECRET
        if carrier.portainer is not None or carrier.runner is not None:
            roles[SSH_PRIVATE_KEY_ENV] = secrets.SECRET
    return roles


def token_variable(machine: carrierspec.Proxmox) -> str:
    """The NAME the Proxmox API token is read from: `token_from: PROXMOX` means `PROXMOX_API_TOKEN`."""
    return f"{machine.token_from}{TOKEN_SUFFIX}"


def _token(carrier: carrierspec.Carrier, machine: carrierspec.Proxmox) -> str:
    """The Proxmox API token, from the environment and never from the file."""
    if not machine.token_from:
        log.die(f"carrier '{carrier.name}' declares no `token_from:`, so nothing says which environment "
                f"variable holds the API token. It is a PREFIX: `token_from: PROXMOX` reads "
                f"PROXMOX{TOKEN_SUFFIX}")
        raise SystemExit(1)
    variable = token_variable(machine)
    token = secrets.read(variable)
    if not token:
        log.die(f"{variable} is not set, so carrier '{carrier.name}' cannot reach "
                f"{machine.endpoint or 'Proxmox'}. Export it; it may not be written into the "
                f"manifest, which is why the manifest has no field for it")
        raise SystemExit(1)
    return token


def _declared_portainer(carrier: carrierspec.Carrier) -> carrierspec.Portainer:
    """The carrier's Portainer half, for the paths that only run when it has one.

    A function rather than an `assert` or a `# type: ignore`, because the two callers below are reached
    only after `up` has checked - and a reader arriving at either of them should be told that, not left
    to trust it. If it ever raises, the branch in `up` has been lost.
    """
    if carrier.portainer is None:
        raise ValueError(
            f"carrier '{carrier.name}' declares no `portainer:`, so nothing here applies to it - this "
            f"path is only reached for a carrier that declares one")
    return carrier.portainer


def password_variable(carrier: carrierspec.Carrier) -> str:
    """The NAME the Portainer admin password is read from: `url_from: HAUS` means `HAUS_PASSWORD`."""
    return f"{_declared_portainer(carrier).url_from}{PASSWORD_SUFFIX}"


def portainer_password(carrier: carrierspec.Carrier) -> str:
    """The Portainer admin password, from the environment and never from the file.

    IT IS NOT OPTIONAL, and that is the measurement rather than a preference: a Portainer started without
    one locks itself five minutes later and then wants a setup token out of its own log. Refusing here
    beats delivering a carrier whose Portainer nobody can ever log into.

    Only asked of a carrier that DECLARES a Portainer (si#258). A carrier with no `portainer:` block gets
    no playbook, so there is no admin account to be locked out of and nothing to ask for.
    """
    variable = password_variable(carrier)
    password = secrets.read(variable)
    if not password:
        log.die(f"{variable} is not set. Portainer needs an admin password AT START - one that gets it "
                f"later does not exist, because an uninitialised instance locks itself after five "
                f"minutes. It is read from the environment; the manifest has no field for it")
        raise SystemExit(1)
    if len(password) < MIN_PASSWORD:
        log.die(f"{variable} is {len(password)} characters; Portainer wants at least {MIN_PASSWORD} and "
                f"refuses to start otherwise - which would leave exactly the uninitialised instance this "
                f"check exists to prevent")
        raise SystemExit(1)
    return password


def _declared_runner(carrier: carrierspec.Carrier) -> carrierspec.Runner:
    """The carrier's runner half, for the paths that only run when it has one - `_declared_portainer`'s
    reason, for the other half."""
    if carrier.runner is None:
        raise ValueError(
            f"carrier '{carrier.name}' declares no `runner:`, so nothing here applies to it - this path is "
            f"only reached for a carrier that declares one")
    return carrier.runner


def runner_token_variable(carrier: carrierspec.Carrier) -> str:
    """The NAME the registration token is read from - a name, which may be rendered and logged."""
    return f"{_declared_runner(carrier).token_from}{RUNNER_TOKEN_SUFFIX}"


def runner_token(carrier: carrierspec.Carrier) -> str:
    """The runner's registration token, from the environment and never from the file (si#781).

    Asked BEFORE the machine is made, like the Portainer password: a carrier created and then left
    without the runner it declares is a half-done outcome nobody asked for. A re-run asks for it too,
    although a runner that is already registered does not use it - the kernel cannot know that before it
    has reached the machine.
    """
    variable = runner_token_variable(carrier)
    token = secrets.read(variable)
    if not token:
        repository = _declared_runner(carrier).repository
        log.die(f"{variable} is not set, so the runner on carrier '{carrier.name}' cannot register on "
                f"{repository}. Export a registration token - `gh api -X POST "
                f"repos/{repository}/actions/runners/registration-token --jq .token` makes one, valid "
                f"for an hour. It is read from the environment; the manifest has no field for it")
    return token


#: The line every private key format Ansible's ssh reads starts with: OpenSSH's own, and PEM's RSA, EC,
#: PKCS#8 and encrypted PKCS#8.
_PRIVATE_KEY_BEGIN = re.compile(r"^-----BEGIN [A-Z ]*PRIVATE KEY-----$", re.MULTILINE)


def private_key(carrier: carrierspec.Carrier) -> None:
    """Check the private key's CONTENT in `SSH_PRIVATE_KEY_ENV` and leave it normalised in this process's
    environment, where `_ansible`'s bare `docker run -e NAME` takes it from (si#819). Never prints it.

    Asked BEFORE the machine is made, like the Portainer password: until si#819 the key was checked after
    `_pulumi`, so a missing key cost a whole LXC creation before it was reported.

    Normalised because two spellings an operator really produces fail on the far side with a message that
    names neither, both measured against `alpine/ansible:2.21.0`: CRLF line ends (a Windows editor, a
    pasted secret) give ssh-keygen's "error in libcrypto: unsupported", and a missing final newline - which
    is what `"$(cat key)"` hands over - gives the same. The container writes the value with a newline of
    its own, so trailing whitespace is stripped here and LF is the only line end.
    """
    fill = f'{SSH_PRIVATE_KEY_ENV}="$(cat ~/.ssh/id_ed25519)"'
    value = secrets.read(SSH_PRIVATE_KEY_ENV)
    if not value.strip():
        retired = os.environ.get(RETIRED_SSH_KEY_ENV, "")
        if retired:
            log.die(f"{RETIRED_SSH_KEY_ENV} is retired (si#819): it named a PATH, which the kernel cannot "
                    f"read when it runs in a container that sees only the product root. Export the key's "
                    f"CONTENT instead - {fill} - and unset {RETIRED_SSH_KEY_ENV}. A launcher rendered "
                    f"before si#819 does not forward the new name: re-render it")
        log.die(f"{SSH_PRIVATE_KEY_ENV} is not set, so nothing could be installed on carrier "
                f"'{carrier.name}'. It holds the CONTENT of the private key whose public half the carrier "
                f"declares - {fill} - and is read from the environment; the manifest has no field for it")
    if not _PRIVATE_KEY_BEGIN.search(value.replace("\r\n", "\n")):
        log.die(f"{SSH_PRIVATE_KEY_ENV} holds no private key: it has no `-----BEGIN ... PRIVATE KEY-----` "
                f"line. It takes the key's CONTENT, not its path and not its public half - {fill}")
    os.environ[SSH_PRIVATE_KEY_ENV] = value.replace("\r\n", "\n").strip()


def check_no_password(machine: carrierspec.Proxmox) -> None:
    """THE CONDITION THE COMMITTED STATE RESTS ON, held rather than remembered.

    Measured 2026-09-14 against the provider and confirmed 2026-09-15 against a real run: Pulumi
    encrypts only what is MARKED secret, the provider marks its own `apiToken` and `password`, and the
    container resource marks nothing at all. So a carrier created with a root password puts that
    password into a file this kernel then asks the product to commit.

    The manifest has no `password:` key, so this cannot be reached from a document today - it is here
    because the field it guards against is one line away in the provider, and a future carrier growing
    one would otherwise quietly undo the decision that the state may be committed.
    """
    if getattr(machine, "password", ""):
        log.die(f"this carrier sets a password on the container. Pulumi encrypts only "
                f"MARKED values and the container resource marks none, so that password would stand in "
                f"clear text in the committed state. Use `ssh_key:` - a public key is not a secret")
        raise SystemExit(1)


PROGRAM = '''"""GENERATED by `deploy carrier` - do not edit. The carrier this environment stands on."""
import json
import os

import pulumi
import pulumi_proxmoxve as proxmox

# Empty for a carrier that declares no `firewall:`.
firewall = json.loads(os.environ.get("CARRIER_FIREWALL", "{}"))

provider = proxmox.Provider(
    "proxmox",
    endpoint=os.environ["CARRIER_ENDPOINT"],
    api_token=os.environ["CARRIER_TOKEN"],
    insecure=os.environ.get("CARRIER_INSECURE") == "1",
)

container = proxmox.ContainerLegacy(
    "carrier",
    node_name=os.environ["CARRIER_NODE"],
    description="simplon carrier",
    unprivileged=True,
    # `nesting` AND NOT `keyctl`, measured rather than copied from a runbook. Proxmox refuses every
    # feature flag except nesting to an API token - HTTP 403, "only allowed for root@pam" - and Docker
    # does not need the other one: Debian 13, kernel 7.0, overlay2, cgroup v2, `docker run hello-world`
    # green with nesting alone.
    features=proxmox.ContainerLegacyFeaturesArgs(nesting=True),
    operating_system=proxmox.ContainerLegacyOperatingSystemArgs(
        template_file_id=os.environ["CARRIER_TEMPLATE"], type="debian"),
    disk=proxmox.ContainerLegacyDiskArgs(
        datastore_id=os.environ["CARRIER_STORAGE"], size=int(os.environ["CARRIER_DISK"])),
    memory=proxmox.ContainerLegacyMemoryArgs(dedicated=int(os.environ["CARRIER_MEMORY"])),
    cpu=proxmox.ContainerLegacyCpuArgs(cores=int(os.environ["CARRIER_CORES"])),
    initialization=proxmox.ContainerLegacyInitializationArgs(
        hostname=os.environ["CARRIER_HOSTNAME"],
        ip_configs=[proxmox.ContainerLegacyInitializationIpConfigArgs(
            ipv4=proxmox.ContainerLegacyInitializationIpConfigIpv4Args(address="dhcp"))],
        # A PUBLIC KEY AND NO PASSWORD. The container resource marks nothing secret, so a password here
        # would sit in clear text in the state this product commits.
        user_account=proxmox.ContainerLegacyInitializationUserAccountArgs(
            keys=[os.environ["CARRIER_SSH_KEY"]]),
    ),
    network_interfaces=[proxmox.ContainerLegacyNetworkInterfaceArgs(
        name="eth0", bridge="vmbr0", firewall=True if firewall else None)],
    started=True,
    # UNDECLARED IS LEFT ALONE. Without this, measured, a switch set by hand in Proxmox went off again: not in the next
    # run but in the one after any change of the container, because only then has the state seen it.
    opts=pulumi.ResourceOptions(
        provider=provider, ignore_changes=None if firewall else ["networkInterfaces[0].firewall"]),
)

if firewall:
    # THE RULES BEFORE THE SWITCH, so there is no moment that lets nobody in. KEPT IN PROXMOX when the declaration goes:
    # the provider would delete the rules and leave the switch on, measured, and that shuts everybody out. MADE ANEW with a
    # rebuilt container: the provider would look for the old one's rules in it, fail, and leave both containers (measured).
    rules = proxmox.firewall.RulesLegacy(
        "rules", node_name=os.environ["CARRIER_NODE"], container_id=container.vm_id,
        rules=[proxmox.firewall.RulesLegacyRuleArgs(
            type="in", action="ACCEPT", proto="tcp", dport=str(port), source=source, comment=firewall["mark"])
            for port, source in firewall["rules"]],
        opts=pulumi.ResourceOptions(provider=provider, retain_on_delete=True, replace_on_changes=["containerId"]))
    proxmox.firewall.OptionsLegacy(
        "options", node_name=os.environ["CARRIER_NODE"], container_id=container.vm_id,
        enabled=firewall["on"], input_policy="DROP", output_policy="ACCEPT", dhcp=True, ndp=True, radv=False,
        opts=pulumi.ResourceOptions(
            provider=provider, depends_on=[rules], retain_on_delete=True, replace_on_changes=["containerId"]))

pulumi.export("vm_id", container.vm_id)
'''

PROJECT = '''name: simplon-carrier
runtime:
  name: python
  options:
    virtualenv: ""
description: GENERATED by `deploy carrier` - do not edit
'''

REQUIREMENTS = f'''pulumi>=3.284.0,<4
pulumi-proxmoxve=={PROVIDER_VERSION}
'''

PLAYBOOK = '''# GENERATED by `deploy carrier` - do not edit.
#
# NO COMPOSE, measured: Debian 13 carries only `docker-compose` v1 and answers `docker compose version`
# with "'compose' is not a docker command". Portainer is ONE container, so an orchestrator for it would
# be a dependency bought for nothing - and the community addon that uses one also fetches its file from
# a moving channel, which is what the pin below exists to avoid.
- name: A Proxmox container becomes a Portainer carrier
  hosts: carrier
  gather_facts: true
  vars:
    portainer_image: {image}
    portainer_port: {port}
    # READ FROM THE ENVIRONMENT, NOT WRITTEN HERE. The first version interpolated the password
    # into this file, which the kernel then wrote into `build/` at mode 0644 - the exact defect
    # `credentials.py` exists for, committed by the code that cites it. The rendered playbook now
    # carries no secret at all. The NAME is read (si#802): `<url_from>_PASSWORD`, the one variable
    # the kernel checked and forwarded. A fixed name read an empty string beside any other `url_from`.
    # The name is a VARIABLE and not spliced in here (si#815): spliced, a `url_from` holding `') }}{{`
    # closed the lookup and ran whatever followed on the controller.
    portainer_password: "{{{{ lookup('env', portainer_password_variable) }}}}"
  # Every value read from the manifest (si#782, si#815) - `carrier_directories`, the `directories:` of
  # every environment on this carrier, and `portainer_password_variable` - written by the kernel beside
  # this file with every value tagged `!unsafe`, so a manifest string is data and never a piece of the
  # playbook, and Ansible does not template it. The manifest already refuses any path outside a strict
  # character set; for a path the tag is the second wall, not the first.
  vars_files:
    - {vars_file}

  tasks:
    # FIRST, as the runner play's token check is (si#820). Measured with the pinned image before it
    # existed: a `url_from:` with a space in it made the lookup above read nothing while the kernel's
    # own check had seen the variable set, and the play wrote an EMPTY admin password and went on. The
    # prefix is refused at load now; this is what says so if the read comes back empty by any other
    # road. Not `no_log`: it reads only the length, and its message is the variable's name.
    - name: The admin password reached the play
      ansible.builtin.fail:
        msg: "{{{{ portainer_password_variable }}}} is empty inside the play, so Portainer would start with an empty admin password"
      when: portainer_password | length == 0

    - name: Docker is installed
      ansible.builtin.apt:
        name: docker.io
        state: present
        update_cache: true

    - name: The Docker daemon is running and enabled
      ansible.builtin.systemd_service:
        name: docker
        state: started
        enabled: true

    # BEFORE ANY STACK BINDS THEM (si#782). Docker creates a missing bind source itself, as root, and a
    # service running as uid 1000 then dies with "unable to open database file". What is not declared
    # is omitted rather than defaulted: an entry without `mode:` leaves the mode alone.
    #
    # THE PARENTS FIRST, AND PLAIN. Measured 2026-11-20 with this image: `file` creating
    # /srv/app/test/data in one step gives the missing /srv/app the DECLARED owner and mode as well -
    # a statement about a directory the manifest never named, shared by every environment below it.
    - name: The parents of those directories are there, as the system makes them
      ansible.builtin.file:
        path: "{{{{ item.path | dirname }}}}"
        state: directory
      loop: "{{{{ carrier_directories }}}}"

    - name: The directories the stacks bind are there, with their owner and mode
      ansible.builtin.file:
        path: "{{{{ item.path }}}}"
        state: directory
        owner: "{{{{ item.owner | default(omit) }}}}"
        group: "{{{{ item.group | default(omit) }}}}"
        mode: "{{{{ item.mode | default(omit) }}}}"
      loop: "{{{{ carrier_directories }}}}"

    - name: The pinned Portainer image is present
      ansible.builtin.command:
        cmd: "docker image inspect {{{{ portainer_image }}}}"
      register: image_present
      changed_when: false
      failed_when: false

    - name: Pull it when it is not
      ansible.builtin.command:
        cmd: "docker pull {{{{ portainer_image }}}}"
      when: image_present.rc != 0

    # THE ADMIN PASSWORD, WRITTEN BEFORE PORTAINER STARTS, and the whole reason is a measurement:
    # a Portainer with no admin account LOCKS ITSELF after five minutes -
    #   "the Portainer instance timed out for security purposes, to re-enable your Portainer
    #    instance, you will need to restart Portainer"
    # and `/api/users/admin/init` then answers 403 because 2.45 wants a setup token it prints into its
    # own log. Parsing a log for a token is fragile; starting Portainer already initialised is not.
    # Measured 2026-09-15: with the file below, `/api/users/admin/check` answers 204 from the first
    # second. Mode 0600 and outside any volume - it is a password on a disk.
    - name: The admin password is on the carrier
      ansible.builtin.copy:
        dest: /root/.portainer-admin
        content: "{{{{ portainer_password }}}}"
        mode: "0600"
      no_log: true

    # THE WHOLE INSPECT AND NOT A `--format`, deliberately: a Go template is `{{ ... }}` and so is
    # Jinja, so a format string here is read by Ansible before docker ever sees it. Searching the raw
    # JSON costs nothing and cannot be misread by either.
    - name: Is Portainer already there, and how was it started?
      ansible.builtin.command:
        cmd: "docker container inspect portainer"
      register: container_present
      changed_when: false
      failed_when: false

    # AND AN EXISTING PORTAINER THAT WAS STARTED WITHOUT IT IS REPLACED. A play that only acted on a
    # MISSING container would leave every carrier built before this change locked forever - which is the
    # difference between a run that converges and one that merely does nothing the second time.
    - name: An uninitialised Portainer is taken down
      ansible.builtin.command:
        cmd: docker rm -f portainer
      when: container_present.rc == 0 and "admin-password-file" not in container_present.stdout

    # THE IDEMPOTENCE, as one `when:` rather than a comment claiming it. Driven twice on 2026-09-15:
    # ok=9 changed=2, then ok=7 changed=0 skipped=2, with exactly one container on the machine.
    - name: Portainer is running
      ansible.builtin.command:
        cmd: >
          docker run -d --name portainer --restart always
          -p {{{{ portainer_port }}}}:9443
          -v /var/run/docker.sock:/var/run/docker.sock
          -v portainer_data:/data
          -v /root/.portainer-admin:/run/secrets/adminpw:ro
          {{{{ portainer_image }}}}
          --admin-password-file /run/secrets/adminpw
      when: container_present.rc != 0 or "admin-password-file" not in container_present.stdout

    - name: Portainer answers on its port
      ansible.builtin.uri:
        url: "https://127.0.0.1:{{{{ portainer_port }}}}/api/status"
        validate_certs: false
      register: status
      retries: 12
      delay: 5
      until: status.status == 200

    # A FRESH PORTAINER MANAGES NOTHING, measured the same day: `GET /api/endpoints` comes back EMPTY
    # while the carrier declares `endpoint: 1`. Without this, that number is a promise nobody keeps and
    # the first stack deployment fails against an environment that does not exist.
    - name: Log in as the admin
      ansible.builtin.uri:
        url: "https://127.0.0.1:{{{{ portainer_port }}}}/api/auth"
        method: POST
        body_format: json
        body: {{"Username": "admin", "Password": "{{{{ portainer_password }}}}"}}
        validate_certs: false
      register: auth
      failed_when: false
      no_log: true

    # `no_log` HIDES A FAILURE'S OWN WORDS with the secret (si#784), so every hidden API call here is
    # told not to fail on its own and the task after it fails instead - with the status, the module's
    # message and Portainer's, none of which carries the header or the body that was sent. si#781's
    # pattern for the runner's registration token.
    - name: The login answered
      ansible.builtin.fail:
        msg: "logging in as the admin failed: {{{{ auth.status | default('no answer') }}}} {{{{ auth.msg | default('') }}}} {{{{ auth.json.message | default('') }}}}"
      when: auth.status | default(-1) != 200

    # NO_LOG ON EVERY CALL THAT SENDS THE JWT (si#784): it is the admin's session for eight hours, and
    # Ansible prints a task's arguments at a higher verbosity.
    - name: Which Docker environments does it manage?
      ansible.builtin.uri:
        url: "https://127.0.0.1:{{{{ portainer_port }}}}/api/endpoints"
        headers:
          Authorization: "Bearer {{{{ auth.json.jwt }}}}"
        validate_certs: false
      register: endpoints
      failed_when: false
      no_log: true

    - name: The environments answered
      ansible.builtin.fail:
        msg: "listing Portainer's environments failed: {{{{ endpoints.status | default('no answer') }}}} {{{{ endpoints.msg | default('') }}}} {{{{ endpoints.json.message | default('') }}}}"
      when: endpoints.status | default(-1) != 200

    - name: The local one exists
      ansible.builtin.uri:
        url: "https://127.0.0.1:{{{{ portainer_port }}}}/api/endpoints"
        method: POST
        headers:
          Authorization: "Bearer {{{{ auth.json.jwt }}}}"
        body_format: form-multipart
        body:
          Name: local
          EndpointCreationType: "1"
        status_code: 200
        validate_certs: false
      register: local_endpoint
      failed_when: false
      no_log: true
      when: endpoints.json | length == 0

    - name: The local one was created
      ansible.builtin.fail:
        msg: "creating the local Docker environment failed: {{{{ local_endpoint.status | default('no answer') }}}} {{{{ local_endpoint.msg | default('') }}}} {{{{ local_endpoint.json.message | default('') }}}}"
      when: local_endpoint is not skipped and local_endpoint.status | default(-1) != 200

    - name: What it reports
      ansible.builtin.debug:
        msg: "Portainer {{{{ status.json.Version }}}} on {{{{ ansible_host }}}}:{{{{ portainer_port }}}}, admin ready"
'''

#: What the API token `deploy up` reads is known by on the Portainer side (si#784). FIXED, because it is
#: the only thing a second run can find the first run's token by: Portainer keeps a description and a
#: SHA-256 of the key, never the key itself (`api/apikey/service.go` at 2.45.0).
TOKEN_DESCRIPTION = "simplon deploy:carrier"

#: The token tasks by name, so the tests hold the tasks and not a copy of their wording.
#: The Portainer play's first task (si#820), named here for the tests that single it out.
PASSWORD_CHECK_TASK = "The admin password reached the play"
TOKEN_FIRST_TASK = "Who the admin is"
MINT_TASK = "The API token deploy up reads is minted"
SHOW_TASK = "The API token, shown this once"
EXISTS_TASK = "An API token already exists, so none was minted"
NOT_INTERACTIVE_TASK = "No API token is minted into a log"

#: The extra variable the kernel's decision reaches the play under (`interactive`). Absent means false:
#: a play run by hand, with nobody having asked, mints nothing.
MINT_VAR = "simplon_mint_token"

# THE API TOKEN, IN THE PLAY AND NOT IN THE KERNEL (si#784), for one reason: the play already holds the
# admin's JWT and talks to Portainer on 127.0.0.1 inside SSH. Minting from the operator's machine would
# send the admin password across the network to a self-signed certificate nobody verifies.
#
# The API, read off Portainer CE 2.45.0's source rather than its docs:
#   POST /api/users/{{id}}/tokens  {{password, description}} -> {{rawAPIKey, apiKey}}
#     user_create_access_token.go: a JWT only ("API-Key based auth is not supported"), the caller
#     only for itself, and the password is required for the admin (user 1 always uses internal auth).
#   GET  /api/users/{{id}}/tokens  -> [{{id, description, prefix, dateCreated, lastUsed}}], digest blanked
#   DELETE /api/users/{{id}}/tokens/{{keyID}}  - by the user itself, with a JWT or the API key
#
# A SECOND RUN DOES NOT MINT A SECOND TOKEN, and that is decided, not defaulted: Portainer refuses no
# duplicate description, so minting on every run would leave one more live admin credential behind per
# run, each unrevokable by anyone who does not know which one is in use. The first run's value cannot be
# shown again either - only its digest exists. So a second run says a token exists and how to replace it.
#
# AND A RUN THAT IS NOT A PERSON AT A TERMINAL MINTS NONE (owner, on #804): the key is shown on stdout,
# and a CI job's stdout is a log somebody keeps. `interactive` decides in the kernel and hands it over.
TOKEN_TASKS = '''
    - name: {first}
      ansible.builtin.uri:
        url: "https://127.0.0.1:{{{{ portainer_port }}}}/api/users/me"
        headers:
          Authorization: "Bearer {{{{ auth.json.jwt }}}}"
        validate_certs: false
      register: me
      failed_when: false
      no_log: true

    - name: The admin was found
      ansible.builtin.fail:
        msg: "asking Portainer who the admin is failed: {{{{ me.status | default('no answer') }}}} {{{{ me.msg | default('') }}}} {{{{ me.json.message | default('') }}}}"
      when: me.status | default(-1) != 200

    - name: Which API tokens the admin already holds
      ansible.builtin.uri:
        url: "https://127.0.0.1:{{{{ portainer_port }}}}/api/users/{{{{ me.json.Id }}}}/tokens"
        headers:
          Authorization: "Bearer {{{{ auth.json.jwt }}}}"
        validate_certs: false
      register: tokens
      failed_when: false
      no_log: true

    - name: The tokens were listed
      ansible.builtin.fail:
        msg: "listing the admin's API tokens failed: {{{{ tokens.status | default('no answer') }}}} {{{{ tokens.msg | default('') }}}} {{{{ tokens.json.message | default('') }}}}"
      when: tokens.status | default(-1) != 200

    - name: Is one of them this command's?
      ansible.builtin.set_fact:
        existing: "{{{{ tokens.json | selectattr('description', 'equalto', '{description}') | list }}}}"

    # NO_LOG, because its result IS the token. `register` keeps it in memory only: the fact cache is
    # memory, no log path is set, and the run's work directory was searched for it after a real run.
    - name: {mint}
      ansible.builtin.uri:
        url: "https://127.0.0.1:{{{{ portainer_port }}}}/api/users/{{{{ me.json.Id }}}}/tokens"
        method: POST
        headers:
          Authorization: "Bearer {{{{ auth.json.jwt }}}}"
        body_format: json
        body: {{"password": "{{{{ portainer_password }}}}", "description": "{description}"}}
        status_code: 200
        validate_certs: false
      register: minted
      failed_when: false
      no_log: true
      changed_when: true
      when: existing | length == 0 and {mint_var} | default(false) | bool

    - name: The token was minted
      ansible.builtin.fail:
        msg: "minting the API token failed: {{{{ minted.status | default('no answer') }}}} {{{{ minted.msg | default('') }}}} {{{{ minted.json.message | default('') }}}}"
      when: minted is not skipped and minted.status | default(-1) != 200

    # THE ONE PLACE THE TOKEN IS WRITTEN, and it is the terminal - only ever a person's (`interactive`).
    - name: {show}
      ansible.builtin.debug:
        msg:
          - "{{{{ portainer_token_variable }}}}={{{{ minted.json.rawAPIKey }}}}"
          - "Shown ONCE: Portainer keeps only its digest and this run wrote it nowhere. Store it where
            `deploy up` reads {{{{ portainer_token_variable }}}}; a lost one is replaced by revoking it and running
            `deploy carrier` again."
      when: minted is not skipped

    - name: {not_interactive}
      ansible.builtin.debug:
        msg:
          - "No API token was minted: this run is not interactive (CI is set, or its output is not a
            terminal), and the token is shown on the output - which here is a log somebody keeps."
          - "Mint it by running `deploy carrier` from a terminal, outside CI; it then shows
            {{{{ portainer_token_variable }}}} once."
      when: existing | length == 0 and not ({mint_var} | default(false) | bool)

    - name: {exists}
      ansible.builtin.debug:
        msg:
          - "An API token described '{description}' already exists (prefix
            {{{{ existing | map(attribute='prefix') | join(', ') }}}}), so none was minted. Its value was
            shown once, when it was minted; Portainer keeps only its digest."
          - "To mint a new one, revoke it and run `deploy carrier` again - in Portainer under My account >
            Access tokens, or in bash: curl -k -X DELETE -H @<(echo X-API-Key: ${{{{ portainer_token_variable }}}})
            https://{{{{ ansible_host }}}}:{{{{ portainer_port }}}}/api/users/{{{{ me.json.Id }}}}/tokens/{{{{
            existing | map(attribute='id') | first }}}}"
      when: existing | length > 0
'''


def interactive() -> bool:
    """Whether this run may mint and show the API token: a person at a terminal, outside CI (si#784).

    DECIDED HERE AND NOT IN THE PLAY, because only the kernel can see its own stdout: the play runs in a
    `docker run` without `-t`, where every run looks non-interactive. `sys.stdout` and not fd 1, on
    purpose: a step that captures its output into a log answers `isatty()` False (`steps.py`), and a log
    is exactly where the key may not go. `CI` counts when it is non-empty, which is what CI services set.
    """
    return not os.environ.get("CI") and sys.stdout.isatty()


def playbook(carrier: carrierspec.Carrier, port: int = PORTAINER_PORT) -> str:
    """The play `deploy carrier` runs on a carrier that declares a Portainer: the machine, then the
    token. It carries names and never a value - the password and the token are read or minted at run
    time, and whether to mint at all arrives as `MINT_VAR`. The mint sends `portainer_password`, so it
    reads the same `<url_from>_PASSWORD` the login does (si#802). The token is shown under the name
    `deploy up` reads and si#810 derives for the launcher, from the one spelling of it
    (`portainer.target_variables`) rather than a second copy here. Both names are `manifest_values`, read
    from the `!unsafe` vars file and never spliced into the play (si#815)."""
    _declared_portainer(carrier)
    return (PLAYBOOK.format(image=PORTAINER_IMAGE, port=port, vars_file=VARS_FILE)
            + TOKEN_TASKS.format(first=TOKEN_FIRST_TASK, mint=MINT_TASK, show=SHOW_TASK,
                                 exists=EXISTS_TASK, not_interactive=NOT_INTERACTIVE_TASK,
                                 mint_var=MINT_VAR, description=TOKEN_DESCRIPTION))


#: The runner half's play (si#781), its tasks as they run. NOT a format string, unlike `PLAYBOOK`: every
#: value it needs is a play variable, so no Jinja brace here has to be doubled and no manifest string is
#: ever spliced into YAML by hand. The kernel's own values `runner_play` renders above it as JSON; the
#: manifest's - repository, name, labels, the token's variable - come from the `!unsafe` vars file
#: (si#815), because a play variable is a TEMPLATE: measured with the pinned image, a label written as
#: `{{ lookup('pipe','id') }}` reached the play as the output of `id` on the controller.
#:
#: THE TOKEN, END TO END, and every hop is a measurement or a reading of the tool's own source:
#:   * kernel -> Ansible container: `docker run -e NAME`, bare - the value is in no argv and no file.
#:   * Ansible: `lookup('env', ...)` into a variable; only `no_log` tasks touch it.
#:   * Ansible -> carrier: PIPELINED (`ansible_pipelining`), so the module and its arguments travel on
#:     ssh's stdin. Without it Ansible writes each module WITH ITS ARGUMENTS to ~/.ansible/tmp on the
#:     target before running it, and the registration's arguments carry the token.
#:   * on the carrier: the token is the command module's `stdin`, read by `sh` into
#:     `ACTIONS_RUNNER_INPUT_TOKEN`. actions/runner reads every `ACTIONS_RUNNER_INPUT_<ARG>` as that
#:     argument, masks a secret one and REMOVES it from its environment (Runner.Listener/CommandSettings.cs,
#:     v2.338.2). `--token <value>` would sit in the carrier's process list for the whole registration.
#:     `env.sh`, which config.sh runs, writes a FIXED list of variables into `.env` - this is not one.
RUNNER_TASKS = '''
  tasks:
    - name: The runner's architecture is one the pin covers
      ansible.builtin.fail:
        msg: "actions/runner {{ runner_version }} is pinned for {{ runner_sha256.keys() | join(', ') }}; this machine is {{ ansible_architecture }}"
      when: runner_arch not in runner_sha256

    - name: The registration token reached the play
      ansible.builtin.fail:
        msg: "{{ runner_token_variable }} is empty inside the play, so the runner cannot register"
      when: runner_token | length == 0

    # The `self-hosted-debian` machine (`manifest/runners.py`): the launcher builds its venv with the
    # machine's own python3, which on Debian needs python3-venv, and docker is the engine itself.
    - name: Docker, git and a python3 that can make a venv are installed
      ansible.builtin.apt:
        name: [docker.io, git, python3, python3-venv]
        state: present
        update_cache: true

    - name: The Docker daemon is running and enabled
      ansible.builtin.systemd_service:
        name: docker
        state: started
        enabled: true

    - name: The runner's user exists and may reach docker
      ansible.builtin.user:
        name: "{{ runner_user }}"
        groups: [docker]
        append: true
        shell: /bin/bash
        create_home: true

    - name: The runner's directory belongs to it
      ansible.builtin.file:
        path: "{{ runner_dir }}"
        state: directory
        owner: "{{ runner_user }}"
        group: "{{ runner_user }}"
        mode: "0755"

    - name: The pinned runner is downloaded and its digest checked
      ansible.builtin.get_url:
        url: "https://github.com/actions/runner/releases/download/v{{ runner_version }}/actions-runner-linux-{{ runner_arch }}-{{ runner_version }}.tar.gz"
        dest: "/var/tmp/actions-runner-linux-{{ runner_arch }}-{{ runner_version }}.tar.gz"
        checksum: "sha256:{{ runner_sha256[runner_arch] }}"
        mode: "0644"

    - name: It is unpacked
      ansible.builtin.unarchive:
        src: "/var/tmp/actions-runner-linux-{{ runner_arch }}-{{ runner_version }}.tar.gz"
        dest: "{{ runner_dir }}"
        remote_src: true
        owner: "{{ runner_user }}"
        group: "{{ runner_user }}"
        creates: "{{ runner_dir }}/config.sh"

    - name: The runner's own dependencies are installed
      ansible.builtin.command:
        cmd: ./bin/installdependencies.sh
        chdir: "{{ runner_dir }}"
        creates: "{{ runner_dir }}/.runner"

    # `--replace`: a carrier made again takes its old name over instead of failing on it. `creates:` is
    # the idempotence - a registered runner is not registered twice, and its token is then not used.
    - name: The runner is registered on its repository
      ansible.builtin.command:
        argv:
          - runuser
          - -u
          - "{{ runner_user }}"
          - --
          - /bin/sh
          - -c
          - IFS= read -r ACTIONS_RUNNER_INPUT_TOKEN && export ACTIONS_RUNNER_INPUT_TOKEN && exec ./config.sh --unattended --replace --url "$1" --name "$2" --labels "$3"
          - register
          - "{{ runner_url }}"
          - "{{ runner_name }}"
          - "{{ runner_labels }}"
        chdir: "{{ runner_dir }}"
        stdin: "{{ runner_token }}"
        creates: "{{ runner_dir }}/.runner"
      register: registration
      failed_when: false
      no_log: true

    # `no_log` hides a failure's own words with the token, so they are said here - config.sh masks the
    # token in what it prints, which is what makes its output safe to show.
    - name: The registration succeeded
      ansible.builtin.fail:
        msg: "config.sh exited {{ registration.rc }}: {{ registration.stdout | default('') }} {{ registration.stderr | default('') }}"
      when: registration.rc is defined and registration.rc != 0

    - name: It runs as a service
      ansible.builtin.command:
        cmd: ./svc.sh install {{ runner_user }}
        chdir: "{{ runner_dir }}"
        creates: "{{ runner_dir }}/.service"

    - name: Which unit it is
      ansible.builtin.slurp:
        src: "{{ runner_dir }}/.service"
      register: unit

    - name: The service is running and enabled
      ansible.builtin.systemd_service:
        name: "{{ unit.content | b64decode | trim }}"
        state: started
        enabled: true

    # ONLINE, ASKED OF THE RUNNER ITSELF. It prints "Listening for Jobs" once its session with GitHub
    # stands; a service that is merely active may be retrying a rejected registration forever.
    - name: The runner says it is listening for jobs
      ansible.builtin.shell:
        cmd: >
          journalctl --no-pager -o cat
          _SYSTEMD_INVOCATION_ID="$(systemctl show -p InvocationID --value "$UNIT")"
      environment:
        UNIT: "{{ unit.content | b64decode | trim }}"
      register: journal
      changed_when: false
      until: "'Listening for Jobs' in journal.stdout"
      retries: 24
      delay: 5

    - name: What it reports
      ansible.builtin.debug:
        msg: "runner {{ runner_name }} on {{ ansible_host }} is listening for {{ runner_url }} with labels {{ runner_labels }}"
'''


def runner_play(carrier: carrierspec.Carrier) -> str:
    """The runner half's play, the kernel's own values rendered as JSON (which YAML reads as it is) above
    its tasks. NO MANIFEST STRING IS IN IT (si#815): those are `manifest_values`, in the `!unsafe` vars file.

    The token's NAME is read from that file and never its value: the play reads the value with
    `lookup('env', runner_token_variable)`, so this file is safe to write to `build/` -
    `test_the_token_reaches_no_rendered_file...` reads it back.
    """
    _declared_runner(carrier)
    values = {
        "ansible_pipelining": True,
        "runner_version": RUNNER_VERSION,
        "runner_sha256": RUNNER_SHA256,
        "runner_arches": {"x86_64": "x64", "aarch64": "arm64"},
        "runner_user": RUNNER_USER,
        "runner_dir": RUNNER_DIR,
    }
    lines = [f"    {key}: {json.dumps(value)}" for key, value in values.items()]
    lines.append("    runner_arch: \"{{ runner_arches[ansible_architecture] | default(ansible_architecture) }}\"")
    lines.append("    runner_token: \"{{ lookup('env', runner_token_variable) }}\"")
    return ("# GENERATED by `deploy carrier` - do not edit.\n"
            "- name: A Proxmox container becomes a self-hosted actions runner\n"
            "  hosts: carrier\n"
            "  gather_facts: true\n"
            "  vars:\n" + "\n".join(lines) + "\n"
            f"  vars_files:\n    - {VARS_FILE}\n" + RUNNER_TASKS)


def manifest_values(carrier: carrierspec.Carrier) -> "dict[str, str]":
    """Every string the plays take from the manifest, for the `!unsafe` vars file (si#815): the declared
    halves' own, and only theirs. A label is not restricted to a character set - it goes here instead,
    where Ansible takes it literally, so no expression rule is needed to keep it data. The carrier name
    goes here too, but it also reaches `inventory.ini`, the `bash -c` line and a path, which this file does
    not reach: `carrierspec._name` is what keeps it a name there (si#820)."""
    values: dict[str, str] = {}
    if carrier.portainer is not None:
        values["portainer_password_variable"] = password_variable(carrier)
        values["portainer_token_variable"] = portainer.target_variables(carrier.portainer.url_from)[1]
    if carrier.runner is not None:
        values.update({
            "runner_url": f"https://github.com/{carrier.runner.repository}",
            "runner_name": carrier.name,
            "runner_labels": ",".join(carrier.runner.labels),
            "runner_token_variable": runner_token_variable(carrier),
        })
    return values


def render(carrier: carrierspec.Carrier, root: Path) -> Path:
    """Write the Pulumi project out, and hand back where it went. Rendered on every run rather than
    committed: it is an output of the manifest, and a committed copy would be a second source of what
    the carrier is."""
    where = root / PROGRAM_DIR / carrier.name
    where.mkdir(parents=True, exist_ok=True)
    (where / "__main__.py").write_text(PROGRAM, encoding="utf-8")
    (where / "Pulumi.yaml").write_text(PROJECT, encoding="utf-8")
    (where / "requirements.txt").write_text(REQUIREMENTS, encoding="utf-8")
    return where


def _provider() -> "Path | None":
    """The release file of Pulumi's Proxmox provider on this machine, or None after saying why not (si#1413).

    LOADED HERE AND NOT BY PULUMI, which asks GitHub's API for it in every new container. Without a login the API answers 60
    requests an hour and address, and then 403. The file itself has an address of its own that this limit does not count.

    KEPT outside the tree (`cachedir`), where a clean and a fresh checkout leave it, and hashed in every run: what lies there is
    as little to be trusted as what is loaded."""
    asked = run.run(["docker", "version", "--format", "{{.Server.Arch}}"])
    if not asked.answered:
        log.error(docker.unreachable())
        return None
    arch = asked.out.strip()
    if arch not in PROVIDER_SHA256:
        log.error(f"docker runs on {arch} here, and Pulumi's Proxmox provider is pinned for {' and '.join(PROVIDER_SHA256)} only")
        return None
    base = cachedir.root()
    where, fault = cachedir.prepare(cachedir.directory(base, "simplon", "pulumi-proxmoxve", PROVIDER_VERSION),
                                    "deploy:carrier: Pulumi's Proxmox provider", base)
    if where is None:
        log.error(fault)
        return None
    file = where / f"pulumi-resource-proxmoxve-v{PROVIDER_VERSION}-linux-{arch}.tar.gz"
    pinned = PROVIDER_SHA256[arch]
    try:
        if file.is_file():
            if checksum.sha256_of(file) == pinned:
                return file
            log.warn(f"{file} is not the pinned file, so it is loaded again")
        fetch.download(f"{PROVIDER_RELEASES}/v{PROVIDER_VERSION}/{file.name}", file,
                       label=f"Pulumi's Proxmox provider {PROVIDER_VERSION}", sha256=pinned)
    except (OSError, fetch.DownloadError) as error:
        log.error(f"Pulumi's Proxmox provider could not be loaded, so nothing was changed: {error}\n"
                  f"  It is loaded once per machine. When GitHub did not answer, run this again in a few minutes")
        return None
    return file


def _pulumi(carrier: carrierspec.Carrier, machine: carrierspec.Proxmox, token: str, program: Path,
            state: Path, hostname: str, *, provider: Path, ca: str = "", enforced: bool = True) -> int:
    """Run `pulumi up` in the pinned image, over the rendered program, against the committed state.

    `PULUMI_BACKEND_URL` RATHER THAN `pulumi login`, measured on 2026-09-14: `pulumi login file://...`
    fails non-interactively with *"PULUMI_ACCESS_TOKEN must be set for login during non-interactive CLI
    sessions"* - the CLI falls back to Pulumi Cloud rather than reading the file URL. The environment
    variable skips the login step entirely, which is what a pipeline needs.

    NAMED AND LABELLED, AND DELIBERATELY NOT REMOVED ON INTERRUPT (si#412) - the one labelled container
    that is not. `docker rm -f` is a SIGKILL, and a `pulumi up` killed that way cannot write back what
    it was half-way through: Pulumi documents that it leaves the operations it had begun as PENDING in the
    checkpoint - here, the state file this product commits - and the next `up` stops on them until
    somebody resolves them by hand. NOT MEASURED HERE: there is no Proxmox in this suite to kill a
    Pulumi run against. Letting the run finish is the lesser harm for a tool that keeps its own state,
    so a cancel leaves it running - and `simplon.run=<product>` is what lets an operator find it and
    decide.

    A CLEAN STOP IS ONE SIGNAL, AND ONLY ONE (si#416). Measured on 2026-10-14 with this image and a file
    backend, a python program whose one resource sleeps: pulumi takes a SIGINT, or a SIGTERM, as "cancelling"
    - the operation in flight finishes and the update ends `update canceled`, state written. A SECOND
    signal of either kind is "terminating": the resource is left `(interrupted)`, which is the pending
    state above. `--init` hands what the client forwards to its direct child only, so the line ends in
    `exec pulumi up`: the image's bash 5.2 already replaces itself for the last command of an `&&` list
    (measured: pulumi's parent was docker-init), and the `exec` makes that a statement rather than a
    property of one bash version. A Ctrl-C at a terminal reaches the client in the same process group,
    the client forwards it, and pulumi cancels cleanly - measured through `run` with a stand-in.
    Measured again on 2026-12-31 with pulumi 3.284.0 and the real provider in front of a stand-in of Proxmox (si#1473): one
    SIGINT ends the same way, two leave the container pending.

    WHAT IS OUT OF REACH, and why it stays so: a SIGTERM to the kernel alone - a container-route cancel,
    a `kill` - never reaches this client, and the run goes on to its end (measured). The kernel could send
    the one signal itself, `docker kill --signal INT <name>`, but it cannot tell whether the client has
    already forwarded one: a group-wide signal reaches both. Its signal would then be the SECOND, which is
    the forced stop this function exists to avoid. Finishing is the lesser harm, as above.
    """
    state.mkdir(parents=True, exist_ok=True)
    # Into THIS process's environment, which `docker run -e NAME` then reads. The alternative -
    # `-e NAME=value` - puts the secret into the docker client's argv, where `/proc/<pid>/cmdline` and
    # `ps` can read it for as long as the container runs.
    os.environ[CARRIER_TOKEN_ENV] = token
    os.environ[PULUMI_PASSPHRASE_ENV] = secrets.read(PASSPHRASE_ENV)
    trusted: list[str] = []
    if ca:
        # A DIRECTORY and not SSL_CERT_FILE (si#1410), measured with this image: the provider takes an authority from
        # either, and the file would replace the system's, which pulumi needs to load the provider itself.
        (program / "authority").mkdir(exist_ok=True)
        shutil.copyfile(ca, program / "authority" / "ca.pem")
        trusted = ["-e", "SSL_CERT_DIR=/etc/ssl/certs:/work/authority"]
    walled: list[str] = []
    refresh = ""
    if machine.firewall is not None:
        declared = {"rules": machine.firewall, "on": enforced, "mark": FIREWALL_MARK}
        walled = ["-e", f"CARRIER_FIREWALL={json.dumps(declared)}"]
        if _managed(state, carrier.name):
            # Pulumi compares with its state and not with Proxmox, so what was changed there by hand would stay (si#1409).
            # THESE TWO ALONE: the rest of the container is compared as it always was. `--run-program`, because without it
            # the provider asks with the token of the run before, measured.
            refresh = ("pulumi refresh --run-program --yes --non-interactive --target '**RulesLegacy::rules' "
                       "--target '**OptionsLegacy::options' && ")
    argv = [
        # The platform the provider's file is for, whatever DOCKER_DEFAULT_PLATFORM says (si#1413): its name ends in it.
        "docker", "run", "--rm", "--platform", "linux/" + provider.name.removesuffix(".tar.gz").rsplit("-", 1)[-1],
        # THROUGH `hostpath.translate`, and the guard that insisted is right: on si#201's container
        # route the kernel is itself a container and the daemon resolves a `-v` source against the HOST,
        # so handing it `/src` creates an empty directory and mounts that - rc 0, no message, and a
        # carrier built from an empty program.
        "-v", f"{hostpath.translate(program)}:/work",
        "-v", f"{hostpath.translate(state)}:/state", "-w", "/work",
        "-v", f"{hostpath.translate(provider.parent)}:{PROVIDER_MOUNT}:ro",
        # `-e NAME` AND NEVER `-e NAME=value`: argv is world-readable - `/proc/<pid>/cmdline` on
        # Linux, `ps` on macOS - which is `credentials.py`'s own rule, and `docker run -e NAME` takes
        # the value out of THIS process's environment without ever writing it on a command line.
        *docker.lifecycle()[1],
        "-e", PULUMI_PASSPHRASE_ENV,
        "-e", "PULUMI_BACKEND_URL=file:///state",
        "-e", f"CARRIER_ENDPOINT={machine.endpoint}",
        "-e", CARRIER_TOKEN_ENV,
        "-e", f"CARRIER_INSECURE={'1' if machine.insecure else '0'}",
        "-e", f"CARRIER_NODE={machine.node}",
        "-e", f"CARRIER_TEMPLATE={machine.template}",
        "-e", f"CARRIER_STORAGE={machine.storage}",
        "-e", f"CARRIER_DISK={machine.disk}",
        "-e", f"CARRIER_MEMORY={machine.memory}",
        "-e", f"CARRIER_CORES={machine.cores}",
        "-e", f"CARRIER_HOSTNAME={hostname}",
        "-e", f"CARRIER_SSH_KEY={machine.ssh_key}",
        *trusted,
        *walled,
        PULUMI_IMAGE,
        "bash", "-c",
        "pip install -q --root-user-action=ignore -r requirements.txt >/dev/null 2>&1 && "
        f"pulumi plugin install resource proxmoxve v{PROVIDER_VERSION} --file {PROVIDER_MOUNT}/{provider.name} >/dev/null && "
        f"(pulumi stack init {carrier.name} --non-interactive >/dev/null 2>&1 || "
        f"pulumi stack select {carrier.name} >/dev/null 2>&1) && "
        f"{refresh}exec pulumi up --yes --non-interactive",
    ]
    return run.stream(argv)


def directories_on(carrier_name: str) -> "list[dict[str, str]]":
    """The `directories:` of EVERY environment standing on this carrier, as the play's `file` items (si#782).

    Every environment and not only the one `deploy carrier` was run for: the play configures the MACHINE,
    and `test` and `prod` on one carrier would otherwise each need a carrier run of their own before their
    first `deploy up` stopped refusing. A path two environments both declare is created once, as the first
    declares it; if they disagree, `deploy up` of the other one says so on the carrier.

    A PATH WRITTEN AS `${NAME}` IS NOT CREATED HERE, and is named, never written literally (si#809). Its
    value is one the DEPLOYMENT sends, and this command does not have it: `variables_read` forwards none
    of an environment's `required:`/`optional:` on the container route, and the shell it runs in holds
    one value per name while `test` and `prod` on this carrier give one name two. Resolving here would
    be a second reading of the environment that `deploy up` might not agree with, so `deploy up` - which
    resolves it from the very values Portainer is handed - creates it, on this carrier too.
    """
    document = context.current().manifest_data()
    registry = environments.parse_data(document, _backends(document))
    items: dict[str, dict[str, str]] = {}
    for environment in registry.environments.values():
        if environment.carrier != carrier_name:
            continue
        for directory in environment.directories:
            if environments.path_variables(directory.path):
                log.warn(f"environment '{environment.name}': {directory.path} was not created - its path "
                         f"is resolved from the values the deployment sends, which this command does not "
                         f"have. `deploy up` for '{environment.name}' resolves it and creates it")
                continue
            item = {"path": directory.path}
            if directory.uid is not None:
                item["owner"] = str(directory.uid)
            if directory.gid is not None:
                item["group"] = str(directory.gid)
            if directory.mode is not None:
                item["mode"] = f"0{directory.mode:o}"
            items.setdefault(directory.path, item)
    return list(items.values())


def unsafe_vars(directories: "list[dict[str, str]]", values: "Mapping[str, str] | None" = None) -> str:
    """The plays' manifest values as a YAML vars file, every value tagged `!unsafe` (si#782, si#815):
    `carrier_directories`, and each of `values` - `manifest_values` - as a top-level string.

    DEFENCE IN DEPTH, MEASURED 2026-11-20 with the pinned ansible image: a path written as
    `/srv/app/{{ 7*7 }}` in a plain vars file made the play create `/srv/app/49` - the value was
    templated on the carrier. Tagged `!unsafe` it is taken literally. Each value is a JSON string literal,
    which is a valid YAML double-quoted scalar, so no character in it can end the scalar or the line.
    The keys are the kernel's own, never the manifest's.
    """
    lines = [f"{key}: !unsafe {json.dumps(value)}" for key, value in (values or {}).items()]
    if not directories:
        return "\n".join([*lines, "carrier_directories: []"]) + "\n"
    lines.append("carrier_directories:")
    for item in directories:
        for n, (key, value) in enumerate(item.items()):
            lines.append(f"  {'-' if n == 0 else ' '} {key}: !unsafe {json.dumps(value)}")
    return "\n".join(lines) + "\n"


class _TokenKeptBack:
    """The play's output on its way into a phase, without the one block that shows the API token (si#1335).

    A PHASE'S OUTPUT IS A LOG, and the token may not reach one (`interactive`). So the block of `SHOW_TASK`, from
    its heading to the next one, goes into `shown`, which `up` prints on the terminal once the UI is gone - where a
    run without the UI shows it, and nowhere else. By the heading and not by the token's look, because ansible
    writes a task's heading before anything the task says; and by whole lines, because a heading that arrives in two
    pieces must not be missed. A block that only says the task was skipped holds no token and goes on as it came.
    """

    def __init__(self, write: "Callable[[str], object]", shown: "list[str]") -> None:
        self._write, self._shown = write, shown
        self._partial = ""
        self._block: list[str] = []         # the held lines, the heading first; empty outside the block

    def write(self, text: str) -> None:
        *lines, self._partial = (self._partial + text).split("\n")
        for line in lines:
            self._line(line)

    def close(self) -> None:
        if self._partial:
            self._line(self._partial)
            self._partial = ""
        self._release()

    def _line(self, line: str) -> None:
        heading = line.lstrip().startswith(("TASK [", "PLAY ", "RUNNING HANDLER ["))
        if heading:
            self._release()
        if self._block or f"[{SHOW_TASK}]" in line:
            self._block.append(line)
        else:
            self._write(f"{line}\n")

    def _release(self) -> None:
        block, self._block = self._block, []
        if not block:
            return
        if all(not line.strip() or line.startswith("skipping:") for line in block[1:]):
            self._write("\n".join(block) + "\n")
            return
        self._shown.extend(block)
        self._write(f"{block[0]}\nkept out of this log: it is shown on the terminal once this view is closed\n")


@contextlib.contextmanager
def _token_kept_back(shown: "list[str]") -> "Iterator[None]":
    """The children inside write through `_TokenKeptBack` where a phase takes their output, and unchanged elsewhere."""
    sink = run.output_sink()
    if sink is None:
        yield
        return
    kept = _TokenKeptBack(sink, shown)
    try:
        with run.output_into(kept.write):
            yield
    finally:
        kept.close()


def _ansible(carrier: carrierspec.Carrier, address: str, work: Path, port: int,
             directories: "list[dict[str, str]] | None" = None, *, mint: bool | None = None,
             shown: "list[str] | None" = None) -> int:
    """Run the play in the pinned image, against the carrier's address, with the operator's own key.

    THE KEY CROSSES BY NAME AND IS WRITTEN ONLY INSIDE THE CONTAINER (si#819). `private_key` has left its
    content in this process's environment; a bare `-e NAME` hands it over, and the container's first act
    writes it, mode 0600, to `KEY_DIR` - a tmpfs - before it execs `ansible-playbook`. So no copy is put
    in the tree, none on the host's disk, and none on a command line. Before si#819 the key was a host PATH
    mounted here, which the container route could not see.

    Named, labelled, and removed if this run is interrupted (si#412). Unlike `_pulumi` there is no state
    to corrupt: a play stopped half-way leaves a host part-configured, and the next run converges it,
    which is what a play is for.

    `mint` is `interactive()` where the caller has not asked it already: inside a phase the answer would be no,
    although a person is at the terminal (si#1335). `shown` receives what that person is to be shown afterwards.
    """
    # ONE PLAY PER DECLARED HALF (si#781), in one file: each play is self-contained, so a carrier with
    # both halves runs both and one with either runs that one.
    plays: list[str] = []
    by_name: list[str] = []
    if carrier.portainer is not None:
        password_from = password_variable(carrier)
        plays.append(playbook(carrier, port))
        # The password rides the environment for the same reason, and the playbook reads it with
        # `lookup('env', ...)` rather than carrying a rendered copy of it on disk.
        by_name += ["-e", password_from]
    if carrier.runner is not None:
        plays.append(runner_play(carrier))
        by_name += ["-e", runner_token_variable(carrier)]
    (work / "carrier.yml").write_text("\n".join(plays), encoding="utf-8")
    # Read by each play's `vars_files:` (si#782, si#815); written either way, since it is data only.
    (work / VARS_FILE).write_text(unsafe_vars(directories or [], manifest_values(carrier)), encoding="utf-8")
    (work / "inventory.ini").write_text(
        f"[carrier]\n{carrier.name} ansible_host={address} ansible_user=root\n", encoding="utf-8")
    container, lifecycle = docker.lifecycle()
    argv = [
        "docker", "run", "--rm", *lifecycle,
        *by_name,
        "-e", SSH_PRIVATE_KEY_ENV, "--tmpfs", f"{KEY_DIR}:mode=0700",
        "-v", f"{hostpath.translate(work)}:/work", "-w", "/work",
        # Only the key `_recognise` left there (si#1410), under the carrier's name, because its address may change.
        "-e", f"ANSIBLE_SSH_COMMON_ARGS=-o StrictHostKeyChecking=yes -o UserKnownHostsFile=/work/{KNOWN_HOSTS} "
              f"-o GlobalKnownHostsFile=/dev/null -o HostKeyAlias={carrier.name}",
        ANSIBLE_IMAGE,
        # The script NAMES the variable and never carries its value. The newline is the one `"$(cat key)"`
        # strips and ssh refuses a key without ("error in libcrypto: unsupported", measured).
        "sh", "-c", f'umask 077 && printf "%s\\n" "${SSH_PRIVATE_KEY_ENV}" > {KEY_DIR}/key '
                    f'&& unset {SSH_PRIVATE_KEY_ENV} && exec "$@"', "sh",
        "ansible-playbook", "-i", "inventory.ini", "carrier.yml", "--private-key", f"{KEY_DIR}/key",
        # A decision and not a secret, so a command-line extra variable is the right carrier for it.
        "-e", f"{MINT_VAR}={'true' if (interactive() if mint is None else mint) else 'false'}",
    ]
    with docker.stopped_on_interrupt(container), _token_kept_back([] if shown is None else shown):
        return run.stream(argv)


def fingerprint(key: str) -> str:
    """A public key's fingerprint, as ssh and Proxmox write it."""
    return "SHA256:" + base64.b64encode(hashlib.sha256(base64.b64decode(key)).digest()).decode().rstrip("=")


def _keys_in(text: str, name: str) -> set[tuple[str, str]]:
    """The keys of this name in a known_hosts text, each with its type."""
    lines = [line.split() for line in text.splitlines()]
    return {(line[1], line[2]) for line in lines if len(line) >= 3 and line[0].lower() == name.lower()}


def _presented_keys(address: str) -> set[tuple[str, str]]:
    """The host keys the container shows, each with its type. Asked until it shows one, or `SSH_START_S` is over."""
    deadline = time.monotonic() + SSH_START_S
    while True:
        container, lifecycle = docker.lifecycle()
        with docker.stopped_on_interrupt(container):
            answer = run.run(["docker", "run", "--rm", *lifecycle, ANSIBLE_IMAGE, "ssh-keyscan", "-T", "5", address])
        keys = _keys_in(answer.out, address)
        if keys or time.monotonic() > deadline:
            return keys
        if answer.rc >= 125:    # docker's own, so nobody asked the container
            log.die(f"the container that asks for the key did not run: {answer.err.strip()}")
        time.sleep(3)


def _recognise(carrier: carrierspec.Carrier, machine: carrierspec.Proxmox, token: str, ca: str, address: str,
               work: Path, root: Path) -> int:
    """Hold the container to its SSH host key (si#1410), and leave that key where the play reads it.

    The first time the key is compared with the fingerprints Proxmox wrote into the log of the container's creation, and
    kept beside the state. From then on it is compared with the kept one, until Pulumi has built the container anew: then
    the log of that creation decides again. A container whose log is gone is taken as it is, and the run says that nobody
    checked it.
    """
    record = root / STATE_DIR / f"{carrier.name}.{KNOWN_HOSTS}"
    shown = _presented_keys(address)
    if not shown:
        log.error(f"carrier '{carrier.name}' showed no SSH host key within {SSH_START_S:.0f}s at {address}. Is SSH running in "
                  f"the container, and does its firewall let this machine in?")
        return 1
    said = ", ".join(f"{kind} {fingerprint(key)}" for kind, key in sorted(shown))
    built = f"built {_built(root / STATE_DIR, carrier.name)}"
    kept = record.read_text(encoding="utf-8") if record.is_file() else ""
    # Built by this command since the key was kept, in this run or in one that ended before it came here
    anew = "# built " in kept and f"# {built}" not in kept.splitlines()
    if kept and not anew:
        if not _keys_in(kept, carrier.name) & shown:
            log.error(f"the machine at {address} is not the carrier '{carrier.name}' this product knows: it shows {said}, "
                      f"and {record.relative_to(root)} holds no such key for it. Nothing was sent to it. If the container was "
                      f"rebuilt on purpose, by this command or by somebody else, delete that file and run this again")
            return 1
    else:
        vmid = _vmid(carrier, machine, token, ca, root / STATE_DIR)
        made = proxmoxapi.created_keys(machine.endpoint, token, machine.node, vmid, insecure=machine.insecure, ca=ca)
        checked = {(kind, key) for kind, key in shown if fingerprint(key) in made}
        if made and not checked:
            log.error(f"the machine at {address} shows {said}, and Proxmox made other keys for carrier '{carrier.name}' "
                      f"({', '.join(sorted(made))}). Nothing was sent to it. If the keys were changed on purpose, "
                      f"replace the whole content of {record.relative_to(root)} with this one line: `{carrier.name} <type> <key>`")
            return 1
        if not made and anew:
            log.error(f"carrier '{carrier.name}' was built anew, and Proxmox shows no log of that, so nobody can say whether the "
                      f"machine at {address} is it. It shows {said}. If that is right, delete {record.relative_to(root)} and "
                      f"run this again")
            return 1
        if not made:
            log.warn(f"the key of carrier '{carrier.name}' is unchecked: Proxmox shows no log of its creation. It is {said}. "
                     f"It is kept in {record.relative_to(root)}, and until that file is committed every other checkout takes "
                     f"the key unchecked again. `ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub` in the container's console says whether that is right")
        record.parent.mkdir(parents=True, exist_ok=True)
        record.write_text(f"# The SSH host key of this carrier, kept by `deploy carrier`. Commit it.\n# {built}\n"
                          + "".join(f"{carrier.name} {kind} {key}\n" for kind, key in sorted(checked or shown)),
                          encoding="utf-8")
        log.ok(f"the key of carrier '{carrier.name}' is kept in {record.relative_to(root)}; commit it")
    shutil.copyfile(record, work / KNOWN_HOSTS)
    return 0


#: What Pulumi calls the container in its state.
CONTAINER = "proxmoxve:index/containerLegacy:ContainerLegacy"


def _stack(state: Path, name: str) -> Path:
    """The file Pulumi keeps the state of this carrier in."""
    return state / ".pulumi/stacks/simplon-carrier" / f"{name}.json"


def _resource(state: Path, name: str, kind: str) -> "dict[str, object]":
    """The resource of this kind in Pulumi's state of the carrier, or nothing. Not one an operation that was broken off
    was about to make, and not an old one that only waits to be deleted."""
    stack = _stack(state, name)
    if not stack.is_file():
        return {}
    try:
        latest = json.loads(stack.read_text(encoding="utf-8")).get("checkpoint", {}).get("latest") or {}
    except (ValueError, AttributeError) as error:
        log.die(f"Pulumi's state of carrier '{name}' cannot be read: {stack}: {error}. Nothing was changed. When a merge left its "
                f"marks in it, take one side of it whole: the one of the last run")
    return next((one for one in latest.get("resources") or [] if one.get("type") == kind and not one.get("delete")), {})


def _managed(state: Path, name: str) -> bool:
    """Whether Pulumi's state holds the firewall of this carrier, so that the kernel made it."""
    return bool(_resource(state, name, "proxmoxve:firewall/rulesLegacy:RulesLegacy"))


def _built(state: Path, name: str) -> str:
    """When Pulumi made the container, or nothing when it made none. Its number is no mark: Proxmox gives it out again."""
    return str(_resource(state, name, CONTAINER).get("created") or "")


def _vmid(carrier: carrierspec.Carrier, machine: carrierspec.Proxmox, token: str, ca: str, state: Path) -> int:
    """The number of the container Pulumi made, or 0 when it made none or Proxmox lists none of that number and name.
    By the number, because a run that was cut off may have left another container of the same name."""
    made = int(str(_resource(state, carrier.name, CONTAINER).get("id") or 0))
    listed = proxmoxapi.container_ids(machine.endpoint, token, machine.node, carrier.name, insecure=machine.insecure, ca=ca)
    return made if made in listed else 0


def _said(rule: "Mapping[str, object]") -> str:
    """A rule of Proxmox as a person reads it."""
    what = rule.get("macro") or f"{rule.get('proto') or 'any protocol'} {rule.get('dport') or 'every port'}"
    if rule.get("type") == "group":
        what = f"the group {rule.get('action')}"
    elif (rule.get("type"), rule.get("action")) != ("in", "ACCEPT"):
        what = f"{rule.get('type')} {rule.get('action')} {what}"
    return f"{what} from {rule.get('source') or 'anywhere'}"


def _by_hand(found: proxmoxapi.Firewall, managed: bool) -> list[str]:
    """What a person set in the container's firewall and the declared one would replace (si#1409)."""
    ours = " (left by an earlier run of this command, safe to remove)"
    rules = [_said(rule) + ours * (rule.get("comment") == FIREWALL_MARK) for rule in found.rules
             if not managed or rule.get("comment") != FIREWALL_MARK]
    return rules + [f"{name} {value}, where the kernel sets {FIREWALL_OPTIONS[name]}" for name, value in sorted(found.options.items())
                    if FIREWALL_OPTIONS.get(name, value) != value]


def _differs(found: proxmoxapi.Firewall, declared: "tuple[tuple[int, str], ...]") -> list[str]:
    """Where the firewall in Proxmox is not the declared one."""
    lets_in = [(str(rule.get("dport")), str(rule.get("source"))) for rule in found.rules
               if (rule.get("type"), rule.get("action"), rule.get("proto"), str(rule.get("enable"))) == ("in", "ACCEPT", "tcp", "1")
               and not any(rule.get(key) for key in ("dest", "sport", "macro", "iface"))]
    wanted = [(str(port), source) for port, source in declared]
    said = [f"tcp {port} from {source} is missing" for port, source in wanted if (port, source) not in lets_in]
    said += [f"{_said(rule)} is not declared" for rule in found.rules
             if (str(rule.get("dport")), str(rule.get("source"))) not in wanted]
    options = {**FIREWALL_OPTIONS, "enable": "1", "policy_in": "DROP"}
    said += [f"{name} is {found.options.get(name, 'not set')} and not {value}" for name, value in options.items()
             if found.options.get(name) != value]
    return said + [f"the firewall is off at the interface {name}, so everybody gets in there" for name, on
                   in found.interfaces.items() if not on]


def _blocked(address: str, ports: "list[int]") -> list[int]:
    """The ports at which this machine gets no answer. A refused connection is an answer: the firewall let it through, and
    nothing listens there. Silence says nothing about a port where nothing listens yet (si#1472). Asked until all answer, or `SSH_START_S` is over."""
    deadline = time.monotonic() + SSH_START_S
    while True:
        silent = []
        for port in ports:
            try:
                with socket.create_connection((address, port), timeout=5):
                    pass
            except ConnectionRefusedError:
                pass
            except OSError:
                silent.append(port)
        if not silent or time.monotonic() > deadline:
            return silent
        time.sleep(3)


def _authority(carrier: carrierspec.Carrier, machine: carrierspec.Proxmox, root: Path) -> str:
    """The file of the authority that signed Proxmox's certificate, or nothing when the carrier names none (si#1410)."""
    if not machine.ca_file:
        return ""
    ca = str(root / machine.ca_file)
    problem = proxmoxapi.no_authority(ca)
    if problem:
        log.die(f"carrier '{carrier.name}': `ca_file: {machine.ca_file}` is no certificate authority ({problem}). It is a PEM "
                f"file, named from the product's root; a kernel in a container sees nothing outside that")
    return ca


def up(environment: str = "") -> int:
    """Make the carrier this environment stands on: the machine, and what it declares on top of it.

    TWO SHAPES SINCE si#258, and the second one is the finding rather than a feature. A carrier that
    declares a `portainer:` gets the machine and the Portainer, as before. A carrier that declares none
    gets the machine and NOTHING ELSE - reported as its own outcome, because before this the
    apt -> Docker -> Portainer playbook ran at the end of every run with no branch in it, and a product
    that wanted a machine got a workload it had not asked for.

    IT IS ITS OWN COMMAND AND NOT A PREAMBLE TO `deploy up` (owner decision, 2026-09-14). Two verbs,
    two verdicts: when setting a carrier up fails, it says so instead of taking a deployment down with
    it - and a `deploy up` that created an LXC the first time it ran would be a very large command.

    ONE CARRIER SERVES MANY ENVIRONMENTS, which is why the hostname is the CARRIER's name and not the
    environment's. biz-cockpit's `test` and `prod` share one machine and are separated inside it; an
    implementation that named the machine after the environment would have quietly ruled that out.
    """
    environment_, carrier, machine = _carrier_of(context.current().manifest_data(), environment)
    stacks = [_proxy_phase(carrier)] if carrier.proxy else []
    if carrier.certificates is not None or carrier.nexus is not None:
        try:  # asked before anything is made
            if carrier.certificates is not None:
                carrierproxy.provider_values(carrier.certificates)
            if carrier.nexus is not None:
                stacks += _nexus_phases(carrier, carrier.nexus, carriernexus.password(carrier.nexus))
        except portainer.PortainerError as error:
            log.die(f"carrier '{carrier.name}': {error}")
            return 1
    if machine is None:
        return steps.run_phases("deploy:carrier", stacks)
    check_no_password(machine)
    # Called for its REFUSALS, not for its value: the password now reaches Ansible through the
    # environment, and what this returns is thrown away. Reading it here all the same is what stops a
    # carrier being built whose Portainer would then lock itself - the check belongs before the machine
    # exists, not after. Skipped for a carrier that declares no Portainer (si#258): there is no admin
    # account to be locked out of, so demanding a password for one would refuse a carrier that works.
    if carrier.portainer is not None:
        portainer_password(carrier)
    # The runner's registration token, for the same reason and with the same skip (si#781).
    if carrier.runner is not None:
        runner_token(carrier)
    # The key, for the same reason and with the same skip: a carrier with nothing to install reaches no
    # machine over ssh. Before si#819 this came after `_pulumi`, so a missing key cost an LXC.
    if carrier.portainer is not None or carrier.runner is not None:
        private_key(carrier)
    root = context.current().root
    token = _token(carrier, machine)

    missing = [name for name, value in (("endpoint", machine.endpoint),
                                        ("template", machine.template),
                                        ("storage", machine.storage),
                                        ("ssh_key", machine.ssh_key)) if not value]
    if missing:
        log.die(f"carrier '{carrier.name}' declares no {', '.join(missing)} - every one of them is "
                f"configuration and belongs in the manifest")
        return 1

    ca = _authority(carrier, machine, root)
    # Asked HERE, where the terminal is: a phase's stdout is a log, and says no (si#1335).
    mint = interactive()
    shown: list[str] = []
    program, address = root, ""
    provider = root

    def storage() -> int:
        # THE REFUSAL THAT USED TO ARRIVE THREE MINUTES LATE. Asked here, before a container starts.
        try:
            proxmoxapi.check_storage(machine.endpoint, token, machine.node,
                                     machine.storage, insecure=machine.insecure, ca=ca)
        except proxmoxapi.ProxmoxError as error:
            log.die(f"carrier '{carrier.name}': {error}")
            return 1
        return 0

    def known() -> int:
        """No second container of the same name (si#1409): Proxmox would take it, and Pulumi makes what its state lacks."""
        if _resource(root / STATE_DIR, carrier.name, CONTAINER):
            return 0
        try:
            there = proxmoxapi.named(machine.endpoint, token, machine.node, carrier.name, insecure=machine.insecure, ca=ca)
        except proxmoxapi.ProxmoxError as error:
            log.error(f"carrier '{carrier.name}': {error}")
            return 1
        if there:
            log.error(f"Proxmox already has a container named '{carrier.name}' ({', '.join(f'{vmid} on {node}' for vmid, node in there)}), "
                      f"and Pulumi's state here does not hold it, so this run would make a second one. Nothing was changed. If "
                      f"it is this carrier, bring back {STATE_DIR}/{_stack(Path(), carrier.name)} as it was after the last run. "
                      f"Or an earlier run was cut off while it made it; then remove it in Proxmox. If it is something else, "
                      f"rename or remove it there. Then run this again")
            return 1
        return 0

    before: proxmoxapi.Firewall | None = None

    def firewall_now() -> "proxmoxapi.Firewall | None":
        vmid = _vmid(carrier, machine, token, ca, root / STATE_DIR)
        if not vmid:
            return None
        return proxmoxapi.firewall(machine.endpoint, token, machine.node, vmid, insecure=machine.insecure, ca=ca)

    def replaceable() -> int:
        nonlocal before
        try:
            before = firewall_now()
        except proxmoxapi.ProxmoxError as error:
            log.error(f"carrier '{carrier.name}': {error}")
            return 1
        by_hand = _by_hand(before, _managed(root / STATE_DIR, carrier.name)) if before is not None else []
        if by_hand:
            log.error(f"the firewall of carrier '{carrier.name}' holds what this product's state does not know, and `firewall:` "
                      f"would replace it: {'; '.join(by_hand)}. Nothing was changed. Write into `firewall:` what is to stay. Then, "
                      f"in Proxmox, switch the container's firewall off first (Firewall, Options), because without rules it "
                      f"lets nobody in, take these out, and run this again")
            return 1
        return 0

    def let_in(port: int) -> int:
        """Whether the declared firewall lets this machine in at `port`. Asked of the container, not worked out: an address
        changes on its way through a router. Something has to listen there: behind Proxmox's firewall a closed port may
        stay silent, exactly like one that is shut (measured, si#1472)."""
        try:
            now = firewall_now()
        except proxmoxapi.ProxmoxError as error:
            log.error(f"carrier '{carrier.name}': {error}")
            return 1
        if now != before and port == carrierspec.SSH_PORT:
            time.sleep(FIREWALL_APPLIES_S)
        if not _blocked(address, [port]):
            return 0
        said = (f"carrier '{carrier.name}' does not answer this machine at port {port} ({address}). "
                f"Is the address this machine has there under `from:` in `firewall:`?")
        if before is not None and before.in_force:
            log.error(f"{said} The firewall was on before this run and stays on. Correct `firewall:` and run this again: the "
                      f"rules are changed through Proxmox, so that works from here")
        elif port != carrierspec.SSH_PORT:      # what the firewall protects is installed by now, so it is not taken away
            log.error(f"{said} The firewall stays on, because Portainer is installed. Correct `firewall:` and run this again: "
                      f"the rules are changed through Proxmox, so that works from here")
        elif _pulumi(carrier, machine, token, program, root / STATE_DIR, carrier.name, provider=provider, ca=ca,
                     enforced=False) == 0:
            log.error(f"{said} The firewall was off before this run and is off again. Correct `firewall:` and run this again")
        else:
            log.error(f"{said} Switching the firewall off again failed too, so it is still on")
        return 1

    def datacenter() -> "bool | None":
        """Whether the datacenter's switch is on, or None after saying that it is not known."""
        try:
            return proxmoxapi.datacenter_firewall(machine.endpoint, token, insecure=machine.insecure, ca=ca)
        except proxmoxapi.ProxmoxError as error:
            log.warn(f"whether the firewall is on at all is not known: {error}. Without the switch of the datacenter no rule "
                     f"applies, and then this run has not shown that the firewall lets this machine in. The token needs "
                     f"Sys.Audit on `/` to see it")
            return None

    def foretell() -> None:
        """What the firewall lacks, said early: a run that stops at the proxy or the package server never reaches the end."""
        closed = [port for port in (carrierproxy.HTTP_PORT, carrierproxy.HTTPS_PORT)
                  if carrier.proxy and port not in {port for port, _ in machine.firewall or ()}]
        if closed:
            log.warn(f"`firewall:` lets nobody in at port {' and '.join(map(str, closed))}, where the shared proxy answers")
        if datacenter() is False:
            log.warn("the firewall does NOT apply: it is off for the datacenter. Nothing is filtered until somebody switches it "
                     "on in Proxmox under Datacenter, Firewall, Options. This run goes on and is red at its end")

    def as_declared() -> int:
        try:
            now = firewall_now()
        except proxmoxapi.ProxmoxError as error:
            log.error(f"carrier '{carrier.name}': {error}")
            return 1
        declared = machine.firewall or ()
        wrong = _differs(now, declared) if now is not None else ["the container is gone"]
        if wrong:
            log.error(f"the firewall of carrier '{carrier.name}' is not as declared: {'; '.join(wrong)}. Run this again. An "
                      f"interface is switched on in Proxmox (Network, the interface, Firewall)")
            return 1
        on = datacenter()
        if on is None:
            return 0
        if not on:
            log.error("the firewall is as declared and does NOT apply: it is off for the datacenter. That switch is for every "
                      "guest, so this command never sets it. Somebody who knows them all does, in Proxmox under Datacenter, "
                      "Firewall, Options. Nothing was filtered in this run, so it has not shown that the firewall lets this "
                      "machine in: run this command again right after the switch is on")
            return 1
        log.ok(f"the firewall of carrier '{carrier.name}' is as declared and on")
        return 0

    def provided() -> int:
        nonlocal provider
        found = _provider()
        provider = found or provider
        return int(found is None)

    def created() -> int:
        nonlocal program
        log.info(f"carrier '{carrier.name}' for environment '{environment_.name}' on "
                 f"{machine.node} ({machine.kind})")
        program = render(carrier, root)
        rc = _pulumi(carrier, machine, token, program, root / STATE_DIR, carrier.name, provider=provider, ca=ca)
        if rc != 0:
            log.error(f"the carrier was not created (pulumi exited {rc}), so nothing was configured on it")
        there = _there(carrier, machine, token, ca, root / STATE_DIR)
        return rc or int(not there)

    def reached() -> int:
        nonlocal address
        address = _address(carrier, machine, token, ca, root / STATE_DIR)
        if not address:
            log.error(f"carrier '{carrier.name}' has no address yet - it is created but its interface has "
                      f"not answered. Run this again in a moment; nothing was lost")
            return 1
        if machine.firewall is None:
            return 0
        foretell()
        return let_in(carrierspec.SSH_PORT)

    def recognised() -> int:
        try:
            return _recognise(carrier, machine, token, ca, address, program, root)
        except proxmoxapi.ProxmoxError as error:
            log.error(f"carrier '{carrier.name}': {error}")
            return 1

    def installed() -> int:
        return _ansible(carrier, address, program, PORTAINER_PORT, directories_on(carrier.name), mint=mint,
                        shown=shown)

    halves = [name for name, half in (("portainer", carrier.portainer), ("runner", carrier.runner)) if half is not None]
    walled = machine.firewall is not None
    phases = [steps.Phase("storage", storage, f"The storage {machine.storage} takes a container"),
              steps.Phase("container name", known, f"No other container is named {carrier.name}")]
    if walled:
        phases.append(steps.Phase("rules", replaceable, "No firewall rule made by hand would be replaced"))
    phases += [steps.Phase("provider", provided, "Pulumi's Proxmox provider is on this machine"),
               steps.Phase("machine", created, f"Pulumi creates {carrier.name} on {machine.node}")]
    if halves:
        phases += [steps.Phase("address", reached, "The address Proxmox reports for it"),
                   steps.Phase("host key", recognised, "The container is the one Proxmox made"),
                   steps.Phase("docker", installed, f"Ansible installs docker, {', '.join(halves)}")]
        if walled and carrier.portainer is not None:
            phases.append(steps.Phase("portainer port", lambda: let_in(PORTAINER_PORT), "The firewall lets this machine in at Portainer"))
    phases += stacks
    if walled:
        phases.append(steps.Phase("firewall", as_declared, "The firewall is as declared, and on"))
    try:
        rc = steps.run_phases("deploy:carrier", phases)
    finally:
        for line in shown:
            print(line, flush=True)
    if rc == 0 and not halves:
        # THE MACHINE IS THE WHOLE OUTCOME, and saying so is the point of si#258. Before it, an
        # apt -> Docker -> Portainer playbook ran here with no branch in it, so a carrier that wanted a
        # machine got a workload it never asked for - and on a machine with no apt, a red run. "Created
        # and not configured" is a third outcome beside created-and-configured and failed, and it is
        # reported as one rather than left to be inferred from a log that stops early.
        log.ok(f"carrier '{carrier.name}' exists on {machine.node} and nothing was installed on "
               f"it - it declares no `portainer:` and no `runner:`, so what runs on it is this product's own to "
               f"deploy")
    return rc


def _stack_target(carrier: carrierspec.Carrier, stack: str, what: str) -> "portainer.PortainerTarget | None":
    """Where the carrier's own `stack` goes, or None after saying why it cannot be set up yet."""
    try:
        # `from_carrier` lets an exported PORTAINER_STACK win, and that names an application's stack
        return replace(portainer.PortainerTarget.from_carrier(carrier, stack), stack_name=stack)
    except portainer.PortainerError as error:
        log.error(f"{what} is not set up yet: {error} On a carrier made just now the token is the one shown at the end of "
                  f"this run; set it and run this command again")
        return None


def _proxy_phase(carrier: carrierspec.Carrier) -> steps.Phase:
    """The shared proxy as a stack in the carrier's Portainer (si#1338). Through Portainer's API and not by a play,
    so a Portainer somebody else built gets it too."""
    def proxied() -> int:
        target = _stack_target(carrier, carrierproxy.STACK, "the proxy")
        if target is None:
            return 1
        try:
            log.ok(carrierproxy.install(target, carrier.certificates))
        except portainer.PortainerError as error:
            log.error(f"carrier '{carrier.name}': {error}")
            return 1
        return 0

    return steps.Phase("proxy", proxied, "The shared proxy answers on the carrier")


def _nexus_phases(carrier: carrierspec.Carrier, nexus: carrierspec.Nexus, secret: str) -> "list[steps.Phase]":
    """The network's package server as a stack in the carrier's Portainer (si#1393): up, as declared, and serving. The last
    one is red until a person has agreed to what only a person may agree to."""
    waiting: list[str] = []
    name = carriernexus.route(nexus)

    def within(work: "Callable[[portainer.PortainerTarget], int]") -> int:
        target = _stack_target(carrier, carriernexus.STACK, "the package server")
        if target is None:
            return 1
        try:
            return work(target)
        except portainer.PortainerError as error:
            log.error(f"carrier '{carrier.name}': {error}")
            return 1

    def started(target: portainer.PortainerTarget) -> int:
        if carrier.proxmox is None:
            log.warn("the package server shares this machine's disk with everything else on it. Nexus only warns when it "
                     "is full, so a machine of its own is the safer place")
        carrierproxy.check(carriernexus.beside(target), name)
        log.ok(carriernexus.bring_up(target, nexus))
        return 0

    def secured(target: portainer.PortainerTarget) -> int:
        carrierproxy.closed(target, name)
        carrierproxy.register(carriernexus.beside(target), name)
        log.ok(name.said())
        return 0

    def declared(target: portainer.PortainerTarget) -> int:
        nonlocal waiting
        done = carriernexus.set_up(target, nexus, secret)
        waiting = done.waiting
        for item in done.items:
            (log.error if item.failed else log.ok if item.wrote else log.info)(item.line())
        for note in done.notes:
            log.warn(note)
        if nexusapi.failures(done.items):
            return 1
        if not any(item.wrote for item in done.items):
            log.ok("the package server is as declared, nothing was changed")
        return 0

    def serving(target: portainer.PortainerTarget) -> int:
        if waiting:
            log.error(carriernexus.please_agree(nexus, waiting))
            return 1
        served = carriernexus.proven(target)
        for name, verdict in served:
            (log.ok if verdict.serves is nexusclient.Serves.YES else log.error)(f"repository {name}: {verdict.said}")
        if not all(verdict.serves is nexusclient.Serves.YES for _, verdict in served):
            return 1
        log.ok(f"a machine uses it with {nexusclient.VARIABLE}={carriernexus.url(nexus)}")
        return 0

    return [steps.Phase("nexus", lambda: within(started), "Nexus and its database run and take writes"),
            steps.Phase("name", lambda: within(secured), "The carrier's proxy leads the server's name to it, with a certificate"),
            steps.Phase("repositories", lambda: within(declared), "What the model declares is on the server"),
            steps.Phase("serving", lambda: within(serving), "Everybody can load one file of each repository")]


def _there(carrier: carrierspec.Carrier, machine: carrierspec.Proxmox, token: str, ca: str, state: Path) -> bool:
    """Whether Proxmox still has the container Pulumi knows, and when it has not, the way out. The kernel makes no new one
    by itself: a container on another node, or one the token may not see, gets the same answer. Where Pulumi knows none,
    what it said about this run stands."""
    made = _resource(state, carrier.name, CONTAINER).get("id")
    if not made:
        return True
    try:
        listed = proxmoxapi.container_ids(machine.endpoint, token, machine.node, carrier.name, insecure=machine.insecure, ca=ca)
    except proxmoxapi.ProxmoxError as error:
        log.error(f"whether the container of carrier '{carrier.name}' is there is not known: {error}. Run this again")
        return False
    left = [f"{vmid} on {machine.node}" for vmid in listed if str(vmid) != str(made)]
    if len(left) == len(listed):
        log.error(f"carrier '{carrier.name}' is gone from {machine.node}, or it was moved to another node, or this token may not "
                  f"see it, and Pulumi's state still holds it. Look in Proxmox first which of these it is. Only if the container "
                  f"was deleted, delete {STATE_DIR}/{_stack(Path(), carrier.name)} and run this again: that makes a new one")
        return False
    if left:
        log.warn(f"Proxmox has more than one container named '{carrier.name}'. This command uses {made}, the one in Pulumi's "
                 f"state. Probably left over from a run that was cut off: {', '.join(left)}. Look at it, and remove it in Proxmox")
    return True


def _address(carrier: carrierspec.Carrier, machine: carrierspec.Proxmox, token: str, ca: str, state: Path) -> str:
    """The carrier's own IPv4, asked of Proxmox rather than guessed from a lease file.

    A container on DHCP has no address the manifest could carry, and the node knows it - which is the
    one piece of runtime truth this command needs and the only reason it asks twice.
    """
    try:
        vmid = _vmid(carrier, machine, token, ca, state)
        if not vmid:
            log.error(f"no container named '{carrier.name}' on {machine.node}, though the "
                      f"carrier run reported success - which is a disagreement worth reading before "
                      f"running anything again")
            return ""
        return proxmoxapi.address(machine.endpoint, token, machine.node, vmid,
                                  insecure=machine.insecure, ca=ca)
    except proxmoxapi.ProxmoxError as error:
        log.error(f"carrier '{carrier.name}': {error}")
        return ""
