"""The launcher's drift check (si#690): `support launchers`, the same shape as `support completion`.

Measured by cleon-firn's session (2026-11-14): `cleon-firn.sh` / `.cmd` are rendered from
`simplon/templates/launch.{sh,cmd}.j2` with no product edits, and nothing checked that they still match
the template - `support completion` and `support github workflows` have a `--check`, the launcher had
none, and netctl carried its own guard test for the same question. The launchers are committed, so the
template and the file can disagree, and one command has to serve the pre-commit hook and the CI step.

NOT A SECOND RENDERER. What is compared is `bootstrap.launcher_bytes`, the bytes
`simplon init --launchers-only` writes, read off the same inputs: the block dir off the existing shell
launcher's `LAUNCH_ORCH_DIR` line, the names the manifest passes through, the python root's shape. A write
without `--check` is that command's `write_launchers`, reached through the launcher.

A KERNEL MECHANISM: the root and the product name arrive through `simplon.manifest.context.current()`.
"""
from __future__ import annotations

import difflib

from simplon.cli import bootstrap
from simplon.kernel import log
from simplon.manifest import context


def generate(check: bool = False) -> int:
    """Re-render the product's two launchers from the kernel's templates; `--check` reports drift, writes nothing.

    `--check` returns 1 when a launcher differs from what `simplon init --launchers-only` would render,
    with the diff, and ALSO when one is missing: a launcher nobody committed is drift, not nothing to check.
    A launcher the kernel cannot re-render (no `LAUNCH_ORCH_DIR` line to read the block dir off) is 1 with
    the reason, never 0.
    """
    ctx = context.current()
    typed = f"{context.launcher(ctx.name)} support launchers"
    try:
        orch_dir = bootstrap.launcher_orch_dir(ctx.name, ctx.root, None)
        if not check:
            for rel, what in bootstrap.write_launchers(ctx.name, ctx.root, orch_dir).items():
                log.ok(f"{rel} {what}" + (" - commit it" if what != "unchanged" else ""))
            return 0
        expected = bootstrap.launcher_bytes(ctx.name, ctx.root, orch_dir)
    except ValueError as exc:
        log.error(str(exc))
        return 1

    drifted = False
    for rel, want in expected.items():
        path = ctx.root / rel
        if not path.is_file():
            log.error(f"{rel} is missing - render it with `{typed}`")
            drifted = True
            continue
        have = path.read_bytes()
        if have == want:
            log.ok(f"{rel} agrees with the kernel's launcher template")
            continue
        drifted = True
        expected_ending = "CRLF" if want.count(b"\r\n") else "LF"
        if have.replace(b"\r\n", b"\n") == want.replace(b"\r\n", b"\n"):
            log.error(f"{rel} differs from the kernel's launcher template only in its line endings "
                      f"(it must carry {expected_ending}) - re-render it with `{typed}`")
            continue
        log.error(f"{rel} differs from the kernel's launcher template - re-render it with `{typed}`")
        print("".join(difflib.unified_diff(
            have.decode("utf-8", "replace").replace("\r\n", "\n").splitlines(keepends=True),
            want.decode("utf-8").replace("\r\n", "\n").splitlines(keepends=True),
            fromfile=f"{rel} (in the tree)", tofile=f"{rel} (rendered)")))
    return 1 if drifted else 0
