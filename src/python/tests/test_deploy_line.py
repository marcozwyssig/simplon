"""si#879: the line `deploy:up` logs names what it deploys, also for `local`, whose resolved tag is empty.

Measured before: `deploy up --version local` logged `deploying  to dev (local)` - two spaces where the version
belongs, for exactly the case where a person most wants to know what was started.

AAA; the name states the behaviour under test.
"""
from types import SimpleNamespace

import pytest

from simplon.manifest import context
from simplon.manifest.context import ProductContext
from simplon.tasks import deploy

_SERVER = """
words: 2
artifacts:
  app: { kind: image, registry: ghcr.io/acme, repository: demo-app, dockerfile: Dockerfile }
deploy:
  kind: server
  source: { artifacts: app }
"""


@pytest.fixture
def said(tmp_path, monkeypatch):
    """A server product deploying to `dev` on a backend that does nothing; returns the lines `log.info` got."""
    path = tmp_path / "demo.yaml"
    path.write_text(_SERVER, encoding="utf-8")
    monkeypatch.setattr(context, "_current", ProductContext("demo", tmp_path, path))
    monkeypatch.setattr(deploy, "_environment", lambda: SimpleNamespace(
        name="dev", backend="local", required=(), optional=(), secret=()))
    monkeypatch.setattr(deploy, "_newest", lambda source: "sha-849de28")
    monkeypatch.setattr(deploy, "_serves", lambda source, tag: True)
    monkeypatch.setattr(deploy.backend, "resolve",
                        lambda env, backends: SimpleNamespace(deploy=lambda env, version: 0))
    lines: list[str] = []
    monkeypatch.setattr(deploy.log, "info", lines.append)
    return lines


def test_local_names_the_current_build(said):
    # act
    deploy.up("local")

    # assert
    assert said == ["deploying local (the current build) to dev (local)"]


def test_latest_names_the_tag_it_resolved_to(said):
    # act
    deploy.up("latest")

    # assert
    assert said == ["deploying sha-849de28 to dev (local)"]


def test_a_named_version_names_itself(said):
    # act
    deploy.up("1.4.0")

    # assert
    assert said == ["deploying 1.4.0 to dev (local)"]
