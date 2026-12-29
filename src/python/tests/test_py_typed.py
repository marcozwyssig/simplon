"""The typing marker has to be IN the wheel, not just in the tree.

Without py.typed mypy treats an installed simplon as untyped, and the
obvious repair on the consumer side -- ignore_missing_imports -- turns the
whole kernel into Any while the gate reports success. A green gate that
checks nothing is worse than a red one.
"""
import zipfile

import checkoutcopy


def test_py_typed_is_shipped(tmp_path):
    names = zipfile.ZipFile(checkoutcopy.wheel(tmp_path)).namelist()
    assert "simplon/py.typed" in names, names
