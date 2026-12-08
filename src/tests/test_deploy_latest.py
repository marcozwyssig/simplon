"""si#878: what `deploy up --version latest` resolves to (decided by Marco 2026-12-07, option C).

Measured before: `latest` took the LAST tag `oras repo tags` listed. On agile-cockpit (27 tags: `latest`
and 26 `sha-*`) that was `sha-7c27e79`, while its CI maintains a real registry tag `latest`; on firn it
happened to be `v0.21.0`, by list order and not by version.

The decided rule, in order:
  1. the registry's own `latest` tag, when it exists;
  2. otherwise the newest release-shaped tag (`release.VERSION`, optional `v`), by semver, not list order;
  3. otherwise a refusal that names both absences.

AAA; the name states the behaviour under test.
"""
from __future__ import annotations

import pytest

from simplon.manifest import context, deployment
from simplon.tasks import deploy

_SOURCE = deployment.Source(section="artifacts", name="app", registry="ghcr.io/acme", repository="demo-app",
                            application="server", into="")


def _listing(monkeypatch, published: list[str]) -> None:
    """The registry lists `published`, in that order, for the source's repository and no other."""
    def tags(registry: str, repository: str) -> list[str]:
        assert (registry, repository) == ("ghcr.io/acme", "demo-app")
        return list(published)
    monkeypatch.setattr(deploy.githubpackages, "tags", tags)


def test_the_registrys_own_latest_tag_is_taken_when_it_exists(monkeypatch):
    # arrange: agile-cockpit's shape, `latest` first and sha tags after it
    _listing(monkeypatch, ["latest", "sha-1a2b3c4", "sha-7c27e79"])
    # act / assert
    assert deploy._newest(_SOURCE) == "latest"


def test_the_registrys_latest_wins_over_a_newer_release_tag(monkeypatch):
    # arrange: a release tag listed after `latest`, and higher than anything `latest` could be
    _listing(monkeypatch, ["v0.1.0", "latest", "v9.0.0"])
    # act / assert
    assert deploy._newest(_SOURCE) == "latest"


def test_without_a_latest_tag_the_highest_release_version_is_taken_not_the_last_listed(monkeypatch):
    # arrange: firn's shape (a bare sha first), with the highest version NOT last in the list, a
    # double-digit minor that a string comparison would get wrong, a bare `1.2.3` beside the `v` ones, and an
    # rc tag that would be highest if pre-releases counted
    _listing(monkeypatch, ["5476a88", "v0.10.0", "v0.9.0", "0.2.0", "sha-7c27e79", "v1.0.0-rc1"])
    # act / assert
    assert deploy._newest(_SOURCE) == "v0.10.0"


def test_a_bare_release_version_counts_as_release_shaped(monkeypatch):
    # arrange
    _listing(monkeypatch, ["sha-7c27e79", "1.4.0", "v1.3.9"])
    # act / assert
    assert deploy._newest(_SOURCE) == "1.4.0"


def test_neither_a_latest_tag_nor_a_release_version_is_refused_naming_both(monkeypatch):
    # arrange: tags that are neither, including spellings `release.VERSION` refuses
    _listing(monkeypatch, ["sha-7c27e79", "5476a88", "v01.2.3", "1.2", "vv1.2.3"])
    # act
    with pytest.raises(context.TaskRefused) as refusal:
        deploy._newest(_SOURCE)
    # assert: both absences, which registry, and the ways out
    said = str(refusal.value)
    assert "ghcr.io/acme/demo-app" in said
    assert "no `latest` tag" in said and "no release version" in said
    assert "5 tags" in said and "local" in said


def test_an_empty_package_is_refused_the_same_way_and_says_it_lists_nothing(monkeypatch):
    # arrange
    _listing(monkeypatch, [])
    # act
    with pytest.raises(context.TaskRefused) as refusal:
        deploy._newest(_SOURCE)
    # assert
    assert "no `latest` tag" in str(refusal.value) and "lists no tags at all" in str(refusal.value)


def test_a_registry_that_cannot_be_asked_is_a_failure_not_a_refusal_that_nothing_exists(monkeypatch):
    # arrange: `oras repo tags` fails (measured 2026-12-07: anonymous access to a ghcr package exits 1,
    # "denied: requested access to the resource is denied"), which `tags` raises as a PackageError
    def tags(registry: str, repository: str) -> list[str]:
        raise deploy.githubpackages.PackageError("could not list tags of demo-app: denied")
    monkeypatch.setattr(deploy.githubpackages, "tags", tags)
    # act / assert: "could not ask" must not become "refused: none exist", nor a pick
    with pytest.raises(deploy.githubpackages.PackageError):
        deploy._newest(_SOURCE)
