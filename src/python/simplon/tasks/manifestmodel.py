"""`support manifest model` (si#346, spec D.2): this product's validated manifest, written as a firn model."""
from __future__ import annotations

import os
import sys
from pathlib import Path

from simplon.adapters import fetch
from simplon.manifest import context, manifestmodel, outputs
from simplon.kernel import log


def _load():
    ctx = context.current()
    return ctx.name, ctx.manifest(), ctx.manifest_data()


def current() -> tuple[str, str]:
    """This product's name and its manifest as model text; a load or export refusal raises as `_load` and
    `export` do (ValueError, or the RuntimeError of an unreadable manifest). `test:manifest-model` (si#522)
    checks exactly the text `model` writes."""
    name, mf, document = _load()
    return name, manifestmodel.export(mf, document, name, manifestmodel.KERNEL_SECTIONS)


def show(hand_on: bool = False) -> int:
    """`support model show` (si#1333): the manifest as YAML on stdout and nothing else, so two commits can be
    compared by redirecting it. A product on YAML gets its file, one on a firn model what firn makes of it.

    `hand_on` (si#1458): written to `modelstart.HANDED_FILE` instead, for the jobs of a workflow run whose machine cannot
    run firn. The generated workflows call it so."""
    ctx = context.current()
    if hand_on:
        from simplon.adapters import modelstart  # a product on YAML has no use for it

        if not ctx.from_model():
            log.error(f"{ctx.name} has a YAML manifest, which every machine reads: there is nothing to hand on")
            return 1
        log.ok(f"wrote {modelstart.for_another_job(ctx.name, ctx.root).relative_to(ctx.root).as_posix()}")
        return 0
    text = ctx.manifest_text()
    sys.stdout.write(text if text.endswith("\n") else f"{text}\n")
    return 0


def _write(path: Path, text: str) -> None:
    path.write_text(text, encoding="utf-8")


def model(output: str = "") -> int:
    """Write the model; rc 1 and no new file when the manifest is refused, cannot be read or modelled, or
    the write fails.

    The outcomes stay apart (spec D.2): a model that was written is rc 0, anything else is rc 1 with the
    reason named - "no model because it is broken" must never read as "nothing to model". The file is
    written beside its target and renamed onto it, so a failed write leaves no partial `.firn`. A model
    from an EARLIER run is not removed by a refused run: it survives, stale, and the rc is what says so.
    """
    try:
        name, text = current()
    except (ValueError, RuntimeError) as exc:  # ModelExportError and every load refusal are ValueErrors;
        # an unreadable or corrupt manifest is the RuntimeError `manifest_data()` raises
        log.error(f"no model written: {exc}")
        return 1
    path = Path(output) if output else outputs.root() / "model" / f"{name}.firn"
    tmp: Path | None = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        # si#670: a name of its own, so two runs writing the same model never rename each other's file.
        handle, tmp = fetch.unique_file(path.parent, f"{path.name}.", ".tmp")
        os.close(handle)
        _write(tmp, text)
        os.replace(tmp, path)
    except OSError as exc:
        try:
            if tmp is not None:
                tmp.unlink(missing_ok=True)
        except OSError:  # the directory itself is the problem; the reason logged below is the one that matters
            pass
        log.error(f"no model written: cannot write {path}: {exc}")
        return 1
    log.ok(f"wrote the model of {name} to {path}")
    return 0
