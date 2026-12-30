"""The shared proxy of a carrier (si#1338): what a manifest may write, what is rendered, and the order of the commands.

What the proxy itself does with a route is measured in `test_carrierproxy_e2e.py`; nothing here claims it.

AAA throughout.
"""
from __future__ import annotations

import functools
import io
import hashlib
import subprocess
import json
from datetime import datetime, timedelta, timezone
import urllib.error

import pytest
import yaml

from simplon.adapters import carrierproxy, portainer
from simplon.adapters.carrierproxy import Route
from simplon.manifest import context, deployment, environments
from simplon.manifest.environments import Login
from simplon.model import carrierspec
from simplon.model.carrierspec import Certificates
from simplon.tasks import carrier

ROUTE = Route("app.lan", "p", "prod", "app-prod", 8081, networks=("10.0.0.0/24",))
WITHDRAW = carrierproxy.withdraw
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
    ({**NAMED, "networks": ["fe80::1%eth0"]}, "interface"),
    ({**NAMED, "https": "yes"}, "proxy: https:"), ({"host": "app.lan", "https_port": 1, "https": True}, "`https_port:`"),
    ({"host": "app", "port": 1, "https": True}, "needs a public name"),
    ({**NAMED, "paths": {}}, "such as `{/api: 8082}`"), ({**NAMED, "paths": ["/api"]}, "such as `{/api: 8082}`"),
    ({"host": "app.lan", "https_port": 1, "paths": {"/api": 2}}, "names `paths:` and `https_port:`"),
    ({"host": "app.lan", "https_port": 1, "login": {"path": "/a"}}, "names `login:` and `https_port:`"),
    ({**NAMED, "login": {}}, "with a `path:`"), ({**NAMED, "login": None}, "with a `path:`"),
    ({**NAMED, "login": {"path": "/a", "except": ["/b"]}}, "does not take except"),
    ({**NAMED, "login": {"path": "a"}}, "is no path such as"), ({**NAMED, "login": {"path": "/a", "open": ["/"]}}, "is no path"),
    ({**NAMED, "login": {"path": "/a", "open": "/b"}}, "must be a list"),
    ({**NAMED, "login": {"path": "/a", "open": None}}, "must be a list"),
    ({**NAMED, "login": {"path": "/a", "headers": ["X_User"]}}, "is no header such as"),
    ({**NAMED, "login": {"path": "/a", "may_be_off": "yes"}}, "must be true or false"),
    ({**NAMED, "paths": {"/api": 0}}, "from 1 to 65535"),
    *(({**NAMED, "paths": {path: 1}}, "is no path such as") for path in (
        "/", "api", "/api/", "/api/*", "/a//b", "/a/../b", "/./a", "/a`) || Path(`/b", "/a%2fb", "/a b", 7)),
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


def test_a_carriers_proxy_needs_its_portainer_and_takes_no_unknown_key() -> None:
    # arrange
    alone = {"proxmox": {"node": "n", "kind": "lxc"}, "proxy": {}}

    # act / assert
    with pytest.raises(ValueError, match="no `portainer:`"):
        carrierspec.declared({"carriers": {"haus": alone}})
    with pytest.raises(ValueError, match="does not take port"):
        carrierspec.declared({"carriers": {"haus": {"portainer": {"url_from": "H"}, "proxy": {"port": 81}}}})
    with pytest.raises(ValueError, match="proxy: {}"):
        carrierspec.declared({"carriers": {"haus": {"portainer": {"url_from": "H"}, "proxy": None}}})


CERTIFICATES = Certificates("cloudflare", ("CF_DNS_API_TOKEN",))


def _certified(block: object) -> "Certificates | None":
    spec = {"portainer": {"url_from": "H"}, "proxy": {"certificates": block}}
    return carrierspec.declared({"carriers": {"haus": spec}})["haus"].certificates


def test_a_carrier_says_how_its_proxy_gets_certificates_and_says_nothing_by_default() -> None:
    # act / assert
    assert _certified({"dns_provider": "cloudflare", "dns_variables": ["CF_DNS_API_TOKEN"]}) == CERTIFICATES
    assert carrierspec.declared(_document())["haus"].certificates is None


@pytest.mark.parametrize(("block", "said"), [
    (None, "must be a mapping"), ({}, "`dns_provider:` must be the name"), ({"dns_provider": "a b"}, "`dns_provider:` must"),
    ({"dns_provider": "x", "token": "hunter2"}, "does not take token"),
    ({"dns_provider": "x", "dns_variables": "A"}, "must be a list with the names"),
    ({"dns_provider": "x", "dns_variables": ["hunter2-"]}, "never the token itself"),
    ({"dns_provider": "x", "staging": "yes"}, "must be true or false"),
    ({"dns_provider": "x", "wait": "60"}, "number of seconds"), ({"dns_provider": "x", "wait": -1}, "number of seconds"),
])
def test_certificates_nobody_could_get_are_refused_without_repeating_a_token(block, said) -> None:
    # act
    with pytest.raises(ValueError, match=said) as refused:
        _certified(block)

    # assert
    assert "hunter2" not in str(refused.value)


def test_deploy_carrier_reads_what_the_provider_is_told() -> None:
    # arrange
    document = _document()
    document["carriers"]["haus"]["proxy"] = {"certificates": {"dns_provider": "cloudflare", "dns_variables": ["CF_DNS_API_TOKEN"]}}

    # act / assert
    assert carrier.variable_roles(document) == {"HAUS_URL": "plain", "HAUS_TOKEN": "secret", "CF_DNS_API_TOKEN": "secret"}


# --- what is rendered ---------------------------------------------------------------------------------


@pytest.mark.parametrize("route", [ROUTE, ROUTE._replace(https=True), ROUTE._replace(networks=()), ROUTE._replace(certified=True)])
def test_a_route_file_is_valid_and_says_who_claims_the_name(route) -> None:
    # act
    text = carrierproxy.rendered(route)
    config = yaml.safe_load(text)

    # assert
    assert carrierproxy.claimed(text) == route
    options = config.pop("tls", None)
    assert (options is not None) is route.certified and set(config) == ({"tcp", "http"} if route.https else {"http"})
    limited = [name for kind in config.values() for name in kind.get("middlewares", {}) if name.endswith("-networks")]
    assert len(limited) == (len(config) if route.networks else 0)
    for kind in config.values():
        for router in kind["routers"].values():
            assert [m for m in router.get("middlewares", []) if m.endswith("-networks")] == limited[:1]


def test_each_path_leads_to_its_port_and_the_longest_one_wins() -> None:
    # arrange
    route = ROUTE._replace(certified=True, paths=(("/api", 8082), ("/api/docs", 8083), ("/static", 8081)))

    # act
    config = yaml.safe_load(carrierproxy.rendered(route))["http"]

    # assert: every one of them has the certificate and the networks
    opened = {name: one for name, one in config["routers"].items() if one["entryPoints"] == ["websecure"]}
    ordered = sorted(opened.values(), key=lambda one: -one["priority"])
    assert [config["services"][one["service"]]["loadBalancer"]["servers"][0]["url"][-4:] for one in ordered] == [
        "8083", "8081", "8082", "8081"]
    assert "(Path(`/api`) || PathPrefix(`/api/`))" in ordered[2]["rule"]
    assert all(one["tls"] and one["middlewares"] and "Host(`app.lan`)" in one["rule"] for one in opened.values())
    assert [route.leads(path) for path in ("/", "/apis", "/api", "/api/x", "/api/docs/x")] == [8081, 8081, 8082, 8082, 8083]
    assert carrierproxy.claimed(carrierproxy.rendered(route)) == route


def test_a_login_is_asked_on_every_router_but_the_open_ones() -> None:
    # arrange
    proxy = _prod({**NAMED, "paths": {"/api": 8082, "/open/docs": 8083}, "login": {
        "path": "/api/check", "open": ["/open"], "headers": ["X-User-Id", "Cookie"]}}).proxy
    assert proxy is not None
    route = ROUTE._replace(paths=proxy.paths, login=proxy.login)

    # act
    config = yaml.safe_load(carrierproxy.rendered(route))["http"]

    # assert: the caller's own headers go on each of them, before the login is asked
    kinds = {one["rule"].removeprefix("Host(`app.lan`)"): [name.rsplit("-", 1)[1] for name in one["middlewares"]]
             for one in sorted(config["routers"].values(), key=lambda one: one["priority"])}
    plain = " && !PathRegexp(`[%;\\\\]|[^ -~]`)"
    assert kinds == {
        "": ["networks", "cleanasked", "login"],
        " && (Path(`/api`) || PathPrefix(`/api/`))": ["networks", "cleanasked", "login"],
        " && (Path(`/open`) || PathPrefix(`/open/`))" + plain: ["networks", "clean"],
        " && (Path(`/open/docs`) || PathPrefix(`/open/docs/`))": ["networks", "cleanasked", "login"],
        " && (Path(`/open/docs`) || PathPrefix(`/open/docs/`))" + plain: ["networks", "clean"]}
    assert config["middlewares"][f"{route.router}-login"]["forwardAuth"]["address"] == "http://127.0.0.1:8082/api/check"
    taken = {kind: set(config["middlewares"][f"{route.router}-{kind}"]["headers"]["customRequestHeaders"])
             for kind in ("clean", "cleanasked")}
    assert taken["clean"] - taken["cleanasked"] == {"Cookie"}, "the login needs it to know who asks"
    assert {"X-User-Id", "X_User-Id", "X-User_Id", "X_User_Id", "X-Forwarded-User", "X_Forwarded_User", "Forwarded"} < taken["cleanasked"]
    assert carrierproxy.claimed(carrierproxy.rendered(route)) == route


def test_a_claim_of_an_earlier_kernel_is_read_and_is_the_same_route() -> None:
    # arrange: what 0.89.0 to 0.94.0 wrote
    first, _, rest = carrierproxy.rendered(ROUTE).partition("\n")
    old = json.loads(first.removeprefix("# simplon: "))
    del old["certified"], old["paths"], old["login"]

    # act / assert
    assert carrierproxy.claimed(f"# simplon: {json.dumps(old)}\n{rest}") == ROUTE


def test_a_changed_route_has_another_router_and_the_same_file() -> None:
    # arrange
    wider = ROUTE._replace(networks=())

    # act / assert
    assert wider.file == ROUTE.file and wider.router != ROUTE.router
    assert ROUTE._replace(product="p-prod", environment="x").file != ROUTE._replace(product="p", environment="prod-x").file


def _shut(text: str) -> bool:
    return json.loads(text.partition("\n")[0].removeprefix("# simplon: ")).get("shut") is True


class Proxy:
    """The proxy's container, answering as the real one did in the e2e: files, `rm`, and Traefik's router API.
    `deaf` is a proxy that keeps what it loaded, as one with a broken file in its directory does."""

    def __init__(self, monkeypatch, routes: "list[Route] | tuple" = (), deaf: bool = False, **more: str) -> None:
        self.files = {**{route.file: carrierproxy.rendered(route) for route in routes}, **more}
        self.loaded = {} if deaf and not routes else dict(self.files)
        self.deaf = deaf
        self.moments: "list[dict[str, str]]" = [dict(self.files)]
        monkeypatch.setattr(carrierproxy, "_container", lambda target: ("c", "running"))
        monkeypatch.setattr(carrierproxy, "files", lambda target, container: dict(self.files))
        monkeypatch.setattr(carrierproxy, "_write", self._write)
        self.brought: "dict[str, str]" = {}
        monkeypatch.setattr(portainer, "write_inside", lambda target, container, directory, name, text:
                            self.brought.__setitem__(f"{directory}/{name}", text))
        monkeypatch.setattr(carrierproxy, "_inside", self._inside)
        monkeypatch.setattr(carrierproxy, "LOAD_S", 0.0)
        monkeypatch.setattr(portainer, "stack_text", lambda target: carrierproxy.compose())
        monkeypatch.setattr(portainer, "_container_log", lambda *a: "2026 ERR broken.yml: yaml: line 1")

    def _write(self, target, container, file, text) -> None:
        self.files[file] = text
        self._take_over()

    def _take_over(self) -> None:
        self.moments.append(dict(self.files))
        if not self.deaf:
            self.loaded = dict(self.files)

    def _inside(self, target, container, argv) -> "tuple[int, str]":
        if argv[0] == "flock":
            argv = argv[2:]
        if argv[0] == "sh" and argv[2] == carrierproxy._ALL_OF:
            argv = ["rm", argv[-1]]
        if argv[0] == "sh":  # `_swap`; its real script runs in the test below and in the e2e
            new, file, was = argv[4], argv[5].rsplit("/", 1)[-1], argv[6]
            text = self.brought.pop(new)
            if file not in self.files or hashlib.sha256(self.files[file].encode()).hexdigest() != was:
                return 3, ""
            self._write(target, container, file, text)
            return 0, ""
        if argv[0] == "rm":
            self.files.pop(argv[-1].rsplit("/", 1)[-1], None)
            self._take_over()
            return 0, ""
        path = argv[-1].split("/api/", 1)[1]
        kind = path.split("/")[0]
        names = [name for text in self.loaded.values() for name in (yaml.safe_load(text).get(kind) or {}).get("routers", {})]
        if "/routers/" in path:
            wanted = path.rsplit("/", 1)[-1].removesuffix("@file")
            return (0, '{"status":"enabled"}') if wanted in names else (1, "404")
        return 0, json.dumps([{"name": f"{name}@file", "status": "enabled"} for name in names])


TARGET = portainer.PortainerTarget("https://portainer.local", "t", 3, carrierproxy.STACK)


def test_a_name_is_held_by_another_environment_or_a_foreign_file_and_never_by_itself(monkeypatch) -> None:
    # arrange
    elsewhere = ROUTE._replace(port=9999)
    foreign = "http: {routers: {x: {rule: 'Host(`app.lan`)'}}}\n"

    # act / assert
    Proxy(monkeypatch, [ROUTE])
    carrierproxy.check(TARGET, ROUTE)
    Proxy(monkeypatch, [ROUTE._replace(product="other")])
    with pytest.raises(carrierproxy.ProxyError, match=r"app.lan belongs to other prod \(stack app-prod\)"):
        carrierproxy.check(TARGET, elsewhere)
    Proxy(monkeypatch, **{"hand.yml": foreign})
    with pytest.raises(carrierproxy.ProxyError, match="hand.yml"):
        carrierproxy.check(TARGET, ROUTE)
    carrierproxy.check(TARGET, ROUTE._replace(host="b.lan"))
    assert carrierproxy.claimed("# simplon: {}\n") is None


def test_a_port_another_name_leads_to_is_refused_before_and_after_the_deployment(monkeypatch) -> None:
    # arrange: a stack removed by hand left its route behind, and a new environment takes its port
    old = Route("old.lan", "other", "prod", "other-prod", ROUTE.port)

    # act / assert
    Proxy(monkeypatch, [old])
    with pytest.raises(carrierproxy.ProxyError, match=r"port 8081 .*old.lan.* other prod.*deploy:down"):
        carrierproxy.check(TARGET, ROUTE)
    late = Proxy(monkeypatch, [old])
    with pytest.raises(carrierproxy.ProxyError, match="old.lan"):
        carrierproxy.register(TARGET, ROUTE)
    assert set(late.files) == {old.file}
    Proxy(monkeypatch, **{"hand.yml": "http: {services: {x: {url: 'http://localhost:8081/'}}}\n"})
    with pytest.raises(carrierproxy.ProxyError, match="hand.yml"):
        carrierproxy.check(TARGET, ROUTE)
    Proxy(monkeypatch, [old._replace(port=80810)])
    carrierproxy.check(TARGET, ROUTE)


def test_a_port_behind_a_path_is_held_and_checked_like_the_other_one(monkeypatch) -> None:
    # arrange
    other = Route("api.lan", "q", "prod", "q-prod", 9000, paths=(("/api", 8081),))
    listed = [{"Id": "c", "Ports": [{"IP": "127.0.0.1", "PublicPort": 9000, "PrivatePort": 80, "Type": "tcp"},
                                    {"IP": "0.0.0.0", "PublicPort": 8081, "PrivatePort": 81, "Type": "tcp"}]}]
    monkeypatch.setattr(portainer, "_docker_json", lambda *a: listed)

    # act / assert
    assert "port 8081 is where the name app.lan of p prod" in carrierproxy.conflict(
        {ROUTE.file: carrierproxy.rendered(ROUTE)}, other)
    with pytest.raises(carrierproxy.ProxyError, match="port 8081 of stack .* is open on 0.0.0.0"):
        carrierproxy.closed(TARGET, other)


def test_a_name_is_free_only_when_the_proxy_has_let_it_go(monkeypatch) -> None:
    # arrange
    Proxy(monkeypatch, [ROUTE])
    assert carrierproxy.withdraw(TARGET, "p", "prod") == "app.lan"
    Proxy(monkeypatch, [ROUTE], deaf=True)

    # act / assert: red, and red again on a second run, which finds no file any more
    for _ in range(2):
        with pytest.raises(carrierproxy.ProxyError, match="still .*broken.yml"):
            carrierproxy.withdraw(TARGET, "p", "prod")


def test_the_status_says_whether_the_proxy_has_loaded_the_name(monkeypatch) -> None:
    # arrange
    Proxy(monkeypatch, [ROUTE])
    served = carrierproxy.state(TARGET, ROUTE)
    deaf = Proxy(monkeypatch, deaf=True)
    deaf.files[ROUTE.file] = carrierproxy.rendered(ROUTE)

    # act / assert
    assert served == ROUTE.said()
    assert "not loaded" in carrierproxy.state(TARGET, ROUTE) and "broken.yml" in carrierproxy.state(TARGET, ROUTE)


def test_the_proxys_stack_is_on_the_hosts_network_and_its_api_on_loopback() -> None:
    # act
    proxy = yaml.safe_load(carrierproxy.compose())["services"]["proxy"]

    # assert
    assert proxy["network_mode"] == "host" and proxy["image"] == carrierproxy.IMAGE
    assert f"--entrypoints.traefik.address=127.0.0.1:{carrierproxy.API_PORT}" in proxy["command"]


def test_a_proxy_nobody_asked_for_certificates_has_no_word_of_them() -> None:
    # act
    text = carrierproxy.compose()

    # assert: `proxy: {}` stays what it was
    assert "acme" not in text and "certificates" not in text and "environment" not in text


def test_each_side_keeps_its_certificates_apart_and_the_token_is_a_name() -> None:
    # act
    texts = [carrierproxy.compose(CERTIFICATES._replace(staging=staging)) for staging in (False, True)]

    # assert
    for text, side, kept in zip(texts, (carrierproxy.AUTHORITY, carrierproxy.STAGING_AUTHORITY), ("public", "staging")):
        proxy = yaml.safe_load(text)["services"]["proxy"]
        said = {part.removeprefix("--certificatesresolvers.public.acme.") for part in proxy["command"] if "acme" in part}
        assert said == {"dnschallenge.provider=cloudflare", "dnschallenge.propagation.delaybeforechecks=60",
                        "dnschallenge.propagation.disablechecks=true", f"caserver={side}", f"storage=/certificates/{kept}.json"}
        assert proxy["environment"] == {"CF_DNS_API_TOKEN": "${CF_DNS_API_TOKEN:?}"}


@pytest.fixture
def held(monkeypatch):
    """The proxy's stack in Portainer: its document and its values."""
    it: dict = {"text": None, "values": {}}

    def deploy(target, text, values, *, pull):
        assert not pull, "a proxy that is there would need the registry"
        it.update(text=text, values=portainer.written(values))
        return "stack updated"

    monkeypatch.setattr(portainer, "find_stack", lambda target: None if it["text"] is None else {
        "Id": 1, "Env": [{"name": name, "value": value} for name, value in it["values"].items()]})
    monkeypatch.setattr(portainer, "stack_text", lambda target: it["text"])
    monkeypatch.setattr(portainer, "deploy", deploy)
    monkeypatch.setattr(portainer, "_settled", lambda *_, **__: None)
    monkeypatch.setattr(carrierproxy, "_container", lambda target: ("c", "running"))
    monkeypatch.setattr(carrierproxy, "_inside", lambda *_: (0, ""))
    return it


def test_a_product_that_declares_no_certificates_leaves_those_of_the_carrier(held, monkeypatch) -> None:
    # arrange
    monkeypatch.setenv("CF_DNS_API_TOKEN", "the-token")
    carrierproxy.install(TARGET, CERTIFICATES)
    monkeypatch.delenv("CF_DNS_API_TOKEN")
    before = dict(held)

    # act
    carrierproxy.install(TARGET)

    # assert
    assert held == before and held["values"] == {"CF_DNS_API_TOKEN": "the-token"} and "the-token" not in held["text"]


def test_a_value_is_written_for_compose_once(held, monkeypatch) -> None:
    # arrange
    monkeypatch.setenv("CF_DNS_API_TOKEN", "a$b$$c")

    # act: the second is a product that declares nothing, and must not double it again
    carrierproxy.install(TARGET, CERTIFICATES)
    carrierproxy.install(TARGET)

    # assert
    assert held["values"] == {"CF_DNS_API_TOKEN": "a$$b$$$$c"}
    monkeypatch.setenv("CF_DNS_API_TOKEN", "a #b")
    carrierproxy.install(TARGET, CERTIFICATES)
    assert held["values"] == {"CF_DNS_API_TOKEN": '"a #b"'}


@pytest.mark.parametrize("other", [{"dns_provider": "route53"}, {"dns_variables": ("OTHER",)}, {"staging": True}])
def test_another_way_to_certificates_is_refused_while_other_products_rest_on_it(held, monkeypatch, tmp_path, other) -> None:
    # arrange
    monkeypatch.setattr(context, "_current", context.ProductContext("q", tmp_path, tmp_path / "q.yaml"))
    for name in ("CF_DNS_API_TOKEN", "OTHER"):
        monkeypatch.setenv(name, "x")
    carrierproxy.install(TARGET, CERTIFICATES)
    before = dict(held)
    names = {ROUTE.file: carrierproxy.rendered(ROUTE._replace(certified=True))}
    monkeypatch.setattr(carrierproxy, "files", lambda target, container: names)

    # act / assert: the owner of the names may, and so may anybody who says the same
    with pytest.raises(carrierproxy.ProxyError, match="nothing was changed.*dns_provider: cloudflare.*app.lan of p prod.*proxy: {}"):
        carrierproxy.install(TARGET, CERTIFICATES._replace(**other))
    assert held == before
    carrierproxy.install(TARGET, CERTIFICATES._replace(wait=5))
    monkeypatch.setattr(context, "_current", context.ProductContext("p", tmp_path, tmp_path / "p.yaml"))
    carrierproxy.install(TARGET, CERTIFICATES._replace(**other))


def test_a_token_that_is_not_set_is_named_before_anything_is_made(held, monkeypatch) -> None:
    # arrange
    monkeypatch.delenv("CF_DNS_API_TOKEN", raising=False)

    # act / assert
    with pytest.raises(carrierproxy.ProxyError, match="CF_DNS_API_TOKEN is not set"):
        carrierproxy.install(TARGET, CERTIFICATES)
    assert held["text"] is None


def test_a_certificate_asked_of_a_proxy_that_gets_none_is_refused_before_the_deployment(monkeypatch) -> None:
    # arrange
    Proxy(monkeypatch)
    monkeypatch.setattr(portainer, "stack_text", lambda target: carrierproxy.compose())

    # act / assert
    with pytest.raises(carrierproxy.ProxyError, match="nothing was deployed: app.lan is to have a certificate.*`proxy: cert"):
        carrierproxy.check(TARGET, ROUTE._replace(certified=True))
    carrierproxy.check(TARGET, ROUTE)


@pytest.mark.parametrize(("days", "trial", "said", "well"), [
    (60, False, "certificate until 20", True), (9, False, "days, so its renewal fails", False),
    (60, True, "no machine trusts it", False), (None, False, "NO CERTIFICATE, so nobody is answered", False)])
def test_what_is_said_of_a_certificate(days, trial, said, well) -> None:
    # arrange
    ends = None if days is None else datetime.now(timezone.utc) + timedelta(days=days, hours=1)

    # act
    shown = carrierproxy.Certificate(ends, trial)

    # assert
    assert said in shown.said() and shown.well is well


LOGIN = Login("/check")


@pytest.mark.parametrize(("there", "declared", "expected"), [
    ({}, {"login": LOGIN}, "shut"), ({"login": LOGIN}, {"login": Login("/other")}, "shut"),
    ({"login": Login("/check", ("/a",))}, {"login": LOGIN}, "shut"),
    ({"login": LOGIN}, {"login": LOGIN, "port": 9}, "shut"), ({"login": LOGIN}, {"login": LOGIN, "paths": (("/check", 9),)}, "shut"),
    ({"login": LOGIN}, {"login": LOGIN, "paths": (("/api", 9),)}, "shut"), ({}, {"port": 9}, "as it was"),
    ({"networks": ()}, {}, "narrower"), ({"networks": ("10.0.0.0/8",)}, {}, "narrower"),
    ({"networks": ("10.0.0.0/25", "10.0.0.128/25")}, {}, "as it was"), ({"networks": ("10.0.0.7/32",)}, {}, "as it was"),
    ({"networks": ("fd00::/8",)}, {}, "narrower"), ({"login": LOGIN}, {}, "as it was"), ({}, {"networks": ()}, "as it was"),
])
def test_a_stricter_route_holds_before_the_stack_is_touched(monkeypatch, there, declared, expected) -> None:
    # arrange
    standing, route = ROUTE._replace(**there), ROUTE._replace(**declared)
    proxy = Proxy(monkeypatch, [standing])

    # act
    changed = carrierproxy.tighten(TARGET, route)

    # assert: a narrower one goes on leading to what runs now
    now = proxy.loaded[ROUTE.file]
    assert changed is (expected != "as it was")
    assert _shut(now) is (expected == "shut")
    if expected == "narrower":
        assert carrierproxy.claimed(now) == standing._replace(networks=route.networks)
    if expected == "shut":
        assert "SHUT, nobody passes" in carrierproxy.state(TARGET, route) and "127.0.0.1" not in now
        assert carrierproxy.tighten(TARGET, route), "the next red run has to say it again"


@pytest.mark.parametrize(("status", "off", "passes"), [
    (200, False, "nobody"), (204, False, "nobody"), (204, True, "everybody"), (302, False, "asked"), (401, True, "asked"),
    (403, False, "asked"), (0, False, "nobody"), (502, False, "nobody"), (404, False, "nobody"), (0, True, "asked"), (502, True, "asked")])
def test_a_name_opens_only_after_its_login_was_seen_refusing(monkeypatch, capsys, status, off, passes) -> None:
    # arrange
    route = ROUTE._replace(login=LOGIN._replace(may_be_off=off))
    proxy = Proxy(monkeypatch, [route])
    monkeypatch.setattr(carrierproxy, "_login_says", lambda *_: status)
    monkeypatch.setattr(carrierproxy, "LOGIN_S", 0.0)

    # act
    if passes == "nobody":
        with pytest.raises(carrierproxy.ProxyError, match="to somebody who has not signed in.*nobody passes") as refused:
            carrierproxy.register(TARGET, route)
        assert ("asked for 0s; the next `deploy:up` asks again" in str(refused.value)) is (status not in (200, 204))
        assert "GET 127.0.0.1:8081/check" in str(refused.value)
    else:
        carrierproxy.register(TARGET, route)
    printed = "".join(capsys.readouterr())
    line, well = carrierproxy.standing(TARGET, route)

    # assert
    assert _shut(proxy.loaded[ROUTE.file]) is (passes == "nobody")
    assert ("may_be_off" in printed) is off and ("may_be_off" in line) is off and well is (passes != "nobody")


@pytest.fixture
def no_certificate(monkeypatch):
    """A carrier whose certificates are those named here; whoever asks for another one gets none."""
    there: "set[str]" = set()
    monkeypatch.setattr(carrierproxy, "certificate", lambda proxy, container, host: carrierproxy.Certificate(
        datetime.now(timezone.utc) + timedelta(days=60) if host in there else None))
    monkeypatch.setattr(carrierproxy, "arranged", lambda _: None)
    monkeypatch.setattr(carrierproxy, "CERTIFICATE_S", 0.0)
    monkeypatch.setattr(carrierproxy, "unknown_here", lambda _: "")
    monkeypatch.setattr(carrierproxy, "_login_says", lambda *_: 401)
    return there


def test_while_a_new_name_waits_both_are_held_and_nobody_else_gets_one(monkeypatch, no_certificate) -> None:
    # arrange
    old, new = ROUTE._replace(https=True, certified=True), ROUTE._replace(host="new.lan", https=True, certified=True)
    proxy = Proxy(monkeypatch, [old])
    held: "list[str]" = []
    monkeypatch.setattr(carrierproxy, "_secured", lambda *_: held.extend(
        carrierproxy.conflict(proxy.files, ROUTE._replace(host=host, product="q", port=1)) for host in ("app.lan", "new.lan")))

    # act
    carrierproxy.register(TARGET, new)

    # assert
    assert len(held) == 2 and "app.lan belongs to" in held[0] and "new.lan belongs to" in held[1]
    assert proxy.files == {new.file: carrierproxy.rendered(new)}


@pytest.mark.parametrize("taken", ["before", "while", "never"])
def test_a_name_that_somebody_else_holds_by_then_does_not_come_back(monkeypatch, no_certificate, taken) -> None:
    # arrange: another environment writes its route beside this one, as a second run at the same time does
    old, new = ROUTE._replace(https=True, certified=True), ROUTE._replace(host="new.lan", https=True, certified=True)
    other = ROUTE._replace(product="q", port=1)
    proxy = Proxy(monkeypatch, [old])
    write = proxy._write

    def racing(target, container, file, text) -> None:
        if taken == "before":
            proxy.files[other.file] = carrierproxy.rendered(other)
        write(target, container, file, text)

    def none(*_) -> None:
        if taken == "while":
            proxy.files[other.file] = carrierproxy.rendered(other)
        raise carrierproxy.ProxyError("no certificate")
    monkeypatch.setattr(carrierproxy, "_write", racing)
    monkeypatch.setattr(carrierproxy, "_secured", none)

    # act
    with pytest.raises(carrierproxy.ProxyError) as failed:
        carrierproxy.register(TARGET, new)

    # assert
    said = str(failed.value)
    if taken == "never":
        assert "goes on as it was" in said and proxy.files == {old.file: carrierproxy.rendered(old)}
    else:
        assert "belongs to somebody else by now" in said and set(proxy.files) == {other.file}


CERTIFIED = ROUTE._replace(https=True, certified=True)
GUARDED = CERTIFIED._replace(login=LOGIN)


@pytest.mark.parametrize("certificate", [True, False])
@pytest.mark.parametrize("declared", [
    ROUTE, ROUTE._replace(host="new.lan"), CERTIFIED, CERTIFIED._replace(host="new.lan"), GUARDED, GUARDED._replace(host="new.lan"),
    GUARDED._replace(port=8082), GUARDED._replace(paths=(("/check", 8083),)), CERTIFIED._replace(host="new.lan", networks=("10.1.0.0/16",))])
@pytest.mark.parametrize("before", [None, ROUTE, CERTIFIED, GUARDED])
def test_a_run_that_is_killed_at_any_moment_leaves_nothing_too_open_and_the_next_one_ends_it(
        monkeypatch, no_certificate, before, declared, certificate) -> None:
    # arrange
    proxy = Proxy(monkeypatch, [before] if before else [])
    if certificate:
        monkeypatch.setattr(carrierproxy, "_secured", lambda *_: no_certificate.add(declared.host))

    # act: a whole deployment, and every state of the files on its way
    carrierproxy.tighten(TARGET, declared)
    tightened = len(proxy.moments) - 1
    try:
        carrierproxy.register(TARGET, declared)
    except carrierproxy.ProxyError:
        assert declared.certified and not certificate
    moments = list(proxy.moments)
    ended = []
    for moment in moments:
        no_certificate.clear()
        after = Proxy(monkeypatch)
        after.files, after.loaded = dict(moment), dict(moment)
        monkeypatch.setattr(carrierproxy, "_secured", lambda *_: no_certificate.add(declared.host))
        carrierproxy.tighten(TARGET, declared)
        carrierproxy.register(TARGET, declared)
        ended.append(after.files)

    # assert
    assert ended == [{declared.file: carrierproxy.rendered(declared)}] * len(moments)
    for moment in moments[tightened:]:
        for text in moment.values():
            for claim in () if _shut(text) else carrierproxy.claims(text):
                assert claim.networks == declared.networks, "a network passes that may not"
                assert declared.login is None or claim._replace(host=declared.host) == declared, "another login decides"


@pytest.mark.parametrize(("declared", "left"), [
    (CERTIFIED._replace(host="new.lan"), CERTIFIED), (CERTIFIED._replace(host="third.lan"), CERTIFIED),
    (CERTIFIED._replace(host="new.lan", networks=("10.0.0.0/25",)), CERTIFIED._replace(networks=("10.0.0.0/25",))),
    (GUARDED._replace(host="new.lan"), None)])
def test_after_a_run_that_was_killed_while_two_names_stood_only_the_one_before_goes_on(monkeypatch, no_certificate, declared, left) -> None:
    # arrange
    proxy = Proxy(monkeypatch, [CERTIFIED])
    proxy.files[ROUTE.file] = carrierproxy._both(CERTIFIED._replace(host="new.lan"), CERTIFIED)

    # act
    carrierproxy.tighten(TARGET, declared)

    # assert
    now = proxy.files[ROUTE.file]
    assert _shut(now) if left is None else now == carrierproxy.rendered(left)


@pytest.mark.parametrize("shut", [True, False])
def test_a_state_in_between_is_not_well_and_says_what_ends_it(monkeypatch, no_certificate, shut) -> None:
    # arrange
    new = CERTIFIED._replace(host="new.lan")
    proxy = Proxy(monkeypatch, [CERTIFIED])
    proxy.files[new.file] = carrierproxy._shut(new) if shut else carrierproxy._both(new, CERTIFIED)
    proxy.loaded = dict(proxy.files)

    # act
    line, well = carrierproxy.standing(TARGET, new)

    # assert
    assert not well and "deploy:up" in line and ("SHUT" in line if shut else "app.lan" in line and "new.lan" in line)


# --- the port behind the name -------------------------------------------------------------------------


@pytest.mark.parametrize("bindings, said", [
    ([("127.0.0.1", 8081)], ""), ([("127.0.0.1", 8081), ("0.0.0.0", 9000)], ""),
    ([("0.0.0.0", 8081)], "is open on 0.0.0.0"), ([("::", 8081), ("127.0.0.1", 8081)], "is open on ::"),
    ([("", 8081)], "every address"), ([("10.0.0.7", 8081)], "open on 10.0.0.7"),
    ([], "would lead nowhere"), ([("127.0.0.1", 8082)], "would lead nowhere")])
def test_a_port_is_registered_only_when_it_is_published_on_loopback_alone(monkeypatch, bindings, said) -> None:
    # arrange
    ports = [_bound(ip, port, port) for ip, port in bindings]
    monkeypatch.setattr(portainer, "_docker_json", lambda *a, **k: [{"Id": "x", "Ports": ports}])
    target = portainer.PortainerTarget("https://portainer.local", "t", 3, "app-prod")

    # act / assert
    if said:
        with pytest.raises(carrierproxy.ProxyError, match=said):
            carrierproxy.closed(target, ROUTE)
    else:
        carrierproxy.closed(target, ROUTE)


def _listed(monkeypatch, *containers: dict) -> None:
    monkeypatch.setattr(portainer, "_docker_json", lambda *a, **k: list(containers))


def _bound(ip: str, public: int, private: int) -> dict:
    return {"IP": ip, "PublicPort": public, "PrivatePort": private, "Type": "tcp"}


def test_the_same_container_port_published_a_second_time_outside_is_refused(monkeypatch) -> None:
    # arrange
    inside, again, other = _bound("127.0.0.1", 8081, 80), _bound("0.0.0.0", 9000, 80), _bound("0.0.0.0", 9000, 443)

    # act / assert
    _listed(monkeypatch, {"Id": "x", "Ports": [inside, again]})
    with pytest.raises(carrierproxy.ProxyError, match="9000"):
        carrierproxy.closed(TARGET, ROUTE)
    _listed(monkeypatch, {"Id": "x", "Ports": [inside, other]})
    carrierproxy.closed(TARGET, ROUTE)


def test_a_container_on_the_hosts_network_is_named_in_a_warning(monkeypatch, capsys) -> None:
    # arrange
    _listed(monkeypatch, {"Id": "x", "Ports": [_bound("127.0.0.1", 8081, 80)]},
            {"Id": "y", "Names": ["/app-prod-side-1"], "HostConfig": {"NetworkMode": "host"}, "Ports": []})

    # act
    carrierproxy.closed(TARGET, ROUTE)
    printed = capsys.readouterr()

    # assert
    assert "app-prod-side-1" in printed.out + printed.err and "host's network" in printed.out + printed.err


# --- the order of the commands ------------------------------------------------------------------------


#: The real one; the fixture below puts a stand-in there.
FROM_REPOSITORY = portainer.deploy_from_repository


@pytest.fixture
def calls(monkeypatch, tmp_path):
    """The backend on a product whose manifest is written here; every reach outside is recorded, none is made."""
    seen: list[str] = []

    def write(proxy: object, carrier_proxy: bool = True) -> environments.Environment:
        document = _document(proxy, carrier_proxy)
        (tmp_path / "p.yaml").write_text(json.dumps({"words": 2, **document}), encoding="utf-8")
        return environments.parse_data(document).environments["prod"]

    monkeypatch.setattr(context, "_current", context.ProductContext("p", tmp_path, tmp_path / "p.yaml"))
    monkeypatch.setenv("HAUS_URL", "https://portainer.local")
    monkeypatch.setenv("HAUS_TOKEN", "t")
    monkeypatch.setattr(portainer, "check_registry_access", lambda *a: None)
    monkeypatch.setattr(portainer, "deploy_from_repository", lambda *a, sends, ended, **k: sends() or seen.append("stack") or ended(portainer.STATUS_UP) or "created")
    monkeypatch.setattr(portainer, "find_stack", lambda target: {"Id": 1})
    monkeypatch.setattr(portainer, "remove", lambda target: seen.append(f"remove {target.stack_name}") or "removed")
    monkeypatch.setattr(carrierproxy, "check", lambda target, route: seen.append(f"check {target.stack_name}"))
    monkeypatch.setattr(carrierproxy, "closed", lambda target, route: seen.append(f"closed {target.stack_name}"))
    monkeypatch.setattr(carrierproxy, "tighten", lambda target, route: seen.append(f"tighten {route.host}") or False)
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
    assert rc == 0 and seen == [f"check {carrierproxy.STACK}", "tighten app.lan", "stack", "closed app-prod",
                                "register app.lan"]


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


@pytest.mark.parametrize(("red", "touched", "ended"), [
    ("check", False, False), ("tighten", False, False), ("before the request", False, False), ("stack", True, False), ("closed", True, True), ("register", True, True)])
def test_every_red_deployment_says_what_the_name_does_and_how_far_the_stack_came(calls, monkeypatch, capsys, red, touched, ended) -> None:
    # arrange
    write, _ = calls
    asked: "list[tuple[str, bool, bool]]" = []
    monkeypatch.setattr(carrierproxy, "after_red",
                        lambda _, route, *, touched, ended: asked.append((route.host, touched, ended)) or "this and that")

    def refused(*_, sends=lambda: None, **__):
        if red == "stack":
            sends()
        raise portainer.PortainerError("no")
    monkeypatch.setattr(*((portainer, "deploy_from_repository") if red in ("stack", "before the request") else (carrierproxy, red)), refused)

    # act / assert
    with pytest.raises(portainer.PortainerError, match="^no$"):
        _deploy(write(NAMED))
    assert asked == [("app.lan", touched, ended)] and "what the name does now: this and that" in "".join(capsys.readouterr())


#: What a deployment comes to, and whether the run saw it end. An exception is what the request itself came to.
ENDS = {
    "up": ({"Status": portainer.STATUS_UP}, True), "failed": ({"Status": portainer.STATUS_FAILED}, True),
    "the request timed out": (portainer.PortainerError("timed out"), False), "interrupted": (KeyboardInterrupt(), False),
    "refused": (portainer.Refused("no such branch"), True),
    "still deploying": ({"Status": portainer.STATUS_DEPLOYING}, False), "no status": ({}, False),
    "an unknown status": ({"Status": 9}, False), "inactive": ({"Status": portainer.STATUS_INACTIVE}, False), "no stack": (None, False),
}


@pytest.fixture
def ending(calls, monkeypatch, tmp_path):
    """A deployment under an open name whose login refuses, as that of the version before does too. What does not fail earlier ends red
    in `closed`. It answers whether the name is shut, and what was printed and raised."""
    def deploy(came_to, way: str = "repository", off: bool = False, after: "tuple[object, ...]" = (portainer.STATUS_UP,),
               running: "tuple[object, ...]" = ("a", "a"), unread: bool = False) -> "tuple[bool, str]":
        document = _document({**NAMED, "login": {"path": "/check", "may_be_off": off}})
        prod = document["cd"]["environments"]["prod"]
        if way == "compose":
            del prod["repository"]
            prod["compose"] = "compose.yml"
            (tmp_path / "compose.yml").write_text("services: {app: {image: 'ghcr.io/acme/app:1'}}", encoding="utf-8")
        (tmp_path / "p.yaml").write_text(json.dumps({"words": 2, **document}), encoding="utf-8")
        env = environments.parse_data(document).environments["prod"]
        route = carrierproxy.of(env)
        proxy = Proxy(monkeypatch, [route])
        git = {} if way == "compose" else {"GitConfig": {
            "URL": "https://github.com/acme/app", "ReferenceName": "refs/heads/main", "ConfigFilePath": env.repository.compose}}
        sent: "list[str]" = []

        def request(target, method, path, *_, **__) -> dict:
            if method == "GET":
                return {"Version": "9.9.9"}
            sent.append(path)
            if isinstance(came_to, BaseException):
                raise came_to
            return {}

        def stack(target) -> "dict | None":  # the version before is up until the request; `after` is its status when that failed
            if unread:
                raise portainer.PortainerError("no answer to the look")
            if not sent:
                there = {"Status": portainer.STATUS_UP}
            elif isinstance(came_to, BaseException):
                there = {"Status": after[0]} if after else None
            else:
                there = came_to
            return None if there is None else {"Id": 1, **there, **git}

        def ids(target, method, path) -> list:
            assert "all=true" in path and "running" not in path, "a container that ended, or never started, would not be seen"
            now = running[1 if sent else 0]
            if isinstance(now, BaseException):
                raise now
            return [{"Id": one} for one in now]

        def closed(*_) -> None:
            raise carrierproxy.ProxyError("a port is open")
        monkeypatch.setattr(portainer, "deploy_from_repository", FROM_REPOSITORY)
        monkeypatch.setattr(portainer, "_request", request)
        monkeypatch.setattr(portainer, "find_stack", stack)
        monkeypatch.setattr(portainer, "_docker_json", ids)
        monkeypatch.setattr(portainer, "_settled", functools.partial(portainer._settled, timeout=0))
        for name in ("_say_what_ended", "check_stack_access"):
            monkeypatch.setattr(portainer, name, lambda *_: None)
        monkeypatch.setattr(carrierproxy, "closed", closed)
        monkeypatch.setattr(carrierproxy, "_login_says", lambda *_: 401)
        with pytest.raises((portainer.PortainerError, KeyboardInterrupt)) as red:
            _deploy(env)
        assert bool(sent) is not unread
        return _shut(proxy.loaded[ROUTE.file]), str(red.value)
    return deploy


@pytest.mark.parametrize("off", [False, True])
@pytest.mark.parametrize("way", ["repository", "compose"])
@pytest.mark.parametrize("end", ENDS)
def test_only_an_end_this_run_saw_lets_the_login_speak_for_the_name(ending, capsys, end, way, off) -> None:
    # arrange
    came_to, seen = ENDS[end]

    # act
    shut, _ = ending(came_to, way, off)

    # assert
    assert shut is (not seen and not off)
    assert ("did not see Portainer end the deployment" in "".join(capsys.readouterr())) is shut


@pytest.mark.parametrize(("after", "running"), [
    ((portainer.STATUS_UP,), ("a", "b")), ((portainer.STATUS_UP,), ("ab", "a")), ((portainer.STATUS_DEPLOYING,), ("a", "a")),
    ((None,), ("a", "a")), ((), ("a", "a")), ((portainer.STATUS_UP,), (portainer.PortainerError("no answer"), "a")),
    ((portainer.STATUS_UP,), ("a", portainer.PortainerError("no answer"))),
    ((portainer.STATUS_UP,), (portainer.PortainerError("no answer"), portainer.PortainerError("no answer")))])
def test_a_refused_request_proves_nothing_unless_the_same_containers_run(ending, after, running) -> None:
    # act
    shut, raised = ending(portainer.Refused("no such branch"), after=after, running=running)

    # assert: what was wrong with the deployment is still what is said
    assert shut and raised == "no such branch"


@pytest.mark.parametrize("way", ["repository", "compose"])
def test_a_look_that_fails_before_anything_was_sent_leaves_the_name_as_it_is(ending, way) -> None:
    # act: the containers and the stack could not be read, so no request to change it went out
    shut, raised = ending(None, way, unread=True)

    # assert
    assert not shut and raised == "no answer to the look"


@pytest.mark.parametrize("status", [{}, {"Status": 9}, {"Status": portainer.STATUS_INACTIVE}])
@pytest.mark.parametrize("off", [False, True])
def test_behind_a_login_a_stack_nobody_says_is_up_ends_red(ending, capsys, status, off) -> None:
    # act
    shut, raised = ending(status, off=off)

    # assert: one that may be off is warned about, as everywhere
    said = "".join(capsys.readouterr()) if off else raised
    assert shut is not off and ("a port is open" in raised) is off
    assert f"status {status.get('Status')!r}" in said and "9.9.9" in said


def test_without_a_login_a_stack_nobody_says_is_up_goes_on_as_it_did(calls, monkeypatch) -> None:
    # arrange
    write, seen = calls
    monkeypatch.setattr(portainer, "deploy_from_repository", lambda *_, sends, ended, **__: sends() or ended(None) or "created")

    # act / assert
    assert _deploy(write(NAMED)) == 0 and seen[-1] == "register app.lan"


@pytest.mark.parametrize(("code", "body", "refused"), [
    (500, b'{"message":"Unable to clone git repository directory","details":"reference not found"}', True),
    (504, b"<html>Gateway Time-out</html>", False), (504, b'{"message":"The upstream server is timing out"}', False), (502, b"", False)])
def test_only_portainers_own_answer_counts_as_a_refusal(monkeypatch, code, body, refused) -> None:
    # arrange
    def answer(*_, **__):
        raise urllib.error.HTTPError("https://portainer.local", code, "", None, io.BytesIO(body))  # type: ignore[arg-type]
    monkeypatch.setattr(portainer.urllib.request, "urlopen", answer)

    # act / assert
    for method in ("PUT", "GET"):
        with pytest.raises(portainer.PortainerError, match=f"answered {code}") as red:
            portainer._request(TARGET, method, "/stacks/1")
        assert isinstance(red.value, portainer.Refused) is (refused and method == "PUT")


@pytest.mark.parametrize(("status", "off", "touched", "shut"), [
    (200, False, True, True), (0, False, True, True), (503, False, True, True), (401, False, True, False), (302, False, True, False),
    (200, True, True, False), (200, False, False, False)])
def test_a_red_deployment_leaves_an_open_name_only_when_its_login_refuses(monkeypatch, status, off, touched, shut) -> None:
    # arrange
    route = ROUTE._replace(login=LOGIN._replace(may_be_off=off))
    proxy = Proxy(monkeypatch, [route])
    asked: "list[int]" = []
    monkeypatch.setattr(carrierproxy, "_login_says", lambda *_: asked.append(1) or status)
    monkeypatch.setattr(carrierproxy, "RED_LOGIN_S", 0.0)

    # act
    said = carrierproxy.after_red(TARGET, route, touched=touched, ended=touched)

    # assert: with no time left nobody asks again, and a name that stays open is asked about twice
    assert _shut(proxy.loaded[ROUTE.file]) is shut and ("SHUT, nobody passes" in said) is shut
    assert len(asked) == (1 if shut or not touched else 2)


#: What stands is not what the manifest declares: another name and other networks, with the same login.
STANDS = ROUTE._replace(login=LOGIN, host="before.lan", networks=("10.9.0.0/16",))


def _login_answers(monkeypatch, proxy: Proxy, answers: "list[int | None]", when: "dict[int, object] | None" = None) -> "list[bool]":
    """The login gives these answers, the last one for ever; None is a proxy that could not be asked. `when` is what happens
    elsewhere just before an answer. What it returns fills up with whether the name was open at each question."""
    opened: "list[bool]" = []

    def says(*_) -> int:
        number = len(opened)
        opened.append(ROUTE.file in proxy.loaded and not _shut(proxy.loaded[ROUTE.file]))
        if when and number in when:
            when[number]()  # type: ignore[operator]
        status = answers[min(number, len(answers) - 1)]
        if status is None:
            raise carrierproxy.ProxyError("the proxy could not be asked")
        return status
    monkeypatch.setattr(carrierproxy, "_login_says", says)
    monkeypatch.setattr(carrierproxy, "_POLL_S", 0.0)
    return opened


@pytest.mark.parametrize(("answers", "opened", "shut"), [
    ([0, 503, 401, 401], [True, False, False, True], False), ([None, 302, 302], [True, False, True], False),
    ([0, 0, 200], [True, False, False], True), ([0, 401, 200], [True, False, True], True), ([401, 200], [True, True], True),
    ([401, 0, 401, 401], [True, True, False, True], False),
    ([0, 401, 0, 401, None, 0, 401, 401], [True, False, True, False, True, False, False, True], False),
    ([0, 401, 0, 200], [True, False, True, False], True)])
def test_after_a_red_deployment_a_name_is_open_only_while_its_login_refuses(monkeypatch, answers, opened, shut) -> None:
    # arrange
    proxy = Proxy(monkeypatch, [STANDS])
    before, route = proxy.loaded[ROUTE.file], ROUTE._replace(login=LOGIN, networks=())
    seen = _login_answers(monkeypatch, proxy, answers)

    # act
    said = carrierproxy.after_red(TARGET, route, touched=True, ended=True)

    # assert: what comes back is what stood there, not what is declared
    assert seen == opened and _shut(proxy.loaded[ROUTE.file]) is shut and ("SHUT, nobody passes" in said) is shut
    assert shut or proxy.loaded[ROUTE.file] == before


@pytest.mark.parametrize("answers", [[0, 401], [0, 401, 200]], ids=["while it is shut", "after it came back"])
@pytest.mark.parametrize("other", ["another login", "other networks", "the same again", "taken down"])
def test_a_name_that_another_run_took_over_is_left_to_it(monkeypatch, answers, other) -> None:
    # arrange: the other run comes while this one asks its last question
    route = ROUTE._replace(login=LOGIN)
    proxy = Proxy(monkeypatch, [route])
    if other == "taken down":
        def there() -> None:
            proxy.files.pop(ROUTE.file)
            proxy._take_over()
    else:
        declared = {"another login": route._replace(login=LOGIN._replace(path="/other")), "the same again": route,
                    "other networks": route._replace(networks=("10.1.0.0/16",))}[other]

        def there() -> None:
            carrierproxy.tighten(TARGET, declared)
    left: "list[str | None]" = []

    def comes() -> None:
        there()
        left.append(proxy.files.get(ROUTE.file))
    _login_answers(monkeypatch, proxy, answers, {len(answers) - 1: comes})

    # act
    said = carrierproxy.after_red(TARGET, route, touched=True, ended=True)

    # assert: with the same login the name was open and nobody shut it, so this run does
    if len(answers) == 3 and other in ("other networks", "the same again"):
        assert _shut(proxy.files[ROUTE.file]) and "SHUT, nobody passes" in said
    else:
        assert proxy.files.get(ROUTE.file) == left[0] and "another run changed the name" in said
        assert left[0] is None or _shut(left[0])


@pytest.mark.parametrize("answers", [[200], [0, 401, 200]], ids=["at once", "after it came back"])
def test_a_name_that_another_run_opened_with_another_login_is_left_open(monkeypatch, answers) -> None:
    # arrange
    route = ROUTE._replace(login=LOGIN)
    proxy, theirs = Proxy(monkeypatch, [route]), carrierproxy.rendered(route._replace(login=LOGIN._replace(path="/other")))
    _login_answers(monkeypatch, proxy, answers, {len(answers) - 1: lambda: proxy._write(TARGET, "c", ROUTE.file, theirs)})

    # act
    said = carrierproxy.after_red(TARGET, route, touched=True, ended=True)

    # assert
    assert proxy.files[ROUTE.file] == theirs and "another run changed the name" in said


def test_a_login_that_comes_and_goes_is_asked_until_the_time_is_over_and_then_the_name_is_shut(monkeypatch) -> None:
    # arrange: each question takes a second
    route, clock = ROUTE._replace(login=LOGIN), [0.0]
    proxy = Proxy(monkeypatch, [route])
    monkeypatch.setattr(carrierproxy.time, "monotonic", lambda: clock[0])
    asked = _login_answers(monkeypatch, proxy, [0, 401] * 50)
    says = carrierproxy._login_says

    def slowly(*_) -> int:
        clock[0] += 1
        return says(*_)
    monkeypatch.setattr(carrierproxy, "_login_says", slowly)

    # act
    said = carrierproxy.after_red(TARGET, route, touched=True, ended=True)

    # assert
    assert _shut(proxy.files[ROUTE.file]) and "SHUT, nobody passes" in said and 30 <= len(asked) <= 33


@pytest.mark.parametrize("last", [0, 200])
def test_a_connection_lost_before_the_name_came_back_is_not_another_run(monkeypatch, last) -> None:
    # arrange: the shut file is written, and the next text never arrives
    route = ROUTE._replace(login=LOGIN)
    proxy, swap = Proxy(monkeypatch, [route]), carrierproxy._swap

    def lost(target, container, file, was, text) -> bool:
        if not _shut(text):
            raise carrierproxy.ProxyError("the connection was lost")
        return swap(target, container, file, was, text)
    monkeypatch.setattr(carrierproxy, "_swap", lost)
    _login_answers(monkeypatch, proxy, [0, 401, last, 200])

    # act
    said = carrierproxy.after_red(TARGET, route, touched=True, ended=True)

    # assert
    assert _shut(proxy.files[ROUTE.file]) and "SHUT, nobody passes: the login" in said and "another run" not in said


def test_a_name_whose_way_back_is_not_confirmed_may_be_open_and_is_shut_when_its_login_no_longer_refuses(monkeypatch) -> None:
    # arrange
    route = ROUTE._replace(login=LOGIN)
    taken = carrierproxy._taken_over

    def slow(target, container, text) -> None:
        if not _shut(text):
            raise carrierproxy.ProxyError("the proxy did not take app.lan over")
        taken(target, container, text)
    monkeypatch.setattr(carrierproxy, "_taken_over", slow)

    # act
    said, shut = [], []
    for last in (401, 200):
        proxy = Proxy(monkeypatch, [route])
        _login_answers(monkeypatch, proxy, [0, 401, last])
        said.append(carrierproxy.after_red(TARGET, route, touched=True, ended=True))
        shut.append(_shut(proxy.files[ROUTE.file]))

    # assert
    assert shut == [False, True] and "SHUT, nobody passes" in said[1]
    assert "it may be OPEN: the proxy did not take app.lan over" in said[0] and "`monitor:status`" in said[0]


def test_no_two_shut_names_are_the_same_file() -> None:
    assert carrierproxy._shut(ROUTE) != carrierproxy._shut(ROUTE) and carrierproxy.claimed(carrierproxy._shut(ROUTE)) == ROUTE


def test_a_route_file_goes_with_every_text_left_beside_it_and_no_other(tmp_path) -> None:
    # arrange: the real script
    for name in ("a.yml", "a.yml.new", "a.yml.0f.new", "b.yml", "b.yml.0f.new"):
        (tmp_path / name).touch()

    # act
    subprocess.run(["sh", "-c", carrierproxy._ALL_OF, "sh", str(tmp_path / "a.yml")], check=True)

    # assert
    assert sorted(one.name for one in tmp_path.iterdir()) == ["b.yml", "b.yml.0f.new"]


@pytest.mark.parametrize(("stands", "code", "after"), [("was", 0, "new"), ("other", 3, "other"), (None, 3, None)])
def test_a_route_file_is_replaced_only_when_it_is_still_the_same(tmp_path, stands, code, after) -> None:
    # arrange: the real script
    new, file = tmp_path / "a.new", tmp_path / "a.yml"
    new.write_text("new")
    if stands is not None:
        file.write_text(stands)

    # act
    ended = subprocess.run(["sh", "-c", carrierproxy._IF_SAME, "sh", str(new), str(file), hashlib.sha256(b"was").hexdigest()], check=False)

    # assert
    assert ended.returncode == code and (file.read_text() if file.exists() else None) == after and not new.exists()


def test_a_name_that_could_not_be_shut_is_said_to_be_open(monkeypatch) -> None:
    # arrange: the proxy cannot be asked, and cannot be told
    route = ROUTE._replace(login=LOGIN)
    proxy = Proxy(monkeypatch, [route])

    def silent(*_) -> None:
        raise carrierproxy.ProxyError("the proxy could not be asked")
    monkeypatch.setattr(carrierproxy, "_login_says", silent)
    monkeypatch.setattr(carrierproxy, "RED_LOGIN_S", 0.0)
    shut = carrierproxy.after_red(TARGET, route, touched=True, ended=True)
    proxy.files[ROUTE.file] = carrierproxy.rendered(route)
    monkeypatch.setattr(portainer, "write_inside", silent)

    # act
    said = carrierproxy.after_red(TARGET, route, touched=True, ended=True)

    # assert
    assert "SHUT" in shut and "it may be OPEN" in said and "could not be asked" in said
    assert "`deploy:up` again" in said and "`monitor:status`" in said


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
    assert rc != 0 and seen == [f"check {carrierproxy.STACK}", "tighten app.lan", "stack"]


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


def test_down_without_a_proxy_warns_that_a_declared_name_comes_back(calls, monkeypatch, capsys) -> None:
    # arrange: only the proxy's container is missing; `withdraw` is the real one
    write, seen = calls
    monkeypatch.setattr(carrierproxy, "withdraw", WITHDRAW)
    monkeypatch.setattr(portainer, "_docker_json", lambda *a, **k: [])

    # act
    rc = portainer.PortainerBackend().destroy(write(NAMED))
    named = capsys.readouterr()
    portainer.PortainerBackend().destroy(write(None))
    nameless = capsys.readouterr()

    # assert
    assert rc == 0 and "app.lan" in named.out + named.err and "deploy:carrier" in named.out + named.err
    assert "deploy:carrier" not in nameless.out + nameless.err


def test_no_environment_is_deployed_to_or_removed_as_the_proxys_own_stack(calls, monkeypatch) -> None:
    # arrange
    write, seen = calls
    env = write(NAMED)
    monkeypatch.setenv("PORTAINER_STACK", carrierproxy.STACK)

    # act / assert
    with pytest.raises(portainer.PortainerError, match="the proxy's own stack"):
        _deploy(env)
    with pytest.raises(portainer.PortainerError, match="the proxy's own stack"):
        portainer.PortainerBackend().destroy(env)
    assert seen == []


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
    monkeypatch.setattr(carrierproxy, "install", lambda target, certificates: seen.append(f"install {target.stack_name}") or "created")

    # act / assert
    assert carrier.up("prod") == 0 and seen == [f"install {carrierproxy.STACK}"]


def test_an_exported_stack_name_never_becomes_the_proxys(calls, monkeypatch) -> None:
    # arrange: it names the application's stack, which `deploy` would replace, with prune
    write, seen = calls
    write(NAMED)
    monkeypatch.setenv("PORTAINER_STACK", "app-prod")
    monkeypatch.setattr(carrierproxy, "install", lambda target, certificates: seen.append(f"install {target.stack_name}") or "created")

    # act / assert
    assert carrier.up("prod") == 0 and seen == [f"install {carrierproxy.STACK}"]


def test_without_a_token_yet_the_phase_is_red_and_asks_for_a_second_run(calls, monkeypatch, capsys) -> None:
    # arrange
    write, seen = calls
    write(NAMED)
    monkeypatch.delenv("HAUS_TOKEN")
    monkeypatch.setattr(carrierproxy, "install", lambda *_: seen.append("install"))

    # act
    rc = carrier.up("prod")
    printed = capsys.readouterr()

    # assert
    assert rc != 0 and seen == []
    assert "run this command again" in printed.out + printed.err
