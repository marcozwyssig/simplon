"""si#327: the docker-disk hygiene of a CI host, configured deliberately and as root.

WHY A COMMAND AND NOT A RUNBOOK PARAGRAPH, which is `ciprivileges`' argument at a second place. The
measured cause of this repository's dead CI was 64 GB in /var/lib/docker on a container with a ZFS
refquota, answering `Disk quota exceeded`. The cure is four settings and a timer, and it has to be applied
to EVERY runner - eight of them in this account, across three repositories. Eight hand-edits of a JSON
file is how one host ends up with `log-opts` and no `builder.gc`, and nothing says which.

WHY IT MERGES AND NEVER OVERWRITES. `/etc/docker/daemon.json` is where a host's `data-root`,
`registry-mirrors` and `insecure-registries` live. A command that wrote a fresh document with the four
settings it cares about would silently take a mirror away from a machine that needs one - and the symptom
would appear on the next build, nowhere near this command.

WHY A RESTART IS CONDITIONAL. `systemctl restart docker` kills every running container, which on a runner
means killing the job that is calling this. So the restart happens only when the file actually changed,
and a second run of an already-configured host must not touch the engine at all.

AAA; the name states the behaviour under test.
"""
import json
import tempfile
from types import SimpleNamespace

import pytest

from simplon.adapters import tempclean
from simplon.tasks import cidisk


class _Boom(Exception):
    pass


def _die(msg, *a, **k):
    raise _Boom(msg)


def _recorder(calls, rc=0):
    from simplon.kernel.run import Result as R
    return lambda argv, **kw: calls.append(list(argv)) or R(rc=rc, out="", err="")


@pytest.fixture
def host(monkeypatch, tmp_path):
    """A fake host: root, with /etc/docker and /etc/systemd/system redirected into tmp_path."""
    monkeypatch.setattr(cidisk.os, "getuid", lambda: 0)
    monkeypatch.setattr(cidisk.log, "die", _die)
    etc = tmp_path / "etc-docker"
    etc.mkdir()
    monkeypatch.setattr(cidisk, "DAEMON_JSON", etc / "daemon.json")
    units = tmp_path / "systemd"
    units.mkdir()
    monkeypatch.setattr(cidisk, "UNIT_DIR", units)
    return tmp_path


# --- the pure merge -------------------------------------------------------------------------------------


def test_merged_adds_the_four_settings_to_an_empty_document():
    # arrange / act
    out = cidisk.merged({})

    # assert: exactly what was asked for, and the numbers are the module's constants rather than repeats
    assert out["log-driver"] == cidisk.LOG_DRIVER
    assert out["log-opts"] == {"max-size": cidisk.LOG_MAX_SIZE, "max-file": cidisk.LOG_MAX_FILE}
    assert out["builder"]["gc"] == {"enabled": True, "defaultKeepStorage": cidisk.KEEP_STORAGE}


def test_merged_keeps_settings_this_command_knows_nothing_about():
    # arrange: the keys a real runner's daemon.json actually carries
    current = {"data-root": "/srv/docker", "registry-mirrors": ["https://mirror.example"],
               "insecure-registries": ["registry.lan:5000"]}

    # act
    out = cidisk.merged(current)

    # assert: nothing of the host's own was dropped - the whole reason this is a merge
    assert out["data-root"] == "/srv/docker"
    assert out["registry-mirrors"] == ["https://mirror.example"]
    assert out["insecure-registries"] == ["registry.lan:5000"]


def test_merged_keeps_a_foreign_builder_subkey_while_setting_gc():
    # arrange: `builder:` may already carry entitlements; only `gc` is ours
    current = {"builder": {"entitlements": {"security-insecure": True}}}

    # act
    out = cidisk.merged(current)

    # assert
    assert out["builder"]["entitlements"] == {"security-insecure": True}
    assert out["builder"]["gc"]["enabled"] is True


def test_merged_replaces_a_hand_edited_fragment_that_is_not_a_mapping():
    # arrange: a real daemon.json is hand-edited, and `log-opts` can be a string there. Merging into it
    # would raise - out of the one command whose promise is that it leaves what it cannot understand alone.
    current = {"log-opts": "max-size=10m", "builder": ["nonsense"]}

    # act
    out = cidisk.merged(current)

    # assert: the settings still land, and nothing raised
    assert out["log-opts"] == {"max-size": cidisk.LOG_MAX_SIZE, "max-file": cidisk.LOG_MAX_FILE}
    assert out["builder"]["gc"]["enabled"] is True


def test_merged_is_idempotent():
    # arrange / act: merging twice is merging once - the property the conditional restart rests on
    once = cidisk.merged({})

    # assert
    assert cidisk.merged(once) == once


# --- the command ---------------------------------------------------------------------------------------


def test_hygiene_refuses_when_not_root(monkeypatch, host):
    # arrange
    monkeypatch.setattr(cidisk.os, "getuid", lambda: 1000)

    # act / assert: it names the cure, which is the value of the refusal
    with pytest.raises(_Boom) as caught:
        cidisk.hygiene()
    assert "root" in str(caught.value)


def test_hygiene_writes_the_daemon_config_and_restarts_docker(host, monkeypatch):
    # arrange
    calls: list[list[str]] = []
    monkeypatch.setattr(cidisk, "run", _recorder(calls))

    # act
    rc = cidisk.hygiene()

    # assert
    assert rc == 0
    written = json.loads(cidisk.DAEMON_JSON.read_text())
    assert written["log-opts"]["max-size"] == cidisk.LOG_MAX_SIZE
    assert ["systemctl", "restart", "docker"] in calls


def test_hygiene_does_not_restart_docker_when_nothing_changed(host, monkeypatch):
    # arrange: an already-configured host
    # `document()` and not a second json.dumps: reproducing the bytes by hand is what made this test
    # fail the first time, and the failure was right - see the function's own docstring.
    cidisk.DAEMON_JSON.write_text(cidisk.document({}))
    calls: list[list[str]] = []
    monkeypatch.setattr(cidisk, "run", _recorder(calls))

    # act
    rc = cidisk.hygiene()

    # assert: a restart kills the job that is calling this, so an unchanged file must not cause one
    assert rc == 0
    assert ["systemctl", "restart", "docker"] not in calls


def test_hygiene_refuses_an_unparseable_daemon_json_without_writing(host, monkeypatch):
    # arrange: a hand-edited file with a trailing comma
    cidisk.DAEMON_JSON.write_text('{"data-root": "/srv/docker",}')
    monkeypatch.setattr(cidisk, "run", _recorder([]))

    # act / assert: it does NOT overwrite what it could not read - that would be the data loss this
    # whole command exists to avoid, committed by the command itself
    with pytest.raises(_Boom):
        cidisk.hygiene()
    assert cidisk.DAEMON_JSON.read_text() == '{"data-root": "/srv/docker",}'


def test_hygiene_installs_the_timer_and_enables_it(host, monkeypatch):
    # arrange
    calls: list[list[str]] = []
    monkeypatch.setattr(cidisk, "run", _recorder(calls))

    # act
    cidisk.hygiene()

    # assert: the unit, the timer, and the two systemctl calls that make a timer real
    service = (cidisk.UNIT_DIR / cidisk.SERVICE).read_text()
    timer = (cidisk.UNIT_DIR / cidisk.TIMER).read_text()
    assert f"until={cidisk.PRUNE_UNTIL}" in service
    assert "docker system prune -af" in service
    assert "OnCalendar=daily" in timer
    assert ["systemctl", "daemon-reload"] in calls
    assert ["systemctl", "enable", "--now", cidisk.TIMER] in calls


def test_the_scheduled_prune_does_not_touch_volumes(host, monkeypatch):
    # arrange
    monkeypatch.setattr(cidisk, "run", _recorder([]))

    # act
    cidisk.hygiene()

    # assert: a runner with a persistent volume would lose it, and the loss would look like a bug
    # somewhere else entirely
    assert "--volumes" not in (cidisk.UNIT_DIR / cidisk.SERVICE).read_text()


def test_dry_run_changes_nothing_on_the_host(host, monkeypatch):
    # arrange
    calls: list[list[str]] = []
    monkeypatch.setattr(cidisk, "run", _recorder(calls))

    # act
    rc = cidisk.hygiene(dry_run=True)

    # assert: eight hosts is the reason this flag exists - look first, then apply. A dry run may LOOK
    # (that is the point of it), so the property is not "ran nothing" but "changed nothing": no file
    # written, and no systemctl.
    assert rc == 0
    assert not cidisk.DAEMON_JSON.exists()
    assert not (cidisk.UNIT_DIR / cidisk.TIMER).exists()
    assert [c for c in calls if c[0] == "systemctl"] == []


# --- the two in-job halves: which directories a job has (si#1437) ------------------------------------------


@pytest.fixture
def job(monkeypatch, tmp_path):
    """A job on the host whose temporary directory and docker are stand-ins; `said` is what the commands print."""
    root, temp, said = tmp_path / "work", tmp_path / "temp", []
    root.mkdir(), temp.mkdir()
    monkeypatch.delenv("DELIVERY_ROUTE", raising=False)
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.setattr(cidisk.context, "current", lambda: SimpleNamespace(root=root, name="sample"))
    for name in ("TEMP", "TMP"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("TMPDIR", str(temp))
    monkeypatch.setattr(cidisk.shutil, "which", lambda _: None)
    for level in ("info", "ok", "warn", "error"):
        monkeypatch.setattr(cidisk.log, level, lambda msg, level=level: said.append(f"{level}: {msg}"))
    return SimpleNamespace(root=root, temp=temp, said=said)


def test_the_preflight_looks_at_the_temporary_directory_and_the_workspace(monkeypatch, job):
    asked: list = []
    monkeypatch.setattr(cidisk.diskguard, "preflight", lambda *, also: asked.extend(also) or 0)
    assert cidisk.preflight() == 0
    assert asked == [("the temporary directory", str(job.temp)), ("the workspace", str(job.root))]


def test_a_refusing_preflight_names_what_fills_the_directories(monkeypatch, job):
    monkeypatch.setattr(cidisk.diskguard, "preflight", lambda *, also: 1)
    (job.temp / "a-lot").write_bytes(b"x" * 1000)
    assert cidisk.preflight() == 1
    assert any(str(job.temp) in line and "'a-lot'" in line for line in job.said)


def test_inside_the_kernel_container_its_own_temporary_directory_is_not_taken_for_the_machines(monkeypatch, job):
    monkeypatch.setenv("DELIVERY_ROUTE", "inside")
    asked: list = []
    monkeypatch.setattr(cidisk.diskguard, "preflight", lambda *, also: asked.extend(also) or 0)
    monkeypatch.setattr(cidisk.diskguard, "cleanup", lambda: 0)
    monkeypatch.setattr(cidisk.tempclean, "clean", lambda *a, **kw: pytest.fail("the container's /tmp was cleaned"))
    assert cidisk.preflight() == 0 and cidisk.cleanup() == 0
    assert asked == [("the workspace", str(job.root))]
    assert sum("cannot be seen" in line for line in job.said) == 2


@pytest.mark.parametrize("docker_rc, failed, rc", [(0, [], 0), (1, [], 1), (0, [("pip-x", "no")], 1)])
def test_the_cleanup_does_both_halves_and_is_red_when_either_was_refused(monkeypatch, job, docker_rc, failed, rc):
    cleaned = []
    monkeypatch.setattr(cidisk.diskguard, "cleanup", lambda: docker_rc)
    monkeypatch.setattr(cidisk.tempclean, "clean", lambda directory, *, now: cleaned.append(directory)
                        or tempclean.Cleaned(0, 0, failed, [], []))
    assert cidisk.cleanup() == rc
    assert cleaned == [job.temp]
    assert [line for line in job.said if line.startswith("warn")] == [f"warn: not removed: {name!r}: {why}" for name, why in failed]


def test_in_ci_the_log_holds_sizes_and_counts_and_the_command_that_shows_the_names(monkeypatch, job):
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    monkeypatch.setattr(cidisk.sys, "argv", ["simplon", "support", "runner", "room"])
    monkeypatch.setattr(cidisk.diskguard, "preflight", lambda *, also: 1)
    monkeypatch.setattr(cidisk.diskguard, "cleanup", lambda: 0)
    (job.temp / "a-lot").write_bytes(b"x" * 3 * 2**20)
    (job.root / "in-the-tree").write_bytes(b"x")
    cleaned = tempclean.Cleaned(0, 0, [("pytest-of-somebody", "Permission denied")], [("simplon-secret", "it holds a git checkout")],
                                [tempclean.measure(job.temp / "a-lot")])
    monkeypatch.setattr(cidisk.tempclean, "clean", lambda directory, *, now: cleaned)

    assert cidisk.preflight() == 1 and cidisk.cleanup() == 1

    printed = "\n".join(job.said)
    assert not any(name in printed for name in ("a-lot", "in-the-tree", "somebody", "secret"))
    assert printed.count("3 MB, 1 files") == 2 and "Permission denied" in printed
    assert "`./sample.sh support runner room`" in printed
    assert any(line.startswith("info: 1 ") and "it holds a git checkout" in line for line in job.said)


def test_what_was_left_alone_is_named_on_the_machine_and_is_no_failure(monkeypatch, job):
    monkeypatch.setattr(cidisk.diskguard, "cleanup", lambda: 0)
    monkeypatch.setattr(cidisk.tempclean, "clean", lambda directory, *, now: tempclean.Cleaned(
        0, 0, [], [("/tmp/simplon-x", "it holds a git checkout")], []))
    assert cidisk.cleanup() == 0
    assert any("simplon-x" in line and "it holds a git checkout" in line for line in job.said)


def test_the_temporary_directory_is_chosen_without_writing_into_it(monkeypatch, job):
    """`tempfile` writes a file to choose one, so a full /tmp made it choose the next: /var/tmp, then the checkout."""
    monkeypatch.setattr(tempfile, "_get_default_tempdir", lambda: pytest.fail("a write was tried"))
    monkeypatch.setattr(tempfile, "tempdir", None)
    assert cidisk._temporary_directory() == job.temp


@pytest.mark.parametrize("given, chosen", [
    ({"TMPDIR": "a", "TEMP": "b", "TMP": "c"}, "a"), ({"TEMP": "b", "TMP": "c"}, "b"), ({"TMP": "c"}, "c"),
    ({"TMPDIR": "absent", "TMP": "c"}, "c"), ({}, "/tmp"), ({"TMPDIR": ""}, "/tmp")])
def test_the_variables_name_the_temporary_directory_in_pythons_order(monkeypatch, job, given, chosen):
    for name in "abc":
        (job.temp / name).mkdir()
    monkeypatch.delenv("TMPDIR")
    for name, value in given.items():
        monkeypatch.setenv(name, str(job.temp / value) if value else "")
    assert cidisk._temporary_directory() == job.temp / chosen   # an absolute second half wins


@pytest.mark.parametrize("temporary", [".", "inside", "..", "/", "link"])
def test_the_workspace_what_is_in_it_and_what_holds_it_are_never_cleaned(monkeypatch, job, temporary):
    (job.root / "inside").mkdir()
    (job.root / "link").symlink_to(job.root)
    monkeypatch.setenv("TMPDIR", str(job.root / temporary))
    monkeypatch.setattr(cidisk.diskguard, "cleanup", lambda: 0)
    monkeypatch.setattr(cidisk.tempclean, "clean", lambda *a, **kw: pytest.fail("cleaned"))
    assert cidisk.cleanup() == 0
    assert any(line.startswith("warn") and "nothing in it is removed" in line for line in job.said)
