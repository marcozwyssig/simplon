"""si#935: `build:image` hands `system_packages:` to a real Dockerfile through real docker.

The unit tests in `test_tasks_image.py` hold the argv and the bake file; this holds what the Dockerfile
receives. The Dockerfile is the documented one in miniature: `ARG SYSTEM_PACKAGES_APK` and the `:?` guard,
with `echo` where a real one runs `apk add`, so nothing is installed from the network - the guard and the
argument are under test here, the real install is si#935's acceptance.
"""
import subprocess
import uuid

import pytest

from conftest import docker_is_usable
from simplon.manifest import context
from simplon.manifest.context import ProductContext
from simplon.tasks import image

pytestmark = pytest.mark.skipif(not docker_is_usable(), reason="no docker daemon here to build an image with")

DOCKERFILE = """\
FROM alpine:3.22@sha256:2e0b81d60597f449baa56dc25d355367869d2dca4cd57e866f1e2b52af3eb55f
ARG SYSTEM_PACKAGES_APK
RUN echo "${SYSTEM_PACKAGES_APK:?declared in system_packages.apk}" > /packages
"""


@pytest.fixture
def product(tmp_path, monkeypatch):
    """A product under `tmp_path` declaring image `probe`; it writes its manifest with `extra` appended
    and yields the reference the build tags. Not a git checkout, so `tag: e2e` is declared. The image is
    removed afterwards, built or not."""
    registry = f"localhost/si935e2e-{uuid.uuid4().hex[:8]}"
    ref = f"{registry}/probe:e2e"
    (tmp_path / "Dockerfile").write_text(DOCKERFILE, encoding="utf-8")
    monkeypatch.setattr(context, "_current", ProductContext("demo", tmp_path, tmp_path / "demo.yaml"))

    def write(extra: str = "", build_args: str = "") -> str:
        (tmp_path / "demo.yaml").write_text(f"""\
product: demo
words: 2
artifacts:
  probe:
    kind: image
    registry: {registry}
    repository: probe
    dockerfile: Dockerfile
    context: .
    tag: e2e
{build_args}{extra}""", encoding="utf-8")
        return ref

    try:
        yield write
    finally:
        subprocess.run(["docker", "image", "rm", "--force", ref], capture_output=True, check=False)


def _packages(ref: str) -> str:
    return subprocess.run(["docker", "run", "--rm", ref, "cat", "/packages"], capture_output=True, text=True,
                          check=True, timeout=120).stdout.strip()


def test_the_declared_list_reaches_the_dockerfile(product):
    # arrange
    ref = product("system_packages:\n  apk: [graphviz, font-liberation=2.1.5-r1]\n")

    # act
    rc = image.build(name="probe")

    # assert
    assert rc == 0
    assert _packages(ref) == "graphviz font-liberation=2.1.5-r1"


def test_without_the_section_the_guard_turns_the_build_red(product, capfd):
    # arrange: no `system_packages:`, so no argument - the guard is what makes that loud
    product()

    # act
    rc = image.build(name="probe")

    # assert
    assert rc != 0
    out, err = capfd.readouterr()
    assert "declared in system_packages.apk" in out + err


def test_a_declared_build_arg_wins_in_the_built_image(product):
    # arrange
    ref = product("system_packages:\n  apk: [graphviz, font-liberation]\n",
                  build_args="    build_args:\n      SYSTEM_PACKAGES_APK: graphviz\n")

    # act
    rc = image.build(name="probe")

    # assert
    assert rc == 0
    assert _packages(ref) == "graphviz"
