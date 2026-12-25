"""`test:kernel-pins` (si#682): the two kernel pins a product carries name one simplon version.

Each case writes its own pair of pins under `tmp_path` and points the launcher's two variables at them,
the same two the rendered launcher exports, so the task reads exactly what it reads on a real run.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from simplon.manifest import context
from simplon.tasks import kernelpins

DIGEST = "0" * 64


def _arrange(monkeypatch: pytest.MonkeyPatch, root: Path, requirements: str | None,
             image_pin: str | None) -> None:
    monkeypatch.setattr(context, "_current", context.ProductContext("sample", root, root / "sample.yaml"))
    monkeypatch.setenv("LAUNCH_ORCH_DIR", str(root))
    monkeypatch.setenv("LAUNCH_IMAGE_PIN", str(root / "image.pin"))
    if requirements is not None:
        (root / "requirements.txt").write_text(requirements)
    if image_pin is not None:
        (root / "image.pin").write_text(image_pin)


def _pin(tag: str) -> str:
    # comments that name other versions, because both files carry bump notes that do
    return f"# was ghcr.io/x/simplon:v0.0.0\n\nghcr.io/x/simplon:v{tag}@sha256:{DIGEST}\n"


def test_two_pins_that_name_one_version_are_green(monkeypatch, tmp_path, capsys):
    # arrange
    _arrange(monkeypatch, tmp_path, "# was simplon==0.0.0\nsimplon==1.2.3\n", _pin("1.2.3"))

    # act
    rc = kernelpins.check()

    # assert
    assert rc == 0
    assert "simplon 1.2.3" in capsys.readouterr().out


def test_a_pin_with_extras_and_a_trailing_comment_is_read(monkeypatch, tmp_path):
    # arrange
    _arrange(monkeypatch, tmp_path, "pytest\nsimplon[report,typecheck]==1.2.3  # bumped with image.pin\n",
             "ghcr.io/x/simplon:v1.2.3\n")

    # act
    rc = kernelpins.check()

    # assert
    assert rc == 0


def test_two_pins_that_disagree_are_red_naming_both_values_and_both_files(monkeypatch, tmp_path, capsys):
    # arrange
    _arrange(monkeypatch, tmp_path, "simplon==1.2.3\n", _pin("1.2.4"))

    # act
    rc = kernelpins.check()

    # assert
    assert rc == 1
    assert ("the kernel pins disagree: requirements.txt pins simplon==1.2.3 and image.pin pins v1.2.4"
            in capsys.readouterr().err)


@pytest.mark.parametrize(("requirements", "image_pin", "said"), [
    ("simplon==1.2.3\n", None, "image.pin does not exist"),
    (None, _pin("1.2.3"), "requirements.txt does not exist"),
    ("pytest\n", _pin("1.2.3"), "requirements.txt pins no simplon==X.Y.Z"),
    ("-e .[typecheck,report]\n", _pin("1.2.3"),
     "requirements.txt installs simplon editable (-e .[typecheck,report]), not a simplon==X.Y.Z pin"),
    ("simplon==1.2.3\n", "# nothing pinned yet\n", "image.pin names no image tagged :vX.Y.Z"),
    ("simplon==1.2.3\n", "ghcr.io/x/simplon:latest\n", "image.pin names no image tagged :vX.Y.Z"),
], ids=["no-image-pin", "no-requirements", "no-simplon-pin", "editable", "empty-image-pin", "untagged"])
def test_nothing_to_compare_is_red_and_says_which(monkeypatch, tmp_path, capsys, requirements, image_pin, said):
    """A product that placed the task but carries only one pin has nothing for it to rule on. Green would
    say "the pins agree" about pins that do not exist, so it is red and names what is missing."""
    # arrange
    _arrange(monkeypatch, tmp_path, requirements, image_pin)

    # act
    rc = kernelpins.check()

    # assert
    assert rc == 1
    err = capsys.readouterr().err
    assert f"the kernel pins cannot be compared: {said}" in err


@pytest.mark.parametrize("variable", ["LAUNCH_ORCH_DIR", "LAUNCH_IMAGE_PIN"])
def test_a_run_outside_the_launcher_is_red_naming_the_variable(monkeypatch, tmp_path, capsys, variable):
    # arrange
    _arrange(monkeypatch, tmp_path, "simplon==1.2.3\n", _pin("1.2.3"))
    monkeypatch.delenv(variable)

    # act
    rc = kernelpins.check()

    # assert
    assert rc == 1
    assert f"{variable} is not set" in capsys.readouterr().err
