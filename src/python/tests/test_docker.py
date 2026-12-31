"""Unit tests for docker - the docker CLI gate + opt-in static bootstrap (netctl#477). Moved here from
netctl - the gate is platform's now (netctl#649). No network, no real downloads, no real PATH mutation
beyond the monkeypatched environment; AAA throughout."""
import os
from pathlib import Path

import pytest

from simplon.manifest import context
from simplon.adapters import docker


def _boom(msg):
    raise SystemExit(msg)


@pytest.fixture(autouse=True)
def _product_context(tmp_path, monkeypatch):
    """Every test runs with a registered product context (the die hints + tools_bin read
    `context.current()`); default product name 'netctl'. Individual tests re-register to assert
    per-product branding. monkeypatch restores the previous context after each test."""
    monkeypatch.setattr(context, "_current",
                        context.ProductContext("netctl", tmp_path, tmp_path / "netctl.yaml"))


def test_gate_is_a_noop_when_docker_is_on_path(monkeypatch):
    # arrange: docker resolvable, bootstrap off; any die, fetch or daemon probe would be a failure
    monkeypatch.delenv(docker.DOCKER_BOOTSTRAP_ENV, raising=False)
    monkeypatch.setattr(docker.shutil, "which", lambda tool: "/usr/bin/docker")
    monkeypatch.setattr(docker.log, "die", _boom)
    monkeypatch.setattr(docker, "_fetch_static_cli", lambda dest: _boom("fetched"))
    monkeypatch.setattr(docker, "_daemon_reachable", lambda: _boom("probed"))

    # act / assert: returns silently
    docker.ensure_docker()


def test_bootstrap_probes_the_daemon_even_when_the_cli_is_present(monkeypatch):
    # arrange: bootstrap on, CLI there, daemon answers - the gate must verify end to end (#488)
    monkeypatch.setenv(docker.DOCKER_BOOTSTRAP_ENV, "1")
    monkeypatch.setattr(docker.platform, "system", lambda: "Linux")
    monkeypatch.setattr(docker.shutil, "which", lambda tool: "/usr/bin/docker")
    monkeypatch.setattr(docker.log, "die", _boom)
    probed = []
    monkeypatch.setattr(docker, "_daemon_reachable", lambda: probed.append(1) or True)

    # act
    docker.ensure_docker()

    # assert
    assert probed == [1]


def test_gate_dies_naming_the_flag_when_docker_missing_and_bootstrap_off(monkeypatch):
    # arrange: no docker, flag unset
    monkeypatch.setattr(docker.shutil, "which", lambda tool: None)
    monkeypatch.delenv(docker.DOCKER_BOOTSTRAP_ENV, raising=False)
    monkeypatch.setattr(docker.log, "die", _boom)

    # act / assert: today's failure, but the message names both fixes (the kernel-namespaced flag)
    with pytest.raises(SystemExit, match=docker.DOCKER_BOOTSTRAP_ENV):
        docker.ensure_docker()


def test_gate_die_hint_is_product_branded_from_the_context(monkeypatch, tmp_path):
    # arrange: a DIFFERENT product registers its context; the install hint must brand to IT, proving the
    # gate reads context.current().name instead of a hardcoded netctl (the netctl#649 extraction seam)
    monkeypatch.setattr(context, "_current",
                        context.ProductContext("asbundle", tmp_path, tmp_path / "asbundle.yaml"))
    monkeypatch.setattr(docker.shutil, "which", lambda tool: None)
    monkeypatch.delenv(docker.DOCKER_BOOTSTRAP_ENV, raising=False)
    monkeypatch.setattr(docker.log, "die", _boom)

    # act / assert: the hint derives the product's shim name from the context
    with pytest.raises(SystemExit, match=r"\./asbundle\.sh install"):
        docker.ensure_docker()


def test_gate_dies_not_bootstraps_off_linux_even_with_the_flag(monkeypatch):
    # arrange: flag set but a non-Linux host (no static linux binary would run there)
    monkeypatch.setattr(docker.shutil, "which", lambda tool: None)
    monkeypatch.setenv(docker.DOCKER_BOOTSTRAP_ENV, "1")
    monkeypatch.setattr(docker.platform, "system", lambda: "Darwin")
    monkeypatch.setattr(docker.log, "die", _boom)
    monkeypatch.setattr(docker, "_fetch_static_cli", lambda dest: _boom("fetched"))

    # act / assert: and the way out is not the flag it already set (si#1141)
    with pytest.raises(SystemExit, match="missing required tool: docker") as died:
        docker.ensure_docker()
    assert "on Linux only and this host is Darwin" in str(died.value)
    assert f"set {docker.DOCKER_BOOTSTRAP_ENV}=1" not in str(died.value)


def test_bootstrap_fetches_the_cli_prepends_path_and_probes_the_daemon(monkeypatch, tmp_path):
    # arrange: flag on, Linux, NO privileges (static-client path), no docker until the fetch
    bin_dir = tmp_path / "bin"
    monkeypatch.setenv(docker.DOCKER_BOOTSTRAP_ENV, "1")
    monkeypatch.setattr(docker.platform, "system", lambda: "Linux")
    monkeypatch.setattr(docker, "tools_bin", lambda: bin_dir)
    monkeypatch.setattr(docker, "_sudo_prefix", lambda: None)
    monkeypatch.setattr(docker.log, "die", _boom)

    fetched = []

    def fake_fetch(dest):
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text("#!/bin/sh\n")
        fetched.append(dest)

    monkeypatch.setattr(docker, "_fetch_static_cli", fake_fetch)
    monkeypatch.setattr(docker.shutil, "which",
                        lambda tool: str(bin_dir / "docker") if (bin_dir / "docker").is_file() else None)
    monkeypatch.setattr(docker, "_daemon_reachable", lambda: True)

    # act
    docker.ensure_docker()

    # assert: exactly one fetch into the tool dir, which is now on the process PATH
    assert fetched == [bin_dir / "docker"]
    assert str(bin_dir) in docker.os.environ["PATH"].split(docker.os.pathsep)[0]


def test_bootstrap_dies_with_the_socket_hint_when_no_daemon_is_reachable(monkeypatch, tmp_path):
    # arrange: the CLI provisions fine, but `docker version` cannot reach a daemon (unmounted socket)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(parents=True)
    (bin_dir / "docker").write_text("#!/bin/sh\n")
    monkeypatch.setenv(docker.DOCKER_BOOTSTRAP_ENV, "1")
    monkeypatch.setattr(docker.platform, "system", lambda: "Linux")
    monkeypatch.setattr(docker, "tools_bin", lambda: bin_dir)
    monkeypatch.setattr(docker, "_sudo_prefix", lambda: None)
    monkeypatch.setattr(docker, "_daemon_reachable", lambda: False)
    monkeypatch.setattr(docker.log, "die", _boom)

    # arrange detail: which() must report absent BEFORE the bootstrap branch is taken
    calls = {"n": 0}

    def which_missing_first(tool, **kw):   # host.context_endpoint passes path= (si#564)
        calls["n"] += 1
        return None if calls["n"] == 1 else str(bin_dir / "docker")

    monkeypatch.setattr(docker.shutil, "which", which_missing_first)

    # act / assert: the die names the socket mount
    with pytest.raises(SystemExit, match="docker.sock"):
        docker.ensure_docker()


def test_static_cli_url_maps_machine_spellings_to_dockers_arch_dirs():
    # arrange / act / assert: both spellings per arch resolve to docker's directory names
    v = docker.DOCKER_CLI_VERSION
    assert docker.static_cli_url("x86_64").endswith(f"/x86_64/docker-{v}.tgz")
    assert docker.static_cli_url("amd64").endswith(f"/x86_64/docker-{v}.tgz")
    assert docker.static_cli_url("arm64").endswith(f"/aarch64/docker-{v}.tgz")
    assert docker.static_cli_url("aarch64").endswith(f"/aarch64/docker-{v}.tgz")


def test_static_cli_url_dies_on_an_unpublished_architecture(monkeypatch):
    # arrange
    monkeypatch.setattr(docker.log, "die", _boom)

    # act / assert
    with pytest.raises(SystemExit, match="riscv128"):
        docker.static_cli_url("riscv128")


def test_socket_state_names_an_unmounted_socket(monkeypatch, tmp_path):
    # arrange: DOCKER_HOST points at a unix socket path that does not exist in this namespace
    monkeypatch.setenv("DOCKER_HOST", f"unix://{tmp_path}/docker.sock")

    # act / assert
    assert "NOT MOUNTED" in docker._socket_state()


def test_socket_state_names_a_mounted_but_unwritable_socket(monkeypatch, tmp_path):
    # arrange: the socket path exists but this uid has no write access (the --group-add gap)
    sock = tmp_path / "docker.sock"
    sock.touch()
    monkeypatch.setenv("DOCKER_HOST", f"unix://{sock}")
    monkeypatch.setattr(docker.os, "access", lambda p, m: False)

    # act / assert
    assert "NOT WRITABLE" in docker._socket_state()


def test_an_unwritable_socket_names_the_host_runner_cure_and_the_container_one(monkeypatch, tmp_path):
    """si#360: a runner on the host lost the docker group on a reboot and was told about --group-add."""
    # arrange
    sock = tmp_path / "docker.sock"
    sock.touch()
    monkeypatch.setenv("DOCKER_HOST", f"unix://{sock}")
    monkeypatch.setattr(docker.os, "access", lambda p, m: False)

    # act
    said = docker._socket_state()

    # assert
    assert "support runner privileges <user>" in said and "RESTART the runner service" in said
    assert "--group-add" in said


def test_socket_state_names_a_writable_socket_with_a_dead_daemon(monkeypatch, tmp_path):
    # arrange: socket present and writable, so only the daemon side remains
    sock = tmp_path / "docker.sock"
    sock.touch()
    monkeypatch.setenv("DOCKER_HOST", f"unix://{sock}")

    # act / assert
    assert "daemon did not answer" in docker._socket_state()


def test_sudo_prefix_maps_root_sudo_and_unprivileged(monkeypatch):
    # arrange / act / assert: root needs no prefix
    monkeypatch.setattr(docker.os, "getuid", lambda: 0)
    assert docker._sudo_prefix() == []

    # non-root with working passwordless sudo
    from simplon.kernel.run import Result as R
    monkeypatch.setattr(docker.os, "getuid", lambda: 1000)
    monkeypatch.setattr(docker, "run", lambda argv, **kw: R(rc=0, out="", err=""))
    assert docker._sudo_prefix() == ["sudo", "-n"]

    # non-root without sudo
    monkeypatch.setattr(docker, "run", lambda argv, **kw: R(rc=1, out="", err=""))
    assert docker._sudo_prefix() is None


def test_bootstrap_installs_the_engine_when_privileged(monkeypatch, tmp_path):
    # arrange: flag on, Linux, root privileges; the engine install materialises the docker binary
    monkeypatch.setenv(docker.DOCKER_BOOTSTRAP_ENV, "1")
    monkeypatch.setattr(docker.platform, "system", lambda: "Linux")
    monkeypatch.setattr(docker, "_sudo_prefix", lambda: [])
    monkeypatch.setattr(docker.log, "die", _boom)
    monkeypatch.setattr(docker, "_fetch_static_cli", lambda dest: _boom("static fetch must not run"))
    monkeypatch.setattr(docker, "_daemon_reachable", lambda: True)

    installed = []
    binary = tmp_path / "docker"

    def fake_install(pfx):
        installed.append(pfx)
        binary.write_text("#!/bin/sh\n")

    monkeypatch.setattr(docker, "_install_engine", fake_install)
    monkeypatch.setattr(docker.shutil, "which",
                        lambda tool: str(binary) if binary.is_file() else None)

    # act
    docker.ensure_docker()

    # assert: engine path taken exactly once, static client never fetched
    assert installed == [[]]


def _serve_engine_script(monkeypatch, body: bytes = b"echo the pinned docker install script\n"):
    """The real download of the engine's install script, answered from memory and pinned to `body`."""
    import hashlib
    import servedbytes
    servedbytes.serve(monkeypatch, body)
    monkeypatch.setattr(docker, "ENGINE_INSTALL_SHA256", hashlib.sha256(body).hexdigest())


def test_the_engine_install_puts_the_invoking_user_in_the_docker_group(monkeypatch):
    # arrange (si#87): a non-root caller with sudo. get.docker.com creates the `docker` group but puts
    # nobody in it, and a long-lived service - a CI runner agent - inherits its groups at START, so the
    # membership has to exist as part of the install rather than on ensure_docker's failure path.
    from simplon.kernel.run import Result as R
    calls = []
    monkeypatch.setattr(docker, "run", lambda argv, **kw: calls.append(argv) or R(rc=0, out="", err=""))
    monkeypatch.setattr(docker, "_invoking_user", lambda: "runner")
    _serve_engine_script(monkeypatch)

    # act
    docker._install_engine(["sudo", "-n"])

    # assert: the group exists and the caller is in it, both under the same privilege the install used
    assert ["sudo", "-n", "groupadd", "-f", "docker"] in calls
    assert ["sudo", "-n", "usermod", "-aG", "docker", "runner"] in calls


def test_a_failed_engine_install_script_is_said_and_the_group_join_still_runs(monkeypatch, capsys):
    # arrange (si#1141): the pinned script runs and fails - no apt mirror, an unsupported distribution, or a
    # step after the packages went in. Its rc used to be dropped, and the run then ended on "no daemon
    # reachable" without saying where it broke. The start and the group join still run: a script that failed
    # late may have left an engine, and its socket's group is the durable half of access (si#87).
    from simplon.kernel.run import Result as R
    calls = []

    def fake_run(argv, **kw):
        calls.append(argv)
        return R(rc=100 if "sh" in argv else 0, out="", err="")

    monkeypatch.setattr(docker, "run", fake_run)
    monkeypatch.setattr(docker, "_invoking_user", lambda: "runner")
    _serve_engine_script(monkeypatch)

    # act
    docker._install_engine(["sudo", "-n"])

    # assert: said with its rc, and the membership is still established
    captured = capsys.readouterr()
    assert "install script failed (rc 100;" in captured.out + captured.err
    assert ["sudo", "-n", "usermod", "-aG", "docker", "runner"] in calls


def test_an_engine_that_installs_but_does_not_start_is_said(monkeypatch, capsys):
    # arrange (si#1141): a host without systemd, as a container is - measured in a debian container
    from simplon.kernel.run import Result as R

    def fake_run(argv, **kw):
        if argv[:1] == ["systemctl"]:
            return R(rc=1, out="", err="System has not been booted with systemd as init system (PID 1).")
        return R(rc=0, out="", err="")

    monkeypatch.setattr(docker, "run", fake_run)
    monkeypatch.setattr(docker, "_invoking_user", lambda: "root")
    _serve_engine_script(monkeypatch)

    # act
    docker._install_engine([])

    # assert
    captured = capsys.readouterr()
    out = captured.out + captured.err
    assert "`systemctl enable --now docker` failed (rc 1)" in out
    assert "not been booted with systemd" in out


def test_the_engine_install_does_not_put_root_in_the_docker_group(monkeypatch):
    # arrange: already root - an empty prefix is what _sudo_prefix returns there. root reaches the socket
    # by being root, so a membership would be noise in a group whose whole purpose is non-root access.
    from simplon.kernel.run import Result as R
    calls = []
    monkeypatch.setattr(docker, "run", lambda argv, **kw: calls.append(argv) or R(rc=0, out="", err=""))
    monkeypatch.setattr(docker, "_invoking_user", lambda: "root")
    _serve_engine_script(monkeypatch)

    # act
    docker._install_engine([])

    # assert
    assert not [c for c in calls if "usermod" in c]


def test_bootstrap_selffixes_socket_access_when_daemon_unreachable_with_privileges(monkeypatch, tmp_path):
    # arrange: CLI present, daemon dead until the socket grant; socket exists but is unwritable
    from simplon.kernel.run import Result as R
    sock = tmp_path / "docker.sock"
    sock.touch()
    monkeypatch.setenv(docker.DOCKER_BOOTSTRAP_ENV, "1")
    monkeypatch.setenv("DOCKER_HOST", f"unix://{sock}")
    monkeypatch.setattr(docker.platform, "system", lambda: "Linux")
    monkeypatch.setattr(docker.shutil, "which", lambda tool: "/usr/bin/docker")
    monkeypatch.setattr(docker, "_sudo_prefix", lambda: ["sudo", "-n"])
    monkeypatch.setattr(docker.log, "die", _boom)
    monkeypatch.setattr(docker.os, "access", lambda p, m: False)

    state = {"granted": False}
    monkeypatch.setattr(docker, "_daemon_reachable", lambda: state["granted"])
    monkeypatch.setattr(docker, "_grant_socket_access",
                        lambda pfx: state.__setitem__("granted", True))
    calls = []
    monkeypatch.setattr(docker, "run", lambda argv, **kw: calls.append(argv) or R(rc=0, out="", err=""))

    # act
    docker.ensure_docker()

    # assert: the service (re)start was attempted and the grant made the daemon reachable
    assert ["sudo", "-n", "systemctl", "enable", "--now", "docker"] in calls
    assert state["granted"] is True


# --- --user for a container that writes into a bind mount (#6, and #2's site build) ---------------------


def test_user_args_hands_the_container_the_calling_uid_and_gid():
    # arrange: a bind mount hands the container the host's inodes, so the uid the image runs as is the uid
    # that owns the output. Measured both ways: an image running as uid 1000 could not create anything in
    # a mount owned by uid 5015237 (#6, allure), and an image running as root left root-owned files the
    # caller could not delete (hugomods/hugo, #2)
    import os

    # act
    args = docker.user_args()

    # assert
    assert args == ["--user", f"{os.getuid()}:{os.getgid()}"]


def test_user_args_is_empty_where_the_host_has_no_uid_concept(monkeypatch):
    # arrange: Windows - the mount carries no ownership to get wrong, and `--user` would be nonsense
    monkeypatch.delattr(docker.os, "getuid", raising=False)

    # act / assert
    assert docker.user_args() == []


# --- the stored docker credential, asked before a push (si#200) -----------------------------------------


def _config(path, body):
    """A `~/.docker/config.json` at `path`, as the docker CLI writes one."""
    import json
    path.mkdir(parents=True, exist_ok=True)
    (path / "config.json").write_text(json.dumps(body), encoding="utf-8")
    return path


def test_a_host_with_an_entry_in_the_docker_config_counts_as_logged_in(tmp_path, monkeypatch):
    # arrange: what `docker login registry.example.com` leaves behind
    monkeypatch.setenv("DOCKER_CONFIG", str(_config(tmp_path / "cfg",
                                                    {"auths": {"registry.example.com": {"auth": "eA=="}}})))

    # act / assert
    assert docker.has_stored_login("registry.example.com") is True


def test_a_host_the_config_says_nothing_about_is_not_logged_in(tmp_path, monkeypatch):
    # arrange
    monkeypatch.setenv("DOCKER_CONFIG", str(_config(tmp_path / "cfg",
                                                    {"auths": {"ghcr.io": {"auth": "eA=="}}})))

    # act / assert
    assert docker.has_stored_login("docker.io") is False


def test_with_no_config_file_at_all_there_is_no_credential(tmp_path, monkeypatch):
    # arrange: a fresh host, or a CI runner that never logged in. The docker CLI reads this one file and
    # nothing else, so there is nowhere else a credential could be hiding
    monkeypatch.setenv("DOCKER_CONFIG", str(tmp_path / "nothing-here"))

    # act / assert
    assert docker.has_stored_login("docker.io") is False


def test_docker_hub_is_found_under_the_index_key_the_cli_writes(tmp_path, monkeypatch):
    # arrange: `docker login` does not store Docker Hub under 'docker.io'. It stores it under docker's own
    # IndexServer constant, and a check that looked for the host name would refuse a host that IS logged in
    monkeypatch.setenv("DOCKER_CONFIG", str(_config(
        tmp_path / "cfg", {"auths": {"https://index.docker.io/v1/": {"auth": "eA=="}}})))

    # act / assert
    assert docker.has_stored_login("docker.io") is True
    assert docker.has_stored_login("index.docker.io") is True


def test_a_credential_helper_for_the_host_counts_as_a_credential(tmp_path, monkeypatch):
    # arrange: the helper holds the secret and the config holds no `auths` entry at all
    monkeypatch.setenv("DOCKER_CONFIG", str(_config(
        tmp_path / "cfg", {"credHelpers": {"docker.io": "osxkeychain"}})))

    # act / assert
    assert docker.has_stored_login("docker.io") is True


def test_a_global_credential_store_is_unknowable_here_so_it_does_not_refuse(tmp_path, monkeypatch):
    # arrange: with a `credsStore` every credential lives in the helper, and the file says nothing about
    # which hosts it holds. Refusing on that would be refusing on a guess, and a guess that stops a working
    # publish is worse than no check
    monkeypatch.setenv("DOCKER_CONFIG", str(_config(tmp_path / "cfg", {"credsStore": "desktop"})))

    # act / assert
    assert docker.has_stored_login("docker.io") is True


def test_a_config_that_cannot_be_read_is_not_read_as_absence(tmp_path, monkeypatch):
    # arrange: broken JSON says nothing about credentials either way
    path = tmp_path / "cfg"
    path.mkdir()
    (path / "config.json").write_text("{not json", encoding="utf-8")
    monkeypatch.setenv("DOCKER_CONFIG", str(path))

    # act / assert
    assert docker.has_stored_login("docker.io") is True


# --- what a container may write into, and what it must OWN (si#319) ------------------------------------

def _tree(tmp_path):
    """A product tree with the two things a containerised run touches: its state and its output."""
    (tmp_path / "build" / "home").mkdir(parents=True)
    (tmp_path / ".gradle" / "daemon").mkdir(parents=True)
    return [tmp_path / "build", tmp_path / ".gradle"]


def test_a_tree_the_caller_owns_is_not_flagged(tmp_path):
    # arrange / act / assert: the ordinary case, and the one that must stay silent
    assert docker.not_owned(_tree(tmp_path)) == []


def test_a_writable_directory_the_caller_does_not_own_is_flagged(tmp_path, monkeypatch):
    """THE MEASURED CASE si#319 is about. `chmod` may only be called by a file's OWNER, so a directory at
    mode 777 owned by somebody else is writable by everyone and chmod-able by nobody else - and gradle
    chmods its daemon registry directory on every run. Measured: as a non-owner, `os.access(W_OK)` is
    True, writing a file succeeds, and `chmod 700` is `PermissionError [Errno 1] Operation not
    permitted`, which is the sentence a consumer's build died on.

    So the question si#78's `_unwritable` asks - can I write here - passes a tree the run then dies in.
    """
    # arrange: everything is writable, and nothing is ours
    tops = _tree(tmp_path)
    monkeypatch.setattr(os, "getuid", lambda: os.stat(tmp_path).st_uid + 1)

    # act
    flagged = docker.not_owned(tops)

    # assert: the tops and what is under them, first one first
    assert flagged and flagged[0] == tops[0]
    assert (tmp_path / "build" / "home") in flagged


def _foreign_target(tmp_path):
    """A file the caller does NOT own, outside the tree: chowned away when the suite runs as root, and
    `/dev/null` (root's, on every unix host) when it does not. A venv's `bin/python` is exactly such a
    link: the caller's own, pointing at the host interpreter, which root owns (si#1068)."""
    if os.geteuid() == 0:
        target = tmp_path / "interp" / "python3"
        target.parent.mkdir()
        target.touch()
        os.chown(target, 4242, 4242)
        return target
    return Path(os.devnull)


def test_a_link_the_caller_owns_is_not_flagged_for_its_target(tmp_path):
    """si#1068, measured on a GitHub runner (uid 1001): `test:suite` over directories builds `build/venvs/unit/<req>/` on
    the host, its `bin/python` links to the root-owned interpreter, and every containerised gate after it
    refused with "not owned by uid 1001 - first: build/venvs/unit/.../bin/python". The link is the
    caller's; only its target is root's, and the target is not under the tree and not ours to remove."""
    # arrange
    tops = _tree(tmp_path)
    link = tmp_path / "build" / "venvs" / "unit" / "bin" / "python"
    link.parent.mkdir(parents=True)
    link.symlink_to(_foreign_target(tmp_path))
    assert link.lstat().st_uid == os.getuid() != link.stat().st_uid   # the case, not a lookalike

    # act / assert
    assert docker.not_owned(tops) == []


def test_a_top_that_is_a_link_is_judged_by_where_it_points(tmp_path):
    """The other side of si#1068: a TOP is a bind source, and docker resolves a linked bind source, so
    what the container writes into is the target. `build` as the caller's link to somebody else's
    directory is that somebody's tree, and asking the link alone called it the caller's."""
    if os.geteuid() != 0:
        pytest.skip("needs a directory owned by another uid, which only root can make")
    # arrange
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    os.chown(elsewhere, 4242, 4242)
    top = tmp_path / "build"
    top.symlink_to(elsewhere, target_is_directory=True)
    assert top.lstat().st_uid == os.getuid() != top.stat().st_uid   # the case, not a lookalike

    # act / assert
    assert docker.not_owned([top]) == [top]


def test_a_link_somebody_else_owns_is_flagged_even_when_it_dangles(tmp_path, monkeypatch):
    """The other half of asking the link rather than its target: a link left by somebody else is theirs
    whatever it points at, and one pointing nowhere is no reason to stop looking (`stat` raised on it,
    and the old walk passed it over as "could not look")."""
    # arrange: nothing is ours, and the link points nowhere
    tops = _tree(tmp_path)
    link = tmp_path / "build" / "home" / "dangling"
    link.symlink_to(tmp_path / "nowhere")
    monkeypatch.setattr(os, "getuid", lambda: os.lstat(tmp_path).st_uid + 1)

    # act / assert
    assert link in docker.not_owned(tops)


def test_a_path_that_is_not_there_is_not_a_finding(tmp_path):
    # arrange / act / assert: a first run has no state yet, and that is not a fault
    assert docker.not_owned([tmp_path / "build", tmp_path / "nothing-here"]) == []


def test_a_host_with_no_uid_concept_has_nothing_to_flag(tmp_path, monkeypatch):
    # arrange: Windows - the mount carries no ownership to get wrong, which is the same reason
    # `user_args` hands over nothing there
    _tree(tmp_path)
    monkeypatch.delattr(os, "getuid", raising=False)

    # act / assert
    assert docker.not_owned([tmp_path / "build"]) == []


# --- si#409: a container the kernel started is stopped when the run is abandoned ----------------------

def _recording_run(raises=None):
    """A stand-in for `docker.run` that records every argv and raises `raises` on the `docker run` line."""
    from simplon.kernel.run import Result
    seen: list[list[str]] = []

    def fake(argv, **kw):
        seen.append(list(argv))
        if raises is not None and argv[:2] == ["docker", "run"]:
            raise raises
        return Result(rc=7, out="", err="")
    return fake, seen


def test_a_finished_run_keeps_its_rc_and_removes_nothing(monkeypatch):
    # arrange
    fake, seen = _recording_run()
    monkeypatch.setattr(docker, "run", fake)
    monkeypatch.setattr(docker, "_daemon_reachable", lambda: True)

    # act
    result = docker.run_container(["docker", "run", "--name", "c1", "img"], "c1")

    # assert: the client's own rc, and no `docker rm` for a container `--rm` already took away
    assert result.rc == 7
    assert seen == [["docker", "run", "--name", "c1", "img"]]


def test_a_green_run_never_probes_the_daemon(monkeypatch):
    # arrange: the probe is for a red rc only; a green run costs no second docker call
    from simplon.kernel.run import Result
    monkeypatch.setattr(docker, "run", lambda argv, **kw: Result(rc=0, out="", err=""))
    monkeypatch.setattr(docker, "_daemon_reachable", lambda: _boom("probed"))

    # act
    result = docker.run_container(["docker", "run", "img"], "c1")

    # assert
    assert result.rc == 0


def test_a_red_run_with_no_daemon_dies_with_the_gates_own_diagnosis(monkeypatch, capsys):
    # arrange (si#625): the client could not reach the daemon, so its rc 1 is not the tool's. The die is
    # `ensure_docker`'s, word for word: the one message that names the socket gap.
    from simplon.kernel.run import Result
    said = "permission denied while trying to connect to the docker API at unix:///var/run/docker.sock\n"
    monkeypatch.setattr(docker, "run", lambda argv, **kw: Result(rc=1, out="", err=said))
    monkeypatch.setattr(docker, "_daemon_reachable", lambda: False)
    monkeypatch.setattr(docker, "_socket_state", lambda: "SOCKET-STATE")
    monkeypatch.setattr(docker.log, "die", _boom)

    # act
    with pytest.raises(SystemExit) as died:
        docker.run_container(["docker", "run", "img"], "c1", capture=True)

    # assert: the gate's message, and what the client said is not swallowed
    assert str(died.value) == docker.unreachable()
    assert "no daemon is reachable (socket: SOCKET-STATE)" in str(died.value)
    assert said in capsys.readouterr().err


def test_a_red_run_with_a_reachable_daemon_is_the_tools_rc(monkeypatch):
    # arrange: the daemon answers, so the container ran and rc 1 is the tool's own
    from simplon.kernel.run import Result
    monkeypatch.setattr(docker, "run", lambda argv, **kw: Result(rc=1, out="{}", err=""))
    monkeypatch.setattr(docker, "_daemon_reachable", lambda: True)

    # act
    result = docker.run_container(["docker", "run", "img"], "c1", capture=True)

    # assert
    assert (result.rc, result.out) == (1, "{}")


@pytest.mark.skipif(docker.shutil.which("docker") is None, reason="no docker client on PATH")
def test_the_real_client_against_a_missing_socket_is_not_a_tool_exit(monkeypatch, tmp_path, capsys):
    """Measured on docker 29.9.3 (si#625): a client that cannot reach the daemon exits 1, not 125 - 125 is
    what it says when the daemon answers with an error - so the rc alone cannot tell it from a tool's 1. A
    STAGED failure against the real client: the socket does not exist, nothing else is faked."""
    # arrange
    monkeypatch.setenv("DOCKER_HOST", f"unix://{tmp_path / 'no.sock'}")

    # act
    with pytest.raises(SystemExit) as died:
        docker.run_container(["docker", "run", "--rm", "alpine:3.20", "true"], "c1", capture=True)

    # assert
    err = capsys.readouterr().err
    assert died.value.code == 1
    assert f"no daemon is reachable (socket: {tmp_path / 'no.sock'} NOT MOUNTED)" in err


@pytest.mark.parametrize("abandoned", [KeyboardInterrupt(), RuntimeError("the pane went away")],
                         ids=["KeyboardInterrupt", "any exception"])
def test_an_abandoned_run_removes_its_container_by_name_and_reraises(monkeypatch, abandoned):
    # arrange
    fake, seen = _recording_run(raises=abandoned)
    monkeypatch.setattr(docker, "run", fake)

    # act
    with pytest.raises(type(abandoned)):
        docker.run_container(["docker", "run", "--name", "c1", "img"], "c1")

    # assert: the container the kernel named is the one it removes, and the interruption still arrives
    assert seen[-1] == ["docker", "rm", "-f", "c1"]


def test_the_sigterm_handler_is_the_runs_alone(monkeypatch):
    # arrange: the handler that turns SIGTERM into an unwind must not outlive the one run it guards
    import signal
    fake, _ = _recording_run()
    monkeypatch.setattr(docker, "run", fake)
    monkeypatch.setattr(docker, "_daemon_reachable", lambda: True)
    before = signal.getsignal(signal.SIGTERM)

    # act
    docker.run_container(["docker", "run", "img"], "c1")

    # assert
    assert signal.getsignal(signal.SIGTERM) == before


# --- the socket the active context names (si#564) -----------------------------------------------------

from dockerstub import context_script, docker_on_path  # noqa: E402
from simplon.kernel.run import Result as R  # noqa: E402


def _context(monkeypatch, tmp_path, name: str, endpoint: str) -> None:
    monkeypatch.delenv("DOCKER_HOST", raising=False)
    monkeypatch.delenv("DOCKER_CONTEXT", raising=False)
    monkeypatch.setenv("PATH", str(docker_on_path(tmp_path, context_script(name, endpoint))))


def test_socket_state_names_the_socket_the_context_names(monkeypatch, tmp_path):
    # arrange: a rootless daemon's socket, named only by the context, absent
    _context(monkeypatch, tmp_path, "rootless", f"unix://{tmp_path}/docker.sock")

    # act
    said = docker._socket_state()

    # assert
    assert f"{tmp_path}/docker.sock" in said and "NOT MOUNTED" in said


def test_a_socket_named_only_by_the_context_is_never_chmodded(monkeypatch, tmp_path):
    # arrange: the context names a socket under a user's own directory; it exists and is not writable
    sock = tmp_path / "docker.sock"
    sock.touch()
    _context(monkeypatch, tmp_path, "rootless", f"unix://{sock}")
    calls: list[list[str]] = []
    monkeypatch.setattr(docker, "run", lambda argv, **kw: calls.append(argv) or R(rc=0, out="", err=""))
    monkeypatch.setattr(docker, "_join_docker_group", lambda pfx: None)
    warned: list[str] = []
    monkeypatch.setattr(docker.log, "warn", warned.append)

    # act
    docker._grant_socket_access(["sudo", "-n"])

    # assert: nothing touched that path, and the run says why
    assert not [argv for argv in calls if str(sock) in argv]
    assert any(str(sock) in w for w in warned)


def test_the_system_socket_and_an_explicit_docker_host_are_still_chmodded(monkeypatch, tmp_path):
    # arrange / act / assert: the default context names the system socket
    _context(monkeypatch, tmp_path, "default", "unix:///var/run/docker.sock")
    assert docker._chmod_target() == docker.Path("/var/run/docker.sock")
    # an operator-set DOCKER_HOST is chmod'ed as before
    monkeypatch.setenv("DOCKER_HOST", f"unix://{tmp_path}/explicit.sock")
    assert docker._chmod_target() == docker.Path(f"{tmp_path}/explicit.sock")
    # a non-unix one has nothing to chmod
    monkeypatch.setenv("DOCKER_HOST", "tcp://h:2375")
    assert docker._chmod_target() is None


def test_socket_state_names_a_non_unix_context_not_an_empty_docker_host(monkeypatch, tmp_path):
    """Final review of si#564: with DOCKER_HOST unset and an ssh:// context, the die blamed `DOCKER_HOST=`."""
    _context(monkeypatch, tmp_path, "remote", "ssh://u@h")

    said = docker._socket_state()

    assert "ssh://u@h" in said and "DOCKER_HOST=" not in said


def test_the_system_socket_under_another_spelling_is_still_granted(monkeypatch, tmp_path):
    """Final review of si#564: a context naming the system socket through a symlinked directory (/var/run
    -> /run on most Linux hosts) is the same socket, and a rootful host must not lose its grant."""
    # arrange: <tmp>/var/run is a link to <tmp>/run, the socket lives in <tmp>/run
    (tmp_path / "run").mkdir()
    (tmp_path / "var").mkdir()
    (tmp_path / "var" / "run").symlink_to(tmp_path / "run")
    (tmp_path / "run" / "docker.sock").touch()
    _context(monkeypatch, tmp_path, "default", f"unix://{tmp_path}/run/docker.sock")
    monkeypatch.setattr(docker.host_mod, "DEFAULT_SOCKET", f"{tmp_path}/var/run/docker.sock")
    calls: list[list[str]] = []
    monkeypatch.setattr(docker, "run", lambda argv, **kw: calls.append(argv) or R(rc=0, out="", err=""))
    monkeypatch.setattr(docker, "_join_docker_group", lambda pfx: calls.append(["join"]))

    # act
    docker._grant_socket_access(["sudo", "-n"])

    # assert
    assert ["join"] in calls and any(argv[2:3] == ["setfacl"] for argv in calls)


# --- si#653: a timeout is a Result, so the removal it needs is asked for by name ----------------------

def test_a_removal_that_times_out_says_so(monkeypatch, capsys):
    # arrange
    from simplon.kernel.run import Result
    monkeypatch.setattr(docker, "run", lambda argv, **kw: Result(rc=-9, out="", err="", timed_out=True))

    # act
    docker.remove("c1")

    # assert: a warning naming the container, not silence
    out = capsys.readouterr().out
    assert "could not remove container c1" in out and "no answer within" in out


def _timed_out_run_and_a_removal(monkeypatch, removal):
    """`run_container` past its limit, with `docker rm -f` answering `removal`; the argvs run, in order."""
    from simplon.kernel.run import Result
    calls = []

    def run(argv, **kw):
        calls.append(argv)
        if argv[:2] == ["docker", "rm"]:
            return removal
        return Result(rc=-9, out="", err="", timed_out=True)

    monkeypatch.setattr(docker, "run", run)
    return calls


def test_a_container_past_its_limit_that_cannot_be_removed_is_named_for_removal_by_hand(monkeypatch, capsys):
    # si#976: the run cannot claim a removal it did not get; the container is named, with the command
    # arrange
    from simplon.kernel.run import Result
    _timed_out_run_and_a_removal(monkeypatch, Result(rc=1, out="", err="Error response from daemon: busy\n"))

    # act
    result = docker.run_container(["docker", "run", "img"], "simplon-p-abc", timeout=3)

    # assert
    said = capsys.readouterr()
    assert result.timed_out
    assert "simplon-p-abc" in said.err and "`docker rm -f simplon-p-abc`" in said.err
    assert "busy" in said.out + said.err


def test_a_container_past_its_limit_is_removed_by_name_and_nothing_more_is_said(monkeypatch, capsys):
    # arrange
    from simplon.kernel.run import Result
    calls = _timed_out_run_and_a_removal(monkeypatch, Result(rc=0, out="simplon-p-abc\n", err=""))

    # act
    result = docker.run_container(["docker", "run", "img"], "simplon-p-abc", timeout=3)

    # assert: removed by name, the daemon not asked (the killed client's rc is not one to diagnose)
    said = capsys.readouterr()
    assert result.timed_out and calls[-1] == ["docker", "rm", "-f", "simplon-p-abc"]
    assert said.err == ""


# --- the pinned downloads (si#668) -------------------------------------------------------------------

def test_every_static_cli_arch_has_a_pinned_sha256():
    assert len(docker.static_cli_sha256("x86_64")) == 64
    assert len(docker.static_cli_sha256("aarch64")) == 64


def test_a_tampered_static_cli_bundle_is_refused_and_writes_no_client(monkeypatch, tmp_path):
    # arrange: the real download, serving bytes that are not the pinned bundle
    import servedbytes
    asked = servedbytes.serve(monkeypatch, b"not the docker bundle")
    monkeypatch.setattr(docker.platform, "machine", lambda: "x86_64")
    monkeypatch.setattr(docker.log, "die", _boom)
    dest = tmp_path / "bin" / "docker"

    # act
    with pytest.raises(SystemExit) as refused:
        docker._fetch_static_cli(dest)

    # assert
    said = str(refused.value)
    assert asked == [docker.static_cli_url("x86_64")] and asked[0] in said
    assert docker.static_cli_sha256("x86_64") in said
    assert list(dest.parent.iterdir()) == []


def test_a_tampered_engine_install_script_is_refused_and_never_run(monkeypatch):
    # arrange: get.docker.com used to be piped into sh unchecked; now the pinned script is fetched and
    # checked first, and a body that is not it runs nothing
    import servedbytes
    from simplon.kernel.run import Result as R
    asked = servedbytes.serve(monkeypatch, b"echo not the docker install script\n")
    calls = []
    monkeypatch.setattr(docker, "run", lambda argv, **kw: calls.append(argv) or R(rc=0, out="", err=""))
    monkeypatch.setattr(docker.log, "die", _boom)

    # act
    with pytest.raises(SystemExit) as refused:
        docker._install_engine(["sudo", "-n"])

    # assert
    assert asked == [docker.ENGINE_INSTALL_URL]
    assert docker.ENGINE_INSTALL_SHA256 in str(refused.value)
    assert calls == []


# --- a refused pull says what to do (si#1130) ---------------------------------------------------------------

#: docker 29's own words, measured 2026-12-12 against the private ghcr.io/marcozwyssig/firn:v0.20.0, rc 125.
_ANONYMOUS = ("Unable to find image 'ghcr.io/marcozwyssig/firn:v0.20.0' locally\n"
              "docker: Error response from daemon: error from registry: unauthorized\nunauthorized\n\n"
              "Run 'docker run --help' for more information\n")
_STALE = ("Unable to find image 'ghcr.io/marcozwyssig/firn:v0.20.0' locally\n"
          "docker: Error response from daemon: error from registry: denied\n\n"
          "Run 'docker run --help' for more information\n")


@pytest.mark.parametrize("err, word", [(_ANONYMOUS, "unauthorized"), (_STALE, "denied")])
def test_a_refused_ghcr_pull_names_the_image_and_every_way_out(err, word):
    said = docker.refused_pull(err)

    assert said.startswith(f"ghcr.io refused the pull of ghcr.io/marcozwyssig/firn:v0.20.0 ({word})")
    assert "every command that does not run it still works here, and a maintainer runs this one" in said
    assert "Manage Actions access" in said and "`packages: read`" in said
    assert "`docker logout ghcr.io`" in said and "read:packages" in said


def test_a_refused_pull_elsewhere_names_that_hosts_login():
    err = _ANONYMOUS.replace("ghcr.io/marcozwyssig/firn", "registry.example.com/o/app")
    assert docker.refused_pull(err) == ("registry.example.com refused the pull of registry.example.com/o/app:v0.20.0 "
                                        "(unauthorized): log in to it first, `docker login registry.example.com`")


@pytest.mark.parametrize("err", ["", "docker: Error response from daemon: error from registry: unauthorized\n",
                                 "Unable to find image 'alpine:3.20' locally\nmanifest unknown\n"])
def test_anything_else_is_no_refused_pull(err):
    assert docker.refused_pull(err) == ""


def test_run_container_says_the_way_out_of_a_refused_pull_and_keeps_the_rc(monkeypatch, capsys):
    from simplon.kernel.run import Result
    monkeypatch.setattr(docker, "run", lambda argv, **kw: Result(rc=125, out="", err=_ANONYMOUS))
    monkeypatch.setattr(docker, "_daemon_reachable", lambda: True)

    result = docker.run_container(["docker", "run", "img"], "c1", capture=True)

    assert (result.rc, result.err) == (125, _ANONYMOUS)
    assert "ghcr.io refused the pull of ghcr.io/marcozwyssig/firn:v0.20.0" in capsys.readouterr().err


from simplon.kernel.run import Result  # noqa: E402

#: `docker manifest inspect`'s own words, measured 2026-12-12 with docker 29.10.2, rc 1 each (review round 3).
_FIRN = "ghcr.io/marcozwyssig/firn:v0.20.0"
_MANIFEST_UNAUTHORIZED = f'Get "https://ghcr.io/v2/marcozwyssig/firn/manifests/v0.20.0": unauthorized\n'
_MANIFEST_DENIED = f'Get "https://ghcr.io/v2/marcozwyssig/firn/manifests/v0.20.0": denied: denied\n'
_MANIFEST_MISSING = f"no such manifest: {_FIRN}\n"


def _streamed(monkeypatch, *, local: bool = False, manifest: Result | None = None, rc: int = 125) -> list[list[str]]:
    """A `docker` whose run streamed (err empty) and ended `rc`; inspect says whether the image is here, and the
    registry's manifest answers `manifest` (refused anonymously by default)."""
    asked: list[list[str]] = []

    def answer(argv, **kw):
        asked.append(argv)
        if argv[1] == "run":
            return Result(rc=rc, out="", err="")
        if argv[1:3] == ["image", "inspect"]:
            return Result(rc=0 if local else 1, out="", err="")
        if argv[1:3] == ["manifest", "inspect"]:
            return manifest or Result(rc=1, out="", err=_MANIFEST_UNAUTHORIZED)
        raise AssertionError(f"not asked for: {argv}")

    monkeypatch.setattr(docker, "run", answer)
    monkeypatch.setattr(docker, "_daemon_reachable", lambda: True)
    # si#1135: the client config `missing_helper` reads is the test's, never this machine's
    monkeypatch.setenv("DOCKER_CONFIG", str(Path(__file__).parent / "no-such-docker-config"))
    return asked


@pytest.mark.parametrize("capture", [True, False])
def test_a_refused_pull_is_said_in_both_capture_modes(monkeypatch, capsys, capture):
    """F1: with `capture=False` docker's words went to the terminal and `err` was empty, so the hint never fired on the
    five streamed callers. The streamed run now asks the registry for the manifest, captured, and reads that."""
    if capture:
        monkeypatch.setattr(docker, "run", lambda argv, **kw: Result(rc=125, out="", err=_ANONYMOUS))
        monkeypatch.setattr(docker, "_daemon_reachable", lambda: True)
    else:
        _streamed(monkeypatch)

    result = docker.run_container(["docker", "run", "--rm", "--name", "c1", "-e", "A=1", _FIRN, "validate"], "c1",
                                  capture=capture)

    assert result.rc == 125
    assert f"ghcr.io refused the pull of {_FIRN} (unauthorized)" in capsys.readouterr().err


@pytest.mark.parametrize("err, word", [(_MANIFEST_UNAUTHORIZED, "unauthorized"), (_MANIFEST_DENIED, "denied")])
def test_the_manifest_probes_refusal_words_are_read(err, word):
    assert docker.refused_pull(err, _FIRN).startswith(f"ghcr.io refused the pull of {_FIRN} ({word})")


@pytest.mark.parametrize("manifest", [Result(rc=1, out="", err=_MANIFEST_MISSING), Result(rc=0, out="{}", err=""),
                                      Result(rc=1, out="", err='Get "https://ghcr.io/v2/": dial tcp: i/o timeout\n')])
def test_a_125_that_is_no_auth_refusal_pulls_no_layer_and_says_nothing(monkeypatch, capsys, manifest):
    """Review round 3: a pull that died of a full disk or the network is a 125 with the image not here too. The probe
    asks for the manifest only - never `docker pull`, which `_streamed` refuses - and stays silent unless refused."""
    asked = _streamed(monkeypatch, manifest=manifest)

    docker.run_container(["docker", "run", "--rm", _FIRN], "c1")

    assert [a[1:3] for a in asked] == [["run", "--rm"], ["image", "inspect"], ["manifest", "inspect"]]
    assert "refused the pull" not in capsys.readouterr().err


def test_a_streamed_run_whose_image_is_here_asks_no_registry(monkeypatch, capsys):
    asked = _streamed(monkeypatch, local=True)

    docker.run_container(["docker", "run", "--rm", _FIRN], "c1")

    assert [a[1:3] for a in asked] == [["run", "--rm"], ["image", "inspect"]]
    assert "refused the pull" not in capsys.readouterr().err


@pytest.mark.parametrize("rc", [1, 2, 126])
def test_a_streamed_run_that_is_not_125_asks_nothing_more(monkeypatch, rc):
    asked = _streamed(monkeypatch, rc=rc)

    docker.run_container(["docker", "run", "--rm", _FIRN], "c1")

    assert len(asked) == 1


def test_the_image_is_read_from_the_line_toolchain_writes(tmp_path):
    from simplon.tasks import toolchain
    cfg = toolchain.declared({"image": _FIRN, "argv": ["validate"], "workdir": "/w"}, "here")
    line = toolchain.docker_argv(cfg, tmp_path, "prod", "i1", ["-x"], network="none", name="c1", passes=("TOKEN",),
                                 entrypoint="/firn", home="/h")

    assert docker._run_image(line) == _FIRN


@pytest.mark.parametrize("line, image", [(["docker", "run", "--rm", "-it", "--network=none", "img:1", "-v", "x"], "img:1"),
                                         (["docker", "run", "--", "img:2"], "img:2"),
                                         (["docker", "pull", "img:3"], ""),
                                         (["docker", "run", "--rm"], "")])
def test_the_image_of_a_run_line(line, image):
    assert docker._run_image(line) == image


@pytest.mark.parametrize("config", [{"credHelpers": {"GHCR.io": "simplon-ghcr"}, "credsStore": "desktop"},
                                    {"credsStore": "simplon-ghcr"}])
def test_a_credential_helper_off_path_is_named_instead_of_the_packages_access(monkeypatch, capsys, tmp_path, config):
    """si#1135 (round-3 review, item 2): with the helper dropped from PATH, `docker pull` says `executable file not
    found` and `docker manifest inspect` falls back to anonymous, `unauthorized`: the hint named the package's
    Actions access. The helper the config names for the host (`credHelpers`, else `credsStore`) is named instead,
    and the registry is not asked."""
    import json
    asked = _streamed(monkeypatch)
    (tmp_path / "config.json").write_text(json.dumps(config), encoding="utf-8")
    monkeypatch.setenv("DOCKER_CONFIG", str(tmp_path))
    monkeypatch.setenv("PATH", str(tmp_path / "bin"))

    docker.run_container(["docker", "run", "--rm", _FIRN], "c1")

    said = capsys.readouterr().err
    assert "`docker-credential-simplon-ghcr`, which is not on this step's PATH" in said
    assert str(tmp_path / "config.json") in said and "Manage Actions access" not in said
    assert [a[1:3] for a in asked] == [["run", "--rm"], ["image", "inspect"]]


def test_a_credential_helper_on_path_leaves_the_registrys_answer_standing(monkeypatch, capsys, tmp_path):
    import json
    _streamed(monkeypatch)
    (tmp_path / "config.json").write_text(json.dumps({"credHelpers": {"ghcr.io": "simplon-ghcr"}}), encoding="utf-8")
    (tmp_path / "bin").mkdir()
    (tmp_path / "bin" / "docker-credential-simplon-ghcr").write_text("#!/bin/sh\n", encoding="utf-8")
    (tmp_path / "bin" / "docker-credential-simplon-ghcr").chmod(0o755)
    monkeypatch.setenv("DOCKER_CONFIG", str(tmp_path))
    monkeypatch.setenv("PATH", str(tmp_path / "bin"))

    docker.run_container(["docker", "run", "--rm", _FIRN], "c1")

    assert f"ghcr.io refused the pull of {_FIRN} (unauthorized)" in capsys.readouterr().err


def test_the_refused_pull_hint_says_where_the_login_exists():
    """si#1135: the hint said the login was in ci.yml, gate and cadence files on the venv route only."""
    said = docker.refused_pull(_ANONYMOUS)
    assert "release.yml and pages.yml pull" in said and "container route" in said and "venv route" not in said
    assert "the batch launcher's (Windows) mounts nothing" in said
