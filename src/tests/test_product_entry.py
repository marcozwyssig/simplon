"""si#671: a product with no package of its own runs from its manifest, through `python -m simplon.cli.product`.

The outcome that has to stay apart: "this product has no package" is a fact the render wrote into the
launcher, and "its package is missing, or does not import" is a failure. Both directions are asked here.

AAA; the name states the behaviour under test. Every run is a subprocess with the launcher's environment.
"""
import shutil
import subprocess
import sys

import pytest

import scaffolds
from simplon.cli import bootstrap
from simplon.tasks import launchers

NAME = "fooctl"
BLOCK = bootstrap.DEFAULT_ORCH_DIR


@pytest.fixture
def product(tmp_path):
    bootstrap.write(NAME, tmp_path)
    return tmp_path


def _launch_module(root) -> set[str]:
    """What the two launchers on disk run, read off both."""
    sh = [line.partition("=")[2] for line in (root / f"{NAME}.sh").read_text().splitlines()
          if line.startswith("LAUNCH_MODULE=")]
    cmd = [line.partition("=")[2].rstrip('"') for line in (root / f"{NAME}.cmd").read_text().splitlines()
           if line.startswith('set "LAUNCH_MODULE=')]
    assert len(sh) == len(cmd) == 1
    return {*sh, *cmd}


# --- a product without a package ------------------------------------------------------------------------

def test_a_product_with_no_python_of_its_own_runs(product):
    # arrange
    assert not list(product.rglob("*.py"))

    # act
    ran = scaffolds.run(product, NAME, ["help"])

    # assert: its commands, and a root help derived from its name
    assert ran.returncode == 0, ran.stderr
    assert f"Build, test, release, deploy and monitor {NAME}." in ran.stdout
    assert "deploy" in ran.stdout and "Traceback" not in ran.stderr


def test_the_environment_word_selects_an_environment(product):
    # act: `deploy up` is env-first, `build` is not
    up, build = scaffolds.run(product, NAME, ["dev", "deploy", "up"]), scaffolds.run(product, NAME, ["dev", "build"])

    # assert: the first reaches its body (the placeholder); the second is refused before any body
    assert "still the scaffold's placeholder" in up.stdout + up.stderr
    assert build.returncode != 0 and "still the scaffold's placeholder" not in build.stdout + build.stderr


def test_a_backend_registered_by_the_module_an_impl_names_is_in_force_before_dispatch(product):
    """The one thing a package registered that no manifest key carries: the product's own deployment backend."""
    # arrange
    scaffolds.bodies(product, NAME,
                     head="from simplon.adapters import backend\n\n\nclass Mine:\n    \"\"\"The product's own.\"\"\"\n\n\n"
                          "backend.register({\"local\": Mine()})\n",
                     up="    print('BACKEND', type(backend.registered()['local']).__name__)\n    return 0\n")

    # act
    ran = scaffolds.run(product, NAME, ["dev", "deploy", "up"])

    # assert
    assert ran.returncode == 0, ran.stdout + ran.stderr
    assert "BACKEND Mine" in ran.stdout


def test_a_plan_runs_its_steps_through_the_entry_module_and_not_through_the_sh_launcher(product):
    """A Windows host cannot start `fooctl.sh`; cleon's Windows cell died of exactly that (`for_module`)."""
    # arrange: no launcher to fall back on
    scaffolds.bodies(product, NAME, build="    print('BUILD RAN')\n    return 0\n",
                     up="    print('UP RAN')\n    return 0\n")
    (product / f"{NAME}.sh").unlink()

    # act
    ran = scaffolds.run(product, NAME, ["--no-tui", "all"])

    # assert
    assert ran.returncode == 0, ran.stdout + ran.stderr
    assert "BUILD RAN" in ran.stdout + ran.stderr and "UP RAN" in ran.stdout + ran.stderr


def test_an_impl_module_that_does_not_import_is_a_failure(product):
    # arrange
    scaffolds.bodies(product, NAME, head="import no_such_module_anywhere\n", build="    return 0\n")

    # act
    ran = scaffolds.run(product, NAME, ["help"])

    # assert
    assert ran.returncode != 0
    assert "no_such_module_anywhere" in ran.stderr


def test_without_a_launcher_it_says_to_use_one(product):
    # act
    ran = scaffolds.run(product, NAME, ["help"], env={"LAUNCH_PRODUCT": "", "LAUNCH_ROOT": ""})

    # assert
    assert ran.returncode == 1
    assert "run `./<product>.sh` instead" in ran.stderr
    assert "Traceback" not in ran.stderr


def test_a_root_without_the_manifest_is_named(product):
    # arrange
    (product / f"{NAME}.yaml").unlink()

    # act
    ran = scaffolds.run(product, NAME, ["help"])

    # assert
    assert ran.returncode == 1
    assert f"{NAME}.yaml" in ran.stderr and "Traceback" not in ran.stderr


# --- a product with one ---------------------------------------------------------------------------------

@pytest.mark.parametrize("orch_dir", ["deploy/orchestrator", BLOCK])
@pytest.mark.parametrize("templated", [True, False])
def test_a_product_with_an_entry_package_keeps_running_it(tmp_path, orch_dir, templated):
    # arrange
    bootstrap.write(NAME, tmp_path, orch_dir=orch_dir)
    package = scaffolds.own_package(tmp_path, NAME, orch_dir, templated=templated)

    # act
    assert bootstrap.main(["init", NAME, "--dir", str(tmp_path), "--launchers-only"]) == 0
    ran = scaffolds.run(tmp_path, NAME, ["help"], orch_dir=orch_dir, module="orchestrator",
                        env={"PYTHONPATH": f"{package.parent}:{scaffolds.KERNEL}"})
    alias = scaffolds.run(tmp_path, NAME, ["compile"], orch_dir=orch_dir, module="orchestrator",
                          env={"PYTHONPATH": f"{package.parent}:{scaffolds.KERNEL}"})

    # assert: both launchers run it, it finds the root by its own walk, and its alias map is in force
    assert _launch_module(tmp_path) == {"orchestrator"}
    assert ran.returncode == 0, ran.stderr
    assert f"The own package of {NAME}" in ran.stdout
    assert "build is still the scaffold's placeholder" in alias.stdout + alias.stderr


def test_deleting_the_package_and_rendering_again_switches_both_launchers(product, capsys):
    # arrange
    package = scaffolds.own_package(product, NAME, BLOCK)
    bootstrap.main(["init", NAME, "--dir", str(product), "--launchers-only"])
    assert _launch_module(product) == {"orchestrator"}
    capsys.readouterr()

    # act: what git leaves behind on the machine the package once ran on
    shutil.rmtree(package)
    (package / "__pycache__").mkdir(parents=True)
    (package / "__pycache__" / "cli.cpython-313.pyc").write_bytes(b"")
    bootstrap.main(["init", NAME, "--dir", str(product), "--launchers-only"])

    # assert
    assert _launch_module(product) == {"simplon.cli.product"}
    assert "both run simplon.cli.product" in capsys.readouterr().out


def test_a_package_its_launcher_does_not_run_is_refused_rather_than_ignored(product):
    # arrange: the launcher was rendered when there was no package
    package = scaffolds.own_package(product, NAME, BLOCK)

    # act
    ran = scaffolds.run(product, NAME, ["help"])

    # assert
    assert ran.returncode == 1
    assert str(package) in ran.stderr
    assert f"simplon init {NAME} --dir . --launchers-only" in ran.stderr


def test_a_package_that_does_not_import_is_a_failure_and_not_a_product_without_one(product):
    # arrange
    package = scaffolds.own_package(product, NAME, BLOCK)
    (package / "cli.py").write_text("import no_such_module_anywhere\n", encoding="utf-8")
    bootstrap.main(["init", NAME, "--dir", str(product), "--launchers-only"])

    # act
    ran = scaffolds.run(product, NAME, ["help"], module=_launch_module(product).pop())

    # assert
    assert ran.returncode != 0
    assert "No module named 'no_such_module_anywhere'" in ran.stderr
    assert "Build, test, release" not in ran.stdout


@pytest.mark.skipif(sys.platform == "win32", reason="the .sh launcher")
def test_a_missing_package_is_refused_by_the_launcher_that_runs_it(product):
    # arrange
    package = scaffolds.own_package(product, NAME, BLOCK)
    bootstrap.main(["init", NAME, "--dir", str(product), "--launchers-only"])
    shutil.rmtree(package)

    # act
    ran = subprocess.run([str(product / f"{NAME}.sh"), "help"], cwd=product, capture_output=True, text=True,
                         timeout=60)

    # assert
    assert ran.returncode == 1
    assert str(package) in ran.stderr and "deleted on purpose" in ran.stderr


# --- where the python root is, when the entry package is gone --------------------------------------------

def test_a_product_that_keeps_another_package_under_src_python_keeps_that_root(tmp_path):
    """secure-windows-images' shape: its `impl:`s name `packer`, beside where `orchestrator` was."""
    # arrange
    bootstrap.write(NAME, tmp_path)
    packer = tmp_path / BLOCK / "src" / "python" / "packer"
    packer.mkdir(parents=True)
    (packer / "build.py").write_text("", encoding="utf-8")

    # act
    bootstrap.main(["init", NAME, "--dir", str(tmp_path), "--launchers-only"])

    # assert
    assert _launch_module(tmp_path) == {"simplon.cli.product"}
    assert 'export PYTHONPATH="$LAUNCH_ORCH_DIR/src/python${PYTHONPATH' in (tmp_path / f"{NAME}.sh").read_text()


def test_a_leftover_cache_directory_does_not_decide_the_python_root(product):
    # arrange: a templated product, and the untemplated shape's directory with nothing but a cache in it
    cache = product / BLOCK / "src" / "python" / "orchestrator" / "__pycache__"
    cache.mkdir(parents=True)
    (cache / "cli.cpython-313.pyc").write_bytes(b"")
    before = (product / f"{NAME}.sh").read_bytes()

    # act
    bootstrap.main(["init", NAME, "--dir", str(product), "--launchers-only"])

    # assert: rendered as a fresh clone would render it
    assert (product / f"{NAME}.sh").read_bytes() == before
