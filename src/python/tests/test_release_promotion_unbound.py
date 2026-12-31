"""si#1164 (Marco, 2026-12-16, option D): a promotion job starts from a fresh checkout, and its downloads come only
from its leaves' `consumes:`. A promotion leaf whose task declares an input port the command leaves unbound would
read what never reaches its job - green at derive, red at run time. Refused at derive, a DIAGNOSIS.

Which ports count: every input port of a product task (it declared what it reads), and an input port with a
`param:` of a catalogue task (the body is handed the artifact's name and reads it). A catalogue port without
`param:` (`evidence`, `published`) stays allowed unbound.

The known limit, pinned below: a product task that declares no input port at all says nothing the kernel can read,
so its promotion job still derives green. Reopens with the first product-task promotion leaf in a reachable
manifest (then option B, a statement that it reads nothing, or C, running it in the `release` job).

AAA throughout.
"""
import pytest
import yaml

import test_release_promotion as vsx
from simplon.manifest import artifactsection
from simplon.manifest import catalogue as catalogue_mod
from simplon.manifest import load as manifest_mod
from simplon.tasks import cipipeline, workflowgen

_JAR_PRODUCT = """
product: app
words: 2
commands:
  jar: {{ impl: "simplon.test_impls:nullary", unattended: true, output: {{ jar: {{ accepts: file }} }} }}
  check-jar: {{ impl: "simplon.test_impls:nullary", unattended: true, input: {{ jar: {{ accepts: file }} }},
               output: {{ result: {{ accepts: test-result }} }} }}
  publish: {{ impl: "simplon.test_impls:pinned_rc", unattended: true, publishes: true{ports} }}
artifacts:
  app-jar: {{ kind: file, path: build/app.jar }}
  app-jar-check: {{ kind: test-result, path: build/test/jar.json }}
  app-notes: {{ kind: release-notes, path: build/release/notes.md }}
  app-tag: {{ kind: tag }}
  app-release: {{ kind: release }}
ci:
  build:
    tasks:
      jar: {{ command: jar, produces: {{ jar: app-jar }}, help: "The jar." }}
  test:
    tasks:
      jar: {{ command: check-jar, level: system, type: functional, consumes: {{ jar: app-jar }}, produces: {{ result: app-jar-check }}, help: "Checks it." }}
  release:
    tasks:
      check: {{ command: "release:check" }}
      notes: {{ command: "release:notes", produces: {{ release-notes: app-notes }} }}
      tag: {{ command: "release:tag", consumes: {{ release-notes: app-notes }}, produces: {{ tag: app-tag }} }}
      publish: {{ command: publish{binds}, help: "Publishes the jar." }}
      all: {{ depends_on: [check, notes, build jar, test jar, tag], passes: [tag], produces: {{ release: app-release }},
             stop_on_failure: true, help: 'The release.' }}
"""

_PORTS = ", input: { jar: { accepts: file }, evidence: { accepts: test-result } }"


def _jar(ports: str = _PORTS, binds: str = "") -> str:
    return _JAR_PRODUCT.format(ports=ports, binds=binds)


def _jobs(text: str) -> dict:
    loaded = manifest_mod.load(text, catalogue=catalogue_mod.load(), manifest_path="app.yaml")
    data = yaml.safe_load(text)
    entry = {w.key: w for w in cipipeline.workflows(loaded, data, product="app")}["release"]
    return yaml.safe_load(workflowgen.render(entry, manifest=loaded, product="app", source="app.yaml",
                                             artifacts=artifactsection.declared(data)))["jobs"]


def _downloads(job: dict) -> list[str]:
    return sorted(step["with"]["name"] for step in job["steps"]
                  if str(step.get("uses", "")).startswith("actions/download-artifact"))


def test_a_product_promotion_leaf_with_an_unbound_input_port_is_refused_by_name():
    # arrange: the task declares it reads a jar; the command binds only the evidence
    text = _jar(binds=", consumes: { evidence: [app-jar-check] }")

    # act / assert: the message names the command, the port, its kind and the way out
    with pytest.raises(ValueError, match=r"'release publish' publishes in a job of its own .* port 'jar'"
                                         r" \(a `file`\) .* `consumes: \{ jar: <artifact> \}`"):
        _jobs(text)


def test_a_product_promotion_leaf_whose_input_ports_are_bound_gets_what_it_reads():
    # arrange
    text = _jar(binds=", consumes: { jar: app-jar, evidence: [app-jar-check] }")

    # act
    jobs = _jobs(text)

    # assert: the job downloads the jar the release job built
    assert _downloads(jobs["publish"]) == ["app-jar", "app-jar-check"]


def test_a_catalogue_promotion_leaf_with_an_unbound_param_port_is_refused_by_name():
    # arrange: `release:open-vsx` binds its evidence and leaves `vsix` (param `name`) unbound
    text = vsx._product().replace("consumes: { vsix: ext, evidence: [ext-check] }",
                                  "consumes: { evidence: [ext-check] }")

    # act / assert
    with pytest.raises(ValueError, match=r"'release open-vsx' publishes in a job of its own .* port 'vsix'"):
        vsx._jobs(text)


def test_a_catalogue_port_without_a_param_stays_allowed_unbound():
    # arrange: `release:image`'s `published` port has no `param:`; the leaf binds the rest
    text = """
product: app
words: 2
artifacts:
  img: { kind: image, registry: ghcr.io, repository: owner/app, dockerfile: Dockerfile, context: ., platforms: [linux/amd64] }
  img-oci: { kind: directory, path: build/oci }
  img-check: { kind: test-result, path: build/test/img.json }
  app-notes: { kind: release-notes, path: build/release/notes.md }
  app-tag: { kind: tag }
  app-release: { kind: release }
ci:
  build:
    tasks:
      image: { command: "build:image", produces: { image: img, archive: img-oci } }
  test:
    tasks:
      image: { command: "test:image", level: system, consumes: { image: img }, produces: { test-result: img-check } }
  release:
    tasks:
      check: { command: "release:check" }
      notes: { command: "release:notes", produces: { release-notes: app-notes } }
      tag: { command: "release:tag", consumes: { release-notes: app-notes }, produces: { tag: app-tag } }
      push: { command: "release:image", consumes: { image: img, archive: img-oci, evidence: [img-check] } }
      all: { depends_on: [check, notes, build image, test image, tag], passes: [tag], produces: { release: app-release },
             stop_on_failure: true, help: 'The release.' }
"""

    # act
    jobs = _jobs(text)

    # assert
    assert "push" in jobs
    assert "img-oci" in _downloads(jobs["push"])


def test_known_limit_a_product_task_with_no_input_port_still_derives_green():
    """The limit Marco accepted (option D): a product task that declares no input port says nothing the kernel can
    read, so its promotion job still derives with no download. If this turns red, the limit moved - update the
    ticket's reopen note (the first product-task promotion leaf in a reachable manifest: then B or C)."""
    # arrange
    text = _jar(ports="")

    # act
    jobs = _jobs(text)

    # assert
    assert jobs["publish"]["needs"] == "release"
    assert _downloads(jobs["publish"]) == []
