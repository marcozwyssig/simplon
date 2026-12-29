"""Publishing a jar in two steps: stage with `gradle publish` into a file repository, then upload what was staged and read it back (si#329, si#344 C.3).

WHY THIS EXISTS, MEASURED. The kernel BUILDS four languages - `tasks/profiles.py` carries cpp, java, dotnet
and python - and published two of them. It has pinned a Gradle image since si#316 (`gradle:9.7.1-jdk{version}`)
and had no way to hand the result to anybody. A product whose only consumption route is a jar therefore had
to write its own publish, which is the situation the catalogue exists to end.

WHICH OF THE TWO PRECEDENTS THIS FOLLOWS, and the choice was argued rather than copied. `release:nuget`
LEARNED the toolchain: it runs `dotnet` in a container at `/work` and knows that `dotnet` needs a home it can
write. `release:conan` deliberately did NOT - its head says the product drives conan through its own
`toolchain:run` commands, and calls the alternative "the kernel learning a language toolchain, which the
design refuses everywhere else". Conan's reason was specific and is recorded there: GitHub Packages has no
Conan registry, so there was nothing to publish to and only a transport was possible. For Maven there IS a
registry - `release:conan`'s own comment lists the kinds GitHub serves, and Maven and Gradle are on it. So
conan's reason does not apply here and the nuget shape is the one the evidence supports.

WHY IT READS THE REGISTRY BACK. `release:image` states the rule: "a push nobody
verifies is the same defect as a report nobody reads, and this project has shipped it twice". A `gradle
publish` that exits 0 having uploaded nothing is exactly that shape - and it is reachable, because a Gradle
build with no `maven-publish` plugin configured has no `publish` task work to do and does not fail for it.

WHY THE TWO HALVES ARE TWO TASKS (si#344 C.3). `gradle publish` builds and uploads in one run, so the jar
first existed inside its own release and no test could consume it - and the release rule asks for a test
result about every artifact a release publishes. `build:maven-pack` now runs the same `publish`, aimed at
a file repository the kernel's init script adds under the entry's `path:`; `test:maven` checks every file of
each version directory, and `release:maven` uploads the bytes it read once and held against that test's record,
each with checksums derived from them, metadata last, and then runs the read-back it always ran (si#1239). Gradle's own
`publishToMavenLocal` was the cheaper route and was not taken: Maven's local repository writes
`maven-metadata-local.xml` and no checksums, which is not the layout a remote repository holds.
MEASURED AGAINST GITHUB (si#436, 2026-10-15): GitHub's Maven registry accepts a plain PUT per file, and a
second release does NOT replace the version list. `upload` put 0.0.1 and then 0.0.2 of a scratch module
(`ch.zwyssig.simplon.probe:si436-probe` in marcozwyssig/simplon, hand-staged in the layout `gradle publish`
writes; outside the `info.zwyssig` namespace, deleted 2026-11-19). Each PUT carried a `maven-metadata.xml` that listed only its own version. Read back afterwards, the
metadata listed `0.0.1` and `0.0.2` with `latest` 0.0.2. What GitHub served was not the uploaded file either:
it had no XML declaration and no `<release>`, both of which the upload carried. So GitHub builds the metadata
itself, and the remote merge `mvn deploy` does first is not needed here. This command publishes only to GitHub
(`repository_url(checked=True)`), so no other registry's behaviour is reachable from it.
The probe built its layout by hand; a staging directory written by a real Gradle composite is
`tests/test_maven_pack_e2e.py`'s since si#1269 (staging only, nothing uploaded).

AND THE VERIFICATION HAS THREE OUTCOMES, not two. `401` is not "the jar is missing", it is "we were not
allowed to look", and reporting the second as the first sends a reader to the build file when the answer is
a token scope. si#327 paid for that distinction three days before this module was written, in a module whose
rc meant four different things at once.

THE HOME IS `GRADLE_USER_HOME` AND NOT `HOME`, and this is a consumer's measurement rather than a
preference. si#319 gave a containerised run a home the caller owns; si#325 measured what that does NOT
reach: the JVM resolves `user.home` from the passwd entry and ignores `$HOME`, so for root - which is what
a CI job usually is - setting HOME moves nothing. A tool with a variable of its own needs that variable.
Gradle has one.

THE PACK GETS NO TOKEN (si#1309, Marco 2026-12-22). Its container runs the product's Gradle build, where every
plugin and build dependency can read the environment, and in a release job the run's token may write contents and
packages. So `pack` asks for none and passes none, not even one it finds on the host; `push` has its token on the
host, outside that container.
WHAT THE BUILD CAN WRITE IS A SECOND QUESTION (si#1311). Without a token it could still write into the product tree,
which later steps of the job run from. In a job that can publish the pack therefore runs in a throwaway copy of the
tree, and only the entry's `path:` comes back (`tasks.buildcopy`); elsewhere it runs in the tree as before. A read-only
root was no way out: Gradle 9.7.1 refuses a project directory it cannot write to, the root project's included (measured
2026-12-22 on firn's tree).
Measured 2026-12-22: firn's real tree packs without one, and all 185 files the
release uploads are byte-identical to a pack that had one.
Rejected, with what reopens it: a manifest switch for a build that resolves from a private registry (no reachable
product has one), and a job of its own with `packages: read` for the pack (a larger change to the release
derivation). Reopen when a reachable product has to resolve private dependencies while packing: it gets its own job
with read access, never the release job's token.
"""
from __future__ import annotations

import hashlib
import http.client
import json
import shutil
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ElementTree
import zipfile
from fnmatch import fnmatchcase
from functools import partial
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any, NamedTuple

from simplon.manifest import artifactsection, context, outputs
from simplon.manifest.context import TaskRefused
from simplon.manifest import results as results_mod
from simplon.model import artifactschema
from simplon.adapters import askagain, docker, githubpackages, wholelimit
from simplon.kernel import limits, log, secrets
from simplon.kernel.run import stream
from simplon.tasks import buildcopy
# The container line is imported and not copied, deliberately: `docker_argv` was a copy until si#670 and differed
# only in its `-e` flags, which is why it now takes them as an argument. The SECTION READER below is copied instead - see its
# own docstring for why the asymmetry is the right way round.
from simplon.tasks.nuget import WORKDIR, _inside_the_output_root, docker_argv
# si#1216: the one tag-to-version mapping, shared with the vsix commands rather than parsed a second time.
from simplon.tasks.vsix import release_version

#: The manifest section this module reads - the same one `tasks/artifact`, `tasks/asset`, `tasks/nuget` and
#: `tasks/conan` read. si#127's reasoning, applied a fourth time: a registry, a package and a scope are the
#: same three facts whatever the ecosystem, and a section is cheap to add and expensive to remove.
SECTION = "artifacts"

#: The kind this module reads, by `release:maven` (si#344 B2). Its keys, their shapes and what the coordinate
#: needs are the generated schema's.
ENTRY = artifactschema.MavenEntry

#: Where Gradle may keep its per-user state. Inside the mounted tree because that is the one directory a
#: container running as the caller can always write, and under `build/` because that is what a product
#: gitignores. See the module head for why this is `GRADLE_USER_HOME` and not `HOME`.
GRADLE_HOME = "build/gradle-home"

#: What the gradle line sets on top of `nuget.docker_argv`'s shared line, which this module borrows
#: (si#670). si#325: the JVM ignores $HOME when the uid has a passwd entry, so this
#: variable - not HOME - is what keeps gradle out of a directory it cannot write.
GRADLE_ENV = {"GRADLE_USER_HOME": f"{WORKDIR}/{GRADLE_HOME}"}

#: What the read-back can honestly say. Three values because `401` and `404` are different answers and
#: were one value in every hand-written publish this replaces.
PRESENT = "present"
ABSENT = "absent"
UNKNOWN = "unknown"

#: How long the read-back waits on one HTTP request. A verification that hangs is a release that hangs.
TIMEOUT = 30.0

#: The seconds one reading of the registry has until its answer begins, and what is added to the time of the answer's own bytes
#: (si#1446). `limits.upload`'s own start.
READ_START = 120.0

#: The size a reading is given time for where the answer names none, in bytes: about an hour. Chosen: several times the largest file known
#: to be released with this kernel (54 MB), at the slowest line. The registries name the size, so it is the exception.
UNNAMED = 250_000_000

#: How long `upload` waits before each further attempt at a file whose PUT got no answer (si#1355), in seconds: as
#: many attempts more as there are entries. firn's release lost one connection in 215 files.
PAUSES = askagain.PAUSES

#: The two ways an upload ends that are no HTTP status, so neither can be read as one (si#1355): a file whose PUT
#: got no answer in any attempt, and a file the registry holds with other bytes after such a PUT.
NO_ANSWER = -1
OTHER_BYTES = -2

#: Maven's own suffix for a mutable version, and the check against it is CASE-SENSITIVE because Maven's is:
#: `0.1.0-Snapshot` is an ordinary release version to every tool in that ecosystem, which is a trap rather
#: than a nicety.
SNAPSHOT_SUFFIX = "-SNAPSHOT"

#: The gradle task the pack runs (si#344 C.3): every publication, into the one repository the kernel's init
#: script adds. Fixed, for si#337's reason: a task the product names could aim anywhere, and this task's
#: claim is "the declared modules are staged where the push reads them".
STAGE_TASK = "publishAllPublicationsToSimplonStagingRepository"

#: The task the pack names on the command line (si#1269): registered by the init script in the root project of
#: every build of the composite, it depends on `STAGE_TASK` in each of that build's projects and on itself in each
#: build that build includes. A bare `STAGE_TASK` on the command line selects in the root build only, so an
#: included build's publications - firn's Gradle plugin, its marker - were never staged (measured with
#: `gradle:9.7.1-jdk21`: exit 0, nothing from the included build). The init script already reached every build;
#: only the selection did not.
AGGREGATE_TASK = "simplonStage"

#: The init script's file name, under `GRADLE_HOME` - inside the mounted tree, where the container can read it.
INIT_SCRIPT = "simplon-staging.gradle"


def init_script_text(staging: str) -> str:
    """The init script that adds a file repository named `simplonStaging` at `staging` to every project
    applying `maven-publish`, and registers `AGGREGATE_TASK` in every build's root project; it changes nothing
    else. Pure.

    DERIVED, NOT DECLARED (si#1269, Marco 2026-12-19). Gradle runs an init script in every build of a
    composite, so each build gets the aggregate, and each aggregate reaches the builds its build includes:
    plain, multi-project, nested and `pluginManagement` included builds alike, and one without `maven-publish`
    contributes nothing rather than failing (all measured, with and without `--configuration-cache`). The
    cost, accepted: a build-logic build that applies `maven-publish` is staged too, as an undeclared root
    module already is; the test and the release read only the declared coordinates.

    A MEASURED LIMIT: A CYCLIC COMPOSITE FAILS. Root -> a, a -> ../b, b -> ../a makes each aggregate depend on
    the other, and Gradle refuses with "Circular dependency between the following tasks: :a:simplonStage",
    rc 1, before anything is staged (`test_maven_pack_e2e` pins it). Left loud on purpose: the bare task
    exited 0 there with the included builds unstaged. Reopen if a product with a cyclic composite appears.

    Rejected, with what reopens them: a manifest key naming the included builds, run as
    `:<build>:STAGE_TASK` - an exact path, so it misses a multi-project included build's subprojects and fails
    on a build without `maven-publish` (both measured), and the build name is a second source beside
    `settings.gradle`; reopen if a product must keep an included build's publications OUT of the staging path.
    Reading `settings.gradle(.kts)` in Python: the Kotlin DSL computes it (firn's does); reopen never while
    Gradle can answer itself."""
    return ("// Written by simplon's build:maven-pack (si#344 C.3, si#1269). Adds one file repository and one\n"
            f"// aggregate task, `{AGGREGATE_TASK}`; changes nothing else.\n"
            "allprojects {\n"
            "    plugins.withId(\"maven-publish\") {\n"
            "        publishing {\n"
            "            repositories {\n"
            "                maven {\n"
            "                    name = \"simplonStaging\"\n"
            f"                    url = uri(\"{staging}\")\n"
            "                }\n"
            "            }\n"
            "        }\n"
            "    }\n"
            "}\n"
            "// Every build of the composite runs this script, so each gets the aggregate in its root project.\n"
            "gradle.rootProject { root ->\n"
            f"    root.tasks.register(\"{AGGREGATE_TASK}\") {{ aggregate ->\n"
            "        aggregate.dependsOn(root.provider { root.allprojects.collect { p ->\n"
            f"            p.tasks.matching {{ it.name == \"{STAGE_TASK}\" }} }} }})\n"
            "        aggregate.dependsOn(root.provider { root.gradle.includedBuilds.collect {\n"
            f"            it.task(\":{AGGREGATE_TASK}\") }} }})\n"
            "    }\n"
            "}\n")


def pack_argv(version: str) -> list[str]:
    """`gradle <AGGREGATE_TASK>` with the version the tag names and the kernel's init script. Pure.

    `-Pversion=` rather than an edit to `build.gradle`: the version is a property of the RELEASE, and a
    number checked into a build file is a number two people can pick at once.

    `--no-daemon` because a Gradle daemon inside a `--rm` container is a process nobody reaps.
    """
    return ["gradle", AGGREGATE_TASK, f"-Pversion={version}",
            "--init-script", f"{WORKDIR}/{GRADLE_HOME}/{INIT_SCRIPT}", "--no-daemon"]


#: Keys an `artifacts:` entry for this coordinate used to accept and no longer does. REFUSED rather than
#: ignored, because ignoring `task: ":core:publish"` would run the root `publish` instead - a different
#: publication with no word said, which is the defect this repository hunts. Withdrawn in 0.25.0; measured
#: before withdrawing: no reachable manifest declared it (si#337).
WITHDRAWN = ("task",)


def _declared(document: Mapping[str, Any], name: str, coordinate: str) -> artifactschema.MavenEntry:
    """The `artifacts:` entry `name` names, or a refusal listing the ones that exist.

    COPIED FROM `tasks/nuget` RATHER THAN IMPORTED, and the asymmetry with `docker_argv` above is the point.
    The wording is deliberately identical - "a product reading two refusals from two publishing commands
    should read the same sentence twice", which is `tasks/artifact`'s own note and why four siblings each
    carry this function.

    THE SECOND REASON IS THE CENSUS, and it was found by measurement rather than reasoned out. This module
    first imported `_declared` from `tasks/nuget`, every test passed, and
    `test_every_module_that_reads_the_manifest_is_accounted_for` stayed GREEN - because the population is
    derived from which modules call `manifest_data()`, and a module that borrows another's reader calls it
    nowhere. Three new manifest refusals were therefore invisible to the count whose whole purpose is that
    the sum cannot grow quietly. Reading the section here puts them back in the population. The general
    hole - a refusal decided on manifest values obtained through another module's reader - was si#331, and
    the census's `BORROWS_A_READER` now turns a borrowed reader red.

    Since si#344 B2 it hands the SECTION, never the document, to `artifactsection.entry`, which checks the
    kind, the keys and what `release:maven` needs. Since si#928 it is itself handed the DOCUMENT, by the two
    fronts below, so the census walks it and them; reading the section here is still what keeps the module
    visible to the census, so the reasoning above holds. It asks `refuse_withdrawn` FIRST, on the raw entry: the schema would refuse `task:`
    too, as a key a maven artifact does not take, but only this sentence says what replaced it.
    """
    if not name:
        raise ValueError(f"which artifact? pin one with `with: {{ name: ... }}` from the `{SECTION}:` "
                         f"section, or pass --name")
    ctx = context.current()
    section = (document.get(SECTION) or {})
    if name not in section:
        raise ValueError(
            f"no artifact '{name}' in {ctx.manifest_path.name}'s `{SECTION}:` section; declared are: "
            f"{', '.join(sorted(section)) or '(none)'}")
    body = section[name]
    if isinstance(body, Mapping):
        refuse_withdrawn(body, name)
    return artifactsection.entry(section, name, ENTRY, ctx.manifest_path.name, coordinate)


def repository_url(registry: str, *, checked: bool = False) -> str:
    """`maven.pkg.github.com/owner/repo` -> `https://maven.pkg.github.com/owner/repo`. Pure.

    THE SCHEME IS ADDED HERE, so a manifest never carries one. With `checked=True` a scheme in the
    manifest and a host that is not GitHub's are refused BY NAME - the two refusals a product hits first,
    and the second is not tidiness: `registry:` is a manifest key and this module mints a GitHub token,
    so a product naming a third-party host would have that token posted to it.
    """
    if checked:
        if "://" in registry:
            raise ValueError(
                f"artifact registry '{registry}' carries a scheme; declare the host and the path only "
                f"(`maven.pkg.github.com/<owner>/<repo>`). The scheme is this command's, because a doubled "
                f"one produces a URL error reported as a missing package")
        if not githubpackages.is_github_packages(registry):
            raise ValueError(
                f"artifact registry '{registry}' is not GitHub's. This command sends a GitHub token, so it "
                f"publishes only to GitHub Packages - naming another host would hand that token to "
                f"somebody else. GitHub's Maven registry is `maven.pkg.github.com/<owner>/<repo>`")
    return "https://" + registry.strip("/")


def pom_url(registry: str, group: str, module: str, version: str) -> str:
    """Where one module's POM sits in Maven's layout. Pure.

    The group with every dot a directory, which is Maven's own rule and the half a hand-written check
    usually gets wrong - `info.zwyssig.firn` is three path segments, not one.
    """
    path = group.replace(".", "/")
    return f"{repository_url(registry)}/{path}/{module}/{version}/{module}-{version}.pom"


#: Gradle's suffix for a plugin marker's artifactId (si#1239). The marker's GROUP is the plugin id, not the
#: entry's `group:`, which is why a plugin is declared by its id in `gradle_plugins:` and not as a module.
MARKER_SUFFIX = ".gradle.plugin"


def marker(plugin_id: str) -> tuple[str, str]:
    """The `(group, artifactId)` of the Gradle plugin marker for `plugin_id`: `<id>:<id>.gradle.plugin`. Pure."""
    return plugin_id, plugin_id + MARKER_SUFFIX


def pairs(group: str, modules: Sequence[str], markers: Sequence[str] = ()) -> list[tuple[str, str]]:
    """Every `(group, artifactId)` an entry stages: its modules under `group`, then each plugin's marker. Pure."""
    return [(group, module) for module in modules] + [marker(plugin) for plugin in markers]


def _shown(group: str, coordinate: tuple[str, str]) -> str:
    """A coordinate as `verify` and `staged` name it: the artifactId alone under the entry's group, else both."""
    return coordinate[1] if coordinate[0] == group else ":".join(coordinate)


def _with_group(group: str, shown: str) -> str:
    """`_shown`'s name as `group:artifactId` again."""
    return shown if ":" in shown else f"{group}:{shown}"


def is_snapshot(version: str) -> bool:
    """Whether `version` is a MUTABLE Maven coordinate. Pure.

    The whole of si#330's question rests on this one bit. A snapshot republishes under one coordinate,
    which is right while a shape is moving and wrong the moment something builds against it - so the two
    kinds cannot be published by the same rules, and the coordinate decides which it is rather than
    leaving every manifest to.
    """
    return version.endswith(SNAPSHOT_SUFFIX)


def refuse_withdrawn(spec: Mapping[str, object], name: str) -> None:
    """Refuse a key 0.24.0 accepted and si#337 withdrew, naming what to do instead."""
    for key in WITHDRAWN:
        if key in spec:
            raise ValueError(
                f"artifact '{name}': `{key}:` was withdrawn in 0.25.0 (si#337). `build:maven-pack` always runs "
                f"`gradle {AGGREGATE_TASK}` (every build's `{STAGE_TASK}`) and `release:maven` reads every module back from the registry - a task "
                f"that does not stage there cannot be held to that. Delete the key; a publish that is not a release "
                f"(`publishToMavenLocal`, a task with another name) is your own command through "
                f"`toolchain:run`")


class Held(NamedTuple):
    """What the registry already holds of the files one `release:maven` would send (si#1284)."""
    missing: list[tuple[str, bytes]]
    same: list[str]
    different: list[str]
    #: The first file the registry answered with neither its bytes nor 404, as `<path> (HTTP <status>)` with how often and
    #: how long it was asked where that was more than once, or "".
    unread: str
    #: Whether that was the FIRST file asked for and the answer 401 or 403: a token that may not read (si#330), the
    #: one unread answer a real run may upload after.
    may_not_read: bool = False


def held(registry: str, sent: Sequence[tuple[str, bytes]], token: str) -> Held:
    """Read each file of `sent` that is already in `registry` and compare its sha256 with the tested bytes
    (si#1284, Marco 2026-12-22), BEFORE anything is uploaded.

    THIS IS WHAT MAKES A RELEASE RE-RUNNABLE. Until si#1284 one POM of the version in the registry refused the whole
    upload ("Cut a new version"), so a release that failed after its jars were up could not be finished. A version
    is still immutable (si#330): a file that is there with the tested bytes is done, a missing one is uploaded, and
    ONE different file refuses the release before any upload.

    IT RESTS ON A PACK BEING REPRODUCIBLE, because a re-run of the release job packs again. Measured 2026-12-22 with
    Gradle 9.7.1, two fresh checkouts each: every file this uploads was byte-identical, for the composite of
    `tests/test_maven_pack_e2e.py` (which now holds it) and for firn's twelve modules and its plugin marker. Only
    each module's own `maven-metadata.xml` differed, by its timestamp, and that is never sent. A build that writes a
    time or a random value into a jar is refused here on its re-run, which says so.

    `maven-metadata.xml` IS NOT COMPARED, because the registry writes its own (si#436): one inside a version
    directory goes up with whatever is missing, and alone it is no reason to upload.

    THE READING STOPS AT THE FIRST FILE THE REGISTRY WILL NOT ANSWER FOR, once it was asked again for that one (si#1434,
    `askagain`): asking for the rest, each as long, would answer nothing more. `may_not_read` tells the one harmless case apart: 401 or 403 to the very first
    question. A 5xx, no answer, or any refusal after a file was answered says nothing about the files not yet read,
    and one of them may hold other bytes; uploading beside it would leave a version of two origins.

    Refuses to compare nothing, for `verify`'s reason (si#341): the answer would be "all there"."""
    if not sent:
        raise ValueError("held was handed no file to compare, so it would report a registry that already holds "
                         "everything. This is a caller's fault, not the registry's")
    base = repository_url(registry)
    patience = askagain.Patience()
    missing: list[tuple[str, bytes]] = []
    same: list[str] = []
    different: list[str] = []
    metadata = [body for body in sent if _is_metadata(body[0])]
    for relative, data in (body for body in sent if not _is_metadata(body[0])):
        status, there, said = patience.ask(relative, partial(_get, f"{base}/{relative}", token))
        if status == 404:
            missing.append((relative, data))
        elif not 200 <= status < 300:
            return Held(missing, same, different, f"{relative} ({said})",
                        status in (401, 403) and not (missing or same or different))
        elif _sha256_of(there) == _sha256_of(data):
            same.append(relative)
        else:
            different.append(f"{relative}: the registry holds {_sha256_of(there)} ({len(there)} bytes), "
                             f"tested was {_sha256_of(data)} ({len(data)} bytes)")
    return Held(missing + metadata if missing else [], same, different, "")


def _is_metadata(relative: str) -> bool:
    """Whether the file at `relative` is a `maven-metadata.xml` or a checksum of one. Pure."""
    return relative.rsplit("/", 1)[-1].startswith("maven-metadata.xml")


def _get(url: str, token: str) -> askagain.Answer:
    """The answer to one GET against `url`; a status of 0 when it got no whole answer. Asked once: `Patience.ask` repeats it.

    NOT `simplon.adapters.fetch`, and that is a decision rather than a missed reuse: `fetch` downloads a file with
    a progress bar and a resume, and this asks a question about one object. Widening `fetch` to
    answer it would put a credential into a function whose whole shape is about bytes on disk.

    A 0 is the "could not ask" case - DNS, a dead socket, a proxy, a body cut short - and it is kept distinct from
    every status the server actually sent, because the two need different advice.

    THE TOKEN GOES TO THE REGISTRY AND NO FURTHER (si#1284). GitHub answers a stored file with a 302 to a signed URL
    on another host (measured 2026-12-22, `github-registry-files.githubusercontent.com`), and urllib repeats an
    ordinary header there. That URL needs no token (measured), so the header is an unredirected one.

    IT ENDS AS A WHOLE (si#1446), `READ_START` seconds for the answer to begin and then the time its size gets: against a registry
    whose answer trickles, a read-back held an upload that had a limit itself.
    """
    request = urllib.request.Request(url, method="GET")
    request.add_unredirected_header("Authorization", f"Bearer {token}")
    began = time.monotonic()
    with wholelimit.End(READ_START) as end:
        try:
            with wholelimit.opener(end).open(request, timeout=TIMEOUT) as answer:
                named = answer.headers.get("Content-Length") or ""
                end.allow(limits.upload(int(named) if named.isdecimal() else UNNAMED, READ_START))
                got = askagain.Answer(int(answer.status), answer.read())
            if not end.over:        # without a named length the end of the connection looks like the end of the file
                return got
        except urllib.error.HTTPError as refused:
            return askagain.Answer(int(refused.code), retry_after=askagain.retry_after(refused.headers))
        except (urllib.error.URLError, http.client.HTTPException, OSError, ValueError) as lost:
            if not end.over:
                return askagain.unanswered(lost) or askagain.Answer(0, said=f"no answer: {getattr(lost, 'reason', lost)}", stands=True)
    return askagain.Answer(0, said=f"no whole answer: not finished within {time.monotonic() - began:.0f} s")


def published(registry: str, group: str, module: str, token: str) -> list[str]:
    """The versions `registry` lists for `group:module` in its `maven-metadata.xml` (si#1190). A TaskRefused for every answer
    that is no list: 404 is a module that is not there, or one the token may not see. GitHub writes the file itself and puts
    no `<release>` into it, so the list is the one thing to read (measured 2026-12-28, `info.zwyssig.massif:consensus`)."""
    url = f"{repository_url(registry, checked=True)}/{group.replace('.', '/')}/{module}/maven-metadata.xml"
    status, body, answered = askagain.Patience().ask(f"the versions of {group}:{module}", lambda: _get(url, token))
    if status != 200:
        said = {401: "401: it wants a token", 403: "403: this token may not read packages",
                404: "404: it is not there, or this token may not see it"}.get(status, answered)
        raise TaskRefused(f"{registry} gives no versions of {group}:{module} ({said})")
    try:
        found = [node.text.strip() for node in ElementTree.fromstring(body).iterfind("versioning/versions/version") if node.text]
    except ElementTree.ParseError as broken:
        raise TaskRefused(f"{registry} answered no maven-metadata.xml for {group}:{module}: {broken}") from None
    if not found:
        raise TaskRefused(f"{registry} lists no version of {group}:{module}")
    return found


def verify(registry: str, group: str, modules: Sequence[str], version: str,
           token: str, markers: Sequence[str] = ()) -> "tuple[str, list[str]]":
    """`(state, the modules that are not there)` after a publish.

    `PRESENT` when every module answers 2xx. `ABSENT` when the registry says 404 for at least one, and
    then the list NAMES them, because a count sends a reader looking through eleven modules. `UNKNOWN`
    when any answer is neither - 401 and 403 mean the token may not look, 0 means the request never
    happened, and reporting either as "your jar is missing" points at the build file when the answer is a
    token scope.

    AN EMPTY LIST IS REFUSED, not answered (si#341). With nothing to ask about, the loop finds nothing to
    disagree with and the answer would be `PRESENT` - a true answer to a question nobody asked, which
    `push` would print as "read back 0 module(s)". `_modules`
    keeps a manifest from getting here today, but that guarantee lived in a different function from the
    one making the claim, so it moves here: relax `_modules`, or add a caller, and this still says no.
    """
    if not modules:
        raise ValueError(
            f"verify was handed no modules for {group}:{version}, so it would report a read-back that "
            f"checked nothing. This is a caller's fault, not the registry's: `_modules` refuses an empty "
            f"`modules:` before any caller should get here")
    missing: list[str] = []
    patience = askagain.Patience()
    base = repository_url(registry)
    for coordinate in pairs(group, modules, markers):
        url = pom_url(registry, *coordinate, version)
        relative = url.removeprefix(f"{base}/")
        status, _, said = patience.ask(relative, partial(_get, url, token))
        if 200 <= status < 300:
            continue
        if status == 404:
            missing.append(_shown(group, coordinate))
            continue
        log.warn(f"{relative}: {said}")
        return UNKNOWN, []
    return (ABSENT, missing) if missing else (PRESENT, [])


def unstaged(staging: Path, group: str, modules: Sequence[str], version: str,
             markers: Sequence[str] = ()) -> list[str]:
    """The `modules` and plugin `markers` with no POM staged at `version` under `staging`, as `_shown` names them."""
    return [_shown(group, coordinate) for coordinate in pairs(group, modules, markers)
            if not any(staging.joinpath(*coordinate[0].split("."), coordinate[1], version).glob("*.pom"))]


def _put(url: str, data: bytes, token: str) -> int:
    """The HTTP status of one PUT, or 0 when it could not be made or did not end within its size's limit (si#1446)."""
    request = urllib.request.Request(url, data=data, method="PUT")
    request.add_header("Authorization", f"Bearer {token}")
    request.add_header("Content-Type", "application/octet-stream")
    with wholelimit.End(limits.upload(len(data), TIMEOUT)) as end:
        try:
            with wholelimit.opener(end).open(request, timeout=TIMEOUT) as answer:
                return 0 if end.over else int(answer.status)
        except urllib.error.HTTPError as refused:
            return int(refused.code)
        except (urllib.error.URLError, http.client.HTTPException, OSError, ValueError):
            return 0


def upload(registry: str, bodies: Sequence[tuple[str, bytes]], token: str) -> tuple[int, str]:
    """PUT each body at its path relative to the repository; `(0, "")`, or how the first one that did not get there
    ended and its path: the HTTP status of a refusal, `NO_ANSWER` or `OTHER_BYTES`.

    A REFUSAL IS NEVER REPEATED, A LOST CONNECTION IS (si#1355), each further attempt with a line of its own.

    THE BODIES ARE BYTES ALREADY READ (si#1239), never paths: `release:maven` hands it the one reading it held
    against the evidence, and the checksums it derived from that reading, so nothing on disk is read again
    and nothing staged after the comparison can be sent."""
    base = repository_url(registry)
    for relative, data in bodies:
        status = _put(f"{base}/{relative}", data, token) or _again(f"{base}/{relative}", relative, data, token)
        if not 200 <= status < 300:
            return status, relative
    return 0, ""


def _again(url: str, relative: str, data: bytes, token: str) -> int:
    """How a file ends whose PUT got no answer (si#1355): an HTTP status, `NO_ANSWER` or `OTHER_BYTES`.

    THE FILE IS READ BACK BEFORE IT IS SENT AGAIN, because no answer does not say it was not stored, and a version
    is immutable (si#330): the tested bytes are done, other bytes stop the release. Any other answer to the reading
    decides nothing, and the PUT is asked instead. `maven-metadata.xml` is not compared, for `held`'s reason."""
    for attempt, pause in enumerate(PAUSES, start=2):
        log.warn(f"no answer to the upload of {relative}; attempt {attempt} of {len(PAUSES) + 1} in {pause:g} s")
        time.sleep(pause)
        status, there = (askagain.Answer(0) if _is_metadata(relative) else _get(url, token))[:2]
        if 200 <= status < 300:
            return status if there == data else OTHER_BYTES
        status = _put(url, data, token)
        if status:
            return status
    return NO_ANSWER


def _modules(spec: artifactschema.MavenEntry, name: str) -> list[str]:
    """The modules `name` publishes, refusing an empty declaration by name.

    REQUIRED, and it would have been easy to make optional. Gradle knows which publications exist and
    this command does not - so without a declaration there is nothing to read back, and a publish that
    verifies nothing is the defect the read-back was added for. A product with one artifact writes a list
    of one.
    """
    declared = spec.modules
    if isinstance(declared, str):
        declared = [declared]
    if not isinstance(declared, (list, tuple)) or not declared:
        raise ValueError(
            f"artifact '{name}' declares no `modules:`; a jar publish is verified by asking the registry "
            f"for each module's POM, so this command has to be told which coordinates to expect - gradle "
            f"knows its publications and this command does not. One artifact is a list of one")
    wrong = [item for item in declared if not isinstance(item, str) or not item]
    if wrong:
        raise ValueError(f"artifact '{name}': `modules:` is a list of module NAMES, and "
                         + ", ".join(repr(item) for item in wrong) + " is not one")
    return [str(item) for item in declared]


def _resolved(spec: artifactschema.MavenEntry, name: str, tag: str) -> str:
    """The version `build:maven-pack` stages and `release:maven` uploads, one answer for both (si#1216).

    A `--tag` IS A RELEASE TAG: `vX.Y.Z` publishes `X.Y.Z`, by `vsix.release_version`, the mapping the vsix
    commands use. Anything else is refused rather than passed on, because a published Maven version cannot be
    taken back; before si#1216 `v1.2.3` went to gradle verbatim. A `tag:` declared on the entry is the
    product's own constant and stays as written - a snapshot such as `0.1.0-SNAPSHOT` is one.
    """
    if tag:
        return release_version(tag, f"artifact '{name}'")
    resolved = spec.tag or ""
    if not resolved:
        raise ValueError(
            f"artifact '{name}' has no tag: declare `tag:` in the `{SECTION}:` section for a constant "
            f"one, or pass --tag for a version that is only known after a build")
    return resolved


def _to_pack(document: Mapping[str, Any], name: str,
             tag: str) -> tuple[artifactschema.MavenEntry, list[str], str, str, Path]:
    """`build:maven-pack`'s manifest half, decided with nothing running (si#928): the entry, its modules,
    the pinned image, the version and the staging directory, which has to lie inside the output root."""
    spec = _declared(document, name, "build:maven-pack")
    modules = _modules(spec, name)
    pinned = docker.pinned_image(spec.image or "", f"artifact '{name}'",
                                 hint="a published jar names the JDK and Gradle it was built with")
    resolved = _resolved(spec, name, tag)
    target = _inside_the_output_root(context.current().root, spec.path or "", name)
    return spec, modules, pinned, resolved, target


def pack(name: str = "", tag: str = "") -> int:
    """Stage the jars `name` declares into its `path:` as a Maven file repository (si#344 C.3), in a container
    that is handed no token (si#1309) and, in a job that can publish, gets a throwaway copy of the tree (si#1311)."""
    spec, modules, pinned, resolved, target = _to_pack(context.current().manifest_data(), name, tag)
    group = spec.group or ""
    root = context.current().root
    relative = spec.path or ""

    docker.ensure_docker()
    # si#319: the tree this container writes has to be the CALLER'S, not merely writable.
    fault = docker.ownership_fault([outputs.root()], root)
    if fault:
        log.error(fault)
        raise ValueError(fault)
    if target.exists():
        shutil.rmtree(target)
    target.mkdir(parents=True)
    (root / GRADLE_HOME).mkdir(parents=True, exist_ok=True)
    (root / GRADLE_HOME / INIT_SCRIPT).write_text(init_script_text(f"{WORKDIR}/{relative}"), encoding="utf-8")

    log.info(f"staging {group}:{{{','.join(modules)}}}:{resolved} into {relative} with `gradle {AGGREGATE_TASK}`")
    # si#412: named, labelled, and removed if this run is interrupted.
    container, lifecycle = docker.lifecycle()
    with buildcopy.tree("build:maven-pack", [relative]) as tree:
        line = docker_argv(pinned, tree.root(), None, pack_argv(resolved), lifecycle, env=GRADLE_ENV)
        with docker.stopped_on_interrupt(container):
            rc = stream(line)
        if rc == 0:
            tree.bring_back()
    if rc != 0:
        log.error(f"`gradle {AGGREGATE_TASK}` failed (rc={rc}; see output above)")
        return rc
    missing = unstaged(target, group, modules, resolved, spec.gradle_plugins or ())
    if missing:
        log.error(f"`gradle {AGGREGATE_TASK}` exited 0 and staged nothing for {', '.join(missing)} at {resolved} "
                  f"under {relative}. A module without a `maven-publish` publication has nothing to publish "
                  f"and does not fail for it - which is what this check exists to catch")
        return 1
    log.ok(f"staged {len(modules)} module(s) as {group}:*:{resolved} into {relative}")
    return 0


def _to_push(document: Mapping[str, Any], name: str,
             tag: str) -> tuple[artifactschema.MavenEntry, list[str], str]:
    """`release:maven`'s manifest half, decided with nothing running (si#928): the entry, with its registry
    refused unless it is GitHub's, its modules and the version."""
    spec = _declared(document, name, "release:maven")
    repository_url(spec.registry or "", checked=True)
    return spec, _modules(spec, name), _not_a_snapshot(_resolved(spec, name, tag), name, PUSH_COORDINATE)


def _not_a_snapshot(version: str, name: str, coordinate: str) -> str:
    """`version`, unless it is a snapshot: then a refusal saying neither `test:maven` nor `release:maven` takes one
    (si#1239, Marco 2026-12-19). Gradle stages a snapshot under timestamped names (`core-1.0-20261218.213359-1.jar`,
    measured by the review), so the test would call every jar missing, and a release publishes only what a test
    ran. `build:maven-pack` still stages one; uploading it is the product's own command. Reopen if a product
    wants to publish snapshots through `release:maven`."""
    if is_snapshot(version):
        raise ValueError(
            f"artifact '{name}': {version} is a snapshot, and test:maven and release:maven publish no snapshot - "
            f"Gradle stages it under timestamped file names, and {coordinate} publishes only what a test ran. Place "
            f"release:maven for a tagged version (`--tag vX.Y.Z`); a snapshot upload is your own command")
    return version


def push(name: str = "", tag: str = "", dry_run: bool = False) -> int:
    """Upload what `build:maven-pack` staged for this version and read it back (si#344 C.3).

    ONLY TESTED BYTES (si#1239, si#938's one rule, Marco: "check the whole file set"): before the token is asked
    for, every file in each coordinate's version directory but the checksums must be what the bound `test:maven`
    record ran, by `group:module:version` and the id over the whole set (`staged_id`, `results.untested`); a file
    added, removed or changed after the test is refused, and so is a coordinate no test ran. Each file is read
    once, and what is uploaded is that reading: the set's bytes and, beside each, the four checksums derived from
    them (`bodies`). No staged checksum byte reaches the registry, and nothing changed on disk since is sent.

    A RE-RUN FINISHES WHAT AN EARLIER RUN BEGAN (si#1284, `held`): a file already in the registry with the tested
    bytes is done, only the missing ones are uploaded, and one different file refuses the release. When the registry
    does not answer for a file, nothing is uploaded and the run is red, with one exception: 401 or 403 to the first
    question, where the real run proceeds with a warning (si#330: a token that may not read is not a version that
    is taken).

    `dry_run` (si#1239, si#1251's shape): every check and that comparison, then each file it would upload; nothing
    is uploaded. It needs the token, as a real run does, and that exception is RED here: a
    rehearsal that cannot tell what the real run would meet is none (si#1284). It cannot rehearse the write.
    """
    spec, modules, resolved = _to_push(context.current().manifest_data(), name, tag)
    (registry, group) = (spec.registry or "", spec.group or "")
    root = context.current().root
    relative = spec.path or ""
    staging = (root / relative).resolve()
    markers = spec.gradle_plugins or ()
    missing = unstaged(staging, group, modules, resolved, markers)
    if missing:
        raise ValueError(f"nothing staged for {resolved} under {relative}: run `build:maven-pack` first "
                         f"(missing: {', '.join(missing)})")
    # Each file is read ONCE: the ids compared with the evidence and the bytes uploaded are one reading, so
    # nothing re-staged in between slips through.
    read = [(g, a, jar, _version_dir(staging, g, a, resolved), read_set(_version_dir(staging, g, a, resolved)))
            for g, a, jar in staged_coordinates(group, modules, markers)]
    if results_mod.refused_untested(
            PUSH_COORDINATE,
            [(reference(g, a, resolved), {id_} if (id_ := id_of(found, a, resolved, jar)) else set())
             for g, a, jar, _, found in read],
            "run test:maven on these modules with its result bound to `evidence`, then release"):
        return 1
    sent = [body for _, _, _, here, found in read
            for body in bodies(here.relative_to(staging).as_posix(), found)]

    token = githubpackages.token()
    counted = f"{len(modules)} module(s)" + (f" and {len(markers)} plugin marker(s)" if markers else "")
    # si#330, si#1284: what the registry already holds is decided BEFORE anything is uploaded, because the
    # alternative is a half-replaced coordinate.
    there = held(registry, sent, token)
    if there.different:
        log.error(f"{repository_url(registry)} answers for {group}:*:{resolved} with other bytes than the tested "
                  f"ones, so nothing was uploaded:\n  "
                  + "\n  ".join(there.different)
                  + "\nLook at that answer first, or run it again: an empty body or a login page is not the "
                    "registry's file. If the file really differs, cut a new version, because a release version is "
                    "immutable there. A re-run finds the same bytes only if the same commit, JDK and Gradle packed "
                    "them and the build writes no time or random value into them")
        return 1
    if there.unread:
        unread = f"could not read {there.unread} back from {repository_url(registry)}"
        if not there.may_not_read:
            log.error(f"{unread}, so whether it holds other bytes than the tested ones is not known, and an upload "
                      f"beside it could leave a version of two origins. Nothing was uploaded; run it again")
            return 1
        if dry_run:
            log.error(f"{unread}, so this rehearsal cannot tell what the release would meet there. The token may "
                      f"not read the registry:\n" + githubpackages.scope_advice())
            return 1
        log.warn(f"{unread}, so whether this version is already published is not known. Proceeding, because that is "
                 f"a token that may not read rather than a version that is taken")
        there = there._replace(missing=sent)
    if not there.missing:
        log.ok(f"{counted} at {resolved} are already at {repository_url(registry)}, all {len(there.same)} file(s) with "
               f"the tested bytes: nothing to upload")
        return 0
    already = f"; {len(there.same)} already there with the tested bytes" if there.same else ""
    if dry_run:
        log.ok(f"dry run: would upload {len(there.missing)} file(s) of {counted} at {resolved} to "
               f"{repository_url(registry)}{already}, each tested or derived from a tested file, and upload nothing:\n  "
               + "\n  ".join(relative for relative, _ in there.missing)
               + (f"\nThe token read {len(there.same)} file(s) back" if there.same else
                  "\nThe registry answered 404 for every file, which shows no file and not that the token has access")
               + "; that does not prove it may write there, which only the upload shows")
        return 0
    log.info(f"uploading {len(there.missing)} file(s) of {counted} at {resolved} to "
             f"{repository_url(registry)}{already}")
    status, refused = upload(registry, there.missing, token)
    if status == NO_ANSWER:
        log.error(f"no answer to the upload of {refused} in {len(PAUSES) + 1} attempts: the connection to "
                  f"{repository_url(registry)} was lost or timed out. Run it again: what is already there with the "
                  f"tested bytes is not sent twice")
        return 1
    if status == OTHER_BYTES:
        log.error(f"{repository_url(registry)} holds {refused} with other bytes than the tested ones, seen after an "
                  f"upload of it got no answer. Nothing more was uploaded. If something else publishes this version, "
                  f"stop it; a release version is immutable there")
        return 1
    if status != 0:
        log.error(f"the registry refused {refused} (HTTP {status})\n"
                  f"if it refused rather than the network, the usual cause is a token without the package "
                  f"scopes:\n" + githubpackages.scope_advice())
        return 1

    state, missing_back = verify(registry, group, modules, resolved, token, markers)
    if state == ABSENT:
        log.error(f"every upload was accepted and {repository_url(registry)} does not carry "
                  f"{', '.join(_with_group(group, m) + f':{resolved}' for m in missing_back)}")
        return 1
    if state == UNKNOWN:
        log.warn(
            f"uploaded, but this command could not VERIFY it: {repository_url(registry)} answered neither "
            f"200 nor 404 for the modules' POMs. That is a token that may not read the registry, or a "
            f"request that never arrived - not evidence that the jars are missing.\n"
            + githubpackages.scope_advice())
        return 0
    # WHAT THE OK LINE MAY CLAIM (si#330, si#1284): this run uploaded what `held` found missing, and what it
    # found there held the tested bytes - a release version, since no snapshot reaches here.
    log.ok(f"uploaded {len(there.missing)} file(s) and read back {counted} at {resolved} at "
           f"{repository_url(registry)}{already}")
    return 0


# --- test:maven (si#1239) ---------------------------------------------------------------------------------
#
# Rule 6 asks for a test result about every artifact a release publishes, and a staged maven artifact had none:
# firn (#1595) could stage its jars and not place `release:maven`. This is that test, over what
# `build:maven-pack` staged, and its record is what `release:maven` holds the upload against.

TEST_COORDINATE = "test:maven"
PUSH_COORDINATE = "release:maven"

#: The classifiers no staged jar may carry when `with:` names none: a sources or javadoc jar publishes the
#: source, which firn's private registry must not (firn #1594). `[]` forbids none.
FORBIDDEN_CLASSIFIERS = ("sources", "javadoc")

#: The globs no entry of a staged jar may match when `with:` names none; `**` is any number of directories,
#: none included. `[]` forbids none.
FORBIDDEN_ENTRIES = ("**/*.java",)


def reference(group: str, module: str, version: str) -> str:
    """The name a `test:maven` run records a module under, and `release:maven` looks it up by. Pure."""
    return f"{group}:{module}:{version}"


def _version_dir(staging: Path, group: str, module: str, version: str) -> Path:
    """Where `module` at `version` sits in a Maven layout under `staging`. Pure."""
    return staging.joinpath(*group.split("."), module, version)


def _sha256_of(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


#: The checksum files Gradle writes beside each staged file, by suffix, with the algorithm each names. They are
#: derived from the file they sit beside, so the set a test runs leaves them out (si#1239); `test:maven` holds
#: each staged one to its file as a diagnosis, and `release:maven` uploads none of them, only the four it derives
#: from the bytes it read (`bodies`). `.asc.sha1` is a checksum of a signature, and the `.asc` itself is in the set.
CHECKSUMS = {".md5": "md5", ".sha1": "sha1", ".sha256": "sha256", ".sha512": "sha512"}


def is_checksum(name: str) -> bool:
    """Whether the file `name` is a checksum of another (`CHECKSUMS`). Pure."""
    return any(name.endswith(suffix) for suffix in CHECKSUMS)


class Read(NamedTuple):
    """One version directory read once (si#1239): each file of the set by name with its hex digest per
    algorithm, the checksum files with their bytes, and the files that could not be read."""
    files: dict[str, dict[str, str]]
    checksums: dict[str, bytes]
    unreadable: dict[str, str]
    data: dict[str, bytes]


def read_set(here: Path) -> Read:
    """Every file in `here`, read ONCE: the set (all but checksums) hashed with every algorithm a checksum may
    name, the checksums kept as bytes, and an unreadable file named with why. A missing directory is empty."""
    files: dict[str, dict[str, str]] = {}
    checksums: dict[str, bytes] = {}
    unreadable: dict[str, str] = {}
    held: dict[str, bytes] = {}
    try:
        listed = sorted(here.iterdir()) if here.is_dir() else []
    except OSError as refused:   # gone, or not listable, between the question and the listing
        return Read({}, {}, {here.name + "/": str(refused)}, {})
    for path in listed:
        if not path.is_file():
            continue
        try:
            data = path.read_bytes()
        except OSError as refused:
            unreadable[path.name] = str(refused)
            continue
        if is_checksum(path.name):
            checksums[path.name] = data
        else:
            held[path.name] = data
            files[path.name] = {algorithm: hashlib.new(algorithm, data).hexdigest()
                                for algorithm in CHECKSUMS.values()}
    return Read(files, checksums, unreadable, held)


def bodies(directory: str, found: Read) -> list[tuple[str, bytes]]:
    """What `release:maven` uploads for one version directory, in upload order: each file of the set as read,
    followed by its four checksums as bare hex DERIVED from those bytes, the directory's own metadata last
    (si#1239). A staged checksum file is never sent: only its first word is a digest anyone checked, and the
    rest of the file would be published untested.

    METADATA LAST, because a reader who sees the metadata first may resolve a version whose jar is not there yet.
    The module's own `maven-metadata.xml*`, beside the version directories, is never read here, so never sent: no
    test runs it, so it is no tested byte. si#436 measured that GitHub serves metadata of its own when one WAS
    uploaded (the module head); that a release with none uploaded resolves is not measured, and the first real
    upload shows it. Pure."""
    ordered = sorted(found.data, key=lambda name: (name.startswith("maven-metadata"), name))
    return [body for name in ordered
            for body in [(f"{directory}/{name}", found.data[name])]
            + [(f"{directory}/{name}{suffix}", found.files[name][algorithm].encode("ascii"))
               for suffix, algorithm in CHECKSUMS.items()]]


def staged_coordinates(group: str, modules: Sequence[str], markers: Sequence[str]) -> list[tuple[str, str, bool]]:
    """`pairs`, each with whether it carries a jar: a module does, a plugin marker does not. Pure."""
    return [(group, module, True) for module in modules] + [(*marker(plugin), False) for plugin in markers]


def staged_id(here: Path, module: str, version: str, jar: bool = True) -> str:
    """The id a run records for a coordinate: EVERY file of its version directory but the checksums - jars of
    every classifier, the POM, the Gradle `.module`, anything else staged there - as `name:sha256:<hex>`,
    sorted and comma-joined, so a refusal shows which file was added, removed or changed. "" when the POM is
    missing, a module's (`jar=True`) jar is missing, or a file cannot be read: no comparison reads that as tested."""
    return id_of(read_set(here), module, version, jar)


def id_of(found: Read, module: str, version: str, jar: bool = True) -> str:
    """`staged_id` over a directory already read by `read_set`, so a caller that read once compares that reading."""
    needed = [f"{module}-{version}.pom"] + ([f"{module}-{version}.jar"] if jar else [])
    if found.unreadable or any(name not in found.files for name in needed):
        return ""
    return ",".join(f"{name}:sha256:{digests['sha256']}" for name, digests in sorted(found.files.items()))


def checksum_problems(found: Read) -> list[str]:
    """Why a staged checksum file in `found` shows a broken staging: its file is not in the set, or it is not
    exactly that file's digest as bare hex, which is what Gradle writes. [] when every one holds. A diagnosis for
    `test:maven` only: `release:maven` uploads checksums it derives itself (`bodies`). Pure."""
    problems = []
    for name, data in sorted(found.checksums.items()):
        suffix = next(suffix for suffix in CHECKSUMS if name.endswith(suffix))
        base = found.files.get(name[:-len(suffix)])
        said = data.decode("ascii", "replace").strip().lower()
        if base is None:
            problems.append(f"{name} is the checksum of {name[:-len(suffix)]}, which is not staged")
        elif said != base[CHECKSUMS[suffix]]:
            problems.append(f"{name} does not name the {CHECKSUMS[suffix]} of {name[:-len(suffix)]}")
    return problems


def glob_matches(name: str, pattern: str) -> bool:
    """Whether the jar entry `name` matches `pattern`, segment by segment; `**` is zero or more segments and
    every other segment an `fnmatch` pattern that does not cross a `/`. Pure. (`PurePath.full_match` is 3.13;
    the wheel promises 3.11.)"""
    def match(parts: list[str], pats: list[str]) -> bool:
        if not pats:
            return not parts
        if pats[0] == "**":
            return any(match(parts[i:], pats[1:]) for i in range(len(parts) + 1))
        return bool(parts) and fnmatchcase(parts[0], pats[0]) and match(parts[1:], pats[1:])
    return match([p for p in name.split("/") if p], [p for p in pattern.split("/") if p])


def _local(tag: str) -> str:
    """An XML tag without its namespace: a POM is `{http://maven.apache.org/POM/4.0.0}project` or bare. Pure."""
    return tag.rsplit("}", 1)[-1]


def _children(element: ElementTree.Element) -> dict[str, str]:
    """An element's direct children by local name, each with its stripped text. Pure."""
    return {_local(child.tag): (child.text or "").strip() for child in element}


def _pom_problems(pom: Path, module: str, version: str) -> tuple[list[str], list[dict[str, str]]]:
    """What is wrong with the POM's own coordinate - it must name `module` as its artifactId and `version` -
    and the dependencies it declares, each as its children by local name."""
    try:
        root = ElementTree.parse(pom).getroot()
    except (ElementTree.ParseError, OSError) as unreadable:
        return [f"{pom.name} is not readable XML: {unreadable}"], []
    own = _children(root)
    dependencies = [_children(dependency) for section in root if _local(section.tag) == "dependencies"
                    for dependency in section if _local(dependency.tag) == "dependency"]
    return [f"{pom.name} names {key} {own.get(key)!r}, not {want!r}"
            for key, want in (("artifactId", module), ("version", version)) if own.get(key) != want], dependencies


def module_problems(here: Path, module: str, version: str, classifiers: Sequence[str],
                    entries: Sequence[str]) -> list[str]:
    """Why `module` at `version`, staged in `here`, is not fit to upload; [] when it is."""
    if not here.is_dir():
        return [f"nothing is staged for it ({here.name}/ does not exist)"]
    jar, pom = here / f"{module}-{version}.jar", here / f"{module}-{version}.pom"
    problems = [f"{path.name} is missing" for path in (jar, pom) if not path.is_file()]
    problems += [f"{module}-{version}-{classifier}.jar is staged, and `{classifier}` is a forbidden classifier"
                 for classifier in classifiers if (here / f"{module}-{version}-{classifier}.jar").exists()]
    for each in sorted(here.glob("*.jar")):
        try:
            with zipfile.ZipFile(each) as archive:
                names = archive.namelist()
        except (zipfile.BadZipFile, OSError) as unreadable:
            problems.append(f"{each.name} is not a readable jar: {unreadable}")
            continue
        hits = [name for name in names if any(glob_matches(name, pattern) for pattern in entries)]
        if hits:
            problems.append(f"{each.name} holds {len(hits)} forbidden entr{'y' if len(hits) == 1 else 'ies'} "
                            f"({', '.join(hits[:5])}{', ...' if len(hits) > 5 else ''})")
    if pom.is_file():
        problems += _pom_problems(pom, module, version)[0]
    return problems + _set_problems(here)


def _set_problems(here: Path) -> list[str]:
    """What else in `here` keeps the whole set from being uploaded (si#1239): a file that is neither a jar nor a
    POM and cannot be read (those two say so themselves), and a checksum that does not hold."""
    found = read_set(here)
    return [f"{name} cannot be read: {why}" for name, why in found.unreadable.items()
            if not name.endswith((".jar", ".pom"))] + checksum_problems(found)


def marker_problems(here: Path, plugin: str, version: str, group: str, with_jar: Sequence[str]) -> list[str]:
    """Why the marker of Gradle plugin `plugin` at `version`, staged in `here`, is not fit to upload; [] when it
    is (si#1239, Marco's option B'). A marker is a POM with no jar: a jar staged beside it is red, because the
    POM tells every consumer there is none. Its POM must name its own coordinate and depend on one of
    `with_jar`, the modules of this entry staged with a jar at `version` under `group` - a marker pointing at
    an implementation nobody stages resolves to nothing."""
    artifact = marker(plugin)[1]
    if not here.is_dir():
        return [f"nothing is staged for it ({here.name}/ does not exist)"]
    pom = here / f"{artifact}-{version}.pom"
    problems = [f"{each.name} is staged, and a plugin marker is a POM with no jar" for each in sorted(here.glob("*.jar"))]
    if not pom.is_file():
        return [*problems, f"{pom.name} is missing"]
    own, dependencies = _pom_problems(pom, artifact, version)
    problems += own + _set_problems(here)
    if not any(d.get("groupId") == group and d.get("artifactId") in with_jar and d.get("version") == version
               for d in dependencies):
        named = ", ".join(f"{d.get('groupId')}:{d.get('artifactId')}:{d.get('version')}" for d in dependencies)
        problems.append(f"{pom.name} depends on no module this entry stages with a jar at {version} "
                        f"({', '.join(f'{group}:{m}' for m in with_jar) or 'none is'}); it names "
                        f"{named or 'no dependency'}")
    return problems


def _listed(value: object, default: Sequence[str], key: str) -> tuple[str, ...]:
    """`value` as the list of strings it must be, or `default` when it is None. A string is refused rather than
    read: `tuple("sources")` is seven one-letter classifiers, and the default would be gone without a word.
    `with:` hands a body what the manifest wrote, and a list parameter's type is not checked on the way."""
    if value is None:
        return tuple(default)
    if not isinstance(value, (list, tuple)) or not all(isinstance(item, str) and item for item in value):
        raise ValueError(f"`{key}` is a list of non-empty strings, e.g. `{key}: [{', '.join(default)}]`, "
                         f"and {value!r} is not one; `[]` forbids nothing, and leaving it out keeps the default")
    return tuple(value)


def _to_check(document: Mapping[str, Any], name: str,
              tag: str) -> tuple[artifactschema.MavenEntry, list[str], str]:
    """`test:maven`'s manifest half, decided with nothing running (si#928): the entry, its modules and the
    version, by the same readers `build:maven-pack` and `release:maven` use, so all three name one version."""
    spec = _declared(document, name, TEST_COORDINATE)
    return spec, _modules(spec, name), _not_a_snapshot(_resolved(spec, name, tag), name, TEST_COORDINATE)


def check(name: str = "", tag: str = "", results: str = "", forbid_classifiers: list[str] | None = None,
          forbid_entries: list[str] | None = None) -> int:
    """Check every module the maven artifact `name` declares, and the marker of every plugin in its
    `gradle_plugins:`, as staged at the version, and write the verdict to `results` (si#1239). 0 when each is fit
    to upload; 1 after naming each that is not and why.

    THE RECORD is the one every evidence reader takes (`results`): an integer `verdict` and one run per
    coordinate, naming it `group:module:version` with the id of every file in its version directory but the
    checksums (`staged_id`), so `release:maven` holds what it uploads against what ran here. Written red too, so a red run says why. An earlier run's record is
    removed first, so a refused setup leaves none. NO MODULE IS RED, never green: there would be nothing the
    verdict is about."""
    ctx = context.current()
    record = results_mod.path_of(results) if results else None
    if record is not None:
        record.unlink(missing_ok=True)
    spec, modules, version = _to_check(ctx.manifest_data(), name, tag)
    group, relative = spec.group or "", spec.path or ""
    staging = (ctx.root / relative).resolve()
    classifiers = _listed(forbid_classifiers, FORBIDDEN_CLASSIFIERS, "forbid_classifiers")
    entries = _listed(forbid_entries, FORBIDDEN_ENTRIES, "forbid_entries")
    plugins = spec.gradle_plugins or ()
    runs = []
    for module in modules:
        here = _version_dir(staging, group, module, version)
        problems = module_problems(here, module, version, classifiers, entries)
        runs.append({"reference": reference(group, module, version), "id": staged_id(here, module, version),
                     "verdict": 1 if problems else 0, "problem": "; ".join(problems)})
    with_jar = [module for module in modules
                if (_version_dir(staging, group, module, version) / f"{module}-{version}.jar").is_file()]
    for plugin in plugins:
        here = _version_dir(staging, *marker(plugin), version)
        problems = marker_problems(here, plugin, version, group, with_jar)
        runs.append({"reference": reference(*marker(plugin), version),
                     "id": staged_id(here, marker(plugin)[1], version, jar=False),
                     "verdict": 1 if problems else 0, "problem": "; ".join(problems)})
    verdict = 0 if modules and all(run["verdict"] == 0 for run in runs) else 1
    if record is not None:
        record.parent.mkdir(parents=True, exist_ok=True)
        # Redacted: `problem` carries file and entry names from the product's staging, which no rule keeps free
        # of a secret.
        record.write_text(secrets.redact(json.dumps({
            "maven": name, "verdict": verdict, "forbid_classifiers": list(classifiers),
            "forbid_entries": list(entries), "runs": runs}, indent=2) + "\n"), encoding="utf-8")
    if not modules:
        log.error(f"artifact '{name}' declares no module, so nothing was checked and nothing is green")
    elif verdict == 0:
        log.ok(f"{len(modules)} module(s) of {group}:*:{version} staged under {relative}: jar and POM each, no "
               f"forbidden classifier or entry, each POM naming its own coordinate"
               + (f"; {len(plugins)} plugin marker(s), each a POM depending on one of them" if plugins else ""))
    else:
        log.error(f"{group}:*:{version} under {relative} is not fit to upload:\n  "
                  + "\n  ".join(f"{run['reference']}: {run['problem']}" for run in runs if run["verdict"]))
    return verdict
