"""The `handoffs:` key (si#1389): `handoffs: cache` hands files between the jobs of a run through the Actions cache.

    handoffs: cache

One value, as `merge:` has one. Without the key they cross through GitHub's artifact storage, as they always did, and no
generated workflow changes. `declared` is the one reading, called from the loader, so a bad value is refused before any
workflow is derived; a bare `handoffs:` (null) is refused too, since a half-typed intent is not "no".
"""
from __future__ import annotations

from collections.abc import Mapping

_VALUE = "cache"


def declared(document: Mapping[str, object]) -> bool:
    """True for `handoffs: cache`, False when the key is absent; any other value is refused."""
    if "handoffs" not in document:
        return False
    raw = document.get("handoffs")
    if raw != _VALUE or not isinstance(raw, str):
        raise ValueError(f"`handoffs:` must be `{_VALUE}` (files cross between the jobs of a run through the Actions "
                         f"cache), found {raw!r}; without the key they cross through GitHub's artifact storage")
    return True
