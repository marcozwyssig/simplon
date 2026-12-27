# Hand-offs between jobs through the Actions cache (si#1389), and an empty workspace where artefacts are built (si#1384)

## Decided by Marco

- Hand-offs go through the Actions cache, not over a directory on the runner's disk.
- The product opts in. Without the setting every generated workflow stays byte for byte what it was.
- zstd comes through docker only; nothing is installed or unpacked on a runner.
- An object store and a registry on the network are rejected. They come back when a product's hand-offs no longer fit
  the cache.

## Every use of the artifact actions

| Where | What crosses | Verdict |
|---|---|---|
| `workflowgen._send`, `_receive`, `_receive_cells` | declared artifacts between jobs | hand-off, moves |
| `cipipeline._results_step`, `_download_step` | test results for the job `test-report` | hand-off, moves |
| `releasepipeline`, `ADVISORY_UPLOAD` and `_across_cells_steps` | records of advisory tests for the comparison job | hand-off, moves |
| `workflowgen.report_upload`, `evidence_upload`, `phase_upload`, `phase_logs` | the HTML report, results and logs | a person downloads it, stays |
| `UPLOAD_PAGES_ACTION`, `DEPLOY_PAGES_ACTION` | the website | GitHub Pages takes nothing else, stays |

`dist_cache_steps` (toolchain downloads) uses the cache already and does not change.

## The setting

`handoffs: cache` at the top level of the manifest, one value like `merge: auto`. Any other value is refused at load (a
diagnosis). simplon does not set it: artifact storage is free for a public repository.

## How a file crosses

| Question | Answer |
|---|---|
| Key | `simplon-handoff/<run id>/<workflow>/<attempt>/<artifact>[@cell]`. An entry cannot be overwritten, so a producer that is run again writes a new one. |
| How the consumer finds it | The producing job hands the key and the sha256 on as a job output. GitHub keeps the outputs of a job that succeeded, so a re-run of only the failed jobs reads the first attempt's entry. |
| Path | `.simplon-handoff/<artifact>.tar` in the checkout on both sides, there only between neighbouring steps. The cache hashes the path text and the compression into the entry's version; `runner.temp` differs per machine, and a path with `..` is refused by the action. |
| Did the save work? | `actions/cache/save` warns and stays green when it saved nothing. The producer asks the cache (`lookup-only`) and is red when the entry is not there. |
| Missing entry | Red in the consuming job, naming the three reasons (7 days unread, cache full, run already green) and the way out: re-run all jobs. |
| Different file | The sha256 is compared before anything is unpacked; red with both values. The checks of si#1311 on the archive's content follow unchanged. |
| What a person sees | Name, size, sha256 and producing job in the run's summary. |
| Test results and advisory records | The same way, but a failure is a warning, as with their uploads today. |

**The producer's sha256 travels as a job output and not through the cache**, so the two are compared from two places.

**Removing entries.** The job `handoff-cleanup` comes last, waits for every other job, and removes the entries of its own
file in this run when no job failed or ended `cancelled`. It asks every job's own result: a job that runs into its own
time limit ends `cancelled` without the run being cancelled, and `failure()` is false then. Otherwise the entries stay for a
re-run. It holds `actions: write` and nothing
else, checks nothing out, and what it cannot remove is a warning. Each question to GitHub ends after a minute, and the job's
own red is not the run's (`continue-on-error`). A nightly that a release calls has the caller's run id,
so the key carries the workflow's name, and the release grants the called file `actions: write`.

**The renderer adds this job, not the firn workflow model.** Whether anything crosses is known only when the declared
artifacts are laid over the jobs (`handoff.plan`), after the model, where the hand-off steps are written too. The key
itself is in the firn model of the manifest.

**Token.** Saving and restoring use the cache service's own run token, no scope. Only the cleanup job needs one.

**Pull requests.** A pull request's entries belong to its merge ref; all its jobs run on that ref and find them. Where
GitHub gives a run a read-only cache, the save only warns, and the producing job is red at the question after it. A
fork's pull request is refused on a self-hosted machine as before (si#1139).

**Limits.** 10 GB per repository, shared with every other cache in it. Over it GitHub removes the entries read longest
ago, which can be a run's own hand-offs or a product's build caches. With a 1.3 GB file per platform a few red runs in
a week come close.

## zstd

Without `zstd` on PATH the action packs with gzip, and an entry of one kind is not found by a machine of the other. A
GitHub-hosted machine has zstd, a plain self-hosted one does not. So a job without it gets three small programs (`zstd`,
`zstdmt`, `unzstd`) in the runner's temp directory for the rest of the job, each a `docker run --rm -i --network none`
of a pinned image. No docker, or an image that cannot be pulled, is red and names zstd.

**Docker has to be on the runner's own PATH.** The consuming job looks its files up before its first launcher start, and
that start is what fetches a docker client under `DELIVERY_DOCKER_BOOTSTRAP`. Moving the look-up behind it is rejected: in a
derived job the later steps wait for the preparation steps alone, so after a red look-up they would run without their
files. Starting the launcher once more ahead of it is rejected too: with a firn model that start itself needs docker and
the image, whose pull has its place in the job. Reopens when a product with hand-offs has a runner whose docker comes
only that way.

**On Windows zstd has to be installed.** The action finds a program there by its ending, so the small programs would not
be seen. A Windows machine without zstd is red at once, on both sides.

Measured on 2026-12-27, 8 cores, a 1.3 GB file of random bytes, two rounds:

| Step | Round 1 | Round 2 |
|---|---|---|
| pack, zstd through docker | 25.8 s | 26.2 s |
| pack, gzip on the machine | 23.3 s | 23.5 s |
| unpack, zstd through docker | 25.2 s | 25.9 s |
| unpack, gzip on the machine | 4.4 s | 4.4 s |
| pack, tar and zstd in one container | 2.3 s | 3.3 s |

- The stream into the container is what costs: about 20 s more to unpack 1.3 GB. The digests were identical after both ways.
- Starting the container takes 0.17 s, the sha256 of the file 0.54 s.
- A truncated and a damaged archive both make `tar` fail (exit code 2) through the container.
- The way over the network is not in these numbers. firn measured 552 s to save and 169 s to restore such a file.

**The image** is `fedora:43`, by digest. It has zstd 1.5.7 for amd64 and arm64 (68 and 65 MB). Python's, Debian's,
Ubuntu's and openSUSE's images do not have the program.

**Rejected: zstd in the kernel image.** It installs there without trouble. But a generated workflow would then need an
image that exists only once that kernel is released, and an unreleased kernel has none. Reopens when generated steps
use the kernel image for something else anyway.

**Known limit.** A step of the product's own that uses `actions/cache` in a job that only sends a hand-off restores
before zstd is there and saves after it. Its entry is then never found again on that machine. Two `actions/cache` halves
placed by hand before the hand-off, or zstd on the runner, avoid it.

## si#1384: where the workspace is emptied

A job that can publish starts from an empty workspace (si#1311). The job that builds what it publishes did not. Now
every job whose files or commit a publishing job takes does too, also through a job in between, and so does the job that
uploads the Pages site. The release's `commit` job starts no container and so had neither of the steps before the checkout;
it gets the one that gives files back to the runner's user and the one that empties. It is computed from the hand-offs, for every product, with or without `handoffs: cache`. The cost is a
full fetch in those jobs on a self-hosted machine.

## What only a real run on GitHub shows

- Save on a hosted macOS or Windows machine and restore on a self-hosted one through the docker programs, and back.
- That the entry is found by the question right after the save.
- That the cleanup job may list and remove entries with `actions: write` alone.
- Outputs of matrix cells in a re-run of only the failed jobs.

## Measured on GitHub, 2026-12-27

Two probe workflows whose hand-off steps the kernel rendered, 5 MB files (runs 52035106633 and 52035106453):

| Question | Answer |
|---|---|
| Saved on macOS and on Windows, taken on simplon's own runner without zstd | both arrive byte for byte, zstd 1.5.7 through docker |
| Saved on that runner, taken on `ubuntu-latest` | arrives byte for byte |
| The question right after the save | finds the entry, on all four kinds of machine |
| Only the failed job run again | reads the files of attempt 1, through the matrix outputs |
| The cleanup, with `actions: write` alone | removes the three entries of its own workflow and leaves the neighbour's |
| A job over its own `timeout-minutes` | `needs.*.result` says `cancelled`; `!cancelled() && !failure()` alone would have run the cleanup, the condition in use does not |

Not measured there: a file of 1 GB or more. firn measured 552 s to save and 169 s to restore 1.3 GB.
