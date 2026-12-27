"""One proxy per carrier: environments are reached under names instead of ports (si#1338).

`deploy:carrier` puts the stack `simplon-proxy` on a carrier that declares `proxy:`. An environment that declares
`proxy: host:` is registered there by `deploy:up` and struck by `deploy:down`. Everything goes through Portainer's
Docker API, so a carrier the kernel made and a Portainer somebody else built are served the same way.

ON THE HOST'S NETWORK, measured 2026-12-26: a proxy on a bridge cannot reach a port published on 127.0.0.1, and that is
where an environment with a name listens, so that nobody reaches it past the allowed networks.

ONE FILE PER ENVIRONMENT in the proxy's volume. Its first line says who claims which name; the rest is Traefik's own
configuration, written as JSON, which is YAML too, so no manifest value is spliced into text. ONE BROKEN FILE STOPS EVERY
LATER CHANGE OF EVERY PRODUCT (measured), so the proxy is asked whether it took a change over.

CERTIFICATES (si#1408) come from Let's Encrypt for the names that ask for one, where the carrier's `proxy: certificates:` says who
serves their zone. A name without its certificate answers nobody over HTTPS and only the way to HTTPS over HTTP; `deploy:up` is red then
and says which step failed. How they are got stands in the first line of the stack's document, so that a product whose manifest
says only `proxy: {}` leaves it as it is, and one that wants a certificate is told when nobody set that up.

THE ROUTER'S NAME CARRIES A DIGEST OF ITS CONTENT: a router of that name is loaded only when this very content is.
"""
from __future__ import annotations

import base64
import hashlib
import io
import ipaddress
import itertools
import json
import re
import socket
import ssl
import tarfile
import time
import urllib.error
import urllib.parse
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any, Callable, Mapping, NamedTuple

import yaml

from simplon.adapters import pins, portainer
from simplon.kernel import log, secrets
from simplon.manifest import context
from simplon.manifest.environments import Login
from simplon.model.carrierspec import Certificates

if TYPE_CHECKING:
    from simplon.manifest.environments import Environment

#: The stack on the carrier, and the volume beside it that keeps the routes when the stack goes.
STACK = "simplon-proxy"
IMAGE = pins.image("traefik")
HTTP_PORT = 80
HTTPS_PORT = 443
#: Traefik's read-only API, on 127.0.0.1 alone: how the kernel asks from inside the container what is loaded.
API_PORT = 18079

ROUTES = "/routes"
_CLAIM = "# simplon: "
_LOOPBACK = "127.0.0.1"
#: How long the proxy may take to answer after its start, and to take a changed file over.
START_S = 60.0
LOAD_S = 20.0
_POLL_S = 1.0

#: Who makes the certificates, and its side for a trial, which has far higher limits and which no machine trusts. Each has a
#: file of its own, so that a trial's certificate is never taken for a real one.
AUTHORITY = "https://acme-v02.api.letsencrypt.org/directory"
STAGING_AUTHORITY = "https://acme-staging-v02.api.letsencrypt.org/directory"
CERTIFICATES = "/certificates"
#: How long a certificate may take, besides the wait the carrier declares.
CERTIFICATE_S = 600.0
#: Traefik gets a new one 30 days before the end, so with fewer than this left that has failed for a while.
RENEWED_DAYS = 14


class ProxyError(portainer.PortainerError):
    """What the proxy of a carrier could not do, in a sentence."""


class NoProxy(ProxyError):
    """The carrier has no proxy container."""


class Route(NamedTuple):
    """One environment's name on a carrier: who claims it, and where it leads."""

    host: str
    product: str
    environment: str
    stack: str
    port: int
    https: bool = False
    networks: tuple[str, ...] = ()
    certified: bool = False
    paths: tuple[tuple[str, int], ...] = ()
    login: "Login | None" = None

    @property
    def ports(self) -> tuple[int, ...]:
        """Every port the name leads to, the one without a path first."""
        return tuple(dict.fromkeys((self.port, *(port for _, port in self.paths))))

    def leads(self, path: str) -> int:
        """The port a path leads to: the longest declared one that is it or lies above it."""
        return max(((len(one), port) for one, port in self.paths if _under(path, one)), default=(0, self.port))[1]

    @property
    def owner(self) -> str:
        return f"{self.product} {self.environment}"

    @property
    def file(self) -> str:
        """The file of this product's environment, whatever name it claims: a new name replaces the old one."""
        return _of_owner(self.product, self.environment) + ".yml"

    @property
    def router(self) -> str:
        """Unique to this content, so "loaded" cannot mean an older route of the same environment."""
        content = json.dumps([self._asdict(), HTTP_PORT, HTTPS_PORT], sort_keys=True)
        return f"{_of_owner(self.product, self.environment)}-{hashlib.sha256(content.encode()).hexdigest()[:10]}"

    @property
    def url(self) -> str:
        return f"{'https' if self.https or self.certified else 'http'}://{self.host}"

    def said(self) -> str:
        allowed = ", ".join(self.networks) if self.networks else "every network"
        parts = "".join(f", {path} -> {port}" for path, port in self.paths)
        login = f", with the login at {self.login.path}" if self.login is not None else ""
        return f"{self.url} -> {_LOOPBACK}:{self.port}{parts}, from {allowed}{login}"


def _under(path: str, above: str) -> bool:
    return path == above or path.startswith(f"{above}/")


def _of_owner(product: str, environment: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", f"{product}-{environment}".lower()).strip("-")
    return f"{slug}-{hashlib.sha256(json.dumps([product, environment]).encode()).hexdigest()[:8]}"


def of(env: "Environment") -> "Route | None":
    """The route the manifest declares for `env`, or None when it names no host."""
    if env.proxy is None:
        return None
    return Route(env.proxy.host, context.current().name, env.name, env.stack, env.proxy.port, env.proxy.https,
                 env.proxy.networks, env.proxy.certified, env.proxy.paths, env.proxy.login)


# --- what is written ----------------------------------------------------------------------------------


def compose(certificates: "Certificates | None" = None) -> str:
    """The compose document of the proxy's stack. Its first line keeps how certificates are got; the token is a value of the
    stack, and stands here as a name."""
    more: list[str] = []
    if certificates is not None:
        acme = "--certificatesresolvers.public.acme"
        more = [f"{acme}.dnschallenge.provider={certificates.dns_provider}",
                f"{acme}.dnschallenge.propagation.delaybeforechecks={certificates.wait}",
                f"{acme}.dnschallenge.propagation.disablechecks=true",
                f"{acme}.caserver={STAGING_AUTHORITY if certificates.staging else AUTHORITY}",
                f"{acme}.storage={_kept(certificates)}"]
    said = f"{_CLAIM}{json.dumps(certificates._asdict())}\n" if certificates is not None else ""
    # Traefik ends a request that is not read after 60 s, so a big upload over a slow line would never arrive (measured)
    more += [f"--entrypoints.{one}.transport.respondingtimeouts.readtimeout=0" for one in ("web", "websecure")]
    return said + yaml.safe_dump({
        "services": {"proxy": {
            "image": IMAGE, "network_mode": "host", "restart": "unless-stopped",
            "command": [f"--entrypoints.web.address=:{HTTP_PORT}", f"--entrypoints.websecure.address=:{HTTPS_PORT}",
                        f"--entrypoints.traefik.address={_LOOPBACK}:{API_PORT}", "--api.insecure=true",
                        "--api.dashboard=false", f"--providers.file.directory={ROUTES}", "--providers.file.watch=true",
                        "--global.checknewversion=false", "--global.sendanonymoususage=false", "--log.nocolor=true",
                        *more],
            **({"environment": {name: f"${{{name}:?}}" for name in certificates.dns_variables}} if certificates else {}),
            "volumes": [f"routes:{ROUTES}", *([f"certificates:{CERTIFICATES}"] if certificates else [])]}},
        "volumes": {name: {"name": f"{STACK}-{name}"} for name in (
            "routes", *(["certificates"] if certificates else []))}}, sort_keys=False)


def _written(values: "Mapping[str, str]") -> dict[str, str]:
    """Values as Portainer needs them. Compose reads `$` in one as the start of a variable, and it arrives when it is doubled. A
    line break, a quote at the start or a `#` after a blank ends or changes the value, so that is refused (all measured)."""
    changed = [name for name, value in values.items() if re.search(r"""[\r\n]|(^|\s)#|^["']""", value)]
    if changed:
        raise ProxyError(f"the value of {', '.join(changed)} would not reach the proxy as it is: it starts with a quote, or has a "
                         f"line break or a ` #` in it. Nothing was changed")
    return {name: value.replace("$", "$$") for name, value in values.items()}


def _kept(certificates: Certificates) -> str:
    return f"{CERTIFICATES}/{'staging' if certificates.staging else 'public'}.json"


def arranged(proxy: portainer.PortainerTarget) -> "Certificates | None":
    """How the proxy on the carrier gets certificates, or None when it gets none."""
    first = (portainer.stack_text(proxy) or "").partition("\n")[0]
    if not first.startswith(_CLAIM):
        return None
    try:
        read = json.loads(first.removeprefix(_CLAIM))
        return Certificates(str(read["dns_provider"]), tuple(str(name) for name in read["dns_variables"]),
                            bool(read["staging"]), int(read["wait"]))
    except (ValueError, KeyError, TypeError) as error:
        raise ProxyError(f"the first line of stack {proxy.stack_name} does not say how its certificates are got ({error}); "
                         f"run `deploy:carrier` from the manifest that declares them") from error


def provider_values(certificates: Certificates) -> dict[str, str]:
    """What the DNS provider is told; asked before anything is made. They go to the carrier as values of the stack only."""
    values = {name: secrets.read(name).strip() for name in certificates.dns_variables}
    missing = [name for name, value in values.items() if not value]
    if missing:
        raise ProxyError(f"{', '.join(missing)} {'is' if len(missing) == 1 else 'are'} not set. The carrier's `proxy: "
                         f"certificates:` names what Traefik needs to write into the zone at {certificates.dns_provider}")
    return values


def rendered(route: Route) -> str:
    """The route's file: the claim, then Traefik's configuration.

    `https`: PASSED THROUGH BY ITS NAME (SNI) and never opened here: the certificate and the login stay the product's.
    `certified`: opened here, with a certificate the proxy got. `sniStrict` refuses the connection while there is none, where
    Traefik would show one of its own making. Plain HTTP on both is sent on to HTTPS."""
    name, limited = route.router, [f"{route.router}-networks"] if route.networks else []
    allow: dict[str, object] = {f"{name}-networks": {"ipAllowList": {"sourceRange": list(route.networks)}}} if route.networks else {}
    web: dict[str, object] = {"rule": f"Host(`{route.host}`)", "entryPoints": ["web"], "service": name}
    opened: dict[str, object] = dict(web)
    if route.certified:
        opened |= {"entryPoints": ["websecure"], "tls": {"certResolver": "public", "options": name}}
    parts = _parts(route, opened, limited)
    config: dict[str, object]
    allow |= _asked(route)
    away = {f"{name}-https": {"redirectScheme": {"scheme": "https", "port": str(HTTPS_PORT)}}}
    if route.https:
        secure: dict[str, object] = {"rule": f"HostSNI(`{route.host}`)", "entryPoints": ["websecure"], "service": name,
                                     "tls": {"passthrough": True}}
        config = {"tcp": {"routers": {name: {**secure, **_middlewares(limited)}}, **_declared(allow),
                          "services": {name: {"loadBalancer": {"servers": [
                              {"address": f"{_LOOPBACK}:{route.port}"}]}}}},
                  "http": {"routers": {name: {**web, "service": "noop@internal",
                                              **_middlewares([*limited, f"{name}-https"])}},
                           **_declared({**allow, **away})}}
    elif route.certified:
        config = {"http": {"routers": {
            **parts, f"{name}-web": {**web, "service": "noop@internal", **_middlewares([*limited, f"{name}-https"])}},
            **_declared({**allow, **away}), "services": _services(route)},
                  "tls": {"options": {name: {"sniStrict": True, "minVersion": "VersionTLS12"}}}}
    else:
        config = {"http": {"routers": parts, **_declared(allow), "services": _services(route)}}
    return f"{_CLAIM}{json.dumps(route._asdict())}\n{json.dumps(config, indent=2)}\n"


def _parts(route: Route, opened: "Mapping[str, object]", limited: "list[str]") -> dict[str, object]:
    """The routers of a name the proxy opens: one for the whole of it, one for each path, and one for each path without a login.

    THE LONGEST PATH WINS by its priority; Traefik's own order goes by the length of the whole rule. A path without a login lies
    just above the same path with one, and `_PLAIN` keeps from it what the product could read as another path."""
    clean = [f"{route.router}-clean"] if route.login is not None else []
    asked = [f"{route.router}-cleanasked", f"{route.router}-login"] if route.login is not None else []
    free = route.login.open if route.login is not None else ()
    parts = [(path, False) for path, _ in route.paths]
    parts += [(path, True) for path in {*free, *(path for path, _ in route.paths if any(_under(path, one) for one in free))}]
    found: dict[str, object] = {route.router: {**opened, "priority": 1, **_middlewares([*limited, *asked])}}
    for number, (path, unasked) in enumerate(sorted(parts), start=1):
        found[f"{route.router}-{number}"] = {
            **opened, "rule": f"{opened['rule']} && {_below(path)}{_PLAIN if unasked else ''}",
            "service": _service(route, route.leads(path)), "priority": 2 * len(path) + unasked,
            **_middlewares([*limited, *(clean if unasked else asked)])}
    return found


#: A path that can mean another one to the product than to the proxy is not without a login: one with `;`, a backslash, a sign
#: outside of ASCII, or what still stands there with `%` after Traefik has decoded the plain ones. A blank is a plain one.
_PLAIN = r" && !PathRegexp(`[%;\\]|[^ -~]`)"

#: What tells a product behind a login who is asking, or which path was meant. Traefik hands these on as the caller wrote them.
IDENTITY = ("X-Forwarded-User", "X-Forwarded-Email", "X-Forwarded-Groups", "X-Forwarded-Preferred-Username",
            "X-Forwarded-Access-Token", "X-Forwarded-Ssl", "Forwarded", "X-Original-Url", "X-Rewrite-Url")
#: What the login itself needs from the caller; Traefik takes it out after the question when the login sets it (measured).
_LOGINS_OWN = ("authorization", "cookie")


def _asked(route: Route) -> dict[str, object]:
    """What asks for the login, and what takes the headers it sets from the caller's request.

    The address gets the request as a GET with its headers but those of `IDENTITY`, and the method, name and path in
    `X-Forwarded-*`, set by the proxy. Only 2xx
    passes; any other answer goes to the caller as it is, and an address that does not answer means that nobody passes.
    `preserveLocationHeader`: Traefik would send the caller to 127.0.0.1 with a relative `Location` (measured)."""
    login = route.login
    if login is None:
        return {}
    found: dict[str, object] = {f"{route.router}-login": {"forwardAuth": {
        "address": f"http://{_LOOPBACK}:{route.leads(login.path)}{login.path}", "preserveLocationHeader": True,
        **({"authResponseHeaders": list(login.headers)} if login.headers else {})}}}
    # to many a server `X_User` is `X-User`, so both go, whichever of the hyphens is one
    names = sorted({"".join(parts) for header in (*IDENTITY, *login.headers) for parts in itertools.product(
        *(("-", "_") if letter == "-" else (letter,) for letter in header))})
    for kind, taken in (("clean", names), ("cleanasked", [name for name in names if name.lower() not in _LOGINS_OWN])):
        found[f"{route.router}-{kind}"] = {"headers": {"customRequestHeaders": {name: "" for name in taken}}}
    return found


def _below(path: str) -> str:
    """The rule for a path and everything below it: `/api` is not `/apis`."""
    return f"(Path(`{path}`) || PathPrefix(`{path}/`))"


def _service(route: Route, port: int) -> str:
    return route.router if port == route.port else f"{route.router}-{port}"


def _services(route: Route) -> dict[str, object]:
    return {_service(route, port): {"loadBalancer": {"servers": [{"url": f"http://{_LOOPBACK}:{port}"}]}}
            for port in route.ports}


def _shut(route: Route) -> str:
    """The route's file while nobody may pass: the claim, and a name that leads nowhere. It asks for no certificate."""
    name = f"{route.router}-shut"
    config = {"http": {
        "routers": {f"{name}-{entry}": {
            "rule": f"Host(`{route.host}`)", "entryPoints": [entry], "service": "noop@internal", "middlewares": [name],
            **({"tls": {"options": name}} if entry == "websecure" else {})} for entry in ("web", "websecure")},
        "middlewares": {name: {"ipAllowList": {"sourceRange": ["255.255.255.255/32"]}}}},
        "tls": {"options": {name: {"sniStrict": True, "minVersion": "VersionTLS12"}}}}
    return f"{_CLAIM}{json.dumps({**route._asdict(), 'shut': True})}\n{json.dumps(config, indent=2)}\n"


def _is_shut(text: str) -> bool:
    first = text.partition("\n")[0]
    return claimed(text) is not None and json.loads(first.removeprefix(_CLAIM)).get("shut") is True


def _merged(text: str, other: str) -> str:
    """The first file with the routes of the second beside its own."""
    first, _, rest = text.partition("\n")
    config = json.loads(rest)
    for kind, part in json.loads(other.partition("\n")[2]).items():
        for section, entries in part.items():
            config.setdefault(kind, {}).setdefault(section, {}).update(entries)
    return f"{first}\n{json.dumps(config, indent=2)}\n"


def _narrower(route: Route, there: Route) -> bool:
    """Whether somebody who may use the standing route may not use this one."""
    if not route.networks:
        return False
    declared: list[Any] = [ipaddress.ip_network(one) for one in route.networks]
    allowed = {version: list(ipaddress.collapse_addresses(one for one in declared if one.version == version))
               for version in (4, 6)}
    standing: list[Any] = [ipaddress.ip_network(one) for one in there.networks or ("0.0.0.0/0", "::/0")]
    return any(not any(one.subnet_of(wide) for wide in allowed[one.version]) for one in standing)


def _stricter(route: Route, there: Route) -> bool:
    return (route.login is not None and route.login != there.login) or _narrower(route, there)


def _middlewares(names: "list[str]") -> dict[str, object]:
    return {"middlewares": names} if names else {}


def _declared(middlewares: "Mapping[str, object]") -> dict[str, object]:
    return {"middlewares": middlewares} if middlewares else {}


def claimed(text: str) -> "Route | None":
    """Who claims which name in a route file, or None for a file the kernel did not write."""
    first = text.partition("\n")[0]
    if not first.startswith(_CLAIM):
        return None
    try:
        read = json.loads(first.removeprefix(_CLAIM))
        return Route(str(read["host"]), str(read["product"]), str(read["environment"]), str(read["stack"]),
                     int(read["port"]), bool(read["https"]), tuple(str(n) for n in read["networks"]),
                     bool(read.get("certified", False)),  # a kernel before 0.95.0 wrote none, nor what follows
                     tuple((str(path), int(port)) for path, port in read.get("paths", ())),
                     _read_login(read["login"]) if read.get("login") else None)
    except (ValueError, KeyError, TypeError, IndexError):
        return None


def _read_login(read: "list[Any]") -> Login:
    path, free, headers, may_be_off = read
    return Login(str(path), tuple(map(str, free)), tuple(map(str, headers)), bool(may_be_off))


def conflict(files: "Mapping[str, str]", route: Route) -> str:
    """What another file holds of this route, with the way out, or "".

    THE PORT AS WELL AS THE NAME: a route whose stack is gone leads to whatever listens on its port next, under the old
    name and past the new one's networks."""
    for file, text in sorted(files.items()):
        if file == route.file:
            continue
        claim, by_hand = claimed(text), f"remove {file} from the volume {STACK}-routes"
        if claim is not None and claim.host == route.host:
            return (f"the name {route.host} belongs to {claim.owner} (stack {claim.stack}) on this carrier. Take another "
                    f"`proxy: host:`, or free it with that environment's `deploy:down`; if that environment no longer "
                    f"exists, {by_hand}")
        both = sorted(set(claim.ports) & set(route.ports)) if claim is not None else []
        if claim is not None and both:
            return (f"port {both[0]} is where the name {claim.host} of {claim.owner} (stack {claim.stack}) leads, so "
                    f"this environment would also answer under that name. Take another port, or free it with that "
                    f"environment's `deploy:down`; if that environment no longer exists, {by_hand}")
        if claim is None and (f"(`{route.host}`)" in text.lower()
                              or any(re.search(rf":{port}(?!\d)", text) for port in route.ports)):
            return (f"the file {ROUTES}/{file}, which simplon did not write, names {route.host} or port "
                    f"{', '.join(map(str, route.ports))}. Take "
                    f"another one, or {by_hand}")
    return ""


# --- the proxy on the carrier -------------------------------------------------------------------------


def _container(proxy: portainer.PortainerTarget) -> "tuple[str, str]":
    """(id, state) of the proxy's container."""
    filters = json.dumps({"label": [f"{portainer._PROJECT_LABEL}={proxy.stack_name}"]})
    listed = portainer._docker_json(proxy, "GET", "/containers/json?all=1&filters=" + urllib.parse.quote(filters))
    if not isinstance(listed, list):
        raise ProxyError(f"Docker on endpoint {proxy.endpoint_id} did not list the containers of {proxy.stack_name}")
    if not listed:
        raise NoProxy(f"there is no proxy on this carrier (stack {proxy.stack_name} on endpoint "
                      f"{proxy.endpoint_id}). `deploy:carrier` sets it up")
    return str(listed[0]["Id"]), str(listed[0].get("State") or "")


def _running(proxy: portainer.PortainerTarget) -> str:
    found, state = _container(proxy)
    if state != "running":
        raise ProxyError(f"the proxy of this carrier is not running (stack {proxy.stack_name}: {state or 'no state'}), "
                         f"so no name on it can be changed. Start the stack in Portainer, or run `deploy:carrier`")
    return found


def _inside(proxy: portainer.PortainerTarget, container: str, argv: "list[str]") -> "tuple[int, str]":
    """Run one command inside the proxy's container: its exit code and what it said."""
    try:
        return portainer.run_inside(proxy, container, argv)
    except portainer.PortainerError as error:
        raise ProxyError(f"the proxy could not be asked: {error}") from error


def files(proxy: portainer.PortainerTarget, container: str) -> dict[str, str]:
    """Every route file of the proxy, by name."""
    try:
        with portainer._docker(proxy, "GET", f"/containers/{container}/archive?path={ROUTES}") as answer:
            archive = tarfile.open(fileobj=io.BytesIO(answer.read()))
        found = {}
        for member in archive:
            data = archive.extractfile(member) if member.isfile() else None
            if data is not None and not member.name.endswith(_NEW):
                found[member.name.rsplit("/", 1)[-1]] = data.read().decode("utf-8", errors="replace")
        return found
    except (urllib.error.HTTPError, OSError, tarfile.TarError) as error:
        raise ProxyError(f"the names on this carrier could not be read: {portainer._said(error)}") from error


def _write(proxy: portainer.PortainerTarget, container: str, file: str, text: str) -> None:
    """Put a route file in place in one step: the proxy looks while it is written, and a half one serves nobody for a moment (measured).
    It does not read a file named `.new`."""
    try:
        portainer.write_inside(proxy, container, ROUTES, f"{file}{_NEW}", text)
    except portainer.PortainerError as error:
        raise ProxyError(f"the route could not be written: {error}") from error
    code, said = _inside(proxy, container, ["mv", "-f", f"{ROUTES}/{file}{_NEW}", f"{ROUTES}/{file}"])
    if code != 0:
        raise ProxyError(f"the route {file} could not be put in place: {said.strip() or f'mv exited {code}'}")


_NEW = ".new"


def _strike(proxy: portainer.PortainerTarget, container: str, file: str) -> None:
    code, said = _inside(proxy, container, ["rm", "-f", f"{ROUTES}/{file}"])
    if code != 0:
        raise ProxyError(f"the route {file} could not be removed: {said.strip() or f'rm exited {code}'}")


def _loaded(proxy: portainer.PortainerTarget, container: str, router: str, kind: str) -> bool:
    code, said = _inside(proxy, container, ["wget", "-q", "-O", "-",
                                            f"http://{_LOOPBACK}:{API_PORT}/api/{kind}/routers/{router}@file"])
    return code == 0 and '"status":"enabled"' in said.replace(" ", "")


def _serves(proxy: portainer.PortainerTarget, container: str, text: str) -> bool:
    """Whether the proxy has loaded every router of this route file."""
    named = [(name, kind) for kind, part in yaml.safe_load(text).items() for name in part.get("routers", {})]
    return bool(named) and all(_loaded(proxy, container, name, kind) for name, kind in named)


def _still(proxy: portainer.PortainerTarget, container: str, owner: str) -> "set[str]":
    """The routers of this environment that the proxy has loaded, whatever their content was."""
    found: set[str] = set()
    for kind in ("http", "tcp"):
        code, said = _inside(proxy, container, ["wget", "-q", "-O", "-", f"http://{_LOOPBACK}:{API_PORT}/api/{kind}/"
                                                                         f"routers?per_page=1000&search={owner}"])
        try:
            listed = json.loads(said) if code == 0 else None
        except ValueError:
            listed = None
        if not isinstance(listed, list):
            raise ProxyError(f"the proxy does not say which names it serves: {said.strip()[:200] or f'wget exited {code}'}")
        found |= {name for one in listed if (name := str(one.get("name")).partition("@")[0]).startswith(f"{owner}-")}
    return found


def _until(done: "Callable[[], bool]", seconds: float) -> bool:
    deadline = time.monotonic() + seconds
    while not done():
        if time.monotonic() >= deadline:
            return False
        time.sleep(_POLL_S)
    return True


def _errors(proxy: portainer.PortainerTarget, container: str) -> "list[str]":
    """What the proxy logged as an error, without the values its DNS provider is told."""
    there = arranged(proxy)
    said = portainer._container_log(proxy, container, there.dns_variables if there is not None else ())
    return [line for line in said.splitlines() if " ERR " in line]


def _complaint(proxy: portainer.PortainerTarget, container: str) -> str:
    """The last error the proxy logged, or that it logged none."""
    try:
        lines = _errors(proxy, container)
    except portainer.PortainerError as error:
        return f"its log could not be read ({error})"
    return f"it says: {lines[-1].split(' ERR ', 1)[1].strip()[:400]}" if lines else "it logged no error"


# --- what the commands do -----------------------------------------------------------------------------


def install(proxy: portainer.PortainerTarget, certificates: "Certificates | None" = None) -> str:
    """Put the proxy on the carrier, or bring it to this kernel's version. It is there when it ANSWERS.

    Without `certificates` a proxy that gets some goes on doing so: the names of other products rest on it.

    A port that is taken ends a new proxy: the stack is removed again, and the message names who holds the port."""
    new = portainer.find_stack(proxy) is None
    values = _written(provider_values(certificates)) if certificates is not None else {}
    if certificates is not None and not new:
        _agreed(proxy, certificates)
    if certificates is None and not new:
        certificates = arranged(proxy)
        if certificates is not None:
            held = portainer.stack_env(portainer.find_stack(proxy) or {})
            values = {name: held.get(name, "") for name in certificates.dns_variables}
            log.info(f"the proxy on this carrier gets certificates through {certificates.dns_provider}, which this manifest does "
                     f"not declare; that stays as it is")
    message = portainer.deploy(proxy, compose(certificates), values, pull=False)
    portainer._settled(proxy, portainer.find_stack(proxy), "brought up", timeout=portainer.SETTLE_TIMEOUT_S)
    container = ""

    def answers() -> bool:
        nonlocal container
        container, state = _container(proxy)
        if state != "running":
            return False
        try:
            return _inside(proxy, container, ["wget", "-q", "-O", "-", f"http://{_LOOPBACK}:{API_PORT}/api/version"])[0] == 0
        except portainer.PortainerError:  # it went down between the two questions
            return False

    if _until(answers, START_S):
        if certificates is not None:
            portainer.warn_of_readers(proxy, certificates.dns_variables)
        return message
    why = _complaint(proxy, container)
    taken = [port for port in (HTTP_PORT, HTTPS_PORT, API_PORT) if re.search(rf":{port}: bind: address already in use", why)]
    if taken:
        why = f"port {taken[0]} is taken: {_publisher(proxy, taken[0])}"
    if new:
        portainer.remove(proxy)
    raise ProxyError(f"the proxy did not start, {why}. "
                     f"{'It was removed again' if new else f'The stack {proxy.stack_name} was left as it is'}")


def _agreed(proxy: portainer.PortainerTarget, certificates: Certificates) -> None:
    """Refuse to change how certificates are got while names of other products rest on it."""
    there = arranged(proxy)
    if there is None or (there.dns_provider, set(there.dns_variables), there.staging) == (
            certificates.dns_provider, set(certificates.dns_variables), certificates.staging):
        return
    claims = [claim for text in files(proxy, _container(proxy)[0]).values() if (claim := claimed(text)) is not None]
    others = sorted(f"{one.host} of {one.owner}" for one in claims if one.certified and one.product != context.current().name)
    if others:
        raise ProxyError(
            f"nothing was changed: this manifest's `proxy: certificates:` is not what the proxy on this carrier has "
            f"({_shown(there)}), and {', '.join(others)} would lose its certificate. Write the same here, or leave "
            f"`certificates:` to one manifest and write `proxy: {{}}` in the others")


def _shown(certificates: Certificates) -> str:
    return (f"dns_provider: {certificates.dns_provider}, dns_variables: [{', '.join(certificates.dns_variables)}], staging: "
            f"{str(certificates.staging).lower()}")


def _publisher(proxy: portainer.PortainerTarget, port: int) -> str:
    listed = portainer._docker_json(proxy, "GET", "/containers/json")
    names = sorted({str((one.get("Names") or [one["Id"]])[0]).lstrip("/") for one in listed
                    if any(p.get("PublicPort") == port and p.get("Type") == "tcp" for p in one.get("Ports") or [])}
                   ) if isinstance(listed, list) else []
    return (f"container {', '.join(names)} publishes it" if names else
            "no container publishes it, so a program on the carrier itself or a container on its network holds it")


def check(proxy: portainer.PortainerTarget, route: Route) -> None:
    """Refuse before anything is changed: no proxy, one that does not run, or a name or port somebody else holds."""
    held = conflict(files(proxy, _running(proxy)), route)
    if held:
        raise ProxyError(f"nothing was deployed: {held}")
    if route.certified and arranged(proxy) is None:
        raise ProxyError(f"nothing was deployed: {route.host} is to have a certificate from the proxy, and the proxy on this "
                         f"carrier gets none. Give the carrier `proxy: certificates:` and run `deploy:carrier`")


def closed(stack: portainer.PortainerTarget, route: Route) -> None:
    """Refuse a route with a port that is open past the proxy, under whatever number, or that nothing listens on.

    Read from what Docker publishes. A container on the host's network publishes nothing and may listen anywhere, so it is
    named in a warning."""
    filters = json.dumps({"label": [f"{portainer._PROJECT_LABEL}={stack.stack_name}"], "status": ["running"]})
    listed = portainer._docker_json(stack, "GET", "/containers/json?filters=" + urllib.parse.quote(filters))
    if not isinstance(listed, list):
        raise ProxyError(f"Docker did not list the containers of stack {stack.stack_name}")
    ports = {(str(p.get("IP") or ""), int(p["PublicPort"])) for one in listed for p in one.get("Ports") or []
             if p.get("PublicPort") and p.get("Type") == "tcp"}
    for port in route.ports:
        _closed(stack, route.host, port, listed, ports)
    on_host = sorted(str((one.get("Names") or [one["Id"]])[0]).lstrip("/") for one in listed
                     if (one.get("HostConfig") or {}).get("NetworkMode") == "host")
    if on_host:
        log.warn(f"{', '.join(on_host)} of stack {stack.stack_name} is on the host's network, where Docker does not say "
                 f"what it listens on; whether it is open past the proxy was not checked")
    others = sorted({port for ip, port in ports if port not in route.ports and not _local(ip)})
    if others:
        log.warn(f"stack {stack.stack_name} also publishes {', '.join(map(str, others))} past the proxy")


def _closed(stack: portainer.PortainerTarget, host: str, port: int, listed: "list[dict[str, Any]]",
            ports: "set[tuple[str, int]]") -> None:
    outside = sorted({ip or "every address" for ip, at in ports if at == port and not _local(ip)})
    remedy = f"publish it as `{_LOOPBACK}:{port}:<container port>` in the compose document"
    if outside:
        raise ProxyError(f"port {port} of stack {stack.stack_name} is open on {', '.join(outside)}, so everybody "
                         f"reaches it past the proxy. The stack is up and {host} was not registered; {remedy}")
    if (_LOOPBACK, port) not in ports:
        raise ProxyError(f"no running container of stack {stack.stack_name} publishes {_LOOPBACK}:{port}, so "
                         f"{host} would lead nowhere and was not registered; {remedy}")
    again = sorted({int(p["PublicPort"]) for one in listed for inner in _behind(one, port)
                    for p in one.get("Ports") or [] if p.get("PublicPort") and p.get("Type") == "tcp"
                    and p.get("PrivatePort") == inner and not _local(str(p.get("IP") or ""))})
    if again:
        raise ProxyError(f"what {host} leads to is also published on port {', '.join(map(str, again))} for "
                         f"everybody, past the proxy. The stack is up and {host} was not registered; publish that "
                         f"container port on {_LOOPBACK} only")


def _behind(one: "Mapping[str, object]", port: int) -> "set[object]":
    """The container ports that this machine's own `port` leads to in this container."""
    ports = one.get("Ports")
    return {p.get("PrivatePort") for p in ports if p.get("PublicPort") == port and p.get("Type") == "tcp"
            } if isinstance(ports, list) else set()


def _local(ip: str) -> bool:
    return ip.startswith("127.") or ip == "::1"


def tighten(proxy: portainer.PortainerTarget, route: Route) -> bool:
    """Before the stack is touched: what stands under this environment's name may let in nobody the declared route would not.
    Whether that is so because of this deployment or one before it, so that a red one says what the name does now.

    A LOGIN THAT IS NEW OR ANOTHER ONE SHUTS THE NAME until `register`: the port it leads to changes hands meanwhile, and what
    stands there may know nothing of a login. Narrower `networks:` hold at once, on the route that stands."""
    container = _running(proxy)
    text = files(proxy, container).get(route.file)
    if text is None:
        return False
    if _is_shut(text):
        return True
    there = claimed(text)
    if route.login is not None and (there is None or there.login != route.login):
        _taken(proxy, container, route, _shut(route))
    elif there is None or _narrower(route, there):
        _taken(proxy, container, route, rendered((there or route)._replace(networks=route.networks)))
    else:
        return False
    return True


def _taken(proxy: portainer.PortainerTarget, container: str, route: Route, text: str) -> None:
    """Write a file for this environment and wait until the proxy serves what it says, and nothing it said before."""
    _write(proxy, container, route.file, text)
    owner = _of_owner(route.product, route.environment)
    routers = {name for part in json.loads(text.partition("\n")[2]).values() for name in part.get("routers", {})}
    if not _until(lambda: _still(proxy, container, owner) == routers and _serves(proxy, container, text), LOAD_S):
        raise ProxyError(f"the proxy did not take {route.host} over within {LOAD_S:.0f}s; {_complaint(proxy, container)}")


#: How long the login may take to answer once the stack is up.
LOGIN_S = 60.0
#: Asks 127.0.0.1 and prints the first line of the answer. Not `wget`, which would follow the login to wherever it sends; and the
#: line stays open until the answer is there, because some servers end their work when the caller has nothing more to say.
_FIRST_LINE = """trap '' PIPE; f=$(mktemp -u) && mkfifo "$f" || exit 9
nc -w 10 127.0.0.1 "$1" < "$f" > "$f.said" 2>/dev/null & p=$!
exec 3> "$f"; printf '%s\\r\\n' "$2" 'Connection: close' '' >&3 2>/dev/null; i=0
while kill -0 $p 2>/dev/null && ! grep -q . "$f.said" && [ $i -lt 50 ]; do sleep 0.2; i=$((i+1)); done
head -n 1 "$f.said"; kill $p 2>/dev/null; rm -f "$f" "$f.said"
"""


def _login_says(proxy: portainer.PortainerTarget, container: str, route: Route) -> int:
    """The status the login gives to a request of somebody who has not signed in, asked as the proxy asks; 0 for no answer."""
    assert route.login is not None
    scheme = "https" if route.certified else "http"
    asked = "\r\n".join((f"GET {route.login.path} HTTP/1.1", f"Host: {_LOOPBACK}:{route.leads(route.login.path)}",
                          "X-Forwarded-Method: GET", f"X-Forwarded-Proto: {scheme}", f"X-Forwarded-Host: {route.host}",
                          "X-Forwarded-Uri: /simplon-asks-the-login", f"X-Forwarded-For: {_LOOPBACK}"))
    _, said = _inside(proxy, container, ["sh", "-c", _FIRST_LINE, "sh", str(route.leads(route.login.path)), asked])
    status = re.match(r"HTTP/\d\S* (\d{3})", said)
    return int(status.group(1)) if status else 0


def _login_stands(route: Route, status: int) -> "tuple[str, bool]":
    """What is wrong with a login that gave this answer, or "", and whether nobody may pass because of it."""
    assert route.login is not None
    where = f"the login of {route.host} ({_LOOPBACK}:{route.leads(route.login.path)}{route.login.path})"
    if 200 <= status < 300:
        if route.login.may_be_off:
            return f"{where} is off: it says yes to somebody who has not signed in, so everybody passes", False
        return (f"{where} says yes to somebody who has not signed in. Either `login: path:` is not the address that decides (it "
                f"needs its place in `paths:` when it lives on another port), or the product's login is off; "
                f"`may_be_off: true` says that this is meant"), True
    if status == 0 or status >= 500:
        return f"{where} {f'answers {status}' if status else 'does not answer'}, so nobody passes", False
    if route.login.may_be_off:
        return f"{where} may be off (`may_be_off: true`), and then everybody passes; now it asks", False
    return "", False


def _ask_login(proxy: portainer.PortainerTarget, container: str, route: Route) -> None:
    """Ask the login once before the name is opened. One that says yes to everybody leaves the name shut."""
    status = 0

    def answered() -> bool:
        nonlocal status
        status = _login_says(proxy, container, route)
        return 0 < status < 500

    _until(answered, LOGIN_S)
    wrong, closed = _login_stands(route, status)
    if closed:
        _taken(proxy, container, route, _shut(route))
        raise ProxyError(f"{wrong}. {route.host} is shut, nobody passes")
    if wrong:
        log.warn(wrong)


def register(proxy: portainer.PortainerTarget, route: Route) -> None:
    """Write the route and wait until the proxy has taken it over."""
    container = _running(proxy)
    held = conflict(files(proxy, container), route)
    if held:
        raise ProxyError(f"{route.host} was not registered, because this changed while the deployment ran: {held}")
    if route.login is not None:
        _ask_login(proxy, container, route)
    text = rendered(route)
    former = files(proxy, container).get(route.file)
    if route.certified:
        without = certificate(proxy, container, route.host).days < 0
        if without and former is not None and f'"{route.router}"' in former:
            # Traefik asks for a certificate when a route is new, and this very one stands there without any
            _strike(proxy, container, route.file)
            _until(lambda: not _still(proxy, container, _of_owner(route.product, route.environment)), LOAD_S)
        if without and _stays(former, route):
            assert former is not None
            _renamed(proxy, container, route, text, former)
            return
    before = set(_errors(proxy, container)) if route.certified else set()
    _write(proxy, container, route.file, text)
    # two runs can both have found the name and the port free, so what stands there now decides
    held = conflict(files(proxy, container), route)
    if held:
        _strike(proxy, container, route.file)
        raise ProxyError(f"{route.host} was not registered, because this changed while the deployment ran: {held}")
    if not _until(lambda: _serves(proxy, container, text), LOAD_S):
        raise ProxyError(f"the proxy did not take {route.host} over within {LOAD_S:.0f}s; {_complaint(proxy, container)}")
    if route.certified:
        _secured(proxy, container, route, before)


def _stays(former: "str | None", route: Route) -> bool:
    """Whether the name that stands may go on while another one waits for its certificate: it lets in nobody the new one would
    not, and leads to no port but those that were just checked."""
    there = claimed(former or "")
    return (former is not None and there is not None and not _is_shut(former) and there.host != route.host
            and not _stricter(route, there) and set(there.ports) <= set(route.ports))


def _renamed(proxy: portainer.PortainerTarget, container: str, route: Route, text: str, former: str) -> None:
    """Another name for the environment: the old one serves until the new one has its certificate, and goes on when it gets none."""
    old = claimed(former)
    assert old is not None
    before = set(_errors(proxy, container))
    _taken(proxy, container, route, _merged(text, former))
    try:
        _secured(proxy, container, route, before)
    except ProxyError as error:
        _taken(proxy, container, old, former)
        raise ProxyError(f"{error}. The name before, {old.url}, goes on as it was") from error
    _taken(proxy, container, route, text)


class Certificate(NamedTuple):
    """The certificate the proxy holds for a name: when it ends, or None, and whether it is a trial's, which no machine trusts."""

    ends: "datetime | None"
    trial: bool = False

    @property
    def days(self) -> int:
        return (self.ends - datetime.now(timezone.utc)).days if self.ends is not None else -1

    @property
    def well(self) -> bool:
        return not self.trial and self.days >= RENEWED_DAYS

    def said(self) -> str:
        if self.ends is None:
            return "NO CERTIFICATE, so nobody is answered"
        return (f"certificate until {self.ends:%Y-%m-%d}"
                + ("" if self.days >= RENEWED_DAYS else f", only {max(self.days, 0)} days, so its renewal fails")
                + (", for a trial, no machine trusts it (`staging: true`)" if self.trial else ""))


def certificate(proxy: portainer.PortainerTarget, container: str, host: str) -> Certificate:
    """What the proxy keeps for `host`. ONLY THE CERTIFICATES LEAVE THE CONTAINER: the keys stand beside them in the same file, and
    `grep` leaves those lines where they are."""
    there = arranged(proxy)
    if there is None:
        return Certificate(None)
    code, said = _inside(proxy, container, ["grep", "-o", '"certificate": *"[^"]*"', _kept(there)])
    if code > 1 and "No such file" not in said:
        raise ProxyError(f"the certificates of the proxy could not be read: {said.strip()[:200] or f'grep exited {code}'}")
    ends = [end for kept in re.findall(r'"certificate": *"([^"]+)"', said) if (end := _ends(kept, host)) is not None]
    return Certificate(max(ends, default=None), there.staging)


def _ends(kept: str, host: str) -> "datetime | None":
    """When a kept certificate ends, if it is for `host`. The first one of the chain is the name's own; its names and its two
    dates are read where the format has them, because Python's own library reads none that a machine does not trust."""
    chain = base64.b64decode(kept).decode("ascii")
    der = ssl.PEM_cert_to_DER_cert(chain[:chain.index(_PEM_END) + len(_PEM_END)])
    dates = re.search(rb"\x30\x1e\x17\x0d\d{12}Z\x17\x0d(\d{12})Z", der)
    if dates is None or b"\x82" + bytes([len(host)]) + host.encode() not in der:
        return None
    return datetime.strptime(dates.group(1).decode(), "%y%m%d%H%M%S").replace(tzinfo=timezone.utc)


_PEM_END = "-----END CERTIFICATE-----"

#: What Traefik's error says and the step it means, the first that fits. The error itself is always shown beside it.
_STEPS = (
    ("unrecognized DNS provider", "Traefik knows no provider of that name (`dns_provider:`)"),
    ("credentials information are missing", "the provider needs other variables (`dns_variables:`)"),
    ("get directory at", "the certificate authority could not be reached"),
    ("failed to find zone", "the zone could not be read: the token, its right to read that zone, or the name"),
    ("presenting token", "the entry could not be written into the DNS zone: the token, its rights on that zone, or the zone"),
    ("cannot get ACME client", "the account with the certificate authority or the DNS provider could not be set up"),
    ("", "the certificate authority gave none; when it did not see the entry, a longer `wait:` helps"),
)


def _secured(proxy: portainer.PortainerTarget, container: str, route: Route, before: "set[str]") -> None:
    """Wait for the certificate of a route just written. Without one the route is struck again: nothing falls back to HTTP, and
    Traefik asks again only when a route is new."""
    there, why = arranged(proxy), ""

    def ended() -> bool:
        nonlocal why
        if certificate(proxy, container, route.host).days >= 0:
            return True
        failed = [line for line in _errors(proxy, container)
                  if line not in before and "acme" in line.lower() and f'"{route.host}"' in line]
        if failed:
            error = failed[-1].split(" ERR ", 1)[1].strip()
            why = f"{next(step for word, step in _STEPS if word in error)}. Traefik says: {error[:700]}"
        return bool(failed)

    if not ended():
        log.info(f"waiting for the certificate of {route.host}; this can take some minutes")
        if not _until(ended, CERTIFICATE_S + (there.wait if there is not None else 0)):
            why = f"nothing came within {CERTIFICATE_S:.0f} s; {_complaint(proxy, container)}"
    if why:
        _strike(proxy, container, route.file)
        owner = _of_owner(route.product, route.environment)
        if not _until(lambda: not _still(proxy, container, owner), LOAD_S):
            why += f". Its route is removed and the proxy has not let it go within {LOAD_S:.0f}s"
        raise ProxyError(f"there is no certificate for {route.host}, so the name leads nowhere: {why}")
    log.ok(f"{route.host}: {certificate(proxy, container, route.host).said()}")
    unknown = unknown_here(route.host)
    if unknown:
        log.warn(unknown)


def unknown_here(host: str) -> str:
    """What is wrong with a public name as this machine sees it, or ""."""
    try:
        socket.getaddrinfo(host, HTTPS_PORT)
    except OSError as error:
        return (f"this machine does not know the name {host} ({error}). It needs a DNS entry that leads to the carrier's address "
                f"in the network; some routers hide such an entry until the name is allowed there")
    return ""


def withdraw(proxy: portainer.PortainerTarget, product: str, environment: str) -> str:
    """Free the name of this environment, which it is when the proxy has let it go. The name, or "" when it had none;
    `NoProxy` when there is nobody to ask.

    Also asked when there is no file any more: a run before this one may have removed it from a proxy that did not look."""
    container, state = _container(proxy)
    owner = _of_owner(product, environment)
    text = files(proxy, container).get(f"{owner}.yml")
    if text is None and state != "running":
        return ""
    container = _running(proxy)
    if text is None and not _still(proxy, container, owner):
        return ""
    old = claimed(text or "")
    name = old.host if old is not None else f"the name of {product} {environment}"
    if text is not None:
        _strike(proxy, container, f"{owner}.yml")
    if not _until(lambda: not _still(proxy, container, owner), LOAD_S):
        raise ProxyError(f"the route of {name} is removed and the proxy still serves it after {LOAD_S:.0f}s; "
                         f"{_complaint(proxy, container)}")
    return name


def state(proxy: portainer.PortainerTarget, route: Route) -> str:
    """Whether the environment's name leads to it now, in a line."""
    return standing(proxy, route)[0]


def standing(proxy: portainer.PortainerTarget, route: Route) -> "tuple[str, bool]":
    """`state`, and whether that is well: the declared route is loaded, and a certificate it needs is there and good for a while."""
    try:
        container = _running(proxy)
        text = files(proxy, container).get(route.file)
        there = claimed(text or "")
        if text is None:
            return f"{route.url}: declared and not registered; `deploy:up` does that", False
        if there is not None and _is_shut(text):
            return (f"{there.url}: SHUT, nobody passes. A deployment that brings a login ended before the name was opened; "
                    f"`deploy:up` opens it when it is green"), False
        if there is not None and not _serves(proxy, container, text):
            return f"{there.url}: registered and not loaded by the proxy; {_complaint(proxy, container)}", False
        if there != route:
            return f"{there.said() if there else route.url} (the manifest says {route.said()}; `deploy:up` changes it)", False
        said, well = route.said(), True
        if route.certified:
            shown = certificate(proxy, container, route.host)
            said, well = f"{said}, {shown.said()}", shown.well
        if route.login is not None:
            status = _login_says(proxy, container, route)
            wrong, open_to_all = _login_stands(route, status)
            said = f"{said}; {wrong}" if wrong else said
            well = well and not open_to_all and 0 < status < 500
        return said, well
    except portainer.PortainerError as error:
        return f"{route.url}: not reachable, {error}", False
