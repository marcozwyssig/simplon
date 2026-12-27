"""The scripts of simplon's own website lie in the checkout, and no CDN is asked for them while Hugo builds (si#1424).

The theme fetches both from a public CDN unless hugo.yaml names a file, and it fetches Mermaid as `@latest`.

AAA throughout.
"""
from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from simplon.adapters import pins

SITE = Path(__file__).resolve().parents[2] / "site"
PARAMS = yaml.safe_load((SITE / "hugo.yaml").read_text(encoding="utf-8"))["params"]


@pytest.mark.parametrize("section", [PARAMS["search"]["flexsearch"], PARAMS["mermaid"]], ids=["flexsearch", "mermaid"])
def test_a_script_is_a_file_of_the_checkout_with_its_licence_published(section):
    # arrange
    script = SITE / "assets" / section["js"]

    # act: Hugo serves static/ as it is, so the licence lies beside the script on the website
    licence = SITE / "static" / section["js"].replace(".min.js", ".LICENSE")

    # assert: a `base` would send the theme to an address again
    assert set(section) == {"js"}
    assert script.is_file() and licence.is_file()


def test_the_browser_draws_with_the_mermaid_the_build_checked_with():
    # arrange
    checked = pins.image("mermaid").partition("@")[0].rpartition(":")[2]

    # act
    drawn = PARAMS["mermaid"]["js"]

    # assert
    assert drawn == f"js/mermaid-{checked}.min.js", \
        f"copy dist/mermaid.min.js and LICENSE of mermaid@{checked}, and name the file in src/site/hugo.yaml"
