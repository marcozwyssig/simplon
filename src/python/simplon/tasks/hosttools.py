"""`support install` - the host tooling the kernel itself cannot work without.

WHY A COMMAND WHEN THE GATES SELF-PROVISION. simplon.adapters.oras installs oras the moment a package operation
needs one, so a build never stops for it. That is the right behaviour mid-run and the wrong thing to
rely on when someone is SETTING UP a machine: an install that happens as a side effect of a build is an
install nobody chose, at the least convenient moment, over a network that may be the reason they are
building offline in the first place. This command is the same work, done deliberately and up front.

It provisions TOOLS, not credentials. A gh token without the package scopes fails a publish just as
hard as a missing oras, and the fix is `support git auth-scopes` - a different command, because one of
them touches a machine and the other opens a browser and asks a human to authorise something.
"""
from __future__ import annotations

import os
from typing import Callable

from simplon.kernel import log
from simplon.adapters import brew, gh, hostinstall, nodetool, oras, systempackages, uvtool
from simplon.manifest import context
from simplon.tasks import claudeplugins, firneditor, profiles

# The gates that need no declaration and raise rather than return an Outcome: only oras. The declared host
# toolchains (brew, gh, uv, node) run through `_host_gate` in `install`, in the order a fresh machine wants
# them. The gate is wrapped in a lambda
# rather than referenced directly, so the attribute is resolved when the command RUNS - a table of bound
# functions is a table a test cannot substitute and an operator cannot see through.
_GATES = (("oras", lambda: oras.ensure_oras(), oras.OrasError),)


def _claude_plugins(container: bool) -> bool:
    """The `claude` toolchain's gate (si#525): the product's effective plugin set, reported in its own
    words. OFF says nothing - a product that does not use Claude Code pays nothing, not even a line.
    False only for FAILED (or a missing executable the product's `claude.requires:` names, si#396);
    SKIPPED is not a failure, and neither is a default plugin skipped for a missing executable (si#582)."""
    outcome = claudeplugins.step(container=container)
    if outcome.state is not claudeplugins.State.OFF:
        claudeplugins.report(outcome)
    return claudeplugins._rc(outcome) == 0


def _declared() -> tuple[str, ...] | None:
    """The product's `toolchains:`, or None (already reported) when the list is broken."""
    try:
        ctx = context.current()
        return profiles.declared_toolchains(ctx.manifest_data(), source=str(ctx.manifest_path))
    except (ValueError, RuntimeError) as exc:  # RuntimeError: an unreadable manifest (context.py)
        log.error(str(exc))
        return None


def _extensions(declared: tuple[str, ...]) -> tuple[gh.Extension, ...] | None:
    """The product's `gh: extensions:` (si#630), or None (already reported) when the section is broken."""
    try:
        ctx = context.current()
        return gh.declared_extensions(ctx.manifest_data(), declared, source=str(ctx.manifest_path))
    except (ValueError, RuntimeError) as exc:  # RuntimeError: an unreadable manifest (context.py)
        log.error(str(exc))
        return None


def _system_packages() -> dict[str, tuple[systempackages.Package, ...]] | None:
    """The product's `system_packages:` (si#935), or None (already reported) when the section is broken."""
    try:
        ctx = context.current()
        return systempackages.declared(ctx.manifest_data(), source=str(ctx.manifest_path))
    except (ValueError, RuntimeError) as exc:  # RuntimeError: an unreadable manifest (context.py)
        log.error(str(exc))
        return None


def _node_version(declared: tuple[str, ...]) -> tuple[str | None, bool]:
    """The Node version `node:` declares (si#921) and whether the section could be read. A version of None
    with True is "node is not declared"; with False the section is broken and the reason is already said."""
    try:
        ctx = context.current()
        return nodetool.declared_version(ctx.manifest_data(), declared, source=str(ctx.manifest_path)), True
    except (ValueError, RuntimeError) as exc:  # RuntimeError: an unreadable manifest (context.py)
        log.error(str(exc))
        return None, False


def _host_gate(name: str, declared: tuple[str, ...],
               ensure: Callable[[], hostinstall.Outcome]) -> hostinstall.Outcome:
    """One host toolchain's gate (si#526): asked only when `name` is declared, reported in its own words.
    `hostinstall.rc` of it is 1 only for NO_ROUTE and FAILED; SKIPPED is not a failure."""
    outcome = ensure() if name in declared else hostinstall.Outcome(hostinstall.State.OFF)
    hostinstall.report(name, outcome)
    return outcome


def _gh_extensions(extensions: tuple[gh.Extension, ...], gate: hostinstall.Outcome) -> bool:
    """The declared gh extensions (si#630), each reported in its own words; nothing said when none is
    declared. Asked only when the gh gate left a gh that runs here. The skip is said, not swallowed, and it
    fails nothing of its own: a gate that failed has already failed the command, and a skipped gate (CI, the
    container route) is not a failure. False when any extension FAILED."""
    if not extensions:
        return True
    try:
        usable = (gate.state in (hostinstall.State.PRESENT, hostinstall.State.INSTALLED)
                  and hostinstall.runs("gh"))
    except hostinstall.NoAnswer as silent:
        # A gh that could not be asked is not "no gh here" (si#740): the extensions are not installed, red.
        log.error(f"gh extensions: gh could not be asked ({silent}); not installed: "
                  f"{', '.join(str(extension) for extension in extensions)}")
        return False
    if not usable:
        why = (gate.detail if gate.state is hostinstall.State.SKIPPED
               else f"the gh gate left no gh that runs here ({gate.state.value})")
        log.info(f"gh extensions skipped: {why}; not installed: "
                 f"{', '.join(str(extension) for extension in extensions)}")
        return True
    ok = True
    for extension, outcome in gh.ensure_extensions(extensions):
        hostinstall.report(f"gh extension {extension}", outcome)
        ok = ok and hostinstall.rc(outcome) == 0
    return ok


def install(firn_runtime: str = "", firn_editor: str = "") -> int:
    """Provision the host tooling the delivery kernel needs: Homebrew and gh when `toolchains:` names them,
    the system packages `system_packages:` declares (si#935), the gh extensions `gh:` declares, uv and Node
    (at the version `node:` declares) when `toolchains:` names them (si#921), oras always, the plugins of the
    `claude` toolchain, and with `firn` declared the firn editor (si#900: VS Code extension, language server
    runtime, workspace); idempotent. `firn_runtime` is `local` or `docker`, remembered per host; empty uses
    the remembered or default one. `firn_editor` is `code` or `none` (si#924), remembered the same way: `none`
    is a host without VS Code, where the extension and the workspace are skipped.

    Homebrew goes first, so that the system packages, oras and gh can install through it. Every gate is
    attempted even when an earlier one failed - a setup command that stops at the first problem hides the
    second one until the next run, and someone provisioning a machine wants the whole list now.
    """
    failed = []
    # si#710: the route, derived ONCE and handed to every gate. Inside the kernel container each gate saw
    # the image's own tools and provisioned the container, reporting it as the host.
    container = hostinstall.container_route(os.environ)
    declared = _declared()
    if declared is None:
        failed.append("toolchains")
        declared = ()
    extensions = _extensions(declared)
    if extensions is None:
        failed.append("gh extensions")
        extensions = ()
    # With `toolchains:` unreadable, a `node:` section would be refused as "not in toolchains:", a second
    # error that only follows from the first: the node read is skipped, and node is not asked below.
    node_version, node_readable = _node_version(declared) if "toolchains" not in failed else (None, True)
    if not node_readable:
        failed.append("node")
    if hostinstall.rc(_host_gate("brew", declared, lambda: brew.ensure(container=container))):
        failed.append("brew")
    packages = _system_packages()
    if packages is None:
        failed.append(systempackages.GATE)
    else:
        outcome = systempackages.ensure(packages, container=container)
        hostinstall.report(systempackages.GATE, outcome)
        if hostinstall.rc(outcome):
            failed.append(systempackages.GATE)
    for name, gate, failure_type in _GATES:
        try:
            gate()
            log.ok(f"{name} is available")
        except failure_type as failure:
            log.warn(f"{name}: {failure}")
            failed.append(name)
    gh_gate = _host_gate("gh", declared, lambda: gh.ensure(container=container))
    if hostinstall.rc(gh_gate):
        failed.append("gh")
    if not _gh_extensions(extensions, gh_gate):
        failed.append("gh extensions")
    if hostinstall.rc(_host_gate("uv", declared, lambda: uvtool.ensure(container=container))):
        failed.append("uv")
    if node_version is not None:
        version = node_version
        if hostinstall.rc(_host_gate("node", declared, lambda: nodetool.ensure(version, container=container))):
            failed.append("node")
    elif "node" in declared:
        # The section is broken (said above and already failed): there is no version to install.
        log.info("node skipped: `node:` could not be read, so there is no version to install")
    if not _claude_plugins(container):
        failed.append("Claude Code plugins")
    failed.extend(firneditor.editor(container, firn_runtime, declared, firn_editor))
    if failed:
        # si#923: the last gate's line may be green; the run says its own verdict last.
        log.error(f"support install: {len(failed)} gate(s) failed: {', '.join(failed)}")
    return 1 if failed else 0
