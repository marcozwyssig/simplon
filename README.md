# Simplon

Simplon is a delivery orchestrator for any software component that wants to
follow a CI/CD flow. It gives you a framework for the tasks that make up that
flow -- build, test, release, deploy, monitor -- and a way to bring in
additional tasks of your own.

A component declares its commands in one manifest. Simplon assembles the CLI
from it, runs the steps, and knows nothing about the component itself. It grew
up inside netctl and is now installed by several unrelated products -- an
example of who uses it, not a limit on who can. Who those are is measured and
written down in `simplon.cli.surface`.

## Using it

    pip install simplon

or, on macOS and Linux, through Homebrew:

    brew install marcozwyssig/public/simplon

The runtime dependencies are ranges, not exact pins: a product's own
`requirements.txt` is where exact versions belong, and a published package's
pins become its consumers' pins.

One extra: `pip install simplon[typecheck]` adds mypy, which the
`test:typecheck-python` gate runs. A product that does not declare that
command does not need it.

## Starting a product

In the git repository of the product, on Linux and macOS:

    curl -fsSL https://marcozwyssig.github.io/simplon/install.sh | sh

and in PowerShell on Windows:

    irm https://marcozwyssig.github.io/simplon/install.ps1 | iex

It needs git, and Python 3.11 or newer or docker, asks nothing unless
`--ask` is at the end (`... | sh -s -- --ask`), and changes nothing
outside the repository, except that without Python simplon's image stays in
docker. To read the script first, load it with
`curl -fsSL https://marcozwyssig.github.io/simplon/install.sh -o install.sh`,
read it, and run `sh install.sh`. [Getting
started](https://marcozwyssig.github.io/simplon/how/getting-started/) has the
rest: options, PowerShell, and what the script holds itself to.

The line is there because the very first launcher has a chicken-and-egg: a
fresh product has no venv, so it has no Simplon to write its launcher with. By
hand, that is:

    pipx run simplon init myctl --dir .

or `pip install simplon` into any venv and run `simplon init myctl --dir .` in
the product repo. Without `--dir` the skeleton lands in a new `./myctl/`
subdirectory instead of at the repo root, so pass `--dir .` whenever the repo
is already the product. After that the generated `myctl.sh` carries itself, and
a later `simplon init` refreshes it.

The product name is **optional** inside a git repository named after the
product, where the whole command is:

    simplon init

The name is read from the repository -- the `origin` remote's repository name,
or the working tree's root directory name when there is no remote yet -- and
the run prints which of the two it used. The argument still wins, because a
repository can be called `tooling` or hold two products at once. A name that
cannot be a product name is refused with the argument named as the fix rather
than mangled into one, and a directory with no `.git` is told what it is
missing. With the name read from the repository and no `--dir`, the skeleton
lands at the repository ROOT, since reading the name from the repository is
already the statement that the repository is the product.

The orchestrator block -- the directory holding `.venv`, `requirements.txt`,
`tests/unit/` and any Python the product has -- lands in `src/python/orchestrator`
by default, the directory template's python project (si#936). A product
that predates it keeps `deploy/provision/orchestrator`; one that owns its repo
root can put it anywhere with `--orch-dir`:

    simplon init myctl --dir . --orch-dir orchestrator

The value has to be a plain relative path under the target; an absolute one, or
one containing `..`, is refused rather than scaffolded somewhere unexpected. It
moves the whole block together -- both launchers' `LAUNCH_ORCH_DIR` and every
path derived from it -- so nothing needs a hand-edit afterwards. Pass the same
flag on a later refresh: `--force` overwrites the launchers, so an edit made by
hand does not survive one.

It writes ten files, and with `--image-pin <image>` (the installer's docker way)
`deploy/image/image.pin`, which names the kernel's image. Where the checksum of
simplon itself is known, `requirements.lock` stands beside `requirements.txt`, and
the launcher installs by checksum from its first run on:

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

None of them is Python: the launcher runs `simplon.cli.product`, which assembles the
CLI from the manifest. A body of the product's own goes into a module that an `impl:`
names, resolved on `PYTHONPATH`, which the launcher points at
`$LAUNCH_ORCH_DIR` for a templated product (`layout: template: 1`), or
`$LAUNCH_ORCH_DIR/src/python` for one that predates the template.

## Layout

`src/python/simplon/` is the kernel: the import package, the thing that gets
published. `src/python/tests/` is its suite. `src/python/orchestrator/` is
Simplon's own product surface -- its commands -- because Simplon is a product of itself and builds and
tests itself with itself. The orchestrator block stands where `simplon init`
writes it in every new product and has the same shape. If that shape is
awkward, Simplon feels it first.

The rest follows the directory template, `src/<technology>/<project>`: the
firn models in `src/firn/`, the website in `src/site/`, the plans in
`src/markdown/`, the image's Dockerfile in `src/docker/simplon/` and the
scripts for a CI host in `src/shell/ci-hosts/`. `deploy/` holds what the
kernel writes or reads there in every product: the shell completion and the
image pin.

## Why a gate is red

A gate can be red for several reasons, and they are not the same statement: the
**probe is red** (the suite ran and found something), the **setup failed** (the
suite never ran, because the preparation fell over first), or the run was
**killed** (a signal ended it, so it reported nothing at all). All are
`rc != 0`, and they stay that way -- an exit code is one bit and no reserved
value is invented for this. The distinction lives in what gets **written**:

* `test/reports/test-verdict.json` -- the stamp of the last invocation, always
  written, including for a run that never started. A run that leaves no record
  reads as the last green one, which is the defect this exists against.
* `environment.properties` in the run's allure results -- the same verdict
  inside the archive, where somebody handed only the HTML report still sees it.

`simplon.kernel.verdict` holds the five outcomes (`passed`, `failed`, `setup-failed`,
`not-run`, `killed`) and the reasoning; `simplon.tasks.testrun.assess_gate`
produces one per gate for a caller that wants it in hand rather than as an rc.

`killed` is read off the pytest child's wait status, which is negative when a
signal ended it, and the sentence names the **signal** rather than the number:
`killed (SIGTERM)`, not `rc -15`. The one number that does change is the gate's
own exit code, because `sys.exit(-15)` is taken modulo 256 and leaves a shell
reading `241` -- neither the signal nor anything reserved. A killed gate exits
`128+n` instead, which is what a shell already writes into `$?` for a child
killed by signal `n`.

A product whose lab is prepared through the gate's `precondition:` or
`preamble:` hooks gets this for free. A product that builds its lab **inside a
pytest session fixture**, where the kernel cannot see it, says so by writing the
failed stage into the file named by `$SIMPLON_SETUP_FAILED`:

```python
def pytest_sessionfinish(session, exitstatus):
    marker = os.environ.get("SIMPLON_SETUP_FAILED")
    if lab_never_came_up and marker:
        with open(marker, "w") as fh:
            fh.write("provision\n")
```

`.get`, not `[...]`: the same suite has to run under a bare `pytest` too -- from
an IDE, or in a checkout without the kernel -- and a `KeyError` raised out of
`pytest_sessionfinish` would turn "the lab did not come up" into an internal
error about a missing variable.

Nothing is imported from the kernel to do that, on purpose: it is a path in the
environment and a file with a stage name in it, so a suite in its own venv needs
no version of anything to stay in step with.

A run carrying passthrough args (`test system -k something`) is exploratory and
therefore partial. Its results are quarantined into their own dir, its archive
gets its own prefix, and its verdict gets its own stamp
(`test-verdict-filtered.json`) -- a one-test hunt can never overwrite the record
of the last full gate, in either direction.

## Developing Simplon

Simplon builds and tests itself with itself:

    pip install -e ".[typecheck]"
    ./simplon.sh test all
    ./simplon.sh build wheel

CI runs the same gates, and it spells the first one differently: `test all` is
an aggregate over `test simplon` (the pytest run), `test typecheck-python` (the
type gate, si#163) and `test release-notes` (si#156), and `ci.yml` names those
three leaves separately, with the notes check LAST rather than second. That is
not cosmetic. A GitHub job stops at its first failed step, so a release section
still to be written would otherwise go red in front of the type gate and the
wheel; locally nothing stops at a failure, so one command that runs all three is
the better shape. Typing `test all` here gets you the suite, the type gate and
the notes check in one go, and each leaf is still a command of its own when you
want just that one.

`test simplon` runs its tests side by side, in as many processes as the machine has
free cores and memory for, four at most, and says how many. `SIMPLON_MAX_PARALLEL=1` runs them
one after another in one process, and a larger number is taken as it is. A file
stays in one process, and any two files may run at the same moment; what a test
must see to for that is said in `src/python/tests/conftest.py`.

The type gate is the
kernel's own `test:typecheck-python`, placed on itself: what it covers and what
it excuses is stated in `mypy.ini`, and it pins the language level to the
`requires-python` floor rather than to whichever interpreter you have, so its
verdict is the same on your machine as in the pipeline.

## Releasing

A release is started from the button: **Actions -> release -> Run workflow**
(`workflow_dispatch`), with two inputs, `version` (`v0.1.13`, exactly as the
tag will be) and `dry_run`, which defaults to true. Rehearse first, then run it
again with `dry_run` off. From a terminal:

```sh
gh workflow run release.yml -f version=v0.1.13 -f dry_run=true
```

The run first fixes the commit it releases (si#1170): the optional input `commit`,
else the newest commit on `main` with a green `ci.yml` run (on `release/vX.Y` for
a patch), and every job checks out that commit, so a merge to `main` meanwhile
changes nothing. Then it runs `release all`, the same aggregate a checkout runs:
the release check, which refuses a commit without a green `ci.yml` run, then the notes,
then `release tag`, which cuts and pushes the tag. The tests are not rerun: the
green `main` run stands in for them, so a commit without green main CI gets no
tag. On the tag, the `artifacts` job builds the wheel and the image and runs the
image's test, whose arm64 half no `main` run covers: if it goes red, the tag stays and nothing is
published; rerun the failed job (only while the hand-off still holds what it
built, the `retention-days` of its upload steps in `release.yml`; after that the
whole run reruns and rebuilds) or cut the next patch version. After the tag, the wheel goes to PyPI via Trusted Publishing, and
then the Homebrew formula in `marcozwyssig/homebrew-public`, the website and the
kernel image go up. A dry run builds and checks all of it, and publishes
nothing: no tag, no wheel, no formula, no site, no image, no pin.

**The tag IS the version.** There is no number to edit first: `pyproject.toml`
declares `dynamic = ["version"]` and setuptools-scm derives it from the tag, so
choosing `v0.1.13` on the button is the whole act of choosing 0.1.13. A tag is
unique on the remote, which is what makes the number unclaimable twice --
whoever pushes it first has it, and the second run is told by `git push`
rather than by a reviewer.

**The commit has to be one `main` carries.** `release tag` refuses anything
else, and there is no second route: the workflow starts from the button and
from nothing else, so a hand-pushed tag releases nothing. A hotfix merges
first.

**A publish that fails after the tag is finished, not repeated.** Rerun the
failed job. Never cut a second tag for the same release.

**A push to `main` publishes nothing.** The PyPI release and the website
are both published by the release run. A merged documentation fix appears when
the next release is cut, and not before.

The release run runs no tests and archives no test report (si#789): the green
`main` run it relies on holds the report. A red run on a tag is rerun, never
retagged, and a real defect gets the next patch version.

The full story, including what the guard deliberately does not check, is on the
site: <https://marcozwyssig.github.io/simplon/how/releasing/>.

Between tags the kernel calls itself `0.1.12.post1.dev4+g1234abc`: the release
it descends from, plus how far. `simplon init` pins the released part
(`simplon==0.1.12`) into a scaffolded product's `requirements.txt`, because a
pin has to name something PyPI actually has.
