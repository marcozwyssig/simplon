"""The `nexus:` block of a carrier (si#1393): what it says, what it refuses, and which variables it makes a command read.

AAA throughout.
"""
from __future__ import annotations

import pytest

from simplon.model import carrierspec
from simplon.tasks import carrier

_BLOCK = {"host": "packages.example.org", "port": 8081, "keep_days": 30, "password_from": "PACKAGES"}
_PROXY = {"certificates": {"dns_provider": "cloudflare", "dns_variables": ["CF_DNS_API_TOKEN"]}}


def _declared(nexus: object, **more: object) -> carrierspec.Carrier:
    spec = {"portainer": {"url_from": "HAUS"}, "proxy": _PROXY, "nexus": nexus, **more}
    return carrierspec.declared({"carriers": {"haus": spec}})["haus"]


def test_a_carrier_with_the_block_has_the_kernels_repositories_and_the_added_one() -> None:
    # act
    nexus = _declared({**_BLOCK, "repositories": [
        {"name": "files-example", "format": "raw", "upstream": "https://example.org/"}]}).nexus

    # assert
    assert nexus is not None
    assert (nexus.port, nexus.keep_days, nexus.password_from) == (8081, 30, "PACKAGES")
    assert nexus.host == "packages.example.org"
    assert nexus.repositories == (*carrierspec.NEXUS_REPOSITORIES,
                                  carrierspec.NexusRepository("files-example", "raw", "https://example.org/"))


def test_a_carrier_without_the_block_has_none() -> None:
    # act
    spec = carrierspec.declared({"carriers": {"haus": {"portainer": {"url_from": "HAUS"}}}})

    # assert
    assert spec["haus"].nexus is None


@pytest.mark.parametrize(("changed", "said"), [
    ({"host": None}, "declares no `host:`"),
    ({"host": "packages"}, "nobody makes a certificate"),
    ({"host": "https://packages.example.org"}, "nobody makes a certificate"),
    ({"host": "10.0.0.1"}, "nobody makes a certificate"),
    ({"host": "a`) || Host(`b.org"}, "nobody makes a certificate"),
    ({"port": None}, "declares no `port:`"),
    ({"port": 0}, "a number from 1 to 65535"),
    ({"port": "eighty"}, "a number from 1 to 65535"),
    ({"port": True}, "a number from 1 to 65535"),
    ({"keep_days": None}, "declares no `keep_days:`"),
    ({"keep_days": 0}, "a whole number of days, at least 1"),
    ({"password_from": None}, "declares no `password_from:`"),
    ({"password": "x"}, "does not take password"),
    ({"repositories": {"a": 1}}, "must be a list"),
    ({"repositories": ["npm"]}, "must be a list"),
    ({"repositories": [{"name": "a", "format": "raw"}]}, "names no `upstream:`"),
    ({"repositories": [{"name": "a", "format": "raw", "upstream": "https://a.org/", "days": 3}]}, "does not take days"),
    ({"repositories": [{"name": "a", "format": "apt", "upstream": "https://a.org/"}]}, "it takes docker, maven, npm"),
    ({"repositories": [{"name": "a b", "format": "raw", "upstream": "https://a.org/"}]}, "is no name Nexus accepts"),
    ({"repositories": [{"name": "a", "format": "raw", "upstream": "a.org"}]}, "is no http address"),
    ({"repositories": [{"name": "npm", "format": "npm", "upstream": "https://a.org/"}]}, "names npm twice"),
])
def test_a_block_that_could_not_be_set_up_is_refused(changed: dict, said: str) -> None:
    # arrange
    block = {key: value for key, value in {**_BLOCK, **changed}.items() if value is not None}

    # act / assert
    with pytest.raises(ValueError, match=said):
        _declared(block)


def test_a_server_without_a_proxy_that_gets_certificates_would_be_reached_by_nobody() -> None:
    # act / assert
    for proxy in ({"proxy": {}}, {}):
        with pytest.raises(ValueError, match="declares a `nexus:` and no `proxy: certificates:`"):
            carrierspec.declared({"carriers": {"haus": {"portainer": {"url_from": "HAUS"}, "nexus": _BLOCK, **proxy}}})


def test_a_carrier_without_a_portainer_has_nowhere_to_put_it() -> None:
    # arrange
    spec = {"proxmox": {"node": "n", "kind": "lxc"}, "nexus": _BLOCK}

    # act / assert
    with pytest.raises(ValueError, match="declares a `nexus:` and no `portainer:`"):
        carrierspec.declared({"carriers": {"haus": spec}})


def test_a_login_in_an_upstream_is_refused_without_being_repeated() -> None:
    # arrange
    entry = {"name": "a", "format": "raw", "upstream": "https://me:hunter2@a.org/"}

    # act
    with pytest.raises(ValueError, match="carries a login") as refused:
        _declared({**_BLOCK, "repositories": [entry]})

    # assert
    assert "hunter2" not in str(refused.value)


def test_deploy_carrier_reads_the_passwords_the_block_names() -> None:
    # arrange
    document = {"carriers": {"haus": {"portainer": {"url_from": "HAUS"}, "proxy": _PROXY, "nexus": _BLOCK}},
                "cd": {"default": "prod", "environments": {"prod": {"backend": "local", "carrier": "haus"}}}}

    # act / assert
    assert carrier.variable_roles(document) == {"HAUS_URL": "plain", "HAUS_TOKEN": "secret", "PACKAGES_PASSWORD": "secret",
                                                 "CF_DNS_API_TOKEN": "secret"}
