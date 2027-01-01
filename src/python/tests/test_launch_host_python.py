"""The launcher's look for the python3 that makes the venv (si#1490), run on its own out of the template."""
from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

import simplon

TEMPLATE = Path(simplon.__file__).parent / "templates" / "launch.sh.j2"


def _look(tmp_path: Path, *found: str) -> subprocess.CompletedProcess[str]:
    """The loop, where `type` writes `found` one by one and slowly, so a reader that stops early is gone before the last. The
    parent ignores SIGPIPE, as a GitHub runner does: without that the writer would end without a word."""
    text = TEMPLATE.read_text(encoding="utf-8")
    begin = text.index('HOST_PYTHON=""\n')
    loop = text[begin:text.index("_needs_python()", begin)]
    writes = "sleep 0.3; ".join(f"builtin echo '{each}'; " for each in found)
    script = (f"trap '' PIPE\nset -euo pipefail\nVENV='{tmp_path}/venv'\ntype() {{ {writes or ':;'} }}\n"
              f"{loop}wait $! || true\nprintf '%s' \"$HOST_PYTHON\"\n")
    return subprocess.run(["bash", "-c", script], capture_output=True, text=True, timeout=30)


@pytest.mark.parametrize("found, expected", [
    (("/one/python3", "/two/python3"), "/one/python3"), (("VENV", "/one/python3", "/two/python3"), "/one/python3"),
    (("VENV",), ""), ((), "")])
def test_the_first_python3_outside_the_venv_is_taken_without_a_word(tmp_path, found, expected):
    # arrange
    own = tmp_path / "venv" / "bin"
    own.mkdir(parents=True)

    # act
    done = _look(tmp_path, *(str(own / "python3") if each == "VENV" else each for each in found))

    # assert
    assert (done.returncode, done.stdout, done.stderr) == (0, expected, "")
