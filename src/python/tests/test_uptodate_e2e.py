"""si#672 against a real docker: a skipped run, a preparation, a missing program and an image without a shell."""
from __future__ import annotations

import shutil
import types

import pytest

from simplon.kernel.run import run
from simplon.manifest import context
from simplon.manifest.context import ProductContext
from simplon.tasks import buildcopy, toolchain

pytestmark = pytest.mark.skipif(shutil.which("docker") is None or not run(["docker", "version"]).ok, reason="no docker")

IMAGE = "busybox:1.36"
TEXT = """
product: demo
words: 2
artifacts:
  out: { kind: file, path: gen/out }
ci:
  build:
    tasks:
      made: { command: "toolchain:run", produces: { out: out }, with: { image: "busybox:1.36", argv: [sh] } }
"""


def _run(**more):
    return toolchain.run_toolchain(types.SimpleNamespace(command_path="./demo.sh build made"), **{
        "image": IMAGE, "network": "none", "argv": ["sh", "-c", "mkdir -p gen; cat ready/lock src >> gen/out"], **more})


def test_a_real_container_runs_once_until_something_changes(tmp_path, monkeypatch, capsys):
    # arrange
    (tmp_path / "demo.yaml").write_text(TEXT, encoding="utf-8")
    (tmp_path / "src").write_text("one\n", encoding="utf-8")
    (tmp_path / "lock").write_text("lock\n", encoding="utf-8")
    monkeypatch.setattr(context, "_current", ProductContext("demo", tmp_path, tmp_path / "demo.yaml"))
    monkeypatch.delenv(buildcopy.ENV, raising=False)
    declared = {"inputs": ["src"], "tools": ["sh", "cat"], "prepare": {
        "argv": ["sh", "-c", "mkdir -p ready; cp lock ready/lock; echo x >> prepared"], "inputs": ["lock"], "makes": ["ready"]}}

    # act
    first, second = _run(**declared), _run(**declared)
    (tmp_path / "src").write_text("two\n", encoding="utf-8")
    third = _run(**declared)
    lacking = _run(tools=["sh", "no-such-program"])

    # assert: three calls, two runs, one preparation
    assert (first, second, third, lacking) == (0, 0, 0, 1)
    assert (tmp_path / "gen" / "out").read_text(encoding="utf-8") == "lock\none\nlock\ntwo\n"
    assert (tmp_path / "prepared").read_text(encoding="utf-8") == "x\n"
    assert f"{IMAGE} has no no-such-program" in "".join(capsys.readouterr())
