"""ProductContext - how a product hands its ROOT + manifest to the delivery kernel (netctl#592 Train B).

The kernel must never hardcode a product name or a product's on-disk layout: "gleiche Maschine, anderer
Katalog". A product's paths adapter - `orchestrator/paths.py` in every consumer measured (#51) - DERIVES
its repo root and manifest path, builds ONE ProductContext and registers it at import. Normally through
`bootstrap()` below, which is the walk plus the `set_current()` in one line; netctl still spells the two
out by hand, which is the older shape and does the same thing.
Kernel code that needs the product root or its manifest reads it back through `current()`, so it stays
product-agnostic - the coupling flows product -> kernel via this seam, never the reverse.

Resolution honours two kernel-owned env vars (the DELIVERY_* namespace, netctl#592 decision 5), which
OVERRIDE the product-derived defaults:
  - ``DELIVERY_PRODUCT_ROOT`` - the repo root (a relocated checkout, or a test harness pointing at a
    fixture tree);
  - ``DELIVERY_MANIFEST``     - the manifest file path;
  - ``DELIVERY_WORK_ROOT``    - where a run writes, when that is not the root (si#1149).
Product toggles keep their own ``<PRODUCT>_*`` namespace and never leak in here.

A PRODUCT WRITES ITS MANIFEST AS YAML OR AS A FIRN MODEL (si#1333), never both. `<root>/<product>.yaml` is
read as it always was. With `.firn` files below `<root>/src/firn/delivery/` in its place the text comes from firn,
run once per process tree by `simplon.adapters.modelstart`, and `manifest_path` is a file of that model: every
message that names the manifest then names a file a person edits. Readers ask `manifest_data()`, `manifest()` or `manifest_text()`
and never open `manifest_path` themselves.
"""
from __future__ import annotations

import os
import posixpath
import re
import sys
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import NamedTuple

import yaml

import simplon
from simplon.kernel.steps import TaskRefused  # noqa: F401 - its documented address; defined in the kernel (si#912)
from simplon.manifest import modelfiles, yamlkeys
from simplon.manifest.load import Manifest
from simplon.manifest.load import load as _load_manifest
from simplon.manifest import testlevels as _testlevels
from simplon.manifest import treeform as _treeform

ROOT_ENV = "DELIVERY_PRODUCT_ROOT"
MANIFEST_ENV = "DELIVERY_MANIFEST"
#: si#1149: where a run writes, for a product whose root is an installed library and read-only.
WORK_ENV = "DELIVERY_WORK_ROOT"

#: The ACTIVE environment's name, mirrored into the kernel's own namespace by ``simplon.cli.main``
#: (si#148 item 4). Unlike the two above it is not a resolution INPUT and overrides nothing - it is a
#: fact about the running invocation that the kernel would otherwise have no way to read back.
#:
#: WHY IT EXISTS AT ALL. ``main`` already exports the active environment into the PRODUCT's own variable
#: (``environments.ENV_VAR`` - ``NETCTL_ENV``, ``SIMPLON_ENV``, ...), and that variable's NAME is the
#: product's, injected through the ``EnvironmentProvider`` seam. So the one place that knows the answer
#: spells the question in a vocabulary no kernel leaf can look up: a module like ``steplog``, asked to
#: write which environment a run targeted, can reach the provider through no import that does not
#: reverse the product -> kernel direction. One kernel-owned mirror beside the product's own export
#: costs a line and keeps the coupling pointing the right way.
#:
#: It is an ENV VAR rather than a module global on purpose: a step is frequently a subprocess that is
#: itself a product command, and the fact has to survive that boundary the way the other two do.
#:
#: UNSET IS AN ANSWER. A pipeline built outside ``main`` - a unit test, a scaffolder run, a product
#: importing the kernel directly - has no active environment, and a reader is told so rather than handed
#: the manifest's default, which would put a fact in a transcript that no run produced.
#:
#: AND AN INPUT (si#1037). A derived rollout stage names its environment here, and ``main`` reads it back
#: (``simplon.cli.resolve_environment``) instead of overwriting it with the product's default.
ENVIRONMENT_ENV = "DELIVERY_ENVIRONMENT"


class ManifestRefused(ValueError):
    """The product's manifest was refused while it loaded: the message is the whole diagnosis (si#405).

    A ValueError still, so every caller that catches the load's refusal keeps catching it. The subclass
    exists for the one reader with nobody above it: a product's composition root loads its manifest at
    IMPORT (`_MANIFEST = paths.CONTEXT.manifest()` in a product's own `cli.py`), before `simplon.cli.main`
    exists to catch anything, so the refusal used to arrive at the foot of a full Python traceback that
    added nothing to it. `set_current` installs `_print_a_refusal_without_its_traceback` for that case.
    """


class ManifestUnreadable(RuntimeError):
    """`ProductContext.manifest_data()` could not read or parse the manifest: the message is the whole
    diagnosis - the path, and the parser's own line, column and problem (si#927).

    A RuntimeError still, because that is what every caller of `manifest_data()` catches, and NOT a
    ValueError, because a caller that catches a section's refusal (`labinstance` reads one as "invalid")
    must keep telling it apart from a manifest nobody could read. The subclass exists for the same reader
    `ManifestRefused` does: a product that reads its raw sections at IMPORT (biz-cockpit's
    `environments.py` builds its provider from `paths.CONTEXT.manifest_data()`) raises it before any `main`
    is there to catch it, and it arrived at the foot of a traceback that added nothing to it.
    """


def _print_a_refusal_without_its_traceback(previous):
    """An excepthook that prints an uncaught `ManifestRefused` or `ManifestUnreadable` as its message alone
    and hands every other exception to `previous`, so a defect keeps its traceback. Python still exits 1
    after the hook: a refused manifest stays a failure, never "nothing to do"."""
    def hook(kind, value, traceback):
        if isinstance(value, (ManifestRefused, ManifestUnreadable)):
            sys.stderr.write(f"{value}\n")
            return
        previous(kind, value, traceback)

    hook.prints_manifest_refusals = True  # type: ignore[attr-defined]
    return hook


def _a_name_not_generated_yet(exc: AttributeError | ImportError) -> tuple[str, str] | None:
    """`(module, name)` when `exc` is a name missing from a module `build model` GENERATES (si#919), else
    `None`. Generated means the file says so on its first line (`# GENERATED from ...`): a hand-written
    `simplon.model` module (`task`, `carrierspec`) missing a name is a defect, and `build model`
    cannot add it, so that keeps its traceback. So does a module whose file cannot be read as text."""
    if isinstance(exc, AttributeError):
        module = getattr(getattr(exc, "obj", None), "__name__", "")
        name = exc.name or ""
    else:
        module, name = exc.name or "", getattr(exc, "name_from", None) or ""
    if not (module.startswith("simplon.model.") and name):
        return None
    source = getattr(sys.modules.get(module), "__file__", None)
    try:
        with open(source or "", encoding="utf-8") as stream:
            generated = stream.readline().startswith("# GENERATED")
    except (OSError, UnicodeDecodeError):
        return None
    return (module, name) if generated else None


def environment_name() -> str:
    """The environment this run targeted, or `not set`, for the run transcript's header (si#148 item 4).

    Read from `ENVIRONMENT_ENV`, the kernel's own mirror of what `cli.main` selected - see that constant
    for why the product's own variable cannot be read here. Unset is an ANSWER: a pipeline built outside
    `main` targeted no environment, and printing the manifest's default would state a fact the run did not
    produce.
    """
    return os.environ.get(ENVIRONMENT_ENV, "").strip() or "not set"


#: The file beside a product's model that names the firn image, if the product names one.
IMAGE_PIN = f"{modelfiles.PROJECT_DIR}/firn.pin"
#: What a launcher exports as `LAUNCH_IMAGE_PIN` and `LAUNCH_ORCH_DIR`, where it wrote them (`templates/launch.sh.j2`).
LAUNCHERS_IMAGE_PIN = "deploy/image/image.pin"
_LAUNCHERS_ORCH_LINE = re.compile(r'^LAUNCH_ORCH_DIR="\$ROOT/([^"$]+)"', re.MULTILINE)
#: The kernel's published image, without a tag: the tag is a version of simplon.
KERNEL_REPOSITORY = "ghcr.io/marcozwyssig/simplon"


def model_path(product: str, root: Path) -> Path | None:
    """The file that stands for a product's firn model in messages and in `manifest_path`, or None when it has no
    model. ANY `.firn` file below `src/firn/delivery/` makes one (`modelfiles.model_files`); the one named after the
    product is preferred, because a model of several files has no other first one.

    A model at the place it had until 0.85.0 is refused, unless a YAML is the manifest (si#1365): read as no model it
    would be a checkout without a manifest, and beside the new one a part of the model that is missing."""
    names = modelfiles.model_files(root)
    if not (root / f"{product}.yaml").is_file() and any((root / modelfiles.OLD_MODEL_DIR).rglob("*.firn")):
        raise ManifestUnreadable(
            f"simplon: {root / modelfiles.OLD_MODEL_DIR} holds .firn files, and the delivery model of {product} "
            f"belongs below {modelfiles.PROJECT_DIR}/ since 0.85.0. Move it: "
            f"`mkdir -p {posixpath.dirname(modelfiles.PROJECT_DIR)} && git mv {modelfiles.OLD_MODEL_DIR} "
            f"{modelfiles.PROJECT_DIR}`; then move a "
            f"{modelfiles.OLD_PROJECT_DIR}/firn.pin there too and delete the rest of {modelfiles.OLD_PROJECT_DIR}/")
    if not names:
        return None
    named = f"{modelfiles.PROJECT_DIR}/{product}.firn"
    return root / (named if named in names else next(iter(names)))


class Section(NamedTuple):
    """What a manifest document holds at ONE path, and - when it holds no mapping there - which step is
    to blame and what that step held instead.

    THREE FIELDS RATHER THAN A RAISE, and that is si#175's whole design. The nine kernel readers that
    fetch a data section say nine different things when it is not there: `labegress` and `labinstance`
    "is missing the 'lab_egress' section", `nexusproxy`, `tasks/testrun.py` and `tasks/claudeplugins.py`
    "the 'nexus' section is missing or is not a mapping", `tasks/site.py` and `tasks/image.py` that plus
    what to declare instead, `tasks/releasenotes.py` a paragraph naming its three values, and
    `tasks/buildfiles.py` nothing at all - an absent `build:` is the normal case there, and the tree is
    the declaration. si#159 measured that 14 of the 16 sections the kernel reads already refuse by name
    and quote the key, and `tests/test_refusal_census.py` pins each of those sentences against the
    literal at its own raise site. An accessor that raised would flatten nine good messages into one and
    move the raise out of the module the census names it in. So this one ANSWERS and the caller REFUSES.
    """

    #: The mapping at the end of the path - `{}` when the walk did not get there.
    data: Mapping[str, object]
    #: The path step that stopped the walk, `""` when every step was a mapping.
    blame: str
    #: What the blamed step held, so a caller can print `got {type(...).__name__}`. `None` exactly when
    #: that step is not declared at all.
    got: object


def section(document: Mapping[str, object], *path: str) -> Section:
    """Walk `path` through a manifest DOCUMENT (`ProductContext.manifest_data()`) to a data section.

    THE PATH, NOT A NAME. Since 0.10 the kernel reads a top-level `build:` of its own, so a product that
    wants one nests underneath (si#172); the product si#175 was reported from keeps its data under
    `build: packer:`, `build: templates:` and `release: transfer:`. `tasks/buildfiles.py` is where that
    already costs something - it walks two steps by hand, because a typo in the OUTER key must not report
    the inner one as absent. The walk stops at the first step that is not a mapping and NAMES it: `build:
    5` blames `build`, `build: { targets: core }` blames `targets`, and a flat section is the same walk
    with one step.

    A DECLARED-BUT-EMPTY section is FOUND, not blamed: `site: {}` passed every reader's
    `isinstance(..., Mapping)` and then failed on the key it wanted, and calling it "missing" here would
    move that complaint onto the wrong sentence. A step declared NULL blames like an absent one, because
    `.get()` has always handed a bare `build:` to a reader as None and every one of them read that as
    "not declared".

    NO `required=`, which si#175 asked for and which the two sites that would use it do not support. They
    disagree about what present MEANS: `labegress` treats a key that is blank after `str(...).strip()` as
    absent, `labinstance` treats `max_id_len: 0` as present and refuses it a line later with a sentence
    of its own about integers. One keyword would serve three of labegress's six lines and two of
    labinstance's three, and each key would still need its own wording. That is si#159's own finding
    applied to a smaller population: the measured population does not support the rule.

    THE SHAPE TEST IS `Mapping`, AND FOR THREE READERS THAT IS A WIDENING. `nexusproxy`, `tasks/site.py`,
    `tasks/image.py`, `tasks/testrun.py` and `tasks/claudeplugins.py` already asked `isinstance(...,
    Mapping)`; `labegress`, `labinstance` and `tasks/releasenotes.py` asked `isinstance(..., dict)`, and
    a `MappingProxyType` or an `OrderedDict` at their section key is now accepted where it used to be
    refused. On the production path nothing changes at all - `manifest_data()` is a `yaml.SafeLoader`, which
    yields plain dicts and nothing else - so the only way to reach the difference is the seam the unit
    tests use, where `manifest_data` is monkeypatched to hand back a literal. Recorded rather than
    repaired: eight readers asking one question is the point of this function, and three of them keeping
    a narrower one would be the duplication back in a subtler form.

    Pure - no I/O, no raise, no product knowledge. A product reads its own sections through this too;
    `site/content/building/manifest.md` is where that is published.
    """
    here: Mapping[str, object] = document
    for step in path:
        value = here.get(step)
        if not isinstance(value, Mapping):
            return Section({}, step, value)
        here = value
    return Section(here, "", None)


def first_reference(pin: str) -> str:
    """The image reference a pin file carries - its first line that is neither blank nor a comment, the
    same reading the launcher gives it - or "" when there is no file, or nothing in it."""
    if not pin:
        return ""
    try:
        lines = Path(pin).read_text(encoding="utf-8").splitlines()
    except OSError:
        return ""
    return next((line.strip() for line in lines if line.strip() and not line.strip().startswith("#")), "")


@dataclass(frozen=True)
class ProductContext:
    """One product's identity for the kernel: its name, repo root and manifest path. Immutable; built by
    the product's paths adapter and registered once via `set_current()`."""

    name: str
    root: Path
    manifest_path: Path
    work_root: Path | None = None

    @property
    def work(self) -> Path:
        """The directory a run WRITES below; `root` is the one it reads (si#1149). The same in a checkout. A command
        run from a published library has its root in the installed package, which stays as it was fetched."""
        return self.work_root or self.root

    def manifest_data(self) -> dict:
        """The RAW manifest mapping, for the product's OWN build-data sections that the CLI engine ignores
        (image names, cache volumes, ...). Fails loudly with a clear RuntimeError so a missing/corrupt
        manifest never surfaces as a bare traceback deep in a build/lab command. A key written twice is
        corrupt too (si#344 B2, `simplon.manifest.yamlkeys`): YAML would hand back the second copy and lose the first.
        Read from the FILE, so the parser's marks name it rather than "<unicode string>"."""
        if self.from_model():
            text = self.manifest_text()
            try:
                return self.in_these_words(yaml.load(text, Loader=yamlkeys.UniqueKeyLoader) or {})
            except yaml.YAMLError as exc:
                raise ManifestUnreadable(f"simplon: cannot read the manifest firn made of {self.manifest_path}: "
                                         f"{exc}") from exc
        try:
            with self.manifest_path.open(encoding="utf-8") as stream:
                return self.in_these_words(yaml.load(stream, Loader=yamlkeys.UniqueKeyLoader) or {})
        except (OSError, yaml.YAMLError) as exc:
            raise ManifestUnreadable(f"simplon: cannot read manifest {self.manifest_path}: {exc}") from exc

    def in_these_words(self, data: dict) -> dict:
        """`data`, once it says which words it is written in (si#1422): a product that reads `commands:` at import
        would else read the old list of that name. An empty document says nothing a word could be wrong in."""
        if data:
            try:
                _treeform.check_words(data, str(self.manifest_path))
            except ValueError as refused:
                raise ManifestUnreadable(self.with_the_launchers_paths(str(refused))) from None
        return data

    def from_model(self) -> bool:
        """Whether this product's manifest is a firn model (si#1333). One with a hand-written YAML and a model is
        refused: the two can say different things, and nothing tells which of them is meant. A
        `DELIVERY_MANIFEST` that names another file is that file, model or not."""
        written = self.root / f"{self.name}.yaml"
        if self.manifest_path != written and self.manifest_path.suffix != ".firn":
            return False
        if model_path(self.name, self.root) is None:
            return False
        if written.is_file():
            raise ManifestUnreadable(
                f"simplon: {self.name} has a hand-written manifest, {written}, and a firn model below "
                f"{self.root / modelfiles.PROJECT_DIR}, and a product has one of the two. "
                f"Delete the one that is not meant")
        return True

    def manifest_text(self) -> str:
        """The manifest as YAML text: the file's, or the one firn makes of the model (`support model show`)."""
        if self.from_model():
            from simplon.adapters import modelstart

            return modelstart.text(self.name, self.root)
        return self.manifest_path.read_text(encoding="utf-8")

    def start_image(self) -> str | None:
        """The firn image every start of this product runs: the kernel's, or the one `IMAGE_PIN` names.
        None for a product on YAML, which runs none. Reads files only; a broken pin file is refused."""
        if not self.from_model():
            return None
        from simplon.adapters import modelstart

        return modelstart.image(self.root)

    def manifest(self) -> Manifest:
        """The parsed + validated command manifest the CLI engine assembles the product's CLI from
        (delegates to ``simplon.manifest.load.load``).

        The kernel's command CATALOGUE is passed in, and it is not optional in practice: it carries both the
        coordinate space a command names instead of a module path (`task: "vcs:commit"`, netctl#1437) and
        the command TREE every product's groups hang off (netctl#1469). Without it a product would declare
        its own loop and reach no platform body at all.

        Imported lazily so this module keeps no import-time dependency on the catalogue, which itself
        imports the manifest models.
        """
        from simplon.manifest import catalogue

        try:
            return _load_manifest(self.manifest_text(),
                                  catalogue=catalogue.load(),
                                  manifest_path=str(self.manifest_path))
        except (AttributeError, ImportError) as exc:
            missing = _a_name_not_generated_yet(exc)
            if missing is None:
                raise
            module, name = missing
            raise ManifestRefused(
                f"simplon: loading the manifest reads `{name}` from {module}, which `./simplon.sh build model` "
                f"generates, and the generated file does not have it yet - the code that reads it came before the "
                f"model was generated (si#919). Model first: set aside the change that reads `{name}`, run "
                f"`./simplon.sh build model`, then bring the change back; in an installed kernel, reinstall it"
            ) from None
        except ValueError as exc:
            message = exc.said(model=self.from_model()) if isinstance(exc, _testlevels.Untold) else str(exc)
            if _treeform.MIGRATE_COMMAND in message:
                message = self.with_the_launchers_paths(message)
            raise ManifestRefused(message) from None

    def with_the_launchers_paths(self, message: str) -> str:
        """The si#344 cut's way out, with the two placeholders the loader could not fill filled in.

        HERE AND NOT IN `simplon.cli.main`, which is where it was first planned: a product's composition
        root loads its manifest at IMPORT (`_MANIFEST = paths.CONTEXT.manifest()` in a product's own
        `cli.py`), so a refusal raised there never reaches `main` at all. This is the one call every
        product's load goes through, and the one that knows the product root.

        Both commands are run from the product root (`$PWD:/src`), so every path in them is written
        relative to it: the orchestrator block from `LAUNCH_ORCH_DIR`, the manifest itself, and on the
        container route the image read from the file `LAUNCH_IMAGE_PIN` names - the launcher exports both
        (si#344). Without a launcher, in `simplon manifest migrate` and `simplon init --launchers-only`, both are read
        from the product's files. A placeholder whose source is unset or unreadable is LEFT, so the message never
        prints an empty path where one belongs.
        """
        def relative(path: str) -> str | None:
            # None when the path has no spelling relative to the root at all - `relpath` raises across
            # Windows drives - so the caller leaves what it had rather than replace the cut's refusal.
            try:
                rel = os.path.relpath(path, self.root)
            except ValueError:
                return None
            return path if rel.startswith("..") else rel

        exported = os.environ.get("LAUNCH_ORCH_DIR", "").strip()
        orch = relative(exported) if exported else self._launchers_orch_dir()
        if orch:
            message = message.replace(_treeform.ORCH_DIR_PLACEHOLDER, orch)
        image = first_reference(os.environ.get("LAUNCH_IMAGE_PIN", "").strip() or str(self.root / LAUNCHERS_IMAGE_PIN))
        if not image and re.fullmatch(r"\d+\.\d+\.\d+", simplon.__version__):
            image = f"{KERNEL_REPOSITORY}:v{simplon.__version__}"     # the product pins none, and the migration needs any
        if image:
            message = message.replace(_treeform.IMAGE_PLACEHOLDER, image)
        command = _treeform.MIGRATE_COMMAND
        manifest = relative(str(self.manifest_path))
        if manifest is None:
            return message
        return message.replace(f"{command} {self.manifest_path}", f"{command} {manifest}")

    def _launchers_orch_dir(self) -> str | None:
        """The orchestrator's folder as the shell launcher at the root names it. Whatever that launcher is called: the
        migration knows no product name."""
        for launcher in sorted(self.root.glob("*.sh")):
            found = _LAUNCHERS_ORCH_LINE.search(launcher.read_text(encoding="utf-8", errors="replace"))
            if found:
                return found[1]
        return None

    @classmethod
    def resolve(cls, name: str, root: Path, manifest_path: Path) -> "ProductContext":
        """Build a context, letting ``DELIVERY_PRODUCT_ROOT`` / ``DELIVERY_MANIFEST`` override the
        product-derived defaults. With neither env var set (the normal case) the result is exactly the
        product's own derivation, so the default UX is byte-identical."""
        env_root = os.environ.get(ROOT_ENV, "").strip()
        env_manifest = os.environ.get(MANIFEST_ENV, "").strip()
        root = Path(env_root) if env_root else root
        env_work = os.environ.get(WORK_ENV, "").strip()
        work = Path(env_work) if env_work else None
        if env_manifest:
            return cls(name=name, root=root, manifest_path=Path(env_manifest), work_root=work)
        # A product that builds its context by hand still names `<product>.yaml`; with a model there and no such
        # file, the model is the manifest (si#1333).
        if not manifest_path.is_file():
            manifest_path = model_path(name, root) or manifest_path
        return cls(name=name, root=root, manifest_path=manifest_path, work_root=work)


_current: ProductContext | None = None


def shim(product: str) -> str:
    """The launcher FILE a product is driven through, as it is named on disk: `<product>.sh`.

    ONE spelling, in one place, because three things have to agree about it and two of them are read by
    something other than a human: the usage line Click prints (`simplon.cli.main` passes `launcher()` as
    `prog_name`), the `run:` line a generated workflow carries (`simplon.tasks.workflowgen.launcher`), and the
    command word a generated shell completion registers on (`simplon.tasks.completiongen`). A second spelling
    anywhere would be a completion registered on a name the usage line does not mention.

    THE BASENAME, not the typed path, and that is what the completion needs: measured on bash 5.3.9, a
    compspec registered for `simplon.sh` is what answers for `./simplon.sh` and for an absolute path too
    - bash falls back to the portion following the final slash when the full pathname has no compspec of
    its own (bash manual 5.3.9, Programmable Completion).

    `<product>.cmd` is the Windows entry point and is deliberately NOT derived here: nothing in this
    kernel registers a PowerShell completion or prints a `.cmd` usage line, and inventing a name for a
    mechanism that does not exist would be a second source for nothing.
    """
    return f"{product}.sh"


def launcher(product: str) -> str:
    """How a user types the product in a checkout: `./<product>.sh`.

    The `./` is not decoration. The launcher is not on `PATH` - it lives in the checkout and provisions
    the venv the CLI runs in - so a usage line or an error message that omitted it would hand somebody a
    line that does not dispatch, which is exactly the defect si#58 found in Click's derived
    `python -m orchestrator`.
    """
    return f"./{shim(product)}"


def typed(group: str, name: str) -> str:
    """The current product's command as a user types it: `./firn.sh build gradle`.

    The group path spelt as the CLI types it, not the bare flat alias `word_for` would give: `argv_for` of
    the qualified word is what knows a collapsed group and a group-default namesake."""
    ctx = current()
    return " ".join((launcher(ctx.name), *ctx.manifest().argv_for(group.replace(".", " ") + " " + name)))


def set_current(ctx: ProductContext) -> ProductContext:
    """Register the process' product context (called once by the product's paths adapter at import) and
    return it, so the adapter can `CONTEXT = context.set_current(context.ProductContext.resolve(...))`."""
    global _current
    _current = ctx
    # HERE, because this is the one call every product makes before it loads its manifest - through
    # `bootstrap` or, like netctl, by hand - and the hook is installed once however often it is called.
    if not getattr(sys.excepthook, "prints_manifest_refusals", False):
        sys.excepthook = _print_a_refusal_without_its_traceback(sys.excepthook)
    return ctx


def current() -> ProductContext:
    """The registered product context, or a clear RuntimeError when the product's paths adapter has not
    imported yet (which is what registers it) - never a silent None the kernel would trip over later."""
    if _current is None:
        raise RuntimeError(
            "simplon: no ProductContext registered; the product's paths adapter must call "
            "simplon.manifest.context.set_current(...) at import before the kernel reads the context")
    return _current


def bootstrap(product: str, start: Path, marker: str = "") -> ProductContext:
    """Derive a product's repo ROOT by walking up from `start` to the directory holding `marker`
    (default `<product>.yaml`), build the context and register it - the whole of what a product's own
    `orchestrator/paths.py` did in ~40 lines. Where there is no YAML, `<product>.sh` beside a firn model marks
    the root (si#1333).

    The walk, not a fixed parent depth: an adapter package that moves deeper in the tree (biz-cockpit's
    sits under `deploy/provision/`) then needs no hand-edit. `start` is the CALLER's file location, which
    is the one thing the kernel cannot know - a product passes `Path(__file__).resolve().parent`.

    Fails loudly when the marker is never found, so a broken or partial checkout is caught HERE, at
    import, rather than as a wrong path in a command halfway through a deployment. The DELIVERY_*
    overrides still apply, through `resolve`.
    """
    name = marker or f"{product}.yaml"
    for candidate in (start, *start.parents):
        if (candidate / name).is_file():
            return set_current(ProductContext.resolve(product, candidate, candidate / name))
        if name == f"{product}.yaml" and (candidate / shim(product)).is_file():
            model = model_path(product, candidate)
            if model is not None:
                return set_current(ProductContext.resolve(product, candidate, model))
    raise RuntimeError(
        f"{product}: cannot locate '{name}' walking up from {start}; is the checkout intact?")
