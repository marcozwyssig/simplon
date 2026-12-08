"""Estates: WHICH set of sites, nodes and devices a deployment acts on (si#883, netctl#2042).

An estate contains its environments, so it is a second axis beside the environment rather than a kind of
one. Its CONTENT is the product's: the kernel resolves a name to a file and hands the path on, and reads
nothing inside it (si#883 b, Marco 2026-12-08). Modelling the estate in firn comes later.

The product declares its estates as manifest DATA under `cd:`, beside the environment matrix they contain
(si#883 F9), and names the estate CI deploys per environment, next to the `deploys:` that names the version:

```yaml
cd:
  default: dev
  estates:
    env_var: NETCTL_ESTATES   # optional: names the operator's directory; unset, the product's own root
    paths:                    # name -> file, relative to that directory (an absolute path stays as it is)
      lab: deploy/estates/lab.yml
      zwyssig: zwyssig/estate.yml
  environments:
    dev: { backend: local, deploys: local, estate: lab }   # the estate a derived run line names
```

WHERE A RELATIVE PATH POINTS. An operator's estate lives in a private repository of its own, which the
kernel never fetches (si#883 a); the operator checks it out and names the directory in `env_var`. With the
variable unset the directory is the product's root, which is where a product's own estates (the lab) live.
One base for every entry, so a name means one file whoever runs it with the same directory.

THE NAME IS CHOSEN PER RUN with `--estate <name>` after an env-first group (`<product> dev deploy --estate
lab up`), which `simplon.cli.main` takes off the line and exports as `ESTATE_ENV` and `ESTATE_FILE_ENV`, so
the plan leaves a command runs as subprocesses get it too. There is NO DEFAULT: a deploy task that reads the
estate on a manifest declaring `cd: estates:` and finds none named refuses (si#883 c). A manifest without
the section has no estates, and nothing here asks it for one.
"""
from __future__ import annotations

import os
from collections.abc import Mapping
from pathlib import Path
from typing import NamedTuple

from simplon.manifest import context, environments

#: Where the section stands: under `cd:`, a data key beside `environments:` and `default:` (si#883 F9).
AREA = "cd"
KEY = "estates"
#: What the section is called in a message.
SAID = f"{AREA}: {KEY}"

#: The key, in one environment of the matrix and next to its `deploys:`, naming the estate CI deploys there.
CI_KEY = "estate"

#: What a person types after an env-first group.
FLAG = "--estate"

#: The estate this run names, in the kernel's own namespace (`context.ENVIRONMENT_ENV`'s reason): a step is
#: frequently a subprocess that is itself a product command, and the name has to survive that boundary.
ESTATE_ENV = "SIMPLON_ESTATE"

#: The file that name resolved to, absolute, for a product body that is not Python and cannot ask `current`.
ESTATE_FILE_ENV = "SIMPLON_ESTATE_FILE"


class EstateSpec(NamedTuple):
    """The product's `cd: estates:` section."""

    env_var: str
    paths: Mapping[str, str]


def declared(document: Mapping[str, object]) -> EstateSpec | None:
    """The manifest's estates, or None when it declares no `cd: estates:` section at all. None is the one
    answer that means "this product has no estates"; a section that is declared and broken refuses."""
    found = context.section(document, AREA, KEY)
    if found.blame and found.got is None:
        return None
    return _spec(document)


def _spec(document: Mapping[str, object]) -> EstateSpec:
    """Read the `cd: estates:` section, refusing by name what a run could not resolve an estate with."""
    where = f"simplon: manifest {_manifest_path()}"
    data, blame, got = context.section(document, AREA, KEY)
    if blame:
        raise ValueError(f"{where} '{SAID}' must be a mapping with `paths:`, got {type(got).__name__}")
    # Optional: a product whose estates are all its own reads them from its root and names no variable.
    env_var = str(data.get("env_var") or "").strip()
    paths = data.get("paths")
    if not isinstance(paths, Mapping) or not paths:
        raise ValueError(f"{where} '{SAID}: paths' must map at least one estate name to its file, got {paths!r}")
    for name, path in paths.items():
        if not isinstance(path, str) or not path.strip():
            raise ValueError(f"{where} '{SAID}: paths: {name}' must be a file path, got {path!r}")
    return EstateSpec(env_var, {str(name): str(path).strip() for name, path in paths.items()})


def _manifest_path() -> object:
    try:
        return context.current().manifest_path
    except RuntimeError:
        return "(no product registered)"


def ci_estate(document: Mapping[str, object], spec: EstateSpec, environment: str | None) -> str:
    """The estate a derived run line names for `environment` (None: the one `cd: default:` names, which a
    line without an env token selects): that environment's `estate:`, next to its `deploys:`, or "" when it
    names none.

    "" WRITES NO `--estate`, AND THAT IS NOT A DEFAULT. A deploy task that reads the estate then refuses on
    the runner with `required`'s sentence, and a command that reads none (a status) runs as it would have.
    Refusing here instead was measured as an expression rule: it would forbid the second, which works. A
    name `cd: estates:` does not declare is refused, because every run naming it would be."""
    section = environments.matrix_section(document)
    environment = str(environment or section["default"] or "").strip()
    matrix = section["environments"]
    entry = matrix.get(environment) if isinstance(matrix, Mapping) else None
    name = str(entry.get(CI_KEY) or "").strip() if isinstance(entry, Mapping) else ""
    if name and name not in spec.paths:
        raise ValueError(
            f"environment '{environment}': `{CI_KEY}: {name}` is not declared in `{SAID}: paths`; it "
            f"declares: {', '.join(sorted(spec.paths))}")
    return name


def resolve(name: str, spec: EstateSpec, root: Path, environ: Mapping[str, str]) -> Path:
    """The file estate `name` resolves to, or a refusal naming the name or the file that is not there.

    The file is probed: a name that resolves to nothing must not reach a deployment as a path, because
    the product would then fail on a missing file a long way from the flag that named it."""
    if name not in spec.paths:
        raise context.TaskRefused(
            f"estate '{name}' is not declared; '{SAID}: paths' declares: {', '.join(sorted(spec.paths))}")
    directory = environ.get(spec.env_var, "").strip() if spec.env_var else ""
    base = Path(directory) if directory else root
    path = Path(spec.paths[name])
    path = path if path.is_absolute() else base / path
    if not path.is_file():
        said = (f"{spec.env_var}={directory}" if directory
                else f"the product's root {root}, because {spec.env_var} is not set" if spec.env_var
                else f"the product's root {root}; the manifest names no operator directory")
        raise context.TaskRefused(
            f"estate '{name}' resolves to {path}, which is not a file (relative to {said}); nothing was "
            f"deployed")
    return path.resolve()


def current() -> Path:
    """The estate file this run deploys, for a product's deploy task to read.

    Refuses on a manifest that declares no `cd: estates:`, because a task asking for one there is wired to
    a capability the product does not have, and on a manifest that declares them when no name was given:
    there is no default estate, in CI or anywhere else (si#883 c)."""
    ctx = context.current()
    spec = declared(ctx.manifest_data())
    if spec is None:
        raise context.TaskRefused(f"this task reads an estate, and {ctx.manifest_path} declares no '{SAID}:'")
    name = os.environ.get(ESTATE_ENV, "").strip()
    if not name:
        raise context.TaskRefused(required(spec, context.launcher(ctx.name)))
    return resolve(name, spec, ctx.root, os.environ)


def required(spec: EstateSpec, launcher: str) -> str:
    """The sentence for a deployment that named no estate."""
    return (f"this manifest declares estates, and this run named none: give {FLAG} after the group, as in "
            f"`{launcher} <env> <group> {FLAG} <name> <command>`; declared: {', '.join(sorted(spec.paths))}")
