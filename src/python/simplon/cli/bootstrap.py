"""simplon.cli.bootstrap - scaffold a fresh product onto the delivery orchestrator (netctl#651 strand 4).

A brand-new product has no shim, no manifest and no product package yet, so it cannot reach the kernel
through its own CLI. This module is the ONE kernel entry that runs WITHOUT a product context: it writes a
minimal, valid product skeleton and prints the next steps, after which the new product configures only its
`<product>.yaml`.

Run it standalone (with `simplon` installed, e.g. `pip install simplon`)::

    simplon init [<product>] [--dir DIR] [--orch-dir DIR] [--force]
    simplon init [<product>] [--dir DIR] --start IMAGE [--answer NAME=VALUE ...]      # `simplon.cli.start`

`python -m simplon.cli.bootstrap <product> ...` keeps working for anyone who has it in muscle memory, but
the console script is the entry point the README documents.

It renders, mirroring the shape netctl's own `netctl.yaml` + `netctl.sh` use but stripped to the bones:

    <product>.sh                                     the entry point (bash): declares the four LAUNCH_*
                                                     params, provisions a host venv, execs the CLI
    <product>.cmd                                    the same entry point for Windows (cmd.exe)
    <product>.yaml                                   the starter manifest (commands + the ci/cd/support
                                                     tree the Pydantic loader accepts)
    <orch-dir>/requirements.txt                      the host-venv deps: the kernel pinned by version
                                                     (`simplon==...`) + product-only pins
    <orch-dir>/tests/unit/.gitkeep                   the project's unit-test level (si#936)

No Python (si#671): the launchers run `simplon.cli.product`, which builds the CLI from the manifest. What a
package used to hold - the name, the root, the environment variable, the backends - is derived there.

`<orch-dir>` is `src/python/orchestrator` for a fresh init unless `--orch-dir` says otherwise (#4, si#936);
`deploy/provision/orchestrator` is the pre-template default (si#130) that existing products keep. It is the
block LAUNCH_ORCH_DIR points at, and both shims derive their venv, their requirements file and PYTHONPATH
from that one variable, so the whole block moves together. A module of the product's
own goes to `<orch-dir>/orchestrator/` and is named by an `impl:`; that name is an identifier on PYTHONPATH, not
a location.

The generated manifest VALIDATES through `simplon.manifest.load.load`, so the new product has a working,
manifest-driven CLI right away (`./<product>.sh help`) - the launcher provisions its own venv and installs
the pinned kernel from PyPI on first run; nothing needs vendoring.

Design / scope (best-effort MINIMAL slice; netctl#651 strand 4 is under-specified on purpose):

    IN this slice
      - a starter manifest in the COMMAND TREE form that loads clean and shows ALL FIVE phases of the
        CI/CD loop plus `support` (si#33), each holding at least one command: an agnostic group that
        collapses to one flat command (`build`), two env-first groups (`deploy`, `monitor`), two commands
        that place a catalogue coordinate rather than a body of their own (`release tag`,
        `support install`), a WORKING aggregate (`all` is an impl-less `depends_on: [build, up]` command
        the kernel binds via assemble(step_context=...), so `<product> all` runs build->up, not a dead
        placeholder) and the env matrix;
      - the two launchers (`.sh` + `.cmd`) + requirements (the kernel pinned by version), so
        `./<product>.sh help` runs on a fresh clone with nothing to vendor;
      - PURE render (text only, no I/O, no yaml/pydantic import) split from the file-writing, so the manifest
        can be validated and the file set asserted in unit tests;
      - clobber-safety: refuses to overwrite an existing file unless `--force`;
      - a product whose manifest is a firn model gets everything but the YAML (si#1346): the kernel refuses a
        product with both.

    DEFERRED to a fuller scaffolder (documented, deliberately NOT built here)
      - a `bootstrap`/`init` subcommand woven into an assembled product CLI (the `simplon` console
        script covers the pre-product case, which is the only one that cannot go through a product);
      - `git init` automation (side-effecting VCS state); a one-command scaffold + verify flow is left
        to a repo-root wrapper script, deferred here;
      - schema-per-section docs, includes/anchors and a `--profile` menu (network-lab vs plain-service) that
        seeds a richer manifest;
      - a post-scaffold `verify` that boots the generated CLI headless and asserts the surface.
"""
from __future__ import annotations

import argparse
import contextlib
import os
import re
import sys
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path

import simplon
from simplon.adapters import pypi
from simplon.manifest import context, launcherenv, layout, modelfiles, starter
from simplon.tasks import gitops, pythonlock
# si#690: the launchers' renderer lives one layer down, so `support launchers` can reach it; the
# scaffold and `--launchers-only` use it from there, under the names they always had.
from simplon.tasks.launchers import (DEFAULT_ORCH_DIR, LF, TEMPLATE_ORCH_DIR, USERBASE_CHECK,  # noqa: F401
                                     VENV_CHECK,  # noqa: F401
                                     _render_launcher, entry_module, env_var_name, launcher_bytes, launcher_env_pass,
                                     render_estate, launcher_left_out, launcher_orch_dir, launcher_templated, newline_for,
                                     pkg_dir_for, python_root, shim_relpath, validate_orch_dir,
                                     validate_product_name, write_launchers)

#: The way out of every refusal below, spelled once. Each of them has the SAME fix - name the product
#: yourself - and a message that only says what went wrong leaves a first-time user with a broken command
#: and no next move.
_NAME_THE_ARGUMENT = ("give the name as the argument instead: `simplon init <product>` "
                      "(a lowercase slug: a letter, then letters, digits and hyphens, e.g. 'fooctl')")


@dataclass(frozen=True)
class RepositoryDefault:
    """What the repository a `simplon init` runs in says the product should be called, and where it is.

    `source` is carried rather than reconstructed because the run PRINTS it: two defaults fall out of one
    omitted argument (the name, and with it the target directory), and a user who did not type either has
    to be told which repository was read and where the skeleton went.
    """

    #: The product name, already through `validate_product_name`.
    name: str
    #: Where it was read from, in words, for the note the CLI prints.
    source: str
    #: The repository's working-tree root - the scaffold target a defaulted name implies.
    root: Path


def repository_name_from_url(url: str) -> str:
    """The repository name a remote URL spells, with the URL's own punctuation dropped and NOTHING else.

    A trailing `/` and a trailing `.git` belong to the URL rather than to the name, so removing them is
    parsing. Everything after that is handed on untouched, `Ops%20Tools` and `my.ctl` included, and
    `validate_product_name` is what refuses them - which is the point: a name repaired here would be
    repaired silently and by the wrong layer, and the caller could no longer tell whether the repository
    really is called that.

    The split is on `/` AND `:` because git accepts the scp-like `git@host:acme/netctl.git`, where the
    last path separator before the name may be a colon.

    The slash is stripped AGAIN after `.git` comes off, and that is not belt-and-braces: a remote
    pointing straight at a git directory, `/srv/git/netctl/.git`, is an ordinary local remote, and
    removing the suffix re-exposes the separator in front of it. Stripping once left an empty name and a
    refusal quoting `''`, which names the value and explains nothing.
    """
    trimmed = url.strip().rstrip("/")
    if trimmed.endswith(".git"):
        trimmed = trimmed[:-len(".git")].rstrip("/")
    return re.split(r"[/:]", trimmed)[-1]


#: The `user[:password]@` between a URL's scheme and its host. Anchored on `//` so the scp-like
#: `git@github.com:acme/netctl.git` is left alone: that `git@` is the ordinary shape of an SSH remote and
#: carries no secret, while `https://oauth2:TOKEN@host/...` carries one in every character after the colon.
_URL_CREDENTIALS_RE = re.compile(r"(?<=//)[^/@]+@")


def redact_url(url: str) -> str:
    """`url` with any embedded credentials replaced by `***@`, for printing.

    The remote URL is quoted back to the user - it is the answer to "where did this name come from" - and
    a remote URL is one of the places a token routinely lives. GitLab CI writes
    `https://gitlab-ci-token:<job token>@gitlab.com/...` into every job's checkout, and a PAT-based HTTPS
    clone looks the same. Printing that verbatim puts a live credential into terminal scrollback and, far
    worse, into a CI log that outlives the job.

    Replaced rather than deleted, so the printed URL is visibly not the one in `.git/config` instead of
    silently differing from it. A bare `user@` goes too: it is not a secret, but a rule that has to decide
    which halves of a userinfo field are safe would be a rule that can be wrong.
    """
    return _URL_CREDENTIALS_RE.sub("***@", url)


def _git(args: list[str], *, cwd: Path) -> str | None:
    """One read-only git call from `cwd`: its trimmed stdout, or None when git had no answer to give.

    NO ANSWER COVERS BOTH A NON-ZERO RC AND AN EMPTY STDOUT, and collapsing them is the point rather than
    a shortcut. This is the ambiguity CLAUDE.md hunts, and the callers below are exactly where it would
    bite: an empty `--show-toplevel` would become `Path("")`, which resolves to the CURRENT directory, so
    a repository that could not name its own root would scaffold into wherever the command was typed and
    call it a success. Every caller here wants a non-empty string or nothing, and there is no third
    meaning for either of them to carry.

    No git on PATH at all is a different condition and gets its own sentence at the call site, so it is
    raised as OSError. `run` returns it as `not_started` since si#653; this turns it back into the
    exception the call site answers, because "no answer" is not what it is.
    """
    result = gitops.git(cwd, *args)
    if result.not_started:
        raise OSError(result.not_started)
    return (result.out.strip() or None) if result.ok else None


def repository_default(start: Path) -> RepositoryDefault:
    """The product name the repository containing `start` implies, or ValueError naming the fix (si#129).

    WHICH NAME, and why the remote wins. The `origin` remote's repository name and the working tree's
    root directory name disagree the moment somebody clones into a differently named folder, and the
    remote is the one that survives it: `git clone .../netctl.git myproject` makes the directory an
    accident of one machine while the remote still carries the name the product is published under. A
    linked git worktree is the same case from the other side - its basename is `agent-3f2a` and the
    product is still netctl. So the remote is the primary and the working tree is the FALLBACK rather
    than a competitor: a repository with no remote yet is the ordinary state of a brand-new product, and
    failing there would refuse the one case this default exists for.

    The fallback reads `git rev-parse --show-toplevel`, not `start.name`. Running the command from a
    subdirectory would otherwise name the product after the subdirectory, silently.

    A DEFAULT, NEVER A DECREE, and si#102 is the fresh counter-example: its generator derived a CMake
    target from `root.name` and got the product name wrong, because a directory is named for where it
    sits and not for what it is. A repository can be `tooling`, or a monorepo holding two products. So
    the argument still wins, and a repository whose name cannot BE a product name is refused with the
    argument named rather than mangled into something that half works.
    """
    # ONE try over BOTH calls. `_git` states that OSError is the call site's to answer, and a guard on
    # only the first would leave the second able to traceback out of `simplon init` - which is exactly
    # what `main` promises never happens. The window is small (git on PATH for one call and gone for the
    # next) and the cost of closing it is an indent.
    try:
        toplevel = _git(["rev-parse", "--show-toplevel"], cwd=start)
        if toplevel is None:
            raise ValueError(
                f"no product name was given and {start} is not inside a git repository, so there is no "
                f"repository name to read; run it inside one, or {_NAME_THE_ARGUMENT}")
        root = Path(toplevel).resolve()
        url = _git(["remote", "get-url", "origin"], cwd=root)
    except OSError:
        raise ValueError(
            f"no product name was given and git is not on PATH, so the repository's name cannot be "
            f"read; install git or {_NAME_THE_ARGUMENT}") from None

    if url:
        # Redacted, and never the raw string: this URL is printed back to the user and to whatever log is
        # capturing the run. See `redact_url`.
        raw, source = repository_name_from_url(url), f"the 'origin' remote ({redact_url(url)})"
    else:
        # "No URL" rather than "no remote": `_git` gives the same nothing for a missing remote and for one
        # configured with a blank url, and a message that picked one of the two would be wrong about the
        # other.
        raw, source = root.name, f"the working tree at {root}, which has no 'origin' remote URL"

    try:
        name = validate_product_name(raw)
    except ValueError as exc:
        raise ValueError(
            f"{exc}. It was read from {source}, because no product name was given. It is not repaired "
            f"here on purpose: the name becomes the launcher's filename, the manifest's filename, the "
            f"package path and the <PRODUCT>_ENV variable stem, so a mangled one would name all four "
            f"after something nobody chose. So {_NAME_THE_ARGUMENT}") from None
    return RepositoryDefault(name=name, source=source, root=root)


# --- reducing this kernel's version to one a scaffolded product may pin -----------------------------------
#
# Three peelings and one gate, in that order. The peelings undo exactly what setuptools-scm ADDED to the
# tag; the gate then asks whether what is left is a version somebody published.
#
#   +g1234abc[.d20260905]   the local segment: the node, and a date when the tree was dirty. Never part
#                           of a published version - PyPI refuses one outright - so it always comes off.
#   .post1.dev3             the `no-guess-dev` DISTANCE marker: "3 commits past the tag, which was a
#                           release". Both halves together mean distance; either alone does not, which is
#                           why they are peeled as one unit and not separately.
#   what remains            the tag. It is the pin if it names a published version.
#
# The gate is PEP 440's normalised public version MINUS a `.dev` component, because a `.dev` version is by
# definition unfinished and unpublished. Everything else is deliberately let through:
#
#   1.0          two components is a legal version and a legal tag. The release workflow triggers on
#                `v*` and constrains the shape no further, so a parser stricter than the tag namespace is
#                a trap: `git tag v1.0` would publish a wheel whose `simplon init` fails for every user.
#   0.1.12.post1 a post-release. Published, installable, and a perfectly ordinary thing to tag.
#   0.2.0rc1     a pre-release. `pip install simplon==0.2.0rc1` INSTALLS it - an exact `==` is an explicit
#                request and pre-release exclusion does not apply to one (measured, not assumed). Refusing
#                it would break `simplon init` for whoever deliberately installed a release candidate,
#                which is the same defect as refusing `1.0`, arrived at from the other side.
#
# WHY NOT CONSTRAIN THE TAG IN THE WORKFLOW INSTEAD. That was the other repair available, and it is a
# policy - "this project may not have a version shaped like that" - invented to accommodate a parser
# rather than because anybody wants it. Widening the parser removes the need for the policy, and after it
# every version that gets through is one `pip install` can actually resolve. There is nothing left for a
# tag gate to protect.
#
# THE ONE SENTINEL. `0.0` is not a shape, it is setuptools-scm's hard-coded stand-in for "found no tag at
# all" (vcs_versioning/_backends/_git.py, and the same literal in the hg and jj backends). A shallow
# `actions/checkout` produces exactly that - with a WARNING and not an error - so it is refused by name.
# It is the only value here rejected for what it means rather than for how it is spelled, and it is a
# second line: the first is `fetch-depth: 0` on every checkout, asserted in tests/test_version_source.py.
_LOCAL_SEGMENT_RE = re.compile(r"\+[A-Za-z0-9.]+$")
_DISTANCE_RE = re.compile(r"\.post\d+\.dev\d+$")
_PUBLISHED_RE = re.compile(r"^\d+(?:\.\d+)*(?:(?:a|b|rc)\d+)?(?:\.post\d+)?$")

#: setuptools-scm's "no tag found" fallback. See the sentinel note above.
_NO_TAG_SENTINEL = "0.0"


def released_pin(version: str) -> str:
    """The kernel version a scaffolded product may pin, derived from `version`, or ValueError.

    THE PROBLEM THIS SOLVES (#3). The pin goes into a generated product's `requirements.txt` as
    `simplon==<x>`, and that file is the first thing its author runs `pip install -r` against. It must
    therefore name a version that EXISTS on PyPI. Since the kernel's own version now comes from the git
    tag, a kernel built anywhere but at a tag calls itself something like `0.1.12.post1.dev3+g1234abc` -
    correct for the kernel, and fatal as a pin: `pip install simplon==0.1.12.post1.dev3+g1234abc` resolves
    to nothing, and the product arrives broken.

    THE DECISION, and why it is not "pin what we are". A dev build is not published, so no `==` pin can
    name it truthfully. The closest true statement available is the release the build DESCENDS FROM, and
    the `no-guess-dev` version scheme was chosen precisely so that this string carries it: the release is
    the part before `.post`. So a product scaffolded from a developer's checkout pins the newest kernel
    that actually shipped - older than the one doing the scaffolding, never newer, and always installable.

    THE ALTERNATIVES, and why not. Pinning `0.1.13.dev3+…` writes a broken file. Pinning the default
    scheme's guessed `0.1.13` writes a file that is broken TODAY and might start working later on a
    version nobody verified against. Refusing to scaffold at all from an untagged tree would fail the one
    command every new user runs first, for a reason that is the kernel's business and not theirs.

    WHAT IT ACCEPTS is every published shape, not just `N.N.N` - two components, a post-release and a
    pre-release all get through, because the release workflow triggers on `v*` and a parser stricter than
    the tag namespace turns a legal tag into a wheel whose `simplon init` fails for everybody. The block
    comment above this function has the reasoning and the measurement for each.

    WHAT RAISES is a `.dev` version (unfinished by definition, and never published), anything a changed
    version scheme produces that is not PEP 440, the `0.0.0.dev0+unknown` a kernel reports when it is
    neither built nor installed, and setuptools-scm's `0.0` no-tag sentinel. Each means "no released
    version can be derived from this", and the honest place to say so is here - loudly, in the
    scaffolder's own process - rather than in somebody else's `pip install` a week later. `main()` turns
    it into a message and exit code 2, not a traceback.
    """
    peeled = _LOCAL_SEGMENT_RE.sub("", (version or "").strip())
    peeled = _DISTANCE_RE.sub("", peeled)
    if not _PUBLISHED_RE.match(peeled) or peeled == _NO_TAG_SENTINEL:
        raise ValueError(
            f"simplon.cli.bootstrap: cannot derive a released kernel version from {version!r}, so there is "
            f"no pin a scaffolded product could install; expected a published version ('0.1.12', '1.0', "
            f"'0.2.0rc1') or a no-guess-dev descendant of one ('0.1.12.post1.dev3+g1234abc'). "
            f"'0.0.0.dev0+unknown' means this kernel is neither built nor installed - install it "
            f"(`pip install -e .`) and scaffold again. A version built on '0.0' means setuptools-scm "
            f"found no tag at all, which is what a shallow `git clone --depth 1` looks like - fetch the "
            f"history (`git fetch --unshallow --tags`) and build again")
    return peeled


# --- file templates (PURE text; @@PRODUCT@@ / @@PKG_DIR@@ / @@KERNEL_PIN@@ substitute) ------
# Kept as literal strings with sentinel placeholders (not str.format) so the embedded shell/python braces
# stay verbatim and free of escaping. render() substitutes both tokens.

_REQUIREMENTS = """\
# Host-Python deps for the @@PRODUCT@@ orchestrator.
#
# The kernel is an ordinary dependency now. Bump the pin to move to a new
# kernel, or add a package of your own below, then run
# `./@@PRODUCT@@.sh support launchers`: it writes the launchers for it and
# requirements.lock beside this file, which holds every package with its
# sha256 and is what the launcher installs. Commit both. Declaring the
# `test:typecheck-python` gate? Its mypy is an optional extra, so write
# `simplon[typecheck]==...` here instead.
#
# The number below is not typed by anyone: it is the RELEASED version of the
# kernel that scaffolded this product (simplon.cli.bootstrap.released_pin). When
# that kernel was itself a development build, this is the release it descended
# from - the newest simplon on PyPI at the time, and one that installs.
simplon==@@KERNEL_PIN@@

# --- @@PRODUCT@@-product-only deps ---
"""

#: The file the block below goes into. Named rather than spelled inline, because three things key on it:
#: the template map, the one branch in `write` that treats it unlike every other scaffolded file, and the
#: test that drives a real `git check-ignore` over a scaffold.
GITIGNORE = ".gitignore"

#: The line that says the block is already here. Detection is a plain substring search for this, and a
#: search is ALL that is ever done with it: nothing looks for a closing marker, because nothing ever
#: rewrites what sits between two. A closing marker would be a promise to re-render the block later, and
#: si#110 measured what that promise costs - `support:toolchain` round-tripped a product's manifest
#: through `yaml.safe_dump` and forty-two comment lines went with it.
GITIGNORE_MARKER = "# --- written by simplon ---"

#: What the kernel puts in a product's tree, and therefore what a product must not be asked to discover
#: on its first `git status` (si#155). MEASURED on a scaffolded product driven through `./<p>.sh help`,
#: `support toolchain python 3.12`, `build deps`, `build unit` and `build analyse`: with no `.gitignore`
#: at all, `git status --porcelain` answers
#:
#:     ?? .simplon-toolchain/
#:     ?? deploy/provision/orchestrator/src/python/orchestrator/__pycache__/
#:     ?? src/__pycache__/
#:     ?? src/pydemo/__pycache__/
#:
#: - 80 MB of it the python profile's user base, and three of the four entries produced by a run nobody
#: would call a build. The one under the orchestrator block arrives from `./<product>.sh help` as soon as a
#: product has a module of its own there: the kernel imports every body the manifest names.
#:
#: THE RULE IS NOT "IGNORE EVERYTHING THE KERNEL WRITES". Three populations are deliberately absent, and
#: each absence was checked rather than reasoned about.
#:
#: * The paths that ALREADY IGNORE THEMSELVES. pytest and mypy each drop a `.gitignore` holding `*` into
#:   the cache directory they create. Driven on the scaffolded product, `git check-ignore -v` names each
#:   cache's OWN file as the rule that hides it, which is why `.pytest_cache` and `.mypy_cache` are
#:   missing from the four lines above even though both directories are there. The 0.10.0 notes told a
#:   product to add three lines here; two of them were already unnecessary on the day they were written,
#:   and a block carrying them would read as though it were doing that work.
#:
#:   A VENV IS NOT IN THAT SET, AND IT LOOKED LIKE IT WAS. `python -m venv` writes the same self-ignoring
#:   file, but only since CPython 3.13, where `EnvBuilder` gained `scm_ignore_files`. Measured on the two
#:   sides: `python:3.12.14` leaves no `.gitignore` in a fresh venv at all, `python:3.13.15` writes one
#:   holding `*`. The first version of this block therefore carried no `.venv` rule and was GREEN on a
#:   3.13 developer box and RED in CI, which runs 3.12 - and CI is the honest reading, because the
#:   launcher is written to survive a bare host and pins no host python at all. So `.venv/` is a rule
#:   here, unanchored: that one line covers `<orch-dir>/.venv` wherever `--orch-dir` puts it AND a pytest
#:   gate's `<suite>/.venv`, on every interpreter a product might be provisioned with.
#: * The files the kernel GENERATES TO BE COMMITTED. si#102's `CMakeLists.txt` (the product root and
#:   every target directory), `<product>.sln` and each `<target>.csproj` carry a `DO NOT EDIT` header
#:   and land among the SOURCES, never under `build/`; so do `nuget.config`, `deploy/completions/
#:   <product>.bash`, `.github/workflows/*.yml` and the generated CLI module. An ignore rule that
#:   swallowed any of them would silently reverse a decided question, so a test drives the si#102
#:   generator over a real tree and asserts git can still see every file it wrote.
#: * What ANOTHER TOOL'S CONVENTION names and a product already ignores its own way. `bin/` and `obj/`
#:   are MSBuild's, and any .NET product's ignore file carries them; unanchored here they would also
#:   hide a `bin/` of shell scripts, which is a far more common directory than either.
#:
#: WHICH LINES ARE ANCHORED IS A MEASUREMENT TOO. A leading `/` pins a pattern to the product root; a
#: bare name matches at every depth. The first four are written at the root and only there
#: (`steplog`/`tools`/`site`/`docs`/`nuget` all build on `root / "build"`, `PYTHONUSERBASE=
#: /src/.simplon-toolchain` over a root bind mount, `docs.GRADLE_STATE`, `testrun.REPORTS`), so they are
#: anchored - and `build/` unanchored would additionally swallow a target directory named `build`, into
#: which si#102 writes a `CMakeLists.txt` that is meant to be committed. The last three cannot be
#: anchored: `allure-results`/`allure-report` keep their names under a `reports:` a product may move,
#: `.venv` follows `--orch-dir` and a gate's `suite:`, and `__pycache__` lands wherever python imported
#: something.
#:
#: WHAT IS NOT HERE AND CANNOT BE. Three kernel outputs sit at a path the MANIFEST names, and two of
#: those keys have no default at all - `website: output:` and `build:cli-reference`'s `output`, which is why this
#: kernel gitignores `src/site/content/with-what/commands.md` by hand. The kernel refuses those sections
#: rather than guessing a path, so a scaffolder running before any of them exists cannot write their
#: lines either.
#:
#: `website: source:` LEFT THAT LIST IN si#183 and is the one place this block could now grow: hugo's
#: `resources/`, `public/` and `.hugo_build.lock` live under it, and the kernel knows where it is by
#: default. It is deliberately NOT added here today. si#155's own rule was that the list came first and
#: the rule second - every line in the block below was measured by driving a scaffolded product through
#: real commands - and these three have not been, because `simplon init` scaffolds no `website:` section at
#: all, so a fresh product has no website for them to be about. Three lines of noise in every scaffolded
#: `.gitignore` bought on reasoning rather than measurement is the trade si#155 refused.
#: They are published on `how/getting-started.md` as the product's own; this constant is the part a
#: scaffold can be sure of.
_GITIGNORE = f"""\
{GITIGNORE_MARKER}
# Paths the kernel's own commands leave in this tree. Appended once and never rewritten, so edit,
# reorder or delete any line and a later `simplon init` will leave your version alone.
#
# Not here on purpose: .pytest_cache and .mypy_cache each write their own `.gitignore` holding `*`, so
# git already cannot see them; si#102's generated CMakeLists.txt / .sln / .csproj, the generated
# completions, workflows and nuget.config are meant to be COMMITTED; and `bin`/`obj` belong to MSBuild's
# ignore file rather than to this one.

# `build deps` installs pytest and mypy into the bind mount, because a --user container may write
# nothing else (si#121). Measured at 80 MB, 61 of them mypy's mypyc-compiled binary.
/.simplon-toolchain/

# Every build output the kernel names: build/logs/ (a log per step plus the run transcript, si#148),
# build/tools/bin, build/hugo-cache, build/docToolchain, build/home, build/nuget, and the
# `cmake -B build` the C++ profile runs. Anchored, because a target directory named `build` is a source
# tree and si#102 writes a committed CMakeLists.txt into it.
/build/

# gradle's project-local state, which docToolchain's own gradle writes during `build:documents`.
/.gradle/

# Where a test gate puts its allure run, its junit xml and its verdict stamp. This is the kernel's
# DEFAULT for `suites: reports:` WITHOUT the template marker. A templated scaffold (`layout: template: 1`,
# which `init` writes) reports to `build/reports`, which `/build/` above already ignores; a product that
# moves that key owns the line for the new place.
/tests/reports/

# The two of those whose names are fixed wherever `reports:` points, so a moved report directory still
# does not put a run's results in front of a reviewer.
allure-results/
allure-report/

# The launcher's host venv, and a pytest gate's. NOT anchored, so it holds wherever `--orch-dir` and a
# gate's `suite:` put one. A venv self-ignores only from CPython 3.13 on (EnvBuilder.scm_ignore_files):
# measured, python:3.12.14 writes no `.gitignore` into one and python:3.13.15 does, and the launcher pins
# no host python.
.venv/

# The kernel imports every module your commands name on EVERY run, so `./<product>.sh help` leaves one of these
# beside your own first body. A containerised `build unit` adds one per package it collects.
__pycache__/
"""


#: What `simplon init` puts in the `tests/` directory it creates (si#250).
#:
#: A DIRECTORY WITH A README BEATS A CONVENTION NOBODY READS, and that is not a slogan - the product that
#: filed si#250 wrote such a file by hand, after reading another product's tree to work out where
#: its tests were supposed to go. The kernel defaults two paths into here (`tests/reports` for a merged
#: report, `tests/acceptance` for scenarios), so the directory is where the kernel is already looking.
_TESTS_README = """\
# tests/

The tests that look at more than one component live here, one directory per level:

| path | what is in it |
| --- | --- |
| `tests/integration/` | the tests over components that work together |
| `tests/acceptance/` | your `.feature` scenarios; `docs acceptance` reads them |
| `tests/system/` | the system tests that run against a deployed @@PRODUCT@@ |
| `build/reports/` | the merged test report `test report` writes (git-ignored) |

The unit and component tests of a component stand beside it, in
`src/<technology>/<component>/tests`, or where its build tool looks for them
(`src/test/java`).

If this directory is not where your tests live, say so in `@@PRODUCT@@.yaml` rather than
working around it per command:

```yaml
layout:
  tests: test
```
"""


#: The same advice for a product whose manifest is a firn model (si#1346).
_LAYOUT_IN_YAML = """in `@@PRODUCT@@.yaml` rather than
working around it per command:

```yaml
layout:
  tests: test
```
"""
_LAYOUT_IN_MODEL = """in the model below `src/firn/delivery/` rather than
working around it per command:

```firn
layout {
  tests = "test"
}
```
"""


_SRC_README = """\
# src/

Sources sit under `src/<technology>/<project>`, with the project's own tests in `tests/` and its packaging in
`pkg/<kind>/` (`docker/`, `msi/`, `nuget/`). Tests over more than one project sit under `tests/<level>` at the root,
outputs under `build/`.
`./@@PRODUCT@@.sh test layout` is red for a file that is neither there nor under `layout:` in the manifest;
`./@@PRODUCT@@.sh support layout` shows the whole tree against the template.
"""


def _templates(name: str, orch_dir: str, env_pass: tuple[str, ...] = (), templated: bool = True) -> dict[str, str]:
    """The (relative POSIX path -> template) map for a product, BEFORE placeholder substitution."""
    return {
        f"{name}.sh": _render_launcher(name, "launch.sh.j2", orch_dir, env_pass, templated),
        f"{name}.cmd": _render_launcher(name, "launch.cmd.j2", orch_dir, env_pass, templated),
        f"{name}.yaml": starter.MANIFEST,
        GITIGNORE: _GITIGNORE,
        f"{orch_dir}/requirements.txt": _REQUIREMENTS,
        f"{layout.DEFAULT_TESTS}/README.md": _TESTS_README,
        f"{layout.DEFAULT_TESTS}/acceptance/.gitkeep": "",
        f"{layout.DEFAULT_TESTS}/system/.gitkeep": "",
        "src/README.md": _SRC_README,
        # the project's unit-test level (si#936 R9): the block dir is the python project dir, tests/unit below
        **({f"{orch_dir}/tests/unit/.gitkeep": ""} if templated else {}),
    }


def render(name: str, *, orch_dir: str = DEFAULT_ORCH_DIR, env_pass: tuple[str, ...] = (),
           templated: bool = True) -> dict[str, str]:
    """PURE: the product skeleton as a {relative POSIX path -> file content} map, with @@PRODUCT@@,
    @@PKG_DIR@@ and @@KERNEL_PIN@@ substituted. No I/O, no yaml/pydantic import - so a test can validate the
    rendered manifest through the real loader and assert the exact file set without a filesystem or the
    product's deps.

    `orch_dir` moves the whole block: the requirements file, the package source, both shims' LAUNCH_ORCH_DIR
    and the place the manifest tells the reader to put a body of the product's own. The function default is
    the pre-template `deploy/provision/orchestrator` (si#130) that existing products keep; `simplon init`
    itself passes `src/python/orchestrator` (`TEMPLATE_ORCH_DIR`) when `--orch-dir` is absent.

    `templated` is the shape of the python import root below the block dir (si#936 R9): True, the default,
    is the directory template where the block dir IS the project (own modules in `<orch>/orchestrator/`, tests in
    `<orch>/tests/unit/`); False is the pre-template `<orch>/src/python/orchestrator/`, and only `--launchers-only` asks for it, for a
    product whose manifest does not declare `template: 1`. The manifest text itself is always the template's."""
    product = validate_product_name(name)
    block = validate_orch_dir(orch_dir)
    pkg_dir = pkg_dir_for(block, templated)
    # Still pure - a module constant read, no I/O - and it raises BEFORE any of the other files are
    # rendered, so a kernel that cannot name a released version scaffolds nothing at all rather than a
    # tree with one un-installable file in it.
    kernel_pin = released_pin(simplon.__version__)
    return {
        rel: (template.replace("@@PRODUCT@@", product)
                      .replace("@@PKG_DIR@@", pkg_dir)
                      .replace("@@KERNEL_PIN@@", kernel_pin))
        for rel, template in _templates(product, block, env_pass, templated).items()
    }


def starter_env_pass(name: str) -> tuple[str, ...]:
    """The names the starter manifest's launchers forward, derived as `--launchers-only` derives them for a grown
    manifest (`launchers.launcher_env_pass`). si#1170: its `release tag` derives the App token and the release job's
    decision, so a fresh scaffold rendered with an empty list would be refused by its own stale-launcher check on
    the container route. Not in `render`, which stays pure."""
    import yaml

    from simplon.tasks import deploy

    data = yaml.safe_load(manifest_yaml(name))
    return launcherenv.declared(data, derive=lambda command: deploy.variables_read(data, command), product=name)


def manifest_yaml(name: str) -> str:
    """Just the rendered starter manifest text (the piece a test feeds to simplon.manifest.load.load)."""
    return render(name)[f"{validate_product_name(name)}.yaml"]


def apply_ignore_block(path: Path, block: str) -> bool:
    """Put `block` into the `.gitignore` at `path` if the marker is not there yet; return whether it wrote.

    THE ONE SCAFFOLDED FILE THAT IS NOT THE SCAFFOLD'S. `<product>.yaml` and the two launchers
    are the kernel's output, so `write` may refuse to clobber them and `--force` may
    overwrite them. A `.gitignore` is a file the wider world already maintains - `simplon init` lands at
    the repository ROOT now (si#129), and a repository being adopted onto simplon usually has one - so
    both of those answers are wrong here: refusing would fail the whole scaffold over a file the scaffold
    does not own, and forcing would delete the product's rules.

    SO IT ONLY EVER APPENDS, and that is si#110's finding applied one file over. `support:toolchain`
    round-tripped a product's manifest through `yaml.safe_load`/`safe_dump` and forty-two comment lines -
    nearly every explanatory line the scaffold had written - did not come back. What replaced it keeps
    every existing byte and splices. This does less than that and needs to: existing bytes are not read
    for structure at all, only searched for the marker, so there is nothing here that a hand-edited,
    reordered or partly deleted block can confuse. The block cannot be duplicated (the marker is the
    guard), cannot be reordered into meaning something else (nothing looks at position) and cannot eat a
    product's rules (nothing is rewritten). The cost is stated rather than hidden: a block that goes
    stale is never refreshed, which is the correct trade for a file the product owns - the current list
    is published on `how/getting-started.md`.

    `--force` does not reach this, deliberately. A forced re-scaffold must not be how somebody discovers
    their ignore rules are gone.

    RAISES ValueError when the existing file cannot be read as text - a directory under that name, a
    `.gitignore` some editor saved as UTF-16, a permission the caller does not have. That is a real
    condition rather than a hypothetical, and it is the one place this function meets a file nobody here
    wrote. It is a ValueError and not a bare traceback because `main` catches exactly that and turns it
    into a message and exit code 2: taking the file out of the clobber rule took it out of the exception
    contract that protects every other scaffolded path too, and `main`'s own comment sets the bar - a
    traceback out of `simplon init`, the first command any new user types, is the wrong end of the tool
    to be shown. The message says the rest of the scaffold is already written and prints nothing else,
    because the block is in the file the message names.
    """
    if not path.exists():
        path.write_text(block, encoding="utf-8", newline=LF)
        return True
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise ValueError(
            f"simplon.cli.bootstrap: the rest of the skeleton is written, but {path} could not be read as "
            f"UTF-8 text ({exc.__class__.__name__}: {exc}), so simplon's ignore block was not added to "
            f"it. Add it by hand - every other product's scaffolded {GITIGNORE} carries the same lines - "
            f"or move that path aside and run `simplon init --force` again") from exc
    if GITIGNORE_MARKER in text:
        return False
    # Close a last line the product left open, then one blank line, so the block never lands glued to
    # somebody's final rule - `foo.log# --- written by simplon ---` is not a comment, it is a pattern.
    lead = ("" if text.endswith("\n") else "\n") + "\n" if text else ""
    with path.open("a", encoding="utf-8", newline=LF) as handle:
        handle.write(lead + block)
    return True


def image_pin(reference: str, kernel_version: str) -> str:
    """`deploy/image/image.pin` for a scaffolded product (si#1458), so a machine with docker and no Python has the container
    route from the first run. `reference` is the kernel image the installer ran, by digest, and it has to be of the
    version `requirements.txt` pins: the container route refuses two."""
    pin = released_pin(kernel_version)
    if not re.fullmatch(rf"[^@\s]+:v{re.escape(pin)}(@sha256:[0-9a-f]{{64}})?", reference):
        raise ValueError(f"simplon init: --image-pin {reference!r} is no image of simplon {pin}, which the product pins; give "
                         f"{context.KERNEL_REPOSITORY}:v{pin}, or that with its digest")
    return ("# The kernel image the launchers run on a machine without Python. Bump it, tag and digest, together with the\n"
            "# simplon pin in requirements.txt: the container route refuses two versions.\n"
            f"{reference}\n")


#: How the one-line installer names simplon's own wheel to `init`, as pip's `simplon==<version> --hash=sha256:<sum>` (si#1459).
WHEEL_ENV = "SIMPLON_WHEEL"


class NoFirstLock(Exception):
    """The new product gets no requirements.lock, for the reason this gives."""


def simplon_wheel(kernel_version: str) -> str:
    """`simplon==<version> --hash=sha256:<sum>` for the version a new product pins: what the installer said, or else what
    PyPI says. PyPI is asked once and briefly, since a product without a lock works, too."""
    pin = released_pin(kernel_version)
    if pin != kernel_version:
        raise NoFirstLock(f"this simplon is {kernel_version} and no release, and it does not know what {pin}, which the product pins, needs")
    named = os.environ.get(WHEEL_ENV, "")
    if named:
        if not re.fullmatch(rf"simplon=={re.escape(pin)} --hash=sha256:[0-9a-f]{{64}}", named):
            raise ValueError(f"simplon init: {WHEEL_ENV} is {named!r}, and it has to be `simplon=={pin} --hash=sha256:<64 digits>`, "
                             f"the version the product pins. Without it, PyPI is asked")
        return named
    try:
        listed = pypi.files("simplon", pin, timeout=10.0, once=True)
    except pypi.PyPIError as failed:
        raise NoFirstLock(f"the checksum of simplon {pin} is not known. {failed}") from failed
    sums = [each.sha256 for each in listed if each.packagetype == "bdist_wheel"]
    if len(sums) != 1:
        raise NoFirstLock(f"PyPI lists {'no wheel' if not sums else 'several wheels'} of simplon {pin}")
    return f"simplon=={pin} --hash=sha256:{sums[0]}"


def model_of(name: str, target: Path) -> Path | None:
    """The firn model that is the manifest of the product `name` at `target`, or None (si#1346). A product with a
    model AND a YAML is refused, as every start refuses it."""
    product = context.ProductContext(name=name, root=target, manifest_path=target / f"{name}.yaml")
    try:
        return context.model_path(name, target) if product.from_model() else None
    except context.ManifestUnreadable as both:
        raise ValueError(f"simplon init: nothing was written. {both}") from None


def _beside_a_model(files: dict[str, str], product: str, target: Path, orch_dir: str) -> None:
    """Make the rendered skeleton one for a product with a firn model (si#1346): no YAML, since the kernel refuses
    a product with both, and launchers that carry what the MODEL names rather than what the starter does."""
    del files[f"{product}.yaml"]
    readme = f"{layout.DEFAULT_TESTS}/README.md"
    files[readme] = files[readme].replace(_LAYOUT_IN_YAML.replace("@@PRODUCT@@", product), _LAYOUT_IN_MODEL)
    for rel, encoded in launcher_bytes(product, target, orch_dir).items():
        files[rel] = encoded.decode("utf-8").replace("\r\n", "\n")


@contextlib.contextmanager
def whole_or_nothing(target: Path, files: Iterable[str]) -> Iterator[None]:
    """What the body writes of `files` under `target` is there whole, or not at all (si#1458): a disk that fills up, or a
    Ctrl-C, would leave a part of a product, which the next run takes for one that exists. Files that were there stay,
    and an ignore file that was there gets its old length back, since the body only appends to it."""
    new = [target / rel for rel in files if not (target / rel).exists()]
    places = {place for path in new for place in [path.parent, *path.parent.parents] if not place.exists()}
    ignore = target / GITIGNORE
    length = ignore.stat().st_size if ignore.is_file() else None
    try:
        yield
    except (OSError, KeyboardInterrupt) as stopped:
        try:
            for path in new:
                path.unlink(missing_ok=True)
            for place in sorted((place for place in places if place.is_dir()), reverse=True):
                place.rmdir()
            if length is not None and ignore.stat().st_size > length:
                os.truncate(ignore, length)
        except OSError as left:
            stopped.add_note(f"and this could not be removed again: {left}")
        raise


def write(name: str, target: Path, *, force: bool = False, orch_dir: str = DEFAULT_ORCH_DIR,
          templated: bool = True, kernel_image: str = "", wheel: str = "") -> list[Path]:
    """Render the skeleton and write it under ``target``, returning the written paths (sorted). Creates parent
    dirs; sets the shim executable (0o755). Refuses to overwrite an existing file unless ``force`` - a fresh
    scaffold must never silently clobber a hand-edited manifest or shim - raising FileExistsError listing the
    conflicts. Even with ``force`` it refuses every existing file whose content differs from the scaffold,
    and writes nothing (si#506): ``force`` writes what is missing next to files the scaffold wrote as they are.

    Line endings come from `newline_for`, so what is written is decided by the host the file will RUN on and
    not by the one it was scaffolded on (si#57).

    A product with a firn model gets no YAML, forced or not (`_beside_a_model`). `wheel` is `simplon_wheel`'s; without it there is no
    requirements.lock."""
    product = validate_product_name(name)
    modelled = model_of(product, target) is not None
    # render() validates `orch_dir`, and it does so before any directory is created: a refused path must
    # leave no half-scaffold behind.
    files = render(product, orch_dir=orch_dir, templated=templated, env_pass=starter_env_pass(product))
    if modelled:
        _beside_a_model(files, product, target, orch_dir)
    if kernel_image:
        files[context.LAUNCHERS_IMAGE_PIN] = image_pin(kernel_image, simplon.__version__)
    # Taken OUT of the clobber rule and out of the write loop both, because it is the one rendered path
    # the product may already own - see `apply_ignore_block`. Leaving it in would mean a scaffold into
    # any existing repository refuses everything over a file the scaffold is not entitled to anyway.
    ignore_block = files.pop(GITIGNORE)
    shim = shim_relpath(product)

    lock = f"{validate_orch_dir(orch_dir)}/{pythonlock.LOCK}"
    if wheel and not (force and (target / lock).exists()):  # one that is there is the product's, and may hold more by now
        files[lock] = ""    # its head has a digest of requirements.txt, so it is made when that is there

    existing = sorted(rel for rel in files if (target / rel).exists())
    if existing and not force:
        raise FileExistsError(
            f"simplon init: refusing to overwrite, nothing was written. These files are already under {target}: "
            f"{', '.join(existing)}. Move them aside, or let --force write only the missing ones next to them")
    # si#506: `--force` once re-rendered all of them, a grown product's manifest and cli.py included, and
    # reported success. A file that differs from what the scaffold would write is the product's now.
    differ = [rel for rel in existing
              if not (target / rel).is_file()
              or (target / rel).read_bytes() != files[rel].replace("\n", newline_for(rel)).encode("utf-8")]
    if differ:
        raise FileExistsError(
            f"simplon init --force: refusing, nothing was written. These files under {target} differ from the "
            f"scaffold this kernel writes, so they are the product's and --force would replace them: "
            f"{', '.join(differ)}. For a new kernel release, `simplon init --dir . --launchers-only` re-renders "
            f"only the two launchers; to re-scaffold one of these files, move it aside first")

    written: list[Path] = []
    with whole_or_nothing(target, [*files, GITIGNORE]):
        for rel, content in files.items():
            path = target / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            if rel == lock:
                content = pythonlock.first(product, path.parent, wheel)
            if rel not in existing:  # what is there already holds these very bytes
                path.write_text(content, encoding="utf-8", newline=newline_for(rel))
            path.chmod(0o755 if rel == shim else 0o644)
            written.append(path)
        # After the loop: the target directory exists by now even on a scaffold into a fresh `./<product>/`.
        # No chmod either - on a file that was already there it would change a mode nobody asked about.
        if apply_ignore_block(target / GITIGNORE, ignore_block):
            written.append(target / GITIGNORE)
    return sorted(written)


def next_steps(name: str, target: Path, *, orch_dir: str = DEFAULT_ORCH_DIR) -> str:
    """The post-scaffold guidance printed after a successful write: nothing to vendor, just run the CLI -
    the launcher provisions its own venv and installs the pinned kernel from PyPI on first run."""
    product = validate_product_name(name)
    block = validate_orch_dir(orch_dir)
    model = model_of(product, target)
    manifest = f"{product}.yaml" if model is None else model.relative_to(target).as_posix()
    command = f".\\{product}.cmd" if os.name == "nt" else f"./{product}.sh"
    fill_in = (f"fill in {manifest} with your real commands, under `ci:` / `cd:` / `support:`" if model is None else
               f"your manifest is the firn model {manifest}, so no {product}.yaml was written")
    return "\n".join([
        f"Scaffolded '{product}' under {target}",
        "",
        "Next steps:",
        f"  1. cd {target}",
        "  2. git init  (if this is a fresh repo)",
        f"  3. {fill_in}",
        f"  4. grow it: add commands in {manifest}, and a body of your own as a function in a module under",
        f"       {block}/",
        "",
        f"Type next:  {command} help",
    ])


_MANIFEST_USAGE = "usage: simplon manifest migrate [MANIFEST]"


def _manifest_migrate(args: list[str]) -> int:
    """`simplon manifest migrate [MANIFEST]` - the route that works AFTER the cut (si#344).

    Both launcher routes exec `python -m <product>`, which assembles the CLI from the manifest; once the
    kernel refuses `groups:`, that CLI is never built and `support manifest migrate` cannot be reached.
    This entry point loads no manifest at all.
    """
    from simplon.tasks import migrate as migrate_mod
    if args[:1] in (["--help"], ["-h"]):
        # The description is the catalogue's, so this route and `support manifest migrate --help` cannot
        # say two different things about one migration (si#403: this one named only the `groups:` cut).
        from simplon.manifest import catalogue
        print(f"{_MANIFEST_USAGE}\n\n{catalogue.load().resolve('support:migrate')['help']}")
        return 0
    if args[:1] and args[0].startswith("-"):
        # An option this route does not have is a usage error, not a manifest whose file is missing.
        print(f"simplon manifest migrate: unknown option {args[0]}\n{_MANIFEST_USAGE}", file=sys.stderr)
        return 2
    if len(args) > 1:
        print(_MANIFEST_USAGE, file=sys.stderr)
        return 2
    if args:
        return migrate_mod.migrate(args[0])
    candidates = [p for p in sorted(Path.cwd().glob("*.yaml"))
                  if re.search(r"(?m)^product:", p.read_text(encoding="utf-8", errors="replace"))]
    if not candidates and modelfiles.model_files(Path.cwd()):
        from simplon.tasks import migratefirn
        return migratefirn.migrate(Path.cwd())
    if len(candidates) != 1:
        print(f"simplon manifest migrate: name the manifest - found "
              f"{', '.join(p.name for p in candidates) or 'no *.yaml with a top-level product:'} here",
              file=sys.stderr)
        return 2
    return migrate_mod.migrate(str(candidates[0]))


_LIBRARY = re.compile(r"[a-z0-9][a-z0-9.-]*(:[0-9]+)?(/[a-z0-9][a-z0-9._-]*)+")


def _init_estate(product: str | None, target: Path, library: str) -> int:
    """`simplon init <product> --estate <library>` (si#1149): the launcher and, once, the `estate.yaml` of an estate."""
    path = target / "estate.yaml"
    try:
        launcher = render_estate(product or "")
        if not path.exists() and not library:
            raise ValueError(f"simplon init: {path} is not there. Name the product's library, "
                             f"`--estate <registry>/<repository>`")
        if library and path.exists():
            raise ValueError(f"simplon init: {path} is there and names a library. Leave `{library}` out to write the "
                             f"launcher only, or change the `library:` line")
        if library and not _LIBRARY.fullmatch(library):
            raise ValueError(f"simplon init: {library} is not `<registry>/<repository>`, in small letters and without a "
                             f"version; `./{product}.sh use <version>` takes one")
    except ValueError as refused:
        print(str(refused), file=sys.stderr)
        return 2
    target.mkdir(parents=True, exist_ok=True)
    shim = target / f"{product}.sh"
    shim.write_text(launcher, encoding="utf-8", newline="\n")
    shim.chmod(0o755)
    print(f"simplon init: {shim} written")
    if library:
        path.write_text(f"library: {library}\n# Below this line, the `estates:` that `./{product}.sh estate example` prints.\n", encoding="utf-8", newline="\n")
        print(f"simplon init: {path} written. Next: ./{product}.sh use <version>, then ./{product}.sh estate example")
    return 0


def main(argv: list[str] | None = None) -> int:
    """`simplon init [<product>] [--dir DIR] [--orch-dir DIR] [--force]`: scaffold a product skeleton and
    print the next steps. Returns 0 on success, 2 on a bad product name, a directory with no repository
    to read a name from, a clobber conflict, or a kernel whose version yields no pin a product could
    install (fail loud, no traceback).

    THE PRODUCT ARGUMENT IS OPTIONAL (si#129), and omitting it decides TWO things, which is why neither
    of them is silent:

        name given, --dir given      the argument, and --dir. Unchanged.
        name given, no --dir         the argument, and `./<name>/`. Unchanged.
        name defaulted, --dir given  the repository's name, and --dir.
        name defaulted, no --dir     the repository's name, and the REPOSITORY ROOT.

    The last row is the only new placement, and it is not a second default falling out of the first by
    accident. Reading the name from the repository IS the statement that the repository is the product,
    so `./<repo>/` inside that same repository contradicts the fact just used to name it. The run
    prints the name it read, where it read it and where the skeleton is going.

    The name is read from the repository the command RUNS in, never from `--dir`. One rule rather than
    two: with `--dir .`, which is the case this default is for, the two are the same directory anyway.
    """
    # `simplon init <name>` reads like a command; the bare product name as the first argument read like a
    # typo. The old call pattern stays valid, so `python -m simplon.cli.bootstrap <name>` keeps working.
    if argv is None:
        argv = sys.argv[1:]
    if argv == ["--version"]:
        print(f"simplon {simplon.__version__}")
        return 0
    if argv[:1] == ["manifest"]:
        # A NAMESPACE, whatever follows it. Falling through to `init` on anything but `migrate` read
        # `manifest` as a product name and scaffolded one - a typo answered by writing a skeleton.
        if argv[1:2] == ["migrate"]:
            return _manifest_migrate(argv[2:])
        print(_MANIFEST_USAGE, file=sys.stderr)
        return 2
    if argv and argv[0] == "init":
        argv = argv[1:]
    elif not argv:
        # A bare `simplon` must name the one thing it can do, and since si#129 that is no longer something
        # argparse could say for us: `product` is optional now, so `simplon` with no argv at all would
        # otherwise scaffold whatever repository the shell happened to be sitting in. `simplon init` with
        # nothing after it is a legal command; `simplon` alone is not, and the two must not collapse.
        print("simplon: nothing to do. The one command is `simplon init [<product>] [--dir DIR] "
              "[--orch-dir DIR] [--force]`, and the product name is optional inside a git repository; "
              "use `simplon init --help` for the options. The other is `simplon manifest migrate "
              "[MANIFEST]`, which rewrites a manifest into the current form; `simplon manifest migrate --help` "
              "says what it rewrites.", file=sys.stderr)
        return 2

    parser = argparse.ArgumentParser(
        # The console script is the documented entry point, so its usage line is the one to print.
        # `python -m simplon.cli.bootstrap <product>` still works, it is just no longer what we advertise.
        prog="simplon init",
        description="Scaffold a fresh product onto the delivery orchestrator (netctl#651 strand 4).")
    parser.add_argument("product", nargs="?", default=None,
                        help=("the product slug (lowercase; letters, digits, hyphens), e.g. 'fooctl'. "
                              "OPTIONAL: with no argument it is read from the git repository you are "
                              "standing in - the 'origin' remote's repository name, or the working "
                              "tree's root directory name when there is no remote - and the skeleton "
                              "then lands at the repository root rather than in a subdirectory"))
    parser.add_argument("--dir", dest="directory", default=None,
                        help=("target directory (default: ./<product>, or the repository root when the "
                              "product name was read from the repository); use '.' to scaffold in place"))
    parser.add_argument("--orch-dir", dest="orch_dir", default=None,
                        help=("where the orchestrator block goes, relative to the target: it holds .venv, "
                              "requirements.txt and the python project (a fresh init without it uses "
                              f"{TEMPLATE_ORCH_DIR}, the directory template). A product that owns its repository root passes "
                              "'orchestrator'. Pass it again on a later --force re-run; --launchers-only "
                              "reads it from the existing launcher, and with --orch-dir follows a block that "
                              "`git mv` moved there."))
    parser.add_argument("--force", action="store_true",
                        help=("write the missing files next to existing ones instead of refusing; an existing "
                              "file that differs from the scaffold is still refused and named (si#506) - "
                              "for a new kernel release, use --launchers-only"))
    parser.add_argument("--launchers-only", dest="launchers_only", action="store_true",
                        help=("re-render ONLY <product>.sh and <product>.cmd, for a new kernel release, and "
                              "touch nothing else (si#407). Overwrites them without --force, so a hand edit "
                              "to a launcher is lost. The block dir is read from the existing <product>.sh"))
    parser.add_argument("--image-pin", dest="image_pin", default="", metavar="IMAGE",
                        help=(f"also write {context.LAUNCHERS_IMAGE_PIN}, with IMAGE, the published kernel image of this version: "
                              "the launchers then run in docker where there is no Python"))
    parser.add_argument("--estate", nargs="?", const="", default=None, metavar="LIBRARY",
                        help=("write what an operator's repository holds instead of a product: <product>.sh, which "
                              "runs the product's published library, and estate.yaml with LIBRARY "
                              "(<registry>/<repository>) in it. An estate.yaml that is there stays as it is, and then "
                              "LIBRARY is left out"))
    parser.add_argument("--start", default=None, metavar="IMAGE",
                        help=("make a whole new product out of an image that starts products (si#1461), finished by its own commands and "
                              "staged: cleon-firn, or an image of your own. Take an image of somebody you trust: its commands run on this machine"))
    parser.add_argument("--answer", action="append", default=[], metavar="NAME=VALUE",
                        help="with --start: the answer to one of its questions; repeat it")
    parser.add_argument("--answers", default=None, metavar="FILE", help="with --start: answers from a file, one NAME=VALUE a line")
    parser.add_argument("--ask", action="store_true",
                        help=("be sure to be asked: refused where there is no terminal. At a terminal the questions come without it; the "
                              "one-line installer asks only with it"))
    parser.add_argument("--questions", action="store_true", help="with --start: print its questions and their values, and end")
    parser.add_argument("--replace", action="append", default=[], metavar="NAME=VALUE",
                        help="with --start: another version than the one its maintainers tried, for a trial")
    parser.add_argument("--package", action="append", default=[], metavar="ARTIFACT=FILE",
                        help="with --start: a file of this machine for a package the product would fetch; its sha256 has to fit")
    args = parser.parse_args(argv)
    if args.image_pin and (args.launchers_only or args.estate is not None):
        parser.error("--image-pin goes with writing a product, not with --launchers-only or --estate")
    from simplon.cli import start, startdialog       # `start` takes the scaffold from here
    empty = [option for option, given in (("--force", args.force), ("--orch-dir", args.orch_dir is not None),
                                          ("--launchers-only", args.launchers_only), ("--estate", args.estate is not None),
                                          ("--image-pin", args.image_pin)) if given]
    if args.ask and empty:
        parser.error(f"not with --ask, since there is nothing to ask: {', '.join(empty)}")
    if args.ask and not startdialog.at_a_terminal():
        print("simplon init: --ask needs a terminal to ask at, and there is none here. Nothing was written. Without one, the answers are "
              "options: --start <image> --questions lists them", file=sys.stderr)
        return 2
    if args.start is None:
        if beside := [option for option, given in (("--answer", args.answer), ("--answers", args.answers is not None),
                                                   ("--questions", args.questions), ("--replace", args.replace),
                                                   ("--package", args.package)) if given]:
            parser.error(f"only with --start: {', '.join(beside)}")
    else:
        if empty:
            parser.error(f"not with --start, which makes a whole new product: {', '.join(empty)}")
        if args.questions:
            return start.questions(args.start)
    if args.estate is not None:
        return _init_estate(args.product, Path(args.directory or "."), args.estate)

    # Both defaults are resolved before anything is written, and both can refuse: a directory that is not
    # a repository has no name to give, and a repository whose name is not a legal product name is a
    # refusal rather than a repair. See this function's docstring for the four cases.
    found: RepositoryDefault | None = None
    try:
        if args.product is None:
            found = repository_default(Path.cwd())
            product, implied_target = found.name, found.root
        else:
            product = validate_product_name(args.product)
            implied_target = Path.cwd() / product
        orch_dir = validate_orch_dir(args.orch_dir if args.orch_dir is not None else TEMPLATE_ORCH_DIR)
    except ValueError as exc:
        print(f"simplon init: {exc}", file=sys.stderr)
        return 2

    target = Path(args.directory).resolve() if args.directory else implied_target
    if found is not None:
        # Nothing that was DECIDED for the user stays unsaid. The name first, with the source, because a
        # repository can be named for where it sits rather than for what it is; then the target, because
        # the omitted argument moved that too.
        print(f"simplon init: no product name given, so it is {product!r}, read from {found.source}",
              file=sys.stderr)
        if args.directory is None:
            print(f"simplon init: the repository is the product, so the skeleton lands at {target} "
                  f"rather than in a subdirectory (pass --dir to change that)", file=sys.stderr)
        else:
            print(f"simplon init: writing it to {target}, as --dir asks", file=sys.stderr)
    # An option for the empty product is the answer to the question what it shall be.
    if args.start is None and not empty:
        try:
            args.start = start.chosen(product, target)
        except KeyboardInterrupt as stop:
            return start.stopped(stop)
        except start.StartRefused as why:
            return start.refused(why)
    if args.start is not None:
        return start.command(product, target, start.Options(args.start, args.directory, tuple(args.answer), args.answers,
                                                            tuple(args.replace), tuple(args.package)))
    if args.launchers_only:
        try:
            orch_dir_read = launcher_orch_dir(product, target, args.orch_dir)
            outcome = write_launchers(product, target, orch_dir_read)
            left = launcher_left_out(product, target)
        except ValueError as exc:
            print(str(exc), file=sys.stderr)
            return 2
        for rel, what in outcome.items():
            print(f"simplon init: {rel} {what}")
        print(f"simplon init: both run {entry_module(target, orch_dir_read)}")
        # si#824: a derived name off the list is said here, not discovered as "not set" on a later run.
        for name in left:
            print(f"simplon init: {launcherenv.cannot_carry(name)}", file=sys.stderr)
        return 0
    # Read BEFORE the write, because afterwards the three outcomes are indistinguishable from the tree:
    # a `.gitignore` holding the block looks the same whether this run created it, appended it, or found
    # it there. A scaffolder that touches a file the product maintains has to say which of those it did.
    had_ignore = (target / GITIGNORE).exists()
    try:
        try:
            wheel, without_lock = simplon_wheel(simplon.__version__), ""
        except NoFirstLock as reason:
            wheel, without_lock = "", str(reason).rstrip(".")
        written = write(product, target, force=args.force, orch_dir=orch_dir, kernel_image=args.image_pin, wheel=wheel)
    except (FileExistsError, ValueError) as exc:
        # ValueError as well as FileExistsError, and it is not a formality: `write` -> `render` ->
        # `released_pin` raises one when this kernel's version cannot be reduced to something a
        # scaffolded product could install. That is a real condition a user meets - a checkout that is
        # neither built nor installed, or a shallow clone - and it must arrive the way this function
        # promises above, as a message and exit code 2. A traceback out of `simplon init`, the first
        # command any new user types, is the wrong end of the tool to be shown.
        #
        # Nothing half-written survives either: `write` calls `render` before its first mkdir, so the
        # target directory does not exist when this is reached.
        print(str(exc), file=sys.stderr)
        return 2
    except OSError as exc:
        # A tree nobody may write to, or on the container route a --dir outside the mounted repository (si#1458).
        unremoved = "".join(f", {note}" for note in getattr(exc, "__notes__", [])) or ". Nothing of it stays"
        print(f"simplon init: cannot write the skeleton under {target}: {exc}{unremoved}", file=sys.stderr)
        return 2

    if not had_ignore:
        # Silence, and only for this one outcome: there was no file to preserve, so nothing was decided
        # on the user's behalf. The other two touched - or deliberately did not touch - bytes somebody
        # else wrote, and that is what has to be said out loud.
        pass
    elif (target / GITIGNORE) in written:
        print(f"simplon init: appended simplon's ignore block to the {GITIGNORE} that was already there; "
              f"nothing in it was rewritten", file=sys.stderr)
    else:
        print(f"simplon init: the {GITIGNORE} already carries simplon's block, so it was left untouched",
              file=sys.stderr)
    if without_lock and not (target / orch_dir / pythonlock.LOCK).exists():
        print(f"simplon init: no {orch_dir}/{pythonlock.LOCK} was written, so the launcher installs by version and not by checksum: "
              f"{without_lock}. `./{product}.sh support launchers` writes it", file=sys.stderr)
    print(next_steps(product, target, orch_dir=orch_dir))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
