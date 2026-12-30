"""The manifest as a firn M1 model (si#346, spec D.2): a validated manifest in, `.firn` text out.

Run only on what `manifest.load` accepted - this module validates nothing, and a manifest the kernel
refused never reaches it (`tasks/manifestmodel.py` passes the refusal's rc on). firn gets no YAML
importer: simplon owns the parse and the validation, firn checks the shape of what it is handed.

Names. A firn name is [A-Za-z_][A-Za-z0-9_]* (firn docs/03 §2; firn#962 will allow `-`), and a
manifest's are not: `nuget-config`, `build:image`. `mangle` maps one to the other and the original is
kept in `key`, so nothing is lost.

One owner, one namespace. firn names a child by its owner and its own name, never by the property that
holds it: a group `build` under `ci` and a section `build` under `build` are one resource to firn
(measured 2026-10-11: E001 "has 2 typeOf statements"), and cleon, swi, firn and biz-cockpit each carry
such a pair. Groups keep their own names, because they are what a reader follows in `depends_on = ...`;
every other child of the Product carries a prefix saying which section it came from, the way a command
already did (`t_`), so no two sections can meet by construction:

    t_  a command (one per `task:` placed)   e_  an environment of the cd matrix
    a_  an `artifacts:` entry (since si#344 B2 an image is one, of `kind: image`)
    s_  a kernel section                  d_  a section only the product reads

An `artifacts:` entry a release aggregate names is the one `a_` child the Product does not own: that
aggregate composes it (`ReleaseTask.release`, si#344 C.3; an entry no aggregate names stays the
Product's, si#486), and a kind refining
`test-result` is exported as a `TestResult`, whose `about` the M2 derives.

The price: a top-level group literally named like a prefixed child (`e_dev`, `d_jdk`, `t_...`) is
refused by ModelExportError. A PRODUCT cannot write one - `load` locks the top-level groups to the
platform's tree (`ci: e_dev:` is refused as "a group the platform's tree does not declare") - so it is
reachable only through a platform tree that declares such a group. The kernel's own six do not;
`test_a_platform_group_named_like_a_prefixed_child_is_refused` pins the refusal with one that does.

What is left to meet is two originals in one owner that mangle alike (`nuget-config` and
`nuget_config`), and that is refused by name: firn would merge them into one resource, and a model that
silently holds one command where the manifest has two is the defect this kernel hunts.

What is NOT exported, said so that "drops nothing" stays true of the rest:
  - `sites:` of an environment (si#1419) - `matrix_section` hands over each site as the environment it is, and so the
    export holds `prod-a` and not `prod`.
  - `cd: estates:` and an environment's `estate:` (si#883) - the estate is opaque to the kernel until it is
    modelled in firn (M3), so the model holds no estate yet.
  - a command of the product's own that no task runs - one ProductCommand per command a task USES (plan rule 2), so
    one the product offers and never places (si#53) is invisible until parts B/C need it. A ProductCommand is keyed
    by the name a task gives, as a Command is by its coordinate, and not by its impl: two commands on one body may
    declare different ports, and keyed by impl the second's were dropped (si#420).
  - a ProductCommand for a task on one of simplon's commands (`artifactschema.BODIES`, every one since si#400 4a):
    the task references `simplon.catalogue.<command>` instead, the one source of its body and ports (si#344 C.2).
`cd: default:` IS exported, as `Product.default` - the name as written, not a reference to one of
`Product.environments`, because a loadable manifest may name none (simplon's own: `default: dev`, no
matrix); whether it names a real one stays `environments.parse_data`'s verdict at run time.

Every ModelExportError is a DIAGNOSIS (CLAUDE.md's first kind): the manifest loaded, and the model would
otherwise hold less than it does or something it does not. Each one names what it cannot hold - two
names that mangle alike, a group named like a prefixed child, a member that resolves to no one command,
a group in no area, a matrix or an `artifacts:` that is not a mapping, or an entry without a kind. Today they
fire at RUN time of an opt-in command (`support manifest model`) and are outside the refusal census, which counts
what refuses on the way from a manifest to a decision. Once parts B/C generate from this model they sit
on that load path, and each needs a census entry then.
"""
from __future__ import annotations

from collections.abc import Mapping

from simplon.model.artifactschema import BODIES
from simplon.manifest import yamlwords
from simplon.manifest.environments import matrix_section
from simplon.model.work import AggregateTask, ReleaseTask, Task, mangle
from simplon.manifest.load import Manifest
from simplon.manifest.modelschema import KINDS

#: The top-level sections the kernel reads - exactly `test_refusal_census.sections_read()`, typed once
#: (`src/firn/` and `firn.toml` are no part of the `simplon` package, so `manifest.firn` is not something it can read at
#: run time. The wheel does not carry it either: si#378 excluded it after namespace discovery had shipped
#: it as a top-level `firn/`, and `test_wheel.py` holds the wheel to `simplon` alone).
#: Typed, so held twice: `test_firn_manifest_coverage` checks it against the census and against the
#: Product's properties, which is what keeps the three copies one statement. `product:` is not here: it
#: is the Product resource's own key, and no reader of the kernel's reads it as a section.
KERNEL_SECTIONS: tuple[str, ...] = (
    "artifacts", "assets", "build", "carriers", "cd", "ci", "claude", yamlwords.BODIES, "deploy", "doctoolchain_version",
    "env_var", "generate", "generated", "gh", "handoffs", "instance", "lab_egress", "layout", "merge", "nexus", "node",
    "output", "releases", "runner", "sources", "suites", "support", "system_packages", "taxonomy",
    "toolchains", "tracker", "website", "workflows",
)

#: Sections the bridge models as structure rather than as a section class of their own.
_STRUCTURE = frozenset({"ci", "cd", "support", yamlwords.BODIES, "artifacts"})
_AREAS = ("ci", "cd", "support")


def section_class(section: str) -> str:
    """The M2 class of one kernel section (si#1021): its key in PascalCase, `lab_egress` -> `LabEgress`. Every
    section has one in manifest.firn, extending `KernelSection`, so the name is derived rather than listed."""
    return "".join(part[:1].upper() + part[1:] for part in mangle(section).split("_"))


class ModelExportError(ValueError):
    """A manifest the bridge cannot write as a model without losing something."""


def _q(text: str) -> str:
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


class _Names:
    """One OWNER's children, whatever property holds them: mangled name -> original, refusing two
    originals on one name. Per owner and not per property, because that is firn's namespace."""

    def __init__(self, owner: str) -> None:
        self.owner = owner
        self.seen: dict[str, str] = {}

    def __call__(self, original: str, prefix: str = "") -> str:
        # Every call names a NEW child (a command is named once per `task:`, each other child once), so any
        # repeat is two resources on one name - the same original included: a group `build` and a
        # section `build` passed a guard that only compared originals, and firn said E001.
        name = prefix + mangle(original)
        if name in self.seen:
            raise ModelExportError(
                f"{self.owner}: '{self.seen[name]}' and '{original}' are both '{name}' as a firn name, "
                f"and firn would merge them into one resource - rename one of them")
        self.seen[name] = original
        return name


def _joined(body: list[str]) -> list[str]:
    """`body` with neighbouring assignments to one property written as one, `depends_on = a, b`: firn's canonical
    form, which `firn verify` holds every model file to (si#1242). A nested block's lines are indented, so none
    of them is taken for an assignment of this block."""
    out: list[str] = []
    last = ""
    for line in body:
        name, assigns, value = line.partition(" = ")
        prop = name if assigns and name.isidentifier() else ""
        if prop and prop == last:
            out[-1] += f", {value}"
        else:
            out.append(line)
        last = prop
    return out


def _block(head: str, body: list[str]) -> list[str]:
    return [head + " {", *("  " + line for line in _joined(body)), "}"]


def _tree(manifest: Manifest) -> dict[str, dict]:
    """`manifest.groups` as nesting, in declaration order: `support.git` is `git` inside `support`. A
    parent with no commands of its own still gets its node, so no subtree is dropped."""
    root: dict[str, dict] = {}
    for path in manifest.groups:
        node = root
        for part in path.split("."):
            node = node.setdefault(part, {})
    return root


class _Export:
    def __init__(self, manifest: Manifest, product: str, document: Mapping[str, object]) -> None:
        self.manifest = manifest
        self.document = document
        self.product = product
        self.root = f"product.{mangle(product)}.{mangle(product)}"
        self.names = _Names(f"product '{product}'")
        self.paths: dict[str, str] = {}   # dotted group path -> firn path below the Product
        self.commands: dict[str, tuple[str, str, tuple]] = {}   # command -> (firn name, impl, ports), first use first

    def area(self, group: str) -> str:
        area = self.manifest.area_of(group)
        if area is None and group.split(".", 1)[0] != "support":
            # area_of answers None for support AND for a group outside every area; only the first is
            # support, and calling the second support would be a model that is wrong without failing
            raise ModelExportError(f"group '{group}' stands in no area (ci, cd or support)")
        return area or "support"

    def name_groups(self, tree: dict, prefix: str, owner: _Names, at: str) -> None:
        """Name every group and command first, so a `member` can point forward."""
        for part, children in tree.items():
            path = f"{prefix}{part}"
            firn = f"{at}.{owner(part)}"
            self.paths[path] = firn
            inner = _Names(f"group '{path}'")
            for name in self.manifest.groups.get(path, ()):
                inner(name)
            self.name_groups(children, f"{path}.", inner, firn)

    def group(self, part: str, children: dict, path: str, head: str) -> list[str]:
        body = [f"key = {_q(part)}", f"area = simplon.pipeline.Area.{self.area(path)}"]
        for name in self.manifest.groups.get(path, ()):
            body += self.task(path, name)
        for sub, grandchildren in children.items():
            body += self.group(sub, grandchildren, f"{path}.{sub}",
                               f"group {self.paths[f'{path}.{sub}'].rsplit('.', 1)[1]}")
        return _block(f"{head} typeOf simplon.pipeline.Group", body)

    def depends_on(self, group: str, name: str, deps: tuple[str, ...]) -> list[str]:
        out: list[str] = []
        for dep in deps:
            # the kernel's own resolution: a dependency is one command's plan word (rule 4, #895, si#580)
            path = self.manifest.path_by_name(dep)
            if path is None:
                raise ModelExportError(
                    f"task '{group}.{name}': member '{dep}' is not one unambiguous task")
            owner, _, member = path.rpartition(".")
            out.append(f"depends_on = {self.paths[owner]}.{mangle(member)}")
        return out

    def task(self, group: str, name: str) -> list[str]:
        spec = self.manifest.spec_for(group, name)
        body = [f"key = {_q(name)}"]
        if isinstance(spec, AggregateTask):
            body += self.depends_on(group, name, spec.depends_on)
            kind = "AggregateTask"
            if isinstance(spec, ReleaseTask):
                bundle = spec.release
                # A release aggregate COMPOSES its bundle (ReleaseTask.release, spec C.4), so the bundle
                # is not among the Product's artifacts (`artifacts` skips it) and its path is
                # <this command>.a_<bundle>, not {self.root}.a_<bundle>. Nothing references a bundle in
                # C.3; the first command that consumes one has to name that composed path.
                kind = "ReleaseTask"
                body += _block(f"release a_{mangle(bundle)} typeOf {self.kind(bundle)}",
                               self.artifact_fields(bundle))
        else:
            assert isinstance(spec, Task), spec  # the loader builds no third kind
            if spec.command in BODIES:
                # a catalogue command: since si#400 4a the model carries all of them, ported or not, so it is
                # referenced and never re-declared (si#344 C.2)
                body.append(f"command = simplon.catalogue.{mangle(spec.command)}")
            else:
                if spec.command not in self.commands:
                    self.commands[spec.command] = (self.names(spec.command, "t_"), spec.impl, spec.ports)
                body.append(f"command = {self.root}.{self.commands[spec.command][0]}")
            for key, side in (("produces", spec.produces), ("consumes", spec.consumes)):
                body += [f"{key} = {self.root}.a_{mangle(artifact)}" for names in side.values() for artifact in names]
            body += self.depends_on(group, name, spec.depends_on)    # si#1126: a leaf that plans
            kind = "Task"
        return _block(f"task {mangle(name)} typeOf simplon.pipeline.{kind}", body)

    def groups(self) -> list[str]:
        tree = _tree(self.manifest)
        self.name_groups(tree, "", self.names, self.root)
        by_area: dict[str, list[str]] = {area: [] for area in _AREAS}
        for part, children in tree.items():
            area = self.area(part)
            by_area[area] += self.group(part, children, part, f"{area} {self.paths[part].rsplit('.', 1)[1]}")
        return [line for area in _AREAS for line in by_area[area]]

    def command_lines(self) -> list[str]:
        lines: list[str] = []
        for command, (name, impl, ports) in self.commands.items():
            body = [f"key = {_q(command)}", f"body = {_q(impl)}"]
            for port in ports:
                fields = [f"accepts = {KINDS[port.accepts]}"]
                if port.param:
                    fields.append(f"param = {_q(port.param)}")
                body += _block(f"{port.direction} {mangle(port.name)} typeOf simplon.pipeline.Port", fields)
            lines += _block(f"commands {name} typeOf simplon.pipeline.ProductCommand", body)
        return lines

    def environments(self, document: Mapping[str, object]) -> list[str]:
        matrix = matrix_section(document)
        envs = {} if matrix["environments"] is None else matrix["environments"]
        default = matrix["default"]
        if not isinstance(envs, Mapping):
            raise ModelExportError(f"cd: environments is a {type(envs).__name__}, not a mapping")
        names = {str(env): self.names(str(env), "e_") for env in envs}
        # `cd: default:` as the manifest WRITES it, a name and not a reference to an Environment: `load`
        # does not hold it to the matrix (`environments.parse_data` does, when a run first resolves an
        # environment), and simplon's own manifest says `default: dev` with no matrix at all - so a
        # reference would refuse the kernel's own model, and dropping the line would be a model quietly
        # smaller than its manifest
        lines = [] if default is None else [f"default = {_q(str(default))}"]
        order = list(names.items())
        for index, (env, name) in enumerate(order):
            body = [f"key = {_q(env)}"]
            if index + 1 < len(order):
                body.append(f"next = {self.root}.{order[index + 1][1]}")
            lines += _block(f"environments {name} typeOf simplon.pipeline.Environment", body)
        return lines

    def main_queue(self) -> list[str]:
        """`ci: main_queue:` (si#1075) as written, a word `load` has held to `MAIN_QUEUES`; nothing when unwritten."""
        return [f"main_queue = {_q(self.manifest.main_queue)}"] if self.manifest.main_queue else []

    def trigger(self) -> list[str]:
        """`ci: trigger:` (si#1058) as written, a word `load` has held to `TRIGGERS`; nothing when unwritten."""
        return [f"trigger = {_q(self.manifest.trigger)}"] if self.manifest.trigger else []

    def take_over(self) -> list[str]:
        """`ci: take_over:` (si#1436); nothing when it is off, which is what an unwritten key says."""
        return ["take_over = true"] if self.manifest.take_over else []

    def prepare(self) -> list[str]:
        """`ci: prepare:` (si#992), one reference per command in the order written. `load` resolved every entry
        against the merged tree, so each names a group `name_groups` has already given a path."""
        lines: list[str] = []
        for words in self.manifest.prepare:
            group, _, name = words.rpartition(" ")
            lines.append(f"prepare = {self.paths[group.replace(' ', '.')]}.{mangle(name)}")
        return lines

    def artifacts(self, document: Mapping[str, object]) -> list[str]:
        # Each entry with the kind it DECLARES (si#344 B2) - `load` has held every kind to the catalogue
        # before the bridge runs, so the kind is a class of simplon.vocabulary - and its `path:` when it has
        # one. `registry:` stays out: no reader of this export needs it yet.
        lines: list[str] = []
        entries = document.get("artifacts")
        if entries is None:
            return lines
        if not isinstance(entries, Mapping):
            raise ModelExportError(f"artifacts: is a {type(entries).__name__}, not a mapping")
        # The class IS the kind (si#647). A `release` entry an aggregate NAMES is composed inside
        # that aggregate (`command`), so it is skipped here - firn would otherwise hold it twice. One no
        # aggregate names is the Product's like any other: si#486 measured the skip keyed on the KIND
        # dropping it from the model without a word - a `github-release` a leaf produces, and a plain
        # `release` declared ahead of the aggregate that will name it.
        composed = {spec.release for members in self.manifest.tasks.values()
                    for spec in members.values() if isinstance(spec, ReleaseTask)}
        for entry in entries:
            kind = self.kind(str(entry))
            if entry in composed:
                continue
            lines += _block(f"artifacts {self.names(str(entry), 'a_')} typeOf {kind}",
                            self.artifact_fields(str(entry)))
        return lines

    def entry(self, name: str) -> Mapping[str, object]:
        """One `artifacts:` entry as the document has it, empty when it holds none."""
        entries = self.document.get("artifacts")
        body = entries.get(name) if isinstance(entries, Mapping) else None
        return body if isinstance(body, Mapping) else {}

    def kind(self, name: str) -> str:
        """The class of one `artifacts:` entry: the kind it DECLARES."""
        kind = self.entry(name).get("kind")
        if not isinstance(kind, str) or kind not in KINDS:
            raise ModelExportError(f"artifacts: {name} declares no kind the model can name")
        return KINDS[kind]

    def artifact_fields(self, entry: str) -> list[str]:
        """The lines one `artifacts:` entry carries, wherever it is composed: its key and its `path:` when it has
        one."""
        fields = [f"key = {_q(entry)}"]
        path = self.entry(entry).get("path")
        if isinstance(path, (str, int, float)) and not isinstance(path, bool):
            fields.append(f"path = {_q(str(path))}")  # a number is the text of its digits, as the readers take it
        return fields

    def sections(self, document: Mapping[str, object], kernel_sections: frozenset[str]) -> list[str]:
        lines: list[str] = []
        for key in document:
            key = str(key)
            if key in ("product", yamlwords.KEY) or key in _STRUCTURE:
                continue
            if key in kernel_sections:
                head = f"{mangle(key)} {self.names(key, 's_')} typeOf simplon.manifest.{section_class(key)}"
            else:
                head = f"data {self.names(key, 'd_')} typeOf simplon.manifest.ProductData"
            lines += _block(head, [f"key = {_q(key)}"])
        return lines


def export(manifest: Manifest, document: Mapping[str, object], product: str,
           kernel_sections: frozenset[str] | tuple[str, ...]) -> str:
    """The complete text of one product's M1 `.firn` file, in package `product.<mangle(product)>`.

    `document` is the YAML the manifest was loaded from (sections the Manifest does not carry are read
    off it), and `kernel_sections` decides which of its top-level keys are the kernel's and which are
    the product's own data - `KERNEL_SECTIONS` in every real call."""
    run = _Export(manifest, product, document)
    body = [f"key = {_q(product)}"]
    body += run.groups()   # first: names the commands the tasks run
    body += run.command_lines()
    body += run.environments(document)
    body += run.prepare()
    body += run.main_queue()
    body += run.trigger()
    body += run.take_over()
    body += run.artifacts(document)
    body += run.sections(document, frozenset(kernel_sections))
    lines = [
        f"// GENERATED by `support manifest model` from {product}.yaml (si#346). Do not edit; regenerate.",
        f"package product.{mangle(product)}",
        "",
        *_block(f"{mangle(product)} typeOf simplon.manifest.Product", body),
    ]
    return "\n".join(lines) + "\n"
