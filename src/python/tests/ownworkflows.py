"""simplon's own workflow files that the kernel generates; one written by hand says why in the delivery model."""
from __future__ import annotations

from pathlib import Path


def generated_workflows(root: Path) -> list[Path]:
    return [path for path in sorted((root / ".github" / "workflows").glob("*.yml"))
            if path.read_text(encoding="utf-8").startswith("# GENERATED")]
