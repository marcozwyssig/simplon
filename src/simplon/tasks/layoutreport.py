"""`support:layout` - where a product's tree follows the directory template and where it declares otherwise
(si#936).

A REPORT, NOT A GATE. Nothing in this kernel refuses a tree (the section's own premise, `manifest.layout`):
products differ, and a refusal would turn the report into the exemption list si#53 struck. The command
states what it finds and exits 0 on any readable manifest, so a product can run it in CI as a migration
counter - the number of `undeclared` lines is the work left - without it ever failing a build.

The survey is pure apart from listing directories, so the tests drive it with a `tmp_path` tree.
"""
from __future__ import annotations

import posixpath
from collections.abc import Mapping
from pathlib import Path
from typing import Literal, NamedTuple

from simplon.kernel import log
from simplon.manifest import context, layout, outputs
from simplon.tasks import testrun

State = Literal["conformant", "declared", "undeclared"]

#: The only things the template lets live directly under the top-level tests directory, besides a
#: reports directory the product has declared (the template itself writes reports under `build/`).
_SUITES = ("acceptance", "system")


class Finding(NamedTuple):
    path: str
    state: State
    detail: str


def _dirs(parent: Path) -> list[Path]:
    """The inspected children of `parent`: directories only, minus hidden names, `__pycache__` and
    `*.egg-info`, which are tool litter in every tree rather than structure."""
    if not parent.is_dir():
        return []
    return sorted(p for p in parent.iterdir()
                  if p.is_dir() and not p.name.startswith(".") and p.name != "__pycache__"
                  and not p.name.endswith(".egg-info"))


def _within(path: str, ancestor: str) -> bool:
    """Whether `path` is `ancestor` or sits below it (both normalised, relative, posix)."""
    return path == ancestor or path.startswith(ancestor + "/")


def survey(root: Path, lay: layout.Layout, output: str, reports: str) -> list[Finding]:
    """Every finding for the tree under `root`, sorted by path. `output` is the product's build output
    root, so a build directory that happens to sit under `src/` is not mistaken for a component;
    `reports` is the EFFECTIVE reports directory (an explicit `suites.reports` or the layout's), so a
    reports directory the product has said where it is, is not mistaken for a stray suite."""
    found: list[Finding] = []

    # 1. everything the manifest declares, with the template path it stands for
    templates = ((lay.projects, "src/{}"), (lay.project_tests, "src/{}/tests"), (lay.outputs, output + "/{}"))
    for mapping, template in templates:
        for key, value in mapping.items():
            path = posixpath.normpath(value)
            found.append(Finding(path, "declared", template.format(key)))
            if not (root / path).is_dir():
                # build output legitimately does not exist in a fresh checkout; a source dir does not
                # get that excuse (si#936 ruling R7)
                found.append(Finding(path, "declared", "not built yet") if mapping is lay.outputs
                             else Finding(path, "undeclared", "declared but missing"))
    # every declared path, whatever map it came from, is accounted for and needs no second finding
    declared_paths = [posixpath.normpath(v) for m in (lay.projects, lay.project_tests, lay.outputs)
                      for v in m.values()]
    out_root = posixpath.normpath(output)

    # 2. the children of src/
    for child in _dirs(root / "src"):
        rel = f"src/{child.name}"
        if (any(_within(rel, d) or _within(d, rel) for d in declared_paths)
                or _within(rel, out_root)):
            continue
        if child.name in layout.TECHNOLOGIES:
            found.extend(Finding(f"{rel}/{p.name}", "conformant", "src/<technology>/<project>")
                         for p in _dirs(child))
        else:
            found.append(Finding(rel, "undeclared", "not src/<technology>/<project>"))

    # 3. the top-level tests directory
    tests = posixpath.normpath(lay.tests)
    if tests != layout.DEFAULT_TESTS:
        found.append(Finding(tests, "declared", f"tests directory is not {layout.DEFAULT_TESTS}"))
    declared_reports = posixpath.normpath(reports)
    for c in _dirs(root / tests):
        path = f"{tests}/{c.name}"
        if path == declared_reports:
            found.append(Finding(path, "declared", "reports"))
        elif c.name not in _SUITES:
            found.append(Finding(path, "undeclared", f"not one of {', '.join(_SUITES)}"))

    return sorted(set(found))


def _reports_dir(data: Mapping[str, object], lay: layout.Layout, source: str) -> str:
    """The effective reports directory, the answer `testrun` itself gives: with no `suites:` section, the
    layout's (`<output>/reports` for a templated product, `<tests>/reports` otherwise); with one, whatever
    `testrun.declared` reads. A `suites:` section it refuses is SAID, not swallowed - this is a report,
    so it still goes on, using an explicit `suites.reports` string when there is one."""
    fallback = (posixpath.join(outputs.declared(data, source), "reports") if lay.templated else lay.reports)
    section, blame, _ = context.section(data, "suites")
    if blame:
        return fallback
    try:
        return testrun.declared(data, source).reports
    except ValueError as refused:
        log.warn(f"{source}: the 'suites' section is refused ({refused}); the survey reads its "
                 f"reports directory without it")
        explicit = section.get("reports")
        return explicit if isinstance(explicit, str) and explicit.strip() else fallback


def report() -> int:
    """Print where this product's tree follows the directory template and where it declares otherwise."""
    ctx = context.current()
    data = ctx.manifest_data()
    lay = layout.declared(data, str(ctx.manifest_path))
    reports = _reports_dir(data, lay, str(ctx.manifest_path))
    findings = survey(ctx.root, lay, outputs.declared(data, str(ctx.manifest_path)), reports)
    log.info(f"layout of {ctx.name} (template {'on' if lay.templated else 'off'})")
    for f in findings:
        print(f"  {f.state:<11} {f.path}  ({f.detail})")
    counts = {s: sum(f.state == s for f in findings) for s in ("conformant", "declared", "undeclared")}
    print(f"{counts['conformant']} conformant, {counts['declared']} declared, {counts['undeclared']} undeclared")
    return 0
