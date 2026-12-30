"""Product-agnostic command bodies the kernel ships (netctl#1286, netctl#1280, netctl#1469).

A command declares an `impl:` reference pointing straight at a callable in here whenever the body needs no
product knowledge: `simplon.tasks.claudeplugins:install_cmd` rather than a product module that only
forwards the call. A task exists only in a manifest's `groups:`, instantiating a command by name (`command:`,
optionally pinning a parameter with `with:`) - this module holds bodies, never a task of its own.
Product data reaches these callables through `simplon.manifest.context.current()` and the manifest, never through
an import of the product - the coupling flows product -> kernel, as everywhere else.

The callables are real Typer callbacks with their Option/Argument signatures intact, because that is what
the manifest engine resolves and what Typer introspects; a bare delegate would drop the flags.
"""
