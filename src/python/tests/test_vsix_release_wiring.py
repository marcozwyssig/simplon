"""si#549 task 5: how the three vsix coordinates meet the derived release, as it is today.

The first test to load a `kind: vsix` entry through the real `manifest.load`; the task tests read entries
through artifactsection and never reached the loader, which is how `source:` hid.

THE SPEC'S SHAPE IS NOT DERIVABLE YET, and that is pinned rather than hidden. `build extension` packs the .vsix,
`test vsix` checks it, and the release aggregate's member `release open-vsx` consumes both: si#789 builds the
two producers once, on the tag, in the `artifacts` job, which waits for `release`, so the publish in `release`
would need `artifacts` and the derivation refuses the loop. The producer selection is still what a promotion
job relies on, so it is pinned too. Since si#916 the release derives that job when `release open-vsx` is no
member of the aggregate (test_release_promotion.py); a member still loops, as Marco's decision derives a
promotion job only outside the aggregate.

THE SHAPE THAT DERIVES IS UNSAFE FOR THE TOKEN AND TO RERUN. The `release` job packs and publishes in one
checkout, so the extension's install scripts run in the tree the token's container reads (security review of
si#549: they can write the product's `.git`, which no check can tell from a real commit). And with build and
test as members of the aggregate, the `release` job
packs, a rerun packs again, and a .vsix is not reproducible (si#549 Task 6 F3: three packs of one tree, three
digests). After an upload whose read-back timed out, the rerun's bytes differ and `release:open-vsx` refuses
the tag for good. It is used below only to show how the secret reaches the publish (si#836) and that a
publish member comes before `release:github-publish` (rule 8), which hold for either shape.

AAA throughout.
"""
import re

import pytest
import yaml

from simplon.manifest import artifactsection
from simplon.manifest import catalogue as catalogue_mod
from simplon.manifest import load as manifest_mod
from simplon.tasks import cipipeline, releasepipeline, workflowgen

_DIGEST = "a" * 64

#: The derivation's refusal for the spec's shape, copied from the real message (handoff.py's job-loop check).
_LOOP = ("workflow 'release': jobs need each other: release -> artifacts -> release - an artifact one of them "
         "consumes is produced by a job that waits for it; move a producer or a consumer so the jobs form a chain")

_HEAD = f"""
product: app
words: 2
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
    tasks:
      extension: {{ command: "build:vsix-pack", produces: {{ vsix: ext }} }}
  test:
    tasks:
      vsix: {{ command: "test:vsix", level: system, consumes: {{ vsix: ext }}, produces: {{ test-result: ext-check }} }}
  release:
    tasks:
      check: {{ command: "release:check" }}
      notes: {{ command: "release:notes", produces: {{ release-notes: app-notes }} }}
      open-vsx: {{ command: "release:open-vsx", consumes: {{ vsix: ext, evidence: [ext-check] }},
                   env: {{ pass: [OVSX_PAT] }} }}
      tag: {{ command: "release:tag", consumes: {{ release-notes: app-notes }}, produces: {{ tag: app-tag }} }}
      gh-publish: {{ command: "release:github-publish", produces: {{ github-release: app-gh }} }}
"""


def _product(members: str = "check, notes, open-vsx, tag, gh-publish") -> str:
    return _HEAD + (f"      all: {{ depends_on: [{members}], passes: [tag], produces: {{ release: app-release }},\n"
                    f"              stop_on_failure: true, help: 'The release.' }}\n")


def _load(text: str):
    return manifest_mod.load(text, catalogue=catalogue_mod.load(), manifest_path="app.yaml")


def test_the_extension_is_built_and_checked_on_the_tag():
    # The producer selection a promotion job relies on, over the spec's shape (whose `release` job itself is
    # refused, see the next test).
    # arrange
    text = _product()

    # act
    words = [leaf.words for leaf in releasepipeline.producers_on_tag(_load(text), yaml.safe_load(text))]

    # assert
    assert words == ["build extension", "test vsix"]


def test_the_spec_shape_with_the_publish_a_member_is_refused_as_a_job_loop():
    # arrange: open-vsx a member, build and test producers on the tag
    text = _product()
    loaded = _load(text)
    data = yaml.safe_load(text)

    # act / assert: the derivation's own sentence; si#916 derives the job only for a command outside the aggregate
    with pytest.raises(ValueError, match=re.escape(_LOOP)):
        entry = {w.key: w for w in cipipeline.workflows(loaded, data, product="app")}["release"]
        workflowgen.render(entry, manifest=loaded, product="app", source="app.yaml",
                           artifacts=artifactsection.declared(data))


def test_the_publish_gets_ovsx_pat_from_the_secret_of_that_name():
    # arrange: the build and the check are members, the one shape that derives today. It packs in the
    # `release` job, so a rerun repacks and is NOT rerun-safe (module docstring); used here for the secret only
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
