"""si#880, decision F8: the keys an environment takes are DERIVED from the kernel's reader of an environment's
spec (`environments.environment_keys`), and every other reader of a raw spec is held to that list here.

A key used to be dropped without a word when nothing read it. Now it is refused, so the list must hold every
key some reader reads, or a key that works would be refused. `parse_data` IS the list's source; the readers
outside it read a raw spec too (`backend`, `description`), and a reader that starts reading a key
`parse_data` does not read turns this red. The population of readers is every module that calls
`environments.matrix_section`, the one accessor to the matrix, and a module that joins it without an entry in
`READERS` turns `test_every_reader_of_the_matrix_is_held_to_the_list` red.

AAA; the name states the behaviour under test.
"""
from pathlib import Path

import pytest

from simplon.adapters import estates
from simplon.manifest import context, environments, manifestmodel
from simplon.tasks import carrier, completiongen, deploy, env, library

SRC = Path(__file__).resolve().parents[1] / "simplon"


class _Recorder(dict):
    """A spec that records every key a reader asks it for."""

    def __init__(self, base: dict) -> None:
        super().__init__(base)
        self.read: set[str] = set()

    def get(self, key, default=None):
        self.read.add(str(key))
        return super().get(key, default)

    def __getitem__(self, key):
        self.read.add(str(key))
        return super().__getitem__(key)


def _env_listing(document: dict) -> None:
    env.environments()  # reads the document the test set as the product's


def _packing(document: dict) -> None:
    spec = document["cd"]["environments"]["e"]
    spec["backend"] = "portainer"
    with pytest.raises(context.TaskRefused):    # no `compose:`, asked for after every other key it reads
        library._environment("e", spec)


#: Each module that calls `matrix_section`, with a call that makes it read a spec of the matrix it is handed.
READERS = {
    "manifest.environments": lambda doc: (environments.parse_data(doc), environments.declared_backends(doc)),
    "manifest.manifestmodel": lambda doc: manifestmodel._Export(None, "p", doc).environments(doc),  # type: ignore[arg-type]
    "tasks.deploy": lambda doc: (deploy.variable_roles(doc, "deploy:up"), deploy.variable_roles(doc, "deploy:down")),
    "tasks.carrier": lambda doc: (carrier._backends(doc), carrier.variable_roles(doc)),
    "tasks.completiongen": lambda doc: completiongen.environments_of(doc),
    "tasks.env": _env_listing,
    "tasks.library": _packing,      # si#1149
    # si#883 beside si#880: the derived run line's `--estate` reads an environment's `estate:`.
    "adapters.estates": lambda doc: estates.ci_estate(doc, estates.EstateSpec(env_var="E", paths={}), None),
}


def _modules_reading_the_matrix() -> set[str]:
    return {".".join(path.relative_to(SRC).with_suffix("").parts) for path in SRC.rglob("*.py")
            if "matrix_section(" in path.read_text(encoding="utf-8")}


def test_the_keys_are_the_ones_the_reader_reads():
    # act / assert: derived, and holding every key the ten reachable manifests use (measured 2026-12-08)
    assert set(environments.environment_keys()) >= {
        "backend", "description", "carrier", "stack", "repository", "required", "optional", "secret",
        "deploys", "directories", "container"}


def test_the_recorder_sees_what_the_reader_reads():
    # arrange: the case below holds vacuously if the recorder records nothing
    spec = _Recorder({"backend": "x"})

    # act
    environments.parse_data({"cd": {"environments": {"e": spec}, "default": "e"}})

    # assert
    assert spec.read == set(environments.environment_keys())


def test_every_reader_of_the_matrix_is_held_to_the_list():
    # act / assert: a new reader of the matrix joins `READERS`, or this names it
    assert _modules_reading_the_matrix() == set(READERS)


@pytest.mark.parametrize("module", sorted(READERS))
def test_no_reader_reads_a_key_the_list_lacks(module, monkeypatch, tmp_path):
    # arrange
    spec = _Recorder({"backend": "x"})
    document = {"cd": {"environments": {"e": spec}, "default": "e"}}
    monkeypatch.setattr(context, "_current", context.ProductContext("p", tmp_path, tmp_path / "p.yaml"))
    monkeypatch.setattr(context.ProductContext, "manifest_data", lambda self: document)

    # act
    READERS[module](document)

    # assert
    assert spec.read <= set(environments.environment_keys())


def test_an_unknown_key_is_refused_by_name():
    # act / assert: it used to be dropped without a word
    with pytest.raises(ValueError) as refused:
        environments.parse_data({"cd": {"environments": {"e": {"backend": "x", "requird": ["K"]}}, "default": "e"}})

    assert "does not take requird" in str(refused.value)


@pytest.mark.parametrize("key", environments.environment_keys())
def test_every_derived_key_is_taken(key):
    # arrange: a value each reader takes; `proxy` alone needs another key beside it, the carrier that has one (si#1338)
    values = {"backend": "x", "description": "d", "carrier": "", "stack": "", "repository": None,
              "required": [], "optional": [], "secret": [], "deploys": "latest", "directories": None,
              "container": None, "compose": "deploy/compose.yml", "estate": "a", "servers": {"web": {"argv": ["x"]}},
              "proxy": {"host": "app.lan", "port": 8081}}
    beside = {"carrier": "haus"} if key == "proxy" else {}
    document = {"carriers": {"haus": {"portainer": {"url_from": "HAUS"}, "proxy": {}}},
                "cd": {"environments": {"e": {"backend": "x", **beside, key: values[key]}}, "default": "e"}}

    # act / assert
    assert "e" in environments.parse_data(document).environments
