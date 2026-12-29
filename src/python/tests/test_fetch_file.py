"""si#343: `build:fetch` leaves a declared `kind: file` under its path with its sha256, and `build:image` is
handed it as a `--build-context` through the image's own `contexts:`.

Decided 2026-10-15 (si#343): a `file` kind with `url`, `sha256` and an optional `version_from: {file, key}`;
the image's `contexts:` names it, and the loader derives `build:image`'s `file` port from there.

AAA; the name states the behaviour under test. Nothing touches the network: `fetch.download` is replaced by
a writer of known bytes.
"""
import hashlib
import io
import os
import re
import stat
import threading
from email.message import Message
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from urllib.error import HTTPError

import pytest
import yaml

import githubstandin
from simplon.adapters import fetch as transfer
from simplon.adapters import github
from simplon.kernel import secrets
from simplon.manifest import artifactsection, catalogue, context, launcherenv
from simplon.manifest import load as manifest_mod
from simplon.manifest.context import ProductContext
from simplon.tasks import deploy, fetchfile, taskgen

ARCHIVE = b"gradle 9.7.1, as served"
SHA = hashlib.sha256(ARCHIVE).hexdigest()

_MANIFEST = f"""
product: demo
words: 2
artifacts:
  gradle-dist:
    kind: file
    path: build/dist/gradle.zip
    url: https://services.gradle.org/distributions/gradle-{{version}}-bin.zip
    sha256: {SHA}
    version_from: {{ file: gradle/libs.versions.toml, key: versions.gradle }}
  plain:
    kind: file
    path: build/dist/plain.bin
    url: https://example.org/plain.bin
    sha256: {SHA}
"""


@pytest.fixture(autouse=True)
def cache(tmp_path, monkeypatch):
    """si#600: the download cache, pointed into the test's own directory so no run writes the caller's."""
    where = tmp_path / "cache"
    monkeypatch.setenv(fetchfile.CACHE_ENV, str(where))
    return where


@pytest.fixture
def product(tmp_path, monkeypatch):
    (tmp_path / "demo.yaml").write_text(_MANIFEST, encoding="utf-8")
    (tmp_path / "gradle").mkdir()
    (tmp_path / "gradle" / "libs.versions.toml").write_text('[versions]\ngradle = "9.7.1"\n', encoding="utf-8")
    monkeypatch.setattr(context, "_current", ProductContext("demo", tmp_path, tmp_path / "demo.yaml"))
    return tmp_path


@pytest.fixture
def served(monkeypatch):
    """The download, replaced: it records the url and writes `body` where it was asked to."""
    calls: list[str] = []
    state = {"body": ARCHIVE}

    def download(url, dest, **kwargs):
        calls.append(url)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(state["body"])
        return dest

    monkeypatch.setattr(transfer, "download", download)
    return calls, state


# --- the task -----------------------------------------------------------------------------------------

def test_a_declared_file_is_fetched_from_the_url_its_version_writes_and_stored_under_its_path(product, served):
    # arrange
    calls, _ = served

    # act
    rc = fetchfile.fetch(name="gradle-dist")

    # assert: the version came out of the TOML file, the bytes are in place, nothing is left staged
    assert rc == 0
    assert calls == ["https://services.gradle.org/distributions/gradle-9.7.1-bin.zip"]
    assert (product / "build/dist/gradle.zip").read_bytes() == ARCHIVE
    assert not (product / "build/dist/gradle.zip.unverified").exists()


def test_a_file_already_there_with_its_checksum_is_not_fetched_again_and_says_so(product, served, capsys):
    # arrange: fetched once, so the file is there with its checksum and the url it was verified against
    calls, _ = served
    assert fetchfile.fetch(name="plain") == 0
    calls.clear()
    capsys.readouterr()

    # act
    rc = fetchfile.fetch(name="plain")

    # assert: nothing to do is rc 0 and says it, rather than looking like a download
    assert rc == 0
    assert calls == []
    assert "nothing to fetch" in capsys.readouterr().out


def test_a_file_with_its_checksum_and_no_recorded_url_is_fetched_again(product, served, capsys):
    # arrange (si#493): the bytes match, and nothing says which url they were verified against - a file an
    # earlier kernel left, or one put there by hand
    calls, _ = served
    (product / "build/dist").mkdir(parents=True)
    (product / "build/dist/plain.bin").write_bytes(ARCHIVE)

    # act
    rc = fetchfile.fetch(name="plain")

    # assert: an absent record is no match - the url is fetched, and the record is written for next time
    assert rc == 0
    assert calls == ["https://example.org/plain.bin"]
    assert "no recorded url" in capsys.readouterr().out
    assert (product / "build/dist/plain.bin.url").read_text(encoding="utf-8") == "https://example.org/plain.bin\n"


def test_a_concurrent_runs_staged_bytes_are_left_alone(product, served):
    # arrange: si#670 item 8. Another run fetching the same file is between its download and its rename;
    # a FIXED staging name (`<dest>.unverified`) was one both runs wrote, hashed and renamed
    in_flight = product / "build/dist/gradle.zip.unverified"
    in_flight.parent.mkdir(parents=True)
    in_flight.write_bytes(b"the other run's bytes")

    # act
    rc = fetchfile.fetch(name="gradle-dist")

    # assert: this run staged under a name of its own, and left nothing of its own behind
    assert rc == 0
    assert (product / "build/dist/gradle.zip").read_bytes() == ARCHIVE
    assert in_flight.read_bytes() == b"the other run's bytes"
    assert not [p for p in in_flight.parent.iterdir() if p.name.endswith(fetchfile.STAGING) and p != in_flight]


def test_a_download_with_another_checksum_fails_and_stores_nothing(product, served, capsys):
    # arrange: the server sends other bytes - a moved version, or a tampered mirror
    _, state = served
    state["body"] = b"something else"

    # act
    rc = fetchfile.fetch(name="gradle-dist")

    # assert: red, and neither the final name nor the staging name holds the unchecked bytes
    assert rc == 1
    assert not (product / "build/dist/gradle.zip").exists()
    assert not (product / "build/dist/gradle.zip.unverified").exists()
    err = capsys.readouterr().err
    assert hashlib.sha256(b"something else").hexdigest() in err
    assert "a new version needs the sha256 of its own file" in err


def test_a_stale_file_under_the_path_is_replaced_by_the_verified_one(product, served):
    # arrange: the previous version's archive is still there
    (product / "build/dist").mkdir(parents=True)
    (product / "build/dist/plain.bin").write_bytes(b"the old archive")

    # act
    rc = fetchfile.fetch(name="plain")

    # assert
    assert rc == 0
    assert (product / "build/dist/plain.bin").read_bytes() == ARCHIVE


def _move_the_version(product, to="9.8.0"):
    (product / "gradle" / "libs.versions.toml").write_text(f'[versions]\ngradle = "{to}"\n', encoding="utf-8")


def test_a_moved_version_with_the_old_sha256_fails_closed_over_the_old_archive_in_the_tree(product, served,
                                                                                          capsys):
    # arrange (si#493): the old archive is fetched and stored, then the version moves and the sha256 does
    # not - the new url serves the new version's bytes, which the old sha256 does not describe
    calls, state = served
    assert fetchfile.fetch(name="gradle-dist") == 0
    _move_the_version(product)
    state["body"] = b"gradle 9.8.0, as served"

    # act
    rc = fetchfile.fetch(name="gradle-dist")

    # assert: red rather than "nothing to fetch", the moved url was asked, and the message names both
    assert rc == 1
    assert calls[-1] == "https://services.gradle.org/distributions/gradle-9.8.0-bin.zip"
    err = capsys.readouterr().err
    assert "9.8.0" in err
    assert SHA in err


def test_a_moved_version_with_the_old_sha256_fails_closed_over_the_old_archive_in_the_cache(product, served,
                                                                                           capsys):
    # arrange (si#493): as above, after a `clean` - the tree is empty, the cache holds the old archive
    # under the declared sha256
    calls, state = served
    assert fetchfile.fetch(name="gradle-dist") == 0
    (product / "build/dist/gradle.zip").unlink()
    _move_the_version(product)
    state["body"] = b"gradle 9.8.0, as served"

    # act
    rc = fetchfile.fetch(name="gradle-dist")

    # assert
    assert rc == 1
    assert calls[-1] == "https://services.gradle.org/distributions/gradle-9.8.0-bin.zip"
    err = capsys.readouterr().err
    assert "9.8.0" in err
    assert SHA in err


def test_a_moved_url_that_serves_the_same_bytes_is_fetched_again_and_stays_green(product, served):
    # arrange (si#493): a mirror move - another url, the same archive, so the checksum still holds
    calls, _ = served
    assert fetchfile.fetch(name="gradle-dist") == 0
    _move_the_version(product)

    # act
    rc = fetchfile.fetch(name="gradle-dist")

    # assert: the checksum is the judge, so the moved url is fetched and accepted
    assert rc == 0
    assert calls == ["https://services.gradle.org/distributions/gradle-9.7.1-bin.zip",
                     "https://services.gradle.org/distributions/gradle-9.8.0-bin.zip"]


def test_a_failed_download_is_red_and_names_the_file(product, monkeypatch, capsys):
    # arrange
    def broken(url, dest, **kwargs):
        raise transfer.DownloadError(f"could not download {url}: TimeoutError: timed out")
    monkeypatch.setattr(transfer, "download", broken)

    # act
    rc = fetchfile.fetch(name="plain")

    # assert
    assert rc == 1
    assert "plain: could not download https://example.org/plain.bin" in capsys.readouterr().err


@pytest.mark.parametrize("off", [False, True])
def test_a_failed_download_says_the_time_it_took_and_what_the_cache_held(product, cache, monkeypatch, capsys, off):
    """si#1265: a stall reads as a stall - the url, the seconds - and says the cache had nothing. How often it was asked is in
    `fetch.download`'s own message (si#1444)."""
    # arrange: a transfer that stalls for a measurable time, then times out
    clock = iter([100.0, 131.5])
    monkeypatch.setattr(fetchfile.time, "monotonic", lambda: next(clock))

    def stalled(url, dest, **kwargs):
        raise transfer.DownloadError(f"could not download {url}: TimeoutError: The read operation timed out")
    monkeypatch.setattr(transfer, "download", stalled)
    if off:
        monkeypatch.setenv(fetchfile.CACHE_ENV, fetchfile.CACHE_OFF)

    # act
    rc = fetchfile.fetch(name="plain")

    # assert
    err = capsys.readouterr().err
    assert rc == 1
    assert "could not download https://example.org/plain.bin" in err
    assert "given up after 31.5 s;" in err and "not retried" not in err
    held = ("the download cache is off" if off else f"the download cache held nothing at {cache / SHA / 'plain.bin'}")
    assert held in err


def test_a_record_that_is_not_a_declared_url_is_never_printed(product, cache, monkeypatch, capsys):
    """It may come out of a cache, and a line of a log can mean something to the runner that reads it."""
    # arrange: at both places a record is read
    text = "https://example.org/other\n::notice::a second line"
    _cached(cache, url=text)
    dest = product / "build" / "dist" / "plain.bin"
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(ARCHIVE)
    dest.with_name("plain.bin.url").write_text(text)

    def stalled(url, dest, **kwargs):
        raise transfer.DownloadError(f"could not download {url}: TimeoutError: timed out")
    monkeypatch.setattr(transfer, "download", stalled)

    # act
    rc = fetchfile.fetch(name="plain")

    # assert
    said = "".join(capsys.readouterr())
    assert rc == 1 and "another url" in said
    assert "a second line" not in said and "example.org/other" not in said


@pytest.mark.parametrize("entry,said", [
    ({"url": "https://mirror.example.org/plain.bin"}, "for another url, not this url"),
    ({"body": b"another file"}, f"with sha256 {hashlib.sha256(b'another file').hexdigest()}, not the declared one"),
    ({}, "could not be read (PermissionError: unreadable)"),
])
def test_a_failed_download_after_a_refused_cache_entry_says_why_it_was_refused(product, cache, monkeypatch, capsys,
                                                                               entry, said):
    """si#1265: "nothing in the cache" is never said of a cache whose entry was refused."""
    # arrange
    _cached(cache, **entry)
    if not entry:
        def unreadable(*args, **kwargs):
            raise PermissionError("unreadable")
        monkeypatch.setattr(fetchfile.shutil, "copyfile", unreadable)

    def stalled(url, dest, **kwargs):
        raise transfer.DownloadError(f"could not download {url}: TimeoutError: timed out")
    monkeypatch.setattr(transfer, "download", stalled)

    # act
    rc = fetchfile.fetch(name="plain")

    # assert
    err = capsys.readouterr().err
    assert rc == 1
    assert said in err and "held nothing" not in err


def test_a_version_key_the_toml_file_does_not_hold_is_refused_by_name(product, served):
    # arrange
    (product / "gradle" / "libs.versions.toml").write_text('[versions]\nkotlin = "2.1"\n', encoding="utf-8")

    # act / assert
    with pytest.raises(ValueError, match="gradle/libs.versions.toml has no key 'versions.gradle'"):
        fetchfile.fetch(name="gradle-dist")


# --- the mirrors (si#1299) ----------------------------------------------------------------------------

PRIMARY = "https://example.org/plain.bin"
FIRST = "https://first.example.net/plain.bin"
SECOND = "https://second.example.net/plain.bin"


@pytest.fixture
def mirrored(product, monkeypatch):
    """`plain` with two mirrors, and a wire that serves what `wire` holds per url; a url it lacks does not deliver."""
    manifest = product / "demo.yaml"
    manifest.write_text(manifest.read_text(encoding="utf-8").replace(
        f"    url: {PRIMARY}\n", f"    url: {PRIMARY}\n    mirrors: [{FIRST}, {SECOND}]\n"), encoding="utf-8")
    calls: list[str] = []
    wire: dict[str, bytes] = {}

    def download(url, dest, **kwargs):
        calls.append(url)
        if url not in wire:
            raise transfer.DownloadError(f"could not download {url}: HTTPError: HTTP Error 404: Not Found")
        dest.write_bytes(wire[url])
        return dest

    monkeypatch.setattr(transfer, "download", download)
    return calls, wire


def test_only_the_last_source_is_asked_again(mirrored, monkeypatch):
    """si#1444: a silent url costs one time limit before its mirror is asked, and not four and the pauses."""
    asked = []

    def download(url, dest, *, repeat=True, **kwargs):
        asked.append((url, repeat))
        raise transfer.DownloadError(f"could not download {url}")
    monkeypatch.setattr(transfer, "download", download)

    assert fetchfile.fetch(name="plain") == 1

    assert asked == [(PRIMARY, False), (FIRST, False), (SECOND, True)]


def test_a_primary_that_delivers_asks_no_mirror_and_warns_of_none(mirrored, capsys):
    calls, wire = mirrored
    wire.update({PRIMARY: ARCHIVE, FIRST: ARCHIVE})

    assert fetchfile.fetch(name="plain") == 0

    assert calls == [PRIMARY]
    out = capsys.readouterr().out
    assert f"fetched build/dist/plain.bin from {PRIMARY}" in out
    assert "stepped in" not in out


def test_the_mirrors_are_asked_in_order_and_the_one_that_delivers_is_named_in_a_warning(product, mirrored, capsys):
    calls, wire = mirrored
    wire[SECOND] = ARCHIVE

    assert fetchfile.fetch(name="plain") == 0

    assert calls == [PRIMARY, FIRST, SECOND]
    assert (product / "build/dist/plain.bin").read_bytes() == ARCHIVE
    out = capsys.readouterr().out
    warned = [line for line in out.splitlines() if "stepped in" in line]
    assert len(warned) == 1 and f"the mirror {SECOND} stepped in, because {PRIMARY} and {FIRST} did not deliver" in warned[0]
    assert "404" in out and f"fetched build/dist/plain.bin from {SECOND}" in out


def test_no_source_delivering_is_red_and_names_every_one(product, mirrored, capsys):
    calls, _ = mirrored

    assert fetchfile.fetch(name="plain") == 1

    assert calls == [PRIMARY, FIRST, SECOND]
    err = capsys.readouterr().err
    assert "none of the 3 declared sources delivered it" in err
    assert all(f"could not download {url}" in err for url in calls)
    assert not (product / "build/dist/plain.bin").exists()


@pytest.mark.parametrize("sender,asked", [(PRIMARY, [PRIMARY]), (FIRST, [PRIMARY, FIRST])])
def test_a_source_that_sends_another_file_is_red_and_no_mirror_covers_it(product, mirrored, capsys, sender, asked):
    """Other bytes under a declared url are a finding, so a mirror that has the right ones does not turn it green."""
    calls, wire = mirrored
    wire.update({sender: b"something else", SECOND: ARCHIVE})

    assert fetchfile.fetch(name="plain") == 1

    assert calls == asked
    err = capsys.readouterr().err
    assert f"{sender} sent a file with sha256 {hashlib.sha256(b'something else').hexdigest()}" in err
    assert "not asked: " in err and SECOND in err
    assert not (product / "build/dist/plain.bin").exists()


def test_a_file_a_mirror_delivered_is_a_hit_in_the_tree_and_in_the_cache(product, mirrored, cache, capsys):
    calls, wire = mirrored
    wire[FIRST] = ARCHIVE
    assert fetchfile.fetch(name="plain") == 0
    assert (cache / SHA / "plain.bin.url").read_text(encoding="utf-8") == f"{FIRST}\n"
    calls.clear()
    capsys.readouterr()

    # act: once with the file in the tree, then twice after a `clean`, the second reading the restored record
    assert fetchfile.fetch(name="plain") == 0
    assert f"from {FIRST}; nothing to fetch" in capsys.readouterr().out
    (product / "build/dist/plain.bin").unlink()
    (product / "build/dist/plain.bin.url").unlink()
    assert fetchfile.fetch(name="plain") == 0
    assert f"fetched there from {FIRST}" in capsys.readouterr().out
    assert fetchfile.fetch(name="plain") == 0
    assert f"from {FIRST}; nothing to fetch" in capsys.readouterr().out

    assert calls == []


def test_a_file_from_a_mirror_the_entry_no_longer_names_is_fetched_again(product, mirrored):
    calls, wire = mirrored
    wire[FIRST] = ARCHIVE
    assert fetchfile.fetch(name="plain") == 0
    manifest = product / "demo.yaml"
    manifest.write_text(manifest.read_text(encoding="utf-8").replace(f"[{FIRST}, ", "["), encoding="utf-8")
    wire[PRIMARY] = ARCHIVE
    calls.clear()

    assert fetchfile.fetch(name="plain") == 0

    assert calls == [PRIMARY]


def test_a_mirror_takes_the_version_the_url_takes(product, mirrored):
    calls, wire = mirrored
    manifest = product / "demo.yaml"
    manifest.write_text(manifest.read_text(encoding="utf-8").replace(
        "    version_from:", "    mirrors: ['https://m.example.net/{version}/gradle.zip']\n    version_from:"),
        encoding="utf-8")
    wire["https://m.example.net/9.7.1/gradle.zip"] = ARCHIVE

    assert fetchfile.fetch(name="gradle-dist") == 0

    assert calls[-1] == "https://m.example.net/9.7.1/gradle.zip"


# --- a mirror in the product's own release (si#1299) ----------------------------------------------------

ASSET = "https://github.com/o/own/releases/download/tool-1/plain.bin"
API_ASSET = "https://api.github.com/repos/o/own/releases/assets/7"


def _refused(url, cause):
    """What `fetch.download` raises for `cause`."""
    raise transfer.DownloadError(f"could not download {url}: {type(cause).__name__}: {cause}") from cause


@pytest.fixture
def released(product, monkeypatch):
    """`plain` mirrored in the release `tool-1` of the private `o/own`, which this product is: the browser url answers
    404 whoever asks, as measured. `sent` records each download with its headers, `asked` each repository asked."""
    manifest = product / "demo.yaml"
    manifest.write_text(manifest.read_text(encoding="utf-8").replace(
        f"    url: {PRIMARY}\n", f"    url: {PRIMARY}\n    mirrors: ['{ASSET}']\n"), encoding="utf-8")
    for name in ("GITHUB_REPOSITORY", "GITHUB_API_URL"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(fetchfile.gitops, "origin_url", lambda: "git@github.com:o/own.git")
    monkeypatch.setattr(fetchfile.githubpackages, "token", lambda: "t0k")
    state = SimpleNamespace(sent=[], asked=[], tag="tool-1", held=[SimpleNamespace(name="plain.bin", url=API_ASSET)])

    def download(url, dest, *, headers=None, **kwargs):
        state.sent.append((url, headers))
        if url != API_ASSET:
            _refused(url, HTTPError(url, 404, "Not Found", Message(), None))
        dest.write_bytes(ARCHIVE)
        return dest

    monkeypatch.setattr(transfer, "download", download)
    monkeypatch.setattr(github, "other", lambda name, token, api="": state.asked.append((name, token)) or name)
    monkeypatch.setattr(github, "published", lambda repo, tag: tag if tag == state.tag else None)
    monkeypatch.setattr(github, "assets", lambda release: state.held)
    return state


def test_a_mirror_in_the_products_own_release_is_read_through_the_api_with_the_token(product, released, cache, capsys):
    assert fetchfile.fetch(name="plain") == 0

    # assert: the token goes with the asset's API url and with nothing else, and the record is the manifest's url
    assert released.sent == [(PRIMARY, None), (API_ASSET, {"Accept": "application/octet-stream",
                                                           "Authorization": "token t0k"})]
    assert released.asked == [("o/own", "t0k")]
    assert (cache / SHA / "plain.bin.url").read_text(encoding="utf-8") == f"{ASSET}\n"
    out = capsys.readouterr()
    assert f"the mirror {ASSET} stepped in" in out.out and "t0k" not in out.out + out.err


@pytest.mark.parametrize("origin,environ,said", [
    ("git@github.com:o/fork.git", {}, "this product's repository is o/fork, not o/own"),
    ("git@github.com:o/own.git", {"GITHUB_REPOSITORY": "o/fork"}, "this product's repository is o/fork, not o/own"),
    ("git@github.com:o/own.git", {"GITHUB_API_URL": "https://ghe.example.org/api/v3"},
     "this run's GitHub is https://ghe.example.org/api/v3"),
    ("", {}, "whether o/own is this product's repository is unknown"),
])
def test_a_mirror_in_another_repository_gets_no_token_and_the_token_is_not_even_read(released, monkeypatch, capsys,
                                                                                     origin, environ, said):
    monkeypatch.setattr(fetchfile.gitops, "origin_url", lambda: origin)
    monkeypatch.setattr(fetchfile.githubpackages, "token", lambda: pytest.fail("the token was read"))
    for name, value in environ.items():
        monkeypatch.setenv(name, value)

    assert fetchfile.fetch(name="plain") == 1

    assert released.asked == [] and released.sent == [(PRIMARY, None), (ASSET, None)]
    err = capsys.readouterr().err
    assert "asked without a token" in err and said in err


def test_the_runs_repository_wins_over_origin(released, monkeypatch):
    monkeypatch.setattr(fetchfile.gitops, "origin_url", lambda: "git@github.com:o/fork.git")
    monkeypatch.setenv("GITHUB_REPOSITORY", "O/Own")

    assert fetchfile.fetch(name="plain") == 0


def test_the_products_own_release_as_url_gets_no_token(product, released, monkeypatch):
    """The decision is for a mirror; `url:` is asked as every kernel before asked it."""
    manifest = product / "demo.yaml"
    manifest.write_text(manifest.read_text(encoding="utf-8").replace(f"    url: {PRIMARY}\n", f"    url: {ASSET}\n")
                        .replace(f"mirrors: ['{ASSET}']", f"mirrors: ['{FIRST}']"), encoding="utf-8")

    assert fetchfile.fetch(name="plain") == 1

    assert released.asked == [] and released.sent == [(ASSET, None), (FIRST, None)]


def test_no_token_says_what_is_missing_and_not_that_the_mirror_is_gone(released, monkeypatch, capsys):
    def none():
        raise fetchfile.githubpackages.PackageError("no GitHub token: run `gh auth login`")
    monkeypatch.setattr(fetchfile.githubpackages, "token", none)

    assert fetchfile.fetch(name="plain") == 1

    err = capsys.readouterr().err
    assert "asked without a token" in err and "no GitHub token: run `gh auth login`" in err


def test_a_toolchain_reader_reads_no_token_and_says_that_build_fetch_comes_first(released, monkeypatch, capsys):
    monkeypatch.setattr(fetchfile.githubpackages, "token", lambda: pytest.fail("the token was read"))

    assert fetchfile.without_token("plain", "build:compile") == 1

    assert released.asked == [] and released.sent == [(PRIMARY, None), (ASSET, None)]
    err = capsys.readouterr().err
    assert "`build:compile` runs the product's build in the same step" in err
    assert "Run `build:fetch` for 'plain' before it" in err


@pytest.mark.parametrize("cleaned", [False, True])
def test_a_file_build_fetch_left_is_a_hit_for_a_toolchain_reader(product, released, cleaned):
    """In place (a leaf before it in the job) and, after a `clean`, from the download cache."""
    assert fetchfile.fetch(name="plain") == 0
    if cleaned:
        (product / "build/dist/plain.bin").unlink()
        (product / "build/dist/plain.bin.url").unlink()
    released.sent.clear()

    assert fetchfile.without_token("plain", "build:compile") == 0

    assert released.sent == []
    assert (product / "build/dist/plain.bin").read_bytes() == ARCHIVE


@pytest.mark.parametrize("change,said", [
    ({"tag": "other"}, "it has no published release tool-1"),
    ({"held": []}, "carries no plain.bin (it carries nothing)"),
    ({"held": [SimpleNamespace(name="plain.bin", url="https://elsewhere.example.org/7")]}, "no token is sent there"),
])
def test_an_asset_the_release_does_not_serve_is_red_and_says_which_part_is_missing(released, capsys, change, said):
    vars(released).update(change)

    assert fetchfile.fetch(name="plain") == 1

    assert released.sent == [(PRIMARY, None)]
    assert said in capsys.readouterr().err


def _mirror_is(product, url):
    manifest = product / "demo.yaml"
    manifest.write_text(manifest.read_text(encoding="utf-8").replace(ASSET, url), encoding="utf-8")


@pytest.mark.parametrize("url", ["https://www.github.com/o/own/releases/download/tool-1/plain.bin", f"{ASSET}?raw=1",
                                 "https://github.com/o/own/releases/latest/download/plain.bin", API_ASSET + "0"])
def test_a_github_url_that_is_not_quite_an_assets_gets_no_token_and_its_404_says_which_form_does(
        product, released, monkeypatch, capsys, url):
    monkeypatch.setattr(fetchfile.githubpackages, "token", lambda: pytest.fail("the token was read"))
    _mirror_is(product, url)

    assert fetchfile.fetch(name="plain") == 1

    assert released.sent == [(PRIMARY, None), (url, None)]
    err = capsys.readouterr().err
    assert "asked without a token" in err
    assert "https://github.com/<owner>/<repo>/releases/download/<tag>/<name>" in err


def test_a_404_from_a_host_that_only_looks_like_github_says_nothing_about_tokens(product, released, capsys):
    _mirror_is(product, "https://github.com.example.org/o/own/releases/download/tool-1/plain.bin")

    assert fetchfile.fetch(name="plain") == 1

    assert "token" not in capsys.readouterr().err


def test_the_case_of_scheme_and_host_does_not_matter(product, released):
    _mirror_is(product, ASSET.replace("https://github.com", "HTTPS://GitHub.com"))

    assert fetchfile.fetch(name="plain") == 0

    assert released.asked == [("o/own", "t0k")]


@pytest.mark.parametrize("cause", [HTTPError(ASSET, 503, "Unavailable", Message(), None), TimeoutError("timed out")])
def test_the_hint_about_a_private_asset_stands_on_a_404_only(released, monkeypatch, capsys, cause):
    monkeypatch.setattr(fetchfile.gitops, "origin_url", lambda: "git@github.com:o/fork.git")
    monkeypatch.setattr(transfer, "download", lambda url, dest, **kwargs: _refused(url, cause))

    assert fetchfile.fetch(name="plain") == 1

    err = capsys.readouterr().err
    assert type(cause).__name__ in err and "asked without a token" not in err


@pytest.mark.parametrize("fault", [transfer.LocalFault("could not download x: OSError: No space left on device"),
                                   PermissionError(13, "Permission denied")])
@pytest.mark.parametrize("at", [0, 1])
def test_a_fault_of_this_machine_is_red_at_once_and_asks_no_other_source(product, mirrored, monkeypatch, capsys, fault,
                                                                        at):
    calls: list[str] = []

    def download(url, dest, **kwargs):
        calls.append(url)
        if len(calls) > at:
            raise fault
        raise transfer.DownloadError(f"could not download {url}: 404")
    monkeypatch.setattr(transfer, "download", download)

    assert fetchfile.fetch(name="plain") == 1

    assert calls == [PRIMARY, FIRST, SECOND][:at + 1]
    err = capsys.readouterr().err
    assert str(fault) in err and "this machine could not write the file" in err


def test_a_fault_of_this_machine_while_the_asset_is_read_with_the_token_stays_one(released, monkeypatch, capsys):
    plain = transfer.download

    def download(url, dest, **kwargs):
        if url == API_ASSET:
            raise transfer.LocalFault("could not download it: OSError: No space left on device")
        return plain(url, dest, **kwargs)
    monkeypatch.setattr(transfer, "download", download)

    assert fetchfile.fetch(name="plain") == 1

    assert "this machine could not write the file" in capsys.readouterr().err


def test_github_not_answering_is_a_source_that_does_not_deliver(released, monkeypatch, capsys):
    def unanswered(name, token, api=""):
        raise github.Unanswered("could not reach https://api.github.com")
    monkeypatch.setattr(github, "other", unanswered)

    assert fetchfile.fetch(name="plain") == 1

    assert f"could not download {ASSET}: could not reach https://api.github.com" in capsys.readouterr().err


@pytest.mark.parametrize("url,expected", [
    (ASSET, ("o/own", "tool-1", "plain.bin")),
    ("https://github.com/o/r.x/releases/download/a%2Fb/c%20d", ("o/r.x", "a/b", "c d")),
    ("https://github.com/o/r/releases/download/a/b/c", ("o/r", "a/b", "c")),
    ("HTTPS://GitHub.COM/O/r/releases/download/A/C", ("O/r", "A", "C")),
    ("https://github.com/o/r/Releases/download/a/c", None),
    ("https://github.com/o/r/releases/download/..%2F..%2F..%2Fx/c", None),
    ("https://github.com/o/../releases/download/a/c", None),
    ("https://github.com/o/r/releases/download/a/b%2F..%2Fc", None),
    ("https://github.com/o/r/releases/download/a/c?x=1", None),
    ("https://github.com/o/r/releases/latest/download/c", None),
    ("https://github.com@evil.example/o/r/releases/download/a/c", None),
    ("https://github.com:444/o/r/releases/download/a/c", None),
    ("http://github.com/o/r/releases/download/a/c", None),
])
def test_only_a_release_asset_of_github_com_is_read_as_one(url, expected):
    assert artifactsection.release_asset(url) == expected


# --- the release of another repository, read with a named secret (si#1057) --------------------------------

OTHER = "https://github.com/o/n/releases/download/v1/plain.bin"
OTHER_API = "https://api.github.com/repos/o/n/releases/assets/9"
NAMED = "TOOLS_TOKEN"
NAMED_VALUE = "named-t0k"


@pytest.fixture
def foreign(product, released, monkeypatch):
    """`plain` in the release `v1` of the private `o/n`, which this product is not, read with `TOOLS_TOKEN`."""
    manifest = product / "demo.yaml"
    manifest.write_text(manifest.read_text(encoding="utf-8").replace(
        f"    url: {PRIMARY}\n    mirrors: ['{ASSET}']\n", f"    url: {OTHER}\n    token_from: {NAMED}\n"),
        encoding="utf-8")
    monkeypatch.setattr(fetchfile.githubpackages, "token", lambda: pytest.fail("the run's token was read"))
    monkeypatch.setenv(NAMED, f"{NAMED_VALUE}\n")
    monkeypatch.delenv(secrets.ACTIONS_ENV, raising=False)
    released.tag, released.held = "v1", [SimpleNamespace(name="plain.bin", url=OTHER_API)]

    def download(url, dest, *, headers=None, **kwargs):
        released.sent.append((url, headers))
        if url != OTHER_API:
            _refused(url, HTTPError(url, 404, "Not Found", Message(), None))
        dest.write_bytes(ARCHIVE)
        return dest

    monkeypatch.setattr(transfer, "download", download)
    yield released
    secrets.reset()


def _with_mirror(product, mirror):
    manifest = product / "demo.yaml"
    manifest.write_text(manifest.read_text(encoding="utf-8").replace(
        f"    token_from: {NAMED}\n", f"    token_from: {NAMED}\n    mirrors: ['{mirror}']\n"), encoding="utf-8")


def test_an_asset_of_another_repository_is_read_through_the_api_with_the_named_token(foreign, cache, capsys):
    assert fetchfile.fetch(name="plain") == 0

    # assert: the token goes with the asset's API url and with nothing else, and no line shows it
    assert foreign.asked == [("o/n", NAMED_VALUE)]
    assert foreign.sent == [(OTHER_API, {"Accept": "application/octet-stream",
                                         "Authorization": f"token {NAMED_VALUE}"})]
    assert (cache / SHA / "plain.bin.url").read_text(encoding="utf-8") == f"{OTHER}\n"
    assert secrets.role(NAMED) == secrets.SECRET and secrets.redact(NAMED_VALUE) == secrets.MASK
    out = capsys.readouterr()
    assert NAMED_VALUE not in out.out + out.err


def test_an_asset_read_with_a_token_is_asked_for_once_while_a_mirror_follows(product, foreign, monkeypatch):
    _with_mirror(product, FIRST)
    asked = []

    def download(url, dest, *, repeat=True, **kwargs):
        asked.append((url, repeat))
        raise transfer.DownloadError(f"could not download {url}")
    monkeypatch.setattr(transfer, "download", download)

    assert fetchfile.fetch(name="plain") == 1

    assert asked == [(OTHER_API, False), (FIRST, True)]


def test_the_named_token_goes_to_github_com_whatever_api_the_run_names(foreign, monkeypatch):
    asked = []
    monkeypatch.setenv("GITHUB_API_URL", "https://ghe.example.org/api/v3")
    monkeypatch.setattr(github, "other", lambda name, token, api="": asked.append(api) or name)

    assert fetchfile.fetch(name="plain") == 0

    assert asked == ["https://api.github.com"]


@pytest.mark.parametrize("mirror", ["https://github.com/o/n/releases/download/v1/second.bin",
                                    "https://github.com/o/third/releases/download/v1/plain.bin",
                                    "https://mirror.example.org/plain.bin"])
def test_no_mirror_of_the_entry_gets_the_named_token(product, foreign, mirror):
    _with_mirror(product, mirror)
    foreign.held = []

    assert fetchfile.fetch(name="plain") == 1

    assert foreign.asked == [("o/n", NAMED_VALUE)] and foreign.sent == [(mirror, None)]


def test_a_mirror_in_the_products_own_release_gets_the_runs_token_and_not_the_named_one(product, foreign, monkeypatch):
    _with_mirror(product, ASSET)
    monkeypatch.setattr(fetchfile.githubpackages, "token", lambda: "t0k")
    foreign.held = []

    assert fetchfile.fetch(name="plain") == 1

    assert foreign.asked == [("o/n", NAMED_VALUE), ("o/own", "t0k")]


@pytest.mark.parametrize("actions", [False, True])
def test_a_named_token_that_is_not_set_is_named_with_what_it_must_be_allowed_to_read(foreign, monkeypatch, capsys,
                                                                                     actions):
    monkeypatch.delenv(NAMED)
    monkeypatch.setenv(secrets.ACTIONS_ENV, str(actions).lower())

    assert fetchfile.fetch(name="plain") == 1

    assert foreign.asked == [] and foreign.sent == [(OTHER, None)]
    err = capsys.readouterr().err
    assert "asked without a token" in err and f"{NAMED} is not set" in err and "read the contents of o/n" in err
    assert ("Dependabot" in err) is actions


def test_an_asset_that_is_public_is_delivered_without_the_named_token(foreign, monkeypatch):
    monkeypatch.delenv(NAMED)
    monkeypatch.setattr(transfer, "download", lambda url, dest, **kwargs: dest.write_bytes(ARCHIVE))

    assert fetchfile.fetch(name="plain") == 0


def test_a_toolchain_reader_does_not_read_the_named_token(foreign, capsys):
    assert fetchfile.without_token("plain", "build:compile") == 1

    assert foreign.asked == [] and foreign.sent == [(OTHER, None)]
    assert secrets.role(NAMED) == secrets.PLAIN    # nobody read it
    assert "Run `build:fetch` for 'plain' before it" in capsys.readouterr().err


def test_an_asset_github_names_in_another_repository_gets_no_token(foreign, capsys):
    """A repository that was renamed or moved: the manifest says which one the token is for."""
    foreign.held = [SimpleNamespace(name="plain.bin", url="https://api.github.com/repos/p/n/releases/assets/9")]

    assert fetchfile.fetch(name="plain") == 1

    assert foreign.sent == [] and "no token is sent there" in capsys.readouterr().err


@pytest.fixture
def github_over_http(product, monkeypatch):
    """The same product against real HTTP on this machine: `githubstandin` as the API, which redirects an asset to a
    storage of its own, with the real client and the real download. THE LIMIT: no private asset of another repository
    on github.com was read, for want of one; the redirect is what si#900 and si#1299 measured there."""
    stored = []

    class Storage(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            stored.append(self.headers.get("Authorization"))
            self.send_response(200)
            self.send_header("Content-Length", str(len(ARCHIVE)))
            self.end_headers()
            self.wfile.write(ARCHIVE)

    storage = ThreadingHTTPServer(("127.0.0.1", 0), Storage)
    threading.Thread(target=storage.serve_forever, daemon=True).start()
    shared = githubstandin.state(releases=[githubstandin.release(1, "v1", draft=False)],
                                 storage=f"http://127.0.0.1:{storage.server_address[1]}/signed",
                                 assets=[{"id": 9, "release_id": 1, "name": "plain.bin"}])
    base, stop = githubstandin.serve(shared)
    manifest = product / "demo.yaml"
    manifest.write_text(manifest.read_text(encoding="utf-8").replace(
        "    url: https://example.org/plain.bin\n", f"    url: {OTHER}\n    token_from: {NAMED}\n"), encoding="utf-8")
    monkeypatch.setenv(NAMED, NAMED_VALUE)
    monkeypatch.setattr(fetchfile, "GITHUB_API", base)
    monkeypatch.setattr(transfer, "ALLOWED_SCHEMES", frozenset({"https", "http"}))
    yield SimpleNamespace(stored=stored, shared=shared)
    stop()
    storage.shutdown()
    storage.server_close()
    secrets.reset()


def test_over_real_http_the_token_reaches_the_api_and_not_the_storage_it_redirects_to(product, github_over_http,
                                                                                      capsys):
    assert fetchfile.fetch(name="plain") == 0

    assert (product / "build/dist/plain.bin").read_bytes() == ARCHIVE
    assert github_over_http.stored == [None]
    assert set(github_over_http.shared["auth"]) == {f"token {NAMED_VALUE}"}
    assert NAMED_VALUE not in "".join(capsys.readouterr())


@pytest.mark.parametrize("change,said", [
    ({"repo": None}, "answers 404 for the repository o/n: it does not exist there, or the token"),
    ({"releases": []}, "the token sees o/n, and it has no published release v1"),
    ({"assets": []}, "release v1 of o/n carries no plain.bin (it carries nothing)"),
    ({"fail": {("GET", "/repos/o/n"): 401}}, "refused the repository o/n"),
])
def test_over_real_http_a_missing_asset_and_an_unseen_repository_are_two_answers(github_over_http, capsys, change, said):
    github_over_http.shared.update(change)

    assert fetchfile.fetch(name="plain") == 1

    err = capsys.readouterr().err
    assert said in err and f"the token in {NAMED}" in err and "Contents" in err
    assert github_over_http.stored == [] and NAMED_VALUE not in err


@pytest.mark.parametrize("body,fragment", [
    ({"url": "https://example.org/f.zip"}, "`token_from:` is for a release asset on github.com"),
    ({"url": "https://ghe.example.org/o/n/releases/download/v1/f.zip"}, "is for a release asset on github.com"),
    ({"url": "https://github.com/o/n/releases/latest/download/f.zip"}, "is for a release asset on github.com"),
    ({"url": None}, "is for a release asset on github.com"),
    ({"token_from": "no name"}, "is not the name of a variable"),
    ({"token_from": "${{ secrets.X }}"}, "is not the name of a variable"),
    ({"token_from": "ghp_0123456789abcdef"}, "is not the name of a variable"),
    ({"token_from": "github_pat_0123456789abcdef"}, "is not the name of a variable"),
])
def test_a_token_from_that_could_reach_nothing_is_refused_at_load(body, fragment):
    entry = {"kind": "file", "path": "build/f.zip", "url": OTHER, "sha256": SHA, "token_from": NAMED, **body}
    text = yaml.safe_dump({"product": "demo", "words": 2, "artifacts": {"f": {k: v for k, v in entry.items() if v is not None}}})

    with pytest.raises(ValueError, match=re.escape(fragment)) as refused:
        manifest_mod.load(text, catalogue=catalogue.load(), manifest_path="demo.yaml")

    assert "demo.yaml: 'artifacts.f'" in str(refused.value)
    assert "0123456789abcdef" not in str(refused.value)    # a value written in the name's place is not repeated


# --- `executable:` (si#1371) ------------------------------------------------------------------------------

def _runs(path: Path) -> bool:
    """Whether everybody who may read the file may run it, and nobody else may."""
    mode = stat.S_IMODE(path.stat().st_mode)
    return mode & 0o111 == (mode & 0o444) >> 2


@pytest.fixture
def program(product):
    text = _MANIFEST.replace("    url: https://example.org/plain.bin\n",
                             "    url: https://example.org/plain.bin\n    executable: true\n")
    (product / "demo.yaml").write_text(text, encoding="utf-8")
    return product / "build/dist/plain.bin"


def test_a_file_declared_executable_is_so_after_a_download_a_cache_hit_and_a_file_in_place(program, served, monkeypatch):
    # act / assert: downloaded
    assert fetchfile.fetch(name="plain") == 0
    assert _runs(program)

    # act / assert: in place, where an earlier run without the key left it
    _no_network(monkeypatch)
    program.chmod(0o640)
    assert fetchfile.fetch(name="plain") == 0
    assert stat.S_IMODE(program.stat().st_mode) == 0o750

    # act / assert: from the download cache
    program.unlink()
    assert fetchfile.fetch(name="plain") == 0
    assert _runs(program)


def test_the_cache_entry_of_an_executable_file_stays_as_it_was(program, served, cache):
    # act
    assert fetchfile.fetch(name="plain") == 0

    # assert: an entry of the same file without the key is restored without the bit
    assert stat.S_IMODE((cache / SHA / "plain.bin").stat().st_mode) & 0o111 == 0


@pytest.mark.parametrize("written", ["", "    executable: false\n"])
def test_a_file_not_declared_executable_keeps_its_mode(product, served, written):
    # arrange
    text = _MANIFEST.replace("    url: https://example.org/plain.bin\n", "    url: https://example.org/plain.bin\n" + written)
    (product / "demo.yaml").write_text(text, encoding="utf-8")

    # act
    assert fetchfile.fetch(name="plain") == 0

    # assert
    assert stat.S_IMODE((product / "build/dist/plain.bin").stat().st_mode) & 0o111 == 0


@pytest.mark.parametrize("body,fragment", [
    ({"executable": "yes"}, "'executable' must be true or false"),
    ({"executable": 1}, "'executable' must be true or false"),
    ({"executable": True, "url": None}, "`executable:` is read by `build:fetch`"),
])
def test_an_executable_that_says_nothing_is_refused_at_load(body, fragment):
    entry = {"kind": "file", "path": "build/f", "url": "https://example.org/f", "sha256": SHA, **body}
    text = yaml.safe_dump({"product": "demo", "words": 2, "artifacts": {"f": {k: v for k, v in entry.items() if v is not None}}})

    with pytest.raises(ValueError, match=re.escape(fragment)) as refused:
        manifest_mod.load(text, catalogue=catalogue.load(), manifest_path="demo.yaml")

    assert "demo.yaml: 'artifacts.f'" in str(refused.value)


# --- the named secret's way to the step (si#1057) ---------------------------------------------------------

_TWO = f"""\
product: demo
words: 2
artifacts:
  tool: {{ kind: file, path: build/t, url: "{OTHER}", sha256: {SHA}, token_from: {NAMED} }}
  more: {{ kind: file, path: build/m, url: "{OTHER}2", sha256: {SHA}, token_from: DEMO_TOKEN }}
  open: {{ kind: file, path: build/o, url: "https://e.org/o", sha256: {SHA} }}
ci:
  build:
    tasks:
      tool: {{ command: "build:fetch", with: {{ name: tool }} }}
      more: {{ command: "build:fetch", produces: {{ file: more }} }}
      open: {{ command: "build:fetch", with: {{ name: open }} }}
      any: {{ command: "build:fetch", ci: {{ skip: by hand }} }}
"""


def test_a_fetch_command_is_handed_the_secret_its_own_entry_names():
    commands = manifest_mod.load(_TWO, catalogue=catalogue.load(), manifest_path="demo.yaml").tasks["build"]

    assert {name: spec.env_pass for name, spec in commands.items() if spec.command == "build:fetch"} == {
        "tool": (NAMED,), "more": ("DEMO_TOKEN",), "open": (),
        # which file is said when it is typed, so any of them may be the one
        "any": (NAMED, "DEMO_TOKEN")}


@pytest.mark.parametrize("commands,expected", [
    (_TWO, (NAMED, "DEMO_TOKEN")),
    (_TWO.split("ci:")[0], ()),
    (_TWO.replace("DEMO_TOKEN", "GH_TOKEN"), (NAMED,)),    # every launcher forwards it, and other commands read it
])
def test_the_launchers_list_carries_the_named_secrets_where_a_command_fetches(commands, expected):
    document = yaml.safe_load(commands)

    assert launcherenv.declared(document, derive=lambda task: deploy.variables_read(document, task)) == expected
    assert set(deploy.variable_roles(document, "build:fetch").values()) == {secrets.SECRET}


def test_a_command_that_fetches_a_public_file_adds_nothing_to_the_generated_module():
    text = _TWO.replace(f", token_from: {NAMED}", "").replace(", token_from: DEMO_TOKEN", "")

    rendered = taskgen.render(manifest_mod.load(text, catalogue=catalogue.load(), manifest_path="demo.yaml"),
                              source="demo.yaml", product="demo")

    assert "_launcherenv" not in rendered


# --- the download cache (si#600) ----------------------------------------------------------------------

def _no_network(monkeypatch):
    """A download that fails, so a green run proves the bytes came from somewhere else."""
    def broken(url, dest, **kwargs):
        raise transfer.DownloadError(f"could not download {url}: the test has no network")
    monkeypatch.setattr(transfer, "download", broken)


def _cached(cache, body=ARCHIVE, name="plain.bin", url="https://example.org/plain.bin"):
    entry = cache / SHA / name
    entry.parent.mkdir(parents=True, exist_ok=True)
    entry.write_bytes(body)
    if url:
        entry.with_name(name + fetchfile.SOURCE).write_text(f"{url}\n", encoding="utf-8")
    return entry


def test_a_file_in_the_cache_is_restored_without_a_download_and_says_so(product, cache, monkeypatch, capsys):
    # arrange
    _cached(cache)
    _no_network(monkeypatch)

    # act
    rc = fetchfile.fetch(name="plain")

    # assert: green with no network, the bytes in place, nothing staged left beside them, and the line
    # says where they came from
    assert rc == 0
    assert (product / "build/dist/plain.bin").read_bytes() == ARCHIVE
    assert sorted(p.name for p in (product / "build/dist").iterdir()) == ["plain.bin", "plain.bin.url"]
    assert "from the download cache" in capsys.readouterr().out


def test_a_cache_entry_with_no_recorded_url_is_a_miss(product, served, cache, capsys):
    # arrange (si#493): an entry an earlier kernel stored, with no record of the url it came from
    calls, _ = served
    _cached(cache, url="")

    # act
    rc = fetchfile.fetch(name="plain")

    # assert: downloaded, and the entry now carries the record
    assert rc == 0
    assert calls == ["https://example.org/plain.bin"]
    assert "no recorded url" in capsys.readouterr().out
    assert (cache / SHA / "plain.bin.url").read_text(encoding="utf-8") == "https://example.org/plain.bin\n"


def test_a_miss_downloads_and_leaves_the_file_in_the_cache_under_its_sha256(product, served, cache, capsys):
    # arrange
    calls, _ = served

    # act
    rc = fetchfile.fetch(name="plain")

    # assert: one download, the cache holds the verified bytes under <sha256>/<file name>, no partial left
    assert rc == 0
    assert len(calls) == 1
    assert (cache / SHA / "plain.bin").read_bytes() == ARCHIVE
    assert sorted(p.name for p in (cache / SHA).iterdir()) == ["plain.bin", "plain.bin.url"]
    out = capsys.readouterr().out
    assert "fetched build/dist/plain.bin" in out
    assert "stored in the download cache" in out


def test_the_second_fetch_after_a_miss_needs_no_network(product, served, monkeypatch):
    # arrange: the first run fills the cache, then the tree loses the file and the network goes away
    assert fetchfile.fetch(name="plain") == 0
    (product / "build/dist/plain.bin").unlink()
    _no_network(monkeypatch)

    # act
    rc = fetchfile.fetch(name="plain")

    # assert
    assert rc == 0
    assert (product / "build/dist/plain.bin").read_bytes() == ARCHIVE


def test_a_cached_file_with_the_wrong_sha256_is_refused_replaced_and_treated_as_a_miss(product, served, cache,
                                                                                      capsys):
    # arrange: the cache holds other bytes under the declared checksum - a torn copy, or a tampered one
    calls, _ = served
    entry = _cached(cache, b"not what the checksum says")

    # act
    rc = fetchfile.fetch(name="plain")

    # assert: downloaded, the tree holds the verified bytes, the cache entry now does too, and it was said
    assert rc == 0
    assert len(calls) == 1
    assert (product / "build/dist/plain.bin").read_bytes() == ARCHIVE
    assert entry.read_bytes() == ARCHIVE
    out = capsys.readouterr().out
    assert "the download cache holds" in out
    assert hashlib.sha256(b"not what the checksum says").hexdigest() in out


def test_a_cache_that_cannot_be_written_is_a_warning_and_the_fetch_stays_green(product, served, tmp_path,
                                                                               monkeypatch, capsys):
    # arrange: the cache path is a regular file, so no directory can be made under it - unwritable for
    # root as well, which a chmod would not be
    blocker = tmp_path / "not-a-directory"
    blocker.write_text("x", encoding="utf-8")
    monkeypatch.setenv(fetchfile.CACHE_ENV, str(blocker))

    # act
    rc = fetchfile.fetch(name="plain")

    # assert: only the fetch decides rc; the cache fault is its own line, distinguishable from a clean fetch
    assert rc == 0
    assert (product / "build/dist/plain.bin").read_bytes() == ARCHIVE
    out = capsys.readouterr().out
    assert "cache not written:" in out
    assert "stored in the download cache" not in out


def test_a_cache_entry_that_cannot_be_read_is_a_miss_not_a_failure(product, served, cache, monkeypatch, capsys):
    # arrange: the entry exists and copying it fails
    calls, _ = served
    _cached(cache)
    real = fetchfile.shutil.copyfile

    def failing(src, dst, *args, **kwargs):
        if str(src).startswith(str(cache)):
            raise PermissionError(13, "Permission denied", str(src))
        return real(src, dst, *args, **kwargs)
    monkeypatch.setattr(fetchfile.shutil, "copyfile", failing)

    # act
    rc = fetchfile.fetch(name="plain")

    # assert
    assert rc == 0
    assert len(calls) == 1
    assert (product / "build/dist/plain.bin").read_bytes() == ARCHIVE
    assert sorted(p.name for p in (product / "build/dist").iterdir()) == ["plain.bin", "plain.bin.url"]
    assert "could not be read" in capsys.readouterr().out


def test_off_touches_no_cache_anywhere_and_says_the_cache_is_off(product, served, tmp_path, monkeypatch, capsys):
    # arrange: every place the chain could otherwise resolve to is a directory this test can watch
    monkeypatch.setenv(fetchfile.CACHE_ENV, "off")
    monkeypatch.setenv("RUNNER_TOOL_CACHE", str(tmp_path / "runner"))
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "xdg"))
    monkeypatch.setenv("HOME", str(tmp_path / "home"))

    # act
    rc = fetchfile.fetch(name="plain")

    # assert
    assert rc == 0
    for name in ("runner", "xdg", "home", "cache", "off"):
        assert not (tmp_path / name).exists(), name
    assert not (product / "off").exists()
    out = capsys.readouterr().out
    assert "download cache is off" in out


def test_off_does_not_read_the_cache_either(product, cache, monkeypatch):
    # arrange: a valid entry sits where the chain would look, and the network is gone
    _cached(cache)
    monkeypatch.setenv(fetchfile.CACHE_ENV, "off")
    _no_network(monkeypatch)

    # act / assert: off means off - the run downloads, and here that fails
    assert fetchfile.fetch(name="plain") == 1


def test_a_restored_file_a_fetched_file_and_a_plain_open_have_the_same_mode(product, monkeypatch):
    # arrange: BuildKit keys a layer on the file mode too (firn, si#600), so a restore and a download must
    # not differ - and si#497 decided both take the mode a plain open() gives, under a known umask. The
    # download is the REAL `transfer.download`, staging and rename included; only the wire is replaced.
    class Wire(io.BytesIO):
        url = "https://example.org/plain.bin"
        status = 200
        headers = {"Content-Length": str(len(ARCHIVE))}

    monkeypatch.setattr(transfer, "_respond", lambda *args: Wire(ARCHIVE))
    dest = product / "build/dist/plain.bin"
    old = os.umask(0o022)
    try:
        (product / "plain").write_bytes(b"")
        assert fetchfile.fetch(name="plain") == 0
        fetched = stat.S_IMODE(dest.stat().st_mode)
        dest.unlink()
        _no_network(monkeypatch)

        # act
        assert fetchfile.fetch(name="plain") == 0
        restored = stat.S_IMODE(dest.stat().st_mode)
    finally:
        os.umask(old)

    # assert: one mode, and it is open()'s
    assert fetched == restored == stat.S_IMODE((product / "plain").stat().st_mode) == 0o644


@pytest.mark.parametrize("umask", [0o022, 0o077])
def test_a_download_cache_entry_has_the_mode_a_plain_open_gives(product, cache, served, umask):
    # arrange: si#669 - the cache entry once took mkstemp's 0600 whatever the umask, the si#497 divergence
    # in a second place, so another uid sharing the cache could not read it and fetched again
    old = os.umask(umask)
    try:
        (product / "plain").write_bytes(b"")

        # act
        assert fetchfile.fetch(name="plain") == 0
    finally:
        os.umask(old)

    # assert: the entry and the url recorded beside it take open()'s mode, as the placed file does
    plain = stat.S_IMODE((product / "plain").stat().st_mode)
    entry = cache / SHA / "plain.bin"
    assert stat.S_IMODE(entry.stat().st_mode) == plain == 0o666 & ~umask
    assert stat.S_IMODE(entry.with_name("plain.bin" + fetchfile.SOURCE).stat().st_mode) == plain


@pytest.mark.parametrize("environ,expected", [
    ({"DELIVERY_DIST_CACHE": "/named", "RUNNER_TOOL_CACHE": "/runner", "XDG_CACHE_HOME": "/xdg", "HOME": "/h"},
     "/named"),
    ({"RUNNER_TOOL_CACHE": "/runner", "XDG_CACHE_HOME": "/xdg", "HOME": "/h"}, "/runner/simplon/dist"),
    ({"XDG_CACHE_HOME": "/xdg", "HOME": "/h"}, "/xdg/simplon/dist"),
    ({"HOME": "/h"}, "/h/.cache/simplon/dist"),
    ({"DELIVERY_DIST_CACHE": "", "RUNNER_TOOL_CACHE": "", "XDG_CACHE_HOME": "", "HOME": "/h"},
     "/h/.cache/simplon/dist"),
    ({"DELIVERY_DIST_CACHE": "off", "RUNNER_TOOL_CACHE": "/runner", "HOME": "/h"}, None),
])
def test_the_cache_location_follows_the_decided_chain(environ, expected):
    # act
    found = fetchfile.cache_dir(environ)

    # assert
    assert found == (None if expected is None else Path(expected))


# --- the declaration ----------------------------------------------------------------------------------

def _entry(**body) -> dict:
    return {"f": {"kind": "file", "path": "build/f.zip", "url": "https://e.org/f.zip", "sha256": SHA, **body}}


@pytest.mark.parametrize("body,fragment", [
    ({"sha256": "abc"}, "not 64 hexadecimal characters"),
    ({"url": "https://e.org/f-{version}.zip"}, "declares no `version_from:`"),
    ({"version_from": {"file": "v.toml", "key": "v"}}, "the url does not write {version}"),
    ({"url": "https://e.org/{version}", "version_from": {"file": "v.toml"}}, "it lacks key"),
    ({"url": "https://e.org/{version}", "version_from": {"file": "v.toml", "key": "v", "x": "y"}},
     "it declares x"),
    ({"path": "../outside.zip"}, "is not a directory name"),
    # si#1299
    ({"mirrors": []}, "`mirrors:` is an empty list"),
    ({"mirrors": ["https://m.org/f.zip", " https://m.org/f.zip"]}, "write each mirror once"),
    ({"mirrors": ["https://e.org/f.zip"]}, "names the entry's own `url:` again"),
    ({"url": "https://[e.org/f.zip"}, "demo.yaml: 'artifacts.f': 'https://[e.org/f.zip' is a malformed url"),
    ({"mirrors": ["https://m.org:x/f.zip"]}, "demo.yaml: 'artifacts.f': 'https://m.org:x/f.zip' is a malformed url"),
    ({"mirrors": ["https:///f.zip"]}, "is a malformed url (it has no host)"),
    ({"mirrors": ["http://m.org/f.zip"]}, "it could never stand in"),
    ({"mirrors": "https://m.org/f.zip"}, "'mirrors' must be a list of non-empty strings"),
    ({"mirrors": ["https://m.org/f-{version}.zip"]}, "the url https://m.org/f-{version}.zip writes {version}"),
    ({"url": "https://e.org/{version}", "mirrors": ["https://m.org/{version}", "https://n.org/f.zip"],
      "version_from": {"file": "v.toml", "key": "v"}}, "the mirror https://n.org/f.zip does not write {version}"),
])
def test_a_file_declaration_that_cannot_be_fetched_is_refused_by_name(body, fragment):
    # act / assert
    with pytest.raises(ValueError, match=re.escape(fragment)):
        fetchfile.declared(_entry(**body), "f", "demo.yaml")


def test_a_file_without_a_url_is_refused_naming_what_build_fetch_needs():
    # arrange
    section = _entry()
    del section["f"]["url"]

    # act / assert
    with pytest.raises(ValueError, match=re.escape("declares no `url:`, which build:fetch needs")):
        fetchfile.declared(section, "f", "demo.yaml")


def test_an_upper_case_checksum_is_read_as_the_same_checksum():
    # act
    spec = fetchfile.declared(_entry(sha256=SHA.upper()), "f", "demo.yaml")

    # assert
    assert spec.sha256 == SHA


# --- the port the image's `contexts:` binds -----------------------------------------------------------

ARTIFACTS = f"""\
artifacts:
  toolchain:
    kind: image
    registry: ghcr.io/o
    repository: t
    dockerfile: Dockerfile
    context: .
    contexts: [gradle-dist]
  gradle-dist: {{ kind: file, path: build/dist/gradle.zip, url: "https://e.org/g.zip", sha256: {SHA} }}
"""

FETCH = '      fetch: { command: "build:fetch", produces: { file: gradle-dist } }\n'
# The command is `toolchain-image`, not `toolchain`: since si#550 the kernel places `support toolchain`, and a
# bare `depends_on: [toolchain]` would be ambiguous between the two groups.
IMAGE = '      toolchain-image: { command: "build:image", produces: { image: toolchain } }\n'


def _load(commands: str) -> manifest_mod.Manifest:
    return manifest_mod.load(f"product: demo\nwords: 2\nci:\n  build:\n    tasks:\n{commands}{ARTIFACTS}",
                             catalogue=catalogue.load(), manifest_path="demo.yaml")


def test_an_image_consumes_the_files_its_contexts_name_without_saying_so_twice():
    # act
    spec = _load(FETCH + IMAGE).spec_for("build", "toolchain-image")

    # assert: the binding is derived from the entry, and the body still receives only the image's name
    assert spec.consumes == {"file": ("gradle-dist",)}
    assert spec.with_ == {"name": "toolchain"}


def test_consumes_on_the_derived_port_is_refused_as_a_second_statement():
    # arrange
    image = ('      toolchain-image: { command: "build:image", produces: { image: toolchain }, '
             'consumes: { file: gradle-dist } }\n')

    # act / assert
    with pytest.raises(ValueError, match="takes that port from the `contexts:`"):
        _load(FETCH + image)


def test_a_plan_that_builds_the_image_before_fetching_its_file_is_refused():
    # arrange
    plan = '      all: { help: both, depends_on: [toolchain-image, fetch] }\n'

    # act / assert: rule 5, reached through the derived binding
    with pytest.raises(ValueError, match="plans 'toolchain-image' before 'fetch'"):
        _load(FETCH + IMAGE + plan)


def test_a_plan_that_fetches_first_loads():
    # act
    manifest = _load(FETCH + IMAGE + '      all: { help: both, depends_on: [fetch, toolchain-image] }\n')

    # assert
    assert manifest.plan_for("all", group="build") == ("fetch", "toolchain-image")


def test_a_file_context_nobody_fetches_is_refused_at_load():
    # act / assert: the build would fail on a missing file; the loader says so first
    with pytest.raises(ValueError, match="consumes 'gradle-dist', and no command produces it"):
        _load(IMAGE)
