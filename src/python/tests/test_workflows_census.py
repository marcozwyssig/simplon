"""`support:workflows-census` (si#1022): the per-product table of derived, declared, exception and foreign workflows.

The API stands in as a mapping from request path to answer, and a path it does not hold raises
`github.Unanswered` the way a 404 does. A stub confirms exactly the assumptions written into it, so the shape of
each answer here is the one the real API gave on 2026-12-09 (`gh api`: a directory listing is a list of
`{name, type}`, a file is `{encoding: base64, content}`, `/user` carries `login`); the live run over the owner's
products is recorded in the pull request.

RED WHEN A FETCH FAILS. The recurring defect is an empty table that reads as "no workflows": every failure test
below asserts both the rc and that no data file was written.

AAA throughout.
"""
from __future__ import annotations

import base64
import contextlib
import datetime
import http.server
import json
import threading

import pytest

from simplon.adapters import github, githubpackages, modelstart
from simplon.manifest import context, modelfiles
from simplon.manifest.context import ProductContext
from simplon.tasks import gitops, workflowscensus

TOKEN = "ghp_census0token0that0must0never0reach0the0file"
GENERATED = "# GENERATED from x.yaml by `x support github workflows`. Do not edit.\n"


def _file(text: str) -> dict[str, str]:
    return {"encoding": "base64", "content": base64.b64encode(text.encode()).decode()}


def _api(answers: dict[str, object]) -> workflowscensus.Get:
    asked: list[str] = []

    def get(path: str) -> object:
        asked.append(path)
        if path not in answers:
            raise github.Unanswered(f"GET {path} answered 404: Not Found")
        return answers[path]
    get.asked = asked  # type: ignore[attr-defined]
    return get


def _two_products() -> dict[str, object]:
    """`me/alpha` with every class, `me/swi-repo` whose stem is not its name and which has no `.github`, and
    `me/notes`, which carries a `.sh` without its manifest and so is no product."""
    alpha = "me/alpha"
    wf = ".github/workflows"
    return {
        "/user": {"login": "me"},
        f"/user/repos?affiliation=owner&per_page={workflowscensus.PER_PAGE}&page=1": [
            {"full_name": alpha, "private": False}, {"full_name": "me/swi-repo", "private": False},
            {"full_name": "me/notes", "private": False}],
        f"/repos/{alpha}/contents/": [{"name": "alpha.sh", "type": "file"}, {"name": "alpha.yaml", "type": "file"},
                                       {"name": ".github", "type": "dir"}],
        f"/repos/{alpha}/contents/.github": [{"name": "workflows", "type": "dir"}],
        f"/repos/{alpha}/contents/{wf}": [{"name": n, "type": "file"} for n in
                                          ("ci.yml", "release.yml", "pub.yml", "own.yaml", "stray.yml", "x.md")],
        f"/repos/{alpha}/contents/{wf}/ci.yml": _file(GENERATED),
        f"/repos/{alpha}/contents/{wf}/release.yml": _file(GENERATED),
        f"/repos/{alpha}/contents/{wf}/pub.yml": _file("name: pub\n"),
        f"/repos/{alpha}/contents/{wf}/own.yaml": _file(GENERATED),
        f"/repos/{alpha}/contents/{wf}/stray.yml": _file("on: push\n"),
        f"/repos/{alpha}/contents/alpha.yaml": _file(
            "product: alpha\nwords: 2\n"
            "workflows:\n"
            "  release: { jobs: {} }\n"
            "  pub: { handwritten: 'a dispatch input the kernel cannot derive (#277)' }\n"
            "  mine: { path: .github/workflows/own.yaml, exception: 'promotion is not derived (si#916, x/y#3)' }\n"
            "  gone: { exception: 'no ticket at all' }\n"),
        "/repos/me/swi-repo/contents/": [{"name": "swi.sh", "type": "file"}, {"name": "swi.yaml", "type": "file"}],
        "/repos/me/swi-repo/contents/swi.yaml": _file("product: swi\nwords: 2\n"),
        "/repos/me/notes/contents/": [{"name": "init.sh", "type": "file"}, {"name": "hiera.yaml", "type": "file"}],
        "/repos/me/notes/contents/init.sh": _file("#!/bin/sh\necho hello\n"),
    }


def test_a_product_is_a_root_stem_sh_beside_a_stem_yaml_whatever_the_repository_is_called():
    # act
    found = workflowscensus.stems(["swi.sh", "swi.yaml", "init.sh", "hiera.yaml", "README.md"])

    # assert
    assert found == ["swi"]


def test_every_workflow_and_every_entry_gets_its_class_and_an_exception_keeps_its_reason_and_tickets():
    # arrange
    get = _api(_two_products())

    # act
    products = workflowscensus.measure(get, "me").products

    # assert: the population is computed, and the stem is not the repository's name
    assert [(p.repository, p.manifest) for p in products] == [("me/alpha", "alpha.yaml"),
                                                               ("me/swi-repo", "swi.yaml")]
    rows = {row.path: row for row in products[0].rows}
    assert {path: row.cls for path, row in rows.items()} == {
        ".github/workflows/ci.yml": "derived",
        ".github/workflows/release.yml": "declared",
        ".github/workflows/pub.yml": "exception",
        ".github/workflows/own.yaml": "exception",
        ".github/workflows/stray.yml": "foreign",
        ".github/workflows/gone.yml": "missing",
    }
    assert rows[".github/workflows/pub.yml"].tickets == ("#277",)
    assert rows[".github/workflows/own.yaml"].tickets == ("si#916", "x/y#3")
    assert rows[".github/workflows/gone.yml"].reason == "no ticket at all"
    assert products[1].rows == ()
    # a directory the root listing does not name is not asked for, so a 404 is never read as "absent"
    assert "/repos/me/swi-repo/contents/.github" not in get.asked  # type: ignore[attr-defined]


@pytest.mark.parametrize("said", [{"private": True}, {}])
def test_a_reason_written_in_a_private_repository_stays_there(said):
    """The data file is published. A listing that does not say what a repository is counts as private."""
    # arrange
    answers = _two_products()
    listing = next(path for path in answers if path.startswith("/user/repos"))
    answers[listing] = [{"full_name": "me/alpha", **said}]

    # act
    found = workflowscensus.measure(_api(answers), "me")
    data = workflowscensus.document(found, "me", datetime.date(2026, 12, 27))

    # assert: the same classes, and that there is a reason
    rows = {row["path"]: row for row in data["products"][0]["workflows"]}
    assert data["counts"]["exception"] == 2 and rows[".github/workflows/pub.yml"]["withheld"] is True
    assert rows[".github/workflows/ci.yml"]["withheld"] is False
    for word in ("dispatch input", "promotion", "no ticket at all", "#277", "si#916"):
        assert word not in json.dumps(data)


@pytest.mark.parametrize(("manifest", "estate"), [
    ("words: 2\ncd: { environments: { home: {} } }\nartifacts: { app: { kind: image, repository: app } }\n", True),
    ("words: 2\ncarriers: { packages: {} }\n", True),
    ("words: 2\ncd: { environments: { home: {} } }\nartifacts: { app: { kind: image, dockerfile: Dockerfile } }\n", False),
    ("words: 2\ncd: { environments: { home: {} } }\nsuites: { unit: {} }\n", False),
    ("words: 2\ncd: { environments: { home: {} } }\ncommands: { lab: {} }\n", False),
    ("words: 2\ncd: { environments: { home: {} } }\nci: { build: { tasks: { app: { command: 'toolchain:run' } } } }\n", False),
    ("words: 2\ncd: { environments: { home: {} } }\nci: { build: { tasks: {} } }\n", True),
    ("product: swi\nwords: 2\n", False),
])
def test_an_estate_is_counted_and_not_named(monkeypatch, tmp_path, capsys, manifest, estate):
    # arrange
    answers = _two_products()
    answers["/repos/me/swi-repo/contents/swi.yaml"] = _file(manifest)

    # act
    rc = _run(monkeypatch, tmp_path, answers)
    data = json.loads((tmp_path / "site/data/census.json").read_text(encoding="utf-8"))

    # assert
    said = "".join(capsys.readouterr())
    assert rc == 0 and data["estates"] == int(estate)
    assert ("swi" in json.dumps(data)) is not estate
    assert ("1 repository(ies) hold an estate" in said) is estate and (not estate or "swi" not in said)


def _moved(answers: dict[str, object], *, launcher: str = "#!/usr/bin/env bash\nLAUNCH_PRODUCT=swi\n") -> None:
    """`me/swi-repo` after `support model migrate`: the YAML is gone and the model, here in two files, is there. The
    root holds a second script, which is no launcher."""
    repo = "/repos/me/swi-repo/contents"
    answers[f"{repo}/"] = [{"name": "swi.sh", "type": "file"}, {"name": "helper.sh", "type": "file"},
                           {"name": "src", "type": "dir"}]
    answers |= {
        f"{repo}/swi.sh": _file(launcher), f"{repo}/helper.sh": _file("echo LAUNCH_PRODUCT\n"),
        f"{repo}/src": [{"name": "firn", "type": "dir"}, {"name": "README.md", "type": "file"}],
        f"{repo}/src/firn": [{"name": "delivery", "type": "dir"}],
        f"{repo}/src/firn/delivery": [{"name": "swi.firn", "type": "file"}, {"name": "ci", "type": "dir"},
                                   {"name": "notes.md", "type": "file"}],
        f"{repo}/src/firn/delivery/ci": [{"name": "more.firn", "type": "file"}],
        f"{repo}/src/firn/delivery/swi.firn": _file("package swi\n"),
        f"{repo}/src/firn/delivery/ci/more.firn": _file("package swi.ci\n"),
    }
    del answers[f"{repo}/swi.yaml"]


@pytest.fixture
def firn(monkeypatch):
    """firn's answer, staged: what it was given, and a manifest with one entry. The real one is in the e2e."""
    given: list[tuple[str, dict[str, bytes]]] = []

    def generated(product, root):
        given.append((product, modelfiles.model_files(root)))
        return f"product: {product}\nwords: 2\nworkflows:\n  pub: {{ exception: 'because (#1)' }}\n"
    monkeypatch.setattr(modelstart, "generated", generated)
    return given


@pytest.mark.parametrize("launcher", ["LAUNCH_PRODUCT=swi\n", 'export LAUNCH_PRODUCT="swi"\n'])
def test_a_product_that_moved_to_a_model_stays_in_the_census(firn, launcher):
    # arrange
    answers = _two_products()
    _moved(answers, launcher=launcher)

    # act
    found = workflowscensus.measure(_api(answers), "me")

    # assert: both files of the model went to firn, and its manifest was classified like a YAML
    assert [(p.repository, p.manifest) for p in found.products] == [
        ("me/alpha", "alpha.yaml"), ("me/swi-repo", "src/firn/delivery/swi.firn")]
    assert found.products[1].rows == (workflowscensus.Row(".github/workflows/pub.yml", "missing", "pub",
                                                          "because (#1)", ("#1",)),)
    assert firn == [("swi", {"src/firn/delivery/swi.firn": b"package swi\n", "src/firn/delivery/ci/more.firn": b"package swi.ci\n"})]
    assert found.left_out == ()


def test_a_launcher_with_neither_form_is_named_and_not_dropped(monkeypatch, tmp_path, capsys):
    # arrange
    answers = _two_products()
    answers["/repos/me/notes/contents/init.sh"] = _file("LAUNCH_PRODUCT=init\n")

    # act
    rc = _run(monkeypatch, tmp_path, answers)

    # assert
    data = json.loads((tmp_path / "site/data/census.json").read_text(encoding="utf-8"))
    assert rc == 0 and len(data["products"]) == 2
    assert data["left_out"] == ["me/notes has the launcher init.sh and neither init.yaml nor a firn model below "
                                "src/firn/delivery/"]
    said = " ".join("".join(capsys.readouterr()).split())
    assert "me/notes has the launcher init.sh" in said


def test_a_model_without_a_launcher_is_named_too(firn):
    # arrange
    answers = _two_products()
    _moved(answers, launcher="echo nothing\n")

    # act
    found = workflowscensus.measure(_api(answers), "me")

    # assert
    assert [p.repository for p in found.products] == ["me/alpha"]
    assert found.left_out == ("me/swi-repo has a firn model below src/firn/delivery/ and no launcher",)


def test_a_product_with_both_forms_is_red(firn):
    # arrange
    answers = _two_products()
    _moved(answers)
    answers["/repos/me/swi-repo/contents/swi.yaml"] = _file("product: swi\nwords: 2\n")
    answers["/repos/me/swi-repo/contents/"].append({"name": "swi.yaml", "type": "file"})

    # act / assert
    with pytest.raises(github.Unanswered, match="carries swi.yaml and a firn model"):
        workflowscensus.measure(_api(answers), "me")


def test_a_model_that_gives_no_manifest_is_red_with_the_reason(monkeypatch, tmp_path):
    # arrange
    def refused(product, root):
        raise context.ManifestUnreadable("simplon: docker is missing")
    monkeypatch.setattr(modelstart, "generated", refused)
    answers = _two_products()
    _moved(answers)

    # act / assert
    with pytest.raises(github.Unanswered, match="me/swi-repo: its firn model gives no manifest.*docker is missing"):
        workflowscensus.measure(_api(answers), "me")
    assert _run(monkeypatch, tmp_path, answers) == 1 and not (tmp_path / "site/data/census.json").exists()


def test_the_document_counts_every_class_so_the_page_types_none():
    # arrange
    found = workflowscensus.measure(_api(_two_products()), "me")

    # act
    data = workflowscensus.document(found, "me", datetime.date(2026, 12, 9))

    # assert
    assert data["measured"] == "2026-12-09"
    assert data["counts"] == {"derived": 1, "declared": 1, "exception": 2, "foreign": 1, "missing": 1}
    assert [p["counts"] for p in data["products"]][1] == dict.fromkeys(workflowscensus.CLASSES, 0)


def test_a_token_that_is_not_the_owners_is_red_because_the_private_products_would_be_missing():
    # arrange
    answers = _two_products()
    answers["/user"] = {"login": "somebody-else"}

    # act / assert
    with pytest.raises(github.Unanswered, match="private"):
        workflowscensus.measure(_api(answers), "me")


def test_a_full_page_of_repositories_asks_for_the_next_one():
    # arrange
    answers = _two_products()
    full = [{"full_name": f"me/r{n}"} for n in range(workflowscensus.PER_PAGE)]
    answers[f"/user/repos?affiliation=owner&per_page={workflowscensus.PER_PAGE}&page=1"] = full
    answers[f"/user/repos?affiliation=owner&per_page={workflowscensus.PER_PAGE}&page=2"] = [{"full_name": "me/z"}]

    # act
    names = workflowscensus.repositories(_api(answers), "me")

    # assert
    assert len(names) == workflowscensus.PER_PAGE + 1 and "me/z" in names


@pytest.mark.parametrize("manifest", ["words: 2\nworkflows: [ci]\n", "words: 2\nworkflows: { ci: on-push }\n", "- a list\n", "a: [\n"])
def test_a_manifest_whose_workflows_cannot_be_read_is_red_not_an_empty_row(manifest):
    # act / assert
    with pytest.raises(github.Unanswered, match="cannot be classified|not YAML"):
        workflowscensus.classify(manifest, {}, "me/a/a.yaml")


def _run(monkeypatch, tmp_path, answers):
    monkeypatch.setattr(context, "_current", ProductContext("me", tmp_path, tmp_path / "me.yaml"))
    monkeypatch.setattr(gitops, "origin_url", lambda: "https://github.com/me/me.git")
    monkeypatch.delenv("GITHUB_REPOSITORY", raising=False)
    monkeypatch.delenv("GH_APP_TOKEN", raising=False)
    monkeypatch.setattr(githubpackages, "token", lambda: TOKEN)
    monkeypatch.setattr(workflowscensus, "_http", lambda api, token: _api(answers))
    return workflowscensus.census("site/data/census.json")


def test_the_task_writes_the_dated_data_file(monkeypatch, tmp_path):
    # act
    rc = _run(monkeypatch, tmp_path, _two_products())

    # assert
    assert rc == 0
    data = json.loads((tmp_path / "site/data/census.json").read_text(encoding="utf-8"))
    assert data["owner"] == "me" and data["measured"]
    assert [p["repository"] for p in data["products"]] == ["me/alpha", "me/swi-repo"]
    assert TOKEN not in (tmp_path / "site/data/census.json").read_text(encoding="utf-8")


def test_a_table_that_says_what_the_last_one_said_keeps_its_day(monkeypatch, tmp_path, capsys):
    """si#1022: the file changes when something changed, and not with every look."""
    # arrange
    path = tmp_path / "site/data/census.json"
    assert _run(monkeypatch, tmp_path, _two_products()) == 0
    before = json.dumps({**json.loads(path.read_text()), "measured": "2026-01-01"})
    path.write_text(before)

    # act
    same = _run(monkeypatch, tmp_path, _two_products()), path.read_text()
    said = " ".join("".join(capsys.readouterr()).split())
    answers = _two_products()
    answers["/repos/me/alpha/contents/alpha.yaml"] = _file("product: alpha\nwords: 2\n")
    other = _run(monkeypatch, tmp_path, answers), json.loads(path.read_text())

    # assert
    assert same == (0, before) and "nothing changed since 2026-01-01" in said
    assert other[0] == 0 and other[1]["measured"] != "2026-01-01"


def test_a_failed_fetch_is_red_and_leaves_the_last_measurement_untouched(monkeypatch, tmp_path):
    # arrange
    answers = _two_products()
    del answers["/repos/me/alpha/contents/.github/workflows/stray.yml"]
    last = tmp_path / "site/data/census.json"
    last.parent.mkdir(parents=True)
    last.write_text('{"measured": "2026-01-01"}\n', encoding="utf-8")

    # act
    rc = _run(monkeypatch, tmp_path, answers)

    # assert
    assert rc == 1
    assert last.read_text(encoding="utf-8") == '{"measured": "2026-01-01"}\n'


def test_a_population_of_none_is_red_not_an_empty_table(monkeypatch, tmp_path):
    # arrange
    answers = {"/user": {"login": "me"},
               f"/user/repos?affiliation=owner&per_page={workflowscensus.PER_PAGE}&page=1": [{"full_name": "me/x"}],
               "/repos/me/x/contents/": [{"name": "README.md", "type": "file"}]}

    # act
    rc = _run(monkeypatch, tmp_path, answers)

    # assert
    assert rc == 1
    assert not (tmp_path / "site/data/census.json").exists()


@contextlib.contextmanager
def _github(status: int, scopes: str | None):
    """A real HTTP server on loopback that answers every GET with `status`, `{"login": "me"}` and, unless None,
    the `X-OAuth-Scopes` header a classic token's answers carry."""
    class Answer(http.server.BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802 - the stdlib's name
            body = json.dumps({"login": "me", "message": "Not Found"}).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            if scopes is not None:
                self.send_header("X-OAuth-Scopes", scopes)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Answer)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()


@pytest.mark.parametrize("scopes", ["", "public_repo, read:org", "workflow"])
def test_a_classic_token_without_the_repo_scope_is_red_because_it_lists_only_public_repositories(scopes):
    # arrange: the owner's own login, so the holder check passes, but GitHub lists such a token's holder only
    # the public repositories - a population short by every private product, the defect the holder check is for
    with _github(200, scopes) as api:
        get = workflowscensus._http(api, TOKEN)

        # act / assert
        with pytest.raises(github.Unanswered, match="`repo` scope"):
            workflowscensus.repositories(get, "me")


@pytest.mark.parametrize("scopes", ["repo", "delete:packages, gist, read:org, repo, workflow, write:packages", None])
def test_a_token_that_may_read_private_repositories_or_names_no_scopes_at_all_is_asked_on(scopes):
    # arrange: `None` is a fine-grained or App token, which carries no `X-OAuth-Scopes`; the census cannot tell
    # from the answer what such a token may read, and the module's docstring says so
    with _github(200, scopes) as api:
        get = workflowscensus._http(api, TOKEN)

        # act
        answer = get("/user")

    # assert
    assert answer == {"login": "me", "message": "Not Found"}


def test_an_answer_other_than_200_is_unanswered_with_githubs_own_message():
    # arrange
    with _github(404, "repo") as api:
        get = workflowscensus._http(api, TOKEN)

        # act / assert
        with pytest.raises(github.Unanswered, match="answered 404: Not Found"):
            get("/repos/me/x/contents/")


# --- si#1026: an App installation token lists through `/installation/repositories` ------------------------------
# The shapes are GitHub's OpenAPI description (`total_count`, `repositories`, `repository_selection`, the last
# optional) and, for a user's token, measured on 2026-12-11: `GET /installation/repositories` answers 403 "You must
# authenticate with an installation access token in order to list repositories for an installation." No App token
# was at hand, so the installation's own answers here are the description's, not a measurement.

_INSTALLED = f"/installation/repositories?per_page={workflowscensus.PER_PAGE}&page="
_AS_APP = "GET /user answered 403: Resource not accessible by integration"


def _as_installation(answers: dict[str, object], selection: object = "all") -> dict[str, object]:
    """`answers` as an installation token sees them: no `/user`, no `/user/repos`, the same repositories through
    `/installation/repositories`."""
    listed = answers.pop(f"/user/repos?affiliation=owner&per_page={workflowscensus.PER_PAGE}&page=1")
    del answers["/user"]
    page: dict[str, object] = {"total_count": len(listed), "repositories": listed}
    if selection is not None:
        page["repository_selection"] = selection
    answers[_INSTALLED + "1"] = page
    return answers


def _api_as_app(answers: dict[str, object]) -> workflowscensus.Get:
    """`_api`, with `/user` refused the way GitHub refuses an installation token there."""
    inner = _api(answers)

    def get(path: str) -> object:
        if path == "/user":
            inner.asked.append(path)  # type: ignore[attr-defined]
            raise github.Unanswered(_AS_APP)
        return inner(path)
    get.asked = inner.asked  # type: ignore[attr-defined]
    return get


def test_an_installation_token_lists_the_same_products_through_the_installation():
    # arrange
    get = _api_as_app(_as_installation(_two_products()))

    # act
    products = workflowscensus.measure(get, "me").products

    # assert
    assert [p.repository for p in products] == ["me/alpha", "me/swi-repo"]
    assert get.asked[:2] == ["/user", _INSTALLED + "1"]  # type: ignore[attr-defined]


def test_a_users_token_never_asks_the_installation_route():
    """The user route is unchanged: `/user` answered, so the installation is never asked."""
    # arrange
    get = _api(_two_products())

    # act
    workflowscensus.measure(get, "me")

    # assert
    assert not [path for path in get.asked if path.startswith("/installation")]  # type: ignore[attr-defined]


def test_a_token_neither_route_answers_is_red_with_both_answers():
    # arrange: `/user` refused and no installation either - a failed probe is not a result
    answers = _two_products()
    del answers["/user"]

    # act / assert
    with pytest.raises(github.Unanswered) as exc:
        workflowscensus.repositories(_api(answers), "me")
    assert "GET /user answered 404" in str(exc.value)
    assert "GET /installation/repositories" in str(exc.value)


def test_a_selected_installation_is_red_naming_the_public_repositories_it_lacks():
    # arrange: installed on alpha alone; the owner has one more public repository the App cannot reach
    answers = _as_installation(_two_products(), selection="selected")
    answers[_INSTALLED + "1"] = {"total_count": 1, "repository_selection": "selected",
                                 "repositories": [{"full_name": "me/alpha"}]}
    answers[f"/users/me/repos?type=owner&per_page={workflowscensus.PER_PAGE}&page=1"] = [
        {"full_name": "me/alpha"}, {"full_name": "me/notes"}]

    # act / assert
    with pytest.raises(github.Unanswered, match="`repository_selection: selected`, not `all`") as exc:
        workflowscensus.measure(_api_as_app(answers), "me")
    assert "me/notes" in str(exc.value)
    assert "which private ones it lacks this token cannot see" in str(exc.value)


def test_an_installation_answer_without_a_selection_is_red_not_all():
    # arrange
    answers = _as_installation(_two_products(), selection=None)
    answers[f"/users/me/repos?type=owner&per_page={workflowscensus.PER_PAGE}&page=1"] = []

    # act / assert
    with pytest.raises(github.Unanswered, match=r"`repository_selection: \(absent\)`"):
        workflowscensus.measure(_api_as_app(answers), "me")


def test_an_installation_of_another_account_is_red_naming_what_it_reaches():
    # arrange
    answers = _as_installation(_two_products())
    answers[_INSTALLED + "1"] = {"total_count": 1, "repository_selection": "all",
                                 "repositories": [{"full_name": "them/x"}]}

    # act / assert
    with pytest.raises(github.Unanswered, match="them/x, which me does not own"):
        workflowscensus.repositories(_api_as_app(answers), "me")


def test_the_installation_list_is_paged_until_its_total_count():
    # arrange
    full = [{"full_name": f"me/r{n}"} for n in range(workflowscensus.PER_PAGE)]
    total = workflowscensus.PER_PAGE + 1
    answers: dict[str, object] = {
        _INSTALLED + "1": {"total_count": total, "repository_selection": "all", "repositories": full},
        _INSTALLED + "2": {"total_count": total, "repository_selection": "all",
                           "repositories": [{"full_name": "me/z"}]}}

    # act
    names = workflowscensus.repositories(_api_as_app(answers), "me")

    # assert
    assert len(names) == total and "me/z" in names


def test_an_installation_list_that_ends_short_of_its_total_count_is_red():
    # arrange
    answers: dict[str, object] = {
        _INSTALLED + "1": {"total_count": 3, "repository_selection": "all", "repositories": [{"full_name": "me/a"}]},
        _INSTALLED + "2": {"total_count": 3, "repository_selection": "all", "repositories": []}}

    # act / assert
    with pytest.raises(github.Unanswered, match="ended the list at 1 of the 3"):
        workflowscensus.repositories(_api_as_app(answers), "me")


def test_the_task_reads_the_minted_app_token_before_the_users(monkeypatch, tmp_path):
    """A `token: app` leaf's step hands the token in GH_APP_TOKEN; `githubpackages.token()` is not asked then."""
    # arrange
    minted = "ghs_installation0token"
    seen: list[str] = []
    monkeypatch.setattr(context, "_current", ProductContext("me", tmp_path, tmp_path / "me.yaml"))
    monkeypatch.setattr(gitops, "origin_url", lambda: "https://github.com/me/me.git")
    monkeypatch.delenv("GITHUB_REPOSITORY", raising=False)  # set on a CI runner, it would name the owner
    monkeypatch.setenv("GH_APP_TOKEN", minted)
    monkeypatch.setattr(githubpackages, "token", lambda: pytest.fail("the user's token was asked for"))
    monkeypatch.setattr(workflowscensus, "_http",
                        lambda api, token: seen.append(token) or _api_as_app(_as_installation(_two_products())))

    # act
    rc = workflowscensus.census("site/data/census.json")

    # assert
    assert rc == 0 and seen == [minted]


def test_a_bound_owner_is_the_population_not_the_origins(monkeypatch, tmp_path):
    # arrange
    answers = _two_products()
    answers["/user"] = {"login": "you"}
    answers[f"/user/repos?affiliation=owner&per_page={workflowscensus.PER_PAGE}&page=1"] = [{"full_name": "you/x"}]
    answers["/repos/you/x/contents/"] = [{"name": "x.sh", "type": "file"}, {"name": "x.yaml", "type": "file"}]
    answers["/repos/you/x/contents/x.yaml"] = _file("product: x\nwords: 2\n")
    monkeypatch.setattr(context, "_current", ProductContext("me", tmp_path, tmp_path / "me.yaml"))
    monkeypatch.setattr(gitops, "origin_url", lambda: "https://github.com/me/me.git")
    monkeypatch.delenv("GH_APP_TOKEN", raising=False)
    monkeypatch.setattr(githubpackages, "token", lambda: TOKEN)
    monkeypatch.setattr(workflowscensus, "_http", lambda api, token: _api(answers))

    # act
    rc = workflowscensus.census("site/data/census.json", owner="you")

    # assert
    assert rc == 0
    data = json.loads((tmp_path / "site/data/census.json").read_text(encoding="utf-8"))
    assert data["owner"] == "you" and [p["repository"] for p in data["products"]] == ["you/x"]


@contextlib.contextmanager
def _routes(answers: dict[str, tuple[int, object]]):
    """A real HTTP server on loopback answering each path with its (status, body), and no `X-OAuth-Scopes`
    header, as an App installation token's answers carry none."""
    class Answer(http.server.BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802 - the stdlib's name
            status, body = answers.get(self.path, (404, {"message": "Not Found"}))
            raw = json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def log_message(self, *args):
            pass
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Answer)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()


def test_the_probe_over_real_http_takes_the_installation_route_on_a_403_from_user():
    # arrange
    answers = {"/user": (403, {"message": "Resource not accessible by integration"}),
               _INSTALLED + "1": (200, {"total_count": 1, "repository_selection": "all",
                                        "repositories": [{"full_name": "me/a"}]})}
    with _routes(answers) as api:
        # act
        names = workflowscensus.repositories(workflowscensus._http(api, TOKEN), "me")

    # assert
    assert names == {"me/a": True}


#: GitHub's own answers for the root listing, read 2026-12-24: a repository without a commit, and one that is not there.
_EMPTY = (404, {"message": "This repository is empty.", "status": "404"})
_NOT_FOUND = (404, {"message": "Not Found", "status": "404"})


def _with_one_more(answer: tuple[int, object]) -> dict[str, tuple[int, object]]:
    """`_two_products` over real HTTP with a fourth repository, `me/fresh`, whose root listing gets `answer`."""
    answers = _two_products()
    listed = answers[f"/user/repos?affiliation=owner&per_page={workflowscensus.PER_PAGE}&page=1"]
    listed.append({"full_name": "me/fresh"})                                            # type: ignore[attr-defined]
    return {**{path: (200, body) for path, body in answers.items()}, "/repos/me/fresh/contents/": answer}


def test_an_empty_repository_is_passed_over_and_the_others_are_counted():
    # arrange: si#1348
    with _routes(_with_one_more(_EMPTY)) as api:
        # act
        found = workflowscensus.measure(workflowscensus._http(api, TOKEN), "me")

    # assert
    assert [p.repository for p in found.products] == ["me/alpha", "me/swi-repo"] and found.left_out == ()


@pytest.mark.parametrize("answer", [_NOT_FOUND, (409, _EMPTY[1]), (404, {"message": "This repository is empty"})])
def test_any_other_refusal_of_a_root_listing_stays_red(answer):
    # arrange: a bare 404, the words with another status, and words GitHub does not use
    with _routes(_with_one_more(answer)) as api:
        # act / assert
        with pytest.raises(github.Unanswered, match=f"/repos/me/fresh/contents/ answered {answer[0]}"):
            workflowscensus.measure(workflowscensus._http(api, TOKEN), "me")


def test_the_words_for_an_empty_repository_excuse_no_other_path():
    # arrange: the root listing was answered, so a file below it cannot be missing for that reason
    answers = {**_with_one_more((200, [])), "/repos/me/alpha/contents/alpha.yaml": _EMPTY}
    with _routes(answers) as api:
        # act / assert
        with pytest.raises(github.Unanswered, match="alpha.yaml answered 404"):
            workflowscensus.measure(workflowscensus._http(api, TOKEN), "me")


def test_the_probe_over_real_http_is_red_when_both_routes_refuse():
    # arrange: a user's token GitHub no longer accepts, and the installation route refusing it as it does
    answers = {"/user": (401, {"message": "Bad credentials"}),
               _INSTALLED + "1": (401, {"message": "Bad credentials"})}
    with _routes(answers) as api:
        # act / assert
        with pytest.raises(github.Unanswered, match="answered 401: Bad credentials.*answered 401: Bad credentials"):
            workflowscensus.repositories(workflowscensus._http(api, TOKEN), "me")


def test_a_selected_installation_stays_red_for_its_selection_when_the_public_list_fails_too():
    """Review F4: the public list only names what the selection lacks; its own failure must not replace the
    verdict."""
    # arrange: no `/users/me/repos` answer at all
    answers = _as_installation(_two_products(), selection="selected")

    # act / assert
    with pytest.raises(github.Unanswered) as exc:
        workflowscensus.measure(_api_as_app(answers), "me")
    assert "`repository_selection: selected`, not `all`" in str(exc.value)
    assert "GET /users/me/repos" in str(exc.value) and "404" in str(exc.value)
