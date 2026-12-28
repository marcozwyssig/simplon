"""The shared proxy against a REAL Portainer and a real Traefik (si#1338).

The kernel's own calls put the proxy's stack up, register names and strike them; curl's part is done with sockets from
this machine. Skipped where there is no Docker daemon.

LIMITS, recorded where the next reader finds them: every client here is this machine, on 127.0.0.1 or on its own LAN
address, so a client on another machine and a proxy inside an unprivileged LXC are not measured. The ports are high free
ones and never 80 and 443. The stacks go in by Portainer's string route, also under the kernel's backend, because a clone needs a repository.

AAA throughout.
"""
from __future__ import annotations

import http.client
import json
import socket
import ssl
import subprocess
import time
import uuid
from contextlib import closing

import pytest

from conftest import docker_is_usable
from portainerlab import docker as _docker
from portainerlab import load, running_portainer
from simplon.adapters import carrierproxy, portainer
from simplon.adapters.carrierproxy import Route
from simplon.manifest import context, deployment, environments
from simplon.tasks import carrier

pytestmark = pytest.mark.skipif(not docker_is_usable(), reason="no docker daemon here to run Portainer on")

WHOAMI = "traefik/whoami:v1.11.0"


def _free() -> int:
    with closing(socket.socket()) as probe:
        probe.bind(("0.0.0.0", 0))
        return int(probe.getsockname()[1])


def _lan() -> str:
    """This machine's own address towards the outside; nothing is sent."""
    with closing(socket.socket(socket.AF_INET, socket.SOCK_DGRAM)) as probe:
        probe.connect(("192.0.2.1", 9))
        return str(probe.getsockname()[0])


@pytest.fixture(scope="module")
def lab(tmp_path_factory):
    mark = uuid.uuid4().hex[:6]
    app, second, proxy = f"si1338app{mark}", f"si1338two{mark}", f"si1338proxy{mark}"
    where = tmp_path_factory.mktemp("cert")
    subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2", "-keyout", where / "k",
                    "-out", where / "c", "-subj", "/CN=safe.lan", "-addext", "subjectAltName=DNS:safe.lan"],
                   check=True, capture_output=True, timeout=60)
    ports = {name: _free() for name in ("web", "tls", "open", "http", "https", "api")}
    for image in (WHOAMI, carrierproxy.IMAGE):
        load(image)
    indented = {name: (where / name).read_text().replace("\n", "\n      ") for name in ("c", "k")}
    document = f"""
services:
  web:
    image: {WHOAMI}
    command: [--name, plain]
    ports: ["127.0.0.1:{ports['web']}:80"]
  tls:
    image: {WHOAMI}
    command: [--name, own-certificate, --port, "443", --cert, /c, --key, /k]
    ports: ["127.0.0.1:{ports['tls']}:443"]
    configs: [{{source: c, target: /c}}, {{source: k, target: /k}}]
configs:
  c:
    content: |
      {indented['c']}
  k:
    content: |
      {indented['k']}
"""
    with pytest.MonkeyPatch.context() as patched, running_portainer(f"si1338-e2e-{mark}", [app, second, proxy]) as (
            url, token, endpoint):
        patched.setattr(carrierproxy, "STACK", proxy)
        for name, constant in (("http", "HTTP_PORT"), ("https", "HTTPS_PORT"), ("api", "API_PORT")):
            patched.setattr(carrierproxy, constant, ports[name])

        def stack(name: str) -> portainer.PortainerTarget:
            return portainer.PortainerTarget(url=url, token=token, endpoint_id=endpoint, stack_name=name)

        for name, text in ((app, document), (second, f"services: {{open: {{image: '{WHOAMI}', pull_policy: missing, ports: "
                                                     f"['{ports['open']}:80']}}}}")):
            portainer.deploy(stack(name), text, {})
            portainer._settled(stack(name), portainer.find_stack(stack(name)), "created", timeout=180)
        yield stack, ports, {"app": app, "second": second, "proxy": proxy}, where


def _ask(port: int, host: str, address: str = "127.0.0.1", path: str = "/") -> tuple[int, str, str]:
    with closing(http.client.HTTPConnection(address, port, timeout=10)) as line:
        line.request("GET", path, headers={"Host": host})
        answer = line.getresponse()
        return answer.status, answer.read().decode(), answer.headers.get("Location", "")


def _ask_tls(port: int, host: str, trusted, address: str = "127.0.0.1") -> str:
    """What `host` answers over TLS, its certificate checked against the product's own."""
    known = ssl.create_default_context(cafile=str(trusted))
    with socket.create_connection((address, port), timeout=10) as raw, known.wrap_socket(raw, server_hostname=host) as line:
        line.sendall(f"GET / HTTP/1.1\r\nHost: {host}\r\nConnection: close\r\n\r\n".encode())
        said = b""
        while piece := line.recv(4096):
            said += piece
        return said.decode()


# The steps share one proxy and run in file order.

def test_without_a_proxy_a_name_is_refused_and_a_teardown_has_nothing_to_free(lab) -> None:
    # arrange
    stack, ports, names, _ = lab
    proxy = stack(names["proxy"])

    # act / assert
    with pytest.raises(carrierproxy.NoProxy, match="deploy:carrier"):
        carrierproxy.check(proxy, Route("plain.lan", "p", "prod", names["app"], ports["web"]))
    with pytest.raises(carrierproxy.NoProxy):
        carrierproxy.withdraw(proxy, "p", "prod")


def test_a_taken_port_names_its_holder_and_leaves_no_proxy(lab, monkeypatch) -> None:
    # arrange
    stack, ports, names, _ = lab
    proxy = stack(names["proxy"])
    monkeypatch.setattr(carrierproxy, "HTTP_PORT", ports["open"])
    monkeypatch.setattr(carrierproxy, "START_S", 8.0)

    # act / assert
    with pytest.raises(carrierproxy.ProxyError, match=f"port {ports['open']} is taken: container {names['second']}-open-1 "):
        carrierproxy.install(proxy)
    assert portainer.find_stack(proxy) is None


def test_deploy_carrier_leaves_the_stack_an_exported_name_points_at_alone(lab, monkeypatch, tmp_path) -> None:
    # arrange
    stack, ports, names, _ = lab
    app, proxy = stack(names["app"]), stack(names["proxy"])
    document = {"carriers": {"haus": {"portainer": {"url_from": "HAUS", "endpoint": app.endpoint_id}, "proxy": {}}},
                "cd": {"default": "prod", "environments": {"prod": {"backend": "portainer", "carrier": "haus"}}}}
    (tmp_path / "q.yaml").write_text(json.dumps(document), encoding="utf-8")
    monkeypatch.setattr(context, "_current", context.ProductContext("q", tmp_path, tmp_path / "q.yaml"))
    monkeypatch.setenv("HAUS_URL", app.url)
    monkeypatch.setenv("HAUS_TOKEN", app.token)
    monkeypatch.setenv("PORTAINER_STACK", names["app"])
    before = [one.name for one in portainer.stack_instance(app).containers]

    # act
    rc = carrier.up("prod")

    # assert
    assert rc == 0 and portainer.find_stack(proxy) is not None
    assert [one.name for one in portainer.stack_instance(app).containers] == before


def test_a_name_leads_to_its_environment_and_any_other_to_none(lab) -> None:
    # arrange
    stack, ports, names, _ = lab
    proxy, route = stack(names["proxy"]), Route("plain.lan", "p", "prod", names["app"], ports["web"])

    # act
    carrierproxy.install(proxy)
    carrierproxy.install(proxy)  # a second run changes nothing
    carrierproxy.check(proxy, route)
    carrierproxy.closed(stack(names["app"]), route)
    carrierproxy.register(proxy, route)

    # assert
    status, body, _ = _ask(ports["http"], "plain.lan")
    assert status == 200 and "Name: plain" in body
    assert "X-Forwarded-For: 127.0.0.1" in body  # the caller; the product's own peer is the proxy
    assert _ask(ports["http"], "nobody.lan")[0] == 404 and _ask(ports["http"], "127.0.0.1")[0] == 404
    assert carrierproxy.state(proxy, route) == route.said()


def test_https_is_passed_through_with_the_products_own_certificate(lab) -> None:
    # arrange
    stack, ports, names, where = lab
    proxy = stack(names["proxy"])

    # act
    carrierproxy.register(proxy, Route("safe.lan", "p", "safe", names["app"], ports["tls"], https=True))

    # assert
    assert "Name: own-certificate" in _ask_tls(ports["https"], "safe.lan", where / "c")
    status, _, away = _ask(ports["http"], "safe.lan", path="/a?b=1")
    assert status in (301, 302, 307, 308) and away == f"https://safe.lan:{ports['https']}/a?b=1"


def test_only_the_allowed_networks_get_through(lab) -> None:
    # arrange
    stack, ports, names, where = lab
    proxy, lan = stack(names["proxy"]), _lan()

    # act: both names change, so this is also a route replaced by a narrower one
    carrierproxy.register(proxy, Route("plain.lan", "p", "prod", names["app"], ports["web"], networks=(f"{lan}/32",)))
    carrierproxy.register(proxy, Route("safe.lan", "p", "safe", names["app"], ports["tls"], https=True,
                                       networks=(f"{lan}/32",)))

    # assert
    assert _ask(ports["http"], "plain.lan", lan)[0] == 200 and _ask(ports["http"], "plain.lan")[0] == 403
    assert "Name: own-certificate" in _ask_tls(ports["https"], "safe.lan", where / "c", lan)
    with pytest.raises(OSError):
        _ask_tls(ports["https"], "safe.lan", where / "c")
    assert _ask(ports["http"], "safe.lan")[0] == 403


def test_a_second_claim_is_refused_and_the_first_keeps_the_name(lab) -> None:
    # arrange
    stack, ports, names, _ = lab
    proxy, lan = stack(names["proxy"]), _lan()
    second = Route("plain.lan", "other", "prod", names["second"], ports["open"])

    # act / assert
    with pytest.raises(carrierproxy.ProxyError, match="belongs to p prod"):
        carrierproxy.check(proxy, second)
    with pytest.raises(carrierproxy.ProxyError, match="was not registered.*belongs to p prod"):
        carrierproxy.register(proxy, second)
    assert "Name: plain" in _ask(ports["http"], "plain.lan", lan)[1]


def test_a_port_open_from_outside_and_one_nobody_publishes_are_refused(lab) -> None:
    # arrange
    stack, ports, names, _ = lab

    # act / assert
    with pytest.raises(carrierproxy.ProxyError, match=f"port {ports['open']} .* is open on 0.0.0.0"):
        carrierproxy.closed(stack(names["second"]), Route("two.lan", "other", "prod", names["second"], ports["open"]))
    with pytest.raises(carrierproxy.ProxyError, match="would lead nowhere"):
        carrierproxy.closed(stack(names["app"]), Route("two.lan", "other", "prod", names["app"], ports["open"]))


def test_the_real_port_443_is_not_written_into_the_redirect(lab, monkeypatch) -> None:
    # arrange: the redirect alone; nothing listens on 443 here
    stack, ports, names, _ = lab
    proxy = stack(names["proxy"])
    monkeypatch.setattr(carrierproxy, "HTTPS_PORT", 443)

    # act
    carrierproxy.register(proxy, Route("real.lan", "p", "real", names["app"], _free(), https=True))

    # assert
    assert _ask(ports["http"], "real.lan", path="/a")[2] == "https://real.lan/a"
    carrierproxy.withdraw(proxy, "p", "real")


def _running(target) -> list[tuple[str, bool]]:
    """Which containers the stack runs. Not their `state` text: it counts the seconds ("Up 2 seconds")."""
    return [(one.id, one.state.startswith("Up")) for one in portainer.stack_instance(target).containers]


def test_deploy_up_and_down_of_the_shipped_backend(lab, monkeypatch, tmp_path) -> None:
    # arrange: a product whose `up` replaces the second stack, and whose name p prod holds at first
    stack, ports, names, _ = lab
    proxy, second = stack(names["proxy"]), stack(names["second"])

    def product(host: str, *publish: str) -> environments.Environment:
        document = {"carriers": {"haus": {"portainer": {"url_from": "HAUS", "endpoint": proxy.endpoint_id}, "proxy": {}}},
                    "cd": {"default": "prod", "environments": {"prod": {
                        "backend": "portainer", "carrier": "haus", "stack": names["second"],
                        "repository": {"url": "github.com/acme/app"}, "proxy": {"host": host, "port": ports["open"]}}}}}
        (tmp_path / "q.yaml").write_text(json.dumps(document), encoding="utf-8")
        text = (f"services: {{open: {{image: '{WHOAMI}', pull_policy: missing, command: [--name, by-up], "
                f"ports: {[f'{one}:80' for one in publish]}}}}}")

        def brought_up(target, repository, credential, env_vars, sends, ended):
            said = portainer.deploy(target, text, env_vars, sends=sends)
            portainer._settled(target, portainer.find_stack(target), "created", timeout=180, ended=ended)
            return said
        monkeypatch.setattr(portainer, "deploy_from_repository", brought_up)
        return environments.parse_data(document).environments["prod"]

    def up(env: environments.Environment) -> int:
        try:
            return portainer.PortainerBackend().deploy(env, deployment.Version(selector="1", tag="1", builds=False))
        except portainer.PortainerError:
            return 1

    monkeypatch.setattr(context, "_current", context.ProductContext("q", tmp_path, tmp_path / "q.yaml"))
    monkeypatch.setattr(portainer, "check_registry_access", lambda *a: None)
    monkeypatch.setenv("HAUS_URL", proxy.url)
    monkeypatch.setenv("HAUS_TOKEN", proxy.token)
    before = _running(second)
    assert before

    # act / assert: a held name leaves the containers that run
    assert up(product("plain.lan", f"127.0.0.1:{ports['open']}")) != 0
    assert _running(second) == before
    # an open port is red and the name leads nowhere
    assert up(product("two.lan", str(ports["open"]))) != 0
    assert _ask(ports["http"], "two.lan")[0] == 404
    # so is the same container port under a second number
    assert up(product("two.lan", f"127.0.0.1:{ports['open']}", str(_free()))) != 0
    assert _ask(ports["http"], "two.lan")[0] == 404
    # a port that a route left behind leads to is refused with the stack untouched
    carrierproxy.register(proxy, Route("left.lan", "gone", "prod", "gone-prod", ports["open"]))
    before = _running(second)
    assert before
    assert up(product("two.lan", f"127.0.0.1:{ports['open']}")) != 0
    assert _running(second) == before
    assert carrierproxy.withdraw(proxy, "gone", "prod") == "left.lan"
    # closed, it is reached by name; and `down` frees it
    env = product("two.lan", f"127.0.0.1:{ports['open']}")
    assert up(env) == 0
    assert "Name: by-up" in _ask(ports["http"], "two.lan")[1]
    assert "http://two.lan -> " in portainer.PortainerBackend().status(env)
    assert portainer.PortainerBackend().destroy(env) == 0
    assert carrierproxy._until(lambda: _ask(ports["http"], "two.lan")[0] == 404, 15)
    assert portainer.find_stack(second) is None


def test_a_file_the_proxy_cannot_read_is_red_and_says_why(lab, monkeypatch) -> None:
    # arrange
    stack, ports, names, _ = lab
    proxy = stack(names["proxy"])
    container = carrierproxy._running(proxy)
    carrierproxy._write(proxy, container, "broken.yml", "http: [\n")
    monkeypatch.setattr(carrierproxy, "LOAD_S", 5.0)

    # act / assert
    try:
        late = Route("late.lan", "p", "late", names["app"], _free())
        with pytest.raises(carrierproxy.ProxyError, match="broken.yml"):
            carrierproxy.register(proxy, late)
        assert "not loaded" in carrierproxy.state(proxy, late)
        # a name is not free while the proxy goes on serving it, and a second run says so again
        for _ in range(2):
            with pytest.raises(carrierproxy.ProxyError, match="still serves it.*broken.yml"):
                carrierproxy.withdraw(proxy, "p", "prod")
        assert _ask(ports["http"], "plain.lan", _lan())[0] == 200
    finally:
        carrierproxy._strike(proxy, container, "broken.yml")
    assert carrierproxy._until(lambda: carrierproxy.state(proxy, late) == late.said(), 15)
    assert carrierproxy.withdraw(proxy, "p", "late") == "late.lan"
    carrierproxy.register(proxy, Route("plain.lan", "p", "prod", names["app"], ports["web"], networks=(f"{_lan()}/32",)))


def test_a_route_file_is_replaced_only_when_nobody_else_changed_it(lab) -> None:
    # arrange: a name the proxy does not read
    stack, _, names, _ = lab
    proxy = stack(names["proxy"])
    container = carrierproxy._running(proxy)
    carrierproxy._write(proxy, container, "swap.txt", "one")

    # act
    try:
        same = carrierproxy._swap(proxy, container, "swap.txt", "one", "two")
        changed = carrierproxy._swap(proxy, container, "swap.txt", "one", "three")
        left = carrierproxy.files(proxy, container)["swap.txt"]
    finally:
        carrierproxy._strike(proxy, container, "swap.txt")
    gone = carrierproxy._swap(proxy, container, "swap.txt", "two", "four")

    # assert: and nothing of it stays
    assert (same, changed, gone, left) == (True, False, False, "two")
    assert "swap" not in carrierproxy._inside(proxy, container, ["ls", carrierproxy.ROUTES])[1]


@pytest.mark.parametrize("how", ["written", "replaced", "removed"])
def test_a_route_file_changes_only_when_nobody_else_holds_the_lock(lab, how) -> None:
    # arrange: somebody holds it for 4 s
    stack, _, names, _ = lab
    proxy = stack(names["proxy"])
    container = carrierproxy._running(proxy)
    carrierproxy._write(proxy, container, "lock.txt", "one")
    carrierproxy._inside(proxy, container, ["sh", "-c", 'flock "$0" sleep 4 >/dev/null 2>&1 &', carrierproxy.ROUTES])
    began = time.monotonic()

    # act
    try:
        {"written": lambda: carrierproxy._write(proxy, container, "lock.txt", "two"),
         "replaced": lambda: carrierproxy._swap(proxy, container, "lock.txt", "one", "two"),
         "removed": lambda: carrierproxy._strike(proxy, container, "lock.txt")}[how]()
        took = time.monotonic() - began
    finally:
        carrierproxy._strike(proxy, container, "lock.txt")

    # assert
    assert 2 < took < 10


def test_a_teardown_frees_the_name_and_the_others_stay(lab) -> None:
    # arrange
    stack, ports, names, where = lab
    proxy, lan = stack(names["proxy"]), _lan()

    # act
    freed = carrierproxy.withdraw(proxy, "p", "prod")

    # assert
    assert freed == "plain.lan"
    assert carrierproxy._until(lambda: _ask(ports["http"], "plain.lan", lan)[0] == 404, 15)
    assert "Name: own-certificate" in _ask_tls(ports["https"], "safe.lan", where / "c", lan)


def test_the_names_outlive_the_proxys_stack(lab) -> None:
    # arrange
    stack, ports, names, where = lab
    proxy = stack(names["proxy"])

    # act
    portainer.remove(proxy)
    carrierproxy.install(proxy)

    # assert
    assert "Name: own-certificate" in _ask_tls(ports["https"], "safe.lan", where / "c", _lan())
