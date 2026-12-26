"""The shared proxy of a carrier (si#1338): what a manifest may write, what is rendered, and the order of the commands.

What the proxy itself does with a route is measured in `test_carrierproxy_e2e.py`; nothing here claims it.

AAA throughout.
"""
from __future__ import annotations

import json

import pytest
import yaml

from simplon.adapters import carrierproxy, portainer
from simplon.adapters.carrierproxy import Route
from simplon.manifest import context, deployment, environments
from simplon.model import carrierspec
from simplon.tasks import carrier

ROUTE = Route("app.lan", "p", "prod", "app-prod", 8081, networks=("10.0.0.0/24",))
NAMED = {"host": "app.lan", "port": 8081, "networks": ["10.0.0.0/24"]}


def _document(proxy: object = None, carrier_proxy: bool = True, **more: dict) -> dict:
    prod = {"backend": "portainer", "carrier": "haus", "stack": "app-prod", "repository": {"url": "github.com/acme/app"}}
    if proxy is not None:
        prod["proxy"] = proxy
    haus: dict = {"portainer": {"url_from": "HAUS"}, **({"proxy": {}} if carrier_proxy else {})}
    return {"carriers": {"haus": haus}, "cd": {"default": "prod", "environments": {"prod": prod, **more}}}


def _prod(proxy: object, **more: dict) -> environments.Environment:
    return environments.parse_data(_document(proxy, **more)).environments["prod"]


# --- what a manifest may write ------------------------------------------------------------------------


def test_a_name_is_read_with_its_port_and_networks() -> None:
    # act / assert
    assert _prod(NAMED).proxy == environments.Proxy("app.lan", 8081, False, ("10.0.0.0/24",))
    assert _prod({"host": "App.LAN", "https_port": 8443, "networks": ["10.0.0.7"]}).proxy == environments.Proxy(
        "app.lan", 8443, True, ("10.0.0.7/32",))


def test_an_environment_and_a_carrier_without_the_block_have_no_proxy() -> None:
    # act / assert
    assert _prod(None).proxy is None
    assert not carrierspec.declared(_document(carrier_proxy=False))["haus"].proxy
    assert carrierspec.declared(_document())["haus"].proxy


@pytest.mark.parametrize("proxy, said", [
    ("app.lan", "must be a mapping"),
    ({**NAMED, "hostname": "x"}, "does not take hostname"),
    ({"port": 1}, "proxy: host:"), ({"host": "http://app.lan", "port": 1}, "proxy: host:"),
    ({"host": "app`) || Path(`/", "port": 1}, "proxy: host:"), ({"host": "10.0.0.7", "port": 1}, "proxy: host:"),
    ({"host": "app.lan"}, "neither"), ({"host": "app.lan", "port": 1, "https_port": 2}, "both"),
    ({"host": "app.lan", "port": "8081"}, "from 1 to 65535"), ({"host": "app.lan", "port": True}, "from 1 to 65535"),
    ({"host": "app.lan", "https_port": 70000}, "https_port"),
    ({**NAMED, "networks": "10.0.0.0/24"}, "must be a list"), ({**NAMED, "networks": []}, "must be a list"),
    ({**NAMED, "networks": None}, "must be a list"), ({**NAMED, "networks": ["10.0.0.1/24"]}, "is no network"),
])
def test_a_name_that_could_not_be_served_is_refused_at_load(proxy, said) -> None:
    # act / assert
    with pytest.raises(ValueError, match=said):
        _prod(proxy)


def test_an_empty_block_on_an_environment_is_refused_and_not_ignored() -> None:
    # arrange
    document = _document()
    document["cd"]["environments"]["prod"]["proxy"] = None

    # act / assert
    with pytest.raises(ValueError, match="must be a mapping with a `host:`"):
        environments.parse_data(document)


def test_a_name_needs_a_carrier_with_a_proxy_and_a_backend_that_registers_it() -> None:
    # arrange
    local = {"backend": "devcontainer", "carrier": "haus", "proxy": NAMED}
    homeless = {"backend": "theirs", "proxy": NAMED}

    # act / assert
    with pytest.raises(ValueError, match="carrier 'haus' has no proxy"):
        environments.parse_data(_document(NAMED, carrier_proxy=False))
    with pytest.raises(ValueError, match="only the kernel's `portainer` backend registers a name"):
        environments.parse_data(_document(dev=local))
    with pytest.raises(ValueError, match="no `carrier:`"):
        environments.parse_data(_document(dev=homeless))


def test_one_name_for_two_environments_is_refused_on_one_carrier_and_not_across_two() -> None:
    # arrange
    second = {"backend": "portainer", "carrier": "haus", "stack": "app-test",
              "repository": {"url": "github.com/acme/app"}, "proxy": {"host": "app.lan", "port": 8082}}
    elsewhere = _document(NAMED, test={**second, "carrier": "other"})
    elsewhere["carriers"]["other"] = {"portainer": {"url_from": "HAUS", "endpoint": 2}, "proxy": {}}

    # act / assert
    with pytest.raises(ValueError, match="'prod' and 'test' both claim the name app.lan"):
        environments.parse_data(_document(NAMED, test=second))
    assert len(environments.parse_data(elsewhere).environments) == 2


def test_a_carriers_proxy_needs_its_portainer_and_takes_no_key() -> None:
    # arrange
    alone = {"proxmox": {"node": "n", "kind": "lxc"}, "proxy": {}}

    # act / assert
    with pytest.raises(ValueError, match="no `portainer:`"):
        carrierspec.declared({"carriers": {"haus": alone}})
    with pytest.raises(ValueError, match="does not take port - it takes no key"):
        carrierspec.declared({"carriers": {"haus": {"portainer": {"url_from": "H"}, "proxy": {"port": 81}}}})
    with pytest.raises(ValueError, match="proxy: {}"):
        carrierspec.declared({"carriers": {"haus": {"portainer": {"url_from": "H"}, "proxy": None}}})


# --- what is rendered ---------------------------------------------------------------------------------


@pytest.mark.parametrize("route", [ROUTE, ROUTE._replace(https=True), ROUTE._replace(networks=())])
def test_a_route_file_is_valid_and_says_who_claims_the_name(route) -> None:
    # act
    text = carrierproxy.rendered(route)
    config = yaml.safe_load(text)

    # assert
    assert carrierproxy.claimed(text) == route
    assert set(config) == ({"tcp", "http"} if route.https else {"http"})
    limited = [name for kind in config.values() for name in kind.get("middlewares", {}) if name.endswith("-networks")]
    assert len(limited) == (len(config) if route.networks else 0)
    for kind in config.values():
        (router,) = kind["routers"].values()
        assert [m for m in router.get("middlewares", []) if m.endswith("-networks")] == limited[:1]


def test_a_changed_route_has_another_router_and_the_same_file() -> None:
    # arrange
    wider = ROUTE._replace(networks=())

    # act / assert
    assert wider.file == ROUTE.file and wider.router != ROUTE.router
    assert ROUTE._replace(product="p-prod", environment="x").file != ROUTE._replace(product="p", environment="prod-x").file


def test_a_name_is_held_by_another_environment_or_a_foreign_file_and_never_by_itself() -> None:
    # arrange
    other = ROUTE._replace(product="other")
    foreign = "http: {routers: {x: {rule: 'Host(`app.lan`)'}}}\n"

    # act / assert
    assert carrierproxy.holder({ROUTE.file: carrierproxy.rendered(ROUTE)}, ROUTE) == ""
    assert carrierproxy.holder({other.file: carrierproxy.rendered(other)}, ROUTE) == "other prod (stack app-prod)"
    assert "hand.yml" in carrierproxy.holder({"hand.yml": foreign}, ROUTE)
    assert carrierproxy.holder({"hand.yml": foreign}, ROUTE._replace(host="b.lan")) == ""
    assert carrierproxy.claimed("# simplon: {}\n") is None


def test_the_proxys_stack_is_on_the_hosts_network_and_its_api_on_loopback() -> None:
    # act
    proxy = yaml.safe_load(carrierproxy.compose())["services"]["proxy"]

    # assert
    assert proxy["network_mode"] == "host" and proxy["image"] == carrierproxy.IMAGE
    assert f"--entrypoints.traefik.address=127.0.0.1:{carrierproxy.API_PORT}" in proxy["command"]


# --- the port behind the name -------------------------------------------------------------------------


@pytest.mark.parametrize("bindings, said", [
    ([("127.0.0.1", 8081)], ""), ([("127.0.0.1", 8081), ("0.0.0.0", 9000)], ""),
    ([("0.0.0.0", 8081)], "is open on 0.0.0.0"), ([("::", 8081), ("127.0.0.1", 8081)], "is open on ::"),
    ([("", 8081)], "every address"), ([("10.0.0.7", 8081)], "open on 10.0.0.7"),
    ([], "would lead nowhere"), ([("127.0.0.1", 8082)], "would lead nowhere")])
def test_a_port_is_registered_only_when_it_is_published_on_loopback_alone(monkeypatch, bindings, said) -> None:
    # arrange
    ports = [{"IP": ip, "PublicPort": port, "Type": "tcp"} for ip, port in bindings]
    monkeypatch.setattr(portainer, "_docker_json", lambda *a, **k: [{"Id": "x", "Ports": ports}])
    target = portainer.PortainerTarget("https://portainer.local", "t", 3, "app-prod")

    # act / assert
    if said:
        with pytest.raises(carrierproxy.ProxyError, match=said):
            carrierproxy.closed(target, ROUTE)
    else:
        carrierproxy.closed(target, ROUTE)


# --- the order of the commands ------------------------------------------------------------------------


@pytest.fixture
def calls(monkeypatch, tmp_path):
    """The backend on a product whose manifest is written here; every reach outside is recorded, none is made."""
    seen: list[str] = []

    def write(proxy: object, carrier_proxy: bool = True) -> environments.Environment:
        document = _document(proxy, carrier_proxy)
        (tmp_path / "p.yaml").write_text(json.dumps(document), encoding="utf-8")
        return environments.parse_data(document).environments["prod"]

    monkeypatch.setattr(context, "_current", context.ProductContext("p", tmp_path, tmp_path / "p.yaml"))
    monkeypatch.setenv("HAUS_URL", "https://portainer.local")
    monkeypatch.setenv("HAUS_TOKEN", "t")
    monkeypatch.setattr(portainer, "check_registry_access", lambda *a: None)
    monkeypatch.setattr(portainer, "deploy_from_repository", lambda *a, **k: seen.append("stack") or "created")
    monkeypatch.setattr(portainer, "find_stack", lambda target: {"Id": 1})
    monkeypatch.setattr(portainer, "remove", lambda target: seen.append(f"remove {target.stack_name}") or "removed")
    monkeypatch.setattr(carrierproxy, "check", lambda target, route: seen.append(f"check {target.stack_name}"))
    monkeypatch.setattr(carrierproxy, "closed", lambda target, route: seen.append(f"closed {target.stack_name}"))
    monkeypatch.setattr(carrierproxy, "register", lambda target, route: seen.append(f"register {route.host}"))
    monkeypatch.setattr(carrierproxy, "withdraw", lambda target, product, env: seen.append(f"free {product} {env}") or "")
    return write, seen


def _deploy(env: environments.Environment) -> int:
    return portainer.PortainerBackend().deploy(env, deployment.Version(selector="1.4.0", tag="1.4.0", builds=False))


def test_up_checks_the_name_first_and_registers_it_last(calls) -> None:
    # arrange
    write, seen = calls

    # act
    rc = _deploy(write(NAMED))

    # assert
    assert rc == 0 and seen == [f"check {carrierproxy.STACK}", "stack", "closed app-prod", "register app.lan"]


def test_a_name_somebody_holds_leaves_the_stack_untouched(calls, monkeypatch) -> None:
    # arrange
    write, seen = calls

    def held(target, route):
        raise carrierproxy.ProxyError("the name belongs to other prod")
    monkeypatch.setattr(carrierproxy, "check", held)

    # act
    try:
        rc = _deploy(write(NAMED))
    except portainer.PortainerError:
        rc = 1

    # assert
    assert rc != 0 and seen == []


def test_an_open_port_writes_no_route(calls, monkeypatch) -> None:
    # arrange
    write, seen = calls

    def opened(target, route):
        raise carrierproxy.ProxyError("open")
    monkeypatch.setattr(carrierproxy, "closed", opened)

    # act
    try:
        rc = _deploy(write(NAMED))
    except portainer.PortainerError:
        rc = 1

    # assert
    assert rc != 0 and seen == [f"check {carrierproxy.STACK}", "stack"]


def test_an_environment_without_a_name_frees_an_older_one_and_one_without_a_proxy_asks_nothing(calls) -> None:
    # arrange
    write, seen = calls

    # act
    _deploy(write(None))
    with_proxy, seen[:] = list(seen), []
    _deploy(write(None, carrier_proxy=False))

    # assert
    assert with_proxy == ["stack", "free p prod"] and seen == ["stack"]


def test_down_frees_the_name_after_the_stack_is_gone_and_not_when_it_stayed(calls, monkeypatch) -> None:
    # arrange
    write, seen = calls
    env = write(NAMED)

    # act
    portainer.PortainerBackend().destroy(env)
    gone, seen[:] = list(seen), []

    def stays(target):
        raise portainer.PortainerError("HTTP 500")
    monkeypatch.setattr(portainer, "remove", stays)
    with pytest.raises(portainer.PortainerError):
        portainer.PortainerBackend().destroy(env)
    kept, seen[:] = list(seen), []
    monkeypatch.setattr(portainer, "find_stack", lambda target: None)
    with pytest.raises(portainer.PortainerError):
        portainer.PortainerBackend().destroy(env)

    # assert
    assert gone == ["remove app-prod", "free p prod"]
    assert kept == [] and seen == ["free p prod"]


def test_status_shows_the_name(calls, monkeypatch) -> None:
    # arrange
    write, _ = calls
    monkeypatch.setattr(portainer, "describe", lambda target: "app-prod: stack 1")
    monkeypatch.setattr(carrierproxy, "state", lambda target, route: route.said())

    # act / assert
    assert portainer.PortainerBackend().status(write(NAMED)) == (
        "app-prod: stack 1\nhttp://app.lan -> 127.0.0.1:8081, from 10.0.0.0/24")
    assert portainer.PortainerBackend().status(write(None)) == "app-prod: stack 1"


# --- deploy:carrier -----------------------------------------------------------------------------------


def test_deploy_carrier_sets_the_proxy_up_in_a_portainer_somebody_else_built(calls, monkeypatch) -> None:
    # arrange
    write, seen = calls
    write(NAMED)
    monkeypatch.setattr(carrierproxy, "install", lambda target: seen.append(f"install {target.stack_name}") or "created")

    # act / assert
    assert carrier.up("prod") == 0 and seen == [f"install {carrierproxy.STACK}"]


def test_without_a_token_yet_the_phase_is_red_and_asks_for_a_second_run(calls, monkeypatch, capsys) -> None:
    # arrange
    write, seen = calls
    write(NAMED)
    monkeypatch.delenv("HAUS_TOKEN")
    monkeypatch.setattr(carrierproxy, "install", lambda target: seen.append("install"))

    # act
    rc = carrier.up("prod")
    printed = capsys.readouterr()

    # assert
    assert rc != 0 and seen == []
    assert "run this command again" in printed.out + printed.err
