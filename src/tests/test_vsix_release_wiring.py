"""si#549 task 5 (the first test to load a `kind: vsix` entry through the real `manifest.load`; the task tests
read entries through artifactsection and never reached the loader, which is how `source:` hid): the three vsix coordinates wire into a product's derived release with no kernel change.

firn's shape: `build extension` packs the .vsix, `test vsix` checks it, and the release aggregate's member
`release open-vsx` consumes both and passes the `OVSX_PAT` secret by name. The derivation behind these three
tests is generic (si#789 chooses what is built on the tag, si#836 hands a leaf's `env: pass:` names the secret
of that name, rule 8 orders a publish member before `release:github-publish`); this file pins that the new
coordinates take part in it as any other publish does. NOT covered: the promotion job that downloads what
`artifacts` built and runs the publish, which a product writes by hand until si#916.

AAA throughout.
"""
import pytest
import yaml

from simplon.manifest import artifactsection
from simplon.manifest import catalogue as catalogue_mod
from simplon.manifest import load as manifest_mod
from simplon.tasks import cipipeline, releasepipeline, workflowgen

_DIGEST = "a" * 64

_HEAD = f"""
product: app
artifacts:
  ext:
    kind: vsix
    path: build/ext.vsix
    image: node:22.12.0@sha256:{_DIGEST}
    extension: src/ext
  ext-check: {{ kind: test-result, path: build/test/ext.json }}
  app-notes: {{ kind: release-notes, path: build/release/notes.md }}
  app-tag: {{ kind: tag }}
  app-gh: {{ kind: github-release }}
  app-release: {{ kind: release }}
ci:
  build:
    commands:
      extension: {{ task: "build:vsix-pack", produces: {{ vsix: ext }} }}
  test:
    commands:
      vsix: {{ task: "test:vsix", consumes: {{ vsix: ext }}, produces: {{ test-result: ext-check }} }}
  release:
    commands:
      check: {{ task: "release:check" }}
      notes: {{ task: "release:notes", produces: {{ release-notes: app-notes }} }}
      open-vsx: {{ task: "release:open-vsx", consumes: {{ vsix: ext, evidence: [ext-check] }},
                   env: {{ pass: [OVSX_PAT] }} }}
      tag: {{ task: "release:tag", consumes: {{ release-notes: app-notes }}, produces: {{ tag: app-tag }} }}
      gh-publish: {{ task: "release:github-publish", produces: {{ github-release: app-gh }} }}
"""


def _product(members: str = "check, notes, open-vsx, tag, gh-publish") -> str:
    return _HEAD + (f"      all: {{ depends_on: [{members}], passes: [tag], produces: {{ release: app-release }},\n"
                    f"              stop_on_failure: true, help: 'The release.' }}\n")


def _load(text: str):
    return manifest_mod.load(text, catalogue=catalogue_mod.load(), manifest_path="app.yaml")


def test_the_extension_is_built_and_checked_on_the_tag():
    # arrange
    text = _product()

    # act
    words = [leaf.words for leaf in releasepipeline.producers_on_tag(_load(text), yaml.safe_load(text))]

    # assert
    assert words == ["build extension", "test vsix"]


def test_the_publish_gets_ovsx_pat_from_the_secret_of_that_name():
    # arrange: the build and the check are members, as in firn's own aggregate: a publish in the `release` job
    # whose bytes the `artifacts` job (which waits for `release`) built would be a loop, so the derivation
    # refuses it and the product writes that publish into its promotion job (si#916)
    text = _product("check, notes, extension, vsix, open-vsx, tag, gh-publish")
    loaded = _load(text)
    data = yaml.safe_load(text)
    entry = {w.key: w for w in cipipeline.workflows(loaded, data, product="app")}["release"]

    # act
    doc = yaml.safe_load(workflowgen.render(entry, manifest=loaded, product="app", source="app.yaml",
                                            artifacts=artifactsection.declared(data)))
    steps = doc["jobs"]["release"]["steps"]
    handed = [s for s in steps if "OVSX_PAT" in (s.get("env") or {})]

    # assert
    assert len(handed) == 1
    assert handed[0]["env"]["OVSX_PAT"] == "${{ secrets.OVSX_PAT }}"
    assert "open-vsx" in handed[0]["run"]
    assert "secrets." not in "".join(str(s.get("run", "")) for s in steps)


def test_open_vsx_is_a_publish_member_so_the_github_publish_comes_after():
    # act
    ok = _load(_product("check, notes, open-vsx, tag, gh-publish"))

    # assert
    assert ok.plan_for("all", group="release")[-1] == "gh-publish"
    with pytest.raises(ValueError, match=r"plans 'open-vsx' after 'gh-publish'"):
        _load(_product("check, notes, tag, gh-publish, open-vsx"))
