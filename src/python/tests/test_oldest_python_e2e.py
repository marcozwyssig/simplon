"""Every file of the kernel is read by the oldest Python simplon promises (`requires-python`), a real one (si#1470).

The suite runs on newer versions, and those read what an older one refuses. LIMIT: compiling finds syntax only, not a function
of the standard library that the older version lacks.

AAA throughout.
"""
from __future__ import annotations

import re
import subprocess
from pathlib import Path

import pytest

import simplon
from conftest import docker_is_usable

pytestmark = pytest.mark.skipif(not docker_is_usable(), reason="no docker daemon here to run the oldest Python on")

KERNEL = Path(simplon.__file__).parent
COMPILE = """
import pathlib, sys
files, red = sorted(pathlib.Path('/kernel').rglob('*.py')), 0
for each in files:
    try:
        compile(each.read_bytes(), str(each), 'exec')
    except SyntaxError as error:
        red = 1
        print(f'{each}:{error.lineno}: {error.msg}')
print(len(files), 'files read by', *sys.version_info[:2])
sys.exit(red)
"""


def test_the_oldest_python_simplon_promises_reads_every_file_of_the_kernel() -> None:
    # arrange
    promised = re.search(r'^requires-python = ">=(3\.\d+)"$', (KERNEL.parents[2] / "pyproject.toml").read_text(encoding="utf-8"), re.M)
    assert promised, "pyproject.toml names no oldest Python"
    oldest = promised.group(1)

    # act
    done = subprocess.run(["docker", "run", "--rm", "--network", "none", "-v", f"{KERNEL}:/kernel:ro", f"python:{oldest}-slim", "python",
                           "-W", "ignore", "-c", COMPILE], capture_output=True, text=True, timeout=300)

    # assert
    assert done.returncode == 0, done.stdout + done.stderr
    assert done.stdout.endswith(f" files read by {oldest.replace('.', ' ')}\n")
    assert int(done.stdout.split()[-6]) == len(list(KERNEL.rglob("*.py")))
