"""si#1476: a GitHub Release carries the PDFs `build:documents` rendered and, where the repository is private or the product asks, the Allure
report of its own run. `release:github-publish` attaches both right before it publishes."""
from __future__ import annotations

import json
import re
import subprocess
import time

import pytest
import yaml

import githubstandin
from simplon.manifest import artifactsection, catalogue, context, load as manifest_mod, signatures
from simplon.tasks import allure, cipipeline, gitops, githubrelease, releasefiles, runreport, workflowgen

MANIFEST = """\
product: app
words: 2
documents: {source: docs, files: {arc42.adoc: {}}}
commands:
  ship: { impl: "simplon.test_impls:nullary", help: "Ship.", unattended: true }
artifacts:
  app-release: { kind: release }
  app-notes: { kind: release-notes, path: build/release/notes.md }
ci:
  build:
    tasks:
      documents: { command: "build:documents" }
  test:
    tasks:
      price: { command: ship, level: unit, type: functional }
  release:
    tasks:
      check: { command: "release:check" }
      notes: { command: "release:notes", produces: { release-notes: app-notes } }
      draft: { command: "release:github-draft", consumes: { release-notes: app-notes } }
      tag: { command: "release:tag" }
      publish: { command: "release:github-publish" }
      all: { depends_on: [check, notes, test price, draft, tag, publish], passes: [tag], produces: { release: app-release },
             stop_on_failure: true, help: "The release." }
"""
PUBLISH = 'publish: { command: "release:github-publish" }'


def _release(text: str) -> dict:
    data = yaml.safe_load(text)
    loaded = manifest_mod.load(text, catalogue=catalogue.load(), manifest_path="app.yaml")
    entry = next(each for each in cipipeline.workflows(loaded, data, product="app") if each.key == "release")
    jobs = yaml.safe_load(workflowgen.render(entry, manifest=loaded, product="app", source="app.yaml",
                                             artifacts=artifactsection.declared(data)))["jobs"]
    for name, job in jobs.items():      # every rendered workflow of this file: an id names one step of its job
        ids = [step["id"] for step in job.get("steps", ()) if "id" in step]
        assert len(ids) == len(set(ids)), (name, ids)
    return jobs


def _with(words: str) -> str:
    return MANIFEST.replace(PUBLISH, f'publish: {{ command: "release:github-publish", with: {{ {words} }} }}')


def _ran(job: dict) -> list[str]:
    return [str(step["run"]).removeprefix("exec ./app.sh ") for step in job["steps"] if "./app.sh " in str(step.get("run"))]


def _steps(job: dict, words: str) -> list[dict]:
    return [step for step in job["steps"] if f"./app.sh {words}" in str(step.get("run"))]


# --- the derived release.yml --------------------------------------------------------------------------------------


def test_the_release_job_renders_the_documents_before_anything_is_public_and_the_report_before_the_publish():
    # act
    jobs = _release(MANIFEST)
    ran = _ran(jobs["release"])

    # assert: no job more, and the order
    assert list(jobs) == ["release"]
    assert next(at for at, line in enumerate(ran) if line.startswith("release check")) < ran.index("build documents") < next(
        at for at, line in enumerate(ran) if line.startswith("release draft"))
    first = ran.index("test report")
    assert ran.index("test price") < next(at for at, line in enumerate(ran) if line.startswith("release tag")) < first
    assert [line.startswith("release publish") for line in ran[first + 1:first + 3]] == [True, True]
    assert ran[-1] == "test report", "the run's own report is still made last"


def test_the_report_of_the_release_can_neither_hold_it_nor_stop_it():
    report = _steps(_release(MANIFEST)["release"], "test report")[0]
    assert report["continue-on-error"] is True and report["timeout-minutes"] == cipipeline.REPORT_TIMEOUT_MINUTES
    assert report["if"] == "${{ github.event.repository.private }}"
    assert report["env"]["DELIVERY_TEST_RELEASE"] == "true" and json.loads(report["env"]["DELIVERY_TEST_HERE"]) == ["test-price"]


def test_a_rehearsal_says_what_it_would_attach():
    dry, real = _steps(_release(MANIFEST)["release"], "release publish")
    assert dry["if"] == "${{ inputs.dry_run }}" and dry["run"].endswith("--dry-run")
    assert real["if"] == "${{ !inputs.dry_run }}" and "--dry-run" not in real["run"]
    assert dry["env"]["DELIVERY_TEST_RELEASE"] == real["env"]["DELIVERY_TEST_RELEASE"] == "true"


def test_a_product_that_asks_has_its_report_made_in_any_repository():
    assert "if" not in _steps(_release(_with("report: true"))["release"], "test report")[0]


def test_a_product_says_no_to_either():
    no_report, no_documents = _release(_with("report: false"))["release"], _release(_with("documents: false"))["release"]
    assert _ran(no_report).count("test report") == 1 and "build documents" in _ran(no_report)
    assert _ran(no_documents).count("test report") == 2 and "build documents" not in _ran(no_documents)


def _bare(text: str) -> str:
    return text.replace('      documents: { command: "build:documents" }\n', "      app: { command: ship }\n").replace(
        "documents: {source: docs, files: {arc42.adoc: {}}}\n", "")


@pytest.mark.parametrize("text", [
    _bare(MANIFEST).replace("test price, ", ""),
    _with("documents: false, report: false"),
    _with("dry_run: true"),
    MANIFEST.replace(f"      {PUBLISH}\n", "").replace("tag, publish]", "tag]")],
    ids=["neither documents nor a test", "no to both", "pinned to a rehearsal", "no GitHub Release"])
def test_nothing_changes_for_a_release_that_carries_nothing(text, monkeypatch):
    from simplon.tasks import releasepipeline
    now = _release(text)
    monkeypatch.setattr(releasepipeline, "_carrying", lambda manifest, data, jobs: tuple(jobs))
    assert now == _release(text)


def test_documents_the_release_renders_itself_are_not_rendered_twice():
    ran = _ran(_release(MANIFEST.replace("[check, notes,", "[check, notes, build documents,"))["release"])
    assert ran.count("build documents") == 1


def test_documents_kept_out_of_the_workflows_are_not_rendered_here():
    text = MANIFEST.replace('{ command: "build:documents" }', '{ command: "build:documents", ci: { skip: "by hand" } }')
    assert "build documents" not in _ran(_release(text)["release"])


NATIVE = MANIFEST.replace("price: { command: ship, level: unit, type: functional }",
                          "price: { command: ship, level: unit, type: functional }\n"
                          "      mac: { depends_on: [mac-app], help: m, ci: { cadence: nightly, runner: github-macos-arm64 } }\n"
                          "      mac-app: { command: ship, level: system, type: functional }").replace(
                              "test price, draft", "test price, test mac, draft")


@pytest.mark.parametrize("cached", [False, True])
def test_the_report_holds_the_tests_of_every_job_before_the_publish(cached):
    # act
    jobs = _release(NATIVE + ("handoffs: cache\n" if cached else ""))
    job = jobs["release"]
    report = _steps(job, "test report")
    plan = {unit["name"]: unit["levels"] for unit in json.loads(report[0]["env"]["DELIVERY_TEST_PLAN"])}

    # assert: one here, and the workflow's own in its last job
    assert len(report) == 1 and "test report" in _ran(jobs["test-report"])
    mac = next(name for name in plan if name != "release")
    assert plan == {"release": ["test-price"], mac: ["test-mac-app"]} and mac in job["needs"]
    assert report[0]["env"]["DELIVERY_TEST_NEEDS"] == "${{ toJSON(needs) }}"
    assert "needs.release." not in str(job), "its own results are here already"
    assert job["env"]["DELIVERY_TEST_JOB"] == "release"
    at = job["steps"].index(report[0])
    fetching = [step for step in job["steps"][:at] if "test-results" in str(step) and "Hand" not in str(step.get("name"))]
    assert fetching, job["steps"]
    for step in fetching:
        assert step["timeout-minutes"] == 5 and step["continue-on-error"] is True
        assert step["if"].startswith("${{ github.event.repository.private")


OUTSIDE = MANIFEST.replace("tag, publish]", "tag]")


def test_a_publish_in_a_job_of_its_own_gets_both_there():
    # act
    jobs = _release(OUTSIDE)
    job = jobs["publish"]
    report, = _steps(job, "test report")

    # assert: the release job hands its results on, and nothing else changes in it
    assert list(jobs) == ["release", "publish"] and job["needs"] == "release"
    assert "build documents" in _ran(job) and "build documents" not in _ran(jobs["release"])
    assert any("Hand the test results" in str(step.get("name")) for step in jobs["release"]["steps"])
    assert report["if"] == "${{ !inputs.dry_run && github.event.repository.private }}"
    assert [unit["name"] for unit in json.loads(report["env"]["DELIVERY_TEST_PLAN"])] == ["release"]
    assert [step["if"] for step in _steps(job, "release publish")] == ["${{ !inputs.dry_run }}"]


def test_the_permissions_stay_as_they_are():
    for text in (MANIFEST, NATIVE, OUTSIDE):
        bare = text.replace(PUBLISH, 'publish: { command: "release:github-publish", with: { documents: false, report: false } }')
        said, was = _release(text), _release(bare)
        assert {name: job.get("permissions") for name, job in said.items()} == {name: job.get("permissions") for name, job in was.items()}


@pytest.mark.parametrize("words", ['report: "no"', "report: 1", 'documents: "yes"'])
def test_an_answer_that_is_neither_true_nor_false_is_refused(words):
    name = words.split(":")[0]
    params = signatures.bindable(githubrelease.publish)
    with pytest.raises(ValueError, match=f"pins {name}: .* takes a bool there - write true or false unquoted"):
        signatures.check_pinned_types(params, yaml.safe_load(f"{{ {words} }}"), where="w", impl="publish")
    signatures.check_pinned_types(params, {"report": True, "documents": False}, where="w", impl="publish")


# --- what the publish attaches --------------------------------------------------------------------------------------


@pytest.fixture
def product(tmp_path, monkeypatch):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m",
                    "start"], check=True)
    _manifest(tmp_path, monkeypatch, MANIFEST)
    gitops.configure(tmp_path)
    monkeypatch.setattr(gitops, "remote_tag_commit", lambda name: "a" * 40)
    monkeypatch.setattr(gitops, "remote_tags", lambda: ["v1.0.0"])
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    monkeypatch.setenv(runreport.RELEASE_ENV, "true")
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    _pdf(tmp_path, "arc42.pdf")
    made = tmp_path / "build/release-report/allure.html"
    made.parent.mkdir(parents=True)
    made.write_text("<html>report 1</html>", encoding="utf-8")
    return tmp_path


def _manifest(root, monkeypatch, text: str) -> None:
    (root / "app.yaml").write_text(text, encoding="utf-8")
    monkeypatch.setattr(context, "_current", context.ProductContext("app", root, root / "app.yaml"))


def _pdf(root, name: str, text: str = "%PDF-1.7 a") -> None:
    path = root / "build/docToolchain/pdf" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


@pytest.fixture
def api(product, monkeypatch):
    shared = githubstandin.state(repo={"full_name": githubstandin.REPO, "visibility": "private"})
    shared["releases"].append(githubstandin.release(7, "v1.0.0", draft=True))
    base, stop = githubstandin.serve(shared)
    monkeypatch.setenv("GITHUB_TOKEN", "fake-token-839")
    monkeypatch.setenv("GITHUB_API_URL", base)
    monkeypatch.setenv("GITHUB_REPOSITORY", githubstandin.REPO)
    yield shared
    stop()


def _names(api) -> list[str]:
    return sorted(each["name"] for each in api["assets"])


def _public(api) -> bool:
    return not api["releases"][0]["draft"]


BOTH = ["allure-report-v1.0.0.html", "arc42-v1.0.0.pdf"]


def test_the_publish_attaches_the_pdfs_and_the_report_with_the_version_and_then_publishes(api, product):
    _pdf(product, "guide/Über uns.pdf", "%PDF-1.7 b")
    assert githubrelease.publish("v1.0.0") == 0
    assert _names(api) == [*BOTH, "guide-Uber-uns-v1.0.0.pdf"] and _public(api)
    wrote = [method for method, path, _ in api["requests"] if method in ("POST", "PATCH")]
    assert wrote == ["POST", "POST", "POST", "PATCH"], "a published release may take no asset"
    assert sorted(api["asset_bytes"].values()) == [b"%PDF-1.7 a", b"%PDF-1.7 b", b"<html>report 1</html>"]


def test_a_rerun_attaches_once_and_a_report_made_again_replaces_the_first(api, product, monkeypatch):
    # arrange: the first attempt attached both, and GitHub refused the publish
    api["fail"][("PATCH", "/repos/o/n/releases/")] = 500
    assert githubrelease.publish("v1.0.0") == 1 and _names(api) == BOTH and not _public(api)
    api["fail"].clear()
    (product / "build/release-report/allure.html").write_text("<html>report 2</html>", encoding="utf-8")

    # act
    assert githubrelease.publish("v1.0.0") == 0

    # assert
    assert _names(api) == BOTH and _public(api)
    now = {each["name"]: api["asset_bytes"][each["id"]] for each in api["assets"]}
    assert now["allure-report-v1.0.0.html"] == b"<html>report 2</html>"
    assert len([1 for method, path, _ in api["requests"] if path.startswith("/uploads/")]) == 3, "the same PDF is not sent again"


@pytest.mark.parametrize("seen", ["public", "internal", None])
def test_only_a_private_repository_has_the_report_by_itself(api, seen, capsys):
    api["repo"] = {"full_name": githubstandin.REPO, **({"visibility": seen} if seen else {})}
    assert githubrelease.publish("v1.0.0") == 0
    said = capsys.readouterr()
    assert _names(api) == ["arc42-v1.0.0.pdf"] and _public(api)
    assert (f"this repository is {seen}" if seen else "GitHub did not say whether this repository is private") in said.out + said.err
    assert "report: true" in said.out + said.err


def test_a_public_product_that_asks_has_the_report(api):
    api["repo"]["visibility"] = "public"
    assert githubrelease.publish("v1.0.0", report=True) == 0 and _names(api) == BOTH


def test_a_product_that_says_no_has_neither(api):
    assert githubrelease.publish("v1.0.0", documents=False, report=False) == 0 and _names(api) == [] and _public(api)


def test_a_report_of_an_earlier_attempt_does_not_stay_where_none_may_be(api, capsys):
    api["fail"][("PATCH", "/repos/o/n/releases/")] = 500
    githubrelease.publish("v1.0.0")
    api["fail"].clear()
    api["repo"]["visibility"] = "public"

    # act / assert: one that cannot be taken off keeps the release a draft
    api["fail"][("DELETE", "/repos/o/n/releases/assets/")] = 500
    assert githubrelease.publish("v1.0.0") == 1 and not _public(api)
    assert "could not be taken off the draft" in capsys.readouterr().err
    api["fail"].clear()
    assert githubrelease.publish("v1.0.0") == 0 and _names(api) == ["arc42-v1.0.0.pdf"]


@pytest.mark.parametrize("seen", ["public", "private"])
def test_a_report_the_product_attaches_itself_under_that_name_stays_as_it_is(api, product, monkeypatch, seen):
    # arrange: as `release:github-attach` left it
    githubrelease.publish("v1.0.0", dry_run=True)
    api["fail"][("PATCH", "/repos/o/n/releases/")] = 500
    githubrelease.publish("v1.0.0")
    api["fail"].clear()
    api["repo"]["visibility"] = seen
    before = [each for each in api["assets"] if each["name"].startswith("allure")]
    (product / "build/release-report/allure.html").write_text("<html>another</html>", encoding="utf-8")
    _manifest(product, monkeypatch, MANIFEST.replace(
        "artifacts:\n", 'artifacts:\n  mine: { kind: file, path: mine.html, asset_name: "allure-report-{tag}.html" }\n'))

    # act / assert
    assert githubrelease.publish("v1.0.0") == 0 and before
    assert [each for each in api["assets"] if each["name"].startswith("allure")] == before


def test_a_pdf_that_is_a_link_is_not_attached(api, product):
    (product / "elsewhere.pdf").write_text("%PDF-1.7 x", encoding="utf-8")
    (product / "build/docToolchain/pdf/link.pdf").symlink_to(product / "elsewhere.pdf")
    assert githubrelease.publish("v1.0.0", report=False) == 0 and _names(api) == ["arc42-v1.0.0.pdf"]


def test_an_earlier_report_that_may_be_on_the_draft_is_not_published_as_none(api, product, monkeypatch, capsys):
    # arrange: an attempt put its report there, and this one can neither replace nor remove it
    api["fail"][("PATCH", "/repos/o/n/releases/")] = 500
    githubrelease.publish("v1.0.0")
    api["fail"].clear()
    (product / "build/release-report/allure.html").write_text("<html>report 2</html>", encoding="utf-8")
    api["fail"][("DELETE", "/repos/o/n/releases/assets/")] = 500

    # act / assert
    assert githubrelease.publish("v1.0.0") == 1 and not _public(api)
    assert "could not be taken off the draft" in capsys.readouterr().err


def test_a_report_that_was_not_made_stops_nothing_and_is_a_warning_on_the_page(api, product, capsys):
    (product / "build/release-report/allure.html").unlink()
    assert githubrelease.publish("v1.0.0") == 0
    assert _names(api) == ["arc42-v1.0.0.pdf"] and _public(api)
    assert "::warning title=The release carries no test report::v1.0.0: none was made in this run" in capsys.readouterr().out


def test_a_report_github_does_not_take_stops_nothing(api, product, capsys):
    (product / "build/docToolchain/pdf/arc42.pdf").unlink()
    api["fail"][("POST", "/uploads/")] = 403
    assert githubrelease.publish("v1.0.0") == 0 and _public(api)
    assert "::warning title=The release carries no test report::" in capsys.readouterr().out


def test_a_pdf_github_does_not_take_keeps_the_draft(api, capsys):
    api["fail"][("POST", "/uploads/")] = 403
    assert githubrelease.publish("v1.0.0") == 1 and not _public(api)
    assert "arc42-v1.0.0.pdf could not be attached" in capsys.readouterr().err


def test_a_rehearsal_attaches_nothing_and_names_each_file(api, capsys):
    assert githubrelease.publish("v1.0.0", dry_run=True) == 0
    said = capsys.readouterr()
    assert all(f"as {name}" in said.out + said.err for name in BOTH)
    assert [method for method, _, _ in api["requests"] if method != "GET"] == []


def test_two_pdfs_whose_names_become_one_are_numbered(api, product):
    _pdf(product, "a b.pdf"), _pdf(product, "a-b.pdf")
    assert githubrelease.publish("v1.0.0", report=False) == 0
    assert _names(api) == ["a-b-2-v1.0.0.pdf", "a-b-v1.0.0.pdf", "arc42-v1.0.0.pdf"]


def test_a_pdf_the_product_attaches_itself_is_not_there_twice(api, product, monkeypatch):
    _manifest(product, monkeypatch, MANIFEST.replace("artifacts:\n", "artifacts:\n  book: { kind: file, path: build/docToolchain/pdf/"
                                                                     'arc42.pdf, asset_name: "book-{tag}.pdf" }\n'))
    assert githubrelease.publish("v1.0.0") == 0 and _names(api) == ["allure-report-v1.0.0.html"]


def test_documents_without_a_pdf_are_said_and_stop_nothing(api, product, capsys):
    (product / "build/docToolchain/pdf/arc42.pdf").unlink()
    assert githubrelease.publish("v1.0.0") == 0 and _public(api)
    assert "::warning title=The release carries no documents::v1.0.0: there is no PDF under build/docToolchain/pdf/" in capsys.readouterr().out


def test_by_hand_an_older_render_is_not_taken_and_nothing_is_said_of_a_report(api, monkeypatch, capsys):
    monkeypatch.delenv("GITHUB_ACTIONS")
    monkeypatch.delenv(runreport.RELEASE_ENV)
    monkeypatch.setattr(runreport, "run_of", lambda: ("run", time.time() + 60))
    assert githubrelease.publish("v1.0.0") == 0 and _names(api) == []
    said = capsys.readouterr()
    assert "are not of this run" in said.out + said.err and "test report" not in said.out + said.err


def test_a_product_with_neither_asks_github_nothing_more(api, product, monkeypatch):
    _manifest(product, monkeypatch, _bare(MANIFEST))
    monkeypatch.delenv(runreport.RELEASE_ENV)
    assert githubrelease.publish("v1.0.0") == 0
    assert [(method, path) for method, path, _ in api["requests"]] == [
        ("GET", "/repos/o/n"), ("GET", "/repos/o/n/releases"), ("PATCH", "/repos/o/n/releases/7")]


# --- the report of the release ------------------------------------------------------------------------------------


@pytest.fixture
def rendered(product, monkeypatch):
    """`test:report` with a renderer that writes down what it was given."""
    def render(reports, results=None, *, prefix="allure"):
        path = product / "build" / "reports" / f"{prefix}-20270101-000000.html"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("\n".join(sorted(each.read_text(encoding="utf-8") for each in __import__("pathlib").Path(results).iterdir())))
        return allure.Render(report=str(path), tool="allure")
    monkeypatch.setattr(allure, "render_report", render)
    monkeypatch.setattr(runreport, "_reports", lambda cfg=None: product / "build" / "reports")
    return product


def _handed(where, slug: str, job: str, attempt: str) -> None:
    where.mkdir(parents=True)
    (where / runreport.RECORD).write_text(json.dumps({
        "slug": slug, "heading": slug, "level": ["unit"], "type": ["functional"], "job": job, "attempt": attempt, "state": "passed",
        "line": "passed", "cases": 1, "red": 0, "started": 1, "run": "r"}), encoding="utf-8")
    (where / "TEST-a.xml").write_text(f'<testsuite name="s" tests="1"><testcase classname="C" name="of_{job}"/></testsuite>', encoding="utf-8")


def test_the_report_has_its_own_jobs_results_and_those_of_the_jobs_before(rendered, monkeypatch, capsys):
    # arrange: the second attempt of `release`, whose own results nothing has handed on
    reports = rendered / "build/reports"
    _handed(reports / runreport.HANDINS / "test-price", "test-price", "release", "9.2")
    _handed(reports / runreport.JOBS / "mac/levels/test-mac", "test-mac", "mac", "9.1")
    units = [runreport.Unit("release", "release", "attempt", ("test-price",)), runreport.Unit("mac", "mac", "attempt", ("test-mac",))]
    monkeypatch.setenv(runreport.PLAN_ENV, json.dumps([unit._asdict() for unit in units]))
    monkeypatch.setenv(runreport.NEEDS_ENV, json.dumps({"mac": {"result": "success", "outputs": {"attempt": "9.1"}}}))
    monkeypatch.setenv(runreport.JOB_ENV, "release")
    monkeypatch.setenv(runreport.ATTEMPT_ENV, "9.2")

    # act
    assert runreport.render_jobs().ok

    # assert: in the one place the publish looks, and no second file among the run's own
    said = runreport.for_the_release().read_text(encoding="utf-8")
    assert "of_release" in said and "of_mac" in said and "::warning" not in capsys.readouterr().out
    assert list(reports.glob("*.html")) == []


def test_a_test_that_comes_after_the_publish_is_named_as_such(rendered, monkeypatch):
    monkeypatch.setenv(runreport.HERE_ENV, "[]")
    assert runreport.render(None).ok
    said = runreport.for_the_release().read_text(encoding="utf-8")
    assert runreport.NOT_BEFORE_THE_RELEASE in said and runreport.NOT_IN_THIS_WORKFLOW not in said


def test_a_report_that_could_not_be_made_leaves_none_of_an_earlier_attempt(rendered, monkeypatch):
    monkeypatch.setattr(allure, "render_report", lambda *a, **k: allure.Render(tool="docker"))
    assert not runreport.render(None).ok and not runreport.for_the_release().exists()


def test_the_names_are_ones_github_keeps():
    for tag in ("v1.0.0", "build/2027 01"):
        assert githubrelease._KEPT_NAME.fullmatch(releasefiles.report_name(tag)) and re.search(r"\.html$", releasefiles.report_name(tag))
