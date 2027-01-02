"""Render a product's AsciiDoc documentation with docToolchain, in Docker (netctl#1280's rule).

THE PRODUCT SAYS WHICH DOCUMENTS, in `documents:` (`manifest.documents`), and nothing about docToolchain (si#1499). The image,
which holds docToolchain and D2, is the kernel's (`adapters.pins`), and so is docToolchain's configuration: written on
each run, below the output root. A `docToolchainConfig.groovy` of the product's own would be a second one that nothing reads,
so it is refused.

DOCTOOLCHAIN ENDS 0 FOR A DIAGRAM THAT DOES NOT RENDER: it logs a SEVERE line and leaves the picture out. So its log is read
afterwards, and each such diagram is red with its document and line. What a run left is removed before the next, in the container
that wrote it: docToolchain keeps the diagrams of all PDFs in one folder, and a file of an earlier run would pass for this one's.

THE UID IS READ OFF THE TREE, IT IS NOT A CONSTANT (si#78). It used to be `--user 0:0` unconditionally,
justified by netctl#1133: the image's default user is uid 100 (`dtcuser`), while BOTH paths the render
must write are root-owned in a checkout where every other containerised step runs as root - gradle's
project-local `.gradle/` (created by the containerised gradle, netctl#1091) and the `build/` output tree.
Note this is the PROJECT-local `.gradle`, not GRADLE_USER_HOME: gradle writes per-project state there
whatever GRADLE_USER_HOME says, so a cache volume does not address it.

THAT JUSTIFICATION IS A CONDITIONAL, AND THE CONSTANT DROPPED THE CONDITION. It holds for a checkout
whose `.gradle/` and `build/` ARE root-owned; for a product whose own build runs `--user` it runs exactly
backwards, because then the render is the only thing making them root-owned and the next build cannot
write them. Measured on a Java product with `--user` gradle, in a fresh tree: `build docs` rc 0, then
`build jar` rc 1 with `Cannot create directory '/work/.gradle/8.14.3/fileHashes'`, and 113 root-owned
entries under the tree. Reversed - build first - four times rc 0. The order that hurts is the ordinary
one: in CI `docs` runs before `build`.

BOTH DIRECTIONS ARE MEASURED, WHICH IS WHY THIS IS A DECISION AND NOT A FLIP (2026-09-08, docToolchain
v3.5.0, one machine, each run under a time limit):

  * caller-owned tree, `--user <caller>`: rc 0, HTML and PDF written, ZERO root-owned entries left, and
    the `build jar` that used to die afterwards is rc 0;
  * root-owned `.gradle/` staged first, `--user <caller>`: rc 1, `Could not update
    /project/.gradle/8.1.1/fileChanges/last-build.bin` - the very file netctl#1133 named;
  * the same root-owned tree, `--user 0:0`: rc 0.

So netctl's reason still stands FOR NETCTL - its `gradle_argv` passes no `--user` today, so its gradle
container runs as root and its `.gradle/` is root-owned - and taking root away unconditionally would
break it. `_user_args` therefore asks the tree instead of assuming it: the caller's uid when the caller
can write what the render writes, root when it cannot, and a line saying which and why in the second
case. That line is the half si#78 asked for independently of the decision - a render that leaves a tree
a later `--user` step cannot write should say so rather than let gradle say it two commands later.
"""
from __future__ import annotations

import os
import re
import shlex
from collections.abc import Mapping
from pathlib import Path, PurePosixPath

from simplon.adapters import docker, hostpath, pins
from simplon.kernel import log
from simplon.kernel.run import run
from simplon.manifest import context, documents, layout, outputs

IMAGE = pins.image("documents")

#: The configuration docToolchain looks for in a product, which the kernel writes itself.
CONFIG_FILE = "docToolchainConfig.groovy"
#: docToolchain's own tree, in a product without the directory template.
OUTPUT_DIR = Path("build") / "docToolchain"

#: gradle's PROJECT-LOCAL state directory, which docToolchain's own gradle writes whatever GRADLE_USER_HOME
#: says. Named here because it is not the output tree and a reader looking only at `OUTPUT_DIR` would miss
#: half of what this render touches - and it is the half both measurements in the head died on.
GRADLE_STATE = Path(".gradle")

#: The two paths inside the bind-mounted product root that the render writes, and therefore the two whose
#: OWNER decides which uid the container may run as. `OUTPUT_DIR.parts[0]` rather than a second literal
#: `build`: the output tree moving would otherwise leave this list quietly pointing at the old one.
WRITTEN_PATHS = (GRADLE_STATE, Path(OUTPUT_DIR.parts[0]))

#: Each format's task, the folder it writes below the output and the ending of its files.
GENERATORS = {"html": ("generateHTML", "html5", ".html"), "pdf": ("generatePDF", "pdf", ".pdf")}

_CONVERTING = re.compile(r"^Converting /project/(.+)$")
_DIAGRAM = re.compile(r"^[A-Z]+: (.+?): line (\d+): Failed to generate image: (.*)$")


def configuration(wanted: documents.Documents, output: str) -> str:
    """docToolchain's configuration. `failOnMissingImages` puts each picture into the HTML file, and one that is not there
    ends the run; `imageDirs` would copy the folders of all documents into one."""
    def text(value: str) -> str:
        return "'" + value.replace("\\", "\\\\").replace("'", "\\'") + "'"
    files = "".join(f"    [file: {text(each.file)}, formats: [{', '.join(map(text, each.formats))}]],\n" for each in wanted.files)
    return (f"outputPath = {text(output)}\ninputPath = {text(wanted.source)}\ninputFiles = [\n{files}]\nimageDirs = []\n"
            f"failOnMissingImages = true\ntaskInputsDirs = [{text(wanted.source)}]\n")


def unrendered(said: str) -> list[str]:
    """The diagrams docToolchain's log names as not rendered, `<file>:<line>: <why>`, each once: HTML and PDF both say it.
    A line that says so without a place counts where no other one names it."""
    folder, found = PurePosixPath(), []
    for line in said.splitlines():
        if converting := _CONVERTING.match(line):
            folder = PurePosixPath(converting[1]).parent
        elif diagram := _DIAGRAM.match(line):
            found.append(f"{folder / diagram[1]}:{diagram[2]}: {diagram[3]}")
    return list(dict.fromkeys(found or [line for line in said.splitlines() if "Failed to generate image" in line]))


def _unusable(root: Path, written: tuple[Path, ...] = WRITTEN_PATHS) -> list[Path]:
    """Every existing entry under `WRITTEN_PATHS` the calling user cannot write OR does not OWN, first
    one first.

    THE SECOND HALF ARRIVED WITH si#319 and it is not a widening for its own sake. si#78 asked only
    `os.access(W_OK)`, which is the right question for a tool that reads and writes files and the wrong
    one for a tool that CHMODS: POSIX allows `chmod` only to a file's owner, so a directory at mode 777
    belonging to somebody else is writable by everyone and chmod-able by no-one else. gradle sets mode
    700 on its own daemon directory on every run - measured as a non-owner: `os.access` True, writing a
    file fine, `chmod 700` -> `Operation not permitted`, which is the sentence a consumer's build died
    on. Such a tree used to get the caller's uid here and a render that dies one bookkeeping write in.

    Empty on a tree the caller owns, which is the ordinary case and the whole reason the render may run as
    the caller. It WALKS rather than stats the two tops, because the state that produced si#78 is exactly
    the mixed one: after a root render and a `--user` build, `.gradle/` itself belongs to the caller and
    `.gradle/8.1.1/` below it belongs to root. A shallow check would call that tree writable and hand the
    render a uid that dies on its first bookkeeping write.

    `os.access` asks the kernel with the REAL uid, so it answers the question that matters - can this
    process write here - rather than the one an owner comparison answers.
    """
    blocked: list[Path] = []
    for rel in written:
        top = root / rel
        if not top.exists():
            continue
        for path in (top, *sorted(top.rglob("*"))):
            # A link below the top is not asked at all (si#1068): `os.access` follows it, and a venv's
            # `bin/python` is the caller's link to root's interpreter, which made a tree the caller owns
            # unusable. A link's own mode says nothing; replacing it is up to its directory, which this
            # walk asks anyway. The top is asked even as a link: it is the bind source, docker resolves
            # it, and its target is what the render writes into.
            if (path == top or not path.is_symlink()) and not os.access(path, os.W_OK):
                blocked.append(path)
    # The ownership half, from `simplon.adapters.docker` rather than restated: one question asked in two command
    # bodies is one that drifts in one of them. Order is preserved and duplicates dropped - a path can
    # fail both halves and is one finding either way.
    for path in docker.not_owned(root / rel for rel in written):
        if path not in blocked:
            blocked.append(path)
    return blocked


def _user_args(root: Path, written: tuple[Path, ...] = WRITTEN_PATHS) -> list[str]:
    """``--user`` for the render container: the caller's uid on a tree the caller can write, root on one it
    cannot - and a sentence naming the path that forced the second, because that render leaves a tree the
    product's own build will fail in.

    The root branch is netctl#1133's case and it is unchanged for it. What changed (si#78) is that the case
    is now RECOGNISED instead of assumed, so a product whose build runs `--user` gets a render that does
    too. On a host with no uid concept `docker.user_args` returns nothing at all and the image's own
    `dtcuser` runs - documented there, and the mount carries no ownership to get wrong.
    """
    blocked = _unusable(root, written)
    if not blocked:
        return docker.user_args()
    who = f"uid {os.getuid()}" if hasattr(os, "getuid") else "this user"
    log.warn(f"{len(blocked)} entr{'y' if len(blocked) == 1 else 'ies'} under "
             f"{'/, '.join(str(p) for p in written)}/ are not the caller's to use ({who}) - first: "
             f"{blocked[0].relative_to(root)}. An earlier container that ran without --user left them, so "
             f"this render runs as root (netctl#1133) and everything it writes will be root-owned too. A "
             f"later step running as {who} dies there with \"Cannot create directory\"; removing those two "
             f"trees takes a root shell.")
    return ["--user", "0:0"]


def output_dir(data: Mapping[str, object]) -> Path:
    """Where the render writes (si#936): `<output>/docs` once the product carries the directory-template
    marker, docToolchain's own `build/docToolchain` otherwise."""
    if layout.declared(data).templated:
        return Path(outputs.declared(data)) / "docs"
    return OUTPUT_DIR


def written_paths(data: Mapping[str, object]) -> tuple[Path, ...]:
    """The two paths this render writes inside the product root, for THIS manifest: gradle's own state and
    the top of `output_dir(data)`. A templated product with `output: dist` writes `dist/docs`, so `dist` is
    the tree whose owner decides the uid - not the `build` of the untemplated default."""
    return (GRADLE_STATE, Path(output_dir(data).parts[0]))


def _wanted(root: Path, data: Mapping[str, object]) -> documents.Documents:
    """The product's documents, or an end that says what to write."""
    try:
        wanted = documents.declared(data)
    except ValueError as refused:
        log.die(str(refused))
    if (root / CONFIG_FILE).exists():
        log.die(f"{CONFIG_FILE} is not read any more (si#1499): simplon writes docToolchain's configuration itself. Name the "
                f"documents in the manifest and delete the file: `inputPath` is `{documents.SECTION}: source:`, each entry of "
                f"`inputFiles` one of `{documents.SECTION}: files:`")
    if wanted is None:
        log.die(f"the manifest names no documents: `{documents.SECTION}: {{source: {documents.DEFAULT_SOURCE}, files: "
                f"{{arc42/arc42.adoc: {{formats: [html, pdf]}}}}}}`")
    if gone := [path for path in wanted.paths() if not (root / path).is_file()]:
        log.die(f"`{documents.SECTION}: files:` names what is not there: {', '.join(gone)}")
    return wanted


def render() -> int:
    """Render the product's documents via docToolchain in Docker, and be red for one that is not whole."""
    ctx = context.current()
    data = ctx.manifest_data()
    wanted = _wanted(ctx.root, data)
    docker.ensure_docker()

    shown = output_dir(data)
    user = _user_args(ctx.root, written_paths(data))
    config, said = (Path(shown.parts[0]) / name for name in ("documents.groovy", "documents.log"))
    tasks = [GENERATORS[each][0] for each in documents.FORMATS if any(each in one.formats for one in wanted.files)]
    log.info(f"rendering docs via docToolchain ({' + '.join(tasks)}) in Docker -> {shown}/")
    # the container writes all of it, the configuration too: a tree only root can write is rendered as root (`_user_args`)
    script = (f"set -e -o pipefail; mkdir -p {shlex.quote(config.parent.as_posix())}; rm -rf -- {shlex.quote(shown.as_posix())}; "
              f"printf %s \"$DOCUMENTS\" > {shlex.quote(config.as_posix())}; "
              f"doctoolchain . {' '.join(tasks)} -PmainConfigFile={shlex.quote(config.as_posix())} 2>&1 "
              f"| tee {shlex.quote(said.as_posix())}")
    # si#412: named, labelled, and removed if the render is interrupted - `docker.stopped_on_interrupt`.
    container, lifecycle = docker.lifecycle()
    with docker.stopped_on_interrupt(container):
        rc = run(["docker", "run", "--rm", "--entrypoint", "/bin/bash", *lifecycle, *user,
                  "-e", "DTC_HEADLESS=true", "-e", f"DOCUMENTS={configuration(wanted, shown.as_posix())}", "-v", f"{hostpath.translate(ctx.root)}:/project",
                  "-w", "/project", IMAGE, "-c", script], capture=False).rc
    if rc != 0:
        # WHICH UID IT RAN AS IS PART OF THE CAUSE NOW. With one branch there was nothing to say; with two
        # it is the first thing a reader has to know, because the two failures look nothing alike - a
        # permission message from the caller branch means the tree changed under this run, one from the
        # root branch means something else entirely.
        ran_as = user[user.index("--user") + 1] if "--user" in user else "the image's own user"
        log.die(f"docToolchain render failed as {ran_as} (see output above)")
    missing = [path for each in wanted.files for form in each.formats for _, folder, ending in [GENERATORS[form]]
               if not (ctx.root / (path := (shown / folder / each.file).with_suffix(ending))).is_file()]
    if missing:
        log.die(f"docToolchain exited 0 and did not write {', '.join(map(str, missing))}")
    if broken := unrendered((ctx.root / said).read_text(encoding="utf-8", errors="replace")):
        for each in broken:
            log.error(each)
        log.die(f"{len(broken)} diagram(s) were not rendered, so the documents lack them; each is named above")
    log.ok(f"docs rendered -> {shown}/ ({' + '.join(GENERATORS[each][1] + '/' for each in documents.FORMATS if GENERATORS[each][0] in tasks)})")
    return 0
