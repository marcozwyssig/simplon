"""`backend: docker` - one container of the product's own image on this machine, driven by the environment's
data (si#880).

The third backend the kernel ships, for the reason the other two give: nothing in it is product knowledge.
agile-cockpit wrote it first (`orchestrator/local_backend.py`, 130 lines) and every line was either data -
a container name, a port, a volume, a required variable - or a mechanism any product with one server image
would write the same way. The data now stands in the environment's `container:` block; this is the
mechanism.

THE NAME IS `docker`, NOT `local` (decision F7, 2026-12-08). `local` means "the local tree and data" to
`environments.Provider.is_local` and to the dev-servers guard; shipped under that name, the dev servers would
accept a docker environment, and a product that dropped its own `local` registration would silently get a
`docker run`. So `local` stays the product's to register, and the guard and `is_local` are unchanged. An
environment that names `docker` with no `container:` is refused by the run, not by the load: a product may
register its own `docker`, and `deploy.drivable_backends` lets that registration win.

WHAT `deploy up` DOES, in order, and each step is the one before it has a reason to come first:

1. The image: `local` is what `build:image` tags for the entry `deploy: source:` names; a tag is
   `<registry>/<repository>:<tag>` from the same entry, pulled. A `local` image the daemon does not hold is
   refused rather than pulled - pulling it would deploy something the build did not make.
2. The HEALTHCHECK floor, read from that image: start-period + retries x interval. A budget under it can
   only time out mid-`starting` and report "slow" where the truth is "dead", and an image with no
   HEALTHCHECK cannot be judged at all - the gate would read `none` and fail after the container started.
   Both are refused before `docker run` (a diagnosis, decided 2026-12-08). A `container:` with no
   `health_budget_s:` takes the floor as its budget (decided 2026-12-09).
3. `docker run -d --pull never`, the declared values passed by NAME (`-e NAME`, the value in the child's
   environment and never on argv, si#833). `--pull never` because step 1 already decided which image this
   is, and the run must start that one.
4. The health gate (`healthgate.settle`) on the container's own HEALTHCHECK: `docker run -d` returns once the
   container exists, which says nothing about whether the application in it answers.

A missing `required:` value never reaches this module: `deploy.up` refuses it by name before any backend
runs (si#877).
"""
from __future__ import annotations

import json
import math
from pathlib import Path
from typing import TYPE_CHECKING

from simplon.adapters import docker, healthgate, hostpath, instancerecord, portainer
from simplon.kernel import limits, log
from simplon.kernel.run import run
from simplon.kernel.steps import Phase, run_phases
from simplon.manifest import context, deployment, environments
from simplon.tasks import image

if TYPE_CHECKING:  # pragma: no cover - typing only
    from simplon.manifest.deployment import Version
    from simplon.manifest.environments import Container, Environment

#: The `backend:` tag an environment names to reach this.
BACKEND = environments.DOCKER

#: docker's own HEALTHCHECK defaults, which `docker image inspect` leaves out when the Dockerfile did
#: (https://docs.docker.com/reference/dockerfile/#healthcheck; measured 2026-12-08, docker 29.10.1: an image
#: with `HEALTHCHECK CMD true` and no options inspects as `{"Test":["CMD-SHELL","true"]}`, one with no
#: HEALTHCHECK as `null`).
DEFAULT_INTERVAL_S = 30
DEFAULT_RETRIES = 3

#: How long `docker run -d` and `docker rm -f` may take. Neither pulls (`--pull never`), so both answer in
#: seconds when the daemon does.
DOCKER_TIMEOUT_S = 120.0

_NS = 1_000_000_000


class DockerContainerBackend:
    """The lifecycle triad of `simplon.adapters.backend.Backend`, against the environment's one container."""

    name = BACKEND

    def deploy(self, env: "Environment", version: "Version") -> int:
        spec = _container(env)
        ref = _reference(version)
        record = instancerecord.current(env, version)
        docker.ensure_docker()
        budget = 0

        def held() -> int:
            if version.builds:
                if not image.present_locally(ref):
                    raise context.TaskRefused(
                        f"environment '{env.name}': `{deployment.LOCAL}` deploys what `build:image` tagged, "
                        f"{ref}, and this machine's docker does not hold it, so nothing was started. Build it "
                        f"first; pulling it instead would deploy something the build did not make")
                return 0
            pulled = run(["docker", "pull", ref], capture=False, timeout=limits.DOCKER_PULL, terminal=False)
            if not pulled.ok:
                log.warn(f"docker pull {ref} failed (rc {pulled.rc}"
                         f"{', timed out' if pulled.timed_out else ''}), so nothing was started")
                return pulled.rc or 1
            return 0

        def started() -> int:
            nonlocal budget
            floor = healthcheck_floor(ref)
            # decided 2026-12-09: no `health_budget_s:` means the floor; an explicit one under it is refused
            budget = floor if spec.health_budget_s is None else spec.health_budget_s
            if budget < floor:
                raise context.TaskRefused(
                    f"environment '{env.name}': `container: health_budget_s: {budget}` is under "
                    f"{ref}'s HEALTHCHECK floor of {floor}s (start-period + retries x interval), so the gate "
                    f"could only give up while the container is still starting, and nothing was started. "
                    f"Declare at least {floor}, or leave it out and the floor is the budget")
            values = portainer.stack_values(env)
            argv = ["docker", "run", "-d", "--pull", "never", "--name", spec.name,
                    *instancerecord.label_args(record)]
            for port in spec.ports:
                argv += ["-p", port]
            for volume in spec.volumes:
                argv += ["-v", volume_argv(volume, Path(context.current().root))]
            for name in values:
                argv += ["-e", name]
            argv.append(ref)
            log.info(f"starting container {spec.name} from {ref}")
            up = run(argv, env=values, timeout=DOCKER_TIMEOUT_S)
            if not up.ok:
                log.warn(f"docker run failed (rc {up.rc}): {(up.err or '').strip()}")
                return up.rc or 1
            return 0

        def healthy() -> int:
            return healthgate.settle(healthgate.HealthGateSpec(
                subjects=(spec.name,), budget_s=budget, label="container",
                proves="the image's own HEALTHCHECK passes",
                remediation=f"`docker logs {spec.name}` says why; `deploy {env.name} down` removes it"))

        return run_phases("deploy:up", [
            Phase("image", held, f"This machine's docker holds {ref}"),
            Phase("container", started, f"docker starts {spec.name}"),
            Phase("health", healthy, "The image's own HEALTHCHECK passes")])

    def destroy(self, env: "Environment") -> int:
        """`docker rm -f`. A container that is not there is the goal state; any other failure is the rc.

        docker 29.10.1 answers `rm -f` of an unknown container with rc 0 and no output (measured
        2026-12-08), so the two outcomes are told apart by docker printing the name it removed."""
        spec = _container(env)
        docker.ensure_docker()
        removed = run(["docker", "rm", "-f", spec.name], timeout=DOCKER_TIMEOUT_S)
        said = (removed.err or removed.out or "").strip()
        if removed.ok and spec.name in (removed.out or "").split():
            log.ok(f"container {spec.name} removed")
            return 0
        if removed.ok or (not removed.timed_out and healthgate.no_such(said)):
            log.ok(f"no container {spec.name}, so there was nothing to remove")
            return 0
        log.warn(f"docker rm -f {spec.name} failed (rc {removed.rc}): {said}")
        return removed.rc or 1

    def status(self, env: "Environment") -> str:
        """`<status> <health>`, `absent`, or docker's own error - "could not ask" never reads as "not there".

        `docker container inspect`, not `docker inspect`: the latter answers for ANY object of that name, and
        measured 2026-12-08 (docker 29.10.1) a removed container whose volume carries its name was reported as
        an inspect of the volume ("map has no entry for key State") instead of absent."""
        spec = _container(env)
        inspected = run(["docker", "container", "inspect", "--format",
                         "{{.State.Status}}{{if .State.Health}} {{.State.Health.Status}}{{end}}", spec.name],
                        timeout=healthgate.INSPECT_TIMEOUT_S)
        said = (inspected.err or inspected.out or "").strip()
        if inspected.ok:
            return f"{env.name}: container {spec.name} {(inspected.out or '').strip()}"
        if not inspected.timed_out and not inspected.not_started and healthgate.no_such(said):
            return f"{env.name}: container {spec.name} absent"
        return f"{env.name}: container {spec.name} unknown (docker could not be asked: {said or inspected.rc})"

    def held(self, env: "Environment") -> "instancerecord.Held | None":
        """Whose the container is that has this environment's name now (si#1149). One without a record counts as simplon's:
        before 0.88.0 none was written, and nothing else on the container tells the two apart."""
        found = instancerecord.inspected([_container(env).name])
        if not found:
            return None
        return instancerecord.Held(f"container {_container(env).name}", found[0].record, True)

    def instance(self, env: "Environment") -> instancerecord.Found:
        """The one container by its declared name, with the record it carries (si#1015)."""
        containers = instancerecord.inspected([_container(env).name], env.secret)
        return instancerecord.Found(containers, instancerecord.newest(containers))


def _container(env: "Environment") -> "Container":
    """The environment's `container:` block, or a refusal naming the two ways out."""
    if env.container is None:
        raise context.TaskRefused(
            f"environment '{env.name}' names backend `{BACKEND}`, which the kernel realises as one container "
            f"of the product's image, and it declares no `container:` - so nothing says what to start. "
            f"Declare `container: {{ name: ..., ports: [...], volumes: [...], health_budget_s: ... }}`, or "
            f"register the product's own `{BACKEND}` backend")
    return env.container


def volume_argv(volume: str, root: Path) -> str:
    """One `volumes:` entry as `-v` takes it. A NAMED volume (`cockpit-data:/data`) goes as written; a BIND
    (a source starting `/` or `.`) has its source resolved against the product root and moved onto the host
    through `hostpath.translate`: on the container route the daemon resolves a bind source against the HOST,
    and an untranslated one mounts an empty directory it creates there, rc 0 and no message (si#201)."""
    source, colon, rest = volume.partition(":")
    if not colon or not source.startswith(("/", ".")):
        return volume
    path = Path(source) if source.startswith("/") else root / source
    return f"{hostpath.translate(path)}:{rest}"


def _reference(version: "Version") -> str:
    """The image a deployment of `version` starts: `local` is the reference `build:image` tags for the entry
    `deploy: source:` names, computed the way `image.build` computes it; a tag is that entry's registry
    reference with the tag."""
    source = deployment.declared()
    if not version.builds:
        return f"{source.reference}:{version.tag}"
    ctx = context.current()
    cfg = image.declared(ctx.manifest_data(), source.name, source=ctx.manifest_path.name)
    derived = image.build_arguments(cfg, Path(ctx.root)).get(image.VERSION_ARG, "")
    return image.reference(cfg, image.resolve_tag(cfg, "", derived))


def healthcheck_floor(ref: str) -> int:
    """The seconds `ref`'s HEALTHCHECK needs before docker can call it unhealthy: start-period + retries x
    interval, docker's defaults where the Dockerfile left one out. Refuses an image with no HEALTHCHECK."""
    inspected = run(["docker", "image", "inspect", "--format", "{{json .Config.Healthcheck}}", ref],
                    timeout=healthgate.INSPECT_TIMEOUT_S)
    if not inspected.ok:
        raise context.TaskRefused(
            f"{ref} could not be inspected for its HEALTHCHECK, so nothing was started: "
            f"{(inspected.err or inspected.out or '').strip() or f'rc {inspected.rc}'}")
    check = json.loads((inspected.out or "").strip() or "null") or {}
    test = check.get("Test") or []
    if not test or test[0] == "NONE":
        raise context.TaskRefused(
            f"{ref} declares no HEALTHCHECK, so the health gate cannot tell a container that serves from one "
            f"that died, and nothing was started. Add a HEALTHCHECK to its Dockerfile")
    interval = (check.get("Interval") or DEFAULT_INTERVAL_S * _NS) / _NS
    retries = check.get("Retries") or DEFAULT_RETRIES
    start = (check.get("StartPeriod") or 0) / _NS
    return math.ceil(start + retries * interval)
