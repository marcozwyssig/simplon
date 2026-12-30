"""si#486: `release:github-unpublished`, `-draft` and `-publish`, against a local stand-in of the API."""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import threading
from pathlib import Path

import pytest

import githubstandin
from simplon.adapters import askagain
from simplon.manifest import bound, context, results
from simplon.tasks import gitops, githubrelease

NOTES = "## v1.0.0\n\n- a merge\n"
MANIFEST = "product: sample\nwords: 2\nartifacts:\n  notes: { kind: release-notes, path: build/release/notes.md }\n"


@pytest.fixture
def product(tmp_path, monkeypatch):
    """A one-commit repository with a notes artifact, registered as the process' product."""
    root = tmp_path
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    subprocess.run(["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q",
                    "--allow-empty", "-m", "start"], check=True)
    (root / "sample.yaml").write_text(MANIFEST, encoding="utf-8")
    (root / "build" / "release").mkdir(parents=True)
    (root / "build" / "release" / "notes.md").write_text(NOTES, encoding="utf-8")
    monkeypatch.setattr(context, "_current", context.ProductContext("sample", root, root / "sample.yaml"))
    gitops.configure(root)
    return root


@pytest.fixture
def api(monkeypatch, product):
    shared = githubstandin.state()
    base, stop = githubstandin.serve(shared)
    monkeypatch.setenv("GITHUB_TOKEN", "fake-token-839")
    monkeypatch.setenv("GITHUB_API_URL", base)
    monkeypatch.setenv("GITHUB_REPOSITORY", githubstandin.REPO)
    try:
        yield shared
    finally:
        stop()


def _origin_has(monkeypatch, answer, tags=("v1.0.0",)):
    """What origin answers about the tag, and (si#1193) which tags it carries, which decide the "Latest" mark."""
    monkeypatch.setattr(gitops, "remote_tag_commit", lambda name: answer)
    monkeypatch.setattr(gitops, "remote_tags", lambda: list(tags))


def _said(capsys) -> str:
    out = capsys.readouterr()
    return out.out + out.err


def _writes(api) -> list:
    return [r for r in api["requests"] if r[0] in ("POST", "PATCH")]


# --- unpublished ---------------------------------------------------------------------------------------

def test_unpublished_is_green_for_none_and_for_a_draft(api, capsys):
    assert githubrelease.unpublished("v1.0.0") == 0
    api["releases"].append(githubstandin.release(1, "v1.0.0", draft=True))
    assert githubrelease.unpublished("v1.0.0") == 0
    assert "no published release" in _said(capsys)


def test_unpublished_refuses_a_published_release(api, capsys):
    api["releases"].append(githubstandin.release(1, "v1.0.0", draft=False))
    assert githubrelease.unpublished("v1.0.0") == 1
    said = _said(capsys)
    assert "github.example/o/n/releases/tag/v1.0.0" in said and "never overwritten" in said


def test_unpublished_is_red_when_the_api_does_not_answer(api, capsys):
    api["fail"][("GET", "/repos/o/n/releases/tags")] = 500
    assert githubrelease.unpublished("v1.0.0") == 1
    api["fail"].clear()
    api["repo"] = None
    assert githubrelease.unpublished("v1.0.0") == 1
    assert "could not tell" in _said(capsys)


# --- draft ---------------------------------------------------------------------------------------------

def test_draft_is_created_at_head_with_the_notes_as_body(api, capsys):
    assert githubrelease.draft("notes", "v1.0.0") == 0
    [(method, _, body)] = _writes(api)
    assert method == "POST"
    assert body["tag_name"] == "v1.0.0" and body["name"] == "v1.0.0" and body["body"] == NOTES
    assert body["draft"] is True and body["target_commitish"] == gitops.head_commit()
    assert "created the draft release v1.0.0" in _said(capsys)


def test_draft_reuse_replaces_the_body_and_stays_a_draft(api, capsys):
    api["releases"].append(githubstandin.release(7, "v1.0.0", draft=True, body="old"))
    assert githubrelease.draft("notes", "v1.0.0") == 0
    [(method, path, body)] = _writes(api)
    assert (method, path) == ("PATCH", "/repos/o/n/releases/7")
    assert body["draft"] is True, "a reuse without draft=True publishes the draft before the build"
    assert body["body"] == NOTES and len(api["releases"]) == 1
    assert "reused the draft release v1.0.0" in _said(capsys)


def test_draft_reuse_moves_the_target_to_this_run_commit(api):
    """si#1358: a reused draft named the commit of the run that created it, and the published release kept it."""
    api["releases"].append({**githubstandin.release(7, "v1.0.0", draft=True, body="old"), "target_commitish": "a" * 40})
    assert githubrelease.draft("notes", "v1.0.0") == 0
    [(_, _, body)] = _writes(api)
    assert body.get("target_commitish") == gitops.head_commit()
    assert api["releases"][0]["target_commitish"] == gitops.head_commit()


def test_draft_reuse_with_the_tag_already_on_origin(api, monkeypatch):
    _origin_has(monkeypatch, gitops.head_commit())
    api["releases"].append(githubstandin.release(7, "v1.0.0", draft=True, body="old"))
    assert githubrelease.draft("notes", "v1.0.0") == 0
    assert api["releases"][0]["body"] == NOTES and api["releases"][0]["draft"] is True


def test_draft_refuses_a_published_release(api, capsys):
    api["releases"].append(githubstandin.release(1, "v1.0.0", draft=False))
    assert githubrelease.draft("notes", "v1.0.0") == 1
    assert _writes(api) == []
    assert "already a published release" in _said(capsys)


def test_draft_beside_a_published_release_counts_as_published(api):
    api["releases"] += [githubstandin.release(1, "v1.0.0", draft=True),
                        githubstandin.release(2, "v1.0.0", draft=False)]
    assert githubrelease.draft("notes", "v1.0.0") == 1
    assert _writes(api) == []


def test_draft_refuses_two_drafts_and_names_both(api, capsys):
    api["releases"] += [githubstandin.release(1, "v1.0.0", draft=True),
                        githubstandin.release(2, "v1.0.0", draft=True)]
    assert githubrelease.draft("notes", "v1.0.0") == 1
    assert _writes(api) == []
    said = _said(capsys)
    assert "untagged-1" in said and "untagged-2" in said


def test_draft_refuses_missing_and_empty_notes(api, product, capsys):
    notes = product / "build" / "release" / "notes.md"
    notes.write_text("  \n", encoding="utf-8")
    assert githubrelease.draft("notes", "v1.0.0") == 1
    notes.unlink()
    assert githubrelease.draft("notes", "v1.0.0") == 1
    said = _said(capsys)
    assert "release:notes" in said
    assert "previous" not in said, "si#477 made firn's 'once the tag exists it is the previous one' false"
    assert api["requests"] == [], "the notes are read before GitHub is asked anything"


# --- publish -------------------------------------------------------------------------------------------

def test_publish_turns_the_draft_public(api, monkeypatch, capsys):
    _origin_has(monkeypatch, "a" * 40)
    api["releases"].append(githubstandin.release(7, "v1.0.0", draft=True, body=NOTES))
    assert githubrelease.publish("v1.0.0") == 0
    [(method, path, body)] = _writes(api)
    assert (method, path) == ("PATCH", "/repos/o/n/releases/7")
    assert body["draft"] is False and body["tag_name"] == "v1.0.0" and body["body"] == NOTES
    assert "published the GitHub Release v1.0.0" in _said(capsys)


def test_publish_checks_the_answer_not_the_status(api, monkeypatch, capsys):
    _origin_has(monkeypatch, "a" * 40)
    api["keep_draft"] = True
    api["releases"].append(githubstandin.release(7, "v1.0.0", draft=True))
    assert githubrelease.publish("v1.0.0") == 1
    assert "stays a draft" in _said(capsys)


def test_publish_500_leaves_the_draft_and_says_a_rerun_finishes(api, monkeypatch, capsys):
    _origin_has(monkeypatch, "a" * 40)
    api["fail"][("PATCH", "/repos/o/n/releases/")] = 500
    api["releases"].append(githubstandin.release(7, "v1.0.0", draft=True))
    assert githubrelease.publish("v1.0.0") == 1
    assert api["releases"][0]["draft"] is True
    assert "re-run" in _said(capsys)


@pytest.mark.parametrize("answer, words", [("", "default branch"), (None, "could not ask")])
def test_publish_refuses_without_the_tag_on_origin(api, monkeypatch, capsys, answer, words):
    _origin_has(monkeypatch, answer)
    api["releases"].append(githubstandin.release(7, "v1.0.0", draft=True))
    assert githubrelease.publish("v1.0.0") == 1
    assert words in _said(capsys)
    assert api["requests"] == [], "origin is asked before GitHub"


def test_publish_refuses_when_there_is_no_draft(api, monkeypatch, capsys):
    _origin_has(monkeypatch, "a" * 40)
    assert githubrelease.publish("v1.0.0") == 1
    assert "release:github-draft" in _said(capsys)


def test_publish_on_an_already_published_release_is_rc_1(api, monkeypatch, capsys):
    _origin_has(monkeypatch, "a" * 40)
    api["releases"].append(githubstandin.release(7, "v1.0.0", draft=False))
    assert githubrelease.publish("v1.0.0") == 1
    assert _writes(api) == []
    assert "nothing was changed" in _said(capsys)


# --- usage ---------------------------------------------------------------------------------------------

@pytest.mark.parametrize("tag", ["", "a..b"])
def test_an_invalid_tag_is_refused_before_any_request(api, tag):
    for call in (lambda: githubrelease.unpublished(tag), lambda: githubrelease.draft("notes", tag),
                 lambda: githubrelease.publish(tag)):
        with pytest.raises(ValueError):
            call()
    assert api["requests"] == []


def test_draft_without_an_artifact_is_refused_by_name(api):
    with pytest.raises(ValueError, match="which artifact"):
        githubrelease.draft("", "v1.0.0")
    with pytest.raises(ValueError, match="no artifact 'nope'"):
        githubrelease.draft("nope", "v1.0.0")


# --- the final review's fix pass ------------------------------------------------------------------------

def test_draft_checks_the_answer_is_still_a_draft(api, capsys):
    # arrange: GitHub answers the reuse with a release that is no longer a draft
    api["releases"].append(githubstandin.release(7, "v1.0.0", draft=True))
    api["force_public"] = True

    # act / assert: a release made public before the build is red, and said
    assert githubrelease.draft("notes", "v1.0.0") == 1
    assert "not a draft" in _said(capsys)


def test_reuse_and_publish_keep_a_prerelease_a_prerelease(api, monkeypatch):
    # arrange: a draft somebody marked as a pre-release by hand
    _origin_has(monkeypatch, "a" * 40)
    api["releases"].append({**githubstandin.release(7, "v2.0.0-rc1", draft=True), "prerelease": True})

    # act
    assert githubrelease.draft("notes", "v2.0.0-rc1") == 0
    assert githubrelease.publish("v2.0.0-rc1") == 0

    # assert: neither PATCH turned it into a full release
    patches = [body for method, _, body in api["requests"] if method == "PATCH"]
    assert len(patches) == 2 and all(body.get("prerelease") is True for body in patches)


# --- attach: every refusal before GitHub is asked (si#553) ----------------------------------------------

ATTACH_MANIFEST = """product: sample
words: 2
artifacts:
  linux: { kind: file, path: build/tool-linux, asset_name: "tool-{tag}-linux" }
  mac: { kind: file, path: build/tool-mac, asset_name: "tool-{tag}-mac" }
  proof: { kind: test-result, path: build/proof.json }
  shipped: { kind: release-assets, path: build/release/assets.json }
"""
LINUX, MAC = b"linux bytes", b"mac bytes"


def _sha(raw: bytes) -> str:
    return "sha256:" + hashlib.sha256(raw).hexdigest()


def _record(root: Path, runs: list, verdict: int = 0) -> None:
    (root / "build" / "proof.json").write_text(json.dumps({"verdict": verdict, "runs": runs}), encoding="utf-8")


def _both_tested(root: Path) -> None:
    _record(root, [{"reference": "build/tool-linux", "id": _sha(LINUX)},
                   {"reference": "build/tool-mac", "id": _sha(MAC)}])


@pytest.fixture
def built(api, product, monkeypatch):
    """Two built files, a manifest that declares them, and a green record naming both."""
    (product / "sample.yaml").write_text(ATTACH_MANIFEST, encoding="utf-8")
    monkeypatch.setattr(context, "_current", context.ProductContext("sample", product, product / "sample.yaml"))
    (product / "build").mkdir(exist_ok=True)
    (product / "build" / "tool-linux").write_bytes(LINUX)
    (product / "build" / "tool-mac").write_bytes(MAC)
    _both_tested(product)
    return product


def _attach(tag="v1.0.0", files=("linux", "mac"), evidence=("proof",), assets="shipped") -> int:
    def run() -> int:
        return results.guarded(evidence, lambda: githubrelease.attach(tag, assets))
    return bound.within({"files": files} if files is not None else {}, run)


def _refused(api, capsys, *phrases) -> None:
    said = _said(capsys)
    for phrase in phrases:
        assert phrase in said, said
    assert api["requests"] == []


def test_attach_refuses_without_a_tag(built):
    with pytest.raises(ValueError, match="which release"):
        _attach(tag="")


def test_attach_refuses_an_invalid_tag(built):
    with pytest.raises(ValueError, match="not a tag git would accept"):
        _attach(tag="a b")


@pytest.mark.parametrize("files", [None, ()])
def test_attach_refuses_bound_to_no_files(built, api, capsys, files):
    assert _attach(files=files) == 1
    _refused(api, capsys, "bound to no files", "consumes: { files: [...] }")


def test_attach_refuses_called_outside_a_command(built, api, capsys):
    assert githubrelease.attach("v1.0.0", "shipped") == 1
    _refused(api, capsys, "bound to no files")


def test_attach_refuses_an_entry_with_no_asset_name(built, api, capsys):
    (built / "sample.yaml").write_text(ATTACH_MANIFEST.replace(', asset_name: "tool-{tag}-mac"', ""),
                                       encoding="utf-8")
    assert _attach() == 1
    _refused(api, capsys, "'mac'", "no `asset_name`")


@pytest.mark.parametrize("name", [".hidden", "a/b", "tool linux", "tool\u00e4", "tool*", "tool~1", "a:b"])
def test_attach_refuses_an_asset_name_github_would_rewrite(built, api, capsys, name):
    (built / "sample.yaml").write_text(ATTACH_MANIFEST.replace("tool-{tag}-mac", name), encoding="utf-8")
    assert _attach() == 1
    _refused(api, capsys, "'mac'", "GitHub would store another name", "release-assets")


def test_attach_refuses_an_empty_asset_name_in_the_schema(built, api, capsys):
    (built / "sample.yaml").write_text(ATTACH_MANIFEST.replace("tool-{tag}-mac", ""), encoding="utf-8")
    with pytest.raises(ValueError, match="'asset_name' must be a non-empty string"):
        _attach()
    assert api["requests"] == []


def test_attach_checks_the_name_after_the_tag_is_expanded(built, api, capsys):
    # `{tag}` is only a placeholder: a tag with a character GitHub rewrites makes the expanded name wrong
    (built / "sample.yaml").write_text(ATTACH_MANIFEST.replace("tool-{tag}-mac", "{tag}"), encoding="utf-8")
    assert _attach(tag="v1.0.0#rc") == 1
    _refused(api, capsys, "'mac'", "GitHub would store another name", "v1.0.0#rc")


def test_attach_refuses_two_entries_with_the_same_expanded_name(built, api, capsys):
    (built / "sample.yaml").write_text(ATTACH_MANIFEST.replace("tool-{tag}-mac", "tool-{tag}-linux"),
                                       encoding="utf-8")
    assert _attach() == 1
    _refused(api, capsys, "tool-v1.0.0-linux", "'linux'", "'mac'")


def test_attach_refuses_a_bound_file_missing_on_disk(built, api, capsys):
    (built / "build" / "tool-mac").unlink()
    assert _attach() == 1
    _refused(api, capsys, "'mac'", "build/tool-mac", "run the command that produces it first")


def test_attach_refuses_when_no_evidence_is_bound(built, api, capsys):
    assert bound.within({"files": ("linux", "mac")}, lambda: githubrelease.attach("v1.0.0", "shipped")) == 1
    _refused(api, capsys, "no evidence bound", "`evidence`")


def test_attach_refuses_a_file_no_subject_names(built, api, capsys):
    _record(built, [{"reference": "build/tool-linux", "id": _sha(LINUX)}])
    assert _attach() == 1
    _refused(api, capsys, "build/tool-mac was never tested: the evidence ran build/tool-linux")


def test_attach_refuses_a_file_changed_after_its_test(built, api, capsys):
    (built / "build" / "tool-mac").write_bytes(b"changed")
    assert _attach() == 1
    _refused(api, capsys, f"build/tool-mac changed after it was tested: the evidence ran {_sha(MAC)}, and it is "
                           f"{_sha(b'changed')} now")


def test_attach_refuses_a_file_one_record_names_with_another_digest(built, api, capsys):
    """Two green records name the file: one with its current digest, one with the old bytes'. The current one
    does not excuse the stale one (spec goal 6)."""
    _record(built, [{"reference": "build/tool-linux", "id": _sha(LINUX)},
                    {"reference": "build/tool-linux", "id": _sha(b"old bytes")},
                    {"reference": "build/tool-mac", "id": _sha(MAC)}])
    assert _attach() == 1
    _refused(api, capsys, f"build/tool-linux changed after it was tested: the evidence ran {_sha(b'old bytes')}, "
                           f"and it is {_sha(LINUX)} now", "run test:file")


# si#938: the one tested-bytes rule (`results.untested`), its three measured rows, here through attach.
@pytest.mark.parametrize("row, runs, said", [
    ("A", None, "no evidence bound: nothing says what this release publishes was tested"),
    ("B", [{"reference": "build/tool-linux", "id": _sha(b"old bytes")},
           {"reference": "build/tool-linux", "id": _sha(LINUX)}, {"reference": "build/tool-mac", "id": _sha(MAC)}],
     f"build/tool-linux changed after it was tested: the evidence ran {_sha(b'old bytes')}"),
    ("C", [{"reference": "build/elsewhere/tool-linux", "id": _sha(LINUX)}, {"reference": "build/tool-mac", "id": _sha(MAC)}],
     "build/tool-linux was never tested: the evidence ran build/elsewhere/tool-linux, build/tool-mac"),
], ids=["A-no-evidence", "B-stale-beside-current", "C-current-bytes-under-another-reference"])
def test_attach_applies_the_one_tested_bytes_rule(built, api, capsys, row, runs, said):
    # arrange / act
    if runs is None:
        rc = bound.within({"files": ("linux", "mac")}, lambda: githubrelease.attach("v1.0.0", "shipped"))
    else:
        _record(built, runs)
        rc = _attach()

    # assert
    assert rc == 1
    _refused(api, capsys, said, "nothing was published: the evidence bound to release:github-attach")


def test_attach_says_a_missing_repository_as_a_sentence(built, api, capsys, monkeypatch):
    def nowhere(origin=""):
        raise githubrelease.github.Unanswered("no GitHub repository to ask: nothing set")
    monkeypatch.setattr(githubrelease.github, "where", nowhere)
    assert _attach("v1.2.3") == 1
    _refused(api, capsys, "nothing was attached to v1.2.3: no GitHub repository to ask")


def test_attach_refuses_a_red_record_before_reading_the_files(built, api, capsys):
    _record(built, [{"reference": "build/tool-linux", "id": _sha(LINUX)}], verdict=1)
    assert _attach() == 1
    _refused(api, capsys, "is red")


def test_attach_refuses_a_name_that_collides_with_a_sidecar(built, api, capsys):
    # the first file's sidecar `tool.sha256` would overwrite the second file, so it is refused before GitHub
    (built / "sample.yaml").write_text(ATTACH_MANIFEST.replace("tool-{tag}-linux", "tool").replace(
        "tool-{tag}-mac", "tool.sha256"), encoding="utf-8")
    assert _attach() == 1
    _refused(api, capsys, "tool.sha256", "'linux'", "'mac'", "sidecar")


# --- attach: the draft, the uploads, the read-back, the record (si#553) ----------------------------------

DRAFT = 7
LINUX_NAME, MAC_NAME = "tool-v1.2.3-linux", "tool-v1.2.3-mac"


def _draft(api, tag="v1.2.3", rid=DRAFT, *, draft=True) -> None:
    api["releases"].append(githubstandin.release(rid, tag, draft=draft))


def _on_draft(api, rid=DRAFT) -> dict[str, bytes]:
    return {a["name"]: api["asset_bytes"][a["id"]] for a in api["assets"] if a["release_id"] == rid}


def _left(api, name: str, content: bytes = b"stale", rid=DRAFT) -> int:
    aid = max([a["id"] for a in api["assets"]], default=100) + 1
    api["assets"].append({"id": aid, "release_id": rid, "name": name, "size": len(content), "state": "uploaded",
                          "content_type": "", "browser_download_url": "https://github.example/x",
                          "digest": _sha(content)})
    api["asset_bytes"][aid] = content
    return aid


def _hex(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def test_attach_uploads_each_file_and_its_sidecar(built, api, capsys):
    _draft(api)
    assert _attach("v1.2.3") == 0
    assert _on_draft(api) == {
        LINUX_NAME: LINUX, f"{LINUX_NAME}.sha256": f"{_hex(LINUX)}  {LINUX_NAME}\n".encode(),
        MAC_NAME: MAC, f"{MAC_NAME}.sha256": f"{_hex(MAC)}  {MAC_NAME}\n".encode()}
    assert "attached 2 files" in _said(capsys)


def test_attach_replaces_an_asset_an_earlier_run_left(built, api):
    _draft(api)
    _left(api, LINUX_NAME, b"from an earlier run")
    _left(api, f"{LINUX_NAME}.sha256", b"old sidecar")
    assert _attach("v1.2.3") == 0
    assert _on_draft(api)[LINUX_NAME] == LINUX
    assert _on_draft(api)[f"{LINUX_NAME}.sha256"] == f"{_hex(LINUX)}  {LINUX_NAME}\n".encode()
    assert len([a for a in api["assets"] if a["name"] == LINUX_NAME]) == 1


def test_attach_removes_and_names_assets_it_did_not_upload(built, api, capsys):
    _draft(api)
    _left(api, "stray-binary", b"nobody tested me")
    _left(api, "other-release-asset", b"elsewhere", rid=99)
    assert _attach("v1.2.3") == 0
    assert "stray-binary" not in _on_draft(api) and len(_on_draft(api)) == 4
    assert [a["name"] for a in api["assets"] if a["release_id"] == 99] == ["other-release-asset"]
    assert "deleted the asset stray-binary" in _said(capsys)


def test_attach_refuses_without_a_draft(built, api, capsys):
    assert _attach("v1.2.3") == 1
    assert "no draft release for v1.2.3 to attach to" in _said(capsys)
    assert _writes(api) == [] and api["assets"] == []


def test_attach_refuses_a_published_release_and_uploads_nothing(built, api, capsys):
    _draft(api, draft=False)
    _left(api, "kept", b"published", rid=DRAFT)
    assert _attach("v1.2.3") == 1
    assert "already a published release" in _said(capsys)
    assert _writes(api) == [] and list(_on_draft(api)) == ["kept"]
    assert [r for r in api["requests"] if r[0] == "DELETE"] == []


def test_attach_is_red_when_github_reports_another_digest(built, api, capsys):
    _draft(api)
    api["asset_digest"] = "wrong"
    assert _attach("v1.2.3") == 1
    said = _said(capsys)
    assert LINUX_NAME in said and _hex(LINUX) in said and "re-run" in said and "another digest" in said
    assert not (built / "build" / "release" / "assets.json").exists()


def test_attach_is_red_when_github_reports_no_digest(built, api, capsys):
    _draft(api)
    api["asset_digest"] = "none"
    assert _attach("v1.2.3") == 1
    said = _said(capsys)
    assert LINUX_NAME in said and "no digest" in said and "re-run" in said
    assert not (built / "build" / "release" / "assets.json").exists()


def test_attach_writes_the_release_assets_record(built, api):
    _draft(api)
    assert _attach("v1.2.3") == 0
    base = "https://github.com/o/n/releases/download/v1.2.3/"
    record = json.loads((built / "build" / "release" / "assets.json").read_text(encoding="utf-8"))
    # si#1268: the API URL of the asset as uploaded, which serves it while the release is still a draft
    ids = {a["name"]: a["id"] for a in api["assets"] if a["release_id"] == DRAFT}
    api_base = os.environ["GITHUB_API_URL"] + "/repos/o/n/releases/assets/"
    assert [a.pop("api_url") for a in record["assets"]] == [api_base + str(ids[LINUX_NAME]),
                                                            api_base + str(ids[MAC_NAME])]
    assert record == {"tag": "v1.2.3", "assets": [
        {"name": LINUX_NAME, "url_after_publish": base + LINUX_NAME, "sha256": _hex(LINUX),
         "sidecar": {"name": f"{LINUX_NAME}.sha256", "url_after_publish": base + f"{LINUX_NAME}.sha256",
                     "sha256": _hex(f"{_hex(LINUX)}  {LINUX_NAME}\n".encode())}},
        {"name": MAC_NAME, "url_after_publish": base + MAC_NAME, "sha256": _hex(MAC),
         "sidecar": {"name": f"{MAC_NAME}.sha256", "url_after_publish": base + f"{MAC_NAME}.sha256",
                     "sha256": _hex(f"{_hex(MAC)}  {MAC_NAME}\n".encode())}}]}


def test_attach_never_publishes(built, api):
    _draft(api)
    assert _attach("v1.2.3") == 0
    assert [r for r in api["requests"] if r[0] == "PATCH"] == []
    assert api["releases"][0]["draft"] is True


def test_attach_names_what_is_on_the_draft_when_an_upload_is_refused(built, api, capsys):
    _draft(api)
    _left(api, "stray", b"x")
    api["fail"][("POST", f"/uploads/repos/o/n/releases/{DRAFT}/assets")] = 500
    assert _attach("v1.2.3") == 1
    said = _said(capsys)
    assert LINUX_NAME in said and "stray" in said and "re-run" in said


def test_attach_refuses_a_record_artifact_without_a_path(built, api):
    (built / "sample.yaml").write_text(ATTACH_MANIFEST.replace(", path: build/release/assets.json", ""),
                                       encoding="utf-8")
    _draft(api)
    with pytest.raises(ValueError, match="path"):
        _attach("v1.2.3")
    assert api["requests"] == []


def test_attach_refuses_a_record_that_is_not_a_release_assets_artifact(built, api):
    _draft(api)
    with pytest.raises(ValueError, match="release-assets"):
        _attach("v1.2.3", assets="proof")
    assert api["requests"] == []


def test_attach_removes_an_earlier_record_before_it_asks_github(built, api):
    record = built / "build" / "release" / "assets.json"
    record.parent.mkdir(parents=True, exist_ok=True)
    record.write_text("{}", encoding="utf-8")
    assert _attach("v1.2.3") == 1   # no draft
    assert not record.exists()


def test_attach_command_hands_the_bound_release_assets_name_to_the_body():
    # the catalogue declares no `params: assets:`, so the pin comes from the `release-assets` output port's
    # `param = "assets"` alone; the loader pins it, and the cli's wrapper calls the body with it
    import inspect

    from simplon.manifest import catalogue
    from simplon.manifest import load as manifest_mod
    text = ("product: demo\nwords: 2\n"
            "ci:\n"
            "  build:\n    tasks:\n"
            "      tool: { command: \"build:image-file\", consumes: { image: img }, produces: { file: linux } }\n"
            "  test:\n    tasks:\n"
            "      tool: { command: \"test:file\", level: system, consumes: { file: linux }, produces: { test-result: proof } }\n"
            "  release:\n    tasks:\n"
            "      attach:\n"
            "        command: \"release:github-attach\"\n"
            "        consumes: { files: [linux], evidence: [proof] }\n"
            "        produces: { release-assets: shipped }\n"
            "artifacts:\n"
            "  img: { kind: image, registry: ghcr.io/o, repository: k, dockerfile: Dockerfile, context: . }\n"
            "  linux: { kind: file, path: build/tool-linux, asset_name: \"tool-{tag}-linux\" }\n"
            "  proof: { kind: test-result, path: build/proof.json }\n"
            "  shipped: { kind: release-assets, path: build/release/assets.json }\n")
    spec = manifest_mod.load(text, catalogue=catalogue.load(), manifest_path="demo.yaml").spec_for(
        "release", "attach")
    assert spec.with_["assets"] == "shipped"
    assert spec.consumes["files"] == ("linux",)
    assert "assets" in inspect.signature(githubrelease.attach).parameters

    import dataclasses

    import typer

    from simplon import cli
    seen: dict[str, object] = {}

    def body(tag: str = "", assets: str = "", dry_run: bool = False) -> int:   # the catalogue's params (si#1251)
        seen.update(tag=tag, assets=assets)
        return 0

    # no ports bound for the call itself: the wrapper's evidence and record checks need a product on disk
    wrapper = cli._bound(body, dataclasses.replace(spec, produces={}, consumes={}), where="release attach")
    with pytest.raises(typer.Exit) as left:
        wrapper(tag="v1.2.3")
    assert left.value.exit_code == 0 and seen == {"tag": "v1.2.3", "assets": "shipped"}


def test_attach_removes_an_earlier_record_when_a_check_before_github_refuses(built, api):
    record = built / "build" / "release" / "assets.json"
    record.parent.mkdir(parents=True, exist_ok=True)
    record.write_text("{}", encoding="utf-8")
    (built / "build" / "tool-mac").write_bytes(b"changed after its test")
    assert _attach("v1.2.3") == 1
    assert not record.exists() and api["requests"] == []


def test_attach_names_the_stray_it_could_not_delete(built, api, capsys):
    _draft(api)
    _left(api, "stray-binary", b"x")
    api["fail"][("DELETE", "/repos/o/n/releases/assets/")] = 500
    assert _attach("v1.2.3") == 1
    said = _said(capsys)
    assert "refused to delete stray-binary" in said and "re-run" in said and LINUX_NAME in said
    assert f"refused {MAC_NAME}.sha256" not in said


def test_attach_says_nothing_was_changed_when_the_first_listing_fails(built, api, capsys):
    _draft(api)
    api["fail"][("GET", f"/repos/o/n/releases/{DRAFT}/assets")] = 500
    assert _attach("v1.2.3") == 1
    said = _said(capsys)
    assert "nothing on the draft v1.2.3 was changed" in said and "not publishable" not in said
    assert [r for r in api["requests"] if r[0] in ("POST", "DELETE")] == []


# --- si#1193: only the newest line is marked "Latest" ------------------------------------------------------------

@pytest.mark.parametrize("tags, mark", [(("v1.0.0", "v1.0.1"), "true"), (("v1.0.0", "v1.1.0", "v1.0.1"), "false")],
                         ids=["newest", "older-line"])
def test_publish_marks_latest_only_for_the_newest_release(api, monkeypatch, capsys, tags, mark):
    # arrange: no decision handed (a run by hand), so origin's tags decide
    monkeypatch.delenv("RELEASE_NEWEST", raising=False)
    _origin_has(monkeypatch, "a" * 40, tags)
    api["releases"].append(githubstandin.release(7, "v1.0.1", draft=True, body=NOTES))

    # act
    rc = githubrelease.publish("v1.0.1")

    # assert
    [(_, _, body)] = _writes(api)
    assert rc == 0, _said(capsys)
    assert body["draft"] is False and body["make_latest"] == mark


def test_publish_takes_the_release_jobs_decision_and_asks_origin_nothing_more(api, monkeypatch, capsys):
    # arrange
    _origin_has(monkeypatch, "a" * 40)
    monkeypatch.setattr(gitops, "remote_tags", lambda: pytest.fail("the handed decision is asked again"))
    monkeypatch.setenv("RELEASE_NEWEST", "false")
    api["releases"].append(githubstandin.release(7, "v1.0.1", draft=True))

    # act
    rc = githubrelease.publish("v1.0.1")

    # assert
    [(_, _, body)] = _writes(api)
    assert rc == 0
    assert body["make_latest"] == "false"
    assert 'published without the "Latest" mark' in _said(capsys)


@pytest.mark.parametrize("handed, tags, words", [("", None, "could not list the tags on origin"),
                                                 ("yes", ("v1.0.1",), "neither `true` nor `false`")],
                         ids=["failed-listing", "broken-hand-over"])
def test_publish_with_no_answer_on_latest_leaves_the_draft(api, monkeypatch, capsys, handed, tags, words):
    # arrange
    _origin_has(monkeypatch, "a" * 40)
    monkeypatch.setattr(gitops, "remote_tags", lambda: None if tags is None else list(tags))
    monkeypatch.setenv("RELEASE_NEWEST", handed)
    api["releases"].append(githubstandin.release(7, "v1.0.1", draft=True))

    # act
    rc = githubrelease.publish("v1.0.1")

    # assert
    assert rc == 1
    assert _writes(api) == []
    said = _said(capsys)
    assert words in said and "stays a draft" in said


def test_publish_of_a_tag_that_is_no_release_version_keeps_githubs_rule(api, monkeypatch):
    # arrange
    _origin_has(monkeypatch, "a" * 40)
    api["releases"].append({**githubstandin.release(7, "v2.0.0-rc1", draft=True), "prerelease": True})

    # act
    assert githubrelease.publish("v2.0.0-rc1") == 0

    # assert
    [(_, _, body)] = _writes(api)
    assert "make_latest" not in body


# --- si#1195: a directory or built site, attached as a reproducible archive ---------------------------------------

SITE_MANIFEST = ATTACH_MANIFEST + """  site: { kind: site, path: build/website/site, asset_name: "sample-{tag}-site.tar.gz" }
  site-checked: { kind: test-result, path: build/site-checked.json }
"""
SITE_NAME = "sample-v1.2.3-site.tar.gz"


@pytest.fixture
def site(built, monkeypatch):
    """`built`, plus a built site and its green `test:directory` record, written by the test task itself."""
    from simplon.tasks import directorytest
    (built / "sample.yaml").write_text(SITE_MANIFEST, encoding="utf-8")
    tree = built / "build" / "website" / "site"
    (tree / "docs").mkdir(parents=True)
    (tree / "index.html").write_text("<html>home</html>\n", encoding="utf-8")
    (tree / "docs" / "index.html").write_text("<html>docs</html>\n", encoding="utf-8")
    assert directorytest.check("site", "site-checked") == 0
    return built


def _attach_site(tag="v1.2.3", files=("linux", "mac"), directories=("site",),
                 evidence=("proof", "site-checked")) -> int:
    ports = {"files": files, "directories": directories}
    return bound.within({k: v for k, v in ports.items() if v}, lambda: results.guarded(
        evidence, lambda: githubrelease.attach(tag, "shipped")))


def test_attach_puts_a_site_on_the_draft_as_the_archive_its_test_named(site, api, capsys, tmp_path_factory):
    _draft(api)
    assert _attach_site() == 0, _said(capsys)
    held = _on_draft(api)
    assert sorted(held) == sorted([LINUX_NAME, f"{LINUX_NAME}.sha256", MAC_NAME, f"{MAC_NAME}.sha256", SITE_NAME,
                                   f"{SITE_NAME}.sha256"])
    tested = json.loads((site / "build" / "site-checked.json").read_text(encoding="utf-8"))["runs"][0]["id"]
    assert tested == _sha(held[SITE_NAME]), "the attached archive is not the bytes test:directory named"
    assert held[f"{SITE_NAME}.sha256"] == f"{_hex(held[SITE_NAME])}  {SITE_NAME}\n".encode()
    assert "attached 2 files and 1 directory archive and their sidecars" in _said(capsys)
    import io
    import tarfile
    with tarfile.open(fileobj=io.BytesIO(held[SITE_NAME])) as tar:
        assert tar.getnames() == ["docs", "docs/index.html", "index.html"]


def test_attach_takes_a_site_alone(site, api, capsys):
    _draft(api)
    assert _attach_site(files=(), evidence=("site-checked",)) == 0, _said(capsys)
    assert sorted(_on_draft(api)) == [SITE_NAME, f"{SITE_NAME}.sha256"]
    record = json.loads((site / "build" / "release" / "assets.json").read_text(encoding="utf-8"))
    base = "https://github.com/o/n/releases/download/v1.2.3/"
    [entry] = record["assets"]
    assert entry["name"] == SITE_NAME and entry["url_after_publish"] == base + SITE_NAME
    assert "sha256:" + entry["sha256"] == _sha(_on_draft(api)[SITE_NAME])


def test_attach_refuses_a_site_changed_after_its_test_and_uploads_nothing(site, api, capsys):
    _draft(api)
    (site / "build" / "website" / "site" / "docs" / "new.html").write_text("added after the test\n", encoding="utf-8")
    assert _attach_site() == 1
    _refused(api, capsys, "build/website/site changed after it was tested", "test:directory")


def test_attach_refuses_a_site_no_record_names(site, api, capsys):
    _draft(api)
    assert _attach_site(evidence=("proof",)) == 1
    _refused(api, capsys, "build/website/site was never tested")


def test_attach_refuses_a_site_with_no_asset_name(site, api, capsys):
    (site / "sample.yaml").write_text(SITE_MANIFEST.replace(', asset_name: "sample-{tag}-site.tar.gz"', ""),
                                      encoding="utf-8")
    assert _attach_site() == 1
    _refused(api, capsys, "'site' has no `asset_name`", "product-{tag}-site.tar.gz")


def test_attach_refuses_a_site_that_is_not_there(site, api, capsys):
    import shutil
    shutil.rmtree(site / "build" / "website" / "site")
    assert _attach_site() == 1
    _refused(api, capsys, "'site' has no directory at build/website/site")


def test_attach_refuses_a_site_named_like_a_file(site, api, capsys):
    (site / "sample.yaml").write_text(SITE_MANIFEST.replace("sample-{tag}-site.tar.gz", "tool-{tag}-linux"),
                                      encoding="utf-8")
    assert _attach_site() == 1
    _refused(api, capsys, "both expand to the asset name tool-v1.2.3-linux")


def test_attach_refuses_a_file_bound_as_a_directory(site, api):
    with pytest.raises(ValueError, match="is of kind 'file'"):
        _attach_site(directories=("linux",))
    assert api["requests"] == []


def test_attach_refuses_bound_to_nothing_naming_both_ports(site, api, capsys):
    assert _attach_site(files=(), directories=()) == 1
    _refused(api, capsys, "bound to no files and no directories", "consumes: { directories: [...] }")


def test_a_manifest_attaching_a_site_loads_with_its_test_and_not_without():
    """Rule 6 holds for a site as for a file: the release command loads only beside a test about it."""
    from simplon.manifest import catalogue
    from simplon.manifest import load as manifest_mod
    text = ("product: demo\nwords: 2\n"
            "ci:\n"
            "  build:\n    tasks:\n"
            "      site: { command: \"build:site\", produces: { site: site } }\n"
            "  test:\n    tasks:\n"
            "      site: { command: \"test:directory\", level: system, consumes: { directory: site }, produces: { test-result: proof } }\n"
            "  release:\n    tasks:\n"
            "      attach:\n"
            "        command: \"release:github-attach\"\n"
            "        consumes: { directories: [site], evidence: [proof] }\n"
            "        produces: { release-assets: shipped }\n"
            "artifacts:\n"
            "  site: { kind: site, path: build/site, asset_name: \"demo-{tag}-site.tar.gz\" }\n"
            "  proof: { kind: test-result, path: build/proof.json }\n"
            "  shipped: { kind: release-assets, path: build/release/assets.json }\n")
    spec = manifest_mod.load(text, catalogue=catalogue.load(), manifest_path="demo.yaml").spec_for("release", "attach")
    assert spec.consumes["directories"] == ("site",)
    # the same evidence, about another directory: nothing tested the site
    untested = text.replace("consumes: { directory: site }", "consumes: { directory: other }") + (
        "  other: { kind: directory, path: build/other, registry: ghcr.io/o }\n")
    with pytest.raises(ValueError, match="no test produces a result about it"):
        manifest_mod.load(untested, catalogue=catalogue.load(), manifest_path="demo.yaml")


# --- si#1251: each GitHub moment rehearsed with `dry_run` - every check and read, no write ------------------

def _changed(api) -> list:
    """Every call that would change something on GitHub: a write, an upload or a delete."""
    return [r for r in api["requests"] if r[0] != "GET"]


def test_draft_dry_run_says_the_draft_it_would_create_and_creates_none(api, capsys):
    assert githubrelease.draft("notes", "v1.0.0", dry_run=True) == 0
    assert _changed(api) == [] and api["releases"] == []
    said = _said(capsys)
    assert "dry run: would create the draft release v1.0.0" in said, said
    assert gitops.head_commit() in said and "build/release/notes.md" in said


def test_draft_dry_run_names_the_draft_it_would_reuse(api, capsys):
    api["releases"].append(githubstandin.release(7, "v1.0.0", draft=True, body="old"))
    assert githubrelease.draft("notes", "v1.0.0", dry_run=True) == 0
    assert _changed(api) == [] and api["releases"][0]["body"] == "old"
    said = _said(capsys)
    assert "dry run: would reuse the draft release v1.0.0" in said and f"at {gitops.head_commit()}" in said, said


def test_draft_dry_run_is_red_where_the_real_run_is(api, product, capsys):
    api["releases"].append(githubstandin.release(1, "v1.0.0", draft=False))
    assert githubrelease.draft("notes", "v1.0.0", dry_run=True) == 1
    api["releases"].clear()
    (product / "build" / "release" / "notes.md").write_text(" \n", encoding="utf-8")
    assert githubrelease.draft("notes", "v1.0.0", dry_run=True) == 1
    api["fail"][("GET", "/repos/o/n/releases")] = 500
    (product / "build" / "release" / "notes.md").write_text(NOTES, encoding="utf-8")
    assert githubrelease.draft("notes", "v1.0.0", dry_run=True) == 1
    assert _changed(api) == []


def test_publish_dry_run_says_what_it_would_publish_and_publishes_nothing(api, monkeypatch, capsys):
    _origin_has(monkeypatch, "a" * 40, tags=("v1.0.0", "v0.9.0"))
    api["releases"].append(githubstandin.release(7, "v1.0.0", draft=True, body=NOTES))
    assert githubrelease.publish("v1.0.0", dry_run=True) == 0
    assert _changed(api) == [] and api["releases"][0]["draft"] is True
    said = _said(capsys)
    assert "dry run: would publish the draft release v1.0.0" in said and "Latest" in said, said


def test_publish_dry_run_without_the_tag_or_the_draft_says_the_earlier_step_makes_it(api, monkeypatch, capsys):
    # a rehearsal pushes no tag and makes no draft, so the publish rehearsed after them finds neither
    _origin_has(monkeypatch, "")
    assert githubrelease.publish("v1.0.0", dry_run=True) == 0
    said = _said(capsys)
    assert "release:tag" in said and "release:github-draft" in said, said
    assert _changed(api) == []


def test_publish_dry_run_takes_the_handed_newest_without_asking(api, monkeypatch, capsys):
    _origin_has(monkeypatch, "a" * 40)
    monkeypatch.setattr(gitops, "remote_tags", lambda: pytest.fail("a rehearsal asks origin again"))
    monkeypatch.setenv("RELEASE_NEWEST", "true")
    api["releases"].append(githubstandin.release(7, "v1.0.0", draft=True))
    assert githubrelease.publish("v1.0.0", dry_run=True) == 0
    said = _said(capsys)
    assert 'mark it "Latest"' in said and "the real release asks origin again" in said
    assert _changed(api) == []


def test_publish_dry_run_is_red_on_a_question_without_answer_and_on_a_published_release(api, monkeypatch):
    _origin_has(monkeypatch, None)
    assert githubrelease.publish("v1.0.0", dry_run=True) == 1
    _origin_has(monkeypatch, "a" * 40)
    api["releases"].append(githubstandin.release(7, "v1.0.0", draft=False))
    assert githubrelease.publish("v1.0.0", dry_run=True) == 1
    monkeypatch.setenv("RELEASE_NEWEST", "maybe")
    api["releases"].clear()
    assert githubrelease.publish("v1.0.0", dry_run=True) == 1
    assert _changed(api) == []


def _attach_dry(tag="v1.2.3", files=("linux", "mac"), evidence=("proof",), assets="shipped") -> int:
    return bound.within({"files": files}, lambda: results.guarded(
        evidence, lambda: githubrelease.attach(tag, assets, dry_run=True)))


def test_attach_dry_run_names_each_asset_and_each_delete_and_changes_nothing(built, api, capsys):
    _draft(api)
    _left(api, "stray-binary", b"nobody tested me")
    assert _attach_dry() == 0
    assert _changed(api) == [] and list(_on_draft(api)) == ["stray-binary"]
    assert not (built / "build" / "release" / "assets.json").exists(), "a rehearsal writes no record of an attach"
    said = _said(capsys)
    for name, raw in ((LINUX_NAME, LINUX), (MAC_NAME, MAC)):
        assert f"{name} (sha256:{_hex(raw)})" in said and f"{name}.sha256" in said, said
    assert "would delete stray-binary" in said


def test_attach_dry_run_leaves_the_record_of_a_real_attach_alone(built, api):
    # arrange: a real attach wrote its record (review of si#1251: a rehearsal after it deleted it)
    _draft(api)
    assert _attach("v1.2.3") == 0
    record = built / "build" / "release" / "assets.json"
    written = record.read_bytes()

    # act
    assert _attach_dry() == 0

    # assert
    assert record.read_bytes() == written


def test_attach_dry_run_without_a_draft_says_the_draft_step_makes_it(built, api, capsys):
    assert _attach_dry() == 0
    said = _said(capsys)
    assert "release:github-draft" in said and LINUX_NAME in said, said
    assert _changed(api) == []


def test_attach_dry_run_is_red_where_the_real_run_is(built, api, capsys):
    (built / "build" / "tool-mac").write_bytes(b"changed after its test")
    assert _attach_dry() == 1
    _both_tested(built)
    (built / "build" / "tool-mac").write_bytes(MAC)
    _draft(api, draft=False)
    assert _attach_dry() == 1
    assert _changed(api) == []


def test_attach_ends_when_an_uploads_answer_trickles_and_names_the_file(built, api, monkeypatch, capsys):
    """si#1441: a release job stood for four hours in this, and its log did not name the file."""
    # arrange
    monkeypatch.setattr(githubrelease.github, "TIMEOUT_S", 1)
    monkeypatch.setattr(askagain, "PAUSES", (0.0,))
    _draft(api)
    api["uploads"] = ["head", "head"]
    done = []

    # act: in a thread, because without the limit it never ends
    working = threading.Thread(target=lambda: done.append(_attach("v1.2.3")), daemon=True)
    working.start()
    working.join(12)

    # assert
    said = _said(capsys)
    assert done == [1] and f"uploading {LINUX_NAME} (" in said and f"could not upload {LINUX_NAME}" in said
