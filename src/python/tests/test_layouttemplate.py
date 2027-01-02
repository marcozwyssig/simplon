"""The directory template as data (si#1366): `simplon.layout` in firn, `simplon.model.layouttemplate` in Python.

What firn writes is held to the model by `test generated`; these hold the kernel's code to it. AAA throughout."""
from __future__ import annotations

from pathlib import Path

from simplon.manifest import layout, modelfiles
from simplon.model import layouttemplate
from simplon.tasks import carrier, completiongen, launchers

TEMPLATES = Path(launchers.__file__).parents[1] / "templates"


def test_the_technologies_are_the_models_fifteen() -> None:
    # assert
    assert layout.TECHNOLOGIES == ("cpp", "dotnet", "java", "python", "typescript", "gradle", "firn", "site", "adoc",
                                   "markdown", "compose", "docker", "shell", "packer", "as")
    assert layout.TECHNOLOGIES == tuple(layouttemplate.BUILD_FILES)


def test_the_kernels_own_folders_are_the_models_places() -> None:
    # assert
    assert launchers.TEMPLATE_ORCH_DIR == layouttemplate.PLACES["orchestrator"]
    assert modelfiles.PROJECT_DIR == layouttemplate.PLACES["delivery"]


def test_what_the_kernel_writes_outside_src_is_on_the_root_list() -> None:
    """The maintainer's decision: completion, image pin and carrier state stay in `deploy/`."""
    # arrange
    paths = {path for path, _ in layouttemplate.ROOT_ENTRIES}

    # assert
    assert f"{completiongen.DIRECTORY}/" in paths
    assert f"{carrier.STATE_DIR}/" in paths
    pin = next(path for path in paths if path.endswith("image.pin"))
    assert pin in (TEMPLATES / "launch.sh.j2").read_text(encoding="utf-8")
    assert pin.replace("/", "\\") in (TEMPLATES / "launch.cmd.j2").read_text(encoding="utf-8")


def test_the_metamodel_ships_the_template() -> None:
    """A blueprint reads the names from the metamodel, not from a copy."""
    # act / assert
    assert "layout" in modelfiles.M2_PACKAGES
    assert "m2/model/simplon/layout/layout.firn" in modelfiles.kernel_files().files
