"""`support:disk-guard` (si#1055): prune docker's dangling images and build cache when its disk runs low.

The engine is `simplon.adapters.diskguard`. This is the placed command over it: the product names the two
environment variables its people know (`enabled_env`, `min_free_env`), and the note about the Nexus cache volume
comes from the manifest's own `nexus:` section, where there is one.

BEST EFFORT, AND EVERY OUTCOME IS SAID. The command is a step in front of work, so a disk it could not measure or
a prune docker refused is a warning and rc 0: the work may still succeed, and `runner:disk-preflight` is the task
that says no. What it does not do is stay silent, which is what the engine's own `disk_guard` does for "no docker",
"unreadable" and "enough" alike. Red is only a setting nobody can read, because a guard that guessed its own switch
or bar would be off, or prune, without anybody having said so.
"""
from __future__ import annotations

import os
import shutil

from simplon.adapters import disk, diskguard, nexusproxy
from simplon.adapters.host import Host
from simplon.kernel import log
from simplon.manifest import context

DOCKER_DATA_DIR = "/var/lib/docker"
#: What is reclaimed: both are rebuilt by the next build. Never a volume.
PRUNES = (("dangling images", ("image", "prune", "-f")), ("build cache", ("builder", "prune", "-f")))


def guard(enabled_env: str = "", min_free_env: str = "") -> int:
    """Prune dangling images and build cache when docker's disk is low. Red only for a setting it cannot read."""
    try:
        enabled = _enabled(enabled_env)
        bar = _min_free(min_free_env)
        nexus = nexusproxy.config() if nexusproxy.SECTION in context.current().manifest_data() else None
    except ValueError as unreadable:
        log.error(str(unreadable))
        return 1
    if not enabled:
        log.info(f"the disk guard is off ({enabled_env}=0)")
        return 0
    if shutil.which("docker") is None:
        log.info("no `docker` on PATH, so there is nothing to prune")
        return 0
    host = Host()
    state, free, line = diskguard.probe(host, DOCKER_DATA_DIR, bar)
    if state == disk.UNKNOWN:
        log.warn(f"could not measure docker's disk at {DOCKER_DATA_DIR}, so nothing was pruned. "
                 f"df said: {line or '(nothing)'}")
        return 0
    if state == disk.ENOUGH:
        log.ok(f"docker's disk has {free}% free, nothing to prune")
        return 0
    log.warn(f"docker's disk has {free}% free (< {bar}%); pruning dangling images and build cache")
    for what, argv in PRUNES:
        pruned = host.docker(*argv)
        if not pruned.ok:
            log.warn(f"docker did not prune the {what} (rc {pruned.rc}): {(pruned.err or pruned.out or '').strip()}")
    after, now, _ = diskguard.probe(host, DOCKER_DATA_DIR, bar)
    if after == disk.ENOUGH:
        log.ok(f"docker's disk now has {now}% free")
    else:
        log.warn("docker's disk could not be measured again" if now is None
                 else f"docker's disk is still low: {now}% free (< {bar}%)")
    if nexus is not None:
        _nexus_note(nexus, host, free if now is None else now, bar)
    return 0


def _enabled(name: str) -> bool:
    """Whether the guard is on: unless the product's variable says `0`."""
    value = os.environ.get(name, "").strip() if name else ""
    if value not in ("", "0", "1"):
        raise ValueError(f"{name}={value!r} says neither on nor off; it is 1 (the default) or 0")
    return value != "0"


def _min_free(name: str) -> int:
    """The free-% bar: the product's variable, or the kernel's default."""
    value = os.environ.get(name, "").strip() if name else ""
    if not value:
        return disk.DEFAULT_MIN_FREE_PCT
    if not (value.isascii() and value.isdigit() and int(value) <= 100):
        raise ValueError(f"{name}={value!r} is not a percentage; it is a whole number from 0 to 100 "
                         f"(default {disk.DEFAULT_MIN_FREE_PCT})")
    return int(value)


def _nexus_note(cfg: nexusproxy.NexusConfig, host: Host, free: int | None, bar: int) -> None:
    """On a disk that is still low, name the Nexus cache volume this guard leaves alone (netctl#994)."""
    listed = host.docker("volume", "ls", "-q", "--filter", f"name={cfg.volume}")
    if not listed.ok:
        log.warn(f"docker did not list its volumes, so whether `{cfg.volume}` takes the space is unknown")
        return
    note = nexusproxy.volume_guard_note(cfg, free, bar, bool((listed.out or "").strip()))
    if note:
        log.warn(note)
