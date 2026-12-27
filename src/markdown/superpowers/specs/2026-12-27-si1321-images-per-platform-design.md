# Images for every platform (si#1321, si#675, si#1360, si#1056)

Four tickets that meet in `build:image`, `release:image` and the generator of release.yml.

## What a product writes

| Ticket | Where | What |
|---|---|---|
| si#1321 | release aggregate | `ci: { native: [linux/arm64] }`, instead of `emulates:` for that platform |
| si#675 | command | `with: { platform: native }`; a command of the task `test:image-provenance` |
| si#1360 | image entry | `secrets: [MAVEN_TOKEN]` |
| si#1056 | image entry | `local: myctl-frr:local`, beside the registry keys or instead of them |

Without these keys every generated workflow and every docker line stays as it was.

## Machines

A hosted Linux arm64 runner exists for public and private repositories (`ubuntu-24.04-arm`; GitHub's runner reference,
read 2026-12-27). It is free on a public repository. On a private one it draws from the included minutes and then costs
0.005 USD a minute (2 cores; GitHub's price list, same day), and every job is rounded up to a whole minute. It has docker, and
needs no emulation and no new runner kind: it is the `linux-arm64` platform cell of si#860, whose label is reused.
Because of the cost nothing derives it: the product names the platform.

`linux/amd64` maps to the cell `linux-x64`. Another platform has no hosted Linux machine and is refused.

## One tag from several machines (si#1321)

```
release ─┬─ artifacts               builds and tests linux/amd64 on the product's machine
         └─ artifacts-linux-arm64   builds and tests linux/arm64 on ubuntu-24.04-arm
                    both hand on: archive (one platform), test record
         push-builder: puts the archives together, checks, pushes one index, reads it back
```

- **Which steps run where.** From the producers of the `artifacts` job (`producers_on_tag`): `build:image` and `test:image` of an
  image that declares the platform, narrowed with `--platform`; a `build:image-file` or `test:file` whose file entry names
  the platform. What these consume of another command is handed over from `artifacts`, not made twice: a toolchain image
  need not exist for the other platform, and both machines test the same bytes. The native job then waits for
  `artifacts`; without such an input the two run side by side. A command whose `with: platform:` names a platform runs only there. Everything
  else stays in `artifacts`, narrowed to the platform left over.
- **The hand-off.** Two jobs make one artifact, so each hands its copy on under `<artifact>@<job>` and the consumer
  finds it under `build/cells/<job>/<path>`, the place and the names si#1286 gave a matrix. It works through artifact
  storage and through `handoffs: cache` alike. Only an archive and a test record may cross like this, because only their
  readers look there.
- **The index is put together before the push, offline.** `release:image` reads each part, holds it against its own
  record, and writes one OCI archive: the parts' blobs and a new index over their manifests. A declared platform with
  no part is red, and so is one that two parts hold. Then the path of si#789 runs unchanged: evidence per platform by
  digest, a dry run that proves everything but the push, `oras cp`, and the read-back of the index digest.
- **Evidence.** The records of all parts are read. Each platform's image must be named by a green one.

Rejected:

| Alternative | Why not | Reopens when |
|---|---|---|
| Each job pushes its platform by digest, a last job tags | bytes reach the registry before every platform is tested, and a dry run proves nothing | the archives no longer fit the hand-off |
| `artifacts` puts the index together | it would wait for the other machine before its own work | never seen a need |
| A matrix job | the product's own machine and a hosted one in one matrix, with different steps per row | - |
| Deriving it from `platforms:` | costs money on private repositories, and changes existing products | Marco decides so |
| A machine of the product's own for a platform | no product has one | one registers an arm64 runner |

Two platforms left over for `artifacts` are refused: both would write one archive and one record.

### What the release aggregate plans itself

A product whose release command builds, tests and pushes the image in one plan has nothing in `artifacts`. The leaves of the
native platform leave the `release` job as si#686's host members do, into a job before it:

```
commit ─┬─ release-linux-arm64   the plan's leaves for linux/arm64: build, tests, files
        └─ release               the rest of the plan; takes the part and the files, pushes one index
```

- `release-linux-arm64` checks out the commit the `commit` job fixed, cuts the tag in its checkout and stamps the version. It
  publishes nothing, and `release` needs it, so a red one stops the release before the tag is pushed.
- A leaf goes by its image's `platforms:`, by its file's `platform:`, or by `with: platform:`, whatever its task: a product's
  own test of the image is known by nothing else. A leaf that publishes never moves.
- `release` builds a part itself, in the archive's own place, and joins it with the ones under `build/cells/`. A whole archive
  left over there is a platform built twice, and red. The other job's part has its own directory even when it is the only
  one: `release` would write over it.
- A file is made once. A `test:file` of a file `release` makes itself (cross-compiled) or a preparation makes stays in
  `release`, emulated, so the copy that is attached is the copy that was tested. After the tag the file crosses from
  `artifacts` and the native machine tests it. `ci: prepare:` is offered as a way out only for what is neither published nor
  a test record (`handoff.published`).
- The parts are joined before anything is out: `release` runs the push with `--dry-run` right after the last
  step that makes one of its inputs there, on a real run too. No step is asked whether it publishes, because a product's own
  command may do so and not say it. What the plan publishes before the build is out by then;
  not refused, because such a release works, and does the same without the key.
  `test_release_native_e2e.py` plays every rendered step of such a release, on both hand-off routes.
- What cannot move is refused when the workflows are generated, by name and with the way out: a push without `archive:` (it
  bakes again on its own machine), a mount of a path another job makes or of a directory above one, a copy out of the published image, a
  pinned command listed after the push, and an input `release` makes (a loop of jobs). Not seen: an input no declaration
  names. The command is red there when it needs it, and nothing says so when it does not.
- `with: { platform: native }` on a product's own test runs it on every machine; a command that makes a file runs once,
  because only an archive and a test record can cross in parts.
- A `test:report` in the aggregate names the job that ran a level before it, the host jobs of si#686 included, as a state of
  its own beside passed and NOT RUN. `release` starts only after those jobs are green, so no results have to cross for that
  (`DELIVERY_TEST_ELSEWHERE`). Not built: handing the single results over. Reopens when a product wants them in one report.
- Not built: running the maker of such an input a second time in the native job. `ci: prepare:` already says that, and the
  product decides it. Reopens when a preparation for it costs too much in every other job.

## Build secrets (si#1360)

`secrets:` on the image, not `platform:` on `toolchain:run`. A toolchain image has to exist for the platform, and the
credential would still travel through a container's environment; `--secret` mounts it for the one `RUN` that names it, and
works for every platform the image is built for.

- Handed over as `--secret id=NAME,env=NAME`, so only the name stands in argv and in the bake file.
- Measured with buildx 0.39.1: an unset variable becomes an **empty** secret and the build stays green, even with
  `required=true`. So the kernel refuses an unset or empty one before the build.
- `GITHUB_TOKEN` is the token every kernel task uses (environment, then `gh`).
- A derived step gets each name from the Actions secret of the same name, by the way `token_from:` goes (si#1057).
- BuildKit does not put a secret into the cache key: another value alone does not run the step again.

## `platform: native` and provenance (si#675)

`native` is the docker daemon's own platform, read when the command runs, and the run says which. A daemon that does not
say, or a platform the image does not declare, is red. It is passed to docker as `--platform`, because
`DOCKER_DEFAULT_PLATFORM` would decide otherwise. In a release with `ci: native:` a command pinned to it runs on every machine.

`test:image-provenance` compares labels with the checkout: `revision` names the label that holds `git rev-parse HEAD`,
`source` (optional) the one that holds the repository. The product names them, because the standard
`org.opencontainers.image.*` labels are inherited from the base image and then speak about the base. An absent label is
"cannot tell" and red, in words of its own. A checkout with uncommitted or untracked files is red as well: the revision does
not describe it. The product's Dockerfile writes the label from the `REVISION` argument the kernel passes already.

The commit says nothing of a tree that was dirty at the build and is clean now. So a Dockerfile that declares `ARG
SOURCE_TREE` is handed `clean`, `dirty`, or `unknown` when git does not say (its own default must not answer), and `tree:` names the label that holds it. Only such a Dockerfile gets it: no other
build's arguments change. `REVISION` stays the bare commit, because products compare it. Without `tree:` the output says what
was not asked, so a product with a revision label alone keeps its check.

Not built: labels the kernel sets by itself. They would change the digest of every image at every commit, for every
product.

## `local:` (si#1056)

`build:image` also tags the image with `local:`. An entry with `local:` and neither `registry:` nor `repository:` is
built under that name alone; a `release:image` of it is refused at load, because there is nowhere to push. One of the two keys alone is
a mistake and stays refused. Several platforms: the daemon's own one gets the local name.
