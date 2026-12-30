"""si#1334: a product with a firn model runs the firn image at every start of its launcher, so every job of every
generated workflow has that image before its first start, and a product on YAML gets the workflows it always had.

The property is read off the rendered files, not off the renderer's own idea of which step starts the launcher.
"""
from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from simplon.manifest import artifactsection
from simplon.manifest import catalogue as catalogue_mod
from simplon.manifest import context
from simplon.manifest import load as manifest_mod
from simplon.tasks import cipipeline, workflowgen, workflows

#: Which steps a manifest gives is said exactly here; the report the kernel adds has `test_placed_report.py`.
pytestmark = pytest.mark.usefixtures("no_placed_report")

START = "ghcr.io/o/firn:v1"

#: A push job, a matrix cell taking a file of another job, a gate, a nightly the release calls, a release with a
#: build and a publish, the release's site, a rollout and a declared job: every kind of job the kernel writes on Linux.
PRODUCT = """
product: app
words: 2
commands:
  ship: { impl: "simplon.test_impls:nullary", help: "Ship.", unattended: true }
artifacts:
  app: { kind: image, registry: ghcr.io/owner, repository: app, dockerfile: Dockerfile, context: ".",
         platforms: [linux/amd64] }
  app-oci: { kind: directory, path: build/image }
  app-checked: { kind: test-result, path: build/test/app-checked.json }
  dist: { kind: directory, path: dist }
  app-release: { kind: release }
ci:
  build:
    tasks:
      build: { command: "build:image", produces: { image: app, archive: app-oci } }
      wheel: { command: "toolchain:run", unattended: true, produces: { out: dist }, with: { command: "true" } }
      site: { command: "build:site" }
  test:
    tasks:
      unit: { command: ship, level: unit, type: functional, ci: { python: ["3.14"] } }
      wheel: { command: "test:wheel", level: system, consumes: { wheel: dist }, ci: { python: ["3.14"] },
               with: { argv: "app --help", expect: "usage" } }
      image: { command: "test:image", level: system, consumes: { image: app }, produces: { test-result: app-checked },
               with: { argv: "app --help", expect: "usage" } }
      system: { command: ship, level: system, type: functional }
      lab: { command: ship, level: system, type: functional }
      lab-all: { depends_on: [lab], ci: { gate: { label: needs-lab } }, help: l }
      nightly: { depends_on: [system], ci: { cadence: nightly }, help: n }
  release:
    tasks:
      check: { command: "release:check" }
      tag: { command: "release:tag" }
      image:
        command: "release:image"
        consumes: { image: app, archive: app-oci, evidence: [app-checked] }
        with: { also: [latest] }
      all: { depends_on: [check, tag], passes: [tag], produces: { release: app-release }, stop_on_failure: true,
             help: p }
website: { image: "hugomods/hugo:exts-0.148.2", pages: release, by: "build site" }
workflows:
  own:
    exception: "a test fixture"
    on: { workflow_dispatch: null }
    permissions: { contents: read }
    jobs:
      typed: { runs-on: ubuntu-latest, steps: [{ command: build site }] }
      script: { runs-on: ubuntu-latest, permissions: { contents: write }, steps: [{ run: "./app.sh help" }] }
      other: { runs-on: ubuntu-latest, steps: [{ run: "echo nothing of the product" }] }
"""
SELF_HOSTED = PRODUCT + "runner: { kind: self-hosted-debian, labels: ghr-9 }\n"
#: A command that runs a pinned private image, which a job of ci.yml then keeps a login for (si#1130).
PINNED = SELF_HOSTED.replace("      system: { command: ship, level: system, type: functional }\n", "      system: { command: ship, level: system, type: functional }\n"
                             '      model: { command: "test:model", unattended: true, with: { image: "ghcr.io/o/tool:v2" } }\n')
#: The release itself runs that image, which its own pull step (si#1135) used to fetch after the first start.
RELEASE_RUNS_IT = PINNED.replace("depends_on: [check, tag]", "depends_on: [release check, test model, release tag]")


#: Every job of `PRODUCT` that starts the launcher.
STARTING = {"ci/ci", "ci/test-unit-python", "ci/test-wheel-python", "ci-test-lab-all/test-lab-all",
            "ci-test-nightly/test-nightly", "release/release", "release/artifacts", "release/image", "release/docs",
            "own/typed", "own/script"}


def _texts(product: str, start_image: str | None, root: Path) -> dict[str, str]:
    loaded = manifest_mod.load(product, catalogue=catalogue_mod.load(), manifest_path="app.yaml")
    data = yaml.safe_load(product)
    return {workflow.key: workflowgen.render(workflow, manifest=loaded, product="app", source="app.yaml",
                                             environments=data, artifacts=artifactsection.declared(data))
            for workflow in workflows.assemble(loaded, data, product="app", root=root, start_image=start_image)
            if workflow.generated}


def _jobs(texts: dict[str, str]):
    for key, text in texts.items():
        doc = yaml.safe_load(text)
        for name, job in doc["jobs"].items():
            yield f"{key}/{name}", job, job.get("permissions", doc.get("permissions"))


def _starts(job: dict) -> list[int]:
    return [at for at, step in enumerate(job.get("steps", ())) if "app.sh" in step.get("run", "")]


def _asks(job: dict) -> list[tuple[int, dict]]:
    return [(at, step) for at, step in enumerate(job.get("steps", ())) if "IMAGES" in step.get("env", {})]


@pytest.mark.parametrize("product", [PRODUCT, SELF_HOSTED, PINNED, RELEASE_RUNS_IT],
                         ids=["hosted", "self-hosted", "pinned", "release-runs-a-pin"])
def test_every_job_that_starts_the_launcher_has_the_firn_image_before_its_first_start(product, tmp_path):
    # act
    jobs = {name: (job, scopes) for name, job, scopes in _jobs(_texts(product, START, tmp_path))}

    # assert: the population is the jobs the ticket names, so a set that lost one cannot pass
    assert {name for name, (job, _) in jobs.items() if _starts(job)} == STARTING
    for name, (job, scopes) in jobs.items():
        starts, asks = _starts(job), _asks(job)
        if not starts:
            assert not asks, f"{name} starts no launcher and needs no login"
            continue
        assert len(asks) == 1, f"{name} logs in {len(asks)} times"
        at, step = asks[0]
        assert at < starts[0], f"{name} starts the launcher at step {starts[0]} and has the image after step {at}"
        assert START in step["env"]["IMAGES"].split(), name
        assert scopes["packages"] in ("read", "write"), (name, scopes)


def test_a_product_on_yaml_gets_no_step_and_no_scope(tmp_path):
    """None is a product on YAML: no job of it names the image, and none pulls anything the manifest does not pin."""
    # act
    jobs = list(_jobs(_texts(SELF_HOSTED, None, tmp_path)))

    # assert
    assert {name for name, job, _ in jobs if _starts(job)} == STARTING
    assert [name for name, job, _ in jobs if _asks(job)] == []


@pytest.mark.parametrize("product, kept", [
    (PRODUCT, set()),
    (SELF_HOSTED, {"ci/ci", "ci-test-lab-all/test-lab-all", "ci-test-nightly/test-nightly"}),
    (PINNED, {"ci/ci", "ci/test-unit-python", "ci/test-wheel-python", "ci-test-lab-all/test-lab-all",
              "ci-test-nightly/test-nightly"}),
], ids=["hosted", "self-hosted", "pinned"])
def test_a_job_keeps_a_login_only_where_it_kept_one_or_may_have_no_docker_yet(product, kept, tmp_path):
    """si#1135's rule: the pull form keeps none. The login form stays for a job of the CI files that logs in for the
    manifest's pins (si#1130), and on a kind whose docker the kernel's bootstrap brings, which cannot pull yet."""
    # act
    held = {name for name, job, _ in _jobs(_texts(product, START, tmp_path))
            if any(step["name"] == cipipeline.REGISTRY_LOGIN_NAME for _, step in _asks(job))}

    # assert
    assert held == kept


def test_the_images_a_release_job_runs_are_pulled_by_the_one_step(tmp_path):
    # act
    jobs = {name: job for name, job, _ in _jobs(_texts(RELEASE_RUNS_IT, START, tmp_path))}

    # assert
    assert [step["env"]["IMAGES"] for _, step in _asks(jobs["release/release"])] == [f"{START} ghcr.io/o/tool:v2"]


def test_the_leaves_of_a_ci_job_wait_for_the_pull(tmp_path):
    """A leaf that runs unless cancelled would start the launcher after a refused pull and be red without a reason."""
    # act
    (job,) = [job for name, job, _ in _jobs(_texts(PRODUCT, START, tmp_path)) if name == "ci/ci"]

    # assert
    waiting = [step for step in job["steps"] if "!cancelled()" in str(step.get("if", ""))]
    assert waiting and all("steps.prepare_registry.outcome == 'success'" in step["if"] for step in waiting)


def test_the_release_grants_the_nightly_it_calls_the_scope_its_pull_needs(tmp_path):
    """A called workflow lowers its caller's scopes and never raises them (si#1167)."""
    # act
    scopes = {name: held for name, _, held in _jobs(_texts(PRODUCT, START, tmp_path))}

    # assert
    assert scopes["release/ci-test-nightly"]["packages"] == "read"


def test_an_image_on_another_registry_is_not_asked_of_ghcr_io(tmp_path):
    """The run's token is ghcr.io's alone, so there is nothing to log in with."""
    # act / assert
    assert [name for name, job, _ in _jobs(_texts(PRODUCT, "registry.example/firn:v1", tmp_path)) if _asks(job)] == []


_DERIVED_CELLS = PRODUCT.replace("      system: { command: ship, level: system, type: functional }\n", "      system: { command: ship, level: system, type: functional }\n"
                                 "      cells: { command: ship, level: system, type: functional, ci: { platforms: [linux-x64, macos-arm64] } }\n")
_WINDOWS = PRODUCT.replace("typed: { runs-on: ubuntu-latest", "typed: { runs-on: windows-latest")
_OWN_MATRIX = PRODUCT.replace("typed: { runs-on: ubuntu-latest,", "typed: { runs-on: \"${{ matrix.os }}\", "
                              "strategy: { matrix: { os: [ubuntu-latest, macos-15-intel] } },")


@pytest.mark.parametrize("product, job, machine", [
    (_DERIVED_CELLS, "job 'test-cells-platforms'", "macos-latest"),
    (_WINDOWS, "job 'typed'", "windows-latest"),
    (_OWN_MATRIX, "job 'typed'", "macos-15-intel"),
], ids=["derived-cells", "declared-job", "declared-matrix"])
def test_a_macos_or_windows_job_of_a_product_with_a_model_is_refused_at_generation(product, job, machine, tmp_path):
    # act
    with pytest.raises(ValueError) as refused:
        _texts(product, START, tmp_path)

    # assert
    said = str(refused.value)
    assert job in said and machine in said and "si#456, M2.4" in said and "YAML manifest" in said
    assert _texts(product, None, tmp_path)


def test_a_macos_job_that_starts_no_launcher_is_not_refused(tmp_path):
    product = PRODUCT.replace("other: { runs-on: ubuntu-latest", "other: { runs-on: macos-latest")

    # act / assert
    assert _texts(product, START, tmp_path)


def test_the_verb_hands_the_products_own_image_on(tmp_path, monkeypatch):
    """`support github workflows` asks `ProductContext.start_image`, and its refusal (a broken pin file) is the
    verb's: nothing is generated for a product nobody can say has a model."""
    # arrange
    (tmp_path / "app.yaml").write_text(PRODUCT, encoding="utf-8")
    ctx = context.ProductContext(name="app", root=tmp_path, manifest_path=tmp_path / "app.yaml")
    monkeypatch.setattr(context, "_current", ctx)
    monkeypatch.setattr(context.ProductContext, "start_image", lambda self: START)

    # act
    rc = workflows.generate()

    # assert
    assert rc == 0
    assert START in (tmp_path / ".github/workflows/release.yml").read_text(encoding="utf-8")

    # arrange: the refusal
    def refuse(self):
        raise context.ManifestRefused("the pin file is broken")
    monkeypatch.setattr(context.ProductContext, "start_image", refuse)

    # act / assert
    with pytest.raises(context.ManifestRefused, match="the pin file is broken"):
        workflows.generate(check=True)
