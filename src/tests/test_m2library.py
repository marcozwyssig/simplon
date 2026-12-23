"""si#1272: `build:m2-library` packs the kernel's M2 as a firn library jar, and `test:manifest-model` holds a jar
against the installed kernel. The container is replaced; what a real firn writes and reads is
`test_m2library_e2e.py`'s. AAA."""
from __future__ import annotations

import os
import shutil
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest

from simplon.manifest import context
from simplon.tasks import m2library, manifestcheck

from conftest import ROOT
from test_manifestmodel import DEMO

IMAGE = "ghcr.io/o/firn:v1"
WITH_ENTRY = DEMO.replace("artifacts:\n", "artifacts:\n  m2: { kind: file, path: build/lib/simplon-m2.jar }\n")
CTX = SimpleNamespace(command_path="")


def _payload(directory: Path, version: str = manifestcheck.__version__, name: str = "simplon-m2") -> Path:
    """What `firn library` stages, as measured with firn v0.27.1."""
    model = directory / manifestcheck.LIBRARY_MODEL / "simplon"
    for file, data in manifestcheck.m2_files(manifestcheck.m2_source()).items():
        (model / file).parent.mkdir(parents=True, exist_ok=True)
        (model / file).write_bytes(data)
    (directory / manifestcheck.MARKER).write_text(f'name = "{name}"\nversion = "{version}"\n', encoding="utf-8")
    return directory


def _jar(tmp_path: Path, **marker: str) -> Path:
    payload = _payload(tmp_path / "payload", **marker)
    m2library.pack(payload, tmp_path / "m2.jar")
    return tmp_path / "m2.jar"


@pytest.fixture
def product(monkeypatch, tmp_path):
    root = tmp_path / "product"
    root.mkdir()
    (root / "demo.yaml").write_text(WITH_ENTRY, encoding="utf-8")
    monkeypatch.setattr(context, "_current",
                        context.ProductContext(name="demo", root=root, manifest_path=root / "demo.yaml"))
    return root


@pytest.fixture
def firn(monkeypatch, product):
    """A firn that stages the payload and exits `rc`; records what it was started with."""
    seen = SimpleNamespace(rc=0, calls=[], stages=_payload)

    def invocation(where, **kw):
        seen.calls.append(kw)
        return ["true"], "n"

    def run_container(line, name, **kw):
        if seen.calls[-1]["argv"][0] == "library":
            seen.stages(product / seen.calls[-1]["cwd"] / m2library.PAYLOAD)
        return SimpleNamespace(rc=seen.rc, timed_out=False)
    for module in (m2library, manifestcheck):
        monkeypatch.setattr(module.toolchain, "invocation", invocation)
        monkeypatch.setattr(module.docker, "run_container", run_container)
    return seen


def test_the_library_is_the_four_packages_under_the_kernels_version(product, firn):
    # act
    rc = m2library.build(CTX, image=IMAGE, library="m2")

    # assert
    jar = product / "build/lib/simplon-m2.jar"
    assert rc == 0
    names = zipfile.ZipFile(jar).namelist()
    assert {name.split("/")[4] for name in names if name.startswith("META-INF/firn/model/simplon/")} == set(
        manifestcheck.M2_PACKAGES)
    assert manifestcheck.library_fault(jar, manifestcheck.m2_source(), manifestcheck.__version__) == ""
    (call,) = firn.calls
    assert call["argv"] == ["library", "--into", "payload"] and call["network"] == "none"
    assert (product / call["cwd"] / "firn.toml").read_text() == (
        f'name = "simplon-m2"\nversion = "{manifestcheck.__version__}"\nmodel = ["model"]\n')


def test_the_same_files_are_the_same_bytes(tmp_path):
    # arrange
    one, two = _payload(tmp_path / "one"), _payload(tmp_path / "two")
    os.utime(two / manifestcheck.MARKER, (10**9, 10**9))

    # act
    m2library.pack(one, tmp_path / "one.jar")
    m2library.pack(two, tmp_path / "two.jar")

    # assert
    assert (tmp_path / "one.jar").read_bytes() == (tmp_path / "two.jar").read_bytes()


def test_a_red_firn_is_its_rc_and_leaves_the_older_jar(product, firn):
    # arrange
    old = product / "build/lib/simplon-m2.jar"
    old.parent.mkdir(parents=True)
    old.write_text("old")
    firn.rc = 3

    # act / assert
    assert m2library.build(CTX, image=IMAGE, library="m2") == 3
    assert old.read_text() == "old"


def test_a_products_release_tag_does_not_relabel_the_metamodel(product, firn):
    # act: what a product's release aggregate hands every leaf that takes `tag`
    rc = m2library.build(CTX, image=IMAGE, library="m2", tag="v9.9.9")

    # assert
    assert rc == 0
    jar = product / "build/lib/simplon-m2.jar"
    assert manifestcheck.library_fault(jar, manifestcheck.m2_source(), manifestcheck.__version__) == ""


def test_the_kernels_own_checkout_takes_the_version_from_its_tag(tmp_path):
    assert m2library.version_of("v9.9.9", ROOT) == "9.9.9"
    assert m2library.version_of("", ROOT) == manifestcheck.__version__


def test_in_a_job_that_can_publish_firn_runs_in_a_copy_and_the_jar_comes_out(product, firn, monkeypatch):
    # arrange: firn stages into the tree it was given
    monkeypatch.setenv("DELIVERY_BUILD_COPY", "1")
    monkeypatch.setattr(m2library.docker, "run_container", lambda line, name, **kw: (
        _payload(firn.calls[-1]["tree"]() / firn.calls[-1]["cwd"] / m2library.PAYLOAD),
        SimpleNamespace(rc=0, timed_out=False))[1])

    # act / assert
    assert m2library.build(CTX, image=IMAGE, library="m2") == 0
    assert (product / "build/lib/simplon-m2.jar").is_file()
    assert not list((product / "build/build-copy").glob("*"))


def test_a_green_firn_that_staged_nothing_is_red(product, firn, capsys):
    # arrange
    firn.stages = lambda directory: directory.mkdir()

    # act / assert
    assert m2library.build(CTX, image=IMAGE, library="m2") == 1
    assert "what it staged is not the metamodel" in capsys.readouterr().err
    assert not (product / "build/lib/simplon-m2.jar").exists()


def test_a_library_of_another_kernel_is_named_by_both_versions(tmp_path):
    # act
    fault = manifestcheck.library_fault(_jar(tmp_path, version="0.1.0"), manifestcheck.m2_source(), "0.2.0")

    # assert
    assert "simplon-m2 0.1.0" in fault and "simplon 0.2.0" in fault and "build:m2-library" in fault


def test_a_library_of_the_same_version_with_another_file_is_red(tmp_path):
    """Two builds between releases can share a version; the files decide then."""
    # arrange
    m2 = tmp_path / "m2"
    for package in manifestcheck.M2_PACKAGES:
        shutil.copytree(str(manifestcheck.m2_source() / package), m2 / package)
    (m2 / "vocabulary" / "kinds.firn").write_text("other")

    # act
    fault = manifestcheck.library_fault(_jar(tmp_path), m2, manifestcheck.__version__)

    # assert
    assert "differs" in fault and "vocabulary/kinds.firn" in fault and "tasks.firn" not in fault


@pytest.mark.parametrize("write, said", [
    (lambda jar: None, "is not there"),
    (lambda jar: jar.write_text("no zip"), "cannot be read"),
    (lambda jar: zipfile.ZipFile(jar, "w").close(), "is no firn library"),
], ids=["absent", "no-zip", "no-marker"])
def test_a_jar_that_is_no_library_is_a_reason(tmp_path, write, said):
    # arrange
    write(tmp_path / "m2.jar")

    # act / assert
    assert said in manifestcheck.library_fault(tmp_path / "m2.jar", manifestcheck.m2_source(), "0.2.0")


def test_another_projects_library_is_named(tmp_path):
    fault = manifestcheck.library_fault(_jar(tmp_path, name="shop"), manifestcheck.m2_source(), "0.2.0")
    assert "'shop'" in fault and "'simplon-m2'" in fault


def test_the_manifest_is_validated_against_the_bound_library_alone(product, firn, tmp_path):
    # arrange
    assert m2library.build(CTX, image=IMAGE, library="m2") == 0

    # act
    rc = manifestcheck.check(CTX, image=IMAGE, library="m2")

    # assert
    stage = product / firn.calls[-1]["cwd"]
    assert rc == 0 and firn.calls[-1]["argv"] == ["validate", "-cp", "simplon-m2.jar"]
    assert (stage / "simplon-m2.jar").read_bytes() == (product / "build/lib/simplon-m2.jar").read_bytes()
    assert not (stage / "m2").exists() and "dependencies" not in (stage / "firn.toml").read_text()


def test_a_bound_library_of_another_kernel_starts_no_firn_and_is_red(product, firn, tmp_path, capsys):
    # arrange
    (product / "build/lib").mkdir(parents=True)
    shutil.copyfile(_jar(tmp_path, version="0.1.0"), product / "build/lib/simplon-m2.jar")

    # act / assert
    assert manifestcheck.check(CTX, image=IMAGE, library="m2") == 1
    said = capsys.readouterr().err
    assert "0.1.0" in said and manifestcheck.__version__ in said and firn.calls == []
