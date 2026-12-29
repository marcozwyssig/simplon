"""A producer that exits 0 without writing its test result is a failed step (si#344 C.3, spec C.3).

A test result declared and never written would be "nothing to do" passing for "tested", which is the house
defect. So both dispatch paths - the generated module (`taskgen`) and `cli.assemble` - snapshot every test
result a command produces BEFORE its body runs, and `held` compares after it: a file that is absent, or no
newer than it was, was not written by this run. "Exists" would not do: yesterday's file exists.

Only `test-result` artifacts are watched. Which those are is read at run time from `artifacts:`, because the
generated module is rendered from the manifest's commands and does not carry the section.
"""
from __future__ import annotations

import json
from collections.abc import Callable, Mapping, Sequence, Set as AbstractSet
from contextvars import ContextVar
from pathlib import Path
from typing import NamedTuple

from simplon.manifest import artifactsection, context
from simplon.kernel import log

#: artifact name -> (its absolute path, its newest mtime_ns before the body ran, or None when absent)
Snapshot = dict[str, tuple[Path, "int | None"]]


def _section() -> dict:
    ctx = context.current()
    # The key literally, not `artifactsection.SECTION`: the refusal census resolves which section a read
    # takes by its literal key, and an unresolved one turns `test_every_unresolved_key_read_is_named` red.
    section = ctx.manifest_data().get("artifacts") or {}
    return section if isinstance(section, dict) else {}


def path_of(name: str) -> Path:
    """The absolute path of the `test-result` entry `name`, refused by name when it is not one."""
    return _test_result(context.current().manifest_data(), name)


def _test_result(document: Mapping[str, object], name: str) -> Path:
    """`path_of`'s reading of the document. Handed the DOCUMENT, so the refusal census walks it (si#928):
    every test body asks it first, before anything runs."""
    ctx = context.current()
    section = document.get("artifacts") or {}
    body = section.get(name) if isinstance(section, dict) else None
    if not isinstance(body, dict):
        raise ValueError(f"no artifact '{name}' in {ctx.manifest_path.name}'s `artifacts:` section")
    kind = str(body.get("kind", ""))
    if not artifactsection.is_a(kind, "test-result"):
        raise ValueError(f"artifact '{name}' is a `{kind}`, not a `test-result` - a test writes its verdict "
                         f"only to a test result")
    if not body.get("path"):
        raise ValueError(f"test result '{name}' declares no `path:` - a test result is what the test writes")
    return ctx.root / str(body["path"])


def _newest(path: Path) -> "int | None":
    if path.is_file():
        return path.stat().st_mtime_ns
    if path.is_dir():
        stamps = [p.stat().st_mtime_ns for p in path.rglob("*") if p.is_file()]
        return max(stamps) if stamps else None
    return None


#: si#1286, si#1321: where a job that takes one artifact from several cells or jobs finds each one's, as
#: `build/cells/<cell or job>/<the artifact's path:>`. `workflowgen` lays them down there.
CELLS_DIRECTORY = "build/cells"


def copies(path: Path) -> dict[str, Path]:
    """What several jobs handed on for the artifact at `path`: job -> its copy, {} for none (si#1321)."""
    root = context.current().root
    if not path.is_relative_to(root) or not (root / CELLS_DIRECTORY).is_dir():
        return {}
    return {job.name: job / path.relative_to(root) for job in sorted((root / CELLS_DIRECTORY).iterdir())
            if (job / path.relative_to(root)).exists()}


def before(produced: Sequence[str]) -> Snapshot:
    """Each produced artifact that is a test result, with its state before the body runs."""
    section = _section()
    out: Snapshot = {}
    for name in produced:
        body = section.get(name)
        if isinstance(body, dict) and artifactsection.is_a(str(body.get("kind", "")), "test-result"):
            path = path_of(name)
            out[name] = (path, _newest(path))
    return out


def held(snapshot: Snapshot, rc: int) -> int:
    """`rc`, unless it is 0 and a test result in `snapshot` was not written by this run: then 1."""
    if rc != 0:
        return rc
    root = context.current().root
    unwritten = [f"'{name}' ({path.relative_to(root) if path.is_relative_to(root) else path})"
                 for name, (path, then) in snapshot.items()
                 if (now := _newest(path)) is None or (then is not None and now <= then)]
    if unwritten:
        log.error(f"exited 0 and did not write the test result(s) {', '.join(unwritten)} - a test that "
                  f"wrote no result has not said it passed")
        return 1
    return 0


# --- a release reads its evidence (si#434) ------------------------------------------------------------
#
# Rule 6 binds every test result about what a release publishes to the release's `evidence` port. Binding
# is not reading: until si#434 no release body opened the record, so a release after a red test ran
# exactly like one after a green test. The read sits HERE, in the wrapper both dispatch paths put around a
# body, and not in the five release bodies - one reader cannot drift from four others.
#
# The record is the verdict record `test:image` writes, the one producer of a test result in the catalogue
# (measured over the eight reachable manifests on 2026-10-15: no product command produces one). Its contract
# is a JSON object with an integer `verdict`, 0 for green. Four answers are kept apart, because each
# sends the reader somewhere else: NOT WRITTEN (the test has not run here - run it), RED (it ran and
# failed - read its runs), NO VERDICT (something wrote the file, but nothing a release can read), and NO
# SUBJECT (si#439: green, but not saying what it ran - run it again).
#
# A green record is not yet evidence about what is published: one left from an earlier build reads green
# too (si#439). So each run names its `reference` and the daemon `id` that reference had, and the guard
# hands those to the body through `tested()`. The body compares them with what it pushes, because only
# it knows that; the wrapper knows no kind.

class Subject(NamedTuple):
    """One run a bound record says it made: the test result it came from, the reference it ran and the
    id that reference had when it ran (si#439)."""

    artifact: str
    reference: str
    id: str


#: What the evidence guard read for the body it is running: None outside a guard - the command binds no
#: evidence - and the subjects of every bound record inside one. Two values, because "bound to nothing" and
#: "bound to records that name nothing" are two answers, and only the guard can tell them apart.
_tested: ContextVar["tuple[Subject, ...] | None"] = ContextVar("tested", default=None)


def _record(path: Path) -> "dict | None":
    """The record's JSON object, or None when the file is not one."""
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError):
        return None
    return record if isinstance(record, dict) else None


def _verdict(record: "dict | None") -> "int | None":
    """The record's verdict, or None when it carries none."""
    verdict = record.get("verdict") if record is not None else None
    # `bool` is an int to Python and not a verdict here: `true` would otherwise read as verdict 1.
    return verdict if isinstance(verdict, int) and not isinstance(verdict, bool) else None


def _subjects(name: str, record: dict) -> "tuple[Subject, ...] | None":
    """What the record says it ran, or None when it does not say (si#439).

    A run names its subject with a `reference` and the `id` that reference had. A record with no run, or
    with a run missing either, names no subject: written before si#439, or by something that is not a
    test of what a release publishes."""
    runs = record.get("runs")
    if not isinstance(runs, list) or not runs:
        return None
    out = []
    for run in runs:
        reference = run.get("reference") if isinstance(run, dict) else None
        id_ = run.get("id") if isinstance(run, dict) else None
        if not (isinstance(reference, str) and reference and isinstance(id_, str) and id_):
            return None
        out.append(Subject(name, reference, id_))
    return tuple(out)
def evidence_of(spec: object) -> tuple[str, ...]:
    """The artifacts a command binds to its input ports that take a test result - its evidence, in port
    order. Read off the ports rather than off the port NAME `evidence`, so a product command whose input port
    takes a test result under another name is read too."""
    consumes = getattr(spec, "consumes", None) or {}
    return tuple(name for port in getattr(spec, "ports", ()) or ()
                 if port.direction == "input" and port.accepts == "test-result"
                 for name in consumes.get(port.name, ()))


def _read(evidence: Sequence[str]) -> "tuple[Subject, ...] | None":
    """The subjects of every record in `evidence`, or None after saying which record is not written, red,
    holds no verdict or names no subject.

    Every record is read before answering, because which of them failed is the whole content of the
    answer. A record with no subject is refused rather than read for its verdict alone (si#439, Marco's
    choice): a green verdict about something unnamed is the stale record this check exists to stop.

    si#1321: where several jobs ran one test, each on its platform, every job's copy is read. One that is absent is
    not seen here: the body holds every platform it publishes against what the records name.
    """
    root = context.current().root
    reasons: list[str] = []
    subjects: list[Subject] = []
    for name, path in ((name, path) for name in evidence for own in (path_of(name),)
                       for path in ([own] if own.exists() else []) + list(copies(own).values()) or [own]):
        shown = f"'{name}' ({path.relative_to(root) if path.is_relative_to(root) else path})"
        if not path.exists():
            reasons.append(f"{shown} has not been written - the test that produces it has not run here")
            continue
        record = _record(path) if path.is_file() else None
        verdict = _verdict(record)
        if record is None or verdict is None:
            reasons.append(f"{shown} holds no verdict - a release reads a JSON record with an integer "
                           f"`verdict`, the one `test:image` writes")
        elif verdict != 0:
            reasons.append(f"{shown} is red: verdict {verdict} - its `runs` say which run failed")
        elif (named := _subjects(name, record)) is None:
            reasons.append(f"{shown} is green but does not name what it tested - every run needs its "
                           f"`reference` and `id`; run the test again to write a record that does")
        else:
            subjects.extend(named)
    if reasons:
        log.error("nothing was published: the evidence this release is bound to does not say the test "
                  "passed\n  " + "\n  ".join(reasons))
        return None
    return tuple(subjects)


def guarded(evidence: Sequence[str], body: Callable[[], int]) -> int:
    """`body()`'s rc when every record in `evidence` is green and names its subject, else 1 without
    calling it. While the body runs, `tested()` answers what the records say they ran."""
    subjects = _read(evidence)
    if subjects is None:
        return 1
    token = _tested.set(subjects)
    try:
        return body()
    finally:
        _tested.reset(token)


def tested() -> "tuple[Subject, ...] | None":
    """What the bound evidence says it ran, for the release body to compare with what it publishes
    (si#439) - or None when the running command is bound to no evidence. The verdict is the wrapper's to
    read; whether the record is about THESE bytes only the body can say, because only it knows what it
    pushes."""
    return _tested.get()


# --- publish only tested bytes: the one rule (si#938) --------------------------------------------------
#
# Five release bodies asked `tested()` and each compared on its own, and they disagreed (si#938, measured
# 2026-12-07): two image copies published with no evidence bound, the tap and the image copies let a current
# record excuse a stale one, and the tap did not compare the reference at all. Decided (Marco, 2026-12-07):
# one rule, strict everywhere (si#553 spec goal 6), no evidence refuses in every body.

def untested(pairs: Sequence[tuple[str, AbstractSet[str]]]) -> list[str]:
    """Why the bound evidence is not about what a release would publish, or [] when it is.

    Each pair is a reference the release publishes and the ids its bytes have NOW (several where one image
    has two ids, the archive's manifest and config digest; none where the id cannot be read). Each reference
    needs a run that names it, and EVERY run that names it must carry one of those ids: a current record does
    not excuse a stale one (si#553 spec goal 6). No evidence bound (`tested()` is None) is one reason on its
    own: nothing says anything was tested."""
    subjects = tested()
    if subjects is None:
        return ["no evidence bound: nothing says what this release publishes was tested - bind the test's result "
                "to the command's `evidence` port with `consumes:`"]
    if not pairs:
        # no caller hands an empty list today; if one ever does, "compared nothing" must not read as "tested"
        return ["nothing to compare: the release named no reference it publishes, so the evidence cannot be "
                "held against anything"]
    reasons: list[str] = []
    for reference, ids in pairs:
        ran = [s for s in subjects if s.reference == reference]
        if not ran:
            reasons.append(f"{reference} was never tested: the evidence ran "
                           f"{', '.join(sorted({s.reference for s in subjects})) or 'nothing'}")
        elif not ids:
            reasons.append(f"{reference}: its id cannot be read, so it cannot be compared with what was tested")
        elif stale := sorted({s.id for s in ran if s.id not in ids}):
            reasons.append(f"{reference} changed after it was tested: the evidence ran {', '.join(stale)}, and it "
                           f"is {' or '.join(sorted(ids))} now")
    return reasons


def refused_untested(what: str, pairs: Sequence[tuple[str, AbstractSet[str]]], rerun: str) -> bool:
    """True, after saying why and what to run, when `untested(pairs)` has a reason; `what` names the release."""
    reasons = untested(pairs)
    if reasons:
        log.error(f"nothing was published: the evidence bound to {what} is not about what it would publish\n  "
                  + "\n  ".join(reasons) + f"\n  {rerun}")
    return bool(reasons)
