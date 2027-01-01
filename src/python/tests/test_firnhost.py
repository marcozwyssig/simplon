"""si#1485: the firn editor's binary on macOS, built on the Mac. The Mac is played here: what it starts is recorded, and
`gradle`, `native-image` and firn are scripts. What a real one does is measured on the ticket."""
from __future__ import annotations

import shutil
import types
from pathlib import Path

import pytest

from simplon.adapters import hostinstall
from simplon.tasks import firnaggregate, firnhost

IMAGE = "ghcr.io/marcozwyssig/firn-builder:v0.36.0"
BUILD = types.SimpleNamespace(command_path="p build editor")
MACHO = b"\xcf\xfa\xed\xfe"


def _script(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/bin/sh\n" + text)
    path.chmod(0o755)
    return path


@pytest.fixture
def mac(tmp_path, monkeypatch):
    """A Mac with everything the build needs, and a product with an aggregate."""
    root, host = tmp_path / "product root", tmp_path / "host"
    ctx = types.SimpleNamespace(name="p", root=root, manifest_path=root / "p.yaml", manifest_data=lambda: {})
    monkeypatch.setattr(firnaggregate.context, "current", lambda: ctx)
    monkeypatch.setattr(firnhost.tools, "bin_dir", lambda: root / "build/tools")
    monkeypatch.setattr("platform.system", lambda: "Darwin")
    monkeypatch.setattr("platform.machine", lambda: "arm64")
    (root / "editor").mkdir(parents=True)
    (root / "editor/firn.toml").write_text('name = "editor"\n')
    graal = host / "graal"
    for tool in ("java", "native-image"):
        _script(graal / "bin" / tool, "exit 0\n")
    _script(host / "bin/xcode-select", "exit 0\n")
    # the host's gradle: says what it was given, and which java
    _script(host / "bin/gradle", f'printf "%s\\n" "$JAVA_HOME" "$@" >> "{host}/gradle.txt"\n')
    # docker: hands over the builder image's folder
    _script(host / "bin/docker", f'echo "$@" >> "{host}/docker.txt"\n[ "$1" != cp ] || cp -r "{host}/opt-firn" "$3"\n')
    (host / "opt-firn/lib").mkdir(parents=True)
    (host / "opt-firn/gradle-plugin").mkdir()
    (host / "opt-firn/lib/firn-cli.jar").write_text("")
    (host / "opt-firn/firn.gradle").write_text("")
    # firn: starts gradle by name and leaves a binary
    firn = _script(host / "firn", f'echo "$@" > "{host}/firn.txt"\npwd >> "{host}/firn.txt"\ngradle --offline firnBinary\n'
                                  f'mkdir -p editor/build/firn\nprintf "$(cat "{host}/head")" > editor/build/firn/firn\n')
    (host / "head").write_text(r"\317\372\355\376")
    # the PATH is this Mac's alone: a machine of GitHub has a Gradle of its own in /usr/bin
    for tool in ("cat", "cp", "mkdir"):
        (host / "bin" / tool).symlink_to(str(shutil.which(tool)))
    monkeypatch.setenv("PATH", str(host / "bin"))
    monkeypatch.setenv("GRAALVM_HOME", str(graal))
    monkeypatch.setattr(firnhost.docker, "reachable", lambda: True)
    monkeypatch.setattr(firnaggregate.firneditor, "_local_gate", lambda tag, read: (
        hostinstall.Outcome(hostinstall.State.PRESENT, tag), firn))
    monkeypatch.setattr(firnaggregate.docker, "run_container", lambda *a, **k: pytest.fail("the builder image was run"))
    return types.SimpleNamespace(root=root, host=host, graal=graal)


def test_on_a_mac_firn_runs_on_the_host_over_what_the_builder_image_holds(mac):
    # act
    rc = firnaggregate.build(BUILD, image=IMAGE, jobs=2)

    # assert: the same firn command as in the image, at the product root
    held = mac.root / "build/tools/firn-builder-v0.36.0"
    assert rc == 0
    assert (mac.host / "firn.txt").read_text().splitlines() == ["projects run binary --only editor --jobs 2", str(mac.root)]
    # ... and the gradle it starts by name is the host's, told what the image has at fixed paths; the root holds a space
    *_, java, script, where, sdk, executable, plugin, offline, task = (mac.host / "gradle.txt").read_text().splitlines()
    assert (java, script, where) == (str(mac.graal), "--init-script", str(held / "firn.gradle"))
    assert sdk == f"-PfirnBuilder.sdk={held / 'lib'}" and executable == f"-PfirnBuilder.executable={mac.host / 'firn'}"
    assert plugin == f"-PfirnBuilder.pluginRepository={held / 'gradle-plugin'}"
    assert (offline, task) == ("--offline", "firnBinary")
    assert [p.name for p in (mac.root / "build/tools").iterdir()] == ["firn-builder-v0.36.0"], "a leftover"


def test_the_builder_image_is_asked_once_for_each_version(mac):
    for _ in range(2):
        assert firnaggregate.build(BUILD, image=IMAGE) == 0
    said = (mac.host / "docker.txt").read_text()
    assert said.count("create ") == said.count("cp ") == said.count("rm ") == 1
    assert firnaggregate.build(BUILD, image=IMAGE.replace("v0.36.0", "v0.37.0")) == 0
    assert (mac.host / "docker.txt").read_text().count("create ") == 2


@pytest.mark.parametrize("lose, said", [
    (lambda mac, env: env.delenv("GRAALVM_HOME"), "GRAALVM_HOME is not set"),
    (lambda mac, env: _script(mac.graal / "bin/native-image", "exit 1\n"), "GRAALVM_HOME names no JDK"),
    (lambda mac, env: _script(mac.host / "bin/xcode-select", "exit 2\n"), "xcode-select --install"),
    (lambda mac, env: (mac.host / "bin/gradle").unlink(), "brew install gradle"),
    (lambda mac, env: env.setattr(firnhost.docker, "reachable", lambda: False), "the daemon does not answer"),
], ids=["graalvm-home", "native-image", "xcode", "gradle", "docker"])
def test_what_the_mac_lacks_is_named_and_nothing_starts(mac, monkeypatch, capsys, lose, said):
    lose(mac, monkeypatch)

    assert firnaggregate.build(BUILD, image=IMAGE) == 1
    err = capsys.readouterr().err
    assert said in err and err.count("  - ") == 1, err
    assert not (mac.host / "firn.txt").exists()


def test_everything_that_is_missing_is_named_in_one_run(mac, monkeypatch, capsys):
    monkeypatch.delenv("GRAALVM_HOME")
    (mac.host / "bin/gradle").unlink()
    _script(mac.host / "bin/xcode-select", "exit 2\n")

    assert firnaggregate.build(BUILD, image=IMAGE) == 1
    assert capsys.readouterr().err.count("  - ") == 3


def test_a_builder_image_without_the_folder_is_red_and_nothing_is_kept(mac, capsys):
    (mac.host / "opt-firn/firn.gradle").unlink()

    assert firnaggregate.build(BUILD, image=IMAGE) == 1
    assert "lacks firn.gradle" in capsys.readouterr().err
    assert list((mac.root / "build/tools").iterdir()) == []


def test_a_binary_of_another_system_is_red(mac, capsys):
    (mac.host / "head").write_text(r"\177ELF")

    assert firnaggregate.build(BUILD, image=IMAGE) == 1
    assert "is a Linux binary, which the editor on this machine cannot start" in capsys.readouterr().err


def test_a_builder_older_than_the_host_build_is_refused_by_version(mac, capsys):
    assert firnaggregate.build(BUILD, image=IMAGE.replace("v0.36.0", "v0.28.1")) == 1
    assert "v0.29.0 or later" in capsys.readouterr().err


def test_in_a_job_that_can_publish_it_does_not_build_in_the_tree(mac, monkeypatch, capsys):
    monkeypatch.setenv(firnaggregate.buildcopy.ENV, firnaggregate.buildcopy.ON)

    assert firnaggregate.build(BUILD, image=IMAGE) == 1
    assert "run this in a job on Linux" in capsys.readouterr().err
    assert not (mac.host / "firn.txt").exists()


def test_in_a_container_on_a_mac_the_builder_image_is_not_run(mac, monkeypatch, capsys):
    monkeypatch.setattr("platform.system", lambda: "Linux")
    monkeypatch.setenv("DELIVERY_ROUTE", "inside")
    monkeypatch.setenv("DELIVERY_HOST_SYSTEM", "Darwin")

    assert firnaggregate.build(BUILD, image=IMAGE) == 1
    assert "DELIVERY_ROUTE=venv" in capsys.readouterr().err


def test_an_image_does_not_take_a_macos_binary(mac, monkeypatch):
    binary = mac.root / firnaggregate.BINARY
    binary.parent.mkdir(parents=True)
    binary.write_bytes(MACHO)
    (mac.root / firnaggregate.SOURCES).write_text('{"binary": "%s", "projects": {}}' % firnaggregate._sha256(binary))

    assert "is a macOS binary, and an image runs Linux ones" in firnaggregate.stale("editor", mac.root)


def test_a_launcher_that_says_nothing_leaves_the_container_on_linux(monkeypatch):
    monkeypatch.setattr("platform.system", lambda: "Linux")
    assert hostinstall.host_system({"DELIVERY_ROUTE": "inside"}) == "Linux"
    assert hostinstall.host_system({"DELIVERY_ROUTE": "inside", "DELIVERY_HOST_SYSTEM": "Darwin"}) == "Darwin"
    # a variable on a host is not the launcher's word
    assert hostinstall.host_system({"DELIVERY_HOST_SYSTEM": "Darwin"}) == "Linux"
