"""si#1015: the record of what runs - written as labels or stack variables, read back, and never guessed.

`run` is the seam to docker; a real docker is `test_instancerecord_e2e.py`'s. AAA; the name states the behaviour.
"""
import json

import pytest
import yaml

from simplon.adapters import instancerecord
from simplon.adapters.instancerecord import LABEL, Container, Record, Unreadable
from simplon.kernel import secrets
from simplon.kernel.run import Result
from simplon.manifest import context, environments
from simplon.manifest.deployment import Version

_RECORD = Record(product="demo", environment="dev", backend="docker", version="1.4.0", started="2026-12-26T10:00:00Z")
_FULL = Record(product="demo", environment="dev", backend="local", version="local", started="2026-12-26T10:00:00Z",
               instance="a1", estate="lab")


class _Context:
    name = "demo"

    def __init__(self, root, document):
        self.root, self.manifest_path, self._document = root, root / "demo.yaml", document

    def manifest_data(self):
        return self._document


@pytest.fixture
def product(tmp_path, monkeypatch):
    def register(**sections):
        document = {"cd": {"environments": {"dev": {"backend": "docker"}}, "default": "dev", **sections.pop("cd", {})},
                    **sections}
        monkeypatch.setattr(context, "current", lambda: _Context(tmp_path, document))
        return environments.parse_data({"cd": {"environments": {"dev": {"backend": "docker"}}, "default": "dev"}}
                                       ).environments["dev"]
    return register


@pytest.mark.parametrize("record", [_RECORD, _FULL])
def test_a_record_comes_back_from_its_labels_and_from_its_variables(record):
    # act / assert
    assert instancerecord.from_labels(record.labels()) == record
    assert instancerecord.from_variables(record.variables()) == record


def test_the_version_travels_to_a_stack_under_the_name_it_always_had():
    # act / assert
    assert _RECORD.variables()["SIMPLON_VERSION"] == "1.4.0"


def test_something_started_before_the_record_existed_has_none():
    # act / assert: `up` wrote SIMPLON_VERSION long before there was a record
    assert instancerecord.from_labels({"com.docker.compose.project": "x"}) is None
    assert instancerecord.from_variables({"SIMPLON_VERSION": "1.4.0"}) is None


def test_a_damaged_record_is_refused_naming_what_is_missing():
    # arrange
    labels = {name: value for name, value in _RECORD.labels().items() if not name.endswith(".started")}

    # act / assert
    with pytest.raises(Unreadable, match="without started"):
        instancerecord.from_labels(labels)


def test_the_record_of_this_run_names_the_instance_only_where_the_product_declares_one(product, monkeypatch):
    # arrange
    monkeypatch.setenv("DEMO_INSTANCE", "a1")

    # act
    env = product()
    plain = instancerecord.current(env, Version("local", "", True))
    product(instance={"env_var": "DEMO_INSTANCE", "default": "dev", "max_id_len": 2})
    lab = instancerecord.current(env, Version("1.4.0", "1.4.0", False))

    # assert
    assert (plain.key, plain.version) == ("demo/dev", "local")
    assert (lab.key, lab.version) == ("demo/dev/a1", "1.4.0")


# --- a containerlab topology -------------------------------------------------------------------------

_TOPOLOGY = """name: lab
topology:
{defaults}  nodes:
    r1:
      kind: linux
      ports:
        - 8080:22  # a number to YAML 1.1
"""


@pytest.mark.parametrize("defaults", [
    "", "  defaults:\n    kind: linux\n", "  defaults:\n    labels:\n      mine: yes-it-is\n", "  defaults:\n",
    "  defaults:\n    labels:\n"])
def test_the_record_stands_in_the_defaults_and_nothing_else_of_the_topology_changes(tmp_path, defaults):
    # arrange
    path = tmp_path / "lab.clab.yml"
    before = _TOPOLOGY.format(defaults=defaults)
    path.write_text(before)

    # act: twice, as a second `up` on the same rendered file does
    instancerecord.label_topology(path, _RECORD)
    instancerecord.label_topology(path, _FULL)

    # assert
    after = path.read_text()
    labels = yaml.safe_load(after)["topology"]["defaults"]["labels"]
    assert {k: v for k, v in labels.items() if k.startswith(LABEL)} == _FULL.labels()
    assert ("mine" in labels) == ("mine" in defaults)
    assert [line for line in before.splitlines() if line not in after.splitlines()] == []


@pytest.mark.parametrize("text", ["name: lab\n", "topology: {nodes: {}}\n", "topology:\n  defaults: {kind: linux}\n"])
def test_a_topology_with_no_place_for_the_record_is_refused_and_left_alone(tmp_path, text):
    # arrange
    path = tmp_path / "lab.clab.yml"
    path.write_text(text)

    # act / assert
    with pytest.raises(ValueError):
        instancerecord.label_topology(path, _RECORD)
    assert path.read_text() == text


# --- finding -----------------------------------------------------------------------------------------


def _docker(monkeypatch, *answers):
    asked, left = [], list(answers)
    monkeypatch.setattr(instancerecord, "run", lambda argv, **_: asked.append(argv) or left.pop(0))
    return asked


def _inspect(record, name="web"):
    return {"Id": "c1", "Name": f"/{name}", "State": {"Status": "running", "Health": {"Status": "healthy"}},
            "Config": {"Labels": record.labels() if record else None}}


def test_a_products_own_backend_is_found_by_the_label(product, monkeypatch):
    # arrange
    env = product()
    old = Record("demo", "dev", "local", "1.0.0", "2026-12-01T00:00:00Z")
    asked = _docker(monkeypatch, Result(0, "c1\nc2\n", ""), Result(0, json.dumps([_inspect(old), _inspect(_RECORD)]), ""))

    # act
    found = instancerecord.find(env, object())

    # assert: the record is the last `up`'s
    assert f"label={LABEL}=demo/dev" in asked[0]
    assert found.record == _RECORD and found.containers[0].state == "running healthy"


def test_nothing_found_says_where_it_looked(product, monkeypatch):
    # arrange
    _docker(monkeypatch, Result(0, "", ""))

    # act
    found = instancerecord.find(product(), object())

    # assert
    assert found.containers == () and not found.sure and "this machine's docker" in found.note


@pytest.mark.parametrize("answers", [
    [Result(1, "", "Cannot connect to the Docker daemon")],
    [Result(0, "c1", ""), Result(1, "[]", "Cannot connect to the Docker daemon")],
    [Result(0, "c1", ""), Result(0, "not json", "")]])
def test_docker_not_answering_is_never_nothing_runs(product, monkeypatch, answers):
    # arrange
    _docker(monkeypatch, *answers)

    # act / assert
    with pytest.raises(Unreadable):
        instancerecord.find(product(), object())


def test_a_container_gone_between_the_two_questions_is_left_out(monkeypatch):
    # arrange
    _docker(monkeypatch, Result(1, "[]", "Error response from daemon: No such container: c1"))

    # act / assert
    assert instancerecord.inspected(["c1"]) == ()


def test_a_log_keeps_the_order_of_its_two_streams(monkeypatch):
    # arrange
    _docker(monkeypatch, Result(0, "2026-12-26T10:00:01.0Z one\n2026-12-26T10:00:03.0Z three\n",
                                "2026-12-26T10:00:02.0Z two\n"))

    # act
    text = instancerecord.local_log(Container("c1", "web", "running"))

    # assert
    assert [line.split()[1] for line in text.splitlines()] == ["one", "two", "three"]


def test_a_carriage_return_inside_a_line_stays_with_its_line(monkeypatch):
    # arrange: `run` hands a progress line's carriage return on as a line break
    _docker(monkeypatch, Result(0, "2026-12-26T10:00:01.0Z pull 10%\npull 90%\n2026-12-26T10:00:03.0Z done\n",
                                "2026-12-26T10:00:02.0Z warning\n"))

    # act
    text = instancerecord.local_log(Container("c1", "web", "running"))

    # assert
    assert [line.rsplit("Z ", 1)[-1] for line in text.splitlines()] == ["pull 10%", "pull 90%", "warning", "done"]


def test_a_secret_the_container_holds_is_masked_from_then_on(monkeypatch):
    # arrange
    one = _inspect(_RECORD)
    one["Config"]["Env"] = ["DB_PASSWORD=si1015-canary=x", "PLAIN=si1015-plain"]
    _docker(monkeypatch, Result(0, json.dumps([one]), ""))

    # act
    instancerecord.inspected(["web"], ("DB_PASSWORD",))

    # assert
    try:
        assert secrets.redact("si1015-canary=x si1015-plain").endswith(" si1015-plain")
        assert "canary" not in secrets.redact("si1015-canary=x")
    finally:
        secrets.reset()
