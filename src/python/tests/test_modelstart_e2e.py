"""si#1333 against the real firn image: a product with no YAML, started the way its launcher starts it.

The metamodel and the template here are the smallest that render a manifest. They stand behind the seam the
kernel's own come through (`modelfiles.kernel_files`), handed to every process of the tree by a `sitecustomize`.
"""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from conftest import docker_is_usable
from test_start_image_workflows import _WINDOWS, _taker

pytestmark = pytest.mark.skipif(not docker_is_usable(), reason="no docker daemon here to run firn in")

SRC = Path(__file__).resolve().parents[1]

_FILES = {
    "firn.toml": 'name = "m"\nmodel = ["src/firn/delivery", "m2"]\ntemplates = ["templates"]\n[target.manifest]\npath = "out"\n',
    "m2/p.firn": """package p
Step typeOf firn.core.Class extends firn.core.NamedResource {
  allowRoot = true
  property needs typeOf firn.core.Attribute { range = firn.core.StringLiteral subjectCardinality = 0..N }
}
""",
    "templates/m.firnt": """template M {
  file "manifest.yaml" language yaml {
    |product: demo
    |words: 2
    |commands:
    |  probe: { impl: "probe:run" }
    |ci:
    |  test:
    |    tasks:
    for s : `p.Step` {
      if s.needs {
        |      ${s.name}: { help: "every step", depends_on: [<<for n : s.needs sep ", ">>${n}<<end>>] }
      }
      if not s.needs {
        |      ${s.name}: { command: probe, level: system, type: functional, help: "a step" }
      }
    }
  }
}
""",
}

_STEPS = [f"step{n}" for n in range(1, 6)]
_MODEL = ("package demo\n\n" + "".join(f"{name} typeOf p.Step {{\n}}\n\n" for name in _STEPS)
          + "all typeOf p.Step {\n  needs = " + ", ".join(f'"{name}"' for name in _STEPS) + "\n}\n")

#: A step renamed from `former`, and one that still names the old name; the metamodel then needs the relation.
_RENAMED = "\nlate typeOf p.Step {\n  alias = \"demo.former\"\n}\n\nlater typeOf p.Step {\n  after = demo.former\n}\n"
_LINKED = _FILES["m2/p.firn"].rstrip()[:-1] + "  property after typeOf firn.core.Association { range = p.Step subjectCardinality = 0..1 objectCardinality = 0..N }\n}\n"

#: Counts every process that starts firn, and hands the kernel the files above.
_SITE = """
import json, os
from simplon.adapters import modelstart
from simplon.manifest import modelfiles
files = {k: v.encode() for k, v in json.loads(os.environ["E2E_FILES"]).items()}
modelfiles.kernel_files = lambda: modelfiles.KernelFiles(files, "out/manifest.yaml")
started = modelstart._run_firn
def counted(*args):
    with open(os.environ["E2E_LOG"], "a") as log:
        log.write("firn\\n")
    return started(*args)
modelstart._run_firn = counted
"""

_LAUNCHER = f"""#!/bin/sh
export LAUNCH_PRODUCT=demo LAUNCH_ROOT="$(cd "$(dirname "$0")" && pwd)"
exec "{sys.executable}" -m simplon.cli.product "$@"
"""


@pytest.fixture
def product(tmp_path):
    root, site = tmp_path / "demo", tmp_path / "site"
    (root / "src" / "firn" / "delivery").mkdir(parents=True)
    site.mkdir()
    (root / "src" / "firn" / "delivery" / "demo.firn").write_text(_MODEL, encoding="utf-8")
    (root / "demo.sh").write_text(_LAUNCHER, encoding="utf-8")
    (root / "demo.sh").chmod(0o755)
    (site / "sitecustomize.py").write_text(_SITE, encoding="utf-8")
    (site / "probe.py").write_text("def run():\n    print('probe ran')\n    return 0\n", encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if not k.startswith(("LAUNCH_", "DELIVERY_"))}
    env |= {"PYTHONPATH": f"{site}{os.pathsep}{SRC}", "E2E_FILES": json.dumps(_FILES),
            "E2E_LOG": str(tmp_path / "starts")}
    (tmp_path / "starts").write_text("")

    def call(*argv: str, **more) -> tuple[subprocess.CompletedProcess, int]:
        (tmp_path / "starts").write_text("")
        done = subprocess.run(["./demo.sh", *argv], cwd=root, env={**env, **more}, capture_output=True, text=True, timeout=300)
        return done, (tmp_path / "starts").read_text().count("firn")

    return root, call


def _left(root: Path) -> list[Path]:
    return list((root / "build" / "run").iterdir())


def test_show_prints_what_firn_made_and_help_works(product):
    root, call = product
    shown, starts = call("support", "model", "show")
    assert shown.returncode == 0 and starts == 1, shown.stdout + shown.stderr
    assert "firn accepts" not in shown.stderr          # nothing wrong, so firn's tally is not shown either
    assert list(yaml.safe_load(shown.stdout)["ci"]["test"]["tasks"]) == sorted([*_STEPS, "all"], key=shown.stdout.index)
    assert call("support", "model", "show")[0].stdout == shown.stdout
    helped, _ = call("help")
    assert helped.returncode == 0 and "support" in helped.stdout and _left(root) == []


def test_a_plan_of_five_steps_starts_firn_once_and_leaves_no_file(product):
    root, call = product
    done, starts = call("--no-tui", "test", "all")
    assert done.returncode == 0, done.stdout + done.stderr
    assert (done.stdout + done.stderr).count("probe ran") >= 5
    assert starts == 1
    assert _left(root) == []


def test_a_warning_is_shown_once_for_a_whole_plan_and_the_exit_code_stays(product):
    # a reference through the old name of a renamed step is firn's W200, which it writes to stdout
    root, call = product
    model = root / "src" / "firn" / "delivery" / "demo.firn"
    model.write_text(model.read_text() + _RENAMED, encoding="utf-8")
    done, starts = call("--no-tui", "test", "all", E2E_FILES=json.dumps({**_FILES, "m2/p.firn": _LINKED}))
    assert done.returncode == 0 and starts == 1, done.stdout + done.stderr
    assert (done.stdout + done.stderr).count("probe ran") >= 5
    assert (done.stdout + done.stderr).count("warning[W200]") == 1 and "warning[W200]" in done.stderr
    assert "src/firn/delivery/demo.firn:" in done.stderr and "output file" not in done.stderr
    shown, _ = call("support", "model", "show", E2E_FILES=json.dumps({**_FILES, "m2/p.firn": _LINKED}))
    assert shown.returncode == 0 and "W200" not in shown.stdout and "W200" in shown.stderr


def test_a_wrong_model_is_red_with_firns_text_and_the_path_in_the_checkout(product):
    root, call = product
    model = root / "src" / "firn" / "delivery" / "demo.firn"
    model.write_text(model.read_text().replace("needs =", "nedes ="), encoding="utf-8")
    done, _ = call("help")
    assert done.returncode == 1 and "Traceback" not in done.stderr, done.stderr
    assert "the model of demo is wrong" in done.stderr and "error[E" in done.stderr
    assert "src/firn/delivery/demo.firn:" in done.stderr


def test_a_model_that_is_no_product_is_red_too(product):
    # firn itself writes no file for an empty loop only when the template names its file per resource; the seam is
    # the output path, so a template that writes another one stages the same end.
    _, call = product
    files = {**_FILES, "templates/m.firnt": _FILES["templates/m.firnt"].replace("manifest.yaml", "x.yaml")}
    done, _ = call("help", E2E_FILES=json.dumps(files))
    assert done.returncode == 1 and "holds no simplon.manifest.Product" in done.stderr, done.stderr


def test_a_machine_without_docker_works_with_the_manifest_a_linux_job_handed_on(product, tmp_path):
    """si#1458: the crossing as the generated workflow writes it, run step by step: the job that starts firn, its archive,
    the job that takes it into another checkout, and there every command with no docker on PATH."""
    # arrange: two checkouts of one commit, and the two jobs' own steps out of a rendered workflow
    root, call = product
    for words in (("init", "-q"), ("add", "."), ("-c", "user.name=t", "-c", "user.email=t@t.invalid", "commit", "-qm", "c")):
        subprocess.run(["git", "-C", str(root), *words], check=True)
    cell, temp, tools = tmp_path / "cell", tmp_path / "temp", tmp_path / "tools"
    subprocess.run(["git", "clone", "-q", str(root), str(cell)], check=True)
    temp.mkdir()
    tools.mkdir()
    for name in ("sh", "git", "dirname"):
        (tools / name).symlink_to(shutil.which(name))
    taker, jobs = _taker(_WINDOWS, "own", "typed", tmp_path / "render")
    after = jobs["delivery-model"]["steps"]
    made = next(at for at, step in enumerate(after) if step.get("run", "").endswith("support model show --hand-on"))
    output = tmp_path / "output"

    def bash(step: dict, where: Path) -> None:
        script = step["run"].replace("${{ runner.temp }}", str(temp))
        subprocess.run(["bash", "-e", "-c", script], cwd=where, check=True, env={
            **os.environ, "RUNNER_TEMP": str(temp), "GITHUB_OUTPUT": str(output), **step.get("env", {})})

    # act: the job that hands it on
    handed, starts = call("support", "model", "show", "--hand-on")
    for step in after[made + 1:]:
        if "run" in step:
            bash(step, root)
    # and the two actions between: what one uploads the other downloads
    (take,) = [step for step in taker["steps"] if step.get("name", "").startswith("Take simplon-delivery-model")]
    (temp / take["env"]["HANDOFF_FROM"]).mkdir()
    (temp / take["env"]["HANDOFF_ARCHIVE"]).rename(temp / take["env"]["HANDOFF_FROM"] / take["env"]["HANDOFF_ARCHIVE"])
    bash(take, cell)
    said = taker["env"]["DELIVERY_MODEL_RESULT"].replace('"app"', '"demo"').replace(
        "${{ needs.delivery-model.outputs.sha256 }}", output.read_text().strip().removeprefix("sha256="))
    env = {name: value for name, value in os.environ.items() if not name.startswith(("LAUNCH_", "DELIVERY_"))}
    env |= {"PATH": str(tools), "PYTHONPATH": f"{tmp_path / 'site'}{os.pathsep}{SRC}", "E2E_FILES": json.dumps(_FILES),
            "E2E_LOG": str(tmp_path / "starts")}
    shown, planned, without = (subprocess.run(["./demo.sh", *words], cwd=cell, capture_output=True, text=True, timeout=300,
                                              env={**env, **more})
                               for words, more in ((("support", "model", "show"), {"DELIVERY_MODEL_RESULT": said}),
                                                   (("--no-tui", "test", "all"), {"DELIVERY_MODEL_RESULT": said}),
                                                   (("help",), {})))

    # assert
    assert handed.returncode == 0 and starts == 1, handed.stdout + handed.stderr
    assert shown.returncode == 0 and shown.stdout == call("support", "model", "show")[0].stdout, shown.stderr
    assert planned.returncode == 0 and (planned.stdout + planned.stderr).count("probe ran") >= 5, planned.stdout + planned.stderr
    assert without.returncode != 0 and "docker is missing" in without.stderr      # so the two above ran without one
