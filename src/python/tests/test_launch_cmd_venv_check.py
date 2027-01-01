"""si#847: the `.cmd` launcher's venv check, the Windows half of si#844.

`launch.cmd.j2` used to gate its rebuild on `if not exist "%VPIP%"` alone, so a venv whose base Python
was uninstalled or moved passed it: `Scripts\\pip.exe` and `Scripts\\python.exe` are both still there, and
the run then failed later, about something else. On Windows the interpreter is not in a readable shebang
(it is embedded in `pip.exe`, and `Scripts\\python.exe` is a redirector that reads `home` from
`pyvenv.cfg`), so the `.sh`'s two `read`s have no batch counterpart. The `.cmd` instead ASKS the venv's
own python, through the host python it already requires, with a time limit: `bootstrap.VENV_CHECK`.

WHAT IS MEASURED HERE AND WHAT IS NOT. There is no Windows and no cmd.exe on the host this was written on.

  - MEASURED: `VENV_CHECK` itself, the exact string the launcher carries, run by a real python against
    real venvs - healthy, reached through a symlink, its base python removed, built without pip - and
    against two staged interpreters (one that hangs, one that answers as another prefix). Its three
    outcomes, and that it survives cmd.exe's quoting rules.
  - READ, NOT RUN: the batch control flow around it (which errorlevel goes where, that the rebuild runs
    once, that the install runs under the checked python). These tests hold the rendered text to that
    shape; whether cmd.exe executes it as read is the open half of si#847's "Done when", which needs a
    Windows host.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from simplon.cli import bootstrap
from simplon.tasks import launchers

pytestmark = pytest.mark.skipif(sys.platform == "win32" or shutil.which("python3") is None,
                                reason="the probe is run with a host python3 against POSIX venvs")

WHOLE, NO_VERDICT, BROKEN = 0, 2, 3


def _check(venv: Path, python: Path, seconds: str = "120") -> subprocess.CompletedProcess:
    """The probe as the launcher runs it: `python -c "<VENV_CHECK>" venv python product seconds`."""
    env = {name: value for name, value in os.environ.items()
           if name not in ("PYTHONPATH", "PYTHONHOME", "VIRTUAL_ENV")}
    return subprocess.run(["python3", "-c", bootstrap.VENV_CHECK, str(venv), str(python), "demo", seconds],
                          capture_output=True, text=True, env=env, timeout=300)


def _venv(path: Path, *extra: str, python: str | None = None) -> Path:
    subprocess.run([python or os.path.realpath(shutil.which("python3")), "-m", "venv", *extra, str(path)],
                   check=True, timeout=300)
    return path


def test_a_whole_venv_is_whole_and_nothing_is_said(tmp_path):
    # arrange
    venv = _venv(tmp_path / ".venv")
    # act
    result = _check(venv, venv / "bin" / "python")
    # assert: nothing to do is silent and 0
    assert (result.returncode, result.stderr) == (WHOLE, "")


def test_a_whole_venv_spelled_differently_from_its_prefix_is_whole(tmp_path):
    # arrange: the launcher names the venv through a link and the prefix python reports does not (here
    # the python is started by its real path; on Windows, a junction or a drive letter's case). The
    # same directory is not rebuilt for being spelled two ways
    venv = _venv(tmp_path / "real" / ".venv")
    (tmp_path / "link").symlink_to(tmp_path / "real")
    linked = tmp_path / "link" / ".venv"
    # act
    result = _check(linked, venv / "bin" / "python")
    # assert
    assert (result.returncode, result.stderr) == (WHOLE, "")


def test_a_venv_whose_base_python_was_removed_is_broken_and_named(tmp_path):
    # arrange: the way it happens - the venv is built from a python that is then uninstalled
    home = tmp_path / "pybin"
    home.mkdir()
    python = home / "python3"
    shutil.copy2(os.path.realpath(shutil.which("python3")), python)
    venv = _venv(tmp_path / ".venv", python=str(python))
    python.unlink()
    assert (venv / "bin" / "pip").exists()                  # what the old gate looked at, and passed
    # act
    result = _check(venv, venv / "bin" / "python")
    # assert
    assert result.returncode == BROKEN, result.stderr
    assert f"demo: the venv at {venv} " in result.stderr


def test_a_venv_whose_python_runs_but_has_no_pip_is_broken(tmp_path):
    # arrange: the install runs as `<venv python> -m pip`, so a python without pip is not a whole venv
    venv = _venv(tmp_path / ".venv", "--without-pip")
    # act
    result = _check(venv, venv / "bin" / "python")
    # assert
    assert result.returncode == BROKEN, result.stderr
    assert "pip" in result.stderr


def test_a_redirector_whose_base_python_is_gone_is_broken_and_says_why(tmp_path):
    # arrange: STAGED, in the shape Windows has it - `Scripts\\python.exe` stays when the base python is
    # uninstalled, starts, and fails. The real redirector's text and exit code are not measured here (no
    # Windows); the probe only relies on "starts, exits non-zero", and passes on its last stderr line
    venv = tmp_path / ".venv"
    (venv / "bin").mkdir(parents=True)
    python = venv / "bin" / "python"
    python.write_text("#!/bin/sh\necho 'No Python at C:/gone/python.exe' >&2\nexit 101\n")
    python.chmod(0o755)
    # act
    result = _check(venv, python)
    # assert
    assert result.returncode == BROKEN, result.stderr
    assert "No Python at C:/gone/python.exe" in result.stderr


def test_an_interpreter_that_answers_as_another_prefix_is_broken(tmp_path):
    # arrange: STAGED - a stand-in for a venv python that runs as some other environment (a copied tree)
    venv = tmp_path / ".venv"
    (venv / "bin").mkdir(parents=True)
    other = tmp_path / "elsewhere"
    other.mkdir()
    python = venv / "bin" / "python"
    python.write_text(f"#!/bin/sh\necho {other}\n")
    python.chmod(0o755)
    # act
    result = _check(venv, python)
    # assert
    assert result.returncode == BROKEN, result.stderr
    assert str(other) in result.stderr


def test_an_interpreter_that_does_not_answer_in_time_is_no_verdict_and_not_broken(tmp_path):
    # arrange: STAGED - a python that hangs. A hang is neither whole nor broken: rebuilding on it would
    # throw away a venv that may only be slow, so it gets its own value
    venv = tmp_path / ".venv"
    (venv / "bin").mkdir(parents=True)
    python = venv / "bin" / "python"
    python.write_text("#!/bin/sh\nexec sleep 30\n")
    python.chmod(0o755)
    # act
    result = _check(venv, python, seconds="1")
    # assert
    assert result.returncode == NO_VERDICT, result.stderr
    assert "1 s" in result.stderr


def test_a_missing_interpreter_is_broken(tmp_path):
    # arrange: a venv directory with no python at all
    venv = tmp_path / ".venv"
    (venv / "bin").mkdir(parents=True)
    # act
    result = _check(venv, venv / "bin" / "python")
    # assert
    assert result.returncode == BROKEN, result.stderr


def test_the_probe_survives_cmd_exes_quoting():
    # arrange: pasted inside double quotes into a cmd.exe line, exactly as USERBASE_CHECK is
    check = bootstrap.VENV_CHECK
    # assert: nothing cmd.exe expands or splits on, no double quote, one line
    assert not set(check) & set('"%^&|<>\n')


# --- the batch around the probe: read, not run (no cmd.exe on this host) --------------------------------


def _cmd(tmp_path: Path) -> list[str]:
    text = bootstrap._render_launcher("demo", "launch.cmd.j2", "deploy/orchestrator")
    return [line.strip() for line in text.splitlines()]


def _route(lines: list[str]) -> list[str]:
    return lines[lines.index(":venv_route"):]


def test_the_cmd_launcher_runs_the_probe_on_an_existing_venv_with_a_time_limit(tmp_path):
    # arrange
    lines = _route(_cmd(tmp_path))
    probe = f'"%HOST_PYTHON%" -c "{bootstrap.VENV_CHECK}" "%VENV%" "%VPY%" "demo" %VENV_CHECK_SECONDS%'
    # assert: the probe is the rendered constant, it runs twice (before and after the one rebuild),
    # and the first-run gate (no pip.exe yet) still goes straight to the silent build
    assert lines.count(probe) == 2
    assert lines.index('if not exist "%VPIP%" goto :venv_build') < lines.index(probe)
    assert any(line.startswith('set "VENV_CHECK_SECONDS=') for line in _cmd(tmp_path))


def test_the_cmd_launcher_maps_the_probes_values_without_merging_them(tmp_path):
    # arrange: `if errorlevel N` is "N or more", so the order is the meaning
    lines = _route(_cmd(tmp_path))
    first = lines.index(f'"%HOST_PYTHON%" -c "{bootstrap.VENV_CHECK}" "%VENV%" "%VPY%" "demo" %VENV_CHECK_SECONDS%')
    # assert: 3 (broken) rebuilds; 4 and up, and 1-2 (no verdict, or the probe itself failed) do not
    assert lines[first + 1:first + 5] == ["if errorlevel 4 goto :venv_undecided",
                                          "if errorlevel 3 goto :venv_broken",
                                          "if errorlevel 1 goto :venv_undecided",
                                          "goto :venv_ready"]


def test_the_cmd_launcher_stops_after_one_rebuild_that_did_not_help(tmp_path):
    # arrange
    lines = _route(_cmd(tmp_path))
    probe = f'"%HOST_PYTHON%" -c "{bootstrap.VENV_CHECK}" "%VENV%" "%VPY%" "demo" %VENV_CHECK_SECONDS%'
    second = [i for i, line in enumerate(lines) if line == probe][1]
    # assert: after the rebuild there is no way back to the build, only out
    assert lines[second + 1] == "if errorlevel 1 ("
    block = lines[second + 1:lines.index(")", second)]
    assert any("Remove %VENV% by hand" in line for line in block)
    assert block[-1] == "exit /b 1"
    assert not any("goto :venv_build" in line for line in lines[second:])


def test_the_cmd_launcher_installs_under_the_python_it_checked(tmp_path):
    # arrange: pip.exe names its interpreter inside the binary, which the probe does not read
    lines = _route(_cmd(tmp_path))
    # assert
    assert any(line.endswith(' "%VPY%" -m pip install -q --disable-pip-version-check || (') and '"%REQ%" "%LOCK%"' in line
               for line in lines)
    assert not any(line.startswith('"%VPIP%"') for line in lines)


def test_an_install_that_ended_with_anything_but_its_two_good_codes_does_not_count(tmp_path):
    """Text only: there is no Windows here. `if errorlevel N` is "N or more", which a negative code (a crash, Ctrl-C) is not;
    `||` is "not 0"."""
    # arrange
    lines = _cmd(tmp_path)
    installs = [i for i, line in enumerate(lines) if "--disable-pip-version-check" in line]

    # assert: 11 and up, then all below 10, the negative ones too, end the run; what is left is 10
    assert len(installs) == 2
    for at in installs:
        assert lines[at].endswith("|| (")
        assert lines[at + 1:at + 5] == ["if errorlevel 11 exit /b 1", "if not errorlevel 10 exit /b 1",
                                        'set "LAUNCH_HOW=.deps-hashed"', ")"]
        assert 'set "LAUNCH_HOW=.deps-stamp"' in lines[at - 6:at]
    # and a check that crashed means that an install is due
    due = [line for line in lines if "getmtime" in line]
    assert len(due) == 4 and all(line.endswith("|| (") for line in due)


@pytest.mark.parametrize(("lock", "stamps", "due"), [
    (None, {}, True), (None, {".deps-stamp": 2}, False), (None, {".deps-stamp": 0}, True), (None, {".deps-hashed": 2}, True),
    (1, {}, True), (1, {".deps-hashed": 2}, False), (1, {".deps-hashed": 0}, True), (1, {".deps-stamp": 2}, True),
    (3, {".deps-hashed": 2}, True), (1, {".deps-hashed": 2, ".deps-stamp": 2}, True)])
def test_both_launchers_agree_on_when_an_install_is_due(tmp_path, lock, stamps, due):
    # arrange: requirements.txt is from second 1
    for name, at in {"requirements.txt": 1, "requirements.lock": lock, **stamps}.items():
        if at is not None:
            (tmp_path / name).touch()
            os.utime(tmp_path / name, (at, at))
    paths = [str(tmp_path), str(tmp_path / "requirements.txt"), str(tmp_path / "requirements.lock")]
    shell = bootstrap._render_launcher("demo", "launch.sh.j2", "deploy/orchestrator")
    start = shell.index("_install_due() {")
    function = shell[start:shell.index("\n}\n", start) + 3]

    # act
    batch = subprocess.run([sys.executable, "-c", launchers.DEPS_DUE, *paths], timeout=60).returncode
    bash = subprocess.run(["bash", "-euc", function + 'REQ=$2; LOCK=$3; if _install_due "$1"; then exit 1; fi', "x", *paths],
                          timeout=60).returncode

    # assert
    assert (batch, bash) == (int(due), int(due))


def test_a_directory_that_could_not_be_removed_ends_the_run(tmp_path):
    """Text only. Windows keeps a file that is in use, and `rmdir` says so in its words and goes on."""
    # arrange
    lines = _cmd(tmp_path)
    removed = [i for i, line in enumerate(lines) if "rmdir" in line and not line.startswith("rem")]

    # assert: the stamp goes first, and what is still there after it stops the run
    assert sorted(lines[at].split("rmdir /s /q ")[1] for at in removed) == ['"%CDEPS%"', '"%VENV%"', '"%VENV%"']
    for at in removed:
        place = lines[at].split("rmdir /s /q ")[1]
        assert lines[at - 1].startswith(f"del /q {place[:-1]}\\.deps-hashed\"")
        assert lines[at + 1] == f"if exist {place} (" and "cannot be removed" in lines[at + 2]
        assert lines[at + 3:at + 5] == ["exit /b 1", ")"]


def test_the_python_of_the_venv_makes_no_venv():
    """Text only: there is no Windows here. `test_python_lock_e2e` drives the same rule in the shell launcher (si#1430)."""
    # arrange
    lines = _route(_cmd(Path()))
    found = lines.index("for /f \"usebackq delims=\" %%P in (`where python.exe 2^>nul`) do (")

    # assert: every call after it goes to the python found outside, and before each removal the run stops when there is none
    assert lines[found + 1].startswith('if /i "%%~dpP"=="%VENV%\\Scripts\\" (')
    assert not [line for line in lines[found:] if line.startswith("python ")]
    assert len([line for line in lines if line.startswith('"%HOST_PYTHON%" ')]) == 8
    removed = [i for i, line in enumerate(lines) if line.startswith('del /q "%VENV%')]
    assert len(removed) == 2
    for at in removed:
        assert lines[at - 5] == "if defined ONLY_OWN_PYTHON (" and lines[at - 2:at] == ["exit /b 1", ")"]


def test_the_stamp_goes_before_the_directory_on_every_route():
    # act
    lines = [line.strip() for line in bootstrap._render_launcher("demo", "launch.sh.j2", "deploy/orchestrator").splitlines()]
    removed = [i for i, line in enumerate(lines) if line.startswith("rm -rf")]

    # assert
    assert len(removed) == 2
    for at in removed:
        place = lines[at].removeprefix("rm -rf ").strip('"')
        assert lines[at - 1] == f'rm -f "{place}/.deps-hashed"'


def test_every_stamp_of_an_install_by_checksum_is_the_copy_made_before_it(tmp_path):
    # act
    batch = _cmd(tmp_path)
    shell = [line.strip() for line in bootstrap._render_launcher("demo", "launch.sh.j2", "deploy/orchestrator").splitlines()]

    # assert: nothing but a rename writes it, on both routes
    assert len([line for line in batch if launchers.STAMP in line]) == 2 and not [line for line in batch if "copy " in line]
    assert [line for line in shell if line.startswith("mv ")] == [
        f'mv -f "${place}/{launchers.INSTALLING}" "${place}/.deps-hashed"' for place in ("CDEPS", "VENV")]
    assert not [line for line in shell if line.startswith("cp ") or "|| cp " in line]


def test_the_batch_launcher_drops_the_stamps_of_another_image_and_names_its_own(tmp_path):
    """Text only: there is no Windows here. `test_launch_container` drives the same rule in the shell launcher (si#1429)."""
    # arrange
    lines = _cmd(tmp_path)
    place = "%CDEPS%\\.deps-image"
    dropped = lines.index('if not "%DEPS_IMAGE%"=="%KERNEL_IMAGE%" del /q "%CDEPS%\\.deps-hashed" "%CDEPS%\\.deps-stamp" 2>nul')
    named = lines.index(f'>"{place}" echo %KERNEL_IMAGE%')

    # assert: read outside every block, where cmd.exe fills a variable in line by line, and before either check
    assert lines[dropped - 2:dropped] == ['set "DEPS_IMAGE="', f'if exist "{place}" for /f "usebackq delims=" %%L in ("{place}") '
                                          'do set "DEPS_IMAGE=%%L"']
    assert dropped < min(i for i, line in enumerate(lines) if "getmtime" in line and '"%CDEPS%"' in line)
    # and written after the check for a shadowing simplon, before the stamp
    assert launchers.USERBASE_CHECK in lines[named - 2] and launchers.STAMP in lines[named + 1]


@pytest.mark.parametrize(("how", "there"), [(".deps-hashed", {".deps-hashed": "one"}),
                                            (".deps-stamp", {".deps-stamp": "", launchers.INSTALLING: "one"})])
def test_the_stamp_the_batch_launcher_writes(tmp_path, how, there):
    # arrange
    (tmp_path / launchers.INSTALLING).write_text("one", encoding="utf-8")

    # act
    subprocess.run([sys.executable, "-c", launchers.STAMP, str(tmp_path)], env={**os.environ, "LAUNCH_HOW": how}, check=True, timeout=60)

    # assert
    assert {path.name: path.read_text(encoding="utf-8") for path in tmp_path.iterdir()} == there


#: cmd.exe cuts a command off at this many characters, after it filled the variables in.
_CMD_LIMIT = 8191


def test_no_line_of_the_batch_launcher_grows_past_what_cmd_takes():
    """Text only, with every variable filled in: a long checkout path, a long block dir, and every name the container route
    forwards set on the machine, with a few of the product's own."""
    # arrange
    own = tuple(f"DEMO_A_RATHER_LONG_NAME_{n}" for n in range(8))
    text = bootstrap._render_launcher("a-product-with-a-long-name", "launch.cmd.j2", "deploy/provision/orchestrator", own)
    values = {"LAUNCH_ROOT": "C:\\" + "d" * 177, "KERNEL_IMAGE": "ghcr.io/" + "i" * 60 + "@sha256:" + "0" * 64,
              "HOST_PYTHON": "C:\\" + "p" * 247 + "\\python.exe"}

    def filled(line: str) -> str:
        return re.sub(r"%(\w+)%", lambda name: values.get(name[1], ""), line)

    # act: the sets in their order, and what `:forward` and `:pass` add to them
    longest = 0
    for line in (line.strip() for line in text.splitlines()):
        if line.startswith("rem "):
            continue
        longest = max(longest, len(filled(line)))
        called = re.fullmatch(r"for %%N in \((.*)\) do call :(forward|pass) %%N", line)
        if called:
            to = {"forward": "DOCKER_ENV", "pass": "DOCKER_PASS"}[called[2]]
            values[to] += "".join(f" -e {name}" for name in filled(called[1]).split())
        said = re.fullmatch(r'(?:if .*? )?set "(\w+)=(.*)"', line)
        if said and "%~" not in line and said[1] not in ("LAUNCH_ROOT", "KERNEL_IMAGE", "HOST_PYTHON"):
            values[said[1]] = filled(said[2])

    # assert: the variables were filled in, and there is room left
    assert values["DOCKER_ENV"].count(" -e ") > 20 and values["DOCKER_PASS"].count(" -e ") == len(own)
    assert longest > max(map(len, text.splitlines())) + 500
    assert longest <= _CMD_LIMIT, f"the longest line is {longest} characters"
