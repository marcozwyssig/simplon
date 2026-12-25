"""labhost - "a Colima VM that runs containerlab, with x86 emulation kept alive" (netctl#731 Strand 3).

This is the dev-lab SUBSTRATE's host layer: the macOS Colima VM lifecycle (sizing / start / resources /
install / remove), the binfmt/Rosetta amd64 watchdog that keeps x86 emulation alive across a lima flush,
and the docker-disk-guard toggle. It is the mechanism a product's `up`/`install` drives; it names NO
product - every product specific (extra dev tooling, the install fallback, the toggle values) is INJECTED.

Extracted from netctl's `orchestrator.hostsetup` + `orchestrator.lab` (the `hostsetup.py`(367) VM-sizing +
install core and the `lab.py` amd64/binfmt/colima-guard set), the same "decisions unit-tested without a VM"
discipline as `disk.py` / `waits.py` / `labnet.py`: the PURE sizing/argv/parse/verdict helpers decide, and
the thin I/O around them (`run`, `Host`) is the only impure part.

Darwin vs Linux. On Linux the lab runs natively and there is no Colima VM, so the VM functions no-op; on
macOS the lab lives in a Colima VM and these drive it via `colima ...` / `colima ssh --`. The OS is a
module-level `IS_DARWIN` flag (self-detected via the stdlib `platform`), which a test overrides to exercise
either path without a real host - exactly the seam netctl's tests used before the extraction.
"""
from __future__ import annotations

import json
import os
import platform
import shutil
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from simplon.adapters import diskguard, docker, fetch
from simplon.kernel import log
from simplon.adapters import host as host_mod     # module-level, so a test can monkeypatch the socket probe
from simplon.adapters.host import Host
from simplon.kernel.run import run

# Self-detected host platform. Module-level (not a per-call probe) so a test flips it once to drive the
# Darwin or Linux path with no real host - the seam the netctl tests already keyed on (`paths.IS_DARWIN`).
IS_DARWIN = platform.system() == "Darwin"
ARCH = platform.machine()     # 'x86_64' | 'arm64' - drives the Rosetta decision on Apple Silicon
_BYTES_PER_GB = 1024 ** 3


def _have(tool: str) -> bool:
    return shutil.which(tool) is not None


# --- pinned VM resources (unit-tested) --------------------------------------------------------------
#
# #425 hypothesis: a controller goes persistently Raft-partitioned when the Colima/lima VM is starved (a
# heavy image build running against the live mesh), so its heartbeats + inter-node gRPC to its peers time
# out and it never rejoins. Mitigation: PIN the VM to explicit, adequate resources. These constants +
# vm_sizing reconcile with the maintainer's known-good
# `colima start --cpu 14 --memory 32 --disk 60 --vm-type vz --mount-type virtiofs` - on the reference
# 16-core / 36 GB host vm_sizing yields exactly 14 CPU / 32 GB; disk + mount-type are pinned here. virtiofs
# is the fast host<->VM mount (far less filesystem I/O overhead than the default sshfs/9p), which is the
# very contention that starts heartbeats timing out under a concurrent build.

VM_MEM_FLOOR_GB = 6         # a smaller VM cannot boot the ~30-container mesh
VM_MEM_CEILING_GB = 32      # the lab does not benefit beyond ~32 GB
VM_MEM_HEADROOM_GB = 4      # leave the host RAM for the IDE / browser
VM_CPU_FLOOR = 2
VM_CPU_HEADROOM = 2         # leave the host 2 cores
VM_DISK_GB = 60             # the ~30-container lab + images + Ratis storage
VM_MOUNT_TYPE = "virtiofs"  # vz-only fast mount; the default mount is the I/O bottleneck (#425)


def vm_sizing(host_mem_gb: int, host_cores: int) -> tuple[int, int]:
    """Size the Colima VM from the host: memory = host RAM minus headroom clamped to [6, 32]; CPU = host
    cores minus headroom, at least 2. A fixed 4 CPU / 8 GB under-provisions the ~30-container lab + the
    qemu-emulated x86 nodes and starves the Raft mesh (#425)."""
    vm_mem = max(VM_MEM_FLOOR_GB, min(VM_MEM_CEILING_GB, host_mem_gb - VM_MEM_HEADROOM_GB))
    vm_cpu = max(VM_CPU_FLOOR, host_cores - VM_CPU_HEADROOM)
    return vm_mem, vm_cpu


def colima_start_argv(vm_cpu: int, vm_mem_gb: int, *, rosetta: bool) -> list[str]:
    """The `colima start` argv that pins the VM to explicit, adequate resources (#425). cpu/mem come from
    vm_sizing; disk + vm-type + mount-type are pinned constants. Static public DNS (not the lima host-DNS
    forwarder) avoids the stale-resolver `000` egress failure after a host network/VPN switch. Pure, so the
    argv shape is unit-tested without ever starting a VM."""
    argv = ["colima", "start",
            "--cpu", str(vm_cpu), "--memory", str(vm_mem_gb), "--disk", str(VM_DISK_GB),
            "--vm-type", "vz", "--mount-type", VM_MOUNT_TYPE,
            "--dns", "1.1.1.1", "--dns", "8.8.8.8"]
    if rosetta:
        argv.append("--vz-rosetta")
    return argv


#: The profile `colima_start_argv` starts (it passes no --profile). colima lists it under its short name
#: "default" (abiosoft/colima v0.10.3, config/profile.go `ProfileFromName`).
COLIMA_PROFILE = "default"


class VmUnreadable(Exception):
    """The Colima VM's size could not be read (si#889). Never the same answer as "no VM": a size nobody
    could read is not a size that is fine."""


@dataclass(frozen=True)
class VmSize:
    """What `colima list --json` says about the lab profile: running or not, and its cpu/memory/disk."""
    running: bool
    cpu: int
    mem_gb: int
    disk_gb: int


def parse_colima_resources(list_json: str, profile: str = COLIMA_PROFILE) -> VmSize | None:
    """Parse `colima list --json` into the `profile` VM's size. None means colima lists no such VM; a line
    that is not JSON, or a record without cpus/memory/disk, raises VmUnreadable (si#889: it used to read
    as None, "no VM", and a VM nobody could measure passed as one with nothing to size).

    Format (abiosoft/colima v0.10.3, cmd/list.go + limautil.InstanceInfo): one JSON object per line,
    `name` the profile's short name, `status` "Running" when up, `cpus` an int, `memory` and `disk` in
    bytes. Every field is `omitempty`, so a missing `cpus` is unreadable, not zero."""
    for line in list_json.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            rec = json.loads(line)
        except ValueError as exc:
            raise VmUnreadable(f"`colima list --json` printed a line that is not JSON: {line[:120]!r}") from exc
        if not isinstance(rec, dict):
            raise VmUnreadable(f"`colima list --json` printed a line that is not an object: {line[:120]!r}")
        if rec.get("name") != profile:
            continue
        missing = [key for key in ("cpus", "memory", "disk") if not isinstance(rec.get(key), int)]
        if missing:
            raise VmUnreadable(f"`colima list --json` lists profile {profile!r} without {', '.join(missing)}: "
                               f"{line[:200]!r}")
        return VmSize(running=rec.get("status") == "Running", cpu=rec["cpus"],
                      mem_gb=round(rec["memory"] / _BYTES_PER_GB), disk_gb=round(rec["disk"] / _BYTES_PER_GB))
    return None


def read_vm_size() -> VmSize | None:
    """The lab VM's size as colima reports it now. None = colima lists no such VM (rc 0, nothing printed
    for the profile); a colima that answers no raises VmUnreadable."""
    res = run(["colima", "list", "--json"])
    if not res.ok:
        raise VmUnreadable(f"`colima list --json` failed (rc {res.rc}): "
                           f"{(res.not_started or res.err or res.out).strip() or 'no output'}")
    return parse_colima_resources(res.out or "")


def vm_containers() -> list[str]:
    """Names of the containers running in the Colima VM, asked of the VM's own daemon (`colima stop`
    ends every one of them, whatever started it). A probe that fails raises VmUnreadable: "could not
    ask" is not "nothing runs"."""
    res = run(["colima", "ssh", "--", "sudo", "docker", "ps", "--format", "{{.Names}}"])
    if not res.ok:
        raise VmUnreadable(f"could not list the containers in the Colima VM (rc {res.rc}): "
                           f"{(res.not_started or res.err).strip() or 'no output'}")
    return [name for name in (res.out or "").split() if name]


def _size_text(cpu: int, mem_gb: int, disk_gb: int) -> str:
    return f"{cpu} CPU / {mem_gb} GB RAM / {disk_gb} GB disk"


def _start_flags(cpu: int, mem_gb: int) -> str:
    return f"--cpu {cpu} --memory {mem_gb} --disk {VM_DISK_GB} --vm-type vz --mount-type {VM_MOUNT_TYPE}"


def vm_underprovisioned(cpu: int, mem_gb: int, disk_gb: int,
                        min_cpu: int, min_mem_gb: int, min_disk_gb: int) -> tuple[str, ...]:
    """The dimensions where an EXISTING VM falls short of what this host should now provision. Empty tuple
    = adequately resourced. Pure so it decides without a VM (#425: an under-resourced reused VM is the
    leading cause of a Raft partition; a resize needs a stop+start, which `ensure_vm_size` does only on an
    idle VM, si#889)."""
    short: list[str] = []
    if cpu < min_cpu:
        short.append("cpu")
    if mem_gb < min_mem_gb:
        short.append("memory")
    if disk_gb < min_disk_gb:
        short.append("disk")
    return tuple(short)


def _host_capacity() -> tuple[int, int]:
    """(host_mem_gb, host_cores) read from sysctl on macOS. Thin I/O around the pure vm_sizing. A failed
    read is red (si#889): a fallback value lowers the size the VM is held to, until a short VM passes."""
    def read(key: str) -> int:
        res = run(["sysctl", "-n", key])
        value = (res.out or "").strip()
        if not res.ok or not value.isdigit() or int(value) == 0:
            log.die(f"could not read this host's size: `sysctl -n {key}` gave rc {res.rc}, "
                    f"output {value!r}{', ' + res.err.strip() if res.err and res.err.strip() else ''}")
        return int(value)
    return read("hw.memsize") // _BYTES_PER_GB, read("hw.logicalcpu")


def ensure_vm_size(start_argv: list[str], want_cpu: int, want_mem: int) -> VmSize:
    """`install`'s VM size gate, the one place the VM gets its size (si#889). Three outcomes, then the
    size read back after the start:

    - a running VM below what this host warrants: `colima stop`, then `start_argv` - but only when no
      container runs in it (the stop would kill a live lab); otherwise refuse, naming them;
    - no VM, a stopped VM, or a running VM that is big enough: `start_argv` (colima applies the flags on
      a cold start; on a running VM it says "already running, ignoring" and exits 0);
    - a size that cannot be read: red.

    Then the size is read again: still short, not running, or unreadable is red. `colima start`'s exit 0
    cannot tell "applied" from "ignored", so only the read-back is the verdict."""
    try:
        before = read_vm_size()
    except VmUnreadable as exc:
        log.die(f"could not read the Colima VM's size before starting it: {exc}. Nothing was changed; "
                f"check `colima list --json`, then rerun install.")
    if before is not None and before.running:
        short = vm_underprovisioned(before.cpu, before.mem_gb, before.disk_gb, want_cpu, want_mem, VM_DISK_GB)
        if short:
            now, want = (_size_text(before.cpu, before.mem_gb, before.disk_gb),
                         _size_text(want_cpu, want_mem, VM_DISK_GB))
            try:
                busy = vm_containers()
            except VmUnreadable as exc:
                log.die(f"the Colima VM is {now}, this host warrants {want} (short on: {', '.join(short)}); "
                        f"resizing needs `colima stop`, and {exc} - refusing to stop a VM that may run a "
                        f"lab. Way out: tear the lab down, then rerun install.")
            if busy:
                log.die(f"the Colima VM is {now}, this host warrants {want} (short on: {', '.join(short)}); "
                        f"resizing needs `colima stop`, which would kill the {len(busy)} running "
                        f"container(s): {', '.join(busy)}. Way out: tear the lab down (stop those "
                        f"containers), then rerun install.")
            log.info(f"Colima VM is {now}, this host warrants {want}: resizing (colima stop, then start)")
            stopped = run(["colima", "stop"], capture=False)
            if not stopped.ok:
                log.die(f"colima stop failed (rc {stopped.rc}); the VM was not resized. Resize by hand: "
                        f"colima stop && colima start {_start_flags(want_cpu, want_mem)}")
    started = run(start_argv, capture=False)
    if not started.ok:
        log.die(f"colima start failed (rc {started.rc}): {' '.join(start_argv)}")
    return _read_back(want_cpu, want_mem, after="the start")


def _read_back(want_cpu: int, want_mem: int, *, after: str) -> VmSize:
    """The verdict on the VM's size, read from colima after `after` ran: only a running VM that is big
    enough is green; still short, not running, or unreadable is red (si#889)."""
    try:
        vm = read_vm_size()
    except VmUnreadable as exc:
        log.die(f"could not read the Colima VM's size after {after}: {exc}. Whether it has "
                f"{_size_text(want_cpu, want_mem, VM_DISK_GB)} is unknown; check `colima list --json`.")
    if vm is None or not vm.running:
        log.die(f"{after} finished, but `colima list --json` lists no running {COLIMA_PROFILE!r} VM "
                f"afterwards ({'none at all' if vm is None else 'it is not running'}).")
    short = vm_underprovisioned(vm.cpu, vm.mem_gb, vm.disk_gb, want_cpu, want_mem, VM_DISK_GB)
    if short:
        log.die(f"the Colima VM is still {_size_text(vm.cpu, vm.mem_gb, vm.disk_gb)} after {after}, "
                f"this host warrants {_size_text(want_cpu, want_mem, VM_DISK_GB)} (short on: "
                f"{', '.join(short)}). Resize it: colima stop && colima start {_start_flags(want_cpu, want_mem)}"
                f" - or, if colima keeps the old size, recreate it (this deletes the VM and its images): "
                f"colima delete && colima start {_start_flags(want_cpu, want_mem)}")
    log.ok(f"Colima VM: {_size_text(vm.cpu, vm.mem_gb, vm.disk_gb)}")
    return vm


def _size_vm_for_up(install: Callable[[], object]) -> None:
    """`up`'s share of the VM size (si#889): `install` owns it. A short VM with nothing running in it is
    handed to `install`, which resizes; with containers running (or when that cannot be asked) `up` only
    warns, as before, because a resize mid-lab kills the lab. No VM listed -> `install`. An unreadable
    size is red, and so is a VM `install` left short: the callback's verdict does not cross the seam
    (netctl's discards `./netctl.sh install`'s rc), so `up` reads the size back itself."""
    try:
        current = read_vm_size()
    except VmUnreadable as exc:
        log.die(f"could not read the Colima VM's size: {exc}. Check `colima list --json`.")
    want_mem, want_cpu = vm_sizing(*_host_capacity())
    if current is None:
        log.warn(f"colima lists no {COLIMA_PROFILE!r} VM - running install")
        install()
        _read_back(want_cpu, want_mem, after="install")
        return
    short = vm_underprovisioned(current.cpu, current.mem_gb, current.disk_gb, want_cpu, want_mem, VM_DISK_GB)
    if not short:
        return
    try:
        busy = vm_containers()
        why = f"{len(busy)} container(s) run in it: {', '.join(busy)}" if busy else ""
    except VmUnreadable as exc:
        busy, why = [], f"{exc}"
    if not why:
        log.warn(f"Colima VM under-resourced ({_size_text(current.cpu, current.mem_gb, current.disk_gb)}) "
                 f"and idle - running install to resize it")
        install()
        _read_back(want_cpu, want_mem, after="install")
        return
    log.warn(f"Colima VM under-resourced ({_size_text(current.cpu, current.mem_gb, current.disk_gb)}); this "
             f"host warrants {_size_text(want_cpu, want_mem, VM_DISK_GB)}. Short on: {', '.join(short)}. "
             f"An under-resourced VM starves the Raft mesh (#425). Not resized now: {why}. Tear the lab "
             f"down, then run install, which resizes the VM.")


# --- amd64 emulation + the deploy-scoped rosetta watchdog (Darwin only) -----------------------------

#: The image that registers the qemu binfmt handlers, PINNED and validated by the gate a product's
#: manifest image goes through (si#47). This one was the reference the ticket did not name: the kernel
#: handed docker a bare `tonistiigi/binfmt` while `docs:site` refused exactly that shape in a manifest.
#: It registers an INTERPRETER for every x86 process in the VM afterwards, which is a wider blast radius
#: than a documentation build, not a narrower one.
#:
#: qemu-v10.2.3 is what ':latest' resolved to when the pin was written (both tags,
#: sha256:400a4873b838d1b89194d982c45e5fb3cda4593fbfd7e08a02e76b03b21166f0), so the pin changed the
#: guarantee and not the bytes. Bump it deliberately.
BINFMT_IMAGE = docker.pinned_image("tonistiigi/binfmt:qemu-v10.2.3", "simplon.adapters.labhost")


def ensure_amd64_emulation(host: Host) -> None:
    """Ensure an F-flagged (container-capable) amd64 binfmt handler exists in the VM, so x86 nodes can
    exec. colima's Rosetta counts; only register qemu as a fallback when neither rosetta nor a qemu-x86_64
    F-handler is present. No-op on Linux.

    THE `docker run` HERE CARRIES NO si#409 LIFECYCLE, and si#412 left it so on purpose. It runs INSIDE the
    colima VM, through `colima ssh -- sudo docker`, so an interrupt of this process ends an ssh session,
    not a docker client the kernel holds - what that does to the client on the far side, and whether a
    host-side `docker rm -f` would reach the container root started there, are both unmeasured: there is
    no colima on the Linux machine that wrote this. And the container is not the long-running kind the
    lifecycle exists for: `--install amd64` registers a binfmt handler and exits. Labelling a container
    one cannot also remove would promise a cleanup nobody has seen work; the day a darwin host measures
    an orphan here, the measurement says which of the two to add."""
    if not IS_DARWIN:
        return
    probe = ('grep -q "flags:.*F" /proc/sys/fs/binfmt_misc/rosetta '
             '/proc/sys/fs/binfmt_misc/qemu-x86_64 2>/dev/null')
    if run(["colima", "ssh", "--", "sh", "-c", probe]).ok:
        return
    log.info("registering F-flagged amd64 (qemu) emulation in the colima VM (x86 nodes need it)")
    if run(["colima", "ssh", "--", "sudo", "docker", "run", "--privileged", "--rm",
            BINFMT_IMAGE, "--install", "amd64"]).ok:
        log.ok("amd64 emulation registered (qemu, F-flagged) - x86 nodes can exec")
    else:
        log.warn("amd64 emulation registration failed; x86 nodes may fail - native-arch sites still come up")


_BINFMT_WD = "/tmp/binfmt-wd.sh"
_QEMU_CONF = "/tmp/qemu-x86_64.binfmt"


def _binfmt_wd_script(handler: str, conf: str) -> str:
    """The watchdog spin loop for one amd64 handler: re-register it from `conf` the instant
    binfmt_misc is flushed. Deploy-scoped; killed by stop. NO sleep - a TIGHT stat-spin keeps the
    re-register gap at ~microseconds so the x86 entrypoint almost always finds a live handler."""
    return f"""#!/bin/sh
# Re-register the {handler} amd64 handler the instant binfmt_misc is flushed (deploy-scoped, #583).
while true; do
  [ -e /proc/sys/fs/binfmt_misc/{handler} ] || cat {conf} > /proc/sys/fs/binfmt_misc/register 2>/dev/null
done
"""


def qemu_binfmt_register_line(proc_entry: str) -> str | None:
    """Rebuild the binfmt_misc register line for the qemu-x86_64 handler from its /proc entry
    (`cat /proc/sys/fs/binfmt_misc/qemu-x86_64`), so the watchdog can re-register the handler
    after a lima flush even on a VM WITHOUT rosetta (#583). Returns None when the entry is
    disabled or unparseable - the caller must then not install a spin loop at all."""
    fields: dict[str, str] = {}
    lines = [ln.strip() for ln in (proc_entry or "").splitlines() if ln.strip()]
    if not lines or lines[0] != "enabled":
        return None
    for ln in lines[1:]:
        key, _, value = ln.partition(" ")
        fields[key.rstrip(":")] = value.strip()
    interpreter, flags = fields.get("interpreter"), fields.get("flags", "")
    offset, magic, mask = fields.get("offset", "0"), fields.get("magic"), fields.get("mask")
    if not (interpreter and magic and mask):
        return None
    def escape(hexstr: str) -> str:
        return "".join(f"\\x{hexstr[i:i + 2]}" for i in range(0, len(hexstr), 2))
    return f":qemu-x86_64:M:{offset}:{escape(magic)}:{escape(mask)}:{interpreter}:{flags}"


def binfmt_watchdog_start(host: Host) -> None:
    """Keep the VM's amd64 binfmt handler alive across the WHOLE deploy: lima flushes binfmt when
    the x86 containers start, and this watchdog re-registers the handler within ~microseconds of any
    flush so the x86 binary catches a live one. Guards rosetta when its lima config exists, else the
    qemu-x86_64 fallback ensure_amd64_emulation registered (#583) - previously the qemu case was
    unguarded and one flush killed the x86 nodes on every deploy attempt."""
    if not (IS_DARWIN and _have("colima")):
        return
    if run(["colima", "ssh", "--", "test", "-e", "/usr/lib/binfmt.d/rosetta.conf"]).ok:
        handler, conf = "rosetta", "/usr/lib/binfmt.d/rosetta.conf"
    else:
        entry = run(["colima", "ssh", "--", "sh", "-c",
                     "cat /proc/sys/fs/binfmt_misc/qemu-x86_64 2>/dev/null"])
        line = qemu_binfmt_register_line(entry.out or "") if entry.ok else None
        if line is None:
            log.warn("neither rosetta.conf nor a readable qemu-x86_64 handler in the VM; "
                     "x86 nodes may exit 126 on a binfmt flush")
            return
        # Persist the reconstructed register line so the spin loop can cat it on every flush.
        run(["colima", "ssh", "--", "sudo", "tee", _QEMU_CONF], input_text=line + "\n")
        handler, conf = "qemu-x86_64", _QEMU_CONF
    run(["colima", "ssh", "--", "sudo", "pkill", "-f", _BINFMT_WD])  # clear any stale watchdog
    log.info(f"starting the {handler} binfmt watchdog for the deploy (keeps x86 amd64 emulation alive)")
    # Write the watchdog script into the VM, then fully detach it (new session + fds off /dev/null) so the
    # ssh channel closes and this returns instead of waiting on the backgrounded process.
    run(["colima", "ssh", "--", "sudo", "tee", _BINFMT_WD], input_text=_binfmt_wd_script(handler, conf))
    launch = f"chmod +x '{_BINFMT_WD}'; setsid '{_BINFMT_WD}' </dev/null >/dev/null 2>&1 &"
    if not run(["colima", "ssh", "--", "sudo", "sh", "-c", launch]).ok:
        log.warn("binfmt watchdog could not start; x86 nodes may exit 126")


def binfmt_watchdog_stop(host: Host) -> None:
    if not (IS_DARWIN and _have("colima")):
        return
    run(["colima", "ssh", "--", "sudo", "sh", "-c",
         f"pkill -f '{_BINFMT_WD}' 2>/dev/null; rm -f '{_BINFMT_WD}' '{_QEMU_CONF}'"])
    log.info("stopped the binfmt watchdog")


# --- colima VM guard (Darwin) -----------------------------------------------------------------------

def ensure_colima_vm(*, install: Callable[[], object]) -> None:
    """`up` needs a running colima VM. Missing colima / never-created VM -> the product's `install`
    callback (a full host install); present but stopped -> start it. So `up` is self-sufficient. No-op on
    Linux. `install` is INJECTED (the substrate never names a product's install entry point); netctl passes
    a callback that runs `./netctl.sh install`.

    "Stopped" is decided by the DOCKER SOCKET, not by colima's status record (netctl#1031). A non-zero
    `colima status` is only a suspicion: on the netctl#1002 incident the record read `Stopped` while the
    daemon served 43 lab containers. Starting a VM that is already running is the wrong move on the wrong
    diagnosis, so the socket gets the last word."""
    if not IS_DARWIN:
        return
    # `colima delete` (clean vm / reset) removes the lima instance dir, so its presence distinguishes a
    # never-created/deleted VM (-> install) from a merely stopped one.
    vm_present = os.path.isdir(os.path.expanduser("~/.colima/_lima/colima"))
    if not _have("colima") or not vm_present:
        log.warn("Colima VM not present - running install first (one-time setup)")
        install()
        return
    if not run(["colima", "status"]).ok:
        if host_mod.socket_answers(host_mod.lab_socket_path(darwin=True)):
            log.warn("colima reports the VM stopped, but its docker socket answers - the STATUS RECORD is "
                     "stale, not the VM (netctl#1002/#1031). Leaving the running VM alone; if commands "
                     "that tunnel through `colima ssh` refuse, restore the hop with: colima restart")
        else:
            log.info("Colima VM present but stopped - starting it")
            if not run(["colima", "start"]).ok:
                log.warn("colima start failed - running install")
                install()
    # #425: a reused VM keeps whatever CPU/mem it was first created with (a resize needs a stop+start), so
    # an under-resourced VM silently starves the Raft mesh into a partition. si#889: install owns the size;
    # `up` hands an idle short VM to it and only warns while containers run.
    _size_vm_for_up(install)


# --- docker-disk guard toggle ------------------------------------------------------------------------

def disk_guard(host: Host | None = None, *, enabled: bool = True, min_free_pct: int = 15) -> int:
    """Prune docker dangling images + build cache when the data fs is low, so a full disk never silently
    breaks an initdb / a clab deploy. The mechanism is the shared simplon.adapters.diskguard; this is the substrate
    TOGGLE the host preflight drives. The consuming product owns the enable flag + the threshold VALUES (it
    reads its own env) and passes them in; `enabled=False` short-circuits before any probe. Returns 0."""
    if not enabled:
        return 0
    return diskguard.disk_guard(host, min_free_pct=min_free_pct)


# --- host install (docker + containerlab; the Colima stack on macOS) --------------------------------

# containerlab's install script, PINNED (si#744). This used to be `curl -sL https://get.containerlab.dev
# | sudo -E bash`: unpinned, unchecked, and installing whatever release was latest. get.containerlab.dev
# redirects to get.sh at the head of srl-labs/containerlab; this is the same file at one commit, checked
# against its sha256 before it runs, and run as a file rather than from a pipe. Measured 2026-11-18: the
# file served by get.containerlab.dev and the raw file at this commit are byte-identical. Source of the
# digest: measured, by downloading CONTAINERLAB_INSTALL_URL on 2026-11-18. The script then fetches the
# release package itself; `--version` pins which one, and `--verify-checksum` makes the script check the
# package against that release's checksums.txt (it checks nothing by default). Bump the commit, the
# digest and the version together, deliberately.
CONTAINERLAB_INSTALL_COMMIT = "b397842f51fbf90c140007376889d395c030558e"  # 2026-10-22, last get.sh change
CONTAINERLAB_INSTALL_SHA256 = "9d2e9b1d12b95001f57586153cc120dadb949bb50c18df2b656c5be35b79d192"
CONTAINERLAB_INSTALL_URL = (f"https://raw.githubusercontent.com/srl-labs/containerlab/"
                            f"{CONTAINERLAB_INSTALL_COMMIT}/get.sh")
CONTAINERLAB_VERSION = "0.83.0"   # the latest release on 2026-11-18
_CONTAINERLAB_INSTALL_ARGS = ["--version", CONTAINERLAB_VERSION, "--verify-checksum"]
# Where the checked script lands inside the Colima VM (the host's temp dir is not mounted there).
_VM_CONTAINERLAB_INSTALLER = "/tmp/simplon-containerlab-get.sh"


def _fetch_containerlab_installer(dest: Path) -> None:
    """Download the pinned containerlab install script to `dest`, or die having run nothing."""
    try:
        fetch.download(CONTAINERLAB_INSTALL_URL, dest, label="containerlab get.sh",
                       sha256=CONTAINERLAB_INSTALL_SHA256)
    except fetch.DownloadError as exc:
        log.die(f"containerlab install refused: {exc} Nothing was run.")


def install_host(*, os_name: str | None = None,
                 extra_macos_tooling: Callable[[], object] | None = None,
                 min_host_mem_gb: int = 8) -> int:
    """Install the host prerequisites for a containerlab dev-lab: Docker + containerlab on Linux, the full
    Colima + docker + containerlab stack on macOS. The SUBSTRATE only; product/host mutations layered on
    top (a submodule init, an /etc/hosts alias) stay in the product's `install`, which wraps this. macOS
    dev-tooling that is NOT the substrate (a test-report renderer, an editor CLI) is injected as
    `extra_macos_tooling`, so the kernel names none of it."""
    os_name = os_name or platform.system()
    if os_name == "Linux":
        return _install_linux()
    if os_name == "Darwin":
        return _install_macos(extra_tooling=extra_macos_tooling, min_host_mem_gb=min_host_mem_gb)
    log.die(f"unsupported OS: {os_name}")
    return 1


def _install_linux() -> int:
    # Docker is installed automatically for parity with the macOS path (#468, where brew provisions
    # colima + docker). The official convenience script handles Ubuntu/Debian/RHEL alike and enables
    # the service; si#668 pinned it and checks its sha256 before it runs (see docker.ENGINE_INSTALL_URL).
    if not _have("docker"):
        log.info("installing Docker (Docker's pinned install script, uses sudo)")
        try:
            res = docker.run_engine_installer(sudo=True)
        except fetch.DownloadError as exc:
            log.die(f"Docker install refused: {exc} Nothing was run.")
            return 1
        if not res.ok:
            log.die(f"Docker install failed (rc {res.rc}); install it manually (apt install docker.io, "
                    f"or Docker's official repo) and re-run install")
            return res.rc
        # Trust the binary on PATH, not the exit code (mirrors the macOS colima verification: the
        # installer can exit 0 on a soft failure).
        if not _have("docker"):
            log.die("Docker install failed: no 'docker' binary on PATH after the installer ran. "
                    "Install it manually and re-run install.")
            return 1
        log.ok("docker installed")
        log.warn("for root-less docker add your user to the docker group: "
                 "sudo usermod -aG docker $USER (re-login required)")
    if _have("containerlab"):
        log.ok("containerlab already installed")
        return 0
    log.info(f"installing containerlab {CONTAINERLAB_VERSION} (containerlab's pinned install script, "
             f"uses sudo)")
    with tempfile.TemporaryDirectory() as scratch:
        script = Path(scratch) / "get.sh"
        _fetch_containerlab_installer(script)
        res = run(["sudo", "-E", "bash", str(script), *_CONTAINERLAB_INSTALL_ARGS], capture=False)
    if not res.ok:
        log.die(f"containerlab install failed (rc {res.rc})")
        return res.rc
    log.ok("containerlab installed")
    return 0


def _fix_docker_credstore() -> None:
    """Drop a stale credsStore=desktop from ~/.docker/config.json (Docker Desktop not installed), which
    otherwise blocks every image pull."""
    cfg = os.path.expanduser("~/.docker/config.json")
    if not os.path.isfile(cfg):
        return
    try:
        data = json.load(open(cfg, encoding="utf-8"))
    except (OSError, ValueError):
        return
    if data.get("credsStore") != "desktop":
        return
    log.warn(f"{cfg} still points credsStore at Docker Desktop (not installed).")
    log.warn("this blocks every image pull incl. the devcontainer. fixing it now.")
    shutil.copy(cfg, f"{cfg}.bak.{int(time.time())}")
    data.pop("credsStore", None)
    with open(cfg, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2)
        fh.write("\n")
    log.ok("removed credsStore from ~/.docker/config.json (backup kept next to it)")


def _install_macos(*, extra_tooling: Callable[[], object] | None = None, min_host_mem_gb: int = 8) -> int:
    if not _have("brew"):
        log.die("Homebrew is required on macOS: https://brew.sh")
    log.info("installing Colima + Docker CLI via Homebrew")
    # NONINTERACTIVE=1 is Homebrew's documented non-interactive switch (brew has NO apt-style -y): it
    # suppresses the auto-update and every interactive prompt, so a cold-start bring-up that runs install
    # first never blocks on a Homebrew prompt (#429). Wrapped via `env` because run() takes a plain argv.
    run(["env", "NONINTERACTIVE=1", "brew", "install", "colima", "docker"], capture=False)
    # Verify the install actually produced a colima binary before we try to start a VM. `brew install`
    # exits 0 even when the formula is broken/unavailable, so trust the binary on PATH, not the exit code.
    if not _have("colima"):
        log.die("colima install failed: no 'colima' binary on PATH after 'brew install colima'. "
                "Fix Homebrew (brew doctor) and rerun install.")
        return 1
    log.ok("colima binary present after install")
    # Product/dev tooling that is NOT the substrate (a test-report renderer, an editor CLI) - injected, so
    # the kernel installs none of it by name. Runs at the historical point (after the colima verify, before
    # the credstore fix) so a product keeps its brew ordering.
    if extra_tooling is not None:
        extra_tooling()
    _fix_docker_credstore()

    rosetta = ARCH == "arm64"
    if rosetta:
        log.info("Apple Silicon detected: enabling Rosetta so x86 images can run")
    host_mem_gb, host_cores = _host_capacity()
    if host_mem_gb < min_host_mem_gb:
        log.die(f"this Mac has {host_mem_gb} GB RAM; the lab needs at least {min_host_mem_gb} GB - "
                f"install aborted.")
    vm_mem, vm_cpu = vm_sizing(host_mem_gb, host_cores)
    log.info(f"host: {host_cores} cores / {host_mem_gb} GB  ->  Colima VM: {vm_cpu} CPU / {vm_mem} GB / "
             f"{VM_DISK_GB} GB disk (vz backend, {VM_MOUNT_TYPE} mount)")
    # Pin the VM to static public resolvers instead of the Lima gateway's host-DNS forwarder (that forwarder
    # freezes the host's upstream DNS at VM-creation time, so a later network/VPN switch strands the VM on a
    # dead resolver -> hard `000` egress timeouts), AND to virtiofs + explicit CPU/mem/disk so a heavy build
    # cannot starve the live mesh into a Raft partition (#425). See colima_start_argv for the reconciliation.
    # si#889: `colima start` exits 0 over a running VM and ignores every flag, so the size is read, resized
    # when short and idle, and read back - the read-back is the verdict, not start's exit code.
    ensure_vm_size(colima_start_argv(vm_cpu, vm_mem, rosetta=rosetta), vm_cpu, vm_mem)
    _install_containerlab_in_vm()
    log.ok("containerlab installed inside the Colima VM")
    log.warn("macOS notes:")
    log.warn(" - build uses the Colima Docker context; up/down/seed run inside the VM.")
    log.warn(" - keep this project under your home dir so its path resolves in the VM.")
    log.warn(" - x86 nodes run under Rosetta (slower). For native ARM speed, use an ARM image.")
    return 0


def _install_containerlab_in_vm() -> None:
    """Fetch and check the pinned containerlab install script on the host, copy it into the Colima VM and
    run it there as a file (si#744)."""
    log.info(f"installing containerlab {CONTAINERLAB_VERSION} inside the Colima VM")
    with tempfile.TemporaryDirectory() as scratch:
        script = Path(scratch) / "get.sh"
        _fetch_containerlab_installer(script)
        run(["colima", "ssh", "--", "tee", _VM_CONTAINERLAB_INSTALLER], input_text=script.read_text())
    run(["colima", "ssh", "--", "sudo", "-E", "bash", _VM_CONTAINERLAB_INSTALLER, *_CONTAINERLAB_INSTALL_ARGS],
        capture=False)


def remove_colima() -> None:
    """FULLY remove Colima on macOS: stop + delete the VM, uninstall the brew package (which autoremoves
    the lima dependency), and wipe the ~/.colima / ~/.lima host state. `colima delete` alone removes only
    the VM and LEAVES the lima host-side network state, which gets corrupted by a VPN/network switch
    (containers then hit hard `000` egress timeouts while the host stays fine) and survives a plain
    delete && start - which is why a delete alone never cleared it. This deep removal is the only reliable
    fix; a fresh install reinstalls from scratch."""
    log.info("full reset: removing the colima VM, the colima/lima packages and the corrupt host state")
    run(["colima", "stop"], capture=False)          # best-effort; the VM may already be stopped
    run(["colima", "delete", "--force"], capture=False)
    # NONINTERACTIVE=1 here too, so the reset/reinstall path's brew call never prompts / auto-updates (#429).
    run(["env", "NONINTERACTIVE=1", "brew", "uninstall", "colima"], capture=False)   # autoremoves lima
    for state in ("~/.colima", "~/.lima"):
        shutil.rmtree(os.path.expanduser(state), ignore_errors=True)
    log.ok("colima fully removed (VM + packages + host state)")
