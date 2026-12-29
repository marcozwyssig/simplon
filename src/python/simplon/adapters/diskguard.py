"""Docker-disk guard: prune dangling images + build cache when the docker data filesystem runs low, so a
full disk never silently breaks an initdb-style bootstrap or a container deploy. The parse/decision is
simplon.adapters.disk; this wires it to the real df probe + prune via a Host. The consuming product owns the
enable toggle + the threshold and calls this.

THREE FUNCTIONS, THREE MOMENTS, and keeping them apart is the whole of si#327's repair:

  * `disk_guard` - best effort, DURING a run: notice a low disk and prune it, then carry on either way.
  * `preflight`  - BEFORE a run: decide whether this machine is fit to start a job on, and say no.
  * `cleanup`    - AFTER a run: give back what this run took, whatever the run's own verdict was.

WHY THE PREFLIGHT DOES NOT REUSE THE GUARD'S PROBE, recorded rather than quietly repaired because the
guard has a consumer (`simplon.adapters.labhost`) and changing what it does is a separate argument. The guard probes
with `df -P <dir> 2>/dev/null | tail -1`, and in a pipeline the exit status is `tail`'s, so it is 0 even
when `df` failed; the empty output then parses as "unparseable" and the guard returns 0 - "skip silently".
For a best-effort pruner that is defensible. For a preflight it is the defect this repository hunts: a
machine nobody could measure would report as a machine with room. So the preflight probes WITHOUT a pipe,
keeps `df`'s own exit status, folds stderr into the output so the reason can be printed, and distinguishes
"could not measure" from "fine" - see `simplon.adapters.disk.verdict`.
"""
from __future__ import annotations

import json
import os
import shlex
import shutil
from collections.abc import Sequence
from datetime import datetime, timedelta, timezone

from simplon.adapters import disk
from simplon.kernel import log
from simplon.adapters.host import Host
from simplon.kernel.run import Result, run


#: What the build cache is pruned down to after a job, and the reason there is a filter at all: an
#: unfiltered `builder prune -af` on every run trades a full disk for a cold build every time, which is
#: the cost nobody measures until the pipeline is twice as slow. 24h keeps today's cache and drops the
#: layers no job has touched since yesterday.
CLEANUP_HOURS = 24

#: The filesystem a preflight looks at when the docker data directory cannot be measured - which is the
#: normal state on a runner whose engine arrives through `DELIVERY_DOCKER_BOOTSTRAP` inside the job, so
#: the first step runs before /var/lib/docker exists.
FALLBACK_DIR = "/"

#: How long one prune may take. The cleanup is a job's last step, and one that hangs would hold the machine.
PRUNE_TIMEOUT_S = 600.0
#: How long docker may take to say what there is.
LOOK_TIMEOUT_S = 60.0


def probe(host: Host, path: str, min_free: int, flags: str = "-P") -> "tuple[str, int | None, str]":
    """`(state, free-%, the line we read)` for one filesystem - the honest probe described in the head.

    No pipe, so the exit status is `df`'s own; `2>&1` so a refusal is readable in the message instead of
    being sent to /dev/null and reported as "unparseable". `flags="-Pi"` asks for its files instead of its space.
    """
    res = host.sh(f"df {flags} {shlex.quote(path)} 2>&1")
    line = (res.out or "").strip().splitlines()[-1:] or [""]
    if not res.ok:
        return disk.UNKNOWN, None, line[0]
    state, free = disk.verdict(line[0], min_free)
    return state, free, line[0]


def preflight(host: Host | None = None, *, min_free_pct: int = disk.DEFAULT_MIN_FREE_PCT,
              docker_data_dir: str = "/var/lib/docker", also: Sequence[tuple[str, str]] = ()) -> int:
    """Refuse to start a job on a machine that is too full to finish one. 1 when a disk is low.

    `also` names more directories as `(what it is, path)` (si#1437): the job's temporary directory is often a tmpfs
    with a size and a number of files of its own, and the workspace may lie on a third disk. Directories on one disk
    share one line, and every disk is said before the answer is no. A disk is full when it has no space OR no files
    left to give; both end in the same `No space left on device`.

    THE FAILURE THIS REPLACES was measured on this repository's own CI, twice on one commit: every gate
    green, then `build image` dying eight minutes in with `E: You don't have enough free space in
    /var/cache/apt/archives/`, and on the second run the step ending with `conclusion: null`, no log at
    all and the runner going offline. Neither text mentions a disk. A step that costs one second and says
    "12% free, this job will not finish" is the difference between a diagnosis and an afternoon.

    IT NEEDS NO DOCKER. `df` does not, and a runner whose engine is installed inside the job has no
    docker at the moment this runs - which is exactly when it is most useful.

    AN UNMEASURABLE DISK DOES NOT FAIL THE JOB, and that is a decision rather than an oversight: a
    preflight that blocked every build because `df` changed its output would cost more than the defect it
    guards. It warns instead, and the warning is the part that was missing - see the head.
    """
    host = host or Host()
    disks: dict[tuple[str, str], tuple[list[str], str, str, int]] = {}
    for what, path in (("docker's data", docker_data_dir), *also):
        state, free, line = probe(host, path, min_free_pct)
        if state == disk.UNKNOWN and path == docker_data_dir and path != FALLBACK_DIR:
            path = FALLBACK_DIR
            state, free, line = probe(host, path, min_free_pct)
        if free is None:
            log.warn(f"could not measure the disk at {path} ({what}); this job may still die of a full one. "
                     f"df said: {line or '(nothing)'}")
            continue
        fields = line.split(None, 5)
        disks.setdefault((fields[0], fields[-1]), ([], path, state, free))[0].append(what)
    low = False
    for whats, path, state, free in disks.values():
        files_state, files_free, files_line = probe(host, path, min_free_pct, "-Pi")
        # `-` is a filesystem without a fixed number of files (btrfs, a tmpfs without the limit): nothing can run out.
        if files_state == disk.UNKNOWN and files_line.split()[4:5] != ["-"]:
            log.warn(f"could not count the files {path} can still take; df said: {files_line or '(nothing)'}")
        found = f"{path} ({', '.join(whats)}) has {free}% free"
        if files_free is not None:
            found += f", and {files_free}% of the files it can hold"
        if disk.LOW not in (state, files_state):
            log.ok(found)
            continue
        low = True
        log.error(f"{found} (< {min_free_pct}%); refusing to start a job that is going to run out. Free space on the "
                  f"runner and run it again" + (" - `docker system prune -af --filter until=48h`, "
                                                "`docker builder prune -af`" if "docker's data" in whats else ""))
    return 1 if low else 0


def cleanup() -> int:
    """Give back what earlier runs took: the build cache of every builder and the images nobody can name, both only
    when older than `CLEANUP_HOURS`. 1 when docker refused any of it.

    EVERY BUILDER (si#1437), because each keeps a cache of its own: `docker builder prune` empties the one in use, and
    the cache of the builder a multi-platform build made grew beside it until the machine was full.

    ONLY THIS MACHINE. An engine or a builder reached over the network belongs to somebody else as well.

    NO VOLUME, AND NO IMAGE WITH A TAG OR A DIGEST. A runner with a persistent volume would lose it, and a cleanup step
    that destroys state nobody asked it to destroy is worse than the disk it was freeing. The age is what keeps several
    runners on one docker apart: what another job builds now is younger.

    IT RETURNS NON-ZERO ON A REFUSAL, and whether that is fatal is the WORKFLOW's call rather than this
    function's - a generated cleanup step carries `continue-on-error:` for exactly that reason. Returning
    0 for a prune that did not happen is the defect this repository hunts, one seam further along.
    """
    if shutil.which("docker") is None:
        log.info("no `docker` on PATH, so there is no build cache to prune")
        return 0
    engine, builders = _on_this_machine(""), _builders()
    prunes = [(f"build cache of builder {f'{at} of {len(builders or ())}' if in_ci() else repr(name)}", name,
               ["docker", "buildx", "prune", "--builder", name]) for at, name in enumerate(builders or (), 1)]
    if builders is None and engine:
        prunes = [("engine's build cache", "", ["docker", "builder", "prune"])]
    refused = False
    for what, name, argv in prunes:
        res = run([*argv, "-af", "--filter", f"until={CLEANUP_HOURS}h"], timeout=PRUNE_TIMEOUT_S)
        if res.ok:
            freed = [line.strip() for line in (res.out or "").splitlines() if line.lower().startswith("total")]
            log.ok(f"{what} older than {CLEANUP_HOURS}h pruned" + (f" ({freed[-1]})" if freed else ""))
        else:
            refused = True
            why = _why(res)
            log.warn(f"the {what} was NOT reclaimed ({why.replace(name, '...') if name and in_ci() else why})")
    if not engine:
        log.info("the docker in use is on another machine, or did not say where it is; its images are left alone")
        return int(refused)
    return int(_remove_unnamed_images() or refused)


def in_ci() -> bool:
    """Whether this prints into a GitHub Actions log, which gets sizes and counts and no name found on the machine."""
    return os.environ.get("GITHUB_ACTIONS") == "true"


def _why(res: Result) -> str:
    return f"not done after {PRUNE_TIMEOUT_S:g} s" if res.timed_out else f"rc {res.rc}: {(res.err or res.out).strip()}"


def _remove_unnamed_images() -> bool:
    """Remove the old images with neither a tag nor a digest, and answer whether docker refused.

    By id and not by `docker image prune`: on docker's classic image store that one also takes an image pulled by its
    digest, and its `until` asks when the image was built, not when it came here."""
    listed = run(["docker", "image", "ls", "--quiet", "--no-trunc", "--filter", "dangling=true"], timeout=LOOK_TIMEOUT_S)
    ids = list(dict.fromkeys(listed.out.split())) if listed.ok else []
    shown = run(["docker", "image", "inspect", "--format", "{{.Id}}|{{.Created}}|{{len .RepoTags}}|{{len .RepoDigests}}",
                 *ids], timeout=LOOK_TIMEOUT_S) if ids else listed
    # One that vanished meanwhile makes the whole answer red, with the others in it.
    if not shown.ok and not (ids and shown.out.strip()):
        log.warn(f"the images without a name were NOT looked at ({_why(shown)})")
        return True
    before = datetime.now(timezone.utc) - timedelta(hours=CLEANUP_HOURS)
    old = [each for each, built, tags, digests in (line.split("|") for line in shown.out.split() if ids)
           if tags == digests == "0" and _built_before(built, before)]
    if not old:
        log.ok(f"no image without a name is older than {CLEANUP_HOURS}h")
        return False
    res = run(["docker", "image", "rm", *old], timeout=PRUNE_TIMEOUT_S)
    # Without force docker keeps an image a container uses; that, and one another runner removed first, is no refusal.
    kept = [line for line in res.err.splitlines() if "conflict:" in line]
    other = [line for line in res.err.splitlines() if line.strip() and "conflict:" not in line and "No such image" not in line]
    if not res.ok and (other or res.timed_out or not res.err.strip()):
        log.warn(f"some of the images without a name were NOT removed "
                 f"({'; '.join(other) or _why(res)})")
        return True
    log.ok(f"images without a name older than {CLEANUP_HOURS}h: {len(old)} found, {len(kept)} kept because a container "
           f"uses them")
    return False


def _built_before(built: str, moment: datetime) -> bool:
    try:
        return datetime.fromisoformat(built) < moment
    except (ValueError, TypeError):   # no date, or one without a zone: the age is not known
        return False


def _on_this_machine(endpoint: str) -> bool:
    """Whether `endpoint`, a socket or the name of a docker context ("" is the one in use), is on this machine. What
    docker cannot say is not."""
    if "://" not in endpoint:
        found = run(["docker", "context", "inspect", "--format", "{{.Endpoints.docker.Host}}", *filter(None, [endpoint])],
                    timeout=LOOK_TIMEOUT_S)
        endpoint = found.out.strip() if found.ok else ""
    return endpoint.startswith(("unix://", "npipe://"))


def _builders() -> "list[str] | None":
    """The builders of this user whose cache lies on this machine and can be pruned now; the others are said. None when
    docker does not list them, which is said too: then only the engine's own cache is known."""
    listed = run(["docker", "buildx", "ls", "--format", "json"], timeout=LOOK_TIMEOUT_S)
    found: dict[str, dict[str, object]] = {}   # by name: buildx 0.39.1 prints a builder once per node
    unread = not listed.ok
    for line in listed.out.splitlines() if listed.ok else ():
        try:
            entry = json.loads(line)
            found.setdefault(str(entry["Name"]), entry)
        except (ValueError, KeyError, TypeError):
            unread = True
    if unread or not found:
        log.warn("`docker buildx ls` could not be read, so builders beside the "
                 + ("ones named here" if found else "engine's own") + " were not looked at")
    if not found:
        return None
    names: list[str] = []
    elsewhere: list[str] = []
    stopped: list[str] = []
    for name, entry in found.items():
        given = entry.get("Nodes")
        nodes = [node for node in given if isinstance(node, dict)] if isinstance(given, list) else []
        # A `docker` builder is the engine of one docker context; only the current one is this job's.
        if ((entry.get("Driver") == "docker" and not entry.get("Current") and name != "default")
                or not all(str(node.get("Endpoint") or "") and _on_this_machine(str(node["Endpoint"])) for node in nodes)):
            elsewhere.append(name)
        elif not any(node.get("Status") == "running" for node in nodes):
            stopped.append(name)
        else:
            names.append(name)
    if elsewhere:
        log.info(f"{_builder_names(elsewhere)} of another machine or docker context left alone")
    if stopped:
        log.warn(f"{_builder_names(stopped)} that does not run keeps its cache; `docker buildx rm <name>` gives it back")
    return names


def _builder_names(names: Sequence[str]) -> str:
    return f"{len(names)} builder{'s' * (len(names) > 1)}" + ("" if in_ci() else f" ({', '.join(map(repr, names))})")


def disk_guard(host: Host | None = None, *, min_free_pct: int = 15,
               docker_data_dir: str = "/var/lib/docker") -> int:
    """Prune when the docker data fs free-% drops below min_free_pct. Pure decision via simplon.adapters.disk;
    the df probe + prune are the only I/O. A docker-less host is a no-op. Returns 0 (best-effort)."""
    if shutil.which("docker") is None:
        return 0
    host = host or Host()
    res = host.sh(f"df -P {docker_data_dir} 2>/dev/null | tail -1")
    if not res.ok:
        return 0
    used = disk.used_pct(res.out or "")
    if used is None:  # unparseable -> skip silently
        return 0
    free = disk.free_pct(used)
    if not disk.should_prune(free, min_free_pct):
        return 0
    log.warn(f"docker data disk {free}% free (< {min_free_pct}%); pruning dangling images + build cache")
    run(["docker", "image", "prune", "-f"])
    run(["docker", "builder", "prune", "-f"])
    res = host.sh(f"df -P {docker_data_dir} 2>/dev/null | tail -1")
    used = disk.used_pct(res.out or "")
    if used is None:
        log.ok("prune done")
    else:
        log.ok(f"prune done; docker data disk now {disk.free_pct(used)}% free")
    return 0
