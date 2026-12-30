"""si#552: `build:image-file` copies one file out of an image, for the platform its file entry names.

Decided 2026-10-28 (si#552, Marco's item 4): the kind `file` carries an optional `platform:`, exactly one, and
`build:image-file` reads it - a file entry without one, or with one the image does not declare, is refused
before docker is asked.

`test:file` runs that file alone in `imagefile.FILE_TEST_IMAGE`, for the same entry's platform, under a required
time limit, and records the file's sha256 as the subject a release compares with (si#553).

AAA; the name states the behaviour under test. Nothing touches docker: the command line is a recorder whose
`docker cp` leaves behind what a real one would - a regular file, or a directory.
"""
import hashlib
import json
import os
import stat

import pytest
from pathlib import Path
from test_tasks_image import _INDEX_AMD64_ONLY, _INDEX_BOTH, _SINGLE_MANIFEST

from simplon.adapters import docker, githubpackages
from simplon.kernel.run import Result
from simplon.manifest import catalogue, context
from simplon.manifest import load as manifest_mod
from simplon.manifest import results as results_mod
from simplon.manifest.context import ProductContext
from simplon.tasks import image, imagefile

_MANIFEST = """
product: demo
words: 2
artifacts:
  firn-image:
    kind: image
    registry: ghcr.io/owner
    repository: firn
    dockerfile: Dockerfile
    context: .
    tag: v1.0
    platforms: [linux/amd64, linux/arm64]
  amd-only:
    kind: image
    registry: ghcr.io/owner
    repository: amd-only
    dockerfile: Dockerfile
    context: .
    tag: v1.0
    platforms: [linux/amd64]
  single:
    kind: image
    registry: ghcr.io/owner
    repository: single
    dockerfile: Dockerfile
    context: .
    tag: v1.0
  elsewhere:
    kind: image
    registry: registry.example.com/team
    repository: firn
    dockerfile: Dockerfile
    context: .
    tag: v1.0
    platforms: [linux/amd64, linux/arm64]
  firn-arm64:
    kind: file
    path: build/firn-linux-arm64
    platform: linux/arm64
  firn-amd64:
    kind: file
    path: build/firn-linux-amd64
    platform: linux/amd64
  firn-anywhere:
    kind: file
    path: build/firn
"""

REF = "ghcr.io/owner/firn:v1.0"


@pytest.fixture
def product(tmp_path, monkeypatch):
    (tmp_path / "demo.yaml").write_text(_MANIFEST, encoding="utf-8")
    monkeypatch.setattr(context, "_current", ProductContext("demo", tmp_path, tmp_path / "demo.yaml"))
    monkeypatch.setattr(docker, "ensure_docker", lambda: None)
    return tmp_path


class _Cli:
    """The command line, recorded with the `DOCKER_CONFIG` each call ran under. `docker cp` leaves `copied`
    at its destination: "file" or "dir". `oras manifest fetch` answers `index`, or fails when it is None."""

    def __init__(self, copied="file"):
        self.calls: list[list[str]] = []
        self.configs: list[str | None] = []
        self.copied = copied
        self.index: str | None = _INDEX_BOTH
        # What a tag that serves a single manifest answers (si#1168): its config's platform, its descriptor.
        self.config: str | None = '{"architecture": "arm64", "os": "linux", "rootfs": {}}'
        self.descriptor: str | None = ('{"mediaType": "application/vnd.oci.image.manifest.v1+json", '
                                       '"digest": "sha256:5eed", "size": 1}')
        # The config the TAG serves once it has moved on after the descriptor was read; by digest, `config`.
        self.moved_config: str | None = None

    def run(self, argv, **kwargs) -> Result:
        argv = list(argv)
        self.calls.append(argv)
        self.configs.append(os.environ.get("DOCKER_CONFIG"))
        if argv[:3] == ["oras", "manifest", "fetch-config"]:
            if self.config is None:
                return Result(rc=1, out="", err="Error: failed to fetch the config: unauthorized")
            if self.moved_config is not None and "@" not in argv[-1]:
                return Result(rc=0, out=self.moved_config, err="")
            return Result(rc=0, out=self.config, err="")
        if argv[:3] == ["oras", "manifest", "fetch"] and "--descriptor" in argv:
            if self.descriptor is None:
                return Result(rc=1, out="", err="Error: failed to fetch the descriptor: unauthorized")
            return Result(rc=0, out=self.descriptor, err="")
        if argv[:3] == ["oras", "manifest", "fetch"]:
            if self.index is None:
                return Result(rc=1, out="", err="Error: ghcr.io/owner/firn:v9.9: not found")
            return Result(rc=0, out=self.index, err="")
        if argv[:2] == ["docker", "cp"]:
            from pathlib import Path
            dest = Path(argv[-1])
            if self.copied == "dir":
                dest.mkdir(parents=True)
                (dest / "inner").write_text("x", encoding="utf-8")
            else:
                dest.write_bytes(b"\x7fELF firn")
        if argv[:4] == ["docker", "image", "inspect", "--format"]:
            return Result(rc=0, out="sha256:image-id\n", err="")
        return Result(rc=0, out="", err="")

    def docker_calls(self) -> list[list[str]]:
        return [c for c in self.calls if c[:1] == ["docker"]]


@pytest.fixture
def cli(monkeypatch):
    fake = _Cli()
    monkeypatch.setattr(image, "run", fake.run)
    monkeypatch.setattr(imagefile, "run", fake.run)
    return fake


@pytest.fixture
def built(monkeypatch):
    """`build:image` recorded arm64 and amd64 under REF."""
    recorded = {"linux/arm64": "sha256:aa", "linux/amd64": "sha256:bb"}
    monkeypatch.setattr(image, "read_built", lambda name, ref: dict(recorded) if ref == REF else {})
    return recorded


# --- the field ------------------------------------------------------------------------------------------

def test_a_file_entry_carries_its_platform(product):
    # arrange: the catalogue checks the section's keys at load, and the command binds the task's ports
    text = ("product: demo\nwords: 2\n"
            "ci:\n  build:\n    tasks:\n"
            "      firn-arm64: { command: \"build:image-file\", consumes: { image: firn-image }, "
            "produces: { file: firn-arm64 }, with: { inside: /firn } }\n"
            + _MANIFEST.split("product: demo\nwords: 2\n", 1)[1])

    # act
    loaded = manifest_mod.load(text, catalogue=catalogue.load(), manifest_path="demo.yaml")
    entry, root = imagefile.file_entry(context.current().manifest_data(), "firn-arm64", "build:image-file")

    # assert
    assert loaded is not None
    assert entry.platform == "linux/arm64"
    assert entry.path == "build/firn-linux-arm64"
    assert root == product


# --- refusals before docker -----------------------------------------------------------------------------

def test_extract_refuses_a_file_entry_without_platform(product, cli, built, capsys):
    # act
    rc = imagefile.extract(name="firn-image", file="firn-anywhere", inside="/firn")

    # assert
    err = capsys.readouterr().err
    assert rc == 1
    assert "platform:" in err and "firn-anywhere" in err
    assert cli.docker_calls() == []


def test_extract_refuses_a_platform_the_image_does_not_declare(product, cli, built, capsys):
    # act
    rc = imagefile.extract(name="amd-only", file="firn-arm64", inside="/firn")

    # assert: the entry at fault, and both ways out
    err = capsys.readouterr().err
    assert rc == 1
    assert "linux/arm64" in err and "linux/amd64" in err
    assert "artifacts.firn-arm64.platform" in err
    assert "Change the file entry's `platform:`" in err
    assert "add linux/arm64 to `platforms:` on `artifacts.amd-only`" in err
    assert cli.docker_calls() == []


def test_extract_refuses_an_image_without_platforms(product, cli, built, capsys):
    # act
    rc = imagefile.extract(name="single", file="firn-arm64", inside="/firn")

    # assert
    err = capsys.readouterr().err
    assert rc == 1
    assert "declare `platforms:`" in err.replace("Declare", "declare")
    # not `_platform_declared`'s way out: the file entry's `platform:` is required, so it cannot be dropped
    assert "drop `platform:`" not in err
    assert cli.docker_calls() == []


def test_extract_refuses_a_relative_path_inside_the_image(product, cli, built, capsys):
    # act
    rc = imagefile.extract(name="firn-image", file="firn-arm64", inside="firn")

    # assert
    err = capsys.readouterr().err
    assert rc == 1
    assert "absolute" in err and "firn" in err
    assert cli.docker_calls() == []


def test_extract_refuses_without_a_recorded_build(product, cli, monkeypatch, capsys):
    # arrange
    monkeypatch.setattr(image, "read_built", lambda name, ref: {})

    # act
    rc = imagefile.extract(name="firn-image", file="firn-arm64", inside="/firn")

    # assert
    err = capsys.readouterr().err
    assert rc == 1
    assert "build:image" in err and "firn-image" in err and "linux/arm64" in err
    assert not [c for c in cli.calls if c[:2] == ["docker", "create"]]


def test_extract_without_a_build_names_the_product_command_that_builds_the_image(product, cli, monkeypatch,
                                                                                  capsys):
    # arrange: si#494 - a command builds `firn-image`, so that is the way out, in the product's words
    (product / "demo.yaml").write_text(_MANIFEST.replace(
        "artifacts:\n", 'ci:\n  build:\n    tasks:\n      image: { command: "build:image", with: { name: firn-image } }\n'
                        "artifacts:\n", 1), encoding="utf-8")
    monkeypatch.setattr(image, "read_built", lambda name, ref: {})

    # act
    rc = imagefile.extract(name="firn-image", file="firn-arm64", inside="/firn")

    # assert
    err = capsys.readouterr().err
    assert rc == 1
    assert "run `./demo.sh build image` first, which makes it" in err
    assert "build:image" not in err


# --- the copy -------------------------------------------------------------------------------------------

def test_extract_copies_from_the_platform_reference_and_writes_0755(product, cli, built):
    # act
    rc = imagefile.extract(name="firn-image", file="firn-arm64", inside="/firn")

    # assert: created from arm64's own reference, copied following a symlink, removed
    assert rc == 0
    created = [c for c in cli.calls if c[:2] == ["docker", "create"]]
    assert len(created) == 1
    assert created[0][-2:] == [image.platform_reference(REF, "linux/arm64"), imagefile.NEVER_STARTED]
    container = created[0][created[0].index("--name") + 1]
    copies = [c for c in cli.calls if c[:2] == ["docker", "cp"]]
    assert len(copies) == 1 and copies[0][:4] == ["docker", "cp", "-L", f"{container}:/firn"]
    assert cli.calls.index(copies[0]) < cli.calls.index(["docker", "rm", container])
    out = product / "build/firn-linux-arm64"
    assert out.read_bytes() == b"\x7fELF firn"
    assert stat.S_IMODE(out.stat().st_mode) == 0o755
    assert sorted(p.name for p in out.parent.iterdir()) == ["firn-linux-arm64"]


def test_extract_leaves_a_concurrent_runs_staged_copy_alone(product, cli, built):
    # arrange: si#670 item 8. Another run copying the same file out is between its `docker cp` and its
    # rename; a FIXED staging name (`<dest>.partial`) was one this run removed before copying onto it
    in_flight = product / "build/firn-linux-arm64.partial"
    in_flight.parent.mkdir(parents=True, exist_ok=True)
    in_flight.write_bytes(b"the other run's copy")

    # act
    rc = imagefile.extract(name="firn-image", file="firn-arm64", inside="/firn")

    # assert: this run staged under a name of its own, and left nothing of its own behind
    assert rc == 0
    assert (product / "build/firn-linux-arm64").read_bytes() == b"\x7fELF firn"
    assert in_flight.read_bytes() == b"the other run's copy"
    assert sorted(p.name for p in in_flight.parent.iterdir()) == ["firn-linux-arm64", in_flight.name]


def test_extract_refuses_a_directory_and_leaves_nothing(product, cli, built, capsys):
    # arrange
    cli.copied = "dir"

    # act
    rc = imagefile.extract(name="firn-image", file="firn-arm64", inside="/firn")

    # assert
    err = capsys.readouterr().err
    assert rc == 1
    assert "/firn" in err and "is not a regular file" in err
    out = product / "build/firn-linux-arm64"
    assert not out.exists()
    assert list(out.parent.iterdir()) == []
    created = [c for c in cli.calls if c[:2] == ["docker", "create"]][0]
    container = created[created.index("--name") + 1]
    assert ["docker", "rm", container] in cli.calls


# --- si#1183: `source: local` with a tag - this checkout's build under the release's tag ---------------
# A release.yml rehearsal builds the image under the release tag and skips `release:image`, so nothing is
# published to read; the rehearsal reads the build it just made, the bytes the real run would push.

def test_source_local_with_a_tag_copies_this_checkouts_build_under_that_tag(product, cli, monkeypatch):
    # arrange: `build:image --tag v2.0` recorded arm64 under the tag's reference, and nothing else
    tagged = "ghcr.io/owner/firn:v2.0"
    monkeypatch.setattr(image, "read_built",
                        lambda name, ref: {"linux/arm64": "sha256:aa"} if ref == tagged else {})

    # act
    rc = imagefile.extract(name="firn-image", file="firn-arm64", inside="/firn", tag="v2.0", source="local")

    # assert: created from the tag's own platform reference, and the registry never asked
    assert rc == 0
    created = [c for c in cli.calls if c[:2] == ["docker", "create"]]
    assert len(created) == 1 and created[0][-2:] == [image.platform_reference(tagged, "linux/arm64"),
                                                    imagefile.NEVER_STARTED]
    assert not [c for c in cli.calls if c[:1] == ["oras"] or c[:2] == ["docker", "pull"]]
    assert (product / "build/firn-linux-arm64").read_bytes() == b"\x7fELF firn"


def test_source_local_with_a_tag_this_checkout_did_not_build_is_refused_and_nothing_pulled(
        product, cli, monkeypatch, capsys):
    # arrange: the build is recorded under the checkout's own tag, not the one asked for
    monkeypatch.setattr(image, "read_built", lambda name, ref: {"linux/arm64": "sha256:aa"} if ref == REF else {})

    # act
    rc = imagefile.extract(name="firn-image", file="firn-arm64", inside="/firn", tag="v2.0", source="local")

    # assert
    err = capsys.readouterr().err
    assert rc == 1
    assert "ghcr.io/owner/firn:v2.0" in err and "nothing was pulled" in err
    assert not [c for c in cli.calls if c[:1] == ["oras"] or c[:2] in (["docker", "pull"], ["docker", "create"])]


def test_source_registry_without_a_tag_is_refused(product, cli, built, capsys):
    # act
    rc = imagefile.extract(name="firn-image", file="firn-arm64", inside="/firn", source="registry")

    # assert: a published image is read under a tag; without one there is nothing to name
    err = capsys.readouterr().err
    assert rc == 1
    assert "`source: registry`" in err and "`tag`" in err
    assert not [c for c in cli.calls if c[:2] == ["docker", "create"]]


def test_an_unknown_source_is_refused(product, cli, built, capsys):
    # act
    rc = imagefile.extract(name="firn-image", file="firn-arm64", inside="/firn", tag="v2.0", source="pypi")

    # assert
    err = capsys.readouterr().err
    assert rc == 1
    assert "'pypi'" in err and "local" in err and "registry" in err
    assert not [c for c in cli.calls if c[:2] == ["docker", "create"]]


# --- with a tag: the published image, by the platform's digest -----------------------------------------

PUBLISHED = "ghcr.io/owner/firn:v2.0"


@pytest.fixture
def registry(monkeypatch, tmp_path):
    """oras is on hand, the GitHub login records the config it wrote into, and nothing reads a local build:
    with a tag the published image is the source, whatever this checkout built."""
    monkeypatch.setenv("DOCKER_CONFIG", str(tmp_path / "operator"))
    logins: list[str] = []
    monkeypatch.setattr(githubpackages, "require_oras", lambda: None)
    monkeypatch.setattr(githubpackages, "docker_login",
                        lambda registry, **kw: logins.append(os.environ["DOCKER_CONFIG"]))

    def _no_local_build(name, ref):
        raise AssertionError("a tag reads the registry, not this checkout's build")

    monkeypatch.setattr(image, "read_built", _no_local_build)
    return logins


def _pulls(cli) -> list[list[str]]:
    return [c for c in cli.calls if c[:2] == ["docker", "pull"]]


def test_tag_pulls_the_platforms_digest_from_the_index(product, cli, registry, tmp_path):
    # act
    rc = imagefile.extract(name="firn-image", file="firn-arm64", inside="/firn", tag="v2.0")

    # assert: the index was read, arm64's digest pulled and copied from, all inside one scoped login
    assert rc == 0
    fetches = [c for c in cli.calls if c[:3] == ["oras", "manifest", "fetch"]]
    # the fetch reads the scope's login file, not the operator's (si#443)
    assert fetches == [["oras", "manifest", "fetch", "--registry-config",
                        str(Path(registry[0]) / "config.json"), PUBLISHED]]
    by_digest = "ghcr.io/owner/firn@sha256:f674"
    assert _pulls(cli) == [["docker", "pull", by_digest]]
    created = [c for c in cli.calls if c[:2] == ["docker", "create"]]
    assert len(created) == 1 and created[0][-2:] == [by_digest, imagefile.NEVER_STARTED]
    scope = registry[0]
    assert scope != str(tmp_path / "operator")
    for call in (fetches[0], _pulls(cli)[0], created[0]):
        assert cli.configs[cli.calls.index(call)] == scope
    assert os.environ["DOCKER_CONFIG"] == str(tmp_path / "operator")
    assert (product / "build/firn-linux-arm64").read_bytes() == b"\x7fELF firn"


def test_tag_takes_a_variant_the_registry_added(product, cli, registry):
    # arrange: a registry may publish `linux/arm64/v8` for a declared `linux/arm64`, as missing_platforms reads
    cli.index = _INDEX_BOTH.replace('"architecture": "arm64", "os": "linux"',
                                    '"architecture": "arm64", "os": "linux", "variant": "v8"')

    # act
    rc = imagefile.extract(name="firn-image", file="firn-arm64", inside="/firn", tag="v2.0")

    # assert
    assert rc == 0
    assert _pulls(cli) == [["docker", "pull", "ghcr.io/owner/firn@sha256:f674"]]


def test_tag_refuses_a_tag_the_registry_does_not_serve(product, cli, registry, capsys):
    # arrange
    cli.index = None

    # act
    rc = imagefile.extract(name="firn-image", file="firn-arm64", inside="/firn", tag="v2.0")

    # assert: both causes, oras's own words, the GitHub token as the way to read - never "no index"
    err = capsys.readouterr().err
    assert rc == 1
    assert f"{PUBLISHED} could not be read from the registry" in err
    assert "not found" in err
    assert "not published" in err and "may not read it" in err
    assert "GITHUB_TOKEN" in err
    assert "index" not in err
    assert _pulls(cli) == []
    assert not [c for c in cli.calls if c[:2] == ["docker", "create"]]


def test_a_read_asks_for_read_access_only(product, cli, registry, monkeypatch, capsys):
    # arrange: si#1276 - in a workflow the advice for a copy named `packages: write`, which a read never needs
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    scopes: list = []
    monkeypatch.setattr(githubpackages, "docker_login", lambda registry, **kw: scopes.append(kw.get("scopes")))
    cli.index = None

    # act
    rc = imagefile.extract(name="firn-image", file="firn-arm64", inside="/firn", tag="v2.0")

    # assert: the login is asked for a read, and the refusal names the read permission and role
    err = capsys.readouterr().err
    assert rc == 1
    assert scopes == [("read:packages",)]
    assert "`permissions: packages: read`" in err and "role Read" in err
    assert "write" not in err


def test_a_failed_fetch_from_a_foreign_registry_names_docker_login(product, cli, registry, monkeypatch, capsys):
    # arrange: a 401 and an absent tag look alike from here, so both causes are named
    monkeypatch.setattr(docker, "has_stored_login", lambda host: True)
    cli.index = None

    # act
    rc = imagefile.extract(name="elsewhere", file="firn-arm64", inside="/firn", tag="v2.0")

    # assert
    err = capsys.readouterr().err
    assert rc == 1
    assert "not published" in err and "may not read it" in err
    assert "if the registry needs a login: `docker login registry.example.com`" in err
    assert _pulls(cli) == []


def test_tag_refuses_an_index_without_the_platform(product, cli, registry, capsys):
    # arrange
    cli.index = _INDEX_AMD64_ONLY

    # act
    rc = imagefile.extract(name="firn-image", file="firn-arm64", inside="/firn", tag="v2.0")

    # assert
    err = capsys.readouterr().err
    assert rc == 1
    assert PUBLISHED in err and "linux/arm64" in err
    assert "its index carries linux/amd64" in err
    assert _pulls(cli) == []


def test_tag_pulls_a_single_manifest_whose_config_is_the_platform(product, cli, registry):
    """si#1168: a one-platform `platforms:` image is published as a bare manifest, no index; its config says
    which platform it is, and it is pulled by the digest the registry serves for the tag."""
    # arrange
    cli.index = _SINGLE_MANIFEST

    # act
    rc = imagefile.extract(name="firn-image", file="firn-arm64", inside="/firn", tag="v2.0")

    # assert
    assert rc == 0
    config = str(Path(registry[0]) / "config.json")
    reads = [c for c in cli.calls if c[:1] == ["oras"]]
    assert reads[1:] == [["oras", "manifest", "fetch", "--registry-config", config, "--descriptor", PUBLISHED],
                         ["oras", "manifest", "fetch-config", "--registry-config", config,
                          "ghcr.io/owner/firn@sha256:5eed"]]
    assert _pulls(cli) == [["docker", "pull", "ghcr.io/owner/firn@sha256:5eed"]]


def test_tag_that_moves_between_reads_is_placed_and_pulled_by_one_digest(product, cli, registry):
    """The tag is read once for its digest; the platform and the pull are that digest's, whatever the tag
    serves by the time the config is read."""
    # arrange: by now the tag serves an amd64 image; the digest read first is still the arm64 one
    cli.index = _SINGLE_MANIFEST
    cli.moved_config = '{"architecture": "amd64", "os": "linux"}'

    # act
    rc = imagefile.extract(name="firn-image", file="firn-arm64", inside="/firn", tag="v2.0")

    # assert
    assert rc == 0
    assert _pulls(cli) == [["docker", "pull", "ghcr.io/owner/firn@sha256:5eed"]]


def test_tag_refuses_a_single_manifest_of_another_platform(product, cli, registry, capsys):
    # arrange
    cli.index = _SINGLE_MANIFEST
    cli.config = '{"architecture": "amd64", "os": "linux"}'

    # act
    rc = imagefile.extract(name="firn-image", file="firn-arm64", inside="/firn", tag="v2.0")

    # assert
    err = capsys.readouterr().err
    assert rc == 1
    assert f"{PUBLISHED} is published as a single linux/amd64 manifest, not for linux/arm64" in err
    assert _pulls(cli) == []


@pytest.mark.parametrize("broken, said", [
    ("config", "its config could not be read"),
    ("descriptor", "its digest could not be read"),
    ("unplatformed", "its config names no platform"),
])
def test_tag_refuses_a_single_manifest_it_cannot_place(product, cli, registry, capsys, broken, said):
    """A failed read is not a platform: it never turns into a pull of whatever the tag serves."""
    # arrange
    cli.index = _SINGLE_MANIFEST
    if broken == "config":
        cli.config = None
    if broken == "descriptor":
        cli.descriptor = None
    if broken == "unplatformed":
        cli.config = '{"rootfs": {}}'

    # act
    rc = imagefile.extract(name="firn-image", file="firn-arm64", inside="/firn", tag="v2.0")

    # assert
    err = capsys.readouterr().err
    assert rc == 1
    assert PUBLISHED in err and said in err
    assert _pulls(cli) == []


def test_tag_reads_a_foreign_registry_without_a_stored_login(product, cli, registry, monkeypatch):
    # arrange: no credential for the host - a public image pulls anonymously, so nothing refuses before trying
    monkeypatch.setattr(docker, "has_stored_login", lambda host: False)

    # act
    rc = imagefile.extract(name="elsewhere", file="firn-arm64", inside="/firn", tag="v2.0")

    # assert: no GitHub token minted for it, and the registry was asked
    assert rc == 0
    assert registry == []
    assert ["oras", "manifest", "fetch", "--registry-config", str(imagefile.docker_config_file()),
            "registry.example.com/team/firn:v2.0"] in cli.calls
    assert _pulls(cli) == [["docker", "pull", "registry.example.com/team/firn@sha256:f674"]]


def test_tag_reads_github_packages_anonymously_without_a_token(product, cli, registry, monkeypatch, tmp_path):
    # arrange: no GITHUB_TOKEN and no `gh` - a public package still pulls without one
    def _no_token(registry, **kw):
        raise githubpackages.PackageError("no GitHub token: GITHUB_TOKEN is not set")

    monkeypatch.setattr(githubpackages, "docker_login", _no_token)

    # act
    rc = imagefile.extract(name="firn-image", file="firn-arm64", inside="/firn", tag="v2.0")

    # assert: fetched and pulled anyway, inside a scope rather than the operator's config
    assert rc == 0
    assert _pulls(cli) == [["docker", "pull", "ghcr.io/owner/firn@sha256:f674"]]
    assert cli.configs[cli.calls.index(_pulls(cli)[0])] not in (None, str(tmp_path / "operator"))


def test_tag_pulls_from_a_foreign_registry_with_the_operators_login(product, cli, registry, monkeypatch, tmp_path):
    # arrange: a stored login lives in the operator's config, which a scope would leave behind

    # act
    rc = imagefile.extract(name="elsewhere", file="firn-arm64", inside="/firn", tag="v2.0")

    # assert
    assert rc == 0
    assert registry == []
    assert _pulls(cli) == [["docker", "pull", "registry.example.com/team/firn@sha256:f674"]]
    assert cli.configs[cli.calls.index(_pulls(cli)[0])] == str(tmp_path / "operator")


# --- test:file: the bare file, run in a pinned libc-free container -------------------------------------

_BYTES = b"\x7fELF firn arm64"


class _Docker:
    """The command line for `check`: `docker run` answers `answer` (rc, out, err), or a Result that timed
    out when `answer` is None (si#653: what `run` returns past its limit); every call is recorded with its keyword arguments."""

    def __init__(self):
        self.calls: list[tuple[list[str], dict]] = []
        self.answer: tuple[int, str, str] | None = (0, "firn v1.0.0\n", "")
        self.pulled: tuple[int, str, str] | None = (0, "", "")

    def run(self, argv, **kwargs) -> Result:
        argv = list(argv)
        self.calls.append((argv, kwargs))
        if argv[:2] == ["docker", "run"]:
            if self.answer is None:
                return Result(rc=-9, out="", err="", timed_out=True)
            rc, out, err = self.answer
            return Result(rc=rc, out=out, err=err)
        if argv[:2] == ["docker", "pull"]:
            if self.pulled is None:
                return Result(rc=-9, out="", err="", timed_out=True)
            rc, out, err = self.pulled
            return Result(rc=rc, out=out, err=err)
        return Result(rc=0, out="", err="")

    def runs(self) -> list[tuple[list[str], dict]]:
        return [(argv, kw) for argv, kw in self.calls if argv[:2] == ["docker", "run"]]


@pytest.fixture
def box(product, monkeypatch):
    """The arm64 file `build:image-file` wrote, a test result to record into, and a recorded docker."""
    (product / "build").mkdir()
    (product / "build/firn-linux-arm64").write_bytes(_BYTES)
    text = (product / "demo.yaml").read_text(encoding="utf-8")
    (product / "demo.yaml").write_text(
        text + "  firn-checked: { kind: test-result, path: build/test/firn.json }\n", encoding="utf-8")
    fake = _Docker()
    monkeypatch.setattr(imagefile, "run", fake.run)
    monkeypatch.setattr(docker, "run", fake.run)

    def _no_git(root):
        raise AssertionError("a tag was given or none is expected, so git is not asked")

    monkeypatch.setattr(image, "provenance", _no_git)
    return fake


def _record(product) -> dict:
    return json.loads((product / "build/test/firn.json").read_text(encoding="utf-8"))


def test_check_refuses_without_a_timeout(product, box, capsys):
    # arrange: yesterday's green record, which must not outlive the refusal
    stale = product / "build/test/firn.json"
    stale.parent.mkdir(parents=True)
    stale.write_text('{"file": "firn-arm64", "verdict": 0, "runs": []}\n', encoding="utf-8")

    # act
    rc = imagefile.check(file="firn-arm64", argv="--version", tag="v1.0.0", timeout=0, results="firn-checked")

    # assert
    err = capsys.readouterr().err
    assert rc == 1
    assert "timeout" in err
    assert box.calls == []
    assert not stale.exists()


def test_check_runs_the_file_in_the_pinned_image(product, box):
    # act
    rc = imagefile.check(file="firn-arm64", argv="--version 'two words'", expect="firn", timeout=5)

    # assert: the Global Constraints line, for the entry's platform, under a time limit
    assert rc == 0
    [(argv, kwargs)] = box.runs()
    name = argv[argv.index("--name") + 1]
    assert argv == ["docker", "run", "--rm", "-i", "--pull", "never", "--platform", "linux/arm64", "--network", "none",
                    *docker.lifecycle_args(name, "demo"),
                    "-v", f"{product}/build/firn-linux-arm64:/run/file:ro",
                    imagefile.FILE_TEST_IMAGE, "/run/file", "--version", "two words"]
    assert kwargs["timeout"] == 5
    assert imagefile.FILE_TEST_IMAGE.startswith("busybox:1.37.0-musl@sha256:")


def test_check_omits_platform_for_an_entry_without_one(product, box):
    # arrange
    (product / "build/firn").write_bytes(_BYTES)

    # act
    rc = imagefile.check(file="firn-anywhere", argv="--version", timeout=5)

    # assert: the host's platform, by saying none
    assert rc == 0
    [(argv, _)] = box.runs()
    assert "--platform" not in argv


def test_check_feeds_stdin_from_the_product(product, box):
    # arrange
    request = product / "tests/lsp/initialize.json"
    request.parent.mkdir(parents=True)
    request.write_text('{"jsonrpc": "2.0", "method": "initialize"}\n', encoding="utf-8")

    # act
    rc = imagefile.check(file="firn-arm64", argv="lsp", stdin="tests/lsp/initialize.json", timeout=5)

    # assert
    assert rc == 0
    [(_, kwargs)] = box.runs()
    assert kwargs["input_text"] == '{"jsonrpc": "2.0", "method": "initialize"}\n'


def test_check_refuses_stdin_outside_the_product(product, box, capsys):
    # act
    rc = imagefile.check(file="firn-arm64", argv="lsp", stdin="../secrets.json", timeout=5)

    # assert
    err = capsys.readouterr().err
    assert rc == 1
    assert "stdin" in err and "product root" in err
    assert box.runs() == []


def test_check_expands_tag_in_expect(product, box):
    # act
    rc = imagefile.check(file="firn-arm64", argv="--version", expect="firn {tag}", tag="v1.0.0", timeout=5)

    # assert
    assert rc == 0


def test_check_without_tag_expects_the_derived_version(product, box, monkeypatch, capsys):
    # arrange
    monkeypatch.setattr(image, "provenance", lambda root: {image.VERSION_ARG: "v2.0.0"})

    # act
    rc = imagefile.check(file="firn-arm64", argv="--version", expect="firn {tag}", timeout=5)

    # assert: the file printed v1.0.0, and v2.0.0 was expected
    err = capsys.readouterr().err
    assert rc == 1
    assert "firn v2.0.0" in err


def test_check_writes_the_record_naming_the_files_sha256(product, box):
    # act
    rc = imagefile.check(file="firn-arm64", argv="--version", expect="firn", timeout=5, results="firn-checked")

    # assert: the subject si#553 compares with what it uploads
    assert rc == 0
    record = _record(product)
    assert record == {"file": "firn-arm64", "verdict": 0,
                      "runs": [{"reference": "build/firn-linux-arm64",
                                "id": "sha256:" + hashlib.sha256(_BYTES).hexdigest(),
                                "platform": "linux/arm64", "argv": "--version", "expected_rc": 0, "rc": 0,
                                "verdict": 0}]}
    assert results_mod._subjects("firn-checked", record) is not None


def test_a_changed_file_gets_a_new_id(product, box):
    # arrange
    imagefile.check(file="firn-arm64", argv="--version", timeout=5, results="firn-checked")
    before = _record(product)["runs"][0]["id"]
    (product / "build/firn-linux-arm64").write_bytes(_BYTES + b" rebuilt")

    # act
    imagefile.check(file="firn-arm64", argv="--version", timeout=5, results="firn-checked")

    # assert
    after = _record(product)["runs"][0]["id"]
    assert after != before
    assert after == "sha256:" + hashlib.sha256(_BYTES + b" rebuilt").hexdigest()


def test_check_red_on_timeout_removes_the_container(product, box, capsys):
    # arrange
    box.answer = None

    # act
    rc = imagefile.check(file="firn-arm64", argv="lsp", timeout=5, results="firn-checked")

    # assert
    err = capsys.readouterr().err
    assert rc != 0
    assert "no answer within 5 s" in err
    [(argv, _)] = box.runs()
    name = argv[argv.index("--name") + 1]
    assert (["docker", "rm", "-f", name]) in [c for c, _ in box.calls]
    assert _record(product)["verdict"] != 0


def test_check_red_writes_the_record(product, box):
    # arrange
    box.answer = (3, "", "boom")

    # act
    rc = imagefile.check(file="firn-arm64", argv="--version", timeout=5, results="firn-checked")

    # assert
    assert rc == 3
    record = _record(product)
    assert record["verdict"] == 3 and record["runs"][0]["rc"] == 3


def test_check_on_a_foreign_platform_without_emulation_carries_the_advice(product, box, capsys):
    # arrange
    box.answer = (1, "", "exec /run/file: exec format error\n")

    # act
    rc = imagefile.check(file="firn-arm64", argv="--version", timeout=5)

    # assert: the register command, in a sentence about a run - not the bake's builder and its `buildx rm`
    err = capsys.readouterr().err
    assert rc == 1
    assert image._emulation_command(["linux/arm64"]) in err
    assert "no emulator for linux/arm64" in err
    assert "builder" not in err and "buildx rm" not in err


def test_check_refuses_a_file_build_image_file_has_not_written(product, box, capsys):
    # act
    rc = imagefile.check(file="firn-amd64", argv="--version", timeout=5)

    # assert
    err = capsys.readouterr().err
    assert rc == 1
    assert "build/firn-linux-amd64" in err and "build:image-file" in err
    assert box.runs() == []


def test_check_feeds_stdin_byte_exact_keeping_crlf(product, box):
    # arrange: LSP framing, whose header lines end in CRLF
    request = product / "tests/lsp/initialize.lsp"
    request.parent.mkdir(parents=True)
    request.write_bytes(b"Content-Length: 2\r\n\r\n{}")

    # act
    rc = imagefile.check(file="firn-arm64", argv="lsp", stdin="tests/lsp/initialize.lsp", timeout=5)

    # assert
    assert rc == 0
    [(_, kwargs)] = box.runs()
    assert kwargs["input_text"] == "Content-Length: 2\r\n\r\n{}"


def test_check_refuses_a_stdin_file_that_is_not_utf8(product, box, capsys):
    # arrange
    request = product / "tests/lsp/latin1.txt"
    request.parent.mkdir(parents=True)
    request.write_bytes(b"caf\xe9\n")

    # act
    rc = imagefile.check(file="firn-arm64", argv="lsp", stdin="tests/lsp/latin1.txt", timeout=5)

    # assert
    err = capsys.readouterr().err
    assert rc == 1
    assert "tests/lsp/latin1.txt" in err and "UTF-8" in err
    assert box.runs() == []


def test_check_pulls_the_test_image_for_the_platform_before_the_timed_run(product, box):
    # act
    rc = imagefile.check(file="firn-arm64", argv="--version", timeout=5)

    # assert: the pull is not inside the time limit, and it pulls the entry's platform
    assert rc == 0
    pulls = [i for i, (argv, _) in enumerate(box.calls) if argv[:2] == ["docker", "pull"]]
    runs = [i for i, (argv, _) in enumerate(box.calls) if argv[:2] == ["docker", "run"]]
    assert len(pulls) == 1 and pulls[0] < runs[0]
    assert box.calls[pulls[0]][0] == ["docker", "pull", "--platform", "linux/arm64", imagefile.FILE_TEST_IMAGE]
    assert box.calls[pulls[0]][1]["timeout"] == imagefile.PULL_TIMEOUT == 300


def test_check_pulls_without_platform_for_a_host_run(product, box):
    # arrange
    (product / "build/firn").write_bytes(_BYTES)

    # act
    imagefile.check(file="firn-anywhere", argv="--version", timeout=5)

    # assert
    assert ["docker", "pull", imagefile.FILE_TEST_IMAGE] in [argv for argv, _ in box.calls]


def test_a_failed_pull_warns_and_the_run_goes_on(product, box, capsys):
    # arrange: the warm-up fails; the daemon may still hold the image, and the run decides
    box.pulled = (1, "", "Error response from daemon: Get \"https://registry-1.docker.io/v2/\": dial tcp: i/o timeout")

    # act
    rc = imagefile.check(file="firn-arm64", argv="--version", expect="firn", timeout=5, results="firn-checked")

    # assert: the pull's own words as a warning, never a timeout of the file, and the timed run reached
    said = capsys.readouterr()
    err = said.out + said.err
    assert rc == 0
    assert "docker pull" in err and "dial tcp: i/o timeout" in err and "whatever the daemon holds" in err
    assert "gave no answer" not in err
    assert len(box.runs()) == 1
    assert _record(product)["verdict"] == 0


def test_a_pull_past_its_limit_warns_and_the_run_goes_on(product, box, capsys):
    # arrange
    box.pulled = None

    # act
    rc = imagefile.check(file="firn-arm64", argv="--version", expect="firn", timeout=5)

    # assert: the limit named is the pull's, not the file's
    said = capsys.readouterr()
    err = said.out + said.err
    assert rc == 0
    assert "docker pull" in err and "no answer within 300 s" in err and "whatever the daemon holds" in err
    assert "gave no answer within 5 s" not in err
    assert len(box.runs()) == 1


def test_expect_on_stderr_is_red_and_says_stdout_was_searched(product, box, capsys):
    """si#1264: the wording `test:host-file` pins against a real run (`test_hostnative.ON_STDERR`), here."""
    box.answer = (0, "something else\n", "2 output files written\n")

    rc = imagefile.check(file="firn-arm64", argv="gen", expect="2 output files", timeout=5, results="firn-checked")

    assert rc == 1
    assert ("build/firn-linux-arm64 exited 0 and did not print what was expected on stdout, the stream `expect:` "
            "searches.\n"
            "  expected to find: 2 output files\n"
            "  found on stderr; `expect:` searches stdout\n"
            "  stdout:\n"
            "    something else\n"
            "  stderr:\n"
            "    2 output files written\n") in capsys.readouterr().err
    assert _record(product)["verdict"] == 1


def test_without_the_image_the_run_is_red_with_dockers_words(product, box, capsys):
    # arrange: the warm-up failed and the daemon holds nothing; `--pull never` keeps the run from pulling
    box.pulled = (1, "", "dial tcp: i/o timeout")
    box.answer = (125, "", "docker: Error response from daemon: No such image: busybox:1.37.0-musl")

    # act
    rc = imagefile.check(file="firn-arm64", argv="--version", timeout=5, results="firn-checked")

    # assert
    err = capsys.readouterr().err
    assert rc == 125
    assert "No such image" in err
    assert _record(product)["verdict"] == 125


# --- oras reads the login docker reads, with or without $HOME (found on ghr-8, PR #557) -----------------
#
# Measured: `env -u HOME oras manifest fetch ...` dies with "failed to get user home directory: $HOME is
# not defined" before it asks the registry, where docker falls back to the passwd entry. The self-build
# job runs the suite without HOME, so every `tag:` read from a registry that is not GitHub's failed there.


def test_oras_is_pointed_at_docker_config_from_docker_config_env(monkeypatch, tmp_path):
    monkeypatch.setenv("DOCKER_CONFIG", str(tmp_path / "cfg"))
    monkeypatch.delenv("HOME", raising=False)

    assert imagefile.docker_config_file() == tmp_path / "cfg" / "config.json"


def test_oras_is_pointed_at_the_home_docker_would_use(monkeypatch, tmp_path):
    monkeypatch.delenv("DOCKER_CONFIG", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))

    assert imagefile.docker_config_file() == tmp_path / ".docker" / "config.json"


def test_without_home_oras_gets_the_passwd_home_as_docker_does(monkeypatch):
    import pwd
    monkeypatch.delenv("DOCKER_CONFIG", raising=False)
    monkeypatch.delenv("HOME", raising=False)

    expected = Path(pwd.getpwuid(os.getuid()).pw_dir) / ".docker" / "config.json"
    assert imagefile.docker_config_file() == expected


def test_the_fetch_names_the_registry_config(product, cli, registry, monkeypatch, tmp_path):
    monkeypatch.setattr(docker, "has_stored_login", lambda host: False)
    monkeypatch.delenv("HOME", raising=False)

    imagefile.extract(name="elsewhere", file="firn-arm64", inside="/firn", tag="v2.0")

    fetch = next(c for c in cli.calls if c[:3] == ["oras", "manifest", "fetch"])
    assert fetch[3:5] == ["--registry-config", str(imagefile.docker_config_file())]
