"""WHICH VERSION A DEPLOYMENT IS DEPLOYING (si#235).

Thirty-two deploy commands across five products, and not one of them could say. The version that went up
was whatever `IMAGE_VERSION` happened to be, or whatever the tree happened to say - a side effect
standing in for a statement, which is the shape si#223 had just decided against for the runner.

THREE VALUES, THREE MEANINGS, and that is the decided vocabulary rather than a convenience:

    1.4.0     this exact published version   -> a lookup, verified before anything runs
    latest    the newest published version   -> a lookup, verified by existing
    local     the current code base          -> a build, and no registry is touched at all

One value that silently meant two of those - `latest` quietly becoming a build when nothing is published
- would be this repository's recurring defect. Three values for three meanings is the widening CLAUDE.md
prescribes for it, so the tests below pin the SEPARATION as hard as they pin each answer.

THE SECTION POINTS, IT DOES NOT RESTATE. `artifacts:` already carries a registry and a repository (and
since si#344 B2 an image is an entry of it, of `kind: image`), so a `deploy:` section naming those again
would be a second source for one fact. It names an
entry in a section that exists, and everything about WHERE comes from there.

AND THE ENTRY IT POINTS AT MAY NOT CARRY IT, which is measured rather than imagined. Over the five
reachable manifests that declare such a section: `registry` and `repository` are in three of them,
biz-cockpit's images carry both beside a `name`, and netctl's are bare strings rather than mappings at
all. So the reader refuses by name in each shape that lacks them (a bare string, an entry with no registry
or no repository) instead of raising a KeyError two frames down.

AAA throughout.
"""
from __future__ import annotations

import pytest

from simplon.manifest import context, deployment
from simplon.manifest.context import ProductContext


def _product(tmp_path, monkeypatch, manifest: str) -> None:
    """Register a product whose manifest is `manifest`."""
    path = tmp_path / "demo.yaml"
    path.write_text(manifest, encoding="utf-8")
    monkeypatch.setattr(context, "_current", ProductContext("demo", tmp_path, path))


_GOOD = """
words: 2
artifacts:
  app:
    kind: image
    registry: ghcr.io/acme
    repository: demo-app
    dockerfile: Dockerfile
deploy:
  kind: server
  source: { artifacts: app }
"""


# --- the section, and the four shapes it refuses ------------------------------------------------------


def test_the_source_is_read_off_the_section_it_points_at(tmp_path, monkeypatch):
    # Arrange
    _product(tmp_path, monkeypatch, _GOOD)
    # Act
    source = deployment.declared()
    # Assert: nothing about WHERE was restated in the deploy section
    assert source.section == "artifacts" and source.name == "app"
    assert source.registry == "ghcr.io/acme" and source.repository == "demo-app"


def test_a_manifest_with_no_deploy_section_says_what_it_needs(tmp_path, monkeypatch):
    # Arrange
    _product(tmp_path, monkeypatch, "words: 2\nartifacts:\n  app: { kind: image, registry: r, repository: d }\n")
    # Act / Assert
    with pytest.raises(ValueError, match=r"`deploy:`"):
        deployment.declared()


def test_a_deploy_section_with_no_source_says_so(tmp_path, monkeypatch):
    # Arrange
    _product(tmp_path, monkeypatch, "words: 2\ndeploy:\n  kind: server\n  default: latest\n")
    # Act / Assert
    with pytest.raises(ValueError, match=r"source:"):
        deployment.declared()


def test_a_source_naming_artifacts_where_the_manifest_declares_none_says_so(tmp_path, monkeypatch):
    # Arrange
    _product(tmp_path, monkeypatch, "words: 2\ndeploy:\n  kind: server\n  source: { artifacts: app }\n")
    # Act / Assert
    with pytest.raises(ValueError, match=r"names `artifacts:`, which this manifest does not declare as a section"):
        deployment.declared()


def test_a_source_naming_the_folded_images_section_is_told_the_one_key_it_takes(tmp_path, monkeypatch):
    # Arrange: the old spelling, read raw (the loader's cut refuses it by name earlier - Task 7)
    _product(tmp_path, monkeypatch,
             "words: 2\nartifacts:\n  app: { kind: image, registry: r, repository: d }\n"
             "deploy:\n  kind: server\n  source: { images: app }\n")
    # Act / Assert
    with pytest.raises(ValueError) as caught:
        deployment.declared()
    assert str(caught.value) == ("demo.yaml's `deploy: source:` names images; it takes exactly one key, "
                                 "`artifacts: <name>`")


def test_a_source_naming_an_entry_the_section_does_not_carry_lists_the_entries(tmp_path, monkeypatch):
    # Arrange
    _product(tmp_path, monkeypatch,
             "words: 2\nartifacts:\n  app: { kind: image, registry: r, repository: d }\n  sidecar: { kind: image }\n"
             "deploy:\n  kind: server\n  source: { artifacts: web }\n")
    # Act / Assert
    with pytest.raises(ValueError, match=r"web.*app, sidecar"):
        deployment.declared()


def test_an_entry_that_is_not_a_mapping_is_refused_by_name(tmp_path, monkeypatch):
    """netctl's shape before si#344 B2, measured: its `images:` entries were bare strings like
    `netctl:local`. The loader refuses that shape now; read raw, this reader still says why."""
    # Arrange
    _product(tmp_path, monkeypatch,
             "words: 2\nartifacts:\n  web: netctl:local\ndeploy:\n  kind: server\n  source: { artifacts: web }\n")
    # Act / Assert
    with pytest.raises(ValueError, match=r"artifacts: web"):
        deployment.declared()


def test_an_entry_without_a_registry_names_what_it_does_carry(tmp_path, monkeypatch):
    """An entry shaped like biz-cockpit's but WITHOUT its `registry:` and `repository:` (which the real ones do
    carry, measured): `context`, `dockerfile` and `name` - and no registry."""
    # Arrange
    _product(tmp_path, monkeypatch,
             "words: 2\nartifacts:\n  backend: { kind: image, context: ., dockerfile: Dockerfile, name: bc-backend }\n"
             "deploy:\n  kind: server\n  source: { artifacts: backend }\n")
    # Act / Assert: the keys it has are in the message, so the reader can see what to add
    with pytest.raises(ValueError, match=r"registry.*context, dockerfile, kind, name"):
        deployment.declared()


def _never(*_):
    """A registry question this test's selector must not ask."""
    pytest.fail("the registry was asked")


# --- the three values ---------------------------------------------------------------------------------


def test_local_touches_no_registry_at_all(tmp_path, monkeypatch):
    """The separation, and the half that is easy to lose: `local` is a BUILD, so there is nothing to look
    up and nothing that can fail because a registry is unreachable."""
    # Arrange
    _product(tmp_path, monkeypatch, _GOOD)
    # Act
    version = deployment.resolve("local", deployment.declared(),
                                 newest=lambda source: pytest.fail("latest was resolved"),
                                 serves=lambda source, tag: pytest.fail("the registry was asked"))
    # Assert
    assert version.builds is True and version.tag == "" and version.selector == "local"


def test_latest_is_the_newest_published_tag(tmp_path, monkeypatch):
    # Arrange
    _product(tmp_path, monkeypatch, _GOOD)
    # Act
    version = deployment.resolve("latest", deployment.declared(), newest=lambda source: "1.4.0", serves=_never)
    # Assert: resolved to a concrete tag, and it is NOT a build
    assert version.tag == "1.4.0" and version.builds is False
    assert version.selector == "latest"


def test_a_named_version_the_registry_serves_resolves_to_itself(tmp_path, monkeypatch):
    # Arrange
    _product(tmp_path, monkeypatch, _GOOD)
    # Act
    version = deployment.resolve("1.4.0", deployment.declared(), newest=_never,
                                 serves=lambda source, tag: True)
    # Assert
    assert version.tag == "1.4.0" and version.builds is False


def test_a_named_version_the_registry_does_not_serve_is_refused_before_anything_runs(tmp_path,
                                                                                     monkeypatch):
    """The decided refusal. Without it the deployment dies somewhere in the middle with the underlying
    tool's error, which names neither the version nor the registry it was looked for in."""
    # Arrange
    _product(tmp_path, monkeypatch, _GOOD)
    # Act / Assert: the message carries both halves a reader needs to act - which version, and which
    # registry it was looked for in. Asserted independently, because the order they read best in is the
    # message's business and not this test's.
    with pytest.raises(ValueError) as refusal:
        deployment.resolve("9.9.9", deployment.declared(), newest=_never,
                           serves=lambda source, tag: False)
    assert "9.9.9" in str(refusal.value)
    assert "ghcr.io/acme/demo-app" in str(refusal.value)


def test_asking_for_nothing_is_refused_rather_than_defaulted(tmp_path, monkeypatch):
    """An empty selector must not quietly become `latest`: "whatever is newest" is a choice somebody has
    to make, and a deployment that picked it silently is the side effect this ticket removes."""
    # Arrange
    _product(tmp_path, monkeypatch, _GOOD)
    # Act / Assert
    with pytest.raises(ValueError, match=r"latest.*local"):
        deployment.resolve("", deployment.declared(), newest=_never, serves=_never)


# --- the client-or-server axis (si#235) ---------------------------------------------------------------


_CLIENT = """
words: 2
artifacts:
  bundle: { registry: ghcr.io/acme, repository: demo-bundle }
deploy:
  kind: client
  into: ~/demo
  source: { artifacts: bundle }
"""


def test_a_client_application_carries_the_directory_it_lands_in(tmp_path, monkeypatch):
    # Arrange
    _product(tmp_path, monkeypatch, _CLIENT)
    # Act
    source = deployment.declared()
    # Assert
    assert source.application == deployment.CLIENT and source.into == "~/demo"


def test_a_kind_that_is_neither_says_which_two_there_are(tmp_path, monkeypatch):
    # Arrange
    _product(tmp_path, monkeypatch, _GOOD.replace("kind: server", "kind: fleet"))
    # Act / Assert
    with pytest.raises(ValueError, match=r"client or server"):
        deployment.declared()


def test_a_missing_kind_is_refused_rather_than_assumed(tmp_path, monkeypatch):
    """Neither side is the safe default: assuming `server` would try to reach a backend a client product
    does not have, and assuming `client` would install a server's artefact onto the operator's own
    machine."""
    # Arrange
    _product(tmp_path, monkeypatch, _GOOD.replace("  kind: server\n", ""))
    # Act / Assert
    with pytest.raises(ValueError, match=r"kind: \(nothing\)"):
        deployment.declared()


def test_a_client_without_a_directory_is_refused(tmp_path, monkeypatch):
    # Arrange
    _product(tmp_path, monkeypatch, _CLIENT.replace("  into: ~/demo\n", ""))
    # Act / Assert
    with pytest.raises(ValueError, match=r"nowhere to install it"):
        deployment.declared()


def test_a_server_that_names_a_directory_is_refused_because_it_would_do_nothing(tmp_path, monkeypatch):
    """The house rule `keep_awake` on a leaf already follows: a key that does nothing where it is written
    is worse than no key, because it reads as a promise."""
    # Arrange
    _product(tmp_path, monkeypatch, _GOOD.replace("  source:", "  into: /opt/demo\n  source:"))
    # Act / Assert
    with pytest.raises(ValueError, match=r"would do nothing where it is written"):
        deployment.declared()


@pytest.mark.parametrize("asked, published, taken", [
    ("v1.4.0", "v1.4.0", "v1.4.0"), ("v1.4.0", "1.4.0", "1.4.0"), ("1.4.0", "v1.4.0", "v1.4.0")])
def test_a_release_version_is_found_with_or_without_its_v(asked, published, taken):
    """si#1495: a run on the tag `v1.4.0` names the version so, and the image may be tagged `1.4.0`."""
    source = deployment.Source(section="artifacts", name="app", registry="ghcr.io/me", repository="app")
    found = deployment.resolve(asked, source, newest=lambda _: "", serves=lambda _, tag: tag == published)
    assert (found.selector, found.tag) == (asked, taken)


@pytest.mark.parametrize("asked", ["v1.4.0", "sha-1a2b3c4"])
def test_a_version_the_registry_has_in_no_spelling_is_refused(asked):
    source = deployment.Source(section="artifacts", name="app", registry="ghcr.io/me", repository="app")
    tried = []
    with pytest.raises(context.TaskRefused, match=f"does not serve '{asked}'"):
        deployment.resolve(asked, source, newest=lambda _: "", serves=lambda _, tag: tried.append(tag))
    assert tried == (["v1.4.0", "1.4.0"] if asked == "v1.4.0" else [asked])
