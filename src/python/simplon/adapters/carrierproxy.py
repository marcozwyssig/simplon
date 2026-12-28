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
import uuid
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
    """The route's file while nobody may pass: the claim, and a name that leads nowhere. It asks for no certificate. No two are the
    same, so a run knows its own again."""
    name = f"{route.router}-shut"
    config = {"http": {
        "routers": {f"{name}-{entry}": {
            "rule": f"Host(`{route.host}`)", "entryPoints": [entry], "service": "noop@internal", "middlewares": [name],
            **({"tls": {"options": name}} if entry == "websecure" else {})} for entry in ("web", "websecure")},
        "middlewares": {name: {"ipAllowList": {"sourceRange": ["255.255.255.255/32"]}}}},
        "tls": {"options": {name: {"sniStrict": True, "minVersion": "VersionTLS12"}}}}
    return f"{_CLAIM}{json.dumps({**route._asdict(), 'shut': True, 'by': uuid.uuid4().hex})}\n{json.dumps(config, indent=2)}\n"


def _both(route: Route, old: Route) -> str:
    """The route's file while it waits for its certificate: the name before serves beside it, and the claim names both."""
    config = json.loads(rendered(route).partition("\n")[2])
    for kind, part in json.loads(rendered(old).partition("\n")[2]).items():
        for section, entries in part.items():
            config.setdefault(kind, {}).setdefault(section, {}).update(entries)
    return f"{_CLAIM}{json.dumps({**route._asdict(), 'beside': old._asdict()})}\n{json.dumps(config, indent=2)}\n"


def _narrower(route: Route, there: Route) -> bool:
    """Whether somebody who may use the standing route may not use this one."""
    if not route.networks:
        return False
    declared: list[Any] = [ipaddress.ip_network(one) for one in route.networks]
    allowed = {version: list(ipaddress.collapse_addresses(one for one in declared if one.version == version))
               for version in (4, 6)}
    standing: list[Any] = [ipaddress.ip_network(one) for one in there.networks or ("0.0.0.0/0", "::/0")]
    return any(not any(one.subnet_of(wide) for wide in allowed[one.version]) for one in standing)


def _first(route: Route, there: "Route | None") -> str:
    """What has to be done to the standing route before this one may take its place: "shut", "narrow" or nothing.

    A LOGIN IS THE SAME ONLY WHEN IT IS ASKED AT THE SAME PLACE FOR THE SAME PARTS: behind another port the same path is another login.
    A route nobody can read says nothing about who gets in."""
    if there is None:
        return "shut"
    if route.login is not None and (route.login, route.port, dict(route.paths)) != (there.login, there.port, dict(there.paths)):
        return "shut"
    return "narrow" if _narrower(route, there) else ""


def _middlewares(names: "list[str]") -> dict[str, object]:
    return {"middlewares": names} if names else {}


def _declared(middlewares: "Mapping[str, object]") -> dict[str, object]:
    return {"middlewares": middlewares} if middlewares else {}


def claimed(text: str) -> "Route | None":
    """Who claims which name in a route file, or None for a file the kernel did not write."""
    found = claims(text)
    return found[0] if found else None


def claims(text: str) -> tuple[Route, ...]:
    """Every name a route file serves, the declared one first; empty for a file the kernel did not write."""
    said = _said_in(text)
    try:
        return tuple(_read_route(one) for one in (said, said.get("beside")) if one)
    except (ValueError, KeyError, TypeError, IndexError, AttributeError):
        return ()


def _stands(text: str) -> "tuple[Route | None, bool]":
    """The route that stands in a file, None when nobody can read it, and whether it is shut. Of two names it is the one before: the
    other one never got as far as its certificate."""
    found = claims(text)
    return (found[-1], _said_in(text).get("shut") is True) if found else (None, False)


def _said_in(text: str) -> "dict[str, Any]":
    first = text.partition("\n")[0]
    try:
        read = json.loads(first.removeprefix(_CLAIM)) if first.startswith(_CLAIM) else {}
    except ValueError:
        return {}
    return read if isinstance(read, dict) else {}


def _read_route(read: "Mapping[str, Any]") -> Route:
    return Route(str(read["host"]), str(read["product"]), str(read["environment"]), str(read["stack"]),
                 int(read["port"]), bool(read["https"]), tuple(str(n) for n in read["networks"]),
                 bool(read.get("certified", False)),  # a kernel before 0.95.0 wrote none, nor what follows
                 tuple((str(path), int(port)) for path, port in read.get("paths", ())),
                 _read_login(read["login"]) if read.get("login") else None)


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
        by_hand = f"remove {file} from the volume {STACK}-routes"
        for claim in claims(text):
            if claim.host == route.host:
                return (f"the name {route.host} belongs to {claim.owner} (stack {claim.stack}) on this carrier. Take another "
                        f"`proxy: host:`, or free it with that environment's `deploy:down`; if that environment no longer "
                        f"exists, {by_hand}")
            both = sorted(set(claim.ports) & set(route.ports))
            if both:
                return (f"port {both[0]} is where the name {claim.host} of {claim.owner} (stack {claim.stack}) leads, so "
                        f"this environment would also answer under that name. Take another port, or free it with that "
                        f"environment's `deploy:down`; if that environment no longer exists, {by_hand}")
        if not claims(text) and (f"(`{route.host}`)" in text.lower()
                                 or any(re.search(rf":{port}(?!\d)", text) for port in route.ports)):
            return (f"the file {ROUTES}/{file}, which simplon did not write, names {route.host} or port "
                    f"{', '.join(map(str, route.ports))}. Take another one, or {by_hand}")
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
    code, said = _inside(proxy, container, ["flock", ROUTES, "mv", "-f", f"{ROUTES}/{file}{_NEW}", f"{ROUTES}/{file}"])
    if code != 0:
        raise ProxyError(f"the route {file} could not be put in place: {said.strip() or f'mv exited {code}'}")


_NEW = ".new"
#: Moves $1 to $2 if the checksum of $2 is still $3, and ends with 3 if not. Every change of a route file holds the lock of the directory.
_IF_SAME = """[ "$(sha256sum "$2" 2>/dev/null | cut -d ' ' -f 1)" = "$3" ] || { rm -f "$1"; exit 3; }; mv -f "$1" "$2\""""

#: Removes $1 and every new text for it.
_ALL_OF = f'rm -f "$1" "$1{_NEW}" "$1".*{_NEW}'


def _swap(proxy: portainer.PortainerTarget, container: str, file: str, was: str, text: str) -> bool:
    """`_write`, only if `was` still stands there. Looking and writing are one step on the carrier. Whether it was written."""
    new = f"{ROUTES}/{file}.{uuid.uuid4().hex}{_NEW}"
    try:
        portainer.write_inside(proxy, container, ROUTES, new.rsplit("/", 1)[-1], text)
    except portainer.PortainerError as error:
        raise ProxyError(f"the route could not be written: {error}") from error
    code, said = _inside(proxy, container, ["flock", ROUTES, "sh", "-c", _IF_SAME, "sh", new, f"{ROUTES}/{file}",
                                            hashlib.sha256(was.encode()).hexdigest()])
    if code not in (0, 3):
        raise ProxyError(f"the route {file} could not be put in place: {said.strip() or f'the shell exited {code}'}")
    return code == 0


def _strike(proxy: portainer.PortainerTarget, container: str, file: str) -> None:
    """Remove a route file, and what a run that lost the connection may have left beside it."""
    code, said = _inside(proxy, container, ["flock", ROUTES, "sh", "-c", _ALL_OF, "sh", f"{ROUTES}/{file}"])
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


def _still(proxy: portainer.PortainerTarget, container: str, owner: str) -> "dict[str, str]":
    """The routers of this environment that the proxy has loaded, whatever their content was, and the state of each."""
    found: dict[str, str] = {}
    for kind in ("http", "tcp"):
        code, said = _inside(proxy, container, ["wget", "-q", "-O", "-", f"http://{_LOOPBACK}:{API_PORT}/api/{kind}/"
                                                                         f"routers?per_page=1000&search={owner}"])
        try:
            listed = json.loads(said) if code == 0 else None
        except ValueError:
            listed = None
        if not isinstance(listed, list):
            raise ProxyError(f"the proxy does not say which names it serves: {said.strip()[:200] or f'wget exited {code}'}")
        found.update((name, str(one.get("status"))) for one in listed
                     if (name := str(one.get("name")).partition("@")[0]).startswith(f"{owner}-"))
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
    values = provider_values(certificates) if certificates is not None else {}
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
    claimants = [claim for text in files(proxy, _container(proxy)[0]).values() for claim in claims(text)]
    others = sorted(f"{one.host} of {one.owner}" for one in claimants if one.certified and one.product != context.current().name)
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
    Whether that is so because of this deployment or one before it.

    THE FILE OF AN ENVIRONMENT, and what each half of a deployment makes of it. A run that is killed leaves one of these, never
    anything between them, and the next run goes on from there:

    | stands                | here, before the stack                    | `register`, after it                             |
    | nothing               | nothing                                   | open                                             |
    | open                  | shut, or narrower, or as it is (`_first`) | open; another name: both, until it is certified  |
    | both, a killed run    | as if the name before stood alone         | the same                                         |
    | shut                  | shut, by this run from now on             | open                                             |

    `register` shuts what has a login that was not seen refusing, and opens nothing that somebody else holds. A deployment that ends
    red before it does so asks the login too (`after_red`). An open name whose login did not change stays open until then: shutting it
    would make every deployment an outage."""
    container = _running(proxy)
    text = files(proxy, container).get(route.file)
    if text is None:
        return False
    there, shut = _stands(text)
    if shut:
        _put(proxy, container, _shut(route))
        return True
    first = _first(route, there)
    if first == "shut":
        _put(proxy, container, _shut(route))
    elif there is not None and (first or len(claims(text)) > 1):
        _put(proxy, container, rendered(there._replace(networks=route.networks) if first else there))
    return bool(first)


def _put(proxy: portainer.PortainerTarget, container: str, text: str) -> None:
    """Put this environment's file in place and wait until the proxy serves what it says, and nothing it said before."""
    _write(proxy, container, claims(text)[0].file, text)
    _taken_over(proxy, container, text)


def _taken_over(proxy: portainer.PortainerTarget, container: str, text: str) -> None:
    names = claims(text)
    # two runs can both have found the name and the port free, so what stands there now decides
    there = files(proxy, container)
    held = next((said for one in names if (said := conflict(there, one))), "")
    if held:
        _strike(proxy, container, names[0].file)
        raise ProxyError(f"{names[0].host} was not registered, because this changed while the deployment ran: {held}")
    routers = {name: "enabled" for part in json.loads(text.partition("\n")[2]).values() for name in part.get("routers", {})}
    owner = _of_owner(names[0].product, names[0].environment)
    if not _until(lambda: _still(proxy, container, owner) == routers, LOAD_S):
        raise ProxyError(f"the proxy did not take {names[0].host} over within {LOAD_S:.0f}s; {_complaint(proxy, container)}")


#: How long the product may take to start until its login is asked for the last time.
LOGIN_S = 300.0
#: And after a deployment that ended red, with the name shut meanwhile.
RED_LOGIN_S = 30.0
#: What a login says to somebody it does not know: go and sign in, or no.
_REFUSED = (*range(300, 400), 401, 403)
#: Asks 127.0.0.1 and prints the first line of the answer. Not `wget`, which would follow the login to wherever it sends; and the
#: line stays open until the answer is there, because some servers end their work when the caller has nothing more to say.
#: The file for the answer is there before `nc` starts, `read` succeeds only on a whole line, and `wait` leaves no dead process to Traefik.
#: `ulimit` ends `nc` at 8 KB, and without its signal, which would leave a core file.
_FIRST_LINE = """trap '' PIPE XFSZ; f=$(mktemp -u) && mkfifo "$f" && : > "$f.said" || exit 9
(ulimit -f 16; exec nc -w 10 127.0.0.1 "$1") < "$f" > "$f.said" 2>/dev/null & p=$!
exec 3> "$f"; printf '%s\\r\\n' "$2" 'Connection: close' '' >&3 2>/dev/null; i=0
while kill -0 $p 2>/dev/null && ! read -r _ < "$f.said" && [ $i -lt 50 ]; do sleep 0.2; i=$((i+1)); done
head -n 1 "$f.said"; kill $p 2>/dev/null; wait $p 2>/dev/null; rm -f "$f" "$f.said"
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
    """What is wrong with a login that gave this answer to somebody who has not signed in, or "", and whether the name may be open."""
    assert route.login is not None
    where = f"the login of {route.host} (GET {_LOOPBACK}:{route.leads(route.login.path)}{route.login.path})"
    if 200 <= status < 300:
        wrong = f"{where} says yes to somebody who has not signed in"
        return (f"{wrong}, so everybody passes (`may_be_off: true`)" if route.login.may_be_off else
                f"{wrong}. Either `login: path:` is not the address that decides (it needs its place in `paths:` when it lives on "
                f"another port), or the product's login is off; `may_be_off: true` says that this is meant"), route.login.may_be_off
    if status not in _REFUSED:
        return (f"{where} {f'answers {status}' if status else 'does not answer'} to somebody who has not signed in, where a login "
                f"answers 3xx, 401 or 403"
                f"{', and the name is open all the same (`may_be_off: true`)' if route.login.may_be_off else ''}"), route.login.may_be_off
    if route.login.may_be_off:
        return f"{where} may be off (`may_be_off: true`), and then everybody passes; now it refuses", True
    return "", True


def _decided(status: int) -> bool:
    """Whether a login gave an answer that stands. Any other, or none, can be that of one that is still starting."""
    return status in _REFUSED or 200 <= status < 300


def _ask_login(proxy: portainer.PortainerTarget, container: str, route: Route) -> None:
    """The name is opened only after the login was seen refusing somebody who has not signed in: one that is not there yet could come
    up later and say yes to everybody. Otherwise the name is shut."""
    status = 0

    def answered() -> bool:
        nonlocal status
        status = _login_says(proxy, container, route)
        return _decided(status)

    if not answered():
        log.info(f"waiting for the login of {route.host} to answer; this can take {LOGIN_S:.0f}s")
        _until(answered, LOGIN_S)
    wrong, may_open = _login_stands(route, status)
    if not may_open:
        _put(proxy, container, _shut(route))
        asked = "" if 200 <= status < 300 else f" It was asked for {LOGIN_S:.0f}s; the next `deploy:up` asks again."
        raise ProxyError(f"{wrong}.{asked} {route.host} is shut, nobody passes")
    if wrong:
        log.warn(wrong)


def register(proxy: portainer.PortainerTarget, route: Route) -> None:
    """Open the name: write its route and wait until the proxy has taken it over, with its certificate when it needs one. `tighten` has
    the table of what can stand there."""
    container = _running(proxy)
    there = files(proxy, container)
    held = conflict(there, route)
    if held:
        raise ProxyError(f"{route.host} was not registered, because this changed while the deployment ran: {held}")
    if route.login is not None:
        _ask_login(proxy, container, route)
    if not route.certified:
        _put(proxy, container, rendered(route))
        return
    if certificate(proxy, container, route.host).days < 0:
        text = files(proxy, container).get(route.file, "")
        _certify(proxy, container, route, _staying(text, route), again=f'"{route.router}"' in text)
    _put(proxy, container, rendered(route))
    log.ok(f"{route.host}: {certificate(proxy, container, route.host).said()}")
    unknown = unknown_here(route.host)
    if unknown:
        log.warn(unknown)


def after_red(proxy: portainer.PortainerTarget, route: Route, *, touched: bool, ended: bool) -> str:
    """What the name does after a deployment that ended red, for its message. Once the stack was `touched`, another version may answer
    behind an open name, so the name is shut unless its login refuses. `ended` is that this run saw the deployment end, or saw that
    Portainer refused it and the stack has the same containers. Without it the one that answers may be the version before, so nobody is
    asked and the name is shut."""
    if touched and route.login is not None:
        try:
            container = _running(proxy)
            text = files(proxy, container).get(route.file)
            if text is not None and not _stands(text)[1]:
                if ended:
                    return _red_login(proxy, container, route)
                if not route.login.may_be_off:
                    return _said_shut(route, "this run did not see Portainer end the deployment, so the login that answers may still be "
                                             "that of the version before") if _close(proxy, container, route) else _others(proxy, route)
        except portainer.PortainerError as error:
            return (f"{route.url}: it may be OPEN with a login nobody has checked, because it could not be shut: {error}. Run "
                    f"`deploy:up` again once the proxy and Portainer answer; until then look at it with `monitor:status`")
    return state(proxy, route)


def _red_login(proxy: portainer.PortainerTarget, container: str, route: Route) -> str:
    """Leave an open name open only while its login refuses. One that does not answer may still be starting: it is asked again while the
    name is shut, and what stood there comes back when it refuses. A name that stays open was asked about once more while it was
    open. A name that another run took over is left to that run."""
    status = 0

    def answered() -> bool:
        nonlocal status
        try:
            status = _login_says(proxy, container, route)
        except ProxyError:
            status = 0
        return _decided(status)

    answered()
    if _login_stands(route, status)[1]:
        answered()
        if _login_stands(route, status)[1]:
            return standing(proxy, route, status)[0]
    deadline, held = time.monotonic() + RED_LOGIN_S, None
    while True:
        held = _close(proxy, container, route, held)
        if held is None:
            return _others(proxy, route)
        if not _decided(status) and (left := deadline - time.monotonic()) > 0:
            log.info(f"{route.host} is shut and its login is asked again; this can take {left:.0f}s")
            _until(answered, left)
        wrong, may_open = _login_stands(route, status)
        if not may_open:
            return _said_shut(route, wrong)
        slow, (stood, shut) = "", held
        try:
            if not _swap(proxy, container, route.file, shut, stood):
                return _others(proxy, route)
            _taken_over(proxy, container, stood)
        except portainer.PortainerError as error:
            slow = (f"{route.url}: its login refuses, and it is not known whether the name is open again, so it may be OPEN: {error}. "
                    f"Look at it with `monitor:status`")
        answered()
        if _login_stands(route, status)[1]:
            return slow or standing(proxy, route, status)[0]


def _said_shut(route: Route, wrong: str) -> str:
    return f"{route.url}: SHUT, nobody passes: {wrong}. `deploy:up` opens it when it is green"


def _others(proxy: portainer.PortainerTarget, route: Route) -> str:
    return f"another run changed the name meanwhile, and this one left that as it is. {state(proxy, route)}"


def _close(proxy: portainer.PortainerTarget, container: str, route: Route,
           held: "tuple[str, str] | None" = None) -> "tuple[str, str] | None":
    """Shut the name if it stands open with the login of this route: what stood there, and what stands there now. None when it is gone,
    shut, or has another login: then another run did that, and what this one was told says nothing about it. `held` is what this run
    was given here before: its own shut file is still its own."""
    for _ in range(5):
        text = files(proxy, container).get(route.file)
        if held is not None and text == held[1]:
            return held
        there, shut = _stands(text or "")
        if text is None or shut or (there is not None and _first(route, there) == "shut"):
            return None
        now = _shut(route)
        if _swap(proxy, container, route.file, text, now):
            _taken_over(proxy, container, now)
            return text, now
    raise ProxyError(f"{route.file} changed each time it was to be shut")


def _staying(text: str, route: Route) -> "Route | None":
    """The name that stands, if it may go on while another one waits for its certificate: it lets in nobody the new one would
    not, and leads to no port but those that were just checked."""
    old, shut = _stands(text)
    return old if (old is not None and not shut and old.host != route.host and not _first(route, old)
                   and set(old.ports) <= set(route.ports)) else None


def _certify(proxy: portainer.PortainerTarget, container: str, route: Route, old: "Route | None", again: bool) -> None:
    """Get the certificate of a name that has none. `old` serves meanwhile, and goes on when there is none in the end."""
    try:
        if again:  # Traefik asks when a route is new, and this very one stands there without a certificate
            _back(proxy, container, route, old)
        before = set(_errors(proxy, container))
        _put(proxy, container, rendered(route) if old is None else _both(route, old))
        _secured(proxy, container, route, before)
    except ProxyError as error:
        raise ProxyError(f"{error}{_back(proxy, container, route, old)}") from error


def _back(proxy: portainer.PortainerTarget, container: str, route: Route, old: "Route | None") -> str:
    """Take a name back that got no certificate, and leave the one before alone. What became of that one, for the message."""
    if old is not None and not conflict(files(proxy, container), old):
        try:
            _put(proxy, container, rendered(old))
        except ProxyError as error:
            return f". The name before, {old.url}, did not come back: {error}"
        return f". The name before, {old.url}, goes on as it was"
    _strike(proxy, container, route.file)
    if not _until(lambda: not _still(proxy, container, _of_owner(route.product, route.environment)), LOAD_S):
        return f". Its route is removed and the proxy has not let it go within {LOAD_S:.0f}s"
    return f". The name before, {old.url}, belongs to somebody else by now and does not come back" if old is not None else ""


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
    """Wait for the certificate of a route just written, and say which step failed when there is none."""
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
        raise ProxyError(f"there is no certificate for {route.host}, so the name leads nowhere: {why}")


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


def standing(proxy: portainer.PortainerTarget, route: Route, status: "int | None" = None) -> "tuple[str, bool]":
    """`state`, and whether that is well: the declared route is loaded, and a certificate it needs is there and good for a while.
    `status` is what the login just said, if it was asked."""
    try:
        container = _running(proxy)
        text = files(proxy, container).get(route.file)
        there = claimed(text or "")
        if text is None:
            return f"{route.url}: declared and not registered; `deploy:up` does that", False
        if there is not None and _stands(text)[1]:
            return (f"{there.url}: SHUT, nobody passes. A deployment that brings a login ended before the name was opened; "
                    f"`deploy:up` opens it when it is green"), False
        if there is not None and not _serves(proxy, container, text):
            return f"{there.url}: registered and not loaded by the proxy; {_complaint(proxy, container)}", False
        if len(claims(text)) > 1:
            return (f"{', '.join(one.url for one in claims(text))}: a deployment ended while the first one waited for its "
                    f"certificate; `deploy:up` brings that to an end"), False
        if there != route:
            return f"{there.said() if there else route.url} (the manifest says {route.said()}; `deploy:up` changes it)", False
        said, well = route.said(), True
        if route.certified:
            shown = certificate(proxy, container, route.host)
            said, well = f"{said}, {shown.said()}", shown.well
        if route.login is not None:
            wrong, may_open = _login_stands(route, _login_says(proxy, container, route) if status is None else status)
            said = f"{said}; {wrong}" if wrong else said
            well = well and may_open
        return said, well
    except portainer.PortainerError as error:
        return f"{route.url}: not reachable, {error}", False
