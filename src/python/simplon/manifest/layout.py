"""Where a product's own tree sits, said by the product instead of assumed by the kernel (si#250).

THE DEFECT THIS REMOVES is not that products disagree about layout - they do, and that is allowed. It is
that the kernel GENERATES against a layout it never states, so a product arranged differently gets
commands that look right and are not. si#250 found it the expensive way: the Java profile scaffolds
`gradle assemble` and the runner mounts the product root at `workdir`, which assumes the Gradle build root
IS the product root. When it was not, the scaffolded command was silently wrong, and the only place in
this whole family where that trap is written down was a comment in the affected product's own manifest.

WHY THE LAYOUT IS DECLARED AND NOT PRESCRIBED, with the number that decided it. Measured on 2026-09-16
over the GitHub API, the six repositories in this family plus this kernel have SIX different shapes:

    simplon         src/simplon/                    tests/              tests/acceptance/
    agile-cockpit   src/agile_cockpit/              src/tests/          tests/
    netctl          src/<component>/src/            src/<component>/test/   test/acceptance/python
    biz-cockpit     src/<component>/src/            src/<component>/test/   -
    firn            src/java/<module>               src/test/unit/      tests/
    cleon           src/<eclipse.plugin>/ (asrc/, src-gen/)             -
    asbundle        no `src/` at all - `.github/` and `deploy/`

A kernel that stated one layout and held products to it would refuse FIVE of those six, and two of them
could not comply at all: cleon's shape is Eclipse's, and asbundle deploys rather than builds. That is
CLAUDE.md's first question answered with a count rather than an opinion, and it is why no tree is refused for
its shape: a product SAYS here what the kernel was otherwise guessing. Since si#1482 it has to, because `test:layout`
is red for a file that is neither where the template puts it nor declared.

WHY THESE KEYS. Every key here has a reader, and a key with no reader is decoration that the next
release has to keep working. `build_root` and `tests` are read by the toolchain runner and the test
report today. `template`, `projects`, `project_tests` and `outputs` (si#936, the `src/<technology>/<project>`
directory template) have these readers today: `template` is read by `testrun` (the reports default and the
suite venvs), the docs command (its output directory) and `init`; `outputs` by `outputs.for_kind(kind, project)`
(no kernel caller yet) and the layout report; `projects` and `project_tests` only by the layout report and its gate
(`support layout`, `test layout`) for now. The generators (e.g. the build-file generator's `src/<name>/` assumption) do not
read them yet. `python_roots` (si#1053) is read by the renderer of the launchers: each goes on PYTHONPATH after the
orchestrator's own root. `sources:`,
`unit_tests:` and a `components:` flag stay struck: no reader, and si#48 is what happens when that rule is
not kept.

LIBRARY BY INTENT, in `simplon.cli.surface`'s sense, and it names no product: a manifest-section vocabulary
that is pure and has no I/O in it, the same shape as `carrierspec` and `deployment`. A product's own command
body has the same question the kernel's do - where does my build run, where do my tests live - and this is
the one place that answers it. No product imports it today.

`tests:` IS A DIRECTORY AND `tests` IS ITS SPELLING (owner, 2026-09-16). The two spellings were both in
live use - `tests/` at the root of three products and the kernel's own ignore block, `test/` at netctl's
root and inside netctl's and biz-cockpit's components - and nothing had ever decided. `tests` is now what
the kernel writes and defaults to. netctl's `test/` is not refused: it says so here, in one line, which is
the whole point of the section.
"""
from __future__ import annotations

import posixpath
import re
import types
from typing import Mapping, NamedTuple

from simplon.model import layouttemplate

#: The manifest section this module owns.
SECTION = "layout"

#: The keys it accepts. Named, because an unrecognised key is REFUSED rather than ignored - and here that
#: is not tidiness either. A manifest that writes `build-root:` for `build_root:` would be read as
#: declaring nothing, the command would run at the product root, and the product would be back in exactly
#: the silent wrongness si#250 was filed about. The refusal is what makes a typo loud.
LAYOUT_KEYS = ("build_root", "tests", "template", "projects", "project_tests", "outputs", "python_roots")

#: The technologies a map key may name: the tool that owns a project (si#1366), from the firn package `simplon.layout`.
#: A closed list, because with free names every folder below `src/` would follow the template. A technology is not
#: necessarily an `outputs` kind: nothing reads a firn build output, so `outputs.for_kind("firn", ...)` stays refused.
TECHNOLOGIES = tuple(layouttemplate.BUILD_FILES)

#: The one template version the kernel knows.
TEMPLATE_VERSION = 1

#: What a product that says nothing means. The empty build root is the product root - which is what every
#: profile assumed before this section existed, so a manifest with no `layout:` runs byte-for-byte the
#: line it ran yesterday.
DEFAULT_BUILD_ROOT = ""
DEFAULT_TESTS = "tests"


class Layout(NamedTuple):
    """Where this product's build runs and where its tests above the acceptance line live.

    `build_root` is relative to the product root and defaults to the root itself. It is the answer to the
    question `workdir:` looks like it answers and does not: `workdir:` is the path the product tree is
    MOUNTED at inside the container, so naming a subdirectory there relocates the whole tree rather than
    descending into it. `build_root` descends.

    `tests` is the directory above the acceptance line - where a report lands and where acceptance
    features are read from. It is one directory rather than a map of levels because that is what the two
    readers in this kernel actually ask for; the levels below it are the product's own business, and
    `buildfiles.py` is where the kernel states the one shape it does generate.
    """

    build_root: str = DEFAULT_BUILD_ROOT
    tests: str = DEFAULT_TESTS
    template: int = 0
    projects: Mapping[str, str] = types.MappingProxyType({})
    project_tests: Mapping[str, str] = types.MappingProxyType({})
    outputs: Mapping[str, str] = types.MappingProxyType({})
    python_roots: tuple[str, ...] = ()

    @property
    def templated(self) -> bool:
        """Whether the product opted into the `src/<technology>/<project>` directory template."""
        return self.template == TEMPLATE_VERSION

    def workdir(self, mount: str) -> str:
        """Where a containerised command RUNS, given the path the tree is mounted at.

        The one place the two ideas are joined, so no caller has to remember which of them `workdir:`
        was. With no `build_root` it is the mount itself, byte-for-byte what every scaffolded command
        produced before this section existed.
        """
        return posixpath.join(mount, self.build_root) if self.build_root else mount

    @property
    def acceptance(self) -> str:
        """Where acceptance features are read from."""
        return posixpath.join(self.tests, "acceptance")

    @property
    def reports(self) -> str:
        """Where a merged test report lands."""
        return posixpath.join(self.tests, "reports")


def _relative(value: object, key: str, where: str) -> str:
    """One path a product may state, refused when it is not a plain relative path inside the tree.

    An absolute path and a `..` are refused for the same reason and it is not tidiness: both name
    something OUTSIDE the product root, and the product root is the only thing the runner mounts. A
    `build_root: /kernel` would produce a container working directory that exists in the image and not in
    the mount, which fails with a message about the image rather than about the manifest.
    """
    path = str(value or "").strip().strip("/")
    if not path:
        raise ValueError(
            f"{where}: `{key}:` is empty, which says nothing. Leave the key out to mean the default, or "
            f"name a directory under the product root")
    if posixpath.isabs(str(value).strip()) or ".." in path.split("/"):
        raise ValueError(
            f"{where}: `{key}: {value}` has to be a plain relative path under the product root - that is "
            f"the only tree the toolchain runner mounts, so anything outside it is not there to run in")
    return path


def validate_project_name(project: str) -> str:
    """One project name: directory names joined with `/`, none empty or blank, `.` or `..` (si#936, nested since
    si#1366). The one check both the `<technology>/<project>` key of a map and `outputs.for_kind` apply,
    because a project is joined onto a directory and a `..` or an absolute name would leave it."""
    if any(not part.strip() or part in (".", "..") or "\\" in part for part in project.split("/")):
        raise ValueError(f"{project!r} is not a project name: it has to be directory names joined with '/'")
    return project


def _project_map(value: object, key: str, where: str) -> Mapping[str, str]:
    """One `<technology>/<project>: path` map, each path a plain relative one (si#936). The path may name a file: a
    changelog is one (si#1366). Whether it is there is the report's to say, not the loader's."""
    if not isinstance(value, Mapping):
        raise ValueError(f"{where}: `{key}:` must be a mapping of <technology>/<project> to a path, "
                         f"not {type(value).__name__}")
    out: dict[str, str] = {}
    for name, path in value.items():
        technology, _, project = str(name).partition("/")
        reason = ""
        try:
            validate_project_name(project)
        except ValueError as exc:
            reason = f" ({exc})"
        if technology not in TECHNOLOGIES or reason:
            raise ValueError(
                f"{where}: `{key}:` key {str(name)!r} has to be <technology>/<project> with the technology "
                f"one of {', '.join(TECHNOLOGIES)}{reason}")
        out[str(name)] = validate_relative_dir(
            str(path) if path is not None else "", f"{where}: `{key}.{name}`",
            "give a plain relative path under the product root", inside="the product root")
    return types.MappingProxyType(out)


#: What a path rendered into both launchers may not hold: bash and cmd.exe read these inside double quotes, and `:` and `;`
#: separate the entries of a PYTHONPATH.
_NOT_IN_A_LAUNCHER = frozenset("\"'$`!%^&|<>:;\n")


def _python_roots(value: object, where: str) -> tuple[str, ...]:
    """The further directories the launchers put on PYTHONPATH, in the order written (si#1053)."""
    if not isinstance(value, list):
        raise ValueError(f"{where}: `python_roots:` must be a list of directories, not {type(value).__name__}")
    roots = tuple(validate_relative_dir(str(one) if one is not None else "", f"{where}: `python_roots:`",
                                        "give a plain relative path under the product root", inside="the product root")
                  for one in value)
    for root in roots:
        bad = sorted(_NOT_IN_A_LAUNCHER & set(root))
        if bad:
            raise ValueError(f"{where}: `python_roots:` names {root!r}, and {' '.join(bad)} cannot stand in a launcher's "
                             f"PYTHONPATH")
    return roots


def declared(data: Mapping[str, object], source: str = "manifest") -> Layout:
    """The layout this document declares, or the defaults.

    AN ABSENT SECTION IS THE NORMAL CASE and returns the defaults rather than refusing: every product in
    this family predates the section, and the defaults are exactly what the kernel assumed before it
    existed. That is what makes this change invisible to a manifest that does not opt in.
    """
    section = data.get(SECTION)
    if section is None:
        return Layout()
    if not isinstance(section, Mapping):
        raise ValueError(f"{source}: the '{SECTION}' section must be a mapping of "
                         f"{', '.join(LAYOUT_KEYS)}, not {type(section).__name__}")
    unknown = sorted(str(k) for k in section if str(k) not in LAYOUT_KEYS)
    if unknown:
        raise ValueError(
            f"{source}: the '{SECTION}' section does not take {', '.join(unknown)} - it takes "
            f"{', '.join(LAYOUT_KEYS)}. A key it ignored would leave the kernel guessing the very thing "
            f"this section exists to be told")
    where = f"{source}: '{SECTION}'"
    template = section.get("template", 0)
    if "template" in section and (isinstance(template, bool) or template != TEMPLATE_VERSION
                                  or not isinstance(template, int)):
        raise ValueError(f"{where}: `template: {template}` is not a version this kernel knows - the only "
                         f"one is `template: {TEMPLATE_VERSION}`")
    return Layout(
        build_root=(_relative(section["build_root"], "build_root", where)
                    if "build_root" in section else DEFAULT_BUILD_ROOT),
        tests=(_relative(section["tests"], "tests", where)
               if "tests" in section else DEFAULT_TESTS),
        template=template,
        **{k: _project_map(section[k], k, where) for k in ("projects", "project_tests", "outputs")
           if k in section},
        python_roots=_python_roots(section["python_roots"], where) if "python_roots" in section else (),
    )


# The Windows drive prefix (`C:`, `c:/...`): absolute, and neither the leading-slash nor the `..` check
# would catch it on its own.
_DRIVE_RE = re.compile(r"^[A-Za-z]:")


def validate_relative_dir(value: str, what: str, hint: str, *, inside: str = "the target directory") -> str:
    """Return the normalised directory if `value` is a plain relative path, else raise ValueError naming
    `what` (the caller's word for the value) and `hint` (what a good one looks like).

    Checked before anything acts on the path, so a bad value costs nothing: an absolute path or one with a
    `..` in it would land OUTSIDE the directory the caller named - silently, and over whatever happens to
    live there. Refuse it loudly instead. `\\` is refused rather than translated, because a value carrying
    both separators is a guess about which one was meant.

    Shared rather than restated: `--orch-dir` scaffolds INTO the path (#4) and the site build's `source`
    and `output` are read from a manifest and then handed to `shutil.rmtree` (#2), so the second one turns
    a leading slash into a deleted directory somewhere else entirely. Same rule, same escape, one place.

    It lives in `layout`, beside the other answer to "where in the tree", and not in `bootstrap`: commands
    and `outputs` share it, and `bootstrap` is the cli component they may not import (si#392).
    """
    trimmed = (value or "").strip()
    if not trimmed:
        raise ValueError(f"{what} {value!r} is empty; {hint}")
    if "\\" in trimmed:
        raise ValueError(f"{what} {value!r} is invalid: '/' is the separator here, not '\\'; {hint}")
    if trimmed.startswith("/") or _DRIVE_RE.match(trimmed):
        raise ValueError(
            f"{what} {value!r} is invalid: it must be relative, so that it lands under "
            f"{inside} and nowhere else; {hint}")

    segments = trimmed.rstrip("/").split("/")
    for segment in segments:
        if segment in ("", ".", ".."):
            raise ValueError(
                f"{what} {value!r} is invalid: {segment!r} is not a directory name, and a "
                f"path that climbs or doubles back does not stay relative to {inside}; {hint}")
    return "/".join(segments)
