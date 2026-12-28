"""Named, isolated deployment environments: the matrix under a product manifest's `cd:` (`environments:`
and `default:`, si#344) parsed into a validated Registry.

parse is pure (no I/O). The product supplies the set of valid backend names (each product knows its own
backends, e.g. a local lab vs a cloud provider) and owns the stateful registry lookup + the
active-environment gate on top of these types.
"""
from __future__ import annotations

import functools
import ipaddress
import os
import re
from typing import Iterable, Mapping, NamedTuple, TypeVar

from simplon.manifest.layout import validate_relative_dir
from simplon.model import carrierspec

_B = TypeVar("_B")


#: What a `repository:` block accepts, and - as in `carrierspec` - everything else is REFUSED rather than
#: ignored. The reason is the same one and it is not tidiness: this block is where somebody reaches for a
#: `password:` when the clone needs one, and a parser that skipped what it did not recognise would let
#: that sit in a committed file. `credential_from:` is the field that is there instead, and it names a
#: PREFIX.
REPOSITORY_KEYS = ("url", "ref", "compose", "credential_from")

#: What a repository that states neither means. `main` is the branch; `docker-compose.yml` in the root is
#: where Portainer itself looks when a stack names no file, so a product that puts it there says nothing.
DEFAULT_REF = "main"
DEFAULT_COMPOSE = "docker-compose.yml"


class Repository(NamedTuple):
    """Where the compose document is pulled from - by Portainer itself, not by the orchestrator.

    WHY THIS IS A BLOCK AND NOT THE ONE STRING IT WAS. si#5's vocabulary slice wrote `repository:` as a
    bare URL and left the file path implied, because Portainer defaults it. The first real consumer broke
    that: biz-cockpit's compose document lives at `deploy/provision/docker-compose.yml`, and a string
    cannot say so. `ref:` joins it for the same reason one level along - a product that deploys from a
    release branch has nowhere else to write it. The form was widened before the vocabulary was ever
    released, so no manifest had to be migrated; what it costs is that the simple case now writes `url:`.

    `credential_from` is the PREFIX the clone credential is read from - `GIT` means `GIT_USER` and
    `GIT_PASSWORD`, `credentials.py`'s convention unchanged - and it is EMPTY by default, because a public
    repository needs none. It is sent with every deployment. Portainer keeps the one a stack was created
    with; a redeploy stores none (measured in si#1337, accepted by the owner on 2026-12-23).
    """

    url: str
    ref: str = DEFAULT_REF
    compose: str = DEFAULT_COMPOSE
    credential_from: str = ""


#: What one `directories:` entry accepts. An unknown key is REFUSED rather than ignored, for a reason of its
#: own and not the no-secret one: a misspelt `mod:` would leave the mode unchecked and the check would then
#: report the directory as fine - "not checked" read as "fine", one key away.
DIRECTORY_KEYS = ("path", "owner", "mode")


class Directory(NamedTuple):
    """A host directory a stack binds, as the carrier has to hold it before the stack starts (si#782).

    WHY IT EXISTS: Docker creates a missing bind source itself, AS ROOT, and a service running as uid 1000
    then dies with "unable to open database file" - a sentence that points at none of this (biz-cockpit
    #273, measured on a Linux host). `deploy carrier` creates what is declared here; `deploy up` checks it
    on the carrier before the stack is touched.

    `gid` and `mode` are None when the manifest does not state them, and None means NOT CHECKED AND NOT
    SET - `chown 1000 path` leaves the group alone too. They are not filled with a default, because a
    default would be a statement the manifest never made and the check would then refuse on it.
    """

    path: str
    uid: "int | None" = None
    gid: "int | None" = None
    mode: "int | None" = None

    def owner(self) -> str:
        """The owner as the manifest wrote it, `uid` or `uid:gid`."""
        return "" if self.uid is None else str(self.uid) + ("" if self.gid is None else f":{self.gid}")


#: What an environment's `proxy:` accepts (si#1338).
PROXY_KEYS = ("host", "port", "https", "https_port", "networks", "paths", "login")
LOGIN_KEYS = ("path", "open", "headers", "may_be_off")
_HEADER = re.compile(r"[A-Za-z0-9]+(-[A-Za-z0-9]+)*")

#: One path of a name (si#1408): plain segments, so that it means the same to the proxy and to what stands behind it.
_PATH = re.compile(r"(/(?!\.{1,2}(/|$))[A-Za-z0-9._~-]+)+")

_HOST_LABEL = r"[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?"
_HOST = re.compile(rf"{_HOST_LABEL}(\.{_HOST_LABEL})*")


class Login(NamedTuple):
    """Who may pass a name (si#1408): the proxy asks `path` of the environment before each request, except below `open`.
    `headers` are those of its answer that tell the product who is asking. `may_be_off` says that the product may let everybody
    in by a setting of its own, which is refused otherwise."""

    path: str
    open: tuple[str, ...] = ()
    headers: tuple[str, ...] = ()
    may_be_off: bool = False


class Proxy(NamedTuple):
    """The name an environment is reached under on its carrier (si#1338), instead of a port of its own.

    `port` is where the stack listens on the carrier's 127.0.0.1. `https` says that the product speaks HTTPS there with a
    certificate of its own: the proxy passes it through by the name and does not open it. `certified` (si#1408) says that the
    proxy speaks HTTPS with a certificate it gets itself, and the product plain HTTP. `networks` empty means every client. `paths` are the parts of
    the name that lead to another port than `port`, each with everything below it."""

    host: str
    port: int
    https: bool = False
    networks: tuple[str, ...] = ()
    certified: bool = False
    paths: tuple[tuple[str, int], ...] = ()
    login: "Login | None" = None


class Environment(NamedTuple):
    """One named environment.

    `required` and `optional` are the environment variables whose values are handed to the deployment, and
    both names say what they ENFORCE rather than what they contain (the consuming product asked for that,
    biz-cockpit#263: "nennt sie nach dem, was sie erzwingt"). A name in `required` must have a non-empty
    value when the deployment runs; a name in `optional` travels when it has one and is simply absent when
    it does not. A name in neither does not reach the deployment at all, so what a reader sees in these two
    lists is exactly what goes over.

    IT WAS ONE LIST FIRST, AND THE SECOND ONE IS NOT SYMMETRY - it is a case that one list could not say,
    and the case is worth recording because the first form looked complete. The same consumer writes
    `${SMALLINVOICE_CLIENT_SECRET:-}` in its compose document, where EMPTY MEANS "not connected": the
    integration is deliberately optional (their ADR 0020, their ticket #201), the composition root then
    does not wire the port, and the route answers 409 with a reason rather than inventing a stub. With one
    list there was no honest place for that variable. In `required` it makes the product uninstallable
    without a Smallinvoice account - undoing the ticket that made the integration optional. Out of the
    lists it never reaches the stack, so the integration is not optional but impossible. "Travels" and
    "may not be empty" are two statements, and one list was quietly making them one.

    `carrier`, `stack` and `repository` arrived with si#5 and all three DEFAULT TO EMPTY, which is what
    keeps the six products that declare none of them working unchanged. They are the chain: what this
    environment is realised on, what the deployment is called there, and where the compose document is
    pulled from - by Portainer itself, which is the owner decision of 2026-09-05 and the reason the
    repository is named here rather than resolved by the orchestrator.
    """

    name: str
    backend: str
    description: str
    carrier: str = ""
    stack: str = ""
    repository: "Repository | None" = None
    required: tuple[str, ...] = ()
    optional: tuple[str, ...] = ()
    #: WHAT THIS ENVIRONMENT RECEIVES, as a version selector the deploy command already understands:
    #: `latest` for the newest published version, or a literal tag for one that is pinned. Empty means
    #: the environment says nothing and whoever runs `deploy up` names the version, which is every
    #: manifest written before this key existed.
    #:
    #: WHY IT IS HERE AND NOT IN THE FLOW. The environment is the thing that has an opinion: a staging
    #: instance wants whatever was published last and a production one wants the tag somebody chose, and
    #: that is true however the deployment is triggered. The flow says in which ORDER environments are
    #: reached and which of them a person has to release; it does not say what they get, because then two
    #: places would and they would disagree.
    #:
    #: AND IT IS WHAT MAKES A GENERATED PIPELINE SAFE TO RENDER. A version that comes from the manifest is
    #: a literal the kernel writes into the run line. A version that came from a workflow input would be
    #: `${{ inputs.version }}` interpolated into a shell command in a job holding deployment credentials,
    #: which is the classic Actions injection - and the kernel would be the one writing it.
    deploys: str = ""
    #: si#883: the estate a derived run line names for this environment (`--estate`), "" when it names none;
    #: `adapters.estates.ci_estate` checks it against `cd: estates: paths:`. Read here so the derived key list
    #: (`environment_keys`, si#880) takes it.
    estate: str = ""
    #: THE HOST DIRECTORIES THIS ENVIRONMENT'S STACK BINDS (si#782), on the environment and not on the
    #: carrier. A bind mount belongs to the stack, and the stack is the environment's: biz-cockpit's `test`
    #: and `prod` share ONE carrier and are separated by their data trees, so a list on the carrier would
    #: make `deploy up` for prod refuse over test's tree. `deploy carrier` reads every environment that
    #: points at the carrier, so the carrier still gets the whole of it.
    directories: "tuple[Directory, ...]" = ()
    #: THE NAMES OF `required:`/`optional:` WHOSE VALUES ARE SECRET (si#833), so the kernel redacts them
    #: wherever it would print them and refuses to put them on a command line. A sibling list rather than a
    #: flag on each entry, so the two lists keep the one shape their readers know. Every other name in them
    #: is plain: a port or a flag registered as secret would turn `80` or `1` into `***` in every log line.
    #: The names a kernel READER derives (the carrier's token, the clone credential's password) need no
    #: entry: the reader already knows which half of a pair is the secret (`portainer.variable_roles`).
    secret: tuple[str, ...] = ()
    #: THE ONE CONTAINER THE KERNEL'S `docker` BACKEND RUNS (si#880), or None when the environment declares
    #: none. Read by any backend that wants it; the kernel's `docker` refuses to deploy without it.
    container: "Container | None" = None
    #: THE DEV SERVERS this environment runs from the source tree (si#881), the one place a server set is
    #: declared (decision F6: `deploy:dev-servers` only selects names from it), kept as written:
    #: `simplon.tasks.devservers.parse_servers` is its one reader, and it sits above this layer and refuses a
    #: malformed one. None when the environment declares none.
    servers: object = None
    #: THE NAME THIS ENVIRONMENT IS REACHED UNDER on a carrier with a shared proxy (si#1338), or None.
    proxy: "Proxy | None" = None
    #: THE COMPOSE FILE THE KERNEL SENDS ITSELF (si#1149), below the product root: the alternative to `repository:`,
    #: which Portainer clones. "" when the environment names none.
    compose: str = ""


class Registry(NamedTuple):
    environments: dict[str, "Environment"]
    default: str


def _repository(raw: object, where: str) -> "Repository | None":
    """The `repository:` block of one environment, or None when it declares none.

    ABSENT IS NOT EMPTY, which is why this answers None rather than a `Repository("")`: an environment
    that names no repository and one that names a repository with no URL are two different mistakes, and
    the second has to be told apart from the first or the refusal blames the wrong line.
    """
    if raw is None:
        return None
    if not isinstance(raw, Mapping):
        raise ValueError(
            f"{where}: `repository:` must be a mapping with a `url:`, not {type(raw).__name__}. It says "
            f"where PORTAINER pulls the compose document from, and `compose:` says which file in there")
    unknown = sorted(str(k) for k in raw if str(k) not in REPOSITORY_KEYS)
    if unknown:
        raise ValueError(
            f"{where}: `repository:` does not take {', '.join(unknown)} - it takes "
            f"{', '.join(REPOSITORY_KEYS)}. A credential does not belong in a manifest at all: name the "
            f"environment-variable prefix with `credential_from:` and keep the secret out of the file")
    url = str(raw.get("url", "")).strip()
    if not url:
        raise ValueError(
            f"{where}: `repository:` declares no `url:`, so nothing says where the compose document is "
            f"pulled from")
    return Repository(
        url=url,
        ref=str(raw.get("ref", "") or DEFAULT_REF).strip(),
        compose=str(raw.get("compose", "") or DEFAULT_COMPOSE).strip(),
        credential_from=str(raw.get("credential_from", "")).strip(),
    )


def _compose(raw: object, where: str) -> str:
    """The `compose:` of one environment (si#1149), or "" when it declares none."""
    if raw is None:
        return ""
    if not isinstance(raw, str):
        raise ValueError(f"{where}: `compose:` is {raw!r}; it is the path of the compose file below the product root")
    return validate_relative_dir(raw, f"{where}: `compose:`", "give the path of the compose file below the product root",
                                 inside="the product root")


#: The one variable name the KERNEL owns in a deployment's environment. A manifest may not also claim it:
#: the resolved version and an operator's exported value are two answers to one question, and whichever
#: won would make `--version` mean something different depending on a variable nobody printed.
#:
#: Spelled here rather than imported from `simplon.adapters.portainer`, which is the reader of it - this module is
#: the leaf that every backend's vocabulary goes through, and importing a backend into it would turn the
#: seam around.
KERNEL_VARIABLE = "SIMPLON_VERSION"

#: The backend tags the KERNEL ships an implementation for (`tasks.deploy.drivable_backends`), spelled here
#: for the same reason as `KERNEL_VARIABLE`: the adapters answer to these constants, this leaf imports none
#: of them. Every other tag is a backend the product registers, and the loader treats it as one (si#877).
PORTAINER = "portainer"
DEVCONTAINER = "devcontainer"
#: The third, since si#880: one container of the product's own image, on this machine (`tasks.dockercontainer`).
#: NOT `local` (decision F7, 2026-12-08): `local` means "the local tree and data" to `Provider.is_local` and
#: the dev-servers guard, and a product that dropped its own `local` registration would silently get a
#: `docker run` under that name.
DOCKER = "docker"
#: The fourth, since si#881: the product's dev servers from the source tree, in the foreground
#: (`tasks.devservers.DevServersBackend`), driven by the environment's `servers:`.
DEV_SERVERS = "dev-servers"
KERNEL_BACKENDS = (PORTAINER, DEVCONTAINER, DOCKER, DEV_SERVERS)
#: The kernel's backends that hand a `required:`/`optional:` value to a stack and to nothing else, so on them
#: a declaration with no `stack:` is inert (si#877). `docker` is not one: it passes the values to its
#: container by name, and that container is the deployment they are given to (si#880).
STACK_ONLY_BACKENDS = (PORTAINER, DEVCONTAINER)

#: What a `container:` block accepts, refused otherwise for the reason `DIRECTORY_KEYS` gives: a misspelt
#: `volume:` would start the container without its data and report it healthy.
CONTAINER_KEYS = ("name", "ports", "volumes", "health_budget_s")

_CONTAINER_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]+")


class Container(NamedTuple):
    """The one container the kernel's `docker` backend runs for an environment (si#880): `docker run -d --name
    <name> -p <port>... -v <volume>... <image>`, then the health gate for `health_budget_s` seconds.

    `ports` and `volumes` are passed to docker as written (`"5000:5000"`, `"cockpit-data:/data"`): docker
    owns their grammar, and a second reading here would be a second source for it. `health_budget_s` is None
    when the manifest leaves it out, and None is not 0 (which the gate reads as "disabled"): `deploy up` then
    takes the IMAGE's HEALTHCHECK floor, which the manifest layer cannot read (decided 2026-12-09). An
    explicit budget under that floor is refused before anything is started.
    """

    name: str
    ports: tuple[str, ...] = ()
    volumes: tuple[str, ...] = ()
    health_budget_s: "int | None" = None


def _docker_words(raw: Mapping, key: str, where: str) -> tuple[str, ...]:
    """`ports:` or `volumes:` of a `container:` block: a list of strings, each handed to docker unread."""
    value = raw.get(key)
    if value is None:
        return ()
    if isinstance(value, (str, Mapping)) or not isinstance(value, (list, tuple)):
        raise ValueError(
            f"{where}: `container: {key}:` must be a list of strings, not {type(value).__name__}")
    words = []
    for entry in value:
        if not isinstance(entry, str):
            raise ValueError(
                f"{where}: `container: {key}:` entry {entry!r} must be quoted, e.g. \"22:22\". "
                f"Unquoted, YAML reads `22:22` as the number 1342 before the kernel sees it")
        if not entry.strip():
            raise ValueError(f"{where}: `container: {key}:` has an empty entry")
        words.append(entry.strip())
    return tuple(words)


def _container(raw: object, where: str) -> "Container | None":
    """The `container:` block of one environment (si#880), or None when it declares none."""
    if raw is None:
        return None
    if not isinstance(raw, Mapping):
        raise ValueError(
            f"{where}: `container:` must be a mapping with a `name:`, not {type(raw).__name__}")
    unknown = sorted(str(k) for k in raw if str(k) not in CONTAINER_KEYS)
    if unknown:
        raise ValueError(
            f"{where}: `container:` does not take {', '.join(unknown)} - it takes "
            f"{', '.join(CONTAINER_KEYS)}. A key that was ignored would start the container without what "
            f"it meant, and the health gate would still report it ready")
    name = str(raw.get("name") or "").strip()
    if not _CONTAINER_NAME.fullmatch(name):
        raise ValueError(
            f"{where}: `container: name:` is {name or '(nothing)'!r}; it names the container `deploy up` "
            f"starts and `deploy down` removes, so it is a docker container name: letters, digits, `_`, "
            f"`.` and `-`, starting with a letter or digit, at least two characters")
    budget = raw.get("health_budget_s")
    if budget is not None and (isinstance(budget, bool) or not isinstance(budget, int) or budget <= 0):
        raise ValueError(
            f"{where}: `container: health_budget_s:` is {budget!r}; it is the seconds the health gate waits "
            f"for the container to report healthy, a whole number above 0 and at least the image's "
            f"HEALTHCHECK floor (start-period + retries x interval), which `deploy up` checks. Leave it out "
            f"and the floor is the budget")
    return Container(name=name, ports=_docker_words(raw, "ports", where),
                     volumes=_docker_words(raw, "volumes", where), health_budget_s=budget)


def _proxy(spec: Mapping, where: str) -> "Proxy | None":
    """The `proxy:` block of one environment (si#1338), or None when it declares none. An empty one is refused: it reads
    as a name somebody meant to write."""
    raw = spec.get("proxy")
    if "proxy" not in spec:
        return None
    if not isinstance(raw, Mapping):
        raise ValueError(f"{where}: `proxy:` must be a mapping with a `host:`, not {type(raw).__name__}")
    unknown = sorted(str(k) for k in raw if str(k) not in PROXY_KEYS)
    if unknown:
        raise ValueError(f"{where}: `proxy:` does not take {', '.join(unknown)} - it takes {', '.join(PROXY_KEYS)}")
    host = str(raw.get("host") or "").strip().lower()
    if not _HOST.fullmatch(host) or len(host) > 253 or host.replace(".", "").isdigit():
        raise ValueError(
            f"{where}: `proxy: host:` is {host or '(nothing)'!r}; it is the name the environment is reached under, as "
            f"DNS knows it: letters, digits, `-` and `.`, with no `http://`, no port and no address")
    ports = {key: raw[key] for key in ("port", "https_port") if raw.get(key) is not None}
    if len(ports) != 1:
        raise ValueError(
            f"{where}: `proxy:` takes exactly one of `port:` (the stack speaks HTTP there) and `https_port:` (it speaks "
            f"HTTPS with its own certificate), and it names {'both' if ports else 'neither'}. Port 80 of an "
            f"`https_port:` name is sent on to HTTPS by the proxy")
    (key, port), = ports.items()
    _published(port, f"{where}: `proxy: {key}:`")
    certified = raw.get("https", False)
    if not isinstance(certified, bool):
        raise ValueError(f"{where}: `proxy: https:` is {certified!r}; it is `true` when the proxy is to speak HTTPS with a "
                         f"certificate it gets itself, and left out otherwise")
    if certified and key == "https_port":
        raise ValueError(f"{where}: `proxy:` names `https: true` and `https_port:`. The first has the proxy hold the "
                         f"certificate, the second the product; write `port:` for the first, or strike `https:`")
    if certified and "." not in host:
        raise ValueError(f"{where}: `proxy: https: true` needs a public name, and nobody makes a certificate for {host!r}")
    inside = [one for one in ("paths", "login") if one in raw]
    if inside and key == "https_port":
        raise ValueError(f"{where}: `proxy:` names `{inside[0]}:` and `https_port:`. The proxy does not open what it passes on to "
                         f"an `https_port:`, so it sees no request there; write `port:`, with `https: true` for HTTPS")
    return Proxy(host=host, port=port, https=key == "https_port",
                 networks=_networks(raw["networks"], where) if "networks" in raw else (), certified=certified,
                 paths=_paths(raw["paths"], where) if "paths" in raw else (),
                 login=_login(raw["login"], f"{where}: `proxy: login:`") if "login" in raw else None)


def _login(raw: object, key: str) -> Login:
    """`proxy: login:` (si#1408). An empty one is refused: it reads as a login and would be none."""
    if not isinstance(raw, Mapping) or "path" not in raw:
        raise ValueError(f"{key} must be a mapping with a `path:`, the address of the environment that says whether a request may "
                         f"pass")
    unknown = sorted(str(one) for one in raw if one not in LOGIN_KEYS)
    if unknown:
        raise ValueError(f"{key} does not take {', '.join(unknown)} - it takes {', '.join(LOGIN_KEYS)}")
    lists = {one: raw.get(one, []) for one in ("open", "headers")}
    for one, value in lists.items():
        if not isinstance(value, list):
            raise ValueError(f"{key} `{one}:` must be a list, not {value!r}")
    for header in lists["headers"]:
        if not _HEADER.fullmatch(str(header)):
            raise ValueError(f"{key} `headers:` names {header!r}, which is no header such as `X-User`")
    if not isinstance(raw.get("may_be_off", False), bool):
        raise ValueError(f"{key} `may_be_off:` must be true or false, got {raw['may_be_off']!r}")
    return Login(_path(raw["path"], f"{key} `path:`"), tuple(_path(one, f"{key} `open:`") for one in lists["open"]),
                 tuple(str(header) for header in lists["headers"]), raw.get("may_be_off", False))


def _published(port: object, key: str) -> int:
    if isinstance(port, bool) or not isinstance(port, int) or not 1 <= port <= 65535:
        raise ValueError(f"{key} is {port!r}; it is the port the stack publishes on the carrier's 127.0.0.1, a number from 1 "
                         f"to 65535")
    return port


def _path(path: object, key: str) -> str:
    """One path of a name: it means itself and everything below it."""
    if not isinstance(path, str) or not _PATH.fullmatch(path):
        raise ValueError(f"{key} names {path!r}, which is no path such as `/api`: it starts with `/`, does not end with one, and "
                         f"holds letters, digits, `.`, `_`, `~` and `-`. It means itself and everything below it")
    return path


def _paths(raw: object, where: str) -> "tuple[tuple[str, int], ...]":
    """`proxy: paths:` (si#1408): the ports that parts of the name lead to."""
    if not isinstance(raw, Mapping) or not raw:
        raise ValueError(f"{where}: `proxy: paths:` must be a mapping such as `{{/api: 8082}}`, not {raw!r}. Leave it out when "
                         f"the whole name leads to `port:`")
    return tuple((_path(path, f"{where}: `proxy: paths:`"), _published(port, f"{where}: `proxy: paths: {path}:`"))
                 for path, port in raw.items())


def _networks(raw: object, where: str) -> tuple[str, ...]:
    """`proxy: networks:`: the networks a name may be reached from. Empty is refused: it could mean nobody or everybody."""
    if not isinstance(raw, (list, tuple)) or not raw:
        raise ValueError(
            f"{where}: `proxy: networks:` must be a list of networks such as `[10.0.0.0/24]`, not {raw!r}. Leave it out "
            f"to let every client in")
    for entry in raw:
        if "%" in str(entry):
            raise ValueError(f"{where}: `proxy: networks:` entry {entry!r} names an interface of one machine after the "
                             f"`%`, which the proxy cannot compare a client with; write the network alone")
        try:
            ipaddress.ip_network(str(entry))
        except ValueError as error:
            raise ValueError(f"{where}: `proxy: networks:` entry {entry!r} is no network ({error}); write it as "
                             f"`10.0.0.0/24`, or `10.0.0.7` for one machine") from None
    return tuple(str(ipaddress.ip_network(str(entry))) for entry in raw)


def _check_proxied(name: str, env: Environment, carrier: "carrierspec.Carrier | None",
                   others: "Iterable[Environment]") -> None:
    """Refuse a `proxy:` that nothing would register, and a name two environments of this manifest claim."""
    if env.proxy is None:
        return
    if env.backend in KERNEL_BACKENDS and env.backend != PORTAINER:
        raise ValueError(
            f"environment '{name}': declares `proxy:` and backend `{env.backend}`, and only the kernel's `{PORTAINER}` "
            f"backend registers a name, so nothing would. Strike `proxy:`")
    if carrier is None or not carrier.proxy:
        raise ValueError(
            f"environment '{name}': declares `proxy: host: {env.proxy.host}`, and "
            + (f"its carrier '{carrier.name}' has no proxy. Add `proxy: {{}}` to that carrier and run `deploy:carrier`"
               if carrier else "no `carrier:`, so there is no proxy to register it with"))
    for other in others:
        if other.proxy is not None and other.carrier == env.carrier and other.proxy.host == env.proxy.host:
            raise ValueError(
                f"environments '{other.name}' and '{name}' both claim the name {env.proxy.host} on carrier "
                f"'{env.carrier}'. A name leads to one environment")


def _names(raw: object, key: str, where: str) -> tuple[str, ...]:
    """One of the two variable lists, validated as NAMES and never as values.

    ONE FUNCTION FOR BOTH, because every rule below is about what a manifest may WRITE and none of them is
    about which list it was written in. The difference between the two lists is read at deployment time -
    one must have a value, the other may not - and duplicating four refusals to express it here would make
    the census grow by four rules that say the same thing twice.

    A manifest names variables here; it never holds one. That is the same guarantee `credential_from:` and
    `url_from:` give one line up, and it is why a value that looks like `NAME=value` is refused - somebody
    writing a value into this list is writing a secret into a committed file, and it must not be read as a
    variable name that happens to contain an equals sign.
    """
    if raw is None:
        return ()
    if isinstance(raw, str) or not isinstance(raw, (list, tuple)):
        raise ValueError(
            f"{where}: `{key}:` must be a list of variable NAMES, not {type(raw).__name__}. It says "
            f"which variables the deployment is given, and the values come from the environment the "
            f"deploy command runs in")
    names = []
    for entry in raw:
        name = str(entry).strip()
        if not name or "=" in name:
            raise ValueError(
                f"{where}: `{key}:` takes variable names, and {entry!r} is not one. A manifest names a "
                f"variable and never holds its value - the value is exported where the command runs")
        if name == KERNEL_VARIABLE:
            raise ValueError(
                f"{where}: `{key}:` may not name {KERNEL_VARIABLE} - the kernel sets it from the "
                f"version being deployed, and a second answer to that question would make `--version` "
                f"mean whatever happened to be exported")
        names.append(name)
    return tuple(names)


_OWNER = re.compile(r"(\d+)(?::(\d+))?")
_MODE = re.compile(r"[0-7]{3,4}")


def _quoted(entry: Mapping, key: str, where: str) -> "str | None":
    """`owner:` or `mode:` as the string the manifest wrote, or None when it wrote neither.

    A STRING, AND AN UNQUOTED NUMBER IS REFUSED, because YAML 1.1 - the loader every manifest goes through -
    has already changed it by the time it gets here, measured 2026-11-20 with the kernel's PyYAML:
    `mode: 0750` arrives as 488 and `mode: 750` as 750 (which as a mode is 0o1356), `owner: 33:33` arrives
    as 2013 and `owner: 1000:50` as 60050 - base-60 integers. `owner: 1000:1000` survives as a string only
    because 1000 is not a base-60 digit. Nothing on this side can tell 488 the mode from 488 the typo, and
    the check would then refuse a correct carrier, or Ansible set a wrong mode, on a number nobody wrote.
    """
    raw = entry.get(key)
    if raw is None:
        return None
    if not isinstance(raw, str):
        example = "1000:1000" if key == "owner" else "0750"
        raise ValueError(
            f"{where}: `{key}: {raw!r}` must be quoted, e.g. `{key}: \"{example}\"`. Unquoted, YAML "
            f"reads it as a number before the kernel sees it - `0750` as 488, `33:33` as 2013 - and the "
            f"value checked would not be the one written")
    return raw.strip()


_CARRIER_PATH = re.compile(r"/[A-Za-z0-9._/-]+")


def carrier_path(path: str, where: str) -> str:
    """`path` when it may stand on a carrier as a directory, or a refusal that says why not (si#782).

    A FUNCTION OF ITS OWN, AND PUBLIC, BECAUSE IT HAS A SECOND CALLER: a path written as `${VAR}` is
    resolved by `deploy up` from the deployment's values (si#809, `portainer.resolved_directories`) and
    the RESOLVED string passes this same rule - a value from the environment is no safer than one from
    the file. At load such a path is checked in shape only, by `directory_path`.

    WHY A STRICT SET: the path travels into Ansible on the carrier and into a shell line in the refusal's
    way out. Measured 2026-11-20 with the pinned ansible image: `/srv/app/{{ 7*7 }}` made the play create
    `/srv/app/49` - the path was a TEMPLATE, evaluated as root on the carrier. `..` is refused with it,
    because a path that climbs is not the directory it reads as.
    """
    if not path.startswith("/"):
        raise ValueError(
            f"{where}: a `directories:` entry names no absolute `path:` (got {path!r}). It is a "
            f"directory on the carrier, which is where a bind mount's source is resolved")
    if not _CARRIER_PATH.fullmatch(path) or ".." in path.split("/"):
        raise ValueError(
            f"{where}: `path: {path!r}` may only use letters, digits, `.`, `_`, `-` and `/`, with no `..` "
            f"segment. It reaches Ansible and a shell on the carrier, where anything else could be read "
            f"as code - `{{{{ ... }}}}` is a template there. Rename the directory to fit")
    return path


#: A value named in a `directories:` path (si#809): `${NAME}` and only that form. Resolved by `deploy up`
#: against the values the deployment sends, the way si#785 resolves a compose image reference.
_PATH_VARIABLE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")
_PATH_SHAPE = re.compile(r"[A-Za-z0-9._/-]+")


def path_variables(path: str) -> "tuple[str, ...]":
    """The names a `directories:` path takes its value from, in order and once each (si#809)."""
    return tuple(dict.fromkeys(_PATH_VARIABLE.findall(path)))


def directory_path(path: str, where: str, sent: "Iterable[str]") -> str:
    """A `directories:` path as the manifest may write it, literal or naming `${NAME}` (si#809).

    A LITERAL PATH goes through `carrier_path` and is decided here. A TEMPLATED ONE CAN ONLY BE DECIDED IN
    SHAPE HERE, because its value is not in the file: each `${NAME}` counts as one segment of the path set,
    the text around it must fit that set with no `..` segment, the path is absolute unless a variable
    stands first (its value then supplies the root), and every name is one the deployment sends. What the
    path IS - absolute, in the set, no `..` - is decided by `deploy up` on the RESOLVED string, through
    `carrier_path` again, before anything is asked of the carrier: a value from the environment is no
    safer than one from the file.

    NO `$NAME` AND NO `${NAME:-default}`, though compose reads both. A default is the defect `stack_values`
    refuses for `required:` - a missing value falling back to a directory nobody declared - and one form
    is one less thing to resolve differently on the two sides.
    """
    if "$" not in path:
        return carrier_path(path, where)
    shape = _PATH_VARIABLE.sub("x", path)
    if not _PATH_SHAPE.fullmatch(shape) or ".." in shape.split("/"):
        raise ValueError(
            f"{where}: `path: {path!r}` may only use letters, digits, `.`, `_`, `-` and `/`, with no `..` "
            f"segment, and name a value only as `${{NAME}}` - not `$NAME`, not `${{NAME:-default}}`, "
            f"because a default would put the directory where nobody declared it when the value is "
            f"missing. The rest reaches Ansible and a shell on the carrier, where `{{{{ ... }}}}` is a "
            f"template")
    if not path.startswith(("/", "${")):
        carrier_path(path, where)  # refuses it as not absolute, in the words a literal path gets
    sent = set(sent)
    unsent = [name for name in path_variables(path) if name not in sent]
    if unsent:
        raise ValueError(
            f"{where}: `path: {path}` takes its value from {', '.join(unsent)}, which the deployment "
            f"does not send - only the names in `required:` and `optional:` travel, and "
            f"{KERNEL_VARIABLE}. Add {'it' if len(unsent) == 1 else 'them'} to `required:`, or write the "
            f"path out")
    return path


def _directories(raw: object, where: str, sent: "Iterable[str]" = ()) -> "tuple[Directory, ...]":
    """The `directories:` list of one environment, validated (si#782). `sent` is what a `${NAME}` in a
    path may name: the environment's `required:` and `optional:` and the kernel's own variable (si#809)."""
    if raw is None:
        return ()
    if isinstance(raw, (str, Mapping)) or not isinstance(raw, (list, tuple)):
        raise ValueError(
            f"{where}: `directories:` must be a list of entries with a `path:` and optionally an `owner:` "
            f"and a `mode:`, not {type(raw).__name__}")
    found = []
    for entry in raw:
        if not isinstance(entry, Mapping):
            raise ValueError(
                f"{where}: every `directories:` entry is a mapping with a `path:`, and {entry!r} is not one")
        unknown = sorted(str(k) for k in entry if str(k) not in DIRECTORY_KEYS)
        if unknown:
            raise ValueError(
                f"{where}: a `directories:` entry does not take {', '.join(unknown)} - it takes "
                f"{', '.join(DIRECTORY_KEYS)}. A key that was ignored would leave what it meant unchecked, "
                f"and the directory would be reported as ready on a check that never ran")
        path = directory_path(str(entry.get("path") or "").strip(), where, sent)
        owner, mode = _quoted(entry, "owner", where), _quoted(entry, "mode", where)
        ids = _OWNER.fullmatch(owner) if owner is not None else None
        if owner is not None and ids is None:
            raise ValueError(
                f"{where}: `owner: {owner!r}` of {path} is not a uid or uid:gid. It is numeric because the "
                f"service in the container runs as a number, and a name would be resolved on the carrier, "
                f"whose /etc/passwd is not the container's")
        if mode is not None and not _MODE.fullmatch(mode):
            raise ValueError(
                f"{where}: `mode: {mode!r}` of {path} is not an octal mode such as \"0750\"")
        found.append(Directory(
            path=path.rstrip("/") or "/",
            uid=int(ids.group(1)) if ids else None,
            gid=int(ids.group(2)) if ids and ids.group(2) is not None else None,
            mode=int(mode, 8) if mode is not None else None))
    return tuple(found)


def matrix_section(document: Mapping) -> dict:
    """The environment matrix's two keys, read from `cd:` (si#344).

    `cd` is where whatever takes an environment stands, so the matrix it takes them from stands there too.
    ONE accessor for every reader - `parse_data`, completion, `tasks/env`, `tasks/carrier`, `labinstance` -
    because five readers each walking `document["cd"]` by hand would be five places to get one detail
    wrong.

    A top-level `default:`/`environments:` is NOT read: since the si#344 cut the loader refuses it by
    name (`treeform.check_no_pre_si344_form`), so a reader that fell back to it would be reading a key no
    loadable manifest carries.

    AN ENVIRONMENT WITH `sites:` STANDS HERE AS ITS SITES (si#1419): each is an environment `<environment>-<site>` with
    the environment's keys, and a key it states itself stands instead, as a whole. So no reader knows sites, and what a
    site is called in a record, a route or a workflow is what an environment of that name was always called.
    """
    cd = document.get("cd") if isinstance(document, Mapping) else None
    if not isinstance(cd, Mapping):
        return {"default": None, "environments": None}
    return {"default": cd.get("default"), "environments": _unfolded(cd.get("environments"))}


def _unfolded(declared):
    """The declared environments with each site in place of the environment that holds it; without one, `declared` itself."""
    held = _sites_of(declared)
    if not held:
        return declared
    unfolded: dict[object, object] = {}
    for name, spec in declared.items():
        if str(name) not in held:
            unfolded[name] = spec
            continue
        common = {key: value for key, value in spec.items() if key != "sites"}
        unfolded.update({full: {**common, **own} for full, own in held[str(name)].items()})
    return unfolded


def sites(document: Mapping) -> dict[str, dict[str, Mapping]]:
    """Per environment with `sites:` (si#1419) the full name of each site and the keys it states itself."""
    cd = document.get("cd") if isinstance(document, Mapping) else None
    return _sites_of(cd.get("environments")) if isinstance(cd, Mapping) else {}


def _sites_of(declared) -> dict[str, dict[str, Mapping]]:
    """`sites` of the declared environments. Refuses `sites:` that say nothing or two things."""
    if not isinstance(declared, Mapping):
        return {}
    names = {str(name) for name in declared}
    found: dict[str, dict[str, Mapping]] = {}
    for name, spec in declared.items():
        # `in`, not `get`: `environment_keys` records what is asked for, and a site would then take `sites` too
        if not isinstance(spec, Mapping) or "sites" not in spec:
            continue
        held = spec["sites"]
        if not isinstance(held, Mapping) or not held:
            raise ValueError(f"environment '{name}': `sites:` must be a mapping of at least one site, such as "
                             f"`sites: {{ a: {{ carrier: box }} }}`, not {held!r}. Strike it when there is none")
        for word in (name, *held):
            if not isinstance(word, str):
                raise ValueError(f"environment '{name}': the name {word!r} of a site or of the environment is no text (YAML reads a bare "
                                 f"`no`, `010` or `1.10` as another type); quote it")
        found[name] = {}
        for site, own in held.items():
            own = {} if own is None else own
            if not isinstance(own, Mapping):
                raise ValueError(f"environment '{name}': site '{site}' must be a mapping of the keys it states itself, not {own!r}")
            if "sites" in own:
                raise ValueError(f"environment '{name}': site '{site}' has `sites:` of its own, and a site has none")
            full = f"{name}-{site}"
            if full in names:
                raise ValueError(f"'{full}' is both site '{site}' of environment '{name}' and another environment or site. "
                                 f"Rename one of them")
            names.add(full)
            found[name][full] = own
    return found


def fell_away(document: Mapping) -> dict[str, tuple[str, ...]]:
    """Per site what protected it at its environment and no longer does, because a key it states replaces the whole
    value (si#1419): a value sent as a secret that is now a plain one, and the login before its name."""
    declared, unfolded = document["cd"]["environments"] if sites(document) else {}, matrix_section(document)["environments"]
    found: dict[str, tuple[str, ...]] = {}
    for environment, held in sites(document).items():
        common = declared[environment]
        for full in held:
            spec = unfolded[full]
            sent = _listed(spec, "required") + _listed(spec, "optional")
            plain = [one for one in _listed(common, "secret") if one in sent and one not in _listed(spec, "secret")]
            said = [f"no longer secret: {', '.join(plain)}"] if plain else []
            if _has_login(common) and spec.get("proxy") and not _has_login(spec):
                said.append(f"without the login of {environment}")
            if said:
                found[full] = tuple(said)
    return found


def _listed(spec: Mapping, key: str) -> list:
    """A list as written; what is none is refused where the environment is read, not here."""
    value = spec.get(key)
    return value if isinstance(value, list) else []


def _has_login(spec: Mapping) -> bool:
    proxy = spec.get("proxy")
    return isinstance(proxy, Mapping) and "login" in proxy


def one_of_its_sites(name: str, document: Mapping) -> str:
    """Why nothing runs in `name`, an environment with sites, or "" when it has none (si#1419)."""
    held = sites(document).get(name)
    return f"environment '{name}' has sites, and a command runs on one of them: {', '.join(held)}" if held else ""


def declared_backends(data: "Mapping[str, object]") -> tuple[str, ...]:
    """The backend tags this document's own matrix uses - the set it is already valid against.

    ONE COPY, and it took writing it twice in a day to notice. `workflowgen` needed it to parse a matrix
    while generating a rollout and `tasks.deploy` needed it to parse one before dispatching, and both
    grew their own `_declared_backends`. Two readings of "what backends does this document name" is the
    second source this repository hunts, in a function whose whole job is to avoid ruling twice on one
    thing.

    It also keeps the reading in the module the refusal census already accounts for: a caller that pulled
    `data["environments"]` apart itself would become a manifest reader in its own right, and si#61's
    guard says so out loud - which is exactly how this was found.
    """
    section = matrix_section(data)["environments"]
    declared: "Mapping[object, object]" = section if isinstance(section, Mapping) else {}
    names = {str(spec.get("backend", "")).strip()
             for spec in declared.values() if isinstance(spec, Mapping)}
    return tuple(sorted(n for n in names if n)) or (LOCAL,)


def _one_stack_each(envs: "Mapping[str, Environment]", carriers: "Mapping[str, carrierspec.Carrier]") -> None:
    """Refuse two environments that are one stack on one carrier (si#1419), sites or not. The second `deploy up` was
    refused before, by the record of the first (`tasks.deploy._refuse_anothers`), after somebody had started it.

    Only the kernel's Portainer deploys a stack and keeps that record. A product's own backend may keep them apart in its
    own way, and with `from_estate:` the manifest does not say which Portainer it is."""
    first: dict[tuple[str, str], str] = {}
    for name, env in envs.items():
        portainer = carriers[env.carrier].portainer if env.carrier else None
        if env.backend != PORTAINER or not env.stack or portainer is None or portainer.from_estate:
            continue
        other = first.setdefault((env.carrier, env.stack), name)
        if other != name:
            raise ValueError(
                f"environments '{other}' and '{name}' are both stack '{env.stack}' on carrier '{env.carrier}', and one stack is "
                f"one deployment: while one of them is up, the other cannot be deployed. Give one of them a `stack:` of its own")


def parse_data(data: Mapping[str, object],
               valid_backends: "Iterable[str] | None" = None) -> Registry:
    """Build the registry from an ALREADY-parsed mapping - the `cd: environments:` / `cd: default:` of a
    product's one manifest (simplon.manifest.context.manifest_data()), read through `matrix_section`. Validates
    that every backend is one of valid_backends and that `default` names a real environment, so a bad
    descriptor fails loudly here, not deep in a deployment.

    `valid_backends` DEFAULTS TO WHAT THE DOCUMENT ITSELF DECLARES (si#298), which validates nothing the
    load did not - and that is the point rather than a weakness. A caller that re-validates a matrix
    against a DIFFERENT set is how one file came to be valid to the product's own parser and invalid to
    the kernel at the same time, out of the same document, with nowhere to read the two against each
    other; a consumer measured that (si#294). A caller with a genuinely narrower set still passes one.
    """
    if valid_backends is None:
        valid_backends = declared_backends(data)
    valid = tuple(valid_backends)
    # The carriers are read FIRST so an environment pointing at one that is not declared is refused by
    # name rather than failing later with an empty lookup. `declared` returns nothing for an absent
    # section, which is why a product that names no carrier is unaffected by any of this.
    carriers = carrierspec.declared(data)
    carrier_names = set(carriers)
    envs: dict[str, Environment] = {}
    matrix = matrix_section(data)
    declared = matrix["environments"] or {}
    if not isinstance(declared, Mapping):
        raise ValueError("'cd: environments' must be a mapping of environment name -> descriptor")
    stated = {full: (name, own) for name, held in sites(data).items() for full, own in held.items()}
    for name, spec in declared.items():
        spec = spec if isinstance(spec, Mapping) else {}
        # the probe `environment_keys` runs is the one spec not held to the list it is deriving
        taken = () if isinstance(spec, _Reads) else environment_keys()
        unknown = [] if not taken else sorted(str(k) for k in spec if str(k) not in taken)
        if unknown:
            environment, own = stated.get(name, (name, {}))
            common = [key for key in unknown if key not in own]     # of the environment, where no site has to look for it
            where, wrong = (environment, common) if common else (name, unknown)
            raise ValueError(
                f"environment '{where}': does not take {', '.join(wrong)} - an environment takes "
                f"{', '.join(taken)}{', and `sites:`' if common else ''}. A key that was ignored would deploy without what it meant")
        backend = str(spec.get("backend", "")).strip()
        if backend not in valid:
            allowed = " or ".join(f"'{b}'" for b in valid)
            raise ValueError(f"environment '{name}': backend must be {allowed}, got '{backend}'")
        carrier = str(spec.get("carrier", "")).strip()
        if carrier and carrier not in carrier_names:
            known = ", ".join(sorted(carrier_names)) or "none"
            raise ValueError(
                f"environment '{name}': carrier '{carrier}' is not declared - the '{carrierspec.SECTION}' "
                f"section declares: {known}")
        stack = str(spec.get("stack", "")).strip()
        if stack and not carrier:
            raise ValueError(
                f"environment '{name}': declares `stack: {stack}` and no `carrier:`, so there is "
                f"nowhere for that stack to go")
        repository = _repository(spec.get("repository"), f"environment '{name}'")
        if repository and not stack:
            raise ValueError(
                f"environment '{name}': declares a `repository:` and no `stack:`, so nothing says what "
                f"the compose document pulled from it would be deployed as")
        compose = _compose(spec.get("compose"), f"environment '{name}'")
        if compose and repository:
            raise ValueError(
                f"environment '{name}': declares both `compose:` and `repository:`. With `compose:` the kernel sends "
                f"{compose} itself, with `repository:` Portainer clones the document; strike one of them")
        if compose and backend in KERNEL_BACKENDS and (backend != PORTAINER or not stack):
            raise ValueError(
                f"environment '{name}': declares `compose: {compose}` and "
                + (f"backend `{backend}`, and only the kernel's `{PORTAINER}` backend sends a compose file, so nothing "
                   f"would read it. Strike `compose:`" if backend != PORTAINER else
                   "no `stack:`, so nothing says what it would be deployed as"))
        required = _names(spec.get("required"), "required", f"environment '{name}'")
        optional = _names(spec.get("optional"), "optional", f"environment '{name}'")
        both = sorted(set(required) & set(optional))
        if both:
            raise ValueError(
                f"environment '{name}': {', '.join(both)} stand(s) in both `required:` and `optional:`, "
                f"which says a value must be there and may be absent. One of the two lists is the answer")
        secret = _names(spec.get("secret"), "secret", f"environment '{name}'")
        inert = [entry for entry in secret if entry not in (*required, *optional)]
        if inert:
            raise ValueError(
                f"environment '{name}': `secret:` names {', '.join(inert)}, which "
                f"{'is' if len(inert) == 1 else 'are'} in neither `required:` nor `optional:` - the "
                f"deployment never reads {'it' if len(inert) == 1 else 'them'}, so there is no value to "
                f"keep out of the output. Add {'it' if len(inert) == 1 else 'them'} to one of the two "
                f"lists, or strike {'it' if len(inert) == 1 else 'them'} from `secret:`")
        # ONLY A BACKEND THE KERNEL SHIPS THAT HANDS THEM TO A STACK (si#877). `portainer` hands a declared
        # value to nothing but a stack and `devcontainer` reads none at all, so there the values are inert.
        # A backend the PRODUCT registers is itself the deployment they are given to: it reads
        # `env.required`/`env.optional`, and `deploy:up` refuses a missing one and registers a `secret:` one
        # before calling it, as it does for Portainer. The kernel's `docker` (si#880) is the same: it passes
        # them to its container by name.
        if (required or optional) and not stack and backend in STACK_ONLY_BACKENDS:
            raise ValueError(
                f"environment '{name}': declares `required:`/`optional:` and no `stack:`, and the kernel's "
                f"`{backend}` backend hands such values to a stack only, so there is no deployment for "
                f"those values to be given to")
        # NO REFUSAL OF `deploys: local`, and it was written and then struck. It reads as obviously wrong
        # for a rollout - a pipeline handing a deployment the current code base it did not build - but
        # CLAUDE.md's first question is whether it forbids something a product might legitimately want,
        # and a product whose backend builds locally might mean exactly that. The case it IS wrong for
        # already refuses downstream, in `PortainerBackend.deploy`, with the reason in hand: "Portainer
        # clones, so there is nothing on this machine for it to deploy". A second refusal here would be
        # the same verdict with less context.
        deploys = str(spec.get("deploys", "")).strip()
        directories = _directories(spec.get("directories"), f"environment '{name}'",
                                   (*required, *optional, KERNEL_VARIABLE))
        if directories and not carrier:
            raise ValueError(
                f"environment '{name}': declares `directories:` and no `carrier:`, so there is no "
                f"machine for them to be created on or checked against")
        # `servers:` is what the kernel's `dev-servers` backend runs (si#881): without it that backend has
        # nothing to start, and on another backend the kernel ships nothing reads it. A backend the PRODUCT
        # registers is itself the reader, so there they are handed on, as `required:`/`optional:` are.
        servers = spec.get("servers")
        if backend == DEV_SERVERS and servers is None:
            raise ValueError(
                f"environment '{name}': backend `{DEV_SERVERS}` runs the `servers:` it declares, and it "
                f"declares none, so there is nothing to start. Declare them there: "
                f"`servers: {{ web: {{ argv: [...] }} }}`")
        if servers is not None and backend in KERNEL_BACKENDS and backend != DEV_SERVERS:
            raise ValueError(
                f"environment '{name}': declares `servers:` and backend `{backend}`, and only the kernel's "
                f"`{DEV_SERVERS}` backend runs servers, so nothing would start them. Use backend "
                f"`{DEV_SERVERS}`, or strike `servers:`")
        envs[str(name)] = Environment(str(name), backend, str(spec.get("description", "")),
                                      carrier=carrier, stack=stack, repository=repository,
                                      required=required, optional=optional, deploys=deploys,
                                      estate=str(spec.get("estate") or "").strip(),
                                      directories=directories, secret=secret,
                                      container=_container(spec.get("container"), f"environment '{name}'"),
                                      servers=servers, proxy=_proxy(spec, f"environment '{name}'"),
                                      compose=compose)
        _check_proxied(str(name), envs[str(name)], carriers.get(carrier),
                       [other for key, other in envs.items() if key != str(name)])
    if not envs:
        raise ValueError("'cd: environments' defines no environments")
    _one_stack_each(envs, carriers)
    default = str(matrix["default"] or "").strip()
    if default not in envs:
        if several := one_of_its_sites(default, data):
            raise ValueError(f"'cd: default': {several}")
        raise ValueError(f"'cd: default' is '{default}', which is not a defined environment")
    return Registry(envs, default)


# --- the provider every adopting product had scaffolded into its own package -------------------------

LOCAL = "local"


class _Reads(dict):
    """A spec that records every key a reader asks it for (`get` and `[]`), and nothing a loop over it sees."""

    def __init__(self, base: Mapping) -> None:
        super().__init__(base)
        self.read: dict[str, None] = {}

    def get(self, key, default=None):
        self.read[str(key)] = None
        return super().get(key, default)

    def __getitem__(self, key):
        self.read[str(key)] = None
        return super().__getitem__(key)


_PROBE = "probe"


@functools.cache
def environment_keys() -> tuple[str, ...]:
    """EVERY KEY AN ENVIRONMENT TAKES, derived from the one reader of an environment's spec (si#880, decision
    F8): `parse_data` is run over a spec that records what it asks for, and what it asks for is the list.

    An unknown key used to be dropped without a word, so a misspelt `requird:` deployed with nothing
    required. A list typed beside the reader would be a second source for what the reader reads, and the
    day a key is added to one and not the other, a key that works is refused or a key nobody reads is let
    through. Derived, a new key is taken the moment its reader reads it. The other readers of a raw spec
    (`declared_backends` and the ones outside this module) are held to this list by
    `test_environment_keys.py`. Measured 2026-12-08 over the ten reachable manifests: the keys in use are
    backend, description, carrier, stack, repository, required, optional and secret, all of them read here.
    """
    probe = _Reads({"backend": _PROBE})
    parse_data({"cd": {"environments": {_PROBE: probe}, "default": _PROBE}}, (_PROBE,))
    return tuple(probe.read)


def resolve_backend(env: Environment, backends: Mapping[str, _B]) -> _B:
    """The implementation registered for ``env``'s backend tag, or a `ValueError` naming the tag and the
    known ones. The body of `simplon.adapters.backend.resolve`, kept here, one layer down and generic over
    the instance type, so `Provider.is_local` can resolve without the manifest layer importing adapters."""
    try:
        return backends[env.backend]
    except KeyError:
        known = ", ".join(sorted(backends)) or "(none registered)"
        raise ValueError(
            f"environment '{env.name}': no backend registered for '{env.backend}' (known: {known})"
        ) from None


class Provider:
    """The stateful half of the environments seam, built from a product's three values instead of copied.

    `bootstrap.py` used to WRITE this out as ~90 lines of `orchestrator/environments.py` into every
    product, and three products then carried three copies of the same logic. They did not stay the same:
    the scaffold's `default()` reads the manifest only while its `current()` also reads the env var, so
    the two answer differently the moment the variable is set - and biz-cockpit had already had to repair
    that by hand (#88). A copy that has to be repaired per product is a kernel object with the serial
    numbers filed off.

    What actually differs between products is three values: the env var the active environment rides in,
    the backend names that product implements, and how its shim spells a command. Everything else -
    reading the matrix out of the manifest, the precedence, the gate - is the same everywhere.

    Satisfies `simplon.cli.EnvironmentProvider` structurally, exactly as the generated module did, so a
    product swaps `environments` for `environments.Provider(...)` and nothing downstream notices.
    """

    def __init__(self, env_var: str, *, shim: str, valid_backends: "Iterable[str] | None" = None,
                 local: str = LOCAL, fallback: str = "dev",
                 backends: "Mapping[str, object] | None" = None) -> None:
        """``backends`` is the product's registry (tag -> `simplon.adapters.backend.Backend` instance), for a
        product that has one (netctl#735). Given, its keys ARE the valid backends unless ``valid_backends``
        says otherwise - a new backend is one registry entry, not a second list to keep in step - and
        `is_local` asks which instance an environment resolves to instead of comparing tags."""
        self.ENV_VAR = env_var
        self.LOCAL = local
        self._backends = dict(backends) if backends is not None else None
        if valid_backends is None:
            valid_backends = tuple(self._backends) if self._backends is not None else (LOCAL,)
        self._valid = tuple(valid_backends)
        self._shim = shim
        self._fallback = fallback

    def registry(self) -> Registry:
        """The environment matrix out of the product's ONE manifest.

        A manifest with no `environments:` section falls back to a single local environment rather than
        raising: a product that has not reached deployment yet still has to be able to run its CLI."""
        from simplon.manifest import context  # local: context imports the manifest layer, this module is a leaf

        data = context.current().manifest_data()
        if not matrix_section(data)["environments"]:
            name = self._fallback
            return Registry({name: Environment(name, self.LOCAL, "Local development environment.")}, name)
        return parse_data(data, self._valid)

    def names(self) -> list[str]:
        return list(self.registry().environments)

    def default(self) -> str:
        """The environment a command targets when no env token was given: the exported ENV_VAR when it
        names a known environment, else the manifest's `default:`.

        ONE precedence, and `current()` reads it too - which is the divergence this class removes.
        `simplon.cli.main` consumes a leading env token only when that token names no GROUP, so an
        environment whose name is also a group name (netctl and biz-cockpit both have some) can only be
        reached through the variable. If `default()` ignored it, the CLI would select one environment
        while the commands acted on another.

        This is only the provider's half. The precedence of a run (the env token, `DELIVERY_ENVIRONMENT`
        and this variable, and the refusal when they cannot be told apart) is decided in one place,
        `simplon.cli.resolve_environment` (si#1037), which calls this last.
        """
        registry = self.registry()
        wanted = os.environ.get(self.ENV_VAR, "").strip()
        return wanted if wanted in registry.environments else registry.default

    def get(self, name: str) -> "Environment | None":
        return self.registry().environments.get(name)

    def current(self) -> Environment:
        """The active environment - `default()` resolved against the matrix."""
        return self.registry().environments[self.default()]

    def is_local(self, name: str | None = None) -> bool:
        """Whether environment ``name`` (the active one when omitted) is realised by the local backend.

        With a backend registry the answer is which INSTANCE the environment resolves to, through
        `resolve_backend` (what `simplon.adapters.backend.resolve` runs) - so a backend the matrix allows
        but nobody implements is refused there rather than answered "not local", which would send a caller
        down a remote path that does not exist. Without one (the kernel's own callers have none) the backend tag decides."""
        env = self.get(name) if name else self.current()
        if env is None:
            return False
        if self._backends is None:
            return env.backend == self.LOCAL
        return resolve_backend(env, self._backends) is self._backends.get(self.LOCAL)

    def require_backend(self, backend: str = "", name: str | None = None) -> None:
        """Gate a deployment command on the active environment's backend, so a target whose backend the
        product has not implemented dies clean instead of mis-running the local path.

        STILL HERE AND STILL THE PRODUCT'S TO CALL: a body that only works against one backend says so.
        The CLI drives no backend gate any more (si#298) - it used to call this with `LOCAL` for every
        environment, then briefly asked a drivability question instead, and the measurement ended both:
        five of eight products have only their OWN commands in an env-first group, so a gate there ruled
        on bodies the kernel does not dispatch. What the kernel dispatches, it checks in `tasks.deploy`.

        ``name`` selects the environment explicitly, the shape `is_local` has: a product's own CLI gate
        runs BEFORE `cli.main` publishes ENV_VAR (netctl#1912), so it knows the target from argv and must
        not write the variable early to ask about it. Omitted, the active environment applies. A name the
        matrix does not carry dies naming the known ones: passing it would report "nothing to check" as
        "checked and fine".
        """
        from simplon.kernel import log  # local: keeps this module importable by anything, log imports nothing

        wanted = backend or self.LOCAL
        if name:
            registry = self.registry()
            if name not in registry.environments:
                log.die(f"environment '{name}' is not in the matrix (known: {', '.join(registry.environments)})")
            env = registry.environments[name]
        else:
            env = self.current()
        if env.backend != wanted:
            log.die(f"environment '{env.name}' needs backend '{wanted}', has '{env.backend}'")

    def command_hint(self, env: str, command: str) -> str:
        """How to reach `command` for environment `env` ON THE CLI, in the form that actually dispatches.

        The group/environment token collision is invisible until an error message hands an operator a
        line that silently targets something else: with a `test` GROUP present, `<shim> test deploy down`
        runs the group, not the test instance. Read off the live manifest taxonomy, so a renamed group
        cannot leave a stale instruction behind in a runbook."""
        from simplon.manifest import context

        if env in context.current().manifest().taxonomy().groups:
            return f"{self.ENV_VAR}={env} {self._shim} {command}"
        return f"{self._shim} {env} {command}"


def bound_command(task: str, env: str) -> str:
    """The command line that reaches `task` for `env` in this product, or "" when no command binds it."""
    from simplon.manifest import context
    from simplon.model.command import TaskCommand

    for group, members in context.current().manifest().commands.items():
        for name, spec in members.items():
            if isinstance(spec, TaskCommand) and spec.task == task:
                provider = Provider(context.ENVIRONMENT_ENV, shim=context.launcher(context.current().name))
                return provider.command_hint(env, f"{group.replace('.', ' ')} {name}")
    return ""
