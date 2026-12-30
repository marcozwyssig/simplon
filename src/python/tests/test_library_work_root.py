"""The directory a run writes to, apart from the one it reads (si#1149). AAA."""
from __future__ import annotations

import pytest

from simplon.adapters import tools
from simplon.manifest import context, outputs


@pytest.fixture
def product(tmp_path, monkeypatch):
    root, work = tmp_path / "library", tmp_path / "work"
    root.mkdir()
    (root / "shop.yaml").write_text("product: shop\nwords: 2\n")
    monkeypatch.setattr(context, "_current", None)
    return root, work


def test_in_a_checkout_a_run_writes_below_the_root(product, monkeypatch):
    # arrange
    root, _ = product
    monkeypatch.delenv(context.WORK_ENV, raising=False)
    # act
    ctx = context.bootstrap("shop", root)
    # assert
    assert ctx.work == root and tools.bin_dir() == root / tools.BIN_DIR


def test_a_named_work_directory_takes_the_logs_and_the_tools(product, monkeypatch):
    # arrange
    root, work = product
    monkeypatch.setenv(context.WORK_ENV, str(work))
    # act
    ctx = context.bootstrap("shop", root)
    # assert: what is read still comes from the root
    assert ctx.root == root and ctx.work == work
    assert tools.bin_dir() == work / tools.BIN_DIR
    assert outputs.log_directory().is_relative_to(work)
