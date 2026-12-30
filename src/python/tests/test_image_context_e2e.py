"""`build:image` leaves the declared outputs out of the build context, against a real daemon (si#964).

The unit tests in test_tasks_image.py read the ignore file the kernel writes; this one asks BuildKit what it
made of it. The image COPYs its whole context, so what reaches `/ctx` is what was sent: a large declared test
output must be absent, a product's own `.dockerignore` line must still hold, and its `!` re-include must
still bring one file back. Both routes are measured, because they hand the copy over differently: `docker
build --file` and a bake file's `dockerfile`.
"""
import os
import shutil
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path

import pytest

import simplon

from test_toolchain_cache_dir import IMAGE, needs_docker

CHILD = """
import sys
from pathlib import Path
from simplon.manifest import context
from simplon.tasks import image
tree, name, tag = sys.argv[1:4]
context._current = context.ProductContext("sictx", Path(tree), Path(tree) / "sictx.yaml")
sys.exit(image.build(name, tag=tag))
"""

MANIFEST = """
words: 2
artifacts:
  plain: { kind: image, registry: localhost/si964, repository: plain, dockerfile: Dockerfile, context: . }
  baked: { kind: image, registry: localhost/si964, repository: baked, dockerfile: Dockerfile, context: .,
           platforms: [linux/amd64] }
suites:
  runs:
    - { name: unit, level: unit, type: functional, command: unit-tests, results: clear, results_from: tests/allure-results }
    - { name: integration, level: integration, type: functional, command: it-tests, results_from: 'tests/run*1' }
"""

#: Large enough that streaming it would be seen, small enough for a unit of the suite.
LARGE = 32 * 1024 * 1024


def _tree(base: Path) -> Path:
    tree = base / "tree"
    (tree / "tests" / "allure-results").mkdir(parents=True)
    (tree / "sictx.yaml").write_text(MANIFEST, encoding="utf-8")
    (tree / "Dockerfile").write_text(f"FROM {IMAGE}\nCOPY . /ctx\n", encoding="utf-8")
    (tree / "source.txt").write_text("kept\n", encoding="utf-8")
    (tree / "secret.txt").write_text("the product's own line keeps this out\n", encoding="utf-8")
    with open(tree / "tests" / "allure-results" / "large.bin", "wb") as large:
        large.write(os.urandom(LARGE))
    (tree / "tests" / "allure-results" / "keep.json").write_text("{}\n", encoding="utf-8")
    # a declared path with a glob character in it: written as a pattern, it would also drop its neighbour
    (tree / "tests" / "run*1").mkdir()
    (tree / "tests" / "run*1" / "out.json").write_text("{}\n", encoding="utf-8")
    (tree / "tests" / "run-1").mkdir()
    (tree / "tests" / "run-1" / "fixture.json").write_text("{}\n", encoding="utf-8")
    (tree / ".dockerignore").write_text("secret.txt\n!tests/allure-results/keep.json\n", encoding="utf-8")
    return tree


@needs_docker
@pytest.mark.skipif(subprocess.run(["docker", "buildx", "version"], capture_output=True).returncode != 0,
                    reason="no buildx here")
@pytest.mark.parametrize("name", ["plain", "baked"])
def test_measured_a_declared_test_output_never_reaches_the_image_and_the_products_own_lines_still_hold(name):
    # arrange
    base = Path(tempfile.mkdtemp(prefix="si964-", dir="/tmp"))
    tree = _tree(base)
    tag = f"e2e-{uuid.uuid4().hex[:8]}"
    reference = f"localhost/si964/{name}:{tag}"
    subprocess.run(["docker", "pull", "-q", IMAGE], capture_output=True, timeout=300)
    environ = {**os.environ, "PYTHONPATH": str(Path(simplon.__file__).resolve().parents[1])}

    # act
    try:
        done = subprocess.run([sys.executable, "-c", CHILD, str(tree), name, tag], capture_output=True,
                              text=True, env=environ, timeout=600)
        listed = subprocess.run(["docker", "run", "--rm", reference, "find", "/ctx", "-type", "f"],
                                capture_output=True, text=True, timeout=120)
    finally:
        # by name and never by id (si#743): `rmi -f <id>` takes away every name of an image, another process's too
        images = subprocess.run(["docker", "images", "--format", "{{.Repository}}:{{.Tag}}", "--filter",
                                 f"reference=localhost/si964/{name}:{tag}*"], capture_output=True, text=True).stdout.split()
        subprocess.run(["docker", "rmi", "-f", *images], capture_output=True)
        shutil.rmtree(base, ignore_errors=True)

    # assert
    files = set(listed.stdout.split())
    assert done.returncode == 0, done.stdout + done.stderr
    assert listed.returncode == 0, listed.stdout + listed.stderr
    assert "/ctx/source.txt" in files and "/ctx/Dockerfile" in files
    assert "/ctx/tests/allure-results/large.bin" not in files
    assert "/ctx/secret.txt" not in files
    assert "/ctx/tests/allure-results/keep.json" in files
    assert "/ctx/tests/run*1/out.json" not in files
    assert "/ctx/tests/run-1/fixture.json" in files
