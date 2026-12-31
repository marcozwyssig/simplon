"""`with: also:` of the two tasks that take it is a list of tags, asked when the manifest is loaded (si#1163).

AAA; the name states the behaviour under test.
"""
import pytest

from simplon.manifest import catalogue as catalogue_mod
from simplon.manifest import load as manifest_mod

_PRODUCT = """
product: app
words: 2
artifacts:
  app: { kind: image, registry: ghcr.io/owner, repository: app, tag: "1", dockerfile: Dockerfile }
  site: { kind: directory, path: build/site, media_type: application/zip, registry: ghcr.io/owner, repository: s, tag: a }
  checked: { kind: test-result, path: build/test/u.json }
commands:
  probe: { impl: "simplon.test_impls:nullary", help: probe, input: { it: { accepts: %(kind)s } }, output: { res: { accepts: test-result } } }
ci:
  test:
    tasks:
      it: { command: probe, level: system, type: functional, consumes: { it: %(name)s }, produces: { res: checked } }
  release:
    tasks:
      push: { command: "release:%(task)s", consumes: { %(kind)s: %(name)s, evidence: [checked] }, with: { also: %(also)s } }
"""
TASKS = [("image", "image", "app"), ("artifact", "directory", "site")]


def _load(task: str, kind: str, name: str, also: str):
    text = _PRODUCT % {"task": task, "kind": kind, "name": name, "also": also}
    return manifest_mod.load(text, catalogue=catalogue_mod.load(), manifest_path="app.yaml")


@pytest.mark.parametrize("task,kind,name", TASKS)
@pytest.mark.parametrize("also", ["latest", "null", "{ latest: true }", "[1.0]", "['']", "[latest, ' ']"])
def test_anything_but_a_list_of_tags_is_refused_with_the_command_and_the_way_to_write_it(task, kind, name, also):
    with pytest.raises(ValueError, match=r"`release push` declares `with: also: .*write `with: \{ also: \[latest\] \}`"):
        _load(task, kind, name, also)


@pytest.mark.parametrize("task,kind,name", TASKS)
@pytest.mark.parametrize("also,read", [("[latest]", ["latest"]), ("[latest, stable]", ["latest", "stable"]), ("[]", [])])
def test_a_list_of_tags_is_read_as_written(task, kind, name, also, read):
    assert _load(task, kind, name, also).tasks["release"]["push"].with_["also"] == read
