"""What an environment is realised ON, named once and pointed at many times (si#5).

THE NAME IS `carrierspec` AND NOT `carriers`, which is si#37's rule rather than a preference: a promised
module may not share a name with a task body, and `simplon.tasks.carrier` is the body that builds one.
`simplon.images` against `simplon.tasks.image` were one character of path apart and the reader at the
call site had nothing to go on; the library half is the half that gets renamed, because it is the half a
product types. The manifest section is still `carriers:` - what is renamed is the module, not the
vocabulary.

WHY A SECTION OF ITS OWN AND NOT MORE KEYS ON AN ENVIRONMENT. A Portainer serves several applications
and, on the same instance, several environments - the owner's own shape, and biz-cockpit's: their `test`
and `prod` share ONE carrier and are separated by directory. Written into each environment, the carrier
would then stand in the document two or three times, and two environments on the same Portainer could
drift apart without anything noticing. That is the second-source defect this repository removes
everywhere else, and a section is what removes it here: the carrier is stated once and referred to.

WHAT THIS IS NOT. It is not the backend seam. `simplon.adapters.backend` stays what it is - the ONE axis meant to
be extended, where a product registers an implementation per backend name - and an environment still
declares its `backend:`. A carrier is the DATA that backend needs, not a second way to select one. The
two answer different questions: `backend:` says who deploys, `carrier:` says onto what.

NOTHING HERE MAY HOLD A SECRET, and the guarantee is structural rather than advisory. `credentials.py`
records why - a product repository leaked a token out of a committed YAML file once, and *"leaving no
such field is what stops that repeating"*. So `portainer:` takes `url_from:`, a credential PREFIX, and
an unknown key under either block is REFUSED rather than ignored: a `token: ghp_...` typed into this
section has to fail loudly, and a parser that skipped what it did not recognise would let it sit in a
committed file instead.

WHAT A CARRIER IS, RESTATED AFTER si#258. It is a MACHINE on a Proxmox node, and optionally the one
thing this kernel knows how to install on it. The `portainer:` half used to be required, which made
"carrier" and "Portainer host" the same word - and `deploy carrier` proved it by running an
apt -> Docker -> Portainer playbook at the end of every run, with no branch in it. A carrier that omits
the block is created and not configured, and that outcome is reported rather than implied.

si#781 ADDED A SECOND THING TO INSTALL, `runner:` - a self-hosted GitHub Actions runner registered on one
repository. It is a block of its own beside `portainer:` rather than a value of it, and either, both or
neither may be declared; `deploy carrier` runs one play per declared half.

WHY THE CHAIN IS TWO NAMED BLOCKS AND NOT A GENERAL LIST OF LAYERS. The expressive form was considered
and declined with a number: `backend: local` is the only value in all eight environments of all six
products this kernel can reach. A general layer mechanism for a chain nobody declares yet is the kind of
flexibility si#48 counts as rule creep. The form here carries both chains that two consumers have
actually described - Proxmox -> Portainer -> stack, and Proxmox -> compose -> app behind Caddy - and the
general list stays the way out if a third arrives that it cannot carry.
"""
from __future__ import annotations

import ipaddress
import re
import urllib.parse
from typing import Mapping, NamedTuple

#: The manifest section this module owns.
SECTION = "carriers"

#: What a Proxmox carrier may be. Both, and it is per environment (owner decision, 2026-09-05): an LXC
#: is cheaper and a VM is what you reach for when the workload will not live in a container.
LXC = "lxc"
VM = "vm"
KINDS = (LXC, VM)

#: The keys each block accepts. Named rather than implied, because the refusal of everything else is the
#: whole of the no-secret guarantee: a key that is not here is a key that fails.
#:
#: WHAT IS HERE IS CONFIGURATION AND ONLY CONFIGURATION (owner, 2026-09-14: "die Konfiguration muss im
#: manifest stehen"). The endpoint, the node, the datastores and the sizes are facts about a machine and
#: belong in the file a reviewer reads. The API token is not, and has no key: `token_from:` names the
#: PREFIX it is read from, exactly as `url_from:` does for Portainer.
#:
#: `nesting` AND `keyctl` ARE NOT HERE, AND THAT IS THE POINT. An unprivileged LXC will not start a
#: Docker daemon without both, and si#5 recorded the failure mode in one sentence: whoever sets them by
#: hand once forgets them. They are therefore not a field a product may get wrong - they are what a
#: carrier IS, set by the kernel on every container it creates.
PROXMOX_KEYS = ("endpoint", "token_from", "insecure", "ca_file", "node", "kind",
                "template", "storage", "cores", "memory", "disk", "ssh_key", "firewall")
FIREWALL_KEYS = ("ports", "from")
PORTAINER_KEYS = ("url_from", "endpoint", "insecure", "from_estate")
#: si#781. `token_from:` is a PREFIX like Proxmox's: `token_from: COCKPIT` reads `COCKPIT_RUNNER_TOKEN`.
RUNNER_KEYS = ("repository", "labels", "token_from")
#: si#1338. The block is the switch: the proxy listens on 80 and 443, or it is not shared. `certificates:` (si#1408) lets it
#: get them for the names that ask for one.
PROXY_KEYS = ("certificates",)
CERTIFICATES_KEYS = ("dns_provider", "dns_variables", "staging", "wait")
#: si#1393. `password_from:` is a PREFIX: `PACKAGES` reads `PACKAGES_PASSWORD`. No key names a login for an upstream,
#: because everybody in the network may read what the server copies.
NEXUS_KEYS = ("host", "port", "keep_days", "password_from", "repositories")
NEXUS_REPOSITORY_KEYS = ("name", "format", "upstream")
#: What `format:` may say: the formats the kernel knows how to create. apt is not among them, because an apt repository
#: also needs a distribution, and every Dockerfile would have to be told about it.
NEXUS_FORMATS = ("docker", "maven", "npm", "nuget", "pypi", "raw")

#: A public name: the certificate is for it, and no authority makes one for a name without a dot.
_PUBLIC_NAME = re.compile(r"(?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)+[a-z](?:[a-z0-9-]*[a-z0-9])")
#: A provider's name as Traefik writes it. The kernel has no list of them: Traefik says when it does not know one.
_DNS_PROVIDER = re.compile(r"[A-Za-z0-9-]+")
_VARIABLE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")

#: Nexus' own rule for a repository's name.
_NEXUS_NAME = re.compile(r"[A-Za-z0-9-][A-Za-z0-9._-]*")

#: GitHub's own characters for `owner/name` (si#815): an owner is letters, digits and `-`, a repository's
#: name adds `.` and `_`.
_GITHUB_REPOSITORY = re.compile(r"[A-Za-z0-9-]+/[A-Za-z0-9._-]+")

#: Proxmox's own rule for a container's hostname (si#820): its `dns-name` format, read off pve-common's
#: `pve_verify_dns_name` (fetched 2026-11-21) - LXC `hostname` is `format => 'dns-name'` - and copied as it
#: stands into bpg's provider as `HostnameValidator`. A carrier with `proxmox:` names its container by its
#: own name, so a name outside this is one no carrier could be made with.
_PROXMOX_HOSTNAME = re.compile(r"([a-zA-Z0-9]([a-zA-Z0-9-]*[a-zA-Z0-9])?\.)*[a-zA-Z0-9]([a-zA-Z0-9-]*[a-zA-Z0-9])?")

#: The defaults, READ OFF the community helper script rather than invented (`ct/docker.sh`, measured
#: 2026-09-14): `var_cpu=2`, `var_ram=2048`, `var_disk=4` for its Debian path. A carrier that says
#: nothing gets what the tool the owner named would have given it.
DEFAULT_CORES = 2
DEFAULT_MEMORY_MB = 2048
DEFAULT_DISK_GB = 4

#: Portainer's own default endpoint id, the local Docker environment it manages. A carrier that says
#: nothing means the one Portainer creates for itself, which is what a single-host install has.
DEFAULT_ENDPOINT = 1


#: Where the kernel itself reaches a carrier it installs something on: over SSH, and on the port Portainer's image listens on.
SSH_PORT = 22
PORTAINER_PORT = 9443

#: How long the proxy waits between writing an entry into the zone and asking for the certificate, and the most it may.
DEFAULT_WAIT_S = 60


class Certificates(NamedTuple):
    """How a carrier's proxy gets certificates (si#1408): from Let's Encrypt, for an entry in the name's DNS zone, so no name need
    be reachable from the internet. `dns_provider` is Traefik's own name of whoever serves the zone, and `dns_variables` are the
    environment variables Traefik documents for it: the names, never a value.

    `wait` IS A WAIT AND NO LOOK. Some networks answer every DNS question from a cache of their own, also one meant for a public
    server, and keep "there is no such entry" for half an hour: whoever looks a moment too early then waits in vain. So nobody
    looks from here, and Let's Encrypt decides."""

    dns_provider: str
    dns_variables: tuple[str, ...] = ()
    staging: bool = False
    wait: int = DEFAULT_WAIT_S


class Proxmox(NamedTuple):
    """The Proxmox half: where the API is, which node, and what to put on it.

    `token_from` is a credential PREFIX like Portainer's `url_from` - `PROXMOX` means the token is read
    from `PROXMOX_API_TOKEN` - so this tuple carries no secret and the manifest has no field for one.

    `insecure` skips TLS verification, which a fresh Proxmox needs because it answers with a
    self-signed certificate. It defaults to FALSE: a product that wants the weaker check has to say so
    in its own file, where a reviewer sees it, rather than inheriting it from a kernel that decided
    verification was inconvenient.

    `ca_file` (si#1410) is the way without the weaker check: the certificate of the authority that signed Proxmox's, as a
    path from the product's root. It is trusted beside the authorities the system knows.

    `firewall` (si#1409) is who gets in: a TCP port and one network each, and nobody else. None is a carrier that says
    nothing about its firewall, which the kernel then leaves alone; an empty one lets nobody in.
    """

    node: str
    kind: str
    endpoint: str = ""
    token_from: str = ""
    insecure: bool = False
    template: str = ""
    storage: str = ""
    cores: int = DEFAULT_CORES
    memory: int = DEFAULT_MEMORY_MB
    disk: int = DEFAULT_DISK_GB
    ssh_key: str = ""
    ca_file: str = ""
    firewall: "tuple[tuple[int, str], ...] | None" = None


class Portainer(NamedTuple):
    """The Portainer half. `url_from` is the credential PREFIX, so `PORTAINER` means `PORTAINER_URL` and
    `PORTAINER_TOKEN` - the convention `credentials.py` fixed and `portainer.PortainerTarget.from_env`
    already reads.

    `insecure` arrived with the backend (si#5, slice 3) and it is a MEASUREMENT rather than a symmetry
    with `Proxmox.insecure`: the Portainer the kernel installs answers on 9443 with a certificate it
    generated for itself, and against the real carrier on 2026-09-16 a verifying request failed with
    `CERTIFICATE_VERIFY_FAILED: self-signed certificate` while the same request with verification off
    answered 200. Without this key the backend could not reach the Portainer the kernel's own
    `deploy carrier` had just built. It defaults to FALSE for the same reason Proxmox's does - a product
    that wants the weaker check says so in the file a reviewer reads.
    """

    url_from: str
    endpoint: int
    insecure: bool = False
    #: si#1149, written by `build:library`: which Docker environment, and whether its certificate is checked, are the
    #: estate's to say, in `<url_from>_ENDPOINT` and `<url_from>_INSECURE`.
    from_estate: bool = False


class Runner(NamedTuple):
    """The runner half (si#781): a self-hosted GitHub Actions runner, registered on ONE repository.

    `repository` is `owner/name` and nothing else - the runner registers at `https://github.com/<it>`, so a
    URL here would register at `https://github.com/https://...`. `labels` are the runner's own; when the
    manifest names none it carries the carrier's name, because `runners.resolve` refuses a self-hosted job
    that names no label of its own and a runner with only GitHub's defaults could never be reached by a
    generated workflow. `token_from` is the PREFIX the registration token is read from at run time, so this
    tuple carries no secret and the manifest has no field for one.
    """

    repository: str
    labels: tuple[str, ...]
    token_from: str


class NexusRepository(NamedTuple):
    """One repository of the package server: a copy of what `upstream` serves, filled as it is asked for."""

    name: str
    format: str
    upstream: str


#: The repositories every server the kernel sets up has. THE NAMES ARE FIXED, because everybody who loads through the
#: server derives an address from them.
NEXUS_REPOSITORIES: tuple[NexusRepository, ...] = (
    NexusRepository("docker-hub", "docker", "https://registry-1.docker.io"),
    NexusRepository("ghcr", "docker", "https://ghcr.io"),
    NexusRepository("npm", "npm", "https://registry.npmjs.org/"),
    NexusRepository("pypi", "pypi", "https://pypi.org/"),
    NexusRepository("maven-central", "maven", "https://repo1.maven.org/maven2/"),
    NexusRepository("gradle-plugins", "maven", "https://plugins.gradle.org/m2/"),
    NexusRepository("nuget", "nuget", "https://api.nuget.org/v3/index.json"),
    NexusRepository("files-github", "raw", "https://github.com/"),
    NexusRepository("files-nodejs", "raw", "https://nodejs.org/dist/"),
)


class Nexus(NamedTuple):
    """The package server's half (si#1393). `repositories` are the kernel's and then the added ones.

    `host` is the public name the carrier's proxy has a certificate for, `port` where that proxy finds the server on the
    carrier's 127.0.0.1."""
    host: str
    port: int
    keep_days: int
    password_from: str
    repositories: tuple[NexusRepository, ...] = NEXUS_REPOSITORIES


class Carrier(NamedTuple):
    """One named carrier: a machine, and what the kernel installs on it - and either half may be absent.

    `proxmox` IS OPTIONAL SINCE si#280, which is si#258's own argument arriving from the other side. A
    carrier with no `proxmox:` is a Portainer somebody else built: the machine has been running for
    months, the kernel did not make it and will not, and the only thing this manifest needs from the
    carrier is where that Portainer answers. `deploy carrier` refuses such a carrier by name, because
    there is nothing for that command to make.

    THE MEASUREMENT THAT SAYS IT IS NOT A CONVENIENCE. Every reader of `carrier.proxmox` in this kernel
    lives in `tasks/carrier.py` - the command that CREATES the machine. `portainer.PortainerTarget`
    reads `carrier.name` and `carrier.portainer` and nothing else. So a product bringing its own machine
    had to declare a block that no code on its path ever consulted, and the two values with no defaults
    (`node:`, `kind:`) had no true answer to give. A value that never has an effect is the one that is
    wrong a year later and tells nobody - this module's neighbour records the same lesson about a count
    that was wrong within two days.

    `portainer` IS OPTIONAL SINCE si#258, and the reason is a finding rather than a feature request. The
    section was written as though a carrier and a Portainer host were the same thing: `portainer:` was
    required on every carrier, and `deploy carrier` ran an apt -> Docker -> Portainer playbook at the end
    of every run with no branch in it. So the kernel's answer to "make me a machine" was always "and I
    have decided what runs on it".

    A carrier with no `portainer:` is created and NOT configured. That is a complete outcome and is
    reported as one - the machine exists, the kernel installed nothing, and the manifest says why. What
    then runs on it is the product's own business, reached through a backend it registers itself.

    It cost no manifest anything: measured 2026-09-16 over the GitHub API, not one repository in this
    family declares a `carriers:` section at all, this kernel's own included.
    """

    name: str
    proxmox: "Proxmox | None" = None
    portainer: "Portainer | None" = None
    runner: "Runner | None" = None
    #: Whether this carrier has the shared proxy (si#1338), so that its environments can be reached under names.
    proxy: bool = False
    #: How that proxy gets certificates (si#1408), or None when it gets none.
    certificates: "Certificates | None" = None
    #: The network's package server, when it stands on this carrier (si#1393).
    nexus: "Nexus | None" = None


def _block(spec: Mapping, key: str, allowed: tuple[str, ...], where: str) -> Mapping:
    """One block of a carrier, with every key it carries checked against `allowed`.

    THE UNKNOWN-KEY REFUSAL IS THE POINT, not tidiness. It is what turns a `token:` typed into this
    section from a line nobody notices into a run that stops and says so.
    """
    raw = spec.get(key)
    if raw is None:
        raise ValueError(f"{where} declares no `{key}:`, so nothing says {_what(key)}")
    if not isinstance(raw, Mapping):
        raise ValueError(f"{where}'s `{key}:` must be a mapping, not {type(raw).__name__}")
    unknown = sorted(str(k) for k in raw if str(k) not in allowed)
    if unknown:
        raise ValueError(
            f"{where}'s `{key}:` does not take {', '.join(unknown)} - it takes "
            f"{', '.join(allowed) or 'no key'}. A credential does not belong in a manifest at all: name the "
            f"environment-variable prefix with `url_from:` and keep the secret out of the file")
    return raw


def _what(key: str) -> str:
    return {"proxmox": "which node the carrier stands on",
            "portainer": "where the Portainer on it answers",
            "runner": "which repository the runner on it registers on",
            "proxy": "whether it has the shared proxy (write `proxy: {}`)",
            "nexus": "how the package server on it is set up"}.get(key, f"the `{key}:` half")


def _carrier(name: str, spec: object, where: str) -> Carrier:
    """One validated carrier. Every rule names the offending key, because the reader is looking at a
    file and needs to know which line."""
    if not isinstance(spec, Mapping):
        raise ValueError(f"{where} must be a mapping, not {type(spec).__name__}")
    if "proxmox" in spec:
        _name(name, where)

    if "proxmox" not in spec:
        # A PORTAINER SOMEBODY ELSE BUILT, which is a complete statement and not half a carrier
        # (si#280). The refusal that used to stand here demanded a `node:` and a `kind:` from every
        # carrier - true only while the kernel was assumed to have made the machine. Nothing on the
        # deploy path reads this block; `deploy carrier` does, and it says so itself.
        machine = None
    else:
        proxmox = _block(spec, "proxmox", PROXMOX_KEYS, where)
        node = str(proxmox.get("node", "")).strip()
        if not node:
            raise ValueError(f"{where}'s `proxmox:` declares no `node:`, so no host is named")
        kind = str(proxmox.get("kind", "")).strip()
        if kind not in KINDS:
            raise ValueError(
                f"{where}'s `proxmox: kind:` must be {' or '.join(KINDS)}, got '{kind}'. An {LXC} is a "
                f"container on the node, a {VM} a full machine - the choice is per environment and the "
                f"kernel cannot infer it")
        machine = _proxmox(proxmox, node, kind, where)

    runner = None
    if "runner" in spec:
        if machine is None:
            # NOTHING COULD INSTALL IT. `deploy carrier` puts a runner on the machine it has just made and
            # refuses a carrier with no `proxmox:` by name, so this half would sit in the file with no
            # command ever reading it - a value that never has an effect.
            raise ValueError(
                f"{where} declares a `runner:` and no `proxmox:`. A runner is installed only on a machine "
                f"the kernel makes, by `deploy carrier`; add the `proxmox:` half, or register the runner "
                f"on a machine you built yourself by hand")
        runner = _runner(_block(spec, "runner", RUNNER_KEYS, where), name, where)

    if machine is not None and machine.firewall is not None:
        needed = [SSH_PORT] * ("portainer" in spec or runner is not None) + [PORTAINER_PORT] * ("portainer" in spec)
        shut = [port for port in needed if port not in {port for port, _ in machine.firewall}]
        if shut:
            raise ValueError(f"{where}'s `proxmox: firewall:` lets nobody in at port {', '.join(map(str, shut))}, where "
                             f"`deploy carrier` reaches the carrier ({SSH_PORT} is SSH, {PORTAINER_PORT} Portainer). Add it, "
                             f"`from:` the machine that runs the command")

    certificates = None
    if "proxy" in spec:
        proxy = _block(spec, "proxy", PROXY_KEYS, where)
        if "certificates" in proxy:
            certificates = _certificates(proxy["certificates"], f"{where}'s `proxy: certificates:`")
        if "portainer" not in spec:
            raise ValueError(
                f"{where} declares a `proxy:` and no `portainer:`. The proxy is a stack in that Portainer, so nothing "
                f"could set it up; add the `portainer:` half, or strike `proxy:`")

    nexus = None
    if "nexus" in spec:
        nexus = _nexus(_block(spec, "nexus", NEXUS_KEYS, where), where)
        if "portainer" not in spec:
            raise ValueError(
                f"{where} declares a `nexus:` and no `portainer:`. The package server is a stack in that Portainer, so "
                f"nothing could set it up; add the `portainer:` half, or strike `nexus:`")
        if certificates is None:
            raise ValueError(
                f"{where} declares a `nexus:` and no `proxy: certificates:`. The package server is reached over HTTPS alone, "
                f"through the carrier's proxy, which needs a certificate for {nexus.host}")

    if "portainer" not in spec:
        if machine is None:
            # NEITHER HALF. Each absence is a statement on its own; both at once state nothing at all,
            # and the carrier would be a name that no command can act on - `deploy carrier` has no
            # machine to make and no backend has anywhere to put a stack.
            raise ValueError(
                f"{where} declares neither `proxmox:` nor `portainer:`, so it says nothing that can be "
                f"acted on. A carrier is a machine the kernel makes (`proxmox:`), a Portainer it can "
                f"reach (`portainer:`), or both")
        # A MACHINE AND NOTHING ELSE, which is a complete statement and not half a carrier. The refusal
        # that used to stand here said a carrier with no `portainer:` "declares no ... so nothing says
        # where the Portainer on it answers" - true only while a carrier and a Portainer host were the
        # same thing. What a product puts on the machine is now its own to say.
        return Carrier(name=name, proxmox=machine, portainer=None, runner=runner)

    portainer = _block(spec, "portainer", PORTAINER_KEYS, where)
    url_from = str(portainer.get("url_from", "")).strip()
    if not url_from:
        raise ValueError(
            f"{where}'s `portainer:` declares no `url_from:`, so nothing says where the URL and the "
            f"token are read from. It is a PREFIX, not a value: `url_from: PORTAINER` means "
            f"PORTAINER_URL and PORTAINER_TOKEN")
    if machine is not None:
        # ONLY WHERE A PLAY READS IT (si#820): a carrier the kernel makes gets the Portainer play, which
        # reads `<url_from>_PASSWORD`. A Portainer somebody else built gets no play, and the backend reads
        # its prefix in Python, which takes any name - refusing it there would cost a working manifest.
        _readable_prefix(url_from, "portainer: url_from:", where)
    raw_endpoint = portainer.get("endpoint", DEFAULT_ENDPOINT)
    try:
        endpoint = int(raw_endpoint)
    except (TypeError, ValueError):
        raise ValueError(
            f"{where}'s `portainer: endpoint:` must be a number, got {raw_endpoint!r} - it is "
            f"Portainer's own id for the Docker environment it manages") from None
    from_estate = portainer.get("from_estate", False)
    if not isinstance(from_estate, bool):
        raise ValueError(
            f"{where}'s `portainer: from_estate:` must be true or false, got {from_estate!r} - with it, "
            f"{url_from}_ENDPOINT names the Docker environment, and without it `endpoint:` does")

    return Carrier(name=name, proxmox=machine,
                   portainer=Portainer(url_from=url_from, endpoint=endpoint,
                                       insecure=_insecure(portainer, "portainer", where),
                                       from_estate=from_estate),
                   runner=runner, proxy="proxy" in spec, certificates=certificates, nexus=nexus)


def _certificates(block: object, at: str) -> Certificates:
    """How the shared proxy gets its certificates, validated (si#1408)."""
    if not isinstance(block, Mapping):
        raise ValueError(f"{at} must be a mapping with a `dns_provider:`, not {type(block).__name__}")
    unknown = sorted(str(key) for key in block if key not in CERTIFICATES_KEYS)
    if unknown:
        raise ValueError(f"{at} does not take {', '.join(unknown)}, it takes {', '.join(CERTIFICATES_KEYS)}. A token is read "
                         f"from the environment and never stands here")
    provider = str(block.get("dns_provider") or "").strip()
    if not _DNS_PROVIDER.fullmatch(provider):
        raise ValueError(f"{at} `dns_provider:` must be the name Traefik gives whoever serves the zone of the names, such as "
                         f"cloudflare, got {provider!r}")
    names = block.get("dns_variables") or ()
    if not isinstance(names, (list, tuple)) or not all(_VARIABLE.fullmatch(str(name)) for name in names):
        raise ValueError(f"{at} `dns_variables:` must be a list with the names of the environment variables Traefik reads for "
                         f"{provider}. A name, never the token itself")
    staging = block.get("staging", False)
    if not isinstance(staging, bool):
        raise ValueError(f"{at} `staging:` must be true or false, got {staging!r}")
    wait = block.get("wait", DEFAULT_WAIT_S)
    if not isinstance(wait, int) or isinstance(wait, bool) or wait < 0:
        raise ValueError(f"{at} `wait:` must be a whole number of seconds, got {wait!r}")
    return Certificates(provider, tuple(str(name) for name in names), staging, wait)


def _nexus(block: Mapping, where: str) -> Nexus:
    """The package server's half, validated (si#1393). No default for the port and the days: the first is what everybody
    else has to write down, the second decides what is deleted."""
    at = f"{where}'s `nexus:`"
    host = str(block.get("host") or "").strip().lower()
    if not host:
        raise ValueError(f"{at} declares no `host:`, the public name the server answers under. It is reached over HTTPS "
                         f"alone, and its certificate is made for that name")
    if not _PUBLIC_NAME.fullmatch(host):
        raise ValueError(f"{at} `host:` is {host!r}, and nobody makes a certificate for that: it is a public name such as "
                         f"packages.example.org, without a scheme and a port")
    if block.get("port") is None:
        raise ValueError(f"{at} declares no `port:`, so nothing says where on the carrier's 127.0.0.1 the "
                         f"proxy finds the server")
    port = block["port"]
    if not isinstance(port, int) or isinstance(port, bool) or not 1 <= port <= 65535:
        raise ValueError(f"{at} `port:` must be a number from 1 to 65535, got {port!r}")
    if block.get("keep_days") is None:
        raise ValueError(f"{at} declares no `keep_days:`, so nothing says after how many days without a request a "
                         f"package is removed")
    keep = block["keep_days"]
    if not isinstance(keep, int) or isinstance(keep, bool) or keep < 1:
        raise ValueError(f"{at} `keep_days:` must be a whole number of days, at least 1, got {keep!r}")
    password_from = str(block.get("password_from") or "").strip()
    if not password_from:
        raise ValueError(f"{at} declares no `password_from:`, so nothing says where the administrator's password is read "
                         f"from. It is a PREFIX, not a value: `password_from: PACKAGES` means PACKAGES_PASSWORD")
    added = block.get("repositories") or ()
    if not isinstance(added, (list, tuple)) or not all(isinstance(entry, Mapping) for entry in added):
        raise ValueError(f"{at} `repositories:` must be a list of `{{name, format, upstream}}` entries")
    repositories: tuple[NexusRepository, ...] = NEXUS_REPOSITORIES
    for entry in added:
        one = _nexus_repository(entry, at)
        # Nexus compares names without their case
        if any(one.name.lower() == known.name.lower() for known in repositories):
            raise ValueError(f"{at} `repositories:` names {one.name} twice; the kernel's own are "
                             f"{', '.join(known.name for known in NEXUS_REPOSITORIES)}")
        repositories = (*repositories, one)
    return Nexus(host, port, keep, password_from, repositories)


def _nexus_repository(entry: Mapping, at: str) -> NexusRepository:
    """One added repository."""
    unknown = sorted(str(key) for key in entry if key not in NEXUS_REPOSITORY_KEYS)
    if unknown:
        raise ValueError(f"{at}: an entry of `repositories:` does not take {', '.join(unknown)}, it takes "
                         f"{', '.join(NEXUS_REPOSITORY_KEYS)}")
    said = {key: str(entry.get(key) or "").strip() for key in NEXUS_REPOSITORY_KEYS}
    for key, value in said.items():
        if not value:
            raise ValueError(f"{at}: an entry of `repositories:` ({said['name'] or 'without a name'}) names no `{key}:`")
    if not _NEXUS_NAME.fullmatch(said["name"]):
        raise ValueError(f"{at}: {said['name']!r} is no name Nexus accepts for a repository: letters, digits, `-`, `_` "
                         f"and `.`, not starting with `_` or `.`")
    if said["format"] not in NEXUS_FORMATS:
        raise ValueError(f"{at}: the repository {said['name']} has the format {said['format']!r}, and the kernel does not "
                         f"know how to create it; it takes {', '.join(NEXUS_FORMATS)}")
    address = urllib.parse.urlsplit(said["upstream"])
    if address.scheme not in ("http", "https") or not address.hostname:
        raise ValueError(f"{at}: the `upstream:` of {said['name']} is no http address")
    if address.username is not None or address.password is not None:
        raise ValueError(f"{at}: the `upstream:` of {said['name']} carries a login. Everybody in the network may read what "
                         f"the server copies, so only public packages belong there")
    return NexusRepository(said["name"], said["format"], said["upstream"])


def _runner(block: Mapping, name: str, where: str) -> Runner:
    """The runner half, validated (si#781). Every refusal here is a diagnosis: each names a runner that
    could not have been registered anywhere."""
    repository = str(block.get("repository", "") or "").strip()
    if not repository:
        raise ValueError(
            f"{where}'s `runner:` declares no `repository:`, so nothing says where the runner registers. "
            f"It is `owner/name`, e.g. `repository: marcozwyssig/biz-cockpit`")
    owner, slash, repo = repository.partition("/")
    if not owner or (slash and not repo) or "/" in repo or ":" in repository \
            or any(c.isspace() for c in repository):
        raise ValueError(
            f"{where}'s `runner: repository:` is {repository!r}, which is not an owner/name pair. The "
            f"runner registers at https://github.com/<owner>/<name>, so write only that part, e.g. "
            f"`repository: marcozwyssig/biz-cockpit`")
    if not slash:
        # AN ORGANISATION ALONE WOULD HAVE WORKED - `config.sh --url https://github.com/<org>` registers an
        # organisation runner, given an organisation's token - so this is an expression rule and the census
        # bills it. It stands because that capability is unmeasured here and was not asked for (si#781
        # asks for a runner on the repository), and a key called `repository:` quietly meaning an
        # organisation is a second meaning nobody would read off the file.
        raise ValueError(
            f"{where}'s `runner: repository:` is {repository!r}, which names an owner and no repository. "
            f"The runner registers on one repository: write `{repository}/<name>`. An organisation-wide "
            f"runner is not something this half installs")
    if not _GITHUB_REPOSITORY.fullmatch(repository):
        # A DIAGNOSIS (si#815): GitHub takes letters, digits and `-` in an owner and adds `.` and `_` in a
        # repository's name, so a value outside that names no repository a runner could register on. It
        # is also what keeps the value a URL and nothing else on its way into the play and the way out
        # `tasks/carrier.py` prints (`gh api repos/<it>/...`).
        raise ValueError(
            f"{where}'s `runner: repository:` is {repository!r}, which GitHub would not accept as a "
            f"repository: an owner is letters, digits and `-`, a name adds `.` and `_`. Write the "
            f"repository exactly as its URL spells it")
    token_from = str(block.get("token_from", "") or "").strip()
    if not token_from:
        raise ValueError(
            f"{where}'s `runner:` declares no `token_from:`, so nothing says where the registration token "
            f"is read from. It is a PREFIX, not a value: `token_from: COCKPIT` means COCKPIT_RUNNER_TOKEN")
    # A runner always gets the play - it is refused above without a machine - so this always applies.
    _readable_prefix(token_from, "runner: token_from:", where)
    return Runner(repository=repository, labels=_labels(block.get("labels"), where) or (name,),
                  token_from=token_from)


def _name(name: str, where: str) -> None:
    """The name of a carrier the kernel makes, refused when Proxmox would refuse it as a hostname (si#820)
    - a DIAGNOSIS: the name IS the container's hostname, so no such carrier could be made.

    WHY A RULE AT ALL, and one place instead of quoting at three: the name reaches `inventory.ini`, a
    `bash -c` line in the Pulumi container and a path under `build/carrier/` unquoted. Measured 2026-11-21
    with the pinned images: Ansible read `c ansible_port=2222` as host `c` with a port set, and `haus[1:2]`
    as two hosts; pulumi's `bash -c` ran `;`-separated text in the name as commands. Proxmox's rule alone
    - letters, digits, `-`, dot-separated labels - keeps the name a name in all three places: Ansible's
    inventory and Pulumi's stack names took every name Proxmox took in the same measurement, and refused
    or misread only names Proxmox refuses.

    ONLY FOR A CARRIER WITH `proxmox:`. One with none reaches none of the three; its name is a label in a
    message, and any name works there.

    A NARROWER FORM WAS BUILT AND STRUCK (owner, 2026-11-21): lower-case letters, digits and `-` for every
    carrier. Proxmox, Pulumi and Ansible all took `Haus`, `HAUS` and `haus.lan`, so it refused names that
    would have worked and bought one form, not safety. What reopens it: a reader of the name that refuses
    or misreads a name Proxmox accepts - measured, not assumed.
    """
    if not _PROXMOX_HOSTNAME.fullmatch(name):
        raise ValueError(
            f"{where}: the name {name!r} is not a hostname Proxmox accepts, and a carrier's name is its "
            f"container's hostname. Proxmox takes letters, digits and `-`, in dot-separated parts that "
            f"neither start nor end with `-`; rename the carrier and the `carrier:` lines that point at it")


def _readable_prefix(prefix: str, key: str, where: str) -> None:
    """A credential prefix a play reads, refused when it carries whitespace (si#820) - a DIAGNOSIS.

    Measured with the pinned ansible image: docker forwarded `MY HAUS_PASSWORD` whole, and the play's
    `lookup('env', ...)` read nothing, because it splits its term on whitespace. The runner play then
    stopped on its empty token; the Portainer play wrote an empty admin password, behind a kernel check
    that had seen the variable set. `-` is NOT refused: `my-haus` was measured to reach the play whole.
    """
    if any(c.isspace() for c in prefix):
        suggestion = "_".join(prefix.split())
        raise ValueError(
            f"{where}'s `{key}` is {prefix!r}, and a prefix with whitespace in it is never read: the play "
            f"reads the variable it names with Ansible's `lookup('env', ...)`, which splits its term on "
            f"whitespace and reads nothing. Write it without the space, e.g. `{suggestion}`")


def _labels(declared: object, where: str) -> tuple[str, ...]:
    """The labels a runner names, as a tuple - a bare string is one label, and absent is none."""
    if declared is None:
        return ()
    if isinstance(declared, str):
        return (declared,) if declared.strip() else ()
    if isinstance(declared, (list, tuple)):
        wrong = [item for item in declared if not isinstance(item, str) or not item.strip()]
        if wrong:
            raise ValueError(f"{where}'s `runner: labels:` is a list of runner labels, and "
                             + ", ".join(repr(item) for item in wrong) + " is not a label")
        return tuple(item.strip() for item in declared)
    raise ValueError(f"{where}'s `runner: labels:` is a label or a list of labels, not "
                     f"{type(declared).__name__}")


def _positive(block: Mapping, key: str, default: int, where: str) -> int:
    """A size the manifest may state, refused when it is not a positive number.

    Zero is refused with the rest: a container with no cores and a container with a default number of
    cores are two different statements, and `int("0")` would quietly make the first mean the second.
    """
    raw = block.get(key, default)
    try:
        value = int(raw)
    except (TypeError, ValueError):
        raise ValueError(f"{where}'s `proxmox: {key}:` must be a number, got {raw!r}") from None
    if value <= 0:
        raise ValueError(f"{where}'s `proxmox: {key}:` must be greater than zero, got {value}")
    return value


def _insecure(block: Mapping, half: str, where: str) -> bool:
    """`insecure:` on either half, refused when it is not a real boolean.

    ONE function for both halves because the refusal is the interesting part and it must read the same on
    each: every non-empty string is truthy, so `insecure: "no"` would turn verification OFF while saying
    the opposite. It is the one value in this section that is refused rather than read leniently.
    """
    value = block.get("insecure", False)
    if not isinstance(value, bool):
        raise ValueError(
            f"{where}'s `{half}: insecure:` must be true or false, got {value!r} - it turns TLS "
            f"verification OFF, so it is the one value here that may not be guessed from a string")
    return value


def _proxmox(block: Mapping, node: str, kind: str, where: str) -> Proxmox:
    """The whole Proxmox block, validated - built HERE rather than splatted from a mapping, because a
    `**dict[str, object]` hands mypy nothing and the type gate said so on the first run.

    Every one of these is CONFIGURATION - where the API is, which datastore, how big - and every one of
    them has a default, because the only field the provider itself requires is the node. A carrier
    states what it wants differently and stays silent about the rest.
    """
    insecure = _insecure(block, "proxmox", where)
    ca_file = str(block.get("ca_file") or "").strip()
    if insecure and ca_file:
        raise ValueError(f"{where}'s `proxmox:` declares `insecure: true` and a `ca_file:`. With the first nobody checks "
                         f"Proxmox's certificate, so the second is never asked; strike `insecure:`")
    # NO RULE THAT THE PREFIX BE UPPER CASE, and it was written and then struck rather than never
    # considered. CLAUDE.md's first question is whether it forbids something a product might
    # legitimately want: a lower-case environment variable is perfectly legal on every platform this
    # kernel runs on, so a manifest saying `token_from: proxmox` and exporting `proxmox_API_TOKEN`
    # would have WORKED. That makes it an expression rule, and an expression rule with no measured
    # cause is what si#53 struck `check_every_task_is_used` for. Convention is documented on the site
    # instead, where it costs nobody a refusal.
    token_from = str(block.get("token_from", "")).strip()
    return Proxmox(
        node=node,
        kind=kind,
        endpoint=str(block.get("endpoint", "")).strip(),
        token_from=token_from,
        insecure=insecure,
        template=str(block.get("template", "")).strip(),
        storage=str(block.get("storage", "")).strip(),
        cores=_positive(block, "cores", DEFAULT_CORES, where),
        memory=_positive(block, "memory", DEFAULT_MEMORY_MB, where),
        disk=_positive(block, "disk", DEFAULT_DISK_GB, where),
        ssh_key=str(block.get("ssh_key", "")).strip(),
        ca_file=ca_file,
        firewall=_firewall(block["firewall"], f"{where}'s `proxmox: firewall:`") if "firewall" in block else None,
    )


def _firewall(raw: object, at: str) -> tuple[tuple[int, str], ...]:
    """Who gets in, as one port and one network each (si#1409): Proxmox takes no IPv4 beside IPv6 in one rule, and no more
    than 15 ports."""
    if not isinstance(raw, (list, tuple)) or not all(isinstance(rule, Mapping) for rule in raw):
        raise ValueError(f"{at} must be a list of rules such as `{{ ports: [80, 443], from: 192.0.2.0/24 }}`, got {raw!r}. "
                         f"Leave it out and the kernel leaves the firewall alone")
    opened: dict[tuple[int, str], None] = {}
    for rule in raw:
        unknown = sorted(str(key) for key in rule if key not in FIREWALL_KEYS)
        if unknown:
            raise ValueError(f"{at}: a rule does not take {', '.join(unknown)}, it takes {', '.join(FIREWALL_KEYS)}. Every "
                             f"rule is for TCP and lets in; everything else stays out")
        ports, sources = rule.get("ports"), rule.get("from")
        # "80" is what firn writes for `ports = 80, 443` in a model
        if not isinstance(ports, (list, tuple)) or not ports or not all(
                str(port).isdecimal() and 1 <= int(str(port)) <= 65535 for port in ports):
            raise ValueError(f"{at}: `ports:` must be a list of numbers from 1 to 65535, got {ports!r}")
        if not sources:
            raise ValueError(f"{at}: the rule for {', '.join(map(str, ports))} names no `from:`, so nothing says who may "
                             f"in. `from: 0.0.0.0/0` is everybody")
        for source in sources if isinstance(sources, (list, tuple)) else [sources]:
            try:
                network = ipaddress.ip_network(str(source))
            except ValueError as error:
                raise ValueError(f"{at}: {source!r} is no network ({error}); write it as `192.0.2.0/24`, or `192.0.2.7` "
                                 f"for one machine") from None
            if "%" in str(source):
                raise ValueError(f"{at}: {source!r} is no network Proxmox knows: what follows the `%` is an interface of one "
                                 f"machine")
            one = network.num_addresses == 1
            opened.update({(int(str(port)), str(network.network_address if one else network)): None for port in ports})
    return tuple(opened)


def declared(data: Mapping[str, object], source: str = "manifest") -> dict[str, Carrier]:
    """Every carrier the document declares, validated.

    An ABSENT section is not a refusal and returns nothing: a product that deploys nowhere yet has no
    carrier to describe, and this section only becomes required the moment an environment points at one.
    That check belongs to `environments`, which is the half that knows whether anybody pointed.
    """
    section = data.get(SECTION)
    if section is None:
        return {}
    if not isinstance(section, Mapping):
        raise ValueError(f"{source}: the '{SECTION}' section must be a mapping of name -> carrier, "
                         f"not {type(section).__name__}")
    return {str(name): _carrier(str(name), spec, f"{source}: '{SECTION}.{name}'")
            for name, spec in section.items()}
