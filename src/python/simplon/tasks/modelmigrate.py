"""`support model migrate` (si#1219): this product's YAML manifest, turned into its delivery model.

COMPARED BEFORE ANYTHING IS WRITTEN. The model goes into a throwaway firn project below the output root, `firn fmt` puts
it into firn's canonical form, twice: the first writes out every name, which says what to import, the second writes the
names short (si#1363), and an import firn then calls unneeded goes. Then `firn gen` writes the manifest from it with the
template the kernel ships. That manifest has to be the YAML again: the same document, the same order wherever a name or
a list is the author's, the same loaded manifest, and as many comments as before. Only then does the product get
`src/firn/delivery/<product>.firn` and lose the YAML. On any difference nothing is written and the first differing path
is named.

THE YAML GOES LAST, so a run that is cut off leaves both, and the kernel then says so instead of picking one.

THE SCAFFOLD'S COMMENTS. `simplon init` writes a manifest that explains itself, and that text travels like every other
comment. The migration lists the paragraphs that are still the scaffold's word for word, because they describe YAML
keys and a person will want to delete them; it does not delete them itself.
"""
from __future__ import annotations

import json
import os
import shutil
import tempfile
from pathlib import Path
from typing import NamedTuple

import typer
import yaml

from simplon.adapters import docker, modelstart
from simplon.kernel import log
from simplon.manifest import catalogue, context, deliverymodel, layout, modelfiles, outputs, starter, yamlkeys
from simplon.manifest.load import load
from simplon.tasks import firngen, toolchain

#: Where the throwaway project lives, below the output root.
STAGE = "model-migrate"


class _Stopped(Exception):
    """The migration cannot go on; the message is the reason."""


class Leftover(NamedTuple):
    """One paragraph of the scaffold in the model: its first and last line, and how it begins."""

    first: int
    last: int
    text: str


def _paragraphs(lines: list[str], mark: str) -> list[Leftover]:
    """Runs of comment lines in `lines`, split at an empty comment."""
    found: list[Leftover] = []
    run: list[str] = []
    for number, line in enumerate([*lines, ""], start=1):
        stripped = line.strip()
        said = stripped[len(mark):].strip() if stripped.startswith(mark) else ""
        if said:
            run.append(said)
        elif run:
            found.append(Leftover(number - len(run), number - 1, "\n".join(run)))
            run = []
    return found


def scaffold_paragraphs(model: str, product: str) -> list[Leftover]:
    """The comment paragraphs of `model` that `simplon init` wrote for `product` and nobody changed."""
    written = {p.text for p in _paragraphs(starter.MANIFEST.replace("@@PRODUCT@@", product).splitlines(), "#")}
    return [p for p in _paragraphs(model.splitlines(), "//") if p.text in written]


def _firn(where: str, image: str, directory: Path, argv: list[str]) -> str:
    """What one firn run in `directory` prints; `_Stopped` with firn's own words unless it is rc 0."""
    root = context.current().root
    start = root / layout.declared(context.current().manifest_data()).build_root
    if not directory.is_relative_to(start):
        raise _Stopped(f"the output root {outputs.root()} is outside the build root {start}, where the container "
                       f"starts, so firn could not be started in {directory}")
    got = toolchain.invocation(where, image=image, argv=argv, workdir="/workspace", env=None, caches=None,
                               network="none", cwd=os.path.relpath(directory, start).replace(os.sep, "/"), extra=[])
    if got is None:
        raise _Stopped("the container could not be prepared (the reason is above)")
    result = docker.run_container(*got, capture=True, timeout=firngen.FIRN_TIMEOUT)
    if firngen.past_limit(where, "firn", result, firngen.FIRN_TIMEOUT):
        raise _Stopped("firn gave no answer")
    if result.rc != 0:
        raise _Stopped(f"`firn {argv[0]}` ended with rc {result.rc}:\n{result.out}{result.err}".rstrip())
    return result.out


def _shortened(where: str, image: str, project: Path, written: Path) -> None:
    """Import what the model at `written` names and have firn write the names short.

    An import can still be one firn warns about at every start (W011): each name it was for stands in a second package,
    or the product has one like it, and stays in full. Only firn knows, so it is asked."""
    written.write_text(deliverymodel.with_imports(written.read_text(encoding="utf-8")), encoding="utf-8")
    _firn(where, image, project, ["fmt"])
    model = written.read_text(encoding="utf-8")
    if "\nimport " not in model:
        return                            # a firn before v0.30.0 took them away
    report = json.loads(_firn(where, image, project, ["validate", "--format=json"]))
    unneeded = {found["primary"]["line"] for found in report if found["code"] == "W011"}
    if unneeded:
        kept = [line for number, line in enumerate(model.splitlines(keepends=True), start=1) if number not in unneeded]
        written.write_text("".join(kept), encoding="utf-8")
        _firn(where, image, project, ["fmt"])


def _checked(where: str, image: str, product: context.ProductContext, text: str) -> tuple[str, int]:
    """The canonical model of the manifest `text` and its number of comments, once it gave the same manifest."""
    document, before = deliverymodel.written_out(product.manifest_data()), product.manifest()
    exported = deliverymodel.export(text, document, catalogue.load())
    kernel = modelfiles.kernel_files()
    project = outputs.root() / STAGE
    if project.exists():
        shutil.rmtree(project)
    files = {**kernel.files, f"{modelfiles.PROJECT_DIR}/{product.name}.firn": exported.text.encode()}
    for path, content in files.items():
        (project / path).parent.mkdir(parents=True, exist_ok=True)
        (project / path).write_bytes(content)
    _firn(where, image, project, ["fmt"])
    written = project / modelfiles.PROJECT_DIR / f"{product.name}.firn"
    _shortened(where, image, project, written)
    _firn(where, image, project, ["gen"])
    model = written.read_text(encoding="utf-8")
    generated = project / kernel.output
    if not generated.is_file():
        raise _Stopped("firn ended with rc 0 and wrote no manifest")
    again = generated.read_text(encoding="utf-8")
    differs = deliverymodel.difference(document, yaml.load(again, Loader=yamlkeys.UniqueKeyLoader), exported.ordered)
    if differs:
        raise _Stopped(f"the model gives another manifest, first at {differs}")
    kept = len(deliverymodel.model_comments(model))
    if kept != exported.comments:
        raise _Stopped(f"the YAML has {exported.comments} comments and the model {kept}")
    if load(again, catalogue=catalogue.load(), manifest_path=str(product.manifest_path)) != before:
        raise _Stopped("the model gives the same document, and the kernel loads it as another manifest")
    return model, exported.comments


def _write(target: Path, model: str) -> None:
    """`model` at `target`, whole or not at all."""
    target.parent.mkdir(parents=True, exist_ok=True)
    handle, name = tempfile.mkstemp(prefix=f"{target.name}.", suffix=".tmp", dir=target.parent)
    try:
        with os.fdopen(handle, "w", encoding="utf-8", newline="\n") as stream:
            stream.write(model)
        os.chmod(name, 0o644)
        os.replace(name, target)
    except OSError:
        Path(name).unlink(missing_ok=True)
        raise


def migrate(ctx: typer.Context, image: str = "") -> int:
    """Write the model and remove the YAML; rc 1, with the reason and nothing written, unless both say the same."""
    where = ctx.command_path or "support:model-migrate"
    product = context.current()
    source = product.manifest_path
    target = product.root / modelfiles.PROJECT_DIR / f"{product.name}.firn"
    editor = target.with_name("firn.toml")
    try:
        if modelfiles.model_files(product.root):
            log.error(f"nothing written: {product.name} already has a model below {target.parent}")
            return 1
        model, comments = _checked(where, image or modelstart.image(product.root), product,
                                   source.read_text(encoding="utf-8"))
    except (_Stopped, ValueError, RuntimeError, OSError, yaml.YAMLError) as reason:
        log.error(f"nothing written, {source.name} is unchanged: {reason}")
        return 1
    try:
        _write(target, model)
        if not editor.exists():
            _write(editor, modelfiles.EDITOR_PROJECT)
        modelfiles.stage(product.root)
        source.unlink()
    except OSError as failed:
        log.error(f"the model is right and the migration is not finished: {failed}. A product has a YAML manifest or "
                  f"a model: delete {target} and start again, or delete {source}")
        return 1
    shown = target.relative_to(product.root).as_posix()
    log.ok(f"{shown} replaces {source.name}: the same manifest, {comments} comments carried")
    print(f"To commit: {shown}, {editor.relative_to(product.root).as_posix()} and the removal of {source.name}")
    left = scaffold_paragraphs(model, product.name)
    if left:
        print("Comments that are still the text of `simplon init`, to delete by hand if they no longer help:")
        for paragraph in left:
            print(f"  {shown}:{paragraph.first}-{paragraph.last}  {paragraph.text.splitlines()[0]}")
    return 0
