---
title: "Preparing a CI host"
weight: 8
---

## Commands to run once per machine

A self-hosted runner is the same machine on the next job. Everything a build leaves behind is still there
tomorrow, and the commands below are what a host needs before anybody points a workflow at it:

```bash
sudo ./<product>.sh support runner privileges <user>     # si#92
sudo ./<product>.sh support runner disk-hygiene          # si#327
sudo ./<product>.sh support runner arm64                 # si#358, only where a product builds linux/arm64
```

All of them need root, all are idempotent, and all refuse with a message that names the cure rather than
failing quietly. None is **placed** by the catalogue: a product that never provisions a CI host should
not find commands in its CLI that change who may become root or restart a docker engine.

## Where they live: `runner:*` under `support runner`

The six commands on this page are the `runner:*` coordinates (si#1194). Every product has three of them without writing
anything (si#1437): `support runner disk-preflight`, `support runner disk-cleanup` and `support runner docker-probe`.
A product places the others its hosts need beside them:

```yaml
support:
  groups:
    runner:
      tasks:
        privileges: { command: "runner:privileges" }
        disk-hygiene: { command: "runner:disk-hygiene" }
        arm64: { command: "runner:arm64" }
```

A `runner:` command placed anywhere else (under `test`, say) is refused at load, naming this group as the way out.
The command lines on this page assume these words; a product that places a command under another name runs it under that
name, and a derived workflow calls it by the name placed. A product that placed one of the three before
keeps what it wrote, and gets no second command when the name was its own. Where something else already has one of the
three names, the load stops and says so: give yours another name, or write `override: true` beside it to keep it.

Until si#1194 the six were `support:ci-privileges`, `support:ci-disk-hygiene`, `support:ci-arm64`,
`support:ci-disk-preflight`, `support:ci-disk-cleanup` and `support:ci-docker-preflight`. There is no
alias: a manifest that still names one is refused at load as an unknown coordinate. The new name is the old
one with `runner:` in place of `support:ci-`.

The way out is the manifest edit above and a regeneration of the derived workflows
(`support github workflows`), which then run `support runner disk-preflight` and so on.
`support:docker-preflight`, the editor's check, is no runner command and keeps its coordinate.

## Why the disk one exists

This platform's own CI died of a full disk, and the way it died is the argument for the command:

```
E: You don't have enough free space in /var/cache/apt/archives/
```

Eight minutes into a docker build, with every gate before it green. On a second run of the same commit the
step ended with `conclusion: null`, **no log at all**, and the runner went offline. Neither text mentions a
disk. The machine had **64 GB in /var/lib/docker** against a ZFS refquota of the same size — so free space
on the pool bought nothing, and the container's own `df` was the only place the truth was visible.

Three things fill a runner, and `support runner disk-hygiene` answers each one:

| what grows | what stops it |
| --- | --- |
| container logs, unbounded under the default `json-file` driver | `log-opts`: `max-size` 50m, `max-file` 3 |
| the build cache, never reclaimed unless asked | `builder.gc` with a 10 GB ceiling — the engine keeps itself in check, no cron needed |
| images and stopped containers, per run | a daily `simplon-docker-prune.timer` pruning anything older than 48h |

**It merges into `/etc/docker/daemon.json` and never replaces it.** That file is where a host's
`data-root`, `registry-mirrors` and `insecure-registries` live; a command that wrote a fresh document
carrying only its own four settings would take a mirror away from a machine that needs one, and the symptom
would appear on the next build, nowhere near the cause. A file it cannot parse is a **refusal**, not a
reason to start fresh.

**It restarts the engine only when the document actually moved.** `systemctl restart docker` kills every
running container — on a runner, including the job that called the command. A second run on a configured
host therefore touches nothing.

Look before you apply, which is what `-n` is for on a fleet:

```bash
sudo ./<product>.sh support runner disk-hygiene -n
```

## linux/arm64 on an amd64 runner

A multi-platform image (si#347) that RUNs anything in its arm64 stages needs an emulator on the runner.
Without one the build fails a minute in with `exec format error`. `support runner arm64` checks first and
installs only when needed:

1. `systemd-detect-virt` decides the recipe. A VM or bare metal gets `qemu-user-binfmt`, which registers
   the emulator through `systemd-binfmt` at every boot. An `lxc` container gets a boot-time script and a
   unit ordered before docker. In an LXC container `tonistiigi/binfmt --install` is refused with
   `permission denied`, so the script registers `qemu-aarch64` in the container's own `binfmt_misc`.
   The interpreter is copied out of the same pinned `tonistiigi/binfmt` image. The recipe is firn's,
   measured in firn#945. Any other answer is refused by name, and nothing is changed.
2. The answer is asked of the `simplon` builder, the one a multi-platform build uses. A builder created
   before the emulator was registered does not see it, so the command drops it with
   `docker buildx rm simplon` and lets it be created again.
3. Three outcomes, each with its own text: *already set up* (nothing installed), *set up* (this run
   changed the host or only renewed the builder), or red, when the builder still does not list
   `linux/arm64`.

```bash
./<product>.sh support runner arm64 -n     # which recipe this host takes, and what would run; needs no root
sudo ./<product>.sh support runner arm64
docker buildx ls                       # the simplon builder lists linux/arm64
```

## The two halves that run inside a job

```bash
./<product>.sh support runner disk-preflight    # before the job's own steps
./<product>.sh support runner disk-cleanup      # after them, whatever they decided
```

Neither needs a privilege.

**The preflight** looks at docker's disk, the temporary directory and the workspace, and says one line per disk. It
**refuses** when one has less than 15% of its space free, or of the files it can hold: a `/tmp` in memory has a size
and a number of files of its own, and both end in the same `No space left on device`. A machine that cannot finish the
work says so in one second instead of eight minutes, with the disk, what docker holds and the largest entries. It
reads `df` and not docker, so it works on a runner whose engine is installed inside the job. A disk it could not
measure is reported and does **not** fail the job: a preflight that blocked every build because `df` changed its
output would cost more than the defect it guards.

**The cleanup** gives back what nobody touched for a day:

| what | which of it | what stays |
| --- | --- | --- |
| docker's build cache | of every buildx builder the user has, the engine's own included | a builder on another machine, or whose docker context docker does not know, and one that does not run; all are named |
| docker's images | those with neither a tag nor a digest, built more than a day ago | every image with a tag, every image pulled by its digest or by a tag that moved on since, every image a container uses, every volume |
| the temporary directory | directories of the job's user called `pip-*`, `simplon-*`, `change-pr-*` or `test-wheel-*`, and pytest's runs (`pytest-of-*/pytest-*`), when nothing at any depth in them changed for a day | one that holds a git checkout (a `.git` at any depth; not asked of pytest's runs, whose tests make repositories, nor of `change-pr-*`, which is a worktree of the kernel's own) or a mounted directory, whole, and both are named; everything else; the sizes of the largest are printed, so you can decide |

What pip leaves of a `git+https` install can hold a `.git`, and then it stays.

A link is neither followed nor removed, and neither is a plain file: it may be a lock that a run holds. What could not be freed is a warning, and the job keeps its result.

The temporary directory is the first of `TMPDIR`, `TEMP` and `TMP` that names a directory, else `/tmp`. When it lies in the
workspace, or the workspace lies in it, nothing in it is removed, and the log says so. When the docker in use is on
another machine, its images and its cache stay.

A CI log shows the largest entries only as sizes and counts, with the command that shows their names on the machine
itself, and the builders as a number. This holds for the preflight's list too.

**Several runners on one machine share its docker and its temporary directory.** Only the age keeps their work apart:
a job that runs now made its cache, its images and its files less than a day ago. So a single job that runs for more
than a day may lose what it has not touched since then. The daily prune of `disk-hygiene` stays yours to set up,
because it needs root.

On the launcher's container route the kernel cannot see the machine's temporary directory, so neither command says
anything about it but that. A runner takes that route only without a `python3`, or when `DELIVERY_ROUTE` asks for it.

**A generated workflow has both without a word from you**, when the job's runner kind says the disk survives it. The
cleanup is the job's last step and runs whatever the job's outcome:

```yaml
jobs:
  build:
    runner: { kind: self-hosted-debian, labels: <your-runner> }
```

`github-ubuntu` gets neither, because that machine is destroyed after every job and cannot have the
problem. A job that writes `runs-on:` itself gets neither either — that spelling says *the machine is
mine*, and the kernel has no table entry to reason from.

The preflight stands **after** the checkout, and that is a limit rather than a preference. It is one of the
product's own commands, and a command needs the checkout it lives in. A checkout is cheap; what the
preflight buys is every step after it.

### Can the kernel run a container at all (si#623)

```bash
./<product>.sh support runner docker-probe   # first, before the disk preflight
```

It runs the kernel's pinned busybox with `docker run --rm` from where the kernel uses docker: inside the
kernel container through the mounted socket on the container route, on the host on the venv route. Green
only when that container ran; `docker version` answering is not enough, because a daemon can answer and
still refuse the caller. On 2026-11-11 a runner update on ghr-8 left every docker call refused with
`permission denied ... /var/run/docker.sock` while the disk preflight stayed green.

On a runner kind that sets `DELIVERY_DOCKER_BOOTSTRAP: '1'` (si#1141) the preflight first gets a docker
**client** onto the machine: with root or passwordless sudo it installs the engine with Docker's pinned
install script, without either it fetches the pinned static client, which then needs the host's socket; that
client's directory is appended to `$GITHUB_PATH`, so a later step that is not the kernel's
(`docker/setup-qemu-action`) finds it too. A bootstrap that gets no client is red and says why - no network for
the download, a host that is not Linux; an install script that failed or a `systemctl` that could not start
the engine is warned about where it happens. The preflight does **not** fix daemon access: no service start,
group join or socket ACL before its probe. That self-fix is the gate's in the kernel's later docker steps, and
at the preflight it would turn green a socket that refuses the runner's process - the si#623 and si#87 case
this step exists to show. So a client with no daemon, or with a daemon that refuses it, gets the refusal below.
Without the flag a missing `docker` is red at once and names the flag.

Measured for si#1141 in a Debian 13 container with no docker: as root the engine installed, as uid 65534 the
static client arrived, and both ran the probe container with the host's socket mounted and were red naming the
unmounted socket without it. In a container the engine installs but does not start (no systemd), so there the
host's socket is still the only daemon; that the engine installed and started on a real self-hosted VM was not
measured.

A refusal prints docker's own line, then the facts it is diagnosed from: the uid, gid and groups the kernel
runs as, the socket's uid, gid and mode, the gids `--group-add` handed the kernel container (or `none` on
the venv route), and the way out - the docker group and a runner restart for a host runner, `0660` for a
socket no group can write, the launcher's `--group-add` for a container that did not get the socket's gid.

A generated workflow writes it into the same jobs as the disk pair, as their first step, when the job uses docker: one
of its own commands, or a `ci: prepare:` command it runs first, names an image, in `with: image:` or as an artifact (si#1437),
or a toolchain of the kernel's that runs in one (`toolchain:`, and `build:compile` with cmake or dotnet). Otherwise the file says why it is not there,
because the probe installs docker or turns red, and a job that needs none must meet neither. The kernel cannot see
what your own code does. If that starts a container, write the command under `support runner` yourself, and every
such job starts with it:

```yaml
docker-probe: { command: "runner:docker-preflight" }
```

### What a cancelled job left running (si#756)

A cancelled job does not stop every container it started. The kernel stops its containers on SIGINT and
SIGTERM, but the runner's SIGKILL a few seconds into a cancel reaches no handler, and on a machine that
survives the job the container runs on into the next job's checkout. firn measured a `gradle check`
container still running after the whole cancel sequence (si#409).

So **every generated job starts with a step that removes them**, ahead of its checkout. The product writes
nothing for it. It cannot be one of the product's commands, because it has to run before the checkout
those commands live in, so it is a short shell step the kernel writes into the file.

- **What it removes:** a container that carries `simplon.run=<product>`, the label the kernel puts on every
  container it starts, **and** has a bind mount inside this job's workspace. The runner runs one job at a
  time, so such a container is an orphan. A container of another checkout or of a developer's gate on the
  same daemon mounts something else and is left alone. A mount given through a symlink is not matched.
- **Where it runs:** `if: runner.environment != 'github-hosted' && runner.os != 'Windows'`. It does not
  matter whether the job names its machine with `runner:` or `runs-on:`: GitHub says at run time whether
  the machine outlives the job. A GitHub-hosted machine is destroyed after every job, so the step is
  skipped there. A runner too old to set `runner.environment` runs it.
- **What it says:** each orphan by name and image, then `N orphaned container(s) removed`, which is `0`
  on a clean machine. With no docker client yet, or a daemon `docker ps` cannot reach, it prints a
  warning and lets the job go on: the job's own first docker step meets the same daemon and says why.
  An orphan that is still there after `docker rm --force` **fails** the step, because it would be writing
  into this job's checkout. The step has a 5-minute limit.
- **What it runs (si#1140):** nothing from the workspace. Before the checkout the workspace still holds
  whatever the last job left in it, a pull request's included. So before it looks up `docker` or any other
  program, the step drops every `PATH` entry that is relative or that resolves, through links, into the
  workspace. The same holds for the reclaim step below. The static client the docker bootstrap fetches into
  `build/tools/bin` is therefore not run here. A machine whose only docker is that client gets the warning
  and no reap; install docker on the machine to have one.
- **What that does not close:** a job that runs as root on a persistent machine can write into the
  system's own `PATH` directories (`/usr/local/bin` and the like), and the next job's steps, these two
  included, run what it left there. Nor is a file in a system directory that is a link into the workspace
  resolved. Only a runner that gives each job a fresh machine, or that does not run jobs as root, closes
  that.

### What a root container left in the workspace (si#991)

Removing a container does not give its files back. A container that ran as root leaves root-owned files
in the workspace, and the next job's `actions/checkout` dies in its own cleanup with EACCES (netctl#478,
si#899). A product step after the checkout comes too late.

So **the step after the reap reclaims the workspace**, still ahead of the checkout, on the same jobs and
under the same `if:`. The product writes nothing for it.

- **When it acts:** only when `find "$GITHUB_WORKSPACE" ! -user "$(id -u)"` names a path. Then it runs
  `sudo -n chown -hR <uid>:<gid> "$GITHUB_WORKSPACE"`; `-h` changes a link, never what it points at.
- **What it says:** `nothing to reclaim` on a clean workspace; the first foreign path with its owner and
  `reclaimed` after a chown that left nothing foreign. Both are green.
- **When it fails:** foreign files and no passwordless sudo for the runner's user, or a path still foreign
  after the chown. It fails here and names the way out, rather than three steps later in the checkout. A
  workspace `find` cannot read fails too: that is not "nothing to reclaim". The step has a 5-minute limit.

### A fork's pull request on a machine that outlives the job (si#1139)

A `pull_request` run checks out the pull request's code. On a self-hosted runner that code runs on the
machine the repository's later pushes and releases run on, as the runner's user and beside its docker
daemon and caches. GitHub withholds the repository's secrets from a fork's run, but it does not withhold
that machine.

So in a workflow that `pull_request` starts, **every job refuses a fork's head before its checkout**, after
the reap and the reclaim. The product writes nothing for it.

- **Where it refuses:** `if: github.event_name == 'pull_request' &&
  github.event.pull_request.head.repo.full_name != github.repository && runner.environment != 'github-hosted'`.
  A deleted fork's head repository is null, which is not this repository either. A runner too old to set
  `runner.environment` refuses. The decision is the `if:`, so the step refuses on a Windows runner as well.
- **What it says:** the job goes red with an `::error::` that names the way out: a maintainer who has read
  the change pushes its head to a branch of this repository and opens the pull request from there.
- **What it lets through:** a pull request from a branch of this repository. Whoever can push a branch can
  change the workflow too, so refusing it would protect nothing. Jobs on GitHub-hosted runners run a fork's
  pull request as before. An ephemeral self-hosted runner is refused as well, because `runner.environment`
  cannot tell it apart, and there is no opt-out: the measured cost was 0 fork pull requests out of 576 in
  this repository, and none can run in the private ones, whose fork workflows are off.
- **What it does not guard:** a declared workflow on `pull_request_target` or `workflow_run` gets no fork
  step. The kernel's checkout takes the base commit there, but a product job that checks out the pull
  request's head itself on a self-hosted runner is not guarded.

### A public repository asks before it runs anything for a pull request from outside (si#1465)

The step above stands in the workflow file. GitHub's own setting stands outside it, and it decides whether a workflow runs at all
before a maintainer approved the run. GitHub's default asks only at a person's first contribution. simplon wants it to ask
every time:

| `support:fork-approval` | |
|---|---|
| checks | the setting is `all_external_contributors` ("Require approval for all external contributors") |
| `--force` | sets it |
| a private repository | green: it does not apply |
| the setting cannot be read | red, `NOT CHECKED`, with GitHub's words |

**Run it on your machine**, logged in with `gh` as an administrator of the repository. A workflow's own token can never read the
setting, so no workflow runs the check for you. A new repository starts with GitHub's default: run it once after you made one, or
made one public.

## Verifying it

```bash
docker system df          # before and after - `support runner disk-hygiene` prints both itself
df -h /var/lib/docker
systemctl list-timers simplon-docker-prune.timer
```

## Warning before it hurts, one level up

The preflight refuses at 15% free, which is late by design — it is the last line, not the first. The first
line belongs on the **host** that runs the containers, because a container cannot see the pool it is
quota'd out of: `df` inside it reports the quota, which is right for the preflight and useless for "which
of my machines is about to break".

`src/shell/ci-hosts/` in this repository carries that sweep as a shell script and a systemd timer for a
Proxmox host: it walks the runner containers with `pct`, reports any whose root filesystem is over 80%
used, and exits non-zero so that whatever already watches failed units is the alert channel. It is
deliberately **not** a simplon command and deliberately does **not** prune: a threshold that pages somebody
depends on who is on call, and a script that quietly repaired the symptom would hide a runner that fills up
every day from the person who needs to know it does.

## Refuse to start, and alert, when the runner cannot run a container

On 2026-11-11 a runner update on ghr-8 left the runner's user unable to use the docker socket. The runner
kept taking jobs, and each one went red about thirty steps in, on symptoms. `src/shell/ci-hosts/` carries the
host-side check for it (si#624). It runs **on the runner machine**, not on the Proxmox host, because the
question is what the runner's own user may do with that machine's socket. It is green only when a container
ran: `docker run --rm --network none` of the kernel's pinned busybox. A daemon that answers `docker version`
can still refuse the caller.

Two ways in, one script:

- **`runner-docker-check.conf`**, a drop-in for the runner's unit. Its `ExecStartPre=` runs the script with
  `--self` as the unit's `User=`, with the groups the runner is about to start with, so the unit refuses to
  start and `systemctl status` says why.
- **`runner-docker-check.timer`**, every 15 minutes, because the runner updates itself without restarting
  through systemd and `ExecStartPre=` never sees what an update changed. As root, it reads the credentials
  of every running `actions.runner.*` unit's main process from `/proc/<pid>/status` - the groups the
  process has now, not what `/etc/group` says, since a group is inherited at process start - and runs the
  container with exactly those. A failed `runner-docker-check.service` is the alert, as with
  `runner-disk-alert`. No running runner unit is also a failure: nothing was checked, and that is not a
  healthy machine.

A refusal prints docker's own line, who was checked (uid, gid, groups), the socket's owner, group and mode,
and the way out: the socket's group for the runner's user and a restart of the runner, or `SocketMode=0660`
for a socket no group can write.

Install, on the runner machine, as root:

```bash
install -m 0755 src/shell/ci-hosts/runner-docker-check.sh /usr/local/sbin/
unit=$(systemctl list-units --type=service --no-legend --plain 'actions.runner.*' | awk '{ print $1 }')
mkdir -p "/etc/systemd/system/$unit.d"
install -m 0644 src/shell/ci-hosts/runner-docker-check.conf "/etc/systemd/system/$unit.d/"
install -m 0644 src/shell/ci-hosts/runner-docker-check.service src/shell/ci-hosts/runner-docker-check.timer \
    /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now runner-docker-check.timer
```

`unit` must name exactly one unit; on a machine with several runners, install the drop-in once per unit.

Verify:

```bash
systemctl cat "$unit" | grep ExecStartPre      # the drop-in is read
systemctl restart "$unit"; systemctl status "$unit"    # active, and the journal shows `ok ... ran a container`
systemctl start runner-docker-check.service; systemctl status runner-docker-check.service
systemctl list-timers runner-docker-check.timer
```

To see it red without touching the runner, run the check as a user without the socket's group:

```bash
setpriv --reuid 65534 --regid 65534 --clear-groups /usr/local/sbin/runner-docker-check.sh --self; echo rc=$?
```

It prints `ALERT ... could not run a container`, docker's `permission denied`, the socket line and the way
out, and `rc=1`.

## GitHub-hosted macOS and Windows: nothing to prepare, and what was measured instead (si#686)

The `github-macos-arm64` and `github-windows-x64` runner kinds are thrown away after the job, so none of the
commands above applies to them; what a native build needs, it fetches pinned in the job
([`build:compile` with `toolchains:`](../manifest/#a-binary-compiled-from-your-source-for-the-hosts-platform)).
Nor do the commands `ci: prepare:` names: a job on either kind runs none of them, in release.yml and in the
aggregate's own CI file alike (si#1247). They run on the labels of
the `macos-arm64` and `windows-x64` platform cells, **`macos-latest` and `windows-latest`** (Marco, 2026-12-15).
What those labels pointed at when the kinds were added (actions/runner-images README and image release notes,
2026-12-07 images):

| label | image | Python | bash | docker | MSVC |
|---|---|---|---|---|---|
| `macos-latest` (= `macos-26`, arm64) | macos-26-arm64 20261207.0551.1 | 3.15.2 | 3.2 | none | - |
| `windows-latest` (= `windows-2025`) | windows-2025-vs2026 20261207.335.1 | 3.12.10 | 5.3 (Git) | 29.7.2, Windows containers only | Visual Studio Enterprise 2026 18.12, `VC.Tools.x86.x64` |

These are the images' own release notes, read, not a run: no job of this kernel has run on either machine
yet.

- **The labels move with GitHub's images.** When GitHub points `macos-latest` or `windows-latest` at a new OS,
  the next release builds on it, and nothing announces that to the release: a new compiler, Python or bash
  can change a binary, or break the build, between two releases with no change in the product. The release
  notes do not say which image built a binary; the job log does. **What catches an image that is not the
  cell's architecture** - a `macos-latest` that is not arm64 - is the check at the head of every job on a
  cell, which compares `uname -m` with the cell's `arch` and fails the job before anything is built. Nothing
  catches a new OS of the same architecture: the smoke run (`test:host-file`) is what has to fail then.
- **`macos-14` is retired.** runner-images removed it from its documentation on 2026-11-27 (#15417); its
  last image update was 2026-08-31.
- **Visual Studio 2026 moved `vcvarsall.bat`.** `setup-graalvm` failed to find it on `windows-latest` until
  it added the `18\*` paths (its issue #218); `build:compile` asks `vswhere` for the installation instead of
  guessing a path, and runs without when there is none, saying so.
- **No Linux docker on either**, so jobs on these kinds run the launcher on the venv route
  (`DELIVERY_ROUTE=venv`), and a command that needs a container cannot run there.
- **The minutes are billed**, at a multiple of Linux minutes: run them at a release and on one CI cadence, not
  per push.

### A Windows checkout: CRLF and long paths (si#1250)

Every derived job on a Windows machine configures git in bash right before `actions/checkout`:
`core.autocrlf=true` and `core.longpaths=true`. A job on `github-windows-x64` gets the step outright; a
`ci: platforms:` job with a `windows-x64` cell gets it with `if: runner.os == 'Windows'`, so its other cells
check out as before. Nothing in the manifest names it.

- **`core.longpaths`** is the change: Git for Windows refuses a path past 260 characters without it, whatever
  the OS allows (the image sets `LongPathsEnabled` in the registry, which git does not read).
- **`core.autocrlf=true` states what the image already does, and that is inferred, not measured.** The
  runner image installs Git for Windows silently without a line-ending option (actions/runner-images,
  `Install-Git.ps1`), and the installer's default is "Checkout Windows-style, commit Unix-style", which sets
  `core.autocrlf=true` system-wide (git-for-windows/build-extra, `installer/install.iss`). Both read
  2026-12-17; no job of this kernel has run on a Windows runner yet. Stated in the job, the checkout's bytes
  no longer hang on how a future image installs git.
- **What it means for a byte-for-byte comparison:** a text file is CRLF in a Windows checkout. A tree that
  `test:host-file`'s `expected:` compares is marked `-text` in the product's `.gitattributes`, so no checkout
  converts it; the comparison itself never folds line endings, and names a file that differs only in them.
- **Reopened when** a product needs `core.autocrlf` false or `input` on Windows: then the product names it,
  rather than the kernel deciding for every Windows checkout.

The release job needs the host jobs, so a release whose macOS or Windows job does not succeed - failed,
cancelled, or never started because GitHub serves no machine for its label - does not publish. What GitHub
shows for a label it no longer serves (a queued job or a failed one) was not measured.
