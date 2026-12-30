"""si#1334: a product with a firn model runs the firn image at every start of its launcher, so every job of every
generated workflow has that image before its first start, and a product on YAML gets the workflows it always had.

The property is read off the rendered files, not off the renderer's own idea of which step starts the launcher.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml

from simplon.adapters import modelstart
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


_CACHED = _DERIVED_CELLS + "handoffs: cache\n"
#: Two jobs that take the manifest, each under a condition of its own.
_TWO = _WINDOWS.replace("typed: { runs-on: windows-latest,", "typed: { runs-on: windows-latest, if: \"github.ref != 'x'\",").replace("other: { runs-on: ubuntu-latest, steps: [{ run: \"echo nothing of the product\" }]",
                        "other: { runs-on: macos-latest, if: \"github.ref == 'refs/heads/main'\", steps: [{ command: build site }]")


def _taker(product: str, key: str, name: str, root: Path) -> tuple[dict, dict]:
    """The job `name` of the workflow `key`, and the workflow's jobs."""
    jobs = yaml.safe_load(_texts(product, START, root)[key])["jobs"]
    return jobs[name], jobs


@pytest.mark.parametrize("product, key, name", [
    (_DERIVED_CELLS, "ci", "test-cells-platforms"),
    (_CACHED, "ci", "test-cells-platforms"),
    (_WINDOWS, "own", "typed"),
    (_OWN_MATRIX, "own", "typed"),
], ids=["derived-cells", "through-the-cache", "declared-job", "declared-matrix"])
def test_a_macos_or_windows_job_takes_the_manifest_from_a_linux_job_of_its_run(product, key, name, tmp_path):
    """si#1458. That each start then checks what it took is `test_modelstart`'s."""
    # act
    job, jobs = _taker(product, key, name, tmp_path)

    # assert: the taker waits, says where the manifest is, has it before its first start, and pulls nothing
    said = json.loads(job["env"][modelstart.RESULT_ENV])
    maker = jobs[said["job"]]
    needs = job["needs"] if isinstance(job["needs"], list) else [job["needs"]]
    assert said["job"] in needs and said["product"] == "app" and said["path"] == modelstart.HANDED_FILE
    assert said["sha256"] == f"${{{{ needs.{said['job']}.outputs.sha256 }}}}"
    scripts = [str(step.get("run", "")) for step in job["steps"]]
    taken = next(at for at, step in enumerate(job["steps"]) if step.get("name", "").startswith("Take simplon-delivery-model-"))
    starts = [at for at, script in enumerate(scripts) if "app.sh" in script or "app.cmd" in script or "matrix.entry" in script]
    assert starts and taken < starts[0]
    assert _asks(job) == []

    # assert: the maker runs on Linux, has the image before its start, and may read it and write nothing
    assert maker["runs-on"] == "ubuntu-latest"
    assert [step["env"]["IMAGES"] for _, step in _asks(maker)] == [START]
    assert maker["permissions"] == {"contents": "read", "packages": "read"}
    assert "exec ./app.sh support model show --hand-on" in [step.get("run") for step in maker["steps"]]


def test_the_other_jobs_of_such_a_workflow_stay_as_they_are(tmp_path):
    # act
    without, with_cells = (yaml.safe_load(_texts(product, START, tmp_path)["ci"])["jobs"]
                           for product in (PRODUCT, _DERIVED_CELLS))

    # assert
    assert set(with_cells) - set(without) == {"test-cells-platforms", "delivery-model"}
    assert {name: with_cells[name] for name in without if name != "ci"} == {
        name: job for name, job in without.items() if name != "ci"}
    assert modelstart.RESULT_ENV not in str(with_cells["ci"])


def test_one_job_hands_on_to_all_of_a_workflow_and_waits_for_no_condition_that_only_some_have(tmp_path):
    # act
    jobs = yaml.safe_load(_texts(_TWO, START, tmp_path)["own"])["jobs"]

    # assert
    assert [name for name in jobs if name.startswith("delivery-model")] == ["delivery-model"]
    assert {jobs[name]["needs"] for name in ("typed", "other")} == {"delivery-model"}
    assert "if" not in jobs["delivery-model"]


def test_it_runs_only_when_the_one_job_it_is_for_runs(tmp_path):
    # arrange
    product = _WINDOWS.replace("typed: { runs-on: windows-latest,",
                               "typed: { runs-on: windows-latest, needs: script, if: needs.script.outputs.go == 'yes',")

    # act
    job, jobs = _taker(product, "own", "typed", tmp_path)

    # assert
    assert jobs["delivery-model"]["if"] == job["if"] == "needs.script.outputs.go == 'yes'"
    assert jobs["delivery-model"]["needs"] == "script" and job["needs"] == ["script", "delivery-model"]


def test_a_release_job_on_macos_takes_the_manifest_of_the_commit_it_checks_out(tmp_path):
    # arrange
    product = PRODUCT.replace("depends_on: [check, tag]", "depends_on: [check, test mac, release tag]").replace(
        "      system: { command: ship, level: system, type: functional }\n", "      system: { command: ship, level: system, type: functional }\n"
        "      mac: { help: m, depends_on: [system], ci: { cadence: manual, runner: github-macos-arm64 } }\n")

    # act
    job, jobs = _taker(product, "release", "test-mac", tmp_path)
    maker = jobs["delivery-model"]

    # assert
    checked_out = [step["with"].get("ref") for each in (job, maker) for step in each["steps"]
                   if str(step.get("uses", "")).startswith("actions/checkout@")]
    assert checked_out == ["${{ needs.commit.outputs.commit }}"] * 2
    assert maker["needs"] == "commit" and job["needs"] == ["commit", "delivery-model"]
    # what every command of these jobs is read from is made in a workspace no other job left something in
    assert workflowgen.EMPTY_NAME in [step.get("name") for step in maker["steps"]]


def test_a_nightly_on_macos_the_release_calls_may_read_the_image_and_hands_on_under_its_own_name(tmp_path):
    """A called workflow cannot raise its caller's scopes, and its artifacts are the calling run's (si#1167)."""
    # arrange
    product = PRODUCT.replace("ci: { cadence: nightly }", "ci: { cadence: nightly, runner: github-macos-arm64 }").replace(
        "typed: { runs-on: ubuntu-latest", "typed: { runs-on: macos-latest")

    # act
    docs = {key: yaml.safe_load(text) for key, text in _texts(product, START, tmp_path).items()}
    sent = [step["with"]["name"] for doc in docs.values() for step in doc["jobs"].get("delivery-model", {}).get("steps", ())
            if str(step.get("uses", "")).startswith("actions/upload-artifact@")]

    # assert
    assert docs["release"]["jobs"]["ci-test-nightly"]["permissions"]["packages"] == "read"
    assert sorted(sent) == ["simplon-delivery-model-ci-test-nightly", "simplon-delivery-model-own"]


def test_a_product_on_yaml_has_no_such_job(tmp_path):
    # act
    texts = _texts(_DERIVED_CELLS, None, tmp_path)

    # assert
    assert "delivery-model" not in "".join(texts.values()) and modelstart.RESULT_ENV not in "".join(texts.values())


def test_a_job_that_makes_its_own_checkout_is_refused_at_generation(tmp_path):
    """The manifest goes into the checkout the kernel makes, and the job's own would take it away again."""
    # arrange
    product = _WINDOWS.replace("typed: { runs-on: windows-latest,", "typed: { runs-on: windows-latest, checkout: false,")

    # act
    with pytest.raises(ValueError) as refused:
        _texts(product, START, tmp_path)

    # assert
    said = str(refused.value)
    assert "job 'typed'" in said and "windows-latest cannot run a Linux container" in said and "`checkout: false`" in said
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
