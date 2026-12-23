"""The entry point of a product that has no package of its own (si#671): `python -m simplon.cli.product`.

`simplon init` used to write `orchestrator/{__init__,__main__,cli,paths,environments}.py` into every product.
Read across the products, all it held was derivable: the name, the root, the environment variable, the
launcher's spelling and the backends the matrix names. So the kernel holds it once, and the launcher runs
this module when the product has no entry package.

WHAT THE LAUNCHER HANDS OVER IS THE INPUT. `LAUNCH_PRODUCT` and `LAUNCH_ROOT` say which product and where;
both launchers export them on every route. Nothing is guessed from the current directory: a run that was
not started by a launcher is told so.

A PRODUCT'S OWN CODE still arrives through the manifest: a `tasks:` body names `impl: "module:function"`,
and `cli.assemble` imports every such module before any command is dispatched. A product with a deployment
backend of its own therefore registers it in the module its `impl:` names, at module level:

    from simplon.adapters import backend
    backend.register({"local": LocalBackend()})

A product that needs more than that - its own alias map, commands outside the manifest, a gate before
dispatch - keeps its package, and its launcher keeps running it.
"""
from __future__ import annotations

import os
from pathlib import Path

import typer

from simplon import cli
from simplon.kernel import log
from simplon.kernel.product import StepFactoryContext
from simplon.manifest import context, environments
from simplon.tasks import launchers


def product_context() -> context.ProductContext:
    """The product the launcher named, registered as the process' context. Refuses, exit 1, when no launcher
    named one, and when the manifest is not at the root it named."""
    name, root = (os.environ.get(var, "").strip() for var in ("LAUNCH_PRODUCT", "LAUNCH_ROOT"))
    if not name or not root:
        log.die("simplon.cli.product runs a product from its launcher, which exports LAUNCH_PRODUCT and "
                "LAUNCH_ROOT; run `./<product>.sh` instead")
    try:
        return context.bootstrap(name, Path(root))
    except RuntimeError as exc:
        log.die(str(exc))


def refuse_an_entry_package_nobody_runs(name: str) -> None:
    """Exit 1 when the product HAS an entry package and its launcher was rendered to run this module. Going on
    would leave the package's aliases, gates and backends out of the run without a word."""
    block = os.environ.get("LAUNCH_ORCH_DIR", "").strip()
    package = launchers.entry_package(Path(block)) if block else None
    if package is not None:
        log.die(f"{package} is an entry point of {name}'s own, and {context.launcher(name)} does not run it: "
                f"it was rendered when there was none. Render it again with `simplon init {name} --dir . "
                f"--launchers-only`, or delete that package if the manifest is all {name} needs")


def app_for(ctx: context.ProductContext) -> typer.Typer:
    """The product's whole CLI, assembled from its manifest. The root help is derived from the name."""
    app = typer.Typer(add_completion=False, no_args_is_help=True,
                      help=f"Build, test, release, deploy and monitor {ctx.name}.")
    manifest = ctx.manifest()
    # for_module, not for_shim: a Windows host cannot start `<product>.sh`, and what the launcher prepared is
    # in this process' environment already
    cli.assemble(app, manifest, product=ctx.name, step_context=StepFactoryContext.for_module(
        ctx.name, launchers.KERNEL_ENTRY, manifest))
    return app


def main() -> None:
    ctx = product_context()
    refuse_an_entry_package_nobody_runs(ctx.name)
    app = app_for(ctx)
    provider = environments.Provider(launchers.env_var_name(ctx.name), shim=context.launcher(ctx.name),
                                     valid_backends=environments.declared_backends(ctx.manifest_data()))
    cli.main(app=app, context=ctx, environments=provider, aliases={})


if __name__ == "__main__":
    main()
