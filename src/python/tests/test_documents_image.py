"""The image `build:documents` and `test:asciidoc` run in (si#1499): what its recipe, its script and its workflow say."""
from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

import pytest
import yaml

from simplon.adapters import pins

ROOT = Path(__file__).resolve().parents[3]
DOCKERFILE = (ROOT / "src/docker/documents/Dockerfile").read_text()
SCRIPT = ROOT / "src/shell/image/documents.sh"
WORKFLOW = ROOT / ".github/workflows/documents-image.yml"


def test_the_tag_names_the_two_versions_the_recipe_installs():
    # act
    tag = re.search(r"^tag=(\S+)$", SCRIPT.read_text(), re.M).group(1)
    toolchain = re.search(r"doctoolchain/doctoolchain:v([\d.]+)@sha256:", DOCKERFILE).group(1)
    d2 = re.search(r"^ARG D2_VERSION=([\d.]+)$", DOCKERFILE, re.M).group(1)
    # assert
    assert tag == f"{toolchain}-d2-{d2}"


def test_each_base_of_the_recipe_is_named_by_its_digest():
    # act
    bases = re.findall(r"^FROM (?:--platform=\S+ )?(\S+)", DOCKERFILE, re.M)
    # assert
    assert len(bases) == 2 and all(re.search(r":[^@]+@sha256:[0-9a-f]{64}$", each) for each in bases), bases


def test_the_workflow_names_each_action_as_the_kernel_does():
    # act
    used = re.findall(r"uses: (\S+)@(\S+) # (\S+)", WORKFLOW.read_text())
    # assert
    assert used and all(pins.ACTIONS[name] == (commit, version) for name, commit, version in used), used
    assert pins.image("binfmt") in WORKFLOW.read_text() and f"image={pins.image('buildkit')} " in SCRIPT.read_text()


def test_the_image_is_published_by_hand_and_from_the_default_branch_alone():
    # act
    flow = yaml.safe_load(WORKFLOW.read_text())
    # assert: YAML reads the key `on` as true
    assert list(flow[True]) == ["workflow_dispatch"] and "default_branch" in flow["jobs"]["publish"]["if"]


def test_the_workflow_runs_on_a_fresh_machine():
    """It has none of the steps the generated jobs clean a machine of one's own with."""
    # act
    flow = yaml.safe_load(WORKFLOW.read_text())
    # assert
    assert {job["runs-on"] for job in flow["jobs"].values()} == {"ubuntu-24.04"}


@pytest.mark.parametrize("answer, rc, said", [
    ("echo there", 1, "published already"),
    ("echo 'ERROR: dial tcp: i/o timeout' >&2; exit 1", 1, "cannot tell whether"),
])
def test_nothing_is_pushed_over_a_published_tag_nor_when_the_registry_does_not_answer(tmp_path, answer, rc, said):
    # arrange: a docker that answers the one question and records anything else
    docker = tmp_path / "docker"
    docker.write_text(f'#!/bin/sh\ncase "$*" in "buildx imagetools inspect"*) {answer};; *) echo "$*" >> {tmp_path}/more;; esac\n')
    docker.chmod(0o755)
    # act
    ran = subprocess.run([str(SCRIPT), "push"], env={**os.environ, "PATH": f"{tmp_path}:{os.environ['PATH']}"},
                         capture_output=True, text=True, timeout=30)
    # assert
    assert ran.returncode == rc and said in ran.stderr, ran.stderr
    assert not (tmp_path / "more").exists(), "the script went on after the refusal"


def test_simplons_own_document_is_written_in_the_same_image():
    """`build architecture-document` names its image in the model, a second place for the reference the kernel pins."""
    manifest = (ROOT / "src/firn/delivery/simplon.firn").read_text(encoding="utf-8")

    assert re.findall(r'"(ghcr\.io/marcozwyssig/simplon-documents[^"]*)"', manifest) == [pins.image("documents")]
