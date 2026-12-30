"""The bodies a fresh scaffold's five example commands name until the product replaces them (si#671).

Each says that nothing was done and returns 1 (si#663): a placeholder that returned 0 made a fresh product's
pipeline green over nothing. They were written into every product's own `cli.py`; a product without a package
needs them here, or its starter manifest would have no body to name.
"""
from __future__ import annotations

from simplon.kernel import log
from simplon.manifest import context, yamlwords


def _placeholder(task: str) -> int:
    ctx = context.current()
    log.error(f"{ctx.name}: {task} is still the scaffold's placeholder and did nothing - "
              f"say what it runs under `{yamlwords.BODIES}: {task}:` in {ctx.manifest_path.name}")
    return 1


def build() -> int:
    """Build the product artefacts (placeholder)."""
    return _placeholder("build")


def check() -> int:
    """Verify the artefacts (placeholder)."""
    return _placeholder("check")


def up() -> int:
    """Deploy the product to the target environment (placeholder)."""
    return _placeholder("up")


def down() -> int:
    """Tear the deployment down (placeholder)."""
    return _placeholder("down")


def status() -> int:
    """Report what is running in the target environment (placeholder)."""
    return _placeholder("status")
