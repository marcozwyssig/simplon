"""The stand-in for an image that starts products (si#1461): `fixtures/starter` laid over the public firn image, two questions
and five files. The image real products come from is private, and its maintainers' own gate tries it."""
import json
import subprocess
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path

from conftest import FIXTURES
from simplon.adapters import modelstart

STARTER = FIXTURES / "starter"


@contextmanager
def built(change: "Callable[[dict], None] | None" = None, more: str = "") -> Iterator[str]:
    """The image by a name of its own, with the choices as `change` leaves them and `more` lines in its Dockerfile."""
    choices = json.loads((STARTER / "choices.json").read_text(encoding="utf-8"))
    if change is not None:
        change(choices)
    tag = f"simplon-starter-{uuid.uuid4().hex[:10]}:1"
    dockerfile = (f"FROM {modelstart.FIRN_IMAGE}\nCOPY . /opt/starter\nCOPY boot /opt/start/boot\n"
                  f"COPY <<'JSON' /opt/start/choices.json\n{json.dumps(choices)}\nJSON\n{more}")
    subprocess.run(["docker", "build", "-q", "-t", tag, "-f", "-", str(STARTER)], input=dockerfile, text=True, check=True,
                   capture_output=True, timeout=600)
    try:
        yield tag
    finally:
        subprocess.run(["docker", "rmi", "-f", tag], capture_output=True, timeout=120)


def files(root: Path) -> "dict[str, bytes]":
    """Every file below `root`, git's own left out."""
    return {path.relative_to(root).as_posix(): path.read_bytes() for path in sorted(root.rglob("*"))
            if path.is_file() and ".git" not in path.relative_to(root).parts}
