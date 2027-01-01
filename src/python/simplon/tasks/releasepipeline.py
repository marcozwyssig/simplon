"""The dispatch release workflow of a product, derived through the firn workflow model (si#862).

The release counterpart of `cipipeline`: `derive` decides the release job from the release aggregate and builds
it as the generated model (`simplon.model.workflowschema`), and `to_workflow` turns that model into the
`workflowgen.Workflow` the renderer writes. Until si#862 the job was assembled from `workflowgen`'s own
dataclasses (`workflowgen._release`), the one derived job the model did not describe; the rendered release.yml
is byte-identical across the move (`test_release_workflow.py`).

WHAT A RELEASE DERIVES, and why the product writes none of it (si#490). A release is started by dispatch with the
version typed and a dry run by default (si#463 D2); the version reaches a script only through the job's `env:` and
a command only as `"$RELEASE_VERSION"` (si#488), never as `${{ inputs.* }}` inside a `run:` line. The ORDER is the
aggregate's: `plan_for` already returns it in the one order rule 8 accepts (si#489), so nothing here orders
anything.

WHAT THE PRODUCT STILL SAYS, AND WHERE (si#862). The release is the ReleaseTask's: one aggregate under
`ci: release:` that `produces: { release: <artifact> }` derives release.yml, and its `ci: { runner:, emulates:,
timeout_minutes: }` say the job's machine, emulation and time limit, as the same keys do on a CI leaf. The
`workflows: release:` entry no longer names the aggregate (`workflowgen._refuse_retired_keys`): it adds jobs that
land beside the derived `release` job, with the workflow's `permissions:`, `env:` and `note:`, and its
`exception:` without jobs switches the derivation off (si#864). PyPI's Trusted Publishing is bound to the file name release.yml, which is
why the added jobs land in this file and not in one of their own.

THE PROMOTIONS (si#916, Marco 2026-12-08, option 1). A task of the release group whose command publishes, that the
aggregate does not plan and no declared job runs, gets a job of its own named after it (`promotions`): `needs:` from
the artefact edges, `permissions:` from the catalogue (`artifactschema.PERMISSIONS`), a rehearsal with `--dry-run`
where the body takes it. Its `env: pass:` secrets are checked in the `release` job, before the tag is cut. One that
declares `unattended: false` gets no job; the `release` job's note names it (`left_to_a_person`). Slice 2 (Marco,
2026-12-08): a producer that consumes a promotion's output runs in the job of the promotion that consumes it, before
its step (`placed`); the parameters a rehearsal and a real run bind differently are the kernel's (`BRANCHED`);
`release:pypi` gets the upload step and the `pypi` environment (`UPLOADS`, `ENVIRONMENTS`); and `docs` waits for
every job that writes a `published` artefact.

THE WEBSITE, WHEN `website: { pages: release, by: <command> }` SAYS SO (si#862). Two more jobs, `docs` and `pages`,
carry si#851's boundary: `docs` builds the site with the named command and uploads it as its LAST step, and `pages`
deploys it in a job of its own. The switch is explicit (`site.pages`), because a `website:` alone is also firn's,
with no Pages, and biz-cockpit's, served from another repository.
"""
from __future__ import annotations

import json
import posixpath
import re
import shlex
import textwrap
from collections.abc import Mapping, Sequence, Set
from dataclasses import replace
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, NamedTuple

from simplon.adapters import githubpackages, pins
from simplon.adapters.github import CI_EVENTS, CI_WORKFLOW
from simplon.manifest import artifactsection, deployment, handoffs, runners, signatures, sources, vsixregistry
from simplon.manifest import load as manifest_load
from simplon.manifest.load import Manifest
from simplon.model import artifactschema, work, workflowschema
from simplon.model.work import AggregateTask, CiMatrix, CiRelease, EnvValue, ReleaseTask, Task
from simplon.tasks import cachehandoff, cipipeline, handoff, homebrewbinary, hostnative, image, releasefiles, runreport, site, taskgen
from simplon.tasks import vsix, workflowgen
from simplon.tasks import release as release_task
from simplon.tasks.build_site import BuildSite

if TYPE_CHECKING:
    from simplon.tasks import automerge

#: The kernel steps of the release job, in the model as `Step.kernel_step` and written by `to_workflow`.
PASS_SECRETS_CHECK = "pass-secrets-check"
EMULATION = "emulation"
PROVISION = "provision"
RELEASE_CUT = "release-cut"
RELEASE_STAMP = "release-stamp"
DRY_RUN_TAIL = "dry-run-tail"
REPORT = "report"
#: The last job of a release whose tests run in several jobs (si#450).
REPORT_JOB_NOTE = """si#450: one report for this release. Its tests run in several jobs, so each hands its results on and this
job, after all of them and also when one is red, renders one report by level. Nothing waits for it: what is published
was decided by the jobs before it."""
#: si#862: the kernel steps of the derived `docs` and `pages` jobs.
RELEASE_ON_ORIGIN = "release-on-origin"
PAGES_UPLOAD = "pages-upload"
PAGES_CONFIGURE = "pages-configure"
PAGES_DEPLOY = "pages-deploy"

#: si#686: the `commit` job's limit: a fetch and a few API questions.
COMMIT_TIMEOUT_MINUTES = 10

COMMIT_JOB_NOTE = """si#686: the commit the release is cut from, fixed here first and once (si#1170's step, `COMMIT_NOTE`
below), because this release builds on more than one machine: each host job checks out what this job fixed, and
the `release` job's own commit step takes it where the dispatch named none, so every binary comes from one
commit. No launcher runs here."""
HOST_JOB_NOTE = """si#686: `{words}`'s members, on {kind}: GitHub-hosted, billed per minute, with no docker. The
commit is the `commit` job's, the tag is cut and the version stamped in this checkout as the release job does,
and what the members produce is handed to the `release` job, which attaches it: nothing here publishes. The release
job needs this one, so a release whose job here does not succeed, or never gets a machine, publishes nothing."""

#: si#1261 (Marco, 2026-12-19): the job after the host jobs that compares their advisory `test:host-gradle` records, the
#: kernel step in each host job that hands a record on to it, and the one in the job that compares. The record crosses
#: under a prefix, its host job and its artifact's name (`_advisory_name`), so it never meets a hand-off of the same
#: artifact (`handoff.plan`) nor the same record of another host job.
ACROSS_CELLS_JOB = "advisory-across-cells"
ADVISORY_UPLOAD = "advisory-upload"
ADVISORY_COMPARE = "advisory-compare"
ADVISORY_PREFIX = "simplon-advisory-"
#: Where the comparison job downloads each record, under its workspace (it takes no checkout).
ADVISORY_DIR = "simplon-advisory"
#: The upload's parameters: the record's path, and the `target:` it is compared under.
RECORD_PARAM = "path"
TARGET_PARAM = "target"
#: A download and a short python script; a comparison that hangs is no verdict.
ACROSS_CELLS_TIMEOUT_MINUTES = 10
ACROSS_CELLS_RUNNER = "github-ubuntu"

ACROSS_CELLS_NOTE = """si#1261: the advisory `test:host-gradle` members of the host jobs, compared per `target:` across
their cells: every test case that fails on some cells and passes on others, every case one record holds and another
does not, and every cell whose record is missing or did not run, said as such and never as passed. It runs after the
host jobs whatever they did (`always()`), on ubuntu-latest with no checkout: python reads the records the host jobs
handed on, and nothing else. Nothing needs this job and its script never fails: like the members it reads, it reports and
decides nothing. So a red of the job itself, where GitHub never starts it, does not count for the run
(`continue-on-error`, si#1471). Only release.yml holds every cell in one run; each host aggregate's own CI file holds one, so CI
compares nothing (reopened when an advisory member sits in a `ci: platforms:` matrix)."""
ADVISORY_UPLOAD_NOTE = """si#1261: what `{words}` recorded, handed on whatever it did (`always()`) to the
`{job}` job, which compares it with the other cells' records. No record is no file here and said there, never an
error here, and a failed upload (`continue-on-error`) never turns this job red: the member is advisory, and the release
waits for this job."""

#: si#789: the job that runs the release's producers once more, on the tag (design 4.3).
ARTIFACTS_JOB = "artifacts"
#: si#1321: `ci: native:` as buildx spells a platform -> the platform cell whose GitHub-hosted machine is that platform.
#: A machine with docker, so Linux alone. Prices and availability were read on 2026-12-27; the design holds them.
NATIVE_CELLS: Mapping[str, str] = {"linux/amd64": "linux-x64", "linux/arm64": "linux-arm64"}


def native_job(platform: str, beside: str = ARTIFACTS_JOB) -> str:
    """The name of the job that runs for `platform` what the job `beside` would have run (si#1321): the producers on the
    tag, or, beside `release`, what the release aggregate itself plans."""
    return f"{beside}-{platform.replace('/', '-')}"



#: si#686: where a release has members on a machine of their own (`hosted`), the commit is fixed in a job of its own
#: first, so the host jobs and `release` build the same commit: the release job's own commit step names the commit
#: this job fixed when the dispatch named none (`COMMIT_FROM_JOB`).
COMMIT_JOB = "commit"
COMMIT_FROM_JOB = "from_job"

#: si#1064: the phase of `ci:` whose publishing commands a release promotes, as the loader reads it (`load._task`).
RELEASE_PHASE = "release"

#: si#916: the parameter a promotion job's rehearsal step sets, where the command's body takes it.
DRY_RUN_PARAM = "dry_run"

#: si#916 (Marco, 2026-12-08, decision 3): the parameters a promotion job binds per branch, a generalisation of
#: `DRY_RUN_PARAM`: command -> parameter -> (the rehearsal's value, the real run's). Bound where the body takes the
#: parameter and `with:` does not pin it; the step then runs twice, once under each switch. The catalogue's
#: interface stays as it is: `source` and `online` have no default there because the two runs are two checks.
BRANCHED: Mapping[str, Mapping[str, tuple[str, str]]] = {
    "build:homebrew-formula": {"source": ("local", "pypi")},
    "test:homebrew-formula": {"online": ("false", "true")},
}

#: si#1183: the release job's own branching, narrower than `BRANCHED`: a leaf that reads what an EARLIER leaf of the
#: plan publishes, and so reads nothing on a rehearsal, which skips the publish. command -> (parameter, the rehearsal's
#: value, the real run's). `build:image-file` handed the version reads the registry (`imagefile.SOURCE_REGISTRY`), and
#: on a rehearsal the build this job made under the version (`imagefile.SOURCE_LOCAL`), the bytes the push would send.
#: Bound where the body takes the parameter, `with:` pins neither it nor `tag`, and a `release:image` before it in the
#: plan consumes the image it consumes; the leaf then runs once under each switch.
REHEARSED_FROM_THE_BUILD: Mapping[str, tuple[str, str, str]] = {
    "build:image-file": ("source", "local", "registry"),
}
#: The publishing command whose skip on a rehearsal `REHEARSED_FROM_THE_BUILD` answers, and the port both consume.
PUBLISHER_AND_PORT = ("release:image", "image")

#: si#916 (Marco, 2026-12-08, decision 1): a promotion whose upload is a kernel step after its body, on a real run
#: only, and the GitHub environment its job runs in. PyPI's Trusted Publishing binds the publisher to the
#: workflow file, the environment and an OIDC token, so the upload is the pypa action and the environment a
#: kernel constant, never a manifest key.
PYPI_UPLOAD = "pypi-upload"
UPLOADS: Mapping[str, str] = {"release:pypi": PYPI_UPLOAD}
PYPI_ENVIRONMENT = "pypi"
ENVIRONMENTS: Mapping[str, str] = {"release:pypi": PYPI_ENVIRONMENT}
#: The action the old hand-written `publish` job used.
PYPI_PUBLISH_ACTION = pins.action("pypa/gh-action-pypi-publish")
#: The upload step's one parameter: the directory the consumed `wheel` artifact declares.
PACKAGES_PARAM = "packages-dir"
#: The port of `release:pypi` whose artifact's path the upload publishes.
WHEEL_PORT = "wheel"
#: si#916 (decision 6): the kind whose producers the `docs` job waits for.
PUBLISHED_KIND = "published"

#: si#862: the two jobs `website: { pages: release }` derives, and the deploy's environment and queue.
DOCS_JOB = "docs"
PAGES_JOB = "pages"
PAGES_ENVIRONMENT = "github-pages"
#: si#995: the workflow `website: pages: push` derives, and the `workflows:` key that would switch it off.
PAGES_KEY = "pages"
#: One deploy at a time per repository, never cancelled: Pages has one site, whatever workflow deploys it.
PAGES_CONCURRENCY = "pages"
DEPLOYMENT_ID = "deployment"
#: The upload's one parameter: the directory `site.declared` builds the site into.
PATH_PARAM = "path"

#: si#786: the last job of a release beside a rollout, its kernel step and that step's one parameter, the rollout's
#: workflow file.
ROLLOUT_JOB = "rollout"
ROLLOUT_DISPATCH = "rollout-dispatch"
WORKFLOW_PARAM = "workflow"
#: One API call per rollout; a dispatch that hangs is no verdict. The reap step's bound (`workflowgen`), for the
#: same reason: a short step that must end.
ROLLOUT_TIMEOUT_MINUTES = 5

#: si#1223: the job of a release that starts pages.yml once the release has published what the site includes, its
#: kernel steps - the dispatch, and the word on an include this release leaves where it is - and the latter's
#: parameter. Its limit is the rollout's, for the same reason.
REFRESH_JOB = "refresh-pages"
REFRESH_DISPATCH = "refresh-pages-dispatch"
REFRESH_NOTHING = "refresh-pages-nothing"
UNMOVED_PARAM = "unmoved"
#: si#1223, si#1320: the command that pushes what `website: include:` fetches, and the port that names it.
INCLUDE_PUBLISHER, INCLUDE_PORT = "release:artifact", "directory"

#: F5 (si#992, Marco, 2026-12-08): one kernel step per command `ci: prepare:` names, in every derived job that runs
#: a command, and the step's one parameter, the command words. Not in a host job (`_host_job`): a platform cell runs
#: none of them (si#1247, `cipipeline.UNPREPARED_NOTE`).
PREPARE = "prepare"
PREPARE_PARAM = "command"

#: The dry-run tail's one parameter: the path of the notes the release would have published, if a leaf writes any.
NOTES_PARAM = "notes"

_DRY_RUN = workflowgen.DRY_RUN_IF
_NOT_DRY_RUN = workflowgen.REAL_RUN_IF
_GITHUB_TOKEN = "GITHUB_TOKEN"
#: The dispatch's version, in the `env:` of every derived job that reads it (si#488: never `${{ inputs.* }}` in `run:`).
_VERSION_ENV = workflowschema.RunnerEnv(env_name=workflowgen.RELEASE_ENV, env_value="${{ inputs.version }}")
_SECRET = "${{{{ secrets.{name} }}}}"

#: The dispatch a release is started by (si#490): the version, exactly as its tag will be, and a rehearsal switch
#: that defaults to rehearsing.
TRIGGER = workflowschema.Trigger(event="dispatch", dispatch_input=(
    workflowschema.DispatchInput(input_name="version", description="The version to release, exactly as its tag "
                                 "will be: vX.Y.Z", input_type="string", required=True),
    workflowschema.DispatchInput(input_name="dry_run", description="Rehearse: build and check everything, publish "
                                 "nothing", input_type="boolean", required=True, default_value="true"),
    # si#1170: the commit the release is cut from, fixed before anything else runs.
    workflowschema.DispatchInput(input_name="commit", description="The commit to release (its sha); empty: the "
                                 "newest commit with a green ci.yml run on the default branch for vX.Y.0, on "
                                 "release/vX.Y for a patch", input_type="string", required=False)))

#: si#1170 (Marco, 2026-12-13, binding for every product, no manifest key): the release job's first step fixes the
#: commit the release is cut from and checks it out, and every later job checks out the commit it hands on, so
#: check, build, tag and every artifact come from that commit and never from the default branch's moving tip.
RELEASE_COMMIT = "release-commit"
#: The step's id and the release job's output that hands the commit on.
COMMIT_OUTPUT = "commit"
#: What every later job's checkout takes (`Job.checkout_ref`).
COMMIT_REF = f"${{{{ needs.{workflowgen.RELEASE_JOB}.outputs.{COMMIT_OUTPUT} }}}}"
#: si#686: what a host job's checkout takes, and the release job's commit step where the dispatch named none.
HOST_COMMIT = f"needs.{COMMIT_JOB}.outputs.{COMMIT_OUTPUT}"
HOST_COMMIT_REF = f"${{{{ {HOST_COMMIT} }}}}"
COMMIT_ENV = "RELEASE_COMMIT"
DEFAULT_BRANCH_ENV = "RELEASE_DEFAULT_BRANCH"
#: si#1170 decision 8: the token `release tag` pushes with, `app` or `github` - the commit step lets a commit whose
#: workflows differ from the default branch's through only for `app` (its token has `workflows`).
TAG_TOKEN_ENV = release_task.TAG_TOKEN_ENV
#: The commit step's parameter that says the job decides it (`RELEASE_APP` is in the job).
TAG_TOKEN_PARAM = "tag_token"
#: The command whose push the App token carries.
TAG_COMMAND = "release:tag"
#: si#1170 decision 8 (Marco, 2026-12-13): kernel steps of every derived release job that cuts a tag, nothing
#: declared - `RELEASE_APP` asks whether this repository holds the App's two secrets, `RELEASE_APP_TOKEN` mints the
#: token right before `release tag` when it does.
RELEASE_APP = "release-app"
RELEASE_APP_TOKEN = "release-app-token"
APP_PREFIX_ID = "app-prefix"
APP_ID = "app"
APP_TOKEN_ID = "app-token-tag"
#: The secret names, read at run time: the prefix is the repository's name (`workflowgen.secret_prefix`), which the
#: manifest does not carry. GitHub accepts a computed index into `secrets` in `env:` and `with:` (measured on a
#: scratch repository for si#1170, runs 49150333918 and 49150878839), though never in `if:` (the dispatch is refused:
#: "Unrecognized named-value: 'secrets'"), so presence travels as a step output. The second run also measured a
#: broken key: the mint step is red and the step after it skipped.
APP_CLIENT = "${{ secrets[format('{0}_CLIENT_ID', steps.app-prefix.outputs.prefix)] }}"
APP_KEY = "${{ secrets[format('{0}_APP_KEY', steps.app-prefix.outputs.prefix)] }}"
#: The prefix in shell, `workflowgen.secret_prefix`'s rule (held equal by a test).
APP_PREFIX_SHELL = "prefix=\"$(printf '%s' \"${GITHUB_REPOSITORY#*/}\" | tr -c 'A-Za-z0-9' '_' | tr 'a-z' 'A-Z')\"\n"

APP_NOTE = """si#1170 decision 8 (Marco, 2026-12-13, the kernel's default, nothing in the manifest): `release tag`
pushes the tag and release/vX.Y with a GitHub App token where this repository holds the secrets
<PREFIX>_CLIENT_ID and <PREFIX>_APP_KEY (PREFIX: the repository's name, as `token: app` names its secrets),
because GitHub refuses the run's token every tag and branch at a commit whose workflows differ from the
default branch's. Both absent: the run's GITHUB_TOKEN, as before - an absent App is absent, never faked. One
of the two alone is a broken setup, and red here. `secrets.X != ''` hands this step true or false, never the
value; it runs on a dry run too."""

APP_TOKEN_NOTE = """si#1170 decision 8: the App token for `release tag`, for this repository alone, with contents: write
and workflows: write - only here; the tap's token keeps contents. It runs only when both secrets are set, and a
failed mint is red: the push never falls back to the run's token behind a broken secret."""
#: How many commits of the branch the release is cut from are looked at for a green run, newest first.
COMMIT_DEPTH = 100

COMMIT_NOTE = """si#1170: the release is cut from ONE commit, fixed here before anything else runs, and the
default branch's tip is never asked again. The dispatch's `commit:` names it; else it is the commit origin's
tag of this version already names (a re-run finishes that release); else the newest commit, on the branch's
first-parent line, with a green ci.yml run started by a push or a dispatch - on the default branch for vX.Y.0,
on the line's branch `release/vX.Y` (or the default branch) for a patch. It is checked out here, before the
launcher is provisioned, and handed to every later job's checkout through this job's output `commit`, so a
merge to the default branch while the release runs changes nothing. `release check` then rules on it. A named
commit the branch it is cut from does not carry is refused here, before any of its code runs: the launcher and
`release check` come from the checkout, as they came from the run's own commit before. So is a commit whose
.github/workflows differs from the default branch's: GitHub refuses the run's token every tag and branch at such a
commit (measured for si#1170), so the release could never be tagged - unless the repository holds the GitHub
App's secrets, whose token has `workflows` (decision 8, `APP_NOTE`): then it is said as a notice. A skipped newer
commit without a green run is said as a warning."""


#: si#1193 (Marco, 2026-12-14, binding for every product, no manifest key): only the newest line publishes "latest".
#: The release job decides once, from the tags on origin, whether this version is the highest release version, and
#: hands that to what moves a "latest" pointer: such a job is skipped for an older line's patch, and a step that
#: publishes a versioned thing beside a pointer is told through `NEWEST_ENV` and leaves the pointer alone.
RELEASE_NEWEST = "release-newest"
#: The step's id and the release job's output that hands the decision on: `true` or `false`, never empty.
NEWEST_OUTPUT = "newest"
#: The decision as a job's `if:` reads it.
NEWEST_IN_JOB = f"needs.{workflowgen.RELEASE_JOB}.outputs.{NEWEST_OUTPUT} == 'true'"
#: The decision asked again in the same job (`_asked_again`), as a step's `if:` reads it.
NEWEST_IN_STEP = f"steps.{NEWEST_OUTPUT}.outputs.{NEWEST_OUTPUT} == 'true'"
#: ... and as `pages` reads it off `docs`.
NEWEST_IN_DOCS = f"needs.{DOCS_JOB}.outputs.{NEWEST_OUTPUT} == 'true'"
#: The newest step's parameter: what it says is skipped, one line each. The step without it asks again.
MOVERS_PARAM = "movers"
NEWEST_ENV = release_task.NEWEST_ENV
#: The commands whose whole job, or step, moves a "latest" pointer and publishes nothing versioned: the tap's formula is
#: the one `brew install` takes, and the pin pull request moves the product's pin. The website (`docs`, `pages`) is
#: the third, decided where it is derived.
MOVES_LATEST: Mapping[str, str] = {"release:homebrew-tap": "the Homebrew formula",
                                   "release:pin-pr": "the image pin"}
#: The commands that publish a versioned thing and, beside it, a pointer: they run on every release and are handed
#: `NEWEST_ENV`. `release:image` and `release:artifact` (si#1163) set their `also:` tags (constant names, so each is a
#: pointer every release moves) only when newest; `release:github-publish` marks the GitHub Release "Latest" only when
#: newest.
HANDS_NEWEST: Mapping[str, str] = {**dict.fromkeys(release_task.TAKES_ALSO, "sets no `also:` tag"),
                                   "release:github-publish": "marks no GitHub Release Latest"}

NEWEST_NOTE = """si#1193 (Marco, 2026-12-14, nothing in the manifest): only the newest line publishes "latest".
This decides once whether the version is the highest release version on origin - a patch of an older line,
cut from release/vX.Y after a newer line's release, is not - and hands it on as this job's output `newest`.
Asked of origin (`git ls-remote --tags`) with the run's token; a listing that fails is red, never "newest".
Not newest: the versioned artifacts still publish, and what moves a latest pointer does not, said here, in
the log and in the run's summary. A job declared under `workflows: release:` is not gated (a stated limit,
how/releasing.md):
{movers}"""


NEWEST_AGAIN_NOTE = """si#1322: asked again. "Re-run failed jobs" keeps the answer the `release` job gave in the first
attempt, and a newer release may be out since. Then the job says so, moves nothing and stays green, because the
versioned artifacts are right. A listing that fails is red."""

#: The newest step's environment variable that carries what is skipped, so no product word is read by the shell.
MOVERS_ENV = "RELEASE_LATEST_MOVERS"


def _newest_script(*, again: bool = False) -> str:
    """si#1193: the release job's step that decides whether the version is the newest release (`NEWEST_NOTE`). Every
    input reaches the shell through `env:` (si#488), what is skipped too (`MOVERS_ENV`); the token reaches git through
    its `GIT_CONFIG_*` environment, as `gitops.remote_auth` hands it, never through argv. A failed listing is red:
    "could not ask" is not "newest". `again` (si#1322) is the same question in a later job, which `_asked_again` puts
    there: only a changed answer is worth a line in the summary."""
    if again:
        yes = '  echo "$RELEASE_VERSION is still the newest release: origin has no higher version tag"\n'
        said = ("$RELEASE_VERSION was the newest release when the release job decided it, and origin has $above since, so "
                "this job moves nothing that names the newest release (si#1322)")
        no = (f'  said="{said}"\n'
              '  echo "::warning::$said"\n'
              '  echo "- **newest**: $said" >> "$GITHUB_STEP_SUMMARY"\n')
    else:
        yes = ('  echo "$RELEASE_VERSION is the newest release: origin has no higher version tag, so what moves a latest '
               'pointer runs"\n'
               '  echo "- **newest**: $RELEASE_VERSION is the newest release, so what moves a latest pointer runs" >> '
               '"$GITHUB_STEP_SUMMARY"\n')
        no = ('  echo "::notice::$RELEASE_VERSION is not the newest release - origin has $above - so only the newest line '
              'publishes latest (si#1193): its versioned artifacts publish, and what moves a latest pointer does not: '
              f'${MOVERS_ENV}"\n'
              '  echo "- **newest**: $RELEASE_VERSION is not the newest release (origin has \\`$above\\`), so what moves a '
              f'latest pointer does not (si#1193): ${MOVERS_ENV}" >> "$GITHUB_STEP_SUMMARY"\n')
    return (
        "pattern='^v(0|[1-9][0-9]*)\\.(0|[1-9][0-9]*)\\.(0|[1-9][0-9]*)$'\n"
        'if [[ ! "$RELEASE_VERSION" =~ $pattern ]]; then\n'
        '  echo "::error::\'$RELEASE_VERSION\' is not a release version (vX.Y.Z), so whether it is the newest has no '
        'answer"\n'
        "  exit 1\n"
        "fi\n"
        'a="${BASH_REMATCH[1]}"; b="${BASH_REMATCH[2]}"; c="${BASH_REMATCH[3]}"\n'
        # security review: the token reaches git through EXPORTED variables, in a subshell, and is masked first - never
        # as an argument (`env X=...`, `git -c`), which any process on a shared runner reads from /proc/<pid>/cmdline.
        # The checkout keeps no credential (`persist-credentials: false`, si#622), so the step hands it over itself.
        'server="${GITHUB_SERVER_URL:-https://github.com}"\n'
        'if ! listed="$(\n'
        "  export GIT_TERMINAL_PROMPT=0\n"
        '  if [ -n "${GH_TOKEN:-}" ]; then\n'
        "    basic=\"$(printf 'x-access-token:%s' \"$GH_TOKEN\" | base64 | tr -d '\\n')\"\n"
        '    echo "::add-mask::$basic" >&2\n'
        '    export GIT_CONFIG_COUNT=2 GIT_CONFIG_KEY_0="http.$server/.extraheader" GIT_CONFIG_VALUE_0= '
        'GIT_CONFIG_KEY_1="http.$server/.extraheader"\n'
        '    export GIT_CONFIG_VALUE_1="AUTHORIZATION: basic $basic"\n'
        "  fi\n"
        "  git ls-remote --tags --refs origin\n"
        ')"; then\n'
        '  echo "::error::could not list the tags on origin, so whether $RELEASE_VERSION is the newest release has no '
        'answer, and none is assumed: nothing that moves a latest pointer may run on a guess (si#1193). '
        f'{"Re-run this job" if again else "Start the release again"}"\n'
        "  exit 1\n"
        "fi\n"
        'above=""\n'
        "while IFS=$'\\t' read -r _ ref; do\n"
        '  tag="${ref#refs/tags/}"\n'
        '  [[ "$tag" =~ $pattern ]] || continue\n'
        '  x="${BASH_REMATCH[1]}"; y="${BASH_REMATCH[2]}"; z="${BASH_REMATCH[3]}"\n'
        "  if (( x > a || (x == a && (y > b || (y == b && z > c))) )); then\n"
        '    above="$(printf \'%s\\n\' $above "$tag" | sort -V | tail -n 1)"\n'
        "  fi\n"
        'done <<< "$listed"\n'
        'if [ -z "$above" ]; then\n'
        f'  echo "{NEWEST_OUTPUT}=true" >> "$GITHUB_OUTPUT"\n'
        f"{yes}"
        "else\n"
        f'  echo "{NEWEST_OUTPUT}=false" >> "$GITHUB_OUTPUT"\n'
        f"{no}"
        "fi\n")


def _with_newest(condition: str, newest: str) -> str:
    """`condition` (a step's `${{ }}` expression, or "") and `newest` both."""
    inner = condition.removeprefix("${{").removesuffix("}}").strip()
    return f"${{{{ {inner} && {newest} }}}}" if inner else f"${{{{ {newest} }}}}"


def _command_of_step(step: workflowschema.Step) -> str:
    """The catalogue command `step` runs, "" for a kernel step or for a line that is no task."""
    return (step.task.command or "") if isinstance(step.task, Task) else ""


def _hands_newest(step: workflowschema.Step) -> bool:
    """Whether `step` publishes a versioned thing beside a pointer (`HANDS_NEWEST`): a command that takes
    `also:` only with it."""
    task = step.task
    if not isinstance(task, Task) or task.command not in HANDS_NEWEST:
        return False
    return task.command not in release_task.TAKES_ALSO or bool(task.with_.get("also"))


def _moves_latest(step: workflowschema.Step) -> bool:
    return _command_of_step(step) in MOVES_LATEST


def _asked_again(job: workflowschema.Job) -> workflowschema.Job:
    """si#1322: `job`, which GitHub starts only where `release` said "newest", with the question asked again and what
    moves a pointer in it under the new answer: a `MOVES_LATEST` step (its rehearsal moves nothing), and in `docs` the build, its warning and the
    upload. Asked right after the tag is checked, before a step of the product runs."""
    moving = ({PAGES_UPLOAD, REFRESH_NOTHING} if job.key == DOCS_JOB else set())
    steps = [replace(step, condition=_with_newest(step.condition, NEWEST_IN_STEP))
             if (_moves_latest(step) and step.condition != _DRY_RUN) or step.kernel_step in moving or (job.key == DOCS_JOB and step.task is not None)
             else step for step in job.step]
    at = next(index for index, step in enumerate(steps) if step.kernel_step == RELEASE_ON_ORIGIN) + 1
    steps.insert(at, workflowschema.Step(kernel_step=RELEASE_NEWEST, step_id=NEWEST_OUTPUT))
    return replace(job, step=tuple(steps))


def _newest_handed(release: workflowschema.Job, later: Sequence[workflowschema.Job]
                   ) -> tuple[workflowschema.Job, tuple[workflowschema.Job, ...]]:
    """si#1193: `release` and the jobs after it with the decision handed on, and nothing changed where nothing moves a
    latest pointer (no step then, so a release with nothing to protect asks origin nothing more).

    A later job that runs a `MOVES_LATEST` command, `docs` (whose `pages` needs it, and is skipped with it) and
    `REFRESH_JOB` (si#1223), which starts pages.yml, get
    `if: needs.release.outputs.newest == 'true'` beside its own condition; such a step in `release` gets it in its own
    `if:`. A `HANDS_NEWEST` step gets `NEWEST_ENV` in its `env:`.

    si#1322: a later job may run long after the decision ("Re-run failed jobs"), so it asks again: the command does where
    it is handed "true" (`release.newest`), and a gated job in a step of its own (`_asked_again`). Two jobs do not.
    `REFRESH_JOB` moves no pointer: pages.yml builds the default branch with what the included tags name by then. And
    `pages` follows `docs`, so its own re-run alone keeps the answer `docs` got. Neither has a checkout, and in a
    private repository listing its tags takes `contents: read`, which neither has."""
    movers: list[str] = []

    def handed(step: workflowschema.Step, value: str, where: str) -> workflowschema.Step:
        if _moves_latest(step):
            movers.append(f"'{step.command_words}' in `{where}` is skipped ({MOVES_LATEST[_command_of_step(step)]})")
            return replace(step, condition=_with_newest(step.condition, NEWEST_IN_STEP))
        if _hands_newest(step):
            movers.append(f"'{step.command_words}' in `{where}` {HANDS_NEWEST[_command_of_step(step)]}")
            return replace(step, env=(*step.env, workflowschema.RunnerEnv(env_name=NEWEST_ENV, env_value=value)))
        return step

    in_job = f"${{{{ needs.{workflowgen.RELEASE_JOB}.outputs.{NEWEST_OUTPUT} }}}}"
    jobs: list[workflowschema.Job] = []
    for job in later:
        moving = [step for step in job.step if _moves_latest(step)]
        if job.key in (DOCS_JOB, REFRESH_JOB) or moving:
            why = "the website" if job.key in (DOCS_JOB, REFRESH_JOB) else ", ".join(
                dict.fromkeys(MOVES_LATEST[_command_of_step(step)] for step in moving))
            movers.append(f"`{job.key}`" + (f" and `{PAGES_JOB}` are" if job.key == DOCS_JOB else " is")
                          + f" skipped ({why})")
            job = job if job.key == REFRESH_JOB else _asked_again(job)
            jobs.append(replace(job, condition=_with_newest(job.condition, NEWEST_IN_JOB)
                                if job.condition.startswith("${{") else
                                f"{job.condition} && {NEWEST_IN_JOB}" if job.condition else NEWEST_IN_JOB))
        elif job.key == PAGES_JOB:
            jobs.append(replace(job, condition=NEWEST_IN_DOCS))
        else:
            jobs.append(replace(job, step=tuple(handed(step, in_job, job.key) for step in job.step)))
    steps = [handed(step, f"${{{{ steps.{NEWEST_OUTPUT}.outputs.{NEWEST_OUTPUT} }}}}", release.key)
             for step in release.step]
    if not movers:
        return release, tuple(later)
    at = next(index for index, step in enumerate(steps) if step.kernel_step == RELEASE_COMMIT) + 1
    steps.insert(at, workflowschema.Step(kernel_step=RELEASE_NEWEST, step_id=NEWEST_OUTPUT, params=tuple(
        workflowschema.StepParam(param_name=MOVERS_PARAM, param_value=mover) for mover in movers)))
    return replace(release, step=tuple(steps)), tuple(jobs)


def _app_script() -> str:
    """si#1170 decision 8: `app` when both secrets are set, `github` when neither is, red for one alone (`APP_NOTE`)."""
    return ('if [ "$SET_CLIENT_ID" = true ] && [ "$SET_APP_KEY" = true ]; then\n'
            '  echo "token=app" >> "$GITHUB_OUTPUT"\n'
            '  echo "${PREFIX}_CLIENT_ID and ${PREFIX}_APP_KEY are set: release tag pushes with the GitHub App token"\n'
            'elif [ "$SET_CLIENT_ID" != true ] && [ "$SET_APP_KEY" != true ]; then\n'
            '  echo "token=github" >> "$GITHUB_OUTPUT"\n'
            '  echo "no ${PREFIX}_CLIENT_ID and no ${PREFIX}_APP_KEY: release tag pushes with the run\'s GITHUB_TOKEN '
            '(si#1170)"\n'
            'else\n'
            '  echo "::error::only one of ${PREFIX}_CLIENT_ID and ${PREFIX}_APP_KEY is set in this repository\'s Actions '
            'secrets, so the GitHub App that cuts the tag can mint no token - store both (the App\'s client id and a '
            'private key), or remove both to release with the run\'s GITHUB_TOKEN (si#1170)"\n'
            '  exit 1\n'
            'fi\n')


def _commit_script() -> str:
    """si#1170: the release job's step that fixes the commit and checks it out (`COMMIT_NOTE`). Every input reaches
    the shell through `env:` (si#488). A question GitHub did not answer is red and says so: "could not ask" is not
    "no green run", and no commit is guessed."""
    events = " ".join(CI_EVENTS)
    said = " or a ".join(CI_EVENTS)
    return (
        "pattern='^v(0|[1-9][0-9]*)\\.(0|[1-9][0-9]*)\\.(0|[1-9][0-9]*)$'\n"
        'if [[ ! "$RELEASE_VERSION" =~ $pattern ]]; then\n'
        '  echo "::error::\'$RELEASE_VERSION\' is not a release version - a release started from the button is '
        'spelled vX.Y.Z (no leading zero, no suffix). Nothing was chosen or cut"\n'
        "  exit 1\n"
        "fi\n"
        'line="release/v${BASH_REMATCH[1]}.${BASH_REMATCH[2]}"\n'
        f'if [ "${{BASH_REMATCH[3]}}" = 0 ]; then source="${DEFAULT_BRANCH_ENV}"; else source="$line"; fi\n'
        'if ! git rev-parse -q --verify "refs/remotes/origin/$source^{commit}" >/dev/null; then\n'
        '  echo "::error::origin has no branch $source, which $RELEASE_VERSION is cut from (si#1170). A patch is cut '
        "from its line's branch, which the line's .0 release creates; for a line released before that, push the "
        "branch at the line's newest release tag, pick the fixes onto it, let ci.yml go green there, then start the "
        'release again"\n'
        "  exit 1\n"
        "fi\n"
        'tagged="$(git rev-parse -q --verify "refs/tags/$RELEASE_VERSION^{commit}" || true)"\n'
        'skipped=""\n'
        f'if [ -n "${COMMIT_ENV}" ]; then\n'
        f'  if [[ ! "${COMMIT_ENV}" =~ ^[0-9a-fA-F]{{7,40}}$ ]]; then\n'
        f'    echo "::error::commit: \'${COMMIT_ENV}\' is not a commit sha (7 to 40 hex digits)"\n'
        "    exit 1\n"
        "  fi\n"
        f'  if ! sha="$(git rev-parse -q --verify "${COMMIT_ENV}^{{commit}}")"; then\n'
        f'    echo "::error::commit: ${COMMIT_ENV} is no commit origin\'s branches carry"\n'
        "    exit 1\n"
        "  fi\n"
        '  how="the commit the dispatch named"\n'
        'elif [ -n "$tagged" ]; then\n'
        '  sha="$tagged"\n'
        '  how="the commit origin\'s $RELEASE_VERSION already names, so this run finishes that release"\n'
        "else\n"
        '  green=""\n'
        f'  for branch in $(printf \'%s\\n\' "$source" "${DEFAULT_BRANCH_ENV}" | sort -u); do\n'
        f"    for event in {events}; do\n"
        f'      if ! found="$(gh api "repos/$GITHUB_REPOSITORY/actions/workflows/{CI_WORKFLOW}/runs?branch=$branch'
        f'&event=$event&status=success&per_page=100" --jq \'.workflow_runs[].head_sha\')"; then\n'
        f'        echo "::error::could not ask GitHub for the green {CI_WORKFLOW} runs on $branch, so no commit was '
        f'chosen and none is guessed. Start the release again, or name the commit"\n'
        "        exit 1\n"
        "      fi\n"
        # si#1198: GitHub lists one sha per line; the match below is space-delimited, so the newlines go here
        '      green="$green $(printf \'%s \' $found)"\n'
        "    done\n"
        "  done\n"
        '  sha=""\n'
        f'  for candidate in $(git rev-list --first-parent --max-count={COMMIT_DEPTH} "refs/remotes/origin/$source"); '
        "do\n"
        '    case " $green " in *" $candidate "*) sha="$candidate"; break ;; esac\n'
        "  done\n"
        '  if [ -z "$sha" ]; then\n'
        f'    echo "::error::none of the newest {COMMIT_DEPTH} commits on $source has a green {CI_WORKFLOW} run '
        f'started by a {said}, so there is no commit to release. Let ci.yml go green on $source, or name the '
        'commit"\n'
        "    exit 1\n"
        "  fi\n"
        '  newer="$(git rev-list --count "$sha..refs/remotes/origin/$source")"\n'
        '  how="the newest commit on $source with a green ci.yml run, $newer newer without one"\n'
        '  if [ "$newer" != 0 ]; then\n'
        '    skipped="HEAD $(git rev-parse "refs/remotes/origin/$source") has no green ci.yml run yet ($newer newer '
        'skipped)"\n'
        '    echo "::warning::$skipped: $RELEASE_VERSION is cut from $sha"\n'
        "  fi\n"
        "fi\n"
        # security review: the commit's own code runs next (the launcher, `release check` with the job's token), so
        # a commit - named, or the one a tag names - that the branch it is cut from does not carry stops here.
        # si#1225: git's three answers kept apart, and for a patch the way out decided by real questions to git
        # (`release.FAST_FORWARD` names the four and their limit). `if` keeps errexit off each question; an answer
        # that is neither yes nor no is red and read as neither.
        'if git merge-base --is-ancestor "$sha" "refs/remotes/origin/$source"; then carried=0; else carried=$?; fi\n'
        'if [ "$carried" != 0 ] && [ "$carried" != 1 ]; then\n'
        '  echo "::error::could not ask git whether origin/$source carries $sha ($how): git merge-base '
        '--is-ancestor exited $carried, so where $RELEASE_VERSION is cut from has no answer and none is assumed '
        '(si#1225). Nothing of it was run; start the release again"\n'
        "  exit 1\n"
        "fi\n"
        'if [ "$carried" = 1 ] && [ "$source" != "$line" ]; then\n'
        '  echo "::error::origin/$source does not carry $sha ($how), and $RELEASE_VERSION is cut from $source '
        '(si#1170). Nothing of it was run; merge it first"\n'
        "  exit 1\n"
        "fi\n"
        'if [ "$carried" = 1 ]; then\n'
        f'  base="refs/remotes/origin/${DEFAULT_BRANCH_ENV}"\n'
        '  unanswered="::error::origin/$source does not carry $sha ($how), and could not ask git whether"\n'
        '  answer="so the way out has no answer and none is assumed (si#1225). Nothing of it was run; start the '
        'release again"\n'
        '  if git merge-base --is-ancestor "refs/remotes/origin/$source" "$sha"; then ahead=0; else ahead=$?; fi\n'
        '  if [ "$ahead" = 1 ]; then\n'
        f'    way="does not descend from $source\'s tip, so: '
        f'{release_task.CHERRY_PICK.format(line="$source", sha="$sha")}"\n'
        '  elif [ "$ahead" != 0 ]; then\n'
        '    echo "$unanswered $sha descends from origin/$source: git merge-base --is-ancestor exited $ahead, $answer"\n'
        "    exit 1\n"
        '  else\n'
        '    if git merge-base --is-ancestor "$sha" "$base"; then merged=0; else merged=$?; fi\n'
        '    if [ "$merged" = 0 ]; then\n'
        f'      way="descends from $source\'s tip and ${DEFAULT_BRANCH_ENV} carries it, so: '
        f'{release_task.FAST_FORWARD.format(line="$source", sha="$sha")}"\n'
        '    elif [ "$merged" != 1 ]; then\n'
        f'      echo "$unanswered origin/${DEFAULT_BRANCH_ENV} carries $sha: git merge-base --is-ancestor exited '
        '$merged, $answer"\n'
        "      exit 1\n"
        '    else\n'
        '      if listed="$(git cherry "$base" "$sha" "refs/remotes/origin/$source")"; then cherry=0; else cherry=$?; '
        'fi\n'
        '      if [ "$cherry" != 0 ]; then\n'
        f'        echo "$unanswered the commits between origin/$source and $sha are picks from ${DEFAULT_BRANCH_ENV}: '
        'git cherry exited $cherry, $answer"\n'
        "        exit 1\n"
        "      fi\n"
        # si#1225: an empty listing is an answer - every commit there is a merge or one main carries
        '      if [ -z "$listed" ]; then\n'
        f'        way="descends from $source\'s tip, and every commit since is a merge or one ${DEFAULT_BRANCH_ENV} '
        f'carries, which git cherry does not judge, so: '
        f'{release_task.ONLY_MERGES.format(line="$source", sha="$sha", main="$" + DEFAULT_BRANCH_ENV)}"\n'
        "      else\n"
        "        unpicked=0\n"
        '        while read -r mark commit rest; do\n'
        '          if [ -z "$commit" ] || [ -n "$rest" ] || { [ "$mark" != + ] && [ "$mark" != - ]; }; then\n'
        f'            echo "$unanswered the commits between origin/$source and $sha are picks from '
        f'${DEFAULT_BRANCH_ENV}: git cherry listed \'$mark $commit $rest\', not a + or - mark and a commit, '
        '$answer"\n'
        "            exit 1\n"
        "          fi\n"
        '          if [ "$mark" = - ]; then continue; fi\n'
        # a `cherry-pick -x` trailer naming a commit main carries is a pick too, whatever its context became
        '          if body="$(git log -1 --format=%B "$commit")"; then logged=0; else logged=$?; fi\n'
        '          if [ "$logged" != 0 ]; then\n'
        f'            echo "$unanswered $commit\'s cherry-pick -x trailer names a commit ${DEFAULT_BRANCH_ENV} '
        'carries: git log exited $logged, $answer"\n'
        "            exit 1\n"
        "          fi\n"
        "          picked=no\n"
        '          for from in $(printf \'%s\\n\' "$body" | sed -n -E \'s/^\\(cherry picked from commit '
        '([0-9a-f]{40})\\)$/\\1/p\'); do\n'
        # a trailer may name a commit this clone never had (squash-merged and deleted): absent is "main does not
        # carry it"; only a git that could not look, or could not place a commit that is here, is red
        '            if git rev-parse -q --verify "$from^{commit}" >/dev/null; then here=0; else here=$?; fi\n'
        '            if [ "$here" = 1 ]; then continue; fi\n'
        '            if [ "$here" != 0 ]; then\n'
        f'              echo "$unanswered $commit\'s cherry-pick -x trailer names a commit ${DEFAULT_BRANCH_ENV} '
        'carries ($from): git rev-parse --verify exited $here, $answer"\n'
        "              exit 1\n"
        "            fi\n"
        '            if git merge-base --is-ancestor "$from" "$base"; then known=0; else known=$?; fi\n'
        '            case "$known" in\n'
        "              0) picked=yes ;;\n"
        "              1) ;;\n"
        f'              *) echo "$unanswered $commit\'s cherry-pick -x trailer names a commit '
        f'${DEFAULT_BRANCH_ENV} carries ($from): git merge-base --is-ancestor exited $known, $answer"\n'
        "                 exit 1 ;;\n"
        "            esac\n"
        "          done\n"
        '          if [ "$picked" = no ]; then unpicked=$((unpicked + 1)); fi\n'
        '        done <<< "$listed"\n'
        '        if [ "$unpicked" = 0 ]; then\n'
        f'          way="descends from $source\'s tip, and every commit since is a pick of one '
        f'${DEFAULT_BRANCH_ENV} carries, so: {release_task.LAND_PICKS.format(line="$source", sha="$sha")}"\n'
        "        else\n"
        f'          way="descends from $source\'s tip, and $unpicked commit(s) since are on ${DEFAULT_BRANCH_ENV} '
        f'neither as they are, nor as a pick git cherry matches, nor with a cherry-pick -x trailer naming a commit '
        f'${DEFAULT_BRANCH_ENV} carries, so: '
        f'{release_task.MERGE_FIRST.format(line="$source", sha="$sha", main="$" + DEFAULT_BRANCH_ENV)}"\n'
        "        fi\n"
        "      fi\n"
        "    fi\n"
        "  fi\n"
        '  echo "::error::origin/$source does not carry $sha ($how), and $RELEASE_VERSION is cut from $source '
        '(si#1170). Nothing of it was run. It $way"\n'
        "  exit 1\n"
        "fi\n"
        # PR #1178 review, measured with a real Actions token on a scratch repository: GitHub refuses the run's token
        # every tag and branch at a commit whose .github/workflows differs from the default branch's.
        f'changed="$(git diff --name-only "$sha" "refs/remotes/origin/${DEFAULT_BRANCH_ENV}" -- .github/workflows)"\n'
        # decision 8: `workflowgen.secret_prefix`, in shell - the names `RELEASE_APP` asks for.
        f'if [ -n "$changed" ] && [ "${TAG_TOKEN_ENV}" = app ]; then\n'
        f'  echo "::notice::$sha differs from origin/${DEFAULT_BRANCH_ENV} in $(echo $changed); \\`release tag\\` '
        'pushes with its GitHub App token, which has \\`workflows\\` (si#1170)"\n'
        'elif [ -n "$changed" ]; then\n'
        f"  {APP_PREFIX_SHELL}"
        f'  echo "::error::$sha differs from origin/${DEFAULT_BRANCH_ENV} in $(echo $changed), and GitHub refuses the '
        "run's token every tag and branch at such a commit (refusing to allow a GitHub App to create or update "
        'workflow ... without \\`workflows\\` permission; measured for si#1170), so the release could not be '
        f'tagged. ${{skipped:+$skipped. }}{release_task.WORKFLOWS_WAY.format(prefix="${prefix}")}"\n'
        "  exit 1\n"
        "fi\n"
        'git checkout --quiet --detach "$sha"\n'
        f'echo "{COMMIT_OUTPUT}=$sha" >> "$GITHUB_OUTPUT"\n'
        'echo "$RELEASE_VERSION is cut from $sha: $how"\n'
        'echo "- **commit**: $RELEASE_VERSION is cut from \\`$sha\\` ($source): $how" >> "$GITHUB_STEP_SUMMARY"\n')

#: si#984: GitHub's access levels, lowest first. Where two blocks name one scope, the higher level wins.
_ACCESS_ORDER: tuple[str, ...] = ("none", "read", "write")
#: One release per version, never cancelled in progress. The converter's, as `cipipeline.to_workflow` decides a
#: cadence file's: the renderer decides concurrency per kind of file (workflow.firn, `Workflow`).
_RELEASE_CONCURRENCY: Mapping[str, object] = {"group": "${{ github.workflow }}-${{ inputs.version }}",
                                              "cancel-in-progress": False}

#: si#718: said above the step, because a reader asks why the release job starts with `help`.
PROVISION_NOTE = """si#718: the launcher's first run in a fresh checkout builds its venv - a pip install of the
kernel and its dependencies from PyPI. Here it happens in a step with no token in its environment, so
nothing that install runs sits beside the GITHUB_TOKEN a `token: github` step gets. `help` loads the
manifest and prints the command list; a launcher that cannot provision is red here, before the cut."""

#: si#1170: added to the release job's PROVISION_NOTE, whose commit step comes before it with a token.
COMMIT_PROVISION_NOTE = """The commit step before it (si#1170) holds the token for its `gh api` question and
installs and runs nothing of the checkout."""

#: Said above a job's first preparation step (F5).
PREPARE_NOTE = """si#992: the product names these commands in `ci: prepare:`, so this job runs them, in that order,
before any command of its own. A failed one fails the job: nothing after it runs."""

PASS_SECRETS_CHECK_NAME = "Check the secrets every `env: pass:` step needs"

#: si#862: the derived jobs' own prose, written above each in release.yml.
DOCS_NOTE = """The website, built by `{by}` (`website: by:`) and uploaded into the run for the `pages`
job. {waits} The upload is the LAST step (si#851): no step after it can turn this job red with the artifact already made, so a
rerun of this job never meets an upload of its own. It reads the checkout and writes nothing outside the
run; the Pages rights are the `pages` job's."""
#: The docs job's order, said in its note: after the jobs that write a `published` artefact, or after the release alone.
DOCS_ALONE = ("It waits for `release` alone (no job writes a `published` artefact), so a job declared beside it that "
              "fails for its own reason does not skip the site.")
#: si#916 (Marco, 2026-12-08, decision 6): the docs job's order where a job writes a `published` artefact.
DOCS_PUBLISHED = ("It waits for `release` and for {jobs}, the jobs that write a `published` artefact (si#916), "
                  "so the site never documents a version they have not published, and a job that publishes "
                  "nothing the site describes cannot skip it by failing.")

#: si#1458: the docs job's order where a job publishes what a command of the docs job reads.
DOCS_MADE_FROM = ("It waits for {jobs} too, which publishes what a command of this job reads (si#1458), so the site never names "
                  "what nobody can fetch.")

PYPI_UPLOAD_NOTE = """si#916: the upload, by Trusted Publishing - an OIDC token, no API token in the repository.
PyPI's publisher is bound to this file's name and the `{environment}` environment, which is why neither moves.
On a real run only; the body before it checked the version and the evidence and wrote the record, which
leaves this job after this step, so a failed upload hands nothing on. `skip-existing` (si#537):
"rerun the failed job, never a second tag" must reach the jobs after this one, and without it a rerun stops
here on the file the first attempt uploaded; different bytes under an existing name are still refused by the
formula's comparison with PyPI's sha256 before the tap."""
#: si#995: the docs job of pages.yml, which `website: pages: push` derives.
DOCS_PUSH = ("It runs after a green CI on the default branch and on dispatch (`website: pages: push`, F3: never on "
             "a raw push, and not after a pull request's CI), with no `paths:` filter and no tag: the site follows "
             "the repository, not the release.")
#: si#1320: the docs job's order where a job publishes what the site includes, and what the order is worth: where the
#: publish moves the tag the site fetches, and where it does not (`UNMOVED_PARAM`).
DOCS_INCLUDED = "It waits for {jobs} too, for what `website: include:` fetches (si#1320), {so}."
DOCS_INCLUDED_MOVED = "so the site is never built with what the release before this one published"
DOCS_INCLUDED_UNMOVED = ("but this release does not move the tag of {unmoved}: the site is built with what that tag "
                         "names already, and a step says so")
#: si#995: said where `website: include:` hands the command the run's token.
DOCS_INCLUDE = ("The command fetches each `website: include:` from its registry into the site before the upload, "
                "with the run's GITHUB_TOKEN and `packages: read`; a failed fetch is red, so no site is deployed "
                "without it.")

PAGES_NOTE = """The deploy of what `docs` uploaded, in a job of its own (si#851). In one job with the
upload, `deploy-pages` listed the run's artifacts one second after the upload, found no `github-pages`
and failed (runs 44901604309, 44938156739). Here the job boundary stands between the upload and the
listing. A red deploy is rerun with "Re-run failed jobs", which reruns this job alone and not `docs`,
which succeeded, so the rerun finds the one artifact the run holds. A FULL rerun uploads a second one,
and the deploy refuses two: delete the run's `github-pages` artifacts first. On GitHub-hosted Ubuntu
whatever the release's machine: no checkout, nothing here reads the repository, and no container is
started, so no reap step sits beside `pages: write` and `id-token: write`, which are this job's alone
(si#719), as are the environment and the queue."""

CUT_NOTE = """si#491 decision 5, on a REHEARSAL only: the release job's own cut. A dry run pushes no
tag, and without it the site would be built for a version the checkout does not carry."""

#: si#789: the artifacts job's own wording of the two tag steps, because what it builds is not the site.
ARTIFACTS_CUT_NOTE = """si#789, on a REHEARSAL only: the release job's own cut. A dry run pushes no tag, and
without it the producers below would build a `.devN` version, not the one a real run releases."""

ARTIFACTS_ON_ORIGIN_NOTE = """On a REAL run nothing is cut here: the producers build the tag the release job
pushed, fetched by the checkout, and a tag deleted from origin after a failed publish is not re-created
here - the rule of the `docs` job (si#491, final review, Important 2)."""

ARTIFACTS_NOTE = """si#789: the release's producers, run once more on the tag after `release` cut it (design 4.3):
the build and test leaves whose artifact a step of this workflow consumes, and the tests whose evidence
one consumes. The suite and the other gates do not run again: the green `main` run `release check`
required is their evidence. With the release's parameters, not `ci: params:`, so what is built and
tested here is what the release publishes; on the release's machine and emulation."""

NATIVE_NOTE = """si#1321: the release aggregate's `ci: { native: }`. What the `artifacts` job builds and tests for this
platform is built and tested here instead, on a GitHub-hosted machine that is this platform, so nothing is emulated. Each of
the two jobs hands on its part; the job that publishes puts them together and is red when a platform is missing. On a
private repository GitHub bills the minutes of this machine."""

PLANNED_NATIVE_NOTE = """si#1321: the release aggregate's `ci: { native: }`. What `release` plans for this platform runs here
instead, before it, on a GitHub-hosted machine that is this platform, so nothing is emulated. The commit is the `commit`
job's, the tag is cut and the version stamped in this checkout as the release job does, and nothing here publishes. The
`release` job needs this one, takes its files and its part of the image, and runs the push with `--dry-run` before it cuts
the tag, which is red when a platform is missing. On a private repository GitHub bills the minutes of this machine."""

PROMOTION_NOTE = """si#916: `{words}` promotes what this run built, in a job of its own: a publishing command of the
release group that `{release}` does not plan. It waits for {waits}, so its checkout is one no build ran in, what
it publishes is handed over, and a rerun publishes the same bytes. Its token scopes are its command's (the
catalogue's) beside `contents: read`. {rehearsal} A real run requires the tag on origin at this commit. A red
publish is rerun with "Re-run failed jobs", which reruns this job alone on what was handed over; a whole rerun
would rebuild what it publishes."""
PROMOTION_CUT_NOTE = """si#916, on a REHEARSAL only: the release job's own cut. A dry run pushes no tag, and the
rehearsal below stands where a real run stands: on the version it would publish."""
PROMOTION_ON_ORIGIN_NOTE = """On a REAL run nothing is cut here: the tag must be the one the release job pushed,
fetched by the checkout, so a tag deleted from origin after a failed publish is not published from here - the
rule of the `docs` job (si#491, final review, Important 2)."""
PROMOTION_REHEARSED ="A rehearsal runs it with `--dry-run` and no secret."
#: si#916 (decision 2): added to `PROMOTION_NOTE` where producers run in the job before the promotion.
PROMOTION_PLACED = """{producers} run{s} here first, before the promotion: {they} consume{s2} what a promotion of this
run published, so {it_they} cannot run in `artifacts`, which comes before every promotion."""
PROMOTION_SKIPPED = "A rehearsal skips it: its command takes no `dry_run`."
#: si#1251: the publishers whose `dry_run` asks GitHub or origin what the real run would meet, which a promotion
#: rehearsal cannot: it runs with no token (si#916). A promotion job skips them on a rehearsal, as it skips a command
#: with no `dry_run`, rather than run a rehearsal that can only be red; the CLI rehearses them with the caller's token.
#: si#1239: `release:maven`'s asks GitHub Packages whether the version is already published; si#1315: `release:nuget`'s
#: too.
REHEARSED_WITH_A_TOKEN: frozenset[str] = frozenset(
    {"release:tag", "release:github-draft", "release:github-attach", "release:github-publish", "release:maven",
     "release:nuget"})
#: si#1284 (Marco, 2026-12-22): of those, the ones the `release` JOB rehearses on a dispatch dry run, beside the real
#: step it skips. That job holds the run's token already, and the command's dry run only reads the registry with it. A
#: promotion job still rehearses none of them (si#916). The other four ask about a tag and a draft the same
#: dispatch does not make. Of them `release:github-publish` is rehearsed there where the release carries documents or a
#: report (si#1476, `_carrying`); whether the job should rehearse the rest too is not decided.
REHEARSED_IN_THE_RELEASE_JOB: frozenset[str] = frozenset({"release:maven", "release:nuget"})
#: si#1300 (Marco, 2026-12-22): the step after the rehearsed `test:homebrew-binary-formula` that names in the run's
#: summary what the rehearsal did not check. A step and not the command's own line: on the container route the kernel
#: cannot write the summary file (`launcherenv.HELD_BACK`).
FORMULA_NOT_CHECKED = "formula-not-checked"
#: si#1286: on a dry run of a release per platform, before each publishing step whose entry says `tag_from:`: the tag can
#: be read. `artifactsection.read_tag` is what the skipped step would ask, and a test holds the two to one verdict.
TAG_FROM = "tag-from"
TAG_FROM_SCRIPT = r"""export LC_ALL=C  # bytes, on every machine
red() { echo "::error::$WHERE: tag_from: reads $KEY from $FILE, and $1"; exit 1; }
if [ ! -f "$FILE" ]; then red "there is no such file: the build that writes it has not run here"; fi
values="$(awk '{ sub(/\r$/, ""); at = index($0, "=") }
  at { name = substr($0, 1, at - 1); value = substr($0, at + 1); gsub(/^[ \t]+|[ \t]+$/, "", name)
       gsub(/^[ \t]+|[ \t]+$/, "", value); if (name == ENVIRON["KEY"]) print "=" value }' "$FILE")"
case "$values" in
  "") red "no line of it is $KEY=<value>" ;;
  *$'\n'*) red "it writes $KEY more than once, so which one is the tag is not said" ;;
  "=") red "its value there is empty" ;;
  *[!!-~]*|*[\"\']*) red "its value there is ${values#=}: a tag is printable ASCII, and quotes and a comment would be part of it" ;;
esac
echo "$WHERE: the tag is ${values#=}, read from $KEY in $FILE"
"""
FORMULA_NOT_CHECKED_SCRIPT = """said="\\`$WORDS\\` on a dry run did not check, because nothing was attached: $NOT_CHECKED."
echo "$said"
echo "- **not checked**: $said" >> "$GITHUB_STEP_SUMMARY"
"""
PROMOTION_SKIPPED_TOKEN = ("A rehearsal skips it: its command's `dry_run` asks GitHub what a real run would meet, and a "
                           "promotion rehearsal holds no token (si#1251).")

ON_ORIGIN_NOTE = """On a REAL run nothing is cut here: the tag must be the one the release job pushed,
fetched by the checkout. A tag deleted from origin after a failed publish, then "Re-run failed jobs",
would otherwise be re-created locally and documented as a version origin does not carry - the final
review of si#491 (Important 2)."""

#: si#1167 (Marco, 2026-12-14, option A): the job that runs a nightly file is named after the file.
NIGHTLY_NOTE = """si#1167: the complete test - `{workflow}`, the same file that runs every night - on the commit
this release tagged, after `release` cut the tag and before anything is published: every job that publishes
waits for it, and `artifacts` builds beside it. A red complete test leaves the tag without artifacts; rerunning
the release takes the tag's commit and tests again, and a fix needs a new patch version. The called file
publishes nothing (its token is read-only, and lowers this job's scopes, never raises them); it gets this
run's secrets because a member's `env: pass:` reads them by name."""

#: si#1167: what `release`'s note says where the product has no nightly the release could run.
NO_NIGHTLY_NOTE = """si#1167: no complete test runs before the publishing jobs: this product derives no nightly
the release can run, an aggregate under `ci build` or `ci test` with `ci: { cadence: nightly }` and no `gate:`.
A leaf's own `cadence: nightly` (ci-nightly.yml) is not one: it runs single leaves, not the complete test.
Declare such an aggregate, and release.yml runs its file here, after the tag and before anything it publishes."""

REFRESH_NOTE = """si#1223: the website includes what this release publishes, and pages.yml runs after a green CI on the
default branch, which a release does not start. So this job starts it, once every job that publishes an
included artifact is done; without it the site would serve what the release before this one published until
the next CI run. On the default branch, not on a tag: the site follows the repository, and only the
included artifact comes from the release. An include whose tag this release does not move would be fetched
unchanged, which is said here instead of dispatched for. The token may start workflows (`actions: write`)
and nothing else; no checkout, no container."""
#: Added where the job's `if:` says so: on a rehearsal, and for a patch of an older line.
REFRESH_REHEARSED = "A rehearsal publishes nothing and skips it."
REFRESH_NEWEST = """A patch of an older line moves no `latest` and skips it too (si#1193); the release job says so in the
log and in the run's summary."""

ROLLOUT_NOTE = """si#786: the rollout starts after the release has published. GitHub starts no workflow for an
event this run's GITHUB_TOKEN created - the tag push, a GitHub Release - except `workflow_dispatch`
(GitHub's documentation; si#365 measured a pushed branch starting nothing and a dispatch starting
CI), so a rollout on `push: tags` or `release: published` would not be started by this release.
This job dispatches each rollout on the tag instead, after `release`, every job declared beside it and
every job that publishes an image (si#1495), so nothing is deployed while a publish is still running or after one failed. A rehearsal skips
it. Its token may start workflows (`actions: write`) and nothing else; no checkout, no container.
The rollout deploys what its environments' `deploys:` say: with `latest` this version (si#1495), else the one
pinned there. A stage whose environment says nothing is started by hand (si#1469), and not from here."""

#: si#1469: said above the `on:` of a rollout with a stage by hand.
BY_HAND_NOTE = """si#1469: started by hand for {stages}: Actions, this workflow, Run workflow, with the environment and
the version. Of the stages only that one runs then. The checkout is the branch or tag it is started on: take the version's tag."""

#: si#786: said above the `on:` of a rollout the release dispatches.
ROLLOUT_TRIGGER_NOTE = """si#786: `workflow_dispatch` is the kernel's: the `{job}` job of the derived release
({release}) dispatches this workflow on the tag once the release has published."""

PASS_SECRETS_NOTE = """si#836: a step below whose command declares `env: pass:` reads those names from this
repository's Actions secrets, in its own `env:` and no other step's. A secret that is not set would reach
the step as an empty string, and a dry run skips a publishing step, so without this check the real run
would stop there after the tag and whatever published before it (si#574's lesson). The expression
`secrets.X != ''` hands this step true or false, never the value; it runs on a dry run too.
Checked here: {needs}."""

#: si#1122 (Marco, 2026-12-12): added to `PASS_SECRETS_NOTE` where a promotion publishes to the registry a
#: repository variable or secret names (`open_vsx: { url_from: }`), and the sentence the skip says, as a
#: `::notice::` and in the run's summary, so a skipped publish never reads as one that ran.
REGISTRY_GATE_NOTE = ("si#1122: {words} publishes to the registry {variable} names, a repository variable or "
                      "secret. Unset or empty, the job '{job}' is skipped and the secrets only it passes ({token}) "
                      "are not checked; this step says so and hands the verdict to that job's `if:` as the output "
                      "{variable}.")
REGISTRY_SKIPPED = ("{variable} is not set in this repository's Actions variables or secrets, so '{words}' has "
                    "no registry to publish to: the job '{job}' is skipped, and the secrets only it passes are not "
                    "checked: {token} (si#1122)")
REGISTRY_SKIPPED_SUMMARY = ("- **{job}**: skipped, nothing published - {variable} names no registry in this "
                            "repository")

#: si#916 (Marco, 2026-12-08): added to `PASS_SECRETS_NOTE` where a promotion job's command passes a secret.
PROMOTED_SECRETS_NOTE = ("si#916: {words} runs in a promotion job of its own, after the tag; its secrets are "
                         "checked here, so a missing one stops the release before the tag is cut.")

#: si#1321: the same for the jobs that build on the tag what a promotion publishes.
REBUILT_SECRETS_NOTE = ("si#1321: {words} runs in a job after the tag, for what is published from there; its secrets are "
                        "checked here, so a missing one stops the release before the tag is cut.")

#: si#916 (Marco, 2026-12-08): said on the `release` job for each `left_to_a_person`, as si#920's `LEFT_OUT_NOTE`
#: is for a producer left off the tag.
MANUAL_NOTE = """si#916: '{words}' publishes and runs in no job of this workflow, and the kernel derives none for
it: it declares `unattended: false`, so it needs a person. Run it by hand once the release is out, or declare
`unattended: true` and regenerate to get a job of its own."""


def runner_of(ci: CiRelease) -> tuple[runners.Runner, tuple[str, ...]] | None:
    """si#862: the `(Runner, labels)` a release aggregate's `ci: { runner: }` named, as `runners.resolve` returns
    them, or None when it named none (the derivation's default machine is then its own choice)."""
    if ci.runner is None:
        return None
    return runners.resolve({"kind": ci.runner.kind, "labels": list(ci.runner.labels)}, "release ci:")


#: si#862: every ReleaseTask as `(<command words>, spec)`, in manifest order; the loader's walk, shared.
release_tasks = manifest_load.release_tasks


def _the_release(manifest: Manifest) -> tuple[str, ReleaseTask]:
    """The one ReleaseTask release.yml derives from.

    Two are refused, an EXPRESSION rule (si#862, decision 3 of its plan): each would derive release.yml, a file has
    one owner, and a second dispatch file would need a name the kernel would have to invent. Measured before it
    shipped: no reachable manifest declares two. Reopens when one does."""
    found = release_tasks(manifest)
    if len(found) > 1:
        raise ValueError(
            f"the manifest declares more than one release aggregate ({', '.join(repr(w) for w, _ in found)}), and "
            f"each would derive release.yml - keep one under `ci: release:` that `produces: {{ release: <artifact> "
            f"}}`; the others can be plain aggregates")
    return found[0]


def refuse_untriggered_rollouts(rollouts: Sequence[workflowgen.Workflow], why: str) -> None:
    """A rollout that writes no `on:` where no release is derived (si#786). A DIAGNOSIS: GitHub refuses a workflow
    without a trigger, and the one the kernel would give it, `workflow_dispatch` from the derived release, has no
    release to come from. The CI default is not given: a rollout started by every pull request would deploy code
    nobody reviewed. `why` names why no release is derived."""
    for rollout in rollouts:
        if rollout.on is None:
            raise ValueError(
                f"workflow '{rollout.key}': declares no `on:` trigger. The kernel starts a `{workflowgen.FLOW_KEY}:` "
                f"by dispatch from the derived release (si#786), and {why} - write `on:` (a tag, a schedule, "
                f"`workflow_dispatch`), or let the kernel derive release.yml from a ReleaseTask")


def _triggers(written: object) -> dict[object, object]:
    """A product's `on:` in any of GitHub's spellings, as a mapping in its order; empty where it wrote none."""
    if written is None:
        return {}
    if isinstance(written, str):
        return {written: None}
    if isinstance(written, Mapping):
        return dict(written)
    if isinstance(written, Sequence):
        return {str(event): None for event in written}
    return {str(written): None}


def started_by_hand(rollout: workflowgen.Workflow, data: Mapping[str, object]) -> workflowgen.Workflow:
    """si#1469: the rollout with the dispatch a person starts its stages by hand with - the environment, chosen from a
    list, and the version; `rollout` itself where every stage's environment declares a `deploys:`.

    Beside automatic stages the environment has a default that names them all, which is what the release's dispatch,
    without any input, starts. The kernel writes both inputs and reads both, so a product's own by one of their names is
    refused, a DIAGNOSIS: one of the two meanings would be lost without a word."""
    by_hand = workflowgen.stages_by_hand(rollout, data)
    if not by_hand:
        return rollout
    on = _triggers(rollout.on)
    dispatch = on.get("workflow_dispatch")
    dispatch = dict(dispatch) if isinstance(dispatch, Mapping) else {}
    written = dispatch.get("inputs")
    written = dict(written) if isinstance(written, Mapping) else {}
    automatic = len(by_hand) < len(rollout.flow)
    ours: dict[str, dict[str, object]] = {
        workflowgen.ROLLOUT_ENVIRONMENT_INPUT: {
            "description": "Where to deploy", "type": "choice", "required": True,
            "options": [*((workflowgen.ROLLOUT_AUTOMATIC,) if automatic else ()), *by_hand],
            **({"default": workflowgen.ROLLOUT_AUTOMATIC} if automatic else {})},
        workflowgen.ROLLOUT_VERSION_INPUT: {
            "description": f"The published version for {', '.join(by_hand)}, such as v1.4.0"
                           + (" (the other stages deploy what the manifest says)" if automatic else ""),
            "type": "string", "required": not automatic}}
    if taken := next((name for name in ours if name in written), ""):
        raise ValueError(
            f"workflow '{rollout.key}': declares a dispatch input '{taken}', and the kernel writes the inputs "
            f"{' and '.join(repr(name) for name in ours)} for the stages started by hand ({', '.join(by_hand)}) - rename yours")
    on["workflow_dispatch"] = {**dispatch, "inputs": {**written, **ours}}
    note = BY_HAND_NOTE.format(stages=", ".join(by_hand))
    return replace(rollout, on=on, note="\n\n".join(p for p in (rollout.note, note) if p))


def started_by_the_release(rollout: workflowgen.Workflow, release: str) -> workflowgen.Workflow:
    """si#786: the rollout with `workflow_dispatch` among its triggers, which the `rollout` job of the derived
    release (the file `release`) fires. A product-written `on:` is kept as written, in its order, and the dispatch added after it where it is
    missing; a `workflow_dispatch` the product wrote, inputs and all, is its own and is not touched."""
    on = _triggers(rollout.on)
    on.setdefault("workflow_dispatch", None)
    note = ROLLOUT_TRIGGER_NOTE.format(job=ROLLOUT_JOB, release=release)
    return replace(rollout, on=on, note="\n\n".join(p for p in (rollout.note, note) if p))


def refuse_a_second_shape(entry: workflowgen.Workflow, words: str, *, started: str, queued: str) -> None:
    """What `workflows: release:` may not say beside a derived release.yml of either kind, the ReleaseTask's or
    (si#1286) the release's cells: a trigger, a concurrency, a rollout, or a `permissions:` that is no mapping.
    `started` and `queued` say what the derivation of `words` gives in place of the first two. The kinds are
    `_refuse_beside_the_release`'s."""
    where = f"workflow '{entry.key}'"
    if entry.declared_on and not entry.flow:
        raise ValueError(
            f"{where}: declares `on:`, and the trigger is derived from the release aggregate '{words}' - {started}; "
            f"remove `on:`")
    if entry.extras.get("concurrency") is not None:
        raise ValueError(
            f"{where}: `concurrency:` is derived from the release aggregate '{words}' - {queued}, never cancelled in "
            f"progress; remove it")
    if entry.flow:
        raise ValueError(
            f"{where}: declares `{workflowgen.FLOW_KEY}:`, and release.yml is the release of '{words}' - one "
            f"workflow is a rollout or a release, not both, because each derives its own trigger; give the "
            f"rollout its own workflow")
    declared = entry.extras.get("permissions")
    if declared is not None and not isinstance(declared, Mapping):
        raise ValueError(
            f"{where}: `permissions:` beside the release is a mapping of scope -> level, the default of every job "
            f"without its own block; got '{declared}'")


def _refuse_beside_the_release(entry: workflowgen.Workflow, words: str, rollouts: Sequence[str] = (),
                               native: Sequence[str] = ()) -> None:
    """What `workflows: release:` may not say beside the derived release, because the derivation says it.

    Two are EXPRESSION rules (si#490 decision 1, kept by si#862): a second trigger would start a release with no
    `version`, and its own concurrency would let two runs of one version cancel each other mid-release. The rest
    are DIAGNOSES: a rollout and a release would derive two triggers into one file, a job named `release` or
    `artifacts` (si#789) is a derived job's name, as is `rollout` where a rollout is dispatched (si#786), a
    `RELEASE_VERSION` in `env:` would be shadowed by the dispatch input's, and a
    `permissions:` that is not a mapping is no default for any job."""
    refuse_a_second_shape(entry, words, started="a dispatch with the version and a dry run",
                          queued="one release per version")
    where = f"workflow '{entry.key}'"
    if any(job.name == workflowgen.RELEASE_JOB for job in entry.jobs):
        raise ValueError(
            f"{where}: declares a job '{workflowgen.RELEASE_JOB}', and the derived job is named "
            f"'{workflowgen.RELEASE_JOB}' - rename yours; it can still `needs: {workflowgen.RELEASE_JOB}`")
    for taken in (ARTIFACTS_JOB, *(native_job(platform, beside) for beside in (ARTIFACTS_JOB, workflowgen.RELEASE_JOB)
                                   for platform in native)):
        if any(job.name == taken for job in entry.jobs):
            # si#789: refused whether or not `producers_on_tag` selects anything, so the rule does not depend on it.
            raise ValueError(
                f"{where}: declares a job '{taken}', the name of the derived job that runs the release's "
                f"producers on the tag (si#789) - rename yours; it can still `needs: {taken}`")
    if rollouts and any(job.name == ROLLOUT_JOB for job in entry.jobs):
        # si#786: only where the job is derived, so the name stays free for a product without a rollout.
        raise ValueError(
            f"{where}: declares a job '{ROLLOUT_JOB}', the name of the derived job that dispatches "
            f"{', '.join(rollouts)} once the release has published (si#786) - rename yours")
    env = entry.extras.get("env")
    if isinstance(env, Mapping) and workflowgen.RELEASE_ENV in env:
        raise ValueError(
            f"{where}: sets {workflowgen.RELEASE_ENV} in `env:`, and {workflowgen.RELEASE_ENV} is the dispatch "
            f"input's - the job sets it from `inputs.version`, and a second value would be shadowed with nobody told")


def refuse_an_empty_entry(entry: workflowgen.Workflow) -> None:
    """si#862: a `workflows: release:` entry with no `jobs:` and no `flow:` where the manifest has no
    ReleaseTask. Beside one, the entry's `permissions:`, `env:`, `name:` and `note:` shape the derived release;
    without one it is an ordinary workflow with no job, which GitHub refuses. A DIAGNOSIS, the one
    `workflowgen._workflow` gives every other key, with the reading it is missing named."""
    if not entry.generated or entry.flow or entry.jobs:
        return
    raise ValueError(
        f"workflow '{entry.key}': `jobs:` must be a non-empty mapping of job name -> its declaration, or "
        f"`{workflowgen.FLOW_KEY}:` must name the environments this release is rolled out to - an entry without "
        f"either only shapes the release derived from a ReleaseTask (an aggregate under `ci: release:` that "
        f"`produces: {{ release: <artifact> }}`), and this manifest declares none")


def refuse_ci_where_declined(manifest: Manifest, entry: workflowgen.Workflow) -> None:
    """si#862: with `workflows: release: { exception: }` and no jobs (si#864) the kernel derives no release.yml, so a ReleaseTask's
    `ci:` key would shape nothing. A DIAGNOSIS, as `cipipeline._refuse_variants_nobody_derives` is for a CI leaf."""
    for words, spec in release_tasks(manifest):
        written = [key for key, value in (("runner", spec.ci.runner), ("emulates", spec.ci.emulates),
                                          ("native", spec.ci.native),
                                          ("timeout_minutes", spec.ci.timeout_minutes),
                                          ("artifacts_timeout_minutes", spec.ci.artifacts_timeout_minutes))
                   if value not in ("", (), None)]
        if written:
            raise ValueError(
                f"the release aggregate '{words}' declares `ci: {written[0]}:`, and `{workflowgen.SECTION}: "
                f"{entry.key}:` is an `exception:` without jobs, so the kernel derives no release.yml and the key would "
                f"shape nothing. Take the key off, or drop the `exception:` entry so the kernel derives release.yml "
                f"and reads it")


def refuse_what_folds(manifest: Manifest, words: str, *, cells: str = "") -> None:
    """si#1319: a command that the release aggregate `words` plans, at any depth, and whose own `ci:` asks for more than
    the one step it gets here. DIAGNOSES, because the release would be green with the rest not run:

    - a matrix axis, `platforms:`, `python:` or `routes:`, on an aggregate or a leaf: of the declared cells one would run;
    - `runner:` on an aggregate: its members would run on this job's machine. `hosted` gives a direct member on a
      platform cell's kind its own job, and a kind on Linux stays in the release job (si#686), so there only one that is
      planned deeper is refused. A release per platform (si#1286) has no such jobs and refuses every one.

    `cells` is "" for a ReleaseTask, else what runs `words` in a release per platform. A `cadence:` alone says when CI
    runs a command and nothing about how, so it is let stand."""
    group, _, name = words.rpartition(" ")
    where = f"release aggregate '{words}'"
    machine = cells or "in one job on one machine"
    top = list(manifest.plan_tree_for(name, group=group.replace(" ", ".")).children)
    stack = [(node, True) for node in top]
    while stack:
        node, direct = stack.pop()
        stack.extend((child, False) for child in node.children)
        ci, member = getattr(node.spec, "ci", None), node.path.replace(".", " ")
        for axis in ("platforms", "python", "routes"):
            asked = getattr(ci, axis, ())
            if asked:
                raise ValueError(
                    f"{where}: '{member}' declares `ci: {axis}:` ({', '.join(map(str, asked))}), and the release runs its "
                    f"members {machine}, so it would run once and not on each of them. "
                    + _instead_of_the_axis(member, words, axis, isinstance(node.spec, AggregateTask), bool(cells)))
        runner = getattr(ci, "runner", None)
        if runner is None or (not cells and (direct or not runners.resolve(
                {"kind": runner.kind, "labels": list(runner.labels)}, f"'{member}' ci:")[0].platform)):
            continue
        raise ValueError(
            f"{where}: '{member}' declares `ci: runner: {runner.kind}`, and the release runs its members {machine}, so it "
            f"would not run on that one. " + (
                f"Plan its members in '{words}' if this machine is meant, or take '{member}' out" if cells else
                f"Name '{member}' in the `depends_on:` of '{words}' itself, where it gets a job on that machine (si#686)"))


def _instead_of_the_axis(member: str, words: str, axis: str, aggregate: bool, cells: bool) -> str:
    """The ways out of `refuse_what_folds`' axis. A leaf has no members to plan instead of it."""
    once = f"plan its members there instead if one run is meant" if aggregate else (
        f"place its command as a task without `ci: {axis}:` if one run is meant")
    many = ("or run it in the nightly, the complete test every release runs before it publishes" if axis != "platforms" else
            "or let the release's cells plan it (the aggregate with `ci: platforms:` under `ci release`)" if cells else
            "or give each platform an aggregate of its own with `ci: { cadence: <when>, runner: <kind> }`, which the "
            "release runs in a job on that machine (si#686)")
    return f"Take '{member}' out of '{words}', {once}, {many}"


class Hosted(NamedTuple):
    """si#686: a member of the release aggregate that is an aggregate with `ci: { runner: }` of a kind that is a
    platform cell (`github-macos-arm64`, `github-windows-x64`): its leaves run in a job of their own on that machine,
    before `release`, and hand what they produce to it (`handoff.plan`)."""

    words: str
    key: str
    runner: runners.Runner
    labels: tuple[str, ...]
    timeout_minutes: int | None
    leaves: tuple[tuple[str, Task], ...]


def hosted(manifest: Manifest, spec: ReleaseTask, where: str) -> tuple[Hosted, ...]:
    """si#686: the release's members that run on a host of their own, in the aggregate's order (`Hosted`).

    ONE DECLARATION, TWO RUNS. The member is an ordinary aggregate under `ci build` or `ci test` with `ci: { cadence:,
    runner: }` (si#1167's scheduled aggregate, its `runner:` si#1049's), so the same members run on that machine in
    its own CI file on its cadence, and here in the release. A member whose `ci: runner:` is a kind on Linux stays in
    the release job, as before si#686.

    NOTHING IS REFUSED HERE, and that was measured rather than assumed: a publishing member (it would publish before
    `release check` and the tag) and a member that is not unattended are both refused already, by the CI derivation of
    the aggregate's own file (`cipipeline`), which publishes nothing and runs with nobody watching. A second refusal
    of the same input here would be one more rule to read, for an input that never reaches it
    (`test_release_hosted.py` holds that it does not)."""
    found: list[Hosted] = []
    for member in spec.depends_on:
        path = manifest.path_by_name(member)
        if path is None:
            continue
        owner, _, name = path.rpartition(".")
        aggregate = manifest.tasks[owner][name]
        if not (isinstance(aggregate, AggregateTask) and isinstance(aggregate.ci, CiMatrix)
                and aggregate.ci.runner is not None):
            continue
        runner, labels = runners.resolve({"kind": aggregate.ci.runner.kind, "labels": list(aggregate.ci.runner.labels)},
                                         f"'{member}' ci:")
        if not runner.platform:
            continue
        words = f"{owner.replace('.', ' ')} {name}"
        leaves = workflowgen._leaves(manifest, workflowgen.Step(command=words), where)
        found.append(Hosted(words, words.replace(" ", "-"), runner, labels, aggregate.ci.timeout_minutes, leaves))
    return tuple(found)


class Compared(NamedTuple):
    """si#1261: one advisory `test:host-gradle` record of a host job that is compared with the others of its
    `target:`: the host job's key, the leaf's command words, the test result's name and its path."""

    job: str
    words: str
    artifact: str
    path: str


def across_cells(hosts: Sequence[Hosted], artifacts: Mapping[str, artifactsection.Declared]
                 ) -> dict[str, tuple[Compared, ...]]:
    """si#1261 (Marco, 2026-12-19, Q2 = P1): the advisory `test:host-gradle` members of the host jobs that write a
    record, grouped by their `target:`, the groups of two or more: a case fails on one system only beside another
    system that ran it. Derived, with no manifest key: the same test command run on two cells is the same suite. A
    member with no test result writes no record and is in no group; a group of one compares nothing and derives
    nothing."""
    groups: dict[str, list[Compared]] = {}
    for host in hosts:
        for line, leaf in host.leaves:
            if not (leaf.advisory and leaf.command == hostnative.TEST):
                continue
            for names in leaf.produces.values():
                for name in names:
                    declared = artifacts.get(name)
                    if declared is not None and artifactsection.is_a(declared.kind, "test-result") and declared.path:
                        groups.setdefault(str(leaf.with_.get("target", "")).strip(), []).append(
                            Compared(host.key, line, name, declared.path))
    return {target: tuple(each) for target, each in groups.items() if len(each) > 1}


def _host_job(host: Hosted, commit: workflowschema.Job, where: str,
              compared: Sequence[tuple[str, Compared]] = ()) -> workflowschema.Job:
    """si#686: one host job: the launcher provisioned, the tag cut in its checkout and the version stamped as the
    release job does (firn#1133 item 4: otherwise `--version` names a describe), then the aggregate's leaves. On the
    commit the `commit` job fixed; its token reads what the catalogue gives its commands beside `contents: read`
    (`cipipeline.read_scopes`, si#1301) and writes nothing, since nothing here publishes. si#1261: each
    member in `compared` (target, record) hands its record on to `ACROSS_CELLS_JOB` right after it."""
    steps = [workflowschema.Step(kernel_step=PROVISION), workflowschema.Step(kernel_step=RELEASE_CUT),
             workflowschema.Step(kernel_step=RELEASE_STAMP)]
    for line, leaf in host.leaves:
        steps.append(_leaf_step(leaf, line, where))
        steps += [workflowschema.Step(kernel_step=ADVISORY_UPLOAD, artifact=record.artifact, command_words=line,
                                      condition="always()", params=(
                                          workflowschema.StepParam(param_name=RECORD_PARAM, param_value=record.path),
                                          workflowschema.StepParam(param_name=TARGET_PARAM, param_value=target)))
                  for target, record in compared if record.job == host.key and record.words == line]
    return workflowschema.Job(
        key=host.key, runner=workflowschema.Runner(kind=workflowschema.RUNNER_KINDS[host.runner.kind],
                                                   labels=host.labels),
        step=tuple(steps), needs=(commit,), checkout_ref=HOST_COMMIT_REF, env=(_VERSION_ENV,),
        timeout_minutes=host.timeout_minutes or workflowgen.RELEASE_TIMEOUT_MINUTES,
        permission=(*_permissions({"contents": "read"}),
                    *cipipeline.read_scopes(leaf for _, leaf in host.leaves)))


def derive(manifest: Manifest, data: Mapping[str, object],
           entry: workflowgen.Workflow | None, *, rollouts: Sequence[str] = (),
           nightlies: Sequence[tuple[str, Mapping[str, str]]] = ()) -> workflowschema.Workflow:
    """The release workflow of the manifest's ReleaseTask as the model: one dispatch trigger, the workflow's
    token scopes and the job `release`: the cut, the stamp, the aggregate's plan, the dry-run tail and the
    test archive; then `artifacts` (si#789, `producers_on_tag`), one job per `promotions` leaf (si#916) and the
    website's jobs, where they apply, and last `rollout`, which dispatches the workflow files `rollouts` names
    (si#786, `_rollout_dispatch`). `entry`
    is the declared `workflows: release:` (its jobs are `to_workflow`'s), or None.

    si#1167 (Marco, 2026-12-14, option A): `nightlies` are the nightly files (`cipipeline.nightly_runs`) with the
    token scopes their jobs ask for. Each is run by a job of its own right after `release`, on the commit `release`
    fixed (`_nightly_jobs`), and every later job but `artifacts` - each promotion, the website's, the rollout and
    (`to_workflow`) every job declared beside the release - waits for all of them.

    The job's machine is the aggregate's `ci: { runner: }`, or else the product's top-level `runner:`
    (`cipipeline.runner_of`); its emulation and time limit are `ci: { emulates:, timeout_minutes: }`, the limit
    `workflowgen.RELEASE_TIMEOUT_MINUTES` when unwritten.

    What a plan cannot say is added here:
    - a leaf whose command `publishes:` is skipped on a dry run (si#490 decision 5), after a step that runs its
      `--dry-run` there for `REHEARSED_IN_THE_RELEASE_JOB` (si#1284);
    - a `token: github` leaf, and only that one, gets the run's GITHUB_TOKEN (decision 4);
    - a leaf whose command declares `env: pass:` gets those names from the secrets of the same names, in its
      own `env:`, and the job checks first that each is set (si#836, `cipipeline.passed_secrets`);
    - a leaf taking a passed parameter unpinned gets it as `"$RELEASE_VERSION"`, the CLI's own reading of
      `passes:` (si#433), so `release all --tag v1.4.0` and the workflow hand the same leaves the version;
    - a first leaf that is `release:check` runs BEFORE the cut and the stamp (si#487). Left after them, a
      malformed version or another version tag at HEAD would fail in shell with the shell's message, and the
      check would never speak. The load holds it first (`ports._check_release_first`), so this moves no
      member past another; it only places the two kernel steps after it.

    Every refusal here is a DIAGNOSIS: each names a release that would reach no command with its version, hand a
    leaf a wrong value, release past a member nobody ran, or register an emulator where it cannot be registered
    (#722). `_the_release` and `_refuse_beside_the_release` say their own kinds."""
    words, spec = _the_release(manifest)
    if entry is not None:
        _refuse_beside_the_release(entry, words, rollouts, spec.ci.native)
    where = f"release aggregate '{words}'"
    if "tag" not in spec.passes:
        raise ValueError(
            f"{where} passes no `tag`, so the version would reach no command - add `passes: [tag]` to the aggregate")
    if set(spec.passes) - {"tag"}:
        # A dispatch carries the version and nothing else, so every other passed parameter would reach its
        # leaves with no value - or, handed the version, with a wrong one.
        raise ValueError(
            f"{where} passes {', '.join(sorted(set(spec.passes) - {'tag'}))}, and a dispatch carries only the "
            f"version - pin it on the leaves with `with:`, or pass only `tag`")
    refuse_what_folds(manifest, words)
    own = runner_of(spec.ci)
    runner, labels = own or cipipeline.runner_of(data)
    # si#997: the product runner's `python:` describes that machine, so a release on a machine of its own gets none.
    python = "" if own else cipipeline.python_of(data)
    workflowgen._refuse_emulates_where_it_cannot_register(runner, spec.ci.emulates, where)
    artifacts = artifactsection.declared(data)
    # si#686: the members on a host of their own run in jobs of their own, before this one.
    hosts = hosted(manifest, spec, where)
    elsewhere = {line for host in hosts for line, _ in host.leaves}
    planned = tuple(pair for pair in workflowgen._leaves(manifest, workflowgen.Step(command=words), where)
                    if pair[0] not in elsewhere)
    _refuse_a_library_before_its_image(planned, data, where)
    # si#1321: what the plan holds for a platform of `ci: native:` runs on that machine, before this job.
    placed = _on_machines([cipipeline.Leaf(*pair) for pair in planned], spec.ci.native, artifacts, where,
                          workflowgen.RELEASE_JOB, {name for _, leaf in _preparations(manifest, where)
                                                    for names in leaf.produces.values() for name in names})
    natives = {platform: on for platform, on in placed.items() if platform and on}
    _refuse_what_cannot_move(manifest, data, planned, natives, where)
    leaves = tuple((leaf.words, leaf.spec) for leaf, _ in placed[""])
    narrowed = [params for _, params in placed[""]]
    lifted = 1 if leaves and leaves[0][1].command == workflowgen.RELEASE_CHECK else 0
    prepares = _prepare(manifest, runner.platform)
    steps: list[workflowschema.Step] = []
    notes = ""
    # si#916 (Marco, 2026-12-08): a promotion's secrets are checked here, before the cut, so a missing one stops
    # the release before the tag rather than in the promotion job after it.
    passes_secrets = any(cipipeline.passed_secrets(leaf.spec, leaf.words, f"release job '{_job_key(leaf)}'")
                         or registry_of(leaf.spec, data) != vsix.OPEN_VSX
                         for leaf in _promotions(manifest, (words, spec), entry)) or any(map(_passes_secrets, prepares))
    # si#1321: and so are those of the jobs that build on the tag what a promotion pushes.
    passes_secrets = passes_secrets or any(cipipeline.passed_secrets(leaf.spec, leaf.words, f"release job '{ARTIFACTS_JOB}'")
                                           for leaf in _on_tag(manifest, data)[0])
    for line, leaf in planned:
        if leaf.unattended is not True:
            raise ValueError(
                f"{where}: '{line}' cannot run in the release job unattended - it declares `unattended: "
                f"{str(leaf.unattended).lower() if leaf.unattended is not None else '(nothing)'}`, and a "
                f"release member that is skipped would release past it; declare `unattended: true` or "
                f"take it out of '{words}'")
    for index, (line, leaf) in enumerate(leaves):
        step = _with_registry(_leaf_step(leaf, line, where), registry_of(leaf, data))
        step = replace(step, params=(*step.params, *narrowed[index]))
        passes_secrets = passes_secrets or _passes_secrets(step)
        steps += rehearsed(step, leaf, [each for _, each in leaves[:index]], where, line)
        if leaf.command == "release:notes" and not notes:
            produced = leaf.produces.get("release-notes", ())
            notes = artifacts[produced[0]].path if produced and produced[0] in artifacts else ""
    if natives:
        steps = _joined_before_anything_is_out(steps, natives, lifted)
    steps[lifted:lifted] = [workflowschema.Step(kernel_step=RELEASE_CUT), workflowschema.Step(kernel_step=RELEASE_STAMP)]
    # si#1170: the commit is fixed and checked out before the launcher is provisioned, so nothing in the job runs on
    # another commit than the release's.
    # si#1170 decision 8: the App token, minted right before every `release tag` when the secrets are there.
    tags = [at for at, step in enumerate(steps) if isinstance(step.task, Task) and step.task.command == TAG_COMMAND]
    for at in reversed(tags):
        cut = steps[at]
        steps[at] = replace(cut, env=(*cut.env, workflowschema.RunnerEnv(
            env_name=workflowgen.APP_TOKEN_ENV, env_value=f"${{{{ steps.{APP_TOKEN_ID}.outputs.token }}}}"),
            workflowschema.RunnerEnv(env_name=TAG_TOKEN_ENV, env_value=f"${{{{ steps.{APP_ID}.outputs.token }}}}")))
        steps.insert(at, workflowschema.Step(kernel_step=RELEASE_APP_TOKEN, condition=cut.condition))
    steps[0:0] = [*((workflowschema.Step(kernel_step=RELEASE_APP),) if tags else ()),
                  workflowschema.Step(kernel_step=RELEASE_COMMIT, step_id=COMMIT_OUTPUT, params=(
                      *((workflowschema.StepParam(param_name=TAG_TOKEN_PARAM, param_value=APP_ID),) if tags else ()),
                      *((workflowschema.StepParam(param_name=COMMIT_FROM_JOB, param_value=COMMIT_JOB),)
                        if hosts or natives else ()))),
                  workflowschema.Step(kernel_step=PROVISION), *prepares]
    if spec.ci.emulates:
        steps.insert(0, workflowschema.Step(kernel_step=EMULATION))
    if passes_secrets:
        steps.insert(0, workflowschema.Step(kernel_step=PASS_SECRETS_CHECK))
    steps.append(workflowschema.Step(kernel_step=DRY_RUN_TAIL, condition=_DRY_RUN, params=(
        (workflowschema.StepParam(param_name=NOTES_PARAM, param_value=notes),) if notes else ())))
    # si#789: the archive follows the tests the PLAN runs. A product whose aggregate runs no test and does not name
    # `test:report` has nothing in this job to report on, and the step would archive an empty report.
    if any(leaf.command == workflowgen.REPORT_COMMAND for _, leaf in leaves) or (
            cipipeline.reporter(manifest) and cipipeline._levels_of(manifest, data, [line for line, _ in leaves])):
        steps.append(workflowschema.Step(kernel_step=REPORT))
    # si#719: the workflow-level block is the default of every job without its own (`contents: read` when the
    # product declares none); the job's own block replaces it, so a scope the product declared there is carried
    # over. si#984: the scopes the release needs are those the catalogue gives the commands it runs
    # (`artifactschema.PERMISSIONS`), and each wins over a lower default, never over a higher one.
    declared = entry.extras.get("permissions") if entry is not None else None
    workflow_scopes = ({str(k): str(v) for k, v in declared.items()} if isinstance(declared, Mapping)
                       else dict(workflowgen._WORKFLOW_DEFAULT_PERMISSIONS))
    job = workflowschema.Job(
        key=workflowgen.RELEASE_JOB,
        runner=workflowschema.Runner(kind=workflowschema.RUNNER_KINDS[runner.kind], labels=labels, python=python),
        step=tuple(steps), timeout_minutes=spec.ci.timeout_minutes or workflowgen.RELEASE_TIMEOUT_MINUTES,
        # si#1170: `actions: read`, for the commit step's question to the runs of ci.yml.
        permission=_permissions(_raised({"contents": "read", **workflow_scopes}, {"actions": "read"},
                                        *(cipipeline.scopes_of(leaf) for _, leaf in leaves))),
        env=(_VERSION_ENV,))
    early: tuple[workflowschema.Job, ...] = ()
    if hosts or natives:
        # si#686: the commit is fixed once, in a job of its own, on the release job's machine with no launcher; the
        # host jobs and `release` take it. The App's step stays where `release tag` is, and the commit step asks it.
        commit = workflowschema.Job(
            key=COMMIT_JOB, runner=replace(job.runner, python=""), starts_no_container=True,
            step=(*((workflowschema.Step(kernel_step=RELEASE_APP),) if tags else ()),
                  workflowschema.Step(kernel_step=RELEASE_COMMIT, step_id=COMMIT_OUTPUT, params=(
                      (workflowschema.StepParam(param_name=TAG_TOKEN_PARAM, param_value=APP_ID),) if tags else ()))),
            timeout_minutes=COMMIT_TIMEOUT_MINUTES, env=(_VERSION_ENV,),
            permission=_permissions({"contents": "read", "actions": "read"}))
        compared = [(target, record) for target, records in across_cells(hosts, artifacts).items()
                    for record in records]
        host_jobs = tuple(_host_job(host, commit, where, compared) for host in hosts)
        early = (commit, *host_jobs, *(_native_planned_job(manifest, spec, commit, platform, on)
                                       for platform, on in natives.items()))
        # Every host job, not only those whose output the release consumes (the hand-off adds those): a smoke-only
        # host job that failed, or never got a machine, must stop the release, or a smoke nobody ran reads green.
        job = replace(job, needs=(*early, *job.needs))
        if compared:
            # si#1261: after the host jobs and needed by nothing, so it never holds the release.
            labels_of = runners.resolve(ACROSS_CELLS_RUNNER, "si#1261")[1]
            early = (*early, workflowschema.Job(
                key=ACROSS_CELLS_JOB,
                runner=workflowschema.Runner(kind=workflowschema.RUNNER_KINDS[ACROSS_CELLS_RUNNER], labels=labels_of),
                step=(workflowschema.Step(kernel_step=ADVISORY_COMPARE),),
                needs=tuple(each for each in host_jobs if any(record.job == each.key for _, record in compared)),
                condition="always()", no_checkout=True, starts_no_container=True,
                timeout_minutes=ACROSS_CELLS_TIMEOUT_MINUTES, permission=_permissions({"contents": "read"})))
    path = entry.path if entry is not None else f"{workflowgen.DIRECTORY}/{workflowgen.RELEASE_KEY}.yml"
    title = entry.name if entry is not None else workflowgen.RELEASE_KEY
    built = _artifacts(manifest, data, (words, spec), job, tuple(natives))
    promoted = _promotion_jobs(manifest, data, entry, job, leaves, built, rollouts)
    tested = _nightly_jobs(nightlies, job)
    later = (*built, *(_after_the_test(later_job, tested) for later_job in (
        *promoted, *_website(manifest, data, entry, job, promoted),
        *_pages_refresh(manifest, data, entry, job, promoted), *_rollout_dispatch(
            entry, job, rollouts, _deployable(manifest, data, (words, spec), entry, promoted)))))
    # si#1193: decided once in `release`, handed to what moves a latest pointer.
    job, later = _newest_handed(job, later)
    return logged_in(workflowschema.Workflow(
        path=path, title=title, trigger=(TRIGGER,),
        job=_carrying(manifest, data, _one_report(
            manifest, data, (job, *tested, *(_on_the_commit(later_job, job) for later_job in later), *early))),
        permission=_permissions(workflow_scopes)), manifest, data)


def _prepared(job: workflowschema.Job) -> tuple[str, ...]:
    """The commands a job's `ci: prepare:` steps (`PREPARE`) run, in order."""
    return tuple(param.param_value for step in job.step if step.kernel_step == PREPARE
                 for param in step.params if param.param_name == PREPARE_PARAM)


def _runs_the_product(step: workflowschema.Step) -> bool:
    return step.task is not None or step.kernel_step == PREPARE


def logged_in(model: workflowschema.Workflow, manifest: Manifest,
              data: Mapping[str, object]) -> workflowschema.Workflow:
    """si#1135: `model` (release.yml or pages.yml) with the registry pull (`cipipeline.REGISTRY_PULL`, option D: the
    si#1130 login, pulling the job's pins and keeping nothing on disk past its own step) in
    every job whose leaves name an image the manifest pins on ghcr.io that the job does not build itself
    (`cipipeline.job_pins`, `named`). Narrower than the ci.yml, gate and cadence derivations, which log in wherever
    the manifest pins one, since a test suite pulls images no leaf names (si#1130): a release or site job runs no
    suite, and asking for every pin was measured red (biz-cockpit's never-published gate image). The first release
    job that pulls a private ghcr.io image none of its leaves names reopens this. The step goes right before
    the job's first product command or `ci: prepare:` step, after the render's docker preflight and the launcher's
    provisioning (`PROVISION`). Such a job's token is given
    `packages: read` in its own `permissions:`, which replaces the workflow's, and the workflow's too where a job
    without its own logs in. Left out: a job that only calls a nightly file (that file logs in itself), one with no
    checkout, and a job on a GitHub-hosted platform cell (`workflowgen.host_cell`), which has no docker to pull with
    (si#686). Unchanged where no job logs in."""
    login = workflowschema.Step(kernel_step=cipipeline.REGISTRY_PULL)
    jobs: list[workflowschema.Job] = []
    raised = False
    for job in model.job:
        kind = next(name for name, known in workflowschema.RUNNER_KINDS.items() if known is job.runner.kind)
        first = next((at for at, step in enumerate(job.step) if _runs_the_product(step)), None)
        if (job.call is not None or job.no_checkout or first is None
                or workflowgen.host_cell(runners.TABLE[kind]) is not None
                or not cipipeline.job_pins(manifest, data, job, _prepared(job))):
            jobs.append(job)
            continue
        raised = raised or not job.permission
        jobs.append(replace(job, step=(*job.step[:first], login, *job.step[first:]),
                            permission=cipipeline.reading_packages(job.permission) if job.permission else ()))
    if all(new is old for new, old in zip(jobs, model.job)):
        return model
    return replace(model, job=tuple(jobs),
                   permission=cipipeline.reading_packages(model.permission) if raised else model.permission)


def _nightly_jobs(nightlies: Sequence[tuple[str, Mapping[str, str]]],
                  release: workflowschema.Job) -> tuple[workflowschema.Job, ...]:
    """si#1167: one job per nightly file, named after it, that runs the file (`WorkflowCall`) after `release` with the
    commit `release` fixed (`COMMIT_REF`) as its `commit` input and this run's secrets, under the scopes the file's
    jobs ask for (a called workflow can lower its caller's scopes, never raise them). A rehearsal runs it too: the
    rehearsed promotions wait for it as a real run's do."""
    return tuple(workflowschema.Job(
        key=path.rsplit("/", 1)[-1].removesuffix(".yml"), runner=release.runner, needs=(release,), no_checkout=True,
        permission=_permissions(scopes),
        call=workflowschema.WorkflowCall(workflow=path, inherit_secrets=True, inputs=(workflowschema.StepParam(
            param_name=cipipeline.CALL_INPUT, param_value=COMMIT_REF),)))
        for path, scopes in nightlies)


def _after_the_test(job: workflowschema.Job, tested: Sequence[workflowschema.Job]) -> workflowschema.Job:
    """si#1167: `job` waiting for every nightly job in `tested` beside what it already needs."""
    if not tested:
        return job
    return replace(job, needs=(*job.needs, *(test for test in tested if all(need.key != test.key for need in job.needs))))


def _on_the_commit(job: workflowschema.Job, release: workflowschema.Job) -> workflowschema.Job:
    """si#1170: a later job of the release on the commit the `release` job fixed - its checkout takes `COMMIT_REF`,
    and it needs `release`, whose output that is (GitHub hands a job the outputs of the jobs it needs, and only
    those). A job with no checkout is left as it is."""
    if job.no_checkout:
        return job
    needs = job.needs if any(need.key == release.key for need in job.needs) else (release, *job.needs)
    return replace(job, needs=needs, checkout_ref=COMMIT_REF)


def _prepare(manifest: Manifest, platform: str) -> list[workflowschema.Step]:
    """F5 (si#992, Marco, 2026-12-08): the preparation steps of a derived release job that runs a command, one per
    command `ci: prepare:` names, in that order; none without the key, and none on a machine that is a platform cell
    (`platform`, the job's runner kind's: si#1247, `cipipeline.UNPREPARED_NOTE`), as ci.yml's jobs there get none.
    Kernel steps, not command steps, so nothing that reads a job's commands (a promotion's note) takes one for the
    job's own. Each carries its leaves' `env:` (si#1370, `cipipeline.prepare_env`), without `ci: env:`, which no
    step of release.yml takes (`_leaf_step`); the secrets check reads it there (`_runs_the_product`)."""
    if platform:
        return []
    return [workflowschema.Step(kernel_step=PREPARE, command_words=words, params=(
        workflowschema.StepParam(param_name=PREPARE_PARAM, param_value=words),),
        env=cipipeline.prepare_env(manifest, words, f"workflow '{workflowgen.RELEASE_KEY}'", literals=False))
        for words in manifest.prepare]


def _deployable(manifest: Manifest, data: Mapping[str, object], release: tuple[str, ReleaseTask],
                entry: workflowgen.Workflow | None, promoted: Sequence[workflowschema.Job]
                ) -> tuple[workflowschema.Job, ...]:
    """si#1495: the jobs among `promoted` that publish what a deployment fetches: an image, or the artifact `deploy:
    source:` names. One that says what it takes and takes neither (a marketplace's package) does not hold a rollout,
    which is the rule `docs` has (si#638). One that does not say is waited for."""
    kinds = artifactsection.declared(data)
    fetched = {name for name, each in kinds.items() if each.kind == "image"} | {deployment.source_name(data)}
    publishing = set()
    for leaf in _promotions(manifest, release, entry):
        taken = {name for names in leaf.spec.consumes.values() for name in names}
        if not taken or taken & fetched:
            publishing.add(_job_key(leaf))
    return tuple(job for job in promoted if job.key in publishing)


def _rollout_dispatch(entry: workflowgen.Workflow | None, release: workflowschema.Job,
                      rollouts: Sequence[str], publishing: Sequence[workflowschema.Job] = ()
                      ) -> tuple[workflowschema.Job, ...]:
    """si#786 (Marco, 2026-12-07, option A): the `rollout` job, or none without a rollout.

    It needs `release`, every job declared beside it and every derived job in `publishing` (si#1495), so a rollout
    starts only after everything it can deploy is out, and not after a publish failed. Skipped on a rehearsal, which publishes nothing. On the
    release's machine (si#1469), which has `gh` for the release's own questions: on a hosted one a private product's
    rollout would wait for the account's minutes. It takes no checkout and starts no container,
    and its token's one scope, `actions: write`, is what `gh workflow run` needs."""
    if not rollouts:
        return ()
    return (workflowschema.Job(
        key=ROLLOUT_JOB, runner=replace(release.runner, python=""),
        needs=(release, *publishing), needs_declared=tuple(job.name for job in entry.jobs) if entry is not None else (),
        condition=_NOT_DRY_RUN, timeout_minutes=ROLLOUT_TIMEOUT_MINUTES, no_checkout=True, starts_no_container=True,
        permission=_permissions({"actions": "write"}), env=(_VERSION_ENV,),
        step=tuple(workflowschema.Step(kernel_step=ROLLOUT_DISPATCH, params=(
            workflowschema.StepParam(param_name=WORKFLOW_PARAM, param_value=path.rsplit("/", 1)[-1]),))
            for path in rollouts)),)


def _leaf_step(leaf: Task, line: str, where: str, *, versioned: bool = True) -> workflowschema.Step:
    """One release-workflow leaf as a model step, the same in `release` and `artifacts` (si#789):
    - skipped on a dry run where its command `publishes:` (si#490 decision 5);
    - the run's GITHUB_TOKEN for a `token: github` leaf, and only that one (decision 4);
    - its `env: pass:` names from the secrets of the same names, in its own `env:` (si#836, `cipipeline.passed_secrets`);
    - a passed `tag` taken unpinned bound to `"$RELEASE_VERSION"`, the CLI's own reading of `passes:` (si#433).
    No `ci: params:`: those narrow a CI run, and the release builds what it publishes. si#1286: not `versioned`, in a
    release per platform, which is started with no version: a `tag` stays its entry's `tag:` or `tag_from:`."""
    env = cipipeline.leaf_env(leaf, line, where)
    # The takers are read off the body's signature, as `cli.receivers` reads them, so the command line
    # and the workflow hand the same leaves the version (final review of si#490, Important 3).
    takes = {p.name for p in signatures.bindable(work.body_of(leaf, where=f"{where}, '{line}'"))}
    params = ((workflowschema.StepParam(param_name="tag", param_env=workflowgen.RELEASE_ENV),)
              if versioned and "tag" in takes and "tag" not in leaf.with_ else ())
    return workflowschema.Step(task=leaf, command_words=line, condition=_NOT_DRY_RUN if leaf.publishes else "",
                               env=env, params=params, advisory=leaf.advisory)


def rehearsed(step: workflowschema.Step, leaf: Task, before: Sequence[Task], where: str,
              line: str) -> list[workflowschema.Step]:
    """`step` as a release job runs it after the leaves `before`, with what stands in for it on a rehearsal."""
    return [*_rehearsed_with_the_token(step, leaf, where, line),
            *(_rehearsed_without_the_asset(step, leaf, line) if leaf.command in taskgen.REHEARSED_UNPUBLISHED else
              _rehearsed_from_the_build(step, leaf, before, where, line))]


def _rehearsed_with_the_token(step: workflowschema.Step, leaf: Task, where: str,
                              line: str) -> list[workflowschema.Step]:
    """si#1284: the step before `step` that runs its `--dry-run` on a rehearsal, for a leaf
    `REHEARSED_IN_THE_RELEASE_JOB` names; none where `with:` pins `dry_run`. It keeps `step`'s env - the run's
    token, and the `PLANNED` mark without which a command with a `depends_on:` would run its plan again (si#1126) -
    but the secrets its `env: pass:` names: none is needed to read."""
    takes = {p.name for p in signatures.bindable(work.body_of(leaf, where=f"{where}, '{line}'"))}
    if leaf.command not in REHEARSED_IN_THE_RELEASE_JOB or DRY_RUN_PARAM not in takes or DRY_RUN_PARAM in leaf.with_:
        return []
    return [replace(step, condition=_DRY_RUN, env=tuple(each for each in step.env if not _is_passed_secret(each)),
                    params=(*step.params, workflowschema.StepParam(param_name=DRY_RUN_PARAM, param_value="true")))]


def _rehearsed_without_the_asset(step: workflowschema.Step, leaf: Task, line: str) -> list[workflowschema.Step]:
    """si#1300: `step` as it is, or, for a leaf `taskgen.REHEARSED_UNPUBLISHED` names, twice: its `--dry-run` on a
    rehearsal, where `release:github-attach` attached nothing to read, and the real run under the negation. The
    rehearsal keeps `step`'s env - the `PLANNED` mark without which a command with a `depends_on:` would run its plan
    again (si#1126) - but the secrets its `env: pass:` names, and the test's gets no token either: it asks
    GitHub nothing, while the build reads the repository's description. After the test's, `FORMULA_NOT_CHECKED`. Once
    where `with:` pins `dry_run`, and for `where: host`, which reads no asset."""
    if (leaf.command not in taskgen.REHEARSED_UNPUBLISHED or DRY_RUN_PARAM in leaf.with_
            or leaf.with_.get("where") == "host"):
        return [step]
    tests = leaf.command == homebrewbinary.CHECK
    env = tuple(each for each in step.env
                if not _is_passed_secret(each) and not (tests and each.env_name == _GITHUB_TOKEN))
    rehearsed = replace(step, condition=_DRY_RUN, env=env, params=(
        *step.params, workflowschema.StepParam(param_name=DRY_RUN_PARAM, param_value="true")))
    said = ((workflowschema.Step(kernel_step=FORMULA_NOT_CHECKED, condition=_DRY_RUN, command_words=line),)
            if tests else ())
    return [rehearsed, *said, replace(step, condition=_NOT_DRY_RUN)]


def _rehearsed_from_the_build(step: workflowschema.Step, leaf: Task, before: Sequence[Task],
                              where: str, line: str) -> list[workflowschema.Step]:
    """si#1183: `step` as the release job runs it - once, or, for a leaf `REHEARSED_FROM_THE_BUILD` names that reads
    the image a `release:image` in `before` publishes, twice: on a rehearsal reading this job's build, which is all
    there is since the push is skipped, and on the real run reading the published image. A rehearsal that ran the
    copy against the registry was red whatever the order (si#1182 holds the order of the real run)."""
    branch = REHEARSED_FROM_THE_BUILD.get(leaf.command or "")
    if branch is None:
        return [step]
    name, dry, wet = branch
    task_name, port = PUBLISHER_AND_PORT
    takes = {p.name for p in signatures.bindable(work.body_of(leaf, where=f"{where}, '{line}'"))}
    read = set(leaf.consumes.get(port, ()))
    pushed = any(each.command == task_name and read & set(each.consumes.get(port, ())) for each in before)
    if name not in takes or name in leaf.with_ or "tag" in leaf.with_ or not pushed:
        return [step]
    return [replace(step, condition=_DRY_RUN, params=(*step.params, workflowschema.StepParam(param_name=name,
                                                                                             param_value=dry))),
            replace(step, condition=_NOT_DRY_RUN, params=(*step.params, workflowschema.StepParam(param_name=name,
                                                                                                 param_value=wet)))]


def _passes_secrets(step: workflowschema.Step) -> bool:
    """True when the step reads a secret through `env: pass:` (the run's GITHUB_TOKEN is not one)."""
    return any(_is_passed_secret(env) for env in step.env)


def _is_passed_secret(env: workflowschema.RunnerEnv) -> bool:
    """Whether `env` is a secret of its own name that is not the run's GITHUB_TOKEN: an `env: pass:` one."""
    return env.env_name != _GITHUB_TOKEN and env.env_value == _SECRET.format(name=env.env_name)


def registry_of(leaf: Task, data: Mapping[str, object]) -> vsix.Registry:
    """si#1122: the registry a `release:open-vsx` leaf publishes to, read off the `kind: vsix` entry it consumes
    (`vsixregistry.declared`); `vsix.OPEN_VSX` for any other leaf."""
    if leaf.command != vsixregistry.COORDINATE:
        return vsix.OPEN_VSX
    return vsixregistry.declared(data, vsixregistry.published(leaf.consumes, leaf.with_.get("name")))


def registry_variable(variable: str) -> str:
    """si#1122: the expression a derived step reads the registry's URL through - the repository variable of that
    name, else the secret, so the product may keep it as either."""
    return f"${{{{ vars.{variable} || secrets.{variable} }}}}"


def _with_registry(step: workflowschema.Step, registry: vsix.Registry, *, secret: bool = True) -> workflowschema.Step:
    """si#1122: `step` with what its registry reads from the run: `url_from:`'s variable (never a secret the check
    asks for: unset, the job is skipped) and, unless `secret` is False (a rehearsal holds none), `token_from:`'s
    secret, which the `release` job checks. The step unchanged for open-vsx.org, which reads `env: pass:` alone."""
    if registry == vsix.OPEN_VSX:
        return step
    env = [each for each in step.env if each.env_name != registry.url_from or not registry.url_from]
    if registry.url_from:
        env.append(workflowschema.RunnerEnv(env_name=registry.url_from, env_value=registry_variable(registry.url_from)))
    if secret and not any(each.env_name == registry.token for each in env):
        env.append(workflowschema.RunnerEnv(env_name=registry.token, env_value=_SECRET.format(name=registry.token)))
    return replace(step, env=tuple(env))


def gates(manifest: Manifest, data: Mapping[str, object]) -> dict[str, tuple[str, str, str]]:
    """si#1122: the promotion jobs skipped while a variable is unset - job key -> (the variable, the command words,
    the token not checked then) - for each promotion whose registry is `url_from:`. {} where none is."""
    found = _derived_release(manifest, data)
    if found is None:
        return {}
    return {_job_key(leaf): (registry.url_from, leaf.words, registry.token)
            for leaf in _promotions(manifest, *found)
            for registry in (registry_of(leaf.spec, data),) if registry.url_from}


def _gate_condition(variable: str) -> str:
    """si#1122: a gated promotion job's `if:`, the `release` job's verdict on the variable."""
    return f"needs.{workflowgen.RELEASE_JOB}.outputs.{variable} == 'true'"


def _declared_steps(manifest: Manifest, entry: workflowgen.Workflow | None
                    ) -> list[tuple[workflowgen.Job, workflowgen.Step]]:
    """Each declared `workflows: release:` job with its steps as render runs them: a `derive:` step expanded into
    the steps its groups imply (`workflowgen._expanded`), so what such a step makes counts as made in the run
    (si#1093 review)."""
    return [(job, step) for job in (entry.jobs if entry is not None else ())
            for step in workflowgen._expanded(job, manifest, f"workflow '{workflowgen.RELEASE_KEY}', job '{job.name}'")]


def _release_steps(manifest: Manifest, data: Mapping[str, object]) -> tuple[workflowgen.Step, ...]:
    """The command steps release.yml runs, as `workflowgen.Step`s: the ReleaseTask, every command step of the
    jobs declared under `workflows: release:`, each promotion (si#916), and the `website: by:` of the derived `docs`
    job; () where no
    release.yml is derived (no ReleaseTask, or a release declined by `exception:`)."""
    found = release_tasks(manifest)
    if not found:
        return ()
    entry = next((w for w in workflowgen.parse(data) if w.key == workflowgen.RELEASE_KEY), None)
    if entry is not None and not entry.generated:
        return ()
    words, _ = found[0]
    promoted = _promotions(manifest, found[0], entry)
    steps = [workflowgen.Step(command=words), *(step for _, step in _declared_steps(manifest, entry)),
             *(workflowgen.Step(command=leaf.words) for leaf in promoted),
             *(workflowgen.Step(command=producer.words)
               for producers in _placed(manifest, found[0], entry, promoted).values() for producer in producers)]
    pages = site.pages(data)
    if pages is not None and pages.on == site.PAGES_RELEASE:
        steps.append(workflowgen.Step(command=pages.by))
    return tuple(steps)


class LeftOut(NamedTuple):
    """si#920: an artifact that release.yml consumes and nothing in the run builds. `consumers` are the command
    words of the steps that consume it; `producers` each command that produces it, with why it is not run on the
    tag; `registry` whether it declares a `registry:` it is fetched from (si#1093: a note where it does, a refusal
    where it does not)."""

    artifact: str
    consumers: tuple[str, ...]
    producers: tuple[tuple[str, str], ...]
    registry: bool


def producers_on_tag(manifest: Manifest, data: Mapping[str, object]) -> tuple[cipipeline.Leaf, ...]:
    """si#789 (design 4.3): the CI leaves the release runs once more, on the tag, in `cipipeline.order`.

    A leaf is a candidate when ci.yml would run it: a `Task` in a `build` or `test` group of the CI area
    that declares no `ci: { skip: }` and runs unattended, and (si#1098) one whose skip has `cadence: tag` beside it,
    which no ci file runs and the tag does. Selected are the candidates that produce an artifact a
    leaf of release.yml consumes, registry images included,
    and with it the `evidence:` a release step consumes, which a test produces; then the producers of what a
    selected leaf consumes, so the job never consumes what nothing in this run built.

    What release.yml makes itself is not rebuilt here (design 4.3): everything any of its steps produces. The
    release aggregate's plan runs in the `release` job before this one, so what it makes is on the tag already
    (the notes, the tag, and a product whose aggregate still builds what it publishes); what a job declared under
    `workflows: release:` makes, such as simplon's formula, rendered after the PyPI upload, is made there and
    would otherwise be built twice in one run. () where no release.yml is derived or nothing it consumes is built
    by CI; then there is no `artifacts` job.

    A candidate that has not ruled on `unattended:` is refused where it is selected
    (`workflowgen.require_unattended`), because whether it may run on the tag is then unknown."""
    return _on_tag(manifest, data)[0]


def left_off_the_tag(manifest: Manifest, data: Mapping[str, object]) -> tuple[LeftOut, ...]:
    """si#920, si#1093: what release.yml consumes and nothing in the run builds, registry or not, because every
    producer of it is left off the tag: `unattended: false`, `ci: { skip: }`, or outside the build and test groups
    of `ci:`. With a `registry:`, `handoff.plan` exempts the artifact (it is fetched, not handed over), so the step
    takes whatever the registry holds and the workflow says so in a note (`LEFT_OUT_NOTE`). Without one the step
    would fail on a missing file, and `_artifacts` refuses it (`_refuse_unbuilt_on_tag`), naming each producer
    and why it is left off. () where nothing is left out."""
    return _on_tag(manifest, data)[1]


def _on_tag(manifest: Manifest, data: Mapping[str, object]) -> tuple[tuple[cipipeline.Leaf, ...], tuple[LeftOut, ...]]:
    """`producers_on_tag` and `left_off_the_tag`, from one walk over release.yml's command steps (`_release_steps`).
    A leaf on the tag alone (si#1098) is a candidate: release.yml is where it runs."""
    pairs = [pair for step in _release_steps(manifest, data)
             for pair in workflowgen._leaves(manifest, step, f"workflow '{workflowgen.RELEASE_KEY}'")]
    if not pairs:
        return (), ()
    candidates: list[cipipeline.Leaf] = []
    why: dict[str, str] = {}
    for group, members in manifest.tasks.items():
        in_ci = group.split(".", 1)[0] in cipipeline.CI_PHASES and manifest.area_of(group) == "ci"
        for name, spec in members.items():
            if not isinstance(spec, Task):
                continue
            words = cipipeline._words(group, name)
            if not in_ci:
                why[words] = f"it is in the '{group}' group, not a build or test group of `ci:`"
            elif spec.ci.skip and not manifest_load.on_tag_alone(spec.ci):
                why[words] = f"`ci: {{ skip: }}`: {spec.ci.skip}"
            else:
                candidates.append(cipipeline.Leaf(words, spec))
    own = {artifact for _, step in pairs for names in step.produces.values() for artifact in names}
    consumers: dict[str, list[str]] = {}
    for line, step in pairs:
        for names in step.consumes.values():
            for artifact in names:
                consumers.setdefault(artifact, []).append(line)
    wanted = set(consumers) - own
    chosen: list[cipipeline.Leaf] = []
    while True:
        found = [leaf for leaf in candidates if leaf not in chosen
                 and any(artifact in wanted for names in leaf.spec.produces.values() for artifact in names)]
        for leaf in found:
            workflowgen.require_unattended(leaf.spec, leaf.words, f"release job '{ARTIFACTS_JOB}'")
            if not leaf.spec.unattended:
                why[leaf.words] = "`unattended: false`"
        found = [leaf for leaf in found if leaf.spec.unattended]
        if not found:
            break
        chosen += found
        for leaf in found:
            for names in leaf.spec.consumes.values():
                for artifact in names:
                    consumers.setdefault(artifact, []).append(leaf.words)
        wanted |= {artifact for leaf in found for names in leaf.spec.consumes.values() for artifact in names} - own
    built = own | {artifact for leaf in chosen for names in leaf.spec.produces.values() for artifact in names}
    declared = artifactsection.declared(data)
    left = tuple(
        LeftOut(artifact, tuple(dict.fromkeys(consumers[artifact])),
                tuple((words, why[words]) for group, members in manifest.tasks.items()
                      for name, spec in members.items() if isinstance(spec, Task)
                      for words in (cipipeline._words(group, name),)
                      if any(artifact in names for names in spec.produces.values())),
                declared[artifact].registry)
        for artifact in sorted(wanted - built) if artifact in declared)
    return cipipeline.order([leaf for leaf in candidates if leaf in chosen]), left


#: si#920: said on the `artifacts` job, or on `release` where no `artifacts` job is derived, for each `LeftOut`.
LEFT_OUT_NOTE = """si#920: '{artifact}' is consumed by {consumers}, and nothing in this run builds it: {producers}.
It has a `registry:`, so the step takes whatever the registry holds, which nothing in this run put there
for the version being released."""


def _left_out_note(left: Sequence[LeftOut]) -> str:
    """The note `to_workflow` adds for what `left_off_the_tag` names with a `registry:`, wrapped as `_docs_note` is;
    "" for nothing left out. One without a `registry:` is `_refuse_unbuilt_on_tag`'s."""
    paragraphs = (LEFT_OUT_NOTE.format(artifact=item.artifact, consumers=_consumers(item), producers=_producers(item))
                  for item in left if item.registry)
    return "\n\n".join("\n".join(textwrap.wrap(text.replace("\n", " "), 104, break_on_hyphens=False))
                       for text in paragraphs)


def _consumers(item: LeftOut) -> str:
    return ", ".join(f"'{words}'" for words in item.consumers)


def _producers(item: LeftOut) -> str:
    return ("; ".join(f"'{words}' is left off the tag ({reason})" for words, reason in item.producers)
            or "no command produces it")


def _refuse_unbuilt_on_tag(left: Sequence[LeftOut], selected: Sequence[cipipeline.Leaf]) -> None:
    """si#1093: what release.yml consumes, nothing in the run builds and no registry holds is refused, naming each
    such artifact (one per line), its consumers and each producer with why it is left off the tag. A DIAGNOSIS: the
    consuming step would fail on a missing file, and `handoff.plan` already refused this workflow, later and without
    the why ("no job in this workflow produces it") - firn's `test builder-arm64` (`ci: { skip: }`) under a derived
    `release push-builder`. A declared release job is offered as a way out only where no consumer is a CI leaf of
    `selected`: such a consumer runs in ci.yml too, where a producer run only in release.yml makes nothing."""
    unbuilt = [item for item in left if not item.registry]
    if unbuilt:
        said = "".join(f"\n- '{item.artifact}' is consumed by {_consumers(item)}, and nothing in this run builds it: "
                       f"{_producers(item)}" for item in unbuilt)
        on_ci = {leaf.words for leaf in selected}
        declared = ("" if any(words in on_ci for item in unbuilt for words in item.consumers)
                    else f" run one in a job declared under `workflows: {workflowgen.RELEASE_KEY}:`,")
        raise ValueError(
            f"workflow '{workflowgen.RELEASE_KEY}' consumes what nothing in this run builds and no `registry:` holds "
            f"(si#1093):{said}\nThe step would fail on a missing file. A producer runs on the tag only when ci.yml "
            f"would run it: a build or test command of `ci:` with no `ci: {{ skip: }}` and `unattended: true`, or "
            f"one whose skip says `cadence: tag` beside it (si#1098). Let a "
            f"producer of it run on the tag,{declared} or give it a `registry:` it is fetched from")


def _manual_note(left: Sequence[cipipeline.Leaf]) -> str:
    """The note `to_workflow` adds for `left_to_a_person`, wrapped as `_left_out_note` is; "" for none."""
    return "\n\n".join("\n".join(textwrap.wrap(MANUAL_NOTE.format(words=leaf.words).replace("\n", " "), 104,
                                               break_on_hyphens=False)) for leaf in left)


#: The commands an image with `platforms:` is built, tested and asked by, which take one of them in `platform`.
_PER_PLATFORM = ("build:image", "test:image", "test:image-provenance")
#: What copies a file out of an image and what runs it: the file's `platform:` names their machine.
_ON_FILES = ("build:image-file", "test:file")


def _on_machines(selected: Sequence[cipipeline.Leaf], native: Sequence[str],
                 artifacts: Mapping[str, artifactsection.Declared], where: str, beside: str = ARTIFACTS_JOB,
                 prepared: Set[str] = frozenset()
                 ) -> dict[str, list[tuple[cipipeline.Leaf, tuple[workflowschema.StepParam, ...]]]]:
    """si#1321: which of `selected` run on which machine: a platform of `native` -> its leaves, "" -> those of the job
    `beside`, each with the parameters that narrow it.

    A command of `_PER_PLATFORM` about an image that declares the platform runs on both, each for its own; a leaf whose
    `with: platform:` names it, whatever its command (a product's own test of an image is known by nothing else), and what
    copies or runs a file of that platform, on the native machine alone. `platform: native` is no pin here: each machine
    is one platform, and all of them have to be tested, by a product's own command too (one that makes a file runs once, as
    any toolchain does). What publishes stays, and all else does too; what a native job
    takes of it is handed over like any other artifact, so a toolchain needs no image for the other platform.

    A file goes out once, so its test is of the copy that goes out. A platform's job of the aggregate runs before `release`
    and can be handed nothing of it: the `test:file` of a file `release` makes itself (cross-compiled, say), or that the
    preparations of every job make (`prepared`), stays in `release`. After the tag such a file crosses, and the test moves.

    The refusals are DIAGNOSES: a platform GitHub hosts no Linux machine for, and an image with more platforms left than
    the one a job builds."""
    placed: dict[str, list[tuple[cipipeline.Leaf, tuple[workflowschema.StepParam, ...]]]] = {
        "": [], **{platform: [] for platform in native}}
    everywhere: list[str] = []
    for platform in native:
        if platform not in NATIVE_CELLS:
            raise ValueError(f"{where} declares `ci: native: [{platform}]`, and GitHub has no hosted Linux machine for "
                             f"{platform} - it has them for {', '.join(NATIVE_CELLS)}. Register it with `ci: emulates:`")
    # The files `beside` makes itself, whatever the order they are listed in.
    kept = prepared | {name for leaf in selected if leaf.spec.command not in _ON_FILES
                       and not (str(leaf.spec.with_.get("platform") or "") in native and not leaf.spec.publishes)
                       for names in leaf.spec.produces.values() for name in names}
    for leaf in selected:
        bound = [name for names in (*leaf.spec.produces.values(), *leaf.spec.consumes.values()) for name in names]
        pinned = str(leaf.spec.with_.get("platform") or "")
        if pinned == image.NATIVE and leaf.spec.command not in (*_PER_PLATFORM, *_ON_FILES) and not leaf.spec.publishes and all(
                name in artifacts and artifacts[name].kind == "test-result"
                for names in leaf.spec.produces.values() for name in names):
            for on in placed.values():
                on.append((leaf, ()))
            everywhere.append(leaf.words)
            continue
        if pinned in native and not leaf.spec.publishes:
            placed[pinned].append((leaf, ()))
            continue
        if leaf.spec.command not in _PER_PLATFORM:
            files = {artifacts[name].platform for name in bound if name in artifacts and artifacts[name].platform}
            stays = beside == workflowgen.RELEASE_JOB and leaf.spec.command == "test:file" and kept & set(bound)
            only = [platform for platform in native if files == {platform}] if (
                leaf.spec.command in _ON_FILES and not stays) else []
            placed[only[0] if only else ""].append((leaf, ()))
            continue
        # The image it is about is bound, or named in `with:`; the archive and the record beside it have no platforms.
        named = [*bound, str(leaf.spec.with_.get("name") or "")]
        platforms = next((artifacts[name].platforms for name in named if name in artifacts and artifacts[name].platforms), ())
        mine = [platform for platform in native if platform in platforms]
        if (pinned and pinned != image.NATIVE) or not mine:
            placed[""].append((leaf, ()))
            continue
        rest = [platform for platform in platforms if platform not in mine]
        if len(rest) > 1:
            raise ValueError(
                f"{where} declares `ci: native: [{', '.join(native)}]`, and '{leaf.words}' would be left with "
                f"{', '.join(rest)} for the `{beside}` job, but beside a native job one job builds one platform "
                f"of it. Name all but one platform of the image in `native:`, or take the key off")
        for platform in (*mine, *rest):
            # A pinned parameter is no option of the command, and `native` says the same on the machine it runs on.
            narrow = [] if pinned else [workflowschema.StepParam(param_name="platform", param_value=platform)]
            if leaf.spec.produces.get("archive"):
                narrow.append(workflowschema.StepParam(param_name="part", param_value="true"))
            placed[platform if platform in mine else ""].append((leaf, tuple(narrow)))
    # A machine is worth its job for what is about its platform, not for a command that runs on any.
    return {platform: on if not platform or any(leaf.words not in everywhere for leaf, _ in on) else []
            for platform, on in placed.items()}


def _one_report(manifest: Manifest, data: Mapping[str, object],
                jobs: Sequence[workflowschema.Job]) -> tuple[workflowschema.Job, ...]:
    """The release's `jobs` with one report over all of them (si#450), as `cipipeline._one_report` makes ci.yml's. Where the
    release job alone runs tests it makes the report itself (`REPORT`) and is told which ones; otherwise each job hands its
    results on and a last job makes it, also when a job before the release was red. As strict as the step was: a report the
    product asked for and did not get is a red run."""
    leaf = cipipeline.reporter(manifest)
    own = {job.key: cipipeline._levels_of(manifest, data, {step.command_words for step in job.step if isinstance(step.task, Task)})
           for job in jobs}
    # si#1462: the failure list of a job is told which suites that job runs, as ci.yml's is.
    jobs = [replace(job, step=tuple(replace(step, env=(*step.env, workflowschema.RunnerEnv(
        env_name=runreport.HERE_ENV, env_value=cipipeline.suites_here(manifest, data, {
            each.command_words for each in job.step if isinstance(each.task, Task)}))))
        if isinstance(step.task, Task) and step.task.command == cipipeline.FAILURES_COMMAND else step
        for step in job.step)) for job in jobs]
    testing = [job for job in jobs if own[job.key]]
    if leaf is None or not testing:
        return tuple(jobs)
    if len(testing) == 1 and testing[0].key == workflowgen.RELEASE_JOB:
        here = workflowschema.RunnerEnv(env_name=runreport.HERE_ENV, env_value=json.dumps(own[workflowgen.RELEASE_JOB]))
        return tuple(replace(job, env=(*job.env, here)) if job is testing[0] else job for job in jobs)
    out = []
    for job in jobs:
        steps = tuple(step for step in job.step if step.kernel_step != REPORT and not (
            isinstance(step.task, Task) and step.task.command == workflowgen.REPORT_COMMAND))
        if job in testing:
            steps = (*steps, workflowschema.Step(kernel_step=cipipeline.RESULTS_UPLOAD))
        out.append(replace(job, step=steps))
    units = cipipeline.report_units(testing, own)
    fixes, ref = (COMMIT_JOB, HOST_COMMIT_REF) if any(job.key == COMMIT_JOB for job in jobs) else (workflowgen.RELEASE_JOB, COMMIT_REF)
    return (*out, workflowschema.Job(
        key=cipipeline.REPORT_JOB, runner=cipipeline.report_machine(data, jobs), checkout_ref=ref,
        needs_declared=tuple(dict.fromkeys((fixes, *(job.key for job in testing)))), condition="${{ !cancelled() }}",
        timeout_minutes=cipipeline.report_minutes(leaf),
        permission=(*_permissions({"contents": "read"}), *cipipeline.read_scopes((leaf.spec,))),
        env=(workflowschema.RunnerEnv(env_name=runreport.ATTEMPT_ENV, env_value=f"${{{{ {cipipeline._ATTEMPT} }}}}"),
             workflowschema.RunnerEnv(env_name=runreport.PLAN_ENV, env_value=json.dumps([unit._asdict() for unit in units])),
             workflowschema.RunnerEnv(env_name=runreport.NEEDS_ENV, env_value="${{ toJSON(needs) }}")),
        step=(workflowschema.Step(kernel_step=cipipeline.RESULTS_DOWNLOAD),
              replace(cipipeline._leaf_step(leaf, "release.yml"), command_words=leaf.words, condition="always()"),
              workflowschema.Step(kernel_step=cipipeline.REPORT_UPLOAD))))


#: si#1476: the report's own steps in the job that publishes, before the publish: how long fetching the other jobs' results may take.
REPORT_FETCH_MINUTES = 5
DOCUMENTS_MINUTES = 30
CARRIES_DOCUMENTS, CARRIES_REPORT = "release-documents", "release-report"
CARRIED_NOTES: Mapping[str, str] = {
    CARRIES_DOCUMENTS: """si#1476: the PDFs the GitHub Release carries. Rendered here, before anything is public, so one
that cannot be rendered stops the release while a re-run still starts clean. `with: { documents: false }`
on the command of `release:github-publish` says no.""",
    CARRIES_REPORT: """si#1476: the test report the GitHub Release carries, over what ran so far: a published release may
take no file later. It has a time limit, and its red stops nothing: the publish says when there is none.
In a repository that is not private it takes `with: { report: true }` on the command of `release:github-publish`."""}
GITHUB_PUBLISH = "release:github-publish"
_PRIVATE = "github.event.repository.private"


def _before(job: workflowschema.Job, jobs: Mapping[str, workflowschema.Job]) -> set[str]:
    """The keys of every job that has ended when `job` starts."""
    found: set[str] = set()
    open_ = [*(need.key for need in job.needs), *job.needs_declared]
    while open_:
        key = open_.pop()
        if key not in found:
            found.add(key)
            open_ += [*(need.key for need in jobs[key].needs), *jobs[key].needs_declared] if key in jobs else []
    return found


def _carrying(manifest: Manifest, data: Mapping[str, object], jobs: Sequence[workflowschema.Job]) -> tuple[workflowschema.Job, ...]:
    """si#1476: `jobs` with what the GitHub Release carries made in the job that publishes it, and no job more. The command attaches it
    (`releasefiles`). `jobs` as they are where no derived job runs `release:github-publish`, and where the product has neither documents
    nor a test that ran by then.

    The documents are rendered first thing after the tag is cut, unless the job renders them already. The report comes right before the
    publish, over the results of this job and of every job that ended before it: those hand theirs on, and the publishing job needs
    each of them by name, whose output says which attempt counts. On a rehearsal the `release` job runs the publish with `--dry-run`, which
    says what it would attach; a promotion job holds no token on one (si#916) and renders the documents alone."""
    by_key = {job.key: job for job in jobs}
    job, publish = next(((job, step) for job in jobs for step in job.step if isinstance(step.task, Task)
                         and step.task.command == GITHUB_PUBLISH), (None, None))
    if job is None or publish is None or not isinstance(publish.task, Task) or DRY_RUN_PARAM in publish.task.with_:
        return tuple(jobs)
    asked, where = publish.task.with_, f"release job '{job.key}'"
    steps = list(job.step)

    document = next((cipipeline.Leaf(cipipeline._words(group, name), spec) for group, members in manifest.tasks.items()
                     for name, spec in members.items() if isinstance(spec, Task) and spec.command == releasefiles.DOCUMENTS
                     and not spec.ci.skip and spec.unattended is True), None) if asked.get("documents") is not False else None
    if document is not None and not any(isinstance(step.task, Task) and step.task.command == releasefiles.DOCUMENTS
                                        for step in steps[:steps.index(publish)]):
        made = replace(_leaf_step(document.spec, document.words, where), kernel_step=CARRIES_DOCUMENTS,
                       timeout_minutes=document.spec.ci.timeout_minutes or DOCUMENTS_MINUTES)
        after = max(at for at, step in enumerate(steps) if step.kernel_step in (RELEASE_CUT, RELEASE_STAMP, RELEASE_ON_ORIGIN))
        steps.insert(after + 1, made)
        if _passes_secrets(made) and not any(step.kernel_step == PASS_SECRETS_CHECK for step in steps):
            steps.insert(0, workflowschema.Step(kernel_step=PASS_SECRETS_CHECK))

    own = {each.key: cipipeline._levels_of(manifest, data, {step.command_words for step in each.step if isinstance(step.task, Task)})
           for each in jobs}
    ended = _before(job, by_key)
    testing = [each for each in jobs if own[each.key] and (each.key == job.key or each.key in ended)]
    leaf = cipipeline.reporter(manifest) if testing and asked.get("report") is not False else None
    others = [each.key for each in testing if each.key != job.key]
    if leaf is not None:
        only = "" if asked.get("report") is True else _PRIVATE
        if job.key != workflowgen.RELEASE_JOB:
            only = " && ".join(part for part in ("!inputs.dry_run", only) if part)
        condition = f"${{{{ {only} }}}}" if only else ""
        env = [workflowschema.RunnerEnv(env_name=runreport.RELEASE_ENV, env_value="true")]
        if others:
            env += [workflowschema.RunnerEnv(env_name=runreport.PLAN_ENV, env_value=json.dumps(
                        [unit._asdict() for unit in cipipeline.report_units(testing, own)])),
                    workflowschema.RunnerEnv(env_name=runreport.NEEDS_ENV, env_value="${{ toJSON(needs) }}")]
        else:
            env.append(workflowschema.RunnerEnv(env_name=runreport.HERE_ENV, env_value=json.dumps(own[job.key])))
        made = cipipeline._leaf_step(leaf, where)
        at = steps.index(publish)
        steps[at] = replace(publish, env=(*publish.env, env[0]))
        steps[at:at] = [
            *((workflowschema.Step(kernel_step=cipipeline.RESULTS_DOWNLOAD, condition=condition, timeout_minutes=REPORT_FETCH_MINUTES),)
              if others else ()),
            replace(made, kernel_step=CARRIES_REPORT, command_words=leaf.words, condition=condition, advisory=False, tolerated=True,
                    timeout_minutes=cipipeline.report_minutes(leaf), env=(*made.env, *env))]
    if leaf is None and document is None:
        return tuple(jobs)
    if job.key == workflowgen.RELEASE_JOB:
        at = next(at for at, step in enumerate(steps) if step.task is publish.task)
        steps.insert(at, replace(steps[at], condition=_DRY_RUN, params=(
            *steps[at].params, workflowschema.StepParam(param_name=DRY_RUN_PARAM, param_value="true"))))
    direct = {*(need.key for need in job.needs), *job.needs_declared}
    made_job = replace(job, step=tuple(steps), needs_declared=(
        *job.needs_declared, *(key for key in others if leaf is not None and key not in direct)))
    return tuple(made_job if each.key == job.key else
                 replace(each, step=(*each.step, workflowschema.Step(kernel_step=cipipeline.RESULTS_UPLOAD)))
                 if leaf is not None and each.key in others and not cipipeline._hands_on(each) else each for each in jobs)


def _joined_before_anything_is_out(steps: Sequence[workflowschema.Step],
                                    natives: Mapping[str, Sequence[tuple[cipipeline.Leaf, tuple[
                                        workflowschema.StepParam, ...]]]], lifted: int) -> list[workflowschema.Step]:
    """si#1321: `steps` with the `--dry-run` of each `release:image` whose image a job of `natives` builds a part of, on
    a real run and on a rehearsal, right after the last step that makes one of its inputs here, or after the `lifted` steps
    where this job makes none. It joins the parts and holds them against their records, and a missing one is red before the
    tag or another package is out. Not "before the first step that publishes": a product's own command may publish and not
    say so. No token: it asks no registry. What the aggregate publishes before it builds the inputs is out by then, as
    without the key; that is not refused, since such a release works. There is none where `with:` pins `dry_run`."""
    parted = {name for on in natives.values() for leaf, _ in on if leaf.spec.command == "build:image"
              for name in leaf.spec.produces.get("image", ())}
    found = list(steps)
    for push in steps:
        leaf = push.task
        if (not isinstance(leaf, Task) or leaf.command != PUBLISHER_AND_PORT[0] or DRY_RUN_PARAM in leaf.with_
                or not parted & set(leaf.consumes.get("image", ()))):
            continue
        inputs = {name for names in leaf.consumes.values() for name in names}
        made = [at + 1 for at, step in enumerate(found) if isinstance(step.task, Task)
                and inputs & {name for names in step.task.produces.values() for name in names}]
        found.insert(max([lifted, *made]), replace(
            push, condition="", env=tuple(each for each in push.env
                                          if not _is_passed_secret(each) and each.env_name != _GITHUB_TOKEN),
            params=(*push.params, workflowschema.StepParam(param_name=DRY_RUN_PARAM, param_value="true"))))
    return found


def _preparations(manifest: Manifest, where: str) -> list[tuple[str, Task]]:
    """Every leaf the commands of `ci: prepare:` run, which every job of a release runs first."""
    return [pair for words in manifest.prepare
            for pair in workflowgen._leaves(manifest, workflowgen.Step(command=words), where)]


def _refuse_unmounted(manifest: Manifest, artifacts: Mapping[str, artifactsection.Declared],
                      together: Sequence[tuple[str, Task]],
                      natives: Mapping[str, Sequence[tuple[cipipeline.Leaf, tuple[workflowschema.StepParam, ...]]]],
                      where: str, beside: str) -> None:
    """si#1321: a leaf of `natives` that mounts a path another leaf of `together` makes in the job `beside`, or a directory
    above it. A mount is no declared input, so nothing hands it over and docker makes an empty directory of it. A DIAGNOSIS.
    Out of `artifacts` a declared input crosses, and that is the way out; `release` comes after the machine, so there a
    preparation is, for what a release does not need one copy of (`handoff.published`)."""
    prepared = {words for words, _ in _preparations(manifest, where)}
    single = handoff.published(spec for members in manifest.tasks.values() for spec in members.values()
                               if isinstance(spec, Task))
    for platform, on in natives.items():
        here = {leaf.words for leaf, _ in on} | prepared
        makes = [(name, artifacts[name].path, words) for words, spec in together if words not in here
                 for names in spec.produces.values() for name in names if name in artifacts and artifacts[name].path]
        for leaf, _ in on:
            source = posixpath.normpath(str(leaf.spec.with_.get("mount") or "").partition(":")[0] or ".")
            handed = ({name for names in leaf.spec.consumes.values() for name in names} if beside == ARTIFACTS_JOB else set())
            for name, path, maker in makes if source != "." else ():
                made = posixpath.normpath(path)
                if name in handed or not (source == made or source.startswith(made + "/") or made.startswith(source + "/")):
                    continue
                before = "" if beside == ARTIFACTS_JOB else " before it"
                out = (f"Bind '{name}' as an input too, as in `consumes: {{ source: {name} }}`, which hands it over"
                       if beside == ARTIFACTS_JOB else
                       f"'{name}' goes out with the release or is the record of a test, so it is made once: mount only what is "
                       f"committed, or take the key off" if name in single else
                       f"Name '{maker}' in `ci: prepare:`, whose commands run on every machine, or mount only what is "
                       f"committed")
                raise ValueError(
                    f"{where} declares `ci: native: [{', '.join(natives)}]`, and '{leaf.words}' mounts '{source}', which "
                    f"{'holds what ' if made.startswith(source + '/') else ''}'{maker}' makes in the `{beside}` job. "
                    f"'{leaf.words}' runs{before} on the machine for {platform}, where nothing is mounted. {out}")


def _refuse_what_cannot_move(manifest: Manifest, data: Mapping[str, object], planned: Sequence[tuple[str, Task]],
                             natives: Mapping[str, Sequence[tuple[cipipeline.Leaf, tuple[workflowschema.StepParam, ...]]]],
                             where: str) -> None:
    """si#1321: what would be emulated after all, or would run without its input, once the plan's leaves of `natives` run
    before the release job. DIAGNOSES, each of a release that is red on its machines, and each with the way out:

    - a `release:image` without `archive:` of an image built in parts: it bakes every platform again from its own
      machine's builder, which holds one of them;
    - a moved leaf that mounts what another leaf of the plan makes elsewhere (`_refuse_unmounted`);
    - a moved copy out of the image that would read the published one (`REHEARSED_FROM_THE_BUILD`): nothing is published
      when it runs.

    And one EXPRESSION rule: a moved leaf listed after a `release:image`, of a command whose body the kernel does not know
    to read this machine's build alone (`_PER_PLATFORM`, `_ON_FILES`). It would run before the push it was put behind,
    and be green about an image nobody published; one that asks nothing of the push would have worked."""
    if not natives:
        return
    artifacts = artifactsection.declared(data)
    parted = {name for on in natives.values() for leaf, _ in on if leaf.spec.command == "build:image"
              for name in leaf.spec.produces.get("image", ())}
    for line, task in planned:
        for name in task.consumes.get("image", ()):
            if task.command == PUBLISHER_AND_PORT[0] and name in parted and not task.consumes.get("archive"):
                raise ValueError(
                    f"{where} declares `ci: native: [{', '.join(natives)}]`, and '{line}' publishes '{name}' without "
                    f"`archive:`, so it would build every platform again on its own machine, emulated. Bind one `kind: "
                    f"directory` artifact as `produces: {{ archive: }}` on the command that builds '{name}' and as "
                    f"`consumes: {{ archive: }}` on '{line}': each machine then hands on its part")
    _refuse_unmounted(manifest, artifacts, planned, natives, where, workflowgen.RELEASE_JOB)
    for platform, on in natives.items():
        for leaf, _ in on:
            earlier = planned[:[words for words, _ in planned].index(leaf.words)]
            pushed = next((words for words, spec in earlier if spec.command == PUBLISHER_AND_PORT[0]), "")
            if pushed and leaf.spec.command not in (*_PER_PLATFORM, *_ON_FILES):
                raise ValueError(
                    f"{where} declares `ci: native: [{', '.join(natives)}]`, and '{leaf.words}' comes after '{pushed}', but "
                    f"runs on the machine for {platform}, before the `{workflowgen.RELEASE_JOB}` job that pushes. List it before "
                    f"'{pushed}' in `depends_on:` if it needs only the build, or take its `platform:` off, so it "
                    f"stays in that job after the push")
            before = [spec for _, spec in earlier]
            if len(_rehearsed_from_the_build(_leaf_step(leaf.spec, leaf.words, where), leaf.spec, before, where,
                                             leaf.words)) > 1:
                raise ValueError(
                    f"{where} declares `ci: native: [{', '.join(natives)}]`, and '{leaf.words}' copies out of the published "
                    f"image, but it runs on the machine for {platform} before anything is published. Pin `source: local` in "
                    f"its `with:`: it then copies from the image that machine built, the one that is published")


def _native_planned_job(manifest: Manifest, spec: ReleaseTask, commit: workflowschema.Job, platform: str,
                        on: Sequence[tuple[cipipeline.Leaf, tuple[workflowschema.StepParam, ...]]]) -> workflowschema.Job:
    """si#1321: what the release aggregate plans for `platform`, on that machine and before `release`, as a host job runs
    its members (`_host_job`): on the commit the `commit` job fixed, tagged and stamped in its checkout, with a token that
    writes nothing. It is prepared as the `artifacts` job of a platform is."""
    key = native_job(platform, workflowgen.RELEASE_JOB)
    where = f"release job '{key}'"
    leaves = [replace(step, params=(*step.params, *params)) for leaf, params in on
              for step in (_leaf_step(leaf.spec, leaf.words, where),)]
    runner = _native_machine(platform)
    prepares = _prepare(manifest, runner.kind.platform)
    steps = [workflowschema.Step(kernel_step=PROVISION), *prepares, workflowschema.Step(kernel_step=RELEASE_CUT),
             workflowschema.Step(kernel_step=RELEASE_STAMP), *leaves]
    if any(_passes_secrets(step) for step in (*prepares, *leaves)):
        steps.insert(0, workflowschema.Step(kernel_step=PASS_SECRETS_CHECK))
    return workflowschema.Job(
        key=key, runner=runner, step=tuple(steps), needs=(commit,), checkout_ref=HOST_COMMIT_REF, env=(_VERSION_ENV,),
        timeout_minutes=spec.ci.timeout_minutes or workflowgen.RELEASE_TIMEOUT_MINUTES,
        permission=_permissions(_raised({"contents": "read"}, *(
            {each.scope: each.access} for each in cipipeline.read_scopes(leaf.spec for leaf, _ in on)))))


def _native_machine(platform: str) -> workflowschema.Runner:
    """GitHub's hosted machine that is `platform`."""
    return workflowschema.Runner(kind=workflowschema.RUNNER_KINDS["github-ubuntu"],
                                 labels=(workflowschema.PLATFORMS[NATIVE_CELLS[platform]].label,))


def _artifacts(manifest: Manifest, data: Mapping[str, object], aggregate: tuple[str, ReleaseTask],
               release: workflowschema.Job, planned: Sequence[str] = ()) -> tuple[workflowschema.Job, ...]:
    """si#789: the `artifacts` job, or none when `producers_on_tag` selects nothing.

    After `release`, on its machine with its emulation and time limit: the launcher provisioned first, the tag
    cut on a rehearsal and required on origin on a real run, the build stamped, then each selected leaf as the
    release job runs its own (`_leaf_step`). si#1084: the release aggregate's `ci: { artifacts_timeout_minutes: }`
    is this job's time limit where written, over every step of it, as `timeout_minutes:` is the `release` job's.

    That key where no `artifacts` job is derived would shape nothing and say nothing, so it is refused here: a
    DIAGNOSIS, as `refuse_promotion_limits_nobody_reads` is for a promotion's limit (si#1064). So is, derived or not,
    what the release consumes and nothing on the tag builds or a registry holds (si#1093, `_refuse_unbuilt_on_tag`).

    si#1321: beside it, one job per platform of the aggregate's `ci: { native: }`, on a GitHub-hosted machine of that
    platform, with the leaves `_on_machines` places there and otherwise the same steps and the same time limit. A platform nothing is
    for, here or among those the aggregate plans for (`planned`), would shape nothing: a DIAGNOSIS."""
    words, spec = aggregate
    selected, left_out = _on_tag(manifest, data)
    if not selected:
        if spec.ci.artifacts_timeout_minutes is not None:
            left = [(item.artifact, words_, reason) for item in left_out for words_, reason in item.producers]
            said = ("; ".join(f"'{producer}' builds '{artifact}' and is left off the tag ({reason})"
                              for artifact, producer, reason in left) if left
                    else "release.yml makes everything it consumes itself")
            raise ValueError(
                f"the release aggregate '{words}' declares `ci: artifacts_timeout_minutes:`, the time limit of the "
                f"`{ARTIFACTS_JOB}` job (si#1084), and no such job is derived: no CI leaf builds on the tag what "
                f"release.yml consumes and does not make itself - {said}. A producer runs on the tag only when "
                f"ci.yml would run it: a build or test command of `ci:` with no `ci: {{ skip: }}` and `unattended: "
                f"true`, or one whose skip says `cadence: tag` beside it (si#1098). Take the key off, or let such a "
                f"producer build what the release consumes")
    _refuse_unbuilt_on_tag(left_out, selected)
    where = f"the release aggregate '{words}'"
    placed = _on_machines(selected, spec.ci.native, artifactsection.declared(data), where)
    _refuse_unmounted(manifest, artifactsection.declared(data), [(leaf.words, leaf.spec) for leaf, _ in placed[""]],
                      {platform: on for platform, on in placed.items() if platform and on}, where, ARTIFACTS_JOB)
    idle = [platform for platform in spec.ci.native if not placed[platform] and platform not in planned]
    if idle:
        raise ValueError(f"{where} declares `ci: native: [{', '.join(idle)}]`, and nothing the release builds or tests is "
                         f"for {', '.join(idle)}, so the key would shape nothing. Take it off, or add the platform to the "
                         f"image's `platforms:`; a file the `{workflowgen.RELEASE_JOB}` job makes itself is tested there")
    return tuple(_artifacts_job(manifest, spec, release, platform, leaves)
                 for platform, leaves in placed.items() if leaves)


def _artifacts_job(manifest: Manifest, spec: ReleaseTask, release: workflowschema.Job, platform: str,
                   placed: Sequence[tuple[cipipeline.Leaf, tuple[workflowschema.StepParam, ...]]]) -> workflowschema.Job:
    """One job of `_artifacts`: the `artifacts` job on the release's machine, or `platform`'s own (si#1321)."""
    selected = [leaf for leaf, _ in placed]
    key = native_job(platform) if platform else ARTIFACTS_JOB
    runner = _native_machine(platform) if platform else release.runner
    where = f"release job '{key}'"
    leaves = [replace(step, params=(*step.params, *narrowed)) for leaf, narrowed in placed
              for step in (_leaf_step(leaf.spec, leaf.words, where),)]
    ran = [each for leaf, step in zip(selected, leaves)
           for each in _rehearsed_without_the_asset(step, leaf.spec, leaf.words)]
    for leaf, step in zip(selected, leaves):
        _refuse_unbound_on_tag(leaf, step, where)
    steps = [workflowschema.Step(kernel_step=PROVISION)]
    if spec.ci.emulates and not platform:
        steps.append(workflowschema.Step(kernel_step=EMULATION))
    steps += _prepare(manifest, runner.kind.platform)
    if any(_passes_secrets(step) for step in leaves):
        steps.insert(0, workflowschema.Step(kernel_step=PASS_SECRETS_CHECK))
    steps += [workflowschema.Step(kernel_step=RELEASE_CUT, condition=_DRY_RUN),
              workflowschema.Step(kernel_step=RELEASE_ON_ORIGIN, condition=_NOT_DRY_RUN),
              workflowschema.Step(kernel_step=RELEASE_STAMP), *ran]
    return workflowschema.Job(key=key, runner=runner, needs=(release,), step=tuple(steps),
                              timeout_minutes=spec.ci.artifacts_timeout_minutes or release.timeout_minutes,
                              # si#1235: the scopes the catalogue gives the leaves it runs - `build:image`
                              # resolves a base image on GitHub Packages with the run's token (`packages: read`).
                              permission=_permissions(_raised({"contents": "read"}, *(
                                  cipipeline.scopes_of(leaf.spec) for leaf in selected))),
                              env=(_VERSION_ENV,))


def _refuse_unbound_on_tag(leaf: cipipeline.Leaf, step: workflowschema.Step, where: str) -> None:
    """si#903 on the tag (si#789): a selected leaf whose command cannot run without a parameter that neither its
    `with:` nor the step binds (the step binds only `tag`, from the version) is refused here. ci.yml would apply
    the leaf's `ci: params:`; the `artifacts` job does not (`_leaf_step`), so a parameter bound only there reaches
    ci.yml and not this step, which would be red on every release. A DIAGNOSIS."""
    missing = cipipeline.unbound_required(leaf, {*leaf.spec.with_, *(param.param_name for param in step.params)})
    if missing:
        names = ", ".join(f"`{param}`" for param in missing)
        raise ValueError(
            f"{where}: '{leaf.words}' runs `{leaf.spec.command}` on the tag, which cannot run without {names}, and its "
            f"`with:` does not bind it - the job does not apply `ci: {{ params: }}`, which narrows a CI run, so its "
            f"step would be red on every release. Bind it in the command's `with:`")


def promotions(manifest: Manifest, data: Mapping[str, object]) -> tuple[cipipeline.Leaf, ...]:
    """si#916 (Marco, 2026-12-08, option 1): the commands release.yml promotes in a derived job each, in manifest
    order. A member of the release aggregate's group whose command `publishes:` is one, unless the aggregate plans it
    (it runs in `release`), a job declared under `workflows: release:` runs it (the product still writes that
    job; it goes when the product deletes it), or it declares `unattended: false` (`left_to_a_person`). () where
    no release.yml is derived."""
    found = _derived_release(manifest, data)
    return _promotions(manifest, *found) if found is not None else ()


def left_to_a_person(manifest: Manifest, data: Mapping[str, object]) -> tuple[cipipeline.Leaf, ...]:
    """si#916 (Marco, 2026-12-08): the publishing commands `promotions` would take but for `unattended: false`.
    They need a person, so no job is derived for them and nothing refuses them: the `release` job's note names
    each (`MANUAL_NOTE`), as `left_off_the_tag` names a producer left off the tag. () where there is none."""
    found = _derived_release(manifest, data)
    if found is None:
        return ()
    return tuple(leaf for leaf in _publishing_outside(manifest, *found) if leaf.spec.unattended is False)


def _derived_release(manifest: Manifest, data: Mapping[str, object]
                     ) -> tuple[tuple[str, ReleaseTask], workflowgen.Workflow | None] | None:
    """The ReleaseTask and the declared `workflows: release:` entry, or None where no release.yml is derived."""
    found = release_tasks(manifest)
    if not found:
        return None
    entry = next((w for w in workflowgen.parse(data) if w.key == workflowgen.RELEASE_KEY), None)
    if entry is not None and not entry.generated:
        return None
    return found[0], entry


def _promotions(manifest: Manifest, release: tuple[str, ReleaseTask],
                entry: workflowgen.Workflow | None) -> tuple[cipipeline.Leaf, ...]:
    """`promotions` for the ReleaseTask `release` and the declared entry, already found. A leaf that has not
    ruled on `unattended:` is kept, so `_promotion_jobs` refuses it (`workflowgen.require_unattended`)."""
    return tuple(leaf for leaf in _publishing_outside(manifest, release, entry) if leaf.spec.unattended is not False)


def _publishing_outside(manifest: Manifest, release: tuple[str, ReleaseTask],
                        entry: workflowgen.Workflow | None) -> tuple[cipipeline.Leaf, ...]:
    """Every publishing member of the release group that neither the aggregate nor a declared job runs.

    A declared job runs a command through a `command:` step, or through a verbatim `run:` that invokes a launcher
    with the command's words (`_runs_verbatim`): either way a derived job beside it would publish it twice."""
    words, spec = release
    group = next(g for g, members in manifest.tasks.items() if any(m is spec for m in members.values()))
    where = f"workflow '{workflowgen.RELEASE_KEY}'"
    declared = _declared_steps(manifest, entry)
    run = {line for line, _ in workflowgen._leaves(manifest, workflowgen.Step(command=words), where)}
    run |= {line for job, step in declared
            for line, _ in workflowgen._leaves(manifest, step, f"{where}, job '{job.name}'")}
    scripts = [str(step.verbatim["run"]) for _, step in declared
               if step.verbatim is not None and "run" in step.verbatim]
    return tuple(cipipeline.Leaf(line, member)
                 for name, member in manifest.tasks[group].items()
                 for line in (cipipeline._words(group, name),)
                 if isinstance(member, Task) and member.publishes
                 and line not in run and not any(_runs_verbatim(script, line) for script in scripts))


def refuse_promotion_limits_nobody_reads(manifest: Manifest, data: Mapping[str, object], why: str = "") -> None:
    """si#1064: a publishing command of `ci release` whose `ci: { timeout_minutes: }` no derived job reads. The key
    is the time limit of the job derived for the command alone: the release's promotion job (`_promotion_jobs`).
    Where none is derived - the release aggregate plans the command, a declared job runs it, it declares
    `unattended: false`, or no release.yml is derived at all (`why`) - it would shape nothing and say nothing. A
    DIAGNOSIS, as `refuse_ci_where_declined` is for the release aggregate's own `ci:`."""
    timed = [cipipeline.Leaf(cipipeline._words(group, name), member)
             for group, members in manifest.tasks.items()
             if group.split(".", 1)[0] == RELEASE_PHASE and manifest.area_of(group) == "ci"
             for name, member in members.items()
             if isinstance(member, Task) and member.publishes and member.ci.timeout_minutes is not None]
    if not timed:
        return
    found = None if why else _derived_release(manifest, data)
    promoted = {leaf.words for leaf in _promotions(manifest, *found)} if found is not None else set()
    planned: set[str] = set()
    if found is not None:
        words = found[0][0]
        planned = {line for line, _ in workflowgen._leaves(manifest, workflowgen.Step(command=words),
                                                           f"workflow '{workflowgen.RELEASE_KEY}'")}
    for leaf in timed:
        if leaf.words in promoted:
            continue
        if found is None:
            reason = why
        elif leaf.words in planned:
            reason = f"the release aggregate '{found[0][0]}' plans it, so it runs in the `release` job"
        elif leaf.spec.unattended is False:
            reason = "it declares `unattended: false`, so a person runs it"
        else:
            reason = f"a job declared under `{workflowgen.SECTION}: {workflowgen.RELEASE_KEY}:` runs it"
        raise ValueError(
            f"'{leaf.words}' declares `ci: timeout_minutes:`, the time limit of the job the release derives for it "
            f"(si#1064), and no such job is derived: {reason}. Take the key off, "
            f"or let the release derive the command's job")


def refuse_tag_leaves_nothing_runs(manifest: Manifest, data: Mapping[str, object], why: str = "") -> None:
    """si#1098: a leaf on the tag alone (`ci: { skip: <reason>, cadence: tag }`) runs in release.yml and nowhere
    else: in the `artifacts` job where the release consumes what it builds (`producers_on_tag`), or as any other step
    of release.yml (`_release_steps`: the release aggregate's plan, a declared job's step, a promotion, a producer
    placed in a promotion's job). One release.yml does not run - nothing there consumes what it produces, or it
    declares `unattended: false` - would run nowhere while the manifest says it runs on the tag: a DIAGNOSIS. Where
    no release.yml is derived (`why`: no ReleaseTask, or one declined by `exception:`) the key shapes nothing the kernel
    derives, as `refuse_promotion_limits_nobody_reads`' key does there."""
    tagged = [cipipeline.Leaf(cipipeline._words(group, name), member)
              for group, members in manifest.tasks.items() for name, member in members.items()
              if isinstance(member, Task) and manifest_load.on_tag_alone(member.ci)]
    if not tagged:
        return
    if why:
        raise ValueError(
            f"'{tagged[0].words}' declares `ci: {{ skip: }}` with `cadence: tag`, the leaf the derived release.yml "
            f"runs on the tag (si#1098), and no release.yml is derived ({why}), so the key shapes nothing the kernel "
            f"derives. Drop `cadence: tag` and let the skip stand alone")
    where = f"workflow '{workflowgen.RELEASE_KEY}'"
    run = {leaf.words for leaf in producers_on_tag(manifest, data)}
    run |= {line for step in _release_steps(manifest, data) for line, _ in workflowgen._leaves(manifest, step, where)}
    for leaf in tagged:
        if leaf.words in run:
            continue
        reason = ("it declares `unattended: false`, so a person runs it" if leaf.spec.unattended is False
                  else "no step of release.yml consumes what it produces")
        raise ValueError(
            f"'{leaf.words}' declares `ci: {{ skip: }}` with `cadence: tag`, and nothing on the tag runs it: {reason} "
            f"- the leaf would run nowhere. Consume what it produces in a step of the release, or drop `cadence: tag` "
            f"and let the skip stand alone (si#1098)")


def _runs_verbatim(script: str, words: str) -> bool:
    """True when a verbatim `run:` script invokes a launcher (`./<product>.sh`, `workflowgen.launcher`) with the
    command `words`, followed by its arguments or the end of the command.

    A false yes drops the promotion with nothing publishing it, so the launcher must stand where the shell runs
    it: at the start of a line or after a separator (`;`, `&&`, `||`, `|`, `(`, `then`, `do`, `else`), optionally
    behind `exec`. A mention (`echo ./app.sh ...`), a comment, and an invocation that always passes `--dry-run`
    do not count."""
    command = r"\s+".join(re.escape(word) for word in words.split())
    position = r"(?:^|[;&|(]|\b(?:then|do|else)\b)\s*(?:exec\s+)?"
    rest = r"(?=$|[\s;&|)])(?![^;&|\n]*\s--dry-run(?=$|[\s;&|)]))"
    code = "\n".join(re.sub(r"(?:^|\s)#.*", "", line) for line in script.splitlines())
    return re.search(rf"{position}\./[^\s/;&|()]+\.sh\s+{command}{rest}", code, re.MULTILINE) is not None


def _job_key(leaf: cipipeline.Leaf) -> str:
    """The name of the promotion job a leaf gets: its command's last word."""
    return leaf.words.rsplit(" ", 1)[-1]


def placed(manifest: Manifest, data: Mapping[str, object]) -> dict[str, tuple[cipipeline.Leaf, ...]]:
    """si#916 (Marco, 2026-12-08, decision 2): the producers each promotion job runs before its own step, by the
    promotion's command words. {} where no release.yml is derived or no promotion needs one (`_placed`)."""
    found = _derived_release(manifest, data)
    if found is None:
        return {}
    return _placed(manifest, found[0], found[1], _promotions(manifest, *found))


def _placed(manifest: Manifest, release: tuple[str, ReleaseTask], entry: workflowgen.Workflow | None,
            promoted: Sequence[cipipeline.Leaf]) -> dict[str, tuple[cipipeline.Leaf, ...]]:
    """`placed` for a ReleaseTask, its entry and its promotions, already found.

    A producer is a `Task` of a build or test group of `ci:`, as for `producers_on_tag`, and here its
    `ci: { skip: }` does not leave it out: what consumes a promotion's output cannot run in ci.yml, where no
    promotion runs, so such a producer says `skip:` there by necessity. For each promotion, the producers of what
    it consumes are followed back to what the release plan, a declared job or a promotion makes; of those, the
    ones that consume a promotion's output - or what such a producer makes - run in the promotion's job, in
    `cipipeline.order`, and only in the first promotion that needs them. The rest are `artifacts`' as before.
    A placed producer must run unattended: `workflowgen.require_unattended` refuses one that has not ruled, and
    one that declares `unattended: false` is refused here, a DIAGNOSIS - the promotion would consume what nothing
    in the run makes."""
    words, spec = release
    where = f"workflow '{workflowgen.RELEASE_KEY}'"
    made = [pair for pair in workflowgen._leaves(manifest, workflowgen.Step(command=words), where)]
    made += [pair for job, step in _declared_steps(manifest, entry)
             for pair in workflowgen._leaves(manifest, step, f"{where}, job '{job.name}'")]
    own = {artifact for _, made_by in made for names in made_by.produces.values() for artifact in names}
    out = {artifact for leaf in promoted for names in leaf.spec.produces.values() for artifact in names}
    producers = [cipipeline.Leaf(cipipeline._words(group, name), member)
                 for group, members in manifest.tasks.items()
                 if group.split(".", 1)[0] in cipipeline.CI_PHASES and manifest.area_of(group) == "ci"
                 for name, member in members.items() if isinstance(member, Task)]

    def consumed(leaf: cipipeline.Leaf) -> set[str]:
        return {artifact for names in leaf.spec.consumes.values() for artifact in names}

    def produced(leaf: cipipeline.Leaf) -> set[str]:
        return {artifact for names in leaf.spec.produces.values() for artifact in names}

    taken: set[str] = set()
    placed: dict[str, tuple[cipipeline.Leaf, ...]] = {}
    for leaf in promoted:
        wanted = consumed(leaf) - own - out
        needed: list[cipipeline.Leaf] = []
        while True:
            more = [p for p in producers if p not in needed and produced(p) & wanted]
            if not more:
                break
            needed += more
            wanted |= {artifact for p in more for artifact in consumed(p)} - own - out
        downstream: list[cipipeline.Leaf] = []
        while True:
            reach = out | {artifact for p in downstream for artifact in produced(p)}
            more = [p for p in needed if p not in downstream and consumed(p) & reach]
            if not more:
                break
            downstream += more
        mine = [p for p in downstream if p.words not in taken]
        for producer in mine:
            at = f"release job '{_job_key(leaf)}'"
            workflowgen.require_unattended(producer.spec, producer.words, at)
            if producer.spec.unattended is False:
                raise ValueError(
                    f"{at}: '{producer.words}' makes what '{leaf.words}' consumes from a promotion's output, so it "
                    f"runs in that job before it (si#916), and it declares `unattended: false` - the promotion would "
                    f"consume what nothing in the run makes. Declare `unattended: true`, or stop consuming its output")
        taken |= {p.words for p in mine}
        if mine:
            placed[leaf.words] = cipipeline.order(mine)
    return placed


def _branch_params(spec: Task, takes: set[str]
                   ) -> tuple[tuple[workflowschema.StepParam, ...], tuple[workflowschema.StepParam, ...]]:
    """si#916 (decision 3): the parameters a rehearsal and a real run bind for one leaf: `dry_run` on the rehearsal
    alone, and each `BRANCHED` parameter of its command, where the body takes it and `with:` does not pin it."""
    rehearsal: list[workflowschema.StepParam] = []
    real: list[workflowschema.StepParam] = []
    if DRY_RUN_PARAM in takes and DRY_RUN_PARAM not in spec.with_:
        rehearsal.append(workflowschema.StepParam(param_name=DRY_RUN_PARAM, param_value="true"))
    for name, (dry, wet) in BRANCHED.get(spec.command, {}).items():
        if name in takes and name not in spec.with_:
            rehearsal.append(workflowschema.StepParam(param_name=name, param_value=dry))
            real.append(workflowschema.StepParam(param_name=name, param_value=wet))
    return tuple(rehearsal), tuple(real)


def _branched(step: workflowschema.Step, spec: Task, where: str, words: str) -> list[workflowschema.Step]:
    """One leaf of a promotion job as its steps: the step as it is where nothing is bound per branch; else a
    rehearsal under `inputs.dry_run` with no token and no secret, and the real run under its negation. A leaf
    `taskgen.REHEARSED_UNPUBLISHED` names keeps what its rehearsal reads (`_rehearsed_without_the_asset`)."""
    if spec.command in taskgen.REHEARSED_UNPUBLISHED:
        return _rehearsed_without_the_asset(step, spec, words)
    takes = {p.name for p in signatures.bindable(work.body_of(spec, where=f"{where}, '{words}'"))}
    rehearsal, real = _branch_params(spec, takes - ({DRY_RUN_PARAM} if spec.command in REHEARSED_WITH_A_TOKEN else set()))
    if not rehearsal:
        return [step]
    return [replace(step, condition=_DRY_RUN, env=(), params=(*step.params, *rehearsal)),
            replace(step, condition=_NOT_DRY_RUN, params=(*step.params, *real))]


def _promotion_jobs(manifest: Manifest, data: Mapping[str, object], entry: workflowgen.Workflow | None,
                    release: workflowschema.Job, planned: Sequence[tuple[str, Task]],
                    built: Sequence[workflowschema.Job], rollouts: Sequence[str] = ()
                    ) -> tuple[workflowschema.Job, ...]:
    """si#916: one job per `promotions` leaf, named after its command, on the release job's machine and time limit,
    in `cipipeline.order`, so a promotion comes after the one whose output it consumes. si#1064: the leaf's own
    `ci: { timeout_minutes: }` is its job's time limit where written, over every step of the job - the producers
    `placed` puts there too, as the release aggregate's is the `release` job's over every member it plans.

    It `needs:` the jobs that produce what its steps consume and the job does not make itself - `release` for what
    its plan (`planned`) makes, `artifacts` (`built`) for the producers on the tag, another promotion job, a
    declared job by name - and `release` where none of those is a derived job, because a promotion comes after the
    tag. Its `permissions:` are `contents: read` and the scopes the catalogue gives its commands
    (`artifactschema.PERMISSIONS`); its `environment:` is `ENVIRONMENTS`' for its command. Its steps: the launcher
    provisioned with no token, the tag cut on a rehearsal and required on origin on a real run, the producers
    `placed` puts here, then the leaf, as `_leaf_step` makes it, skipped on a rehearsal - each with a rehearsal
    step before it where `_branch_params` binds anything (`--dry-run` and no token or secret for the leaf) - and
    last the command's `UPLOADS` step, on a real run. The secrets check of its `env: pass:` (si#836) is the `release`
    job's, before the cut (`derive`).

    The refusals are DIAGNOSES: a job of that name already declared, or derived by the kernel itself (si#986:
    `release`, `artifacts`, the website's, `rollout` beside a rollout), where GitHub would keep one of the two; and
    an upload whose `wheel` port binds no artifact with a path. The way out is said for each: the declared job is
    the product's to rename; a derived one's name is not. A leaf that has not ruled on `unattended:` is refused by
    `workflowgen.require_unattended`; a leaf with an input port it leaves unbound by `_refuse_unbound_input`."""
    found = release_tasks(manifest)
    leaves = cipipeline.order(_promotions(manifest, found[0], entry))
    if not leaves:
        return ()
    inside = _placed(manifest, found[0], entry, leaves)
    declared = {written.name: written for written in (entry.jobs if entry is not None else ())}
    fixed = {workflowgen.RELEASE_JOB: "cuts the release",
             **{derived.key: "runs the release's producers on the tag" for derived in built},
             **({DOCS_JOB: "builds the website", PAGES_JOB: "deploys the website"} if site.pages(data) is not None
                else {}),
             **({REFRESH_JOB: "starts pages.yml"} if _refreshes(data) else {}),
             **({ROLLOUT_JOB: "dispatches the rollout"} if rollouts else {})}
    taken = set(declared)
    made: dict[str, list[workflowschema.Job]] = {}
    for artifact in (a for _, spec in planned for names in spec.produces.values() for a in names):
        made.setdefault(artifact, []).append(release)
    for on_tag in built:
        for artifact in dict.fromkeys(a for step in on_tag.step if isinstance(step.task, Task)
                                      for names in step.task.produces.values() for a in names):
            made.setdefault(artifact, []).append(on_tag)
    made_declared: dict[str, list[str]] = {}
    for written, step in _declared_steps(manifest, entry):
        name = written.name
        for _, spec in workflowgen._leaves(manifest, step, f"workflow '{workflowgen.RELEASE_KEY}', job '{name}'"):
            for artifact in (a for names in spec.produces.values() for a in names):
                made_declared.setdefault(artifact, []).append(name)
    artifacts = artifactsection.declared(data)
    jobs: list[workflowschema.Job] = []
    for leaf in leaves:
        key = _job_key(leaf)
        where = f"release job '{key}'"
        if key in fixed:
            raise ValueError(
                f"workflow '{workflowgen.RELEASE_KEY}': '{leaf.words}' publishes and runs in no job, so the kernel "
                f"derives a job '{key}' for it (si#916), and '{key}' is the derived job that {fixed[key]} - rename "
                f"the command, or run '{leaf.words}' in a job declared under `workflows: {workflowgen.RELEASE_KEY}:`")
        if key in taken:
            raise ValueError(
                f"workflow '{workflowgen.RELEASE_KEY}': '{leaf.words}' publishes and runs in no job, so the kernel "
                f"derives a job '{key}' for it (si#916), and release.yml already has a job of that name - rename "
                f"the declared job, or run '{leaf.words}' in it")
        workflowgen.require_unattended(leaf.spec, leaf.words, where)
        _refuse_unbound_input(leaf, where)
        taken.add(key)
        steps = [workflowschema.Step(kernel_step=PROVISION), *_prepare(manifest, release.runner.kind.platform),
                 workflowschema.Step(kernel_step=RELEASE_CUT, condition=_DRY_RUN),
                 workflowschema.Step(kernel_step=RELEASE_ON_ORIGIN, condition=_NOT_DRY_RUN)]
        runs = [*inside.get(leaf.words, ()), leaf]
        for each in runs:
            ran = _leaf_step(each.spec, each.words, where)
            rehearsal, real = _branch_params(each.spec, {p.name for p in signatures.bindable(
                work.body_of(each.spec, where=f"{where}, '{each.words}'"))})
            _refuse_unbound_on_tag(each, replace(ran, params=(*ran.params, *real, *rehearsal)), where)
            registry = registry_of(each.spec, data)
            steps += [_with_registry(branch, registry, secret=branch.condition != _DRY_RUN)
                      for branch in _branched(ran, each.spec, where, each.words)]
        upload = UPLOADS.get(leaf.spec.command)
        if upload:
            steps.append(workflowschema.Step(kernel_step=upload, condition=_NOT_DRY_RUN, params=(
                workflowschema.StepParam(param_name=PACKAGES_PARAM, param_value=_wheel_path(leaf, artifacts)),)))
        mine = {artifact for each in runs for names in each.spec.produces.values() for artifact in names}
        consumed = [artifact for each in runs for names in each.spec.consumes.values() for artifact in names
                    if artifact not in mine]
        needs = list({job.key: job for artifact in consumed for job in made.get(artifact, ())}.values())
        gate = registry_of(leaf.spec, data).url_from
        if not needs or (gate and release not in needs):
            needs = [release, *needs]
        environment = ENVIRONMENTS.get(leaf.spec.command)
        job = workflowschema.Job(
            key=key, runner=release.runner, needs=tuple(needs),
            needs_declared=tuple(dict.fromkeys(name for artifact in consumed
                                               for name in made_declared.get(artifact, ()))),
            step=tuple(steps), timeout_minutes=leaf.spec.ci.timeout_minutes or release.timeout_minutes,
            permission=_permissions(_raised({"contents": "read"},
                                            *(cipipeline.scopes_of(each.spec) for each in runs))),
            environment=(workflowschema.DeployEnvironment(environment_name=environment)
                         if environment else None),
            env=(_VERSION_ENV,), condition=_gate_condition(gate) if gate else "")
        jobs.append(job)
        for artifact in mine:
            made.setdefault(artifact, []).append(job)
    return tuple(jobs)


def _refuse_a_library_before_its_image(leaves: Sequence[tuple[str, Task]], data: Mapping[str, object],
                                       where: str) -> None:
    """si#1149: a published library deploys the image of its own version, and `release:library` refuses to push one the
    registry has no image for. In a release that pushes the image after it, that would be red on the real run alone, a
    rehearsal pushes neither. A DIAGNOSIS: said when the workflow is derived."""
    source = data.get("deploy")
    named = source.get("source") if isinstance(source, Mapping) else None
    deployed = named.get("artifacts") if isinstance(named, Mapping) else None
    pushed = [line for line, leaf in leaves if leaf.command == "release:library"]
    after = [line for line, leaf in leaves if leaf.command == "release:image" and deployed in leaf.consumes.get("image", ())]
    order = [line for line, _ in leaves]
    if pushed and after and order.index(pushed[0]) < order.index(after[0]):
        raise ValueError(f"{where}: '{pushed[0]}' stands before '{after[0]}', and the library deploys the image that one "
                         f"publishes - put '{after[0]}' first in `depends_on:`")


def _refuse_unbound_input(leaf: cipipeline.Leaf, where: str) -> None:
    """si#1164 (Marco, 2026-12-16, option D): a promotion job starts from a fresh checkout and downloads only what
    its leaves bind with `consumes:`, so an input port its command declares and the task leaves unbound reads
    what never reaches the job - green here, red at run time. A DIAGNOSIS: the command said it reads the artifact,
    and the way out is the binding. The ports: every input port of a product command, and a catalogue command's input
    port with a `param:` (its body is handed the artifact's name) where the leaf binds no such port at all; a
    catalogue port without one (`evidence`, `published`) is optional by use and stays allowed. A second `param:`
    port beside a bound one is `release:image`'s `archive` alone: without it the push reads the image from a
    daemon, and the hand-off already refuses that crossing naming the pin or the missing binding
    (`workflowgen`, si#1094), more exactly than this could. NOT DECIDED HERE: a product command that declares no input
    port says nothing the kernel can read, so it still derives green (the known limit; it reopens with the first
    product-task promotion leaf in a reachable manifest)."""
    catalogue = ":" in leaf.spec.command
    handed = any(port.param and port.name in leaf.spec.consumes for port in leaf.spec.ports)
    for port in leaf.spec.ports:
        if port.direction != "input" or port.name in leaf.spec.consumes or (catalogue and (not port.param or handed)):
            continue
        raise ValueError(
            f"{where}: '{leaf.words}' publishes in a job of its own (si#916), which starts from a fresh checkout and "
            f"receives only what its `consumes:` binds, and it leaves its command's input port '{port.name}' (a "
            f"`{port.accepts}`) unbound - what the task reads there would never reach the job. Bind it with "
            f"`consumes: {{ {port.name}: <artifact> }}`, or plan '{leaf.words}' in the release aggregate")


def _wheel_path(leaf: cipipeline.Leaf, artifacts: Mapping[str, artifactsection.Declared]) -> str:
    """The path of the directory `leaf`'s `wheel` port consumes, which the upload step publishes."""
    names = leaf.spec.consumes.get(WHEEL_PORT, ())
    path = artifacts[names[0]].path if names and names[0] in artifacts else ""
    if not path:
        raise ValueError(
            f"release job '{_job_key(leaf)}': '{leaf.words}' is uploaded by the kernel's step after it, from the "
            f"directory its `{WHEEL_PORT}` port consumes, and it binds {f'{names[0]!r}, which has no `path:`' if names else 'none'} "
            f"- bind `consumes: {{ {WHEEL_PORT}: <a directory artifact with a path> }}`")
    return path


def _promotion_note(job: workflowschema.Job, release: str) -> str:
    """The promotion job's note: the command it runs, what it waits for and what a rehearsal does."""
    commands = list(dict.fromkeys(step.command_words for step in job.step if step.task is not None))
    words, before = commands[-1], commands[:-1]
    waits = " and ".join(f"`{name}`" for name in (*(need.key for need in job.needs), *job.needs_declared))
    last = next(step for step in reversed(job.step) if step.command_words == words)
    rehearsal = (PROMOTION_REHEARSED if any(step.command_words == words and step.condition == _DRY_RUN
                                            for step in job.step) else
                 PROMOTION_SKIPPED_TOKEN if isinstance(last.task, Task)
                 and last.task.command in REHEARSED_WITH_A_TOKEN else PROMOTION_SKIPPED)
    text = PROMOTION_NOTE.format(words=words, release=release, waits=waits, rehearsal=rehearsal)
    if before:
        many = len(before) > 1
        text += " " + PROMOTION_PLACED.format(producers=" and ".join(f"`{w}`" for w in before),
                                              s="" if many else "s", they="they" if many else "it",
                                              s2="" if many else "s", it_they="they" if many else "it")
    return "\n".join(textwrap.wrap(text.replace("\n", " "), 104, break_on_hyphens=False))


def refuse_pages_nobody_derives(data: Mapping[str, object], why: str) -> None:
    """si#862: `website: { pages: release }` where no release.yml is derived - no ReleaseTask, or a release
    declined by `exception:`. The switch would deploy nothing. A DIAGNOSIS, as `refuse_ci_where_declined` is
    for the ReleaseTask's `ci:`; `why` names which of the two. `pages: push` deploys from pages.yml (si#995), which
    needs no release."""
    pages = site.pages(data)
    if pages is None or pages.on != site.PAGES_RELEASE:
        return
    raise ValueError(
        f"'{site.SECTION}: pages: {site.PAGES_RELEASE}' deploys the site from the derived release.yml, and {why}, "
        f"so nothing would deploy it. Take `pages:` and `by:` out of `{site.SECTION}:`, or let the kernel derive "
        f"release.yml")


#: The file whose runs `release:check` and the derived commit step ask for a verdict (si#789), as GitHub names it.
CI_PATH = f"{workflowgen.DIRECTORY}/{CI_WORKFLOW}"


def refuse_a_release_no_ci_speaks_for(workflows: Sequence[workflowgen.Workflow], root: Path | None = None) -> None:
    """si#1234: a derived release.yml where no workflow is at `CI_PATH`: none derived, none declared, and (with the
    product's `root`) no file on disk. Its commit step and its first leaf, `release:check`
    (`ports._check_release_first`), ask the runs of that file by name, and GitHub runs only what the repository
    holds, so with no such file the release fails its own first step on every dispatch. A DIAGNOSIS: the release
    refused could never have passed. Two shapes reach it: `ci build` / `ci test` hold no unattended leaf, so
    `cipipeline.workflows` derives no ci.yml beside the derived release; or `workflows: ci:` moves the product's own
    push CI to another `path:`. A file at `CI_PATH` speaks for the release whoever writes it: declared under any key
    (compared as a path, so `./.github/...` is the same file), or hand-written and declared nowhere, which
    `workflowgen._refuse_foreign_files` leaves alone where no ci.yml is derived. Without `root` (no checkout to
    look in) only the derived and declared workflows are asked."""
    release = next((w for w in workflows if w.release and w.derived), None)
    if release is None or any(PurePosixPath(w.path) == PurePosixPath(CI_PATH) for w in workflows):
        return
    if root is not None and (root / CI_PATH).is_file():
        return
    entry = next((w for w in workflows if w.key == cipipeline.KEY), None)
    if entry is not None:
        way = (f"`{workflowgen.SECTION}: {cipipeline.KEY}:` writes {entry.path}. Take `path:` off that entry so the "
               f"product's own push CI is {CI_PATH}")
    else:
        way = (f"Place a leaf with `unattended: true` under `ci build` or `ci test` so the kernel derives {CI_PATH}, "
               f"or declare `{workflowgen.SECTION}: {cipipeline.KEY}:` with a push CI of your own")
    raise ValueError(
        f"'{release.release}' derives release.yml, which asks {CI_PATH} for a green run of the "
        f"commit it releases, and no workflow is written there and none is on disk, so the release would fail its "
        f"own first step on every dispatch. {way}")


class IncludePublisher(NamedTuple):
    """si#1223, si#1320: a command of a release workflow that pushes an artifact the site includes, in the job `job`
    (one `declared` under `workflows: release:`, or a derived one). `moved` are the included artifacts whose `tag:`
    it sets, so that a fetch finds the new bytes there, and `unmoved` those it publishes under other tags only."""

    job: str
    declared: bool
    moved: tuple[str, ...]
    unmoved: tuple[str, ...]


def include_publishers(manifest: Manifest, data: Mapping[str, object], entry: workflowgen.Workflow | None,
                       derived: Sequence[workflowschema.Job], *,
                       versioned: bool = True) -> tuple[IncludePublisher, ...]:
    """Every `release:artifact` that pushes what `website: include:` fetches: a step of a `derived` job, whatever its
    name, or of a job the `entry` declares, by a `command:` step or a verbatim `run:` that invokes the launcher with
    the command's words (`_runs_verbatim`). () where the site includes nothing or none of these publishes it.

    An include and a publish meet at the package, `<registry>/<repository>`, not at the entry's name: two entries may
    name one package. The tags a publish sets are its `also:` and its `with: tag:`, else the release's version
    in a derived job and, in a declared step that passes no `tag`, the entry's own. Not `versioned`, in a release per
    platform (si#1286), a derived job is handed no version either and the entry's own tag it is. What a verbatim step passes is
    not read, so its publish counts as moving the tag."""
    includes = [(item.artifact, *item.reference.rsplit(":", 1)) for item in site.includes(data)]
    if not includes:
        return ()
    out: list[IncludePublisher] = []

    def found(spec: Task, job: str, *, declared: bool = False, own_tag: bool = False,
              verbatim: bool = False) -> None:
        name = next(iter(spec.consumes.get(INCLUDE_PORT, ())), spec.with_.get("name"))
        registry, repository, own = artifactsection.image_coordinates(data, str(name))
        package = githubpackages.reference(registry, repository, "").removesuffix(":")
        also = spec.with_.get("also")
        tags = {str(spec.with_.get("tag") or (own if own_tag else "")),
                *(map(str, also) if isinstance(also, (list, tuple)) else ())}
        mine = [(artifact, verbatim or tag in tags) for artifact, fetched, tag in includes if fetched == package]
        if mine:
            out.append(IncludePublisher(job, declared, tuple(artifact for artifact, moves in mine if moves),
                                        tuple(artifact for artifact, moves in mine if not moves)))

    for job in derived:
        for step in job.step:
            if isinstance(step.task, Task) and step.task.command == INCLUDE_PUBLISHER:
                found(step.task, job.key, own_tag=not versioned)
    commands = [(cipipeline._words(group, name), spec) for group, members in manifest.tasks.items()
                for name, spec in members.items() if isinstance(spec, Task) and spec.command == INCLUDE_PUBLISHER]
    for written, run in _declared_steps(manifest, entry):
        where = f"workflow '{workflowgen.RELEASE_KEY}', job '{written.name}'"
        for _, leaf in workflowgen._leaves(manifest, run, where):
            if leaf.command == INCLUDE_PUBLISHER:
                found(leaf, written.name, declared=True, own_tag="tag" not in run.params)
        if run.verbatim is not None and "run" in run.verbatim:
            for words, spec in commands:
                if _runs_verbatim(str(run.verbatim["run"]), words):
                    found(spec, written.name, declared=True, verbatim=True)
    return tuple(out)


def _refreshes(data: Mapping[str, object]) -> bool:
    """Whether a release may have to start pages.yml: the site is deployed by it and includes an artifact."""
    pages = site.pages(data)
    return pages is not None and pages.on == site.PAGES_PUSH and bool(site.includes(data))


def refresh_job(data: Mapping[str, object], publishers: Sequence[IncludePublisher],
                needs: Sequence[workflowschema.Job], *, needs_declared: Sequence[str] = (),
                condition: str = "") -> tuple[workflowschema.Job, ...]:
    """si#1223 (Marco, 2026-12-23): the `REFRESH_JOB` of a release workflow whose `publishers` push what a `pages: push`
    site includes, or none. It needs the jobs `needs` and `needs_declared` and runs under `condition`; it asks for no
    job by name, no version and no "newest", which are the caller's (`_pages_refresh` for the derived release). It
    starts pages.yml where a publish moves the tag the include fetches, and says so where none does, because a
    dispatch would then fetch what the site has already.

    On GitHub-hosted Ubuntu; as `_rollout_dispatch` with no checkout, no container and `actions: write` alone.

    REJECTED: `workflow_run` on the release, which also rebuilds after rehearsals and patches of older lines and
    cannot tell them apart."""
    if not publishers or not _refreshes(data):
        return ()
    moved = any(publisher.moved for publisher in publishers)
    steps = ((workflowschema.Step(kernel_step=REFRESH_DISPATCH),) if moved else ()) + _unmoved_steps(data, publishers)
    return (workflowschema.Job(
        key=REFRESH_JOB, runner=workflowschema.Runner(kind=workflowschema.RUNNER_KINDS["github-ubuntu"],
                                                      labels=tuple(runners.TABLE["github-ubuntu"].labels)),
        needs=tuple(needs), needs_declared=tuple(needs_declared), condition=condition,
        timeout_minutes=ROLLOUT_TIMEOUT_MINUTES, no_checkout=True, starts_no_container=True,
        permission=_permissions({"actions": "write"}), step=steps),)


def _unmoved_steps(data: Mapping[str, object], publishers: Sequence[IncludePublisher], *, condition: str = ""
                   ) -> tuple[workflowschema.Step, ...]:
    """The step that names each include `publishers` push under other tags than the one the site fetches, or none."""
    moved = {artifact for publisher in publishers for artifact in publisher.moved}
    unmoved = [f"{item.artifact} ({item.reference})" for item in site.includes(data) if item.artifact not in moved
               and any(item.artifact in publisher.unmoved for publisher in publishers)]
    return (workflowschema.Step(kernel_step=REFRESH_NOTHING, condition=condition, params=(
        workflowschema.StepParam(param_name=UNMOVED_PARAM, param_value=", ".join(unmoved)),)),) if unmoved else ()


def _pages_refresh(manifest: Manifest, data: Mapping[str, object], entry: workflowgen.Workflow | None,
                   release: workflowschema.Job, promoted: Sequence[workflowschema.Job]
                   ) -> tuple[workflowschema.Job, ...]:
    """`refresh_job` for the derived release: after `release` and every job that publishes an included artifact,
    skipped on a rehearsal and, by `_newest_handed`, for a patch of an older line. A DIAGNOSIS: a declared job of
    this name, where GitHub would keep one of the two."""
    publishers = include_publishers(manifest, data, entry, (release, *promoted))
    jobs = refresh_job(data, publishers, (release, *_that_publish(publishers, promoted)),
                       needs_declared=_declared_that_publish(publishers), condition=_NOT_DRY_RUN)
    if jobs and entry is not None and any(job.name == REFRESH_JOB for job in entry.jobs):
        raise ValueError(
            f"workflow '{entry.key}': declares a job '{REFRESH_JOB}', the name of the derived job that starts "
            f"{PAGES_KEY}.yml once the release has published what the website includes (si#1223) - rename yours")
    return jobs


def _that_publish(publishers: Sequence[IncludePublisher], jobs: Sequence[workflowschema.Job]
                  ) -> tuple[workflowschema.Job, ...]:
    """The jobs among `jobs` that publish what the site includes."""
    keys = {publisher.job for publisher in publishers if not publisher.declared}
    return tuple(job for job in jobs if job.key in keys)


def _declared_that_publish(publishers: Sequence[IncludePublisher]) -> tuple[str, ...]:
    """The names of the declared jobs that publish what the site includes, each once."""
    return tuple(dict.fromkeys(publisher.job for publisher in publishers if publisher.declared))


def _website(manifest: Manifest, data: Mapping[str, object], entry: workflowgen.Workflow | None,
             release: workflowschema.Job, promoted: Sequence[workflowschema.Job] = ()
             ) -> tuple[workflowschema.Job, ...]:
    """si#862: the `docs` and `pages` jobs `website: { pages: release, by: }` switches on, or none.

    `docs` runs on the release job's machine and needs `release`, every promotion job (`promoted`) that writes a
    `published` artefact (si#916, Marco 2026-12-08, decision 6: simplon's `pypi`, so the site never documents a
    version nobody can install) or that takes an artifact a command of `by:` reads too (si#1458: simplon's `push-image`, whose
    image the installer on the site names by digest), and every job that publishes an artifact the site includes (si#1320,
    `include_publishers`), a declared one too, or it would fetch what the last release published; F10 retired
    `website: after:`, so those are the only ways to order it. Any other job, derived
    or declared beside the release, cannot skip the site by failing for its own reason (si#638's missing tap secret).
    `pages` runs on GitHub-hosted Ubuntu whatever the release's machine (plan decision 2): it takes no checkout and starts no container, so it needs none of a
    self-hosted kind's steps and gets no reap step beside its `pages: write`.

    Every refusal is a DIAGNOSIS: `by:` naming nothing (`workflowgen.resolve_command`), a leaf of it that would
    stop or be skipped with nobody watching, a plan with no `build:site` leaf (the upload would publish a directory
    nothing built), and a declared job named `docs` or `pages` (the derived job's name, as for `release`).

    `pages: push` derives no job here: its two jobs are pages.yml's (`derive_pages`, si#995)."""
    pages = site.pages(data)
    if pages is None or pages.on != site.PAGES_RELEASE:
        return ()
    for name in (DOCS_JOB, PAGES_JOB):
        if entry is not None and any(job.name == name for job in entry.jobs):
            raise ValueError(
                f"workflow '{entry.key}': declares a job '{name}', and `{site.SECTION}: pages: {pages.on}` derives "
                f"a job named '{name}' - rename yours, or take `pages:` out of `{site.SECTION}:` and keep your own")
    kinds = artifactsection.declared(data)
    leaves = promotions(manifest, data)
    publishing = {_job_key(leaf) for leaf in leaves if _writes_published(leaf.spec, kinds)}
    read = {a for _, leaf in workflowgen._leaves(manifest, workflowgen.Step(command=pages.by), f"'{site.SECTION}: by: {pages.by}'")
            for names in leaf.consumes.values() for a in names}
    publishing |= {_job_key(leaf) for leaf in leaves if read & {a for names in leaf.spec.consumes.values() for a in names}}
    publishers = include_publishers(manifest, data, entry, (release, *promoted))
    including = _that_publish(publishers, promoted)
    # Bounded like the release job on the same machine: a docs build that hangs is no verdict.
    docs = _docs_job(manifest, data, pages, runner=release.runner, timeout_minutes=release.timeout_minutes,
                     needs=(release, *(job for job in promoted if job.key in publishing or job in including)),
                     env=(_VERSION_ENV,),
                     opening=(workflowschema.Step(kernel_step=RELEASE_CUT, condition=_DRY_RUN),
                              workflowschema.Step(kernel_step=RELEASE_ON_ORIGIN, condition=_NOT_DRY_RUN),
                              # a rehearsal publishes nothing, so there is no tag to have moved
                              *_unmoved_steps(data, publishers, condition=_NOT_DRY_RUN)))
    docs = replace(docs, needs_declared=_declared_that_publish(publishers))
    return docs, _pages_job(docs, condition=_NOT_DRY_RUN)


def _writes_published(spec: Task, kinds: Mapping[str, artifactsection.Declared]) -> bool:
    return any(kinds[a].kind == PUBLISHED_KIND for names in spec.produces.values() for a in names if a in kinds)


def _docs_job(manifest: Manifest, data: Mapping[str, object], pages: site.Pages, *, runner: workflowschema.Runner,
              timeout_minutes: int | None, needs: tuple[workflowschema.Job, ...],
              env: tuple[workflowschema.RunnerEnv, ...], opening: tuple[workflowschema.Step, ...]
              ) -> workflowschema.Job:
    """The `docs` job of release.yml (si#862) and of pages.yml (si#995): `opening`, the `website: by:` command, and
    the upload of the declared output LAST (si#851). With a `website: include:` from GitHub Packages (si#995) the command step gets the
    run's GITHUB_TOKEN and the job `packages: read`, which `build:site` fetches the included artifacts with; without
    one, neither. The refusals are `_website`'s, which it documents."""
    where = f"'{site.SECTION}: by: {pages.by}'"
    group, name = workflowgen.resolve_command(manifest, pages.by, where=where)
    leaves = workflowgen._leaves(manifest, workflowgen.Step(command=pages.by), where)
    for line, leaf in leaves:
        workflowgen.require_unattended(leaf, line, where)
        if leaf.unattended is not True:
            raise ValueError(
                f"{where}: '{line}' cannot run in the docs job unattended - it declares `unattended: false`, and "
                f"the job would stop there or publish a site without it; name a command that plans only "
                f"unattended leaves")
    if not any(leaf.command == BuildSite.KEY for _, leaf in leaves):
        raise ValueError(
            f"{where}: '{pages.by}' plans no `{BuildSite.KEY}` leaf, so the docs job would upload a "
            f"directory nothing built - name the command that builds the site (a `{BuildSite.KEY}` leaf, "
            f"or an aggregate that plans one)")
    output = site.declared(data).output
    # si#1298: the run's token opens GitHub Packages only, so only an include from there needs it.
    fetching = any(githubpackages.is_github_packages(include.registry) for include in site.includes(data))
    token = (workflowschema.RunnerEnv(env_name=_GITHUB_TOKEN, env_value=_SECRET.format(name=_GITHUB_TOKEN)),)
    return workflowschema.Job(
        key=DOCS_JOB, runner=runner, needs=needs, timeout_minutes=timeout_minutes,
        permission=_permissions({"contents": "read", **({"packages": "read"} if fetching else {})}), env=env,
        # si#718: the launcher's first run, its pip install, in a step of its own before the token is handed over.
        step=(*_prepare(manifest, runner.kind.platform), *opening,
              *((workflowschema.Step(kernel_step=PROVISION),) if fetching else ()),
              workflowschema.Step(task=manifest.tasks[group][name], command_words=pages.by,
                                  env=token if fetching else ()),
              workflowschema.Step(kernel_step=PAGES_UPLOAD,
                                  params=(workflowschema.StepParam(param_name=PATH_PARAM, param_value=output),))))


def _pages_job(docs: workflowschema.Job, *, condition: str = "") -> workflowschema.Job:
    """The `pages` job after `docs` (si#851): on GitHub-hosted Ubuntu, no checkout, no container; the deploy under
    `condition` (release.yml's skips it on a rehearsal; pages.yml has none)."""
    return workflowschema.Job(
        key=PAGES_JOB, runner=workflowschema.Runner(kind=workflowschema.RUNNER_KINDS["github-ubuntu"],
                                                    labels=tuple(runners.TABLE["github-ubuntu"].labels)),
        needs=(docs,), no_checkout=True, starts_no_container=True, concurrency=PAGES_CONCURRENCY,
        permission=_permissions({"pages": "write", "id-token": "write"}),
        environment=workflowschema.DeployEnvironment(environment_name=PAGES_ENVIRONMENT,
                                                     url=f"${{{{ steps.{DEPLOYMENT_ID}.outputs.page_url }}}}"),
        step=(workflowschema.Step(kernel_step=PAGES_CONFIGURE),
              workflowschema.Step(kernel_step=PAGES_DEPLOY, step_id=DEPLOYMENT_ID, condition=condition)))


#: si#995, F3 (Marco, 2026-12-08): `push` means after a green CI on the default branch, never a raw push. The docs
#: job runs on a dispatch, or on a CI run that succeeded and was no pull request's (`workflow_run.branches` filters
#: on the head branch, which a fork's pull request from its own `main` would also match).
AFTER_GREEN_CI = ("github.event_name == 'workflow_dispatch' || (github.event.workflow_run.conclusion == 'success' "
                  "&& github.event.workflow_run.event != 'pull_request')")


def derive_pages(manifest: Manifest, data: Mapping[str, object], ci: workflowgen.Workflow | None,
                 read: "automerge.Reader | None" = None
                 ) -> workflowschema.Workflow | None:
    """si#995 (Marco, 2026-12-08, option A, F3): pages.yml, the workflow `website: pages: push` derives, or None for
    any other `pages:`. On `workflow_run` of the CI workflow `ci` (derived or declared; a hand-written one's `name:`
    is read by `read`, as auto-merge reads it), completed on the default branch, and on dispatch, with no `paths:`
    filter: the site follows the repository after a green CI, and a dispatch is how a publish of an included
    artifact brings it up to date - release.yml's own, where the release publishes it (`refresh_job`, si#1223). A `docs` job on the product runner under `AFTER_GREEN_CI`, bounded as
    release.yml's is by default, then `pages` as `_website` builds them; no tag is cut or required, because no
    version is documented. The refusals are `_website`'s (`_docs_job`), and a DIAGNOSIS where there is no CI
    workflow to follow."""
    from simplon.tasks import automerge  # it builds on cipipeline, which imports this module lazily
    pages = site.pages(data)
    if pages is None or pages.on != site.PAGES_PUSH:
        return None
    if ci is None:
        raise ValueError(
            f"'{site.SECTION}: pages: {site.PAGES_PUSH}' deploys the site after a green CI on the default branch, "
            f"and the product has no CI workflow - none is derived and none is declared under "
            f"`{workflowgen.SECTION}: {cipipeline.KEY}:` - so nothing would start pages.yml but a dispatch. Place a "
            f"push leaf, declare your CI workflow, or deploy with `pages: {site.PAGES_RELEASE}`")
    name = automerge._trigger(ci, "the CI workflow pages.yml follows", read).name
    kind, labels = cipipeline.runner_of(data)
    runner = workflowschema.Runner(kind=workflowschema.RUNNER_KINDS[kind.kind], labels=labels,
                                   python=cipipeline.python_of(data))
    docs = replace(_docs_job(manifest, data, pages, runner=runner,
                             timeout_minutes=workflowgen.RELEASE_TIMEOUT_MINUTES, needs=(), env=(), opening=()),
                   condition=AFTER_GREEN_CI)
    return logged_in(workflowschema.Workflow(
        path=f"{workflowgen.DIRECTORY}/{PAGES_KEY}.yml", title=PAGES_KEY,
        trigger=(workflowschema.Trigger(event="workflow_run_main", workflows=(name,), types=("completed",)),
                 workflowschema.Trigger(event="dispatch")),
        job=(docs, _pages_job(docs)), permission=_permissions({"contents": "read"})), manifest, data)


def pages_workflow(model: workflowschema.Workflow, manifest: Manifest, data: Mapping[str, object], *,
                   product: str) -> workflowgen.Workflow:
    """si#995: the model `derive_pages` built, as the `workflowgen.Workflow` the renderer writes."""
    return workflowgen.Workflow(
        key=PAGES_KEY, path=model.path, name=model.title, on=cipipeline._on(model.trigger),
        extras={"permissions": {p.scope: p.access for p in model.permission}},
        jobs=tuple(_to_job(job, manifest, data, None, product=product) for job in model.job), derived=True)


def refuse_pages_where_declared(data: Mapping[str, object], own: Set[str]) -> None:
    """si#995: `website: pages: push` beside a `workflows: pages:` entry. The entry switches the derived pages.yml
    off (si#860's one switch rule), so `pages: push` would deploy nothing. A DIAGNOSIS, as
    `refuse_pages_nobody_derives` is for `pages: release`."""
    pages = site.pages(data)
    if pages is None or pages.on != site.PAGES_PUSH or PAGES_KEY not in own:
        return
    raise ValueError(
        f"'{site.SECTION}: pages: {site.PAGES_PUSH}' derives {workflowgen.DIRECTORY}/{PAGES_KEY}.yml, and "
        f"`{workflowgen.SECTION}: {PAGES_KEY}:` declares that workflow, which switches the derived one off - so "
        f"nothing would deploy the site. Take `pages:` and `by:` out of `{site.SECTION}:` and keep your own, or "
        f"take `{workflowgen.SECTION}: {PAGES_KEY}:` out")


def _raised(base: Mapping[str, str], *needs: Mapping[str, str]) -> dict[str, str]:
    """si#984: `base` with each scope `needs` names raised to the highest level any of them asks for. A level
    outside `_ACCESS_ORDER` is never replaced: it is the product's own spelling, and the renderer says it."""
    out = dict(base)
    for need in needs:
        for scope, access in need.items():
            held = out.get(scope)
            if held is None or (held in _ACCESS_ORDER and _ACCESS_ORDER.index(access) > _ACCESS_ORDER.index(held)):
                out[scope] = access
    return out


def _permissions(scopes: Mapping[str, str]) -> tuple[workflowschema.Permission, ...]:
    return tuple(workflowschema.Permission(scope=scope, access=access) for scope, access in scopes.items())


def to_workflow(model: workflowschema.Workflow, manifest: Manifest, data: Mapping[str, object],
                entry: workflowgen.Workflow | None, *, product: str) -> workflowgen.Workflow:
    """The model as the `workflowgen.Workflow` the renderer writes: the model's trigger, its token scopes and the
    release concurrency, and the converted `release` job, `artifacts` (si#789) and the promotion jobs (si#916)
    ahead of the entry's own jobs, which come after the tag and may take what `artifacts` built, with the entry's other
    workflow-level keys and its note. The website's `docs` and `pages` (si#862) follow the entry's jobs, which `docs`
    waits for. `release` is set, because `workflowgen.render` inserts the app-secrets check
    (si#574) into the job of that name; `derived` is set, because the job is."""
    words, spec = _the_release(manifest)
    base = entry if entry is not None else workflowgen.Workflow(key=workflowgen.RELEASE_KEY, path=model.path,
                                                               sources=sources.declared(data))
    own = {key: value for key, value in base.extras.items() if key != "permissions"}
    extras = {"permissions": {p.scope: p.access for p in model.permission}, "concurrency": dict(_RELEASE_CONCURRENCY),
              **own}
    # si#916: the release job checks the promotion jobs' secrets beside its own, before the cut.
    # si#986 review: a promotion is known by its leaf, not by a name the fixed jobs do not use - where no rollout,
    # website or `artifacts` job is derived, a promotion may bear that name (`_promotion_jobs`).
    promotions = {_job_key(leaf) for leaf in _promotions(manifest, (words, spec), entry)}
    promoted = tuple(job for job in model.job[1:] if job.key in promotions)
    on_tag = frozenset((ARTIFACTS_JOB, *map(native_job, spec.ci.native)))
    built = tuple(job for job in model.job[1:] if job.key in on_tag - promotions)
    release = _to_job(model.job[0], manifest, data, spec, product=product, checked=(*built, *promoted),
                      gated=gates(manifest, data), planned=_planned_natives(model, spec), reported=model.job)
    # si#1167: the jobs that run a nightly file, right after `release`.
    calls = tuple(_call_job(job) for job in model.job[1:] if job.call is not None)
    if not calls:
        release = replace(release, note="\n\n".join(p for p in (release.note, NO_NIGHTLY_NOTE) if p))
    planned = _planned_natives(model, spec)
    rest = [_to_job(job, manifest, data, spec, product=product, promotion=job.key in promotions, on_tag=on_tag,
                    planned=planned, reported=model.job)
            for job in model.job[1:] if job.call is None]
    fixed = [job for job in rest if job.name not in promotions]
    artifacts = tuple(job for job in fixed if job.name in on_tag)
    promoting = tuple(replace(job, note=_promotion_note(derived, words))
                      for job, derived in zip(rest, (job for job in model.job[1:] if job.call is None))
                      if job.name in promotions)
    # si#686: the `commit` job and the host jobs run before `release`, and are written before it.
    hosts = {host.key for host in hosted(manifest, spec, f"release aggregate '{words}'")}
    early = tuple(job for job in fixed if job.name == COMMIT_JOB and (hosts or planned)) + tuple(
        job for job in fixed if job.name in hosts or job.name in planned) + tuple(
        job for job in fixed if job.name == ACROSS_CELLS_JOB and hosts)
    website = tuple(job for job in fixed if job.name in (DOCS_JOB, PAGES_JOB, REFRESH_JOB))
    rollout = tuple(job for job in fixed if job.name == ROLLOUT_JOB)
    report = tuple(job for job in fixed if job.name == cipipeline.REPORT_JOB)
    # si#920: what nothing on the tag builds is said on the job that would have built it, or on `release` where
    # no `artifacts` job is derived, so "nothing to build" and "cannot build" do not look alike.
    left = _left_out_note(left_off_the_tag(manifest, data))
    if left and artifacts:
        artifacts = (replace(artifacts[0], note="\n\n".join(p for p in (artifacts[0].note, left) if p)), *artifacts[1:])
    elif left:
        release = replace(release, note="\n\n".join(p for p in (release.note, left) if p))
    manual = _manual_note(left_to_a_person(manifest, data))
    if manual:
        release = replace(release, note="\n\n".join(p for p in (release.note, manual) if p))
    return replace(base, name=model.title, path=model.path, on=cipipeline._on(model.trigger), extras=extras,
                   jobs=(*early, release, *calls, *artifacts, *promoting,
                         *(_declared_on_the_commit(job, tuple(call.name for call in calls)) for job in base.jobs),
                         *website, *rollout, *report), release=words, derived=True)


def _planned_natives(model: workflowschema.Workflow, spec: ReleaseTask) -> frozenset[str]:
    """si#1321: the jobs of `model` that run what the aggregate plans for a platform of its `ci: native:`."""
    return frozenset(native_job(platform, workflowgen.RELEASE_JOB) for platform in spec.ci.native) & {
        job.key for job in model.job}


def _call_job(job: workflowschema.Job) -> workflowgen.Job:
    """si#1167: a model job that runs a workflow file as the renderer's: `uses:` the file, `with:` its inputs,
    `secrets: inherit` where the model says so, its `needs:` and its token scopes. No machine and no step: the
    called file's jobs name their own."""
    assert job.call is not None
    extras: dict[str, object] = {}
    needs = [need.key for need in job.needs]
    if needs:
        extras["needs"] = needs[0] if len(needs) == 1 else needs
    if job.permission:
        extras["permissions"] = {p.scope: p.access for p in job.permission}
    if job.call.inputs:
        extras["with"] = {param.param_name: param.param_value for param in job.call.inputs}
    if job.call.inherit_secrets:
        extras["secrets"] = "inherit"
    workflow = job.call.workflow.rsplit("/", 1)[-1]
    return workflowgen.Job(name=job.key, runs_on="", steps=(), checkout=False, extras=extras,
                           calls=f"./{job.call.workflow}", note=NIGHTLY_NOTE.format(workflow=workflow))


def _declared_on_the_commit(job: workflowgen.Job, tested: Sequence[str] = ()) -> workflowgen.Job:
    """si#1170: a job declared under `workflows: release:` beside the derived ones, on the commit `release` fixed, as
    `_on_the_commit` puts every derived job there: its generated checkout takes `COMMIT_REF`, and it needs `release`.
    A job that declines the generated checkout, or names a ref of its own, is left as it is. si#1167: every job
    declared beside the release also waits for the nightly jobs `tested`, since what it does may publish."""
    if (not job.checkout or job.checkout_ref) and not tested:
        return job
    declared = job.extras.get("needs")
    listed = ([declared] if isinstance(declared, str) else
              [str(need) for need in declared] if isinstance(declared, (list, tuple)) else [])
    listed += [test for test in tested if test not in listed]
    if not job.checkout or job.checkout_ref:
        return replace(job, extras=_needing(job.extras, listed))
    if workflowgen.RELEASE_JOB not in listed:
        listed.insert(0, workflowgen.RELEASE_JOB)
    return replace(job, extras=_needing(job.extras, listed), checkout_ref=COMMIT_REF)


def _needing(extras: Mapping[str, object], listed: Sequence[str]) -> dict[str, object]:
    """`extras` with `needs:` set to `listed`, where the job had it, else first."""
    needs: object = listed[0] if len(listed) == 1 else list(listed)
    return ({key: needs if key == "needs" else value for key, value in extras.items()} if "needs" in extras
            else {"needs": needs, **extras})


def _to_job(job: workflowschema.Job, manifest: Manifest, data: Mapping[str, object], spec: ReleaseTask | None, *,
            product: str, checked: Sequence[workflowschema.Job] = (), promotion: bool = False,
            emulates: Sequence[str] = (), gated: Mapping[str, tuple[str, str, str]] | None = None,
            on_tag: Set[str] = frozenset((ARTIFACTS_JOB,)), planned: Set[str] = frozenset(),
            reported: Sequence[workflowschema.Job] = ()) -> workflowgen.Job:
    """One model job as the renderer's job. The kernel steps are written here, and the command steps carry the
    model's `if:`, `env:` and `id:` in the order GitHub's own documentation writes them. The machine is the
    model's runner: its labels, and the kind's own `env:` beside the job's. `spec` is the release aggregate
    `to_workflow` derived from, whose `ci: emulates:` the emulation step registers, else `emulates` (si#1286, a job
    after the release's cells). A job with a `matrix` is those cells: machine, shell and launcher are the row's. The secrets check also
    covers the command steps of the `checked` jobs (si#916, si#1321: the promotions and the jobs `on_tag`, checked in `release`). `promotion`
    says the job is one of those, whatever its name. `gated` (si#1122, `gates`) are the checked jobs skipped while
    a variable is unset: what only they need is checked only while it is set, and the job's outputs carry each
    variable's verdict to their `if:`. `on_tag` (si#1321) are the jobs that run the release's producers, `planned` those
    that run a platform's leaves of the aggregate before `release`, which holds the rest of them. `reported` (si#450) are
    the jobs whose results the report's job reads."""
    gated = gated or {}
    reporting = any(step.kernel_step == REPORT for step in job.step)
    # The test archive is the release job's alone (si#509); `docs` and `pages` ask nothing of it.
    archive, unarchived = (workflowgen._release_archive(manifest, workflowgen.report_dir(data) if reporting else "")
                           if job.key == workflowgen.RELEASE_JOB else ((), ""))
    needed: dict[str, list[str]] = {}
    # si#1122: the variables each secret waits for; "" where a step that always runs needs it.
    waits: dict[str, set[str]] = {}
    for owner, step in (*((job.key, step) for step in job.step),
                        *((other.key, step) for other in checked for step in other.step)):
        if _runs_the_product(step):
            for env in step.env:
                if env.env_name != _GITHUB_TOKEN and env.env_value == _SECRET.format(name=env.env_name):
                    needed.setdefault(env.env_name, []).append(step.command_words)
                    waits.setdefault(env.env_name, set()).add(gated[owner][0] if owner in gated else "")
    skips = {key: gate for key, gate in gated.items() if any(other.key == key for other in checked)}
    # si#686: a job on a runner kind that is a platform cell (`hosted`); its kernel scripts state bash, since a
    # Windows job's own shell is cmd.
    kind = next(name for name, known in workflowschema.RUNNER_KINDS.items() if known is job.runner.kind)
    cell = workflowgen.host_cell(runners.TABLE[kind])
    bash: dict[str, object] = {"shell": "bash"} if cell is not None else {}
    steps: list[workflowgen.Step] = []
    advised: dict[str, str] = {}  # si#1389: what an advisory leaf handed on through the cache
    # si#1248: the ids of the advisory leaves' steps, unique in the job (`cipipeline._leaf_ids`), by step index; two
    # steps of one leaf (a rehearsal and the real run) each get one.
    advisory_at = [at for at, step in enumerate(job.step) if step.advisory and not step.step_id]
    advisory_ids = dict(zip(advisory_at, cipipeline._leaf_ids(
        [job.step[at].command_words + "#" * n for n, at in enumerate(advisory_at)]).values()))
    for at, step in enumerate(job.step):
        if step.kernel_step == PASS_SECRETS_CHECK:
            steps.append(_pass_secrets_check(needed, later=tuple(
                step.command_words for other in checked if other.key not in on_tag
                for step in other.step if step.task is not None), rebuilt=tuple(
                step.command_words for other in checked if other.key in on_tag
                for step in other.step if step.task is not None),
                waits=waits, skips=skips))
        elif step.kernel_step == EMULATION:
            steps.append(workflowgen.emulation_step(spec.ci.emulates if spec is not None else emulates)._replace(note=(
                f"si#570: the release aggregate's `ci: {workflowgen.EMULATES_KEY}:`, registered before anything in "
                f"the job runs.")))
        elif step.kernel_step == cipipeline.ARCH_CHECK:
            steps.append(cipipeline.arch_check_step())
        elif step.kernel_step == PROVISION:
            # si#686: on a Windows host the launcher is `<product>.cmd`, in the job's `cmd`; si#1286: a cell's, its row's.
            entry = (cipipeline.CELL_ENTRY if job.matrix is not None else
                     f"{product}.cmd" if cell is not None and cell.windows else workflowgen.launcher(product))
            steps.append(workflowgen.Step(verbatim={"name": "Provision the launcher before any step holds a token",
                                                    "run": f"{entry} help"},
                                          # pages.yml (si#995, no release aggregate) cuts no tag
                                          note=(PROVISION_NOTE if spec is not None
                                                else PROVISION_NOTE.replace("before the cut", "before the build"))
                                          + ("\n" + COMMIT_PROVISION_NOTE
                                             if any(other.kernel_step == RELEASE_COMMIT for other in job.step)
                                             else "")))
        elif step.kernel_step == RELEASE_CUT:
            # The release job cuts on every run; the docs job only on a rehearsal (si#862), with the note.
            cut_note = (PROMOTION_CUT_NOTE if promotion else ARTIFACTS_CUT_NOTE if job.key in on_tag
                        else CUT_NOTE)
            steps.append(workflowgen.Step(verbatim={"name": "Cut the tag in this checkout",
                                                    **({"if": step.condition} if step.condition else {}), **bash,
                                                    "run": workflowgen.RELEASE_CUT},
                                          note=cut_note if step.condition else ""))
        elif step.kernel_step == RELEASE_ON_ORIGIN:
            steps.append(workflowgen.Step(verbatim={"name": "The tag is on origin at this commit",
                                                    "if": step.condition, "run": workflowgen.RELEASE_ON_ORIGIN},
                                          note=PROMOTION_ON_ORIGIN_NOTE if promotion
                                          else ARTIFACTS_ON_ORIGIN_NOTE if job.key in on_tag
                                          else ON_ORIGIN_NOTE))
        elif step.kernel_step == PAGES_UPLOAD:
            path = next(p.param_value for p in step.params if p.param_name == PATH_PARAM)
            steps.append(workflowgen.Step(verbatim={**({"if": step.condition} if step.condition else {}),
                                                    "uses": workflowgen.UPLOAD_PAGES_ACTION, "with": {"path": path}}))
        elif step.kernel_step == PAGES_CONFIGURE:
            steps.append(workflowgen.Step(verbatim={"uses": workflowgen.CONFIGURE_PAGES_ACTION,
                                                    "with": {"enablement": True}}))
        elif step.kernel_step == PAGES_DEPLOY:
            steps.append(workflowgen.Step(verbatim={"id": step.step_id, "uses": workflowgen.DEPLOY_PAGES_ACTION,
                                                    **({"if": step.condition} if step.condition else {})}))
        elif step.kernel_step == RELEASE_STAMP:
            steps.append(workflowgen.Step(verbatim={"name": "The build will be stamped with the version", **bash,
                                                    "run": workflowgen.RELEASE_STAMP}))
        elif step.kernel_step == DRY_RUN_TAIL:
            notes = next((p.param_value for p in step.params if p.param_name == NOTES_PARAM), "")
            tail = (f'echo "dry run: no draft, no tag pushed, nothing published. The notes for $RELEASE_VERSION:"\n'
                    f"cat {shlex.quote(notes)}\n" if notes else
                    'echo "dry run: nothing published for $RELEASE_VERSION"\n')
            steps.append(workflowgen.Step(verbatim={"name": "What a release would have published (dry run)",
                                                    "if": step.condition, "run": tail}))
        elif step.kernel_step == REPORT:
            steps.extend(archive)
        elif step.kernel_step == cipipeline.RESULTS_UPLOAD:
            reports = cipipeline._reports(data)
            steps += (cipipeline._results_into_cache(job, workflowgen.RELEASE_KEY, reports) if handoffs.declared(data)
                      else cipipeline._results_steps(job, workflowgen.RELEASE_KEY, reports))
        elif step.kernel_step == cipipeline.RESULTS_DOWNLOAD:
            reports = cipipeline._reports(data)
            needs_of = {*(need.key for need in job.needs), *job.needs_declared}
            fetched = (cipipeline._results_from_cache([each for each in reported if each.key in needs_of], reports)
                       if handoffs.declared(data) else [cipipeline._download_step(workflowgen.RELEASE_KEY, reports)])
            steps += [_only_where(each, step) for each in fetched]
        elif step.kernel_step == cipipeline.REPORT_UPLOAD:
            steps += workflowgen.report_upload(cipipeline._reports(data), required=not cipipeline._reports_unasked(job))
        elif step.kernel_step == PYPI_UPLOAD:
            path = next(p.param_value for p in step.params if p.param_name == PACKAGES_PARAM)
            steps.append(workflowgen.Step(verbatim={"name": "Upload to PyPI by Trusted Publishing",
                                                    "if": step.condition, "uses": PYPI_PUBLISH_ACTION,
                                                    "with": {PACKAGES_PARAM: path, "skip-existing": True}},
                                          note=PYPI_UPLOAD_NOTE.format(environment=job.environment.environment_name
                                                                       if job.environment else PYPI_ENVIRONMENT),
                                          holds_handoff=True))
        elif step.kernel_step == PREPARE:
            first = not any(other.kernel_step == PREPARE for other in job.step[:at])
            steps.append(workflowgen.Step(command=next(p.param_value for p in step.params
                                                       if p.param_name == PREPARE_PARAM),
                                          modifiers={"env": {env.env_name: env.env_value for env in step.env}}
                                          if step.env else {},
                                          note=PREPARE_NOTE if first else ""))
        elif step.kernel_step == cipipeline.REGISTRY_PULL:
            steps.append(cipipeline._registry_pull_step(cipipeline.job_pins(manifest, data, job, _prepared(job))))
        elif step.kernel_step == ROLLOUT_DISPATCH:
            steps.append(_dispatch_step(next(p.param_value for p in step.params if p.param_name == WORKFLOW_PARAM)))
        elif step.kernel_step == REFRESH_DISPATCH:
            steps.append(_refresh_step())
        elif step.kernel_step == REFRESH_NOTHING:
            steps.append(_not_refreshed_step(_unmoved_of(step), docs=job.key == DOCS_JOB, condition=step.condition))
        elif step.kernel_step == RELEASE_APP:
            steps.append(workflowgen.Step(verbatim={
                "name": "Name the GitHub App secrets of this repository", "id": APP_PREFIX_ID,
                "run": APP_PREFIX_SHELL + 'echo "prefix=$prefix" >> "$GITHUB_OUTPUT"\n'}, note=APP_NOTE))
            steps.append(workflowgen.Step(verbatim={
                "name": "Ask whether a GitHub App cuts the tag", "id": APP_ID,
                "env": {"PREFIX": f"${{{{ steps.{APP_PREFIX_ID}.outputs.prefix }}}}",
                        "SET_CLIENT_ID": APP_CLIENT[:-3] + " != '' }}", "SET_APP_KEY": APP_KEY[:-3] + " != '' }}"},
                "run": _app_script()}))
        elif step.kernel_step == RELEASE_APP_TOKEN:
            inner = step.condition.removeprefix("${{").removesuffix("}}").strip()
            body: dict[str, object] = {
                "id": APP_TOKEN_ID,
                "if": f"${{{{ steps.{APP_ID}.outputs.token == 'app'{f' && {inner}' if inner else ''} }}}}",
                "uses": workflowgen.APP_TOKEN_ACTION,
                "with": {"client-id": APP_CLIENT, "private-key": APP_KEY, "owner": "${{ github.repository_owner }}",
                         "repositories": "${{ github.event.repository.name }}", "permission-contents": "write",
                         "permission-workflows": "write"}}
            steps.append(workflowgen.Step(verbatim=body, note=APP_TOKEN_NOTE))
        elif step.kernel_step == RELEASE_NEWEST and not step.params:
            steps.append(workflowgen.Step(verbatim={
                "name": "Ask again whether this release is the newest", "id": step.step_id, **bash,
                "env": {"GH_TOKEN": _SECRET.format(name=_GITHUB_TOKEN)}, "run": _newest_script(again=True)},
                note=NEWEST_AGAIN_NOTE))
        elif step.kernel_step == RELEASE_NEWEST:
            movers = [p.param_value for p in step.params if p.param_name == MOVERS_PARAM]
            steps.append(workflowgen.Step(verbatim={
                "name": "Decide whether this release is the newest", "id": step.step_id,
                "env": {"GH_TOKEN": _SECRET.format(name=_GITHUB_TOKEN), MOVERS_ENV: "; ".join(movers)},
                "run": _newest_script()},
                note=NEWEST_NOTE.format(movers="\n".join(f"- {mover}" for mover in movers))))
        elif step.kernel_step == TAG_FROM:
            steps.append(workflowgen.Step(verbatim={
                "name": f"Read the tag {step.command_words} would publish under", "if": step.condition, "shell": "bash",
                "env": {p.param_name: p.param_value for p in step.params}, "run": TAG_FROM_SCRIPT}))
        elif step.kernel_step == FORMULA_NOT_CHECKED:
            steps.append(workflowgen.Step(verbatim={
                "name": f"Say what the rehearsal of {step.command_words} did not check", "if": step.condition, **bash,
                "env": {"WORDS": step.command_words, "NOT_CHECKED": ", ".join(homebrewbinary.NOT_CHECKED)},
                "run": FORMULA_NOT_CHECKED_SCRIPT}))
        elif step.kernel_step == ADVISORY_UPLOAD and handoffs.declared(data):
            handed = _advisory_name(job.key, step.artifact)
            record = next(p.param_value for p in step.params if p.param_name == RECORD_PARAM)
            steps += workflowgen._steps_of(cachehandoff.send(
                handed, record, workflow=workflowgen.RELEASE_KEY, condition=step.condition, tolerant=True,
                note=ADVISORY_UPLOAD_NOTE.format(words=step.command_words, job=ACROSS_CELLS_JOB)))
            advised.update(cachehandoff.outputs(handed))
        elif step.kernel_step == ADVISORY_UPLOAD:
            steps.append(workflowgen.Step(verbatim={
                "name": f"Hand on what {step.command_words} recorded (advisory)", "if": step.condition,
                "continue-on-error": True, "uses": workflowgen.UPLOAD_ACTION,
                "with": {"name": _advisory_name(job.key, step.artifact),
                         "path": next(p.param_value for p in step.params if p.param_name == RECORD_PARAM),
                         "if-no-files-found": "ignore", "retention-days": workflowgen.retention(True),
                         "overwrite": True}},
                note=ADVISORY_UPLOAD_NOTE.format(words=step.command_words, job=ACROSS_CELLS_JOB)))
        elif step.kernel_step == ADVISORY_COMPARE:
            steps.extend(_across_cells_steps(job, cached=handoffs.declared(data)))
        elif step.kernel_step == RELEASE_COMMIT:
            steps.append(workflowgen.Step(verbatim={
                "name": "Fix the commit the release is cut from, and check it out", "id": step.step_id,
                "env": {"GH_TOKEN": _SECRET.format(name=_GITHUB_TOKEN),
                        # si#686: where a `commit` job fixed it first, the release takes that one.
                        COMMIT_ENV: (f"${{{{ inputs.commit || {HOST_COMMIT} }}}}"
                                     if any(p.param_name == COMMIT_FROM_JOB for p in step.params)
                                     else "${{ inputs.commit }}"),
                        DEFAULT_BRANCH_ENV: "${{ github.event.repository.default_branch }}",
                        TAG_TOKEN_ENV: f"${{{{ steps.{APP_ID}.outputs.token }}}}"
                        if any(p.param_name == TAG_TOKEN_PARAM for p in step.params) else "github"},
                "run": _commit_script()}, note=COMMIT_NOTE))
        else:
            # si#1248: an advisory leaf's step carries an id the step after it reads, and its red is tolerated.
            ident = step.step_id or (advisory_ids[at] if step.advisory else "")
            modifiers: dict[str, object] = {"id": ident} if ident else {}
            if step.condition:
                modifiers["if"] = step.condition
            if step.env:
                modifiers["env"] = {env.env_name: env.env_value for env in step.env}
            if step.advisory or step.tolerated:
                modifiers["continue-on-error"] = True
            if step.timeout_minutes is not None:
                modifiers["timeout-minutes"] = step.timeout_minutes
            params = {param.param_name: EnvValue(param.param_env) if param.param_env else param.param_value
                      for param in step.params}
            steps.append(workflowgen.Step(command=step.command_words, modifiers=modifiers, params=params,
                                          note=cipipeline.ADVISORY_NOTE.format(words=step.command_words)
                                          if step.advisory else CARRIED_NOTES.get(step.kernel_step, "")))
            if step.advisory:
                both = {other.condition for other in job.step
                        if other.task is not None and other.command_words == step.command_words}
                only = (step.condition.removeprefix("${{").removesuffix("}}").strip()
                        if {_DRY_RUN, _NOT_DRY_RUN} <= both else "")
                steps.append(cipipeline.advisory_step(step.command_words, ident, only))
    runner = runners.TABLE[kind]
    labels = job.runner.labels
    extras: dict[str, object] = {}
    if job.needs or job.needs_declared:
        needs = [*(need.key for need in job.needs), *job.needs_declared]
        extras["needs"] = needs[0] if len(needs) == 1 else needs
    if job.condition:
        extras["if"] = job.condition
    outputs: dict[str, object] = dict(advised)
    handed_on: dict[str, object] = {}
    if cipipeline._hands_on(job):
        handed_on, attempts = cipipeline._handing_on(job)
        axis, values = cipipeline._cell_values(job)
        outputs |= {**attempts, **(cachehandoff.outputs(cipipeline._results_cached(job), values if axis else (), axis)
                               if handoffs.declared(data) else {})}
    if any(step.kernel_step == PASS_SECRETS_CHECK for step in job.step) and skips:
        outputs |= {variable: f"${{{{ steps.{PASS_SECRETS_CHECK}.outputs.{variable} }}}}"
                   for variable in dict.fromkeys(gate[0] for gate in skips.values())}
    # si#1170: the commit the release is cut from, for every later job's checkout (`COMMIT_REF`).
    for step in job.step:
        if step.kernel_step == RELEASE_COMMIT:
            outputs[COMMIT_OUTPUT] = f"${{{{ steps.{step.step_id}.outputs.{COMMIT_OUTPUT} }}}}"
        if step.kernel_step == RELEASE_NEWEST and job.key in (workflowgen.RELEASE_JOB, DOCS_JOB):
            outputs[NEWEST_OUTPUT] = f"${{{{ steps.{step.step_id}.outputs.{NEWEST_OUTPUT} }}}}"
    if outputs:
        extras["outputs"] = outputs
    if job.environment is not None:
        extras["environment"] = ({"name": job.environment.environment_name, "url": job.environment.url}
                                 if job.environment.url else job.environment.environment_name)
    if job.permission:
        extras["permissions"] = {p.scope: p.access for p in job.permission}
    if job.concurrency:
        extras["concurrency"] = {"group": job.concurrency, "cancel-in-progress": False}
    if job.timeout_minutes is not None:
        extras["timeout-minutes"] = job.timeout_minutes
    if job.key == ACROSS_CELLS_JOB or job.key == cipipeline.REPORT_JOB and cipipeline._reports_unasked(job):
        extras["continue-on-error"] = True
    # The kind's own settings after the job's (si#267), as the entry's runner env stood before si#862.
    job_env = {**{env.env_name: env.env_value for env in job.env}, **handed_on, **runner.env}
    if job_env:
        extras["env"] = job_env
    note = {workflowgen.RELEASE_JOB: unarchived, ARTIFACTS_JOB: ARTIFACTS_NOTE, COMMIT_JOB: COMMIT_JOB_NOTE,
            ACROSS_CELLS_JOB: ACROSS_CELLS_NOTE, cipipeline.REPORT_JOB: REPORT_JOB_NOTE,
            DOCS_JOB: _docs_note(job, data) if job.key == DOCS_JOB else "",
            PAGES_JOB: PAGES_NOTE if spec is not None else PAGES_NOTE.replace("the release's machine",
                                                                              "the docs job's machine"),
            REFRESH_JOB: "\n".join((REFRESH_NOTE, *((REFRESH_REHEARSED,) if "inputs.dry_run" in job.condition else ()),
                                    *((REFRESH_NEWEST,) if NEWEST_IN_JOB in job.condition else ()))),
            ROLLOUT_JOB: ROLLOUT_NOTE,
            **dict.fromkeys(on_tag - {ARTIFACTS_JOB}, NATIVE_NOTE), **dict.fromkeys(planned, PLANNED_NATIVE_NOTE)}
    # si#997: the product runner's interpreter, for a job that checks out the launcher it builds the venv for.
    said = note.get(job.key, "") or (HOST_JOB_NOTE.format(kind=kind, words=job.key) if cell is not None else "")
    if job.matrix is not None:
        extras.update(strategy=cipipeline._matrix(job.matrix, product), defaults=cipipeline.CELL_DEFAULTS)
        return workflowgen.Job(
            name=job.key, runs_on=cipipeline.CELL_MACHINE, steps=tuple(steps), runner=runner, extras=extras,
            entry=cipipeline.CELL_ENTRY, windows_cells=cipipeline.windows_among(job.matrix),
            cells=job.matrix.platform if job.matrix.rows_from else ())
    return workflowgen.on_host(workflowgen.Job(
        name=job.key, runs_on=labels[0] if len(labels) == 1 else labels, steps=tuple(steps),
        python="" if job.no_checkout else job.runner.python, runner=runner, note=said, checkout=not job.no_checkout,
        extras=extras, reap=not job.starts_no_container, checkout_ref=job.checkout_ref,
        # A job without a checkout has no launcher of its own, so none of the steps that start it (the disk pair, the
        # docker probe) is added: on a machine that keeps its workspace they would start what the last job left there.
        prepared=job.no_checkout and job.starts_no_container,
        takes_cells=job.takes_cells, part=(len(on_tag) > 1 and job.key in on_tag)
        or (bool(planned) and job.key in (workflowgen.RELEASE_JOB, *planned))), product)


def _only_where(made: workflowgen.Step, step: workflowschema.Step) -> workflowgen.Step:
    """`made`, a written step, under the condition and the time limit `step` carries (si#1476); as it is where it carries none."""
    body = dict(made.verbatim or {})
    if step.condition:
        inner = str(body.get("if", "")).removeprefix("${{").removesuffix("}}").strip()
        only = step.condition.removeprefix("${{").removesuffix("}}").strip()
        body["if"] = f"${{{{ {only} && ({inner}) }}}}" if inner else step.condition
    if step.timeout_minutes is not None:
        body["timeout-minutes"] = step.timeout_minutes
    return made._replace(verbatim=body)


def _advisory_name(job: str, artifact: str) -> str:
    """si#1261 review: the name a record crosses under, keyed by its host job as well: one leaf placed in two host
    aggregates writes one artifact in two jobs, and under the artifact's name alone the second upload would replace
    the first (`overwrite`), so the comparison would read one record twice and report no difference."""
    return f"{ADVISORY_PREFIX}{job}-{artifact}"


def _across_cells_steps(job: workflowschema.Job, *, cached: bool = False) -> list[workflowgen.Step]:
    """si#1261: the comparison job's steps, read off the host jobs it needs: each record downloaded where its host job
    handed one on (`continue-on-error`: a cancelled job handed on nothing, and the script says so), then
    `hostnative.ACROSS_CELLS_SCRIPT` over them, grouped by the `target:` each upload carries, with each host job's
    result beside its record. Every value reaches the script through `env:`, never through `run:` (si#488)."""
    steps: list[workflowgen.Step] = []
    groups: dict[str, list[dict[str, str]]] = {}
    for host in job.needs:
        for step in host.step:
            if step.kernel_step != ADVISORY_UPLOAD:
                continue
            where = f"{ADVISORY_DIR}/{host.key}/{step.artifact}"
            path = PurePosixPath(next(p.param_value for p in step.params if p.param_name == RECORD_PARAM))
            if cached:
                # si#1389: through the Actions cache the record keeps its path, below the directory it is taken into.
                steps += workflowgen._steps_of(cachehandoff.receive(
                    _advisory_name(host.key, step.artifact), str(path), job=host.key,
                    unpack=workflowgen.UNPACK_SCRIPT, into=where, tolerant=True))
                where = str(PurePosixPath(where) / path.parent)
            else:
                steps.append(workflowgen.Step(verbatim={
                    "name": f"Fetch what {step.command_words} recorded, if {host.key} handed it on",
                    "continue-on-error": True, "uses": workflowgen.DOWNLOAD_ACTION,
                    "with": {"name": _advisory_name(host.key, step.artifact), "path": where}}))
            target = next(p.param_value for p in step.params if p.param_name == TARGET_PARAM)
            record = path.name
            groups.setdefault(target, []).append({"cell": host.key, "words": step.command_words,
                                                  "result": f"${{{{ needs.{host.key}.result }}}}", "dir": where,
                                                  "record": record})
    document = {"groups": [{"target": target, "cells": cells} for target, cells in groups.items()]}
    steps.append(workflowgen.Step(verbatim={
        "name": "Name the test cases that fail on some cells only (advisory)", "shell": "python",
        "env": {"COMPARE": json.dumps(document)}, "run": hostnative.ACROSS_CELLS_SCRIPT}))
    return steps


def _dispatch_step(workflow: str) -> workflowgen.Step:
    """si#786: one rollout dispatched on the tag, si#365's mechanism - `gh workflow run` with the run's GITHUB_TOKEN,
    red with the way out when the dispatch fails, because the release is then out and nothing deploys it. The
    version reaches the shell through `env:` only (si#488)."""
    quoted = shlex.quote(workflow)
    script = (f'if ! gh workflow run {quoted} --repo "$GITHUB_REPOSITORY" --ref "$RELEASE_VERSION"; then\n'
              f'  echo "::error::$RELEASE_VERSION is released, but dispatching {workflow} on it failed, so nothing '
              f'rolls it out. Run: gh workflow run {workflow} --ref $RELEASE_VERSION"\n'
              f"  exit 1\n"
              f"fi\n"
              f'echo "- **rollout**: {workflow} dispatched on \\`$RELEASE_VERSION\\`." >> "$GITHUB_STEP_SUMMARY"\n')
    return workflowgen.Step(verbatim={"name": f"Start the rollout {workflow} on the tag",
                                      "env": {"GH_TOKEN": _SECRET.format(name=_GITHUB_TOKEN)}, "run": script})


def _refresh_step() -> workflowgen.Step:
    """si#1223: pages.yml started on the default branch, as `_dispatch_step` starts a rollout on the tag: red with the way
    out when the dispatch fails, because the artifact is then published and the site does not serve it."""
    script = (f'if ! gh workflow run {PAGES_KEY}.yml --repo "$GITHUB_REPOSITORY" --ref "${DEFAULT_BRANCH_ENV}"; then\n'
              f'  echo "::error::the release has published what the website includes, but starting {PAGES_KEY}.yml '
              f'failed, so the website does not serve it yet. Run: gh workflow run {PAGES_KEY}.yml --ref '
              f'${DEFAULT_BRANCH_ENV}"\n'
              f"  exit 1\n"
              f"fi\n"
              f'echo "- **website**: {PAGES_KEY}.yml started on \\`${DEFAULT_BRANCH_ENV}\\`, to include what its '
              f'tags name now." >> "$GITHUB_STEP_SUMMARY"\n')
    return workflowgen.Step(verbatim={"name": f"Start {PAGES_KEY}.yml on the default branch", "env": {
        "GH_TOKEN": _SECRET.format(name=_GITHUB_TOKEN),
        DEFAULT_BRANCH_ENV: "${{ github.event.repository.default_branch }}"}, "run": script})


def _unmoved_of(step: workflowschema.Step) -> str:
    return next(p.param_value for p in step.params if p.param_name == UNMOVED_PARAM)


def _not_refreshed_step(unmoved: str, *, docs: bool = False, condition: str = "") -> workflowgen.Step:
    """si#1223: the run's word on the includes this release publishes under other tags than the one the site fetches,
    in `REFRESH_JOB` or, with `pages: release`, in the `docs` job. What they are reaches the shell through `env:`
    (si#488)."""
    follows = ("The site is built with what that tag names already" if docs else
               f"{PAGES_KEY}.yml is not started for it, and the site keeps what that tag names")
    said = ("this release publishes what the website includes, but not under the tag the website fetches: $UNMOVED. "
            f"{follows}. To move the tag with every release, name it in the publishing command: "
            "with: { also: [<tag>] }")
    return workflowgen.Step(verbatim={"name": "Say which include this release leaves unchanged",
                                      **({"if": condition} if condition else {}),
                                      "env": {"UNMOVED": unmoved},
                                      "run": f'said="{said}"\necho "::warning::$said"\n'
                                             'echo "- **website**: $said" >> "$GITHUB_STEP_SUMMARY"\n'})


def _docs_note(job: workflowschema.Job, data: Mapping[str, object]) -> str:
    """The docs job's note: the command its one command step runs (`website: by:`) and what it waits for."""
    command = next(step for step in job.step if step.task is not None)
    including = [need.key for need in job.needs[1:] if any(_command_of_step(step) == INCLUDE_PUBLISHER for step in need.step)
                 ] + list(job.needs_declared)
    kinds = artifactsection.declared(data)
    others = [need for need in job.needs[1:] if need.key not in including]
    writing = [need for need in others if any(
        isinstance(step.task, Task) and _writes_published(step.task, kinds) for step in need.step)]
    jobs = ", ".join(f"`{need.key}`" for need in writing)
    made_from = " and ".join(f"`{need.key}`" for need in others if need not in writing)
    # si#995: pages.yml's docs job needs nothing; release.yml's needs `release` at least.
    waits = DOCS_PUSH if not job.needs else DOCS_PUBLISHED.format(jobs=jobs) if jobs else (
        "It waits for `release`." if including or made_from else DOCS_ALONE)
    if made_from:
        waits += " " + DOCS_MADE_FROM.format(jobs=made_from)
    if including:
        unmoved = [_unmoved_of(step) for step in job.step if step.kernel_step == REFRESH_NOTHING]
        waits += " " + DOCS_INCLUDED.format(
            jobs=" and ".join(f"`{name}`" for name in including),
            so=DOCS_INCLUDED_UNMOVED.format(unmoved=unmoved[0]) if unmoved else DOCS_INCLUDED_MOVED)
    if command.env:
        waits += " " + DOCS_INCLUDE
    return "\n".join(textwrap.wrap(DOCS_NOTE.format(by=command.command_words, waits=waits).replace("\n", " "), 104,
                                   break_on_hyphens=False))


def _pass_secrets_check(needed: Mapping[str, Sequence[str]], later: Sequence[str] = (), *, rebuilt: Sequence[str] = (),
                        waits: Mapping[str, Set[str]] | None = None,
                        skips: Mapping[str, tuple[str, str, str]] | None = None) -> workflowgen.Step:
    """si#836: the release job's step that is red when a secret an `env: pass:` leaf is handed is not set,
    naming each missing one. si#574's shape: true/false, never the value. `later` are the command words of the
    promotion jobs' steps (si#916), whose secrets are checked here too, and `rebuilt` those of the
    jobs that build on the tag (si#1321); the note says so where one passes any.

    si#1122: `skips` are the promotion jobs skipped while a variable is unset (`gates`), and `waits` the
    variables each secret waits for ("" for a step that always runs). A secret only skipped jobs need is checked
    while one of their variables is set; for each that is not, the step says the job is skipped, as a notice and
    in the run's summary, and writes the verdict to its outputs for the job's `if:`. Without `skips` the step is
    what it was."""
    skips = skips or {}
    waits = waits or {}
    names = list(needed)
    leaves = list(dict.fromkeys(words for words_of in needed.values() for words in words_of))
    variables = list(dict.fromkeys(gate[0] for gate in skips.values()))

    def check(name: str) -> str:
        line = f'[ "$SET_{name}" = true ] || missing="$missing {name}"'
        wanted = waits.get(name, {""})
        if "" in wanted or not wanted:
            return line + (f'; checked="$checked {name}"' if skips else "")
        tests = " || ".join('[ "$HAS_' + variable + '" = true ]' for variable in sorted(wanted))
        return f'if {tests}; then {line}; checked="$checked {name}"; fi'

    skipped: list[str] = []
    for variable in variables:
        # every secret that only jobs gated on this variable pass goes unchecked while it is unset
        unchecked = ", ".join(name for name in names if waits.get(name) == {variable}) or "none"
        for job, (_, words, _token) in ((k, g) for k, g in skips.items() if g[0] == variable):
            said = {"variable": variable, "words": words, "job": job, "token": unchecked}
            skipped += [f'if [ "$HAS_{variable}" != true ]; then',
                        f'  echo "::notice::{REGISTRY_SKIPPED.format(**said)}"',
                        f'  echo "{REGISTRY_SKIPPED_SUMMARY.format(**said)}" >> "$GITHUB_STEP_SUMMARY"',
                        "fi"]
        skipped.append(f'echo "{variable}=$HAS_{variable}" >> "$GITHUB_OUTPUT"')
    script = [*skipped,
              'missing=""', *(['checked=""'] if skips else []),
              *(check(name) for name in names),
              'if [ -n "$missing" ]; then',
              f'  echo "::error::not set in this repository\'s Actions secrets:$missing - the release job hands '
              f'each to the step whose command passes it in env: pass: ({", ".join(leaves)}), si#836; store '
              f'them under Settings, Secrets and variables, Actions before releasing"',
              "  exit 1",
              "fi",
              # si#1122: a secret a skipped job alone needs was not checked, so it is not reported set
              'echo "set:$checked"' if skips else f'echo "set: {" ".join(names)}"']
    needs = "; ".join(f"'{words}' passes {', '.join(n for n in names if words in needed[n])}" for words in leaves)
    env = {f"SET_{name}": f"${{{{ secrets.{name} != '' }}}}" for name in names}
    env.update({f"HAS_{variable}": f"${{{{ vars.{variable} != '' || secrets.{variable} != '' }}}}"
                for variable in variables})
    gated = "".join("\n" + "\n".join(textwrap.wrap(REGISTRY_GATE_NOTE.format(
        words=f"'{words}'", variable=variable, job=job,
        token=", ".join(name for name in names if waits.get(name) == {variable}) or "none"),
        104, break_on_hyphens=False))
        for job, (variable, words, _token) in skips.items())
    return workflowgen.Step(verbatim={**({"id": PASS_SECRETS_CHECK} if skips else {}),
                                      "name": PASS_SECRETS_CHECK_NAME, "env": env,
                                      "run": "\n".join(script) + "\n"},
                            note=PASS_SECRETS_NOTE.format(needs=needs) + _promoted_secrets_note(
                                [words for words in leaves if words in later]) + _promoted_secrets_note(
                                [words for words in leaves if words in rebuilt], REBUILT_SECRETS_NOTE) + gated)


def _promoted_secrets_note(promoted: Sequence[str], note: str = PROMOTED_SECRETS_NOTE) -> str:
    """si#916: the sentence the secrets check's note adds for the promotion commands among what it checks, or another
    `note` for commands of another job (si#1321)."""
    if not promoted:
        return ""
    return "\n" + "\n".join(textwrap.wrap(note.format(
        words=", ".join(f"'{words}'" for words in promoted)), 104, break_on_hyphens=False))
