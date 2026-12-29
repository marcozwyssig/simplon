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
One base for every entry, so a name means one file whoever runs it with the same directory. A RELATIVE value
of the variable is read against the product root too, not the caller's directory: the launcher `cd`s there
before anything runs, on both routes.

ON THE CONTAINER ROUTE THAT DIRECTORY IS OUTSIDE THE ONE MOUNT, and `simplon.adapters.hostpath` names that
as the trigger for a mount of its own. The launcher is rendered with the variable's name (`launchers`
reads `env_var` here), and when the variable names a directory on the host it mounts it read-only at
`ESTATES_MOUNT`, sets the variable to that path inside, and declares both sides (`hostpath.ESTATES_HOST_ENV`,
`hostpath.ESTATES_MOUNT_ENV`), so a product command can hand the estate file on to a container of its own. A
directory the launcher did not mount is refused by name in `resolve`, never read as "not a file": measured
with the 0.60.0 kernel image before this, an estate file that was there on the host was reported missing.

THE NAME IS CHOSEN PER RUN with `--estate <name>` after an env-first group (`<product> dev deploy --estate
lab up`), which `simplon.cli.main` takes off the line and exports as `ESTATE_ENV` and `ESTATE_FILE_ENV`, so
the plan leaves a command runs as subprocesses get it too. A run that names none takes the `estate:` of the
environment it selected (si#1224): the declared mapping a derived run line writes as `--estate`, so a
hand-written workflow line and a derived one get the same estate (`named`). There is still NO DEFAULT: a
deploy command that reads the estate on a manifest declaring `cd: estates:`, where neither names one, refuses
(si#883 c). A manifest without the section has no estates, and nothing here asks it for one.

ON THE CONTAINER ROUTE the environment's `estate:` needs nothing to cross: the kernel resolves it inside,
from the env token or `DELIVERY_ENVIRONMENT`, and the estate's directory is mounted whatever the name. What
must cross is an explicit `ESTATE_ENV` the host set - dropped, it would be replaced by the environment's
estate, unseen - and it does, because it is in the `DELIVERY_*` namespace every launcher forwards (si#1224).
"""
from __future__ import annotations

import os
import re
from collections.abc import Mapping
from pathlib import Path
from typing import NamedTuple

from simplon.adapters import hostpath
from simplon.kernel import log
from simplon.manifest import context, environments, launcherenv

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
#: `DELIVERY_*` since si#1224 (Marco on #1231): the launcher's container route forwards that namespace, so the
#: name crosses with no re-render, where `SIMPLON_ESTATE` stopped at the launcher of every other product.
ESTATE_ENV = "DELIVERY_ESTATE"

#: The name si#883 shipped `ESTATE_ENV` under, read only to refuse it by name (si#1224). Retired loudly
#: rather than kept as an alias: two names for one input would be two sources to contradict each other.
RETIRED_ESTATE_ENV = "SIMPLON_ESTATE"

#: The file that name resolved to, absolute, for a product body that is not Python and cannot ask `current`.
#: Never an input (si#1224): `cli.main` drops an inherited value and resolves it again for the run's own
#: estate (`cli.hand_off_estate`), so it is set exactly when an estate applies and always matches it.
ESTATE_FILE_ENV = "DELIVERY_ESTATE_FILE"

#: The name si#883 shipped `ESTATE_FILE_ENV` under, retired with `RETIRED_ESTATE_ENV` (si#1224, Marco on #1231)
#: and for the same reason: read only to refuse it by name.
RETIRED_ESTATE_FILE_ENV = "SIMPLON_ESTATE_FILE"

#: Each retired name and what to do instead, the one wording both the kernel (`named`) and the launchers
#: (`launchers.retired_check`) say. The launchers refuse them before they pick a route (si#1224 review): on
#: the container route neither name is forwarded, so the kernel alone would never hear them and the run
#: would go on as if nothing was said. Written so both shells can print it unquoted-safe: no quotes,
#: parentheses or shell metacharacters (`launchers.retired_check` holds that).
RETIRED = {
    RETIRED_ESTATE_ENV: (f"the estate a run names is {ESTATE_ENV} now, which every launcher forwards with the "
                         f"rest of DELIVERY_*. Set {ESTATE_ENV}, or give {FLAG} after the group, and unset "
                         f"{RETIRED_ESTATE_ENV}"),
    RETIRED_ESTATE_FILE_ENV: (f"the file an estate resolves to is {ESTATE_FILE_ENV} now, and the kernel sets it "
                              f"itself for the estate of the run. Unset {RETIRED_ESTATE_FILE_ENV}"),
}

#: Where the launcher's container route mounts the operator's directory (`launch.sh.j2` writes the same path).
ESTATES_MOUNT = "/estates"

#: What `env_var` may be: a name the launcher can read back with `${!name}` and render into a quoted line.
_VARIABLE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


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
    if env_var and not _VARIABLE.fullmatch(env_var):
        raise ValueError(f"{where} '{SAID}: env_var' is {env_var!r}, which is not an environment variable "
                         f"name - a letter or `_`, then letters, digits and `_`; the launcher renders it "
                         f"into its container route to mount the directory it names")
    if env_var and not launcherenv.forwardable(env_var):
        # The launcher's own names (`launcherenv.launcher_sets`, `LAUNCH_*`): set to the mount, `HOME` would
        # become a read-only /estates and `DELIVERY_ROUTE` would lose `inside` (si#883 review).
        raise ValueError(f"{where} '{SAID}: env_var' is {env_var}, which the launcher sets on the kernel's "
                         f"container itself; the mount would replace it there. Name a variable of its own")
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

    "" WRITES NO `--estate`, AND THAT IS NOT A DEFAULT. A deploy command that reads the estate then refuses on
    the runner with `required`'s sentence, and a command that reads none (a status) runs as it would have.
    A name it returns is the one `named` takes at run time too, when the line names none (si#1224).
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
    mounted_from = environ.get(hostpath.ESTATES_HOST_ENV, "").strip()
    absolute = Path(spec.paths[name]).is_absolute()
    if directory and not absolute and not mounted_from and environ.get(hostpath.HOST_ROOT_ENV, "").strip():
        # The container route (the launcher declared the tree's mount) with the operator's directory left
        # out of it: reading on would report a file that is there on the host as missing.
        raise context.TaskRefused(
            f"estate '{name}': {spec.env_var}={directory} names the operator's directory, and this kernel "
            f"runs in the launcher's container, which did not mount it. The launcher mounts it when it names "
            f"a directory on the host with no `:` in its path and the launcher was rendered from a manifest "
            f"declaring `{SAID}: env_var: {spec.env_var}` (re-render with `{launcherenv.FIX}`); "
            f"DELIVERY_ROUTE=venv reads it where it is. Nothing was deployed")
    base = Path(directory) if directory else root
    path = Path(spec.paths[name])
    path = path if path.is_absolute() else base / path
    if not path.is_file():
        said = (f"{spec.env_var}={mounted_from}, mounted at {directory}" if directory and mounted_from
                else f"{spec.env_var}={directory}" if directory
                else f"the product's root {root}, because {spec.env_var} is not set" if spec.env_var
                else f"the product's root {root}; the manifest names no operator directory")
        raise context.TaskRefused(
            f"estate '{name}' resolves to {path}, which is not a file (relative to {said}); nothing was "
            f"deployed")
    return path.resolve()


def current() -> Path:
    """The estate file this run deploys, for a product's deploy command to read (`selected`'s file)."""
    return selected()[1]


def selected() -> tuple[str, Path]:
    """The estate this run deploys, and its file.

    Refuses on a manifest that declares no `cd: estates:`, because a command asking for one there is wired to
    a capability the product does not have, and on a manifest that declares them when no name was given
    and the run's environment declares no `estate:` either: there is no default estate, in CI or anywhere
    else (si#883 c). The name is `named`'s, and the file is exported, so what the command hands it to - a
    backend, a `./<product>.sh` subprocess - reads the same file.

    THE NAME IS EXPORTED ONLY WHEN IT WAS NAMED (si#1224 review). One taken from the environment's `estate:`
    stays in this process: exported, a nested or later `./<product>.sh <other env> ...` would read it as an
    explicit `ESTATE_ENV`, be refused for a flag nobody gave where that environment declares another estate,
    and deploy this one where it declares none."""
    ctx = context.current()
    document = ctx.manifest_data()
    spec = declared(document)
    if spec is None:
        raise context.TaskRefused(f"this command reads an estate, and {ctx.manifest_path} declares no '{SAID}:'")
    environment = os.environ.get(context.ENVIRONMENT_ENV, "").strip()
    name, from_environment = named(document, spec, environment, os.environ)
    if not name:
        raise context.TaskRefused(required(spec, context.launcher(ctx.name), _selected(document, environment)))
    path = resolve(name, spec, ctx.root, os.environ)
    if from_environment:
        log.info(f"estate {name}, from environment {from_environment}'s `{CI_KEY}:`")
    else:
        os.environ[ESTATE_ENV] = name
    os.environ[ESTATE_FILE_ENV] = str(path)
    return name, path


def named(document: Mapping[str, object], spec: EstateSpec, environment: str,
          environ: Mapping[str, str]) -> tuple[str, str]:
    """The estate this run names, and the environment it came from ("" when it was named outright), or
    ("", "") when nothing names one (si#1224, Marco 2026-12-15).

        `--estate` / `DELIVERY_ESTATE`  >  the `estate:` of the run's environment  >  none

    `environment` is the one the run selected (`context.ENVIRONMENT_ENV`, which `cli.main` writes from the
    env token or `cd: default:`); "" reads `cd: default:` as `ci_estate` does. The environment's `estate:` is
    the declared mapping a derived run line already writes as `--estate` (`ci_estate`), so a hand-written
    workflow line and a derived one get the same estate - it is not a default.

    AN EXPLICIT NAME THAT CONTRADICTS THE ENVIRONMENT'S IS REFUSED: two sources disagreeing about where a
    deployment goes is the defect, and either answer would deploy somewhere one of them did not name. One
    that agrees, or an environment that declares none, lets the explicit name stand. The retired
    `RETIRED_ESTATE_ENV` and `RETIRED_ESTATE_FILE_ENV` are refused whenever they are set, so a value left
    under either is never read as nothing."""
    for retired, instead in RETIRED.items():
        if environ.get(retired, "").strip():
            raise context.TaskRefused(f"{retired} is retired (si#1224): {instead}; nothing was deployed")
    explicit = environ.get(ESTATE_ENV, "").strip()
    environment = _selected(document, environment)
    declared_there = ci_estate(document, spec, environment or None)
    if explicit and declared_there and explicit != declared_there:
        raise context.TaskRefused(
            f"this run names estate {explicit} ({FLAG} or {ESTATE_ENV}), and environment {environment} "
            f"declares `{CI_KEY}: {declared_there}`; two sources name two estates and nothing was deployed. "
            f"Drop {FLAG}/unset {ESTATE_ENV} to take {declared_there}, or name the environment that "
            f"declares {explicit}")
    if explicit:
        return explicit, ""
    return declared_there, (environment if declared_there else "")


def _selected(document: Mapping[str, object], environment: str) -> str:
    """The environment a run selected: `environment`, or `cd: default:` when the run left it unsaid."""
    return environment or str(environments.matrix_section(document)["default"] or "").strip()


def required(spec: EstateSpec, launcher: str, environment: str = "") -> str:
    """The sentence for a deployment that named no estate, in an environment that declares none."""
    return (f"this manifest declares estates, and this run named none: give {FLAG} after the group, as in "
            f"`{launcher} <env> <group> {FLAG} <name> <command>`"
            + (f", or declare `{CI_KEY}: <name>` on environment {environment}" if environment else "")
            + f"; declared: {', '.join(sorted(spec.paths))}")
