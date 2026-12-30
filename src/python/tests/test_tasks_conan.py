"""`release:conan` and `build:conan-cache` - a Conan package as an OCI artifact (si#128).

A TRANSPORT, NOT A REMOTE, and these tests are written so that nothing here could be mistaken for one:
nothing resolves a graph, nothing understands a version range, and the archive is moved as the opaque
file `conan cache save` wrote. The one thing that would break a consumer silently - re-wrapping the
`.tgz` in a `.zip`, which is what `release:artifact`'s directory path does - has an assertion of its own.

AAA throughout; nothing pushes anything.
"""
import pytest

from simplon.manifest import context
from simplon.adapters import githubpackages
from simplon.manifest.context import ProductContext, TaskRefused
from simplon.tasks import conan

_MANIFEST = """
product: demo
words: 2
artifacts:
  cpplib:
    kind: conan
    registry: ghcr.io/marcozwyssig
    repository: demo-conan
    path: build/conan/demo.tgz
    media_type: application/vnd.conan.cache.v1+tgz
    tag: 1.0.0
  untagged:
    kind: conan
    registry: ghcr.io/marcozwyssig
    repository: demo-conan
    path: build/conan/demo.tgz
    media_type: application/vnd.conan.cache.v1+tgz
  elsewhere:
    kind: conan
    registry: registry.example.com/team
    repository: demo-conan
    path: build/conan/demo.tgz
    media_type: application/vnd.conan.cache.v1+tgz
    tag: 1.0.0
  nomedia:
    kind: conan
    registry: ghcr.io/marcozwyssig
    repository: demo-conan
    path: build/conan/demo.tgz
    tag: 1.0.0
"""


@pytest.fixture(autouse=True)
def _product(tmp_path, monkeypatch):
    (tmp_path / "demo.yaml").write_text(_MANIFEST, encoding="utf-8")
    monkeypatch.setattr(context, "_current", ProductContext("demo", tmp_path, tmp_path / "demo.yaml"))
    archive = tmp_path / "build" / "conan" / "demo.tgz"
    archive.parent.mkdir(parents=True)
    archive.write_bytes(b"not really a tarball")
    return tmp_path


@pytest.fixture
def pushed(monkeypatch):
    calls: list = []
    monkeypatch.setattr(githubpackages, "login", lambda registry, **kw: calls.append(("login", registry)))
    monkeypatch.setattr(githubpackages, "push",
                        lambda ref, path, media: calls.append(("push", ref, str(path), media)))
    monkeypatch.setattr(githubpackages, "push_directory",
                        lambda *a, **kw: pytest.fail("a .tgz was wrapped in a .zip"))
    return calls


@pytest.fixture
def pulled(monkeypatch):
    calls: list = []
    monkeypatch.setattr(githubpackages, "login", lambda registry, **kw: calls.append(("login", registry)))

    def _pull(ref, destination):
        calls.append(("pull", ref, str(destination)))
        (context.current().root / "build" / "conan" / "demo.tgz").write_bytes(b"pulled")

    monkeypatch.setattr(githubpackages, "pull", _pull)
    return calls


# --- publishing ---------------------------------------------------------------------------------------

def test_the_archive_is_pushed_as_a_file_under_the_tag_it_was_given(pushed, _product):
    # act
    rc = conan.publish(name="cpplib", tag="2.1.0")

    # assert
    assert rc == 0
    assert ("push", "ghcr.io/marcozwyssig/demo-conan:2.1.0",
            str(_product / "build" / "conan" / "demo.tgz"),
            "application/vnd.conan.cache.v1+tgz") in pushed


def test_the_archive_is_never_zipped_on_the_way_out(pushed):
    """`release:artifact` publishes a DIRECTORY and zips it; a `.tgz` put through that path arrives as a
    `.zip` holding a `.tgz`, and `conan cache restore` is then handed the wrong file. The fixture fails
    the test if `push_directory` is reached at all."""
    conan.publish(name="cpplib")

    assert [call[0] for call in pushed] == ["login", "push"]


def test_a_tag_declared_in_the_manifest_needs_no_argument(pushed):
    conan.publish(name="cpplib")

    assert pushed[1][1].endswith(":1.0.0")


def test_without_a_tag_anywhere_it_names_both_places_one_could_be(pushed):
    with pytest.raises(ValueError, match="--tag"):
        conan.publish(name="untagged")


def test_a_missing_key_is_named(pushed):
    with pytest.raises(ValueError, match="media_type"):
        conan.publish(name="nomedia")


def test_an_undeclared_artefact_lists_the_ones_that_are(pushed):
    with pytest.raises(ValueError, match="cpplib"):
        conan.publish(name="nope", tag="1")


def test_an_archive_that_is_not_there_says_which_command_writes_one(pushed, _product):
    """The kernel does not run conan, so the message has to name the command that produces the file -
    otherwise 'nothing to publish' reads as a defect in this task."""
    (_product / "build" / "conan" / "demo.tgz").unlink()

    with pytest.raises(ValueError, match="conan cache save"):
        conan.publish(name="cpplib")


def test_an_archive_that_is_not_there_is_a_refusal_naming_the_path_key_too(pushed, _product):
    """si#745: a TaskRefused, so it reaches the terminal as its message alone with rc 1 rather than a
    traceback, and it names the other way out: the manifest's `path:` pointing at another file."""
    (_product / "build" / "conan" / "demo.tgz").unlink()

    with pytest.raises(TaskRefused) as refused:
        conan.publish(name="cpplib")

    assert "demo.tgz" in str(refused.value)
    assert "`path:`" in str(refused.value)
    assert pushed == []


def test_a_registry_that_is_not_githubs_is_not_logged_into_with_a_github_token(pushed, capsys):
    """image.py's rule, kept here: a GitHub token goes to GitHub and nowhere else, and the push then
    uses whatever credential the operator's own `oras login` stored."""
    conan.publish(name="elsewhere")

    assert [call[0] for call in pushed] == ["push"]
    assert "registry.example.com" in capsys.readouterr().out


# --- fetching -----------------------------------------------------------------------------------------

def test_the_archive_is_pulled_back_beside_where_the_product_expects_it(pulled, _product):
    # act
    rc = conan.fetch(name="cpplib", tag="2.1.0")

    # assert
    assert rc == 0
    assert ("pull", "ghcr.io/marcozwyssig/demo-conan:2.1.0",
            str(_product / "build" / "conan")) in pulled


def test_the_fetch_says_the_path_the_next_command_needs(pulled, _product, capsys):
    """The next thing the operator types is `conan cache restore <path>`, so the path is the output that
    matters - a success line saying only 'pulled' would leave them to guess it."""
    conan.fetch(name="cpplib")

    assert "build/conan/demo.tgz" in capsys.readouterr().out


def test_the_fetch_refuses_when_the_pull_left_nothing_where_it_said(pulled, monkeypatch, _product):
    """A pull that reports success and leaves no file is the defect this repository has shipped twice
    (allure.render_report, hugo on an empty tree). The file is looked for rather than assumed."""
    monkeypatch.setattr(githubpackages, "pull", lambda ref, destination: None)
    (_product / "build" / "conan" / "demo.tgz").unlink()

    with pytest.raises(TaskRefused, match="demo.tgz"):
        conan.fetch(name="cpplib")


def test_a_pull_that_left_another_file_names_it_and_the_way_out(monkeypatch, _product):
    """si#709, measured against a real registry and a real oras: an artifact holding `other.tgz` pulls
    with rc 0, writes `other.tgz`, and used to end in a bare RuntimeError - a traceback. It is a
    TaskRefused now, so it reaches the terminal as its message alone with rc 1, and the message names the
    file the pull did write and the two ways out."""
    # arrange
    conan_dir = _product / "build" / "conan"
    (conan_dir / "demo.tgz").unlink()
    (conan_dir / "older.tgz").write_bytes(b"was here before the pull")
    monkeypatch.setattr(githubpackages, "login", lambda registry, **kw: None)
    monkeypatch.setattr(githubpackages, "pull",
                        lambda ref, destination: (conan_dir / "other.tgz").write_bytes(b"pulled"))

    # act
    with pytest.raises(TaskRefused) as refused:
        conan.fetch(name="cpplib")

    # assert
    said = str(refused.value)
    assert "other.tgz" in said and "older.tgz" not in said
    assert "path:" in said


def test_a_second_pull_that_rewrote_the_same_other_file_still_names_it(monkeypatch, _product):
    """The rerun: the `other.tgz` the first pull left is there before the second one, which rewrites it.
    Comparing names alone would say the pull wrote nothing at all, which is false."""
    # arrange
    import os
    conan_dir = _product / "build" / "conan"
    (conan_dir / "demo.tgz").unlink()
    (conan_dir / "other.tgz").write_bytes(b"from the first pull")
    os.utime(conan_dir / "other.tgz", ns=(1_000_000_000, 1_000_000_000))
    monkeypatch.setattr(githubpackages, "login", lambda registry, **kw: None)
    monkeypatch.setattr(githubpackages, "pull",
                        lambda ref, destination: (conan_dir / "other.tgz").write_bytes(b"pulled"))

    # act
    with pytest.raises(TaskRefused) as refused:
        conan.fetch(name="cpplib")

    # assert
    assert "it wrote other.tgz" in str(refused.value)


def test_the_fetch_needs_a_tag_too(pulled):
    with pytest.raises(ValueError, match="--tag"):
        conan.fetch(name="untagged")


def test_a_github_transfer_logs_in_inside_a_scope_and_any_other_uses_the_operators_config(monkeypatch,
                                                                                          tmp_path):
    # arrange: si#443 - a scope where this task logs in, none where the operator's own login is the one used
    import os

    monkeypatch.setenv("DOCKER_CONFIG", str(tmp_path / "operator"))
    seen: list = []
    monkeypatch.setattr(githubpackages, "login", lambda registry, **kw: seen.append(os.environ["DOCKER_CONFIG"]))
    monkeypatch.setattr(githubpackages, "push", lambda *a: seen.append(os.environ["DOCKER_CONFIG"]))
    (context.current().root / "build" / "conan").mkdir(parents=True, exist_ok=True)
    (context.current().root / "build" / "conan" / "demo.tgz").write_bytes(b"x")

    # act
    conan.publish(name="cpplib", tag="1")
    github = list(seen)
    seen.clear()
    conan.publish(name="elsewhere", tag="1")

    # assert
    assert github[0] == github[1] != str(tmp_path / "operator")
    assert seen == [str(tmp_path / "operator")]
    assert os.environ["DOCKER_CONFIG"] == str(tmp_path / "operator")
