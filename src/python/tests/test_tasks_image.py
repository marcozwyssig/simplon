"""`build:image` / `release:image` - building a product's container image and publishing it (#31).

What is the product's is DATA: which registry, which package, which Dockerfile, which context, which
extra build arguments, which tag. The mechanics - derive the provenance, build, log in, push, and READ
BACK that the tag is in the registry - are the same everywhere, which is why they are in the kernel.

The read-back is the reason most of the red cases below exist. This project has twice shipped a step that
exited 0 and left nothing behind (`allure.render_report` for two releases; hugo on an empty content
tree), so a push nobody verifies is not treated here as a publish. Every one of those failures is
asserted RED, not merely described.

AAA throughout; nothing here builds, pushes or logs in for real - except `provenance`, which is measured
against a real temporary git checkout, because a derivation nobody ran against git is a guess.
"""
import ast
import os
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pathlib

import pytest

from conftest import lifecycle_name, without_lifecycle

from simplon.manifest import context
from simplon.adapters import docker, githubpackages, pins
from simplon.manifest.context import ProductContext
from simplon.kernel.run import Result
from simplon.manifest import results as results_mod
from simplon.tasks import gitops, image
from simplon.tasks import release as release_task

#: The real gate, captured before the autouse fixture below neutralises it - the two tests that assert
#: it DIES need the actual body, and reaching for it through the patched module would find the stub.
_REAL_ENSURE_DOCKER = docker.ensure_docker

_MANIFEST = """
product: demo
words: 2
artifacts:
  app:
    kind: image
    registry: ghcr.io/owner
    repository: demo-app
    dockerfile: Dockerfile
    context: .
  worker:
    kind: image
    registry: ghcr.io/owner
    repository: demo-worker
    dockerfile: docker/worker.Dockerfile
    context: services/worker
    tag: latest
    build_args:
      PYTHON_VERSION: "3.12"
      SLIM: true
"""


@pytest.fixture(autouse=True)
def _product(tmp_path, monkeypatch):
    (tmp_path / "demo.yaml").write_text(_MANIFEST, encoding="utf-8")
    monkeypatch.setattr(context, "_current", ProductContext("demo", tmp_path, tmp_path / "demo.yaml"))
    (tmp_path / "Dockerfile").write_text("FROM busybox:1.36\n", encoding="utf-8")
    (tmp_path / "docker").mkdir()
    (tmp_path / "docker" / "worker.Dockerfile").write_text("FROM busybox:1.36\n", encoding="utf-8")
    # `worker` declares `context: services/worker`, and until si#74 this fixture never created it: three
    # tests here built an image whose declared context was not on the disk and asserted that docker was
    # handed the path anyway. That is si#74's finding sitting inside the kernel's own suite.
    (tmp_path / "services" / "worker").mkdir(parents=True)
    # The gate itself has its own tests (test_docker.py); here it is neutralised so a host without
    # docker still runs this suite - the one test that asserts it DIES restores it deliberately.
    monkeypatch.setattr(docker, "ensure_docker", lambda: None)
    return tmp_path


class _Cli:
    """A stand-in for the docker (and git) command line: records every argv and answers from a rule.

    `verdict` maps the first tokens of an argv to an rc, defaulting to 0, so a test states only the one
    call it wants to fail - which is how each red case below stays about one thing.
    """

    def __init__(self, verdict=None, output="", outputs=None, effects=None):
        self.calls: list = []
        # What a streamed command LEAVES BEHIND, by argv prefix - bake's `--metadata-file` (fix round 1).
        self.effects = effects or {}
        self.verdict = verdict or {}
        self.output = output
        # si#347: what a command PRINTS, by argv prefix, for the calls whose answer is read as a value -
        # the registry's index, the builder's platform list, the daemon's own platform. `output` stays the
        # answer of every other call, so the tests written before this keep the fake they were written for.
        self.outputs = outputs or {}

    def _rc(self, argv) -> int:
        for prefix, rc in self.verdict.items():
            if tuple(argv[:len(prefix)]) == tuple(prefix):
                return rc
        return 0

    def _out(self, argv) -> str:
        for prefix, out in self.outputs.items():
            if tuple(argv[:len(prefix)]) == tuple(prefix):
                return out
        return self.output

    def run(self, argv, **kwargs) -> Result:
        self.calls.append(list(argv))
        if (tuple(argv[:4]) == ("oras", "manifest", "fetch", "--descriptor") and re.search(r":v\d+\.\d+\.\d+$", argv[-1])
                and not any(self.argv_starting(*push) for push in (("docker", "push"), ("docker", "buildx", "bake"), ("oras", "cp")))):
            return Result(rc=1, out="", err=f"{argv[-1]}: not found")   # si#1460: no version is there before its push
        return Result(rc=self._rc(argv), out=self._out(argv), err="")

    def stream(self, argv, **kwargs) -> int:
        self.calls.append(list(argv))
        rc = self._rc(argv)
        for prefix, effect in self.effects.items():
            if rc == 0 and tuple(argv[:len(prefix)]) == tuple(prefix):
                effect(list(argv))
        return rc

    def run_stream(self, argv, on_line, **kwargs) -> int:
        return self.stream(argv)

    def argv_starting(self, *prefix) -> list:
        return [call for call in self.calls if tuple(call[:len(prefix)]) == prefix]


@pytest.fixture(autouse=True)
def _oras_is_there(monkeypatch):
    """The oras gate, neutralised. It PROVIDES the tool (network, or a package manager), which no unit
    test may do; the two tests about its absence patch it back deliberately."""
    monkeypatch.setattr(githubpackages, "require_oras", lambda: None)


@pytest.fixture
def cli(monkeypatch):
    """The command line, stubbed for both seams the module uses."""
    fake = _Cli()
    monkeypatch.setattr(image, "run", fake.run)
    monkeypatch.setattr(image, "stream", fake.stream)
    monkeypatch.setattr(image, "run_stream", fake.run_stream)
    return fake


#: si#1127's check as the module defines it, before `_the_package_is_not_this_tests_question` replaces it.
_REAL_PACKAGE_HOLDS = image._package_holds


@pytest.fixture(autouse=True)
def _the_package_is_not_this_tests_question(monkeypatch):
    """After the push `release` asks GitHub which repository the package is linked to (si#1127), which no unit
    test may do; here it answers "holds". `test_image_package.py` tests the check itself, and the tests below
    that are about its place in the release put the real one back."""
    monkeypatch.setattr(image, "_package_holds", lambda cfg, ref: 0)


#: The rule as the module defines it, before `_evidence_is_not_this_tests_question` replaces it.
_REAL_UNTESTED = image._untested


@pytest.fixture(autouse=True)
def _evidence_is_not_this_tests_question(monkeypatch):
    """A daemon release with no evidence bound refuses (si#938), so the tests about login, push and read-back
    would all stop at the evidence. They are not about it: here `_untested` answers "tested". The tests that ARE
    about the evidence run the real rule through `_released_after`, which puts it back (and the archive path,
    `_untested_in_archive`, is never replaced)."""
    monkeypatch.setattr(image, "_untested", lambda name, refs: False)


@pytest.fixture
def _no_provenance(monkeypatch):
    """No git derivation, for the tests that are about something else - so a build argv stays readable."""
    monkeypatch.setattr(image, "provenance", lambda root: {})


# --- what the manifest declares -----------------------------------------------------------------------

def test_a_declared_image_carries_its_registry_repository_dockerfile_and_context():
    # arrange
    data = _images(app={"registry": "ghcr.io/owner", "repository": "demo-app",
                   "dockerfile": "Dockerfile", "context": "."})

    # act
    cfg = image.declared(data, "app")

    # assert
    assert (cfg.registry, cfg.repository) == ("ghcr.io/owner", "demo-app")
    assert (cfg.dockerfile, cfg.context) == ("Dockerfile", ".")


def test_an_undeclared_image_lists_the_ones_that_are():
    # arrange
    data = _images(app={}, worker={})

    # act / assert
    with pytest.raises(ValueError, match="app, worker"):
        image.declared(data, "nope")


def test_a_missing_section_says_what_a_product_has_to_declare():
    # arrange: the failure has to land HERE, naming the keys, rather than as a docker run against a path
    # that is not there

    # act / assert
    with pytest.raises(ValueError, match="registry, the repository, the Dockerfile"):
        image.declared({"product": "demo"}, "app")


@pytest.mark.parametrize("missing", ["registry", "repository", "dockerfile", "context"])
def test_each_required_key_is_named_when_it_is_the_one_that_is_missing(missing):
    # arrange: four keys, four distinguishable messages - a section missing `dockerfile` should say so,
    # not complain about the optional tag it also has not got
    body = {"registry": "ghcr.io/owner", "repository": "demo-app",
            "dockerfile": "Dockerfile", "context": "."}
    del body[missing]

    # act / assert
    with pytest.raises(ValueError, match=f"declares no `{missing}:`, which build:image needs"):
        image.declared(_images(app=body), "app")


def test_a_registry_is_required_even_for_a_purely_local_build():
    """An unqualified name is what docker resolves against Docker Hub, so a build tagged without a
    registry and a release pushing it are two different images (simplon.adapters.imagenames.require_registry records
    that failure in full). The build has to tag what the release will push."""
    # arrange
    body = {"repository": "demo-app", "dockerfile": "Dockerfile", "context": "."}

    # act / assert
    with pytest.raises(ValueError, match="declares no `registry:`, which build:image needs"):
        image.declared(_images(app=body), "app")


@pytest.mark.parametrize("key,value", [("context", "/srv"), ("context", "../elsewhere"),
                                       ("dockerfile", "/etc/Dockerfile"), ("dockerfile", "../D")])
def test_a_path_that_leaves_the_product_root_is_refused_before_docker_sees_it(key, value):
    # arrange: `context: /` would stream the whole filesystem to the daemon as a build context
    body = {"registry": "ghcr.io/owner", "repository": "demo-app",
            "dockerfile": "Dockerfile", "context": "."}
    body[key] = value

    # act / assert
    with pytest.raises(ValueError, match="relative"):
        image.declared(_images(app=body), "app")


def test_a_context_of_dot_is_accepted_and_means_the_product_root():
    """The shared path rule refuses a bare '.' for its other callers (they scaffold into the path or hand
    it to rmtree); naming the product root is normal and unambiguous for a build context."""
    # arrange
    body = {"registry": "ghcr.io/owner", "repository": "demo-app",
            "dockerfile": "Dockerfile", "context": "./"}

    # act
    cfg = image.declared(_images(app=body), "app")

    # assert
    assert cfg.context == "."


def test_declared_build_arguments_are_carried_as_strings():
    # arrange: a manifest is YAML, so `SLIM: true` arrives as a bool and docker only speaks text
    data = _images(app={"registry": "ghcr.io/o", "repository": "r", "dockerfile": "Dockerfile",
                   "context": ".", "build_args": {"PYTHON_VERSION": "3.12", "SLIM": True,
                                                  "RETRIES": 3}})

    # act
    cfg = image.declared(data, "app")

    # assert
    assert cfg.build_args == {"PYTHON_VERSION": "3.12", "SLIM": "true", "RETRIES": "3"}


def test_a_build_argument_that_is_not_a_scalar_is_refused():
    # arrange: a list would reach docker as its repr, which is a value nobody wrote
    data = _images(app={"registry": "ghcr.io/o", "repository": "r", "dockerfile": "Dockerfile",
                   "context": ".", "build_args": {"PORTS": [80, 443]}})

    # act / assert
    with pytest.raises(ValueError, match="scalar"):
        image.declared(data, "app")


# --- the tag, from either side ------------------------------------------------------------------------

def test_a_tag_declared_in_the_manifest_needs_no_argument(cli, _no_provenance, _product):
    # arrange / act
    rc = image.build(name="worker")

    # assert
    assert rc == 0
    assert "ghcr.io/owner/demo-worker:latest" in cli.argv_starting("docker", "build")[0]


def test_an_argument_tag_wins_over_the_declared_one(cli, _no_provenance):
    # arrange: cleon's version is generated into a jar and only readable after a build, which is why the
    # argument exists at all - so it has to beat a constant the manifest happens to carry
    # act
    image.build(name="worker", tag="0.4.149")

    # assert
    assert "ghcr.io/owner/demo-worker:0.4.149" in cli.argv_starting("docker", "build")[0]


def test_without_a_tag_anywhere_and_nothing_to_derive_it_names_the_places_one_could_be(cli):
    # arrange: the `cli` fixture answers every git call with empty output, so the derivation below finds
    # no checkout and contributes nothing - which is the only state in which there is nothing to tag with
    # act / assert
    with pytest.raises(ValueError, match="--tag"):
        image.build(name="app")


def test_with_no_tag_declared_the_version_the_build_stamps_is_the_tag(monkeypatch, cli):
    """si#200. `git describe` already produces the number the image is STAMPED with (VERSION), so taking
    the tag from anywhere else would be a second source for one number - and the second source is the one
    that goes stale. The tag IS the derived version, verbatim: no leading 'v' stripped, no normalisation,
    because a rule that rewrites the number is a third statement about it."""
    # arrange
    monkeypatch.setattr(image, "provenance", lambda root: {"VERSION": "v0.13.0", "REVISION": "abc"})

    # act
    rc = image.build(name="app")

    # assert
    assert rc == 0
    assert "ghcr.io/owner/demo-app:v0.13.0" in cli.argv_starting("docker", "build")[0]


def test_a_declared_tag_still_beats_the_derived_one(monkeypatch, cli):
    # arrange: the same precedence `build_args` has - a product that stated its tag means it, and a
    # derivation that silently won over a manifest would make the manifest a suggestion
    monkeypatch.setattr(image, "provenance", lambda root: {"VERSION": "v0.13.0"})

    # act
    image.build(name="worker")

    # assert
    assert "ghcr.io/owner/demo-worker:latest" in cli.argv_starting("docker", "build")[0]


def test_a_declared_version_build_argument_carries_the_tag_with_it(monkeypatch, cli):
    # arrange: `build_args: { VERSION: ... }` is a product saying where its version really comes from, and
    # the image tag follows the version WHEREVER it was decided - one number, one place, still
    monkeypatch.setattr(image, "provenance", lambda root: {"VERSION": "v0.13.0"})
    data = image.declared(_images(app={"registry": "ghcr.io/owner", "repository": "demo-app",
                                  "dockerfile": "Dockerfile", "context": ".",
                                  "build_args": {"VERSION": "4.2.0"}}), "app")

    # act
    tag = image.resolve_tag(data, "", image.build_arguments(data, Path("/nowhere")).get("VERSION", ""))

    # assert
    assert tag == "4.2.0"


def test_a_release_tags_what_the_build_tagged_without_being_told_twice(monkeypatch, cli, logins):
    # arrange: build and release are two commands, so the number would otherwise be typed twice - and the
    # release.yml check that the wheel IS the tag exists because two typed numbers drift
    monkeypatch.setattr(image, "provenance", lambda root: {"VERSION": "v0.13.0"})

    # act
    rc = image.release(name="app")

    # assert
    assert rc == 0
    assert cli.argv_starting("docker", "push")[0] == ["docker", "push", "ghcr.io/owner/demo-app:v0.13.0"]


def test_without_a_name_it_says_how_a_product_pins_one(cli):
    # act / assert
    with pytest.raises(ValueError, match="with: "):
        image.build(tag="1.0")


# --- provenance: measured against a real git checkout --------------------------------------------------

def _checkout(path: Path) -> Path:
    """A real, minimal git repository - the derivation is about git's answers, not about a stub's."""
    path.mkdir(parents=True, exist_ok=True)
    env = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@e", "GIT_COMMITTER_NAME": "t",
           "GIT_COMMITTER_EMAIL": "t@e", "PATH": "/usr/bin:/bin", "HOME": str(path)}
    subprocess.run(["git", "init", "-q", "-b", "main", str(path)], check=True, env=env)
    (path / "a.txt").write_text("a", encoding="utf-8")
    subprocess.run(["git", "-C", str(path), "add", "-A"], check=True, env=env)
    subprocess.run(["git", "-C", str(path), "commit", "-qm", "first"], check=True, env=env)
    subprocess.run(["git", "-C", str(path), "tag", "v1.2.3"], check=True, env=env)
    return path


@pytest.mark.skipif(shutil.which("git") is None, reason="git is the thing being measured")
def test_version_and_revision_are_derived_from_the_products_own_checkout(tmp_path):
    # arrange
    root = _checkout(tmp_path / "product")

    # act
    derived = image.provenance(root)

    # assert
    assert derived["VERSION"] == "v1.2.3"
    head = subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"],
                          capture_output=True, text=True, check=True).stdout.strip()
    assert derived["REVISION"] == head and len(head) == 40


@pytest.mark.skipif(shutil.which("git") is None, reason="git is the thing being measured")
def test_the_derived_version_is_the_products_and_never_the_kernels(tmp_path):
    """The decision #31 asks for in so many words: setuptools-scm is right here in this repository, and
    what it yields is SIMPLON's release number. Stamping it into a product's image would label the
    product with the version of its build tool."""
    # arrange
    import simplon

    root = _checkout(tmp_path / "product")

    # act
    derived = image.provenance(root)

    # assert
    assert derived["VERSION"] == "v1.2.3" != simplon.__version__


@pytest.mark.skipif(shutil.which("git") is None, reason="git is the thing being measured")
def test_an_uncommitted_change_is_visible_in_the_derived_version(tmp_path):
    # arrange: an image built from a dirty tree is not reproducible from any commit, and has to say so
    root = _checkout(tmp_path / "product")
    (root / "a.txt").write_text("changed", encoding="utf-8")

    # act
    derived = image.provenance(root)

    # assert
    assert derived["VERSION"].endswith("-dirty")


# --- si#1125: a release `--tag` is the VERSION, before the tag exists ---------------------------------

def _one_commit_after_the_tag(path: Path) -> Path:
    """`_checkout`, then one more commit: the state a release chain builds in, the tag not yet cut."""
    root = _checkout(path)
    env = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@e", "GIT_COMMITTER_NAME": "t",
           "GIT_COMMITTER_EMAIL": "t@e", "PATH": "/usr/bin:/bin", "HOME": str(root)}
    (root / "a.txt").write_text("b", encoding="utf-8")
    subprocess.run(["git", "-C", str(root), "commit", "-qam", "second"], check=True, env=env)
    return root


@pytest.mark.skipif(shutil.which("git") is None, reason="git is the thing being measured")
def test_a_release_tag_not_cut_yet_is_the_version_the_image_is_stamped_with(tmp_path):
    """cleon-firn's `release tag` builds, tests and pushes the image, then cuts the tag (ports rule 8), so
    `git describe` still names the release before: the image was `:v1.3.0` with VERSION=v1.2.3-1-g<sha>."""
    # arrange
    root = _one_commit_after_the_tag(tmp_path / "product")
    cfg = image.declared(_images(app=_body()), "app")

    # act
    derived = image.derived_arguments(cfg, root, "v1.3.0")

    # assert
    assert image.provenance(root)["VERSION"].startswith("v1.2.3-1-g")
    assert derived["VERSION"] == "v1.3.0"


@pytest.mark.skipif(shutil.which("git") is None, reason="git is the thing being measured")
def test_a_release_tag_over_a_dirty_tree_still_says_dirty(tmp_path):
    # arrange: what `describe --dirty` answers once the tag is cut at this HEAD, with this tree
    root = _one_commit_after_the_tag(tmp_path / "product")
    (root / "a.txt").write_text("uncommitted", encoding="utf-8")
    cfg = image.declared(_images(app=_body()), "app")

    # act
    derived = image.derived_arguments(cfg, root, "v1.3.0")

    # assert
    assert derived["VERSION"] == "v1.3.0-dirty"


@pytest.mark.skipif(shutil.which("git") is None, reason="git is the thing being measured")
@pytest.mark.parametrize("tag", ["sha-abc1234", "latest", "1.3.0", "v1.3", "v1.3.0-rc1", ""])
def test_a_tag_that_is_not_a_release_version_keeps_the_described_version(tmp_path, tag):
    """agile-cockpit builds `--tag sha-<7>` beside `latest` and relies on both being one build with one set
    of build arguments; a tag that is not `release:tag`'s `vX.Y.Z` stamps nothing over `describe`."""
    # arrange
    root = _one_commit_after_the_tag(tmp_path / "product")
    cfg = image.declared(_images(app=_body()), "app")

    # act
    derived = image.derived_arguments(cfg, root, tag)

    # assert
    assert derived["VERSION"] == image.provenance(root)["VERSION"]


def test_no_checkout_gets_no_version_even_with_a_release_tag(_no_provenance):
    # arrange: no git to cut the tag in, so nothing is stamped and the Dockerfile's own default applies
    cfg = image.declared(_images(app=_body()), "app")

    # act / assert
    assert "VERSION" not in image.derived_arguments(cfg, Path("/nowhere"), "v1.3.0")


def test_the_build_line_stamps_the_release_tag(monkeypatch, cli, _product):
    # arrange
    monkeypatch.setattr(image, "provenance", lambda root: {"VERSION": "v1.2.3-1-gabc", "REVISION": "abc"})

    # act
    rc = image.build(name="app", tag="v1.3.0")

    # assert
    argv = cli.argv_starting("docker", "build")[0]
    assert rc == 0
    assert "VERSION=v1.3.0" in argv and "ghcr.io/owner/demo-app:v1.3.0" in argv


def test_a_declared_version_build_argument_still_wins_over_a_release_tag(monkeypatch):
    # arrange
    monkeypatch.setattr(image, "provenance", lambda root: {"VERSION": "v1.2.3-1-gabc"})
    cfg = image.declared(_images(app=_body(build_args={"VERSION": "4.2.0"})), "app")

    # act / assert
    assert image.build_arguments(cfg, Path("/nowhere"), "v1.3.0")["VERSION"] == "4.2.0"


@pytest.mark.skipif(shutil.which("git") is None, reason="git is the thing being measured")
def test_a_tree_inside_someone_elses_checkout_stamps_nothing(tmp_path, capsys):
    """`git -C <dir>` CLIMBS: in a directory with no `.git` of its own it answers out of the nearest
    enclosing repository, rc 0 and no hint. Measured on this kernel - a product tree created inside
    simplon's checkout returned simplon's own describe and HEAD, which is exactly the mislabelling the
    module promises not to do."""
    # arrange
    outer = _checkout(tmp_path / "outer")
    inner = outer / "products" / "inner"
    inner.mkdir(parents=True)

    # act
    derived = image.provenance(inner)

    # assert
    assert derived == {}
    warning = capsys.readouterr().out
    assert "no git checkout of its own" in warning and str(outer) in warning


@pytest.mark.skipif(shutil.which("git") is None, reason="git is the thing being measured")
def test_a_checkout_reached_through_a_symlink_is_still_that_checkout(tmp_path):
    # arrange: the toplevel comparison must not turn a symlinked path into a foreign repository
    root = _checkout(tmp_path / "product")
    link = tmp_path / "link"
    link.symlink_to(root)

    # act
    derived = image.provenance(link)

    # assert
    assert derived["VERSION"] == "v1.2.3"


def test_a_tree_that_is_not_a_checkout_yields_no_arguments_rather_than_a_placeholder(tmp_path):
    """An exported tarball has no git. Passing VERSION=unknown would override the Dockerfile's own
    `ARG VERSION=dev` - a considered product default - with a kernel placeholder, and the image would
    then claim a provenance nobody derived."""
    # arrange
    bare = tmp_path / "no-git"
    bare.mkdir()

    # act
    derived = image.provenance(bare)

    # assert
    assert derived == {}


def test_without_git_on_the_host_the_build_still_runs_without_provenance(monkeypatch, tmp_path):
    # arrange
    monkeypatch.setattr(image.shutil, "which", lambda name: None)

    # act
    derived = image.provenance(tmp_path)

    # assert
    assert derived == {}


def test_a_declared_build_argument_wins_over_the_derived_one(monkeypatch):
    # arrange: a `build_args:` entry naming VERSION is a product stating where its version really comes
    # from; the derivation is the default for those that have not said
    monkeypatch.setattr(image, "provenance", lambda root: {"VERSION": "v1.2.3", "REVISION": "abc"})
    cfg = image.Image(registry="ghcr.io/o", repository="r", dockerfile="Dockerfile", context=".",
                      build_args={"VERSION": "9.9.9"})

    # act
    args = image.build_arguments(cfg, Path("/nowhere"))

    # assert
    assert args == {"VERSION": "9.9.9", "REVISION": "abc"}


# --- system_packages: the kernel's third derived pair (si#935) ---------------------------------------

_PACKAGES = {"apt": ["libpango-1.0-0", "fonts-liberation"], "brew": ["pango"]}


def test_declared_system_packages_become_one_build_argument_per_manager():
    # arrange
    data = {**_images(app=_body()), "system_packages": _PACKAGES}

    # act
    cfg = image.declared(data, "app")

    # assert
    assert cfg.system_packages == {"SYSTEM_PACKAGES_APT": "libpango-1.0-0 fonts-liberation",
                                   "SYSTEM_PACKAGES_BREW": "pango"}


def test_a_manager_not_declared_gets_no_build_argument(_no_provenance):
    # arrange: an empty list declares nothing, and nothing declared is no argument at all - absent, not
    # empty (spec 4.3)
    cfg = image.declared({**_images(app=_body()), "system_packages": {"apt": ["libpango-1.0-0"], "apk": []}},
                         "app")

    # act
    args = image.build_arguments(cfg, Path("/nowhere"))

    # assert
    assert args == {"SYSTEM_PACKAGES_APT": "libpango-1.0-0"}


def test_a_declared_build_arg_of_the_same_name_wins(_no_provenance):
    # arrange: the precedence VERSION has - a product that states the argument itself means it
    data = {**_images(app=_body(build_args={"SYSTEM_PACKAGES_APT": "fonts-liberation"})),
            "system_packages": _PACKAGES}
    cfg = image.declared(data, "app")

    # act
    args = image.build_arguments(cfg, Path("/nowhere"))

    # assert
    assert args["SYSTEM_PACKAGES_APT"] == "fonts-liberation"
    assert args["SYSTEM_PACKAGES_BREW"] == "pango"


def test_the_build_line_passes_the_system_packages(cli, _no_provenance, _product):
    # arrange
    (_product / "demo.yaml").write_text(_MANIFEST + "system_packages:\n  apt: [libpango-1.0-0, fonts-liberation]\n",
                                        encoding="utf-8")

    # act
    rc = image.build(name="app", tag="1")

    # assert: one argv element, so the shell never splits the list into two arguments
    assert rc == 0
    argv = cli.argv_starting("docker", "build")[0]
    assert argv[argv.index("SYSTEM_PACKAGES_APT=libpango-1.0-0 fonts-liberation") - 1] == "--build-arg"


def test_the_bake_file_carries_the_system_packages(tmp_path, monkeypatch):
    # arrange
    monkeypatch.setattr(image, "provenance", lambda root: {"VERSION": "v1"})
    data = {**_images(app=_body(platforms=["linux/amd64", "linux/arm64"], contexts=["base"]),
                      base=_body(repository="demo-base")),
            "system_packages": {"apt": ["libpango-1.0-0"]}}
    cfg = image.declared(data, "app")

    # act
    bake = image.bake_definition(cfg, "app", "ghcr.io/owner/demo-app:1", image.derived_arguments(cfg, tmp_path),
                                 tmp_path, archive=tmp_path / "out", staging=tmp_path / "build/docker")

    # assert: every target, the context it is built FROM included, is handed the list
    assert {name: target["args"].get("SYSTEM_PACKAGES_APT") for name, target in bake["target"].items()} == \
        {name: "libpango-1.0-0" for name in bake["target"]}


def test_no_section_derives_exactly_what_it_derived_before(monkeypatch):
    # arrange
    monkeypatch.setattr(image, "provenance", lambda root: {"VERSION": "v1", "REVISION": "abc"})
    cfg = image.declared(_images(app=_body()), "app")

    # act
    derived = image.derived_arguments(cfg, Path("/nowhere"))

    # assert
    assert derived == {"VERSION": "v1", "REVISION": "abc"}


def test_a_context_image_carries_no_system_packages_of_its_own():
    # arrange: the list is the product's, handed to every target from the top image's derivation
    data = {**_images(app=_body(contexts=["base"]), base=_body(repository="demo-base")),
            "system_packages": {"apt": ["libpango-1.0-0"]}}

    # act
    cfg = image.declared(data, "app")

    # assert
    assert cfg.system_packages == {"SYSTEM_PACKAGES_APT": "libpango-1.0-0"}
    assert dict(cfg.contexts)["base"].system_packages == {}


def test_a_broken_system_packages_section_refuses_the_image_naming_it():
    # arrange
    data = {**_images(app=_body()), "system_packages": "libpango"}

    # act / assert
    with pytest.raises(ValueError, match="'system_packages:'"):
        image.declared(data, "app")


def test_every_derivation_in_image_goes_through_derived_arguments():
    # arrange: a `provenance(root)` called anywhere else would build an image without the list
    tree = ast.parse(Path(image.__file__).read_text(encoding="utf-8"))
    outside = []

    # act
    def visit(node, function=""):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.Call) and isinstance(child.func, ast.Name) and child.func.id == "provenance" \
                    and function != "derived_arguments":
                outside.append((function, child.lineno))
            visit(child, child.name if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)) else function)
    visit(tree)

    # assert
    assert outside == []


# --- build --------------------------------------------------------------------------------------------

def test_the_build_carries_the_dockerfile_the_reference_and_both_derived_arguments(cli, monkeypatch,
                                                                                   _product):
    # arrange
    monkeypatch.setattr(image, "provenance", lambda root: {"VERSION": "v1.2.3", "REVISION": "abc123"})

    # act
    rc = image.build(name="app", tag="1.0")

    # assert
    argv = cli.argv_starting("docker", "build")[0]
    assert rc == 0
    assert argv[:2] == ["docker", "build"]
    assert "--file" in argv and str(_product / "build/docker/app/Dockerfile") in argv
    assert "--tag" in argv and "ghcr.io/owner/demo-app:1.0" in argv
    assert "--build-arg" in argv and "VERSION=v1.2.3" in argv and "REVISION=abc123" in argv
    assert argv[-1] == str(_product)


def test_a_declared_context_directory_is_what_docker_is_handed(cli, _no_provenance, _product):
    # arrange / act
    image.build(name="worker")

    # assert
    assert cli.argv_starting("docker", "build")[0][-1] == str(_product / "services/worker")


def test_a_missing_dockerfile_is_named_before_docker_is_started(cli, _no_provenance, _product):
    # arrange: the manifest says where it is; nothing answers to that path
    (_product / "Dockerfile").unlink()

    # act
    rc = image.build(name="app", tag="1.0")

    # assert
    assert rc == 1
    assert cli.argv_starting("docker", "build") == []


def test_a_missing_dockerfile_says_which_of_the_two_declared_paths_is_gone(cli, _no_provenance,
                                                                            _product, capsys):
    """si#74: `dockerfile:` and the context path can each go stale on their own, and which one did is the
    whole content of the answer. The finding that opened the ticket is exactly this - a Dockerfile that
    moved from the product root into `deploy/` (ac#28) - and a message that only said "the build failed"
    would have left the reader guessing between two lines of the manifest.
    """
    # arrange: the context is fine, the Dockerfile is not
    (_product / "Dockerfile").unlink()

    # act
    rc = image.build(name="app", tag="1.0")

    # assert: red, nothing built, and the message names the key that is wrong and not the other one
    assert rc == 1
    assert cli.argv_starting("docker", "build") == []
    err = capsys.readouterr().err
    assert "dockerfile: Dockerfile" in err
    assert "context:" not in err


def test_a_missing_context_is_caught_too_and_named_as_the_context(cli, _no_provenance, _product, capsys):
    """The half si#74 found missing. Before it, a context pointing at nothing reached `docker build` and
    came back as a tar error about a path, from a tool that had no idea a manifest existed."""
    # arrange: the Dockerfile is fine, the context directory is not
    shutil.rmtree(_product / "services" / "worker")

    # act
    rc = image.build(name="worker")

    # assert
    assert rc == 1
    assert cli.argv_starting("docker", "build") == []
    err = capsys.readouterr().err
    assert "context: services/worker" in err
    assert "dockerfile:" not in err


def test_both_paths_gone_are_both_named_rather_than_the_first_one(cli, _no_provenance, _product, capsys):
    """A message that stopped at the first fault would send the reader round twice. Both keys can be
    stale at once - that is what a directory move does - so both are reported in one answer."""
    # arrange
    (_product / "docker" / "worker.Dockerfile").unlink()
    shutil.rmtree(_product / "services" / "worker")

    # act
    rc = image.build(name="worker")

    # assert
    assert rc == 1
    err = capsys.readouterr().err
    assert "dockerfile: docker/worker.Dockerfile" in err
    assert "context: services/worker" in err
    assert "2 paths that do not exist" in err


def test_three_paths_gone_are_counted_as_three(cli, _no_provenance, _product, capsys):
    # arrange: si#829 - the header said "two paths" for any count above one; a `build_contexts:` directory
    # gone beside the Dockerfile and the context makes three
    manifest = _product / "demo.yaml"
    manifest.write_text(manifest.read_text(encoding="utf-8").replace(
        "    tag: latest\n", "    tag: latest\n    build_contexts:\n      api: services/api\n"), encoding="utf-8")
    (_product / "docker" / "worker.Dockerfile").unlink()
    shutil.rmtree(_product / "services" / "worker")

    # act
    rc = image.build(name="worker")

    # assert
    assert rc == 1
    err = capsys.readouterr().err
    assert "declares 3 paths that do not exist" in err
    assert "two" not in err


def test_a_declared_path_that_is_gone_is_answered_without_docker_on_the_host(monkeypatch, _no_provenance,
                                                                            _product, capsys):
    """The ORDER, which is the other half of the si#74 decision. The check used to sit after
    `ensure_docker`, so on a host with no docker the answer to "my manifest points at nothing" was "you
    have no docker" - a true statement about the wrong question, and the kernel's own recurring defect.

    Contrast `test_a_missing_docker_kills_the_build_rather_than_hinting` below: with the paths intact,
    a missing docker still dies. Only a broken declaration overtakes it.
    """
    # arrange: the real gate, no docker anywhere, and a Dockerfile that is not there
    monkeypatch.setattr(docker, "ensure_docker", _REAL_ENSURE_DOCKER)
    monkeypatch.setattr(docker.shutil, "which", lambda name: None)
    monkeypatch.setenv(docker.DOCKER_BOOTSTRAP_ENV, "0")
    (_product / "Dockerfile").unlink()

    # act: rc rather than SystemExit is the assertion - the docker gate never ran
    rc = image.build(name="app", tag="1.0")

    # assert
    assert rc == 1
    assert "dockerfile: Dockerfile" in capsys.readouterr().err


def test_a_failing_build_hands_back_dockers_own_rc(monkeypatch, _no_provenance):
    # arrange
    fake = _Cli(verdict={("docker", "build"): 7})
    monkeypatch.setattr(image, "run", fake.run)
    monkeypatch.setattr(image, "stream", fake.stream)

    # act
    rc = image.build(name="app", tag="1.0")

    # assert
    assert rc == 7


def test_a_build_that_exits_zero_without_producing_the_image_is_red(monkeypatch, _no_provenance):
    """The 0.1.7 shape: rc 0 and nothing behind it. One cheap question separates a green build from a
    release step that pushes a reference the daemon does not have."""
    # arrange
    fake = _Cli(verdict={("docker", "image", "inspect"): 1})
    monkeypatch.setattr(image, "run", fake.run)
    monkeypatch.setattr(image, "stream", fake.stream)

    # act
    rc = image.build(name="app", tag="1.0")

    # assert
    assert rc == 1


def test_a_missing_docker_kills_the_build_rather_than_hinting(monkeypatch, capsys):
    """The opposite decision from `build:site`, and #31 acceptance 4. There a missing tool is a hint and
    rc 0, because the output is not the point of the run; here it is the whole point."""
    # arrange: the real gate, with no docker anywhere and no bootstrap opt-in
    monkeypatch.setattr(docker, "ensure_docker", _REAL_ENSURE_DOCKER)
    monkeypatch.setattr(docker.shutil, "which", lambda name: None)
    monkeypatch.setenv(docker.DOCKER_BOOTSTRAP_ENV, "0")

    # act / assert
    with pytest.raises(SystemExit) as exit_:
        image.build(name="app", tag="1.0")
    assert exit_.value.code == 1
    assert "docker" in capsys.readouterr().err


# --- release ------------------------------------------------------------------------------------------

@pytest.fixture
def logins(monkeypatch):
    """A docker login that succeeds, recorded - the failure case replaces it deliberately."""
    seen: list = []
    monkeypatch.setattr(githubpackages, "docker_login",
                        lambda registry, **kw: seen.append(registry))
    return seen


def test_a_release_logs_in_pushes_and_then_asks_the_registry(cli, logins):
    # arrange / act
    rc = image.release(name="app", tag="1.0")

    # assert
    assert rc == 0
    assert logins == ["ghcr.io/owner"]
    assert cli.argv_starting("docker", "push")[0] == ["docker", "push", "ghcr.io/owner/demo-app:1.0"]
    # and the question went to the REGISTRY through a client with no local store to answer from - the
    # daemon would say yes for the image that never left the machine, and `docker manifest inspect` says
    # yes for a tag that only exists in ~/.docker/manifests/
    assert cli.argv_starting("oras", "manifest", "fetch")


def _package_linked_to(monkeypatch, linked):
    """The real si#1127 check, with GitHub answering that the package is linked to `linked`; the questions."""
    from simplon.adapters import github
    asked: list = []
    monkeypatch.setattr(image, "_package_holds", _REAL_PACKAGE_HOLDS)
    monkeypatch.setattr(github, "where", lambda origin="": ("owner/demo", "https://api.github.com"))
    monkeypatch.setattr(image.gitops, "origin_url", lambda: "")
    monkeypatch.setattr(github, "container_package",
                        lambda owner, name, api: asked.append((owner, name)) or github.Package("private", linked, "u"))
    return asked


def test_a_release_whose_package_is_linked_elsewhere_is_red_after_the_push(cli, logins, monkeypatch, capsys):
    # arrange: si#1127 - the package claims another repository's access
    asked = _package_linked_to(monkeypatch, "owner/firn")

    # act
    rc = image.release(name="app", tag="1.0")

    # assert: pushed and read back, then asked about the package, and red
    assert rc == 1
    assert cli.argv_starting("docker", "push") and cli.argv_starting("oras", "manifest", "fetch")
    assert asked == [("owner", "demo-app")]
    assert "linked to owner/firn, not owner/demo" in capsys.readouterr().err


def test_a_rehearsal_asks_nothing_about_the_package(cli, logins, monkeypatch):
    # arrange: nothing is pushed, so there is no package of this push to ask about
    asked = _package_linked_to(monkeypatch, "owner/firn")

    # act / assert
    assert image.release(name="app", tag="1.0", dry_run=True) == 0
    assert asked == []


def test_a_push_that_failed_asks_nothing_about_the_package(cli, logins, monkeypatch):
    # arrange
    asked = _package_linked_to(monkeypatch, "owner/demo")
    cli.verdict[("docker", "push")] = 1

    # act / assert: the push's own red stands, unmixed with a question about a package it did not reach
    assert image.release(name="app", tag="1.0") == 1
    assert asked == []


# --- si#439: the evidence must be about what is pushed ------------------------------------------------
# A green record from an earlier build read green. The release now compares each reference it pushes with
# the daemon id the bound evidence ran, inside the guard that read it (`results.tested`).

def _released_after(subjects, name="app"):
    """`release` run the way the guard runs it, with the real rule: with `subjects` as what the bound evidence
    ran, or with no evidence bound when `subjects` is None."""
    with pytest.MonkeyPatch.context() as patched:
        patched.setattr(image, "_untested", _REAL_UNTESTED)
        if subjects is None:
            return image.release(name=name, tag="1.0")
        token = results_mod._tested.set(tuple(results_mod.Subject("checked", ref, id_) for ref, id_ in subjects))
        try:
            return image.release(name=name, tag="1.0")
        finally:
            results_mod._tested.reset(token)


def test_a_release_whose_evidence_ran_these_bytes_publishes(cli, logins):
    # arrange
    cli.outputs[("docker", "image", "inspect", "--format")] = "sha256:aa\n"

    # act
    rc = _released_after([("ghcr.io/owner/demo-app:1.0", "sha256:aa")])

    # assert
    assert rc == 0
    assert cli.argv_starting("docker", "push")


def test_evidence_about_another_tag_publishes_nothing(cli, logins, capsys):
    # arrange: the case si#439 measured - yesterday's green record, a release by hand with another --tag
    cli.outputs[("docker", "image", "inspect", "--format")] = "sha256:aa\n"

    # act
    rc = _released_after([("ghcr.io/owner/demo-app:0.9", "sha256:aa")])

    # assert
    assert rc == 1
    assert cli.argv_starting("docker", "push") == [] and logins == []
    err = capsys.readouterr().err
    assert "ghcr.io/owner/demo-app:1.0 was never tested: the evidence ran ghcr.io/owner/demo-app:0.9" in err


def test_evidence_about_the_same_tag_before_a_rebuild_publishes_nothing(cli, logins, capsys):
    # arrange: the case a reference comparison would miss - same tag, new bytes
    cli.outputs[("docker", "image", "inspect", "--format")] = "sha256:bb\n"

    # act
    rc = _released_after([("ghcr.io/owner/demo-app:1.0", "sha256:aa")])

    # assert: told apart from "never tested", because the fix is the same but the cause is not
    assert rc == 1
    assert cli.argv_starting("docker", "push") == []
    err = capsys.readouterr().err
    assert "demo-app:1.0 changed after it was tested: the evidence ran sha256:aa, and it is sha256:bb now" in err
    assert "never tested" not in err


# si#938: the one tested-bytes rule (`results.untested`), its three measured rows. A and B published before:
# no evidence bound was "not untested", and one matching id excused a stale run under the same tag.
@pytest.mark.parametrize("row, subjects, said", [
    ("A", None, "no evidence bound: nothing says what this release publishes was tested"),
    ("B", [("ghcr.io/owner/demo-app:1.0", "sha256:old"), ("ghcr.io/owner/demo-app:1.0", "sha256:aa")],
     "ghcr.io/owner/demo-app:1.0 changed after it was tested: the evidence ran sha256:old, and it is sha256:aa now"),
    ("C", [("ghcr.io/owner/other-app:1.0", "sha256:aa")],
     "ghcr.io/owner/demo-app:1.0 was never tested: the evidence ran ghcr.io/owner/other-app:1.0"),
], ids=["A-no-evidence", "B-stale-beside-current", "C-current-bytes-under-another-reference"])
def test_a_daemon_release_applies_the_one_tested_bytes_rule(cli, logins, capsys, row, subjects, said):
    # arrange
    cli.outputs[("docker", "image", "inspect", "--format")] = "sha256:aa\n"

    # act
    rc = _released_after(subjects)

    # assert
    assert rc == 1
    assert cli.argv_starting("docker", "push") == [] and logins == []
    assert said in capsys.readouterr().err


def test_a_multi_platform_release_compares_every_platform_it_pushes(monkeypatch, logins, _no_provenance,
                                                                   _recorded, _multi, capsys):
    # arrange: arm64 was smoked, amd64 was not
    fake = _fake(monkeypatch, outputs={("oras", "manifest", "fetch"): _INDEX_BOTH,
                                       ("docker", "image", "inspect", "--format"): "sha256:aa\n"})

    # act
    rc = _released_after([("ghcr.io/owner/demo-multi:1.0-linux-arm64", "sha256:aa")], name="multi")

    # assert
    assert rc == 1
    assert fake.argv_starting("docker", "buildx", "bake") == []
    assert "demo-multi:1.0-linux-amd64 was never tested" in capsys.readouterr().err


def test_a_push_that_exits_zero_without_the_tag_reaching_the_registry_is_red(monkeypatch, logins,
                                                                            capsys):
    """#31 acceptance 3, seen red. `docker push` reports success, the registry does not serve the tag -
    measured for real against a local registry:2 whose tag directory was removed under it, and the probe
    answered `not found`."""
    # arrange
    fake = _Cli(verdict={("oras", "manifest", "fetch"): 1})
    monkeypatch.setattr(image, "run", fake.run)
    monkeypatch.setattr(image, "stream", fake.stream)

    # act
    rc = image.release(name="app", tag="1.0")

    # assert
    assert rc == 1
    assert fake.argv_starting("docker", "push")           # it really did push, and reported success
    assert "not in the registry" in capsys.readouterr().err


def test_a_failed_login_stops_the_release_and_names_the_command_that_grants_the_scopes(cli, monkeypatch,
                                                                                       capsys):
    """#31 acceptance 5's first half, and acceptance 4's second. A registry that rejects the credential
    must not end in a traceback the reader has to dig the fix out of."""
    # arrange: off a workflow, where this advice applies (si#361) - CI runs this suite inside one
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    def rejected(registry, **kwargs):
        raise githubpackages.PackageError("docker login to ghcr.io failed: 401 Unauthorized\n"
                                          + githubpackages.scope_advice())
    monkeypatch.setattr(githubpackages, "docker_login", rejected)

    # act
    rc = image.release(name="app", tag="1.0")

    # assert
    assert rc == 1
    assert cli.argv_starting("docker", "push") == []      # nothing was pushed after a refused login
    err = capsys.readouterr().err
    assert "gh auth refresh" in err and "write:packages" in err


def test_a_failing_push_hands_back_dockers_own_rc_and_asks_the_registry_nothing(monkeypatch, logins):
    # arrange: `no basic auth credentials` is what an unauthenticated push against a registry with
    # htpasswd answers with, rc 1 - measured
    fake = _Cli(verdict={("docker", "push"): 1})
    monkeypatch.setattr(image, "run", fake.run)
    monkeypatch.setattr(image, "stream", fake.stream)

    # act
    rc = image.release(name="app", tag="1.0")

    # assert: and nothing is read back, because a push that failed has nothing to confirm
    assert rc == 1
    assert fake.argv_starting("oras", "manifest", "fetch") == []


def test_a_release_without_a_locally_built_image_says_to_build_first(monkeypatch, logins, capsys):
    # arrange
    fake = _Cli(verdict={("docker", "image", "inspect"): 1})
    monkeypatch.setattr(image, "run", fake.run)
    monkeypatch.setattr(image, "stream", fake.stream)

    # act
    rc = image.release(name="app", tag="1.0")

    # assert
    assert rc == 1
    assert logins == [] and fake.argv_starting("docker", "push") == []
    assert "build:image" in capsys.readouterr().err


def test_a_registry_that_is_not_github_gets_no_github_token(cli, monkeypatch, capsys, _product):
    """`registry:` is a MANIFEST KEY. Without this check a product writing `registry: registry.example.com`
    would have a GitHub PAT minted and handed to a third party - and the 401 answered with
    `gh auth refresh`, advice that means nothing there. The module the credential comes from exists
    because a token leaked once."""
    # arrange
    (_product / "demo.yaml").write_text(_MANIFEST.replace("registry: ghcr.io/owner",
                                                          "registry: registry.example.com/team"),
                                        encoding="utf-8")
    monkeypatch.setattr(githubpackages, "docker_login",
                        lambda registry, **kw: pytest.fail("a GitHub token must not leave GitHub"))
    # ... and the operator has stored one, which si#200 made a precondition rather than an assumption
    monkeypatch.setattr(docker, "has_stored_login", lambda host: True)

    # act
    rc = image.release(name="app", tag="1.0")

    # assert: the push still happens, on whatever credential the operator already stored
    assert rc == 0
    assert cli.argv_starting("docker", "push")[0][-1] == "registry.example.com/team/demo-app:1.0"
    assert "no GitHub token is minted" in capsys.readouterr().out


def test_a_push_to_a_registry_with_no_stored_credential_is_refused_rather_than_attempted(
        monkeypatch, capsys, _product, cli):
    """si#200, and it is the other half of `is_github_packages`. That check stops the GitHub token from
    reaching a third-party host; it leaves the third-party host with no credential story at all, and the
    push went out anyway - to be answered by `denied: requested access to the resource is denied`, which
    names no host, no account and no fix. Docker Hub is the registry that made this concrete."""
    # arrange
    (_product / "demo.yaml").write_text(_MANIFEST.replace("registry: ghcr.io/owner",
                                                          "registry: docker.io/team"), encoding="utf-8")
    monkeypatch.setattr(docker, "has_stored_login", lambda host: False)

    # act
    rc = image.release(name="app", tag="1.0")

    # assert: refused BEFORE the push, and the message names the host and the command that fixes it
    assert rc == 1
    assert cli.argv_starting("docker", "push") == []
    said = capsys.readouterr().err
    assert "docker login docker.io" in said and "docker.io/team/demo-app:1.0" in said


def test_the_credential_is_asked_about_the_host_and_not_about_the_whole_registry(monkeypatch, cli,
                                                                                 _product):
    # arrange: `registry:` carries the namespace too (`docker.io/team`), and `docker login` knows only
    # hosts - asking about the namespace would answer no for a host that IS logged in
    (_product / "demo.yaml").write_text(_MANIFEST.replace("registry: ghcr.io/owner",
                                                          "registry: docker.io/team"), encoding="utf-8")
    asked: list = []
    monkeypatch.setattr(docker, "has_stored_login", lambda host: asked.append(host) or True)

    # act
    image.release(name="app", tag="1.0")

    # assert
    assert asked == ["docker.io"]


def test_github_packages_still_mints_its_own_credential_rather_than_demanding_a_stored_one(monkeypatch,
                                                                                           cli, logins):
    # arrange: the GHCR path logs in for itself, so demanding a stored credential there would refuse the
    # one registry this kernel CAN authenticate to on its own
    monkeypatch.setattr(docker, "has_stored_login",
                        lambda host: pytest.fail("the GHCR path mints its own credential"))

    # act
    rc = image.release(name="app", tag="1.0")

    # assert
    assert rc == 0 and logins == ["ghcr.io/owner"]


def test_a_failing_push_to_a_registry_that_is_not_github_says_nothing_about_gh(monkeypatch, capsys,
                                                                               _product):
    # arrange
    (_product / "demo.yaml").write_text(_MANIFEST.replace("registry: ghcr.io/owner",
                                                          "registry: registry.example.com/team"),
                                        encoding="utf-8")
    fake = _Cli(verdict={("docker", "push"): 1})
    monkeypatch.setattr(image, "run", fake.run)
    monkeypatch.setattr(image, "stream", fake.stream)
    monkeypatch.setattr(docker, "has_stored_login", lambda host: True)

    # act
    rc = image.release(name="app", tag="1.0")

    # assert
    assert rc == 1
    assert "gh auth refresh" not in capsys.readouterr().err


def test_the_scope_advice_on_a_failed_push_is_offered_as_a_condition_not_a_diagnosis(monkeypatch,
                                                                                     logins, capsys):
    # arrange: a push fails on a full disk and a dead network too, and a message that says the same thing
    # whatever happened says nothing at all
    fake = _Cli(verdict={("docker", "push"): 1})
    monkeypatch.setattr(image, "run", fake.run)
    monkeypatch.setattr(image, "stream", fake.stream)

    # act
    image.release(name="app", tag="1.0")

    # assert
    err = capsys.readouterr().err
    assert "if the registry refused it rather than the network" in err
    assert "gh auth refresh" in err


def test_a_release_builds_nothing_of_its_own(cli, logins):
    # arrange: build and release are two of the five verbs and stay two commands, so a product that
    # builds an image for a smoke test is never one typo away from publishing it
    # act
    image.release(name="app", tag="1.0")

    # assert
    assert cli.argv_starting("docker", "build") == []


def test_a_missing_docker_kills_the_release_too(monkeypatch, capsys):
    # arrange
    monkeypatch.setattr(docker, "ensure_docker", _REAL_ENSURE_DOCKER)
    monkeypatch.setattr(docker.shutil, "which", lambda name: None)
    monkeypatch.setenv(docker.DOCKER_BOOTSTRAP_ENV, "0")

    # act / assert
    with pytest.raises(SystemExit) as exit_:
        image.release(name="app", tag="1.0")
    assert exit_.value.code == 1


# --- the registry probe -------------------------------------------------------------------------------

def test_the_probe_asks_oras_and_never_a_docker_client(monkeypatch):
    """The read-back is worth exactly its inability to answer from local state. `docker image inspect`
    answers about the daemon; `docker manifest inspect` answers out of `~/.docker/manifests/` - measured,
    it returned rc 0 for a `:cached` tag the registry did not have. oras keeps no such store."""
    # arrange
    fake = _Cli()
    monkeypatch.setattr(image, "run", fake.run)

    # act
    present = image.published("localhost:5000/probe:t1")

    # assert
    assert present is True
    assert fake.calls == [["oras", "manifest", "fetch", "--descriptor", "localhost:5000/probe:t1"]]
    assert [call for call in fake.calls if call[0] == "docker"] == []


def test_a_probe_that_cannot_answer_is_not_a_publish(monkeypatch):
    # arrange: no attempt to tell "the tag is missing" from "the registry could not be asked" - reading
    # the client's wording for that decision is parsing formatted text, and both readings mean the same
    # thing here
    fake = _Cli(verdict={("oras", "manifest", "fetch"): 1})
    monkeypatch.setattr(image, "run", fake.run)

    # act / assert
    assert image.published("ghcr.io/owner/demo-app:1.0") is False


@pytest.mark.parametrize("unasked", [
    image.Result(-9, "", "`oras manifest fetch` gave no answer within 120 s and was stopped\n", timed_out=True),
    image.Result(127, "", "[Errno 2] No such file or directory: 'oras'",
                 not_started="[Errno 2] No such file or directory: 'oras'"),
], ids=["timed-out", "not-started"])
def test_a_registry_that_could_not_be_asked_is_not_read_as_not_published(monkeypatch, unasked):
    # arrange (si#740): no wording is parsed - the Result itself says the client never answered, and
    # "could not ask" is not "the registry does not serve it" (a deploy would say exactly that)
    monkeypatch.setattr(githubpackages, "require_oras", lambda: None)
    monkeypatch.setattr(image, "run", lambda argv, **kw: unasked)

    # act / assert: the client's own words travel with the refusal
    with pytest.raises(githubpackages.PackageError, match=re.escape(unasked.err.strip())):
        image.published("ghcr.io/owner/demo-app:1.0")


def test_the_probe_provides_oras_rather_than_assuming_it(monkeypatch):
    # arrange: the gate INSTALLS oras where it can; a host where even that failed must not have the
    # missing binary surface as a FileNotFoundError out of subprocess
    fake = _Cli()
    monkeypatch.setattr(image, "run", fake.run)
    monkeypatch.setattr(githubpackages, "require_oras",
                        lambda: (_ for _ in ()).throw(githubpackages.PackageError("no oras")))

    # act / assert
    with pytest.raises(githubpackages.PackageError):
        image.published("ghcr.io/owner/demo-app:1.0")
    assert fake.calls == []


def test_a_release_provisions_the_probes_tool_before_it_pushes_anything(cli, logins, monkeypatch,
                                                                        capsys):
    """An image in a registry that nobody can confirm is the worst of both: the push happened and the
    verdict is unavailable. So the gate runs first, and a host that cannot get oras never pushes."""
    # arrange
    monkeypatch.setattr(githubpackages, "require_oras",
                        lambda: (_ for _ in ()).throw(githubpackages.PackageError("no oras")))

    # act
    rc = image.release(name="app", tag="1.0")

    # assert
    assert rc == 1
    assert cli.argv_starting("docker", "push") == [] and logins == []
    assert "not attempted" in capsys.readouterr().err


def test_the_reference_is_joined_the_way_release_artifact_joins_its_own():
    # arrange: one product's image and its artifact cannot end up spelled differently
    cfg = image.Image(registry="ghcr.io/owner/", repository="/demo-app", dockerfile="Dockerfile",
                      context=".")

    # act / assert
    assert image.reference(cfg, "1.0") == "ghcr.io/owner/demo-app:1.0"


# --- si#274: rc 0 and no output is a third state ------------------------------------------------------

def test_a_toplevel_that_answers_nothing_is_told_apart_from_one_that_answers_elsewhere(tmp_path, capsys,
                                                                                       monkeypatch):
    """si#274, SEEN RED, and the red it replaces was invisible.

    `git rev-parse --show-toplevel` exiting 0 and printing nothing became `Path("")` - which **is**
    `PosixPath('.')` and resolves to the working directory - so the check below compared the cwd with the
    product root, found them different, and reported this tree as living inside somebody else's checkout.
    The message said so in as many words: *"the nearest one is ."*. Measured on a self-hosted runner on
    2026-09-16, where it made a green suite red once and passed on the re-run.

    The two states have to stay apart. "Your tree sits inside another checkout" is a real diagnosis a
    product can act on; "git said nothing" is a broken tool, and telling somebody to declare
    `build_args:` because of it would send them to fix the wrong thing.
    """
    # arrange: a real checkout, and a git whose --show-toplevel succeeds and says nothing
    root = _checkout(tmp_path / "product")
    real = image.gitops.run

    def mute(argv, **kwargs):
        if "--show-toplevel" in argv:
            return Result(rc=0, out="\n", err="")
        return real(argv, **kwargs)

    monkeypatch.setattr(image.gitops, "run", mute)

    # act
    derived = image.provenance(root)

    # assert: nothing derived, and the warning blames the tool rather than the tree
    warning = capsys.readouterr().out
    assert derived == {}
    assert "printed nothing" in warning, warning
    assert "si#274" in warning, warning
    assert "no git checkout of its own" not in warning, warning


def test_a_describe_that_answers_nothing_does_not_stamp_an_empty_version(tmp_path, capsys, monkeypatch):
    """The same third state one line down, and it had never been seen to fire - which is the reason to
    write it before it does. An empty `describe` would have stamped `VERSION=""` into the image: a label
    that is present, empty and wrong, which a reader cannot tell from a build that declined to say."""
    # arrange
    root = _checkout(tmp_path / "product")
    real = image.gitops.run

    def mute(argv, **kwargs):
        if "describe" in argv:
            return Result(rc=0, out="", err="")
        return real(argv, **kwargs)

    monkeypatch.setattr(image.gitops, "run", mute)

    # act
    derived = image.provenance(root)

    # assert
    warning = capsys.readouterr().out
    assert derived == {}, f"an empty version reached the build arguments: {derived}"
    assert "`describe`" in warning and "printed nothing" in warning, warning


def test_a_checkout_that_answers_normally_is_untouched_by_any_of_it(tmp_path):
    """The assurance the two refusals must not spend: an ordinary repository still derives both values."""
    # arrange
    root = _checkout(tmp_path / "product")

    # act
    derived = image.provenance(root)

    # assert
    assert derived["VERSION"] == "v1.2.3"
    assert len(derived["REVISION"]) == 40


@pytest.fixture
def _tagged(monkeypatch):
    """One resolved tag, so a smoke test is about the run rather than about tag derivation - which
    `resolve_tag` has its own tests for, and which has no git to derive from in a tmp_path."""
    monkeypatch.setattr(image, "resolve_tag", lambda cfg, tag, derived="": "1.2.3")

# --- test:image - running what the build produced (si#301, firn#110) ----------------------------------

def test_a_smoke_run_starts_the_reference_the_build_would_have_produced(cli, _no_provenance, _product,
                                                                        monkeypatch):
    """The three verbs name ONE reference. A smoke test that resolved its tag differently would be
    testing an image the build did not produce and the release will not publish - which is the failure
    `release` already guards against from the other side."""
    # arrange
    (_product / "fixture").mkdir()
    monkeypatch.setattr(image, "present_locally", lambda ref: True)
    monkeypatch.setattr(image, "resolve_tag", lambda cfg, tag, derived="": "1.2.3")

    # act
    rc = image.smoke("app", argv="check", mount="fixture:/workspace")

    # assert
    assert rc == 0
    started = cli.argv_starting("docker", "run")
    assert len(started) == 1
    assert "ghcr.io/owner/demo-app:1.2.3" in started[0]
    assert "check" == started[0][-1]
    assert f"{_product / 'fixture'}:/workspace" in started[0]


def test_a_smoke_run_names_and_labels_its_container_for_the_product(cli, _no_provenance, _product,
                                                                    _tagged, monkeypatch):
    # arrange: si#412 - firn's cleanup could find a `toolchain:run` container by label, not this one
    monkeypatch.setattr(image, "present_locally", lambda ref: True)

    # act
    image.smoke("app", argv="check")

    # assert
    lifecycle_name(cli.argv_starting("docker", "run")[0], "demo")


def test_a_smoke_run_as_the_caller_hands_over_no_uid_where_the_host_has_none(cli, _no_provenance, _product,
                                                                               _tagged, monkeypatch):
    # arrange: si#661 - Windows has no `os.getuid`. `user:` (the default) went through an inline copy of
    # `docker.user_args()` without its guard, so this run was an AttributeError before docker started.
    # Simulated as `test_user_args_is_empty_where_the_host_has_no_uid_concept` does; no Windows host ran it.
    monkeypatch.setattr(image, "present_locally", lambda ref: True)
    monkeypatch.delattr(docker.os, "getuid", raising=False)

    # act
    rc = image.smoke("app", argv="check")

    # assert: the run starts, as the image's own USER - the mount carries no ownership to get wrong
    assert rc == 0
    started = cli.argv_starting("docker", "run")
    assert len(started) == 1
    assert "--user" not in started[0]


def test_an_interrupted_smoke_run_removes_the_container_it_named(_no_provenance, _product, _tagged,
                                                                  removals, monkeypatch):
    # arrange: the interrupt arrives while the client runs, as a Ctrl-C or a runner cancel does
    started: list = []

    def interrupted(argv, **kwargs):
        if argv[:2] == ["docker", "run"]:
            started.append(list(argv))
            raise KeyboardInterrupt
        return Result(rc=0, out="", err="")
    monkeypatch.setattr(image, "run", interrupted)
    monkeypatch.setattr(image, "present_locally", lambda ref: True)

    # act
    with pytest.raises(KeyboardInterrupt):
        image.smoke("app", argv="check")

    # assert: the container the line named is the one removed, and the interrupt still arrives
    assert removals == [lifecycle_name(started[0], "demo")]


def test_a_smoke_run_refuses_an_image_the_daemon_does_not_hold(cli, _no_provenance, _product, _tagged,
                                                               monkeypatch, capsys):
    """It runs what a build produced and never pulls, so a missing image is a refusal that names the
    verb which would produce it - not a silent `docker pull` of whatever the registry has."""
    # arrange
    (_product / "fixture").mkdir()
    monkeypatch.setattr(image, "present_locally", lambda ref: False)

    # act
    rc = image.smoke("app", argv="check", mount="fixture:/workspace")

    # assert
    assert rc == 1
    assert cli.argv_starting("docker", "run") == []
    assert "build image" in capsys.readouterr().err


def test_a_smoke_run_hands_back_the_containers_own_return_code(cli, _no_provenance, _product, _tagged,
                                                               monkeypatch):
    """The rc is the product's answer about its own image, so it travels rather than being flattened
    to 1: a gate that reports every failure as the same number is one nobody can triage."""
    # arrange
    (_product / "fixture").mkdir()
    monkeypatch.setattr(image, "present_locally", lambda ref: True)
    monkeypatch.setattr(image, "run", _Cli(verdict={("docker", "run"): 3}).run)

    # act
    rc = image.smoke("app", argv="check", mount="fixture:/workspace")

    # assert
    assert rc == 3


def test_a_smoke_run_refuses_output_that_does_not_say_what_was_expected(_no_provenance, _product,
                                                                        _tagged, monkeypatch, capsys):
    """An exit code of zero is the weaker half of the claim. A distroless image whose entrypoint is
    missing its model files can still exit 0 on `--help`, so a product may name what it must SAY."""
    # arrange
    (_product / "fixture").mkdir()
    monkeypatch.setattr(image, "present_locally", lambda ref: True)
    monkeypatch.setattr(image, "run", _Cli(output="something else entirely").run)

    # act
    rc = image.smoke("app", argv="check", mount="fixture:/workspace", expect="0 errors")

    # assert
    assert rc == 1
    assert "0 errors" in capsys.readouterr().err


def test_a_smoke_run_whose_expected_text_is_on_stderr_says_stdout_was_searched(_no_provenance, _product,
                                                                              _tagged, monkeypatch, capsys):
    """si#1264: the wording `test:host-file` pins against a real run (`test_hostnative.ON_STDERR`), here."""
    (_product / "fixture").mkdir()
    monkeypatch.setattr(image, "present_locally", lambda ref: True)
    monkeypatch.setattr(image, "run", lambda argv, **kw: Result(rc=0, out="something else\n",
                                                                err="2 output files written\n"))

    rc = image.smoke("app", argv="check", mount="fixture:/workspace", expect="2 output files")

    assert rc == 1
    err = capsys.readouterr().err
    assert (" exited 0 and did not print what was expected on stdout, the stream `expect:` searches.\n"
            "  expected to find: 2 output files\n"
            "  found on stderr; `expect:` searches stdout\n"
            "  stdout:\n"
            "    something else\n"
            "  stderr:\n"
            "    2 output files written\n") in err


def test_expand_tag_replaces_every_tag_placeholder():
    # act / assert
    assert image.expand_tag("firn {tag} / {tag}", "v1.2.3") == "firn v1.2.3 / v1.2.3"
    assert image.expand_tag("no braces", "v1") == "no braces"


# --- si#554: a bounded run, and the environment it starts in ------------------------------------------

def _timeouts(monkeypatch, *, hangs: bool = False) -> list:
    """The `timeout` every `docker run` was handed; with `hangs`, the run comes back timed out, as `run` does."""
    seen: list = []

    def fake(argv, **kwargs):
        if argv[:2] == ["docker", "run"]:
            seen.append(kwargs.get("timeout"))
            if hangs:
                return Result(rc=-9, out="", err="", timed_out=True)
        return Result(rc=0, out="", err="")
    monkeypatch.setattr(image, "run", fake)
    return seen


def test_a_smoke_run_is_bounded_by_default(_no_provenance, _product, _tagged, monkeypatch):
    """A server image whose CMD never exits must not hang the gate (agile-cockpit#157): the bound is a
    default, so the hang is impossible rather than merely avoidable."""
    # arrange
    monkeypatch.setattr(image, "present_locally", lambda ref: True)
    seen = _timeouts(monkeypatch)

    # act
    image.smoke("app")

    # assert
    assert seen == [image.SMOKE_TIMEOUT]
    assert image.SMOKE_TIMEOUT > 0


def test_a_smoke_run_takes_the_timeout_it_is_given(_no_provenance, _product, _tagged, monkeypatch):
    # arrange
    monkeypatch.setattr(image, "present_locally", lambda ref: True)
    seen = _timeouts(monkeypatch)

    # act
    image.smoke("app", timeout=7)

    # assert
    assert seen == [7]


def test_a_smoke_run_past_its_timeout_is_red_with_its_own_sentence_and_a_red_record(
        _no_provenance, _product, _tagged, removals, monkeypatch, capsys):
    # arrange
    text = (_product / "demo.yaml").read_text(encoding="utf-8")
    (_product / "demo.yaml").write_text(
        text + "  app-checked: { kind: test-result, path: build/test/app.json }\n", encoding="utf-8")
    monkeypatch.setattr(image, "present_locally", lambda ref: True)
    monkeypatch.setattr(image, "local_id", lambda ref: "sha256:aa")
    _timeouts(monkeypatch, hangs=True)

    # act
    rc = image.smoke("app", timeout=5, results="app-checked")

    # assert: red, said, the container removed, and the record says there was no exit code at all
    assert rc == 1
    assert "gave no answer within 5 s" in capsys.readouterr().err
    assert len(removals) == 1
    record = json.loads((_product / "build" / "test" / "app.json").read_text(encoding="utf-8"))
    assert record["verdict"] == 1
    assert record["runs"][0]["rc"] is None


def test_a_smoke_run_refuses_a_timeout_that_is_no_limit(cli, _no_provenance, _product, _tagged, monkeypatch,
                                                         capsys):
    # arrange
    monkeypatch.setattr(image, "present_locally", lambda ref: True)

    # act
    rc = image.smoke("app", timeout=0)

    # assert
    assert rc == 1
    assert cli.argv_starting("docker", "run") == []
    assert "timeout" in capsys.readouterr().err


def test_a_smoke_run_passes_the_environment_it_is_given(cli, _no_provenance, _product, _tagged, monkeypatch):
    """A run condition belongs beside the run, not inside `argv` behind an `env` the image may not have."""
    # arrange
    monkeypatch.setattr(image, "present_locally", lambda ref: True)

    # act
    rc = image.smoke("app", argv="check", env={"COCKPIT_REQUIRE_SECRET": "0"})

    # assert
    assert rc == 0
    started = cli.argv_starting("docker", "run")[0]
    assert started[started.index("-e") + 1] == "COCKPIT_REQUIRE_SECRET=0"
    assert started[-1] == "check"


def test_a_smoke_run_forwards_a_name_without_a_value_from_the_callers_environment(
        cli, _no_provenance, _product, _tagged, monkeypatch):
    """A secret stays out of the manifest: `NAME: ~` hands docker the name, and docker reads the value."""
    # arrange
    monkeypatch.setattr(image, "present_locally", lambda ref: True)
    monkeypatch.setenv("SECRET_KEY", "s3cret")

    # act
    rc = image.smoke("app", env={"SECRET_KEY": None})

    # assert: the value is not on the command line
    assert rc == 0
    started = cli.argv_starting("docker", "run")[0]
    assert started[started.index("-e") + 1] == "SECRET_KEY"
    assert "s3cret" not in " ".join(started)


def test_a_smoke_run_refuses_a_forwarded_name_the_caller_does_not_have(cli, _no_provenance, _product, _tagged,
                                                                       monkeypatch, capsys):
    """docker would pass nothing for an unset name and the image would start without it - a run that
    looks configured and is not. So the absent variable is a refusal that names it, before anything runs."""
    # arrange
    monkeypatch.setattr(image, "present_locally", lambda ref: True)
    monkeypatch.delenv("SECRET_KEY", raising=False)

    # act
    rc = image.smoke("app", env={"SECRET_KEY": None})

    # assert
    assert rc == 1
    assert cli.argv_starting("docker", "run") == []
    assert "SECRET_KEY" in capsys.readouterr().err


def test_a_smoke_run_refuses_an_env_that_is_not_a_mapping_of_names(cli, _no_provenance, _product, _tagged,
                                                                   monkeypatch):
    # arrange
    monkeypatch.setattr(image, "present_locally", lambda ref: True)

    # act / assert
    with pytest.raises(ValueError, match="env"):
        image.smoke("app", env="SECRET_KEY=1")
    with pytest.raises(ValueError, match="env"):
        image.smoke("app", env={"A B": "1"})
    assert cli.argv_starting("docker", "run") == []


def test_a_malformed_env_leaves_no_earlier_record_behind(cli, _no_provenance, _product, _tagged, monkeypatch):
    """A refusal raised from the manifest's shape is still a run that did not happen: yesterday's green
    record must not outlive it and be read by a release as today's verdict."""
    # arrange
    text = (_product / "demo.yaml").read_text(encoding="utf-8")
    (_product / "demo.yaml").write_text(
        text + "  app-checked: { kind: test-result, path: build/test/app.json }\n", encoding="utf-8")
    record = _product / "build" / "test" / "app.json"
    record.parent.mkdir(parents=True)
    record.write_text('{"image": "app", "verdict": 0, "runs": []}\n', encoding="utf-8")
    monkeypatch.setattr(image, "present_locally", lambda ref: True)

    # act
    with pytest.raises(ValueError, match="env"):
        image.smoke("app", env={"FOO": [1]}, results="app-checked")

    # assert
    assert not record.exists()


# --- test:image `caches:` - the toolchain's caches, over the image under test (si#866) -------------------

def test_a_smoke_run_mounts_a_dir_cache_it_made_as_the_caller(cli, _no_provenance, _product, _tagged,
                                                              monkeypatch, tmp_path):
    """firn's builder job ran `test:image` with an empty Gradle home on every run: `mount:` binds under the
    product tree, which actions/checkout empties. A `dir:` cache lives outside it and is made as the caller
    before the run, the same guarantee `toolchain:run` gives (si#865)."""
    # arrange
    monkeypatch.setattr(image, "present_locally", lambda ref: True)
    monkeypatch.setenv("DELIVERY_DIR_CACHE", str(tmp_path / "caches"))
    monkeypatch.setattr(image.labinstance, "resolve", lambda *a, **k: "main")

    # act
    rc = image.smoke("app", argv="check", caches=[{"dir": "gradle", "path": "/cache/gradle"}])

    # assert
    assert rc == 0
    made = tmp_path / "caches" / "demo" / "gradle-main"
    assert made.is_dir() and made.stat().st_uid == os.getuid()
    started = cli.argv_starting("docker", "run")[0]
    bound = f"{made.resolve()}:/cache/gradle"
    assert bound in started
    assert started.index(bound) < started.index("ghcr.io/owner/demo-app:1.2.3")


def test_a_smoke_run_names_a_volume_cache_as_the_toolchain_does(cli, _no_provenance, _product, _tagged,
                                                                monkeypatch):
    """One naming for one key: `<product>-<volume>-<instance>`, netctl#453's property."""
    # arrange
    monkeypatch.setattr(image, "present_locally", lambda ref: True)
    monkeypatch.setattr(image.labinstance, "resolve", lambda *a, **k: "main")

    # act
    rc = image.smoke("app", user=False, caches=[{"volume": "gradle", "path": "/cache/gradle"}])

    # assert
    assert rc == 0
    started = cli.argv_starting("docker", "run")[0]
    assert "demo-gradle-main:/cache/gradle" in started


def test_a_smoke_run_without_caches_resolves_no_instance(cli, _no_provenance, _product, _tagged, monkeypatch):
    """The instance is read only where a cache needs it (si#105): a manifest with no `instance:` section
    must keep running its smoke tests."""
    # arrange
    monkeypatch.setattr(image, "present_locally", lambda ref: True)

    def refused(*a, **k):
        raise AssertionError("no cache, no instance")
    monkeypatch.setattr(image.labinstance, "resolve", refused)

    # act / assert
    assert image.smoke("app") == 0


def test_a_smoke_run_refuses_a_cache_it_cannot_make_before_anything_runs(cli, _no_provenance, _product, _tagged,
                                                                         monkeypatch, tmp_path, capsys):
    """A cache the image was told to use and cannot reach is a refusal, never a run without it: the tool
    would write into a path in the image the caller cannot write."""
    # arrange
    monkeypatch.setattr(image, "present_locally", lambda ref: True)
    (tmp_path / "blocker").write_text("a file, not a directory", encoding="utf-8")
    monkeypatch.setenv("DELIVERY_DIR_CACHE", str(tmp_path / "blocker" / "caches"))
    monkeypatch.setattr(image.labinstance, "resolve", lambda *a, **k: "main")

    # act
    rc = image.smoke("app", caches=[{"dir": "gradle", "path": "/cache/gradle"}])

    # assert
    assert rc == 1
    assert cli.argv_starting("docker", "run") == []
    assert "cache 'gradle'" in capsys.readouterr().err


def test_a_malformed_cache_is_refused_and_leaves_no_earlier_record(cli, _no_provenance, _product, _tagged,
                                                                   monkeypatch):
    """The toolchain's own refusal, in this command's name, and a run that did not happen leaves no
    yesterday's green record for a release to read."""
    # arrange
    text = (_product / "demo.yaml").read_text(encoding="utf-8")
    (_product / "demo.yaml").write_text(
        text + "  app-checked: { kind: test-result, path: build/test/app.json }\n", encoding="utf-8")
    record = _product / "build" / "test" / "app.json"
    record.parent.mkdir(parents=True)
    record.write_text('{"image": "app", "verdict": 0, "runs": []}\n', encoding="utf-8")
    monkeypatch.setattr(image, "present_locally", lambda ref: True)

    # act
    with pytest.raises(SystemExit):
        image.smoke("app", results="app-checked",
                    caches=[{"volume": "gradle", "dir": "gradle", "path": "/cache/gradle"}])

    # assert
    assert not record.exists()
    assert cli.argv_starting("docker", "run") == []


def test_smoke_expects_the_resolved_tag(_no_provenance, _product, monkeypatch):
    """`expect` is what the output must contain, and an image that prints its own version names the tag
    it was built under; a product should not retype that constant in a second place."""
    # arrange
    handed = []
    monkeypatch.setattr(image, "present_locally", lambda ref: True)
    monkeypatch.setattr(image, "_run_once",
                        lambda ref, options, argv, expect, rc, timeout: handed.append(expect) or (0, 0))

    # act
    rc = image.smoke("app", argv="--version", tag="v9.9.9", expect="firn {tag}")

    # assert
    assert rc == 0
    assert handed == ["firn v9.9.9"]


def test_a_smoke_run_refuses_a_mount_that_is_not_a_directory_of_this_product(cli, _no_provenance,
                                                                            _product, _tagged,
                                                                            monkeypatch, capsys):
    """`_inside_the_product`'s rule, reaching the one task that would otherwise let a manifest mount
    a sibling checkout into a container: a path that leaves the product is refused before docker is
    asked, and a path that is simply not there is said as itself."""
    # arrange
    monkeypatch.setattr(image, "present_locally", lambda ref: True)

    # act
    rc = image.smoke("app", argv="check", mount="does-not-exist:/workspace")

    # assert
    assert rc == 1
    assert cli.argv_starting("docker", "run") == []


# --- si#303: `rc:` is an expectation, not a tolerance -------------------------------------------------


def test_an_expected_refusal_is_green(_no_provenance, _product, _tagged, monkeypatch):
    """THE STATEMENT si#303 ASKED FOR, and it could not be made at all: `rc != 0 is red` left a system
    level unable to say *the image REFUSES a broken input*, which is the other half of what it wants to
    say about a shipped artefact. The consumer who asked has had the fixture for months and could not
    use it."""
    (_product / "fixture").mkdir()
    monkeypatch.setattr(image, "present_locally", lambda ref: True)
    monkeypatch.setattr(image, "run", _Cli(verdict={("docker", "run"): 2}).run)

    assert image.smoke("app", argv="check", mount="fixture:/workspace", rc=2) == 0


def test_an_expected_refusal_that_does_not_happen_is_red(_no_provenance, _product, _tagged,
                                                         monkeypatch, capsys):
    """AN EXPECTATION AND NOT A TOLERANCE, which is the whole of why it takes a value. A tolerance widens
    what counts as green; an expectation moves it, so success where a refusal was demanded is a failure
    - and the image's own 0 must not be handed back as this task's verdict, or the failure would be
    reported as green."""
    (_product / "fixture").mkdir()
    monkeypatch.setattr(image, "present_locally", lambda ref: True)
    monkeypatch.setattr(image, "run", _Cli().run)          # the container exits 0

    rc = image.smoke("app", argv="check", mount="fixture:/workspace", rc=2)

    assert rc == 1, "a refusal that did not happen was reported with the container's own success"
    assert "2 was expected" in capsys.readouterr().err


def test_the_default_is_unchanged_and_says_nothing_about_an_expectation(_no_provenance, _product,
                                                                        _tagged, monkeypatch, capsys):
    """Every manifest written before si#303 keeps its meaning, and the message for the ordinary case
    does not grow a clause about an expectation nobody stated."""
    (_product / "fixture").mkdir()
    monkeypatch.setattr(image, "present_locally", lambda ref: True)
    monkeypatch.setattr(image, "run", _Cli(verdict={("docker", "run"): 3}).run)

    rc = image.smoke("app", argv="check", mount="fixture:/workspace")

    assert rc == 3
    assert "was expected" not in capsys.readouterr().err


def test_what_the_image_says_is_still_checked_when_a_refusal_was_expected(_no_provenance, _product,
                                                                          _tagged, monkeypatch, capsys):
    """The two halves compose: a product may demand that the image refuse AND that it say why. Without
    this the `expect` branch would only ever run for a zero exit, which is where it started."""
    (_product / "fixture").mkdir()
    monkeypatch.setattr(image, "present_locally", lambda ref: True)
    monkeypatch.setattr(image, "run", _Cli(verdict={("docker", "run"): 2},
                                           output="something else entirely").run)

    rc = image.smoke("app", argv="check", mount="fixture:/workspace", rc=2, expect="model is broken")

    assert rc == 1
    assert "model is broken" in capsys.readouterr().err


# --- si#344 C.3: a test writes its own result ---------------------------------------------------------

def test_a_smoke_run_writes_its_verdict_record_to_the_result_it_is_bound_to(cli, _no_provenance, _product,
                                                                           _tagged, monkeypatch):
    # arrange
    text = (_product / "demo.yaml").read_text(encoding="utf-8")
    (_product / "demo.yaml").write_text(
        text + "  app-checked: { kind: test-result, path: build/test/app.json }\n", encoding="utf-8")
    monkeypatch.setattr(image, "present_locally", lambda ref: True)
    cli.outputs[("docker", "image", "inspect", "--format")] = "sha256:aa\n"

    # act
    rc = image.smoke("app", argv="check", results="app-checked")

    # assert: si#439 - each run names the daemon id of what it ran, the subject a release compares
    assert rc == 0
    record = json.loads((_product / "build" / "test" / "app.json").read_text(encoding="utf-8"))
    assert record["image"] == "app"
    assert record["verdict"] == 0
    assert record["runs"] == [{"reference": "ghcr.io/owner/demo-app:1.2.3", "id": "sha256:aa", "platform": "",
                               "argv": "check", "expected_rc": 0, "rc": 0, "verdict": 0}]


def test_a_failing_smoke_run_still_writes_its_record_with_the_failure(cli, _no_provenance, _product, _tagged,
                                                                      monkeypatch):
    # arrange
    text = (_product / "demo.yaml").read_text(encoding="utf-8")
    (_product / "demo.yaml").write_text(
        text + "  app-checked: { kind: test-result, path: build/test/app.json }\n", encoding="utf-8")
    monkeypatch.setattr(image, "present_locally", lambda ref: True)
    cli.verdict[("docker", "run")] = 2

    # act
    rc = image.smoke("app", argv="check", results="app-checked")

    # assert
    assert rc == 2
    record = json.loads((_product / "build" / "test" / "app.json").read_text(encoding="utf-8"))
    assert record["verdict"] == 2


def test_a_smoke_run_refused_before_it_runs_leaves_no_earlier_record_behind(cli, _no_provenance, _product,
                                                                           _tagged, monkeypatch):
    # arrange: yesterday's green record, and an image the daemon does not hold today (final review, C.3)
    text = (_product / "demo.yaml").read_text(encoding="utf-8")
    (_product / "demo.yaml").write_text(
        text + "  app-checked: { kind: test-result, path: build/test/app.json }\n", encoding="utf-8")
    stale = _product / "build" / "test" / "app.json"
    stale.parent.mkdir(parents=True)
    stale.write_text('{"image": "app", "verdict": 0, "runs": []}\n', encoding="utf-8")
    monkeypatch.setattr(image, "present_locally", lambda ref: False)

    # act
    rc = image.smoke("app", argv="check", results="app-checked")

    # assert
    assert rc == 1
    assert not stale.exists()


# --- the pointer a build leaves behind (si#314) --------------------------------------------------------

def test_a_build_records_what_it_produced_under_the_output_directory(cli, _no_provenance, _product,
                                                                     tmp_path):
    """si#314: a container image lives in a daemon, not in a directory, so the promise "everything this
    build produced is discoverable under one directory" can only be kept with a POINTER. It is the same
    shape as `deploy/image/image.pin`, and it is what a deployment redeems anyway - the alternative,
    `docker save`, is about a gigabyte of tarball per build written by something nobody reads."""
    # arrange: the daemon answers with the id of the image it just built
    cli.output = "sha256:abc123"

    # act
    rc = image.build(name="worker")

    # assert
    assert rc == 0
    record = tmp_path / "build" / "docker" / "image.txt"
    assert record.is_file()
    written = record.read_text(encoding="utf-8")
    assert "ghcr.io/owner/demo-worker:latest" in written
    # the local IMAGE ID, and it is labelled as that rather than as a digest: a freshly built image has
    # no registry digest at all - that one exists only once something has been pushed
    assert "sha256:abc123" in written


def test_the_record_follows_a_declared_output_root(cli, _no_provenance, _product, tmp_path):
    # arrange: a product that publishes out of another root takes the pointer with it
    manifest = (tmp_path / "demo.yaml")
    manifest.write_text("output: build-out\n" + manifest.read_text(encoding="utf-8"), encoding="utf-8")

    # act
    image.build(name="worker")

    # assert
    assert (tmp_path / "build-out" / "docker" / "image.txt").is_file()


def test_a_record_that_cannot_be_written_does_not_turn_a_real_image_red(cli, _no_provenance, _product,
                                                                       tmp_path, monkeypatch, capsys):
    """The image IS built, and reporting a built image as a failed build would be the opposite lie to the
    one this ticket is about. The write is reported instead - loudly, because a promise quietly not kept
    is the defect this repository hunts."""
    # arrange: the record cannot be written (the root-owned `build/` tasks/docs.py records). Only the record:
    # since si#964 the Dockerfile copy the build reads is written there too, and that failure IS red.
    real = pathlib.Path.write_text

    def _refuse(self, *args, **kwargs):
        if self.name == image.RECORD:
            raise PermissionError("Permission denied")
        return real(self, *args, **kwargs)
    monkeypatch.setattr(pathlib.Path, "write_text", _refuse)

    # act
    rc = image.build(name="worker")

    # assert
    assert rc == 0
    assert "image.txt" in capsys.readouterr().out


# --- si#347: one image, several platforms, one manifest list -------------------------------------------
#
# firn publishes its image for linux/amd64 AND linux/arm64 from an x86_64 runner, and its Dockerfile starts
# `FROM` another image the same manifest declares and nobody publishes. Everything below is the argv the
# kernel hands buildx and the reading of what the registry answers; the end-to-end half was measured
# against a local `registry:2` and is recorded in the si#347 block of `simplon.tasks.image`.

_MULTI = """
  base:
    kind: image
    registry: ghcr.io/owner
    repository: demo-base
    dockerfile: docker/base.Dockerfile
    context: .
    tag: "25"
  multi:
    kind: image
    registry: ghcr.io/owner
    repository: demo-multi
    dockerfile: Dockerfile
    context: .
    platforms: [linux/amd64, linux/arm64]
    contexts: [base]
  single-on-base:
    kind: image
    registry: ghcr.io/owner
    repository: demo-single
    dockerfile: Dockerfile
    context: .
    contexts: [base]
  multi-oci:
    kind: directory
    path: build/image
"""

#: What `docker buildx ls --format json` prints for a bootstrapped builder that can run both - one JSON
#: object per line, the shape measured with buildx v0.38.0.
_BUILDER_BOTH = ('{"Name":"simplon","Driver":"docker-container","Nodes":[{"Name":"simplon0",'
                 '"Platforms":["linux/amd64","linux/amd64/v2","linux/arm64","linux/386"]}]}\n'
                 '{"Name":"default","Driver":"docker","Nodes":[{"Platforms":["linux/amd64"]}]}\n')
_BUILDER_AMD64_ONLY = ('{"Name":"simplon","Driver":"docker-container","Nodes":[{"Name":"simplon0",'
                       '"Platforms":["linux/amd64","linux/amd64/v2","linux/386"]}]}\n')

#: The index buildx pushed to a local registry:2 on 2026-10-10, trimmed to the fields that are read:
#: two platform manifests and the two attestation manifests buildx adds with `unknown/unknown`.
_INDEX_BOTH = """{"schemaVersion": 2, "mediaType": "application/vnd.oci.image.index.v1+json", "manifests": [
 {"mediaType": "application/vnd.oci.image.manifest.v1+json", "digest": "sha256:4e89", "platform": {"architecture": "amd64", "os": "linux"}},
 {"mediaType": "application/vnd.oci.image.manifest.v1+json", "digest": "sha256:f674", "platform": {"architecture": "arm64", "os": "linux"}},
 {"mediaType": "application/vnd.oci.image.manifest.v1+json", "digest": "sha256:7d37", "platform": {"architecture": "unknown", "os": "unknown"},
  "annotations": {"vnd.docker.reference.type": "attestation-manifest"}},
 {"mediaType": "application/vnd.oci.image.manifest.v1+json", "digest": "sha256:35fc", "platform": {"architecture": "unknown", "os": "unknown"},
  "annotations": {"vnd.docker.reference.type": "attestation-manifest"}}]}"""
_INDEX_AMD64_ONLY = """{"schemaVersion": 2, "mediaType": "application/vnd.oci.image.index.v1+json", "manifests": [
 {"mediaType": "application/vnd.oci.image.manifest.v1+json", "digest": "sha256:4e89", "platform": {"architecture": "amd64", "os": "linux"}}]}"""
_SINGLE_MANIFEST = """{"schemaVersion": 2, "mediaType": "application/vnd.oci.image.manifest.v1+json",
 "config": {"mediaType": "application/vnd.oci.image.config.v1+json", "digest": "sha256:aa"}, "layers": []}"""


@pytest.fixture
def _multi(_product):
    """The fixture manifest with three more images: a dependency with a constant tag, a two-platform image
    built FROM it, and a single-platform image built FROM it."""
    (_product / "demo.yaml").write_text(_MANIFEST + _MULTI.lstrip("\n"),
                                        encoding="utf-8")
    (_product / "docker" / "base.Dockerfile").write_text("FROM busybox:1.36\n", encoding="utf-8")
    return _product


#: The manifest digests bake reports per loaded platform - the same two the index fixtures carry, which is
#: what a warm push measured: the published children ARE the loaded images.
_LOADED = {"linux/amd64": "sha256:4e89", "linux/arm64": "sha256:f674"}


#: The index digest bake reports for the `type=oci` target (si#789): the archive's one root.
_INDEX = "sha256:3473"


def _bake_reports(digests, index=_INDEX):
    """A bake that writes its `--metadata-file` the way buildx v0.38.0 does for `type=docker` targets, and
    the way v0.39.1 does for the `type=oci` archive target: its `containerimage.digest` is the INDEX
    (measured 2026-11-27, si#789: the archive's index.json names exactly that digest)."""
    def effect(argv):
        if "--metadata-file" not in argv:
            return
        targets = argv[argv.index("--metadata-file") + 2:]
        document = {target: {"containerimage.digest": digests[platform]}
                    for target in targets for platform in digests
                    if target == image.platform_target("multi", platform)}
        if image.archive_target("multi") in targets:
            document[image.archive_target("multi")] = {"containerimage.digest": index} if index else {}
        Path(argv[argv.index("--metadata-file") + 1]).write_text(json.dumps(document), encoding="utf-8")
    return effect


@pytest.fixture(autouse=True)
def _builder_lock(monkeypatch, tmp_path):
    """A lock of this test's own: the machine's is held by whatever builds here."""
    monkeypatch.setattr(image, "BUILDER_LOCK", tmp_path / "builder.lock")
    return tmp_path / "builder.lock"


def _fake(monkeypatch, *, verdict=None, outputs=None, loaded=None, index=_INDEX) -> _Cli:
    fake = _Cli(verdict=verdict, outputs={("docker", "buildx", "ls"): _BUILDER_BOTH,
                                          ("docker", "version"): "linux/amd64",
                                          _NODE_IMAGE: pins.IMAGES["buildkit"],
                                          **(outputs or {})},
                effects={("docker", "buildx", "bake"): _bake_reports(loaded or _LOADED, index)})
    monkeypatch.setattr(image, "run", fake.run)
    monkeypatch.setattr(image, "stream", fake.stream)
    monkeypatch.setattr(image, "run_stream", fake.run_stream)
    return fake


@pytest.fixture
def _recorded(_multi):
    """What a full `build image` of `multi:1.0` records, so a release test is about the release."""
    record = _multi / "build" / "docker" / "built-multi.json"
    record.parent.mkdir(parents=True, exist_ok=True)
    record.write_text(json.dumps({"reference": "ghcr.io/owner/demo-multi:1.0", "platforms": _LOADED}),
                      encoding="utf-8")
    return record


def _images(**entries: dict) -> dict:
    """A manifest document whose `artifacts:` holds `entries`, each of `kind: image` (si#344 B2)."""
    return {"artifacts": {name: {"kind": "image", **body} for name, body in entries.items()}}


def _body(**extra) -> dict:
    return {"registry": "ghcr.io/owner", "repository": "demo-app", "dockerfile": "Dockerfile",
            "context": ".", **extra}


# --- the declaration --------------------------------------------------------------------------------

def test_a_declared_platform_list_is_carried_in_order():
    # arrange
    data = _images(app=_body(platforms=["linux/amd64", "linux/arm64"]))

    # act
    cfg = image.declared(data, "app")

    # assert
    assert cfg.platforms == ("linux/amd64", "linux/arm64")


def test_an_image_without_platforms_declares_none():
    # arrange
    data = _images(app=_body())

    # act
    cfg = image.declared(data, "app")

    # assert
    assert (cfg.platforms, cfg.contexts) == ((), ())


@pytest.mark.parametrize("platforms,fragment", [
    ("linux/amd64", "'platforms' must be a list of non-empty strings"),
    (["amd64"], "is not '<os>/<arch>[/<variant>]'"),
    (["linux/arm/v7/extra"], "is not '<os>/<arch>[/<variant>]'"),
    ([7], "'platforms' must be a list of non-empty strings"),
])
def test_a_platform_list_that_buildx_would_refuse_is_refused_at_the_declaration(platforms, fragment):
    # arrange
    data = _images(app=_body(platforms=platforms))

    # act
    raised = pytest.raises(ValueError, match=re.escape(fragment))

    # assert
    with raised:
        image.declared(data, "app")


@pytest.mark.parametrize("platforms,expected", [
    ([], ()),
    (["linux/amd64", "linux/arm64", "linux/amd64"], ("linux/amd64", "linux/arm64")),
])
def test_a_restated_or_empty_platform_list_builds_rather_than_being_refused(platforms, expected):
    """Neither is broken: an empty list says what no key says, a repeated platform says it twice. Refusing
    either would forbid a manifest that builds, which is an expression rule nothing measured asks for."""
    # arrange
    data = _images(app=_body(platforms=platforms))

    # act
    cfg = image.declared(data, "app")

    # assert
    assert cfg.platforms == expected


def test_a_context_listed_twice_is_one_context():
    # arrange
    data = _images(app=_body(contexts=["base", "base"]), base=_body(tag="1"))

    # act
    cfg = image.declared(data, "app")

    # assert
    assert [name for name, _ in cfg.contexts] == ["base"]


def test_a_context_without_a_constant_tag_is_named_by_the_version_it_would_be_built_under():
    """A Dockerfile can name such a dependency with a global `ARG VERSION` before its FROM, and the kernel
    passes VERSION to both - so the context is named the way the dependency's own build would tag it."""
    # arrange
    data = _images(app=_body(contexts=["base"]), base=_body(repository="demo-base"))
    cfg = image.declared(data, "app")

    # act
    name = image.context_name(cfg.contexts[0][1], "v1.2.3")

    # assert
    assert name == "ghcr.io/owner/demo-base:v1.2.3"


def test_a_context_names_a_declared_image_and_carries_it_whole():
    # arrange
    data = _images(app=_body(platforms=["linux/amd64"], contexts=["base"]),
                   base=_body(repository="demo-base", dockerfile="base.Dockerfile", tag="25"))

    # act
    cfg = image.declared(data, "app")

    # assert: the name a Dockerfile's FROM uses is the dependency's OWN reference, derived, not retyped
    assert [name for name, _ in cfg.contexts] == ["base"]
    assert image.context_name(cfg.contexts[0][1]) == "ghcr.io/owner/demo-base:25"


@pytest.mark.parametrize("images,fragment", [
    ({"app": _body(contexts="base"), "base": _body(tag="1")}, "'contexts' must be a list of non-empty strings"),
    ({"app": _body(contexts=["nope"]), "base": _body(tag="1")}, "context 'nope' is not an image in the"),
    ({"app": _body(contexts=["app"], tag="1")}, "contexts form a cycle: app -> app"),
    ({"app": _body(contexts=["base"]), "base": _body(contexts=["app"], tag="1")},
     "contexts form a cycle: app -> base -> app"),
    ({"my.app": _body(platforms=["linux/amd64"])}, "cannot name a buildx bake target"),
    ({"app": _body(contexts=["my.base"]), "my.base": _body(tag="1")}, "cannot name a buildx bake target"),
])
def test_a_context_that_cannot_be_supplied_is_refused_by_name(images, fragment):
    # arrange
    data = _images(**images)
    name = next(iter(images))

    # act
    raised = pytest.raises(ValueError, match=fragment)

    # assert
    with raised:
        image.declared(data, name)


# --- si#343: a `kind: file` as a context ---------------------------------------------------------------

_FILE = {"kind": "file", "path": "build/dist/gradle.zip", "url": "https://e.org/g.zip", "sha256": "a" * 64}


def test_a_file_context_is_carried_beside_the_image_contexts_and_not_as_one():
    # arrange
    data = _images(app=_body(contexts=["base", "gradle-dist"]), base=_body(tag="1"))
    data["artifacts"]["gradle-dist"] = _FILE

    # act
    cfg = image.declared(data, "app")

    # assert
    assert [name for name, _ in cfg.contexts] == ["base"]
    assert cfg.files == (("gradle-dist", "build/dist/gradle.zip"),)


def test_a_file_context_without_a_path_is_refused_by_name():
    # arrange
    data = _images(app=_body(contexts=["gradle-dist"]))
    data["artifacts"]["gradle-dist"] = {k: v for k, v in _FILE.items() if k != "path"}

    # act / assert
    with pytest.raises(ValueError, match="context 'gradle-dist' is a `file` and declares no `path:`"):
        image.declared(data, "app")


def test_a_bake_target_is_handed_the_files_directory_under_the_entrys_name(tmp_path):
    # arrange
    data = _images(app=_body(platforms=["linux/amd64"], contexts=["gradle-dist"]))
    data["artifacts"]["gradle-dist"] = _FILE
    cfg = image.declared(data, "app")

    # act
    bake = image.bake_definition(cfg, "app", "ghcr.io/owner/demo-app:1", {}, tmp_path,
                                 staging=tmp_path / "build/docker")

    # assert
    assert bake["target"]["app"]["contexts"] == {"gradle-dist": str(tmp_path / "build/dist")}


def _with_file_context(product, commands=""):
    manifest = _MANIFEST.replace("artifacts:\n", f"ci:\n  build:\n    tasks:\n{commands}artifacts:\n", 1) \
        if commands else _MANIFEST
    (product / "demo.yaml").write_text(manifest + f"""\
  tool:
    kind: image
    registry: ghcr.io/owner
    repository: demo-tool
    dockerfile: Dockerfile
    context: .
    contexts: [gradle-dist]
  gradle-dist: {{ kind: file, path: build/dist/gradle.zip, url: "https://e.org/g.zip", sha256: {"a" * 64} }}
""", encoding="utf-8")


def test_the_build_is_handed_the_fetched_files_directory_as_a_build_context(cli, _no_provenance, _product):
    # arrange
    _with_file_context(_product)
    (_product / "build/dist").mkdir(parents=True)
    (_product / "build/dist/gradle.zip").write_bytes(b"zip")

    # act
    image.build(name="tool", tag="1")

    # assert
    argv = cli.argv_starting("docker", "build")[0]
    assert argv[argv.index("--build-context") + 1] == f"gradle-dist={_product / 'build/dist'}"


def test_a_file_context_not_yet_fetched_is_named_before_docker_is_started(cli, _no_provenance, _product, capsys):
    # arrange
    _with_file_context(_product)

    # act
    rc = image.build(name="tool", tag="1")

    # assert: red, docker never asked, and the message says which step has not run - here no command
    # produces the file, so that is what it says, and the coordinate is the way out
    assert rc == 1
    assert cli.argv_starting("docker", "build") == []
    assert ("contexts: gradle-dist - no file at build/dist/gradle.zip; no command in demo.yaml produces "
            "it: place `build:fetch` with `with: { name: gradle-dist }` under a command, and run that"
            in capsys.readouterr().err)


def test_a_file_context_not_yet_fetched_names_the_product_command_that_fetches_it(cli, _no_provenance,
                                                                                  _product, capsys):
    # arrange: si#494 - the product's own words, as firn places it (`build gradle`)
    _with_file_context(_product, '      gradle: { command: "build:fetch", with: { name: gradle-dist } }\n'
                                 '      tool-image: { command: "build:image", produces: { image: tool } }\n')

    # act
    rc = image.build(name="tool", tag="1")

    # assert: the command a user types, not the coordinate nothing on their command line is called
    err = capsys.readouterr().err
    assert rc == 1
    assert ("contexts: gradle-dist - no file at build/dist/gradle.zip; run `./demo.sh build gradle` first, "
            "which makes it" in err)
    assert "build:fetch" not in err


_FETCHES_GRADLE = ('      gradle: { command: "build:fetch", with: { name: gradle-dist } }\n'
                   '      tool-image: { command: "build:image", produces: { image: tool } }\n')


def test_a_file_context_a_command_makes_ends_with_that_command_and_nothing_else(cli, _no_provenance,
                                                                                _product, capsys):
    # arrange: si#826, firn's measurement on 0.47.0 - `build builder` before `build gradle`. The entry is
    # right and nothing has to move, so the stale-declaration tail would send the reader to edit a
    # correct manifest
    _with_file_context(_product, _FETCHES_GRADLE)

    # act
    rc = image.build(name="tool", tag="1")

    # assert: the last line of the message is the command advice
    err = capsys.readouterr().err
    assert rc == 1
    assert err.rstrip().endswith("contexts: gradle-dist - no file at build/dist/gradle.zip; "
                                 "run `./demo.sh build gradle` first, which makes it")
    assert "move what it names" not in err


def test_a_file_context_no_command_makes_keeps_the_fix_the_entry_tail(cli, _no_provenance, _product, capsys):
    # arrange: si#826 - with no producer, the declaration may well be what is wrong
    _with_file_context(_product)

    # act
    rc = image.build(name="tool", tag="1")

    # assert
    assert rc == 1
    assert ("fix the `artifacts.tool:` entry, or move what it names - docker would have failed later, "
            "about something else" in capsys.readouterr().err)


def test_a_missing_dockerfile_beside_a_made_file_context_names_only_the_dockerfile_line(cli, _no_provenance,
                                                                                       _product, capsys):
    # arrange: si#826 - both kinds in one run; the tail is about the declared path alone
    _with_file_context(_product, _FETCHES_GRADLE)
    (_product / "Dockerfile").unlink()

    # act
    rc = image.build(name="tool", tag="1")

    # assert
    err = capsys.readouterr().err
    assert rc == 1
    assert "run `./demo.sh build gradle` first, which makes it" in err
    assert ("fix the `dockerfile:` line of the `artifacts.tool:` entry, or move what it names - docker "
            "would have failed later, about something else" in err)


# --- si#664: `build_contexts:`, a named DIRECTORY under the product root ----------------------------------

#: biz-cockpit's frontend entry, as its live `biz-cockpit.yaml` declares it (read 2026-11-14 through the GitHub
#: API; the frozen `fixtures/manifests/biz-cockpit.yaml` is the pre-si#344 `images:` form): the backend's
#: published contract handed to the frontend's build as a directory context.
_BIZ_COCKPIT_FRONTEND = {"kind": "image", "name": "biz-cockpit-frontend", "context": "src/frontend",
                         "dockerfile": "pkg/Dockerfile", "build_contexts": {"backend-api": "src/backend/api"},
                         "registry": "ghcr.io", "repository": "marcozwyssig/biz-cockpit-frontend"}


def test_the_biz_cockpit_frontends_directory_context_reaches_docker_build(cli, _no_provenance, _product):
    """si#664: the schema accepted `build_contexts:` and `build:image` dropped it, so the Dockerfile's
    `COPY --from=backend-api` asked Docker Hub for an image of that name."""
    # arrange
    cfg = image.declared({"artifacts": {"frontend": _BIZ_COCKPIT_FRONTEND}}, "frontend")

    # act
    image.build_image(cfg, "1", _product, {}, _product / "build/docker/frontend/Dockerfile")

    # assert
    argv = cli.argv_starting("docker", "build")[0]
    assert argv[argv.index("--build-context") + 1] == f"backend-api={_product / 'src/backend/api'}"


def test_a_directory_context_is_baked_under_its_name(tmp_path):
    # arrange
    data = _images(app=_body(platforms=["linux/amd64"], build_contexts={"api": "src/api"}))
    cfg = image.declared(data, "app")

    # act
    bake = image.bake_definition(cfg, "app", "ghcr.io/owner/demo-app:1", {}, tmp_path,
                                 staging=tmp_path / "build/docker")

    # assert
    assert bake["target"]["app"]["contexts"] == {"api": str(tmp_path / "src/api")}


def test_a_missing_directory_context_is_named_before_docker_is_started(cli, _no_provenance, _product, capsys):
    # arrange
    (_product / "demo.yaml").write_text(_MANIFEST + "    build_contexts: { api: src/api }\n", encoding="utf-8")

    # act
    rc = image.build(name="worker", tag="1")

    # assert
    assert rc == 1
    assert cli.argv_starting("docker", "build") == []
    assert "build_contexts: api - no directory under the product root answers to src/api" in capsys.readouterr().err


def test_a_directory_context_outside_the_product_is_refused_by_name():
    # arrange
    data = _images(app=_body(build_contexts={"api": "../elsewhere/api"}))

    # act / assert
    with pytest.raises(ValueError, match="'build_contexts.api'"):
        image.declared(data, "app")


def test_a_name_in_both_contexts_and_build_contexts_is_refused_rather_than_one_silently_winning():
    # arrange
    data = _images(app=_body(contexts=["gradle-dist"], build_contexts={"gradle-dist": "src/dist"}))
    data["artifacts"]["gradle-dist"] = _FILE

    # act / assert
    with pytest.raises(ValueError, match="'gradle-dist' is named by both `contexts:` and `build_contexts:`"):
        image.declared(data, "app")


def test_a_broken_dependency_is_refused_as_itself_and_not_as_its_dependent():
    # arrange: the dependency is missing a required key
    data = _images(app=_body(contexts=["base"]),
                   base={"registry": "ghcr.io/owner", "dockerfile": "D", "context": ".", "tag": "1"})

    # act
    raised = pytest.raises(ValueError, match=r"'artifacts\.base' declares no `repository:`")

    # assert
    with raised:
        image.declared(data, "app")


# --- build: unchanged without `platforms:` ----------------------------------------------------------

def test_an_image_without_platforms_builds_with_exactly_the_argv_it_had_before(cli, _no_provenance,
                                                                                _product):
    """si#347's third acceptance line, held as a literal: the whole argv, not a few members of it."""
    # arrange / act
    rc = image.build(name="worker")

    # assert
    assert rc == 0
    assert cli.argv_starting("docker", "build") == [[
        "docker", "build", "--file", str(_product / "build/docker/worker/worker.Dockerfile"),
        "--tag", "ghcr.io/owner/demo-worker:latest",
        "--build-arg", "PYTHON_VERSION=3.12", "--build-arg", "SLIM=true",
        str(_product / "services/worker")]]
    assert cli.argv_starting("docker", "buildx") == []


def test_a_release_without_platforms_pushes_and_probes_exactly_as_before(cli, logins):
    # arrange / act
    rc = image.release(name="worker")

    # assert
    assert rc == 0
    assert cli.argv_starting("docker", "push") == [["docker", "push", "ghcr.io/owner/demo-worker:latest"]]
    assert cli.argv_starting("oras") == [["oras", "manifest", "fetch", "--descriptor",
                                          "ghcr.io/owner/demo-worker:latest"]]
    assert cli.argv_starting("docker", "buildx") == []


def test_a_single_platform_image_built_from_another_needs_that_one_built_first(monkeypatch, _no_provenance,
                                                                               _multi, capsys):
    """Without `platforms:` the build is the plain `docker build` it always was, and that resolves FROM in
    the daemon - so the dependency has to be there, and saying so beats docker's pull from a registry that
    never had it."""
    # arrange
    fake = _fake(monkeypatch, verdict={("docker", "image", "inspect", "ghcr.io/owner/demo-base:25"): 1})

    # act
    rc = image.build(name="single-on-base", tag="1.0")

    # assert
    assert rc == 1
    assert fake.argv_starting("docker", "build") == []
    err = capsys.readouterr().err
    assert "ghcr.io/owner/demo-base:25" in err and "build:image" in err and "name: base" in err


def test_the_dependency_not_built_yet_is_answered_with_the_product_command_that_builds_it(
        monkeypatch, _no_provenance, _multi, capsys):
    # arrange: si#494 - a command places `build:image` for `base`, so that command is the way out
    manifest = (_MANIFEST + _MULTI.lstrip("\n")).replace(
        "artifacts:\n", 'ci:\n  build:\n    tasks:\n      base-image: { command: "build:image", with: { name: base } }\n'
                        "artifacts:\n", 1)
    (_multi / "demo.yaml").write_text(manifest, encoding="utf-8")
    _fake(monkeypatch, verdict={("docker", "image", "inspect", "ghcr.io/owner/demo-base:25"): 1})

    # act
    rc = image.build(name="single-on-base", tag="1.0")

    # assert
    err = capsys.readouterr().err
    assert rc == 1
    assert "run `./demo.sh build base-image` first, which makes it" in err
    assert "build:image" not in err


def test_a_single_platform_image_whose_dependency_is_built_keeps_the_plain_argv(monkeypatch,
                                                                                _no_provenance, _multi):
    # arrange
    fake = _fake(monkeypatch)

    # act
    rc = image.build(name="single-on-base", tag="1.0")

    # assert
    assert rc == 0
    assert fake.argv_starting("docker", "build") == [[
        "docker", "build", "--file", str(_multi / "build/docker/single-on-base/Dockerfile"),
        "--tag", "ghcr.io/owner/demo-single:1.0",
        str(_multi)]]


# --- build: with `platforms:` -----------------------------------------------------------------------

def test_a_multi_platform_build_bakes_one_target_per_platform_and_never_runs_docker_build(
        monkeypatch, _no_provenance, _multi):
    # arrange
    fake = _fake(monkeypatch)

    # act
    rc = image.build(name="multi", tag="1.0")

    # assert
    assert rc == 0
    assert fake.argv_starting("docker", "build") == []
    bake = fake.argv_starting("docker", "buildx", "bake")
    assert bake == [["docker", "buildx", "bake", "--builder", "simplon", "--file",
                     str(_multi / "build" / "docker" / "bake-multi.json"),
                     "--metadata-file", str(_multi / "build" / "docker" / "bake-multi.metadata.json"),
                     "multi__linux_amd64", "multi__linux_arm64"]]


def test_the_bake_file_supplies_the_dependency_per_platform_and_pushes_only_the_image(monkeypatch,
                                                                                      _multi):
    """The dependency is a TARGET of the same bake, built for the dependent's platforms; it carries no tag
    and no output, so nothing ever publishes it - firn's toolchain is never pushed."""
    # arrange
    monkeypatch.setattr(image, "provenance", lambda root: {"VERSION": "v1", "REVISION": "abc"})
    _fake(monkeypatch)

    # act
    image.build(name="multi", tag="1.0")

    # assert
    bake = json.loads((_multi / "build" / "docker" / "bake-multi.json").read_text(encoding="utf-8"))
    targets = bake["target"]
    assert targets["base"] == {"context": str(_multi),
                               "dockerfile": str(_multi / "build/docker/base/base.Dockerfile"),
                               "platforms": ["linux/amd64", "linux/arm64"],
                               "args": {"VERSION": "v1", "REVISION": "abc"}}
    assert targets["multi"]["platforms"] == ["linux/amd64", "linux/arm64"]
    assert targets["multi"]["tags"] == ["ghcr.io/owner/demo-multi:1.0"]
    assert targets["multi"]["output"] == ["type=registry"]
    assert targets["multi"]["contexts"] == {"ghcr.io/owner/demo-base:25": "target:base"}
    assert targets["multi__linux_arm64"]["platforms"] == ["linux/arm64"]
    assert targets["multi__linux_arm64"]["output"] == [
        "type=docker,name=ghcr.io/owner/demo-multi:1.0-linux-arm64"]
    assert "tags" not in targets["multi__linux_arm64"]
    assert targets["multi__linux_arm64"]["contexts"] == {"ghcr.io/owner/demo-base:25": "target:base"}


def test_the_hosts_own_platform_is_also_tagged_under_the_plain_reference(monkeypatch, _no_provenance,
                                                                         _multi):
    """So every command that runs the image by its reference - firn's system level does - keeps working
    on the host that built it."""
    # arrange
    fake = _fake(monkeypatch)

    # act
    image.build(name="multi", tag="1.0")

    # assert
    assert fake.argv_starting("docker", "tag") == [["docker", "tag", "ghcr.io/owner/demo-multi:1.0-linux-amd64",
                                                    "ghcr.io/owner/demo-multi:1.0"]]


def test_a_host_whose_platform_is_not_declared_tags_nothing_under_the_plain_reference(monkeypatch,
                                                                                    _no_provenance, _multi):
    # arrange
    fake = _fake(monkeypatch, outputs={("docker", "version"): "linux/riscv64"})

    # act
    rc = image.build(name="multi", tag="1.0")

    # assert
    assert rc == 0
    assert fake.argv_starting("docker", "tag") == []


def test_a_missing_buildx_is_refused_naming_where_it_comes_from(monkeypatch, _no_provenance, _multi, capsys):
    """The static CLI `simplon.adapters.docker` bootstraps carries no plugins, so this is reachable on exactly the
    hosts that bootstrap exists for."""
    # arrange
    fake = _fake(monkeypatch, verdict={("docker", "buildx", "version"): 1})

    # act
    rc = image.build(name="multi", tag="1.0")

    # assert
    assert rc == 1
    assert fake.argv_starting("docker", "buildx", "bake") == []
    err = capsys.readouterr().err
    assert "docker-buildx-plugin" in err and "docker/setup-buildx-action" in err


def test_a_builder_that_is_not_there_is_created_with_the_container_driver(monkeypatch, _no_provenance,
                                                                          _multi):
    # arrange
    fake = _fake(monkeypatch, verdict={("docker", "buildx", "inspect"): 1})

    # act
    image.build(name="multi", tag="1.0")

    # assert
    assert fake.argv_starting("docker", "buildx", "create") == [[
        "docker", "buildx", "create", "--name", "simplon", "--driver", "docker-container",
        "--driver-opt", "network=host", "--driver-opt", f"image={pins.IMAGES['buildkit']}", "--bootstrap"]]


def test_a_builder_that_is_there_is_used_as_it_is(monkeypatch, _no_provenance, _multi):
    # arrange
    fake = _fake(monkeypatch)

    # act
    image.build(name="multi", tag="1.0")

    # assert
    assert fake.argv_starting("docker", "buildx", "create") == []
    assert fake.argv_starting("docker", "buildx", "use") == []


def test_a_builder_that_cannot_be_created_is_red_before_anything_is_built(monkeypatch, _no_provenance,
                                                                          _multi, capsys):
    # arrange
    fake = _fake(monkeypatch, verdict={("docker", "buildx", "inspect"): 1, ("docker", "buildx", "create"): 1})

    # act
    rc = image.build(name="multi", tag="1.0")

    # assert
    assert rc == 1
    assert fake.argv_starting("docker", "buildx", "bake") == []
    assert "docker buildx create" in capsys.readouterr().err


_NODE_IMAGE = ("docker", "inspect", "--format", "{{.Config.Image}}", "buildx_buildkit_simplon0")
_HISTORY = ("docker", "buildx", "history", "ls", "--builder", "simplon", "--format", "json")
_REMOVED = [["docker", "buildx", "rm", "--keep-state", "simplon"]]


@pytest.mark.parametrize("history", ["", '{"ref":"a","status":"Completed"}\n{"ref":"b","status":"Error"}\n'])
def test_a_builder_of_another_image_is_replaced_and_keeps_its_cache(history, monkeypatch, _no_provenance, _multi, capsys):
    """si#1399: a builder made before the pin runs what a moving tag named on that day."""
    # arrange
    fake = _fake(monkeypatch, outputs={_NODE_IMAGE: "moby/buildkit:buildx-stable-1\n", _HISTORY: history})

    # act
    rc = image.build(name="multi", tag="1.0")

    # assert
    said = "".join(capsys.readouterr())
    assert rc == 0
    assert fake.argv_starting("docker", "buildx", "rm") == _REMOVED
    assert f"image={pins.IMAGES['buildkit']}" in fake.argv_starting("docker", "buildx", "create")[0]
    assert "moby/buildkit:buildx-stable-1" in said and pins.IMAGES["buildkit"] in said


@pytest.mark.parametrize(("more", "why"), [
    ({"outputs": {_HISTORY: '{"ref":"a","status":"Running"}\n'}}, "a build is running on it"),
    ({"verdict": {_HISTORY: 1}}, "could not be asked"),
    ({"outputs": {_HISTORY: "BUILD ID  NAME\n"}}, "could not be asked"),
])
def test_a_builder_somebody_may_be_using_is_named_and_left(more, why, monkeypatch, _no_provenance, _multi, capsys):
    """Replacing it would end the build of whoever shares this daemon."""
    # arrange
    outputs = {_NODE_IMAGE: "moby/buildkit:buildx-stable-1\n", **more.get("outputs", {})}
    fake = _fake(monkeypatch, outputs=outputs, verdict=more.get("verdict", {}))

    # act
    rc = image.build(name="multi", tag="1.0")

    # assert
    said = "".join(capsys.readouterr())
    assert rc == 0 and fake.argv_starting("docker", "buildx", "rm") == []
    assert why in said and "moby/buildkit:buildx-stable-1" in said and "docker buildx rm --keep-state simplon" in said


def test_a_builder_whose_image_cannot_be_read_is_named_and_left(monkeypatch, _no_provenance, _multi, capsys):
    # arrange
    fake = _fake(monkeypatch, verdict={_NODE_IMAGE: 1})

    # act
    rc = image.build(name="multi", tag="1.0")

    # assert
    assert rc == 0 and fake.argv_starting("docker", "buildx", "rm") == []
    assert "could not read which image" in "".join(capsys.readouterr())


def test_a_builder_another_run_made_again_first_is_used(monkeypatch, _no_provenance, _multi, capsys):
    """Two builds found the old one at once: the second is told `existing instance`, which is no failure."""
    # arrange
    fake = _fake(monkeypatch, verdict={("docker", "buildx", "create"): 1})
    images = iter(["moby/buildkit:v0.1"])
    monkeypatch.setattr(image, "_builder_image", lambda: next(images, pins.IMAGES["buildkit"]))

    # act
    rc = image.build(name="multi", tag="1.0")

    # assert
    assert rc == 0 and len(fake.argv_starting("docker", "buildx", "bake")) == 1
    assert "made again meanwhile by another run" in "".join(capsys.readouterr())


@pytest.fixture
def _other_run(_builder_lock):
    """Another process that holds the builder: `sh` as a build does, `ex` as one that makes it again."""
    children = []

    def hold(how: str, seconds: float) -> None:
        child = subprocess.Popen([sys.executable, "-c", (
            f"import fcntl,os,time; f=os.open({str(_builder_lock)!r},os.O_RDWR|os.O_CREAT,0o644); "
            f"fcntl.flock(f,fcntl.LOCK_{how.upper()}); print('held',flush=True); time.sleep({seconds})")],
            stdout=subprocess.PIPE, text=True)
        children.append(child)
        assert child.stdout.readline() == "held\n"

    yield hold
    for child in children:
        child.kill()
        child.wait()


@pytest.mark.parametrize("outputs", [{_NODE_IMAGE: "moby/buildkit:v0.1\n"},
                                     {("docker", "exec", "buildx_buildkit_simplon0", "cat", "/etc/resolv.conf"):
                                      "nameserver 127.0.0.53\n"}])
def test_a_builder_another_build_is_about_to_use_is_left(outputs, monkeypatch, _no_provenance, _multi, _other_run, capsys):
    """Between another run's look at the builder and its build, the builder's history shows nothing yet."""
    # arrange
    fake = _fake(monkeypatch, outputs=outputs)
    _other_run("sh", 60)

    # act
    rc = image.build(name="multi", tag="1.0")

    # assert
    assert rc == 0 and fake.argv_starting("docker", "buildx", "rm") == []
    assert "another build on this machine uses it" in "".join(capsys.readouterr())


def test_a_build_waits_while_another_run_makes_the_builder_again(monkeypatch, _no_provenance, _multi, _other_run, capsys):
    # arrange
    fake = _fake(monkeypatch)
    _other_run("ex", 1.5)

    # act
    rc = image.build(name="multi", tag="1.0")

    # assert
    assert rc == 0 and len(fake.argv_starting("docker", "buildx", "bake")) == 1
    assert "waiting for it" in "".join(capsys.readouterr())


def test_a_build_holds_the_builder_until_it_has_ended(monkeypatch, _no_provenance, _multi, _builder_lock):
    # arrange
    fake, seen = _fake(monkeypatch), []
    real_run, real = fake.run, fake.stream

    def free(how: str) -> bool:
        probe = f"import fcntl,os,sys; fcntl.flock(os.open(sys.argv[1],os.O_RDONLY),fcntl.LOCK_{how}|fcntl.LOCK_NB)"
        return subprocess.run([sys.executable, "-c", probe, str(_builder_lock)], capture_output=True).returncode == 0

    def asked(argv, *a, **k):
        if tuple(argv) == _NODE_IMAGE:
            seen.append(("prepared", free("SH"), free("EX")))
        return real_run(argv, *a, **k)

    monkeypatch.setattr(image, "run", asked)
    monkeypatch.setattr(image, "stream", lambda *a, **k: (seen.append(("built", free("SH"), free("EX"))), real(*a, **k))[1])

    # act
    image.build(name="multi", tag="1.0")

    # assert: alone while it looks after the builder, then beside other builds, and nobody replaces it before the end
    assert seen == [("prepared", False, False), ("built", True, False)] and free("EX")


def test_a_builder_that_cannot_be_replaced_is_red_before_anything_is_built(monkeypatch, _no_provenance, _multi):
    # arrange
    fake = _fake(monkeypatch, outputs={_NODE_IMAGE: "moby/buildkit:v0.1\n"}, verdict={("docker", "buildx", "create"): 1})

    # act
    rc = image.build(name="multi", tag="1.0")

    # assert
    assert rc == 1 and fake.argv_starting("docker", "buildx", "bake") == []


_RESOLV = ("docker", "exec", "buildx_buildkit_simplon0", "cat", "/etc/resolv.conf")
_BUILDKITD = ("docker", "exec", "buildx_buildkit_simplon0", "cat", "/etc/buildkit/buildkitd.toml")
_STUB = "# Generated by Docker Engine.\nnameserver 127.0.0.53\nsearch example.test\noptions edns0\n"


def test_a_builder_behind_a_loopback_resolver_is_recreated_with_it_passed_through(monkeypatch, _no_provenance,
                                                                                 _multi):
    """si#518: BuildKit replaces a loopback nameserver with Google's in every RUN step."""
    # arrange
    fake = _fake(monkeypatch, outputs={_RESOLV: _STUB})

    # act
    image.build(name="multi", tag="1.0")

    # assert
    config = _multi / "build" / "docker" / "buildkitd.toml"
    assert fake.argv_starting("docker", "buildx", "rm") == [["docker", "buildx", "rm", "--keep-state", "simplon"]]
    assert fake.argv_starting("docker", "buildx", "create") == [[
        "docker", "buildx", "create", "--name", "simplon", "--driver", "docker-container",
        "--driver-opt", "network=host", "--driver-opt", f"image={pins.IMAGES['buildkit']}", "--bootstrap",
        "--buildkitd-config", str(config)]]
    assert image.configured_nameservers(config.read_text(encoding="utf-8")) == ["127.0.0.53"]


def test_a_builder_already_passing_its_loopback_resolver_through_is_used_as_it_is(monkeypatch, _no_provenance,
                                                                                 _multi):
    """The form buildx stores the file in, measured: re-serialised, single quotes, no indent."""
    # arrange
    fake = _fake(monkeypatch, outputs={_RESOLV: _STUB, _BUILDKITD: "[dns]\nnameservers = ['127.0.0.53']\n"})

    # act
    image.build(name="multi", tag="1.0")

    # assert
    assert fake.argv_starting("docker", "buildx", "rm") == []
    assert fake.argv_starting("docker", "buildx", "create") == []


def test_a_builder_whose_resolver_is_not_loopback_is_used_as_it_is(monkeypatch, _no_provenance, _multi):
    # arrange
    fake = _fake(monkeypatch, outputs={_RESOLV: "nameserver 10.0.0.5\nsearch example.test\n"})

    # act
    image.build(name="multi", tag="1.0")

    # assert
    assert fake.argv_starting("docker", "buildx", "rm") == []
    assert fake.argv_starting("docker", "buildx", "create") == []


def test_a_builder_whose_resolver_cannot_be_read_is_warned_about_and_the_build_goes_on(
        monkeypatch, _no_provenance, _multi, capsys):
    """Not read is not "nothing to pass through": the two outcomes are said differently."""
    # arrange
    fake = _fake(monkeypatch, verdict={_RESOLV: 1})

    # act
    rc = image.build(name="multi", tag="1.0")

    # assert
    assert rc == 0
    assert fake.argv_starting("docker", "buildx", "rm") == []
    assert "si#518" in capsys.readouterr().out


def test_a_builder_that_cannot_be_recreated_with_its_resolver_is_red_before_anything_is_built(
        monkeypatch, _no_provenance, _multi, capsys):
    # arrange
    fake = _fake(monkeypatch, outputs={_RESOLV: _STUB}, verdict={("docker", "buildx", "create"): 1})

    # act
    rc = image.build(name="multi", tag="1.0")

    # assert
    assert rc == 1
    assert fake.argv_starting("docker", "buildx", "bake") == []
    assert "--buildkitd-config" in capsys.readouterr().err


@pytest.mark.parametrize("resolv_conf, expected", [
    ("nameserver 127.0.0.53\n", ["127.0.0.53"]),
    ("nameserver 127.0.0.11\nnameserver ::1\n", ["127.0.0.11", "::1"]),
    ("nameserver 10.40.9.1\nnameserver 127.0.0.53\n", ["127.0.0.53"]),
    ("nameserver 10.40.9.1\n# nameserver 127.0.0.53\nsearch 127.example\n", []),
    ("", []),
])
def test_only_the_nameservers_buildkit_drops_are_loopback(resolv_conf, expected):
    # act
    found = image.loopback_nameservers(resolv_conf)

    # assert
    assert found == expected


def test_a_platform_the_builder_cannot_run_is_warned_about_with_the_command_that_registers_it(
        monkeypatch, _no_provenance, _multi, capsys):
    """The decision on emulation: WARN and build, never register and never refuse. A Dockerfile that
    cross-compiles with `--platform=$BUILDPLATFORM` needs no emulator, so a refusal would forbid a working
    product; registering one is a privileged, host-wide act on a shared runner."""
    # arrange
    fake = _fake(monkeypatch, outputs={("docker", "buildx", "ls"): _BUILDER_AMD64_ONLY})

    # act
    rc = image.build(name="multi", tag="1.0")

    # assert
    assert rc == 0
    assert fake.argv_starting("docker", "buildx", "bake")
    assert fake.argv_starting("docker", "run") == []          # nothing registered on the host's behalf
    out = capsys.readouterr()
    said = out.out + out.err
    assert "linux/arm64" in said
    assert f"docker run --privileged --rm {pins.IMAGES['binfmt']} --install arm64" in said


# --- si#546: an image a test runs on a platform the host cannot run is refused before the build -----------

_ARM64_PROBE = ("docker", "run", "--rm", "--platform", "linux/arm64")
_EXEC_FORMAT = "[FATAL tini (6)] exec true failed: Exec format error"


def _tested(product, commands):
    """The `_multi` manifest with `test:image` commands placed under `ci: test:`."""
    (product / "demo.yaml").write_text((_MANIFEST + _MULTI.lstrip("\n")).replace(
        "artifacts:\n", f"ci:\n  test:\n    tasks:\n{commands}artifacts:\n", 1), encoding="utf-8")


_ARM64_TEST = '      arm-check: { command: "test:image", level: system, consumes: { image: multi }, with: { platform: linux/arm64 } }\n'


def test_an_image_a_test_runs_on_a_platform_this_host_cannot_run_is_refused_before_the_build(
        monkeypatch, _no_provenance, _multi, capsys):
    # arrange: firn's case - a test runs the arm64 image, and the host has no emulator
    _tested(_multi, _ARM64_TEST)
    fake = _fake(monkeypatch, verdict={_ARM64_PROBE: 1}, outputs={_ARM64_PROBE: _EXEC_FORMAT})

    # act
    rc = image.build(name="multi", tag="1.0")

    # assert: red in seconds, nothing built, and the answer names the product's command and the way out
    err = capsys.readouterr().err
    assert rc == 1
    assert fake.argv_starting("docker", "buildx", "bake") == []
    assert "is run on linux/arm64 by `./demo.sh test arm-check`" in err
    assert _EXEC_FORMAT in err
    assert "support runner arm64" in err


def test_an_image_a_test_runs_on_a_platform_this_host_runs_is_built(monkeypatch, _no_provenance, _multi):
    # arrange
    _tested(_multi, _ARM64_TEST)
    fake = _fake(monkeypatch)

    # act
    rc = image.build(name="multi", tag="1.0")

    # assert: asked once, with a real run, and then built
    assert rc == 0
    assert len(fake.argv_starting(*_ARM64_PROBE)) == 1
    assert fake.argv_starting("docker", "buildx", "bake")


def test_a_test_without_platform_runs_every_declared_platform_so_it_declares_arm64_too(
        monkeypatch, _no_provenance, _multi, capsys):
    # arrange: `test:image` without `platform:` starts every declared platform (simplon's own `test image`)
    _tested(_multi, '      all-check: { command: "test:image", level: system, consumes: { image: multi } }\n')
    _fake(monkeypatch, verdict={_ARM64_PROBE: 1}, outputs={_ARM64_PROBE: _EXEC_FORMAT})

    # act
    rc = image.build(name="multi", tag="1.0")

    # assert
    assert rc == 1
    assert "by `./demo.sh test all-check`" in capsys.readouterr().err


def test_the_daemons_own_platform_and_a_platform_not_built_here_are_not_probed(monkeypatch, _no_provenance,
                                                                                _multi):
    # arrange: tests run both platforms; this build is narrowed to the native one
    _tested(_multi, '      all-check: { command: "test:image", level: system, consumes: { image: multi } }\n')
    fake = _fake(monkeypatch, verdict={_ARM64_PROBE: 1}, outputs={_ARM64_PROBE: _EXEC_FORMAT})

    # act
    rc = image.build(name="multi", tag="1.0", platform="linux/amd64")

    # assert
    assert rc == 0
    assert fake.argv_starting("docker", "run") == []


def test_a_probe_that_fails_for_another_reason_is_no_verdict_and_the_build_goes_on(monkeypatch,
                                                                                   _no_provenance, _multi,
                                                                                   capsys):
    # arrange: the pull of the probe image failed - that says nothing about emulation
    _tested(_multi, _ARM64_TEST)
    fake = _fake(monkeypatch, verdict={_ARM64_PROBE: 125},
                 outputs={_ARM64_PROBE: "docker: Error response from daemon: Get https://registry-1.docker.io"})

    # act
    rc = image.build(name="multi", tag="1.0")

    # assert: built, and the warning says there was no verdict rather than claiming one
    out = capsys.readouterr()
    assert rc == 0
    assert fake.argv_starting("docker", "buildx", "bake")
    assert "could not ask whether this host runs linux/arm64" in out.out + out.err


def test_the_builder_warning_says_the_build_may_pass_and_the_run_fails(monkeypatch, _no_provenance, _multi,
                                                                        capsys):
    # arrange: si#546 part 2 - the measured order of events, not the expected one
    _fake(monkeypatch, outputs={("docker", "buildx", "ls"): _BUILDER_AMD64_ONLY})

    # act
    image.build(name="multi", tag="1.0")

    # assert
    out = capsys.readouterr()
    said = out.out + out.err
    assert "The build may still pass" in said and "exec format error" in said


def test_a_failed_bake_names_the_emulation_command_when_a_platform_was_not_runnable(monkeypatch,
                                                                                 _no_provenance, _multi,
                                                                                 capsys):
    # arrange
    _fake(monkeypatch, verdict={("docker", "buildx", "bake"): 1},
          outputs={("docker", "buildx", "ls"): _BUILDER_AMD64_ONLY})

    # act
    rc = image.build(name="multi", tag="1.0")

    # assert
    assert rc == 1
    err = capsys.readouterr().err
    assert "exec format error" in err and "--install arm64" in err


def test_a_failed_bake_says_nothing_about_emulation_when_every_platform_was_runnable(monkeypatch,
                                                                                  _no_provenance, _multi,
                                                                                  capsys):
    # arrange
    _fake(monkeypatch, verdict={("docker", "buildx", "bake"): 1})

    # act
    rc = image.build(name="multi", tag="1.0")

    # assert
    assert rc == 1
    assert "binfmt" not in capsys.readouterr().err


def test_a_bake_that_exits_zero_without_loading_a_platform_is_red(monkeypatch, _no_provenance, _multi,
                                                                  capsys):
    # arrange: the arm64 image never reached the daemon
    _fake(monkeypatch, verdict={("docker", "image", "inspect", "ghcr.io/owner/demo-multi:1.0-linux-arm64"): 1})

    # act
    rc = image.build(name="multi", tag="1.0")

    # assert
    assert rc == 1
    assert "ghcr.io/owner/demo-multi:1.0-linux-arm64" in capsys.readouterr().err


def test_a_multi_platform_build_checks_the_dependencys_paths_too(monkeypatch, _no_provenance, _multi,
                                                                capsys):
    # arrange
    (_multi / "docker" / "base.Dockerfile").unlink()
    fake = _fake(monkeypatch)

    # act
    rc = image.build(name="multi", tag="1.0")

    # assert
    assert rc == 1
    assert fake.argv_starting("docker", "buildx", "bake") == []
    assert "dockerfile: docker/base.Dockerfile" in capsys.readouterr().err


def test_a_dependencys_missing_path_names_the_dependencys_entry(monkeypatch, _no_provenance, _multi, capsys):
    # arrange: si#829 - the path is `base`'s, so "fix the `artifacts.multi:` entry" sent the reader to an
    # entry that is right
    (_multi / "docker" / "base.Dockerfile").unlink()
    _fake(monkeypatch)

    # act
    rc = image.build(name="multi", tag="1.0")

    # assert
    err = capsys.readouterr().err
    assert rc == 1
    assert ("fix the `artifacts.base:` entry, or move what it names - docker would have failed later, "
            "about something else" in err)
    assert "artifacts.multi:" not in err
    assert "image 'multi' declares" not in err
    assert f"building image 'multi' found a path that does not exist under {_multi}, declared by image 'base':" in err


def test_missing_paths_in_two_entries_name_each_entry(monkeypatch, _no_provenance, _multi, capsys):
    # arrange: si#829 - one path gone in the built image's entry, one in its dependency's
    (_multi / "docker" / "base.Dockerfile").unlink()
    (_multi / "Dockerfile").unlink()
    _fake(monkeypatch)

    # act
    rc = image.build(name="multi", tag="1.0")

    # assert
    err = capsys.readouterr().err
    assert rc == 1
    assert ("fix the `artifacts.multi:` entry and the `artifacts.base:` entry, or move what they name - "
            "docker would have failed later, about something else" in err)
    assert (f"building image 'multi' found 2 paths that do not exist under {_multi}, declared by images "
            "'multi' and 'base':" in err)


def test_a_multi_platform_build_records_every_platform_it_loaded(monkeypatch, _no_provenance, _multi):
    # arrange
    _fake(monkeypatch)

    # act
    image.build(name="multi", tag="1.0")

    # assert
    record = (_multi / "build" / "docker" / "image.txt").read_text(encoding="utf-8")
    assert "reference: ghcr.io/owner/demo-multi:1.0" in record
    assert "linux/amd64: ghcr.io/owner/demo-multi:1.0-linux-amd64" in record
    assert "linux/arm64: ghcr.io/owner/demo-multi:1.0-linux-arm64" in record


# --- release: one manifest list, read back per platform -----------------------------------------------

@pytest.mark.parametrize("text,expected", [
    (_INDEX_BOTH, {"linux/amd64", "linux/arm64"}),
    (_INDEX_AMD64_ONLY, {"linux/amd64"}),
    ('{"mediaType": "application/vnd.docker.distribution.manifest.list.v2+json", "manifests": ['
     '{"platform": {"os": "linux", "architecture": "arm", "variant": "v7"}}]}', {"linux/arm/v7"}),
    (_SINGLE_MANIFEST, None),
    ("not json", None),
    ("", None),
    ('{"manifests": "nope"}', None),
])
def test_the_platforms_an_index_carries_are_read_and_attestations_are_not_platforms(text, expected):
    # arrange / act
    found = image.index_platforms(text)

    # assert
    assert found == expected


@pytest.mark.parametrize("declared,found,missing", [
    (("linux/amd64", "linux/arm64"), {"linux/amd64", "linux/arm64"}, []),
    (("linux/amd64", "linux/arm64"), {"linux/amd64"}, ["linux/arm64"]),
    (("linux/arm64",), {"linux/arm64/v8"}, []),
    (("linux/arm/v7",), {"linux/arm/v6"}, ["linux/arm/v7"]),
])
def test_a_declared_platform_is_matched_with_or_without_the_variant_the_registry_adds(declared, found,
                                                                                      missing):
    # arrange / act
    result = image.missing_platforms(declared, found)

    # assert
    assert result == missing


def test_a_multi_platform_release_bakes_the_push_and_reads_back_the_index(monkeypatch, logins,
                                                                          _no_provenance, _recorded, _multi):
    # arrange
    fake = _fake(monkeypatch, outputs={("oras", "manifest", "fetch"): _INDEX_BOTH})

    # act
    rc = image.release(name="multi", tag="1.0")

    # assert
    assert rc == 0
    assert logins == ["ghcr.io/owner"]
    assert fake.argv_starting("docker", "push") == []
    bake = ["docker", "buildx", "bake", "--builder", "simplon", "--file", str(_multi / "build" / "docker" / "bake-multi.json")]
    assert fake.argv_starting("docker", "buildx", "bake") == [
        [*bake, "--provenance=false", "--set", "multi__linux_amd64.output=type=image,push=false",
         "--set", "multi__linux_arm64.output=type=image,push=false",
         "--metadata-file", str(_multi / "build" / "docker" / "bake-multi.push.metadata.json"),
         "multi__linux_amd64", "multi__linux_arm64"],
        [*bake, "multi"]]
    assert fake.argv_starting("oras") == [["oras", "manifest", "fetch", "ghcr.io/owner/demo-multi:1.0"]]


def test_a_multi_platform_release_bakes_the_push_with_the_version_the_build_stamped(monkeypatch, logins, _multi):
    """si#1125: the push is a second bake from the derived arguments, so a release that re-derived VERSION
    from `describe` while the build stamped the tag would push a different image than it built and tested."""
    # arrange
    monkeypatch.setattr(image, "provenance", lambda root: {"VERSION": "v1.2.3-1-gabc", "REVISION": "abc"})
    fake = _fake(monkeypatch, outputs={("oras", "manifest", "fetch"): _INDEX_BOTH})
    assert image.build(name="multi", tag="v1.3.0") == 0
    built = {name: target["args"]["VERSION"] for name, target in _baked(_multi).items()}
    fake.calls.clear()

    # act
    rc = image.release(name="multi", tag="v1.3.0")

    # assert
    assert rc == 0, fake.calls
    assert set(built.values()) == {"v1.3.0"}
    assert {name: target["args"]["VERSION"] for name, target in _baked(_multi).items()
            if name in built} == {name: built[name] for name in _baked(_multi) if name in built}
    assert _baked(_multi)["multi"]["args"]["VERSION"] == "v1.3.0"


def test_a_pushed_index_missing_a_declared_platform_is_red_and_names_it(monkeypatch, logins,
                                                                        _no_provenance, _recorded, capsys):
    # arrange
    _fake(monkeypatch, outputs={("oras", "manifest", "fetch"): _INDEX_AMD64_ONLY})

    # act
    rc = image.release(name="multi", tag="1.0")

    # assert
    assert rc == 1
    err = capsys.readouterr().err
    assert "linux/arm64" in err and "linux/amd64" in err


def test_a_pushed_tag_that_is_a_single_manifest_is_not_a_multi_platform_publish(monkeypatch, logins,
                                                                                _no_provenance, _recorded,
                                                                                capsys):
    # arrange
    _fake(monkeypatch, outputs={("oras", "manifest", "fetch"): _SINGLE_MANIFEST})

    # act
    rc = image.release(name="multi", tag="1.0")

    # assert
    assert rc == 1
    assert "not a manifest list" in capsys.readouterr().err


def test_a_multi_platform_read_back_that_cannot_be_asked_is_red(monkeypatch, logins, _no_provenance, _recorded,
                                                                capsys):
    # arrange
    _fake(monkeypatch, verdict={("oras", "manifest", "fetch"): 1})

    # act
    rc = image.release(name="multi", tag="1.0")

    # assert
    assert rc == 1
    assert "could not be asked" in capsys.readouterr().err


def test_a_multi_platform_release_needs_every_platform_built_first(monkeypatch, logins, _no_provenance,
                                                                   _multi, capsys):
    # arrange
    fake = _fake(monkeypatch, verdict={("docker", "image", "inspect", "ghcr.io/owner/demo-multi:1.0-linux-arm64"): 1})

    # act
    rc = image.release(name="multi", tag="1.0")

    # assert
    assert rc == 1
    assert logins == [] and fake.argv_starting("docker", "buildx", "bake") == []
    err = capsys.readouterr().err
    assert "linux/arm64" in err and "`build image` WITHOUT `platform:`" in err


def test_a_failed_multi_platform_push_hands_back_its_rc_and_reads_nothing_back(monkeypatch, logins,
                                                                              _no_provenance, _recorded):
    # arrange
    fake = _fake(monkeypatch, verdict={("docker", "buildx", "bake"): 3})

    # act
    rc = image.release(name="multi", tag="1.0")

    # assert
    assert rc == 3
    assert fake.argv_starting("oras") == []


def test_a_multi_platform_release_puts_no_credential_on_any_argv(monkeypatch, logins, _no_provenance,
                                                                 _recorded):
    # arrange
    monkeypatch.setenv("GITHUB_TOKEN", "ghp_secret_value")
    fake = _fake(monkeypatch, outputs={("oras", "manifest", "fetch"): _INDEX_BOTH})

    # act
    image.release(name="multi", tag="1.0")

    # assert
    assert not any("ghp_secret_value" in " ".join(call) for call in fake.calls)


# --- smoke: every platform has started once -----------------------------------------------------------

def test_a_multi_platform_smoke_runs_every_declared_platform_under_its_own_platform(monkeypatch,
                                                                                   _no_provenance, _multi):
    # arrange
    fake = _fake(monkeypatch)

    # act
    rc = image.smoke("multi", tag="1.0", argv="--version", user=False)

    # assert
    assert rc == 0
    assert [without_lifecycle(each) for each in fake.argv_starting("docker", "run")] == [
        ["docker", "run", "--rm", "--platform", "linux/amd64", "ghcr.io/owner/demo-multi:1.0-linux-amd64",
         "--version"],
        ["docker", "run", "--rm", "--platform", "linux/arm64", "ghcr.io/owner/demo-multi:1.0-linux-arm64",
         "--version"]]


def test_a_smoke_pinned_to_one_platform_runs_only_that_one(monkeypatch, _no_provenance, _multi):
    # arrange
    fake = _fake(monkeypatch)

    # act
    rc = image.smoke("multi", tag="1.0", argv="--version", user=False, platform="linux/arm64")

    # assert
    assert rc == 0
    assert [without_lifecycle(call)[4] for call in fake.argv_starting("docker", "run")] == ["linux/arm64"]


def test_a_smoke_pinned_to_an_undeclared_platform_is_refused(monkeypatch, _no_provenance, _multi, capsys):
    # arrange
    fake = _fake(monkeypatch)

    # act
    rc = image.smoke("multi", tag="1.0", platform="linux/s390x")

    # assert
    assert rc == 1
    assert fake.argv_starting("docker", "run") == []
    assert "linux/amd64, linux/arm64" in capsys.readouterr().err


def test_a_smoke_pinned_to_a_platform_on_a_single_platform_image_is_refused(cli, _no_provenance, _product,
                                                                           _tagged, monkeypatch, capsys):
    # arrange
    monkeypatch.setattr(image, "present_locally", lambda ref: True)

    # act
    rc = image.smoke("app", platform="linux/arm64")

    # assert
    assert rc == 1
    assert cli.argv_starting("docker", "run") == []
    assert "platforms:" in capsys.readouterr().err


def test_a_multi_platform_smoke_reports_the_platform_that_failed(monkeypatch, _no_provenance, _multi,
                                                                 capsys):
    # arrange: arm64 exits 126, the shape of a missing emulator
    fake = _fake(monkeypatch, verdict={("docker", "run", "--rm", "--platform", "linux/arm64"): 126})

    # act
    rc = image.smoke("multi", tag="1.0", user=False)

    # assert: both ran - one platform's failure does not hide whether the other started
    assert rc == 126
    assert len(fake.argv_starting("docker", "run")) == 2
    assert "ghcr.io/owner/demo-multi:1.0-linux-arm64 exited 126" in capsys.readouterr().err


def test_a_multi_platform_smoke_refuses_a_platform_the_daemon_does_not_hold(monkeypatch, _no_provenance,
                                                                            _multi, capsys):
    # arrange
    fake = _fake(monkeypatch, verdict={("docker", "image", "inspect", "ghcr.io/owner/demo-multi:1.0-linux-arm64"): 1})

    # act
    rc = image.smoke("multi", tag="1.0", user=False)

    # assert
    assert rc == 1
    assert fake.argv_starting("docker", "run") == []
    assert "build image" in capsys.readouterr().err


# --- fix round 1: one platform on demand, the push held against the build, the builder race -------------

def test_a_build_pinned_to_one_platform_bakes_only_that_platform(monkeypatch, _no_provenance, _multi):
    """The everyday build: firn's CI and devcontainer pin `platform: linux/amd64`, so adopting `platforms:`
    does not turn every `build image` into an emulated arm64 native-image compile."""
    # arrange
    fake = _fake(monkeypatch)

    # act
    rc = image.build(name="multi", tag="1.0", platform="linux/amd64")

    # assert
    assert rc == 0
    assert fake.argv_starting("docker", "buildx", "bake")[0][-1:] == ["multi__linux_amd64"]
    assert fake.argv_starting("docker", "tag") == [["docker", "tag", "ghcr.io/owner/demo-multi:1.0-linux-amd64",
                                                    "ghcr.io/owner/demo-multi:1.0"]]
    inspected = [call[-1] for call in fake.argv_starting("docker", "image", "inspect") if len(call) == 4]
    assert "ghcr.io/owner/demo-multi:1.0-linux-arm64" not in inspected


def _baked(root):
    return json.loads((root / "build" / "docker" / "bake-multi.json").read_text(encoding="utf-8"))["target"]


def test_a_build_pinned_to_one_platform_bakes_every_target_including_contexts_for_that_platform_only(
        monkeypatch, _no_provenance, _multi):
    """si#355: the dependency used to be baked for each declared platform, so a cold amd64-only build
    needed an arm64 emulator for a stage nobody asked for."""
    # arrange
    _fake(monkeypatch)

    # act
    image.build(name="multi", tag="1.0", platform="linux/amd64")

    # assert
    targets = _baked(_multi)
    assert {key: body["platforms"] for key, body in targets.items()} == {
        "base": ["linux/amd64"], "multi": ["linux/amd64"], "multi__linux_amd64": ["linux/amd64"]}


def test_a_build_without_platform_still_bakes_every_declared_platform_for_every_target(
        monkeypatch, _no_provenance, _multi):
    # arrange
    _fake(monkeypatch)

    # act
    image.build(name="multi", tag="1.0")

    # assert
    both = ["linux/amd64", "linux/arm64"]
    targets = _baked(_multi)
    assert {key: body["platforms"] for key, body in targets.items()} == {
        "base": both, "multi": both, "multi__linux_amd64": ["linux/amd64"], "multi__linux_arm64": ["linux/arm64"]}


def test_the_host_log_line_says_the_platform_is_declared_when_it_is_only_not_the_one_built(
        monkeypatch, _no_provenance, _multi, capsys):
    # arrange
    _fake(monkeypatch)

    # act
    image.build(name="multi", tag="1.0", platform="linux/arm64")

    # assert
    out = capsys.readouterr()
    text = out.out + out.err
    assert "is not among the platforms built here (linux/arm64)" in text
    assert "not among the declared platforms" not in text


def test_a_build_pinned_to_a_platform_that_is_not_the_hosts_tags_nothing_plain(monkeypatch, _no_provenance,
                                                                             _multi):
    # arrange
    fake = _fake(monkeypatch)

    # act
    rc = image.build(name="multi", tag="1.0", platform="linux/arm64")

    # assert
    assert rc == 0
    assert fake.argv_starting("docker", "buildx", "bake")[0][-1:] == ["multi__linux_arm64"]
    assert fake.argv_starting("docker", "tag") == []


def test_a_build_pinned_to_an_undeclared_platform_is_refused_naming_the_declared_ones(monkeypatch,
                                                                                   _no_provenance, _multi,
                                                                                   capsys):
    # arrange
    fake = _fake(monkeypatch)

    # act
    rc = image.build(name="multi", tag="1.0", platform="linux/s390x")

    # assert
    assert rc == 1
    assert fake.argv_starting("docker", "buildx") == []
    assert "linux/amd64, linux/arm64" in capsys.readouterr().err


def test_a_build_pinned_to_a_platform_on_a_single_platform_image_is_refused(cli, _no_provenance, _product,
                                                                           capsys):
    # arrange / act
    rc = image.build(name="app", tag="1.0", platform="linux/arm64")

    # assert
    assert rc == 1
    assert cli.argv_starting("docker", "build") == []
    assert "declares no `platforms:`" in capsys.readouterr().err


def test_a_build_records_the_digest_bake_reported_for_each_platform(monkeypatch, _no_provenance, _multi):
    # arrange
    _fake(monkeypatch)

    # act
    image.build(name="multi", tag="1.0")

    # assert
    assert image.read_built("multi", "ghcr.io/owner/demo-multi:1.0") == _LOADED


# --- the archive a release promotes (si#789) --------------------------------------------------------------

def test_the_archive_target_is_baked_for_every_platform_only_when_asked_and_unnarrowed(tmp_path):
    # arrange
    data = _images(app=_body(platforms=["linux/amd64", "linux/arm64"]))
    cfg = image.declared(data, "app")
    dest = tmp_path / "build" / "image"

    # act
    full = image.bake_definition(cfg, "app", "ghcr.io/owner/demo-app:1", {}, tmp_path, archive=dest,
                                 staging=tmp_path / "build/docker")
    narrowed = image.bake_definition(cfg, "app", "ghcr.io/owner/demo-app:1", {}, tmp_path, "linux/amd64",
                                     archive=dest, staging=tmp_path / "build/docker")
    unasked = image.bake_definition(cfg, "app", "ghcr.io/owner/demo-app:1", {}, tmp_path,
                                 staging=tmp_path / "build/docker")

    # assert
    target = full["target"][image.archive_target("app")]
    assert (target["platforms"], target["tags"], target["output"]) == (
        ["linux/amd64", "linux/arm64"], ["ghcr.io/owner/demo-app:1"], [f"type=oci,dest={dest / 'app.oci.tar'}"])
    assert image.archive_target("app") not in narrowed["target"]
    assert image.archive_target("app") not in unasked["target"]


def test_a_full_build_bakes_the_archive_in_the_same_invocation_and_records_its_digests(monkeypatch,
                                                                                      _no_provenance, _multi):
    # arrange
    fake = _fake(monkeypatch)

    # act
    rc = image.build(name="multi", tag="1.0", archive="multi-oci")

    # assert
    assert rc == 0
    bakes = fake.argv_starting("docker", "buildx", "bake")
    assert len(bakes) == 1
    assert bakes[0][-3:] == ["multi__linux_amd64", "multi__linux_arm64", image.archive_target("multi")]
    record = json.loads((_multi / "build" / "image" / "multi.digests.json").read_text(encoding="utf-8"))
    assert record == {"index": _INDEX, "platforms": _LOADED}


def test_a_narrowed_build_writes_no_archive_and_no_record(monkeypatch, _no_provenance, _multi):
    # arrange
    fake = _fake(monkeypatch)

    # act
    rc = image.build(name="multi", tag="1.0", platform="linux/amd64", archive="multi-oci")

    # assert
    assert rc == 0
    assert image.archive_target("multi") not in fake.argv_starting("docker", "buildx", "bake")[0]
    assert not (_multi / "build" / "image" / "multi.digests.json").exists()


def test_a_build_pinned_to_the_one_platform_the_image_declares_writes_the_archive(monkeypatch, _no_provenance,
                                                                                   _multi):
    """si#1094: the pin narrows nothing, so the build is the release's build and archives it."""
    # arrange
    manifest = _multi / "demo.yaml"
    manifest.write_text(manifest.read_text(encoding="utf-8").replace(
        "    platforms: [linux/amd64, linux/arm64]\n    contexts: [base]", "    platforms: [linux/amd64]\n    contexts: [base]", 1),
        encoding="utf-8")
    fake = _fake(monkeypatch, loaded={"linux/amd64": "sha256:4e89"})

    # act
    rc = image.build(name="multi", tag="1.0", platform="linux/amd64", archive="multi-oci")

    # assert
    assert rc == 0
    assert image.archive_target("multi") in fake.argv_starting("docker", "buildx", "bake")[0]
    record = json.loads((_multi / "build" / "image" / "multi.digests.json").read_text(encoding="utf-8"))
    assert record == {"index": _INDEX, "platforms": {"linux/amd64": "sha256:4e89"}}


def test_an_archive_whose_index_digest_bake_did_not_report_is_a_failed_build(monkeypatch, _no_provenance,
                                                                             _multi, capsys):
    # arrange: a record from an earlier build must not pass for this one's
    stale = _multi / "build" / "image" / "multi.digests.json"
    stale.parent.mkdir(parents=True)
    stale.write_text(json.dumps({"index": "sha256:old", "platforms": _LOADED}), encoding="utf-8")
    _fake(monkeypatch, index="")

    # act
    rc = image.build(name="multi", tag="1.0", archive="multi-oci")

    # assert
    assert rc == 1
    assert not stale.exists()
    err = capsys.readouterr().err
    assert "no index digest" in err and image.archive_target("multi") in err


def test_an_archive_without_every_platforms_digest_is_a_failed_build(monkeypatch, _no_provenance, _multi,
                                                                     capsys):
    # arrange: bake reported the index but not arm64's manifest
    _fake(monkeypatch, loaded={"linux/amd64": "sha256:4e89"})

    # act
    rc = image.build(name="multi", tag="1.0", archive="multi-oci")

    # assert
    assert rc == 1
    assert not (_multi / "build" / "image" / "multi.digests.json").exists()


def test_an_archive_bound_to_an_image_without_platforms_is_refused_before_anything_is_built(cli, _no_provenance,
                                                                                          _multi, capsys):
    # arrange / act
    rc = image.build(name="app", tag="1.0", archive="multi-oci")

    # assert
    assert rc == 1
    assert cli.argv_starting("docker") == []
    assert "declares no `platforms:`" in capsys.readouterr().err


def test_an_archive_naming_no_declared_artifact_is_refused_naming_the_declared_ones(_no_provenance, _multi):
    # arrange / act / assert
    with pytest.raises(ValueError, match="no artifact 'nope' in demo.yaml's `artifacts:` section; declared are: .*multi-oci"):
        image.build(name="multi", tag="1.0", archive="nope")


# --- a release publishes the archive as built (si#789 task 5) ----------------------------------------------
#
# The archive is laid out the way buildx writes `type=oci` (measured 2026-11-27 on buildx v0.33.1 here and in the
# spike's runs): index.json names ONE descriptor, the image index, whose children are the platform manifests and
# buildx's `unknown/unknown` attestations. The digests below are real sha256s of the blobs, so the offline check
# hashes what it reads.

def _blob(layout: dict, document: dict) -> str:
    raw = json.dumps(document, sort_keys=True).encode()
    digest = "sha256:" + __import__("hashlib").sha256(raw).hexdigest()
    layout[f"blobs/sha256/{digest.split(':')[1]}"] = raw
    return digest


def _oci_archive(directory: Path, name: str = "multi", platforms=("linux/amd64", "linux/arm64"), *,
                 roots: int = 1, record: dict | None = None, tamper: bool = False, direct: bool = False,
                 platformed: bool = True) -> dict:
    """Write `<directory>/<name>.oci.tar` and, unless `record` is {}, its digests record. Returns what was
    written: the index digest and each platform's (manifest, config) digests.

    `direct` lays it out the way buildx writes a ONE-platform `type=oci` (si#1168, biz-cockpit's dry-run release,
    run 49133356713): index.json lists the platform manifest itself, `platform` set on the descriptor, with no
    nested index - so the record names that manifest as its index and as its one platform. `platformed=False`
    drops that `platform`, which leaves the archive saying nothing about which platform it holds."""
    import io
    import tarfile
    layout: dict[str, bytes] = {"oci-layout": b'{"imageLayoutVersion": "1.0.0"}'}
    children = {}
    entries = []
    for platform in platforms:
        os_, arch = platform.split("/")[:2]
        config = _blob(layout, {"architecture": arch, "os": os_, "config": {}})
        manifest = _blob(layout, {"schemaVersion": 2, "config": {"digest": config}, "layers": []})
        children[platform] = (manifest, config)
        entries.append({"mediaType": "application/vnd.oci.image.manifest.v1+json", "digest": manifest,
                        "platform": {"architecture": arch, "os": os_}})
    entries.append({"mediaType": "application/vnd.oci.image.manifest.v1+json", "digest": "sha256:7d37",
                    "platform": {"architecture": "unknown", "os": "unknown"}})
    if direct:
        (platform, (index, _)), = children.items()
        root = {**entries[0]} if platformed else {k: v for k, v in entries[0].items() if k != "platform"}
    else:
        index = _blob(layout, {"schemaVersion": 2, "mediaType": "application/vnd.oci.image.index.v1+json",
                               "manifests": entries})
        root = {"mediaType": "application/vnd.oci.image.index.v1+json", "digest": index}
    if tamper:
        layout[f"blobs/sha256/{index.split(':')[1]}"] += b" "
    layout["index.json"] = json.dumps({"schemaVersion": 2, "mediaType": "application/vnd.oci.image.index.v1+json",
                                       "manifests": [root] * roots}).encode()
    directory.mkdir(parents=True, exist_ok=True)
    with tarfile.open(directory / f"{name}.oci.tar", "w") as tar:
        for member, raw in layout.items():
            info = tarfile.TarInfo(member)
            info.size = len(raw)
            tar.addfile(info, io.BytesIO(raw))
    held = {"index": index, "platforms": {p: m for p, (m, _) in children.items()}} if record is None else record
    if held:
        (directory / f"{name}.digests.json").write_text(json.dumps(held), encoding="utf-8")
    return {"index": index, "children": children}


@pytest.fixture
def oras_logins(monkeypatch):
    """An oras login that succeeds, recorded."""
    seen: list = []
    monkeypatch.setattr(githubpackages, "login", lambda registry, **kw: seen.append(registry))
    return seen


def _descriptor(digest: str) -> str:
    return json.dumps({"mediaType": "application/vnd.oci.image.index.v1+json", "digest": digest, "size": 1})


def _from_archive(written, *, tested=None, dry_run=False, unbound=False):
    """`release` bound to the archive, run the way the guard runs it: `tested` defaults to evidence that ran
    exactly the archive's platform images under the release's tag; `unbound` runs it with no evidence bound."""
    if unbound:
        return image.release(name="multi", tag="1.0", archive="multi-oci", dry_run=dry_run)
    if tested is None:
        tested = [(f"ghcr.io/owner/demo-multi:1.0-{p.replace('/', '-')}", m)
                  for p, (m, _) in written["children"].items()]
    token = results_mod._tested.set(tuple(results_mod.Subject("multi-checked", ref, id_) for ref, id_ in tested))
    try:
        return image.release(name="multi", tag="1.0", archive="multi-oci", dry_run=dry_run)
    finally:
        results_mod._tested.reset(token)


def test_an_archive_release_pushes_the_recorded_index_with_oras_and_reads_it_back(cli, oras_logins, logins,
                                                                                _no_provenance, _multi):
    # arrange
    written = _oci_archive(_multi / "build" / "image")
    cli.outputs[("oras", "manifest", "fetch")] = _descriptor(written["index"])

    # act
    rc = _from_archive(written)

    # assert: the archive as it is, by its index digest; no daemon, no bake, no docker login
    assert rc == 0
    assert cli.argv_starting("oras", "cp") == [[
        "oras", "cp", "--to-distribution-spec", "v1.1-referrers-api", "--from-oci-layout",
        f"{_multi / 'build' / 'image' / 'multi.oci.tar'}@{written['index']}", "ghcr.io/owner/demo-multi:1.0"]]
    assert cli.argv_starting("oras", "manifest", "fetch") == [
        ["oras", "manifest", "fetch", "--descriptor", "ghcr.io/owner/demo-multi:1.0"]]
    assert cli.argv_starting("docker") == []
    assert oras_logins == ["ghcr.io/owner"] and logins == []


def test_an_archive_release_whose_package_is_linked_elsewhere_is_red(cli, oras_logins, _no_provenance, _multi,
                                                                    monkeypatch, capsys):
    # arrange: si#1127 on the archive path - pushed and read back, linked to another repository (a private package
    # naming none is not judged, test_image_package)
    written = _oci_archive(_multi / "build" / "image")
    cli.outputs[("oras", "manifest", "fetch")] = _descriptor(written["index"])
    asked = _package_linked_to(monkeypatch, "someone/else")

    # act
    rc = _from_archive(written)

    # assert
    assert rc == 1
    assert cli.argv_starting("oras", "cp") and asked == [("owner", "demo-multi")]
    assert "linked to someone/else, not owner/demo" in capsys.readouterr().err


def test_an_archive_without_its_record_is_refused_by_name(cli, oras_logins, _no_provenance, _multi, capsys):
    # arrange: a build that failed after the bake leaves the tar and no record
    written = _oci_archive(_multi / "build" / "image", record={})

    # act
    rc = _from_archive(written)

    # assert
    assert rc == 1
    assert cli.argv_starting("oras") == [] and oras_logins == []
    err = capsys.readouterr().err
    assert "multi.digests.json" in err and "never pushed unrecorded" in err


def test_a_record_without_its_archive_is_refused_by_name(cli, oras_logins, _no_provenance, _multi, capsys):
    # arrange
    written = _oci_archive(_multi / "build" / "image")
    (_multi / "build" / "image" / "multi.oci.tar").unlink()

    # act
    rc = _from_archive(written)

    # assert
    assert rc == 1
    assert cli.argv_starting("oras") == []
    assert "multi.oci.tar" in capsys.readouterr().err


@pytest.mark.parametrize("change, said", [
    ("index", "the archive's index.json names {got}, the record {want}"),
    ("platforms", "linux/arm64: the archive holds"),
    ("roots", "names 2 manifests"),
    ("tamper", "does not hash to it"),
    ("shape", "is not a record of an index and its platforms"),
], ids=["index", "platforms", "roots", "tamper", "shape"])
def test_an_archive_that_is_not_what_its_record_says_pushes_nothing(cli, oras_logins, _no_provenance, _multi,
                                                                   capsys, change, said):
    # arrange
    where = _multi / "build" / "image"
    written = _oci_archive(where, roots=2 if change == "roots" else 1, tamper=change == "tamper")
    record = json.loads((where / "multi.digests.json").read_text(encoding="utf-8"))
    if change == "index":
        record["index"] = "sha256:other"
    if change == "platforms":
        record["platforms"]["linux/arm64"] = "sha256:other"
    if change == "shape":
        record = {"index": written["index"]}
    (where / "multi.digests.json").write_text(json.dumps(record), encoding="utf-8")

    # act
    rc = _from_archive(written)

    # assert
    assert rc == 1
    assert cli.argv_starting("oras") == [] and oras_logins == []
    assert said.format(got=written["index"], want="sha256:other") in capsys.readouterr().err


@pytest.mark.parametrize("store", ["containerd", "classic"])
def test_evidence_about_the_archives_images_publishes_under_either_daemon_store(cli, oras_logins, _no_provenance,
                                                                               _multi, store):
    """The daemon id a run records is the manifest digest on the containerd image store (measured 2026-11-27 on
    this host) and the config digest on the classic store (docker's documented `Id`; not measured here)."""
    # arrange
    written = _oci_archive(_multi / "build" / "image")
    cli.outputs[("oras", "manifest", "fetch")] = _descriptor(written["index"])
    at = 0 if store == "containerd" else 1
    tested = [(f"ghcr.io/owner/demo-multi:1.0-{p.replace('/', '-')}", digests[at])
              for p, digests in written["children"].items()]

    # act
    rc = _from_archive(written, tested=tested)

    # assert
    assert rc == 0


@pytest.mark.parametrize("tested, said", [
    ([("ghcr.io/owner/demo-multi:1.0-linux-amd64", "sha256:aa")], "demo-multi:1.0-linux-arm64 was never tested"),
    ([("ghcr.io/owner/demo-multi:0.9-linux-amd64", "x"), ("ghcr.io/owner/demo-multi:0.9-linux-arm64", "y")],
     "demo-multi:1.0-linux-amd64 was never tested"),
], ids=["a-platform-untested", "another-tag"])
def test_evidence_that_did_not_run_the_archives_images_publishes_nothing(cli, oras_logins, _no_provenance, _multi,
                                                                        capsys, tested, said):
    # arrange
    written = _oci_archive(_multi / "build" / "image")

    # act
    rc = _from_archive(written, tested=tested)

    # assert
    assert rc == 1
    assert cli.argv_starting("oras") == []
    assert said in capsys.readouterr().err


def test_evidence_about_other_bytes_under_the_same_tag_publishes_nothing(cli, oras_logins, _no_provenance, _multi,
                                                                         capsys):
    # arrange: a narrowed rebuild after the full one - the test ran new amd64 bytes the archive does not hold
    written = _oci_archive(_multi / "build" / "image")
    tested = [("ghcr.io/owner/demo-multi:1.0-linux-amd64", "sha256:new"),
              ("ghcr.io/owner/demo-multi:1.0-linux-arm64", written["children"]["linux/arm64"][0])]

    # act
    rc = _from_archive(written, tested=tested)

    # assert
    assert rc == 1
    assert cli.argv_starting("oras") == []
    err = capsys.readouterr().err
    manifest, config = written["children"]["linux/amd64"]
    assert (f"linux-amd64 changed after it was tested: the evidence ran sha256:new, and it is "
            f"{' or '.join(sorted((manifest, config)))} now") in err
    assert "linux-arm64" not in err


# si#938: the one tested-bytes rule (`results.untested`), its three measured rows, from the archive. A and B
# published before, as on the daemon path.
@pytest.mark.parametrize("row", ["A", "B", "C"],
                         ids=["A-no-evidence", "B-stale-beside-current", "C-current-bytes-under-another-reference"])
def test_an_archive_release_applies_the_one_tested_bytes_rule(cli, oras_logins, _no_provenance, _multi, capsys,
                                                               row):
    # arrange
    written = _oci_archive(_multi / "build" / "image")
    current = {p: m for p, (m, _) in written["children"].items()}
    amd64, arm64 = "ghcr.io/owner/demo-multi:1.0-linux-amd64", "ghcr.io/owner/demo-multi:1.0-linux-arm64"
    tested = {"A": None,
              "B": [(amd64, "sha256:old"), (amd64, current["linux/amd64"]), (arm64, current["linux/arm64"])],
              "C": [("ghcr.io/owner/demo-multi:0.9-linux-amd64", current["linux/amd64"]),
                    (arm64, current["linux/arm64"])]}[row]
    said = {"A": "no evidence bound: nothing says what this release publishes was tested",
            "B": f"{amd64} changed after it was tested: the evidence ran sha256:old",
            "C": f"{amd64} was never tested: the evidence ran ghcr.io/owner/demo-multi:0.9-linux-amd64"}[row]

    # act
    rc = _from_archive(written, tested=tested, unbound=row == "A")

    # assert
    assert rc == 1
    assert cli.argv_starting("oras") == [] and oras_logins == []
    assert said in capsys.readouterr().err


def test_a_dry_run_from_the_archive_checks_it_and_pushes_nothing(cli, oras_logins, _no_provenance, _multi, capsys):
    # arrange
    written = _oci_archive(_multi / "build" / "image")

    # act
    rc = _from_archive(written, dry_run=True)

    # assert
    assert rc == 0
    assert cli.calls == [] and oras_logins == []
    assert "nothing was pushed" in capsys.readouterr().out


def test_a_dry_run_from_the_archive_provisions_oras_so_the_rehearsal_proves_it(cli, oras_logins, _no_provenance,
                                                                               _multi, monkeypatch, capsys):
    """The real run pushes with oras; a rehearsal that never asked for it would pass on a runner where the
    real run then cannot push. So the dry run provisions it too (no login, no push) and is red without it."""
    # arrange
    written = _oci_archive(_multi / "build" / "image")
    asked: list = []

    def no_oras():
        asked.append(True)
        raise githubpackages.PackageError("no oras")

    monkeypatch.setattr(githubpackages, "require_oras", no_oras)

    # act
    rc = _from_archive(written, dry_run=True)

    # assert
    assert rc == 1 and asked == [True]
    assert cli.calls == [] and oras_logins == []
    assert "no oras" in capsys.readouterr().err


def test_a_dry_run_from_the_archive_still_refuses_a_broken_one(cli, oras_logins, _no_provenance, _multi):
    # arrange
    written = _oci_archive(_multi / "build" / "image", tamper=True)

    # act / assert
    assert _from_archive(written, dry_run=True) == 1


@pytest.fixture
def _amd64_only(_multi):
    """`multi` declaring the one platform biz-cockpit's images declare (si#1168)."""
    manifest = _multi / "demo.yaml"
    manifest.write_text(manifest.read_text(encoding="utf-8").replace(
        "    platforms: [linux/amd64, linux/arm64]\n    contexts: [base]",
        "    platforms: [linux/amd64]\n    contexts: [base]", 1), encoding="utf-8")
    return _multi


def test_a_one_platform_archive_that_lists_its_manifest_directly_publishes_that_manifest(cli, oras_logins,
                                                                                        _no_provenance,
                                                                                        _amd64_only):
    """si#1168: buildx writes no nested index for one platform; the record's index IS the platform manifest."""
    # arrange
    written = _oci_archive(_amd64_only / "build" / "image", platforms=("linux/amd64",), direct=True)
    manifest, _ = written["children"]["linux/amd64"]
    assert written["index"] == manifest
    cli.outputs[("oras", "manifest", "fetch")] = _descriptor(manifest)

    # act
    rc = _from_archive(written)

    # assert: pushed from the tar by that manifest's digest, and read back as it
    assert rc == 0
    assert cli.argv_starting("oras", "cp") == [[
        "oras", "cp", "--to-distribution-spec", "v1.1-referrers-api", "--from-oci-layout",
        f"{_amd64_only / 'build' / 'image' / 'multi.oci.tar'}@{manifest}", "ghcr.io/owner/demo-multi:1.0"]]


def test_a_dry_run_from_a_one_platform_archive_that_lists_its_manifest_directly_passes(cli, oras_logins,
                                                                                      _no_provenance,
                                                                                      _amd64_only, capsys):
    # arrange: biz-cockpit's layout and its run's form
    written = _oci_archive(_amd64_only / "build" / "image", platforms=("linux/amd64",), direct=True)

    # act
    rc = _from_archive(written, dry_run=True)

    # assert
    assert rc == 0
    assert cli.calls == [] and oras_logins == []
    assert "nothing was pushed" in capsys.readouterr().out


@pytest.mark.parametrize("change, said", [
    ("unplatformed", "linux/amd64: the archive holds nothing, the record {manifest}"),
    ("platform", "linux/amd64: the archive holds {manifest}, the record sha256:other"),
    ("tamper", "does not hash to it"),
    ("roots", "names 2 manifests"),
], ids=["no-platform-on-the-descriptor", "another-manifest-recorded", "tamper", "roots"])
def test_a_one_platform_archive_that_does_not_hold_what_its_record_names_pushes_nothing(
        cli, oras_logins, _no_provenance, _amd64_only, capsys, change, said):
    """Absent stays absent (si#1168): accepting a directly listed manifest must not make one pass that does
    not say it is the recorded platform's."""
    # arrange
    where = _amd64_only / "build" / "image"
    written = _oci_archive(where, platforms=("linux/amd64",), direct=True, platformed=change != "unplatformed",
                           tamper=change == "tamper", roots=2 if change == "roots" else 1)
    manifest, _ = written["children"]["linux/amd64"]
    if change == "platform":
        record = json.loads((where / "multi.digests.json").read_text(encoding="utf-8"))
        record["platforms"]["linux/amd64"] = "sha256:other"
        (where / "multi.digests.json").write_text(json.dumps(record), encoding="utf-8")

    # act
    rc = _from_archive(written, dry_run=True)

    # assert
    assert rc == 1
    assert cli.argv_starting("oras") == [] and oras_logins == []
    assert said.format(manifest=manifest) in capsys.readouterr().err


def test_a_registry_that_names_another_index_after_the_push_is_red(cli, oras_logins, _no_provenance, _multi,
                                                                   capsys):
    # arrange
    written = _oci_archive(_multi / "build" / "image")
    cli.outputs[("oras", "manifest", "fetch")] = _descriptor("sha256:else")

    # act
    rc = _from_archive(written)

    # assert
    assert rc == 1
    assert f"the registry names sha256:else, and the archive holds {written['index']}" in \
        capsys.readouterr().err


def test_a_failed_archive_push_hands_back_its_rc_and_reads_nothing_back(cli, oras_logins, _no_provenance, _multi):
    # arrange
    written = _oci_archive(_multi / "build" / "image")
    cli.verdict[("oras", "cp")] = 3

    # act
    rc = _from_archive(written)

    # assert
    assert rc == 3
    assert cli.argv_starting("oras", "manifest") == []


# --- si#1306: ghcr.io takes a manifest and answers `not found` for it a moment later --------------------------
#
# The fake below is what v0.75.1's release measured (run 51143918484): a copy says `Exists` for every manifest an
# earlier one pushed, pushes the next one, and fails on exactly that one; the next copy finds it there.

#: Two platform manifests, their two attestations and the index, in the order oras pushes them.
_MANIFESTS = tuple(f"sha256:{letter * 64}" for letter in "abcde")


def _lagging_oras(tmp_path: Path, monkeypatch, index: str, *, hit=(), stuck=(), says: str = "") -> tuple[Path, list]:
    """A real `oras` on PATH, run through the real `run_stream`. `hit` are answered `not found` once, by the copy
    that pushes them; `stuck` by every copy; `says` replaces all of it with one error. Returns the file with one
    line per copy, and the pauses taken."""
    tools, there, copies = tmp_path / "tools", tmp_path / "there", tmp_path / "copies"
    tools.mkdir()
    there.touch()
    copies.touch()
    (tools / "oras").write_text(f"""#!/bin/sh
if [ "$1" = manifest ]; then echo '{_descriptor(index)}'; exit 0; fi
echo "$*" >> '{copies}'
if [ -n '{says}' ]; then echo '{says}' >&2; exit 1; fi
for d in {" ".join(_MANIFESTS)}; do
  if grep -q "$d" '{there}'; then echo "Exists  $d"; continue; fi
  echo "Copying $d"
  case " {" ".join(stuck)} " in *" $d "*) echo "Error response from registry: $d: not found" >&2; exit 1;; esac
  echo "$d" >> '{there}'
  case " {" ".join(hit)} " in *" $d "*) echo "Error response from registry: $d: not found" >&2; exit 1;; esac
done
""", encoding="utf-8")
    (tools / "oras").chmod(0o755)
    monkeypatch.setenv("PATH", f"{tools}{os.pathsep}{os.environ['PATH']}")
    pauses: list = []
    monkeypatch.setattr(image, "sleep", pauses.append)
    return copies, pauses


def test_an_archive_push_copies_again_when_ghcr_does_not_find_what_it_was_just_sent(tmp_path, monkeypatch, capsys,
                                                                                   oras_logins, _no_provenance, _multi):
    # arrange: every manifest is hit once, the worst the registry can do to a copy that keeps getting further
    written = _oci_archive(_multi / "build" / "image")
    copies, pauses = _lagging_oras(tmp_path, monkeypatch, written["index"], hit=_MANIFESTS)

    # act
    rc = _from_archive(written)

    # assert: a new digest is progress, so each starts at the first pause again
    out = capsys.readouterr().out
    assert rc == 0
    assert len(copies.read_text(encoding="utf-8").splitlines()) == len(_MANIFESTS) + 1
    assert pauses == [image._SETTLE_PAUSES[0]] * len(_MANIFESTS)
    for attempt, digest in enumerate(_MANIFESTS, start=1):
        assert out.count(f"attempt {attempt}: the registry answered `not found` for {digest}") == 1
    assert f"Exists  {_MANIFESTS[0]}" in out        # what oras says is still shown


def test_a_digest_that_stays_not_found_is_red_and_says_how_often_it_was_tried(tmp_path, monkeypatch, capsys,
                                                                              oras_logins, _no_provenance, _multi):
    # arrange: one manifest settles, the next never does
    written = _oci_archive(_multi / "build" / "image")
    copies, pauses = _lagging_oras(tmp_path, monkeypatch, written["index"], hit=_MANIFESTS[:1], stuck=_MANIFESTS[1:2])

    # act
    rc = _from_archive(written)

    # assert
    err = capsys.readouterr().err
    tries = len(image._SETTLE_PAUSES) + 1
    assert rc == 1
    assert len(copies.read_text(encoding="utf-8").splitlines()) == tries + 1
    assert pauses == [image._SETTLE_PAUSES[0], *image._SETTLE_PAUSES]
    assert f"{_MANIFESTS[1]} was `not found` {tries} times in {tries + 1} attempts" in err
    assert "gh auth refresh" not in err


def test_the_copies_end_even_when_every_answer_names_another_digest(monkeypatch):
    # arrange: no archive does this; the bound is what says so
    pauses: list = []
    monkeypatch.setattr(image, "sleep", pauses.append)
    asked: list = []

    def another(argv, on_line, **kwargs):
        asked.append(argv)
        on_line(f"Error response from registry: sha256:{len(asked):064x}: not found")
        return 1
    monkeypatch.setattr(image, "run_stream", another)

    # act
    rc, _ = image._copy_archive(["oras", "cp"], "ghcr.io/owner/demo:1", 3, 0)

    # assert
    assert rc == 1
    assert len(asked) == 3 * len(image._SETTLE_PAUSES) + 1
    assert len(pauses) == len(asked) - 1        # none after the last copy


@pytest.mark.parametrize("says", [
    # The first two and the last vary the line ghcr.io gave; the timeout is the measured connection error with another cause. The
    # rest is oras 1.3.4, measured against a registry:2 behind a proxy that refused the manifest.
    "Error response from registry: denied: permission_denied: write_package",
    "Error response from registry: ghcr.io/owner/demo-multi: not found",
    'Error from destination registry for "ghcr.io/owner/demo-multi:1.0": denied: denied',
    'Error from destination registry for "ghcr.io/owner/demo-multi:1.0": name unknown: repository name not known to '
    "registry",
    f'Error from source oci-layout for "multi.oci.tar@{_MANIFESTS[4]}": not found',
    f'Error from source oci-layout for "multi.oci.tar@{_MANIFESTS[4]}": {_MANIFESTS[0]}: '
    "application/vnd.oci.image.manifest.v1+json: not found",
    'Error from destination registry for "ghcr.io/owner/demo-multi:1.0": Head "https://ghcr.io/v2/": dial tcp: '
    "i/o timeout",
    f"Error response from registry: {_MANIFESTS[0]}: not found\nError: a second one",
])
def test_no_other_failed_copy_is_repeated(tmp_path, monkeypatch, capsys, oras_logins, _no_provenance, _multi, says):
    # arrange
    written = _oci_archive(_multi / "build" / "image")
    copies, pauses = _lagging_oras(tmp_path, monkeypatch, written["index"], says=says)

    # act
    rc = _from_archive(written)

    # assert: red at once, with the advice a refused push needs
    assert rc == 1
    assert len(copies.read_text(encoding="utf-8").splitlines()) == 1 and pauses == []
    assert "gh auth refresh" in capsys.readouterr().err


def test_an_archive_bound_to_an_image_without_platforms_publishes_nothing(cli, oras_logins, _no_provenance, _multi,
                                                                          capsys):
    # arrange / act
    rc = image.release(name="app", tag="1.0", archive="multi-oci")

    # assert
    assert rc == 1
    assert cli.calls == []
    assert "declares no `platforms:`" in capsys.readouterr().err


def test_a_dry_run_from_the_daemon_checks_and_pushes_nothing(cli, logins, capsys):
    # arrange / act
    rc = image.release(name="app", tag="1.0", dry_run=True)

    # assert
    assert rc == 0
    assert cli.argv_starting("docker", "push") == [] and logins == []
    assert "nothing was pushed" in capsys.readouterr().out


def test_a_one_platform_build_replaces_its_own_entry_and_keeps_the_others(monkeypatch, _no_provenance,
                                                                         _recorded):
    # arrange
    _fake(monkeypatch, loaded={"linux/amd64": "sha256:new0", "linux/arm64": "sha256:f674"})

    # act
    image.build(name="multi", tag="1.0", platform="linux/amd64")

    # assert
    assert image.read_built("multi", "ghcr.io/owner/demo-multi:1.0") == {"linux/amd64": "sha256:new0",
                                                                         "linux/arm64": "sha256:f674"}


def test_a_record_about_another_reference_is_no_record(_recorded):
    # arrange / act
    found = image.read_built("multi", "ghcr.io/owner/demo-multi:2.0")

    # assert
    assert found == {}


def test_bakes_metadata_is_read_per_platform_target():
    # arrange
    text = json.dumps({"multi__linux_amd64": {"containerimage.digest": "sha256:aa"},
                       "multi__linux_arm64": {"buildx.build.ref": "x"}})

    # act
    digests = image.built_digests(text, "multi", ["linux/amd64", "linux/arm64"])

    # assert
    assert digests == {"linux/amd64": "sha256:aa"}


def test_a_release_with_no_record_of_the_build_is_refused_before_anything_is_pushed(monkeypatch, logins,
                                                                                   _no_provenance, _multi,
                                                                                   capsys):
    # arrange: the images are in the daemon, but nothing says what the build produced
    fake = _fake(monkeypatch, outputs={("oras", "manifest", "fetch"): _INDEX_BOTH})

    # act
    rc = image.release(name="multi", tag="1.0")

    # assert
    assert rc == 1
    assert fake.argv_starting("docker", "buildx", "bake") == []
    assert "`build image` WITHOUT `platform:`" in capsys.readouterr().err


def test_a_push_that_published_other_images_than_the_build_loaded_is_red_and_names_them(monkeypatch, logins,
                                                                                     _no_provenance,
                                                                                     _recorded, capsys):
    """The cold-cache case: the push rebuilt arm64, so the registry serves an image `test:image` never ran."""
    # arrange
    rebuilt = _INDEX_BOTH.replace("sha256:f674", "sha256:cold")
    _fake(monkeypatch, outputs={("oras", "manifest", "fetch"): rebuilt})

    # act
    rc = image.release(name="multi", tag="1.0")

    # assert
    assert rc == 1
    err = capsys.readouterr().err
    assert "linux/arm64: the registry holds sha256:cold, the build loaded sha256:f674" in err
    assert "linux/amd64:" not in err


@pytest.mark.parametrize("published,built,expected", [
    ({"linux/amd64": "sha256:a", "linux/arm64": "sha256:b"}, {"linux/amd64": "sha256:a", "linux/arm64": "sha256:b"}, 0),
    ({"linux/amd64": "sha256:a", "linux/arm64/v8": "sha256:b"}, {"linux/amd64": "sha256:a", "linux/arm64": "sha256:b"}, 0),
    ({"linux/amd64": "sha256:a", "linux/arm64": "sha256:x"}, {"linux/amd64": "sha256:a", "linux/arm64": "sha256:b"}, 1),
    ({"linux/amd64": "sha256:a"}, {"linux/amd64": "sha256:a", "linux/arm64": "sha256:b"}, 1),
])
def test_published_digests_are_held_against_the_built_ones_per_platform(published, built, expected):
    # arrange / act
    lines = image.digest_mismatches(("linux/amd64", "linux/arm64"), published, built)

    # assert
    assert len(lines) == expected


def test_a_builder_created_meanwhile_by_another_run_is_used_rather_than_failing(monkeypatch, _no_provenance,
                                                                              _multi):
    """Two jobs on one daemon both find no builder; the one whose `create` loses sees it exist afterwards."""
    # arrange: the first inspect finds nothing, the create loses the race, the second inspect finds it
    fake = _fake(monkeypatch, verdict={("docker", "buildx", "create"): 1})
    answers = iter([1, 0])
    plain = fake.run

    def run(argv, **kwargs):
        if tuple(argv[:3]) == ("docker", "buildx", "inspect"):
            fake.calls.append(list(argv))
            return Result(rc=next(answers), out="", err="")
        return plain(argv, **kwargs)
    monkeypatch.setattr(image, "run", run)

    # act
    rc = image.build(name="multi", tag="1.0")

    # assert
    assert rc == 0
    assert len(fake.argv_starting("docker", "buildx", "inspect")) == 2
    assert fake.argv_starting("docker", "buildx", "bake")


# --- an image is an `artifacts:` entry of `kind: image` (si#344 B2) -----------------------------------

def test_an_entry_of_another_kind_is_not_an_image(tmp_path):
    # arrange
    data = {"artifacts": {"site": {"kind": "directory", "path": "build/site"}}}

    # act
    with pytest.raises(ValueError) as caught:
        image.declared(data, "site")

    # assert
    assert str(caught.value) == (
        "manifest: 'artifacts.site' is of kind 'directory', and this command reads a 'image' or a kind that "
        "refines it - name an entry of that kind, or change the entry's `kind:`")


def test_a_missing_image_lists_only_the_images():
    # arrange
    data = {"artifacts": {"site": {"kind": "directory"}, **_images(app=_body())["artifacts"]}}

    # act
    with pytest.raises(ValueError) as caught:
        image.declared(data, "nope")

    # assert
    assert str(caught.value) == "manifest: no image 'nope' in the 'artifacts:' section; declared are: app"


def test_a_local_image_declares_nothing_a_build_needs_and_says_which_key_first():
    # arrange: netctl's shape - a reference no kernel task builds
    data = _images(web={"local": "netctl:local"})

    # act
    with pytest.raises(ValueError) as caught:
        image.declared(data, "web")

    # assert
    assert str(caught.value) == ("manifest: 'artifacts.web' declares no `dockerfile:`, which build:image needs - "
                                 "it reads dockerfile, context")


def test_a_number_tag_builds_under_its_string(tmp_path):
    # arrange: decision A - `tag: 25` loads and is the tag (image._str refused it before si#344 B2)
    data = _images(app={**_body(), "tag": 25})

    # act
    cfg = image.declared(data, "app")

    # assert
    assert cfg.tag == "25"


def test_a_release_logs_in_and_publishes_inside_a_docker_config_that_ends_with_it(cli, monkeypatch, tmp_path):
    # arrange: si#443 - the job's token in the runner's own config expires and denies later public pulls
    monkeypatch.setenv("DOCKER_CONFIG", str(tmp_path / "operator"))
    seen: list = []
    monkeypatch.setattr(githubpackages, "docker_login",
                        lambda registry, **kw: seen.append(("login", os.environ["DOCKER_CONFIG"])))
    asked = image.published
    monkeypatch.setattr(image, "published",
                        lambda ref: seen.append(("verify", os.environ["DOCKER_CONFIG"])) or asked(ref))

    # act
    rc = image.release(name="app", tag="1.0")

    # assert: login and read-back shared one scope, and it was not the operator's config
    assert rc == 0
    assert [what for what, _ in seen] == ["login", "verify"]
    assert seen[0][1] == seen[1][1] != str(tmp_path / "operator")
    assert os.environ["DOCKER_CONFIG"] == str(tmp_path / "operator")


def test_a_platform_probe_past_its_limit_is_no_verdict_and_its_container_is_removed(monkeypatch, removals):
    # arrange: si#653 - `run` returns the timeout, so it no longer unwinds through stopped_on_interrupt
    monkeypatch.setattr(image, "run", lambda argv, **kw: Result(-9, "", "", timed_out=True))

    # act
    verdict = image.host_runs("linux/s390x")

    # assert
    assert verdict == (None, f"no answer within {image.PROBE_TIMEOUT} s")
    assert len(removals) == 1


# --- si#964: the build context leaves out what the manifest says is output ------------------------------

_SUITES = """
suites:
  reports: tests/reports
  runs:
    - { name: unit, level: unit, type: functional, command: unit-tests, results: clear, results_from: tests/allure-results }
  report: { merge: [tests/allure-results, services/worker/coverage] }
"""


def _staged_ignore(product, name, dockerfile="Dockerfile"):
    return (product / "build" / "docker" / name / f"{dockerfile}.dockerignore").read_text(encoding="utf-8")


def _rules(text):
    return [line for line in text.splitlines() if line and not line.startswith("#")]


def test_the_build_reads_a_verbatim_copy_of_the_dockerfile_under_the_output_root(cli, _no_provenance, _product):
    # arrange
    (_product / "Dockerfile").write_text("# syntax=docker/dockerfile:1\nFROM busybox:1.36\nCOPY . /src\n",
                                         encoding="utf-8")

    # act
    rc = image.build(name="app", tag="1")

    # assert: the copy keeps the source's basename, so docker's messages name the file they always named
    copy = _product / "build" / "docker" / "app" / "Dockerfile"
    assert rc == 0
    assert copy.read_bytes() == (_product / "Dockerfile").read_bytes()
    argv = cli.argv_starting("docker", "build")[0]
    assert argv[argv.index("--file") + 1] == str(copy)


def test_the_declared_test_outputs_and_the_unbuilt_kinds_are_left_out_of_the_context(cli, _no_provenance,
                                                                                    _product):
    # arrange
    (_product / "demo.yaml").write_text(_MANIFEST + _SUITES, encoding="utf-8")

    # act
    rc = image.build(name="app", tag="1")

    # assert
    assert rc == 0
    assert _rules(_staged_ignore(_product, "app")) == [
        "tests/reports", "tests/reports/allure-results-filtered", "tests/allure-results",
        "services/worker/coverage", "build/logs", "build/reports", "build/site", "build/docker"]


def test_an_artefact_kind_under_the_output_root_stays_in_the_context(cli, _no_provenance, _product):
    """A Dockerfile may COPY a built artefact - netctl's does - so only what a run writes is derived."""
    # arrange / act
    image.build(name="app", tag="1")

    # assert
    rules = _rules(_staged_ignore(_product, "app"))
    assert rules == ["build/logs", "build/reports", "build/site", "build/docker"]


def test_the_exclusions_are_rebased_onto_the_context_and_what_lies_outside_it_is_dropped(cli, _no_provenance,
                                                                                         _product):
    # arrange: `worker` builds from services/worker; one merged dir lies inside it, everything else outside
    (_product / "demo.yaml").write_text(_MANIFEST + _SUITES, encoding="utf-8")

    # act
    rc = image.build(name="worker")

    # assert
    assert rc == 0
    assert _rules(_staged_ignore(_product, "worker", "worker.Dockerfile")) == ["coverage"]


def test_a_declared_path_is_escaped_so_dockerignore_reads_it_as_one_literal_path(tmp_path):
    """`.dockerignore` lines are patterns: unescaped, `tests/st*r` also drops `tests/stXr`, `a[1]` drops `a1`
    and not itself, and a leading `!` or `#` turns the line into a re-include or a comment. A backslash makes
    each character literal (measured against BuildKit, docker 29.10.1)."""
    # arrange
    declared = ["st*r", "q?x", "a[1]", "#hash", "!bang", "back\\slash", "tests/!mid#dle"]

    # act
    lines = image.ignore_lines(tmp_path, [tmp_path / path for path in declared])

    # assert
    assert lines == ["st\\*r", "q\\?x", "a\\[1\\]", "\\#hash", "\\!bang", "back\\\\slash", "tests/\\!mid\\#dle"]


def test_the_contexts_own_dockerignore_follows_verbatim_so_a_reinclude_still_holds(cli, _no_provenance, _product):
    # arrange
    (_product / "demo.yaml").write_text(_MANIFEST + _SUITES, encoding="utf-8")
    (_product / ".dockerignore").write_text("node_modules\n!tests/allure-results/keep.json", encoding="utf-8")

    # act
    image.build(name="app", tag="1")

    # assert: the derived lines first, the product's after them - BuildKit's last match wins
    rules = _rules(_staged_ignore(_product, "app"))
    assert rules[-2:] == ["node_modules", "!tests/allure-results/keep.json"]
    assert rules.index("tests/allure-results") < rules.index("!tests/allure-results/keep.json")


def test_a_dockerfile_specific_ignore_file_is_the_one_carried_over(cli, _no_provenance, _product):
    """BuildKit reads `<Dockerfile>.dockerignore` INSTEAD of the context's, so the copy carries that one."""
    # arrange
    (_product / ".dockerignore").write_text("from-the-context\n", encoding="utf-8")
    (_product / "Dockerfile.dockerignore").write_text("from-beside-the-dockerfile\n", encoding="utf-8")

    # act
    image.build(name="app", tag="1")

    # assert
    rules = _rules(_staged_ignore(_product, "app"))
    assert "from-beside-the-dockerfile" in rules and "from-the-context" not in rules


def test_a_copy_that_cannot_be_written_is_red_and_docker_is_never_started(cli, _no_provenance, _product,
                                                                          monkeypatch, capsys):
    # arrange
    def _refuse(*_args, **_kwargs):
        raise PermissionError("Permission denied")
    monkeypatch.setattr(image.shutil, "copyfile", _refuse)

    # act
    rc = image.build(name="app", tag="1")

    # assert
    assert rc == 1
    assert cli.argv_starting("docker", "build") == []
    assert "could not be written, so nothing was built: Permission denied" in capsys.readouterr().err


def test_every_bake_target_reads_its_own_staged_copy(monkeypatch, _no_provenance, _multi):
    # arrange
    _fake(monkeypatch)

    # act
    rc = image.build(name="multi", tag="1.0")

    # assert: the dependency too, so its context is filtered the same way
    bake = json.loads((_multi / "build" / "docker" / "bake-multi.json").read_text(encoding="utf-8"))
    assert rc == 0
    assert {name: target["dockerfile"] for name, target in bake["target"].items()} == {
        "base": str(_multi / "build/docker/base/base.Dockerfile"),
        **{name: str(_multi / "build/docker/multi/Dockerfile")
           for name in ("multi", "multi__linux_amd64", "multi__linux_arm64")}}
    assert (_multi / "build/docker/base/base.Dockerfile.dockerignore").is_file()


# --- si#994: `also:`, further tags of the same bytes ----------------------------------------------------
# Marco 2026-12-08, sub-choice (ii): agile-cockpit's `latest` beside `sha-<7>` is one build, one test and one
# evidence check; the alias is set in the registry on the digest the primary reference was read back with.

def test_an_alias_is_set_on_the_digest_the_daemon_push_read_back(cli, logins):
    # arrange
    cli.outputs[("oras", "manifest", "fetch")] = _descriptor("sha256:dd")

    # act
    rc = image.release(name="app", tag="sha-abc1234", also=["latest"])

    # assert: tagged by digest, not by the moving tag, after the push, and read back
    assert rc == 0
    assert cli.argv_starting("oras", "tag") == [["oras", "tag", "ghcr.io/owner/demo-app@sha256:dd", "latest"]]
    fetched = [call[-1] for call in cli.argv_starting("oras", "manifest", "fetch")]
    assert fetched[-1] == "ghcr.io/owner/demo-app:latest"
    assert cli.calls.index(cli.argv_starting("docker", "push")[0]) < cli.calls.index(cli.argv_starting("oras", "tag")[0])


def test_an_archive_release_sets_its_alias_on_the_index_it_pushed(cli, oras_logins, logins, _no_provenance, _multi):
    # arrange
    written = _oci_archive(_multi / "build" / "image")
    cli.outputs[("oras", "manifest", "fetch")] = _descriptor(written["index"])

    # act
    token = results_mod._tested.set(tuple(
        results_mod.Subject("multi-checked", f"ghcr.io/owner/demo-multi:1.0-{p.replace('/', '-')}", m)
        for p, (m, _) in written["children"].items()))
    try:
        rc = image.release(name="multi", tag="1.0", archive="multi-oci", also=["latest", "stable"])
    finally:
        results_mod._tested.reset(token)

    # assert
    assert rc == 0
    assert cli.argv_starting("oras", "tag") == [
        ["oras", "tag", f"ghcr.io/owner/demo-multi@{written['index']}", "latest", "stable"]]


def test_an_alias_the_registry_does_not_serve_with_the_digest_is_red(cli, logins, capsys):
    # arrange: the primary reads back sha256:dd, the alias something else
    cli.outputs[("oras", "manifest", "fetch", "--descriptor", "ghcr.io/owner/demo-app:1.0")] = _descriptor("sha256:dd")
    cli.outputs[("oras", "manifest", "fetch", "--descriptor", "ghcr.io/owner/demo-app:latest")] = _descriptor("sha256:ee")

    # act
    rc = image.release(name="app", tag="1.0", also=["latest"])

    # assert
    assert rc == 1
    assert "ghcr.io/owner/demo-app:latest names sha256:ee, not sha256:dd" in capsys.readouterr().err


def test_a_failed_tag_is_red_and_names_the_command_that_sets_it_by_hand(cli, logins, capsys):
    # arrange
    cli.outputs[("oras", "manifest", "fetch")] = _descriptor("sha256:dd")
    cli.verdict[("oras", "tag")] = 1

    # act
    rc = image.release(name="app", tag="1.0", also=["latest"])

    # assert
    assert rc == 1
    assert "oras tag ghcr.io/owner/demo-app@sha256:dd latest" in capsys.readouterr().err


@pytest.mark.parametrize("also, said", [
    (["-latest"], "which is no tag a registry takes"),
    (["1.0"], "the tag this release publishes under anyway"),
], ids=["no-tag", "the-primary"])
def test_an_alias_that_could_set_nothing_is_refused_before_anything_is_pushed(cli, logins, capsys, also, said):
    # act
    rc = image.release(name="app", tag="1.0", also=also)

    # assert
    assert rc == 1
    assert cli.argv_starting("docker", "push") == [] and logins == []
    assert said in capsys.readouterr().err


def test_a_dry_run_names_the_aliases_and_tags_nothing(cli, logins, capsys):
    # act
    rc = image.release(name="app", tag="1.0", also=["latest"], dry_run=True)

    # assert
    assert rc == 0
    assert cli.argv_starting("oras", "tag") == []
    assert "ghcr.io/owner/demo-app:latest would name the same digest" in capsys.readouterr().out


def test_without_also_nothing_is_tagged(cli, logins):
    # act
    rc = image.release(name="app", tag="1.0")

    # assert
    assert rc == 0
    assert cli.argv_starting("oras", "tag") == []


# --- si#1193: an `also:` name is a pointer, which only the newest line moves ---------------------------------

@pytest.mark.parametrize("newest, tagged", [("false", False), ("true", True)])
def test_an_older_lines_patch_publishes_its_version_and_moves_no_alias(cli, logins, capsys, monkeypatch, newest,
                                                                     tagged):
    # arrange: the release job's decision, handed over; only a `true` is asked again (si#1322)
    cli.outputs[("oras", "manifest", "fetch")] = _descriptor("sha256:dd")
    monkeypatch.setenv(release_task.NEWEST_ENV, newest)
    monkeypatch.setattr(gitops, "remote_tags", lambda: ["v1.0.0", "v1.0.1"] if newest == "true" else
                        pytest.fail("a handed `false` is asked again"))

    # act
    rc = image.release(name="app", tag="v1.0.1", also=["latest"])

    # assert: the versioned tag is pushed either way; the alias only for the newest release
    said = capsys.readouterr()
    assert rc == 0, said.out + said.err
    assert [argv[-1] for argv in cli.argv_starting("docker", "push")] == ["ghcr.io/owner/demo-app:v1.0.1"]
    assert bool(cli.argv_starting("oras", "tag")) is tagged
    assert ("v1.0.1 is not the newest release, so latest is not moved" in said.out + said.err) is not tagged


def test_a_re_run_after_a_newer_release_publishes_its_version_and_leaves_the_alias(cli, logins, capsys, monkeypatch):
    """si#1322: the re-run job is handed the first attempt's `true`, and origin has v1.1.0 since."""
    # arrange
    cli.outputs[("oras", "manifest", "fetch")] = _descriptor("sha256:dd")
    monkeypatch.setenv(release_task.NEWEST_ENV, "true")
    monkeypatch.setattr(gitops, "remote_tags", lambda: ["v1.0.1", "v1.1.0"])

    # act
    rc = image.release(name="app", tag="v1.0.1", also=["latest"])

    # assert
    said = capsys.readouterr()
    assert rc == 0, said.out + said.err
    assert [argv[-1] for argv in cli.argv_starting("docker", "push")] == ["ghcr.io/owner/demo-app:v1.0.1"]
    assert cli.argv_starting("oras", "tag") == []
    assert "origin has v1.1.0 since" in said.out + said.err


def test_a_rehearsal_takes_the_handed_true_without_asking_because_its_step_has_no_token(cli, logins, capsys,
                                                                                        monkeypatch):
    """si#1322: a private repository refuses the listing without a token, and the rehearsal step of a job of its own
    is handed none (`test_the_rehearsal_of_a_moving_push_is_handed_the_decision_and_no_token`)."""
    # arrange
    monkeypatch.setenv(release_task.NEWEST_ENV, "true")
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    monkeypatch.setattr(gitops, "remote_tags", lambda: None)

    # act
    rc = image.release(name="app", tag="v1.0.1", also=["latest"], dry_run=True)

    # assert
    said = capsys.readouterr()
    assert rc == 0, said.out + said.err
    assert cli.argv_starting("docker", "push") == [] and logins == []
    assert "the real release asks origin again" in said.out + said.err


@pytest.mark.parametrize("handed", ["", "true"])
def test_an_alias_whose_newest_question_has_no_answer_pushes_nothing(cli, logins, capsys, monkeypatch, handed):
    # arrange: no decision handed, or one to ask again (si#1322), and origin cannot be asked
    monkeypatch.setenv(release_task.NEWEST_ENV, handed)
    monkeypatch.setattr(gitops, "remote_tags", lambda: None)

    # act
    rc = image.release(name="app", tag="v1.0.1", also=["latest"])

    # assert
    assert rc == 1
    assert cli.argv_starting("docker", "push") == [] and logins == []
    said = capsys.readouterr()
    assert "could not list the tags on origin" in said.out + said.err


# --- si#1235: a build that names ghcr.io runs inside a login that ends with it ----------------------------
# A release job's pull step (si#1135, option D) leaves no credential behind, and buildx's docker-container
# builder resolves `FROM` against the registry, never the daemon's store. Measured on cleon-firn's private
# `FROM ghcr.io/marcozwyssig/firn:v0.27.1`: anonymous, bake and a plain `docker build` both answered 401; with a
# scoped `docker login` both built. Here the scope is the REAL `scoped_credentials`, and only the login and the
# docker command line are stand-ins.

_PRIVATE_FROM = "FROM ghcr.io/owner/private-base:1\nRUN true\n"


@pytest.fixture
def _caller_config(tmp_path, monkeypatch):
    """The caller's own docker config, with a login of its own the scope must neither carry nor touch."""
    own = tmp_path / "callers-docker"
    own.mkdir()
    (own / "config.json").write_text('{"auths": {"ghcr.io": {"auth": "Y2FsbGVy"}}}', encoding="utf-8")
    monkeypatch.setenv("DOCKER_CONFIG", str(own))
    monkeypatch.delenv("BUILDX_CONFIG", raising=False)
    monkeypatch.setattr(githubpackages.tempfile, "tempdir", str(tmp_path / "scratch"))
    (tmp_path / "scratch").mkdir()
    return own


@pytest.fixture
def _github_login(monkeypatch):
    """A token, and a `docker login` that writes its credential where docker would: `$DOCKER_CONFIG`."""
    logins: list = []

    def login(registry, **kwargs):
        config = Path(os.environ["DOCKER_CONFIG"]) / "config.json"
        config.write_text('{"auths": {"ghcr.io": {"auth": "c2NvcGVk"}}}', encoding="utf-8")
        logins.append((registry, os.environ["DOCKER_CONFIG"]))

    monkeypatch.setattr(githubpackages, "token", lambda: "the-token")
    monkeypatch.setattr(githubpackages, "docker_login", login)
    return logins


def _seen_at(monkeypatch, fake, prefix):
    """What the build command saw of the docker config while it ran, red or green: the directory, whether it held
    the scoped login, and the buildx directory."""
    seen: list = []
    stream = fake.stream

    def watched(argv, **kwargs):
        if tuple(argv[:len(prefix)]) == tuple(prefix):
            config = Path(os.environ["DOCKER_CONFIG"])
            seen.append((str(config), "c2NvcGVk" in (config / "config.json").read_text(encoding="utf-8"),
                         os.environ.get("BUILDX_CONFIG")))
        return stream(argv, **kwargs)
    monkeypatch.setattr(image, "stream", watched)
    return seen


def _scratch_left(tmp_path):
    return sorted(path.name for path in (tmp_path / "scratch").iterdir())


@pytest.mark.parametrize("bake_rc", [0, 1])
def test_a_bake_of_a_private_ghcr_from_runs_logged_in_and_leaves_no_credential(
        monkeypatch, _no_provenance, _multi, _caller_config, _github_login, bake_rc, capsys):
    # arrange: `multi` bakes FROM a private ghcr.io image, off a runner (the advice is the local one)
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    (_multi / "Dockerfile").write_text(_PRIVATE_FROM, encoding="utf-8")
    fake = _fake(monkeypatch)
    seen = _seen_at(monkeypatch, fake, ("docker", "buildx", "bake"))
    fake.verdict = {("docker", "buildx", "bake"): bake_rc}

    # act
    rc = image.build(name="multi", tag="1.0")

    # assert: the bake ran in a config of its own holding the login, and that config is gone either way
    assert rc == bake_rc
    assert [registry for registry, _ in _github_login] == ["ghcr.io"]
    scope = _github_login[0][1]
    assert seen == [(scope, True, str(_caller_config / "buildx"))]
    assert scope != str(_caller_config)
    assert not Path(scope).exists() and _scratch_left(_multi) == []
    assert os.environ["DOCKER_CONFIG"] == str(_caller_config) and "BUILDX_CONFIG" not in os.environ
    assert "Y2FsbGVy" in (_caller_config / "config.json").read_text(encoding="utf-8")
    said = "".join(capsys.readouterr())
    assert f"is gone with {scope}" in said
    # a registry that still refuses after the login is answered with the way out, never a bare 401
    assert ("the build ran logged in to ghcr.io with the GitHub token" in said
            and "read:packages" in said) is bool(bake_rc)


@pytest.mark.parametrize("build_rc", [0, 1])
def test_a_single_platform_build_of_a_private_ghcr_from_runs_logged_in_and_leaves_no_credential(
        monkeypatch, _no_provenance, cli, _product, _caller_config, _github_login, build_rc):
    # arrange
    (_product / "Dockerfile").write_text(_PRIVATE_FROM, encoding="utf-8")
    seen = _seen_at(monkeypatch, cli, ("docker", "build"))
    cli.verdict = {("docker", "build"): build_rc}

    # act
    rc = image.build(name="app", tag="1.0")

    # assert
    assert rc == build_rc
    scope = _github_login[0][1]
    assert seen == [(scope, True, str(_caller_config / "buildx"))]
    assert not Path(scope).exists() and _scratch_left(_product) == []
    assert os.environ["DOCKER_CONFIG"] == str(_caller_config)


def test_without_a_token_the_build_runs_in_the_callers_config_and_a_failure_names_the_missing_token(
        monkeypatch, _no_provenance, cli, _product, _caller_config, capsys):
    # arrange: a private ghcr.io FROM and no token anywhere
    (_product / "Dockerfile").write_text(_PRIVATE_FROM, encoding="utf-8")

    def no_token():
        raise githubpackages.PackageError("no GitHub token: GITHUB_TOKEN is not set")

    def no_login(*args, **kwargs):
        raise AssertionError("a login was attempted without a token")
    monkeypatch.setattr(githubpackages, "token", no_token)
    monkeypatch.setattr(githubpackages, "docker_login", no_login)
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    seen: list = []
    cli.effects = {("docker", "build"): lambda argv: seen.append(os.environ["DOCKER_CONFIG"])}

    # act: once green, once refused by the registry
    green = image.build(name="app", tag="1.0")
    cli.verdict = {("docker", "build"): 1}
    red = image.build(name="app", tag="1.0")

    # assert: no scope, no invented credential; the absence is named, and the failure says the way out
    assert (green, red) == (0, 1)
    assert seen == [str(_caller_config)]
    assert _scratch_left(_product) == []
    err = "".join(capsys.readouterr())
    assert "Dockerfile names ghcr.io, and this build runs with no GitHub login" in err
    assert "GITHUB_TOKEN is not set" in err
    assert "the build ran with no GitHub login" in err and "read:packages" in err


@pytest.mark.parametrize("name, command", [("app", ("docker", "build")), ("multi", ("docker", "buildx", "bake"))])
@pytest.mark.parametrize("answer, said_how", [
    (Result(rc=1, out="", err="Error response from daemon: denied"), "ghcr.io refused the GitHub token's login"),
    (Result(rc=-9, out="", err="killed after 60s", timed_out=True), "the login to ghcr.io did not finish"),
])
def test_a_refused_or_unfinished_login_is_red_before_anything_is_built(monkeypatch, _no_provenance, _multi,
                                                                      _caller_config, name, command, answer,
                                                                      said_how, capsys):
    # arrange: a token exists, and the REAL `docker login` is answered with a refusal or a timeout
    (_multi / "Dockerfile").write_text(_PRIVATE_FROM, encoding="utf-8")
    fake = _fake(monkeypatch)
    monkeypatch.setattr(githubpackages, "token", lambda: "the-token")
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    monkeypatch.setattr(githubpackages.run, "run", lambda argv, **kwargs: answer)

    # act
    rc = image.build(name=name, tag="1.0")

    # assert: red, nothing built on the caller's own login, no scope left, and what happened is said as itself
    assert rc == 1
    assert fake.argv_starting(*command) == []
    assert _scratch_left(_multi) == [] and os.environ["DOCKER_CONFIG"] == str(_caller_config)
    said = "".join(capsys.readouterr())
    assert f"{said_how}, so nothing was built" in said
    assert answer.err in said
    if not answer.timed_out:
        assert "Manage Actions access" in said and "packages: read" in said and "role Read" in said
        assert "refused" in said
    else:
        assert "refused" not in said


def test_the_token_is_asked_once_and_handed_to_the_login(monkeypatch, _no_provenance, cli, _product,
                                                         _caller_config):
    # arrange: a token source that counts, and the real `docker login` reading its stdin
    asked: list = []
    fed: list = []
    monkeypatch.setattr(githubpackages, "token", lambda: asked.append(1) or "the-token")

    def login(argv, **kwargs):
        fed.append(kwargs.get("input_text"))
        return Result(rc=0, out="Login Succeeded", err="")
    monkeypatch.setattr(githubpackages.run, "run", login)
    (_product / "Dockerfile").write_text(_PRIVATE_FROM, encoding="utf-8")

    # act
    rc = image.build(name="app", tag="1.0")

    # assert
    assert rc == 0
    assert asked == [1] and fed == ["the-token"]


def test_a_public_from_builds_with_no_token_and_never_asks_for_one(monkeypatch, _no_provenance, cli, _product,
                                                                    _caller_config):
    # arrange: the fixture's `FROM busybox:1.36`, and a token source that must not be asked
    def asked():
        raise AssertionError("a token was asked for a build that names no GitHub host")
    monkeypatch.setattr(githubpackages, "token", asked)

    # act
    rc = image.build(name="app", tag="1.0")

    # assert
    assert rc == 0
    assert cli.argv_starting("docker", "build")


@pytest.mark.parametrize("dockerfile, named", [
    ("FROM ghcr.io/o/base:1\n", True),
    ("FROM --platform=$BUILDPLATFORM GHCR.IO/o/base:1 AS build\n", True),
    ("ARG BASE=ghcr.io/o/base:1\nFROM $BASE\n", True),
    ("FROM busybox\nCOPY --from=ghcr.io/o/tools:1 /bin/x /x\n", True),
    ("FROM busybox\nRUN --mount=type=bind,from=ghcr.io/o/tools:1,target=/t true\n", True),
    ("FROM busybox\n# FROM ghcr.io/o/base:1, kept as a note\n  # indented note ghcr.io/o/x\n", False),
    ("FROM myghcr.io/o/base:1\n", False),
    ("FROM busybox\nRUN curl https://ghcr.io/v2/\n", False),
    ("FROM docker.io/library/busybox\n", False),
    ("ARG REGISTRY=ghcr.io\nFROM ${REGISTRY}/o/base:1\n", True),
    ("FROM ghcr.io:443/o/base:1\n", True),
    ("# syntax=ghcr.io/o/dockerfile:1\nFROM busybox\n", True),
    ("#Syntax = ghcr.io/o/dockerfile:1\nFROM busybox\n", True),
    ("# escape=` ghcr.io/o/x\nFROM busybox\n", False),
    ("FROM ghcr.io.example/o/base:1\n", False),
])
def test_what_counts_as_a_build_naming_ghcr(tmp_path, dockerfile, named):
    # arrange
    (tmp_path / "Dockerfile").write_text(dockerfile, encoding="utf-8")
    cfg = image.declared_image({"x": {"kind": "image", "registry": "docker.io/o", "repository": "x",
                                      "dockerfile": "Dockerfile", "context": "."}}, "x", "test", ())

    # act
    found = image.github_references([cfg], tmp_path, {})

    # assert
    assert found == (["Dockerfile"] if named else [])


def test_a_build_argument_or_an_unreadable_dockerfile_counts_as_naming_ghcr(tmp_path):
    # arrange: a build argument carries the reference in; the Dockerfile cannot be read
    cfg = image.declared_image({"x": {"kind": "image", "registry": "docker.io/o", "repository": "x",
                                      "dockerfile": "Dockerfile", "context": "."}}, "x", "test", ())

    # act
    found = image.github_references([cfg], tmp_path / "nowhere", {"BASE": "ghcr.io/o/base:1", "VERSION": "1.0"})

    # assert: "could not look" is not "nothing there"
    assert found[0].startswith("Dockerfile (could not be read:")
    assert found[1:] == ["build argument BASE"]


@pytest.mark.parametrize("where", ["context", "argument"])
def test_a_bake_logs_in_when_only_a_baked_context_or_a_build_argument_names_ghcr(
        monkeypatch, _no_provenance, _multi, _caller_config, _github_login, where):
    # arrange: `multi` itself names no GitHub host; its baked context `base` does, or a build argument does
    if where == "context":
        (_multi / "docker" / "base.Dockerfile").write_text(_PRIVATE_FROM, encoding="utf-8")
    else:
        (_multi / "demo.yaml").write_text((_multi / "demo.yaml").read_text(encoding="utf-8").replace(
            "    contexts: [base]\n  single-on-base:",
            "    contexts: [base]\n    build_args:\n      BASE: ghcr.io/owner/private-base:1\n  single-on-base:"),
            encoding="utf-8")
    fake = _fake(monkeypatch)
    seen = _seen_at(monkeypatch, fake, ("docker", "buildx", "bake"))

    # act
    rc = image.build(name="multi", tag="1.0")

    # assert
    assert rc == 0
    assert [registry for registry, _ in _github_login] == ["ghcr.io"]
    assert seen == [(_github_login[0][1], True, str(_caller_config / "buildx"))]


def test_a_build_that_names_no_github_host_says_no_login_was_attempted(monkeypatch, _no_provenance, cli, _product,
                                                                       capsys):
    # act: the fixture's `FROM busybox:1.36`
    rc = image.build(name="app", tag="1.0")

    # assert: a form the search missed fails beside this line, not with a bare 401
    assert rc == 0
    assert "names ghcr.io, so no GitHub login was attempted" in "".join(capsys.readouterr())


def test_the_shown_streams_keep_the_first_lines_indentation():
    """si#1264 review: a stream is shown as the tool printed it; only blank lines around it are dropped."""
    shown = image.unsaid("tool", Result(0, "\n  indented\nflush\n", "   \n"), "missing")
    assert shown is not None
    assert "  stdout:\n      indented\n    flush\n  stderr:\n    (nothing)" in shown


def test_a_tag_the_build_wrote_stands_before_the_derived_version_and_is_red_rather_than_falling_to_it(_product):
    """si#1286: a product that computes its version never means `git describe`'s."""
    data = image.declared(_images(app={"registry": "ghcr.io/owner", "repository": "demo-app", "dockerfile": "Dockerfile",
                                       "context": ".", "tag_from": {"file": "tags.env", "key": "V"}}), "app")

    with pytest.raises(ValueError, match="reads V from tags.env, and there is no such file"):
        image.resolve_tag(data, "", "v0.1.0-3-gabc")
    (_product / "tags.env").write_text("V=2026-3\n")

    assert image.resolve_tag(data, "", "v0.1.0-3-gabc") == "2026-3"
    assert image.resolve_tag(data, "typed", "v0.1.0-3-gabc") == "typed"


@pytest.mark.parametrize("answer", [Result(rc=1, out="", err="no such image"), Result(rc=0, out="<no value>\n", err="")])
def test_a_push_of_an_image_whose_size_the_daemon_does_not_say_gets_the_time_of_a_large_one(monkeypatch, answer):
    """si#1446: 0 bytes would give a real push two minutes."""
    given: list = []
    monkeypatch.setattr(image, "run", lambda argv, **kwargs: answer)
    monkeypatch.setattr(image, "stream", lambda argv, **kwargs: given.append(kwargs["timeout"]) or 1)

    image._push(SimpleNamespace(platforms=(), registry="r"), "demo", Path("."), "r/demo:1", {})

    assert given == [image.limits.upload(4_000_000_000)]


def test_a_docker_push_and_a_copy_of_an_archive_have_the_limit_of_their_size(monkeypatch):
    """si#1446: neither had one, and a registry whose answer trickles holds them for as long as it likes."""
    # arrange
    given: list = []
    monkeypatch.setattr(image, "run", lambda argv, **kwargs: Result(rc=0, out="500000000\n", err=""))
    monkeypatch.setattr(image, "stream", lambda argv, **kwargs: given.append(kwargs.get("timeout")) or 1)
    monkeypatch.setattr(image, "run_stream", lambda argv, on_line, **kwargs: given.append(kwargs.get("timeout")) or 1)

    # act
    image._push(SimpleNamespace(platforms=(), registry="r"), "demo", Path("."), "r/demo:1", {})
    image._copy_archive(["oras", "cp"], "r/demo:1", 3, 500_000_000)

    # assert
    assert given == [image.limits.upload(500_000_000)] * 2


def test_the_push_for_several_platforms_has_the_limit_of_its_size_and_the_build_before_it_has_none(monkeypatch, logins,
                                                                                                    _no_provenance, _recorded):
    """si#1448: buildx says nothing between the first byte of a layer and its last, so silence is no sign of a push that hangs."""
    # arrange
    fake = _fake(monkeypatch, outputs={("oras", "manifest", "fetch"): _INDEX_BOTH, ("docker", "image", "inspect"): "500000000\n"})
    given: list = []

    def stream(argv, **kwargs):
        given.append((argv[-1], kwargs.get("timeout")))
        return fake.stream(argv, **kwargs)
    monkeypatch.setattr(image, "stream", stream)

    # act / assert
    assert image.release(name="multi", tag="1.0") == 0
    assert given == [("multi__linux_arm64", None), ("multi", image.limits.upload(2 * 500_000_000))]


@pytest.mark.parametrize("reported", [{"linux/amd64": "sha256:4e89", "linux/arm64": "sha256:cold"}, {"linux/amd64": "sha256:4e89"}])
def test_a_builder_that_lost_the_tested_images_pushes_nothing(monkeypatch, logins, _no_provenance, _recorded, capsys, reported):
    """The cache was pruned after the build, so the builder made linux/arm64 again, and nothing ever ran that one."""
    # arrange
    fake = _fake(monkeypatch, loaded=reported, outputs={("oras", "manifest", "fetch"): _INDEX_BOTH})

    # act / assert
    assert image.release(name="multi", tag="1.0") == 1
    assert [call[-1] for call in fake.argv_starting("docker", "buildx", "bake")] == ["multi__linux_arm64"]
    said = capsys.readouterr().err
    assert "linux/arm64: the builder holds" in said and "linux/amd64:" not in said and "nothing was pushed" in said


# --- si#1460: a version's tag stays on the image it was first pushed with --------------------------------


class _Registry(_Cli):
    """The daemon and a registry: `serves` holds each reference it has with what it answers for it."""

    def __init__(self, serves, **more):
        super().__init__(**more)
        self.serves, self.down = serves, ""

    def run(self, argv, **kwargs) -> Result:
        if tuple(argv[:3]) != ("oras", "manifest", "fetch"):
            return super().run(argv, **kwargs)
        self.calls.append(list(argv))
        if self.down:
            return Result(rc=1, out="", err=self.down)
        there = self.serves.get(argv[-1])
        if there is None:       # oras 1.3.4 against a registry:2, word for word, for a tag and for a repository it lacks
            return Result(rc=1, out="", err=f'Error response from registry: failed to find "{argv[-1]}": {argv[-1]}: not found\n')
        digest, body = there
        return Result(rc=0, out=_descriptor(digest) if "--descriptor" in argv else body, err="")


def _registry(monkeypatch, serves=None, **more) -> _Registry:
    fake = _Registry(serves or {}, **more)
    for name in ("run", "stream", "run_stream"):
        monkeypatch.setattr(image, name, getattr(fake, name))
    return fake


_APP = "ghcr.io/owner/demo-app"
_FIRST = json.dumps({"config": {"digest": "sha256:c0"}})


@pytest.mark.parametrize("id_", ["sha256:c0", "sha256:d0"], ids=["the config's digest", "the manifest's digest"])
def test_a_version_the_registry_has_already_is_not_pushed_again(monkeypatch, logins, capsys, id_):
    """The daemon's id is the one or the other, by its image store."""
    # arrange
    fake = _registry(monkeypatch, {f"{_APP}:v1.0.0": ("sha256:d0", ""), f"{_APP}@sha256:d0": ("sha256:d0", _FIRST)},
                     outputs={("docker", "image", "inspect", "--format", "{{.Id}}"): id_})

    # act
    rc = image.release(name="app", tag="v1.0.0")

    # assert
    assert rc == 0 and fake.argv_starting("docker", "push") == []
    assert f"{_APP}:v1.0.0 is in the registry already as sha256:d0" in capsys.readouterr().out


@pytest.mark.parametrize("dry_run", [False, True])
def test_another_image_under_a_version_the_registry_has_is_refused_with_both_and_the_way_out(monkeypatch, logins, capsys, dry_run):
    # arrange
    fake = _registry(monkeypatch, {f"{_APP}:v1.0.0": ("sha256:d0", ""), f"{_APP}@sha256:d0": ("sha256:d0", _FIRST)},
                     outputs={("docker", "image", "inspect", "--format", "{{.Id}}"): "sha256:e1"})

    # act
    rc = image.release(name="app", tag="v1.0.0", dry_run=dry_run)

    # assert
    said = capsys.readouterr().err
    assert rc == 1 and fake.argv_starting("docker", "push") == []
    assert "sha256:d0" in said and "sha256:e1" in said
    assert "failed jobs" in said and "next version" in said


def test_a_version_the_registry_does_not_have_is_pushed(monkeypatch, logins):
    # arrange: the push puts it there
    fake = _registry(monkeypatch)
    fake.effects[("docker", "push")] = lambda argv: fake.serves.update({argv[-1]: ("sha256:d0", _FIRST)})

    # act / assert
    assert image.release(name="app", tag="v1.0.0") == 0
    assert fake.argv_starting("docker", "push") == [["docker", "push", f"{_APP}:v1.0.0"]]


@pytest.mark.parametrize("tag", ["latest", "sha-1234567", "1.0"])
def test_a_tag_that_is_no_version_goes_on_moving(monkeypatch, logins, tag):
    # arrange
    fake = _registry(monkeypatch, {f"{_APP}:{tag}": ("sha256:d0", _FIRST)})

    # act / assert
    assert image.release(name="app", tag=tag) == 0
    assert fake.argv_starting("docker", "push")


@pytest.mark.parametrize(("dry_run", "rc"), [(False, 1), (True, 0)])
def test_a_registry_that_does_not_say_whether_it_has_the_version_stops_the_push_and_not_the_rehearsal(monkeypatch, logins, capsys,
                                                                                                      dry_run, rc):
    """A rehearsal is logged in nowhere, so a private package has no answer for it."""
    # arrange
    fake = _registry(monkeypatch)
    fake.down = "Error response from registry: denied: denied"

    # act / assert
    assert image.release(name="app", tag="v1.0.0", dry_run=dry_run) == rc
    assert fake.argv_starting("docker", "push") == []
    said = capsys.readouterr()
    assert "has no answer" in said.out + said.err and "denied: denied" in said.out + said.err


def test_a_rehearsal_says_that_the_version_would_be_pushed(monkeypatch, logins, capsys):
    # arrange
    _registry(monkeypatch)

    # act / assert
    assert image.release(name="app", tag="v1.0.0", dry_run=True) == 0
    assert "not in the registry yet, so the release pushes it" in capsys.readouterr().out


@pytest.mark.parametrize(("there", "rc"), [(_INDEX_BOTH, 0), (_INDEX_BOTH.replace("sha256:f674", "sha256:other"), 1), (_INDEX_AMD64_ONLY, 1),
                                          (_INDEX_BOTH.replace('"manifests": [', '"manifests": [{"digest": "sha256:7", "platform": '
                                                               '{"os": "linux", "architecture": "arm", "variant": "v7"}},'), 1)])
def test_a_version_of_several_platforms_is_held_by_each_platforms_image(monkeypatch, logins, _no_provenance, _recorded, capsys, there, rc):
    """The index's own digest is another one after every bake: it names when the bake ran."""
    # arrange
    ref = "ghcr.io/owner/demo-multi:v1.0.0"
    _recorded.write_text(json.dumps({"reference": ref, "platforms": _LOADED}), encoding="utf-8")
    fake = _registry(monkeypatch, {ref: ("sha256:1dx", there), "ghcr.io/owner/demo-multi@sha256:1dx": ("sha256:1dx", there)})

    # act / assert
    assert image.release(name="multi", tag="v1.0.0") == rc
    assert fake.argv_starting("docker", "buildx", "bake") == []
    said = capsys.readouterr()
    assert "sha256:1dx" in said.out + said.err
    assert (rc == 0) or re.search("linux/arm(64|/v7): the registry holds", said.err)


@pytest.mark.parametrize("same", [True, False])
def test_a_version_from_an_archive_is_held_by_its_index(monkeypatch, oras_logins, _no_provenance, _multi, capsys, same):
    # arrange
    written = _oci_archive(_multi / "build" / "image")
    ref = "ghcr.io/owner/demo-multi:v1.0.0"
    monkeypatch.setattr(image, "_untested_in_archive", lambda *_: False)
    fake = _registry(monkeypatch, {ref: (written["index"] if same else "sha256:first", "")})

    # act
    rc = image.release(name="multi", tag="v1.0.0", archive="multi-oci")

    # assert
    said = capsys.readouterr()
    assert rc == (0 if same else 1) and fake.argv_starting("oras", "cp") == []
    assert written["index"] in said.out + said.err and (same or "sha256:first" in said.err)
