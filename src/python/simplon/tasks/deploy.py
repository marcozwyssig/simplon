"""The deploy commands the kernel owns (si#235).

ONE SHAPE FOR EVERY PRODUCT, and the axis is what the product IS rather than what it is written in: a
CLIENT application is installed into a directory on this machine, a SERVER application is brought up on a
target through the product's own backend. Both name the version they are deploying, in the same three
words (`1.4.0`, `latest`, `local`), and `simplon.manifest.deployment` is where that vocabulary lives.

WHAT IS OUT OF SCOPE, stated here because it is the half somebody will assume is coming. `client` means
installing a version HERE. Distributing one to a FLEET - an SCCM, an MDM, a software deployment server -
is not Simplon's business and is not what these commands grow into. A product that needs it drives its
own tool, with this vocabulary in front of it.

THE SERVER PATH DISPATCHES ON NOTHING, which is the whole of `simplon.adapters.backend`'s design: the product
registers one implementation per backend tag and the kernel resolves the environment to an instance. What
si#235 added there is a REGISTRATION seam, because a catalogue command is called by the CLI with
manifest-pinned parameters and nothing else - it cannot be handed a registry as an argument the way
`backend.resolve` is.

THIS MODULE NOW NAMES ONE BACKEND, and the sentence above used to say it named none. si#5 made
`backend: portainer` work with no product code at all, because the whole chain under it is the kernel's
own - `deploy carrier` builds the Portainer and `carriers:` describes it. `_backends` is where that is
said out loud, in one place, merged UNDER whatever the product registered. `simplon.adapters.backend` itself still
names nobody: the seam is unchanged, it simply arrives with something in it.

THE CLIENT PATH INSTALLS INTO `into/<version>`, one directory per version rather than one directory
overwritten. Two reasons, and neither is tidiness: a rollback is then a second `up` rather than a
re-fetch, and `down` has something exact to remove instead of a directory it has to guess the contents of.
"""
from __future__ import annotations

import contextlib
import os
import shutil
import sys
from collections.abc import Callable, Iterator, Mapping
from pathlib import Path

import typer

from simplon.adapters import backend, carriernexus, devcontainer, estates, githubpackages, instancerecord, library, portainer
from simplon.manifest import (artifactsection, context, deployment, environments, launcherenv, treeform, vsixregistry,
                              yamlwords)
from simplon.manifest import load as manifest_load
from simplon.kernel import log, secrets
from simplon.model import artifactschema, carrierspec
from simplon.tasks import artifact, carrier, devservers, dockercontainer, image, release


def drivable_backends() -> dict[str, backend.Backend]:
    """Every backend this run may resolve: the ones the kernel ships, with the product's own on top.

    THE ORDER IS THE DECISION. A product's registration wins on a name collision, because a product that
    writes its own `portainer` backend has a reason the kernel cannot know - and the alternative, refusing
    the collision, would mean the kernel shipping a backend could break a product that already had one.
    The kernel ships FOUR: `portainer` (si#5), `devcontainer` (si#308), `dev-servers` (si#881, the
    environment's `servers:` from the source tree) and `docker` (si#880, one container
    of the product's image driven by the environment's `container:`). All are here for one reason rather
    than four - the chain underneath each is already the kernel's, so a product writing them would be
    writing the far end of a pipe the kernel owns both ends of. Everything else is still the product's
    to register, `local` among them.
    """
    shipped: dict[str, backend.Backend] = {
        portainer.BACKEND: portainer.PortainerBackend(),
        devcontainer.BACKEND: devcontainer.DevcontainerBackend(),
        dockercontainer.BACKEND: dockercontainer.DockerContainerBackend(),
        devservers.DevServersBackend.name: devservers.DevServersBackend(),
    }
    return {**shipped, **backend.product_registry()}


def _environment() -> environments.Environment:
    """The environment this deployment targets, resolved the way the CLI resolved it.

    The name comes off `context.ENVIRONMENT_ENV`, which `cli.main` writes for exactly this reason - its
    own comment says the product's variable arrives through an injected provider, "so no kernel leaf can
    read the answer back out of it". This is such a leaf.

    THE MATRIX IS PARSED AGAINST WHAT IT ITSELF DECLARES, not against the resolvable set, and si#298 is
    why. Parsing against the resolvable set made `parse_data` the refusal a person met:

        environment 'dev': backend must be 'portainer', got 'local'

    That names a REQUIREMENT where the cause is a MISSING REGISTRATION. It reads as though the matrix is
    misconfigured and sends the reader to the `environments:` section, while what is missing is a
    `backend.register` call in the composition root. The consumer who hit it put it exactly right: it
    sends you to the wrong neighbour.

    `backend.resolve` already has the sentence that fits - "no backend registered for 'local' (known:
    portainer)" - and it could not be reached, because this line refused first. Now it is reached.
    """
    matrix = environments.parse_data(context.current().manifest_data())
    name = os.environ.get(context.ENVIRONMENT_ENV, "").strip() or matrix.default
    env = matrix.environments.get(name)
    if env is None:
        raise ValueError(
            f"environment '{name}' is not in this manifest's `environments:` section; it declares: "
            f"{', '.join(sorted(matrix.environments)) or '(none)'}")
    return env


def _estate() -> tuple[str, Path] | None:
    """The estate this deployment names and its file, or None when the manifest declares no `cd: estates:` -
    the one case where a deployment has no estate, so None cannot also mean "none was named": that refuses."""
    if estates.declared(context.current().manifest_data()) is None:
        return None
    return estates.selected()


def _install_root(source: deployment.Source, version: deployment.Version) -> Path:
    return Path(source.into).expanduser() / version.tag


def _refuse_a_local_client(version: deployment.Version) -> None:
    """`local` on a client is refused rather than half-answered.

    Installing a published version is a fetch; installing the current code base would be a copy out of a
    build directory this command cannot name, because where a product's build lands is the product's own
    business. Refusing says that in one sentence. Answering it by fetching the newest published version
    instead would be the defect this whole ticket removes, one command later.
    """
    if version.builds:
        raise ValueError(
            f"`{deployment.LOCAL}` installs the current code base, and a client install fetches a "
            f"PUBLISHED version - this command cannot know where your build lands. Publish it and deploy "
            f"that version, or install it yourself")


def _newest(source: deployment.Source) -> str:
    """The tag `latest` resolves to (si#878, Marco 2026-12-07): the registry's own `latest` tag when it
    exists; otherwise the highest release version among the tags; otherwise a refusal naming both absences.

    THE REGISTRY'S `latest` COMES FIRST because a product whose CI moves it has already said what its
    newest version is, and that tag wins even over a release tag that sorts higher. Before this,
    `latest` took the last tag `oras repo tags` listed, which on agile-cockpit (`latest` plus 26 `sha-*`
    tags) was an arbitrary sha tag, and on firn was `v0.21.0` by list order rather than by version.

    A RELEASE VERSION is `release.VERSION`'s, the one rule (si#660), with the `v` optional because an
    image tag is often spelled without it; the highest by number wins, never the last listed.
    """
    published = githubpackages.tags(source.registry, source.repository)
    if deployment.LATEST in published:
        return deployment.LATEST
    releases = {tag: tuple(int(part) for part in match.groups()) for tag in published
                if (match := release.VERSION.fullmatch(tag if tag.startswith("v") else "v" + tag))}
    if releases:
        return max(releases, key=lambda tag: releases[tag])
    listed = f"it lists {len(published)} tags, none of them either" if published else "it lists no tags at all"
    raise context.TaskRefused(
        f"{source.reference} has no `{deployment.LATEST}` tag and no release version (`1.4.0` or `v1.4.0`), "
        f"so `{deployment.LATEST}` names nothing and nothing was deployed: {listed}. Name a published tag, "
        f"or `{deployment.LOCAL}` to deploy the current code base")


def _serves(source: deployment.Source, tag: str) -> bool:
    """Whether the registry really serves this reference.

    The same read-back `release:image` makes a push a publish with, asked before a deployment instead of
    after one: a version that is not there is a fact available in one call, and finding it out in the
    middle of a rollout costs an environment.
    """
    return image.published(f"{source.reference}:{tag}")


def up(version: str = "") -> int:
    """Deploy `version` - `1.4.0`, `latest`, or `local` for the current code base."""
    source = deployment.declared()
    version = library.version_to_deploy(version)
    if source.application == deployment.SERVER:
        # si#877: a missing `required:` value is refused here, by name, before ANY backend runs - a product's
        # own included, which the kernel cannot otherwise make ask. `stack_values` is the one reading of the
        # declared values; it lives beside Portainer because that was their first reader. Before the registry is
        # asked (si#1149): a missing value is this machine's, and needs nobody else to answer.
        env = _environment()
        portainer.stack_values(env)
    resolved = deployment.resolve(version, source, newest=_newest, serves=_serves)
    if source.application == deployment.CLIENT:
        _refuse_a_local_client(resolved)
        target = _install_root(source, resolved)
        log.info(f"installing {source.reference}:{resolved.tag} into {target}")
        githubpackages.fetch_directory(f"{source.reference}:{resolved.tag}", target)
        log.ok(f"{resolved.tag} is installed in {target}")
        return 0
    # si#883: on a manifest that declares `cd: estates:`, no deployment without a named one - refused here,
    # before any backend runs. The file is already exported for the backend (`estates.ESTATE_FILE_ENV`).
    estate = _estate()
    # si#879: `local` resolves to no tag, so the line names the selector instead of printing nothing
    what = f"{resolved.selector} (the current build)" if resolved.builds else resolved.tag
    log.info(f"deploying {what} to {env.name} ({env.backend})"
             + (f", estate {estate[0]} ({estate[1]})" if estate is not None else ""))
    if said := environments.said_to_fall_away(env.name, context.current().manifest_data()):
        print(f"warning: {said}", file=sys.stderr)
    driver = backend.resolve(env, drivable_backends())
    with _in_words("deploy:up"):
        _refuse_anothers(env, _held(env, driver))
        return driver.deploy(env, resolved)


def down(version: str = "") -> int:
    """Remove a deployment - a client's installed `version`, or a server's environment.

    A client needs the version because `up` installed one directory per version: removing "the
    deployment" without saying which would mean guessing which of them somebody meant.
    """
    source = deployment.declared()
    if source.application == deployment.CLIENT:
        resolved = deployment.resolve(version, source, newest=_newest, serves=_serves)
        _refuse_a_local_client(resolved)
        target = _install_root(source, resolved)
        if not target.is_dir():
            raise ValueError(
                f"{target} is not there, so nothing was removed. Installed versions are the directories "
                f"under {Path(source.into).expanduser()}")
        shutil.rmtree(target)
        log.ok(f"{resolved.tag} is removed from {target}")
        return 0
    env = _environment()
    driver = backend.resolve(env, drivable_backends())
    _take_the_running_estate(env, driver)
    log.info(f"destroying {env.name} ({env.backend})")
    with _in_words("deploy:down"):
        _refuse_anothers(env, _held(env, driver))
        return driver.destroy(env)


@contextlib.contextmanager
def _in_words(where: str) -> Iterator[None]:
    """What Portainer or docker did not answer, as a sentence at the command (si#1149): a traceback through this
    kernel's code tells whoever runs an estate nothing."""
    try:
        yield
    except (portainer.PortainerError, instancerecord.Unreadable) as error:
        raise context.TaskRefused(f"{where}: {error}") from error


def _held(env: environments.Environment, driver: backend.Backend) -> "instancerecord.Held | None":
    """What lies under this environment's name, asked of a backend that can answer, as the kernel's Portainer and
    docker can; None where there is nothing or the backend cannot say."""
    ask = getattr(driver, "held", None)
    return ask(env) if callable(ask) else None


def _refuse_anothers(env: environments.Environment, held: "instancerecord.Held | None") -> None:
    """Refuse to touch what lies under this environment's name when its record says it is another deployment's, or
    when simplon did not deploy it (si#1149).

    NO RECORD, BUT SIMPLON'S: an older kernel deployed it, or the product had no estates then. That is named and taken
    over, since nothing could tell it apart later either. ANOTHER PRODUCT'S NAME is no refusal but a warning: a product
    that was renamed finds its own stack like that, and could not even take it down."""
    if held is None:
        return
    product, estate = context.current().name, instancerecord.current_estate(env.name)
    # an estate has a library and no manifest it could change
    name = ("ask whoever publishes the library for an environment with another name"
            if os.environ.get(instancerecord.LIBRARY_ENV) else "give this one another name in the manifest")
    way_out = f"Two deployments do not share one name on one machine: {name}, or remove the other"
    if not held.simplon:
        raise context.TaskRefused(f"{held.what} is there and was not deployed by simplon, so it was left alone. {way_out}. If "
                                  f"this one shall replace it, remove it where it was made; its named volumes stay")
    record = held.record
    for kind, theirs, ours in () if record is None else (
            ("environment", record.environment, env.name), ("estate", record.estate, estate)):
        if theirs and ours and theirs != ours:
            raise context.TaskRefused(f"{held.what} is {kind} {theirs}'s and not {ours}'s, so it was left alone. {way_out}. If "
                                      f"it is this one and the {kind} was renamed, take that name back, without a downtime, or "
                                      f"remove it once; its named volumes stay")
    if record is not None and record.product != product:
        log.warn(f"{held.what} was deployed by the product {record.product}, and this run takes it for {product}")
    if record is None or estate and not record.estate:
        log.warn(f"{held.what} carries no record of {'the estate' if record else 'who deployed it'}; this run takes it for "
                 f"{product}/{env.name}{f', estate {estate}' if estate else ''}")


def _take_the_running_estate(env: environments.Environment, driver: backend.Backend) -> None:
    """Hand the backend the estate the instance runs, off its record, when this run names none (si#1015).

    Never a refusal: a teardown worked without the record before there was one. What could not be read is said, and a
    backend that needs the estate still refuses by name."""
    ctx = context.current()
    document = ctx.manifest_data()
    spec = estates.declared(document)
    if spec is None or estates.named(document, spec, env.name, os.environ)[0]:
        return
    try:
        record = instancerecord.find(env, driver).record
        if record is None or not record.estate:
            return
        path = estates.resolve(record.estate, spec, Path(ctx.root), os.environ)
    except (instancerecord.Unreadable, portainer.PortainerError, ValueError) as error:
        log.warn(f"which estate '{env.name}' runs could not be read: {error}")
        return
    os.environ[estates.ESTATE_ENV] = record.estate
    os.environ[estates.ESTATE_FILE_ENV] = str(path)
    log.info(f"estate {record.estate}, from the record of what runs")


# --- operating a deployed Portainer stack (si#922) --------------------------------------------------
#
# Four generic operations a product binds with `with:` instead of writing them (biz-cockpit's backup and
# restore were the demand): stop and start a stack without removing it, the version it runs, and a one-off
# command in one of its services with a precondition that named services are not running. They are the
# Portainer backend's and nobody else's: `simplon.adapters.backend` asks a product's backend for deploy,
# destroy and status only, so an environment on another backend is refused by name.

def _portainer_target(where: str) -> "tuple[environments.Environment, portainer.PortainerTarget]":
    """The active environment and its Portainer target, or a refusal naming the backend it has instead."""
    env = _environment()
    if env.backend != portainer.BACKEND:
        raise context.TaskRefused(
            f"{where}: environment '{env.name}' has backend '{env.backend}', and this operation is the "
            f"`{portainer.BACKEND}` backend's: it stops, starts or runs in a stack Portainer holds")
    try:
        target, _ = portainer._target_for(env)
    except (ValueError, portainer.PortainerError) as error:
        raise context.TaskRefused(f"{where}: {error}") from error
    return env, target


STOP_COMMAND, START_COMMAND = "deploy:stop", "deploy:start"


def _stop_hint(env: environments.Environment) -> str:
    """How to stop this environment's stack and start it again - the product's own commands when it binds
    `deploy:stop`/`deploy:start`, else the coordinates and Portainer's own button."""
    stop_line, start_line = (environments.bound_command(command, env.name) for command in (STOP_COMMAND, START_COMMAND))
    if stop_line:
        again = f", and `{start_line}` afterwards" if start_line else ""
        return f"Stop it first with `{stop_line}`{again}"
    return (f"Stop it first - bind a command to `{STOP_COMMAND}` (and `{START_COMMAND}`), or in Portainer: Stacks -> "
            f"{env.stack} -> Stop. Not `deploy:down`: that removes the stack")


def _operate(where: str, act: "Callable[[portainer.PortainerTarget], str]") -> int:
    env, target = _portainer_target(where)
    with _in_words(where):
        _refuse_anothers(env, portainer.held(target))
        log.ok(act(target))
    return 0


def stop(ctx: typer.Context) -> int:
    """Stop the environment's stack without removing it; Portainer removes its containers, keeps the rest."""
    return _operate(ctx.command_path or STOP_COMMAND, portainer.stop)


def start(ctx: typer.Context) -> int:
    """Start the environment's stopped stack again, and wait until Portainer says it came up."""
    return _operate(ctx.command_path or START_COMMAND, portainer.start)


#: What `deploy:version --or-none` prints where there is no stack.
NOTHING_RUNS = "none"


def version(ctx: typer.Context, or_none: bool = False) -> int:
    """Print the version the environment's stack runs, read from the stack's own `SIMPLON_VERSION`.

    `or_none` makes "there is no stack" an answer rather than a refusal (si#1469), for a rollout that has to tell its
    first run from a later one. A Portainer that did not answer is red with it as without it."""
    where = ctx.command_path or "deploy:version"
    env, target = _portainer_target(where)
    try:
        stack = portainer.find_stack(target)
        if stack is None and or_none:
            print(NOTHING_RUNS)
            return 0
        if stack is None:
            raise portainer.PortainerError(
                f"there is no stack named '{target.stack_name}' on endpoint {target.endpoint_id}, so no "
                f"version runs in '{env.name}'")
        running = portainer.running_version(stack, target.stack_name)
    except portainer.PortainerError as error:
        raise context.TaskRefused(f"{where}: {error}") from error
    if stack.get("Status") == portainer.STATUS_INACTIVE:
        log.warn(f"{env.name}: stack {target.stack_name} is stopped; {running} is what it runs once started")
    print(running)
    return 0


def run_once(ctx: typer.Context, service: str = "", argv: list[str] | None = None, cwd: str = "",
             stopped: list[str] | None = None, timeout: float = portainer.RUN_TIMEOUT_S,
             extra: list[str] | None = None) -> int:
    """Run a one-off command in a new container of one service of the environment's stack.

    THE SHAPE OF `docker compose run --rm --no-deps`: the image, environment and mounts the deployed
    document gives `service`, resolved against the values Portainer holds - so the image is the running
    version's - and the container removed afterwards. `stopped` names services that must NOT be running
    (a restore that replaces a database file), refused with the way to stop them. `extra` is the caller's
    tail, appended to `argv` verbatim. The rc is the command's own.
    """
    where = ctx.command_path or "deploy:run"
    if not service or not isinstance(service, str):
        raise context.TaskRefused(f"{where}: no `service:` - bind the stack's service with `with:`")
    if not argv or not isinstance(argv, list) or not all(isinstance(word, str) for word in argv):
        raise context.TaskRefused(f"{where}: `argv:` must be a list of words, bound with `with:`; got {argv!r}")
    must_stop = list(stopped or [])
    if not all(isinstance(name, str) for name in must_stop):
        raise context.TaskRefused(f"{where}: `stopped:` must be a list of service names; got {stopped!r}")
    env, target = _portainer_target(where)
    with _in_words(where):
        _refuse_anothers(env, portainer.held(target))
    try:
        if must_stop:
            stack = portainer._existing(target)
            document = portainer._request(target, "GET",
                                          f"/stacks/{stack['Id']}/file?endpointId={target.endpoint_id}")
            declared = portainer.stack_services(document)
            unknown = [name for name in must_stop if name not in declared]
            if unknown:
                # A typo here would make the precondition hold vacuously: nothing of that name ever runs.
                raise context.TaskRefused(
                    f"{where}: `stopped:` names {', '.join(unknown)}, which stack {target.stack_name} does not "
                    f"declare ({', '.join(sorted(declared)) or 'no services'}), so it could never be running")
            running = sorted(set(must_stop) & portainer.running_services(target))
            if running:
                raise context.TaskRefused(
                    f"{where}: {', '.join(running)} of '{env.name}' {'is' if len(running) == 1 else 'are'} "
                    f"running, and this command must not run beside {'it' if len(running) == 1 else 'them'}. "
                    f"{_stop_hint(env)}")
        return portainer.run_once(target, service, [*argv, *(extra or [])], cwd=cwd, timeout=float(timeout))
    except portainer.PortainerError as error:
        raise context.TaskRefused(f"{where}: {error}") from error


#: The body each derived command runs, as `artifactschema.BODIES` spells it.
_UP, _DOWN = f"{__name__}:{up.__name__}", f"{__name__}:{down.__name__}"
_CARRIER = f"{carrier.__name__}:{carrier.up.__name__}"
#: si#1393: its `status` asks the declared package server as the administrator.
_NEXUS = "simplon.tasks.nexus:nexus_cmd"
#: si#922: the stack operations read the carrier's target and nothing else, as a destroy does.
_OPERATIONS = tuple(f"{__name__}:{body.__name__}" for body in (stop, start, version, run_once))

#: THE TASKS WHOSE NAMES THE KERNEL DERIVES (si#810, si#812), each with the body it runs. Read off the
#: catalogue's own body table rather than typed, so the coordinates are whatever `deploy:up`, `deploy:down`
#: and `deploy:carrier` are bound to.
#: si#1122 (Marco, 2026-12-13): `release:open-vsx` reads its vsix entry's `open_vsx:` names, derived the same way.
_VSIX_PUBLISH = "simplon.tasks.vsix:publish"
#: si#1170 decision 8: `release:tag` reads the App token and the job's decision the release job hands it.
_RELEASE_TAG = f"{release.__name__}:{release.tag.__name__}"
#: si#1193: the commands that read the decision the release job hands them (`releasepipeline.HANDS_NEWEST`).
_HANDED_NEWEST = (f"{image.__name__}:{image.release.__name__}", "simplon.tasks.githubrelease:publish",
                  f"{artifact.__name__}:{artifact.publish.__name__}")
#: si#1015: they ask the target what runs, so they read what a destroy reads to find it.
_STATUS, _LOGS = "simplon.tasks.monitor:status", "simplon.tasks.monitor:collect_logs"
READS: dict[str, str] = {coordinate: ref for coordinate, ref in artifactschema.BODIES.items()
                         if ref in (_UP, _DOWN, _STATUS, _LOGS, _CARRIER, _NEXUS, *_OPERATIONS, _VSIX_PUBLISH, _RELEASE_TAG, *_HANDED_NEWEST)}


def variables_read(data: Mapping[str, object], command: str) -> tuple[str, ...]:
    """The variable NAMES `task` reads out of the environment it runs in, derived from this manifest, or ()
    for a command this module does not run (si#810).

    THE GAP IT CLOSES. On the container route the launcher forwards only names somebody declared, and the
    names `deploy:up` reads - the carrier's `<url_from>_URL`/`_TOKEN` and its ghcr.io credential, the
    repository's `credential_from:` pair, the environment's `required:` and `optional:` - are declared in
    the manifest already, as carriers and environments. A product that did not repeat them under `env:
    pass:` met "PORTAINER_URL, PORTAINER_TOKEN missing" on the container route only. Decided by Marco
    2026-11-20: the kernel derives them; the product re-renders its launchers.

    Every `backend: portainer` environment counts, not only the one a run targets: the launcher is rendered
    once for all of them. Another backend contributes its `required:`/`optional:` names only (si#877): the
    kernel does not know what else a backend it does not ship reads. A manifest with no `cd: environments:`
    (a client install) derives nothing; a malformed one is refused by `parse_data`, with its own sentence.

    `deploy:carrier` had the same gap (si#812) and is answered by `carrier.variables_read`, next to the
    readers that spell its names: the Portainer admin password, the runner's registration token, the
    Proxmox API token and the kernel's state passphrase and SSH key path.
    """
    return tuple(variable_roles(data, command))


def variable_roles(data: Mapping[str, object], command: str, environment: str = "") -> dict[str, str]:
    """`variables_read`, each name with its role (si#833): what the reader that spells the name says about
    whether its value is secret. A reader cannot hand the launcher a name without saying which it is.

    `environment` narrows a deploy command's names to one environment's (si#1469): a rollout's stage runs for that one
    alone, where a launcher is rendered for all of them."""
    if command == manifest_load.FETCH:
        # si#1057: for the launcher's list alone. What the command keeps is on it already, as its own entry's name
        # (`load._reads_its_secret`). A name every launcher forwards stays off: listed, other commands would lose it.
        return {name: secrets.SECRET for name in artifactsection.fetch_secrets(data).values()
                if name not in launcherenv.FORWARDED}
    if command == "build:image":
        # si#1360: the same for the secrets an image's build is handed (`load._reads_its_build_secrets`). Not said again
        # for `release:image`, whose names below its command also keeps.
        return {name: secrets.SECRET for names in artifactsection.build_secrets(data).values() for name in names
                if name not in launcherenv.FORWARDED}
    body = READS.get(command)
    if body == _CARRIER:
        return carrier.variable_roles(dict(data))
    if body == _NEXUS:
        return carriernexus.status_roles(data)
    if body == _VSIX_PUBLISH:
        return vsixregistry.variable_roles(data)
    if body == _RELEASE_TAG:
        return release.variable_roles()
    if body in _HANDED_NEWEST:
        # si#1193: handed to a command with an `also:` only where it sets such tags (`releasepipeline._hands_newest`)
        if command in release.TAKES_ALSO and not _sets_also(data, command):
            return {}
        return release.newest_roles()
    if body is None or environments.matrix_section(data)["environments"] is None:
        return {}
    deploying = body == _UP
    registry = environments.parse_data(data)
    carriers = carrierspec.declared(data)
    roles: dict[str, str] = {}
    for env in registry.environments.values():
        if environment and env.name != environment:
            continue
        if env.backend != portainer.BACKEND:
            # si#877: what the kernel cannot know about a backend it does not ship is what it reads beyond
            # its declaration. `required:`/`optional:` IS a declaration, given to the product's backend, so a
            # deploy keeps those names, secret where `secret:` says so.
            if deploying:
                for name in (*env.required, *env.optional):
                    if roles.get(name) != secrets.SECRET:
                        roles[name] = secrets.SECRET if name in env.secret else secrets.PLAIN
            continue
        for name, role in portainer.variable_roles(env, carriers, deploying=deploying).items():
            if roles.get(name) != secrets.SECRET:
                roles[name] = role
    return roles


def may_be_unset(data: Mapping[str, object], environment: str) -> set[str]:
    """si#1469: which of `variable_roles`' names a command for `environment` runs without: its `optional:`, and what its
    Portainer needs only sometimes. Every other name counts as needed, so a reader that gains one is asked for."""
    env = environments.parse_data(data).environments[environment]
    spare = {name for name in env.optional if name not in env.required}
    if env.backend == portainer.BACKEND:
        spare |= portainer.may_be_unset(env, carrierspec.declared(data))
    return spare


def _sets_also(data: Mapping[str, object], command: str) -> bool:
    """Whether a command of the manifest runs `task` with `also:` in its `with:` (si#1193), read off the
    lowered command tree as `launcherenv` reads a command's command."""
    _, flat = treeform.lower(treeform.tree_from_areas(dict(data), {}))
    for members in flat.values():
        for spec in (members or {}).values():
            if isinstance(spec, Mapping) and spec.get(yamlwords.RUNS) == command:
                params = spec.get("with")
                if isinstance(params, Mapping) and params.get("also"):
                    return True
    return False


def variables_kept(*commands: str) -> tuple[str, ...]:
    """`variables_read` for each of `tasks` against the running product's manifest, each name once - what a
    command bound to one of them keeps when the kernel confines it (`launcherenv.confine`, si#810). Asks
    nothing of the manifest unless one of `tasks` is in `READS`.

    ON THE CONTAINER ROUTE, A NAME NO LAUNCHER CAN CARRY IS SAID HERE (si#824), once per command and before
    its body runs: the launcher left it off its list (`launcherenv.left_out`), so it arrives unset whatever
    the host set, and the reader's "not set" alone would blame the host."""
    if not any(command in READS for command in commands):
        return ()
    data = context.current().manifest_data()
    roles: dict[str, str] = {}
    for command in commands:
        for name, role in variable_roles(data, command).items():
            if roles.get(name) != secrets.SECRET:
                roles[name] = role
    # si#833: the kept names' secret values are registered before the body runs, so every sink redacts them.
    secrets.register_present(roles)
    names = tuple(roles)
    if os.environ.get("DELIVERY_ROUTE") == "inside":
        for name in names:
            if not launcherenv.forwardable(name):
                log.warn(launcherenv.cannot_carry(name))
    return names
