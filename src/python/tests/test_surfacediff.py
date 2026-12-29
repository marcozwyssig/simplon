"""`release:notes`' "check these" list: the promised Python surface between two refs (si#1062).

WHAT IS UNDER TEST. `surfacediff.diff` reads `surface.LIBRARY` at both refs, diffs the public top-level
names of every promised module with `ast`, and keeps only what a caller can break on: a removed name, a
return annotation that changed, an existing parameter that changed, a new required parameter. Purely
additive changes are not listed. Three outcomes, each its own value, because an empty list must mean
"nothing changed" and never "could not look" (CLAUDE.md, the recurring defect): `Diff`, `Absent` (this
repository carries no promised surface) and `Unknown` (it does, and the diff could not be computed).

THE REPOSITORIES ARE REAL, the same way `test_tasks_releasenotes.py` builds them, and one test reads this
repository's own v0.53.0 and v0.54.0 tags: si#889's change is the case the list exists for. Those tags are
present wherever the suite runs from a full clone (both CI suite jobs check out with `fetch-depth: 0`); a
shallow clone skips that test, as `test_version_source.py` does with its own tag test.

AAA throughout, per the house convention.
"""
from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from simplon.manifest import context
from simplon.tasks import releasenotes, surfacediff

from conftest import ROOT


def _git(root: Path, *args: str) -> str:
    out = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, check=True)
    return out.stdout


def _repo(tmp_path: Path) -> Path:
    root = tmp_path / "kernel"
    root.mkdir()
    _git(root, "init", "-q", "-b", "main")
    _git(root, "config", "user.email", "guard@example.com")
    _git(root, "config", "user.name", "The Guard")
    _git(root, "config", "commit.gpgsign", "false")
    return root


def _tree(root: Path, files: dict[str, str], subject: str, tag: str = "") -> None:
    """Replace the package with `files` (paths under `src/simplon/`), commit, optionally tag."""
    pkg = root / "src" / "simplon"
    if pkg.exists():
        _git(root, "rm", "-rq", "src")
    for rel, text in files.items():
        path = pkg / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "--allow-empty", "-m", subject)
    if tag:
        _git(root, "tag", tag)


def _surface(*modules: str) -> str:
    return "LIBRARY = frozenset({" + ", ".join(repr(m) for m in modules) + "})\n"


BEFORE = {
    "cli/surface.py": _surface("adapters.vm", "adapters.gone"),
    "adapters/vm.py": (
        "from simplon.kernel.steps import Refused\n"
        "def parse(text: str) -> tuple[int, int] | None: ...\n"
        "def warn() -> tuple[str, ...]: ...\n"
        "def grow(a: int) -> int: ...\n"
        "def strict(a: int, b: str = '') -> int: ...\n"
        "def same(a: int) -> int: ...\n"
        "class Size:\n"
        "    cpu: int\n"
        "    mem: int = 0\n"
        "    def text(self) -> str: ...\n"
        "def _private(a: int) -> int: ...\n"
        "LIMIT = 3\n"),
    "adapters/gone.py": "def anything() -> None: ...\n",
    "kernel/steps.py": "class Refused(ValueError): ...\n",
}


def test_removed_and_changed_names_are_listed_and_additive_ones_are_not(tmp_path):
    # arrange
    root = _repo(tmp_path)
    _tree(root, BEFORE, "before", tag="v0.1.0")
    after = dict(BEFORE)
    after["adapters/vm.py"] = (
        # `Refused` moves into this module: still importable here, so not a removal
        "class Refused(ValueError): ...\n"
        "def parse(text: str, profile: str = 'default') -> 'Size | None': ...\n"
        "def grow(a: int, b: int = 0) -> int: ...\n"
        "def strict(a: int, b: str, c: int) -> int: ...\n"
        "def same(a: int) -> int: ...\n"
        "def added(x: int) -> int: ...\n"
        "class Size:\n"
        "    cpu: int\n"
        "    mem: int = 0\n"
        "    disk: int = 0\n"
        "    def text(self) -> str: ...\n"
        "def _private(a: str) -> str: ...\n")
    del after["kernel/steps.py"]
    after["cli/surface.py"] = _surface("adapters.vm")
    del after["adapters/gone.py"]
    _tree(root, after, "after")

    # act
    got = surfacediff.diff(root, "v0.1.0", "HEAD")

    # assert
    assert isinstance(got, surfacediff.Diff)
    listed = {change.name: change.what for change in got.changes}
    assert set(listed) == {"simplon.adapters.vm.parse", "simplon.adapters.vm.warn",
                           "simplon.adapters.vm.strict", "simplon.adapters.vm.LIMIT",
                           "simplon.adapters.gone"}
    assert any("returns `Size | None`, was `tuple[int, int] | None`" in w for w in listed["simplon.adapters.vm.parse"])
    assert listed["simplon.adapters.vm.warn"] == ("removed",)
    assert any("lost its default" in w and "`b`" in w for w in listed["simplon.adapters.vm.strict"])
    assert any("new required parameter `c`" in w for w in listed["simplon.adapters.vm.strict"])
    assert listed["simplon.adapters.gone"] == ("module removed",)
    assert got.unread == ()


def test_nothing_changed_is_an_empty_diff_and_says_so(tmp_path):
    # arrange
    root = _repo(tmp_path)
    _tree(root, BEFORE, "before", tag="v0.1.0")
    _tree(root, BEFORE, "unchanged")

    # act
    got = surfacediff.diff(root, "v0.1.0", "HEAD")
    said = surfacediff.lines(got)

    # assert
    assert isinstance(got, surfacediff.Diff) and got.changes == () and got.unread == ()
    assert said == [("ok", "promised Python surface v0.1.0..HEAD: no removed or changed name "
                           "(additive changes are not listed)")]


def test_a_package_that_moved_between_the_two_refs_is_compared_where_it_stood_at_each(tmp_path):
    """si#1366: `src/simplon` became `src/python/simplon`, and the release after it compares across the move."""
    # arrange
    root = _repo(tmp_path)
    _tree(root, BEFORE, "before", tag="v0.1.0")
    after = dict(BEFORE)
    after["adapters/vm.py"] = BEFORE["adapters/vm.py"].replace("def warn() -> tuple[str, ...]: ...\n", "")
    _tree(root, after, "after")
    (root / "src" / "python").mkdir()
    _git(root, "mv", "src/simplon", "src/python/simplon")
    _git(root, "commit", "-q", "-m", "moved")

    # act
    got = surfacediff.diff(root, "v0.1.0", "HEAD")

    # assert
    assert got == surfacediff.Diff("v0.1.0", "HEAD", (surfacediff.Change("simplon.adapters.vm.warn", ("removed",)),), ())


def test_an_earlier_ref_without_a_surface_file_is_unknown(tmp_path):
    # arrange
    root = _repo(tmp_path)
    _git(root, "commit", "-q", "--allow-empty", "-m", "nothing yet")
    _git(root, "tag", "v0.1.0")
    _tree(root, BEFORE, "after")

    # act
    got = surfacediff.diff(root, "v0.1.0", "HEAD")

    # assert
    assert got == surfacediff.Unknown("no simplon/cli/surface.py tracked at v0.1.0")


def test_no_earlier_tag_is_unknown_not_an_empty_list(tmp_path):
    # arrange
    root = _repo(tmp_path)
    _tree(root, BEFORE, "first")

    # act
    got = surfacediff.diff(root, "", "HEAD")

    # assert
    assert isinstance(got, surfacediff.Unknown)
    assert "no earlier vX.Y.Z tag" in got.reason
    assert surfacediff.lines(got)[0][0] == "warn"
    assert "this is not \"nothing changed\"" in surfacediff.lines(got)[0][1]


def test_a_repository_without_a_promised_surface_is_absent_not_unknown(tmp_path):
    # arrange
    root = _repo(tmp_path)
    (root / "app.py").write_text("x = 1\n", encoding="utf-8")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "a product")
    _git(root, "tag", "v0.1.0")

    # act
    got = surfacediff.diff(root, "v0.1.0", "HEAD")

    # assert
    assert isinstance(got, surfacediff.Absent)
    assert surfacediff.lines(got) == [("info", "no promised Python surface here (no simplon/cli/surface.py "
                                               "tracked at HEAD): no surface list")]


def test_a_module_that_does_not_parse_is_named_as_unread_beside_the_list(tmp_path):
    # arrange
    root = _repo(tmp_path)
    _tree(root, BEFORE, "before", tag="v0.1.0")
    after = dict(BEFORE)
    after["adapters/gone.py"] = "def broken(:\n"
    _tree(root, after, "after")

    # act
    got = surfacediff.diff(root, "v0.1.0", "HEAD")
    said = surfacediff.lines(got)

    # assert
    assert isinstance(got, surfacediff.Diff)
    assert len(got.unread) == 1 and got.unread[0].startswith("adapters.gone at HEAD: does not parse")
    assert ("warn", "could not look at adapters.gone at HEAD: does not parse (line 1)") in said
    # a partial look is never the green "nothing changed"
    assert all(level != "ok" for level, _ in said)
    assert ("warn", "promised Python surface v0.1.0..HEAD: no removed or changed name in the modules that "
                    "could be read") in said


def test_a_surface_file_without_library_is_unknown(tmp_path):
    # arrange
    root = _repo(tmp_path)
    _tree(root, BEFORE, "before", tag="v0.1.0")
    after = dict(BEFORE)
    after["cli/surface.py"] = "PROMISED = frozenset()\n"
    _tree(root, after, "after")

    # act
    got = surfacediff.diff(root, "v0.1.0", "HEAD")

    # assert
    assert isinstance(got, surfacediff.Unknown)
    assert "no `LIBRARY =`" in got.reason


def test_the_0_54_release_lists_si889s_labhost_change():
    """The case the list exists for: si#889 changed `parse_colima_resources`' return type and removed
    `warn_if_vm_underprovisioned`, and the 0.54.0 notes said neither (si#1062)."""
    # arrange: this repository's own tags (see the module head)
    tags = _git(ROOT, "tag", "-l", "v0.53.0", "v0.54.0").split()
    if tags != ["v0.53.0", "v0.54.0"]:
        pytest.skip("needs v0.53.0 and v0.54.0: a shallow clone has no tags (as test_version_source.py)")

    # act
    got = surfacediff.diff(ROOT, "v0.53.0", "v0.54.0")

    # assert
    assert isinstance(got, surfacediff.Diff) and got.unread == ()
    listed = {change.name: change.what for change in got.changes}
    assert listed["simplon.adapters.labhost.warn_if_vm_underprovisioned"] == ("removed",)
    assert listed["simplon.adapters.githubpackages.newest_tag"] == ("removed",)
    assert any("returns `VmSize | None`, was `tuple[int, int, int] | None`" in w
               for w in listed["simplon.adapters.labhost.parse_colima_resources"])
    # a class that moved and stayed importable from its old module is not a removal
    assert "simplon.manifest.context.TaskRefused" not in listed
    # a new keyword with a default is additive
    assert "simplon.adapters.docker.run_container" not in listed


def test_release_notes_prints_the_list_and_keeps_it_out_of_the_notes(tmp_path, monkeypatch, capsys):
    # arrange
    root = _repo(tmp_path)
    _tree(root, BEFORE, "before", tag="v0.1.0")
    after = dict(BEFORE)
    after["adapters/vm.py"] = BEFORE["adapters/vm.py"].replace("def warn() -> tuple[str, ...]: ...\n", "")
    _tree(root, after, "after")
    (root / "sample.yaml").write_text(
        "product: sample\nwords: 2\nartifacts:\n  notes: { kind: release-notes, path: build/notes.md }\n", encoding="utf-8")
    monkeypatch.setattr(context, "_current", context.ProductContext("sample", root, root / "sample.yaml"))

    # act
    rc = releasenotes.write("notes", "v0.2.0")

    # assert
    out = capsys.readouterr().out
    assert rc == 0
    assert "promised Python surface v0.1.0..HEAD: 1 name(s) to check against the notes" in out
    assert "simplon.adapters.vm.warn: removed" in out
    assert "simplon.adapters.vm.warn" not in (root / "build" / "notes.md").read_text(encoding="utf-8")


@pytest.mark.parametrize("old, new, expected", [
    ("def f(a: int) -> int: ...", "def f(b: int) -> int: ...", "parameter `a` removed"),
    ("def f(a: int) -> int: ...", "def f(a: str) -> int: ...", "`a` is `str`, was `int`"),
    ("def f(a: int, b: int) -> int: ...", "def f(b: int, a: int) -> int: ...", "`a` moved from position 1 to 2"),
    ("def f(a: int) -> int: ...", "def f(*, a: int) -> int: ...", "`a` is keyword-only now"),
    ("def f(*args: int) -> int: ...", "def f() -> int: ...", "parameter `*args` removed"),
    ("def f() -> int: ...", "class f: ...", "was a function, is a class"),
    ("class C(tuple): ...", "class C: ...", "no longer a subclass of `tuple`"),
    ("class C:\n    a: int = 0", "class C:\n    a: int", "field `a` lost its default"),
    ("class C:\n    a: int", "class C:\n    a: int\n    b: int", "new required field `b`"),
    ("class C:\n    def m(self, x: int) -> int: ...", "class C:\n    pass", "method `m` removed"),
    ("class C:\n    def m(self, x: int) -> int: ...", "class C:\n    def m(self, x: int) -> str: ...",
     "method `m` returns `str`, was `int`"),
])
def test_each_breaking_shape_is_named(tmp_path, old, new, expected):
    # arrange
    root = _repo(tmp_path)
    _tree(root, {"cli/surface.py": _surface("m"), "m.py": old + "\n"}, "before", tag="v0.1.0")
    _tree(root, {"cli/surface.py": _surface("m"), "m.py": new + "\n"}, "after")

    # act
    got = surfacediff.diff(root, "v0.1.0", "HEAD")

    # assert
    assert isinstance(got, surfacediff.Diff)
    assert [change.name for change in got.changes] == [f"simplon.m.{new.split()[1].split('(')[0].rstrip(':')}"]
    assert any(expected in w for w in got.changes[0].what), got.changes[0].what


def test_quoting_an_annotation_is_no_change(tmp_path):
    # arrange
    root = _repo(tmp_path)
    _tree(root, {"cli/surface.py": _surface("m"), "m.py": "def f(a: 'int') -> 'str | None': ...\n"}, "before",
          tag="v0.1.0")
    _tree(root, {"cli/surface.py": _surface("m"), "m.py": "def f(a: int) -> str | None: ...\n"}, "after")

    # act
    got = surfacediff.diff(root, "v0.1.0", "HEAD")

    # assert
    assert isinstance(got, surfacediff.Diff) and got.changes == ()


def test_a_class_re_exported_by_several_promised_modules_is_listed_once_where_it_is_defined(tmp_path):
    # arrange
    root = _repo(tmp_path)
    reexport = "from simplon.model.command import Command\n"
    _tree(root, {"cli/surface.py": _surface("a", "b", "model.command"), "a.py": reexport, "b.py": reexport,
                 "model/command.py": "class Command:\n    gate: int = 0\n"}, "before", tag="v0.1.0")
    _tree(root, {"cli/surface.py": _surface("a", "b", "model.command"), "a.py": reexport, "b.py": reexport,
                 "model/command.py": "class Command:\n    ci: int = 0\n"}, "after")

    # act
    got = surfacediff.diff(root, "v0.1.0", "HEAD")

    # assert
    assert isinstance(got, surfacediff.Diff)
    assert got.changes == (surfacediff.Change(
        "simplon.model.command.Command (also importable from simplon.a, simplon.b)", ("field `gate` removed",)),)


def test_the_spelled_surface_path_is_the_real_modules():
    # arrange
    from simplon.cli import surface

    # act
    real = Path(surface.__file__).resolve().relative_to(Path(surface.__file__).resolve().parents[2])

    # assert
    assert real.as_posix() == surfacediff.SURFACE_FILE


def test_a_re_export_whose_source_cannot_be_read_is_unread_not_unchanged(tmp_path):
    """Review of #1088: the source of a re-export that does not parse at either ref used to read as a
    value at both, so a changed signature behind it came out as the green "nothing changed"."""
    # arrange
    root = _repo(tmp_path)
    reexport = "from simplon.adapters.b import f\n"
    _tree(root, {"cli/surface.py": _surface("adapters.a"), "adapters/a.py": reexport,
                 "adapters/b.py": "def f(x: int) -> int: ...\ndef broken(:\n"}, "before", tag="v0.1.0")
    _tree(root, {"cli/surface.py": _surface("adapters.a"), "adapters/a.py": reexport,
                 "adapters/b.py": "def f(x: str) -> str: ...\ndef broken(:\n"}, "after")

    # act
    got = surfacediff.diff(root, "v0.1.0", "HEAD")
    said = surfacediff.lines(got)

    # assert
    assert isinstance(got, surfacediff.Diff)
    assert got.unread == ("adapters.a re-exports `f` from adapters.b, which could not be read at v0.1.0: "
                          "does not parse (line 2)",
                          "adapters.a re-exports `f` from adapters.b, which could not be read at HEAD: "
                          "does not parse (line 2)")
    assert all(level != "ok" for level, _ in said)


def test_a_re_export_unreadable_at_one_ref_only_is_unread_and_not_a_kind_change(tmp_path):
    # arrange
    root = _repo(tmp_path)
    reexport = "from simplon.adapters.b import f\n"
    _tree(root, {"cli/surface.py": _surface("adapters.a"), "adapters/a.py": reexport,
                 "adapters/b.py": "def f(x: int) -> int: ...\n"}, "before", tag="v0.1.0")
    _tree(root, {"cli/surface.py": _surface("adapters.a"), "adapters/a.py": reexport,
                 "adapters/b.py": "def f(x: int) -> int: ...\ndef broken(:\n"}, "after")

    # act
    got = surfacediff.diff(root, "v0.1.0", "HEAD")

    # assert
    assert isinstance(got, surfacediff.Diff)
    assert got.changes == ()
    assert len(got.unread) == 1 and "could not be read at HEAD" in got.unread[0]


def test_a_git_call_that_fails_is_unknown(tmp_path):
    # arrange: a start ref git cannot resolve, so `git ls-tree` fails for real
    root = _repo(tmp_path)
    _tree(root, BEFORE, "only")

    # act
    got = surfacediff.diff(root, "v9.9.9", "HEAD")

    # assert
    assert isinstance(got, surfacediff.Unknown)
    assert got.reason.startswith("`git ls-tree v9.9.9` failed (rc=")


def test_release_notes_keeps_its_exit_code_when_the_diff_itself_breaks(tmp_path, monkeypatch, capsys):
    # arrange
    root = _repo(tmp_path)
    _tree(root, BEFORE, "before", tag="v0.1.0")
    (root / "sample.yaml").write_text(
        "product: sample\nwords: 2\nartifacts:\n  notes: { kind: release-notes, path: build/notes.md }\n", encoding="utf-8")
    monkeypatch.setattr(context, "_current", context.ProductContext("sample", root, root / "sample.yaml"))

    def boom(*_args: object) -> None:
        raise RuntimeError("a bug in the diff")
    monkeypatch.setattr(surfacediff, "_surface_path", boom)

    # act
    rc = releasenotes.write("notes", "v0.2.0")

    # assert
    out = capsys.readouterr().out
    assert rc == 0
    assert ("could not compute the promised Python surface's changes: RuntimeError: a bug in the diff. "
            "this is not \"nothing changed\"") in out


def test_two_re_exports_that_diverge_are_listed_apart(tmp_path):
    """Review of #1088: keyed by the old definition alone, a second re-export that now points elsewhere was
    folded under the first one's wording."""
    # arrange
    root = _repo(tmp_path)
    reexport = "from simplon.model.command import Command\n"
    _tree(root, {"cli/surface.py": _surface("a", "b"), "a.py": reexport, "b.py": reexport,
                 "model/command.py": "class Command:\n    gate: int = 0\n"}, "before", tag="v0.1.0")
    _tree(root, {"cli/surface.py": _surface("a", "b"), "a.py": reexport,
                 "b.py": "class Command:\n    other: int = 0\n",
                 "model/command.py": "class Command:\n    ci: int = 0\n"}, "after")

    # act
    got = surfacediff.diff(root, "v0.1.0", "HEAD")

    # assert
    assert isinstance(got, surfacediff.Diff)
    assert {change.name for change in got.changes} == {"simplon.a.Command", "simplon.b.Command"}


def test_a_re_export_defined_where_this_does_not_read_is_unread(tmp_path):
    # arrange: the source defines `f` inside an `if`, which the top-level walk does not read
    root = _repo(tmp_path)
    reexport = "from simplon.b import f\n"
    source = "if True:\n    def f(x: int) -> int: ...\n"
    _tree(root, {"cli/surface.py": _surface("a"), "a.py": reexport, "b.py": source}, "before", tag="v0.1.0")
    _tree(root, {"cli/surface.py": _surface("a"), "a.py": reexport, "b.py": source}, "after")

    # act
    got = surfacediff.diff(root, "v0.1.0", "HEAD")

    # assert
    assert isinstance(got, surfacediff.Diff)
    assert got.unread == ("a re-exports `f` from b, which defines it in no top-level statement this reads at "
                          "v0.1.0",
                          "a re-exports `f` from b, which defines it in no top-level statement this reads at HEAD")
