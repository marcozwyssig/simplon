"""si#880 against a real container: `deploy:up`/`deploy:down` on `backend: docker` with no backend of the
product's own, the way the ticket measured agile-cockpit's on 2026-11-24.

The image is built here from `alpine:3.20` (already used by this suite) with a HEALTHCHECK that passes only
when the declared value reached the container BY NAME and the declared volume is mounted - so "healthy" is a
statement about the data this backend passes, not only about a process that runs. The tag is unique per run,
and the container, its volume and the image are removed whatever the outcome.

AAA; the name states the behaviour under test.
"""
from __future__ import annotations

import gzip
import uuid

import pytest

from conftest import docker_is_usable
from simplon.adapters import backend
from simplon.kernel import secrets
from simplon.kernel.run import run
from simplon.manifest import context
from simplon.tasks import deploy, monitor

needs_docker = pytest.mark.skipif(not docker_is_usable(), reason="no docker daemon here to run a container in")

#: Interval 1 s, retries 3, no start period: a floor of 3 s, and healthy within a few seconds.
DOCKERFILE = """FROM alpine:3.20
HEALTHCHECK --interval=1s --timeout=2s --retries=3 CMD test -n "$SECRET_KEY" && test -f /data/ok
CMD ["sh", "-c", "echo key=$SECRET_KEY && touch /data/ok && exec sleep 300"]
"""


@pytest.fixture
def product(tmp_path, monkeypatch):
    """A product whose manifest declares one image and one `backend: docker` environment, the image built."""
    run_id = uuid.uuid4().hex[:8]
    name, volume, tag = f"si880-e2e-{run_id}", f"si880-e2e-{run_id}", f"e2e-{run_id}"
    ref = f"ghcr.io/si880-e2e/app:{tag}"
    (tmp_path / "Dockerfile").write_text(DOCKERFILE)
    built = run(["docker", "build", "-q", "-t", ref, str(tmp_path)], timeout=300)
    assert built.ok, built.err
    document = {
        "artifacts": {"app": {"kind": "image", "registry": "ghcr.io/si880-e2e", "repository": "app",
                              "dockerfile": "Dockerfile", "context": ".", "tag": tag}},
        "deploy": {"kind": "server", "source": {"artifacts": "app"}},
        "cd": {"default": "local", "environments": {"local": {
            "backend": "docker", "required": ["SECRET_KEY"], "secret": ["SECRET_KEY"],
            "container": {"name": name, "ports": ["127.0.0.1::8080"], "volumes": [f"{volume}:/data"],
                          "health_budget_s": 60}}}},
    }
    monkeypatch.setattr(context, "_current", context.ProductContext("p", tmp_path, tmp_path / "p.yaml"))
    monkeypatch.setattr(context.ProductContext, "manifest_data", lambda self: document)
    monkeypatch.setattr(backend, "_REGISTERED", {})
    monkeypatch.setenv(context.ENVIRONMENT_ENV, "local")
    monkeypatch.setenv("SECRET_KEY", f"k-880-{run_id}")
    yield {"document": document, "name": name}
    run(["docker", "rm", "-f", name], timeout=60)
    run(["docker", "volume", "rm", "-f", volume], timeout=60)
    run(["docker", "rmi", "-f", ref], timeout=60)
    secrets.reset()


def _status() -> str:
    return deploy.drivable_backends()["docker"].status(deploy._environment())


@needs_docker
def test_up_down_on_the_kernels_docker_backend_against_a_real_container(product, capfd, tmp_path):
    # act: up, a second up, status, down twice, status
    first = deploy.up("local")
    running = _status()
    second = deploy.up("local")
    what_runs, logs = monitor.status(), monitor.collect_logs()
    said = capfd.readouterr().out
    down = deploy.down()
    again = deploy.down()
    gone = _status()

    # assert: healthy (so the value and the volume arrived); the second up is docker's own conflict
    assert first == 0
    assert "running healthy" in running
    assert second == 125
    # si#1015, si#684: the record came back from the container, and its log was written
    assert (what_runs, logs) == (0, 0)
    assert "local: local since 20" in said and f"{product['name']}  running healthy" in said
    written = gzip.decompress((tmp_path / "build" / "logs" / f"{product['name']}.log.gz").read_bytes()).decode()
    assert "key=" in written and "k-880-" not in written  # the secret the container printed is masked
    assert (down, again) == (0, 0)
    assert gone.endswith("absent")


@needs_docker
def test_a_budget_under_the_real_images_floor_starts_nothing(product):
    # arrange: the floor is 0 + 3 x 1 = 3
    product["document"]["cd"]["environments"]["local"]["container"]["health_budget_s"] = 2

    # act / assert
    with pytest.raises(context.TaskRefused) as refused:
        deploy.up("local")

    assert "floor of 3s" in str(refused.value)
    assert _status().endswith("absent")


@needs_docker
def test_no_required_value_starts_nothing(product, monkeypatch):
    # arrange
    monkeypatch.delenv("SECRET_KEY")

    # act / assert
    with pytest.raises(ValueError) as refused:
        deploy.up("local")

    assert "SECRET_KEY" in str(refused.value)
    assert _status().endswith("absent")
