"""Port bindings (si#344 C.2): a command binds its task's ports with `produces:` and `consumes:`.

A port is `artifactschema.Port`. A catalogue task's ports come from the model (`PORTS`, generated, si#344
C.1); a product task's come from its own `input:`/`output:`. A port with a `param:` hands the bound
artifact's NAME to that body parameter - the only way an artifact reaches a body (spec C.1) - so the
loader writes the binding into the command's `with:`. A port without one is checked and modelled only.

`with: { name: X }` alone, on the parameter a port binds, is read as that port's binding (decided
2026-10-14, si#344): the rules see an unmigrated manifest too, and `simplon manifest migrate` rewrites it.
"""
from __future__ import annotations

import posixpath
from collections.abc import Mapping
from typing import TYPE_CHECKING

from simplon.manifest import artifactsection

from simplon.model import artifactschema
from simplon.model.artifactschema import PORTS, Port
from simplon.model.command import AggregateCommand, Command, ReleaseCommand, TaskCommand
from simplon.kernel.plan import PlanNode, parallel_siblings, schedule_of

if TYPE_CHECKING:
    from simplon.manifest.load import Manifest

#: The command key that binds each direction's ports.
SIDE = {"output": "produces", "input": "consumes"}

#: si#1016: the tasks whose body writes (`image.build`) or pushes (`image._release_archive`) the OCI index archive of
#: the image on their `image` port, and refuses an `archive` beside an image without `platforms:` at run time - a
#: single-platform build makes no index. Refused here at load, before a green generation.
INDEX_ARCHIVE = ("build:image", "release:image")


def of(ref: str, product_tasks: Mapping[str, object]) -> tuple[Port, ...]:
    """The ports of the task a command's `task:` names: the model's for a coordinate, the task's own
    `input:`/`output:` for a product task."""
    if ":" in ref:
        return PORTS.get(ref, ())
    spec = product_tasks.get(ref)
    return declared(ref, spec) if isinstance(spec, Mapping) else ()


#: The catalogue task whose input port a manifest SECTION binds, and never `consumes:` (si#435, decided
#: 2026-10-15): `deploy:up`'s `source` is what `deploy: source:` already names, so a `consumes:` beside it
#: would be a second statement of one fact.
SECTION_BOUND: dict[str, str] = {"deploy:up": "source"}


def section_bound(document: Mapping[str, object]) -> dict[str, str]:
    """{coordinate: artifact} for each SECTION_BOUND task whose section names an artifact. A section that names
    none binds nothing: `deploy:up` refuses that itself when it runs (`deployment.source_of`), as before."""
    # Literal keys, as `deployment.source_of` reads them: the refusal census resolves a section by its literal.
    deploy = document.get("deploy")
    source = deploy.get("source") if isinstance(deploy, Mapping) else None
    name = source.get("artifacts") if isinstance(source, Mapping) else None
    return {"deploy:up": name.strip()} if isinstance(name, str) and name.strip() else {}


#: The catalogue task whose input port the ENTRY bound to another of its ports binds (si#343, decided
#: 2026-10-15): (the port whose artifact's entry is read, the port bound from it). `build:image`'s `file` is
#: each `kind: file` its image's own `contexts:` names - a `consumes:` beside it would be a second statement.
ENTRY_BOUND: dict[str, tuple[str, str]] = {"build:image": ("image", "file")}


def entry_bound(document: Mapping[str, object]) -> dict[str, tuple[str, ...]]:
    """{artifact: the `kind: file` entries its `contexts:` names}, for each entry that names one. A name that is
    no entry, or an entry of another kind, binds nothing here: `tasks.image` answers it when it builds."""
    # Literal keys, as `tasks.image` reads them: the refusal census resolves a section by its literal.
    section = document.get("artifacts")
    if not isinstance(section, Mapping):
        return {}
    out: dict[str, tuple[str, ...]] = {}
    for name, body in section.items():
        contexts = body.get("contexts") if isinstance(body, Mapping) else None
        if not isinstance(contexts, list):
            continue
        files = tuple(c.strip() for c in contexts if isinstance(c, str) and _is_file(section.get(c.strip())))
        if files:
            out[str(name)] = files
    return out


#: The catalogue task whose output port hands the body the PATH its artifact's entry names, and not the artifact's name
#: (si#1418): (the port, the parameter). The page's place then stands once, in `artifacts:`. NOT the port's `param`: a
#: `with:` value on that is read as an artifact's name, and `with: { output: <path> }` is how every product pins a page.
PATH_BOUND: dict[str, tuple[str, str]] = {"docs:reference": ("page", "output"), "docs:acceptance": ("page", "output")}


def entry_paths(document: Mapping[str, object]) -> dict[str, str]:
    """{artifact: its `path:`} for each entry, "" for an entry that names none."""
    section = document.get("artifacts")
    if not isinstance(section, Mapping):
        return {}
    return {str(name): path.strip() if isinstance(path := body.get("path"), str) else ""
            for name, body in section.items() if isinstance(body, Mapping)}


def _is_file(body: object) -> bool:
    return isinstance(body, Mapping) and artifactsection.accepts(
        artifactsection.REFINES, "file", str(body.get("kind", "")))


#: What a port declaration takes.
_PORT_KEYS = ("accepts", "param")


def declared(task: str, spec: Mapping[str, object]) -> tuple[Port, ...]:
    """A product task's own `input:` and `output:` (si#344 C.2) as Ports, inputs first. The shape only:
    which kinds exist is the catalogue's, and `check` holds `accepts:` to it."""
    out: list[Port] = []
    seen: dict[str, str] = {}
    for direction in ("input", "output"):
        raw = spec.get(direction)
        if raw is None:
            continue
        if not isinstance(raw, Mapping):
            raise ValueError(
                f"task '{task}' declares `{direction}:` as {type(raw).__name__}, not a mapping of port name to "
                f"port: `{direction}: {{ <port>: {{ accepts: <kind>, param: <parameter> }} }}`")
        for key, body in raw.items():
            name = str(key)
            if not isinstance(body, Mapping):
                raise ValueError(
                    f"task '{task}' port '{name}' is not a mapping: it takes `accepts:` and optionally `param:`")
            unknown = sorted(str(k) for k in body if k not in _PORT_KEYS)
            if unknown:
                raise ValueError(
                    f"task '{task}' port '{name}' declares unknown key `{unknown[0]}:` - a port takes "
                    f"{', '.join(_PORT_KEYS)}")
            accepts, param = body.get("accepts"), body.get("param", "")
            if not isinstance(accepts, str) or not accepts.strip():
                raise ValueError(
                    f"task '{task}' port '{name}' declares no `accepts:` - name the kind of artifact it takes")
            if not isinstance(param, str):
                raise ValueError(
                    f"task '{task}' port '{name}': `param:` is the name of a body parameter, written as text")
            if name in seen:
                raise ValueError(
                    f"task '{task}' declares port '{name}' as an {seen[name]} and an {direction}: a port name "
                    f"says which port a command binds, so it names one")
            seen[name] = direction
            out.append(Port(name, direction, accepts.strip(), param.strip(), ()))
    return tuple(out)


def bindings(where: str, ref: str, spec: Mapping[str, object],
             ports: tuple[Port, ...]) -> dict[str, dict[str, tuple[str, ...]]]:
    """The command's `produces:` and `consumes:` as {key: {port: (artifact, ...)}}, each port one of
    `ports` on the side its key binds (rule 4)."""
    out: dict[str, dict[str, tuple[str, ...]]] = {"produces": {}, "consumes": {}}
    for direction, key in SIDE.items():
        raw = spec.get(key)
        if raw is None:
            continue
        if not isinstance(raw, Mapping):
            raise ValueError(
                f"command '{where}' declares `{key}:` as {type(raw).__name__}, not a mapping. `{key}:` binds "
                f"a port to an artifact: `{key}: {{ <port>: <artifact> }}`")
        offered = {p.name: p for p in ports if p.direction == direction}
        for name, value in raw.items():
            port = offered.get(str(name))
            if port is None:
                raise ValueError(
                    f"command '{where}' binds `{key}: {name}`, and task '{ref}' has no {direction} port "
                    f"'{name}' - its {direction} ports: {', '.join(sorted(offered)) or 'none'}")
            out[key][port.name] = _artifacts(where, key, port, value)
    return out


def _artifacts(where: str, key: str, port: Port, value: object) -> tuple[str, ...]:
    if isinstance(value, str) and value.strip():
        return (value.strip(),)
    if key == "consumes" and isinstance(value, list) and value \
            and all(isinstance(item, str) and item.strip() for item in value):
        if port.param:
            raise ValueError(
                f"command '{where}' binds port '{port.name}' to a list, and that port hands ONE artifact's "
                f"name to `{port.param}` - bind one artifact")
        return tuple(item.strip() for item in value)
    raise ValueError(
        f"command '{where}' binds port '{port.name}' to {value!r}: `{key}:` names an artifact"
        + (", or a list of them on a port without `param:`" if key == "consumes" else ""))


def check(manifest: "Manifest", declared: Mapping[str, "artifactsection.Declared"],
          kinds: Mapping[str, str], release_commands: Mapping[str, str] | None = None) -> None:
    """Load rules 1, 2, 3 and 5 (spec C.5, si#344 C.2) over the loaded manifest, all four diagnosis; then
    the test-result rules (si#344 C.3, `_check_results`)."""
    producers: dict[str, list[str]] = {}
    consumers: list[tuple[str, str]] = []
    for group, members in manifest.commands.items():
        for name, spec in members.items():
            where = f"{group} {name}"
            if isinstance(spec, ReleaseCommand):
                producers.setdefault(spec.release, []).append(where)
                continue
            if not isinstance(spec, TaskCommand):
                continue
            if not spec.task:
                for artifact in (a for names in spec.produces.values() for a in names):
                    producers.setdefault(artifact, []).append(where)
                continue
            for port in spec.ports:
                if port.accepts not in kinds:
                    raise ValueError(
                        f"command '{where}': port '{port.name}' of task '{spec.task}' accepts '{port.accepts}', "
                        f"which is no kind the catalogue declares - it declares: {', '.join(kinds)}")
            for key, side in (("produces", spec.produces), ("consumes", spec.consumes)):
                for port_name, artifacts in side.items():
                    port = next(p for p in spec.ports if p.name == port_name)
                    for artifact in artifacts:
                        if artifact not in declared:
                            raise ValueError(
                                f"command '{where}' binds '{artifact}' to port '{port_name}', and `artifacts:` "
                                f"declares no '{artifact}' - declare it there with its `kind:`")
                        kind = declared[artifact].kind
                        if not artifactsection.accepts(kinds, port.accepts, kind):
                            raise ValueError(
                                f"command '{where}' binds '{artifact}', a `{kind}`, to port '{port_name}', which "
                                f"accepts `{port.accepts}` and the kinds that refine it")
                        if key == "produces":
                            producers.setdefault(artifact, []).append(where)
                        else:
                            consumers.append((where, artifact))
            _check_has_a_registry(where, spec, declared)
            _check_index_archive(where, spec, declared)
    for where, artifact in consumers:
        if artifact not in producers and not declared[artifact].registry:
            raise ValueError(
                f"command '{where}' consumes '{artifact}', and no command produces it - produce it with a "
                f"command, or give it a `registry:` it is fetched from")
    for group, members in manifest.commands.items():
        for name, spec in members.items():
            if isinstance(spec, AggregateCommand) or (isinstance(spec, TaskCommand) and spec.depends_on):
                _check_plan(manifest, f"{group} {name}", manifest.plan_tree_for(name, group=group))
    _check_bundles(manifest, declared, kinds)
    _check_advisory_consumed(manifest)
    _check_plan_order(manifest)
    _check_release_first(manifest, release_commands or {})
    about = _check_results(manifest, declared, kinds)
    _check_release(manifest, declared, kinds, about)


def _check_has_a_registry(where: str, spec: TaskCommand, declared: Mapping[str, "artifactsection.Declared"]) -> None:
    """si#1056: a `release:image` of an entry that has a `local:` name and no `registry:` has nowhere to publish to. Its
    body refuses that too, and on a release after the tag is cut. A DIAGNOSIS."""
    for image in spec.consumes.get("image", ()) if spec.task == PUBLISHES_THE_IMAGE_COORDINATE else ():
        if declared[image].local and not declared[image].registry:
            raise ValueError(
                f"command '{where}' publishes '{image}', which has only a `local:` name: that is a tag in the docker daemon "
                f"that built it, and no registry. Give `{artifactsection.SECTION}.{image}` its `registry:` and "
                f"`repository:` beside `local:`, or take the command out")


def _check_index_archive(where: str, spec: TaskCommand, declared: Mapping[str, "artifactsection.Declared"]) -> None:
    """si#1016: an `archive` bound beside an image that declares no `platforms:`, on a task of `INDEX_ARCHIVE`, is
    refused - its body would refuse it at run time, after a generation that was green."""
    if spec.task not in INDEX_ARCHIVE:
        return
    bound = {**spec.consumes, **spec.produces}
    for archive in bound.get("archive", ()):
        for image in bound.get("image", ()):
            if not declared[image].platforms:
                raise ValueError(
                    f"command '{where}' binds '{archive}' to port 'archive', and its image '{image}' declares no "
                    f"`platforms:` - a single-platform build makes no index to archive, so `{spec.task}` refuses it "
                    f"at run time. Declare the platforms it is built for on `{artifactsection.SECTION}.{image}` "
                    f"(`platforms: [linux/amd64]`), or drop the `archive:` binding")
    # si#1094: a build `with:` pinned to one platform of several writes no archive - `image._build_platforms` says
    # so and exits 0 - so the binding means nothing and the push that reads it fails, a job later. A pin to the one
    # platform the image declares narrows nothing and archives. `ci: { params: }` narrows ci.yml's run alone
    # (simplon's own `build image`), and stays allowed.
    pinned = spec.with_.get("platform")
    if spec.task == "build:image" and pinned:
        for archive in spec.produces.get("archive", ()):
            image = next(iter(spec.produces.get("image", ())), "its image")
            if image in declared and declared[image].platforms == (str(pinned),):
                continue
            raise ValueError(
                f"command '{where}' binds '{archive}' to port 'archive', and its `with:` pins `platform: {pinned}` - "
                f"a build of one platform writes no archive (it says so and exits 0), so the push that reads "
                f"'{archive}' would find nothing. Bind the archive on a command that builds every platform "
                f"'{image}' declares, and narrow ci.yml's build with `ci: {{ params: {{ platform: {pinned} }} }}` "
                f"instead of `with:`")


def _check_bundles(manifest: "Manifest", declared: Mapping[str, "artifactsection.Declared"],
                   kinds: Mapping[str, str]) -> None:
    """Rule 8 (spec C.4, C.5): only an aggregate under `ci: release:` names an output, exactly one, of kind
    `release`; it sets `stop_on_failure: true`, so a failed member stops the plan; no member produces its
    bundle; and its plan cuts no `release:tag` before a publish member - unless it plans
    `release:github-publish`, which then comes after every publish member and the tag (si#489). A publish member is one whose
    task takes evidence - an input port accepting `test-result` - so the set is derived, not listed.

    The two orders a run would refuse whatever the command's kind - the tag after `release:github-publish`, and a
    `build:image-file` handed the tag before the `release:image` it reads - are `_check_plan_order`'s, which holds
    every command that plans (si#1181, si#1182)."""
    for group, members in manifest.commands.items():
        for name, spec in members.items():
            if not isinstance(spec, ReleaseCommand):
                continue
            where = f"{group} {name}"
            # Where a release aggregate may stand and its shape - exactly one output, `release` - are
            # `manifest._command`'s, placement first: a `ReleaseCommand` holds its one bundle by name and
            # cannot carry a map it would have to refuse (si#400 4d).
            bundle = spec.release
            if bundle not in declared:
                raise ValueError(
                    f"aggregate '{where}' names the bundle '{bundle}', and `artifacts:` declares no "
                    f"'{bundle}' - declare it with `kind: release`")
            if not artifactsection.accepts(kinds, "release", declared[bundle].kind):
                raise ValueError(
                    f"aggregate '{where}' names '{bundle}', a `{declared[bundle].kind}`, as its release - the "
                    f"bundle is a `kind: release`")
            if not spec.stop_on_failure:
                raise ValueError(
                    f"aggregate '{where}' names a release and leaves `stop_on_failure` false - without it a "
                    f"failed publish leaf does not stop the plan, so the tag ordered last would still be cut; "
                    f"set `stop_on_failure: true`")
            plan = manifest.plan_for(name, group=group)
            # `plan_for` names leaves only, so every one is a task command; the narrowing says so to the reader.
            specs = [s if isinstance(s := manifest.spec_by_name(step), TaskCommand) else None for step in plan]
            # THE AGGREGATE MAKES ITS BUNDLE (si#489, Marco 2026-10-17): no member produces it. `github-release`
            # refines `release`, so a member's GitHub Release could be named as the bundle too - and the model
            # export then composed it inside the aggregate while the member still pointed at the Product's own
            # (measured on si#486, pinned there as a strict xfail).
            for step, s in zip(plan, specs):
                if s and any(bundle in names for names in s.produces.values()):
                    raise ValueError(
                        f"aggregate '{where}' names '{bundle}' as its bundle, and its member '{step}' produces "
                        f"'{bundle}' - the aggregate makes its bundle; give the member's output an artifact of "
                        f"its own")
            publishes = [at for at, s in enumerate(specs)
                         if s and any(p.direction == "input" and p.accepts == "test-result" for p in s.ports)]
            announces = [at for at, s in enumerate(specs) if s and s.task == "release:github-publish"]
            if announces:
                # WITH A DRAFT RELEASE THE PUBLISHED RELEASE IS THE PUBLIC STATEMENT, not the tag (si#489,
                # si#463 decision A): the tag may be pushed before the image, and the publish comes after every
                # push it announces - and after the tag, which `release:github-publish` needs on origin.
                first = min(announces)
                for at, (step, s) in enumerate(zip(plan, specs)):
                    if at <= first or s is None:
                        continue
                    if at in publishes:
                        raise ValueError(
                            f"aggregate '{where}' plans '{step}' after '{plan[first]}' - with a draft release the "
                            f"published release is the public statement, and it would announce a push that has "
                            f"not happened; list every publish before it in `depends_on`")
                # The tag after the publish is `_check_plan_order`'s, over every command that plans (si#1181).
                continue
            for at, (step, s) in enumerate(zip(plan, specs)):
                if s and s.task == "release:tag" and publishes and at < max(publishes):
                    raise ValueError(
                        f"aggregate '{where}' plans '{step}' before '{plan[max(publishes)]}' - a tag cut before "
                        f"the push it announces is a public statement that is false if the push fails; list "
                        f"the tag after every publish in `depends_on`")


#: si#1182: the task that, handed a tag, reads only the image published under it (`imagefile.extract`), and the
#: parameter and value that make it read this checkout's build instead (`imagefile.SOURCE_LOCAL`).
READS_THE_PUBLISHED_COORDINATE = "build:image-file"
PUBLISHES_THE_IMAGE_COORDINATE = "release:image"
READS_THE_BUILD = ("source", "local")


def _check_plan_order(manifest: "Manifest") -> None:
    """Two orders a plan cannot run in, decided over every command that plans - a release aggregate, any other
    aggregate and a leaf that plans (si#1126) - because the run refuses them whatever the planning command is.
    Both DIAGNOSIS: the release is red on every real run, and the refused manifest had no working reading.

    - si#489, widened by si#1181: `release:tag` after `release:github-publish`. The publish refuses a tag origin
      does not carry, so the release never publishes. A leaf that plans runs its own task last, so a fold of
      `release:tag` over a plan holding the publish is always in this order, and the way out is the two-word form.
    - si#1182: a `build:image-file` handed the tag before the `release:image` of the image it consumes. With a tag
      it reads only the published image (`imagefile`, "WHERE IT READS FROM"), and nothing is published yet. The
      tag is handed where the command `passes: [tag]`, and always to a release aggregate, whose derived release.yml
      binds the version to every leaf that takes it unpinned. A `with:` that pins `tag` (another version, perhaps
      published already) or `source: local` (this checkout's build) reads something that is there."""
    for group, members in manifest.commands.items():
        for name, spec in members.items():
            if not isinstance(spec, (AggregateCommand, TaskCommand)) or not spec.depends_on:
                continue
            words = f"{group.replace('.', ' ')} {name}"
            kind = "command" if isinstance(spec, TaskCommand) else "aggregate"
            plan = manifest.plan_for(name, group=group)
            specs = [s if isinstance(s := manifest.spec_by_name(step), TaskCommand) else None for step in plan]
            announces = [at for at, s in enumerate(specs) if s and s.task == "release:github-publish"]
            for at, (step, s) in enumerate(zip(plan, specs)):
                if announces and at > min(announces) and s and s.task == "release:tag":
                    folded = (" - a leaf that plans runs its own task last, so put the tag on a command of its own "
                              "and list it before the publish in `depends_on`" if s is spec else
                              "; list the tag before it in `depends_on`")
                    raise ValueError(
                        f"{kind} '{words}' plans '{step}' after '{plan[min(announces)]}' - `release:github-publish` "
                        f"refuses a tag origin does not carry, so the release would never publish{folded}")
            handed = isinstance(spec, ReleaseCommand) or "tag" in spec.passes
            for at, (step, s) in enumerate(zip(plan, specs)):
                if not handed or s is None or s.task != READS_THE_PUBLISHED_COORDINATE or "tag" in s.with_ \
                        or s.with_.get(READS_THE_BUILD[0]) == READS_THE_BUILD[1]:
                    continue
                for image in s.consumes.get("image", ()):
                    later = next((plan[after] for after, pushed in enumerate(specs) if after > at and pushed
                                  and pushed.task == PUBLISHES_THE_IMAGE_COORDINATE
                                  and image in pushed.consumes.get("image", ())), None)
                    if later is not None:
                        raise ValueError(
                            f"{kind} '{words}' plans '{step}' before '{later}' - `{READS_THE_PUBLISHED_COORDINATE}` handed "
                            f"the tag reads only the image published under it, and '{later}' publishes '{image}' "
                            f"after it, so '{step}' finds nothing to read on every release. List '{step}' after "
                            f"'{later}' in `depends_on`, or pin `{READS_THE_BUILD[0]}: {READS_THE_BUILD[1]}` in its "
                            f"`with:` to copy from this checkout's build")


def _first_leaf_task(manifest: "Manifest", group: str, name: str) -> str | None:
    """The task of the first leaf `name`'s plan runs (depth-first, as `plan_for` orders it), or None for an
    empty plan or a leaf that is no task command. The generator lifts the first leaf of `_leaves`, which reads
    the same `plan_for` and only drops an entry that is no task command - one this rule has already refused,
    because its task is then None. So on every manifest that loads, the rule and the lift name the same leaf."""
    plan = manifest.plan_for(name, group=group)
    first = manifest.spec_by_name(plan[0]) if plan else None
    return first.task if isinstance(first, TaskCommand) else None


def _check_release_first(manifest: "Manifest", release_commands: Mapping[str, str]) -> None:
    """A dispatch release is checked before anything is cut (si#487, si#463 D3): every release aggregate (a
    ReleaseCommand, `release_commands` maps its words to its bundle) starts its plan with `release:check`.

    An EXPRESSION rule, of merged reach: it binds simplon's own release as it binds a product's. It forbids
    a dispatch release with no check, or with the check after a member that could already have acted on a
    version nobody validated. Since si#862 every ReleaseCommand derives release.yml, so the rule holds every
    one rather than the aggregate a `workflows: <name>: release:` named (that key is retired). Measured
    2026-11-25 over the reachable manifests: simplon's and firn's declare a ReleaseCommand, and both start
    with the check."""
    for words, bundle in release_commands.items():
        tokens = words.split()
        group, name = ".".join(tokens[:-1]), tokens[-1]
        first = _first_leaf_task(manifest, group, name)
        if first != "release:check":
            plan = manifest.plan_for(name, group=group)
            raise ValueError(
                f"the release aggregate '{words}' (it produces '{bundle}' and derives release.yml) starts its plan "
                f"with '{plan[0] if plan else '(nothing)'}' - a dispatch release is checked before anything is cut; "
                f'add `check: {{ task: "release:check" }}` and put it first in `depends_on`')


def _check_advisory_consumed(manifest: "Manifest") -> None:
    """si#1248 (Marco, 2026-12-18): no command that is not `advisory` consumes what an `advisory` one produces. A derived
    job tolerates the advisory leaf's red, so its consumer would run on a missing or stale file, and whatever that
    consumer decides - a release attaching it, a gate reading it - would rest on a verdict the run said it does not
    depend on. An EXPRESSION RULE: such a consumer would have run, differently. An advisory consumer is fine: its own
    red is tolerated too."""
    made = {artifact: f"{group} {name}" for group, members in manifest.commands.items()
            for name, spec in members.items() if isinstance(spec, TaskCommand) and spec.advisory
            for artifact in (a for names in spec.produces.values() for a in names)}
    for group, members in manifest.commands.items():
        for name, spec in members.items():
            if not isinstance(spec, TaskCommand) or spec.advisory:
                continue
            for artifact in (a for names in spec.consumes.values() for a in names):
                if artifact in made:
                    raise ValueError(
                        f"command '{group} {name}' consumes '{artifact}', which '{made[artifact]}' produces, and "
                        f"'{made[artifact]}' is `advisory`: a derived job does not depend on its verdict, so "
                        f"'{group} {name}' would run on what a red or skipped run left. Take `advisory` off "
                        f"'{made[artifact]}', or make '{group} {name}' advisory too")


def _bound(spec: Command | None, side: str) -> Mapping[str, tuple[str, ...]]:
    """A command's port bindings on one side (`produces` or `consumes`): a task command's own, and none for
    an aggregate or an absent command - an aggregate binds no port (si#400 4d reads only its own kind)."""
    if not isinstance(spec, TaskCommand):
        return {}
    return spec.produces if side == "produces" else spec.consumes


def check_notes_not_at_page(manifest: "Manifest", declared: Mapping[str, "artifactsection.Declared"],
                            page: object) -> None:
    """si#1137: no `release:notes` command produces into the file `releases: page:` names. The task overwrites
    its artifact's file, and with `source: page` it reads the page, so the hand-written sections would be
    replaced by one release's notes - which `test:release-notes` then refuses for every earlier release."""
    if not isinstance(page, str) or not page.strip():
        return
    for group, members in manifest.commands.items():
        for name, spec in members.items():
            if not isinstance(spec, TaskCommand) or spec.task != "release:notes":
                continue
            for artifact in (a for names in spec.produces.values() for a in names):
                path = declared[artifact].path if artifact in declared else ""
                if path and posixpath.normpath(path) == posixpath.normpath(page.strip()):
                    raise ValueError(
                        f"command '{group} {name}' writes the release notes to '{artifact}', whose `path: {path}` "
                        f"is the page `releases: page:` names: `release:notes` overwrites that file, so the "
                        f"hand-written notes would be replaced by what is written from them. Give the artifact a "
                        f"path of its own, e.g. build/release/notes.md")


def producers(manifest: "Manifest", artifact: str) -> tuple[tuple[str, str], ...]:
    """(group, name) of each command that produces `artifact`, in manifest order (si#494).

    The reverse lookup a refusal needs to name the PRODUCT's command rather than the catalogue coordinate it
    places: `with: { name: X }` is already read as the binding (`treeform._resolve_one`), so a `build:fetch`
    pinned to `gradle-dist` and one written `produces: { file: gradle-dist }` both answer here."""
    return tuple((group, name) for group, members in manifest.commands.items()
                 for name, spec in members.items()
                 if any(artifact in names for names in _bound(spec, "produces").values()))


def _check_plan(manifest: "Manifest", aggregate: str, tree: PlanNode) -> None:
    """Rule 1 per plan (decided 2026-10-14) and rule 5: one producer of an artifact in a plan, planned
    before every consumer of it there - and not beside it in a fan (si#419), which `depends_on` order
    cannot fix, so the fan is ruled on first."""
    plan = tuple(leaf.name for leaf in tree.leaves())
    made: dict[str, tuple[int, str]] = {}
    for at, step in enumerate(plan):
        spec = manifest.spec_by_name(step)
        for artifact in (a for names in _bound(spec, "produces").values() for a in names):
            if artifact in made:
                raise ValueError(
                    f"aggregate '{aggregate}' plans two producers of '{artifact}': '{made[artifact][1]}' and "
                    f"'{step}' - one plan builds an artifact once, so plan one of them")
            made[artifact] = (at, step)
    _check_fans(manifest, aggregate, tree, {artifact: step for artifact, (_, step) in made.items()})
    for at, step in enumerate(plan):
        spec = manifest.spec_by_name(step)
        for artifact in (a for names in _bound(spec, "consumes").values() for a in names):
            if artifact in made and made[artifact][0] > at:
                producer = made[artifact][1]
                raise ValueError(
                    f"aggregate '{aggregate}' plans '{step}' before '{producer}', and '{step}' consumes "
                    f"'{artifact}', which '{producer}' produces - list '{producer}' first in `depends_on`")


def _check_fans(manifest: "Manifest", aggregate: str, node: PlanNode, made: Mapping[str, str]) -> None:
    """Rule 5 inside a fan (si#419): a `parallel: true` aggregate starts its branches at once, so a
    consumer in one branch may run before the producer in another has written the artifact. What runs
    beside what is `plan.parallel_siblings` over `plan.schedule_of` - the runner's own answer, so this
    refuses exactly what the runner races. Children first, so the message names the innermost fan."""
    for child in node.children:
        _check_fans(manifest, aggregate, child, made)
    if not (isinstance(node.spec, (AggregateCommand, TaskCommand)) and node.spec.parallel):
        return
    leaves = [leaf.name for leaf in node.leaves()]
    for at, beside in sorted(parallel_siblings(schedule_of(node)).items()):
        spec = manifest.spec_by_name(leaves[at])
        for artifact in (a for names in _bound(spec, "consumes").values() for a in names):
            producer = made.get(artifact)
            if producer is not None and producer in (leaves[other] for other in beside):
                group, _, name = node.path.rpartition(".")
                raise ValueError(
                    f"aggregate '{aggregate}' runs '{leaves[at]}' beside '{producer}' under the `parallel: "
                    f"true` of '{f'{group} {name}' if group else name}', and '{leaves[at]}' consumes "
                    f"'{artifact}', which '{producer}' produces - a fan starts its branches at once, so "
                    f"'{leaves[at]}' may run before '{artifact}' is written; plan '{producer}' ahead of the "
                    f"fan, or drop `parallel:`")


#: The kinds a release produces about itself (si#344 C.3, decided 2026-10-14). The release rule asks for test
#: results about every OTHER artifact a release command consumes: the notes, the tag, the bundle and the
#: evidence itself are not what a release publishes. Matched by REFINEMENT, so `github-release` (which refines
#: `release`, si#486) is one too: the first command that consumes a GitHub Release is asked no test result
#: about it - recorded on si#449, whose package managers would be that consumer. `published` and `pushed` (si#916)
#: are the records a promotion writes of what it published; the next promotion consumes them for its order and
#: its input, and they are not what it publishes.
OWN_KINDS = ("test-result", "release-notes", "tag", "release", "published", "pushed")


def _top(group: str) -> str:
    return group.split(".", 1)[0]


def _under(manifest: "Manifest", group: str, phase: str) -> bool:
    """Whether `group` sits under `ci: <phase>:`."""
    return (manifest.area_of(group), _top(group)) == ("ci", phase)


def _check_results(manifest: "Manifest", declared: Mapping[str, "artifactsection.Declared"],
                   kinds: Mapping[str, str]) -> dict[str, set[str]]:
    """A produced test result has a `path:` and is produced under `ci: test:` (si#344 C.3). Returns what
    each artifact's test results are: artifact -> the results whose producer consumes it, an `advisory` producer's
    left out (si#1248: tolerated, so no evidence)."""
    about: dict[str, set[str]] = {}
    for group, members in manifest.commands.items():
        for name, spec in members.items():
            made = [a for names in _bound(spec, "produces").values() for a in names
                    if artifactsection.accepts(kinds, "test-result", declared[a].kind)]
            if not made:
                continue
            where = f"{group} {name}"
            for result in made:
                if not declared[result].path:
                    raise ValueError(
                        f"command '{where}' produces the test result '{result}', which declares no `path:` - "
                        f"a test result is what the test writes, so name where")
            if not _under(manifest, group, "test"):
                raise ValueError(
                    f"command '{where}' produces the test result '{made[0]}' outside `ci: test:` - a test "
                    f"result is evidence that a test ran, so only a command under `ci: test:` produces one")
            # Review of si#1248: an advisory test's result is no evidence - the run does not depend on it - so rule 6
            # never asks a release to bind what `_check_advisory_consumed` forbids it to consume.
            if isinstance(spec, TaskCommand) and spec.advisory:
                continue
            for subject in (a for names in _bound(spec, "consumes").values() for a in names):
                about.setdefault(subject, set()).update(made)
    return about


def _downstream(manifest: "Manifest", release: "Command | None") -> set[str]:
    """si#916: every artifact made, at any distance, from what `release` produces - the results a test can write
    only after this command has published. No such result can be evidence for it."""
    reach = {a for names in _bound(release, "produces").values() for a in names}
    while True:
        more = {a for members in manifest.commands.values() for spec in members.values()
                if any(a in reach for names in _bound(spec, "consumes").values() for a in names)
                for names in _bound(spec, "produces").values() for a in names} - reach
        if not more:
            return reach
        reach |= more


def _check_release(manifest: "Manifest", declared: Mapping[str, "artifactsection.Declared"],
                   kinds: Mapping[str, str], about: Mapping[str, set[str]]) -> None:
    """Rule 6 (spec C.3, C.5): a command under `ci: release:` that consumes an artifact X consumes every test
    result about X, and at least one exists. X is every consumed artifact whose kind is not one of OWN_KINDS
    (decided 2026-10-14). "About" is direct: a result is about what its producer consumes.

    One widening (si#789, Marco's ruling): a result about X is also about an artifact Y the command that produced X
    produced beside it, when the release consumes BOTH and binds Y to a port the catalogue declares
    `verifies_against_evidence` (`artifactschema.VERIFIED_AGAINST_EVIDENCE`): its body holds Y against what the
    evidence ran before it publishes. Which ports declare it is the generated table, listed on the kinds page
    (with-what/kinds.md); simplon's own case is `build image`'s OCI archive beside the image it tests. On any other
    port, product tasks included, rule 6 is as strict as without the widening.

    One narrowing (si#916, Marco 2026-12-08): a result its test can write only after this command published - its
    producer consumes, at any distance, what this command produces (`_downstream`) - is not asked of it, because
    no run could bind it before. simplon's formula test is about the wheel and runs after the PyPI upload; the
    wheel's evidence for `release pypi` is `test wheel`'s. "No test about X" is still refused.

    And one extension (si#938): a command under `ci: release:` whose task's evidence port declares
    `compares_evidence` (`artifactschema.COMPARES_EVIDENCE`: the body holds what it publishes against what the
    evidence ran, `results.untested`) binds a test result to it, even when it consumes nothing else - that body
    refuses with nothing bound, so the manifest hears it at load. A task whose body compares nothing (a product
    task, or `release:artifact`) is not reached: nothing at run time would hold the result against its bytes."""
    together: dict[str, set[str]] = {}
    for members in manifest.commands.values():
        for spec in members.values():
            made = {a for names in _bound(spec, "produces").values() for a in names}
            for artifact in made:
                together.setdefault(artifact, set()).update(made - {artifact})
    for group, members in manifest.commands.items():
        if not _under(manifest, group, "release"):
            continue
        for name, spec in members.items():
            where = f"{group} {name}"
            consumed = [a for names in _bound(spec, "consumes").values() for a in names]
            evidence = {a for a in consumed if artifactsection.accepts(kinds, "test-result", declared[a].kind)}
            verified = {a for port, names in _bound(spec, "consumes").items() for a in names
                        if (getattr(spec, "task", ""), port) in artifactschema.VERIFIED_AGAINST_EVIDENCE}
            after = _downstream(manifest, spec)
            for subject in consumed:
                if any(artifactsection.accepts(kinds, own, declared[subject].kind) for own in OWN_KINDS):
                    continue
                wanted = set(about.get(subject, set())) - after
                if subject in verified:
                    for sibling in together.get(subject, set()) & set(consumed):
                        wanted |= about.get(sibling, set())
                if not wanted:
                    raise ValueError(
                        f"command '{where}' releases '{subject}', and no test produces a result about it - add "
                        f"a command under `ci: test:` that consumes '{subject}' and produces a `test-result`, "
                        f"and bind that result to this command's `evidence` port")
                missing = sorted(wanted - evidence)
                if missing:
                    raise ValueError(
                        f"command '{where}' releases '{subject}' without the test result(s) "
                        f"{', '.join(missing)} about it - bind every one to its `evidence` port, so no "
                        f"release goes past a test that ran")
            # si#938 (Marco, 2026-12-07): the rule above starts from what the command consumes, so a release
            # task with an evidence port and nothing bound at all loaded, and reached its body with nothing
            # bound. Where that body compares the evidence (`compares_evidence`), it refuses at run time
            # (`results.untested`); said here instead, where the manifest can still be fixed before a release
            # day. Narrowed to those ports (Marco, 2026-12-07): on any other one no body reads the bytes, so
            # the rule would demand evidence nobody compares. An EXPRESSION rule; over every reachable manifest
            # it refused none.
            task = getattr(spec, "task", "")
            ports = [port.name for port in getattr(spec, "ports", ()) or ()
                     if port.direction == "input" and port.accepts == "test-result"
                     and (task, port.name) in artifactschema.COMPARES_EVIDENCE]
            if ports and not evidence:
                raise ValueError(
                    f"command '{where}' runs `{task}`, which publishes only what a test ran, "
                    f"and binds no test result to its `{ports[0]}` port - bind the result of the test that ran "
                    f"what it publishes with `consumes: {{ {ports[0]}: <result> }}`")
