"""Pure CLI command taxonomy + env-gate decisions for a CI/CD-loop command layout. A product supplies its
GROUPS (group -> the command names it owns) and the subset of env-first groups; this engine answers whether
a token names a group or a flat command, whether it requires an env, and the env-gate verdict. Pure data +
decisions, no Typer, fully unit-testable.
"""
from __future__ import annotations

from collections.abc import Container, Iterable, Mapping
from dataclasses import dataclass, field


@dataclass(frozen=True)
class TaxonomyNode:
    """One node of the command tree: the commands it owns, its child groups, whether it is env-first, and
    the wording the manifest that declared it gave it.

    A node is addressed by its dotted PATH from the root (`support`, `support.git`). `env_first` marks the
    ROOT of an env-first subtree; every descendant inherits it (see group_requires_env), so the flag is
    declared once and never restated per node.

    `help` is the group's declared description (`help:` on the node). It was the one part of a group node
    the tree did not carry, which is how si#75 happened: every manifest could declare it, the loader
    validated it, and the two renderings synthesized a blurb from the group NAME instead - so eight
    declarations in the kernel's own catalogue alone were data nobody could ever read. Empty means "this
    node declared none", which is a real answer (`group_help` falls back), not a missing one.
    """
    name: str
    commands: tuple[str, ...] = ()
    groups: Mapping[str, "TaxonomyNode"] = field(default_factory=dict)
    env_first: bool = False
    help: str = ""


def flat_alias(group: str, name: str) -> str:
    """The hidden root shortcut of command `name` in group PATH `group` (si#1060): every segment of the path
    below the top-level group, then the name, joined with `-`.

    A member of a top-level group keeps its bare name (`test suite` -> `suite`), as it always has. A member
    of a subgroup carries the subgroup (`support claude md` -> `claude-md`, `support git commit` ->
    `git-commit`): the bare leaf (`md`, `plugins`, `editor`, `workflows`) is generic enough to collide with
    a product's own command, and the prefixed word is what the si#867 commands were called before they were
    nested. ONE COPY, because `simplon.cli.assemble`, `simplon.tasks.taskgen` and the generated reference
    have to agree on the word, and this taxonomy's own index has to resolve it for the env gate.
    """
    return "-".join((*group.split(".")[1:], name))


def check_no_shadowed_alias(taxonomy: "CommandTaxonomy") -> None:
    """Refuse a tree in which a command's hidden root shortcut is spelt like a top-level group (si#1060).

    Both would be registered on the root under one word, and Click keeps only one of them: the shortcut
    disappears, or the group does, with nothing said. A diagnosis rather than a rule about names: the tree
    as declared cannot be put on one command line. An AMBIGUOUS shortcut is no case of this - it is
    registered for neither owner - and neither is a collapsed group's member or a group-default group's
    NAMESAKE, which IS the top-level token rather than a second registration beside it. A group-default
    group's SIBLINGS are ordinary members: `build`'s `test` gets the root shortcut `test` like any other.
    """
    for word, owners in taxonomy.alias_owners.items():
        if len(owners) != 1 or word not in taxonomy.tree:
            continue
        group, name = owners[0]
        if taxonomy.is_flat_command_group(group) or (
                taxonomy.is_group_default_command(group) and name == group.rsplit(".", 1)[-1]):
            continue
        raise ValueError(
            f"command `{group.replace('.', ' ')} {name}` gets the hidden root shortcut `{word}`, which is also "
            f"a top-level group, so one would shadow the other on the command line: rename the command, its "
            f"group or the top-level group `{word}`")


def lost_shortcuts(taxonomy: "CommandTaxonomy") -> list[str]:
    """One warning per root shortcut that several commands spell, so none of them gets it (si#1060).

    Not a refusal: an ambiguous word failing as unknown is the long-standing rule (#519), and the commands
    stay reachable by their group path. But since si#1060 a subgroup's prefixed word can meet a command of
    that spelling elsewhere (a product's own `support claude-plugins` beside the kernel's `support claude
    plugins`), and a shortcut that worked yesterday would then vanish without a word. Only words a
    SUBGROUP's command takes part in are reported: `test all` beside `deploy all` has had no shortcut by
    design since #519, and repeating that would be noise rather than news. Said at GENERATE time only
    (`taskgen.render`): `cli.assemble` runs on every command, and a warning there would be on every run.
    """
    out: list[str] = []
    for word, owners in taxonomy.alias_owners.items():
        if len(owners) < 2 or all("." not in group for group, _ in owners):
            continue
        spelt = " and ".join(f"`{group.replace('.', ' ')} {name}`" for group, name in owners)
        both = "both" if len(owners) == 2 else "all"
        out.append(f"no root shortcut `{word}`: {spelt} {both} spell it, so none of them gets it - "
                   f"drop the duplicate placement, or type the command by its group path")
    return out


def group_paths(groups: Iterable[str], *, exclude: Container[str] = frozenset()) -> list[str]:
    """Every group that needs a sub-app, ANCESTORS FIRST, in declaration order.

    `groups:` names only the nodes that HOLD members, so a nested group's ancestors (`support` above
    `support.git`) can be declared in a `taxonomy:` block alone and still need a node of their own for
    their children to hang from. Order matters because a child is attached to its parent.

    ONE COPY, and it is here because three mechanisms have to produce the same tree from the same
    manifest: `simplon.cli.assemble` binds it to Typer at run time, `simplon.tasks.taskgen` writes it out as a
    generated module, and `simplon.tasks.completiongen` writes it out as a shell completion. Two of those
    carried a private copy of this loop and said so in their docstrings ("Mirrors taskgen._group_paths,
    which is what makes the two mechanisms produce the same tree"); a third copy is how that stops being
    true, so si#58 moved the loop rather than adding one.

    `exclude` drops a path both as an ENTRY and as an ANCESTOR - what `simplon.cli` needs for the groups
    a product registers from its generated module instead.
    """
    out: list[str] = []
    for group in groups:
        parts = group.split(".")
        for depth in range(1, len(parts) + 1):
            path = ".".join(parts[:depth])
            if path not in out and path not in exclude:
                out.append(path)
    return out


#: The two panels a listing is split into (si#1188): by purpose, not by environment. Everything that takes no
#: environment is a plain command; only a product with env-first groups gets the second panel, because only
#: there does a reader have to know that a command wants an environment token first.
COMMANDS_PANEL = "Commands"
ENV_PANEL = "Per environment"


def panel(env_first: bool) -> str:
    """The panel a group or a collapsed command is listed under. ONE COPY, for `simplon.cli.assemble` and the
    module `simplon.tasks.taskgen` generates, which have to list a command in the same place."""
    return ENV_PANEL if env_first else COMMANDS_PANEL


def group_help(group: str, product: str, *, env_first: bool, declared: str = "") -> str:
    """One group's `--help` text: what the group IS, then, for an env-first group, how it is addressed.

    ONE COPY, for the same reason `group_paths` above is one: `simplon.cli.assemble` binds it to Typer at
    run time and `simplon.tasks.taskgen` writes it into a generated module, and the two have to put the same
    string on screen. taskgen carried this loop privately and cli.py inlined a second spelling of it.

    THOSE TWO ARE NOT THE WHOLE AUDIENCE, and assuming they were is si#77. Four surfaces name a group:
    these two, the generated command reference, and the shell completion. The reference does not call this
    function - it writes its own addressing note and takes the DECLARATION alone - and the completion is a
    word list with no room for either half. The population is counted in
    `tests/test_group_blurb_surfaces.py`; a fifth surface has to appear there before it can appear anywhere.

    The first paragraph is the group's own description, `declared` - the `help:` the manifest wrote on the
    node - falling back to `"<label> commands"` when a node declared none. It is the line the parent's listing
    shows. The ADDRESSING hint is no decoration: it is the difference between `myctl deploy up` and `myctl
    prod deploy up`, and getting it wrong is a command that does not run. Since si#1188 it is the SECOND
    paragraph, so the group's own `--help` says it and the listing, which shows a help text's first paragraph
    only and puts the group under "Per environment", stays one line. An environment-agnostic group says
    nothing about environments at all: the suffix every such group carried until si#1188 told a reader what
    the panel title already said, on every line.

    A nested group is named by its OWN segment and addressed by its PATH: `support.git` reads "git
    commands" and is typed `<product> support git <cmd>`. Using the dotted path for either would put a
    string on screen that nobody can type (netctl#1444, plan 5).
    """
    label, addressed = group.rpartition(".")[2], group.replace(".", " ")
    own = declared or f"{label} commands"
    if not env_first:
        return own
    return f"{own}\n\nPer environment: `{product} <env> {addressed} <cmd>` (default dev)."


def merge_trees(catalogue: dict[str, TaxonomyNode],
                product: dict[str, TaxonomyNode]) -> dict[str, TaxonomyNode]:
    """Merge the platform catalogue's taxonomy with the product's own.

    Both arguments are SHAPE declarations - a `taxonomy:` block in one file each. A group declared in both
    is an error rather than a precedence rule: with a winner, a reader has to know which file won in order
    to predict the surface, and the shadowed declaration is invisible in the one that lost. With an error
    there is no winner to reason about, only a contradiction to fix - which is what lets the catalogue take
    the tree over one group at a time, leaving a half-migrated tree that works rather than one that
    silently disagrees with itself.

    What is NOT a contradiction, and never reaches here: a product's bare `groups:` key naming a group the
    catalogue shapes. That key carries the group's MEMBERS, and contributing members to a catalogue group
    is the entire point of the catalogue owning the loop (netctl#1444). The loader filters those out
    before merging; passing them in would have made "the platform owns the tree" unimplementable.
    """
    clashes = sorted(set(catalogue) & set(product))
    if clashes:
        raise ValueError(
            f"group(s) declared in BOTH the catalogue and the product manifest: {', '.join(clashes)}. "
            f"A group belongs to exactly one of them - remove it from the product manifest once the "
            f"catalogue owns it.")
    return {**catalogue, **product}


class CommandTaxonomy:
    """A CI/CD command taxonomy: which commands belong to which group, and which groups are env-first.

    Env-AGNOSTIC groups take no env; the env-first CD groups are invoked env-first (`<env> <group> <cmd>`).
    A command's GROUP - not a hand-maintained per-command set - decides whether it accepts an env.
    """

    def __init__(self, groups: dict[str, tuple[str, ...]], env_groups: frozenset[str]) -> None:
        self.groups = groups
        self.env_groups = env_groups
        # The DECLARED shape is flat (group -> commands), which is a tree of depth one. Building it here
        # rather than at every call site means the flat and the nested constructors share one engine.
        self.tree: dict[str, TaxonomyNode] = {
            name: TaxonomyNode(name=name, commands=tuple(cmds), env_first=name in env_groups)
            for name, cmds in groups.items()
        }
        self._index()

    @classmethod
    def from_tree(cls, tree: dict[str, TaxonomyNode]) -> "CommandTaxonomy":
        """Build a taxonomy from an already-nested tree (what a catalogue manifest declares).

        The flat constructor stays the product path until the catalogue exists; this is the nested one.
        Both end up holding the same `tree` attribute, so every method below is written once.
        """
        obj = cls.__new__(cls)
        obj.tree = tree
        obj.groups = {name: node.commands for name, node in tree.items()}
        obj.env_groups = frozenset(name for name, node in tree.items() if node.env_first)
        obj._index()
        return obj

    def resolve_path(self, path: str | None) -> TaxonomyNode | None:
        """The node a dotted path names (`support`, `support.git`), or None if no such node exists."""
        if not path:
            return None
        node: TaxonomyNode | None = None
        children: Mapping[str, TaxonomyNode] = self.tree
        for part in path.split("."):
            node = children.get(part)
            if node is None:
                return None
            children = node.groups
        return node

    def _index(self) -> None:
        """Index every leaf's ROOT WORD against EVERY group PATH that owns it, walking the whole tree.

        The root word is the leaf's `flat_alias`: its bare name in a top-level group, its subgroup path
        and name below that (si#1060: `support.git`'s `commit` is `git-commit`, so it no longer meets a
        top-level `commit`). A collapsed single-member group's member is registered on the root under its
        own name at any depth, so that name is its root word.

        multi-owner index: root word -> EVERY group that owns it, in declaration order. The same word
        may come from several groups (#519: `test all` next to `deploy all`); such a command is
        addressable only via its group token and has no flat form. The flat reverse index holds the
        UNAMBIGUOUS words only - an ambiguous one is deliberately absent, so resolve_group() treats it as
        unknown and a CLI knows not to register a flat alias for it.
        """
        owners: dict[str, tuple[str, ...]] = {}
        pairs: dict[str, tuple[tuple[str, str], ...]] = {}

        def walk(children: Mapping[str, TaxonomyNode], prefix: str) -> None:
            for name, node in children.items():
                here = f"{prefix}.{name}" if prefix else name
                collapsed = len(node.commands) == 1 and node.commands[0] == name
                for cmd in node.commands:
                    word = cmd if collapsed else flat_alias(here, cmd)
                    owners[word] = (*owners.get(word, ()), here)
                    pairs[word] = (*pairs.get(word, ()), (here, cmd))
                walk(node.groups, here)

        walk(self.tree, "")
        self.command_groups: dict[str, tuple[str, ...]] = owners
        self.command_group: dict[str, str] = {
            word: paths[0] for word, paths in owners.items() if len(paths) == 1
        }
        #: root word -> every (group path, command name) that spells it, for a message that names them
        self.alias_owners: dict[str, tuple[tuple[str, str], ...]] = pairs

    def is_ambiguous(self, word: str) -> bool:
        """True iff the root word (`flat_alias`) is owned by MORE than one group (so it has no flat form)."""
        return len(self.command_groups.get(word, ())) > 1

    def group_requires_env(self, group: str) -> bool:
        """True iff the group PATH is inside an env-first subtree.

        The flag is declared on the subtree ROOT and inherited by every descendant, so `deploy.rescue` is
        env-first because `deploy` is, without restating it. Walking down and returning at the first
        env-first ancestor is the whole rule.
        """
        # The path must EXIST before its ancestors are consulted. Walking and short-circuiting at the
        # first env-first ancestor would answer True for `deploy.nope`, gating a group that does not
        # exist - and an unknown token has to reach the "ok" verdict, never a backend gate.
        if self.resolve_path(group) is None:
            return False
        children: Mapping[str, TaxonomyNode] = self.tree
        for part in group.split("."):
            node = children[part]
            if node.env_first:
                return True
            children = node.groups
        return False

    def is_flat_command_group(self, group: str) -> bool:
        """True for a single-member group whose only command shares the group's name (e.g. `build`).

        Registering such a group as a sub-app AND its member as a same-named flat command is a name
        collision (the group wins), so a CLI collapses these to ONE visible flat top-level command. The
        group stays in the taxonomy as the single source of truth for the env-gate, so an agnostic flat
        command still rejects an explicit env exactly as a grouped one would."""
        node = self.resolve_path(group)
        if node is None:
            return False
        # Compare against the node's own SEGMENT, not the full path: `support.doctor` collapses when its
        # single member is `doctor`. Resolving by path rather than reading the top-level projection is
        # what makes this answer correct at depth > 1 instead of silently False.
        return len(node.commands) == 1 and node.commands[0] == group.rsplit(".", 1)[-1]

    def is_group_default_command(self, group: str) -> bool:
        """True for a MULTI-member group that ALSO contains a member whose name equals the group name.

        Such a group is a sub-app whose siblings are subcommands, but whose bare token (no subcommand)
        runs the namesake member as the group's DEFAULT action: `<product> build` runs the `build`
        member's pipeline, `<product> build diff` runs the `diff` sibling, and `<product> build --help`
        lists the siblings. It is the multi-member counterpart of is_flat_command_group (a single-member
        same-named group that collapses to ONE flat top-level command); the two are mutually exclusive.
        This preserves the bare group-token muscle memory when a group gains sibling commands."""
        node = self.resolve_path(group)
        if node is None:
            return False
        return len(node.commands) > 1 and group.rsplit(".", 1)[-1] in node.commands

    def resolve_group(self, token: str | None) -> str | None:
        """The group a leading command token belongs to: the token itself if it names a group, else the
        group of the flat command with that name, else None (unknown token, --help, internal)."""
        if token is None:
            return None
        if token in self.groups:
            return token
        return self.command_group.get(token)

    def env_verdict(self, token: str | None, env_explicit: bool) -> str:
        """The env-gate decision for a leading command token:
          - "reject-env":   an explicit env was given to an agnostic group -> error.
          - "gate-backend": an env-first CD group -> the caller must gate on the active backend.
          - "ok":           nothing to do (agnostic without env, unknown token, --help path).
        """
        group = self.resolve_group(token)
        if group is None:
            return "ok"
        if self.group_requires_env(group):
            return "gate-backend"
        if env_explicit:
            return "reject-env"
        return "ok"
