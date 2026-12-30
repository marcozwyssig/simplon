"""`test:image` with `caches:` against a real daemon, as a non-root uid (si#866).

The unit tests in test_tasks_image.py read the line; this one runs it. What it asks is what firn's builder
job needed and `mount:` could not give: the image under test writes into a cache outside the tree, the
write is green as the caller, and what was written is on the host, the caller's. The harness is
test_toolchain_cache_dir.py's, so both tasks are measured the same way.
"""
import os
import shutil
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path

import simplon
from simplon.adapters import hostpath

from test_toolchain_cache_dir import IMAGE, UID, _as_a_caller, needs_docker

CHILD = """
import sys
from pathlib import Path
from simplon.manifest import context
from simplon.tasks import image
tree, tag = sys.argv[1:3]
context._current = context.ProductContext("sicache", Path(tree), Path(tree) / "sicache.yaml")
sys.exit(image.smoke("app", tag=tag, argv="sh -c 'touch /cache/c/x && echo wrote'", expect="wrote",
                     caches=[{"dir": "c", "path": "/cache/c"}]))
"""


@needs_docker
def test_measured_an_image_under_test_writes_its_dir_cache_as_the_caller():
    # arrange: the pinned image under the reference the product's `app` would be built as
    base = Path(tempfile.mkdtemp(prefix="si866-", dir="/tmp"))
    tag = f"e2e-{uuid.uuid4().hex[:8]}"
    reference = f"localhost/si866/app:{tag}"
    tree = base / "tree"
    tree.mkdir()
    (tree / "Dockerfile").write_text(f"FROM {IMAGE}\n", encoding="utf-8")
    (tree / "sicache.yaml").write_text(
        "words: 2\ngroups: {}\ninstance: { env_var: SICACHE_INSTANCE, default: main, max_id_len: 12 }\n"
        "artifacts:\n  app: { kind: image, registry: localhost/si866, repository: app, dockerfile: Dockerfile, "
        "context: . }\n", encoding="utf-8")
    subprocess.run(["docker", "pull", "-q", IMAGE], capture_output=True, timeout=300)
    subprocess.run(["docker", "tag", IMAGE, reference], check=True, capture_output=True)
    env, drop = _as_a_caller(base)
    environ = {**os.environ, **env, "PYTHONPATH": str(Path(simplon.__file__).resolve().parents[1]),
               "DELIVERY_DIR_CACHE": str(base / "caches"), "SICACHE_INSTANCE": "e2e"}
    for name in (hostpath.HOST_ROOT_ENV, hostpath.MOUNT_ROOT_ENV, hostpath.CACHE_HOST_ENV):
        environ.pop(name, None)

    # act
    try:
        done = subprocess.run([sys.executable, "-c", CHILD, str(tree), tag], capture_output=True, text=True,
                              env=environ, preexec_fn=drop, timeout=120)
        written = base / "caches" / "sicache" / "c-e2e" / "x"
        owner = written.stat().st_uid if written.is_file() else None
    finally:
        subprocess.run(["docker", "rmi", reference], capture_output=True)
        shutil.rmtree(base, ignore_errors=True)

    # assert: green, and the file is on the host, owned by the caller rather than by root
    assert done.returncode == 0, done.stdout + done.stderr
    assert owner == (os.getuid() if os.getuid() != 0 else UID)
