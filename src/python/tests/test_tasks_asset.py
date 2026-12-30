"""`release:asset` - attaching declared files, each with its `.sha256`, to a GitHub release (si#685).

Against the local GitHub stand-in (`githubstandin`), so PyGithub really runs over real HTTP; the stand-in
confirms only what was written into it, and its limits are in its docstring (the published-duplicate 422 is
assumed, not measured). `test_asset_e2e.py` is the opt-in measurement against a real draft. AAA throughout.
"""
import hashlib
import subprocess
import threading

import pytest

import githubstandin
from simplon.adapters import askagain, githubpackages
from simplon.kernel import run
from simplon.manifest import context
from simplon.tasks import asset, gitops

_MANIFEST = """
product: demo
words: 2
assets:
  bundle:
    source: "build-out/demo_*.zip"
  site:
    source: "build-out/site.zip"
    tag: latest
    title: demo site
    notes: pick it up from the update site
  binary:
    source: "build-out/native/demo{exe}"
    asset_name: "demo-{tag}-{os}-{arch}{exe}"
"""
_BUNDLE = '    source: "build-out/demo_*.zip"\n'
ZIP = b"zip of linux\n"


def _hex(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


@pytest.fixture
def product(tmp_path, monkeypatch):
    root = tmp_path
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    (root / "demo.yaml").write_text(_MANIFEST, encoding="utf-8")
    (root / "build-out" / "native").mkdir(parents=True)
    (root / "build-out" / "demo_linux.zip").write_bytes(ZIP)
    monkeypatch.setattr(context, "_current", context.ProductContext("demo", root, root / "demo.yaml"))
    gitops.configure(root)
    monkeypatch.setattr(asset.binary, "host_platform", lambda: "linux/amd64")
    return root


@pytest.fixture
def api(monkeypatch, product):
    shared = githubstandin.state()
    base, stop = githubstandin.serve(shared)
    monkeypatch.setenv("GITHUB_TOKEN", "fake-token-685")
    monkeypatch.setenv("GITHUB_API_URL", base)
    monkeypatch.setenv("GITHUB_REPOSITORY", githubstandin.REPO)

    def _no_tool(*a, **kw):
        raise AssertionError(f"a tool was run, and release:asset needs none: {a}")

    monkeypatch.setattr(run, "run", _no_tool)
    monkeypatch.setattr(run, "stream", _no_tool)
    try:
        yield shared
    finally:
        stop()


def _said(capsys) -> str:
    out = capsys.readouterr()
    return out.out + out.err


def _on(api, rid: int) -> dict[str, bytes]:
    return {a["name"]: api["asset_bytes"][a["id"]] for a in api["assets"] if a["release_id"] == rid}


def _writes(api) -> list:
    return [r for r in api["requests"] if r[0] in ("POST", "PATCH", "DELETE")]


def _declare(product, old: str, new: str) -> None:
    (product / "demo.yaml").write_text(_MANIFEST.replace(old, new), encoding="utf-8")


# --- attached and read back --------------------------------------------------------------------------


def test_each_file_and_its_sha256_land_on_the_draft_for_the_tag(api, capsys):
    """firn's route: `release:github-draft` made the draft before the build, and every cell attaches to it."""
    api["releases"].append(githubstandin.release(7, "v1.0.0", draft=True))

    rc = asset.publish(name="bundle", tag="v1.0.0")

    assert rc == 0, _said(capsys)
    assert _on(api, 7) == {"demo_linux.zip": ZIP,
                           "demo_linux.zip.sha256": f"{_hex(ZIP)}  demo_linux.zip\n".encode()}
    assert len(api["releases"]) == 1 and api["releases"][0]["draft"] is True


def test_a_published_release_other_cells_share_is_attached_to(api, capsys):
    """cleon's and asbundle's route: five cells, one published release, each file named after its host."""
    api["releases"].append(githubstandin.release(3, "0.4.149", draft=False))

    rc = asset.publish(name="bundle", tag="0.4.149")

    assert rc == 0, _said(capsys)
    assert set(_on(api, 3)) == {"demo_linux.zip", "demo_linux.zip.sha256"}


def test_the_read_back_comes_after_the_last_upload(api, capsys):
    api["releases"].append(githubstandin.release(7, "v1.0.0", draft=True))

    asset.publish(name="bundle", tag="v1.0.0")

    lists = [i for i, r in enumerate(api["requests"]) if r[0] == "GET" and r[1].endswith("/releases/7/assets")]
    uploads = [i for i, r in enumerate(api["requests"]) if r[1].startswith("/uploads/")]
    assert lists and uploads and lists[-1] > uploads[-1]
    assert "read back" in _said(capsys)


def test_each_upload_is_named_before_it_starts(api, capsys):
    """si#143's property, kept without gh: a long transfer is not a silent wait."""
    api["releases"].append(githubstandin.release(7, "v1.0.0", draft=True))

    asset.publish(name="bundle", tag="v1.0.0")

    said = _said(capsys)
    assert f"uploading demo_linux.zip ({len(ZIP)} B)" in said
    assert "uploading demo_linux.zip.sha256" in said


def test_an_asset_of_the_same_name_is_replaced_and_another_cells_is_left(api, capsys):
    api["releases"].append(githubstandin.release(7, "v1.0.0", draft=True))
    stale = f"{_hex(b'old')}  demo_linux.zip\n".encode()
    api["assets"] += [{"id": 50, "release_id": 7, "name": "demo_linux.zip", "size": 3, "digest": "sha256:" + _hex(b"old")},
                      {"id": 52, "release_id": 7, "name": "demo_linux.zip.sha256", "size": len(stale),
                       "digest": "sha256:" + _hex(stale)},
                      {"id": 51, "release_id": 7, "name": "demo_macos.zip", "size": 3, "digest": "sha256:" + _hex(b"mac")}]
    api["asset_bytes"].update({50: b"old", 52: stale, 51: b"mac"})

    rc = asset.publish(name="bundle", tag="v1.0.0")

    assert rc == 0, _said(capsys)
    assert _on(api, 7)["demo_linux.zip"] == ZIP
    assert _on(api, 7)["demo_linux.zip.sha256"] == f"{_hex(ZIP)}  demo_linux.zip\n".encode()
    assert _on(api, 7)["demo_macos.zip"] == b"mac"
    assert sorted(_on(api, 7)) == ["demo_linux.zip", "demo_linux.zip.sha256", "demo_macos.zip"]


def test_an_upload_gets_more_time_than_a_question_scaled_to_its_size(api, monkeypatch, capsys):
    """GitHub answers an upload once it has the bytes; the 30 s every other call gets would cut a large binary
    off after its same-named predecessor was already deleted. Scaled down here: one second for a question, an
    answer that takes 1.5 s, and a granted rate small enough that 13 bytes buy more than that."""
    monkeypatch.setattr(asset.github, "TIMEOUT_S", 1)
    monkeypatch.setattr(asset.github, "UPLOAD_BYTES_PER_S", 10)
    monkeypatch.setattr(asset.github, "SLOWEST", 5)
    api["releases"].append(githubstandin.release(7, "v1.0.0", draft=True))
    api["upload_delay"] = 1.5

    rc = asset.publish(name="bundle", tag="v1.0.0")

    assert rc == 0, _said(capsys)
    assert _on(api, 7)["demo_linux.zip"] == ZIP


# --- the release: found, created, raced, ambiguous ---------------------------------------------------


def test_no_release_at_all_is_created_published_with_the_declared_title_and_notes(api, product, capsys):
    (product / "build-out" / "site.zip").write_bytes(b"site")

    rc = asset.publish(name="site")

    assert rc == 0, _said(capsys)
    made = [b for m, p, b in api["requests"] if m == "POST" and p.endswith("/releases")]
    assert len(made) == 1
    assert {k: made[0].get(k) for k in ("tag_name", "name", "body", "draft")} == {
        "tag_name": "latest", "name": "demo site", "body": "pick it up from the update site", "draft": False}


def test_a_create_another_cell_won_attaches_to_the_winners_release(api, capsys):
    """The create is the claim; losing that race means someone made the release this cell wanted."""
    api["rival"] = True

    rc = asset.publish(name="bundle", tag="0.4.149")

    assert rc == 0, _said(capsys)
    assert len(api["releases"]) == 1
    assert set(_on(api, api["releases"][0]["id"])) == {"demo_linux.zip", "demo_linux.zip.sha256"}


def test_a_create_refused_for_any_other_reason_attaches_nothing(api, capsys):
    """Read as the race, a missing permission would upload into whatever release the tag names next."""
    api["fail"][("POST", f"/repos/{githubstandin.REPO}/releases")] = 403

    rc = asset.publish(name="bundle", tag="0.4.149")

    assert rc == 1
    assert "HTTP 403" in _said(capsys)
    assert not any(p.startswith("/uploads/") for _, p, _ in api["requests"])


def test_a_422_on_create_with_no_published_release_to_attach_to_is_red(api, capsys):
    """A 422 is read as a lost race only when the winner is there; any other 422 attaches nothing."""
    api["fail"][("POST", f"/repos/{githubstandin.REPO}/releases")] = 422

    rc = asset.publish(name="bundle", tag="0.4.149")

    assert rc == 1
    assert "no published release 0.4.149 is there to attach to" in _said(capsys)
    assert not any(p.startswith("/uploads/") for _, p, _ in api["requests"])


def test_two_releases_for_the_tag_are_refused_naming_both(api, capsys):
    api["releases"] += [githubstandin.release(1, "v1.0.0", draft=True), githubstandin.release(2, "v1.0.0", draft=True)]

    rc = asset.publish(name="bundle", tag="v1.0.0")

    assert rc == 1
    assert "2 releases carry the tag v1.0.0" in _said(capsys)
    assert _writes(api) == []


def test_a_declared_repository_is_the_one_asked(api, monkeypatch, product, capsys):
    """One asset may belong to another repository than the one the run is in; GITHUB_REPOSITORY points elsewhere."""
    monkeypatch.setenv("GITHUB_REPOSITORY", "else/where")
    _declare(product, _BUNDLE, _BUNDLE + f"    repository: {githubstandin.REPO}\n")
    api["releases"].append(githubstandin.release(7, "v1.0.0", draft=True))

    rc = asset.publish(name="bundle", tag="v1.0.0")

    assert rc == 0, _said(capsys)
    assert "demo_linux.zip" in _on(api, 7)


# --- `draft: true`: the one draft, or red (Marco on #1227) ----------------------------------------------

_DRAFT = _BUNDLE + "    draft: true\n"


def test_with_draft_true_the_one_draft_is_attached_to(api, product, capsys):
    _declare(product, _BUNDLE, _DRAFT)
    api["releases"].append(githubstandin.release(7, "v1.0.0", draft=True))

    rc = asset.publish(name="bundle", tag="v1.0.0")

    assert rc == 0, _said(capsys)
    assert set(_on(api, 7)) == {"demo_linux.zip", "demo_linux.zip.sha256"}
    assert api["releases"][0]["draft"] is True


def test_with_draft_true_no_release_is_red_and_nothing_is_created(api, product, capsys):
    """The draft flow's hazard: a missing draft (or a listing that lags) must not become a published release."""
    _declare(product, _BUNDLE, _DRAFT)

    rc = asset.publish(name="bundle", tag="v1.0.0")

    assert rc == 1
    assert "no release at all" in _said(capsys)
    assert _writes(api) == [] and api["releases"] == []


def test_with_draft_true_a_published_release_only_is_red_and_untouched(api, product, capsys):
    _declare(product, _BUNDLE, _DRAFT)
    api["releases"].append(githubstandin.release(3, "v1.0.0", draft=False))

    rc = asset.publish(name="bundle", tag="v1.0.0")

    assert rc == 1
    assert "only a published release" in _said(capsys)
    assert _writes(api) == []


def test_with_draft_true_a_published_release_beside_the_draft_is_red(api, product, capsys):
    _declare(product, _BUNDLE, _DRAFT)
    api["releases"] += [githubstandin.release(3, "v1.0.0", draft=False), githubstandin.release(7, "v1.0.0", draft=True)]

    rc = asset.publish(name="bundle", tag="v1.0.0")

    assert rc == 1
    assert _writes(api) == []


def test_a_draft_value_that_is_not_true_or_false_is_refused_before_github_is_asked(api, product):
    _declare(product, _BUNDLE, _BUNDLE + "    draft: yes please\n")

    with pytest.raises(ValueError, match="`draft:` is true or false"):
        asset.publish(name="bundle", tag="v1.0.0")

    assert api["requests"] == []


# --- red, and saying why -----------------------------------------------------------------------------


@pytest.mark.parametrize("digest", ["wrong", "none"])
def test_a_read_back_that_does_not_show_the_uploaded_bytes_is_red(api, capsys, digest):
    api["releases"].append(githubstandin.release(7, "v1.0.0", draft=True))
    api["asset_digest"] = digest

    rc = asset.publish(name="bundle", tag="v1.0.0")

    assert rc == 1
    assert "read-back of v1.0.0 does not show what was uploaded" in _said(capsys)


def test_an_api_that_sends_no_digest_is_red_and_says_a_rerun_may_not_help(api, capsys):
    """An older GitHub Enterprise sends no `digest` at all; "a re-run replaces them" would promise a fix that
    never comes."""
    api["releases"].append(githubstandin.release(7, "v1.0.0", draft=True))
    api["asset_digest"] = "none"

    rc = asset.publish(name="bundle", tag="v1.0.0")

    said = _said(capsys)
    assert rc == 1
    assert "sent no digest" in said and "GITHUB_API_URL" in said
    assert "A re-run replaces them" not in said


def test_an_absolute_source_is_red_and_says_it_is_relative_to_the_product_root(api, product, capsys):
    _declare(product, _BUNDLE, f'    source: "{product}/build-out/demo_*.zip"\n')

    rc = asset.publish(name="bundle", tag="0.4.149")

    assert rc == 1
    assert "relative to the product root" in _said(capsys)
    assert api["requests"] == []


def test_a_failed_upload_is_red_and_says_what_github_answered(api, capsys):
    api["releases"].append(githubstandin.release(7, "v1.0.0", draft=True))
    api["fail"][("POST", f"/uploads/repos/{githubstandin.REPO}/releases/7/assets")] = 422

    rc = asset.publish(name="bundle", tag="v1.0.0")

    assert rc == 1
    assert "GitHub refused the upload of demo_linux.zip: HTTP 422" in _said(capsys)


def test_a_source_that_matches_nothing_is_red_before_github_is_asked(api, product, capsys):
    """A declared file that is not there is not 'nothing to do'."""
    (product / "build-out" / "demo_linux.zip").unlink()

    rc = asset.publish(name="bundle", tag="0.4.149")

    assert rc == 1
    assert "build-out/demo_*.zip" in _said(capsys)
    assert api["requests"] == []


def test_no_token_is_red_and_named(api, monkeypatch, product, capsys):
    def _none():
        raise githubpackages.PackageError("no GitHub token: GITHUB_TOKEN is not set")
    monkeypatch.setattr(githubpackages, "token", _none)
    _declare(product, _BUNDLE, _BUNDLE + f"    repository: {githubstandin.REPO}\n")

    rc = asset.publish(name="bundle", tag="v1.0.0")

    assert rc == 1
    assert "no GitHub token" in _said(capsys)
    assert api["requests"] == []


# --- per-OS binaries ---------------------------------------------------------------------------------


@pytest.mark.parametrize(("host", "on_disk", "attached"), [
    (("windows", "amd64"), "demo.exe", "demo-v1.0.0-windows-amd64.exe"),
    (("darwin", "arm64"), "demo", "demo-v1.0.0-darwin-arm64"),
    (("linux", "arm64"), "demo", "demo-v1.0.0-linux-arm64"),
])
def test_a_binary_is_named_for_the_host_that_built_it(api, monkeypatch, product, capsys, host, on_disk, attached):
    monkeypatch.setattr(asset.binary, "host_platform", lambda: "/".join(host))
    (product / "build-out" / "native" / on_disk).write_bytes(b"\x7fELF")
    api["releases"].append(githubstandin.release(7, "v1.0.0", draft=True))

    rc = asset.publish(name="binary", tag="v1.0.0")

    assert rc == 0, _said(capsys)
    digest = _hex(b"\x7fELF")
    assert _on(api, 7) == {attached: b"\x7fELF", f"{attached}.sha256": f"{digest}  {attached}\n".encode()}


def test_the_host_words_are_the_kernels_one_mapping(monkeypatch):
    """`{os}`/`{arch}` are `binary.host_platform()`'s words (si#447), split; its own table is tested there."""
    monkeypatch.setattr(asset.binary, "host_platform", lambda: "windows/amd64")

    assert asset._host() == ("windows", "amd64")


def test_a_host_no_asset_name_has_a_word_for_is_red_before_github_is_asked(api, monkeypatch, product, capsys):
    monkeypatch.setattr(asset.binary, "host_platform", lambda: None)
    (product / "build-out" / "native" / "demo").write_bytes(b"bin")

    rc = asset.publish(name="binary", tag="v1.0.0")

    assert rc == 1
    assert "names its file by the host" in _said(capsys)
    assert api["requests"] == []


def test_a_name_github_would_rewrite_is_refused_before_github_is_asked(api, product, capsys):
    _declare(product, '"demo-{tag}-{os}-{arch}{exe}"', '"demo {tag}"')
    (product / "build-out" / "native" / "demo").write_bytes(b"bin")

    rc = asset.publish(name="binary", tag="v1.0.0")

    assert rc == 1
    said = _said(capsys)
    assert "'demo v1.0.0' (from build-out/native/demo) is a name GitHub would store differently" in said
    assert api["requests"] == []


def test_two_files_one_asset_name_is_refused_before_github_is_asked(api, product, capsys):
    _declare(product, _BUNDLE, _BUNDLE + '    asset_name: "demo-{tag}.zip"\n')
    (product / "build-out" / "demo_macos.zip").write_bytes(b"mac")

    rc = asset.publish(name="bundle", tag="v1.0.0")

    assert rc == 1
    assert "would all be attached as demo-v1.0.0.zip" in _said(capsys)
    assert api["requests"] == []


# --- the manifest half (unchanged) -------------------------------------------------------------------


def test_without_a_tag_anywhere_it_says_both_places_one_could_be(api):
    with pytest.raises(ValueError, match="--tag"):
        asset.publish(name="bundle")


def test_an_undeclared_asset_lists_the_ones_that_are(api):
    with pytest.raises(ValueError, match="binary, bundle, site"):
        asset.publish(name="nope", tag="1")


def test_asking_for_no_asset_at_all_names_where_one_is_pinned(api):
    with pytest.raises(ValueError, match="with:"):
        asset.publish(tag="0.4.149")


# --- a release per platform (si#1286) ---------------------------------------------------------------------------------

def _created(api) -> dict:
    (made,) = [body for method, path, body in api["requests"] if method == "POST" and path.endswith("/releases")]
    return made


def test_the_tag_a_build_wrote_is_the_releases(api, product, capsys):
    _declare(product, _BUNDLE, _BUNDLE + "    tag_from: { file: build-out/tags.env, key: TAG }\n")
    (product / "build-out/tags.env").write_text("TAG=2026-3.0\n")

    assert asset.publish(name="bundle") == 0, _said(capsys)

    assert _created(api)["tag_name"] == "2026-3.0"


def test_a_tag_no_build_wrote_is_red_before_github_is_asked(api, product):
    _declare(product, _BUNDLE, _BUNDLE + "    tag_from: { file: build-out/tags.env, key: TAG }\n")

    with pytest.raises(ValueError, match="reads TAG from build-out/tags.env, and there is no such file"):
        asset.publish(name="bundle")

    assert api["requests"] == []


def test_a_release_a_cell_creates_is_cut_on_the_commit_the_cells_build(api, monkeypatch, capsys):
    monkeypatch.setenv(asset.COMMIT_ENV, "c" * 40)

    assert asset.publish(name="bundle", tag="1") == 0, _said(capsys)

    assert _created(api)["target_commitish"] == "c" * 40


def test_without_cells_github_chooses_the_commit_as_before(api, monkeypatch, capsys):
    monkeypatch.delenv(asset.COMMIT_ENV, raising=False)

    assert asset.publish(name="bundle", tag="1") == 0, _said(capsys)

    assert "target_commitish" not in _created(api)


def test_another_repository_is_not_handed_a_commit_of_this_one(api, monkeypatch, product, capsys):
    monkeypatch.setenv(asset.COMMIT_ENV, "c" * 40)
    monkeypatch.setenv("GITHUB_REPOSITORY", "else/where")
    _declare(product, _BUNDLE, _BUNDLE + f"    repository: {githubstandin.REPO}\n")

    assert asset.publish(name="bundle", tag="1") == 0, _said(capsys)

    assert "target_commitish" not in _created(api)


def test_publish_ends_when_an_uploads_answer_trickles_and_names_the_file(product, api, monkeypatch, capsys):
    """si#1441: a release job stood for four hours in this, and its log did not name the file."""
    # arrange
    monkeypatch.setattr(asset.github, "TIMEOUT_S", 1)
    monkeypatch.setattr(askagain, "PAUSES", (0.0,))
    api["releases"].append(githubstandin.release(7, "v1.0.0", draft=True))
    first = "demo_linux.zip"
    api["uploads"] = ["head", "head"]
    done = []

    # act: in a thread, because without the limit it never ends
    working = threading.Thread(target=lambda: done.append(asset.publish(name="bundle", tag="v1.0.0")), daemon=True)
    working.start()
    working.join(12)

    # assert
    said = _said(capsys)
    assert done == [1] and f"uploading {first} (" in said and f"could not upload {first}" in said
