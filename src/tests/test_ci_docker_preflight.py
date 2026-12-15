"""Unit tests for `runner:docker-preflight` (si#623): a job's first step runs a container from where the
kernel uses docker, and a refusal names who asked, what the socket is, which gid `--group-add` handed over,
and the way out.

Docker is a stub on PATH (`dockerstub`): a real process, so the body's real `run`, exit code and output are
what is tested. The socket is a real file under tmp_path named through DOCKER_HOST, so its uid, gid and mode
are read by a real `stat`. What the stub cannot show is a real daemon refusing a real socket: that is
`test_the_probe_runs_a_real_container_on_this_host` for the green half, and the PR's reproduction for the
red half (the kernel image, `--user` and a `--group-add` that does not match). AAA throughout.

THE BOOTSTRAP HALF (si#1141) stages only what a unit test cannot do: the download (a stub client lands where
the static one would; `fetch.download` raising for no network) and the privilege (`_sudo_prefix`). What it
was measured against instead is a Debian 13 container with no docker, standing in for a self-hosted runner,
through `./simplon.sh support runner docker-preflight` with DELIVERY_DOCKER_BOOTSTRAP=1 (si#1141's PR): origin/main
red with "no `docker` on PATH"; root without the socket installs the engine with the pinned script, warns that
`systemctl enable --now docker` failed (no systemd in a container), and is red naming the socket NOT MOUNTED;
uid 65534 fetches the static client and is red the same way; with `--network none` root is red naming the
install script's download and uid 65534 the static bundle's; with the host's socket mounted both ran the probe
container and were green. The preflight provides the CLIENT only and fixes no daemon access (Marco, 2026-12-13):
`test_the_preflight_does_not_fix_daemon_access_so_a_refused_socket_stays_red` holds it with stubbed host tools.
LIMITS: an install script that exits non-zero and a host that is not Linux were
staged here, not run; an engine that installs AND starts (a VM with systemd) was not measured, and in a
container the engine never starts, so there the daemon is still the host's socket.
"""
from __future__ import annotations

import os

import pytest

from conftest import docker_is_usable
from dockerstub import docker_on_path
from simplon.adapters import docker
from simplon.manifest import context
from simplon.tasks import dockerpreflight

#: What the daemon answered on ghr-8 on 2026-11-11 (run 42979640016), verbatim.
_DENIED = "permission denied while trying to connect to the docker API at unix:///var/run/docker.sock"


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch, tmp_path):
    # The way out a refusal names is branded from the product's context, as a launcher registers it.
    monkeypatch.setattr(context, "_current", context.ProductContext("netctl", tmp_path, tmp_path / "netctl.yaml"))
    monkeypatch.delenv("DOCKER_HOST", raising=False)
    monkeypatch.delenv("DOCKER_CONTEXT", raising=False)
    monkeypatch.delenv("DELIVERY_ROUTE", raising=False)
    # A CI runner of a bootstrap kind sets it in the job's env; a test that wants it says so (si#1141).
    monkeypatch.delenv(docker.DOCKER_BOOTSTRAP_ENV, raising=False)
    monkeypatch.delenv("GITHUB_PATH", raising=False)


def _out(capsys) -> str:
    captured = capsys.readouterr()
    return captured.out + captured.err


def _refusing_docker(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("PATH", str(docker_on_path(tmp_path, f"echo '{_DENIED}' >&2\nexit 1\n")))


def _socket(tmp_path, monkeypatch, mode: int):
    """A real file at a real mode, named as the socket through DOCKER_HOST."""
    sock = tmp_path / "docker.sock"
    sock.touch()
    sock.chmod(mode)
    monkeypatch.setenv("DOCKER_HOST", f"unix://{sock}")
    return sock


def _as(monkeypatch, uid: int, gid: int, groups: list[int]) -> None:
    """This process as somebody else: the suite runs as root here, and root is never refused a socket."""
    monkeypatch.setattr(docker.os, "getuid", lambda: uid)
    monkeypatch.setattr(docker.os, "getgid", lambda: gid)
    monkeypatch.setattr(docker.os, "getgroups", lambda: groups)
    real = os.access
    # Only the socket is refused: `shutil.which` asks `os.access` too, and must still find the stub.
    monkeypatch.setattr(docker.os, "access", lambda p, m: False if str(p).endswith(".sock") else real(p, m))


def test_a_refused_socket_in_the_kernel_container_names_who_what_the_gid_and_the_way_out(
        tmp_path, monkeypatch, capsys):
    # arrange: the shape measured on ghr-8 - the kernel container, a non-root user, a group-add that is
    # not the socket's gid
    _refusing_docker(tmp_path, monkeypatch)
    sock = _socket(tmp_path, monkeypatch, 0o660)
    monkeypatch.setenv("DELIVERY_ROUTE", "inside")
    _as(monkeypatch, 5000, 5000, [5000, 4242])
    found = sock.stat()

    # act
    rc = dockerpreflight.ci_preflight()

    # assert
    out = _out(capsys)
    assert rc == 1
    assert _DENIED in out
    assert "uid 5000" in out and "groups 4242, 5000" in out
    assert f"{sock} uid {found.st_uid}, gid {found.st_gid}, mode 0660" in out
    assert "--group-add: 4242" in out
    assert f"gid {found.st_gid} is not among" in out


def test_a_socket_no_group_may_write_names_the_mode_not_the_group(tmp_path, monkeypatch, capsys):
    # arrange: a socket at 0600 - no group membership and no --group-add can reach it, so naming the group
    # would send the operator after the wrong cure
    _refusing_docker(tmp_path, monkeypatch)
    sock = _socket(tmp_path, monkeypatch, 0o600)
    monkeypatch.setenv("DELIVERY_ROUTE", "inside")
    _as(monkeypatch, 5000, 5000, [5000, sock.stat().st_gid])

    # act
    rc = dockerpreflight.ci_preflight()

    # assert
    out = _out(capsys)
    assert rc == 1
    assert "mode 0600" in out and "no group membership and no --group-add" in out


def test_on_the_host_route_the_way_out_is_the_docker_group_and_no_group_add_is_claimed(
        tmp_path, monkeypatch, capsys):
    # arrange: the venv route - the kernel runs on the host as the runner's user, nothing was group-added
    _refusing_docker(tmp_path, monkeypatch)
    _socket(tmp_path, monkeypatch, 0o660)
    _as(monkeypatch, 5000, 5000, [5000])

    # act
    rc = dockerpreflight.ci_preflight()

    # assert
    out = _out(capsys)
    assert rc == 1
    assert "--group-add: none" in out and "on the host" in out
    assert "support runner privileges <user>" in out


def test_a_missing_socket_says_so(tmp_path, monkeypatch, capsys):
    # arrange
    _refusing_docker(tmp_path, monkeypatch)
    monkeypatch.setenv("DOCKER_HOST", f"unix://{tmp_path}/absent.sock")

    # act
    rc = dockerpreflight.ci_preflight()

    # assert
    assert rc == 1
    assert "NOT MOUNTED" in _out(capsys)


def test_green_only_from_a_container_that_ran(tmp_path, monkeypatch, capsys):
    # arrange: a docker that records what it was asked - presence is not capability, so `docker version`
    # answering must not be what turns this green
    asked = tmp_path / "argv"
    monkeypatch.setenv("PATH", str(docker_on_path(tmp_path, f'echo "$@" > {asked}\nexit 0\n')))

    # act
    rc = dockerpreflight.ci_preflight()

    # assert
    assert rc == 0
    assert asked.read_text().split() == ["run", "--rm", "--network", "none", dockerpreflight.PROBE_IMAGE, "true"]


def test_the_probe_image_is_pinned_by_digest():
    assert "@sha256:" in dockerpreflight.PROBE_IMAGE


def test_no_docker_on_path_is_red(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("PATH", str(tmp_path))

    assert dockerpreflight.ci_preflight() == 1
    out = _out(capsys)
    assert "no `docker` on PATH" in out
    assert f"set {docker.DOCKER_BOOTSTRAP_ENV}=1" in out


def _bootstrapping(tmp_path, monkeypatch, *, system: str = "Linux"):
    """The flag a bootstrap runner kind sets, on `system`, with no docker anywhere on PATH, no root and no sudo:
    the static-client path, with the tool dir under tmp_path. Returns that dir."""
    monkeypatch.setenv(docker.DOCKER_BOOTSTRAP_ENV, "1")
    monkeypatch.setattr(docker.platform, "system", lambda: system)
    monkeypatch.setenv("PATH", str(tmp_path / "empty"))
    monkeypatch.setattr(docker, "_sudo_prefix", lambda: None)
    bindir = tmp_path / "tools"
    monkeypatch.setattr(docker, "tools_bin", lambda: bindir)
    return bindir


def test_with_the_bootstrap_flag_a_runner_without_docker_gets_one_and_the_probe_runs_it(
        tmp_path, monkeypatch, capsys):
    # arrange (si#1141, measured by cleon-firn on ghr-9): the runner kind sets the flag and has no docker. The
    # fetch is staged - a real executable that records its argv lands where the static client would - and the
    # rest is the real gate and the real probe.
    bindir = _bootstrapping(tmp_path, monkeypatch)
    asked = tmp_path / "argv"

    def fetched(dest):
        docker_on_path(tmp_path, f'echo "$@" >> {asked}\nexit 0\n').joinpath("docker").rename(dest)

    bindir.mkdir()
    monkeypatch.setattr(docker, "_fetch_static_cli", fetched)

    # act
    rc = dockerpreflight.ci_preflight()

    # assert: the client was provisioned, and green came from the container probe and nothing before it
    assert rc == 0, _out(capsys)
    calls = [line.split() for line in asked.read_text().splitlines()]
    assert calls == [["run", "--rm", "--network", "none", dockerpreflight.PROBE_IMAGE, "true"]]


def test_a_static_client_is_handed_to_the_jobs_later_steps_through_github_path(tmp_path, monkeypatch, capsys):
    # arrange (si#1141): the bootstrap could only fetch the static client into the tool dir. That dir is on this
    # process' PATH and on nobody else's, and a later step that is not the kernel's - `docker/setup-qemu-action` -
    # looks for `docker` on the job's PATH.
    bindir = _bootstrapping(tmp_path, monkeypatch)
    bindir.mkdir()
    monkeypatch.setattr(docker, "_fetch_static_cli",
                        lambda dest: docker_on_path(tmp_path, "exit 0\n").joinpath("docker").rename(dest))
    github_path = tmp_path / "github_path"
    github_path.write_text("/earlier/step\n")
    monkeypatch.setenv("GITHUB_PATH", str(github_path))

    # act
    rc = dockerpreflight.ci_preflight()

    # assert: appended, the file's earlier lines kept
    assert rc == 0, _out(capsys)
    assert github_path.read_text().splitlines() == ["/earlier/step", str(bindir)]


def test_a_github_path_without_a_final_newline_keeps_its_last_entry(tmp_path, monkeypatch, capsys):
    # arrange (si#1141 review): an earlier step wrote its entry without a newline; appending to it as is would
    # glue the two directories into one that exists nowhere
    bindir = _bootstrapping(tmp_path, monkeypatch)
    bindir.mkdir()
    monkeypatch.setattr(docker, "_fetch_static_cli",
                        lambda dest: docker_on_path(tmp_path, "exit 0\n").joinpath("docker").rename(dest))
    github_path = tmp_path / "github_path"
    github_path.write_text("/opt/x")
    monkeypatch.setenv("GITHUB_PATH", str(github_path))

    # act
    rc = dockerpreflight.ci_preflight()

    # assert
    assert rc == 0, _out(capsys)
    assert github_path.read_text().splitlines() == ["/opt/x", str(bindir)]


def test_a_docker_already_on_the_jobs_path_is_not_written_to_github_path(tmp_path, monkeypatch):
    # arrange: the bootstrap found a docker the job already has (the engine's, or the runner's own)
    _bootstrapping(tmp_path, monkeypatch)
    monkeypatch.setenv("PATH", str(docker_on_path(tmp_path, "exit 0\n")))
    github_path = tmp_path / "github_path"
    github_path.write_text("")
    monkeypatch.setenv("GITHUB_PATH", str(github_path))

    # act
    rc = dockerpreflight.ci_preflight()

    # assert
    assert rc == 0
    assert github_path.read_text() == ""


def test_a_bootstrap_that_cannot_download_is_red_naming_the_download_not_a_missing_docker(
        tmp_path, monkeypatch, capsys):
    # arrange: no root, no sudo, and no network - the static client cannot be fetched
    _bootstrapping(tmp_path, monkeypatch)
    monkeypatch.setattr(docker.platform, "machine", lambda: "x86_64")

    def offline(url, dest, **kw):
        raise docker.fetch.DownloadError(f"could not reach {url}: [Errno -3] Temporary failure in name resolution")

    monkeypatch.setattr(docker.fetch, "download", offline)

    # act
    with pytest.raises(SystemExit) as died:
        dockerpreflight.ci_preflight()

    # assert: red, saying why the engine was not installed and why the client was not fetched
    out = _out(capsys)
    assert died.value.code == 1
    assert "no root and no passwordless sudo" in out
    assert "docker bootstrap: could not reach https://download.docker.com/" in out
    assert "Temporary failure in name resolution" in out
    assert "no `docker` on PATH" not in out


def test_a_bootstrapped_client_with_no_daemon_gets_the_probes_report_not_the_gates(tmp_path, monkeypatch, capsys):
    # arrange: the client is there and the daemon refuses: the preflight fixes no daemon access, so the probe's
    # report names the socket, and not `unreachable()`
    _bootstrapping(tmp_path, monkeypatch)
    _refusing_docker(tmp_path, monkeypatch)
    monkeypatch.setenv("DOCKER_HOST", f"unix://{tmp_path}/absent.sock")

    # act
    rc = dockerpreflight.ci_preflight()

    # assert
    out = _out(capsys)
    assert rc == 1
    assert _DENIED in out and "NOT MOUNTED" in out


def test_the_preflight_does_not_fix_daemon_access_so_a_refused_socket_stays_red(tmp_path, monkeypatch, capsys):
    # arrange (si#1141 review, Marco 2026-12-13): the flag set, passwordless sudo, docker on PATH, the socket
    # refusing this process - and a `setfacl` that WOULD open it. The gate's self-fix (systemctl, groupadd,
    # usermod, setfacl) is for the steps after the preflight; here it would turn green the si#623/si#87 class,
    # a membership that never reached the runner's process. Every host tool is a real stub that records itself.
    _bootstrapping(tmp_path, monkeypatch)
    opened = tmp_path / "acl-granted"
    ran = tmp_path / "ran"
    bindir = docker_on_path(tmp_path, f'[ -e {opened} ] && exit 0\necho \'{_DENIED}\' >&2\nexit 1\n')
    for tool in ("sudo", "systemctl", "groupadd", "usermod", "setfacl", "chmod"):
        stub = bindir / tool
        body = {"setfacl": f"exec /usr/bin/touch {opened}\n", "sudo": '[ "$1" = -n ] && shift\nexec "$@"\n'}.get(tool, "")
        stub.write_text(f"#!/bin/sh\necho {tool} >> {ran}\n{body}")
        stub.chmod(0o755)
    monkeypatch.setenv("PATH", str(bindir))
    monkeypatch.setattr(docker, "_sudo_prefix", lambda: ["sudo", "-n"])
    monkeypatch.setattr(docker, "_invoking_user", lambda: "runner")
    sock = _socket(tmp_path, monkeypatch, 0o660)
    _as(monkeypatch, 5000, 5000, [5000])

    # act
    rc = dockerpreflight.ci_preflight()

    # assert: red with the si#623 report, and no host tool was run to make it green
    out = _out(capsys)
    assert rc == 1, out
    assert _DENIED in out and f"{sock} uid" in out
    assert not ran.exists(), ran.read_text()


def test_the_bootstrap_flag_off_linux_is_red_naming_the_host_not_the_flag(tmp_path, monkeypatch, capsys):
    # arrange: the flag is set on a host the bootstrap does not serve - telling it to set the flag is no way out
    _bootstrapping(tmp_path, monkeypatch, system="Darwin")
    monkeypatch.setattr(docker, "_fetch_static_cli", lambda dest: pytest.fail("fetched off Linux"))

    # act
    rc = dockerpreflight.ci_preflight()

    # assert
    out = _out(capsys)
    assert rc == 1
    assert "on Linux only and this host is Darwin" in out
    assert f"set {docker.DOCKER_BOOTSTRAP_ENV}=1" not in out


def test_a_probe_that_hangs_is_red_with_a_verdict(tmp_path, monkeypatch, capsys):
    # arrange: a run that hangs is neither green nor red
    monkeypatch.setenv("PATH", str(docker_on_path(tmp_path, "exec /bin/sleep 5\n")))
    monkeypatch.setattr(dockerpreflight, "PROBE_TIMEOUT_S", 0.5)

    # act
    rc = dockerpreflight.ci_preflight()

    # assert
    assert rc == 1
    assert "did not finish within" in _out(capsys)


@pytest.mark.skipif(not docker_is_usable(), reason="no docker daemon here to run the probe against")
def test_the_probe_runs_a_real_container_on_this_host(capsys):
    # arrange / act
    rc = dockerpreflight.ci_preflight()

    # assert
    assert rc == 0, _out(capsys)
