"""si#1315: `release:nuget` holds what it pushes to the test record and to the feed, and `test:nuget` writes that record.

What a real `dotnet`, a real feed and a real package do is `test_nuget_e2e.py`'s, and the upload itself is
`test_nuget_push.py`'s; here are the decisions.

AAA; the name states the behaviour under test.
"""
import hashlib
import io
import json
import zipfile

import pytest

from simplon.kernel.run import Result
from simplon.manifest import context, results
from simplon.manifest.context import ProductContext
from simplon.tasks import maven, nuget

from nugetpackage import nupkg

MANIFEST = """
product: demo
words: 2
artifacts:
  lib:
    kind: nuget
    registry: nuget.pkg.github.com/Owner
    image: mcr.microsoft.com/dotnet/sdk:9.0
    path: build/nuget
    tag: 1.4.0
  lib-check: { kind: test-result, path: build/test/lib.json }
"""
RELATIVE = "build/nuget/Core.1.4.0.nupkg"
TOKEN = "ghp_RECOGNISABLE_SECRET"
SEARCH = "query?q=&take=1"
INDEX = "https://nuget.pkg.github.com/Owner/index.json"
PUSHED_TO = "https://nuget.pkg.github.com/Owner/"


@pytest.fixture(autouse=True)
def product(tmp_path, monkeypatch):
    (tmp_path / "demo.yaml").write_text(MANIFEST, encoding="utf-8")
    monkeypatch.setattr(context, "_current", ProductContext("demo", tmp_path, tmp_path / "demo.yaml"))
    (tmp_path / "nuget.config").write_text(nuget.config_text("github", INDEX, "Owner"), encoding="utf-8")
    monkeypatch.setenv("GITHUB_TOKEN", TOKEN)
    monkeypatch.setattr(nuget.docker, "ensure_docker", lambda: None)
    monkeypatch.setattr(nuget.docker, "user_args", lambda: [])
    (tmp_path / "build" / "nuget").mkdir(parents=True)
    (tmp_path / RELATIVE).write_bytes(nupkg())
    return tmp_path


@pytest.fixture
def pushes(monkeypatch):
    """The packages handed to the upload, none of them sent."""
    seen: list = []

    def _publish(registry, address, package, version, token):
        assert (registry, address, version, token) == ("nuget.pkg.github.com/Owner", PUSHED_TO, "1.4.0", TOKEN)
        seen.append(package.reference)
        return 0
    monkeypatch.setattr(nuget, "_publish", _publish)
    return seen


@pytest.fixture
def feed(monkeypatch):
    """What the feed answers, by the url's last part; 404 for any other file. `asked` is every url. `SEARCH` is the
    question that needs a valid token, answered as for one."""
    answers: dict = {SEARCH: (200, b'{"data":[]}'), "index.json": (200, json.dumps(
        {"resources": [{"@id": PUSHED_TO.rstrip("/"), "@type": "PackagePublish/2.0.0"}]}).encode())}
    answers["asked"] = asked = []

    def _get(url, token):
        assert token == TOKEN
        asked.append(url)
        return maven.askagain.Answer(*answers.get(url.rsplit("/", 1)[-1], (404, b"")))
    monkeypatch.setattr(maven, "_get", _get)
    return answers


def _tested(*files, data=None):
    """Subjects for `files` as they are on disk, or with the sha256 of `data`."""
    root = context.current().root
    return tuple(results.Subject("lib-check", each, "sha256:" + hashlib.sha256(
        data if data is not None else (root / each).read_bytes()).hexdigest()) for each in files)


def _push(subjects=None, **kwargs):
    token = results._tested.set(_tested(RELATIVE) if subjects is None else subjects)
    try:
        return nuget.push("lib", **kwargs)
    finally:
        results._tested.reset(token)


# --- held to the test record ----------------------------------------------------------------------------

def test_the_tested_package_is_pushed(pushes, feed):
    assert _push() == 0
    assert pushes == [RELATIVE]
    assert feed["asked"] == ["https://nuget.pkg.github.com/Owner/download/core/1.4.0/core.1.4.0.nupkg",
                             "https://nuget.pkg.github.com/Owner/query?q=&take=1", INDEX]


def test_a_package_with_another_sha256_than_the_record_names_is_refused_before_the_feed_is_asked(pushes, feed, capsys):
    assert _push(_tested(RELATIVE, data=b"other")) == 1
    assert "changed after it was tested" in capsys.readouterr().err
    assert pushes == [] and feed["asked"] == []


def test_a_push_with_no_evidence_bound_is_refused(pushes, feed, capsys):
    assert nuget.push("lib") == 1
    assert "no evidence bound" in capsys.readouterr().err
    assert pushes == [] and feed["asked"] == []


@pytest.mark.parametrize("dry_run", [False, True])
@pytest.mark.parametrize("beside", ["Core.1.3.0.nupkg", "Core.1.4.0.snupkg", "Core.1.4.0.symbols.nupkg", "X.NUPKG"])
def test_any_other_package_in_the_folder_is_refused(product, pushes, feed, capsys, beside, dry_run):
    (product / "build" / "nuget" / beside).write_bytes(b"PK")

    assert _push(dry_run=dry_run) == 1
    assert f"holds {beside} beside the package of 1.4.0" in capsys.readouterr().err
    assert pushes == []


def test_a_second_package_of_the_version_that_no_test_ran_is_refused(product, pushes, feed, capsys):
    (product / "build" / "nuget" / "Other.1.4.0.nupkg").write_bytes(nupkg("Other"))

    assert _push() == 1
    assert "build/nuget/Other.1.4.0.nupkg was never tested" in capsys.readouterr().err
    assert pushes == []


def test_two_tested_packages_are_both_pushed(product, pushes, feed):
    other = "build/nuget/Other.1.4.0.nupkg"
    (product / other).write_bytes(nupkg("Other"))

    assert _push(_tested(RELATIVE, other)) == 0
    assert pushes == [RELATIVE, other]


# --- where a package is pushed to (si#1340) -----------------------------------------------------------------

@pytest.mark.parametrize("config", [None, "<broken>",
    '<configuration><packageSources><add key="github" value="https://nuget.pkg.github.com/Former/index.json" />'
    "</packageSources></configuration>"])
def test_the_push_reads_no_nuget_config_and_needs_no_image(product, pushes, feed, config):
    """Both were `dotnet`'s: the package goes to the feed of `registry:`, whatever a file left there names."""
    (product / "nuget.config").unlink() if config is None else (product / "nuget.config").write_text(config)
    manifest = product / "demo.yaml"
    manifest.write_text(MANIFEST.replace("    image: mcr.microsoft.com/dotnet/sdk:9.0\n", ""), encoding="utf-8")

    assert _push() == 0
    assert pushes == [RELATIVE]


def _index(address, type_="PackagePublish/2.0.0"):
    return json.dumps({"resources": [{"@id": "x", "@type": "SearchQueryService"},
                                     {"@id": address, "@type": type_}]}).encode()


@pytest.mark.parametrize("answer, said", [
    ((200, _index("http://nuget.pkg.github.com/Owner")), "names http://nuget.pkg.github.com for a push"),
    ((200, _index("https://nuget.pkg.github.com.example.org/Owner")), "names https://nuget.pkg.github.com.example.org"),
    ((200, _index("https://nuget.pkg.github.com@example.org/Owner")), "names https://example.org"),
    ((200, _index("https://nuget.pkg.github.com:8443/Owner")), "goes to https://nuget.pkg.github.com only"),
    ((200, _index("https://nuget.pkg.github.com/Owner", "PackagePublish/9")), "names no PackagePublish/2.0.0 address"),
    ((200, b"<html>"), "is not readable"), ((200, b"[]"), "is not readable"), ((200, b'{"resources":[{}]}'), "is not readable"),
    ((0, b""), "answered nothing"), ((500, b""), "answered HTTP 500"), ((401, b""), "gh auth refresh"),
])
@pytest.mark.parametrize("dry_run", [False, True])
def test_a_feed_that_names_no_address_for_the_token_is_red_before_anything_is_sent(pushes, feed, capsys, monkeypatch,
                                                                                    answer, said, dry_run):
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    feed["index.json"] = answer

    assert _push(dry_run=dry_run) == 1
    assert said in capsys.readouterr().err
    assert pushes == []


@pytest.mark.parametrize("named", ["https://nuget.pkg.github.com/Owner", "https://NuGet.pkg.github.com:443/Owner/"])
def test_the_address_ends_in_a_slash_as_nugets_own_client_writes_it(named):
    address, problem = nuget.publish_address(_index(named, ["PackagePublish/2.0.0", "x"]), "nuget.pkg.github.com/Owner")
    assert (address, problem) == (named.rstrip("/") + "/", "")


# --- held to the feed -----------------------------------------------------------------------------------

def test_the_same_content_from_another_pack_is_done(pushes, feed, capsys):
    feed["core.1.4.0.nupkg"] = (200, nupkg(core="b2", when=(2027, 2, 2, 2, 2, 2)))

    assert _push() == 0
    assert "already" in capsys.readouterr().out
    assert pushes == []


def test_other_content_is_red_and_names_each_entry(pushes, feed, capsys):
    feed["core.1.4.0.nupkg"] = (200, nupkg(dll=b"other", creator="you", extra=[("lib/net9.0/extra.dll", b"x")]))

    assert _push() == 1
    said = capsys.readouterr().err
    assert "lib/net9.0/Core.dll: other bytes" in said
    assert "lib/net9.0/extra.dll: only in the feed's package" in said
    assert "core-properties/*.psmdcp: other bytes" in said
    assert "Core.nuspec" not in said
    assert pushes == []


def test_one_package_with_other_content_keeps_the_missing_one_from_being_pushed(product, pushes, feed):
    other = "build/nuget/Other.1.4.0.nupkg"
    (product / other).write_bytes(nupkg("Other"))
    feed["other.1.4.0.nupkg"] = (200, nupkg("Other", dll=b"changed"))

    assert _push(_tested(RELATIVE, other)) == 1
    assert pushes == []


def test_only_what_the_feed_lacks_is_pushed(product, pushes, feed):
    other = "build/nuget/Other.1.4.0.nupkg"
    (product / other).write_bytes(nupkg("Other"))
    feed["core.1.4.0.nupkg"] = (200, nupkg(core="b2"))

    assert _push(_tested(RELATIVE, other)) == 0
    assert pushes == [other]


@pytest.mark.parametrize("answer, said", [((0, b""), "no answer"), ((500, b""), "HTTP 500"),
                                          ((200, b"<html>sign in</html>"), "are no package")])
@pytest.mark.parametrize("dry_run", [False, True])
def test_no_answer_from_the_feed_is_red_and_pushes_nothing(pushes, feed, capsys, answer, said, dry_run):
    feed["core.1.4.0.nupkg"] = answer

    assert _push(dry_run=dry_run) == 1
    assert said in capsys.readouterr().err
    assert pushes == []


@pytest.mark.parametrize("status", [401, 403])
def test_a_token_that_may_not_read_warns_and_pushes(pushes, feed, capsys, status):
    feed["core.1.4.0.nupkg"] = (status, b"")

    assert _push() == 0
    assert "may not read" in "".join(capsys.readouterr())
    assert pushes == [RELATIVE]


@pytest.mark.parametrize("status", [401, 403])
def test_a_token_that_may_not_read_makes_the_rehearsal_red(pushes, feed, capsys, status):
    feed["core.1.4.0.nupkg"] = (status, b"")

    assert _push(dry_run=True) == 1
    assert "this rehearsal cannot tell" in capsys.readouterr().err
    assert pushes == []


@pytest.mark.parametrize("status", [401, 403])
def test_a_404_to_a_token_the_feed_does_not_know_is_red_on_a_rehearsal_and_a_warning_before_a_push(
        pushes, feed, capsys, status):
    """GitHub answers an invalid token with 404 too, for a package that is not there (measured 2026-12-23)."""
    feed[SEARCH] = (status, b"")

    assert _push(dry_run=True) == 1
    assert f"404 for the package, and HTTP {status} to a search" in capsys.readouterr().err
    assert pushes == []
    assert _push() == 0
    assert "may not read" in "".join(capsys.readouterr())
    assert pushes == [RELATIVE]


@pytest.mark.parametrize("answer, said", [((0, b""), "no answer in 4 attempts over 0 s to a search"), ((500, b""), "HTTP 500 to a search")])
@pytest.mark.parametrize("dry_run", [False, True])
def test_a_404_and_then_no_answer_about_the_token_is_red_and_pushes_nothing(pushes, feed, capsys, answer, said, dry_run):
    feed[SEARCH] = answer

    assert _push(dry_run=dry_run) == 1
    assert said in capsys.readouterr().err
    assert pushes == []


def test_a_feed_that_does_not_answer_is_asked_about_one_package_and_not_about_the_rest(product, pushes, feed, capsys):
    """si#1434: each question to a feed that is down takes minutes."""
    for name in ("Other", "Third"):
        (product / f"build/nuget/{name}.1.4.0.nupkg").write_bytes(nupkg(name))
        feed[f"{name.lower()}.1.4.0.nupkg"] = (0, b"")
    feed["core.1.4.0.nupkg"] = (0, b"")

    assert _push(_tested(RELATIVE, "build/nuget/Other.1.4.0.nupkg", "build/nuget/Third.1.4.0.nupkg")) == 1
    said = capsys.readouterr().err
    assert len(set(feed["asked"])) == 1 and "Not asked about after that: 2 more" in said
    assert pushes == []


def test_the_rehearsal_of_a_missing_package_says_what_a_404_does_not_prove(pushes, feed, capsys):
    assert _push(dry_run=True) == 0
    said = capsys.readouterr().out
    assert f"would push {RELATIVE}" in said
    assert f"to {PUSHED_TO}" in said
    assert "The write itself is not rehearsed: whether the token may write there only the push shows" in said
    assert pushes == []


# --- what the comparison is over --------------------------------------------------------------------------

def test_a_signature_counts_as_content():
    """nuget.org adds `.signature.p7s`; this task pushes to GitHub Packages alone, which adds none."""
    signed = nuget.contents(nupkg(extra=[(".signature.p7s", b"s")]))
    assert nuget.differences(nuget.contents(nupkg()), signed) == [".signature.p7s: only in the feed's package"]


def test_a_file_that_is_no_zip_has_no_content():
    assert nuget.contents(b"PK") is None


def test_a_second_entry_of_one_name_counts():
    """A zip may hold a name twice, and a comparison by name alone would see the last one only."""
    with pytest.warns(UserWarning, match="Duplicate name"):
        twice = nupkg(dll=b"evil", extra=[("lib/net9.0/Core.dll", b"dll")])
    assert nuget.differences(nuget.contents(nupkg()), nuget.contents(twice)) == ["lib/net9.0/Core.dll: other bytes"]


def test_a_package_whose_lzma_data_is_damaged_is_no_readable_one():
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_LZMA) as archive:
        archive.writestr("a.dll", bytes(range(256)) * 40)
    damaged = bytearray(out.getvalue())
    damaged[60:90] = b"\xff" * 30

    assert nuget.contents(bytes(damaged)) is None


@pytest.mark.parametrize("data, why", [
    (b"PK", "no readable zip"), (nupkg("Other"), "names the id 'Other'"),
    (nupkg(extra=[("Two.nuspec", b"<a/>")]), "2 .nuspec files"),
])
def test_a_file_that_is_not_the_package_it_is_named_is_not_pushed(product, pushes, feed, capsys, data, why):
    (product / RELATIVE).write_bytes(data)

    assert _push() == 1
    assert why in capsys.readouterr().err
    assert pushes == []


# --- test:nuget -------------------------------------------------------------------------------------------

@pytest.fixture
def steps(product, monkeypatch):
    """Every container line of the test, with a restore that leaves what NuGet's would. `gives` is the package's entry
    in `project.assets.json`; `fails` the dotnet verb that is red; `restored` other bytes than the packed ones."""
    state = {"lines": [], "gives": {"compile": {"lib/net9.0/Core.dll": {}}}, "fails": "", "restored": None, "env": [], "logs": []}

    def _run(argv, name, *, capture=False, timeout=None):
        verb = argv[argv.index("dotnet") + 1]
        state["lines"].append((verb, argv, timeout))
        state["env"].append(open(argv[argv.index("--env-file") + 1]).read() if "--env-file" in argv else "")
        work = product / "build" / "nuget-test" / "lib"
        if verb == "restore":
            data = state["restored"] or (work / "source" / "Core.1.4.0.nupkg").read_bytes()
            for path, body in {"consumer/obj/project.assets.json": json.dumps(
                    {"targets": {"net9.0": {"Core/1.4.0": {"type": "package", **state["gives"]}}},
                     "logs": state["logs"]}).encode(),
                    "packages/core/1.4.0/core.1.4.0.nupkg": data}.items():
                (work / path).parent.mkdir(parents=True, exist_ok=True)
                (work / path).write_bytes(body)
        return Result(7 if verb == state["fails"] else 0, "", "", timed_out=state["fails"] == f"{verb} hangs")
    monkeypatch.setattr(nuget.docker, "run_container", _run)
    monkeypatch.setattr(nuget.docker, "ownership_fault", lambda *a: "")
    return state


def _record(product):
    return json.loads((product / "build" / "test" / "lib.json").read_text(encoding="utf-8"))


def test_the_record_of_a_green_test_is_the_one_the_push_takes(product, steps, pushes, feed):
    # act
    assert nuget.check("lib", results="lib-check") == 0

    # assert: through the guard a release runs under, not through a subject written here
    assert results.guarded(["lib-check"], lambda: nuget.push("lib")) == 0
    assert pushes == [RELATIVE]
    (product / RELATIVE).write_bytes(nupkg(core="b2"))
    assert results.guarded(["lib-check"], lambda: nuget.push("lib")) == 1


def test_a_package_without_dependencies_is_tested_without_network_and_token(product, steps):
    assert nuget.check("lib", timeout=42) == 0

    assert [(verb, timeout) for verb, _, timeout in steps["lines"]] == [("restore", 42), ("build", 42)]
    for _, argv, _ in steps["lines"]:
        assert argv[argv.index("--network") + 1] == "none"
        assert "--env-file" not in argv
        # the consumer's directory is all the container sees
        assert argv[argv.index("-v") + 1] == f"{product}/build/nuget-test/lib:/work"
    config = (product / "build/nuget-test/lib/consumer/nuget.config").read_text()
    assert "<clear />" in config and "github" not in config
    assert not (product / "build/nuget-test/lib/nuget.config").exists()


def test_a_dependency_gives_the_restore_the_products_feeds_and_token_and_the_build_neither(product, steps):
    (product / RELATIVE).write_bytes(nupkg(dependencies=["Dep"]))

    assert nuget.check("lib") == 0

    (_, restore, _), (_, build, _) = steps["lines"]
    assert "--network" not in restore and TOKEN in steps["env"][0]
    assert not any(TOKEN in str(each) for each in restore)
    assert build[build.index("--network") + 1] == "none" and steps["env"][1] == ""
    work = product / "build/nuget-test/lib"
    assert (work / "nuget.config").read_text() == (product / "nuget.config").read_text()
    config = (work / "consumer/nuget.config").read_text()
    assert '<packageSource key="simplon-tested"><package pattern="Core" /></packageSource>' in config
    assert '<packageSource key="github"><package pattern="*" /></packageSource>' in config


def test_a_dependency_without_a_config_comes_from_nuget_org_and_asks_for_no_token(product, steps, monkeypatch):
    (product / "nuget.config").unlink()
    (product / RELATIVE).write_bytes(nupkg(dependencies=["Dep"]))
    monkeypatch.setattr(nuget.githubpackages, "token", lambda: pytest.fail("a token was asked for"))

    assert nuget.check("lib") == 0
    assert "--network" not in steps["lines"][0][1]


def test_a_dependency_on_a_package_of_the_same_folder_needs_no_feed(product, steps, monkeypatch):
    (product / RELATIVE).write_bytes(nupkg(dependencies=["Core.Sibling"]))
    (product / "build/nuget/Core.Sibling.1.4.0.nupkg").write_bytes(nupkg("Core.Sibling"))

    nuget.check("lib")      # red here: the stand-in restores Core alone

    assert "none" in steps["lines"][0][1]


@pytest.mark.parametrize("fails, said", [("restore", "the restore failed (rc=7"), ("build", "the build failed (rc=7"),
                                         ("restore hangs", "the restore did not finish within 600 s")])
def test_a_red_step_is_red_in_the_record(product, steps, capsys, fails, said):
    steps["fails"] = fails

    assert nuget.check("lib", results="lib-check") == 1
    assert said in capsys.readouterr().err
    record = _record(product)
    assert record["verdict"] == 1 and said in record["runs"][0]["problem"]


def test_a_package_that_gives_the_project_nothing_is_red(product, steps, capsys):
    steps["gives"] = {}

    assert nuget.check("lib", results="lib-check") == 1
    assert "Core gives a project nothing" in capsys.readouterr().err


@pytest.mark.parametrize("gives, uses", [({"compile": {"lib/net9.0/Core.dll": {}}}, "extern alias tested0;\n"),
                                         ({"compile": {"lib/net9.0/_._": {}}}, ""), ({"build": {"build/Core.props": {}}}, "")])
def test_the_project_names_a_package_that_gives_the_compiler_an_assembly(product, steps, gives, uses):
    """Without the line MSBuild drops an unreadable assembly and the build is green (measured in the e2e)."""
    steps["gives"] = gives

    assert nuget.check("lib") == 0
    consumer = product / "build/nuget-test/lib/consumer"
    assert (consumer / "Uses.cs").read_text() == uses
    assert 'Include="Core" Version="[1.4.0]" Aliases="global,tested0"' in (consumer / "simplon-consumer.csproj").read_text()


def test_a_tool_package_is_red_before_anything_runs_and_the_message_says_what_can_test_it(product, steps, capsys):
    (product / RELATIVE).write_bytes(nupkg(types='<packageTypes><packageType name="DotnetTool" /></packageTypes>'))

    assert nuget.check("lib", results="lib-check") == 1
    said = capsys.readouterr().err
    assert "a .NET tool" in said and "does not cover" in said and "a command of your own" in said
    assert steps["lines"] == []
    assert _record(product)["verdict"] == 1


@pytest.mark.parametrize("library, verdict", [("Core", 1), ("Dep", 0)])
def test_a_package_restored_for_the_old_framework_is_red_and_a_dependency_of_it_is_not(product, steps, library, verdict):
    """NU1701 is a warning, and a consumer lives with it for a dependency; for the tested package it says the project's
    framework has nothing in it."""
    steps["logs"] = [{"code": "NU1701", "level": "Warning", "libraryId": library}]

    assert nuget.check("lib", results="lib-check") == verdict


def test_a_restore_that_took_other_bytes_is_red(product, steps, capsys):
    steps["restored"] = nupkg(dll=b"from a feed")

    assert nuget.check("lib", results="lib-check") == 1
    assert "did not take Core 1.4.0 from the packed file" in capsys.readouterr().err


def test_a_refused_setup_leaves_no_record_of_an_earlier_run(product, steps, capsys):
    nuget.check("lib", results="lib-check")
    (product / "build" / "nuget" / "Core.1.3.0.nupkg").write_bytes(b"PK")

    assert nuget.check("lib", results="lib-check") == 1
    assert not (product / "build" / "test" / "lib.json").exists()


def test_a_limit_of_no_seconds_is_refused_and_nothing_runs(steps, capsys):
    assert nuget.check("lib", timeout=0) == 1
    assert "`timeout: 0` is no limit" in capsys.readouterr().err
    assert steps["lines"] == []


def test_nothing_packed_names_the_pack_command(product, steps):
    (product / RELATIVE).unlink()

    with pytest.raises(ValueError, match="nothing packed for 1.4.0 under build/nuget: run `build:nuget-pack` first"):
        nuget.check("lib")


@pytest.mark.parametrize("outer, keys", [
    ('<configuration><packageSources><add key="mine" value="u" /></packageSources></configuration>', ["mine", "nuget.org"]),
    ('<configuration><packageSources><clear /><add key="mine" value="u" /></packageSources></configuration>', ["mine"]),
    ('<configuration><packageSourceMapping /></configuration>', []),
])
def test_every_source_of_the_products_config_serves_the_other_packages(outer, keys):
    """A config that clears nothing still has NuGet's default feed, and a mapping of the product's own stands."""
    config = nuget.consumer_config(["Core"], outer)

    assert [line.split('"')[1] for line in config.splitlines() if 'pattern="*"' in line] == keys
    assert "<clear />" not in config
