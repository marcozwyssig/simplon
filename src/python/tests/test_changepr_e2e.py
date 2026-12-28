"""si#1022, si#1190: a change that comes in through a pull request, end to end: real git against a bare repository as origin,
PyGithub against `githubstandin`, and a Maven registry of this test's own over HTTP. No GitHub, no login.

Its limit: that GitHub opens the pull request, starts ci.yml on the dispatch and lets the run's token do both is not shown
here; `release:pin-pr` has done it in simplon's own releases, through the same function.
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
from simplon.tasks import changepr, gitops, maven, mavenpin

TOKEN = "ghs_not-a-real-token"
MANIFEST = "product: app\nartifacts:\n  table: { kind: file, path: site/table.json }\n"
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
    """A clone of a bare origin with one table and one catalog on main, and GitHub's API on 127.0.0.1."""
    root, origin = tmp_path / "app", tmp_path / "origin.git"
    root.mkdir()
    for name, content in {"app.yaml": MANIFEST.encode(), "site/table.json": b"old\n", "gradle/libs.versions.toml": CATALOG,
                          ".gitignore": b"build/\n"}.items():
        (root / name).parent.mkdir(exist_ok=True)
        (root / name).write_bytes(content)
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(origin)], check=True)
    _git(root, "init", "-q", "-b", "main")
    _git(root, "add", "--all")
    _git(root, "commit", "-q", "-m", "first")
    _git(root, "remote", "add", "origin", str(origin))
    _git(root, "push", "-q", "origin", "main")
    state = githubstandin.state()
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


# --- vcs:pull-request ---------------------------------------------------------------------------------------------

def test_a_renewed_file_comes_in_through_one_pull_request_night_after_night(product, capsys):
    # arrange
    table = product.root / "site/table.json"
    main = _git(product.origin, "rev-parse", "main")

    # act: two nights with a new table, and one with the table of the night before
    said = []
    for content in ("first night\n", "second night\n", "second night\n"):
        table.write_text(content)
        assert changepr.open_pr(file="table", title="The table (si#1022)") == 0
        said.append("".join(capsys.readouterr()))

    # assert: one pull request, one commit on main, CI dispatched for what was pushed, and main as it was
    (pull,) = product.state["pulls"]
    assert (pull["title"], pull["base"], pull["head"]) == ("The table (si#1022)", "main", "o:renew/table")
    assert _on(product, "renew/table", "site/table.json") == b"second night\n"
    assert _git(product.origin, "diff", "--name-only", "main", "renew/table").split() == ["site/table.json"]
    assert _git(product.origin, "rev-list", "--count", "main..renew/table").strip() == "1"
    assert product.state["dispatched"] == [("ci.yml", "renew/table")] * 2
    assert "opened" in said[0] and "updated" in said[1] and "already says this" in " ".join(said[2].split())
    assert _git(product.origin, "rev-parse", "main") == main
    assert _git(product.root, "rev-parse", "--abbrev-ref", "HEAD").strip() == "main"
    assert "/pull/1" in (product.tmp / "summary.md").read_text()


def test_a_file_that_is_as_on_main_opens_nothing_and_says_so(product, capsys):
    assert changepr.open_pr(file="table") == 0

    assert "says what this run's says, so no pull request" in " ".join("".join(capsys.readouterr()).split())
    assert product.state["pulls"] == [] and product.state["dispatched"] == []
    assert _git(product.origin, "branch", "--list").split() == ["*", "main"]


def test_a_file_nobody_made_is_red(product, capsys):
    (product.root / "site/table.json").unlink()

    assert changepr.open_pr(file="table") == 1
    assert "is not there" in "".join(capsys.readouterr())


def test_a_file_git_ignores_is_red_and_not_unchanged(product, capsys):
    # arrange
    (product.root / "app.yaml").write_text(MANIFEST.replace("site/", "build/"))
    (product.root / "build").mkdir()
    (product.root / "build/table.json").write_text("new\n")

    # act / assert
    assert changepr.open_pr(file="table") == 1
    assert "git ignores build/table.json" in " ".join("".join(capsys.readouterr()).split())


def test_a_dry_run_asks_and_pushes_nothing(product):
    (product.root / "site/table.json").write_text("new\n")

    assert changepr.open_pr(file="table", dry_run=True) == 0
    assert product.state["requests"] == [] and _git(product.origin, "branch", "--list").split() == ["*", "main"]


@pytest.mark.parametrize("refused, pushed", [(("GET", "/repos/o/n/pulls"), False), (("POST", "/repos/o/n/pulls"), True)])
def test_a_pull_request_github_refuses_is_red(product, capsys, refused, pushed):
    # arrange
    (product.root / "site/table.json").write_text("new\n")
    product.state["fail"][refused] = 403

    # act / assert
    assert changepr.open_pr(file="table") == 1
    assert ("renew/table" in _git(product.origin, "branch", "--list")) is pushed
    assert "403" in "".join(capsys.readouterr())


def _closed(product, *, merged: bool = False) -> None:
    """Somebody closes the open pull request and GitHub keeps its commit below refs/pull/, the branch deleted or not."""
    pull = product.state["pulls"][-1]
    pull |= {"state": "closed", "merged_at": "2026-12-28T00:00:00Z" if merged else None}
    branch = pull["head"].split(":")[1]
    _git(product.origin, "update-ref", f"refs/pull/{pull['number']}/head", branch)
    _git(product.origin, "branch", "-D", branch)


def _said(capsys) -> str:
    return " ".join("".join(capsys.readouterr()).split())


def _table(day: str, rows: int) -> str:
    return json.dumps({"measured": day, "rows": rows}) + "\n"


def test_another_day_alone_pushes_nothing_to_an_open_pull_request(product, capsys):
    # arrange
    table = product.root / "site/table.json"
    table.write_text(_table("2026-12-01", 1))
    assert changepr.open_pr(file="table") == 0
    capsys.readouterr()

    # act: the same rows on another day, then other rows
    table.write_text(_table("2026-12-02", 1))
    same = changepr.open_pr(file="table"), _said(capsys), len(product.state["dispatched"])
    held = _on(product, "renew/table", "site/table.json").decode()
    table.write_text(_table("2026-12-03", 2))
    other = changepr.open_pr(file="table"), len(product.state["dispatched"])

    # assert
    assert same[0] == 0 and "already says this; nothing was pushed" in same[1] and same[2] == 1
    assert held == _table("2026-12-01", 1)
    assert other == (0, 2) and len(product.state["pulls"]) == 1


def test_another_day_alone_opens_nothing_against_main(product, capsys):
    # arrange
    table = product.root / "site/table.json"
    table.write_text(_table("2026-12-01", 1))
    _git(product.root, "commit", "-qam", "table")
    _git(product.root, "push", "-q", "origin", "main")
    table.write_text(_table("2026-12-02", 1))

    # act / assert
    assert changepr.open_pr(file="table") == 0
    assert "so no pull request" in _said(capsys) and product.state["pulls"] == []


def test_what_somebody_closed_is_not_opened_again_until_it_says_something_else(product, capsys):
    # arrange
    table = product.root / "site/table.json"
    table.write_text(_table("2026-12-01", 1))
    assert changepr.open_pr(file="table") == 0
    _closed(product)
    capsys.readouterr()

    # act
    table.write_text(_table("2026-12-02", 1))
    same = changepr.open_pr(file="table"), _said(capsys), len(product.state["pulls"]), len(product.state["dispatched"])
    branches = _git(product.origin, "branch", "--list").split()
    table.write_text(_table("2026-12-03", 2))
    other = changepr.open_pr(file="table"), len(product.state["pulls"])

    # assert
    assert same[0] == 0 and "/pull/1 was closed without merging and says this already" in same[1] and same[2:] == (1, 1)
    assert branches == ["*", "main"] and other == (0, 2)


def test_what_was_merged_and_taken_back_is_opened_again(product):
    (product.root / "site/table.json").write_text("new\n")
    assert changepr.open_pr(file="table") == 0
    _closed(product, merged=True)

    assert changepr.open_pr(file="table") == 0 and len(product.state["pulls"]) == 2


def test_a_closed_pull_request_that_cannot_be_read_is_red_and_nothing_is_opened(product, capsys):
    # arrange
    (product.root / "site/table.json").write_text("new\n")
    assert changepr.open_pr(file="table") == 0
    _closed(product)
    _git(product.origin, "update-ref", "-d", "refs/pull/1/head")

    # act / assert
    assert changepr.open_pr(file="table") == 1
    assert "could not be read" in _said(capsys) and len(product.state["pulls"]) == 1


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
    assert pull["title"] == "Pin massiv 0.11.0" and "0.1.0 -> 0.11.0" in pull["body"]
    assert registry.seen[0] == ("/info/zwyssig/massiv/consensus/maven-metadata.xml", f"Bearer {TOKEN}")


def _main_moves(product, old: bytes, new: bytes) -> None:
    path = product.root / "gradle/libs.versions.toml"
    assert old in path.read_bytes()
    path.write_bytes(path.read_bytes().replace(old, new, 1))
    _git(product.root, "commit", "-qam", "main moves")
    _git(product.root, "push", "-q", "origin", "main")


def test_a_pull_request_that_names_the_version_gets_no_push(product, registry, capsys):
    # arrange
    registry.held |= {"consensus": ["0.2.0"], "model": ["0.2.0"]}
    assert _bump() == 0
    capsys.readouterr()

    # act: the same night again, then with another part of main's catalog changed, then with one that conflicts
    again = _bump(), _said(capsys), len(product.state["dispatched"])
    _main_moves(product, b"stays in this comment", b"stays here")
    elsewhere = _bump(), _said(capsys), len(product.state["dispatched"])
    _main_moves(product, b"# the framework", b"# our framework")
    conflicts = _bump(), len(product.state["dispatched"])

    # assert
    for rc, said, dispatched in (again, elsewhere):
        assert rc == 0 and "already says this; nothing was pushed" in said and dispatched == 1
    assert conflicts == (0, 2)
    assert b'massiv = "0.2.0"  # our framework' in _on(product, "pin/massiv", "gradle/libs.versions.toml")


def test_a_version_somebody_closed_is_not_proposed_again_and_the_next_one_is(product, registry, capsys):
    # arrange
    registry.held |= {"consensus": ["0.2.0"], "model": ["0.2.0"]}
    assert _bump() == 0
    _closed(product)
    _main_moves(product, b'other = "0.1.0"', b'other = "0.3.0"')
    capsys.readouterr()

    # act
    same = _bump(), _said(capsys), len(product.state["pulls"])
    registry.held |= {"consensus": ["0.2.0", "0.3.0"], "model": ["0.2.0", "0.3.0"]}
    newer = _bump(), len(product.state["pulls"])

    # assert
    assert same[0] == 0 and "/pull/1 was closed without merging and says this already" in same[1] and same[2] == 1
    assert newer == (0, 2)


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


def test_the_token_goes_to_github_alone(product):
    with pytest.raises(ValueError, match="is not GitHub's"):
        mavenpin.bump(pin="massiv", registry="packages.example/o/massiv")
