---
title: "What `init` wrote"
weight: 2
---

[Getting started](../getting-started/) is the shortest path from nothing to a running command. This page
is the rest of what `simplon init` put in your tree: the rules behind the product name, the ignore
block, the starter manifest read line by line, shell completion, and where a body of your own goes.

## The name, in full

Inside a git repository that is already named after the product, the name is **optional** and there is
nothing left to type:

    simplon init

It is read from the repository: the `origin` remote's repository name, or the working tree's root
directory name when there is no remote yet. The remote wins because it is the half that survives a clone
into a differently named folder, and the run prints which of the two it used.

The argument still wins whenever it is given, and that is the point of having one. A repository can be
called `tooling`, or hold two products at once; a directory is named for where it sits, not for what it
is.

A repository whose name cannot *be* a product name is refused rather than repaired. `Ops Tools` and
`my.ctl` would become a launcher filename, a manifest filename and a `<PRODUCT>_ENV`
variable, so a quietly mangled one is wrong in three places at once - the message names the argument that
fixes it. In a plain directory with no `.git` there is nothing to read, and `init` says so rather than
failing further down.

{{< callout type="warning" >}}
**The name also decides the directory.** With the name *given* and no `--dir`, the skeleton lands in a
**new `./myctl/` subdirectory** - pass `--dir .` whenever the repository *is* the product. With the name
*read from the repository*, the repository already is the product, so the skeleton lands at its **root**.
`--dir` overrides both.
{{< /callout >}}

With `--start`, or where `init` asks, the folder must be the root of a git repository or lie outside of one: a folder further down in a repository is refused.

## Why the first command comes from outside

A fresh product has a chicken-and-egg problem: it has no virtual environment, so it has no Simplon to
write its launcher with. [The one-line installer](../getting-started/#1-install) breaks it once, from outside; `pipx run
simplon init`, or installing Simplon into any environment and running `simplon init myctl --dir .` inside the product
repository, does the same thing. After that the generated launcher carries itself, and a later `simplon init` refreshes it.

## Packaging

The runtime dependencies are declared as ranges rather than exact pins, on purpose: a published
package's pins become its consumers' pins, and exact versions belong in a product's own
`requirements.txt`.

One extra exists: `pip install simplon[typecheck]` adds mypy, which the `test:typecheck-python` gate
runs. A product that never declares that command does not need it, which is why it is an extra and not a
dependency.

## The orchestrator block is a parameter

The block - the directory holding `.venv`, `requirements.txt`, `tests/unit/` and whatever Python the product has - is a parameter, not a
decree. `src/python/orchestrator` is the default for a fresh `init`: under the directory template the
block is the python project (si#936). `deploy/provision/orchestrator` is the shape before the template,
which existing products keep. A product that owns its root can move the whole block with `--orch-dir`.

The value must be a plain relative path under the target; an absolute one, or one containing `..`, is
refused rather than scaffolded somewhere unexpected. Both launchers derive their virtual environment,
their requirements file and their `PYTHONPATH` from that single variable, so the block moves in one
piece and nothing needs a hand-edit.

Pass the same flag on a later `--force` run. `--force` writes the files that are missing and leaves the
ones that are exactly as the scaffold writes them. If any existing file differs, a hand-edited launcher
included, it refuses, names each one and writes nothing (si#506).

## Taking the launchers of a new kernel

A kernel release can change the launchers. `--force` does not take them: once your manifest or
`requirements.txt` has grown, they differ from the scaffold, and `--force` refuses (si#506). To take only
the launchers, run this at the product root after the pin is bumped:

```sh
simplon init --dir . --launchers-only
```

It rewrites `<product>.sh` and `<product>.cmd` and touches nothing else (si#407). The block dir is read
off the `LAUNCH_ORCH_DIR=` line of the existing `<product>.sh`, so a product on a layout other than the
default needs no `--orch-dir`. To move the block, move the folder with `git mv` and pass `--orch-dir <new>` once
(si#1366): the launchers follow a block whose `requirements.txt` is at the new place and gone from the old one.
Otherwise an `--orch-dir` that contradicts the line is refused, and so is a launcher that carries no such line. Each file is reported as `unchanged`, `replaced` or `written`. A hand edit to
a launcher is lost. A last line says what both launchers run: `simplon.cli.product`, or the product's own
package (next section).

It also reads `<product>.yaml` for the one thing the launchers carry from it: the union of the variable
names its commands list under `env: pass:`, and the names a `deploy:up`/`deploy:down`/`deploy:carrier`
command reads off its carriers and environments and a `build:fetch` off its entry's `token_from:`, which the container
route forwards by name (si#467, si#492, si#810, si#812, si#1057, see
[the manifest](../manifest/#a-commands-env-pass---the-variables-that-cross-to-its-toolchain)). Run it
again after editing one of those lists, a carrier or an environment. On the container route the kernel refuses a launcher whose list no longer matches.

`./<product>.sh support launchers` does the same through the launcher, and writes the file of the next section, too.

## The Python packages, by checksum

`requirements.txt` says which simplon you want and which packages of your own. `requirements.lock` beside it says what
is installed: every package below them with its version and its sha256 (si#1403). `simplon init` writes both (si#1459). From then on you
edit the first and the kernel writes the second:

```sh
./<product>.sh support launchers
```

Run it after every change to `requirements.txt`, a new simplon pin or a package of your own alike, and commit both files. It takes about a
minute, because pip is asked for six platforms (Linux, macOS and Windows, each on x86-64 and ARM) with Python 3.11 to
3.15. A lock that still fits is left alone, without the network. To take newer versions of everything below your pins, delete
the lock and run the command.

**What the launcher does with it**, on both routes, whenever it has something to install:

- **It installs exactly what the lock names**, into an empty environment: when the lock is new or changed, the venv is made again,
  which takes some seconds, and a package the lock no longer names is gone. When only the files are newer, after a `git switch`
  and back or with a venv from a cache, it is kept, and no network is needed. A package of the checkout (`./libs/own`) is then installed again, since its code may be
  another. On the container route that is
  `build/container/python`. What the kernel image brings itself stays there under it: a package it has in the version the lock names is taken
  from the image and not loaded, so its checksum is the image's and not the lock's.
- **It checks each package it loads.** One package with other bytes, from PyPI, from a `PIP_INDEX_URL` or from the
  [network's package server](../manifest/#nexus-on-a-carrier---the-networks-package-server), stops the run, and none of them is installed. pip
  names the package and both checksums. Do not write the lock again to get past that: find out first where those bytes come from.
- **A `requirements.txt` that changed without its lock installs nothing**, and the launcher names the command above. So a bot
  that only moves the pin gets a red build and not packages nobody looked at. That command alone still runs then, with packages installed by
  version, since it is what writes the lock. The next command installs again, by checksum. A comment or an empty line is no change.
- **Without a lock it installs by version**, and says so in one line when it installs. A new product has none when `init` could
  not learn the checksum of simplon itself, because PyPI did not answer or because that simplon is no release; `init` says which.
- **Where Python brings no pip**, as Debian's does, and apt cannot install it, the launcher on Linux and macOS loads one pip and
  checks it, too.

An index in `requirements.txt` whose address holds a login or a query is not locked, since the lock would repeat it. Name the login
as `${NAME}` there (`https://bot:${NAME}@...`), which pip reads from the environment.

Two launchers started at once in one checkout, when an install is due, can get in each other's way, and one of them then fails with
an error; the next run is right.

`support launchers --check` is red when the lock does not fit, and so is `test generated` when the manifest names the file:

```yaml
generated:
  python-lock: { path: src/python/orchestrator/requirements.lock, by: support launchers }
```

What to know:

- **Wheels only.** pip checks a source package, too, but loads the tools that build it without any checksum. A package that has no
  wheel at all, a `git+https://` line or a direct address leaves a product without a lock, and the command says which line it was.
- **A name no index lists a file of** is an error and changes nothing: it is misspelled, or what answered was no package index, such as
  a login page. Two indexes that list one file with different checksums leave a product without a lock.
- **A platform that lacks a wheel is left out**, and the head of the lock names it. simplon itself has one: Windows on ARM with Python 3.11,
  for which PyYAML has no wheel. Take a newer Python there.
- **A tree of the checkout** (`-e .`) has no checksum. Its files are in the checkout; what it needs to run and to be built is in the lock.
- **The checksums come from the index pip asks**: PyPI, or your `PIP_INDEX_URL`. `DELIVERY_NEXUS_URL` is not asked for them.
- **The venvs of the test suites** (`test:suite`) go on installing by version.

## A product with a package of its own

`simplon init` wrote five Python modules into every product until si#671: `orchestrator/__init__.py`,
`__main__.py`, `cli.py`, `paths.py` and `environments.py`. All they held can be derived from the product's
name and its manifest, so the kernel's own entry point, `python -m simplon.cli.product`, holds it now. The
root help is `Build, test, release, deploy and monitor <product>.`

A product that has the package keeps it, and keeps running it, unchanged. **The render decides, and the
launcher says so**: `LAUNCH_MODULE` is `orchestrator` when `orchestrator/__main__.py` stands in the block, and
`simplon.cli.product` when it does not. Nothing is decided at run time, so a package that is missing or does not
import stays a failure and never becomes a product without one.

To give the package up:

1. Bump the `simplon` pin in `requirements.txt` to a kernel that has the module, and `deploy/image/image.pin`
   with it if the product has a container route.
2. Delete the five modules. Keep a module an `impl:` names, and move into it what it used from the five:
   `context.current()` (from `simplon.manifest`) is the product's root and manifest.
3. Run `simplon init <product> --dir . --launchers-only`, and `./<product>.sh support launchers` for the lock.

A product **needs** the package for what no manifest line says: an alias map for retired command words,
commands assembled outside the manifest, a gate before dispatch. A deployment backend of its own is not one of
them. The kernel imports every module an `impl:` names before it dispatches a command, so that module registers
it at its top level:

```python
from simplon.adapters import backend

backend.register({"local": LocalBackend()})
```

## Two routes, one CLI

The launcher runs the kernel either as Python in a virtual environment on this host or as a container,
and the user chooses with `DELIVERY_ROUTE`. The default is `auto`, which takes the venv when there is a
`python3` and the container when there is not - so a machine with bash and docker runs your product, and
a machine with a python behaves exactly as it always did.

The container route runs the published kernel image with your checkout bind-mounted at `/src` and the
host's docker socket handed in, so the kernel can still start the toolchain containers your commands are
made of. Which image is a fifth parameter, `LAUNCH_IMAGE_PIN`, pointing at `deploy/image/image.pin` - a
plain line, because bash has to know the reference before any Python exists to read your manifest with. A
checkout with no such file, or one whose file carries no reference, has no container route and is told so
by name. `simplon init --image-pin <image>` writes the file with the image you name, which has to be of the version it pins, and [the one-line
installer](../getting-started/#1-install) does so on a machine without Python (si#1458). From then on the two pins move together.

Two things stay yours on that route. The image carries the KERNEL and nothing of any product, so your
`requirements.txt` is still installed - into `build/container/python`, not into the venv, because the two
routes' interpreters differ and a venv built by one is a broken interpreter link to the other. The launcher
installs it again when `image.pin` names another image (si#1429), since that one may hold other packages or
another Python; an image built again under the same name is not noticed. And the
route needs a real checkout: a linked git worktree's `.git` is a file naming a directory outside the
mount, so git inside the container would see no repository, and the launcher refuses rather than let the
release-notes guard and `release tag` fail one at a time.

One host directory besides the tree is mounted: the download cache `build:fetch` keeps verified files in
(si#600). The launcher resolves it the way the kernel does (`DELIVERY_DIST_CACHE`, else
`$RUNNER_TOOL_CACHE/simplon/dist`, else `${XDG_CACHE_HOME:-~/.cache}/simplon/dist`), creates it, mounts it
at `/cache/dist` and tells the kernel that path. `DELIVERY_DIST_CACHE=off` mounts nothing. A directory the
launcher cannot create is a warning on stderr and the cache is off for that run; the run itself goes on.

The two routes are held to producing the same verdict, the same exit code, the same files on disk and the
same log. There is one difference a user sees and it is this: on the container route the kernel names
paths as the container sees them, so a log line reads `/src/build/logs/...` where the venv route writes
your checkout's own path. And there is one thing the route cannot do: hand a sibling container a
directory OUTSIDE your tree, because the tree is the only thing mounted from the host. That refuses by
name; it never mounts an empty directory and calls it green.

## The `.gitignore`, and what it does not claim

The kernel writes into your tree, so `init` writes the rules for what it writes. Without them the first
`build deps` followed by `git status` offers you an 80 MB commit: the python profile installs pytest and
mypy into the bind mount, because a `--user` container may write nothing else. And it arrives earlier
than that - the launcher puts the block on `PYTHONPATH` and the kernel imports every module an `impl:` names,
so with the first body of your own `./myctl.sh help` leaves a `__pycache__/` behind.

The block is **appended once and never rewritten**. If your repository already has a `.gitignore` - which
it usually does, since `init` lands at the repository root - your file keeps every byte and the block goes
at the end; if the block's marker line is already there, the file is not touched at all, and `--force`
does not change that. So edit it, reorder it, delete half of it: the next `init` leaves your version
alone. The trade is that a stale block is never refreshed, which is the right way round for a file you
own rather than the kernel.

What it carries, and why each line is shaped the way it is:

    /.simplon-toolchain/    the python profile's user base (80 MB)
    /build/                 every build output the kernel names: logs, the run transcript, the fetched
                            tool binaries, the hugo cache, docToolchain, dotnet's home, the nupkgs
    /.gradle/               gradle's project-local state, written by `build:documents`
    /tests/reports/         a gate's allure run, its junit xml and its verdict stamp
    allure-results/         ... the two of those whose names hold wherever `reports:` points
    allure-report/
    .venv/                  the launcher's host venv, and that of an entry of `suites:`
    __pycache__/            python's, wherever the kernel imported something

The first four are anchored to the product root with a leading `/` because that is the only place the
kernel writes them - and because `build/` without it would also hide a target directory named `build`,
into which `build cmake-files` generates a `CMakeLists.txt` that is meant to be **committed**.

The last three cannot be anchored, and `.venv/` is the one to know about: unanchored, that single line
covers the launcher's venv wherever `--orch-dir` puts it **and** a test gate's `suite:` venv, on any host
python. It is there because a venv self-ignores only from CPython 3.13 on, where `EnvBuilder` gained
`scm_ignore_files` - measured, `python:3.12.14` writes no `.gitignore` into a fresh venv and
`python:3.13.15` writes one holding `*`. The block was first written without that line, passed on a 3.13
developer machine and failed in CI on 3.12; CI was right, because `myctl.sh` is written to survive a bare
host and pins no host python at all.

Three things are deliberately absent:

- **`.pytest_cache` and `.mypy_cache`.** Both tools write their own `.gitignore` holding `*` into the
  directory they create, so git already cannot see them - unlike a venv, unconditionally. A rule here
  would read as though it were doing work git was already doing.
- **What the kernel generates to be committed**: the CMake files, the solution and its projects,
  `nuget.config`, `deploy/completions/myctl.bash`, `.github/workflows/*.yml` and the generated CLI
  module. They land among your sources and carry a `DO NOT EDIT` header, not an ignore rule.
- **Paths only your manifest knows.** `build:site` writes to the `output` you declare and reads the
  `source` you declare, where hugo leaves a `resources/` cache; `build:cli-reference` writes the page you name.
  None of those keys has a default - the kernel refuses the section rather than guessing - so a scaffolder
  running before any of them exists cannot write their lines either. Those are yours.

## The starter manifest, line by line

Stripped of its comments, `myctl.yaml` is this:

```yaml
product: myctl
words: 2

commands:
  build:   { impl: "simplon.cli.placeholder:build",   help: "Build the product artefacts (placeholder)." }
  check:   { impl: "simplon.cli.placeholder:check",   help: "Verify the artefacts (placeholder)." }
  up:      { impl: "simplon.cli.placeholder:up",      help: "Deploy the product to the target environment (placeholder)." }
  down:    { impl: "simplon.cli.placeholder:down",    help: "Tear the deployment down (placeholder)." }
  status:  { impl: "simplon.cli.placeholder:status",  help: "Report what is running in the target environment (placeholder)." }

ci:
  build:
    tasks:
      build: { command: build }
  test:
    tasks:
      check: { command: check }
  release:
    tasks:
      tag: { command: "release:tag" }
cd:
  default: dev
  environments:
    dev: { backend: local, description: "Local development environment (the default)." }
  deploy:
    tasks:
      up:   { command: up }
      down: { command: down }
      all:
        help: "Run build then deploy up end to end (the build->up dependency plan)."
        depends_on: [build, up]
        stop_on_failure: false
  monitor:
    tasks:
      status: { command: status }
support:
  tasks:
    install: { command: "support:install" }
```

**All five phases of the loop are there, plus `support`** - `build`, `test`, `release`, `deploy`,
`monitor` - and that is on purpose. The groups are not this manifest's invention: the kernel's catalogue
declares them, every Simplon product hangs its commands off the same six, and a group name the catalogue
does not declare is refused at load. A scaffold that showed two of them would teach you two ribs of a
corset you are going to be wearing anyway. Each starts with one command so you can run it today; grow a
phase by adding to its `tasks:` list.

Two kinds of section, and the split is the model:

- **`commands:`** holds the **bodies**, each written down once as a `module:function`. These five are the kernel's
  placeholders, to be replaced.
- **`ci:`**, **`cd:`** and **`support:`** hold the **placements**: the integration phases, the delivery
  phases beside the environments they run in, and the host tooling beside the loop. The area never
  appears on the command line - `myctl test check`, not `myctl ci test check`. A task is an *instance* of a command, so it names one with
  `command:` and never writes an `impl:` of its own. That is what lets the same body sit at two tasks
  with different pinned values - `test price` and `test shop-system` over one `test:suite` - without being
  copied.

Six tasks, and each is a live example of a different shape:

- **`build`** is a single-member group whose member shares the group's name. Simplon collapses that to
  one flat top-level command, so you type `myctl build`, not `myctl build build`.
- **`up`**, **`down`** and **`status`** sit in env-first groups. They take a target environment as the
  outer token: `myctl dev deploy up`. They are env-first because they stand under `cd:`, which is the
  catalogue's statement, not a second list in your manifest.
- **`tag`** and **`install`** name a **catalogue coordinate** - `command: "release:tag"`, with a colon. The
  body lives in the kernel; the line only says where the task sits in your tree. A `command:` without a
  colon names one of your own commands above.
- **`all`** names no command at all - only `depends_on: [build, up]`. That is an **aggregate**: the kernel
  plans its dependencies and runs each as a step. It is a working example rather than a dead
  placeholder, which matters, because the aggregate is the shape people get wrong first.

## Make TAB work

One more command on day one, and it is the one nobody thinks to look for:

    ./myctl.sh support completion
    echo "source $PWD/deploy/completions/myctl.bash" >> ~/.bashrc

That writes `deploy/completions/myctl.bash` - the whole command tree as a shell function - and the second line
is what makes it do anything: a generated completion nobody sources completes nothing. Open a new shell
and `./myctl.sh support git <TAB>` answers from the manifest. In zsh the same file works after
`autoload -U +X bashcompinit && bashcompinit`.

**Commit the file.** It is generated from `myctl.yaml`, so it is a second description of the command
tree, and a second description drifts: run `./myctl.sh support completion --check` in CI, which exits 1
when a command has been added and the completion does not know it.

Why a file rather than the completion Typer ships: Typer's runs the program on every TAB. Measured on
this kernel's own CLI, a start costs 340-360 ms and one call of the generated function costs 0.16 ms.
The file is registered on `myctl.sh` and that is deliberate - bash falls back to the part of a command
word after the final slash, so the same registration answers for `./myctl.sh` and for an absolute path.

## Growing it

**`myctl.yaml`** says what commands exist, what they are called, which group they live in, what their
options are named, which ones take an environment, what depends on what. Most phases need no Python: a
command names a kernel coordinate (`command: "build:image"`) and the manifest holds its data.

**A body of your own** is a module-level function in a module under the block, `src/python/orchestrator/`, which
the launcher puts on `PYTHONPATH`. Put `def build() -> int` into `src/python/orchestrator/bodies.py` and write
`impl: "bodies:build"` in the `commands:` block: import this module, get the attribute named after the colon.

Everything else - the sub-application per group, the flat aliases, the help panels, the option types and
defaults, the environment gate - is assembled from the manifest by the kernel. That is why the next
chapter is about the manifest and not about a plugin API.

Ready for real work? [The manifest](../manifest/) is where every command you add is declared, and
[Worked examples](../../what/examples/) shows the loop on real products.
