---
title: "Getting started"
weight: 1
aliases:
  - "/using/getting-started/"
---

One line in the git repository of your product, and one command to try it. Everything else `init` wrote is on
[What `init` wrote](../what-init-wrote/).

## 1. Install

In the git repository of the product, which may be empty:

{{< install >}}

The line sets up the repository as `simplon init` does and ends with the command to type next. It needs git, and Python
3.11 or newer or docker. Without `--ask` it asks nothing, and it needs no administrator and changes nothing outside the repository, except that on a machine without Python simplon's image stays in docker. What is missing on
the machine it names, with the way to get it, and installs none of it. A repository that is a simplon product already is left as it is.

**A name, or another option of `simplon init`**, goes at the end:

```sh
curl -fsSL https://marcozwyssig.github.io/simplon/install.sh | sh -s -- myctl --dir .
```

```text
& ([scriptblock]::Create((irm https://marcozwyssig.github.io/simplon/install.ps1))) myctl --dir .
```

**To be asked**, put `--ask` there. The questions then come from the terminal, though the script comes through the pipe:

```sh
curl -fsSL https://marcozwyssig.github.io/simplon/install.sh | sh -s -- --ask
```

```text
& ([scriptblock]::Create((irm https://marcozwyssig.github.io/simplon/install.ps1))) --ask
```

What there is to ask is in [An application instead of an empty product](#an-application-instead-of-an-empty-product). Without a terminal, in CI for
example, `--ask` is refused and nothing is written.

### Read the script first

It is one short file. Load it, read it, and run the file you read:

```sh
curl -fsSL https://marcozwyssig.github.io/simplon/install.sh -o install.sh
less install.sh
sh install.sh && rm install.sh
```

```text
irm https://marcozwyssig.github.io/simplon/install.ps1 -OutFile install.ps1
Get-Content install.ps1 | more
Get-Content -Raw install.ps1 | iex
Remove-Item install.ps1
```

The last form for PowerShell runs what you read as text, so it needs no other execution policy, and the script changes none.

**What it holds itself to.** simplon's release writes the script, with the version it released and the checksum of that wheel. With
Python the script installs simplon into a temporary folder, which it removes at the end, and pip takes only files with
the checksum: the script's for simplon, and for everything simplon needs the ones simplon carries. Without Python it
runs `simplon init` in the published image of the same version, by its digest, which `deploy/image/image.pin` then names too; that image stays,
because the launcher runs in it. pip is the one Python brings; where `python3` on Linux or macOS brings none, the script loads one pip and checks it, too.
A script that arrived only in part does nothing.

**The launcher of the new product** goes by the same checksums from its first run on: `init` writes them into the product's
[lock](../what-init-wrote/#the-python-packages-by-checksum). Commit it with the rest. After a change to `requirements.txt`, a package of
your own for example, run `./myctl.sh support launchers`, which writes it again.

**Tested** with Python on Linux, macOS and Windows, there with PowerShell 5.1 and 7, and with docker on Linux. Answering questions with `--ask` is tested on Linux, in sh and in PowerShell 7.

**Behind a proxy** it goes the way pip and docker go: `HTTPS_PROXY`, `PIP_INDEX_URL`, and docker's own settings.
`DELIVERY_ROUTE=container` or `DELIVERY_ROUTE=venv` in front chooses between docker and Python, as it does for the launcher.

**An old Windows** whose PowerShell offers only TLS 1.0 cannot load the line. Type
`[Net.ServicePointManager]::SecurityProtocol = 'Tls12'` first.

**During a release** the line installs the version before until the website is new. For some minutes after that, docker may not
find the new image yet; the script then says so, writes nothing, and works a little later.

### Other ways

With pipx, or with `pip install simplon` in any environment:

    pipx run simplon init myctl --dir .

With Homebrew, on macOS and Linux:

    brew install marcozwyssig/public/simplon
    simplon init myctl --dir .

These ask PyPI for the checksum of simplon itself, which the lock needs. Where PyPI does not answer, `init` writes the product without
a lock and says so, and `./myctl.sh support launchers` writes it later.

## 2. The name

Inside a git repository already named after the product the name is **optional** - plain
`simplon init` reads it from the `origin` remote's repository name, or from the working tree's root
directory when there is no remote yet.

{{< callout type="warning" >}}
**The name also decides the directory.** With the name *given* and no `--dir`, the skeleton lands in a
**new `./myctl/` subdirectory** - pass `--dir .` whenever the repository *is* the product. With the name
*read from the repository*, the repository already is the product, so the skeleton lands at its **root**.
`--dir` overrides both.
{{< /callout >}}

With `--start`, or where `init` asks, the folder must be the root of a git repository or lie outside of one: a folder further down in a repository is refused.

## 3. What landed

    myctl.sh                                               the entry point (bash)
    myctl.cmd                                              the same entry point for cmd.exe
    myctl.yaml                                             the starter manifest
    .gitignore                                             what the kernel writes into your tree
    src/python/orchestrator/requirements.txt               the host-venv deps, kernel pinned by version
    src/python/orchestrator/tests/unit/.gitkeep            the project's unit-test level
    tests/README.md                                        what belongs in tests/, and how to move it
    tests/acceptance/.gitkeep                              keeps the acceptance level in git
    tests/system/.gitkeep                                  keeps the system level in git
    src/README.md                                          the src/<technology>/<project> template

The starter manifest turns on two host toolchains, `toolchains: [claude, gh]` (si#525). The first run's
setup installs simplon's Claude Code plugin set, and `./myctl.sh support claude md` writes a `CLAUDE.md`
with the central working agreements and a region of your own. Remove `claude` from the list to turn
that off.

Ten files, none of them Python, and one is yours to edit day to day: `myctl.yaml`. The kernel runs the
product from it; a body of your own is a module you add when you need one ([Growing
it](../what-init-wrote/#growing-it)). Beside the ten stands `src/python/orchestrator/requirements.lock`, the
checksums of the Python packages, unless `init` said that it could not write it; and with docker and no Python
`deploy/image/image.pin`, which names the kernel's image. The orchestrator block is a parameter rather than a decree - a product that owns its repository root writes
`simplon init myctl --dir . --orch-dir orchestrator` instead, and [What `init`
wrote](../what-init-wrote/#the-orchestrator-block-is-a-parameter) says what moves with it.

### An application instead of an empty product

`simplon init <name> --start <image>` makes a whole application: an image holds the questions and makes the files, and simplon adds the launchers, runs the
commands that finish the product, and stages the result in git without a commit. It needs git, docker, and Python 3.11 or newer.

**simplon names one such image**, cleon-firn. It is private: you need a GitHub login that may read it, and `docker login ghcr.io`. It is built for amd64 only. At a
terminal a plain `simplon init` asks first whether you want the empty product, which Enter takes, or this application. Elsewhere it makes the empty product and asks nothing.
Written out, or with an image of your own:

    simplon init myctl --start cleon-firn
    simplon init myctl --start registry.example/starter:1

At a terminal it asks what no option answers, shows the answers and asks before it makes anything. Enter takes what stands in brackets, and Ctrl-C leaves the
folder as it was. Elsewhere the options answer, and a missing answer is named:

    simplon init --start registry.example/starter:1 --questions
    simplon init myctl --start registry.example/starter:1 --answer title="My product"

The last lines of a run hold the command that makes the same product again. A folder with a file of the same name, or with a product already, is refused before the
image is loaded.

**What simplon holds itself to.** The questions and the files come from the image. It runs without network, without access to your files and without privileges. Before
anything reaches your folder, simplon checks what came out. Your folder is changed once, at the end, or not at all. Finishing the product runs commands the new
product declares, on your machine, as its launcher will do later. So use `--start` with an image of somebody you trust.

## 4. Run it

    ./myctl.sh help

The launcher provisions its own virtual environment on first use and installs the pinned kernel from
PyPI. Nothing is vendored, and there is no submodule to initialise. On a bare host it goes further than
that: it checks that `python3` can actually *create* a virtual environment (Debian and Ubuntu ship one
that cannot, because `ensurepip` lives in a separate package) and installs the interpreter-matched
package where it can do so without a prompt. That is not politeness - it is what keeps an ephemeral CI
runner green, since such a runner heals itself on every job rather than depending on a manual install
that died with the last container.

What comes back is the assembled CLI, in two panels:

```text
╭─ Commands ───────────────────────────────────────────────────────────────────╮
│ build    Build the product artefacts (placeholder)                           │
│ release  Publish the artefacts                                               │
│ support  Check and set up the host and its tooling                           │
│ test     Verify the artefacts                                                │
╰──────────────────────────────────────────────────────────────────────────────╯
╭─ Per environment ────────────────────────────────────────────────────────────╮
│ deploy   Put the artefacts into an environment                               │
│ monitor  Watch what runs in an environment                                   │
╰──────────────────────────────────────────────────────────────────────────────╯
```

Nobody wrote those panels, and nobody listed the groups in them either. They are the catalogue's own
`env_first:` rendered: the groups that take an environment and the groups that refuse one, told apart in
the help because they are told apart in the dispatch. `./myctl.sh deploy --help` says how an environment is
named: `myctl <env> deploy <cmd>`, `dev` by default. `support` has more under it than your manifest
asked for - `support git commit`, `support tasks catalogue` - because the catalogue places those in
every product; try `./myctl.sh support tasks catalogue` to see the whole coordinate space.

Now run something:

```text
$ ./myctl.sh build
[14:48:58] ERR myctl: build is still the scaffold's placeholder and did nothing - say what it runs under `commands: build:` in myctl.yaml
$ echo $?
1
```

It fails, and on purpose. A body that did nothing and exited 0 would make the whole pipeline green
before it does anything at all, so every placeholder says which line of the manifest names it and exits non-zero
until that line names something else.

And try to run it against an environment:

```text
$ ./myctl.sh dev build
[14:48:59] ERR 'build' is environment-agnostic and takes no env prefix; run './myctl.sh build'
$ echo $?
1
```

That refusal is worth a second look on day one. `build` produces an artefact; an artefact built "for
dev" is either a lie or a different artefact, and both are worth failing over. The manifest said which
groups take an environment, so the dispatch can say no - and it says no with the command you meant.

## Where to go next

- [Worked examples](../../what/examples/) walks eight jobs end to end.
- [The manifest](../manifest/) is the file every command you add is declared in.
- [What `init` wrote](../what-init-wrote/) reads the rest of the scaffold - the ignore block, the starter
  manifest, shell completion, and where a body of your own goes.
