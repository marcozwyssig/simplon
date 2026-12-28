"""`support launchers` (si#690): re-render the two launchers, and `--check` reports drift and writes nothing.

Measured by cleon-firn's session (2026-11-14): its launchers are rendered from `launch.{sh,cmd}.j2` with no
product edits, and nothing checked that they still match the template; netctl carried its own guard test
for the same question. The renderer is `simplon init --launchers-only`'s (`bootstrap.launcher_bytes`), so
the check compares the tree with exactly what that command would write.

What is asserted is the SEAM, as in test_tasks_completion.py: the product's root and name arrive through
`simplon.manifest.context`, and drift is a NON-ZERO EXIT with the diff, so one command serves a pre-commit
hook and a CI step. AAA throughout.
"""
from pathlib import Path

import pytest

from simplon.cli import bootstrap
from simplon.manifest import context
from simplon.tasks import launchers, pythonlock


@pytest.fixture
def product(tmp_path, monkeypatch):
    """A product scaffolded by `simplon init`, registered as the current context."""
    target = tmp_path / "fooctl"
    assert bootstrap.main(["init", "fooctl", "--dir", str(target)]) == 0
    ctx = context.ProductContext(name="fooctl", root=target, manifest_path=target / "fooctl.yaml")
    monkeypatch.setattr(context, "_current", ctx)
    monkeypatch.setattr(pythonlock, "render", lambda *_: pytest.fail("asked the network"))
    monkeypatch.setattr(pythonlock, "fits", lambda *_: True)   # the lock has its own tests, test_tasks_pythonlock
    return ctx


def test_a_freshly_rendered_pair_passes_the_check(product, capsys):
    # arrange
    capsys.readouterr()

    # act
    rc = launchers.generate(check=True)

    # assert
    assert rc == 0
    said = capsys.readouterr()
    assert "fooctl.sh" in said.out + said.err and "fooctl.cmd" in said.out + said.err


def test_a_hand_edited_shell_launcher_is_red_with_the_diff_and_is_left_alone(product, capsys):
    # arrange
    shim = product.root / "fooctl.sh"
    edited = shim.read_text(encoding="utf-8").replace("exec \"$PY\"", "echo hand-edited\nexec \"$PY\"")
    shim.write_text(edited, encoding="utf-8")
    capsys.readouterr()

    # act
    rc = launchers.generate(check=True)

    # assert
    assert rc == 1
    said = capsys.readouterr()
    assert "+echo hand-edited" in said.out or "-echo hand-edited" in said.out, said.out
    assert "fooctl.sh" in said.out + said.err
    assert shim.read_text(encoding="utf-8") == edited, "--check wrote the launcher"


def test_a_batch_launcher_that_lost_its_crlf_is_drift_and_says_so(product, capsys):
    # arrange: git with autocrlf=input, or an editor, stored the .cmd with LF - cmd.exe misreads that
    cmd = product.root / "fooctl.cmd"
    cmd.write_bytes(cmd.read_bytes().replace(b"\r\n", b"\n"))
    capsys.readouterr()

    # act
    rc = launchers.generate(check=True)

    # assert
    assert rc == 1
    said = capsys.readouterr()
    assert "line endings" in said.out + said.err


def test_a_missing_launcher_is_drift_not_nothing_to_check(product, capsys):
    # arrange
    (product.root / "fooctl.cmd").unlink()
    capsys.readouterr()

    # act
    rc = launchers.generate(check=True)

    # assert
    assert rc == 1
    assert "fooctl.cmd" in capsys.readouterr().err


def test_without_check_a_stale_launcher_is_re_rendered_and_a_second_run_says_unchanged(product, capsys):
    # arrange
    shim = product.root / "fooctl.sh"
    shim.write_text(shim.read_text(encoding="utf-8") + "# stale\n", encoding="utf-8")
    capsys.readouterr()

    # act
    first = launchers.generate()
    first_said = capsys.readouterr()
    second = launchers.generate()
    second_said = capsys.readouterr()

    # assert
    assert first == 0 and second == 0
    assert "# stale" not in shim.read_text(encoding="utf-8")
    assert "fooctl.sh replaced" in first_said.out + first_said.err
    assert "fooctl.sh unchanged" in second_said.out + second_said.err
    assert launchers.generate(check=True) == 0


def test_a_launcher_without_its_block_line_is_refused_not_passed(product, capsys):
    # arrange: a hand-written launcher - there is no block dir to render against
    (product.root / "fooctl.sh").write_text("#!/bin/sh\necho mine\n", encoding="utf-8")
    capsys.readouterr()

    # act
    rc = launchers.generate(check=True)

    # assert
    assert rc == 1
    err = capsys.readouterr().err
    assert "LAUNCH_ORCH_DIR" in err
    # and the refusal speaks for the command that was typed, not for `simplon init`
    assert "./fooctl.sh support launchers:" in err
    assert "--launchers-only:" not in err


def test_a_re_render_names_a_derived_name_the_launcher_cannot_forward(product, capsys):
    # arrange: the same render as `simplon init --launchers-only`, so the same si#824 sentence - a name left
    # off the pass list is said when the launcher is written, not discovered as "not set" on a later run
    manifest = product.root / "fooctl.yaml"
    manifest.write_text(manifest.read_text(encoding="utf-8")
                        + "sources:\n  - { submodule: lib/platform, secret: HOME }\n", encoding="utf-8")
    capsys.readouterr()

    # act
    rc = launchers.generate()

    # assert
    assert rc == 0
    said = capsys.readouterr()
    assert "HOME does not reach the kernel on the container route" in said.out + said.err


@pytest.mark.parametrize("name", ["launch.sh.j2", "estate.sh.j2"])
def test_an_emptied_cdpath_is_spelled_as_shellcheck_wants_it(name) -> None:
    # arrange / act: `CDPATH= cd` is the same to a shell, and SC1007 to a product that checks its launcher (si#1431)
    text = (Path(launchers.__file__).parents[1] / "templates" / name).read_text(encoding="utf-8")

    # assert
    assert "CDPATH='' cd" in text and "CDPATH= " not in text
