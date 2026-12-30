"""How many processes `test simplon` runs its tests in (si#1435): what this machine's cores and memory carry.

Every number is read where a limit of this process shows. A container on an ordinary docker sees its host's `/proc/meminfo`, so
the cgroup has the word there; an LXC has the word in `/proc/meminfo`, and `max` in its cgroup. The smaller of both is taken.
Only cgroup v2 is read: a limit of v1 is not seen.
"""
from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path

from simplon.kernel import log, steps

#: What one process of the suite takes, with the tools its tests start: 600 MB at most were measured in the process, 530 on average.
WORKER_MB = 750
#: What is kept free beside them for the containers of the e2e files. Nexus may take 3.4 GB, and its tests skip below 5 GB.
CONTAINERS_MB = 4500
#: No more than the kernel runs side by side by itself, and for its reason (`steps.DEFAULT_MAX_PARALLEL`): from here on docker and the
#: disk are what the processes wait for. More was not measured; the switch sets it.
MOST = steps.DEFAULT_MAX_PARALLEL


def _groups(root: Path) -> Iterator[Path]:
    """The cgroup this process is in and every one above it: each of them may set a limit."""
    try:
        lines = (root / "proc/self/cgroup").read_text(encoding="utf-8").splitlines()
    except OSError:
        return
    own = next((line[3:].strip("/") for line in lines if line.startswith("0::")), None)
    if own is None:
        return
    top = root / "sys/fs/cgroup"
    here = top / own
    yield from (here, *(one for one in here.parents if one.is_relative_to(top)))


def _words(file: Path) -> list[str]:
    try:
        return file.read_text(encoding="utf-8").split()
    except OSError:
        return []


def cores(root: Path = Path("/")) -> int:
    """The cores this process may use, by its CPU set and the quota of its cgroups."""
    may = len(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else os.cpu_count() or 1
    for group in _groups(root):
        said = _words(group / "cpu.max")
        if len(said) == 2 and said[0].isdigit():
            may = min(may, int(said[0]) // int(said[1]))
    return max(1, may)


def free_mb(root: Path = Path("/")) -> "int | None":
    """The memory that can still be taken here, in MB, or None where this machine does not say it (no Linux)."""
    said = _words(root / "proc/meminfo")
    if "MemAvailable:" not in said:
        return None
    free = int(said[said.index("MemAvailable:") + 1]) // 1024
    for group in _groups(root):
        most, now, kept = _words(group / "memory.max"), _words(group / "memory.current"), _words(group / "memory.stat")
        if most and now and most[0].isdigit():
            # files that were read count as used, and the kernel gives them back
            files = int(kept[kept.index("inactive_file") + 1]) if "inactive_file" in kept else 0
            free = min(free, (int(most[0]) - int(now[0]) + files) // 2**20)
    return max(0, free)


def count(root: Path = Path("/")) -> int:
    """The processes for this run, and a line that says why so many. `SIMPLON_MAX_PARALLEL` is the switch: 1 runs the tests one
    after another in one process, and a larger number is taken as it is. A value that is no such number is said, and not used."""
    asked = os.environ.get(steps.MAX_PARALLEL_ENV, "").strip()
    if asked.isdecimal() and int(asked) >= 1:
        log.info(f"the suite runs in {int(asked)} process(es), as {steps.MAX_PARALLEL_ENV} says")
        return int(asked)
    if asked:
        log.warn(f"{steps.MAX_PARALLEL_ENV}={asked!r} is not a number of 1 or more; the suite takes the number measured here")
    has, free = cores(root), free_mb(root)
    if free is None:
        log.info(f"the suite runs in one process: how much memory is free cannot be read here. {steps.MAX_PARALLEL_ENV}=<n> sets more")
        return 1
    fit = max(1, min(MOST, has, (free - CONTAINERS_MB) // WORKER_MB))
    log.info(f"the suite runs in {fit} process(es): {has} core(s), {free} MB of memory free. {steps.MAX_PARALLEL_ENV}=1 runs it in one")
    return fit
