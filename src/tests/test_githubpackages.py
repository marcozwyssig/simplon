"""Moving a file in and out of a GitHub Packages registry.

Arrange / Act / Assert throughout, one action per test. The subprocess seam is stubbed rather than
mocked at the library boundary: what is under test is what this module DECIDES - which argv, which
message - not whether oras works.
"""
import json
import os
from pathlib import Path

import pytest

from simplon.adapters import githubpackages
from simplon.kernel import run


class _Result:
    def __init__(self, rc=0, out="", err=""):
        self.rc, self.out, self.err = rc, out, err
        self.timed_out, self.not_started = False, ""


@pytest.fixture
def calls(monkeypatch):
    """Records every subprocess this module would have run."""
    recorded = []

    def fake_run(argv, **kwargs):
        recorded.append((argv, kwargs))
        return _Result(rc=0, out="v1 v2")

    def fake_stream(argv, **kwargs):
        recorded.append((argv, kwargs))
        return 0

    monkeypatch.setattr(run, "run", fake_run)
    monkeypatch.setattr(run, "stream", fake_stream)
    monkeypatch.setattr(githubpackages, "require_oras", lambda: None)
    return recorded


# --- references -------------------------------------------------------------------------------------

def test_a_reference_has_exactly_one_slash_between_its_parts():
    registry, repository, tag = "ghcr.io/owner/", "/repo", "1.0-linux-x86_64"

    result = githubpackages.reference(registry, repository, tag)

    assert result == "ghcr.io/owner/repo:1.0-linux-x86_64"


def test_the_login_host_is_the_registry_without_its_owner():
    registry = "ghcr.io/marcozwyssig"

    host = githubpackages.registry_host(registry)

    assert host == "ghcr.io"


# --- the token --------------------------------------------------------------------------------------

def test_the_environment_wins_over_gh(monkeypatch, calls):
    monkeypatch.setenv("GITHUB_TOKEN", "from-the-environment")

    result = githubpackages.token()

    assert result == "from-the-environment"
    assert calls == []                      # `gh` was never asked


def test_gh_answers_when_the_environment_does_not(monkeypatch):
    """Someone already logged in with `gh` should not have to mint a second credential."""
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    monkeypatch.setattr(run, "run", lambda argv, **kw: _Result(rc=0, out="from-gh\n"))

    result = githubpackages.token()

    assert result == "from-gh"


def test_neither_source_is_an_error_that_names_both(monkeypatch):
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    monkeypatch.setattr(run, "run", lambda argv, **kw: _Result(rc=1))

    with pytest.raises(githubpackages.PackageError, match="gh auth login"):
        githubpackages.token()


def test_no_token_and_no_gh_is_a_package_error_that_names_both_ways_out(monkeypatch):
    """si#656: on a host without `gh`, the fallback raised FileNotFoundError, a traceback for every caller
    but the one (adapters.github) that had grown its own catch. Real `run`, no stub: the PATH holds no gh."""
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    monkeypatch.setenv("PATH", "/nonexistent")

    with pytest.raises(githubpackages.PackageError) as refused:
        githubpackages.token()

    assert "GITHUB_TOKEN" in str(refused.value)
    assert "install gh" in str(refused.value)


def test_a_login_without_token_or_gh_is_a_package_error_and_runs_no_client(monkeypatch):
    """`_login` asks for the token before it runs the client, so the client never sees an invented one."""
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    ran = []

    real_run = run.run

    def no_such_binary(argv, **kwargs):
        ran.append(argv)
        return real_run(["no-such-binary-si653"], **kwargs)

    monkeypatch.setattr(run, "run", no_such_binary)

    with pytest.raises(githubpackages.PackageError):
        githubpackages.docker_login("ghcr.io/owner")

    assert ran == [["gh", "auth", "token"]]


# --- the advice everyone needs once -----------------------------------------------------------------

def test_the_advice_names_the_command_that_grants_the_scopes(monkeypatch):
    """`gh auth login` requests gist, read:org, repo and workflow - not the package scopes - so the
    first local publish fails pointing at the package rather than at the token. Off a workflow: inside
    one the advice is a different one (si#361), and CI runs this suite inside one."""
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    scopes = githubpackages.PACKAGE_SCOPES

    advice = githubpackages.scope_advice(scopes)

    assert "gh auth refresh" in advice
    assert "read:packages,write:packages" in advice


@pytest.mark.parametrize("registry,expected", [
    ("ghcr.io/owner", True), ("ghcr.io", True), ("GHCR.IO/Owner", True),
    # si#127: GitHub serves NuGet packages from a different host than OCI artifacts, and the same
    # credential is the one that reaches both - so the check widens rather than being bypassed.
    ("nuget.pkg.github.com/owner", True), ("NUGET.PKG.GITHUB.COM/Owner", True),
    ("nuget.pkg.github.com.evil.example/owner", False),
    ("registry.example.com/team", False), ("ghcr.io.evil.example/owner", False),
    ("localhost:5000", False), ("docker.io/library", False)])
def test_only_githubs_own_registry_may_receive_a_github_token(registry, expected):
    """`registry:` is a manifest key, so this is the check between a product's YAML and a credential
    leaving for a host nobody vetted. `ghcr.io.evil.example` is in the table on purpose: a prefix match
    would send the token there."""
    assert githubpackages.is_github_packages(registry) is expected


# --- logging in, for both clients -------------------------------------------------------------------

def test_the_docker_login_feeds_the_token_over_stdin_and_never_over_argv(monkeypatch, calls):
    """argv is world-readable in /proc, which is why neither client ever gets the token as an element."""
    monkeypatch.setenv("GITHUB_TOKEN", "s3cret")

    githubpackages.docker_login("ghcr.io/owner")

    argv, kwargs = calls[0]
    assert argv[:2] == ["docker", "login"] and argv[2] == "ghcr.io"
    assert "s3cret" not in argv
    assert kwargs["input_text"] == "s3cret"


def test_the_docker_login_never_reaches_for_oras(monkeypatch, calls):
    """The two clients keep SEPARATE credential stores: an `oras login` does not write what `docker push`
    reads, measured against a local registry:2 with htpasswd (`no basic auth credentials`). So this path
    must not depend on a tool it does not use - a host that publishes only images need not have oras."""
    monkeypatch.setenv("GITHUB_TOKEN", "s3cret")
    monkeypatch.setattr(githubpackages, "require_oras",
                        lambda: pytest.fail("docker_login must not require oras"))

    githubpackages.docker_login("ghcr.io/owner")

    assert calls[0][0][0] == "docker"


def test_a_rejected_docker_login_names_the_command_that_grants_the_scopes(monkeypatch):
    """A 401 from GHCR reads as a credential problem and is usually a SCOPE problem; the message has to
    carry the fix, because this is where a first local publish stops."""
    monkeypatch.setenv("GITHUB_TOKEN", "s3cret")
    monkeypatch.setattr(run, "run", lambda argv, **kw: _Result(rc=1, err="401 Unauthorized"))

    with pytest.raises(githubpackages.PackageError) as failure:
        githubpackages.docker_login("ghcr.io/owner")

    assert "docker login to ghcr.io failed" in str(failure.value)
    assert "gh auth refresh" in str(failure.value)


def test_the_oras_login_message_is_unchanged_by_the_shared_body(monkeypatch, calls):
    """The two logins share one body now; the artifact side's wording is a contract with its own callers
    and must not have moved under it."""
    monkeypatch.setenv("GITHUB_TOKEN", "s3cret")
    monkeypatch.setattr(run, "run", lambda argv, **kw: _Result(rc=1, err="denied"))

    with pytest.raises(githubpackages.PackageError, match="oras login to ghcr.io failed"):
        githubpackages.login("ghcr.io/owner")


# --- pushing ----------------------------------------------------------------------------------------

def test_a_push_runs_from_the_files_own_directory(tmp_path, calls):
    """oras records the path it is GIVEN as the artifact's name. An absolute path bakes the builder's
    directory into the manifest, and a consumer pulls a file named after someone else's machine."""
    archive = tmp_path / "bundle.zip"
    archive.write_text("x")

    githubpackages.push("ghcr.io/o/r:t", str(archive), "application/vnd.example+zip")

    argv, kwargs = calls[-1]
    assert argv == ["oras", "push", "ghcr.io/o/r:t", "bundle.zip:application/vnd.example+zip"]
    assert kwargs["cwd"] == str(tmp_path)


def test_pushing_something_that_is_not_there_says_so(tmp_path, calls):
    missing = tmp_path / "absent.zip"

    with pytest.raises(githubpackages.PackageError, match="does not exist"):
        githubpackages.push("ghcr.io/o/r:t", str(missing), "application/vnd.example+zip")


# --- listing ----------------------------------------------------------------------------------------

def test_tags_come_back_as_a_list(calls):
    registry, repository = "ghcr.io/owner", "repo"

    result = githubpackages.tags(registry, repository)

    assert result == ["v1", "v2"]


def test_a_refused_listing_names_both_of_its_causes(monkeypatch):
    """Missing scopes and a package that has not granted access need DIFFERENT fixes, and only the
    first is guessable from the error text."""
    monkeypatch.setattr(githubpackages, "require_oras", lambda: None)
    monkeypatch.setattr(run, "run", lambda argv, **kw: _Result(rc=1, err="denied: read_package"))

    with pytest.raises(githubpackages.PackageError) as caught:
        githubpackages.tags("ghcr.io/owner", "repo")

    message = str(caught.value)
    assert "gh auth refresh" in message
    assert "grant this repository read access" in message


# --- oras: provided, not merely demanded ------------------------------------------------------------

def test_the_oras_requirement_provisions_it_instead_of_only_reporting_it(monkeypatch):
    """A missing oras used to stop a build with an instruction. The gate installs it."""
    provisioned = []
    monkeypatch.setattr(githubpackages.oras, "ensure_oras", lambda: provisioned.append(1))

    githubpackages.require_oras()

    assert provisioned == [1]


def test_a_gate_failure_reaches_the_caller_as_a_package_error(monkeypatch):
    """Every failure in this module is a PackageError - the contract its callers catch on."""
    def refuse():
        raise githubpackages.oras.OrasError("no oras and no way to get one")
    monkeypatch.setattr(githubpackages.oras, "ensure_oras", refuse)

    with pytest.raises(githubpackages.PackageError, match="no way to get one"):
        githubpackages.require_oras()


# --- a DIRECTORY as an artifact, and the way back ---------------------------------------------------

def test_publishing_a_directory_packs_it_and_pushes_the_archive(tmp_path, calls, monkeypatch):
    """githubpackages could publish a FILE. Everything that wants to publish a p2 repository, a site or
    a folder of jars had to zip it first, which is the same six lines in every product."""
    source = tmp_path / "site"
    (source / "features").mkdir(parents=True)
    (source / "site.xml").write_text("<site/>")
    pushed: list = []
    monkeypatch.setattr(githubpackages, "push",
                        lambda ref, path, media: pushed.append((ref, path, media)))

    archive = githubpackages.push_directory("ghcr.io/o/r:t", source, "application/vnd.x+zip")

    assert archive.name == "site.zip" and archive.is_file()
    assert pushed == [("ghcr.io/o/r:t", str(archive), "application/vnd.x+zip")]


def test_publishing_a_directory_that_is_not_there_names_it(tmp_path, calls):
    with pytest.raises(githubpackages.PackageError, match="nothing to publish"):
        githubpackages.push_directory("ghcr.io/o/r:t", tmp_path / "absent", "application/vnd.x+zip")


def test_fetching_an_artifact_unpacks_the_single_archive_it_pulled(tmp_path, monkeypatch):
    """The consuming half: a product that publishes a directory wants it back as a directory, and the
    step in between - 'which of the pulled files is the archive' - is not a product's question."""
    import zipfile
    def fake_pull(ref, destination):
        z = Path(destination) / "thing.zip"
        with zipfile.ZipFile(z, "w") as archive:
            archive.writestr("site.xml", "<site/>")
    monkeypatch.setattr(githubpackages, "pull", fake_pull)

    unpacked = githubpackages.fetch_directory("ghcr.io/o/r:t", tmp_path / "out")

    assert (unpacked / "site.xml").read_text() == "<site/>"


def test_the_archive_can_be_named_by_the_publisher(tmp_path, calls, monkeypatch):
    """`build-out/site` publishing as `site.zip` says nothing about what it is. A publisher that knows
    it is an update site should be able to say so - and the consumer that pulls it by hand then gets a
    self-describing file rather than one named after somebody else's directory layout."""
    source = tmp_path / "site"
    source.mkdir()
    (source / "site.xml").write_text("<site/>")
    pushed: list = []
    monkeypatch.setattr(githubpackages, "push", lambda ref, path, media: pushed.append(Path(path).name))

    githubpackages.push_directory("ghcr.io/o/r:t", source, "application/vnd.x+zip",
                                  archive_name="cleon-updatesite")

    assert pushed == ["cleon-updatesite.zip"]


def test_a_name_that_already_says_zip_is_not_said_twice(tmp_path, calls, monkeypatch):
    source = tmp_path / "site"
    source.mkdir()
    pushed: list = []
    monkeypatch.setattr(githubpackages, "push", lambda ref, path, media: pushed.append(Path(path).name))

    githubpackages.push_directory("ghcr.io/o/r:t", source, "application/vnd.x+zip",
                                  archive_name="cleon-updatesite.zip")

    assert pushed == ["cleon-updatesite.zip"]


def test_the_maven_host_is_one_this_module_may_send_its_token_to():
    # arrange: si#329 - a jar goes to GitHub's Maven registry, which is a THIRD host beside ghcr.io and
    # nuget.pkg.github.com. Without it in the set, `is_github_packages` says no and a product publishing
    # a jar is refused for naming GitHub's own registry.
    # act / assert
    assert githubpackages.is_github_packages("maven.pkg.github.com/marcozwyssig/firn") is True


def test_a_lookalike_of_the_maven_host_is_still_refused():
    # arrange: the property the set's own docstring insists on - membership, never a prefix or a suffix.
    # `maven.pkg.github.com.evil.example` is a host somebody else owns, and a suffix test would hand
    # them a GitHub PAT.
    # act / assert
    assert githubpackages.is_github_packages("maven.pkg.github.com.evil.example/x") is False
    assert githubpackages.is_github_packages("evil-maven.pkg.github.com/x") is False


def test_outside_a_workflow_the_scope_advice_names_gh_auth_refresh(monkeypatch):
    # arrange
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)

    # act
    said = githubpackages.scope_advice()

    # assert
    assert "gh auth refresh -h github.com -s read:packages,write:packages" in said


def test_in_a_workflow_the_scope_advice_names_the_packages_actions_access_not_gh_auth_refresh(monkeypatch):
    """si#361: firn's first publish was refused with read_package and told to refresh a token that a
    workflow cannot refresh."""
    # arrange
    monkeypatch.setenv("GITHUB_ACTIONS", "true")

    # act
    said = githubpackages.scope_advice()

    # assert
    assert "Manage Actions access" in said and "packages: write" in said
    assert "gh auth refresh -h" not in said


# --- a login lives as long as the publish (si#443) -----------------------------------------------------
# A release logged in with the job's GITHUB_TOKEN into the runner's own docker config and never out. The
# token expires with the job, and GHCR answers a public pull that carries a rejected credential with
# `denied` rather than falling back to anonymous - so one release poisoned every later pull on that runner.

def test_a_scoped_login_never_writes_the_callers_docker_config(tmp_path, monkeypatch):
    # arrange: the operator's own config, with a login of theirs in it
    home = tmp_path / "home"
    home.mkdir()
    (home / "config.json").write_text('{"auths": {"ghcr.io": {"auth": "b3BlcmF0b3I="}}}', encoding="utf-8")
    monkeypatch.setenv("DOCKER_CONFIG", str(home))

    # act: what a login inside the scope writes
    with githubpackages.scoped_credentials() as scoped:
        seen = os.environ["DOCKER_CONFIG"]
        (scoped / "config.json").write_text('{"auths": {"ghcr.io": {"auth": "am9i"}}}', encoding="utf-8")

    # assert: the scope was a different directory, it is gone, and the operator's login is untouched
    assert seen != str(home)
    assert not scoped.exists()
    assert os.environ["DOCKER_CONFIG"] == str(home)
    assert "b3BlcmF0b3I=" in (home / "config.json").read_text(encoding="utf-8")


def test_a_scoped_config_keeps_the_callers_settings_and_plugins_but_none_of_its_credentials(tmp_path,
                                                                                            monkeypatch):
    # arrange
    home = tmp_path / "home"
    (home / "cli-plugins").mkdir(parents=True)
    (home / "config.json").write_text(
        '{"auths": {"x.io": {}}, "credsStore": "pass", "credHelpers": {"y.io": "z"},'
        ' "proxies": {"default": {"httpProxy": "http://p:3128"}}}', encoding="utf-8")
    monkeypatch.setenv("DOCKER_CONFIG", str(home))

    # act
    with githubpackages.scoped_credentials() as scoped:
        config = json.loads((scoped / "config.json").read_text(encoding="utf-8"))

    # assert: a credential helper would store the login outside the scope, so none is carried over
    assert config == {"proxies": {"default": {"httpProxy": "http://p:3128"}},
                      "cliPluginsExtraDirs": [str(home / "cli-plugins")]}


def test_the_scope_ends_on_a_failure_too(tmp_path, monkeypatch):
    # arrange
    monkeypatch.delenv("DOCKER_CONFIG", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))

    # act
    with pytest.raises(RuntimeError):
        with githubpackages.scoped_credentials() as scoped:
            raise RuntimeError("push failed")

    # assert
    assert "DOCKER_CONFIG" not in os.environ
    assert not scoped.exists()


def test_the_scope_finds_the_callers_buildx_builders_and_keeps_a_buildx_config_the_caller_set(tmp_path,
                                                                                              monkeypatch):
    # arrange: si#1235 - buildx keeps its builders under $DOCKER_CONFIG/buildx, so a bare scope hid `simplon`
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("DOCKER_CONFIG", str(home))
    monkeypatch.delenv("BUILDX_CONFIG", raising=False)

    # act
    with githubpackages.scoped_credentials():
        derived = os.environ.get("BUILDX_CONFIG")
    after = os.environ.get("BUILDX_CONFIG")
    monkeypatch.setenv("BUILDX_CONFIG", str(tmp_path / "own-buildx"))
    with githubpackages.scoped_credentials():
        kept = os.environ.get("BUILDX_CONFIG")

    # assert
    assert derived == str(home / "buildx") and after is None
    assert kept == str(tmp_path / "own-buildx") and os.environ["BUILDX_CONFIG"] == kept


def test_an_empty_buildx_config_counts_as_unset_and_comes_back_empty(tmp_path, monkeypatch):
    # arrange: buildx reads an empty BUILDX_CONFIG as unset, so the scope must too
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("DOCKER_CONFIG", str(home))
    monkeypatch.setenv("BUILDX_CONFIG", "")

    # act
    with githubpackages.scoped_credentials():
        inside = os.environ.get("BUILDX_CONFIG")

    # assert
    assert inside == str(home / "buildx")
    assert os.environ["BUILDX_CONFIG"] == ""


def test_a_read_is_advised_packages_read_and_the_role_read_in_a_workflow(monkeypatch):
    # arrange
    monkeypatch.setenv("GITHUB_ACTIONS", "true")

    # act
    read = githubpackages.scope_advice(("read:packages",))
    write = githubpackages.scope_advice()

    # assert
    assert "packages: read" in read and "role Read" in read
    assert "packages: write" in write and "role Write" in write
