"""`monitor:status` and `monitor:collect-logs`: what runs in an environment, and its logs (si#1015, si#684).

Both ask `instancerecord.find`, so both know the same instance: the backend's own answer, or the containers that carry
the environment's record. NOTHING RUNNING IS AN ANSWER, said by name with rc 0. NOT BEING ABLE TO ASK IS RED.
"""
from __future__ import annotations

import gzip
import re
from pathlib import Path

from simplon.adapters import backend, instancerecord, portainer
from simplon.kernel import log, secrets
from simplon.manifest import context
from simplon.tasks import deploy

#: Where `collect-logs` writes when the product names no directory.
LOG_DIR = "build/logs"
_SUFFIX = ".log.gz"


def status() -> int:
    """Say what runs in the environment, and which version since when."""
    env = deploy._environment()
    driver = backend.resolve(env, deploy.drivable_backends())
    try:
        print(driver.status(env))
        found = instancerecord.find(env, driver)
    except NotImplementedError:
        log.error(f"backend '{env.backend}' of environment '{env.name}' cannot say what runs: its `status` is not built")
        return 1
    except (instancerecord.Unreadable, portainer.PortainerError) as error:
        log.error(f"what runs in '{env.name}' could not be read: {error}")
        return 1
    if found.record is not None:
        print(f"{env.name}: {found.record.said()}")
    elif found.containers:
        print(f"{env.name}: running, not recorded{f' ({found.note})' if found.note else ''}")
    for container in found.containers:
        print(f"  {container.name}  {container.state}")
    if not found.containers:
        _none(env.name, found)
    return 0


def _none(name: str, found: instancerecord.Found) -> None:
    """Say that there are no containers, or that none was found where an unrecorded one may be running."""
    if found.sure:
        log.info(f"{name}: no containers{f' ({found.note})' if found.note else ''}")
    else:
        log.warn(f"{name}: no containers with the record of this environment ({found.note})")


def collect_logs(into: str = "") -> int:
    """Write the log of every container of the environment's instance, gzipped, into one directory.

    Red when containers are there and not one log could be read; a single unreadable one is a warning by name. The
    values of the environment's `secret:` names are masked: `instancerecord` registers what the instance holds.
    """
    env = deploy._environment()
    driver = backend.resolve(env, deploy.drivable_backends())
    try:
        found = instancerecord.find(env, driver)
    except (instancerecord.Unreadable, portainer.PortainerError) as error:
        log.error(f"what runs in '{env.name}' could not be read, so no log was collected: {error}")
        return 1
    directory = Path(context.current().root) / (into or LOG_DIR)
    for old in directory.glob(f"*{_SUFFIX}"):  # an earlier run's log would read as this one's
        old.unlink()
    if not found.containers:
        _none(env.name, found)
        log.info("no log was collected")
        return 0
    directory.mkdir(parents=True, exist_ok=True)
    if env.secret and not found.settled:
        log.warn(f"a secret one container is given under another name than {', '.join(env.secret)} may stand in these logs "
                 f"in clear, because the containers may run with values the stack no longer holds: {found.note}")
    # all are read before the first is written: reading one registers the values its container holds, and another
    # container's log may print them
    texts: dict[str, str] = {}
    for container in found.containers:
        try:
            texts[container.name] = found.read(container)
        except (instancerecord.Unreadable, portainer.PortainerError) as error:
            log.warn(f"the log of {container.name} could not be read: {error}")
    for name, text in texts.items():
        file = directory / f"{re.sub(r'[^a-zA-Z0-9_.-]', '-', name)}{_SUFFIX}"
        file.write_bytes(gzip.compress(secrets.redact(text).encode("utf-8")))
    said = f"{len(texts)} of {len(found.containers)} container log(s) of '{env.name}' written to {directory}"
    if not texts:
        log.error(said)
        return 1
    log.ok(said)
    return 0
