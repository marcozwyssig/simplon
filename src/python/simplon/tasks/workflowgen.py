"""Render a product's committed GitHub workflows from its manifest (si#40) - the SECOND of the "one
source, two outputs" this kernel has promised since `simplon.manifest.load` was written.

WHAT MAKES THIS A GENERATOR RATHER THAN A TRANSCODER. A workflow that lists build steps restates
something the manifest already says, and the restatement is not checked by anything: agile-cockpit's
workflows name five commands out of its manifest, and the only thing holding those five names to reality
is that somebody typed them correctly. Eighteen unit tests were then written to guard properties of
those hand-written files, and a review found seven blind spots in the tests themselves. Derived data
maintained by hand has to be guarded by hand, and the guard is only ever as good as its wording.

So a step that runs a product command says `command: test all` and nothing else. This module resolves
that against the LOADED manifest - the command must exist in the command tree - and renders
`./<product>.sh test all`. A renamed command breaks generation loudly instead of leaving a workflow
calling a command that is gone. That resolution is the whole value; the YAML around it is bookkeeping.

WHAT BELONGS TO THE PRODUCT, AND WHAT DOES NOT (si#40's first hard question). Runner images, triggers,
permissions, schedules, environments and concurrency are the PRODUCT's: the kernel cannot know them and
must not guess. They are carried through VERBATIM, dumped as they were declared - and the one trigger
the kernel supplies, a workflow of jobs that declares none (si#787, `_CI_TRIGGER`), is a default that a
declared `on:` replaces, never a guess written over one. What is not the
product's is the step SEQUENCE - it is already in the manifest - and the invariants the kernel has
learned the hard way, which is why `actions/checkout` is emitted by this module with `fetch-depth: 0`
rather than declared per job: si#3 measured that a shallow clone makes setuptools-scm derive a version
that is merely wrong, and `tests/test_version_source.py` asserts the setting over the whole workflows
directory precisely because a NEW workflow gets the default and the default is wrong. A rule a new file
inherits beats a rule somebody has to remember.

COMMENTS SURVIVE, and that is a requirement rather than a nicety. simplon's own `release.yml` is roughly
two-thirds prose - measured values, and the reasoning for an absence a reviewer cannot see - and
agile-cockpit's nightly workflow carries the same kind of thing (a measured 16m03s, why there is no
`push` trigger, why `pipefail`). A generator that dropped it would make the files worse than the ones it
replaced. So `note:` may be attached to a workflow, to a job and to a step, and it is emitted as a YAML
comment block in that position. The prose moves next to the declaration it explains; none of it is lost.

AND A WORKFLOW MAY DECLINE TO BE GENERATED. `exception:` without `jobs:` states, in one line and with a reason,
that a file is somebody's own work (si#864 folded the older `handwritten:` into it; an entry that writes jobs
or a trigger carries the same word, so every workflow the kernel does not derive is one counted Exception).
It is not an escape hatch, it is the other half of the answer: some workflows really are hand-work, and the
honest thing is to say so where the manifest can see it. What this buys is the thing si#40 actually asks for - a file in the workflows directory that NO entry names
is reported and makes `--check` red. That is the case that has already cost this family of projects
once: agile-cockpit ran three assertions against a `.gitlab-ci.yml` nothing executed any more, and
nobody noticed, because an unmanaged file looks exactly like a managed one.

TWO MEASURED TRAPS, both live in this file.

1. YAML 1.1 READS `on:` AS A BOOLEAN. `yaml.safe_load("on: [push]")` returns a mapping keyed by `True`,
   not by `"on"`, and `yaml.safe_dump({"on": ...})` writes `'on':` - the quoted STRING, which is not
   what a reader of the file expects to round-trip. Emitting a workflow by dumping a whole document is
   therefore wrong in both directions, so the document scaffolding here is written as TEXT and only the
   product's verbatim sub-trees go through the dumper. `validate` below reads the trigger back under the
   boolean key, which is where it actually lands.

2. A WORKFLOW NOBODY CAN RUN IS WORTH NOTHING. Having written the text, `render` parses it back and
   checks that what came out is a workflow GitHub would accept - a name, a trigger, at least one job,
   and every job carrying `runs-on` and a non-empty `steps`. Asserting that bytes were written asserts
   that this module ran, which is not the same claim.
"""
from __future__ import annotations

import difflib
import hashlib
import json
import re
import shlex
import textwrap
import urllib.parse
from collections import Counter
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path, PurePosixPath
from typing import NamedTuple, cast

import yaml

from simplon.manifest import artifactsection, context, deployment, launcherenv, results, runners, signatures, sources, testlevels, treeform, yamlwords
from simplon.kernel import log
from simplon.model import work, workflowschema
from simplon.adapters import disk, docker, estates, modelstart, pins
from simplon.model.work import EnvValue, Task, param_value
from simplon.manifest import environments as environments_mod
from simplon.manifest.load import Manifest
from simplon.tasks import buildcopy, cachehandoff, handoff, hostnative, takeover

#: The manifest section this module owns. A product that declares no section declares no workflows, and
#: is told so rather than handed an empty report - "nothing declared" and "nothing wrong" are different
#: answers, and this repository's recurring defect is exactly the pair that cannot be told apart.
SECTION = "workflows"

#: si#864: the one word an entry that writes its own workflow carries, with the reason no datum expresses it yet
#: (spec 2026-11-22, section 6.3). Without jobs it declines to be generated: the file is the product's own.
EXCEPTION_KEY = "exception"
#: si#864: the word `exception:` replaced, refused by name rather than read as an alias.
RETIRED_DECLINE = "handwritten"
#: si#864: the keys a declining Exception (`exception:` without `jobs:` or `flow:`) may carry; any other is refused.
_DECLINE_KEYS = frozenset({"path", EXCEPTION_KEY})

#: Where GitHub looks. Not configurable: it is GitHub's path, not the product's, and a product that put
#: its workflows elsewhere would have no workflows.
DIRECTORY = ".github/workflows"

#: The file extensions GitHub reads out of that directory. Both, because GitHub reads `.yaml` exactly as
#: it reads `.yml`, and a scan that globbed one of them would leave the other unmanaged and unreported -
#: the same blind spot one file extension over that `tests/test_version_source.py` names.
EXTENSIONS = ("*.yml", "*.yaml")

#: The two actions the kernel emits itself, and the reason each is here rather than in the manifest.
#: `checkout` carries si#3's `fetch-depth: 0` invariant, which must not be a thing a product remembers.
#: `setup-python` is how the launcher gets an interpreter to build its venv with; a job that declares no
#: `python:` gets neither the step nor an opinion.
CHECKOUT_ACTION = pins.action("actions/checkout")
SETUP_PYTHON_ACTION = pins.action("actions/setup-python")

#: si#344 C.4: the two actions an artifact crosses a job boundary with.
#: The download is at its current major, v8, held by `test_workflow_handoff` (si#1311). It fails on a digest that does
#: not match and runs on node24, so it needs an Actions runner 2.327.1 or newer; an older one refuses the job by name
#: before its first step. The upload stays: v4 writes what v8 reads.
UPLOAD_ACTION = pins.action("actions/upload-artifact")
DOWNLOAD_ACTION = pins.action("actions/download-artifact")

#: si#1265: the two halves of actions/cache a derived host job keeps its toolchain downloads across runs with
#: (`dist_cache_steps`): the pair `cachehandoff` pins, and says why by commit.
CACHE_RESTORE_ACTION = cachehandoff.RESTORE_ACTION
CACHE_SAVE_ACTION = cachehandoff.SAVE_ACTION

#: si#862: the three actions the derived `docs` and `pages` jobs of release.yml deploy a website with (si#851's
#: pair), at the versions simplon's hand-written jobs ran green with.
UPLOAD_PAGES_ACTION = pins.action("actions/upload-pages-artifact")
CONFIGURE_PAGES_ACTION = pins.action("actions/configure-pages")
DEPLOY_PAGES_ACTION = pins.action("actions/deploy-pages")

#: si#534: the action a `token: app` leaf's token is minted with. Measured on 2026-10-24 on v3.2.0, whose `app-id` input is deprecated, so
#: the step names the app by `client-id`. The leaf reads the token from the env name below, never from a
#: `run:` line.
APP_TOKEN_ACTION = pins.action("actions/create-github-app-token")
APP_TOKEN_VERSION = pins.version_of(APP_TOKEN_ACTION)

#: si#570: the action a release's `ci: emulates:` registers its platforms with. It is the one simplon's own CI used for si#552 (#557); the image it runs is the kernel's own
#: binfmt pin, `labhost.BINFMT_IMAGE`, so `support runner arm64` and the workflow cannot drift apart.
QEMU_ACTION = pins.action("docker/setup-qemu-action")
EMULATES_KEY = "emulates"
#: The name the minted token reaches its leaf in, written once where the launcher derives it (si#1184).
APP_TOKEN_ENV = launcherenv.APP_TOKEN

#: si#720: the derived release job's time limit, set by `ci: { timeout_minutes: }` on the ReleaseTask
#: (si#862). GitHub has no workflow-level limit and a product job named `release` is refused, so without
#: this key a hung release holds its runner for GitHub's default of 360 minutes. The default is measured,
#: not guessed: simplon's own derived release job ran 10.3 to 16.5 minutes over its green runs up to 2026-11-15, and firn's
#: hand-written `image` job, which builds arm64 under emulation the way its derived job now does, ran 47.8
#: to 62.9 minutes over its green runs up to 2026-11-15 (`gh run view --json jobs`) under the 120 firn set
#: itself. 120 keeps firn's own limit, about twice its longest measured run.
TIMEOUT_KEY = "timeout_minutes"
RELEASE_TIMEOUT_MINUTES = 120

#: The one file that crosses, in the runner's temp directory, never in the product's tree.
HANDOFF_ARCHIVE = "${{{{ runner.temp }}}}/simplon-handoff-{artifact}.tar"


#: si#1311: where one artifact is downloaded, a directory of its own under the runner's temp directory, which the
#: runner empties before each job. Another prefix than `HANDOFF_ARCHIVE`'s, which the same job may write.
RECEIVED = "simplon-received-{artifact}"

#: si#1311: the step that unpacks one archive (`_receive`). Its values come through the step's `env:`, never into the
#: script's text: the download's directory, the archive's file name in it, and the artifact's declared path.
UNPACK_FROM = "HANDOFF_FROM"
UNPACK_ARCHIVE = "HANDOFF_ARCHIVE"
UNPACK_PATH = "HANDOFF_PATH"

UNPACK_NOTE = """si#1311: what crosses is a file another job wrote, after that job ran a build. So it is downloaded into a
directory of its own, and only the one archive expected there is taken from it. The archive is unpacked in an empty directory, and only the declared path goes on into this checkout;
whatever else it holds stays behind. The step is red when the download holds anything but that archive, when a part
of the declared path is a link, when the path holds anything but files, directories and links, or when a link
in it leads out of it. This says nothing about what the files contain: that is the consuming step's to check,
against the test record it reads."""

#: `shell: bash` on every machine: a Windows cell's own shell is cmd, and Git for Windows brings this one with the same
#: tar and find. `cd` turns the runner's temp path into the form those tools read, on Windows too. The checked tree is
#: packed once more into the checkout rather than moved: that merges into a directory that is already there and
#: replaces a file, as unpacking always did here.
UNPACK_SCRIPT = """temp="$(cd -- "${RUNNER_TEMP:?}" && pwd -P)"
into="$(mktemp -d "$temp/simplon-unpack.XXXXXX")"
trap 'rm -rf -- "$into"' EXIT
refuse() {
  # One line whatever a name in the archive holds: the runner reads a line that starts with :: as a command.
  echo "::error::the hand-off $HANDOFF_ARCHIVE is not taken into this checkout: $(printf '%s' "$1" | tr '\\n\\r' '  ')"
  exit 1
}
from="$temp/$HANDOFF_FROM"
if [ -L "$from" ] || [ -L "$from/$HANDOFF_ARCHIVE" ] || [ ! -f "$from/$HANDOFF_ARCHIVE" ]; then
  refuse "the download holds no such file"
fi
if [ "$(find "$from" -mindepth 1 -print0 | tr -dc '\\0' | wc -c)" -ne 1 ]; then
  refuse "the download holds more than that one file"
fi
(cd -- "$into" && tar -xf -) < "$from/$HANDOFF_ARCHIVE" || refuse "tar could not unpack it, and says why above"
at="$into"
rest="$HANDOFF_PATH/"
while [ -n "$rest" ]; do
  at="$at/${rest%%/*}"
  rest="${rest#*/}"
  if [ -L "$at" ]; then refuse "$HANDOFF_PATH leads through a link, ${at#"$into"/}"; fi
  if [ ! -e "$at" ]; then refuse "it holds no $HANDOFF_PATH"; fi
done
other="$(find "$at" ! -type f ! -type d ! -type l -print)"
if [ -n "$other" ]; then refuse "it holds something that is no file, directory or link: ${other#"$into"/}"; fi
if [ -d "$at" ]; then
  while IFS= read -r -d '' link; do
    to="$(readlink "$link")"
    # A directory is entered; anything else is judged by the directory it would lie in, so a link to nothing is too.
    if [ ! -d "$link" ]; then to="$(dirname -- "$to")"; fi
    case "$to" in
      /*) real="" ;;
      *) real="$(cd -P -- "$(dirname -- "$link")/$to" 2>/dev/null && pwd -P)" || real="" ;;
    esac
    case "$real/" in
      "$at"/*) ;;
      *) refuse "the link ${link#"$into"/} leads out of $HANDOFF_PATH, or nowhere" ;;
    esac
  done < <(find "$at" -type l -print0)
fi
# A file runs as whoever starts it, never as its owner.
find "$at" ! -type l \\( -perm -4000 -o -perm -2000 \\) -exec chmod u-s,g-s {} +
tar -cf - -C "$into" "./$HANDOFF_PATH" | tar -xf -
echo "unpacked $HANDOFF_PATH\""""


def archive_name(artifact: str) -> str:
    """The archive's path for `artifact`: its name percent-encoded but for letters, digits and `. _ - ~` (si#1024).

    The artifact keeps its own name in upload-artifact's `name:`, which takes anything but `handoff.
    UPLOAD_ARTIFACT_REFUSES`. The archive's FILE name is the kernel's choice, and it lands where more is read into
    a name: a double-quoted shell word (`$`, a backtick) and upload-artifact's `path:`, which is a glob (`[1]`). So
    it is encoded, and a name of letters, digits, `.`, `_` and `-` - every name the narrower rule took - is its
    own encoding, so no workflow generated before changes."""
    return HANDOFF_ARCHIVE.format(artifact=urllib.parse.quote(artifact, safe=""))

#: si#944: how long a hand-off archive is kept, one kernel value for every hand-off. Long enough that a red job
#: (a publish, a promotion) can be rerun alone after a weekend instead of the whole run rebuilding, and no longer:
#: an archive counts against the account's Actions quota, and at 30 days seven of them filled firn's (si#1382).
HANDOFF_RETENTION_DAYS = 7
#: A rehearsal publishes nothing, so nobody finishes one days later.
REHEARSAL_RETENTION_DAYS = 1
#: si#1389: the time limit of the job that removes a run's hand-offs from the Actions cache, a few API calls.
CLEANUP_TIMEOUT_MINUTES = 10

HANDOFF_NOTE = """si#344 C.4: '{artifact}' is produced in one job of this workflow and consumed in another, and every
job starts on a fresh machine. So the kernel writes its hand-off: an archive after the producing step, uploaded
and downloaded under the artifact's name, taken into the checkout before the consuming step. The consuming job `needs:` this one.

An archive and not the bare path: upload-artifact drops file permissions (its README says so and recommends
tar), and where it roots one path depends on whether the path is a file or a directory. The archive keeps the
path relative to the checkout and the mode bits, so the next job finds exactly what this one wrote.

The archive is kept for its upload's `retention-days` (si#944), so a red job rerun alone still finds it; `overwrite`
lets a re-run upload it again (one producer is guaranteed, so nothing else writes that name)."""

#: The `if:` of a step that runs on a dry run of the release alone, and of one that runs on a real run alone.
DRY_RUN_IF = "${{ inputs.dry_run }}"
REAL_RUN_IF = "${{ !inputs.dry_run }}"
#: si#1300: added to `HANDOFF_NOTE` where every step that produces the artifact runs under one of the two alone.
HANDOFF_CONDITION_NOTE = """

Its producer runs only `if: {condition}`. On the other kind of run there is nothing to hand over, so
the hand-off has the same `if:` (si#1300)."""

#: The clone depth si#3 measured. A shallow clone has the tag without the history behind it, so
#: setuptools-scm derives a version that is wrong rather than failing, and PyPI accepts the wheel.
FETCH_DEPTH = 0

#: Why the checkout looks the way it does, emitted INTO the generated file above the step.
#:
#: A generated file has to explain itself to whoever opens it: moving the setting into the generator
#: without moving its justification would leave a reader looking at `fetch-depth: 0` with nowhere to
#: find out why, which is the quiet kind of loss si#40 says a generator must not cause.
#:
#: SAYS WHAT THE SETTING DOES, NOT WHY SIMPLON NEEDS IT. The first draft of this named setuptools-scm and
#: PyPI, which is simplon's own story - and this text is written into EVERY product's workflows, so
#: agile-cockpit would have carried a justification that does not apply to it. A generator that ships one
#: product's reasoning into another's repository is a second source for something that was never true
#: there. What is left is the part that holds everywhere: the default clone is shallow, a shallow clone
#: has no tags, and whatever reads one then gets a wrong answer rather than an error. A product with a
#: sharper reason of its own says it in the job's `note:`, where it belongs.
CHECKOUT_NOTE = """The full history, and it is a precondition rather than an optimisation.
actions/checkout defaults to a shallow clone, which carries no tags at all - so anything
that derives a version from one gets a wrong answer SILENTLY instead of an error. Emitted
by the generator rather than declared per job, so a workflow written later inherits the
rule instead of somebody having to remember it."""

#: si#507 for the release job, si#622 for every job: said where the flag stands, because a reader of the
#: file asks why the checkout departs from actions/checkout's default.
NO_PERSIST_NOTE = """si#622: the job's token is not left in .git/config for every step, build and tests
included, to read. A `token: github` step gets it in its own `env:` and hands it to git itself."""

#: si#1140: the head of both steps ahead of the checkout. Before actions/checkout has cleaned it the workspace holds
#: what the last job left, a pull request's included, so no program either step runs may be looked up there: PATH is
#: rebuilt from its absolute entries whose resolved directory lies outside the workspace. A relative entry is
#: dropped because the step's working directory IS the workspace. Shell builtins only (`read`, `cd`, `pwd`, `case`),
#: so nothing is run before PATH is safe.
TRUSTED_PATH = """ws="${GITHUB_WORKSPACE:?}"
here="$(CDPATH= cd -P -- "$ws" 2>/dev/null && pwd)" || here="$ws"
trusted=""
IFS=: read -r -a entries <<< "$PATH" || true
for entry in "${entries[@]}"; do
  case "$entry" in /*) ;; *) continue ;; esac
  real="$(CDPATH= cd -P -- "$entry" 2>/dev/null && pwd)" || continue
  case "$real/" in "$here/"*|"$ws/"*) continue ;; esac
  trusted="${trusted:+$trusted:}$real"
done
# An empty PATH would make bash search the working directory, which is the workspace.
PATH=${trusted:-/nonexistent}"""

#: si#756: the step every generated job starts with, ahead of its checkout. Named, because it is the one step
#: in the file whose `run:` is not a line a developer types, and the Actions UI shows the name.
REAP_NAME = "Remove the containers a cancelled job left running"

#: Where the step runs: wherever the machine outlives the job. A GitHub-hosted machine is destroyed after
#: every job, so nothing it started can reach the next one; Windows is left out because `shell: bash` is
#: not a given there. Decided at RUN time from what GitHub says about the machine, not at generation from
#: the runner kind, because `runs-on: <label>` names a self-hosted machine as often as `runner:` does and
#: the kernel cannot read the machine off a label (firn's jobs are `runs-on: firn`). `!=` and not
#: `== 'self-hosted'`: a runner too old to set `runner.environment` gives an empty string, and an unknown
#: machine errs toward looking, never toward a skip that reads like "nothing to do".
REAP_CONDITION = "runner.environment != 'github-hosted' && runner.os != 'Windows'"

#: A hung daemon would otherwise hold the job for GitHub's 360 minutes with no verdict. Each orphan is given
#: REAP_WAIT_SECONDS to disappear after `rm --force`; five minutes is room for a pile of them.
REAP_TIMEOUT_MINUTES = 5
REAP_WAIT_SECONDS = 10

REAP_NOTE = """si#756 (si#409, si#676): a cancelled job does not stop every container it started. The kernel stops
its containers on SIGINT and SIGTERM, but the runner's SIGKILL a few seconds into a cancel is seen by no
handler, and on a machine that outlives the job the container runs on - into the next job's checkout,
which actions/checkout is about to clean. So this runs FIRST, before the checkout.

It removes a container only when BOTH hold: it carries `{label}`, the label the kernel puts on
every container it starts for this product, and one of its bind mounts lies in this job's workspace. The
runner runs one job at a time and this step runs before this job has started anything, so such a
container is an orphan by definition; a container of another checkout or of a developer's gate on the
same daemon mounts something else and is left alone. A mount given through a symlink is not matched.

Three outcomes, kept apart: removed (each one named), nothing to remove (green, says 0), and could not
look - no docker client outside the workspace, or a daemon `docker ps` cannot reach - which is a warning,
because the job's own first docker step meets the same daemon and says why.

si#1140: nothing in the workspace is run. Before the checkout it still holds what the last job left, a pull
request's included, so the step first drops from PATH every entry that is relative or resolves into the
workspace, and only then looks up docker or any other program. The static client the bootstrap fetches
into the workspace (si#477, si#1141) is therefore not used here; a machine that has only that client skips
the reap with the warning. An orphan that is still there after
`rm --force` fails the step: it would be writing into this job's checkout."""

REAP_SCRIPT = """@TRUSTED_PATH@
if ! d="$(command -v docker)"; then
  echo "::warning::orphaned containers were NOT looked for: no docker on PATH outside the workspace (a client in the workspace is not run before the checkout)"
  exit 0
fi
err="$(mktemp "${RUNNER_TEMP:-/tmp}/simplon-reap.XXXXXX")"
if ! ids="$("$d" ps --all --quiet --no-trunc --filter @FILTER@ 2>"$err")"; then
  echo "::warning::orphaned containers were NOT looked for: '$d ps' failed: $(tr -s '[:space:]' ' ' < "$err")"
  rm -f "$err"
  exit 0
fi
rm -f "$err"
# Gone only when docker SAYS so: a `ps` that fails is not an empty answer.
gone() { out="$("$d" ps --all --quiet --no-trunc --filter "id=$1" 2>/dev/null)" && [ -z "$out" ]; }
removed=0
left=0
for id in $ids; do
  if ! sources="$("$d" inspect --format '{{range .Mounts}}{{if eq .Type "bind"}}{{println .Source}}{{end}}{{end}}' "$id" 2>/dev/null)"; then
    gone "$id" && continue
    echo "::error::could not read the mounts of container $id, so it was neither kept nor removed knowingly"
    left=$((left + 1))
    continue
  fi
  printf '%s' "$sources" | awk -v ws="$ws" '$0 == ws || index($0, ws "/") == 1 { hit = 1 } END { exit !hit }' || continue
  echo "orphan: $("$d" inspect --format '{{.Name}} {{.Config.Image}} started {{.State.StartedAt}}' "$id" 2>/dev/null || echo "$id")"
  "$d" rm --force "$id" >/dev/null 2>&1 || true
  waited=0
  until gone "$id" || [ "$waited" -ge @WAIT@ ]; do sleep 1; waited=$((waited + 1)); done
  if gone "$id"; then
    echo "  removed"
    removed=$((removed + 1))
  else
    echo "::error::orphan $id is still there @WAIT@ s after docker rm --force"
    left=$((left + 1))
  fi
done
echo "$removed orphaned container(s) removed"
if [ "$left" -ne 0 ]; then
  echo "::error::$left orphaned container(s) could not be removed; they would write into this job's checkout"
  exit 1
fi"""


#: si#991: the step after the reap and before the checkout. Named for what the Actions UI should say it does.
RECLAIM_NAME = "Reclaim the workspace from files another user left"

#: A `chown -R` over a large workspace is the slow part; a sudo that waits for a password would be the hung
#: part, which `-n` already rules out. Neither is a verdict without a bound.
RECLAIM_TIMEOUT_MINUTES = 5

RECLAIM_NOTE = """si#991 (si#899, netctl#478): a container that ran as root leaves root-owned files in the
workspace, and on a machine that outlives the job the next job's actions/checkout dies in its own
cleanup with EACCES. Removing the container (the step above) does not give its files back, and a
product step after the checkout comes too late. So this runs before the checkout, wherever the reap
runs, and the product writes nothing.

It acts only when `find` names a path in the workspace that the runner's user does not own, and then
gives the whole workspace back to that user with `sudo -n chown -hR` (`-h`: a link is changed, never
what it points at). Three outcomes, kept apart: nothing to reclaim (green, says so), reclaimed (green,
names the first path found and its owner), and found but not reclaimed - no passwordless sudo, or a
path still foreign after the chown - which fails here, naming the way out, rather than three steps
later in actions/checkout. A workspace `find` cannot read is not "nothing to reclaim": it fails too.

si#1140: like the reap, it drops from PATH every entry that is relative or resolves into the workspace before
it runs `id`, `find` or `chown`, so a program a previous job left in the workspace is never one of them."""

RECLAIM_SCRIPT = """@TRUSTED_PATH@
me="$(id -u):$(id -g)"
uid="$(id -u)"
if [ ! -e "$ws" ]; then
  echo "nothing to reclaim: $ws does not exist yet"
  exit 0
fi
# A workspace that is a link: `find` and `chown -R` look at the link alone, which would read as clean.
ws="$(CDPATH= cd -P -- "$ws" && pwd)"
err="$(mktemp "${RUNNER_TEMP:-/tmp}/simplon-reclaim.XXXXXX")"
# A `find` that fails before it names anything is not an empty answer.
if ! first="$(find "$ws" ! -user "$uid" -print -quit 2>"$err")" && [ -z "$first" ]; then
  echo "::error::the workspace was NOT looked through for files another user left: $(tr -s '[:space:]' ' ' < "$err")"
  rm -f "$err"
  exit 1
fi
if [ -z "$first" ]; then
  rm -f "$err"
  echo "nothing to reclaim: every path in $ws belongs to uid $uid"
  exit 0
fi
echo "not owned by uid $uid: $(ls -ld "$first" 2>/dev/null || echo "$first")"
if ! sudo -n chown -hR "$me" "$ws" 2>"$err"; then
  echo "::error::$ws holds files another user left (first: $first), and the runner's user cannot take them back: 'sudo -n chown' failed: $(tr -s '[:space:]' ' ' < "$err")"
  echo "::error::actions/checkout would fail on them with EACCES. Way out: give the runner's user passwordless sudo for chown on this machine, or run 'sudo chown -hR $me $ws' by hand"
  rm -f "$err"
  exit 1
fi
rm -f "$err"
if left="$(find "$ws" ! -user "$uid" -print -quit 2>/dev/null)" && [ -z "$left" ]; then
  echo "reclaimed: every path in $ws now belongs to $me"
  exit 0
fi
echo "::error::$ws still holds a path uid $uid does not own after 'sudo chown': ${left:-find could not look}"
exit 1"""


#: si#1311: the step after the reclaim in a job that can publish (`_can_publish`).
EMPTY_NAME = "Start from an empty workspace"

EMPTY_NOTE = """si#1311: this job can publish, and on a machine that outlives the job the workspace still holds what
the last job left. actions/checkout cleans the files and keeps `.git`, its hooks and its configuration
included. So the workspace is emptied here, `.git` too, and the checkout after this fetches all of it again.
A GitHub-hosted machine starts empty, so the step is skipped there. It is skipped on a self-hosted Windows machine
too, where bash is not a given: there this job starts from what the last one left. It is red when anything is left over.

Like the two steps above it runs no program from the workspace. What the last job left outside the workspace
(images, caches, the runner's home) is not looked at."""

#: si#1384: the note's first words in a job that publishes nothing itself and hands files to one that does.
EMPTY_FEEDS = """si#1384: a job that can publish takes files or its commit from this one, and on a machine that outlives
the job the workspace still holds what"""

#: si#1493: the note's first words in a job that deploys and can publish nothing.
EMPTY_DEPLOYS = """si#1493: this job holds the values of the environment it deploys to, and on a machine that outlives the job
the workspace still holds what"""

#: si#1384: above the reclaim of a job that starts no container, which has it only to be emptied.
RECLAIM_ALONE_NOTE = """si#991: files another user left in the workspace are given back to the runner's user first, or the
step after this one could not remove them."""

EMPTY_SCRIPT = """@TRUSTED_PATH@
if [ ! -e "$ws" ]; then
  echo "nothing to empty: $ws does not exist yet"
  exit 0
fi
ws="$(CDPATH= cd -P -- "$ws" && pwd)"
if [ "$ws" = / ] || [ "$ws" = "${HOME:-/}" ]; then
  echo "::error::the workspace is $ws, which this step does not empty"
  exit 1
fi
# `-xdev`: a file system mounted in the workspace is not this job's to empty, at whatever depth it stands.
if ! find "$ws" -xdev -mindepth 1 -delete 2>/dev/null; then
  # A directory its owner may not write to (a module cache) keeps what it holds until the mode is given back.
  find "$ws" -xdev -mindepth 1 -type d ! -perm -u=rwx -exec chmod u+rwx {} \\;
  find "$ws" -xdev -mindepth 1 -delete || true
fi
left="$(find "$ws" -mindepth 1 -print -quit)"
if [ -n "$left" ]; then
  echo "::error::the workspace is not empty: $(printf '%s' "$left" | tr '\\n\\r' '  ') is still there"
  exit 1
fi
echo "empty: $ws\""""


#: si#1139: the step ahead of the checkout in a workflow a pull request starts. Named for the refusal, because the
#: Actions UI shows the name and a skipped step reads as "this was not a fork".
FORK_NAME = "Refuse a fork's pull request on a machine that outlives the job"

#: Where it refuses: a `pull_request` run whose head is another repository, on a machine that is not GitHub's.
#: Decided at RUN time, as `REAP_CONDITION` is and for its reason: `runs-on: <label>` names a self-hosted machine
#: as often as `runner:` does. `!=` again, so a runner too old to set `runner.environment` errs toward refusing. A
#: deleted fork's head repository is null, which is not this repository either. The decision is the `if:` and
#: the `run:` only says it, so the step refuses on a Windows runner as well, whose default shell is not bash.
FORK_CONDITION = ("github.event_name == 'pull_request' && github.event.pull_request.head.repo.full_name != "
                  "github.repository && runner.environment != 'github-hosted'")

FORK_SCRIPT = ("echo \"::error::this pull request comes from a fork, and this job runs on a self-hosted machine that "
               "outlives it and runs this repository's later jobs, so the fork's code is not checked out here "
               "(si#1139). A maintainer who has read the change pushes its head to a branch of this repository and "
               "opens the pull request from there; jobs on GitHub-hosted runners run as before.\"\n"
               "exit 1")

FORK_NOTE = """si#1139: a `pull_request` run checks out the pull request's code, and on a self-hosted runner that
code runs on a machine that outlives the job: as the runner's user, beside its docker daemon, its caches
and its workspace, which this repository's later pushes and releases run on. GitHub keeps a fork's run
from the repository's secrets, not from that machine. So a run whose head is another repository stops
here, red and named, before the checkout. A pull request from a branch of this repository runs: whoever
can push a branch can change this workflow too. A GitHub-hosted machine is destroyed after the job, so
this step is skipped there."""

#: si#1250: the step that configures git right before a Windows checkout (`WINDOWS_GIT_NOTE`).
WINDOWS_GIT_NAME = "Configure git for a Windows checkout"
#: The kernel's own steps ahead of the checkout, in the order they are emitted (si#756, si#991). The fork refusal
#: (si#1139) follows them, in a workflow a pull request starts only, so it is not one of them.
PRE_CHECKOUT_NAMES = (REAP_NAME, RECLAIM_NAME)
#: Every step the kernel puts ahead of the checkout, the fork refusal and the Windows git configuration included:
#: what a reader of a job's own steps looks past.
#: si#1402: the step after an upload that only a person reads (`_upload_for_people`), for the report and the other files.
REPORT_LOST_NAME = "Say that the report was not uploaded"
EVIDENCE_LOST_NAME = "Say that the results beside the report were not uploaded"
KERNEL_STEP_NAMES = (*PRE_CHECKOUT_NAMES, EMPTY_NAME, FORK_NAME, WINDOWS_GIT_NAME, REPORT_LOST_NAME, EVIDENCE_LOST_NAME)


def _fork_step() -> Step:
    """The step before the checkout in a workflow `pull_request` starts (si#1139): refuses a fork's head."""
    return Step(verbatim={"name": FORK_NAME, "if": FORK_CONDITION, "run": FORK_SCRIPT + "\n"}, note=FORK_NOTE)


def pull_request_starts(on: object) -> bool:
    """Whether a workflow's `on:` names `pull_request`, in any of GitHub's three spellings (si#1139)."""
    if isinstance(on, str):
        return on == "pull_request"
    if isinstance(on, Mapping):
        return "pull_request" in on
    return isinstance(on, (list, tuple)) and "pull_request" in on


def _reclaim_step() -> Step:
    """The step after the reap and before the checkout (si#991): gives the workspace back to the runner's user."""
    return Step(verbatim={"name": RECLAIM_NAME, "if": REAP_CONDITION, "timeout-minutes": RECLAIM_TIMEOUT_MINUTES,
                          "shell": "bash", "run": RECLAIM_SCRIPT.replace("@TRUSTED_PATH@", TRUSTED_PATH) + "\n"},
                note=RECLAIM_NOTE)


def _empty_step(other: str = "", reaped: bool = True) -> Step:
    """The step after the reclaim in a job that can publish (si#1311), and for an `other` reason, the note's first words,
    in one that feeds such a job (si#1384) or deploys (si#1493): empties the workspace, `.git` included. `reaped`: the
    reap step stands above the reclaim."""
    note = EMPTY_NOTE
    if other:
        note = other + note[note.index("\nthe last job left"):]
    if not reaped:
        note = note.replace("Like the two steps above it", "Like the step above it")
    return Step(verbatim={"name": EMPTY_NAME, "if": REAP_CONDITION, "timeout-minutes": RECLAIM_TIMEOUT_MINUTES,
                          "shell": "bash", "run": EMPTY_SCRIPT.replace("@TRUSTED_PATH@", TRUSTED_PATH) + "\n"},
                note=note)


def _reap_step(product: str) -> Step:
    """The step every generated job starts with (si#756), valued with the product its label names."""
    label = f"{docker.RUN_LABEL}={product}"
    script = (REAP_SCRIPT.replace("@TRUSTED_PATH@", TRUSTED_PATH).replace("@FILTER@", shlex.quote(f"label={label}"))
              .replace("@WAIT@", str(REAP_WAIT_SECONDS)))
    return Step(verbatim={"name": REAP_NAME, "if": REAP_CONDITION, "timeout-minutes": REAP_TIMEOUT_MINUTES,
                          "shell": "bash", "run": script + "\n"},
                note=REAP_NOTE.format(label=label))


_HEADER = ("GENERATED from {source} by `{product} support github workflows`. Do not edit.",
           "",
           "The steps below are the product's own commands, resolved against {source}'s command tree, so",
           "a command that is renamed or removed breaks generation instead of leaving a workflow calling",
           "something that is gone. `--check` reports drift and returns 1.")


class Step(NamedTuple):
    """One step: either a product COMMAND or a verbatim GitHub step, never both.

    A command step is the point of this module - `command: test all` is resolved against the manifest and
    rendered as one `run:` line through the product's launcher. A verbatim step is everything a product
    legitimately needs that the kernel has no business modelling: `pypa/gh-action-pypi-publish`,
    `actions/upload-pages-artifact`, a shell script that reports whether a tag sits on `main`. It is
    dumped as declared.

    `note` is prose, emitted as a comment ABOVE the step. It exists because the alternative measured in
    the field is a generator that silently deletes the reasoning somebody wrote down.
    """

    command: str = ""
    #: The step keys carried beside a resolved command - `name:`, `if:`, `env:`, and anything else
    #: GitHub allows on a step. Kept in declared order, so `name:` written first is emitted first.
    modifiers: Mapping[str, object] = {}
    verbatim: Mapping[str, object] | None = None
    note: str = ""
    #: si#267: the command GROUPS this step stands in for. A step declaring them is not one step but a
    #: placeholder for however many the manifest's own tree implies, expanded at render, where the
    #: manifest is in hand.
    #:
    #: WHY A STEP AND NOT A JOB KEY, which is what the first draft built. A job-level `derive:` has to
    #: refuse `steps:` beside it - which one wins would otherwise depend on read order - and that
    #: refusal is an EXPRESSION RULE by CLAUDE.md's test: a product that wants the derived pipeline
    #: plus a Check Run reporter of its own is saying something a kernel could have honoured, and what
    #: it does instead is write the whole file by hand, which is the work si#267 exists to remove. As a
    #: step there is nothing to refuse: the product writes where the derived block goes, so the order
    #: stays the product's and the kernel decides nothing it was not asked to.
    derive: tuple[str, ...] = ()
    #: Parameter values this step hands the command, by parameter NAME. Rendered as `--name value` after
    #: the resolved command line, with the name checked against what the command actually declares - the
    #: same join `command:` already is, one level in. A workflow can no longer pass a parameter that does
    #: not exist, which a hand-typed `run:` line could and did.
    params: "Mapping[str, str | EnvValue]" = {}
    #: si#916: the hand-off uploads of the step before this one are written after it instead. The PyPI upload
    #: carries it, so the record `release pypi` writes leaves the job only once the upload went through.
    holds_handoff: bool = False
    #: si#1469: the bash script the command's line stands in, at `COMMAND_LINE`, where a step needs what the command
    #: prints; "" for a step that is the line alone.
    script: str = ""


#: Where `Step.script` has the command's line.
COMMAND_LINE = "@LINE@"


def emulation_step(platforms: Sequence[str], *, step_id: str | None = None) -> Step:
    """The step that registers emulation for `platforms` on the job's machine: the QEMU action with the kernel's
    binfmt pin, `labhost.BINFMT_IMAGE`, so `support runner arm64` and every workflow register the same thing (si#570).

    One shape for the release's `ci: emulates:` and the derived CI's `ci: emulates:` (si#860 final review), so the
    action, the pin and the key order cannot drift apart between them. `step_id` is the id a later step's
    condition reads; the release has none. The note is the caller's."""
    from simplon.adapters.labhost import BINFMT_IMAGE
    named: dict[str, object] = {"name": f"Register emulation for {', '.join(platforms)}"}
    if step_id is not None:
        named["id"] = step_id
    return Step(verbatim={**named, "uses": QEMU_ACTION,
                          "with": {"image": BINFMT_IMAGE, "platforms": ",".join(platforms)}})


#: The variables a runner sets with no `env:` of the workflow's - GitHub's own defaults. An `{ env: }` value
#: naming one, or one an `env:` of the step, its job or the workflow sets, renders as `"$NAME"`; any other name
#: is rendered guarded (`_rendered`, si#1024), since the runner may still set it.
GITHUB_SETS = re.compile(r"(GITHUB_|RUNNER_)[A-Z0-9_]+|CI")

@dataclass(frozen=True)
class Job:
    """One job. `runs_on` and the extras are the product's; the checkout and the interpreter are ours.

    `extras` is every job-level key the kernel does not interpret - `permissions`, `environment`,
    `needs`, `concurrency`, `if`, `strategy`, `timeout-minutes`. Carried through untouched rather than
    enumerated, because enumerating them would make this module the gatekeeper of GitHub's schema and it
    would be wrong the week GitHub adds a key.
    """

    name: str
    runs_on: "str | tuple[str, ...] | Mapping[str, object]"
    steps: tuple[Step, ...]
    python: str = ""
    checkout: bool = True
    note: str = ""
    extras: Mapping[str, object] = field(default_factory=dict)
    #: si#327: the KIND, kept and not only its consequences. Until now a job carried what the kind had
    #: already been resolved into - `runs_on`, the note, the env folded into `extras` - and threw the kind
    #: itself away. That was enough while every consequence was a value; it is not enough for one that is
    #: a STEP, because a step has to be written at render time, next to the product's own.
    runner: "runners.Runner | None" = None
    #: si#858: the job already carries its preparation (the docker probe, the disk preflight and cleanup) as
    #: steps of its own, with the ids its leaves' conditions read. Rendering inserts them only for a job
    #: that does not, so a derived job gets them once and in the place its conditions expect.
    prepared: bool = False
    #: si#860: what this job's command lines start with instead of `launcher(product)`. A platform cell job runs
    #: `${{ matrix.entry }}`, because its Windows cell types `<product>.cmd` where every other cell types the
    #: shell launcher; "" is the launcher, as for every job before si#860.
    entry: str = ""
    #: si#874 security review: False for a job that starts no container, which gets no si#756 reap step. That step
    #: falls back to a docker binary in the job's workspace, a previous job's leftover on a shared self-hosted
    #: machine, and the auto-merge job's token writes.
    reap: bool = True
    #: si#994: the commit the generated checkout takes (`ref:`), a GitHub expression; "" is the run's own.
    checkout_ref: str = ""
    #: si#1167: the workflow file the job runs instead of steps (`uses: ./.github/workflows/<file>`), "" for a job of
    #: steps. Such a job is written with no `runs-on:` and no steps; its `with:` and `secrets:` are in `extras`.
    calls: str = ""
    #: si#1250: a platform matrix job with a Windows cell, whose checkout is configured on that cell alone.
    windows_cells: bool = False
    #: si#1458: the platform cells of a matrix job whose rows only the run knows, all it can have.
    cells: tuple[str, ...] = ()
    #: si#1286: the platform cells of the matrix job this one needs whose files it takes (`handoff.Run.takes`).
    takes_cells: tuple[str, ...] = ()
    #: si#1321: one of the jobs that run a release's producers, each for its platforms (`handoff.Run.part`).
    part: bool = False
    #: si#1436: what the job does where another run was taken over (`takeover.SKIPPED`, `takeover.ONLY`), "" where it does
    #: not ask. Its `needs:` and `if:` are written once every job it needs is known (`takeover.behind`).
    on_takeover: str = ""
    #: si#1493: a stage of a rollout, which holds the values of the environment it deploys to.
    deploys: bool = False


@dataclass(frozen=True)
class Workflow:
    """One workflow file: what it is called, when it runs, and what it does.

    `exception` is the reason an entry writes its own workflow (si#864, see the module docstring); every entry
    that writes jobs or a trigger carries one. One that writes no job is the declared decline: it has no jobs and
    no trigger here - the file is somebody's own - and the string says WHY, because a decline with no reason is
    indistinguishable from an oversight the day somebody reads it.
    """

    key: str
    path: str
    name: str = ""
    note: str = ""
    on: object = None
    #: si#296: the environments this release is rolled out to, in order. A workflow carrying stages has
    #: no `jobs:` of its own - the kernel writes one per stage, from the environment matrix, which it
    #: only has at render.
    flow: "tuple[Stage, ...]" = ()
    #: The machine the generated stage jobs run on, and whatever the runner kind contributes. Declared at
    #: WORKFLOW level because the kernel writes the jobs: there is no job for a product to put it on.
    rollout_runs_on: "str | tuple[str, ...] | Mapping[str, object]" = ""
    rollout_env: Mapping[str, object] = field(default_factory=dict)
    #: The machine `runner:` named for a derived job, kept so its disk steps and note reach the job (si#327).
    rollout_runner: "runners.Runner | None" = None
    jobs: tuple[Job, ...] = ()
    exception: str = ""
    extras: Mapping[str, object] = field(default_factory=dict)
    #: si#490: the release aggregate's `<group> <name>`, when this workflow is its dispatch release; set by
    #: `releasepipeline.to_workflow` (si#862), never by `parse`.
    release: str = ""
    #: si#858: derived by `cipipeline` from the CI leaves rather than declared under `workflows:`.
    derived: bool = False
    #: si#862: the entry wrote `on:` itself, rather than taking si#787's default for a workflow of jobs only;
    #: beside the derived release a written trigger is refused (`releasepipeline._refuse_beside_the_release`).
    declared_on: bool = False
    #: si#873: the manifest's `sources:`, which every job that checks out gets a step for (`_sources_step`).
    #: Set by `parse` on a declared workflow; a derived job carries the step as a preparation step instead.
    sources: "tuple[sources.Source, ...]" = ()
    #: si#1334: the image every launcher start of the product runs, "" for a product on YAML. `cipipeline.workflows`
    #: sets it; `_render_job` puts the pull before the first start of a job that has none yet.
    start_image: str = ""
    #: si#1389: `handoffs: cache`; files cross between the jobs through the Actions cache. `cipipeline.workflows` sets it.
    cached: bool = False

    @property
    def generated(self) -> bool:
        """False for the declined Exception alone: an Exception with jobs or stages is rendered as written."""
        return not self.exception or bool(self.jobs or self.flow)


class Drift(NamedTuple):
    """One generated workflow that disagrees with the manifest, and the diff that shows how."""

    path: str
    diff: str


class Report(NamedTuple):
    """What `check` found, split so that a caller can say WHICH kind of wrong it is.

    Four buckets rather than a boolean, and the split is the point: "up to date", "drifted", "declared
    hand-written" and "in the directory and named by nobody" are four different situations, and a check
    that collapsed them would answer the one question si#40 says is unanswerable today.
    """

    agreed: tuple[str, ...]
    drifted: tuple[Drift, ...]
    declined: tuple[str, ...]
    unmanaged: tuple[str, ...]
    #: Declared hand-written, and there is no such file. THE MIRROR IMAGE of `unmanaged`: instead of a
    #: file nobody names, a name behind which no file stands - and it fails exactly the same way, by
    #: looking accounted for. A rename, a deletion "for now", a path typed with one letter wrong: each
    #: leaves a manifest that says a workflow is somebody's own work when nothing is there to own.
    absent: tuple[str, ...] = ()

    @property
    def ok(self) -> bool:
        """True when every claim the manifest makes about this directory holds.

        An UNMANAGED file counts against it. That is deliberate and it is the whole reason this bucket
        exists: a workflow nothing generates and nothing declares is the shape that already went wrong
        once, when three assertions ran against a CI file that had stopped executing months earlier.
        Declaring it `exception:` costs one line and moves it into a bucket that says somebody knows -
        but only while the file it names exists, which is what `absent` holds. The declaration has to
        keep being true, or it is just a quieter way of not looking.
        """
        return not self.drifted and not self.unmanaged and not self.absent


# --- parsing the section ---------------------------------------------------------------------------------


def parse(data: Mapping[str, object]) -> tuple[Workflow, ...]:
    """The `workflows:` section of a raw manifest, validated.

    Loud on every defect, like `simplon.manifest.environments.parse_data` and every other section parser here: a
    manifest that says something this module cannot render is a manifest defect, and the message names
    the workflow it is talking about.

    An ABSENT section declares nothing and is answered with `()` (si#858): it is no longer "nothing to
    generate", because `cipipeline.workflows` derives ci.yml where no entry declares it. An EMPTY one is
    still refused below - somebody halfway through a thought, not a statement.
    """
    section = data.get(SECTION)
    if section is None:
        return ()
    if not isinstance(section, Mapping) or not section:
        raise ValueError(f"'{SECTION}' must be a non-empty mapping of workflow name -> its declaration")

    declared = sources.declared(data)
    out = []
    for key, body in section.items():
        out.append(replace(_workflow(str(key), body), sources=declared))
    _reject_duplicate_paths(out)
    return tuple(out)


def exceptions(workflows: Sequence[Workflow]) -> tuple[workflowschema.WorkflowException, ...]:
    """si#864: every Exception among `workflows`, as the model's WorkflowException (spec section 6.3) - the
    workflows the kernel does not derive, each with its reason. The count is what `support github workflows`
    reports and `support:workflows-census` measures over every reachable product."""
    return tuple(workflowschema.WorkflowException(path=workflow.path, reason=workflow.exception)
                 for workflow in workflows if workflow.exception)


def _workflow(key: str, body: object) -> Workflow:
    where = f"workflow '{key}'"
    if not isinstance(body, Mapping):
        raise ValueError(f"{where}: must be a mapping, not {type(body).__name__}")
    _refuse_retired_keys(key, body, where)
    path = str(body.get("path") or f"{DIRECTORY}/{key}.yml")
    _check_path(path, where)

    # si#1166: the two retired si#864 forms are TaskRefused, so the launcher prints the diagnosis alone and not
    # inside a traceback that reads as a crash.
    if RETIRED_DECLINE in body:
        raise context.TaskRefused(
            f"{where}: `{RETIRED_DECLINE}:` is retired (si#864): a workflow the kernel does not derive is an "
            f"Exception, and every Exception says so with one word - write `{EXCEPTION_KEY}: \"<why no datum "
            f"expresses this yet, with the ticket that will>\"` in its place")
    exception = _exception(body, where)
    if exception and body.get("jobs") is None and body.get(FLOW_KEY) is None:
        # An Exception that writes no job declines to be generated: the file is the product's own. It must
        # decline COMPLETELY. Any other key beside the decline - a name, a trigger, `permissions:`, a misspelt
        # `jbos:` - would be read by nothing and dropped without a word (under `release` it would also switch the
        # derived release.yml off), so every key but the decline's own is named.
        stray = sorted("on" if k is True else str(k) for k in body if k not in _DECLINE_KEYS)
        if stray:
            raise ValueError(
                f"{where}: `{EXCEPTION_KEY}:` without `jobs:` says this file is the product's own and not "
                f"generated, so it cannot also declare {', '.join(f'`{k}:`' for k in stray)}, which nothing would "
                f"read - write the jobs (check the key's spelling), or remove the declaration")
        return Workflow(key=key, path=path, exception=exception)

    if not exception:
        written = ["jobs"] if body.get("jobs") is not None else []
        if _declared_trigger(body, where) is not None:
            written.append("on")
        if written:
            raise context.TaskRefused(
                f"{where}: writes {' and '.join(f'`{k}:`' for k in written)} and is no Exception (si#864): the "
                f"kernel derives the workflows, and an entry may write its own only as a counted Exception. "
                f"Say why no datum expresses it yet, with the ticket that will, in `{EXCEPTION_KEY}: \"<why>\"`, "
                f"or take {' and '.join(f'`{k}:`' for k in written)} out so the kernel derives the file")

    trigger = _declared_trigger(body, where)
    declared_on = trigger is not None
    stages = _stages(body, where)
    if trigger is None and not stages:
        trigger = _CI_TRIGGER
    # si#786: a rollout that writes no `on:` keeps none here. Whether a derived release dispatches it is known only
    # where the release is derived (`cipipeline._with_release`), which gives it `workflow_dispatch` or refuses it.
    # `flow:` AND `jobs:` TOGETHER ARE ALLOWED, and the refusal that stood here was struck for si#267's
    # reason: a product wanting the rollout plus a notification job of its own was saying something the
    # kernel could honour, and forbidding it sent them back to writing the whole file. The generated
    # stage jobs carry stable names (`deploy-<environment>`), so a product's own job hangs `needs:` on
    # one and the order stays the product's.
    runner, rollout_runs_on = ((None, "") if not stages
                               else _machine(body, body.get("runs-on") or body.get("runs_on"), where))
    rollout_env = _with_runner_env(runner, {}, where).get("env", {}) if runner is not None else {}
    jobs = body.get("jobs")
    # si#862: under `release` an entry may add no job: its `permissions:`, `env:`, `name:` or `note:` shape the
    # release derived from the ReleaseTask. Whether one exists is the manifest's to say, so
    # `releasepipeline.refuse_an_empty_entry` decides there.
    if not stages and key != RELEASE_KEY and (not isinstance(jobs, Mapping) or not jobs):
        raise ValueError(
            f"{where}: `jobs:` must be a non-empty mapping of job name -> its declaration, or "
            f"`{FLOW_KEY}:` must name the environments this release is rolled out to")

    return Workflow(key=key, path=path, name=str(body.get("name") or key),
                    note=str(body.get("note") or ""), on=trigger, flow=stages,
                    rollout_runs_on=rollout_runs_on, rollout_runner=runner,
                    rollout_env=rollout_env if isinstance(rollout_env, Mapping) else {},
                    jobs=tuple(_job(str(name), spec, where)
                               for name, spec in (jobs or {}).items()) if isinstance(jobs, Mapping)
                         else (),
                    extras=_workflow_extras(body), declared_on=declared_on, exception=exception)


def _exception(body: Mapping[object, object], where: str) -> str:
    """si#864: the entry's `exception:` reason, "" where it writes none.

    An EMPTY one is refused, and one that is no string (`true`, a list) is refused as no sentence: it reads as an
    Exception and says nothing about why, and the reason is the part that
    decays - "this one is the product's own" is easy to keep believing after it stopped being true."""
    if EXCEPTION_KEY not in body:
        return ""
    said = body.get(EXCEPTION_KEY)
    if said is not None and not isinstance(said, str):
        raise ValueError(f"{where}: `{EXCEPTION_KEY}:` must be a sentence saying why no datum expresses this "
                         f"workflow yet, got {type(said).__name__}")
    reason = (said or "").strip()
    if not reason:
        raise ValueError(f"{where}: `{EXCEPTION_KEY}:` must say why no datum expresses this workflow yet, in a "
                         f"sentence, not be empty")
    return reason


#: The workflow-level keys this module reads itself. Everything else GitHub allows at that level -
#: `permissions:`, `concurrency:`, `defaults:`, `env:`, `run-name:` - is the PRODUCT's and is carried
#: through, exactly as a job's unknown keys are.
FLOW_KEY = "flow"

# --- si#490, si#862: the dispatch release, derived from the ReleaseTask by `releasepipeline` -----------
#
# `workflows: release:` names the release workflow's entry, which adds jobs beside the derived `release` job.
RELEASE_KEY = "release"
#: The dispatch release's check (si#487): the first leaf, run before the cut.
RELEASE_CHECK = "release:check"
RELEASE_JOB = "release"
RELEASE_ENV = "RELEASE_VERSION"
#: si#787: the trigger of a workflow of jobs that declares no `on:` - a pull request, a push to the default
#: branch, and by hand. NOT `push` on every branch beside `pull_request`: that pair runs the whole CI twice
#: for every push to a PR branch, measured on simplon's #774 (runs 44454884131 and 44454889265, one head).
#: No merge queue (Marco, 2026-11-19). A product that writes `on:` keeps what it wrote.
#:
#: THE DEFAULT BRANCH IS A CONSTANT, and what that costs is stated rather than hidden. GitHub has no
#: placeholder for it in a `branches:` filter, so the name is written into the file; asking origin for it
#: (`gitops.remote_default_branch`) would make rendering, and the suite that holds the generated files
#: equal to the manifest, depend on the network. Measured 2026-11-20 over the GitHub API: every consumer
#: that declares `workflows:` is on `main`; cleon and agile-cockpit are on `master` and declare none. A
#: product on another branch writes `on:` itself, and until it does its pushes to that branch run nothing.
DEFAULT_BRANCH = "main"
#: PR #1178 review (si#1170): the step before a checkout of a handed-on ref, red when the ref is empty.
EMPTY_REF_NOTE = ("An empty `ref:` would check out the run's own commit rather than the one handed on, and "
                  "actions/checkout does not refuse it (si#1170).")
EMPTY_REF_NAME = "The commit to check out is named"
EMPTY_REF_GUARD = ('if [ -z "$CHECKOUT_REF" ]; then\n'
                   '  echo "::error::no commit to check out: the job that names it handed on nothing, and an empty ref '
                   "would check out the run's own commit instead. Re-run the whole run\"\n"
                   "  exit 1\n"
                   "fi\n")
#: si#1250: the step before the checkout on a Windows machine. `core.longpaths` lets git write a path past 260
#: characters (the image enables long paths in the OS, git still refuses them without it); `core.autocrlf=true` is
#: Git for Windows' installer default, stated so the checkout's bytes do not hang on how the image installed git.
WINDOWS_GIT_NOTE = """si#1250: on Windows the checkout converts text files to CRLF (core.autocrlf=true, the Git for Windows
default, stated here) and may write paths past 260 characters (core.longpaths=true). A file compared byte for
byte is marked `-text` in the product's .gitattributes, so no checkout converts it."""
WINDOWS_GIT_SCRIPT = ("git config --global core.autocrlf true\n"
                      "git config --global core.longpaths true\n")
#: si#1250: the `if:` of that step in a platform matrix job, whose cells are not all Windows.
WINDOWS_ONLY = "runner.os == 'Windows'"
#: si#1170: the branches a release line lives on, `release/vX.Y`. A push to one runs CI like a push to the default
#: branch, because a patch release is cut from a commit of its line's branch and `release check` asks for the
#: green ci.yml run of exactly that commit.
RELEASE_LINES = "release/v*"
_CI_TRIGGER: Mapping[str, object] = {"pull_request": None, "push": {"branches": [DEFAULT_BRANCH, RELEASE_LINES]},
                                     "workflow_dispatch": None}
#: si#719: the workflow default when the product declares none - what a job needs to check the repository
#: out, and nothing it could write with.
_WORKFLOW_DEFAULT_PERMISSIONS: Mapping[str, str] = {"contents": "read"}


#: si#862: the keys `workflows:` no longer reads, each with the place that now says it. The release is derived into
#: release.yml from the ReleaseTask (the aggregate under `ci: release:` that `produces: { release: <artifact> }`),
#: and `workflows: release:` only adds jobs beside it. A retired key fails loudly rather than being ignored or carried
#: to GitHub as a workflow key: nothing reads it any more, so a silent pass would release on another machine, with
#: no emulator or under another time limit than the one written.
_RETIRED_KEYS: Mapping[str, str] = {
    RELEASE_KEY: "`release:` is retired: the release is derived into release.yml from the ReleaseTask, the "
               "aggregate under `ci: release:` that `produces: { release: <artifact> }`, and `workflows: release:` "
               "adds jobs beside it - remove the key",
    EMULATES_KEY: "`emulates:` is retired: the release job's emulation is `ci: { emulates: [...] }` on the "
                  "ReleaseTask under `ci: release:`; a job you write registers emulation itself, with a "
                  f"`uses: {QEMU_ACTION}` step",
    TIMEOUT_KEY: "`timeout_minutes:` is retired: the release job's time limit is `ci: { timeout_minutes: }` on the "
                 "ReleaseTask under `ci: release:` (the default is "
                 f"{RELEASE_TIMEOUT_MINUTES}); a job you write carries `timeout-minutes:` itself",
}
#: si#862: beside the release, a workflow-level machine named the derived release job's; nothing reads it any more.
_RETIRED_MACHINE_KEYS = ("runs-on", "runs_on", runners.KEY)
_RETIRED_MACHINE = ("`{key}:` is retired here: under `workflows: release:` it named the release job's machine, which "
                    "is now `ci: {{ runner: }}` on the ReleaseTask under `ci: release:` (the product's top-level "
                    "`runner:` when it names none), and it names the machine of no job you write - each of those "
                    "says `runs-on:` or `runner:` itself")


def _refuse_retired_keys(key: str, body: Mapping[object, object], where: str) -> None:
    """si#862: every retired key the entry writes, refused in one message, each with the place that now says it.

    A DIAGNOSIS: nothing reads these keys any more, so each would be ignored silently - the release would run on
    another machine, register no emulator or keep another time limit than the one the manifest shows. Every key
    is named at once, so a product that wrote several (firn's entry writes `release:`, `timeout_minutes:` and
    `runs-on:`) learns the whole move from one run. Under any key for `release:`, `emulates:` and
    `timeout_minutes:`, which were read only beside `release:`; the machine keys only under `release` and beside
    no `flow:`, because a rollout's machine is still read there, under any key."""
    said = [_RETIRED_KEYS[name] for name in _RETIRED_KEYS if body.get(name) is not None]
    if key == RELEASE_KEY and body.get(FLOW_KEY) is None:
        said += [_RETIRED_MACHINE.format(key=name) for name in _RETIRED_MACHINE_KEYS if body.get(name) is not None]
    if said:
        raise ValueError(f"{where}: si#862 retired these keys, the release is derived from the ReleaseTask - "
                         + "; ".join(said))


def _refuse_emulates_where_it_cannot_register(runner: "runners.Runner", emulates: tuple[str, ...],
                                              where: str) -> None:
    """#722, si#863: `emulates:` on a runner kind with `can_emulate = false` is refused at generation.

    A DIAGNOSIS: on an LXC runner `tonistiigi/binfmt --install`, which `setup-qemu-action` runs, is refused with
    `permission denied` on `/proc/sys/fs/binfmt_misc/register` (si#358), so the release job would fail in its
    first step and nothing said so when the file was written. A derived CI job names the same gap in its note
    instead (si#860); a release cannot, because it would release past a suite that never ran its foreign
    binaries. Since si#862 the release job's machine is always a kind (`releasepipeline.derive`)."""
    if not emulates or workflowschema.RUNNER_KINDS[runner.kind].can_emulate:
        return
    able = ", ".join(kind for kind, data in workflowschema.RUNNER_KINDS.items() if data.can_emulate)
    raise ValueError(
        f"{where}: `ci: {EMULATES_KEY}:` ({', '.join(emulates)}) asks the release job to register emulation, and "
        f"its runner kind `{runner.kind}` cannot register emulation (#722). On an LXC runner, for example, the "
        f"registration is refused with `permission denied` on `/proc/sys/fs/binfmt_misc/register`. Either "
        f"register it once on the machine itself, by hand and as root, as si#358 describes (`runner:arm64`; "
        f"on an LXC runner a boot-time registration in the container's own binfmt_misc), and drop "
        f"`{EMULATES_KEY}:`, or run the release on a runner kind that can ({able}), named with `ci: {{ runner: }}` "
        f"on the release aggregate")


class Stage(NamedTuple):
    """One environment a release is rolled out to, and whether a person releases it.

    `approval` does not gate anything here: it says the generated job carries GitHub's own
    `environment:`, which is where an account configures required reviewers, wait timers and the secrets
    that stage may see. The kernel names the environment and stops - who may approve is an account
    setting and has no business in a manifest, which is also the only place it can be changed without a
    commit.
    """

    to: str
    approval: bool = False
    #: si#1469: the product's commands that must succeed in the stage's job before it deploys (a snapshot).
    depends_on: tuple[str, ...] = ()


def _stages(body: Mapping[object, object], where: str) -> "tuple[Stage, ...]":
    """`flow: [{to: test}, {to: prod, approval: true}]` - the ORDER environments are reached in.

    THE SPLIT THIS RESTS ON (owner decision, 2026-09-19): the environment says WHAT it receives, through
    `deploys:` in the matrix; the flow says in WHICH ORDER and which stage a person releases. Two
    questions, two places, for the reason `backend:` and `carrier:` are already two: a staging instance
    wants the newest publication and a production one wants a chosen tag, and that is true however the
    rollout is triggered. Putting the version here too would give one truth two homes.

    An environment that declares no `deploys:` is started by hand, with the version typed (si#1469, `stages_by_hand`).
    """
    value = body.get(FLOW_KEY)
    if value is None:
        return ()
    if not isinstance(value, Sequence) or isinstance(value, str) or not value:
        raise ValueError(
            f"{where}: `{FLOW_KEY}:` is the ORDERED list of environments a release is rolled out to - "
            f"`[{{to: test}}, {{to: prod, approval: true}}]`. Got {type(value).__name__}")
    stages: list[Stage] = []
    seen: set[str] = set()
    for index, item in enumerate(value):
        at = f"{where}, {FLOW_KEY} stage {index + 1}"
        if not isinstance(item, Mapping):
            raise ValueError(f"{at}: must be a mapping naming `to:`, not {type(item).__name__}")
        to = str(item.get("to") or "").strip()
        if not to:
            raise ValueError(f"{at}: declares no `to:`, so nothing says which environment it reaches")
        if to in seen:
            # A rollout that reaches one environment twice deploys it and then deploys it again, and the
            # second job's verdict is about the first job's deployment. Whatever that is, it is not a
            # stage.
            raise ValueError(f"{at}: reaches '{to}' a second time; a stage is one environment, once")
        seen.add(to)
        approval = item.get("approval", False)
        if not isinstance(approval, bool):
            raise ValueError(f"{at}: `approval:` is true or false, got '{approval}'")
        before = item.get("depends_on", ())
        if "depends_on" in item and (not isinstance(before, Sequence) or isinstance(before, str) or not before
                                     or not all(isinstance(words, str) and words.strip() for words in before)):
            raise ValueError(f"{at}: `depends_on:` is a list of this product's commands that must succeed before the "
                             f"stage deploys, `[deploy snapshot]`. Got {before!r}")
        unknown = sorted(k for k in item if str(k) not in ("to", "approval", "depends_on"))
        if unknown:
            raise ValueError(
                f"{at}: declares {', '.join(str(k) for k in unknown)}, which a stage does not take. A "
                f"stage names `to:` and optionally `approval:` and `depends_on:`; what the environment RECEIVES is its own "
                f"`deploys:` in the matrix")
        stages.append(Stage(to=to, approval=approval, depends_on=tuple(before)))
    return tuple(stages)


_OWN_WORKFLOW_KEYS = frozenset({"path", EXCEPTION_KEY, "name", "note", "on", "jobs", FLOW_KEY, "runs-on", "runs_on",
                                runners.KEY, True})


def _workflow_extras(body: Mapping[object, object]) -> dict[str, object]:
    """Every workflow-level key the kernel does not interpret, in declared order.

    DROPPING THESE SILENTLY WAS A REAL DEFECT, and it is this project's own recurring one wearing a new
    hat: the reader saw a workflow, the writer saw a workflow, and the key in between was gone with
    nobody told. Measured across the sixteen real workflows of the six products, eleven carry at least
    one - `permissions:` in ten files, `concurrency:` in three, `defaults:` in two.

    The one that shows why silence was the wrong answer: agile-cockpit's nightly declares
    `defaults: run: shell: bash`, and it is there so that `<product>.sh test system | tee run.log` does
    not swallow the left-hand side's exit code. Its own comment calls losing it "the same road to 'green
    though nothing ran' as a `|| true`, only quieter". A generator that dropped it would have restored
    that defect on adoption - and `--check` would have stayed green, because neither side would have had
    the key.

    CARRIED rather than REFUSED, and the choice is measured rather than tidy. Refusing is diagnosis and
    costs nothing in the abstract, but here it would make eleven of sixteen real workflows inexpressible
    for no gain: the kernel has no opinion about any of these keys and never needs one. Carrying them
    also keeps the three levels consistent - a job already does exactly this, and a step already refuses
    what it cannot place. Only this level was silent, and the inconsistency is what gave it away.
    """
    return {str(k): v for k, v in body.items() if k not in _OWN_WORKFLOW_KEYS}


def _declared_trigger(body: Mapping[object, object], where: str) -> object:
    """A workflow declaration's `on:`, read under the key it actually lands on.

    THE TRAP, ON THE INPUT SIDE, and it caught the first run of this module against simplon's own
    manifest. YAML 1.1 reads the bare word `on` as a BOOLEAN, so an author who writes the trigger the
    natural way - exactly as it is written in a workflow file - hands `yaml.safe_load` a mapping keyed by
    `True`, and a parser looking for `"on"` finds nothing and reports a manifest with a perfectly good
    trigger as declaring none. That is the failure si#40 names from the other direction: searching for
    `push` in a section you never had, and reading the miss as an answer.

    So BOTH spellings are accepted, because both are things a reasonable author writes, and declaring
    them TOGETHER is refused: two keys that mean one thing, with only PyYAML's opinion deciding which
    wins, is a declaration whose meaning depends on a detail nobody should have to know.
    """
    quoted, bare = body.get("on"), body.get(True)
    if quoted is not None and bare is not None:
        raise ValueError(
            f"{where}: declares the trigger twice, as `on:` and as `\"on\":`. YAML 1.1 reads the bare "
            f"word as a boolean, so those are two different keys carrying one meaning - keep one")
    return bare if bare is not None else quoted


def _check_path(path: str, where: str) -> None:
    """The file must land where GitHub reads, under a name GitHub reads.

    A workflow written anywhere else is a file nobody runs, which is the failure this whole module is
    about - so it is refused at declaration time rather than produced and wondered at.
    """
    candidate = Path(path)
    if candidate.is_absolute() or ".." in candidate.parts:
        raise ValueError(f"{where}: `path:` must be relative to the product root, got '{path}'")
    if candidate.parent.as_posix() != DIRECTORY:
        raise ValueError(f"{where}: `path:` must be under '{DIRECTORY}/', got '{path}'")
    if candidate.suffix not in (".yml", ".yaml"):
        raise ValueError(f"{where}: `path:` must end in .yml or .yaml, got '{path}'")


def _reject_duplicate_paths(workflows: Sequence[Workflow]) -> None:
    """Two entries writing one file is a manifest defect, not a last-one-wins.

    It matters more here than it would elsewhere: the loser would silently never be produced, and the
    directory scan would still find the file and call it managed - so nothing would report it.
    """
    seen: dict[str, str] = {}
    for workflow in workflows:
        if workflow.path in seen:
            raise ValueError(f"workflows '{seen[workflow.path]}' and '{workflow.key}' both declare "
                             f"'{workflow.path}'; one file has one owner")
        seen[workflow.path] = workflow.key


def _machine(spec: Mapping[str, object], declared_runs_on: object,
             where: str) -> "tuple[runners.Runner | None, str | tuple[str, ...] | Mapping[str, object]]":
    """What the job runs on, from `runner:` when it names a kind and from `runs-on:` when it does not.

    si#267's second decision, and the reason it is a KIND rather than a set of facts in the manifest.
    "This runner is Debian, so no `setup-python`" is a fact about a MACHINE; today it could only be
    written in a product's manifest, which is why moving one repository's CI to a self-hosted runner
    meant rediscovering what another product in this family had already learned - from a comment in its
    manifest, if you thought to look there. A kind is carried once, for everybody.

    BOTH SPELLINGS STAY, and that is not a transition period. `runs-on:` is the whole of what a product
    needs when its machine has nothing to teach anybody, and a kernel that forced every product through a
    table of kinds would be refusing something they can legitimately say. Declaring BOTH is refused,
    because then two lines answer one question and which of them wins is a coin toss.
    """
    declared_runner = spec.get(runners.KEY)
    if declared_runner is not None and declared_runs_on:
        raise ValueError(f"{where}: declares both `{runners.KEY}:` and `runs-on:`, which answer the same "
                         f"question. `{runners.KEY}:` names a KIND of machine and the labels come with "
                         f"it; `runs-on:` names labels and says nothing about the machine")
    if declared_runner is None:
        return None, _runs_on(declared_runs_on, where)
    runner, labels = runners.resolve(declared_runner, where)
    return runner, labels[0] if len(labels) == 1 else labels


def _with_runner_env(runner: "runners.Runner", extras: dict[str, object],
                     where: str) -> dict[str, object]:
    """The job's `env:` with the kind's own settings in it, and a conflict refused rather than resolved.

    A key the kind sets and the product sets differently is REFUSED: letting either win silently would
    make the generated file disagree with one of the two lines that produced it, and a reader of the
    workflow would have no way to tell which.
    """
    if not runner.env:
        return extras
    declared = extras.get("env")
    if declared is not None and not isinstance(declared, Mapping):
        raise ValueError(f"{where}: `env:` is a mapping of name -> value, not {type(declared).__name__}")
    product = dict(declared or {})
    clash = [name for name, value in runner.env.items()
             if name in product and str(product[name]) != value]
    if clash:
        raise ValueError(
            f"{where}: '{runner.kind}' already sets "
            + ", ".join(f"`{name}: {runner.env[name]}`" for name in clash)
            + ", and this job sets "
            + ", ".join(f"`{name}: {product[name]}`" for name in clash)
            + ". One of them would win silently and the file would then disagree with the manifest that "
              "produced it - say it once. If the kind is wrong for this machine, name the labels with "
              "`runs-on:` and set the environment yourself, or ask for a kind that describes it: a "
              "machine the table gets wrong is the table's problem, not a line to override")
    return {**extras, "env": {**runner.env, **product}}


def _note_of(spec: Mapping[str, object], runner: "runners.Runner | None") -> str:
    """The job's note, with the kind's one line in front of it.

    A generated file has to explain itself to whoever opens it. A reader who finds `runs-on: ghr-8` and
    `DELIVERY_DOCKER_BOOTSTRAP: '1'` beside each other must not have to find this kernel to learn why they
    belong together - the same reason `CHECKOUT_NOTE` is emitted rather than assumed.
    """
    own = str(spec.get("note") or "")
    if runner is None:
        return own
    said = runner.why
    if runner.setup_python:
        # si#997: which interpreter the job gets is the job's `python:`, so the note says it per job. The kind's
        # line used to announce `setup-python` above every derived ci.yml, none of which ran it.
        python = spec.get("python")
        said += (f" `{SETUP_PYTHON_ACTION.partition('@')[0]}` puts Python {python} here, and the launcher builds its venv with it."
                 if python is not None else
                 " This job pins no Python, so the launcher builds its venv with the runner's own python3.")
    # WRAPPED, because the table's line is one sentence of prose and every other note in these files is
    # hand-wrapped to about this width. A comment that runs to 300 columns is one nobody reads in a diff.
    why = textwrap.fill(said, width=95)
    return f"{why}\n\n{own}" if own else why


def _runs_on(value: object, where: str) -> "str | tuple[str, ...] | Mapping[str, object]":
    """`runs-on:` as the product wrote it, and NOT coerced to a string (si#266).

    `str(value)` was the whole bug. A list is the documented way to select a self-hosted runner, because
    one label is rarely enough once an account has more than one machine - and `["self-hosted", "windows",
    "vmware"]` came out as the single label `"['self-hosted', 'windows', 'vmware']"`. Valid YAML, valid
    GitHub syntax, and it selects a runner that cannot exist, so the job queues for ever with no error
    anywhere: the workflow generates, commits, reviews and runs, and nothing says a word. Found from
    `secure-windows-images`, whose Windows template build needs a specific machine.

    `str()` on a value whose TYPE carries meaning is the same defect `context.section` was given a
    `blame` for. The rendering half needed nothing: `_scalar` delegates to `yaml.safe_dump` in flow style,
    so a tuple comes out as `[self-hosted, windows, vmware]` and a mapping as GitHub's `group:`/`labels:`
    form. All that was missing was letting the value through intact.

    THE MAPPING FORM IS ACCEPTED RATHER THAN REFUSED, deliberately. GitHub documents three shapes and
    refusing one of them would be an expression rule - a product could no longer say something it can
    legitimately mean - bought for nothing, since the renderer already handles it. What is refused is a
    value of a kind GitHub has no reading for at all, which is diagnosis: a number, a bool, or a list
    with something other than a label in it.
    """
    if not value:
        raise ValueError(f"{where}: declares no `runs-on:`. The runner image is the product's choice "
                         f"and the kernel has no default worth imposing")
    if isinstance(value, str):
        return value
    if isinstance(value, Mapping):
        return value
    if isinstance(value, Sequence):
        wrong = [item for item in value if not isinstance(item, str)]
        if wrong:
            raise ValueError(
                f"{where}: `runs-on:` is a list of runner LABELS, and "
                + ", ".join(repr(item) for item in wrong)
                + " is not one. A label is a string; a list of them selects a runner carrying all of "
                  "them")
        return tuple(value)
    raise ValueError(f"{where}: `runs-on:` is a label, a list of labels, or GitHub's `group:`/`labels:` "
                     f"mapping - not {type(value).__name__} ({value!r}). Coercing it would emit a label "
                     f"no runner can carry, and the job would queue for ever with nothing to read")


def _job(name: str, spec: object, where: str) -> Job:
    where = f"{where}, job '{name}'"
    if not isinstance(spec, Mapping):
        raise ValueError(f"{where}: must be a mapping, not {type(spec).__name__}")
    runner, runs_on = _machine(spec, spec.get("runs-on") or spec.get("runs_on"), where)
    steps = spec.get("steps")
    if not isinstance(steps, Sequence) or isinstance(steps, str) or not steps:
        raise ValueError(f"{where}: `steps:` must be a non-empty list")

    python = spec.get("python")
    checkout = spec.get("checkout", True)
    if not isinstance(checkout, bool):
        raise ValueError(f"{where}: `checkout:` is true or false, got '{checkout}'")

    known = {"runs-on", "runs_on", "steps", "python", "checkout", "note", runners.KEY}
    extras = {str(k): v for k, v in spec.items() if str(k) not in known}
    if runner is not None:
        if python is not None:
            refuse_a_pin_it_cannot_honour(runner, python, where)
        extras = _with_runner_env(runner, extras, where)
    return Job(name=name, runs_on=runs_on, python=str(python) if python is not None else "",
               checkout=checkout, note=_note_of(spec, runner), runner=runner,
               steps=tuple(_step(item, f"{where}, step {i + 1}") for i, item in enumerate(steps)),
               extras=extras)


def refuse_a_pin_it_cannot_honour(runner: "runners.Runner", python: object, where: str) -> None:
    """A `python:` pin on a kind `actions/setup-python` cannot hand an interpreter to, refused: a declared job's
    `python:`, and since si#997 the product runner's `runner: { python: }` (`cipipeline.runner_of`)."""
    if not runner.setup_python:
        raise ValueError(
            f"{where}: '{runner.kind}' cannot be handed an interpreter by "
            f"`{SETUP_PYTHON_ACTION.partition('@')[0]}`, so `python: {python!r}` is a pin that cannot be honoured - "
            f"and a pin that cannot be honoured reads as a guarantee and is a wish. {runner.why} "
            f"Drop it, or put an interpreter where the runner can find it, which is a statement "
            f"about a machine and not about this product")


def _step(item: object, where: str) -> Step:
    if not isinstance(item, Mapping):
        raise ValueError(f"{where}: must be a mapping, not {type(item).__name__}")
    note = str(item.get("note") or "")
    command = str(item.get("command") or "").strip()
    rest = {str(k): v for k, v in item.items() if str(k) not in ("command", "note", DERIVE_KEY)}

    derived = _derived_groups(item, where)
    if derived:
        # A step that stands in for however many the tree implies cannot also be one step of its own:
        # the same two-bodies-in-one-step refusal `command:` beside `uses:` already carries, and for the
        # same reason - which body wins would depend on the order keys are read in.
        clash = sorted(k for k in ("command", "uses", "run") if (k == "command" and command) or k in rest)
        if clash:
            raise ValueError(
                f"{where}: `{DERIVE_KEY}:` stands in for every step the named groups imply, so this "
                f"step cannot also declare {', '.join(clash)}. Put the derived block and your own step "
                f"side by side in `steps:` instead - the order there is yours")
        return Step(derive=derived, note=note)

    if command:
        # `command:` is the step's BODY, not the whole step. A second body beside it - `uses:` or a
        # `run:` of its own - is refused, because which one wins would then depend on the order the
        # renderer happens to read keys in. Everything else GitHub allows on a step is the product's and
        # is carried: `name:`, `if:`, `env:`, `id:`, `continue-on-error:`, `working-directory:`,
        # `timeout-minutes:`.
        #
        # WHY THAT MATTERS MORE THAN IT LOOKS, measured: of the 41 command-invoking steps in the six
        # products' real workflows, 34 carry `name:`, `if:` or `env:`. Without this they would each have
        # had to be written as a verbatim `run:` line - which is exactly the hand-typed, unchecked string
        # this module exists to abolish, so a rule meant to keep a step honest would have driven five out
        # of six steps back out of the mechanism. Two of the five lines si#40 quotes as its own evidence
        # carry `if: always()`.
        clash = sorted(k for k in ("uses", "run") if k in rest)
        if clash:
            raise ValueError(
                f"{where}: `command:` already gives this step its body, so it cannot also declare "
                f"{', '.join(clash)} - drop one of the two")
        # `params:` is the command's, not GitHub's (si#368). It used to fall through into the modifiers
        # and be written out as a step key GitHub does not have, so `params: { platform: linux/amd64 }`
        # produced a workflow that ran the command WITHOUT the parameter, and said nothing. It is read
        # here and rendered as `--name value`, checked against what the command declares.
        raw = rest.pop("params", None) or {}
        if not isinstance(raw, Mapping):
            raise ValueError(f"{where}: `params:` must map parameter names to values, not "
                             f"{type(raw).__name__}")
        params = {str(k): param_value(v, where=f"{where}, `params: {k}`") for k, v in raw.items()}
        return Step(command=command, modifiers=rest, note=note, params=params)
    if not rest:
        raise ValueError(f"{where}: declares neither `command:` nor a verbatim GitHub step")
    if "uses" not in rest and "run" not in rest:
        raise ValueError(f"{where}: a verbatim step needs `uses:` or `run:`; for a product command say "
                         f"`command: <group> <name>` and let it be resolved against the manifest")
    return Step(verbatim=rest, note=note)


#: si#1024: what the shell says when a `{ env: NAME }` the generator saw no `env:` set is unset on the runner. It
#: follows bash's own `NAME: ` in the step's log, so it reads as one sentence there. Short and without `: `, so
#: the `run:` line stays a plain scalar on one line.
UNSET_NOTE = "is unset, and no env of the workflow sets it"


def _seen(value: EnvValue, env: "frozenset[str]") -> bool:
    """Whether the generator saw `value`'s variable set: by an `env:` it was handed, or by GitHub itself."""
    return value.name in env or GITHUB_SETS.fullmatch(value.name) is not None


def _rendered(value: "str | EnvValue", env: "frozenset[str]" = frozenset(), shell: object = None) -> str:
    """A value as the shell receives it: a literal shell-quoted, a variable double-quoted (si#488).

    A variable no `env:` of the step, its job or the workflow sets, and GitHub does not set either, is GUARDED
    with `${NAME?...}` (si#1024): the generator cannot prove it unset - HOME and PATH are set on every runner, a
    self-hosted runner brings its own environment, an earlier step may write `$GITHUB_ENV` - but the shell can,
    and it stops the step there rather than running the command as if no value were given. Set is all it asks:
    an empty value passes, as it always did. A name the generator saw set is written as it always was.

    si#686: in `cmd` (the Windows launcher's shell, `on_host`) a variable is `%NAME%` and a literal is
    double-quoted, because cmd reads neither `$NAME` nor single quotes. Only a variable the generator saw set
    reaches here in cmd: `_parameters` refuses the others, since cmd has no guard to write."""
    if _cmd(shell):
        if isinstance(value, EnvValue):
            return f'"%{value.name}%"'
        return value if _CMD_SAFE.fullmatch(value) else '"' + value.replace('"', '""') + '"'
    if not isinstance(value, EnvValue):
        return shlex.quote(value)
    if _seen(value, env):
        return f'"${value.name}"'
    return f'"${{{value.name}?{UNSET_NOTE}}}"'


#: si#686: a literal cmd passes as written: no space, quote, caret, ampersand, pipe, redirection, percent or bang.
_CMD_SAFE = re.compile(r"[A-Za-z0-9_@+=:,./-]+")


def _cmd(shell: object) -> bool:
    """Whether a step runs in Windows' `cmd` (si#686), by the program's name as `_execs` reads bash's."""
    words = str(shell).split() if shell is not None else []
    return bool(words) and PurePosixPath(words[0].replace("\\", "/")).name.lower() in ("cmd", "cmd.exe")


def _names(env: object) -> "frozenset[str]":
    """The variable names an `env:` mapping sets; none for anything else."""
    return frozenset(str(k) for k in env) if isinstance(env, Mapping) else frozenset()


def _parameters(manifest: Manifest, group: str, name: str,
                params: "Mapping[str, str | EnvValue]", *, where: str,
                env: "frozenset[str]" = frozenset(), shell: object = None) -> str:
    """`{"version": "1.4.0"}` -> ` --version 1.4.0`, with the name checked against the command.

    THE JOIN si#40 IS ABOUT, one level in. A workflow may only run a command the manifest declares, and
    now it may only hand that command a parameter the command declares - so a renamed parameter breaks
    generation instead of becoming a `run:` line that fails on a runner three minutes into a job.

    POSITIONAL OR OPTION IS THE CLI'S ANSWER, asked of the same decision it uses (si#471):
    `signatures.positional`, over the body's signature and the manifest's presentation together. It
    used to be read off `argument:` in `params:` alone, which is half the fact - a parameter the body
    takes WITHOUT a default is positional too - so `release tag` with `params: { tag: v1.4.0 }` rendered
    as `release tag --tag v1.4.0` and was a usage error on a runner. Options come first and positionals
    after - the options in the order the step wrote them, the positionals in the order the body takes
    them, because that order is what assigns a positional its meaning - and a `--` between the two.

    It costs an import of the body, and only for a step that passes a value: the same import the CLI
    makes to assemble the command the step runs, so a body the generator cannot import is one the
    step could not have run either. The value is shell-quoted, and what it is is the manifest's
    business: a rollout renders `deploys:` here, which is a literal nobody outside the repository chose.
    """
    if not params:
        return ""
    spec = manifest.tasks.get(group, {}).get(name)
    declared = dict(getattr(spec, "params", {}) or {})
    # The BODY's signature counts as well as the presentation (final review of si#490): a product command
    # may take a parameter it never describes under `params:`, and the CLI hands it one all the same.
    signature = ({p.name: p for p in signatures.bindable(work.body_of(spec, where=where))}
                 if isinstance(spec, Task) else {})
    for key in params:
        if key not in declared and key not in signature:
            raise ValueError(
                f"{where}: `{group.replace('.', ' ')} {name}` declares no parameter '{key}' - it takes "
                f"{', '.join(sorted({*declared, *signature})) or 'none'}. A workflow that passed one anyway "
                f"would fail on a runner, with the manifest looking correct")
    reads_positionally = {key for key in params
                          if key in signature and signatures.positional(signature[key], declared.get(key))}
    for key, value in params.items():
        if isinstance(value, EnvValue) and not _seen(value, env) and not _execs(shell):
            # si#1024: the guard is POSIX `${NAME?...}`. In pwsh it is braced-variable syntax and would pass an
            # empty value green, and in any other shell the kernel cannot write it.
            raise ValueError(
                f"{where}: `params: {key}` reads ${value.name}, which no `env:` of this step, its job or the "
                f"workflow sets, and the step runs in `shell: {shell}`, where the kernel cannot write the line "
                f"that stops it when {value.name} is unset - set {value.name} in one of those `env:`, or run "
                f"the step in bash or sh")
    # si#789: a `bool` the body takes as an OPTION is a FLAG on the command line (Typer reads it so), so `true` writes
    # the flag and `false` leaves it out; `--dry-run true` would be a usage error on the runner. A bool the CLI reads
    # positionally - one the body takes without a default - is no flag: its value is the argument (si#681).
    flags = {key for key in params if key in signature and key not in reads_positionally
             and signatures.is_flag(signature[key])}
    negated: set[str] = set()
    for key in flags:
        if isinstance(params[key], EnvValue) or str(params[key]).lower() not in ("true", "false"):
            raise ValueError(
                f"{where}: `{group.replace('.', ' ')} {name}` reads `{key}` as a flag: give it true or false, not "
                f"{params[key]!r}")
        if str(params[key]).lower() == "false" and signature[key].default is not False:
            # Leaving the flag out means false only when false is the default. Otherwise `false` needs the
            # `--no-<name>` Typer derives for a bool, and the CLI keeps that only for a parameter `params:` does
            # not describe - naming the long decl suppresses it (`signatures.option_decl`; si#681 measured both
            # on the app `cli._bound` builds). Without it, dropping the flag would run the step the other way.
            if not signatures.shape(key, required=False, presentation=declared.get(key)).declared:
                negated.add(key)
                continue
            flag = key.replace("_", "-")
            default = str(signature[key].default).lower()
            raise ValueError(
                f"{where}: `{group.replace('.', ' ')} {name}` reads `{key}` as a flag that defaults to {default} and "
                f"has no `--no-{flag}`, so `false` cannot be said on its command line - leaving the flag out would "
                f"run it with `{key}` {default}. Drop the parameter, or bind it with `with:` where the body reads it")
    options = [f"--no-{key.replace('_', '-')}" if key in negated
               else f"--{key.replace('_', '-')}" if key in flags
               else f"--{key.replace('_', '-')} {_rendered(value, env, shell)}"
               for key, value in params.items()
               if key not in reads_positionally
               and not (key in flags and key not in negated and str(value).lower() == "false")]
    positionals = [_rendered(params[key], env, shell) for key in signature if key in reads_positionally]
    # `--` before the positionals, so a value starting with `-` cannot be read as an option - the
    # convention an aggregate's `passes:` already follows, built by the same function.
    line = " ".join(signatures.command_line(options, positionals))
    return f" {line}" if line else ""


# --- a rollout, written from the environment matrix -----------------------------------------------------


#: What a stage's job is called. Prefixed so it cannot collide with a product's own job name in the same
#: file, and suffixed with the environment so a failed run says where it stopped without being opened.
ROLLOUT_JOB = "deploy-{environment}"


#: si#1469: the two inputs of a rollout with a stage by hand, and what `environment` says when a person chose none and
#: when the release starts the rollout. No environment can be called that: a name has no space.
ROLLOUT_ENVIRONMENT_INPUT, ROLLOUT_VERSION_INPUT = "environment", "version"
ROLLOUT_AUTOMATIC = "every stage with deploys"
ROLLOUT_VERSION_ENV = "ROLLOUT_VERSION"

ROLLOUT_VERSION_NAME = "The version is a release version"
#: si#1495: what `deploys: latest` is in a run: on a release's tag that release, else what the registry says is newest.
ROLLOUT_LATEST = "${{ startsWith(github.ref, 'refs/tags/v') && github.ref_name || 'latest' }}"
ROLLOUT_LATEST_NOTE = """si#1495: on the tag of a release `latest` is that release, not what the registry holds as the newest at
this moment. An image that is not there makes the stage red. On a branch it is the newest published version."""
ROLLOUT_VERSION_NOTE = """si#1469: what was typed reaches the shell through `env:` alone (si#488), and nothing below reads it
before it is known to be a version."""

ROLLOUT_VALUES_NAME = "Check the values the deployment needs"
ROLLOUT_VALUES_NOTE = ("si#1469: the names come from the manifest: the environment's `required:`, its carrier's and its "
                       "repository's. One that is not set would arrive as an empty text, so every missing one is named here, "
                       "before anything is deployed, and one it may run without is a notice. The expression `X != ''` hands this step true or false, never the "
                       "value. Checked here, for {stages}: {names}.")

ROLLOUT_LOGIN_NAME = "Log in to ghcr.io with the run's token for the image this stage deploys"
#: Not the registry step's own id: `_with_the_start_image` may put that one into the same job.
ROLLOUT_LOGIN_ID = "rollout_login"
ROLLOUT_LOGIN_NOTE = """si#1469: `deploy up` asks ghcr.io whether it has the version, and without a login ghcr.io answers for a
private image as for one that is not there. The login is the run's own token (`packages: read`), it lives under
RUNNER_TEMP for this job's later steps, and the runner removes it with the job."""

#: The id of the step that asks whether anything runs; its output `runs` is `true` or `false`.
ROLLOUT_RUNS_ID = "deployed"
ROLLOUT_RUNS_NAME = "Whether anything runs there yet"
ROLLOUT_RUNS_NOTE = ("si#1469: {commands} must succeed before this stage deploys. At the very first rollout nothing runs "
                     "there yet and it is skipped, which takes an answer: a question that failed is red and stops the "
                     "stage.")
#: The command the step asks with, and what it prints where nothing runs.
ROLLOUT_RUNS_COMMAND = "deploy:version"
ROLLOUT_RUNS_SCRIPT = r"""said="$(@LINE@)" || { rc=$?; printf '%s\n' "$said"; exit "$rc"; }
printf '%s\n' "$said"
running="$(printf '%s\n' "$said" | tail -n 1)"
if [ -z "$running" ]; then
  echo "::error::whether anything runs in @ENVIRONMENT@ got no answer, so nothing is deployed"
  exit 1
fi
if [ "$running" = none ]; then
  echo "::notice::nothing runs in @ENVIRONMENT@ yet, so this first rollout skips @COMMANDS@"
  echo "- **@ENVIRONMENT@**: first rollout, nothing ran there, so @COMMANDS@ was skipped" >> "$GITHUB_STEP_SUMMARY"
  echo "runs=false" >> "$GITHUB_OUTPUT"
else
  echo "runs=true" >> "$GITHUB_OUTPUT"
fi
"""


def _environments_of(data: "Mapping[str, object]") -> "Mapping[str, environments_mod.Environment]":
    return environments_mod.parse_data(data, environments_mod.declared_backends(data)).environments


def stages_by_hand(workflow: "Workflow", data: "Mapping[str, object]") -> tuple[str, ...]:
    """si#1469: the environments of `workflow`'s stages that declare no `deploys:`, so a person starts each with a
    version. One the matrix does not have is `_rollout`'s to refuse."""
    if not workflow.flow:
        return ()
    matrix = _environments_of(data)
    return tuple(stage.to for stage in workflow.flow if stage.to in matrix and not matrix[stage.to].deploys)


def _rollout(workflow: "Workflow", registry: "Mapping[str, object] | None", manifest: Manifest) -> "tuple[Job, ...]":
    """One job per stage: the ones whose environment declares its version chained, each other one alone and by hand.

    THE TWO HALVES MEET HERE and nowhere else. `flow:` said the order and which stage a person releases;
    the matrix said, per environment, what that environment receives. Neither knows the other until this
    function, which is what keeps the version out of the flow and the order out of the matrix.

    A DECLARED VERSION IS A LITERAL. It comes from `deploys:` in the manifest, so the run line the kernel
    writes is `deploy up --version 1.4.0` with a value nobody outside the repository chose. The version a person
    types for a stage by hand (si#1469) reaches the command through `env:` alone (si#488), and a step before it
    checks that it is a version.

    `needs:` chains the stages rather than the kernel ordering jobs in the file, because GitHub runs jobs
    in parallel unless told otherwise - a rollout whose order lived only in the emitted order would reach
    production and staging at the same time and look correct in the file. A stage by hand waits for none: in its run the
    others are skipped, and a job that needs a skipped one is skipped too.
    """
    if not workflow.flow:
        # No stages, so nothing to write - and nothing is read either. The early return is the point:
        # this function reaches for the product context when it is not handed a matrix, and a workflow
        # with no rollout must not pay for that. Without it every `render` of an ordinary workflow
        # demanded a registered ProductContext, which is a coupling nobody asked for.
        return ()

    data = registry if registry is not None else context.current().manifest_data()
    matrix = _environments_of(data)
    for stage in workflow.flow:
        if stage.to not in matrix:
            raise ValueError(
                f"workflow '{workflow.key}': stage '{stage.to}' names no declared environment - "
                + (environments_mod.one_of_its_sites(stage.to, data)
                   or f"the matrix has: {', '.join(sorted(matrix)) or '(none)'}"))
    by_hand = stages_by_hand(workflow, data)
    needs = {stage.to: _stage_needs(f"workflow '{workflow.key}', stage '{stage.to}'", stage, data, manifest)
             for stage in workflow.flow}
    # What the release starts is checked as a whole in its first job. A stage with an `approval:` is not: its values may
    # stand in GitHub's `environment:`, which that stage's job alone can read.
    together = [stage.to for stage in workflow.flow if stage.to not in by_hand and not stage.approval]
    jobs: list[Job] = []
    previous = ""
    for stage in workflow.flow:
        name = ROLLOUT_JOB.format(environment=stage.to)
        extras: dict[str, object] = {}
        if stage.to in by_hand:
            extras["if"] = f"${{{{ inputs.{ROLLOUT_ENVIRONMENT_INPUT} == '{stage.to}' }}}}"
        else:
            if previous:
                extras["needs"] = previous
            if by_hand:
                extras["if"] = "${{ " + " && ".join(
                    f"inputs.{ROLLOUT_ENVIRONMENT_INPUT} != '{other}'" for other in by_hand) + " }}"
            previous = name
        if stage.approval:
            # GitHub's own environment, which is where an account configures required reviewers, wait
            # timers and the secrets this stage may see. The kernel names it and stops.
            extras["environment"] = stage.to
        scopes = _stage_scopes(workflow.extras.get("permissions"), needs[stage.to])
        if scopes:
            extras["permissions"] = scopes
        checked = together if stage.to in together[:1] else [] if stage.to in together else [stage.to]
        jobs.append(Job(
            name=name,
            runs_on=workflow.rollout_runs_on,
            deploys=True,
            note=_rollout_note(stage, matrix[stage.to]),
            steps=(*((_version_step(),) if stage.to in by_hand else ()),
                   *_values_step({to: needs[to].required for to in checked}, {to: needs[to].spare for to in checked}),
                   *_stage_steps(workflow, stage, matrix[stage.to].deploys, needs[stage.to])),
            extras=extras))
    return tuple(jobs)


def _version_step() -> Step:
    """si#1469: the typed version held against the one rule of what a release version is, the `v` optional as in an
    image's tag (`deploy._newest`). What was typed is not printed: a line of it could read as a command to the runner."""
    from simplon.tasks import release

    pattern = "^v?" + release.VERSION.pattern.removeprefix("v") + "$"
    return Step(note=ROLLOUT_VERSION_NOTE, verbatim={
        "name": ROLLOUT_VERSION_NAME, "shell": "bash",
        "env": {ROLLOUT_VERSION_ENV: f"${{{{ inputs.{ROLLOUT_VERSION_INPUT} }}}}"},
        "run": f'if [[ ! "${ROLLOUT_VERSION_ENV}" =~ {pattern} ]]; then\n'
               f'  echo "::error::this stage deploys the version typed at the start, and what was typed is none: write a '
               f'published version, such as 1.4.0 or v1.4.0"\n'
               f"  exit 1\n"
               f"fi\n"})


def _values_step(required: "Mapping[str, Mapping[str, str]]", spare: "Mapping[str, Mapping[str, str]]") -> tuple[Step, ...]:
    """si#1469: the step that names every value the stages in `required` need and the repository does not have, in the
    shape of the release's (si#836); none where they read none. One of `spare` is a notice: the runner's own environment
    no longer supplies it, so a stack that had it from there would lose it without a word."""
    from simplon.kernel import secrets

    roles = {name: role for names in required.values() for name, role in names.items()}
    optional = {name: role for names in spare.values() for name, role in names.items() if name not in roles}
    if not roles and not optional:
        return ()
    kept = {role: [name for name, held in roles.items() if held == role] for role in (secrets.SECRET, secrets.PLAIN)}
    without = ['without=""', *(f'[ "$SET_{name}" = true ] || without="$without {name}"' for name in optional),
               '[ -z "$without" ] || echo "::notice::not set under Settings, Secrets and variables, Actions, so the deployment '
               'runs without:$without"']
    script = [*(without if optional else ()),
              'secrets=""', 'variables=""',
              *(f'[ "$SET_{name}" = true ] || secrets="$secrets {name}"' for name in kept[secrets.SECRET]),
              *(f'[ "$SET_{name}" = true ] || variables="$variables {name}"' for name in kept[secrets.PLAIN]),
              'if [ -n "$secrets$variables" ]; then',
              '  echo "::error::not set for this repository, so nothing is deployed. Under Settings, Secrets and variables, '
              'Actions, set${secrets:+ the secrets:$secrets}${secrets:+${variables:+ and}}${variables:+ the '
              'variables:$variables}"',
              "  exit 1",
              "fi",
              f'echo "set: {" ".join(roles)}"']
    asked = {**roles, **optional}
    note = ROLLOUT_VALUES_NOTE.format(stages=", ".join(required), names=", ".join(asked))
    return (Step(note=textwrap.fill(note, 104, break_on_hyphens=False), verbatim={
        "name": ROLLOUT_VALUES_NAME, "shell": "bash",
        "env": {f"SET_{name}": f"${{{{ {_kept_in(role)}.{name} != '' }}}}" for name, role in asked.items()},
        "run": "\n".join(script) + "\n"}),)


def _kept_in(role: str) -> str:
    from simplon.kernel import secrets
    return "secrets" if role == secrets.SECRET else "vars"


class _StageNeeds(NamedTuple):
    """si#1469: what one stage's commands read, derived from the manifest: per command the names of the stage's own
    environment, each with its role, and the scopes of the run's token."""

    #: The product's command that says whether anything runs there; "" for a stage that depends on nothing.
    asks: str
    #: Per command of the stage, in its order: the name of a value -> its role.
    roles: "Mapping[str, Mapping[str, str]]"
    #: The commands handed the run's own token (`token: github`).
    tokened: frozenset[str]
    #: Every value the stage cannot do without.
    required: "Mapping[str, str]"
    #: Every other value it reads.
    spare: "Mapping[str, str]"
    #: What the job's token must be able to do.
    scopes: tuple[Mapping[str, str], ...]
    logs_in: bool


def _stage_needs(where: str, stage: Stage, data: "Mapping[str, object]", manifest: Manifest) -> _StageNeeds:
    from simplon.kernel import secrets
    from simplon.manifest import deployment
    from simplon.tasks import cipipeline, deploy  # cipipeline builds on this module

    asks = _asks_what_runs(where, stage, data, manifest) if stage.depends_on else ""
    commands = (*((asks,) if asks else ()), *stage.depends_on, "deploy up")
    leaves = {command: _leaves(manifest, Step(command=command), where) for command in commands}
    logs_in = isinstance(data.get("deploy"), Mapping) and cipipeline.on_registry_host(
        deployment.source_of(dict(data), "the manifest").reference)
    spare = deploy.may_be_unset(data, stage.to)
    roles: dict[str, dict[str, str]] = {}
    required: dict[str, str] = {}
    for command in commands:
        roles[command] = {}
        for words, leaf in leaves[command]:
            passed = dict.fromkeys(cipipeline.passed_secrets(leaf, words, where), secrets.SECRET)
            for name, role in {**deploy.variable_roles(data, leaf.command, stage.to), **passed}.items():
                if name.upper().startswith("GITHUB_"):
                    raise ValueError(
                        f"{where}: '{words}' reads {name}, and GitHub refuses a secret or a variable whose name begins with "
                        f"GITHUB_, so nothing could be set. Give the `credential_from:` or `url_from:` it comes from another "
                        f"prefix")
                roles[command][name] = secrets.SECRET if roles[command].get(name) == secrets.SECRET else role
                if name in passed or name not in spare:
                    required[name] = roles[command][name]
    return _StageNeeds(
        asks=asks, roles=roles, required=required, logs_in=logs_in,
        spare={name: role for names in roles.values() for name, role in names.items() if name not in required},
        tokened=frozenset(command for command in commands if any(leaf.token == "github" for _, leaf in leaves[command])),
        scopes=(*(cipipeline.scopes_of(leaf) for command in commands for _, leaf in leaves[command]),
                *(({"packages": "read"},) if logs_in else ())))


def _asks_what_runs(where: str, stage: Stage, data: "Mapping[str, object]", manifest: Manifest) -> str:
    """The product's command that says whether anything runs in the stage's environment, or a refusal: skipping
    what must come first is right only where somebody can say that nothing runs."""
    from simplon.adapters import portainer

    backend = _environments_of(data)[stage.to].backend
    if backend != portainer.BACKEND:
        raise ValueError(
            f"{where}: declares `depends_on:`, and simplon cannot ask backend '{backend}' whether anything runs in "
            f"'{stage.to}' yet, so it could not tell the first rollout from a later one. That works for an environment "
            f"with `backend: {portainer.BACKEND}`")
    placed = _placed(manifest, work.class_ref(ROLLOUT_RUNS_COMMAND))
    if not placed:
        raise ValueError(
            f"{where}: declares `depends_on:`, and no command of this product says whether anything runs in '{stage.to}' "
            f"yet. Add one under `cd: deploy: tasks:`: `version: {{ {yamlwords.RUNS}: \"{ROLLOUT_RUNS_COMMAND}\" }}`")
    return placed


def _stage_steps(workflow: "Workflow", stage: Stage, deploys: str, needs: _StageNeeds) -> tuple[Step, ...]:
    """The login, whether anything runs, what must come first, and the deployment."""
    from simplon.tasks import cipipeline

    def env(command: str) -> dict[str, object]:
        token = {"GITHUB_TOKEN": "${{ secrets.GITHUB_TOKEN }}"} if command in needs.tokened else {}
        return {**workflow.rollout_env, context.ENVIRONMENT_ENV: stage.to, **token,
                **{name: f"${{{{ {_kept_in(role)}.{name} }}}}" for name, role in needs.roles[command].items()}}

    out: list[Step] = []
    if needs.logs_in:
        login = cipipeline._registry_login_step(())
        out.append(login._replace(note=ROLLOUT_LOGIN_NOTE, verbatim={
            **(login.verbatim or {}), "name": ROLLOUT_LOGIN_NAME, "id": ROLLOUT_LOGIN_ID}))
    if stage.depends_on:
        said = ", ".join(stage.depends_on)
        out.append(Step(
            command=needs.asks, params={"or_none": "true"},
            note=textwrap.fill(ROLLOUT_RUNS_NOTE.format(commands=said), 104, break_on_hyphens=False),
            script=ROLLOUT_RUNS_SCRIPT.replace("@ENVIRONMENT@", stage.to).replace("@COMMANDS@", said),
            modifiers={"name": ROLLOUT_RUNS_NAME, "id": ROLLOUT_RUNS_ID, "shell": "bash", "env": env(needs.asks)}))
        out += [Step(command=command, modifiers={
            "if": f"${{{{ steps.{ROLLOUT_RUNS_ID}.outputs.runs == 'true' }}}}", "env": env(command)})
            for command in stage.depends_on]
    asked = (f"${{{{ inputs.{ROLLOUT_VERSION_INPUT} }}}}" if not deploys else
             ROLLOUT_LATEST if deploys == deployment.LATEST else "")
    out.append(Step(command="deploy up", params={"version": EnvValue(ROLLOUT_VERSION_ENV) if asked else deploys},
                    note=ROLLOUT_LATEST_NOTE if asked == ROLLOUT_LATEST else "",
                    modifiers={"env": {**env("deploy up"), **({ROLLOUT_VERSION_ENV: asked} if asked else {})}}))
    return tuple(out)


def _stage_scopes(declared: object, needs: _StageNeeds) -> dict[str, str]:
    """The job's `permissions:`: the workflow's own, raised to what its commands and the login read. {} where they need
    nothing beside it, or where the workflow says `read-all` or `write-all`."""
    from simplon.tasks import releasepipeline

    if not any(needs.scopes) or not isinstance(declared, (Mapping, type(None))):
        return {}
    base = ({str(scope): str(access) for scope, access in declared.items()} if declared is not None
            else _WORKFLOW_DEFAULT_PERMISSIONS)
    return releasepipeline._raised(base, *needs.scopes)


#: si#490: the two scripts the release job runs before the plan (`releasepipeline` places them). The cut deletes a
#: local copy first, because `fetch-depth: 0` fetches every tag: on a re-run after the tag push a plain
#: `git tag` fails (rc 128, measured) and the run never reaches `release:tag`, which compares origin's tag
#: with HEAD and either resumes or names the move. The stamp is firn's: the build reads the version off
#: `git describe`, so a describe that is not the version is a build stamped with something else.
#: A fetched tag at ANOTHER commit is refused here, before anything publishes and on a dry run too (final
#: review of si#490): deleting it would let the image be pushed under a version that is already taken,
#: and `release:tag` would refuse the move only after that push.
RELEASE_CUT = ('there="$(git rev-parse -q --verify "refs/tags/$RELEASE_VERSION^{commit}" || true)"\n'
               'if [ -n "$there" ] && [ "$there" != "$(git rev-parse HEAD)" ]; then\n'
               '  echo "::error::$RELEASE_VERSION already exists at $there, not at this commit; choose the next version"\n'
               '  exit 1\n'
               'fi\n'
               'git tag -d "$RELEASE_VERSION" >/dev/null 2>&1 || true\n'
               'git tag "$RELEASE_VERSION"\n')
RELEASE_STAMP = ('described="$(git describe --tags --always --dirty)"\n'
                 '[ "$described" = "$RELEASE_VERSION" ] || {\n'
                 '  echo "::error::the build would be stamped $described, not $RELEASE_VERSION"\n'
                 '  exit 1\n'
                 '}\n')
#: si#491 (final review, Important 2): what a job after the release runs on a REAL run instead of the cut. The tag
#: must be the one the release job pushed, fetched by the checkout; a tag deleted from origin after a failed
#: publish, then "Re-run failed jobs", would otherwise be re-created locally and go out as a version origin does not
#: carry. Copied verbatim from simplon's hand-written jobs into the derived `docs` job (si#862).
RELEASE_ON_ORIGIN = ('tagged="$(git rev-parse -q --verify "refs/tags/$RELEASE_VERSION^{commit}" || true)"\n'
                     'if [ "$tagged" != "$(git rev-parse HEAD)" ]; then\n'
                     '  echo "::error::$RELEASE_VERSION is not on origin at this commit (it names ${tagged:-nothing}); '
                     'the release job pushes it, so rerun the whole run rather than this job alone"\n'
                     '  exit 1\n'
                     'fi\n')


def secret_prefix(repository: str) -> str:
    """The prefix of the two secrets a `token: app` leaf's token is minted with: the repository's NAME,
    every character a secret name cannot carry (outside `[A-Za-z0-9]`) written as `_`, upper-cased.
    `marcozwyssig/homebrew-public` gives `HOMEBREW_PUBLIC`, so the secrets are `HOMEBREW_PUBLIC_CLIENT_ID` and
    `HOMEBREW_PUBLIC_APP_KEY`; `owner/owner.github.io` gives `OWNER_GITHUB_IO`. An owner-wide token (si#1026)
    passes the bare owner, `marcozwyssig`, which gives `MARCOZWYSSIG` (its suffixes are its own, `_app_secrets`)."""
    return re.sub(r"[^A-Za-z0-9]", "_", repository.rpartition("/")[2]).upper()


def _app_target(leaf: Task) -> "tuple[str, str] | None":
    """What a `token: app` leaf's token is minted for, as (owner, repository name).

    si#534: one repository, when the leaf binds `repository: <owner>/<repo>`. si#1026: every repository the
    App is installed on for an owner, name "", when it binds `owner: <owner>` and no `repository` - the
    action's own form, `owner:` with no `repositories:`. None when it binds neither in that shape."""
    if "repository" in leaf.with_:
        # Decided on the key, not its value: a written-but-empty `repository:` is refused, never owner-wide.
        repository = leaf.with_["repository"]
        owner, _, name = repository.partition("/") if isinstance(repository, str) else ("", "", "")
        return (owner, name) if owner and name and "/" not in name else None
    account = leaf.with_.get("owner")
    return (account, "") if isinstance(account, str) and account and "/" not in account else None


def _app_prefix(owner: str, name: str) -> str:
    return secret_prefix(f"{owner}/{name}" if name else owner)


#: si#1026: the owner-wide form's two secret suffixes. A per-repository name ends in `_CLIENT_ID` or `_APP_KEY`
#: whatever its prefix, and these end in neither, so no repository name can produce an owner-wide secret's name:
#: one pair can never be made to serve a read-only owner App and a writing repository App.
OWNER_SECRET_SUFFIXES = ("OWNER_CLIENT", "OWNER_PEM")
REPOSITORY_SECRET_SUFFIXES = ("CLIENT_ID", "APP_KEY")


def _app_secrets(owner: str, name: str) -> tuple[str, str]:
    """The (client id, private key) secret names a `token: app` leaf's token is minted from."""
    prefix = _app_prefix(owner, name)
    client, key = REPOSITORY_SECRET_SUFFIXES if name else OWNER_SECRET_SUFFIXES
    return f"{prefix}_{client}", f"{prefix}_{key}"


#: si#1026: a GitHub login, as GitHub's sign-up states the rule: alphanumerics or single hyphens, not at either
#: end, at most 39 characters.
_LOGIN = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9]|-(?=[A-Za-z0-9])){0,38}")


APP_SECRETS_CHECK_NAME = "Check the secrets every `token: app` step needs"

APP_SECRETS_NOTE = """si#574: {needs} mints a GitHub App token from these secrets. A dry run skips that step, so
without this check it is green with a secret missing, and the real run stops at the token step - after the
steps before it have published what cannot be taken back (v0.37.0: tag and PyPI, then no formula). The
expression `secrets.X != ''` hands this step true or false, never the value; it runs on a dry run too."""

APP_SECRETS_UNCHECKED = """si#574: not checked before the cut - the secrets of {needs}: each runs in a job that names
an `environment:`, whose secrets only that job can read, so a check in this job would be red with them set."""


def _app_secrets_check(jobs: "Sequence[Job]", expanded: "Mapping[str, Sequence[Step]]", manifest: Manifest,
                       where: str) -> "tuple[Step | None, str]":
    """si#574: the release job's step that is red when a secret a `token: app` leaf of this workflow needs is
    not set, and the note naming the leaves it cannot check. (None, "") when the workflow mints no App token.

    Every job's leaves count, not only the derived job's: simplon's own tap is a product job beside it. A
    leaf in a job with an `environment:` is left out and said, never checked against secrets it cannot see.
    A leaf `_app_token` refuses (`_app_target` is None) is skipped here; rendering that step raises with the
    reason. An owner-wide leaf (si#1026) is checked like a per-repository one, under its owner's prefix."""
    prefixes: dict[tuple[str, str], list[str]] = {}
    unchecked: list[str] = []
    for job in jobs:
        for at, step in enumerate(expanded[job.name]):
            for words, leaf in _leaves(manifest, step, f"{where}, job '{job.name}', step {at + 1}"):
                target = _app_target(leaf) if leaf.token == "app" else None
                if target is None:
                    continue
                if job.extras.get("environment") is not None:
                    unchecked.append(f"'{words}' (job '{job.name}')")
                    continue
                prefixes.setdefault(_app_secrets(*target), []).append(f"'{words}'")
    note = APP_SECRETS_UNCHECKED.format(needs=", ".join(unchecked)) if unchecked else ""
    if not prefixes:
        return None, note
    names = [secret for pair in prefixes for secret in pair]
    script = ['missing=""',
              *(f'[ "$SET_{name}" = true ] || missing="$missing {name}"' for name in names),
              'if [ -n "$missing" ]; then',
              '  echo "::error::not set in this repository\'s Actions secrets:$missing - a \\`token: app\\` step '
              'mints its GitHub App token from them (si#574); store them before releasing"',
              "  exit 1",
              "fi",
              f'echo "set: {" ".join(names)}"']
    needs = ", ".join(words for words_of in prefixes.values() for words in words_of)
    return Step(verbatim={"name": APP_SECRETS_CHECK_NAME,
                          "env": {f"SET_{name}": f"${{{{ secrets.{name} != '' }}}}" for name in names},
                          "run": "\n".join(script) + "\n"},
                note=APP_SECRETS_NOTE.format(needs=needs)), note


APP_TOKEN_NOTE ="""{version}: si#534 - '{words}' declares `token: app`, so this step mints a GitHub App
token for {repository} and nothing else, with contents: write, from the secrets {client}
and {key}. The leaf below reads it as ${env} from its own `env:`; no `run:` line
carries the token or a secret."""

#: si#1026: the owner-wide form. Read-only: a token over every repository of the owner that could write is the
#: widest token the kernel would mint, and its one consumer, the workflow census, only reads.
APP_OWNER_TOKEN_NOTE ="""{version}: si#1026 - '{words}' declares `token: app` and binds `owner`, so this step mints
a GitHub App token for every repository of {owner} the App is installed on, with contents: read,
from the secrets {client} and {key}. The leaf below reads it as ${env} from
its own `env:`; no `run:` line carries the token or a secret."""

#: Said only when the leaf step HAS an `if:` to copy.
APP_TOKEN_IF_NOTE = """This step carries the leaf's `if:`, so a run that skips the leaf mints nothing and needs
neither secret."""


def _app_token(step: Step, leaves: "Sequence[tuple[str, Task]]", index: int,
               where: str) -> "tuple[Step, Step] | None":
    """si#534: the token step a `token: app` leaf needs, and the leaf's step with the token in its `env:`.

    None when no leaf of the step declares `token: app`. The token step stands directly before the leaf's
    and carries its `if:`; its `id` is `app-token-<index>`, the step's position in the job, so two such
    steps in one job never share one.
    """
    apps = [(words, leaf) for words, leaf in leaves if leaf.token == "app"]
    if not apps:
        return None
    words, leaf = apps[0]
    if len(leaves) > 1:
        # One `run:` line would carry the token to every leaf of the aggregate, not to the one that asked.
        raise ValueError(
            f"{where}: '{step.command}' runs {len(leaves)} leaves and '{words}' declares `token: app`, so one "
            f"`run:` line would hand its token to all of them - run '{words}' as its own step")
    target = _app_target(leaf)
    if target is None:
        raise ValueError(
            f"{where}: '{words}' declares `token: app` and binds `repository` as {leaf.with_.get('repository')!r} "
            f"and `owner` as {leaf.with_.get('owner')!r}, so there is no one repository and no owner to mint its "
            f"token for - bind `with: {{ repository: <owner>/<repo> }}` for that one repository, or "
            f"`with: {{ owner: <owner> }}` and no `repository` for every repository the App is installed on")
    owner, name = target
    minted_for = f"{owner}/{name}" if name else owner
    if not name and not _LOGIN.fullmatch(owner):
        raise ValueError(
            f"{where}: '{words}' binds `owner` as {owner!r}, which is no GitHub login (alphanumerics or single "
            f"hyphens, not at either end, at most 39 characters), so the App token step would ask for an "
            f"installation that cannot exist - bind the owner's login")
    env = step.modifiers.get("env")
    if env is not None and not isinstance(env, Mapping):
        raise ValueError(
            f"{where}: '{words}' declares `token: app`, and the step's `env:` is {env!r}, not a mapping, so the "
            f"kernel cannot add {APP_TOKEN_ENV} to it - `env:` must be a mapping of name -> value on this step")
    if isinstance(env, Mapping) and APP_TOKEN_ENV in env:
        raise ValueError(
            f"{where}: '{words}' declares `token: app`, and the step sets {APP_TOKEN_ENV} in its own `env:` too, "
            f"so which value wins would be hidden - take {APP_TOKEN_ENV} out of the step's `env:`")
    prefix = _app_prefix(owner, name)
    client, key = _app_secrets(owner, name)
    if prefix[:1].isdigit() or prefix.startswith("GITHUB_"):
        # GitHub refuses a secret name that starts with a digit or with GITHUB_; mapping cannot cure either.
        bound = "repository" if name else "owner"
        raise ValueError(
            f"{where}: '{words}' binds `{bound}: {minted_for}`, whose secrets would be named {client} "
            f"and {key}, and GitHub refuses a secret name that starts with a digit or with GITHUB_ - "
            f"the secret prefix is the {'repository' if name else 'owner'}'s name, so mint for one whose name "
            f"does not")
    ident = f"app-token-{index}"
    body: dict[str, object] = {"id": ident}
    if "if" in step.modifiers:
        body["if"] = step.modifiers["if"]
    body["uses"] = APP_TOKEN_ACTION
    keys = {"client-id": f"${{{{ secrets.{client} }}}}", "private-key": f"${{{{ secrets.{key} }}}}", "owner": owner}
    # si#1026: no `repositories:` is the action's owner-wide form (measured in its lib/main.js at the pin:
    # "Input 'repositories' is not set. Creating token for all repositories owned by <owner>").
    body["with"] = ({**keys, "repositories": name, "permission-contents": "write"} if name else
                    {**keys, "permission-contents": "read"})
    note = (APP_TOKEN_NOTE.format(version=APP_TOKEN_VERSION, words=words, repository=minted_for,
                                  env=APP_TOKEN_ENV, client=client, key=key) if name else
            APP_OWNER_TOKEN_NOTE.format(version=APP_TOKEN_VERSION, words=words, owner=owner,
                                        env=APP_TOKEN_ENV, client=client, key=key))
    token = Step(verbatim=body, note=f"{note}\n{APP_TOKEN_IF_NOTE}" if "if" in body else note)
    leaf_env = {**(env if isinstance(env, Mapping) else {}),
                APP_TOKEN_ENV: f"${{{{ steps.{ident}.outputs.token }}}}"}
    return token, step._replace(modifiers={**step.modifiers, "env": leaf_env})


#: si#509: what the release job's archive is called as a run artifact; ci.yml's own archive uses the same.
RELEASE_ARCHIVE = "allure-report"
#: The command whose leaf renders it.
REPORT_COMMAND = "test:report"

RELEASE_ARCHIVE_NOTE = """si#509 (si#248): the test results of THIS run, the one that gated the release, archived
whether it went green or red. Kernel-owned: every derived release job ends with these steps."""


def _release_archive(manifest: Manifest, reports: "str | None" = None) -> "tuple[tuple[Step, ...], str]":
    """si#509: the release job's own test archive - the product's `test:report` leaf, then the upload - and
    the job note that says why there is none.

    `if: always()` on both, for ci.yml's reason: a job stops at its first red step, and an archive that
    exists only for the green runs is missing from every run somebody needs it for. The upload says
    `if-no-files-found: error`, so "no archive" is never green. A product that places no `test:report`
    leaf has nothing to render one with, and its job says so instead of uploading nothing.

    `reports` is the manifest's `suites: reports:` directory. A caller that has the manifest's data passes
    it, as it passes `artifacts`; the registered ProductContext is read only when nobody did, and only
    when there is a report leaf to archive - so rendering stays independent of whichever context the
    process last registered.
    """
    leaves = [(group, name, spec) for group, members in manifest.tasks.items()
              for name, spec in members.items() if isinstance(spec, Task) and spec.command == REPORT_COMMAND]
    if not leaves:
        return (), textwrap.fill(
            f"si#509: no command instantiates `{REPORT_COMMAND}`, so this job archives no test results. Place it "
            f"(`report: {{ {yamlwords.RUNS}: \"{REPORT_COMMAND}\" }}` under `test`) and the job archives them.", width=95)
    if reports is None:
        reports = report_dir(context.current().manifest_data())
    group, name, leaf = leaves[0]
    return (Step(command=f"{group.replace('.', ' ')} {name}", note=RELEASE_ARCHIVE_NOTE,
                 modifiers={"if": "always()", **({"continue-on-error": True} if leaf.advisory else {})}),
            *report_upload(reports, required=not leaf.advisory)), ""


#: si#1279: the step that uploads one test phase's results, where a job runs several.
PHASE_UPLOAD_NAME = "Publish the results of {words}"
PHASE_LOST_NAME = "Say that the results of {words} were not published early"
PHASE_LOST_SCRIPT = r"""echo "::warning title=The results of $WORDS were not published early::The upload right after $WORDS failed; the step above says why. The run goes on, and the verdict of $WORDS is its own step's."
echo "The early upload of the results of \`$WORDS\` failed; the run went on." >> "$GITHUB_STEP_SUMMARY"
"""


#: How long a report is kept that no caller says anything else about.
REPORT_DAYS = 90
#: si#1402: the step after an upload that no job of the run reads. The upload is tolerated, so this one decides: a failed
#: upload is a warning, and a report that was never written is red. `$NEEDED` is the pattern one file has to match, empty
#: where a missing file is no failure of the upload.
UPLOAD_LOST_SCRIPT = r"""if [ -n "$NEEDED" ] && ! compgen -G "$NEEDED" > /dev/null; then
  echo "::error title=There is no $ARCHIVE::Nothing was there to upload: no file matches $NEEDED. The step that writes it says why."
  echo "There is no \`$ARCHIVE\`: no file matches \`$NEEDED\`." >> "$GITHUB_STEP_SUMMARY"
  exit 1
fi
echo "::warning title=$ARCHIVE was not uploaded::The upload failed; the step above says why. No job reads this file, so the run goes on, and the verdict of the tests is their own steps'."
echo "\`$ARCHIVE\` is missing: its upload failed, and the log of that step says why. The verdict of the tests is not affected." >> "$GITHUB_STEP_SUMMARY"
"""


def _upload_for_people(ident: str, lost: str, name: str, path: str, missing: str, needed: str = "",
                       days: int = REPORT_DAYS) -> tuple[Step, Step]:
    """si#1402 (the maintainer, 2026-12-27): the upload of files only a person downloads, and the step that says when it
    failed. Storage that is full is no verdict about the product, so it turns no green run red."""
    upload = {"uses": UPLOAD_ACTION, "id": ident, "if": "always()", "continue-on-error": True,
              "with": {"name": name, "path": path, "if-no-files-found": missing, "retention-days": days}}
    said = {"name": lost, "if": f"${{{{ always() && steps.{ident}.outcome == 'failure' }}}}",
            "shell": "bash", "env": {"ARCHIVE": name, "NEEDED": needed}, "run": UPLOAD_LOST_SCRIPT}
    return Step(verbatim=upload), Step(verbatim=said)


def report_upload(reports: str, name: str = RELEASE_ARCHIVE, *, required: bool = True,
                  days: int = REPORT_DAYS) -> tuple[Step, Step]:
    """The upload of the rendered test report under `reports` (si#509), shared by the release job and the
    derived CI (si#858): `if: always()`, and a run that rendered no report is red, so "no archive" is never green.
    `name` differs only where several jobs of one run upload a report (si#860, ci-scheduled.yml). The report is Allure's
    file; the page with the levels beside it (si#450) is there without a renderer too, so it does not stand for it.
    Not `required`: the report is one nobody asked for, and a run without it is a warning."""
    of = reports.rstrip("/")
    return _upload_for_people("upload_report", REPORT_LOST_NAME, name, f"{of}/*.html", "error",
                              needed=f"{of}/allure-*.html" if required else "", days=days)


def evidence_upload(name: str, paths: "Sequence[str]") -> tuple[Step, Step]:
    """si#1114: the second upload of a derived gate's file, after `report_upload`: the other files the run's
    declarations say it left (the junit, the failure list, the logs), one path per line, as `<name>-evidence`.
    Its own step, so the HTML stays required on its own (review of #1179): one upload over both would go green on a
    run that rendered no report as long as a junit was there. A file of these that is missing is a warning here, not
    a red: `test:failures` already says NO VERDICT for a missing junit."""
    return _upload_for_people("upload_evidence", EVIDENCE_LOST_NAME, f"{name}-evidence", "\n".join(paths) + "\n", "warn")


def phase_upload(words: str, name: str, paths: "Sequence[str]", phase: str, ident: str) -> tuple[Step, Step]:
    """si#1279: the upload of one test phase's results (`words`), for the place right after its step `phase`, and the
    step that says a failed upload; `ident` is the upload's own step id.

    The results are safe before the next phase starts. A job that meets its time limit usually still runs its
    `always()` steps, but where the runner does not end the running step GitHub ends the job five minutes later with
    no later step started (netctl's run 50452574349; both staged for si#1279). A phase whose step was skipped has no
    results, so nothing is uploaded under its name. One that ran and left no file is a warning of this step, which
    names the phase and the paths, and never a red: the phase's own step carries its verdict.

    A failed upload is a warning, like the ones at the end (si#1402). Red it would skip every
    later step that waits for `success()`, a Deploy and what waits for it."""
    upload = {"name": PHASE_UPLOAD_NAME.format(words=words), "id": ident, "uses": UPLOAD_ACTION,
              "if": f"${{{{ always() && steps.{phase}.outcome != 'skipped' }}}}", "continue-on-error": True,
              "with": {"name": name, "path": "\n".join(paths) + "\n", "if-no-files-found": "warn",
                       "retention-days": 90}}
    # `always()`: without it the condition waits for `success()`, and a red phase would hide its own lost upload.
    said = {"name": PHASE_LOST_NAME.format(words=words), "if": f"${{{{ always() && steps.{ident}.outcome == 'failure' }}}}",
            "shell": "bash", "env": {"WORDS": words}, "run": PHASE_LOST_SCRIPT}
    return Step(verbatim=upload), Step(verbatim=said)


#: si#1324: how long one collection of the logs between two test phases may take, unless the command says so itself
#: (`ci: timeout_minutes:`). netctl's takes 2 to 4 s; one that hangs would hold up the next phase.
LOGS_TIMEOUT_MINUTES = 5
LOGS_UPLOAD_NAME = "Publish the logs up to the end of {words}"
LOGS_LOST_NAME = "Say that the logs of {words} are not complete"
LOGS_LOST_SCRIPT = r"""echo "::warning title=The logs of $WORDS are not complete::Collecting: $COLLECTED, uploading: $UPLOADED. The step above that failed says why; after a failed collection, what was uploaded may be from an earlier phase. The run goes on, and the verdict of $WORDS is its own step's."
echo "The logs of \`$WORDS\` are not complete (collecting: $COLLECTED, uploading: $UPLOADED); the run went on." >> "$GITHUB_STEP_SUMMARY"
"""


def phase_logs(words: str, name: str, logs: str, phase: str, collect: Step, gathered: str,
               ident: str) -> tuple[Step, Step, Step]:
    """si#1324: the logs of one test phase, after its results are safe (`phase_upload`): the product's own command
    that writes them (`collect`: its command, parameters and environment, as the job runs it at its end), their
    upload, and the step that says either failed. `gathered` is the command's step id, `ident`
    the upload's.

    After the results and not with them, because the command asks docker, and one that hangs would cost the results
    too. A phase that was skipped has no logs of its own. A failed collection is uploaded all the same: a part of the
    logs of a lab that is breaking down is worth more than none, and the last step says that it is a part."""
    ran = f"always() && steps.{phase}.outcome != 'skipped'"
    collected = collect._replace(modifiers={"id": gathered, "if": f"${{{{ {ran} }}}}", "continue-on-error": True,
                                            "timeout-minutes": LOGS_TIMEOUT_MINUTES, **collect.modifiers})
    upload = {"name": LOGS_UPLOAD_NAME.format(words=words), "id": ident, "uses": UPLOAD_ACTION,
              "if": f"${{{{ {ran} }}}}", "continue-on-error": True,
              "with": {"name": name, "path": f"{logs.rstrip('/')}/\n", "if-no-files-found": "warn",
                       "retention-days": 90}}
    said = {"name": LOGS_LOST_NAME.format(words=words),
            "if": f"${{{{ always() && (steps.{gathered}.outcome == 'failure' || steps.{ident}.outcome == 'failure') }}}}",
            "shell": "bash", "env": {"WORDS": words, "COLLECTED": f"${{{{ steps.{gathered}.outcome }}}}",
                                     "UPLOADED": f"${{{{ steps.{ident}.outcome }}}}"}, "run": LOGS_LOST_SCRIPT}
    return collected, Step(verbatim=upload), Step(verbatim=said)


def report_dir(data: Mapping[str, object]) -> str:
    """The reports directory of a manifest's raw data (`suites: reports:`, or the one a product without `suites:` has) - what
    `render`'s `reports=` takes."""
    from simplon.tasks import runreport  # lazy: the archive is the only reason a workflow needs the test kernel
    return runreport.reports_of(data)


def _rollout_note(stage: "Stage", env: object) -> str:
    """What the generated job says about itself, because a reader of the file has neither half."""
    receives = getattr(env, "deploys", "")
    head = (f"GENERATED STAGE. This job deploys `{receives}` to '{stage.to}'. The order comes from the "
            f"workflow's `flow:`; the version comes from that environment's `deploys:` in the matrix - "
            f"two declarations, because a staging instance and a production one want different things "
            f"however the rollout is triggered.") if receives else (
            f"GENERATED STAGE, BY HAND (si#1469). '{stage.to}' declares no `deploys:`, so a person starts this job with "
            f"a version, on its own: Actions, this workflow, Run workflow. The release never starts it.")
    if stage.approval:
        head = (f"{head} It carries GitHub's `environment: {stage.to}`, so required reviewers, wait "
                f"timers and the secrets this stage may see are account settings rather than manifest "
                f"lines.")
    return textwrap.fill(head, width=95)


# --- deriving a job's steps from the command tree -----------------------------------------------------------


DERIVE_KEY = "derive"


def _derived_groups(spec: Mapping[str, object], where: str) -> tuple[str, ...]:
    """`derive: [build, test]` on a step - the groups whose leaves that step stands in for, in order.

    A string is accepted for one group, the way `runs-on:` accepts one label, because `derive: test` is
    what somebody writes first and refusing it would teach nothing.
    """
    value = spec.get(DERIVE_KEY)
    if value is None:
        return ()
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, Sequence) or not value:
        raise ValueError(
            f"{where}: `{DERIVE_KEY}:` names the command GROUPS whose leaves this step stands in "
            f"for - `derive: test` or `derive: [build, test]`. Got {type(value).__name__}")
    out = []
    for item in value:
        if not isinstance(item, str) or not item.strip():
            raise ValueError(f"{where}: `{DERIVE_KEY}:` takes group NAMES, and {item!r} is not one")
        out.append(item.strip())
    return tuple(out)


class Derived(NamedTuple):
    """A derived job's steps and the prose that says what was left out of them.

    Two values rather than one because they land in different places: the steps are the job's body, and
    the sentence about what was skipped belongs in the job's COMMENT, above them. A note carried on a
    step with no body would be a step that renders to nothing, which is the shape this module refuses
    everywhere else.
    """

    steps: tuple[Step, ...]
    note: str


def derive(manifest: Manifest, groups: Sequence[str], *, where: str) -> Derived:
    """Every leaf of each named group that may run with nobody watching, in the manifest's own order.

    THE POINT OF si#267. A product that declares `derive: [build, test]` has said where its pipeline
    comes from and nothing else; the shape follows its command tree, so a renamed command moves with it
    and a new one joins without anybody remembering to add a step.

    Three decisions are visible here, and each was measured rather than chosen:

    LEAVES, NOT AGGREGATES. An aggregate plans other commands, and a GitHub job stops at its first red
    step - so emitting `test all` would collapse four verdicts into one and lose the ORDER its members
    were written in. This repository's own manifest had already written that reason down before this
    function existed, in the note above its CI job: the prose gate goes last because a verdict over
    prose must not hide one over code.

    `unattended` DECIDES, and the third state is refused rather than guessed. An undeclared leaf is a
    command nobody has ruled on: reading it as false drops a gate from the pipeline and the pipeline is
    then green for the wrong reason, and reading it as true puts `test simplon-acceptance` on a runner, where it
    refuses for want of a terminal and teaches whoever sees the red cross that a red CI means nothing.

    A SKIPPED LEAF IS NAMED IN THE FILE, not silently absent. `test simplon-acceptance` is missing from a derived
    pipeline for a reason, and the reason belongs where a reader of the workflow will be standing when
    they wonder about it - which is the generated file, not this docstring.
    """
    tree = manifest.tasks
    steps: list[Step] = []
    notes: list[str] = []
    for group in groups:
        members = tree.get(group)
        if members is None:
            raise ValueError(
                f"{where}: `{DERIVE_KEY}:` names group '{group}', which this manifest does not declare. "
                f"It has: {', '.join(sorted(tree)) or '(none)'}")
        skipped: list[str] = []
        for name, spec in members.items():
            if not isinstance(spec, Task):
                # An aggregate, whose members are leaves of this same group and are emitted in their own
                # right. Nothing is missing from the file, so nothing needs saying about it.
                continue
            require_unattended(spec, f"{group} {name}", where)
            if not spec.unattended:
                skipped.append(name)
                continue
            if spec.command == REPORT_COMMAND and spec.advisory:
                # si#450: the kernel's own, which a workflow the kernel derives whole ends with. In a job the product writes,
                # the step and its upload are the product's (with-what/test-levels.md): here it would stand among the tests.
                continue
            steps.append(Step(command=f"{group} {name}"))
        notes.append(_derived_note(group, skipped))
    if not steps:
        raise ValueError(
            f"{where}: deriving from {', '.join(groups)} produced no step at all. Either those groups "
            f"carry no leaf a machine may run, or the wrong groups were named - and a job with no steps "
            f"is a green tick over nothing, which is worse than the error you are reading")
    return Derived(steps=tuple(steps), note="\n".join(notes))


def require_unattended(spec: Task, command: str, where: str) -> None:
    """Refuse a leaf that has not ruled on `unattended:`; `derive` and the derived CI (si#858) share the wording.

    One function so there is one message and one census entry: a leaf nobody has ruled on is the same defect
    in whichever derivation meets it.
    """
    if spec.unattended is None:
        raise ValueError(
            f"{where}: task '{command}' does not say whether it can run with nobody "
            f"watching, so this job cannot know whether to run it. Declare `unattended:` on it, "
            f"or on the command it instantiates - a command in the platform catalogue declares it "
            f"once for every product that imports the coordinate")


def _derived_note(group: str, skipped: Sequence[str]) -> str:
    """What the file says about one derived group - including, and especially, what it left out.

    A reader standing in the generated workflow wondering why `test simplon-acceptance` is not there is not going to
    find the answer in the kernel's source. It goes in the file.
    """
    head = (f"Derived from the `{group}` group of this product's command tree, in the order the manifest "
            f"declares it. Every leaf that may run with nobody watching is here; an aggregate is not, "
            f"because its members are.")
    if not skipped:
        return head
    one = len(skipped) == 1
    return (f"{head} Left out: {', '.join(f'`{group} {n}`' for n in skipped)} - "
            f"{'it declares' if one else 'they declare'} `unattended: false` and "
            f"{'needs' if one else 'need'} a person. Run here, "
            f"{'it' if one else 'they'} would not hang; "
            f"{'it' if one else 'they'} would go red for a reason that is not about this product's "
            f"code, and a red cross that means nothing is the expensive kind.")


# --- resolving a command step against the manifest ---------------------------------------------------------


def resolve_command(manifest: Manifest, command: str, *, where: str) -> tuple[str, str]:
    """`test all` -> ('test', 'all'); `support tasks generate` -> ('support.tasks', 'generate').

    THE JOIN si#40 is about. A workflow may only run a command the manifest declares, so the last token
    is the command name and everything before it is the group PATH - the same dotted path the taxonomy
    uses. A name the tree does not carry is refused here, with the group's real members listed, rather
    than becoming a `run:` line that fails on a runner three minutes into a job.
    """
    tokens = command.split()
    if len(tokens) < 2:
        raise ValueError(f"{where}: `command: {command}` must name a group and a command "
                         f"(`test all`, `support tasks generate`)")
    group, name = ".".join(tokens[:-1]), tokens[-1]
    members = manifest.tasks.get(group)
    if members is None:
        raise ValueError(f"{where}: `command: {command}` names group '{group}', which this manifest "
                         f"does not declare - it has: {', '.join(sorted(manifest.tasks))}")
    if name not in members:
        raise ValueError(f"{where}: `command: {command}` names no command in group '{group}' "
                         f"- it holds: {', '.join(sorted(members))}")
    return group, name


def launcher(product: str) -> str:
    """How a workflow invokes the product, and it is the SAME string a developer types in a checkout.

    That sameness is a rule this repository already enforces from the other side (si#8:
    `tests/test_type_gate.py` refuses a workflow step that reaches for `mypy`, `pytest` or `pip`
    directly). Deriving the launcher here rather than letting a workflow spell out a `run:` line is what
    makes a generated workflow unable to grow a second route to a verdict.

    DERIVED, not spelled here (si#58). The same string is now needed in two more places - the usage line
    Click prints and the command word a generated shell completion registers on - so the spelling moved
    to `simplon.manifest.context.launcher` and this stays the name a workflow author looks for.
    """
    return context.launcher(product)


#: si#860: what a platform cell checks before anything runs, and since si#686 a job on a runner kind that is a cell.
ARCH_CHECK_SCRIPT = """arch="$(uname -m)"
if [ "$arch" != "$EXPECTED_ARCH" ]; then
  echo "::error::cell $CELL runs on $arch and names $EXPECTED_ARCH"
  exit 1
fi
echo "cell $CELL runs on $arch"
"""
HOST_ARCH_CHECK_NAME = "Check the machine is the platform its runner kind names"
HOST_ARCH_CHECK_NOTE = """si#686: this job's runner kind is the platform cell {cell}, a GitHub-hosted machine with no
docker: the launcher runs the kernel in a venv on the host. A label GitHub re-pointed at another architecture
would build and smoke-test the wrong machine green, so `uname -m` is checked against the cell first.{windows}"""
HOST_WINDOWS_NOTE = """ On Windows
the launcher is `{entry}` in `cmd`, and every kernel script states `shell: bash` (Git Bash)."""


def host_cell(runner: "runners.Runner | None") -> "workflowschema.Platform | None":
    """si#686: the platform cell a job's runner kind is, None for a kind whose jobs run the launcher in bash on Linux."""
    return workflowschema.PLATFORMS[runner.platform] if runner is not None and runner.platform else None


#: si#1265: the leaf parameter that names the `kind: file` archives a host job fetches (`hostnative.build`,
#: `hostnative.gradle_test`), and where the kernel's download cache lives on a runner (`fetchfile.cache_dir`:
#: `$RUNNER_TOOL_CACHE/simplon/dist`, keyed `<sha256>/<file name>`).
TOOLCHAINS_PARAM = "toolchains"
DIST_CACHE_PATH = "${{{{ runner.tool_cache }}}}/simplon/dist/{sha256}"
DIST_CACHE_KEY = "simplon-dist-{sha256}-{source}"
DIST_CACHE_RESTORE_NOTE = """si#1265: `{names}` is fetched in this job by url and pinned sha256, and a GitHub-hosted
machine starts with an empty download cache, so every run downloaded it again and one stalled transfer turned the
cell red (firn run 50295149501). The kernel's download cache directory for that sha256 is
restored from the run's cache first, keyed by the sha256 and a short hash of the url, the file name and the mirrors - what a cache
entry must match to be used, so a key that hits is an entry the kernel takes. An entry is
taken only when it holds exactly the expected files (si#1389); otherwise a warning says so and the file is downloaded.
A hit is still no verdict: `build:fetch`'s body copies
the file out and checks its sha256 on the copy before anything uses it, and a cold cache still downloads. A
source that gives no answer is asked again up to three times (si#1444); a download that fails is red with the url, how often
it was asked and the time it took."""
DIST_CACHE_SAVE_NOTE = """si#1265: the download cache directory saved under its key when the restore above
missed, whatever the job's verdict: `build:fetch` writes an entry there only after the sha256 matched, so a
download a later step failed after is still kept. Nothing to save (the fetch failed, or never ran) saves nothing. What
no run would take again is not saved either, and a warning says so. Neither is the job's verdict."""


def toolchain_files(manifest: Manifest, steps: "Sequence[Step]", where: str) -> tuple[str, ...]:
    """si#1265: the `kind: file` names the leaves of `steps` fetch through `toolchains:` in their `with:`, in order and
    once each. A value passed at run time (`params:`) is not known here and caches nothing."""
    names: dict[str, None] = {}
    for at, step in enumerate(steps):
        for _, spec in _leaves(manifest, step, f"{where}, step {at + 1}"):
            value = spec.with_.get(TOOLCHAINS_PARAM)
            if isinstance(value, (list, tuple)):
                names.update((str(name), None) for name in value)
    return tuple(names)


def dist_cache_steps(names: "Sequence[str]",
                     artifacts: "Mapping[str, artifactsection.Declared]") -> tuple[list[Step], list[Step]]:
    """si#1265: for each toolchain file a host job fetches, an actions/cache restore of the kernel's download cache
    directory for its pinned sha256 (before the leaves; `cachehandoff.restore_download`) and a save of it (after them). A name that is no `kind: file`
    entry with a sha256 gets neither: `build:compile` refuses it when it runs, so no cache stands in for a verdict."""
    restores: list[Step] = []
    saves: list[Step] = []
    pinned: dict[tuple[str, str], list[str]] = {}
    files: dict[tuple[str, str], str] = {}
    for name in names:
        entry = artifacts.get(name)
        if entry is not None and entry.kind == "file" and entry.sha256:
            # The url as declared: a `{version}` read at run time cannot move the bytes without moving the sha256.
            # si#1299: the mirrors too, or an entry one delivered would be restored, and refused, after it was renamed.
            file = entry.path.rsplit("/", 1)[-1]
            source = hashlib.sha256("\n".join((entry.url, file, *entry.mirrors))
                                    .encode()).hexdigest()[:12]
            pinned.setdefault((entry.sha256, source), []).append(name)
            files[entry.sha256, source] = file
    for (sha256, source), named in pinned.items():
        step_id = f"dist_{sha256[:12]}_{source}"
        cache = {"path": DIST_CACHE_PATH.format(sha256=sha256), "key": DIST_CACHE_KEY.format(sha256=sha256, source=source)}
        said = ", ".join(named)
        made, savable, when = cachehandoff.restore_download(
            said, step_id, cache, sha256=sha256, file=files[sha256, source],
            note=DIST_CACHE_RESTORE_NOTE.format(names=said), save_note=DIST_CACHE_SAVE_NOTE)
        restores += _steps_of(made)
        saves += _steps_of([savable])
        saves.append(Step(verbatim={"name": f"Save the download cache for {said}",
                                    "if": when, "uses": CACHE_SAVE_ACTION, "with": cache}))
    return restores, saves


def on_host(job: "Job", product: str) -> "Job":
    """si#686: `job` as a job on a runner kind that is a platform cell (`runners.Runner.platform`): the arch check
    first, no reap (no docker to ask), and on Windows the launcher `<product>.cmd` with `cmd` as the job's shell -
    the shape a si#860 platform cell has, for one machine rather than a matrix row. A job on any other kind is
    returned as it is."""
    cell = host_cell(job.runner)
    if cell is None:
        return job
    assert job.runner is not None
    entry = f"{product}.cmd"
    check = Step(note=HOST_ARCH_CHECK_NOTE.format(
        cell=job.runner.platform, windows=HOST_WINDOWS_NOTE.format(entry=entry) if cell.windows else ""),
        verbatim={"name": HOST_ARCH_CHECK_NAME, "shell": "bash",
                  "env": {"EXPECTED_ARCH": cell.arch, "CELL": job.runner.platform}, "run": ARCH_CHECK_SCRIPT})
    extras = dict(job.extras)
    if cell.windows:
        extras["defaults"] = {"run": {"shell": cell.shell}}
    return replace(job, steps=(check, *job.steps), reap=False, extras=extras, entry=entry if cell.windows else "")


# --- rendering -----------------------------------------------------------------------------------------------


def render(workflow: Workflow, *, manifest: Manifest, product: str, source: str,
           environments: "Mapping[str, object] | None" = None,
           artifacts: "Mapping[str, artifactsection.Declared] | None" = None, reports: "str | None" = None) -> str:
    """One workflow's text. Deterministic: same manifest, same bytes.

    Written as TEXT rather than dumped as a document, for the reason the module docstring measures: a
    dumped `on:` comes back as the quoted string `'on'`, because YAML 1.1 reads the bare word as a
    boolean. Only the product's own verbatim sub-trees go through the dumper, where that question does
    not arise.
    """
    if not workflow.generated:
        raise ValueError(f"workflow '{workflow.key}' is an Exception the kernel does not generate "
                         f"({workflow.exception}); there is nothing to render")

    lines: list[str] = [f"# {line}".rstrip()
                        for line in (text.format(source=source, product=product) for text in _HEADER)]
    lines.append("")
    lines += _comment(workflow.note, "", manifest)
    lines.append(f"name: {_scalar(workflow.name)}")
    lines.append("on:")
    lines += _dumped(workflow.on, "  ")
    # The product's own workflow-level keys, between the trigger and the jobs - where GitHub's own
    # documentation puts `permissions:`, `env:`, `defaults:` and `concurrency:`, and in the order the
    # manifest declared them.
    for key, value in workflow.extras.items():
        lines += _key_and_value(key, value, "")
    lines.append("")
    lines.append("jobs:")
    jobs = (*_rollout(workflow, environments, manifest), *workflow.jobs)
    expanded = {job.name: _expanded(job, manifest, f"workflow '{workflow.key}', job '{job.name}'") for job in jobs}
    handed: dict[str, Handed] = {}
    if workflow.start_image:
        takers = [job for job in jobs if job.checkout and not job.calls and without_linux_containers(job)
                  and _starts_the_launcher(job, expanded[job.name], [
                      leaf for at, step in enumerate(expanded[job.name]) for _, leaf in _leaves(
                          manifest, step, f"workflow '{workflow.key}', job '{job.name}', step {at + 1}")],
                      manifest, product, workflow.sources)]
        made, handed = _model_jobs(jobs, takers, workflow)
        jobs = (*jobs, *made)
        expanded |= {job.name: list(job.steps) for job in made}
    if workflow.release:
        # si#1286: a release per platform has no job `release`; its first job decides what runs, so it asks this too.
        checked = RELEASE_JOB if RELEASE_JOB in expanded else jobs[0].name
        check, unchecked = _app_secrets_check(jobs, expanded, manifest, f"workflow '{workflow.key}'")
        if check is not None:
            expanded[checked].insert(0, check)
        if unchecked:
            jobs = tuple(replace(job, note="\n\n".join(p for p in (job.note, unchecked) if p))
                         if job.name == checked else job for job in jobs)
    runs = [handoff.Run(job.name,
                        tuple(_leaves(manifest, step, f"workflow '{workflow.key}', job '{job.name}', step {at + 1}")
                              for at, step in enumerate(expanded[job.name])),
                        matrix="strategy" in job.extras, needs=_declared_needs(job.extras), condition=str(job.extras.get("if") or ""),
                        takes=job.takes_cells, part=job.part)
            for job in jobs]
    binds = any(spec.produces or spec.consumes for run in runs for leaves in run.steps for _, spec in leaves)
    # si#1265: the toolchain files each job on a platform cell fetches, whose download cache it restores and saves.
    toolchained = {job.name: toolchain_files(manifest, expanded[job.name], f"workflow '{workflow.key}', job '{job.name}'")
                   if host_cell(job.runner) is not None and not job.calls else () for job in jobs}
    if (binds or any(toolchained.values())) and artifacts is None:
        # Read only when a job binds a port, for `_rollout`'s reason: an ordinary workflow must not need a
        # registered ProductContext to render.
        artifacts = artifactsection.declared(context.current().manifest_data())
    handoffs = handoff.plan(workflow.key, runs, artifacts or {})
    conditions = _crossing_conditions(runs, expanded)
    feeding = _feeding(jobs, expanded, handoffs, manifest, workflow)
    feeding |= {source.job for source in handed.values()}
    makers = _makers(handoffs)
    cleanup = cachehandoff.cleanup_step(workflow.key)
    estate = _CiEstate(environments)
    for job in jobs:
        lines += _render_job(job, expanded=expanded[job.name], crossing=handoffs[job.name],
                             artifacts=artifacts or {}, manifest=manifest, product=product, workflow=workflow.key,
                             workflow_env=_names(workflow.extras.get("env")), workflow_extras=workflow.extras,
                             declared_sources=workflow.sources, estate=estate,
                             pull_request=pull_request_starts(workflow.on), toolchains=toolchained[job.name],
                             conditions=conditions, start_image=workflow.start_image,
                             rehearsing=rehearses(workflow.on), feeds=job.name in feeding, cached=workflow.cached,
                             makers=makers, handed=handed.get(job.name))
    if workflow.cached and _saves(jobs, handoffs):
        lines += _render_job(_cleanup_job(jobs, workflow.key, _advisory(jobs, handoffs, handed)), expanded=(Step(verbatim=cleanup.body),),
                             crossing=handoff.Handoff((), {}, {}, {}), artifacts={}, manifest=manifest,
                             product=product, workflow=workflow.key, workflow_extras=workflow.extras, conditions={})
    text = _scripts_once("\n".join(lines).rstrip("\n") + "\n")

    _ids_fit(validate(text, where=f"workflow '{workflow.key}'"), f"workflow '{workflow.key}'")
    _within_the_limit(text, f"workflow '{workflow.key}'")
    return text


#: "Each workflow file in the .github/workflows directory must be 500 KB or smaller to trigger a run" (GitHub's limits page,
#: read 2026-12-27). Read as the smaller of the two meanings of KB; a file of 684,562 bytes was refused that day.
MAX_BYTES = 500_000


def _within_the_limit(text: str, where: str) -> None:
    size = len(text.encode())
    if size > MAX_BYTES:
        raise ValueError(f"{where} is {size:,} bytes, and GitHub starts no job of a workflow file over {MAX_BYTES:,} bytes "
                         f"(500 KB). Take commands out of it: a command with a `ci: {{ cadence: ... }}` gets a workflow file "
                         f"of its own, and jobs declared under `workflows:` can be split over two entries. Each file "
                         f"that crosses between two jobs adds steps on both sides, so fewer of those help too")


#: The longest id GitHub takes: it refused a file with a step id of 100 characters and took it with 99 (si#1411).
MAX_ID = 99


def _ids_fit(document: Mapping, where: str) -> None:
    for name, job in document["jobs"].items():
        steps = [step.get("id") or "" for step in job.get("steps") or []]
        if long := next((each for each in (str(name), *steps) if len(each) > MAX_ID), ""):
            raise ValueError(f"{where}: the id '{long}' in job '{name}' has {len(long)} characters, and GitHub starts no "
                             f"job of a workflow file with an id over {MAX_ID}. It is made of the names of a job, a "
                             f"command or an artifact: give the longest of them a shorter one")


#: Stands before the name `_dumped_step` gives a script, until `_scripts_once` has read it. YAML writes this character only
#: escaped, so no text of a product can hold it, whatever a script of its own writes.
_NAMED = "\0"
_ANCHORED = re.compile(rf"^( +)run: {_NAMED}([\w-]+) \|\n((?:\1 +.*\n|\n)+)", re.M)


def _scripts_once(text: str) -> str:
    """`text` with each script `_dumped_step` gave a name written where it first stands, under an anchor, and named after
    that. A step whose script only begins like that one keeps its own text."""
    count = Counter(found[2] for found in _ANCHORED.finditer(text))
    written: dict[str, str] = {}

    def once(found: "re.Match[str]") -> str:
        indent, name, body = found.groups()
        if count[name] > 1 and name not in written:
            written[name] = body.rstrip()
            return f"{indent}run: &{name} |\n{body}"
        if written.get(name) != body.rstrip():
            return f"{indent}run: |\n{body}"
        # The blank line the renderer puts between two jobs belongs to the file, not to the script.
        return f"{indent}run: *{name}\n" + "\n" * (len(body) - len(body.rstrip("\n")) - 1)
    return _ANCHORED.sub(once, text)


#: What the generated file says about the two steps nobody wrote in the manifest. Emitted as a comment
#: above them for `CHECKOUT_NOTE`'s reason: a reader who finds a step the manifest does not mention must
#: not have to find this kernel to learn why it is there.
DISK_NOTE = """si#327, and it is a fact about the MACHINE rather than about this product. A {kind} runner is
the same machine on the next job, so what a build leaves behind - images, stopped containers, build cache -
accumulates until something fails a long way from the cause. This account's own CI lost a day to it: every
gate green, then `build image` dying on `E: You don't have enough free space in /var/cache/apt/archives/`,
and on a second run a step with no log at all and a runner gone offline.

So the disks are measured BEFORE the product's own steps, and given back after them whatever they decided.
The preflight refuses the job when docker's disk, the temporary directory or the workspace is under
{min_free}% free - one second instead of eight minutes, and a message that names the disk. The cleanup takes
what nobody touched for a day: build cache, images without a name, known names in the temporary directory. It
carries `continue-on-error` deliberately: handing space back is not a verdict about this product's code and
must not be able to fail a run that passed."""

#: What the file says INSTEAD where a command is missing: the kernel places both (si#1437), so only a product that
#: put a body of its own under the name gets here. Not a refusal, and not a silent omission either.
DISK_UNPLACED = """si#327: a {kind} runner's disk fills up, and this job would be given a preflight and a
cleanup step - except that this product runs a body of its own under the name the kernel places one of them at.
The kernel will not write a step calling a command that does something else.

To get both steps, place what is missing under a name of its own beside the override and regenerate:

    {coordinates}

Until then a build on this machine can die of a full disk with nothing in the log about a disk."""


#: What the file says above the docker probe (si#623), for `DISK_NOTE`'s reason.
DOCKER_NOTE = """si#623: can the kernel start a container from where it uses docker - inside the kernel
container through the mounted socket, or on the host? Measured on ghr-8 on 2026-11-11: after a runner
update every docker call the kernel made was refused with `permission denied ... /var/run/docker.sock`
while the disk preflight stayed green, and the run went thirty steps before it stopped. So this runs a
pinned container first, and a refusal names the uid and groups, the socket's uid, gid and mode, the
`--group-add` gids and the way out."""

#: What the file says INSTEAD where a product put a body of its own under the name - `DISK_UNPLACED`'s reason.
DOCKER_UNPLACED = """si#623: this job on a {kind} runner would start with a probe that runs a container - except
that this product runs a body of its own under the name the kernel places it at. To get it, place it under a name
of its own beside the override and regenerate:

    <name>: {{ {runs}: "{coordinate}" }}"""

#: What the file says where nothing in the manifest says the job uses docker (si#1437, `needs_docker`).
DOCKER_UNUSED = """si#1437: no command of this job names an image, so it does not start with the docker probe: it
would install docker, or turn a job red that needs none."""


def needs_docker(manifest: Manifest, specs: Iterable[object]) -> bool:
    """Whether a job that runs `specs` starts with the docker probe: where the product placed the probe itself, or one
    of them runs Python in an image (si#848), names an image it runs in (`with: image:`), makes or takes, or a toolchain the
    kernel has an image for (`toolchain:`, si#345; `build:compile` with one of `hostnative.CONTAINED`, si#1285). What a
    product's own body does cannot be seen here, so a product whose bodies start containers without saying so places the
    probe itself."""
    return manifest.asks_for_the_probe or any(
        isinstance(spec, Task) and (testlevels.in_an_image(spec) or spec.with_.get("image", testlevels.HOST) != testlevels.HOST
                                    or "toolchain" in spec.with_
                                    or spec.command == hostnative.BUILD and spec.with_.get("tool") in hostnative.CONTAINED
                                    or any(port.accepts == "image" for port in spec.ports))
        for spec in specs)


def _docker_step(job: Job, manifest: Manifest, specs: Iterable[object] | None = None) -> "tuple[Step | None, str]":
    """`(the probe, the note for the file)` for one job that runs `specs`: on the machines the disk steps go to, and on
    no other, and only where `needs_docker` says so. None leaves that question to the caller."""
    runner = job.runner
    if runner is None or not runner.disk_persists:
        return None, ""
    placed = _placed(manifest, runners.DOCKER_PREFLIGHT[1])
    if not placed:
        return None, DOCKER_UNPLACED.format(kind=runner.kind, runs=yamlwords.RUNS, coordinate=runners.DOCKER_PREFLIGHT[0])
    if specs is not None and not needs_docker(manifest, specs):
        return None, DOCKER_UNUSED
    return Step(command=placed, note=DOCKER_NOTE), ""


#: si#873: the coordinate `support sources` instantiates; found by impl, as `_placed` says.
SOURCES_COMMAND = "support:sources"

SOURCES_NOTE = """si#873: the product declares `sources:`, so the job checks those submodules out at their pins
right after the checkout, before anything else runs. A token reaches git through this step's env only."""

SOURCES_UNPLACED = f"""si#873: this product declares `sources:`, and places no command that instantiates
`support:sources` (the kernel places it as `support sources`, so another body overrides that name here), so
this job checks none of those submodules out and a step reading one finds it empty. To get it, place the
coordinate under a name of its own beside the override and regenerate:

    checkout-sources: {{ {yamlwords.RUNS}: "support:sources" }}"""


def _sources_step(manifest: Manifest, declared: "Sequence[sources.Source]") -> "tuple[Step | None, str]":
    """`(the sources step, the note for the file)`: a step only where the product declares `sources:` AND places
    `support:sources`; declared and unplaced is a sentence, never a guessed command line. The step's `env:`
    names each source's secret, so the token is in this step's environment and in no other step's."""
    if not declared:
        return None, ""
    placed = _placed(manifest, work.class_ref(SOURCES_COMMAND))
    if not placed:
        return None, SOURCES_UNPLACED
    env = {source.secret: f"${{{{ secrets.{source.secret} }}}}" for source in declared if source.secret}
    return Step(command=placed, modifiers={"env": env} if env else {}, note=SOURCES_NOTE), ""


def _placed(manifest: Manifest, impl: str) -> str:
    """The command path a product placed `impl` at (`support runner disk-preflight`), or "" if nowhere.

    BY IMPL AND NOT BY NAME. A product may place a catalogue coordinate under whatever command name suits
    its own taxonomy, so the name is the product's and the impl is the identity. Looking the name up would
    be the kernel assuming a spelling it has no right to.
    """
    for group, members in manifest.tasks.items():
        for name, spec in members.items():
            if isinstance(spec, Task) and work.body_identity(spec.impl) == work.body_identity(impl):
                return f"{group.replace('.', ' ')} {name}"
    return ""


def _disk_steps(job: Job, manifest: Manifest) -> "tuple[Step | None, Step | None, str]":
    """`(preflight, cleanup, the note for the file)` for one job - all empty when the kind has no disk."""
    runner = job.runner
    if runner is None or not runner.disk_persists:
        return None, None, ""
    pre, post = _placed(manifest, runners.PREFLIGHT[1]), _placed(manifest, runners.CLEANUP[1])
    if not pre or not post:
        missing = [coord for coord, impl in (runners.PREFLIGHT, runners.CLEANUP)
                   if not _placed(manifest, impl)]
        return None, None, DISK_UNPLACED.format(
            kind=runner.kind, coordinates="\n    ".join(f"<name>: {{ {yamlwords.RUNS}: \"{c}\" }}" for c in missing))
    note = DISK_NOTE.format(kind=runner.kind, min_free=disk.DEFAULT_MIN_FREE_PCT)
    return (Step(command=pre, note=note),
            # `always()` so a red job still gives its space back - the run that fails is often the run
            # that filled the machine - and `continue-on-error` so giving it back cannot change a verdict.
            Step(command=post, modifiers={"if": "always()", "continue-on-error": True}),
            "")


def _expanded(job: Job, manifest: Manifest, where: str) -> list[Step]:
    """The job's steps with every `derive:` placeholder replaced by the steps its groups imply.

    The derivation happens HERE and not at parse time, because it needs the manifest - the same seam a
    `command:` step is already resolved at. A derived step expands into the steps its groups imply and
    carries its own note into the first of them, so the file says where that block came from and what
    it left out, standing exactly where the product put it.
    """
    steps: list[Step] = []
    for index, step in enumerate(job.steps):
        if not step.derive:
            steps.append(step)
            continue
        result = derive(manifest, step.derive, where=f"{where}, step {index + 1}")
        head, rest = result.steps[0], result.steps[1:]
        note = "\n\n".join(part for part in (step.note.strip(), result.note) if part)
        steps.append(head._replace(note=note))
        steps.extend(rest)
    return steps


def _leaves(manifest: Manifest, step: Step, where: str) -> "tuple[tuple[str, Task], ...]":
    """The leaf commands a step runs, with their specs: itself for a leaf, its plan for an aggregate or a leaf that
    plans (si#1126), none for a verbatim step. An aggregate's plan names each leaf by its plan word - a bare name exactly one group owns
    (#519), or for a name several own, its group path (si#580) - and `path_by_name` resolves either."""
    if not step.command:
        return ()
    group, name = resolve_command(manifest, step.command, where=where)
    spec = manifest.tasks[group][name]
    if isinstance(spec, Task) and not spec.depends_on:
        return ((f"{group.replace('.', ' ')} {name}", spec),)
    # An aggregate, or a leaf that plans (si#1126): its plan, which ends in the leaf itself.
    out: list[tuple[str, Task]] = []
    for leaf in manifest.plan_for(name, group=group):
        owner, _, member_name = (manifest.path_by_name(leaf) or "").rpartition(".")
        member = manifest.tasks[owner][member_name]
        if isinstance(member, Task):
            out.append((f"{owner.replace('.', ' ')} {member_name}", member))
    return tuple(out)


def _declared_needs(extras: Mapping[str, object]) -> tuple[str, ...]:
    value = extras.get("needs")
    if value is None:
        return ()
    return (str(value),) if isinstance(value, str) else tuple(str(v) for v in value)  # type: ignore[attr-defined]


def _with_needs(extras: Mapping[str, object], added: Sequence[str]) -> Mapping[str, object]:
    """The job's own `needs:` first, in its order, then what the hand-off adds; a string while it is one."""
    if not added:
        return extras
    merged = [*_declared_needs(extras), *added]
    return {**extras, "needs": merged[0] if len(merged) == 1 else merged}


def _crossing_conditions(runs: "Sequence[handoff.Run]", expanded: Mapping[str, Sequence[Step]]) -> dict[str, str]:
    """si#1300: artifact -> the `if:` its hand-off gets, for each artifact whose every producing step runs under the
    same one of `DRY_RUN_IF` and `REAL_RUN_IF`. On the other kind of run nothing produced it, and an archive of nothing
    is a red job. An artifact with a producing step for either run, or under any other `if:`, is not here: its hand-off
    stays unconditional, because another job cannot evaluate an expression that names this job's steps."""
    found: dict[str, set[str]] = {}
    for run in runs:
        for step, leaves in zip(expanded[run.job], run.steps):
            for _, spec in leaves:
                for artifact in (a for names in spec.produces.values() for a in names):
                    found.setdefault(artifact, set()).add(str(step.modifiers.get("if") or ""))
    return {artifact: next(iter(conditions)) for artifact, conditions in found.items()
            if len(conditions) == 1 and conditions <= {DRY_RUN_IF, REAL_RUN_IF}}


def rehearses(on: object) -> bool:
    """Whether the workflow can be dispatched as a dry run: it declares the boolean input `dry_run`. Only a boolean,
    because the text `false` is true to GitHub."""
    dispatch = on.get("workflow_dispatch") if isinstance(on, Mapping) else None
    inputs = dispatch.get("inputs") if isinstance(dispatch, Mapping) else None
    declared = inputs.get("dry_run") if isinstance(inputs, Mapping) else None
    return isinstance(declared, Mapping) and declared.get("type") == "boolean"


def retention(rehearsing: bool) -> "int | str":
    """A hand-off's `retention-days`: the kernel's value, and in a workflow that rehearses less for a dry run (si#1382)."""
    if not rehearsing:
        return HANDOFF_RETENTION_DAYS
    return f"${{{{ inputs.dry_run && {REHEARSAL_RETENTION_DAYS} || {HANDOFF_RETENTION_DAYS} }}}}"


def _handoff_note(artifact: str, condition: str) -> str:
    return (HANDOFF_NOTE.format(artifact=artifact)
            + (HANDOFF_CONDITION_NOTE.format(condition=condition) if condition else ""))


#: si#1286: where a job that takes one artifact from several cells finds each cell's, as
#: `build/cells/<cell>/<the artifact's path:>`; from one cell it lies at its `path:`, as every hand-off does.
CELLS_DIRECTORY = results.CELLS_DIRECTORY

CELLS_SENT_NOTE = """

si#1286: only {cells} hand{s} it on, each under the artifact's name and its own."""

PARTS_NOTE = """

si#1321: several jobs make one part each, for their platforms. Each part crosses under the artifact's name and its
job's, and lands in {directory}/<job>/<the artifact's path>, where the kernel puts them together."""

CELLS_TAKEN_NOTE = """si#1286: one artifact from several cells would land on one path, so each cell's files go into a directory
of their own: {directory}/<cell>/<the artifact's path>."""


PARTS_TAKEN_NOTE = """si#1321: each other job's part goes into a directory of its own, {directory}/<job>/<the artifact's
path>, because a part this job makes itself lies at the artifact's path."""


def _of_cell(artifact: str, cell: str) -> str:
    """The name one cell's copy of `artifact` crosses under. `@` and not `-`, which an artifact's own name may end in."""
    return f"{artifact}@{cell}"


def _bare(condition: str) -> str:
    return condition.removeprefix("${{").removesuffix("}}").strip()


def _send(artifact: str, path: str, condition: str = "", cells: Sequence[str] = (), *,
          rehearsing: bool = False, part: str = "") -> tuple[Step, Step]:
    if cells:
        # si#1286: every cell runs these steps, and only the cells some job takes the file from upload it.
        chosen = f"contains(fromJSON('{json.dumps(list(cells))}'), matrix.cell)"
        inner = _bare(condition)
        pack, upload = _send(artifact, path, f"${{{{ {chosen}{f' && {inner}' if inner else ''} }}}}",
                             rehearsing=rehearsing)
        body = dict(upload.verbatim or {})
        body["with"] = {**cast("Mapping[str, object]", body["with"]), "name": _of_cell(artifact, "${{ matrix.cell }}")}
        return (pack._replace(note=_handoff_note(artifact, condition) + CELLS_SENT_NOTE.format(
            cells=", ".join(cells), s="s" if len(cells) == 1 else "")), Step(verbatim=body))
    archive = archive_name(artifact)
    when = {"if": condition} if condition else {}
    return (Step(verbatim={**when, "run": f'tar -cf "{archive}" {shlex.quote(path)}'},
                 note=_handoff_note(artifact, condition) + (PARTS_NOTE.format(directory=CELLS_DIRECTORY) if part else "")),
            Step(verbatim={**when, "uses": UPLOAD_ACTION,
                           "with": {"name": _of_cell(artifact, part) if part else artifact, "path": archive, "if-no-files-found": "error",
                                    "retention-days": retention(rehearsing), "overwrite": True}}))


def _receive_cells(artifact: str, path: str, condition: str, cells: Sequence[str], *, first: bool,
                   parts: bool = False) -> list[Step]:
    """si#1286: `_receive` once per cell in `cells`: into the checkout from one, each into a directory of its own below
    `CELLS_DIRECTORY` from several, which the step before them makes. si#1321: of `parts` one has its own directory too,
    because the receiving job may make a part itself, at the artifact's own path."""
    if len(cells) == 1 and not parts:
        return list(_receive(artifact, path, condition, first, cell=cells[0]))
    into = {cell: f"{CELLS_DIRECTORY}/{cell}" for cell in cells}
    when = {"if": condition} if condition else {}
    each = "part of" if parts else "cell's"
    made = Step(verbatim={"name": f"Make a directory for each {each} {artifact}", **when, "shell": "bash",
                          "run": f"mkdir -p {' '.join(into.values())}"},
                note=(PARTS_TAKEN_NOTE if parts else CELLS_TAKEN_NOTE).format(directory=CELLS_DIRECTORY))
    return [made, *(step for at, cell in enumerate(cells)
                    for step in _receive(artifact, path, condition, first and at == 0, cell=cell, into=into[cell]))]


def _receive(artifact: str, path: str, condition: str = "", first: bool = True, *, cell: str = "",
             into: str = "") -> tuple[Step, Step]:
    """The download of `artifact` and the step that takes its declared path into the checkout (si#1311), whose note
    stands above the `first` one of a job only. si#1286: `cell`'s copy of it, `into` a directory of the checkout."""
    named = _of_cell(artifact, cell) if cell else artifact
    received = RECEIVED.format(artifact=urllib.parse.quote(named, safe=""))
    when = {"if": condition} if condition else {}
    where = {"working-directory": into} if into else {}
    return (Step(verbatim={**when, "uses": DOWNLOAD_ACTION,
                           "with": {"name": named, "path": "${{ runner.temp }}/" + received}},
                 note=_handoff_note(artifact, condition)),
            Step(verbatim={"name": f"Take {named} into {into or 'the checkout'}", **when, "shell": "bash", **where,
                           "env": {UNPACK_FROM: received,
                                   UNPACK_ARCHIVE: PurePosixPath(archive_name(artifact)).name,
                                   UNPACK_PATH: PurePosixPath(path).as_posix()},
                           "run": UNPACK_SCRIPT + "\n"}, note=UNPACK_NOTE if first else ""))


def _steps_of(made: "Sequence[cachehandoff.Made]") -> list[Step]:
    return [Step(verbatim=each.body, note=each.note) for each in made]


def _send_cached(artifact: str, path: str, condition: str, cells: Sequence[str], workflow: str, *,
                 part: str = "") -> list[Step]:
    """si#1389: `_send` through the Actions cache."""
    note = cachehandoff.SEND_NOTE.format(artifact=artifact)
    if condition:
        note += HANDOFF_CONDITION_NOTE.format(condition=condition)
    if cells:
        chosen, inner = f"contains(fromJSON('{json.dumps(list(cells))}'), matrix.cell)", _bare(condition)
        condition = f"${{{{ {chosen}{f' && {inner}' if inner else ''} }}}}"
        note += CELLS_SENT_NOTE.format(cells=", ".join(cells), s="s" if len(cells) == 1 else "")
    if part:
        note += PARTS_NOTE.format(directory=CELLS_DIRECTORY)
    return _steps_of(cachehandoff.send(artifact, path, workflow=workflow, condition=condition,
                                       cell="${{ matrix.cell }}" if cells else part, note=note))


def _receive_cached(artifact: str, path: str, condition: str, cells: Sequence[str], job: str, *,
                    first: bool, into: str = "") -> list[Step]:
    """si#1389: `_receive` and `_receive_cells` through the Actions cache, from `job`; `into` as `_receive` takes it."""
    steps: list[Step] = []
    for cell in cells or ("",):
        note = cachehandoff.RECEIVE_NOTE.format(artifact=artifact, job=job)
        if condition:
            note += HANDOFF_CONDITION_NOTE.format(condition=condition)
        if len(cells) > 1 and not steps:
            note += "\n\n" + CELLS_TAKEN_NOTE.format(directory=CELLS_DIRECTORY)
        made = _steps_of(cachehandoff.receive(
            artifact, path, job=job, unpack=UNPACK_SCRIPT, condition=condition, cell=cell,
            into=f"{CELLS_DIRECTORY}/{cell}" if len(cells) > 1 else into, note=note))
        if first and not steps:
            made[-1] = made[-1]._replace(note=UNPACK_NOTE)
        steps += made
    return steps


def _makers(handoffs: "Mapping[str, handoff.Handoff]") -> dict[str, str]:
    """Artifact -> the one job that hands it on (`handoff.plan` guarantees one)."""
    return {artifact: job for job, crossing in handoffs.items()
            for names in crossing.uploads.values() for artifact in names}


def _saves(jobs: Sequence[Job], handoffs: "Mapping[str, handoff.Handoff]") -> bool:
    """Whether a job puts a hand-off into the Actions cache: one `handoff.plan` found, or a step written as one."""
    return any(crossing.uploads for crossing in handoffs.values()) or any(
        (step.verbatim or {}).get("uses") == cachehandoff.SAVE_ACTION
        and str(cast("Mapping[str, object]", (step.verbatim or {}).get("with") or {}).get("key", "")).startswith(
            cachehandoff.KEY_PREFIX) for job in jobs for step in job.steps)


def _advisory(jobs: Sequence[Job], handoffs: "Mapping[str, handoff.Handoff]", handed: Mapping[str, Handed]) -> set[str]:
    """si#1471: the jobs that only report: red is no verdict of theirs, no job waits for them, and they need no hand-off (one
    they read where it is there does not count). What they did keeps no hand-off for a re-run."""
    waited = {need for job in jobs for need in _declared_needs(job.extras)}
    return {job.name for job in jobs if job.extras.get("continue-on-error") is True and job.name not in waited
            and job.name not in handed and not handoffs[job.name].downloads}


def _cleanup_job(jobs: Sequence[Job], workflow: str, advisory: Collection[str] = ()) -> Job:
    """si#1389: the last job of a workflow whose hand-offs cross through the cache. On a GitHub-hosted Linux machine where
    a job of this workflow runs on one, so that the product's own is not kept for it; else where its first job runs."""
    if cachehandoff.CLEANUP_JOB in {job.name for job in jobs}:
        raise ValueError(f"workflow '{workflow}' has a job '{cachehandoff.CLEANUP_JOB}', the name of the job "
                         f"`handoffs: cache` adds to remove the run's hand-offs from the Actions cache - rename yours")
    machine = (_linux_job(jobs) or Job(name="", runs_on="ubuntu-latest", steps=())).runs_on
    return Job(name=cachehandoff.CLEANUP_JOB, runs_on=machine, steps=(), checkout=False, reap=False, prepared=True,
               note=cachehandoff.CLEANUP_NOTE,
               on_takeover=takeover.SKIPPED if any(job.on_takeover for job in jobs) else "",
               extras={"needs": [job.name for job in jobs], "if": cachehandoff.cleanup_if([job.name for job in jobs], advisory),
                       "continue-on-error": True,
                       "permissions": {"actions": "write"}, "timeout-minutes": CLEANUP_TIMEOUT_MINUTES})


#: An expression that reads the commit another job fixed (`releasepipeline.COMMIT_OUTPUT`).
_COMMIT_OF = re.compile(r"\bneeds\.([\w-]+)\.outputs\.commit\b")


def _feeding(jobs: Sequence[Job], expanded: Mapping[str, Sequence[Step]], handoffs: "Mapping[str, handoff.Handoff]",
             manifest: Manifest, workflow: Workflow) -> set[str]:
    """si#1384: the jobs whose files or whose commit a job that can publish takes, directly or through a job between them,
    and the one that uploads a GitHub Pages site for the job that deploys it. Each starts from an empty workspace as
    the publishing job does."""
    named = {job.name: job for job in jobs}
    makers = _makers(handoffs)
    reached = {job.name for job in jobs if not job.calls and _can_publish(
        job, workflow.extras, expanded[job.name],
        [leaf for at, step in enumerate(expanded[job.name])
         for _, leaf in _leaves(manifest, step, f"workflow '{workflow.key}', job '{job.name}', step {at + 1}")])}
    pages = UPLOAD_PAGES_ACTION.partition("@")[0]
    found = {job.name for job in jobs
             if any(str((step.verbatim or {}).get("uses", "")).partition("@")[0] == pages for step in expanded[job.name])}
    todo = [*reached, *found]
    while todo:
        name = todo.pop()
        sources = {source for names in handoffs[name].downloads.values() for artifact in names
                   for source in handoffs[name].parts.get(artifact, (makers[artifact],))}
        said = " ".join((named[name].checkout_ref, *(str(step.verbatim) for step in expanded[name] if step.verbatim)))
        sources |= {source for source in _COMMIT_OF.findall(said) if source in named}
        todo += sources - found
        found |= sources
    return found


#: si#1311: said above the job's `env:` where the kernel sets `buildcopy.ENV`.
BUILD_COPY_NOTE = """si#1311: this job can publish, so the kernel's container builds run in a throwaway copy of the
tree here ({variable}), and only what their commands declare as output comes back into it."""

#: si#1311: the one write scope that publishes nothing. `test:failures` needs it in the job that runs the tests, to
#: write its check runs, so counting it would hold every product that lists its failures to a publishing job's rules.
REPORTING_SCOPES = frozenset({"checks"})


def _can_publish(job: Job, workflow_extras: "Mapping[str, object]", steps: "Sequence[Step]",
                 leaves: "Sequence[Task]") -> bool:
    """Whether a token this job holds can publish or change the repository (si#1311), read off what is rendered: a
    write scope of the job's `permissions:` (the workflow's where it has none) outside `REPORTING_SCOPES`, a GitHub
    App token, or a leaf whose command publishes, which holds a credential of its own (`release:open-vsx`). Permissions
    that say nothing readable count as able to: none at all is the repository's default, which may write, and an
    expression is GitHub's to evaluate. A secret a verbatim step passes is not read: nothing says what it may do."""
    scopes = job.extras.get("permissions", workflow_extras.get("permissions"))
    if scopes != "read-all" and not (isinstance(scopes, Mapping) and all(
            access in ("read", "none") or scope in REPORTING_SCOPES for scope, access in scopes.items())):
        return True
    minted = APP_TOKEN_ACTION.partition("@")[0]
    return (any(str((step.verbatim or {}).get("uses", "")).partition("@")[0] == minted for step in steps)
            or any(leaf.token == "app" or leaf.publishes for leaf in leaves))


def _refuse_a_build_with_no_output(leaves: "Sequence[tuple[str, Task]]",
                                   artifacts: "Mapping[str, artifactsection.Declared]", where: str) -> None:
    """Refuse a `toolchain:run` leaf of a job that can publish when it declares no output with a `path:` (si#1311,
    Marco 2026-12-23): it runs in a throwaway copy of the tree, so all it wrote would be gone and its step green."""
    for words, leaf in leaves:
        if leaf.command == buildcopy.DECLARES_ITS_OUTPUT and not buildcopy.produced(leaf, artifacts):
            raise ValueError(f"{where}: '{words}' {buildcopy.NO_OUTPUT}")


def _is_a_start(step: Step, product: str) -> bool:
    """Whether `step` starts the product's launcher (si#1334): a command, or a script that names the launcher. A
    script that reaches it through another file is not seen."""
    script = str((step.verbatim or {}).get("run", ""))
    return bool(step.command) or any(name in script for name in (f"{product}.sh", f"{product}.cmd", "matrix.entry"))


#: si#1464: the id of the checkout, among those of the preparation steps (`cipipeline.PREPARE`), which all come after it.
CHECKOUT_ID = "prepare_checkout"
#: What lets a step run although one before it was red, so also although the checkout was not done.
_REGARDLESS = re.compile(r"(?:\b(?:always|cancelled|failure)|!\s*success)\s*\(\s*\)", re.IGNORECASE)
#: A preparation step and a leaf before this one are green only after a green checkout, so a condition that asks for one
#: of them asks for that too.
_AFTER_CHECKOUT = re.compile(r"\bsteps\.(?:prepare|leaf)_\w+\.outcome == 'success'")
OWN_CHECKOUT_NOTE = """si#1464: read by each step below that starts the launcher whatever ran before it: it runs on this
run's checkout or not at all."""


def _own_checkout(job: Job, steps: Sequence[Step], product: str) -> tuple[list[Step], bool]:
    """`steps`, each start of the launcher among them held to this run's checkout, and whether one now names it (si#1464).
    A condition that holds after a red step gets `steps.<checkout>.outcome == 'success'`, a product's own included. The
    checkout is the generated one or, under `checkout: false`, the one the job writes itself, which gets an id where it
    has none. A job with no checkout, with several, or with one that has a condition or a path of its own, stays."""
    out, ident = list(steps), CHECKOUT_ID
    if not job.checkout:
        own = [at for at, step in enumerate(steps) if str((step.verbatim or {}).get("uses", "")).partition("@")[0]
               == CHECKOUT_ACTION.partition("@")[0]]
        body = dict(steps[own[0]].verbatim or {}) if len(own) == 1 else {}
        if not body or "if" in body or "path" in cast("Mapping[str, object]", body.get("with") or {}):
            return out, False
        ident = str(body.setdefault("id", CHECKOUT_ID))
        named = steps[own[0]]._replace(verbatim=body)
    held = False
    for at, step in enumerate(steps):
        body = dict(step.modifiers if step.command else step.verbatim or {})
        said = str(body.get("if", "")).strip()
        if said.startswith("${{") and said.endswith("}}") and said.count("${{") == 1:
            said = said[3:-2].strip()
        if not (_REGARDLESS.search(said) and _is_a_start(step, product)):
            continue
        if "${{" in said:
            log.warn(f"job '{job.name}': the condition `{said}` has text beside its `${{{{ }}}}`, which GitHub reads as always "
                     f"true. Write the whole condition inside one; until then this step is not held to the checkout")
            continue
        if _AFTER_CHECKOUT.search(said) and "||" not in said:
            continue
        body["if"] = f"${{{{ {f'({said})' if '||' in said else said} && steps.{ident}.outcome == 'success' }}}}"
        out[at] = step._replace(modifiers=body) if step.command else step._replace(verbatim=body)
        held = True
    if held and not job.checkout:
        out[own[0]] = named
    return out, held


def _starts_the_launcher(job: Job, steps: Sequence[Step], specs: Sequence[object], manifest: Manifest, product: str,
                         declared_sources: "Sequence[sources.Source]") -> bool:
    """Whether `job` starts the product's launcher (si#1334): a step of its own, or one the renderer inserts itself
    (`support sources`, the docker probe, the disk steps)."""
    return (any(_is_a_start(step, product) for step in steps)
            or not job.prepared and ((job.checkout and _sources_step(manifest, declared_sources)[0] is not None)
                                     or _docker_step(job, manifest, specs)[0] is not None
                                     or _disk_steps(job, manifest)[0] is not None))


def _machines(job: Job) -> tuple[str, ...]:
    """The runner labels of `job`; for a `runs-on:` read from its matrix, that axis's values."""
    if job.cells:
        return tuple(workflowschema.PLATFORMS[cell].label for cell in job.cells)
    named = job.runs_on.get("labels", ()) if isinstance(job.runs_on, Mapping) else job.runs_on
    labels = [named] if isinstance(named, str) else [str(label) for label in cast("Sequence[object]", named)]
    axis = re.search(r"\bmatrix\.([\w-]+)", " ".join(labels))
    strategy = job.extras.get("strategy")
    matrix = strategy.get("matrix") if isinstance(strategy, Mapping) else None
    if axis is None or not isinstance(matrix, Mapping):
        return tuple(labels)
    values, rows = matrix.get(axis[1]), matrix.get("include")
    return tuple(str(value) for value in (
        *(values if isinstance(values, (list, tuple)) else ()),
        *(row[axis[1]] for row in (rows if isinstance(rows, (list, tuple)) else ())
          if isinstance(row, Mapping) and axis[1] in row)))


#: How the labels of GitHub's machines begin that run no Linux container.
WITHOUT_LINUX_CONTAINERS = ("macos-", "windows-")


def without_linux_containers(job: Job) -> list[str]:
    """The labels of `job`'s machines that run no Linux container, so no start there can read a firn model: GitHub's macOS
    and Windows."""
    return list(dict.fromkeys(label for label in _machines(job) if label.startswith(WITHOUT_LINUX_CONTAINERS)))


#: si#1458: the job that hands the manifest on, and what it crosses as. The artifacts of a run are one set, also over the
#: workflows it calls, so the workflow's key is in the name.
MODEL_JOB = "delivery-model"
MODEL_ARTIFACT = "simplon-delivery-model-{workflow}"
MODEL_COMMAND = "support model show"
MODEL_SUM = "handed"
MODEL_SUM_NAME = "Say what the manifest's checksum is"
MODEL_TIMEOUT_MINUTES = 20
MODEL_JOB_NOTE = """si#1458: this product's manifest is a firn model, which a start reads by running the firn image. GitHub's macOS and
Windows cannot run it, so this job does it once for {jobs} and hands the manifest on, with the
commit and the digests of what it was made from. A job that takes it compares all of them with its own checkout and is red
when one differs."""
MODEL_ENV_NOTE = """si#1458: the manifest comes from the job `{job}`, so no start here runs firn. Each one checks it against this checkout."""
MODEL_SUM_SCRIPT = """sum="$(sha256sum {file})"
echo "sha256=${{sum%% *}}" >> "$GITHUB_OUTPUT"
"""

#: The jobs an expression of a job names.
_NEEDS = re.compile(r"\bneeds\.([\w-]+)\.")


class Handed(NamedTuple):
    """si#1458: where a job takes the manifest from: the job, and what it crosses as."""

    job: str
    artifact: str


def _refuse_a_machine_without_the_start(job: Job, where: str) -> None:
    """si#1334: a product with a firn model and a job that starts the launcher on GitHub's macOS or Windows, which
    runs no Linux container, so no start there could read the model. A DIAGNOSIS. si#1458: such a job is handed the
    manifest by a Linux job of its run, in the checkout the kernel makes; what stays is a job that makes its own."""
    if without := without_linux_containers(job):
        raise ValueError(
            f"{where}: this product has a firn model, which every start of the launcher reads by running the firn "
            f"image, and {', '.join(without)} cannot run a Linux container. Such a job takes the manifest from a Linux "
            f"job of its run, into the checkout the kernel makes, and this one says `checkout: false`. Leave that out, or "
            f"take the macOS and Windows machines out")


def _linux_job(jobs: Sequence[Job]) -> Job | None:
    """A job of this workflow whose machine another job of the kernel's can run on: a GitHub-hosted Linux one where there
    is one, so that the product's own is not kept for it; else the first of the product's."""
    plain = [job for job in jobs if not job.calls and "strategy" not in job.extras and host_cell(job.runner) is None
             and not str(job.runs_on).startswith(WITHOUT_LINUX_CONTAINERS)]
    hosted = [job for job in plain if str(job.runs_on).startswith("ubuntu-")]
    return next(iter(hosted or plain), None)


def _model_jobs(jobs: Sequence[Job], takers: Sequence[Job], workflow: Workflow) -> tuple[list[Job], dict[str, Handed]]:
    """si#1458: the jobs that hand the manifest on to `takers`, one per commit they check out, and each taker's source.

    It waits for nothing but what names that commit, so a taker loses little time. Where all its takers run under one
    condition it has the same one and runs only when they do."""
    made: list[Job] = []
    handed: dict[str, Handed] = {}
    names = {job.name for job in jobs}
    linux = _linux_job(jobs) or Job(name="", runs_on="ubuntu-latest", steps=())
    for ref in dict.fromkeys(job.checkout_ref for job in takers):
        group = [job for job in takers if job.checkout_ref == ref]
        name = next(each for each in (MODEL_JOB, *(f"{MODEL_JOB}-{n}" for n in range(2, len(names) + 3)))
                    if each not in names)
        names.add(name)
        source = Handed(name, name.replace(MODEL_JOB, MODEL_ARTIFACT.format(workflow=workflow.key), 1))
        handed |= {job.name: source for job in group}
        conditions = {str(job.extras.get("if") or "") for job in group}
        condition = conditions.pop() if len(conditions) == 1 else ""
        if "needs.*" in condition or not set(_NEEDS.findall(condition)) <= set(_declared_needs(group[0].extras)):
            condition = ""
        needs = dict.fromkeys(_NEEDS.findall(f"{ref} {condition}"))
        extras: dict[str, object] = _with_runner_env(linux.runner, {}, name) if linux.runner is not None else {}
        extras |= {**({"needs": next(iter(needs)) if len(needs) == 1 else list(needs)} if needs else {}),
                   **({"if": condition} if condition else {}),
                   "permissions": {"contents": "read"}, "timeout-minutes": MODEL_TIMEOUT_MINUTES,
                   "outputs": {"sha256": f"${{{{ steps.{MODEL_SUM}.outputs.sha256 }}}}"}}
        path = modelstart.HANDED_DIR
        crossing = (_send_cached(source.artifact, path, "", (), workflow.key) if workflow.cached else
                    list(_send(source.artifact, path, rehearsing=rehearses(workflow.on))))
        if workflow.cached:
            extras = cachehandoff.handed_over(extras, cachehandoff.outputs(source.artifact))
        said = ", ".join(f"`{job.name}`" for job in group)
        made.append(Job(
            name=name, runs_on=linux.runs_on, runner=linux.runner, python=linux.python, checkout_ref=ref,
            note=MODEL_JOB_NOTE.format(jobs=said), extras=extras,
            on_takeover=takeover.SKIPPED if all(job.on_takeover == takeover.SKIPPED for job in group) else "",
            steps=(Step(command=MODEL_COMMAND, params={"hand_on": "true"}),
                   Step(verbatim={"name": MODEL_SUM_NAME, "id": MODEL_SUM, "shell": "bash",
                                  "run": MODEL_SUM_SCRIPT.format(file=modelstart.HANDED_FILE)}), *crossing)))
    return made, handed


def _taking_the_model(source: Handed, *, cached: bool, first: bool) -> list[Step]:
    """si#1458: the steps ahead of a job's first launcher start that put the manifest into its checkout."""
    path = modelstart.HANDED_DIR
    return (_receive_cached(source.artifact, path, "", (), source.job, first=first) if cached else
            list(_receive(source.artifact, path, first=first)))


def _with_the_start_image(steps: Sequence[Step], image: str, product: str) -> list[Step]:
    """`steps` with `image`, which every launcher start runs, on the machine before the first of them (si#1334).
    A job whose registry step asks for it already is left as it is; the release's own pull step (si#1135) is taken
    out of its place and its images are pulled here, so a job logs in once."""
    from simplon.tasks import cipipeline  # it builds on this module
    named = (cipipeline.REGISTRY_LOGIN_NAME, cipipeline.REGISTRY_PULL_NAME)
    held = [step for step in steps if (step.verbatim or {}).get("name") in named]
    images = [each for step in held
              for each in str(cast("Mapping[str, object]", (step.verbatim or {})["env"])["IMAGES"]).split()]
    first = next(at for at, step in enumerate(steps) if _is_a_start(step, product))
    if image in images and any(step in held for step in steps[:first]):
        return list(steps)
    return [cipipeline.start_pull_step(tuple(dict.fromkeys((image, *images)))),
            *(step for step in steps if step not in held)]


def _reading_packages(job: Job, workflow_extras: "Mapping[str, object]") -> dict[str, object]:
    """`job`'s extras with `packages: read` in its token's scopes, for the pull of `_with_the_start_image`. The scopes
    are the job's own `permissions:` or, where it has none, the workflow's, which the job then states. Scopes nobody
    states are the repository's default, and `read-all` and `write-all` read packages: both stay."""
    scopes = job.extras.get("permissions", workflow_extras.get("permissions"))
    if not isinstance(scopes, Mapping) or scopes.get("packages") in ("read", "write"):
        return dict(job.extras)
    return {**job.extras, "permissions": {**scopes, "packages": "read"}}


def _render_job(job: Job, *, expanded: Sequence[Step], crossing: "handoff.Handoff",
                artifacts: "Mapping[str, artifactsection.Declared]", manifest: Manifest, product: str,
                workflow: str, workflow_env: "frozenset[str]" = frozenset(),
                workflow_extras: "Mapping[str, object]",
                declared_sources: "Sequence[sources.Source]" = (),
                estate: "_CiEstate | None" = None, pull_request: bool = False,
                toolchains: "Sequence[str]" = (),
                conditions: "Mapping[str, str]", start_image: str = "", rehearsing: bool = False,
                feeds: bool = False, cached: bool = False, makers: "Mapping[str, str] | None" = None,
                handed: Handed | None = None) -> list[str]:
    where = f"workflow '{workflow}', job '{job.name}'"
    if job.calls:
        # si#1167: a job that runs another workflow file has no machine and no step of its own.
        called = [""] + _comment(job.note, "  ", manifest) + [f"  {_scalar(job.name)}:", f"    uses: {_scalar(job.calls)}"]
        for key, value in job.extras.items():
            called += _key_and_value(key, value, "    ")
        return called
    leaves = [each for at, step in enumerate(expanded)
              for each in _leaves(manifest, step, f"{where}, step {at + 1}")]
    publishing = _can_publish(job, workflow_extras, expanded, [leaf for _, leaf in leaves])
    # si#1334: only for a product with a firn model, and only for a job that starts its launcher.
    starts = bool(start_image) and handed is None and _starts_the_launcher(job, expanded, [leaf for _, leaf in leaves], manifest,
                                                          product, declared_sources)
    if starts:
        from simplon.tasks import cipipeline  # it builds on this module
        _refuse_a_machine_without_the_start(job, where)
        starts = cipipeline.on_registry_host(start_image)
    extras = dict(_with_needs(_reading_packages(job, workflow_extras) if starts else job.extras,
                             (*crossing.needs, *((handed.job,) if handed else ()))))
    if job.on_takeover:
        extras = takeover.behind(extras, job.on_takeover)
    copies = publishing and job.reap  # a job that starts no container (si#874) builds nothing in one
    if copies:
        _refuse_a_build_with_no_output(leaves, artifacts, where)
        # Whether or not a leaf is named here: a verbatim step may run the launcher too. The kernel's value last, so a
        # job's own `env:` naming it does not switch the copy off. A step's `env:` still could: GitHub reads it later.
        extras["env"] = {**cast("Mapping[str, object]", extras.get("env") or {}), buildcopy.ENV: buildcopy.ON}
    if handed:
        # The kernel's value last, as above: a job's own `env:` cannot put another manifest in its place.
        extras["env"] = {**cast("Mapping[str, object]", extras.get("env") or {}), modelstart.RESULT_ENV:
                         modelstart.from_job(product, handed.job, f"${{{{ needs.{handed.job}.outputs.sha256 }}}}")}
    steps: list[Step] = []
    pending: list[str] = []
    for at, step in enumerate(expanded):
        for artifact in crossing.downloads.get(at, ()):
            first = not any(UNPACK_NOTE == each.note for each in steps)
            lands, when = artifacts[artifact].path, conditions.get(artifact, "")
            split = crossing.parts.get(artifact, ())
            if cached and split:
                for nth, source in enumerate(split):
                    steps.extend(_receive_cached(artifact, lands, when, (), source, first=first and nth == 0,
                                                 into=f"{CELLS_DIRECTORY}/{source}"))
                continue
            if cached:
                steps.extend(_receive_cached(artifact, lands, when, crossing.cells.get(artifact, ()),
                                             (makers or {})[artifact], first=first))
                continue
            steps.extend(_receive_cells(artifact, lands, when, split or crossing.cells[artifact], first=first,
                                        parts=bool(split))
                         if split or artifact in crossing.cells else _receive(artifact, lands, when, first=first))
        minted = _app_token(step, _leaves(manifest, step, f"{where}, step {at + 1}"), at, f"{where}, step {at + 1}")
        steps.extend(minted or (step,))
        pending += crossing.uploads.get(at, ())
        if at + 1 < len(expanded) and expanded[at + 1].holds_handoff:
            continue
        for artifact in pending:
            part = job.name if artifact in crossing.parts else ""
            if cached:
                cells = crossing.cells.get(artifact, ())
                steps.extend(_send_cached(artifact, artifacts[artifact].path, conditions.get(artifact, ""), cells, workflow,
                                          part=part))
                extras = cachehandoff.handed_over(extras, cachehandoff.outputs(artifact, cells))
                continue
            steps.extend(_send(artifact, artifacts[artifact].path, conditions.get(artifact, ""),
                               crossing.cells.get(artifact, ()), rehearsing=rehearsing, part=part))
        pending = []
    # si#1265: the download cache restored right after the arch check (`on_host` puts it first), saved last of all.
    restores, saves = dist_cache_steps(toolchains, artifacts)
    if restores:
        at = next((i + 1 for i, step in enumerate(steps)
                   if (step.verbatim or {}).get("name") == HOST_ARCH_CHECK_NAME), 0)
        steps[at:at] = restores
        steps.extend(saves)
    lines = [""]
    lines += _comment(job.note, "  ", manifest)
    lines.append(f"  {_scalar(job.name)}:")
    lines.append(f"    runs-on: {_scalar(job.runs_on)}")
    for key, value in extras.items():
        if key == "env" and copies:
            lines += _comment(BUILD_COPY_NOTE.format(variable=buildcopy.ENV), "    ", manifest)
        if key == "env" and handed:
            lines += _comment(MODEL_ENV_NOTE.format(job=handed.job), "    ", manifest)
        lines += _key_and_value(key, value, "    ")
    lines.append("    steps:")

    # si#756: FIRST, ahead of the checkout, and on every job - including one that declines the generated
    # checkout, because its own steps start containers in the same workspace. See REAP_NOTE. Not on a job that
    # starts no container (`Job.reap`, si#874).
    if job.reap:
        reap = _reap_step(product)
        lines += _comment(reap.note, "      ", manifest)
        lines += _dumped_step(reap.verbatim or {}, "      ")
        # si#991: right after the reap, under the same condition and on the same jobs: a job that starts no
        # container checks nothing out either (the pages and auto-merge jobs), so nothing it does meets the litter.
        reclaim = _reclaim_step()
        lines += _comment(reclaim.note, "      ", manifest)
        lines += _dumped_step(reclaim.verbatim or {}, "      ")
    deploys = job.deploys or bool(extras.get("environment"))
    empties = (publishing or feeds or deploys) and (job.reap or job.checkout)
    if empties and not job.reap:
        # si#1384: no container to look for, but a checkout: the reclaim stands here for the step after it.
        lines += _comment(RECLAIM_ALONE_NOTE, "      ", manifest)
        lines += _dumped_step(_reclaim_step().verbatim or {}, "      ")
    if empties:
        # si#1311: after the reclaim, which gives back the files another user left, so they can be removed.
        empty = _empty_step("" if publishing else EMPTY_FEEDS if feeds else EMPTY_DEPLOYS, reaped=job.reap)
        lines += _comment(empty.note, "      ", manifest)
        lines += _dumped_step(empty.verbatim or {}, "      ")
    # si#1139: after the two above, which run only the kernel's own script, and before anything of the pull
    # request's: the checkout, or a job's own that declines it.
    windows_host = (cell := host_cell(job.runner)) is not None and cell.windows
    if pull_request and (job.reap or job.checkout):
        fork = _fork_step()
        lines += _comment(fork.note, "      ", manifest)
        lines += _dumped_step(fork.verbatim or {}, "      ")
    if job.checkout and job.checkout_ref:
        # PR #1178 review (si#1170): `ref: ''` is not refused by actions/checkout - it checks out the run's own
        # commit, which is exactly what a handed-on ref exists to avoid. So an empty one is red here first.
        lines += _comment(EMPTY_REF_NOTE, "      ", manifest)
        # si#686: on a Windows host job the job's shell is cmd, and the guard is bash.
        bash = {"shell": "bash"} if windows_host else {}
        lines += _dumped_step({"name": EMPTY_REF_NAME, **bash, "env": {"CHECKOUT_REF": job.checkout_ref},
                               "run": EMPTY_REF_GUARD}, "      ")
    if job.checkout and (windows_host or job.windows_cells):
        # si#1250: right before the checkout it configures, on the Windows machine alone.
        lines += _comment(WINDOWS_GIT_NOTE, "      ", manifest)
        lines += _dumped_step({"name": WINDOWS_GIT_NAME, **({} if windows_host else {"if": WINDOWS_ONLY}),
                               "shell": "bash", "run": WINDOWS_GIT_SCRIPT}, "      ")
    if job.checkout:
        # si#3's invariant, emitted rather than declared - see the module docstring. A job that wants a
        # different checkout says `checkout: false` and writes its own, which is visible in the manifest
        # and therefore arguable; a defaulted-away one would not be.
        lines += _comment(CHECKOUT_NOTE, "      ", manifest)
        lines.append(f"      - uses: {CHECKOUT_ACTION} # {pins.version_of(CHECKOUT_ACTION)}")
        checked_out = len(lines)
        lines.append("        with:")
        lines.append(f"          fetch-depth: {FETCH_DEPTH}")
        if job.checkout_ref:
            lines.append(f"          ref: {_scalar(job.checkout_ref)}")
        # si#622 (si#507 for the release job first): no generated checkout persists the job's token. A job
        # that needs git to authenticate in a step of its own says `checkout: false` and writes its own.
        lines += _comment(NO_PERSIST_NOTE, "          ", manifest)
        lines.append("          persist-credentials: false")
    if job.python:
        lines.append(f"      - uses: {SETUP_PYTHON_ACTION} # {pins.version_of(SETUP_PYTHON_ACTION)}")
        lines.append("        with:")
        lines.append(f"          python-version: {_scalar(job.python)}")

    # si#327. AFTER the checkout and not before it, and that is a limit rather than a preference: the
    # preflight is one of the PRODUCT's commands (si#8 - every step in a generated file is a string a
    # developer can type), and a command needs the checkout it lives in. A checkout is cheap; what the
    # preflight buys is everything after it, which is where the expensive steps and the real failures are.
    # A `prepared` job (si#858) carries both pairs already, with the ids its leaves read, and its note says
    # what is unplaced; inserting them again here would run each twice.
    # si#873: the sources step goes first of all, because every step after it may read the submodule; only
    # where this job checks out, and a `prepared` job carries it as a preparation step of its own.
    fetch, fetch_unplaced = (_sources_step(manifest, declared_sources) if job.checkout and not job.prepared
                             else (None, ""))
    if fetch_unplaced:
        lines += _comment(fetch_unplaced, "      ", manifest)
    preflight, cleanup, unplaced = _disk_steps(job, manifest) if not job.prepared else (None, None, "")
    if unplaced:
        lines += _comment(unplaced, "      ", manifest)
    if preflight is not None:
        steps.insert(0, preflight)
    if cleanup is not None:
        steps.append(cleanup)
    # si#623: the docker probe before even the disk preflight, and placed on its own, so a product that
    # placed only the disk pair keeps it.
    probe, probe_unplaced = _docker_step(job, manifest, [leaf for _, leaf in leaves]) if not job.prepared else (None, "")
    if probe_unplaced:
        lines += _comment(probe_unplaced, "      ", manifest)
    if probe is not None:
        steps.insert(0, probe)
    # si#873: before even the probe (inserted last, so first), right after the checkout and setup-python.
    if fetch is not None:
        steps.insert(0, fetch)
    # si#1334: before every start of the launcher, the three above included.
    if starts:
        steps = _with_the_start_image(steps, start_image, product)
    if handed:
        # si#1458: in the same place, and for the same reason.
        steps[0:0] = _taking_the_model(handed, cached=cached, first=not any(UNPACK_NOTE == each.note for each in steps))
    steps, held = _own_checkout(job, steps, product)
    if held and job.checkout:
        lines[checked_out:checked_out] = [*_comment(OWN_CHECKOUT_NOTE, "        ", manifest), f"        id: {CHECKOUT_ID}"]

    for index, step in enumerate(steps):
        lines += _comment(step.note, "      ", manifest)
        if step.command:
            group, name = resolve_command(manifest, step.command,
                                          where=f"{where}, step {index + 1}")
            # The modifiers first and the body last, which is both GitHub's own ordering convention and
            # the order the author wrote them in. Rendered through the same dumper as a verbatim step, so
            # a multi-line `env:` value or an `if:` expression is quoted by the same rules.
            #
            # NO INVENTED `name:`. A step that declares none shows its `run:` line in the Actions UI,
            # and that line is `exec ./<product>.sh test all` - the string a developer types, which is
            # the most useful thing that could stand there. A generated name would be the kernel putting
            # words in the product's mouth for no gain; a product that wants different words says
            # `name:` and gets exactly those.
            #
            # `exec` (si#666), so the launcher - which execs the kernel's python on every route - IS the
            # step's process. actions/runner cancels a step by signalling the step shell's pid alone
            # (ProcessInvoker.cs: SIGINT, 7.5 s, SIGTERM, 2.5 s, kill); a plain line left that pid to
            # bash, which waits out its foreground child on SIGINT and dies alone on SIGTERM, orphaning
            # the kernel and its pytest with no junit. Safe because this `run:` is one command with
            # nothing after it; an `if: always()` follow-up is a step of its own, in a shell of its own.
            # The parameters first: a step that passes one its command does not take is refused on the
            # manifest alone, before `--estate` reaches for the document (si#883).
            shell = _shell(step.modifiers, job.extras, workflow_extras)
            parameters = _parameters(manifest, group, name, step.params, where=f"{where}, step {index + 1}",
                                     env=workflow_env | _names(job.extras.get("env"))
                                     | _names(step.modifiers.get("env")), shell=shell)
            option = (estate or _CiEstate(None)).option(manifest, group, step,
                                                         where=f"{where}, step {index + 1}")
            # si#1169: in the CLI's own words, not `group name` - a collapsed group's member is `build`, a
            # group-default namesake its group's bare token. `--estate` stays right after the group path,
            # where `cli.consume_estate` takes it off; a collapsed or default command ends on that path.
            path, words = tuple(group.split(".")), manifest.cli_words(group, name)
            head, tail = (path, f" {name}") if words == (*path, name) else (words, "")
            line = (f"{'exec ' if _execs(shell) and not step.script else ''}"
                    f"{job.entry or launcher(product)} {' '.join(head)}{option}{tail}")
            line += parameters
            body = {**step.modifiers, "run": step.script.replace(COMMAND_LINE, line) if step.script else line}
            lines += _dumped_step(body, "      ")
        else:
            lines += _dumped_step(step.verbatim or {}, "      ")
    return lines


class _CiEstate:
    """The `--estate <name>` a derived run line carries after an env-first group (si#883 c).

    THE NAME IS A LITERAL, the `estate:` of the environment the step targets, next to the `deploys:` the
    rollout writes for the same reason: a value nobody outside the repository chose, never a dispatch input
    interpolated into a job holding deployment credentials. The environment is the one the step's own
    `env:` names (a rollout stage's), else the matrix's `cd: default:`, which is what a line without an env
    token selects. An environment that names no estate gets no option, and there is no default estate: a
    deploy that reads one refuses on the runner (`estates.ci_estate` says why that is not refused here). A
    manifest without `cd: estates:` gets no option either, and its run lines are what they were.

    Read lazily, once, and only for a step in an env-first group: `_rollout`'s reason, an ordinary workflow
    must not need a registered ProductContext to render.
    """

    def __init__(self, registry: "Mapping[str, object] | None") -> None:
        self._registry = registry
        self._spec: "estates.EstateSpec | None" = None
        self._read = False

    def option(self, manifest: Manifest, group: str, step: Step, *, where: str) -> str:
        if not manifest.taxonomy().group_requires_env(group):
            return ""
        data = self._registry if self._registry is not None else context.current().manifest_data()
        self._registry = data
        if not self._read:
            self._spec, self._read = estates.declared(data), True
        if self._spec is None:
            return ""
        env = step.modifiers.get("env")
        named = env.get(context.ENVIRONMENT_ENV) if isinstance(env, Mapping) else None
        try:
            name = estates.ci_estate(data, self._spec, str(named) if named else None)
        except ValueError as refused:
            raise ValueError(f"{where}: `{step.command}`: {refused}") from None
        return f" {estates.FLAG} {shlex.quote(name)}" if name else ""


def _shell(*levels: Mapping[str, object]) -> object:
    """The shell a step runs in as far as the workflow declares it, by GitHub's precedence: the step's
    `shell:`, then its job's `defaults: run: shell:`, then the workflow's. None when nobody declared one."""
    step, *defaults = levels
    if step.get("shell") is not None:
        return step["shell"]
    for extras in defaults:
        declared = extras.get("defaults")
        run = declared.get("run") if isinstance(declared, Mapping) else None
        if isinstance(run, Mapping) and run.get("shell") is not None:
            return run["shell"]
    return None


def _execs(shell: object) -> bool:
    """Whether a launcher line in this shell may be `exec`ed (si#666): in bash or sh, `exec` is the builtin
    that replaces the shell. None is GitHub's default, which is bash on the Linux and macOS runners every
    generated workflow measured runs on. pwsh, cmd, python or an expression unread at generation time keep
    the plain line: a step that runs as before, not one that fails on the runner."""
    if shell is None:
        return True
    words = str(shell).split()
    # The program's basename, so `/bin/bash -e {0}` and `/usr/bin/sh` count as the shells they are (si#1024).
    return bool(words) and PurePosixPath(words[0]).name in ("bash", "sh")


def _key_and_value(key: str, value: object, indent: str) -> list[str]:
    """A job-level key the kernel carries through: a scalar on one line, anything else as a block."""
    if isinstance(value, (Mapping, list, tuple)):
        return [f"{indent}{key}:", *_dumped(value, indent + "  ")]
    return [f"{indent}{key}: {_scalar(value)}"]


class _BlockDumper(yaml.SafeDumper):
    """A dumper that writes a multi-line string as a LITERAL block (`|`) instead of a quoted scalar.

    PyYAML's default turns a shell script into `"set -euo pipefail\nif ! git fetch...\n"`, which carries
    the same VALUE - measured, seven shapes round-trip identically - and is a different FILE. The point of
    committing generated workflows is that they stay greppable and diffable: a reviewer looks for
    `merge-base` and a one-line quoted scalar does not show them where it sits, while a diff that touches
    one line of a script rewrites the whole scalar. Faithful in value and unreadable in form is not good
    enough for a file whose whole justification is that people read it.

    PyYAML falls back to a quoted scalar on its own where a literal block cannot represent the string
    exactly (a line with trailing whitespace, say). That is correct and is left alone: the value has to
    survive, and legibility is what yields.
    """


def _literal_str(dumper: yaml.SafeDumper, data: str) -> yaml.ScalarNode:
    style = "|" if "\n" in data else None
    return dumper.represent_scalar("tag:yaml.org,2002:str", data, style=style)


_BlockDumper.add_representer(str, _literal_str)


def _dumped(value: object, indent: str) -> list[str]:
    """A product's verbatim sub-tree, dumped and indented.

    `sort_keys=False` because the manifest's ORDER is the author's statement - a trigger's `push` before
    `pull_request`, a permission list in the order somebody reasoned about it - and re-sorting it would
    make the generated file disagree with the declaration it came from for no reason at all.
    """
    text = yaml.dump(_plain(value), Dumper=_BlockDumper, sort_keys=False, default_flow_style=False,
                     allow_unicode=True, width=100)
    return [f"{indent}{line}".rstrip() for line in text.rstrip("\n").splitlines()]


def _dumped_step(step: Mapping[str, object], indent: str) -> list[str]:
    """One verbatim step as a YAML list item, dumped so a multi-line `run:` block keeps its shape."""
    text = yaml.dump([_plain(step)], Dumper=_BlockDumper, sort_keys=False, default_flow_style=False,
                     allow_unicode=True, width=100)
    if anchor := cachehandoff.anchor(step.get("run")):
        text = text.replace("  run: |\n", f"  run: {_NAMED}{anchor} |\n", 1)
    version = pins.version_of(str(step.get("uses")))
    if version:
        text = text.replace(f"uses: {step['uses']}\n", f"uses: {step['uses']} # {version}\n", 1)
    return [f"{indent}{line}".rstrip() for line in text.rstrip("\n").splitlines()]


def _plain(value: object) -> object:
    """Raw YAML data as something `safe_dump` will accept.

    A manifest read by `yaml.safe_load` is already plain, so this is a guard rather than a conversion -
    but a caller that built a declaration in Python could hand in a tuple, and `safe_dump` refuses one
    with a RepresenterError rather than writing a list.
    """
    if isinstance(value, Mapping):
        return {str(k): _plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(item) for item in value]
    return value


#: A backquoted span in a note, with the launcher (`./<product>.sh `, `exec` first or not) kept apart.
_QUOTED = re.compile(r"`((?:exec )?\./\S+\.sh )?([^`]*)`")


def _respelt(note: str, manifest: Manifest) -> str:
    """`note` with every backquoted command spelt as the CLI types it (si#1169).

    A note names a command by its step key, `group name` (`cipipeline._words`), and twenty-odd note writers
    build that key into their prose. For two shapes the key is not what the CLI takes: a collapsed group's one
    member is the top-level `build`, not `build build`, and a group-default namesake is its group's bare token
    (`Manifest.cli_words`). Respelt in `_comment`, the one seam every YAML comment of a generated file passes,
    rather than at each writer: a writer added later is covered without knowing. A `run:` block is never
    touched - it is no comment, and a run line is spelt by the CLI's words where it is rendered.

    A span is read as the LONGEST command key it starts with, the rest being arguments, so a deeper command
    whose key begins with a respelt one (subgroup `build.build`'s `z` beside a collapsed `build build`) keeps
    its own spelling. Only a span whose command is one of the two shapes changes."""
    keys = {f"{group.replace('.', ' ')} {name}": " ".join(manifest.cli_words(group, name))
            for group, members in manifest.tasks.items() for name in members}
    if all(key == words for key, words in keys.items()):
        return note

    def one(match: "re.Match[str]") -> str:
        launcher, span = match.group(1) or "", " ".join(match.group(2).split())   # a wrapped span is one span
        named = [key for key in keys if span == key or span.startswith(key + " ")]
        if not named:
            return match.group(0)
        key = max(named, key=len)
        return f"`{launcher}{keys[key]}{span[len(key):]}`" if keys[key] != key else match.group(0)

    return _QUOTED.sub(one, note)


def _comment(note: str, indent: str, manifest: Manifest) -> list[str]:
    """Prose as a YAML comment block, its commands spelt as the CLI types them (`_respelt`). Blank lines are kept
    as bare `#`, so a paragraph break survives."""
    if not note.strip():
        return []
    note = _respelt(note, manifest)
    return [f"{indent}#{' ' + line if line.strip() else ''}".rstrip()
            for line in note.rstrip("\n").splitlines()]


#: The throwaway key `_scalar` dumps a value under. A one-key mapping is the only shape whose output is
#: reliably `<key>: <the scalar as YAML needs it>`; dumping a bare scalar appends YAML's document-end
#: marker (`ubuntu-latest\n...\n`), and stripping that off by character set eats a trailing dot out of a
#: value that legitimately ends in one.
_SCALAR_KEY = "v"


def _scalar(value: object) -> str:
    """One scalar, quoted only where YAML needs it - decided by the dumper rather than by guessing.

    Guessing is what a hand-written `if` here would be doing, and it would be wrong on the two cases this
    file is full of: `3.12` is a string that MUST stay quoted or it becomes the number 3.12, and `on`
    quoted or not is the trap the module docstring measures.
    """
    dumped = yaml.safe_dump({_SCALAR_KEY: value}, default_flow_style=True,
                            allow_unicode=True, width=10_000).strip()
    prefix = f"{{{_SCALAR_KEY}: "
    if not dumped.startswith(prefix) or not dumped.endswith("}"):
        raise ValueError(f"cannot render {value!r} as a single-line YAML scalar")
    return dumped[len(prefix):-1]


# --- validation: what came out has to be a workflow GitHub would run -------------------------------------------


def validate(text: str, *, where: str) -> dict:
    """Parse the rendered text back and check it is a workflow, not merely a file. Returns the document.

    THE SECOND TRAP si#40 names, and the reason this is not optional. A generator whose test asserts that
    bytes were written has asserted that the generator ran. What matters is whether GitHub would execute
    the result, and the cheap half of that question - does it parse, does it carry a trigger, does every
    job have a runner and at least one step - is answerable here, at generation time, for nothing.

    THE TRIGGER IS READ UNDER THE BOOLEAN KEY `True`, because YAML 1.1 says the bare word `on` is a
    boolean and PyYAML obeys it. A check that looked for the string `"on"` would find nothing, in a
    document that carries a perfectly good trigger, and would report the absence as a defect - or, worse,
    would be written the other way round and report "no trigger" as "nothing to check".
    """
    try:
        doc = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise ValueError(f"{where}: the rendered workflow is not valid YAML: {exc}") from exc
    if not isinstance(doc, dict):
        raise ValueError(f"{where}: the rendered workflow is not a mapping")
    if not str(doc.get("name") or "").strip():
        raise ValueError(f"{where}: the rendered workflow carries no `name:`")
    if True not in doc:
        raise ValueError(f"{where}: the rendered workflow carries no `on:` trigger (read back under the "
                         f"boolean key True, which is where YAML 1.1 puts it)")
    if not doc[True]:
        raise ValueError(f"{where}: the rendered workflow's `on:` trigger is empty")
    jobs = doc.get("jobs")
    if not isinstance(jobs, dict) or not jobs:
        raise ValueError(f"{where}: the rendered workflow declares no jobs")
    for name, job in jobs.items():
        if not isinstance(job, dict):
            raise ValueError(f"{where}: job '{name}' is not a mapping")
        if job.get("uses"):
            continue  # si#1167: a job that runs another workflow file has no machine and no step of its own
        if not job.get("runs-on"):
            raise ValueError(f"{where}: job '{name}' has no `runs-on`")
        if not job.get("steps"):
            raise ValueError(f"{where}: job '{name}' has no steps")
    return doc


def trigger_of(doc: Mapping[object, object]) -> object:
    """A parsed workflow's `on:` section, read under the key it actually lands on.

    Exported because every consumer of a parsed workflow needs it and every one of them is one keystroke
    from looking under `"on"`, finding nothing, and believing the file has no trigger. Naming the trap
    once is cheaper than each caller rediscovering it.
    """
    return doc.get(True)


# --- write, check ----------------------------------------------------------------------------------------------


#: How every file this module writes begins: `render`'s first header line, as a YAML comment.
GENERATED_PREFIX = "# GENERATED from "


#: The coordinate `support install` instantiates. The derived job wrote it where the product declared
#: `toolchains:` (si#858) until si#1003; now only where `ci: prepare:` names it (`cipipeline._install`). It stays in
#: `KERNEL_SUPPORT`: a generated file's install step was the kernel's, so regenerating without it loses nothing
#: the product wrote.
INSTALL_COMMAND = "support:install"

#: si#996: the support coordinates the derived job writes ITSELF, around the leaves: the install, the disk and
#: docker preflights, the disk cleanup and the sources checkout. A file that ran one of these lost nothing the
#: product wrote when the derived file does not, so `lost_support` never names one.
KERNEL_SUPPORT = (INSTALL_COMMAND, runners.PREFLIGHT[0], runners.CLEANUP[0], runners.DOCKER_PREFLIGHT[0],
                  SOURCES_COMMAND)


class Lost(NamedTuple):
    """si#996: the `support` commands the file at a derived path runs and the derived file does not.

    `commands` is None when the file could not be read as a workflow, so the comparison did not happen: that is
    not the same thing as a file that ran nothing, and the caller says so.
    """

    path: str
    commands: "tuple[str, ...] | None"


def _support_commands(text: str, product: str) -> "tuple[str, ...] | None":
    """Every `support ...` command line a workflow's `run:` steps hand the product's launcher, in file order.

    Read off the parsed steps, not the text, so a launcher line in a comment (the derived file's notes carry
    them) is not a step. `exec ` and launcher flags (`--no-tui`) are not part of the command; the arguments are.
    None when the text is not a workflow mapping.
    """
    try:
        doc = yaml.safe_load(text)
    except yaml.YAMLError:
        return None
    if not isinstance(doc, dict):
        return None
    pattern = re.compile(rf"(?<![\w/.-])\./{re.escape(product)}\.sh(?:\s+--[\w-]+)*\s+(support(?:[ \t]+[^\s;&|#]+)*)")
    found: list[str] = []
    jobs = doc.get("jobs")
    for job in (jobs.values() if isinstance(jobs, dict) else ()):
        steps = job.get("steps") if isinstance(job, dict) else None
        for step in (steps if isinstance(steps, list) else ()):
            run = step.get("run") if isinstance(step, dict) else None
            if isinstance(run, str):
                found += [" ".join(m.group(1).split()) for m in pattern.finditer(run)]
    return tuple(dict.fromkeys(found))


def _kernel_written(command: str, manifest: Manifest) -> bool:
    """Whether `command` runs one of `KERNEL_SUPPORT`'s bodies, so the derived job writes it itself.

    Decided by the body the manifest places at the command's path, not by the path's words: a product may put its
    own body under `support install` (`override: true`), and that command is the product's, which a match on the
    coordinate's words would hide. Only a command the manifest places nowhere (a step an older kernel wrote, under a
    name the tree no longer carries) falls back to the coordinate's own words, a `runner:` one under the shelf it may
    only stand on (`support runner disk-preflight`, `treeform.NAMESPACE_SHELVES`).
    """
    def under(path: str) -> bool:
        return command == path or command.startswith(path + " ")

    kernel = {work.body_identity(work.class_ref(coordinate)) for coordinate in KERNEL_SUPPORT}
    placed = [(f"{group.replace('.', ' ')} {name}", spec)
              for group, members in manifest.tasks.items() for name, spec in members.items()]
    matches = [(path, spec) for path, spec in placed if under(path)]
    if matches:
        _, spec = max(matches, key=lambda match: len(match[0]))
        return isinstance(spec, Task) and work.body_identity(spec.impl) in kernel
    words = (coordinate.split(":", 1) for coordinate in KERNEL_SUPPORT)
    return any(under(f"{treeform.NAMESPACE_SHELVES.get(namespace, namespace).replace('.', ' ')} {name}")
               for namespace, name in words)


def _lost(path: str, current: str, new: str, *, manifest: Manifest, product: str) -> "Lost | None":
    """The `support` commands `current` runs that `new` does not and the kernel does not write itself; None if none."""
    old = _support_commands(current, product)
    if old is None:
        return Lost(path=path, commands=None)
    carried = set(_support_commands(new, product) or ())
    lost = tuple(command for command in old if command not in carried and not _kernel_written(command, manifest))
    return Lost(path=path, commands=lost) if lost else None


def lost_sentence(lost: Lost, product: str) -> str:
    """What `lost` says, with the way out. One sentence for the overwrite, the check and the foreign-file refusal."""
    if lost.commands is None:
        return (f"the committed {lost.path} could not be read as a workflow, so the `support` commands it runs "
                f"were not compared with the derived file's")
    named = ", ".join(f"`./{product}.sh {command}`" for command in lost.commands)
    return (f"the committed {lost.path} runs {named}, and the derived file does not: the derivation runs "
            f"`ci build` and `ci test` leaves, and a `support` command is neither. To keep what it checks in CI, "
            f"declare the generated output under `generated:` and place a `test:generated` command (si#996)")


def lost_support(workflows: Sequence[Workflow], root: Path, *, manifest: Manifest, product: str, source: str,
                 artifacts: "Mapping[str, artifactsection.Declared] | None" = None,
                 reports: "str | None" = None) -> tuple[Lost, ...]:
    """si#996: for every derived workflow whose file this kernel generated, what rendering it again drops.

    Read BEFORE `write` overwrites the file: once it is overwritten, nothing is left to read the command from.
    A file this kernel did not generate is `_refuse_foreign_files`'s, which names the same list in its refusal.
    """
    found = []
    for workflow in workflows:
        target = root / workflow.path
        if not workflow.derived or not target.exists():
            continue
        current = target.read_text(encoding="utf-8")
        if not current.startswith(GENERATED_PREFIX):
            continue
        new = render(workflow, manifest=manifest, product=product, source=source, artifacts=artifacts,
                     reports=reports)
        lost = _lost(workflow.path, current, new, manifest=manifest, product=product)
        if lost is not None:
            found.append(lost)
    return tuple(found)


def _refuse_foreign_files(workflows: Sequence[Workflow], root: Path, *, manifest: Manifest, product: str,
                          source: str, artifacts: "Mapping[str, artifactsection.Declared] | None" = None,
                          reports: "str | None" = None) -> None:
    """Refuse to touch a file at a DERIVED workflow's path that this module did not write (si#858, Review Focus 3).

    A product that wrote its own ci.yml and never declared it would otherwise lose it to a kernel upgrade, and
    `--check` would call the loss drift. Only a derived workflow is asked: a declared generated one has owned its
    file since si#40, by the product's own entry. Checked for every workflow before any is written, so a refusal
    leaves the directory as it was. The ownership test is a prefix match on `GENERATED_PREFIX`, which every
    generator of this kernel writes, so a file another kernel generator wrote at this path counts as owned.

    si#996: the refusal also names every `support` command the file runs that the derived file would not, because
    deleting the file is one of the two ways out it offers, and that way drops them without a word.
    """
    for workflow in workflows:
        if not workflow.derived:
            continue
        target = root / workflow.path
        current = target.read_text(encoding="utf-8") if target.exists() else ""
        if target.exists() and not current.startswith(GENERATED_PREFIX):
            new = render(workflow, manifest=manifest, product=product, source=source, artifacts=artifacts,
                         reports=reports)
            lost = _lost(workflow.path, current, new, manifest=manifest, product=product)
            # si#1166: a TaskRefused, so the launcher prints the diagnosis alone and not inside a traceback.
            raise context.TaskRefused(
                f"{workflow.path} exists and was not generated (it does not start with '{GENERATED_PREFIX}'), and "
                f"the manifest does not declare `{SECTION}: {workflow.key}:` as an `{EXCEPTION_KEY}:`, so the kernel "
                f"would derive this file over it. Keep it by declaring it under `{SECTION}: {workflow.key}:` as "
                f"`{EXCEPTION_KEY}: \"<why>\"`, or delete the file so the kernel derives it"
                + (f". Before deleting it: {lost_sentence(lost, product)}" if lost is not None else ""))


def write(workflows: Sequence[Workflow], root: Path, *, manifest: Manifest, product: str,
          source: str, artifacts: "Mapping[str, artifactsection.Declared] | None" = None,
          reports: "str | None" = None) -> tuple[str, ...]:
    """Render every generated workflow under `root`. Returns the paths whose bytes CHANGED.

    A hand-written entry is skipped rather than touched: the manifest declared it somebody's own, and a
    generator that wrote to it anyway would have made the declaration a lie. A hand-written file that is
    NOT declared, under a derived workflow's path, is refused (`_refuse_foreign_files`).
    """
    _refuse_foreign_files(workflows, root, manifest=manifest, product=product, source=source, artifacts=artifacts,
                          reports=reports)
    changed = []
    for workflow in workflows:
        if not workflow.generated:
            continue
        text = render(workflow, manifest=manifest, product=product, source=source, artifacts=artifacts,
                      reports=reports)
        target = root / workflow.path
        if target.exists() and target.read_text(encoding="utf-8") == text:
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
        changed.append(workflow.path)
    return tuple(changed)


def check(workflows: Sequence[Workflow], root: Path, *, manifest: Manifest, product: str,
          source: str, artifacts: "Mapping[str, artifactsection.Declared] | None" = None,
          reports: "str | None" = None) -> Report:
    """What disagrees, split four ways - see `Report`.

    A MISSING target is drift, not an error, for the same reason it is in `simplon.tasks.taskgen`: a fresh
    checkout that has never generated has to be told what to run, and a gate that raised there would read
    as a broken gate rather than as the ordinary thing it is.
    """
    _refuse_foreign_files(workflows, root, manifest=manifest, product=product, source=source, artifacts=artifacts,
                          reports=reports)
    agreed: list[str] = []
    drifted: list[Drift] = []
    declined: list[str] = []
    absent: list[str] = []

    for workflow in workflows:
        if not workflow.generated:
            (declined if (root / workflow.path).exists() else absent).append(workflow.path)
            continue
        text = render(workflow, manifest=manifest, product=product, source=source, artifacts=artifacts,
                      reports=reports)
        target = root / workflow.path
        current = target.read_text(encoding="utf-8") if target.exists() else ""
        if current == text:
            agreed.append(workflow.path)
            continue
        diff = "".join(difflib.unified_diff(
            current.splitlines(keepends=True), text.splitlines(keepends=True),
            fromfile=f"{workflow.path} (committed)", tofile=f"{source} (now)"))
        drifted.append(Drift(path=workflow.path, diff=diff))

    return Report(agreed=tuple(agreed), drifted=tuple(drifted), declined=tuple(declined),
                  unmanaged=unmanaged(workflows, root), absent=tuple(absent))


def unmanaged(workflows: Sequence[Workflow], root: Path) -> tuple[str, ...]:
    """Every file in the workflows directory that no entry names.

    THE CHECK si#40 asks for, and the one nothing in this family of projects has had. A workflow that
    stopped being generated, a file left behind by a rename, a `.gitlab-ci.yml` that three assertions
    still ran against months after anything executed it: all of them look, from the directory, exactly
    like a file somebody maintains. Naming it costs one manifest line - an `exception:` - and until somebody
    spends it, the file is reported.

    A missing directory yields nothing rather than raising: a product may legitimately declare only
    hand-written workflows it has not written yet, and that is not this function's complaint to make.
    """
    directory = root / DIRECTORY
    if not directory.is_dir():
        return ()
    declared = {workflow.path for workflow in workflows}
    found = sorted({path.relative_to(root).as_posix()
                    for pattern in EXTENSIONS for path in directory.glob(pattern)})
    return tuple(path for path in found if path not in declared)
