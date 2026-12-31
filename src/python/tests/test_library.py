"""`build:library`, `release:library` and the reader of `estate.yaml` (si#1149). AAA throughout."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest
import yaml

from simplon.adapters import githubpackages, instancerecord, library
from simplon.manifest import artifactsection, catalogue, context, environments
from simplon.manifest import load as manifest_load
from simplon.tasks import cipipeline, image, workflowgen
from simplon.tasks import library as task

COMPOSE = """services:
  app:
    image: "registry.example.org/shop:${SIMPLON_VERSION:?}"
    environment: { NAME: "$SHOP_NAME", PASSWORD: "${SHOP_PASSWORD:?}", COST: "$$5", PLACE: "${SHOP_PLACE:-}" }
"""

DESCRIBE = ["SHOP_NAME the name customers type", "SHOP_PASSWORD the password of the database",
            "SHOP_PLACE the town on the receipt"]


def document(**environment) -> dict:
    return {
        "product": "shop", "words": 2,
        "deploy": {"kind": "server", "source": {"artifacts": "app"}},
        "artifacts": {"app": {"kind": "image", "registry": "registry.example.org", "repository": "shop",
                              "dockerfile": "Dockerfile"},
                      "shop-library": {"kind": "directory", "registry": "localhost:5000", "repository": "shop-commands",
                                   "path": "build/library"}},
        "carriers": {"box": {"portainer": {"url_from": "BOX"}, "proxy": {}}},
        "commands": {"greet": {"impl": "shopcommands.greet:run", "help": "Say hello"},
                  "lint": {"impl": "shopcommands.lint:run", "help": "Lint"}},
        "ci": {"test": {"tasks": {"lint": {"command": "lint"}}}},
        "cd": {"default": "prod", "estates": {"paths": {"lab": "estates/lab.yaml"}},
               "deploy": {"tasks": {
                   "up": {"command": "deploy:up"}, "down": {"command": "deploy:down"}, "greet": {"command": "greet"}}},
               "monitor": {"tasks": {"status": {"command": "monitor:status"}}},
               "environments": {
                   "dev": {"backend": "docker", "container": {"name": "shop"}},
                   "prod": {"backend": "portainer", "carrier": "box", "stack": "shop", "compose": "deploy/compose.yml",
                            "estate": "lab", "required": ["SHOP_NAME", "SHOP_PASSWORD"], "optional": ["SHOP_PLACE"],
                            "secret": ["SHOP_PASSWORD"], **environment}}}}


def dependent() -> dict:
    """A product whose `up` runs a command first that stays in the checkout."""
    data = document()
    data["cd"]["deploy"]["tasks"]["up"]["depends_on"] = ["lint"]
    return data


def track(root: Path) -> None:
    """Every file below `root` as git tracks it; only those are packed."""
    subprocess.run(["git", "init", "-q", str(root)], check=True, timeout=30)
    subprocess.run(["git", "add", "-A", "-f"], cwd=root, check=True, timeout=30)


@pytest.fixture
def product(tmp_path, monkeypatch):
    """A product in tmp_path; the returned function writes its files and registers it."""
    def write(data: dict | None = None, compose: str = COMPOSE, requirements: str = "simplon[report]==0.93.0\npytest\n",
              pin: str = "") -> Path:
        for name, text in {"shop.yaml": json.dumps(data or document()), "deploy/compose.yml": compose,
                           "deploy/orchestrator/requirements.txt": requirements, "image.pin": pin,
                           "deploy/orchestrator/shopcommands/__init__.py": "",
                           "deploy/orchestrator/shopcommands/greet.py": "def run():\n    return 0\n",
                           "data/greeting.txt": "hello"}.items():
            (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
            (tmp_path / name).write_text(text)
        track(tmp_path)
        monkeypatch.setenv("LAUNCH_ORCH_DIR", str(tmp_path / "deploy/orchestrator"))
        monkeypatch.setenv("LAUNCH_IMAGE_PIN", str(tmp_path / "image.pin"))
        monkeypatch.syspath_prepend(str(tmp_path / "deploy/orchestrator"))
        monkeypatch.setattr(context, "_current", None)
        context.bootstrap("shop", tmp_path)
        return tmp_path / "build/library"
    return write


def build(**changes) -> int:
    return task.build(**{"library": "shop-library", "environments": ["prod"], "describe": DESCRIBE, **changes})


def packed(folder: Path) -> dict[str, bytes]:
    with zipfile.ZipFile(next(folder.glob("*.whl"))) as wheel:
        return {name: wheel.read(name) for name in wheel.namelist()}


def test_the_wheel_holds_the_deployment_and_nothing_of_the_checkout(product):
    # arrange
    folder = product()
    # act
    rc = build()
    # assert
    files = packed(folder)
    manifest = yaml.safe_load(files["simplon_library/manifest.yaml"])
    assert rc == 0 and files["simplon_library/root/deploy/compose.yml"].decode() == COMPOSE
    assert set(manifest) == {"product", "words", "deploy", "cd", "artifacts", "carriers"}
    assert manifest["carriers"] == {"box": {"portainer": {"url_from": "BOX", "from_estate": True}}}
    assert set(manifest["cd"]["environments"]) == {"prod"} and "estate" not in manifest["cd"]["environments"]["prod"]
    assert set(manifest["cd"]["deploy"]["tasks"]) == {"up", "down"} and "estates" not in manifest["cd"]
    assert list(manifest["artifacts"]) == ["app"] and "dockerfile" not in manifest["artifacts"]["app"]
    loaded = manifest_load.load(files["simplon_library/manifest.yaml"].decode(), catalogue=catalogue.load())
    assert loaded.groups["deploy"] == ("up", "down"), "the kernel that packed it reads it"


def test_the_note_says_what_a_shell_needs(product):
    # arrange
    folder = product()
    # act
    build()
    # assert
    note = dict(line.split("=", 1) for line in (folder / "library.txt").read_text().splitlines())
    assert note["product"] == "shop" and note["kernel"] == "0.93.0"
    assert note["image"] == "ghcr.io/marcozwyssig/simplon:v0.93.0"
    assert {"SHOP_PASSWORD", "BOX_TOKEN"} <= set(note["secrets"].split()) and "SHOP_NAME" not in note["secrets"]


def test_the_same_input_gives_the_same_wheel(product):
    # arrange
    folder = product()
    # act
    build()
    first = next(folder.glob("*.whl")).read_bytes()
    build()
    # assert
    assert next(folder.glob("*.whl")).read_bytes() == first


def test_pip_installs_the_wheel_with_a_product_command_and_its_files(product, tmp_path):
    # arrange
    folder = product(requirements="simplon==0.93.0\n")
    build(commands=["deploy greet"], files=["data"])
    # act: no dependency is fetched, the wheel alone is what is asked about
    subprocess.run([sys.executable, "-m", "pip", "install", "-q", "--no-deps", "--no-index", "--disable-pip-version-check",
                    "--target", str(tmp_path / "site"), str(next(folder.glob("*.whl")))], check=True, timeout=120)
    # assert
    site = tmp_path / "site"
    manifest = yaml.safe_load((site / "simplon_library/manifest.yaml").read_text())
    assert list(manifest["commands"]) == ["greet"] and "greet" in manifest["cd"]["deploy"]["tasks"]
    assert (site / "shopcommands/greet.py").is_file()
    assert (site / "simplon_library/root/data/greeting.txt").read_text() == "hello"


@pytest.mark.parametrize("make, call, said", [
    ({"requirements": "simplon>=0.90\n"}, {}, "no exact simplon version"),
    ({"requirements": "-e .[report]\n"}, {}, "-e ."),
    ({"requirements": "simplon==0.93.0\nrequests>=2\n"}, {"commands": ["deploy greet"]}, "requests>=2"),
    ({"pin": "ghcr.io/marcozwyssig/simplon:v0.92.0\n"}, {}, "0.92.0"),
    ({"data": document(proxy={"host": "shop.example.org"})}, {}, "proxy"),
    ({"data": document(proxy={"host": "shop.example.org", "port": 8081, "https": True, "paths": {"/api": 8082},
                              "login": {"path": "/api/check"}})}, {}, "proxy"),
    ({"data": document(compose=None, repository={"url": "github.com/example/shop"})}, {}, "compose"),
    ({"data": document(backend="own")}, {}, "backend"),
    ({"compose": "services: {app: {image: x, environment: {A: '${SHOP_COLOUR:-blue}'}}}"}, {}, "SHOP_COLOUR"),
    ({"compose": "services: {app: {image: x, env_file: app.env}}"}, {}, "env_file"),
    ({}, {"environments": ["prod", "uat"]}, "uat"),
    ({}, {"environments": []}, "environments"),
    ({}, {"describe": DESCRIBE[:2]}, "SHOP_PLACE"),
    ({}, {"describe": [*DESCRIBE, "SHOP_COLOUR the colour"]}, "SHOP_COLOUR"),
    ({"requirements": "simplon==0.93.0\n"}, {"commands": ["deploy wave"]}, "deploy wave"),
    ({}, {"files": ["nothing"]}, "nothing"),
    ({"data": dependent()}, {}, "lint"),
    ({}, {"library": "wheel"}, "wheel")])
def test_what_an_estate_could_not_run_is_refused_when_it_is_built(product, make, call, said):
    # arrange
    folder = product(**make)
    # act
    with pytest.raises((ValueError, RuntimeError)) as refused:
        build(**call)
    # assert
    assert said in str(refused.value) and not list(folder.glob("*.whl"))


def test_publish_pushes_the_wheel_and_the_note_with_the_version(product, monkeypatch):
    # arrange
    product()
    build()
    monkeypatch.setattr(image, "published", lambda _reference: True)
    pushed = {}
    monkeypatch.setattr(githubpackages, "push_files", lambda reference, folder, kind: pushed.update(
        {"reference": reference, **{path.name: path.read_text(errors="replace") for path in folder.iterdir()}}))
    # act
    rc = task.publish("shop-library", "v1.4.0")
    # assert
    assert rc == 0 and pushed["reference"] == "localhost:5000/shop-commands:v1.4.0"
    assert "version=v1.4.0\n" in pushed["library.txt"] and any(name.endswith(".whl") for name in pushed)


def test_an_image_outside_github_that_is_not_served_may_want_a_login(product, monkeypatch):
    # arrange: such a registry answers a private image without a login like a missing one
    product()
    build()
    monkeypatch.setattr(image, "published", lambda _reference: False)
    monkeypatch.setattr(githubpackages, "is_github_packages", lambda _registry: False)
    # act / assert
    with pytest.raises(context.TaskRefused, match="(?s)Publish the image first.*docker login "):
        task.publish("shop-library", "v1.4.0")


def test_publish_without_a_library_is_red(product):
    # arrange
    product()
    # act
    with pytest.raises(context.TaskRefused) as refused:
        task.publish("shop-library", "v1.4.0")
    # assert
    assert "build:library" in str(refused.value)


# --- estate.yaml ----------------------------------------------------------------------------------------------


def estate(tmp_path: Path, text: str) -> dict[str, library.Estate]:
    (tmp_path / "estate.yaml").write_text(text)
    return library.read(tmp_path / "estate.yaml")


def test_a_value_is_taken_as_it_is_written(tmp_path):
    # act
    found = estate(tmp_path, "library: x\nestates:\n  home:\n    file: home/devices.yaml\n    values:\n"
                             "      MODE: 0755\n      ON: no\n      AT: 12:30\n      EMPTY:\n")["home"]
    # assert
    assert {name: value.text for name, value in found.values.items()} == {
        "MODE": "0755", "ON": "no", "AT": "12:30", "EMPTY": ""}
    assert found.values["MODE"].line == 6 and found.file == "home/devices.yaml"


@pytest.mark.parametrize("text, said", [
    ("- a\n", "estate.yaml:1"), ("estates: {home: {value: {}}}\n", "`value:`"), ("other: 1\n", "`other:`"),
    ("estates:\n  home: {values: {A: 1}}\n  home: {values: {A: 2}}\n", "estate.yaml:3: `home`"),
    ("estates: {home: {values: {A: [1]}}}\n", "`A`"), ("estates:\n  home: {\n", "estate.yaml:"),
    ("estates:\n  home:\n    values:\n      A: hunter22: x\n", "estate.yaml:4"),
    ("estates:\n  home:\n    values:\n      A: *hunter22\n", "estate.yaml:4"),
    ("estates:\n  home:\n    values: {[hunter22]: x}\n", "estate.yaml:3"),
    ("estates:\n  home:\n    values: {A: \"hunter22\x01\"}\n", "estate.yaml:3")])
def test_a_file_that_cannot_be_meant_is_refused_with_its_line(tmp_path, text, said):
    # act
    with pytest.raises(context.TaskRefused) as refused:
        estate(tmp_path, text)
    # assert: the parser's own words can quote a value, so none of them is printed
    assert said in str(refused.value) and "hunter22" not in str(refused.value)


def test_a_file_that_is_not_utf8_is_refused_with_its_line(tmp_path):
    # arrange
    (tmp_path / "estate.yaml").write_bytes("library: x\n# caf\u00e9\n".encode("latin-1"))
    # act
    with pytest.raises(context.TaskRefused) as refused:
        library.read(tmp_path / "estate.yaml")
    # assert
    assert "estate.yaml:2" in str(refused.value) and "UTF-8" in str(refused.value)


@pytest.mark.parametrize("address, line", [
    ("https://admin:hunter22@portainer.example.org", True), ("https://hunter22@portainer.example.org", True),
    ("postgres://shop:hunter22@db/shop", True), ("https://portainer.example.org/a@b", False), ("a@example.org", False)])
def test_a_login_inside_an_address_is_refused(tmp_path, address, line):
    # arrange
    home = estate(tmp_path, f"estates:\n  home:\n    values:\n      SHOP_NAME: {address}\n")["home"]
    # act
    said = ""
    try:
        library.check(home, "home", KNOWN)
    except context.TaskRefused as refused:
        said = str(refused)
    # assert
    assert ("estate.yaml:4" in said and "login" in said) == line and "hunter22" not in said


KNOWN = {"SHOP_NAME": "plain", "SHOP_PASSWORD": "secret"}


def test_a_secret_in_the_file_is_refused_with_its_line_and_without_its_value(tmp_path):
    # arrange
    home = estate(tmp_path, "estates:\n  home:\n    values:\n      SHOP_NAME: shop\n      SHOP_PASSWORD: hunter22\n")["home"]
    # act
    with pytest.raises(context.TaskRefused) as refused:
        library.check(home, "home", KNOWN)
    # assert
    assert "estate.yaml:5" in str(refused.value) and "SHOP_PASSWORD" in str(refused.value)
    assert "hunter22" not in str(refused.value)


def test_a_name_nothing_reads_is_refused(tmp_path):
    # arrange
    home = estate(tmp_path, "estates: {home: {values: {SHOP_NAM: shop}}}\n")["home"]
    # act
    with pytest.raises(context.TaskRefused) as refused:
        library.check(home, "home", KNOWN)
    # assert
    assert "reads SHOP_NAM of" in str(refused.value) and "SHOP_NAME" in str(refused.value)


def test_missing_names_plain_and_secret_and_takes_an_empty_one_as_missing(tmp_path):
    # arrange: a plain value set in the environment only is not the estate's
    home = estate(tmp_path, "estates: {home: {values: {SHOP_NAME: '  '}}}\n")["home"]
    # act / assert
    assert library.missing(KNOWN, home, KNOWN, {"SHOP_NAME": "x"}) == (["SHOP_NAME"], ["SHOP_PASSWORD"])
    assert library.missing(KNOWN, home, KNOWN, {"SHOP_PASSWORD": "x"}) == (["SHOP_NAME"], [])


def test_the_names_a_run_needs_follow_what_it_does(product):
    # arrange
    product()
    data = context.current().manifest_data()
    env = environments.parse_data(data).environments["prod"]
    # act / assert: stopping a stack needs the way to Portainer and no value of the deployment
    assert library.needed(data, env, deploying=False) == ["BOX_URL", "BOX_TOKEN"]
    assert library.needed(data, env, deploying=True) == ["BOX_URL", "BOX_TOKEN", "SHOP_NAME", "SHOP_PASSWORD"]


@pytest.mark.parametrize("held, asked, deploys", [
    ("", "v1.0.0", "v1.0.0"), ("", "", ""), ("localhost:5000/shop:v1.4.0@sha256:ab", "", "v1.4.0"),
    ("localhost:5000/shop:v1.4.0@sha256:ab", "v1.4.0", "v1.4.0")])
def test_a_library_deploys_its_own_version(product, monkeypatch, held, asked, deploys):
    # arrange
    product()
    monkeypatch.setenv(instancerecord.LIBRARY_ENV, held)
    # act / assert
    assert library.version_to_deploy(asked) == deploys


def test_a_library_refuses_another_version_and_names_the_way(product, monkeypatch):
    # arrange
    product()
    monkeypatch.setenv(instancerecord.LIBRARY_ENV, "localhost:5000/shop:v1.4.0@sha256:ab")
    # act
    with pytest.raises(context.TaskRefused) as refused:
        library.version_to_deploy("v1.5.0")
    # assert
    assert "use v1.5.0" in str(refused.value)


# --- in a derived release -------------------------------------------------------------------------------------

RELEASE = """
product: shop
words: 2
deploy: { kind: server, source: { artifacts: app } }
artifacts:
  app: { kind: image, registry: ghcr.io/example, repository: shop, dockerfile: Dockerfile }
  shop-library: { kind: directory, registry: ghcr.io/example, repository: shop-commands, path: build/library }
  library-check: { kind: test-result, path: build/test/library.json }
  notes: { kind: release-notes, path: build/notes.md }
  tag: { kind: tag }
  gh: { kind: github-release }
  all: { kind: release }
ci:
  build:
    tasks:
      library: { command: "build:library", produces: { library: shop-library },
                 with: { environments: [prod], describe: ["SHOP_NAME the name customers type"] } }
  test:
    tasks:
      library: { command: "test:directory", level: system, consumes: { directory: shop-library }, produces: { test-result: library-check } }
  release:
    tasks:
      check: { command: "release:check" }
      notes: { command: "release:notes", produces: { release-notes: notes } }
      library-push: { command: "release:library", consumes: { directory: shop-library, evidence: [library-check] } }
      tag: { command: "release:tag", consumes: { release-notes: notes }, produces: { tag: tag } }
      gh-publish: { command: "release:github-publish", produces: { github-release: gh } }
      all: { depends_on: [check, notes, build library, test library, library-push, tag, gh-publish], passes: [tag],
             stop_on_failure: true, produces: { release: all }, help: "The release." }
cd:
  default: prod
  environments:
    prod: { backend: docker, container: { name: shop }, required: [SHOP_NAME] }
  deploy: { tasks: { up: { command: "deploy:up" } } }
"""


def test_a_derived_release_publishes_the_library_under_its_version():
    # arrange
    data = yaml.safe_load(RELEASE)
    loaded = manifest_load.load(RELEASE, catalogue=catalogue.load(), manifest_path="shop.yaml")
    entry = {one.key: one for one in cipipeline.workflows(loaded, data, product="shop")}["release"]
    # act
    jobs = yaml.safe_load(workflowgen.render(entry, manifest=loaded, product="shop", source="shop.yaml",
                                             artifacts=artifactsection.declared(data)))["jobs"]
    # assert: the version is handed to it, and a rehearsal does not publish
    (job, step), = [(job, step) for job in jobs.values() for step in job["steps"] if "library-push" in str(step.get("run"))]
    assert "--tag" in step["run"] and "dry_run" in str(step.get("if")) and job["permissions"]["packages"] == "write"


def test_packing_says_what_fell_away_at_a_site_it_packs_and_at_no_other(product, capsys):
    # arrange: both sites lose the secret, and one of them is packed
    data = document()
    prod = data["cd"]["environments"]["prod"]
    own = {"secret": []}
    data["cd"]["environments"]["prod"] = {**prod, "sites": {"a": own, "b": own}}
    data["cd"]["default"] = "prod-a"
    product(data)
    # act
    rc = build(environments=["prod-a"])
    # assert: whoever deploys from the library cannot see it, and who packs it can change it
    said = capsys.readouterr().err
    assert rc == 0 and said.count("warning: prod-a states a key itself, and so it is no longer secret: SHOP_PASSWORD") == 1
    assert "prod-b" not in said
