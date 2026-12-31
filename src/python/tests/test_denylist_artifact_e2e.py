"""`test:denylist` over an image docker itself wrote (si#1296)."""
from __future__ import annotations

import subprocess
import uuid

import pytest

from simplon.manifest import context
from simplon.tasks import denylist
from conftest import docker_is_usable

pytestmark = pytest.mark.skipif(not docker_is_usable(), reason="no docker daemon here to build an image in")

WORD = "".join(["zorb", "lax"])


def test_a_word_a_later_layer_deleted_and_one_in_a_label_are_found(tmp_path, monkeypatch, capsys):
    # arrange
    name = f"denylist-e2e-{uuid.uuid4().hex[:8]}"
    (tmp_path / "a.txt").write_text(WORD, encoding="utf-8")
    (tmp_path / "Dockerfile").write_text(f"FROM scratch\nLABEL vendor={WORD}\nCOPY a.txt /old/a.txt\nCOPY empty /old\n", encoding="utf-8")
    (tmp_path / "empty").mkdir()
    (tmp_path / "empty/b.txt").write_text("clean", encoding="utf-8")
    (tmp_path / "demo.yaml").write_text(f"words: 2\nartifacts:\n  app: {{ kind: image, local: {name}, dockerfile: Dockerfile, context: . }}\n",
                                        encoding="utf-8")
    monkeypatch.setattr(context, "_current", context.ProductContext("demo", tmp_path, tmp_path / "demo.yaml"))
    subprocess.run(["docker", "build", "-q", "-t", name, str(tmp_path)], check=True, capture_output=True)
    try:
        # act
        rc = denylist.check(needles=[["zorb", "lax"]], artifact="app")
        said = "".join(capsys.readouterr())
    finally:
        subprocess.run(["docker", "image", "rm", "-f", name], capture_output=True)

    # assert
    assert rc == 1 and "in 2 layer(s) read" in said
    assert "old/a.txt" in said and "the settings of the image" in said and WORD not in said


def test_an_image_docker_cannot_save_is_an_error_and_not_an_empty_one():
    from simplon.tasks import artifactscan
    with pytest.raises(artifactscan.SaveFailed, match="broke off"):
        with artifactscan.saved(f"no-such-image-{uuid.uuid4().hex}") as stream:
            artifactscan.Scanner(["x"], lambda _: False).image(stream)
