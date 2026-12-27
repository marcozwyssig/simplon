"""An environment whose compose file the kernel sends itself, instead of naming a repository (si#1149). AAA."""
from __future__ import annotations

import json

import pytest

from simplon.adapters import carrierproxy, portainer
from simplon.kernel import log
from simplon.manifest import context, deployment, environments

COMPOSE = 'services:\n  app:\n    image: "registry.example.org/shop:${SIMPLON_VERSION:?}"\n'


def _document(**environment) -> dict:
    return {"product": "shop", "carriers": {"box": {"portainer": {"url_from": "BOX"}}},
            "cd": {"default": "prod", "environments": {"prod": {
                "backend": "portainer", "carrier": "box", "stack": "shop", "compose": "deploy/compose.yml", **environment}}}}


@pytest.fixture
def product(tmp_path, monkeypatch):
    """A product registered below tmp_path; the returned function writes its manifest and compose file."""
    def write(document: dict, text: str = COMPOSE):
        (tmp_path / "shop.yaml").write_text(json.dumps(document))
        (tmp_path / "deploy").mkdir(exist_ok=True)
        (tmp_path / "deploy/compose.yml").write_text(text)
        monkeypatch.setattr(context, "_current", None)
        context.bootstrap("shop", tmp_path)
        return environments.parse_data(document).environments["prod"]

    monkeypatch.setenv("BOX_URL", "http://portainer.invalid")
    monkeypatch.setenv("BOX_TOKEN", "a-token-for-the-test")
    return write


@pytest.fixture
def calls(monkeypatch):
    """Every request Portainer is sent; it holds the stacks in `held`."""
    held: list[dict] = []
    sent: list[tuple[str, str, dict | None]] = []
    state = {"created": portainer.STATUS_UP}

    def request(target, method, path, body=None):
        sent.append((method, path, body))
        if method == "POST" and not held:
            held.append({"Id": 7, "Name": "shop", "Status": state["created"]})
        return held if (method, path) == ("GET", "/stacks") else {}

    monkeypatch.setattr(portainer, "_request", request)
    monkeypatch.setattr(portainer, "find_stack", lambda target: next(iter(held), None))
    return held, sent, state


VERSION = deployment.Version("v1.4.0", "v1.4.0", False)


def test_a_new_stack_is_created_from_the_text(product, calls):
    # arrange
    env = product(_document())
    # act
    rc = portainer.PortainerBackend().deploy(env, VERSION)
    # assert
    method, path, body = next(call for call in calls[1] if call[0] == "POST")
    assert rc == 0 and "/create/standalone/string" in path and body["stackFileContent"] == COMPOSE
    assert {"name": "SIMPLON_VERSION", "value": "v1.4.0"} in body["env"]


@pytest.fixture
def behind_the_proxy(product, calls, monkeypatch):
    """The environment under a name with a login, and what is done with that name, among the requests that change something."""
    document = _document(required=["SHOP_WORD"], proxy={"host": "shop.example.org", "port": 8081, "https": True, "paths": {"/api": 8082},
                                                        "login": {"path": "/api/check"}})
    document["carriers"]["box"]["proxy"] = {"certificates": {"dns_provider": "cloudflare"}}
    done: list[str] = []
    for word in ("check", "tighten", "closed", "register"):
        monkeypatch.setattr(carrierproxy, word, lambda _, route, word=word: done.append(f"{word} {route.host}"))
    asked = portainer._request

    def request(target, method, path, body=None):
        if method in ("POST", "PUT") and path.startswith("/stacks"):
            done.append("stack")
        return asked(target, method, path, body)
    monkeypatch.setattr(portainer, "_request", request)
    monkeypatch.setattr(portainer, "check_registry_access", lambda *_: done.append("registry"))
    return product(document), done


def test_the_route_is_tightened_before_the_text_is_sent(behind_the_proxy, monkeypatch):
    # arrange
    env, done = behind_the_proxy
    monkeypatch.setenv("SHOP_WORD", "a word")
    # act
    rc = portainer.PortainerBackend().deploy(env, VERSION)
    # assert
    name = "shop.example.org"
    assert rc == 0 and done == [f"check {name}", "registry", f"tighten {name}", "stack", f"closed {name}", f"register {name}"]


@pytest.mark.parametrize("value", ["two\nlines", "a #b", "'quoted'"])
def test_a_value_that_would_not_arrive_is_refused_before_the_route_is_touched(behind_the_proxy, monkeypatch, value):
    # arrange
    env, done = behind_the_proxy
    monkeypatch.setenv("SHOP_WORD", value)
    # act
    with pytest.raises(portainer.PortainerError) as refused:
        portainer.PortainerBackend().deploy(env, VERSION)
    # assert
    assert "SHOP_WORD" in str(refused.value) and value not in str(refused.value) and done == []


@pytest.mark.parametrize("value", ["two\nlines", "a #b", "'quoted'"])
def test_a_value_that_would_not_arrive_is_refused_before_anything_is_asked(product, calls, monkeypatch, value):
    # arrange
    env = product(_document(required=["SHOP_WORD"]))
    monkeypatch.setenv("SHOP_WORD", value)
    # act
    with pytest.raises(portainer.PortainerError) as refused:
        portainer.PortainerBackend().deploy(env, VERSION)
    # assert
    assert "SHOP_WORD" in str(refused.value) and value not in str(refused.value) and calls[1] == []


@pytest.mark.parametrize("value", [" a", "a ", "a\t", "\u00a0a"])
def test_a_value_with_a_blank_at_an_end_is_refused(value):
    # act / assert: it is dropped on the way, or compose fails when the document was sent
    with pytest.raises(portainer.PortainerError, match="SHOP_WORD would not arrive"):
        portainer.written({"SHOP_WORD": value})
    assert portainer.written({"SHOP_WORD": "a b", "EMPTY": ""}) == {"SHOP_WORD": "a b", "EMPTY": ""}


def test_a_value_with_a_dollar_is_sent_doubled_and_read_back_as_it_was(product, calls, monkeypatch):
    # arrange
    env = product(_document(required=["SHOP_WORD"]))
    monkeypatch.setenv("SHOP_WORD", "a$b$$c")
    # act
    portainer.PortainerBackend().deploy(env, VERSION)
    # assert
    sent = next(body for method, _, body in calls[1] if method == "POST")["env"]
    assert {"name": "SHOP_WORD", "value": "a$$b$$$$c"} in sent
    assert portainer.stack_env({"Env": sent})["SHOP_WORD"] == "a$b$$c"
    assert portainer.stack_env({"Env": sent, "GitConfig": {"URL": "x"}})["SHOP_WORD"] == "a$b$$c"


@pytest.mark.parametrize("value", ["#abc", "a\t#b", "a#b"])
def test_a_hash_that_compose_does_not_read_as_a_comment_is_no_reason_to_refuse(value):
    # act / assert: only ` #` begins one (measured), and a value that arrives is not refused (si#1412)
    assert portainer.written({"SHOP_WORD": value}) == {"SHOP_WORD": value}


def test_a_stack_portainer_could_not_bring_up_is_red(product, calls):
    # arrange: Portainer answers 200 for accepting the stack, and fails afterwards
    env = product(_document())
    calls[2]["created"] = portainer.STATUS_FAILED
    # act
    with pytest.raises(portainer.PortainerError) as refused:
        portainer.PortainerBackend().deploy(env, VERSION)
    # assert
    assert "could not bring it up" in str(refused.value)


def test_a_stack_portainer_cloned_runs_the_text_afterwards(product, calls, monkeypatch):
    # arrange: Portainer drops its record of the repository with the update (the e2e file measures it)
    env = product(_document())
    stack = {"Id": 7, "Name": "shop", "Status": portainer.STATUS_UP, "Env": [{"name": "SIMPLON_VERSION", "value": "v1"}],
             "GitConfig": {"URL": "https://git.example.org/shop"}}
    calls[0].append(stack)
    monkeypatch.setattr(portainer, "deploy", lambda *_, **__: stack.pop("GitConfig") and "updated")
    # act / assert
    assert portainer.PortainerBackend().deploy(env, VERSION) == 0


def test_a_portainer_that_keeps_its_record_of_the_repository_is_red(product, calls):
    # arrange: the stack would then name a source it does not run
    env = product(_document())
    calls[0].append({"Id": 7, "Name": "shop", "GitConfig": {"URL": "https://git.example.org/shop"}})
    # act
    with pytest.raises(portainer.PortainerError) as refused:
        portainer.PortainerBackend().deploy(env, VERSION)
    # assert
    assert "git.example.org/shop" in str(refused.value) and "down once" in str(refused.value)


def test_a_container_that_ended_with_an_error_is_named(product, calls, monkeypatch):
    # arrange: Portainer calls the stack up once its containers were started
    env = product(_document())
    held = [{"Names": ["/shop-app-1"], "State": "exited", "Status": "Exited (1) 2 seconds ago"},
            {"Names": ["/shop-setup-1"], "State": "exited", "Status": "Exited (0) 2 seconds ago"},
            {"Names": ["/shop-web-1"], "State": "restarting", "Status": "Restarting (3) 1 second ago"},
            {"Names": ["/shop-db-1"], "State": "running", "Status": "Up 2 seconds"}]
    monkeypatch.setattr(portainer, "_docker_json", lambda *_: held)
    warned: list[str] = []
    monkeypatch.setattr(log, "warn", warned.append)
    # act
    portainer.PortainerBackend().deploy(env, VERSION)
    # assert
    said = "\n".join(warned)
    assert "shop-app-1" in said and "shop-web-1" in said and "shop-setup-1" not in said and "shop-db-1" not in said
    assert "monitor:collect-logs" not in said


def test_the_logs_of_an_ended_container_are_named_by_the_command_a_user_types(product, calls, monkeypatch):
    # arrange
    document = _document()
    document["cd"]["monitor"] = {"commands": {"logs": {"task": "monitor:collect-logs"}}}
    env = product(document)
    monkeypatch.setattr(portainer, "_docker_json", lambda *_: [{"Names": ["/shop-app-1"], "State": "dead", "Status": "Dead"}])
    warned: list[str] = []
    monkeypatch.setattr(log, "warn", warned.append)
    # act
    portainer.PortainerBackend().deploy(env, VERSION)
    # assert
    assert [line for line in warned if "./shop.sh prod monitor logs" in line]


@pytest.mark.parametrize("text, said", [
    ("services: {app: {image: x, env_file: app.env}}", "env_file"),
    ("services: {app: {build: .}}", "build"),
    ("services: {app: {image: x, extends: {file: base.yml, service: app}}}", "extends"),
    ("services: {app: {image: x, volumes: ['./data:/data']}}", "./data"),
    ("services: {app: {image: x, volumes: [{type: bind, source: ../data, target: /data}]}}", "../data"),
    ("services: {app: {image: x}}\nconfigs: {routes: {file: routes.yml}}", "configs"),
    ("services: {app: {image: x}}\ninclude: [other.yml]", "include")])
def test_a_document_that_needs_a_file_beside_it_is_refused_by_name(product, calls, text, said):
    # arrange: only the document is sent
    env = product(_document(), text)
    # act
    with pytest.raises(portainer.PortainerError) as refused:
        portainer.PortainerBackend().deploy(env, VERSION)
    # assert
    assert said in str(refused.value) and calls[1] == []


def test_a_missing_file_is_refused_with_its_path(product, calls, tmp_path):
    # arrange
    env = product(_document())
    (tmp_path / "deploy/compose.yml").unlink()
    # act
    with pytest.raises(portainer.PortainerError) as refused:
        portainer.PortainerBackend().deploy(env, VERSION)
    # assert
    assert "deploy/compose.yml" in str(refused.value) and calls[1] == []


@pytest.mark.parametrize("change, said", [
    ({"repository": {"url": "github.com/example/shop"}}, "both"),
    ({"backend": "devcontainer"}, "devcontainer"),
    ({"stack": ""}, "stack"),
    ({"compose": "/etc/compose.yml"}, "relative"),
    ({"compose": 3}, "path")])
def test_a_compose_nothing_would_send_is_refused_when_the_manifest_loads(change, said):
    # act
    with pytest.raises(ValueError) as refused:
        environments.parse_data(_document(**change))
    # assert
    assert said in str(refused.value)
