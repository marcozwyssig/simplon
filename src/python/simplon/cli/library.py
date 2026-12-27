"""The entry point of a run from a published library: `python -m simplon.cli.library` (si#1149).

`templates/estate.sh.j2`, the launcher in an estate's repository, starts it in the kernel image the library names. The
product's root is the library's own directory in the installed wheel, and nothing is written there: `DELIVERY_WORK_ROOT`
is. The commands are the ones the wheel's manifest holds, through the dispatch every product has (`cli.main`), with
two differences. The manifest read is the library's plus the estates of `estate.yaml`, written to the work directory.
And before a command is dispatched the values of the estate it names are checked and put into its environment, all
that is missing in one message (`give_values`).
"""
from __future__ import annotations

import base64
import json
import os
import sys
from collections.abc import Mapping
from pathlib import Path

import typer
import yaml

from simplon import cli
from simplon.adapters import estates, githubpackages, library
from simplon.kernel import log, secrets
from simplon.kernel.product import StepFactoryContext
from simplon.manifest import context, deployment, environments, launcherenv
from simplon.manifest.load import Manifest, TaskCommand
from simplon.tasks import deploy, launchers

#: Names the directory the launcher mounts the estate's repository at; `cd: estates: env_var:` of the run.
ESTATES_ENV = "DELIVERY_LIBRARY_ESTATES"

#: The login for the registry the deployment's versions are in, as the launcher read it from the user's docker login:
#: the base64 of `user:password`, or what a credential helper answers.
LOGIN_ENV = "DELIVERY_LIBRARY_LOGIN"


def root() -> Path:
    """The library's directory among the installed packages."""
    for entry in sys.path:
        if (Path(entry) / library.PACKAGE / library.DESCRIPTION).is_file():
            return Path(entry) / library.PACKAGE
    log.die(f"simplon.cli.library runs a library from the launcher in an estate's repository, and no {library.PACKAGE} "
            f"is installed here")


def log_in(registry: str, home: Path) -> None:
    """Leave the one login handed in where `oras` and `docker` look for it, and take it off the environment."""
    said = secrets.read(LOGIN_ENV)
    os.environ.pop(LOGIN_ENV, None)
    if not said:
        return
    if said.startswith("{"):
        held = json.loads(said)
        secrets.register(LOGIN_ENV, str(held.get("Secret") or ""))
        said = base64.b64encode(f"{held.get('Username')}:{held.get('Secret')}".encode()).decode()
        secrets.register(LOGIN_ENV, said)
    home.mkdir(mode=0o700, parents=True, exist_ok=True)
    (home / "config.json").write_text(json.dumps({"auths": {registry: {"auth": said}}}), encoding="utf-8")


def product_context(data: dict, held: Mapping[str, library.Estate], work: Path) -> context.ProductContext:
    """The product, with a manifest in the work directory: the library's, and the estates of the file."""
    name = str(data["product"])
    if held:
        data["cd"]["estates"] = {"env_var": ESTATES_ENV,
                                 "paths": {key: one.file or library.ESTATE_FILE for key, one in held.items()}}
    path = work / f"{name}.yaml"
    part = path.with_name(f"{path.name}.{os.getpid()}.part")
    part.write_text(json.dumps(data), encoding="utf-8")
    part.replace(path)
    os.environ[context.MANIFEST_ENV] = str(path)
    try:
        return context.bootstrap(name, root())
    except RuntimeError as error:
        log.die(str(error))


def example(data: dict, described: Mapping[str, str]) -> str:
    """An `estates:` section to fill in. IT IS PRINTED AND NEVER READ BACK, and it holds no value to forget there."""
    roles = library.roles(data)
    required = {name for env in environments.parse_data(data).environments.values()
                for name in library.needed(data, env, deploying=True)}
    lines = ["# Fill in every value and put this into estate.yaml, below its `library:` line.", "estates:",
             "  home:                    # the name after --estate", "    values:"]
    for name, role in roles.items():
        if role != secrets.SECRET:
            must = "" if name in required else " (may be left out)"
            lines += [f"      # {described.get(name, '')}{must}", f"      {name}:"]
    hidden = [name for name, role in roles.items() if role == secrets.SECRET]
    if hidden:
        lines += ["", "# Not in this file, but in the environment of the command:"]
        lines += [f"#   {name}: {described.get(name, '')}{'' if name in required else ' (may be left out)'}"
                  for name in hidden]
    return "\n".join(lines) + "\n"


def _command(manifest: Manifest, argv: list[str]) -> "TaskCommand | None":
    """The command the line names, or None for a group alone, an aggregate or a word nothing owns."""
    taxonomy, words = manifest.taxonomy(), [word for word in argv if not word.startswith("-")]
    if not words:
        return None
    path = words.pop(0)
    if taxonomy.resolve_path(path) is None:      # the short form, `up` for `deploy up`
        named = [(group, name) for group, names in manifest.groups.items() for name in names
                 if cli.clitaxonomy.flat_alias(group, name) == path]
        spec = manifest.spec_for(*named[0]) if len(named) == 1 else None
    else:
        while words and taxonomy.resolve_path(f"{path}.{words[0]}") is not None:
            path = f"{path}.{words.pop(0)}"
        spec = manifest.spec_for(path, words[0]) if words and words[0] in manifest.groups.get(path, ()) else None
    return spec if isinstance(spec, TaskCommand) else None


def give_values(ctx: context.ProductContext, held: Mapping[str, library.Estate], environment: str,
                argv: list[str]) -> None:
    """Put the values of the estate this run names into its environment, or refuse before anything starts."""
    spec = _command(ctx.manifest(), argv)
    if spec is None:
        return      # nothing to run: Typer answers with the help or its own error
    shim = context.launcher(ctx.name)
    name = os.environ.get(estates.ESTATE_ENV, "").strip()
    if name not in held:
        raise context.TaskRefused(
            f"{'which estate? ' if not name else f'estate {name} is not in {library.ESTATE_FILE}. '}Name one after the "
            f"group, `{shim} {environment} deploy {estates.FLAG} <name> ...`; {library.ESTATE_FILE} has: "
            f"{', '.join(held)}")
    data = ctx.manifest_data()
    env, estate = environments.parse_data(data).environments[environment], held[name]
    everywhere = library.roles(data)
    library.check(estate, name, everywhere)
    deploying = spec.task == "deploy:up"
    known, needed = library.roles(data, env, deploying=deploying), library.needed(data, env, deploying=deploying)
    if ":" not in (spec.task or ""):
        # a command of the product's own gets the names it declares under `env: pass:`, as in a checkout
        known = {key: everywhere.get(key, secrets.SECRET) for key in spec.env_pass}
        needed = [key for key in library.needed(data, env, deploying=True) if key in known]
    plain, hidden = library.missing(needed, estate, everywhere, os.environ)
    if plain or hidden:
        said = [f"{library.ESTATE_FILE}, `values:` of estate {name}: {', '.join(plain)}"] if plain else []
        said += [f"the environment of the command, because they are secret: {', '.join(hidden)}"] if hidden else []
        raise context.TaskRefused(f"nothing was started, a value is missing in {'; and in '.join(said)}. "
                                  f"`{shim} estate example` says what each one is")
    given = {key: estate.values[key].text for key, role in known.items()
             if role != secrets.SECRET and key in estate.values and estate.values[key].text.strip()}
    left = [key for key in env.optional if deploying and key not in given
            and not os.environ.get(key, "").strip()]
    if left:
        log.info(f"estate {name} leaves out {', '.join(left)}: the deployment decides what applies then")
    for key in known:
        if known[key] != secrets.SECRET:
            os.environ.pop(key, None)       # what the file does not say is not set from elsewhere
    os.environ.update(given)


def main() -> None:
    package = root()
    described = yaml.safe_load((package / library.DESCRIPTION).read_text(encoding="utf-8")).get("describe") or {}
    manifests = [path for path in package.glob("*.yaml") if path.name != library.DESCRIPTION]
    if len(manifests) != 1:
        log.die(f"{package} holds {len(manifests)} manifests, so it is not what build:library packs")
    data = yaml.safe_load(manifests[0].read_text(encoding="utf-8"))
    shim, argv = context.launcher(str(data["product"])), sys.argv[1:]
    if argv == ["estate", "example"]:
        sys.stdout.write(example(data, described))
        return
    at = Path(os.environ.get(ESTATES_ENV, "").strip() or ".")
    try:
        held = library.read(at / library.ESTATE_FILE)
    except context.TaskRefused as refused:
        log.die(str(refused))
    log_in(githubpackages.registry_host(deployment.source_of(data, "the library").registry), Path.home() / ".docker")
    ctx = product_context(data, held, Path(os.environ.get(context.WORK_ENV, "").strip() or "."))
    manifest, document = ctx.manifest(), ctx.manifest_data()
    offered = [group for group in manifest.groups if group.partition(".")[0] in ("deploy", "monitor")]
    words = argv[1:] if argv and argv[0] in document["cd"]["environments"] else argv
    if words and words[0] in ("estate", "build", "test", "release", "support", "tasks"):
        log.die(f"`{shim} {words[0]}` is not here: " + (
            f"`{shim} estate example` is what there is" if words[0] == "estate" else
            f"this is {ctx.name}'s published library, which holds {' and '.join(offered)}. The rest needs the source, "
            f"in {ctx.name}'s own repository"))
    if not held and words and not {"help", "--help", "-h"} & set(words):
        log.die(f"{library.ESTATE_FILE} names no estate; `{shim} estate example` prints one to fill in")
    app = typer.Typer(add_completion=False, no_args_is_help=True, help=f"Deploy and monitor {ctx.name}.",
                      epilog=f"{shim} estate example · {shim} use <version>")
    cli.assemble(app, manifest, product=ctx.name,
                 step_context=StepFactoryContext.for_module(ctx.name, "simplon.cli.library", manifest),
                 skip=frozenset((group, name) for group in manifest.groups if group not in offered
                                for name in manifest.groups[group]))
    # The launcher forwards what the library's note lists, so the check that a product's launcher is up to date has
    # nothing to compare: the names are the ones of this very library.
    os.environ[launcherenv.EXPORTED] = " ".join(launcherenv.declared(
        document, str(ctx.manifest_path), derive=lambda task: deploy.variables_read(document, task), product=ctx.name))
    os.environ[launcherenv.FORWARDED_EXPORTED] = " ".join(launcherenv.FORWARDED)
    provider = environments.Provider(launchers.env_var_name(ctx.name), shim=shim,
                                     valid_backends=environments.declared_backends(document))
    cli.main(app=app, context=ctx, environments=provider, aliases={},
             before=lambda environment: give_values(ctx, held, environment, sys.argv[1:]))


if __name__ == "__main__":
    main()
