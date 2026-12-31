"""The time limits of the kernel's network-bound subprocess calls: one default per tool class (si#654).

A hung remote is a hung run, and a run that hangs is neither green nor red. These are the defaults a call
of that class gets when it does not say otherwise; a call that needs another limit passes its own
`timeout=` and says why next to it. `src/python/tests/test_network_limits.py` scans the kernel for a `run()` of one
of these classes that carries no `timeout=`, so a new one cannot join quietly.

Past its limit `run` stops the child and returns a Result with `timed_out`, whose `err` names the tool,
the operation and the limit (si#653, si#654).

WHAT THE NUMBERS ARE. Only `GH` rests on a measurement: it is the 60 s `adapters/gh.py` and
`adapters/tracker.py` already used, whose own note measured both of the tracker's calls well under 2 s.
The others are generous bounds chosen without one, so that a slow but working transfer is not cut off;
a measured run that needs more is the reason to change them.

AN UPLOAD'S LIMIT IS ITS SIZE'S (si#1446): `upload`, for `oras push`, `oras cp`, `docker push`, `ovsx publish` and the push of an image for
several platforms by `docker buildx bake`, which builds first and apart (si#1448). They had none, because
somebody is watching a transfer; in a release nobody is, and measured, a registry whose answer trickles held `oras push` and
`ovsx publish` for as long as it liked.
NONE ON SILENCE, though a stuck upload of a large file would end sooner by it. Measured (si#1448) through a proxy that lets 1 MB/s
through, with the output not a terminal: `docker push`, `oras push` and buildx, also with `--progress rawjson`, say when a
layer starts and when it is there, and nothing in between. So a healthy push of one large layer is as silent as a stuck one.
"""
from __future__ import annotations

#: The slowest line an upload is given time for, in bytes per second: half a megabit. Chosen, not measured.
SLOWEST_UPLOAD = 64 * 1024


def upload(size: int, start: float = 120.0) -> float:
    """The seconds an upload of `size` bytes may take as a whole, `start` of them for everything but the bytes: 500 MB get over two hours."""
    return start + size / SLOWEST_UPLOAD


#: git operations that talk to a remote. `gitops._git` gives each of them `GIT_REMOTE`. `submodule` is here
#: for `submodule update --init`, which clones (si#741); a local `submodule` subcommand under the same
#: generous bound loses nothing.
GIT_REMOTE_OPS = frozenset({"clone", "fetch", "ls-remote", "pull", "push", "submodule"})

#: A git operation against a remote: fetch, pull, push, ls-remote, submodule update.
GIT_REMOTE = 300.0

#: One `gh` call (an API request, not an upload).
GH = 60.0

#: One `oras` call that reads (a manifest, a tag list), not a push or a pull.
ORAS = 120.0

#: One registry login, `oras login` or `docker login` (si#773). Each client gives up on its own on a
#: registry that accepts and never answers - measured, docker after 25 s and oras after 67 s (its TLS
#: handshake timeout, retried) - but that is each client's business, and a registry that answers too
#: slowly to trip either would still hold the run. ORAS's bound, for the same unmeasured reason.
REGISTRY_LOGIN = 120.0

#: One `docker pull` of a product's image.
DOCKER_PULL = 900.0

#: firn turning a product's model into its manifest, at the start of every command of such a product (si#1333).
#: Measured under 1 s for the largest model there is; a start is waited for by a person, so far below DOCKER_PULL.
FIRN_START = 60.0

#: The pull of the firn image before a first start: 41 MB, 5 s measured. Waited for like the start itself.
FIRN_PULL = 300.0
