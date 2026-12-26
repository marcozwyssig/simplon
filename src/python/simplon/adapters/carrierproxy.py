"""One proxy per carrier: environments are reached under names instead of ports (si#1338).

`deploy:carrier` puts the stack `simplon-proxy` on a carrier that declares `proxy:`. An environment that declares
`proxy: host:` is registered there by `deploy:up` and struck by `deploy:down`. Everything goes through Portainer's
Docker API, so a carrier the kernel made and a Portainer somebody else built are served the same way.

ON THE HOST'S NETWORK, measured 2026-12-26: a proxy on a bridge cannot reach a port published on 127.0.0.1, and that is
where an environment with a name listens, so that nobody reaches it past the allowed networks.

ONE FILE PER ENVIRONMENT in the proxy's volume. Its first line says who claims which name; the rest is Traefik's own
configuration, written as JSON, which is YAML too, so no manifest value is spliced into text. ONE BROKEN FILE STOPS EVERY
LATER CHANGE OF EVERY PRODUCT (measured), so the proxy is asked whether it took a change over.

THE ROUTER'S NAME CARRIES A DIGEST OF ITS CONTENT: a router of that name is loaded only when this very content is.
"""
from __future__ import annotations

import hashlib
import io
import json
import re
import tarfile
import time
import urllib.error
import urllib.parse
from typing import TYPE_CHECKING, Callable, Mapping, NamedTuple

import yaml

from simplon.adapters import docker, portainer
from simplon.kernel import log
from simplon.manifest import context

if TYPE_CHECKING:
    from simplon.manifest.environments import Environment

#: The stack on the carrier, and the volume beside it that keeps the routes when the stack goes.
STACK = "simplon-proxy"
IMAGE = docker.pinned_image("traefik:v3.8.3", "simplon.adapters.carrierproxy")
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
        return f"{'https' if self.https else 'http'}://{self.host}"

    def said(self) -> str:
        allowed = ", ".join(self.networks) if self.networks else "every network"
        return f"{self.url} -> {_LOOPBACK}:{self.port}, from {allowed}"


def _of_owner(product: str, environment: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", f"{product}-{environment}".lower()).strip("-")
    return f"{slug}-{hashlib.sha256(json.dumps([product, environment]).encode()).hexdigest()[:8]}"


def of(env: "Environment") -> "Route | None":
    """The route the manifest declares for `env`, or None when it names no host."""
    if env.proxy is None:
        return None
    return Route(env.proxy.host, context.current().name, env.name, env.stack, env.proxy.port, env.proxy.https,
                 env.proxy.networks)


# --- what is written ----------------------------------------------------------------------------------


def compose() -> str:
    """The compose document of the proxy's stack."""
    return yaml.safe_dump({
        "services": {"proxy": {
            "image": IMAGE, "network_mode": "host", "restart": "unless-stopped",
            "command": [f"--entrypoints.web.address=:{HTTP_PORT}", f"--entrypoints.websecure.address=:{HTTPS_PORT}",
                        f"--entrypoints.traefik.address={_LOOPBACK}:{API_PORT}", "--api.insecure=true",
                        "--api.dashboard=false", f"--providers.file.directory={ROUTES}", "--providers.file.watch=true",
                        "--global.checknewversion=false", "--global.sendanonymoususage=false", "--log.nocolor=true"],
            "volumes": [f"routes:{ROUTES}"]}},
        "volumes": {"routes": {"name": f"{STACK}-routes"}}}, sort_keys=False)


def rendered(route: Route) -> str:
    """The route's file: the claim, then Traefik's configuration.

    HTTPS IS PASSED THROUGH BY ITS NAME (SNI) and never opened here: the certificate and the login stay the product's.
    Plain HTTP on such a name is sent on to HTTPS."""
    name, limited = route.router, [f"{route.router}-networks"] if route.networks else []
    allow = {f"{name}-networks": {"ipAllowList": {"sourceRange": list(route.networks)}}} if route.networks else {}
    web: dict[str, object] = {"rule": f"Host(`{route.host}`)", "entryPoints": ["web"], "service": name}
    config: dict[str, object]
    if route.https:
        away = {f"{name}-https": {"redirectScheme": {"scheme": "https", "port": str(HTTPS_PORT)}}}
        secure: dict[str, object] = {"rule": f"HostSNI(`{route.host}`)", "entryPoints": ["websecure"], "service": name,
                                     "tls": {"passthrough": True}}
        config = {"tcp": {"routers": {name: {**secure, **_middlewares(limited)}}, **_declared(allow),
                          "services": {name: {"loadBalancer": {"servers": [
                              {"address": f"{_LOOPBACK}:{route.port}"}]}}}},
                  "http": {"routers": {name: {**web, "service": "noop@internal",
                                              **_middlewares([*limited, f"{name}-https"])}},
                           **_declared({**allow, **away})}}
    else:
        config = {"http": {"routers": {name: {**web, **_middlewares(limited)}}, **_declared(allow),
                           "services": {name: {"loadBalancer": {"servers": [
                               {"url": f"http://{_LOOPBACK}:{route.port}"}]}}}}}
    return f"{_CLAIM}{json.dumps(route._asdict())}\n{json.dumps(config, indent=2)}\n"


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
                     int(read["port"]), bool(read["https"]), tuple(str(n) for n in read["networks"]))
    except (ValueError, KeyError, TypeError):
        return None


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
        if claim is not None and claim.port == route.port:
            return (f"port {route.port} is where the name {claim.host} of {claim.owner} (stack {claim.stack}) leads, so "
                    f"this environment would also answer under that name. Take another port, or free it with that "
                    f"environment's `deploy:down`; if that environment no longer exists, {by_hand}")
        if claim is None and (f"(`{route.host}`)" in text.lower() or re.search(rf":{route.port}(?!\d)", text)):
            return (f"the file {ROUTES}/{file}, which simplon did not write, names {route.host} or port {route.port}. Take "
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
    made = portainer._docker_json(proxy, "POST", f"/containers/{container}/exec",
                                  {"AttachStdout": True, "AttachStderr": True, "Cmd": argv})
    ident = str(made["Id"]) if isinstance(made, dict) else ""
    try:
        with portainer._docker(proxy, "POST", f"/exec/{ident}/start", b'{"Detach": false, "Tty": false}') as answer:
            said = portainer._demuxed(answer.read())
    except (urllib.error.HTTPError, OSError) as error:
        raise ProxyError(f"{argv[0]} could not be run in the proxy: {portainer._said(error)}") from error
    ended = portainer._docker_json(proxy, "GET", f"/exec/{ident}/json")
    code = ended.get("ExitCode") if isinstance(ended, dict) else None
    if not isinstance(code, int):
        raise ProxyError(f"{argv[0]} was started in the proxy, and Docker does not say how it ended")
    return code, said


def files(proxy: portainer.PortainerTarget, container: str) -> dict[str, str]:
    """Every route file of the proxy, by name."""
    try:
        with portainer._docker(proxy, "GET", f"/containers/{container}/archive?path={ROUTES}") as answer:
            archive = tarfile.open(fileobj=io.BytesIO(answer.read()))
        found = {}
        for member in archive:
            data = archive.extractfile(member) if member.isfile() else None
            if data is not None:
                found[member.name.rsplit("/", 1)[-1]] = data.read().decode("utf-8", errors="replace")
        return found
    except (urllib.error.HTTPError, OSError, tarfile.TarError) as error:
        raise ProxyError(f"the names on this carrier could not be read: {portainer._said(error)}") from error


def _write(proxy: portainer.PortainerTarget, container: str, file: str, text: str) -> None:
    packed = io.BytesIO()
    with tarfile.open(fileobj=packed, mode="w") as archive:
        entry = tarfile.TarInfo(file)
        entry.size, entry.mode = len(text.encode()), 0o644
        archive.addfile(entry, io.BytesIO(text.encode()))
    try:
        with portainer._docker(proxy, "PUT", f"/containers/{container}/archive?path={ROUTES}", packed.getvalue(),
                               "application/x-tar") as answer:
            answer.read()
    except (urllib.error.HTTPError, OSError) as error:
        raise ProxyError(f"the route could not be written: {portainer._said(error)}") from error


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
    named = [(name, kind) for kind, part in yaml.safe_load(text).items() for name in part["routers"]]
    return bool(named) and all(_loaded(proxy, container, name, kind) for name, kind in named)


def _still(proxy: portainer.PortainerTarget, container: str, owner: str) -> bool:
    """Whether the proxy has any router of this environment loaded, whatever its content was."""
    for kind in ("http", "tcp"):
        code, said = _inside(proxy, container, ["wget", "-q", "-O", "-", f"http://{_LOOPBACK}:{API_PORT}/api/{kind}/"
                                                                         f"routers?per_page=1000&search={owner}"])
        try:
            listed = json.loads(said) if code == 0 else None
        except ValueError:
            listed = None
        if not isinstance(listed, list):
            raise ProxyError(f"the proxy does not say which names it serves: {said.strip()[:200] or f'wget exited {code}'}")
        if any(str(one.get("name")).startswith(f"{owner}-") for one in listed):
            return True
    return False


def _until(done: "Callable[[], bool]", seconds: float) -> bool:
    deadline = time.monotonic() + seconds
    while not done():
        if time.monotonic() >= deadline:
            return False
        time.sleep(_POLL_S)
    return True


def _complaint(proxy: portainer.PortainerTarget, container: str) -> str:
    """The last error the proxy logged, or that it logged none."""
    try:
        lines = [line for line in portainer._container_log(proxy, container).splitlines() if " ERR " in line]
    except portainer.PortainerError as error:
        return f"its log could not be read ({error})"
    return f"it says: {lines[-1].split(' ERR ', 1)[1].strip()[:400]}" if lines else "it logged no error"


# --- what the commands do -----------------------------------------------------------------------------


def install(proxy: portainer.PortainerTarget) -> str:
    """Put the proxy on the carrier, or bring it to this kernel's version. It is there when it ANSWERS.

    A port that is taken ends a new proxy: the stack is removed again, and the message names who holds the port."""
    new = portainer.find_stack(proxy) is None
    message = portainer.deploy(proxy, compose(), {})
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
        return message
    why = _complaint(proxy, container)
    taken = [port for port in (HTTP_PORT, HTTPS_PORT, API_PORT) if re.search(rf":{port}: bind: address already in use", why)]
    if taken:
        why = f"port {taken[0]} is taken: {_publisher(proxy, taken[0])}"
    if new:
        portainer.remove(proxy)
    raise ProxyError(f"the proxy did not start, {why}. "
                     f"{'It was removed again' if new else f'The stack {proxy.stack_name} was left as it is'}")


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


def closed(stack: portainer.PortainerTarget, route: Route) -> None:
    """Refuse a route whose port is open past the proxy, under whatever number, or that nothing listens on.

    Read from what Docker publishes. A container on the host's network publishes nothing and may listen anywhere, so it is
    named in a warning."""
    filters = json.dumps({"label": [f"{portainer._PROJECT_LABEL}={stack.stack_name}"], "status": ["running"]})
    listed = portainer._docker_json(stack, "GET", "/containers/json?filters=" + urllib.parse.quote(filters))
    if not isinstance(listed, list):
        raise ProxyError(f"Docker did not list the containers of stack {stack.stack_name}")
    ports = {(str(p.get("IP") or ""), int(p["PublicPort"])) for one in listed for p in one.get("Ports") or []
             if p.get("PublicPort") and p.get("Type") == "tcp"}
    outside = sorted({ip or "every address" for ip, port in ports if port == route.port and not _local(ip)})
    remedy = f"publish it as `{_LOOPBACK}:{route.port}:<container port>` in the compose document"
    if outside:
        raise ProxyError(f"port {route.port} of stack {stack.stack_name} is open on {', '.join(outside)}, so everybody "
                         f"reaches it past the proxy. The stack is up and {route.host} was not registered; {remedy}")
    if (_LOOPBACK, route.port) not in ports:
        raise ProxyError(f"no running container of stack {stack.stack_name} publishes {_LOOPBACK}:{route.port}, so "
                         f"{route.host} would lead nowhere and was not registered; {remedy}")
    again = sorted({int(p["PublicPort"]) for one in listed for inner in _behind(one, route.port)
                    for p in one.get("Ports") or [] if p.get("PublicPort") and p.get("Type") == "tcp"
                    and p.get("PrivatePort") == inner and not _local(str(p.get("IP") or ""))})
    if again:
        raise ProxyError(f"what {route.host} leads to is also published on port {', '.join(map(str, again))} for "
                         f"everybody, past the proxy. The stack is up and {route.host} was not registered; publish that "
                         f"container port on {_LOOPBACK} only")
    on_host = sorted(str((one.get("Names") or [one["Id"]])[0]).lstrip("/") for one in listed
                     if (one.get("HostConfig") or {}).get("NetworkMode") == "host")
    if on_host:
        log.warn(f"{', '.join(on_host)} of stack {stack.stack_name} is on the host's network, where Docker does not say "
                 f"what it listens on; whether it is open past the proxy was not checked")
    others = sorted({port for ip, port in ports if port != route.port and not _local(ip)})
    if others:
        log.warn(f"stack {stack.stack_name} also publishes {', '.join(map(str, others))} past the proxy")


def _behind(one: "Mapping[str, object]", port: int) -> "set[object]":
    """The container ports that this machine's own `port` leads to in this container."""
    ports = one.get("Ports")
    return {p.get("PrivatePort") for p in ports if p.get("PublicPort") == port and p.get("Type") == "tcp"
            } if isinstance(ports, list) else set()


def _local(ip: str) -> bool:
    return ip.startswith("127.") or ip == "::1"


def register(proxy: portainer.PortainerTarget, route: Route) -> None:
    """Write the route and wait until the proxy has taken it over."""
    container = _running(proxy)
    text = rendered(route)
    _write(proxy, container, route.file, text)
    # two runs can both have found the name and the port free, so what stands there now decides
    held = conflict(files(proxy, container), route)
    if held:
        _strike(proxy, container, route.file)
        raise ProxyError(f"{route.host} was not registered, because this changed while the deployment ran: {held}")
    if not _until(lambda: _serves(proxy, container, text), LOAD_S):
        raise ProxyError(f"the proxy did not take {route.host} over within {LOAD_S:.0f}s; {_complaint(proxy, container)}")
    if not route.networks:
        log.warn(f"{route.host} names no `networks:`, so every client that reaches the carrier reaches it")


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
    try:
        container = _running(proxy)
        text = files(proxy, container).get(route.file)
        there = claimed(text or "")
        if text is not None and there is not None and not _serves(proxy, container, text):
            return f"{there.url}: registered and not loaded by the proxy; {_complaint(proxy, container)}"
    except ProxyError as error:
        return f"{route.url}: not reachable, {error}"
    if text is None:
        return f"{route.url}: declared and not registered; `deploy:up` does that"
    if there != route:
        return f"{there.said() if there else route.url} (the manifest says {route.said()}; `deploy:up` changes it)"
    return route.said()
