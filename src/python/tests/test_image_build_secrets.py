"""si#1360: `secrets:` on an image are handed to its build as build secrets, by name and never by value.

Docker is a recorded stand-in here; `test_image_per_platform_e2e.py` reads a private registry in a real build for a
foreign platform and looks for the value in every layer, the history and the output.
"""
from __future__ import annotations

import json
import os

import pytest
import yaml

from simplon.adapters import docker, githubpackages
from simplon.kernel.run import Result
from simplon.manifest import catalogue, context, launcherenv, load as manifest_mod
from simplon.manifest.context import ProductContext
from simplon.model.work import Task
from simplon.tasks import cipipeline, deploy, image

VALUE = "s3cr3t-value"
_MANIFEST = """
product: demo
words: 2
artifacts:
  plain: { kind: image, registry: ghcr.io/owner, repository: plain, dockerfile: Dockerfile, context: . }
  app: { kind: image, registry: ghcr.io/owner, repository: app, dockerfile: Dockerfile, context: ., secrets: [MAVEN_TOKEN] }
  base: { kind: image, registry: ghcr.io/owner, repository: base, dockerfile: Dockerfile, context: ., tag: "1", secrets: [BASE_TOKEN] }
  many: { kind: image, registry: ghcr.io/owner, repository: many, dockerfile: Dockerfile, context: ., contexts: [base], secrets: [MAVEN_TOKEN, GITHUB_TOKEN], platforms: [linux/amd64, linux/arm64] }
  many-oci: { kind: directory, path: build/many }
  seen: { kind: test-result, path: build/seen.json }
  seen-many: { kind: test-result, path: build/seen-many.json }
ci:
  build:
    tasks:
      plain: { command: "build:image", produces: { image: plain } }
      app: { command: "build:image", produces: { image: app } }
      many: { command: "build:image", produces: { image: many, archive: many-oci } }
  test:
    tasks:
      app: { command: "test:image", level: system, consumes: { image: app }, produces: { test-result: seen } }
      many: { command: "test:image", level: system, consumes: { image: many }, produces: { test-result: seen-many } }
  release:
    tasks:
      app: { command: "release:image", consumes: { image: app, evidence: [seen] } }
      many: { command: "release:image", consumes: { image: many, evidence: [seen-many] } }
      many-archive: { command: "release:image", consumes: { image: many, archive: many-oci, evidence: [seen-many] } }
"""


@pytest.fixture(autouse=True)
def calls(tmp_path, monkeypatch):
    (tmp_path / "demo.yaml").write_text(_MANIFEST, encoding="utf-8")
    (tmp_path / "Dockerfile").write_text("FROM scratch\n", encoding="utf-8")
    monkeypatch.setattr(context, "_current", ProductContext("demo", tmp_path, tmp_path / "demo.yaml"))
    monkeypatch.setattr(docker, "ensure_docker", lambda: None)
    monkeypatch.setattr(image, "provenance", lambda root: {})
    monkeypatch.setattr(image, "prepare_builder", lambda platforms: (True, []))
    for name in ("MAVEN_TOKEN", "BASE_TOKEN", "GITHUB_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    made: list[tuple[list[str], dict[str, str]]] = []
    monkeypatch.setattr(image, "run", lambda argv, **_: Result(0, "", ""))
    monkeypatch.setattr(image, "stream", lambda argv, **_: made.append((list(argv), dict(os.environ))) or 0)
    return made


def _load():
    return manifest_mod.load(_MANIFEST, catalogue=catalogue.load(), manifest_path="demo.yaml")


def test_a_build_names_its_secret_and_hands_the_value_over_in_the_environment_alone(calls, monkeypatch):
    monkeypatch.setenv("MAVEN_TOKEN", VALUE)
    assert image.build(name="app", tag="1") == 0
    (argv, environ), = calls
    assert argv[argv.index("--secret") + 1] == "id=MAVEN_TOKEN,env=MAVEN_TOKEN"
    assert environ["MAVEN_TOKEN"] == VALUE
    assert VALUE not in " ".join(argv)


def test_an_image_without_secrets_builds_with_the_line_it_had(calls):
    assert image.build(name="plain", tag="1") == 0
    assert "--secret" not in calls[0][0]


@pytest.mark.parametrize("value", [None, "", "  "])
def test_an_unset_or_empty_secret_builds_nothing(calls, monkeypatch, capsys, value):
    """Measured with buildx 0.39.1: an unset variable becomes an empty secret, and the build stays green."""
    if value is not None:
        monkeypatch.setenv("MAVEN_TOKEN", value)
    assert image.build(name="app", tag="1") == 1
    assert not calls
    assert "MAVEN_TOKEN" in "".join(capsys.readouterr())


def test_a_bake_hands_each_target_its_own_images_secrets_by_name(calls, monkeypatch, tmp_path):
    monkeypatch.setenv("MAVEN_TOKEN", VALUE)
    monkeypatch.setenv("BASE_TOKEN", VALUE + "-base")
    monkeypatch.setattr(githubpackages, "token", lambda: VALUE + "-gh")
    assert image.build(name="many", tag="1", platform="linux/arm64") == 0
    text = (tmp_path / "build/docker/bake-many.json").read_text(encoding="utf-8")
    targets = json.loads(text)["target"]
    assert targets["base"]["secret"] == ["id=BASE_TOKEN,env=BASE_TOKEN"]
    assert targets["many__linux_arm64"]["secret"] == ["id=MAVEN_TOKEN,env=MAVEN_TOKEN", "id=GITHUB_TOKEN,env=GITHUB_TOKEN"]
    assert VALUE not in text
    assert calls[0][1]["GITHUB_TOKEN"] == VALUE + "-gh"
    assert "GITHUB_TOKEN" not in os.environ


def test_the_manifest_hands_a_command_the_secrets_its_build_needs_and_no_others():
    commands = _load().tasks
    passed = {f"{group}.{name}": spec.env_pass for group, members in commands.items() for name, spec in members.items()
              if isinstance(spec, Task)}
    assert passed["build.plain"] == () and passed["build.app"] == ("MAVEN_TOKEN",)
    assert passed["build.many"] == ("MAVEN_TOKEN", "BASE_TOKEN")    # GITHUB_TOKEN is the task's own `token: github`
    assert passed["release.many"] == ("MAVEN_TOKEN", "BASE_TOKEN")  # its push bakes again out of the builder's cache
    assert passed["release.app"] == () and passed["release.many-archive"] == () and passed["test.app"] == ()


def test_a_derived_step_gets_the_secret_from_the_one_of_its_name():
    spec = _load().tasks["build"]["app"]
    env = {each.env_name: each.env_value for each in cipipeline.leaf_env(spec, "build app", "ci")}
    assert env["MAVEN_TOKEN"] == "${{ secrets.MAVEN_TOKEN }}"


def test_the_launchers_forward_the_names():
    document = yaml.safe_load(_MANIFEST)
    declared = launcherenv.declared(document, derive=lambda task: deploy.variables_read(document, task))
    assert set(declared) == {"MAVEN_TOKEN", "BASE_TOKEN"}


@pytest.mark.parametrize("written, said", [
    ("[ghp_x-1!]", "not the name of a variable"),
    ("MAVEN_TOKEN", "must be a list"),
])
def test_what_is_no_name_is_refused_at_load_without_repeating_it(written, said):
    text = _MANIFEST.replace("secrets: [MAVEN_TOKEN] }", f"secrets: {written} }}")
    with pytest.raises(ValueError, match=said) as refused:
        manifest_mod.load(text, catalogue=catalogue.load(), manifest_path="demo.yaml")
    assert "ghp_x" not in str(refused.value)
