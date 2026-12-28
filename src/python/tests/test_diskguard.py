"""Unit tests for simplon.adapters.diskguard.disk_guard - the docker-disk probe/decide/prune engine. A fake
Host feeds canned `df` Results (no real subprocess, no docker); the prune commands are captured via a
patched run. AAA throughout. (Moved here from netctl's guard tests - the guard mechanism is platform's now;
the netctl-side toggle stays in netctl.)"""
from simplon.adapters import diskguard
from simplon.kernel.run import Result


class _FakeHost:
    """Returns the queued `df` Results in order (then a benign default), recording each probe."""

    def __init__(self, *results: Result) -> None:
        self._results = list(results)
        self.calls: list[str] = []

    def sh(self, script: str, *, capture: bool = True) -> Result:
        self.calls.append(script)
        return self._results.pop(0) if self._results else Result(0, "", "")


def test_disk_guard_is_a_noop_when_docker_is_absent(monkeypatch):
    # arrange: no docker binary on PATH
    monkeypatch.setattr(diskguard.shutil, "which", lambda _: None)
    host = _FakeHost()

    # act
    rc = diskguard.disk_guard(host)

    # assert: returns 0 and never probed the disk
    assert rc == 0
    assert host.calls == []


def test_disk_guard_skips_when_df_line_is_unparseable(monkeypatch):
    # arrange: docker present, but df yields no numeric capacity field
    monkeypatch.setattr(diskguard.shutil, "which", lambda _: "/usr/bin/docker")
    pruned: list[list[str]] = []
    monkeypatch.setattr(diskguard, "run", lambda argv, **kw: pruned.append(argv) or Result(0, "", ""))
    host = _FakeHost(Result(0, "garbage line without fields", ""))

    # act
    rc = diskguard.disk_guard(host)

    # assert: skipped silently, no prune
    assert rc == 0
    assert pruned == []


def test_disk_guard_prunes_when_free_below_threshold(monkeypatch):
    # arrange: 8% free (< 15%) -> must prune; second df shows recovered space
    monkeypatch.setattr(diskguard.shutil, "which", lambda _: "/usr/bin/docker")
    pruned: list[list[str]] = []
    monkeypatch.setattr(diskguard, "run", lambda argv, **kw: pruned.append(argv) or Result(0, "", ""))
    host = _FakeHost(
        Result(0, "overlay 100 92 8 92% /var/lib/docker", ""),
        Result(0, "overlay 100 40 60 40% /var/lib/docker", ""),
    )

    # act
    rc = diskguard.disk_guard(host)

    # assert: both prune commands ran
    assert rc == 0
    assert ["docker", "image", "prune", "-f"] in pruned
    assert ["docker", "builder", "prune", "-f"] in pruned


def test_disk_guard_does_not_prune_when_enough_free(monkeypatch):
    # arrange: 60% free (>= 15%) -> no prune
    monkeypatch.setattr(diskguard.shutil, "which", lambda _: "/usr/bin/docker")
    pruned: list[list[str]] = []
    monkeypatch.setattr(diskguard, "run", lambda argv, **kw: pruned.append(argv) or Result(0, "", ""))
    host = _FakeHost(Result(0, "overlay 100 40 60 40% /var/lib/docker", ""))

    # act
    rc = diskguard.disk_guard(host)

    # assert
    assert rc == 0
    assert pruned == []


def test_disk_guard_honours_a_custom_min_free_pct(monkeypatch):
    # arrange: 20% free; default 15% would NOT prune, but a 25% threshold must
    monkeypatch.setattr(diskguard.shutil, "which", lambda _: "/usr/bin/docker")
    pruned: list[list[str]] = []
    monkeypatch.setattr(diskguard, "run", lambda argv, **kw: pruned.append(argv) or Result(0, "", ""))
    host = _FakeHost(
        Result(0, "overlay 100 80 20 80% /var/lib/docker", ""),
        Result(0, "overlay 100 50 50 50% /var/lib/docker", ""),
    )

    # act
    rc = diskguard.disk_guard(host, min_free_pct=25)

    # assert: the higher threshold triggered a prune
    assert rc == 0
    assert ["docker", "image", "prune", "-f"] in pruned


# --- the preflight, which FAILS instead of pruning (si#327) ---------------------------------------------
# A guard prunes and carries on; a preflight decides whether a job may start at all. They are different
# answers to different questions, so they are different functions - and the preflight is the one that may
# return non-zero, because "this machine is too full to build on" is exactly what a job needs told BEFORE
# it spends eight minutes discovering it as `E: You don't have enough free space in /var/cache/apt`.


def test_preflight_passes_when_there_is_room():
    # arrange: 70% used -> 30% free
    host = _FakeHost(Result(0, "/dev/vda1 100 70 30 70% /var/lib/docker", ""))

    # act
    rc = diskguard.preflight(host)

    # assert
    assert rc == 0


def test_preflight_fails_fast_when_the_disk_is_too_full():
    # arrange: 90% used -> 10% free, below the 15% default (i.e. above the 85%-used line)
    host = _FakeHost(Result(0, "/dev/vda1 100 90 10 90% /var/lib/docker", ""))

    # act
    rc = diskguard.preflight(host)

    # assert: NON-zero - the whole point. A job on this machine is going to die in a later step.
    assert rc == 1


def test_preflight_needs_no_docker_because_df_does_not(monkeypatch):
    # arrange: no docker binary at all. The guard no-ops here (it cannot prune without docker), but a
    # preflight only reads `df`, and a machine whose engine has not been bootstrapped yet still has a
    # disk that can be full. Measured shape: DELIVERY_DOCKER_BOOTSTRAP installs the engine INSIDE the
    # job, so the first step runs before docker exists.
    monkeypatch.setattr(diskguard.shutil, "which", lambda _: None)
    host = _FakeHost(Result(0, "/dev/vda1 100 90 10 90% /", ""))

    # act
    rc = diskguard.preflight(host)

    # assert: it still measured, and it still refused
    assert rc == 1
    assert host.calls, "a preflight must probe the disk even with no docker on the machine"


def test_preflight_falls_back_to_the_root_filesystem_when_the_data_dir_is_absent():
    # arrange: first probe fails (no /var/lib/docker yet - pre-bootstrap), second answers for `/`
    host = _FakeHost(Result(1, "", "df: /var/lib/docker: No such file or directory"),
                     Result(0, "/dev/vda1 100 90 10 90% /", ""))

    # act
    rc = diskguard.preflight(host)

    # assert: it did not give up on the first miss, and the fallback verdict stands
    assert rc == 1
    assert host.calls[0].startswith("df -P /var/lib/docker")
    assert host.calls[1].startswith("df -P / ")


def test_preflight_does_not_pass_silently_when_it_cannot_measure(monkeypatch):
    # arrange: both probes unparseable - the case that used to be indistinguishable from a healthy disk
    said: list[str] = []
    monkeypatch.setattr(diskguard.log, "warn", lambda msg: said.append(msg))
    host = _FakeHost(Result(0, "garbage", ""), Result(0, "garbage", ""))

    # act
    rc = diskguard.preflight(host)

    # assert: it does NOT fail the job on an unreadable df - a preflight that blocks every build because
    # `df` changed its output would be worse than the defect - but it SAYS SO, loudly, which is the half
    # that was missing.
    assert rc == 0
    assert said, "an unmeasurable disk must be reported, not passed over"


def test_preflight_honours_a_custom_threshold():
    # arrange: 20% free, and 25 demanded
    host = _FakeHost(Result(0, "/dev/vda1 100 80 20 80% /var/lib/docker", ""))

    # act / assert
    assert diskguard.preflight(host, min_free_pct=25) == 1


# --- the cleanup, which runs after the verdict is already known -----------------------------------------


_LISTED = "\n".join((
    '{"Name":"simplon","Driver":"docker-container","Current":false,"Nodes":[{"Endpoint":"unix:///var/run/docker.sock","Status":"running"}]}',
    '{"Name":"simplon","Driver":"docker-container","Current":false,"Nodes":[{"Endpoint":"unix:///var/run/docker.sock","Status":"running"}]}',
    '{"Name":"default","Driver":"docker","Current":true,"Nodes":[{"Endpoint":"default","Status":"running"}]}'))


class _Docker:
    """A stand-in for docker: answers `buildx ls` with `listed`, refuses what `refuses` names, records the rest."""

    def __init__(self, monkeypatch, listed: Result = Result(0, _LISTED, ""), refuses: str = "") -> None:
        self.ran: list[list[str]] = []
        self.said: list[str] = []
        self._listed, self._refuses = listed, refuses
        monkeypatch.setattr(diskguard.shutil, "which", lambda _: "/usr/bin/docker")
        monkeypatch.setattr(diskguard, "run", self._run)
        for level in ("info", "ok", "warn"):
            monkeypatch.setattr(diskguard.log, level, lambda msg, level=level: self.said.append(f"{level}: {msg}"))

    def _run(self, argv, **kw):
        if argv[1:3] == ["buildx", "ls"]:
            return self._listed
        self.ran.append(argv)
        assert kw.get("timeout"), "a prune without a limit can hang the job's last step"
        return Result(1, "", "permission denied") if self._refuses and self._refuses in argv else Result(0, "", "")


def test_cleanup_prunes_every_builder_and_the_dangling_images_with_an_age_filter(monkeypatch):
    docker = _Docker(monkeypatch)

    assert diskguard.cleanup() == 0

    # the age filter keeps a warm cache warm and leaves alone what another runner on this docker builds now
    assert docker.ran == [
        ["docker", "buildx", "prune", "--builder", "simplon", "-af", "--filter", "until=24h"],
        ["docker", "buildx", "prune", "--builder", "default", "-af", "--filter", "until=24h"],
        ["docker", "image", "prune", "-f", "--filter", "until=24h"]]


def test_cleanup_touches_no_volume_and_no_tagged_image(monkeypatch):
    docker = _Docker(monkeypatch)

    diskguard.cleanup()

    assert docker.ran
    for argv in docker.ran:
        assert "--volumes" not in argv and "volume" not in argv and "system" not in argv
        assert not (argv[1] == "image" and {"-a", "-af", "--all"} & set(argv)), "-a takes tagged images too"


def test_cleanup_without_buildx_prunes_the_engines_own_cache(monkeypatch):
    docker = _Docker(monkeypatch, listed=Result(1, "", "'buildx' is not a docker command"))

    assert diskguard.cleanup() == 0

    assert docker.ran[0] == ["docker", "builder", "prune", "-af", "--filter", "until=24h"]


def test_cleanup_leaves_a_builder_on_another_machine_alone_and_says_so(monkeypatch):
    docker = _Docker(monkeypatch, listed=Result(0, "\n".join((
        '{"Name":"far","Driver":"docker-container","Nodes":[{"Endpoint":"ssh://ci@build","Status":"running"}]}',
        '{"Name":"other","Driver":"docker","Current":false,"Nodes":[{"Endpoint":"other","Status":"running"}]}')), ""))

    assert diskguard.cleanup() == 0

    assert not any("far" in argv or "other" in argv for argv in docker.ran)
    assert any("far" in line for line in docker.said) and any("other" in line for line in docker.said)


def test_cleanup_says_that_a_stopped_builder_keeps_its_cache(monkeypatch):
    docker = _Docker(monkeypatch, listed=Result(
        0, '{"Name":"old","Driver":"docker-container","Nodes":[{"Endpoint":"unix:///var/run/docker.sock","Status":"stopped"}]}', ""))

    assert diskguard.cleanup() == 0

    assert not any("old" in argv for argv in docker.ran)
    assert any(line.startswith("warn") and "old" in line for line in docker.said)


def test_cleanup_is_a_noop_without_docker(monkeypatch):
    # arrange
    monkeypatch.setattr(diskguard.shutil, "which", lambda _: None)
    monkeypatch.setattr(diskguard, "run", lambda argv, **kw: (_ for _ in ()).throw(
        AssertionError("cleanup must not shell out to a docker that is not there")))

    # act / assert
    assert diskguard.cleanup() == 0


def test_cleanup_reports_a_refusing_docker_and_still_does_the_rest(monkeypatch):
    docker = _Docker(monkeypatch, refuses="simplon")

    # non-zero. The WORKFLOW decides this is not fatal (`continue-on-error`); the command does not decide it by
    # returning 0 for a prune that did not happen.
    assert diskguard.cleanup() == 1

    assert len(docker.ran) == 3
    assert any(line.startswith("warn") and "simplon" in line and "permission denied" in line for line in docker.said)


# --- the other disks of a job (si#1437) -----------------------------------------------------------------


def _said(monkeypatch) -> list[str]:
    said: list[str] = []
    for level in ("info", "ok", "warn", "error"):
        monkeypatch.setattr(diskguard.log, level, lambda msg, level=level: said.append(f"{level}: {msg}"))
    return said


class _Disks:
    """`df` for paths on named disks: path -> (disk, used %, files used %)."""

    def __init__(self, disks: dict[str, tuple[str, str, str]]) -> None:
        self._disks = disks

    def sh(self, script: str, *, capture: bool = True) -> Result:
        _, flags, path, _ = script.split()
        if path not in self._disks:
            return Result(1, f"df: {path}: No such file or directory", "")
        name, used, files = self._disks[path]
        return Result(0, f"Filesystem x x x x Mounted on\n{name} 100 1 1 {files if 'i' in flags else used} /mnt/{name}", "")


ALSO = (("the temporary directory", "/tmp"), ("the workspace", "/work"))


def test_preflight_says_one_line_per_disk(monkeypatch):
    said = _said(monkeypatch)
    host = _Disks({"/var/lib/docker": ("a", "20%", "5%"), "/tmp": ("tmpfs", "30%", "6%"), "/work": ("a", "20%", "5%")})

    assert diskguard.preflight(host, also=ALSO) == 0

    assert len(said) == 2 and all(line.startswith("ok") for line in said)
    assert "docker" in said[0] and "the workspace" in said[0] and "80%" in said[0] and "95%" in said[0]
    assert "the temporary directory" in said[1] and "70%" in said[1]


def test_preflight_refuses_a_full_temporary_directory(monkeypatch):
    said = _said(monkeypatch)
    host = _Disks({"/var/lib/docker": ("a", "20%", "5%"), "/tmp": ("tmpfs", "90%", "6%"), "/work": ("a", "20%", "5%")})

    assert diskguard.preflight(host, also=ALSO) == 1

    assert any(line.startswith("error") and "/tmp" in line and "10%" in line for line in said)


def test_preflight_refuses_a_directory_that_can_take_no_more_files(monkeypatch):
    said = _said(monkeypatch)
    host = _Disks({"/var/lib/docker": ("a", "20%", "5%"), "/tmp": ("tmpfs", "2%", "99%"), "/work": ("a", "20%", "5%")})

    assert diskguard.preflight(host, also=ALSO) == 1

    assert any(line.startswith("error") and "/tmp" in line and "1%" in line and "files" in line for line in said)


def test_a_disk_without_a_fixed_number_of_files_is_no_unknown_one(monkeypatch):
    said = _said(monkeypatch)

    assert diskguard.preflight(_Disks({"/var/lib/docker": ("btrfs", "20%", "-")})) == 0

    assert len(said) == 1 and said[0].startswith("ok") and "files" not in said[0]


def test_a_disk_that_cannot_be_measured_is_said_and_does_not_fail(monkeypatch):
    said = _said(monkeypatch)

    assert diskguard.preflight(_Disks({"/var/lib/docker": ("a", "20%", "5%"), "/work": ("a", "20%", "5%")}), also=ALSO) == 0

    assert any(line.startswith("warn") and "/tmp" in line for line in said)


def test_a_path_with_a_space_reaches_df_as_one(monkeypatch):
    _said(monkeypatch)
    host = _FakeHost()
    diskguard.preflight(host, also=(("the workspace", "/my work"),))
    assert any("'/my work'" in call for call in host.calls)
