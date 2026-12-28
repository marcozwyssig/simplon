"""The environments listing command (netctl#1280, epic #1274 slice S6): a real Typer callback a
product's manifest points its `impl:` straight at.

Fully manifest-driven: the `cd: environments:` mapping, the `cd: default:` key and the `env_var:` key (the
name of the environment variable a product's own env-first CLI prefix publishes the active environment
into, e.g. netctl's `NETCTL_ENV`) are all read RAW through `simplon.manifest.context.current().manifest_data()`.
`env_var:` is what makes this fully manifest-driven rather than needing a second, product-owned registry
beside `context` just to learn which variable to read.

Deliberately does NOT validate backend names against a registry (`simplon.manifest.environments.parse_data`
does that, with the product's own valid-backends set). A listing has nothing to reject: an unknown
backend must fail loudly the moment a command tries to USE that environment, which is the product's own
env parsing, not a read-only listing. Importing the product's backend registry here just to print a
column would be exactly the product knowledge this module must not carry.
"""
from __future__ import annotations

import os
from collections.abc import Mapping

from simplon.manifest import context
from simplon.kernel import log
from simplon.manifest import environments as environments_mod


def _active(envs: dict, default: str, env_var: str) -> str:
    """The active environment name: the variable named by `env_var:` when it is set to a KNOWN
    environment, else `default:`. With `env_var:` absent from the manifest there is no variable to
    consult, so the default is the only sensible answer - not an error, since a listing must still work
    on a manifest that has not adopted the key yet."""
    if env_var:
        candidate = os.environ.get(env_var, "")
        if candidate in envs:
            return candidate
    return default


def _declared(data: dict) -> tuple[dict, str, str]:
    """The environments, the default and the `env_var:` the document declares, or a refusal naming the
    section. Handed the DOCUMENT, so the refusal census walks it (si#928)."""
    ctx = context.current()
    matrix = environments_mod.matrix_section(data)
    envs = matrix["environments"] or {}
    if not envs:
        raise ValueError(f"{ctx.manifest_path}: 'cd: environments' section is missing or empty")
    default = str(matrix["default"] or "").strip()
    if default not in envs:
        if several := environments_mod.one_of_its_sites(default, data):
            raise ValueError(f"{ctx.manifest_path}: 'cd: default': {several}")
        raise ValueError(f"{ctx.manifest_path}: 'cd: default' must name a declared environment, "
                         f"got '{default}'")
    return envs, default, str(data.get("env_var", "")).strip()


def _site(environment: str, own: Mapping) -> str:
    """Which keys a site states itself (si#1419), with the value where it is one word; the description stands beside it."""
    said = [f"{key} {value}" if isinstance(value, (str, int)) and key != "description" else str(key)
            for key, value in own.items()]
    return f"site of {environment}, states itself: {', '.join(said) or 'nothing'}"


def environments() -> int:
    """List the named environments declared in the manifest, marking the active one. Select an
    environment env-first: `<product> <env> <command>` (falls back to `default:` with none given)."""
    ctx = context.current()
    envs, default, env_var = _declared(ctx.manifest_data())

    sites = {full: (name, own) for name, held in environments_mod.sites(ctx.manifest_data()).items()
             for full, own in held.items()}

    active = _active(envs, default, env_var)
    log.info(f"environments (active: {active}; select env-first, e.g. `{ctx.name} <env> <command>`)")
    for name, spec in envs.items():
        spec = spec or {}
        mark = "*" if name == active else " "
        backend = str(spec.get("backend", ""))
        description = str(spec.get("description", ""))
        if name in sites:
            description = f"{description} ({_site(*sites[name])})".strip()
        print(f"  {mark} {name:<11} {backend:<9} {description}")
    # A listing has nothing to fail on once past the two validations above (both raise), so it is
    # always the green exit code - explicit `-> int` rather than an implicit `None` return, which is
    # what let the func-returns-value finding through at every call site that coerces this via `_rc`.
    return 0
