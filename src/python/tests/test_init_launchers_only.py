"""`simplon init --launchers-only`: re-render the two launchers and nothing else (si#407).

Asked by firn (firn#969): every kernel release may change the launchers, and `init --force` also rewrites
the manifest, `cli.py` and `requirements.txt`. Decided 2026-10-15 (si#407): the flag overwrites only
`<product>.sh` and `<product>.cmd`, reads the block dir off the existing `<product>.sh`, and says per file
whether it was `unchanged`, `replaced` or `written`.

AAA; the name states the behaviour under test.
"""

import pytest

import scaffolds
from simplon.cli import bootstrap


def _scaffold(tmp_path, *extra):
    target = tmp_path / "fooctl"
    assert bootstrap.main(["init", "fooctl", "--dir", str(target), *extra]) == 0
    return target


def test_only_the_launchers_are_rewritten_and_the_product_files_keep_their_edits(tmp_path, capsys):
    # arrange: the product has made the scaffold its own, and a launcher is stale
    target = _scaffold(tmp_path)
    (target / "fooctl.yaml").write_text("words: 2\nlayout:\n  template: 1\n# mine\n", encoding="utf-8")
    requirements = target / bootstrap.TEMPLATE_ORCH_DIR / "requirements.txt"
    requirements.write_text("mine==1\n", encoding="utf-8")
    (target / "fooctl.sh").write_text((target / "fooctl.sh").read_text() + "# stale\n", encoding="utf-8")
    capsys.readouterr()

    # act
    rc = bootstrap.main(["init", "fooctl", "--dir", str(target), "--launchers-only"])

    # assert
    assert rc == 0
    assert (target / "fooctl.yaml").read_text() == "words: 2\nlayout:\n  template: 1\n# mine\n"
    assert requirements.read_text() == "mine==1\n"
    assert "# stale" not in (target / "fooctl.sh").read_text()
    out = capsys.readouterr().out
    assert "fooctl.sh replaced" in out
    # si#1170: the edited manifest dropped the scaffold's `release tag`, so the names it derived leave the batch
    # launcher too
    assert "fooctl.cmd replaced" in out


def test_a_second_run_says_both_launchers_are_unchanged(tmp_path, capsys):
    # arrange
    target = _scaffold(tmp_path)
    capsys.readouterr()

    # act
    rc = bootstrap.main(["init", "fooctl", "--dir", str(target), "--launchers-only"])

    # assert: nothing to do is said as such, and the batch file's CRLF is compared, not mistaken for a change
    assert rc == 0
    assert capsys.readouterr().out.splitlines() == ["simplon init: fooctl.sh unchanged",
                                                    "simplon init: fooctl.cmd unchanged",
                                                    "simplon init: both run simplon.cli.product"]


def test_the_block_dir_is_read_off_the_existing_launcher(tmp_path):
    # arrange: a product on agile-cockpit's layout, re-rendered without --orch-dir
    target = _scaffold(tmp_path, "--orch-dir", "deploy/orchestrator")
    (target / "fooctl.sh").unlink()
    (target / "fooctl.cmd").unlink()
    (target / "fooctl.sh").write_text('#!/usr/bin/env bash\nLAUNCH_ORCH_DIR="$ROOT/deploy/orchestrator"\n',
                                      encoding="utf-8")

    # act
    rc = bootstrap.main(["init", "fooctl", "--dir", str(target), "--launchers-only"])

    # assert
    assert rc == 0
    assert 'LAUNCH_ORCH_DIR="$ROOT/deploy/orchestrator"' in (target / "fooctl.sh").read_text()
    assert "deploy\\orchestrator" in (target / "fooctl.cmd").read_text()


def test_an_orch_dir_that_contradicts_the_launcher_is_refused(tmp_path, capsys):
    # arrange
    target = _scaffold(tmp_path, "--orch-dir", "deploy/orchestrator")
    before = (target / "fooctl.sh").read_text()

    # act
    rc = bootstrap.main(["init", "fooctl", "--dir", str(target), "--launchers-only",
                         "--orch-dir", "deploy/provision/orchestrator"])

    # assert
    assert rc == 2
    assert "--orch-dir says 'deploy/provision/orchestrator' and fooctl.sh launches 'deploy/orchestrator'" \
        in capsys.readouterr().err
    assert (target / "fooctl.sh").read_text() == before


@pytest.mark.parametrize("left, says", [
    (("deploy/orchestrator",), "`mkdir -p src/python && git mv deploy/orchestrator src/python/orchestrator`"),
    (("deploy/orchestrator", "src/python/orchestrator"), "both hold a requirements.txt"),
    ((), "neither holds a requirements.txt"),
])
def test_a_block_that_did_not_move_is_refused_with_the_way_out(tmp_path, capsys, left, says):
    """Two refusals named each other as the way out (si#1366)."""
    # arrange
    target = _scaffold(tmp_path, "--orch-dir", "deploy/orchestrator")
    (target / "deploy/orchestrator/requirements.txt").unlink()
    for block in left:
        (target / block).mkdir(parents=True, exist_ok=True)
        (target / block / "requirements.txt").write_text("simplon\n", encoding="utf-8")
    before = (target / "fooctl.sh").read_bytes()

    # act
    rc = bootstrap.main(["init", "fooctl", "--dir", str(target), "--launchers-only",
                         "--orch-dir", "src/python/orchestrator"])

    # assert
    said = capsys.readouterr().err
    assert rc == 2 and says in said and "--force" not in said
    assert (target / "fooctl.sh").read_bytes() == before


@pytest.mark.parametrize("templated", [True, False])
def test_a_block_that_moved_gets_its_launchers(tmp_path, templated):
    """`git mv`, then this command: both launchers name the new folder, whatever the shape inside. A venv git ignores
    and a move left behind does not stop it."""
    # arrange
    target = _scaffold(tmp_path, "--orch-dir", "deploy/orchestrator")
    scaffolds.own_package(target, "fooctl", "deploy/orchestrator", templated=templated)
    (target / "src/python").mkdir(parents=True, exist_ok=True)
    (target / "deploy/orchestrator").rename(target / "src/python/orchestrator")
    (target / "deploy/orchestrator/.venv").mkdir(parents=True)

    # act
    rc = bootstrap.main(["init", "fooctl", "--dir", str(target), "--launchers-only",
                         "--orch-dir", "src/python/orchestrator"])

    # assert
    assert rc == 0
    sh = (target / "fooctl.sh").read_text()
    assert 'LAUNCH_ORCH_DIR="$ROOT/src/python/orchestrator"' in sh
    assert ('export PYTHONPATH="$LAUNCH_ORCH_DIR/src/python$' in sh) is not templated
    assert "src\\python\\orchestrator" in (target / "fooctl.cmd").read_text()


def test_without_a_launcher_to_read_it_is_refused_and_writes_nothing(tmp_path, capsys):
    # arrange
    target = tmp_path / "fooctl"
    target.mkdir()

    # act
    rc = bootstrap.main(["init", "fooctl", "--dir", str(target), "--launchers-only"])

    # assert
    assert rc == 2
    assert "there is no fooctl.sh" in capsys.readouterr().err
    assert list(target.iterdir()) == []


def test_a_launcher_without_the_block_line_is_refused(tmp_path, capsys):
    # arrange: a hand-written launcher
    target = tmp_path / "fooctl"
    target.mkdir()
    (target / "fooctl.sh").write_text("#!/usr/bin/env bash\nexec python -m orchestrator \"$@\"\n",
                                      encoding="utf-8")

    # act
    rc = bootstrap.main(["init", "fooctl", "--dir", str(target), "--launchers-only"])

    # assert
    assert rc == 2
    assert "carries no `LAUNCH_ORCH_DIR=" in capsys.readouterr().err


def test_launchers_only_keeps_the_old_orchestrator_default(tmp_path):
    """An existing product on the old block dir is not moved to the template's by --launchers-only."""
    # arrange: a product scaffolded before the template, on the old default
    target = _scaffold(tmp_path, "--orch-dir", bootstrap.DEFAULT_ORCH_DIR)

    # act
    rc = bootstrap.main(["init", "fooctl", "--dir", str(target), "--launchers-only"])

    # assert
    assert rc == 0
    assert f'LAUNCH_ORCH_DIR="$ROOT/{bootstrap.DEFAULT_ORCH_DIR}"' in (target / "fooctl.sh").read_text()
    assert not (target / bootstrap.TEMPLATE_ORCH_DIR).exists(), "the template block dir appeared"


# --- si#936 R9: the orchestrator dir IS the python project dir under the template ----------------------

def test_a_fresh_templated_init_makes_the_block_the_project_root(tmp_path):
    """Templated: requirements, a unit-test placeholder, no `src/` below the block and no Python (si#671)."""
    # arrange / act
    target = _scaffold(tmp_path)

    # assert
    block = target / bootstrap.TEMPLATE_ORCH_DIR
    assert (block / "requirements.txt").is_file(), "the requirements are not at the project root"
    assert not list(block.rglob("*.py")), "init wrote Python into a product that needs none"
    assert (block / "tests" / "unit" / ".gitkeep").is_file(), "no unit-test placeholder dir"
    assert not (block / "src").exists(), "a src/ dir was written below the templated block"


def test_the_templated_launchers_put_the_block_itself_on_pythonpath(tmp_path):
    """Templated: PYTHONPATH is the block dir with no `/src/python`, in both launchers."""
    # arrange / act
    target = _scaffold(tmp_path)

    # assert
    sh = (target / "fooctl.sh").read_text()
    cmd = (target / "fooctl.cmd").read_text()
    assert 'export PYTHONPATH="$LAUNCH_ORCH_DIR${PYTHONPATH' in sh
    assert "ORCH_DIR/src/python" not in sh and "ORCH_IN_SRC/src/python" not in sh, "the templated .sh still names src/python"
    assert 'set "PYTHONPATH=%LAUNCH_ORCH_DIR%;%PYTHONPATH%"' in cmd
    assert "ORCH_DIR%\\src\\python" not in cmd and "ORCH_IN_SRC%/src/python" not in cmd, "the templated .cmd still names src/python"


def test_the_untemplated_launchers_keep_src_python_on_pythonpath(tmp_path):
    """Untemplated (no `template: 1`): the old `$LAUNCH_ORCH_DIR/src/python` shape, byte for byte."""
    # arrange: a pre-template product, as `init` wrote it before si#936
    target = _scaffold(tmp_path)
    manifest = (target / "fooctl.yaml")
    manifest.write_text(manifest.read_text().replace("  template: 1", "  # template: 1"), encoding="utf-8")
    # the OLD shape on disk, for real: the launcher follows the block it finds, so this is what makes it `/src/python`
    scaffolds.own_package(target, "fooctl", bootstrap.TEMPLATE_ORCH_DIR, templated=False)

    # act
    rc = bootstrap.main(["init", "fooctl", "--dir", str(target), "--launchers-only"])

    # assert
    assert rc == 0
    sh = (target / "fooctl.sh").read_text()
    cmd = (target / "fooctl.cmd").read_text()
    assert 'export PYTHONPATH="$LAUNCH_ORCH_DIR/src/python${PYTHONPATH' in sh
    assert "-e \"PYTHONPATH=$ORCH_IN_SRC/src/python\"" in sh
    assert 'set "PYTHONPATH=%LAUNCH_ORCH_DIR%\\src\\python;%PYTHONPATH%"' in cmd
    assert "%ORCH_IN_SRC%/src/python" in cmd


def test_launchers_only_on_a_templated_product_keeps_the_templated_pythonpath(tmp_path):
    """Re-rendering a templated product's launchers must not bring `/src/python` back."""
    # arrange
    target = _scaffold(tmp_path)
    before = (target / "fooctl.sh").read_bytes()

    # act
    rc = bootstrap.main(["init", "fooctl", "--dir", str(target), "--launchers-only"])

    # assert
    assert rc == 0
    assert (target / "fooctl.sh").read_bytes() == before, "the templated launcher changed on re-render"
    assert "ORCH_IN_SRC%/src/python" not in (target / "fooctl.cmd").read_text()


# --- si#936 R10: the launcher follows the orchestrator block it finds on disk ---------------------------


def test_a_templated_manifest_over_the_old_on_disk_shape_keeps_src_python(tmp_path):
    """netctl sets `template: 1` before it moves its orchestrator: the launcher must not break meanwhile."""
    # arrange: manifest says templated, the block still holds `src/python/orchestrator`
    target = tmp_path / "fooctl"
    scaffolds.own_package(target, "fooctl", bootstrap.TEMPLATE_ORCH_DIR, templated=False)
    (target / "fooctl.yaml").write_text("words: 2\nlayout:\n  template: 1\n", encoding="utf-8")
    (target / "fooctl.sh").write_text(f'LAUNCH_ORCH_DIR="$ROOT/{bootstrap.TEMPLATE_ORCH_DIR}"\n', encoding="utf-8")

    # act
    rc = bootstrap.main(["init", "fooctl", "--dir", str(target), "--launchers-only"])

    # assert
    assert rc == 0
    sh = (target / "fooctl.sh").read_text()
    cmd = (target / "fooctl.cmd").read_text()
    assert 'export PYTHONPATH="$LAUNCH_ORCH_DIR${PYTHONPATH' not in sh
    assert 'export PYTHONPATH="$LAUNCH_ORCH_DIR/src/python${PYTHONPATH' in sh
    assert 'set "PYTHONPATH=%LAUNCH_ORCH_DIR%\\src\\python;%PYTHONPATH%"' in cmd


def test_an_untemplated_manifest_over_the_new_on_disk_shape_gets_the_templated_root(tmp_path):
    # arrange: no `template: 1`, but the block already holds `orchestrator/` at its root
    target = tmp_path / "fooctl"
    scaffolds.own_package(target, "fooctl", bootstrap.TEMPLATE_ORCH_DIR)
    (target / "fooctl.yaml").write_text("name: fooctl\nwords: 2\n", encoding="utf-8")
    (target / "fooctl.sh").write_text(f'LAUNCH_ORCH_DIR="$ROOT/{bootstrap.TEMPLATE_ORCH_DIR}"\n', encoding="utf-8")

    # act
    rc = bootstrap.main(["init", "fooctl", "--dir", str(target), "--launchers-only"])

    # assert
    assert rc == 0
    assert 'export PYTHONPATH="$LAUNCH_ORCH_DIR${PYTHONPATH' in (target / "fooctl.sh").read_text()


def test_with_neither_shape_on_disk_the_manifest_decides(tmp_path):
    # arrange: a templated manifest, an empty block
    target = tmp_path / "fooctl"
    (target / bootstrap.TEMPLATE_ORCH_DIR).mkdir(parents=True)
    (target / "fooctl.yaml").write_text("words: 2\nlayout:\n  template: 1\n", encoding="utf-8")
    (target / "fooctl.sh").write_text(f'LAUNCH_ORCH_DIR="$ROOT/{bootstrap.TEMPLATE_ORCH_DIR}"\n', encoding="utf-8")

    # act
    rc = bootstrap.main(["init", "fooctl", "--dir", str(target), "--launchers-only"])

    # assert
    assert rc == 0
    assert 'export PYTHONPATH="$LAUNCH_ORCH_DIR${PYTHONPATH' in (target / "fooctl.sh").read_text()
