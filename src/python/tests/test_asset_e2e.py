"""`release:asset` against a REAL throwaway draft release (si#685).

OPT-IN, and NOT RUN IN CI: this writes to a real repository. It is skipped unless
`SIMPLON_E2E_GITHUB_REPO=marcozwyssig/simplon` is set and a GitHub token is available - the same switch, the
same repository check and the same teardown as `test_githubattach_e2e.py` (si#553), whose helpers it uses.

Only DRAFT releases tagged `v0.0.0-si685-<uuid8>` are made, by `release:github-draft` as in a real release, and
never a tag: `release:asset` finds the draft and attaches to it, so it creates nothing. The fixture deletes the
draft by id and asserts that no release and no remote tag remain.

    SIMPLON_E2E_GITHUB_REPO=marcozwyssig/simplon src/python/orchestrator/.venv/bin/python -m pytest \\
        tests/test_asset_e2e.py -q

What the stand-in of `test_tasks_asset.py` cannot say and this does: that GitHub's own asset listing carries
the size and the `sha256:` digest the read-back compares.
"""
from __future__ import annotations

import hashlib
import os
import subprocess
import uuid
from pathlib import Path

import pytest
from github.Repository import Repository

from simplon.adapters import github
from simplon.manifest import bound, context
from simplon.tasks import asset, gitops, githubrelease
from test_githubattach_e2e import REPO, _listed, _teardown, _token

pytestmark = pytest.mark.skipif(
    os.environ.get("SIMPLON_E2E_GITHUB_REPO") != REPO or not _token(),
    reason=f"opt-in: writes to the real repository {REPO}; set SIMPLON_E2E_GITHUB_REPO={REPO} and a token")

MANIFEST = """product: sample
words: 2
artifacts:
  notes: { kind: release-notes, path: build/release/notes.md }
assets:
  binary:
    source: "build/native/sample{exe}"
    asset_name: "si685-{tag}-{os}-{arch}{exe}"
    draft: true
"""
BIN = b"si685 e2e binary\n"


@pytest.fixture
def real(tmp_path, monkeypatch):
    root = tmp_path
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    (root / "sample.yaml").write_text(MANIFEST, encoding="utf-8")
    (root / "build" / "release").mkdir(parents=True)
    (root / "build" / "release" / "notes.md").write_text("## si685 e2e\n\nthrowaway draft\n", encoding="utf-8")
    (root / "build" / "native").mkdir(parents=True)
    monkeypatch.setattr(context, "_current", context.ProductContext("sample", root, root / "sample.yaml"))
    gitops.configure(root)
    monkeypatch.setenv("GITHUB_REPOSITORY", REPO)
    monkeypatch.setenv("GITHUB_API_URL", "https://api.github.com")
    monkeypatch.setenv("GITHUB_TOKEN", _token())
    head = subprocess.run(["git", "ls-remote", "origin", "refs/heads/main"], check=True, capture_output=True,
                          text=True, cwd=Path(__file__).resolve().parent).stdout.split()[0]
    monkeypatch.setattr(gitops, "head_commit", lambda: head)
    tag = f"v0.0.0-si685-{uuid.uuid4().hex[:8]}"
    repo = github.repository()
    created: list[int] = []
    make = Repository.create_git_release

    def remembered(self, *args, **kwargs):
        made = make(self, *args, **kwargs)
        created.append(made.id)
        return made

    monkeypatch.setattr(Repository, "create_git_release", remembered)
    try:
        assert bound.within({}, lambda: githubrelease.draft("notes", tag)) == 0
        assert _listed(repo, tag, present=True), f"the draft {tag} never appeared in the release listing"
        yield root, tag, repo, created
    finally:
        _teardown(repo, tag, created)


def _binary(root: Path) -> str:
    """The binary under the name this host gives it, and the asset name it goes by."""
    os_name, arch = asset._host() or ("", "")
    exe = ".exe" if os_name == "windows" else ""
    (root / "build" / "native" / f"sample{exe}").write_bytes(BIN)
    return f"si685-{{tag}}-{os_name}-{arch}{exe}"


def test_a_binary_and_its_sha256_land_on_a_real_draft_and_read_back(real):
    root, tag, repo, created = real
    name = _binary(root).replace("{tag}", tag)

    assert asset.publish(name="binary", tag=tag) == 0

    (release,) = _listed(repo, tag, present=True)
    held = {a.name: a for a in github.assets(release)}
    assert release.draft and len(created) == 1, "release:asset made a release of its own"
    assert sorted(held) == [name, name + ".sha256"]
    assert held[name].digest == "sha256:" + hashlib.sha256(BIN).hexdigest()
    assert held[name + ".sha256"].digest == "sha256:" + hashlib.sha256(
        f"{hashlib.sha256(BIN).hexdigest()}  {name}\n".encode()).hexdigest()


def test_a_rerun_replaces_its_own_assets_and_leaves_another_cells(real, tmp_path_factory):
    root, tag, repo, _ = real
    _binary(root)
    assert asset.publish(name="binary", tag=tag) == 0
    (release,) = _listed(repo, tag, present=True)
    other = tmp_path_factory.mktemp("other") / "other"
    other.write_bytes(b"another cell's binary\n")
    github.upload(release, other, "si685-other-cell")

    assert asset.publish(name="binary", tag=tag) == 0

    held = {a.name for a in github.assets(release)}
    assert len(held) == 3 and "si685-other-cell" in held
