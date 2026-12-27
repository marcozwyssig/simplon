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
say, or a platform the image does not declare, is red.

`test:image-provenance` compares labels with the checkout: `revision` names the label that holds `git rev-parse HEAD`,
`source` (optional) the one that holds the repository. The product names them, because the standard
`org.opencontainers.image.*` labels are inherited from the base image and then speak about the base. An absent label is
"cannot tell" and red, in words of its own. A tree with uncommitted changes is red as well: the revision does not
describe it. The product's Dockerfile writes the label from the `REVISION` argument the kernel passes already.

Not built: labels the kernel sets by itself. They would change the digest of every image at every commit, for every
product.

## `local:` (si#1056)

`build:image` also tags the image with `local:`. An entry with `local:` and neither `registry:` nor `repository:` is
built under that name alone; `release:image` refuses it, because there is nowhere to push. One of the two keys alone is
a mistake and stays refused. Several platforms: the daemon's own one gets the local name.
