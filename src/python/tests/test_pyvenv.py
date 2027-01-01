"""Unit tests for the self-healing venv provisioning (netctl#475, kernel-extracted netctl#592). No network;
run() and fetch.download are doubles that materialise the files a successful step would, except in the
si#717 block at the foot, which builds real venvs because its defect is in what the OS does with a stale
shebang; AAA throughout."""
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

import pytest

from simplon.adapters import pyvenv
from simplon.kernel.run import Result


def _boom(msg):
    raise SystemExit(msg)


def _executable(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/bin/sh\n")
    path.chmod(0o755)


def _pip(venv):
    """A pip the way pip's script maker writes it: a launcher naming this venv's own python (si#717)."""
    _executable(venv / "bin" / "python")
    pip = venv / "bin" / "pip"
    pip.write_text(f"#!{venv}/bin/python\n")
    pip.chmod(0o755)


def test_healthy_venv_short_circuits_without_any_subprocess(monkeypatch, tmp_path):
    # arrange: a venv whose bin/pip is present and executable
    venv = tmp_path / ".venv"
    _pip(venv)
    monkeypatch.setattr(pyvenv, "run", lambda argv, **kw: _boom(f"unexpected run: {argv}"))

    # act / assert: returned as-is, nothing executed
    assert pyvenv.ensure_venv(venv) == venv


def test_half_created_venv_is_rebuilt(monkeypatch, tmp_path):
    # arrange: the dir exists WITHOUT pip (the #467 shape); ensurepip works, venv creation heals it
    venv = tmp_path / ".venv"
    (venv / "bin").mkdir(parents=True)
    calls = []

    def fake_run(argv, **kw):
        calls.append(argv)
        if argv[:3] == ["python3", "-m", "venv"]:
            _pip(venv)
        return Result(rc=0, out="", err="")

    monkeypatch.setattr(pyvenv, "run", fake_run)

    # act
    pyvenv.ensure_venv(venv)

    # assert: the stale dir was wiped and recreated via plain `python3 -m venv`
    assert ["python3", "-m", "venv", str(venv)] in calls


def test_no_ensurepip_takes_the_pinned_pip(monkeypatch, tmp_path):
    # arrange: ensurepip probe fails, so the venv is created --without-pip and pip fetched into it
    venv = tmp_path / ".venv"
    calls = []
    fetched = []

    def fake_run(argv, **kw):
        calls.append(argv)
        if argv[:2] == ["python3", "-m"] and argv[2] == "ensurepip":
            return Result(rc=1, out="", err="")
        if "--without-pip" in argv:
            (venv / "bin").mkdir(parents=True, exist_ok=True)
            _executable(venv / "bin" / "python")
        if argv and argv[0] == str(venv / "bin" / "python"):
            _pip(venv)  # the wheel puts itself there
        return Result(rc=0, out="", err="")

    monkeypatch.setattr(pyvenv, "run", fake_run)
    monkeypatch.setattr(pyvenv.fetch, "download",
                        lambda url, dest, **kw: fetched.append(url) or _executable(pyvenv.Path(dest)))

    # act
    pyvenv.ensure_venv(venv)

    # assert: --without-pip creation, one download, put in by the venv's python without an index
    assert ["python3", "-m", "venv", "--without-pip", str(venv)] in calls
    assert fetched == [pyvenv.PIP_URL]
    wheel = str(venv / pyvenv.PIP_WHEEL)
    assert [str(venv / "bin" / "python"), "-I", f"{wheel}/pip", "install", "-q", "--no-index", "--no-deps", wheel] in calls
    assert not (venv / pyvenv.PIP_WHEEL).exists()
    assert os.access(venv / "bin" / "pip", os.X_OK)


def test_dies_when_pip_cannot_be_provisioned_at_all(monkeypatch, tmp_path):
    # arrange: no ensurepip, the venv is created, and the pinned pip runs but puts none there
    venv = tmp_path / ".venv"
    monkeypatch.setattr(pyvenv, "run",
                        lambda argv, **kw: Result(rc=0 if argv[:3] == ["python3", "-m", "venv"] else 1,
                                                  out="", err=""))
    monkeypatch.setattr(pyvenv.fetch, "download", lambda url, dest, **kw: _executable(pyvenv.Path(dest)))
    monkeypatch.setattr(pyvenv.log, "die", _boom)

    # act / assert: the die names the apt fix
    with pytest.raises(SystemExit, match="python3-venv"):
        pyvenv.ensure_venv(venv)


def test_venv_python_pip_returns_the_venv_bin_paths_and_installs_requirements(monkeypatch, tmp_path):
    # arrange: ensure_venv is a double that reports a ready venv; capture the pip install argv
    installs = []
    monkeypatch.setattr(pyvenv, "ensure_venv", lambda v: v)
    monkeypatch.setattr(pyvenv, "run",
                        lambda argv, **kw: installs.append(argv) or Result(rc=0, out="", err=""))

    # act
    py, pip = pyvenv.venv_python_pip(tmp_path)

    # assert: the returned executables live under <dir>/.venv/bin, and requirements.txt was pip-installed
    assert py == str(tmp_path / ".venv" / "bin" / "python")
    assert pip == str(tmp_path / ".venv" / "bin" / "pip")
    assert installs == [[pip, "install", "-q", "--disable-pip-version-check",
                         "-r", str(tmp_path / "requirements.txt")]]


def test_the_venv_can_live_apart_from_its_requirements(monkeypatch, tmp_path):
    """si#936: `venv=` moves the venv, while `requirements.txt` is still read from the suite directory."""
    # arrange
    installs = []
    elsewhere = tmp_path / "out" / "venv"
    suite = tmp_path / "suite"
    monkeypatch.setattr(pyvenv, "ensure_venv", lambda v: installs.append(("venv", v)) or v)
    monkeypatch.setattr(pyvenv, "run",
                        lambda argv, **kw: installs.append(argv) or Result(rc=0, out="", err=""))

    # act
    py, pip = pyvenv.venv_python_pip(suite, venv=elsewhere)

    # assert
    assert py == str(elsewhere / "bin" / "python"), "the python must come from the venv that was asked for"
    assert installs[0] == ("venv", elsewhere), "the venv must be built where it was asked for"
    assert installs[1][-1] == str(suite / "requirements.txt"), "requirements.txt is read from the suite dir"


# --- si#202: the host dependency has to be a diagnosis, and a failed install is not a red suite --------

def test_a_host_without_python3_is_refused_by_name_before_anything_is_wiped(monkeypatch, tmp_path):
    """Measured on 2026-09-12 with every `python*` removed from PATH: the run wiped the half-built venv
    and then ended in `FileNotFoundError: [Errno 2] No such file or directory: 'python3'`, a rendered
    traceback naming neither the tool nor the way out. The gate's own docstring promises the opposite."""
    # arrange: a half-created venv (bin/ but no pip) on a host with no python3
    venv = tmp_path / ".venv"
    (venv / "bin").mkdir(parents=True)
    monkeypatch.setattr(pyvenv.shutil, "which", lambda name: None)
    monkeypatch.setattr(pyvenv, "run", lambda argv, **kw: _boom(f"unexpected run: {argv}"))
    monkeypatch.setattr(pyvenv.log, "die", _boom)

    # act / assert
    with pytest.raises(SystemExit) as raised:
        pyvenv.ensure_venv(venv)

    message = str(raised.value)
    assert "python3 is not on PATH" in message, message
    # the container route, because "install python3" is the wrong advice on a host with only bash+docker
    assert "results_from:" in message, message
    # and the tree it might have reused is still there
    assert (venv / "bin").is_dir()


def test_a_failed_dependency_install_dies_instead_of_returning_a_venv_without_the_suites_tools(
        monkeypatch, tmp_path):
    """si#202, measured: with a bad pin in a product's requirements.txt the rc was dropped, pytest was
    started out of a venv that had none, and the gate recorded `unit: failed (rc 1) - the suite ran and
    reported failures`. The suite never ran. pip's own text is quoted because only pip knows which line
    of the file it was."""
    # arrange
    monkeypatch.setattr(pyvenv, "ensure_venv", lambda v: v)
    monkeypatch.setattr(pyvenv, "run", lambda argv, **kw: Result(
        rc=1, out="", err="ERROR: No matching distribution found for allure-pytest==2.16.1"))
    monkeypatch.setattr(pyvenv.log, "die", _boom)

    # act / assert
    with pytest.raises(SystemExit) as raised:
        pyvenv.venv_python_pip(tmp_path)

    message = str(raised.value)
    assert "requirements.txt" in message, message
    assert "No matching distribution found for allure-pytest==2.16.1" in message, message


def test_a_tampered_pip_is_refused_and_never_run(monkeypatch, tmp_path):
    # arrange (si#668): ensurepip is missing, so the pinned pip is the route; the real download serves a
    # file that is not that one
    import servedbytes
    venv = tmp_path / ".venv"
    ran = []

    def fake_run(argv, **kw):
        ran.append(argv)
        if argv[:3] == ["python3", "-m", "ensurepip"]:
            return Result(rc=1, out="", err="")
        if "--without-pip" in argv:
            _executable(venv / "bin" / "python")
        return Result(rc=0, out="", err="")

    monkeypatch.setattr(pyvenv, "run", fake_run)
    servedbytes.serve(monkeypatch, b"not that pip\n")
    monkeypatch.setattr(pyvenv.log, "die", _boom)

    # act
    with pytest.raises(SystemExit) as refused:
        pyvenv.ensure_venv(venv)

    # assert: the refusal names the URL and the pin, and the venv's python never ran a script
    assert pyvenv.PIP_URL in str(refused.value) and pyvenv.PIP_SHA256 in str(refused.value)
    assert not [argv for argv in ran if argv[0] == str(venv / "bin" / "python")]
    assert not (venv / pyvenv.PIP_WHEEL).exists()


# --- si#717: a venv moved (or copied) with its repository keeps a pip bound to another venv --------------
#
# REAL venvs, not doubles, because the defect lives in what the OS does with a stale shebang: `bin/pip` is
# present and executable, so `os.access(pip, X_OK)` said healthy, and posix_spawn then raised
# `FileNotFoundError` naming the pip that exists. A double that writes `#!/bin/sh` cannot show that.

def _host_has_ensurepip():
    if not shutil.which("python3"):
        return False
    return subprocess.run(["python3", "-m", "ensurepip", "--version"], capture_output=True).returncode == 0


needs_ensurepip = pytest.mark.skipif(not _host_has_ensurepip(),
                                     reason="no python3 with ensurepip here to build a real venv from")


def _real_venv(path):
    subprocess.run(["python3", "-m", "venv", str(path)], check=True, capture_output=True)
    return path


@needs_ensurepip
def test_a_venv_moved_with_its_repository_is_rebuilt_and_its_suite_installs(tmp_path):
    """Measured on agile-cockpit (2026-11-16): after the repository moved, every suite gate died with
    `FileNotFoundError: ... .venv/bin/pip` before a test ran; moving the `.venv` away made each one pass."""
    # arrange: a real venv built at the old path, then the whole suite directory moved
    old = tmp_path / "old" / "suite"
    _real_venv(old / ".venv")
    (old / "requirements.txt").write_text("")
    suite = tmp_path / "new" / "suite"
    suite.parent.mkdir()
    old.rename(suite)
    assert os.access(suite / ".venv" / "bin" / "pip", os.X_OK)  # all the old probe looked at

    # act
    py, pip = pyvenv.venv_python_pip(suite)

    # assert: pip runs, and it runs as this venv
    assert subprocess.run([pip, "--version"], capture_output=True).returncode == 0
    prefix = subprocess.run([py, "-c", "import sys; print(sys.prefix)"], capture_output=True, text=True)
    assert prefix.stdout.strip() == str(suite / ".venv")


@needs_ensurepip
def test_a_venv_copied_while_the_original_still_exists_is_rebuilt(tmp_path):
    """The copied shape of the same defect, measured on 2026-11-20: the copy's pip runs, through the
    ORIGINAL venv's python, and installs into the original. The suite would then start without its
    dependencies, so 'pip runs' is not the health check - 'pip runs as this venv' is."""
    # arrange
    original = _real_venv(tmp_path / "a" / ".venv")
    copy = tmp_path / "b" / ".venv"
    shutil.copytree(original, copy, symlinks=True)

    # act
    pyvenv.ensure_venv(copy)

    # assert: the copy's pip now reports the copy's site-packages, and the original was left alone
    said = subprocess.run([str(copy / "bin" / "pip"), "--version"], capture_output=True, text=True).stdout
    assert str(copy) in said, said
    assert (original / "bin" / "pip").read_text().startswith(f"#!{original}/bin/python")


def test_a_long_path_pip_wrapper_bound_to_its_own_venv_is_healthy(monkeypatch, tmp_path):
    # arrange: past the kernel's shebang length pip writes a `#!/bin/sh` wrapper whose `exec` line names
    # the interpreter; read naively, `/bin/sh` exists and is not this venv's
    venv = tmp_path / ".venv"
    _executable(venv / "bin" / "python")
    pip = venv / "bin" / "pip"
    pip.write_text(f"#!/bin/sh\n'''exec' {venv}/bin/python \"$0\" \"$@\"\n' '''\nimport sys\n")
    pip.chmod(0o755)
    monkeypatch.setattr(pyvenv, "run", lambda argv, **kw: _boom(f"unexpected run: {argv}"))

    # act / assert: returned as-is, nothing executed
    assert pyvenv.ensure_venv(venv) == venv


def test_a_venv_that_cannot_be_rebuilt_is_refused_by_name_with_the_way_out(monkeypatch, tmp_path):
    # arrange: a stale pip whose interpreter is gone, and a rebuild that removes nothing and fixes nothing
    venv = tmp_path / ".venv"
    pip = venv / "bin" / "pip"
    pip.parent.mkdir(parents=True)
    pip.write_text("#!/nowhere/old/.venv/bin/python3\n")
    pip.chmod(0o755)
    monkeypatch.setattr(pyvenv.shutil, "rmtree", lambda *a, **kw: None)
    monkeypatch.setattr(pyvenv, "run", lambda argv, **kw: Result(rc=0, out="", err=""))
    monkeypatch.setattr(pyvenv.log, "die", _boom)

    # act / assert: a refusal, never a returned venv a suite would then run out of
    with pytest.raises(SystemExit) as refused:
        pyvenv.ensure_venv(venv)
    message = str(refused.value)
    assert f"Remove {venv}" in message, message


# --- si#1069: a venv that cannot be created says why, not "ensurepip missing" ----------------------------
#
# Measured on netctl's runner (CI run 48416361419) and again here as uid 1001 against a root-owned
# `build/venvs` at mode 755: `python3 -m venv` printed `Error: [Errno 13] Permission denied: '.../unit'`
# and exited 1, `ensure_venv` dropped both, found no pip, and died with "ensurepip missing and get-pip.py
# failed; install venv support: sudo apt install python3-venv" - on a host whose ensurepip works.

def test_a_failed_venv_creation_is_quoted_not_blamed_on_ensurepip(monkeypatch, tmp_path):
    # arrange: ensurepip is there, and `python3 -m venv` fails with its own reason
    venv = tmp_path / "build" / "venvs" / "unit" / "x"
    said = f"Error: [Errno 13] Permission denied: '{venv.parent}'"

    def fake_run(argv, **kw):
        if argv[:3] == ["python3", "-m", "venv"]:
            return Result(rc=1, out="", err=said + "\n")
        return Result(rc=0, out="", err="")

    monkeypatch.setattr(pyvenv, "run", fake_run)
    monkeypatch.setattr(pyvenv.log, "die", _boom)

    # act
    with pytest.raises(SystemExit) as refused:
        pyvenv.ensure_venv(venv)

    # assert: the venv's own words reach the reader, and the wrong fix is not offered
    message = str(refused.value)
    assert said in message, message
    assert "ensurepip" not in message and "python3-venv" not in message, message


def test_a_failed_venv_creation_without_ensurepip_is_quoted_before_any_download(monkeypatch, tmp_path):
    # arrange: no ensurepip, so the `--without-pip` route, and that venv creation fails with its reason
    venv = tmp_path / ".venv"
    said = f"Error: [Errno 13] Permission denied: '{venv}'"

    def fake_run(argv, **kw):
        if argv[:3] == ["python3", "-m", "venv"]:
            return Result(rc=1, out="", err=said + "\n")
        return Result(rc=1, out="", err="")

    monkeypatch.setattr(pyvenv, "run", fake_run)
    monkeypatch.setattr(pyvenv.fetch, "download", lambda *a, **kw: _boom("downloaded into a venv that is not there"))
    monkeypatch.setattr(pyvenv.log, "die", _boom)

    # act
    with pytest.raises(SystemExit) as refused:
        pyvenv.ensure_venv(venv)

    # assert
    message = str(refused.value)
    assert said in message, message
    assert "python3-venv" not in message, message


def test_a_pip_that_does_not_install_itself_is_quoted(monkeypatch, tmp_path):
    # arrange: no ensurepip, the venv is created, and the pinned pip fails
    venv = tmp_path / ".venv"
    said = "ERROR: Could not install packages due to an OSError: No space left on device"

    def fake_run(argv, **kw):
        if argv[:3] == ["python3", "-m", "venv"]:
            _executable(venv / "bin" / "python")
            return Result(rc=0, out="", err="")
        if argv and argv[0] == str(venv / "bin" / "python"):
            return Result(rc=1, out="", err=said + "\n")
        return Result(rc=1, out="", err="")

    monkeypatch.setattr(pyvenv, "run", fake_run)
    monkeypatch.setattr(pyvenv.fetch, "download", lambda url, dest, **kw: _executable(pyvenv.Path(dest)))
    monkeypatch.setattr(pyvenv.log, "die", _boom)

    # act
    with pytest.raises(SystemExit) as refused:
        pyvenv.ensure_venv(venv)

    # assert: pip's own words, and the apt route
    message = str(refused.value)
    assert said in message, message
    assert pyvenv.PIP_WHEEL in message and "rc 1" in message and "python3-venv" in message, message


def test_a_path_this_uid_owns_but_cannot_write_is_not_blamed_on_a_container(monkeypatch, tmp_path):
    # arrange: the denial is not about ownership (a read-only mount, an ACL, root on /proc): the owner is
    # this uid, so "owned by uid N and not writable by uid N - remove that tree" would contradict itself
    venv = tmp_path / "ro" / ".venv"
    venv.parent.mkdir()
    real_access = os.access

    # act
    with monkeypatch.context() as m:
        m.setattr(pyvenv.os, "access",
                  lambda path, mode, **kw: False if Path(path) == venv.parent else real_access(path, mode, **kw))
        said = pyvenv._blocked_by(venv)

    # assert
    assert said == f"{venv.parent} is not writable by uid {os.getuid()}.", said


_STRANGER = 65534


@pytest.mark.skipif(not (hasattr(os, "geteuid") and os.geteuid() == 0 and shutil.which("setpriv")
                         and shutil.which("python3")),
                    reason="needs root and setpriv to leave a tree owned by root and build into it as another uid")
def test_a_venv_under_a_tree_a_root_container_left_names_the_path_and_its_owner():
    """The real instance, not a double: a root-owned `build/venvs` at 755, and `ensure_venv` run as a uid
    that owns none of it, with the host's own python3 doing the failing."""
    # arrange: the PATH python3 has to be one the stranger can run at all, or there is nothing to measure
    python3 = shutil.which("python3")
    probe = subprocess.run(["setpriv", f"--reuid={_STRANGER}", f"--regid={_STRANGER}", "--clear-groups",
                            python3, "-c", "pass"], capture_output=True, timeout=60)
    if probe.returncode != 0:
        pytest.skip(f"uid {_STRANGER} cannot run {python3} here")
    # a tree every uid can traverse (tmp_path is root's alone), with the kernel copied into it
    where = Path(tempfile.mkdtemp(prefix="simplon-si1069-"))
    try:
        where.chmod(0o755)
        shutil.copytree(Path(pyvenv.__file__).parents[1], where / "src" / "simplon",
                        ignore=shutil.ignore_patterns("__pycache__"))
        for path in [where / "src", *(where / "src").rglob("*")]:
            path.chmod(0o755 if path.is_dir() else 0o644)
        blocked = where / "build" / "venvs"
        blocked.mkdir(parents=True)
        (where / "build").chmod(0o755)
        blocked.chmod(0o755)
        venv = blocked / "unit" / "x"
        drive = (f"from pathlib import Path\nfrom simplon.adapters import pyvenv\n"
                 f"pyvenv.ensure_venv(Path({str(venv)!r}))\n")

        # act
        done = subprocess.run(["setpriv", f"--reuid={_STRANGER}", f"--regid={_STRANGER}", "--clear-groups",
                               "python3", "-c", drive], cwd=where, capture_output=True, text=True, timeout=120,
                              env={**os.environ, "HOME": str(where), "PYTHONPATH": str(where / "src")})

        # assert: refused, naming the path that blocks it, its owner, the caller, and the venv's own words
        said = done.stdout + done.stderr
        assert done.returncode != 0, said
        assert "ensurepip" not in said and "python3-venv" not in said, said
        assert f"{blocked} is owned by uid 0" in said, said
        assert f"uid {_STRANGER}" in said, said
        assert "Permission denied" in said, said
    finally:
        shutil.rmtree(where, ignore_errors=True)
