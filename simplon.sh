#!/usr/bin/env bash
#
# simplon.sh - the simplon entry point.
#
# It declares simplon's parameters, provisions the kernel, and execs the
# CLI. The kernel arrives as an ordinary dependency (simplon on PyPI), so there
# is nothing to vendor and no submodule to init: a fresh clone plus this script
# is the whole setup.
#
# TWO ROUTES TO ONE CLI (si#199/si#201). The kernel is either Python in a venv
# on this host, or a container. The user chooses with DELIVERY_ROUTE; the
# default is `auto`, which takes the venv when there is a python3 and the
# container when there is not - so a machine with bash and docker runs this
# product, and a machine with a python keeps exactly the behaviour it had.
# Both routes reach the same `python -m simplon` with the same parameters,
# and the acceptance criterion is that their verdicts are indistinguishable.
#
# Provisioning is written to survive a BARE host, because that is what a fresh
# CI runner is: it requires python3, makes sure that python3 can actually
# create a venv (Debian and Ubuntu ship one that cannot), and rebuilds a venv
# that a previous run left half-finished.
#
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT"

LAUNCH_PRODUCT=simplon
LAUNCH_ROOT="$ROOT"
LAUNCH_ORCH_DIR="$ROOT/src/python/orchestrator"
# What both routes run: the product's own package, or `simplon.cli.product`, the kernel's entry point for a
# product that has none (si#671). Written by the render, never decided here, so a package that is missing
# or does not import is a failure and not a product without one.
LAUNCH_MODULE=orchestrator
# The PUBLISHED KERNEL IMAGE this checkout runs on the container route, as a plain line a shell can read
# (si#200). It is a parameter like the four above: move the file and point this at it. A checkout with no
# such file, or one whose file carries no reference, has no container route - which is a statement rather
# than a gap, and the refusals below say so.
LAUNCH_IMAGE_PIN="$ROOT/deploy/image/image.pin"
# Both reach the kernel's environment, because a refusal it raises can name them (si#344): a manifest in the
# form the kernel no longer loads is told the migration's two commands, and those are written in terms of
# where THIS checkout keeps its orchestrator and which image it pins. The kernel only reads them.
export LAUNCH_ORCH_DIR LAUNCH_IMAGE_PIN
# THE NAMES THIS PRODUCT'S COMMANDS PASS THROUGH, the union of their `env: pass:` lists (si#467, si#492),
# written here by `simplon init` because this file reads no YAML. The container route forwards each one into the kernel's
# container BY NAME (`-e NAME`, never a value) and only when this shell exports it, so a name unset here
# stays unset there. The kernel compares this list with the manifest on that route and refuses when they
# differ: after editing the list, re-render with `simplon init --dir . --launchers-only`.
LAUNCH_ENV_PASS="GH_APP_TOKEN RELEASE_TAG_TOKEN"
# THE VARIABLE NAMING THE OPERATOR'S ESTATE DIRECTORY, `cd: estates: env_var:` (si#883), written here for the
# same reason; empty when the manifest names none. The container route mounts the directory it names.
LAUNCH_ESTATES_VAR=""

VENV="$LAUNCH_ORCH_DIR/.venv"
REQ="$LAUNCH_ORCH_DIR/requirements.txt"
# The same packages with version and sha256 (si#1403), which the kernel writes and the install goes by when it is there.
LOCK="$LAUNCH_ORCH_DIR/requirements.lock"
# The one command that may run while that file does not fit: it writes it.
WRITES_LOCK=""
[ "$*" != "support launchers" ] || WRITES_LOCK=1
PY="$VENV/bin/python"
PIP="$VENV/bin/pip"
# A DECLARED NAME REACHES THE KERNEL'S PROCESS ONLY (si#757), on the venv route as in the container: pip is
# started without them. Through `env -u`, because bash cannot unset a name like `my-haus_PASSWORD` (si#824).
PIP_ENV=(env)
for _name in $LAUNCH_ENV_PASS; do PIP_ENV+=(-u "$_name"); done

# Whether an install into $1 is due: none is recorded there, or a file it went by is newer. Two stamps (si#1403): .deps-hashed for
# one by the lock, and .deps-stamp for one by version, which is also all an older launcher knows. So with a lock
# .deps-stamp says that something came in without a checksum.
_install_due() {
    if [ -f "$LOCK" ]; then
        [ ! -f "$1/.deps-hashed" ] || [ -f "$1/.deps-stamp" ] || [ "$REQ" -nt "$1/.deps-hashed" ] || [ "$LOCK" -nt "$1/.deps-hashed" ]
    else
        [ ! -f "$1/.deps-stamp" ] || [ "$REQ" -nt "$1/.deps-stamp" ]
    fi
}

# WITH A LOCK AN INSTALL STARTS FROM NOTHING (si#1403), so that what stands in $1 is what the lock names. The rest of the
# arguments is the command that asks first: 10 means that this very lock was installed there (.deps-hashed holds a copy of it),
# only the files are newer, so $1 stays; 0 means make room; all else said why nothing is touched.
_make_room() {
    local place="$1" rc=0
    shift
    "$@" || rc=$?
    [ "$rc" -ne 10 ] || return 0
    [ "$rc" -eq 0 ] || exit "$rc"
    [ "$place" != "$VENV" ] || _needs_python
    rm -f "$place/.deps-hashed"
    rm -rf "$place"
}

# WHERE THE ORCHESTRATOR IS EXPECTED, checked before anything is provisioned. LAUNCH_ORCH_DIR is a
# PARAMETER (#4), so pointing it at nothing is an ordinary mistake and not a hypothetical: a
# half-finished move, a partial checkout, a value edited by hand. Measured with this check removed
# (#24): with the directory gone, `python3 -m venv` CREATES it and pip then complains about a missing
# requirements file -- the launcher manufactures the very directory it was supposed to find; with the
# sources gone, python answers "No module named orchestrator" and names no path at all. Both are
# failures that decline to say what they already know, and this file knows exactly where it looked.
# So it says so, names every path it needed, and touches nothing on the way out.
for _needed in "$LAUNCH_ORCH_DIR" "$REQ" "$LAUNCH_ORCH_DIR/$LAUNCH_MODULE"; do
    [ -e "$_needed" ] || {
        printf '%s: no orchestrator here.\n' "$LAUNCH_PRODUCT" >&2
        printf '%s:   LAUNCH_ORCH_DIR = %s\n' "$LAUNCH_PRODUCT" "$LAUNCH_ORCH_DIR" >&2
        printf '%s:   missing         = %s\n' "$LAUNCH_PRODUCT" "$_needed" >&2
        printf '%s: the block holds requirements.txt and orchestrator. If it moved, point\n' "$LAUNCH_PRODUCT" >&2
        printf '%s: LAUNCH_ORCH_DIR (above, in this file) at it, or write it again with\n' "$LAUNCH_PRODUCT" >&2
        printf '%s:   simplon init %s --dir . --orch-dir <dir> --force\n' "$LAUNCH_PRODUCT" "$LAUNCH_PRODUCT" >&2
        printf '%s: If the package was deleted on purpose, render the launchers again; they then run %s\n' \
            "$LAUNCH_PRODUCT" 'simplon.cli.product:' >&2
        printf '%s:   simplon init %s --dir . --launchers-only\n' "$LAUNCH_PRODUCT" "$LAUNCH_PRODUCT" >&2
        exit 1
    }
done


# --- WHICH ROUTE ------------------------------------------------------------------------------------
#
# `venv` is what this launcher has always done. `container` runs the pinned kernel image with this
# checkout bind-mounted at /src. `auto`, the default, prefers the venv: a host that has a python3 keeps
# byte-for-byte the behaviour it had before si#201, and only a host without one reaches for the image.
DELIVERY_ROUTE="${DELIVERY_ROUTE:-auto}"
case "$DELIVERY_ROUTE" in
    venv|container|auto|inside) ;;
    *)
        printf '%s: DELIVERY_ROUTE is "%s"; it is one of venv, container, auto, inside\n' \
            "$LAUNCH_PRODUCT" "$DELIVERY_ROUTE" >&2
        exit 1 ;;
esac

# A RETIRED VARIABLE IS REFUSED HERE, BEFORE ANY ROUTE (si#1224). The container route forwards neither name
# (they are not `DELIVERY_*`), so the kernel's own refusal would never hear them and the run would go on as
# if nothing was said; refusing here makes every route answer alike. Rendered from `estates.RETIRED`.
if [ -n "${SIMPLON_ESTATE:-}" ]; then
    printf '%s: %s\n' "$LAUNCH_PRODUCT" 'SIMPLON_ESTATE is retired (si#1224): the estate a run names is DELIVERY_ESTATE now, which every launcher forwards with the rest of DELIVERY_*. Set DELIVERY_ESTATE, or give --estate after the group, and unset SIMPLON_ESTATE' >&2
    exit 1
fi
if [ -n "${SIMPLON_ESTATE_FILE:-}" ]; then
    printf '%s: %s\n' "$LAUNCH_PRODUCT" 'SIMPLON_ESTATE_FILE is retired (si#1224): the file an estate resolves to is DELIVERY_ESTATE_FILE now, and the kernel sets it itself for the estate of the run. Unset SIMPLON_ESTATE_FILE' >&2
    exit 1
fi

# ALREADY INSIDE THE KERNEL CONTAINER, and this is the value a user never types: the container route
# below sets it on the way in. It exists because an AGGREGATE command re-invokes this launcher once per
# step - that is how `simplon test all` streams its children - and without it the nested call would
# decide the route again from scratch.
#
# MEASURED, and it is the failure that made this branch: with the route not carried, the nested call took
# the VENV route (there is a python3 in the image) and found the host's venv through the bind mount. Its
# `bin/python` is a symlink to the HOST's interpreter, which does not exist in the container, so all three
# steps of `test all` died identically with `.venv/bin/python: No such file or directory`, rc 127, in
# under a tenth of a second. Three red steps that never ran anything.
#
# Nothing to provision here: the environment the container route wrote - PYTHONPATH, PYTHONUSERBASE and
# the four launch parameters - is already this process' own.
if [ "$DELIVERY_ROUTE" = inside ]; then
    exec python -u -m "$LAUNCH_MODULE" "$@"
fi

# THE PIN, READ BY A SHELL. This is the whole reason si#200 put the reference in a plain file instead of
# in an `artifacts:` entry (an `images:` key, then): bash has to know which kernel to run BEFORE any
# Python exists to parse the manifest with. Comments and blank lines out, first line left is the reference; `grep` exits 1 on no
# match, which under `set -e` would end the run, hence the `|| true`.
KERNEL_IMAGE=""
if [ -f "$LAUNCH_IMAGE_PIN" ]; then
    KERNEL_IMAGE="$(grep -v '^[[:space:]]*#' "$LAUNCH_IMAGE_PIN" 2>/dev/null \
        | grep -v '^[[:space:]]*$' | head -n1 | tr -d '[:space:]' || true)"
fi

if [ "$DELIVERY_ROUTE" = auto ]; then
    if command -v python3 >/dev/null 2>&1; then
        DELIVERY_ROUTE=venv
    elif [ -n "$KERNEL_IMAGE" ] && command -v docker >/dev/null 2>&1; then
        DELIVERY_ROUTE=container
    else
        printf '%s: neither route is available here.\n' "$LAUNCH_PRODUCT" >&2
        printf '%s:   venv      needs python3, which is not on PATH\n' "$LAUNCH_PRODUCT" >&2
        printf '%s:   container needs docker (%s) and a kernel image pinned in\n' "$LAUNCH_PRODUCT" \
            "$(command -v docker >/dev/null 2>&1 && echo 'present' || echo 'not on PATH')" >&2
        printf '%s:             %s (%s)\n' "$LAUNCH_PRODUCT" "$LAUNCH_IMAGE_PIN" \
            "$([ -n "$KERNEL_IMAGE" ] && echo "pins $KERNEL_IMAGE" || echo 'names no image')" >&2
        exit 1
    fi
fi

if [ "$DELIVERY_ROUTE" = container ]; then
    # DERIVED FROM THE ONE PARAMETER, not substituted a second time. LAUNCH_ORCH_DIR is where the block
    # is, and everything the container needs to know about it - the requirements file, PYTHONPATH, the
    # block dir in the container's own coordinates - comes out of that variable, exactly as the venv
    # route below derives VENV, REQ and PYTHONPATH from it. A launcher that carried the block path twice
    # would be half-parametrised: `--orch-dir` would move one route and not the other.
    ORCH_IN_SRC="/src/${LAUNCH_ORCH_DIR#"$ROOT/"}"
    # The pin file the same way, so the kernel inside can read the reference it runs on (si#344).
    PIN_IN_SRC="/src/${LAUNCH_IMAGE_PIN#"$ROOT/"}"

    # THE CONTAINER ROUTE. The kernel runs in the image si#200 builds, this checkout is bind-mounted at
    # /src, and the host's docker socket comes with it so the kernel can still start the toolchain
    # containers every command is made of.
    [ -n "$KERNEL_IMAGE" ] || {
        printf '%s: the container route needs a published kernel image, and\n' "$LAUNCH_PRODUCT" >&2
        printf '%s:   %s\n' "$LAUNCH_PRODUCT" "$LAUNCH_IMAGE_PIN" >&2
        printf '%s: %s. Until one is published and pinned there, this checkout has\n' "$LAUNCH_PRODUCT" \
            "$([ -f "$LAUNCH_IMAGE_PIN" ] && echo 'carries no reference' || echo 'does not exist')" >&2
        printf '%s: no container route; DELIVERY_ROUTE=venv is the one that works.\n' "$LAUNCH_PRODUCT" >&2
        exit 1
    }
    command -v docker >/dev/null 2>&1 || {
        printf '%s: the container route needs the docker CLI, which is not on PATH.\n' "$LAUNCH_PRODUCT" >&2
        exit 1
    }
    # A LINKED GIT WORKTREE CANNOT TAKE THIS ROUTE, and it is said here rather than discovered three
    # commands later. Measured: such a checkout's `.git` is a FILE naming a gitdir under the MAIN
    # checkout, which is outside the mount, so `git log` inside the container answers `fatal: not a git
    # repository: /root/git/<product>/.git/worktrees/<name>` - and with it go the release-notes guard,
    # `release tag`, the image's provenance and any editable install of the tree.
    [ -f "$ROOT/.git" ] && {
        printf '%s: this checkout is a LINKED GIT WORKTREE, so the container route cannot run here.\n' \
            "$LAUNCH_PRODUCT" >&2
        printf '%s:   .git is a file naming %s,\n' "$LAUNCH_PRODUCT" \
            "$(sed -n 's/^gitdir: //p' "$ROOT/.git" | head -n1)" >&2
        printf '%s:   which lives outside the tree that gets mounted, so git inside the container sees\n' \
            "$LAUNCH_PRODUCT" >&2
        printf '%s:   no repository at all. Use DELIVERY_ROUTE=venv here, or the main checkout.\n' \
            "$LAUNCH_PRODUCT" >&2
        exit 1
    }

    # WHERE THE PRODUCT'S OWN ORCHESTRATOR DEPENDENCIES GO. The image carries the KERNEL and nothing of
    # any product (si#200/si#121), so `build` and `pytest` and whatever else this product's requirements
    # name are still this checkout's to provide - the same install the venv route does, into the mount
    # instead of into a venv. Under build/, so `clean` takes it and .gitignore already covers it; NOT
    # into $LAUNCH_ORCH_DIR/.venv, because the two routes' interpreters differ and a venv built by one
    # is a broken interpreter symlink to the other.
    CDEPS="$ROOT/build/container/python"

    # docker run arguments that depend on the caller, assembled before the run so each can carry its own
    # reason.
    DOCKER_RUN=(docker run --rm --init -i)
    # A TTY ONLY WHEN THERE IS ONE. `docker run -t` without one fails outright ("the input device is not
    # a TTY"), and CI has none - so the flag is conditional and the headless path is reached the same way
    # it is on the venv route, through the TUI's own `sys.stdout.isatty()` check.
    if [ -t 0 ] && [ -t 1 ]; then DOCKER_RUN+=(-t); fi
    # AS THE CALLER. A bind mount hands the container the host's inodes, so a container running as root
    # leaves root-owned build outputs the caller cannot delete - which is the rule `simplon.adapters.docker.user_args`
    # already carries for every toolchain container, applied to the kernel's own. It also makes that
    # function's `os.getuid()` answer the caller's uid inside the container, so the sibling containers
    # inherit the right owner for free.
    DOCKER_RUN+=(--user "$(id -u):$(id -g)")
    # THE SOCKET, WHEN THERE IS ONE. Every command in this kernel is a `docker run`, so without it the
    # container route can only do the work that needs no container. It is not made mandatory: the pytest
    # suite and the release-notes guard need no daemon, and refusing them would be refusing a run that
    # works. `--group-add` is what lets a non-root caller write a socket that is root:docker 0660; the
    # `stat` runs twice because GNU spells the format `-c` and BSD spells it `-f`.
    #
    # THE DEFAULT SOCKET AND NO OTHER, deliberately. A daemon reached over tcp or ssh would break this
    # route for a reason no flag here can fix: the host paths si#201 translates to are this machine's,
    # and a remote daemon would resolve them against its own filesystem - which is the empty-directory
    # failure again, one hop further away.
    if [ -S /var/run/docker.sock ]; then
        DOCKER_RUN+=(-v /var/run/docker.sock:/var/run/docker.sock)
        SOCK_GID="$(stat -c '%g' /var/run/docker.sock 2>/dev/null || stat -f '%g' /var/run/docker.sock 2>/dev/null || true)"
        [ -n "$SOCK_GID" ] && DOCKER_RUN+=(--group-add "$SOCK_GID")
    fi
    # THE HOST PATH OF THE MOUNT, which is the whole of si#201. The kernel is about to start sibling
    # containers through that socket, and the daemon resolves their `-v` sources against the HOST - so a
    # kernel that passed on its own `/src` would hand the daemon a path that does not exist there.
    # Measured: the daemon CREATES it, empty, and the run is green over nothing. This launcher is the one
    # process that provably knows the answer, because it is the one writing the mount.
    DOCKER_RUN+=(-v "$ROOT:/src" -w /src)
    # BOTH SIDES OF THE MAPPING, because a bind mount is two paths and the kernel must not have to infer
    # either. Inferring the container side from the product root was measured wrong: a product scaffolded
    # into a subdirectory of the mount would be flattened onto the host root and a sibling container
    # handed the wrong tree.
    DOCKER_RUN+=(-e "DELIVERY_HOST_ROOT=$ROOT" -e DELIVERY_MOUNT_ROOT=/src)
    # The route itself, so the nested launcher an aggregate step runs stays in this container instead of
    # deciding again (see the `inside` branch above).
    #
    # NO DELIVERY_DOCKER_BOOTSTRAP, and si#201 measured why not: the image now carries the pinned docker
    # client (deploy/image/Dockerfile says what that cost and what leaving it out cost), so
    # `ensure_docker` finds one on PATH and is the no-op it is on any developer's host. Setting the flag
    # anyway would put the gate into its self-healing mode inside a container that has no systemd and no
    # engine to heal.
    DOCKER_RUN+=(-e DELIVERY_ROUTE=inside)
    # The launch parameters, restated in the container's own coordinates.
    DOCKER_RUN+=(-e "LAUNCH_PRODUCT=$LAUNCH_PRODUCT" -e LAUNCH_ROOT=/src \
                 -e "LAUNCH_ORCH_DIR=$ORCH_IN_SRC" -e "LAUNCH_MODULE=$LAUNCH_MODULE" \
                 -e "LAUNCH_IMAGE_PIN=$PIN_IN_SRC")
    DOCKER_RUN+=(-e "PYTHONPATH=$ORCH_IN_SRC")
    DOCKER_RUN+=(-e PYTHONUSERBASE=/src/build/container/python -e HOME=/tmp)
    # The caller's git identity, read-only, because `release tag` and every commit the kernel makes want
    # a name and a mail and the image has neither. Only this one file: copying a whole home directory
    # into a container is how a credential reaches a place nobody looked.
    [ -f "${HOME:-}/.gitconfig" ] && DOCKER_RUN+=(-v "$HOME/.gitconfig:/tmp/.gitconfig:ro")
    # THE DOWNLOAD CACHE, MOUNTED BY DEFAULT (si#600). `build:fetch` keeps every verified download under
    # `<cache>/<sha256>/<file name>`, and inside this container HOME is /tmp, so without a mount the cache
    # would die with the container - firn measured exactly that, and CI had to wire the variable in by
    # hand. The host side is resolved with the chain `simplon.tasks.fetchfile.cache_dir` uses, so both
    # routes pick one directory for one caller; it is mounted at a FIXED path and the container is told
    # that path, never the host's (DELIVERY_DIST_CACHE is therefore off the by-name loop below). A cache
    # that cannot be mounted is one warning and `off`, never a failed run: only the fetch decides that.
    # A colon is refused because `-v` splits on it, and the path would mount something else.
    DIST_CACHE="${DELIVERY_DIST_CACHE:-}"
    if [ -z "$DIST_CACHE" ]; then
        if [ -n "${RUNNER_TOOL_CACHE:-}" ]; then DIST_CACHE="$RUNNER_TOOL_CACHE/simplon/dist"
        else DIST_CACHE="${XDG_CACHE_HOME:-${HOME:-}/.cache}/simplon/dist"; fi
    fi
    # A relative root is under $ROOT, `./` first so `cd` never reads `-` as OLDPWD or `-P` as an option.
    case "$DIST_CACHE" in /*|off) ;; *) DIST_CACHE="./$DIST_CACHE" ;; esac
    if [ "$DIST_CACHE" = off ]; then
        DOCKER_RUN+=(-e DELIVERY_DIST_CACHE=off)
    elif [[ "$DIST_CACHE" == *:* ]]; then
        printf '%s: the download cache %s contains a colon, which docker -v splits on; it is not mounted and the cache is off for this run.\n' \
            "$LAUNCH_PRODUCT" "$DIST_CACHE" >&2
        DOCKER_RUN+=(-e DELIVERY_DIST_CACHE=off)
    elif mkdir -p "$DIST_CACHE" 2>/dev/null && DIST_CACHE="$(CDPATH='' cd -- "$DIST_CACHE" && pwd)"; then
        DOCKER_RUN+=(-v "$DIST_CACHE:/cache/dist" -e DELIVERY_DIST_CACHE=/cache/dist)
    else
        printf '%s: the download cache %s could not be created; it is not mounted and the cache is off for this run.\n' \
            "$LAUNCH_PRODUCT" "$DIST_CACHE" >&2
        DOCKER_RUN+=(-e DELIVERY_DIST_CACHE=off)
    fi
    # THE DIRECTORY CACHES, MOUNTED BY DEFAULT (si#865). A `caches:` entry of the `dir:` form is a host
    # directory under `simplon.adapters.cachedir.root()`, which is outside the tree, and the kernel hands
    # it to a SIBLING container - so the daemon needs its host path, which only this launcher knows. The
    # chain is cachedir's, mounted at a fixed path, and BOTH sides are declared, as for the tree: the
    # kernel works in /cache/dirs and `hostpath.translate` maps it back (both names are off the by-name
    # loop below). There is no `off`: a root that cannot be mounted is one warning and nothing declared,
    # and a command that then declares a `dir:` cache is refused by the kernel, by name, before it runs.
    DIR_CACHE="${DELIVERY_DIR_CACHE:-}"
    if [ -z "$DIR_CACHE" ]; then
        if [ -n "${RUNNER_TOOL_CACHE:-}" ]; then DIR_CACHE="$RUNNER_TOOL_CACHE/simplon/caches"
        else DIR_CACHE="${XDG_CACHE_HOME:-${HOME:-}/.cache}/simplon/caches"; fi
    fi
    case "$DIR_CACHE" in /*) ;; *) DIR_CACHE="./$DIR_CACHE" ;; esac   # as the download cache above
    if [[ "$DIR_CACHE" == *:* ]]; then
        printf '%s: the directory cache root %s contains a colon, which docker -v splits on; it is not mounted.\n' \
            "$LAUNCH_PRODUCT" "$DIR_CACHE" >&2
    # Made under umask 077 (si#1069 review): the kernel refuses a group-writable root, and under the
    # caller's umask 002 the levels made here came out 0775. Levels that were already there keep theirs.
    elif (umask 077 && mkdir -p "$DIR_CACHE") 2>/dev/null && DIR_CACHE="$(CDPATH='' cd -- "$DIR_CACHE" && pwd)"; then
        DOCKER_RUN+=(-v "$DIR_CACHE:/cache/dirs" -e DELIVERY_DIR_CACHE=/cache/dirs -e "DELIVERY_DIR_CACHE_HOST=$DIR_CACHE")
    else
        printf '%s: the directory cache root %s could not be created; it is not mounted.\n' \
            "$LAUNCH_PRODUCT" "$DIR_CACHE" >&2
    fi
    # THE OPERATOR'S ESTATE DIRECTORY, MOUNTED WHEN IT IS NAMED (si#883). It lives in a repository of its own,
    # outside the tree, and the kernel fetches nothing (si#883 a), so without a mount the kernel inside reads
    # a path that is not there - measured with the 0.60.0 image: an estate file present on the host was
    # reported "not a file". Read-only, at a fixed path, both sides declared as for the caches, and the
    # variable set to the container side so the kernel resolves against what it can see. A value that is
    # not a directory here, or holds a colon `-v` would split on, crosses as it was said and is not mounted:
    # the kernel then refuses it by name instead of reading on. A RELATIVE value is read against the
    # product root ($ROOT, where this file `cd`s first), not the caller's directory, as the kernel reads it
    # on the venv route. It is prefixed `./` and `cd` gets `--` and no CDPATH, because `cd` would otherwise
    # take `-P`/`-L` as options, `-` as the previous directory and search CDPATH (measured: `-P` mounted
    # $HOME, `-` the caller's directory with a newline in the path).
    if [ -n "$LAUNCH_ESTATES_VAR" ] && [ -n "${!LAUNCH_ESTATES_VAR:-}" ]; then
        ESTATES_DIR=""
        ESTATES_SAID="${!LAUNCH_ESTATES_VAR}"
        case "$ESTATES_SAID" in /*) ;; *) ESTATES_SAID="./$ESTATES_SAID" ;; esac
        if [[ "$ESTATES_SAID" != *:* ]]; then
            ESTATES_DIR="$(CDPATH='' cd -- "$ESTATES_SAID" 2>/dev/null && pwd)" || ESTATES_DIR=""
        fi
        if [ -n "$ESTATES_DIR" ]; then
            DOCKER_RUN+=(-v "$ESTATES_DIR:/estates:ro" -e "$LAUNCH_ESTATES_VAR=/estates"
                         -e DELIVERY_ESTATES_MOUNT=/estates -e "DELIVERY_ESTATES_HOST=$ESTATES_DIR")
        else
            DOCKER_RUN+=(-e "$LAUNCH_ESTATES_VAR")
        fi
    fi
    # WHICH VARIABLES CROSS. The venv route inherits the caller's whole environment and this one inherits
    # nothing, so the difference has to be named rather than left to be discovered. Two namespaces plus
    # the handful of variables a CI runner speaks: the kernel's own DELIVERY_*, this product's, and
    # CI/NO_COLOR/TERM/TZ/GITHUB_TOKEN/GH_TOKEN, plus the runner's own names a kernel command reads (si#1156):
    # GITHUB_ACTIONS/GITHUB_ACTOR/GITHUB_API_URL/GITHUB_REF/GITHUB_REPOSITORY/GITHUB_RUN_ID/GITHUB_SERVER_URL.
    # Anything else stays on the host on purpose - a plain name a workflow's `env:` sets included - PATH and
    # HOME from the host mean nothing in the image, and forwarding an unbounded environment is how a
    # secret travels somewhere nobody meant it to. A name a third-party tool reads under its own fixed
    # spelling (`VSCE_PAT`) crosses only when a command declares it, through LAUNCH_ENV_PASS above.
    #
    # GH_TOKEN JOINS THAT LIST IN si#225, and leaving it off would have been the quieter half of the same
    # bug. si#206 drove its broken-tracker proof with GH_TOKEN, which is the variable `gh` reads FIRST;
    # GITHUB_TOKEN was already crossing and is only its fallback. So with `gh` now in the image but
    # GH_TOKEN stopping at the boundary, a walk on the container route would have found the tool present,
    # skipped the sentence that says the tool is missing, and failed with a 401 instead - a worse
    # message than the one si#206 wrote, reached by fixing half the problem.
    #
    # A COMMAND'S PASSED NAMES GO ON THE KERNEL'S LINE ALONE (si#757), collected apart in DOCKER_PASS. The
    # install and the check below start from DOCKER_RUN too, and the install resolves third-party packages
    # and may build an sdist: a token one command declares has no business there. The declaration is asked
    # first, so a declared name reaches the kernel's process only, one in a namespace below included.
    ENV_PREFIX="$(printf '%s' "$LAUNCH_PRODUCT" | tr '[:lower:]-' '[:upper:]_')"
    DOCKER_PASS=()
    while read -r _name; do
        case "$_name" in
            DELIVERY_ROUTE|DELIVERY_HOST_ROOT|DELIVERY_MOUNT_ROOT|DELIVERY_ENV_PASS|DELIVERY_FORWARDED|DELIVERY_DIST_CACHE|DELIVERY_DIR_CACHE|DELIVERY_DIR_CACHE_HOST|DELIVERY_ESTATES_MOUNT|DELIVERY_ESTATES_HOST|DELIVERY_REGISTRY_CONFIG|PYTHONPATH|PYTHONUSERBASE|HOME) ;;
            "$LAUNCH_ESTATES_VAR") ;;   # set above, mounted or as it was said
            *)
                case " $LAUNCH_ENV_PASS " in *" $_name "*) DOCKER_PASS+=(-e "$_name"); continue ;; esac
                case "$_name" in
                    DELIVERY_*|CI|NO_COLOR|TERM|TZ|GITHUB_TOKEN|GH_TOKEN|GITHUB_ACTIONS|GITHUB_ACTOR|GITHUB_API_URL|GITHUB_REF|GITHUB_REPOSITORY|GITHUB_RUN_ID|GITHUB_SERVER_URL) DOCKER_RUN+=(-e "$_name") ;;
                    "$ENV_PREFIX"_*) DOCKER_RUN+=(-e "$_name") ;;
                esac ;;
        esac
    done < <(compgen -e)
    # A PASSED NAME BASH CANNOT HOLD AS A VARIABLE (si#824): a carrier's `url_from: my-haus` derives
    # `my-haus_PASSWORD`. bash hands such a name to every child unchanged but never lists it in `compgen -e`,
    # so the loop above cannot see it; `printenv` can, and it crosses by name like the rest. The list holds
    # only letters, digits, `_`, `-` and `.` (launcherenv._CARRIED), so the word split is safe.
    for _name in $LAUNCH_ENV_PASS; do
        case "$_name" in *[!A-Za-z0-9_]*) printenv "$_name" >/dev/null && DOCKER_PASS+=(-e "$_name") ;; esac
    done
    # THE JOB'S ghcr.io LOGIN, AND NOTHING ELSE OF A DOCKER CONFIG (si#1135). Inside, HOME is /tmp and no
    # DOCKER_CONFIG crosses, so the kernel's own docker client pulled every toolchain image anonymously and a
    # private pinned one was refused. The registry login step of a derived workflow (si#1130) writes a config
    # for this container alone - one `config.json` holding the run's token for ghcr.io, no credsStore, no
    # helper - and names its directory in DELIVERY_REGISTRY_CONFIG. That directory, and only it, is mounted
    # at the container's ~/.docker, read-write because buildx keeps its state there; it lives under
    # RUNNER_TEMP, which the runner empties for every job. The runner user's own ~/.docker never crosses: its
    # copy in the job's DOCKER_CONFIG carries every other login the machine holds. Unset - a developer's
    # machine - nothing is mounted and the inside pulls anonymously, as before; set on purpose, it is honoured.
    # On the kernel's line alone (DOCKER_PASS, si#757): the dependency install needs no registry. Off the
    # by-name loop above, since the host path means nothing inside. A value that is not a directory, or holds
    # a colon `-v` would split on, is one warning and no mount.
    if [ -n "${DELIVERY_REGISTRY_CONFIG:-}" ]; then
        REGISTRY_CONFIG=""
        case "$DELIVERY_REGISTRY_CONFIG" in /*) REGISTRY_SAID="$DELIVERY_REGISTRY_CONFIG" ;; *) REGISTRY_SAID="./$DELIVERY_REGISTRY_CONFIG" ;; esac
        if [[ "$REGISTRY_SAID" != *:* ]]; then
            REGISTRY_CONFIG="$(CDPATH='' cd -- "$REGISTRY_SAID" 2>/dev/null && pwd)" || REGISTRY_CONFIG=""
        fi
        if [ -n "$REGISTRY_CONFIG" ]; then
            DOCKER_PASS+=(-v "$REGISTRY_CONFIG:/tmp/.docker")
        else
            printf '%s: DELIVERY_REGISTRY_CONFIG=%s is not a directory this launcher can mount, so the kernel container gets no registry login and pulls anonymously.\n' \
                "$LAUNCH_PRODUCT" "$DELIVERY_REGISTRY_CONFIG" >&2
        fi
    fi
    # WHAT THIS FILE WAS RENDERED TO PASS, as names (si#467). It crosses so the kernel can tell a launcher
    # that forwards what the manifest declares from one rendered before the list changed - without it, an
    # out-of-date launcher would look exactly like a variable the host never set.
    DOCKER_RUN+=(-e "DELIVERY_ENV_PASS=$LAUNCH_ENV_PASS")
    # AND THE FIXED NAMES IT WAS RENDERED TO FORWARD (si#1156), so a launcher from before a name joined that
    # list is told it is stale rather than dropping the name unseen.
    DOCKER_RUN+=(-e "DELIVERY_FORWARDED=CI NO_COLOR TERM TZ GITHUB_TOKEN GH_TOKEN GITHUB_ACTIONS GITHUB_ACTOR GITHUB_API_URL GITHUB_REF GITHUB_REPOSITORY GITHUB_RUN_ID GITHUB_SERVER_URL")

    # EACH KERNEL CONTAINER IS NAMED AND LABELLED FOR THE PRODUCT (si#412): `simplon.run=<product>`, the
    # label the kernel puts on every container it starts itself, so one `docker ps --filter
    # label=simplon.run=<product>` finds what this file started AND what the kernel inside it started. A
    # name per invocation, like `simplon.adapters.docker.container_name`, because the install below and
    # the CLI are two containers.
    #
    # NO TRAP, and that is measured rather than overlooked. The CLI line is `exec`ed, so the pid a runner
    # cancel or a `kill` reaches IS the docker client, and the client proxies SIGINT and SIGTERM to the
    # container (SIGTERM measured with `-t` as well); through `--init` they reach the kernel's python, whose own unwind
    # (`docker.stopped_on_interrupt`) removes the toolchain containers it started. Measured 2026-10-14
    # with a real kernel image: SIGTERM, SIGINT and a group-wide SIGINT to the launcher each left nothing.
    # A trap would need the client in the background instead of `exec`ed, for no case this does not
    # already cover. What no handler covers is SIGKILL, and the label is what finds that orphan. The
    # install below cannot be `exec`ed, because the CLI comes after it, so it gets the trap instead (si#416).
    _launch_name() { printf 'simplon-%s-%s' "$LAUNCH_PRODUCT" "$(od -An -N6 -tx1 /dev/urandom | tr -d ' \n')"; }
    DOCKER_RUN+=(--label "simplon.run=$LAUNCH_PRODUCT")

    # THE PRODUCT'S DEPENDENCIES, installed on the same condition the venv route uses: only when
    # requirements.txt or its lock is newer than the last successful install. The stamp is on the host side of
    # the mount, so this comparison costs no container at all on the normal run.
    #
    # AND WHEN THE IMAGE IS ANOTHER ONE (si#1429): an install leaves to the image what the image holds, and goes where that
    # image's Python looks, so under another image it proves nothing. .deps-image names the image it was made under, and the
    # stamps go when that is not this one; a folder of an older launcher has no such file and is due once. By the name and
    # not by the time of image.pin, which a git checkout sets anew. An image built again under the same name is not seen.
    [ "$(cat "$CDEPS/.deps-image" 2>/dev/null | tr -d '[:space:]')" = "$KERNEL_IMAGE" ] \
        || rm -f "$CDEPS/.deps-hashed" "$CDEPS/.deps-stamp"
    if [ -f "$LOCK" ] && [ -e "$CDEPS" ] && _install_due "$CDEPS"; then
        # What the image itself brings is there either way.
        _make_room "$CDEPS" "${DOCKER_RUN[@]}" --name "$(_launch_name)" "$KERNEL_IMAGE" \
            python -I -c "import hashlib,os,signal,subprocess,sys; from pathlib import Path as P; signal.signal(2,signal.SIG_DFL); through,prod,req,lock,writes,place=sys.argv[1:7]; cmd=sys.argv[7:]; again='./'+prod+'.sh support launchers'; tell=lambda s: print(prod+': '+s,file=sys.stderr); there=os.path.isfile(lock); raw=P(lock).read_bytes() if there else b''; heard=[]; hear=lambda p: ([(sys.stderr.write(l),heard.append(l)) for l in p.stderr],p.wait())[1]; pip=lambda *a: hear(subprocess.Popen([sys.executable,'-I','-c',through,prod,*cmd,*a],stderr=subprocess.PIPE,text=True,errors='replace')); at=lambda p: os.path.normpath(os.path.join(os.path.dirname(lock),p)); own=lambda p: hashlib.sha256(chr(10).join(s for s in (l.strip() for l in P(p).read_text('utf-8','replace').splitlines()) if s and s[0] not in '#').encode()).hexdigest() if os.path.isfile(p) else ''; read=[l.split(None,3)[2:] for l in raw.decode('utf-8','replace').splitlines() if l.startswith('# read ')]; off=[at(p) for s,p in read if not own(at(p))==s] if read else [req]; there and off and not writes and (tell(lock+' was not written for '+off[0]+' as it is now, so nothing is installed. Run '+again+', which writes it again, look at what changed, and commit both'),sys.exit(1)); mark=lambda n: os.path.join(place,n); stamps=[n for n in map(mark,('.deps-stamp','.deps-hashed')) if os.path.isfile(n)]; keep=there and not off and stamps==[mark('.deps-hashed')] and P(stamps[0]).read_bytes()==raw; trees=[p for s,p in read if os.path.basename(p) in ('pyproject.toml','setup.py')]; keep and not cmd and (trees or os.utime(stamps[0]),sys.exit(10)); cmd or min(sys.version_info[:2],(3, 11))==(3, 11) or (tell(sys.executable+' is '+'.'.join(str(n) for n in sys.version_info[:2])+', and simplon needs Python 3.11 or newer, so no new environment is made and nothing was removed. Put a newer one first on PATH'),sys.exit(1)); cmd or sys.exit(0); keep or [os.remove(n) for n in stamps]; there or tell('there is no '+lock+', so pip installs by version and not by checksum. '+again+' writes it; commit it'); there and off and tell(lock+' was not written for '+off[0]+' as it is now, so this one command runs with packages installed by version, and writes it again'); there and not off or sys.exit(pip('-r',req)); P(mark('.installing.lock')).write_bytes(raw); code=0 if keep else pip('--require-hashes','-r',mark('.installing.lock')); code and not code==78 and tell('nothing was installed: a package named above has other bytes than '+lock+' says. Do not write that file again to get past it: find out first where those bytes come from' if 'DO NOT MATCH THE HASHES' in ''.join(heard) else 'pip did not install what '+lock+' names, for the reason above. The head of that file says which platforms and versions of Python it is for'); code and sys.exit(code); code=0 if keep and not trees else subprocess.call([*cmd,'--no-index','--no-deps','--no-build-isolation','-r',req]); code and tell('a package of the checkout was not installed, for the reason above' if keep else lock+' does not hold everything '+req+' asks for. Run '+again+', which writes it again'); sys.exit(code or 10)" "" "$LAUNCH_PRODUCT" \
            "$ORCH_IN_SRC/requirements.txt" "$ORCH_IN_SRC/requirements.lock" "$WRITES_LOCK" /src/build/container/python
    fi
    if _install_due "$CDEPS"; then
        mkdir -p "$CDEPS"
        # IN THE BACKGROUND, WITH A TRAP THAT HANDS THE SIGNAL ON (si#416). In the foreground, measured: a
        # SIGTERM to this shell killed the shell alone and left the install's client and container running
        # with nothing waiting for them, and a SIGINT was held until the install finished on its own,
        # because bash waits out a foreground child before it acts on one. `wait` returns at once on a
        # trapped signal; the client is told, the shell waits for it to go, and the run ends as cancelled.
        # The client is told with TERM either way: a background job of a shell without job control starts
        # with SIGINT ignored, and the client forwards TERM to the container as it would INT.
        _stop=
        "${DOCKER_RUN[@]}" --name "$(_launch_name)" "$KERNEL_IMAGE" \
            python -I -c "import hashlib,os,signal,subprocess,sys; from pathlib import Path as P; signal.signal(2,signal.SIG_DFL); through,prod,req,lock,writes,place=sys.argv[1:7]; cmd=sys.argv[7:]; again='./'+prod+'.sh support launchers'; tell=lambda s: print(prod+': '+s,file=sys.stderr); there=os.path.isfile(lock); raw=P(lock).read_bytes() if there else b''; heard=[]; hear=lambda p: ([(sys.stderr.write(l),heard.append(l)) for l in p.stderr],p.wait())[1]; pip=lambda *a: hear(subprocess.Popen([sys.executable,'-I','-c',through,prod,*cmd,*a],stderr=subprocess.PIPE,text=True,errors='replace')); at=lambda p: os.path.normpath(os.path.join(os.path.dirname(lock),p)); own=lambda p: hashlib.sha256(chr(10).join(s for s in (l.strip() for l in P(p).read_text('utf-8','replace').splitlines()) if s and s[0] not in '#').encode()).hexdigest() if os.path.isfile(p) else ''; read=[l.split(None,3)[2:] for l in raw.decode('utf-8','replace').splitlines() if l.startswith('# read ')]; off=[at(p) for s,p in read if not own(at(p))==s] if read else [req]; there and off and not writes and (tell(lock+' was not written for '+off[0]+' as it is now, so nothing is installed. Run '+again+', which writes it again, look at what changed, and commit both'),sys.exit(1)); mark=lambda n: os.path.join(place,n); stamps=[n for n in map(mark,('.deps-stamp','.deps-hashed')) if os.path.isfile(n)]; keep=there and not off and stamps==[mark('.deps-hashed')] and P(stamps[0]).read_bytes()==raw; trees=[p for s,p in read if os.path.basename(p) in ('pyproject.toml','setup.py')]; keep and not cmd and (trees or os.utime(stamps[0]),sys.exit(10)); cmd or min(sys.version_info[:2],(3, 11))==(3, 11) or (tell(sys.executable+' is '+'.'.join(str(n) for n in sys.version_info[:2])+', and simplon needs Python 3.11 or newer, so no new environment is made and nothing was removed. Put a newer one first on PATH'),sys.exit(1)); cmd or sys.exit(0); keep or [os.remove(n) for n in stamps]; there or tell('there is no '+lock+', so pip installs by version and not by checksum. '+again+' writes it; commit it'); there and off and tell(lock+' was not written for '+off[0]+' as it is now, so this one command runs with packages installed by version, and writes it again'); there and not off or sys.exit(pip('-r',req)); P(mark('.installing.lock')).write_bytes(raw); code=0 if keep else pip('--require-hashes','-r',mark('.installing.lock')); code and not code==78 and tell('nothing was installed: a package named above has other bytes than '+lock+' says. Do not write that file again to get past it: find out first where those bytes come from' if 'DO NOT MATCH THE HASHES' in ''.join(heard) else 'pip did not install what '+lock+' names, for the reason above. The head of that file says which platforms and versions of Python it is for'); code and sys.exit(code); code=0 if keep and not trees else subprocess.call([*cmd,'--no-index','--no-deps','--no-build-isolation','-r',req]); code and tell('a package of the checkout was not installed, for the reason above' if keep else lock+' does not hold everything '+req+' asks for. Run '+again+', which writes it again'); sys.exit(code or 10)" "import os,subprocess,sys,threading as t,urllib.request as r; from urllib.parse import urlsplit as u; prod,cmd,env,said=sys.argv[1],sys.argv[2:],dict(os.environ),[]; tell=lambda s: print(prod+': '+s,file=sys.stderr); raw=env.get('DELIVERY_NEXUS_URL','').strip(); t.excepthook=lambda a: said.append(a.exc_value); within=lambda f,s: (lambda w: (said.clear(),w.start(),w.join(s),(said or [None])[0])[3])(t.Thread(target=lambda: said.append(f()),daemon=True)); at=within(lambda: (lambda s: (s.scheme,s.hostname or '',s.port,s.path.rstrip('/')))(u(raw)),9) if raw else None; known='@' not in raw and isinstance(at,tuple) and at[0] in ('http','https') and at[1]; raw and not known and (tell('DELIVERY_NEXUS_URL is not an address like https://packages.example:8443 without a login; it is not shown here, because it may hold a password'),sys.exit(78)); scheme,host,port,path=at or ('','',None,''); base=scheme+'://'+('['+host+']' if ':' in host else host)+(':'+str(port) if port else '')+path; repo=base+'/repository/pypi/'; tls=scheme=='https'; want=bool(raw) and not env.get('PIP_INDEX_URL'); keep=lambda s,q,a: a if a.status//100 in (4,5) else r.HTTPErrorProcessor.https_response(s,q,a); web=r.build_opener(type('Q',(r.HTTPErrorProcessor,),{'https_response':keep})); ask=lambda: [(a.status,a.read(2000)) for p in ('simple/six/','packages/six/1.17.0/six-1.17.0-py2.py3-none-any.whl') for a in [web.open(repo+p,timeout=3)]][1]; got=within(ask,6) if want and tls else None; code,body=got if isinstance(got,tuple) else (None,b''); root=getattr(got,'reason',None) or got; why='pip needs HTTPS or hashes' if not tls else 'nobody has accepted its licence' if 'end user license agreement' in body.decode(errors='replace').lower() else 'HTTP '+str(code) if code else 'no answer within 6 s' if got is None else str(root) if isinstance(root,OSError) else type(got).__name__; good=want and tls and code==200; want and not good and tell(base+' gives no Python package ('+why+'), so pip loads from the internet'); ours=dict(env,PIP_INDEX_URL=repo+'simple'); ours.get('SSL_CERT_FILE') and ours.setdefault('PIP_CERT',ours['SSL_CERT_FILE']); heard=[]; hear=lambda p: ([(sys.stderr.write(l),heard.append(l)) for l in p.stderr],p.wait())[1]; good and (hear(subprocess.Popen(cmd,env=ours,stderr=subprocess.PIPE,text=True,errors='replace'))==0 and sys.exit(0),'--require-hashes' in cmd and 'DO NOT MATCH THE HASHES' in ''.join(heard) and (tell(base+' gives other bytes than the checkout names, so pip does not run again. See what that server holds; with DELIVERY_NEXUS_URL= in front the packages come from the internet'),sys.exit(1)), tell('pip failed with the packages of '+base+' (its own words are above). It runs once more, from the internet')); os.name=='nt' and sys.exit(subprocess.call(cmd,env=env)); os.execvpe(cmd[0],cmd,env)" "$LAUNCH_PRODUCT" \
            "$ORCH_IN_SRC/requirements.txt" "$ORCH_IN_SRC/requirements.lock" "$WRITES_LOCK" /src/build/container/python \
            pip install --user -q --disable-pip-version-check --root-user-action=ignore \
                --no-warn-script-location &
        _install=$!
        trap '_stop=130; kill -TERM "$_install" 2>/dev/null || true' INT
        trap '_stop=143; kill -TERM "$_install" 2>/dev/null || true' TERM
        _rc=0
        wait "$_install" || _rc=$?
        while [ -n "$_stop" ] && kill -0 "$_install" 2>/dev/null; do wait "$_install" || true; done
        trap - INT TERM
        [ -z "$_stop" ] || exit "$_stop"
        _how=.deps-stamp
        if [ "$_rc" -eq 10 ]; then _how=.deps-hashed; elif [ "$_rc" -ne 0 ]; then exit "$_rc"; fi
        # A simplon the install put over the image's own would run instead of it, silently (si#366). The
        # check is the image's interpreter in isolated mode; on a refusal the stamp is not written, so the
        # next run installs and checks again.
        "${DOCKER_RUN[@]}" --name "$(_launch_name)" "$KERNEL_IMAGE" \
            python -I -c "import sys,sysconfig; from importlib import metadata as m; ub,req,pin,prod=sys.argv[1:5]; site=sysconfig.get_path('purelib','posix_user',{'userbase':ub}); found=[d for d in m.distributions(path=[site]) if (d.metadata['Name'] or '').lower()=='simplon']; own=m.version('simplon'); bad=[d.version for d in found if not d.version==own and not 'editable' in (d.read_text('direct_url.json') or '')]; bad and print(prod+': '+req+' pins simplon '+bad[0]+', and pip installed it over the simplon '+own+' the kernel image carries ('+pin+'), so every command would run '+bad[0]+' - make the simplon pin there and the image in that file agree, and run again.',file=sys.stderr); sys.exit(2 if bad else 0)" /src/build/container/python \
                "${REQ#"$ROOT/"}" "${LAUNCH_IMAGE_PIN#"$ROOT/"}" "$LAUNCH_PRODUCT" || exit 2
        # Before the stamp, which is what says that the install is good.
        printf '%s\n' "$KERNEL_IMAGE" > "$CDEPS/.deps-image"
        if [ "$_how" = .deps-stamp ]; then
            touch "$CDEPS/.deps-stamp"
        else
            # The copy the install went by, not the lock as it is by now.
            mv -f "$CDEPS/.installing.lock" "$CDEPS/.deps-hashed"
        fi
    fi

    # -u for the reason the venv route gives: unbuffered, so streamed output stays live and correctly
    # ordered when piped.
    exec "${DOCKER_RUN[@]}" ${DOCKER_PASS[@]+"${DOCKER_PASS[@]}"} --name "$(_launch_name)" "$KERNEL_IMAGE" \
        python -u -m "$LAUNCH_MODULE" "$@"
fi

command -v python3 >/dev/null 2>&1 || {
    printf '%s: python3 is required for the venv route (the orchestrator is host-Python).\n' \
        "$LAUNCH_PRODUCT" >&2
    printf '%s: DELIVERY_ROUTE=container runs the kernel in a container instead; it needs docker and\n' \
        "$LAUNCH_PRODUCT" >&2
    printf '%s: an image pinned in %s.\n' "$LAUNCH_PRODUCT" "$LAUNCH_IMAGE_PIN" >&2
    exit 1
}

# THE python3 THAT MAKES THE VENV IS THE FIRST ONE OUTSIDE IT (si#1430): an activated venv has its own first on PATH, and that
# one goes with the venv. Where there is no other it still serves a venv that stays, and `_needs_python` stops before one goes.
HOST_PYTHON=""
while IFS= read -r _found; do
    [ "${_found%/*}" -ef "$VENV/bin" ] || { HOST_PYTHON="$_found"; break; }
done < <(type -ap python3)
_needs_python() {
    [ -z "$HOST_PYTHON" ] || return 0
    printf '%s: %s has to be made again, and the only python3 on PATH is the one in it, so nothing was removed.\n' \
        "$LAUNCH_PRODUCT" "$VENV" >&2
    printf '%s: Put the python3 of this machine on PATH and run again.\n' "$LAUNCH_PRODUCT" >&2
    exit 1
}

# THE INTERPRETER pip RUNS UNDER, as pip's own launcher names it, or nothing when it names none (si#844).
# pip's script maker writes `#!<python>` on the first line, or, when that path is longer than a shebang
# takes, `#!/bin/sh` followed by `'''exec' <python> "$0" "$@"` (quoted when the path has a space).
_pip_interpreter() {
    local first="" second="" word
    [ -r "$PIP" ] || return 0
    { IFS= read -r first || true; IFS= read -r second || true; } < "$PIP"
    case "$first" in '#!'*) first="${first#\#!}" ;; *) return 0 ;; esac
    word="${second#\'\'\'exec\' }"
    if [ "$first" = /bin/sh ] && [ "$word" != "$second" ]; then
        case "$word" in
            \"*) word="${word#\"}"; word="${word%%\"*}" ;;
            \'*) word="${word#\'}"; word="${word%%\'*}" ;;
            *) word="${word%% *}" ;;
        esac
        printf '%s' "$word"
    else
        printf '%s' "${first%% *}"
    fi
}

# A WHOLE VENV is one whose pip is executable AND runs under an interpreter in this venv's own bin/ -
# si#717's rule, the one `simplon.adapters.pyvenv` applies to the suite venvs, here in the shell because
# no Python exists yet. Executable alone passes a venv whose python is gone (Homebrew removed
# python@3.14 under one, netctl#2022): `bin/pip` is still there, the run then dies on
# `.venv/bin/python: No such file or directory`, rc 127, naming nothing. It also passes a venv copied
# with its repository, whose pip runs under the ORIGINAL's python and installs into the original. `-ef`
# rather than a string comparison, so a venv reached through a symlinked path is not rebuilt every run.
_venv_is_whole() {
    local interpreter
    [ -x "$PIP" ] || return 1
    interpreter="$(_pip_interpreter)"
    [ -n "$interpreter" ] && [ -x "$interpreter" ] && [ "${interpreter%/*}" -ef "$VENV/bin" ]
}

if [ -f "$LOCK" ] && _install_due "$VENV"; then
    _make_room "$VENV" "${PIP_ENV[@]}" "${HOST_PYTHON:-python3}" -I -c "import hashlib,os,signal,subprocess,sys; from pathlib import Path as P; signal.signal(2,signal.SIG_DFL); through,prod,req,lock,writes,place=sys.argv[1:7]; cmd=sys.argv[7:]; again='./'+prod+'.sh support launchers'; tell=lambda s: print(prod+': '+s,file=sys.stderr); there=os.path.isfile(lock); raw=P(lock).read_bytes() if there else b''; heard=[]; hear=lambda p: ([(sys.stderr.write(l),heard.append(l)) for l in p.stderr],p.wait())[1]; pip=lambda *a: hear(subprocess.Popen([sys.executable,'-I','-c',through,prod,*cmd,*a],stderr=subprocess.PIPE,text=True,errors='replace')); at=lambda p: os.path.normpath(os.path.join(os.path.dirname(lock),p)); own=lambda p: hashlib.sha256(chr(10).join(s for s in (l.strip() for l in P(p).read_text('utf-8','replace').splitlines()) if s and s[0] not in '#').encode()).hexdigest() if os.path.isfile(p) else ''; read=[l.split(None,3)[2:] for l in raw.decode('utf-8','replace').splitlines() if l.startswith('# read ')]; off=[at(p) for s,p in read if not own(at(p))==s] if read else [req]; there and off and not writes and (tell(lock+' was not written for '+off[0]+' as it is now, so nothing is installed. Run '+again+', which writes it again, look at what changed, and commit both'),sys.exit(1)); mark=lambda n: os.path.join(place,n); stamps=[n for n in map(mark,('.deps-stamp','.deps-hashed')) if os.path.isfile(n)]; keep=there and not off and stamps==[mark('.deps-hashed')] and P(stamps[0]).read_bytes()==raw; trees=[p for s,p in read if os.path.basename(p) in ('pyproject.toml','setup.py')]; keep and not cmd and (trees or os.utime(stamps[0]),sys.exit(10)); cmd or min(sys.version_info[:2],(3, 11))==(3, 11) or (tell(sys.executable+' is '+'.'.join(str(n) for n in sys.version_info[:2])+', and simplon needs Python 3.11 or newer, so no new environment is made and nothing was removed. Put a newer one first on PATH'),sys.exit(1)); cmd or sys.exit(0); keep or [os.remove(n) for n in stamps]; there or tell('there is no '+lock+', so pip installs by version and not by checksum. '+again+' writes it; commit it'); there and off and tell(lock+' was not written for '+off[0]+' as it is now, so this one command runs with packages installed by version, and writes it again'); there and not off or sys.exit(pip('-r',req)); P(mark('.installing.lock')).write_bytes(raw); code=0 if keep else pip('--require-hashes','-r',mark('.installing.lock')); code and not code==78 and tell('nothing was installed: a package named above has other bytes than '+lock+' says. Do not write that file again to get past it: find out first where those bytes come from' if 'DO NOT MATCH THE HASHES' in ''.join(heard) else 'pip did not install what '+lock+' names, for the reason above. The head of that file says which platforms and versions of Python it is for'); code and sys.exit(code); code=0 if keep and not trees else subprocess.call([*cmd,'--no-index','--no-deps','--no-build-isolation','-r',req]); code and tell('a package of the checkout was not installed, for the reason above' if keep else lock+' does not hold everything '+req+' asks for. Run '+again+', which writes it again'); sys.exit(code or 10)" "" "$LAUNCH_PRODUCT" "$REQ" "$LOCK" "$WRITES_LOCK" "$VENV"
fi

# Create the venv on first use, and REBUILD it when it is broken. The condition is
# pip and the interpreter it names, not the directory: an interrupted first run leaves a
# venv that has python and no pip, and a check on the directory would call that
# healthy and then fail on the install below, every run, forever. `rm -rf` first so
# no half-built tree survives into the rebuild - it takes the stamp with it, which
# is what forces the fresh dependency install afterwards.
if ! _venv_is_whole; then
    if [ -x "$PIP" ]; then
        printf '%s: the venv at %s has a pip that does not run as this venv (it names %s, which is\n' \
            "$LAUNCH_PRODUCT" "$VENV" "$(_pip_interpreter || true)" >&2
        printf '%s: missing or outside %s/bin); rebuilding it\n' "$LAUNCH_PRODUCT" "$VENV" >&2
    fi
    _needs_python
    rm -f "$VENV/.deps-hashed"
    rm -rf "$VENV"

    # python3 has to be able to CREATE a venv, which is not the same as being
    # installed. Debian and Ubuntu strip ensurepip out of the core python3 package
    # (python3-venv carries it), so a bare host gets a half-created venv and a
    # cryptic ensurepip stacktrace instead of an answer. Probe for it first, and
    # deal with its absence rather than reporting it.
    if ! "$HOST_PYTHON" -m ensurepip --version >/dev/null 2>&1; then
        PYVENV_PKG="$("$HOST_PYTHON" -c 'import sys; print("python%d.%d-venv" % sys.version_info[:2])')"
        # Self-install the INTERPRETER-MATCHED venv package where apt can be driven
        # without a prompt. Root calls apt-get directly, because a container runner
        # is usually root WITHOUT sudo installed; a non-root user needs `sudo -n`,
        # which fails silently rather than blocking on a password. This is what keeps
        # an EPHEMERAL runner green: it heals itself on every job instead of relying
        # on a manual install that dies with the container.
        APT=""
        if command -v apt-get >/dev/null 2>&1; then
            if [ "$(id -u)" = 0 ]; then APT="env";
            elif sudo -n true 2>/dev/null; then APT="sudo -n"; fi
        fi
        if [ -n "$APT" ]; then
            printf '%s: python3 venv support missing; installing %s via apt\n' "$LAUNCH_PRODUCT" "$PYVENV_PKG" >&2
            $APT apt-get update -qq >/dev/null 2>&1 || true
            $APT DEBIAN_FRONTEND=noninteractive apt-get install -y -qq "$PYVENV_PKG" >/dev/null 2>&1 \
                || $APT DEBIAN_FRONTEND=noninteractive apt-get install -y -qq python3-venv >/dev/null 2>&1 || true
        fi
        # Still missing - a non-root user without sudo, a host without apt, or a
        # python that did not come from a distro package. Fall back to fetching pip
        # into the venv directly: that needs neither root nor apt, only egress. The
        # diagnostic names WHY the apt path was skipped, so a CI log answers that
        # question on its own, without anyone getting onto the host.
        if ! "$HOST_PYTHON" -m ensurepip --version >/dev/null 2>&1; then
            printf '%s: ensurepip still missing (uid=%s apt=%s sudo=%s); bootstrapping pip via get-pip.py\n' \
                "$LAUNCH_PRODUCT" \
                "$(id -u)" \
                "$(command -v apt-get >/dev/null 2>&1 && echo yes || echo no)" \
                "$(sudo -n true 2>/dev/null && echo yes || echo no)" >&2
            VENV_WITHOUT_PIP=1
        fi
    fi

    if [ -n "${VENV_WITHOUT_PIP:-}" ]; then
        # Create the venv shell without pip, then fetch pip straight into it.
        # Unprivileged, and works on any host with network access.
        "$HOST_PYTHON" -m venv --without-pip "$VENV"
        # ONE get-pip.py, at a fixed address and with its sha256 (si#1399): a file with another sum is
        # refused by name and never run. Loaded by this host's python, so it needs no curl.
        "${PIP_ENV[@]}" "$HOST_PYTHON" -I -c "import hashlib,pathlib,sys,urllib.request as r; from concurrent.futures import ThreadPoolExecutor as T; prod,to=sys.argv[1:3]; url='https://raw.githubusercontent.com/pypa/get-pip/8c427468071b5d15717839ffd76c53a96df8b703/public/get-pip.py'; want='356e0d0de21cdc348c3394084d90939b85e4246c4d14c76aee6ca4f46646ea98'; got=T(1).submit(lambda: r.urlopen(url,timeout=60).read()); bad=got.exception(); bad and sys.exit(prod+': could not load '+url+': '+str(bad)); have=hashlib.sha256(got.result()).hexdigest(); have==want or sys.exit(prod+': '+url+' has the sha256 '+have+' and not '+want+'; it was not run'); pathlib.Path(to).write_bytes(got.result())" "$LAUNCH_PRODUCT" "$VENV/get-pip.py" \
            && "${PIP_ENV[@]}" "$HOST_PYTHON" -I -c "import os,subprocess,sys,threading as t,urllib.request as r; from urllib.parse import urlsplit as u; prod,cmd,env,said=sys.argv[1],sys.argv[2:],dict(os.environ),[]; tell=lambda s: print(prod+': '+s,file=sys.stderr); raw=env.get('DELIVERY_NEXUS_URL','').strip(); t.excepthook=lambda a: said.append(a.exc_value); within=lambda f,s: (lambda w: (said.clear(),w.start(),w.join(s),(said or [None])[0])[3])(t.Thread(target=lambda: said.append(f()),daemon=True)); at=within(lambda: (lambda s: (s.scheme,s.hostname or '',s.port,s.path.rstrip('/')))(u(raw)),9) if raw else None; known='@' not in raw and isinstance(at,tuple) and at[0] in ('http','https') and at[1]; raw and not known and (tell('DELIVERY_NEXUS_URL is not an address like https://packages.example:8443 without a login; it is not shown here, because it may hold a password'),sys.exit(78)); scheme,host,port,path=at or ('','',None,''); base=scheme+'://'+('['+host+']' if ':' in host else host)+(':'+str(port) if port else '')+path; repo=base+'/repository/pypi/'; tls=scheme=='https'; want=bool(raw) and not env.get('PIP_INDEX_URL'); keep=lambda s,q,a: a if a.status//100 in (4,5) else r.HTTPErrorProcessor.https_response(s,q,a); web=r.build_opener(type('Q',(r.HTTPErrorProcessor,),{'https_response':keep})); ask=lambda: [(a.status,a.read(2000)) for p in ('simple/six/','packages/six/1.17.0/six-1.17.0-py2.py3-none-any.whl') for a in [web.open(repo+p,timeout=3)]][1]; got=within(ask,6) if want and tls else None; code,body=got if isinstance(got,tuple) else (None,b''); root=getattr(got,'reason',None) or got; why='pip needs HTTPS or hashes' if not tls else 'nobody has accepted its licence' if 'end user license agreement' in body.decode(errors='replace').lower() else 'HTTP '+str(code) if code else 'no answer within 6 s' if got is None else str(root) if isinstance(root,OSError) else type(got).__name__; good=want and tls and code==200; want and not good and tell(base+' gives no Python package ('+why+'), so pip loads from the internet'); ours=dict(env,PIP_INDEX_URL=repo+'simple'); ours.get('SSL_CERT_FILE') and ours.setdefault('PIP_CERT',ours['SSL_CERT_FILE']); heard=[]; hear=lambda p: ([(sys.stderr.write(l),heard.append(l)) for l in p.stderr],p.wait())[1]; good and (hear(subprocess.Popen(cmd,env=ours,stderr=subprocess.PIPE,text=True,errors='replace'))==0 and sys.exit(0),'--require-hashes' in cmd and 'DO NOT MATCH THE HASHES' in ''.join(heard) and (tell(base+' gives other bytes than the checkout names, so pip does not run again. See what that server holds; with DELIVERY_NEXUS_URL= in front the packages come from the internet'),sys.exit(1)), tell('pip failed with the packages of '+base+' (its own words are above). It runs once more, from the internet')); os.name=='nt' and sys.exit(subprocess.call(cmd,env=env)); os.execvpe(cmd[0],cmd,env)" "$LAUNCH_PRODUCT" "$PY" "$VENV/get-pip.py" -q \
            || [ $? != 78 ] || exit 1  # it said what is wrong, and it is nothing about pip
        rm -f "$VENV/get-pip.py"
    else
        "$HOST_PYTHON" -m venv "$VENV"
    fi

    # Every path above can fail quietly (apt did nothing, no egress), so
    # state the outcome rather than the attempt, and name the one command that fixes
    # it by hand.
    [ -x "$PIP" ] || {
        printf '%s: could not provision pip into the venv. Install venv support: sudo apt install %s\n' \
            "$LAUNCH_PRODUCT" \
            "$("$HOST_PYTHON" -c 'import sys; print("python%d.%d-venv" % sys.version_info[:2])')" >&2
        exit 1
    }
    # Rebuilt and still bound elsewhere: the tree outlived `rm -rf`, or the python3 that builds it
    # writes such a pip. Running on would fail later about something else, so stop here.
    _venv_is_whole || {
        printf '%s: the venv at %s still has a pip that does not run as this venv (it names %s) after\n' \
            "$LAUNCH_PRODUCT" "$VENV" "$(_pip_interpreter || true)" >&2
        printf '%s: rebuilding it. Remove %s by hand and run again; it is rebuilt from scratch\n' \
            "$LAUNCH_PRODUCT" "$VENV" >&2
        printf '%s: by %s. If it comes back the same, that python3 is what builds it.\n' \
            "$LAUNCH_PRODUCT" "$HOST_PYTHON" >&2
        exit 1
    }
fi

# Reinstall only when requirements.txt or its lock is newer than the last successful
# install. Without the stamp every invocation pays a pip resolve.
if _install_due "$VENV"; then
    # THE NETWORK'S PACKAGE SERVER FIRST (si#1053), when this machine names one in DELIVERY_NEXUS_URL: the
    # wrapper loads one file from it as pip would, and starts pip with that index, or says why not and starts
    # it as it is. A PIP_INDEX_URL of the caller's own wins and is not asked about.
    # BY CHECKSUM when there is a lock (si#1403); the name of the stamp says which of the two it was.
    _how=.deps-stamp
    "${PIP_ENV[@]}" "${HOST_PYTHON:-python3}" -I -c "import hashlib,os,signal,subprocess,sys; from pathlib import Path as P; signal.signal(2,signal.SIG_DFL); through,prod,req,lock,writes,place=sys.argv[1:7]; cmd=sys.argv[7:]; again='./'+prod+'.sh support launchers'; tell=lambda s: print(prod+': '+s,file=sys.stderr); there=os.path.isfile(lock); raw=P(lock).read_bytes() if there else b''; heard=[]; hear=lambda p: ([(sys.stderr.write(l),heard.append(l)) for l in p.stderr],p.wait())[1]; pip=lambda *a: hear(subprocess.Popen([sys.executable,'-I','-c',through,prod,*cmd,*a],stderr=subprocess.PIPE,text=True,errors='replace')); at=lambda p: os.path.normpath(os.path.join(os.path.dirname(lock),p)); own=lambda p: hashlib.sha256(chr(10).join(s for s in (l.strip() for l in P(p).read_text('utf-8','replace').splitlines()) if s and s[0] not in '#').encode()).hexdigest() if os.path.isfile(p) else ''; read=[l.split(None,3)[2:] for l in raw.decode('utf-8','replace').splitlines() if l.startswith('# read ')]; off=[at(p) for s,p in read if not own(at(p))==s] if read else [req]; there and off and not writes and (tell(lock+' was not written for '+off[0]+' as it is now, so nothing is installed. Run '+again+', which writes it again, look at what changed, and commit both'),sys.exit(1)); mark=lambda n: os.path.join(place,n); stamps=[n for n in map(mark,('.deps-stamp','.deps-hashed')) if os.path.isfile(n)]; keep=there and not off and stamps==[mark('.deps-hashed')] and P(stamps[0]).read_bytes()==raw; trees=[p for s,p in read if os.path.basename(p) in ('pyproject.toml','setup.py')]; keep and not cmd and (trees or os.utime(stamps[0]),sys.exit(10)); cmd or min(sys.version_info[:2],(3, 11))==(3, 11) or (tell(sys.executable+' is '+'.'.join(str(n) for n in sys.version_info[:2])+', and simplon needs Python 3.11 or newer, so no new environment is made and nothing was removed. Put a newer one first on PATH'),sys.exit(1)); cmd or sys.exit(0); keep or [os.remove(n) for n in stamps]; there or tell('there is no '+lock+', so pip installs by version and not by checksum. '+again+' writes it; commit it'); there and off and tell(lock+' was not written for '+off[0]+' as it is now, so this one command runs with packages installed by version, and writes it again'); there and not off or sys.exit(pip('-r',req)); P(mark('.installing.lock')).write_bytes(raw); code=0 if keep else pip('--require-hashes','-r',mark('.installing.lock')); code and not code==78 and tell('nothing was installed: a package named above has other bytes than '+lock+' says. Do not write that file again to get past it: find out first where those bytes come from' if 'DO NOT MATCH THE HASHES' in ''.join(heard) else 'pip did not install what '+lock+' names, for the reason above. The head of that file says which platforms and versions of Python it is for'); code and sys.exit(code); code=0 if keep and not trees else subprocess.call([*cmd,'--no-index','--no-deps','--no-build-isolation','-r',req]); code and tell('a package of the checkout was not installed, for the reason above' if keep else lock+' does not hold everything '+req+' asks for. Run '+again+', which writes it again'); sys.exit(code or 10)" "import os,subprocess,sys,threading as t,urllib.request as r; from urllib.parse import urlsplit as u; prod,cmd,env,said=sys.argv[1],sys.argv[2:],dict(os.environ),[]; tell=lambda s: print(prod+': '+s,file=sys.stderr); raw=env.get('DELIVERY_NEXUS_URL','').strip(); t.excepthook=lambda a: said.append(a.exc_value); within=lambda f,s: (lambda w: (said.clear(),w.start(),w.join(s),(said or [None])[0])[3])(t.Thread(target=lambda: said.append(f()),daemon=True)); at=within(lambda: (lambda s: (s.scheme,s.hostname or '',s.port,s.path.rstrip('/')))(u(raw)),9) if raw else None; known='@' not in raw and isinstance(at,tuple) and at[0] in ('http','https') and at[1]; raw and not known and (tell('DELIVERY_NEXUS_URL is not an address like https://packages.example:8443 without a login; it is not shown here, because it may hold a password'),sys.exit(78)); scheme,host,port,path=at or ('','',None,''); base=scheme+'://'+('['+host+']' if ':' in host else host)+(':'+str(port) if port else '')+path; repo=base+'/repository/pypi/'; tls=scheme=='https'; want=bool(raw) and not env.get('PIP_INDEX_URL'); keep=lambda s,q,a: a if a.status//100 in (4,5) else r.HTTPErrorProcessor.https_response(s,q,a); web=r.build_opener(type('Q',(r.HTTPErrorProcessor,),{'https_response':keep})); ask=lambda: [(a.status,a.read(2000)) for p in ('simple/six/','packages/six/1.17.0/six-1.17.0-py2.py3-none-any.whl') for a in [web.open(repo+p,timeout=3)]][1]; got=within(ask,6) if want and tls else None; code,body=got if isinstance(got,tuple) else (None,b''); root=getattr(got,'reason',None) or got; why='pip needs HTTPS or hashes' if not tls else 'nobody has accepted its licence' if 'end user license agreement' in body.decode(errors='replace').lower() else 'HTTP '+str(code) if code else 'no answer within 6 s' if got is None else str(root) if isinstance(root,OSError) else type(got).__name__; good=want and tls and code==200; want and not good and tell(base+' gives no Python package ('+why+'), so pip loads from the internet'); ours=dict(env,PIP_INDEX_URL=repo+'simple'); ours.get('SSL_CERT_FILE') and ours.setdefault('PIP_CERT',ours['SSL_CERT_FILE']); heard=[]; hear=lambda p: ([(sys.stderr.write(l),heard.append(l)) for l in p.stderr],p.wait())[1]; good and (hear(subprocess.Popen(cmd,env=ours,stderr=subprocess.PIPE,text=True,errors='replace'))==0 and sys.exit(0),'--require-hashes' in cmd and 'DO NOT MATCH THE HASHES' in ''.join(heard) and (tell(base+' gives other bytes than the checkout names, so pip does not run again. See what that server holds; with DELIVERY_NEXUS_URL= in front the packages come from the internet'),sys.exit(1)), tell('pip failed with the packages of '+base+' (its own words are above). It runs once more, from the internet')); os.name=='nt' and sys.exit(subprocess.call(cmd,env=env)); os.execvpe(cmd[0],cmd,env)" "$LAUNCH_PRODUCT" \
        "$REQ" "$LOCK" "$WRITES_LOCK" "$VENV" "$PIP" install -q --disable-pip-version-check || {
        _rc=$?
        [ "$_rc" -eq 10 ] || exit "$_rc"
        _how=.deps-hashed
    }
    if [ "$_how" = .deps-stamp ]; then
        touch "$VENV/.deps-stamp"
    else
        # The copy the install went by, not the lock as it is by now.
        mv -f "$VENV/.installing.lock" "$VENV/.deps-hashed"
    fi
    # The environment was just set up, so the kernel installs the Claude Code plugins of the
    # `claude` toolchain before it runs the command (si#525), unless the manifest says
    # `claude: { auto_install: false }` (si#583). Only here, not on every launch (+1.4 s,
    # measured), and never on the container route, where `claude` is on the host.
    export SIMPLON_PLUGIN_STEP=1
fi

export PYTHONPATH="$LAUNCH_ORCH_DIR${PYTHONPATH:+:$PYTHONPATH}"
export LAUNCH_PRODUCT LAUNCH_ROOT LAUNCH_ORCH_DIR LAUNCH_MODULE
# -u: unbuffered, so streamed output stays live and correctly ordered when piped
# (CI, nohup, tee).
exec "$PY" -u -m "$LAUNCH_MODULE" "$@"
