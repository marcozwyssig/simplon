"""A `kind: vsix` entry's `open_vsx:`: the one Open VSX server a release publishes to (si#1122, Marco 2026-12-12).

Without it, `release:open-vsx` publishes to open-vsx.org with OVSX_PAT. With it, to the server a literal `url:`
names, or the one the repository variable or secret `url_from:` names when the publish runs, with the token in the
secret `token_from:` names. Read at LOAD for every vsix entry (`check`), so a broken table is refused whether or
not a command publishes the entry yet. The names it reads are derived onto the launcher's list and the publish
command's keep-list (`variable_roles`, si#810's mechanism), so they reach the kernel's container on a machine of the
product's own without being repeated under `env: pass:`. Read again by the publish (`simplon.tasks.vsix`) and by the derived release
(`simplon.tasks.releasepipeline`), which gates its promotion job on `url_from:`.

LIBRARY BY INTENT, and pure. It also holds open-vsx.org's URL and the scheme rule (`scheme_fault`) the read-back
(`simplon.adapters.openvsx`) holds every fetch to: the adapter sits a layer above and imports both from here.
"""
from __future__ import annotations

import re
from collections.abc import Mapping
from typing import NamedTuple
from urllib.parse import urlsplit

from simplon.kernel import secrets

SECTION = "artifacts"
KIND = "vsix"
#: The entry's key and the three keys it takes.
KEY = "open_vsx"
URL, URL_FROM, TOKEN_FROM = "url", "url_from", "token_from"
#: The token `ovsx publish` reads, and open-vsx.org's when no `open_vsx:` names another server.
TOKEN_VAR = "OVSX_PAT"
#: The coordinate that publishes a vsix, and the port that binds the entry it publishes.
COORDINATE = "release:open-vsx"
PORT = "vsix"

#: open-vsx.org, where a vsix entry without `open_vsx:` publishes.
REGISTRY = "https://open-vsx.org"

_LOOPBACK = frozenset({"127.0.0.1", "::1", "localhost"})


def scheme_fault(url: str) -> str:
    """Why `url` may not be fetched, or "" when it may: https, or http to a loopback host (so tests can run against
    a real local server). The one rule for every URL the read-back fetches and for the registry a manifest or a
    variable names."""
    parts = urlsplit(url)
    if parts.scheme == "https" or (parts.scheme == "http" and parts.hostname in _LOOPBACK):
        return "" if parts.hostname else f"{url} names no host"
    return f"{url} needs https (http only to a loopback host)"


#: A variable or secret name, as GitHub and a POSIX shell both take one.
_VARIABLE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


class Registry(NamedTuple):
    """Where `release:open-vsx` publishes: a literal `url`, or the variable `url_from` the URL is read from at run
    time, and the secret `token` the publish token is read from. Exactly one of `url` and `url_from` is set."""

    url: str
    url_from: str
    token: str


#: The registry of an entry without `open_vsx:`: open-vsx.org, its token OVSX_PAT, and no `--registryUrl`.
OPEN_VSX = Registry(REGISTRY, "", TOKEN_VAR)


def registry_of(table: Mapping[str, object] | None, where: str) -> Registry:
    """The registry an `open_vsx:` table names (`OPEN_VSX` for None), or a refusal naming the key.

    `token_from:` is asked for whenever a server is named, so which secret goes to that server is said in the file
    and not inherited from open-vsx.org's OVSX_PAT; naming OVSX_PAT there explicitly is the product's to say. The URL
    is held to the read-back's rule (`scheme_fault`): https, or http to a loopback host."""
    if table is None:
        return OPEN_VSX
    shown = f"{where}: `{KEY}:`"
    unknown = sorted(set(table) - {URL, URL_FROM, TOKEN_FROM})
    if unknown:
        raise ValueError(f"{shown} takes `{URL}:` or `{URL_FROM}:`, and `{TOKEN_FROM}:`; "
                         f"{', '.join(f'`{key}:`' for key in unknown)} is none of them")
    url, url_from, token = (str(table.get(key) or "").strip() for key in (URL, URL_FROM, TOKEN_FROM))
    if url and url_from:
        raise ValueError(f"{shown} names the server twice, as `{URL}:` and as `{URL_FROM}:`, and a release "
                         f"publishes to one; keep one of them")
    if not url and not url_from:
        raise ValueError(f"{shown} names no server: give `{URL_FROM}:` the repository variable or secret the URL is "
                         f"read from, or `{URL}:` the URL, or take `{KEY}:` out to publish to open-vsx.org")
    for key, name in ((URL_FROM, url_from), (TOKEN_FROM, token)):
        if name and not _VARIABLE.fullmatch(name):
            raise ValueError(f"{shown} `{key}: {name}` is no variable name (letters, digits and `_`, not starting "
                             f"with a digit): it names the variable, never its value")
    if not token:
        raise ValueError(f"{shown} names a server and no `{TOKEN_FROM}:`: name the secret its publish token is read "
                         f"from explicitly ({TOKEN_VAR} too, if that is the one), so the file says which token goes "
                         f"to that server")
    if url and (fault := scheme_fault(url)):
        raise ValueError(f"{shown} `{URL}:` {fault}")
    return Registry(url, url_from, token)


def _vsix_entries(document: Mapping[str, object]) -> dict[str, Mapping[str, object]]:
    section = document.get(SECTION)
    if not isinstance(section, Mapping):
        return {}
    return {str(name): body for name, body in section.items()
            if isinstance(body, Mapping) and body.get("kind") == KIND}


def check(document: Mapping[str, object], source: str) -> None:
    """Every `kind: vsix` entry's `open_vsx:` names one server, or the load refuses naming the entry - whether or
    not a command publishes it yet. `artifactsection.check` has held the table's shape before this is asked."""
    for name, body in _vsix_entries(document).items():
        table = body.get(KEY)
        registry_of(table if isinstance(table, Mapping) else None, f"{source}: '{SECTION}.{name}'")


def declared(document: Mapping[str, object], name: str) -> Registry:
    """The registry of the vsix entry `name`; `OPEN_VSX` where `name` declares no vsix (the hand-off refuses that
    elsewhere)."""
    body = _vsix_entries(document).get(name)
    table = body.get(KEY) if body is not None else None
    return registry_of(table if isinstance(table, Mapping) else None, f"artifact '{name}'")


def published(consumes: Mapping[str, tuple[str, ...]], pinned: object) -> str:
    """The entry a `release:open-vsx` command publishes: the one its `vsix` port binds, else its `with: { name: }`."""
    bound = consumes.get(PORT, ())
    return bound[0] if bound else pinned if isinstance(pinned, str) else ""


def variable_roles(document: Mapping[str, object]) -> dict[str, str]:
    """si#1122 (Marco, 2026-12-13): the names `release:open-vsx` reads out of its environment that the manifest
    already declares - each vsix entry's `url_from:` (plain: a URL) and `token_from:` (secret) - each with its role.
    Derived onto the launcher's list and the publish command's keep-list the way si#810 derives `deploy:up`'s
    (`simplon.tasks.deploy.variable_roles`), so a product does not repeat them under `env: pass:`. Per command, not
    per command: every vsix entry that names a server counts, as every Portainer environment counts for a deploy.
    An entry without `open_vsx:` derives nothing: OVSX_PAT stays the command's `env: pass:`, as before."""
    roles: dict[str, str] = {}
    for name in _vsix_entries(document):
        registry = declared(document, name)
        if registry == OPEN_VSX:
            continue
        if registry.url_from:
            roles.setdefault(registry.url_from, secrets.PLAIN)
        roles[registry.token] = secrets.SECRET
    return roles
