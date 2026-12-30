"""`deploy:up`, `down`, `stop`, `start` and `run` leave a stack alone that is another deployment's (si#1149). AAA."""
from __future__ import annotations

import json
import types

import pytest

from simplon.adapters import carrierproxy, instancerecord, portainer
from simplon.kernel import log
from simplon.manifest import context
from simplon.tasks import deploy, dockercontainer

RECORD = {"SIMPLON_VERSION": "v1.3.0", "SIMPLON_DEPLOYMENT_PRODUCT": "shop", "SIMPLON_DEPLOYMENT_ENVIRONMENT": "prod",
          "SIMPLON_DEPLOYMENT_BACKEND": "portainer", "SIMPLON_DEPLOYMENT_STARTED": "2026-12-01T10:00:00Z",
          "SIMPLON_DEPLOYMENT_ESTATE": "home"}
CALL = types.SimpleNamespace(command_path="")
WORDS = {"up": lambda: deploy.up("v1.4.0"), "down": deploy.down, "stop": lambda: deploy.stop(CALL),
         "start": lambda: deploy.start(CALL), "run": lambda: deploy.run_once(CALL, "app", ["true"])}


@pytest.fixture
def stack(tmp_path, monkeypatch):
    """The product `shop` and its Portainer; the returned function says which variables the stack there holds."""
    document = {"product": "shop", "words": 2, "deploy": {"kind": "server", "source": {"artifacts": "app"}},
                "artifacts": {"app": {"kind": "image", "registry": "registry.example.org", "repository": "shop"}},
                "carriers": {"box": {"portainer": {"url_from": "BOX"}}},
                "cd": {"default": "prod", "estates": {"paths": {"home": "home.yaml", "cabin": "cabin.yaml"}},
                       "environments": {"prod": {"backend": "portainer", "carrier": "box", "stack": "shop",
                                                 "compose": "compose.yml"}}}}
    for name, text in {"shop.yaml": json.dumps(document), "home.yaml": "", "cabin.yaml": "",
                       "compose.yml": "services: {app: {image: x}}"}.items():
        (tmp_path / name).write_text(text)
    monkeypatch.setattr(context, "_current", None)
    context.bootstrap("shop", tmp_path)
    for name, value in {"BOX_URL": "http://portainer.invalid", "BOX_TOKEN": "a-token", "DELIVERY_ESTATE": "home",
                        "DELIVERY_ENVIRONMENT": "prod"}.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(deploy, "_serves", lambda *_: True)
    sent: list[str] = []

    def holding(variables: "dict[str, str] | None", status: int = portainer.STATUS_UP) -> list[str]:
        held = [] if variables is None else [{"Id": 7, "Name": "shop", "EndpointId": 1, "Status": status, "Env": [
            {"name": name, "value": value} for name, value in variables.items()]}]

        def request(target, method, path, body=None):
            if method != "GET":
                sent.append(f"{method} {path}")
                raise portainer.PortainerError("that is far enough")
            return held if path == "/stacks" else []
        monkeypatch.setattr(portainer, "_request", request)
        return sent
    return holding


@pytest.mark.parametrize("word", WORDS)
@pytest.mark.parametrize("change, said", [
    ({"ESTATE": "cabin"}, "estate cabin"), ({"ENVIRONMENT": "uat"}, "environment uat")])
def test_a_stack_of_another_deployment_is_left_alone(stack, word, change, said):
    # arrange: a failed deployment's stack is somebody's too
    sent = stack({**RECORD, **{f"SIMPLON_DEPLOYMENT_{key}": value for key, value in change.items()}}, portainer.STATUS_FAILED)
    # act
    with pytest.raises(context.TaskRefused) as refused:
        WORDS[word]()
    # assert
    assert said in str(refused.value) and "shop" in str(refused.value) and sent == []


@pytest.mark.parametrize("word", ["up", "down"])
@pytest.mark.parametrize("held", [{"OTHER": "x"}, {**RECORD, "SIMPLON_DEPLOYMENT_ESTATE": "cabin"}])
def test_the_name_of_a_stack_that_is_left_alone_is_left_alone_too(stack, monkeypatch, word, held):
    # arrange: this product's name on the shared proxy, with a login the standing route may not have
    sent = stack(held)
    path = context.current().manifest_path
    document = json.loads(path.read_text())
    document["carriers"]["box"]["proxy"] = {}
    document["cd"]["environments"]["prod"]["proxy"] = {"host": "shop.example.org", "port": 8081, "login": {"path": "/check"}}
    path.write_text(json.dumps(document))
    monkeypatch.setattr(context, "_current", None)
    context.bootstrap("shop", path.parent)
    touched: list[str] = []
    for name in ("check", "tighten", "register", "withdraw"):
        monkeypatch.setattr(carrierproxy, name, lambda *_, name=name: touched.append(name))
    # act
    with pytest.raises(context.TaskRefused, match="left alone"):
        WORDS[word]()
    # assert
    assert sent == [] and touched == []


@pytest.mark.parametrize("word", ["up", "down", "stop"])
def test_a_stack_simplon_did_not_deploy_is_left_alone(stack, word):
    # arrange
    sent = stack({"OTHER": "x"})
    # act
    with pytest.raises(context.TaskRefused) as refused:
        WORDS[word]()
    # assert
    assert "not deployed by simplon" in str(refused.value) and sent == []


@pytest.mark.parametrize("variables", [
    {"SIMPLON_VERSION": "v1.2.0"}, {key: value for key, value in RECORD.items() if not key.endswith("ESTATE")}])
def test_a_stack_that_does_not_say_whose_it_is_is_named_and_taken(stack, monkeypatch, variables):
    # arrange: an older simplon deployed it, or a product that had no estates then
    sent = stack(variables)
    warned: list[str] = []
    monkeypatch.setattr(log, "warn", warned.append)
    # act: the first write to Portainer is refused by the stub
    with pytest.raises(context.TaskRefused):
        deploy.up("v1.4.0")
    # assert
    assert sent and [line for line in warned if "stack shop" in line and "home" in line]


def test_a_product_that_was_renamed_keeps_its_stack_and_hears_it(stack, monkeypatch):
    # arrange
    sent = stack({**RECORD, "SIMPLON_DEPLOYMENT_PRODUCT": "bakery"})
    warned: list[str] = []
    monkeypatch.setattr(log, "warn", warned.append)
    # act
    with pytest.raises(context.TaskRefused, match="that is far enough"):
        deploy.up("v1.4.0")
    # assert
    assert sent and [line for line in warned if "bakery" in line and "shop" in line]


@pytest.mark.parametrize("variables", [RECORD, None])
def test_the_own_stack_and_a_new_one_are_deployed_without_a_word(stack, monkeypatch, variables):
    # arrange
    sent = stack(variables)
    warned: list[str] = []
    monkeypatch.setattr(log, "warn", warned.append)
    # act: Portainer's refusal is a sentence at the command, not a traceback
    with pytest.raises(context.TaskRefused, match="that is far enough"):
        deploy.up("v1.4.0")
    # assert
    assert sent and warned == []


def test_a_container_without_a_record_is_named_and_taken_down(stack, monkeypatch):
    # arrange: `backend: docker` before 0.88.0 wrote no record, and nothing on the container says who started it
    env = types.SimpleNamespace(name="prod", container=types.SimpleNamespace(name="shop"))
    monkeypatch.setattr(dockercontainer, "_container", lambda env: env.container)
    monkeypatch.setattr(instancerecord, "inspected", lambda names: (types.SimpleNamespace(record=None),))
    warned: list[str] = []
    monkeypatch.setattr(log, "warn", warned.append)
    # act
    deploy._refuse_anothers(env, dockercontainer.DockerContainerBackend().held(env))
    # assert
    assert [line for line in warned if "container shop carries no record" in line]


@pytest.mark.parametrize("change, library, said, unsaid", [
    ({"ENVIRONMENT": "uat"}, "", ["take that name back", "manifest"], ["library"]),
    ({"ENVIRONMENT": "uat"}, "ghcr.io/x/y:v1@sha256:0", ["take that name back", "library"], ["manifest"]),
    ({"ESTATE": "cabin"}, "ghcr.io/x/y:v1@sha256:0", ["take that name back", "library"], ["manifest"])])
def test_the_way_out_is_one_the_reader_has(stack, monkeypatch, change, library, said, unsaid):
    # arrange: an estate that runs a library has no manifest to change
    stack({**RECORD, **{f"SIMPLON_DEPLOYMENT_{key}": value for key, value in change.items()}})
    monkeypatch.setenv(instancerecord.LIBRARY_ENV, library)
    # act
    with pytest.raises(context.TaskRefused) as refused:
        deploy.down()
    # assert
    text = str(refused.value)
    assert all(word in text for word in said) and not any(word in text for word in unsaid)
