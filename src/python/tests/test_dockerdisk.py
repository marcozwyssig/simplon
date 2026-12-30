"""`support:disk-guard` (si#1055): the placed command over the disk guard's engine. Every outcome is said, only an
unreadable setting is red. `df` and docker are canned; the real ones are run by hand, noted in the pull request."""
from __future__ import annotations

import pytest
import yaml

from simplon.kernel.run import Result
from simplon.manifest import context
from simplon.manifest.context import ProductContext
from simplon.tasks import dockerdisk

LOW, ROOMY = "overlay 100 92 8 92% /var/lib/docker", "overlay 100 40 60 40% /var/lib/docker"
NEXUS = {"compose_file": "nexus.yml", "container": "shop-nexus", "cli": "./shop.sh", "repositories_script": "repos.sh",
         "probe_image": "busybox", "volume": "shop-nexus-data",
         "group_command": "support nexus", "base_url_env": "SHOP_NEXUS", "mirrors_config": "mirrors.env",
         "content_probe_path": "/repository/docker-hub/v2/",
         "proxy_repositories": [{"name": "docker-hub", "format": "docker", "api": "docker/proxy"}]}
PINS = {"enabled_env": "SHOP_DISK_GUARD", "min_free_env": "SHOP_DISK_MIN_FREE_PCT"}


class _Host:
    def __init__(self, *df: str, refuse: tuple[str, ...] = (), volume: str = "shop-nexus-data") -> None:
        self.df, self.refuse, self.volume, self.docker_calls = list(df), refuse, volume, []

    def sh(self, script: str, *, capture: bool = True) -> Result:
        line = self.df.pop(0)
        return Result(1, "df: no such directory", "") if line == "refused" else Result(0, line, "")

    def docker(self, *args: str, capture: bool = True) -> Result:
        self.docker_calls.append(args)
        if args[0] in self.refuse:
            return Result(1, "", "a prune operation is already running")
        return Result(0, self.volume if args[0] == "volume" else "", "")


@pytest.fixture
def guard(monkeypatch, tmp_path, capsys):
    """Run the guard over a canned host and hand back (rc, the host, what it printed)."""
    def run(host: _Host, manifest=None, **env):
        (tmp_path / "shop.yaml").write_text(yaml.safe_dump({"product": "shop", "words": 2, **(manifest or {})}), encoding="utf-8")
        monkeypatch.setattr(context, "_current", ProductContext("shop", tmp_path, tmp_path / "shop.yaml"))
        for name in PINS.values():
            monkeypatch.delenv(name, raising=False)
        for name, value in env.items():
            monkeypatch.setenv(name, value)
        monkeypatch.setattr(dockerdisk, "Host", lambda: host)
        monkeypatch.setattr(dockerdisk.shutil, "which", lambda _: "/usr/bin/docker")
        rc = dockerdisk.guard(**PINS)
        printed = capsys.readouterr()
        return rc, host, printed.out + printed.err
    return run


def _prunes(host):
    return [call for call in host.docker_calls if call[1] == "prune"]


def test_a_low_disk_is_pruned_and_the_room_it_made_is_said(guard):
    rc, host, said = guard(_Host(LOW, ROOMY))
    assert rc == 0
    assert _prunes(host) == [("image", "prune", "-f"), ("builder", "prune", "-f")]
    assert "8% free" in said and "now has 60% free" in said


def test_a_roomy_disk_is_left_alone_and_said(guard):
    rc, host, said = guard(_Host(ROOMY))
    assert (rc, host.docker_calls) == (0, [])
    assert "60% free, nothing to prune" in said


def test_the_products_own_variables_move_the_bar_and_switch_it_off(guard):
    assert _prunes(guard(_Host(ROOMY, ROOMY), SHOP_DISK_MIN_FREE_PCT="70")[1])
    rc, host, said = guard(_Host(), SHOP_DISK_GUARD="0")
    assert (rc, host.docker_calls) == (0, [])
    assert "SHOP_DISK_GUARD=0" in said


@pytest.mark.parametrize("name, value", [("SHOP_DISK_GUARD", "off"), ("SHOP_DISK_MIN_FREE_PCT", "15%"),
                                         ("SHOP_DISK_MIN_FREE_PCT", "150"), ("SHOP_DISK_MIN_FREE_PCT", "-1")])
def test_a_setting_nobody_can_read_is_red_and_named(guard, name, value):
    rc, host, said = guard(_Host(), **{name: value})
    assert (rc, host.docker_calls) == (1, [])
    assert name in said and value in said


def test_an_unmeasured_disk_is_not_a_healthy_one(guard):
    rc, host, said = guard(_Host("refused"))
    assert (rc, host.docker_calls) == (0, [])
    assert "could not measure" in said and "no such directory" in said


def test_a_prune_docker_refused_is_said_and_so_is_a_disk_that_stays_low(guard):
    rc, _, said = guard(_Host(LOW, LOW, refuse=("image", "builder")))
    assert rc == 0
    assert "did not prune the dangling images" in said and "did not prune the build cache" in said
    assert "already running" in said and "still low: 8% free" in said


def test_without_docker_it_says_there_is_nothing_to_prune(guard, monkeypatch, capsys):
    guard(_Host(ROOMY))
    monkeypatch.setattr(dockerdisk.shutil, "which", lambda _: None)
    assert dockerdisk.guard() == 0
    assert "no `docker` on PATH" in "".join(capsys.readouterr())


def test_the_nexus_volume_is_named_only_while_the_disk_stays_low(guard):
    assert "shop-nexus-data" in guard(_Host(LOW, LOW), {"nexus": NEXUS})[2]
    assert "shop-nexus-data" not in guard(_Host(LOW, ROOMY), {"nexus": NEXUS})[2]
    assert "shop-nexus-data" not in guard(_Host(LOW, LOW, volume=""), {"nexus": NEXUS})[2]
    assert "shop-nexus-data" not in guard(_Host(LOW, LOW))[2]


def test_docker_that_does_not_list_its_volumes_is_not_a_missing_volume(guard):
    assert "did not list its volumes" in guard(_Host(LOW, LOW, refuse=("volume",)), {"nexus": NEXUS})[2]


def test_a_nexus_section_it_cannot_read_is_red_before_anything_is_pruned(guard):
    rc, host, said = guard(_Host(), {"nexus": {"container": "x"}})
    assert (rc, host.docker_calls) == (1, [])
    assert "nexus" in said
