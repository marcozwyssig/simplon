"""si#1190: a change that comes in through a pull request, end to end: real git against a bare repository as origin,
PyGithub against `githubstandin`, and a Maven registry of this test's own over HTTP. No GitHub, no login.

Its limit: that GitHub opens the pull request, starts ci.yml on the dispatch and lets the run's token do both is not shown
here; `release:pin-pr` has done it in simplon's own releases. The two share the push and the dispatch, and each opens its
pull request itself.
"""
from __future__ import annotations

import http.server
import json
import subprocess
import threading
from types import SimpleNamespace

import pytest

import githubstandin
from simplon.manifest import context
from simplon.tasks import gitops, maven, mavenpin, pinpr

TOKEN = "ghs_not-a-real-token"
MANIFEST = "product: app\nwords: 2\nartifacts:\n  pushed: { kind: pushed, path: build/image.json }\n"
CATALOG = b"""# massiv = "0.1.0" stays in this comment\r
[versions]\r
other = "0.1.0"   # not this one\r
massiv = "0.1.0"  # the framework\r
note = \"\"\"\r
massiv = "0.1.0"\r
\"\"\"\r
\r
[libraries]\r
massiv-consensus = { module = "info.zwyssig.massiv:consensus", version.ref = "massiv" }\r
massiv-model = { group = "info.zwyssig.massiv", name = "model", version = { ref = "massiv" } }\r
"""


def _git(cwd, *args: str) -> str:
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=cwd, check=True,
                          capture_output=True).stdout.decode()


@pytest.fixture
def product(tmp_path, monkeypatch):
    """A clone of a bare origin with one catalog on main, and GitHub's API on 127.0.0.1."""
    root, origin = tmp_path / "app", tmp_path / "origin.git"
    root.mkdir()
    for name, content in {"app.yaml": MANIFEST.encode(), "gradle/libs.versions.toml": CATALOG,
                          ".gitignore": b"build/\n"}.items():
        (root / name).parent.mkdir(exist_ok=True)
        (root / name).write_bytes(content)
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(origin)], check=True)
    _git(root, "init", "-q", "-b", "main")
    _git(root, "add", "--all")
    _git(root, "commit", "-q", "-m", "first")
    _git(root, "remote", "add", "origin", str(origin))
    _git(root, "push", "-q", "origin", "main")
    state = githubstandin.state(origin=str(origin))
    api, stop = githubstandin.serve(state)
    for name, value in {"GITHUB_REPOSITORY": githubstandin.REPO, "GITHUB_API_URL": api, "GITHUB_TOKEN": TOKEN,
                        "GITHUB_STEP_SUMMARY": str(tmp_path / "summary.md"), "GITHUB_RUN_ID": "77"}.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(context, "_current", context.ProductContext("app", root, root / "app.yaml"))
    monkeypatch.setattr(gitops, "ROOT", root)
    yield SimpleNamespace(root=root, origin=origin, state=state, tmp=tmp_path)
    stop()


@pytest.fixture
def registry(product, monkeypatch):
    """The Maven registry: module -> its versions; a module it does not hold is a 404."""
    held = {"consensus": ["0.1.0"], "model": ["0.1.0"]}
    seen: list[tuple[str, str]] = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            seen.append((self.path, self.headers.get("Authorization", "")))
            versions = held.get(self.path.split("/")[-2])
            body = ("<metadata><versioning><latest>9</latest><versions>" + "".join(
                f"<version>{version}</version>" for version in versions or ()) + "</versions></versioning></metadata>").encode()
            self.send_response(200 if versions is not None else 404)
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args: object) -> None:
            pass
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setattr(maven, "repository_url", lambda registry, checked=False: f"http://127.0.0.1:{server.server_address[1]}")
    yield SimpleNamespace(held=held, seen=seen)
    server.shutdown()


def _on(product, branch: str, path: str) -> bytes:
    return subprocess.run(["git", "show", f"{branch}:{path}"], cwd=product.origin, check=True, capture_output=True).stdout


def _bump(**given) -> int:
    return mavenpin.bump(pin="massiv", registry="maven.pkg.github.com/o/massiv", **given)


def _closed(product, *, merged: bool = False) -> None:
    """Somebody closes the open pull request and deletes its branch."""
    pull = product.state["pulls"][-1]
    pull |= {"state": "closed", "merged_at": "2026-12-28T00:00:00Z" if merged else None}
    branch = pull["head"].split(":")[1]
    _git(product.origin, "branch", "-D", branch)


def _said(capsys) -> str:
    return " ".join("".join(capsys.readouterr()).split())


# --- vcs:maven-pin ------------------------------------------------------------------------------------------------

def test_a_newer_release_moves_one_line_and_a_yet_newer_one_moves_the_same_pull_request(product, registry):
    # arrange: only 0.10.0 is a release of both; numbers are compared as numbers
    registry.held |= {"consensus": ["0.9.0", "0.10.0", "0.11.0", "0.12.0-SNAPSHOT", "1.0.0-rc1"], "model": ["0.10.0", "0.9.0"]}

    # act
    assert _bump() == 0
    first = _on(product, "pin/massiv", "gradle/libs.versions.toml")
    registry.held["model"].append("0.11.0")
    assert _bump() == 0

    # assert: every other byte as it was, the comments, the text block and the line ends included
    line = b'massiv = "%s"  # the framework\r\n'
    assert first == CATALOG.replace(line % b"0.1.0", line % b"0.10.0") != CATALOG
    assert _on(product, "pin/massiv", "gradle/libs.versions.toml") == CATALOG.replace(line % b"0.1.0", line % b"0.11.0")
    assert _git(product.origin, "diff", "--numstat", "main", "pin/massiv").split() == ["1", "1", "gradle/libs.versions.toml"]
    (pull,) = product.state["pulls"]
    assert _git(product.origin, "log", "-1", "--format=%s", "pin/massiv").strip() == "chore: pin massiv 0.11.0"
    assert _git(product.origin, "rev-list", "--count", "main..pin/massiv").strip() == "1"
    assert _git(product.root, "rev-parse", "--abbrev-ref", "HEAD").strip() == "main"
    assert "/pull/1" in (product.tmp / "summary.md").read_text()
    assert pull["title"] == "Pin massiv 0.11.0" and "0.1.0 -> 0.11.0" in pull["body"]
    assert registry.seen[0] == ("/info/zwyssig/massiv/consensus/maven-metadata.xml", f"Bearer {TOKEN}")


def _main_moves(product, old: bytes, new: bytes) -> None:
    path = product.root / "gradle/libs.versions.toml"
    assert old in path.read_bytes()
    path.write_bytes(path.read_bytes().replace(old, new, 1))
    _git(product.root, "commit", "-qam", "main moves")
    _git(product.root, "push", "-q", "origin", "main")


CATALOG_PATH = "gradle/libs.versions.toml"


def _proposed(product, registry, capsys) -> None:
    """A first run that opened the pull request for 0.2.0."""
    registry.held |= {"consensus": ["0.2.0"], "model": ["0.2.0"]}
    assert _bump() == 0
    capsys.readouterr()


def test_a_pull_request_that_proposes_the_version_is_left_alone_also_when_main_moved(product, registry, capsys):
    # arrange
    _proposed(product, registry, capsys)
    before = _git(product.origin, "rev-parse", "pin/massiv")

    # act: the same night again, then with another part of main's catalog changed
    runs = [(_bump(), _said(capsys))]
    _main_moves(product, b"stays in this comment", b"stays here")
    runs.append((_bump(), _said(capsys)))

    # assert
    assert [rc for rc, _ in runs] == [0, 0] and all("/pull/1 already proposes this" in said for _, said in runs)
    assert _git(product.origin, "rev-parse", "pin/massiv") == before and len(product.state["dispatched"]) == 1


def test_a_branch_that_no_longer_merges_is_made_anew(product, registry, capsys):
    # arrange
    _proposed(product, registry, capsys)
    _main_moves(product, b"# the framework", b"# our framework")

    # act / assert
    assert _bump() == 0 and len(product.state["dispatched"]) == 2 and len(product.state["pulls"]) == 1
    assert b'massiv = "0.2.0"  # our framework' in _on(product, "pin/massiv", CATALOG_PATH)


def test_what_somebody_else_put_on_the_branch_is_taken_off(product, registry, capsys, tmp_path):
    # arrange
    _proposed(product, registry, capsys)
    other = tmp_path / "other"
    subprocess.run(["git", "clone", "-q", "-b", "pin/massiv", str(product.origin), str(other)], check=True)
    (other / "extra.txt").write_text("more")
    _git(other, "add", "--all")
    _git(other, "commit", "-qm", "more")
    _git(other, "push", "-q", "origin", "pin/massiv")

    # act / assert
    assert _bump() == 0 and len(product.state["dispatched"]) == 2
    assert _git(product.origin, "diff", "--name-only", "main", "pin/massiv").split() == [CATALOG_PATH]


def test_a_ci_run_that_could_not_be_started_is_started_by_the_next_run(product, registry, capsys):
    # arrange
    _proposed(product, registry, capsys)
    registry.held |= {"consensus": ["0.3.0"], "model": ["0.3.0"]}
    dispatch = ("POST", "/repos/o/n/actions/workflows/ci.yml/dispatches")
    product.state["fail"][dispatch] = 500
    assert _bump() == 1 and "could not be dispatched" in _said(capsys)
    pushed = _git(product.origin, "rev-parse", "pin/massiv")
    del product.state["fail"][dispatch]

    # act / assert: no push, the run, and the title that was still the old one
    assert _bump() == 0
    assert _git(product.origin, "rev-parse", "pin/massiv") == pushed and len(product.state["dispatched"]) == 2
    assert product.state["pulls"][0]["title"] == "Pin massiv 0.3.0"


def test_a_title_that_could_not_be_changed_is_changed_by_the_next_run(product, registry, capsys):
    # arrange
    _proposed(product, registry, capsys)
    registry.held |= {"consensus": ["0.3.0"], "model": ["0.3.0"]}
    product.state["fail"][("PATCH", "/repos/o/n/pulls/1")] = 500
    assert _bump() == 1
    product.state["fail"].clear()

    # act / assert
    assert _bump() == 0 and len(product.state["dispatched"]) == 2
    (pull,) = product.state["pulls"]
    assert pull["title"] == "Pin massiv 0.3.0" and "0.1.0 -> 0.3.0" in pull["body"]


def test_a_pull_request_for_a_version_that_was_withdrawn_is_named(product, registry, capsys):
    # arrange
    _proposed(product, registry, capsys)
    registry.held |= {"consensus": ["0.1.0"], "model": ["0.1.0"]}

    # act / assert
    assert _bump() == 0 and "/pull/1 is still open and out of date" in _said(capsys)


def test_a_pull_request_main_has_overtaken_is_named(product, registry, capsys):
    # arrange
    _proposed(product, registry, capsys)
    _main_moves(product, b'massiv = "0.1.0"  #', b'massiv = "0.2.0"  #')

    # act / assert
    assert _bump() == 0 and len(product.state["dispatched"]) == 1
    assert "massiv is pinned to 0.2.0" in (said := _said(capsys)) and "/pull/1 is still open and out of date" in said


def test_a_version_somebody_closed_is_not_proposed_again_and_the_next_one_is(product, registry, capsys):
    # arrange
    _proposed(product, registry, capsys)
    _closed(product)
    _main_moves(product, b'other = "0.1.0"', b'other = "0.3.0"')

    # act
    same = _bump(), _said(capsys), len(product.state["pulls"])
    registry.held |= {"consensus": ["0.2.0", "0.3.0"], "model": ["0.2.0", "0.3.0"]}
    newer = _bump(), len(product.state["pulls"])

    # assert
    assert same[0] == 0 and "/pull/1 proposed this and was closed without merging" in same[1] and same[2] == 1
    assert newer == (0, 2)


def test_what_was_merged_and_taken_back_is_proposed_again(product, registry, capsys):
    _proposed(product, registry, capsys)
    _closed(product, merged=True)

    assert _bump() == 0 and len(product.state["pulls"]) == 2


@pytest.mark.parametrize("refused, pushed", [(("GET", "/repos/o/n/pulls"), False), (("POST", "/repos/o/n/pulls"), True)])
def test_a_pull_request_github_refuses_is_red(product, registry, capsys, refused, pushed):
    # arrange
    registry.held |= {"consensus": ["0.2.0"], "model": ["0.2.0"]}
    product.state["fail"][refused] = 403

    # act / assert
    assert _bump() == 1 and "403" in _said(capsys)
    assert ("pin/massiv" in _git(product.origin, "branch", "--list")) is pushed


def test_a_number_that_is_none_elsewhere_in_the_catalog_does_not_matter(product, registry, capsys):
    _main_moves(product, b"[libraries]", b"[x]\r\ny = nan\r\n[libraries]")
    _proposed(product, registry, capsys)

    assert b'massiv = "0.2.0"  #' in _on(product, "pin/massiv", CATALOG_PATH)


@pytest.mark.parametrize("versions", [["0.1.0"], ["0.0.9"], ["0.0.9", "0.1.0", "0.2.0-SNAPSHOT"]])
def test_nothing_newer_is_green_said_and_no_pull_request(product, registry, capsys, versions):
    registry.held |= {"consensus": versions, "model": versions}

    assert _bump() == 0
    assert "massiv is pinned to 0.1.0, and the newest released version is" in " ".join("".join(capsys.readouterr()).split())
    assert product.state["pulls"] == [] and _git(product.origin, "branch", "--list").split() == ["*", "main"]


@pytest.mark.parametrize("old, new, said", [
    (b'massiv = "0.1.0"  #', b'gone = "0.1.0"  #', "has no 'massiv'"),
    (b'other = "0.1.0"', b'massiv = "0.1.0"', "cannot be read"),
    (b'massiv = "0.1.0"  #', b'massiv = "[0.1,)"  #', "only a version X.Y.Z is moved"),
    (b'massiv = "0.1.0"  #', b'massiv = """0.1.0"""  #', "on a line of its own"),
    (b"ref", b"strictly", "nothing says which library"),
])
def test_a_pin_that_cannot_be_moved_is_red_with_the_reason(product, registry, capsys, old, new, said):
    # arrange
    assert old in CATALOG
    (product.root / "gradle/libs.versions.toml").write_bytes(CATALOG.replace(old, new))
    _git(product.root, "commit", "-qam", "changed")
    _git(product.root, "push", "-q", "origin", "main")
    registry.held |= {"consensus": ["0.2.0"], "model": ["0.2.0"]}

    # act / assert
    assert _bump() == 1
    assert said in " ".join("".join(capsys.readouterr()).split())
    assert product.state["pulls"] == []


@pytest.mark.parametrize("held, said", [({}, "404: it is not there, or this token may not see it"),
                                        ({"consensus": [], "model": []}, "lists no version of"),
                                        ({"consensus": ["0.2.0"], "model": ["0.3.0"]}, "no released version X.Y.Z")])
def test_a_registry_without_an_answer_is_red_and_not_nothing_newer(product, registry, capsys, held, said):
    registry.held.clear()
    registry.held.update(held)

    assert _bump() == 1
    assert said in " ".join("".join(capsys.readouterr()).split())


def test_a_dry_run_names_the_newer_version_and_changes_nothing(product, registry, capsys):
    registry.held |= {"consensus": ["0.2.0"], "model": ["0.2.0"]}

    assert _bump(dry_run=True) == 0
    assert "the newest released version is 0.2.0" in " ".join("".join(capsys.readouterr()).split())
    assert (product.root / "gradle/libs.versions.toml").read_bytes() == CATALOG and product.state["requests"] == []


# --- release:pin-pr ----------------------------------------------------------------------------------------------

def _pin_pr(product) -> int:
    (product.root / "build").mkdir(exist_ok=True)
    (product.root / "build/image.json").write_text(json.dumps({"reference": "ghcr.io/o/app:v1.2.3", "digest": "sha256:1"}))
    return pinpr.open_pr(record="pushed", tag="v1.2.3", repin=["sh", "-c", 'echo "$1" > pin.txt', "repin"])


def test_a_rerun_of_the_image_pin_always_pushes_and_dispatches(product):
    """A release that failed after the push is rerun, and the pull request then has its CI result."""
    # arrange
    dispatch = ("POST", "/repos/o/n/actions/workflows/ci.yml/dispatches")
    assert _pin_pr(product) == 0
    product.state["fail"][dispatch] = 500
    assert _pin_pr(product) == 1
    del product.state["fail"][dispatch]

    # act / assert
    assert _pin_pr(product) == 0
    assert product.state["dispatched"] == [("ci.yml", "pin/app-v1.2.3")] * 2 and len(product.state["pulls"]) == 1
    assert _git(product.origin, "log", "-1", "--format=%s", "pin/app-v1.2.3").strip() == "chore: pin ghcr.io/o/app:v1.2.3"


def test_a_closed_image_pin_is_opened_again_by_a_rerun(product):
    assert _pin_pr(product) == 0
    _closed(product)

    assert _pin_pr(product) == 0 and len(product.state["pulls"]) == 2


def test_the_token_goes_to_github_alone(product):
    with pytest.raises(ValueError, match="is not GitHub's"):
        mavenpin.bump(pin="massiv", registry="packages.example/o/massiv")
