"""Handing an artifact to the next job through the Actions cache (si#1389), for a product that says `handoffs: cache`.

`handoff` says what crosses and `workflowgen` where the steps stand; this module writes the steps. Without the key
nothing here is used and every workflow is byte for byte what it was.

WHY THE CACHE. GitHub's artifact storage is limited per month, and used up it refuses every upload, so no release run
finishes. The cache has an allowance of its own, 10 GB per repository, and never refuses: it drops what was read longest
ago.

WHAT EACH SIDE DOES
- The producing job packs the declared path, saves the archive and ASKS whether the cache has it: `actions/cache/save`
  warns and stays green when it saved nothing. Then it hands on, as an output of the job, the key and the sha256.
- The consuming job takes the key from that output, so it reads what this run's producer saved last, also when only the
  failed jobs are run again: an entry cannot be written twice, so its key carries the attempt that wrote it. The archive
  is taken into the checkout only when its sha256 is the one handed on; a missing one is red and says why.
- The last job (`cleanup_step`) removes the run's entries once the run is green.

TWO THINGS THE CACHE ASKS FOR. An entry is found again only under the same PATH TEXT and the same COMPRESSION (both are
hashed into its version). So the archive lies at one relative path in the checkout on every machine, for the time between
two steps, and every machine compresses with zstd: a GitHub-hosted one has it, any other runs it out of `ZSTD_IMAGE`
(Marco, 2026-12-27: zstd comes through docker, nothing is installed on a runner).
"""
from __future__ import annotations

import hashlib
import re
import urllib.parse
from collections.abc import Mapping, Sequence
from pathlib import PurePosixPath
from typing import NamedTuple

from simplon.adapters import docker
from simplon.adapters.tools import BIN_DIR

#: The two halves of actions/cache, at the tag firn measured the way across machines with (si#1389).
SAVE_ACTION = "actions/cache/save@v4"
RESTORE_ACTION = "actions/cache/restore@v4"

#: The archive's directory in the checkout, there only between the step that writes it and the one that takes it away.
DIRECTORY = ".simplon-handoff"
KEY_PREFIX = "simplon-handoff"

#: Fedora's own image, because it carries zstd (measured 2026-12-27: Debian's and Python's do not), for amd64 and arm64.
#: Pinned by digest, so what compresses an archive changes only here.
ZSTD_IMAGE = docker.pinned_image(
    "fedora:43@sha256:f01112b9a1f1d0504ad962d9adfa401425033f8ab067e0a821904ebdde5b8ca5", "simplon.tasks.cachehandoff")

SEND_NOTE = """si#1389 (`handoffs: cache`): '{artifact}' is produced in one job of this workflow and consumed in another, and
every job starts on a fresh machine. It crosses through the Actions cache: an archive of the declared path is saved, the
cache is asked whether it has it (a save that failed only warns), and the key and the sha256 go on as an output of this
job. The entry carries this run's id and attempt, so no other run reads it."""

RECEIVE_NOTE = """si#1389 (`handoffs: cache`): '{artifact}' comes from the job `{job}` through the Actions cache, under the key and
with the sha256 that job handed on. A missing or a different archive is red here and says which. GitHub removes an entry
nobody read for 7 days, and the ones read longest ago when the repository's cache is full; then only a full re-run helps."""

#: The head of every script here. `red` writes one line whatever the values hold (the runner reads a line that starts with
#: `::` as a command), and `$SAYS` is `warning` where the hand-off changes no verdict.
_HEAD = r"""red() {
  echo "::${SAYS:-error}::the hand-off $NAMED $(printf '%s' "$1" | tr '\n\r' '  ')"
  exit 1
}
ws="$(cd -- "${GITHUB_WORKSPACE:?}" && pwd -P)"
temp="$(cd -- "${RUNNER_TEMP:?}" && pwd -P)"
cd -- "$ws"
digest() { if command -v sha256sum >/dev/null 2>&1; then sha256sum; else shasum -a 256; fi < "$1" | cut -d ' ' -f 1; }
"""

#: zstd for the cache action's own tar, which looks for these three names on PATH: there for the rest of this job, out of
#: a container that sees nothing but the archive on its stdin. Not on Windows, where a program is found by its ending.
#: DOCKER ON THE RUNNER'S OWN PATH IS REQUIRED: a consuming job looks its file up before its first launcher start, which
#: is what fetches a client under `DELIVERY_DOCKER_BOOTSTRAP`. The look-up does not move behind that start, because the
#: steps after a red look-up must not run, and in a derived job they wait for the preparation steps alone. A client an
#: earlier step of the same job did fetch is used.
_ZSTD = r"""if ! zstd --version >/dev/null 2>&1; then
  if [ "${RUNNER_OS:-}" = Windows ]; then
    red "needs zstd on this Windows machine, or no other job would find it. Install zstd there, on the PATH of the runner"
  fi
  client="$(command -v docker || true)"
  if [ -z "$client" ] && [ -x "$ws/@BIN_DIR@/docker" ]; then client="$ws/@BIN_DIR@/docker"; fi
  if [ -z "$client" ]; then
    red "needs zstd, or it would not be found again: this machine has none, and no docker to run it with. Put docker on the runner's own PATH, or zstd; the client that DELIVERY_DOCKER_BOOTSTRAP fetches comes too late for this step"
  fi
  "$client" image inspect "$ZSTD_IMAGE" >/dev/null 2>&1 || "$client" pull --quiet "$ZSTD_IMAGE" \
    || red "needs zstd, and docker could not pull $ZSTD_IMAGE; it says why above"
  mkdir -p "$temp/simplon-zstd"
  for name in "zstd:" "zstdmt: -T0" "unzstd: -d"; do
    printf '#!/bin/sh\nexec %q run --rm -i --network none %s zstd%s "$@"\n' \
      "$client" "$ZSTD_IMAGE" "${name#*:}" > "$temp/simplon-zstd/${name%%:*}"
  done
  chmod 0755 "$temp/simplon-zstd/zstd" "$temp/simplon-zstd/zstdmt" "$temp/simplon-zstd/unzstd"
  "$temp/simplon-zstd/zstd" --version || red "needs zstd, and docker could not run it from $ZSTD_IMAGE; it says why above"
  echo "$temp/simplon-zstd" >> "$GITHUB_PATH"
fi
""".replace("@BIN_DIR@", BIN_DIR)

PACK_SCRIPT = _HEAD + _ZSTD + r"""rm -rf -- .simplon-handoff
if [ ! -e "$HANDOFF_PATH" ] && [ "${SAYS:-error}" = warning ]; then
  echo "::warning::the hand-off $NAMED has nothing to hand on: there is no $HANDOFF_PATH"
  exit 0
fi
mkdir -- .simplon-handoff
tar -cf "$HANDOFF_ARCHIVE" -- "$HANDOFF_PATH"
echo "sha256=$(digest "$HANDOFF_ARCHIVE")" >> "$GITHUB_OUTPUT"
echo "size=$(wc -c < "$HANDOFF_ARCHIVE" | tr -d ' ')" >> "$GITHUB_OUTPUT"
"""

SENT_SCRIPT = _HEAD + r"""rm -rf -- .simplon-handoff
if [ "$HIT" != true ]; then
  red "is not in the Actions cache after the step that saves it, which says why; no later job could take it"
fi
echo "handed=$KEY $SHA256" >> "$GITHUB_OUTPUT"
echo "handed on: $NAMED, $SIZE bytes, sha256 $SHA256"
echo "- **hand-off** \`$NAMED\`: $SIZE bytes, sha256 \`$SHA256\`, from \`$GITHUB_JOB\`" >> "$GITHUB_STEP_SUMMARY"
"""

ASK_SCRIPT = _HEAD + r"""read -r key sha256 rest <<< "$HANDED" || true
case "$key" in "simplon-handoff/${GITHUB_RUN_ID:?}/"*) ;; *) key="" ;; esac
if [ -z "$key" ] || [ "${#sha256}" -ne 64 ] || [ -n "$rest" ]; then
  red "was not handed on by the job $FROM: its output names no archive of this run. Re-run all jobs"
fi
""" + _ZSTD + r"""rm -rf -- .simplon-handoff
echo "key=$key" >> "$GITHUB_OUTPUT"
echo "sha256=$sha256" >> "$GITHUB_OUTPUT"
"""

#: What stands before `workflowgen.UNPACK_SCRIPT`, which judges what the archive holds and takes the declared path.
TAKE_SCRIPT = _HEAD + r"""if [ "$HIT" != true ] || [ ! -f "$ARCHIVE" ] || [ -L "$ARCHIVE" ]; then
  red "from $FROM is not in the Actions cache any more, unless the step above names another reason. GitHub removes an entry nobody read for 7 days, and the ones read longest ago when the repository's cache is full; a run that went green removes its own. Re-run all jobs, not only the failed ones"
fi
found="$(digest "$ARCHIVE")"
if [ "$found" != "$SHA256" ]; then
  red "from $FROM is not what that job handed on: sha256 $found, and it handed on $SHA256"
fi
mkdir -- "$temp/$HANDOFF_FROM"
mv -- "$ARCHIVE" "$temp/$HANDOFF_FROM/$HANDOFF_ARCHIVE"
rmdir -- .simplon-handoff
if [ -n "$INTO" ]; then mkdir -p -- "$INTO" && cd -- "$INTO"; fi
"""

CLEANUP_JOB = "handoff-cleanup"
#: Every job's own result, because one that ends `cancelled` by itself (its time limit, a displaced concurrency group) sets
#: neither `failure()` nor `cancelled()`, and "Re-run failed jobs" runs it again.
CLEANUP_IF = ("${{ !cancelled() && !contains(needs.*.result, 'failure') && !contains(needs.*.result, 'cancelled') }}")
CLEANUP_NOTE = """si#1389: no job of this run failed or was cancelled, so nothing takes its hand-offs again, and they are removed from the
Actions cache, whose 10 GB they share with every other cache of the repository. Otherwise they stay for a re-run of the
failed jobs, until GitHub removes what nobody read for 7 days. Removing them is no verdict: what could not be removed is
a warning, each question to GitHub ends after a minute, and this job's own red does not turn the run red."""
CLEANUP_SCRIPT = r"""if ! ids="$(timeout 60 gh api --paginate -X GET "repos/$GITHUB_REPOSITORY/actions/caches" -f key="simplon-handoff/${GITHUB_RUN_ID:?}/${WORKFLOW:?}/" -f per_page=100 --jq '.actions_caches[].id')"; then
  echo "::warning::the hand-offs of this run stay in the Actions cache until GitHub removes them: they could not be listed within a minute, or gh says why above"
  exit 0
fi
removed=0
for id in $ids; do
  if [ "$SECONDS" -gt 300 ]; then
    echo "::warning::the other hand-offs of this run stay in the Actions cache until GitHub removes them: 5 minutes are up"
    break
  fi
  if timeout 60 gh api -X DELETE "repos/$GITHUB_REPOSITORY/actions/caches/$id" >/dev/null; then removed=$((removed + 1))
  else echo "::warning::the hand-off with the cache id $id stays until GitHub removes it: no answer within a minute, or gh says why above"; fi
done
echo "removed $removed hand-offs of this run from the Actions cache"
"""


class Made(NamedTuple):
    """One step: what `workflowgen.Step(verbatim=...)` is made of, and the note above it."""

    body: dict[str, object]
    note: str = ""


def _slug(text: str) -> str:
    """`text` as GitHub takes it in a step id and an output's name; two texts never share one."""
    clean = re.sub(r"[^A-Za-z0-9_-]", "_", text)
    return clean if clean == text else f"{clean}-{hashlib.sha256(text.encode()).hexdigest()[:8]}"


def _archive(artifact: str) -> str:
    """The archive's path, the same text on both sides. Encoded because the action reads `path:` as a glob."""
    return f"{DIRECTORY}/{urllib.parse.quote(artifact, safe='')}.tar"


def output(artifact: str, cell: str = "") -> str:
    """The name of the job output `artifact` is handed on under, a matrix cell's own beside the others'."""
    return "handoff-" + _slug(f"{artifact}@{cell}" if cell else artifact)


def outputs(artifact: str, cells: Sequence[str] = (), axis: str = "cell") -> dict[str, str]:
    """The producing job's `outputs:` for `artifact`. The cells of a matrix job share one set of outputs, so each cell
    sets the one of its own name and leaves the others empty, which GitHub does not take for a value."""
    handed = f"steps.handoff-{_slug(artifact)}-sent.outputs.handed"
    return ({output(artifact, cell): f"${{{{ matrix.{axis} == '{cell}' && {handed} || '' }}}}" for cell in cells}
            if cells else {output(artifact): f"${{{{ {handed} }}}}"})


def _inner(condition: str) -> str:
    return condition.removeprefix("${{").removesuffix("}}").strip()


def send(artifact: str, path: str, *, workflow: str, condition: str = "", cell: str = "", tolerant: bool = False,
         note: str = "") -> list[Made]:
    """The steps after the one that produces `artifact`: pack, save, ask the cache, hand on. `cell` is the expression that
    names a matrix job's cell. `tolerant`: it runs whatever came before, and its failure is a warning (test results)."""
    slug, archive = _slug(artifact), _archive(artifact)
    named = f"{artifact}@{cell}" if cell else artifact
    key = (f"{KEY_PREFIX}/${{{{ github.run_id }}}}/{workflow}/${{{{ github.run_attempt }}}}/"
           f"{urllib.parse.quote(artifact, safe='')}{'@' + cell if cell else ''}")
    first: dict[str, object] = {"if": condition} if condition else {}
    later = dict(first)
    said: dict[str, object] = {"NAMED": named}
    if tolerant:
        inner = _inner(condition) or "always()"
        first = {"if": f"${{{{ {inner} }}}}", "continue-on-error": True}
        later = {"if": f"${{{{ {inner} && steps.handoff-{slug}-pack.outputs.sha256 != '' }}}}",
                 "continue-on-error": True}
        said["SAYS"] = "warning"
    cache: dict[str, object] = {"path": archive, "key": key, "enableCrossOsArchive": True}
    return [
        Made({"name": f"Pack {named} for a later job", "id": f"handoff-{slug}-pack", **first, "shell": "bash",
              "env": {**said, "HANDOFF_PATH": PurePosixPath(path).as_posix(), "HANDOFF_ARCHIVE": archive,
                      "ZSTD_IMAGE": ZSTD_IMAGE}, "run": PACK_SCRIPT}, note or SEND_NOTE.format(artifact=artifact)),
        Made({"name": f"Save {named} in the Actions cache", **later, "uses": SAVE_ACTION, "with": cache}),
        Made({"name": f"Ask the Actions cache for {named}", "id": f"handoff-{slug}-asked", **later,
              "uses": RESTORE_ACTION, "with": {**cache, "lookup-only": True}}),
        Made({"name": f"Hand {named} on", "id": f"handoff-{slug}-sent", **later, "shell": "bash",
              "env": {**said, "HIT": f"${{{{ steps.handoff-{slug}-asked.outputs.cache-hit }}}}", "KEY": key,
                      "SHA256": f"${{{{ steps.handoff-{slug}-pack.outputs.sha256 }}}}",
                      "SIZE": f"${{{{ steps.handoff-{slug}-pack.outputs.size }}}}"}, "run": SENT_SCRIPT})]


def receive(artifact: str, path: str, *, job: str, unpack: str, condition: str = "", cell: str = "", into: str = "",
            tolerant: bool = False, note: str = "") -> list[Made]:
    """The steps that take `artifact` from `job`, before anything reads it: read what it handed on, restore, check and
    unpack. `into` is a directory of the checkout, "" the checkout itself. `unpack` is `workflowgen.UNPACK_SCRIPT`.
    `tolerant`: skipped where the job handed nothing on, and a failure is a warning."""
    named = f"{artifact}@{cell}" if cell else artifact
    # One job may take the same artifact from several jobs (each test job's results), so the ids name the job too.
    each, archive = _slug(f"{job}-{named}"), _archive(artifact)
    ident, handed = f"handoff-{each}", f"needs.{job}.outputs.{output(artifact, cell)}"
    when: dict[str, object] = {"if": condition} if condition else {}
    says: dict[str, object] = {"NAMED": named, "FROM": job}
    if tolerant:
        when = {"if": f"${{{{ {handed} != '' }}}}", "continue-on-error": True}
        says["SAYS"] = "warning"
    return [
        Made({"name": f"Look up {named} from {job}", "id": f"{ident}-asked", **when, "shell": "bash",
              "env": {**says, "HANDED": f"${{{{ {handed} }}}}", "ZSTD_IMAGE": ZSTD_IMAGE}, "run": ASK_SCRIPT},
             note or RECEIVE_NOTE.format(artifact=artifact, job=job)),
        Made({"name": f"Fetch {named} from the Actions cache", "id": f"{ident}-got", **when, "uses": RESTORE_ACTION,
              "with": {"path": archive, "key": f"${{{{ steps.{ident}-asked.outputs.key }}}}",
                       "enableCrossOsArchive": True}}),
        Made({"name": f"Take {named} into {into or 'the checkout'}", **when, "shell": "bash",
              "env": {**says, "HIT": f"${{{{ steps.{ident}-got.outputs.cache-hit }}}}",
                      "SHA256": f"${{{{ steps.{ident}-asked.outputs.sha256 }}}}", "ARCHIVE": archive, "INTO": into,
                      "HANDOFF_FROM": f"simplon-received-{each}", "HANDOFF_ARCHIVE": PurePosixPath(archive).name,
                      "HANDOFF_PATH": PurePosixPath(path).as_posix()},
              "run": TAKE_SCRIPT + unpack + "\n"})]


def cleanup_step(workflow: str) -> Made:
    """The one step of `CLEANUP_JOB`. `workflow` is the file's key: a file another one calls shares its run's id, and
    must not remove what the caller still hands on."""
    return Made({"name": "Remove this run's hand-offs from the Actions cache", "shell": "bash",
                 "env": {"GH_TOKEN": "${{ github.token }}", "WORKFLOW": workflow}, "run": CLEANUP_SCRIPT})


def handed_over(extras: Mapping[str, object], more: Mapping[str, str]) -> dict[str, object]:
    """`extras` of a job with `more` among its `outputs:`."""
    if not more:
        return dict(extras)
    held = extras.get("outputs")
    return {**extras, "outputs": {**(held if isinstance(held, Mapping) else {}), **more}}
