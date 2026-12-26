"""The `handoffs:` section (si#1389): `handoffs: cache` hands files on through the Actions cache, and what refuses any
other value at LOAD. AAA throughout."""
import pytest

from simplon.manifest import handoffs
from simplon.manifest import load as manifest

from test_manifest import _OK


def test_cache_is_true():
    # act / assert
    assert handoffs.declared({"handoffs": "cache"}) is True


def test_absent_is_false():
    # act / assert: GitHub's artifact storage, as before the key existed
    assert handoffs.declared({}) is False


@pytest.mark.parametrize("value", ["artifacts", "Cache", None, True, {"cache": True}, ["cache"]])
def test_other_value_is_refused(value):
    # act / assert: the message names the only value there is
    with pytest.raises(ValueError, match="must be `cache`"):
        handoffs.declared({"handoffs": value})


def test_a_manifest_with_a_bad_handoffs_does_not_load():
    # act / assert: refused by the loader, before any command or workflow meets it
    with pytest.raises(ValueError, match="must be `cache`"):
        manifest.load(_OK + "\nhandoffs: disk\n")
