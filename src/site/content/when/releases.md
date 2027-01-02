---
title: "Releases"
weight: 1
aliases:
  - "/using/releases/"
---

What each release changed, and what a product has to do about it.

Notes start at **0.4.0**. Earlier releases have their tags and their commits;
writing their notes now would mean reconstructing them from memory, and a
reconstructed record reads exactly like a real one. The [release
procedure](../../how/releasing/) explains how a version comes into being.

Every section from **0.5.0** on names the number of every ticket merged into
that release, and `./simplon.sh test release-notes` measures it against the
merges in the release's own range, so a change cannot go out undescribed. That
command is the catalogue's `test:release-notes`, so the rule is the kernel's
and every product that keeps release notes can run it; what is simplon's own is
the `releases` section in its manifest naming this page and those two
numbers. The numbers below are issues and pull requests in [this
repository](https://github.com/marcozwyssig/simplon/issues). The 0.4.0 section
predates that rule: it describes its release in prose and names no numbers, and
it is the one section held only to existing.

## 0.105.0

After the bump, run `support github workflows` and commit it.

**Every product's CI checks where its files stand** (si#1482). The new command `test layout` is red for a file git tracks that is neither where the
[directory template](../../with-what/layout/) puts it nor declared under `layout:` in the manifest. It is there without a line in the manifest, and it does not matter whether
`template: 1` is set. **Most products are red after the bump.** Run `./<product>.sh test layout`: it names each folder with its place, and prints the lines that declare all of it where it
is. Put them into the manifest and the check is green; move the folders later, or never ([how](../../how/manifest/#layout---where-your-tree-sits)). `support layout` still shows the whole tree and stays green.
A product that has a task `test layout` of its own keeps it, and then has no check. **A product that writes its `ci.yml` by hand**
adds the step `./<product>.sh test layout` itself; one that only delivers and has no `ci.yml` gets none for this.

**The template has a place for actifsource projects**, `src/as/<project>` (si#1482), with the Eclipse features and the update site of its plugins.

**simplon renders the documents itself, with D2** (si#1499). `build:documents` and `test:asciidoc` run in one image of simplon's own,
`ghcr.io/marcozwyssig/simplon-documents`, which holds docToolchain 3.5.0 and D2 0.12.2, for amd64 and arm64. A `[d2]` block renders like a `[plantuml]` one.
A diagram that does not render is red in both commands, with document and line; `build:documents` used to end green without the picture.

A product with one of these three has to change it. Each is red, and the message says what to write:

- `doctoolchain_version:` goes. simplon names the version.
- `docToolchainConfig.groovy` goes. The [`documents:` section](../../how/manifest/#an-asciidoc-document) names the documents instead: `inputPath` is `source:`, each
  entry of `inputFiles` one of `files:`. A PDF theme moves into the document's header.
- `image:` at `test:asciidoc` goes. Without `documents:` there, the command checks the files of the section.

`test:asciidoc` now runs Asciidoctor 2.0.23, the one docToolchain brings, and that one does not notice an `ifdef` that never closes.

simplon's own launcher runs the image of 0.104.0 (#1498).

## 0.104.0

This is M5.6. After the bump, run `support launchers` and `support github workflows` and commit both.

**A job logs in to ghcr.io only if it needs to** (si#1486): if one of its commands names an image there in `with: image:`. **If a command pulls a private image that the manifest
does not name on it, write `ci: { registry: true }` on that command.** That can be a body of your own, a test suite, or a Dockerfile or compose file. Without the line its job goes red
when it pulls the image. Until now every job with such a command logged in.

**The editor's workspace tells its folders apart** (si#1487). In the workspace that `support install` writes, each folder is named by its path, so two projects whose folders
have the same name no longer look alike, and the search leaves out each folder's `build/`. Explorer still shows it. The next `support install` writes it.

**The job that starts a rollout after a release only does that** (si#1489). On a runner of your own it also ran the disk steps, without a checkout: with whatever the last job had
left in the workspace, or red where there was nothing. `support github workflows` writes the corrected job.

**A rollout delivers the version that was just released** (si#1495). Until now the release could start it while the images were still being published: a stage with `deploys: latest` then
delivered the version before and was green. Now the rollout waits for every job that publishes an image, and on the tag of a release `latest` is that release. **If you do not tag your images with
the version, such a stage is red from now on:** tag them, or take `deploys:` out and start the stage by hand. `support github workflows` writes both.

**A job that deploys starts from an empty workspace** (si#1493), as a job that publishes has done since 0.77.0: each stage of a rollout, and any job with an `environment:`. On a runner
of your own nothing the last job left is there any more. `support github workflows` writes the step.

**The firn editor works on a Mac for a product with Java functions** (si#1485). `build:editor-binary` builds its binary on a Mac with Apple silicon itself, and
`support install` no longer refuses there ([what it needs](../../with-what/phases/)). A Linux binary left from an earlier build is named and not handed to the editor. Nothing changes on Linux.

**simplon's architecture names its interfaces** (si#451): the command, the manifest and the deploy backend, each with the component that offers it and those that use it
([architecture](../../with-what/architecture/arc42/index.html)). A test holds them to the code. Nothing changes for a product.

**A firn library may come as several jars** (si#1457). `build:model`, `build:model-decorate`, `test:model`, `test:model-verify`, `test:model-format`, `support:firn-fmt` and
`support:firn-regions-move` take `libraries`, a `kind: directory` artifact, and hand firn every library in it ([how](../../how/manifest/#the-metamodel-for-a-firn-project-that-builds-on-it)).
`library` with one jar works as before.

**No firn command quotes a library outside the product** (si#1450). `build:model-projects`, `test:model-projects` and `build:model-binary` now count what firn says about such a library, as
the other commands have done since 0.99.0, and the logs in `build/firn/projects/` are without its text. For a project that builds on one, the output comes at the end of the run.
`DELIVERY_FIRN_DEPENDENCIES=show` shows all of it on your own machine.

**`--no-tui support launchers` is no longer refused** (si#1491) after a new version in `requirements.txt`: with the option before it, the launcher did not recognise the one command that
may run then.

**The launcher no longer prints `Broken pipe`** (si#1490). With more than one python3 on the PATH it sometimes did in CI, without any effect on the run. `support launchers` writes the
corrected one.

**simplon's architecture is on the website as an arc42 document** (si#1418): [its goals, its context, its building blocks and its decisions](../../with-what/architecture/arc42/index.html),
written from the model in this repository. Nothing in a product changes.

simplon's own launcher runs the image of 0.103.0 (#1488).

## 0.103.0

This is M5.5. After the bump, run `support launchers` and `support github workflows` and commit both: several of the changes below are in those files.

**Python tests run in simplon's image** (si#848). A `test:suite` with `paths:` now runs in simplon's own published image, with its Python 3.14, and no longer with the
python3 of the machine. This happens by itself and needs docker; without docker it is red. The tests reach no network unless the task says `network: bridge`, or another docker
network. **They see only the variables that simplon, the task's `env: pass:` or its `ci: env:` names**: a test that skips without another one now skips, and the run is green. The
version in `runner: python:` no longer decides. Write `image: host` in the task's `with:` to keep the old way. You need it if the tests use programs or files of the machine, start the
product's own launcher, run on a macOS runner of GitHub, or have `ci: python:`: with that, the manifest does not load until it says `image: host`.

**A toolchain by name** (si#345). `toolchain:run` takes `toolchain: java` (or cpp, dotnet, node, python) and brings the image. `support toolchain <language>` needs no version any
more. A new simplon can move the compiler behind a name; write `image:` beside it to keep yours. Commands that already name an `image:` do not change. `support toolchain python
<version>` writes the uv image now, and `support toolchain` no longer writes a `proto` command. One you already have keeps working.

**C++ and .NET binaries** (si#1285). `build:compile` takes `tool: cmake` and `tool: dotnet`, for Linux on x64 and arm64, and compiles in simplon's image. Tested on x64.

**`build:dotnet-solution` writes projects for net10.0** (si#1285), because .NET 9 is out of support. If your commands name the SDK image of .NET 9, move it to 10.0 or write
`toolchain: dotnet`.

**`test:typecheck-python` takes `requirements: <file>`** (si#323) and then runs mypy in a venv of that file, in the same image. Without it nothing changes.

**A GitHub Release carries your documents and your test report** (si#1476). `release:github-publish` attaches each PDF that `build:documents` renders, with the version in its name.
In a private repository it also attaches the Allure report of the release's own run, as one HTML file. In any other repository it does so only if you ask, because the report holds what
your tests printed. On the command that publishes, write `with: { documents: false }` for no PDFs, `with: { report: true }` for the report in any repository, or `with: { report: false }`
for never. A dry run says what it would attach. The release job renders the documents right after the cut; if they need files of another command, put `build documents` after it in your release aggregate. Tested with a
stand-in of GitHub.

**[Releasing](../../how/releasing/) says what the run's token can read of a draft**, measured in a release of firn (si#1316).

**simplon's Homebrew tap has a new name** (si#1483): `brew install marcozwyssig/public/simplon`. If you have it from the old one, move once: `brew uninstall simplon`, `brew untap
marcozwyssig/tap`, and the line above. A product with a tap of its own has nothing to do.

**A rollout can wait for a person** (si#1469). An environment in `flow:` without `deploys:` is now started by hand: Actions, your rollout workflow, Run workflow, with the
environment and the version. Of the stages only that one runs. Before, such a stage was refused.

**A stage can require a backup first** (si#1469). `{ to: prod, depends_on: [deploy snapshot] }` runs your commands before the deployment, and a red one stops it. At the very
first rollout they are skipped, and the run says so. Your product needs the command `deploy:version` for this.

**The rollout gets its secrets and variables** (si#1469). simplon derives the names from your manifest and names every one that is missing before it deploys. Set them in
your repository's settings: what the runner's own environment holds no longer counts, and an `optional:` one that is not set there is a notice in the run. The release starts the rollout from its own machine now; a self-hosted one needs `gh`, as the release already does. Tested with a stand-in of
Portainer and not yet in a run on GitHub.

**A new product installs simplon and its packages by checksum from its first run on** (si#1459): `simplon init` writes `requirements.lock`. If it cannot learn simplon's own
checksum, it says so, and `support launchers` writes the lock later. After you change `requirements.txt`, run `support launchers` and commit both files. Where Python brings no
pip, the launcher loads one pinned pip and checks it; an existing product gets this with its next `support launchers`. On Windows itself this is not tested.

**The launcher works when its own venv is activated** (si#1430): it makes a new one with the Python outside it, and removes nothing when there is none.

**`release:image` no longer moves the tag of a version** (si#1460), which is `vX.Y.Z`. The same image again is fine; another one under that version is refused, in a dry run
too. `latest` and every other tag move as before. A release job that builds and pushes in one job is therefore red when it runs again after its image is out: release the
next version.

**The push of an image for several platforms has a time limit that grows with its size** (si#1448), and it is refused when the build is no longer the one that was tested.

**One unreadable image no longer turns every CI job red** (si#1447): a job asks ghcr.io only for the images its own commands run. A job with a suite or a command of your own
still asks for all of them.

**`test:failures` is no longer red for a suite that only another workflow runs** (si#1462). It says "NOT IN THIS JOB". If you set `after_all: false` only for that reason, you
can take it out again. `support github workflows` names a suite that would always be reported as NO VERDICT, because its command is not `test:suite` (si#1467). That is a
notice; the exit code stays the same.

**A step that also runs after a red one starts the launcher only if this run's checkout succeeded** (si#1464).

**A release is meant to stay green when only the job `advisory-across-cells` fails** (si#1471), and its files in the Actions cache are then removed as well. For a job that
GitHub never starts this rests on GitHub's documentation and is not measured.

**The test report of a workflow run has the results of large suites too** (si#1479). A job handed its results on file by file, and GitHub's upload action gives up on a
list of over 100000 files, which a suite of some 18000 pytest tests leaves. The job stayed green and the report lacked its tests. Now each job hands on one archive. A job that ran and whose
results did not arrive is also a warning on the run's page, with its name. The report of a pytest suite no longer lists the fixtures that only went through, which was more
than half of its size; one that failed, or has a step or an attachment, is there as before. Regenerate your workflows with `support github workflows` and commit the difference.

**A public product can check that every pull request from outside waits for a maintainer** (si#1465) before a workflow runs. The command is `support:fork-approval`; place it
in your manifest. It checks, and `--force` sets it. It needs an administrator's login, so it runs on your machine and not in a workflow
([how](../../how/ci-hosts/#a-public-repository-asks-before-it-runs-anything-for-a-pull-request-from-outside-si1465)). A private product has nothing to do.

**Also in this release:** `simplon --version` says the version. `simplon init` says in plainer words that an image was last tried with an older simplon (si#1461). The
kernel pins its own 0.102.0 image (#1481).

## 0.102.0

This is M5.4. A product that exists has to do nothing but set the pin, unless it runs on the container route and its `requirements.txt` does not
name simplon: see the kernel image below.

**`simplon init` can make an application** (si#1461). `simplon init <name> --start <image>` takes the questions and the files from an image, adds the launchers, runs the
commands that finish the product, and stages the result in git without a commit. At a terminal it asks; elsewhere `--answer`, `--answers`, `--replace` and `--package`
answer, and `--questions` prints what there is to ask. Your folder is changed once, at the end, or not at all. simplon names one image, cleon-firn
v0.11.0, which is private and for amd64 only. **A plain `simplon init` at a terminal now asks first**: Enter takes the empty product, as before. It is then also refused in a
folder further down in a git repository. In a script and in CI nothing changes. The image runs without network and without access to your files, but the commands of the new product
run on your machine: take an image of somebody you trust ([how](../../how/getting-started/#an-application-instead-of-an-empty-product)).

**The one-line installer takes `--ask` and `--start`** (si#1461). With `--ask` it reads the answers from the terminal, though the script comes through the pipe. Without it
the line asks nothing, as before. Both need Python 3.11 or newer on the machine. Answering at a terminal is tested on Linux.

**`CLAUDE.md` gets the rules for milestones, tickets and releases** (si#1463). They stand in the central part, so the next `support claude md` of a product with the `claude`
toolchain shows a difference there. Commit it; a product's own rules in its own region still win.

**`deploy carrier` runs Pulumi 3.284.0** (si#1473), up from 3.262.0, so its warning about a new version is gone until Pulumi has a newer one. Nothing to do: a carrier made
before goes on, and a run without changes leaves it as it is. Such a run still writes the state under `deploy/carriers`, as every run does, and this one says the new version
in it: commit it. 3.262.0 reads that state too. Tested against a stand-in of Proxmox, not a real one.

**The kernel image runs Python 3.14 instead of 3.12** (si#1474), the version simplon's CI tests on. It matters on the container route only, where the packages of
your `requirements.txt` stand in `build/container/python`, in a folder that has the Python version in its name. simplon itself still runs on Python 3.11 and newer.

- **Your `requirements.txt` names simplon**: nothing to do. The new pin makes the launcher install again.
- **It does not, and only `deploy/image/image.pin` moves**: a launcher from before this release does not install again, and a command that needs one of your
  packages ends with `ModuleNotFoundError`. Once, after you moved the pin: delete `build/container/python`, run `./<product>.sh support launchers`, and commit the
  launchers. Another checkout that gets both files with one pull has nothing to do.
- **A package of yours that has no wheel for Python 3.14** is red at the install. The image holds no compiler: take a version that has one.

**Another kernel image makes the launcher install again** (si#1429), on the container route and also when nothing but the image changed. Before, the packages of the
old image stayed in use. The new launchers do so by themselves, and once more on the first run after they are written, which takes some seconds. An image of your own that
you build again under the same name is not noticed: delete `build/container/python` then.

**simplon's own runner is asked for by the project's name** (si#1468). A product has nothing to do.

**`support runner disk-cleanup` removes what pytest gave up** (si#1480). pytest renames an old run to `garbage-<id>` before it deletes it, and a deletion that did
not get through left it in `/tmp` for good, until no job found room there. They go at the end of the next job now, whatever their age. One file
of another user, as a container leaves it, no longer stops the removal of the rest. Nothing to do.

**Also in this release:** the kernel pins its own 0.101.0 image (#1477). The fixes of 0.101.0 for `deploy carrier` (si#1472) and for
Python 3.11 (si#1470) are in here unchanged.

## 0.101.0

This is M5.3.

**Every test says what it looks at and for what** (si#450): `level:` is `unit`, `component`, `integration`, `system` or `acceptance`, `type:` is `functional` or a
quality characteristic of ISO/IEC 25010. Most `test:` commands of the catalogue say both themselves. A manifest with a test that lacks one is refused.
Every workflow run that simplon derives then ends with one report over all its tests, grouped by the five levels.

**What a product has to do**, in this order:

1. Set the new pin and run `./<product>.sh support launchers`. It installs the new version, refuses the manifest if there is something to do, and prints the
   line to copy. Without this step the old simplon answers, and it finds nothing to migrate. If it refuses nothing, go on with step 5.
   **With a `requirements.lock`** every other command, `help` too, is red until step 5: the lock still names the old version.
2. Run that line. It works for a YAML manifest in the venv or the container, from 0.100.0 and from any release before. **A firn model** needs docker, and one of
   a release before 0.99.0 moves to 0.99.0 first.
3. **Write the levels and types it lists**, before anything else: until then every command is refused. Each line is there
   to paste, with the words to choose from. The migration writes the level only where the name of a test said it (`system`, `acceptance-ui`).
   ([What each word means](../../with-what/test-levels/#level-and-type).)
4. **Look at the tasks it names as `component`.** A check of one package, image or file is that by default. Where the package is the whole product, write
   `level: system`.
5. Run `support launchers` again: it writes the launchers and `requirements.lock`, and from then on every command runs. Then what your repository has of these: `support tasks generate` if it holds a generated CLI module, `support github workflows` if
   simplon writes its workflows, `support completion` if the file is committed. Commit everything.

Do not write `level:` or `type:` before the new pin is set: 0.100.0 ignores both without a word.

The names that changed, with no alias:

| Until 0.100.0 | Since 0.101.0 |
|---|---|
| `test:gate` | `test:suite` |
| `test:unit` | `test:suite`, with `level: unit` and `type: functional` |
| `suites: gates:` | `suites: runs:` |

What the migration does not do: it names comments and Python that still say an old name, and leaves them. It renames no task.

**simplon installs with one line** (si#1458). In the git repository of a new product, `curl -fsSL https://marcozwyssig.github.io/simplon/install.sh | sh` on Linux and
macOS, or `irm https://marcozwyssig.github.io/simplon/install.ps1 | iex` on Windows, sets the repository up as `simplon init` does and ends with the command to type next. It
needs git, and Python 3.11 or newer or docker; it installs none of them, asks nothing and changes nothing outside the repository, except that without Python simplon's image
stays in docker. With Python, simplon and every package it needs are held to a checksum; with docker, the image is held to its digest. It is tested with Python on Linux, macOS
and Windows (PowerShell 5.1 and 7), and with docker on Linux. pipx and Homebrew work as before ([how](../../how/getting-started/#1-install)). New for this: `simplon init
--image-pin <image>` writes `deploy/image/image.pin`, so a new product runs on a machine with docker and no Python, and `simplon init` writes a whole product or none. A
product that exists has nothing to do.

**A product with a firn model can use macOS and Windows machines in CI** (si#1458). A Linux job of the run, `delivery-model`, makes the manifest and hands it on; each job on
GitHub's macOS or Windows checks that it belongs to its own checkout and starts without firn. Run `support github workflows` once; a product on YAML has nothing to do.
`support model show --hand-on` is new for this.

**What changes in the workflows.** All of it comes with `support github workflows`:

- **`test report` is there without a line in the manifest**, in every product that has a test. In a workflow with one test job it is that job's last step. With several it is
  a last job `test-report`, and each test job hands its results over (kept 7 days). The report is kept 14 days for a check-in and 90 days for every other workflow. A report
  that cannot be made is a warning and turns no run red.
- **With `handoffs: cache`** the results go through the cache, and a workflow with `test-report` that had no hand-off before also gets the job `handoff-cleanup`, which deletes them at
  the end. That job has `actions: write`, and no other job gets it for this.
- **A product that places `test:report` itself** keeps its command word, its place and its verdict, and gets the page with the levels beside the Allure file.
- **A product that wants none** writes `report: { ci: { skip: "why" } }` under `ci: test: tasks:`. So does one that already uses the word `test report` for something
  else: it keeps its own, and gets no second one.
- **A workflow written by hand** gets no report by itself. [Two steps](../../with-what/test-levels/#in-ci-one-report-per-workflow-run) at the end of the test job make it.

**What a product can use now:**

- **One report per workflow run** (si#450), `build/reports/tests-<time>.html` in the artifact `allure-report`: the five levels in their order, each with its tests, their
  result, number of tests, time and a link to their details. A level without a result says why: no such test, not in this workflow, did not run, did not end,
  or left no result. Check-in, nightly and release each have their own, and it holds only what ran there. The same table is on the page of the run.
  `./<product>.sh test report` makes it from the last results on your own machine.
- **Every test leaves a result** (si#450), also a linter or a check of an image that writes no result file. A test that ended green and wrote none where it should have
  is "NO RESULTS" and never reads as passed.
- **`test:denylist` reads what is shipped** (si#1296): bound to an artifact (`consumes: { artifact: app }`) it reads an image with all its layers and settings, or the file or
  directory at the artifact's path, and every zip, tar, `.deb`, gzip, bzip2, xz and lzma inside, in UTF-8 and UTF-16. What it cannot open to its end, such as an MSI or an RPM, is
  red and never a count of 0. `limits:` raises how much it unpacks, how deep and how many matches it keeps, where a product needs more.
  Without an artifact it reads the tracked files as before ([how](../../how/manifest/#a-value-the-manifest-must-not-spell-testdenylist)).
- **A suite with a name of its own is read without a warning** (si#1427). It stood many times in one run for a suite not called like a level.
- **The directory template has a place for the tests of every level and for packaging** (si#450): unit and component tests beside their component, the others in `tests/<level>`,
  a package's recipe in `pkg/<kind>/`. `support layout` reports and refuses nothing.

**The kernel runs firn v0.32.0** (si#1456), until now v0.30.0. A product with a `firn.pin` keeps its version, and so does every command that names its `image:`. A product with a firn
model and no `firn.pin` generates once more and commits the result: the order in a generated file can change where a model leaves the `typeOf` of a child out.
firn's release notes of v0.31.0 and v0.32.0 have the rest; a few points there can turn a model red that passed before. The frozen models of 0.99.0 and
0.100.0 are read by it, so the migration works as before.

**`support toolchain firn` calls its check `model-output` now** (si#450), until now `model-verify`. A product that has `model-verify` keeps it; run the scaffold again and it adds the new one
beside it, so delete one.

**Python that imports from simplon** (si#450):

| Until 0.100.0 | Since 0.101.0 |
|---|---|
| `simplon.tasks.test_gate.TestGate` | `simplon.tasks.test_suite.TestSuite` |
| `simplon.tasks.test_unit.TestUnit` | `simplon.tasks.test_suite.TestSuite` |
| `simplon.tasks.testrun.Suites.gates`, `Gate` | `Suites.runs`, `SuiteRun` |
| `simplon.tasks.testrun.LEVELS` | `simplon.manifest.testlevels.LEVELS` |
| `simplon.tasks.testrun.level_of` | none: `Task.level` has what the manifest says |

**The first `deploy carrier` with a `firewall:` and a Portainer goes through** (si#1472). It asked Portainer's port before Portainer was there, and behind
Proxmox's firewall that silence looked like a shut port. Now it asks once Portainer is installed. If the port is shut then, the firewall stays on.

**simplon works on Python 3.11 again** (si#1470). Since 0.85.0 commands such as `support github workflows` ended there with a `SyntaxError`.

**Also in this release:** the kernel pins its own 0.100.0 image (#1455).

**For who works on simplon itself:** its own tests are named after what they look at (si#450): `test suite` is `test simplon`, `test walk` is `test simplon-acceptance` and
`test model-verify` is `test model-output`.

## 0.100.0

This is M5.2.

**Two words changed places** (si#1422): a **command** is what simplon offers, a **task** is what a product has of it, with its own
settings. No manifest of before is read any more. What a person types stays the same, unless a task has to move to another group (below).

**What a product has to do**, in this order:

1. Set the new pin and run `./<product>.sh help`, or `./<product>.sh support launchers` if there is a `requirements.lock`, with which `help` installs nothing.
   It installs the new version, refuses, and prints the line to copy. Without this step the old
   simplon answers, and it says "nothing to migrate".
2. **A YAML manifest:** run that line, `simplon manifest migrate <product>.yaml`, for the venv or for the container.
   **A firn model:** the line is `simplon manifest migrate`, run in the product's root, and it needs docker. A product on a release before 0.99.0 moves to 0.99.0 first.
3. Read what it lists at the end, because it leaves these to you.
4. Run `support launchers`, and what your repository has of these: `support tasks generate` only if it holds a generated CLI module (the migration
   then prints the line), `support github workflows` only if simplon writes its workflows, `support claude md` only if simplon writes its CLAUDE.md. Commit everything.

What it lists, and why:

- **A task in a group its new name does not allow**, such as a website under `support`. Move it, and it runs in every CI run unless it says
  `unattended: false`; or leave it, with a command of your own that has the kernel's body. A workflow table that a nightly run writes needs the second way,
  because `support:workflows-census` stands under `support` only.
- **Workflows, scripts and pages that type a word that moves with such a task.** Nothing else says that they fail.
- **Python that reads `tasks`, `commands` or `task` out of the manifest.** It gets the other list and no error.
- **Python, firn files, comments and other manifests that still say an old name.**

The names of the catalogue that changed, with no alias ([the whole migration](../../how/manifest/#the-words-and-the-line-that-names-them)):

| Until 0.99.0 | Since 0.100.0 |
|---|---|
| `docs:site` | `build:site` |
| `docs:reference` | `build:cli-reference` |
| `docs:acceptance` | `build:acceptance-page` |
| `docs:render` | `build:documents` |
| `docs:workflows-census` | `support:workflows-census` |

**What a product can use now:**

- **A task says what the run's token may read for it** (si#1451): `token_reads: [packages]` beside `token: github`. The job that simplon derives for it gets
  `packages: read`, in `ci.yml` and in the jobs a release has per platform. Until now only simplon's own commands could say so, and a product's build that
  loads a library from GitHub Packages got a 403. It takes reads alone: a write, a name GitHub does not know, or a list without `token: github` is refused
  ([how](../../how/manifest/#workflows---the-ci-files-generated-from-this-same-manifest)). A workflow written by hand keeps its own `permissions:`.
- **`simplon manifest migrate` takes a firn model** (si#1422), and writes only when firn has shown that the old and the new model say the same.

**Python that imports from simplon** (si#1422). An import of an old module, of `CommandDecl` or of a class from `simplon.manifest.load` fails and
says the new name. Everything else is just missing; [this page](../../with-what/surface/#the-names-that-are-just-missing-si1422) lists the rest, and no product is known to use it:

| Until 0.99.0 | Since 0.100.0 |
|---|---|
| `simplon.model.task`, `simplon.model.command` | `simplon.model.work` |
| `Task`, `task_class` | `Command`, `command_class` |
| `Command` | `TaskBase` |
| `TaskCommand`, `AggregateCommand`, `ReleaseCommand` | `Task`, `AggregateTask`, `ReleaseTask` |
| the same classes from `simplon.manifest.load` | from `simplon.model.work` |
| `simplon.kernel.plan.CommandDecl` | `simplon.kernel.plan.TaskDecl` |
| `simplon.tasks.docs_site` | `simplon.tasks.build_site` |
| `simplon.tasks.docs_reference` | `simplon.tasks.build_cli_reference` |
| `simplon.tasks.docs_acceptance` | `simplon.tasks.build_acceptance_page` |
| `simplon.tasks.docs_render` | `simplon.tasks.build_documents` |
| `simplon.tasks.docs_workflows_census` | `simplon.tasks.support_workflows_census` |
| the same classes from `simplon.cli`, `simplon.tasks.taskgen` or `simplon.tasks.workflowgen` | from `simplon.model.work` |
| `Manifest.commands` | `Manifest.tasks` |
| `TaskCommand.task`, `TaskCommand.task_class()` | `Task.command`, `Task.command_class()` |

**A firn model** (si#1422). The migration writes these for you:

| Until 0.99.0 | Since 0.100.0 |
|---|---|
| `CatalogueTask`, `ProductTask` | `Command`, `ProductCommand` |
| `TaskCommand`, `AggregateCommand`, `ReleaseCommand` | `Task`, `AggregateTask`, `ReleaseTask` |
| `CatalogueCommand`, `CommandEnv` | `PlacedTask`, `TaskEnv` |
| `TaskParam`, `TaskPermission` | `CommandParam`, `CommandPermission` |
| `simplon.catalogue.docs_site`, `docs_reference`, `docs_acceptance` | `build_site`, `build_cli_reference`, `build_acceptance_page` |
| `simplon.catalogue.docs_render`, `docs_workflows_census` | `build_documents`, `support_workflows_census` |

**Also in this release:** the kernel pins its own 0.99.0 image (#1452).

**For who works on simplon itself:** the pages, the messages and the names in the code say the two words the new way (si#1422); `simplon.manifest.taskkeys` is
`simplon.manifest.commandkeys`. Notes, plans and specs of before keep the words of their time.

## 0.99.0

This is M5.1.

**What a product has to do:** nothing.

**What a product can use now:**

- **An upload to a GitHub release ends, and says which file it is** (si#1441). `release:github-attach` and `release:asset` write a line before and after each
  file, with its name, size and seconds. Each upload has a limit as a whole: 30 seconds and what the file takes at 64 KB/s, so 14 minutes for 54 MB. After it, or
  after a lost connection, simplon looks at what the release holds: a complete file with the right sha256 is done, a half or foreign one is
  deleted and sent once more. One that GitHub names no sha256 for is looked at again, and then the step is red with nothing deleted. A refusal (401, 403, 404) ends it at once. Until now GitHub's upload host had no time limit at all, and one release job stood for four hours
  without a word.
- **The other uploads end too, but for one** (si#1446): Maven, NuGet, Open VSX, `oras push`, the copy of an image archive and `docker push`. Each has a limit as a whole that grows with the
  size, two minutes and the bytes at 64 KB/s (Maven 30 seconds a file, and the bytes): 500 MB get over two hours. The one exception is an image for several platforms, which `docker buildx bake` builds and pushes in one
  command: it has no limit yet (si#1448). Past its limit a step is red and names what was on its way. Only Maven
  sends a file again by itself, as before, and only after asking whether it is there; elsewhere run the step again. Nothing is overwritten that was not before. Reading a file back
  from Maven or NuGet ends as well, two minutes and the time of the size the registry names.

- **`test:asciidoc` finds what is broken in AsciiDoc documents** (si#1440). It converts every document in the image the product pins, and is red, with
  file and line, for a broken table, a missing include, a dead link and a diagram that does not render, and when there is no document. Asciidoctor itself
  prints a line for these and ends with 0. The product is mounted read-only, and `attributes` sets what Asciidoctor's `-a` sets. No product gets it by
  itself: a product that wants it names it in its manifest.
- **A generated page can be an artifact that the site takes** (si#1418). `docs:reference` and `docs:acceptance` can write their page to an artifact
  (`produces: { page: ... }`), and `docs:site` can take such pages (`consumes: { pages: [...] }`). A plan then keeps the order, and a site built alone names
  the pages that are missing. `with: { output: ... }` works as before; both at once are refused.
- **What firn says about a library outside the product is counted, not printed** (si#1418), by the commands that `how/manifest.md` names. An error keeps
  its code and the product's own places. `DELIVERY_FIRN_DEPENDENCIES=show` shows the rest on your own machine.
- **`build:model` names file, line and column** of what firn reports, and `build:model-decorate` takes `binary`; empty runs the firn of the image (si#1418).
- **A refused pull of an image says that commands which do not run it still work** (si#1418).

**Also in this release:** the kernel pins its own 0.98.0 image (#1445), and a proxy that refuses is no longer asked four times, by a download (si#1444) or when
PyPI or Open VSX (si#1441), Maven or NuGet (si#1446) is read.

**For who works on simplon itself:** its architecture is a model in arc42 now, a firn project of its own under `src/firn/architecture`, and nothing of it is in the
package or the image (si#1418). `build architecture` writes the page and `test architecture` checks it. The page shows the pipeline as pipes and filters and every
check that decides whether main is green and whether a release is published; tests hold it to the code, the manifest and the workflows. Both commands need an
image that only maintainers can pull. In a checkout from before, run `./simplon.sh build architecture` once after `build model`.

## 0.98.0

This is M4.7.

**What a product has to do:** write the generated files again (`support github workflows`, and `support completion` where the file is
committed), and nothing else but for three cases:

- A product whose `support runner` has a command `disk-preflight`, `disk-cleanup` or `docker-probe` that is not the kernel's is refused with the
  way out (si#1437): give it another name, or write `override: true` beside it.
  A command of yours called `disk-cleanup`, `disk-preflight` or `docker-probe` in another group stays, but a bare `depends_on: [disk-cleanup]`
  no longer says which one is meant and is refused: write it with its group, `depends_on: ["support disk-cleanup"]`.
- `cd: site:` is refused (si#1419). Nothing ever read it: strike it, or write the sites under the environment's `sites:`.
- A product with a firn model that has a website among its artifacts runs `firn fmt` once: `typeOf simplon.vocabulary.Site` is now
  written `typeOf Site`. The old spelling still builds, but the check of the form is red until then. A model
  that has a `simplon.pipeline.Site` or a deployment's `site` written by hand takes it out: both are gone, and nothing read them.

**What a product can use now:**

- **An environment may have several sites** (si#1419): `sites:` under it says what differs per place, and the rest is written once. Each
  site is an environment of its own, such as `prod-a`, and `prod` alone is refused with the list
  ([how, and the steps of the move](../../how/manifest/#an-environment-with-several-sites)). A stack that was deployed as `prod-a` before is still
  updated by the same command. `support environments` says which keys a site states itself,
  and which protection of its environment it lost by that.
- **Every generated workflow cleans up its machine** (si#1437), and the product writes nothing for it. A job on a machine that outlives it
  starts by looking at docker's disk, the temporary directory and the workspace, and ends by giving back what nobody touched for a day
  ([what goes and what stays](../../how/ci-hosts/#the-two-halves-that-run-inside-a-job)). Until now it did so only when the product had placed
  two commands, and it freed one build cache. A disk with less than 15 % of its files (inodes) free now stops the job early, as one without
  space does. Where a command of the job names an image, the job also starts by asking whether docker can run a container. Run `support github workflows` after the new pin and commit what it writes.
- **A push to the default branch need not run again what already ran green** (si#1436): with `ci: take_over: true` it takes over a green
  run of ci.yml for exactly the same content, not older than 24 hours, and names it with its link. It is off until you write it. Only runs
  started by a push or by hand count, not a pull request's, so it helps a product with `ci: trigger: push`. What reads the history or
  the tags runs on every push all the same. A CI command of yours that does something on the default branch, such as publishing an
  `edge` image, does not run after a takeover: mark it with `ci: { after_take_over: true }` or leave the switch off ([what counts, and what a takeover does not cover](../../how/manifest/#a-product-with-no-workflows-ci)).
  Simplon itself leaves it off: its pull requests are tested by pull request runs.
- **A download no longer ends at the first lost connection** (si#1444). Whatever simplon loads (oras, Node, uv, the docker CLI, firn's editor, a file
  `build:fetch` names) is asked for again up to three times when no answer came, with a line for each. A wrong checksum, a 404 or a full disk
  ends it at once, as before, and a file with `mirrors:` still gets to the next one after one attempt. A product that calls `fetch.download`
  and repeats by itself passes `repeat=False` ([how it asks](../../with-what/surface/)).

**Also in this release:** the kernel pins its own 0.97.0 image (#1442), its own test suite runs in several processes side by side
(si#1435), and a fault between Portainer and Docker is named with its reason instead of "Unable to proxy the request" alone (si#1444).
Stopping, starting or removing a stack through Portainer waits up to ten minutes for the answer, which comes when its containers have stopped or
started; it said "Portainer unreachable" after 30 seconds before, while Portainer went on with the work (si#1444).

## 0.97.0

This is M4.5 (work across repositories).

**What a product has to do:**

- **After the new pin**, run `./<product>.sh support launchers` and commit what it writes: both launchers and, new,
  `requirements.lock` beside `requirements.txt` (si#1403). From then on run it after every change to `requirements.txt`. With a lock that does not fit,
  the launcher installs nothing and names that command, so a bot that moves only the pin gets a red build. A product that does not want the lock
  deletes it, and `support launchers` writes it again the next time.
- **Only on a machine that is itself a container (an LXC)**, look at builds that need much memory: a Java tool
  now gets a quarter of that machine's memory as its largest heap, and no longer a quarter of the host's (si#1428), and Node's heap can halve, from
  about 4 GB to 2 GB on a machine of 12. A build that needs more says so itself on its command: `env: { JAVA_TOOL_OPTIONS: "-Xmx6g" }`, or
  `env: { NODE_OPTIONS: "--max-old-space-size=4096" }` ([how](../../how/manifest/#the-memory-of-a-tools-container), also for Gradle and
  `native-image`).

**What a product can use now:**

- **The launcher installs the Python packages by checksum** (si#1403). `requirements.lock` names every package of the orchestrator with its version
  and sha256, for Linux, macOS and Windows with Python 3.11 to 3.15. So two machines with one checkout get the same packages, and one
  with other bytes stops the run, also when it comes from the network's Nexus. A product without the file goes on as before, and the launcher says
  so when it installs ([how](../../how/what-init-wrote/#the-python-packages-by-checksum)). Its messages show an address without its login.
- **The newest version of a library comes in through a pull request** (si#1190): `vcs:maven-pin` changes one line of
  `gradle/libs.versions.toml`, by hand or every night
  ([how](../../how/manifest/#a-change-that-comes-in-through-a-pull-request)). The product that uses the library declares it. Only the
  job that opens the pull request may write to the repository.
- **The table of workflows is no longer on this website** (si#1022). It named private repositories. `docs:workflows-census` still writes it for the
  owner of the repositories, and its date is the day something in it last changed.
- **A login that answers within ten seconds is no longer taken for a silent one** (si#1408), also when the answer arrives in pieces, and the question
  leaves no process behind in the proxy's container.
- **A login that is still starting when a deployment ends red gets 30 seconds more** (si#1408). The name is shut meanwhile and comes back when the login
  refuses somebody who has not signed in. When simplon did not see Portainer end the deployment, the name stays shut as before.
- **A newer Nexus no longer needs Docker Hub when its image is on the carrier** (si#1393): `deploy carrier` asks for it only when it is missing. Before,
  a Docker Hub that did not answer stopped the change although nothing had to be loaded.
- **shellcheck says nothing about the launcher any more** (si#1431), at `--severity=warning` with version 0.12.0.
- **A tool's container may use what its machine has, and not what the host has** (si#1428). On an LXC of 12 GB it was shown 96 GB. When
  memory runs out in it, the run usually says so and names the limit, instead of only ending with 137. A docker that cannot limit memory is named
  once, and the run goes on.
- **A release no longer ends when a package registry does not answer once** (si#1434). What `release:maven`, `release:nuget`, `release:open-vsx`,
  `vcs:maven-pin` and the Homebrew steps read is asked for again, up to three times, and the message says how often and for how long
  ([how](../../how/releasing/)).

**Also in this release:** the kernel pins its own 0.96.0 image (#1438), and its test suite no longer fills a runner's `/tmp` or picks a port another
program takes (si#1433).

## 0.96.0

This is M4.4 (packages through the Nexus, and clear messages).

**What a product has to do:** a product whose environment has `backend: portainer` with a `repository:` looks at the values it hands over
before its next `deploy up` (si#1412). Each now arrives as it was given, so what somebody did by hand to get one through has to go:

- a `$` that was doubled: `a$$b` used to arrive as `a$b`, and now as `a$$b`;
- quotes around a value: they used to be taken off, and now they arrive. In a value in double quotes, write a real line break for `\n`;
- `${NAME}` or `$NAME` in a value: compose used to put another value there. Write out what it stood for.

Every other value that arrived right still does. A carrier with `proxmox: kind: vm` is refused now: write `kind: lxc`, which is what `deploy carrier` made of it all along
(si#1423).

On a machine with `DELIVERY_NEXUS_URL`, a command that writes the server's address into a file git holds is now
red; `npm install` does that when it adds a package. Run such a line with `DELIVERY_NEXUS_URL=` in front. A script that publishes to npm needs that too, or
`publishConfig.registry` in its `package.json`. An image that brings settings of its own for npm, Maven or NuGet:
[what is not seen](../../how/manifest/#npm-maven-gradle-and-nuget-through-the-server).

**What a product can use now:**

- **npm, Maven, Gradle and NuGet load through the network's Nexus** (si#1054) in every `toolchain:run` command, on a machine whose `DELIVERY_NEXUS_URL` names it.
  The product changes nothing, and its own repositories stay. Where a setting of its own speaks against the server, the tool loads as before and one line says why
  ([how](../../how/manifest/#npm-maven-gradle-and-nuget-through-the-server)). A server that does not answer costs one line, and the command loads from
  the internet. Over plain `http://` none of them is led there. Offline, a command finds what was loaded through the server and what was not,
  with [exceptions](../../how/manifest/#npm-maven-gradle-and-nuget-through-the-server) for npm without a lock file and `exclusiveContent` in Gradle.
- **An image build loads through it, too** (si#1054), when its Dockerfile mounts one of the files `build:image` offers: `simplon-npm`, `simplon-maven`,
  `simplon-gradle` or `simplon-nuget`.
- **The end of a run says once more what it loaded past the server** (si#1054), pip included.
- **A value arrives through Portainer as it was given** (si#1412), also for a stack that Portainer clones. It used to arrive changed there, and
  nothing said so: `a$b$$c` as `a$c`, and `x #y` as `x`. A line break, a ` #` and a quote at the start arrive too, so a PEM key can be a
  value; with `compose:` these were refused. Blanks and line breaks at the two ends of a value are cut off, as before
  ([how](../../how/manifest/#carriers---what-an-environment-is-realised-on)).
- **`deploy carrier` no longer fails at GitHub's request limit** (si#1413). Pulumi's Proxmox provider is loaded once per machine, from an
  address that the limit does not count, checked against a sha256 the kernel pins, and kept. When it cannot be loaded, the run says so
  before anything is changed.
- **A failed Allure report through docker says why** (si#1415): the last lines of what docker and Allure said, with secrets blackened. An
  image that could not be loaded is named as such.
- **A site build is no longer red for good after one refused download** (si#1424): Hugo keeps a 403 and never asks again, so the kernel drops it.
  A site can also [bring the theme's scripts itself](../../how/manifest/#a-site-without-a-cdn), as simplon's own does now.

**Also in this release:** the kernel pins its own 0.95.0 image (#1425). The batch was built on the builder test of 0.95.0 (si#1399).

## 0.95.0

This is M4.3 (one package server for the network).

**What a product has to do:** on a carrier whose proxy gets certificates, **never run `deploy carrier` with a simplon before 0.95.0**: it does not know them
and takes them away from every name there. Bring every product on that carrier to 0.95.0 first.

Then run `support github workflows` and `support launchers`, and commit what they change. In a workflow that is
the commit and the version of each action, and the step after the upload of a report. On Windows, run it once more if the first run
ends with an odd message: the old `.cmd` file rewrites itself while it runs, the new one no longer minds. A product with a `nexus:`
section of its own runs `nexus cleanup` once more (see below). A product that added lines of its own to its launcher can drop
them where one of these covers it: a package index through `DELIVERY_NEXUS_URL`, and `layout: python_roots:`. A `toolchain:run`
command that is green while what it declares under `produces:` is not there is now red in every run, and not only in a job that can
publish (si#672). A file of an earlier run counts as there. A product that commits the page of `docs:reference` runs that command again: `toolchain:run` has
new parameters, and there is a new task. A product with a `proxmox:` carrier that installs something commits `deploy/carriers/<carrier>.known_hosts` after its next
`deploy carrier` (si#1410). When that run says the key is unchecked, compare it once with the container's console.

**What a product can use now:**

- **The shared proxy speaks HTTPS** (si#1408), with certificates from Let's Encrypt that it gets and renews itself. The carrier's
  `proxy: certificates:` names who serves the DNS zone, and `https: true` beside an environment's `port:` turns it on for that name
  ([how](../../how/manifest/#certificates)). `proxy: {}`, `port:` and `https_port:` go on as they were. The next `deploy carrier` changes one
  thing for all of them: the proxy no longer ends a request that takes longer than 60 seconds to arrive.
- **One name leads to several ports of an environment** (si#1408): `proxy: paths: { /api: 8082 }`
  ([how](../../how/manifest/#paths)).
- **The proxy asks the product's login before each request** (si#1408): `proxy: login:` names the address that is asked, the paths
  that need none and the headers it sets ([how](../../how/manifest/#login)). A product with a front end, a back end and a login of its own no longer
  needs a proxy in its stack. While a login is introduced the name is shut until the deployment is green and
  the login was seen refusing somebody who has not signed in. With the same login the name stays open, and the login is asked at the end.
- **One Nexus for the network** (si#1393): the repository that describes the network writes `nexus` at a carrier, and
  `deploy carrier` sets the server up behind that proxy: its database, the repositories, who may read, and the nightly cleanup
  ([how](../../how/manifest/#nexus-on-a-carrier---the-networks-package-server)). A person accepts its licence in the browser;
  simplon never does. `support nexus status` shows how much of the edition's limits is used and when its certificate ends. Nothing but
  pip loads through it yet: the builds follow with si#1054.
- **The carrier's firewall stands in the manifest** (si#1409): `proxmox: firewall: [{ ports: [80, 443], from: 192.0.2.0/24 }]`. Nobody else gets
  in. A product that made its rules by hand writes them there. Then, in Proxmox, it switches the container's firewall off first, removes the
  rules, and runs `deploy carrier`, which restarts the container once. In the other order nobody gets in meanwhile. Without `firewall:` nothing changes, and a switch set by hand now stays
  ([how](../../how/manifest/#carriers---what-an-environment-is-realised-on)).
- **`deploy carrier` knows whom it talks to** (si#1410). `proxmox: ca_file:` names the authority that signed Proxmox's certificate, in
  place of `insecure: true`. The container's SSH host key is compared with the log of its creation, kept, and
  checked in every run. A checkout without Pulumi's state file now stops when the container is there, instead of making a second one
  ([how](../../how/manifest/#carriers---what-an-environment-is-realised-on)).
- **pip loads through that server** (si#1053) on a machine whose `DELIVERY_NEXUS_URL` is an `https://` address, in the launcher on both routes and for the venvs of
  the test suites. The server has to give a file first; otherwise one line says why and pip loads from the internet. When pip then
  fails all the same, it runs once more without the server. **Nothing uses a server that only speaks HTTP for content that is not
  checked**: pip installs without hashes, so with an `http://` address it loads from the internet.
- **`layout: python_roots: [<directory>]`** (si#1053) puts further directories on the import path in both launchers.
- **The launcher loads one fixed `get-pip.py`** (si#1399), checked by its sha256, on a host whose Python has no pip. It no longer
  needs curl for it.
- **Every action of a generated workflow is named by its commit** (si#1399), with the version beside it, and the images the kernel names itself
  by their digest. Two are named by their tag, with the reason in the kernel. The versions are the ones the tags
  named so far. The new task `support:pins` says which have a newer version and changes nothing.
- **The builder for images runs one fixed BuildKit** (si#1399). It used to be a tag that moves. A builder on the machine with another image is made
  again at the next build with several platforms, and its cache stays. While a build runs on it, it is named and left as it is. Two builds
  that start at once on one host wait for each other here.
- **A report that cannot be uploaded no longer turns a run red** (si#1402). The run warns, and its summary names what is missing. It stays red when
  a later job needs the file, when a test is red, and when no report was written at all.
- **`toolchain:run` runs only what has to run** (si#672): `inputs:` skips a command whose inputs, image and line are as at the last
  green run, `prepare:` makes first what it needs, such as `node_modules`, when that is out of date, and `tools:` refuses an image
  that lacks a program ([how](../../with-what/phases/#toolchain)). In a job that can publish nothing is skipped. An image named
  by its `local:` name that is not on the machine is refused with the command that builds it.
- **A hand-off that is gone names the way out** (si#1404): before a publication run the job that made it again, afterwards run nothing
  again that would build other bytes. `support github workflows` changes that text in a workflow with `handoffs: cache`.
- **The public table of workflows** (si#1405) gives the reason of an exception for a public repository only. Of a private one it
  says that there is a reason, and a repository that holds an estate is counted and not named.
- **The `.cmd` launcher can rewrite itself** (si#974): it reads nothing after the command has returned. Not measured on a real
  Windows yet.
- **`nexus cleanup` now frees the disk** (si#1393). It used to attach cleanup policies, and these only mark. It now creates two kinds of nightly
  task on the server and takes its old policies off. It asks only the public interface of Nexus, as the licence demands. `nexus status`
  also shows components and requests against the limits.

**Also in this release:** the kernel pins its own 0.94.0 image (#1420). The batch was built on the library of 0.94.0 (si#1149).

## 0.94.0

This is M3.5 (a product's commands as a published library).

**What a product has to do:** nothing, except in two cases, in which `deploy up` and `down` now leave the stack alone:

- An environment was renamed and kept its `stack:`. Give it the former name back, without a downtime, or remove the
  stack once.
- The stack was made by hand in Portainer. Remove it there once and deploy it; its named volumes stay.

A product that wants to be deployed without its repository names the compose file under `compose:` in the
environment instead of a `repository:`, places `build:library` and `release:library`, and describes each value
([how](../../how/library/)). An existing stack that Portainer cloned takes the file with the next `deploy up`; its named
volumes stay, and data in an anonymous volume is left behind, as with every deployment through Portainer
([measured](../../how/library/#a-stack-portainer-cloned-until-now)).

**What changed in every release:**

- **A product's deployment can be published as a library** (si#1149): `build:library` packs the deploy and monitor
  commands and the compose files, `release:library` publishes them ([how](../../how/library/)). An operator's repository
  then holds two files, a launcher and `estate.yaml`, and the machine needs docker. No value of an estate comes out of
  the library: a missing one ends the command before it starts and is named, and a secret in `estate.yaml` is refused.
- **`simplon init <product> --estate <library>`** (si#1149) writes those two files.
- **`compose:` on an environment** (si#1149): the kernel sends the compose file to Portainer itself, which then needs no
  access to a repository ([how](../../how/manifest/#carriers---what-an-environment-is-realised-on)). A value arrives as
  given, a `$` in it included; one with a line break, a leading quote or ` #` is refused
  by name, and blanks at either end are cut off.
- **`deploy up` names a missing value before it asks the registry for the version** (si#1149), and what Portainer does
  not answer is a sentence and no traceback.
- **A stack or container of another deployment is left alone** (si#1149): `deploy up`, `down`, `stop`, `start` and
  `run` refuse when the record of what runs names another estate or environment, and a Portainer stack also when
  simplon did not deploy it. One an older simplon deployed without a record, or another product did, is named and taken
  over. On `backend: docker` a container without a record cannot be told from one simplon never started: `down` names it
  and removes it, as before.
- **`deploy up` through Portainer names a container that ended with an error** (si#1149). It looks once, right after the
  start, and stays green.
- **A generated workflow has no id that GitHub refuses** (si#1411): with `handoffs: cache` and long names of jobs and
  artifacts a step id reached 100 characters, and the workflow never started. A long one is cut and carries a digest
  now, and any id over 99 characters is refused when the file is written. Shorter ids are what they were. The way out
  for a product that had this: bump, run `support github workflows`, commit.
- **`context.work` is where a product's task writes** (si#1149), beside `context.root`, where it reads. In a checkout
  both are the same directory.

**Also in this release:** the kernel pins its own 0.93.0 image (#1416).

## 0.93.0

This is M4.2 (images for every platform).

**What a product has to do:** each key below is opt-in, and most products that write none of them generate the workflows
they had. Three do something:

- A product whose release aggregate runs `test:report`, and a test level of it on another host, runs
  `support github workflows` and commits the result. The report then names the job that ran the level, where it said "NOT RUN".
- So does a product with a command that is built again on the tag, after the `release` job, and reads secrets:
  under `env: pass:`, or through the `token_from:` of a file that `build:fetch` fetches again there. The `release` job now
  checks before the tag that they are set. Until now only the job after the tag did.
- A product that commits the page of `docs:reference` runs that command again: the `platform:` of the image commands has a new
  text, and `build:image` a new option.

**What a product can use now:**

- **A release builds each platform on a machine that is it** (si#1321): `ci: { native: [linux/arm64] }` on the release
  aggregate, in place of `emulates:` for that platform. The derived release.yml builds and tests it in jobs of their own on
  GitHub's arm64 machine, what the release aggregate itself plans included, and publishes one tag over all platforms. A missing
  platform is red before the tag, and before another package is pushed, where the aggregate itself pushes and builds first. A
  cross-compiled file is tested in the job that makes it and publishes it. An
  aggregate that pushes the image needs `archive:` on the build and on the push
  ([how](../../how/manifest/#workflows---the-ci-files-generated-from-this-same-manifest)). On a private repository those minutes are billed.
- **An image's build can read a private registry** (si#1360): `secrets: [MAVEN_TOKEN]` on the image, and
  `RUN --mount=type=secret` in the Dockerfile, for every platform. The value stands in no layer, argument or bake file. A
  variable that is not set is red before the build, and in a release before the tag. Run `support launchers` after
  adding a name, as with `token_from:`
  ([how](../../how/manifest/#kind-image---the-container-image)).
- **`platform: native`** (si#675) on `build:image` and `test:image` is the docker daemon's own platform, so one command
  serves an amd64 and an arm64 machine, whatever `DOCKER_DEFAULT_PLATFORM` says.
- **New task `test:image-provenance`** (si#675) compares labels of a built image with the checkout, and says which commit the
  image was built from when it is another one. With `tree:` and `ARG SOURCE_TREE` in the Dockerfile it also finds an image
  built from changed or untracked files.
- **`build:image` also sets the image's `local:` name** (si#1056), and an entry with `local:` and no `registry:` and
  `repository:` is built under that name alone; a `release:image` of such an entry is refused when the manifest is loaded. A product that has
  `local:` beside its registry keys gets one more tag in its daemon.

**Also in this release:** the kernel pins its own 0.92.0 image (#1406). The product netctl is called suone in the kernel's list of its products. The batch was
built on the changes of 0.92.0 (si#1338, si#1387, si#1389).

## 0.92.0

This is M4.1 (the gaps the products work around).

**What a product has to do:** a product whose manifest has a `submodules:` entry without `task:` under `support git` deletes
that entry, or the load refuses it by name: `{}`, and also one that only wrote `hidden: true`, `help:` or `ci:`. A product
that uses `support git submodules` places it: `support: groups: git: commands: submodules: { task: "vcs:submodules" }`. An
entry that names the task and `hidden: true` loads as before, and can go. A product with `handoffs: cache`,
or with a derived job on a GitHub-hosted platform cell that fetches a toolchain file, runs `support github workflows` and
commits the result.

**What changed in every release:**

- **`support git submodules` is no longer in every product** (si#1387): most have no submodule. The task stays,
  initialises everything `.gitmodules` lists instead of `lib/platform` alone, and is red when there is no submodule.
- **`executable: true` on a `kind: file` entry** (si#1371): `build:fetch` leaves the file executable
  ([how](../../how/manifest/#a-file-from-outside-fetched-once-and-handed-to-the-build)). Without the key nothing changes.
- **`build:editor-binary` hands on its binary as a file** (si#1128): bind it with `produces: { file: <entry> }` and name
  the entry in an image's `contexts:`. The image is then refused when a project the binary was built over has changed
  since. A product that does not bind it sees no change.
- **The test report names the module of a test that two modules both have** (si#1373): `adds() [core]` and `adds() [app]`
  instead of `adds()` and `adds() [2]`. For TRX files and raw Allure results it also ends a loss: allure took two such
  results for retries of one test and showed only the last, so a red test could stand there green. The exit code of the
  test command was right all along. With one module nothing changes.
- **New tasks `build:model-projects` and `test:model-projects`** (si#692) run firn's steps in every project that
  `firn-workspace.toml` lists, with one verdict per project
  ([with what](../../with-what/phases/#test)). A derived CI can call them at the root, where the tasks for one project
  are red for want of a `firn.toml`.
- **With `handoffs: cache` a hand-off holds exactly the one expected file and is refused otherwise** (si#1389), before
  anything of it is written into the checkout. Each consuming job gets one more step, which checks that this holds on its
  machine ([how](../../how/manifest/#handoffs---files-between-jobs-through-the-actions-cache)).
- **A hosted platform cell takes a toolchain file from the run's cache only when the entry holds exactly the expected
  files** (si#1389). Otherwise a warning says so and the file is downloaded, as from an empty cache. A file over 2 GiB is
  not saved there.
- **A generated workflow over 500 KB is refused with its size and the way out** (si#1389): GitHub starts no job of such a
  file. The scripts of the steps above stand once in a file, under a YAML anchor, and every further step names it. An
  `actionlint` before 1.7.10 reports those lines as errors.
- **Generated workflows pin `actions/cache` by commit, with the version beside it** (si#1389), because these checks are
  written against what that version does. A tool that updates it in a generated file turns `test generated` red; it moves
  with the kernel.
- **The directory template says how an AsciiDoc document is laid out** (si#1396), and `support layout` names what stands
  elsewhere inside `src/adoc`. It refuses nothing, and a tree without `src/adoc` sees no change
  ([the parts, what docToolchain needs, and how to move](../../how/manifest/#an-asciidoc-document)).

**Also in this release:** the kernel pins its own 0.91.0 image (#1400). A test of the shared proxy no longer compares for
how many seconds a container runs (si#1338). The batch was built on the short names in delivery models (si#1363), which
came with 0.91.0.

## 0.91.0

This is M2.4 (every product on its model), the part before the products move.

**What a product has to do:** a product on YAML does nothing. A product on a firn model runs
`./<product>.sh support github workflows` and commits the result: the generated jobs name the firn image they pull. One
whose `firn.pin` names a version keeps that version.

**What changed in every release:**

- **A delivery model is written with imports and short names** (si#1363): `task = pack` where it was
  `task = product.myctl.myctl.pack`. `support model migrate` writes it that way, and `firn fmt` keeps it so. A model in full
  names works as before; one with short names needs v0.30.0 in the product's own `fmt` commands too
  ([short names](../../how/manifest/#from-yaml-to-a-firn-model)).
- **The kernel starts firn v0.30.0** (si#1363) where a product names no version of its own; it was v0.27.1. The machine
  pulls the new image once.

**Also in this release:** the kernel pins its own 0.90.0 image (#1397).

## 0.90.0

This is M3.4 (hand-offs without GitHub's artifact storage), the fourth part of M3.

**What a product has to do:** a product with a workflow the kernel writes runs `./<product>.sh support github workflows`
and commits the result. A product whose hand-offs fill GitHub's artifact storage writes `handoffs: cache` first; a runner of
its own then needs zstd, or on Linux docker, on its PATH.

**What changed in every release:**

- **`handoffs: cache` hands files on through the Actions cache** (si#1389) instead of GitHub's artifact storage, which
  refuses every upload once it is used up. The consuming job is red when the file is missing or is not the one that was handed
  on, and a run in which no job failed or was cancelled removes its own files. Without the key nothing changes
  ([how](../../how/manifest/#handoffs---files-between-jobs-through-the-actions-cache)).
- **The jobs that build what is published, and the one that fixes the release's commit, start from an empty workspace**
  (si#1384) on a self-hosted machine, as the publishing job does. They fetch the repository anew each time
  ([which jobs](../../how/manifest/#a-job-that-can-publish)).

**Also in this release:** the kernel pins its own 0.89.0 image (#1394).

## 0.89.0

This is M3.3 (one proxy per carrier), the third part of M3.

**What a product has to do:** nothing; without a `proxy:` nothing changes. A product that wants its environments under names
declares `proxy: {}` on the carrier, runs `deploy carrier`, gives the environment its `proxy:`, publishes the port in the
compose document on `127.0.0.1` only, and makes the DNS entry ([how](../../how/manifest/#proxy---names-instead-of-ports)). A
product that places `deploy:carrier` for a carrier with only `portainer:` renders its launchers again, so that they pass
the Portainer variables on.

**What changed in every release:**

- **Environments on one carrier are reached under names instead of ports** (si#1338). `deploy:carrier` sets up one
  shared proxy as a stack in the carrier's Portainer, `deploy:up` registers the environment's name, `deploy:down` frees it and
  `monitor:status` shows it. HTTPS is passed through, so a product keeps its certificate. The networks a name may be
  reached from stand in the manifest, and a name or a port somebody else holds is refused before
  anything changes.

**Also in this release:** the kernel pins its own 0.88.0 image (#1390).

## 0.88.0

This is M3.2 (one record of what runs), the second part of M3.

**What a product has to do:** nothing, if its backend is `docker` or `portainer`. A product with a backend of its own, a
containerlab among them, puts the record on what it starts ([how](../../with-what/phases/#monitor)); until then the new
tasks do not see its containers, and say so. To see and collect what runs, place the two tasks and render the launchers
again. What an older kernel started shows as "running, not recorded" until the next `up`.

**What changed in every release:**

- **`deploy:up` on the kernel's `docker` and `portainer` backends records what it starts, at the target** (si#1015, #1386): product, environment, backend, version, start time,
  and the instance and estate where the product has them. It stands as labels on the containers; for a Portainer stack
  as variables of the stack, `SIMPLON_DEPLOYMENT_...`, beside `SIMPLON_VERSION`. **`monitor:status`** shows
  it, and `deploy:down` takes the estate from it when the run names none.
- **`monitor:collect-logs` writes the log of every container of an instance** (si#684), selected by the record and not by
  a name prefix. Containers with not one readable log are red; no containers is said by name.

**Also in this release:** the kernel pins its own 0.87.0 image (#1385).

## 0.87.0

This is M3.1 (small gaps), the first part of M3.

**What a product has to do:** a product with a workflow the kernel writes runs
`./<product>.sh support github workflows` and commits the result. Archives of earlier runs keep their 30 days; if they
fill the account's Actions storage, delete them on the runs' pages. A C++ or .NET product with `layout: template: 1` that writes its build files with
the kernel runs the command again and commits what changed.

**What changed in every release:**

- **`support:disk-guard` makes room on docker's disk** (si#1055). A product places it, names its own two environment
  variables, and needs no guard of its own. It prunes dangling images and the build cache below the bar, never a
  volume, and says what it found and what it could not do ([the task](../../with-what/phases/#support)).
- **`build:cmake-files` and `build:dotnet-solution` read the directory template** (si#1367). With `template: 1`, which
  `init` writes, `src/cpp/net` and `src/cpp/app` were read as one target named `cpp`, or refused. Each folder below
  `src/cpp/` or `src/dotnet/` is a target now. Without the marker nothing changes
  ([the rules](../../how/manifest/#layout---where-your-tree-sits)).
- **Hand-off archives are kept 7 days, and 1 day for a dry run** (si#1382). It was 30 days for both. An archive counts
  against the account's Actions quota, and seven runs of a product with a large image filled it, so its release stopped
  at the upload. A failed publish can be rerun alone for a week
  ([the hand-off](../../how/releasing/)).

**Also in this release:** the kernel pins its own 0.86.0 image (#1380).

## 0.86.0

This is M2.3.5 (green means it was checked): three places that said nothing when something was missing.

**What a product has to do:** a product with `ci: prepare:` regenerates the workflows with
`./<product>.sh support github workflows` and commits them. They change only where a prepared command names a variable
under `env: pass:`, `token_from:` or `ci: env:`. Such a secret must be set in the repository's Actions secrets: the
release now checks it before the cut.

A product that squash-merges pull requests and runs `test release-notes` can go red on the bump. Add each number the
gate lists to the section it names, sections of past releases included, or raise `releases: complete_from:` above them
(si#1374).

**What changed in every release:**

- **A `ci: prepare:` command gets its variables** (si#1370). Its step was written without `env:` and nothing said so, so
  a command that reads a secret through `env: pass:` or `token_from:` ran without it. The step now carries the variables
  of the command, or of every leaf of an aggregate, in every derived workflow. The run's own `GITHUB_TOKEN` still
  reaches no preparation. A name no workflow can fill, or one name with two values in a prepared aggregate, is refused
  with `ci: prepare:` and the command named ([the rules](../../how/manifest/#a-product-with-no-workflows-ci)).
- **`test:model-verify` can be told that a project generates** (si#1375). firn exits 0 when it compared 0 output files,
  so a project that lost its targets stayed green. With `expect_output: true` under the command's `with:` that run is
  red, and so is one whose count the kernel cannot read. Without it nothing changes
  ([the task](../../with-what/phases/#test)).
- **`test release-notes` sees squash-merged pull requests** (si#1374). It read merge commits only, so a range of squash
  merges had "0 merges" and counted as complete. A squash is now held like a merge: the section names its `(#N)`, or the
  tickets in its title. A commit without a pull request is listed and stays green; a range that holds only such commits
  is red. `release notes` lists squash merges too. Ranges with merge commits only answer as before
  ([what counts](../../how/manifest/#releases---where-the-notes-live-and-from-when-they-are-complete)).
- **Collecting a large suite's results for the report is fast again** (si#1378). 0.85.0 compared every result file with
  every other, so a run that leaves over 100000 of them took 26 minutes longer. The time now grows with their number.

**Also in this release:** the kernel pins its own 0.85.0 image (#1376). The 0.85.0 notes say which pin is not in it
(#1369), and the 0.5.0 and 0.6.0 sections name one change each that they had left out (si#1374).

## 0.85.0

This release opens M2.3.4 (one directory template for the whole repository).

**What a product has to do:** nothing on YAML. A product already on a firn model moves it: `mkdir -p src/firn && git mv
delivery/model src/firn/delivery`, then a `delivery/firn.pin` to `src/firn/delivery/firn.pin`, then the rest of
`delivery/` is deleted. For the editor it adds the
[`firn.toml` of simplon's own model](https://github.com/marcozwyssig/simplon/blob/main/src/firn/delivery/firn.toml)
beside it. Only simplon was on a model (measured 2026-12-25). The launchers stay as they are.
Nobody has to move a directory: the template is reported, not enforced ([the steps](../../how/manifest/#moving-an-existing-product-to-the-template)
for a product that wants to). A product with the `claude` toolchain runs `./<product>.sh support claude md` and commits
the result.

For [one test report per run](../../with-what/test-levels/#one-report-per-run) (si#1368): regenerate the workflows with
`./<product>.sh support github workflows` and commit them; a product whose test levels run in several jobs gets a job
`test-report`. A `unit` command that runs ctest, `dotnet test` or a plain `pytest` through `toolchain:run` adds the option
that writes a result file (`--output-junit ctest.xml`, `--logger trx`, `--junit-xml=build/python/unit.xml`); without it
the report names the level as having left no results. `suites: report: merge:` lines keep working and can go where they
only named Gradle's or Maven's result folders.

**What changed in every release:**

- **One Allure report per run, over unit, system and acceptance tests** (si#1368). Every run that executes tests ends
  with one report, grouped by level; `test unit` alone gives the same with one level. Unit tests of pytest, Gradle and
  Maven get in without a plugin or a `merge:` line. A level that did not run, left no results, or whose CI job's results
  were lost stands in the report by name and never as green. In CI there is one report per workflow run, also when a job
  is red: where the levels run in several jobs, a last job `test-report` brings them together.
- **A product's delivery model lives in `src/firn/delivery/`** (si#1365), no longer in `delivery/model/`, and
  `support model migrate` writes it there. A model or a `firn.pin` at the old place is refused with the new place named.
- **The model opens in firn's editor from a fresh checkout** (si#1365). The committed `firn.toml` beside it makes it a
  firn project, and every start puts the metamodel it depends on below `build/firn/delivery/`. Before, those files were
  written once, by the migration, so another checkout never had them.
- **Another firn model in the same product keeps working** (si#1365), as long as a `firn.toml` at the repository root
  names its own folders and not all of `src/firn`
  ([beside another firn model](../../how/manifest/#the-manifest-as-a-firn-model)).
- **`support layout` covers the whole repository** (si#1366). It reads git's files, finds a component by its build file at
  any depth, and reports each folder outside `src`, the tests directory and the root list with its number of files. The
  last line is the number of files left to move. It still exits 0 on every tree it could read, so expect a longer report
  and no red step; a git that does not answer is red now instead of "0 undeclared".
- **`layout:` takes more** (si#1366): fourteen technology names instead of six, nested keys such as `java/shop/orders`, and
  a single file as a project. The names, the root list and the kernel's places are the firn package `simplon.layout`, which
  ships in the metamodel, so a blueprint can read them ([the tables](../../with-what/layout/)).
- **An orchestrator block can move** (si#1366): `git mv` the folder, then `simplon init --dir . --launchers-only --orch-dir
  <new>`. Before, that refused and named `init --force`, which refused as well and named `--launchers-only`.
- **`website: source:` defaults to `src/site`** (si#1366). A tree with a `docs/site` folder keeps that default.
- **`support toolchain python` excludes the product's own orchestrator block from the type check** (si#1366). It excluded
  the folder of older products, so a new product's check was red over the kernel's imports. The line is in the
  product's manifest, so one written before is corrected there: the folder after `--exclude` in `build analyse`.
- **The generated `CLAUDE.md` names `src/markdown/superpowers/`** (si#1366) as the place for plans and specs the agent
  skills write.
- **`template = 1` works in a firn model** (si#1366). Under `layout` it was typed as a text, so a model that said it was
  refused as a version the kernel does not know. A migrated model had it as an untyped entry and was not affected.
- **For people who work on simplon itself** (si#1366): the repository follows the directory template. The code and its
  tests are in `src/python/`, `firn.toml` is in the root, and `docs/`, `deploy/orchestrator` and `deploy/ci-hosts` are
  gone; the README says what stands where. The first command makes a new venv in `src/python/orchestrator/`, and the
  old `deploy/orchestrator/.venv` can be deleted. The wheel holds the same files as before.

**Not in this release:** the pin of the kernel's own 0.84.0 image (#1369). It was replaced by the pin of 0.85.0 (#1376).

## 0.84.0

This release continues M2.3 (what the products asked for).

**What a product has to do:** regenerate the launchers with `./<product>.sh support launchers` and commit both files,
and again after adding a `token_from:`.
A product whose `requirements.txt` reads a variable that a command declares under `env: pass:` gives the install a name
no command declares. No reachable product does that (measured 2026-12-25).

**What changed in every release:**

- **`build:fetch` reads a release asset of another private repository** (si#1057, asked for by netctl and firn).
  A `kind: file` entry names the secret in `token_from: TOOLS_TOKEN`: the variable's name, never the token. The step
  that fetches the entry gets it from the Actions secret of that name, and by hand it comes from the environment. It goes
  to GitHub's API for that repository and nowhere else. When it is missing or does not see the repository, the message
  says so and names the permission it needs
  ([the key](../../how/manifest/#a-file-from-outside-fetched-once-and-handed-to-the-build)). It was measured against a
  local stand-in for GitHub, not against a private repository. The checksum stays the one the manifest pins;
  reading it from a `SHA256SUMS` file was decided against.
- **A declared name reaches the kernel's process only** (completes si#757). A name a command declares under
  `env: pass:` is on the kernel's own line and not on the dependency install's, now also when it starts with the
  product's prefix or is one the launcher forwards anyway. The venv route's install runs without the declared names
  too ([what crosses](../../how/manifest/#a-commands-env-pass---the-variables-that-cross-to-its-toolchain)). The
  `.cmd` launcher does the same; it was checked as text, not run on Windows.
- **`support:firn-regions-move` names the refusal when firn also warns** (si#1362, reported by cleon-firn). One warning
  beside firn's refusal of a pair made the task give the general reason of exit code 4 instead. The exit code and the
  tree were always right.

**Also in this release:** the kernel pins its own 0.83.0 image (#1364).

## 0.83.0

This release opens M2.3.2 (phases in the TUI).

**What a product has to do:** nothing. A script that calls `deploy up` or `deploy carrier` from a terminal passes
`--no-tui`, as it does for a plan: the UI stays open until somebody types `q`.

**What changed in every release:**

- **`deploy:up` and `deploy:carrier` show their phases in the TUI** (si#1335, on an observation by biz-cockpit). At a
  terminal you see which phase runs, which are done and which failed, and a failed one is named with its log. With
  `--no-tui`, in CI, in a pipe and inside a plan the output is what it was. The API token `deploy:carrier` shows once
  appears after the UI has closed, and in no log. A product's own command, or its own deployment backend, declares
  phases with `run_phases` ([which tasks draw them, and how](../../how/running/#a-single-command-with-phases-shows-them-too)).
- **`release:github-draft` moves a reused draft to this run's commit** (si#1358, reported by firn). A release that
  failed after its draft was made kept the commit of that first run as the draft's target, and the published release
  named it. The tag, and with it what was built, was always right. The dry run names the commit in both cases.

**Also in this release:** the kernel pins its own 0.82.0 image (#1357).

## 0.82.0

This release opens M2.3.1 (the artifact kinds as firn classes).

**What a product has to do:**

- **A product on a YAML manifest** has nothing to do.
- **A product with a delivery model** (today only simplon) rewrites its artifacts when it raises the kernel (si#647).
  Until then every command stops with firn's E200 at the old lines:
  - `artifacts x typeOf simplon.pipeline.Artifact { kind = simplon.vocabulary.test_result ... }` becomes
    `artifacts x typeOf simplon.vocabulary.TestResult { ... }`, without `kind`.
  - `entry registry typeOf simplon.pipeline.Value { text = "ghcr.io/x" }` becomes `registry = "ghcr.io/x"`. A list is
    `platforms = "a", "b"`, a mapping is one block per key: `build_args VERSION { text = "3" }`. `modules` of a maven
    artifact and `name` of an image are a block: `modules { texts = "a" }`.
  - `accepts = simplon.vocabulary.directory` on a port becomes `accepts = simplon.vocabulary.Directory`.
- **A project that builds on the published metamodel** (`info.zwyssig.simplon:simplon-m2`) and names `ArtifactField`,
  `Registry`, `Artifact`, `TestResult` or `Release` of `simplon.pipeline`, or a kind by its old name, moves to the new
  names.

**What changed in every release:**

- **The artifact kinds are firn classes** (si#647). In a delivery model an artifact is of its kind, and its keys are
  properties: `artifacts kernel typeOf simplon.vocabulary.Image { dockerfile = "Dockerfile" }`. firn itself now refuses
  a misspelt key, a value of another shape, a kind that does not exist and a port bound to an artifact of another kind,
  with the file and the line. Until now only the loader did, without either.
- **The firn tasks take a library jar** (si#1341, asked for by cleon-firn): `build:model`, `test:model`,
  `test:model-verify`, `test:model-format`, `support:firn-fmt` and `build:model-decorate` take a `kind: file` artifact
  as `library` and hand it to firn as `-cp`. `build:model-binary` passes its path to the project's Gradle build as the
  property `library`, with no network. A jar that is not there or is no firn library is red and named before firn
  starts.
- **`support:firn-regions-move` is new** (si#1351, asked for by cleon-firn): after a rename in the model it carries the
  hand-written regions of the old file into the new one and deletes the old file, with firn's `regions move`. Name each
  move as `--pairs <old>=<new>`; `--check` lists them and writes nothing. Without pairs it says "nothing to move" or
  names the files firn keeps. It is offered, not placed, and needs firn v0.29.0; an older firn is told so
  ([what it answers](../../with-what/phases/#support)).
- **`release:maven` survives a lost connection** (si#1355, seen in firn's release). A file whose upload got no answer is
  read back and, when it is not there, sent again, up to four attempts, each one printed. If it still gets no answer,
  the message says so; until now it said "HTTP 1" and pointed at token scopes. A refusal by the registry is not repeated.

**Also in this release:** the kernel pins its own 0.81.0 image (#1353).

## 0.81.0

This release opens M2.3 (simplon starts from its model).

**What a product has to do:**

- **A product that commits `editor/`** runs its `support firn editor` again and commits what it wrote, before it raises
  firn to v0.29.0 (si#1350). From that version on firn's builder image gives `firnBinary` only to a build that applies
  firn's Gradle plugin, so `build:editor-binary` is red with the old file.
- A manifest that pins a single value to a list parameter is refused with the line to write; no manifest we could read
  does.

**What changed in every release:**

- **simplon's own manifest is a firn model** (si#1345, part of si#456): `delivery/model/simplon.firn` replaced
  `simplon.yaml`, written by `support model migrate`. The manifest is the same document and `help` is the same. In a
  checkout of simplon every command now needs docker, `help` included.
  The export of the same manifest that simplon committed beside it (si#346) is gone: every start checks the model.
- **The commands around a product know a manifest that is a firn model** (si#1346): `simplon init` writes no YAML beside
  a model, `support toolchain` prints the firn lines to add and names the file, and the workflow census counts a product
  in either form. It now names a repository that has a launcher and neither form. What firn says about a model it
  accepts, a warning above all, is shown at the start.
- **A single value pinned where a command takes a list is refused at load** (si#1347), with the line to write. Until now
  `with: { extra: "x.db" }` was taken apart into letters.
- An empty repository no longer turns the workflow census red (si#1348).
- **The firn editor's project applies firn's Gradle plugin** (si#1350, reported by cleon-firn), without a version: the
  builder image resolves the one it holds. Every builder the kernel accepts (v0.27.1 or later) holds it, so the oldest
  accepted version stays the same.
- **`test:release-notes` tells another repository's ticket from the product's own** (si#1352, reported by cleon-firn).
  `netctl#12` and `owner/repo#12` are no longer asked for as `#12`, and no longer stand for it in the notes. `#12`, a
  two-letter prefix such as `si#12`, and the product's or repository's own name count as before. A merge that names only
  a foreign ticket counts as naming none.

**Also in this release:** the kernel pins its own 0.80.0 image (#1344).

## 0.80.0

This release closes M2.2 (the model as an interface). A product can write its manifest as a firn model instead of YAML.

**What a product has to do:**

- **Nothing changes for a product on YAML**, with one exception: a product that places `support:nexus` without `params:`
  types `support nexus <member>` instead of `--member` (si#1332).
- **A product that commits the model of `support manifest model`** writes it anew with that command (si#1219). The
  metamodel changed: `CommandWith` is gone (`with` holds a `Value`), `Carriers.carrier` and `Workflows.workflow` are
  `entry`, `Product.tasks` holds a `ProductTask`, and `Suites.gates` holds `SuiteGate`s.
- **Do not move to a model yet when CI has macOS or Windows cells.** Such a workflow is refused at generation until
  M2.4 (si#1334).

**What changed in every release:**

- **A product's manifest can be a firn model** (si#1219, part of si#456). `support model migrate` replaces
  `<product>.yaml` with `delivery/model/<product>.firn`, comments included, once firn has made the same manifest of it.
  Where the two differ it names the first difference and writes nothing.
- **Such a product starts from its model** (si#1333). Every run starts firn's docker image once, and the commands of a
  plan take the result of their run, so nothing generated is committed. Every command then needs docker, `help`
  included. The kernel names the firn version; `delivery/firn.pin` names another one.
- **`support model show` is new** (si#1333): it prints the manifest a start works with, from YAML or from a model.
- **Each derived job of such a product gets the firn image before its first start** (si#1334). A refused read is red
  and names the way out. Workflows of products on YAML do not change.
- **simplon's metamodel is published as a firn library** (si#1272, requested by cleon-firn):
  `info.zwyssig.simplon:simplon-m2` in this repository's Maven registry, at the kernel's version. It is read with firn's
  `-cp`, and every reader needs a token with `read:packages`. `build:m2-library` is new and writes the same jar from the
  installed kernel, and `test:manifest-model` takes it as `library` and is red when it is another kernel's.
- **`release:nuget` sends the package itself, with the credential from the first byte** (si#1340, reported by firn).
  `dotnet nuget push` sends the whole package without credentials first, and a feed that does not read that request held
  the push until its time limit. The kernel makes one upload now, with a time limit that grows with the package, and
  then asks the feed for the version: one that does not appear with the tested content is red. A push needs no `image:`,
  no `nuget.config` and no docker any more; an entry that has them keeps working. `--dry-run` finds the push address
  and says that the write itself is not rehearsed. A push to GitHub's own feed is measured only by a real release.
- **`deploy up` on an existing Portainer stack deploys the `repository:` the manifest names** (si#1337, reported by
  biz-cockpit). Until now a changed `ref:` ran the old one while the message named the new. A changed `url:` or
  `compose:` is written to the stack first: Portainer 2.45.0 takes it, 2.27.0 and 2.33.0 do not, and there `deploy up`
  refuses before deploying and says what to do. The closing line names what Portainer reports it used.
- **A stop while a child process is being started no longer leaves it running** (si#1330).
- **A derived lab job can publish the container logs of each test phase as it ends** (si#1324): `suites:
  logs_command:` names the command that writes `suites: logs:`. Without the key nothing changes. The logs are published as
  they are written, so check what they contain first.
- The unit suite no longer carries a product context from one test into the next (si#1326).

**Also in this release:** the kernel pins its own 0.79.0 image (#1342). si#1336 came out with 0.79.0 already.

## 0.79.0

This release closes M2.1 (a product is its manifest).

**What a product has to do:**

- **Every product** re-renders its launchers with `support launchers` after the bump (si#671).
- **A product that uses `support firn editor`** places it itself (si#1061), under `support: groups:`, by hand or with
  `support toolchain firn <version>`:

  ```yaml
      firn:
        commands:
          editor: { task: "support:firn-editor" }
  ```

  Elsewhere the command is gone. cleon-firn is the one reachable product that uses it.
- **netctl** generates its CLI module again with `support tasks generate` (si#1061, si#1336).

**What changed in every release:**

- **A product needs no package of its own** (si#671). `simplon init` writes no Python any more: the launcher runs
  `python -m simplon.cli.product`, which assembles the CLI from the manifest.
  - A product with an `orchestrator` package keeps running it, unchanged.
  - To give it up, bump the pin, delete the package except the modules an `impl:` names, and run
    `simplon init <product> --dir . --launchers-only`. A deployment backend is then registered by such a module.
  - The launcher says which of the two it runs, so a package that is missing or does not import stays a failure.
- **`deploy:run` hands its extra arguments on word by word** (si#1336, reported by biz-cockpit). `deploy restore
  <file>` ran with the file name taken apart into letters. The kernel now reads a quoted list annotation like an
  unquoted one, in a product's own functions too. A parameter whose annotation a command line cannot write refuses a
  text by name instead of handing it on; bind it with `with:`.
- **`test:plantuml` is new** (si#1328, requested by cleon-firn): it renders every `.puml` file and every `[plantuml]`
  block of the `.adoc` files in a pinned PlantUML image and names each diagram that does not render, with file and
  line. A block that never closes is named too, and no diagram found is red. The container has no network unless the
  manifest names one.
- **`test:model-verify` is new** (si#1242, requested by cleon-firn and netctl): `firn verify` over the committed tree,
  red when a generated file differs, is missing or is no longer produced, or when a model file is not in canonical
  form. A derived CI runs it before anything that regenerates. `support toolchain firn` offers it.
- **`support manifest model` writes firn's canonical form** (si#1242), so a committed model passes that check.
- **The task coordinates have a [generated page](../../with-what/coordinates/)** (si#562), with the command words of
  the tasks every product gets.
- **`--help` describes four parameters it left out** (si#1120): the user of `runner:privileges`, the member of
  `support:nexus`, the assets of `release:github-attach` and the target of `tasks:generate`. A test holds the
  catalogue's parameters to what the tasks take.
- **The kernel's architecture test passes on a fresh checkout** (si#1159).

**Also in this release:** the kernel pins its own 0.78.0 image (#1327). The changes and these notes came through
#1331, the canonical form of the kernel's own model through #1329.

## 0.78.0

This release closes M1.6 (releases per platform, pages that follow).

**What a product has to do:**

- **Every product with derived workflows** re-renders them with `support github workflows` after the bump.
- **A product that places `release:nuget`** binds the test result of its package, or the manifest does not load
  (si#1315). firn is the one reachable product with the task, and it does. A plain library package gets that result
  from the new `test:nuget`; a .NET tool package needs a task of the product's own that writes it.
- **A product that begins to use `also:` on `release:artifact`** re-renders its launchers once (si#1163).
- **cleon and asbundle** can replace their hand-written release workflows with derived ones; how/manifest.md says what
  the manifest declares (si#1286).

**What changed in every release:**

- **A release per platform** (si#1286, requested by cleon and asbundle; Marco's decisions). An aggregate under
  `ci release` may declare `ci: { platforms: [...] }`: release.yml then builds, tests and publishes on each platform
  the dispatch names, with no version to type. An aggregate with `ci: { cells: [...] }` runs once after them and takes
  the named platforms' files, for an image of two of them, say.
- **`tag_from: { file:, key: }`** on a `kind: directory`, a `kind: image` or an `assets:` entry reads the tag the
  build wrote (si#1286). A file or a key that is not there is red and named.
- **Two silent defects are refused at generation** (si#1319). A `platforms:` aggregate that a release aggregate plans
  ran on one platform, and nothing said so. A publishing step in a CI matrix has a token that only reads, so it was red
  in every cell. A member of a release with `platforms:`, `python:` or `routes:`, a single command included, is refused
  for the same reason. No reachable manifest has one.
- **A website that includes an artifact follows its releases** (requested by cleon).
  - `release:artifact` takes `also: [latest]`, as `release:image` does (si#1163). Anything but a list is refused now,
    for both: `also: latest` used to publish the tags l, a, t, e and s.
  - With `pages: push`, the release starts pages.yml after the publish, on the newest line only, and says so when it
    does not (si#1223).
  - With `pages: release`, the docs job waits for every job that publishes what the site includes (si#1320).
  - `docs:site` is handed the token in ci.yml too, and only when the site includes an artifact from GitHub Packages
    (si#1298).
- **A re-run job of an older release no longer moves `latest` back** (si#1322). Before a pointer moves, origin is asked
  again whether the release is still the newest.
- **`release:nuget` holds the package to its test record and to the feed** (si#1315, requested by firn). A version the
  feed already has with the same content is done, with other content it is red; `--skip-duplicate` made both green. It
  takes `dry_run`, and `build:nuget-pack` empties its folder of older packages.
- **`test:nuget` is new** (si#1315): a project restores the packed file and builds against it.
- **`test:homebrew-binary-formula` hands no token to the brew container** (si#1316, raised by firn). The host downloads
  the asset and compares it; in the container brew fetches from a stand-in for GitHub.
- **A derived lab job publishes each test phase's results as it finishes** (si#1279, requested by netctl), so they are
  kept when the job ends at its time limit. Container logs still leave at the end only (si#1324).
- **`support:firn-fmt` is new** (si#1317, requested by cleon-firn): it writes what `test:model-format` only reports, and
  the red check names the product's own command for it. The check also tells a file firn cannot parse from an
  unformatted one.

## 0.77.0

This release closes M1.5 (kernel hardened).

**What a product has to do:**

- **Every product with derived workflows** re-renders them with `support github workflows` after the bump. The way an
  artifact crosses from one job to the next has changed (si#1311).
- **A product that places a `toolchain:run` in a job that can publish** declares what the command writes, with
  `produces:` (si#1311). Generation refuses it otherwise, and names the workflow, the job and the command. firn is the
  one reachable product concerned.
- **A product that uses `test:wheel`** checks its `argv:`: the command runs in an empty directory now, and a first word
  that is a path is refused (si#1304). No other reachable product uses the task.

**What changed in every release:**

- **What builds and what publishes are kept apart** (si#1311, raised by firn's security review; Marco's decision).
  - An artifact from another job is taken in through an empty directory, checked, and only its declared path goes on.
  - In a job that can publish, the kernel's container builds run in a throwaway copy of the tree, and only the
    declared output comes back. Measured on firn's tree: the copy takes 0.4 s, and all 185 uploaded files are
    byte-identical.
  - On a self-hosted machine such a job starts with an empty workspace.
  - how/manifest.md lists what this does not cover, builds that run directly on the host among them. No kernel can
    stop a build from putting bad content into its own artifact.
- **`build:fetch` takes `mirrors:`** beside `url:` (si#1299, requested by netctl). They are asked in order when the
  primary does not deliver, and the same sha256 must match. A wrong sha256 from any source is red at once. A mirror that
  is an asset of the product's own private release is fetched with the run's token, which only `build:fetch` holds.
- **A stop reaches every program the kernel started** (si#1310): `run_stream` hands SIGTERM, SIGINT and SIGHUP on,
  waits up to 9 s, says so, and then kills. Off the main thread, as in the TUI, that is still not so.
- **On Windows a time limit holds while a large input is still being written** (si#1305). Measured on windows-latest
  with a 4 s limit: 25 s before, 4 s after.
- **`test:wheel` tests the wheel and never the checkout** (si#1304). It runs without `PYTHONPATH` and `PYTHONHOME`, and
  it compares the sha256 of what pip installed. `test:host-file` drops the same variables.
- **The refusal census sees more** (si#1303, si#1313). The number on with-what/rules.md rises because the census now
  counts refusals that were always there, and stops counting one twice. The new refusals of this release come from
  si#1299 and si#1311 only.

**Product tickets left this repository:** the migrations to derived workflows are tracked in the products' own
repositories now (Marco, 2026-12-23).

**New in M1.6:** si#1315 (`release:nuget` compares no bytes) and si#1316 (the Homebrew formula test hands a token to
its container), both reported by firn.

**Also in this release:** the kernel pins its own 0.76.0 image (#1314). The changes and these notes came through #1318.

## 0.76.0

This release closes M1.4 (release and pages gaps closed). Most of it came from firn's first real runs of 0.74.0 and
0.75.0.

**What a product has to do:**

- **Nothing, to keep working.** No manifest line has to change.
- **Every product with derived workflows** re-renders them with `support github workflows` after the bump.
- **firn:** `build:maven-pack` gets no token any more (si#1309). `removes:` on its two shared `gen` blocks lets the
  acceptance level run last again (si#1292). The two Homebrew formula leaves can rehearse now (si#1300).
- **A product that places `build:maven-pack` and resolves private dependencies while packing** finds no token in the
  container. No reachable product does; si#1309 says what reopens that.

**What changed in every release:**

- **`build:maven-pack` runs the product's Gradle build without a token** (si#1309, raised by firn's security review;
  Marco's decision).
  - In 0.75.1 the run's token reached the Gradle container, and in a release job that token can write. The task
    neither asks for one now nor passes one on. `release:maven` keeps its token on the host.
  - Measured on firn's tree: all 185 uploaded files are byte-identical without the token.
  - Not closed by this: the build can still write into the tree that later steps of the same job run from (si#1311).
- **`release:maven` can be re-run** after a partial upload (si#1284, requested by firn).
  - Files already in the registry are compared by sha256 with the staged bytes. The same bytes count as done, missing
    files are uploaded, and one different file refuses the release before any upload. A registry that answers for only
    a part of the files uploads nothing.
  - A dispatch dry run probes the registry with the run's token, reading only. An answer that is neither yes nor "not
    there" is red.
  - Two packs of firn's tree gave identical bytes for every uploaded file.
- **The Homebrew binary formula leaves rehearse without a release asset** (si#1300, requested by firn).
  - On a dry run they render with a placeholder url, run `brew audit` and `brew style`, and name what they did not
    check. The tap refuses such a formula.
  - They run where the product's release aggregate places them. how/releasing.md lists the orders and what each risks.
- **`release:push-image` repeats a copy that ghcr.io answers with "not found"** for a manifest it has just stored
  (si#1306). That turned v0.74.0 red once and v0.75.1 three times. Any other failure stays red at once.
- **A limit on Windows ends everything the child started** (si#1302, reported by firn). Every program runs in a job
  object there. Measured on windows-latest: a call with a 5 s limit returned after about 60 s before, and after 5 s
  now. The Windows Installer service, WMI and a program that asks to leave are not reached. On Linux and macOS the
  wait after a stop is bounded now too.
- **`test:host-file` removes what `removes:` names** after a green run (si#1292, requested by firn).
  - The guard for `written:` and `removes:` is asked again directly before each removal. Before, a run that replaced a
    parent directory by a link could make a green run delete outside the product; that was so since 0.74.0.
  - Refused as well now: git's own directory, a submodule's files, and a tracked file under another spelling on a disk
    that ignores case.
- **`test:denylist` takes an allow pattern per needle** (si#1211, requested by firn): `{ needle, allow }`. The pattern
  is case-sensitive, and the run prints how many occurrences it allowed. No message prints a needle or a path that
  holds one.
- **`support install --firn-editor none`** makes a host without VS Code green (si#924). The choice is remembered per
  host. A `firn.toml` that cannot be read still fails.
- **Host jobs in release.yml and `python:`, `routes:` and `platforms:` cells get `packages: read`** when a leaf
  declares it (si#1301). A `ci: prepare:` command gets no token, and the docs say so.
- **The hint for `support:ci-*` is gone** (si#1220): no reachable manifest uses the old names. An old name is refused
  as unknown, with the valid names listed.
- **simplon's hand-off canary is retired** (si#1119). The derived ci.yml hands the wheel to a Python 3.14 job of its
  own and tests it there. The design spec lists what the canary proved and nothing proves on a push now.

**Closed without code:** si#1135 (the ghcr.io login; measured in cleon-firn's release).

**Moved to M1.5:** si#1163 and si#1223, to be measured with cleon. **New in M1.5:** si#1296, si#1298, si#1299, si#1303,
si#1304, si#1305, si#1310 and si#1311.

**Also in this release:** the kernel pins its own 0.75.1 image (#1308). The changes land through #1307 and
#1312; these notes came through #1312.

## 0.75.1

A patch for one defect, found by an audit before any release hit it.

**What a product has to do:**

- **Nothing, to keep working.** No manifest line has to change.
- **A product that places `build:maven-pack`** (firn), `build:nuget-pack`, `build:nuget-restore` or
  `build:conan-cache` re-renders its workflows with `support github workflows` after the bump. The fix is in the
  rendered step, so the bump alone does not bring it.

**What changed in every release:**

- **The build tasks that read GitHub Packages carry the run's token** (si#1278).
  - All four ask for a GitHub token, but none declared `token: github`, so the derived step got no `GITHUB_TOKEN` and
    the task refused, unless the runner had a `gh` login of its own. They now declare the token and `packages: read`.
  - A test derives the tasks that reach the token from the code, and fails when one of them declares none.
  - Rendered from firn's manifest: the `build maven-pack` step in release.yml carries the token now. No real run has
    been measured yet; firn's next rehearsal is the first.

**Still open:** a host job inside release.yml and a `python:`, `routes:` or `platforms:` cell in ci.yml hand the token
over without `packages: read` (si#1301, M1.4; no reachable product places one of the tasks there). A `docs:site` leaf in ci.yml gets no token when the site declares an `include:` (si#1298, M1.5; no
reachable product declares one).

**Also in this release:** the kernel pins its own 0.75.0 image (#1295). The change and these notes came through #1297.

## 0.75.0

This release closes M1.3 (native installers: MSI, Chocolatey, Homebrew). Every part was built for firn, which is
private. Nothing in it has run on a real macOS or Windows runner yet: the first firn run on this version is the
measurement, and the docs list what only that run can tell.

**What a product has to do:**

- **Nothing, to keep working.** No manifest line has to change.
- **A product that wants a native installer** declares it: an `msi` entry with `build:msi` and `test:host-msi` on its
  Windows host job, a `nuget` entry with `build:choco-pack`, `test:choco` and `release:nuget`, or a formula with
  `build:homebrew-binary-formula`, `test:homebrew-binary-formula` and `release:homebrew-tap`. Then it re-renders its
  workflows with `support github workflows`.
- **A product that uses `build:nuget-pack` or `release:nuget` with an explicit `--tag`** now has `vX.Y.Z` mapped to
  `X.Y.Z`, and any other tag refused. No reachable manifest uses a nuget task.

**What changed in every release:**

- **`build:msi` and `test:host-msi`** (si#547, requested by firn; Marco's decisions of 2026-12-19).
  - A new kind `msi` refines `file`, so `release:github-attach` takes it with its `.sha256`.
  - The kernel writes the WiX source: a per-machine install into Program Files, the directory added to the system
    PATH, and MajorUpgrade with an UpgradeCode derived from the product name. WiX 3.14 comes from a pinned
    `toolchains:` zip, cached through si#1265.
  - Without a release tag, the describe's `vX.Y.Z` prefix is the version, and the log says it is not a release.
  - The test installs silently, then checks the PATH and `--version` in a fresh shell, uninstalls, and checks that
    everything is gone. It refuses to run beside an existing install or a related product. An empty read is never
    taken as "gone". The installer is unsigned (si#687).
- **`build:choco-pack` and `test:choco`** (si#530, requested by firn).
  - The MSI is embedded in a Chocolatey package, packed on the Windows host cell, and pushed by the existing
    `release:nuget` with `dry_run`. No new kind.
  - `release:nuget` and `build:nuget-pack` now map a release tag `vX.Y.Z` to `X.Y.Z` (the si#1216 fix, which nuget
    never got).
  - Chocolatey refuses `<repository>` in a nuspec (CHCU0002). Whether a push with the run's token can create such an
    unlinked package is measured by the first release.
- **`build:homebrew-binary-formula` and `test:homebrew-binary-formula`** (si#1268, requested by firn).
  - The formula installs the native binary from its private release asset. Its url is the asset's API url, which
    exists while the release is a draft. The kernel renders a download strategy into the tap beside the formula.
  - `release:github-attach` records each asset's `api_url`.
  - `release:homebrew-tap` skips the PyPI re-check for such a formula, and commits the strategy before the formula.
  - The macOS host job installs and tests a `file://` twin; the release job runs audit, style and `brew fetch`
    against the draft asset. The desc is the repository description when brew's rules accept it, otherwise
    "Command-line tool for <product>", with a warning.
  - Measured in the pinned brew image with firn's real private asset. Not measured: reading a draft with a workflow
    token, the asset id after publish, a private tap, and a real macOS run.

**Tickets:** winget split out as si#1290 and "simplon as a Chocolatey package" as si#1291 (both M5). si#835 closed
under Marco's decision that firn publishes nothing. firn's `.firn-cache` request is si#1292 (M1.4).

**Still open:** si#1278, si#1284, si#1292, si#1285, si#1286, si#1290 and si#1291.

**Also in this release:** the kernel pins its own 0.74.0 image (#1289). The changes land through the batch #1293.
These notes came through #1294.

## 0.74.0

This release closes M1.2 (native host builds that hold).

**What a product has to do:**

- **Nothing, to keep working.** No manifest line has to change.
- **A product with host jobs on a GitHub-hosted platform cell** (firn's macOS and Windows jobs) should re-render its
  workflows with `support github workflows` after the bump, to get the download cache and the comparison across
  cells (si#1265, si#1261).

**What changed in every release:**

- **A host cell restores its toolchain downloads by pinned sha256** (si#1265, reported by firn; Marco chose the cache
  over a retry).
  - A derived job on a platform cell gets an `actions/cache/restore` step after the arch check and an
    `actions/cache/save` step at the end, for each `toolchains:` file its leaves name. The key holds the sha256 and a
    hash of the url and file name, so a hit is always an entry the kernel accepts. The save runs on a miss even when a
    later leaf is red.
  - A restored file is still checked by its sha256 and its recorded url before use.
  - A failed download now says the attempt, the time, and what the cache held. A download is not retried; the
    rejected retry and what reopens it are in how/manifest.md.
  - Not yet measured on a real macOS or Windows runner.
- **release.yml names the test cases that fail on some host cells only** (si#1261, requested by firn; Marco's
  options A, P1, R3).
  - Each host job uploads its advisory `test:host-gradle` record. It never turns the job red, so it cannot hold the
    release.
  - A derived job `advisory-across-cells` on ubuntu-latest compares the records by `target:`. It names the cases that
    fail on some cells and pass on others, the cases that one record has and another lacks, and every cell with no
    record. A missing record is never read as passed. The job always succeeds and nothing needs it.
  - CI compares nothing, because no CI run holds two cells. The rejected alternatives and what reopens them are in
    how/manifest.md.
- **`test:host-file` removes its `written:` tree after a green compare** (si#1273, reported by firn).
  - A red compare or a red run keeps the tree as evidence. A removal that fails or leaves anything behind makes the
    verdict red. The record's `tree:` carries `removed:`.
  - Two Windows limits are recorded as unmeasured: a handle held on a fresh file, and read-only files.

**Closed by audit:** si#447 (cmake and dotnet split out as si#1285, M4) and si#686 (it reopens if firn's next release
cut lacks a binary; the per-cell release split out as si#1286, M1.5).

**Still open:** si#1278, si#1284, si#1268, si#547, si#530, si#1285 and si#1286.

**Also in this release:** the kernel pins its own 0.73.0 image (#1283). The changes land through the batch #1287.
These notes came through #1288.

## 0.73.0

This release closes M1.1 (tested Maven releases, Gradle plugins included).

**What a product has to do:**

- **Nothing, to keep working.** No manifest line has to change.
- **A product that copies a file out of its own private image** (`build:image-file --source registry`, as cleon-firn's
  editor file) should re-render its workflows with `support github workflows` after the bump: the derived step now
  carries the run's token (si#1276).
- **A product with a Gradle plugin in an included build** lists the plugin under `modules:` and its id under
  `gradle_plugins:`. The build must take the version the kernel passes (`-Pversion`) rather than a default of its own
  (si#1269).

**What changed in every release:**

- **`build:maven-pack` stages every build of the composite** (si#1269, requested by firn; Marco's option A).
  - The kernel's init script already reached included builds; only the task selection was missing, because a bare
    task name on the command line runs in the root build only. The init script now registers `simplonStage` in
    every build, depending on that build's staging publications and on each included build's `simplonStage`, and
    the pack runs `gradle simplonStage`. No manifest key.
  - Measured with a real Gradle on a root module, an included plugin build with its marker, an included
    multi-project build and an included build without maven-publish, with and without `--configuration-cache`.
  - A build-logic build that applies maven-publish is staged too; `test:maven` and `release:maven` read only the
    declared coordinates. A cyclic composite now fails loudly with Gradle's own message instead of staging part of
    it. Rejected alternatives (a manifest key naming the included builds, parsing the settings script) and what
    reopens them are in how/manifest.md.
- **`build:image-file --source registry` reads a private package** (si#1276, reported by cleon-firn's release
  v0.2.0).
  - The task declared no `token: github`, so the derived release step got no token, the copy's own scoped login had
    nothing to log in with, and a private package answered 401. It now declares the token and `packages: read`,
    as `build:image` has since si#1235.
  - The copy's login and its advice ask for read access (`read:packages`, `permissions: packages: read`, role Read),
    not write. A refused login still reads anonymously with a warning, so a public package keeps working.
  - Other tasks that may read GitHub Packages without declaring the token are si#1278.

**Still open:** si#1278, si#1268, si#547, si#530, si#1261, si#1265, si#1273, si#686 and si#447.

**Also in this release:** the kernel pins its own 0.72.0 image (#1277). The changes land through the batch #1281.
These notes came through #1282.

## 0.72.0

**What a product has to do:**

- **Nothing, to keep working.** No manifest line has to change. A product that places `build:editor-binary` needs a
  `firn-builder` image tagged v0.27.1 or later (si#1262); the only reachable placement, cleon-firn, is on a later one.
- **To publish a Maven artifact with `release:maven`, place a `test:maven` leaf on it and bind its result as
  `evidence:`** (si#1239). Rule 6 refused `release maven` until now, because no test produced a result about a
  `maven` artifact.
- **A Gradle plugin's marker is declared with `gradle_plugins: [<plugin id>]`** on the `kind: maven` entry.

**What changed in every release:**

- **`test:maven`: a test result about a staged Maven artifact** (si#1239, requested by firn for firn#1595).
  - It checks every file in each coordinate's version directory, checksums excepted: jars of every classifier,
    the POM and `.module`. Green when each module has its jar and POM, no jar carries a forbidden classifier
    (`forbid_classifiers`, default sources and javadoc) or a forbidden entry (`forbid_entries`, default
    `**/*.java`), each POM names its own coordinate, and every staged checksum names exactly the digest of its
    file.
  - Red for a missing or unreadable file, nothing staged at the version, or an empty module list. The record has
    one run per coordinate, its id naming every file with its sha256, and is written on red too.
  - A snapshot version is refused by `test:maven` and `release:maven` with a diagnosis (Marco's decision): Gradle
    stages snapshots under timestamped names, and these tasks publish only what a test ran. A product that wants
    snapshots through `release:maven` reopens it.
- **`release:maven` publishes only what `test:maven` ran** (si#1239; it joins `COMPARES_EVIDENCE`).
  - It reads each version directory once, holds the whole file set against the bound record before asking for
    the token, and uploads exactly those bytes. A re-staged, added or missing file is refused before the first
    upload. Checksums are computed from the uploaded bytes; no staged checksum file is sent.
  - The module-level `maven-metadata.xml` is no longer uploaded. si#436 measured GitHub serving its own when one
    was uploaded; a release with none uploaded is unmeasured, and the first real upload will show it.
  - `release:maven` takes `dry_run` (`-n`), in si#1251's shape: every check and the registry's "is this version
    taken?" with the real token, the file list, and no upload. A promotion rehearsal, which has no token, skips it.
- **`gradle_plugins:` on `kind: maven`** (si#1239, Marco's option B'). The kernel derives each marker
  `<id>:<id>.gradle.plugin:<version>`, expects a POM and no jar there, and `test:maven` checks that the marker POM
  depends on a module of the entry staged with a jar. Modules keep the strict jar plus POM rule, so a marker never
  excuses a missing jar. Staging an included build's publications is si#1269.
- **`build:editor-binary` builds only the editor natively** (si#1262, requested by cleon-firn). It runs `firn
  projects run binary --only editor`; the editor's dependencies are built as jars. cleon-firn measured 4571 s
  before and 920 s with `--only`.
  - An image older than firn v0.27.1, read from the image tag (Marco's option A), is refused by name with the way
    out. A tag with no readable version is refused as "cannot tell": an expression rule with no reachable
    violation, recorded on with-what/rules.md with what reopens it. `support firn editor` checks a placed builder
    against the same floor.
  - An editor folder firn does not know is firn's own E535, named with the line to add.
  - native-image is not byte-reproducible (measured on si#1262), so a binary sha256 says nothing about whether
    two builds are the same.

**Still open:** si#1269, si#1268, si#547, si#530, si#1261, si#1265, si#1273, si#686 and si#447.

**Also in this release:** the kernel pins its own 0.71.0 image (#1271). The changes land through the batch #1274.
These notes came through #1275.

## 0.71.0

**What a product has to do:**

- **Nothing, to keep working.** No manifest line has to change and no launcher re-render is needed. Run
  `support github workflows --check` after the bump: this kernel's own release.yml is byte-identical, and a derived
  workflow changes only where a manifest adopts `advisory: true` (si#1248) or places one of the four GitHub
  release tasks in a promotion job (si#1251, measured on no reachable manifest).
- **To rehearse a hosted release by hand, run `release all --tag vX.Y.Z --dry-run`** (si#1251). It now goes all the
  way through.
- **To run a suite on a host cell that reports but never decides, add a `test:host-gradle` leaf with
  `advisory: true`** (si#1248), and give the aggregate a weekly `ci: cadence:` cron for schedule plus dispatch.

**What changed in every release:**

- **`release:tag`, `release:github-draft`, `release:github-attach` and `release:github-publish` take `dry_run`**
  (si#1251, reported by firn). This reopens what si#1124 recorded as "no dry_run yet".
  - Each runs every check its real run makes, asks GitHub and origin what the real run would ask, says what it
    would do (tag, commit, push, release, asset names with sha256, assets it would delete) and changes nothing.
    A rehearsed attach leaves an earlier real run's record alone.
  - A rehearsal makes no draft and pushes no tag, so attach and publish say the earlier step makes them on a real
    run and stay green. A question GitHub, origin or git does not answer is red.
  - `release:tag --dry-run` applies the release job's workflow-diff check (Marco's option A): a commit whose
    `.github/workflows` differ from the default branch's is a notice with the App token and red without it; by
    hand it asks GitHub for the names of the repository's two App secrets, and none, one or no answer is red. The
    way-out text is one constant shared with the release job's commit step.
  - Promotion jobs keep skipping these four on a dispatch rehearsal (option P1): their dry runs must ask GitHub,
    and a promotion rehearsal runs with no token (si#916). The job's note now says so.
  - Rejected options and the triggers that reopen them are in how/releasing.md.
- **`advisory: true` and `test:host-gradle`: a run that reports per test case and never decides** (si#1248,
  reported by firn; Marco's options A1, B1, C1).
  - `advisory: true` is a key of the command, never inherited from its task, and only affects derived CI. The
    step runs with `continue-on-error`, and a step after it says passed, failed (tolerated) or did not run, in the
    log, the job summary and, for the two that are not green, an annotation. In a `stop_on_failure` aggregate
    nothing waits for an advisory member.
  - `test:host-gradle` runs gradle on a host or platform cell with `build:compile`'s toolchain, MSVC and `{tag}`
    handling, reads the JUnit XML under `results_from:` and reports every test case to the log, the job summary
    and the `results:` record. It passes `--no-build-cache`, so a cached test task cannot bring back an earlier
    run's reports. No report, no case, all cases skipped, unreadable XML, or a gradle that did not start is "did
    not run": red, `ran: false`.
  - Refusals: `advisory` that is not true or false, and `advisory` on an aggregate (diagnoses); `advisory`
    beside `before_all`, a command that is not advisory consuming what an advisory one produces or depending on an
    advisory deploy, and `advisory` on a publishing leaf (expression rules). The census on with-what/rules.md
    carries them.
  - The cross-OS comparison (fixtures that fail on one system only) is si#1261.
- **A product's CLI assembles on Windows** (si#1263, reported by firn's first real Windows run on 0.70.0). Two task
  modules imported the Unix-only `pwd` at module level, and assembly resolves every task's implementation, so no
  command worked. `pwd` is now imported where it is used, `docker_config_file` takes `Path.home()`, and a test
  assembles the kernel's CLI and a product's with the Unix-only modules blocked.
- **`expect:` says it searched stdout, and where the text stood** (si#1264, reported by firn; Marco's decision:
  message only). `test:image`, `test:file` and `test:host-file` still match stdout; the refusal now shows each
  stream under its own name and says "found on stderr" when the text was there. `test:wheel`'s `expect:` searches
  both streams and is unchanged.

**Still open:** si#1261, si#1262, si#1265, si#1239, si#686, si#447, si#1211 and si#1220.

**Also in this release:** the kernel pins its own 0.70.0 image (#1260). The changes land through the batch #1266.
These notes came through #1267.

## 0.70.0

**What a product has to do:**

- **Regenerate the derived workflows with the new pin** (`support github workflows`). Two changes reach
  generated files, and only where a product has platform cells:
  - A job on a platform cell logs in to ghcr.io only for the images its leaves name (si#1257).
  - A Windows checkout gets a git config step before `actions/checkout` (si#1250).

  `support github workflows --check` reports drift until you regenerate. No manifest line has to change.
- **No launcher re-render is needed for this release.**
- **To compare a written tree, add `written:` and `expected:` to a `test:host-file` entry** (si#1249). An expected
  tree that a Windows checkout must not convert is marked `-text` in the product's `.gitattributes`.

**What changed in every release:**

- **A job on a platform cell logs in only for the images its leaves name** (si#1257, reported by firn). This follows
  up si#1247.
  - With `ci: prepare:` gone from platform cells, nothing subtracted the image the preparation used to build. So
    firn's `ci-test-native-*` jobs asked ghcr.io for an unpublished toolchain image, got 404, and every leaf waited
    on that login.
  - A platform cell now asks for what its leaves name in `with: image:`, as release.yml and pages.yml already do
    (si#1135). A cell whose leaves name none gets no login and no `packages: read`.
  - The trigger that reopens this is in how/manifest.md: a platform cell that pulls a private ghcr.io image none of
    its leaves names.
- **A derived Windows checkout sets `core.autocrlf=true` and `core.longpaths=true`** (si#1250, Marco's option A).
  - One bash step runs before `actions/checkout`. A Windows host job gets it unconditionally; a `ci: platforms:`
    matrix job with a `windows-x64` cell gets it under `if: runner.os == 'Windows'`.
  - `core.longpaths` is the real change. `core.autocrlf=true` is already the runner image's default; that is read
    from the runner-image source, not measured on a runner.
  - The trigger that reopens this is in how/ci-hosts.md: a product needs `autocrlf` false or input.
- **`test:host-file` compares a written tree with an expected one, byte for byte** (si#1249, Marco's option P).
  - `written:` and `expected:` are given both or neither, relative to the product root.
  - The written tree is removed before the run and compared after a green one.
  - Every file that differs, is missing or is extra is named, and so is every entry that is not a regular file. A
    file that differs only in its line endings is called out, and the message names `-text`.
  - An empty or missing tree on either side is red. The record carries a `tree:` block.
  - Before anything is removed, the step is refused when `written:` would take something else with it: the expected
    tree, the file to run, its stdin, a file git tracks, or a path out of the root through a symlink. The checks run
    on resolved paths.
  - **With `written:` the step needs a git checkout:** a git that cannot answer is red, never "nothing tracked".

**Still open:** si#1239, si#1248, si#1251, si#686, si#447, si#1211 and si#1220; `test:file` keeps its own copy of
the `{tag}` resolution.

**Also in this release:** the kernel pins its own 0.69.0 image (#1256). The changes land through the batch #1258.
These notes came through #1259.

## 0.69.0

**What a product has to do:**

- **Regenerate the derived workflows with the new pin** (`support github workflows`). Three changes reach
  generated files:
  - A release host job now passes `--tag "$RELEASE_VERSION"` to its `build:compile` member (si#1253).
  - A job on a platform cell carries no `ci: prepare:` step any more (si#1247).
  - Where a product writes `ci: prepare:`, the comment that explains the preparation steps has new wording.

  `support github workflows --check` reports drift until you regenerate. No manifest line has to change.
- **No launcher re-render is needed for this release.**

**What changed in every release:**

- **`build:compile` stamps the version it builds** (si#1253, reported by firn).
  - It takes `tag`, like `test:host-file` and `build:image`. `release all --tag` and the derived host job hand it on.
  - Any `args:` item may carry `{tag}`. It is replaced with the tag, or else with the checkout's derived version. Both tasks use the same resolution, `hostnative.resolved_tag`, so `test:host-file`'s `expect: "... {tag}"` and the binary's stamp cannot disagree.
  - With neither available, the task is refused before anything is fetched or run, and the refusal names `--tag` (or `tag:` under `with:`). It is decided at run time, so it is not in the census. `args:` without `{tag}` need no tag.
  - The log line shows the whole argv after substitution.
- **A job on a platform cell runs no `ci: prepare:` command** (si#1247, reported by firn; Marco chose option C1: derived by machine). A platform cell is either a job whose runner kind is a platform (an aggregate's `ci: runner:` or the product's own `runner:`, e.g. `github-macos-arm64`) or a cell of a `ci: platforms:` matrix. Linux cells count too.
  - Before, the derived `ci-test-native-*` files ran the preparation first. firn's is a docker image build, so on a macOS or Windows runner it failed before any leaf ran.
  - release.yml's host jobs never prepared. ci.yml and release.yml now follow the same rule, release.yml's own jobs on a platform runner included.
  - Python cells, route cells and the product's own machine keep their preparation.
  - A product that needs a preparation on a platform machine writes it as the aggregate's first member. The rejected options and the trigger that reopens the decision are in how/manifest.md.

**Still open:** `test:file` keeps its own copy of the `{tag}` resolution. si#1239, si#1248 to si#1251, si#686, si#447, si#1211 and si#1220.

**Also in this release:** the kernel pins its own 0.68.0 image (#1252). The changes land through the batch #1254.
These notes came through #1255.

## 0.68.0

**What a product has to do:**

- **Regenerate the derived workflows with the new pin** (`support github workflows`). The derived release.yml's
  commit step now names the way out of a patch dispatch (si#1225, below), so `support github workflows --check`
  reports drift until you regenerate. No manifest line changes.
- **No launcher re-render is needed for this release.**
- **A product with a release port and no ci.yml now fails at derivation, not at release time** (si#1234, below).
  No reachable manifest is in that shape: all ten carry `.github/workflows/ci.yml`.

**What changed in every release:**

- **A patch dispatch of a commit its line does not carry names the way out** (si#1225, Marco's decisions). Both the
  release job's commit step and `release check` decide it by asking git, not by guessing:
  - the commit descends from the tip of `release/vX.Y` and main carries it: fast-forward the line to it (the exact
    `git push` is printed), wait for ci.yml there, dispatch again;
  - it descends, main does not carry it, and every commit since the line's tip is a pick: land it on the line
    (merge its pull request against `release/vX.Y`, or push it as a fast-forward). A commit counts as a pick when
    `git cherry` finds a patch-equivalent commit on main, or when its `cherry-pick -x` trailer names a commit main
    carries;
  - it descends and some commit there is neither (an unmerged feature commit): merge it to main first;
  - it descends and only merge commits lie in between: the refusal names both ways;
  - it does not descend: cherry-pick it onto the line with `git cherry-pick -x`.
  **Recorded limit:** a pick made without `-x` whose context drifted near the fix, a pick resolved through a
  conflict, or a squash of several main commits matches nothing on main and carries no trailer, so it gets "merge it
  first". how/releasing.md quotes every phrase as the refusal says it.
- **A git that cannot answer is red, never a "no"** (si#1225). Before, the commit step's `if ! git merge-base`
  read a failing git as "the line does not carry this commit", and `release check` did the same on the vX.Y.0
  path and when looking for `origin/release/vX.Y`. Each question now keeps git's answers apart: yes, no, and
  "could not ask git whether ...", which is red and names the command. A `-x` trailer naming a commit this clone
  never had (a pull request's commit, squash-merged and deleted) is a plain "main does not carry it".
- **A derived release.yml that no ci.yml speaks for is refused at derivation** (si#1234), a diagnosis. The release's
  first step asks `.github/workflows/ci.yml` for a green run, so a product with a release port whose `ci build` /
  `ci test` hold no unattended leaf, or whose `workflows: ci:` entry writes another path, derived a release that
  was red on every dispatch. A workflow at that path counts whether it is derived, declared under any key (a `./`
  spelling included) or hand-written on disk. The message names the way out for each shape.

**Inside the kernel:**

- **The refusal census follows a loop over a `with:` list** (si#1221). A refusal raised inside `for x in <with:
  list>`, on the loop variable or on a local computed only from handed-in values, now counts as decided on the
  `with:` value and is excluded by rule, as si#928 intends. The printed excluded set grows from 53 to 65 sites; the
  population is unchanged. Bindings the walk cannot vouch for (stores through a subscript or attribute, mutating
  methods, `global`, `match` captures, names imported from `os`) keep a local out. **Recorded limits:** handed-in
  parameters are tainted wholesale, and a mutation through an alias, a callee or a loop variable is not followed.
- **A test holds that `release check` asks the CI verdict for HEAD, not main's tip** (si#1136). Until now every
  fixture had HEAD at the tip, so asking for the tip stayed green.

**Still open:** si#1239 (`test:maven`, so firn can place `release:maven`); si#686, si#447, si#1211 and si#1220 as
listed under 0.66.0.

**Also in this release:** the kernel pins its own 0.67.0 image (#1244). The changes land through the batch #1245.
These notes came through #1246.

## 0.67.0

**What a product has to do:**

- **Regenerate the derived workflows with the new pin** (`support github workflows`). `build:image` now declares
  `token: github` and `packages: read` in the catalogue (si#1235, below), so every derived step that runs it gets
  `GITHUB_TOKEN` in its env, and the job running it gets `packages: read`: in ci.yml the `ci` job, in release.yml
  the `artifacts` job, which now takes its leaves' catalogue scopes as the `release` job and ci.yml already did
  (it was fixed at `contents: read`). `support github workflows --check` reports drift until you regenerate. No
  manifest line changes.
- **No launcher re-render is needed for this release.** The token reaches the kernel's container through
  `GITHUB_TOKEN`, which the launcher already forwards; nothing new crosses the `DELIVERY_` namespace.
- **cleon-firn: the release can now pass `build image`.** Its private `FROM ghcr.io/marcozwyssig/firn:v0.27.1`
  resolves with the scoped login (si#1235), which completes the rest of si#1135. Its first release after the bump
  is what confirms it.
- **netctl: when it adopts a derived lab gate**, its `ci: gate: paths:` no longer has to repeat the estate files
  (si#1058, below). It still writes `orchestrator/estate.py` and the other lab inputs there: no manifest key names
  them.

**What changed in every release:**

- **`build:image` logs in to ghcr.io for the length of one build, when the build names it** (si#1235, Marco's
  decisions). The login goes into the scoped docker config of si#443, deleted when the build ends, green or red,
  so no credential outlives the command. The trigger is a GitHub Packages host (bare, with a path or with a port)
  on a non-comment line of the Dockerfile or in its `# syntax=` directive, in the built image or in a context
  baked beside it, or in a build-argument value: `FROM`, `ARG REGISTRY=ghcr.io`, `ghcr.io:443/...`, `COPY
  --from=`, `RUN --mount=from=` and the BuildKit frontend. It is a text search, not a `FROM` parser; a Dockerfile
  that cannot be read counts as a match. A build that names no GitHub host logs one line saying no login was
  attempted and why.
  - No token: the build runs as before on the caller's own docker config, with a line naming the absence; a failed
    build appends the way out.
  - A token ghcr.io refuses is red before anything is built, naming the registry and the way out (in a workflow:
    the job's `packages: read` plus Manage Actions access with role Read). A login that times out is red too, and
    reported as "did not finish", not as a refusal. A build the registry still denies after a good login appends
    the same way out.
  - **What the scope costs:** for that build every other stored login is left out (`auths`, `credsStore`,
    `credHelpers`), Docker Hub included, so its pulls are anonymous and count against the anonymous rate limit.
    On a developer machine the token (`GITHUB_TOKEN`, else `gh auth token`) replaces your own `docker login
    ghcr.io` for the build; a gh login without `read:packages` cannot read a private base image even where your
    stored docker login could, and the message names the way out. how/manifest.md says the same.
- **The scoped docker config no longer hides the buildx builders** (si#1235). `scoped_credentials` points
  `BUILDX_CONFIG` at the caller's buildx directory unless the caller set it (an empty value counts as unset). Inside
  the bare scope `docker buildx bake --builder simplon` used to answer `no builder "simplon" found`. This also fixes
  the builder lookup of `release:image`'s multi-platform push, which runs its bake in the same scope and until now
  fell through to `buildx create` in the throwaway config.

**What a product can now do:**

- **A derived gate with `paths:` also opens on the estate files** (si#1058, Marco's option A; netctl#2042). Every
  `cd: estates: paths:` entry joins the decide pattern of each `ci: gate:` that declares `paths:`, matched
  literally. All estates join, not only the one the gated deploy's environment names. An entry is resolved as
  `estates.resolve` resolves it on the gated job: from the directory `env_var` names where the gate's own
  `ci: env:` sets that variable, else from the product root. An entry that resolves to an absolute path or above
  the root is left out, and the decide note names both the files the gate opens on and the entries it left out.
  A declared estates section that cannot be read refuses the derivation, never "no estate files". A gate with
  `label:` and no `paths:` stays label-only. **Recorded limit:** a value of the `env_var` variable that comes from
  the runner machine or a repository variable is not read; a gate whose estates live there names them in
  `paths:` itself. No reachable manifest declares a `ci: gate:` today, so no derived workflow changes.

**Still open:** si#1239 (`test:maven`, so firn can place `release:maven`); si#686, si#447, si#1211 and si#1220 as
listed under 0.66.0.

**Also in this release:** the kernel pins its own 0.66.0 image (#1238). **The kernel's own firn pin moves to
v0.27.1** (#1241): firn deleted every older `firn` and `firn-builder` tag on ghcr.io, so `firn:v0.23.0` answered 404
and main's CI was red. firn 0.27.1 renders the kernel's model byte-identically; the e2e tests that pulled deleted
tags now use the pinned image. A product that pins a firn tag older than v0.27.1 is red on the same 404 and moves
its pin too. The changes land through the batch #1240. These notes came through #1243.

## 0.66.0

**What a product has to do:**

- **Regenerate the derived workflows with the new pin** (`support github workflows`). Every derived release.yml
  that runs something which moves a pointer changes: the release job decides once whether this release is the
  newest (si#1193, below). A release job that runs a leaf naming a ghcr.io pin the job does not build gains a
  pull step and `packages: read` (si#1135, below; today that is cleon-firn's `release` job). netctl and
  secure-windows-images change no manifest line, but their derived workflows change in comment lines that name
  the moved `runner:*` coordinates (si#1194), so `support github workflows --check` reports drift until they
  regenerate.
- **Re-render the launchers** (`simplon init --dir . --launchers-only`):
  - **required where the manifest runs `release:github-publish`, or `release:image` with `also:`** (si#1193).
    The launcher then carries `RELEASE_NEWEST` on the container route, and the stale-launcher check (si#1156)
    names it until you do. biz-cockpit, firn and cleon-firn run `release:github-publish`; agile-cockpit runs
    `release:image` with `also: [latest]`. Until the re-render those steps ask origin's tags themselves, by the
    same rule.
  - **recommended everywhere else**, because nothing reminds you. A re-rendered `<product>.sh` mounts the
    job's ghcr.io login into the kernel's container where a derived workflow names it in
    `DELIVERY_REGISTRY_CONFIG` (si#1135); an older one lets the container pull anonymously, as before. No
    reachable product's container route pulls a private image today. Both re-rendered launchers also refuse the
    retired `SIMPLON_ESTATE` and `SIMPLON_ESTATE_FILE` before they pick a route (si#1224); an older one drops
    them on the container route. No reachable product sets either.
- **firn and cleon-firn: the CI-host tasks moved to `runner:*`, with no alias** (si#1194, Marco's decision). An
  old `support:ci-*` coordinate is refused at load, and the message names the new one
  (`'support:ci-arm64' moved to 'runner:arm64' (si#1194); there is no alias`). Edit the manifest with the pin
  bump, then regenerate the workflows. firn:

  ```yaml
  # before
  support:
    commands:
      ci-arm64: { task: "support:ci-arm64" }
  # after
  support:
    groups:
      runner:
        commands:
          arm64: { task: "runner:arm64" }
  ```

  cleon-firn moves `ci-docker-preflight`, `ci-disk-preflight` and `ci-disk-cleanup` the same way, to
  `support: groups: runner: commands:` as `docker-preflight: { task: "runner:docker-preflight" }`,
  `disk-preflight: { task: "runner:disk-preflight" }` and `disk-cleanup: { task: "runner:disk-cleanup" }`. The
  commands become `./firn.sh support runner arm64` and `./cleon-firn.sh support runner docker-preflight` and so
  on. A `runner:` task belongs under `support runner` and nowhere else (si#34, widened by one namespace): placed
  under `test`, say, it is refused at load, naming the shelf.
- **netctl: cut patches of the newest line only until `release publish` moves to `release:image` with
  `also: [latest]`** (si#899, Marco's decision). Its own publisher pushes `:latest` on every release, and the
  kernel holds only its own publishers to the newest line. netctl also regenerates its committed
  `_generated_cli.py` (`support tasks generate`): its `release all` plans a publisher and so gains `--dry-run`
  (si#1124, below).
- **cleon-firn: the release gets one step further and is still red.** The new pull step (si#1135) lets
  `build editor-binary` run in its private firn-builder; the release then reaches `build image`, whose private
  ghcr.io `FROM` buildx resolves with no credential, and stays red there until si#1235.

**What changed in every release:**

- **Only the newest line moves "latest"** (si#1193, Marco's decision). The release job lists origin's tags once
  and decides whether this version is the highest (`v1.10.0` is above `v1.9.1`; a re-run of the same version and
  a repository with no tag yet count as newest; a failed listing is red, never "newest"). When it is not the
  newest:
  - `docs`/`pages`, `release:homebrew-tap` and `release:pin-pr` jobs do not run;
  - `release:image` pushes the version tag but no `also:` tag;
  - `release:github-publish` does not mark the release "Latest".
  The log and the run's summary name the higher tag and every job or step that was held. A release with nothing
  that moves a pointer gets no step. A job a product declares under `workflows: release:` is not held: no
  reachable product declares one that moves latest (only firn's `builder`, without `also:`), and how/releasing.md
  says so with the trigger that reopens it. The releases-page gate now accepts the section of a patch being
  prepared on an older line. The callout "cut patches of the newest line only" is gone.
- **The ghcr.io login reaches the container route, release.yml and pages.yml** (si#1135, part; Marco's options A
  and D). The registry login step of ci.yml and the gate and cadence files (si#1130) also writes a config holding
  the run's token for ghcr.io alone, under `RUNNER_TEMP`, and names its directory in `DELIVERY_REGISTRY_CONFIG`;
  `simplon.sh` mounts it at the kernel container's `~/.docker`, on the kernel's line only. `simplon.cmd` mounts
  nothing. In release.yml and pages.yml, a job whose leaves name in `with: image:` a ghcr.io pin it does not build
  gets a pull step right before its first product command: it writes the token into a docker config of its own,
  pulls exactly those pins and deletes the config on every way out, exporting nothing, so the token of a job with
  write scopes stays off the disk (si#622). A failed pull, a missing docker client and an empty pull list are red.
  A credential helper the client config names but PATH lacks is now named in the pull refusal. The rest of the
  ticket is si#1235.
- **A promotion leaf that leaves an input port unbound is refused at derive time** (si#1164, a diagnosis). A
  release promotion job starts from a fresh checkout and downloads only what its leaves `consumes:`. A product
  task with an unbound input port, or a catalogue task that binds none of its ports with a `param:`, used to
  derive green and fail at run time. The message names the job, the command, the port and its kind, and says:
  bind it with `consumes:`, or plan the command in the release aggregate. No reachable manifest is refused.
- **`build:maven-pack` and `release:maven` take the Maven version from the release tag** (si#1216): `--tag vX.Y.Z`
  is version `X.Y.Z` everywhere (the pack, the staging, the upload, the read-back), the rule `release:open-vsx`
  already used. Any other `--tag` is refused before anything runs; a constant `tag:` on the entry stays verbatim.
  No reachable product uses either task yet.
- **`release:asset` goes through PyGithub and puts a `.sha256` beside every file** (si#685). `gh` is no longer
  needed. The step is green only after the asset list shows every file and sidecar with the expected size and
  GitHub's digest; a source that matches no file is red, never an empty success. `asset_name:` may use `{tag}`,
  `{os}`, `{arch}` and `{exe}`, filled in by the host. A new `draft: true` attaches only to the one draft for the
  tag and never creates or touches a published release. cleon and asbundle get one more asset per zip, its
  `.sha256`, with no opt-out (Marco's decision); nothing else changes for them.
- **The test gate names pytest's exit code** (si#1165). A usage error (rc 4), an interrupted session (2), an
  internal error (3), no tests collected (5) and an unknown code are "setup failed" with the code named, no longer
  "the suite ran and reported failures"; rc 6 says every test passed but the warnings were over the limit. Each
  gate writes `gate-verdict-<gate>.json` beside its report, and `test:failures` reads the two together, so a red
  gate over an all-green JUnit file is FAILED and its check run `failure`; a report with no record is NO VERDICT.
- **Two load refusals print the diagnosis alone** (si#1166): a retired `handoff-canary`/`handwritten:` form and a
  hand-written ci.yml now print one line, rc 1, instead of a traceback.
- **The `macos-arm64` and `windows-x64` platform cells use `macos-latest` and `windows-latest`** (si#686, Marco's
  decision; `windows-x64` was `windows-2025`). asbundle's derived `ci-manual` file changes its label at its next
  bump.

**What a product can now do:**

- **`kind: binary` and `build:compile`: source in, a binary out, for the host's platform** (si#447, part; si#1233).
  `binary` refines `file`, so `release:github-attach` and `test:file` read it unchanged. `build:compile` runs
  `tool: gradle` with `target:` and `args:` (a list), `cwd:` and an optional `timeout:` (default 3600); with
  `toolchains:`, entries fetched by url and sha256 are unpacked, put first on PATH, and a Gradle among them runs;
  otherwise the build's own `gradlew`, then gradle on PATH, and the log names which one ran. On Windows MSVC comes
  from `vswhere`. A build that leaves nothing at `path:`, a header naming another platform, or an entry declared
  for another platform than the host's is red. `test:gate` takes an optional `binary` input and hands the suite
  `SIMPLON_BINARY` and `SIMPLON_BINARY_PLATFORM`. `build:native`, added on the way, was folded into
  `build:compile` before any release carried it (si#1233), so there is no alias.
- **Native binaries per OS runner in the release** (si#686, part). Runner kinds `github-macos-arm64` and
  `github-windows-x64` (venv route, no docker). A member of the release aggregate that is an aggregate with
  `ci: { runner: <host kind> }` gets a job of its own on that machine, after a new `commit` job and before
  `release`, which needs it; its `cadence:` gives it a CI file of its own (the smoke). `test:host-file` runs the
  binary on the host and writes the record `release:github-attach` takes as `evidence:`. A release with no such
  member is unchanged. No macOS or Windows job of this kernel has run yet.
- **`release:github-attach` attaches a site or directory as a reproducible archive** (si#1195). `directory` (and
  so `site`) takes `asset_name:`; the attach's new `directories` port packs each tree as a tar.gz that is the same
  bytes for the same tree, with a `.sha256`. Its evidence is the new `test:directory`, green when the tree holds a
  file and, for a `site`, an `index.html`; a tree changed after the test uploads nothing. firn is the one product
  that would use it.
- **`test:denylist` fails when tracked files name a forbidden word** (si#1211, first step). Path names and
  contents from `git ls-files`, case-insensitive, needles given as `with:` values (as pieces, so the manifest does
  not spell them), a `ceiling:` that is red above and red below ("lower the ceiling to N"), and excluded paths
  with a reason each. A file that cannot be read, a failed listing, nothing tracked and nothing left after the
  exclusions are red, never 0. The needle is never printed. Declared artefacts (images, binaries, release notes)
  are the ticket's second step.
- **A run that names an environment takes the estate that environment declares** (si#1224, Marco's order):
  explicit (`--estate` / `DELIVERY_ESTATE`), else the selected environment's `estate:`, else refused. An explicit
  name that contradicts the environment's is refused. `SIMPLON_ESTATE` and `SIMPLON_ESTATE_FILE` are retired for
  `DELIVERY_ESTATE` and `DELIVERY_ESTATE_FILE` and refused where the estate is read, with no alias. No reachable
  manifest declares an estate, so no run changes.
- **`--dry-run` on a plan that publishes** (si#1124, Marco's option B). An aggregate whose plan holds a publishing
  leaf offers `--dry-run`: a leaf that publishes nothing runs as it is, a publisher that takes `dry_run` gets its
  own flag, and a publisher without one refuses the whole rehearsal by name before anything runs. `release:tag`
  and `release:github-*` take no `dry_run` yet, so today biz-cockpit's `release publish` and agile-cockpit's
  rehearse, and the `release all` of firn, netctl, simplon and biz-cockpit, and cleon-firn's `release tag`, are
  refused by name.

**Still open:** si#1235 (the rest of si#1135, cleon-firn's `build image`); si#686 (firn declares its host jobs,
and a real release cut produces every binary); si#447 (cmake and dotnet); si#1211 (declared artefacts); si#1220
removes the moved-coordinate hint once firn and cleon-firn are on `runner:*`.

**Also in this release:** the 0.65.1 fix of the package check (si#1209), merged on main through #1210 and picked
onto `release/v0.65`, so it is counted here again; the 0.65.1 notes on main (#1214). The kernel pins its own
0.65.0 and 0.65.1 images (#1208, #1213). The changes land through #1215, #1217, #1218, #1222, #1226 and #1229,
through the batch #1232 (with #1230, #1231, #1227 and #1228) and the batch #1236. These notes came through #1237.

## 0.65.1

A patch for the package check 0.64.0 brought into `release:image` (si#1127), cut from `release/v0.65`.

**A private package whose link GitHub does not name is not judged** (si#1209). After the push, `release:image`
asks GitHub which repository the ghcr.io package is linked to. For a private package GitHub names no repository
to the run's own `GITHUB_TOKEN`, even when the package is linked, and the check refused that as "linked to no
repository this run's token can see". firn found it in its v0.27.0 release: the image was published, then the
job was red, although the package is linked to marcozwyssig/firn. A private package whose answer names no
repository now gets a warning that its link is NOT judged, and the run goes on; a declared `visibility:` is still
held. A public package that names none, and a package linked to another repository, stay red. The cost, accepted
by Marco: a private package linked to nothing only warns now.

**What a product has to do:** pin 0.65.1. A product whose package is private and whose release was refused after
the push cuts a new version on this pin: a rerun of the refused job keeps its commit, and so its old pin. Nothing
in the manifest changes.

Also in this release: the fix lands on main through #1210 and on the line through #1212.

## 0.65.0

**What a product has to do:**

- **Regenerate the derived workflows with the new pin** (`support github workflows`). Every derived release.yml
  changes: where the product has no nightly, by a note on the `release` job only (biz-cockpit, cleon-firn, firn,
  netctl, simplon); cleon-firn's `build editor-file` step also becomes a pair (below).
- **agile-cockpit: publish.yml is gone; release with release.yml** (si#1180). `ci: { publish: [...] }` is refused
  at load, by a diagnosis that names release.yml and the nightly. Marco decided this knowing it withdraws ac#18
  (no versions): `latest` now moves on a release, not on every green commit of the default branch. The way out,
  in agile-cockpit.yaml: delete the `release publish` command (`depends_on: [release image]`, `passes: [tag]`,
  `ci: { publish: [push, dispatch] }`), add the artifact `app-release: { kind: release }`, and under
  `ci: release: commands:` add
  `check: { task: "release:check" }` and
  `all: { depends_on: [check, tag], passes: [tag], produces: { release: app-release }, stop_on_failure: true }`.
  `release image` with `also: [latest]` stays and becomes the promotion after the complete test. A release is a
  dispatch: `gh workflow run release.yml --ref <default branch> -f version=vX.Y.Z`.
- **A release aggregate folded into one command is refused** (si#1181). The 0.62.0 notes suggested folding
  cleon-firn's release into `release tag` (`task: release:tag` plus `depends_on:`); that suggestion is withdrawn.
  A command with `task:` and `depends_on:` that binds `produces: { release: ... }` is refused at load, naming the
  two-word form (an aggregate without `task:` that plans `release tag`), which is the form cleon-firn already
  uses. Nothing changes for a manifest that loads today.

**What changed in every release:**

- **The release runs the complete test before it publishes** (si#1167, the release half; Marco's option A). Where
  a product derives a nightly (`ci: { cadence: nightly }` alone on an aggregate, 0.63.0), release.yml calls that
  same file through `workflow_call`, after the `release` job that cuts the tag and on the tagged commit
  (`needs.release.outputs.commit`), with `secrets: inherit`. Every promotion job, `docs`/`pages`, `rollout` and
  every job declared beside the release waits for it; `artifacts` builds beside it. A red complete test leaves a
  tag without artifacts; a rerun takes the tag's commit (si#1170) and tests again. The nightly still publishes
  nothing and still runs on its own schedule; a scheduled run and a release's call queue apart. A dry run runs
  the complete test too. A product without a nightly gets a note in release.yml and nothing else; firn's per-leaf
  `ci-nightly.yml` (its benchmarks) is not called. Leaves the release aggregate plans still run in the `release`
  job, before the complete test: no product has both a nightly and such a leaf today (documented in
  how/releasing.md).
- **Every `token: app` command gets its App token on the container route** (si#1184). The launcher list and the
  command's keep-list carry `GH_APP_TOKEN` for every command whose `token:` (its own, else its task's) is `app`,
  derived from the declaration, including a leaf that plans; an aggregate over such a leaf forwards it and only
  the leaf keeps it. In an Actions run (`GITHUB_ACTIONS=true`) a `token: app` command without the token is not
  run and says why, instead of falling back to `GITHUB_TOKEN`. Measured: only simplon's Homebrew tap is
  `token: app`, and no product has to re-render its launchers.
- **`build:image-file` is held after the `release:image` it reads** (si#1182). A planned `build:image-file` that is
  handed the release tag and comes before `release:image` of the same image is refused at load: with a tag it
  reads only the published image, which does not exist yet. A pinned `tag:` or `source: local` lets it stand.
- **A rehearsal copies the file out of the build** (si#1183). `build:image-file` takes `source: local | registry`
  (unset: as before, a tag reads the registry). In a derived release job whose plan pushes the same image earlier,
  the copy step is emitted twice: on a dry run with `--source local` (the image the job just built, the bytes the
  push would send), on a real run with `--source registry`. Before, the default dry-run dispatch was red for every
  release that copies a file out of its published image (cleon-firn).

**Also in this release:** the commit step's fix of 0.64.1 (si#1198), merged on main through #1199 and picked onto
`release/v0.64` for 0.64.1, so it is counted here again; the 0.64.1 notes on main (#1203). The kernel pins its
own 0.64.0 and 0.64.1 images (#1197, #1202). The changes land through #1201, #1204 and #1205. These notes came through #1206.

## 0.64.1

A patch for the commit step 0.64.0 brought into every derived release.yml (si#1170), and the first release cut
from a line's branch, `release/v0.64`.

**The commit step finds a green commit among several green runs** (si#1198). Without `-f commit=`, the step
asks GitHub for the green `ci.yml` runs and takes the newest commit among them. GitHub lists one sha per line,
and the step matched them as if they were separated by spaces, so with two or more green runs no commit matched
and every release was refused with "none of the newest 100 commits on main has a green ci.yml run". biz-cockpit
found it in its dry run of v0.2.0; no tag or branch was created. The list is now split into words before the
match. A dispatch that names its commit with `-f commit=<sha>` never reached the match, which is how 0.64.0
itself was cut, and remains the way out on a 0.64.0 pin.

**What a product has to do:** regenerate the workflows with the new pin (`support github workflows`). Nothing
in the manifest changes.

Also in this release: the fix lands on main through #1199 and on the line through #1200.

## 0.64.0

**What a product has to do:**

- **Re-render the launchers once after the bump: `simplon init --dir . --launchers-only`** (si#1156, si#1170).
  Both launchers now forward the runner's own `GITHUB_ACTIONS`, `GITHUB_ACTOR`, `GITHUB_API_URL`, `GITHUB_REF`,
  `GITHUB_REPOSITORY`, `GITHUB_RUN_ID` and `GITHUB_SERVER_URL`, named one by one, never as a `GITHUB_*` glob,
  and export that fixed list as `DELIVERY_FORWARDED`. A launcher rendered by an older kernel exports no such list
  and is refused on the container route with the names it drops and the command above. Before, it agreed with the
  manifest and kept dropping them silently: `release:tag` read a missing `GITHUB_REF` as "not started from
  Actions" and skipped its branch check, `secrets.register` emitted no `::add-mask::`, the registry login lost
  `GITHUB_ACTOR`, and a pin PR named its run "(by hand)". A product with a `release tag` also needs the
  re-render for the App token below: its launcher forwards `GH_APP_TOKEN` and `RELEASE_TAG_TOKEN` to that one
  command. netctl, firn and cleon-firn do not list their launcher under `generated:`, so the drift gate does not
  remind them.
  - **A plain name set in a workflow's, job's or step's `env:` still does not reach the body on the container
    route.** Prefix it with `<PRODUCT>_` or declare it in `env: pass:` (`how/manifest.md`). `{ env: NAME }`
    params are expanded on the runner and are unaffected. All ten reachable manifests already do one of these.
- **Regenerate the derived workflows with the new pin.** Every derived release.yml gains a commit step and its
  later jobs check out that commit (si#1170); every derived ci.yml runs on `push: release/v*` as well (si#1170);
  every `pull_request` job gains the fork step (si#1139); the pre-checkout reap and reclaim steps change
  (si#1140). All four are below.
- **netctl only: its pin PR carries three changes together** (si#1155). Only netctl commits a generated module.
  (1) Regenerate `_generated_cli.py` with `support tasks generate`: the `release` group comes into it. (2) The
  dispatcher in `orchestrator/cli.py` takes and forwards the new keyword,
  `lambda name, group, leaf_args=None: run_command(name, _MANIFEST, steps_mod.NETCTL_CONTEXT, group=group, leaf_args=leaf_args)`,
  and `_assemble_the_held_back_trees()` goes. Without the lambda change `register` raises at import time, and an
  import-time raise in `cli.py` takes down netctl's whole CLI. (3) Remove the ratchet
  `test_only_release_is_held_back_from_the_generated_module_and_only_for_passing_the_tag` and the docstring that
  names `release` as held back: with this kernel nothing is held back.
- **cleon-firn: connect its ghcr.io package to its repository before the next release** (si#1127, below). Its
  package is linked to no repository today, and `release:image` now refuses that after the push. Package
  settings, connect `marcozwyssig/cleon-firn`, once. Every other reachable product's packages are linked.

**What changed in every release:**

- **A release is cut from one fixed commit, and every line has its branch `release/vX.Y`** (si#1170, Marco's
  binding policy of 2026-12-13, the kernel's default, no manifest key). The dispatch stays
  `gh workflow run release.yml --ref main -f version=vX.Y.Z`, with a new optional `-f commit=<sha>`. A commit
  step before the launcher is provisioned takes the named commit (which must be carried by `origin/main` for
  vX.Y.0, by `release/vX.Y` for a patch, or it is refused before any of its code runs), else the commit origin's
  tag of this version names (a rerun finishes that release), else the newest commit with a green `ci.yml` run,
  and says how many newer ones it skipped. Check, build, tag and every artifact come from that commit; a merge to
  main during the release changes nothing. vX.Y.0 pushes its tag and `release/vX.Y` at the same commit in one
  `git push --atomic`, and both are read back. A patch vX.Y.Z+1 is still dispatched on main (the `github-pages`
  environment allows only main and `v*`) and is cut from `release/vX.Y`. `prune branches --remote` keeps the line
  branches. `how/releasing.md`, "The commit a release is cut from", has the table and the patch steps.
- **A GitHub App cuts the tag where the repository holds its secrets** (si#1170, decision 8, nothing declared).
  With `<PREFIX>_CLIENT_ID` and `<PREFIX>_APP_KEY` set, the release job mints an App token with `contents: write`
  and `workflows: write` right before `release tag`, and the tag and the line branch are pushed with it: GitHub
  refuses the run's `GITHUB_TOKEN` every ref at a commit whose workflows differ from the default branch's.
  Neither secret set: the run's token tags, as before. One without the other, or a mint that fails, is red. Not
  yet probed against a real App. The one-time setup is in `how/releasing.md`.
- **A fork's pull request is refused on a machine that outlives the job** (si#1139). Every job a `pull_request`
  starts, derived or declared under `workflows:`, gets a kernel step after the reap and before the checkout that
  fails, red and not skipped, when the head repository is not this one and `runner.environment` is not
  `github-hosted`. Decided at run time, because a label does not say what a machine is. Measured: all nine
  private reachable repositories already start no run for a fork's PR, so the step only fires on simplon's own
  ghr-8. Same-repository PRs on a release machine are not closed by it; `ci: { runner: }` on the release
  aggregate (si#862) puts the release elsewhere.
- **The pre-checkout reap and reclaim run nothing from the workspace** (si#1140). They used to fall back to
  `build/tools/bin/docker`, a file a previous job, a pull request's included, could have left on a persistent
  runner. Both now rebuild PATH from bash builtins alone, keeping only absolute entries outside the workspace. A
  runner whose only docker is the bootstrap's static client now skips the reap with the existing warning.
  `how/ci-hosts.md` states what a root job on a persistent machine can still do.
- **The kernel's help wording is one verb-first line of at most 60 characters** (si#1188). Every catalogue task
  and group help is rewritten (no trailing period, no ticket numbers, no internal terms), with longer text as a
  second paragraph that only the command's own `--help` shows. The panels are `Commands` and, for env-first
  groups, `Per environment`; the footer is `--no-tui: console instead of the UI · simplon <version>`. A
  product's own `help:` is untouched and not checked, and may use the same two-paragraph shape. Measured over
  all ten reachable products: every changed row in a listing is kernel wording.

**What a product can now do:**

- **`release:image` holds the package's link and, when declared, its visibility** (si#1127). After the push and
  the read-back, a ghcr.io package must be linked to this repository; a package linked elsewhere, or to no
  repository the run's token can see, is red with the package page and the
  `LABEL org.opencontainers.image.source=...` way out. A new optional `visibility: private|public` on a
  `kind: image` entry is held the same way; without it the visibility is logged as not judged. A question GitHub
  does not answer (404, 401/403, no token, unreachable) is red, never fine. A registry that is not ghcr.io is
  told so and not asked. Measured: the release job's `GITHUB_TOKEN` reads the package it pushes, so no new
  permission is needed, and a package a workflow's token creates links itself to the pushing repository.
- **Taskgen renders an aggregate that `passes:` and a leaf that plans** (si#1155), with the same options, help
  and steps as `cli.assemble`, both proven against one manifest in process and in real subprocesses. A module
  with neither renders byte-identical.
- **What a derived lab needs** (si#1112, si#1113, si#1114; none of the reachable manifests uses them yet, so
  none changes):
  - `before_all: true` on a command runs it first in a derived CI job, tolerated: a red is a warning annotation
    and a summary line, and nothing waits for its success. With `after_all: true` beside it, the same command
    also runs last, after the other `after_all` leaves (netctl's `down || true` before and `if: always()` after).
  - A gate's file uploads a second artifact, `<name>-evidence`: the pytest junits, `results_from` XML,
    `failures.txt` and a new `suites: logs:` directory. A missing file is a warning, a failed upload is red.
  - `test:failures` writes one check run per test level, named after the suite gate, from the same reading that
    makes the failure list: FAILED and INCOMPLETE are `failure`, NO VERDICT gets no check run. The derived step
    hands it `DELIVERY_CHECK_RUN_SHA`; the job that runs it, and no other, gets `checks: write`.

**Still open:** the release half of si#1167 and si#1180 (no publish.yml) wait for Marco's decision, as in 0.63.0.
What a patch of an older line publishes is not decided: cut patches of the newest line only.

Also in this release: the kernel pins its own 0.63.0 image (#1186). The changes land through #1172, #1173,
#1174, #1176, #1178 and #1179, gathered in the batch #1187 (which merged main in, with 0.63.0's batch #1185),
and through #1189 and #1191. These notes came through #1192.

## 0.63.0

**What a product has to do:**

- **Regenerate the derived workflows with the new pin** (si#1169). A derived run line now names a command in the
  words the assembled CLI registers it under. A collapsed one-command group's member, and a group-default
  namesake, run as their group's bare token: agile-cockpit's `exec ./agile-cockpit.sh build build` in ci.yml
  becomes `exec ./agile-cockpit.sh build`, and its publish.yml line with `--tag` likewise. The old line was
  refused by the CLI with `Got unexpected extra argument (build)`. The notes in a derived file name commands the
  same way, so asbundle's Left out note in ci.yml and ci-manual.yml says `build` where it said `build build`. No
  other reachable manifest's workflows change. Step ids such as `leaf_build_build` and the producer, consumer and
  gate matching keep the step key and do not move.

**What a product can now do:**

- **A nightly with no pull request trigger** (si#1167, part: the nightly). `ci: { cadence: nightly }` alone on an
  aggregate under `ci build` or `ci test`, with no gate and no matrix axis, derives a scheduled workflow,
  `ci-<aggregate words>.yml`, the file naming a gate uses. Its members leave ci.yml. The file has one job, built
  as a gate's gated job is, and no decide job; it runs on the cadence's `schedule` and on `workflow_dispatch`,
  never on `pull_request`. `timeout_minutes:`, `env:` and `runner:` sit beside the cadence, and `manual` and cron
  cadences work the same way. The refusal of `cadence:` alone on an aggregate (si#861, si#993) is struck; what
  stays refused is `timeout_minutes:`, `env:` or `runner:` written without a gate, an axis or a cadence.
  - **The nightly publishes nothing.** By construction the file has no publish or promotion job, and its token is
    `contents: read` (plus `packages: read` where a pinned image is pulled). A member that could still write is
    refused, an expression rule: a task that `publishes:`, a task the catalogue gives a write scope, or
    `token: app` bound to one repository. A `ci: prepare:` command runs as a step of the same job and is held to
    the same refusal. An owner-wide App token is read-only and stays allowed. `env: pass:` is not enforced: what
    a secret can write is not visible in the manifest.
  - **An empty `cadence:`** (YAML null) is no cadence, and alone on an aggregate it is refused by name.
  - **`merge: auto` does not listen to the scheduled file**: its run says nothing about a pull request's commit.
  - **The shape is documented** in `how/manifest.md`, "ci, release, nightly: the three workflows every product
    runs", with which test levels go where, and `simplon init`'s starter manifest carries it as a commented
    example.

  No reachable manifest writes `cadence:` alone yet, because until now it was refused, so none changes. agile-cockpit
  can drop `gate: { label: systemtests }` from `test nightly` (agile-cockpit#184): its ci-test-nightly.yml loses the
  `pull_request` trigger and the decide job, and one note in ci.yml changes.

**Still open:** the release half of si#1167, a release that runs the nightly's complete test before it publishes,
waits for Marco's decision; no derived release.yml or publish.yml runs a system or acceptance level today. si#1180,
a product with no publish.yml, is open too.

**Fixed:**

- **`release:image` reads a one-platform archive** (si#1168). With one platform, buildx writes no nested image
  index: `index.json` lists the platform manifest itself and puts its `platform` on that descriptor. Every such
  archive was refused with `linux/amd64: the archive holds nothing`, which stopped both `publish-*` jobs of
  biz-cockpit's dry-run release of v0.1.0. The platform is now read from the `index.json` descriptor when the root
  is a bare manifest. A descriptor that does not state its platform still holds nothing and pushes nothing; the
  platform is never inferred from the record. The writer, the record, the push and the read-back are unchanged,
  and the messages name the archive's root by digest instead of calling it "the index".
- **`build:image-file` copies from a tag served as one manifest** (si#1168). A one-platform image is now published
  as a bare manifest, which `build:image-file` refused as "not a multi-platform index". It now places the manifest
  by its config's os, architecture and variant, and pulls it by the digest the registry serves for the tag. An
  unreadable config or descriptor, or a config that names no platform, refuses with its reason and pulls nothing;
  another platform than the one asked refuses, naming the platform the tag holds.

### Also in this release

- si#1168, si#1169 and si#1167 (part) reached main through one batch, folding #1177, #1175 and #1171. The kernel
  pins its own 0.62.0 image (#1161). These notes came with the batch.

## 0.62.0

**What a product has to do:**

- **Re-render the launchers with the new pin** (si#883, part). Every launcher gains a `LAUNCH_ESTATES_VAR` line
  and two skip names, so `support launchers --check` reports drift until `simplon init --dir . --launchers-only`
  has run, as after any template change. A product without `cd: estates:` gets an empty variable and the same
  docker line as before. This is every product: cleon-firn, netctl, firn and biz-cockpit alike.
- **A product step factory must keep every `DELIVERY_*` name** (si#1126). A leaf that plans (below) knows it is a
  step of its own plan by `DELIVERY_PLANNED`, which `run_command` sets on that step's subprocess. A factory that
  scrubs the environment, or does not start its steps through `run_stream`, loses the mark, and the leaf plans
  again in its own step until `DELIVERY_PLAN_DEPTH` refuses the loop past six plans deep, naming this rule. The
  kernel's own `for_shim` and `for_module` keep it. The rule is in `how/manifest.md`.
- **`cd: estates: env_var:` must be a POSIX variable name, and not one the launcher sets on the kernel's
  container** (si#883): `HOME`, `PYTHONPATH`, `LAUNCH_ROOT`, `DELIVERY_ROUTE` and the rest of
  `launcherenv.forwardable`. Both are diagnoses: the launcher renders the name into a quoted line, and a mount
  over `HOME` made it a read-only `/estates`. No reachable manifest declares `cd: estates:` yet, so none is
  refused.
- **Python surface:** `simplon.cli.receivers` takes `spec: AggregateCommand | TaskCommand` (was
  `AggregateCommand`), because a leaf that plans hands its `passes:` on as an aggregate does; `TaskCommand`
  carries `depends_on`, `passes`, `stop_on_failure`, `parallel` and `keep_awake`, empty on a plain leaf.

**What a product can now do:**

- **One command word can be both the catalogue task and the chain that ends in it** (si#1126, Marco's option A).
  A command may carry `task:` and `depends_on:` together: it plans its dependencies, then runs its own task as
  the last step. Typed by a person, it runs the plan; as a step of that plan it runs its task alone. Its
  `passes:` names its own parameters and hands them to the leaves it plans, and `stop_on_failure`, `parallel`
  and `keep_awake` read as on an aggregate. Derived CI marks the leaf's step and keeps its `stop_on_failure`;
  `test generated` is green and no existing workflow changes. The v1 lock that refused the pair is deleted, an
  expression rule struck rather than added, so the census on `with-what/rules.md` has one fewer. Each fold is
  optional; the two-word form keeps loading:
  - **cleon-firn:** drop `cut: { task: "release:tag" }` and write
    `tag: { task: "release:tag", depends_on: [build editor-binary, build image, test image, test image-gen, release image], passes: [tag], stop_on_failure: true }`.
  - **netctl:** drop the hidden `-only` commands and put each task on its aggregate, for example
    `web-jar: { task: web-jar-only, depends_on: [builder-image], stop_on_failure: true }`; likewise `aot`,
    `web-image` and `unit-java-web`. If netctl generates its `build`/`test` groups (netctl#1444), a fold moves
    that tree back to `simplon.cli.assemble`.
  - **firn:** drop `devcontainer-only` and write
    `devcontainer: { task: "deploy:up", with: { version: local }, depends_on: [docker-preflight, build toolchain, extension, devcontainer-image], stop_on_failure: true }`,
    and the comment quoting the lock's message goes with it.

  A gate cannot name a leaf that plans (a gate runs the body without its plan), and an aggregate with
  `ci: gate:` cannot be folded: `ci:` on a leaf follows leaf rules, so such a product keeps its aggregate.
- **Release notes from the releases page** (si#1137): `release:notes` takes `with: { source: page }` and writes
  the tag's own `## X.Y.Z` section of the page `releases: page:` names, without its heading, to the
  `release-notes` artifact, so `release:github-draft` takes it as the body. A missing or empty section, or a tag
  that is not `vX.Y.Z`, is red and writes nothing, and a refusal removes notes an earlier run left at that path
  (never through a link, never a tracked file, the page or the manifest). Placed first in a release aggregate it
  stops an undocumented version before the build and the tag. A `release:notes` command whose artifact is the
  page itself is refused at load. `source: merges` stays the default. cleon-firn may add
  `notes: { task: "release:notes", with: { source: page }, produces: ... }` first in `release tag`'s
  `depends_on`; measured against its real `CHANGELOG.md`, `v0.1.0` renders and an unwritten `v0.2.0` is refused.
- **`release:open-vsx` publishes to the Open VSX server a `kind: vsix` entry names** (si#1122):
  `open_vsx: { url_from: <variable or secret>, token_from: <secret> }` or `{ url: <https URL>, token_from: <secret> }`.
  Lookup, `ovsx publish --registryUrl` and the read-back all ask that server, and an unset `url_from:` refuses at
  run time and never falls back to open-vsx.org. In the derived release.yml an unset `url_from:` skips the
  `open-vsx` job with a `::notice::` and a summary line, so it shows as skipped, not as a green publish. The
  `url_from:` variable and the `token_from:` secret are derived onto the launcher's forwarded list for that one
  command: write neither under `env: pass:`. Without `open_vsx:` nothing changes (open-vsx.org with `OVSX_PAT`).
  **firn**, the one product with a `kind: vsix`, can put `open-vsx` back under `ci: release: commands:` with
  `open_vsx: { url_from: OVSX_REGISTRY_URL, token_from: OVSX_PAT }` on `firn-vsix`, then run
  `./firn.sh support workflows` and re-render its launchers; the release stays green with the job skipped until
  the repository variable `OVSX_REGISTRY_URL` is set.
- **netctl can run `deploy --estate <name>` from an operator directory on the container route** (si#883, part).
  When the variable `cd: estates: env_var:` names is a directory on the host, the launcher mounts it read-only at
  `/estates` and points the variable there; `hostpath.translate` maps it back for a product task that hands
  `SIMPLON_ESTATE_FILE` to a container of its own. A directory the launcher did not mount is refused by name,
  with both ways out (`simplon init --dir . --launchers-only`, `DELIVERY_ROUTE=venv`). netctl still has to
  declare `cd: estates:`, and to deploy the published image it needs `registry:`, `repository:` and a `deploy:`
  section on its `web` artifact. Recording which estate an instance runs waits for #1015; a registry package
  for operators with no checkout is si#1149.

**Fixed:**

- **A release `--tag` is the `VERSION` `build:image` stamps** (si#1125). A release chain builds, tests and
  pushes before it cuts the tag, so `git describe` still named the previous release: `release tag --tag v1.3.0`
  built `:v1.3.0` with `VERSION=v1.2.3-N-g<sha>`. A `vX.Y.Z` tag now stamps that tag (with `-dirty` kept); any
  other tag, a declared `build_args: VERSION:`, and a tree with no checkout behave as before. The multi-platform
  push bakes from the same arguments, so it pushes the image it built and tested. No product changes: the
  non-version tags in use (agile-cockpit's `sha-<7>`, biz-cockpit's publish, asbundle's registry version) keep
  the described `VERSION`. cleon-firn's Dockerfile, which does not read `VERSION` as a workaround, may now read it.
- **`support:ci-docker-preflight` fetches the docker client under `DELIVERY_DOCKER_BOOTSTRAP=1`** (si#1141), on
  Linux, before it probes, so a runner kind that asks for the bootstrap gets it in the job's first docker step.
  It provisions the client only and **does not fix daemon access** (Marco, 2026-12-13): a client the socket
  refuses stays red with the probe's report (uid, groups, socket mode, way out), so a group membership that never
  reached the runner's process is not masked. Without the flag a missing `docker` is red at once and the message
  names the flag. A static client fetched into `build/tools/bin` is appended to `$GITHUB_PATH` for later steps.
  A failed install script or `systemctl enable --now docker` is now a warning with its rc, no longer swallowed.
- **A deploy that finds no published tag names both readings** (si#883): `<ref> does not serve '<tag>' to this
  host, so nothing was deployed: the tag is not there, or the registry would not say because this host is not
  logged in to it (a private package answers both alike; `docker login <host>` first)`. No client wording is
  parsed (si#740).
- **The launcher's `cd` no longer reads options or `CDPATH`** (si#883): a relative value gets a `./` prefix and
  runs as `CDPATH= cd --`, also in the two cache blocks (si#600, si#865), where a bare `cd` searched `CDPATH`.
- **`test:release-notes` asks for a missing ticket in the range's own spelling** (si#1138): `si#N`, or a
  `si<N>-` branch, gives `si#N`; otherwise `#N`.

**simplon's own release:** `release all` pins `notes` to `with: { source: page }`, so its GitHub notes are this
page's section, and a dispatch now needs its `## X.Y.Z` section on main first: a version without one stops after
`release check` and before the tag. The `with-what/rules.md` counts are set to what the census computes over the
merged tree (si#48).

### Also in this release

- si#1125, si#1141, si#883 (part), si#1126, si#1137 and si#1138 reached main through one batch, #1160, folding
  #1145, #1147, #1148, #1151 and #1146. si#1122 landed on main through #1150 and was folded into the batch too.
  The kernel pins its own 0.61.0 and 0.61.1 images (#1152, #1157). These notes came with the batch.

## 0.61.1

A patch for the registry probe 0.61.0 brought in (si#1130). biz-cockpit and
firn could not take 0.61.0: their derived CI went red within a minute.

**The probe no longer asks for an image the job builds itself** (si#1153).
si#1130 made the derived CI ask ghcr.io, before any leaf ran, for every image
the job pins - and that included images the same job builds and that were
never published: biz-cockpit's gate image under `artifacts: ci`
(`build build-ci-image`), and firn's `firn-toolchain:25`, built in every job's
`ci: prepare:` by `build toolchain`. The manifest HEAD answered 404, the probe
stopped the job, and every leaf gated on it was skipped. Now an image reference
the job builds - one of its own `build:image` leaves, or one inside a
`ci: prepare:` command it installs - is taken off the probe, matched on the
exact reference the manifest names (`with: tag:`, otherwise the entry's
`tag:`). A build whose tag is worked out at run time names no reference, so the
probe still asks for it; an image the job pulls without building it is still
probed and still red with the same hint. A job left with nothing to probe gets
no login step, and a workflow where no job logs in gets no `packages: read`.
Nothing to change in a manifest: regenerate the workflows with the new pin.

Also in this release: the kernel pins its own 0.61.0 image (#1152), and the fix lands through #1154.

## 0.61.0

**What a product has to do:**

- **A `workflows:` entry that writes `jobs:` or `on:` must say why, with `exception:`** (si#864, decided by Marco
  2026-12-12 to ship now). Write `exception: "<why no datum expresses this yet, with the ticket that will>"`.
  `handwritten:` is retired and refused by name, never read as an alias: rename it to `exception:`. An
  `exception:` without `jobs:` or `flow:` declines the file as `handwritten:` did, and refuses every other key
  (a misspelt `jbos:` no longer silently declines the file). The refusal fires where workflows are generated
  (`support github workflows` and the derivations), not in `manifest.load`. Measured over every reachable
  manifest on 2026-12-12, this release turns three red until each adds one line: biz-cockpit (`publish`:
  `handwritten:` to `exception:`), firn (`release`) and secure-windows-images (`ci`). The Exception count on
  `with-what/rules.md` is read from the dated workflow census, and the page fails to build without it.
- **Python surface:** `workflowgen.Workflow.handwritten` and `workflowgen.Report.handwritten` are gone;
  `Workflow.exception` holds the reason and `Report.declined` the declined files.

**What a product can now do:**

- **A gate that does not rerun on every push** (si#1058): `ci: gate: { synchronize: false }`. The gate's workflow
  listens to opened, reopened and labeled. Any pull request event while the gate's label is on runs the gate, so
  a pushed head never merges on a skipped run (the review measured that hole and it is closed). A gate with
  `synchronize: false` and no `label:` is refused (an expression rule, Marco 2026-12-12): nothing could give a
  later head a run. A pull request opened with the label runs the gate twice, and every further label added while
  the gate's label is on starts another run, as netctl's own lab does.
- **CI on every branch push instead of pull requests** (si#1058): `ci: { trigger: push }`, refused beside a
  declared `workflows: ci:`. The rest of what netctl needs before its ci, lab and auto-merge can be derived is
  si#1112, si#1113 and si#1114.
- **`test:failures` lists xfail reasons, one line each, and takes the product's not-started mark**
  (si#1052): `with: { not_started: "..." }`, a case-sensitive substring of the skip reason; a blank mark is
  refused. `results_from` is documented with netctl's acceptance-ui gate. A missing report stays red (no exit-0
  switch): "no report" and "no failures" must not be the same value.

**Fixed:**

- **A derived release beside a ci.yml the product keeps** (si#899, part): a product with its own ci.yml, lab
  and auto-merge declared as `exception:` still gets a derived release.yml. It is dispatch-only, gated by
  `release check` on ci.yml by file name, and never waits on a gate file such as a lab. netctl's diff is in #1134.
- **`release check` and the derived publish count a green `workflow_dispatch` run of ci.yml** for the commit on
  the default branch, not only a push run (Marco 2026-12-12). The derived auto-merge (si#874) merges with the
  run's token and dispatches ci.yml, so its commits only ever had a dispatch run and could be neither released
  nor published. A dispatch run counts whatever its inputs; a kept ci.yml must not narrow a dispatched run.
- **Derived CI logs in to ghcr.io for the images the manifest pins there** (si#1130). firn's images went private
  on 2026-12-12 and every pull was `unauthorized`. A job that pulls a pinned ghcr.io image gets `packages: read`
  and a per-job credential helper that answers with the run's token; the runner's own docker config, its
  `credsStore` and its other logins are kept and never written. A refused pull now says what to grant (the
  package's "Manage Actions access", Read) instead of a bare `unauthorized`, also on a streamed run, probing the
  manifest without pulling layers. The container route and the pages, publish and release workflows are si#1135.
- **`test:release-notes` reads a sync of main at the previous tag as a sync** (si#1143): a branch that merged
  main while main stood exactly at the last release's tag was refused as a merge naming no ticket.
- **simplon runs on Windows again** (si#1132, found by asbundle): 0.60.0 named `signal.SIGHUP` at import in
  devservers, so every command of every product ended before it ran.

### Also in this release

- si#864, si#1052, si#1058 (part), si#1130 and si#1132 reached main through one batch, #1121, folding #1115,
  #1116, #1117, #1131 and #1133. The v0.60.0 pin is #1118. si#899's release half came through #1134. These notes came through their own PR.

## 0.60.0

**What a product has to do:** nothing; every change below is opt-in or narrows a refusal. Check these
where a product relies on the old behaviour:

- **A `params:` value read from a variable no `env:` of the workflow sets is no longer refused**
  (si#1024). The generator cannot prove a variable unset (`HOME`, `PATH`, a self-hosted runner's own
  environment, `$GITHUB_ENV`), so the line it writes is `"${NAME?...}"` and the step stops red on the
  runner where the variable is unset; the command never runs over an empty value. On a step whose shell is
  not bash or sh (pwsh, cmd, `python {0}`) such a name is refused at generation, because that guard cannot
  be written there. A shell is read by its program's basename, so `/bin/bash -e {0}` is bash.
- **An artifact name that crosses between jobs is refused only where upload-artifact refuses it**
  (si#1024): `" : < > | * ? \ /`, CR and LF, read from the action's source at the commit its `v4` tag
  pointed to on 2026-12-11 (a moved `v4` is not detected). `app+checked`, `app@checked` and `app checked`
  now cross. The archive's file name is percent-encoded, so no shell or glob reads more into a name. A name
  holding `${{` is refused: GitHub would evaluate it in `with: name:`.
- **A product can collapse waiting main-push CI runs** (si#1075): `ci: { main_queue: single }` beside
  `prepare:`. `each`, the default, keeps one run per push; `single` keeps only the newest waiting main run
  behind the one in progress; `max` runs every push in order (`queue: max`, which gives up cancelling a
  superseded pull-request run). The key is refused beside a declared `workflows: ci:`, where it shapes
  nothing. simplon itself now uses `single`. `release:check` names a run replaced under `single` and points
  at the commit main carries now, because re-running a replaced run can replace the head's waiting one.
- **`token: app` can mint an owner-wide, read-only token** (si#1026): bind `with: { owner: <login> }`
  and no `repository`. It reads the secrets `<OWNER>_OWNER_CLIENT` and `<OWNER>_OWNER_PEM`, a namespace no
  per-repository secret name can produce. A written but empty `repository:` is refused, never widened to
  the owner, and an `owner` that is no GitHub login is refused.

### The workflow census reads with an App token (si#1026)

`docs:workflows-census` takes the token a `token: app` step mints (`GH_APP_TOKEN`) before the user's, and
what GitHub answers decides how it lists: a user token through `/user/repos`, an installation token through
`/installation/repositories`. An installation that is not on all of the owner's repositories, a repository
of another account, a page that ends short and a probe neither route answers are each red with the
reason, never an empty table. The nightly run itself waits on the App being installed (si#1026) and on a
way for the leaf to open its pull request (si#1022).

### Also in this release

- si#1024 reached main through #1108; its last commit, si#1075 and si#1026 through one batch, #1110,
  folding #1106 and #1107. These notes came through their own PR.

## 0.59.0

**What a product has to do:** nothing, unless it wants the new form below. The `cadence: tag` value
and the four diagnoses around it refuse no manifest that loaded before.

- **A leaf can run on the tag alone** (si#1098): `ci: { skip: "<reason>", cadence: tag }`. No ci file
  runs it; the derived `artifacts` job of release.yml runs it wherever the release consumes what it builds.
  firn's `test builder-arm64` is the measured case: with it, firn can drop its declared `builder` release
  job (si#893); the declarations are listed in PR #1102.
- **`simplon.adapters.tools` is promised surface** (si#1089). biz-cockpit imports `bin_dir` and
  `prepend_to_path`; from this release on, a change to them is listed by `release:notes`.
- **`simplon.manifest.yamlkeys` stays internal** (si#1089). netctl's unit test is asked to read its YAML
  with `yaml.safe_load` instead (netctl#2275).

### A leaf on the tag alone (si#1098)

`ci: { skip: }` kept a leaf out of every ci file and, since si#1093, off the tag too; `cadence: nightly`
could not carry a producer the release consumes. A leaf that is too slow for every push but must run before
a release had no form. `cadence: tag` beside `skip:` is that form: one new value of an existing key, and the
reason is the skip's own. ci.yml's "Left out" note names the reason and that the leaf runs on the tag alone,
in release.yml.

- `cadence: tag` without `skip:` is refused (an expression rule, on the ground of `ci: false`: the leaf
  would say nowhere why ci.yml never verifies it). Every other key beside a skip stays refused.
- A ci-file leaf that consumes what only a tag leaf produces is refused, naming the producer; a `registry:`
  artifact stays exempt.
- A tag leaf runs in release.yml only, never in a publish workflow (si#994). A publish aggregate that
  consumes what only a tag leaf produces, or that plans a tag leaf itself, is refused, naming both.
- A tag leaf nothing in release.yml runs (no step consumes its output, or `unattended: false`) is refused;
  where no release.yml is derived (`handwritten:` or no release aggregate), the refusal says the key shapes
  nothing the kernel derives.

### Who installs the kernel (si#1089)

`surface.CONSUMERS` lists every product that installs the kernel, measured on 2026-12-11 over every
repository of the account, and now includes cleon-firn and smcctl. `adapters.tools` moves from internal to
promised; `manifest.yamlkeys` stays internal. Two sentences that typed the size of that set are dated to the
measurement they came from, among them si#935's "six manifests".

### Also in this release

- si#1089 and si#1098 reached main through one batch, #1104, folding #1101 and #1102. These notes came
  through their own PR.

## 0.58.0

**What a product has to do:** check the shortcut table below against your scripts, runbooks and manifest
comments (si#1060); that is the one change every product with a `support` subgroup sees. Beyond that, check
these where a product relies on the old behaviour:

- **A subgroup command's root shortcut carries its subgroup** (si#1060). The old bare words fail as unknown
  commands; no alias is kept. The long forms (`support git commit`) are unchanged.

  | command | old shortcut | new shortcut |
  | --- | --- | --- |
  | `support claude md` | `md` | `claude-md` |
  | `support claude plugins` | `plugins` | `claude-plugins` |
  | `support firn editor` | `editor` | `firn-editor` |
  | `support github workflows` | `workflows` | `github-workflows` |
  | `support git commit` | `commit` | `git-commit` |
  | `support git push` | `push` | `git-push` |
  | `support git prune-branches` | `prune-branches` | `git-prune-branches` |
  | `support git clean` | `clean` | `git-clean` |
  | `support git submodules` | `submodules` | `git-submodules` |
  | `support git auth-scopes` | `auth-scopes` | `git-auth-scopes` |
  | `support tasks catalogue` | `catalogue` | `tasks-catalogue` |
  | `support tasks generate` | `generate` | `tasks-generate` |
  | `support manifest migrate` | `migrate` | `manifest-migrate` |
  | `support manifest model` | `model` | `manifest-model` |

  - `test manifest-model` loses its shortcut where `support manifest model` is placed too (simplon,
    cleon-firn): `./simplon.sh manifest-model` is an unknown command; call `test manifest-model`. A plan that
    names the bare word still runs it, by its group path.
  - firn and smcctl still place their own `support claude-plugins` beside the kernel's `support claude
    plugins`; both now spell `claude-plugins`, so neither gets the shortcut until the duplicate placement is
    dropped. `support claude-plugins` keeps working.
  - netctl's `clean` and firn's `workflows`, ambiguous with the kernel's `support git clean` and `support
    github workflows` until now, get their shortcut back.
- **The kernel pins firn v0.23.0 and no longer deletes `src/.firn-cache/` before `firn gen`** (si#918). A
  product on firn older than v0.22.0 that checks out another firn output gets a false W303 again; delete
  `.firn-cache/` by hand, or move to firn v0.22.0 or later. cleon-firn, the only product placing
  `build:model`, already pins v0.22.0.
- **A release that consumes an artifact nothing on the tag builds, and no `registry:` holds, is refused at
  generation** (si#1093), naming the artifact, its consumer, each producer left off the tag and why. The same
  workflow used to be refused later by the hand-off, without the why.
- **An `archive:` on a `build:image` whose `with:` pins one platform of several is refused at load**
  (si#1094): such a build writes no archive. Narrow ci.yml's build with `ci: { params: { platform: } }`.
- Promised surface, as `release:notes` lists it (si#1062): `artifactsection.Declared.platforms` is the
  declared tuple, was a bool (its truth value is unchanged); `CommandTaxonomy.is_ambiguous` takes the shortcut
  `word`, was the command `name`.

### A subgroup's shortcut names its subgroup (si#1060)

A grouped command's hidden root shortcut is every segment of its group path below the top-level group, then
its name, joined with `-` (`clitaxonomy.flat_alias`); a member of a top-level group keeps its bare name. One
copy of the rule serves `cli.assemble`, `taskgen.render`, the command reference and `Manifest.argv_for`.
Ambiguity is decided on the shortcut word, so a subgroup's `status` no longer meets a top-level `status`. A
shortcut spelt like a top-level group is now refused (Click silently kept the group and dropped the
shortcut); no reachable manifest triggers it. Where several commands spell one shortcut word and a
subgroup's command is among them, rendering the task modules (`taskgen.render`) warns, naming each command.

### firn v0.23.0, and the firn-cache bridge out (si#918)

The kernel's three firn pins (`build model`, `test model`, `test manifest-model`) move from v0.21.0 to
v0.23.0, which carries firn#1478: a checkout of another firn output is no hand edit. The bridge that deleted
`src/.firn-cache/` before each `firn gen` is gone. Two templates are fixed for firn v0.22.0's filter semantics
(firn#1510, a filter keeps an element whose predicate is a function's `false`): `workflowschema.firnt` and
`tasks.firnt` now compare with `== true`. Every committed generated file regenerates byte for byte.

### The `artifacts` job's own time limit (si#1084)

The release aggregate's `ci:` takes `artifacts_timeout_minutes:`, the limit of the derived `artifacts` job of
release.yml over all its steps; unwritten, that job keeps the release job's limit. Where no `artifacts` job is
derived, the key is refused, naming each producer left off the tag and why.

### What is left off the tag is named (si#1093)

A producer with `ci: { skip: }` or `unattended: false` is not run on the tag. What a release consumes from it
used to be named only for a registry artifact (si#920); any other one fell through to the hand-off's "no job
in this workflow produces it", or to nothing. Every such artifact is now named at generation, registry or not;
the registry case stays a note, the rest is refused, one artifact per line. Steps a declared `workflows:
release:` job takes through `derive:` count as on the tag, as the render expands them.

### An image crosses to its promotion job as its archive (si#1094)

An image built and tested in the derived `artifacts` job reaches its promotion job as its OCI archive: bind
`archive:` on the `build:image` and on the `release:image` that pushes it. The push from such an archive was
run against a real registry. A build pinned to the image's only declared platform now writes the archive;
`platforms:` is read through the schema (stripped and deduplicated) wherever it is compared. `test:image`
gains a `source:` port, a directory it mounts, so the product build that writes it runs in the same job.

### `release:notes` lists the promised-surface changes (si#1062)

After writing the notes, `release:notes` diffs `surface.LIBRARY` between the previous tag and the release's
end, reading both with `ast`, and prints every removed name, changed return type and removed or changed
parameter for the releaser to check against the notes. It refuses nothing. A repository without
`surface.py`, and a look that could not be completed, each print their own line, never the green one. The
0.54.0 notes now also name `labhost.parse_colima_resources` returning a `VmSize` and
`githubpackages.newest_tag` gone.

### Also in this release

- The kernel image is pinned to v0.57.0 (#1087).
- si#918, si#1062, si#1084 and si#1060 reached main through one batch, #1095, folding #1090, #1088, #1091
  and #1092. si#1093 and si#1094 came through #1099, folding #1096 and #1097. These notes came through
  their own PR.

## 0.57.0

**What a product has to do:** re-render its launchers (`./simplon.sh support launchers`) and let `test
generated` say whether anything moved: the launcher now makes the kernel's cache root under umask 077
(si#1069). Beyond that, check these where a product relies on the old behaviour:

- **`build:model-binary` with `bootstrap: true` needs firn v0.22.0** (si#1074). The kernel now passes
  `-Pbootstrap=true`, the name firn v0.22.0 gave the property; a product build script still reading
  `firn.bootstrap` (cleon-firn) can drop that name. A product on an older firn that sets `bootstrap: true`
  no longer gets the property its build reads, so its first binary stops at firn's rc 7 again.
- **A blank `ci: runner:` on the release or gated aggregate is refused** (si#1076). `runner:`, `runner:
  null` and `runner: ~` used to move the job to github-ubuntu without a word; name a runner, or drop the
  key to keep the product's `runner:`.
- **The `test:unit` venv no longer lives in `build/venvs/unit`** (si#1069). It is built in the kernel's
  cache root; an old `build/venvs/unit` tree is never read again and can be deleted. On CI every job
  builds it fresh.
- **A non-root runner can run containerised gates after `test:unit` in one job** (si#1068, si#1069): the
  ownership preflight no longer blames the venv's links to the host interpreter, and the venv no longer
  sits in a `build/` tree a root container leaves behind. netctl can retry its switch to `test:unit`.

### firn v0.22.0's bootstrap property (si#1074)

firn v0.22.0 (firn#1454) renamed the Gradle property a product's bootstrap build reads from
`firn.bootstrap` to `bootstrap`, and the kernel still passed the old one. `build:model-binary` now passes
`-Pbootstrap=true` for a product's first binary, unconditionally: cleon-firn is the only reachable manifest
setting `bootstrap: true`, and every firn image it pins is v0.22.0, so no product would be served by
choosing the name per pinned version. The catalogue's parameter help and the refusal of a `bootstrap` value
other than `true` or `false` name firn v0.22.0 as the floor.

### A blank `ci: runner:` is a diagnosis (si#1076)

`ci: runner:` on a release aggregate (si#862) or beside a gate (si#1049) handed a key written with no value
to the runner resolver as `None`, which reads it as github-ubuntu: the release or gated job left the
product's runner, and its `python:` pin with it, without a word. Written and blank is not missing: a
missing key still keeps the product's runner, and a blank one is now refused at load, naming the aggregate
and the way out. The refusal is counted as a diagnosis on `with-what/rules.md`.

### A link is asked for its owner (si#1068)

The ownership preflight before a containerised tool run (`toolchain:run`, the site, vsix, maven and nuget
builds) followed links, so the caller's own `bin/python` links in the `test:unit` venv were read as owned
by root, the owner of the host interpreter, and every containerised gate after `test:unit` in one job on a
non-root runner was refused. A link below the top of the walk is now judged by the link itself, so the
caller's link passes and a foreign link that dangles is reported rather than skipped. The top is still
judged by its target: it is a bind source, and docker resolves a linked one. The docs render's writability
check, which would have dropped the render to `--user 0:0` for the same links, makes the same split.

### The `test:unit` venv in the kernel cache (si#1069)

A venv `python3 -m venv` could not create used to surface as a missing pip, blamed on ensurepip with the
advice to install `python3-venv`. A failed `python3 -m venv` or `get-pip.py` now dies with its exit code
and its own words, and when the nearest existing path on the way to the venv is not writable by the caller,
the run names that path, the caller's uid and, when another uid owns it, that owner and the way out.

The venv itself moved out of `build/`, which a root container run earlier in the same CI job could leave
unwritable for the runner (netctl CI run 48416361419), into the cache root the directory caches use:
`cachedir.root()/<product>/venvs/unit/<requirements path>-<checkout>-<digest>`. The digest covers the
requirements and their includes, the checkout part is a hash of the product root, so two checkouts never
rebuild or prune each other's venv. A lock beside each venv is held while it is built and while a suite
runs from it; after a new build, this checkout's older venvs for the same requirements are removed unless a
running suite holds them. A checkout that is gone leaves its last venv behind; removing `<product>/venvs`
reclaims it when no suite is running. On a CI run (`CI` or `GITHUB_ACTIONS` true) the stamp is not trusted
and the venv is rebuilt on every `test:unit` step, so an unpinned fallback pytest is the current release
there; off CI the stamp's reuse stays.

A cache root the kernel made itself under umask 002 used to be refused as group-writable. Each missing
level is now made with mode 0700, and the launcher makes it under umask 077 on the container route; a root
that was already there is left alone, so a loose one somebody else made is still refused.

### Also in this release

- The kernel image is pinned to v0.56.0 (#1079).
- si#1074 reached main through #1080. si#1076, si#1068 and si#1069 reached main through one batch, #1085,
  folding #1081, #1082 and #1083. These notes came through #1086.

## 0.56.0

**What a product has to do:** run `./simplon.sh support tasks generate --check` (or `test generated`) and
read what it says: the groups a product's CLI module registers are derived now (si#1059), so a group the
old `generate:` list left out is rendered, and every held-back tree is named with its reason. Beyond that,
check these where a product relies on the old behaviour:

- **Delete `generate:`** (si#1059). A list still written is accepted and no longer read, and `support tasks
  generate` and `--check` warn that it should be deleted. A product whose own test compares its generated
  module against that list (netctl's `test_generated_cli.py`) should switch the test to
  `taskgen.selection(mf)` in the same pull request that deletes the key, or the test keeps checking a list
  nothing reads.
- **A command that cannot be rendered is refused by name** (si#1059). A body that does not import, a
  `with:` value with no literal form, or a pinned parameter also described in `params:` used to drop its
  group from the generated module without a word; it now refuses, naming the command and the cause.
- **`ci: runner:` on an aggregate without `gate:` is refused** (si#1049), alone or beside a matrix axis: no
  derived job would read it. A job key written inside `gate:` (`runner`, `timeout_minutes`, `cadence`) is
  told it belongs beside the gate.
- **`ci: { timeout_minutes: }` on a publishing command no job is derived for is refused** (si#1064) when
  the workflows are generated: a command planned by the release aggregate, run by a declared job,
  `unattended: false`, or in a product with no derived `release.yml` and no publish aggregate that plans it.
  Any other `ci:` key on a publishing command of `ci release` is refused at load.
- **`test generated` may go red on a stale file it used to pass** (si#1047). Where several entries share
  one `by:` command, a stale file behind a later entry was refreshed by the first run before its own
  snapshot was taken. A product that went green on such a file sees it red after the bump; regenerate and
  commit.

### The generated groups, derived (si#1059)

`generate:` was a hand-kept list of the groups a product's CLI module registers, and a named group pulled in
its ancestors, never its descendants. A kernel bump that moved commands into `support.claude` and
`support.github` dropped them from netctl with nothing reporting it (netctl#2240): the module lost them and
the drift gate agreed with the list it was rendered from. **`taskgen.selection(manifest)`** now computes
every group holding commands, minus the held-back top-level trees, and `support tasks generate` and
`--check` write and compare that selection.

Two things hold a tree back: a body whose only blocker is a default with no literal form (a Typer
`Option`/`Argument` default, the migration state the list was made for, netctl#1444), and an aggregate that
`passes:` a value, which binds only at assembly. One such command holds back its whole top-level tree
(`support` for `support.git`) and nothing beside it, because a tree split between the generated module and
`simplon.cli.assemble(skip=...)` loses a parent or registers one sub-app twice. Each held-back tree is named
with its reasons on every run. A body module raising something other than `ImportError` at import keeps its
type and traceback and gains a note naming the command. The first fix, a guard refusing a group the list
left out, was replaced by the derivation before it shipped; `with-what/rules.md` records the rejected guard
and the trigger that reopens retiring the key with a load diagnosis.

### A gated job on its own machine (si#1049)

`ci: runner:` beside `gate:` on an aggregate moves the gated job to that machine, in the release
aggregate's form and read by the same reader: the gated job takes the runner's kind and labels and that
machine's docker and disk steps, and no `python:` pin from the product runner (si#997's rule for a release
on its own machine). The decide job stays on the product's `runner:`. The gated-matrix refusal (si#993)
now names "the gate's machine" rather than the product's, and the refusal of `runner:` on a non-release
aggregate (si#862) names both places `runner:` shapes a job. `CiMatrix.runner` is modelled in
`pipeline.firn`.

### A promotion job's own time limit (si#1064)

A derived promotion job (si#916) took the release job's time limit, and the publishing command could not
set its own: `ci:` on a command of `ci release` was refused at load. firn's `open-vsx` went from its
declared 30 minutes to the release job's 120 on its single self-hosted runner. A publishing command may now
write `ci: { timeout_minutes: }` and nothing else under `ci:`. It is the limit of the job derived for that
command: the release's promotion job, over every step of it (placed producers included), and the publish
workflow's job for it (si#994). Unwritten, nothing changes.

### `test generated` snapshots before it runs (si#1047)

Each entry used to be snapshotted, regenerated and compared in turn, so where entries share one `by:`
command the first regeneration refreshed every later entry's file before that entry's snapshot. Now every
entry is snapshotted before any command runs, each distinct `by:` runs once in first-named order, and each
entry is compared against its own snapshot. On simplon a stale `command.py` (template changed, output not
committed) is red where it was green, and the gate runs fewer commands.

### Also in this release

- The kernel image is pinned to v0.55.0 (#1067).
- si#1047, si#1049, si#1059 and si#1064 reached main through one batch, #1077, folding #1070, #1071, #1072
  and #1073. These notes came through #1078.

## 0.55.0

**What a product has to do:** regenerate its workflows (`./simplon.sh support github workflows`) and let
`test generated` say whether anything moved: every publishing command of the release group outside the
aggregate now gets a derived job of its own (si#916), and an aggregate can carry `routes:` and `ci: env:`
on its matrix job (si#1018). Beyond that, check these where a product relies on the old behaviour:

- **`website: after:` is refused** (si#916). The `docs` job now waits for every job that writes a
  `published` artefact, and the refusal names that kind as the way out. simplon was the only reachable
  manifest that wrote `after:` when it was measured.
- **An undeclared environment name in `DELIVERY_ENVIRONMENT` or in the product's own variable is refused**
  (si#1037). It used to fall back to the manifest default without a word (`NETCTL_ENV=prdo` deployed to the
  default). The two variables naming different environments are refused too, with both values in the
  message; the way out is to unset one of them or set both to the same environment. A token on the line
  still wins over both, and an explicit `DELIVERY_ENVIRONMENT` now beats the product default.
- **A nested run of another product inherits `DELIVERY_ENVIRONMENT`** (si#1037). Every run exports it, and a
  child of a different product used to ignore it and take its own default; now it takes the parent's
  environment, or refuses by name if it does not declare it. No such nesting was found in the kernel;
  whether a consumer nests another product's launcher is not measured.
- **`deploy:dev-servers` no longer takes a `with: servers:` mapping** (si#881). An environment's `servers:`
  is the only place a server set is declared, and `with: servers: [<name>, ...]` picks from it; the old
  mapping is refused when the command runs, naming the servers it declared and the exact replacement.
- **The public command model renamed its `ci:` attributes** (si#1021): `TaskCommand.ci_skip` is
  `ci.skip`, `AggregateCommand.gate`, `.matrix` and `.publish` are one `AggregateCommand.ci`, and
  `CiRelease.runner_kind` and `runner_labels` are one `runner`. A product's own code that reads them needs
  the new names.

### The environment a run resolves, decided in one public place (si#1037)

A rollout stage deployed to the default environment, not its own: the stage's step set
`DELIVERY_ENVIRONMENT`, and `cli.main` overwrote it with the product default. The precedence is now a
token on the line, then `DELIVERY_ENVIRONMENT` or the product's own variable, then
`environments.default()`, decided by **`simplon.cli.resolve_environment(argv, environments, groups)`**. It
is public so that a product can ask before it dispatches (netctl#2246): it returns the name with the same
precedence and the same refusals, reads `argv` without changing it (looking past a leading `--no-tui`), and
`main` selects through it. A leading word that is also a group is read as the group, never as an
environment. `simplon.cli.env_token` answers only the token question.

### Every release job derived (si#916)

The second slice of si#916: simplon's own `publish`, `image` and `homebrew-tap` jobs are derived, and
`workflows: release:` carries only `name:` and `note:`. New tasks and kinds carry it:

- **`release:pypi`** checks that every file in `dist/` was built as the tag's version and is the bytes
  `test wheel` installed and ran, then writes a `published` record. The upload is a kernel step after the
  body (`pypa/gh-action-pypi-publish`, `skip-existing`, real runs only, in the `pypi` environment with
  `id-token: write`), and the record is handed on only after it, so a failed upload hands nothing on.
- **`test:wheel`** installs the wheel into a clean venv and runs a smoke command; its record is
  `release pypi`'s evidence.
- **`release:pin-pr`** commits the new image pin on a branch off the default branch and opens or reuses the
  pull request, replacing the inline steps and simplon's own `push-pin`. The pin branch is now
  `pin/simplon-vX.Y.Z`, derived from the image reference; a rehearsal runs it with `--dry-run`.
- **`published` and `pushed`** are kinds of their own, outside the test-evidence rule. `release:image`
  reads the pushed index digest back and records it as `pushed`; a real push without a digest is refused.

In the derivation, a producer that consumes a promotion's output runs inside that promotion's job (the
Homebrew formula is built and tested in `homebrew-tap`), the kernel binds per-branch parameters, and
`docs` waits for every job that writes a `published` artefact.

### Routes and env on an aggregate (si#1018)

`routes` is the third matrix axis: an aggregate under `ci build` or `ci test` with `ci: { routes: [...] }`
renders one matrix job, `<words>-routes`, its cells prepared as a leaf's route cell is and running the
members in plan order with `DELIVERY_ROUTE` on the job. `ci: env:` beside any axis is the matrix job's env
(merged with `DELIVERY_ROUTE` on `routes`); the refusal of `env:` beside an axis without `gate:` is gone. A
member of a `routes:` aggregate may carry no `routes:` of its own, and one whose own `ci: env:` sets
`DELIVERY_ROUTE` is refused, because it would run on one route in every cell. This closes si#1018.

### A `dev-servers` backend (si#881)

`backend: dev-servers` runs the environment's `servers:` from the source tree under `deploy <env> up
local`, in the foreground, through the same body as `deploy:dev-servers`. A published version is refused,
since the servers run the source tree; `down` and `status` say that nothing stays deployed. A server may
carry `venv: { path, requirements }`: the venv is built, rebuilt when it was moved or copied, and `pip
install -r` runs only when the requirements' content digest differs from the stamp written after the last
successful install. A path that is not a venv is refused, never deleted. Refused at load: a `dev-servers`
environment without `servers:`, and `servers:` on another backend the kernel ships. An environment's
servers are modelled in firn (#1050).

### Every key a kernel reader reads is in the model (si#1021)

A test walks every nested key a kernel reader reads from a manifest and goes red on one the firn model has
no property for; the keys 0.54.0 brought with si#880, si#883, si#993, si#994 and si#1018 are modelled
with it. Every kernel section has a class of its own, a command's `ci:` is modelled as a
`CiSection`, and `src/simplon/model/command.py` is generated from the model, so a hand edit outside its
protected regions is red in `test generated`. The renamed attributes are listed above.

### Also in this release

- `healthgate.observe` asks docker about a container (`docker inspect --type=container`), so a volume or
  network of the same name no longer reads as "could not ask" about a container that does not exist
  (si#1041).
- The kernel image is pinned to v0.54.0 (#1048).
- si#916, si#1018, si#1037 and si#1041 reached main through one batch, #1065, folding #1043, #1051 and
  #1063. si#881 came through #1045 and #1050, and si#1021 through #1046. These notes came through #1066.

## 0.54.0

**What a product has to do:** regenerate its workflows (`./simplon.sh support github workflows`), or `test
generated` reports drift: the derived `ci.yml` cancels a superseded pull-request run (si#990), the release
job's permissions are derived from its tasks (si#984), every hand-off is kept 30 days (si#944), a derived
release can carry promotion jobs (si#916) and a `rollout` job (si#786), a bool `false` renders the way the
CLI reads it (si#681), every job with a reap step reclaims its workspace before the checkout (si#991), the
derived jobs no longer run `support install` unless `ci: prepare:` names it (si#1003, below), a member of a
`stop_on_failure: true` aggregate waits for the success of the member before it (si#1013), and a `token:
github` or `env: pass:` leaf gets its token and secrets in `ci.yml`, a gate's file and a cadence file too
(si#1017). Beyond that, check these where a product relies on the old behaviour:

- **An unknown key in an environment of `cd: environments:` is refused by name** (si#880). It used to be
  dropped without a word. The accepted keys are the ones the environment reader reads, so a misspelt key now
  stops the load instead of deploying without it. A `container:` key the `docker` backend does not know, and
  an unquoted `ports:` or `volumes:` entry (YAML reads `22:22` as a number), are refused the same way.
- **`ci: gate: env:` is retired** (si#1018): write `ci: env:` beside `gate:`, and the refusal names it. None
  of the reachable manifests declared a gate when it was measured.
- **`archive:` beside an image without `platforms:` is refused at load** (si#1016), naming `platforms:
  [linux/amd64]` as the way out. It used to be refused only when `build:image` ran, so the derived CI was red
  on every push.
- **On macOS, `support install` reads the Colima VM's size back** (si#889) instead of trusting `colima
  start`'s exit 0, which colima also gives when it ignores the flags of a running VM. A short VM with nothing
  inside is stopped and started with the pinned size; one with containers running is red, naming them and
  the way out. Built from colima v0.10.3's source; not yet measured on a Mac.
- **`simplon.adapters.labhost.parse_colima_resources` returns a `VmSize`, not a tuple** (si#889, missing
  from these notes until si#1062). It returned `(cpu, mem_gb, disk_gb)`; it now returns a frozen
  `VmSize(running, cpu, mem_gb, disk_gb)`, which can be neither indexed nor unpacked, so `parsed[1]` raises
  `TypeError` - on macOS only, where the function runs, so a Linux CI does not see it (netctl#2240). Read
  the fields by name: `parsed.mem_gb`. It also reads only the `default` profile, the one
  `colima_start_argv` starts, instead of the first record with a non-zero size. A line that is not JSON,
  or that profile without `cpus`, `memory` or `disk`, raises `labhost.VmUnreadable`; it used to skip the
  line, or read the missing field as 0, and return `None` when no record had a size. `None` now means
  only that colima lists no such VM. `labhost.read_vm_size()` runs `colima list --json` and
  parses it, and raises `VmUnreadable` when colima fails too. **`warn_if_vm_underprovisioned` is gone**:
  `ensure_colima_vm` sizes the VM itself (a short idle VM goes to `install`, a short busy one is a
  warning), so a product that called it drops the call; `vm_underprovisioned` still names the short
  dimensions.
- **`simplon.adapters.githubpackages.newest_tag` is gone** (si#878, missing from these notes until
  si#1062). It returned the last tag `oras repo tags` listed; `deploy up --version latest` now resolves
  by the kernel's own rule (below), and no function replaces it. A product that called it lists the tags
  with `githubpackages.tags(registry, repository)` and picks one itself.
- **`release push-image` refuses a stale test record beside a current one** (si#938). Until now one current
  `test:image` run beside a stale one pushed. Now any record that names the reference with other bytes
  refuses the push; re-run `test image` with the same `--tag`. A release command whose task has an evidence
  port must bind a test result to it even without `consumes:` (a new expression rule; none of the reachable
  manifests violated it when it was measured).
- **`toolchain:run` sets `UV_PROJECT_ENVIRONMENT`** (si#933) to `<workdir>/<output>/cache/venv/<command>`, so
  a uv gate in an image no longer shares `<project>/.venv` with a host dev server. A manifest `env:` value
  still wins.
- **`deploy up --version latest` resolves to the registry's own `latest` tag** (si#878), else the highest
  release-shaped tag by number, else a refusal naming both absences. It used to take the last tag listed.
- **`support launchers` and `support layout` are placed for every product** (si#690, si#936).
- **An image archive may cross a job boundary only when it holds the build that was tested** (si#1004): the
  last build of the image before `test image` must also be the archive's last producer in the source job.
  The hand-off used to judge the archive by the image's first producer and upload the last one's. Any other
  order is refused at generation, naming which build the test saw and which the archive holds.

### A kernel `docker` backend (si#880)

`backend: docker` runs one container of the product's own image on this machine, driven by the
environment's `container: { name:, ports:, volumes: }`. The image is what `build:image` tagged for the
`deploy: source:` entry when the version is `local` (refused, not pulled, when docker does not hold it), else
`<registry>/<repository>:<tag>`, pulled. `required:` values are passed to `docker run` by name, never as
values on the command line. The health budget is the image's HEALTHCHECK floor; an explicit
`health_budget_s:` below it is refused, and so is an image with no HEALTHCHECK. `down` treats a missing
container as the goal state and says so; `status` answers running and health, `absent`, or docker's own
error. The backend is called `docker` and not `local`: `local` still means the local tree, and a `docker`
environment is not `is_local`. A product's own registration of `docker` still wins.

### Estates, and `--estate` after an env-first group (si#883)

`cd: estates:` names the estate files a product deploys against: `paths:` maps a name to a file, opaque to
the kernel, and the optional `env_var:` names the operator's directory that relative paths are read from
(the product's root when it is unset). `--estate <name>` goes right after an env-first group (`./netctl.sh
deploy --estate lab up`), and the plan's leaves get it as `SIMPLON_ESTATE` and `SIMPLON_ESTATE_FILE`. An
environment's `estate:` beside `deploys:` picks the estate CI deploys, and every derived run line in that
environment carries it. A manifest without `cd: estates:` reads and derives exactly what it did. Refused at
load: a section that is not a mapping, `paths:` missing or empty or holding a non-string, and an
environment's `estate:` that `paths:` does not declare. Refused at run time: an undeclared name, a file that
is not there, no name on a manifest with estates, and `--estate` on one without them. Recording which estate
an instance runs is a later part of si#883.

### Operating a deployed Portainer stack (si#922)

Four catalogue tasks a product binds with `with:`, each refusing an environment whose backend is not
`portainer`. **`deploy:stop`** and **`deploy:start`** stop and start the stack without removing it ("already
stopped" and "already running" change nothing and say so). **`deploy:version`** prints the version the stack
runs, read from its `SIMPLON_VERSION`, with no fallback: a stack still deploying, failed, or without the
variable is refused, saying which. **`deploy:run`** runs a one-off command in a new container of one service,
built from the document Portainer deployed, at the running version's image with the service's environment
and mounts, and removes it afterwards; the rc is the command's own. `stopped: [<service>]` makes a stopped
service the precondition (a restore), naming the product's own stop and start commands while it runs; a
`stopped:` name the stack lacks, `env_file:`, `secrets:`, `configs:`, a relative bind and a named volume the
carrier lacks are refused. Measured against portainer-ce 2.45.0: Portainer's stop removes the containers and
keeps the stack. This takes over the `deploy:version` half of si#693.

### A compose stack around a suite (si#1019)

**`deploy:compose`** brings a compose file up or down, bound with `with:` (`action: up` or `down`, `file:`,
`timeout:`). `up` is `docker compose up -d --wait` (900 s by default) and, as a gate member, every later member waits for
its success. `down` names every container of the stack with its state, prints the log of each one in trouble
(OOM-killed, killed, exited non-zero, unhealthy, restarting), then removes the stack with its volumes; with
`after_all: true` on its command it runs last with `if: always()`. A stack that is not up is the goal state.
docker's `OOMKilled` flag was measured unreliable, so an exit 137 counts as killed whatever the flag says. The
kernel image carries no compose plugin, so on the container route the task refuses and names the venv route.

### Publishing a commit that is not a release (si#994)

**`ci: { publish: [push, dispatch] }`** on an aggregate under `ci: release:` that names no release bundle
derives a workflow named after it (`release publish` gives `publish.yml`). `push` runs after a green CI run on
the default branch started by a push or a dispatch (an auto-merged commit carries only the dispatch, si#899) and
checks out that run's commit; `dispatch` takes an optional `tag` input and first asks GitHub for such a run of
the commit, the question `release check` asks. The tag is `sha-<7>` or the input, read by each step
as `$PUBLISH_TAG`. An `artifacts` job builds what the publishing leaves consume, then one job per publishing
leaf runs with `contents: read` and its catalogue scopes; nothing is cut. Refused: an unknown, empty or
repeated trigger, another `ci:` key beside `publish:`, no CI workflow to wait for, no publishing leaf, a leaf
with `unattended: false`, and a `workflows:` entry of the same name. **`release:image` takes `also: [<tag>,
...]`**: after the push is read back, each alias is set on the same digest with `oras tag` and read back
against it; an alias that is no OCI tag or equals the primary tag is refused before anything is pushed.

### The website without a release: `pages: push` and `include:` (si#995)

**`website: pages: push`** derives `pages.yml`, which runs after a green CI run on the default branch (never
on a raw push) and on a dispatch: a `docs` job runs `by:` and uploads the site, a `pages` job deploys it, and
no tag is cut. `pages: release` is unchanged. **`website: include: { <dir>: <artifact> }`** fetches each
directory artifact at its declared `tag:` into `<output>/<dir>` once hugo has built the site, so a local
`support site` builds the same tree; the GitHub token goes only to GitHub Packages, and with an include the
derived docs job gets `packages: read`. A failed fetch is red, so nothing deploys without it. Refused: an
include whose artifact is undeclared, not a `directory`, or lacks `registry:`, `repository:` or `tag:`; a
directory hugo already wrote at the include path; `after:` beside `pages: push`; `pages: push` beside a
`workflows: pages:` entry or with no CI workflow to follow.

### Derived CI: a chain per matrix cell, launcher routes, literal env (si#993, si#1018)

An aggregate under `ci build` or `ci test` may carry one matrix axis, `ci: { platforms: [...] }` or `ci: {
python: [...] }` (si#993). It renders as one matrix job, `<words>-<axis>`, whose cells run the members as
steps in plan order on one tree, with nothing uploaded between them. A member that is attended or carries
`ci: skip:`, an axis, `cadence:` or `emulates:`, an artifact crossing the chain's edge without a
`registry:`, `gate:` beside an axis, and an axis in a product-written workflow file are refused. A leaf may
carry `ci: { routes: [venv, container] }` (si#1018): one cell per launcher route with `DELIVERY_ROUTE` set,
replacing the leaf's run in the main job, the container cell pulling the kernel image anonymously. `ci: {
env: { K: "literal" } }` puts literals on a leaf's own step wherever it runs; on an aggregate it belongs
beside `gate:`, and `env:` beside an aggregate's axis with no `gate:` is refused, because the matrix job
does not read it yet. `routes:` on an aggregate is still to come under si#1018.

### Promotion jobs and a rollout, derived (si#916, si#786)

`release.yml` derives one promotion job per publishing command of the release group that the aggregate
does not plan and no declared job runs (the first slice of si#916; simplon's own `publish`, `image` and
`homebrew-tap` jobs are later slices). The catalogue carries each release task's permission scopes, and a
promotion job gets `contents: read` plus its task's. Its secrets are checked by the `release` job before
the cut. A publishing command with `unattended: false` gets no job, and the `release` job's note names it.
A declared job that takes a promotion job's name is refused. The `release` job's own permissions are now
`contents: read` raised by the scopes of every leaf the aggregate runs (si#984), not a constant. A release
with both a promotion and a rollout crashed the derivation with `StopIteration`, and a promotion named
`rollout` beside a rollout derived a second job under the same key; both are fixed, and a clash with a
derived job's name says so (si#986).

A rollout (`flow:`) is started by a derived last job `rollout` in `release.yml` (si#786): `gh workflow run
<file> --ref <version>` per rollout, skipped on a dry run. The rollout gains `on: workflow_dispatch`, so
`flow:` no longer needs an `on:` of its own; one a product wrote is kept and the dispatch is added after it.

### A directory template (si#936)

`simplon init` writes `layout: template: 1` and scaffolds `src/<technology>/<project>/`, `build/...`,
`tests/acceptance/` and `tests/system/`, with the orchestrator at `src/python/orchestrator/orchestrator/`.
`layout:` gains `projects`, `project_tests` and `outputs`; a deviation is declared path by path, and nothing
refuses a tree. Without `template: 1` every path is byte-identical. `support layout` reports each path as
conformant, declared or undeclared, and always exits 0.

### System packages, one list for the host and the image (si#935)

An optional `system_packages:` section lists packages per manager (`apt:`, `apk:`, `brew:`). `support
install` meets the list on the host (apt after `apt-get update` and only for exact names, brew on macOS; an
Alpine host is given the `apk add` line to run), and `build:image` and `release:image` pass
`SYSTEM_PACKAGES_APT`, `_APK` and `_BREW` as build arguments. A name the manager would read as something
else is refused at load. `deploy:dev-servers` takes an optional `ready: { http: <url> }` per server and waits
for each once after the start, within 60 s (si#934): a reload parent outliving a worker that died at import
was counted as up.

### The derived jobs' preparation, named by the product (si#992, si#1003)

`ci: prepare:` lists the commands every derived job runs before its leaves, as command words resolved against
the merged tree (`ci: { prepare: [support install] }`), one step each, in the order written. It applies to
every derived job that runs a product command: the main, cadence, gate and cell jobs of `ci.yml`, and in
`release.yml` the `release` job (before the cut, so a failed preparation stops the release before the tag),
`artifacts`, every promotion job and `docs`, the `docs` job of a derived `pages.yml`, the route cells and
every job of a derived publish workflow. A value that is not a non-empty list of command words, or a word the
merged tree does not hold, is refused at load.

The key is now the only source of a preparation step (si#1003). The derived `support install` step that
si#858 added where `toolchains:` is declared is gone: under `CI=true` it provisioned only oras, which is
provisioned on demand anyway. A product without the key gets no preparation step; one that needs a step
(netctl's lab substrate, for example) names it in `ci: prepare:`.

### The firn editor runs the product binary of an aggregate project (si#930)

When a project of the firn workspace carries Java functions, the stock firn holds none of them and the editor
showed false `E181`s. `support firn editor` writes an aggregate project in `editor/` over every
function-bearing project (rendered by firn itself, so a hand-edited file is kept; `--check` writes nothing),
`build:editor-binary` builds its binary in the command's firn-builder image, and `support install`'s
workspace gate then points the editor at `editor/build/firn/firn` and skips the runtime gate. The gate stays
red, naming the build command, until the binary exists. The design waited on the `.vsix` publish of si#549,
released in 0.53.0.

### New tasks

- **`test:stale-branch`** (si#678): does HEAD delete a file origin's default branch changed after the fork,
  or point a submodule at an ancestor of the default branch's commit. A shallow clone or an uninitialised
  submodule is no verdict, not green. Declared, not placed.
- **`test:failures`** (si#679) lists the failing tests per suite from the JUnit reports: PASSED, FAILED,
  INCOMPLETE, or NO VERDICT for a missing or empty report, which is the only exit 1.
- **`test:kernel-pins`** (si#682) compares the kernel pin in the orchestrator's `requirements.txt` with
  `image.pin`'s tag. Declared, not placed.
- **`support:launchers`** (si#690) re-renders `<product>.sh` and `<product>.cmd`; `--check` writes nothing
  and exits 1 on drift, a missing launcher, other line endings, or a launcher it cannot re-render. It names
  a derived name the launcher cannot forward, as `simplon init --launchers-only` does (si#824).
- **`build:model-decorate`** (si#940) runs `firn decorate` with the project's own firn binary and names the
  outcome from its JSON report: nothing to decorate, changed, or would change under `--check`.
- **`support:firn-editor`** and **`build:editor-binary`** (si#930), above.
- **`test:image` takes `caches:`** (si#866), with `toolchain:run`'s shape and its guarantee that a `dir:`
  cache is made as the caller.
- **`support:default-branch`** (si#1020) renames origin's default branch to `main` on GitHub and fixes the
  clone. Without `--force` it is a check that changes nothing and exits 1 when something would change.
  Lines that name the old branch are listed as warnings, never rewritten. Offered, not placed. The GitHub
  half was tested against a stand-in, not a real repository.
- **`docs:workflows-census`** (si#1022) measures, per product the repository's owner owns, which workflows
  are derived, declared, counted exceptions, foreign or missing, into a data file that the new
  `with-what/workflows` page renders. Read-only; a failed fetch is red and writes nothing. simplon places it
  as `support workflows-census`, run by hand; the nightly run waits on a token and a write scope.
- **`deploy:stop`**, **`deploy:start`**, **`deploy:version`**, **`deploy:run`** (si#922) and
  **`deploy:compose`** (si#1019), above.

### firn: pinned to v0.21.0, bounded, and its cache bridged (si#926, si#976, si#918)

simplon's `build model`, `test model` and `test manifest-model` pin `firn:v0.21.0`, which carries the editor
assets (si#926); every generated task class changes only in its region markers. Every firn run now has a
time limit (a `timeout:` with a kernel default), and a run past it says so by name (si#976). `build:model`
deletes firn's `.firn-cache/` before every `firn gen` (si#918): a checkout that put back an older generated
file met a cache record of a newer one, and firn called it a hand edit (W303). The bridge goes when the
firn release closing firn#1478 is pinned.

### Refusals that print a diagnosis, not a traceback

- A name a generated `simplon.model` module lacks, read before `build model` ran, is named with its module
  and the bootstrap order (si#919).
- A manifest that cannot be read, read raw at import, prints the diagnosis alone (si#927).
- A body's `TaskRefused` inside a step is recorded as a refusal with rc 1, not a crash (si#912).
- A missing or unserved deploy version is a `TaskRefused` (si#876).
- `deploy up local` names "the current build" instead of an empty tag (si#879).
- A failed `support install` ends on one line naming the gates that failed (si#923).

### Also in this release

- `build:image` derives the image context's exclusions from the declared test outputs, in a generated
  `.dockerignore` beside a copy of the Dockerfile (si#964); simplon's own `.dockerignore` leaves out
  `.claude/worktrees/` (si#915).
- `release:artifact` logs in with the GitHub token only to GitHub Packages (si#983).
- A `vsix` `beside:` file cannot bring a file from outside the product root into the extension (si#943).
- `release.yml` names an artifact fetched from a registry whose producer is not built on the tag (si#920).
- The image hand-off refusal names the OCI archive as the other way out, and a hosted job's note says which
  Python it gets (si#997), and the product's top-level `runner: { python: }` pins the interpreter of every
  derived job on the product runner that runs the launcher, as an `actions/setup-python` step.
- `support github workflows` names a `support` command the previous generated workflow ran and the derived
  one drops, with the way out (`generated:` plus `test:generated`), and the foreign-file refusal says the
  same before telling a product to delete its file (si#996).
- `test release-notes` no longer counts a merge of the base into a branch, made to resolve a conflict, as
  a silent merge; the pull request that carried the branch is still held to its ticket (si#1011).
- A backend a product registers may declare `required:`/`optional:` without `stack:` (si#877).
- `environments.Provider` gains `require_backend(name=)`, and `is_local` resolves through the backend
  registry (si#845).
- The `.cmd` launcher asks the venv's python before trusting the venv (si#847; not measured on Windows).
- The refusal census walks a task body's manifest reads (si#928), and from where a workflow is rendered
  (si#1010).
- Two tests no longer depend on timing: the hanging-file bound is derived from the kernel's limits (si#914),
  and the prefixed-output test asserts per-server order (si#954).
- The kernel image is pinned to v0.53.0 (#942).
- si#880, si#883, si#889, si#922, si#993, si#994, si#1003, si#1010, si#1013, si#1016, si#1017, si#1018,
  si#1019, si#1020 and si#1022 reached main through one batch, #1044, folding #1023, #1025, #1029, #1030, #1031, #1032,
  #1034, #1035, #1036, #1038, #1039, #1040 and #1042. si#995 came through #1033.

## 0.53.0

**What a product has to do:** nothing, unless it ships a VS Code extension or sets `template: 1`. A product
that ships a VS Code extension can hand packing, checking and publishing to Open VSX over to the kernel
(si#549); the [handover page](../../what/handing-a-package-over/) has the VS Code section. A product that
wants the directory template sets `layout: { template: 1 }` and declares its deviations; `support layout`
shows them (si#936). Nothing refuses a tree: a manifest without `template: 1` gets byte-identical paths
everywhere. With the marker, three defaults move:

- the reports sit in `<output>/reports` (unless `suites.reports` is set);
- each test-gate suite's venv sits in `<output>/venvs/suites/<suite>`, the suite path's parts joined with `--` (the orchestrator
  venv does not move);
- the docs render into `<output>/docs`, which REQUIRES `outputPath = '<output>/docs'` in the product's
  `docToolchainConfig.groovy`.

The output root itself does not move.

Every product now gains `support layout` in its `support` group (si#936); a product with its own `layout`
command named by a `depends_on` has it renamed.

### A VS Code extension, packed, checked and published to Open VSX (si#549)

A new artifact kind `vsix` names the extension's directory (`extension:`, not `source:`, which si#344
refuses on every artifact) and three tasks act on it:

- **`build:vsix-pack`** runs `npm ci` and the extension's own `vsce package` in a digest-pinned node image
  with stdin closed, so a tool that asks a question fails instead of waiting. The version is the release
  tag without its `v`; any other non-empty tag is refused, and no tag means the committed `package.json`
  version. The committed `package.json` is never edited. The kernel compiles nothing: vsce runs the
  extension's `vscode:prepublish`.
- **`test:vsix`** reads the `.vsix` as a zip (identity, version, `main` present, engines) and writes a test
  record naming its path and `sha256`.
- **`release:open-vsx`** publishes only the bytes a passing record names, hashed again right before
  `ovsx publish`. It asks Open VSX before it asks for the token: the same bytes already there are "present,
  nothing to do", other bytes a refusal naming both digests, and no answer a refusal, never "absent". After
  the upload it reads the version back, and a version not visible in time is red with `published (ovsx rc 0)
  but not visible after <N> s; rerun this job to confirm`.

`OVSX_PAT` reaches only the `ovsx publish` line, by name. The token's lines run `npm ci --ignore-scripts`
and npm with `--workspaces=false` in a fresh, empty home, and refuse unless the extension's `package.json`,
`package-lock.json`, `.npmrc` and `npm-shrinkwrap.json` are byte-identical to HEAD. That check is no
boundary against a pack in the same checkout, and the page says so: publish from a job that `needs:
artifacts` and downloads the `.vsix` and its record. The derived `release` aggregate refuses the publish
as a job loop until si#916, and putting the pack in the aggregate would make a rerun repack to new bytes.

Measured against firn v0.21.0 with nothing published: pack, check and its three reds, a dry run, and the
read-back against a version already on Open VSX.

### The `src/<technology>/<project>` directory template (si#936)

- **`layout:` takes four new keys** (si#936): `template` (the integer `1` and nothing else), and the maps
  `projects`, `project_tests` and `outputs`, keyed `<technology>/<project>` with the technology one of `cpp`,
  `dotnet`, `java`, `python`, `site` or `firn`, each value a plain relative directory. A malformed value is
  refused at load time.
- **`template: 1` moves three defaults** (si#936) to the `src/<technology>/<project>` shape: the reports,
  the suite venvs and the docs render directory, listed above. Without the marker they stay where they were.
- **`outputs.for_kind(kind, project)`** (si#936) returns one project's output directory under a technology
  kind, the `outputs:` entry the manifest declares or `<output>/<kind>/<project>`. `firn` is a technology a
  project can be declared under but not an output kind, so `for_kind("firn", ...)` is still refused.
- **`support layout`** (si#936) reports every directory under `src/` and `tests/` as conformant, declared
  or undeclared, and changes nothing.
- **`simplon init` scaffolds the template** (si#936): `src/python/orchestrator` is the python project, with the
  package at its root, `tests/unit/.gitkeep`, `tests/README.md` and `src/README.md`, and the launchers put the
  block itself on `PYTHONPATH`. `init --launchers-only` follows the orchestrator block it finds on disk
  (`src/python/orchestrator/` or `orchestrator/`) before it asks the manifest, so a product that sets
  `template: 1` ahead of moving its orchestrator keeps a working launcher: the launchers follow the
  orchestrator block they find on disk.
- **simplon declares its own tree** (si#936) in `simplon.yaml` without `template: 1`.

### Also in this release

- The kernel image is pinned to v0.52.0 (#932).

## 0.52.0

**What a product has to do:** regenerate its workflows (`./simplon.sh support github workflows`), or `test
generated` reports drift: a derived job now downloads its artifacts when it starts, and a derived release
gains an `artifacts` job and `actions: read` (si#789). Beyond that, check these where a product relies on
the old behaviour:

- **A release tags first and promotes what it built on the tag** (si#789). `release:check` refuses a
  commit without a successful `ci.yml` run triggered by `push` on `main`, naming the commit and the run
  (or that there is none); when it cannot ask GitHub it refuses with that reason. The workflow file name
  `ci.yml` is fixed. A product with a release command gets a derived `artifacts` job that builds and tests
  the release's artifacts on the tag, on every platform the release publishes; the promotion jobs download
  them instead of building again. A red tag run leaves the tag: rerun the failed job, never cut a second
  tag. `release all` is now check, notes and tag only.
- **The 90-day artifact upload of `ci.yml` (si#862) is gone** (si#789): nothing read it once the release
  builds on the tag.
- **A bool parameter is rendered as a flag** in a derived step, and `false` for a parameter that defaults
  to `true` (or is required) is refused at generation (si#789).
- **A product task's parameter without a default** is refused when the derived CI binds no value for it
  (si#903), naming the task and the parameter.
- **`support install` with the `firn` toolchain provisions the editor** (si#900): firn's VS Code extension
  at the pinned firn version, the language server (`--firn-runtime local|docker`, remembered per host),
  and `<product>.code-workspace`, which must be git-ignored. It needs VS Code's `code` on PATH (no `code`
  is red, rc 1, see #924) and a GitHub token that can read firn's releases, which carry the editor assets
  from firn v0.19.0 on: a product pinned below that sees the editor gates red until it bumps its pin.
- **`deploy:dev-servers` runs a product's dev servers on the host** (si#921), and the new host toolchains
  `uv` and `node` (with `node: { version: }`) are provisioned by `support install`. A version given to a
  host toolchain in `support toolchain` is refused. biz-cockpit's move is written up in PR #929.
- **`toolchain:run` caches gain a `dir:` form** (si#865): a host directory made as the caller, beside the
  named-volume form.

### Release: tag first, then promote (si#789)

`release.yml` runs one button: the `release` job checks (now including the green-`main` gate), writes
the notes and pushes the tag; a derived `artifacts` job checks out the tag (or cuts it locally on a dry
run), builds the wheel and the multi-arch image stamped with the release version and tests the image;
`publish` and `image` download and promote. The image crosses as an OCI archive with a digest record and
is pushed with `oras`, then read back from the registry and compared. Measured on a dry run of this
release (run 46044408100, on main before si#900 and si#921 merged): the promotion jobs only download, and `publish` rerun alone still finds `dist`.

### The firn editor (si#900)

`support install` gains three gates for a product that declares `firn`: the extension (checked `.vsix`,
`code --install-extension`), the runtime (a checked binary in `build/tools/bin`, or a script that starts
the pinned firn image over stdio with the tree at its host path) and the workspace. Release reads go
through the token package operations use; no token, an unreadable release, a missing asset and a
checksum mismatch are four separate outcomes. Projects with Java functions are named in this release;
firn v0.21.0 brings the product binary that serves them (#930).

### Dev servers on the host (si#921)

`deploy:dev-servers` takes a `servers:` block (`argv`, `cwd`, `port`, `env`, `prepare`) and runs the
servers as one group: it refuses the container route and a non-local environment, checks the programs,
runs the prepares, frees the ports, and ends every server when one ends or on Ctrl-C, SIGTERM or SIGHUP
(rc 128 plus the signal). `uv` is provisioned at the kernel's pin with pinned digests, Node at the
product's version with the release's `SHASUMS256.txt`.

### Also in this release

- The homebrew tasks refuse with `TaskRefused`, so a refusal is a message and a bug still crashes
  (si#891).
- The refusal census follows a name imported bare from a walked module (si#888).
- The kernel image is pinned to v0.51.0 (#906).

## 0.51.0

**What a product has to do:** regenerate its workflows (`./simplon.sh support github workflows`, the
catalogue's `support:workflows`), or `test generated` reports drift: the GENERATED header of every
generated workflow names the new command words (si#867). A product that renders its CLAUDE.md with
`support claude md` re-renders it for the same reason. Beyond that, check these where a product relies
on the old behaviour:

- **Three support commands moved into subgroups** (si#867). `support claude-md`, `support
  claude-plugins` and `support workflows` are now `support claude md`, `support claude plugins` and
  `support github workflows`; the old words fail loudly (`No such command 'claude-md'`). Their
  coordinates (`support:claude-md`, `support:claude-plugins`, `support:workflows`) are unchanged. A
  product that places one of those coordinates itself at the old word keeps that word alive as a second
  path, because a coordinate at a second path loads without refusal: biz-cockpit, firn and swi place
  `support:claude-plugins` and `support:workflows` that way. Delete those placements to take the
  catalogue's words, or keep them knowingly. `support:workflows` is now placed for every product.
- **`workflows: release:` no longer names the release** (si#862). `release:`, `emulates:` and
  `timeout_minutes:` under it are refused at generation, and so are `runs-on:`, `runs_on:` and
  `runner:` beside `release:` with no `flow:`; one message names every retired key and the place that
  now says it. The release job is derived from the ReleaseCommand (the aggregate under `ci release`
  that `produces: { release: <artifact> }`); its machine, emulation and time limit are
  `ci: { runner, emulates, timeout_minutes }` on that aggregate, and `workflows: release:` only adds
  jobs beside it. firn is the one reachable product that writes these keys (`release:`,
  `timeout_minutes:`, `runs-on:`); its move is written up on #893. A product without a ReleaseCommand
  derives no release.yml and sees no change here.
- **A product with no `workflows: ci:` entry now gets a derived `ci.yml`** when it runs `support github
  workflows` (si#858). A file already at `ci.yml` without the generated header is refused, not
  overwritten, and the message names both ways out (declare it under `workflows: ci:` as
  `handwritten: "<why>"`, or delete the file so the kernel derives it). A
  leaf under `ci build` or `ci test` that does not declare `unattended:` is refused there too. A product
  that declares `workflows: ci:` sees no change: the declared key switches the derivation off.
- **A declared `workflows:` key switches off only the derived workflow of that key** (si#860, si#861).
  Keeping a hand-written cadence or gate file is `workflows: ci-nightly: { handwritten: ... }` (or the
  gate file's stem), the remedy the generator names.
- **The new keys come with their refusals.** `ci:` on a command no derived workflow selects, a bare
  `ci: true` / `ci: false`, a `ci: skip:` without a reason, a bare `merge:`, and malformed `sources:` and
  `ci: gate:` sections each say what is wrong and the form to write; the census on `with-what/rules.md`
  carries each with its kind. All of these keys are new in this release, so a manifest that loaded under 0.50.0
  and writes none of them is not affected.

### Derived CI (si#788, si#448, si#857, si#858, si#860, si#863, si#722, si#886, si#887)

- **si#788:** the design for workflows the kernel derives instead of a product writing them
  (`docs/superpowers/specs/2026-11-22-derived-workflows-design.md`, decisions D1 to D14). Every ticket
  below is a step of it. #788 stays open as the milestone's design ticket.
- **si#448:** the spec amended after measurement: an order from port edges alone is measured out, so
  the derived CI runs in manifest order with "a consumer after its producer" as the only extra
  precedence. #448 stays open for the plan order of aggregates, `parallel:` and the TUI.
- **si#857:** the workflow vocabulary is a firn model (`workflow.firn`: runner kinds, triggers,
  matrix, step, job, workflow) and generates `src/simplon/model/workflowschema.py`. The hand-typed
  runner table is gone; the generated workflows did not change.
- **si#858:** without a `workflows: ci:` entry, `support github workflows` derives `ci.yml` from every
  unattended leaf under `ci build` and `ci test`, nested groups included. New on a command:
  `ci: { skip: "<reason>" }`, and every skipped or attended leaf is named in the job's note with its
  reason. New top-level `runner:` names the machine (`github-ubuntu` when absent). Preparation steps
  gate the leaves, a consumer waits for its producer, `test:report` runs last with `if: always()`
  (catalogue `after_all`), and the workflow carries `permissions: contents: read`.
- **si#860:** variant keys on a `ci build` / `ci test` leaf: `ci: { cadence: nightly | manual |
  "<cron>" }` moves it to `ci-nightly.yml`, `ci-manual.yml` or `ci-scheduled.yml`; `ci: { platforms:
  [...] }` runs it in a matrix of hosted cells (Windows runs `<product>.cmd`); `ci: { python: [...] }`
  adds a `setup-python` cell; `ci: { timeout_minutes: N }` and `ci: { emulates: [linux/arm64] }`.
  `platforms:` beside `python:` or `emulates:` is refused. Hosted macOS and Windows cells are not yet
  measured on a real run; the first product that writes `platforms:` is that measurement.
- **si#863:** simplon's own `ci.yml` is derived; its `workflows: ci:` entry is gone. New on the way:
  runner kind `self-hosted-container`, and `ci: { params: }`, which binds a command parameter where the
  kernel derives the leaf (simplon builds and tests its image amd64-only in CI this way, si#368; the
  release still builds both platforms). simplon's homebrew leaves leave CI with `ci: { skip: }`: on
  every untagged commit the formula refuses a wheel with a local version (si#543, measured on ghr-8),
  and the release still checks the formula. The si#8 type-gate rule is owed per interpreter a workflow runs the suite on, and an
  empty matrix is refused rather than counted as gated.
- **si#722:** `emulates:` on a runner kind that cannot register emulation (an LXC runner, kind
  `self-hosted-container`): a derived CI job names the gap in its note, and a release `ci: { emulates: }`
  on that kind is refused at generation, naming the ways out.
- **si#886:** where a derived run holds a `test:generated` leaf (matched by task), every leaf that is
  the `by:` of a `generated:` entry is left out and named with the reason, because run first in the
  same checkout it made the staleness gate compare the regenerated tree with itself. In a gate, a
  member that consumes an artifact from a left-out member is refused. It hits simplon and
  biz-cockpit (`build export-spec` before `check-contract`); biz-cockpit gets it when it migrates (#895).
- **si#887:** a derived leaf whose task has a required parameter that neither the command's `with:`
  nor `ci: { params: }` binds is refused at generation, naming the command, the parameter and the ways
  out. Measured over the reachable manifests it refuses nothing today. A product's own task with a
  parameter without a default is not checked yet.

### Gates, sources and auto-merge (si#861, si#873, si#874)

- **si#861:** an aggregate under `ci build` or `ci test` may say `ci: { gate: { paths, label, env } }`,
  with `cadence:` and `timeout_minutes:` beside it. `support github workflows` derives
  `ci-<aggregate words>.yml`: a decide job reads the pull request's changed paths and labels, and a
  gated job runs the members once per head SHA, never cancelled. Members leave `ci.yml`. `gate:` on
  anything but an aggregate is refused (an expression rule with zero cost, since the key is new);
  `paths:` take only the `*` / `**` subset of GitHub's filter syntax. No product carries a gate yet, so
  no real runner has run one.
- **si#873:** `sources: [{ submodule: <path>, secret: <NAME> }]` checks a private submodule out at its
  pinned commit with a token, through the new catalogue task `support:sources` (`support sources`).
  Every job the kernel writes runs it right after the checkout. The token reaches git by environment
  only, never on an argv, and is masked and redacted (si#833). An empty secret under Actions is refused
  before git runs. A product that adds `sources:` with a secret re-renders its launchers
  (`simplon init --dir . --launchers-only`); a product without `sources:` renders byte-identical
  launchers and workflows.
- **si#874:** `merge: auto` derives `.github/workflows/auto-merge.yml`, which squash-merges a pull
  request labelled `auto-merge` once every gate for its head commit is green, with netctl's measured
  rules (no fork PR, the labeller needs write access, every derived gate ran, `--match-head-commit`).
  The policy is a firn instance and documented on `with-what/auto-merge.md`. A hand-written
  `auto-merge.yml` is refused until it is deleted. Whether `GITHUB_TOKEN` may read a collaborator's
  permission is measured by the first adopting repository; if it may not, the run is red and nothing
  merges.

### Derived release and pages (si#862)

- **si#862:** `release.yml` is derived from the ReleaseCommand through the firn workflow model, the
  way `ci.yml` is. Two ReleaseCommands are refused, and the si#487 check-first rule holds for every
  ReleaseCommand. New `website: { pages: release, by: <command>, after: [<job>] }` derives the `docs`
  and `pages` jobs with si#851's boundary; `docs` waits for `release` and what `after:` names, and
  carries the release's time limit. `ci.yml` keeps every `path:` artifact a release consumes for 90
  days, from `push` and `workflow_dispatch` runs only; one whose producer runs in CI with
  `ci: { params: }` is not kept and is named with that reason, and a kept artifact named like the
  report upload is refused. simplon's `publish`, `homebrew-tap` and `image` jobs stay hand-written
  under `workflows: release:`. Not yet measured: the promotion uploads on a real CI run, and the
  `docs` job without `setup-python` on a real release.

### Support and test tasks (si#867, si#859)

- **si#867:** catalogue subgroups `support claude` (`plugins`, `md`) and `support github`
  (`workflows`); see above for what a product does about the old words.
- **si#859:** new catalogue task `test:unit` runs a product's own pytest suite in a kernel-provisioned
  venv under `build/venvs/unit/`, rebuilt when the requirements file or one it includes changes.
  Parameters `paths` and `requirements` (required), `config` (passed as `-c`) and `timeout` (default
  1800 s). An empty collection is red, each root is collected on its own, and paths outside the product
  root are refused. pytest is installed only when the requirements do not bring it, and the run says
  so. `test:report` picks it up only when the product wires allure itself. uv/pyproject projects and
  unittest suites keep their product tasks.

### Also in this release

- **#855** pins `deploy/image/image.pin` to the v0.50.0 kernel image.
- The pull requests are #855, #856 (si#788), #868 (si#867), #869 (si#857), #870 (si#448), #871
  (si#858), #872 (si#860), #875 (si#861), #884 (si#873), #885 (si#874), #890 (si#863, si#722), #901
  (si#859), #902 (si#886, si#887) and #904 (si#862).

## 0.50.0

**What a product has to do:** regenerate its workflows (`./simplon.sh support workflows`) if its
release workflow is derived, or `test generated` reports drift where a release leaf declares
`env: pass:`. A product without such a leaf sees no change. Beyond that, check these where a product
relies on the old behaviour:

- **A release leaf's `env: pass:` names are now filled from Actions secrets** of the same names, for
  that step only (si#836). A step before the cut checks that each one is set and refuses naming every
  missing secret and the leaf that passes it; a dry run runs that check too. Set the secrets before the
  next release. A product that worked around this by writing the secret into the workflow's `env:` can
  delete that.
- **A `GITHUB_*` name in a release leaf's `env: pass:` is refused when the workflow is rendered**,
  except `GITHUB_TOKEN` on a `token: github` leaf and `GH_APP_TOKEN` on a `token: app` leaf, which keep
  their existing mechanisms. GitHub cannot store a secret named `GITHUB_*`.

### Release workflow (si#836, si#851)

- **si#836:** a product task with `publishes: true` and `env: pass:` can now run inside `release all`.
  firn's Gradle Plugin Portal publish (`GRADLE_PUBLISH_KEY`, `GRADLE_PUBLISH_SECRET`) is the first user;
  the `.vsix` publish (si#549) can join the same way. The check sees only true or false, never the value,
  the way si#574's app-secret check does. Only the derived `release` job is affected; CI workflows and
  product-written jobs are unchanged. The rejected alternative, a catalogue leaf `release:gradle-plugin`,
  reopens if a second product publishes Gradle plugins.
- **si#851:** simplon's own release splits its Pages deploy out of `docs` into a job `pages`. `docs`
  builds and uploads the artifact with `contents: read`; `pages` deploys it and alone holds
  `pages: write`, `id-token: write` and the `github-pages` environment. On v0.48.0 and v0.49.0,
  `deploy-pages` listed the run's artifacts one second after the upload, did not see it, and failed, and
  rerunning the job uploaded a second artifact that made the next attempt fail too. Now a failed `pages`
  job is rerun alone and finds the one artifact. This changes only simplon: the `docs` job is declared in
  `simplon.yaml`, and no other reachable product deploys Pages from a derived workflow.

### Also in this release

- **#850** pins `deploy/image/image.pin` to the v0.49.0 kernel image.
- The pull requests are #850, #852 (si#851) and #853 (si#836).

## 0.49.0

**What a product has to do:** regenerate its workflows (`./simplon.sh support workflows`) and re-render
its launchers (`simplon init --dir . --launchers-only`), or `test generated` reports drift. Every
generated job gained a step before its checkout (si#756), and the `.sh` launcher template changed
(si#844). Beyond that, check these where a product relies on the old behaviour:

- **A secret value may no longer appear on a command line.** The kernel refuses to run a command whose
  argv contains the value of a name it reads as secret (si#833), naming the variable and not the value.
  A secret has to cross by environment name. Every name in a command's `env: pass:` counts as secret,
  and so do the names the kernel derives (Portainer token, GHCR password, git credential, carrier
  password, tokens, ssh key and state passphrase).
- **An environment may declare `secret:`** beside `required:` and `optional:`. Its values are redacted
  in everything the kernel prints and masked in GitHub Actions. A name under `secret:` that is in
  neither list is refused at load. biz-cockpit's prod environment is the first user.
- **`deploy up` refuses a missing `directories:` path that takes its value from a `secret:` name**
  (si#840), instead of creating it: creating it would put the value on the carrier's command line. Create
  the directory on the carrier yourself, or take the name out of `secret:`.
- **A product whose CI writes `checkout: false` and its own checkout only to reap containers before
  it** can delete both: the generated job does it now (si#756). firn is the one product that wrote it.

### Secret values (si#833, si#839, si#840)

- **si#833:** new module `simplon.kernel.secrets`. Each kernel reader declares whether the name it
  derives is secret, and a census test turns red when a reader adds a name without saying so. A value
  read as secret is redacted to `***` on stdout, stderr, the step log, the run transcript and the step
  headers, masked with `::add-mask::` in GitHub Actions (a multi-line value line by line, since a
  workflow command is one line), and refused on argv. The value stays visible in `docker inspect` of the
  kernel's container: accepted, with its reopen trigger recorded in the module head and on the manifest
  page.
- **si#839:** two more census walks over the kernel's syntax trees. Every environment read of a secret
  name goes through `secrets.read`, and every output primitive either redacts or is named with its
  reason. They found five direct reads (`GITHUB_TOKEN` in three places, `GH_APP_TOKEN`,
  `NEXUS_ADMIN_PASSWORD`), the token from `gh auth token` and the Nexus password from its container file
  unregistered, and the TUI showing a secret in its details pane and copying it to the clipboard
  unredacted. All are fixed.
- **si#840:** three places a value still reaches were measured against a real Portainer CE 2.45.0, and
  decided. The `_stat` probe's request body and a child's output under `capture=False` are accepted,
  with reopen triggers. Portainer stores the stack env in clear and shows it to anyone the stack is
  opened to: accepted, and `deploy up` now warns once when an environment with `secret:` deploys a stack
  that is not administrators-only, or says it could not tell.

### Workflows (si#756)

- **si#756:** every generated job starts with a step that removes containers a cancelled job left
  running: only those labelled `simplon.run=<product>` with a bind mount inside the job's workspace. It
  runs on runners that are not GitHub-hosted and not Windows, has a five-minute limit, says how many it
  removed (zero is green), warns when it cannot look and fails when an orphan survives removal. This also
  closes #676.

### Launchers (si#844)

- **si#844:** the `.sh` launcher rebuilds a venv whose `pip` names an interpreter that is gone or lies
  outside the venv (si#717's rule, now in the shell before any Python runs), says so in one line, and
  stops naming the venv and the way out when a rebuild does not help. A healthy venv reached through a
  symlink is left alone. The `.cmd` launcher has the same gap and is not changed; measuring it needs a
  Windows host (si#847).

### Also in this release

- **#837** pins `deploy/image/image.pin` to the v0.48.0 kernel image.
- The pull requests are #837, #838 (si#833), #841 (si#839), #842 (si#756, si#676), #843 (si#840) and
  #846 (si#844).

## 0.48.0

**What a product has to do:** re-render its launchers (`simplon init --dir . --launchers-only`), or
`test generated` reports drift: the `.sh` launcher template changed (si#824). Beyond that, check these
where a product relies on the old behaviour:

- **`SIMPLON_CARRIER_SSH_KEY` is retired.** `deploy carrier` reads the carrier's ssh private key as
  content from `SIMPLON_CARRIER_SSH_PRIVATE_KEY`, for example
  `SIMPLON_CARRIER_SSH_PRIVATE_KEY="$(cat ~/.ssh/id_ed25519)"` (si#819). A host path in the old name
  is no longer read.
- **A product with a `deploy:carrier` command must re-render its launchers** even where nothing else
  changed for it: the kernel now derives the names that command reads (si#812, si#819), and a launcher
  rendered by an earlier kernel fails the stale check.
- **Three new load-time diagnoses** can refuse a manifest that loaded before: a carrier with
  `proxmox:` whose name Proxmox refuses as a hostname, whitespace in a `runner: token_from:` or a
  `portainer: url_from:` prefix on a carrier the kernel makes (si#820), and a `runner: repository:`
  outside GitHub's characters (si#815). None of these could have worked.
- **`deploy carrier` mints the Portainer API token** that `deploy up` reads, when run at a terminal
  outside CI, and shows it once (si#784). A second run mints none.
- **`deploy up` on a carrier with no `proxmox:` creates a missing declared directory** instead of
  refusing (si#808). A carrier the kernel builds still refuses and names `deploy carrier`.

### Carriers (si#784, si#812, si#815, si#819, si#820)

- **si#784:** the Portainer play mints the API token right after its admin login and prints it once as
  `<url_from>_TOKEN=ptr_...`. Only an interactive run mints (`CI` unset and stdout a terminal; the
  kernel decides and hands the play the decision). A run that may not mint says so and how to mint. A
  second run finds the token by its description, mints none and prints its prefix and a revoke
  command. Every task that sees the admin JWT, the password or the raw key runs under `no_log`,
  including two earlier tasks that sent the JWT unhidden, and each hidden call still says why it
  failed.
- **si#812:** on the container route, `deploy:carrier` gets the names its carrier declares without
  repeating them in `env: pass:`: the Portainer password, the runner token, the Proxmox token, the
  state passphrase and the ssh key. The list is derived by `carrier.variables_read`, beside the readers.
- **si#815:** no manifest string is written into a carrier play any more. The runner's repository,
  name, labels and token variable name, and the Portainer password and token variable names, go into
  the one vars file both plays read, tagged `!unsafe` (now `manifest_vars.yml`). The plays read every
  secret by variable name. Before, a hostile label or prefix ran code on the controller.
- **si#819:** the ssh key crosses into the Ansible container as a variable, is written mode 0600 into
  a tmpfs and the variable unset before `ansible-playbook` runs; no host path is mounted. A missing,
  empty or malformed key is a diagnosis before Pulumi creates the machine, and the value is never
  printed. CRLF line ends and a missing final newline are repaired, because ssh-keygen fails on both
  with a message that names neither.
- **si#820:** the carrier name check above covers the three places the name reaches unquoted
  (inventory, the Pulumi container's shell line, `build/carrier/<name>`). The narrower form for every
  carrier (lowercase letters, digits and inner hyphens only) was built and struck: it would be an expression
  rule that buys one form, not safety. The Portainer play now stops first on an empty admin password,
  naming the variable.

### Carrier directories (si#808, si#809, si#825)

- **si#808:** the directory is made with `install -d` in a short-lived pinned busybox container
  through Portainer's Docker proxy, binding the deepest existing parent. No parent below `/` is a
  refusal. No shell is involved; every argv word is a constant, a parsed number or the validated path.
- **si#809:** a `directories:` `path:` may be or contain `${NAME}`, resolved at `deploy up` from the
  values the deployment sends, so the checked directory is the one the stack's bind mount names. Every
  name must be in `required:` or `optional:` or be `SIMPLON_VERSION`; no `$NAME` and no default form.
  An empty optional name is a diagnosis naming every such path. `deploy carrier` does not resolve a
  templated path; it names it and leaves it to `deploy up`.
- **si#825:** the parent walk refuses a relative path as an internal error instead of looping, and a
  resolved path is printed with its template beside it (`/srv/app/db (from ${DATA_DIR}/db)`). The
  `install -d` lines keep only the real path, so they stay runnable.

### Launchers (si#824)

- **si#824:** a derived name with `-` (`url_from: my-haus` gives `my-haus_PASSWORD`) is forwarded.
  Before, the render-time filter and the launcher's `compgen -e` loop both dropped it, and the run
  ended with "not set" while the host had it set. A name no launcher can carry (`$`, quotes, `%`, `!`,
  `,`, `;`, `=`, whitespace, or a name the launcher sets itself) is still left off, but now named at
  render time and by the kernel before the command runs, with the way out.

### Image builds (si#826, si#829)

- **si#826:** a missing `contexts:` file that a command makes ends with that command's advice, not
  with "fix the entry".
- **si#829:** the missing-path refusal prints the computed count instead of "two" for any count above
  one, and on a multi-platform build names the entry that declares each missing path, in the header and
  in the tail.

### Also in this release

- **#816** pins `deploy/image/image.pin` to the v0.47.0 kernel image.
- The pull requests are #804 (si#784), #816, #817 (si#812), #818 (si#815), #821 (si#808),
  #822 (si#820), #823 (si#809), #827 (si#819), #828 (si#826), #830 (si#829), #831 (si#825) and
  #832 (si#824).

## 0.47.0

**What a product has to do:** regenerate its workflows (`./simplon.sh support workflows`) and its
launchers (`simplon init --dir . --launchers-only`), or `test generated` reports drift. Beyond that, check these where a product relies on the old behaviour:

- **A CI workflow with no `on:` is no longer refused.** A workflow made only of `jobs:` that declares
  no trigger now runs on `pull_request`, on `push` to `main` and on `workflow_dispatch`. A product
  whose own `on:` says the same can delete it; one that writes `[push, pull_request]` runs its CI twice
  per pull request push and can delete it too. A declared `on:` is kept as written.
- **A forwarded secret reaches only the command that declares it.** A name in a command's
  `env: pass:` no longer reaches the dependency install or the version check, and in the kernel every
  forwarded name the running command does not declare is unset before its code runs. An aggregate
  keeps its members' names; a command that runs the gates keeps them all. The value is still visible
  in `docker inspect` of the kernel's container.
- **`deploy up` with `backend: portainer` can refuse before deploying**: a private `ghcr.io` image
  with no ghcr.io registry entry in Portainer stops the deploy, naming the images and the way out.
  With `<url_from>_GHCR_USER` and `<url_from>_GHCR_PASSWORD` (a token with `read:packages`) set, it
  creates the entry instead and deploys.
- **A carrier whose `url_from:` is not `PORTAINER` needs a fresh `deploy carrier`** if it was built
  with an earlier kernel: its Portainer was started with an empty admin password (si#802).
- **A product with a `deploy:up` or `deploy:down` command and a `backend: portainer` environment must
  re-render its launchers.** The kernel now derives the names those commands read (si#810); a launcher
  rendered by an earlier kernel fails the stale check and every container-route command is refused
  until `simplon init --dir . --launchers-only` has run.

### Secrets forwarded by the launcher (si#757)

- The launchers keep a command's `env: pass:` names off the install, check and stamp containers;
  only the kernel's own `docker run` carries them.
- The kernel confines the forwarded list (`DELIVERY_ENV_PASS`, the launcher's own export) to what the
  dispatched command declares, in the reflective CLI and in the generated module alike.
- The launcher's plugin step after a dependency refresh runs with every forwarded name withheld, and
  the names are restored exactly for dispatch. On today's launcher paths the two never meet; this is a
  guard, not a fix for an observed leak.
- **si#810:** on the container route, `deploy:up` and `deploy:down` with `backend: portainer` now get
  the names the manifest already declares without repeating them in `env: pass:`: the carrier's
  `<url_from>_URL` / `_TOKEN`, `<url_from>_GHCR_USER` / `_GHCR_PASSWORD`, the clone credential
  (`credential_from:`) and the environment's `required:` and `optional:`. A teardown gets only the URL
  and token. The kernel derives the list from the same helpers its readers use; the launcher forwards
  it and `confine` keeps it for those two tasks only. `deploy:carrier` is not derived yet (si#812).

### Deploy and registries (si#785, si#783, si#802, si#773)

- **si#785:** before the first Portainer write, every `ghcr.io` image in the stack's compose document
  (from the checkout, with the deployment's values substituted) is asked of ghcr.io anonymously: 200
  is public, 401 is private. A 403, a 5xx or no answer is not a verdict and only warns. Portainer's
  registries are asked only for a private image. `has_registry` no longer reads an unreadable answer
  as "missing"; it says it cannot tell.
- **si#783:** when the entry is missing and `<url_from>_GHCR_USER` / `<url_from>_GHCR_PASSWORD` are
  set, `deploy up` creates it through `POST /registries` as a custom registry (URL `ghcr.io`,
  authentication on): Portainer CE 2.45.0 refuses the GitHub registry type on create. The token goes
  only into the request body. Without the variables the refusal names them. Not yet run against a real
  Portainer.
- **si#802:** the carrier's Portainer play read a fixed `PORTAINER_PASSWORD` while the kernel checked
  and forwarded `<url_from>_PASSWORD`; with any other prefix the admin password was empty and the run
  green. The play now reads the name the kernel forwards. biz-cockpit (`url_from: PORTAINER`) was not
  affected.
- **si#773:** `oras login` and `docker login` run under their own limit (`REGISTRY_LOGIN`, 120 s) and
  without the terminal, and a login that times out says so instead of advising `gh auth refresh`.
  The network-limit scan names this call, so a non-literal argv cannot slip past it again.

### A carrier can run an actions runner (si#781)

- **si#781:** a `carriers:` entry takes a third optional half, `runner:` (`repository`, `labels`,
  `token_from`), beside `proxmox:` and `portainer:`. `deploy carrier` then installs actions/runner
  at a pinned version with checksums, registers it on the repository with
  `<token_from>_RUNNER_TOKEN`, and finishes only when the service logs `Listening for Jobs`. The labels
  default to the carrier's name. The token travels on stdin under `no_log` and lands in no file on the
  carrier. A missing token stops the run before Pulumi starts. Auto-update stays on, because GitHub
  stops accepting runners that are not updated.

### Carrier directories (si#782)

- **si#782:** a `backend: portainer` environment may declare `directories:` (`path`, optional
  `owner`, `mode`). `deploy carrier` creates every directory of every environment on that carrier;
  `deploy up` checks its own environment's directories before the first Portainer write and refuses
  a missing one or a wrong owner or mode before the stack is touched, naming the path, `deploy carrier`
  and the commands to run on a carrier the kernel does not build. A check that cannot answer warns. It
  asks the carrier's Docker daemon through Portainer: a helper container with a read-only bind
  mount, never started, whose archive header gives the host owner and mode. A `path` is limited to
  `/`, letters, digits, `.`, `_` and `-`, with no `..`.

### Workflows (si#787)

- **si#787:** the CI default triggers above. simplon's own `ci.yml` takes the default. The default
  branch is the constant `main`; whether a product may still write its own `on:`, and how, is decided
  in the workflows design (si#788).

### Also in this release

- **si#717:** a suite venv whose `pip` names an interpreter that is missing, or one outside the
  venv's own `bin/` (a moved or copied venv), is rebuilt. If rebuilding does not help, the gate stops
  naming the venv and the way out instead of blaming the product's `requirements.txt`.
- **si#772:** `manifest migrate` refuses a duplicated key whose cut would leave invalid YAML (a quoted
  value continued at or left of the key's column), naming the key and both lines, and writes nothing.
- **si#771:** the carrier test asks `docker.pinned_image` instead of carrying its own pin rule.
- **si#803:** the carriers section of the manifest page says only `nesting` is set, and why `keyctl`
  is not (si#5: Proxmox refuses it to an API token).
- **si#436:** the docstring names the deleted probe package.
- **#791** pins `deploy/image/image.pin` to the v0.46.0 kernel image.
- The pull requests are #790 (si#436), #791, #792 (si#772), #793 (si#771), #794 (si#787),
  #795 (si#773), #796 (si#717), #797 (si#785), #798 (si#757), #800 (si#783), #801 (si#781), #805 (si#782),
  #806 (si#802), #807 (si#803) and #811 (si#810).

## 0.46.0

**What a product has to do:** regenerate its workflows (`./simplon.sh support workflows`), or `test
generated` reports drift. The derived release workflow changed in four places: the write scopes moved
onto the `release` job (si#719), the job carries a time limit (si#720), it provisions the launcher in a
step that holds no token (si#718), and it checks the `token: app` secrets before the cut (si#574).
Beyond that, check these where a product relies on the old behaviour:

- **Jobs in the release workflow no longer inherit write.** Every job except `release` gets the
  product's own `permissions:` beside `release:`, or `contents: read` when it declares none. A job
  that pushed or published through the inherited write scopes needs its own `permissions:` block.
- **A bare command group exits 2.** `./<product>.sh build` with no subcommand, or the launcher with no
  command at all, prints the help on stderr and exits 2 instead of 0. A runbook line that dropped its
  subcommand is red now; `--help` and `help` stay rc 0 on stdout.
- **Git remote operations never prompt.** Clone, fetch, ls-remote, pull, push and submodule update run
  with `GIT_TERMINAL_PROMPT=0`, `SSH_ASKPASS=false` and `SSH_ASKPASS_REQUIRE=force`. A missing
  credential, an unknown host key or a passphrase key without an agent fails at once, and the kernel
  names the way out. `SSH_ASKPASS_REQUIRE` needs OpenSSH 8.4 or newer; an older ssh still waits until
  the git remote time limit.
- **An explicit instance id is checked.** `--instance` and the instance environment variable are held
  to the rule a derived id fits (the reserved default, or `[a-z0-9]` up to the product's
  `max_id_len`); anything else is refused naming the source and the limit.
- **Any firn W105 makes `build model` red**, whether or not other templates produced files. The way
  out is the template name in `firn.toml`.
- **A product freshly scaffolded by `simplon init`** has placeholder phase bodies that exit 1 naming
  `<pkg>/cli.py`, so its `deploy all` is no longer green doing nothing.

### The release job (si#719, si#720, si#718, si#574)

- **si#719:** the derived `release` job carries `contents: write` and `packages: write` in its own
  `permissions:`. The workflow level is the default of every other job. A lower `permissions:` beside
  `release:` is no longer refused; the rule that refused it had nothing left to guard and is struck.
- **si#720:** `timeout_minutes:` beside `release:` renders as the derived job's `timeout-minutes`.
  Without it the job carries 120 minutes, not GitHub's 360. A value that is not a positive whole
  number, or the key with no `release:` beside it, is a diagnosis at load. Since si#862 the key is
  retired there: it is `ci: { timeout_minutes: }` on the ReleaseCommand.
- **si#718:** the job's first step is a plain `<launcher> help` with no token in its environment, so
  the launcher's venv is built before any step holds `GITHUB_TOKEN`. Hash-locked requirements, the
  ticket's second half, are not in this release.
- **si#574:** the job starts by checking that the `CLIENT_ID` and `APP_KEY` secrets of every
  `token: app` leaf in the workflow are set, and is red naming each one that is not. It has no `if:`,
  so a dry run runs it too. A leaf in a job that names an `environment:` is not checked, since the
  release job cannot see that environment's secrets; the generated file says so.

### Subprocesses: an outcome for every way a child can fail (si#652, si#653, si#654, si#739, si#740, si#741, si#760)

- **si#653:** `run()` returns a timeout and a start failure as values of its `Result`
  (`timed_out`, `not_started`), each distinguishable from a non-zero rc. The catch blocks callers
  carried around it are gone.
- **si#740:** where a caller read `not ok` as one specific "no", a hung or missing client is now its
  own outcome. A timed-out `oras` makes `deploy` refuse instead of saying a tag is not served, and a
  `--version` that timed out reads as failed, not as a missing tool.
- **si#652:** `run()` decodes a child's output as UTF-8 with replacement, like `run_stream()`. One
  byte that is not UTF-8 is shown, not a `UnicodeDecodeError`.
- **si#654:** network-bound calls (git remote operations, `gh`, `oras`, `docker pull`) run under a
  per-class time limit, and a timed-out run says which tool, which operation and which limit.
  **si#741:** `git submodule update --init` joins the git remote limit.
- **si#739:** `run()` and `run_stream()` take `terminal`. A child declared `terminal=False`, or any
  child when the kernel has no controlling terminal (CI), runs in a process group of its own, and the
  time limit, the grace kill, an abandoned run and a stop kill the whole group, so a git remote helper
  no longer outlives its limit. Children that may need the terminal (sudo, `gh auth refresh`,
  Homebrew's prompt) keep the shared group.
- **si#760:** the network-bound calls that never need the terminal are declared `terminal=False`,
  each measured on a real pty without a credential, and git's remote operations ask nothing (see
  above). `push` now says whether a refused credential or a rebase conflict stopped it.

### Refusals instead of tracebacks, and diagnoses that say which (si#658, si#663, si#665, si#709, si#713, si#716, si#742, si#745)

- **si#658:** the health gate tells "docker could not be asked" from "the container is missing",
  bounds its `docker inspect`, and keeps to its time budget.
- **si#709:** a conan pull that leaves no file at the manifest's `path:` is a refusal naming what it
  did write. **si#745:** a conan publish with no archive at `path:` is a refusal, not a traceback.
- **si#742:** the run transcript's instance line says "not declared", "invalid (...)" or
  "unknown (...)" instead of "not declared" for every failure.
- **si#663**, **si#665**, **si#713** and **si#716** are described in the list above.

### Downloads and host installs (si#668, si#689, si#710, si#744)

- **si#668:** every pinned download carries a sha256. A digest that is not the pinned one is an error
  naming the file, the URL and both digests, with nothing written. Docker's static CLI and oras are
  pinned this way.
- **si#744:** containerlab's install script is fetched at one commit with a pinned sha256, run as a
  file, pinned to one release and told to verify the package checksum, instead of `curl | sudo bash`.
- **si#710:** on the container route (`DELIVERY_ROUTE=inside`) `support install` provisions nothing
  and says so, instead of installing into the throwaway container and reporting it as the host.
- **si#689:** the docker preflight's advice also names the window opened by URI (the JSON authority
  form) and the `/var/run/docker.sock` socket, not only the `docker.context` setting.

### New: `support git clean` (si#714)

- **`vcs:clean`**, placed as `support git clean`, runs `git clean -dx` on the product's checkout.
  Without `--force` it lists what would go and removes nothing; with `--force` it removes exactly that.
  Nested repositories and worktrees are never touched and are named as skipped.

### One mechanism where the kernel had several (si#670)

The duplicates umbrella is done. What a product can notice:

- `firngen`'s "firn ran no template" line is a warning on stdout, through `kernel/log`, instead of a
  bare line on stderr. Kernel refusals from `firngen` and the orchestrator carry the log prefix.
- The kernel's own catalogue is read with duplicate keys refused; a catalogue that is not a mapping is
  named. `manifest.environments.parse` is gone (`parse_data` stays); it had no kernel caller.
- The toolchain splice and `manifest migrate` share one block reader: the splice no longer ends `ci:`
  at a column-0 comment, and places a new command below the last one.
- `run()` takes `inherit=False` to make `env` the child's whole environment.
- One git wrapper, `gitops.git(root, *args)`, with the root always named.
- Every kernel-named image constant goes through `docker.pinned_image`; `build:fetch` and the model
  export stage under a run's own file name, so two runs no longer share one.

### Also in this release

- **si#746:** `test generated` rules on what regenerating changed in the tree as it stands, not on a
  diff against HEAD, so an uncommitted hand edit beside a generated file is no longer called stale.
- **si#743:** simplon's own image e2e test is isolated per run.
- **si#779:** `test release-notes` no longer refuses a merge that brought no commit of its own (its
  branch had already landed through another pull request); such a merge names no ticket. Every other
  empty read is still refused as si#274 refuses it.
- **#712** pins `deploy/image/image.pin` to the v0.45.0 kernel image.
- **#777** makes a failed firn run in simplon's own tests show firn's stderr.
- The pull requests are #712, #715 (si#714), #723 (si#663), #725 (si#713), #726 (si#668),
  #727 (si#709), #728 (si#689), #729 (si#710), #730 (si#716), #731 (si#720), #733 (si#665),
  #747 (si#719, si#718, si#574, as #734, #736 and #738), #748 (si#652, si#653, si#654, si#658, as
  #732, #735 and #737), #750 (si#742), #751 (si#744), #752 (si#745), #755 (si#741, si#740, si#743,
  as #749, #753 and #754), #758 (si#746), #759, #775 and #776 (si#739), #761, #764, #765, #766, #767,
  #768, #769, #770 and #774 (si#670, with #762), #763 via #770 (si#760), #777 and #780 (si#779).

## 0.45.0

**What a product has to do:** regenerate its workflows (`support workflows`), or `test generated` reports
drift: every generated command step now reads `exec ./<product>.sh ...`. Nothing else is required. A
package failure (no token, no `gh`, a registry refusal) now prints as its message alone, rc 1, instead
of at the foot of a traceback. `build_contexts:` on an image is now read and passed to docker as a
directory context; a name that appears in both `contexts:` and `build_contexts:` is refused at load.
Of the reachable manifests only biz-cockpit declares `build_contexts:` when #696 measured them, and its
entry loads unchanged. Kernel log lines carry no colour in a pipe or with `NO_COLOR` set.

### A cancelled run stops the kernel and leaves a record (si#649, si#666, si#667)

- **`kernel.run.run` hands a SIGINT or SIGTERM on to its child** and waits a grace period for it to end
  (under the runner's ten seconds to SIGKILL), kills it if it has not, then re-delivers the signal to
  the previous handler. A pytest child that gets the SIGINT writes its junit; nothing is left running
  reparented to pid 1. An ignored signal stays ignored; Windows and non-main threads keep the plain
  `subprocess.run`.
- **A generated command step `exec`s the launcher**, so the runner's cancel signals the kernel's python
  and not a bash that waits it out. `exec` is written only where the step, job or workflow shell is bash
  or sh, or none is declared; `pwsh`, `powershell`, `cmd`, `python` or an expression keep the plain line.
  Product-written `run:` steps are not touched. A hand-written workflow gets the same effect by writing
  `exec` itself.
- **A gate that a stop ended is recorded as `killed`**, with rc `-signum`, on the console, in the stamp
  (with the run's earlier gates) and in the archive's environment. Before, a stopped gate left no entry,
  and in `accept` the stamp of an earlier green gate stood as the verdict of the cancelled run. The stop
  is then re-delivered, so the process still ends the way it did.

### `build_contexts:` reaches docker (si#664)

- **`build:image` renders each `build_contexts:` entry as `--build-context <name>=<root>/<dir>`**, and a
  `platforms:` bake carries it as a target context. Before, the key was accepted at load and read by
  nothing, so docker resolved the name as an image and failed to pull it.
- The key is now a table (name to path). Each path is held inside the product like `context:`, and a
  missing directory is named before docker starts.
- **New diagnosis:** a name in both `contexts:` and `build_contexts:` is refused at load, since one of
  the two would otherwise be dropped silently.

### Package failures say what to do (si#656, si#697)

- **`githubpackages.token()` with no `GITHUB_TOKEN` and no `gh` on the host** raises the same
  `PackageError` as a `gh` without a login, naming both ways out, instead of a `FileNotFoundError` from
  nuget, maven or the oras and docker logins.
- **`PackageError` is now a `TaskRefused`**, so every package failure prints as its message alone, rc 1.

### One rule for a release version, and `release:tag` asks origin (si#660, si#659)

- **`release.VERSION` is the one reader of a release version.** The release-notes reader and
  simplon's own `push-pin` used `\d`, which accepted a leading zero and non-ASCII digits and spelt `v01.2.3` back as
  `v1.2.3`, a tag that does not exist. A `## 01.2.3` heading is now no section.
- **`release:tag` asks origin for its default branch** (`ls-remote --symref`), as `release:check`
  already did. An actions/checkout-shaped clone has no local `origin/HEAD`, and a stale one outvoted
  origin; both read as `main`. An origin that cannot be asked is refused before anything is cut, with no
  fallback to `main`.

### The catalogue is generated whole from the firn model (si#561, si#645)

- **firn now generates `src/simplon/catalogue.yaml` whole**: groups and tasks come from the M2 catalogue
  model as the kinds already did. The parsed catalogue is equal to the hand-written one; its comments
  moved into the model. The protected region and simplon's own `build model-guard` and `region-guard`
  task are gone: firn reports a hand edit itself (W303) and `build:model` returns rc 4.
- **simplon's own gates pin firn v0.11.0**, read by the suite from one source in `simplon.yaml`.
  `build:model` keeps its W301 refusal for products that pin a firn older than v0.3.0, and names the
  trigger that retires it.

### Also in this release

- **si#655:** kernel log lines paint colour only on a terminal with `NO_COLOR` unset, decided per call
  and per stream.
- **si#661:** `test:image` takes `--user` from `docker.user_args()`, so a host without `os.getuid` runs
  the container as the image's own `USER` instead of failing before docker starts. Simulated, not run
  on Windows.
- **si#662:** `support:toolchain` appends to a `toolchains:` block list written at the key's own column,
  and a comment between items no longer ends the list early.
- **si#669:** a `build:fetch` cache entry takes the umask's mode, like the placed file and its `.url`
  record, instead of `mkstemp`'s 0600.
- **si#657:** a Proxmox API read that times out, is cut short or answers something that is not a JSON
  object is a `ProxmoxError` naming the endpoint and the way out, not a traceback.
- **si#639:** simplon's own CI runs a two-job canary through the kernel's job hand-off on every push.
- **#642** pins `deploy/image/image.pin` to the v0.44.0 kernel image, published and read back by the
  release run.
- The pull requests are #642, #644 (si#639), #648 and #650 (si#645), #651 (si#649), #694 (si#662),
  #695 (si#656), #696 (si#664), #698 (si#655), #699 (si#657), #700 (si#659), #701 (si#669),
  #702 (si#661), #704 (si#660), #706 (si#666), #707 (si#697), #708 (si#667) and #688 (si#561).

## 0.44.0

**What a product has to do:** regenerate its workflows (`support workflows`), or `test generated` reports
drift: every generated checkout now persists no credential, and a self-hosted job gains the docker
probe or a comment naming it. A manifest that still writes `launcher:` is refused at load; move each
name onto the command that needs it, then run `simplon init --dir . --launchers-only`. None of the
reachable manifests wrote the section when #621 measured them. The first `build:fetch` after the bump
downloads each declared file once more.

### `launcher: env: pass:` moved onto the command (si#492)

- **A command now declares `env: { pass: [NAME, ...] }`, and each name reaches that command's
  `toolchain:run` line and no other command's.** A command that does not declare a name never sees it.
  Asked for by firn, which held its own `launcher:` section back until this was answered.
- **The launcher forwards the union of all commands' lists** into the kernel's container, which runs
  simplon's own code only. `simplon init --launchers-only` renders that union, and the stale-launcher
  check compares against it.
- **New diagnoses:** a leftover top-level `launcher:` is refused at load and names the command-level
  form and `simplon init --dir . --launchers-only` as the way out. An `env:` on an aggregate is refused
  too, because an aggregate runs no `toolchain:run` line, and the message points at its members. An
  `env:` on a task gets the existing "belongs on a command" diagnosis.

### No generated checkout leaves the job token in `.git/config` (si#507, si#622)

- **Every `actions/checkout` the generator writes now says `persist-credentials: false`.** Before, any
  step in the job could read the token, build and test steps included. A job that needs a persisted
  credential still says `checkout: false` and writes its own checkout, as firn does.
- **The kernel's own calls to origin bring their own token:** `release:check` and `release:tag` now
  declare `token: github`, and their fetch, `ls-remote` and tag push hand git the run's `GITHUB_TOKEN`
  for that one call, through git's environment rather than its argv. A persisted header is replaced,
  not doubled.
- simplon's own `image` job now pushes its pin branch through a product command, `release push-pin`,
  which takes the tag and refuses anything that is not `vX.Y.Z`.

### A self-hosted runner that cannot run a container says so first (si#623, si#624, si#625)

- **New catalogue task `support:ci-docker-preflight`:** it runs a real container (the busybox pin
  `test:file` already uses) where the kernel uses docker, on either route, and is green only when the
  container ran. A refusal prints docker's own line, the uid, gid and groups the kernel runs as, the
  socket's owner and mode, the `--group-add` gids, and the way out. The generator places it as the
  first step on the runner kinds that get the disk pair; a product that has not placed it gets a
  comment naming the coordinate.
- **`deploy/ci-hosts/` ships `runner-docker-check`** for the runner machine: a drop-in that keeps a
  runner whose user cannot run a container from starting, and a 15-minute timer that checks every
  running runner unit with the groups it really has. No running runner unit is red, not green.
  Installing it is described on `how/ci-hosts`.
- **A docker client that cannot reach the daemon is no longer read as the tool's exit code.** Such a
  client exits 1, the same value as firn's `MODEL_ERROR`, so `build:model`, `test:model` and
  `test:model-format` reported a model error. After a red run, `run_container` now asks the daemon once,
  and if it does not answer, dies with the daemon-unreachable diagnosis naming the socket gap.

### `build:fetch` checks where a file came from, and what mode it gets (si#493, si#497)

- **A file counts as there only when its sha256 and the url it was verified against both match.** A
  moved `version_from` with an unchanged sha256 used to answer "nothing to fetch" and build the old
  archive under the new version; the download cache (si#600) had the same defect. Every file, in the
  tree and in the cache, now carries a `<file>.url` record, and a changed url is fetched and judged by
  the checksum, so a mirror move with the same bytes still passes. A file with no record is no match,
  which costs one extra download per declared file on the first run.
- **A fetched file gets the mode a plain `open()` gives it** (`0o666 & ~umask`), with or without
  `resume`, and so does a file restored from the download cache. It used to be 0600.

### Image builds and missing contexts name what to do (si#546, si#494)

- **`build:image` refuses, before the build, a platform a `test:image` command runs the image on and
  the host cannot run.** The platforms are derived from the test commands (a test with no `platform:`
  runs every declared one), and the probe is a real `docker run --platform`. Only `exec format error`
  means "cannot"; any other probe failure is a warning and the build goes ahead. The refusal names the
  test commands and the command that registers the emulator. An image no test runs on a platform keeps
  the warning alone.
- **A missing `contexts:` file, an image built FROM one the daemon does not hold, and
  `build:image-file` with no recorded build now name the product command that makes it**, spelt the
  way the CLI types it (``run `./firn.sh build gradle` first``), instead of a catalogue coordinate.
  When no command produces it, the message says so and keeps the coordinate.

### `gh:` declares the gh extensions a product needs (si#630)

- **A new top-level section, `gh: { extensions: [owner/repo@version, ...] }`**, read by
  `support install` after the gh gate. Each extension is reported on its own line. An extension listed
  at another version is re-pinned (removed, then installed at the pin), because `gh extension install`
  exits 0 and keeps the old version. Without a gh login each extension is skipped with a hint, not
  failed.
- **New diagnoses:** `gh:` without `gh` in `toolchains:`, a section or `extensions:` of the wrong shape,
  an unknown key, a malformed entry, and the same repository named twice.
- simplon itself declares `github/gh-stack@v0.3.0`. #636 fixed the type check #635 left red.

### `init --force` no longer destroys a grown manifest (si#506)

- **`simplon init --force` refuses, rc 2, when an existing file differs from what the scaffold would
  write**, names each such file, points at `simplon init --dir . --launchers-only`, and writes nothing.
  It used to report success after overwriting the manifest and `cli.py`. Over an unchanged tree it
  still writes the missing files. The 0.28.0 migration steps below no longer prescribe `--force`.

### simplon's own release (si#638, si#509)

- **The Homebrew tap commit has a job of its own, `homebrew-tap`.** A missing or broken App secret
  (si#574) now turns that job red and nothing else: `image` and `docs` need only `publish`. The tap's
  inputs reach it through the kernel's hand-off.
- **Every derived release job archives the test report of the run that gated it**, under
  `if: always()`, from the path in the manifest's `suites: reports:`. A product with no `test:report`
  leaf gets no upload and a comment that says so.

### Also in this release

- **si#544:** a task body's refusal (`TaskRefused`) prints as its message alone, rc 1; the first one
  moved is `build homebrew-formula` without `--source`. Other exceptions keep their traceback but no
  longer print each frame's locals.
- **si#543:** `build homebrew-formula` refuses a wheel with a local version (`+g...`), which brew cannot
  read, and names building on a tagged commit as the way out.
- **si#594:** `build:model` reads firn's template count: a project with no template is nothing to do,
  rc 0, not "nothing was generated". firn v0.10.0's config warnings in its JSON report are printed.
- **si#607:** a lab deploy removes a leftover mgmt network on another subnet when no container is on
  it, and names both subnets when one is, instead of three failed retries.
- **si#503:** the container lifecycle test reports a refused container create as one verdict, in the
  daemon's words. Test only.
- **si#542:** the derived-pipeline test is renamed to say it holds which steps the derivation produces,
  not that each would run bare. Test only.
- **#606** pins `deploy/image/image.pin` to the v0.43.0 kernel image, again published by hand (si#574).
- The pull requests are #608 (si#607), #609 (si#594), #610 (si#493), #611 (si#494), #612 (si#507),
  #613 (si#497), #614 (si#544), #615 (si#503), #616 (si#543), #617 (si#506), #618 (si#542),
  #619 (si#546), #620 (si#509), #621 (si#492), #626 (si#625), #627 (si#623), #628 (si#624),
  #635 and #636 (si#630), #637 (si#622) and #640 (si#638).

## 0.43.0

**What a product has to do:** nothing to keep working. To get the download cache on the container
route, regenerate the launcher (`simplon init --dir . --launchers-only`). A `claude:` key the section
does not read is now refused at load; none of the nine reachable manifests has one.

### `depends_on` can name a command by its group (si#580)

- **`depends_on: [build toolchain]` names the command by its group path**, spelt the way the CLI types
  it, nested groups included (`support tasks generate`). A kernel release that places a new command
  beside a product's own of the same name can no longer leave the product with no way to say which
  one it means: firn's `depends_on: [toolchain]` broke when si#550 placed `support toolchain` beside its
  `build toolchain`.
- **A bare name keeps its meaning**, including the refusal when several groups own it; that message now
  names the qualified spellings as the way out. Plans and step command lines of existing manifests are
  unchanged.
- **New diagnosis:** a qualified entry that names no command is refused at load and the message lists
  what the group holds.

### A default plugin this machine cannot run is skipped and named, not red (si#582)

- **`support claude-plugins` and `support install` exit 0 when a plugin from the kernel's default or a
  language toolchain needs an executable that is not on PATH** (`gh`, `node`, `pyright-langserver`,
  ...). That plugin is not installed, and every run prints ``skipped <plugin>: `<name>` is not on PATH``
  (`would skip` in the dry run). A set complete only because something was skipped never closes with
  "nothing to do".
- **What the product names in `claude.requires:` stays red**, because the product said it needs it.
- An installed plugin whose executable has gone is left in place and warned about.

### `build:fetch` keeps a download cache outside the product tree (si#600)

- **A pinned file is fetched once per machine, not once per checkout.** Requested by firn after GitHub
  Releases answered 504 for hours and every CI job fetching its Gradle archive failed. The cache is
  keyed by the declared sha256 and lives at `DELIVERY_DIST_CACHE` (`off` turns it off), else
  `$RUNNER_TOOL_CACHE/simplon/dist`, else `${XDG_CACHE_HOME:-~/.cache}/simplon/dist`. No manifest key.
- **A hit is verified again on the copy**; a cached file with the wrong checksum is removed and fetched.
  Every cache fault is a warning and a miss: only the fetch decides the exit code, and the run says
  which of "from the download cache", "stored in the download cache", "cache not written" or "the
  download cache is off" happened.
- **The `.sh` launcher mounts the cache into the kernel's container** at `/cache/dist`. The `.cmd`
  launcher passes `off`: Windows drive-letter mounts have not been measured.

### An unknown key in the `claude:` section is refused (si#590)

- **`claude: { auto_instal: false }` used to leave the automatic install on without a word**, and a
  `rev:` in a marketplace entry left it unpinned. A key the section or a marketplace entry does not
  read is now refused, and the message names the keys it takes.

### Also in this release

- **si#589:** the Homebrew e2e tests retry a failed attempt once after 30 s and are red only when both
  fail. The retry is printed as a warning even on a green run. The test PR is #602.
- **#598** pins `deploy/image/image.pin` to the v0.42.0 kernel image, again published by hand (si#574).
- The pull requests are #599 (si#590), #601 (si#582), #602 (si#589), #603 (si#600) and #604 (si#580).

## 0.42.0

**What a product has to do:** nothing.

### A mismatched marketplace's plugins are skipped in the dry run too, and both runs say why (si#596)

- **`support claude-plugins -n` no longer lists a plugin as "would install" when the real run skips
  it.** Reported by firn on 0.41.0: with token-optimizer registered from another source (si#581), the
  dry run still promised to install its plugin. It now prints `would skip <plugin>: its marketplace
  <name> is registered from another source`, and the plugin is not counted as missing.
- **The real run gives the same reason** instead of "its marketplace could not be registered", which
  stays for a marketplace whose registration actually failed.

### Also in this release

- **#595** pins `deploy/image/image.pin` to the v0.41.0 kernel image, again published by hand
  (si#574).

## 0.41.0

**What a product has to do:** nothing. A product's own launcher picks up the corrected comment the
next time it is regenerated.

### The plugin dry run's last line agrees with its exit code, and a marketplace shows its source (si#592)

- **`support claude-plugins -n` no longer ends on an OK line when it exits 1.** Reported by firn on
  0.40.0: on a home where token-optimizer was registered unpinned and the manifest pins it, the dry run
  named the mismatch, printed `OK dry run: 0 marketplace(s) and 0 plugin(s) missing`, and exited 1.
  The verdict line is now a warning whenever the run is red, which also covers a required executable
  missing from PATH (si#396).
- **The dry run lists each marketplace with the source it is registered from and where it comes
  from:** `default`, `product`, or `product, replaces the default` (si#581). The per-plugin origin
  could not show a replaced marketplace, because the plugin itself is still the default's.
- **The lines that register a marketplace, and the dry run's "would register", print the ref**
  (`owner/repo#ref`, the source handed to `claude`), not the repo alone.
- The launcher's comment on the automatic plugin step now names `claude: { auto_install: false }`
  (si#583).

### Also in this release

- **#591** pins `deploy/image/image.pin` to the v0.40.0 kernel image, again published by hand
  (si#574).

## 0.40.0

**What a product has to do:** nothing.

### A manifest refused while the CLI is assembled reads like one refused while it loads (si#585)

- **The refusals `assemble()` makes about a manifest print as their message alone, rc 1**, not at the
  foot of a Python traceback. Measured by cleon-firn on 0.39.0: si#578's refusal of an unquoted
  `bootstrap: true` was right, and arrived under 18 lines of traceback. Assembly runs at import in every
  scaffolded `cli.py`, so only the hook that drops the traceback for a load refusal (si#405) stands
  above it, and these refusals were not of that type. They now are: a `with:`/`params:` key the body
  does not take, a `with:` value of the wrong type, and the three `passes:` refusals.
- A defect keeps its traceback, as before, including a product `cli.py` that does not hand
  `assemble()` the step context its aggregates need.

### A product's marketplace replaces the default of the same name (si#581)

- **A marketplace a product declares under a default's name replaces that default** in the effective
  set, in the default's place. Measured by firn on 0.38.0 against the real `claude` CLI: pinning
  token-optimizer with `ref: v5.13.17` kept the ref-less default as well, so `claude` registered the
  unpinned one first and then refused the pinned one ("its source doesn't match its
  extraKnownMarketplaces entry"), and `support install` ended FAILED.
- **A marketplace this machine registered from another repo or ref is a failure, not "present".** The
  plugin step matched marketplaces by name only, so a machine that had token-optimizer before the pin
  read as complete and never applied it. It now compares repo and ref with what
  `claude plugin marketplace list --json` reports. On a mismatch it adds nothing and installs none of
  that marketplace's plugins, and it names the way out:
  `claude plugin marketplace remove <name>` (its plugins go with it), then run it again. It does not
  remove the marketplace itself, because that removes plugins too. The dry run reports the same, rc 1.
- Measured against claude 2.1.318 in scratch homes: on a fresh home only the pinned marketplace is
  registered; on a home with the unpinned one, the mismatch is named, and after the named removal
  a rerun registers it pinned.

### A product can turn off the launcher's automatic plugin step (si#583)

- **`claude: { auto_install: false }`** stops the launcher from installing missing Claude Code plugins
  before whatever command was typed after a deps refresh (si#525). Plugins then install only through an
  explicit `support install` or `support claude-plugins`, which this key does not touch. Absent, or `true`,
  nothing changes. Asked for by firn: its security review flagged `./firn.sh test all` fetching a
  third-party marketplace on a fresh machine.
- With the key off the launcher says nothing, because the product chose it. A value that is not `true` or
  `false` is refused, so a quoted `"false"` cannot read as truthy. The launcher then still runs the step,
  so the refusal is reported rather than read as "off".

### Also in this release

- **#584** pins `deploy/image/image.pin` to the v0.39.0 kernel image, again published by hand
  (si#574).

## 0.39.0

**What a product has to do:** nothing, unless it pins a `with:` value of a type its body does not
take. No reachable manifest does today. If one does, the loader names the key and the quoted form.

### A `with:` value is checked against the body's type (si#578)

- **A pinned value whose type contradicts the body parameter's annotation is refused**, naming the
  command, the key, both types and the way out. Measured by cleon-firn on 0.38.0: `with: { bootstrap: true }`
  on `build:model-binary` reached `bootstrap: str` as a bool and failed in the body as a traceback.
  Nothing between the manifest and the body converts a `with:` value, so the check now runs wherever the
  key is checked: at load, when the CLI is assembled, and when a gate runs a command.
- **Only scalar annotations are ruled on** (`str`, `bool`, `int`, `float`, `str | None`). An unannotated
  parameter or a wider type is passed on as before.
- The same report confirmed si#575 on a real binary: with `bootstrap: "true"`, cleon-firn's first
  `firnBinary` built in 70 s and its binary validated the product's model.

### Also in this release

- **#577** pins `deploy/image/image.pin` to the v0.38.0 kernel image. As for 0.37.0, the release run
  stopped at the Homebrew tap (si#574), and the image was published by hand from a clone at the tag.

## 0.38.0

**What a product has to do:** nothing. One task takes a new optional parameter, and a firn exit code that
was named "unknown" now has its name.

### A product's first firn binary, under firn v0.6.0 (si#575)

- **`build:model-binary` takes `bootstrap`** (`true` or `false`, case-blind, default false). True adds
  `-Pfirn.bootstrap=true` to `gradle --offline firnBinary`. That property is read by the product's own
  build script, which since firn v0.6.0 (firn#1196, ADR 0105) goes on past firn's rc 7 only when it is set.
  Pass it for the first build of a product's binary, never for the publishing one. It is never inferred,
  and any other value is refused when the task runs. Found by cleon-firn on 0.37.0, from reading the code.
- **firn's rc 7 is named BINARY_BOOTSTRAP**, with the way out: the table follows firn v0.6.0's
  `ExitCode.java`. Measured by cleon-firn: `build model` under firn v0.6.0 exited 7 and was called
  "unknown". It stays red in `build:model` and `test:model`, because the kernel's own `firn gen` is not
  the bootstrap build.

### Also in this release

- **#573** pins `deploy/image/image.pin` to the v0.37.0 kernel image. The release run stopped at the
  Homebrew tap (si#574: the App's secrets were never set), so the image was published by hand from a
  clone at the tag, and the 0.37.0 website and formula did not ship.

## 0.37.0

**What a product has to do:** nothing is removed, and a product on 0.36.0 moves both simplon pins
together, the one in `requirements.txt` and the one in `deploy/image/image.pin`. Three changes can go red on
the bump:

1. **`support toolchain` is now placed by the kernel (si#550).** A product with a command named
   `toolchain` in another group, which a `depends_on` names, now hears "dependency 'toolchain' is
   ambiguous (owned by groups [...])". Measured over every reachable manifest, only firn has one
   (`build toolchain`, which `deploy devcontainer` depends on). The way out: rename that command. A
   product that placed `toolchain: { task: "support:toolchain" }` itself, as cleon-firn did, loads
   unchanged and can delete the line.
2. **A `test:image` run now ends after 300 s by default (si#554).** One that ran longer is red with
   "gave no answer within 300 s". Measured over the last six green CI runs of firn and agile-cockpit, the
   only reachable manifests with `test image`, every such step took 1 to 3 s. The way out: `timeout:` in
   the command's `with:`.
3. **A `workflows: release:` aggregate must plan `release:check` first (si#487).** A manifest that
   declares the dispatch release without it is refused at load, naming the workflow and the member that
   comes first instead. Measured over every reachable manifest, only simplon's declares `workflows:
   release:`, and simplon adopts the check in this release. The way out: add
   `check: { task: "release:check" }` and put it first in the aggregate's `depends_on`. Since si#862 the
   rule holds every ReleaseCommand, and `workflows: release:` names no aggregate.

A product also gains seven catalogue tasks and one token issuer, and uses them only by naming them.
`asset_name` on `kind: file` is optional and `release-assets` is a new kind, so no existing manifest goes
red on either.

### `support toolchain` exists in every product (si#550)

- **The scaffold promised it, and no product had it.** The manifest `simplon init` writes says
  "`support toolchain <name>` adds one", but the task was declared and not placed, so the command
  answered "No such command" (found by cleon-firn). The 0.36.0 way out for a `claude:` section, "run
  `support toolchain claude`", works from this release on without placing anything.
- **Its language list names `brew` too** (si#526 made it a toolchain).
- A test now holds every `support` command the scaffold's comments name to the tree a fresh product
  loads.

### A binary built in an image is taken out and tested alone (si#552)

- **`build:image-file`** copies one file out of an image, for the platform its `kind: file` entry names,
  to that entry's `path:`, mode 0755. Without `tag` it reads what this checkout's `build:image` recorded
  and never pulls; with `tag` it reads the published index and pulls that platform's manifest by digest.
  A directory, a missing path, a tag the registry does not serve, a single manifest and an index without
  the platform are each refused with the way out, and nothing falls back to a local build.
- **`test:file`** runs that file alone in a pinned busybox on musl, which has no libc, so a binary that
  quietly links glibc or musl dynamically is red here and not on a user's machine. It runs with
  `--network none`, and `timeout` (seconds) is required: a run past it is red and its container is
  removed. Its record names the file's sha256, the subject a release that uploads the file compares with.
- **`kind: file` takes an optional `platform:`**, exactly one platform. `build:image-file` requires
  it: a file entry without one, or with one the image does not declare, is refused before docker is asked.
  `test:file` runs the file under the entry's platform, or under the host's when it names none. One entry
  per platform: firn declares two, for linux/amd64 and linux/arm64.
- **`{tag}` in `test:image`'s `expect`** is replaced with the resolved tag, and in `test:file`'s with
  `tag`, else the version the checkout derives. No reachable manifest had `{` in an `expect`, so nothing
  changes meaning.
- simplon proves both on an image of its own: a static and a dynamic file, built for both platforms, the
  arm64 one run under QEMU, and the `tag` path read from a local `registry:2`
  (`src/tests/test_imagefile_e2e.py`).
- **`emulates:` beside a workflow's `release:` registers emulation in the derived release job (si#570).**
  The first 0.37.0 dry run went red on that arm64 run: the release job is derived, runs on a hosted
  runner with no emulator, and took no step of the product's. `emulates: [linux/arm64]` makes its first
  step `docker/setup-qemu-action`, pinned by commit, with the kernel's binfmt image; simplon's own release
  declares it. Anywhere but beside `release:` the key is refused. Since si#862 the key is retired there: it
  is `ci: { emulates: }` on the ReleaseCommand.

### `test:image` is bounded and takes an environment (si#554)

- **Every run has a time limit.** `timeout:` (seconds, default 300) bounds each run; a run past it is red
  with its own sentence, its container is removed, and its verdict record says `rc: null`. A server image
  whose `CMD` never exits no longer hangs the gate (agile-cockpit#157). `timeout: 0` is refused.
- **`env:` is the container's environment**, a mapping passed as `-e NAME=value`. A name with no value
  (`SECRET_KEY: ~`) is forwarded from the caller's environment, so a secret stays out of the manifest; one
  the caller does not have is refused before anything runs. A value is a string or an integer.
  agile-cockpit's `env COCKPIT_REQUIRE_SECRET=0` in front of its `argv` becomes
  `env: { COCKPIT_REQUIRE_SECRET: "0" }`.
- The task's docstring now says that an image with no `mount` usually wants `user: false`.

### `release:github-attach` attaches tested files to the draft release (si#553)

- **A new coordinate, the third moment of a GitHub Release** (after `release:github-draft`, before
  `release:github-publish`). It puts the files bound to `files` on the tag's draft, each with a
  `<asset_name>.sha256` sidecar, and is offered rather than placed. `release:github-draft` is unchanged.
- **What a product writes.** A `kind: file` entry gains the optional `asset_name:`, the name the file is
  published under (`{tag}` is replaced with the task's `tag`); a file bound to `attach` without one is
  refused, and so are two files with the same expanded name. A new artifact kind, `release-assets`
  (a `path:` and nothing else), is where the task records what it attached. The task consumes `files`
  and `evidence` (the `test-result`s of `test:file`) and produces `release-assets`.
- **Only tested bytes.** Before GitHub is asked, each file's product-relative path and `sha256:<hex>` are
  compared with the records the bound tests wrote. A file no record names, or one changed after its
  test, is refused, as is a bound file missing on disk, and so is `attach` bound to no files.
- **Names GitHub would rewrite are refused up front.** GitHub keeps `A-Z a-z 0-9 _ . + @ -` and rewrites
  the rest (other ASCII becomes `.`, non-ASCII and a leading dot get a `default.` prefix), measured
  2026-10-29 on a throwaway draft. A rewritten name would make the published URL wrong, so the name is
  refused in `asset_name` instead.
- **The sidecar is `sha256sum -c` format**: `<hex>  <asset_name>` (two spaces) and a newline. After each
  upload GitHub's own `digest` is read back and compared with the local sha256, for the file and for the
  sidecar. A mismatch, or an asset GitHub reports with no digest, is red.
- **The draft carries exactly the bound files and their sidecars afterwards.** An asset of a name this
  run uploads is deleted and uploaded again (GitHub answers 422 for a taken name), and every other
  asset on the draft is deleted and named in the log, so nothing a later publish makes public lacks
  evidence from this run. A failure after the first upload leaves a half-attached draft; the message
  says what the draft holds, and a re-run puts it right. A published release, two drafts and no draft
  are refused before any byte moves, and `attach` never publishes.
- **The record names URLs that are public only after publishing.** `release-assets` is JSON: per file
  its asset name, `url_after_publish`, sha256 and its sidecar's name, URL and sha256, with URLs of the
  form `https://github.com/<owner>/<repo>/releases/download/<tag>/<name>`. A draft's own download URL
  is `.../download/untagged-<hash>/<name>` and answers 404 without a token, so it is not what the record
  names.
- **GitHub's release listing lags a create.** The end-to-end test (`src/tests/test_githubattach_e2e.py`,
  opt-in, against a throwaway draft on this repository, deleted by id afterwards) measured a draft
  that `create` had answered missing from the listing for several seconds. `attach` finds the draft
  through that listing, so an `attach` right behind a `draft` can be told there is no draft. In a
  dispatch release the build sits between the two, which is why this is recorded and not worked
  around.

### `release:check` refuses a dispatch release before anything is cut (si#487, the last part of si#463)

- **A new coordinate, offered rather than placed.** `release:check <tag>` refuses, each with its reason and
  the way out: a version not spelled `vX.Y.Z` (fixed for the dispatch flow, no manifest key); a run started
  from any ref but the default branch (outside Actions, with no `GITHUB_REF`, it says it did not look); an
  origin it cannot fetch or cannot ask about the tag; a commit origin's default branch does not carry;
  another version tag at HEAD; and a tag origin carries at another commit. A tag at this commit is an
  unfinished release and passes. It asks GitHub nothing: whether a release is published stays
  `release:github-unpublished`'s question.
- **The load holds it first** in the aggregate a `workflows: release:` names (an expression rule, binding
  the kernel's own release too; since si#862 in every ReleaseCommand), and the derived job runs it before the cut and the stamp, so a malformed
  version is refused with the check's message rather than the shell's.
- **simplon's own `release version` command is gone.** It stood in for the check since si#491, checking
  the spelling only; `release all` now starts with `check`.

### `support:docker-preflight` finds docker from the active context, without a sudo symlink (si#564)

- **A new coordinate, offered rather than placed.** `support:docker-preflight` is red only when docker
  does not answer. It names the context and endpoint docker answers on, as `docker context inspect`
  reports them (honouring `DOCKER_HOST` and `DOCKER_CONTEXT`). It never assumes `/var/run/docker.sock`,
  which Colima, Rancher Desktop, Podman and a rootless daemon do not use. A context docker cannot name is
  a warning, never "the default context".
- **`with: { editor: devcontainer }`** also asks what VS Code's Dev Containers extension will see:
  docker without the terminal's `DOCKER_HOST`/`DOCKER_CONTEXT`, because VS Code started from the Dock
  inherits no shell export. It warns, naming the one user setting to add, `"docker.context": "<name>"`.
  The extension reads that setting before it falls back to `default`, which it does when its own
  `docker context ls` fails. This is read from the extension's code (0.471.0), not run on a Mac. The
  check runs no `sudo` and writes no editor setting. Any other `editor` value is refused when the task
  runs.
- **The kernel's socket resolution asks the context too:** first `DOCKER_HOST`, then the active
  context's endpoint, then the old fallbacks. Two guards come with it:
  - **The lab probe** (`Host.probe`, `labhost`) takes a context endpoint on macOS only when it is a
    Colima profile socket. Another daemon answering must not make a dead Colima look alive.
  - **The docker bootstrap** opens up (`setfacl`/`chmod`) only the system socket or an explicit
    `DOCKER_HOST`, never a socket named only by the context.
- **For firn**, at its bump: `deploy preflight` and its own `docker-preflight` body give way to
  `support docker-preflight` on this coordinate, which `deploy devcontainer` keeps in its `depends_on`.

### firn over a product's own project: `test:model`, `test:model-format`, the product binary (si#568)

- **Three new coordinates, offered rather than placed:**
  - `test:model` runs `firn validate --format=json`.
  - `test:model-format` runs `firn fmt --check`.
  - `build:model-binary` builds a product's own firn, with its Java functions, by `gradle --offline
    firnBinary` in firn's `firn-builder` image. The product root is mounted at its own path, because
    `lsp.args` holds absolute host paths. The build runs as the caller, with no network, and with
    `GRADLE_USER_HOME` at `<cwd>/.gradle`. The binary is then run once with `--version`.
- **`binary: build/firn/firn`** on `build:model` and `test:model` runs that product binary instead of the
  image's firn, as the container's entrypoint. A missing binary is refused, naming `build:model-binary`.
- **firn's exit code passes through and is named.** The meanings follow firn v0.5.0's table: 4 is
  OUTPUT_NOT_CURRENT, 70 INTERNAL, and so on. docker's 125, 126 and 127 are named as docker's, and any
  other code is named as unknown.
- **`build:model` changes in three ways:**
  - **It no longer refuses** a file holding only firn's id line, or a file firn reports deleted. firn
    covers both since #966 (firn v0.2.0) and judges more accurately: an empty body is valid output, and a
    partial deletion is a regeneration.
  - **W300/W301 are now rc 4**, not 1. firn itself ends with rc 0 for them, so this verdict is simplon's,
    and the line says so.
  - **Output that is not firn's JSON report** now returns firn's own rc (a usage text on 2, a product
    binary's registry refusal on 6). It is 1 only when firn said 0.
- **`support toolchain firn` writes kernel coordinates now:**
  - `build model` is `build:model`;
  - `test model` is `test:model`;
  - `test model-format` is new.

  A product scaffolded before keeps its `toolchain:run` lines, because the scaffold never overwrites. To
  move, replace each with `task: build:model` / `task: test:model` and keep `image`, `network` and `cwd`
  under `with:`.
- **`support toolchain firn-binary`** writes `build model-binary`, `build model-gen-binary` and
  `test model-binary`, on `firn-builder` with the same tag. firn publishes `firn-builder` from v0.5.0
  on (v0.2.0 has none, measured), so an earlier version is refused by name.
- **The Gradle cache moves.** A product that ran `firnBinary` with `GRADLE_USER_HOME` at the repo root
  (cleon-firn's `/workspace/.gradle`) finds its cache under `<cwd>/.gradle` from now on. A first
  `--offline` run there needs that cache filled.
- **simplon's own `test model` is `test:model`.** Measured: firn v0.2.0's `fmt --check` names four of
  simplon's own model files as not formatted, so simplon does not place `test model-format` yet.

### `token: app` mints a GitHub App token for one other repository (si#534)

- **`token:` accepts `github`, `app` or absent.** A `token: app` leaf binds `repository: <owner>/<repo>`
  in its `with:`, and the generated workflow puts a pinned `actions/create-github-app-token` step
  directly before the leaf's step, with the leaf step's `if:`. Only the leaf's step sees the token, as
  `GH_APP_TOKEN` in its `env:`; no secret reaches a `run:` line.
- **The two secrets are named by the repository.** `marcozwyssig/homebrew-tap` reads
  `HOMEBREW_TAP_CLIENT_ID` and `HOMEBREW_TAP_APP_KEY`. A missing or malformed `repository`, an aggregate
  step whose plan holds a `token: app` leaf, and a step that declares `GH_APP_TOKEN` itself are each
  refused when the workflow is generated, with the way out.

### `adapters.repofile` commits one file to another repository (si#535)

- **Three outcomes, never two:** written (with the new commit), already current (byte-identical,
  nothing committed), or refused (with GitHub's status and message). After a write, the file is read
  back at the new commit, and a difference is refused.
- Nothing in it is specific to a package manager.

### The Homebrew formula is generated, checked and committed to a tap (si#536)

- **`build:homebrew-formula`** renders a formula from the wheel's metadata and measures the install
  closure in a pinned brew image, one `resource` per dependency. Its step parameter `source` is
  `pypi` (the formula names PyPI's URL, and the build refuses unless PyPI's sha256 equals the local
  wheel's) or `local` (a dry run, with a placeholder URL). It has no default.
- **`test:homebrew-formula`** runs `brew audit --strict` and `brew style`, and with `online: true` also
  `--online --new`. PyPI without an answer is no verdict, and no test result is written.
- **`release:homebrew-tap`** is a `token: app` task. It commits the formula through
  `adapters.repofile`, refuses without a bound test result, refuses the placeholder URL, and asks PyPI
  once more right before the commit.
- **The artifact kind `homebrew-formula`** is new.

### simplon releases its own formula (si#537, the Homebrew part of si#449)

- **`brew install marcozwyssig/tap/simplon`** installs the kernel on macOS and Linux. The release's
  `publish` job builds, checks and commits the formula after the PyPI upload, so the formula never names
  a URL that is not live. A dry run renders and audits it and publishes nothing. [The release
  procedure](../../how/releasing/) has the order, the secrets and the rerun rule.
- **The PyPI step has `skip-existing: true`, and `build wheel` sets `SOURCE_DATE_EPOCH`** from the
  commit time, so a rerun of `publish` after the upload rebuilds the same bytes and reaches the tap.
- **CI runs the suite on Python 3.14 too**, the interpreter the formula runs simplon on, in the new job
  `suite-python-3-14`.

### Also in this release

- **`test:manifest-model` runs under firn v0.5.0 (si#565).** The check project named its dependency
  `simplon`, and the staged M2 project is called `simplon-m2`. Since v0.5.0 firn refuses that with E183 and
  exits 3 before validating a statement (seen on cleon-firn#20). The key is now the M2 project's name.
  Measured on simplon's own manifest: the old key is rc 3 under v0.5.0 and rc 0 under v0.2.0, the new one
  rc 0 under both, and rc 1 under v0.5.0 with a broken line appended.
- **`support git prune-branches --remote` reaches a merged branch that exists only on origin
  (si#555).** Before, origin was cleaned only beside a local `git branch -D`, so a branch deleted
  locally after its merge stayed on origin. Only proven-merged branches go; `--unmerged` does not reach
  origin, a branch that heads an open pull request is kept, and without gh's list of open pull requests
  no origin-only branch is deleted. `--dry-run` names them.
- **#533** pins `deploy/image/image.pin` to the published v0.36.0 kernel image.
- **#545** is these notes.
- **The website's redesign is specified (si#348), ordered against si#344.** The design is in
  `docs/superpowers/specs/2026-10-29-the-site-is-simple-design.md`; nothing on the site changes in this
  release.
- **Two comments still said the catalogue names a task's body "until si#400 plan 4c"** (the firn
  catalogue model and the `BODIES` template). 4c had already removed it; they now say the model's `body`
  is the one place a body is named.

## 0.36.0

**What a product has to do:** a product on 0.35.0 moves both simplon pins together, the one in
`requirements.txt` and the one in `deploy/image/image.pin`. One change can go red on the bump, and two
add commands:

1. **A `claude:` section needs the `claude` toolchain (si#525).** A product that kept a `claude:`
   section, as netctl and smcctl do, now hears "the manifest has a 'claude:' section, but 'claude' is
   not in 'toolchains:'". `support install` fails on it, and the launcher prints it after a deps
   refresh. The way out: run `support toolchain claude`, then delete every plugin the default already
   carries. `support claude-plugins -n` marks what is still the product's own with `(product)`.
2. **`support` has two more commands for every product (si#525):** `claude-plugins` and `claude-md`.
3. **`test manifest-model` is new (si#522).** A product with the `firn` toolchain can place it by hand
   as `{ task: "test:manifest-model", with: { image: ... } }`. `support toolchain firn` writes it for a
   product that adds firn from now on.

### Claude support is a toolchain, and `CLAUDE.md` has a central part (si#525)

- **`toolchains:`** is a new top-level list. Its known names are `python`, `java`, `cpp`, `dotnet`,
  `firn`, `claude`, `gh` and `brew`. `support toolchain <name>` adds one. An unknown name, a duplicate
  or a scalar is refused, and the refusal lists the known names. `simplon init` writes `claude` and `gh`.
- **The plugin default is simplon's.** `claude` in `toolchains:` turns on a base set of plugins, plus
  one LSP plugin for each language the list names. A `claude:` section only adds plugins or excludes
  default ones, and an exclusion that names nothing in the default is refused.
- **The plugin step reports one of five outcomes.** It runs in `support install` and after the
  launcher's deps refresh. It says off, skipped with the reason (no `claude` on PATH, CI, the container
  route), nothing missing, installed (with "restart Claude Code"), or failed with the plugin's name.
  Only failed makes `support install` red. The launcher never fails a command over it.
- **`support claude-md`** writes `CLAUDE.md` from the kernel's template, followed by the product's own
  region, which it keeps byte for byte. On the first run, the whole old file becomes that region. It
  also writes `enabledPlugins` and `extraKnownMarketplaces` into `.claude/settings.json` and leaves
  every other key alone. `--check` reports drift.

### `support install` provisions gh and Homebrew (si#526)

- **`brew` in `toolchains:`** installs Homebrew from a pinned `install.sh`, checked against its sha256
  before it runs. The line to put the prefix on PATH is printed; no dotfile is edited. Windows and
  Intel macOS are skipped, not failed.
- **`gh` in `toolchains:`** installs the GitHub CLI through brew, winget on Windows, or GitHub's signed
  apt repository on the Debian family, with sudo where needed. Anything else says there is no way to
  install it here and links the manual.
- **Every gate says present, installed, skipped, no route, or failed.** Only the last two fail the
  command, and every gate runs even after one fails. Each install command is bounded at 600 s.

### The wheel ships the firn M2, and `test manifest-model` validates against it (si#522)

- **The four M2 packages** (`manifest`, `pipeline`, `catalogue`, `vocabulary`) are in the wheel, and so
  in the kernel image. They are versioned with the kernel: a rename or removal shows up here as a
  breaking change, with no deprecation period.
- **`test:manifest-model`** exports the manifest fresh and stages a throwaway firn project below the
  output root. It then runs `firn validate` there. The product's own `firn.toml` is neither read nor
  written. firn's rc passes through. A manifest that does not export, a missing M2, a stage that cannot
  be rebuilt, and an output root outside `build_root` are each rc 1 with the reason.
- **For netctl:** `test manifest-model` can stand beside its own firn gate.

### Also in this release

- **#524** pins `deploy/image/image.pin` to the published v0.35.0 kernel image.
- **#532** is these notes.

## 0.35.0

**What a product has to do:** nothing is removed, and a product on 0.34.0 moves both simplon pins
together, the one in `requirements.txt` and the one in `deploy/image/image.pin`. Three changes may still
show on the first run after the bump:

1. **The root `--help` has one more line (si#517).** Between a product's own epilog and the
   `assembled by simplon …` line, it now says `--no-tui before the command (or SIMPLON_NO_TUI=1 in the
   environment) runs it on the console, without the Textual UI.` A product test that compares the whole
   epilog, or the whole help screen, byte for byte needs that line. A group's `--help` is unchanged.
2. **The buildx builder may be recreated once (si#518).** Where the builder's `/etc/resolv.conf` names
   a loopback resolver, such as systemd-resolved's `127.0.0.53`, `build image` writes
   `build/docker/buildkitd.toml` and recreates the builder with it. `buildx rm --keep-state` runs first,
   so the layer cache survives. Other hosts pay one `docker exec` per build and nothing else.
3. **`c` in the TUI may say something new (si#516).** It no longer claims "copied" for a copy nobody
   saw land. Install `wl-clipboard` (Wayland) or `xclip` (X11) for a copy that is confirmed.

### Bind mounts in `toolchain:run`, and one public mount helper (si#511, si#495)

- **`mounts:` on `toolchain:run` (si#511).** Each entry is `<source>:<target>` or
  `<source>:<target>:ro`. The source is a plain relative path under the product root, and the target an
  absolute path in the container that does not cover the tree mount's `workdir`. Before the run, the
  calling process creates the source and, when the target lies under `workdir`, its host counterpart, as
  the calling user. Docker would otherwise create both `root:root`, measured with docker 29.9.1. A path
  owned by another uid, a file in the way, or a source that escapes the tree through a symlink is
  refused by name before anything is made. From Python, `Toolchain(mounts=[Mount(...)])` and the public
  `toolchain.prepare_mounts(cfg, root, where)` give the same route.
- **`adapters.hostpath.mount_argv` (si#495)** is the one public bind-mount helper, with `readonly` and
  `must_exist`. It translates the source for the container route (si#201) and creates nothing.
  `test:image` now uses it too. The one behaviour that changes: `test:image` also refuses a source that
  escapes the tree through a symlink.
- **For biz-cockpit:** the `-v` splice into `docker_argv`'s argv, and the two directories made by hand,
  can become one `mounts:` entry, or `Toolchain(mounts=...)` with `prepare_mounts` (biz-cockpit#283).
- **For firn:** the private copy of `test:image`'s `_mount_argv` (`imagelsp.py`) can become
  `hostpath.mount_argv(..., readonly=True)`.

### The builder keeps a loopback resolver (si#518)

BuildKit drops loopback nameservers from every RUN step's `resolv.conf` and puts Google's DNS in their
place. So on a network that blocks outside DNS, `apk add` failed inside `build image` while
`docker run` resolved. `ensure_builder` reads the resolver from the builder's own container and passes a
loopback one through, with `network=host` kept. A resolver that cannot be read is a warning naming
si#518, not red.

### The TUI: copying that says whether it worked, and the console mode in `--help` (si#516, si#517)

- **The clipboard (si#516).** Textual copies only by writing OSC 52, which VTE terminals (Tilix, GNOME
  Terminal) drop without a word, so `c` said "copied to the clipboard" over an empty paste. The text now
  goes to `wl-copy` on Wayland, or `xclip`/`xsel` on X11, and the notice names the tool. If the tool
  fails, the notice says why and points to `s`. With no desktop session, as over SSH, OSC 52 is still
  sent, and the notice says that its delivery cannot be confirmed.
- **A selection (si#516).** A mouse drag over the output pane selects text, and `ctrl+c` copies it
  through the same route. Long lines still wrap.
- **`--no-tui` is on the help screen (si#517).** The flag and `SIMPLON_NO_TUI=1` existed since si#223 but
  showed nowhere a person types, so the console mode was asked for as a new feature.

### Also in this release

- **#514** pins `deploy/image/image.pin` to the published v0.34.0 kernel image.
- **#523** is these notes.

## 0.34.0

**What a product has to do:** 0.34.0 closes the two windows 0.33.0 opened, so a product on 0.33.0 that
ran without a warning moves its pins and nothing else. A product on an older pin has no window left: every
old import and every read of another kind's field fails on the bump, at once. Move both simplon pins
together, the one in `requirements.txt` and the one in `deploy/image/image.pin`.

1. **An old import path is a plain miss now (si#485).** The tombstones in `simplon.kernel.moved.GONE`
   are gone, so an import of a path 0.33.0 removed is an ordinary `ModuleNotFoundError` (`from simplon import run`: an `ImportError`) that no longer names the
   new home. The map is still on this
   page: the table under "Old import paths are tombstones" in the 0.33.0 section below. Measured over the
   default branches on 2026-10-18:
   - **biz-cockpit** and **firn** are on 0.33.0 and import no old path. Nothing to do.
   - **netctl** (pinned at 0.21.0) still imports old paths on 126 lines, **asbundle** (0.3.0) on 17,
     **secure-windows-images** (0.12.0) on 7, **cleon** (0.5.0) on 6, **agile-cockpit** on 5. Their pins
     predate 0.31.0, so those paths are real modules for them today, and their 0.33.0 migration issues
     (netctl#1927, asbundle#74, secure-windows-images#63, cleon#79, agile-cockpit#155) now apply to
     0.34.0 as they stand, without the tombstones' messages to steer by.
2. **A command answers only its own kind's fields (si#485).** The `CompatWarning` read 0.33.0 kept
   (`AggregateCommand.impl` reading as empty, and the like) is removed, and `CompatWarning` with it.
   Reading another kind's field, `impl` or `with_` on an `AggregateCommand`, `depends_on` on a
   `TaskCommand`, is an `AttributeError` like any unknown name. Ask `isinstance(command, TaskCommand)` / `isinstance(command, AggregateCommand)`
   first. netctl's `test_manifest_parity.py`, `test_bringup.py` and `test_manifest_flag_agreement.py`
   read fields this way, so they need that change together with the bump.
3. **PyGithub is a hard dependency (si#486).** The kernel now talks to GitHub Releases itself, so a
   product that installs simplon installs PyGithub too. A product that pins its whole environment adds
   it, or lets the resolver.
4. **A release aggregate makes its own bundle (si#489).** No member of a release aggregate may produce
   the artifact named as its `release:`; that used to load and break the model export. Measured first:
   only `simplon.yaml` has a release aggregate, and no member of it produces its bundle. Nothing to do.

### A GitHub Release, and a release from a button (si#486, si#488, si#489, si#490, si#491)

- **Three new coordinates (si#486), offered, not placed:** `release:github-unpublished` (is there a
  release of this version, found, absent or unanswered), `release:github-draft` (a draft release with the
  release-notes entry) and `release:github-publish`, which produces the new kind `github-release`. That
  kind refines `release`, so an aggregate may name one as its bundle. They run over PyGithub with no
  silent retry. The token goes to github.com, or to the API `GITHUB_API_URL` names.
- **`params: { env: NAME }` (si#488).** A workflow step's parameter may name a variable; it renders as
  `"$NAME"`, the shell expands it and it stays one argument. So a dispatch input reaches a command
  without `${{ inputs.* }}` ever entering a `run:` line. A name nothing sets is refused at render.
- **Rule 8, amended (si#489).** With `release:github-publish` in the plan, the published release is the
  public statement, not the tag: every publish member and the tag come before it, and the tag may come
  before the image. Without it the rule is unchanged.
- **`workflows: <key>: release: <group> <name>` (si#490).** It derives the whole dispatch release from
  the aggregate: `workflow_dispatch` with `version` and `dry_run` (default true), the permissions, a
  per-version concurrency group, and one `release` job with the aggregate's plan as steps, the cut,
  firn's stamp check, and every `publishes: true` leaf skipped on a dry run. Two new task fields feed it:
  `publishes:` and `token: github`, which alone gets the run's `GITHUB_TOKEN`. The [manifest
  page](../../how/manifest/) has the key. Since si#862 the key is retired: the ReleaseCommand derives
  release.yml by itself, and `workflows: release:` only adds jobs beside it.
- **simplon releases itself that way (si#491).** `.github/workflows/release.yml` is generated now.
  0.34.0 is the first release cut from the button: the version's spelling, the suite, the type gate, the
  staleness gate and this guard run before the tag, so a red test leaves no tag behind. Typing `release
  all` in a checkout still works and pushes the tag, but nothing publishes it any more. The Allure archive
  left the release path (si#509); `ci.yml` keeps it.

### Also in this release

- **The TUI no longer dies on its own clock (si#499).** The 1 s tick could land after the screen was
  gone, or during teardown, and raised `NoMatches` on `#steps`. Both are guarded now.
- **#484** pinned the kernel image to v0.33.0, and **#496** corrected the 0.33.0 notes: firn was never
  given simplon's own 55 task classes to regenerate. **#513** is these notes.

## 0.33.0

**What a product has to do:** 0.33.0 removes import paths, so a product whose own Python imports simplon
has to move those imports in the same change that bumps the pin. Move both simplon pins to 0.33.0
together, the one in `requirements.txt` and the one in `deploy/image/image.pin`; since 0.31.0 the
container route stops when the two differ.

1. **Move every old import (si#470, si#473).** The module aliases 0.31.0 promised until 0.33.0 are gone,
   and `simplon.domain` is split into `simplon.model` and `simplon.manifest` with no alias window of its
   own. The loader is `simplon.manifest.load`. An old path still fails at import, now as a `GoneError` (a
   `ModuleNotFoundError`) that names the new home:

   ```
   simplon.log has moved to simplon.kernel.log; import it from there. The old path was removed in 0.33.0.
   ```

   The full table is in the next subsection. Measured over the default branches (#476 on 2026-10-16,
   #481 on 2026-10-17):
   - **netctl:** 124 old-path imports on 110 lines, and 13 `monkeypatch.setattr` strings naming an old
     path.
   - **biz-cockpit** 20 imports (on 16 lines), **asbundle** 16, **secure-windows-images** 7, **cleon** 6,
     **agile-cockpit** 5.
   - **firn:** 4 lines into `simplon.domain.*` (context 3, layout 1, outputs 1, environments 1).
   - No product generates task classes. simplon's own 55 are regenerated, because `tasks.firnt` now
     writes `from simplon.model.task import Task` and `from simplon.model.artifactschema import Port`.

   The six products other than firn pin a simplon from before 0.31.0 (netctl 0.21.0, biz-cockpit 0.22.0,
   asbundle 0.3.0, secure-windows-images 0.12.0, cleon 0.5.0, agile-cockpit 0.22.0). There the old paths
   are the real modules, so nothing breaks until the bump, and the bump breaks every line at once. Each
   has its own issue: netctl#1927, biz-cockpit#286, asbundle#74, secure-windows-images#63, cleon#79,
   agile-cockpit#155.
2. **netctl and asbundle: regenerate the generated CLI.** The task body module `simplon.tasks.tasks` is
   now `simplon.tasks.taskverbs`, and both committed CLIs import the old name (netctl
   `_generated_cli.py:751`, asbundle `generated_cli.py:287`). Today's generator writes the class modules
   instead: `<product> support tasks generate`. Not measured: regenerating runs through the product's
   CLI, which imports the stale module. If that import stops the regeneration, change the one line to
   `simplon.tasks.taskverbs` by hand first.
3. **Ask a command for its class (si#400, #474).** Each command of a loaded manifest is now a
   `TaskCommand`, `Deploy`, `AggregateCommand` or `ReleaseCommand`, and `CommandSpec` is gone. A field of
   the other kind still reads, as its empty value, with a `CompatWarning` until 0.34.0:

   ```
   CompatWarning: AggregateCommand.impl is not a field of AggregateCommand; it reads as empty until
   simplon 0.34.0 removes it - ask isinstance(command, TaskCommand) instead
   ```

   Switch to `isinstance(spec, TaskCommand)` / `isinstance(spec, AggregateCommand)` before 0.34.0.
   netctl's `test_manifest_parity.py`, `test_bringup.py` and `test_manifest_flag_agreement.py` read
   `impl`, `depends_on`, `help`, `stop_on_failure` and `hidden` this way; they keep working and warn.
   `CommandSpec`'s tuple protocol (unpacking, `_replace`, `_asdict`) is gone with no window. No consumer
   used it (measured).
4. **A product scaffolded from the firn profile (si#410, #472).** firn v0.2.0 renamed `firn check` to
   `firn validate` with no alias. A `test model` command that keeps `argv: [check]` and moves its firn
   pin to v0.2.0 fails with rc 2, `Unmatched argument at index 0: 'check'`; write `argv: [validate]`
   together with the pin. Of the eight reachable manifests only `simplon.yaml` pins the firn image, and
   it has moved.
5. **Re-render the launcher when you want what 0.33.0's launcher brings:** `simplon init --dir .
   --launchers-only` (si#407) rewrites only the two launchers. The new `.cmd` forwards `GH_TOKEN`
   (si#479), and `launcher: env: pass:` (si#467) needs it. A launcher you do not re-render keeps working
   as long as the manifest declares no `pass:` list.

### Old import paths are tombstones (si#470, #476; si#473, #481)

si#470 emptied si#399's alias tables on their deadline. si#473 split `simplon.domain`: `simplon.model`
is the vocabulary (`task`, `command`, `artifactschema`, `carrierspec`) and imports nothing outside
itself, a test holds that; `simplon.manifest` is everything else, with the loader as
`simplon.manifest.load`. The layers are now kernel, model, manifest, adapters, tasks, ui, cli.
`model.task` and `model.artifactschema` are library modules, because every generated task class
imports them, a product's too.

Every removed path is in `simplon.kernel.moved.GONE`, and an si#399 path that went into `domain` points
past it, to its final home. `simplon.domain`, `simplon.orchestrator` and `simplon.orchestrator.model`
fail as whole packages, naming where each module went; `from simplon import run` names the new home
too. The tombstones go in 0.34.0 (`GONE_DUE_AFTER`). This table is generated from `GONE`:

| Old path | New path |
|---|---|
| `simplon.artifactschema` | `simplon.model.artifactschema` |
| `simplon.artifactsection` | `simplon.manifest.artifactsection` |
| `simplon.awake` | `simplon.kernel.awake` |
| `simplon.backend` | `simplon.adapters.backend` |
| `simplon.bootstrap` | `simplon.cli.bootstrap` |
| `simplon.carrierspec` | `simplon.model.carrierspec` |
| `simplon.catalogue` | `simplon.manifest.catalogue` |
| `simplon.checksum` | `simplon.adapters.checksum` |
| `simplon.clablifecycle` | `simplon.adapters.clablifecycle` |
| `simplon.clabrender` | `simplon.adapters.clabrender` |
| `simplon.clitaxonomy` | `simplon.manifest.clitaxonomy` |
| `simplon.completiongen` | `simplon.tasks.completiongen` |
| `simplon.compose` | `simplon.adapters.compose` |
| `simplon.context` | `simplon.manifest.context` |
| `simplon.credentials` | `simplon.adapters.credentials` |
| `simplon.degraded` | `simplon.kernel.degraded` |
| `simplon.deployment` | `simplon.manifest.deployment` |
| `simplon.devcontainer` | `simplon.adapters.devcontainer` |
| `simplon.disk` | `simplon.adapters.disk` |
| `simplon.diskguard` | `simplon.adapters.diskguard` |
| `simplon.docker` | `simplon.adapters.docker` |
| `simplon.domain.artifactschema` | `simplon.model.artifactschema` |
| `simplon.domain.artifactsection` | `simplon.manifest.artifactsection` |
| `simplon.domain.carrierspec` | `simplon.model.carrierspec` |
| `simplon.domain.catalogue` | `simplon.manifest.catalogue` |
| `simplon.domain.clitaxonomy` | `simplon.manifest.clitaxonomy` |
| `simplon.domain.command` | `simplon.model.command` |
| `simplon.domain.context` | `simplon.manifest.context` |
| `simplon.domain.deployment` | `simplon.manifest.deployment` |
| `simplon.domain.environments` | `simplon.manifest.environments` |
| `simplon.domain.layout` | `simplon.manifest.layout` |
| `simplon.domain.manifest` | `simplon.manifest.load` |
| `simplon.domain.manifestmodel` | `simplon.manifest.manifestmodel` |
| `simplon.domain.outputs` | `simplon.manifest.outputs` |
| `simplon.domain.ports` | `simplon.manifest.ports` |
| `simplon.domain.results` | `simplon.manifest.results` |
| `simplon.domain.runners` | `simplon.manifest.runners` |
| `simplon.domain.signatures` | `simplon.manifest.signatures` |
| `simplon.domain.task` | `simplon.model.task` |
| `simplon.domain.treeform` | `simplon.manifest.treeform` |
| `simplon.domain.yamlkeys` | `simplon.manifest.yamlkeys` |
| `simplon.environments` | `simplon.manifest.environments` |
| `simplon.fetch` | `simplon.adapters.fetch` |
| `simplon.filelock` | `simplon.kernel.filelock` |
| `simplon.githubpackages` | `simplon.adapters.githubpackages` |
| `simplon.healthgate` | `simplon.adapters.healthgate` |
| `simplon.host` | `simplon.adapters.host` |
| `simplon.hostpath` | `simplon.adapters.hostpath` |
| `simplon.imagenames` | `simplon.adapters.imagenames` |
| `simplon.interact` | `simplon.adapters.interact` |
| `simplon.labegress` | `simplon.adapters.labegress` |
| `simplon.labhost` | `simplon.adapters.labhost` |
| `simplon.labinstance` | `simplon.adapters.labinstance` |
| `simplon.labnet` | `simplon.adapters.labnet` |
| `simplon.layout` | `simplon.manifest.layout` |
| `simplon.linux` | `simplon.adapters.linux` |
| `simplon.log` | `simplon.kernel.log` |
| `simplon.manifestmodel` | `simplon.manifest.manifestmodel` |
| `simplon.nexusproxy` | `simplon.adapters.nexusproxy` |
| `simplon.oras` | `simplon.adapters.oras` |
| `simplon.orchestrator.manifest` | `simplon.manifest.load` |
| `simplon.orchestrator.model.treeform` | `simplon.manifest.treeform` |
| `simplon.orchestrator.plan` | `simplon.kernel.plan` |
| `simplon.orchestrator.product` | `simplon.kernel.product` |
| `simplon.orchestrator.steps` | `simplon.kernel.steps` |
| `simplon.orchestrator.tui` | `simplon.ui.tui` |
| `simplon.outputs` | `simplon.manifest.outputs` |
| `simplon.portainer` | `simplon.adapters.portainer` |
| `simplon.ports` | `simplon.adapters.ports` |
| `simplon.provenance` | `simplon.kernel.provenance` |
| `simplon.pyvenv` | `simplon.adapters.pyvenv` |
| `simplon.run` | `simplon.kernel.run` |
| `simplon.runhost` | `simplon.kernel.runhost` |
| `simplon.runners` | `simplon.manifest.runners` |
| `simplon.signatures` | `simplon.manifest.signatures` |
| `simplon.steplog` | `simplon.kernel.steplog` |
| `simplon.surface` | `simplon.cli.surface` |
| `simplon.taskgen` | `simplon.tasks.taskgen` |
| `simplon.tasks.tasks` | `simplon.tasks.taskverbs` |
| `simplon.tools` | `simplon.adapters.tools` |
| `simplon.topology` | `simplon.adapters.topology` |
| `simplon.tracker` | `simplon.adapters.tracker` |
| `simplon.verdict` | `simplon.kernel.verdict` |
| `simplon.waits` | `simplon.kernel.waits` |
| `simplon.workflowgen` | `simplon.tasks.workflowgen` |
| `simplon.yamlkeys` | `simplon.manifest.yamlkeys` |

### A catalogue task is a generated class, and a command an object (si#400, #460, #461, #464, #465, #466, #468, #469, #474)

Part 4 of si#400, in four steps after four spec revisions (#460, #461, #464, #465). In the firn model a
task is an instance; what firn generates from each instance is a Python class.

- **Every catalogue task is a `CatalogueTask` instance (#466).** Until now only the 18 with ports were;
  the 36 without joined them. A command on a catalogue task references the catalogue's instance instead
  of re-declaring it, so simplon's own exported model lost 25 such blocks (31 → 6).
- **One generated class per catalogue task (#468)**, in `src/simplon/tasks/<task>.py`: `class
  BuildImage(Task)` with its `KEY`, its ports as `ClassVar[Port]`, and its body in protected regions. A
  new catalogue task, **`build:model`**, runs `firn gen --format=json` and rules on firn's own report:
  W300, W301, a file firn deleted or kept, and output that is not firn's JSON are each rc 1. simplon's
  `build model` uses it, and `test generated` now also reports a class file git neither tracks nor
  ignores.
- **Every body runs through a class (#469).** A catalogue coordinate runs its generated class; a product
  task runs a class the kernel builds from its own `impl:`. `impl:` left the kernel's `catalogue.yaml`.
  A generated CLI calls `<Class>().run(...)`. The 8 real-manifest CLI goldens changed only in `impl`
  lines. `--help` imports only the classes of the coordinates a manifest places (0.319 s before, 0.314 s
  after, median of 7).
- **Commands are objects (#474):** `TaskCommand`, `Deploy(TaskCommand)`, `AggregateCommand` and
  `ReleaseCommand(AggregateCommand)`, frozen dataclasses that mirror `simplon.pipeline`. Step 3 above is
  what a product does about it. A `ReleaseCommand` answers `produces` as `{release: (<bundle>,)}` during
  the window, so a declared bundle does not read as nothing.

### A file artifact, fetched and checked (si#343, #457)

`kind: file` in `artifacts:` has `path`, `url`, `sha256` and an optional `version_from: {file, key}`.
`build:fetch` downloads `url`, checks the sha256, and only then renames the file into `path`. A file
already there with its checksum is rc 0 and "nothing to fetch"; another checksum is rc 1 and nothing is
stored. `build:image` may name a `file` entry in `contexts:`, and it goes in as `--build-context
<name>=<dir>`. The binding is derived from `contexts:`, so a plan that builds the image before the fetch
is refused at load.

Measured in a scratch product with firn's case: Gradle 9.7.1 (151 MB) fetched in 22.3 s, again in 0.1 s
as "already there with the declared sha256; nothing to fetch", and an image build with the file moved
away refused before docker started. None of the eight manifests declares `kind: file` yet; firn#771 is
the one it was built for.

### `simplon init --launchers-only` (si#407, #459)

`simplon init [<product>] --dir . --launchers-only` writes only `<product>.sh` and `<product>.cmd`,
without `--force`. The manifest, `cli.py`, `requirements.txt` and `.gitignore` are not touched. It reads
the orchestrator directory off the existing `.sh`, and it refuses with rc 2 and writes nothing when there
is no launcher, no such line, or an `--orch-dir` that contradicts it. Each file is reported `unchanged`,
`replaced` or `written`. This replaces the scaffold-and-copy step in the 0.31.0 notes. A hand edit to a
launcher is lost.

### `launcher: env: pass:` forwards named variables into the kernel's container (si#467, #478)

```yaml
launcher:
  env:
    pass: [NAME, ...]
```

On the container route the launcher forwards each name with `-e NAME`, never a value, and only when the
host exports it; `toolchain:run` passes the same names on either route. Seven new load refusals, all
diagnosis: the shape, an unknown key, a name that is not an env-var name, and a name the launcher sets
itself (`HOME`, `PYTHONPATH`, `PYTHONUSERBASE`, the `DELIVERY_*` names it sets, `LAUNCH_*`). On the
container route a launcher rendered for a different list is refused, naming the names and `simplon init
--dir . --launchers-only`. A launcher from before 0.33.0 reads as the empty list, so a product that
declares nothing keeps running. None of the eight reachable manifests writes `launcher:` yet.

Measured on a real container-route run against the v0.32.0 image: the declared variable reached the
kernel and the toolchain, an undeclared one did not, and the secret's value appeared 0 times in argv or
output.

### A deploy consumes its source (si#435, #453)

`deploy:up` has an input port `source`, bound from `deploy: source: { artifacts: X }`. A `deploy: source:`
that names an undeclared entry is now refused at load instead of when `deploy up` runs, and an aggregate
that runs `deploy up` before the build of its image is refused. Over the eight manifests every load
verdict is unchanged; biz-cockpit `deploy rollout` → `backend` and firn `deploy devcontainer-only` →
`firn` are newly bound.

### Evidence names what it tested (si#439, #452, #454)

The gap the 0.32.0 notes left open is closed. `test:image` writes each run's daemon `id` beside its
`reference`. A green record whose runs do not name both is refused, not read for its verdict alone.
`release:image` compares every ref it pushes with the ids the evidence ran, and keeps two answers apart:
never tested (the evidence ran another tag) and rebuilt after it was tested (same tag, new bytes). It
refuses before login and push.

Every record written before 0.33.0 has no `id`, so a release refuses once until `test image` runs again.
A release job that builds, tests and releases in one job is not affected. #454 corrected two pages that
still described the evidence as unread.

### Smaller (si#471, #475; si#477, #480; si#479, #482; si#325, #458; si#410, #472; #446)

- A generated workflow step renders a parameter as positional exactly when the CLI reads it so
  (si#471). `release tag` with `params: { tag: v1.4.0 }` rendered `release tag --tag v1.4.0`, a usage
  error; the sweep found `docs:reference` and `docs:acceptance` `output` wrong the same way. No product's
  generated workflow changes; firn's `argument: true` workaround on `release tag` no longer does
  anything.
- `release notes --tag vX.Y.Z` takes its range from the newest tag before `vX.Y.Z` to that tag, or to
  `HEAD` when it is not cut yet (si#477). Before, an already-cut tag got the merges after the newest tag,
  measured as the wrong release's notes under the right heading.
- The `.cmd` launcher forwards `GH_TOKEN`, as the `.sh` does since si#225, and skips the same names
  (si#479). One list in `launcherenv.FORWARDED` now renders both. Measured on the rendered text only:
  there is no `cmd.exe` on the machine.
- `build:nuget-*` no longer sets `DOTNET_CLI_HOME`; `dotnet` gets `HOME=/work/build/home` like
  `toolchain:run` (si#325). A stale `build/dotnet-home/` can be deleted.
- simplon's own `test model` and `build model` pin `firn:v0.2.0` and run `validate` (si#410). The firn
  profile's key is `validate` too; a scaffold with either key was byte-identical, so no product's surface
  changes.
- `deploy/image/image.pin` points at the published v0.32.0 image (#446).

## 0.32.0

**What a product has to do:** move both simplon pins to 0.32.0 together, the one in `requirements.txt`
and the one in `deploy/image/image.pin`. Since 0.31.0 the container route stops when the two differ. A
product whose release binds evidence has to run that test before the release, in the same checkout.

1. **The evidence is read now (si#434).** A release whose `evidence` port is bound publishes only when
   every bound record holds a green verdict. Run the test that writes the record first, in the same
   checkout; release.yml-style jobs that run `build image`, `test image`, then the release already do.
   A missing record, a red one and one that is no verdict record are refused, each in its own words:

   ```
   nothing was published: the evidence this release is bound to does not say the test passed
     'kernel-checked' (build/test/kernel-image.json) has not been written - the test that produces it has not run here
   ```

   Of the eight manifests, only simplon binds evidence today. firn and agile-cockpit do once they answer
   rule 6 as the 0.31.0 notes describe.
2. **Imports, before 0.33.0:** the old module paths from 0.31.0 still work and warn. They are removed in
   0.33.0.

### A release reads its evidence before it publishes (si#434, #438)

Both CLI mechanisms wrap a command body, and the wrapper now reads every test result the command binds to
an input port that takes a `test-result`. It calls the body only when every record is green. One reader
covers all five release tasks (`release:image`, `artifact`, `conan`, `nuget`, `maven`). A record is the JSON
that `test:image` writes, with an integer `verdict` (0 is green).

**Not done yet:** a green record from an earlier build still reads as green. The record names the
references it tested, and the release does not compare them with what it publishes (si#439).

### An aggregate passes the tag to its leaves (si#433, #437)

An aggregate can now declare `passes: [<parameter>]`. The parameter becomes an option of the aggregate,
and the aggregate hands it to every leaf it plans that takes it unpinned, in that leaf's own form:

```
./simplon.sh release all --tag v0.32.0
  -> release notes --tag=v0.32.0
  -> release push-image --tag=v0.32.0
  -> release tag -- v0.32.0
```

simplon's own `release all` declares `passes: [tag]`, so it is a release you can run. `--tag` is required
there, so a missing tag is refused before anything runs.

Four refusals are new, and no manifest declares `passes:` yet:
- At load, `passes:` on a leaf.
- When the CLI is assembled, a name no planned leaf takes unpinned.
- In a generated CLI module, any `passes:`, because its dispatcher takes a name only.
- A product's own step factory without an `args` keyword, refused before anything runs.

### The kernel image carries buildx (si#441, #442)

firn found it (firn#957). On the container route, `build toolchain` and `build image` failed with "the
--mount option requires BuildKit", because the image held the docker client and no buildx plugin. A host
with docker and no python3 could not run firn's first Quickstart command. The image now carries buildx
0.37.2 in the system-wide plugin directory. Measured: a `RUN --mount` build through the image works, also
as a non-root `--user`.

The runtime bootstrap (`DELIVERY_DOCKER_BOOTSTRAP`) still fetches only the docker client (left open on
si#441).

### A release's ghcr.io login ends with the publish (si#443, #444)

Also from firn. `release:image`, `release:artifact` and `release:conan` logged in with the job's token
into the runner's own docker config and never out. The token expires with the job, and GHCR answers a
pull that carries a rejected credential with `error from registry: denied`. So one release broke every
later public pull on that runner (measured with a stale entry in a throwaway config).

The login now goes into a temporary docker config that lives exactly as long as the publish. Your own
config, and any login you made yourself, are left alone. Where you logged in to a registry that is not
GitHub's, `release:conan` still uses your login.

### Smaller (si#419, #431; si#420, #432; si#436, #440; #430)

- A `parallel: true` aggregate that runs a consumer beside the producer of what it consumes is refused at
  load (si#419). No manifest uses `parallel:`.
- Five follow-ups to 0.31.0's ports (si#420):
  - two ports that hand one parameter two artifacts are refused;
  - `with: { name: " x " }` is stripped;
  - two pages are corrected;
  - a census entry names its cause;
  - ports are looked up by task name.
- `release:maven` was measured against GitHub Packages (si#436). GitHub builds `maven-metadata.xml` itself,
  so a second release of a module does not replace its version list. No change was needed.
- The kernel image pin moved to v0.31.0 (#430).

## 0.31.0

**What a product has to do:** a product that releases an image now has to show that a test ran on that
image, or its manifest is refused when it loads. Every product also has to re-render its launcher. The
command line does not change.

1. **Migrate first, if you have not.** The 0.30.0 steps still apply to a manifest in the `groups:` form.
   Measured on 2026-10-14 against the eight manifests on the default branches: six were still in that
   form. After `simplon manifest migrate` (and cleon's `kind: directory` from the 0.30.0 notes), asbundle,
   biz-cockpit, cleon, netctl and swi load unchanged under 0.31.0.
2. **firn and agile-cockpit: answer the release rule.** Both release an image that no test reads, and
   0.31.0 refuses that at load:

   ```
   command 'release push-image' releases 'firn', and no test produces a result about it - add a command
   under `ci: test:` that consumes 'firn' and produces a `test-result`, and bind that result to this
   command's `evidence` port
   ```

   The smallest answer adds one test command and one artifact, and binds them. For firn (agile-cockpit is
   the same, with `release image` and the image `app`):

   ```yaml
   artifacts:
     firn-checked: { kind: test-result, path: build/test/firn-checked.json }
   ci:
     test:
       commands:
         release-evidence:
           task: test:image
           consumes: { image: firn }
           produces: { test-result: firn-checked }
     release:
       commands:
         push-image:
           task: release:image
           consumes: { image: firn, evidence: [firn-checked] }
   ```

   Both manifests, migrated and answered this way, load under 0.31.0 (measured).
3. **Re-render the launcher.** Scaffold into an empty directory and copy only the two launchers over
   yours:

   ```
   simplon init <product> --dir /tmp/fresh --orch-dir <your orchestrator dir>
   cp /tmp/fresh/<product>.sh /tmp/fresh/<product>.cmd .
   ```

   Do not run `simplon init --force` in the checkout itself, as the 0.28.0 notes said: it also rewrites the
   manifest, `requirements.txt` and `cli.py` back to the empty scaffold (measured on 2026-10-14). The new
   launcher brings two things:
   - The container route now stops when `requirements.txt` pins a different simplon from the one in
     `deploy/image/image.pin` (si#366). **Move both pins to 0.31.0 together.** An editable install passes.
   - The containers the launcher starts are labelled `simplon.run=<product>` (si#412).
4. **Imports, before 0.33.0:** 65 modules moved (si#399). The old paths still work and warn; they are
   removed in 0.33.0. The table is under *What you may import* (with-what/surface).

### Artifacts are produced and consumed, and a release needs a test result (si#344, #417, #418, #421, #422)

A command can say which artifact it makes and which it reads: `produces: { <port>: <artifact> }` and
`consumes: { <port>: <artifact> }`. Each catalogue task declares its ports, and a product task can declare
them with `input:` / `output:`. `simplon manifest migrate` rewrites `with: { name: X }` into the matching
binding. That rewrite is optional: `with: { name: X }` on its own is read as the same binding, which is why
the rules below hold for a manifest that was never migrated.

The kernel checks the chain at load:

- An artifact has one producer per plan.
- A command that consumes an artifact needs a command that produces it, or the artifact needs a
  `registry:` it is fetched from.
- An artifact bound to a port is of a kind the port accepts.
- The port exists on the task.
- An aggregate lists a producer before the command that consumes its artifact.
- **Rule 6:** a command that releases an artifact binds a `test-result` about it to its `evidence` port.
  This is the one that binds firn and agile-cockpit (step 2 above). simplon's own manifest answers it too.
- A port that is bound is not also pinned with `with:`.
- An aggregate under `ci: release:` names its one bundle (`produces: { release: <artifact> }`), stops on
  the first failure, and lists the tag after every publish.

Packaging is split from publishing. `build:nuget-pack` and `build:maven-pack` write the package;
`release:nuget` and `release:maven` keep their names and now push only what the pack wrote. None of the
eight manifests used either. `release:notes` writes a release's notes from the merges since the previous
tag. `support workflows` hands an artifact from the job that makes it to the job that reads it, and
refuses a crossing it would write wrongly. No product's generated workflow changes at this bump
(measured).

**Not done yet:** a release aggregate does not pass a tag to its leaves yet, so simplon's own
`release all` stops at the notes. Evidence is bound but not read, so a red test result is not yet told
from a green one.

### Modules moved into layers (si#399, #413; si#390, si#391, si#392, si#393, si#394, #395, #397, #401, #402, #408)

The 65 top-level modules now live in `simplon.kernel`, `simplon.domain`, `simplon.adapters`,
`simplon.tasks`, `simplon.ui` and `simplon.cli`. Every module keeps its name: `simplon.X` becomes
`simplon.<layer>.X`, and `simplon.orchestrator.*` is dissolved (`orchestrator.steps` →
`kernel.steps`, `orchestrator.manifest` → `domain.manifest`, `orchestrator.tui` → `ui.tui`). An old import
returns the very same module, so a `patch("simplon.orchestrator.steps.run_stream")` still patches the code
that runs. It warns once:

```
FutureWarning: simplon.orchestrator.steps has moved to simplon.kernel.steps; import it from there. The
old path still works and is removed in 0.33.0.
```

Measured on 2026-10-14: 194 import lines across seven repositories use an old path. Each product gets
its own issue with its own list after this release.

The layers are held by a test: no module imports from a layer above its own, and the exceptions counted
when the work began (16) are down to zero. Behind that, three things a product may notice:

- `deployment.resolve` takes the registry as a parameter (si#393). No product calls it (searched).
- A run started outside `cli.main` now warns that no UI was registered, instead of silently running
  headless (si#391).
- `test walk` with no walk UI registered refuses, at run time (si#394).

simplon's components are a firn model now (si#390). Building it found firn#968: firn v0.1.0 deleted a
test file with rc 0.

### A container the kernel starts is named, labelled and stopped (si#409, #411; si#412, #415; si#416)

The containers the kernel starts carry `--init`, a name of its own and the label
`simplon.run=<product>`. On SIGINT, SIGTERM or an exception it is removed with `docker rm -f`. Before,
measured: an interrupted `gradle check` container ran on to its own end. SIGKILL cannot be caught; the
label is what finds that orphan: `docker ps -aq --filter label=simplon.run=<product>`.

Two sites keep the run going on purpose. `pulumi up` is never killed, because a killed `pulumi up` leaves
pending operations in the state file the product commits. Measured with pulumi 3.262: a single SIGINT or
SIGTERM is a clean cancel, and a second signal is a hard stop. A Ctrl-C at a terminal reaches it once and
cancels it cleanly; a SIGTERM to the kernel alone does not reach it, and the run finishes (si#416).

The launcher's container route installs in the background now. Measured on the 0.30.0 launcher: a
Ctrl-C during the install was lost, and the CLI then ran with rc 0. Now it ends with 130 or 143, and
nothing is left running (si#416).

### `manifest migrate` and the refusals around it (si#403, si#404, si#405, si#406, #423, #424, #425, #426)

- A manifest refused at import prints its message, without a traceback, rc 1 (si#405).
- `simplon manifest migrate --help` prints the help, rc 0; any other leading option is refused, rc 2.
  The help names all three rewrites (si#403).
- The migration leaves one blank line between the areas it writes. A comment at column 0 inside a group
  it moves is moved with it and reported as a line range to check, because such a comment does not say
  which key it belongs to (si#406).
- The scaffold and the launcher speak of `ci:` / `cd:` / `support:` and `artifacts:` (si#404).

### Smaller changes

- A misspelt area that carries `commands:` or `environments:`, such as `ic:`, is refused with the nearest
  area name; an empty manifest is refused (si#388, #389). None of the eight manifests is refused by it.
- `claude.requires: [<executable>, ...]` lists the executables a Claude plugin needs, and
  `support claude-plugins` reports each one missing from `PATH` (si#396, #398).
- The refusal census counts a module that borrows another module's manifest reader (si#331, #414).
- `deploy/image/image.pin` points at the published v0.30.0 image (#387).
- These notes (#429).

## 0.30.0

**What a product has to do:** run the migration once. This release refuses a manifest that declares
`images:`, writes `source:` in an artifact, names `deploy: source: { images: x }`, leaves an artifact
without a `kind:`, or writes a key twice in one mapping, so a product that upgrades without migrating
does not start.

1. **cleon only, first:** add `kind: directory` to `artifacts: updatesite`. No catalogue task reads that
   entry, so the migration cannot tell its kind and refuses it by name (rc 1, nothing written).
2. **Rewrite the manifest** with `simplon manifest migrate <product>.yaml`, by either route:
   - venv route: `<orch-dir>/.venv/bin/simplon manifest migrate <product>.yaml`
   - container route: `docker run --rm --user "$(id -u):$(id -g)" -v "$PWD:/src" -w /src
     ghcr.io/marcozwyssig/simplon:v0.30.0 simplon manifest migrate <product>.yaml`

   A product still on the `groups:` form arrives in the current form in this one run; it does not need
   0.28.0's migration first. Read the diff before committing it. A second run answers `already in the
   current form (ci / cd / support, every artifact with its kind) - nothing to migrate`.
3. **Product code that reads the section raw follows it:** `manifest_data()["images"][k]` becomes
   `manifest_data()["artifacts"][k]["local"]`. Code that picks the images out of `artifacts:` asks
   `simplon.artifactsection.is_a(body["kind"], "image")`, not `kind == "image"`, which would miss a kind
   that refines `image`.

The command line does not change.

### `images:` folds into `artifacts:`, every artifact has a kind (si#344, #385)

An image is an `artifacts:` entry of `kind: image`; a bare `web: netctl:local` becomes
`web: { kind: image, local: "netctl:local" }`. Every entry names a `kind:` the catalogue declares (see
the kinds page under *with what*). `source:` is `path:` (`release:artifact`, `release:conan`,
`build:conan-cache`), and `deploy: source: { images: x }` is `{ artifacts: x }`.

The migration gives a kindless entry the kind of the coordinate that reads it. An entry no coordinate
reads is refused by name, because a guessed kind reads exactly like a declared one. A key written twice
in one mapping is refused at load, since YAML silently keeps only the second copy; the migration drops a
second copy that is identical and refuses copies that differ.

An entry may carry only its kind's keys; any other key is refused by name with the nearest one it may
carry. A number or an unquoted date is a value (`tag: 25`); a bool or an empty value where text belongs
is refused. What a command needs, such as `release:nuget`'s registry, image and project, it says when it
runs, not at load.

firn generates the per-kind schemas into `src/simplon/artifactschema.py` from simplon's model, and every
reader of the section (image, artifact, conan, nuget, maven) goes through `simplon.artifactsection`. The
model export carries each artifact's declared kind and path. `build model` refuses a generated file that
is missing or holds nothing but its header (firn#966).

### Smaller changes

- `deploy/image/image.pin` points at the published v0.29.0 image (#384).
- These notes (#386).

## 0.29.0

**What a product has to do:** nothing. Everything in this release is additive: a manifest that loaded
under 0.28.0 loads unchanged, and assembles the same command line.

### firn is a toolchain (si#371, #375)

`./<product>.sh support toolchain firn <version>` writes two commands into the manifest, both running in
`ghcr.io/marcozwyssig/firn:v<version>` with no network and the caller's uid: `test model` runs
`firn check`, and `build model` runs `firn gen`. Like every profile, the expanded form is placed in the
manifest and the product owns it, so a kernel release cannot change a product's build (si#95).

`toolchain:run` takes a new key, `cwd:`. The container starts in that directory below the mount, and the
whole tree stays mounted. An absolute path or one that climbs out with `..` is refused by name, the same
gate `build_root:` uses. Without `cwd:` the command line is byte for byte what it was. If a product's
firn project is not at its root, it adds `cwd: <dir>` to both commands.

`test model` is allowed to be a bare rc in `test` (the exception to si#111): `firn check` reads the
model as it stands, so its rc is a verdict about the tree, not about last week's output.

### The manifest as a firn model (si#346, #377)

`support manifest model <file>` exports a validated manifest as a firn M1 model. It writes only after
the manifest has loaded: a refused or unreadable manifest, or a failed write, gives rc 1 and no file,
and the write is atomic. All eight reachable manifests export and pass `firn check`. simplon models
itself this way, and `test generated` holds the model against its manifest.

### The artifact kinds are generated (si#344, #381)

The catalogue now carries the artifact-kind vocabulary as `kinds:`, generated from simplon's firn
model, with a reference page under *with what*. Products read it; nothing in it asks anything of them
yet. The rules that will use it (a required `kind:`, and `images:` folded into `artifacts:`) are the
next part of si#344, and every product will run `simplon manifest migrate` a second time then.

simplon's own website moved from `docs/site` to `src/site`. The kernel's default for a product's
`website: source:` is still `docs/site`.

### Smaller changes

- The wheel installs `simplon` and nothing beside it (si#378, #379). 0.28.0's wheel also put a
  top-level `firn/` directory into site-packages.
- simplon's own manifest drops `cd: default: dev`, which named no environment (#380).
- The 0.28.0 notes named `deploy/orchestrator/.venv` for the migration; that is only the default
  location, and the route now reads `<orch-dir>/.venv` (#376).
- `deploy/image/image.pin` points at the published v0.28.0 image (#374).
- These notes (#382).

## 0.28.0

**What a product has to do:** two things, once, and the order matters. This release refuses a manifest
written with `groups:`, so a product that upgrades without doing them does not start.

1. **Rewrite the manifest** with `simplon manifest migrate <product>.yaml`. It ships with this kernel and
   loads no manifest, so it works on one the kernel refuses:
   - venv route: `<orch-dir>/.venv/bin/simplon manifest migrate <product>.yaml`, where `<orch-dir>` is
     the directory your `orchestrator:` block names - `deploy/orchestrator` by default, and for example
     `deploy/provision/orchestrator` in firn. The refusal a not-yet-migrated manifest gets fills it in.
   - container route: `docker run --rm --user "$(id -u):$(id -g)" -v "$PWD:/src" -w /src
     ghcr.io/marcozwyssig/simplon:v0.28.0 simplon manifest migrate <product>.yaml`

   Read the diff before committing it. Comments, flow style and key order survive. The command writes
   nothing unless the result parses to the same data and every original line is accounted for. A second
   run answers `already in the ci/cd form - nothing to migrate`.
2. **Re-render the launcher, and nothing else.** From 0.33.0 on, run `simplon init --dir . --launchers-only`
   (si#407). Before that, scaffold into an empty directory and copy the two launchers over yours, as the
   0.31.0 notes describe. Do not run `simplon init --force` in the checkout. Up to si#506 it also rewrote
   the manifest, `cli.py` and `requirements.txt` to the empty scaffold and reported success. It now
   refuses any file that differs from the scaffold. The new launcher exports `LAUNCH_ORCH_DIR` and
   `LAUNCH_IMAGE_PIN`, so the refusal a not-yet-migrated manifest gets prints a command that can be
   copied as it stands, with the real paths instead of `<orch-dir>` and `<kernel image>`.

**Migrate, bump the pin and fix the import paths in one commit** (65 modules moved in 0.31.0, si#399, and
the old paths are gone in 0.33.0). A kernel from before this cut does not refuse a migrated manifest: measured on 0.22.0, the
migrated manifest loaded, and `./<product>.sh help` printed only the usage line and the Options panel, with
rc 0 and no command. Nothing in either step's output shows it.

The command line does not change: `./<product>.sh build image` is still `build image`.

### Commands stand under `ci:`, `cd:` and `support:` (si#344)

The manifest's `groups:` is replaced by three top-level areas: `ci:` (build, test, release), `cd:`
(deploy, monitor, and the environment matrix: `default:` and `environments:` move under it) and
`support:`. `ci` and `cd` are levels in the tree that the command line does not show, so every command
keeps its name. The documentation site's top-level `site:` is renamed `website:` and stays top-level.
Where the site is deployed is a separate key, `site:`, and that is what stands under `cd:`.
`website:` does not move under `cd:`.

`env_groups:` is deleted (si#43's rule with it). Everything under `cd:` takes an environment and nothing
under `ci:` does, so the structure says what the key used to.

The old form is refused by name: `groups:`, `env_groups:`, a top-level `default:` or `environments:`, and
a top-level `site:`. Each refusal names both migration routes above.

The migration refuses rather than guess: a target key that already exists (a `ci:` beside `groups:`),
flow style, indentation it cannot follow, or a comment it could not carry. It was measured on the eight
reachable manifests, frozen in the old form before any change. Migrated, each one assembles the same
command line as before; the only new command is `support manifest migrate`.

Fixed on the way: shell completion offered no environments to a migrated product, and the toolchain
scaffold only knew `groups:`.

Known and left, for the products that meet them:

- A misspelt area key such as `ic:` is an unknown top-level key, which is product data, so the commands
  under it vanish without a word. A misspelt `cd:` loses the environment matrix the same way.
- cleon declares `release:` and `support:` twice under `groups:`. The migration keeps both copies, as
  YAML does, so the second still wins; cleon should drop one.
- A file with CRLF line endings comes back with LF.

The next part of si#344 folds `images:` into `artifacts:`. Every product will run the same command a
second time then.

### The phase-placement rule now reads past `ci:` and `cd:` (si#34)

The rule that a phase name in a coordinate is the placement now looks at the first level the command
line shows, under the two hidden ones. It rules on the kernel's own placements as before: 17 before, 18
now, because `support:migrate` is new.

### The pin moved to the 0.27.0 image (#370)

The pull request the 0.27.0 release opened was merged, with its dispatched CI run green.

## 0.27.0

**What a product has to do:** nothing. A product whose workflow step carried `params:` and silently ran
without them now gets the flags it asked for, or a refusal naming a parameter its command does not have.

### The kernel image is published for linux/arm64 too (si#368)

Measured by firn on firn#198: the image index carried linux/amd64 only, so on Apple silicon the container
route did not start at all (`no matching manifest for linux/arm64`). `images: kernel:` now declares
`platforms: [linux/amd64, linux/arm64]`, and a release builds and pushes one manifest list for both. The
wheel stage runs `FROM --platform=$BUILDPLATFORM`, because a pure-Python wheel needs no emulation. Only
the runtime stage runs under QEMU, which the release job registers on its ephemeral runner through
`docker/setup-qemu-action` with the kernel's pinned `tonistiigi/binfmt:qemu-v10.2.3`. The pin step now
takes the digest of the index from `docker buildx imagetools inspect`. CI keeps building amd64 only, so
the runner needs no emulator on every push. Measured on an amd64 LXC host with an emulator registered:
both platforms built in 552 s from cold, and the arm64 image answered `aarch64` and its own simplon
version.

### A manifest workflow step's `params:` reaches the command (si#368)

Found while doing the above. `params: { platform: linux/amd64 }` on a `command:` step fell through as
a step key GitHub does not have, so the generated workflow ran the command **without** the parameter and
said nothing. The generator now reads `params:` and renders each one as `--name value`, checked against
what the command declares. A parameter the command lacks is refused by name, and a `params:` that is not
a mapping is a new diagnosis.


### The pin pull request the release opens now carries a CI result (si#365)

v0.26.2 ran release.yml's `image` job for real for the first time. It published the image and opened #364,
which moved the pin, but **no `self-build` ran on #364**, because a push or pull request made with a run's
`GITHUB_TOKEN` starts no workflow. The pin `test_own_image.py` exists to check reached its pull request
untested and looking green. `ci.yml` now also accepts `workflow_dispatch`, and the `image` job dispatches
it on the pin branch right after pushing it, with `actions: write`. A check belongs to the commit, so the
dispatched run shows on the pull request. If the dispatch fails, the job is red.

## 0.26.2

**What a product has to do:** nothing.

### Every release publishes the kernel image, and opens the pull request that pins it (#363)

Requested by Marco on 2026-10-10: a release publishes the pip package **and** the docker image. Until
then `ghcr.io/marcozwyssig/simplon` was published on demand, and firn#198 found it four releases stale.
Its `firn.yaml` needs `platforms:`, `contexts:` and `support:ci-arm64`, and a 0.22.0 kernel cannot
assemble any of them. The image was published by hand at v0.26.1 and pinned.

From now on, `release.yml` has an `image` job after `publish`. It builds the image for the tag, pushes
it with the run's own `GITHUB_TOKEN` and reads it back. Then `deploy/image/repin.sh` moves
`deploy/image/image.pin` on a branch, and the job opens a pull request. The tagged commit cannot pin its
own image, so the pin trails the tag by one merge, and it never names an image that does not exist.
`repin.sh` answers 3 instead of 0 when the pin already names the image, so a rerun opens no second pull
request.

Opening the pull request needs "Allow GitHub Actions to create and approve pull requests" in the
repository's Actions settings. Without it, the image is still published and the branch is still pushed,
and the job is red and names both the setting and the branch.

## 0.26.1

**What a product has to do:** nothing. Two messages now name the cure that applies where they are read.
Both were measured by firn on its first real release of `ghcr.io/marcozwyssig/firn`.

### An unwritable docker socket names the host runner's cure too (si#360)

ghr-7 was rebooted, and its runner user had lost the docker group. With `DELIVERY_DOCKER_BOOTSTRAP=1` the
job stopped with `NOT WRITABLE by uid 1000 (missing --group-add)`, which is a container runner's cure. The
message now names both shapes. On a host runner: `sudo <product>.sh support ci-privileges <user>`, then
restart the runner service, because a group is inherited at process start. On a container runner:
`--group-add` with the socket's gid.

### In a workflow, a refused GHCR push no longer says `gh auth refresh` (si#361)

firn's first push was refused with `denied: permission_denied: read_package`, because the package
already existed without Actions access for the repository. The advice said to run `gh auth refresh`,
which cannot change a workflow's `GITHUB_TOKEN`. When `GITHUB_ACTIONS=true` the advice now says what
applies there: the job needs `permissions: packages: write`, and an existing package has to grant the
repository access under Package settings -> Manage Actions access, with role Write. Off a workflow the
advice is unchanged.

## 0.26.0

**What a product has to do:** nothing. The new command is offered, not placed. A product that builds
linux/arm64 on its own runner places `ci-arm64: { task: "support:ci-arm64" }` under `support:` and
runs it once on that runner.

### `support ci-arm64`: check a runner for linux/arm64, and register the emulator if it is missing (si#358)

firn's release builds its image for linux/amd64 and linux/arm64 (si#347). On a runner without an arm64
emulator that build fails with `exec format error`, and the cure differs by what the runner is. Until now
the recipe for each case lived only in firn's `docs/07-docker.md` §7. The new coordinate
`support:ci-arm64` carries it:

- **VM or bare metal:** `apt-get install -y qemu-user-binfmt`.
- **LXC container:** the static `qemu-aarch64` copied out of the pinned `tonistiigi/binfmt` image, a
  boot script that registers it with the F flag in the container's own `binfmt_misc`, and a unit
  ordered before docker.
- **Any other `systemd-detect-virt` answer:** refused by name, and nothing is changed.

It checks first, against the same `simplon` builder a build uses, and drops a builder created before the
emulator so it is created again. "Already set up", "set up" and "still no linux/arm64" are three distinct
outcomes. `-n` shows the recipe and the commands and needs no root. When a build finds no arm64, its
warning now names this command first, and the one-boot `docker run … --install arm64` second.

Not measured on a real runner yet: the root run on this kernel's development host was not allowed, so
every branch is covered by tests that fake the host at `run`. The first real run is ghr-7.

## 0.25.1

**What a product has to do:** nothing. The repair only changes runs that pass `platform:`.

### `platform:` narrows the `contexts:` dependencies too (si#355, #356)

Measured by firn right after 0.25.0. Its everyday `./firn.sh build image --platform linux/amd64` still baked the
toolchain image that `contexts:` names for **every** declared platform. On a runner without binfmt that meant
building the arm64 toolchain under QEMU and failing, which is the cost `platform:` exists to avoid. Now
`platform:` narrows every target in the bake, the dependencies included. A run without it still bakes every
declared platform for every target, as a release needs. A host log line that used to say "not among the
declared platforms" for a platform that is declared but not the one built now says "not among the platforms
built here".

## 0.25.0

**What a product has to do:** nothing for multi-platform images - it is opt-in. Delete `task:` from any `artifacts:` entry that `release:maven` reads. The key is
now refused by name. Measured on si#337 over all eight reachable manifests: none declares it, so for every
known product the answer is "nothing".

### One image, several platforms, one manifest list read back per platform (si#347)

Requested by firn, which needs `ghcr.io/marcozwyssig/firn` for linux/amd64 **and** linux/arm64 from its
generated release workflow (firn#945); firn's own session built it. An `images:` entry may now declare
`platforms: [linux/amd64, linux/arm64]`. The image is then built through `docker buildx bake` on a builder named
`simplon`, which is created on first use and never made the current one, and `release:image` pushes **one
manifest list**. The read-back checks every declared platform in the pushed index, not only that the tag
exists. It also compares each platform's published digest with the one the build recorded, so a rebuild
between the smoke check and the push turns red instead of publishing an image nothing ran.

**`contexts:`** lets an image start `FROM` another declared image - firn's image is built on its never-published
toolchain image. The name the `FROM` line uses is derived from that entry's own registry, repository and tag,
so the two cannot drift, and with `platforms:` the dependency is built for the same platforms in the same bake.
**`platform:`** on `build:image` and `test:image` narrows a run to one declared platform, so everyday builds
stay native.

**An entry without `platforms:` builds and pushes with exactly the argv it did before**, and two literal tests
hold that, so no existing product changes. Emulation is warned about and never registered: a missing QEMU is
named with the one pinned `tonistiigi/binfmt` command, repeated if a build fails. Whether to refuse before the
build instead is open as si#353, together with the reason not to: a Dockerfile that cross-compiles with
`FROM --platform=$BUILDPLATFORM` needs no emulator at all.

### `release:maven` always publishes, and always reads back; `task:` is withdrawn (si#337, repairs si#334)

0.24.0 let an `artifacts:` entry name its gradle task. si#334 measured what that bought: `task:
publishToMavenLocal` reaches no registry, so the read-back found nothing and reported a green local publish as
a **failed release**, with a diagnosis about `maven-publish` that was not the cause. Three repairs were written
up (si#335, si#336, si#337) and decided by a choice list. The one taken says the key was too *wide* rather than
too weakly checked: this coordinate claims "the jars are in the registry, and I looked", and a task that does
not go there cannot be held to that claim at all.

So the task is fixed to `publish` and the read-back always runs. A declared `task:` is **refused, not
ignored**, because ignoring `task: ":core:publish"` would run a different publication without a word. The
refusal names the replacement: a publish that is not a release is the product's own command through
`toolchain:run`, which is where `release:conan`'s division of labour already put it.

### A read-back that checked nothing no longer reports success (si#341)

Handed an empty module list, `verify` found nothing to disagree with and answered `present` - which `publish`
would have printed as "read back 0 module(s)" and the pre-publish check as "already in the registry". No
manifest could reach it, because `_modules` refuses an empty `modules:` first. But that guarantee lived in a
different function from the one making the claim, so it has moved: `verify` itself now refuses to report on
nothing, and each of its two callers has a test that says so. Found by applying a consumer's own measured
defect - firn's guard that passed "because it had nothing to check" - to this code, not by the suite.

## 0.24.0

### Four languages build, three publish: a jar reaches a registry (si#329)

Requested by a consumer that had nowhere to send its jars, and the gap turned out to be wider than the
request. `tasks/profiles.py` builds **four** languages and this catalogue published **two**:

| language | build profile | publish coordinate |
| --- | --- | --- |
| cpp | `silkeh/clang:{version}` | `release:conan` |
| dotnet | `mcr.microsoft.com/dotnet/sdk:{version}` | `release:nuget` |
| java | `gradle:9.7.1-jdk{version}` — pinned since si#316 | **`release:maven`, new** |
| python | `python:{version}` | still none, deliberately — see below |

**It follows `release:nuget`'s shape and not `release:conan`'s, and that was argued rather than copied.**
conan's head refuses *"the kernel learning a language toolchain, which the design refuses everywhere else"* —
but its reason is specific and written beside it: GitHub Packages has **no Conan registry**, so a transport
over an OCI artifact was the only thing possible. GitHub does serve a Maven registry, so conan's reason does
not reach here and the weaker shape was not forced.

**What it adds beyond `release:nuget` is the read-back**, and the reason is a property of this tool rather
than a general principle: a `gradle publish` whose build configures no `maven-publish` publication has **no
work to do and does not fail for it**. A green publish that uploaded nothing is reachable here in a way it is
not for `dotnet nuget push`. So the coordinate asks the registry for each module's POM afterwards, which is
`release:image`'s rule — *a push nobody verifies is the same defect as a report nobody reads* — meeting a tool
that really can exit 0 having done nothing.

**And the verification has three outcomes, not two.** `404` is "the jar is not there"; `401` is "the token may
not look"; a dead socket is "the question never arrived". Reporting the last two as the first sends a reader
to their build file when the answer is a token scope. si#327 paid for that distinction three days earlier, in
a module whose return code meant four things at once.

**`GRADLE_USER_HOME`, not `HOME`, and that is a consumer's measurement.** si#319 gave a containerised run a
home the caller owns; si#325 measured what it does not reach — the JVM resolves `user.home` from the passwd
entry and ignores `$HOME`, so for root, which is what a CI job usually is, setting HOME moves nothing. A tool
with a variable of its own needs that variable. `maven.pkg.github.com` also joined
`githubpackages.GITHUB_PACKAGE_HOSTS`, the allowlist that decides where this kernel's token may be sent; the
lookalike test beside it stayed as it was, because membership and never a suffix is the whole point of that
set.

### The coordinate answers the snapshot question instead of passing it on (si#330)

si#330 is the ORIGINAL ticket for the paragraph above; si#329 was a duplicate of it, opened later the same
day on a consumer's request and measured independently to the same conclusion. The original asked for three
pieces of configuration, and the first cut delivered one of them. These are the other two.

**Snapshot versus release, decided here and not per manifest.** The ticket's wording is exact: *"whether a
publish hangs off a tag is a question this coordinate should answer explicitly rather than leave to each
manifest"*. Both consumers that wanted this feature had it open, so there was no product decision to inherit.

What follows from the bit is not symmetric, which is why it could not be left as a manifest flag:

* A **release** version is immutable in the registry. So one that is already published is refused **before a
  container starts**, because the alternative is what a second attempt actually does - fail part-way with
  some modules replaced and some not, which is worse than either clean outcome, or change nothing while
  reporting success.
* A **snapshot** is never probed at all. Republishing under one coordinate is its purpose, so an existence
  check there would refuse the normal case.
* An **unaskable** registry does not block either. `401` is "we may not look", which is neither "the version
  is free" nor "it is taken"; blocking on it would make a token scope look like a version collision. It
  proceeds and says it could not check.

**And the closing line differs by kind**, which is the same distinction one step further on. For a release the
read-back proves *this run* put the artefact there, because the pre-check established it was absent. For a
snapshot it proves only that the artefact is *there* - an earlier run may have left it. One sentence covering
both claims would silently be the weaker of the two.

**The gradle task is the product's to name.** `task:` in the `artifacts:` entry, defaulting to `publish` -
because `publish` is the obvious task and not always the right one: the root task does not reach one
subproject's, and a build may call its own something else. A subset of modules is still the product's
`maven-publish` block, which the ticket says too. `modules:` remains what the read-back checks, and that
asymmetry is now written down rather than left to be discovered.

**Declaring `task:` with no value is refused rather than read as the default**, which is this repository's
recurring defect at the smallest scale it appears in: leaving the key out means "the default is fine", and an
empty one means somebody meant to name a task and did not. The pattern check would have rejected the empty
string anyway - what the extra branch buys is the *sentence*, and a test pins the sentence, because a branch
no test can tell apart from its neighbour is a branch this repository does not keep.

### The census could not see a module that borrowed a neighbour's reader (found while building the above)

`tasks/maven.py` first **imported** `_declared` from `tasks/nuget.py` rather than carrying its own. Every
test passed, mypy was clean — and `test_every_module_that_reads_the_manifest_is_accounted_for` stayed
**green**, because the population is derived from which modules call the document accessor, and a module that
borrows another's reader calls it nowhere. Three new manifest refusals were invisible to the count whose only
purpose is that the sum cannot grow quietly.

Reading the section in the module puts them back, and it is also the house shape: `tasks/artifact`,
`tasks/asset`, `tasks/nuget` and `tasks/conan` each carry the same function with the same wording on purpose,
so *a product reading two refusals from two publishing tasks reads the same sentence twice*. The credential
helper is still imported rather than copied, and the asymmetry is deliberate — two copies of a function that
writes a 0600 file and removes it in a `finally` is how one of them loses the `finally`.

**Two independent gates caught it once the reader moved in**, which is worth recording: the census's own
accounting check and `test_manifest_top_level.py`'s `MODULES`. Both had to be told. The wider hole — a refusal
decided on manifest values obtained through another module's reader is invisible to this derivation — is its
own ticket rather than a comment.

### Why python still has no coordinate, stated rather than left as an omission

The decision was to add both in one round. Measured, the python half does not survive:

* **GitHub Packages has no Python index at all.** The kinds it serves are npm, RubyGems, Maven, Gradle,
  NuGet and Docker/Container — this repository's own `release:conan` comment carries that list. So a wheel is
  Conan's situation, not NuGet's.
* **This repository publishes to PyPI through trusted publishing.** `release.yml`'s publish job carries
  `permissions: id-token: write  # Trusted Publishing: no API token in the repo`, and the step is
  `pypa/gh-action-pypi-publish` with no `with:` at all. The OIDC exchange is between GitHub Actions and PyPI
  and the action implements it; **no command line can perform it.** A `release:wheel` would therefore upload
  with an API token — introducing a long-lived credential where there is none today, in order to remove a
  verbatim workflow step.

The "second source" objection to that verbatim step is real everywhere else and is answered here by a
measured reason, which is the same standing `release.yml` already has as a hand-written file: the mechanism
belongs to the CI platform, not to the product's command line. A `release:wheel` would make sense aimed at an
index that authenticates with a token — a private Nexus, for instance — and no product has asked for one.

### A mangled comment in all four build profiles

`tasks/profiles.py` carried `ONE IMAGE SERVES ALL FOUR cppUAGES` / `javaUAGES` / `csharpUAGES` /
`pythonUAGES`: one `LANG` → profile-name substitution that took `LANGUAGES` with it, in four places, leaving a
measured sentence unreadable. Fixed. Small, and worth a line because the sentence it broke is a measurement —
that one `protoc` image really did generate stubs for all four languages on 2026-09-13.

## 0.23.0

### The pin names a kernel image that exists (si#313)

0.22.0 opened the route; this is the line that uses it. `./simplon.sh release image` ran on the v0.22.0
checkout and `deploy/image/image.pin` now carries

```
ghcr.io/marcozwyssig/simplon:v0.22.0
```

written **after** the push and its read-back, which is the order si#313 decided: `release:image` asks the
registry whether the tag is there before it reports OK, so the pin names something that demonstrably
exists rather than something somebody intends to push. The digest is kept beside it in the file as a
second source for the same line.

**Two measurements kept rather than tidied away.** The first push failed on the **network** — four layers
were up when one timed out awaiting response headers — and the sentence `release:image` prints on a failed
push is about package scopes, which was the wrong diagnosis that time. And `build:image` wrote si#314's
pointer on its first real run.

**What it still does not give a consumer.** The ghcr package is **private**, GitHub's default for a new
one: measured, an anonymous `docker manifest inspect` is denied. So the container route runs for whoever
holds a token and not yet for the machine si#313 is about — bash, docker, no python. Visibility is a
web-UI setting with no REST equivalent, and the end-to-end measurement (purge the local image, log out,
run the route) is owed after it rather than claimed now.

### A home the calling uid owns, and a tree it must own too (si#319)

Reported from a consumer whose containerised gradle died one line into its own bookkeeping:

```
Could not set file mode 700 on '/work/.gradle/daemon/9.7.1'
java.nio.file.FileSystemException: Operation not permitted
```

**That is an ownership failure, not a permission one.** POSIX allows `chmod` only to a file's owner, so a
directory at mode 777 belonging to somebody else is writable by everyone and chmod-able by no-one else.
Measured as a non-owner against exactly such a directory: `os.access(W_OK)` **True**, writing a file fine,
`chmod 700` → `PermissionError [Errno 1] Operation not permitted`.

**si#78 had already repaired this family — and its check asks the other question.** `tasks/docs.py` walked
`.gradle/` and `build/` before a render and chose the container's uid from `os.access(W_OK)`: the right
question for a tool that reads and writes files, the wrong one for a tool that chmods. It would have
called the failing tree clean. It also reached `docs:render` alone; `toolchain:run`, `site`, `nuget` and
`allure` took `docker.user_args()` with no look at the tree at all.

**Two halves, because the cause and the wreckage are different things.**

`docker.not_owned` asks *do I own this*, walking rather than stat-ing the tops — after a root run and a
`--user` run the mixture is real. `docker.ownership_fault` turns that into one sentence, in one place, and
`toolchain:run`, `docs:render`, `site` and `nuget` refuse before starting a container. `docs:render` keeps
its root fallback and now reaches it for an unowned tree as well as an unwritable one.

And the cause: **a container run as the calling uid owns the bind mount and nothing else, so it has no
writable HOME.** Every tool that wants one was pointed into the product's tree by hand — a consumer's
image setting `GRADLE_USER_HOME=/work/.gradle`, and `tasks/nuget.py` setting `DOTNET_CLI_HOME` since
si#102, both measured, neither aware of the other. `toolchain:run` now hands the container
`HOME=<output>/home`, created host-side **as the caller**, which is what makes the uid inside the owner of
what it writes. It sits under si#314's output directory, so it dies with `clean` like the rest.

**A default and not a rule, and the ordering is the mechanism**: docker takes the last `-e` for a name,
and the manifest's environment is appended after the kernel's, so a product that states its own `HOME`
gets exactly what it stated.

**WHERE THE HOME DOES NOT REACH**, measured after the fact and said here rather than left to be
discovered (si#325). A JVM resolves `user.home` from the passwd database and falls back to `$HOME` only
for a uid that is not in it:

| container user | `user.home` |
| --- | --- |
| root, or any uid with a passwd entry | that entry's home — `$HOME` is ignored |
| a uid with no passwd entry | `$HOME`, and `/` when nothing sets one |

So it reaches the case it was built for — `--user <uid>` for a uid docker cannot map — and is a **no-op
for a container running as root**, which is what `--user $(id -u)` gives on a host whose developer or CI
job is root. A JVM tool then writes its state inside the container and `--rm` throws it away; a consumer
measured 16–20 s per run for that. Tools that read `$HOME` themselves are unaffected; one with a variable
of its own (`GRADLE_USER_HOME`, `DOTNET_CLI_HOME`) needs that variable, and setting it at the same
directory is the fix rather than a placeholder.

**Two limits, stated rather than discovered.** What is walked is the output directory: a product's own
state beside the source — a `.gradle/` that an image's `GRADLE_USER_HOME` points at — is not walked,
because walking a whole repository before every containerised command costs more than it buys. Bringing
that state under the home this now provides is what brings it into the check. And `allure` is deliberately
**not** guarded: it runs without a registered product context on purpose, the check would demand one it
has never needed, and what allure actually measured (#6) is the opposite direction — an image running as
uid 1000 against a host uid that is not.

### The disk that fills, guarded by the guard that was already in the box (si#327)

`simplon/diskguard.py` has shipped since the mechanism moved out of netctl. Its own first line says what
it is for — *"so a full disk never silently breaks an initdb-style bootstrap or a container deploy"* — and
until this release **nothing called it**: measured over the whole tree, the only references outside the
module were its own tests. Meanwhile this repository's CI built a docker image on every push.

It ended the way that ends. A runner answered `Disk quota exceeded` with **64 GB in /var/lib/docker** — an
LXC container on ZFS with a refquota, so the ceiling is the filesystem's and free space on the pool buys
nothing. What the pipeline saw was

```
E: You don't have enough free space in /var/cache/apt/archives/
```

eight minutes into a docker build, with every gate before it green; and on a second run of the same commit,
a step with `conclusion: null`, **no log at all**, and the runner going offline. Neither text mentions a
disk. This is si#8, si#89 and si#200's pattern one module along — *a step never run in its own house rots
unseen* — and this time the unplaced step was the one that would have kept CI alive.

**Three coordinates, because there are three moments**, and collapsing them is what had made the guard
unusable for the job it was needed for:

| | when | what it does | privilege |
| --- | --- | --- | --- |
| `support ci-disk-hygiene` | once per machine | caps container logs, bounds the build cache through the engine's own GC, installs a daily prune timer | root |
| `support ci-disk-preflight` | before a job's own steps | refuses a machine that cannot finish the work | none |
| `support ci-disk-cleanup` | after them, whatever they decided | hands back the build cache older than a day | none |

**An rc of 0 that meant four different things had to be widened first.** `disk_guard` returned 0 for "no
docker", "could not read df", "enough free" and "pruned" alike — this repository's hunted defect verbatim,
in the module that was supposed to prevent an instance of it. A fail-fast cannot be built on that, so
`simplon.disk.verdict` now gives each meaning its own value (`UNKNOWN`, `ENOUGH`, `LOW`), and an
**unmeasurable** disk is reported rather than passed over as a healthy one. It does not fail the job: a
preflight that blocked every build because `df` changed its output would cost more than the defect it
guards.

**A second defect in the same module is recorded and deliberately not repaired.** `disk_guard` probes with
`df -P <dir> 2>/dev/null | tail -1`, and a pipeline's exit status is `tail`'s — so a failed `df` comes back
`ok` with empty output, parses as unparseable, and the guard skips silently. Defensible for a best-effort
pruner, wrong for a preflight, and `disk_guard` has a consumer, so the preflight probes without a pipe and
the guard is left alone until somebody argues about it.

**The two in-job steps are written into a generated workflow by the KIND of machine, not by the manifest.**
`simplon.runners` already carries what a kind provides — that a Debian runner refuses `actions/setup-python`,
that docker arrives through the bootstrap — and whether the disk survives the job belongs in exactly that
table. `github-ubuntu` is destroyed after every job and gets nothing; `self-hosted-debian` gets both steps,
the preflight first and the cleanup last under `if: always()` with `continue-on-error: true`, because
handing space back is not a verdict about a product's code. The kernel will not write a step for a command
a product has not placed — that fails on the runner with the manifest looking correct — so when the
coordinates are absent the generated file **says so**, in a comment, naming what to place.

**The preflight stands after the checkout and not before it**, and that is a limit rather than a
preference: it is one of the product's own commands (si#8 — every step in a generated file is a string a
developer can type), and a command needs the checkout it lives in. A checkout is cheap; what the preflight
buys is everything after it.

**Measured over all eight reachable manifests, and the result is smaller than it looks.** Only
`simplon.yaml` declares a runner KIND, so only simplon's generated workflow gains the steps today. `firn`
is on a self-hosted machine too and reaches it with `runs-on: firn`, which says *the machine is
mine* and leaves the kernel no table entry to reason from — one manifest line (`runner: { kind:
self-hosted-debian, labels: firn }`) would bring it in. `biz-cockpit` and `swi` are on `ubuntu-latest` and
need none of it. And `netctl`, whose six runners are the largest part of this fleet, declares no
`workflows:` section at all: its workflow files are hand-written, `runs-on: self-hosted`, and outside this
generator entirely.

**What this release does not do.** It does not configure a single host by itself. `support ci-disk-hygiene`
is a command a person runs as root on each runner — it merges into `/etc/docker/daemon.json` rather than
replacing it, refuses a file it cannot parse, and restarts the engine **only** when the document actually
moved, because a restart kills every container on the machine including the job that called it. There are
eight runners in this account across three repositories, and `-n` shows what would change before anything
does.

## 0.22.0

### `simplon.interact` takes the container prefix, and no longer knows a product (si#312)

The module carried `_PREFIX = "clab-netctl-"` — one product's name, and not even that product's general
case: it is the spelling of that product's **reserved** instance. A multi-tenant orchestrator therefore
got correct answers for exactly one of its N labs and silent ones for the rest. Measured on netctl at
0.21.0: an instance with **zero containers** streamed another instance's live log, a listing printed
`a1-client-be` where it meant `client-be`, and — the finding that decided it — `connect` opened a shell in
**another instance's controller** while the operator had named their own. Two mis-read; the third
mis-acted.

**The kernel now derives no container name of its own.** It holds no product name, no reserved instance id
and no default prefix; a preset value would be the same defect by a detour, answering for whoever happens
to match it. The caller resolved the instance, so the caller passes the prefix. The test
`test_the_module_names_no_product_and_no_reserved_instance` holds that: neither spelling may reappear in
the module, in code or in prose.

**This is a breaking change to a LIBRARY module**, and it breaks loudly — a missing argument is a
`TypeError` at the call, never a wrong container. For the one measured consumer it is one argument at four
call sites, and the value is already in the process beside them (netctl passes `paths.CONTAINER_PREFIX`,
which the `docker ps` filters two lines above already use).

| before | after |
|---|---|
| `normalize_container(name)` | `normalize_container(name, prefix)` |
| `strip_prefix(text)` | `strip_prefix(text, prefix)` |
| `resolve_connect_target(name, devices, site_names)` | `resolve_connect_target(name, devices, site_controllers, prefix)` |

`parse_logs_args` is unchanged; it never touched a prefix.

`resolve_connect_target` is the one whose change is not just an argument. It used to build a site's
controller as `<product>-<site>` itself — a **second** product name in the module, which the first
sentence of this note forbids. It now takes a site → controller-container map, which the caller has and
the kernel does not.

### A command that presupposes an instance refuses when it is not there (si#312)

`require_instance_present(prefix, container_names)` raises `InstanceNotPresent` unless some name belongs to
that prefix's instance. It exists because *"the instance is not there"* and *"the instance is there and
quiet"* were one outcome, which is this project's recurring defect at this seam.

**The line is not read versus write** — it is *does this command create the instance, or presuppose it?*
A bring-up starts from zero containers, so zero is its ordinary beginning. The wording is netctl's and is
better than the one this ticket opened with. The same refusal closes a second, long-known defect of theirs
(netctl#1040): a tear-down from a linked worktree removes its own, usually empty, instance and **reports
success** while the main lab keeps running — *"it looks like a verification and is none"*.

It **raises** rather than returning a verdict, because a returned verdict can be ignored, and a command
that carried on regardless is the thing it guards against. Belonging is `startswith` rather than the
substring match `docker ps --filter name=` performs. One limit is stated in the docstring rather than
hidden: where a product collapses a reserved instance id away, that instance's prefix is a prefix of every
sibling's, so a sibling's containers satisfy the check for the collapsed one — the kernel does not hold
the collapse rule and cannot see it, and a caller that needs the distinction filters before calling.

### One directory a build writes into, and the kernel says which (si#314)

A product's own artefacts never arrived in `build/` at all. The worked example: jars under
`src/java/<module>/build/libs/`, a native binary under `firn-cli/build/native/`, a container image
nowhere on disk, and two documents in the places two manifest lines happened to name. **Nobody could
clean a build with one directory, and nobody could find what a build produced without first knowing
which tool produced it.**

```yaml
output: build        # the default; a product that needs another says so once
```

Everything the kernel's producing coordinates write now lands under it, by **kind**:
`cpp/ dotnet/ java/ python/` for what a compile produced, `docker/` for the image pointer, `docs/`,
`site/` and `logs/`. The four language kinds are the kernel's own toolchain profiles, and
`test_every_language_profile_has_a_kind` holds that from the other side: a fifth profile without a kind
turns the suite red rather than leaving that language's output with nowhere named to land.

**A default, not an expression rule** — measured rather than preferred. Over all eight reachable
manifests, seven producing coordinates name a destination and **two are outside `build/`**: one product
publishes from `build-out/` (it keeps `build/` for what it FETCHES), and **this repository's own two
documentation pages are written into the source tree**, because hugo reads its content from
`docs/site/content/`. A rule over "every producing coordinate" would have refused the kernel's own
manifest first, and a rule that exempts the kernel is the kind si#53 struck. So a coordinate that names
its destination still gets exactly what it named. Census: one refusal, diagnosis, 200 -> 201.

**What did NOT change is what `clean` may take.** `build/` was already declared disposable as a whole -
`tools.py` ("a fetched binary is a BUILD OUTPUT and must die with `clean`"), `steplog.py` ("the same
`build/` a product's `clean` removes") and the `.gitignore` the scaffolder writes. No new distinction
between what to keep and what to throw arrives with this; what arrives is that a product's artefacts
reach that directory at all.

**The one output that is not a file.** A container image lives in a daemon, so `build:image` writes a
POINTER: `<output>/docker/image.txt` with the reference and the daemon's image id. It is labelled an
**image id and not a digest**, because a freshly built image has no registry digest - that one exists
only once something has been pushed. `docker save` was measured and rejected: about a gigabyte per build
for a toolchain image, written by something nobody reads. A record that cannot be written does not turn
a real image red - the image exists, and calling a built image a failed build is the opposite lie - but
it is said out loud.

**The kernel runs its own default.** `simplon.yaml` no longer declares `site: output:`; the site is a
kind, so it builds into `build/site`, and the release workflow uploads what the build writes rather than
a second spelling of the same path.

**Found by breaking it.** Reading the manifest to place the step logs meant an unreadable `output:` cost
a run its whole record - the step logs AND the transcript, the one artefact somebody attaches to a
ticket when a run went wrong. Losing the account of a failure BECAUSE something else was already wrong is
exactly backwards, so the logs fall back to the default root and say so once per run. A manifest that is
not there at all says nothing: there is no declaration to honour.

### The kernel image publishes to ghcr, so the container route can exist at all (si#313)

si#201's launcher offers every product two routes to the kernel: a Python venv, or a published kernel
image named in `deploy/image/image.pin`. **The second has never been available to anyone** — the pin
holds 1816 bytes of comment and **zero** non-comment lines, which is exactly what `simplon.sh:103`
filters out, so `KERNEL_IMAGE` is empty and every product falls to the venv.

That was a deferral with a reason, and the reason has **ended rather than been out-weighed**. It was a
credential: this repository publishes to PyPI through Trusted Publishing and to Pages through OIDC and
keeps no registry secret at all, and Docker Hub has no such route — an automatic publish would have meant
a long-lived Hub token standing in the repository's secrets between releases. `ghcr.io` needs none.
`release:image` asks `githubpackages.is_github_packages` and logs in with the token Actions issues **per
run**, or with `gh auth token` for an operator publishing by hand.

**It is not the OIDC route** PyPI and Pages use here. Same consequence — nothing is kept between releases
— by a different mechanism, and whoever decides this later deserves the right name for it.

```yaml
images:
  kernel:
    registry: ghcr.io/marcozwyssig   # was docker.io/marcozwyssig
```

**No new mechanism was written.** The GitHub-Packages login path has existed since si#200, and
`test_tasks_image.py`'s own fixtures have always been `ghcr.io/owner` — Docker Hub was the odd one out,
and it was the one host the kernel's own credential may not be sent to.
`test_the_kernels_own_registry_is_one_the_run_token_can_reach` holds the new line: move it to a host that
needs a stored secret and the deferral's reason comes back.

**What has not changed, deliberately.** Publishing stays **on demand**, and the pin stays hand-written —
the third reason si#200 gave is the only one still standing. The order is decided and written down in
both files: **publish first, pin afterwards.** `release:image` reads the tag back out of the registry
before it reports OK, so a pin can only name an image that demonstrably exists. Written the other way
round, the pin would name an image that is not there — and on a machine with no python3 the launcher
would take the container route and fail, where today it says plainly that no image is pinned.

**A sentence that came true rather than being deleted.** `simplon.yaml`'s supporting reason read
*"nothing consumes the image until si#201's launcher does"*. The launcher exists and firn is that
consumer: its development container carried python3 and py3-pip for no reason but starting the launcher —
17 packages, 47.4 MiB, `sqlite-libs` among them, because CPython links libsqlite3 for its stdlib. A
product that wanted neither Python nor a database shipped both. The comment now records that the sentence
happened.

### The java profile pins Gradle, not only the JDK (#316)

`gradle:jdk25` names the JDK and lets **Gradle** float: the day Docker Hub moves that tag, every product
scaffolded on this profile changes build tool without a line changing here — and every measurement in
`profiles.py` is suddenly about a Gradle nobody ran. `compile`'s `assemble testClasses` is exactly such a
measurement; it was read off 9.7.1's task list on 2026-09-10.

The profile image is now `gradle:9.7.1-jdk{version}`. Measured on 2026-09-23, both halves: the floating
`gradle:jdk21` carries **Gradle 9.7.1** today, and `gradle:9.7.1-jdk25` carries Gradle 9.7.1 on JVM
25.0.4. **So this changes no behaviour today** — it fixes what today's behaviour is, which is the point of
a pin.

`docker.pinned_image()` does not catch a floating tag: it refuses `:latest` and an empty tag, and
`gradle:jdk25` is neither. A test holds it instead.

**It reaches a product only through `init`.** A profile is data for the scaffold and inert afterwards, so
an existing manifest keeps the image line it was written with — a product that wants the pin edits its own
`image:`.

### `strip_prefix` drops the first occurrence, not every one (si#312)

It was `str.replace`, which empties **every** occurrence: a prefix appearing again in a status column or
an image name corrupted the rest of the line. Both this ticket and netctl#1914 called the repair "a prefix
strip"; **it cannot be one**, and that was measured rather than argued — what the callers hand over is a
`docker ps --format '  {{.Names}}\t{{.Status}}'` LINE, indented and with a second column, so the name does
not sit at position 0 and `removeprefix` would be a no-op on every real input. The function drops the
first occurrence and leaves the rest of the line exactly as docker wrote it.

## 0.21.0

### `rc:` — a system level can say that the image REFUSES (si#303)

`test:image` shipped with `rc != 0` always red, so a product could say *the image answers* and not
*the image rejects a broken input* — the other half of what a system level wants to say about a shipped
artefact. The consumer who asked has had the fixture for months and could not use it.

```yaml
    image-refuses: { task: "test:image", with: { name: app, argv: "check", rc: 2 } }
```

**An expectation, not a tolerance**, and that is the whole of why it takes a value: `rc: 2` means
"exactly 2, and 0 would then be red". A tolerance widens what counts as green; an expectation moves it,
and only the second is still a gate. The wording is the consumer's (firn) and is better than the one the
ticket opened with.

A refusal that does not happen returns **1 and not the container's own 0** — handing that back would
report the failure as green, which is the defect this task exists against, at its own last seam. Every
manifest written before this keeps its meaning, and the ordinary message does not grow a clause about an
expectation nobody stated.

### A marketplace can say WHICH (si#292)

Measured over the eight manifests this family can reach: **six name the same third-party marketplace and
none could say a version.** The `claude:` section reads as a declaration of what a product is developed
with and could not express the one thing that makes a dependency declaration mean anything.

```yaml
claude:
  marketplaces:
    theirs: { source: github, repo: owner/repo, ref: v1.2.3 }
```

**`ref` is a branch or a tag and not a digest**, and saying so is half the point of having it. Claude
Code's *marketplace* sources take `ref` and explicitly not `sha`; a *plugin* source inside a marketplace
takes both. So the strongest pin available here is a name somebody upstream can move: it stops the silent
redraw on every fetch, and does not stop the owner of that repository from moving the tag. Both halves
belong in the sentence, because "pinned" is otherwise read as the stronger thing.

The `#` of the CLI's `owner/repo#ref` is assembled in one place and **refused in the manifest**: a value
silently edited before use is one the manifest no longer describes. One new refusal, diagnosis; the
census moves 199 → 200.

#### What this kernel does not do, said rather than left

simplon declares `claude: marketplaces:` and ships **no `.claude/settings.json`** — the scripted half
without the native one, in a module whose own invariant is *two files, one truth*. The manifest says so
now, and says why: these plugins are a developer convenience here and not part of any delivery path.
Growing a settings.json so an invariant would hold would be serving the rule rather than meeting it.

#### A correction from the way there

The premise this ticket ran on for a day was mine and was wrong. I read `known_marketplaces.json`, found
no `ref` in it, and concluded the native half *could not carry one* — so a manifest-side pin would be
half a pin, and half would be worse than a stated absence. It holds none because nobody declared one. I
measured the artefact instead of reading the contract, which is the same failure as searching a problem's
vocabulary instead of a solution's, one step earlier.

### A development environment the repository describes (si#308)

`deploy <env> up` has always resolved an environment to a backend, Docker is something this kernel
installs and checks, and `devcontainer.json` is an open specification with a reference CLI of its own.
What was missing between them was the thirty lines that read a file a repository already carries.

```yaml
environments:
  dev: { backend: devcontainer, description: "The development container." }
```

`deploy dev up local` brings up what `.devcontainer/devcontainer.json` describes, `deploy dev down`
removes it, and `deploy dev status` says whether it is running. **No product code**, for the reason
`portainer` needs none: the chain underneath is the kernel's.

**It names no editor**, and that is the decision rather than an omission. The specification is read by
more than one consumer — JetBrains Gateway, DevPod and Codespaces among them — so this backend drives the
CLI and stops there. Which editor a person attaches is theirs and their product's, and a kernel that
opened one would couple every product to it.

Two refusals are worth knowing before you meet them. A **published version** is refused: a development
environment is the working tree, so `local` is the only selector that means anything, and a tag names a
deployment of a different thing under the same verb. A repository with **no specification file** is
refused naming the path and https://containers.dev, rather than starting something it guessed.

**A teardown finds its containers by the label the CLI writes**, not by a name this kernel invents — so a
container somebody started from an editor is found by `down` too.


### The run finishing after the screen is gone (si#306)

si#265 repaired `#status` and left `#steps` with the same edge. It surfaced where it is most expensive:
**the v0.20.0 publish job**, with the tag already cut and pushed.

```text
FAILED test_walk_tui.py::test_a_refusal_stops_that_scenario_and_the_next_one_is_still_walked
textual.css.query.NoMatches: No nodes match '#steps' on Screen(id='_default')
```

`releasing.md` has a name for that state - **cut but not published**, which is neither "nothing happened"
nor "released" - and a re-run was needed to finish a release that had already been announced as done.

#### The measurement first, because the obvious repair is wrong

`_tree()` has **eleven** call sites. A blanket early return would make a real mount failure quiet in ten
places to fix one, which is the trade si#265 refused in its own words: *the repair is NOT
`except NoMatches: pass`*. So each caller was classified before anything was written:

| caller | reached from |
|---|---|
| `on_mount`, `_mount_tree`, `_cursor_row`, `_move_cursor_to`, `action_next_failure`, `action_filter`, `on_input_submitted`, `_repaint_everything` | mount, or a key the operator pressed - a screen exists by construction |
| **`_on_done`** | `call_from_thread` out of a `@work(thread=True)` worker |

**One.** It arrives when the run ends rather than when the app chooses, including after teardown - which
is exactly the pair si#265 measured for the bar, and the same worker.

#### The bar answers for the tree

`_on_done` returns early when `self._bar is None`. That is deliberate rather than indirect: si#265 made
`_bar` the one reference this app drops in `on_unmount`, so it is the app's marker for *there is a screen
right now*. A second marker for the tree would be a second source for one fact, and the two would
disagree the day only one of them is dropped.

Its `_repaint_status()` already no-ops on its own; what follows does not - it moves a cursor and renders
a pane. Nothing to focus is not a failure: the run is over and its verdict is already in the subtitle.

#### Two assertions, and the second one had to be rebuilt twice

The first says a handover after teardown raises nothing. The second says the feature still works with a
screen - without it the guard could become an early return that switched auto-focus off.

That second one was **green with the whole branch cut out**, twice. It first asserted `_expected_row`,
which other paths set during a run, so it measured the app having been used. Reading the tree cursor
instead was still green, because the fixture ends on its failure and the cursor is already sitting
there - `_on_done`'s move is a no-op for that pipeline. It needed a pipeline whose failure is **not
last**, and only then does removing the branch turn it red.

## 0.20.0

### The docstring claimed a write nothing exercises (si#303)

`test:image` shipped in 0.19.0 saying its mount

> proves the image can read **and write** a bind mount as the invoking user

**It proves reading.** `mount:` takes a product-relative directory, so the only thing a product can bind
is a directory of its own checkout, and a command that wrote into it would leave the tree dirty. The
second product to adopt the task hit that on its first use: it proves its image's runtime stage with a
read-only check and records in its own notes that the write path stays unproven.

The sentence now claims reading, says why the other half is missing, and names what would close it - a
scratch mount, copied into a temporary directory before the run. No behaviour changed.

**It was found and repaired by the consumer who wrote it**, within a day of its own release. A claim
nothing exercises is this repository's own defect class in prose, and prose is where it is hardest to
see: nothing goes red.

#### What si#303 still carries

Two extensions, neither urgent and neither built:

* **the scratch mount**, which would make the removed half true;
* **`rc:`**, so a system test can say *"the image rejects a broken model with code 2"* - today every
  non-zero rc is red, so a refusal cannot be asserted at all. The consumer has had the fixture for months
  and cannot use it, and supplied the constraint the design would need: **default 0, and an expectation
  rather than a tolerance** - `rc: 2` means "exactly 2, and 0 would then be red". A tolerance widens what
  counts as green; an expectation moves it, and only the second is still a gate.

## 0.19.0

### `test:image` — the third verb over an image (si#301)

`build:image` produces and `release:image` publishes. **Nothing ran what was produced**, and the
catalogue's own comment over `build:image` had been saying what that costs while offering no verb for it:
*"a product that builds an image only to run a smoke test against it must not be one typo away from
pushing it"*.

So a product could build an image, push it, and never once execute the **runtime stage of its own
Dockerfile** — the directives that copy a binary into a base and set an entrypoint, which is the half no
unit test reaches.

`test:image` builds nothing and pulls nothing. It runs what the daemon already holds, under the reference
the build would have produced, **resolving the tag the way `build` and `release` resolve it** so the three
verbs cannot end up naming three references. An image the daemon does not hold is a refusal that names
`build image` — not a quiet pull of whatever the registry happens to have.

```yaml
test:
  commands:
    image: { task: "test:image", with: { name: app, argv: "--version", expect: "1.4.0" } }
```

**The mount is what makes it a test about a workspace rather than about `--version`.**
`<directory under the product>:<absolute path in the container>` binds a fixture, and the run then proves
the runtime stage against real input. The host half goes through `simplon.hostpath`, because si#201's
finding applies here exactly as it applies to `toolchain:run`: an untranslated mount source makes the
daemon create an **empty directory on the host** and mount that, with rc 0 and no message.

Four refusals, each with a test that fails without it: an image the daemon does not hold, a mount that is
not `<dir>:<absolute>`, a mount that leaves the product or is not a directory, and output that does not
contain what the caller said it must. **The container's own return code travels** rather than being
flattened to 1 — a smoke test that reported `1` for every kind of failure would be the third verb
repeating the defect the first two exist without.

The catalogue grows to 43 coordinates and the `test` namespace to 8, which the phases page, the design
page and the rules page all carry as numbers **read back out of `catalogue.yaml` by the suite** rather
than typed.

### What a gate assures that an aggregate does not (si#290)

si#283 normed the test levels, and si#290 measured how far that norm reaches: **four of eight products in
this family declare no `suites: gates:` at all**, so `_gate` never runs for them and nothing rules on
what they call their levels.

The interesting half came from a consumer, and it is a distinction this repository had folded away: those
four did not **decline** the section, they **never met the question**. Their words when asked what
declaring it would cost:

> no resistance, just work with no visible benefit - our `ci` runs everything it should run, and a
> `suites:` section would first have to show what it additionally assures.

**Nobody had named the benefit.** So the chapter names it, measured out of the code rather than argued:

| | |
|---|---|
| a gate | `PASSED` `FAILED` `SETUP_FAILED` `NOT_RUN` `KILLED` |
| an aggregate step | a return code: `PASSED` or `FAILED` |

The three a gate can say and a return code cannot are exactly the **"nothing to do"** cases this project
separates from "failed": a precondition that said no and cleared nothing, a preamble that failed so the
suite never ran, and a suite ended by a **signal** - which reported nothing, making "the suite ran and
found failures" a statement about the product that nobody made. `SETUP_FAILED` is not hypothetical; that
rc used to be computed and dropped, so a lab that failed to converge ran the suite anyway.

The chapter ends where the honest answer is: **if none of your levels can fail to start, an aggregate is
genuinely enough** - and that sentence is now on the page instead of being something each product works
out alone.

No kernel code. `test_test_levels.py` reads the page back against the `Verdict` enum, and requires each
of the three to have a row that **explains** it - the first draft of that assertion asserted presence
alone and stayed green when a verdict was struck from the table, because the name still stood in a code
block above it.


### The backend gate is gone from the CLI, because it ruled on commands the kernel does not run (si#298)

Two repairs in one week ended in a check that could not fail, and the measurement that found it came from
a consumer noticing the gate no longer closed for any of their environments. It was not their case.

```
Provider.registry()          parses the matrix against  self._valid
Provider.require_drivable()  accepted                   drivable + self._valid
```

`current()` returns an environment out of `registry()`, and `parse_data` refuses any backend outside
`self._valid`. So `env.backend` was in `self._valid` **by construction**, and the gate added that same
set to what it accepted. si#288 asked the wrong question and broke `backend: local`; si#293 answered the
right one and made the gate unreachable. *A new assertion that has never failed is not yet an assertion*
- and one left in place reads as protection.

**The tests that guarded it asserted an impossible state.** Their helper overrode `current()` to return
an environment whose backend need not be in `valid_backends`, which `registry()` cannot produce. They
were seen red against the mutation; the mutation was real and the input was not.

#### What the measurement said

Over all eight manifests and repositories this family can reach:

| | |
|---|---|
| products calling `simplon.backend.register` | **1** - and only since this week, forced by si#288 |
| products resolving a command to a `deploy:*` task | **1** - the same one |
| products with their OWN commands in an env-first group | 5 |

netctl does not register: it has its own `REGISTRY` and its own `resolve()`, satisfying the kernel's
Protocol and handing the kernel nothing. `backend.py`'s docstring said it was *"the only consumer"*,
which is true of the Protocol and reads as if it were true of `register()`.

So the gate asked a question about the **kernel's dispatch** and applied it to **every command in an
env-first group** - which for five of eight products are their own `up`, `down` and `install`. Both
failures are that mismatch from either end.

The check now sits where the kernel actually resolves a backend to an instance: `tasks.deploy`.
`require_drivable` is gone, and so is the protocol entry - nothing called it.

#### The refusal a person meets now names the cause

Also the consumer's, and it needed the same move. A kernel deploy command against an unregistered `local`
produced:

> environment 'dev': backend must be 'portainer', got 'local'

That names a **requirement** where the cause is a **missing registration**, and sends the reader to the
`environments:` section while what is missing is a `backend.register` call in the composition root. Their
words: *it sends you to the wrong neighbour*. `backend.resolve` always had the sentence that fits and
could not be reached, because `tasks.deploy` re-parsed the matrix against the drivable set first.

`parse_data`'s `valid_backends` now **defaults to what the document itself declares**, so a caller does
not re-validate a matrix against a different set than the one it was loaded against - which is si#294,
the consumer's other finding, closed by the same line.

#### One copy of a function I wrote twice in a day

`declared_backends` lived in `workflowgen` and in `tasks.deploy`, written hours apart for the same
question. It is in `environments` once now. The refusal census found it: pulling the document apart in
`tasks.deploy` made that module a manifest reader in its own right, and si#61's guard said so.

## 0.18.0

### `backend: local` was refused by the gate that 0.17.0 shipped (si#293)

**A regression, and the shape of it is worth the space.** si#288 replaced *"is this backend local"* with
*"can this backend be driven"* and read the answer out of a set the KERNEL computes. The kernel ships
`portainer` and nothing else - `local` is the name a product's **own** backend answers to, which is why
the old gate skipped it entirely.

So every environment-bound command against a `local` environment died, for any product that had not
registered a backend:

```text
ERR environment 'dev' has backend 'local', which nothing here can drive -
    this run resolves portainer.
```

**That is what `simplon init` scaffolds.** `bootstrap.py` writes `dev: { backend: local }` and registers
nothing. A consumer measured four dead commands - `up`, `down`, `status`, `backup` - on a product whose
own suite was green.

The gate now resolves against what the kernel ships, what the product registered, **and what the
product's own provider declares valid**. A tag in `valid_backends` is one the product has claimed; a
claimed tag nobody implemented is still refused, by `backend.resolve` at dispatch, where it names the
right file. #11's protection is unchanged and arrives earlier than this gate: a matrix naming a tag the
product did not declare valid is refused by `parse_data` first.

#### The second half, which is why this is not a special case for `local`

The consumer measured it: `Provider.valid_backends` is hand-written and `drivable_backends()` is derived,
and the two could disagree - **one matrix valid to the parser and undrivable to the gate, out of the same
file**, with nowhere anybody could read them against each other. The gate is that place now.

#### Why neither side's tests caught it

This kernel **declares no `environments:` section at all**, so no assertion over its own matrix could have
existed. The consumer's CI is environment-agnostic and never touches a `dev` command; their suite was
69/69 green. It became visible when a person typed `up`.

What went in is their repair rather than ours, and their argument for it: assert the **outcome** - every
`backend:` a matrix names is in the set the gate resolves against - not the handle. A test on
`backend.register` would have died with any rename and would not have caught their fourth environment.

### A release rolls out to your environments, from the manifest (si#296)

`workflows:` could describe a CI run and could not describe a deployment. Measured before anything was
built: `deploy up` **requires** a version selector, a `command:` step could pass **no parameter at all**,
and an env-first command has no spelling in a step (`command: prod deploy up` resolves to a group
`prod.deploy` no manifest has). So a rollout was expressible only as a hand-typed `run:` line - the
unchecked string si#40 exists to abolish, for the command with the largest consequences.

```yaml
environments:
  test: { ..., deploys: latest }
  prod: { ..., deploys: "1.4.0" }

workflows:
  rollout:
    on: { release: { types: [published] } }
    runner: { kind: github-ubuntu }
    flow:
      - to: test
      - to: prod
        approval: true
```

**Two declarations, because they answer two questions.** The environment says *what* it receives; the
flow says in *which order* and which stage a person releases. A staging instance wants the newest
publication and a production one a chosen tag, whatever triggers the rollout - so the version is not in
the flow, and the order is not in the matrix.

Out comes `deploy-test` and `deploy-prod`, the second with `needs: deploy-test`. **Chained rather than
ordered in the file**: GitHub runs jobs in parallel unless told otherwise, so a rollout whose order lived
only in the emitted order would reach production and staging at once and look correct.

`approval: true` gives the job GitHub's own `environment:`, which is where an account configures required
reviewers, wait timers and the secrets that stage may see - the only half that can be changed without a
commit.

#### The version is a literal, and that decided the design

It comes from `deploys:`, so the kernel writes `deploy up --version 1.4.0` with a value nobody outside
the repository chose. The alternative that was offered and rejected was a `workflow_dispatch` input
interpolated into the command - the classic Actions script injection, in a job holding deployment
credentials, **emitted by the kernel on a product's behalf**. A test holds it: nothing the kernel writes
into a `run:` line may contain a GitHub expression.

#### A step can hand a command a parameter

`params: { version: "1.4.0" }`, with the **name checked against what the command declares** - si#40's
join one level in. A renamed parameter breaks generation instead of becoming a `run:` line that fails on
a runner three minutes into a job.

#### Two refusals were written and struck

Both were expression rules by CLAUDE.md's first question, and deleting was cheaper than justifying:

* **`deploys: local`** reads as obviously wrong for a pipeline and is something a product with a
  locally-building backend might legitimately mean. The case it *is* wrong for already refuses in
  `PortainerBackend.deploy`, with more context than a second refusal would have had.
* **`flow:` beside `jobs:`** would have forbidden a rollout plus a product's own notification job -
  si#267's lesson repeated. The generated names are stable, so a product hangs `needs:` on one.

Six new refusals, all **diagnosis**; the census moves 193 → 199 with no new expression rule.

#### What this kernel cannot do with it

**simplon declares no `environments:` section at all**, so it cannot run this against itself - the thing
this repository otherwise insists on. The feature is driven against a fixture product instead: ten
assertions, five of them seen red by breaking the property each protects. That is weaker than dogfooding,
and it is said here rather than left to be discovered.


### The four groups a product reaches for, and where each one goes (si#286)

A product adopting the kernel tends to want the same four groups beyond the six the taxonomy declares -
`dev`, `contract`, `lint`, `ci` - and the group lock refuses them. It refuses without saying where they
belong, so each adopting product has worked it out again.

Measured over all eight manifests this family can reach, before deciding anything:

| name | where it actually lives today | as a group |
|---|---|---|
| `dev` | `environments:`, in five products | never |
| `ci` | `workflows:`, in three | never |
| `lint`, `contract` | one product's own `test` commands (`lint`, `check-contract`) | never |

**No product that has adopted declares a group outside the six.** All four resolve into the three groups
that already exist, and one product had resolved three of them before the question was asked. Its reason
is the one the new table is built on: *they verify, so they belong in the group that verifies - a group of
their own would only repeat the name.*

So the taxonomy is complete and what was missing was the map. It is on [task and
command](../../how/task-and-command/#the-four-names-a-product-reaches-for-and-where-each-one-goes), with
the one entry that genuinely depends on the product spelled out: `contract` is `test` when it checks a
contract and `build` when it generates from a schema, and only that product knows which.

**No kernel code changed**, and deliberately: the four names are a product's vocabulary, not the
platform's, and pinning them into a refusal would carry somebody else's words in this kernel until they
changed them.

## 0.17.0

### Two defects that made `backend: portainer` unusable (si#287, si#288)

Both reported by biz-cockpit while wiring their first production deployment against 0.16.0, and both
confirmed at the source before anything was written. Together they meant the backend 0.16.0 shipped could
not be reached, and would not have carried its values if it had been.

#### `optional:` was validated and never handed over (si#287)

```python
envs[str(name)] = Environment(str(name), backend, ...,
                              required=required)          # and not optional
```

`Environment.optional` fell back to its default `()`. `portainer.stack_values` iterates
`(*required, *optional)`, so **no optional value had ever reached a deployment** since the feature
shipped.

What it would have cost the consumer, in their words: `prod` coming up without its Smallinvoice, Toggl
and Graph credentials - cleanly with 409 rather than with fakes, so no data damage, but *an instance that
can do nothing and does not say why*.

**Why a release went out with it.** Nothing in the suite read `Environment.optional`. The list was
validated, it took part in the "a name may not be in both lists" refusal, and it appeared in every
message that counted it - so at every point where somebody looked, it looked processed. Validation was
never what was missing; arrival was.

The repair is one argument. What is worth more is the assertion beside it: it reads the value at
`stack_values`, on the **far side** of the seam, because the same test written against `parse_data`'s
validation passes on the broken code.

#### The CD gate asked whether a backend was local, not whether it could be driven (si#288)

```python
if verdict == "gate-backend" and not asking_help and not environments.is_local(env):
    environments.require_backend(environments.LOCAL)
```

`gate-backend` covers every env-first group, so for any non-local environment **every** command in
`deploy` and `monitor` died - `deploy up` included. The feature this kernel released was unreachable
through the CLI this kernel assembles, and every product adopting it needed a `Provider` subclass to get
past its own kernel.

The gate was older than the backend it blocked. #11 put it there when `local` was the only backend
anybody had implemented, and its purpose was sound. What changed is that "is this backend local" and "can
this backend be driven" stopped being one question.

`Provider.require_drivable` asks the second one, against the same set `deploy up` resolves against
(`tasks.deploy.drivable_backends`, public now for exactly this reason) - so the gate and the dispatch
cannot disagree. It refuses precisely what #11 meant to refuse, and the refusal names what this run *can*
drive and how to add one, which is in no document because the set is assembled at run time.

**Nothing for a product to do.** `simplon init` writes a real `Provider`, so a scaffolded product
inherits the method; `is_local` and `require_backend` stay on the protocol because a product's own body
still calls them when it only works against one backend.

### The unit suite moved to `src/tests`, so the kernel keeps its own placement (si#283)

The taxonomy si#283 shipped says `unit` and `integration` live under `src`, beside the code they judge,
and `system` and `acceptance` under `tests`. simplon's own unit suite was in `tests/`, and the page had to
carry a callout saying so.

It does not any more. 164 files moved; `tests/` keeps the acceptance level and the run's artefacts, which
is what the taxonomy says belongs there. *None exempts the kernel* is a measured claim on the rules page,
and this is it paid for rather than asserted.

**Nothing for a product to do.** The kernel's defaults did not move - `tests/reports`, `tests/acceptance`
and the layout's `tests` are what every product still gets, because they are about where OUTPUTS and the
acceptance level go, not about where a unit suite lives. Where a product puts its unit tests it says in
its own gate.

#### Three things the move found, and every Python product laid out this way will meet the first two

**The wheel shipped the tests.** Under `src/`, setuptools' `packages.find` treats a directory as a
package: the first build after the move carried `tests` as a **top-level package**, which on installation
would land that name on a consumer's import path and shadow their own. `pyproject.toml` excludes it now,
with the measurement in a comment beside it.

**The type gate swept the suite in** - 382 errors in 64 files. `files = src` had never excluded the tests
by a decision; it excluded them by their living somewhere else, which is not the same thing and stopped
being true the day the directory moved. `mypy.ini` says it now, and its "NOT COVERED BY PATH" note - which
already explained *why* the suite is not typed - was carrying a number that had gone stale too: 1300+
tests, against 3858.

**Fifteen tests computed the product root themselves**, in ten files, while thirty-eight imported the one
anchor from `conftest`. All fifteen broke on the move, and three more hard-coded `tests/fixtures` into a
path spelled out from the root. That is the second source this repository hunts, inside its own suite, and
the move is what made it visible: a duplicated constant costs nothing until the thing it duplicates moves.
They read `conftest.ROOT` and a new `conftest.FIXTURES` now, and the one file that had anchored relative
to itself needed no change at all.


### The test levels are a taxonomy now, not three examples (si#283)

`with-what/test-levels.md` defined a level precisely - *"one entry under `suites: gates:`"* - and then
taught the mechanism with three example names. The kernel checked a gate's name against the product's own
manifest and nothing else, so two products could spell one level differently and a third could put a way
of *reaching* the product where a level goes. That page taught `ui` as a level for months, because there
was no list to check it against.

There are four, and the page states them as a taxonomy rather than as a report:

| level | what a failure in it means | where it lives |
|---|---|---|
| `unit` | one piece is wrong on its own | `src` |
| `integration` | two pieces disagree where they meet | `src` |
| `system` | the assembled product misbehaves against real infrastructure | `tests` |
| `acceptance` | the product does not do what somebody asked it for | `tests` |

**A suite of a level is that level, a `-`, and a name of your own** - `acceptance-ui`,
`acceptance-dataplane`, `unit-java`. Without that rule the norm would warn on every consumer that runs
more than one runner at a level, which is most of them.

**A gate off the set gets a warning, never a refusal.** A norm that broke an existing manifest on upgrade
is not shippable. The message names the set and deliberately does **not** guess at what was meant: a "did
you mean" over four words is a spelling correction pretending to be a taxonomy.

#### What the measurement changed about the ticket

Measured over all **eight** manifests this family can reach, before the set was written:

| name | products | in the set |
|---|---|---|
| `unit` | agile-cockpit, simplon, secure-windows-images | yes |
| `system` | agile-cockpit, netctl, secure-windows-images | yes |
| `acceptance-dataplane`, `acceptance-ui` | netctl | yes, as suites |
| `delivery` | agile-cockpit | **no** |
| `artefact` | secure-windows-images | **no** |
| `integration` | nobody | yes, and unused |

Two real declarations fall outside the set. That is the #34/#48 shape again - the smaller population
would have shown none - and it is why the refusal is a warning.

**And it dissolved the ticket's second question.** si#283 asked where `component` and `boot` sit, because
this page named them among netctl's levels. They are not levels, because they are not gates: netctl's
manifest declares `system`, `acceptance-dataplane` and `acceptance-ui`, and the six prefixes the page
quoted were its **Gradle source sets**. The one taxonomy the documentation had was a report about
directory names - which is the sharper version of the ticket's own complaint.

#### The placement is stated and not enforced, because this kernel breaks it

`unit` belongs under `src`. simplon's own `unit` gate runs the pytest suite under `tests/`. The page says
so in a callout rather than the kernel checking it, because *"none exempts the kernel"* is a measured
claim on the rules page and an unexamined exemption is what si#53 struck a rule for. Moving 3800 tests is
not a manifest line; the measurement is on si#283 and the decision is somebody's to make out loud.

### A Portainer on a machine the kernel did not make is a carrier too (si#280)

Raised by biz-cockpit while wiring `backend: portainer` against a Portainer that had been running for
months. They were blocked on the last piece and the obstacle was ours: `backend: portainer` needs a
`carrier:`, and every carrier needed a `proxmox:` block with a `node:` and a `kind:`.

**Nothing on the deploy path ever read that block.** Every reader of `carrier.proxmox` in the kernel:

```
src/simplon/tasks/carrier.py:132,137,141,198,442,444,445,446,447,448
```

One file, and it is `deploy:carrier` - the command that *makes* the machine. `PortainerTarget.from_carrier`
reads `carrier.name` and `carrier.portainer` and nothing else. So a product bringing its own machine had
to declare a block no code on its path consulted, and the two values without defaults had no true answer
to give. A value that never has an effect is the one that is wrong a year later and tells nobody.

**This is si#258's own argument arriving from the other side.** That ticket struck the refusal on a
carrier with no `portainer:`, and the reason is in the code: the section *"was written as though a carrier
and a Portainer host were the same thing"*. A machine with nothing on it is a complete statement. The
mirror of that sentence is that a Portainer on a machine somebody else built is a complete statement too -
and until now it could not be said. si#258 named the conflation and removed half of it.

```yaml
carriers:
  theirs:
    portainer:
      url_from: PORTAINER
      insecure: true
```

`deploy carrier` refuses that carrier by name, in terms of the alternative rather than of a fault: the
reader is there by accident, not by mistake. A carrier declaring **neither** half is refused at load -
each absence is a statement, both at once state nothing any command can act on.

#### The count goes up while the refusals go down

The census moves **192 → 193**, and that is not a slip. The requirement this ticket removes was never a
`raise` of its own: a carrier naming only `portainer:` fell into *"so no host is named"*, a refusal
written for a block that is present and incomplete. Nothing was deleted; a new one was added for the
carrier that says nothing. **Strictly fewer manifests are refused than before, and the number is one
higher** - which is the clearest demonstration this repository has yet produced that the count is a
tripwire against growth nobody noticed, and not a measure of how much a product may say.

No expression rule was added or removed; every carrier refusal is diagnosis.

#### What is not measured

The population is one. `carriers:` shipped in 0.16.0 and no other consumer has reached the section. The
asymmetry is a property of this code rather than of anybody's manifest, but the size of the want is a
single product, and that is written on the ticket too.

## 0.16.0

### The pipeline is derived from the command tree (si#267)

The generator **serialised**: a product wrote every job, every step and every `runs-on`, and the kernel
contributed a checkout and an interpreter. Measured across this family, two of seven repositories used it
at all; the other five hand-wrote between 47 and 283 lines each, and none of them is different from the
others for a reason anybody chose.

A step may now say where its steps come from instead of listing them:

```yaml
    steps:
      - derive: [build, test]
```

Every **leaf** of each named group that may run with nobody watching becomes a step, in the order the
manifest declares it. Leaves rather than aggregates: a GitHub job stops at its first red step, so
emitting `test all` would collapse four verdicts into one and lose the order its members were written in
- a reason this repository's own manifest had written down years before the derivation existed.

**The bit that makes it possible is `unattended:`, and it lives in the catalogue.** It asks one thing:
may a pipeline run this command with nobody at the keyboard? It is a fact about the *body* rather than
about a product - `test:walk` asks a person to answer each acceptance scenario, and it asks that of
everybody who imports the coordinate - so it is declared once, for all of them, which is the same
argument the coordinate space itself runs on.

The population was measured rather than judged: every catalogue body was walked transitively for a
construct that asks a person, and **one of forty-two** reaches any. That ratio is the case for deriving
at all; a kernel that had to be told about each command individually would be a template with holes.

**Three states, not two.** Leaving the key out means *nobody has said*, and a derivation may not guess:
read as false it drops a gate and the pipeline goes green for the wrong reason, read as true it puts a
command that wants a person on a runner. An undeclared leaf is named and refused. It is also the one
flag on a spec that is not coerced - every other is `bool(value)`, and `bool(None)` is `False`, which
would have destroyed the third state at the loader's own door.

#### A correction, and the rule it came from

The note filed on this ticket said a derived pipeline would **hang** on `test walk`. It would not:
`walk` checks for a terminal and refuses with a message. The repair is the same and the cost is
different - a red cross rather than a stuck job - and the difference is worth the correction, because a
red cross that means nothing is how people learn to stop reading them.

#### The refusal that was built and then removed

The first draft put `derive:` on the **job** and refused `steps:` beside it, since which one wins would
otherwise depend on read order. That refusal did not survive CLAUDE.md's own questions: a product wanting
the derived pipeline *plus* a Check Run reporter of its own was saying something the kernel could have
honoured, and what it would have done instead is write the whole file by hand - the work this ticket
exists to remove. So the rule was deleted rather than justified, by moving the derivation onto a step,
where a product places it among its own and the order stays the product's.

Four new refusals, all **diagnosis**; the census moves 188 → 192 with **no** new expression rule.

#### What this repository does with it, measured

Derived over simplon's own manifest, `[build, test]` yields ten steps. Its CI runs seven of them; the
three it adds are `build reference`, `build acceptance` and `build site`. All ten were run by hand on
this machine before the test was written - all ten exit 0 and leave the tree clean - so the derived
pipeline here is correct, not merely plausible.

simplon's own CI stays hand-written all the same, and the reason is in its manifest rather than in this
decision: its step order is argued there, chiefly that the prose gate goes **last** so a release section
still to be written cannot hide a red suite, and a derivation follows declaration order instead. That
difference is now held by a test rather than by anybody's memory: if the derivation starts emitting what
the CI runs, or the CI starts running what is derived, it says so.

### A runner is named by its KIND, and the kernel carries what follows from it (si#267)

Raised by the owner after moving this repository's CI to a self-hosted runner took a full day, and every
hour of it was spent rediscovering something another product in this family already knew:

> *Wenn man Simplon verwendet, dann sollte alles gleich sein. Das ist ja der Vorteil von Simplon.*

A product had to know, on its own, that `actions/setup-python` **never installs Python** — it unpacks
prebuilt archives, and its manifest carries Ubuntu 22.04/24.04/26.04 and RHEL 9/10 and nothing else; that
a **container job cannot be the thing that provisions docker**, because it needs docker on the runner in
order to start at all; and that `DELIVERY_DOCKER_BOOTSTRAP=1` exists. None of it was in the kernel. All of
it was in a comment in netctl's manifest, learned there once and here a second time.

`simplon.runners` carries it once, for everybody — the same answer the catalogue already gives to the
same question about commands. A job names a kind:

```yaml
    jobs:
      self-build:
        runner: { kind: self-hosted-debian, labels: ghr-8 }
```

| kind | `runs-on:` | `setup-python` | environment |
|---|---|---|---|
| `github-ubuntu` (the default) | `ubuntu-latest` | yes | — |
| `self-hosted-debian` | yours to name | **no** | `DELIVERY_DOCKER_BOOTSTRAP: "1"` |

**The label stays the product's.** `ghr-8` names one machine and no kernel can guess it, and
`[self-hosted, Linux, X64]` is not an answer — it describes every self-hosted Linux machine the account
will ever register, so the day a second one joins, the jobs are shared out with nothing saying so. A kind
carrying no label of its own refuses until the job names the machine.

What the kind buys is everything else. A `python:` pin on a kind that cannot honour it is refused **at
generation**, because a pin that cannot be honoured reads as a guarantee and is a wish. The kind's
environment is merged into the job's, and a variable the two set differently is refused rather than
resolved, with the escape named in the refusal. And the kind's one-line reason is written into the
generated file, so a reader who finds `runs-on: ghr-8` beside `DELIVERY_DOCKER_BOOTSTRAP: '1'` does not
have to find the kernel to learn why they belong together.

**Measured on this repository's own CI:** `simplon.yaml` now names the kind instead of spelling out the
three consequences, and the generated `ci.yml` is identical but for the line the kind added explaining
itself. Twelve manifest lines of hard-won comment became one declaration and a kernel table.

`runs-on:` is not deprecated and is not going to be — it is the whole of what a product needs when its
machine has nothing to teach anybody. Ten refusals join the census: eight diagnosis, and two expression
rules for saying a fact twice.

**The other half of si#267 is not in this release.** The ticket also asks whether the kernel should
*derive* a pipeline from the command tree. Measured against this repository's own manifest, a plain
derivation over the leaves of `build` and `test` would emit `test walk` — the acceptance walk, which waits
for a person — so it would produce a pipeline that hangs rather than one that works from the start. What
is missing is one bit the tree does not carry: whether a command can run with nobody watching. That is a
decision, not an oversight, and it is recorded on the ticket.


### `runs-on:` keeps its type, so a list of labels stays a list (si#266)

Filed by `secure-windows-images`, whose Windows template build needs one specific machine with VMware
Workstation while its unit gates want any Linux runner — so `[self-hosted, windows, vmware]` is the
natural thing to write, and it was exactly the input that broke.

`_job` coerced the value with `str()`:

```text
runs-on: [self-hosted, windows, vmware]   ->   runs-on: '[''self-hosted'', ''windows'', ''vmware'']'
```

Valid YAML, valid GitHub syntax, and it selects a runner whose single label is that literal text. Nothing
refuses it and nothing warns: the workflow generates, commits, reviews and runs, and the job then waits
for a runner that cannot exist. `str()` on a value whose **type** carries meaning is the same defect
`context.section` was given a `blame` for.

The rendering half needed no work at all — `_scalar` delegates to `yaml.safe_dump` in flow style rather
than guessing, so a tuple was always going to come out as `[self-hosted, windows, vmware]`. All that was
missing was letting the value through intact.

All three of GitHub's shapes are now carried: a label, a list of labels, and the `group:`/`labels:`
mapping. The mapping is accepted rather than refused deliberately — refusing a shape the platform
documents would be an expression rule bought for nothing, since the renderer already handles it. What is
refused is a value GitHub has no reading for in any shape — a number, a bool, a list with something other
than a label in it — which is diagnosis, and two entries the census now carries.

### A command that succeeded and said nothing has not answered (si#274)

Two unrelated tests failed on the self-hosted runner within one hour, both green on a re-run of the same
commit and both green on every developer machine. They look like two flakes. They are one defect: **in
each, a `git` command exited 0 and printed nothing, and the nothing was used as an answer.**

```python
found = Path(toplevel.out.strip())            # image.py, from `rev-parse --show-toplevel`
if found.resolve() != Path(root).resolve():
```

`Path("")` **is** `PosixPath('.')`, and `.resolve()` is the working directory — so an empty answer became
"the current directory", which is never the product root, so `provenance` reported the tree as living
inside somebody else's checkout and returned nothing. The warning said it out loud without anyone
noticing: *"the nearest one is `.`"*. The image would then have been built with no `VERSION`/`REVISION`
**and the run would have stayed green**; it is only visible because a test asks.

The second: `tickets_of` reads the commits a web merge brought in and falls back to the merge subject when
they name nothing. An empty read is indistinguishable from "they named nothing", so a merge whose author
had written si#92 was reported as {94} — the pull request's own number. A release note about the wrong
number, green.

**`Result.answered` is the seam.** `ok` asks whether the command succeeded; `answered` asks whether it
said anything, and a caller that goes on to use `out` as a value needs the second question. Three places
ask it now:

* `rev-parse --show-toplevel`, where an empty answer blames the tool instead of the tree;
* `describe` and `rev-parse HEAD`, which had never been seen to fire — an empty `describe` would stamp
  `VERSION=""`, a label that is present, empty and wrong, which a reader cannot tell from a build that
  declined to say;
* the `<sha>^1..<sha>^2` read, which has an answer **by construction**: the merge exists, so its second
  parent brought at least one commit.

It is a per-call question and not a rule, deliberately. `log --merges` over a range carrying none
legitimately prints nothing, and so does `git tag` in a checkout with no tags — refusing those would turn
two ordinary states into a broken tool.

**Why git answered nothing is still open.** It has only been seen on one machine, where every push starts two
workflow runs seconds apart on the same host — but one of the two failures had no concurrent job, so shared
state cannot be the whole of it. That half needs the runner, and it is si#277. This half converts a
wrong answer into a loud one, which is the difference between a defect that costs a re-run and one that
ships an unlabelled image.


### A repaint with no screen is an ordinary moment, not a missing widget (si#265)

`test_a_resumed_walk_asks_only_the_steps_nobody_answered` failed on one run of a commit and passed on two
others of the **same** commit, with nothing in that commit touching the TUI:

```text
textual.css.query.NoMatches: No nodes match '#status' on Screen(id='_default')
```

A check that gives two verdicts on one commit is not measuring its subject — it is measuring how the
scheduler happened to interleave. That is si#261's fault one layer along: there the verdict was decided by
who started the run, here by when a frame finished. And the expensive half is not the red cross; it is
that every red run of this kind teaches whoever sees it that a red CI might mean nothing.

`_repaint_status` looked the bar up on every call — and it has three callers, two of which are clocks: a
once-a-second `set_interval` and the worker thread's handovers. Both reach it in moments the app did not
choose, including the two stretches where there is no screen at all: before `on_mount`, and after the app
has been torn down, which is where `run_test()` found it.

**The repair is not `except NoMatches: pass`.** That swallows the other case too — a mounted screen that
really has no status line — and trades a loud flake for a silent one. The two states get different code:

* the bar is found **once**, in `on_mount`, where `compose` has just yielded it, so a screen without one
  raises there naming the selector;
* every later repaint writes to the widget that lookup found, and when there is no screen the reference is
  `None` and there is simply nothing to repaint.

`on_unmount` drops the reference rather than letting a late tick write into a detached widget — that write
raises nothing and changes nothing, which is exactly the silent half of the pair this ticket is about.

Four checks, three of them seen red against the old shape, and the once-flaky file run five times over.

### The notes guard could only ever fail after the merge, and asked for the wrong spelling (si#270)

Two defects in one gate, found because `main` went red on three consecutive merges and none of them had
broken anything. Measured over the last 40 pushes to `main`: **6 red, and 5 of the 6 were this gate** —
each for a different number, so nothing accumulated and every repair looked like a one-off.

**It could not fail on the branch.** `merges_in` walks `git log --merges`, and a branch's own commits are
not merges, so on a `pull_request` run they sat inside the range unread. A pull request's ticket entered
the range the instant a merge commit for it existed and not one second earlier — which is why si#263 and
si#264's notes were written from si#261's branch, and si#261's from #262's, and why a docs repair ended
up inside a chore about a runner.

The information was there the whole time, and the module already knew how to read it: `tickets_of` reads
`^1..^2` for exactly this. Measured over every merge since v0.12.0 — **36 of 41: the number the gate
demands is already named in a commit subject on the branch, before any merge commit exists.** Those 36
now fail where they cost a push. `branch_tickets` reads two parents of GitHub's own merge and of nothing
else, so a released range and an authored merge are the populations they always were.

**And it asked for a ticket that does not exist.** When a merge's commits name no number, the gate fell
back to the subject GitHub composed — `Merge pull request #262 from …` — and demanded a section naming
`si#262`. On GitHub a number is an issue or a pull request and never both, so a heading `(si#262)` sends
its reader to a merge rather than to the reason for it. Measured over the whole page: **14 of 109 section
headings name a pull request rather than a ticket**, one of them headed *"The release guard asked for
notes about pull requests"*. si#103 repaired the half that reads one level down and left the fallback
standing.

The demand has not weakened — the merge is work the release carries and still has to be described. Only
the spelling asked for is true now:

```text
ERR the v0.16.0 section names 7 of the 8 changes merged into v0.15.0..HEAD; missing: #262 (pull request).
    A `#N` there is a PULL REQUEST and not a ticket - write it in that spelling, because `si#N` would
    assert an issue of that number and there is none
```

The fourteen headings already on the page are left as they are. Rewriting them would mean inventing
tickets that were never filed, and a release note is a record of what happened.

### The CI job runs on a self-hosted runner (#262)

Named `#262` and not `si#262` because there was no ticket: this is the first change judged under the rule
above, and it is a pull request. `ci.yml`'s job moves to `ghr-8`, addressed by a label of its own rather
than by `[self-hosted, Linux, X64]`, which would describe any self-hosted Linux machine this account ever
registers. `release.yml` stays on `ubuntu-latest` — it publishes to PyPI and GHCR and moving it is a trust
decision, not a chore.

**No `python:`.** `actions/setup-python` never installs Python; it unpacks prebuilt archives, and its
manifest carries Ubuntu 22.04/24.04/26.04 and RHEL 9/10 and nothing else. This runner is Debian, so no pin
could have been honoured. Stated rather than buried: nothing now says which Python version CI tests on,
and a pin that cannot be honoured is worse than none. `DELIVERY_DOCKER_BOOTSTRAP=1` opts into the shape
`simplon.docker` was written for, because a container job needs docker on the runner in order to start
and so cannot be the thing that puts it there.

### Five checks that reported who started the run, not what the code did (si#261)

Three checks in `tests/test_tasks_docs.py` had been red on every developer machine that runs as root and
green on `ubuntu-latest`, and the difference was carried from session to session as a footnote
("pre-existing, root-bound"). Moving CI to a self-hosted runner made the footnote a failure.

Two facts were arriving ambiently: `docker.user_args` reads `os.getuid()`, and `_unwritable` asks
`os.access(..., W_OK)`, which answers **yes** to root whatever the mode says. So `assert "0:0" not in argv`
was really `assert os.getuid() != 0` — an assertion about the machine wearing the costume of one about the
code, which no amount of correct behaviour could make pass.

**It was five checks, not three, and the second pair is the worse half.** Two more *passed* as root for
the wrong reason, and that only showed when this file was finally run as a normal user:
`test_render_falls_back_to_root_*` expect `--user 0:0`, and as root the fallback never fired — `os.access`
had called the blocked tree writable — so `0:0` came out because the *caller* was root. The assertion was
right and the path to it was not. A check that is red tells you something; a check that is green for a
reason nobody intended tells you nothing and looks fine.

`_as(monkeypatch, uid, gid, unwritable=[...])` now pins both facts per test and delegates to the real
`os.access` for every path it was not given, so the pin is a statement about those paths rather than a
second, cruder filesystem underneath. `conftest.py` already does exactly this for two other ambient facts.

The point is not that they pass as root. It is that both cases became assertable on either machine, which
made two checks possible that could not be written before: a caller who **is** root gets a container that
runs as root, and the warning names the caller the render decided on rather than whoever started the
suite. Measured on both identities — 21 passed as root and 21 as `nobody`; broken deliberately, the same
four failed under each.

### A docker that is present and cannot be run is a third state (si#263)

Found by moving this repository's own CI to a self-hosted runner. On that machine a file named `docker`
sits on `PATH` that `shutil.which` accepts — it checks the permission bits, and they are set — and that
cannot be executed: `PermissionError: [Errno 13] Permission denied: 'docker'`, the signature of a binary
on a `noexec` mount.

**`ensure_docker` came apart in a traceback.** `_daemon_reachable()` probed with a bare
`run(["docker", "version"]).ok`, so the error propagated out of the one function in that module whose
entire stated purpose is to *die naming the fixes* — naming none of them. A third state that crashes the
function whose job is to classify states is this project's recurring defect wearing the module's own
clothes. It answers "not reachable" now, and `ensure_docker` says the rest out loud as it always meant to.

It is written against `OSError` rather than `PermissionError`: a wrong-architecture binary and a broken
interpreter reach the same place, and pinning the one subclass that happened to be measured would be a
guard fitted to the accident.

**Three e2e suites carried the same guard, word for word**, whose job is to decide whether to *skip* — and
which failed at import instead, taking every test in the file with it. It lives once in `conftest.py` now.

*Absent* and *present but unusable* are the same answer to "can I run a container". They are not the same
answer to "is something wrong with this machine", which is why the kernel still says so.

### `support ci-privileges` is placed, because simplon now provisions a CI host (si#264)

The command has existed since si#92 and was declared in the catalogue and placed **nowhere** — it grants
`NOPASSWD: ALL` and a docker group, which is *"a change nobody wants appearing in a CLI they did not ask
for it in"*. A product that provisions CI hosts places it deliberately.

Simplon now does, so it places it:

```text
$ ./simplon.sh support ci-privileges nosuchuser
ERR  no such user on this host: 'nosuchuser' - nothing was written
```

**It does not fix a runner that executes as root**, and the placement says so where a reader will find it,
because the two look like one problem. For root a docker *group* is not the obstacle. The order is: a
normal user first, then these privileges, then a service restart — a group is inherited at process start,
and the command deliberately does not know what the service is called.

### A carrier says what runs on it, instead of the kernel deciding (si#258)

The ticket asked whether a **hypervisor** is a carrier. The answer is no - an ESXi host that an artefact
is imported into, asserted against and torn down is a test target, not what an environment is *realised
on*, which is what `carriers:` means. What the ticket found on the way there is the part worth fixing.

**`portainer:` was required on every carrier**, so *carrier* and *Portainer host* were the same word - and
`deploy carrier` proved it by running an apt -> Docker -> Portainer playbook at the end of every run with
no branch in it. A product that wanted a machine got a workload it had never asked for, and on a machine
without `apt`, a red run rather than a useless one.

A carrier may now declare `proxmox:` alone. `deploy carrier` then stops when the machine exists and
reports that as its own outcome:

```text
OK  carrier 'lab' exists on pve-2 and nothing was installed on it - it declares no `portainer:`,
    so what runs on it is this product's own to deploy
```

Created-and-not-configured is a third outcome beside created-and-configured and failed, and it is said
rather than inferred from a log that stops early. `backend: portainer` pointed at such a carrier is
refused by name, and the admin-password check - which exists so a Portainer cannot lock itself - is no
longer asked of a carrier that has no Portainer to lock.

**It cost no manifest anything.** Measured over the GitHub API: not one repository in this family
declares a `carriers:` section, this kernel's own included.

### The kernel stopped guessing where your tree is (si#250)

The kernel *generates* against two facts about a product's directories, and it had never stated either.
Now the product says them:

```yaml
layout:
  build_root: kernel      # default: "" - the product root
  tests: tests            # default: tests
```

**The trap it removes cost a real adoption.** The Java profile scaffolds `gradle assemble`, and
`toolchain:run` writes `-v <product root>:<workdir> -w <workdir>` - so `workdir:` is the path the tree is
*mounted* at, not a path inside it. A product whose Gradle root was one directory down got a command that
looked right and built the wrong thing, and naming the subdirectory in `workdir:` does not fix it: that
relocates the whole tree instead of descending into it. `build_root:` descends, and the mount stays the
product root, which a build that walks up to find its fixtures needs:

```text
without layout:            -v /home/dev/firn:/work -w /work        gradle assemble
build_root: kernel         -v /home/dev/firn:/work -w /work/kernel gradle assemble
```

**`tests:` replaces two defaults that were layout statements made in passing** - `tests/reports` in the
suite taxonomy and `tests/acceptance` as a task's parameter default. Both now come from the section, and
both answer the same thing they always did for a manifest that says nothing.

**One spelling was chosen: `tests`.** Both were in live use - three products and the kernel's own ignore
block at `tests/`, netctl's root at `test/` - and nothing had ever decided. netctl is not refused; it says
so in one line instead of working around it per command.

**Nothing here rules on a tree, and that is a measurement rather than a preference.** Across this family,
six products have six layouts: one is an Eclipse plugin tree, one has no `src/` at all. A kernel that
stated one layout and held products to it would refuse five of the six, and two could not comply. So the
section lets a product *say* what the kernel was guessing.

**`simplon init` now writes a `tests/` directory with a README in it**, saying what belongs there and how
to move it - which is the file the product that filed this ticket had written by hand. A directory with a
README beats a convention nobody reads. Eleven scaffolded files instead of ten.

### The values a deployment must be given (si#5)

`required:` names the variables a deployment is handed, and every one of them must have a value. They are
read out of the environment the deploy command runs in, on *every* deployment.

```yaml
  prod:
    backend: portainer
    stack: bc-prod
    required:                 # must have a value, or the deployment stops
      - COCKPIT_DATA_DIR
      - BACKUP_DIR
      - HTTP_BIND
    optional:                 # travels when set, absent when not
      - SMALLINVOICE_CLIENT_SECRET
      - APP_TITLE
```

**Why not once into Portainer, by hand.** Portainer stores the stack's environment either way. The only
question is whether its copy is an *image* that every deployment refreshes or an *original* that nobody
does - and two masters of one set of values drift, after which the instance runs on values written down
nowhere. The consuming product put it that way, and it is the better formulation of a rule this kernel
already had: a manifest names a variable, never a value.

**An empty value fails the deployment**, and this is the one place a consumer asked for *more* strictness
than was offered. Their document writes `${COCKPIT_DATA_DIR:-${HOME}/.biz-cockpit}:/data`. A missing value
does not make compose fail - it falls back, and the bind mount lands in the *carrier's* `/root` instead of
`/srv/biz-cockpit/prod`. The container writes happily, the deployment is green, and the database sits
outside everything their `backup` knows about. An instance that runs and is not backed up is this
project's recurring defect exactly: green because nobody looks.

Every missing value is named at once. Repairing eight variables one run at a time is the kernel's work
handed to an operator:

```text
environment 'prod' requires 3 value(s) and 1 of them is not set: BACKUP_DIR. They are exported where the
deploy command runs; a value that is missing would let the deployed document fall back to its own
default, which is how an instance ends up running somewhere nobody is looking
```

**There are two lists because "travels" and "may not be empty" are two statements**, and the first form
had quietly made them one. It took a real product to show it: theirs writes
`${SMALLINVOICE_CLIENT_SECRET:-}`, where *empty means "not connected"* and the integration is deliberately
optional. In `required:` that product becomes uninstallable without a Smallinvoice account - undoing the
very ticket that made the integration optional. In neither list the secret never reaches the stack, so the
integration is not optional but impossible. An `optional:` name with no value is left **out** of the
payload rather than sent as an empty string: to a document writing `${X:-}` those are the same today, and
the day they differ the kernel would have chosen for it. A name in both lists is refused rather than
ranked.

**The lists are named after what they enforce, not after what they hold** - the consumer's request, and the
right one: the rule is "this variable must have a value", which is a statement about obligation and not
about a datatype. A secret can join the same list without it being renamed.

**`SIMPLON_VERSION` may not be in it.** The kernel sets it from the version being deployed, and a second
answer to that question would make `--version` mean whatever happened to be exported - with nothing
printing which of the two had been used. That refusal is counted as an **expression rule** rather than
diagnosis, because the honest answer to the sorting question is that the refused manifest would have
deployed perfectly well; the exported value would simply have been ignored.

### `backend: portainer` deploys, and the 200 that did not mean deployed (si#5)

A product writes four lines and the kernel deploys it - no backend class, no registration. The chain
under it was already the kernel's: `deploy carrier` builds the Portainer, `carriers:` describes it,
`environments:` points at it. What was missing was the far end.

```yaml
environments:
  prod:
    backend: portainer
    carrier: hausportainer
    stack: myctl-prod
    repository:
      url: github.com/you/myctl
      compose: deploy/docker-compose.yml
      credential_from: GIT      # a PREFIX; omit it for a public repository
```

**Portainer clones the repository itself**, rather than being handed a compose document somebody's
orchestrator assembled. What ran is then a commit, and the stack can be redeployed from Portainer with no
orchestrator running at all. Creating and redeploying are two different calls with different bodies, and
the second deliberately re-sends none of the description: Portainer already holds it, and sending it twice
would put a second copy of it where nothing compares it with the manifest.

**The credential travels with every deployment and is never stored.** So a stack somebody opens in the
Portainer UI carries no usable read access to your source.

**The find, and it was found by driving the real API rather than a double.** `POST .../repository` answers
`200` for *accepting* the stack, not for running it. A repository whose compose file does not exist is
accepted with a 200 and then fails - and the first draft of this returned "created" and would have exited
`0` over a deployment that pulled nothing. That is the defect this project hunts, one seam before the
operator. The deployment is now read back until Portainer stops working on it, and three outcomes are told
apart rather than folded into two:

```text
stack myctl-prod was created from github.com/you/myctl (main), and Portainer could not bring it up:
failed to deploy a stack: failed to create compose project: failed to load the compose file :
open /data/compose/7/docker-compose.yml: no such file or directory
```

Still deploying when the wait runs out is the third, and it is neither of the others: a slow image pull is
not a failure, and an operator told the wait ended knows to look rather than to deploy again. The status
numbers behind that are measured, not read off a document - a stack sat in "deploying" for roughly twenty
seconds while one image pulled, and came up afterwards.

**`SIMPLON_VERSION` is what reaches the stack**, so `deploy up --version 1.4.0` deploys 1.4.0 rather than
whatever the compose document happened to name. It is one variable and it is the kernel's own; passing a
*product's* environment values through is a slice of its own. `local` is refused: Portainer clones, and
there is nothing on this machine for it to clone.

**Two smaller things the measurement forced.** `repository:` is a block rather than the bare URL the
vocabulary shipped with, because the first real consumer's compose document is not at the repository root
and a string cannot say so - widened before the vocabulary was ever released, so no manifest had to be
migrated. And `portainer:` took an `insecure:` of its own: Portainer generates its own certificate on
first start, so a carrier the kernel had just built was unreachable without it.

### The carrier's Portainer is usable when the command finishes (si#5)

Two gaps, both measured against a real carrier the day after it was built, and both of which left
`deploy carrier` delivering something nobody could use.

**A Portainer with no admin account locks itself after five minutes.**

```text
the Portainer instance timed out for security purposes, to re-enable your Portainer instance,
you will need to restart Portainer
```

`/api/users/admin/init` then answers 403, because 2.45 wants a setup token it prints into its own log.
Parsing a log for a token is fragile; starting Portainer already initialised is not. It is started with
`--admin-password-file` now, and `/api/users/admin/check` answers 204 from the first second.

The password is read from the environment off the same prefix the carrier's `url_from:` names -
`url_from: PORTAINER` means `PORTAINER_PASSWORD`. **It is required**, and short ones are refused before
anything runs: Portainer will not start on fewer than twelve characters, and one that never starts never
initialises.

**A fresh Portainer manages nothing.** `GET /api/endpoints` comes back empty while a carrier declares
`endpoint: 1` - so that number was a promise nobody kept, and the first stack deployment would have
failed against an environment that did not exist. The local Docker environment is created now, once.

**A carrier built before this release is repaired rather than left alone.** A play that acted only on a
*missing* container would leave every existing Portainer locked forever. This one notices how the
container was started and rebuilds it - driven by putting the trap back by hand and watching the command
take it down and replace it.

**Nothing to do** beyond exporting the password before the next `deploy carrier`.

### `deploy carrier` makes the thing an environment stands on (si#5)

The second slice: the vocabulary of 0.16.0's first entry now has a command behind it. One `deploy
carrier` reads the `carriers:` section an environment points at, makes the machine on Proxmox, and puts
Portainer on it.

```text
$ ./myctl.sh prod deploy carrier
==> carrier 'hausportainer' for environment 'prod' on pve-2 (lxc)
    ...
    "msg": "Portainer 2.45.0 on 10.0.0.124:9443"
```

**Two tools, each in a pinned container, each doing the half it is good at.** Pulumi describes a goal and
keeps state; Ansible describes steps and keeps none. Neither is installed on your machine - the same
arrangement `docs:render` uses.

**It is its own command and not a preamble to `deploy up`**: two verbs, two verdicts. And it sits under
`deploy` rather than `support`, because setting a carrier up needs the environment and `deploy` is
already environment-first.

**Run it twice.** Measured on a real cluster: `3 unchanged` from Pulumi, `changed=0` from Ansible, one
container on the machine.

### Three facts in it that each cost a measurement

Worth reading before you change any of them, because each is a line that looks like tidying up.

**`nesting` and not `keyctl`.** The design this came from named both as preconditions for Docker in an
unprivileged container. Proxmox refuses every feature flag except `nesting` to an **API token** - HTTP
403, *"only allowed for root@pam"* - even a root token made with `--privsep 0`. And Docker does not need
it: Debian 13, kernel 7.0, overlay2, cgroup v2, `docker run hello-world` green with nesting alone.

**A public key and never a password.** Pulumi encrypts only values that are *marked* secret. The provider
marks its own `apiToken` and `password`; the container resource marks nothing. So a container created
with a root password would put that password in clear text into the state file - which is the file you
are asked to commit. Measured on a real run: the API token appears **zero** times in clear, the public
key once, which is correct because it is public.

**Your carrier's storage is checked before anything runs.** `/nodes/<node>/storage` lists storages the
node cannot actually use - one defined for a *different* node comes back with `enabled: 0, active: 0`.
Creating a container on it fails with an HTTP 500 three minutes in. The kernel asks first, and tells you
which storages that node really offers for containers.

**Nothing to do.** A product that declares no `carriers:` section has no new command and no new
requirement.

### An environment can say what it stands on (si#5)

The first slice of the deployment-provider work, and it is the vocabulary rather than a provider. A new
`carriers:` section names what an environment is realised on; environments point at it:

```yaml
carriers:
  hausportainer:
    proxmox: { node: pve1, kind: lxc }
    portainer: { url_from: PORTAINER, endpoint: 1 }

environments:
  test: { backend: portainer, carrier: hausportainer, stack: myctl-test, repository: github.com/you/myctl }
  prod: { backend: portainer, carrier: hausportainer, stack: myctl-prod, repository: github.com/you/myctl }
```

**One carrier, many environments** - which is the shape both waiting consumers described: a Portainer
serves several applications and, on one instance, several environments. Writing the chain into each
environment instead would put the carrier in the file two or three times, and two environments on the
same Portainer could drift apart with nothing comparing them.

**No secret may be written there, and the section has no field for one.** `url_from: PORTAINER` names the
prefix; the URL and the token are read from `PORTAINER_URL` and `PORTAINER_TOKEN`. A key the section does
not take is **refused rather than ignored** - because a parser that skipped what it did not recognise
would let a `token: ghp_...` sit quietly in a committed file, which has happened once in this family
already. That one refusal is counted as an **expression rule**: a manifest carrying a stray `token:`
would have worked, so refusing it costs flexibility and is billed as such.

**Nothing to do.** Every field defaults to empty and an absent `carriers:` section is not a refusal - the
six products this kernel can reach declare `backend: local` and nothing else, and none of them has a line
to change.

### The kernel renders a report of its own suite (si#248)

The catalogue has carried `test:report` since long before this release, `with-what/test-levels.md`
describes the Allure report at length - and `simplon.yaml` placed none of it. Measured on 2026-09-14:
`test:gate`, `test:accept`, `test:report` and `docs:acceptance`, all offered, none placed. The two
workflows ran the suite, the type gate, the staleness gate, the wheel, the image and the notes guard, and
rendered nothing.

That is the shape si#8 found in the type gate: a capability shipped to every other product and never
adopted at home. It is adopted now, in both workflows, with the archive uploaded as a run artefact:

```yaml
suites:
  gates:
    - name: unit
      command: test suite
      results: clear
      results_from: tests/allure-results
  report:
    merge: [tests/allure-results]
```

**A `command:` gate, not a `suite:` one**, because this suite runs from inside `tests/` so its conftest
applies - si#106's kind exists exactly so a product keeps the runner it has.

**The report is a CI artefact and not a page on this site**, which was a decision rather than a default:
a published report is the last green run frozen in public, including while `main` is red.

**And both steps carry `if: always()`.** A GitHub job stops at its first failed step, so without it the
archive would exist for exactly the runs nobody needs it for.

### What the first draft shipped, and the one line that fixed it

Worth reading if you adopt this, because the failure is silent. The first draft declared only the gate's
`results_from:` and ran `test suite` then `test report` - which is what both workflows do. The report
step arrives there with no gate run behind it, so it merged nothing, rendered a **2.5 MB Allure archive
of zero tests**, and printed `OK` beside it.

`report: merge:` is the line that was missing. `results_from:` is merged when the KERNEL runs that gate;
`merge:` is what a standalone report step reads. Declaring both is not redundancy - the two routes to the
archive are real, and a product may take either.

**Nothing to do.** A product that declares no `suites:` section is unaffected, and `simplon[report]` is
an optional extra: nothing is added to what a consumer must install.

## 0.15.0

### The notes were written before the tag, and had to name themselves (si#246)

The [release procedure](../../how/releasing/) says the notes go in before the tag, because the tag points
at a tree that already carries them. This time they went in as a pull request of their own, after the
work they describe had already merged - and `test:release-notes` immediately refused the section it had
passed a minute earlier:

```text
ERR the v0.15.0 section names 2 of the 3 tickets merged into v0.14.0..HEAD; missing: si#246
```

**The gate was right and the commit was wrong.** A merge GitHub's button composed is read one level down,
at the commits it brought in - precisely so that a notes PR cannot name itself. That commit's subject
named no ticket at all, so the only number left was the pull request's own, and the rule fell back to it.

**The fallback stays, and that is measured rather than assumed.** Removing it would silently excuse
fourteen merges in older ranges whose only ticket source is their pull request's number - #1, #7, #9,
#10, #11, #25, #36, #72, #73, #84, #95, #96, #195 and #207 - and two of those are already section
headings on this page, for exactly this reason. A rule that drops work from the record to make a present
run pass is the opposite of what this gate is for.

So the section names it, the way 0.13.0 names si#195 and si#207. What it costs a reader is one heading;
what it buys is that no change went out undescribed - which is the whole claim the page makes.

**Nothing to do.**

### The API contract, in the Python and the Java profile (si#240)

`support toolchain python` and `support toolchain java` now write a `spec` command as well. An OpenAPI
document is a **build** output, so it is scaffolded like every other language command rather than given a
catalogue coordinate:

```yaml
build:
  commands:
    spec:
      task: "toolchain:run"
      with:
        image: python:3.12
        workdir: /src
        network: none
        argv:
        - python
        - -c
        - |
          import importlib, json, pathlib, sys
          module, _, attribute = sys.argv[1].partition(":")
          target = getattr(importlib.import_module(module), attribute)
          app = target if hasattr(target, "openapi") else target()
          pathlib.Path(sys.argv[2]).write_text(json.dumps(app.openapi(), indent=2) + "\n")
        - app.main:create_app
        - api/rest/openapi.json
```

Two positional arguments and both are yours: the app - spelled the way uvicorn spells it - and where the
contract is committed. A factory and a module-level app object both work.

**The two languages do not cost the same, and the profile says which.** The Python export calls
`app.openapi()` on an app in memory and runs with `network: none`. The Java entry is
`gradle generateOpenApiDocs`, and the `springdoc-openapi` Gradle plugin **starts your application**,
reads `/v3/api-docs` and stops it again - so it needs the network, and the document it writes carries
`"servers": [{"url": "http://localhost:8080"}]`, because that is where it was read from.

**Without the prerequisite, each goes red rather than quiet.** A Java tree with no plugin answers
`Task 'generateOpenApiDocs' not found`, BUILD FAILED, rc 1; a Python export pointed at the wrong module
exits 1 and **writes no file at all**, so a broken export can never hand the staleness gate a
half-written contract to report as a stale one.

**Then commit it and let `test:generated` rule on it** - the same section, the same gate, the same six
lines as for a shell completion:

```yaml
generated:
  contract: { path: api/rest/openapi.json, by: build spec }
```

**Nothing to do.** A product that does not run `support toolchain` again keeps the commands it has.

### Why there is no Maven task and no PyPI task (si#234)

The catalogue publishes a .NET package and a C++ one and nothing for Python or Java, which reads as a gap.
It was measured over the six products that install this kernel - their manifests, their build files and
all fifteen of their CI workflows - and **not one of them publishes a language package**: no wheel, no
jar, no nupkg, no Conan package. The two tasks that do exist are placed by nobody.

**The parity was already there, in the direction nobody was looking.** Every product publishes through
`release:image`, `release:artifact` or `release:asset`, and none of the three knows what language built
what it moves. The asymmetry runs the other way: two languages have two *extra* tasks nothing uses.

The reasoning is now on the site rather than in a ticket:
[Handing a package over](../../what/handing-a-package-over/#why-the-maven-and-pypi-commands-came-late).

**Nothing to do.** No coordinate was added or removed.

### Scaffolded commands keep their line breaks

A multi-line value used to be written into your manifest as a folded single-quoted scalar - one blank
line between every program line. It is a literal `|` block now. Nothing that was scaffolded before this
release can move: the export program above is the first multi-line value the profile table has ever had.

## 0.14.0

### One contract, two languages (si#239)

A new chapter: [One contract, two languages](../../what/one-contract-two-products/). A product whose
interface has two sides - a Python service and a Java client over one `.proto` - driven from a single
launcher.

```text
$ ./greeter.sh build proto     ->  both stub sets, as one plan with two steps
$ ./greeter.sh test wire       ->  REPLY: hello the java client, from the python service
```

**Nothing in it was run by hand.** The service is a container and so is the client, and both are started
by the command rather than by the reader - this repository's own rule about CI steps, applied to a
documentation page: a step that exists only in a transcript cannot be run by the person reading it.

**The first draft needed two products and had to end by admitting a gap**: the `.proto` was copied into
both trees, one contract and two files with nothing keeping them equal - the second-source shape removed
everywhere else in this repository. One launcher over one tree removes it rather than describing it, and
the chapter says so where the admission used to be.

It also records what the scaffolder does here: a second language **keeps** the first one's `proto`
command, because scaffolding never overwrites. One tree with two languages therefore declares
`proto-python` and `proto-java` itself and plans them under one `proto` - so what a person types stays
one command however many languages the contract has.

**Nothing to do.**

### gRPC and Protobuf, in all four toolchains (si#238)

`support toolchain <language>` now writes a `proto` command too, in every one of the four profiles:

```yaml
build:
  commands:
    proto:
      task: "toolchain:run"
      with:
        image: namely/protoc-all:1.51_2
        workdir: /defs
        argv: ["-d", "proto", "-l", "python", "-o", "build/proto/python"]
```

**No new catalogue coordinate.** gRPC arrives the way every other language tool here arrives - as a
ready-made command the scaffolder splices into your manifest, which you then own. That was the decision
and it is why none of the counted guards moved: a coordinate would have turned about twenty of them red,
and this needed none.

**One image serves all four languages, measured rather than assumed.** `namely/protoc-all` generated real
stubs for each from one `.proto`: `greeter_pb2.py` + `greeter_pb2_grpc.py`, `GreeterOuterClass.java` +
`GreeterGrpc.java`, `greeter.pb.h/.cc` + `greeter.grpc.pb.h/.cc`, `Greeter.cs` + `GreeterGrpc.cs`. The
four profiles name that image with a different `-l`.

**It is the first command that brings its own image**, because a language SDK carries neither `protoc`
nor its plugin. That needed no change: the scaffolder has always written `{"image": profile, **body}`, so
a body that names an image wins. The capability was there and unused, and `test_profiles` now proves the
override through the real toolchain gate instead of by reading the table.

**Stubs go to `build/proto/`, regenerated every run.** Generated code is not source: nothing in the tree
can go stale, no diff ever shows generated lines, and `depends_on` can plan generation before the build.

Two questions were deliberately left: whether `.proto` files should be named in a manifest section rather
than found under `proto/` by convention, and whether a breaking-change check becomes a `test` half. Both
are cheaper to answer against a product that has placed this than in the abstract.

**Nothing to do.** A product that has already scaffolded keeps its commands untouched - the scaffolder
never overwrites - and gets `proto` by running `support toolchain <language>` again.

### A committed generated file has to be what its command produces (si#240)

`./myctl.sh test generated` regenerates every file a `generated:` section declares and fails if what came
out is not what was committed, naming the file and the command that refreshes it.

```yaml
generated:
  completion: { path: deploy/completions/myctl.bash, by: support completion }
  reference:  { path: docs/site/content/with-what/commands.md, by: docs reference }
```

**The question had been invented twice already, and it has drawn blood here.** biz-cockpit wrote
`verify_spec` over its OpenAPI contract and called it its CI staleness gate; this repository wrote
`test_own_completion.py` over its shell completion. And `6ddecaf` is the gap between them: a command was
added to `simplon.yaml` without regenerating the completion, and `main` stood red - with an uncompletable
command - until somebody noticed.

**The obvious implementation had this repository's own recurring defect in it.** `git diff --exit-code`
over a path git does not track exits **0**, so an artefact that was never committed at all - the mistake
in its most complete form - would have passed green. Every entry is checked for being tracked first. The
same shape one step later is why the regenerating command's exit code is read: a command that could not
run leaves the file alone, the diff is empty, and "regenerated and matched" would be indistinguishable
from "did not regenerate".

**Where this came from, and what is deliberately not in it.** The ticket asked for REST/OpenAPI support.
Reading the one product that does it showed two halves: an export that is three lines of the product's
own app factory in a container, and a verify that is not product-specific at all. Only the second is
here. A scaffolded `spec` command would have to guess an argv - biz-cockpit's runs its own factory
against a temp database - and a starting point nobody runs is worse than none.

**simplon rules on itself**, and the gate is proved against the run that caused it. `simplon.yaml`
declares the two files this repository really commits - the shell completion and `ci.yml`, both carrying
*"GENERATED ... do not edit"* at the top, a promise nothing checked until now. `0794e24` changed the
manifest by twenty lines and touched no completion; `git show --name-only` on it lists one file. The
gate, running in CI on that push, would have been red on the spot.

It also caught a mistake while being wired up, which is the sort of thing it is for: the first draft of
the section said `by: release workflows` and the command is `support workflows`. A wrong `by:` regenerates
nothing and would report freshness - except that the gate reads the command's return code, so it said so.

**Nothing to do.** A product that declares no `generated:` section is unaffected.

### The deploy family, and the rib that is no longer empty (si#235)

`deploy` was the one group of the six the catalogue contributed nothing to. It now offers two tasks, and
they are the same for every product:

```text
./myctl.sh prod deploy up --version 1.4.0
./myctl.sh prod deploy down --version 1.4.0
```

**One shape, and the axis is what the product IS.** A `deploy: kind:` says `client` or `server`. A CLIENT
application is installed into a directory on this machine, one directory per version, so a rollback is a
second `up` rather than a re-fetch. A SERVER is brought up on a target through the backend the product
registers - `simplon.backend` has always been the seam for that and gained only a REGISTRATION, because a
catalogue task is called with manifest-pinned parameters and cannot be handed a registry as an argument.

**Out of scope, said once so nobody waits for it:** distributing a client application to a FLEET of
machines - an SCCM, an MDM, a software deployment server. `client` means installing a version *here*.

**The page's own argument changed, and it was withdrawn rather than repaired.** `with-what/phases.md`
said the empty ribs were *exactly* the env-first pair, and its test said so "where it can stop being
true". It stopped. What survives is the implication that carried it - an empty rib is always env-first -
and `monitor` is the one left. What `deploy` gained is the VERSION half; the provider half, the thing
three products would otherwise write three times, is still open as
[simplon#5](https://github.com/marcozwyssig/simplon/issues/5).

**Four refusals were pulled into the census without a rule being written.** `environments.parse_data` has
always refused a matrix that is not a mapping, is empty, names an unimplemented backend or defaults to an
environment it does not declare - and until a deploy task handed it the manifest document, nothing walked
there from a manifest seam, so nothing counted them. The count moved 116 -> 123 for that reason and for
three new ones, and the sum growing in the open is exactly what the census exists for.

**What a product has to do.** Nothing, unless it wants these commands. A product that does declares
`deploy: kind:` and `source:`, and - for a server - registers its backends with
`simplon.backend.register({...})`. Its own `deploy up` keeps working untouched until it places the task.

### A deployment can say which version it is deploying (si#235)

Thirty-two deploy commands across the five products this kernel can reach, and not one of them could
say. What went up was decided by `IMAGE_VERSION` if it happened to be exported, and by whatever the
product's build file said otherwise - an environment variable no manifest mentions and no command
documents. A deployment now names its version, and there are three kinds of answer:

```text
--version 1.4.0     this exact published version
--version latest    the newest published version
--version local     the current code base, built now
```

**Three values for three meanings**, which is the design rather than a convenience. One value that
silently meant two of them - `latest` quietly becoming a build when nothing is published - is the defect
this repository keeps finding, and the resolution its own rules prescribe is to widen the range until
each meaning has its own value. `local` touches no registry at all; a version the registry does not serve
is refused before anything starts; and asking for nothing is refused rather than defaulted, because
"whatever is newest" is a choice somebody makes.

**The section points at an entry you already have.** `images:` and `artifacts:` carry the registry and
the repository already, so `deploy: source: { images: app }` names one of them instead of writing a
registry down twice. Where the entry cannot serve - a bare string rather than a mapping, or no
`registry:` at all, both shapes measured in real manifests - it is refused by name, with the keys it does
carry in the message.

This is the **eighteenth** top-level section, and its eight refusals are all diagnosis; the census on
[Rules](../../with-what/rules/) carries them.

**Still to come on this ticket:** the catalogue's own `deploy` tasks. The vocabulary and the lookup
landed first because everything else rests on them, and because the kernel already owns the machinery -
`compose`, `portainer`, `backend`, `docker`, `healthgate` and `waits` are all on the library surface
already. What is not yet measured is how much of those 32 commands is really the same work.

**Nothing to do.** A product that declares no `deploy:` section is unaffected.

### The four claims are in English (si#232)

`why/why.md` answers "what is this" with four claims, and all four headings were still German. They
read **Simple**, **Modular**, **Agnostic** and **Evolve**. The one link that pointed at the renamed anchor moved with them; the si#186 note below keeps
the old spellings, because it describes the page as it was in 0.11.0.

**This is the class si#213 said no check would close, arriving on schedule.** That ticket withdrew the
claim that the site is English-only rather than buy a dictionary to lint against, and said why: the first
word a list does not carry is another one like it. These four have no umlaut and are not function words, so
both earlier sweeps answered honestly about what they were asked. Three of them are near-cognates of the
English word that replaces them, which is presumably how they survived two readings by people who knew
they were looking for German.

**No check is being built for it either**, and the reasoning is unchanged by a fourth instance: a reader
is what finds these. What the fourth instance buys is the count, and the count is now on the record.

**Nothing to do.** The old URL and every other anchor are unchanged.

## 0.13.0

**A word that was not a level, and three quotes nothing could check.** `with-what/test-levels.md`
taught the test levels with an example whose third level was `ui`, sitting beside `unit` and `system`.
UI is not a level; it is one kind of acceptance test, and the products spell it that way already.
Renaming it was the easy half. The hard half was that three of the page's five occurrences were quoted
REFUSALS, hand-typed, so a rename would have left three messages on the page that the code cannot
produce.

### The site is in one language (si#195)

`with-what/rules.md` stated the missing-tool rule twice - a German aphorism with its English translation
underneath. The device was deliberate; on a site written in English it still cost a reader a sentence to
skip before reaching the one they could read, so the translation became the quote.

**What was measured, and what it does not say.** Every page was swept for umlauts (zero hits) and for a
list of German function words that cannot be English (one hit, on that line). That is a statement about
those two patterns and not about the site. This note first read that the aphorism was *the only
non-English prose on the site*; it was not, and si#213 found a German noun twice, carrying neither an
umlaut nor a place on the list. The claim is withdrawn rather than re-measured, because no word
list closes this class: the next German noun without an umlaut escapes it the same way. Reading the prose
is the check, and it is a human one.

**Nothing to do.**

### `ui` is a suite of the `acceptance` level, not a level beside it (si#196)

The page's third level is `acceptance` now, and the pedagogy is untouched: it is still the level that
shows how a non-pytest runner attaches, through `impl:` rather than `suite:`. What the page gained is a
paragraph saying why the word matters - netctl, the consumer carrying the most levels of any, spells
them `acceptance-ui` and `acceptance-dataplane` beside `unit-java`, `component-db`, `integration-java`,
`boot-java` and `unit-typescript`, so a gate called `ui` puts a way of REACHING the product where the
level goes.

The three quoted refusals are DERIVED now rather than retyped, and that is the part that outlives this
rename. `tests/test_test_levels_refusals.py` already did this for the page's `command:` gate messages
(si#136, after two of them turned out to be unproducible as written); these three were about the
`suites:` section itself and were out of its scope. They are produced by lifting the page's own example
manifest out of the page - parsed from the yaml block under its own heading, not copied into the test -
and driving it through `testrun.declared`, once unmutated to prove the printed block loads at all and
then three times with one key changed. Each of the three was seen red against the old wording before it
was seen green against the new. A fourth test asserts the unmutated block is one the kernel accepts, so
the three refusals are about the mutation rather than about a defect the page shipped.

The neighbouring fixtures moved with it. `tests/test_verdict.py`, `tests/test_suites_impl_only.py` and
`tests/test_tasks_testrun.py` each used `ui` as a level name in a fixture; those are internal and the
ticket left them optional, and they were renamed anyway - a fixture is what the next reader copies. The
`product.tooling:ui` impl refs in the same files were left alone: they name a product's callable, not a
level.

### What a Gherkin acceptance suite already does, measured rather than designed (si#197)

si#197 asks for acceptance scenarios that read as Gherkin and can be run automatically or by a person.
Before designing anything, the automatic half was DRIVEN, because `test:gate` runs pytest and
`pytest-bdd` is an ordinary pytest plugin. It works today, with no kernel change at all: a product that
puts `pytest-bdd` in its suite's own `requirements.txt` and its `.feature` files beside that suite gets
Gherkin execution through the gate it already declares, and the run reports `passed` / `failed (rc 1)`
like any other level.

One thing decides whether the archive is worth having, and it is a choice inside the product's
requirements rather than anything the kernel can make. With `allure-pytest`, an Allure result carries the
pytest function name (`test_the_gateway_refuses_a_page_nobody_published`), `steps: []`, and the scenario
sentence only inside a `description` prefixed with an absolute path. With **`allure-pytest-bdd`**, the
result's `name` is the scenario sentence verbatim, its `fullName` is `<feature file>:<scenario>`, every
Given / When / Then is an Allure step carrying its own status, the failing step is named with its
assertion, the `Feature:` line becomes a `feature` label and each Gherkin tag becomes a `tag` label. All
of it survives into the rendered single-file archive.

It was then driven a second time in a pinned container, because this platform's rule is that nothing
depends on what is installed on the machine. A containerised acceptance level cannot be a `suite:` gate -
that kind's runner is the kernel's own pytest in a host venv - so it is a `command:` gate naming a
`toolchain:run` command, with `results_from:` harvesting what the container wrote, and that reaches the
archive with the scenario and its steps intact. Three things came out of getting it to run:
`toolchain:run` mounts the product ROOT at `workdir:`, so pointing `workdir:` at a subdirectory hides the
tree rather than entering it; `network:` binds from a `with:` block although the body's own docstring says
a manifest cannot supply it; and an acceptance container given no network did not fail to connect - the
service name resolved through the host's upstream resolver to an address on the public internet, which
answered, and the scenario reported a defect in a product it had never reached. The full measurement is
in the pull request for si#196; the plan si#197 becomes is written against it.

### The two gates that stood on the host, decided against the measurement (si#202, si#203)

si#199's rule is that a product depends on no application installed on the system, and two gates did
not: `test:gate` builds a per-suite venv on the host with `pyvenv`, and `test:typecheck-python` runs
mypy in the host venv. They were answered in one pass because they stand behind one wall, si#121's
measurement that **no prebuilt image can carry a product's wheels**, and answering it twice is how two
answers appear.

**The proof was to remove Python from the host's PATH for the length of a run**, which named the
boundary better than any reading of the source could. `simplon.sh` itself is the boundary and si#199
already states it as one: without `python3` the launcher refuses on its own line, because the kernel IS
host Python until the launcher gets its container route. Past that line the two gates part company.

| with `python3` off PATH | outcome |
| --- | --- |
| `test typecheck-python` | **green.** `Success: no issues found in 87 source files`, rc 0 |
| `test:gate`, suite venv already built | **green.** `1 passed`, rc 0 |
| `test:gate`, suite venv absent | `FileNotFoundError: [Errno 2] No such file or directory: 'python3'` |

**`test:gate` stays pytest in a host venv, and the containerised suite is a `command:` gate.** That was
si#202's open question and the cheaper answer is also the more honest one: a containerised suite cannot
be a `suite:` gate at all, because that kind's runner is the kernel's own pytest, so it is a `command:`
gate naming a `toolchain:run` command with `results_from:` harvesting what the container wrote. si#197
drove exactly that, green, with the scenario and its Gherkin steps intact in the archive, and it needed
no kernel change. Making `test:gate` a second containerised runner would be a second way to one verdict,
which is the shape si#8 already cost this repository. It is also the answer for a suite that is Java or
.NET: `results_from:` has been how a non-pytest runner contributes since si#133.

What the host route owed its user was an honest refusal, and it gave none. **Two refusals are new**, both
from that run. A host with no `python3` is now told so by name, *before* the half-built venv it might
have reused is wiped, and the message names the container route rather than only `apt install
python3-venv`, because "install python3" is the wrong advice on the machine si#199 is about. And a
suite's dependency install that FAILS no longer hands back a venv without the suite's tools in it: with
a bad pin in a product's own `requirements.txt` the rc was dropped, `pip`'s reason went nowhere, pytest
was started out of that venv anyway, and the gate recorded `unit: failed (rc 1) - the suite ran and
reported failures`. The suite never ran, and the record named the product for the kernel's own silence.

**The one key that decides what a suite container can reach is now documented.** si#197 measured a false
verdict in it: an acceptance container started with no `network:` did not fail to connect - the service
name resolved through the host's upstream resolver to 185.199.109.153 (GitHub Pages), which answered
404, so the scenario reported a defect in a product it had never touched. A 404 made it a false red; a
**200 would have made it a false green**. `run_toolchain`'s docstring claimed a manifest cannot supply
`network:`; it always could, measured on a scaffolded product - pinned, `ip -o link` inside the container
lists 1 interface, left out, 2 - and the parameter rendered as a real `--network` option with no help
text at all. It carries help now, and the python profile's `unit` and `analyse` pin `none`, which si#121
had already measured green. `deps` keeps its network, because it is the one command that has to reach an
index. It is **not** made mandatory: `build compile` wants no statement about networking, and a refusal
there would fail `rules.md`'s own question.

**`test:typecheck-python` does not move into a container either, and it is the one that looked hardest.**
It was already off the host: the gate runs `sys.executable`, an absolute path to the interpreter the
kernel is running in, and runs mypy as a *module* of it, so nothing is looked up on PATH. It therefore
travels with the kernel - the day the launcher gets si#199's second route, this command is inside that
container, reading exactly the installed set the kernel runs against, which is the property
`tasks/typecheck.py` argues for. What a container of its own would have cost, measured on a real product
(this kernel, 87 source files) rather than estimated, because si#163's 3.4 seconds is the gate's own
runtime and not the number this turns on:

```text
mypy 1.18.2 + types-PyYAML into the bind mount            55 MB
   plus the product's own dependencies (-e .[typecheck])  108 MB, 9.0s
python -m mypy --config-file mypy.ini after that          3.7s, Success: no issues found in 87 source files
the same verdict from the host gate                       0.39s warm, 4.7s cold
```

and the editable install needed `SETUPTOOLS_SCM_PRETEND_VERSION` to run at all, because the mount is a
git worktree whose `.git` is a file pointing outside it.

**A missing installed set is refused now rather than reported as findings**, which was si#203's other
open question. The module already drew that line once, for a missing checker, and had not drawn it for
the missing *dependencies*, which is the same class one level in. Measured in that container with the
product's dependencies absent: **rc 1, 20 errors, 20 of 20 import resolution, not one about the
product** - si#121's five-of-five on a scaffold, at kernel scale. With one deliberate `return 42` added:
rc 1, 28 errors, 27 import resolution and 1 real. A reader holding only the exit code cannot tell those
from a clean tree with one type error, and `1` is what a CI step reads. So the run is classified: all
import faults is a setup refusal naming the modules and the interpreter, findings alone is the ordinary
red, and both prints the findings *and* says that the silence around everything the missing modules
touch was never a verdict. `--show-error-codes` is on the argv rather than left to the config, because a
product writing `hide_error_codes = True` would otherwise switch the classification off - measured
against mypy 1.18.2, the flag on the line wins.

**What a product has to do.** Nothing, unless one of the two new refusals is describing it. A product
whose `test typecheck-python` starts refusing was never checking the code it thought it was: install the
product's dependencies into the interpreter the gate runs in, or point it at the one that has them with
`with: { python: ... }`. A product that re-runs `support toolchain python` gets `network: none` on the
two commands that were already measured not to need one; a scaffolded manifest that is already in a tree
is untouched, because a profile is written once and then owned by the product.


### A document of every acceptance test, generated (si#204)

si#197's primary ask, split out: **a document listing all acceptance tests, so somebody can bring
evidence of what exactly is verified.** It is `docs:acceptance`, a fourth `docs:` coordinate, and it is
`docs:reference` one level over - the reference reads the ASSEMBLED command line and lists what can be
TYPED, this reads the product's own `.feature` files and lists what is VERIFIED. Same split inside the
module, same Hugo front matter, same do-not-edit banner, same `validate_relative_dir` on the output. The
ticket asked whether the two are nearly the same before anything was designed; they are, so nothing new
was invented for the second one. Simplon generates its own at `with-what/acceptance.md`, from
`tests/acceptance/`.

**The format was measured, not chosen, and the measurement corrected it twice.** si#204 says the format
is what si#205 will be built against, so pytest 9.1.1, pytest-bdd 8.1.0 and allure-pytest-bdd 2.16.0 were
driven over real feature files and the Allure results read back. Three of the five findings decide the
page:

- a scenario's address is `<feature file>:<scenario>`, which is the archive's own `fullName` - so a
  person's verdict (si#205) and a run's result join on one key rather than on a resemblance;
- **the feature file in that address is NOT its path in the repository.**
  `pytest_bdd.parser.FeatureParser` sets `rel_filename = basename(basedir) + "/" + filename`, so
  `tests/acceptance/one-verdict.feature` is `acceptance/one-verdict.feature` to the runner. The first
  version of the module had it root-relative and the second run of the measurement killed that. The page
  prints both spellings, because an address that is not a repository path has to say where the file is
  somewhere;
- **a Scenario Outline is one result per Examples row, with the placeholders substituted in the title.**
  A page listing the outline once would carry an address matching nothing that ever ran, so the page
  expands them. Background steps are prepended to every scenario's walk for the matching reason: the
  archive carries them that way, and a person who performed them once per scenario must produce evidence
  at the same granularity.

The reader is a keyword scan of the constructs pytest-bdd 8 executes, and **no Gherkin dependency was
added**. The reason is agreement rather than thrift: `gherkin-official` parses a grammar WIDER than
pytest-bdd executes, so the kernel would have had the deeper answer and every construct in the gap would
have reached the page and never run. What it cannot honour it refuses - a `Rule:`, a non-English
`# language:` header - and twenty refusals in all, each one because it would otherwise produce a
document describing something no run executes. Two came from driving the artefact rather than from
reasoning about it, and eight more from review. The first real feature file carried an outline whose
title held no placeholder, and the page came out with three rows on one identical address - that is
pytest-bdd's own naming, the archive collides the same way, so refusing here is the only place it is
visible at all. And a tag line above a `Background:` landed on the scenario after it, which is a label
and a selection criterion arriving on a scenario the runner never gave it to.

**The review found one that was not a wrong page but a wrong directory.** `source:` was never checked for
shape, and `root / source` DISCARDS root when source is absolute - so `/etc` or `../..` read feature
files from outside the product and baked them into a published page with no error at all. It goes
through the same `validate_relative_dir` `output` uses now. si#183's asymmetry is about whether the
kernel supplies a DEFAULT for a key; it was never about whether the value a manifest wrote has to be a
path under the product. Driven against a real run of this repository's
own nine scenarios, the reader reproduces all nine addresses and all nine step lists **byte for byte**,
and that transcript is pinned in the suite as a second source rather than trusted.

**The page carries the steps, not only the scenario names**, because a customer reads it to decide
whether their functionality is covered and a title is the author's summary of its own body. It also
states, in generated prose, the one requirement PR #198 found: the archive carries a step at all only
when the product's suite requirements name **`allure-pytest-bdd`**. With plain `allure-pytest` a result
has the mangled pytest function name and `steps: []`, so without the plugin there is no per-step evidence
on the automatic side either and si#205's manual mode has nothing to be comparable with.

**Where the scenarios live is si#183's asymmetry, unchanged.** `source` defaults to `tests/acceptance`
because it is only ever read; `output` gets no default because it is written. The one thing si#183 could
measure and this cannot is the value: it had three consumer manifests declaring a `site:` section, and
here the population is zero, so the default is a convention offered to the first product rather than
consumer agreement.

**What the page does not claim, and this is a real limit rather than a caveat.** It says what the
scenarios ARE, and it says so on its own face. Simplon's nine scenarios have no step definitions in this
release, so nothing in simplon's own gate executes them - the automatic half is a product's choice
(pytest-bdd in its suite requirements, PR #198) and simplon has not made it yet. The page is honest about
that because it never claims a verdict; the verdicts are si#205's and the archive's.

**Products need do nothing.** The coordinate is offered, not placed. A product that wants the page
declares one command, pins `output`, and writes `.feature` files.

### A person walks the acceptance scenarios, and refusing costs one key (si#205)

`test:walk` is the manual half of an acceptance test: somebody sits with the customer, the Textual runner
puts each Given / When / Then in front of them one at a time, and they answer it before seeing the next.
One source and two modes - the scenarios are the same `.feature` files `docs:acceptance` documents and a
product's pytest-bdd suite executes, and what a caller chooses by typing `test walk` instead of `test
suite` is who answers, never which scenarios exist. Both address a scenario as `<feature
file>:<scenario>`, si#204's measured format, so a person's verdict and an Allure result join on one key.

**A Gherkin scenario really is a `Pipeline` whose steps take their outcome from a person, and one part of
that mapping is load-bearing rather than convenient.** The tree, the status bar, the run transcript, the
failure report and the exit code all come for free, which is the easy half. The half that decides it is
`stop_on_failure` per SCENARIO: pytest-bdd stops a scenario at its first failing step and runs the next
scenario anyway, and `steps.abort_after` scopes a failure to the outermost ancestor whose flag is true -
so a plan whose scenario nodes carry the flag reproduces that rule with nothing written to enforce it. A
flat list would have had to choose between skipping everything after a refusal and asking a person a
question whose precondition has just been denied, and either is a manual mode answering a different
question than the automatic one. What the mapping costs is stated too: a `PlanNode` carries a
`CommandSpec`, so the walk builds specs no manifest ever wrote.

**A step nobody reached is a third state, and it turned out to be two.** A refused step makes the rest of
ITS scenario `SKIPPED` and the walk goes on to the next one; a walk the person stopped leaves everything
after it `PENDING`. `overall_rc` is 0 only when every step is OK, so neither reads as green, and the
transcript already prints the two differently. Nothing was added for either.

**Refusing costs exactly what accepting costs**, and that is an arrangement rather than a claim: `a` and
`r`, one unmodified key each, no default and no confirmation on either, and both at the FRONT of the
footer so a narrow terminal drops the navigation keys before it drops these two. A prompt whose yes is
Enter collects signatures.

**The record is the run transcript**, not a fourth artefact. si#148's header already carries when, where
and si#125's provenance line; a walk appends who answered (claimed, not verified), the product version
and revision it was answered against, the digest of the scenarios, the selection, one line per sitting,
and every scenario that was NOT selected, by address - because a record saying "passed" when twelve of
forty were walked is a false document. The limit that comes with reusing it is that `run-transcript.log`
is one file per checkout, overwritten by the next run: a customer keeps their record by taking it away.

**Resume has a rule rather than a file, and it is the si#177 shape.** The state lives beside the
transcript in `build/logs/acceptance-walk.json`, under the `build/` a `clean` removes, so si#155's list
gains no entry. It carries a run key of six parts - the product, its `git describe` version and its
revision (taken through `tasks.image.provenance`, so the record names the product by the same string its
image carries), the source directory, the selection, and a sha256 over the QUESTIONS rather than the file
bytes. Any of them moved and the resume is REFUSED, naming which moved and both ways out; continuing
would record Monday's twelve answers as verifications of a product rebuilt on Tuesday. An unusable state
file is a different case and is treated differently: the kernel then knows nothing, warns, and asks every
question again. What the rule still misses is written down - a change that leaves a dirty tree dirty
(`--dirty` is one bit), a rebuild during one sitting, and a product whose version cannot be derived at
all, which may be walked and may never be resumed.

**Products need do nothing**, and simplon's own limit from si#204 is unchanged: its nine scenarios still
have no step definitions, so `test suite` executes none of them and this release cannot compare the two
modes by running both inside this repository. The comparison in the pull request was driven against a
throwaway suite of step definitions pointed at these very files, which is the same way si#204 measured
the format.

### A refused step becomes a bug ticket (si#206)

A customer's no was a line in a run transcript that the next command in the same tree overwrites. It is
now also a ticket on the product's tracker, carrying the step they refused, their reason in their words,
the product version and revision it was refused against, the scenario address and the selection, who
said it and when.

**Manual mode only, and that is a decision rather than a first slice.** The symmetrical feature - the
automatic gate filing a ticket per red scenario - turns one broken build into forty tickets and a flaky
scenario into a new one every night, which is how a tracker stops being read. Nothing in the new module
is reachable from `test suite`; `test walk` is its only caller and it runs after a person has said no.

**One ticket per scenario per version, and the lookup has two levels because one is not enough.** The
identity is a sha256 over exactly the product, the `git describe` version and the scenario address,
written into the ticket body as `simplon-walk-id: <digest>`, and the tracker is searched for it before
anything is created. That search alone is not the whole lookup, and the reason is a number: GitHub's
issue search is an index rather than a read of the table, and an issue created here on 2026-09-12 was
invisible to a search for its own digest for the first four one-second polls and appeared at 5.97 s. One
sample and short, but not zero and not bounded. So the walk state keeps what it opened and is consulted
first - immediately consistent, local, no request - and the search is the level that survives a `clean`,
a second checkout or a colleague's machine. What the search returns is verified here as well: an issue is only
"already open" when its body really carries the marker line, because a fuzzy hit accepted as a duplicate
would file a customer's refusal against somebody else's bug and report success.

**A tracker that cannot be reached costs a ticket and never a refusal.** The order in `test walk` is the
requirement rather than a promise about it: the verdicts are written to the state before anybody is asked
to type a word, the words are written before the network is touched, and only then is the tracker tried.
A wrong token, an unreachable host, a missing `gh`, an answer that is not JSON or a `title:` the product
mis-spelled all come back as a `problem` with no url - the run says which refusal has no ticket and why,
in the record and on the terminal, and the next sitting picks up exactly what is missing. A lookup that
FAILED is also not a lookup that found nothing: nothing is created after one, because treating "I could
not ask" as "there is none" is how a broken token opens a duplicate every run.

**The kernel does not know which tracker a product uses.** The destination, the labels and the wording
arrive through a `tracker:` section, the way `releases:` and `claude:` do; `title:` is a format string
over the refusal's own fields and has no kernel fallback, because a kernel-invented title is the kernel
wording somebody else's bug. What is NOT general is the backend: `github` is the one kind implemented,
`kind:` is refused for anything else naming what exists, and `tracker.KINDS` is the named seam - a second
tracker is two functions in that mapping and no change at any call site.

**Where the reason is asked, and the principle it collided with.** si#205 decided that refusing must cost
exactly what accepting costs: one key, no default, no confirmation. A text field opening on `r` and not
on `a` breaks that, so the words are collected after the walk instead, once, for every refusal at a time
when the Textual app is down. The collision is recorded rather than bent around: what is lost is
immediacy, and what is kept is the property the manual mode exists for. A person who is asked and says
nothing is recorded as having said nothing, so the next sitting does not ask again, and the ticket says
"no reason was given" rather than leaving a blank that reads as no comment.

**The walk state format is 2.** It gained `reasons` and `tickets`, and the version moved rather than the
two keys being read as optional: two documents with one version number, differing in what they can carry,
is the ambiguity a version exists to remove. An interrupted walk started on format 1 starts again with a
warning naming the format, and the population of those is zero - si#205 and si#206 both landed before
either was released.

**Products need do nothing.** A product that declares no `tracker:` section walks exactly as before; a
walk with a refusal in it then says by name that there is nowhere to file it, in the record and on the
terminal, rather than passing over it.

### The plan for the open tickets, as a document (si#207)

A merge that ships no code and is named here because the notes name every ticket merged into the range,
not every ticket that changed behaviour.
`docs/superpowers/plans/2026-09-12-the-open-tickets.md` orders the eleven open tickets by which files two
branches would both rewrite rather than by subject, records the decisions already taken for the acceptance
cluster, and states the rule that only one lane at a time may declare a catalogue coordinate - because
that turns nine counted guards red at once. Nothing to do.
### A locked read says what is holding it, and the retry is declined out loud (si#193)

`checksum.sha256_of` reads a file, and on Windows it can meet a byte-range lock held by something that
is not simplon. The failure is observed rather than imagined: `secure-windows-images` records
"cannot access the file because another process has locked a portion of it" in its own troubleshooting
table, against a directory under a synchronisation client holding 5 GB ISOs while it uploads them.

**The retry was asked for and is declined, and that is the decision worth reading.** The reporting
product answers the condition with `RETRY_DELAYS = (5, 10, 20, 30, 30)`, and si#177 had already left it
out as speculative. Its own maintainer then put the reason better than the refusal did: the tuple has no
comment, no reference and nothing deriving it, in a codebase where 450 MB is decimal because a channel
rejects at 500 decimal. Ninety-five seconds over six attempts is a guess that has not failed yet, which
is not a measurement, and **nobody has timed how long a sync client actually holds a byte range on a
file that size**. Adopting it would have put the one unjustified number of that codebase into a kernel
where every other number carries its reason, inside a wait a caller cannot see, shorten or interrupt.

What is adopted instead needs no measurement to be worth having. `simplon.filelock` recognises the two
Windows error numbers that mean "another process is holding this file" and turns them into a sentence
naming the likely holder class, the directory to exclude, and the fact that no retry is coming. It is
keyed on `OSError.winerror`, never on `errno`: Windows reports both holds as `EACCES` and so does an
ordinary POSIX permission denial, so an errno-keyed version would tell somebody with a missing `r` bit
to go hunting a sync client. Off Windows the module is inert by construction.

One rule, two spellings, because the two call sites had already promised different things.
`checksum.sha256_of` raises `filelock.FileLockedError`, which subclasses `OSError` so that its standing
promise to raise what `stat` and `open` raise is narrowed rather than replaced. `fetch.download` raises
`DownloadError` and nothing else on purpose, so it grows no second class to catch and appends the same
sentence behind the URL and the operating system's own wording. si#155's `.simplon-toolchain` is a
different failure (an install into a held directory, not a read of a held file) and is untouched.

**Nothing to do.** No behaviour changes on Linux, and a product catching `OSError` around either call
keeps catching what it caught, with `errno`, `strerror` and `filename` still on it. Keeping those was a
review correction and it needed a second one: `OSError.__str__` does not print its argument, it rebuilds
its text out of exactly those three fields the moment they are set, so carrying them over printed
`[Errno 13] Permission denied` back over the explanation. `FileLockedError` therefore keeps the fields
and takes its text from the argument.

The proof is split and the split is stated, because this repository has no Windows runner and si#161
set the precedent for constructing the condition instead of acquiring the platform. Real: a byte-range
lock held by a second process here makes a conflicting request fail with `BlockingIOError`, errno 11
`EAGAIN`, measured - and two descriptors inside one process do not conflict at all, because POSIX record
locks are owned by the process. Constructed: that the failing operation is the READ and that it carries
`winerror`, neither of which Linux can produce. Two facts came out of building it that no design would
have supplied: a blocking `lockf` on a held range waits rather than fails, so the probe has to be
`LOCK_NB` or it passes for the wrong reason after thirty seconds; and `fetch.download` calls `_staging`
OUTSIDE its own `try`, so an `OSError` from `mkstemp` or from the destination `mkdir` escapes past a
docstring promising `DownloadError` and only `DownloadError`. That last one is reported, not patched -
it is a pre-existing gap on a path no hold in this ticket reaches.

### The last German word on the site (si#213)

si#195 removed a German aphorism and reported the site English-only. It was not: `how/manifest.md` and
`how/releasing.md` both carried the same German noun in the same italicised sentence about what a
GitHub merge subject states. The sweep that missed it looked for umlauts and for German function words, and this word
has neither - a measurement that answered honestly about what it asked and was asked the wrong question.
It reads *act of merging* now, in both places.

**The claim is what was withdrawn, and no check replaces it.** The choice was a dictionary to lint the
prose against, or an end to saying the sweep is exhaustive; the second is cheaper and more honest, and it
is the one taken. A dictionary would be a second source that needs bumping and it would still not close
the class - the first loanword or proper noun it does not carry is another one of these. So si#195's note now
says which two patterns were swept for instead of what the site is, and neither release ever committed a
sweep: both were measured by hand, once, and only the prose carried the claim. That is the honest shape -
a narrow check that says what it checked beats a broad one that is green for the wrong reason.

**Nothing to do.**

### simplon builds a container image of itself (si#200)

`build:image` and `release:image` have been in the catalogue since #31, declared and never placed here,
so the kernel that ships them built no image of its own. It does now: `./simplon.sh build image` builds
the wheel inside a `python:3.12-slim` layer and installs it, and `./simplon.sh release image` pushes that
image and reads the tag back out of the registry. ci.yml builds it on every push, which is what keeps a
Dockerfile nobody publishes weekly from rotting.

**What is in the image is the kernel and nothing of any product.** si#121 measured why no prebuilt image
can carry a product's wheels, so the product's tree arrives as a bind mount at `/src` instead. si#201's
launcher route inherits that boundary.

**The registry is Docker Hub, and the GitHub credential does not go there.**
`githubpackages.is_github_packages` was not widened - its docstring records a token that leaked into a
repository's history. The credential for any other registry is the one `docker login <host>` already
stored, the kernel reads no secret of its own for it, and a push with none is now REFUSED by name
instead of attempted and answered by docker's `denied: requested access to the resource is denied`,
which names no host, no account and no fix.

**The tag is the version, from one source.** The task already derived `VERSION` from the product's own
`git describe` and stamped it into the image; the tag now defaults to that same string rather than to a
constant somebody keeps in the manifest. A declared `tag:` or a `--tag` still wins, and a product that
states `build_args: { VERSION: ... }` moves the tag with it.

**Nothing to do**, unless you publish a container image: a `tag:` you already declare is unaffected, and
a push to a non-GitHub registry now needs the `docker login` it always silently needed.

### The launcher runs the kernel in a container, as a second route (si#201)

`./myctl.sh` has always been Python in a virtual environment on the host. It can now be a container
instead, running the image si#200 builds with your checkout bind-mounted at `/src`. `DELIVERY_ROUTE`
chooses - `venv`, `container`, or the default `auto`, which prefers the venv when there is a `python3`
and reaches for the image when there is not. **A host with a python behaves exactly as it did.**

**The hard problem is that a container which runs containers passes HOST paths, and getting it wrong is
silent.** Measured, with the tree at `/src` inside a kernel container holding the docker socket:
`docker run -v /src:/x busybox ls -la /x` printed an EMPTY directory, exited 0, and left a root-owned
`/src` behind on the host - the daemon resolved the path against the host, did not find it, and created
it. A gate handed an empty tree finds nothing to fail on. So every bind mount in the kernel now goes
through `simplon.hostpath.translate`, which rewrites a path onto the host side of the mount and REFUSES
by name when it cannot. The launcher declares the mount as the pair it is, `DELIVERY_HOST_ROOT` and
`DELIVERY_MOUNT_ROOT`; two other ways to obtain it were driven and rejected, and
`src/simplon/hostpath.py` carries both numbers - `docker inspect $(hostname)` works in 11 ms and dies
with `Error: No such object` under `--hostname`, and `/proc/self/mountinfo` reports a path relative to
the source filesystem's root, so a tree under a tmpfs `/tmp` comes back missing its `/tmp`.

**The docker client is in the image now, and oras still is not.** si#200 left both out and asked si#201
to decide with a number. Fetching the client at runtime costs 84 MB and 15.0 s on first use and needs
egress from a container whose premise is "bash and docker", and leaving it out changed four verdicts in
simplon's own gate; in the layer it is 44 MB. oras is reached by two release paths, provisions itself,
and changed no verdict, so it stays out. The version installed is
`simplon.docker.DOCKER_CLI_VERSION` and a test holds the two together.

**The two routes were diffed rather than asserted.** A scaffolded product's `build compile` - a real
`toolchain:run` that starts a sibling container and writes into the mount - came out identical on both
routes: same verdict, exit code 0, the artefact byte-for-byte, and the log identical bar the first run's
image pull. simplon's own `test all` produced the same file set on disk and identical
`test.typecheck-python` and `test.release-notes` logs.

**Three differences that are real, and are exceptions rather than footnotes.** On the container route
the kernel names paths as the container sees them, so a log line reads `/src/build/logs/...`. A linked
git worktree is refused up front: its `.git` is a file naming a directory outside the mount, so git in
the container sees no repository. And a container can hand a sibling only a path the daemon can resolve,
so a task that mounts something OUTSIDE your tree refuses - in simplon's own suite that is twelve e2e
tests which scaffold a fixture into pytest's temp directory and really run its gate.

**`simplon.cmd` got the same route and it is UNDRIVEN.** There is no Windows on the machine this was
built on. What is held is that both launchers declare the same contract - the same parameters, mount
destinations and environment names - and two places where the batch file cannot be the shell file are
named where they occur: cmd.exe cannot answer whether it has a terminal, so `-t` is opt-in through
`DELIVERY_CONTAINER_TTY` rather than guessed, and a wrong guess would break every piped run.

**The Windows container route reaches the CLI and refuses at the first task that mounts anything**, and
that is the largest of the undriven gaps rather than a bug to be found later. `%LAUNCH_ROOT%` is
`C:\...`, and the kernel reading it back runs in a LINUX container where nothing joins a drive-letter
path onto a POSIX one, so `simplon.hostpath` refuses it by name and says to use `DELIVERY_ROUTE=venv`.
What Docker Desktop's daemon accepts as a `-v` source from inside a Linux container is a measurement, and
there was no Windows to take it on.

**Nothing to do.** The container route is opt-in, and a checkout whose `deploy/image/image.pin` carries
no reference - which is every checkout today, because no simplon image is published yet - is told it has
no container route and that the venv one works.

### A malformed manifest refuses in a sentence (si#222)

Two stray characters pasted in front of the opening `#` of a product's `swi.yaml` made line 1 stop being a
comment, so the `product:` key further down started a second document. Every command in that product
disappeared at once, and what the CLI printed was eight frames of kernel internals ending in
`yaml.safe_load` - naming neither the file, nor the line, nor what was wrong, all three of which the
exception it swallowed was carrying. The report that arrived was that a section somebody had added "does
not appear"; the file had not parsed for some time and nothing said so.

`manifest.load` catches `yaml.YAMLError` now and refuses the way the rest of the kernel does:

```
/repo/swi.yaml is not valid YAML:
  line 3, column 8: mapping values are not allowed here
```

The parser's mark is reprinted rather than passed through, because `safe_load` is handed a STRING and its
`problem_mark.name` is `<unicode string>`, never the file. So `load` takes the file's name as an optional
argument - a name to print, not a path it reads - and `ProductContext.manifest`, the caller that has it,
passes it. A `load` driven directly with text still refuses with the mark, under the name "the manifest".
The one parse failure that carries no mark at all - a control character in the file, which is what half a
written file leaves behind - prints its position for the same reason: its own `str()` would have put the
placeholder back into the sentence, naming the file twice and agreeing with itself only once.

This is why it was worth catching specifically and not as one refusal among many: a section that is wrong
takes out one command, a document that does not parse takes out all of them, so there is no `--help` left
to consult and no `doctor` to run. It is counted in the census as diagnosis - a document that does not
parse could not have meant anything else - which is the 130th load-time refusal.

**Nothing to do.** The manifests that loaded before load unchanged.

### The container route can file a ticket now, and the rule that let it slip (si#225)

si#206 gave the manual walk a tracker: a customer's refusal becomes a bug ticket carrying the step, their
words and the version. On the container route it opened none. The kernel's own image carried `git` and
the docker client and no `gh`, so a walk driven there asked its questions, recorded its refusals, printed
that no ticket was filed, and stopped - one of the "differences between two routes that are required to
be indistinguishable" si#200's own Dockerfile counts.

**What is worth reading here is why no gate found it.** si#200 decided what goes into that image by
measuring which verdicts a tool changes: the docker client moved four in a `test all` driven through both
routes, so it went in; oras moved none, so it stayed out. That rule is right. Its method could not see
this case, because `simplon.tracker` is unreachable from `test suite` BY DESIGN - the walk runs after a
person has said no, and si#206 refused to build an automatic gate that files tickets. So the difference
was real from the day si#206 landed and invisible to every run of everything.

`gh` is in the image now, pinned to one exact release. It costs 42,188,962 bytes - 40 MiB in the layer,
14 MiB on the wire - which is slightly LESS than the docker client already sitting beside it.

**Baking the tool in was only half of it, and the other half was quieter.** `simplon.sh` forwards a named
list of variables across the container boundary and nothing else, and `GH_TOKEN` was not on it. That is
the variable `gh` reads first, and the one si#206's own broken-tracker proof was driven with; only its
fallback `GITHUB_TOKEN` was crossing. With the tool present and the token stopping at the boundary, a
walk would have found `gh` on PATH, skipped the sentence that says the tool is missing, and failed with a
401 - a worse message than the one si#206 wrote, reached by fixing half the problem.

**Nothing asserted that list before.** It does now, in both places it is written: the kernel's own
launcher and the template every scaffolded product is rendered from, held against each other so a
capability cannot be kept for simplon and withheld from its products. The prose above the list is held
against the list too - it had already drifted one name short of the code beneath it.

**And a third layer under the second, which is the one worth reading twice.** With the tool in the image
and the variable crossing, the route still files nothing on a developer's machine - because `gh` on a
developer's machine is not authenticated by a variable at all. `gh auth login` writes a token to
`~/.config/gh/hosts.yml`, the launcher mounts `~/.gitconfig` and nothing else of a home directory, and
that is deliberate: forwarding a whole home is how a credential reaches a place nobody looked. So CI,
where the token IS a variable, works; a person running the same command does not.

That one is **not** repaired by mounting the credential, and the decision is written down rather than
implied. What the container route says instead is the one thing `gh` cannot know. Measured inside the
image, `gh` already answers `To get started with GitHub CLI, please run: gh auth login` and
`Alternatively, populate the GH_TOKEN environment variable...` - it names the variable itself, so the
kernel repeats none of it. What it adds is where: `gh auth login` cannot help on this route, because the
host's login stays on the host and a container's home is discarded when the command ends. A wrong token
gets no such sentence - a 401 means GH_TOKEN crossed and was refused, and telling that reader to export
it is advice for a problem they do not have.

The sentence printed when `gh` is missing no longer explains the container route, and the removal is the
change rather than an omission: it was true when si#206 wrote it and si#225 made it false, and a message
that names a cause which no longer exists sends its reader to look in the wrong place.

**Driven through the container route, four sittings over one scenario**, which is the proof si#206 was
held to and could not produce for this route. With no credential: the walk asked, recorded the refusal and
the reason, and said why no ticket was filed. With `GH_TOKEN`: it opened
[#227](https://github.com/marcozwyssig/simplon/issues/227) without asking a single question again, because
the answer and the words were already in the record. After a `clean` with the walk state deleted and the
same step refused again: the search found that ticket from inside the container and opened nothing. And
read back off the tracker with `gh api` - the product's title, the product's label, and the kernel's
evidence block naming the step, the version, the revision, who, when and what they said.
`gh issue list --search "<digest> in:body" --state all` returns exactly one issue after all of it. #227 is
closed as "not planned" with a comment saying it was this proof; it is still readable.

**Nothing to do.** A product that declares no `tracker:` section is unaffected, and one that does now
files from either route.

### Which runner runs, and who chose it (si#223)

A pipeline is either drawn in the Textual runner or walked headless, and until now that choice was made
by two accidents and announced by nobody. `--no-tui` is the first way to ask for headless ON PURPOSE:
`./myctl.sh --no-tui build all` sets `SIMPLON_NO_TUI=1`, which is what a workflow can export directly and
what actually travels, because every planned step is a `./myctl.sh <leaf>` subprocess that no flag on the
parent process reaches. Redirection still works exactly as before; it is no longer the only lever.

**The ticket asked for a `kind:` in the manifest and it was declined, which is the larger half of this
entry.** The proposal was to declare each task a RunTask or a StatusTask - one that acts, one that prints
- and a consumer really does make that distinction by hand, in a docstring, for fourteen of its sixteen
commands. What the measurement found is that the distinction is decided by a branch INSIDE a body: one
task is placed twice, once with `check: false` and once with `check: true`, and the body reports or acts
on that pin. A `kind:` beside it could never be a second source anything could CHECK - only one that can
drift, with `kind: status` and `check: false` declaring a command that reports and building one that
acts. So `steps.dispatch` is the declaration instead: a command that reaches it renders, and one that
never reaches it cannot render a pipeline it never built. The cost is stated rather than hidden - nothing
can now say BEFORE a run which commands render, so no help listing or generated document can carry it.

**A broken Textual install was indistinguishable from a CI run.** The construction of the app sat behind
`except Exception`, so a half-installed Textual, an incompatible version and a fault in the app itself all
arrived where a deliberate redirection arrives: a clean-looking headless run, exit code and all. That is
this repository's recurring defect - an outcome that cannot tell "chosen" from "failed" - sitting in the
mechanism that chooses. Only `ImportError` falls back now, because a kernel without Textual installed is
a configuration that is supported on purpose; everything else is a break and reads as one.

**Nothing to do**, unless a product was relying on a broken Textual quietly becoming a headless run - in
which case it now says so, and `SIMPLON_NO_TUI=1` is the way to ask for what it was getting by accident.

### The runner gets a chapter, and `tracker:` stops being one table row (si#230)

Before this release was cut, the site was measured against the sixteen tickets in it: for each one, does
a reader who wants to USE the thing find it on a page, or only here? Most held. Two did not.

**There is a chapter about running a command now** — [Running a
command](../../how/running/). The tree on the left, the step's output on the right, the seven keys, where
the per-step logs and the run transcript land, what the flat log looks like and how to ask for it. The
most visible surface of the whole tool had been described in `tui.py`'s module head and in five sections
of this page, which is the one place somebody looking for it does not read.

That chapter is also where `--no-tui` now lives. si#223 had put it in the manifest chapter, inside the
paragraph about `parallel:`, because the neighbouring `SIMPLON_MAX_PARALLEL` happened to be explained
there — and nobody asking how to turn the UI off opens the manifest chapter.

**`tracker:` has a section of its own** beside `releases:` and `workflows:`, with the example, the nine
placeholders `title:` may use, why a second walk does not open a second ticket, and what happens when the
section is missing. It had been one cell in a table since si#206 shipped it.

One claim was withdrawn while measuring, and it is the more useful half. The container route (si#200,
si#201) read as a third gap and is not one: **Two routes, one CLI** explains it properly, it is simply
filed under the scaffold chapter where somebody asking "how do I run this on a host with no python" will
not look. A cross-reference was the whole fix. Absence from a *search* and absence from the *site* are
two different findings, and only one of them is worth a chapter.

**Nothing to do.** No command, flag or manifest key changed.

## 0.12.0

**The site shows before it argues.** Every page on this site opened with the reasoning for the thing
before the thing, and the maintainer's verdict after reading it end to end was that it is still too
complicated. The house style that produces that - prose argues WHY - is right in the source and wrong on
a web page, so the correction is a move rather than a deletion: **no measured fact, quoted refusal or
worked example was dropped**, each one gained a short form above it or a page of its own behind a link.

### One accessor for a data section, and it refuses nothing (si#175)

`ProductContext.manifest_data()` handed back the raw mapping and stopped there, so every reader wrote
the same two lines - fetch the section, check it is a mapping - and `tasks/buildfiles.py` wrote eighteen,
because `build: targets:` is a PATH and a typo in the outer key must not report the inner one as absent.
`simplon.context.section(document, *path)` is that walk, once. It stops at the first step that is not a
mapping and names THAT step, hands back what the step held so a reader can print `got {type}`, and treats
a section declared and empty as found rather than missing.

**It raises nothing, and that is the design rather than an omission.** The nine kernel readers that fetch
a data section say nine different things when it is not there - `labegress` names the manifest and the
section, `nexusproxy` says "missing or is not a mapping", `tasks/site.py` adds what to declare instead,
`tasks/buildfiles.py` says nothing at all because an absent `build:` is the normal case - and si#159
measured that fourteen of the sixteen sections the kernel reads already refuse by name and quote the key.
An accessor that raised would have replaced fourteen good sentences with one. So it answers and the
caller refuses: all nine migrated readers produce a **byte-identical** message, driven with the section
missing and with it malformed, before and after.

Keeping the raise at the reader is also what keeps the refusal census honest. `tests/test_refusal_census.py`
counts raise sites and pins each message against the literal at its own site; moving nine raises into one
parameterised one would have collapsed nine entries into a message the census could no longer read. The
population is unchanged at 129 refusals across ten modules, and the census learned the accessor's name so
that a module reading a section through it is still counted as an inline reader rather than as one covered
by a callee - the second half of si#61's property, held by a new test.

What si#175 asked for and did not get is `required=`. The two sites that would use it disagree about what
present means: `labegress` treats a key that is blank after `str(...).strip()` as absent, `labinstance`
treats `max_id_len: 0` as present and refuses it a line later with a sentence about integers. One keyword
would have served three of one site's six lines and two of the other's three. That is si#159's own
finding at a smaller size - the measured population does not support the rule.

Products need do nothing. `manifest_data()` is unchanged, and the accessor is additive. One narrow
behaviour note: the shared shape test is `isinstance(..., Mapping)`, where `labegress`, `labinstance`
and `tasks/releasenotes.py` used to ask for a `dict`, so a `MappingProxyType` or an `OrderedDict` at
one of those three section keys is now accepted. `manifest_data()` is `yaml.safe_load`, which yields
plain dicts and nothing else, so the production path cannot reach that difference at all - only a test
that hands a reader a literal can.

### A step that blew up now has a verdict, and a body that prints can be a step (si#182, si#174)

**A step whose `action` or `stream` raised stayed `RUNNING` for ever.** `Step.run` set the rc, the
`ended_at` and the state only after the call returned, so a raise skipped all three - and then took the
run with it. Headless, the exception left `run_plan` and `run_headless`, so the run died before the
retraced tree, before `failure_report` and before the transcript. Losing that file is the worst of it:
the artefact exists precisely for the run that went wrong, and it was written for every run except that
one. Under the TUI, Textual catches a worker's exception, so `_on_done` was simply never reached and the
operator watched a row on `↻` with a timer counting upwards for ever, with nothing on the screen saying
the run had ended.

**What a raise MEANS was the decision, not where to put the `try`.** The ticket offered a reserved rc or
a sixth `StepState`, and this repository had already argued both down for the neighbouring case:
`simplon.verdict`'s module docstring rejects a widened rc, because an rc is one bit of judgement and a
private convention would have to be learned by CI, by a shell and by `simplon.cli._rc`; and it rejects a
new state, because `SKIPPED` already holds the neighbouring meaning and a crashed step was ENTERED, did
work and did not pass. FAILED is its fate. So the step is FAILED with rc 1, deliberately as red as any
other red step, and **the distinction lives in what gets written**: `Step.crash` holds the traceback,
`failure_report` says *"why `probe.crashes` crashed (it raised, so it has no exit code of its own)"*
instead of naming an exit code the step never produced, the transcript prints `crashed` where it would
print `rc 1`, and `steplog` keeps the whole traceback in a file the report names - because the report
shows ten lines and a traceback is longer, and *"the lines above are all of it"* would be a claim that
the evidence does not exist. Nothing is swallowed: the exception is recorded in five places where it
previously reached one, and `KeyboardInterrupt` and `SystemExit` still end the run, because neither is a
body blowing up. A sixth state was measured at eleven places over three files, every one of them a
chance for a product's five-state renderer to meet a state it does not map.

`run_headless` and the TUI's worker each grew a `finally`, so the tree, the report and the transcript are
written for a run that ended by raising as well - which is now Ctrl-C, `sys.exit` and a fault in a
runner's own hook. The tree print inside that `finally` is guarded, because an exception raised there
REPLACES the one already travelling: si#161 measured a `UnicodeEncodeError` on that very loop, and it
would have swapped the operator's Ctrl-C for the fault in the code reporting it.

**`steps.capturing(label, work)` turns a body that PRINTS into a step.** Measured on the installed
package first: no `redirect_stdout` and no `StringIO` anywhere in it, so a product with a few thousand
lines of command bodies ported from elsewhere - all of which report by printing - had to rewrite every
body, re-launch each as a subprocess, or go without. Completed lines reach the pane live, the accumulated
text is the Outcome, and the three ways a body reports all become an rc: it returns (0), it calls
`sys.exit(...)` (CPython's own rule, and a string message becomes a line of the step), or it raises -
which is a FAILED step and never an escaping exception, because one item blowing up must not take the
rest down. That last one is why the two tickets shipped together: the exception is left to `Step.run`,
which is now the thing that has a contract for it.

**The naive version is wrong in three ways, and si#147 made two of them likely.** `sys.stdout` is
process-global, so a per-step `contextlib.redirect_stdout` is not a per-step anything. Measured with two
threads each redirecting round three prints, 50 ms apart: five of the six lines landed in the wrong
step's writer, an unrelated thread's output was swallowed by whichever step happened to be capturing,
and - the fault that outlives the run - `redirect_stdout` restores what IT saved on entry, so
interleaved enter and exit left `sys.stdout` pointing at a finished step's buffer for the rest of the
process. So there is ONE router installed for as long as any capture is running, and it routes by
thread: two capturing branches of a fan do not see each other, an uncaptured thread keeps printing to
the terminal, and the restore happens once, from a counter under a lock. The alternative - one lock held
for the length of each capturing step - is four lines and correct, and it silently serialises a fan the
manifest declared parallel.

The third way is a hang rather than a mix-up: the headless runner's emit PRINTS, so delivering a line
with the redirect still in force feeds it back into the writer that produced it - `maximum recursion
depth exceeded` on the first line of the first step. The TUI's emit appends to a widget, so an
interactive run is fine and the fault waits for the first piped or CI run.

**Rich reaches the capture only half way, and that was measured rather than assumed** (rich 15.0.0).
`Console.file` is a property that reads `sys.stdout` at every access when no `file=` was passed, so a
console built at a product's module import does write into the step, and `Console.is_terminal` follows
the capture too. `Console._color_system` does not: it is detected once in `__init__`, and rich renders a
style whenever it is truthy, so a console built while stdout really was a terminal went on emitting
`\x1b[1;31m...` into what was about to become a step log and a run transcript - the plain-text artefact
si#144 spent its whole argument on. Captured lines therefore have their escape sequences removed;
`run_stream` still does not, and that is not an inconsistency, because there the bytes come from a
foreign child and si#144 chose a pipe over a pty so they would not be created in the first place. The
one console the capture cannot reach at all is `Console(file=sys.stdout)`, which pins the handle at
construction - a product-side spelling to avoid, and worth naming because the failure is silent: the
step's pane is simply empty.

Half lines are handed over on a `flush()` and at the end of the step, including on the path where the
body raised, so the line it fell over on sits beside the traceback. The break rule is
`simplon.run.LINE_BREAK` - published from `run_stream`'s own `_BREAK`, so an in-process step and a
subprocess step disagree about nothing.

**Sixteen deliberate breakages** confirmed each property can actually go red. One survived: the test
that a captured thread is told it is not a terminal passed with `isatty` deleted outright, because
pytest's own stdout already answers False. It is driven under a stream that claims to be a terminal now,
and finding that is what found the Rich colour caching above.

A review then found the same shape twice more. The half-line flush at the end of a step runs while a
raising body's exception is already travelling, so a fault in that courtesy would have become the
recorded traceback - `__context__` keeps the body's, but the ten-line tail would no longer show it. The
body's exception wins now, and a fault in the flush is dropped. And the test for two capturing steps
running side by side used a sleep to encourage the interleaving, which cannot fail falsely but can
quietly stop exercising the race at all on a fast runner; it uses a barrier, so all three branches are
provably inside their capture at once.

### A dropped download can be resumed, and `human_bytes` can be adopted (si#176, si#178)

Two changes to `simplon.fetch`, both asked for by a product that measured the kernel against its own
copy rather than reading the docs.

**`fetch.download(..., resume=True)` keeps what arrived.** A transfer that dies mid-body used to
discard the bytes, which is the right trade for the three artefacts the kernel itself fetches and the
wrong one at five gigabytes over a link that is sometimes a VPN. With `resume=True` those bytes stay in
`<dest>.part`, and the next call with the same URL and destination continues from there.

It is **opt-in**, and that is not timidity: it changes the promise si#142 made. Without it a failed
download still leaves the destination directory exactly as it found it, which is what the docker
bundle, the oras archive and `get-pip.py` all want.

A resume is also the one change that could reopen the hole si#142 closed, because appending to bytes
nobody vouched for produces a file of exactly the right length made of two different objects, and no
length check can see that. So it resumes only what it can prove:

- a sidecar beside the partial file records the URL and the object version (`ETag`, else
  `Last-Modified`) those bytes came from. No sidecar, a different URL, or no validator at all means the
  bytes are discarded before a socket is opened;
- the request carries `If-Range` beside the `Range`, so whether those bytes are still current is decided
  by the only party that can decide it;
- **anything that is not a `206` confirming the exact offset asked for truncates the partial file and
  downloads the whole object again.** That covers a server with no range support (a fresh download, in
  the same call) and the case that quietly corrupts a file: a server that ignores `Range` and sends the
  whole body with no hint that it did. A `206` whose `Content-Range` names a different offset is refused
  outright, because where those bytes belong is exactly what a resume may not guess.

A `416` (a stale partial file longer than the object) asks once more for the whole thing, so it cannot
wedge the download forever. There is no retry loop: how many attempts and how long between them is the
caller's policy, and a partial file that survives the call is what makes calling again cheap.

**`human_bytes` now writes `KB` and a thousands separator.** `kB` is the strictly correct spelling and
it changed anyway: the function exists to be the only one, three products had written their own, and the
one publishing fact sheets beside every medium it ships could not adopt this copy without every number
on them changing shape. The scale does **not** move - it stays decimal, and si#178 carries the best
argument for that: a 1024-based helper called 450'000'000 bytes `429.2 MB`, comfortably under a cap it
was in fact sitting on, and that confusion cost a publish.

One thing si#178 asks for that this cannot give: the separator reaches less far than the ticket's
examples imply. Every unit but the largest hands over at the next 1000, so `KB` and `MB` carry three
digits, and the bare-byte step stops at `999 B` - `11,240,000,000 B` is `11.2 GB` here and always was.
The separator appears in `GB`, which is where a run of 5 GB media adds up to `5,000.0 GB`.

**What to do.** If you print `fetch.human_bytes` output into logs or documents, `kB` is now `KB` and
figures at or above 1000 GB carry a comma. Nothing else changes unless you pass `resume=True`.

### The kernel can hash a file, and the cache beside it has a rule worth reading (si#177)

Every `sha256` in this package was an image digest - `docker.py`, `labhost.py`, `clabrender.py`,
`tasks/allure.py`, `tasks/site.py` all pin or compare a registry reference. None of them hashed a file.
So the first product to pin **media** by hash wrote its own, and `simplon.checksum` is that function
lifted into the kernel, with the part that actually needed deciding done differently.

```python
from simplon import checksum

digest = checksum.sha256_of(path, cache=checksum.cache_dir(root))
```

`cache=None` is a plain hash. With a cache directory the digest is written to a sidecar, because a
command whose whole job is to report what is present should not read five gigabytes to answer: driven on
a real 2 GiB image, 0.674 s to hash it against 0.075 ms to answer from the sidecar.

**A cache that can be wrong is worse than no cache**, and a checksum is the one place where being wrong
is silent - the caller gets a hex string either way. So the invalidation rule is three conditions, not
the usual two: the size is unchanged, `st_mtime_ns` is unchanged, **and** the sidecar's stat was taken at
least a second after the mtime it records. The third one is what survives a write inside the same second,
which is what a sync client, `touch -d`, `unzip` and `tar` all produce by stamping whole seconds, and
which si#86 and si#169 both were in one week. It is git's answer to its own racily-clean index entries;
it costs exactly one extra hash for a file hashed the moment it was written, and heals itself on the call
after.

It cannot see a rewrite that restores **both** size and mtime, and it says so in its own head rather than
leaving that to be found. Everything else recomputes: an unreadable sidecar, a malformed one, one written
by a version that spelled the record differently, one naming another path. Nothing trusts a record it
could not fully check, and a sidecar that cannot be written is not an error - the caller asked for a
digest and gets one.

**Where the sidecars go is part of the answer.** They live in `build/checksums/`, under the `/build/`
that is already the first anchored line of the `.gitignore` block si#155 scaffolds, so nothing is added
to the list of what the kernel writes into a product tree - a `.sha256` beside the media would have been.
`tests/test_checksum.py` asserts that through `git check-ignore` on a real scaffold rather than against
the text of the block.

**Nothing to do.** A new module on the library surface; no command, manifest key or existing signature
changes.

### A size in binary units, and a phase heading that was declined (si#192)

A consuming product on 0.11.0 measured its own console module against the kernel and found two functions
with nowhere to go. One of them is here; the other is not, and the ticket said in as many words that
"declined, and here is why" would be a good answer.

**`fetch.human_bytes_binary(n)` is the 1024-based twin.** `human_bytes` sits beside a `Content-Length`
and stays decimal for the reasons si#178 argued; what was missing is the other scale, for a size a file
manager reports. Two names rather than `human_bytes(n, binary=True)`, because a flag is read once at the
call site and never again by anyone reading the log.

```
450'000'000 bytes   human_bytes         450.0 MB
                    human_bytes_binary  429.2 MiB
```

**The unit is the half si#192 did not ask for, and it is the half that mattered.** The ticket's own
worked example renders the binary figure as `429.2 MB`, which is the exact string that cost that product
a failed publish: a true division wearing the other scale's unit, reading as comfortably under a cap it
was in fact sitting on. A distinct name keeps the pair apart where it is CALLED. Only a distinct unit
keeps them apart where the mistake was actually made, which is in a log, where the reader has one string
and no call site to consult. So the binary function writes `KiB`, `MiB`, `GiB`, and a test drives every
count in a range to assert the two functions never share a unit token once a scale applies. Below 1000
the two produce the same string, which is honest: `947 B` is the same count of the same bytes either
way. The threshold is the decimal function's first scale rather than this one's - from 1000 to 1023 the
two part company on the unit (`1.0 KB` against `1000 B`) instead of agreeing. The format otherwise mirrors `human_bytes` exactly, separator included, because a pair a reader has
to learn twice is a pair that gets misread.

**`log.step()` is declined, and the premise it rests on is not true.** The ticket asks for a phase
heading on the grounds that `==>` "belongs to the runner and a product's own body cannot reach it". It
is `log.info`. The headless runner heads every step with a plain `log.info` call, `log` is on the
library surface, and a product body calling it produces the same line the runner does. Measured under
the runner, with a real body:

```
[08:57:14] ==> probe.loginfo - the kernel's info line     <- the runner's entry line
  [08:57:14] ==> Setup                                    <- log.info, from inside the body
```

Three more measurements say why a second spelling would be worse than none.

*The word is taken twice over.* A `step` in this kernel is a `Step`: a row in the tree, an rc, a
duration, a `build/logs/<step>.log` and a line in the run transcript. And `phase` is the name of the
five delivery groups. A `log.step()` producing none of those would be named after all of them.

*si#174 moved where a body's output goes.* Since a step's body is captured into that step's pane, a
heading printed from a body no longer heads a phase of the run; it subdivides one step. Driven both
ways with the ticket's own five phases: printed inside one body they are five lines of text under a tree
with one row, one duration, one rc and one log file. Declared as five steps they are five rows, five
durations, five rcs and five log files, and the runner prints `==> Setup` for each of them anyway. A
phase in Simplon is a step, and a printed heading is a second phase structure the runner cannot see.

*si#190 discards the style.* The product's heading is `style="bold cyan"`, and captured lines have their
escape sequences stripped, so it arrives as plain text in the pane, in the step log and in the
transcript. The kernel could not offer the styled version regardless: `rich` is not a declared
dependency.

So a product that wants a heading inside a step body writes `print()` and `log.info("Setup")`, in the
kernel's own alphabet, timestamped, telling nothing apart from the runner's line except the two-space
indent that already separates every body line from its step. What a product wanting a heading for a
PHASE writes is a step. `tests/test_orchestrator_capturing.py` pins the whole entry line, clock included,
so this answer cannot quietly stop being true - the first version of that test pinned the `==>` marker
alone and stayed green against a runner rewritten to `print(f"==> {title}")`.

**What to do.** Nothing. `human_bytes_binary` is additive and no existing signature moves.

### The `why` chapter is a page, not an essay (si#186)

`why/why.md` was 3992 words and opened by announcing how it would take itself apart noun by noun. It is
now a short page carrying four claims - **Simple**, **Modular**, **Agnostic**, **Evolve** - with one
piece of evidence each rather than an adjective, plus the three things Simplon is explicitly **not** (not
a CI server, not a build system, not a framework you write against) and what it costs to run. The
noun-by-noun argument moved intact to [The design, noun by noun](../../why/the-design/), and
`test_why_chapter.py` moved with it: the same assertions over the same prose, against the file the prose
now lives in.

The old URL is unchanged, so no bookmark and no alias moved.

### The four worked cases start with what you type (si#186)

Each of `case-python`, `case-java`, `case-cpp` and `case-dotnet` now opens with **the command sequence a
reader can type**, in the order of the five verbs, with the support commands as hints beside the step
they help with. The dated evidence tables - every row labelled `run`, `derived` or `does not exist yet`
with the ticket or transcript behind it - are unchanged and sit directly below. **No row was relabelled;
moving a table is not re-verifying it.**

### `getting-started` is four commands (si#186)

The shortest path from nothing to a running command is now four numbered steps. The ignore block, the
starter manifest read line by line, shell completion and the product-name rules moved to [What `init`
wrote](../../how/what-init-wrote/), which is offered from the same section.

### The lookup chapters answer before they justify (si#186)

`with-what/rules.md` opens with the six rules in a table, one line each, linked to their own section.
`with-what/test-levels.md` opens with every key a gate takes and what it decides.
`with-what/phases.md` and `how/manifest.md` each open with a jump list for the question a reader
actually arrived with. The word counts barely move; what moves is how long it takes to find one fact.

### The site is in one language (no ticket)

`with-what/rules.md` stated the missing-tool rule twice: once as a German aphorism, once as its English
translation underneath. It was the only non-English prose on the site, measured by sweeping every page
for German function words and for umlauts. The English line stays and the German one goes, so a reader
never meets a sentence they have to skip.

**Nothing to do.**

## 0.11.0

**Three things a real run showed, and two that had quietly stopped being true.** The first three came
out of one screenshot and one sentence from the operator watching a build: none of them was a failure,
the run was correct and unreadable at the same time. The other two are a refusal that still offered work
it should no longer do, and a gate that had stopped covering what its name claims.

A minor rather than a patch: the state alphabet is a surface and one of its five characters changed,
what a refusal says is a surface, and so is what a gate covers.

### `simplon init` scaffolds a `.gitignore`, and three of its lines were never needed (si#155)

`simplon init` wrote nine files and none of them told git what to hide, so the first `build deps`
followed by `git status` offered an 80 MB commit: the python profile installs pytest and mypy into the
bind mount, because a `--user` container may write nothing else. Driving a scaffolded product through
`help`, `support toolchain python 3.12`, `build deps`, `build unit` and `build analyse` answers four
untracked entries - and the first of them arrives from `help`, before the product owns a command:
the launcher puts the orchestrator package on `PYTHONPATH` and the kernel imports it.

**The list came first, not the rule**, because the kernel writes files on both sides of that line.
si#102's `CMakeLists.txt`, `<product>.sln` and every `.csproj` carry a `DO NOT EDIT` header and are meant
to be COMMITTED, as are `nuget.config`, the generated completions, the generated workflows and the
generated CLI module. Those land among the sources and never under `build/`, which is why the block's
first four rules are anchored with a leading `/`: unanchored, `build/` would also hide a target
directory named `build` and with it a generated `CMakeLists.txt`. A test drives the real si#102
generators over a real tree and asserts git can still see all eight files they write.

**Two of the lines this repository has been telling products to add were never necessary, and it nearly
became three.** The 0.10.0 notes named `.simplon-toolchain`, `.mypy_cache` and `.pytest_cache` as "yours
to add"; only the first is, because pytest and mypy each drop a `.gitignore` holding `*` into the cache
they create and `git check-ignore -v` names that file as the rule.

A venv looked like the same case and is not. It writes the same self-ignoring file **only since CPython
3.13**, where `EnvBuilder` gained `scm_ignore_files` - `python:3.12.14` leaves a fresh venv with no
`.gitignore` at all, `python:3.13.15` writes one. The block was first shipped without a `.venv` rule, was
green on a 3.13 developer machine and red in CI on 3.12, and CI was the honest reading: the launcher is
written to survive a bare host and pins no host python. So `.venv/` is a rule, unanchored, which is the
one line that covers the launcher's venv wherever `--orch-dir` puts it and a gate's `suite:` venv as
well - and that, rather than an absence, is what makes one block right under both si#130 layouts.

**It appends, and it never rewrites.** si#129 put `init` at the repository root, so the `.gitignore` it
meets is usually somebody else's - refusing the whole scaffold over it would be wrong, and forcing over it
would be si#110 again, where a scaffolder round-tripped a manifest through a plain yaml loader and
forty-two comment lines did not come back. So the block is appended once, guarded by a marker line, and
existing bytes are never read for structure. Edit it, reorder it, delete half of it and the next `init`
leaves your version alone; `--force` does not reach it either. The cost is stated rather than hidden: a
stale block is never refreshed, which is the right way round for a file the product owns.

**The assertion is `git status --porcelain`, not a line in a file.** A pattern in the right file with the
wrong anchoring ignores nothing and no `in body` check can tell. So the proof is a scaffolded product,
committed, driven through the commands that write into it, with git asked what it can see - nothing - and
then asked again about the files si#102 generates to be committed, all of which it still can.

### The manifest publishes which top-level names are already taken (si#159)

`groups:` is refused when it names a group the platform's tree does not declare. Every other top-level key
is a product data section, and a report asked whether a typo in one of those names should be refused too,
since the section would simply not exist and the task reading it would behave as though the product had
opted out.

It is not refused, and the measurement is why. Every manifest this kernel can reach was read - its own
plus the six in other repositories - and of the seventy top-level keys in them, **none is read by nobody**.
Eleven are read by the product's own task bodies rather than by the kernel, and each was traced to the line
that reads it. A rule about unread keys would have a population of zero to protect and a sixteen per cent
false-positive rate by construction. An edit-distance rule does worse: `release:` sits one character from
the kernel's `releases:` and is a real, product-read section in two of the seven manifests, so the cheap
version of the check refuses two live products on its first run.

The premise did not survive either. A mistyped section is not silent: fourteen of the sixteen top-level
keys the kernel reads are named by the reader that wanted them, and `sietv:` instead of `site:` answers
`the 'site' section is missing or is not a mapping`. That is now driven rather than believed - every one of
the sixteen is exercised through a manifest on disk and a registered context, including the two whose
absence deliberately says nothing (`build:`, where no section is the normal case, and `env_var:`, which a
product selecting its environment by token alone never declares).

What was actually missing is on `how/manifest.md` now: **the sixteen names the kernel has claimed**,
with the task that reads each and what it carries. The product this was reported from builds three Windows
Server *releases* and learned that `releases:` was taken by reading `src/simplon/tasks/releasenotes.py`. A
reserved name findable only in the source is a trap with a delay on it. The table is held to the kernel in
both directions, and the modules that read a manifest are derived from the call sites rather than listed,
so a new reader cannot join without appearing there.

### `build:` is a group name and a section name at once, and the kernel says so now (si#172)

`src/simplon/tasks/buildfiles.py` reads `build:cmake-files`' and `build:dotnet-solution`' `targets:`
block out of a top-level `build:` section, and its own comment said that was safe because a command
group and a data section could never share a name. They already did. Measured over the same seven
manifests si#159 read, **two live products carry a top-level `build:` section of their own** - cleon's
holds `bundle:`, `ant:` and `site:`, secure-windows-images' holds `packer:` and `templates:` - and one
of them had written a comment to its own authors explaining the collision and telling them never to add
a `targets:` key. A product should not have to document the kernel's namespace in its own file.

What the collision costs was driven rather than argued, which is what decided the shape: both real
sections were put into a product that DOES place `build:cmake-files`, and the command was run. It wrote
the same three files as a product with no `build:` section at all, byte for byte. **There is no silent
empty model on this path**, and not by luck - si#102 made the source tree the declaration, so an absent
`targets:` withholds only the dependency edges a directory cannot show, which is exactly what the
normal case withholds. A tree that yields no target is still refused.

So the fix is a stated rule and not a new refusal. `build:` is the product's section, the kernel reads
exactly one key out of it, an absent `targets:` means the tree is the whole declaration, and inside
`build:` the word `targets` is the kernel's - cleon's Ant block is one rename from tripping it, with
`generate_targets:`, `compile_targets:` and `package_targets:`. Refusing a product's `build:` was ruled
out by si#159's own measurement (eleven of seventy top-level keys are read by product bodies in
repositories this kernel cannot see). Renaming the section is free today, since not one reachable
manifest declares `build: targets:`, and was still rejected: it moves the generators' input out of the
group that produces it, for a collision measured at zero cost.

Two refusals changed their wording, because both claimed a section the kernel shares: a `build:` that
cannot hold a key no longer says what the product's section "must hold", and a `targets:` of the wrong
shape now says whose name it is and which key to rename. The manifest page's `build:` row said
`support:toolchain`, which reads `groups: build: commands:` and never the data section - si#172's own
confusion, in the documentation written to end it - and the row is derived from the catalogue now.

### The running row stops reading as two arrows (si#162)

`STATE_ICON[RUNNING]` was `▶`, and `▶` is exactly what Textual's `Tree` puts in front of a collapsed
node. A running row with steps under it therefore rendered

```text
├── ▶ ▶ build.prep   13m51s…
```

- two identical arrows, two unrelated meanings, on precisely the rows that carry work. It is `↻` now.

The choice is a glyph nobody else draws, and the alphabet it was checked against was read out of the
pinned Textual rather than assumed: the two node icons, plus every guide variant in `Tree.LINES` -
`│ └─ ├─` by default, `┃ ┗━ ┣━` under a bold row style, which is reachable because a failed row IS bold.
The other four were held to the same list instead of being taken on trust, and the pane was rendered at
100, 40 and 24 columns to confirm a narrow terminal changes the guides not at all. A test now asserts
the whole table is disjoint from that alphabet, so the next glyph anybody adds cannot re-open the
collision quietly.

**Static, and that is a constraint rather than a preference.** The same table renders the headless rows
a CI log carries and the `run-transcript.log` somebody attaches to a ticket. A spinner would read better
in the tree and be wrong in both, so `STATE_ICON` keeps producing exactly one plain character - asserted
in each of those two artefacts, alongside the existing "no markup, no escape" checks.

### The pane comes back to the tail, and an aggregate stops being a snapshot (si#162)

*"When I change the view it loses its place. Above all you cannot see the latest state while something
is running."* Two separate defects under one sentence, and si#144's backlog was neither of them - the
lines were all there, all thirty-seven of them.

**Where the pane was POINTED was wrong.** Leaving a running step remembered a y offset; the step had
five lines at the time, so the offset was 0 and it was also the end. Coming back to thirty-seven lines,
`scroll_to(y=0)` is the top - the pane showed `line 1` while the step was at `line 65`. Worse than one
stale screen: the sticky bottom asks whether the reader is at the end before every write, so from that
moment it never caught up again. Being at the tail is a relationship to output that has not been written
yet, so it is now remembered as one and restored as one.

**And an aggregate's listing never moved.** With the cursor on a parent row while its child streamed,
the rendered pane was byte-identical over a second and a half in which the child produced thirty more
lines. Two causes at once - the listing said `(running)`, which cannot change, and nothing repainted it
between step boundaries, which is the one event a long step does not produce. A running child now
carries how long it has been running, and the same one-second beat that drives the row counters
repaints the pane when its text really changed. The root of a plan is somewhere you can watch a run
from.

Both were reproduced before they were touched, with a real child through the real stream reader and the
cursor moved deliberately, and both tests were seen red against 0.10.0 first.

### The flat-form refusal names the way out instead of printing it (si#85)

The renderer served a measured-empty population. All six manifests that install this kernel have been off
the flat form since 0.4.0, the seventh flat one does not install it at all, and si#56 had just found that
the renderer carried a property that had been mis-documented since the day it was written. That is the
shape of a second source nobody reads: correct-looking, unexercised, and drifting from the thing it
describes.

**The refusal itself survives, and the argument for it was never rebutted.** A population is not the set
of possible inputs, and a new consumer can arrive with an old manifest. Without the refusal that manifest
dies further down as a missing key on some node, which names neither the shape the file is in nor the
release that abolished it. Roughly forty lines buy that, and they stay.

What the message says now, in place of the block:

```
this manifest is written in the flat command form, which no longer loads: the form was abolished in
0.4.0 and this kernel is past it.

What says so here: group(s) 'build' name commands directly, with `impl:` on them; task(s)
'docs:reference' are keyed by a platform coordinate; an `import:` section makes catalogue coordinates
available.

What it becomes:
  - a command is an INSTANCE of a task: declare the body once under `tasks:` and let the command point
    at it with `task:`, under `groups: <group>: commands:`
  ...

The tree form is documented at https://marcozwyssig.github.io/simplon/how/manifest/ - "The command
tree" for the shape, and "The flat form, and how to leave it" for this migration in particular. Nothing
here rewrites the file for you: the sections have to be edited by hand, which is also the only way your
comments survive the move.
```

The detection is unchanged: the same four shapes are still found together, and the same manifest is still
refused before any other check can report a symptom of it instead.

**Nothing to do unless you have a flat manifest**, and if you do, [The
manifest](../../how/manifest/#the-flat-form-and-how-to-leave-it) is now where the migration is
written down. That page grew the worked example the renderer used to print, plus the seven things to know
while converting - including the one the renderer could never do for you, which is carry your comments
across.

### `test all` runs every test again (si#156)

si#89 moved the release-notes guard out of simplon's own pytest suite and into the catalogue coordinate
`test:release-notes`. That was right, and it had a side effect nobody stated: **the check left the local
gate.** `./simplon.sh test all` was the pytest suite, `test release-notes` was a command only `ci.yml`
invoked, and a developer running the gate this project tells them to run learned nothing about their
missing notes until after the push. A command named `all` whose help says "Run every test" was not every
test.

The pytest leaf is called **`test suite`** now, and `test all` is an impl-less **aggregate** over it and
`test release-notes`. Nothing was reimplemented: the aggregate reaches the same command `ci.yml` reaches,
so there is one implementation per verdict, invoked from two places rather than written in two. That is
the rule `typecheck-python` already carries in the manifest, and a pytest test that shelled out to the
guard would have broken it.

`stop_on_failure` stays at its default, and here that is the load-bearing half: both steps run, both
verdicts print, and the aggregate takes the worst rc, so a red suite cannot hide the notes verdict and a
missing section cannot hide the suite. The notes guard costs **0.34s** against the suite's 55s, so the
local gate is the same length it was.

`ci.yml` still names the four leaves rather than the aggregate. A GitHub job stops at its first failed
step, so putting the aggregate first would place the prose gate in front of the type gate and the wheel,
which is exactly what si#89 refused when it put that step last.

**What to do about it.** For simplon itself, nothing. For a product that has adopted the coordinate: the
mechanism is `depends_on`, which the kernel already had, so folding the guard into your own `test all` is
two manifest lines and no new coordinate. Give your pytest leaf a name of its own, then let `all` depend
on it and on `release-notes` - a command either instantiates a task or plans other commands, never both,
which is why the leaf has to be renamed rather than extended.

Two things worth knowing beyond the change itself. `release.yml` runs `test all`, so the release path now
checks the notes too, and a tag whose section nobody wrote stops the publish rather than following it.
And `tests/test_type_gate.py` gained an assertion: its rule "any job that runs the suite runs the gate"
was a single command string, and renaming the command in `ci.yml` left every assertion in that file green
while the rule matched no job there at all. It asks about the predicate as well as about the gate now.

### A Windows CI log gets the verdict instead of a traceback (si#161)

`run_headless` ends by printing the tree in the glyph vocabulary it shares with the TUI. On Windows a
stdout that is not a console defaults to the legacy code page, and four of the five glyphs have no
cp1252 encoding at all - `↻` since si#162 among them - so the runner raised `UnicodeEncodeError` **at
the moment it reported its verdict**, after every step had run and the exit code was already decided. A
green pipeline came out of CI as a traceback and a non-zero exit, on exactly the path a CI runner and a
piped run take.

The runner now asks the stream what it can carry and prints the ASCII twin of the same table when the
answer is "not this": `pend`, `run`, `ok`, `fail`, `skip`, padded so the labels still line up. **A
terminal that can draw the glyphs keeps getting them** - nothing is flattened for everyone because one
platform cannot encode a tick, and `errors="replace"` was refused outright, because `?` loses which
state the row was in and a verdict that reads `?` is worse than a crash that is at least visible. Each
fallback spelling is a prefix of the state's own word, which is the property the test asserts; "it is
ASCII" would be satisfied by `+` and `-` too, and neither says anything to a reader.

The decision sits at the one print that reaches a stream the kernel did not open, asked once per run.
Reconfiguring `sys.stdout` to UTF-8 at startup was the alternative, and it was rejected for its blast
radius: it changes the encoding of a stream the kernel does not own, for every other writer to it, to
fix one runner's five characters. **A product needs no change** - a composition root that already
reconfigures its streams keeps working and simply never reaches the fallback.

The run transcript is untouched: `steplog` writes it `encoding="utf-8"` by name, so the file a reader
attaches to a ticket keeps the glyphs whatever the console can show, and a test now says so. si#162's
disjointness assertion covers the second table too, per character, because its spellings are words.

### The type gate joins the local gate, and a step that could not fail leaves the release (si#163)

si#156 gave `test all` its name back over the release-notes guard and left the type gate out on purpose,
because folding it in changes what `tests/test_type_gate.py`'s central rule is *about*. It is in now:
`./simplon.sh test all` plans the pytest suite, then `test:typecheck-python`, then the notes guard.
Measured on this tree it costs 3.4 s the first time and 0.6 s with mypy's cache warm, against some 60 s
of suite - so the command this project tells a developer to run is every test again, at no price worth
naming.

**The rule is narrower rather than gone.** *Any job that runs the suite runs the gate* had two halves,
and the aggregate takes one away: a job spelling `test all` cannot miss the gate any more. The other half
is the shape `ci.yml` deliberately has - it names the **leaves**, because a GitHub job stops at its first
failed step and the prose gate has to come last - and a job built that way still owes the gate a step of
its own. So the question moved from *does this job name the gate* to *does it reach it*, answered by
expanding each step through the manifest plan instead of matching a table of spellings. A table would be
si#156's defect one level up: it would go on saying `test all` carries the gate on the day somebody edits
that `depends_on:`. A separate assertion holds that claim by itself, so the cause is named rather than
the symptom.

**And `release.yml` lost a step.** It runs `test all`, which now carries the gate, so the
`test typecheck-python` step behind it could only ever run when `test all` had already been green - which
means the gate inside it had already passed. A check that cannot fail is the shape this repository hunts,
so it went rather than stay looking like a guard. What stops a publish is unchanged: a type error stops
it, one step earlier in the file, with the same verdict and the same message.

**One thing si#163 expected and did not find.** The ticket noted that mypy's exit codes would collapse
into the aggregate's 0/1 the way pytest's did. They were collapsed already: `tasks/typecheck.py` ends a
failing run on `log.die`, which is `SystemExit(1)`, so mypy's 1 for findings and 2 for a usage error had
never reached a caller in the first place. There was nothing left for the aggregate to flatten.

Nothing to do for a consuming product: `test:typecheck-python` is unchanged and this is simplon's own
manifest. What is worth copying is the shape - if your `test all` is an aggregate, the gate belongs in
its `depends_on:`, and the assertion that it is there belongs beside it.

### A merge source that is the destination is refused by name (si#138)

`allure.merge_results` copied every non-result file with `shutil.copy(f, dst/base)`, so a product that
declared its own results directory as a merge source copied a file onto itself and got
`SameFileError: '.../ctest.xml' and '.../ctest.xml' are the same file` - a `shutil` traceback three
frames down, naming neither the manifest key nor the directory, out of the one module that names the
offending key in every other refusal. It is reachable through `report.merge:` and, since si#133, through
a gate's `results_from:`, and both are plausible misreadings of *the directory the results are in*.

**The crash was the smaller half.** Measured on 0.11.0's tree before the fix: a self-source holding
`*-result.json` never reached `shutil.copy` at all. It reached the tag-and-rewrite branch, which wrote
each file back over itself and counted it - so a gate whose own runner wrote nothing reported `merged 3
files from 1 of 1 declared source dirs: 3 tagged parentSuite=Unit` and passed, over three results an
earlier gate had left in the shared directory. That is precisely the green-over-nothing si#133 exists to
prevent, reached through si#133's own key.

**A fourth fate, not a fourth flavour of skip.** The three the merge already had - a missing source
counted, a subdirectory named, a stale file named - all describe the world at merge time, and each can be
right on the next run with nobody editing anything. A source that is the destination describes the
*declaration*: it is true on every run and only an edit fixes it. So it is refused by name, and it
contributes nothing at all - not a present source, not a case, not an uncountable file - which is what
keeps `Merge.contributed` from going green over somebody else's evidence. The line says which directory
and what to do:

```text
nothing merged: 0 of 1 declared source dirs present; 1 declared source dir is the destination itself and
was not merged (…/tests/reports/allure-results) - those files are already at the destination, so nothing
travelled and none of them counts as this merge's evidence. Name the directory the runner writes into,
or drop the key
```

It is **not** a load-time refusal, and that was measured rather than argued: the destination is not one
directory. `results_dir` answers `allure-results` for a canonical run and `allure-results-filtered` for
an exploratory one, so the same declared path is the destination on one run and an ordinary source on the
other. A rule at load time would have to forbid a manifest that works in order to catch a fact that is
only true at run time. It is not an exception either, for the reason si#62 already wrote down one case
across: the archive is not damaged by this, so raising would destroy a report that is otherwise complete.
The report step now renders as usual and warns.

**Nothing to do.** A product that declares a real source directory behaves exactly as before. A product
whose `report.merge:` or `results_from:` names its own results directory sees a warning instead of a
traceback, and a gate that named it goes red rather than green - point the key at the directory the
runner writes into, or drop it.

### The pane's scroll tests wait for the frame Textual defers the scroll to (si#169)

si#162's own guard,
`test_coming_back_to_a_running_step_lands_on_its_tail_and_goes_on_following_it`, turned five unrelated
pull requests red in the two days after it was written, and a rerun of one identical commit failed
again. **The property it guards is intact; the test was reading one frame too early, and so were three
of its four neighbours.**

Read out of the pinned Textual 8.2.8 rather than guessed: `Widget.scroll_to` and `Widget.scroll_end`
move nothing at the moment they are called. Both end in `call_after_refresh` unless `immediate=True`,
and the framework says in that branch why - the layout has to settle first or `max_scroll_y` is not
the real one, which is the very number si#162 was about. The screen drains those callbacks only after
a frame and refuses to drain them at all while a repaint is outstanding, which is the state a
cleared-and-rewritten pane is always in. A bare `await pilot.pause()` sleeps one `SLEEP_GRANULARITY`,
20 ms, and hands back, against a screen update timer at 1/60 s.

**Reproduced before anything was touched, and the reproduction is the useful part.** The full suite
went green 12 times of 12 on this machine and the module alone 30 of 30, which is what makes a flake
look rare and unfixable. Under four competing CPU hogs it is not rare: the ticket's test went red in 8
of 40 runs and again in 10 of 40, on the assertion the ticket quotes, and the same load found three of
the four neighbouring scroll tests flaky on unmodified main too. That is also what the CI runner is,
since it executes two suites at once.

**It is the test and not the runner, and that was measured rather than argued.** Under the same four
hogs the pane reached 61 of 61 between 3.0 and 11.1 ms after the read, every time, inside one 60 Hz
frame. Nobody watching a terminal sees that, and the one alternative inside the runner -
`scroll_end(immediate=True)` - is what Textual's own comment rules out, because the layout has to
settle before `max_scroll_y` means anything. Nothing in the runner changed.

**There were two races and not one of them twice.** Waiting on the deferred scroll still left three
neighbours red over 120 loaded runs, all three at their pane's *maximum* offset - the signature of the
app's own scroll landing after the test's. The cursor move only assigns a line number; the highlight is
posted and bubbles, and the pane is repainted on the app's own account by a step starting and by the
one-second aggregate tick. A test that scrolls the pane by hand now first drains what the app already
asked for, deterministically rather than by waiting.

**And two of the new waits were at first satisfied by the wrong pane**, which is the failure mode a
poll introduces and the reason both are recorded in the file. Being at the tail is trivially true of a
pane holding three lines, so waiting for the tail alone returned instantly with the *previous* step
still on screen; and the round trip's second wait was satisfied by a pane neither cursor move had
reached, going green 2 of 20 runs against a deliberately broken runner. Both waits now name the row the
pane has to be showing.

Not a longer sleep, not a retry, not a weaker assertion: every original assertion is unchanged and
every one was seen red. Five properties were broken in the runner in turn, and each test failed 20 of
20 loaded runs against its own - the round trip among them, which the row-naming wait took from 18 of
20 to 20 of 20. The two reads that assert a scroll did **not** move are deliberately left on a bare
pause, because a poll cannot wait for a negative; each was red in 10 of 10 idle and 20 of 20 loaded runs
against the regression it exists to catch, which is why neither grew a wait it cannot justify. All five then survived 150 loaded runs with nothing red.

### Steps that do not have to wait for each other can say so (si#147)

Every step of a plan ran after the one before it. An aggregate whose dependencies are genuinely
independent - five device images, four test levels - therefore cost their sum, and the manifest had no
way to say otherwise. `parallel: true` on an aggregate is that way: its dependencies run at the same
time, and whatever follows it in its own parent's list starts when all of them are done. That is the
join, and it needs no new key - `depends_on` already means "after", and this is the one place it stops
meaning it. Measured on a four-step plan of real subprocesses: **3.67s sequential, 1.81s with the flag**,
the fan costing what its slowest member costs instead of what all three cost.

**Declared and not derived, which was the first question and it was settled by counting rather than by
preference.** A dependency graph already states what must come after what, so deriving parallelism from
it - run everything that has no edge between it - needs no new key at all and would have been the better
answer. Across the six manifests this kernel can reach, 541 pairs of planned steps have no edge between
them, and **466 of those would break if they ran together**. The reason is uniform: an aggregate's
dependencies are a LIST, and the order between siblings is stated by their position in it and nowhere
else. Simplon's own manifest says so in prose - *"Siblings execute in list order, so [reference, site] IS
the edge"* - asbundle's build chain says *"in the order listed"*, and the kernel's own idiom for chaining
two steps under the impl-XOR-`depends_on` lock produces exactly such a pair on every chained build. A
derived executor would have published a website before writing the page it publishes, and run a compiler
inside an image that did not exist yet, in four products at once. So the flag is opt-in and its default
is precisely the behaviour every existing manifest already has.

**Three decisions that come with it, each stated rather than discovered.** A step already running when a
sibling fails is left to finish: a killed subprocess exits non-zero and that number cannot be told from
the step having failed on its own, which is this project's recurring defect manufactured on purpose. The
members of one fan are never skipped for each other either - `parallel:` is the declaration that none of
them needs another, so a failure in one does not make another's work doomed - while the work after the
join is skipped by `stop_on_failure` exactly as before. And the exit code is not "the last one wins":
it was already derived from every step's final state, so two simultaneous failures are two entries in the
report and one return code.

**How many run at once is the machine's answer, not the manifest's.** A manifest travels between machines
and a container count does not: `SIMPLON_MAX_PARALLEL` sets the bound, and the default is four or the CPU
count, whichever is smaller. Four because the work in a fan is whole subprocesses that each already use
every core they can find, so the number is about how many daemons and caches are in flight rather than
about CPUs.

**Two defects a code review found, both of them the same shape as the one this feature refuses.** A fan
in which two branches raise at the same time re-raised one and dropped the other with no trace anywhere;
an exception carries one cause, so the ones that are not raised are logged. And a raise in the MIDDLE of
a fan used to swallow the output of the branches after it - the flusher stopped at the hole the crashed
step left, so a step that had run to completion and captured its output contributed nothing to the log.
The buffering that makes a fan readable would have destroyed exactly the evidence a crash needs. A fan
now flushes what it has when it ends, and names the hole rather than skipping over it. The remaining
half - a step that raises is left in `RUNNING` for ever, and the run then loses its tree, its failure
report and its transcript - is older than this change and is tracked as si#182.

**The output was the half expected to hurt, and only one of the two runners felt it.** In the TUI it
needed nothing: si#144 had already put each step's own lines in `Step.live`, so a second stream is a
second backlog and the pane shows the highlighted one. si#148's status bar had been built plural on
purpose and already names two running steps and counts the rest. What did change there is following -
it stops at a fan rather than dragging the cursor between eight rows that started in the same second,
and `f` still goes to a running step on demand. A CI log is one file, so the headless runner buffers a
fan's steps and prints each block whole, in plan order, whichever branch won the race: the same bytes a
sequential run produced, in the same sequence, arriving later. Nothing outside a fan is buffered at all.

### The site is divided by the question you arrive with, not by who you are (si#170)

Eighteen pages sat in two sections named after an AUDIENCE - "Using Simplon" and "Building on Simplon" -
so somebody who wanted to know why any of this exists first had to decide which of the two they were.
That is a question about the reader, and the reader is the one person who cannot answer it yet. The
division is now by question: **Why** it exists, **What** it looks like, **How** you work with it, **With
what** you look things up, and **When** each version went out.

**"How" is wider than installation, and that is a decision rather than drift.** The obvious reading -
how means install - leaves `Writing a task`, `The manifest` and `Task and command` nowhere honest to go.
They explain, so filing them under lookup is a lie about what the page does, and they are not
installation either. So How is "how you work with it", and With what keeps only the pages you open at a
heading and close again.

**The labels are English because the site is.** The five questions were picked in German, where they all
begin with the same letter - Warum, Was, Wie, Womit, Wann - and that is a property of the language, not
of the structure. The structure is the five questions and it survives translation; a navigation entry a
reader has to translate first is not doing the one job a label has.

**Every published URL that moved still answers.** `aliases:` in each page's front matter emits a
redirect from the old path, so the eighteen chapters keep their old addresses, and the two old section
roots land on the front page, which is where the five questions are now offered. Nothing you have
bookmarked or linked into goes to a 404, including the links into these notes.

**One place in the kernel prints a site address, and it moved.** The flat-form refusal (si#85) sends a
product whose manifest just failed to load to the chapter that documents the tree form, by its full
published address; it now names `how/manifest/`. A sweep of `src/` for hard-coded site URLs found that
one and nothing else. The README's pointer to the release procedure moved with it.

**What a product has to do: nothing.** No command, no manifest key and no task changed. What did change
beside the pages is where simplon's own manifest writes the generated command reference - it is
`docs/site/content/with-what/commands.md` now - and that is simplon's own product data, not a kernel
default.

The guards moved differently from the pages. Twelve suites used to spell a chapter's section into a path
of their own, so one re-division made twelve unrelated suites red for the same reason and each had to be
told the new answer separately. They ask `sitepages` for a page by its FILE name now, which is the part
a re-division does not touch. Two of them lost half an assertion and say so in place rather than
quietly: a `weight:` orders within a section, and a chapter and the pages it defers to no longer always
share one.

### The site lives under `docs/`, and a product that says nothing lands there (si#183)

`docs/` is the documentation root, and simplon's own site was not in it: the Hugo sources sat at `site/`
in the repository root while `docs/` held only `superpowers/specs` and `superpowers/plans`, so one
repository answered "where is the documentation" in two places. The sources are at `docs/site/` now -
`content/`, `hugo.yaml`, and the `go.mod` / `go.sum` that hold the pinned theme version. The published
site is unchanged: `base_url` did not move and every URL it serves is the one it served before, because
only the source directory changed.

**What a product has to do: nothing, and that is not a figure of speech.** `site: source:` now DEFAULTS
to `docs/site` instead of being required, so a manifest that names a path keeps exactly what it named and
a manifest that says nothing lands on the convention. Nothing is refused that was accepted before.

The refusal was considered and dropped, and the census is why. Measured over the same population si#159
and si#172 used - every manifest this kernel can reach: simplon's own, the five in
`simplon.surface.CONSUMERS`, and secure-windows-images:

| product | `site:` section | `source:` |
| --- | --- | --- |
| simplon | yes | `docs/site`, now by default and absent from the manifest |
| cleon | yes | `site` |
| biz-cockpit | yes | `docs/website` |
| agile-cockpit | no | - |
| asbundle | no | - |
| netctl | no | - |
| secure-windows-images | no | - |

Three of seven declare a site, and the three disagree. A kernel that insisted on `docs/` would have
refused two products that have done nothing wrong, on their first run with a new kernel - the expression
rule si#53, si#85 and si#159 each declined to write, and the one kind of refusal the census asks a reason
for.

**So who is a default for, if all three existing products name the key?** The fourth. A product that gets
a website from here on writes four keys instead of five and lands on the convention without having read
about it, which is the only moment a convention is cheap to adopt. Simplon is its first consumer rather
than a product that happens to agree with it: its own `site:` section carries no `source:` line, so every
`build docs` in this repository exercises the default.

**`site: output:` deliberately does not get one, and the asymmetry is the point.** By consumer agreement
it has the better case - two of the three declare `build/website` and only cleon differs - but `output`
is handed to `shutil.rmtree` before every build. A default there would recursively delete a directory the
product never typed, the first time somebody forgot a key. `source` is only ever read. The kernel may
assume where to look; it may not assume what to delete.

What moved beside the directory is every path that named it: the manifest's `site: source:`, the
`docs:reference` output and the `releases: page:`, four `.gitignore` lines, seven places in the suite
that spelled the content tree out for themselves, and the module path in `go.mod`. The link checker
walks every page and every fragment after the move, which is what says the move did not break the site
rather than that it looked fine.

**`tests/sitepages.py` calls itself the one place the site's shape is described, and it was not.** Six
other test modules carried the path again, in four spellings the same sweep does not catch at once:
`ROOT / "site" / "content"`, `Path(__file__).parents[1] / "site" / "content"`, `ROOT / "site" /
"hugo.yaml"` and `root / "site"` inside a list comprehension. Two of the six went red and named
themselves - one through its own vacuity guard, *"no page links into this chapter any more"*. The sixth
went GREEN and stopped covering anything: `test_surface.py`'s si#51 assertion reads every page of this
site for a repository named as a consumer that is not one, and `Path.rglob` over a directory that is no
longer there yields nothing and raises nothing, so the check kept passing over 25 pages it had stopped
opening. Measured by planting one of the names its own census has measured NOT to use this kernel into
`why.md`: green before the path was repaired, red after, naming the file. That is the defect this
repository calls a verdict that cannot fail, and a rename is how it arrives.

It then went red on these very notes, which had named that repository as the example. Both halves are
the guard working.


## 0.10.0

**A C++ or a .NET product stops writing its build files by hand.** 0.9.0 gave every product one pinned
toolchain and one uniform way to run it over its tree; this release produces the files that toolchain
compiles. The two halves meet in the tree and nowhere else - two coordinates, no new subsystem.

A minor rather than a patch: two catalogue coordinates are a surface, not a repair.

### Two coordinates that write a product's build files (si#102)

`build:cmake-files` writes one `CMakeLists.txt` per source directory plus the root file that adds them.
`build:dotnet-solution` writes the `.sln` and one `.csproj` per project. Both are **declared, not
placed** - a product without the language never sees the command, and a product whose build outgrows the
shapes below keeps its hand-written files and declares neither. Nothing degrades; it does what every
product does today.

**The tree is the declaration, and the manifest is only the exception.** `src/<name>/` holding sources
is a library, one holding a `main.cpp` or a `Program.cs` is an executable, each `tests/<name>_test.cpp`
is one ctest case, and a directory under `tests/` is a test project. The one thing a directory cannot
show is what a target depends on:

```yaml
build:
  targets:
    net: { depends: [core], include: [vendor/asio/include] }
```

Guessing that from include paths was considered and refused - it reads a preprocessor approximately, and
an approximate answer in a build file fails at link time, in a message about symbols rather than about
the manifest. A `targets:` key naming no target is refused by name, with the targets that do exist
listed, because a typo there is otherwise silent and silently does nothing.

**What they write is committed, so it has to be deterministic.** Every list is sorted, and a solution's
GUIDs are derived with `uuid5` from the project's path relative to the product root rather than
generated: a `uuid4` would put a new GUID into the diff on every run and make the committed decision
unusable within a week. Each file carries a two-sentence `DO NOT EDIT` header, and the generator
overwrites without asking - deliberately the opposite of `support:toolchain`'s never-clobber rule,
because a manifest is a product's own statement and a `CMakeLists.txt` is a rendering of one. Reverting
a statement would be wrong; reverting a rendering is the point.

**Driven, not asserted, and that is why 0.9.0 exists at all.** `tests/test_buildfiles_e2e.py` generates
a real tree, runs `configure`, `compile` and `ctest` in the profile's own `silkeh/clang:19`, executes
the binary, and does the same for `dotnet build` in `mcr.microsoft.com/dotnet/sdk:9.0`. It earned its
place on the first run: the .NET half targeted `net8.0`, which BUILDS in a 9.0 SDK image because the
targeting pack is restored from NuGet, and then refuses to run - `You must install or update .NET to run
this application`, rc 150. It targets the framework the SDK image carries now.

One thing to know before adopting the CMake half: `add_subdirectory` puts a target's output under its
own directory, so an executable declared in `src/<name>/` lands at `build/src/<name>/<name>` and not at
`build/<name>`. A `deploy up` command that runs the binary has to name that path.

### A product can hand a package over, and a second one can take it (si#127, si#128)

Both languages could compile in 0.10.0's uniform build and neither could give the result to anybody.
Five coordinates close that, and they are two different answers because GitHub Packages gives two
different answers.

**NuGet is an ordinary registry.** `release:nuget` packs the declared project and pushes it to
`nuget.pkg.github.com/<owner>`; `build:nuget-config` writes the `nuget.config` a consumer restores
through, and `build:nuget-restore` runs that restore with the credential the feed wants. All three read
the manifest's existing `artifacts:` section - there is no new top-level key.

**The generated `nuget.config` is meant to be committed and holds no token.** What it holds is
`%GITHUB_TOKEN%`, which NuGet expands from the environment when it reads the file. The resolved token
reaches the container as a `--env-file` created 0600 and deleted in a `finally`, never as
`-e NAME=VALUE`, and never on a command line: measured, a push against a source that already carries
credentials needs no `--api-key` at all.

**Conan is not a registry there, and the docs say so in as many words.** GitHub Packages serves npm,
RubyGems, Maven, Gradle, NuGet and Docker/Container - and no Conan. So `release:conan` is a
**transport**: `conan cache save` writes an archive, the coordinate moves it into a registry as an
ordinary OCI artifact, and `build:conan-cache` pulls that exact tag back for the product's own
`conan cache restore`. No remote resolution, no version ranges, no graph solved remotely. Whether Conan
could do better by itself was measured rather than looked up: `conan remote add` in Conan 2.32.0 accepts
one remote type, `local-recipes-index`.

The whole loop was driven end to end rather than asserted over an argv - published, then resolved from a
second project, and for Conan restored into an empty cache and built against. [Handing a package
over](../../what/handing-a-package-over/) is the chapter. Nothing to do: five declared coordinates, and a
product that declares none of them is unchanged.

### The help screen names the simplon that is answering (si#125)

`<product> --help` rendered byte for byte the same screen whether the kernel behind it was a released
wheel from PyPI, an editable checkout on the same machine, or a version pinned two releases ago. Both
facts existed the whole time - `simplon.__version__`, and `importlib.metadata` knows the distribution -
and neither was ever printed. The root app's epilog now carries one line under the command panels:

```text
assembled by simplon 0.9.0.post1.dev8+g4b69283dc.d20260909 (editable install, /tmp/wt-125/src/simplon)
assembled by simplon 0.9.0.post1.dev8+g4b69283dc.d20260909 (/tmp/wheelvenv/lib/python3.13/site-packages/simplon)
assembled by simplon 0.0.0.dev0+unknown (no installed distribution, /tmp/bare2/simplon)
```

It reads *assembled by* rather than a bare version because the line sits under the **product's** own
commands, where a number alone would be read as the product's. The editable marker comes from PEP 610
`direct_url.json`, which is what pip records for `pip install -e`, rather than from the shape of the
path. Every half degrades to a phrase instead of raising - a help screen that fails because the tool
could not introspect itself is worse than one that says *unknown* - and a product that declares its own
epilog keeps it, with the kernel's line below it. Top-level app only, and no `--version` flag comes with
it. Nothing to do.

### The C++ model can say what a target IS (si#131, si#132, si#134)

0.10.0's generator read a tree and wrote build files; it could not be told what it was looking at. A
directory one level down was invisible, a library was static because nothing said otherwise, an include
path was `PRIVATE` so no consumer inherited it, and a co-located unit test was compiled INTO the library
it tested. That last one shipped test code and its framework's symbols inside the artefact, and no run
said a word about it.

**A nested directory folds into its parent target.** The alternative - promoting it - has to invent a
name, and every invented name collides in the flat namespace that `depends:`, `add_subdirectory` and the
solution GUIDs already share. Folding invents nothing, matches what the .NET SDK's own glob does, and is
the only default a product can escape by moving the directory.

**The location names the test level.** `src/<target>/<name>_test.cpp` is a unit test and is lifted out
of its library; `tests/` holds system and acceptance tests. Levels are ctest LABELS, so `ctest -L unit`
really selects.

**A build type, and no new key for it.** `support:toolchain` already scaffolds the profile into the
product's manifest, so the argv IS the key - `RelWithDebInfo`, changeable where every other toolchain
decision is made. Nothing is written into the generated `CMakeLists.txt`, because a committed
`set(CMAKE_BUILD_TYPE ...)` would decide it for every consumer of that tree forever.

The proof is at the artefact, not at the generated text: `file` distinguishes the shared object from the
archive, `with debug_info` distinguishes a debug build from one without - and it is the only thing that
does, because a build with NO build type is already `not stripped` and `nm` still lists its symbols. The
archive is read to confirm it does not carry the test's object. Each of those was seen red first.

**Nothing to do**, unless a product already relied on a nested directory being ignored.

### A gate names where its results landed, and an empty level goes red (si#133)

`allure.merge_results` was always technology-agnostic, and a product could reach it only by writing an
`impl:` gate in Python. A gate now declares `results_from:`, naming the directory its own runner wrote
results into, and the kernel merges it after the runner ran.

**A level that contributed nothing is red.** That is the whole point: an Allure report rendered with a
level missing looks exactly like one where the level passed. The kernel counts TEST CASES rather than
files, because a runner whose selection matched nothing writes a file and exits 0 - `ctest -L
<nothing>` does exactly that, and so does `dotnet test --filter` matching nothing.

The counting table is closed and its default is open: a format the kernel cannot parse counts as a
contribution rather than as an absence. Allure reads more formats than this kernel will ever know, and
calling a level empty because the checker could not read its evidence is the same defect pointing the
other way.

Measured while building it: the pinned Allure image carries `junit-xml-plugin`, `xunit-xml-plugin` and
`trx-plugin`, and raw allure-results JSON mixes with JUnit XML and TRX in one directory. The .NET SDK
image ships the TRX logger and no JUnit logger.

**Nothing to do.** A gate that declares no `results_from:` behaves exactly as before.

### A command gate can finally name the command a C++ or a .NET level has (si#136)

si#106 gave a gate a `command:` key so that a product whose test runner is a containerised toolchain
gets a verdict instead of a bare exit code. It could not name a `toolchain:run` command - the one command
such a product actually has. `run_toolchain`'s first parameter is a `typer.Context`, a gate refused any
body that took one, and every test behind si#106 resolved to a context-free stub, so the feature was
green over a case it could not do while both case chapters described the shape.

**A gate is not a CLI invocation, so it hands such a body what it truthfully can and nothing else.** A
`GateContext` carries the path of the command the gate is running - which the manifest names, and which
is the only thing `run_toolchain` reads off a context, to say which command a broken `with:` block was
read from. A body reaching for the rest of a Click context (`args`, `params`, `obj`) is asking a gate for
a command line it does not have, and is told so by name rather than handed an invented empty one.

**The gate-names-itself loop is now refused as itself.** It used to ride on the context rule, which was a
different statement wearing its clothes - and measured, it did not even hold: a product body that takes
no context and calls `testrun.accept()` passed the check and recursed until the interpreter stopped it.
That indirect case is recorded rather than patched here; the direct one is refused by name, at resolve
time, before a clearing gate has emptied anything.

**Driven, not asserted.** `tests/test_suites_command_gate_e2e.py` compiles a real CMake project in
`silkeh/clang:19` and runs a real `ctest` through a real gate: green, red carrying ctest's own rc of
**8** rather than 1, and a tree that does not compile stopping at the preamble with the stale binaries
untouched. Two quoted refusals on `with-what/test-levels.md` were repaired on the way - one listed a
parameter set `run_toolchain` does not have and was unreachable for it anyway, the other named a
required-parameter refusal that body cannot produce - and `tests/test_test_levels_refusals.py` now builds
them from the code that raises them.

**Nothing to do**, unless a gate of yours relied on a context-taking command being refused.

### simplon init reads what the repository already knows (si#129, si#130)

The product name argument is now OPTIONAL and defaults to the `origin` remote's repository name, falling
back to the working tree's root directory name. The argument still wins. A name that cannot become a
launcher filename and a shell token - `Ops Tools`, `my.ctl` - is REFUSED with the command that fixes it,
never mangled into something that half works, and `init` outside a repository says so and names the
argument rather than tracebacking.

The orchestrator block's default is now `deploy/provision/orchestrator`, which is where every product
that exists already puts it. `orchestrator/` remains available as `--orch-dir orchestrator`.

**A credential leak fixed on the way.** The remote URL is quoted back to the user, and a URL is one of
the places a token routinely lives: GitLab CI writes
`https://gitlab-ci-token:<job token>@gitlab.com/...` into every job's checkout, so this would have
printed a live token into every CI log. The whole userinfo field is replaced with `***`; a rule that
tried to decide which halves of it are safe would be a rule that can be wrong.

**Before you bump:** a new scaffold lands in a different directory than it did in 0.10.0. Existing
products pass `--orch-dir` explicitly and are unaffected.

### The release-notes guard becomes a kernel gate (si#89, si#103)

Until now the rule that a release documents what it carries was simplon's own house rule, living in
simplon's own `tests/`. Every other product consuming this kernel could release undocumented and nothing
would say a word. It is now the catalogue coordinate `test:release-notes` - **declared, not placed**, so a
product opts in by naming it.

**It is a `test:` gate and not a `release:` step**, and the reason is when it can still help. Notes are
written BEFORE the tag; the tag points at a tree that already carries them. A guard speaking at
`release tag` speaks after every cheap chance to fix the omission has passed, and it would have caught
neither of the two cases that turned `main` red while this was being built - both of them pull requests,
days away from a tag. A prepared release's range already ends at `HEAD`, so the question is answerable on
every push.

**si#103 is settled by a distinction rather than by an exemption.** A subject GitHub composed is not a
statement about the work: `Merge pull request #N` carries the pull request's number, so the commits it
brought in are read instead. What a notes PR must name is its own TICKET number, which its author had
before the branch existed. What it never has to name is a number that did not exist when the notes were
written. The ticket's own proposed fix - `git log --no-merges` - would have broken the guard outright,
because the population IS merges and a ticket named only in a merge subject would vanish.

The floors are manifest data: a page path, a version the guard starts reading from, and a version it
holds to completeness. An exemption LIST was asked for and refused - a list is what grows quietly, while
the gap between two floors can only be widened in public.

Two defects found on the way, both older than the change. A checkout with no tags blamed the PAGE ("every
section documents a version that carries no tag") when the fault was `fetch-depth`. And
`test_the_page_states_the_floor_it_is_held_to` could not fail: it searched the whole page, and `## 0.4.0`
IS the string `0.4.0`, so the page satisfied the rule by carrying the very section the rule exists to
excuse.

**Nothing to do** unless you want it: declare `test:release-notes` in your manifest and give it the three
values.

### Downloads say what they are doing, and uploads stop being swallowed (si#142, si#143)

simplon downloaded the docker CLI tarball, the oras release asset and `get-pip.py` in silence. `fetch` is
one kernel function with a progress bar, public so a product uses it rather than writing a fourth. No new
dependency: the kernel declares no `rich` and imports nothing from it, and adding one to draw a bar would
be the wrong trade.

On a terminal it repaints in place; **into a pipe it writes plain lines with no `\r`, no erase sequence
and no bar cells**, because this runs in CI far more often than in a terminal. Without a `Content-Length`
it turns a spinner and claims no percentage it cannot know.

Three things came with it that the ticket did not ask for and that matter more than the bar:

- **A timeout.** `urlretrieve` has none, so a hung server hung the command forever with no output at all.
- **A short body is now an error.** A temporary name and a rename on success is NOT enough:
  `HTTPResponse.read(amt)` returns `b""` on a truncated body and raises nothing, so the download reported
  success and the rename happened. The next run then treated a half file as cached.
- **The scheme is refused on every hop.** urllib's redirect handler admits `http`, `ftp` and an empty
  scheme for intermediate hops and follows the whole chain before the caller sees anything, so
  `https -> http -> https` passed because it ended where it was supposed to. Reproduced with three real
  servers.

The upload half is deliberately NOT symmetric: simplon uploads no bytes itself - every upload shells out
to `oras`, `gh`, `docker` or `dotnet` - so a bar there would mean reimplementing authentication, chunking
and OCI manifests to draw over them. What was wrong is that `gh release upload` ran through `run.run`,
whose default captures, so its progress was swallowed. `run`'s documentation now carries the rule and its
counter-example: `gh release create`, four lines above, reads `"already exists"` out of its captured
output and must keep capturing.

**Nothing to do.**

### The Textual runner: a run you can follow, and one file you can quote (si#148)

Nine changes to the step runner. The three that matter most:

**The bottom bar follows the PROCESS, not the cursor.** It names what is running and for how long,
alongside the run's counts and elapsed time, wherever the operator has navigated. Until now the tree row
and the details pane both followed the cursor and nothing followed the process, so navigating away meant
losing sight of the run.

**`auto_scroll` was fighting the reader, measured.** `RichLog.write` calls `scroll_end` unconditionally
and never asks where the reader is, so a reader at line 10 was thrown to line 182 by a single emitted
line - following a running step by reading it was impossible. The pane now has a sticky bottom: the
position before a write decides the position after it.

**There is a run transcript**, `build/logs/run-transcript.log`: every step in order with its command, its
rc, its duration and the run's provenance header. A log per step existed; a log of the RUN did not, and
that is the thing somebody attaches to a ticket.

Also: state now carries COLOUR from the theme rather than a glyph alone - the glyphs stay, because a state
that is only a colour is invisible to a reader with colour vision deficiency, to a broken palette and to a
log file, and the shared label helper keeps producing markup-free text for the headless runner and the
transcript. Plus follow mode (`f`), next-failure (`n`), a `/` filter, remembered scroll positions, and
Textual's command palette, which is where the new actions are discoverable without a footer that has
become noise.

**Nothing to do.** The headless path is unchanged.

### Output arrives when it happens, not when a line ends (si#144)

A step's output used to reach the pane in bursts, or only once the step ended. The cause was measured
rather than guessed, and it is neither buffering nor a missing pty.

**A line only exists once the child writes its terminator, and these tools write output that has
none yet.** `run_stream` iterated lines. pytest writes one dot per test and completes the line every
seventy-two of them, so on `./simplon.sh test all` the child wrote **2865 times and the reader handed
over 126 times**, with a byte waiting up to **11.37 seconds** - the pane frozen for eleven seconds while
the child was writing every few milliseconds. It now reads chunks, splits on carriage return and
newline, and hands over the partial line it holds once the child has been quiet for 0.1s. The same step
afterwards: 191 segments, worst silence 6.93s, and the residual is pytest's own collecting, which no
reader can shorten. The 0.1s came off the latency curve - 0.05s buys 0.65s worst for 210 segments, 0.2s
gives 1.76s for 159.

**The carriage return was not the cause, and the first candidate was wrong.** `run_stream` passed
`text=True`, which turns on universal newlines, and `\r` was already a terminator for `readline`: a
`git clone --progress` writing 405 of them came out as 412 lines with nothing delayed. What a repaint
costs here is a bar becoming a page, which is a display question, not a latency one. The split is kept
explicitly, because dropping `text=True` for chunked reading would otherwise have lost it.

**Child-side block buffering is not present in this toolbox.** Measured on this machine, first byte out
of a plain pipe: `docker pull` 1.69s (its own first byte), `docker build` 0.25s, `curl --progress-bar`
0.13s, `git clone` 0.00s, `oras push` 0.00s, `containerlab` 0.11s, and simplon's own step child 0.68s.
Every one of them delivers as it writes. The only child that block-buffered was a Python child without
`-u`, and this kernel spawns none: `simplon.sh` execs `python -u -m <module>` and the step factory
builds `[sys.executable, "-u", ...]`. `stdbuf -oL` changed nothing about even that child, confirming
what it says on the tin - it sets libc STDIO's mode, and neither Python's `io` nor Go's `os.Stdout` is
libc stdio.

**A pty was rejected, with its price measured.** It fixes exactly one tool, `gh`, which writes **nothing
at all** to a pipe by its own terminal check. It costs everywhere else: the same `docker build` goes
from 822 bytes to 37196 - 45x - with 397 carriage returns, and `oras push` from 444 to 2774. Every one
of those bytes would land in the step log and in si#148's run transcript, which is the file somebody
attaches to a ticket. `gh`'s silence is a per-tool fact for a per-tool answer on the day a step needs
it.

**A row highlighted mid-run now shows what the step has already said.** `Outcome.output` is only built
after the action returns, so the details pane said `(running…)` however much the step had printed, and
whatever went by while another row was selected was gone. si#148's follow mode covers the operator who
touches nothing; this covers the one who navigates away and comes back. The backlog is the list the
streaming step already collects into, handed to the `Step` by reference - one buffer, not a second copy
of the step log kept for the pane.

**What a product sees change.** A step log gains lines the child did not end itself: 126 to 191 for
`test all`, and 21 to 22 for this repository's own `build.site`. None of them is markup - no escape
sequence and no carriage return enters a step log or the transcript that did not enter it before. The
`build.site` line is worth looking at, because it is a repair rather than a cost: hugo writes `collected
modules in 1469 ms` without a terminator, and on the old reader that text was GLUED to the front of the
next log line. The headless path is otherwise unchanged, and CI output stays complete.

### The design behind the language cluster, as a document (si#135)

`docs/superpowers/specs/2026-09-09-the-language-cluster-design.md` records the four decisions eight
tickets share - no new top-level manifest section, the location names the test level, a gate may name
where its results landed, and `simplon init` defaults rather than decrees - together with the
artefact-level proof each of the eight owes. Two of its own claims were disproved by the lanes that
built against it and are corrected in place, which is the document working rather than failing.

### The guard over the results cutoff stopped depending on the clock (si#86)

`_started()` - the instant a gate hands its merge, floored to the whole second - is what keeps si#70's
rule honest: a report takes only what this run wrote. The unit test guarding that rule MEASURED the wall
clock instead of setting it, comparing an instant this process read with the instant the kernel stamps a
file with. Those are two reads of CLOCK_REALTIME taken in different places, and they are not ordered
with respect to each other: measured at up to 7047 ns apart, the wrong way round, across a CPU migration
between them. The guard now stamps both files and picks the cutoff between them, and the floor that
protects the real callers is guarded where it lives.

Measured, and it refutes the ticket's own suspicion: one- or two-second mtime granularity would have
failed that assertion on every attempt rather than on one run in four, so it was never the cause.

The same shape was found and removed one module over, in si#133's own tests: a fixture written before
the run started is one second boundary away from being read as the previous run's, so it is written by
the run now, the way the other twenty-two tests in that file already do it.

**Nothing to do.** No behaviour changed - the only source change is a docstring.

### Before you bump

**The scaffolder no longer empties your manifest of its comments** (si#110). `support toolchain` read
the file with `yaml.safe_load` and wrote it back with `safe_dump`, so on a freshly scaffolded manifest
forty-two comment lines became zero and every flow mapping was expanded to block style. It splices its
commands into the text now, and everything you wrote survives. Nothing to do beyond bumping.

**The C++ `analyse` profile analyses something, and can go red** (si#111). `clang-tidy -p build` takes
its sources as positional arguments and named none, so the entry refused every run it was ever given.
It is `run-clang-tidy -p build -quiet -warnings-as-errors=*` now, which reads the compile database
`configure` already wrote and walks it. The last flag is what makes the command a check rather than a
report: clang-tidy reports its findings as warnings and exits 0 without it, so `analyse` was green on
every tree. Re-run `support toolchain cpp <version>` to pick the new argv up, or edit the one line in
your manifest - the scaffolder never overwrites a command you already have.

**The Python profile runs at all** (si#121). It named `python:3.12` and the two bare words `pytest` and
`mypy`, and the official image carries neither, so both commands exited **127** before the product was
looked at. A fatter image is not the repair: mypy over a tree whose imports are not installed reports
missing stubs rather than type errors, and no image on any registry carries a product's wheels. So the
profile installs its two tools itself, into a `PYTHONUSERBASE` inside the bind mount - the one directory
a `--user`-mapped container can write, since a named docker volume is created root-owned. There are
three commands now: `build deps` (pinned `pytest==9.1.1` and `mypy==2.3.1`, the only one that needs a
network), `build unit` and `build analyse`, the last two run through `python -m` because a `--user`
install puts its scripts somewhere that is not on `PATH`. `analyse` excludes
`deploy/provision/orchestrator/`: that tree is host-venv Python and `test:typecheck-python` is what
checks it, so a container that has neither the kernel nor typer could only report five import errors
about the scaffold and none about the product. The user base is 80 MB and lands in your tree beside
`.mypy_cache` and `.pytest_cache`; `simplon init` scaffolds no `.gitignore`, so those three lines are
yours to add.

**The Java `compile` compiles, and the Java `analyse` is gone on purpose** (si#122). `compile` was
`gradle build`, which depends on `check` and therefore ran the tests - so a broken assertion made the
*compile* red, and a gate whose `preamble:` is `build compile` reported `setup-failed` for a product
fault, which is the exact distinction the preamble exists to draw. It is
`gradle assemble testClasses` now, and neither `assemble` nor `build -x test` alone would have done:
both produce the identical task list, neither runs `compileTestJava`, and both are green over a test
source that does not compile. The profile also carries **no `analyse`**, which is now a stated decision
rather than an empty slot - `gradle check` on a stock `java` plugin is `test` under another name, and
`gradle check -x test` runs one task, no javac, and exits 0 over a raw type, an unused import, a dead
store and a certain NullPointerException. Java's checkers are Gradle plugins a product's own
`build.gradle` applies.

**Re-running `support toolchain` will not fix an existing manifest**, and that is the never-clobber rule
working rather than failing: a command you already have is kept and named. A product on the old entries
edits the argv itself - one line each for Java, and for Python the two commands plus the new `deps`
beside them.

## 0.9.0

**0.8.0 shipped a uniform build that no product could drive.** This is the release that can, and the
reason it took a second one is worth stating plainly: every test in 0.8.0 was a unit test with a stubbed
`run`, and the plan's own end-to-end step - "netctl's CI green with `build compile`" - was never
executed. Two people writing use case chapters drove it for real within a day and found four defects
between the design, the scaffolder and the loader.

A minor rather than a patch, because si#106 adds a gate kind: a manifest surface, not a repair.

### Before you bump

**`support toolchain` takes the version as a second argument** (si#105). It always needed one - every
profile's image is a `{version}` template - but the catalogue declared only `language`, and
`signatures.bindable` drops `**kwargs`, so it raised `KeyError: 'version'` for every language:

```
./<product>.sh support toolchain cpp 19
```

or pinned per command with `with: { version: "19" }`.

**The block the scaffolder writes now assembles** (si#105). It did not: the loader binds `with:` keys to
impl PARAMETERS, and `run_toolchain` took none of `image`/`workdir`/`argv`/`env`/`caches`. A manifest
that a product's own scaffolder writes and the product's own loader then refuses is the shape this
release exists to remove. If you scaffolded under 0.8.0, re-run `support toolchain` - nothing else to do.

**A command's tail reaches the tool again** (si#105). "Manifest first, caller appends" is what the design
promises and 0.8.0 did not deliver: `./x.sh build compile --verbose` answered `No such option`. It needed
both halves - a variadic positional AND `passthrough_args: true` - and neither works alone.

**No `instance:` section is needed unless a command declares caches** (si#105). It was resolved before
anything asked whether a cache existed, so a freshly scaffolded product died on its first command.
`simplon.yaml` itself has no such section.

### A command in the product's tree can back a gate (si#106)

`Gate` took `suite:` (a pytest root) or `impl:` (a product callable). A `toolchain:run` command is
neither, so a product whose test runner is a containerised toolchain got an exit code and NO verdict - no
`setup-failed`, no marker, no Allure archive.

Measured, and this is the failure that made it urgent rather than untidy: a C++ product's `build compile`
exited 2 on a type error, and `build unit` then reported **`100% tests passed, 0 tests failed out of 3`**
off stale binaries. A positively wrong green.

A gate may now name a command:

```yaml
suites:
  unit:
    command: "build unit"
    preamble: "build compile"
```

The kernel resolves it the way the CLI does - the body its `task:` names, with that command's own `with:`
pinned - and turns the rc into the same verdict vocabulary every other gate produces. The alternative,
making `toolchain:run` usable as an `impl:`, was rejected: a gate's `impl:` is called with no arguments,
so it would need a second copy of image, argv and caches inside `suites:`, beside the command the product
already declares. Two declarations of one build drift, and then the verdict is about a line nobody runs.

The cost is stated in the code: the command is resolved at gate-run time, so a typo is a run-time
refusal - but everything resolves BEFORE the results directory is cleared, so a typo can no longer cost
the last real run's archive.

### Two use case chapters, driven rather than described (si#108, si#109)

`case-cpp` and `case-dotnet` walk the whole loop with real products - CMake and ctest, `dotnet build` and
xUnit - scaffolded, wired to the kernel and run. Every command on those pages is resolved against the
tree their fixture manifests assemble, every quoted refusal is pinned against the code that builds it,
and every step carries `run`, `derived` or `does not exist yet` with the ticket where a decision is open.

They are the reason this release exists: writing them is what drove the kernel, and driving it is what
found si#105 and si#106.

## 0.8.0

One merge, and it adds a catalogue coordinate - which is why this is 0.8.0 and not 0.7.2. Nothing existing
changes; the count on the [rules page](../../with-what/rules/) moves from 25 to 26.

### Before you bump

**Nothing.** `support:ci-privileges` is DECLARED and not placed, so no product's CLI grows a command it
did not ask for. If you want it, place it like any other offered task:

```yaml
support:
  commands:
    ci-privileges: { task: "support:ci-privileges" }
```

### The uniform build: one task, four languages (si#95, si#99, si#100, si#101)

The largest thing in this release, and the shape it took is the argument for it.

**`toolchain:run`** runs a pinned image over the product tree, as the calling user, with named caches. It
is the half of a build that is identical in every language: Java, C++, .NET and Python differ in which
image runs and which argv it is handed, not in how a container is wired to a source tree. It is a
FAMILY rather than a placement, because a toolchain is needed by `build` AND `test` - ctest, dotnet test
and gradle test all belong under the latter.

**`support:toolchain`** writes a language's ready-made configuration into the product's manifest:

```
./<product>.sh support toolchain cpp 19
```

lands `configure`, `compile`, `unit` and `analyse`, each a `toolchain:run` command with a pinned
`silkeh/clang:19`. A product declares its parameters and receives the rest.

**Scaffolded, not resolved at run time**, and that is a safety property rather than a convenience. A
profile read while a build runs would let a kernel release change what that build does - the same class
as an unpinned image, one level up. Written into the manifest, the product owns what it runs from then
on, and this kernel's table can move without moving anybody's build.

**It never clobbers.** A command that already exists is left as it is and named. The edit was somebody's
decision, and the scaffolder cannot tell a deliberate one from a stale one.

Both coordinates are DECLARED and not placed, so nothing appears in a product's CLI until the product
asks for it.

### A gate may be backed by a command, so a containerised runner gets a verdict (si#106)

The uniform build above buys a product the COMMAND and, until this, lost the VERDICT. A gate took a
pytest root (`suite:`) or a product callable (`impl:`); a `toolchain:run` command is neither, so a
product whose test runner is `ctest`, `dotnet test` or `gradle test` got an exit code and nothing else -
no `setup-failed`, no setup marker, no allure results, no archive.

A gate may now name a command in the product's own tree, and its two hooks name commands too:

```yaml
gates:
  - name: "unit"
    command: "build unit"          # what a person types, and what the gate reports on
    preamble: "build compile"      # the build that has to succeed first
    results: "clear"
```

**The `preamble:` line is why this is a kind and not a convenience.** Measured on a C++ product:
`build compile` exited 2 on a type error, and `build unit` then reported `100% tests passed, 0 tests
failed out of 3` - ctest over the binaries the failed compile had not replaced. Three passing tests for a
product that does not compile, and nothing could see the pair, because neither half was a gate. Named as
a gate's setup, a non-zero build ends the level as `setup-failed` and the test command never runs.

The command is resolved the way the CLI resolves it - the body its `task:` names, with its own `with:`
pinned - so the image and the argv are declared once, in the command, and the verdict is about the
command a person actually types.

**What a product has to do about it: nothing.** `command:` is a third alternative beside `suite:` and
`impl:`, both of which mean exactly what they did. Two load-time refusals are worded differently (the
exactly-one-kind lock now offers three, and the opacity lock names the kind it is refusing), and no
refusal was added or removed. The [test levels chapter](../../with-what/test-levels/) carries the whole
of it.

### The release guard asked for notes about pull requests (si#97, si#98, si#103)

Two defects in this repository's own gate, found by trying to cut this release four times.

**The first was red on every pull request** and had been for as long as the rule existed.
`test_every_merge_in_a_documented_range_names_its_ticket` asks that every merge in a release range names
a ticket. CI runs `on: [push, pull_request]`, and the `pull_request` event checks out
`refs/pull/N/merge` - an ephemeral merge GitHub composes, whose subject is exactly
`Merge <40 hex> into <40 hex>`, with no ticket and no way for an author to add one. So every PR carried
one permanently red check that had nothing to do with its content.

**The second was a catch-22 and stopped this very release.** A pull request merged from the web interface
gets `Merge pull request #N from <branch>`, so the PR carrying the release notes named ITSELF - and no
notes can anticipate their own merge. A follow-up PR would have brought its own number too; the regress
had no floor.

Both rest on one distinction. An **authored** merge subject is a statement about the WORK; GitHub's
wording is a statement about the ACT OF MERGING. The guard now reads the first as written, and for the second
reads the commits that merge BROUGHT IN, which is where the author put the number. The unit stays the
merge; only the place the statement is looked for moves one level down. With a floor: several merges
from before the convention name nothing in their commits either, and dropping those would excuse work
rather than describe it, so the subject's number remains the fallback.

**What a product has to do about it:** name the ticket in the COMMIT, not only in the pull request
title. `docs(#42): ...` rather than `docs: ...`. That is this repository's own convention already, and
it is now the thing the guard reads.

A defect in this repository's own gate, and it had been red on every pull request for as long as the
rule existed. `test_every_merge_in_a_documented_range_names_its_ticket` asks that every merge in a
release range names a ticket in its subject. CI runs `on: [push, pull_request]`, and the `pull_request`
event checks out `refs/pull/N/merge` - an ephemeral merge GitHub composes, whose subject is exactly
`Merge <40 hex> into <40 hex>`, with no ticket and no way for an author to add one.

So every PR carried one permanently red check that had nothing to do with its content. The fix skips
that one subject and only that one: a full match on the machine format, so a real merge whose author
forgot the number is still caught, and one that prefixes GitHub's wording to disguise itself is not
excused.

### Also in this range: a design and its plan, and nothing built from either (si#95, si#96)

The spec for `toolchain:run` and the uniform build across Java, C++, .NET and Python landed in this
range as a document, and its implementation plan behind it. **Nothing in 0.8.0 implements either** -
they are in `docs/superpowers/specs/` and `docs/superpowers/plans/`, to be read and argued with before
code exists.

Both numbers are here because their MERGES are in the range, and this paragraph is what keeps them from
reading as shipped changes. Worth noting for si#89: neither number appears in a single authored commit
subject - they come only from GitHub's automatic `Merge pull request #NN` line, so the guard is asking
for notes about pull requests rather than about work.

### The CI privileges of a host, as a task that refuses unless it is root (si#92, si#93)

Every product that puts a CI agent on a host was writing the same six lines by hand, and one of them is
easy to leave out:

```sh
grep -q '^#includedir /etc/sudoers.d' /etc/sudoers || echo '#includedir /etc/sudoers.d' >> /etc/sudoers
```

Without it the drop-in in that directory is **inert**, and everything still looks right. Measured on three
CI hosts that answered `sudo: a password is required` while the file sat at exactly the expected path with
exactly the expected content. Nothing in those six lines is product knowledge - only the user name.

Three things it does that a copied snippet does not:

- **It refuses unless it is root, and says why.** This grants the privilege the kernel needs in order to
  be allowed to do anything, so it cannot take it from inside a job - si#87 drew the same line one level
  down. The refusal names the cure; "it did not work" would be useless.
- **It validates the sudoers file before it is in force.** A broken file in `/etc/sudoers.d` does not fail
  the command, it breaks `sudo` for everyone on the host - and the way back needs the privilege that just
  stopped working. So it is written beside the directory, checked with `visudo -cqf`, and only then moved.
- **It verifies as the USER, not as root.** Root can always sudo, so a check from here would pass on a
  host where the grant did nothing. It also says that an agent which is already running must be restarted,
  because a process inherits its groups at start - and it does not restart anything, because it does not
  know what the service is called.

**Why it is not placed**, while `support:install` beside it is: this one hands out `NOPASSWD: ALL`. A
command that changes who may become root on a machine has to be something a product asked for, not
something it received along with the kernel.

## 0.7.1

Seven merges, and they have one thing in common worth saying first: **six of the
seven were found while doing something else and reported instead of quietly
repaired.** Four came out of driving the Java use case (#26), one out of fixing
a neighbouring ticket, one out of a consumer's migration. That is the habit this
kernel is trying to keep, and this release is what a week of it looks like.

### Before you bump

**`parent_suite:` no longer passes silently where it does nothing** (#79).
`report.merge` accepted the key and tagged nothing when the source was JUnit XML
- only Allure raw results (`*-result.json`) were ever tagged. A Java product
therefore declared a key that had no effect, and nothing said so. If your
product sets `parent_suite:` on a JUnit-XML suite, you were not getting what you
wrote.

**`docs:render` no longer runs as root** (#78). In the usual CI order it made the
next Gradle run impossible: the render wrote root-owned files into the tree, and
the build after it could not touch them. The uid is now read off the TREE rather
than set, so the render writes as whoever owns what it is writing into.

**`SETUP_MARKER_ENV` is advertised** (#80). Since #59 a product-owned runner may
report that its SETUP fell over - the run then says `setup-failed` with
`ran = False` instead of `failed`, which is the honest distinction between "the
suite ran and was red" and "there never was a suite". It was reachable and
undocumented, so no product reached it by default.

### The docker group membership belongs to the install (#87)

`_grant_socket_access` did two things of very different durability under one
name: `usermod -aG docker` is durable but takes effect only in a NEW session,
while the `setfacl` / `chmod 666` on the socket is transient and gone when the
daemon recreates it. Because the ACL works instantly, nothing ever revealed that
the membership had not reached a long-lived caller at all - a process inherits
its groups at start, so a service already running never gets it. And the whole
block sat behind `if not _daemon_reachable()`, on the failure path, so on a host
whose socket happened to be permissive it never ran.

Measured on three CI hosts that ran green for months and then failed at three
unrelated moments with no commit in common: `getent group docker` answered
`docker:x:991:` - the group exists and is EMPTY. `get.docker.com` creates it and
puts nobody in it, so a freshly installed host locks out every non-root caller.

The membership is now established by `_install_engine`, the one moment privilege
is known to be present and the state is being created from scratch, and
`_grant_socket_access` still calls it so an older host gets it too. root is
skipped - it reaches the socket by being root.

**What a product still has to do itself**, because the kernel cannot: grant the
passwordless sudo (the seed privilege the kernel needs in order to be allowed to
do anything), and, if it provisions a long-lived service, set the membership
before that service starts. A job-time call never reaches an agent that is
already running.

### The refusal says what re-applying costs (#56)

Found by a consumer migrating to 0.4.0, and it is this project's own defect class
in a tool built against it. The refusal for an old-form manifest prints a
complete rewrite - correct, loaded in one pass since #42, and carrying **zero
comments**, because it is generated from the parsed manifest. Applied, the
migration is green and the reasoning is gone. The refusal now says how many
comment lines re-applying it would throw away, so the choice is made with the
price visible instead of after it.

### The group description reaches the generated reference (#77)

Found while fixing #75 and reported rather than repaired along the way. #75 got
the group description from `catalogue.yaml` onto the screen - `--help` says
*"Produce the artefacts."* instead of *"build commands."*. The generated command
reference still showed the old text: a third surface of the same taxonomy that
nobody had counted. The surfaces are counted now, and the description reaches all
of them.

### Named here, and deliberately not shipped: the notes guard itself (#89)

Cutting this very release ran the guard into its own gap. `tests/test_releases_page.py` stopped the tag
because the section described one of seven merges - which is exactly what it exists for, and it worked.
But it is a HOUSE rule: it lives in this repository's `tests/`, `src/simplon/` knows nothing of it, and
the catalogue places nothing, so **no other product has it**. A product on this kernel can tag, publish
and never write it down, silently.

si#89 records lifting the mechanism into the kernel as a placeable gate - the rule is product-free, and
only the page path, the floor and the exemption list are product data. **None of it is in 0.7.1.** The
number appears in this release's merge range because the notes commit referenced it, and this paragraph
is here so that the number does not read as a shipped change.

### The self-exemption was measured against a population that never saw the rule (#83)

The fourth wrongly chosen population in this repository, and it concerns a number
that has been quoted repeatedly. The struck rule `check_every_task_is_used` read
only `product_tasks` - so the exemption granted in #48 was justified against a
set the rule never examined. The reach of an expression rule is now MEASURED
rather than labelled, which is the same move this repository has made four times
and, on the evidence, will make again.

## 0.7.0

One merge, and both halves of it are the same observation: a value every product
answered the same way was being carried as if it were a decision.

### Before you bump

**The committed shell completion moves to `deploy/completions/`** (#84). It was
written into `completions/` at the product root — which is where a reader looks
for what the product *is*, and a directory holding one generated shell file is
not that. `deploy/` is where this kernel's other outputs already live.

The path is still **not configurable**, for the reason it never was: a knob here
would be a second place to look for one file, and an installation instruction has
to be able to name the path without asking.

Migration is two steps and a shell:

```bash
git mv completions/<product>.bash deploy/completions/<product>.bash
./<product>.sh support completion          # rewrites it in place, and prints the source line
```

Then re-source it — the line in your `~/.bashrc` names the old path and will
silently complete nothing after the move. `support completion --check` returns 1
until the file is where the kernel now writes it, so a product whose CI runs that
check finds out rather than losing TAB quietly.

It is deliberately **not** `deploy/<orchestrator block>/completions`, which was
the first proposal: the block does not sit at one path across products — this
repository and agile-cockpit keep it at `deploy/orchestrator`, cleon at
`deploy/provision/orchestrator` — so a constant naming it would be right in one
checkout and wrong in the next. `deploy/` is the part they share.

**`suites.reports:` is now optional and defaults to `tests/reports`** (#84). It
was required until every product had written the same line, which is the point at
which a universal answer has been masquerading as a per-product decision — and a
required key with only one sensible answer teaches people to copy it rather than
choose it. `tests/reports` sits beside the suite rather than under the product
root, because the outputs of a test run belong with the tests and a root
directory called `reports/` says nothing about what produced it.

**Nothing changes for a manifest that declares the key**: a declared value still
wins, and no existing product moves unless it deletes the line. An *empty*
`reports:` is still refused rather than read as a request for the default —
`""` is a statement, and reading a typo as a default is exactly the silence a
default must not buy.

## 0.6.0

Seven merges. The theme, if there is one, is ownership: a test run learns which
results are its own, an image declaration is checked against the tree it points
into, and two rules the kernel had been carrying were measured and one of them
struck.

### Before you bump

**A test run now owns its results directory, and your report may count fewer
tests than it used to** (si#70, si#69). `test report` merged whatever stood in
the declared merge sources, and those sources are the *product's* directories — a
Gradle build's JUnit XML, an npm reporter's output — which no `results: clear` on
either kind of gate has ever touched. Measured: a build that stopped in
`:compileJava` shipped an archive reading `{"failed":0,"passed":3,"total":3}`,
decoded from a file 66 seconds older than the run that shipped it. The step now
knows when the run began; files written before that are left where they are and
**named in the line**, with the reason. The same run now reports
`{"passed":0,"total":0}`. If your numbers drop after the bump, that is the defect
leaving, not arriving — and `test report` on its own, which has no run behind it,
still merges everything present, because that is its documented job.

Alongside it, `wrote_results` no longer infers ownership from the gate verdicts
(si#69): reaching the clearing step *is* the ownership, and deriving the same
fact a second way from the outcome had already been wrong once.

**`results: clear` is now accepted on an `impl:` gate** (si#61). 0.5.0 recorded
this as a measurement and left it: a product with no pytest anywhere in it could
not write a taxonomy that loads, and the way out was a pytest gate containing
`assert True`, a 29 MB suite venv, and an archive that counted four tests for a
product that has three. **No new key was invented.** `results` was refused on an
`impl:` gate because it was ineffective there, and the ineffective half is what
got repaired — the `impl:` branch now honours the clear. It is the one key that
means the same thing on both kinds of gate, because it is not a statement about
what a gate writes but about whose run the directory belongs to. Migration: none.
Both manifests carrying a `suites:` section open with a pytest gate, so nothing
changes for them, no refusal was added or removed, and the [rules
page](../../with-what/rules/) is untouched.

**`build:image` refuses a declaration that points at nothing, before it asks for
docker** (si#74). Both `dockerfile:` and `context:` are checked against the
product root, the message says *which* of the two moved, and it is asked before
`ensure_docker` — so "my manifest points into thin air" no longer gets "you have
no docker" for an answer on a machine without one. The finding came from a real
product whose Dockerfile had moved into `deploy/` with nothing in the kernel
noticing; the kernel's own test fixtures then turned out to carry the same defect,
three of them building an image with a context that never existed.

**A nested group with a namesake member is refused** (si#60). `support.git` with
a member called `git` and a sibling beside it does not assemble: the taxonomy
matches on the last segment while the assembly looks the spec up under the full
dotted path, and the result was `KeyError: 'support.git'` — a stack trace where a
diagnosis belongs. The refusal names both halves and both ways out: rename the
member, or move the group to the top level, where the two names are the same
string. The capability was deliberately *not* built: measured over this kernel's
manifest and the five in `surface.CONSUMERS`, zero of six declare such a group,
so what a product needs is to be told where the floor is.

**A task you declare and no command places now loads** (si#53).
`check_every_task_is_used` is gone. It was the one expression rule that exempted
the kernel from itself, and measuring the exemption is what ended it: it would
have refused 14 of the kernel's own 22 catalogue tasks, it was the only refusal
with no measured cause in ticket, commit or docstring, and across all six
reachable manifests it had never refused anything. A catalogue is an offer, and a
product may now write one too. **The price is recorded rather than implied:** a
product that moves a command onto a catalogue coordinate and leaves its own body
standing beside it now loses that body *silently* — the manifest loads, the
catalogue body runs, and the product's own is reachable from nowhere.

**The narrower diagnosis was then built** (si#81), and it draws the line
somewhere other than "used" and "unused". A catalogue coordinate is placeable by
any product, so unplaced there means *offered*; a manifest's own `tasks:` entry
is a bare name reachable only from commands in that same manifest, so unplaced
there means *unreachable*, with no second reading. Refused is the narrow case
only: a declaration no command instantiates **and** whose name a command has
already spent on a different body. A task nobody names still loads. What the
narrow form does not catch is recorded rather than implied — a move that renames
at the same time. Measured over all six reachable manifests: zero violations, and
zero for the broad form too, so the narrowness costs nothing today and only stops
it costing something later.

**Group help text changes** (si#75). `catalogue.yaml` has declared a description
per group since it was written and nothing ever rendered it; the CLI built
`"release commands. Environment-agnostic (no env)."` out of the group name
instead. Measured across the catalogue and all six manifests: eight group paths,
all eight carrying a `help:`, and 33 of 40 rendered sub-apps showing the invented
sentence.

```
before   build commands. Environment-agnostic (no env).
after    Produce the artefacts. Environment-agnostic (no env).
```

**Prepended, not replaced**, and that was decided against the real texts:
replacing takes from `deploy --help` the only line saying the group does not run
without an environment token, and no `help:` carries that half.

**`docs:site` writes `build/hugo-cache/`** (si#27) — the kernel's convention,
under the same `build/` your `clean` and `.gitignore` already cover.

### A site build no longer needs the network

si#27 asked for `hugo mod get` to be made conditional and called that the likely
answer. **The premise is refuted, and the measurement is why.** With the fetch
skipped entirely and no host-side cache, the build still dies at `git ls-remote`,
because the build resolves the theme module itself — and the condition would never
have touched FlexSearch and mermaid, which Hextra pulls through
`resources.GetRemote` while rendering. A persistent cache fixes both; the
condition fixes neither. So there is no condition: it bought 0.9 s and would have
paid with a build that, on a wrongly answered question, renders against the old
theme and says nothing.

The proof is a build with **no network**, not a faster one: every container run
with `--network none`, rc 0, 26 pages, diagram rendered. The same run against the
previous kernel exits 1 at `git ls-remote`. Three pages that said an offline build
was impossible now say what it costs instead — a fresh checkout, a `clean`, and a
moved pin each need the network once.

### Also

- **`verdict.exit_code` is applied only where its precondition is carried**
  (si#71). The 128+n translation belongs to a child process's wait status; it was
  being applied to every gate's rc, including an `impl:` gate's, which is a Python
  callable's return value and names no signal however negative it is. Harmless in
  every case measured — and a docstring and a use that said different things,
  which is how the next reader widens the wrong one.

### Documentation

**A complete Java use case** (si#26), the other half of the pair 0.5.0 opened:
[Delivering a Java product](../../what/case-java/). Nine of its thirteen steps were
driven rather than derived, including `build docs` with docToolchain producing
HTML and PDF — the step the Python chapter says outright it never saw. Three are
derived and one does not exist. The three number series come out of the archive
rather than out of prose, and the interesting one is the third:

```
green             rc 0   passed 3, total 3    verdict passed
one test broken   rc 1   failed 1, passed 2   verdict failed
compiler error    rc 1   passed 0, total 0    verdict setup-failed
```

Three tests, not four — the difference si#61 made, in one number.

**The site's own numbers are counted and its links resolved** (si#66, si#67).
Three pages counted the examples and all three were wrong — eight sections
described as "seven", "Seven" and "six" — so the counts are built from the source
rather than typed, along with five other unchecked numbers. And there is a link
checker: 84 internal links across 17 pages, none of them dead, with every anchor
checked against the target page's headings. Hugo renders a dead relative link
without complaining, and a dead `menu.pageRef` builds rc 0 with no warning at all
— measured, which is why the checker exists.

### About these notes

The section above 0.4.0 used to be checked only for *existing*. si#82 measured
what that permitted — 0.5.0 described two of its fourteen changes and was green —
and `tests/test_releases_page.py` now holds each section against the merges in
its own range: every ticket number merged into a release has to appear in that
release's section. Not the wording, which no tool can derive; the completeness,
which it can.

### Added later

**The clock a test step is measured with can be set by the test** (si#68), so a busy machine no longer turns the
suite red. This commit was pushed without a merge, and the check did not see it until si#1374.

## 0.5.0

Fourteen changes went into this tag. This section named two of them for the first
weeks of its life, because it was written from the pull request the tag was cut
through rather than from the range the tag covers — si#82 measured that gap, and
the twelve below come from `git log v0.4.0..v0.5.0` rather than from anybody's
memory of the release.

### Before you bump

**Four modules that 0.4.0 announced as moved are gone** (si#73). If your product
still imports one of the old paths, it now fails with `ModuleNotFoundError` rather
than warning. The fix is the right-hand column:

| Gone | Import instead |
|---|---|
| `simplon.allure` | `simplon.tasks.allure` |
| `simplon.vcs` | `simplon.tasks.gitops` |
| `simplon.images` | `simplon.imagenames` |
| `simplon.nexus` | `simplon.nexusproxy` |

Measured through the API on the day of the release rather than assumed: **one
product is affected, at three lines** — netctl, at
`orchestrator/tooling.py:32`, `orchestrator/guard.py:55` and
`test/.../test_nexus_manifest.py:20`. It is not, however, a product this
grace period ever reached: netctl pins `simplon==0.3.0`, where `images` and
`nexus` are the *real* modules and `imagenames`/`nexusproxy` do not exist yet.
Those three lines are part of whatever upgrade takes netctl past 0.3.0, and
they change in the same commit that lifts the pin.

Two further lines the record named turned out never to have been simplon's:
asbundle reads `from delivery import images` — a different kernel that ships a
module of the same name — and biz-cockpit had already migrated. See
[Surface](../../with-what/surface/) for why re-measuring beats remembering.

**A killed run is a fifth outcome, and it leaves a different exit code**
(si#55). A run a signal ended used to be reported as `failed` with `ran = True` —
"the suite ran and reported failures", said about a suite whose output was empty.
It has its own outcome now: `killed`, `ran = False`, carrying the signal's *name*
rather than a negative number, because SIGTERM tells a reader something and `-15`
does not. Two things a product may notice. `simplon.verdict.Verdict` has a fifth
member, so anything that enumerates the four gets one more. And the exit code
changed: `sys.exit(-15)` reached the shell as 241, two numbers for one event and
neither of them saying "ended by a signal", where a killed gate now exits
`128 + n` — 143 for SIGTERM, the number a shell already writes into `$?` for the
same child. Measured end to end, and applied narrowly: the translation is derived
from a child process's wait status only, never from an arbitrary return value.

**Every product gains a `support completion` command** (si#58). It is *placed*
rather than offered, so it appears in your CLI whether you asked for it or not.
It clears the bar `support install` is placed on — it reads no manifest section
beyond the command tree every manifest already carries, it publishes nothing, and
it writes only under the product's own root — and the argument that settles it is
what the thing is: a completion you have to know about in order to ask for it is a
completion nobody has, because pressing TAB is the thing that does not work yet.
It writes `deploy/completions/<product>.bash`, and `--check` reports drift and writes
nothing, which is what makes committing the file worth anything. Generated rather
than switched on: Typer's own `--install-completion` runs the program on every
TAB, measured here at 340–360 ms, against 0.16 ms for the generated function.

**A scaffolded file's line endings now follow the file, not the machine**
(si#57). `bootstrap.write` used the *scaffolding* host's `os.linesep`, so two
machines scaffolding the same product produced 74 bytes of difference, and a
product scaffolded on Linux handed Windows users an LF `.cmd` built from five
multi-line `if` blocks. The endings are now decided per file by its extension —
CRLF for `.cmd`, LF for everything else. Nothing under you changes on the bump:
`simplon init` still refuses to overwrite an existing file, so a product that
wants the corrected bytes re-scaffolds with `--force`. The two halves are not
equally well evidenced and the code says so: the shell half is reproduced here (a
CRLF shim does not launch on this host at all — the kernel reads `bash\r` as the
interpreter name), while the `cmd.exe` half is this repository's standing claim,
carried in its `.gitattributes`, with no Windows machine behind it.

**An `impl:` gate now says less about your product, and that is the fix**
(si#65, si#59). A gate that hands the work to the product's own runner used to
get the default explanation — "the suite ran and reported failures" — and it got
it unchanged where Gradle had stopped in `:compileJava`, with nothing compiled,
no test run and no XML written. All three records claimed a green 1/1 table. The
line now reads:

```
unit: failed (rc 1) - the product's own runner returned this rc; the kernel did
                      not run a suite here and cannot say whether one ran at all
```

If anything of yours matches on the old sentence, it is gone. What the kernel
does *not* do is invent a level it has no basis for: a runner that says nothing
still gets `passed`/`failed` and no third state. A runner that *can* say more now
has a way to, because the setup marker is no longer pytest-only by placement — a
Gradle build that knows `:test` never ran writes it, and the run reports
`setup-failed (gradle build (:test never ran), rc 1)` with `ran = False`.

**Your orchestrator did not move** (si#24). The kernel moved *its own* to
`deploy/orchestrator`, using the `--orch-dir` it has offered since 0.1.9 rather
than any new capability — the same movement as pinning its own images: the kernel
submitting to what it already sells. No product directory relocates and no default
changed; `simplon init` still scaffolds `orchestrator/`. What did change is the
launcher it writes: a shim whose orchestrator directory is missing now fails
loudly and names the path, where before `python3 -m venv` created the very
directory the launcher was looking for and pip failed afterwards without naming
one.

### New

**`release:asset` attaches declared files to a GitHub release** (si#72). The other
half of `release:artifact`: that one publishes a directory to a registry, where a
consuming pipeline pulls it with its own token; this one puts files on a release
page, where a person downloads them. A product declares an `assets:` section and
pins one with `with: { name: ... }`, the same shape `release:artifact` uses.

```yaml
assets:
  bundle:
    source: "build-out/product_*.zip"   # glob, relative to the product root
    repository: owner/name              # optional — gh resolves it from the remote
    title: "..."                        # optional, defaults to the tag
    notes: "..."                        # optional
```

It runs `gh`, so the kernel gained no GitHub client and no new dependency, and
the token comes from the two sources `githubpackages.token` already documents.
Two behaviours are worth knowing because they are decisions rather than
defaults: a `create` that fails because another matrix cell got there first is
read as success and the upload proceeds, while any other failure stops before
anything is attached; and `--notes` is always passed, because `gh` opens an
editor where it has a terminal and refuses where it does not.

Which of the two a product offers is a question about its audience — and about
what its licence lets it hand out. Neither is placed; both are offered.

**Workflows come out of the manifest** (si#40). The manifest's second output:
`support:workflows` renders a product's `.github/workflows/*.yml` from a
`workflows:` section, so a renamed command breaks generation instead of leaving a
workflow calling something that is gone, and `--check` reports drift and returns
1. It is *offered* rather than placed, because it reads a manifest section and a
product without one would get a command that dies on its first line:

```yaml
groups:
  support:
    commands:
      workflows: { task: "support:workflows", help: "Regenerate the CI workflows." }
```

Three decisions are worth knowing before you declare it. Unknown keys at workflow
and job level are **carried through** rather than refused — measured against
sixteen real workflows, refusing them would have made eleven of the sixteen
inexpressible without the kernel ever needing an opinion about one of those keys;
a *step* is the exception, because it has exactly one body. `command:` is that
body rather than the whole step, which is what makes 34 of 41 real steps
expressible at all. And `handwritten: "<why>"` is how a file declines to be
generated: a file in the directory that nothing names is reported with rc 1, and
so is a `handwritten:` entry whose file has since disappeared — a name with
nothing behind it fails the same way an unowned file does, by looking accounted
for.

### Fixed — five findings, every one of them from running a real Java product

si#26's Java half was driven rather than described, and the drive produced five
defects sitting in one seam. Two are the `impl:` gate sentence above (si#65,
si#59). The other three:

- **si#63** — an exception inside the report step left `test-verdict.json` saying
  `passed` while the run ended red. The durable record was the thing that lied,
  which is the worst place for this defect to sit.
- **si#64** — the merge line announced its *intention*: "per-module results merged
  (parentSuite=X)" was printed when JUnit XML meant nothing was tagged, and again
  when the source directory was not there at all, and both times it read the same.
- **si#62** — `report.merge` raised `IsADirectoryError` on Gradle's standard
  layout, at `test-results/test/binary`. Settled by measurement rather than
  argument: an allure results directory is read *flat* — `aaa-result.json` plus
  `sub/bbb-result.json` yields `total: 1` — so recursive copying was moving bytes
  the renderer ignores, and skipping is the only true answer.

The capability that was already there was not taken along with the fix: JUnit XML
still arrives on Gradle's default layout without the detour.

### Measured, and deliberately not fixed here

**A test taxonomy with no pytest anywhere in it did not load** (si#61). Measured
against a real Java product: both spellings of the `suites:` section were refused,
and the way out was to ship a pytest gate containing `assert True`, a 29 MB suite
venv, and an archive that counted four tests for a product that has three. The
finding was recorded rather than patched, and it was classified twice before it
was believed: it is *diagnosis*, not an expression rule — without a clearing gate
nothing ever empties the results directory, and a stale result file survives the
whole run. What was actually missing was a word, not a rule, and that word ships
in 0.6.0.

Filing it turned up the larger finding. The two refusals stood in **no population
at all**: the refusal census counted two modules, and `tasks/testrun.py` was not
one of them — sixteen load-time refusals outside a census whose entire purpose is
that the sum cannot grow quietly. All sixteen were classified: fifteen diagnosis,
one expression rule. See [Rules](../../with-what/rules/) for the live split.

### Documentation

**A complete Python use case** (si#26), from `simplon init` to a deployed local
host: [Delivering a Python product](../../what/case-python/). Every step carries one of
three labels — `run`, `derived`, `does not exist yet` — and the ratio is stated
rather than implied: eleven of fourteen steps were driven here, two are derived,
and one does not exist and names the open ticket instead of inventing a step. The
chapter is held against the product by `tests/test_case_python_chapter.py`: the
commands against the assembled command tree, the coordinates against the
catalogue, the five outcomes against `simplon.verdict.Verdict`, and every version
it names against `git tag`.

**`CLAUDE.md` no longer types how many catalogue tasks one rule would reject** (si#48); it points at the assertion
that computes it. This commit was pushed without a merge, and the check did not see it until si#1374.

## 0.4.0

Thirty commits since 0.3.0. Three of them change what an existing product must
do; the rest add capability or explain what was already there.

### Before you bump

Two of the products that install this kernel do not load against 0.4.0 as
they stand, measured through the API rather than assumed:

| product | what stops it |
|---|---|
| biz-cockpit | still on the flat manifest form |
| netctl | `support install` redeclares a `task:` without `override: true`; `monitor accept` places `test:accept`, and a phase-named coordinate belongs in its phase |

*(A sixth manifest is on the flat form too and is deliberately not listed:
its product does not install this kernel at all, so no version of it can stop
that manifest loading. Counting it here would repeat the mistake 0.4.0 fixed in
five module heads, which named a consumer that never was one — see
[Surface](../../with-what/surface/) for how that is measured now.)*

Every one of those refusals prints the fix, and for the flat form it prints the
whole rewritten manifest. But the work is real, so plan it before the bump
rather than during it.

### What a product has to change

**The flat manifest form is gone.** A manifest that writes `impl:` directly
under a command no longer loads. The refusal prints the rewrite — the whole
manifest, in the tree form, ready to paste — and that rewrite was proved by
using it: the kernel's own `simplon.yaml` was migrated with exactly the printed
output. One case still needs a hand: where the catalogue places the same name
(`support install`, `release tag`), the printed block lacks the `override: true`
the merge then asks for, and the second refusal names that fix.

**And it replaces the structure, not your comments.** The rewrite is generated
from the parsed manifest, so a comment explaining *why* something stands where
it does does not survive it. A consumer whose manifest carried forty lines of
reasoning used the output as a blueprint and rebuilt by hand rather than
pasting — otherwise the migration would have been green and the reasons gone.
If your manifest is uncommented, paste it; if it is not, read it.

**`release tag` disappears from every product.** It was placed; it is now
offered. A placed command has to be useful in *every* product, and a product
with no release workflow does not need one. Declare it yourself if you want it:

```yaml
groups:
  release:
    commands:
      tag: { task: "release:tag", help: "Cut and push the release tag." }
```

**`env_groups:` may no longer CONTRADICT the platform.** An entry is measured
against the merged node: one that *disagrees* — naming a group the catalogue
shapes the other way — is refused, with the same sentence `env_first:` gets in
the same position. One that *agrees* is harmless, probably redundant, and
**accepted**. The key used to validate and do nothing at all in the tree form;
now it says which of the two it is. One consumer found the contradicting case on
the day it landed.

*(This paragraph said "naming a group the catalogue already shapes is now
refused", which is wrong for the agreeing case and was corrected after a
consumer's migration measured it: `env_groups: [deploy]` beside a catalogue that
declares `deploy` env-first **loads**. A reader who trusted the old wording would
have deleted a working line for no reason — the note was stricter than the
kernel, which is the direction nobody checks.)*

### Four modules moved

`allure`, `vcs`, `images` and `nexus` were kernel-level modules that were really
a task's innards, and three of them collided by name with a task body. The old
import paths still work, announce the move on use, and are removed in the next
minor:

| old | new |
|---|---|
| `simplon.allure` | `simplon.tasks.allure` |
| `simplon.vcs` | `simplon.tasks.gitops` |
| `simplon.images` | `simplon.imagenames` |
| `simplon.nexus` | `simplon.nexusproxy` |

The warning is a `FutureWarning` rather than a `DeprecationWarning`, and the
reason is measured: Python's default filters drop a DeprecationWarning unless
the frame that triggered it is `__main__`, and a product's task body never is.
A warning nobody sees is not a warning.

**Check the call, not the import.** The warning fires when a name is *used*,
not when the module is imported — `from simplon import images` is silent even
under `-W error::FutureWarning`, and `images.image_ref(...)` is what speaks. A
consumer who verifies "does it still import?" after the bump sees nothing and
meets the warning later, in operation. Measured by a consumer during their
migration, not by us.

Which modules are library and which are internals is now declared rather than
guessed — see [Surface](../../with-what/surface/).

### New

- **`build:image` and `release:image`** build a container image and publish it.
  The push is read back from the registry afterwards, because `docker push` can
  exit 0 without the tag arriving. `VERSION` and `REVISION` come from the
  product's git checkout, so a locally built image carries the same provenance
  as one built in CI.
- **`release:tag`** cuts the release tag and pushes it — `git push origin <tag>`,
  never `--tags`. It refuses a tag on a commit `main` does not carry.
- **A gate says why it is red.** "The setup failed" and "the suite ran and found
  something" are both a non-zero exit code, and they now read differently in the
  report — for the person reading it a week later, not just the one watching the
  terminal.
- **A results directory keeps the verdict it finds.** Merging one no longer
  copies `environment.properties` over the top of it.

### Stricter, in the kernel's own house

- A coordinate that starts with a phase name belongs in that phase; anything
  else is a family a product places where it likes. Measured against every
  existing manifest before it became a rule: no violations.
- The kernel pinned the three container images it was using without a tag,
  after refusing an unpinned image in a product's manifest. A rule the kernel
  breaks itself is a rule nobody believes twice.
- `docs:site` now renders each Mermaid diagram during the build. Hugo emits a
  diagram block whether or not its syntax parses, so a green build proved
  nothing about it.

### Documentation

New chapters on [the five phases](../../with-what/phases/) with a diagram, and
on what the kernel means by running in Docker. The coordinate table lost the
sentence beside each entry: those sentences were paraphrases of the catalogue's
own `help:`, nothing compared the two, and by the time anybody looked several
had drifted. The reliable fix is not to guard the copy but not to keep one.
