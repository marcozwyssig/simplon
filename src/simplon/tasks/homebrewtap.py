"""A generated Homebrew formula, checked before it reaches a tap (si#536).

`check` is the body of `test:homebrew-formula`. It runs `brew audit` and `brew style` on the formula in a
throwaway local tap inside the pinned brew image (`homebrewclosure.BREW_IMAGE`), and it checks what audit
does not (measured: a wrong sha256 passes audit): the formula's `sha256` against the local wheel, and on a
real run against PyPI's digest for that wheel too, and every resource's `sha256` against PyPI's.

`online` says which run this is, with no default, because the two are different checks: `false` on a dry
run, whose formula carries the placeholder URL (`homebrewformula.PLACEHOLDER`) that `--online` and `--new`
are red on (measured), and `true` after the PyPI upload. It is a string, not a bool: a bool parameter is a
CLI flag, and a step's `params: {online: false}` is rendered as a value a flag cannot take.

THE RECORD IS WRITTEN FOR EVERY VERDICT, RED INCLUDED, AND FOR NOTHING ELSE. A release reads it as evidence
(`results.tested()`): its one run names the formula's path as `reference` and the file's digest as `id`, so a
formula changed after the test is not the one the record vouches for. A run that reaches no verdict (a bad
`online`, a missing input, an audit container that did not get to audit) writes none and removes the one an
earlier run left, so yesterday's green does not outlive today's refusal. A FAILED PYPI LOOKUP IS ONE OF THOSE:
a 5xx, a timeout or a 404 ("not listed yet") says nothing about the formula, so it is a TaskRefused naming the
file and the cause, never a red verdict. Red is what PyPI answered: no such file, or another sha256.

`tap` is the body of `release:homebrew-tap`. It commits the formula as `Formula/<name>.rb` to the tap
repository with the GitHub App token the workflow mints (`GH_APP_TOKEN`, si#534), through `adapters.repofile`
(si#535), and says which of its three outcomes it reached: `written <sha>`, `already current` or `refused:
<reason>`. Only `refused` returns 1. IT COMMITS ONLY THE TESTED BYTES: the formula's digest must be the `id`
of a run the bound evidence names (`results.tested()`), so a formula changed after its test, or one with no
evidence bound at all, is refused before GitHub is asked. AND ONLY WHAT PYPI SERVES: a formula with the
dry-run placeholder url is refused, and right before the commit its url and sha256 are compared with PyPI's
file for the wheel, because evidence from an `online: false` run never asked PyPI. A lookup that fails is a
refusal too, never a commit. A FORMULA FOR A NATIVE BINARY (si#1268, url a release asset's API URL) asks no PyPI:
its evidence fetched the asset; the kernel's download strategy is committed before it (`homebrewbinary`). One with its
dry run's placeholder url is refused as the wheel's is (si#1300).
"""
from __future__ import annotations

import hashlib
import json
import re
import shlex
from collections.abc import Mapping
from pathlib import Path
from typing import Any, NamedTuple
from urllib.parse import unquote, urlparse

from simplon.adapters import docker, pypi, repofile
from simplon.kernel import log, secrets
from simplon.kernel.run import run
from simplon.manifest import artifactsection, context, results as results_mod
from simplon.manifest.context import TaskRefused
from simplon.model import artifactschema
from simplon.tasks import homebrewbinary, homebrewformula
from simplon.tasks.homebrewformula import Resource

COORDINATE = "test:homebrew-formula"
TAP_COORDINATE = "release:homebrew-tap"
#: The variable the workflow hands the minted app token in (`workflowgen.APP_TOKEN_ENV`, si#534).
APP_TOKEN_ENV = "GH_APP_TOKEN"
ARTIFACTS = "artifacts"
ONLINE = ("true", "false")

#: Seconds the audit container may take: tapping, the formula API download, audit and style.
AUDIT_TIMEOUT_S = 900

TAIL_LINES = 20
_RC = re.compile(r"^--- simplon (audit|style) rc=(\d+) ---$")
_TAPPED = re.compile(r"^--- simplon tapped sha256=([0-9a-f]{64}) ---$")
_QUOTED = r'"((?:[^"\\]|\\.)*)"'
_TOP_URL = re.compile(r"^  url " + _QUOTED)
_TOP_SHA = re.compile(r"^  sha256 " + _QUOTED)
_RESOURCE = re.compile(r"^  resource " + _QUOTED + r" do$")
_RES_URL = re.compile(r"^    url " + _QUOTED)
_RES_SHA = re.compile(r"^    sha256 " + _QUOTED)
_SDIST = re.compile(r"\.(tar\.gz|tar\.bz2|zip)$")


class Digests(NamedTuple):
    url: str
    sha256: str
    resources: list[Resource]


def _unruby(text: str) -> str:
    return re.sub(r"\\(.)", r"\1", text)


def _digests(text: str) -> Digests:
    """The formula's top-level `url` and `sha256`, and each resource block's. A formula without them is not
    one `build:homebrew-formula` rendered: a TaskRefused names what is missing."""
    url = sha = ""
    resources: list[Resource] = []
    current: dict[str, str] | None = None
    for line in text.splitlines():
        if current is not None:
            if line == "  end":
                if not current.get("url") or not current.get("sha256"):
                    raise TaskRefused(f"the formula's resource '{current['name']}' has no url or no sha256; "
                                      f"render it again with build:homebrew-formula")
                resources.append(Resource(current["name"], current["url"], current["sha256"]))
                current = None
            elif m := _RES_URL.match(line):
                current["url"] = _unruby(m.group(1))
            elif m := _RES_SHA.match(line):
                current["sha256"] = _unruby(m.group(1))
        elif m := _RESOURCE.match(line):
            current = {"name": _unruby(m.group(1))}
        elif m := _TOP_URL.match(line):
            url = _unruby(m.group(1))
        elif m := _TOP_SHA.match(line):
            sha = _unruby(m.group(1))
    if current is not None:
        raise TaskRefused(f"the formula's resource '{current['name']}' has no closing `end`; render it again "
                          f"with build:homebrew-formula")
    if not url or not sha:
        raise TaskRefused("the formula has no top-level url or no top-level sha256; render it again with "
                          "build:homebrew-formula")
    return Digests(url, sha, resources)


def digests(text: str) -> Digests:
    """The formula's top-level url and sha256 and its resources, as `_digests` reads them (si#1268's reader too)."""
    return _digests(text)


def formula_digests(text: str) -> tuple[str, list[Resource]]:
    """The formula's top-level `sha256` and each resource block, as `build:homebrew-formula` renders them."""
    found = _digests(text)
    return found.sha256, found.resources


def check(formula: str = "", wheel: str = "", results: str = "", online: str = "") -> int:
    """Audit the formula in the brew image, check its digests, and write the verdict record to `results`."""
    record = _results_path(results) if results else None
    # An earlier run's record goes before any refusal below, so its verdict does not outlive this run.
    if record is not None:
        record.unlink(missing_ok=True)
    # case-blind: workflowgen renders `params: {online: false}` as `--online False` (measured)
    given, online = online, online.strip().lower()
    if online not in ONLINE:
        raise TaskRefused(f"online must be 'true' (a real run, after the PyPI upload) or 'false' (a dry run), got "
                          f"{given!r}; bind it with `params:` on each of the two steps")
    ctx = context.current()
    formula_rel = Path(str(_entry(ctx.manifest_data(), formula, "formula", artifactschema.Homebrew_formulaEntry).path))
    wheel_dir = ctx.root / str(_entry(ctx.manifest_data(), wheel, "wheel", artifactschema.DirectoryEntry).path)
    path = ctx.root / formula_rel
    if not path.is_file():
        raise TaskRefused(f"{formula_rel} does not exist; render it first with build:homebrew-formula")
    raw = path.read_bytes()
    text = raw.decode("utf-8")
    found = _digests(text)
    meta = homebrewformula.wheel_meta(homebrewformula.the_wheel(wheel_dir))
    name = path.stem
    # brew taps `local/check/<stem>` and looks in it for the class `class_name(<stem>)`; a file named for
    # anything but the wheel would be a setup fault reported as a red audit
    wanted = re.sub(r"[-_.]+", "-", meta.name).lower()
    if name != wanted:
        raise TaskRefused(f"the formula file {formula_rel} is named {name!r}, and its wheel's formula is {wanted!r} "
                          f"(class {homebrewformula.class_name(meta.name)}); name the artifact's path "
                          f"{wanted}.rb")
    is_online = online == "true"

    problems = _top_problems(found, meta, is_online) + [p for r in found.resources for p in _resource_problems(r)]
    for line in problems:
        log.error(line)
    audit_rc, style_rc = audit(text, name, is_online)
    if audit_rc:
        log.error(f"brew audit is red on {formula_rel} (rc {audit_rc}); its output is above")
    if style_rc:
        log.error(f"brew style is red on {formula_rel} (rc {style_rc}); its output is above")
    verdict = 1 if problems or audit_rc or style_rc else 0
    if not is_online:
        log.info("online false: only `brew audit --strict` ran, and the formula's sha256 was compared with the "
                 "local wheel only; `--online --new` and the comparison with PyPI's digest run only on a real "
                 "run (online true)")
    if record is not None:
        record.parent.mkdir(parents=True, exist_ok=True)
        record.write_text(json.dumps({
            "formula": name, "verdict": verdict,
            "runs": [{"reference": formula_rel.as_posix(), "id": "sha256:" + hashlib.sha256(raw).hexdigest(),
                      "online": is_online, "audit_rc": audit_rc, "style_rc": style_rc, "problems": problems,
                      "verdict": verdict}]}, indent=2) + "\n", encoding="utf-8")
    if verdict == 0:
        log.ok(f"{formula_rel}: brew audit, brew style and every digest are green (online {online})")
    return verdict


def _top_problems(found: Digests, meta: homebrewformula.WheelMeta, online: bool) -> list[str]:
    """What is wrong with the formula's own url and sha256: against the local wheel always, and on a real run
    against PyPI's file for that wheel."""
    out = []
    if found.sha256 != meta.sha256:
        out.append(f"the formula's sha256 {found.sha256} is not the local wheel's {meta.sha256} "
                   f"({meta.filename}); render the formula from this wheel again")
    if not online:
        return out
    if found.url.startswith(homebrewformula.PLACEHOLDER):
        out.append(f"the formula's url {found.url} is the dry-run placeholder, and this is a real run (online "
                   f"true); render it with `source: pypi` after the upload")
    try:
        listed = pypi.files(meta.name, meta.version, index=homebrewformula.PYPI_INDEX)
    except pypi.PyPIError as e:
        raise TaskRefused(f"PyPI's digest for {meta.filename} could not be read, so there is no verdict on the "
                          f"formula's sha256: {e}") from e
    on_pypi = [f for f in listed if f.filename == meta.filename]
    if not on_pypi:
        out.append(f"PyPI lists {meta.name} {meta.version} but not as the file {meta.filename} (it lists: "
                   f"{', '.join(f.filename for f in listed) or 'no files'}); upload this wheel, or rerun once "
                   f"PyPI shows it")
    elif on_pypi[0].sha256 != found.sha256:
        out.append(f"PyPI's {meta.filename} has sha256 {on_pypi[0].sha256}, the formula {found.sha256}: the "
                   f"formula does not name the uploaded file. Render it again with `source: pypi`")
    return out


def _resource_problems(res: Resource) -> list[str]:
    """What is wrong with one resource: PyPI must list its url's file, with the sha256 the formula names."""
    filename = unquote(urlparse(res.url).path.rsplit("/", 1)[-1])
    stem = _SDIST.sub("", filename)
    if stem == filename or "-" not in stem:
        return [f"resource '{res.name}' has the url {res.url}, which names no sdist "
                f"(<name>-<version>.tar.gz); render the formula again with build:homebrew-formula"]
    version = stem.rsplit("-", 1)[1]
    try:
        listed = pypi.files(res.name, version, index=homebrewformula.PYPI_INDEX)
    except pypi.PyPIError as e:
        raise TaskRefused(f"resource '{res.name}': PyPI's digest for {filename} could not be read, so there is no "
                          f"verdict on its sha256: {e}") from e
    found = [f for f in listed if f.filename == filename]
    if not found:
        return [f"resource '{res.name}': PyPI lists {res.name} {version} but not the file {filename} (it lists: "
                f"{', '.join(f.filename for f in listed) or 'no files'}); render the formula again"]
    if found[0].sha256 != res.sha256:
        return [f"resource '{res.name}': PyPI's {filename} has sha256 {found[0].sha256}, the formula "
                f"{res.sha256}; render the formula again"]
    return []


def script(name: str, online: bool) -> str:
    """The bash the container runs: a throwaway tap, the formula from stdin into it, audit, then style."""
    quoted = shlex.quote(f"local/check/{name}")
    flags = "--strict --online --new" if online else "--strict"
    return "\n".join([
        "set -euo pipefail",
        "export HOMEBREW_NO_AUTO_UPDATE=1 HOMEBREW_NO_ANALYTICS=1",
        "brew tap-new --no-git local/check >&2",
        f'tapped="$(brew --repository local/check)/Formula/"{shlex.quote(name + ".rb")}',
        'cat > "$tapped"',
        'echo "--- simplon tapped sha256=$(sha256sum "$tapped" | cut -d" " -f1) ---"',
        "set +e",
        f"brew audit {flags} {quoted}",
        'echo "--- simplon audit rc=$? ---"',
        f"brew style {quoted}",
        'echo "--- simplon style rc=$? ---"',
    ])


def audit(text: str, name: str, online: bool) -> tuple[int, int]:
    """`(audit rc, style rc)` for the formula `text`, tapped as `local/check/<name>` in the brew image.

    The formula reaches the container on stdin, so no host path has to be readable by the image's own user,
    and the container reports the sha256 of the file it tapped: a file that is not the bytes sent (the record's
    `id`) is a TaskRefused. So is a run that does not print both result lines: it did not get to audit, and that
    is no verdict, never a red one.
    """
    # lazy: the closure module validates its pinned image at import, and the part above imports anywhere
    from simplon.tasks.homebrewclosure import BREW_IMAGE
    container, lifecycle = docker.lifecycle()
    argv = ["docker", "run", "--rm", "-i", "--network", "bridge", *lifecycle, BREW_IMAGE,
            "bash", "-c", script(name, online)]
    with docker.stopped_on_interrupt(container):
        result = run(argv, timeout=AUDIT_TIMEOUT_S, input_text=text)
    if result.timed_out:
        docker.remove(container)
        raise TaskRefused(f"auditing {name} in {BREW_IMAGE} took longer than AUDIT_TIMEOUT_S ({AUDIT_TIMEOUT_S} s) "
                          f"and was stopped; rerun it, and raise AUDIT_TIMEOUT_S if brew is that slow")
    if result.out:
        log.info(result.out.rstrip("\n"))
    rcs = parse(result.out, result.err)
    if any(rcs) and result.err.strip():
        log.info(result.err.rstrip("\n"))
    sent = hashlib.sha256(text.encode("utf-8")).hexdigest()
    tapped = [m.group(1) for line in result.out.splitlines() if (m := _TAPPED.match(line))]
    if tapped != [sent]:
        raise TaskRefused(f"the container tapped {tapped[0] if tapped else 'no file it reported'} as sha256, and the "
                          f"formula sent was {sent}: the verdict would be about other bytes than the record names, "
                          f"so there is none. Rerun it")
    return rcs


def parse(stdout: str, stderr: str) -> tuple[int, int]:
    """The audit and style rc lines the container printed. A missing one means the run never got there."""
    rcs: dict[str, int] = {}
    for line in stdout.splitlines():
        if m := _RC.match(line):
            rcs[m.group(1)] = int(m.group(2))
    missing = [step for step in ("audit", "style") if step not in rcs]
    if missing:
        tail = "\n".join((stderr.rstrip("\n") + "\n" + stdout).rstrip("\n").splitlines()[-TAIL_LINES:])
        raise TaskRefused(f"the brew run printed no {' and no '.join(missing)} result line, so it did not get to "
                          f"check the formula and there is no verdict. Last lines:\n{tail}")
    return rcs["audit"], rcs["style"]


def tap(formula: str = "", repository: str = "", branch: str = "main") -> int:
    """Commit the tested formula to the tap repository as Formula/<name>.rb."""
    if not repository:
        raise TaskRefused("which tap? bind `repository` as <owner>/<repo> with `with:` on the command, or pass "
                          "--repository")
    ctx = context.current()
    formula_rel = Path(str(_entry(ctx.manifest_data(), formula, "formula", artifactschema.Homebrew_formulaEntry,
                                  coordinate=TAP_COORDINATE).path))
    path = ctx.root / formula_rel
    if not path.is_file():
        raise TaskRefused(f"{formula_rel} does not exist; render it with build:homebrew-formula and check it "
                          f"with test:homebrew-formula first")
    raw = path.read_bytes()
    target = f"Formula/{path.stem}.rb"
    token = secrets.read(APP_TOKEN_ENV).strip()
    if not token:
        log.error(f"refused: {APP_TOKEN_ENV} is empty or not set, so {repository} was not asked. The workflow "
                  f"mints it for a `token: app` step (si#534): check the app's secrets; by hand, export a token "
                  f"that may write to {repository}")
        return 1
    digest = "sha256:" + hashlib.sha256(raw).hexdigest()
    if results_mod.refused_untested(TAP_COORDINATE, [(formula_rel.as_posix(), {digest})],
                                    "run test:homebrew-formula on it with its result bound to `evidence`, "
                                    "then release"):
        return 1
    found = _digests(raw.decode("utf-8"))
    if found.url.startswith(homebrewformula.PLACEHOLDER):
        log.error(f"refused: {formula_rel} carries the dry-run placeholder url; render it with source: pypi "
                  f"after the PyPI upload and test it with online: true")
        return 1
    if found.url == homebrewbinary.PLACEHOLDER:   # si#1300
        log.error(f"refused: {formula_rel} carries the dry-run placeholder url; render it with {homebrewbinary.BUILD} "
                  f"after release:github-attach, without --dry-run, and test it again. Nothing was committed")
        return 1
    if homebrewbinary.ASSET_URL.match(found.url):
        return _tap_binary(repository, branch, path, raw, token)
    name, version, wheel = _wheel_of(found.url, formula_rel)
    if unserved := _not_served(found, name, version, wheel):
        log.error(f"refused: {formula_rel}: {unserved}. Nothing was committed")
        return 1
    message = f"{path.stem} {version}"
    outcome = repofile.write(repository, branch, target, raw, message, token)
    if outcome.state is repofile.State.WRITTEN:
        log.ok(f"written {outcome.commit}: {target} on {branch} of {repository} ({message})")
        return 0
    if outcome.state is repofile.State.CURRENT:
        log.ok(f"already current: {target} on {branch} of {repository} holds these bytes, nothing was committed")
        return 0
    log.error(f"refused: {outcome.reason}")
    return 1


def _tap_binary(repository: str, branch: str, path: Path, raw: bytes, token: str) -> int:
    """si#1268: a formula whose url is a release asset's API URL. NO PYPI: the evidence's run fetched that asset in the
    brew image through the strategy and compared its sha256 (`where: image`), so the url and the digest were asked.
    The kernel's strategy goes first, as `lib/<file>`, so the tap never holds a formula requiring a file it lacks;
    each write has its own three outcomes, and either refused is red."""
    version = homebrewbinary.version_line(raw.decode("utf-8")) or "(no version)"
    message = f"{path.stem} {version}"
    landed = ""   # what the strategy's write did, for a refusal of the formula's after it
    for target, content in ((f"lib/{homebrewbinary.STRATEGY_FILE}", homebrewbinary.STRATEGY.encode("utf-8")),
                            (f"Formula/{path.stem}.rb", raw)):
        outcome = repofile.write(repository, branch, target, content, message, token)
        if outcome.state is repofile.State.WRITTEN:
            log.ok(f"written {outcome.commit}: {target} on {branch} of {repository} ({message})")
            landed = landed or f"{target} landed in commit {outcome.commit}"
        elif outcome.state is repofile.State.CURRENT:
            log.ok(f"already current: {target} on {branch} of {repository} holds these bytes, nothing was committed")
            landed = landed or f"{target} was already current"
        else:
            after = (f"; {landed}, so the tap holds the new strategy and the formula it had before. "
                     f"A re-run commits the formula" if landed else "")
            log.error(f"refused: {outcome.reason}{after}")
            return 1
    return 0


def _wheel_of(url: str, formula_rel: Path) -> tuple[str, str, str]:
    """`(name, version, file name)` of the wheel the formula's `url` names (`<name>-<version>-<tags>.whl`,
    where the name carries no `-`): what `build:homebrew-formula` wrote."""
    filename = unquote(urlparse(url).path.rsplit("/", 1)[-1])
    parts = filename.split("-")
    if not filename.endswith(".whl") or len(parts) < 5:
        raise TaskRefused(f"{formula_rel}'s url {url} names no wheel (<name>-<version>-<tags>.whl), so the "
                          f"commit cannot name the version; render it again with build:homebrew-formula")
    return parts[0], parts[1], filename


def _not_served(found: Digests, name: str, version: str, wheel: str) -> str:
    """Why the formula's url and sha256 are not what PyPI serves for `wheel`, or "" when they are. Asked right
    before the commit, because the evidence may have run with `online: false`, which never asked PyPI. A
    failed lookup is a reason too: no answer is not a match, and rerunning is safe."""
    try:
        listed = pypi.files(name, version, index=homebrewformula.PYPI_INDEX)
    except pypi.PyPIError as e:
        return f"PyPI's file for {wheel} could not be read, so the formula's sha256 is unchecked: {e}"
    served = [f for f in listed if f.filename == wheel]
    if not served:
        return (f"PyPI lists {name} {version} but not the file {wheel} (it lists: "
                f"{', '.join(f.filename for f in listed) or 'no files'})")
    if served[0].url != found.url or served[0].sha256 != found.sha256:
        return (f"the formula names {found.url} with sha256 {found.sha256}, and PyPI serves {served[0].url} "
                f"with sha256 {served[0].sha256}; render it again with source: pypi")
    return ""


def _results_path(name: str) -> Path:
    """The absolute path of the `test-result` artifact `name`."""
    ctx = context.current()
    return ctx.root / str(_entry(ctx.manifest_data(), name, "results", artifactschema.Test_resultEntry).path)


def _entry(document: Mapping[str, Any], name: str, param: str, wanted: type[artifactsection.Entry],
           coordinate: str = COORDINATE) -> artifactsection.Entry:
    """The `artifacts:` entry the port binding `param` names, validated as `wanted`'s kind. Handed the
    DOCUMENT, so the refusal census walks it (si#928)."""
    if not name:
        raise TaskRefused(f"which artifact? bind `{param}` with `consumes:` or `produces:` from the "
                          f"`{ARTIFACTS}:` section, or pass --{param}")
    ctx = context.current()
    section = document.get(ARTIFACTS) or {}
    if name not in section:
        raise TaskRefused(f"no artifact '{name}' in {ctx.manifest_path.name}'s `{ARTIFACTS}:` section; "
                          f"declared are: {', '.join(sorted(section)) or '(none)'}")
    return artifactsection.entry(section, name, wanted, ctx.manifest_path.name, coordinate, param=param)
