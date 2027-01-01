"""si#900: the firn runtime of `support install` is chosen by flag, remembered per host, and defaulted from the
release only when nothing was said before. AAA; the name states the behaviour under test."""
import os
import json
import re
import subprocess
import shlex
from types import SimpleNamespace

import pytest

from simplon.adapters import firnrelease, hostinstall, tools
from simplon.adapters.hostinstall import State
from simplon.kernel import limits
from simplon.kernel.run import Result
from simplon.tasks import firnaggregate, firneditor
from simplon.tasks.firneditor import Choice

TAG = "v0.19.0"
HOST_BINARY = f"firn-{TAG}-linux-amd64"


def _never():
    raise AssertionError("the release must not be read")


def _unreadable():
    raise firnrelease.ReleaseUnreadable("no release")


def _no_token():
    raise firnrelease.NoToken("no token")


def _release_with(*names):
    return firnrelease.Release(TAG, {name: SimpleNamespace(name=name) for name in names})


@pytest.fixture
def env(tmp_path):
    return {"XDG_CONFIG_HOME": str(tmp_path)}


@pytest.fixture(autouse=True)
def pinned_host(monkeypatch):
    monkeypatch.setattr(firnrelease, "host_binary_name", lambda tag, system=None, machine=None: f"firn-{tag}-linux-amd64")


def test_runtime_file_honours_xdg(tmp_path):
    assert firneditor.runtime_file({"XDG_CONFIG_HOME": str(tmp_path)}) == tmp_path / "simplon" / "firn-runtime"


def test_runtime_file_falls_back_to_home_config(tmp_path):
    assert firneditor.runtime_file({"HOME": str(tmp_path)}) == tmp_path / ".config" / "simplon" / "firn-runtime"


def test_flag_wins_and_is_stored(env, tmp_path):
    assert firneditor.choose_runtime("docker", _never, env) == firneditor.Choice("docker", "flag")
    assert (tmp_path / "simplon" / "firn-runtime").read_text() == "docker\n"


def test_flag_replaces_a_stored_value(env):
    firneditor.choose_runtime("docker", _never, env)
    firneditor.choose_runtime("local", _never, env)
    assert firneditor.runtime_file(env).read_text() == "local\n"


def _choose(what, flag, env):
    if what == "editor":
        return firneditor.choose_editor(flag, env)
    return firneditor.choose_runtime(flag, _never, env)


@pytest.mark.parametrize("what, kept", [("runtime", "docker"), ("editor", "none")])
def test_a_refused_flag_leaves_the_store_as_it_was(env, tmp_path, what, kept):
    _choose(what, kept, env)
    with pytest.raises(ValueError, match=f"unknown firn {what} 'vim'"):
        _choose(what, "vim", env)
    assert (tmp_path / "simplon" / f"firn-{what}").read_text() == f"{kept}\n"


@pytest.mark.parametrize("what, flag", [("runtime", "docker"), ("editor", "none")])
def test_a_store_that_cannot_be_written_is_named_with_the_way_out(tmp_path, what, flag):
    # a file where the config folder should be: it refuses root too, which a read-only mode does not
    (tmp_path / "config").write_text("")
    store = tmp_path / "config" / "simplon" / f"firn-{what}"
    with pytest.raises(ValueError) as refused:
        _choose(what, flag, {"XDG_CONFIG_HOME": str(tmp_path / "config")})
    assert f"--firn-{what} {flag} could not be stored in {store}: " in str(refused.value)
    assert "set XDG_CONFIG_HOME to a folder that can be written" in str(refused.value)


@pytest.mark.parametrize("what", ["runtime", "editor"])
def test_no_home_directory_is_a_refusal_of_either_store(monkeypatch, what):
    def no_home():
        raise RuntimeError("Could not determine home directory.")
    monkeypatch.setattr(firneditor.Path, "home", no_home)
    with pytest.raises(ValueError, match="set XDG_CONFIG_HOME"):
        _choose(what, "", {})


def test_stored_value_is_used_without_reading_the_release(env):
    firneditor.choose_runtime("local", _never, env)
    assert firneditor.choose_runtime("", _never, env) == firneditor.Choice("local", "stored")


def test_default_local_when_the_release_has_this_hosts_binary(env):
    choice = firneditor.choose_runtime("", lambda: _release_with(HOST_BINARY), env)
    assert choice.runtime == "local" and choice.source.startswith("default (")
    assert not firneditor.runtime_file(env).exists()


def test_default_docker_when_no_binary_for_this_host(env):
    choice = firneditor.choose_runtime("", lambda: _release_with("firn-v0.19.0-darwin-arm64"), env)
    assert choice.runtime == "docker" and HOST_BINARY in choice.source
    assert not firneditor.runtime_file(env).exists()


def test_default_docker_when_firn_names_no_binary_for_the_host(env, monkeypatch):
    monkeypatch.setattr(firnrelease, "host_binary_name", lambda tag, system=None, machine=None: None)
    choice = firneditor.choose_runtime("", lambda: _release_with(HOST_BINARY), env)
    assert choice.runtime == "docker" and choice.source.startswith("default (")


def test_unreadable_release_gives_no_default(env):
    with pytest.raises(firnrelease.ReleaseUnreadable):
        firneditor.choose_runtime("", _unreadable, env)
    assert not firneditor.runtime_file(env).exists()


def test_missing_token_gives_no_default(env):
    with pytest.raises(firnrelease.NoToken):
        firneditor.choose_runtime("", _no_token, env)


@pytest.mark.parametrize("text", ["", "\n", "dockers\n", "local\nextra\n", "LOCAL\n", "local"])
def test_a_bad_stored_value_names_the_file(env, text):
    path = firneditor.runtime_file(env)
    path.parent.mkdir(parents=True)
    path.write_text(text)
    with pytest.raises(ValueError, match=re.escape(str(path))):
        firneditor.choose_runtime("", _never, env)


def test_a_bad_flag_names_the_two_values(env):
    with pytest.raises(ValueError, match="local.*docker"):
        firneditor.choose_runtime("podman", _never, env)
    assert not firneditor.runtime_file(env).exists()


def test_a_directory_at_the_runtime_path_is_not_nothing_stored(env):
    path = firneditor.runtime_file(env)
    path.mkdir(parents=True)
    with pytest.raises(ValueError, match=re.escape(str(path))):
        firneditor.choose_runtime("", _never, env)


def test_a_dangling_symlink_at_the_runtime_path_is_not_nothing_stored(env):
    path = firneditor.runtime_file(env)
    path.parent.mkdir(parents=True)
    path.symlink_to(path.parent / "missing")
    with pytest.raises(ValueError, match=re.escape(str(path))):
        firneditor.choose_runtime("", _never, env)


def test_a_file_that_is_not_utf8_names_the_file(env):
    path = firneditor.runtime_file(env)
    path.parent.mkdir(parents=True)
    path.write_bytes(b"\xff\xfe\x00")
    with pytest.raises(ValueError, match=re.escape(str(path))):
        firneditor.choose_runtime("", _never, env)


def test_no_binary_for_this_os_or_arch_says_so_and_that_docker_is_the_default(env, monkeypatch):
    monkeypatch.setattr(firnrelease, "host_binary_name", lambda tag, system=None, machine=None: None)
    choice = firneditor.choose_runtime("", lambda: _release_with(HOST_BINARY), env)
    assert "no firn binary exists for this OS and architecture" in choice.source and "docker" in choice.source


@pytest.fixture
def bin_dir(tmp_path, monkeypatch):
    path = tmp_path / "bin"
    monkeypatch.setattr(tools, "bin_dir", lambda: path)
    return path


IMAGE = f"{firnrelease.FIRN_IMAGE_REPOSITORY}:{TAG}"


def _runtime_gate(choice, tag, release_of, root, image=None):
    """The runtime gate with the image a manifest without a digest names at `tag`."""
    return firneditor.runtime_gate(choice, tag, release_of, root,
                                   image=image or f"{firnrelease.FIRN_IMAGE_REPOSITORY}:{tag}")


def test_docker_script_mounts_the_host_path_quoted(tmp_path):
    root = tmp_path / "my 'odd' tree"
    text = firneditor.docker_script(root, "ghcr.io/marcozwyssig/firn:v0.19.0", 1000, 1000)
    assert text.startswith("#!/bin/sh\n")
    argv = shlex.split(text.splitlines()[-1])
    assert argv[:4] == ["exec", "docker", "run", "-i"]
    assert argv[argv.index("-v") + 1] == f"{root}:{root}" and argv[argv.index("-w") + 1] == str(root)
    assert argv[-2:] == ["ghcr.io/marcozwyssig/firn:v0.19.0", "$@"] and "/workspace" not in text


def test_local_present_at_the_tag_is_nothing_to_do(tmp_path, bin_dir):
    bin_dir.mkdir()
    (bin_dir / HOST_BINARY).write_text("x")
    (bin_dir / HOST_BINARY).chmod(0o755)
    outcome, binary = _runtime_gate(Choice("local", "stored"), TAG, _never, tmp_path)
    assert outcome.state is State.PRESENT and binary == bin_dir / HOST_BINARY


def test_local_file_that_is_not_executable_is_fetched_again(tmp_path, bin_dir, monkeypatch):
    bin_dir.mkdir()
    (bin_dir / HOST_BINARY).write_text("old")
    (bin_dir / HOST_BINARY).chmod(0o644)
    monkeypatch.setattr(firnrelease, "fetch_checked", lambda r, n, dest: dest.write_text("new") or dest)
    outcome, binary = _runtime_gate(Choice("local", "stored"), TAG, lambda: _release_with(HOST_BINARY), tmp_path)
    assert outcome.state is State.INSTALLED and binary.read_text() == "new"


def test_local_downloads_checked_and_executable(tmp_path, bin_dir, monkeypatch):
    calls = []
    release = _release_with(HOST_BINARY)

    def fetch(rel, name, dest):
        calls.append((rel, name, dest))
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text("bin")
        return dest

    monkeypatch.setattr(firnrelease, "fetch_checked", fetch)
    outcome, binary = _runtime_gate(Choice("local", "flag"), TAG, lambda: release, tmp_path)
    assert outcome.state is State.INSTALLED and binary == bin_dir / HOST_BINARY
    assert calls == [(release, HOST_BINARY, binary)] and binary.stat().st_mode & 0o111


def test_local_without_a_binary_for_this_host_fails_naming_it(tmp_path, bin_dir, monkeypatch):
    monkeypatch.setattr(firnrelease, "host_binary_name", lambda tag, system=None, machine=None: None)
    outcome, binary = _runtime_gate(Choice("local", "flag"), TAG, _never, tmp_path)
    assert outcome.state is State.FAILED and "no firn binary" in outcome.detail and binary is None


@pytest.mark.parametrize("exc", [firnrelease.NoToken("t"), firnrelease.ReleaseUnreadable("u"),
                                 firnrelease.AssetMissing("a"), firnrelease.ChecksumMismatch("c")])
def test_local_turns_each_release_exception_into_failed(tmp_path, bin_dir, monkeypatch, exc):
    def boom(*args):
        raise exc

    monkeypatch.setattr(firnrelease, "fetch_checked", boom)
    outcome, binary = _runtime_gate(Choice("local", "flag"), TAG, lambda: _release_with(HOST_BINARY), tmp_path)
    assert outcome.state is State.FAILED and outcome.detail.startswith(str(exc)) and binary is None
    assert not (bin_dir / HOST_BINARY).exists()


def test_local_release_read_failure_is_failed(tmp_path, bin_dir):
    outcome, binary = _runtime_gate(Choice("local", "flag"), TAG, _unreadable, tmp_path)
    assert outcome.state is State.FAILED and outcome.detail == "no release" and binary is None


def test_docker_that_hangs_is_failed_not_absent(tmp_path, bin_dir, monkeypatch):
    def hang(tool, env=None):
        raise hostinstall.NoAnswer("docker --version gave no answer")

    monkeypatch.setattr(hostinstall, "runs", hang)
    outcome, binary = _runtime_gate(Choice("docker", "flag"), TAG, _never, tmp_path)
    assert outcome.state is State.FAILED and "could not ask docker" in outcome.detail and binary is None


class _Docker:
    """A scripted docker: `answers` maps the subcommand (version, image inspect, pull) to a Result."""

    def __init__(self, **answers):
        self.answers = {"version": Result(0, "", ""), "inspect": Result(0, "", ""), "pull": Result(0, "", ""), **answers}
        self.calls = []

    def __call__(self, argv, **kwargs):
        key = {"version": "version", "image": "inspect", "pull": "pull"}[argv[1]]
        self.calls.append((key, argv, kwargs.get("timeout")))
        return self.answers[key]


@pytest.fixture
def docker(monkeypatch):
    fake = _Docker()
    monkeypatch.setattr(hostinstall, "runs", lambda tool, env=None: True)
    monkeypatch.setattr(firneditor, "run", fake)
    return fake


def test_docker_cli_absent_is_failed_naming_the_cli(tmp_path, bin_dir, monkeypatch):
    monkeypatch.setattr(hostinstall, "runs", lambda tool, env=None: False)
    outcome, binary = _runtime_gate(Choice("docker", "flag"), TAG, _never, tmp_path)
    assert outcome.state is State.FAILED and "docker CLI" in outcome.detail and binary is None


def test_docker_daemon_down_is_failed_naming_the_daemon(tmp_path, bin_dir, docker):
    docker.answers["version"] = Result(1, "", "Cannot connect")
    outcome, binary = _runtime_gate(Choice("docker", "flag"), TAG, _never, tmp_path)
    assert outcome.state is State.FAILED and "daemon" in outcome.detail and binary is None
    assert [c[0] for c in docker.calls] == ["version"]


def test_docker_image_missing_is_pulled_with_the_pull_limit(tmp_path, bin_dir, docker):
    docker.answers["inspect"] = Result(1, "", "No such image")
    outcome, binary = _runtime_gate(Choice("docker", "flag"), TAG, _never, tmp_path)
    assert outcome.state is State.INSTALLED and binary is not None
    pulled = [c for c in docker.calls if c[0] == "pull"]
    assert pulled[0][1] == ["docker", "pull", f"{firnrelease.FIRN_IMAGE_REPOSITORY}:{TAG}"]
    assert pulled[0][2] == limits.DOCKER_PULL


def test_docker_pull_refused_is_failed_naming_the_pull(tmp_path, bin_dir, docker):
    docker.answers["inspect"] = Result(1, "", "No such image")
    docker.answers["pull"] = Result(1, "", "denied")
    outcome, binary = _runtime_gate(Choice("docker", "flag"), TAG, _never, tmp_path)
    assert outcome.state is State.FAILED and "pull" in outcome.detail and "denied" in outcome.detail
    assert binary is None and not (bin_dir / "firn-docker").exists()


@pytest.mark.parametrize("hangs", ["version", "inspect", "pull"])
def test_docker_probe_that_hangs_is_could_not_ask(tmp_path, bin_dir, docker, hangs):
    docker.answers["inspect"] = Result(1, "", "No such image")
    docker.answers[hangs] = Result(-9, "", "timed out", timed_out=True)
    outcome, binary = _runtime_gate(Choice("docker", "flag"), TAG, _never, tmp_path)
    assert outcome.state is State.FAILED and "could not ask docker" in outcome.detail and binary is None


def test_docker_root_with_a_colon_is_failed_naming_the_path(tmp_path, bin_dir, docker):
    root = tmp_path / "a:b"
    outcome, binary = _runtime_gate(Choice("docker", "flag"), TAG, _never, root)
    assert outcome.state is State.FAILED and str(root) in outcome.detail and "colon" in outcome.detail
    assert binary is None and docker.calls == []


def test_docker_script_that_is_not_utf8_is_rewritten(tmp_path, bin_dir, docker):
    bin_dir.mkdir()
    (bin_dir / "firn-docker").write_bytes(b"\xff\xfe")
    outcome, path = _runtime_gate(Choice("docker", "flag"), TAG, _never, tmp_path)
    assert outcome.state is State.INSTALLED and path.read_text().startswith("#!/bin/sh\n")


def test_docker_script_path_that_is_a_directory_is_failed_naming_it(tmp_path, bin_dir, docker):
    (bin_dir / "firn-docker").mkdir(parents=True)
    outcome, path = _runtime_gate(Choice("docker", "flag"), TAG, _never, tmp_path)
    assert outcome.state is State.FAILED and str(bin_dir / "firn-docker") in outcome.detail and path is None


def test_docker_rewrites_the_script_when_the_pin_changed(tmp_path, bin_dir, docker):
    first, path = _runtime_gate(Choice("docker", "flag"), TAG, _never, tmp_path)
    again, same = _runtime_gate(Choice("docker", "flag"), TAG, _never, tmp_path)
    moved, _ = _runtime_gate(Choice("docker", "flag"), "v0.20.0", _never, tmp_path)
    assert (first.state, again.state, moved.state) == (State.INSTALLED, State.PRESENT, State.INSTALLED)
    assert path == same == bin_dir / "firn-docker" and path.stat().st_mode & 0o777 == 0o755
    assert "firn:v0.20.0" in path.read_text()


# ---- the extension gate -------------------------------------------------------------------------------

VSIX = f"firn-{TAG}.vsix"


class _Code:
    """A scripted `code`: `listing` answers --list-extensions, `install` answers --install-extension."""

    def __init__(self, listing, install=Result(0, "", "")):
        self.listing, self.install, self.calls = listing, install, []

    def __call__(self, argv, **kw):
        self.calls.append((argv, kw))
        return self.listing if "--list-extensions" in argv else self.install


@pytest.fixture
def code(monkeypatch):
    fake = _Code(Result(0, "ms-python.python@1.0.0\n", ""))
    monkeypatch.setattr(firneditor.shutil, "which", lambda name, path=None: "/usr/bin/code")
    monkeypatch.setattr(firneditor, "run", fake)
    return fake


def _vsix_release():
    return _release_with(VSIX, f"{VSIX}.sha256")


def _fetches(monkeypatch):
    got = []

    def fake(release, name, dest):
        got.append((name, dest))
        dest.write_text("vsix")
        return dest
    monkeypatch.setattr(firnrelease, "fetch_checked", fake)
    return got


def test_no_code_on_path_is_no_route_naming_vs_code_and_the_way_to_say_there_is_none(tmp_path, monkeypatch):
    monkeypatch.setattr(firneditor.shutil, "which", lambda name, path=None: None)
    outcome = firneditor.extension_gate(TAG, _never, tmp_path)
    assert outcome.state is State.NO_ROUTE and hostinstall.rc(outcome) == 1
    assert outcome.detail == ("`code` is not on PATH; install VS Code and its `code` command, or say this "
                              "host has none with --firn-editor none")


def test_installed_at_the_tag_is_present(tmp_path, code):
    code.listing = Result(0, "a.b@1\nzwyssig.firn@0.19.0\n", "")
    outcome = firneditor.extension_gate(TAG, _never, tmp_path)
    assert outcome.state is State.PRESENT and "0.19.0" in outcome.detail
    assert len(code.calls) == 1 and code.calls[0][1]["timeout"] == hostinstall.VERSION_TIMEOUT_S


def test_other_version_installs_the_checked_vsix(tmp_path, code, monkeypatch):
    code.listing = Result(0, "zwyssig.firn@0.18.0\n", "")
    got = _fetches(monkeypatch)
    outcome = firneditor.extension_gate(TAG, _vsix_release, tmp_path)
    assert outcome.state is State.INSTALLED and "0.19.0" in outcome.detail
    assert got == [(VSIX, tmp_path / VSIX)]
    argv, kw = code.calls[-1]
    assert argv[1:] == ["--install-extension", str(tmp_path / VSIX), "--force"]
    assert kw["timeout"] == hostinstall.INSTALL_TIMEOUT_S


def test_not_installed_at_all_installs(tmp_path, code, monkeypatch):
    _fetches(monkeypatch)
    assert firneditor.extension_gate(TAG, _vsix_release, tmp_path).state is State.INSTALLED


def test_a_longer_version_with_the_tag_as_prefix_is_not_the_tag(tmp_path, code, monkeypatch):
    code.listing = Result(0, "zwyssig.firn@0.19.01\nzwyssig.firn-other@0.19.0\n", "")
    _fetches(monkeypatch)
    assert firneditor.extension_gate(TAG, _vsix_release, tmp_path).state is State.INSTALLED


@pytest.mark.parametrize("listing", [Result(1, "", "boom"), Result(-9, "", "slow", timed_out=True),
                                     Result(127, "", "nope", not_started="exec failed")])
def test_unanswering_code_is_could_not_ask_and_installs_nothing(tmp_path, code, listing):
    code.listing = listing
    outcome = firneditor.extension_gate(TAG, _never, tmp_path)
    assert outcome.state is State.FAILED and "could not ask code" in outcome.detail
    assert all("--install-extension" not in c[0] for c in code.calls)


def test_release_without_vsix_names_tag_and_asset(tmp_path, code):
    outcome = firneditor.extension_gate(TAG, lambda: _release_with(), tmp_path)
    assert outcome.state is State.FAILED and VSIX in outcome.detail and TAG in outcome.detail
    assert all("--install-extension" not in c[0] for c in code.calls)


@pytest.mark.parametrize("raising", [_no_token, _unreadable])
def test_unreadable_release_is_failed(tmp_path, code, raising):
    assert firneditor.extension_gate(TAG, raising, tmp_path).state is State.FAILED


def test_failed_install_is_failed_with_codes_words(tmp_path, code, monkeypatch):
    _fetches(monkeypatch)
    code.install = Result(1, "", "bad vsix")
    outcome = firneditor.extension_gate(TAG, _vsix_release, tmp_path)
    assert outcome.state is State.FAILED and "bad vsix" in outcome.detail


def test_install_that_hangs_is_failed_not_installed(tmp_path, code, monkeypatch):
    _fetches(monkeypatch)
    code.install = Result(-9, "", "timed out", timed_out=True)
    outcome = firneditor.extension_gate(TAG, _vsix_release, tmp_path)
    assert outcome.state is State.FAILED and "could not ask code" in outcome.detail


# --- the workspace gate -----------------------------------------------------------------------------------------

BINARY_REL = "build/tools/bin/firn-v0.19.0-linux-amd64"


def _manifest(*cwds):
    """The real shape: {phase: {group: {tasks: {name: {task, with: {image, cwd}}}}}}."""
    commands = {}
    for i, cwd in enumerate(cwds):
        w = {"image": f"ghcr.io/marcozwyssig/firn:{TAG}"}
        if cwd is not None:
            w["cwd"] = cwd
        commands[f"model{i}"] = {"command": "x", "with": w}
    return {"ci": {"build": {"tasks": commands}}}


def _git_init(root):
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)


def _gate(root, binary=None, data=None):
    return firneditor.workspace_gate(root, "p", binary or root / BINARY_REL, data or _manifest("src"))


def _project(root, rel, java=False):
    (root / rel).mkdir(parents=True, exist_ok=True)
    if java:
        (root / rel / "F.java").write_text("class F {}")


def test_folders_come_from_firn_workspace_toml(tmp_path):
    (tmp_path / "b/x").mkdir(parents=True)
    (tmp_path / "a/y").mkdir(parents=True)
    (tmp_path / "firn-workspace.toml").write_text('# c\nprojects = ["b/x", "a/y"]  # c\n')
    assert firneditor.projects(tmp_path, _manifest("src")) == ["b/x", "a/y"]


def test_without_firn_workspace_toml_the_model_cwd_is_the_folder(tmp_path):
    (tmp_path / "src").mkdir()
    assert firneditor.projects(tmp_path, _manifest("src")) == ["src"]
    assert firneditor.projects(tmp_path, _manifest(None)) == ["."]


def test_several_model_commands_give_one_folder_each_deduplicated(tmp_path):
    for d in ("src", "other"):
        (tmp_path / d).mkdir()
    assert firneditor.projects(tmp_path, _manifest("src", "other", "src")) == ["src", "other"]


@pytest.mark.parametrize("text", ["projects = [", "projects = 3", 'projects = ["a", 1]'])
def test_a_broken_firn_workspace_toml_names_the_file(tmp_path, text):
    (tmp_path / "firn-workspace.toml").write_text(text)
    with pytest.raises(ValueError, match="firn-workspace.toml"):
        firneditor.projects(tmp_path, _manifest("src"))


def test_a_listed_folder_that_does_not_exist_is_named(tmp_path):
    (tmp_path / "firn-workspace.toml").write_text('projects = ["src/firn/gone"]\n')
    with pytest.raises(ValueError, match="src/firn/gone"):
        firneditor.projects(tmp_path, _manifest("src"))


@pytest.mark.parametrize(("folders", "names"), [
    (["projects/one/hermes", "projects/two/hermes", "projects/three"], ["one/hermes", "two/hermes", "three"]),
    (["projects/one/hermes", "projects/two/hermes", "editor"], ["one/hermes", "two/hermes", "editor"]),
    (["src", "src/a"], ["src", "src/a"]), ([".", "src/a"], [None, "src/a"]), (["/else/where", "src/a"], ["/else/where", "src/a"]),
    (["../lib/a", "src/a"], ["../lib/a", "src/a"]), (["src"], [None])])
def test_folders_with_the_same_last_part_are_told_apart(folders, names):
    """si#1487: Explorer shows the last part alone where a folder has no name."""
    named = firneditor._named(folders)
    assert [each["path"] for each in named] == folders and [each.get("name") for each in named] == names


def test_workspace_json_carries_mode_and_relative_binary(tmp_path):
    _project(tmp_path, "src")
    _git_init(tmp_path)
    (tmp_path / ".gitignore").write_text("/p.code-workspace\n")
    out = _gate(tmp_path)
    assert out.state is State.INSTALLED, out.detail
    ws = json.loads((tmp_path / "p.code-workspace").read_text())
    assert ws["folders"] == [{"path": "src"}]
    assert ws["settings"] == {"firn.mode": "stdio", "firn.binary": BINARY_REL, "search.exclude": {"build": True}}
    assert _gate(tmp_path).state is State.PRESENT


def test_not_git_ignored_fails_naming_the_line(tmp_path):
    _project(tmp_path, "src")
    _git_init(tmp_path)
    out = _gate(tmp_path)
    assert out.state is State.FAILED
    assert "/p.code-workspace" in out.detail
    assert (tmp_path / "p.code-workspace").is_file()


def test_not_a_git_repository_is_could_not_ask_git(tmp_path):
    _project(tmp_path, "src")
    out = _gate(tmp_path)
    assert out.state is State.FAILED
    assert "could not ask git" in out.detail


# --- si#930: with Java functions the editor runs the aggregate's product binary -----------------------------------

AGGREGATE_PIN = "v0.21.0"
#: The builder floor is `build:editor-binary`'s own, v0.27.1 (`--only`, si#1262), not the firn pin's.
BUILDER = "ghcr.io/marcozwyssig/firn-builder:v0.27.1"


def _aggregate_data(firn=AGGREGATE_PIN, builder=BUILDER):
    commands = {"model": {"command": "build:model", "with": {"image": f"ghcr.io/marcozwyssig/firn:{firn}"}}}
    if builder is not None:
        commands["editor"] = {"command": "build:editor-binary", "with": {"image": builder}}
    return {"ci": {"build": {"tasks": commands}}}


def _java_project(root, rel, name, script=True):
    (root / rel).mkdir(parents=True, exist_ok=True)
    (root / rel / "firn.toml").write_text(f'name = "{name}"\nkernel_templates = ["javamodel"]\n\n'
                                          f'[java]\nregistry = "demo.x{len(name)}.FirnRegistry"\n')
    if script:
        (root / rel / "build.gradle.kts").write_text("plugins { java }\n")


def _aggregate_tree(root, *, built=True, arguments=True, listed='"src/a", "src/b", "editor"'):
    _java_project(root, "src/a", "a")
    (root / "src/b").mkdir(parents=True)
    (root / "src/b/firn.toml").write_text('name = "b"\n')
    (root / "firn-workspace.toml").write_text(f"projects = [{listed}]\n")
    (root / "editor").mkdir()
    for name in firnaggregate.FILES:
        (root / "editor" / name).write_text("x\n")
    if built:
        (root / firnaggregate.BINARY).parent.mkdir(parents=True)
        (root / firnaggregate.BINARY).write_text("binary")
        if arguments:
            (root / firnaggregate.ARGUMENTS).write_text("lsp\n")
    _git_init(root)
    (root / ".gitignore").write_text("/p.code-workspace\n")


def _aggregate(root, data=None):
    data = data or _aggregate_data()
    folders, workspace = firneditor.listed(root, firneditor._model_folders(data))
    found = firnaggregate.members(root, folders)
    return firneditor.aggregate_gate(root, "p", data, "p.yaml", AGGREGATE_PIN, folders, workspace, found)


def test_the_workspace_names_the_aggregates_binary_and_argument_file(tmp_path):
    _aggregate_tree(tmp_path)
    out = _aggregate(tmp_path)
    assert out.state is State.INSTALLED, out.detail
    ws = json.loads((tmp_path / "p.code-workspace").read_text())
    assert ws["folders"] == [{"path": "src/a", "name": "a"}, {"path": "src/b", "name": "b"},
                             {"path": "editor", "name": "editor"}]  # residual 6: visible
    assert ws["settings"] == {"firn.mode": "stdio", "firn.binary": "editor/build/firn/firn",
                              "firn.argumentFile": "editor/build/firn/lsp.args", "search.exclude": {"build": True}}
    assert "over 1 project(s) with Java functions" in out.detail
    assert _aggregate(tmp_path).state is State.PRESENT


def test_a_binary_not_built_is_failed_naming_the_build_and_the_settings_are_written(tmp_path):
    _aggregate_tree(tmp_path, built=False)
    out = _aggregate(tmp_path)
    assert out.state is State.FAILED
    assert "not built yet" in out.detail and "`./p.sh build editor`" in out.detail, out.detail
    assert json.loads((tmp_path / "p.code-workspace").read_text())["settings"]["firn.binary"] == firnaggregate.BINARY


def test_a_binary_not_built_and_no_build_placed_says_how_to_place_one(tmp_path):
    _aggregate_tree(tmp_path, built=False)
    out = _aggregate(tmp_path, _aggregate_data(builder=None))
    assert out.state is State.FAILED
    assert "no command places build:editor-binary" in out.detail and "support toolchain firn-binary" in out.detail


def test_a_binary_without_its_argument_file_is_failed(tmp_path):
    _aggregate_tree(tmp_path, arguments=False)
    out = _aggregate(tmp_path)
    assert out.state is State.FAILED and "lsp.args is not" in out.detail, out.detail


@pytest.mark.parametrize("firn, builder, said", [
    ("v0.20.0", BUILDER, "firn v0.20.0 (in build model) is older than v0.21.0"),
    (AGGREGATE_PIN, "ghcr.io/marcozwyssig/firn-builder:v0.20.0", "firn-builder:v0.20.0 (in build editor) is older"),
    (AGGREGATE_PIN, "ghcr.io/marcozwyssig/firn-builder:v0.25.0",
     "firn-builder:v0.25.0 (in build editor) is older than firn v0.27.1"),
    (AGGREGATE_PIN, "ghcr.io/marcozwyssig/firn-builder:latest", "cannot tell whether"),
    (AGGREGATE_PIN, "ghcr.io/other/builder:v0.21.0", "cannot tell whether"),
])
def test_a_pin_older_than_the_aggregate_behaviour_or_unreadable_is_failed(tmp_path, firn, builder, said):
    _aggregate_tree(tmp_path)
    data = _aggregate_data(firn=firn, builder=builder)
    folders, workspace = firneditor.listed(tmp_path, firneditor._model_folders(data))
    out = firneditor.aggregate_gate(tmp_path, "p", data, "p.yaml", firn, folders, workspace,
                                    firnaggregate.members(tmp_path, folders))
    assert out.state is State.FAILED and said in out.detail, out.detail
    assert not (tmp_path / "p.code-workspace").exists()


def test_a_newer_builder_than_the_firn_pin_is_fine(tmp_path):
    _aggregate_tree(tmp_path)
    out = _aggregate(tmp_path, _aggregate_data(builder="ghcr.io/marcozwyssig/firn-builder:v0.28.1"))
    assert out.state is State.INSTALLED, out.detail


def test_a_workspace_that_does_not_list_the_aggregate_names_the_line(tmp_path):
    _aggregate_tree(tmp_path, listed='"src/a", "src/b"')
    out = _aggregate(tmp_path)
    assert out.state is State.FAILED and 'add the line "editor", to its `projects`' in out.detail, out.detail


def test_java_functions_without_firn_workspace_toml_are_failed_naming_it(tmp_path):
    _java_project(tmp_path, ".", "root")
    _git_init(tmp_path)
    data = {"ci": {"build": {"tasks": {"model": {"command": "x", "with": {"image": f"ghcr.io/marcozwyssig/firn:{AGGREGATE_PIN}"}}}}}}
    out = _aggregate(tmp_path, data)
    assert out.state is State.FAILED and "there is no firn-workspace.toml" in out.detail, out.detail


def test_a_registry_project_without_a_build_script_is_failed_naming_it(tmp_path):
    _aggregate_tree(tmp_path)
    (tmp_path / "src/a/build.gradle.kts").unlink()
    out = _aggregate(tmp_path)
    assert out.state is State.FAILED and "src/a declare(s) a [java] registry and has no build.gradle.kts" in out.detail
    (tmp_path / "src/a/build.gradle").write_text("")
    assert _aggregate(tmp_path).state is State.INSTALLED


def test_a_folder_setting_the_binary_is_failed_naming_file_and_line_even_in_jsonc(tmp_path):
    _aggregate_tree(tmp_path)
    (tmp_path / "src/a/.vscode").mkdir()
    (tmp_path / "src/a/.vscode/settings.json").write_text('{\n  // mine\n  "firn.argumentFile": "x",\n}\n')
    out = _aggregate(tmp_path)
    assert out.state is State.FAILED and "src/a/.vscode/settings.json:3" in out.detail, out.detail


def test_the_aggregates_files_missing_is_failed_naming_the_generator(tmp_path):
    _aggregate_tree(tmp_path)
    (tmp_path / "editor/.gitignore").unlink()
    out = _aggregate(tmp_path)
    assert out.state is State.FAILED and "editor/.gitignore missing: no command places support:firn-editor" in out.detail


@pytest.mark.parametrize("system, machine, route, said", [
    ("Windows", "AMD64", "", "this is Windows"),
    ("Darwin", "x86_64", "", "Apple silicon (arm64) alone"),
    ("Linux", "x86_64", "inside", "DELIVERY_ROUTE=venv"),
], ids=["windows", "intel-mac", "container-on-a-mac"])
def test_a_host_the_binary_cannot_be_built_on_is_no_route(tmp_path, monkeypatch, system, machine, route, said):
    _aggregate_tree(tmp_path)
    with monkeypatch.context() as scoped:
        scoped.setattr("platform.system", lambda: system)
        scoped.setattr("platform.machine", lambda: machine)
        if route:
            scoped.setenv("DELIVERY_ROUTE", route)
            scoped.setenv("DELIVERY_HOST_SYSTEM", "Darwin")
        out = _aggregate(tmp_path)
    assert out.state is State.NO_ROUTE and said in out.detail, out.detail


@pytest.mark.parametrize("head, state", [(b"\x7fELF", State.FAILED), (b"\xcf\xfa\xed\xfe", State.INSTALLED)],
                         ids=["linux-binary", "macos-binary"])
def test_on_a_mac_the_editor_takes_a_macos_binary_alone(tmp_path, monkeypatch, head, state):
    _aggregate_tree(tmp_path)
    (tmp_path / firnaggregate.BINARY).write_bytes(head + b"rest")
    with monkeypatch.context() as scoped:
        scoped.setattr("platform.system", lambda: "Darwin")
        scoped.setattr("platform.machine", lambda: "arm64")
        out = _aggregate(tmp_path)
    assert out.state is state, out.detail
    assert state is State.INSTALLED or "is a Linux binary and does not start here; build it with" in out.detail


def test_where_drift_is_checked_is_a_note_and_a_broken_generated_section_fails(tmp_path):
    _aggregate_tree(tmp_path)
    assert "note: no `generated:` entry names editor/" in _aggregate(tmp_path).detail
    named = {**_aggregate_data(), "generated": {"editor": {"path": "editor", "by": "support firn editor"}}}
    assert "note:" not in _aggregate(tmp_path, named).detail
    broken = {**_aggregate_data(), "generated": {"editor": "support firn editor"}}
    assert _aggregate(tmp_path, broken).state is State.FAILED


# --- a symlink at a path the gates write is replaced, never followed ------------------------------------------


def _outside(tmp_path, text):
    target = tmp_path.parent / f"{tmp_path.name}-outside"
    target.write_text(text)
    return target


@pytest.mark.parametrize("same", [False, True], ids=["other-text", "the-very-text"])
def test_a_symlink_at_the_workspace_path_is_replaced_not_followed(tmp_path, same):
    # arrange: the workspace path links outside the tree; once to other text, once to exactly the text the
    # gate writes (a gate that compared through the link would leave the link in place)
    root = tmp_path / "tree"
    _project(root, "src")
    _git_init(root)
    (root / ".gitignore").write_text("/p.code-workspace\n")
    assert _gate(root).state is State.INSTALLED
    text = (root / "p.code-workspace").read_text()
    (root / "p.code-workspace").unlink()
    target = _outside(tmp_path, text if same else "outside\n")
    (root / "p.code-workspace").symlink_to(target)

    # act
    outcome = _gate(root)

    # assert
    assert outcome.state is State.INSTALLED, outcome.detail
    assert target.read_text() == (text if same else "outside\n")
    assert not (root / "p.code-workspace").is_symlink()
    assert (root / "p.code-workspace").read_text() == text


def test_a_symlink_at_the_docker_script_path_is_replaced_not_followed(tmp_path, bin_dir, docker):
    # arrange
    bin_dir.mkdir()
    target = _outside(tmp_path, "outside\n")
    target.chmod(0o644)
    (bin_dir / "firn-docker").symlink_to(target)

    # act
    outcome, script = _runtime_gate(Choice("docker", "flag"), TAG, _never, tmp_path)

    # assert
    assert outcome.state is State.INSTALLED, outcome.detail
    assert target.read_text() == "outside\n" and (target.stat().st_mode & 0o777) == 0o644
    assert not script.is_symlink() and script.read_text().startswith("#!/bin/sh\n")
    assert os.access(script, os.X_OK)


def test_a_symlink_at_the_runtime_file_is_replaced_not_followed(env, tmp_path):
    # arrange
    path = firneditor.runtime_file(env)
    path.parent.mkdir(parents=True)
    target = _outside(tmp_path, "outside\n")
    path.symlink_to(target)

    # act
    firneditor.choose_runtime("docker", _never, env)

    # assert
    assert target.read_text() == "outside\n"
    assert not path.is_symlink() and path.read_text() == "docker\n"


def test_a_symlink_to_a_directory_at_the_docker_script_path_is_replaced_not_refused(tmp_path, bin_dir, docker):
    # arrange: `is_dir()` follows the link; the link itself is what stands at the path
    bin_dir.mkdir()
    target = tmp_path.parent / f"{tmp_path.name}-outside-dir"
    target.mkdir()
    (bin_dir / "firn-docker").symlink_to(target, target_is_directory=True)

    # act
    outcome, script = _runtime_gate(Choice("docker", "flag"), TAG, _never, tmp_path)

    # assert
    assert outcome.state is State.INSTALLED, outcome.detail
    assert not script.is_symlink() and script.is_file() and list(target.iterdir()) == []


def test_a_failed_replace_leaves_no_temporary_file_and_raises_its_own_error(tmp_path, monkeypatch):
    # arrange
    def refuse(src, dst):
        raise PermissionError("replace refused")
    # The patch is scoped: `os.replace` is the module's, so a patch left until teardown also refuses pytest's
    # own tmp_path cleanup (seen on Python 3.14 in CI, an ExceptionGroup at teardown).
    with monkeypatch.context() as scoped:
        scoped.setattr(firneditor.os, "replace", refuse)

        # act / assert: the original error, not one from the cleanup
        with pytest.raises(PermissionError, match="replace refused"):
            firneditor._replace(tmp_path / "f", "x\n")
    assert list(tmp_path.iterdir()) == []


def test_a_failed_fdopen_closes_the_descriptor_and_leaves_no_temporary_file(tmp_path, monkeypatch):
    # arrange
    closed = []
    real_close = os.close

    def failing_fdopen(fd, *args, **kwargs):
        raise OSError("fdopen refused")
    with monkeypatch.context() as scoped:     # scoped, as above: the os functions are the module's
        scoped.setattr(firneditor.os, "fdopen", failing_fdopen)
        scoped.setattr(firneditor.os, "close", lambda fd: closed.append(fd) or real_close(fd))

        # act / assert
        with pytest.raises(OSError, match="fdopen refused"):
            firneditor._replace(tmp_path / "f", "x\n")
    assert len(closed) == 1 and list(tmp_path.iterdir()) == []


# --- final review: OSError is a FAILED outcome, never an abort of `support install` ------------------------------


def test_local_fetch_that_raises_oserror_is_failed_not_raised(tmp_path, bin_dir, monkeypatch):
    def refuse(release, name, dest):
        raise PermissionError(13, "Permission denied", str(dest.parent))
    monkeypatch.setattr(firnrelease, "fetch_checked", refuse)
    outcome, binary = _runtime_gate(Choice("local", "flag"), TAG, lambda: _release_with(HOST_BINARY), tmp_path)
    assert outcome.state is State.FAILED and "Permission denied" in outcome.detail and binary is None


def test_local_chmod_that_raises_oserror_is_failed_not_raised(tmp_path, bin_dir, monkeypatch):
    def fetch(release, name, dest):
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text("bin")
        return dest

    def refuse(self, mode, **kw):
        raise PermissionError(1, "Operation not permitted", str(self))
    monkeypatch.setattr(firnrelease, "fetch_checked", fetch)
    monkeypatch.setattr(firneditor.Path, "chmod", refuse)
    outcome, binary = _runtime_gate(Choice("local", "flag"), TAG, lambda: _release_with(HOST_BINARY), tmp_path)
    assert outcome.state is State.FAILED and "Operation not permitted" in outcome.detail and binary is None


def test_extension_fetch_that_raises_oserror_is_failed_and_installs_nothing(tmp_path, code, monkeypatch):
    def refuse(release, name, dest):
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(firnrelease, "fetch_checked", refuse)
    outcome = firneditor.extension_gate(TAG, _vsix_release, tmp_path)
    assert outcome.state is State.FAILED and "No space left on device" in outcome.detail
    assert all("--install-extension" not in c[0] for c in code.calls)


# --- final review: the docker script runs the manifest's own image -----------------------------------------------


def test_docker_runs_the_manifests_image_digest_included(tmp_path, bin_dir, docker):
    image = f"{firnrelease.FIRN_IMAGE_REPOSITORY}:{TAG}@sha256:{'a' * 64}"
    outcome, script = _runtime_gate(Choice("docker", "flag"), TAG, _never, tmp_path, image=image)
    assert outcome.state is State.INSTALLED, outcome.detail
    assert shlex.split(script.read_text().splitlines()[-1])[-2:] == [image, "$@"]
    assert [c[1] for c in docker.calls if c[0] == "inspect"] == [["docker", "image", "inspect", image]]


def test_pinned_hands_on_the_image_of_the_pinned_commands(tmp_path):
    image = f"{firnrelease.FIRN_IMAGE_REPOSITORY}:{TAG}@sha256:{'b' * 64}"
    data = {"ci": {"build": {"tasks": {"model": {"command": "x", "with": {"image": image}}}}}}
    assert firneditor._pinned(data, "x.yaml") == (data, TAG, image)


# --- final review: a local runtime with no binary for this host names the docker way out -------------------------


def test_local_without_the_hosts_asset_names_the_docker_runtime(tmp_path, bin_dir):
    outcome, binary = _runtime_gate(Choice("local", "flag"), TAG, lambda: _release_with("firn-v0.19.0-darwin-arm64"),
                                    tmp_path)
    assert outcome.state is State.FAILED and HOST_BINARY in outcome.detail and binary is None
    assert outcome.detail.endswith("; or use --firn-runtime docker")


# --- final review: the workspace gate ---------------------------------------------------------------------------


def test_a_null_cwd_is_the_product_root(tmp_path):
    data = _manifest(None)
    data["ci"]["build"]["tasks"]["model0"]["with"]["cwd"] = None
    assert firneditor.projects(tmp_path, data) == ["."]


@pytest.mark.parametrize("listed", ["../elsewhere", "ABSOLUTE"])
def test_docker_route_refuses_a_project_outside_the_product_root(tmp_path, listed):
    root = tmp_path / "tree"
    _project(root, "src")
    (tmp_path / "elsewhere").mkdir()
    folder = str(tmp_path / "elsewhere") if listed == "ABSOLUTE" else listed
    (root / "firn-workspace.toml").write_text(f'projects = ["src", "{folder}"]\n')
    _git_init(root)
    (root / ".gitignore").write_text("/p.code-workspace\n")
    out = firneditor.workspace_gate(root, "p", root / BINARY_REL, _manifest("src"), docker=True)
    assert out.state is State.FAILED and folder in out.detail and "outside" in out.detail
    assert not (root / "p.code-workspace").exists()
    local = firneditor.workspace_gate(root, "p", root / BINARY_REL, _manifest("src"))
    assert local.state is State.INSTALLED, local.detail


def test_a_tracked_workspace_says_git_rm_cached_not_add_the_line(tmp_path):
    _project(tmp_path, "src")
    _git_init(tmp_path)
    (tmp_path / ".gitignore").write_text("/p.code-workspace\n")
    (tmp_path / "p.code-workspace").write_text("{}\n")
    subprocess.run(["git", "add", "-f", "p.code-workspace"], cwd=tmp_path, check=True)
    out = _gate(tmp_path)
    assert out.state is State.FAILED
    assert "tracked" in out.detail and "git rm --cached p.code-workspace" in out.detail
    assert "add the line" not in out.detail
