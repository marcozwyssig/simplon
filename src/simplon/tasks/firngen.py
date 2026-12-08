"""`build:model` (si#400 4b): run `firn gen` over a product's firn project, and refuse what firn only warns about.

firn v0.1.0 answers rc 0 when it KEEPS a file no template produces any more (W301) and when it appends a
protected region a template no longer produces (W300) - measured in the part 4 spec. The kept file still
defines a task class with a live KEY, so after a rename two classes carry one coordinate: green, and wrong.
`gen --format=json` names both in `diagnostics[].code`, and this reads it (spec decision 6).

It also does what `build model` did by hand-typed lists until 4b: firn v0.1.0 wrote every file 0600, so each
file firn reports is made 0644. The list is firn's own report, so it cannot go stale.

WHAT WENT, AND WHY (si#568, decided by Marco 2026-11-04). Until then this also refused a file holding only
firn's id line and every file firn reported DELETED. Since firn#966 (in docs/04 from v0.2.0 on) firn writes
no file whose template reported an error (rc 1), and refuses a run that would delete every file of a target
(E315, rc 1); an id line alone is now what a template with an empty body legitimately writes, and a partial
deletion is a regeneration firn names. Both refusals had become stricter second sources, measured by firn's
own session against its v0.5.0 tag; W300/W301 had not (rc 0 in firn), so they stay.

RCs (si#568 decisions 2, 5, 6): firn's code reaches the caller unchanged, including when its output is not
the JSON report (a usage text on 2, a product binary's registry refusal on 6). A red verdict that is the
kernel's own - firn said 0 - is 4 for W300/W301 ("output not current" in substance) and 1 for a run that
produced nothing or reported a file that is not there, and its line says the verdict is simplon's.
"""
import json
import posixpath
import shutil
import sys
from pathlib import Path

import typer

from simplon.adapters import docker, hostpath
from simplon.kernel import log
from simplon.kernel.run import Result
from simplon.manifest import context
from simplon.tasks import toolchain

#: firn's diagnostics that leave a file behind with rc 0 (docs/04 §2.5; still rc 0 in v0.5.0).
#: W301 (and the `kept` list below) stays for a product that pins firn older than v0.3.0 (si#645, Marco
#: 2026-11-13). From v0.3.0 on firn reports a renamed task's old file itself as W305 and exits 4 (measured on
#: v0.3.0..v0.11.0 and v0.21.0). Retire W301 here once no reachable manifest pins firn older than v0.3.0.
REFUSED = ("W300", "W301")
#: The kernel's own verdict for them: firn's OUTPUT_NOT_CURRENT, which is what they are in substance.
KEPT_RC = 4

#: firn's exit codes, as `ExitCode.java` names them in firn v0.21.0 (read for si#926; 7 is new in v0.6.0,
#: firn#1196, ADR 0105; 8 in v0.17.0, firn#1413). firn's `--help` lists none (measured on v0.2.0), so the
#: table cannot be read from the image; a firn release that adds a code is named "unknown" here until the
#: table follows.
FIRN_CODES: dict[int, str] = {
    0: "OK",
    1: "MODEL_ERROR - the model or a template is wrong; firn's diagnostics above say where",
    2: "USAGE - firn did not understand the command line",
    3: ("IO - firn could not read or write a file (no firn.toml where it started?), or, firn v0.20.0 on, the "
        "project calls Java functions and its firn.toml names no `[java] registry` (E118 above)"),
    4: "OUTPUT_NOT_CURRENT - firn kept a file it would have rewritten or deleted (W303/W304/W305/E316); see above",
    5: "RESOURCE_EXHAUSTED - firn ran out of a resource (memory, stack)",
    6: "DUPLICATE_REGISTRY_KEY - a product binary refused two functions under one key",
    7: ("BINARY_BOOTSTRAP - the model's only errors are E181 in the project's own files: its templates call "
        "Java functions only the product's own firn holds; build it with build:model-binary, `bootstrap: true` "
        "for the first build, and run this with `binary:`"),
    8: "PROJECT_FAILED - `firn projects run`: a project of the product failed or was skipped; its report says which",
    70: "INTERNAL - firn's own fault; report it to firn",
}
#: docker's own codes for a container that never ran the command.
DOCKER_CODES: dict[int, str] = {
    125: "docker could not start the container (image missing, or a bad run option)",
    126: "docker found the command but could not execute it",
    127: "docker could not find the command in the image",
}


def name_rc(rc: int, *, who: str, meanings: dict[int, str] | None = None) -> None:
    """One line on stderr saying what a non-zero rc of FIRN'S (or docker's) means, and nothing for 0.
    `meanings` overrides the table for one subcommand whose ordinary red has its own sense (`fmt --check`).
    Never handed a code the kernel decided: that line is the verdict's own (final review of si#568)."""
    if rc == 0:
        return
    meaning = (meanings or {}).get(rc) or FIRN_CODES.get(rc)
    if meaning:
        log.error(f"{who}: firn exited {rc}, {meaning}")
    elif rc in DOCKER_CODES:
        log.error(f"{who}: rc {rc} is docker's, not firn's: {DOCKER_CODES[rc]}")
    else:
        log.error(f"{who}: rc {rc} is unknown - not one of firn's codes (v0.21.0) nor docker's")


#: si#976: the seconds one firn container may run when the command names no `timeout`. A run that hangs is
#: neither green nor red, so there is always a limit; a run past it is stopped by name and red, and its line
#: says it hit the limit - the killed client's rc is never read as one of firn's codes. Measured on an
#: 8-core host (2026-12-07): simplon's own `build model` and `test model` 1.2-2.3 s through the launcher,
#: cleon-firn's `build:model-binary` 6 s warm and 144 s cold (the GraalVM native-image build). The bound is
#: that cold build's on a runner a few times slower, with room; a project that needs more says `timeout:`.
FIRN_TIMEOUT = 900


def no_limit(where: str, timeout: int) -> bool:
    """True, said, when `timeout` bounds nothing - the same answer `test:image` gives (si#554)."""
    if timeout > 0:
        return False
    log.error(f"{where}: `timeout: {timeout}` is no limit, and a run without one has no verdict; give "
              f"`timeout:` in seconds, greater than 0, or leave it out for {FIRN_TIMEOUT}")
    return True


def past_limit(where: str, what: str, result: Result, timeout: int) -> bool:
    """True, said, when the container ran past `timeout` and was stopped (`docker.run_container`, which
    removes it by name and says so itself when it cannot: the removal is not this line's to claim)."""
    if not result.timed_out:
        return False
    log.error(f"{where}: {what} did not finish within {timeout} s and was stopped; the run has no verdict "
              f"(simplon's, rc 1). Find what hangs, or raise `timeout:`")
    return True


#: si#918, A BRIDGE WITH A NAMED END (Marco, 2026-12-08): firn's cache, beside firn.toml, which `generate`
#: deletes before every `firn gen`. firn judges a generated file by the hash its cache recorded when there is a
#: record, and by the file's own id-line hash only when there is none. After a checkout, rebase or merge puts
#: back an older firn output that is consistent with its own id line, the record is the newer one's, and firn
#: calls the file a hand edit: W303, rc 4 (measured on v0.11.0, v0.19.0, v0.21.0). Without the record it
#: regenerates, and a real hand edit is still caught, as W304 rc 4. CI runs without a cache already.
#: The price, measured on v0.21.0: with no record, a task file left behind by a rename is no longer deleted
#: but kept as W305, rc 4, and deleted by hand.
#: REMOVE THIS when the firn release that closes firn#1478 (record and id line disagree, the file holds what
#: its id line says: not a hand edit) is pinned: bump the pin, drop the bridge, and turn
#: `test_a_checkout_over_a_stale_cache_...` into the e2e on the new pin without the deletion.
FIRN_CACHE = ".firn-cache"

_WORKDIR = "/workspace"
#: Where `firnBinary` leaves the product's own firn, relative to the firn project (firn docs/05 section 6).
BINARY = "build/firn/firn"


def generate(ctx: typer.Context, image: str = "", cwd: str | None = None, network: str | None = None,
             binary: str = "", timeout: int = FIRN_TIMEOUT) -> int:
    """Run `firn gen --format=json` in the pinned `image`, started in `cwd`, and rule on what it reports.
    With `binary`, the product's own firn (built by `build:model-binary`) runs instead of the image's."""
    where = ctx.command_path or "build:model"
    # `cwd:` through the gate the container line uses, BEFORE anything is deleted: an absolute path or a `..`
    # would otherwise name a `.firn-cache` outside the product root, deleted before `invocation` refused it.
    cache = context.current().root / toolchain._cwd(cwd, where) / FIRN_CACHE
    try:
        if cache.exists():
            shutil.rmtree(cache)                    # si#918's bridge; see FIRN_CACHE for when it goes
    except OSError as exc:
        log.error(f"{where}: cannot delete firn's cache {cache} ({exc}); firn would judge the generated files by "
                  f"its stale records - delete it by hand (simplon's verdict, rc 1)")
        return 1
    result = _run(where, image, ["gen", "--format=json"], cwd, network, binary, timeout)
    if result is None:
        return 1
    name_rc(result.rc, who=where)          # firn's own code only; a verdict of the kernel's says so itself
    return verdict(result.rc, result.out, context.current().root / (cwd or ""))


def validate(ctx: typer.Context, image: str = "", cwd: str | None = None, network: str | None = None,
             binary: str = "", timeout: int = FIRN_TIMEOUT) -> int:
    """Run `firn validate --format=json` over the product's firn project, and pass firn's rc through, named."""
    return _passed_through(ctx.command_path or "test:model", image, ["validate", "--format=json"], cwd,
                           network, binary, timeout)


def format_check(ctx: typer.Context, image: str = "", cwd: str | None = None, network: str | None = None,
                 timeout: int = FIRN_TIMEOUT) -> int:
    """Run `firn fmt --check` over the product's firn project, and pass firn's rc through, named."""
    return _passed_through(ctx.command_path or "test:model-format", image, ["fmt", "--check"], cwd, network, "",
                           timeout,
                           meanings={1: "not formatted as `firn fmt` would write it - the files are listed above; "
                                        "run `firn fmt` and commit the result"})


#: si#575: the Gradle property a product's own build script reads to go on past firn's rc 7 (firn v0.6.0, ADR
#: 0105). It is the script's, not firn's, so `firnBinary` itself still ends 0 or 1.
BOOTSTRAP_PROPERTY = "-Pfirn.bootstrap=true"
BOOTSTRAP = {"": False, "false": False, "true": True}


def model_binary(ctx: typer.Context, image: str = "", cwd: str | None = None, network: str | None = None,
                 bootstrap: str = "", timeout: int = FIRN_TIMEOUT) -> int:
    """Build the product's own firn - firn with the project's Java functions - in the `firn-builder` image
    (`gradle --offline firnBinary`, firn docs/05 section 6), then run it once (`--version`).

    THE ROOT IS MOUNTED AT ITS OWN PATH: the build writes `build/firn/lsp.args` with absolute paths, which
    must hold on the host too (firn docs/07 section 9). As the caller, no network by default, and
    `GRADLE_USER_HOME` at `<cwd>/.gradle`, the path firn's own reference command uses. Gradle's rc passes
    through; a build that is green and leaves no binary, or one that does not run, is red.
    """
    where = ctx.command_path or "build:model-binary"
    # case-blind, like `online`: workflowgen renders a step's `params: {bootstrap: true}` as `--bootstrap True`.
    # A `with:` pin arrives as written, so an unquoted YAML bool is refused before this (si#578).
    if bootstrap.strip().lower() not in BOOTSTRAP:
        raise ValueError(f"bootstrap must be 'true' (a product's first binary, firn v0.6.0 on) or 'false', got "
                         f"{bootstrap!r}")
    first = BOOTSTRAP[bootstrap.strip().lower()]
    if no_limit(where, timeout):
        return 1
    same = hostpath.translate(context.current().root)
    built = posixpath.join(same, cwd or "", BINARY)
    got = toolchain.invocation(where, image=image, argv=["gradle", "--offline", *([BOOTSTRAP_PROPERTY] if first else []), "firnBinary"],
                               workdir=same,
                               env={"GRADLE_USER_HOME": posixpath.join(same, cwd or "", ".gradle")},
                               caches=None, network=network or "none", cwd=cwd, extra=[])
    if got is None:
        return 1
    result = docker.run_container(*got, capture=False, timeout=timeout)
    if past_limit(where, "gradle firnBinary", result, timeout):
        return 1
    if result.rc != 0:
        log.error(f"{where}: gradle firnBinary exited {result.rc}; its output is above")
        return result.rc
    if not (context.current().root / (cwd or "") / BINARY).is_file():
        log.error(f"{where}: gradle was green and left no {BINARY} under {cwd or '.'} - nothing to run "
                  "(simplon's verdict, rc 1)")
        return 1
    got = toolchain.invocation(where, image=image, argv=["--version"], workdir=same, env=None, caches=None,
                               network=network or "none", cwd=cwd, extra=[], entrypoint=built)
    if got is None:
        return 1
    smoke = docker.run_container(*got, capture=True, timeout=timeout)
    if past_limit(where, f"{BINARY} --version", smoke, timeout):
        return 1
    if smoke.out.strip():
        print(smoke.out, end="" if smoke.out.endswith("\n") else "\n")
    if smoke.err.strip():
        print(smoke.err, file=sys.stderr, end="")
    name_rc(smoke.rc, who=f"{where} ({BINARY} --version)")
    return smoke.rc


def decorate(ctx: typer.Context, image: str = "", cwd: str | None = None, network: str | None = None,
             check: bool = False, timeout: int = FIRN_TIMEOUT) -> int:
    """Run `firn decorate --format=json` with the product's own firn, and say which of its three outcomes it
    was: nothing to decorate, changed (the files), refused (firn's diagnostics). si#940, for cleon-firn.

    THE PROJECT'S BINARY ONLY: a pair whose selector needs a Java function the running firn lacks is skipped in
    silence (firn docs/03 section 5.4), so the stock image's firn would under-decorate and say nothing.
    firn exits 0 for "nothing" and for "changed" alike, so the outcome is read from the report, never from the
    rc; firn's rc reaches the caller unchanged (1 under `--check` when a file would change). An rc 0 whose
    report says neither is simplon's rc 1: no verdict is not "nothing to decorate".
    """
    where = ctx.command_path or "build:model-decorate"
    result = _run(where, image, ["decorate", "--format=json", *(["--check"] if check else [])], cwd, network, BINARY,
                  timeout)
    if result is None:
        return 1
    try:
        report = json.loads(result.out)
    except ValueError:
        report = None
    changed = report.get("changed") if isinstance(report, dict) else None
    if isinstance(changed, list):
        for b in report.get("breaks") or []:
            print(f"firn: {b.get('file')}:{b.get('line')}:{b.get('column')}: '{b.get('text')}' names what a removed "
                  "decorator held, and resolves nowhere now", file=sys.stderr)
        if not changed and result.rc != 0:
            # "nothing to decorate" is a green word: a run firn ended red does not earn it, whatever it reported.
            log.error(f"{where}: firn reported no change and exited {result.rc}, so this is not 'nothing to "
                      "decorate'")
            name_rc(result.rc, who=where)
            return result.rc
        if not changed:
            print(f"{where}: nothing to decorate - every decorator is in step (firn said {result.rc})")
        else:
            print(f"{where}: {'would change' if check else 'changed'} {len(changed)} file(s), "
                  f"{report.get('added')} added, {report.get('removed')} removed:")
            for name in changed:
                print(f"  {name}")
        name_rc(result.rc, who=where, meanings={1: "a decorator would be added or removed - the files are listed "
                                                   "above; run it without --check to write them"} if check else None)
        return result.rc
    if result.rc == 0:
        log.error(f"{where}: firn said 0 without a decorate report, so it cannot be told whether anything was "
                  f"decorated (simplon's verdict, rc 1):\n{result.out}")
        return 1
    if isinstance(report, dict) and isinstance(report.get("error"), dict):
        error = report["error"]
        log.error(f"{where}: firn refused the pass: {error.get('message')}"
                  + (f"; {error['label']}" if error.get("label") else ""))
        for u in error.get("unsettled") or []:
            print(f"firn: {u.get('file')}:{u.get('line')}:{u.get('column')}: '{u.get('relation')}' adds or removes "
                  "a decorator in every round", file=sys.stderr)
    elif isinstance(report, list):
        log.error(f"{where}: firn refused the pass - the model does not resolve:")
        for d in report:                    # the diagnostics as `firn validate --format=json` writes them
            at = d.get("primary") or {}
            print(f"firn {d.get('code')}: {at.get('file')}:{at.get('line')}:{at.get('column')}: {d.get('message')}",
                  file=sys.stderr)
    elif result.out.strip():
        print(result.out, file=sys.stderr, end="" if result.out.endswith("\n") else "\n")
    name_rc(result.rc, who=where)
    return result.rc


def _passed_through(where: str, image: str, argv: list[str], cwd: str | None, network: str | None,
                    binary: str, timeout: int, meanings: dict[int, str] | None = None) -> int:
    """No verdict of the kernel's own (si#568 decision 2): firn's report is printed, its rc is the answer."""
    result = _run(where, image, argv, cwd, network, binary, timeout)
    if result is None:
        return 1
    if result.out.strip():
        print(result.out, end="" if result.out.endswith("\n") else "\n")
    name_rc(result.rc, who=where, meanings=meanings)
    return result.rc


def _run(where: str, image: str, argv: list[str], cwd: str | None, network: str | None,
         binary: str, timeout: int) -> Result | None:
    """One firn run in its container, or None when it cannot start or ran past `timeout` (the reason is
    printed)."""
    if no_limit(where, timeout):
        return None
    entrypoint = ""
    if binary:
        on_host = context.current().root / (cwd or "") / binary
        if not on_host.is_file():
            log.error(f"{where}: {binary} is not there under {cwd or '.'} - build the product's own firn first, with "
                      f"a command on `build:model-binary`")
            return None
        entrypoint = posixpath.join(_WORKDIR, cwd or "", binary)
    got = toolchain.invocation(where, image=image, argv=argv, workdir=_WORKDIR, env=None, caches=None,
                               network=network, cwd=cwd, extra=[], entrypoint=entrypoint)
    if got is None:
        return None
    result = docker.run_container(*got, capture=True, timeout=timeout)
    if result.err.strip():
        print(result.err, file=sys.stderr, end="")
    return None if past_limit(where, "firn", result, timeout) else result


def verdict(rc: int, out: str, root: Path) -> int:
    """0 only when firn succeeded, reported at least one file (or ran no template at all, si#594), left nothing
    it only warns about, named no template that matches nothing (W105, si#713), and every file it reported is
    there and is now 0644. `root` is firn's project root,
    which the reported paths are relative to. A non-zero rc is firn's and comes back unchanged."""
    try:
        report = json.loads(out)
        diagnostics, files = report["diagnostics"], report["files"]
    except (ValueError, KeyError, TypeError):
        log.error(f"build:model: firn's output is not its JSON report (rc {rc}), so nothing can be ruled on:\n{out}")
        return rc or 1
    for d in diagnostics:
        print(f"firn {d.get('code')}: {d.get('message')}", file=sys.stderr)
    for w in report.get("warnings") or []:      # firn v0.10.0 on: W101-W105 here, no longer on stderr (si#594)
        print(f"firn {w.get('sentence')} ({w.get('where')})", file=sys.stderr)
    if rc != 0:
        return rc
    bad = 0
    for path in files.get("kept", []):
        log.error(f"build:model: firn kept {path}, which no template produces any more but which holds a protected "
                  f"region. It still defines what it defined - move its region's content where it belongs, then "
                  f"delete the file (simplon's verdict, rc {KEPT_RC}: firn said 0)")
        bad = KEPT_RC
    refused = sorted({str(d.get("code")) for d in diagnostics if d.get("code") in REFUSED})
    if refused:
        log.error(f"build:model: {', '.join(refused)} - firn left a protected region no template produces, with "
                  f"rc 0; see above (simplon's verdict, rc {KEPT_RC})")
        bad = KEPT_RC
    # si#713: firn counts only the templates that resolve, so a templates entry that matches nothing (W105)
    # also gives `run.templates` 0. Any W105 is red, whatever the other targets produced (the maintainer's
    # decision); the warning is identified by its sentence's prefix, which is all firn's report carries.
    unresolved = [w for w in report.get("warnings") or [] if str(w.get("sentence", "")).startswith("W105")]
    if unresolved:
        log.error("build:model: a templates entry in firn.toml names no template (W105 above), so what it was meant "
                  "to generate is not generated - fix the name in firn.toml (simplon's verdict, rc 1: firn said 0)")
        bad = bad or 1
    produced = [*files.get("written", []), *files.get("unchanged", []), *files.get("upToDate", [])]
    if not produced:
        # si#594: `run.templates` (firn v0.9.0 on) counts the templates the run's targets select. 0 is a project
        # with nothing to generate; a missing count (older firn) is not a zero, so that run stays refused.
        templates = (report.get("run") or {}).get("templates")
        if templates == 0 and unresolved:
            return bad
        if templates == 0:
            log.warn("build:model: firn ran no template - the project selects none, so there is nothing to "
                     "generate (firn said 0)")
            return bad
        unknown = ("" if templates is not None else "; this firn does not say how many templates it ran (v0.9.0 "
                   "on does), so a project with none cannot be told from one whose templates wrote nothing")
        log.error("build:model: firn reported no file at all - nothing was generated, which is not done "
                  f"(simplon's verdict, rc 1: firn said 0){unknown}")
        return 1
    for name in produced:
        path = root / name
        if not path.is_file():
            log.error(f"build:model: firn reported {name}, and it is not there (simplon's verdict, rc 1)")
            bad = bad or 1
            continue
        path.chmod(0o644)
    return bad
