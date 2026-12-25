"""si#346: every reachable manifest, migrated, exports to a model firn accepts (rc 0, never "not 1").

The eight manifests are the frozen fixtures of si#344 plan A, in the old form; `migrate_text` brings each
to the current form first, exactly as `test_migrate`'s golden test does (no `unknown_groups_into`, and
the manifest's own name as its path), so the model is the model of the manifest the golden test loads.
"""
import shutil
from pathlib import Path

import pytest
import yaml

from conftest import docker_is_usable
from firnrun import firn_result, said
import realmanifests
from simplon.manifest import catalogue, manifestmodel
from simplon.model.task import mangle
from simplon.manifest import load as manifest_mod
from simplon.tasks.migrate import migrate_text

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "manifests"
SRC_FIRN = Path(__file__).resolve().parents[1] / "firn"
SRC_FIRN_TOML = SRC_FIRN.parents[1] / "firn.toml"
NAMES = sorted(p.stem for p in FIXTURES.glob("*.yaml"))

needs_docker = pytest.mark.skipif(not docker_is_usable(), reason="no docker daemon here to run firn in")


def test_there_are_eight_reachable_manifests():
    # an empty parametrisation would be green over nothing
    assert len(NAMES) == 8


@needs_docker
@pytest.mark.parametrize("name", NAMES)
def test_a_reachable_manifest_exports_to_a_model_firn_accepts(tmp_path, name):
    # arrange
    migrated = migrate_text(realmanifests.text(name))
    assert migrated.status == "migrated", migrated.reason
    text = realmanifests.answer_release_rule(name, migrated.text)
    mf = manifest_mod.load(text, catalogue=catalogue.load(), manifest_path=f"{name}.yaml")
    out = manifestmodel.export(mf, yaml.safe_load(text), name, manifestmodel.KERNEL_SECTIONS)
    shutil.copy(SRC_FIRN_TOML, tmp_path / "firn.toml")
    shutil.copytree(SRC_FIRN, tmp_path / "src" / "firn")
    target = tmp_path / "src" / "firn" / "model" / "product" / mangle(name)
    target.mkdir(parents=True, exist_ok=True)
    (target / f"{name}.firn").write_text(out, encoding="utf-8")

    # act
    result = firn_result(tmp_path, "validate")
    form = firn_result(tmp_path, "fmt", "--check")

    # assert
    assert result.rc == 0, said(result)
    # si#1242: `firn verify` holds the committed model to the canonical form, so the bridge has to write it
    assert form.rc == 0, said(form)


@needs_docker
def test_a_manifest_with_system_packages_exports_to_a_model_firn_accepts(tmp_path):
    """si#935: `system_packages:` is a kernel section, so the export carries it and the M2 must model it.
    biz-cockpit is the product the section was written for (biz-cockpit#395)."""
    # arrange
    name = "biz-cockpit"
    migrated = migrate_text(realmanifests.text(name))
    assert migrated.status == "migrated", migrated.reason
    document = yaml.safe_load(realmanifests.answer_release_rule(name, migrated.text))
    document["system_packages"] = {"apt": ["libpango-1.0-0", "fonts-liberation"], "brew": ["pango"]}
    text = yaml.safe_dump(document, sort_keys=False)
    mf = manifest_mod.load(text, catalogue=catalogue.load(), manifest_path=f"{name}.yaml")
    out = manifestmodel.export(mf, yaml.safe_load(text), name, manifestmodel.KERNEL_SECTIONS)
    assert "system_packages" in out
    shutil.copy(SRC_FIRN_TOML, tmp_path / "firn.toml")
    shutil.copytree(SRC_FIRN, tmp_path / "src" / "firn")
    target = tmp_path / "src" / "firn" / "model" / "product" / mangle(name)
    target.mkdir(parents=True, exist_ok=True)
    (target / f"{name}.firn").write_text(out, encoding="utf-8")

    # act
    result = firn_result(tmp_path, "validate")

    # assert
    assert result.rc == 0, said(result)


@needs_docker
def test_a_manifest_with_ci_prepare_exports_to_a_model_firn_accepts(tmp_path):
    """si#992: `ci: prepare:` is exported as `Product.prepare`, references to commands of the tree, so the M2 must
    model it. netctl is the product the key was written for: its `support install` runs its own body."""
    # arrange
    name = "netctl"
    migrated = migrate_text(realmanifests.text(name))
    assert migrated.status == "migrated", migrated.reason
    document = yaml.safe_load(realmanifests.answer_release_rule(name, migrated.text))
    document["ci"]["prepare"] = ["support install", "support doctor"]
    text = yaml.safe_dump(document, sort_keys=False)
    mf = manifest_mod.load(text, catalogue=catalogue.load(), manifest_path=f"{name}.yaml")
    out = manifestmodel.export(mf, yaml.safe_load(text), name, manifestmodel.KERNEL_SECTIONS)
    assert "prepare = product.netctl.netctl.support.install" in out
    shutil.copy(SRC_FIRN_TOML, tmp_path / "firn.toml")
    shutil.copytree(SRC_FIRN, tmp_path / "src" / "firn")
    target = tmp_path / "src" / "firn" / "model" / "product" / mangle(name)
    target.mkdir(parents=True, exist_ok=True)
    (target / f"{name}.firn").write_text(out, encoding="utf-8")

    # act
    result = firn_result(tmp_path, "validate")

    # assert
    assert result.rc == 0, said(result)
