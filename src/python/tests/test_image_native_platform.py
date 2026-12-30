"""si#675: `platform: native` is the docker daemon's own platform, and the run says which.

Docker is a recorded stand-in; `test_image_per_platform_e2e.py` asks a real daemon.
"""
from __future__ import annotations

import pytest

from simplon.adapters import docker
from simplon.kernel.run import Result
from simplon.manifest import context
from simplon.manifest.context import ProductContext
from simplon.tasks import image

_MANIFEST = """
product: demo
words: 2
artifacts:
  app: { kind: image, registry: ghcr.io/owner, repository: demo, dockerfile: Dockerfile, context: ., platforms: [linux/amd64, linux/arm64/v8] }
  plain: { kind: image, registry: ghcr.io/owner, repository: plain, dockerfile: Dockerfile, context: . }
ci:
  test:
    tasks:
      image: { command: "test:image", level: system, consumes: { image: app }, with: { platform: native } }
"""


class _Docker:
    def __init__(self) -> None:
        self.calls: list[list[str]] = []
        self.platform = "linux/amd64\n"

    def run(self, argv, **_) -> Result:
        self.calls.append(list(argv))
        return Result(0, self.platform if argv[:2] == ["docker", "version"] else "", "")

    def stream(self, argv, **_) -> int:
        self.calls.append(list(argv))
        return 0


@pytest.fixture(autouse=True)
def daemon(tmp_path, monkeypatch):
    (tmp_path / "demo.yaml").write_text(_MANIFEST, encoding="utf-8")
    (tmp_path / "Dockerfile").write_text("FROM scratch\n", encoding="utf-8")
    monkeypatch.setattr(context, "_current", ProductContext("demo", tmp_path, tmp_path / "demo.yaml"))
    monkeypatch.setattr(docker, "ensure_docker", lambda: None)
    monkeypatch.setattr(image, "provenance", lambda root: {})
    monkeypatch.setattr(image, "prepare_builder", lambda platforms: (True, []))
    fake = _Docker()
    monkeypatch.setattr(image, "run", fake.run)
    monkeypatch.setattr(image, "stream", fake.stream)
    return fake


@pytest.mark.parametrize("answer, target", [("linux/amd64\n", "app__linux_amd64"),
                                            ("linux/arm64\n", "app__linux_arm64_v8")])
def test_native_builds_the_declared_platform_the_daemon_has_and_says_which(daemon, capsys, answer, target):
    daemon.platform = answer
    assert image.build(name="app", tag="1", platform="native") == 0
    bake = next(call for call in daemon.calls if call[:3] == ["docker", "buildx", "bake"])
    assert bake[-1] == target
    assert f"`platform: native` is {answer.strip()}" in "".join(capsys.readouterr())


def test_native_runs_the_image_of_the_daemons_platform(daemon):
    assert image.smoke(name="app", tag="1", platform="native") == 0
    started = next(call for call in daemon.calls if call[:2] == ["docker", "run"])
    assert "linux/amd64" in started and "ghcr.io/owner/demo:1-linux-amd64" in started


def test_a_daemon_that_does_not_say_its_platform_is_red_and_builds_nothing(daemon, capsys):
    daemon.platform = ""
    assert image.build(name="app", tag="1", platform="native") == 1
    assert "did not say" in "".join(capsys.readouterr())
    assert not [call for call in daemon.calls if "bake" in call]


def test_a_daemon_of_a_platform_the_image_does_not_declare_is_red(daemon, capsys):
    daemon.platform = "linux/riscv64\n"
    assert image.build(name="app", tag="1", platform="native") == 1
    assert "not built for linux/riscv64" in "".join(capsys.readouterr())


def test_an_image_without_platforms_is_native_anyway(daemon):
    assert image.build(name="plain", tag="1", platform="native") == 0
    assert any(call[:2] == ["docker", "build"] for call in daemon.calls)


def test_the_platform_that_was_said_is_the_one_docker_is_told(daemon, monkeypatch):
    """DOCKER_DEFAULT_PLATFORM decides for a command line that names none, whatever the log said."""
    monkeypatch.setenv("DOCKER_DEFAULT_PLATFORM", "linux/arm64")
    assert image.build(name="plain", tag="1", platform="native") == 0
    assert image.smoke(name="plain", tag="1", platform="native") == 0
    for verb in ("build", "run"):
        call = next(call for call in daemon.calls if call[:2] == ["docker", verb])
        assert call[call.index("--platform") + 1] == "linux/amd64"


def test_without_a_platform_docker_is_told_none(daemon):
    assert image.build(name="plain", tag="1") == 0 and image.smoke(name="plain", tag="1") == 0
    assert not [call for call in daemon.calls if "--platform" in call]


def test_a_test_pinned_to_native_counts_as_a_run_on_the_daemons_platform(daemon):
    assert image.run_platforms("app", ("linux/amd64", "linux/arm64/v8")) == {"linux/amd64": [("test", "image")]}
