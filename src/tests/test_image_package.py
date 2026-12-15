"""si#1127: after the push `release:image` asks GitHub which repository the ghcr.io package is linked to, and
holds its visibility only where the entry declares one (Marco, 2026-12-14).

What it measured: cleon-firn's first push through `release image` said `OK published`, and the package was linked
to no repository and private by nobody's check. The image carried the label naming cleon-firn; a base image's
inherited label (firn's names marcozwyssig/firn) would have claimed another repository's access.

Three outcomes for every question, never two: linked here / linked elsewhere or to nothing this token sees /
could not be asked. The third is red, because "pushed" is not "pushed where the right people can pull it".
"""
from __future__ import annotations

import pytest

from simplon.adapters import github
from simplon.manifest import context
from simplon.manifest.context import ProductContext
from simplon.tasks import image

_URL = "https://github.com/users/owner/packages/container/package/demo-app"


def _cfg(**extra) -> image.Image:
    fields = {"registry": "ghcr.io/owner", "repository": "demo-app", "dockerfile": "Dockerfile", "context": ".",
              **extra}
    return image.Image(**fields)


@pytest.fixture
def asked(monkeypatch):
    """GitHub, stubbed at the adapter: `answer` is what the packages API says (a Package or an Unanswered), and
    every question is recorded. The repository this run belongs to is `owner/demo`."""
    state: dict = {"answer": github.Package("private", "owner/demo", _URL), "asked": []}
    monkeypatch.setattr(github, "where", lambda origin="": ("owner/demo", "https://api.github.com"))
    monkeypatch.setattr(image.gitops, "origin_url", lambda: "")

    def package(owner, name, api):
        state["asked"].append((owner, name, api))
        if isinstance(state["answer"], Exception):
            raise state["answer"]
        return state["answer"]

    monkeypatch.setattr(github, "container_package", package)
    return state


def test_a_package_linked_to_this_repository_holds_and_its_visibility_is_reported_not_judged(asked, capsys):
    # act
    rc = image._package_holds(_cfg(), "ghcr.io/owner/demo-app:1.0")

    # assert
    assert rc == 0
    assert asked["asked"] == [("owner", "demo-app", "https://api.github.com")]
    out = capsys.readouterr().out
    assert "linked to owner/demo" in out
    assert "private" in out and "not judged" in out


def test_a_private_package_whose_link_github_does_not_name_is_not_judged_and_says_so(asked, capsys):
    """si#1127 follow-up: firn's v0.27.0 release (run 49426352391) was refused although its private package is
    linked to marcozwyssig/firn: for a private package GitHub's answer to the run's own GITHUB_TOKEN names no
    repository. "No repository named" is then unknown, not "linked to nothing": said loudly, and not red."""
    # arrange
    asked["answer"] = github.Package("private", None, _URL)

    # act
    rc = image._package_holds(_cfg(), "ghcr.io/owner/demo-app:1.0")

    # assert
    assert rc == 0
    captured = capsys.readouterr()
    said = captured.out + captured.err
    assert "NOT judged" in said and "private" in said
    assert _URL in said and "owner/demo" in said
    assert "linked to owner/demo" not in said, "an unknown link must not be reported as held"


def test_a_private_package_whose_link_is_not_named_still_holds_a_declared_visibility(asked, capsys):
    # arrange
    asked["answer"] = github.Package("private", None, _URL)

    # act
    rc = image._package_holds(_cfg(visibility="public"), "ghcr.io/owner/demo-app:1.0")

    # assert
    assert rc == 1
    assert "`visibility: public`" in capsys.readouterr().err


def test_a_public_package_linked_to_no_repository_is_red_and_names_both_fixes(asked, capsys):
    # arrange: a public package's answer names its repository (simplon's, measured 2026-12-14), so none is none
    asked["answer"] = github.Package("public", None, _URL)

    # act
    rc = image._package_holds(_cfg(), "ghcr.io/owner/demo-app:1.0")

    # assert
    assert rc == 1
    err = capsys.readouterr().err
    assert "is published, but" in err and "owner/demo" in err
    assert _URL in err
    assert "LABEL org.opencontainers.image.source=https://github.com/owner/demo" in err
    assert "--label org.opencontainers.image.source=https://github.com/owner/demo" in err


def test_a_package_linked_to_another_repository_is_red_and_names_it(asked, capsys):
    # arrange: the inherited label - an image built FROM firn's that never set its own
    asked["answer"] = github.Package("private", "owner/firn", _URL)

    # act
    rc = image._package_holds(_cfg(), "ghcr.io/owner/demo-app:1.0")

    # assert
    assert rc == 1
    err = capsys.readouterr().err
    assert "linked to owner/firn, not owner/demo" in err
    assert "inherited from a base image" in err


def test_the_repository_name_is_compared_as_github_compares_it(asked):
    # arrange: GitHub's names are case-insensitive; `Owner/Demo` is this repository
    asked["answer"] = github.Package("private", "Owner/Demo", _URL)

    # act / assert
    assert image._package_holds(_cfg(), "ghcr.io/owner/demo-app:1.0") == 0


def test_a_package_github_could_not_answer_for_is_red_never_fine(asked, capsys):
    # arrange: a token without read:packages, or a package that does not grant this repository access
    asked["answer"] = github.Unanswered("https://api.github.com answers 404 for the container package")

    # act
    rc = image._package_holds(_cfg(), "ghcr.io/owner/demo-app:1.0")

    # assert
    assert rc == 1
    err = capsys.readouterr().err
    assert "is published, but" in err and "could not be read" in err and "answers 404" in err


def test_a_repository_that_cannot_be_named_is_red(asked, monkeypatch, capsys):
    # arrange: no GITHUB_REPOSITORY and an origin that is not github.com - there is nothing to compare with
    def nowhere(origin=""):
        raise github.Unanswered("no GitHub repository to ask")
    monkeypatch.setattr(github, "where", nowhere)

    # act
    rc = image._package_holds(_cfg(), "ghcr.io/owner/demo-app:1.0")

    # assert
    assert rc == 1 and asked["asked"] == []
    assert "no GitHub repository to ask" in capsys.readouterr().err


@pytest.mark.parametrize("declared, actual, rc", [
    ("private", "private", 0), ("public", "public", 0), ("private", "public", 1), ("public", "private", 1)])
def test_a_declared_visibility_is_held(asked, capsys, declared, actual, rc):
    # arrange
    asked["answer"] = github.Package(actual, "owner/demo", _URL)

    # act / assert
    assert image._package_holds(_cfg(visibility=declared), "ghcr.io/owner/demo-app:1.0") == rc
    said = capsys.readouterr()
    if rc:
        assert f"is {actual}, and the entry declares `visibility: {declared}`" in said.err and _URL in said.err
    else:
        assert "as declared" in said.out and "not judged" not in said.out


def test_a_registry_that_is_not_ghcr_has_no_package_to_ask_about_and_says_so(asked, capsys):
    # act
    rc = image._package_holds(_cfg(registry="registry.example.com/team"), "registry.example.com/team/demo-app:1")

    # assert: nothing to do is said as nothing to do, and GitHub was not asked
    assert rc == 0 and asked["asked"] == []
    assert "not ghcr.io" in capsys.readouterr().out


def test_a_package_under_a_bare_ghcr_registry_is_asked_by_its_owner_and_name(asked):
    # arrange: biz-cockpit's shape - `registry: ghcr.io`, `repository: owner/name`
    cfg = _cfg(registry="ghcr.io", repository="owner/biz-backend")

    # act
    image._package_holds(cfg, "ghcr.io/owner/biz-backend:1")

    # assert
    assert asked["asked"] == [("owner", "biz-backend", "https://api.github.com")]


# --- the declaration -------------------------------------------------------------------------------------

def _declared(**extra):
    body = {"kind": "image", "registry": "ghcr.io/owner", "repository": "demo-app", "dockerfile": "Dockerfile",
            "context": ".", **extra}
    return image.declared({"artifacts": {"app": body}}, "app")


@pytest.fixture(autouse=True)
def _product(tmp_path, monkeypatch):
    monkeypatch.setattr(context, "_current", ProductContext("demo", tmp_path, tmp_path / "demo.yaml"))


def test_a_declared_visibility_is_carried():
    assert _declared(visibility="public").visibility == "public"
    assert _declared().visibility == ""


def test_a_visibility_github_has_no_name_for_is_refused_at_the_declaration():
    with pytest.raises(ValueError, match="`visibility: internal` is not private or public"):
        _declared(visibility="internal")


def test_a_visibility_on_a_registry_that_is_not_ghcr_is_refused_at_the_declaration():
    # a check nothing could make would be a declaration silently unheld
    with pytest.raises(ValueError, match="held only on ghcr.io"):
        _declared(visibility="private", registry="registry.example.com/team")
