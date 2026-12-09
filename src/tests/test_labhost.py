"""Unit tests for simplon.adapters.labhost - the dev-lab Colima VM substrate (netctl#731 Strand 3, extracted from
netctl's orchestrator.hostsetup + orchestrator.lab). Covers the PURE VM sizing (#425), the amd64 binfmt
watchdog (#583), the ensure-colima install-callback seam, and the host install dispatch. No real
subprocess / VM: run/_have/IS_DARWIN are stubbed. AAA throughout."""
import pytest

from simplon.adapters import labhost
from simplon.kernel.run import Result


# --- #425 VM sizing (pure) --------------------------------------------------------------------------

def test_vm_sizing_leaves_headroom_on_a_typical_host():
    # arrange: 16 GB / 10 cores  act
    mem, cpu = labhost.vm_sizing(16, 10)
    # assert: mem = 16-4, cpu = 10-2
    assert mem == 12
    assert cpu == 8


def test_vm_sizing_clamps_memory_floor_to_six():
    # arrange: an 8 GB host -> 8-4=4, clamped up to the 6 GB floor
    mem, _ = labhost.vm_sizing(8, 8)
    assert mem == 6


def test_vm_sizing_clamps_memory_ceiling_to_thirtytwo():
    # arrange: a 128 GB host -> 124, clamped down to 32
    mem, _ = labhost.vm_sizing(128, 32)
    assert mem == 32


def test_vm_sizing_cpu_floor_is_two():
    # arrange: a 3-core host -> 3-2=1, clamped up to the 2-CPU floor
    _, cpu = labhost.vm_sizing(16, 3)
    assert cpu == 2


@pytest.mark.parametrize("mem_gb,cores,exp_mem,exp_cpu", [
    (8, 4, 6, 2), (16, 8, 12, 6), (32, 14, 28, 12), (64, 24, 32, 22),
])
def test_vm_sizing_matrix(mem_gb, cores, exp_mem, exp_cpu):
    assert labhost.vm_sizing(mem_gb, cores) == (exp_mem, exp_cpu)


def test_colima_start_argv_pins_virtiofs_disk_and_vz_backend():
    # arrange: a non-Rosetta host, VM sized 14 CPU / 32 GB  act
    argv = labhost.colima_start_argv(14, 32, rosetta=False)
    # assert: explicit resources + the fast virtiofs mount are pinned so a build cannot starve the mesh
    assert argv[:2] == ["colima", "start"]
    assert "--mount-type" in argv and argv[argv.index("--mount-type") + 1] == "virtiofs"
    assert argv[argv.index("--disk") + 1] == str(labhost.VM_DISK_GB)
    assert argv[argv.index("--cpu") + 1] == "14" and argv[argv.index("--memory") + 1] == "32"
    assert argv[argv.index("--vm-type") + 1] == "vz"
    assert "--vz-rosetta" not in argv  # only on Apple Silicon


def test_colima_start_argv_appends_rosetta_on_apple_silicon():
    # arrange / act: an arm64 host needs Rosetta for the x86 kinds
    argv = labhost.colima_start_argv(14, 32, rosetta=True)
    assert argv[-1] == "--vz-rosetta"


def test_vm_underprovisioned_flags_every_short_dimension():
    # arrange: a 2 CPU / 2 GB / 10 GB VM against a 14 / 32 / 60 floor
    short = labhost.vm_underprovisioned(2, 2, 10, 14, 32, 60)
    # assert: all three dimensions are reported short, in a stable order
    assert short == ("cpu", "memory", "disk")


def test_vm_underprovisioned_reports_only_the_short_dimension():
    # arrange / act: enough CPU + disk but half the RAM
    short = labhost.vm_underprovisioned(14, 16, 60, 14, 32, 60)
    assert short == ("memory",)


def test_vm_underprovisioned_is_empty_when_adequately_resourced():
    # a VM at the floor is NOT under-provisioned
    assert labhost.vm_underprovisioned(14, 32, 60, 14, 32, 60) == ()


# --- ensure_colima_vm - the injected install-callback seam ------------------------------------------

def test_ensure_colima_vm_is_a_noop_off_macos(monkeypatch):
    # arrange: Linux has no Colima VM; the install callback must never fire
    monkeypatch.setattr(labhost, "IS_DARWIN", False)
    calls: list[str] = []
    # act
    labhost.ensure_colima_vm(install=lambda: calls.append("install"))
    # assert: no install on Linux
    assert calls == []


def test_ensure_colima_vm_runs_the_injected_install_when_no_vm(monkeypatch):
    # arrange: macOS, colima on PATH but no lima instance dir -> a never-created VM -> product install
    monkeypatch.setattr(labhost, "IS_DARWIN", True)
    monkeypatch.setattr(labhost, "_have", lambda tool: True)
    monkeypatch.setattr(labhost.os.path, "isdir", lambda p: False)  # VM dir absent
    calls: list[str] = []
    # act
    labhost.ensure_colima_vm(install=lambda: calls.append("install"))
    # assert: the substrate delegated to the product's install callback, named nothing itself
    assert calls == ["install"]


def _stopped_vm(monkeypatch, *, socket_answers: bool) -> list[list[str]]:
    """A macOS host with colima + the VM dir present whose `colima status` reports stopped. The docker
    socket's answer is the variable, because THAT is what decides whether the VM is really stopped
    (netctl#1031). Returns the recorded argvs."""
    monkeypatch.setattr(labhost, "IS_DARWIN", True)
    monkeypatch.setattr(labhost, "_have", lambda tool: True)
    monkeypatch.setattr(labhost.os.path, "isdir", lambda p: True)
    monkeypatch.setattr(labhost, "_size_vm_for_up", lambda install: None)
    monkeypatch.setattr(labhost.host_mod, "socket_answers",
                        lambda path, timeout=2.0: socket_answers)
    seen: list[list[str]] = []

    def fake_run(argv, **kwargs):
        seen.append(argv)
        # status non-zero (stopped), everything else ok
        return Result(rc=1 if argv == ["colima", "status"] else 0, out="", err="")

    monkeypatch.setattr(labhost, "run", fake_run)
    return seen


def test_ensure_colima_vm_starts_a_stopped_vm_without_installing(monkeypatch):
    # arrange: `colima status` reports stopped AND the docker socket stays silent -> really stopped
    seen = _stopped_vm(monkeypatch, socket_answers=False)
    installed: list[str] = []
    # act
    labhost.ensure_colima_vm(install=lambda: installed.append("install"))
    # assert: it started the VM and did NOT run the install fallback
    assert ["colima", "start"] in seen
    assert installed == []


def test_ensure_colima_vm_leaves_a_live_vm_alone_when_only_the_status_record_says_stopped(monkeypatch):
    # arrange: the netctl#1002 incident - `colima status` reports stopped while the daemon serves the lab
    seen = _stopped_vm(monkeypatch, socket_answers=True)
    installed: list[str] = []
    # act
    labhost.ensure_colima_vm(install=lambda: installed.append("install"))
    # assert: no start (starting a running VM is the wrong move on the wrong diagnosis), no install
    assert ["colima", "start"] not in seen
    assert installed == []


# --- si#889: install owns the VM size; read through `colima list --json` -----------------------------
#
# SECOND SOURCE for colima's output, pinned here: abiosoft/colima v0.10.3 (2026-06-04), read from its
# source, not measured on a Mac (the machine that wrote this is Linux and cannot run colima):
# - `colima list --json` (cmd/list.go) encodes one `limautil.InstanceInfo` per line
#   (environment/vm/lima/limautil/instance.go): `name` is the profile's short name ("default" for the
#   profile `colima start` uses without --profile, config/profile.go), `status` "Running" when up,
#   `cpus` an int, `memory` bytes, `disk` the configured GiB times 1024**3 (config.Disk.Int). Every field
#   is `omitempty`. No instance: empty output, rc 0. limactl failing: rc != 0.
# - `colima start` on an active VM (cmd/start.go:58-60): `log.Warnln("already running, ignoring")`, then
#   `return nil` - exit 0 with every flag discarded. This is the defect the ticket measured.
# - Resize (README.md "modify an existing VM"): `colima stop`, then `colima start --cpu N --memory M`.
_GIB = 1024 ** 3


def _colima_list_line(name="default", status="Running", cpus=14, mem_gib=32, disk_gib=60) -> str:
    return (f'{{"name":"{name}","status":"{status}","arch":"aarch64","cpus":{cpus},'
            f'"memory":{mem_gib * _GIB},"disk":{disk_gib * _GIB},"runtime":"docker"}}')


class FakeColima:
    """A colima v0.10.3 double with a VM state, behaving as the source pinned above says: `start` on a
    running VM ignores its flags and exits 0; on a stopped/absent VM it applies them (unless
    `applies_flags` is False, the "still short after the restart" case)."""

    def __init__(self, *, vm=None, running=True, containers=(), list_rc=0, list_out=None,
                 ps_rc=0, applies_flags=True, host_gib=64, host_cores=16):
        self.vm = dict(vm) if vm else None      # {"cpus": .., "mem": .., "disk": ..}
        self.running = running and vm is not None
        self.containers, self.list_rc, self.list_out = list(containers), list_rc, list_out
        self.ps_rc, self.applies_flags = ps_rc, applies_flags
        self.host_gib, self.host_cores = host_gib, host_cores
        self.calls: list[list[str]] = []

    def __call__(self, argv, **kwargs):
        self.calls.append(list(argv))
        if argv == ["sysctl", "-n", "hw.memsize"]:
            return Result(0, str(self.host_gib * _GIB), "")
        if argv == ["sysctl", "-n", "hw.logicalcpu"]:
            return Result(0, str(self.host_cores), "")
        if argv == ["colima", "list", "--json"]:
            if self.list_rc:
                return Result(self.list_rc, "", "error retrieving instances")
            if self.list_out is not None:
                return Result(0, self.list_out, "")
            if self.vm is None:
                return Result(0, "", "")
            return Result(0, _colima_list_line(status="Running" if self.running else "Stopped",
                                               cpus=self.vm["cpus"], mem_gib=self.vm["mem"],
                                               disk_gib=self.vm["disk"]) + "\n", "")
        if argv == ["colima", "stop"]:
            self.running = False
            return Result(0, "", "")
        if argv[:2] == ["colima", "start"]:
            if self.running:
                return Result(0, "", 'level=warning msg="already running, ignoring"')
            if self.applies_flags or self.vm is None:
                self.vm = {"cpus": int(argv[argv.index("--cpu") + 1]),
                           "mem": int(argv[argv.index("--memory") + 1]),
                           "disk": max((self.vm or {}).get("disk", 0), int(argv[argv.index("--disk") + 1]))}
            self.running = True
            return Result(0, "", "")
        if argv[:2] == ["colima", "ssh"] and "ps" in argv:
            return Result(self.ps_rc, "".join(f"{c}\n" for c in self.containers), "")
        return Result(0, "", "")


def _died(monkeypatch) -> list[str]:
    def die(msg):
        raise SystemExit(msg)
    monkeypatch.setattr(labhost.log, "die", die)
    return []


_WANT = (14, 32)   # vm_sizing(64, 16): 14 CPU / 32 GB


def _size(fake):
    return labhost.ensure_vm_size(labhost.colima_start_argv(*_WANT, rosetta=False), *_WANT)


def test_parse_colima_resources_reads_the_default_profile_from_the_pinned_format():
    payload = (_colima_list_line(name="other", cpus=2, mem_gib=2, disk_gib=20) + "\n"
               + _colima_list_line() + "\n")
    assert labhost.parse_colima_resources(payload) == labhost.VmSize(True, 14, 32, 60)


def test_parse_colima_resources_says_none_only_when_no_default_vm_is_listed():
    assert labhost.parse_colima_resources("") is None
    assert labhost.parse_colima_resources(_colima_list_line(name="other") + "\n") is None


@pytest.mark.parametrize("payload", [
    "not json\n",
    '{"name":"default","status":"Running","memory":34359738368,"disk":64424509440}\n',   # cpus omitted
])
def test_parse_colima_resources_refuses_what_it_cannot_read_instead_of_calling_it_no_vm(payload):
    with pytest.raises(labhost.VmUnreadable):
        labhost.parse_colima_resources(payload)


def test_install_resizes_a_running_short_vm_with_stop_then_the_pinned_start(monkeypatch):
    # arrange: the ticket's incident - colima's defaults (2 / 2 / 20) running, nothing in it
    fake = FakeColima(vm={"cpus": 2, "mem": 2, "disk": 20})
    monkeypatch.setattr(labhost, "run", fake)
    argv = labhost.colima_start_argv(*_WANT, rosetta=False)
    # act
    got = labhost.ensure_vm_size(argv, *_WANT)
    # assert: stop, then the pinned argv, then the size read back
    starts = [c for c in fake.calls if c[:2] in (["colima", "stop"], ["colima", "start"])]
    assert starts == [["colima", "stop"], argv]
    assert fake.calls[-1] == ["colima", "list", "--json"]
    assert got == labhost.VmSize(True, 14, 32, 60)


def test_install_refuses_to_resize_while_containers_run_and_names_them(monkeypatch):
    fake = FakeColima(vm={"cpus": 2, "mem": 2, "disk": 20}, containers=["clab-lab-ctrl1", "web"])
    monkeypatch.setattr(labhost, "run", fake)
    _died(monkeypatch)
    with pytest.raises(SystemExit) as exc:
        _size(fake)
    msg = str(exc.value)
    assert "clab-lab-ctrl1" in msg and "web" in msg
    assert "2 CPU / 2 GB" in msg and "14 CPU / 32 GB" in msg
    assert "rerun install" in msg
    assert ["colima", "stop"] not in fake.calls


def test_install_refuses_when_it_cannot_tell_whether_containers_run(monkeypatch):
    # a failed probe is not "nothing runs": the stop would kill whatever it could not see
    fake = FakeColima(vm={"cpus": 2, "mem": 2, "disk": 20}, ps_rc=1)
    monkeypatch.setattr(labhost, "run", fake)
    _died(monkeypatch)
    with pytest.raises(SystemExit):
        _size(fake)
    assert ["colima", "stop"] not in fake.calls


def test_install_is_red_when_the_vm_is_still_short_after_the_restart(monkeypatch):
    fake = FakeColima(vm={"cpus": 2, "mem": 2, "disk": 20}, applies_flags=False)
    monkeypatch.setattr(labhost, "run", fake)
    _died(monkeypatch)
    with pytest.raises(SystemExit) as exc:
        _size(fake)
    msg = str(exc.value)
    assert "still" in msg and "colima delete" in msg and "--cpu 14 --memory 32 --disk 60" in msg


@pytest.mark.parametrize("fake", [
    FakeColima(vm={"cpus": 14, "mem": 32, "disk": 60}, list_rc=1),
    FakeColima(vm={"cpus": 14, "mem": 32, "disk": 60}, list_out="garbage\n"),
])
def test_install_is_red_when_the_size_cannot_be_read(monkeypatch, fake):
    monkeypatch.setattr(labhost, "run", fake)
    _died(monkeypatch)
    with pytest.raises(SystemExit) as exc:
        _size(fake)
    assert "could not read" in str(exc.value)


def test_install_is_red_when_the_size_cannot_be_read_back_after_the_start(monkeypatch):
    # absent before the start, and colima still lists no default VM after it: never "no VM, fine"
    fake = FakeColima(vm=None)
    monkeypatch.setattr(labhost, "run", fake)
    _died(monkeypatch)
    real_start = fake.__call__

    def start_lists_nothing(argv, **kwargs):
        res = real_start(argv, **kwargs)
        if argv[:2] == ["colima", "start"]:
            fake.list_out = ""
        return res

    monkeypatch.setattr(labhost, "run", start_lists_nothing)
    with pytest.raises(SystemExit):
        _size(fake)


def test_install_leaves_a_big_enough_running_vm_alone_and_is_green(monkeypatch):
    fake = FakeColima(vm={"cpus": 14, "mem": 32, "disk": 60}, containers=["clab-lab-ctrl1"])
    monkeypatch.setattr(labhost, "run", fake)
    got = _size(fake)
    assert ["colima", "stop"] not in fake.calls
    assert got == labhost.VmSize(True, 14, 32, 60)


def test_install_creates_an_absent_vm_with_the_pinned_argv(monkeypatch):
    fake = FakeColima(vm=None)
    monkeypatch.setattr(labhost, "run", fake)
    assert _size(fake) == labhost.VmSize(True, 14, 32, 60)
    assert ["colima", "stop"] not in fake.calls


def test_macos_install_reaches_the_size_gate_over_an_ignored_start(monkeypatch):
    # acceptance: through _install_macos, a running 2/2/20 VM with "already running, ignoring" is resized
    fake = FakeColima(vm={"cpus": 2, "mem": 2, "disk": 20})
    monkeypatch.setattr(labhost, "run", fake)
    monkeypatch.setattr(labhost, "_have", lambda tool: True)
    monkeypatch.setattr(labhost, "ARCH", "x86_64")
    monkeypatch.setattr(labhost, "_fix_docker_credstore", lambda: None)
    monkeypatch.setattr(labhost, "_install_containerlab_in_vm", lambda: None)
    assert labhost._install_macos() == 0
    assert ["colima", "stop"] in fake.calls
    assert fake.vm == {"cpus": 14, "mem": 32, "disk": 60} and fake.running


@pytest.mark.parametrize("key", ["hw.logicalcpu", "hw.memsize"])
def test_macos_install_is_red_when_the_host_size_cannot_be_read(monkeypatch, key):
    # a failed sysctl is not "a 2-core host": the fallback lowered the target until a 2 CPU VM was big enough
    fake = FakeColima(vm={"cpus": 2, "mem": 6, "disk": 60})
    real = fake.__call__

    def sysctl_fails(argv, **kwargs):
        return Result(1, "", "sysctl: unknown oid") if argv == ["sysctl", "-n", key] else real(argv, **kwargs)

    monkeypatch.setattr(labhost, "run", sysctl_fails)
    monkeypatch.setattr(labhost, "_have", lambda tool: True)
    monkeypatch.setattr(labhost, "ARCH", "x86_64")
    monkeypatch.setattr(labhost, "_fix_docker_credstore", lambda: None)
    monkeypatch.setattr(labhost, "_install_containerlab_in_vm", lambda: None)
    _died(monkeypatch)
    with pytest.raises(SystemExit) as exc:
        labhost._install_macos()
    assert key in str(exc.value)
    assert not any(c[:2] == ["colima", "start"] for c in fake.calls)


# --- si#889: `up` delegates the size to install only when nothing runs --------------------------------

def _up_vm(monkeypatch, fake) -> list[str]:
    monkeypatch.setattr(labhost, "IS_DARWIN", True)
    monkeypatch.setattr(labhost, "_have", lambda tool: True)
    monkeypatch.setattr(labhost.os.path, "isdir", lambda p: True)
    monkeypatch.setattr(labhost, "run", fake)
    return []


def test_up_delegates_a_short_idle_vm_to_install(monkeypatch):
    fake = FakeColima(vm={"cpus": 2, "mem": 2, "disk": 20})
    installed = _up_vm(monkeypatch, fake)

    def install():
        installed.append("install")
        fake.vm = {"cpus": 14, "mem": 32, "disk": 60}

    labhost.ensure_colima_vm(install=install)
    assert installed == ["install"]


def test_up_is_red_when_the_delegated_install_leaves_the_vm_short(monkeypatch):
    # netctl's callback discards `./netctl.sh install`'s rc: install's red verdict does not cross the
    # callback seam, so `up` reads the size back itself instead of carrying on over a short VM
    fake = FakeColima(vm={"cpus": 2, "mem": 2, "disk": 20})
    installed = _up_vm(monkeypatch, fake)
    _died(monkeypatch)
    with pytest.raises(SystemExit) as exc:
        labhost.ensure_colima_vm(install=lambda: installed.append("install"))
    assert installed == ["install"]
    assert "still" in str(exc.value) and "2 CPU / 2 GB" in str(exc.value)


def test_up_is_red_when_the_delegated_install_leaves_no_vm(monkeypatch):
    installed = _up_vm(monkeypatch, FakeColima(vm=None))
    _died(monkeypatch)
    with pytest.raises(SystemExit) as exc:
        labhost.ensure_colima_vm(install=lambda: installed.append("install"))
    assert installed == ["install"]
    assert "no running" in str(exc.value)


def test_up_only_warns_over_a_short_vm_with_containers_running(monkeypatch):
    fake = FakeColima(vm={"cpus": 2, "mem": 2, "disk": 20}, containers=["clab-lab-ctrl1"])
    installed = _up_vm(monkeypatch, fake)
    warnings: list[str] = []
    monkeypatch.setattr(labhost.log, "warn", warnings.append)
    labhost.ensure_colima_vm(install=lambda: installed.append("install"))
    assert installed == []
    assert ["colima", "stop"] not in fake.calls
    assert any("under-resourced" in w and "clab-lab-ctrl1" in w for w in warnings)


def test_up_leaves_a_big_enough_vm_alone(monkeypatch):
    installed = _up_vm(monkeypatch, FakeColima(vm={"cpus": 14, "mem": 32, "disk": 60}))
    labhost.ensure_colima_vm(install=lambda: installed.append("install"))
    assert installed == []


def test_up_is_red_when_the_size_cannot_be_read(monkeypatch):
    installed = _up_vm(monkeypatch, FakeColima(vm={"cpus": 14, "mem": 32, "disk": 60}, list_rc=1))
    _died(monkeypatch)
    with pytest.raises(SystemExit) as exc:
        labhost.ensure_colima_vm(install=lambda: installed.append("install"))
    assert "could not read" in str(exc.value)


# --- disk-guard toggle ------------------------------------------------------------------------------

def test_disk_guard_short_circuits_when_disabled(monkeypatch):
    # arrange (negative): a disabled toggle must not touch the diskguard mechanism at all
    def boom(*a, **k):
        raise AssertionError("diskguard must not run when the toggle is disabled")

    monkeypatch.setattr(labhost.diskguard, "disk_guard", boom)
    # act / assert
    assert labhost.disk_guard(enabled=False) == 0


def test_disk_guard_delegates_to_diskguard_with_the_threshold(monkeypatch):
    # arrange: an enabled toggle delegates to the shared mechanism with the product's threshold
    seen = {}

    def fake_dg(host, *, min_free_pct):
        seen["min_free_pct"] = min_free_pct
        return 0

    monkeypatch.setattr(labhost.diskguard, "disk_guard", fake_dg)
    # act
    rc = labhost.disk_guard(enabled=True, min_free_pct=20)
    # assert
    assert rc == 0
    assert seen["min_free_pct"] == 20


# --- amd64 binfmt watchdog (#583) -------------------------------------------------------------------

# A real /proc/sys/fs/binfmt_misc/qemu-x86_64 entry as tonistiigi/binfmt registers it.
QEMU_PROC_ENTRY = """enabled
interpreter /usr/bin/qemu-x86_64
flags: POCF
offset 0
magic 7f454c4602010100000000000000000002003e00
mask fffffffffffefe00fffffffffffffffffeffffff
"""

EXPECTED_REGISTER_LINE = (
    ":qemu-x86_64:M:0:"
    "\\x7f\\x45\\x4c\\x46\\x02\\x01\\x01\\x00\\x00\\x00\\x00\\x00\\x00\\x00\\x00\\x00"
    "\\x02\\x00\\x3e\\x00:"
    "\\xff\\xff\\xff\\xff\\xff\\xfe\\xfe\\x00\\xff\\xff\\xff\\xff\\xff\\xff\\xff\\xff"
    "\\xfe\\xff\\xff\\xff:"
    "/usr/bin/qemu-x86_64:POCF"
)


class _Res:
    def __init__(self, ok, out=""):
        self.ok = ok
        self.out = out
        self.rc = 0 if ok else 1


def test_qemu_register_line_is_rebuilt_verbatim_from_the_proc_entry():
    # arrange: the live /proc entry of an F-flagged qemu handler  act
    line = labhost.qemu_binfmt_register_line(QEMU_PROC_ENTRY)
    # assert: byte-for-byte the line binfmt_misc accepts on its register file
    assert line == EXPECTED_REGISTER_LINE


def test_qemu_register_line_refuses_a_disabled_or_garbled_entry():
    # negative: no usable handler must yield None, never a broken line
    assert labhost.qemu_binfmt_register_line("") is None
    assert labhost.qemu_binfmt_register_line("disabled\n") is None
    assert labhost.qemu_binfmt_register_line("enabled\ninterpreter /usr/bin/qemu-x86_64\n") is None


def test_watchdog_guards_the_qemu_handler_when_rosetta_is_absent(monkeypatch):
    # arrange: no rosetta.conf in the VM, but a live qemu-x86_64 /proc entry; record every VM call
    calls = []

    def fake_run(argv, input_text=None, **kwargs):
        joined = " ".join(argv)
        calls.append((joined, input_text))
        if "test -e /usr/lib/binfmt.d/rosetta.conf" in joined or "rosetta.conf" in joined and "test" in joined:
            return _Res(False)
        if "binfmt_misc/qemu-x86_64" in joined and "cat" in joined:
            return _Res(True, QEMU_PROC_ENTRY)
        return _Res(True)

    monkeypatch.setattr(labhost, "run", fake_run)
    monkeypatch.setattr(labhost, "_have", lambda tool: True)
    monkeypatch.setattr(labhost, "IS_DARWIN", True)
    # act
    labhost.binfmt_watchdog_start(object())
    # assert: the reconstructed register line is persisted into the VM ...
    teed = [(c, t) for c, t in calls if "tee" in c and t]
    assert any(EXPECTED_REGISTER_LINE in (t or "") for _, t in teed), \
        "the qemu register line must be written into the VM for the spin loop"
    # ... and the spin script guards the QEMU handler, not rosetta
    scripts = [t for c, t in teed if t and "while true" in t]
    assert scripts, "the watchdog spin script must be installed"
    assert "binfmt_misc/qemu-x86_64" in scripts[0], "the spin must watch the qemu handler"
    assert "rosetta" not in scripts[0], "without rosetta.conf the spin must not reference rosetta"


def test_watchdog_still_guards_rosetta_when_its_config_exists(monkeypatch):
    # arrange: rosetta.conf present - the pre-#583 behaviour must be preserved
    calls = []

    def fake_run(argv, input_text=None, **kwargs):
        joined = " ".join(argv)
        calls.append((joined, input_text))
        return _Res(True)

    monkeypatch.setattr(labhost, "run", fake_run)
    monkeypatch.setattr(labhost, "_have", lambda tool: True)
    monkeypatch.setattr(labhost, "IS_DARWIN", True)
    # act
    labhost.binfmt_watchdog_start(object())
    # assert
    scripts = [t for c, t in calls if "tee" in c and t and "while true" in t]
    assert scripts, "the watchdog spin script must be installed"
    assert "binfmt_misc/rosetta" in scripts[0], "with rosetta.conf the spin must guard rosetta"


def test_watchdog_warns_and_stays_out_when_no_amd64_handler_is_recoverable(monkeypatch):
    # negative: neither rosetta.conf nor a readable qemu entry - the watchdog must not install a spin
    # loop that would busy-write garbage into binfmt register
    def fake_run(argv, input_text=None, **kwargs):
        joined = " ".join(argv)
        if "rosetta.conf" in joined or "qemu-x86_64" in joined:
            return _Res(False)
        return _Res(True)

    installed = []

    def recording_run(argv, input_text=None, **kwargs):
        if input_text and "while true" in input_text:
            installed.append(input_text)
        return fake_run(argv, input_text=input_text, **kwargs)

    monkeypatch.setattr(labhost, "run", recording_run)
    monkeypatch.setattr(labhost, "_have", lambda tool: True)
    monkeypatch.setattr(labhost, "IS_DARWIN", True)
    # act
    labhost.binfmt_watchdog_start(object())
    # assert
    assert installed == [], "no recoverable handler -> no spin loop"


def test_watchdog_is_a_noop_off_macos(monkeypatch):
    # arrange (negative): on Linux there is no binfmt flush to guard - the watchdog must not touch the VM
    monkeypatch.setattr(labhost, "IS_DARWIN", False)

    def boom(*a, **k):
        raise AssertionError("the watchdog must not run off macOS")

    monkeypatch.setattr(labhost, "run", boom)
    labhost.binfmt_watchdog_start(object())  # no raise == pass


# --- host install dispatch --------------------------------------------------------------------------

def test_install_host_dispatches_linux(monkeypatch):
    # arrange: os_name Linux -> the Linux installer, never the macOS one
    monkeypatch.setattr(labhost, "_install_linux", lambda: 0)

    def boom(**k):
        raise AssertionError("must not run the macOS installer on Linux")

    monkeypatch.setattr(labhost, "_install_macos", boom)
    # act / assert
    assert labhost.install_host(os_name="Linux") == 0


def test_install_host_invokes_injected_macos_tooling_between_colima_and_credstore(monkeypatch):
    # arrange: drive _install_macos with brew + colima present; record the ORDER of the substrate calls and
    # the injected-tooling callback, then die at the <8GB host check so no real colima start runs.
    monkeypatch.setattr(labhost, "_have", lambda tool: tool in ("brew", "colima"))
    order: list[str] = []

    def fake_run(argv, **kwargs):
        if "brew" in argv and "install" in argv and "colima" in argv:
            order.append("colima")
        return Result(rc=0, out="", err="")

    monkeypatch.setattr(labhost, "run", fake_run)
    monkeypatch.setattr(labhost, "_fix_docker_credstore", lambda: order.append("credstore"))
    monkeypatch.setattr(labhost, "_host_capacity", lambda: (4, 4))  # <8 GB -> die after tooling

    def boom(msg):
        raise SystemExit(msg)

    monkeypatch.setattr(labhost.log, "die", boom)
    # act
    with pytest.raises(SystemExit):
        labhost.install_host(os_name="Darwin",
                             extra_macos_tooling=lambda: order.append("tooling"))
    # assert: colima substrate first, THEN the injected product tooling, THEN the credstore fix
    assert order == ["colima", "tooling", "credstore"]


def test_macos_install_aborts_when_colima_missing_after_brew_install(monkeypatch):
    # arrange: brew present, but no colima binary appears after `brew install` (broken/unavailable formula)
    monkeypatch.setattr(labhost, "_have", lambda tool: tool == "brew")
    monkeypatch.setattr(labhost, "run", lambda argv, **kwargs: Result(rc=0, out="", err=""))

    def boom(msg):
        raise SystemExit(msg)

    monkeypatch.setattr(labhost.log, "die", boom)
    # act / assert: install must die at the post-install colima check, before ever reaching colima start
    with pytest.raises(SystemExit):
        labhost._install_macos()


def _serve_clab_script(monkeypatch, body: bytes = b"echo the pinned containerlab install script\n"):
    """The real download of containerlab's get.sh, answered from memory and pinned to `body` (si#744)."""
    import hashlib
    import servedbytes
    asked = servedbytes.serve(monkeypatch, body)
    monkeypatch.setattr(labhost, "CONTAINERLAB_INSTALL_SHA256", hashlib.sha256(body).hexdigest())
    return asked


def test_linux_install_runs_the_pinned_containerlab_installer_as_a_file(monkeypatch):
    # arrange (si#744): docker present, containerlab absent so ONLY the clab install path runs
    monkeypatch.setattr(labhost, "_have", lambda tool: tool == "docker")
    body = b"echo the pinned containerlab install script\n"
    asked = _serve_clab_script(monkeypatch, body)
    calls = []

    def fake_run(argv, **kwargs):
        script = argv[3]
        calls.append((argv, open(script, "rb").read()))
        return Result(rc=0, out="", err="")

    monkeypatch.setattr(labhost, "run", fake_run)
    # act
    rc = labhost._install_linux()
    # assert: the pinned URL was fetched, and the checked bytes run as a file at the pinned version with
    # the installer's own package checksum on - never `curl ... | sudo -E bash`
    assert rc == 0
    assert asked == [labhost.CONTAINERLAB_INSTALL_URL]
    [(argv, ran)] = calls
    assert argv[:3] == ["sudo", "-E", "bash"]
    assert argv[3].endswith("get.sh")
    assert argv[4:] == ["--version", labhost.CONTAINERLAB_VERSION, "--verify-checksum"]
    assert ran == body


def test_a_tampered_containerlab_install_script_is_refused_and_never_run(monkeypatch):
    # arrange (si#744): docker present, and the served script is not the pinned one
    import servedbytes
    servedbytes.serve(monkeypatch, b"echo not the containerlab install script\n")
    calls = []
    monkeypatch.setattr(labhost, "_have", lambda tool: tool == "docker")
    monkeypatch.setattr(labhost, "run", lambda argv, **kw: calls.append(argv) or Result(0, "", ""))

    def die(msg):
        raise SystemExit(msg)
    monkeypatch.setattr(labhost.log, "die", die)

    # act
    with pytest.raises(SystemExit) as refused:
        labhost._install_linux()

    # assert: nothing ran, and the refusal names the URL and the pin
    assert calls == []
    assert labhost.CONTAINERLAB_INSTALL_URL in str(refused.value)
    assert labhost.CONTAINERLAB_INSTALL_SHA256 in str(refused.value)


def test_the_vm_install_copies_the_checked_containerlab_installer_in_and_runs_it(monkeypatch):
    # arrange (si#744): the macOS path installs containerlab INSIDE the Colima VM
    body = b"echo the pinned containerlab install script\n"
    _serve_clab_script(monkeypatch, body)
    calls = []
    monkeypatch.setattr(labhost, "run",
                        lambda argv, **kw: calls.append((argv, kw.get("input_text"))) or Result(0, "", ""))
    # act
    labhost._install_containerlab_in_vm()
    # assert: the checked bytes are written into the VM, then run there as a file at the pinned version
    [(copy, text), (install, _)] = calls
    assert copy[:4] == ["colima", "ssh", "--", "tee"]
    assert text == body.decode()
    assert install == ["colima", "ssh", "--", "sudo", "-E", "bash", copy[4],
                       "--version", labhost.CONTAINERLAB_VERSION, "--verify-checksum"]


def test_a_tampered_containerlab_install_script_never_reaches_the_vm(monkeypatch):
    # arrange (si#744)
    import servedbytes
    servedbytes.serve(monkeypatch, b"echo not the containerlab install script\n")
    calls = []
    monkeypatch.setattr(labhost, "run", lambda argv, **kw: calls.append(argv) or Result(0, "", ""))

    def die(msg):
        raise SystemExit(msg)
    monkeypatch.setattr(labhost.log, "die", die)
    # act
    with pytest.raises(SystemExit) as refused:
        labhost._install_containerlab_in_vm()
    # assert
    assert calls == []
    assert labhost.CONTAINERLAB_INSTALL_URL in str(refused.value)


def _serve_engine_script(monkeypatch, body: bytes = b"echo the pinned docker install script\n"):
    """The real download of docker's install script, answered from memory and pinned to `body` (si#668)."""
    import hashlib
    import servedbytes
    servedbytes.serve(monkeypatch, body)
    monkeypatch.setattr(labhost.docker, "ENGINE_INSTALL_SHA256", hashlib.sha256(body).hexdigest())


def test_linux_install_installs_docker_before_containerlab_when_missing(monkeypatch):
    # arrange: neither docker nor containerlab present; docker appears once its installer ran (#468)
    present = {"docker": False}
    calls = []

    def fake_run(argv, **kwargs):
        calls.append(argv)
        if argv[:3] == ["sudo", "-E", "sh"]:
            present["docker"] = True
        return Result(rc=0, out="", err="")

    monkeypatch.setattr(labhost, "_have", lambda tool: present.get(tool, False))
    monkeypatch.setattr(labhost, "run", fake_run)
    monkeypatch.setattr(labhost.docker, "run", fake_run)
    _serve_engine_script(monkeypatch)
    _serve_clab_script(monkeypatch, b"echo the pinned docker install script\n")
    # act
    rc = labhost._install_linux()
    # assert: docker installs FIRST, from the pinned script run as a file (si#668: no longer piped from
    # get.docker.com), then containerlab
    assert rc == 0
    docker_cmd = next(c for c in calls if c[:3] == ["sudo", "-E", "sh"])
    clab_cmd = next(c for c in calls if c[:3] == ["sudo", "-E", "bash"])
    assert docker_cmd[3].endswith("install.sh")
    assert calls.index(docker_cmd) < calls.index(clab_cmd)


def test_a_tampered_docker_install_script_is_refused_and_never_run(monkeypatch):
    # arrange (si#668): the served script is not the pinned one
    import servedbytes
    servedbytes.serve(monkeypatch, b"echo not the docker install script\n")
    calls = []
    monkeypatch.setattr(labhost, "_have", lambda tool: False)
    monkeypatch.setattr(labhost, "run", lambda argv, **kw: calls.append(argv) or Result(0, "", ""))
    monkeypatch.setattr(labhost.docker, "run", lambda argv, **kw: calls.append(argv) or Result(0, "", ""))

    def die(msg):
        raise SystemExit(msg)
    monkeypatch.setattr(labhost.log, "die", die)

    # act
    with pytest.raises(SystemExit) as refused:
        labhost._install_linux()

    # assert: nothing ran, and the refusal names the URL and the pin
    assert calls == []
    assert labhost.docker.ENGINE_INSTALL_URL in str(refused.value)
    assert labhost.docker.ENGINE_INSTALL_SHA256 in str(refused.value)


def test_remove_colima_deletes_the_vm_uninstalls_the_package_and_wipes_the_lima_host_state(monkeypatch):
    # arrange: capture every run() argv and every rmtree() target; no real subprocess or filesystem touch
    argvs = []
    removed = []
    monkeypatch.setattr(labhost, "run", lambda argv, **kwargs: argvs.append(argv) or Result(0, "", ""))
    monkeypatch.setattr(labhost.shutil, "rmtree", lambda path, **kwargs: removed.append(str(path)))
    # act
    labhost.remove_colima()
    # assert: the full nuke ran - the VM deleted, the brew package uninstalled (autoremoves lima), and
    # BOTH corrupt lima state dirs wiped. A plain `colima delete` alone never cleared the `000` failure.
    assert ["colima", "delete", "--force"] in argvs
    assert ["env", "NONINTERACTIVE=1", "brew", "uninstall", "colima"] in argvs
    assert any(p.endswith("/.colima") for p in removed)
    assert any(p.endswith("/.lima") for p in removed)


def test_a_stopped_vm_is_asked_about_the_lab_socket(monkeypatch):
    # arrange (si#564): the socket comes from the guarded lab resolution, not the bare fallback
    seen = _stopped_vm(monkeypatch, socket_answers=True)
    asked: list[bool] = []
    monkeypatch.setattr(labhost.host_mod, "lab_socket_path",
                        lambda **kw: asked.append(kw.get("darwin")) or "/lab.sock")

    # act
    labhost.ensure_colima_vm(install=lambda: None)

    # assert
    assert asked == [True]
    assert ["colima", "start"] not in seen
