"""`build:vsix-pack` (si#549): the extension is packaged in the pinned node image, at the version the tag names.

The assertions are over the LINES, because the lines are the decisions: which image, which version, that no
token and no stdin reaches the container. Nothing here needs a docker daemon: `run_container` is replaced
by a recorder that writes the file a real `vsce package --out` would. What this cannot show is that vsce
produces a valid package, which is `test:vsix`'s job on the real file.
"""
import json
from types import SimpleNamespace

import pytest

from simplon.manifest import context
from simplon.manifest.context import ProductContext
from simplon.tasks import vsix

_DIGEST = "a" * 64

_MANIFEST = f"""
product: demo
words: 2
artifacts:
  ext:
    kind: vsix
    path: build/ext.vsix
    image: node:22.12.0@sha256:{_DIGEST}
    extension: src/ext
  full:
    kind: vsix
    path: build/full.vsix
    image: node:22.12.0@sha256:{_DIGEST}
    extension: src/ext
    readme: LISTING.md
    beside: [LICENSE]
  nolicence:
    kind: vsix
    path: build/nolicence.vsix
    image: node:22.12.0@sha256:{_DIGEST}
    extension: src/ext
    beside: [NOTICE]
  nolisting:
    kind: vsix
    path: build/nolisting.vsix
    image: node:22.12.0@sha256:{_DIGEST}
    extension: src/ext
    readme: LISTING.md
  floating:
    kind: vsix
    path: build/floating.vsix
    image: node:latest
    extension: src/ext
  elsewhere:
    kind: vsix
    path: out/elsewhere.vsix
    image: node:22.12.0@sha256:{_DIGEST}
    extension: src/ext
  inplace:
    kind: vsix
    path: build/inplace.vsix
    image: node:22.12.0@sha256:{_DIGEST}
    extension: src/ext
    beside: [src/ext/LICENSE]
  climbing:
    kind: vsix
    path: build/climbing.vsix
    image: node:22.12.0@sha256:{_DIGEST}
    extension: src/ext
    readme: ../../LISTING.md
  absolute:
    kind: vsix
    path: build/absolute.vsix
    image: node:22.12.0@sha256:{_DIGEST}
    extension: src/ext
    beside: [/etc/hostname]
  upward:
    kind: vsix
    path: build/upward.vsix
    image: node:22.12.0@sha256:{_DIGEST}
    extension: src/ext
    beside: [../outside/SECRET]
  linked:
    kind: vsix
    path: build/linked.vsix
    image: node:22.12.0@sha256:{_DIGEST}
    extension: src/ext
    beside: [SECRET]
  linkeddir:
    kind: vsix
    path: build/linkeddir.vsix
    image: node:22.12.0@sha256:{_DIGEST}
    extension: src/ext
    beside: [vendor/SECRET]
  mixed:
    kind: vsix
    path: build/mixed.vsix
    image: node:22.12.0@sha256:{_DIGEST}
    extension: src/ext
    beside: [LICENSE, SECRET]
  linkedext:
    kind: vsix
    path: build/linkedext.vsix
    image: node:22.12.0@sha256:{_DIGEST}
    extension: src/linked
    beside: [LICENSE]
"""

_PACKAGE = {"name": "firn", "publisher": "zwyssig", "version": "0.0.0-dev"}


@pytest.fixture
def product(tmp_path, monkeypatch):
    (tmp_path / "demo.yaml").write_text(_MANIFEST, encoding="utf-8")
    monkeypatch.setattr(context, "_current", ProductContext("demo", tmp_path, tmp_path / "demo.yaml"))
    (tmp_path / "src" / "ext").mkdir(parents=True)
    (tmp_path / "src" / "ext" / "package.json").write_text(json.dumps(_PACKAGE), encoding="utf-8")
    (tmp_path / "LICENSE").write_text("MIT", encoding="utf-8")
    monkeypatch.setattr(vsix.docker, "ensure_docker", lambda: None)
    monkeypatch.setattr(vsix.docker, "user_args", lambda: ["-u", "1000:1000"])
    return tmp_path


def _recorder(monkeypatch, product, *, writes=True, installs_vsce=True, rc_of=lambda line: 0):
    seen: list[list[str]] = []

    def _run(line, name, **kw):
        seen.append(list(line))
        if line[-2:] == ["npm", "ci"] and installs_vsce and rc_of(line) == 0:
            vsce = product / "src/ext/node_modules/.bin/vsce"
            vsce.parent.mkdir(parents=True, exist_ok=True)
            vsce.write_text("", encoding="utf-8")
        if "--out" in line and writes and rc_of(line) == 0:
            target = product / line[line.index("--out") + 1].removeprefix("/work/")
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(b"PK")
        return SimpleNamespace(rc=rc_of(line))

    monkeypatch.setattr(vsix.docker, "run_container", _run)
    return seen


@pytest.fixture
def lines(monkeypatch, product):
    return _recorder(monkeypatch, product)


@pytest.fixture
def lines_writing_nothing(monkeypatch, product):
    return _recorder(monkeypatch, product, writes=False)


@pytest.fixture
def lines_failing(monkeypatch, product):
    return _recorder(monkeypatch, product, rc_of=lambda line: 3 if "vsce" in line else 0)


def _said(capsys):
    seen = capsys.readouterr()
    return seen.out + seen.err


def test_pack_runs_npm_ci_then_the_pinned_vsce_with_the_stamped_version(lines):
    assert vsix.pack("ext", tag="v0.21.0") == 0
    ci, package = lines
    assert ci[-2:] == ["npm", "ci"]
    assert package[package.index("vsce"):][:4] == ["vsce", "package", "0.21.0", "--no-update-package-json"]
    assert "--no-install" in package
    assert package[package.index("--out") + 1] == "/work/build/ext.vsix"


def test_pack_without_a_tag_stamps_the_committed_version(lines):
    assert vsix.pack("ext") == 0
    assert lines[1][lines[1].index("vsce"):][:3] == ["vsce", "package", "0.0.0-dev"]


def test_pack_never_passes_a_token(lines, monkeypatch):
    monkeypatch.setenv("OVSX_PAT", "RECOGNISABLE")
    vsix.pack("ext", tag="v0.21.0")
    assert not any("OVSX_PAT" in arg or "RECOGNISABLE" in arg for line in lines for arg in line)


def test_node_line_passes_a_named_secret_by_name_only(product, monkeypatch):
    monkeypatch.setenv("OVSX_PAT", "RECOGNISABLE")
    spec = vsix.entry(context.current().manifest_data(), "ext", "build:vsix-pack", param="name")
    line = vsix.node_line(spec, ["npx", "ovsx", "publish"], "release:open-vsx", passes=("OVSX_PAT",), name="n")
    assert line[line.index("OVSX_PAT") - 1] == "-e"
    assert not any("RECOGNISABLE" in arg for arg in line)


def test_pack_never_attaches_stdin(lines):
    vsix.pack("ext", tag="v0.21.0")
    assert all("-i" not in line and "--interactive" not in line for line in lines)


def test_each_line_names_its_own_container(lines):
    vsix.pack("ext", tag="v0.21.0")
    names = [line[line.index("--name") + 1] for line in lines]
    assert len(names) == 2 and names[0] != names[1]


def test_pack_runs_in_the_source_directory_of_the_pinned_image(lines):
    vsix.pack("ext", tag="v0.21.0")
    assert all(f"node:22.12.0@sha256:{_DIGEST}" in line for line in lines)
    assert all("/work/src/ext" in line for line in lines)


def test_pack_copies_beside_files_next_to_package_json(lines, product):
    (product / "src" / "ext" / "LISTING.md").write_text("# listing", encoding="utf-8")
    assert vsix.pack("full", tag="v0.21.0") == 0
    assert (product / "src" / "ext" / "LICENSE").read_text(encoding="utf-8") == "MIT"


def test_pack_passes_the_readme_when_the_entry_names_one(lines, product):
    (product / "src" / "ext" / "LISTING.md").write_text("# listing", encoding="utf-8")
    vsix.pack("full", tag="v0.21.0")
    package = lines[1]
    assert package[package.index("--readme-path") + 1] == "LISTING.md"


def test_pack_without_a_readme_passes_no_readme_path(lines):
    vsix.pack("ext", tag="v0.21.0")
    assert "--readme-path" not in lines[1]


def test_pack_refuses_a_missing_beside_file_naming_it(lines, capsys):
    assert vsix.pack("nolicence", tag="v0.21.0") == 1
    said = _said(capsys)
    assert "NOTICE" in said and "stdin" in said
    assert lines == []


def test_pack_refuses_a_missing_readme_naming_the_listing(lines, capsys):
    assert vsix.pack("nolisting", tag="v0.21.0") == 1
    said = _said(capsys)
    assert "LISTING.md" in said and "the page the listing shows" in said
    assert lines == []


@pytest.mark.parametrize("tag", ["v0.21", "v0.21.0 "])
def test_pack_refuses_a_near_miss_tag_before_docker(lines, capsys, tag):
    assert vsix.pack("ext", tag=tag) == 1
    assert "is no release tag vX.Y.Z" in _said(capsys)
    assert lines == []


def test_pack_refuses_an_unpinned_image(lines, capsys):
    assert vsix.pack("floating", tag="v0.21.0") == 1
    assert "node:latest" in _said(capsys)
    assert lines == []


def test_pack_refuses_a_path_outside_the_output_root(lines, capsys):
    assert vsix.pack("elsewhere", tag="v0.21.0") == 1
    assert "not inside the output root" in _said(capsys)
    assert lines == []


def test_pack_refuses_an_undeclared_artifact(lines, capsys):
    assert vsix.pack("nope", tag="v0.21.0") == 1
    assert "no artifact 'nope'" in _said(capsys)
    assert lines == []


def test_pack_that_wrote_nothing_is_red(lines_writing_nothing, capsys):
    assert vsix.pack("ext", tag="v0.21.0") == 1
    assert "a pack that made nothing is not a pack" in _said(capsys)


def test_pack_removes_an_earlier_vsix_first(monkeypatch, product, capsys):
    stale = product / "build" / "ext.vsix"
    stale.parent.mkdir()
    stale.write_bytes(b"old")
    _recorder(monkeypatch, product, writes=False)
    assert vsix.pack("ext", tag="v0.21.0") == 1
    assert not stale.exists()


def test_a_failed_vsce_names_the_closed_stdin(lines_failing, capsys):
    assert vsix.pack("ext", tag="v0.21.0") == 3
    said = _said(capsys)
    assert "stdin" in said and "closed" in said


def test_a_failed_npm_ci_stops_before_vsce(monkeypatch, product, capsys):
    seen = _recorder(monkeypatch, product, rc_of=lambda line: 4 if "ci" in line else 0)
    assert vsix.pack("ext", tag="v0.21.0") == 4
    assert len(seen) == 1


def test_a_failed_npm_ci_does_not_blame_the_closed_stdin(monkeypatch, product, capsys):
    _recorder(monkeypatch, product, rc_of=lambda line: 4 if "ci" in line else 0)
    assert vsix.pack("ext", tag="v0.21.0") == 4
    said = _said(capsys)
    assert "npm ci failed with 4" in said and "stdin" not in said


def test_a_tree_another_uid_owns_is_refused_once_before_any_container(monkeypatch, product, lines, capsys):
    monkeypatch.setattr(vsix.docker, "ownership_fault", lambda paths, root: "build/ is owned by uid 1234")
    assert vsix.pack("ext", tag="v0.21.0") == 1
    said = _said(capsys)
    assert "build/ is owned by uid 1234; nothing was packaged" in said
    assert "failed with" not in said and "stdin" not in said
    assert lines == []


def test_a_missing_vsce_names_the_devdependency(monkeypatch, product, capsys):
    seen = _recorder(monkeypatch, product, installs_vsce=False)
    assert vsix.pack("ext", tag="v0.21.0") == 1
    said = _said(capsys)
    assert "@vscode/vsce" in said and "devDependencies" in said
    assert len(seen) == 1


def test_a_beside_file_already_beside_package_json_is_left_in_place(lines, product):
    (product / "src" / "ext" / "LICENSE").write_text("MIT", encoding="utf-8")
    assert vsix.pack("inplace", tag="v0.21.0") == 0
    assert (product / "src" / "ext" / "LICENSE").read_text(encoding="utf-8") == "MIT"


def test_a_readme_that_climbs_out_of_the_extension_is_refused(lines, product, capsys):
    (product / "LISTING.md").write_text("# listing", encoding="utf-8")
    assert vsix.pack("climbing", tag="v0.21.0") == 1
    said = _said(capsys)
    assert "`readme:` of the vsix entry" in said and "the extension directory" in said
    assert lines == []


# si#943: a `beside:` file is copied into the package `release:open-vsx` publishes, so one that names
# anything outside the checkout would publish a host file. Each refusal below happens before docker runs
# and before anything lands beside package.json.

def _outside(product):
    outside = product.parent / "outside"
    outside.mkdir(exist_ok=True)
    (outside / "SECRET").write_text("host secret", encoding="utf-8")
    return outside


@pytest.mark.parametrize("name, said_part", [("absolute", "must be relative"), ("upward", "'..'")])
def test_a_beside_path_that_leaves_the_product_root_is_refused(lines, product, capsys, name, said_part):
    _outside(product)
    assert vsix.pack(name, tag="v0.21.0") == 1
    said = _said(capsys)
    assert "`beside:` of the vsix entry" in said and said_part in said
    assert lines == []
    assert sorted(p.name for p in (product / "src" / "ext").iterdir()) == ["package.json"]


def test_a_beside_symlink_to_a_file_outside_the_checkout_is_refused(lines, product, capsys):
    (product / "SECRET").symlink_to(_outside(product) / "SECRET")
    assert vsix.pack("linked", tag="v0.21.0") == 1
    said = _said(capsys)
    assert "SECRET" in said and "symlink" in said
    assert lines == []
    assert not (product / "src" / "ext" / "SECRET").exists()


def test_a_beside_file_under_a_symlinked_directory_outside_the_checkout_is_refused(lines, product, capsys):
    (product / "vendor").symlink_to(_outside(product), target_is_directory=True)
    assert vsix.pack("linkeddir", tag="v0.21.0") == 1
    said = _said(capsys)
    assert "vendor/SECRET" in said and "outside the product root" in said
    assert lines == []
    assert not (product / "src" / "ext" / "SECRET").exists()


def test_a_symlink_beside_package_json_is_not_written_through(lines, product, capsys):
    # The destination half: `copyfile` follows a symlink at its destination, so a link already standing
    # where the copy goes would write the licence over whatever file it points at.
    outside = _outside(product)
    (product / "src" / "ext" / "LICENSE").symlink_to(outside / "SECRET")
    (product / "src" / "ext" / "LISTING.md").write_text("# listing", encoding="utf-8")
    assert vsix.pack("full", tag="v0.21.0") == 1
    said = _said(capsys)
    assert "src/ext/LICENSE" in said and "symlink" in said
    assert lines == []
    assert (outside / "SECRET").read_text(encoding="utf-8") == "host secret"


def test_a_refused_beside_entry_leaves_the_good_ones_uncopied(lines, product, capsys):
    (product / "SECRET").symlink_to(_outside(product) / "SECRET")
    assert vsix.pack("mixed", tag="v0.21.0") == 1
    assert "SECRET" in _said(capsys)
    assert lines == []
    assert sorted(p.name for p in (product / "src" / "ext").iterdir()) == ["package.json"]


def test_a_beside_copy_into_an_extension_directory_outside_the_checkout_is_refused(lines, product, capsys):
    # The write side one level up: `extension:` itself is a symlinked directory, so the final component
    # of the copy's destination is a plain name and the copy would land outside the product root.
    outside = _outside(product)
    (outside / "package.json").write_text(json.dumps(_PACKAGE), encoding="utf-8")
    (product / "src" / "linked").symlink_to(outside, target_is_directory=True)
    assert vsix.pack("linkedext", tag="v0.21.0") == 1
    said = _said(capsys)
    assert "src/linked" in said and "outside the product root" in said
    assert lines == []
    assert not (outside / "LICENSE").exists()
