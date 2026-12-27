"""Handing an artifact from one job to the next (si#344 C.4, spec C.6).

A generated workflow runs commands in jobs, and GitHub gives every job a fresh machine. An artifact one job
produces is therefore not on the disk of the next job, however the manifest orders the two commands. The
`produces:`/`consumes:` edges already say which artifact goes from which command to which; this module reads
them per job and says what has to cross: the consumer's job needs the producer's job, the producer's job uploads
after its last producing step, the consumer's job downloads before its first step (si#789: it had been before its
first consuming step, but a verbatim step can read a handed-over file too - simplon's `publish` checks the wheel's
version and uploads it to PyPI in `run:`/`uses:` steps before any command consumes `dist` - and the hand-off cannot
see what a verbatim step reads. Fetching first costs nothing: the artifact comes from another job, and no step of
this one produces it, or nothing would be downloaded).

Producer and consumer in one job hand nothing over: the files are already there.

WHAT IS REFUSED, and every one is a diagnosis: the workflow it would have written does not work, or works by
accident.
- A consumer whose producer runs in no job of this workflow, for an artifact with no `registry:`: nothing would
  put it there. A release's evidence is the sharp case, because the push does not read it and would be green
  with no test run (decided 2026-10-14, si#344).
- A step consuming before the step of its own job that produces it: rule 5, one job wide. The order is the
  manifest's and is not changed here.
- An artifact produced in more than one job, or in a matrix job, and consumed in a job that does not produce
  it: GitHub refuses a second upload under one name in one run, and which one to take would be a guess.
  si#1321: not so for the jobs that run a release's producers per platform: an archive and a test record that several of
  them made cross as parts, each under a name of its own, because their readers put them together.
- An artifact with no `path:` that crosses: there is no file to hand over. An image lives in one job's docker
  daemon, and the next job's daemon has it only when the runner happens to be shared. Unless the consuming step
  also takes an artifact WITH a path on a port that verifies it against the evidence
  (`artifactschema.VERIFIED_AGAINST_EVIDENCE`, rule 6's single source) (si#789), and that archive's last producer
  in the job is the build of the image the evidence's producer tested - the last one before it (si#1004, Marco's
  exact rule: any other order pushes bytes the test did not see, or refuses ones it did): that one crosses and
  carries it - `build image` writes the image's OCI archive in the same bake, and `release push-image` reads the
  image's declaration and pushes the archive. The refusal names both builds. When the job produces none of the
  evidence the consumer reads (bound with `registry:`, so no test in it saw a build), there is no order to check
  and the archive crosses; `release:image` holds its digests against the evidence at run time (Marco's decision B
  on si#1004). On any other port the image is refused as before.
- An artifact whose name cannot be written safely, or whose `path:` tar would store somewhere else.
- An artifact whose `path:` covers what the consuming job runs (`covers_what_runs`, si#1311).
- A producer job that runs only under an `if:` its consumer does not share: a skipped job is not red.
- Jobs that need each other: GitHub refuses the file, far from the cause.

This module knows nothing about YAML or GitHub's steps; `workflowgen` writes them.
"""
from __future__ import annotations

import posixpath
import re
from collections.abc import Iterable, Mapping, Sequence, Set
from pathlib import PurePosixPath
from typing import TYPE_CHECKING, NamedTuple

from simplon.adapters.tools import BIN_DIR
from simplon.model import artifactschema

if TYPE_CHECKING:
    from simplon.manifest.artifactsection import Declared
    from simplon.model.command import TaskCommand


class Run(NamedTuple):
    """One job as the hand-off sees it. `steps[i]` holds the (command path, spec) of every leaf step `i` runs -
    one for a leaf, the plan for an aggregate, none for a verbatim step. `matrix` is true for a job with a
    `strategy:`, which runs once per entry. `needs` is what the product declared; `condition` is the
    job-level `if:` as text, empty for none. `takes` (si#1286) names the platform cells of the matrix job it needs whose
    files this job takes, each cell's under a name of its own. `part` (si#1321): one of the jobs that run the release's
    producers, each for its platforms, so what two of them make are the parts of one artifact."""

    job: str
    steps: "tuple[tuple[tuple[str, TaskCommand], ...], ...]"
    matrix: bool = False
    needs: tuple[str, ...] = ()
    condition: str = ""
    takes: tuple[str, ...] = ()
    part: bool = False


class Handoff(NamedTuple):
    """What one job gains: the jobs it must wait for (only those the hand-off adds), the artifacts it uploads
    AFTER step i, and those it downloads BEFORE step i. `cells` (si#1286): an artifact that crosses out of a matrix job ->
    the cells whose file does, on the matrix job every cell some job takes and on a taking job its own."""

    needs: tuple[str, ...] = ()
    uploads: Mapping[int, tuple[str, ...]] = {}
    downloads: Mapping[int, tuple[str, ...]] = {}
    cells: Mapping[str, tuple[str, ...]] = {}
    #: si#1321: an artifact several jobs made a part of -> the jobs whose part crosses: every one on the job that takes
    #: them, its own on the job that made it.
    parts: Mapping[str, tuple[str, ...]] = {}


def _bound(sides: Mapping[str, tuple[str, ...]]) -> tuple[str, ...]:
    return tuple(artifact for names in sides.values() for artifact in names)


def _verified(spec: "TaskCommand") -> set[str]:
    """The artifacts `spec` consumes on a port whose body holds them against the evidence it consumes
    (`artifactschema.VERIFIED_AGAINST_EVIDENCE`, the single source rule 6 widens on): only such a port may carry
    an image across a job boundary (si#789, Marco's rule-6 ruling)."""
    return {artifact for port, names in spec.consumes.items() for artifact in names
            if (spec.task, port) in artifactschema.VERIFIED_AGAINST_EVIDENCE}


def _carrier(spec: "TaskCommand", artifact: str, path: str, job: str, maker: str, test: str, pinned: str = "") -> str:
    """The way out a pathless artifact has when `spec`'s task reads a port that verifies against the evidence
    (si#997): the artifact on that port, written beside it by `maker`, the build of `artifact` the evidence's
    producer `test` saw - the last one in `job` before `test` ("" when `job` produces none of the evidence, which
    then comes from a registry: the last in the job, though any build would do). si#1004: the
    hand-off had read the first producer, then the last in the job; neither is the build that was tested. "" for a
    task with no such port, where running producer and consumer in one job is the only way out. `pinned` is the
    platform `maker`'s `with:` pins (si#1094, firn's `build builder`): such a build writes no archive, so the way
    out moves the pin to `ci: { params: }` first."""
    ports = [port for port in artifactschema.PORTS.get(spec.task, ())
             if (spec.task, port.name) in artifactschema.VERIFIED_AGAINST_EVIDENCE]
    if not ports:
        return ""
    bound = " or ".join(f"`{port.name}:`" for port in ports)
    kinds = " or ".join(dict.fromkeys(f"`{port.accepts}`" for port in ports))
    before = f" before '{test}'" if test else ""
    if pinned:
        return (f"'{maker}', the last command in job '{job}' that produces '{artifact}'{before}, pins `platform: "
                f"{pinned}` in `with:` and so writes no archive: move that pin to `ci: {{ params: }}`, which narrows "
                f"ci.yml alone, bind a {kinds} artifact with a `path:` as {bound} on '{maker}' and on '{path}', and it "
                f"crosses as that archive; or ")
    return (f"bind a {kinds} artifact with a `path:` as {bound} on '{maker}', the last command in job '{job}' that "
            f"produces '{artifact}'{before}, and on '{path}', and it crosses as that archive; or ")


#: Where a leaf runs in its job: (step, place in the step's leaves, command path). Tuples order as the job runs.
_At = tuple[int, int, str]


def _evidence(spec: "TaskCommand") -> list[str]:
    """The test results `spec` consumes: the artifacts on its input ports that accept `test-result`."""
    ports = {port.name for port in artifactschema.PORTS.get(spec.task, ())
             if port.direction == "input" and port.accepts == "test-result"}
    return [artifact for port, names in spec.consumes.items() if port in ports for artifact in names]


def published(specs: Iterable["TaskCommand"]) -> set[str]:
    """si#1321: the artifacts of which a release needs one copy: what a publishing command consumes, and the test results
    anything reads as evidence. Made again in a second job, the copy that was tested need not be the one that goes out."""
    return {name for spec in specs for name in (_bound(spec.consumes) if spec.publishes else _evidence(spec))}


def _pinned(spec: "TaskCommand | None", artifacts: Mapping[str, "Declared"]) -> str:
    """The platform a `build:image` command's `with:` pins, "" for none (si#1094): such a build writes no archive -
    unless it is the one platform the image declares, which narrows nothing ("" too)."""
    if spec is None or spec.task != "build:image":
        return ""
    pinned = str(spec.with_.get("platform") or "")
    images = [artifacts[name] for name in spec.produces.get("image", ()) if name in artifacts]
    return "" if pinned and images and images[0].platforms == (pinned,) else pinned


def _refuse_untested_archive(where: str, path: str, spec: "TaskCommand", artifact: str, source: str,
                             made: Mapping[tuple[str, str], list[_At]], artifacts: Mapping[str, "Declared"],
                             specs: Mapping[str, "TaskCommand"]) -> None:
    """Refuse `artifact` (no `path:`) crossing from `source` to `path` unless it crosses as an archive holding the
    build that was tested (si#1004, Marco's exact rule): for every evidence `spec` consumes that `source` produces,
    the last build of `artifact` before the evidence's last producer must be the last producer of an archive `spec`
    reads on a port that verifies against the evidence (si#789). The test saw the image the daemon held when it ran,
    and the archive uploaded is the one its last producer wrote: only when they are one command's output is what
    crosses what was tested.

    When `source` produces none of the evidence `spec` reads (Marco's decision B on si#1004: the evidence comes
    from a registry, bound with `registry:`, so no test in this job saw any build), there is no order to check: any
    archive `source` produces crosses, and `release:image` holds the archive's digests against the evidence at run
    time (`image._untested_in_archive`). With no archive at all there is still no file to hand over."""
    builds = made[(artifact, source)]
    archives = sorted(other for other in _verified(spec) - {artifact}
                      if artifacts.get(other) is not None and artifacts[other].path)
    holders = [(other, made[(other, source)][-1]) for other in archives if (other, source) in made]
    anchors = [made[(result, source)][-1] for result in _evidence(spec) if (result, source) in made]
    seen = [(anchor, [build for build in builds if build[:2] < anchor[:2]]) for anchor in anchors]
    checks = [(anchor, before[-1]) for anchor, before in seen if before]
    if not holders:
        test, tested = (checks[0][0][2], checks[0][1]) if checks else ("", builds[-1])
        raise ValueError(
            f"{where}: '{path}' consumes '{artifact}' from job '{source}', and '{artifact}' declares "
            f"no `path:`, so there is no file to hand over - "
            f"{_carrier(spec, artifact, path, source, tested[2], test, _pinned(specs.get(tested[2]), artifacts))}run its "
            f"producer and '{path}' in one job")
    for anchor, tested in checks:
        if any(holder == tested for _, holder in holders):
            continue
        other, holder = holders[0]
        raise ValueError(
            f"{where}: '{path}' consumes '{artifact}' from job '{source}' as the archive '{other}', and that archive "
            f"holds a build that was not tested - '{anchor[2]}' (step {anchor[0] + 1}) tested the '{artifact}' "
            f"'{tested[2]}' (step {tested[0] + 1}) built, and '{other}' holds the one '{holder[2]}' "
            f"(step {holder[0] + 1}) built; produce '{other}' on '{tested[2]}' and on no command after it in job "
            f"'{source}', or run '{anchor[2]}' after '{holder[2]}' with no other build of '{artifact}' between")


#: si#1024: the characters upload-artifact rejects in an artifact `name:` - a SECOND SOURCE. Copied from
#: `invalidArtifactNameCharacters` in @actions/artifact's `path-and-artifact-name-validation`, as bundled into
#: actions/upload-artifact's `dist/upload/index.js` at the commit the major tag `workflowgen.UPLOAD_ACTION` names
#: (v4) pointed to on 2026-12-11, ea165f8d65b6e75b540449e92b4886f43607fa02. v4 moves; a v4 that moves on is NOT
#: detected - `test_handoff` only turns red when the tag in `UPLOAD_ACTION` changes. Beside it, `${{` is refused
#: because GitHub evaluates it in `with: name:`. Nothing else about a name is refused: the name reaches no shell
#: and no glob, because the archive it crosses in is named by `workflowgen.archive_name`, which encodes
#: everything but letters, digits and `. _ - ~`.
UPLOAD_ARTIFACT_REFUSES = ('"', ":", "<", ">", "|", "*", "?", "\r", "\n", "\\", "/")


def _relocated(path: str) -> bool:
    """True when tar would store `path` somewhere other than where it is read: GNU tar strips a leading `/` and
    `../` (exit 0, "Removing leading"), so the consumer would find nothing at the path."""
    posix = PurePosixPath(path)
    return posix.is_absolute() or ".." in posix.parts or re.match(r"[A-Za-z]:", path) is not None


def covers_what_runs(path: str) -> bool:
    """True when `path` is the checkout itself, lies in `.git`, or holds or lies in `tools.BIN_DIR`, the directory of
    the programs the kernel fetched and runs (si#1311). What another job or a container wrote never comes in at such a
    path: every later launcher and git line of the job would run it. Compared without regard to case, because a macOS
    or Windows disk opens `.GIT` as `.git`.

    NOT LOOKED AT: the launcher, its venv and the product's task modules. Where they lie is the product's layout, and
    an artifact declared over them (`src`, say) is the product's own statement about its sources."""
    posix = PurePosixPath(posixpath.normpath(path).casefold())
    tools = PurePosixPath(BIN_DIR)
    return posix == PurePosixPath(".") or posix.parts[0] == ".git" or tools.is_relative_to(posix) or posix.is_relative_to(tools)


def plan(workflow: str, runs: Sequence[Run], artifacts: Mapping[str, "Declared"]) -> dict[str, Handoff]:
    """Every job's hand-off, or a ValueError naming the workflow, the job and the artifact."""
    first: dict[str, dict[str, tuple[int, str]]] = {}
    last: dict[str, dict[str, int]] = {}
    made: dict[tuple[str, str], list[_At]] = {}
    for run in runs:
        for at, leaves in enumerate(run.steps):
            for place, (path, spec) in enumerate(leaves):
                for artifact in _bound(spec.produces):
                    first.setdefault(artifact, {}).setdefault(run.job, (at, path))
                    last.setdefault(artifact, {})[run.job] = at
                    made.setdefault((artifact, run.job), []).append((at, place, path))
    specs = {path: spec for run in runs for leaves in run.steps for path, spec in leaves}
    matrix = {run.job: run.matrix for run in runs}
    condition = {run.job: run.condition for run in runs}
    added: dict[str, set[str]] = {run.job: set() for run in runs}
    needs: dict[str, list[str]] = {run.job: [] for run in runs}
    uploads: dict[str, dict[int, list[str]]] = {run.job: {} for run in runs}
    downloads: dict[str, dict[int, list[str]]] = {run.job: {} for run in runs}
    cells: dict[str, dict[str, tuple[str, ...]]] = {run.job: {} for run in runs}
    parts: dict[str, dict[str, tuple[str, ...]]] = {run.job: {} for run in runs}
    partial = {run.job for run in runs if run.part}
    carried: dict[tuple[str, str], dict[str, str]] = {}    # (consuming job, its source) -> artifact -> who makes it there
    for run in runs:
        fetched: set[str] = set()
        for at, leaves in enumerate(run.steps):
            for path, spec in leaves:
                for artifact in _bound(spec.consumes):
                    where = f"workflow '{workflow}', job '{run.job}'"
                    makers = last.get(artifact, {})
                    if run.job in makers:
                        made_at, maker = first[artifact][run.job]
                        if made_at > at:
                            raise ValueError(
                                f"{where} runs '{path}' (step {at + 1}) before '{maker}' (step {made_at + 1}), and "
                                f"'{path}' consumes '{artifact}', which '{maker}' produces - put '{maker}' first")
                        # si#1321: its own part is here, and the other machines' are not.
                        others = {job: after for job, after in makers.items() if job != run.job}
                        if not (others and makers.keys() <= partial
                                and (artifact in _verified(spec) or artifact in _evidence(spec))):
                            continue
                        makers = others
                    declared = artifacts.get(artifact)
                    if not makers:
                        if declared is not None and declared.registry:
                            continue
                        raise ValueError(
                            f"{where}: '{path}' consumes '{artifact}', and no job in this workflow produces it - "
                            f"run its producer in a job here, or give '{artifact}' a `registry:` it is fetched from")
                    pathless = declared is None or not declared.path
                    split = (len(makers) > 1 or run.job in last.get(artifact, {})) and makers.keys() <= partial and (
                        pathless or artifact in _verified(spec) or artifact in _evidence(spec))
                    if len(makers) > 1 and not split:
                        raise ValueError(
                            f"{where}: '{path}' consumes '{artifact}', which is produced in more than one job: "
                            f"{', '.join(repr(job) for job in makers)} - one run uploads an artifact once, so "
                            f"produce it in one job, or run '{path}' in a job that produces it itself")
                    for source, after in makers.items():
                        taken = matrix[source] and source in run.needs and bool(run.takes)
                        if matrix[source] and not taken:
                            raise ValueError(
                                f"{where}: '{path}' consumes '{artifact}', which job '{source}' produces, and '{source}' "
                                f"runs once per matrix entry - one run uploads an artifact once, so produce it in a "
                                f"job without `strategy:`, or run '{path}' in '{source}'")
                        if declared is None or not declared.path:
                            _refuse_untested_archive(where, path, spec, artifact, source, made, artifacts, specs)
                            continue
                        if "${{" in artifact:
                            raise ValueError(
                                f"{where}: '{path}' consumes {artifact!r} from job '{source}', so it would be "
                                f"uploaded under that name, and the name holds a `${{{{` expression. GitHub would "
                                f"evaluate it in `with: name:`, so the artifact would be uploaded under a name other "
                                f"than the one written, and a job rerun alone could look for another - name the "
                                f"artifact as it is spelt, or run its producer and '{path}' in one job")
                        refused = [repr(c) for c in UPLOAD_ARTIFACT_REFUSES if c in artifact]
                        if refused:
                            raise ValueError(
                                f"{where}: '{path}' consumes {artifact!r} from job '{source}', so it would be "
                                f"uploaded under that name, and upload-artifact rejects {', '.join(refused)} in an "
                                f"artifact name - rename it without "
                                f"{'that character' if len(refused) == 1 else 'those characters'}, or run its "
                                f"producer and '{path}' in one job")
                        if _relocated(declared.path):
                            raise ValueError(
                                f"{where}: '{path}' consumes '{artifact}' from job '{source}', and its `path:` "
                                f"'{declared.path}' is absolute or leaves the checkout, so tar would store it somewhere "
                                f"else and '{path}' would find nothing there - give '{artifact}' a path inside the "
                                f"checkout")
                        if covers_what_runs(declared.path):
                            raise ValueError(
                                f"{where}: '{path}' consumes '{artifact}' from job '{source}', and its `path:` "
                                f"'{declared.path}' covers what this job runs: the checkout itself, `.git`, or `{BIN_DIR}`, "
                                f"where the kernel keeps the programs it fetched (si#1311) - give '{artifact}' the path "
                                f"of what '{path}' reads, a directory or a file of its own")
                        if condition[source] and condition[source] != condition[run.job]:
                            # A skipped producer skips its consumer through `needs:`, and a skipped job is not red.
                            # Before C.4 the consumer failed on the missing file; now the run would be green with
                            # nothing done.
                            raise ValueError(
                                f"{where}: '{path}' consumes '{artifact}' from job '{source}', which runs only "
                                f"`if: {condition[source]}`, and job '{run.job}' does not - when '{source}' is skipped "
                                f"GitHub skips '{run.job}' with it, and a skipped job is not a red one; give both jobs "
                                f"the same `if:`, or run '{path}' in '{source}'")
                        if split:
                            parts[run.job][artifact] = tuple(makers)
                            parts[source][artifact] = (source,)
                        if taken:
                            cells[run.job][artifact] = run.takes
                            cells[source][artifact] = tuple(dict.fromkeys((*cells[source].get(artifact, ()), *run.takes)))
                        carried.setdefault((run.job, source), {})[artifact] = first[artifact][source][1]
                        if artifact not in fetched:
                            fetched.add(artifact)
                            downloads[run.job].setdefault(0, []).append(artifact)
                        if artifact not in uploads[source].get(after, []):
                            uploads[source].setdefault(after, []).append(artifact)
                        if source not in needs[run.job] and source not in run.needs:
                            needs[run.job].append(source)
                            added[run.job].add(source)
    _acyclic(workflow, {run.job: (*run.needs, *needs[run.job]) for run in runs}, added,
             partial - {"release", "artifacts"}, carried, published(specs.values()))
    return {run.job: Handoff(tuple(needs[run.job]),
                             {at: tuple(names) for at, names in uploads[run.job].items()},
                             {at: tuple(names) for at, names in downloads[run.job].items()}, cells[run.job], parts[run.job])
            for run in runs}


def _acyclic(workflow: str, needs: Mapping[str, tuple[str, ...]], added: Mapping[str, set[str]],
             parts: Set[str] = frozenset(), carried: Mapping[tuple[str, str], Mapping[str, str]] | None = None,
             single: Set[str] = frozenset()) -> None:
    """Refuse jobs that wait for each other, through the hand-off or the product's own `needs:`. `added` is the
    edges the hand-off contributed (job -> jobs it was made to wait for); a loop with none of them is the
    product's own, and is not blamed on artifacts. `parts` are the jobs a release's `ci: native:` derived (si#1321),
    `carried` what crosses on each edge and who makes it, and `single` what must be made once (`published`): only for the
    rest is a preparation, which makes it in every job, a way out."""
    done: set[str] = set()

    def visit(job: str, trail: tuple[str, ...]) -> None:
        if job in done:
            return
        if job in trail:
            loop = (*trail[trail.index(job):], job)
            head = f"workflow '{workflow}': jobs need each other: {' -> '.join(loop)}"
            if not any(b in added.get(a, ()) for a, b in zip(loop, loop[1:])):
                raise ValueError(f"{head} - the jobs' own `needs:` form the loop; remove one of them")
            if parts & set(loop):
                # Point at the key, not at the jobs: the product wrote neither of them.
                inputs = {name: maker for a, b in zip(loop, loop[1:]) if a in parts
                          for name, maker in (carried or {}).get((a, b), {}).items()}
                said = ", ".join(f"'{name}' (made by '{maker}')" for name, maker in inputs.items())
                once = sorted(single & inputs.keys())
                out = (f"{', '.join(repr(name) for name in once)} goes out with the release or is the record of a test, so it "
                       f"is made once: take the key off, or let nothing on that machine consume it" if once else
                       "Name the command that makes it in `ci: prepare:`, whose commands run on every machine, or take "
                       "the key off")
                raise ValueError(
                    f"{head} - the release aggregate's `ci: native:` put {', '.join(sorted(parts & set(loop)))} on a machine "
                    f"of its own, and something there consumes what a job after it makes: {said}. {out}")
            raise ValueError(
                f"{head} - an artifact one of them consumes is produced by a job that waits for it; move a "
                f"producer or a consumer so the jobs form a chain")
        for other in needs.get(job, ()):
            visit(other, (*trail, job))
        done.add(job)

    for job in needs:
        visit(job, ())
