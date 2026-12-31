"""Handing an artifact to the next job through the Actions cache (si#1389), for a product that says `handoffs: cache`.

`handoff` says what crosses and `workflowgen` where the steps stand; this module writes the steps. Without the key
nothing here is used and every workflow is byte for byte what it was.

WHY THE CACHE. GitHub's artifact storage is limited per month, and used up it refuses every upload, so no release run
finishes. The cache has an allowance of its own, 10 GB per repository, and never refuses: it drops what was read longest
ago.

WHAT EACH SIDE DOES
- The producing job packs the declared path, saves the archive and ASKS whether the cache has it: `actions/cache/save`
  warns and stays green when it saved nothing. Then it hands on, as an output of the job, the key, the sha256 and the size.
- The consuming job takes the key from that output, so it reads what this run's producer saved last, also when only the
  failed jobs are run again: an entry cannot be written twice, so its key carries the attempt that wrote it. The archive
  is taken into the checkout only when the entry holds exactly that one file and its sha256 is the one handed on; a
  missing one is red and says why.
- The last job (`cleanup_step`) removes the run's entries once the run is green.

A HAND-OFF HOLDS EXACTLY THE ONE EXPECTED FILE, and is refused otherwise. `actions/cache/restore` hands an entry to `tar`
as it is and has no input that only fetches. But it decompresses with the program of that name on PATH. So for that one
step a program of this module keeps the entry as it came and gives `tar` an empty archive, and the step after it reads
the entry: it lists it, takes the one file as a stream, and compares the sha256. `restore_download` restores the download
cache of a host job (si#1265) the same way, whatever `handoffs:` says.

TWO THINGS THE CACHE ASKS FOR. An entry is found again only under the same PATH TEXT and the same COMPRESSION (both are
hashed into its version). So the archive lies at one relative path in the checkout on every machine, for the time between
two steps, and every machine compresses with zstd: a GitHub-hosted one has it, any other runs it out of `ZSTD_IMAGE`
(Marco, 2026-12-27: zstd comes through docker, nothing is installed on a runner).
"""
from __future__ import annotations

import hashlib
import re
import urllib.parse
from collections.abc import Collection, Mapping, Sequence
from pathlib import PurePosixPath
from typing import NamedTuple

from simplon.adapters import pins
from simplon.adapters.tools import BIN_DIR

#: The two halves of actions/cache, the only ones a generated workflow uses. `KEPT_SCRIPT` and the programs of `_KEEP` are written against what this version calls. Before moving it,
#: read getTarArgs, getDecompressionProgram and getCompressionMethod in the new bundle.
SAVE_ACTION = pins.action("actions/cache", "save")
RESTORE_ACTION = pins.action("actions/cache", "restore")

#: The archive's directory in the checkout, there only between the step that writes it and the one that takes it away.
DIRECTORY = ".simplon-handoff"
KEY_PREFIX = "simplon-handoff"

#: Fedora's own image, because it carries zstd (measured 2026-12-27: Debian's and Python's do not), for amd64 and arm64.
#: Pinned by digest, so what compresses an archive changes only here.
ZSTD_IMAGE = pins.image("fedora")

SEND_NOTE = """si#1389 (`handoffs: cache`): '{artifact}' is produced in one job of this workflow and consumed in another, and
every job starts on a fresh machine. It crosses through the Actions cache: an archive of the declared path is saved, the
cache is asked whether it has it (a save that failed only warns), and the key and the sha256 go on as an output of this
job. The entry carries this run's id and attempt, so no other run reads it."""

#: The way out when a hand-off is gone, before and after a publication (si#1404). GitHub's documentation, read 2026-12-27:
#: "When you re-run failed jobs or a specific job, GitHub also re-runs the jobs that depend on them", also those that were
#: green, and the others keep their outputs. So a re-run of the producing job starts every job that published its file once
#: more, with other bytes than are out: a registry that keeps a version refuses them or stays with the old ones, a tag is
#: overwritten. All jobs is never better: it also runs what stands before, such as `release:check`.
WAY_OUT = ("Re-run the job $FROM alone: GitHub runs the jobs that depend on it again too, and this file is built anew. But if one of "
           "those jobs has published already, do not re-run: it would publish other bytes under the same version. Release the "
           "next version instead")

RECEIVE_NOTE = """si#1389 (`handoffs: cache`): '{artifact}' comes from the job `{job}` through the Actions cache, under the key and
with the sha256 that job handed on. A missing or a different archive is red here and says which. GitHub removes an entry
nobody read for 7 days, and the ones read longest ago when the repository's cache is full; then `{job}` runs again."""

#: The head of every script here. `red` writes one line whatever the values hold (the runner reads a line that starts with
#: `::` as a command), and `$SAYS` is `warning` where the step changes no verdict.
_HEAD = r"""red() {
  echo "::${SAYS:-error}::${WHAT:-the hand-off} $NAMED $(printf '%s' "$1" | tr '\n\r' '  ')"
  exit 1
}
ws="$(cd -- "${GITHUB_WORKSPACE:?}" && pwd -P)"
temp="$(cd -- "${RUNNER_TEMP:?}" && pwd -P)"
cd -- "$ws"
# On Windows the action finds a program by its ending, so only that zstd counts there.
zstd=zstd; if [ "${RUNNER_OS:-}" = Windows ]; then zstd=zstd.exe; fi
keep="$temp/simplon-whole"
digest() { if command -v sha256sum >/dev/null 2>&1; then sha256sum; else shasum -a 256; fi < "$1" | cut -d ' ' -f 1; }
"""

#: zstd for the cache action's own tar, which looks for these three names on PATH: there for the rest of this job, out of
#: a container that sees nothing but the archive on its stdin. Not on Windows, where a program is found by its ending.
#: DOCKER ON THE RUNNER'S OWN PATH IS REQUIRED: a consuming job looks its file up before its first launcher start, which
#: is what fetches a client under `DELIVERY_DOCKER_BOOTSTRAP`. The look-up does not move behind that start, because the
#: steps after a red look-up must not run, and in a derived job they wait for the preparation steps alone. A client an
#: earlier step of the same job did fetch is used.
_ZSTD = r"""if ! "$zstd" --version >/dev/null 2>&1; then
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
  PATH="$temp/simplon-zstd:$PATH"
fi
""".replace("@BIN_DIR@", BIN_DIR)

#: `unzstd`, and `zstd` which the action calls on Windows and asks for its version, ahead of the real ones on PATH. The
#: version is answered here: with none the action would take gzip and look for another entry. Written once per job, or a
#: second look-up would take this program for the real one; named on GITHUB_PATH every time, which puts it first again.
#: They keep the entry only while the file `on` is there, from the check before the fetch to the step after it, and are the
#: real zstd otherwise. A file and no variable: bsdtar starts the program without any environment (measured, 3.7.4).
_KEEP = r"""if [ ! -d "$keep" ]; then
  real="$(command -v "$zstd")" || red "needs zstd, and this machine has no $zstd"
  mkdir -- "$keep"
  for name in "zstd:" "unzstd: -d"; do
    {
      printf '#!/bin/sh\nkeep=%q\nif [ ! -f "$keep/on" ]; then exec %q%s "$@"; fi\n' "$keep" "$real" "${name#*:}"
      printf '%s\n' 'case " $* " in *" --version "*) echo 1.5.7; exit 0 ;; esac' \
        'cat > "$keep/entry.part" && mv -f -- "$keep/entry.part" "$keep/entry" && head -c 10240 /dev/zero'
    } > "$keep/${name%%:*}"
  done
  chmod 0755 "$keep/zstd" "$keep/unzstd"
fi
if [ "${RUNNER_OS:-}" = Windows ]; then keep="$(cygpath -w "$keep")"; fi
echo "$keep" >> "$GITHUB_PATH"
"""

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
echo "handed=$KEY $SHA256 $SIZE" >> "$GITHUB_OUTPUT"
echo "handed on: $NAMED, $SIZE bytes, sha256 $SHA256"
echo "- **hand-off** \`$NAMED\`: $SIZE bytes, sha256 \`$SHA256\`, from \`$GITHUB_JOB\`" >> "$GITHUB_STEP_SUMMARY"
"""

ASK_SCRIPT = _HEAD + r"""read -r key sha256 size rest <<< "$HANDED" || true
case "$key" in "simplon-handoff/${GITHUB_RUN_ID:?}/"*) ;; *) key="" ;; esac
case "$sha256" in *[!0-9a-f]*) key="" ;; esac
case "$size" in [1-9]*) ;; *) key="" ;; esac
case "$size" in *[!0-9]*) key="" ;; esac
if [ -z "$key" ] || [ "${#sha256}" -ne 64 ] || [ "${#size}" -gt 15 ] || [ -n "$rest" ]; then
  red "was not handed on by the job $FROM: its output names no archive of this run. @WAY_OUT@"
fi
""".replace("@WAY_OUT@", WAY_OUT) + _ZSTD + _KEEP + r"""rm -rf -- .simplon-handoff
echo "key=$key" >> "$GITHUB_OUTPUT"
echo "sha256=$sha256" >> "$GITHUB_OUTPUT"
echo "size=$size" >> "$GITHUB_OUTPUT"
"""

#: Before the entry is fetched: the tar command of actions/cache v4.3.0 (its bundle, read 2026-12-27) on a small archive, with
#: the tar it picks on each system. Red when the archive is not kept whole or anything of it is written, so the fetch never
#: runs on a machine where that would not hold. A step of its own, because GITHUB_PATH counts from the next step on.
KEPT_SCRIPT = _HEAD + r"""no() { red "${FROM:+from $FROM }is not fetched: this machine would not keep its entry whole ($1)"; }
tar=tar; with=unzstd
case "${RUNNER_OS:-}" in
  macOS) if command -v gtar >/dev/null; then tar=gtar; fi ;;
  Windows)
    with="zstd -d"; tar="$(cygpath -u "${PROGRAMFILES:?}")/Git/usr/bin/tar.exe"
    if [ ! -f "$tar" ]; then no "there is no tar of Git for Windows in its usual place"; fi ;;
esac
# Off again however this ends, but for a green end: then the step after the fetch switches it off, in every case.
trap 'rm -f -- "$keep/on" "$keep/entry" "$keep/entry.part"' EXIT
rm -f -- "$keep/entry" "$keep/entry.part"
: > "$keep/on"
probe="$(mktemp -d "$temp/simplon-probe.XXXXXX")"
mkdir -- "$probe/from" "$probe/to"
echo probe > "$probe/from/probe"
tar -cf "$probe/cache.tzst" -C "$probe/from" probe
if [ -z "$("$zstd" --quiet --version)" ]; then no "zstd says no version"; fi
"$tar" -xf "$probe/cache.tzst" -P -C "$probe/to" --use-compress-program "$with" || no "tar says why above"
if [ -n "$(ls -A "$probe/to")" ] || [ ! -f "$keep/entry" ] \
    || [ "$(digest "$keep/entry")" != "$(digest "$probe/cache.tzst")" ]; then
  no "another $with comes first on PATH"
fi
rm -f -- "$keep/entry"
trap - EXIT
"""

#: The head of both steps that read a kept entry. Whatever way the step ends, nothing of the entry stays on the disk and the
#: programs of `_KEEP` are the real zstd again. What is unpacked is bounded, by `upto`.
_OPEN = r"""clean() {
  rm -f -- "$keep/on" "$keep/entry.part" "$keep/entry" "$keep/entry.tar" "$keep/file" "$keep/record"
  if [ -n "${HANDOFF_FROM:-}" ]; then rm -rf -- "$temp/$HANDOFF_FROM"; fi
}
trap clean EXIT
rm -f -- "$keep/on"
upto() { head -c "$(($1 + 1))" > "$2" && [ "$(wc -c < "$2")" -le "$1" ]; }
entry="$keep/entry"
if [ "$HIT" != true ] && [ -e "$entry.part" ]; then
  red "${FROM:+from $FROM }was found, and its fetch broke off; the step above says why, a full disk for example"
fi
"""

#: What stands before `workflowgen.UNPACK_SCRIPT`, which judges what the archive holds and takes the declared path. The
#: archive around the one file is a few headers and the end mark, so 100 KiB above the file's size is ample.
TAKE_SCRIPT = _HEAD + _OPEN + r"""if [ "$HIT" != true ]; then
  red "from $FROM is not in the Actions cache any more, unless the step above names another reason. GitHub removes an entry nobody read for 7 days, and the ones read longest ago when the repository's cache is full; a run that went green removes its own. @WAY_OUT@"
fi
if [ ! -f "$entry" ]; then
  red "from $FROM was not kept whole by the step above, so nothing of it is taken"
fi
"$zstd" -d < "$entry" | upto "$((SIZE + 102400))" "$entry.tar" \
  || red "from $FROM cannot be read, and a line above says why, or it is larger than the $SIZE bytes that job handed on"
rm -f -- "$entry"
# To the last byte, not only to the archive's end mark.
if ! held="$(tar --ignore-zeros -tf - < "$entry.tar")" || [ "$held" != "$ARCHIVE" ]; then
  red "from $FROM is not exactly the one file $ARCHIVE"
fi
mkdir -- "$temp/$HANDOFF_FROM"
taken="$temp/$HANDOFF_FROM/$HANDOFF_ARCHIVE"
# As a stream, so tar writes no name of its own; a link has no bytes here.
tar -xOf - -- "$ARCHIVE" < "$entry.tar" | upto "$SIZE" "$taken" \
  || red "from $FROM cannot be read, and a line above says why, or it is larger than the $SIZE bytes that job handed on"
rm -f -- "$entry.tar"
if [ ! -s "$taken" ]; then red "from $FROM is not exactly the one file $ARCHIVE"; fi
found="$(digest "$taken")"
if [ "$found" != "$SHA256" ]; then
  red "from $FROM is not what that job handed on: sha256 $found, and it handed on $SHA256"
fi
if [ -n "$INTO" ]; then mkdir -p -- "$INTO" && cd -- "$INTO"; fi
""".replace("@WAY_OUT@", WAY_OUT)


def _joined(unpack: str) -> str:
    """`unpack` with its own trap also doing what `_OPEN` set one for: a shell has one trap for its end."""
    theirs, both = """trap 'rm -rf -- "$into"' EXIT""", """trap 'clean; rm -rf -- "$into"' EXIT"""
    assert not unpack or unpack.count(theirs) == 1, "workflowgen.UNPACK_SCRIPT sets its trap in another way now"
    return unpack.replace(theirs, both)


#: What puts the programs of `_KEEP` on PATH for the download cache. No zstd out of docker here: a platform cell has none.
DOWNLOAD_READY_SCRIPT = _HEAD + _KEEP

#: The most a download cache entry may unpack to, 2 GiB: what GitHub takes as one release asset. Its record is one url.
DOWNLOAD_MOST = 2 * 1024 ** 3
#: Takes the download cache's directory out of the entry: that directory, the file and its record, once each and nothing
#: else. The names are computed and only compared with the entry's: the action names a path relative to the checkout, or
#: absolute where none leads there (another drive on Windows). The files go into this machine's own download cache. The
#: sha256 stays with `build:fetch`, which rules on its copy as before. A plain miss says nothing.
DOWNLOAD_TAKE_SCRIPT = _HEAD + _OPEN + r"""none="so nothing of it is taken, and the file is downloaded"
if [ "$HIT" != true ] && [ -e "$entry" ]; then red "is no hit though an entry was fetched, $none"; fi
if [ "$HIT" != true ]; then exit 0; fi
again="$none. Delete the entry in the repository's Actions cache, and the next run saves a new one"
if [ ! -f "$entry" ]; then red "was not kept whole by the step above, $none"; fi
"$zstd" -d < "$entry" | upto "$((@MOST@ + 102400))" "$entry.tar" || red "cannot be read, or unpacks to more than @MOST@ bytes, $none"
rm -f -- "$entry"
from="${GITHUB_WORKSPACE%/}"
at="${RUNNER_TOOL_CACHE:?}/simplon/dist/$SHA256"
into="$at"
if [ "${RUNNER_OS:-}" = Windows ]; then from="${from//\\//}"; at="${at//\\//}"; fi
up=""
while true; do
  case "$at" in "$from"/*) at="$up${at#"$from"/}"; break ;; esac
  case "$from" in */*) from="${from%/*}"; up="../$up" ;; *) break ;; esac
done
held="$(tar --ignore-zeros -P -tf - < "$entry.tar")" || red "cannot be read, and tar says why above, $again"
if [ "$(sort <<< "$held")" != "$(printf '%s\n' "$at/" "$at/$FILE" "$at/$FILE.url" | sort)" ]; then
  red "does not hold exactly the expected files, $again"
fi
tar -P -xOf - -- "$at/$FILE" < "$entry.tar" | upto @MOST@ "$keep/file" || red "cannot be read, or is larger than @MOST@ bytes, $none"
tar -P -xOf - -- "$at/$FILE.url" < "$entry.tar" | upto 8192 "$keep/record" || red "cannot be read, $again"
mkdir -p -- "$into"
mv -f -- "$keep/file" "$into/$FILE"
mv -f -- "$keep/record" "$into/$FILE.url"
echo "the download cache holds $FILE again"
""".replace("@MOST@", str(DOWNLOAD_MOST))

#: Before the download cache is saved: only what `DOWNLOAD_TAKE_SCRIPT` would take. Another entry would be refused in every
#: run and never be replaced. Nothing fetched is nothing to save, and says nothing: the fetch did.
DOWNLOAD_SAVE_SCRIPT = _HEAD + r"""at="${RUNNER_TOOL_CACHE:?}/simplon/dist/$SHA256"
if [ ! -f "$at/$FILE" ]; then exit 0; fi
if [ "$(wc -c < "$at/$FILE")" -gt @MOST@ ]; then
  red "is not saved: $FILE is larger than @MOST@ bytes, so every run downloads it"
fi
if [ "$(ls -A -- "$at" | sort)" != "$(printf '%s\n' "$FILE" "$FILE.url" | sort)" ]; then
  red "is not saved: its directory holds other files than $FILE and its record"
fi
echo "save=yes" >> "$GITHUB_OUTPUT"
""".replace("@MOST@", str(DOWNLOAD_MOST))

CLEANUP_JOB = "handoff-cleanup"
#: Every job's own result, because one that ends `cancelled` by itself (its time limit, a displaced concurrency group) sets
#: neither `failure()` nor `cancelled()`, and "Re-run failed jobs" runs it again.
CLEANUP_IF = ("${{ !cancelled() && !contains(needs.*.result, 'failure') && !contains(needs.*.result, 'cancelled') }}")
CLEANUP_NOTE = """si#1389: no job of this run failed or was cancelled (one that only reports is not asked, si#1471), so nothing
needs its hand-offs again, and they are removed from the Actions cache, whose 10 GB they share with every other cache of the repository. Otherwise they stay for a re-run of the
failed jobs, until GitHub removes what nobody read for 7 days. Removing them is no verdict: what could not be removed is
a warning, each question to GitHub ends after a minute, and this job's own red does not turn the run red."""


def cleanup_if(jobs: Sequence[str], advisory: Collection[str]) -> str:
    """The clean-up's condition, `CLEANUP_IF` where no job of `jobs` is `advisory`. Such a job is waited for and its result
    not asked: it decides nothing, so an ended run is not run again for it."""
    if not advisory:
        return CLEANUP_IF
    asked = [f"needs.{job}.result != '{ended}'" for job in jobs if job not in advisory for ended in ("failure", "cancelled")]
    return f"${{{{ {' && '.join(('!cancelled()', *asked))} }}}}"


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


#: The scripts above by the name the renderer writes each under, once per file (`anchor`).
_ANCHORS = {"handoff-pack": PACK_SCRIPT, "handoff-sent": SENT_SCRIPT, "handoff-look-up": ASK_SCRIPT,
            "handoff-check": KEPT_SCRIPT, "handoff-take": TAKE_SCRIPT, "download-ready": DOWNLOAD_READY_SCRIPT,
            "download-take": DOWNLOAD_TAKE_SCRIPT, "download-save": DOWNLOAD_SAVE_SCRIPT}


def anchor(run: object) -> str:
    """The YAML anchor of a script of this module, "" for any other `run:`. They differ between steps in their `env:` alone,
    and a job runs one after another, so in full they would take a large release over GitHub's limit for one file. An
    anchor and not a file that one step writes and the next ones run: no step of a job can change what the workflow says."""
    return next((name for name, script in _ANCHORS.items() if str(run).startswith(script)), "")


class Made(NamedTuple):
    """One step: what `workflowgen.Step(verbatim=...)` is made of, and the note above it."""

    body: dict[str, object]
    note: str = ""


#: What fits between `handoff-` and `-asked` in a step id, which has at most `workflowgen.MAX_ID` characters (si#1411).
_SLUG = 85


def _slug(text: str) -> str:
    """`text` as GitHub takes it in a step id and an output's name; two texts never share one."""
    clean = re.sub(r"[^A-Za-z0-9_-]", "_", text)
    slug = clean if clean == text else f"{clean}-{hashlib.sha256(text.encode()).hexdigest()[:8]}"
    return slug if len(slug) <= _SLUG else f"{clean[:_SLUG - 9]}-{hashlib.sha256(text.encode()).hexdigest()[:8]}"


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


def _after(ident: str) -> str:
    """When the step after a fetch runs: always once its check was green, since it switches the programs of `_KEEP` off."""
    return f"${{{{ always() && steps.{ident}-kept.outcome == 'success' }}}}"


def receive(artifact: str, path: str, *, job: str, unpack: str, condition: str = "", cell: str = "", into: str = "",
            tolerant: bool = False, note: str = "") -> list[Made]:
    """The steps that take `artifact` from `job`, before anything reads it: read what it handed on, see that an entry is
    kept whole here, restore, check and unpack. `into` is a directory of the checkout, "" the checkout itself. `unpack`
    is `workflowgen.UNPACK_SCRIPT`.
    `tolerant`: skipped where the job handed nothing on, and a failure is a warning."""
    named = f"{artifact}@{cell}" if cell else artifact
    # One job may take the same artifact from several jobs (each test job's results), so the ids name the job too.
    each, archive = _slug(f"{job}-{named}"), _archive(artifact)
    ident, handed = f"handoff-{each}", f"needs.{job}.outputs.{output(artifact, cell)}"
    when: dict[str, object] = {"if": condition} if condition else {}
    # The fetch only after a green check, also where a condition or a tolerated failure would let the job go on.
    inner, more = _inner(condition), {"continue-on-error": True} if tolerant else {}
    if tolerant:
        inner = f"{handed} != ''"
    checking, kept = ({"if": f"${{{{ ({inner}) && steps.{ident}-{step}.outcome == 'success' }}}}", **more} if inner else {}
                      for step in ("asked", "kept"))
    says: dict[str, object] = {"NAMED": named, "FROM": job}
    if tolerant:
        when = {"if": f"${{{{ {handed} != '' }}}}", "continue-on-error": True}
        says["SAYS"] = "warning"
    return [
        Made({"name": f"Look up {named} from {job}", "id": f"{ident}-asked", **when, "shell": "bash",
              "env": {**says, "HANDED": f"${{{{ {handed} }}}}", "ZSTD_IMAGE": ZSTD_IMAGE}, "run": ASK_SCRIPT},
             note or RECEIVE_NOTE.format(artifact=artifact, job=job)),
        Made({"name": f"See that this machine keeps {named} whole", "id": f"{ident}-kept", **checking, "shell": "bash",
              "env": dict(says), "run": KEPT_SCRIPT}),
        Made({"name": f"Fetch {named} from the Actions cache", "id": f"{ident}-got", **kept, "uses": RESTORE_ACTION,
              "with": {"path": archive, "key": f"${{{{ steps.{ident}-asked.outputs.key }}}}",
                       "enableCrossOsArchive": True}}),
        Made({"name": f"Take {named} into {into or 'the checkout'}", "if": _after(ident), **more, "shell": "bash",
              "env": {**says, "HIT": f"${{{{ steps.{ident}-got.outputs.cache-hit }}}}",
                      "SHA256": f"${{{{ steps.{ident}-asked.outputs.sha256 }}}}",
                      "SIZE": f"${{{{ steps.{ident}-asked.outputs.size }}}}", "ARCHIVE": archive, "INTO": into,
                      "HANDOFF_FROM": f"simplon-received-{each}", "HANDOFF_ARCHIVE": PurePosixPath(archive).name,
                      "HANDOFF_PATH": PurePosixPath(path).as_posix()},
              "run": TAKE_SCRIPT + _joined(unpack) + "\n"})]


def restore_download(named: str, ident: str, cache: Mapping[str, str], *, sha256: str, file: str, note: str, save_note: str,
                     ) -> tuple[list[Made], Made, str]:
    """The steps that restore one directory of the download cache (si#1265), the one before its save, and the condition
    the save has. None of them is a verdict: a machine that would not keep the entry whole restores none and saves none,
    and the file is downloaded."""
    says: dict[str, object] = {"WHAT": "the download cache for", "NAMED": named, "SAYS": "warning"}
    kept: dict[str, object] = {"if": f"${{{{ steps.{ident}-kept.outcome == 'success' }}}}", "continue-on-error": True}
    return [
        Made({"name": f"Make the download cache for {named} ready", "id": f"{ident}-ready", "continue-on-error": True,
              "shell": "bash", "env": dict(says), "run": DOWNLOAD_READY_SCRIPT}, note),
        Made({"name": f"See that this machine keeps the download cache for {named} whole", "id": f"{ident}-kept",
              "if": f"${{{{ steps.{ident}-ready.outcome == 'success' }}}}", "continue-on-error": True, "shell": "bash",
              "env": dict(says), "run": KEPT_SCRIPT}),
        Made({"name": f"Restore the download cache for {named}", "id": ident, **kept, "uses": RESTORE_ACTION,
              "with": dict(cache)}),
        Made({"name": f"Take the download cache for {named}", "id": f"{ident}-taken", "if": _after(ident),
              "continue-on-error": True, "shell": "bash",
              "env": {**says, "HIT": f"${{{{ steps.{ident}.outputs.cache-hit }}}}", "SHA256": sha256, "FILE": file},
              "run": DOWNLOAD_TAKE_SCRIPT})], Made(
        {"name": f"See whether the download cache for {named} can be saved", "id": f"{ident}-savable",
         "if": f"${{{{ always() && steps.{ident}-kept.outcome == 'success' && steps.{ident}.outputs.cache-hit != 'true' }}}}",
         "continue-on-error": True, "shell": "bash", "env": {**says, "SHA256": sha256, "FILE": file},
         "run": DOWNLOAD_SAVE_SCRIPT}, save_note), f"${{{{ always() && steps.{ident}-savable.outputs.save == 'yes' }}}}"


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
