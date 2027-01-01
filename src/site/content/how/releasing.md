---
title: "Cutting a release"
weight: 7
aliases:
  - "/using/releasing/"
---

A release is one command:

```text
$ ./myctl.sh release tag v1.4.0
```

That is the whole act. There is no version to edit first, no file to remember, and no second command to
push what the first one made. What follows is why each of those absences is deliberate, and what the
command refuses to do for you.

## The tag *is* the version

`pyproject.toml` declares its version `dynamic` and setuptools-scm derives it from the git tag. So
typing `v1.4.0` is not *recording* a decision made somewhere else - it **is** the decision. There is
nowhere else. Between releases the package calls itself something like
`1.4.0.post1.dev4+g1234abc`: the release it descends from, plus how far past it you are.

{{< callout type="warning" >}}
`release tag` takes the tag **exactly as it will exist** - `v1.4.0`, not `1.4.0`. The kernel does not
add the `v`. Which tags publish is your product's statement, made in your release workflow's trigger and
your setuptools-scm settings, and a kernel that decorated `1.4.0` into `v1.4.0` would be guessing at a
convention it cannot read. The only shape check is `git check-ref-format` - git's own rule.

**The price of that, stated plainly:** type `release tag 0.1.14` and the command will cut the tag, push
it, verify origin has it, and report success - because all four of those things really happened. What
will *not* happen is a release, because `tags: ["v*"]` never sees a tag called `0.1.14`. Nothing fails.
Nothing warns. You get a green command and no package.

This is the one trap in the whole flow, and it is the reason the success line says only that the tag is
on origin and explicitly *not* what any workflow will do with it: the command cannot read your triggers,
so it does not pretend to. If a release does not appear, **check the tag's spelling against your
workflow's trigger first.**
{{< /callout >}}

This is worth more than the saved keystrokes. A number kept by hand can be chosen twice: two people
working at once each pick the next one, and neither finds out until one of them is in review. That
happened three times in one day here, and cost two renumberings - and looking first would not have
helped, because the number the other person had reserved was in a branch nobody else could see.

A tag cannot be chosen twice. It is one name on one remote, so whoever pushes first has it and the
second push is refused on the spot, by git, in the terminal where the mistake is being made.

## `git push origin <tag>`, never `git push --tags`

The command pushes **the one tag it just cut**, by name.

`--tags` pushes *every* local tag. Not the release you are cutting: all of them, including the one
somebody made last month to try something out and never deleted. Measured in a scratch repository with
two stray tags beside a real one, `git push --dry-run --tags` offers all three to the remote.

In this repository the difference is currently invisible - 14 local tags, none of them missing from
origin, so `--tags` would push nothing extra today. That is a fact about today's tag list, not about the
flag. The command names one tag because naming one tag is the property you want; being harmless right
now is not.

## The guard: is this commit one `main` carries?

Before anything is cut, `release tag` asks one question:

> Is `HEAD` an ancestor of `origin/<default branch>`?

If not, it refuses - loudly, naming the commit, the branch you are on, and what `main` actually carries:

```text
ERR v1.4.0 was NOT cut: origin/main does not carry this commit.
ERR     the commit      1b3d99e (a feature nobody merged yet)
ERR     on branch       feature
ERR     origin/main     228f9e7 (the first commit)
ERR a release is built from the TAG, so the workflow would check this commit out and publish it
ERR under a release number - a branch on PyPI, and a website describing it.
ERR the way out is to merge it first and tag what main then carries:
ERR     git switch main && git pull && ./myctl.sh release tag v1.4.0
```

The gap it closes is a real one. setuptools-scm guarantees that a version names **one commit**; it does
not guarantee that the commit is one `main` carries. Without this check, a tag on a feature branch
publishes to PyPI without complaint - the release workflow checks out whatever the tag points at.

{{< callout type="warning" >}}
A squash merge **rewrites** the commit. After your branch is squash-merged, its tip is still not an
ancestor of `main` and will still be refused - correctly, because that commit is not what was merged.
Tag `main`'s head instead.
{{< /callout >}}

### What the guard does *not* check

Three things, each on purpose.

**It does not ask the remote whether the tag is free.** (The dispatch flow's `release:check` asks origin
about the tag, below, but only to tell an unfinished release from a taken number; it claims nothing.) That is
the remote's answer to give. A tag is
unique on the remote, whoever pushes first owns the number, and the loser finds out from `git push`
rather than from a reviewer. Asking beforehand would move that decision into the command, where it
would be raced anyway - the answer can go stale between the asking and the pushing - and where losing
would look like the tool's opinion rather than a fact about the world. **The push is the claim.**

**It does not check that the tests pass.** Run them first; the workflow will run them again, but a tag
whose tests fail is a tag you now have to delete from a public remote.

**It does not check the version number itself.** Nothing compares `v1.4.0` against anything, because
there is nothing to compare it against - that is the point of the section above. A *mistyped* number
(`v1.41.0` for `v1.4.0`) is caught by nobody: PyPI refuses a number reused, never one skipped. That is a
deliberate trade, not an oversight. It buys the property that a number cannot be claimed twice by two
people at once, and a typo is one person's slip, visible in the command they are typing, while a
collision is two people behaving correctly and producing a wrong result.

### And there is no flag to switch it off

If you genuinely need to tag something `main` does not carry, the two git commands still work and always
will:

```text
$ git tag v1.4.0 && git push origin v1.4.0
```

That is the escape hatch, and it is a better one than an option would be. A person typing raw git has
decided something. A `--force` flag gets set once, in a script, and is never looked at again.

**In a repository whose release starts from the button, there is no such hatch.** simplon's own
`release.yml` is derived from its release aggregate `release all` (si#491, si#862) and starts from `workflow_dispatch` and
nothing else, so a hand-pushed tag releases nothing, and the cut is `release tag` itself, inside the
run. The guard is then a refusal rather than a choice: a fix merges to `main` first, and for a patch is
picked onto the line's branch ([below](#the-commit-a-release-is-cut-from)). Until si#491 that same
workflow triggered on any `v*` tag and only *reported* an off-`main` one in its log; the report went
with the trigger, because nothing is left for it to report.

## If the push is refused

The interesting failure is the one where the tag was cut and the push did not land - somebody claimed
the number first, or the network dropped. The tag is then sitting in your repository, **cut but not
published**: not "nothing happened", and not "released".

The command says so, in those terms:

```text
ERR origin refused v1.4.0: it already carries that tag. Someone claimed the number first - a tag is
ERR unique on the remote, and being told by `git push` instead of by a reviewer is the point rather
ERR than a fault.
ERR THE TAG IS STILL HERE: v1.4.0 -> 036f361, cut by this run. Nothing was published.
ERR   that number is gone. Drop it and take the next one:
ERR       git tag -d v1.4.0 && ./myctl.sh release tag <the next one>
```

Run the command again on that same tag and it **resumes** - it pushes the tag that is already there,
rather than reading "tag already exists" as proof that the release went out:

```text
!   v1.4.0 is already cut here at 036f361. This run does not read that as a release that already
!   happened: it pushes the tag and then asks origin. If an earlier push did not land, this is that
!   push; if it did, origin simply reports it up to date.
```

It says it that way because the same state is reached by two roads. Re-running the command after a
release that went out perfectly well lands here too, and telling *that* caller their push had failed
would be inventing a failure. What is true on both roads is that the tag being here proves nothing; the
push and the read-back settle it.

### When the tag is already here because you *pulled* it

There is a second way a tag ends up in your repository on the wrong commit, and it is the ordinary one:
`git pull` fetches tags. Pull before cutting a release - which the refusal above tells you to do - and a
number somebody else claimed lands in your checkout as a local tag, looking exactly like a leftover of
your own.

The command tells the two apart by asking origin, and the two need opposite fixes:

```text
ERR v1.4.0 already exists here and names a different commit, so nothing was cut or pushed:
ERR     v1.4.0 is at   7bbcca6 (their work)
ERR     HEAD is at     2dd184c (mine)
ERR origin carries v1.4.0 at that same commit, so this is NOT a tag of yours left behind - it is
ERR the number, already claimed by someone else, fetched into this checkout by an ordinary git pull.
ERR   the number is gone; take the next one:
ERR       ./myctl.sh release tag <the next one>
ERR   (`git tag -d v1.4.0` would only delete your copy of their tag. The next fetch brings it back,
ERR   and origin still has it either way.)
```

If origin has *no* such tag, the same situation is your own leftover instead, and the advice is the
opposite one: decide which of your two commits is the release.

{{< callout type="info" >}}
Asking origin here is not the pre-flight check the command otherwise refuses to make. That one would
decide whether a *free* number may be claimed, replacing the push as the claim. Nothing is claimable in
this situation either way - the tag in your repository names the wrong commit, so there is nothing to
push that would mean what you meant. The refusal is already settled; origin is asked only to say which
of the two situations produced it.
{{< /callout >}}

### The outcomes

| What it found | What it does |
| --- | --- |
| `main` does not carry `HEAD` | Refuses. Nothing is cut. |
| The tag is here on another commit, **and origin has it there** | Refuses: the number is taken. Take the next one. |
| The tag is here on another commit, **and origin has no such tag** | Refuses: it is your own leftover. Decide which commit is the release. |
| The tag is here on another commit, **and origin cannot be asked** | Refuses, and says it cannot tell the two apart. |
| The tag is already here, on **this** commit | Pushes it and asks origin - whether an earlier push landed or not. |
| No such tag here | Cuts it, pushes it, then reads it back off the remote. |

That last step is not ceremony. `git push` exiting 0 is not proof that origin has the tag, so the
command asks the remote - `ls-remote`, which keeps no local cache - before it reports success.

## The tag is what publishes. A push to `main` is not.

This is the one that costs people an afternoon, so it gets its own heading.

In a product whose release workflow triggers on a tag, the PyPI release, the documentation website
**and** the container image all hang off the `v*` tag:

```yaml
on:
  push:
    tags: ["v*"]
```

In this repository they hang off the release run instead - the button, which cuts the tag itself - and
the consequence below is the same.

Merging to `main` runs the CI workflow. It does **not** publish the package, and it does **not**
republish this website. If you edit a page, merge it, and then refresh the site expecting to see the
change, you will not see it - and nothing will have failed anywhere to tell you why. The site is
rebuilt when a release is cut, by design: it describes the version it was cut from, so between releases
it ages rather than describing something nobody can install yet.

So: documentation changes go out with the next release, and if a documentation fix is urgent, the way
to ship it is to cut a release. The kernel derives no workflow that publishes a commit of `main` between
releases: there is no publish.yml (si#1180), and its manifest form, `ci: { publish: }`, is refused at load.

**The Homebrew formula follows PyPI, and only after it.** `brew install marcozwyssig/public/simplon` installs
the kernel on macOS and Linux from the tap `marcozwyssig/homebrew-public`. Every release job is derived
(si#916): the `pypi` job runs `./simplon.sh release pypi`, which checks that each file in `dist/` was built
as the tag's version and is the one `test wheel` installed and ran, then uploads it to PyPI by Trusted
Publishing (`skip-existing: true`) and hands on the `published` record. The `homebrew-tap` job waits for
`pypi`, runs `./simplon.sh build homebrew-formula` and `./simplon.sh test homebrew-formula` (the formula
consumes the `published` record, which is what places it after the upload), then
`./simplon.sh release homebrew-tap`. The formula is generated, and its URL and sha256 are PyPI's, so the tap
has to come after the upload: a formula must never name a URL that is not live. The flags differ by kind of
run, and the kernel binds them per branch. A real run builds with `--source pypi` and tests with
`--online true`. A dry run builds with `--source local` and tests with `--online false`, and skips
`release homebrew-tap`.

**A failed tap holds back nothing but itself** (si#638). The tap is a job of its own, and neither `docs`
nor `push-image` waits for it: they wait for `pypi`, the job that writes the `published` record. Until
v0.43.0 the commit ran inside the PyPI job, so a missing App secret (si#574) turned it red after the PyPI
upload and skipped the site and the image with it. A red `homebrew-tap` job is finished like any other
failed publish: fix the cause and rerun that job. `docs` waits for `push-image` too (si#1458), because the installer on the site
names that image: a red push leaves the old site up, and its rerun brings the new one. The hand-off of `homebrew-tap` from `artifacts` and `pypi` is kept for the upload step's
`retention-days` in `release.yml`, 7 days (si#944, si#1382); a rerun after that finds nothing to download, and the way out is the one by hand below. (A product with
[`handoffs: cache`](../manifest/#handoffs---files-between-jobs-through-the-actions-cache) hands on through the Actions cache instead, where a file
nobody read for 7 days is removed.)

**The site is built in one job and deployed in another** (si#851). `docs` runs `./simplon.sh build docs`
and uploads the result into the run as the `github-pages` artifact, as its last step; `pages` waits for
`docs` and runs `actions/deploy-pages`. Until v0.49.0 both ran in `docs`, and twice in a row (v0.48.0 and
v0.49.0) the deploy listed the run's artifacts one second after the upload and did not see it yet.
"Re-run failed jobs" then re-ran the upload as well, and the deploy refused the two `github-pages` artifacts
that left behind. Now a red `pages` job is rerun alone: GitHub reruns the failed jobs and the jobs that need
them, not a job they need that succeeded, so the rerun deploys the one artifact the run already holds. Only
`pages` carries `pages: write`, `id-token: write` and the `github-pages` environment; `docs` reads the
checkout and the artifacts its commands take, and nothing more.

**simplon's one-line installer goes out with its site** (si#1458). `build docs` writes `install.sh` and `install.ps1` from what the
`artifacts` job built: the wheel `pypi` uploads, and the digest of the image `release image` pushes as it is. So the version, the checksum and the
digest in them are the released ones. They and the
pages are one upload, after PyPI has the wheel; a release that is not the newest moves neither.

Before `build docs` writes them, it asks PyPI for the wheel's checksum and ghcr.io for the digest of the tag, and another
one stops the site: a second whole run of a release builds other files, and PyPI keeps the first wheel, as ghcr.io keeps
[the first image](../manifest/#a-versions-tag-stays). So a release that broke off is finished with "Re-run failed jobs".

A dry run therefore carries the placeholder URL `https://pypi.invalid/dry-run/<wheel>` in the formula, and
the test is `brew audit --strict` and `brew style` only. Nothing goes to PyPI or the tap. The build (for the
install closure) and the test both run in a pinned brew image; on a fresh runner the build is the step that
pulls it, and that pull dominates the cost: measured once in the si#449 round of 2026-10-18 at about 4.5
minutes per release.

The tap is a different repository, so the workflow's own token cannot write to it. `release homebrew-tap`
declares `token: app`, and the workflow derives a step before it that mints a GitHub App token for
`marcozwyssig/homebrew-public` and nothing else. The App is created once by the maintainer: contents
read/write on `marcozwyssig/homebrew-public` only, installed on that repository. Its Client ID and private key
are stored as the repository secrets `HOMEBREW_PUBLIC_CLIENT_ID` and `HOMEBREW_PUBLIC_APP_KEY` in `simplon`; the
`HOMEBREW_PUBLIC` prefix comes from the repository name. A dry run skips the mint step, but not the check
the derived `release` job runs before the cut (si#574): it is red when either secret is not set, so a dry
run that is green has both, and the real run cannot stop at the tap after PyPI for want of them.

**Rerun the failed job, never a second tag, also when the formula step failed.** That holds as long as the
rerun builds with the same toolchain: `build wheel` sets `SOURCE_DATE_EPOCH` from HEAD's commit time, so
the same toolchain rebuilds identical bytes. `skip-existing` lets the upload pass what the first attempt
already made, and `build homebrew-formula --source pypi` refuses if PyPI serves different bytes than the
local wheel. The tap is only ever written from a formula whose digest matches what PyPI serves.

The toolchain is not pinned: `pyproject.toml`'s build requirements are lower bounds at most, and the
wheel's `WHEEL` file names the setuptools version that built it. A setuptools release between the attempt and the
rerun gives other bytes, and the rerun's refusal is then permanent (and safe: nothing reaches the tap).
The way out is by hand, from a checkout at the tag, rendering from PyPI's own wheel instead of a rebuild.
`dist/` must hold that one wheel and no other, and the token is a GitHub App token for the tap,
exported as `GH_APP_TOKEN`:

```text
$ rm -rf dist
$ pip download simplon==X.Y.Z --no-deps --only-binary :all: -d dist
$ ./simplon.sh build homebrew-formula --source pypi
$ ./simplon.sh test homebrew-formula --online true
$ export GH_APP_TOKEN=...                     # an App token for marcozwyssig/homebrew-public
$ ./simplon.sh release homebrew-tap
```

**The container image follows the tag too, and its pin follows in a pull request.** After the wheel is
on PyPI, the `push-image` job pushes `ghcr.io/marcozwyssig/simplon:vX.Y.Z` with the run's own token, reads
its digest back and records it (a `pushed` record). ghcr.io sometimes answers `not found` for a manifest it was
just sent; the push then copies again, up to a bound for each manifest, and logs every attempt. A refused push
is red at once. Then the `pin-pr` job runs `./simplon.sh release pin-pr`
on that record: it runs `src/shell/image/repin.sh` on a branch off `main`, and when the tree changed it pushes
the branch, dispatches CI on it and opens a pull request that moves `deploy/image/image.pin` to that image, and with
it the image in which a product's Python tests run (`simplon` in `adapters/pins.py`), which goes out with the next release
(a tree that already pins it is green and opens nothing). Merge it: until you do, a machine with no python3
still runs the previous image. The tagged commit cannot pin its own image, because the image does not exist
yet when the tag is cut.

## A **minor** has a second question

Everything above is the same for `v1.4.1` and for `v1.5.0`. One thing is not.

A module that moves out of a published package leaves a **tombstone** at the old path — it still
imports, and it says on use where the thing went. That is a promise with a date in it: *removed at the
next minor*. The date is the only part nothing checks, and a transition period that nobody is reminded
of does not end by decision. It ends by being forgotten — one release at a time, each of which looks
like the cheap choice on its own.

So before you type a version whose **minor** changes, read `simplon.cli.surface`:

* `MOVED` — the old paths that are still standing, and where each one now lives.
* `MOVED_CONSUMERS` — who still imports them, measured down to the repository, file and line, so the
  cost of ending the period is a number rather than a worry.
* `MOVED_DUE_AFTER` — the release they were promised to survive.

The kernel's own test suite goes red once a version past that pair is built, and `release check` refuses a
commit without a green `ci.yml` run (si#789) - so a minor that still carries tombstones costs a red run
before the tag, and neither a tag number nor a publication. That is the backstop, not the plan: it fires at the last possible moment,
because the version cannot know what you are about to type. This heading is the first one.

{{< callout type="info" >}}
Re-measure `MOVED_CONSUMERS` before you delete anything. "Nobody uses it any more" is a claim about
other people's repositories, and the point of removing a tombstone is that the next import fails loudly
— which is the wrong way to find out you were wrong. And delete the *promise* with the module: the
migration table on [What you may import](../../with-what/surface/) describes something that no longer
exists the moment the files go.
{{< /callout >}}

## The notes are part of the release, and something checks

A release nobody wrote up is a release that happened silently, and nothing in a repository notices by
itself: the tag is there, the wheel is there, and the page simply does not mention it. `test:release-notes`
is the gate that notices. Declare where the notes live and from when they count, in a
[`releases:` section](../manifest/#releases---where-the-notes-live-and-from-when-they-are-complete),
place the command under `test`, and run it in CI beside the suite.

It reads nothing of your prose. What it holds you to is that each release at or above your floor has a
section, that the page promises no version nobody can install, and that from your completeness floor on
each section names the number of every ticket merged into its range. A squash-merged pull request counts too:
name it by the `(#N)` at the end of its subject, or by the tickets its title carries
([what counts as a change](../manifest/#releases---where-the-notes-live-and-from-when-they-are-complete)).

What stands before the `#` says whose ticket it is, in a commit and in the notes alike (si#1352):

- `#42`, a two-letter house prefix (`si#42`, `ac#42`), and your product's or repository's own name
  (`myctl#42`, `acme/myctl#42`) are your ticket 42.
- Any other name, `othertool#42` or `acme/othertool#42`, is another repository's. It is not asked for, it
  does not satisfy the demand for your own 42, and a merge that names nothing else counts as naming no ticket.

Two letters is a rule by length, because no product declares its prefix. If yours is longer, write `#42` or your
product's name. The repository's name is read off the `origin` URL; every run prints the names it counts as own,
and warns when there is no origin to read.

**Write the notes before the tag.** That is not a preference, it is the mechanism: the tag points at a
tree, so the tree has to already carry them. The section for the release you are preparing is measured
against `<last tag>..HEAD`, which is exactly what the tag will point at, so it is checkable before there
is anything to check it against.

{{< callout type="warning" >}}
**Two things about the range surprise people once each, and both are the gate working.**

*A pull request is measured as merged, not as its tip.* The `pull_request` event checks out
`refs/pull/N/merge` - your branch merged with the base - so when the base gains a merge your branch does
not have, the range gains it too and your section is asked about it. Rebase or merge the base in, and
write the number. Every run prints what `HEAD` resolved to, so the two states are told apart on the spot.

*The default branch goes red the moment a pull request merges* if that pull request's own ticket is not
in the prepared section. The merge is in range from the second it lands, which is correct - the release
being prepared really does now carry it.

**You never have to name your own pull request number.** GitHub's `Merge pull request #N from <branch>`
is a statement about the *act of merging*, not about the work, so the gate reads the commits that merge brought
in instead. The number your notes have to carry is the ticket number in your own commit subjects - one
you had before the branch existed. Without that rule a release-notes pull request would demand a note
about itself, and the follow-up would bring its own number too: the regress has no floor.
{{< /callout >}}

## The whole sequence

```text
$ ./myctl.sh test all                  # the workflow runs these again; find out here instead
$ ./myctl.sh test typecheck-python
$ ./myctl.sh test release-notes        # the section for v1.4.0, against what v1.4.0 will carry
$ ./myctl.sh build wheel               # optional, but it fails faster than the workflow does
$ ./myctl.sh release tag v1.4.0        # the release
```

In a product that ships a Homebrew formula, the commands `build:homebrew-formula`, `test:homebrew-formula`
and `release:homebrew-tap` follow the tag, in that order and after the PyPI upload. The release workflow
derives them (si#916): `release:homebrew-tap` gets a job of its own, the formula's build and test run in
it because they consume that job's input, and they come after the upload because the formula consumes the
`published` record of `release:pypi`. They run in the release workflow, not from a checkout: the last one
needs the App token.

A product that ships a native binary through Homebrew (si#1268, si#1300) uses `build:homebrew-binary-formula` and
`test:homebrew-binary-formula` instead, with the same `release:homebrew-tap`. The manifest names the
`binary` entry and the tap. The rest is derived: the command is the binary's file name and the formula's
test runs it with `--version`. `desc`, `homepage` and `license` come from the product's GitHub repository.
If brew's desc rules would refuse the repository description (`homebrewbinary.desc_problems` mirrors every one of
brew 7.0.9's: longer than 80 characters, a leading article, a lower case start, the formula's own name first,
"command line" without the hyphen, a closing full stop, a symbol or emoji, leading or trailing spaces), the desc
reads `Command-line tool for <product>` and a warning says why. The fallback does not start with the product's
name, because brew refuses that too. The formula's url is the
API URL of the asset `release:github-attach` put on the draft (`api_url` in its `release-assets` record),
and its sha256 is that asset's, which must be the local binary's. The asset is downloaded through a
strategy the kernel commits into the tap as `lib/github_private_release_asset_download_strategy.rb`, so the
release asset may be private: whoever installs it sets `HOMEBREW_GITHUB_API_TOKEN`. The test runs in two
places, because the binary's machine runs before the release job and the asset exists only after the attach:

- `where: host`, on the binary's own machine (the macOS host job): a twin of the formula, the same text with
  a `file://` url to the binary, installed with `brew install` and checked with `brew test` in a throwaway
  tap. **The download strategy never runs on macOS**: the twin has none. A twin an interrupted run left is
  uninstalled first, because `brew install` would answer "already installed" and test the old binary.
  Afterwards the twin, its tap-trust entry and the developer mode are put back as they were: `brew test` is
  a developer command and turns developer mode on for good (measured). A formula of the same name from
  another tap, installed on that machine, is refused as "cannot test on this machine", never a red verdict.
- `where: image`, in the release job after the build, in two halves (si#1316). On the host the kernel downloads
  the draft's asset with the run's `GITHUB_TOKEN` and compares its sha256; a download that fails is no verdict.
  In the pinned brew image run `brew audit --strict`, `brew style` (the formula and the strategy) and `brew
  fetch`. **The container never gets the run's token.** The fetch goes through the strategy to a small server in
  the same container that answers as GitHub does and serves the binary, so a strategy that asks wrongly is
  red. If GitHub changes its answers, the download on the host or an install shows it, not that server. This record names the formula's digest and is the evidence
  `release:homebrew-tap` binds. `brew audit --online` is not run, because for a private repository it is
  red by construction: the homepage and the asset both answer 404 to the audit's unauthenticated check.

`release:homebrew-tap` asks PyPI nothing for such a formula, because its evidence already downloaded the asset.
It commits the strategy first and then `Formula/<name>.rb`, so the tap never holds a formula that requires
a file it does not have. Writing to a private tap needs the GitHub App installed on that repository with
contents read/write, exactly as for a public one.

What this rests on, measured and assumed apart:

- Measured (by the maintainer, 2026-12-19): the API serves a draft's asset to a Bearer token (200, sha256
  equal) and refuses it without one (404). The token was the maintainer's own.
- Measured (in a release of firn, 2027-01-01): the release job's `GITHUB_TOKEN` (`contents: write`) reads the draft's
  asset the same way. Where it cannot, an image check that stands before the publish refuses for lack of an answer and is never green.
- Measured (the same release of firn): publishing the draft keeps the asset's id, so the formula's url keeps
  working. The published release served the binary under the id the draft had, with the same sha256.
- **Assumed:** the GitHub App can write to a private tap. This is reasoned from the token the workflow mints
  (one repository, contents: write) and the contents API; it has not been measured on a private repository.

**Where the leaves stand is the product's choice** (Marco, 2026-12-22, si#1300). They run where the release
aggregate plans them, always after `release:github-attach`, whose record they read, or outside it on the tag. The
kernel moves none of them.
Each order has its own risk:

| `build` and `test` stand | A red formula | Mind |
| --- | --- | --- |
| before `release:tag` | stops the release while nothing is public and origin has no tag; a re-run starts clean | Homebrew can stop a release, and the check reads a draft's asset |
| between the tag and `release:github-publish` | stops the publish; the tag, and whatever was published before the leaves, is out already | as above; a re-run uploads the assets again under new API urls, and renders the formula again |
| after `release:github-publish` | the release is out | where the leaves decide, the `release` job is red, the jobs that need it are skipped, and **re-running it is refused**, because the version is published: at `release:github-unpublished`, or at `release:github-draft` where the plan has no such check. So make them `advisory: true` there: a red one is a warning in the run. A tap cannot consume what an advisory leaf made |
| outside the aggregate, both with `ci: { skip: <why>, cadence: tag }`, and a tap outside it consumes the result | is found after the publish, in the `artifacts` job; `release` stays green | the leaves may decide, and the red job is re-run alone. The jobs that need `artifacts` are skipped with it, the tap among them, so a product that builds other things there holds those back too |

`release:homebrew-tap` has two places:

- **Outside the aggregate** it gets a job of its own. That job needs `release`, so the tap commit lands **after** the
  publish. The formula never names a draft, a red tap holds back nothing else, and its job is re-run alone.
- **In the aggregate** it must stand before `release:github-publish` (the load refuses it after). The tap commit then
  lands **before** the publish: until then the formula's url serves only those who may write to the repository, and
  everyone else gets a 404. A publish that fails leaves the tap pointing at a draft until a re-run publishes it.

**On a dry run nothing is attached, so the leaves check what needs no asset** (si#1300). `build` renders the formula
with a placeholder url, the local binary's sha256 and the version the checkout derives. `test` with `where: image`
runs `brew audit --strict`, `brew style` and `brew fetch` on it, the fetch from the server in the container, which needs
no token (si#1316). They do not check that the asset exists, its API url, its sha256 on GitHub, or the token's right to
read it. The log, the run's summary and the test's record (`not_checked`, with an `asset_sha256` of null) say so. `release:homebrew-tap` refuses a formula with the
placeholder url. The derived workflow gives both leaves a step for each kind of run, advisory or not. On a
dry run only the build gets the run's token, to read the repository's description; the test asks GitHub nothing and gets
none. `where: host` needs no asset, so `--dry-run` changes nothing there: it really installs the twin and removes it,
and says so.

Notice what is not on that list: editing a version number. There is nowhere to edit one.

## The documents and the test report of a release

A GitHub Release that `release:github-publish` publishes carries more than what you attach (si#1476). You find it on the release's page, under
**Assets**:

| File | What it is | When it is there |
| --- | --- | --- |
| `<document>-v1.4.0.pdf` | each PDF `build:documents` rendered, as a file of its own. A PDF in a folder below `pdf/` has the folder in its name: `de-handbook-v1.4.0.pdf` | always, once the product has `build:documents` |
| `allure-report-v1.4.0.html` | the Allure report of the release's own run, one file that opens in a browser | in a private repository. In any other one only when you ask |

**The report holds what your tests printed.** The redaction knows registered secrets only, and a release shows the file for good. So a public
repository has to ask for it. When GitHub does not say that the repository is private, it counts as public, and the log says so.

You say yes or no on the command that publishes:

```yaml
release:
  tasks:
    publish:
      command: "release:github-publish"
      with: { documents: false, report: true }   # no PDFs; the report in a public repository too. `report: false` is never
```

In the derived `release.yml`, with nothing written by you:

- **The documents are rendered in the job that publishes, right after the tag is cut in the checkout**, unless your release aggregate has
  `build documents` itself. In the `release` job nothing is public by then, so a render that fails stops the release early. Documents that
  need files another command writes go into the aggregate, after that command. With `ci: { skip: <why> }` on `build documents` they are not
  rendered there.
- **The report is made right before the publish**, because a published release may take no file later. It covers the tests of that job and of
  every job before it. A test that runs later, in `artifacts` or a nightly, is named in it as not run before the release was published; the run's own
  artifact `allure-report` has those of the release's later jobs.
- **The report stops nothing.** It has a time limit of 20 minutes, or `ci: timeout_minutes:` of your `test:report` if that is longer. Without it the
  release goes out, and a warning on the run's page says that it is missing. Two things do stop the publish, and the release stays a draft: a PDF that GitHub does not take, and a report
  of an earlier attempt that may be on the draft and cannot be taken off.
- **A re-run attaches each file once.** What an earlier attempt left on the draft under the same name is replaced.
- **A dry run attaches nothing** and names each file it would attach. Where `release:github-publish` stands outside the aggregate its job has no token on a
  dry run, so there only the documents are rendered.

By hand, the documents are attached when they were rendered in the same start of the launcher, and there is no report. A PDF that an `artifacts:` entry
with an `asset_name:` already names is not attached twice. The HTML of docToolchain is not attached, and nothing goes to GitHub Pages. A release that
`release:asset` makes carries what `assets:` names and nothing of this.

## The commit a release is cut from

**Policy (Marco, 2026-12-13, [si#1170](https://github.com/marcozwyssig/simplon/issues/1170)), the kernel's
default for every product, with no manifest key:** a dispatch release is cut from one fixed commit whose
`ci.yml` run is green, and check, build, tag and every artifact come from that commit - never from the
default branch's moving tip. Every release line `vX.Y` has a branch of its own, `release/vX.Y`, and the
branch outlives the release: patches of the line are cut from it.

| The version | Cut from | The commit, when `commit:` is empty |
| --- | --- | --- |
| `vX.Y.0` | the default branch | the newest commit on the default branch with a green `ci.yml` run |
| `vX.Y.Z`, Z > 0 | `release/vX.Y` | the newest commit on `release/vX.Y` with a green `ci.yml` run (on that branch or on the default branch) |

"Newest" walks the branch's first-parent line, and "green" is a `ci.yml` run of exactly that commit,
started by a push or a dispatch - the question `release check` asks. If origin already carries the
version's tag, the empty `commit:` means the tag's commit instead: a re-run finishes that release.

**Every release is dispatched on the default branch, and a patch goes through the same `release.yml` flow
as a minor** - a fixed commit, now on `release/vX.Y` - so nothing about publishing differs; the version says
which line it belongs to:

```text
$ gh workflow run release.yml --ref main -f version=v1.5.0 -f dry_run=false          # newest green main commit
$ gh workflow run release.yml --ref main -f version=v1.5.0 -f commit=1b3d99e -f dry_run=false
$ gh workflow run release.yml --ref main -f version=v1.5.1 -f dry_run=false          # newest green release/v1.5 commit
```

What the derived `release.yml` does with that:

- A step of the `release` job, before the launcher is provisioned, fixes the commit, checks it out and
  hands it on as the job's output `commit`. Every later job that checks the repository out checks out
  that commit and needs `release` for it. **A merge to `main` while the release runs changes nothing**:
  no job asks `main`'s tip again, and `release check` asks for the green run of the commit it was handed.
- `release check` refuses a `vX.Y.0` commit the default branch does not carry, or one whose line branch
  `release/vX.Y` already exists at another commit; and a patch commit `release/vX.Y` does not carry, or a
  patch of a line that has no branch.
- `release tag` pushes `vX.Y.0` and `release/vX.Y` at the same commit in **one atomic push**: both land,
  or neither does. A patch tag is pushed alone; the branch already carries its commit.
- **The complete test runs between the tag and the publish** (Marco, 2026-12-14,
  [si#1167](https://github.com/marcozwyssig/simplon/issues/1167)). Where the product derives a nightly - an
  aggregate under `ci test` with `ci: { cadence: nightly }` alone, the system and acceptance levels
  ([the three workflows](../manifest/#ci-release-nightly-the-three-workflows-every-product-runs)) - release.yml
  runs that same file as a job of its own right after `release`, on the commit `release` fixed, and every job
  that publishes waits for it; `artifacts` builds beside it. **A red complete test leaves the tag without
  artifacts.** Re-run the release: it takes the tag's commit and tests again. A real defect needs a fix and a
  new patch version, never a second tag. A product without such a nightly publishes after its own jobs as
  before, and the `release` job's note says so.

**A patch, step by step.** The fix merges to `main` first, as every change does. Then it is picked onto
the line's branch, through a pull request against `release/vX.Y` or a push to it; the derived `ci.yml`
runs on a push to `release/v*` as on a push to `main`, and its green run is what the release needs. Then
the dispatch above, with the patch version. A line released before si#1170 has no branch yet; create it
once at the line's newest release, `git push origin vX.Y.Z^{commit}:refs/heads/release/vX.Y`, and the
check says so when it is missing.

**A patch dispatch that names a commit the line does not carry - typically the fix as it merged to `main` -
is refused, and the refusal names the way out** ([si#1225](https://github.com/marcozwyssig/simplon/issues/1225)).
Which one is decided by asking git (`git merge-base --is-ancestor`, `git cherry`), never guessed. When the
commit descends from the line's tip and `main` carries it, it is a fast-forward away:

```text
fast-forward release/vX.Y to <sha>: git push origin <sha>:refs/heads/release/vX.Y; ci.yml runs on the push; dispatch again
```

When it descends, `main` does not carry it, and every non-merge commit between the line's tip and it is a pick
of a commit `main` carries - the head of a cherry-pick pull request against the line - it lands on the line. A
commit counts as a pick when `git cherry` finds a patch-equivalent on `main`, or when its message carries the
`(cherry picked from commit <sha>)` trailer of `git cherry-pick -x` and `main` carries that commit:

```text
land <sha> on release/vX.Y: merge its pull request against release/vX.Y, or git push origin <sha>:refs/heads/release/vX.Y (a fast-forward of the line); ci.yml runs on the push; dispatch again
```

When it descends and some commit there is neither (a commit no pull request has merged yet), it merges first:

```text
merge <sha> to main first, through a pull request against main; then fast-forward release/vX.Y to the commit main carries it as: git push origin <that commit>:refs/heads/release/vX.Y; ci.yml runs on the push; dispatch again
```

**A limit:** a pick made *without* `-x` whose context drifted near the fix, or that was resolved through a
conflict, or that squashes several commits of `main` into one, is patch-equivalent to nothing on `main` and
carries no trailer, so its pull request's head gets "merge it first" too. Pick with `-x`, as the cherry-pick
advice below says; or land it on the line anyway, as above, if it is what you meant.

When it descends and every commit since the line's tip is a merge or one `main` carries - a pull request that
merged `main` into the line - `git cherry` has no commit to judge, and the refusal names both ways:

```text
if those merges add nothing of their own, land <sha> on release/vX.Y: merge its pull request against release/vX.Y, or git push origin <sha>:refs/heads/release/vX.Y (a fast-forward of the line); ci.yml runs on the push; dispatch again; otherwise, merge <sha> to main first, through a pull request against main; then fast-forward release/vX.Y to the commit main carries it as: git push origin <that commit>:refs/heads/release/vX.Y; ci.yml runs on the push; dispatch again
```

When it does not descend (the line moved on by a pick of its own), the fix is picked instead:

```text
cherry-pick <sha> onto release/vX.Y with git cherry-pick -x <sha> (a pull request against release/vX.Y or a push to it), let ci.yml go green there, and dispatch again with the picked commit
```

A git that cannot answer any of these questions is red with its own diagnosis and read as none of them. The commit step
of `release.yml` and `release check` say the same.

{{< callout type="warning" >}}
**The run's token cannot tag a commit whose workflows differ from the default branch's.** Measured with a real
Actions `GITHUB_TOKEN` on a scratch repository (si#1170): GitHub refuses that token every tag and branch at a
commit whose `.github/workflows` differs from the default branch's - `refusing to allow a GitHub App to create
or update workflow ... without workflows permission` - by `git push`, atomic or not, and by the refs and
releases APIs alike; a commit whose workflows equal the default branch's is accepted, on the default branch or
not. The `GITHUB_TOKEN` cannot be given that permission. So the commit step refuses such a commit up front,
naming the files, instead of the tag push failing at the end of the job. In practice: a `vX.Y.0` whose newest
green commit predates a merged workflow change waits for that change's green run, as before si#1170; and **a
patch of a line whose workflows main has since changed cannot be tagged by the run's token at all**. The way
out is a GitHub App, below; the refusal names it, with this repository's secret names.
{{< /callout >}}

### A GitHub App cuts the tag (one-time setup)

Decided by Marco on 2026-12-13 (si#1170, decision 8): the tag and `release/vX.Y` are pushed by a GitHub App
token with the `workflows` permission wherever the repository holds the App's two secrets. **This is the kernel's
default, and the manifest declares nothing.** Every derived release job that cuts a tag:

- asks first, before the commit is chosen, whether `<PREFIX>_CLIENT_ID` and `<PREFIX>_APP_KEY` are set. The
  step receives `true` or `false`, never the value. Both set: the App cuts the tag. Neither set: the run's
  `GITHUB_TOKEN` does, as before. One without the other is a broken setup, and the run is red right there;
- mints the token right before `release tag`, for this repository only, with `contents: write` and
  `workflows: write`. `workflows` is asked for here alone; the Homebrew tap's token keeps `contents`. A mint
  that fails (a wrong key, an App not installed) is red. The push never falls back to `GITHUB_TOKEN` behind a
  broken secret;
- lets the commit step pass a commit whose workflows differ from the default branch's, said as a notice;
- has `release tag` do its fetch and its atomic push with that token instead of `GITHUB_TOKEN`.

The setup, done once:

1. **The App.** Use a GitHub App you own (the Homebrew tap's App is fine) and give it the repository permissions
   **Contents: Read and write** and **Workflows: Read and write**. Changing an App's permissions needs each
   installation to accept them.
2. **Its installation.** Install the App on each repository that releases with it, for example
   `marcozwyssig/simplon`.
3. **Two secrets in each such repository** (Settings, Secrets and variables, Actions). The names follow the rule
   `token: app` uses for its secrets: the repository's name, with every character outside `A-Za-z0-9` written as
   `_`, in upper case (`workflowgen.secret_prefix`):
   - `<PREFIX>_CLIENT_ID`: the App's client id;
   - `<PREFIX>_APP_KEY`: a private key of the App (the `.pem` file's content).

   For `marcozwyssig/simplon` these are `SIMPLON_CLIENT_ID` and `SIMPLON_APP_KEY`.

Nothing in the manifest, and no regeneration: the next release finds the secrets. (The launchers are
re-rendered once, with `simplon init --dir . --launchers-only`, after the kernel that brought this: they forward the
token into the kernel's container on the container route. `release tag` refuses when the job says `app` and no
token arrived, rather than pushing with `GITHUB_TOKEN`.) Without them nothing changes:
the run's token tags, and a commit whose workflows differ is refused up front by a message that names this
repository's two secrets and the App's permissions.

### A patch of an older line moves no "latest"

Decided by Marco on 2026-12-14 (si#1193), for every product, with no manifest key: **only the newest line
publishes "latest".** A patch of an older line - v1.0.1 cut from `release/v1.0` after v1.1.0 - still gets its tag
and publishes every versioned artifact (the wheel to PyPI, the image under its version tag, the GitHub Release),
but nothing that moves a pointer every release moves:

- the release job decides once, right after it fixes the commit, whether the version is the highest release
  version on origin, from origin's tags (`git ls-remote --tags`). A listing that fails is red, never "newest";
  an equal version (a re-run) and a repository with no tag yet are newest;
- not newest: the jobs that only move a pointer are skipped by their `if:` - the website (`docs`, and `pages`
  with it, or `refresh-pages`, which starts pages.yml), the Homebrew formula (`release homebrew-tap`), the pin pull request (`release pin-pr`) - and a step
  that publishes a versioned thing beside a pointer is handed the decision as `RELEASE_NEWEST`: the
  `also:` tags of an image or an artifact are not set (the version tag is pushed), and the GitHub Release is published without GitHub's
  "Latest" mark;
- the run says which, and why, as a notice in the release job's log and a line in the run's summary;
- a "newest" is asked again on origin before a later job moves anything (si#1322), because a re-run can come long after
  the decision; "not newest" is final. The commands that are handed `RELEASE_NEWEST` ask themselves, and the jobs `docs`,
  `release homebrew-tap` and `release pin-pr` in a step of their own. A listing that fails is red. A command's
  dry run takes the handed answer without asking, because it moves nothing. `refresh-pages`
  does not ask: it moves no pointer, and pages.yml builds the site with what the included tags name by then.

A product whose release moves no pointer gets no such step. Run by hand, `release github-publish`, `release
image` and `release artifact` ask origin's tags themselves, by the same rule. On the container route the launcher forwards
`RELEASE_NEWEST` to `release github-publish` and to a `release image` or `release artifact` that sets `also:` tags (it is derived
for them as `release tag`'s names are; one published under its version alone is handed nothing); a
launcher rendered before this is told it is stale and re-rendered once with `simplon init --dir .
--launchers-only`.

**A stated limit: jobs a product declares under `workflows: release:` are not gated.** The decision reaches the
jobs the kernel derives (`release`, the promotion jobs, `docs`/`pages`), not a job written by the product beside
them. Measured on 2026-12-15 over the ten reachable manifests: the one declared release job, firn's `builder`,
runs `release:image` without `also:`, which is versioned, so nothing is missed today. It reopens when a product
declares a release job that runs `release:homebrew-tap`, `release:pin-pr`, `release:github-publish`, or
`release:image` or `release:artifact` with `also:`.

The releases page follows the same line. On an older line's branch, the page is held to the tags that branch's
history carries, and the patch being prepared there is the next one above them; on the default branch, the next
patch of an older line is accepted as being prepared, measured over its line's branch as origin has it
(`origin/release/vX.Y`), which the checkout must carry.

## A release per platform is not this one

A product that computes its version in its build and publishes per platform declares
[a release per platform](../manifest/#a-release-per-platform-platforms-and-cells-under-ci-release) (si#1286) in
place of a release aggregate. It types no version and cuts no tag of its own, so the checks above on versions,
lines and "newest" do not apply to it. ci.yml green on the commit does.

## A dispatch release that stopped half-way

A workflow declared with [`release:`](../manifest/) runs the release as one job, started by dispatch. It
publishes in steps (draft, tag, image, publish), and a run can stop between any two. **A re-run of the
same run is safe**, and that is the answer to most of the cases below. The draft an earlier attempt left
is reused. A tag already on origin at this commit is resumed rather than cut again. The release is
published once, at the end.

**That holds when a newer release came out in between** (si#1322). "Re-run failed jobs" keeps the `release` job's old
answer that this release is the newest, so what would move a pointer asks origin again first. Where the answer has
changed, the version is still published, the pointer stays with the newer release, the job stays green and its log
says why ([the rule](#a-patch-of-an-older-line-moves-no-latest)). **One exception: the `pages` job re-run alone.** It
deploys what this run's `docs` built, and does not ask. Leave it red: the newer release has deployed its own site.

- **The tag was pushed, then the complete test went red** (si#1167). Nothing was published. Re-run the
  failed jobs if the cause was the environment; for a defect, fix it and release the next patch version.
- **The tag was pushed, then `release:image` failed.** Re-run.
- **The image was pushed, then the publish failed.** Where a job of its own builds the image, re-run the failed jobs: they
  take the same image, and the push finds it there. Where one job builds and pushes, a re-run builds another image, and
  `release:image` refuses it, because [the version's tag stays](../manifest/#a-versions-tag-stays) (si#1460). Run the publish command
  alone by hand there, or release the next version.
- **The jars were uploaded (`release:maven`), then a later step failed.** Re-run: files already in the registry with
  the tested bytes count as done, and only missing ones are uploaded (si#1284).
- **The default branch moved after the tag was pushed.** Nothing to do about it: the run is on the commit
  it fixed first and never asks the default branch's tip again (si#1170). Re-run it; a *new* dispatch
  without `commit:` finds the tag on origin and finishes the release at its commit. A new dispatch that
  names another commit is refused, because the tag is taken there.
- **A check fails only after the tag was pushed** (flaky, or dependent on the environment). The re-run
  fails the same way. Delete the tag and the draft, or release the next version.
- **The run was cancelled between the tag push and the publish.** Re-run.
- **A draft was abandoned.** A draft is not public. Delete it by hand.

A **dry run** (the default) builds and checks everything and publishes nothing. Every step whose command
declares `publishes: true` is skipped (`release:maven` has a `--dry-run` step in its place, si#1284), and the last step prints the notes the release would have carried.
A publishing command that forgot the field would run on a rehearsal, which is why the catalogue's own
release commands are held to it by a test.

**On the command line, an aggregate whose plan publishes takes `--dry-run`** (si#1124), and a leaf that
plans rehearses its plan with its own `--dry-run` where its command takes one. A plan that publishes nothing
(`test all`, `deploy all`) is offered no `--dry-run`: there it would run everything for real. A rehearsal
runs every leaf that publishes nothing as it is, hands `--dry-run` to every publishing leaf whose command
takes it (`release:image` checks everything a push needs and pushes nothing) and to the two Homebrew leaves of a native
binary, which read what the attach did not write (si#1300), and treats a leaf pinned
`with: { dry_run: true }` as rehearsed already. A publishing leaf that takes no `dry_run`, or pins it
false, is neither run for real nor skipped: the rehearsal is refused before anything runs, with exit 1,
naming each such leaf and its task. Running it would publish under a dry run, and skipping it would
leave a rehearsal that reads green over a leaf nobody rehearsed. `release:homebrew-tap` takes no
`dry_run`, so a plan that holds it is refused that way. Whether a publisher takes a `dry_run` is its
command's own parameter list, in the command reference.

**`release:tag` and the `release:github-*` publishers take `dry_run`** (si#1251), so a release that ends
in a tag and a GitHub Release is rehearsed all the way through: this kernel's own `release all --tag
vX.Y.Z --dry-run`, and firn's check, draft, attach, tag and publish. Each runs every check its real run
makes and asks GitHub and origin what its real run would ask, then says what it would do and changes
nothing:

- `release:github-draft`: the draft it would create at which commit, or the earlier draft it would
  reuse, and the notes file that would be its body;
- `release:github-attach`: each asset name with its sha256 and its sidecar, each asset an earlier run
  left that it would replace, and each asset it would delete. It writes no record;
- `release:tag`: the tag, the commit and the exact push (the one tag, or for vX.Y.0 the atomic push
  with `release/vX.Y`). The push is the claim, and a rehearsal makes none, so origin is asked: a tag
  taken at another commit, or a line branch elsewhere, is red; a tag origin carries at this commit
  already is a push that would change nothing;
- `release:github-publish`: the draft it would publish, whether it would mark it "Latest", and
  [the documents and the report](#the-documents-and-the-test-report-of-a-release) it would attach first.

**`release:maven` takes `dry_run` too** (si#1239). Its rehearsal runs every check the upload makes - the
staged files, and every one of them but the checksums against the bound `test:maven` record - and asks GitHub
Packages which of those files it already holds, with the token a real run uses. Then it lists each file it would
upload, the checksums it derives included, and uploads nothing. A file the registry holds with other bytes is red,
as in the real run. So is a registry that answers neither with the file nor with 404 (si#1284, Marco 2026-12-22):
a 401 there is a token that may not read, and a rehearsal that cannot tell what the real run would meet is none.
The real run warns and proceeds only on a 401 or 403 to its first question, because such a token is not a version
that is taken. On any other missing answer it uploads nothing and is red: run it again.

**`release:nuget` takes `dry_run` as well** (si#1315): the package against its test record, then the feed's own copy of
that version, and no push
([what the push is held to](../../what/handing-a-package-over/#the-test-and-what-the-push-is-held-to)).

**The derived release.yml rehearses `release:maven` and `release:nuget` too** (si#1284, si#1315). On a dispatch dry run the `release` job runs it
with `--dry-run` and the run's token, beside the real step it skips (`releasepipeline.REHEARSED_IN_THE_RELEASE_JOB`).
It only reads. **That does not prove the token may write**: only the upload shows it, and the rehearsal's last line
says so. A first release meets 404 for every file. A wrong token is a 401 (measured); what GitHub answers a valid
token that has no access to a private package is not measured, so a green rehearsal over 404s does not prove access.

**A registry that does not answer once does not end the release** (si#1434). `release:maven`, `release:nuget`, `release:open-vsx`,
`vcs:maven-pin` and the Homebrew steps that read PyPI ask again for what they read when no answer came, or a 429, 502, 503 or 504: up to three
times more, after 5, 15 and 30 seconds, each with a line of its own. A `Retry-After` is kept to, up to 60 seconds. Every other answer stands
at once, a 401, 403 or 404 above all.

A comparison with the registry stops at the first file or package it gets no answer for. A registry that says nothing costs about three minutes
when its name has one address. Every further address is tried with a time limit of its own, so a name with five can cost about eleven minutes.
The repeats of many files together lose about ten minutes at most per comparison, plus the last attempt, and `release:maven` compares twice:
before the upload and after it. What asks through `oras`, `docker` or GitHub's API is asked as before.

**A release that failed after `release:maven` is re-run as it is** (si#1284). Before it uploads, it reads each file
that is already in the registry and compares its sha256 with the tested bytes. A file that is there with the same
bytes is done, a missing one is uploaded, and one different file refuses the release with both digests before any
upload. `maven-metadata.xml` is not compared, because the registry writes its own. When the registry does not
answer for a file, nothing is uploaded, because that file may hold other bytes: run it again. A file reported as
different is worth a look before the next version: the message gives both sizes, and an empty body or a login page is
not the registry's file.

This works because a pack is reproducible: a re-run of the job packs again. Measured on 2026-12-22 with Gradle 9.7.1,
two fresh checkouts each: every file the release uploads was byte-identical, for a small composite with a plugin
marker and for firn's own modules. The module's `maven-metadata.xml` differed, by its timestamp, and is never
uploaded. A build that writes a time or a random value into a jar, or a re-run with another JDK or Gradle, gives other
bytes and is refused; then the way out is the next version.

**The tag's rehearsal also asks the release job's last commit-step question** (si#1251, Marco's option A).
The question: does this commit's `.github/workflows` differ from the default branch's? GitHub refuses
the run's token every tag and branch at such a commit. firn met that refusal only in a real run (its
v0.28.1). When nothing differs, the rehearsal goes on. When something differs, it decides as the
release job would:

- in the release job, or wherever `RELEASE_TAG_TOKEN` or `GITHUB_ACTIONS` says the push carries a run's
  token: with the GitHub App's token (`GH_APP_TOKEN`, or `RELEASE_TAG_TOKEN=app`), a notice; otherwise
  red, naming the files and the commit step's way out;
- by hand, where the push would carry your own credentials, GitHub is asked for the NAMES of the
  repository's Actions secrets (never a value). That is the same presence question the job's App step
  asks. Both `<PREFIX>_CLIENT_ID` and `<PREFIX>_APP_KEY`: a notice. Neither: red. One alone: red, as
  the job refuses that setup too. No answer: red. Listing secret names needs a token that may
  administer the repository's secrets, and without that answer the rehearsal cannot tell what the
  release job would do;
- git cannot compare the two trees: red.

Rejected, with what would reopen each:
- **A warning by hand** (B): a green rehearsal over a red real run is exactly what cost firn its
  v0.28.1 run. Reopen if a product's maintainers rehearse without a token that may list secrets, and
  the red is measured to cost more than the warning would.
- **The check in `release:check`** (C): it would repeat the commit step in every real hosted run, and
  `release:check` is handed no App decision today. Reopen if a release without `release:tag` needs
  the check.

A rehearsal makes no draft and pushes no tag. So the attach and the publish after them find neither,
and they say that the earlier step makes it on a real run. That is not refused: otherwise no rehearsal
could reach the end. A question GitHub or origin does not answer is red, because a rehearsal that
cannot tell what the real run would do is no rehearsal. A published release, two drafts, an untested
file and an empty notes file are red, as in the real run.

In the derived release.yml the `release` job skips every publishing step on a dispatch dry run, whether or not
the command takes `dry_run`; `release:maven` alone has a rehearsal step beside it (si#1284). A promotion job (a publishing command of `ci:
release:` outside the release aggregate) rehearses with no token (si#916), and these four dry runs must
ask GitHub. So a promotion job skips them on a rehearsal, as it skips a command with no `dry_run`, and its
note says why (Marco's option P1; `releasepipeline.REHEARSED_WITH_A_TOKEN` names the four, and `release:maven`
since si#1239, whose dry run asks GitHub Packages). si#916's
"no token on a rehearsal" stands. Rejected: handing the rehearsal the run's token (P2), which reverses
si#916 for a token that holds `contents: write` there; and letting the rehearsal go red (P3), which
turns a green dispatch dry run red. Reopen if a product places one of the four in a promotion job
and wants it rehearsed there. That is measured by `releasepipeline.promotions` over each product's
manifest: on 2026-12-18 no loadable manifest placed one there. On this kernel nine of the ten
manifests named in `simplon.cli.surface.CONSUMERS` load; agile-cockpit's is refused at load.

**The run starts with `release:check`** (si#487), before the tag is cut in the checkout and before
anything is built. The load holds it there: every release aggregate must plan it first (si#862). It
refuses, each with its reason and the way out:

- a version not spelled `vX.Y.Z` (`0.99.0`, `v1.4`, `v1.4.0-rc1`): the pattern is fixed for the dispatch
  flow, with no manifest key. `release tag` typed by hand keeps git's own rule and nothing more;
- a run started from any ref but the default branch (a feature branch, a tag, a pull request). Outside
  Actions there is no `GITHUB_REF`, and the check says that it did not look;
- an origin it cannot fetch, or cannot ask about the tag. Neither is read as "nothing there";
- for `vX.Y.0`, a commit the default branch on origin does not carry, or a line branch `release/vX.Y`
  at another commit; for a patch, a line with no branch, or a commit `release/vX.Y` does not carry
  ([si#1170](#the-commit-a-release-is-cut-from));
- a commit with no green `ci.yml` run, on the default branch or the line's branch;
- another version tag on the same commit, which `git describe` would stamp the build with;
- a tag origin carries at **another** commit: the version is taken, choose the next one.

A tag origin carries at **this** commit is an unfinished release, and the check lets the re-run through.
Whether its GitHub Release is already published is not the check's question: `release:github-unpublished`
answers it, in a product that keeps GitHub Releases.

So two cases above now end at the first step instead of later: a new dispatch of a version that is taken
at another commit, and a dispatch started from anything but the default branch. A run whose origin is
unreachable stops there too, rather than at the tag push.
