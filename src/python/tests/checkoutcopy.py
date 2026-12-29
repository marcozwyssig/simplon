"""A copy of this checkout to build a wheel in (si#1435): a build writes `build/`, the `egg-info` and `_version.py` beside its
sources, and every other test of the run reads those sources at the same time, in this process or in another one."""
from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

from conftest import ROOT


def copied(to: Path) -> Path:
    """The files as they are now, changed and new ones too, with the history that gives the build its version."""
    def git(*args: str, cwd: Path) -> str:
        return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout
    git("clone", "-q", "--shared", str(ROOT), str(to), cwd=ROOT)
    for name in git("ls-files", "-z", cwd=to).split("\0")[:-1]:
        (to / name).unlink()
    for name in git("ls-files", "-z", "-co", "--exclude-standard", cwd=ROOT).split("\0")[:-1]:
        if (ROOT / name).is_file():
            (to / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ROOT / name, to / name, follow_symlinks=False)
    return to


def wheel(work: Path) -> Path:
    """The wheel of this checkout, built in a copy below `work`."""
    subprocess.run([sys.executable, "-m", "build", "--wheel", "--outdir", str(work)], cwd=copied(work / "checkout"), check=True,
                   capture_output=True)
    wheels = list(work.glob("simplon-*.whl"))
    assert len(wheels) == 1, wheels
    return wheels[0]
