"""`support:fork-approval` (si#1465) against the stand-in of GitHub's API: four outcomes, and only two of them are green."""
from __future__ import annotations

import pytest

import githubstandin
from simplon.tasks import forkapproval, gitops

PATH = f"/repos/{githubstandin.REPO}/actions/permissions/fork-pr-contributor-approval"


@pytest.fixture
def api(monkeypatch):
    shared = githubstandin.state(repo={"full_name": githubstandin.REPO, "private": False}, fork_approval=forkapproval.WANTED)
    base, stop = githubstandin.serve(shared)
    monkeypatch.setenv("GITHUB_TOKEN", "fake-token-1465")
    monkeypatch.setenv("GITHUB_API_URL", base)
    monkeypatch.setenv("GITHUB_REPOSITORY", githubstandin.REPO)
    monkeypatch.setattr(gitops, "origin_url", lambda: "")
    try:
        yield shared
    finally:
        stop()


def _said(capsys) -> str:
    out = capsys.readouterr()
    return " ".join((out.out + out.err).split())


def _asked(api) -> list[str]:
    return [method for method, path, _ in api["requests"] if path == PATH]


def test_a_public_product_that_asks_for_every_contributor_is_green(api, capsys):
    assert forkapproval.check() == 0
    assert "before a maintainer approved it" in _said(capsys)
    assert _asked(api) == ["GET"]


def test_a_public_product_with_githubs_default_is_red_and_names_the_way_out(api, capsys):
    api["fork_approval"] = "first_time_contributors"
    assert forkapproval.check() == 1
    said = _said(capsys)
    for part in ("the setting is first_time_contributors", forkapproval.WANTED, "--force", "Settings, Actions, General"):
        assert part in said
    assert _asked(api) == ["GET"]                     # a check changes nothing


def test_a_private_product_is_told_that_it_does_not_apply(api, capsys):
    api["repo"]["private"] = True
    assert forkapproval.check(force=True) == 0
    assert "does not apply" in _said(capsys)
    assert _asked(api) == []


@pytest.mark.parametrize("status", [403, 404, 500])
def test_a_setting_that_cannot_be_read_is_not_green(api, capsys, status):
    api["fail"] = {("GET", PATH): status}
    assert forkapproval.check() == 1
    assert "NOT CHECKED" in (said := _said(capsys)) and f"HTTP {status}" in said


def test_an_answer_without_the_setting_is_not_green(api, capsys):
    api["fork_approval"] = None
    assert forkapproval.check() == 1
    assert "NOT CHECKED" in _said(capsys)


def test_force_sets_it_and_reads_it_back(api, capsys):
    api["fork_approval"] = "first_time_contributors"
    assert forkapproval.check(force=True) == 0
    assert api["fork_approval"] == forkapproval.WANTED
    assert _asked(api) == ["GET", "PUT", "GET"]


def test_force_without_the_right_to_set_it_is_red(api, capsys):
    api["fork_approval"] = "first_time_contributors"
    api["fail"] = {("PUT", PATH): 403}
    assert forkapproval.check(force=True) == 1
    assert "NOT CHECKED" in _said(capsys)
