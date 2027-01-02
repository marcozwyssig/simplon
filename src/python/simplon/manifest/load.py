"""Manifest-driven CLI assembly for the CI/CD orchestrator: a per-product YAML manifest is the ONE
declarative source for the command taxonomy (groups + env-gating), each command's implementation
reference ("module:function") and its help summary. A product ships the manifest + the command impls;
this engine reads the manifest and the product assembles its CLI from it - product-specifics become
DATA, not code, which dissolves the platform -> product coupling.

The manifest is ONE hierarchy (#729): `groups` maps each group to a group -> command -> spec TREE, so a
command's membership and its spec live together. The former separate flat `commands` map (and the dotted
group-scoped keys `test.all` / `deploy.all` it needed because `all` collides across groups in a flat
namespace) is gone - the collision is resolved by NESTING instead.

The engine is PURE and framework-free: it parses + validates the manifest (loudly, like
simplon.manifest.environments.parse_data), resolves an impl reference to the real callable, and builds the shared
CommandTaxonomy (the env-gate) from the manifest so that logic is reused, not copied. It deliberately
imports no CLI framework: registering Typer commands / sub-apps / help panels is the PRODUCT's job (the
engine must not bind to one CLI framework). "One source, two outputs": the same manifest assembles the
runtime CLI now and, in Phase 2, the CI workflows.

Parsing + validation run through the private Pydantic v2 models below (`_ManifestModel` and its spec
models). The PUBLIC surface is the `Manifest` NamedTuple and, since si#400 4d, each command as an object of
its kind's `simplon.model.work` class: `load()` converts the validated model into those before
returning, so no Pydantic type escapes. A command is a frozen dataclass, not a tuple: field access and
`dataclasses.replace` work, while the NamedTuple protocol `CommandSpec` had (unpacking, indexing,
`_replace`, `_asdict`) is gone with it, with no window - no measured consumer used it. The fail-loud
contract is unchanged - every rule violation is raised as a ValueError, and `load()` re-raises any Pydantic
ValidationError as a plain ValueError so a raw ValidationError never escapes.
"""
from __future__ import annotations

import json
import re
from collections.abc import Iterable, Mapping
from dataclasses import replace
from typing import TYPE_CHECKING, Any, Callable, NamedTuple, cast

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from simplon.manifest import (artifactsection, handoffs, launcherenv, merge, ports, runners, sources, testlevels, vsixregistry,
                              yamlkeys, yamlwords)
from simplon.model import work, workflowschema
from simplon.model.work import (AggregateTask, CiGate, CiMatrix, CiRelease, CiRunner, CiSection, CiVariant, Deploy,
                                EnvValue, ParamPresentation, ReleaseTask, Task, TaskBase, param_value)
from simplon.model.artifactschema import Port
from simplon.manifest.clitaxonomy import CommandTaxonomy, TaxonomyNode, flat_alias, merge_trees
from simplon.manifest import treeform
from simplon.kernel import moved
from simplon.kernel.plan import PlanNode

if not TYPE_CHECKING:      # a type checker would take every unknown name of this module for there
    def __getattr__(name: str) -> object:
        """The old name of a class products took from here fails and says the new one (si#1422)."""
        if f"manifest.load.{name}" in moved.GONE:
            raise moved.GoneError(moved.gone_message(f"simplon.manifest.load.{name}"))
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def _qualified(group: str, name: str) -> str:
    """Task `name` in `group` spelt by its group path (si#580): `build toolchain`, `support tasks generate`.

    WHY SPACES AND NOT DOTS. Every other place a product's manifest names a command by its path spells it
    the way the CLI types it - a workflow step's `command: support tasks generate` (`workflowgen.
    resolve_command`) and a release workflow's `release: release all` - so a `depends_on` entry does too.
    The dotted `build.toolchain` is the kernel's internal path (`Manifest.tasks` keys, error texts), and
    the colon is the catalogue's coordinate (`build:fetch`); a product writes neither to name a command."""
    return f"{group.replace('.', ' ')} {name}"


class Manifest(NamedTuple):
    """A parsed, validated product manifest, held as ONE hierarchy (#729): the command taxonomy (group ->
    its command names, and the subset of env-first groups) plus each command's spec, nested under its group.
    `groups` is the membership projection (each group's ordered command names) the shared CommandTaxonomy
    consumes, so `taxonomy()` builds the env-gate without duplicating its logic. `commands` is the nested
    spec tree (group -> command -> spec), so `spec_for(group, name)` resolves a member's spec by NESTING -
    the same name may live in several groups (#519: `test all` next to `deploy all`), each owner carrying its
    own spec, with no flat dotted keys.
    """
    groups: dict[str, tuple[str, ...]]
    env_groups: frozenset[str]
    tasks: dict[str, dict[str, TaskBase]]
    tree: dict[str, TaxonomyNode]
    # The groups a product assembles from its GENERATED module rather than reflectively (netctl#1444).
    # Migration state, and deliberately in the model: the diff of this list per wave is the ratchet, and
    # a group left out of it must be held back by a body that cannot be rendered (taskgen.unrenderable).
    # si#1059: `support tasks generate` no longer reads this list - the selection is derived
    # (`taskgen.selection`) - and warns that it is unread when one is written (option A). Retiring it with a
    # load diagnosis (option B) reopens once no reachable manifest carries `generate:`.
    generate: frozenset[str] = frozenset()
    # The area each phase group stands in (si#344): group -> "ci" / "cd". `support` and a product's own
    # groups are absent. Read off the merged tree, so it is the catalogue's statement and not a table.
    areas: dict[str, str] = {}
    # The `sources:` section as `simplon.manifest.sources` read it (si#873): a generated module confines its
    # commands when one declares a secret, because the launcher then forwards that secret.
    sources: tuple[sources.Source, ...] = ()
    # `ci: prepare:` (si#992): the command words every derived job not on a platform cell (si#1247) runs before its
    # leaves, in the order written, each one a command of the merged tree. Empty when unwritten, and then no
    # derived job prepares (si#1003).
    prepare: tuple[str, ...] = ()
    # `ci: main_queue:` (si#1075): one of `MAIN_QUEUES`, "" when unwritten, which is `each` (si#990).
    main_queue: str = ""
    # `ci: trigger:` (si#1058): one of `TRIGGERS`, "" when unwritten, which is `pull_request`.
    trigger: str = ""
    # `ci: take_over:` (si#1436): whether a push to the default branch takes over a green run for the same content.
    take_over: bool = False
    # si#1437: whether the product placed the docker probe itself, beside the kernel's own placement. Then every job on a
    # machine that outlives it starts with the probe; otherwise only one whose commands name an image.
    asks_for_the_probe: bool = False

    def area_of(self, group: str) -> str | None:
        """`ci` or `cd` for a phase group and everything nested under it; None for `support` and its
        subtree (si#344). Read off the merged tree, so it is the catalogue's statement and not a table."""
        return self.areas.get(group.split(".", 1)[0])

    def taxonomy(self) -> CommandTaxonomy:
        """The shared env-gate engine built from this manifest's tree (one env-gate, not a copy)."""
        return CommandTaxonomy.from_tree(self.tree)

    def spec_for(self, group: str, name: str) -> TaskBase:
        """The spec for a group member, resolved by nesting (`commands[group][name]`). load() guarantees
        membership IS the spec tree (every member of every group carries a spec), so this lookup cannot miss
        on a validated manifest."""
        return self.tasks[group][name]

    def _owner_of(self, word: str) -> tuple[str, str] | None:
        """The (group, name) a plan WORD names, or None. A word is a bare command name when exactly one group
        owns it, or the command's group path and name spelt as the CLI types them (si#580: `build toolchain`,
        `support tasks generate`) - see `_qualified`."""
        tokens = word.split()
        if len(tokens) > 1:
            group, name = ".".join(tokens[:-1]), tokens[-1]
            return (group, name) if name in self.tasks.get(group, {}) else None
        owners = [group for group, specs in self.tasks.items() if word in specs]
        return (owners[0], word) if len(owners) == 1 else None

    def spec_by_name(self, name: str) -> TaskBase | None:
        """The spec for a plan word: a BARE name exactly ONE group owns, or a group-qualified one (si#580,
        `build toolchain`) - else None: an absent name OR an ambiguous bare one owned by several groups
        (#519: `all`). This flat view resolves the entries of a `depends_on` plan (simplon.kernel.product
        maps each planned leaf through the product step factory); a caller that holds the group already
        uses spec_for(group, name)."""
        owner = self._owner_of(name)
        return self.tasks[owner[0]][owner[1]] if owner is not None else None

    def path_by_name(self, name: str) -> str | None:
        """The dotted `group.command` CLI path for a plan word (see `spec_by_name`), else None - an absent
        name OR an ambiguous bare one owned by several groups (#519: `all`). This is the exact-command
        identity the orchestrator renders as a step's section header (netctl#897), replacing the earlier
        name+help label vocabulary there."""
        owner = self._owner_of(name)
        return f"{owner[0]}.{owner[1]}" if owner is not None else None

    def word_for(self, group: str, name: str) -> str:
        """The plan word for command `name` in `group` (si#580): its bare name while exactly one group owns
        it - which is every plan word there was before si#580, so their plans, steps and generated workflows
        are unchanged - else the qualified spelling that tells it from the others."""
        owners = [owner for owner, specs in self.tasks.items() if name in specs]
        return name if len(owners) == 1 else _qualified(group, name)

    def argv_for(self, word: str) -> tuple[str, ...]:
        """The command-line words that run the command a plan word names (si#580), for a step factory.

        A bare word is its own flat CLI alias, as it always was. A qualified word names a command that has
        no flat alias - several groups own the name (`cli.assemble` registers none for it) - so it runs by
        the CLI's spelling of its group path: `build toolchain`, `support tasks generate`. Two shapes are
        not spelt that way, because the CLI does not register them under their group: a collapsed flat
        group's one member is a top-level command of its own name, and a group-default namesake is its
        group's bare token (`clitaxonomy.is_flat_command_group` / `is_group_default_command`).

        Since si#1060 a bare word is its flat alias only where the CLI registers that word: a SUBGROUP's
        command has the alias `git-commit`, not `commit`, and a top-level command whose own name a subgroup's
        alias also spells (simplon's `test manifest-model` beside `support manifest model`) has none at
        all. Both run by their group path too."""
        owner = self._owner_of(word)
        taxonomy = self.taxonomy()
        if owner is None or (" " not in word.strip() and flat_alias(*owner) == word
                             and not taxonomy.is_ambiguous(word)):
            return (word,)
        return self.cli_words(*owner)

    def cli_words(self, group: str, name: str) -> tuple[str, ...]:
        """The words the assembled CLI registers command `name` of `group` under, without a flat alias: its
        group path and name (`build toolchain`, `support tasks generate`), except the two shapes the CLI does
        not register under their group - a collapsed flat group's one member is a top-level command of its
        own name (`build`, not `build build`), and a group-default namesake is its group's bare token
        (`clitaxonomy.is_flat_command_group` / `is_group_default_command`). A derived workflow's run line is
        spelt in these words (si#1169)."""
        taxonomy = self.taxonomy()
        if taxonomy.is_flat_command_group(group):
            return (name,)
        if taxonomy.is_group_default_command(group) and name == group.rsplit(".", 1)[-1]:
            return tuple(group.split("."))
        return (*group.split("."), name)

    def root_spec_for(self, name: str, *, group: str | None = None) -> TaskBase:
        """The spec for a plan ROOT: `name` scoped to `group` when given (the #519 `test all` vs
        `deploy all` disambiguation), else resolved by bare name via `spec_by_name`. Raises the same
        ValueError `plan_for`, `plan_tree_for` and `run_command` each used to raise inline, from the one
        place that now owns the expression all three used to repeat."""
        spec = self.tasks.get(group, {}).get(name) if group is not None else self.spec_by_name(name)
        if spec is None:
            raise ValueError(f"no unambiguous command named '{name}' in the manifest")
        return spec

    def plan_for(self, name: str, *, group: str | None = None) -> tuple[str, ...]:
        """The execution plan for command `name` (#895): a post-order DFS over `depends_on`, so every
        transitive dependency is planned BEFORE its dependant; a `done` set dedups by plan word - one word
        per command (`word_for`), so by command - so a command
        reached along several paths (a diamond) appears exactly ONCE per top-level invocation; and a node
        is emitted only if it carries its own `impl` - an impl-less AGGREGATE contributes its leaves,
        never itself. A grey-set (DFS trail) cycle guard fails loudly, defensively: load() already
        rejects cyclic manifests, so a validated manifest never trips it here.

        `name` is a bare command name; `group` disambiguates a ROOT owned by several groups (#519:
        `test all` vs `deploy all`). Dependency ENTRIES are plan words: load() resolves each written entry
        to one command and stores that command's `word_for` (si#580), so they resolve via spec_by_name
        without a group, and two spellings of one command - `compile` and `build compile` - are one entry.
        A plan names each leaf by that word too: the bare name it always was, or for a name several groups
        own, its qualified spelling (`build toolchain`), which is what a step factory can still run. The
        ROOT keeps the name it was given, as before si#580: no dependency's word can equal it unless that
        dependency IS the root, and a plan that reaches its own root is a cycle load() has refused.

        Kept as an INDEPENDENT traversal rather than reimplemented in terms of `plan_tree_for` (e.g. via
        `PlanNode.leaves()`): it is the ORACLE the parity test checks `plan_tree_for` against, and
        reimplementing it in terms of the tree would turn that test into a tautology."""
        plan: list[str] = []
        done: set[str] = set()
        trail: list[str] = []   # the DFS path = the grey set, kept ordered for the cycle message

        def visit(cmd: str, spec: TaskBase) -> None:
            if cmd in done:
                return
            if cmd in trail:
                raise ValueError("dependency cycle: " + " -> ".join(trail[trail.index(cmd):] + [cmd]))
            trail.append(cmd)
            for dep in (spec.depends_on if isinstance(spec, (AggregateTask, Task)) else ()):
                dep_spec = self.spec_by_name(dep)
                if dep_spec is None:
                    raise ValueError(
                        f"task '{cmd}': dependency '{dep}' is not an unambiguous task in the manifest")
                visit(dep, dep_spec)
            trail.pop()
            done.add(cmd)
            if isinstance(spec, Task):
                plan.append(cmd)

        root_spec = self.root_spec_for(name, group=group)
        visit(self._root_word(name, group, root_spec), root_spec)
        return tuple(plan)

    def _root_word(self, name: str, group: str | None, spec: TaskBase) -> str:
        """The name a plan's ROOT goes by: the name it was given, unless it is a leaf that plans (si#1126) and
        so is a STEP of its own plan - a step is run by its plan word (`argv_for`), and a bare name several
        groups own runs nothing."""
        return self.word_for(group, name) if group is not None and isinstance(spec, Task) else name

    def _path_for(self, name: str, group: str | None = None) -> str:
        """The dotted `group.command` identity of a plan node: the explicit `group` when the caller
        disambiguated the root (the #519 `test all` vs `deploy all` shape, where `path_by_name` cannot
        decide), else the owner the plan word names (si#580: a qualified word names its own), else the
        bare name as a last resort."""
        if group is not None:
            return f"{group}.{name}"
        return self.path_by_name(name) or name

    def plan_tree_for(self, name: str, *, group: str | None = None) -> "PlanNode":
        """The execution plan for command `name` as a TREE (#1275): the structured view of `plan_for`.

        Same DFS, same dedup, same order. A `done` set means a command reached along several paths appears
        exactly ONCE, at its first occurrence, so the result is a spanning tree of the DAG rather than the
        DAG itself. An aggregate that contributes nothing (its whole subtree was already planned) is
        OMITTED rather than rendered as an empty node; the ROOT is always returned even then, because it is
        the pipeline's identity. A grey-set cycle guard fails loudly, defensively: `load()` already rejects
        cyclic manifests, so a validated manifest never trips it - exactly the stance `plan_for` takes.

        `leaves()` on the result yields `PlanNode`s whose names, in DFS order, are identical to
        `plan_for(name, group=group)`. The parity test pins that, and it is why `run_command` can build its
        steps from the tree without a second traversal.
        """
        done: set[str] = set()
        trail: list[str] = []   # the DFS path = the grey set, kept ordered for the cycle message

        def visit(cmd: str, spec: TaskBase, path: str) -> "PlanNode | None":
            if cmd in done:
                return None
            if cmd in trail:
                raise ValueError("dependency cycle: " + " -> ".join(trail[trail.index(cmd):] + [cmd]))
            trail.append(cmd)
            children: list[PlanNode] = []
            for dep in (spec.depends_on if isinstance(spec, (AggregateTask, Task)) else ()):
                dep_spec = self.spec_by_name(dep)
                if dep_spec is None:
                    raise ValueError(
                        f"task '{cmd}': dependency '{dep}' is not an unambiguous task in the manifest")
                child = visit(dep, dep_spec, self._path_for(dep))
                if child is not None:
                    children.append(child)
            trail.pop()
            done.add(cmd)
            if isinstance(spec, Task):
                return PlanNode(name=cmd, path=path, spec=spec, children=tuple(children))
            return PlanNode(name=cmd, path=path, spec=spec, children=tuple(children)) if children else None

        root_spec = self.root_spec_for(name, group=group)
        root_path = self._path_for(name, group)
        root = visit(self._root_word(name, group, root_spec), root_spec, root_path)
        # An aggregate always bottoms out at leaves in a validated manifest, so `visit` returning None for
        # the ROOT cannot happen; return the bare node rather than None so the caller's type never widens.
        return root if root is not None else PlanNode(name=name, path=root_path, spec=root_spec)


# --- internal Pydantic parse/validate layer ---------------------------------------------------------
# The manifest is PARSED and VALIDATED through these private Pydantic v2 models; `load()` then converts the
# validated model into the public NamedTuples above. Modelling it here (rather than an imperative wall of
# ValueError checks) keeps the schema declarative and the unknown-key tolerance explicit, while the public
# types stay unchanged. The scalar coercions reproduce the former loader exactly (`str(...).strip()`,
# `bool(...)`, `... or ()`). Rules whose error names a specific command are enforced in the
# manifest-level `@model_validator` so the message can carry that name (the tests assert on those strings).


class _ParamPresentationModel(BaseModel):
    """Parse/validate view of one `params:` entry. Unlike every other spec model here this FORBIDS extra
    keys rather than ignoring them: the whole point of the block is that it cannot express a signature,
    and a silently dropped `default:` would read to its author as if it had been honoured."""

    model_config = ConfigDict(extra="forbid")

    help: str | None = None
    short: str | None = None
    argument: bool = False
    metavar: str | None = None
    short_first: bool = False

    @model_validator(mode="after")
    def _short_first_needs_a_short_flag_to_order(self) -> "_ParamPresentationModel":
        # Ordering nothing is not a harmless no-op: it reads to its author as if the decls had been
        # reordered, and the rendered help would silently disagree with the manifest.
        if self.short_first and not self.short:
            raise ValueError("`short_first: true` needs a `short:` flag to put first")
        return self

    @model_validator(mode="after")
    def _a_positional_takes_no_short_flag(self) -> "_ParamPresentationModel":
        # A short flag IS a flag; a positional argument has none. Accepting both would render decls Click
        # ignores, so the manifest would claim something the command line does not do.
        if self.argument and self.short:
            raise ValueError("a parameter declared `argument: true` is positional and takes no `short:`")
        return self

    @field_validator("help", mode="before")
    @classmethod
    def _stripped_or_none(cls, value: object) -> str | None:
        return None if value is None else str(value).strip()

    @field_validator("short")
    @classmethod
    def _single_dashed_letter(cls, value: str | None) -> str | None:
        # Click accepts more than this, and renders some of it unrecognisably; `--dry-run` in the SHORT
        # slot would silently duplicate the long decl the generator derives from the parameter name.
        if value is not None and not re.fullmatch(r"-[A-Za-z]", value):
            raise ValueError(f"short flag {value!r} must be a single dash plus one letter, e.g. '-n'")
        return value


#: si#1451: the scopes of a run's token that have a `read`, as GitHub's workflow syntax lists them for `permissions:`
#: (docs.github.com, read on 2026-12-29). `id-token` and `copilot-requests` have a `write` alone.
TOKEN_SCOPES = ("actions", "artifact-metadata", "attestations", "checks", "code-quality", "contents", "deployments",
                "discussions", "issues", "packages", "pages", "pull-requests", "security-events", "statuses",
                "vulnerability-alerts")


class _TaskSpecModel(BaseModel):
    """Parse/validate view of one command declaration. Coerces the scalars exactly like the former loader
    and IGNORES unknown keys inside a spec. The non-empty-impl/help and 'module:function' rules live on the
    manifest model so their errors can name the owning group + command."""

    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    impl: str = ""
    help: str = ""
    with_: dict[str, object] = Field(default_factory=dict, alias="with")
    params: dict[str, _ParamPresentationModel] = Field(default_factory=dict)
    passthrough_args: bool = False
    depends_on: tuple[str, ...] = ()
    passes: tuple[str, ...] = ()
    stop_on_failure: bool = False
    parallel: bool = False
    keep_awake: bool = False
    hidden: bool = False
    unattended: bool | None = None
    publishes: bool | None = None
    after_all: bool = False
    before_all: bool = False
    advisory: bool = False
    # si#450: raw, validated in `_task`, where the task's path is known.
    level: object = None
    type: object = None
    token: str = ""
    # si#1451: raw, validated in `_task` (`_token_reads`), where the task's path is known.
    token_reads: object = None
    command: str = ""
    produces: dict[str, tuple[str, ...]] = Field(default_factory=dict)
    consumes: dict[str, tuple[str, ...]] = Field(default_factory=dict)
    # si#492: raw, validated in `_task` by `launcherenv.of_command`, where the command's path is known.
    env: object = None
    # si#858: raw, validated in `_task` (`_ci_skip`), where the command's path is known.
    ci: object = None

    @field_validator("impl", "help", mode="before")
    @classmethod
    def _stripped_str(cls, value: object) -> str:
        return str(value).strip()

    @field_validator("depends_on", "passes", mode="before")
    @classmethod
    def _str_tuple(cls, value: object) -> tuple[str, ...]:
        # A before-validator's input is raw YAML, so the shape has to be TESTED rather than assumed. The
        # test says out loud what the old bare comprehension only implied - and what a manifest that
        # writes `depends_on: 3` used to get was `TypeError: 'int' object is not iterable` from inside
        # pydantic, which names neither the key nor the file.
        if not value:
            return ()
        if not isinstance(value, Iterable):
            raise ValueError("'depends_on' and 'passes' must be a list of names")
        return tuple(str(dep) for dep in value)

    @field_validator("passthrough_args", "stop_on_failure", "parallel", "keep_awake", "hidden",
                     mode="before")
    @classmethod
    def _as_bool(cls, value: object) -> bool:
        return bool(value)

    @field_validator("unattended", mode="before")
    @classmethod
    def _tri_state(cls, value: object) -> bool | None:
        # Deliberately NOT `_as_bool`. That coercion is what makes a third state collapse into the
        # second: `bool(None)` is False, and an unset flag would then read as a command that must not
        # run in a pipeline - a verdict nobody gave. Anything that is not a written true or false is
        # refused here rather than coerced, because `unattended: maybe` has no reading either.
        if value is None:
            return None
        if not isinstance(value, bool):
            raise ValueError(
                f"'unattended' is true or false, got '{value}'. It says whether this command can run "
                f"with nobody watching, so a pipeline may run it unasked. Leaving the key out is the "
                f"third answer - nobody has said - and a derived pipeline names the command rather "
                f"than guessing on its behalf")
        return value

    @field_validator("publishes", mode="before")
    @classmethod
    def _strict_bool(cls, value: object) -> bool | None:
        # si#490: strict for `_tri_state`'s reason. A quoted "true" that coerced would be a publish a dry run
        # skips by accident, and a quoted "false" one it runs by accident; neither has a reading. None is "not said",
        # which a release per platform tells from a written false (si#1286, `Task.publishes_said`).
        if value is None:
            return None
        if not isinstance(value, bool):
            raise ValueError(
                f"'publishes' is true or false, got '{value}'. It says whether this command's act cannot be "
                f"taken back, so a derived release's dry run skips it")
        return value

    @field_validator("after_all", mode="before")
    @classmethod
    def _strict_after_all(cls, value: object) -> bool:
        # si#858: strict for `_strict_bool`'s reason. A quoted "false" that coerced would be a report that
        # runs only when everything before it passed, which is the one time nobody reads it.
        if value is None:
            return False
        if not isinstance(value, bool):
            raise ValueError(
                f"'after_all' is true or false, got '{value}'. It says whether this command waits for every "
                f"other leaf of its CI job and runs whatever they did")
        return value

    @field_validator("before_all", mode="before")
    @classmethod
    def _strict_before_all(cls, value: object) -> bool:
        # si#1113: strict for `_strict_after_all`'s reason. A quoted "false" that coerced would run a teardown at the
        # start of every job, where it destroys what the job is about to use.
        if value is None:
            return False
        if not isinstance(value, bool):
            raise ValueError(
                f"'before_all' is true or false, got '{value}'. It says whether a derived CI job also runs this "
                f"command first, ahead of every other leaf, with its red tolerated")
        return value

    @field_validator("advisory", mode="before")
    @classmethod
    def _strict_advisory(cls, value: object) -> bool:
        # si#1248: strict for `_strict_after_all`'s reason. A quoted "false" that coerced would tolerate the red of a
        # leaf whose verdict was meant to decide the run.
        if value is None:
            return False
        if not isinstance(value, bool):
            raise ValueError(
                f"'advisory' is true or false, got '{value}'. It says whether a derived CI job runs this command, "
                f"reports its verdict and does not depend on it")
        return value

    @field_validator("token", mode="before")
    @classmethod
    def _issuer(cls, value: object) -> str:
        # si#490: `github` hands a derived workflow's step the run's own GITHUB_TOKEN. si#534: `app` mints a
        # GitHub App token for the one repository the leaf's `repository` names, or (si#1026) for every
        # repository of the `owner` it names instead.
        if value is None or value == "":
            return ""
        if value not in ("github", "app"):
            raise ValueError(
                f"'token' is github, app or absent, got '{value}'. `github` says this command's body "
                f"authenticates to GitHub, so a derived release hands its step the run's GITHUB_TOKEN; `app` "
                f"mints a GitHub App token for the one repository the leaf's `repository` names, or for every "
                f"repository of the `owner` it names; any other "
                f"secret goes in the workflow's own `env:`")
        return str(value)


class _ManifestModel(BaseModel):
    """Parse/validate view of the whole manifest. Unknown TOP-LEVEL sections (product, a product's own
    build data, ...) are IGNORED, exactly as the former loader read only
    the taxonomy sections. The ONE exception is the REMOVED `composites` section (netctl#898): a leftover
    `composites:` key is rejected LOUDLY (never silently dropped by the extra-ignore tolerance), pointing
    the manifest author at `depends_on`. `groups` is the ONE command tree (group -> command -> spec, #729);
    the former separate flat `commands` map and its dotted group-scoped keys are gone - NESTING resolves a
    name owned by several groups. The validation rules run here (rule 1 groups non-empty; rule 2, the
    `env_groups` subset, went with the key in the si#344 cut; rule 3 every spec has a non-empty help plus
    impl, depends_on or both (si#1126); rule 4 every `depends_on` entry names ONE known command (#895), bare or by its
    group path (si#580);
    rule 5 the dependency graph is acyclic (#895); rule 6 two aggregates in ONE plan agree on
    `stop_on_failure` over a dependency they both declare (netctl#1319)), each raised as a ValueError so
    `load()` surfaces the same clean message the imperative loader did."""

    model_config = ConfigDict(extra="ignore")

    groups: dict[str, dict[str, _TaskSpecModel]] = {}
    generate: tuple[str, ...] = ()

    @model_validator(mode="before")
    @classmethod
    def _reject_removed_composites(cls, data: object) -> object:
        # The composites concept was REMOVED (netctl#898, subsumed by depends_on). A leftover `composites:`
        # key must fail loudly here - silently dropping it via extra="ignore" would turn a still-declared
        # pipeline into dead data. Every other unknown top-level key stays ignored (backward compatible).
        if isinstance(data, dict) and "composites" in data:
            raise ValueError(
                "manifest declares 'composites', which has been removed: declare an impl-less "
                "aggregate command with 'depends_on' instead (netctl#898)")
        return data

    @field_validator("groups", mode="before")
    @classmethod
    def _coerce_groups(cls, value: object) -> dict:
        # group name -> {command name -> spec body}, str-coerced. A null/absent member map becomes an empty
        # group; a null spec body becomes an empty mapping so the sub-model defaults apply (then the
        # missing-impl rule below names it). Ordered: dict insertion order is the member order.
        #
        # Both levels are CHECKED, for the same reason `_str_tuple` above checks its own: this is raw YAML,
        # and a scalar where a mapping belongs used to surface as an AttributeError on `.items()` with no
        # mention of which group was malformed.
        if not value:
            return {}
        if not isinstance(value, Mapping):
            raise ValueError("'groups' must be a mapping of group name -> commands")
        out: dict[str, dict[str, object]] = {}
        for group, members in value.items():
            if members and not isinstance(members, Mapping):
                raise ValueError(f"group '{group}' must be a mapping of command name -> spec")
            out[str(group)] = {str(name): (spec or {})
                               for name, spec in (members or {}).items()}
        return out

    taxonomy: dict[str, dict] = {}

    @model_validator(mode="after")
    def _validate_taxonomy(self) -> "_ManifestModel":
        # rule 1: `groups` - the loader's own member map, built from `ci:` / `cd:` / `support:` - maps
        # each placed group to its ordered command tree (the ONE membership + spec source). Empty only
        # where nothing placed a command; with a catalogue `support:` always has some, so this is the
        # catalogue-less load's refusal.
        if not self.groups:
            raise ValueError("manifest declares no commands under ci:, cd: or support:")

        # rule 2 was `env_groups:` naming a declared top-level group. The key went in the si#344 cut,
        # refused by name before this model is ever built (`treeform.check_no_pre_si344_form`).

        # rule 3: every command spec declares a non-empty `help`, plus a well-formed "module:function"
        # `impl` (a leaf), a non-empty `depends_on` (an impl-less aggregate, #895), or both (si#1126: a leaf
        # that plans its dependencies first; the v1 lock that refused the pair is gone, and a planned step
        # runs such a leaf alone - `simplon.kernel.product.PLANNED`). The error names the owning group +
        # command.
        for group, members in self.groups.items():
            for name, spec in members.items():
                # A passthrough command forwards trailing args to ONE underlying tool; an aggregate's plan
                # runs each leaf as its own subprocess, so there is no single forwarding target (#896).
                if spec.depends_on and spec.passthrough_args:
                    raise ValueError(
                        f"task '{group}.{name}': passthrough_args cannot combine with depends_on")
                # stop_on_failure scopes to the SUBTREE of the command that declares it (netctl#1317), and
                # a leaf's subtree is the leaf: by the time it has failed there is nothing left below it to
                # skip. Someone writing it on `up-preflight` to stop the bring-up would get a clean load and
                # no effect whatsoever, which is the same trap keep_awake and hidden are rejected for.
                if spec.stop_on_failure and not spec.depends_on:
                    raise ValueError(
                        f"task '{group}.{name}': stop_on_failure applies to an aggregate "
                        f"(depends_on); on a leaf it would scope to that leaf alone and skip nothing - "
                        f"declare it on the aggregate whose remaining steps should be skipped")
                # `parallel` says a command's DEPENDENCIES need not wait for each other (si#147), so a
                # command with no dependencies has nothing to run side by side and the flag would do
                # nothing where it is written - the same trap stop_on_failure above and keep_awake below
                # are rejected for.
                if spec.parallel and not spec.depends_on:
                    raise ValueError(
                        f"task '{group}.{name}': parallel applies to an aggregate (depends_on); a "
                        f"leaf has no dependencies to run side by side - declare it on the aggregate "
                        f"whose dependencies may share a machine")
                # `passes` hands the aggregate's own option to the leaves it PLANS (si#433); a leaf plans
                # nothing, so the key would be inert where it is written - parallel's trap above.
                if spec.passes and not spec.depends_on:
                    raise ValueError(
                        f"task '{group}.{name}': passes applies to an aggregate (depends_on); a "
                        f"leaf plans no other task to pass a value to - a leaf takes the value "
                        f"on its own command line")
                # si#1248: `advisory` makes a derived job's STEP for this leaf tolerated; an aggregate has no step of
                # its own, so the key would do nothing where it is written - parallel's trap above - while it reads
                # as "this whole run decides nothing" (the job-level form Marco rejected, A3).
                if spec.advisory and spec.depends_on and not (spec.impl or spec.command):
                    raise ValueError(
                        f"task '{group}.{name}': advisory applies to a leaf, whose step a derived job runs; an "
                        f"aggregate has no step of its own, so it would make nothing advisory - write `advisory: "
                        f"true` on each leaf whose verdict the run should not depend on")
                # si#1248: `before_all` already tolerates the leaf's red, ahead of every other leaf; `advisory` beside
                # it would say a second, different thing about the same step (where it runs, and what it reports).
                if spec.advisory and spec.before_all:
                    raise ValueError(
                        f"task '{group}.{name}': advisory and before_all together - a `before_all` leaf already "
                        f"runs first with its red tolerated, and an advisory one runs where it stands and reports "
                        f"its verdict; keep the one you mean")
                # keep_awake is honoured by `run_command`, which only ever runs an aggregate's PLAN. The
                # CLI binds a leaf straight to its impl, so the flag there would be silently ignored -
                # and a flag that does nothing where it is written is worse than no flag (netctl#1238).
                if spec.keep_awake and not spec.depends_on:
                    raise ValueError(
                        f"task '{group}.{name}': keep_awake applies to an aggregate's plan "
                        f"(depends_on); a leaf's own impl arms it itself")
                # A NESTED group-default group does not assemble, and si#60 is the decision to SAY so
                # rather than build it. The seam: `clitaxonomy.is_group_default_command` compares a
                # group's LEAF (`git` in `support.git`), and `cli.assemble` then asks
                # `mf.spec_for(group, group)` with the DOTTED PATH - which the manifest does not carry,
                # because membership is keyed by the member's own name. Measured on this kernel: a
                # manifest declaring `support.git` with a `git` member and one sibling comes back
                # `KeyError: 'support.git'` from `assemble`, i.e. a stacktrace where a diagnosis belongs.
                #
                # The CAPABILITY is deliberately not built (si#60): no reachable manifest declares such a
                # group - measured 2026-09-08 over this kernel's own and the five then in `surface.CONSUMERS`,
                # zero of six - so what a product needs is to be told where the floor is, not a feature
                # nobody asked for. `completiongen` mirrors today's behaviour for the same reason and
                # says so at its own group-default line.
                #
                # This is DIAGNOSIS in the census's sense: the refused manifest produced no working
                # product, it produced a KeyError. The condition is the group-default one, written
                # against the LEAF - which is also why the `hidden` rule below never fired for a nested
                # group, and why it now cannot need to: the nested case no longer exists.
                if "." in group and name == group.rsplit(".", 1)[-1] and len(members) > 1:
                    raise ValueError(
                        f"task '{group}.{name}': a NESTED group cannot have a group-default namesake "
                        f"member. `{group}` is nested and its member '{name}' repeats the group's last "
                        f"segment, which would make it the sub-app's default action - and this kernel "
                        f"cannot assemble that: the taxonomy matches on the segment '{name}' while the "
                        f"assembly looks the spec up under the full path '{group}', which no manifest "
                        f"carries. Rename the member, or move the group to the top level where the two "
                        f"names are the same string (si#60)")
                # hidden (netctl#1277) is honoured by simplon.cli.assemble, which threads it onto a
                # command's GROUP registration. A group-default group's NAMESAKE member (#592 D4: the
                # member whose name equals its multi-member group's name) never reaches that registration
                # at all - it is bound as the sub-app's default callback, never a listed subcommand or a
                # separate flat command - so hidden there would do nothing, the same reasoning that rejects
                # keep_awake on a leaf above. Top-level only, now that the refusal above has removed the
                # nested case this condition could never have matched anyway.
                if spec.hidden and name == group and len(members) > 1:
                    raise ValueError(
                        f"task '{group}.{name}': hidden has no effect on a group-default namesake "
                        f"member (it is the sub-app's default action, never a listed command); "
                        f"hidden a sibling instead")
                if not spec.impl and not spec.depends_on:
                    raise ValueError(f"task '{group}.{name}': missing impl")
                if spec.impl:
                    work._split_impl(spec.impl, f"task '{group}.{name}'")   # validates the "module:function" shape
                if not spec.help:
                    raise ValueError(f"task '{group}.{name}': missing help")

        # rule 4 (#895, si#580): every `depends_on` entry names ONE known command, and is stored as that
        # command's plan word (`Manifest.word_for`). A bare entry names the command when exactly one group
        # owns the name; a name owned by SEVERAL groups cannot be depended on bare, and the refusal names
        # the qualified spellings that can (si#580: firn's `build toolchain` beside the kernel-placed
        # `support toolchain`). A qualified entry - the group path and the name, spelt as the CLI types
        # them (`_qualified`) - names its command whoever else owns the name. A typo of either kind fails
        # loudly here, not deep in the runner. Storing the WORD rather than what was written is what makes
        # `compile` and `build compile` one command to the planners' dedup, the cycle walk below and every
        # plan-entry lookup after load; on a manifest written before si#580 the word IS what was written.
        owners_by_name: dict[str, list[str]] = {}
        for group, members in self.groups.items():
            for name in members:
                owners_by_name.setdefault(name, []).append(group)

        def word_for(group: str, name: str) -> str:
            return name if len(owners_by_name[name]) == 1 else _qualified(group, name)

        path_of = {word_for(group, name): f"{group}.{name}"
                   for group, members in self.groups.items() for name in members}
        for group, members in self.groups.items():
            for name, spec in members.items():
                words: list[str] = []
                for dep in spec.depends_on:
                    tokens = dep.split()
                    if len(tokens) > 1:
                        owner, member = ".".join(tokens[:-1]), tokens[-1]
                        held = self.groups.get(owner)
                        if held is None or member not in held:
                            where = (f"group '{owner}' holds: {', '.join(sorted(held))}" if held is not None
                                     else f"the manifest has no group '{owner}'")
                            raise ValueError(
                                f"task '{group}.{name}': dependency '{dep}' names no task - {where}")
                        words.append(word_for(owner, member))
                        continue
                    owners = owners_by_name.get(dep, [])
                    if not owners:
                        raise ValueError(
                            f"task '{group}.{name}': dependency '{dep}' is not a task in the manifest")
                    if len(owners) > 1:
                        spellings = " or ".join(f"'{_qualified(owner, dep)}'" for owner in sorted(owners))
                        raise ValueError(
                            f"task '{group}.{name}': dependency '{dep}' is ambiguous "
                            f"(owned by groups {sorted(owners)}) - name the one you mean by its group: "
                            f"{spellings}")
                    words.append(dep)
                spec.depends_on = tuple(words)

        # rule 5 (#895): the depends_on graph is ACYCLIC - a 3-colour DFS (white = unvisited, grey = on
        # the current path, black = done) over the graph of plan words. Rule 4 has just made every entry
        # one command's word, so every command is a node under its word - an ambiguous name under each of
        # its qualified spellings (si#580), which is what lets a cycle through `test all` -> `deploy all`
        # be seen at all.
        deps_by_name = {word_for(group, name): spec.depends_on
                        for group, members in self.groups.items() for name, spec in members.items()}
        done: set[str] = set()

        def walk(cmd: str, trail: list[str]) -> None:
            if cmd in done:
                return
            if cmd in trail:
                raise ValueError("dependency cycle: " + " -> ".join(trail[trail.index(cmd):] + [cmd]))
            trail.append(cmd)
            for dep in deps_by_name.get(cmd, ()):
                walk(dep, trail)
            trail.pop()
            done.add(cmd)

        for name in deps_by_name:
            walk(name, [])

        # rule 6 (netctl#1319): two aggregates that ONE plan reaches must not disagree on stop_on_failure
        # over a dependency they BOTH declare. `plan_tree_for` is a DFS SPANNING tree, so such a dependency
        # is planned under whichever aggregate the traversal reaches first and deduplicated under the
        # other; the loser is then not on that leaf's chain at all and `abort_after` never consults its
        # flag - it said "stop on failure", its own dependency died, and the subtree it guards ran anyway.
        # The comparison is between the two DIRECT declarers' OWN flags, and that is the exact extent of
        # what the guard catches. Two things it deliberately does not: a relocation between declarers that
        # AGREE still narrows the abort scope to whichever of them carries the dependency, and a declarer
        # whose flag is false under a `true` ANCESTOR has an effective policy the guard never compares, so
        # the same contradiction reappears one level up. Extending it to effective policy is not a bigger
        # check but a different one - a declarer's outermost true ancestor differs per entry point, so the
        # comparison would become per plan AND per declarer - which is the declaration-graph scoping this
        # ticket defers, not this guard. `steps.abort_after` states the surviving shapes in the same terms.
        #
        # "Within one plan" is the whole substance of the rule. Two aggregates share a plan exactly when
        # some command's plan reaches both, which is equivalent to sharing an ENTRY POINT (a command no
        # other command depends on): every common ancestor has an entry-point ancestor of its own, and in
        # an acyclic graph - rule 5 above has just proven this one is - every node has at least one. Naming
        # that entry point is also the actionable half of the message, because it is a plan a human really
        # invokes. Aggregates under DIFFERENT entry points keep their differing policy, which is the case a
        # manifest-wide rule would have got wrong: netctl's `deploy bringup` (a strict chain) and its two
        # `all` collections disagree over five shared commands today, correctly, and must keep loading.
        #
        # Cost: the reverse walk runs only for a dependency whose declarers already disagree, so a manifest
        # with no such dependency pays one pass to build the maps. Measured on netctl's manifest (71
        # commands, 47 dependency edges, 5 disagreeing dependencies, 0 rejections): ~5 us per load, against
        # ~47 us for the alternative of planning every command as a root.
        declarers: dict[str, list[tuple[str, bool]]] = {}
        parents_by_path: dict[str, set[str]] = {}
        for group, members in self.groups.items():
            for name, spec in members.items():
                path = f"{group}.{name}"
                for dep in spec.depends_on:
                    # rule 4 has passed, so `dep` is one command's plan word and its dotted path is exact.
                    declarers.setdefault(dep, []).append((path, spec.stop_on_failure))
                    parents_by_path.setdefault(path_of[dep], set()).add(path)

        entry_points: dict[str, frozenset[str]] = {}

        def plans_reaching(path: str) -> frozenset[str]:
            """The plans that contain `path`: the ancestors it has that nothing depends on, memoised.

            `path` ITSELF is in the result when nothing depends on it - a plan contains its own root, and
            that is what makes the declarer-is-the-entry-point case (one declarer sitting above the other)
            come out as a collision rather than as two disjoint sets."""
            if path not in entry_points:
                roots: set[str] = set()
                seen, stack = {path}, [path]
                while stack:
                    node = stack.pop()
                    parents = parents_by_path.get(node, ())
                    if not parents:
                        roots.add(node)
                    for parent in parents:
                        if parent not in seen:
                            seen.add(parent)
                            stack.append(parent)
                entry_points[path] = frozenset(roots)
            return entry_points[path]

        for dep in sorted(declarers):
            declared_by = declarers[dep]
            for index, (first, first_stops) in enumerate(declared_by):
                for second, second_stops in declared_by[index + 1:]:
                    if first_stops == second_stops:
                        continue
                    shared = plans_reaching(first) & plans_reaching(second)
                    if shared:
                        raise ValueError(
                            f"aggregates '{first}' and '{second}' both declare dependency '{dep}' but "
                            f"disagree on stop_on_failure, and plan '{sorted(shared)[0]}' reaches both: "
                            f"the plan tree is a spanning tree, so '{dep}' is planned under ONE of them "
                            f"and the other's stop_on_failure never fires for its own dependency - give "
                            f"both aggregates the same stop_on_failure (netctl#1319)")

        return self


def _validation_message(error: ValidationError) -> str:
    """Reduce a Pydantic ValidationError to the single human message the former hand-rolled loader raised.

    A rule violation surfaces as a `value_error` whose ctx carries the original ValueError, so its message
    is returned verbatim (the tests assert on those exact strings). A pure shape/type error (a malformed
    manifest Pydantic rejected before the rules could run) is rendered as `<location>: <message>`. Only the
    first error is reported, mirroring the former fail-on-first-problem behaviour.
    """
    details = error.errors(include_url=False)
    for detail in details:
        original = (detail.get("ctx") or {}).get("error")
        if isinstance(original, Exception):
            return str(original)
    detail = details[0]
    location = ".".join(str(part) for part in detail.get("loc", ()))
    message = detail.get("msg", "invalid manifest")
    return f"{location}: {message}" if location else message


def load(text: str, *, validate_with: bool = False, catalogue: object = None,
         manifest_path: str | None = None) -> Manifest:
    """Parse a product manifest YAML into a validated Manifest (pure: no import of the impls, no Typer).

    Validates through the private `_ManifestModel`, failing loudly with ValueError so a bad manifest is
    caught here and not deep in the CLI:
      - the form si#344 replaced - `groups:`, `env_groups:`, a top-level `default:` / `environments:` /
        `site:` - is refused by name, with the migration that rewrites it
        (`treeform.check_no_pre_si344_form`), and cut 2's (si#344 B2): `images:`, `source:` and a kindless
        entry in `artifacts:`, `deploy: source: { images: }`;
      - `ci:` / `cd:` / `support:` place at least one command (the loader's member map, group -> command
        -> spec, is the ONE membership + spec source);
      - every command spec declares a non-empty `help`, plus either a well-formed "module:function" `impl`
        (a leaf), a non-empty `depends_on` (an impl-less aggregate, #895), or both (si#1126: a leaf that
        plans its dependencies before its own command);
      - every `depends_on` entry (#895) names ONE known command - by a bare name only one group owns, or
        by its group path, `build toolchain` (si#580) - and the dependency graph is acyclic;
      - `keep_awake` (netctl#1238) is declared only on a command that plans (`depends_on`), because `run_command` - which runs a
        plan - is its only consumer; on a leaf it would be silently ignored;
      - `stop_on_failure` (netctl#1317) is likewise declared only on an AGGREGATE: it scopes to the
        subtree of the command that declares it, and a leaf's subtree is the leaf, so there is nothing
        left below it to skip;
      - two aggregates that ONE plan reaches agree on `stop_on_failure` over a dependency they BOTH
        declare (netctl#1319): a plan tree is a spanning tree, so that dependency is planned under one of
        them only and the other's flag would never fire for it. Aggregates in DIFFERENT plans (two entry
        points that never meet, such as a strict bring-up chain next to a test collection) keep their
        differing policy, which is why the rule is scoped per plan rather than manifest-wide;
      - `hidden` (netctl#1277) is rejected on a group-default group's NAMESAKE member, because that member
        never reaches the registration `simplon.cli.assemble` would apply it to;
      - a `tasks:` entry no command instantiates whose NAME a command has taken for a different body
        (si#81) is rejected as a half-finished move - the declaration is inert and the body written in
        the manifest runs nowhere. A declared command whose name nothing has taken is an OFFER and loads:
        that is the whole difference from `check_every_task_is_used`, which si#53 struck.

    `catalogue` (netctl#1437) supplies the platform's coordinate space AND its command tree: the product's
    `ci:` / `cd:` / `support:` are merged onto the catalogue's before validation, and every command's
    `task:` is resolved into an `impl:` there - which is the point of doing it before rather than after,
    since every rule above then applies to a platform-placed command exactly as it does to a declared one.
    With no catalogue a manifest is simply its own whole tree, which is what lets this loader be exercised
    without one.

    The FLAT form - `impl:` written straight onto a command, `import:`, a coordinate-keyed `tasks:` entry -
    is gone (netctl#1469 plan 3, si#33). A manifest still written that way is refused before anything else
    runs (`treeform.check_no_old_form`), with a message that names the form, the release that abolished
    it and the page the tree form is documented on. It used to print a rewrite of the manifest's own
    sections as well; si#85 struck that renderer, because no reachable manifest is on the flat form any
    more and a second, unread source of the manifest's shape is a source that rots.
    Unknown top-level keys stay ignored (backward compatible), with ONE exception: a leftover `composites:`
    key is rejected loudly (the concept was removed in netctl#898; declare an impl-less aggregate command
    with `depends_on` instead) - silently dropping it would turn a still-declared pipeline into dead data.
    Any Pydantic ValidationError is re-raised as a plain ValueError (a raw ValidationError never escapes),
    then the validated model is converted into the public NamedTuples so callers see the unchanged types:
    `groups` is the membership projection (each group's ordered command names) and `commands` is the nested
    spec tree (group -> command -> spec).
    """
    try:
        # `Any`, as `yaml.safe_load` typed it before si#344 B2: the checks below read the shape. A cast and
        # not an annotation: the refusal census finds this seam as a plain `data = ...(text)` assignment.
        # si#388: no `or {}`. An empty document used to load as a product with no name and only the
        # catalogue's commands; `check_no_pre_si344_form` now names it as empty.
        data = cast(Any, yamlkeys.load(text))
    except yamlkeys.DuplicateKeyError as exc:
        # A key written twice (si#344 B2, ruling T4a): the document PARSES - YAML keeps the second copy and
        # loses the first without a word - so it is not "not valid YAML", and it is said in its own sentence.
        # The way out is the migration, which drops a second copy that is the first line for line - named
        # by both routes, as the cut names it (`treeform._MIGRATE`): a bare `simplon` is not on PATH, and
        # `ProductContext.manifest` fills the two placeholders from the launcher's exports.
        mark = exc.problem_mark
        where = f"line {mark.line + 1}, column {mark.column + 1}: " if mark is not None else ""
        raise ValueError(
            f"{manifest_path or 'the manifest'} writes a key twice:\n  {where}{exc.problem}\n"
            "A second copy that is the first line for line is dropped by the migration; copies that differ "
            f"are merged by hand. {treeform._MIGRATE.format(name=manifest_path or '<manifest>.yaml')}") from exc
    except yaml.YAMLError as exc:
        # The ONE failure here that is certain to be a human's typo in a file they were editing seconds
        # ago, and the most disabling one: a section that is wrong takes out one command, a document that
        # does not parse takes out ALL of them - so there is no `--help` left to consult and no `doctor`
        # to run (si#222). Every other refusal in this kernel names its cause in a sentence; this one
        # used to answer with eight frames of kernel internals ending in `yaml.safe_load`, while the
        # exception it swallowed was carrying the line, the column and the problem all along.
        #
        # The parser's own mark is reprinted rather than passed through, because `safe_load` is given a
        # STRING: `exc.problem_mark.name` is "<unicode string>" and never the file. `manifest_path` is a
        # NAME to print, not a path this loader reads - the text is already in hand, and the caller that
        # has the path (`ProductContext.manifest`) is the only one that can say it.
        # A `ReaderError` - a control character or a lone surrogate in the file, which is what half a
        # written file or a bad paste leaves behind - is the one YAMLError carrying no mark at all. It
        # has `position`/`reason` instead, and its `str()` would put "<unicode string>" straight back
        # into the message this exists to keep it out of: the file would then be named twice, once
        # rightly and once by yaml's placeholder for the string it was handed.
        mark = getattr(exc, "problem_mark", None)
        position = getattr(exc, "position", None)
        problem = getattr(exc, "problem", None) or getattr(exc, "reason", None) or str(exc)
        # `context` is yaml's "while parsing a block mapping" clause - the construct the parser was in
        # when it gave up, which for a structural error is most of the answer.
        parsing_context = getattr(exc, "context", None)
        detail = f"{parsing_context}, {problem}" if parsing_context else problem
        where = (f"line {mark.line + 1}, column {mark.column + 1}: " if mark is not None
                 else f"position {position}: " if position is not None else "")
        raise ValueError(
            f"{manifest_path or 'the manifest'} is not valid YAML:\n  {where}{detail}") from exc
    # The form si#344 replaced is refused FIRST, by name, with the migration that rewrites it - ahead of
    # `check_no_old_form` too: a flat-form manifest is a `groups:` manifest, its first way out is this
    # migration, and the flat groups it carries across are found in the areas afterwards.
    treeform.check_words(data, manifest_path)
    treeform.check_no_pre_si344_form(data, manifest_path)
    # The flat form is gone (netctl#1469 plan 3, si#33) and a manifest still written in it is refused
    # HERE - before any of the checks below can report a symptom of it instead. `impl:` on a command
    # would otherwise surface as `treeform.resolve`'s "declare the body once under `tasks:`" one command
    # at a time, which is true and useless: it names the rule, not the file's way out of it.
    treeform.check_no_old_form(data)
    # si#388: a misspelt area (`ic:` for `ci:`) is a top-level key the kernel does not read, so it would
    # load as a product data section and its commands would vanish without a word.
    treeform.check_no_misspelt_area(data, manifest_path)
    # si#344 B2: every `artifacts:` entry names a kind the catalogue declares and carries only that kind's
    # keys, in the shapes the generated schema checks. A catalogue-less load checks against the same model.
    artifactsection.check(data, getattr(catalogue, "kinds", {}) or artifactsection.REFINES,
                          manifest_path or "the manifest")
    # si#1286: the same for `tag_from:` under `assets:`, which has no kinds and so no shapes of its own.
    artifactsection.check_assets_tag_from(data, manifest_path or "the manifest")
    # si#1122: every vsix entry's `open_vsx:` names one server, whether or not a command publishes it yet.
    vsixregistry.check(data, manifest_path or "the manifest")
    # si#873: a `sources:` section the kernel cannot read (a scalar, an unknown key, `..` in a path, a path
    # twice) is refused here, before `support sources` or a workflow job meets it.
    declared_sources = sources.declared(data)
    # si#874, si#1389: `merge:` and `handoffs:` take one value each, `auto` and `cache`; any other is refused here, before a workflow is derived from it.
    merge.declared(data)
    handoffs.declared(data)
    # si#492: `launcher: env: pass:` is retired for a command's own `env: pass:` (checked in `_task`); a
    # leftover section is refused HERE, on either route, with the way out.
    launcherenv.check_retired(data, manifest_path or "the manifest")
    # The catalogue's own tree. `taxonomy:` is `groups:`'s predecessor (netctl#1444, superseded by
    # netctl#1469) and a catalogue carries one or the other, never both. The two spell a node the same
    # way - help, env_first, nested groups - so the older one is simply a tree with no commands placed in
    # it, and reading it here is what keeps a catalogue that has not moved yet owning the shape AND the
    # existence of its groups.
    catalogue_groups = (getattr(catalogue, "groups", {}) or {}) or (getattr(catalogue, "taxonomy", {}) or {})
    # The areas (si#344): a product writes its commands under `ci:` / `cd:` / `support:`, and the
    # catalogue's `ci` and `cd` are transparent nodes those sections merge onto. A load with no
    # catalogue merges onto `AREA_SKELETON` instead, so it reads `ci:` exactly as a product does.
    kernel_tree: dict = catalogue_groups or treeform.AREA_SKELETON
    phases = {area: tuple((node.get("groups") or {}).keys())
              for area, node in kernel_tree.items() if node.get("transparent")}
    tree = treeform.tree_from_areas(data, phases)
    # The platform's own `ci` groups are held to the same shape rule (`env_first:` under `ci:`), so the
    # rule binds the kernel with the product rather than exempting it.
    for name, node in ((kernel_tree.get("ci") or {}).get("groups") or {}).items():
        treeform.refuse_area_shape(node, "ci", name)
    tasks_block = data.get(yamlwords.BODIES)
    if tasks_block is not None and not isinstance(tasks_block, dict):
        raise ValueError(
            f"`{yamlwords.BODIES}:` is not a mapping: found {type(tasks_block).__name__} instead. It maps each "
            f"command's bare name to its declaration - check the indentation under this key")
    product_commands = dict(tasks_block or {})
    # The command tree (netctl#1469) is a FRONT END: merge the product's tree onto the platform's,
    # resolve each task's `command:`, and hand the rest of this function exactly the two structures it
    # already consumes - a taxonomy mapping and a flat group -> members mapping. Nothing below this seam
    # knows the difference, which is what made every migration step provable as a zero-diff on the
    # product's CLI-surface golden while both forms still existed.
    #
    # `product_commands`/`catalogue_commands` are passed through for no reason but a collision message:
    # `_merge_tasks` needs both `impl:` to tell a human which two bodies a `command:` clash actually
    # names.
    #
    # `locked` is the group lock, and it belongs to the CATALOGUE's own tree: a catalogue that declares
    # `groups:` says which groups exist, and a manifest may not invent another. One that declares none
    # says nothing about groups at all - and an unconditional lock against an empty kernel tree would
    # reject every group any manifest could possibly declare, which is a rule about nothing enforced over
    # everything. The kernel's own catalogue declares all six, so every real product is locked.
    catalogue_commands = getattr(catalogue, "commands", {}) or {}
    asks_for_the_probe = (work.body_identity(runners.DOCKER_PREFLIGHT[1])
                          in treeform.placed_bodies({"groups": tree}, product_commands, catalogue_commands))
    kernel_tree = treeform.yield_shelves(kernel_tree, tree, product_commands=product_commands, catalogue_commands=catalogue_commands)
    kernel_tree = treeform.yield_tests(kernel_tree, tree, product_commands=product_commands, catalogue_commands=catalogue_commands)
    merged = treeform.merge(kernel_tree, tree,
                            product_commands=product_commands,
                            catalogue_commands=catalogue_commands,
                            locked=bool(catalogue_groups))
    # The transparent level folded away (si#344): from here on `merged` holds `build`, `deploy`, ...
    # where the tree holds `ci.build`, `cd.deploy`, and every path below is the one the CLI has always
    # had. `areas` is what the fold remembers of the level it removed.
    merged, areas = treeform.elide_transparent(merged)
    lowered_taxonomy, flat = treeform.lower(merged)
    # `merged` deliberately keeps every group the CATALOGUE offers, touched or not (see `merge`'s own
    # docstring), because `lowered_taxonomy` is what the "which groups exist" check below reads. `flat`
    # is the OUTPUT surface instead: a path with no command ANYWHERE in its subtree
    # (`paths_with_tasks`) that this manifest's OWN tree never named (`declared_paths`) is a platform
    # group nobody took, dropped here rather than assembled as a sub-app with nothing in it. A bare
    # ancestor that holds no DIRECT command while a child does (`support` above `support.git`) is not
    # this case - `paths_with_tasks` looks at the whole subtree, not the one path, so the parent
    # survives for its child to hang from. The "declares no commands" load error in `merge` already
    # catches the other case (a path the manifest DOES name, left empty), so nothing empty and
    # self-declared ever reaches this filter.
    #
    # The product's own tree is in area form too, and its `ci`/`cd` nodes do not say `transparent:` -
    # the platform's do, and a product may not restate a platform group's shape. So they are folded by
    # the KERNEL's word on them, or `declared_paths` would name `ci.build` where `flat` has `build`.
    own_tree = {name: ({**(node or {}), "transparent": True}
                       if (kernel_tree.get(name) or {}).get("transparent") else node)
                for name, node in tree.items()}
    keep = (treeform.declared_paths(treeform.elide_transparent(own_tree)[0])
            | treeform.paths_with_tasks(flat))
    flat = {path: members for path, members in flat.items() if path in keep}
    # A declared command whose NAME a task has taken for a different body (si#81). This is what is left
    # of `check_every_task_is_used` after si#53 struck it: that rule refused every `tasks:` entry no
    # command instantiated, offer and mistake alike, and this one refuses only the mistake - the entry
    # standing beside a command of the same name that runs something else, which is what a half-finished
    # move onto a catalogue coordinate leaves behind. Runs over the FILTERED merged tree, so a command
    # in a platform group nobody took cannot count as the one that took the name; and BEFORE `resolve`,
    # which consumes the `task:` this rule reads.
    treeform.check_no_shadowed_command_declaration(flat, product_commands,
                                                getattr(catalogue, "commands", {}) or {}, areas=areas)
    # Placement or family (si#34): a coordinate whose namespace is one of the platform's own top-level
    # group names is a PLACEMENT (`build:image` is under `build`, always); any other namespace is a
    # FAMILY, and the product places it where it likes (`toolchain:run` under `build` here, under `test`
    # elsewhere). Stated over GROUPS rather than phases on purpose: five of them are the loop's phases
    # and `support` is the group that supports those five, but `support:install` still has to be
    # governed. The set is the CATALOGUE's own top-level groups rather than a constant, so a loader
    # running without one has no groups to name and every namespace is a family. It reads the MERGED
    # tree, so the catalogue's own placed commands are held to the rule beside the product's. Runs
    # BEFORE `resolve`, because `resolve` consumes the `task:` this rule is about and hands back an
    # `impl:` the coordinate is no longer visible in.
    # si#1194: and `runner:` is bound to the nested shelf `support runner` the catalogue declares for it.
    treeform.check_coordinate_placement(flat, treeform.platform_groups(catalogue_groups), areas=areas,
                                        shelves=treeform.namespace_shelves(catalogue_groups))
    resolved = treeform.resolve(flat, product_commands, getattr(catalogue, "commands", {}) or {},
                                ports.section_bound(data), ports.entry_bound(data),
                                ports.entry_paths(data))
    data = {**data, "groups": resolved, yamlwords.BODIES: {}}
    try:
        model = _ManifestModel.model_validate(data)
    except ValidationError as exc:
        raise ValueError(_validation_message(exc)) from exc

    groups = {group: tuple(members) for group, members in model.groups.items()}
    unknown = sorted(set(model.generate) - set(groups))
    if unknown:
        raise ValueError(f"generate names group(s) the manifest does not declare: {', '.join(unknown)}")
    generate = frozenset(model.generate)
    # The merged tree's own shape - the platform's groups with the product's refinements folded in - is
    # the taxonomy, and with the flat form gone there is no second source for it. The catalogue's
    # `taxonomy:` remains as the fallback for the one case `lower` cannot produce a shape for: a manifest
    # that declares no groups at all.
    catalogue_taxonomy = lowered_taxonomy or (getattr(catalogue, "taxonomy", {}) or {})
    if catalogue_taxonomy:
        _enforce_the_catalogue_owns_the_groups(groups, model.taxonomy, catalogue_taxonomy)
    shaped = merge_trees(_catalogue_tree(catalogue_taxonomy, groups),
                         _catalogue_tree(model.taxonomy, groups))
    tree = {**shaped,
            **_flat_tree(groups, frozenset(catalogue_taxonomy) | frozenset(model.taxonomy))}
    # Which top-level groups take an environment is the TREE's statement since si#344 - `cd:` is
    # env-first as a whole, `ci:` never is - so the field the `env_groups:` key used to fill is read off
    # it. Only groups that PLACE a command (directly or below) count: the tree keeps every catalogue
    # group, placed or not, and a product that deploys nothing would otherwise report `deploy` and
    # `monitor` as its env-first groups. That is the subset the deleted key was held to (rule 2: every
    # entry a declared group), so the field means what it always meant.
    env_groups = frozenset(name for name, node in tree.items()
                           if node.env_first and any(group == name or group.startswith(f"{name}.")
                                                     for group in groups))
    # Every DOTTED `groups:` key must name a node the `taxonomy:` block actually declares. Without this,
    # an unmatched path was dropped from the tree while `groups`/`commands` kept it: the commands stayed
    # registered and runnable but were invisible to the taxonomy, so they were never env-gated and never
    # counted towards ambiguity. A typo in a nested path has to fail at load, not disable a gate.
    taxonomy = CommandTaxonomy.from_tree(tree)
    mirrored = artifactsection.mirrored_on_github(data)
    named = artifactsection.fetch_secrets(data)
    building = artifactsection.build_secrets(data)
    baked = artifactsection.baked_images(data)
    included = artifactsection.included_from_github(data)
    tasks = {group: {name: _reads_its_build_secrets(_reads_its_includes(_reads_its_secret(_reads_its_mirror(
                         _task(spec, group, name, taxonomy, areas, product_commands), mirrored), named), included),
                         building, baked)
                     for name, spec in members.items()}
             for group, members in model.groups.items()}
    for name in groups:
        if "." in name and taxonomy.resolve_path(name) is None:
            # Unreachable from a product since the tree form: `groups` is `lower`'s output over the same
            # merged tree, so every dotted key names a node in it. Kept as the guard; worded in the
            # loader's own terms because no manifest can make a reader see it.
            raise ValueError(
                f"groups entry '{name}' names a nested group the `taxonomy:` block does not declare - "
                f"declare it there, or move its commands to a top-level group")
    _check_also(tasks)
    if validate_with:
        _validate_param_bindings(tasks)
    loaded = Manifest(groups=groups, env_groups=env_groups, tasks=tasks, tree=tree,
                      generate=generate, areas=areas, sources=declared_sources,
                      prepare=_ci_prepare(data.get("ci"), tasks), main_queue=_ci_main_queue(data.get("ci")),
                      trigger=_ci_trigger(data.get("ci")), take_over=_ci_take_over(data.get("ci")),
                      asks_for_the_probe=asks_for_the_probe)
    testlevels.check(tasks, data, manifest_path or "the manifest",
                     lambda group: treeform.written_at(
                         part for part in (areas.get(group.split(".")[0], ""), *group.split(".")) if part), text)
    ports.check(loaded, artifactsection.declared(data),
                getattr(catalogue, "kinds", {}) or artifactsection.REFINES,
                _release_tasks(loaded))
    releases = data.get("releases")
    ports.check_notes_not_at_page(loaded, artifactsection.declared(data),
                                  releases.get("page") if isinstance(releases, Mapping) else None)
    return loaded


def release_tasks(manifest: Manifest) -> tuple[tuple[str, ReleaseTask], ...]:
    """si#862: every ReleaseTask of the manifest, as `(<command words>, spec)`, in manifest order. The one walk
    the load (`_release_tasks`) and the release derivation (`releasepipeline`) both read."""
    return tuple((f"{group.replace('.', ' ')} {name}", spec) for group, members in manifest.tasks.items()
                 for name, spec in members.items() if isinstance(spec, ReleaseTask))


def _release_tasks(manifest: Manifest) -> dict[str, str]:
    """Each release aggregate (a ReleaseTask) as its command words -> the bundle it `produces:` (si#487, si#862).

    Every one, not only one a workflow names: since si#862 a ReleaseTask derives release.yml by itself."""
    return {words: spec.release for words, spec in release_tasks(manifest)}


def _ci_skip(spec: "_TaskSpecModel", where: str, ci_leaf: bool, release: bool = False,
             publishing: bool = False, promoting: bool = False, *, aggregate: bool | None = None) -> str:
    """The reason a command opts out of the derived CI (si#858), "" when it does not.

    `ci: { skip: "<reason>" }` is the opt-out; the other keys are the variant keys `_ci_variant` reads
    (si#860), and this decides only that they stand where they can be read. A bare `ci: false` is refused
    rather than accepted as a shorthand: the opt-out is the one place a manifest says a leaf is NOT verified
    by CI, so it carries its reason where the next reader finds it. An unknown key is refused because a typo
    would be ignored and the leaf would run as if nothing were written, the "nothing to do" that is really a
    failure. On an aggregate (si#861) `ci:` holds `gate:`, a matrix axis or (si#1167) `cadence:` alone, with
    `cadence:` and `timeout_minutes:` beside it, and
    any other key would do nothing, since a derived CI selects leaves only; and so would any key on any command
    that is not a leaf under `ci build` or `ci test` (`ci_leaf` false: a cd, support or `ci release` command, a
    Deploy), which a derived CI never selects - both are diagnoses, refused with the reason (si#858 final
    review), naming the `ci:` as written. So is `skip:` beside a variant key (si#860): the leaf does not run, so the
    variant would shape nothing.

    `publishing` (si#994) is an aggregate under `ci release` that names no release bundle. Its `ci: { publish: }`
    derived publish.yml until si#1180 (Marco, 2026-12-14), and is refused now with the way out: release.yml, which
    runs the complete test through the nightly before it publishes (si#1167). A DIAGNOSIS: no generator reads the
    key any more, so accepting it would publish nothing and say nothing.

    `promoting` (si#1064) is a task of `ci release` whose command publishes: the release may derive a promotion job
    for it (`releasepipeline.promotions`), and its `ci:` may hold
    `timeout_minutes:` alone, that job's time limit.
    Any other key would shape nothing there, a diagnosis; whether the job is derived at all is decided where the
    release is (`releasepipeline.refuse_promotion_limits_nobody_reads`).

    `spec` first: the refusal census records a rule's first argument as the population it rules on.
    """
    raw = spec.ci
    if raw is None:
        return ""
    # si#1126: `aggregate` is the caller's reading of the kind - a leaf that plans has `depends_on` too.
    if aggregate is None:
        aggregate = bool(spec.depends_on)
    written = str(next(iter(raw), "skip")) if isinstance(raw, Mapping) else "skip"
    if publishing and isinstance(raw, Mapping) and "publish" in raw:
        raise ValueError(
            f"aggregate '{where}' declares `ci: publish:`, and the kernel derives no publish.yml any more (si#1180): "
            f"every product has three workflows, ci, nightly and release. A version is published by the derived "
            f"release.yml - an aggregate under `ci release` with `passes: [tag]` and `produces: {{ release: "
            f"<artifact> }}` cuts the tag, and each publishing command of its group that it does not plan gets a job "
            f"of its own - after the complete test, the nightly (an aggregate under `ci test` with `ci: {{ cadence: "
            f"nightly }}`), which release.yml runs on the tagged commit before anything is published. Take `ci: "
            f"publish:` off '{where}' and publish through release.yml")
    if publishing and isinstance(raw, Mapping) and (raw.get("platforms") is not None or raw.get("cells") is not None):
        # si#1286 (Marco, 2026-12-23): a release per platform. `platforms:` makes the aggregate the release's cells, one
        # job per platform that builds and publishes; `cells:` makes it a later job that takes files from those cells.
        # What each means beside the rest of the manifest is `releasecells`' to say.
        key, takes = (("cells", ("cells", "timeout_minutes", "env", "emulates", "runner")) if raw.get("cells") is not None
                     else ("platforms", ("platforms", "timeout_minutes", "env")))
        offending = [str(name) for name in raw if name not in takes]
        if offending:
            what = ("a job after the release's cells, on one machine" if key == "cells" else
                    "the release's cells, which run when release.yml is dispatched, each on its platform's own machine")
            raise ValueError(
                f"aggregate '{where}' declares `ci: {offending[0]}:` beside `ci: {key}:`, and `{key}:` under `ci "
                f"release` is {what} (si#1286): beside it `ci:` holds {', '.join(f'`{name}:`' for name in takes[1:])}, "
                f"and any other key would shape nothing - take it off")
        return ""
    if release:
        # si#862: a release aggregate's `ci:` shapes the one job a derived release runs in: its machine, the
        # emulators it registers and its time limit. Any other key would shape nothing there.
        # si#1084: `artifacts_timeout_minutes:` is the time limit of the `artifacts` job the release derives after it.
        held: tuple[str, ...] = ("emulates", "native", "timeout_minutes", "artifacts_timeout_minutes", "runner")
        offending = [str(key) for key in raw if key not in held] if isinstance(raw, Mapping) else [written]
        if not isinstance(raw, Mapping):
            said = f"`ci: {json.dumps(raw, default=str)}`"
        elif not raw:
            said = "`ci: {}`"
        else:
            said = f"`ci: {offending[0] if offending else written}:`"
        if offending or not raw:
            raise ValueError(
                f"release aggregate '{where}' declares {said}, and a release aggregate's `ci:` holds "
                f"`emulates:`, `timeout_minutes:` and `runner:`, the machine, emulation and time limit of the "
                f"one job a derived release runs in, and `artifacts_timeout_minutes:`, the time limit of the "
                f"`artifacts` job it derives after it, and `native:`, the platforms that job leaves to a machine of "
                f"their own - any other key would shape nothing there")
        return ""
    if aggregate:
        # si#861, si#993: an aggregate's `ci:` holds `gate:` or a matrix axis, with `cadence:` and `timeout_minutes:`
        # beside either, and since si#1018 (F4, Marco 2026-12-08) `env:` beside either; since si#1049 (Marco,
        # 2026-12-10, option 2) `runner:` beside a gate; since si#1167 (Marco, 2026-12-13) `cadence:` alone, with
        # `timeout_minutes:`, `env:` and `runner:` beside it; every other key shapes a leaf, and a derived CI runs leaves.
        aggregate_held = ("gate", *MATRIX_AXES, "cadence", "timeout_minutes", "env", "runner")
        offending = [str(key) for key in raw if key not in aggregate_held] if isinstance(raw, Mapping) else [written]
        if isinstance(raw, Mapping) and not raw:
            said = "`ci: {}`"
        elif not isinstance(raw, Mapping):
            said = f"`ci: {json.dumps(raw, default=str)}`"
        else:
            said = f"`ci: {offending[0] if offending else written}:`"
        if offending and (raw or not isinstance(raw, Mapping)):
            raise ValueError(
                f"aggregate '{where}' declares {said}, and an aggregate's `ci:` holds `gate:`, a matrix axis "
                f"({_AXES_SAID}) or `cadence:` alone, with `cadence:`, `timeout_minutes:` and `env:` beside "
                f"any of them and `runner:` beside a gate or `cadence:` alone - a derived CI runs leaves, so declare any other key on "
                f"the member commands it is meant for; `emulates:` belongs on the release "
                f"aggregate under `ci release`")
    if promoting:
        offending = [str(key) for key in raw if key != "timeout_minutes"] if isinstance(raw, Mapping) else [written]
        if isinstance(raw, Mapping) and raw and not offending:
            return ""
        said = (f"`ci: {json.dumps(raw, default=str)}`" if not isinstance(raw, Mapping)
                else "`ci: {}`" if not raw else f"`ci: {offending[0]}:`")
        raise ValueError(
            f"'{where}' declares {said}, and a publishing command of `ci release` holds `ci: timeout_minutes:` "
            f"alone, the time limit of the job derived for it alone (si#1064: a release's promotion job, a publish "
            f"aggregate's job) - that job's machine is not its own, and a derived CI never runs the command, so any "
            f"other key would shape nothing")
    if not ci_leaf:
        said = (f"`ci: {json.dumps(raw, default=str)}`" if not isinstance(raw, Mapping)
                else "`ci: {}`" if not raw else f"`ci: {written}:`")
        raise ValueError(
            f"'{where}' declares {said}, and a derived CI runs only the leaves under `ci build` and "
            f"`ci test`, so the key would do nothing here - take it off")
    if aggregate:
        axes = [axis for axis in MATRIX_AXES if isinstance(raw, Mapping) and axis in raw]
        # si#1167 (Marco, 2026-12-13): `cadence:` with neither a gate nor an axis is a scheduled aggregate, its
        # members run in a file of their own on that cadence alone (`cipipeline.gates`), the nightly of every product.
        # A `cadence:` written with no value (YAML null) is none: refused below by name, never a dispatch-only file.
        scheduled = isinstance(raw, Mapping) and raw.get("cadence") is not None and "gate" not in raw and not axes
        if isinstance(raw, Mapping) and "cadence" in raw and raw["cadence"] is None and "gate" not in raw and not axes:
            raise ValueError(
                f"aggregate '{where}' declares `ci: cadence:` with no value, and a cadence alone is when its own "
                f"file runs: `nightly`, `manual` or a five-field cron string - name one, or drop `cadence:`")
        if isinstance(raw, Mapping) and "runner" in raw and "gate" not in raw and not scheduled:
            # si#1049 (Marco, 2026-12-10, option 2): only a gate's file runs a job of the aggregate's own on a machine
            # of its own; a matrix job's cells run where their axis puts them. Reopens (option 3) when a product
            # needs a `routes:` matrix on a machine of its own.
            beside = f" beside `{axes[0]}:`" if axes else ""
            raise ValueError(
                f"aggregate '{where}' declares `ci: runner:` without `gate:`{beside}, and `runner:` on an "
                f"aggregate is the machine of its own job, a gate's or a scheduled aggregate's (`cadence:` alone): "
                f"a matrix job's cells run where their axis puts them, so it would shape nothing - add a "
                f"`gate:`, or drop `runner:` and let the product's `runner:` name the machine (on the release "
                f"aggregate under `ci release` it is the release job's machine)")
        if not (isinstance(raw, Mapping) and ("gate" in raw or axes or scheduled)):
            raise ValueError(
                f"aggregate '{where}' declares {said} without `gate:`, a matrix axis or `cadence:`, and an "
                f"aggregate's `ci:` holds `gate:`, a matrix axis ({_AXES_SAID}) or `cadence:`, with "
                f"`timeout_minutes:` and `env:` beside any of them: the key would shape nothing - add one of them, "
                f"or declare it on the member commands")
        if "gate" in raw and axes:
            # si#993 F1: a gate's file runs its members in one job on the gate's machine (si#1049); no derived workflow
            # runs a gated matrix, so one of the two keys would be ignored.
            raise ValueError(
                f"aggregate '{where}' declares `ci: gate:` and `ci: {axes[0]}:`, and a gate's file runs its "
                f"members in one job on the gate's machine (the product's unless `runner:` sits beside the gate): "
                f"no derived workflow runs a gated matrix, so one of "
                f"the two would shape nothing - drop one of them")
        gate = raw.get("gate")
        if isinstance(gate, Mapping) and gate.get("synchronize") is False and "label" not in gate:
            # si#1058 review F2, an EXPRESSION RULE (Marco, 2026-12-12): the gate would work, run on `opened` and
            # `reopened` only, but nothing could give a later head a run of it, and a push that brings the gate's
            # paths would merge on CI alone. Here and not in `_ci_gate`, so it rules on every placed aggregate.
            raise ValueError(
                f"aggregate '{where}' declares `ci: gate: synchronize: false` with no `label:`: only opening and "
                f"reopening the pull request would run the gate, so nothing could give a later head a run of it. Name "
                f"the `label:` that runs it on a later head, or drop `synchronize: false`")
        return ""
    if isinstance(raw, bool):
        raise ValueError(
            f"'{where}' declares `ci: {json.dumps(raw)}`. An opt-out without a reason is one nobody can read "
            f"back: to keep it out of the derived CI write `ci: {{ skip: \"<reason>\" }}`")
    if not isinstance(raw, Mapping):
        raise ValueError(
            f"'{where}' declares `ci: {json.dumps(raw, default=str)}`, but `ci:` on a command is a mapping. "
            f"To keep it out of the derived CI write `ci: {{ skip: \"<reason>\" }}`")
    if "gate" in raw:
        raise ValueError(
            f"'{where}' declares `ci: gate:`, and `ci: gate:` sits on an aggregate: the gate runs its members in "
            f"a workflow of their own, so a single leaf is gated by wrapping it, `depends_on: [{where.split()[-1]}]`")
    known = ("skip", "cadence", "platforms", "python", "timeout_minutes", "emulates", "params", "routes", "env",
             "after_take_over", "registry")
    unknown = [str(key) for key in raw if key not in known]
    if unknown:
        raise ValueError(
            f"'{where}' declares `ci:` key {', '.join(unknown)}. The keys this kernel reads under a command's "
            f"`ci:` are {', '.join(known)} - a misspelt one would be ignored, and the leaf would run as if it "
            f"were not written")
    if not raw:
        # si#860 final review: neither a skip nor a variant; read as a skip, the reader would be told to write a
        # reason for an opt-out nobody meant.
        raise ValueError(
            f"'{where}' declares `ci: {{}}`. `ci: {{}}` says nothing: write a key ({', '.join(known)}), or drop "
            f"`ci:` so the leaf runs in the derived CI as it is")
    if "skip" not in raw:
        if raw.get("cadence") == ON_TAG:
            # si#1098: the leaf runs on the tag alone, so ci.yml never verifies it, and the reason it does not is
            # what `skip:` says - here as on any opt-out (`ci: false` above, on the same ground).
            raise ValueError(
                f"'{where}' declares `ci: cadence: {ON_TAG}` without `skip:`. A leaf that runs on the tag alone is "
                f"one no ci file runs, so it says why, as an opt-out does: write `ci: {{ skip: \"<reason>\", "
                f"cadence: {ON_TAG} }}`")
        return ""
    # si#1098: `cadence: tag` beside `skip:` puts the skipped leaf on the tag (`releasepipeline._on_tag`).
    others = [str(key) for key in raw if key != "skip" and not (key == "cadence" and raw[key] == ON_TAG)]
    if others:
        raise ValueError(
            f"'{where}' declares `ci: skip:` beside {', '.join(others)}, and the leaf does not run in CI, so "
            f"the other keys would shape nothing - drop them, or drop `skip:`")
    reason = raw.get("skip")
    if not isinstance(reason, str) or not reason.strip():
        raise ValueError(
            f"'{where}' declares `ci: skip: {json.dumps(reason, default=str)}`. `ci: skip:` says why: write "
            f"the reason a hosted runner cannot run this command, as a non-empty string")
    return reason.strip()


#: si#1098: the `ci: cadence:` value beside `skip:` that puts a leaf no ci file runs on the tag: the release's
#: `artifacts` job runs it where it builds what the release consumes (`releasepipeline._on_tag`).
ON_TAG = "tag"


def on_tag_alone(ci: CiVariant) -> bool:
    """si#1098: the leaf is skipped by every ci file and runs on the tag (`ci: { skip: <reason>, cadence: tag }`)."""
    return bool(ci.skip) and ci.cadence == ON_TAG


def _ci_variant(spec: "_TaskSpecModel", where: str) -> CiVariant:
    """How a derived CI runs this leaf (si#860), from the `ci:` keys `_ci_skip` has already let stand.

    Each value's shape is a diagnosis, in its own reader below. The two refusals here are EXPRESSION rules
    (si#860, the executor's call, posted with Marco's decisions): `platforms:` with `python:` asks for a cross
    product of cells and interpreters nobody measured a need for, and `platforms:` with `emulates:` asks a
    macOS or Windows cell for binfmt it does not have. Over the eight reachable manifests neither costs
    anything, since none writes `ci:` on a command; each reopens when a product asks for that combination.
    si#1018 adds a third on the same ground, `routes:` with `platforms:` or `python:` (a route cell runs on the
    product's machine, the others on hosted ones), and a diagnosis: DELIVERY_ROUTE in `env:` beside `routes:`
    would put every cell on one route, since a step's env wins over its job's; on an aggregate (si#1018 F1), whose
    `env:` is its matrix job's, the cell's route would drop it instead.

    `spec` first: the refusal census records a rule's first argument as the population it rules on.
    """
    raw = spec.ci
    if not isinstance(raw, Mapping) or "skip" in raw:
        return CiVariant()
    platforms = _ci_platforms(raw.get("platforms"), where)
    python = _ci_python(raw.get("python"), where)
    emulates = _ci_emulates(raw.get("emulates"), where)
    # si#993/si#1018: an aggregate's axes are ruled on here too, so the way out names the command's own kind.
    own = "an aggregate of their own over the same members" if spec.depends_on else "a leaf of their own"
    if platforms and python:
        raise ValueError(
            f"'{where}' declares `ci: platforms:` and `ci: python:` on one command. A cell runs on its platform's "
            f"own interpreter, and a cross product of cells and versions is one no product has asked for - "
            f"put the versions on {own}, or ask for the cross product (si#860)")
    if platforms and emulates:
        raise ValueError(
            f"'{where}' declares `ci: platforms:` and `ci: emulates:` on one leaf. A cell runs on its "
            f"platform's own machine, and the macOS and Windows cells have no binfmt to register an emulator "
            f"with - emulate on a leaf without `platforms:`, or name the native cell (si#860)")
    routes = _ci_routes(raw.get("routes"), where)
    other = "platforms" if platforms else "python" if python else ""
    if routes and other:
        raise ValueError(
            f"'{where}' declares `ci: routes:` and `ci: {other}:` on one command. A route cell runs on the "
            f"product's own machine and a `{other}:` cell on a hosted one, and a cross product of the two is one no "
            f"product has asked for - put the routes on {own}, or ask for the cross product (si#1018)")
    env = _ci_env(raw.get("env"), where, "ci: env")
    if routes and ROUTE_VARIABLE in env:
        raise ValueError(
            f"'{where}' declares `ci: routes:` and sets {ROUTE_VARIABLE} in `ci: env:`, and each cell sets "
            f"{ROUTE_VARIABLE} to its own route, so one of the two would be dropped without a word (on a leaf, "
            f"whose own env wins, every cell would run on `{env[ROUTE_VARIABLE]}`) - drop {ROUTE_VARIABLE} from "
            f"`ci: env:`, or drop `ci: routes:` to run on that one route")
    return CiVariant(cadence=_ci_cadence(raw.get("cadence"), where), platforms=platforms, python=python,
                     timeout_minutes=_ci_timeout(raw.get("timeout_minutes"), where), emulates=emulates,
                     params=_ci_params(raw.get("params"), where), routes=routes, env=env,
                     after_take_over=_ci_after_take_over(raw.get("after_take_over"), where),
                     registry=_ci_registry(raw.get("registry"), where))


def _ci_release(spec: "_TaskSpecModel", where: str) -> CiRelease:
    """si#862: the machine, emulation and time limit of the job a derived release runs in, and (si#1084) the time
    limit of the `artifacts` job it derives after it, from the `ci:` keys `_ci_skip` has let stand on a release
    aggregate. Each value is read by the reader a leaf's or a workflow's
    own uses (`_ci_emulates`, `_ci_timeout`, `runners.resolve`), so a value has one message wherever it is
    written. `runner` is None when the aggregate writes no `runner:`, else the kind and the labels
    `runners.resolve` accepted.

    `spec` first: the refusal census records a rule's first argument as the population it rules on.
    """
    raw = spec.ci
    if not isinstance(raw, Mapping):
        return CiRelease()
    runner = _ci_runner(raw, where)
    return CiRelease(emulates=_ci_emulates(raw.get("emulates"), where),
                     # A platform is one machine, however often it is written.
                     native=tuple(dict.fromkeys(_ci_emulates(raw.get("native"), where, "native"))),
                     timeout_minutes=_ci_timeout(raw.get("timeout_minutes"), where),
                     artifacts_timeout_minutes=_ci_timeout(raw.get("artifacts_timeout_minutes"), where,
                                                           "artifacts_timeout_minutes"),
                     runner=runner)


def _ci_runner(raw: Mapping[str, object], where: str) -> CiRunner | None:
    """The machine a `ci: { runner: }` names (si#862 on a release aggregate, si#1049 beside a gate), None when the
    `ci:` writes none: the kind and the labels `runners.resolve` accepted, which owns every refusal of the value.

    A DIAGNOSIS, si#1076: a `runner:` written with no value is not a missing one. `runners.resolve` reads None as
    github-ubuntu, so the blank key moved the job off the product's runner without a word."""
    if "runner" not in raw:
        return None
    if raw["runner"] is None:
        raise ValueError(
            f"aggregate '{where}' declares `ci: runner:` with no value, which would run its job on github-ubuntu "
            f"rather than on the product's runner - name a runner (`runner: <kind>` or `runner: {{ kind:, "
            f"labels: }}`), or drop the key to run on the product's `runner:`")
    runner, labels = runners.resolve(raw["runner"], f"'{where}' ci:")
    return CiRunner(kind=runner.kind, labels=labels)


def _ci_gate(spec: "_TaskSpecModel", where: str) -> CiGate | None:
    """si#861: how a derived CI gates this aggregate's members, from the `ci: { gate: }` `_ci_skip` has let
    stand on an aggregate. None when the aggregate writes no `gate:`.

    Every refusal is a diagnosis: a value of no reading, or a gate that could never fire. `paths:` are the
    `*`/`**` subset of GitHub's filter syntax (the derivation translates them); a glob that starts with `!` or
    holds `?`, `+`, `[` or `]` is refused, since GitHub gives those a meaning the decide step does not implement
    and the gate would silently never match. `cadence:`, `timeout_minutes:` and `env:` beside `gate:` are the
    aggregate's, read into its `CiMatrix` by `_ci_matrix` (si#1018, F4: one env form, `_ci_env`, on an aggregate as
    on a leaf). `ci: gate: env:`, the form si#861 gave the gated job's literals, is retired and refused naming
    `ci: env:` - a retired form fails loudly rather than being kept as an alias (CLAUDE.md); measured
    2026-12-09, none of the ten reachable manifests declares a `ci: gate:` at all, so nobody migrates.

    `spec` first: the refusal census records a rule's first argument as the population it rules on.
    """
    raw = spec.ci
    if not isinstance(raw, Mapping) or "gate" not in raw:
        return None
    gate = raw["gate"]
    if not isinstance(gate, Mapping):
        raise ValueError(
            f"'{where}' declares `ci: gate: {json.dumps(gate, default=str)}`, but `ci: gate:` is a mapping of "
            f"`paths:`, `label:` and `synchronize:`")
    if "env" in gate:
        raise ValueError(
            f"'{where}' declares `ci: gate: env:`, which is retired (si#1018): the gated job's literals are the "
            f"aggregate's `ci: env:`, beside `gate:` - move the mapping there")
    known = ("paths", "label", "synchronize")
    unknown = [str(key) for key in gate if key not in known]
    if unknown:
        # si#1049: the keys that shape the gated job sit beside the gate, and a reader who wrote one inside is told so.
        beside = "".join(f"; `{key}:` sits beside `gate:`, in the aggregate's `ci:`" for key in unknown
                         if key in ("cadence", "timeout_minutes", "runner"))
        raise ValueError(
            f"'{where}' declares `ci: gate:` key {', '.join(unknown)}. The keys this kernel reads under a gate "
            f"are {', '.join(known)} - a misspelt one would be ignored, and the gate would decide without it{beside}")
    paths = gate.get("paths")
    if paths is not None and (not isinstance(paths, list) or not paths
                              or not all(isinstance(path, str) and path.strip() for path in paths)):
        raise ValueError(
            f"'{where}' declares `ci: gate: paths: {json.dumps(paths, default=str)}`. `paths:` is a non-empty "
            f"list of non-empty globs, e.g. `[\"src/**\", \"**/Dockerfile\"]`")
    for path in paths or ():
        special = "!" if path.strip().startswith("!") else next((c for c in path if c in "?+[]"), "")
        if special:
            raise ValueError(
                f"'{where}' declares `ci: gate: paths:` glob {json.dumps(path)}, and GitHub's filter syntax gives "
                f"`{special}` a meaning this kernel does not implement, so the gate would never match what it says. "
                f"A gate's paths are the `*`/`**` subset of GitHub's filter syntax: `*` within one directory, `**` "
                f"across directories, every other character as written")
    label = gate.get("label")
    if label is not None and not (isinstance(label, str) and label.strip()):
        raise ValueError(
            f"'{where}' declares `ci: gate: label: {json.dumps(label, default=str)}`. `label:` is the name of a "
            f"pull request label, a non-empty string")
    if label is not None and "${{" in label:
        raise ValueError(
            f"'{where}' declares `ci: gate: label:` with a `${{{{` expression. GitHub would evaluate it in the decide "
            f"job, and the gate would never open on the label written: name the label as it is spelt on GitHub")
    if not paths and not label:
        raise ValueError(
            f"'{where}' declares a `ci: gate:` with no start: a gate with neither `paths:` "
            f"nor `label:` never runs on a pull request. Name the paths that start it, the label that starts "
            f"it, or both")
    synchronize = gate.get("synchronize")
    if synchronize is not None and not isinstance(synchronize, bool):
        # si#1058: a DIAGNOSIS. A string "false" is true to Python, so the gate would run on every push it was
        # written to stop: "asked" and "not asked" on one value.
        raise ValueError(
            f"'{where}' declares `ci: gate: synchronize: {json.dumps(synchronize, default=str)}`. `synchronize:` is "
            f"`true` (a push to the pull request runs the gate, the default) or `false` (it does not; opening, "
            f"reopening and the gate's label do)")
    return CiGate(paths=tuple(path.strip() for path in paths or ()), label=(label or "").strip(),
                  synchronize=synchronize)


#: si#993 decision F1 (Marco, 2026-12-08): the matrix axes, each allowed on a leaf or on an aggregate without a gate,
#: one per command (`_ci_variant`'s si#860 rule and si#1018's for `routes`).
MATRIX_AXES = ("platforms", "python", "routes")
_AXES_SAID = ", ".join(f"`{axis}:`" for axis in MATRIX_AXES)


def _ci_matrix(spec: "_TaskSpecModel", where: str) -> CiMatrix | None:
    """The `ci:` of an aggregate under `ci build` or `ci test` (si#1021): its gate (`_ci_gate`, si#861) or the cells
    a derived CI runs its members in, as the steps of one matrix job (si#993), from the matrix axis (`MATRIX_AXES`)
    `_ci_skip` has let stand, with `cadence:`, `timeout_minutes:` and `env:` beside either, the literals of the one
    job the aggregate runs in, gated or matrix (si#1018, F4), or since si#1167 its `cadence:` alone, a scheduled
    aggregate whose members run in a file of their own on that cadence. si#1286: under `ci release` it is the
    release's cells (`platforms:`) or a job after them (`cells:`, with `emulates:`). None
    when the aggregate writes neither a gate, an axis nor a cadence. Each value is read by the reader a leaf's own uses, so a
    value has one message wherever it is written, and two axes on one aggregate are `_ci_variant`'s si#860
    refusal, as on a leaf; this reader refuses nothing of its own.

    `spec` first: the refusal census records a rule's first argument as the population it rules on.
    """
    raw = spec.ci
    gate = _ci_gate(spec, where)
    if not isinstance(raw, Mapping) or (gate is None and not any(axis in raw for axis in (*MATRIX_AXES, "cells"))
                                        and raw.get("cadence") is None):
        return None
    return CiMatrix(gate=gate, platforms=_ci_platforms(raw.get("platforms"), where),
                    python=_ci_python(raw.get("python"), where), routes=_ci_routes(raw.get("routes"), where),
                    cadence=_ci_cadence(raw.get("cadence"), where),
                    timeout_minutes=_ci_timeout(raw.get("timeout_minutes"), where),
                    env=_ci_env(raw.get("env"), where, "ci: env"), runner=_ci_runner(raw, where),
                    cells=_ci_platforms(raw.get("cells"), where, "cells"), emulates=_ci_emulates(raw.get("emulates"), where))


def _ci_env(value: object, where: str, key: str) -> dict[str, str]:
    """The literals of a `ci:` `env:` mapping (si#861 a gate's, si#1018 a leaf's), every value a string as GitHub
    would read it; empty when unwritten. `key` is the path as written, `ci: gate: env` or `ci: env`. Literals
    only: a secret reaches a job through the secrets module (si#833), and a `${{ }}` value would be evaluated by
    GitHub rather than read as written. Each refusal is a diagnosis."""
    if value is not None and not isinstance(value, Mapping):
        raise ValueError(
            f"'{where}' declares `{key}: {json.dumps(value, default=str)}`. `env:` is a mapping of "
            f"variable names to literal values")
    literals: dict[str, str] = {}
    for name, scalar in (value or {}).items():
        if not isinstance(name, str):
            raise ValueError(
                f"'{where}' declares `{key}:` name {json.dumps(name, default=str)}, which YAML read as a "
                f"{type(name).__name__} and not as written: quote it, as `\"{str(name).lower()}\": ...`")
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", str(name)):
            raise ValueError(
                f"'{where}' declares `{key}:` name {json.dumps(str(name))}, which is no environment "
                f"variable name: it starts with a letter or `_` and holds letters, digits and `_`")
        if isinstance(scalar, float):
            raise ValueError(
                f"'{where}' declares `{key}: {name}: {json.dumps(scalar)}`, which YAML read as a number "
                f"and not as written (3.10 reads as 3.1): quote it, as `{name}: \"...\"`")
        if scalar is None or not isinstance(scalar, (str, int, float, bool)):
            raise ValueError(
                f"'{where}' declares `{key}: {name}: {json.dumps(scalar, default=str)}`. An env value is "
                f"a scalar: a string, a number or true/false")
        text = json.dumps(scalar) if isinstance(scalar, bool) else str(scalar)
        if "${{" in text:
            raise ValueError(
                f"'{where}' declares `{key}: {name}` with a `${{{{` expression. `env:` holds literals, "
                f"and secrets reach a job through the secrets module (si#833)")
        literals[str(name)] = text
    return literals


#: si#860 final review: the five cron fields by name, and the names the fourth and fifth also take (GitHub's cron,
#: POSIX with month and weekday names).
_CRON_FIELDS = ("minute", "hour", "day of month", "month", "day of week")
_CRON_NAMES = {3: ("JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"),
               4: ("SUN", "MON", "TUE", "WED", "THU", "FRI", "SAT")}


#: si#1075 (Marco, 2026-12-11): `ci: main_queue:`, in GitHub's concurrency words. `each` gives every push to the
#: default branch a run of its own (si#990, and what an unwritten key means); `single` keeps one pending run per
#: ref, a newer push replacing it; `max` queues every push in order (GitHub's `queue: max`).
MAIN_QUEUE_EACH = "each"
MAIN_QUEUE_SINGLE = "single"
MAIN_QUEUE_MAX = "max"
MAIN_QUEUES = (MAIN_QUEUE_EACH, MAIN_QUEUE_SINGLE, MAIN_QUEUE_MAX)


def _ci_main_queue(section: object) -> str:
    """si#1075: `ci: main_queue:` as written, "" when unwritten. A DIAGNOSIS: any other value would leave one run
    per push without a word, so "nothing asked" and "asked wrongly" would be one outcome."""
    value = section.get("main_queue") if isinstance(section, Mapping) else None
    if value is None:
        return ""
    if not isinstance(value, str) or value not in MAIN_QUEUES:
        raise ValueError(
            f"`ci: main_queue: {json.dumps(value, default=str)}` - `ci: main_queue:` is `{MAIN_QUEUE_EACH}` (every "
            f"push to the default branch gets its own run, the default), `{MAIN_QUEUE_SINGLE}` (of the push runs "
            f"waiting behind one in progress only the newest runs) or `{MAIN_QUEUE_MAX}` (every push runs, queued "
            f"in order)")
    return value


#: si#1058 (netctl#935): `ci: trigger:`, in GitHub's event words. `pull_request` starts the derived ci.yml on a pull
#: request's events and on a push to the default branch (si#858, and what an unwritten key means); `push` starts it on
#: a push to any branch and on no pull request event, one run per push.
TRIGGER_PULL_REQUEST = "pull_request"
TRIGGER_PUSH = "push"
TRIGGERS = (TRIGGER_PULL_REQUEST, TRIGGER_PUSH)


def _ci_trigger(section: object) -> str:
    """si#1058: `ci: trigger:` as written, "" when unwritten. A DIAGNOSIS: any other value would leave the pull
    request trigger in place without a word, so "nothing asked" and "asked wrongly" would be one outcome."""
    value = section.get("trigger") if isinstance(section, Mapping) else None
    if value is None:
        return ""
    if not isinstance(value, str) or value not in TRIGGERS:
        raise ValueError(
            f"`ci: trigger: {json.dumps(value, default=str)}` - `ci: trigger:` is `{TRIGGER_PULL_REQUEST}` (a pull "
            f"request's events and a push to the default branch start ci.yml, the default) or `{TRIGGER_PUSH}` (a "
            f"push to any branch starts it, and no pull request event does)")
    return value


def _ci_take_over(section: object) -> bool:
    """si#1436: `ci: take_over:`, False when unwritten. A DIAGNOSIS: a quoted "false" is true to Python, and CI would then
    skip the work somebody asked it to do."""
    value = section.get("take_over") if isinstance(section, Mapping) else None
    if value is None:
        return False
    if not isinstance(value, bool):
        raise ValueError(
            f"`ci: take_over: {json.dumps(value, default=str)}` - `ci: take_over:` is `true` (a push to the default branch "
            f"takes over a green run of ci.yml for the same content instead of running its jobs again) or `false` (every "
            f"push runs them, the default)")
    return value


def _ci_after_take_over(value: object, where: str) -> bool | None:
    """si#1436: `ci: after_take_over:`, `true` or unwritten. A DIAGNOSIS: `false` would read as a way to take the mark off a
    command the catalogue marks (`artifactschema.READS_HISTORY`), and nothing does that."""
    if value is None or value is True:
        return value
    raise ValueError(
        f"'{where}' declares `ci: after_take_over: {json.dumps(value, default=str)}`. The key is `true` or left out: it says "
        f"that the command reads more than the content of the commit, so ci.yml runs it even where `ci: take_over:` took over "
        f"another run")


def _ci_registry(value: object, where: str) -> bool | None:
    """si#1486: `ci: registry:`, `true` or unwritten. A DIAGNOSIS: `false` would read as a way to take the login off a job whose
    commands name an image on ghcr.io, and that job could not pull it."""
    if value is None or value is True:
        return value
    raise ValueError(
        f"'{where}' declares `ci: registry: {json.dumps(value, default=str)}`. The key is `true` or left out: it says that the "
        f"command pulls an image from ghcr.io that its `with: image:` does not name, so its derived job logs in")


def _ci_prepare(section: object, tasks: Mapping[str, Mapping[str, TaskBase]]) -> tuple[str, ...]:
    """si#992: `ci: prepare:`, the tasks every derived job runs before its leaves, as their command words.

    Each entry is resolved against the MERGED tree, so a command the catalogue places (`support install`) is as
    nameable as one the product wrote. Both refusals are DIAGNOSES: a value that is not a non-empty list of words
    names no command to run (an empty list says nothing, as an empty `ci: skip:` does), and a word the tree does
    not hold would render a step that fails on every run."""
    value = section.get("prepare") if isinstance(section, Mapping) else None
    if value is None:
        return ()
    if not isinstance(value, list) or not value or not all(isinstance(entry, str) and entry.strip()
                                                           for entry in value):
        raise ValueError(
            f"`ci: prepare: {json.dumps(value, default=str)}` - `ci: prepare:` is a non-empty list of commands, "
            f"each as you type it after the launcher, e.g. `prepare: [support install]`")
    known = {f"{group.replace('.', ' ')} {name}" for group, members in tasks.items() for name in members}
    words = tuple(" ".join(entry.split()) for entry in value)
    for entry in words:
        if entry not in known:
            raise ValueError(
                f"`ci: prepare:` names `{entry}`, which is no command of this manifest. Name a command as you "
                f"type it after the launcher (`support install`), or place the one you meant")
    return words


def _ci_cadence(value: object, where: str) -> str:
    """si#860: `nightly`, `manual` or a five-field cron string, "" when unwritten. A cron is normalised to
    single spaces. Its count is checked first, then each field's alphabet (final review): digits, `*`, `,`,
    `-` and `/`, and month or weekday names in the fourth and fifth field. Five English words have the right
    count and would reach GitHub, which rejects the file, not the leaf; and no quote can reach the job gate
    the cron is written into (`cipipeline._SCHEDULE_GATE`). Ranges and steps are GitHub's to rule on."""
    if value is None:
        return ""
    if not (isinstance(value, str) and (value.strip() in ("nightly", "manual") or len(value.split()) == 5)):
        raise ValueError(
            f"'{where}' declares `ci: cadence: {json.dumps(value, default=str)}`. `ci: cadence:` is `nightly`, "
            f"`manual` or a cron string of five whitespace-separated fields, e.g. \"17 2 * * *\"")
    fields = value.split()
    for at, field in enumerate(fields if len(fields) == 5 else ()):
        bare = field.upper()
        for name in _CRON_NAMES.get(at, ()):
            bare = bare.replace(name, "0")
        if not re.fullmatch(r"[0-9*,/-]+", bare):
            names = f", or {'month' if at == 3 else 'weekday'} names" if at in _CRON_NAMES else ""
            raise ValueError(
                f"'{where}' declares `ci: cadence: {json.dumps(value)}`, and its {_CRON_FIELDS[at]} field "
                f"`{field}` is not cron: a `ci: cadence:` field holds digits, `*`, `,`, `-` and `/`{names}, e.g. \"17 2 * * *\" "
                f"or \"0 3 * JAN-MAR MON-FRI\"")
    return " ".join(fields)


def _ci_platforms(value: object, where: str, key: str = "platforms") -> tuple[str, ...]:
    """si#860: the kernel's platform cells a leaf runs in, in the order written, () when unwritten. si#1286: or, under
    the `key` `cells`, the release's cells a later job takes files from."""
    if value is None:
        return ()
    if not isinstance(value, list) or not value or len({str(name) for name in value}) != len(value):
        raise ValueError(
            f"'{where}' declares `ci: {key}: {json.dumps(value, default=str)}`. `ci: {key}:` is a "
            f"non-empty list of distinct cells, e.g. `[linux-x64, windows-x64]`")
    unknown = [str(name) for name in value if str(name) not in workflowschema.PLATFORMS]
    if unknown:
        raise ValueError(
            f"'{where}' declares `ci: {key}:` {', '.join(unknown)}, which is no platform cell this kernel "
            f"knows. The cells are {', '.join(workflowschema.PLATFORMS)}")
    return tuple(str(name) for name in value)


#: si#1018: the variable the launcher reads its route from (launch.sh.j2, launch.cmd.j2), and the routes a
#: `ci: routes:` cell can name. `auto` is the launcher's default, resolved to one of the two on the machine, and
#: `inside` is the value the container route sets on the way in, which no caller types.
ROUTE_VARIABLE = "DELIVERY_ROUTE"
ROUTES = ("venv", "container")


def _ci_routes(value: object, where: str) -> tuple[str, ...]:
    """si#1018: the launcher routes a leaf runs on, a cell each, in the order written, () when unwritten."""
    if value is None:
        return ()
    if not isinstance(value, list) or not value or len({str(name) for name in value}) != len(value):
        raise ValueError(
            f"'{where}' declares `ci: routes: {json.dumps(value, default=str)}`. `ci: routes:` is a non-empty "
            f"list of distinct launcher routes, e.g. `[venv, container]`")
    unknown = [str(name) for name in value if str(name) not in ROUTES]
    if unknown:
        raise ValueError(
            f"'{where}' declares `ci: routes:` {', '.join(unknown)}, which is no route a cell can name. The "
            f"routes are {', '.join(ROUTES)}: `auto` resolves to one of them on the machine, and `inside` is the "
            f"container route's own")
    return tuple(str(name) for name in value)


def _ci_python(value: object, where: str) -> tuple[str, ...]:
    """si#860: the interpreter versions a leaf runs once more on, in the order written, () when unwritten."""
    if value is None:
        return ()
    if isinstance(value, list) and any(not isinstance(version, str) for version in value):
        raise ValueError(
            f"'{where}' declares `ci: python: {json.dumps(value, default=str)}`, and a version is a string: "
            f"3.10 unquoted reads as 3.1: quote the version, as `python: [\"3.10\"]`")
    # Stripped before the duplicate check (final review): " 3.14" is the version 3.14.
    versions = [version.strip() for version in value] if isinstance(value, list) else []
    if not versions or not all(versions) or len(set(versions)) != len(versions):
        raise ValueError(
            f"'{where}' declares `ci: python: {json.dumps(value, default=str)}`. `ci: python:` is a non-empty "
            f"list of distinct versions, e.g. `[\"3.14\"]`")
    return tuple(versions)


def _ci_timeout(value: object, where: str, key: str = "timeout_minutes") -> int | None:
    """si#860: the leaf's time limit in minutes, None when unwritten. `key` is the key as written, so a release
    aggregate's `artifacts_timeout_minutes:` (si#1084) is named as such."""
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise ValueError(
            f"'{where}' declares `ci: {key}: {json.dumps(value, default=str)}`. "
            f"`ci: {key}:` is a positive whole number of minutes")
    return value


def _ci_emulates(value: object, where: str, key: str = "emulates") -> tuple[str, ...]:
    """si#860: the platforms a job registers an emulator for before this leaf, () when unwritten. The spelling
    is `runners.spelt_for_buildx`, the one a workflow's `emulates:` took (si#570) until si#862 moved it here.
    si#1321: `key: native` is read the same way."""
    if value is None:
        return ()
    if not runners.spelt_for_buildx(value):
        raise ValueError(
            f"'{where}' declares `ci: {key}: {json.dumps(value, default=str)}`. `ci: {key}:` is a "
            f"non-empty list of platforms as buildx spells them, e.g. `[linux/arm64]`")
    return tuple(value)


def _ci_params(value: object, where: str) -> dict[str, str | EnvValue]:
    """si#863: the parameters a derived CI step hands this leaf, {} when unwritten. A pin a person typing the
    command never gets: si#368's `platform: linux/amd64` on `build image`, which a `with:` would have pinned
    for the release too. Each value takes a declared step's `params:` form, read by its own reader
    (`work.param_value`): a scalar, or `{ env: NAME }`. The names are `_validate_param_bindings`'s, and
    the rendering `workflowgen._parameters`', which also refuses, per job, a variable nothing there sets."""
    if value is None:
        return {}
    if not isinstance(value, Mapping) or not value:
        raise ValueError(
            f"'{where}' declares `ci: params: {json.dumps(value, default=str)}`. `ci: params:` is a non-empty "
            f"mapping of parameter names to values, e.g. `{{ platform: linux/amd64 }}`")
    return {str(key): param_value(item, where=f"'{where}', `ci: params: {key}`")
            for key, item in value.items()}


#: The coordinate that fetches a declared file, and the only one a mirror's token is derived for (si#1299).
FETCH = "build:fetch"
#: The coordinates that run an image's build, and the only ones its `secrets:` are handed to (si#1360).
BUILDS_AN_IMAGE: tuple[str, ...] = ("build:image", "release:image")
#: The coordinate that builds the website, and the only one an include's token is derived for (si#1298).
SITE = "build:site"
#: The coordinates whose `with: also:` names further tags of the digest they push (si#994, si#1163).
TAKES_ALSO: tuple[str, ...] = ("release:image", "release:artifact")


def _reads_its_mirror(task: TaskBase, mirrored: frozenset[str]) -> TaskBase:
    """`task`, with `token: github` where it fetches one of `mirrored` and declares no token (si#1299). Derived and
    not the catalogue's, so a fetch of a public file runs without a token it has no use for."""
    if (isinstance(task, Task) and task.command == FETCH and not task.token
            and any(isinstance(name, str) and name in mirrored
                    for name in (task.with_.get("name"), task.ci.params.get("name")))):
        return replace(task, token="github")
    return task


def _reads_its_secret(task: TaskBase, named: Mapping[str, str]) -> TaskBase:
    """`task`, with the secret its entry's `token_from:` names among its `env: pass:` names where it fetches one
    (si#1057), so the name goes the one way they go: into the derived step's `env:` from the secret of its name, past
    `launcherenv.confine`, and registered before the body runs. A command that pins no entry may be asked for any, by
    hand alone (a derived step without one is refused), and keeps every name."""
    if not isinstance(task, Task) or task.command != FETCH:
        return task
    pinned = [name for name in (task.with_.get("name"), task.ci.params.get("name")) if name]
    wanted = [named[name] for name in pinned if isinstance(name, str) and name in named] if pinned else named.values()
    return replace(task, env_pass=tuple(dict.fromkeys((*task.env_pass, *wanted))))


def _reads_its_build_secrets(task: TaskBase, named: Mapping[str, tuple[str, ...]], baked: frozenset[str]) -> TaskBase:
    """`task`, with the secrets its image's `secrets:` names among its `env: pass:` names where it builds one
    (si#1360), the way `_reads_its_secret` hands a fetch its own. `release:image` builds too, where it pushes several
    platforms (`baked`) out of the builder and not from an archive. GITHUB_TOKEN stays out: the two commands are
    `token: github`, which hands it over already."""
    if not isinstance(task, Task) or task.command not in BUILDS_AN_IMAGE:
        return task
    port = "consumes" if task.command == "release:image" else "produces"
    images = [*getattr(task, port).get("image", ()), task.with_.get("name")]
    if task.command == "release:image" and task.consumes.get("archive"):
        return task
    wanted = [each for name in images if isinstance(name, str) and (task.command == "build:image" or name in baked)
              for each in named.get(name, ()) if each != "GITHUB_TOKEN"]
    return replace(task, env_pass=tuple(dict.fromkeys((*task.env_pass, *wanted)))) if wanted else task


def _reads_its_includes(task: TaskBase, included: bool) -> TaskBase:
    """`task`, with `token: github` where it builds the site, the site includes an artifact from GitHub Packages
    (`included`) and the command declares no token (si#1298). Derived and not the catalogue's, as a mirror's token
    is: a site that includes nothing is built without a token it has no use for. `cipipeline.scopes_of` gives the
    job `packages: read` beside it."""
    if isinstance(task, Task) and task.command == SITE and included and not task.token:
        return replace(task, token="github")
    return task


def _token_reads(spec: "_TaskSpecModel", where: str, aggregate: bool) -> tuple[str, ...]:
    """si#1451: `token_reads:`, the scopes the run's token reads for this task beside the repository's contents. Names alone
    and no `packages: read`, so that a write is not written down by a slip."""
    value = spec.token_reads
    if value is None or value == []:
        return ()
    said = json.dumps(value, default=str)
    if "write" in said:
        raise ValueError(
            f"'{where}' says `token_reads: {said}`, and that names a write: the key says what the run's token READS and nothing "
            f"else, `token_reads: [packages]`. A job that writes is derived from a command of the catalogue that publishes, "
            f"such as `release:maven`; for another one, write the job yourself under `workflows:`")
    if not isinstance(value, list) or not all(isinstance(scope, str) for scope in value):
        raise ValueError(f"'{where}' says `token_reads: {said}`; it is a list of names, `token_reads: [packages]`")
    for scope in value:
        if scope not in TOKEN_SCOPES:
            raise ValueError(f"'{where}' says `token_reads:` and names '{scope}', which is no scope a token can read. There are "
                             f"{', '.join(TOKEN_SCOPES)}")
    if aggregate:
        raise ValueError(
            f"aggregate '{where}' says `token_reads:`, and an aggregate holds no token: each task it plans gets its own. "
            f"Say `token: github` and `token_reads:` on the task that reads")
    if spec.token != "github":
        raise ValueError(
            f"task '{where}' says `token_reads:` and {f'`token: {spec.token}`' if spec.token else 'no `token: github`'}. The "
            f"scopes are those of the run's own token, so nothing would read with them. Write `token: github` beside it, or "
            f"take it out; what its command says is taken out on the task with `token_reads: []`")
    return tuple(dict.fromkeys(value))


def _test_kind(spec: "_TaskSpecModel", where: str, aggregate: bool) -> testlevels.Kind:
    """si#450: what a task says of the test it is. Not on an aggregate: its members are the tests."""
    said = {key: value for key, value in ((testlevels.LEVEL, spec.level), (testlevels.TYPE, spec.type)) if value is not None}
    if said and aggregate:
        raise ValueError(f"task '{where}' declares `{next(iter(said))}:` and tests nothing itself: it plans "
                         f"{', '.join(spec.depends_on)}. Write it on the tests among them")
    return testlevels.kind_of(said)


def _task(spec: "_TaskSpecModel", group: str, name: str, taxonomy: CommandTaxonomy,
             areas: dict[str, str], product_commands: dict) -> TaskBase:
    """The object of the class a validated spec's kind names (si#400 4d), carrying only that kind's fields:
    an aggregate that names its release bundle is a `ReleaseTask`, any other one an `AggregateTask`;
    a task with a command in an env-first group is a `Deploy`, any other one a `Task`. Only a task with a COMMAND
    is a `Deploy` - an aggregate in `deploy` stays an aggregate, as `simplon.pipeline` has it. Env-first is
    the taxonomy's answer, the one the CLI gates with, so a node marked `env_first:` below the top counts.

    `spec` first: the refusal census records a rule's first argument as the population it rules on."""
    common: dict[str, Any] = {"help": spec.help, "hidden": spec.hidden, "unattended": spec.unattended}
    # si#1126: a task with a command that also plans (`impl` and `depends_on`) is a `Task` carrying the plan:
    # everything below that tells the kinds apart reads it as the leaf it is.
    aggregate = bool(spec.depends_on) and not spec.impl
    # si#492: only a task with a command carries `env:` - an aggregate runs no `toolchain:run` line, so it passes
    # nothing of its own and each member keeps its own list. Written on an aggregate it would reach nothing,
    # so it is refused (Marco, 2026-11-11).
    if aggregate and spec.env is not None:
        raise ValueError(
            f"aggregate '{group.replace('.', ' ')} {name}' declares `env:`, and an aggregate runs no "
            f"`toolchain:run` line of its own, so the names would reach nothing - declare `env: {{ pass: "
            f"[...] }}` on the member commands whose toolchain needs them")
    token_reads = _token_reads(spec, f"{group.replace('.', ' ')} {name}", aggregate)
    kind_of = _test_kind(spec, f"{group.replace('.', ' ')} {name}", aggregate)
    env_pass = launcherenv.of_command(spec.env, f"{group.replace('.', ' ')} {name}")
    top = group.split(".", 1)[0]
    ci_leaf = areas.get(top) == "ci" and top in ("build", "test") and not taxonomy.group_requires_env(group)
    release = aggregate and bool(spec.produces)
    publishing = aggregate and not spec.produces and (areas.get(top), top) == ("ci", "release")
    promoting = not aggregate and bool(spec.publishes) and (areas.get(top), top) == ("ci", "release")
    ci_skip = _ci_skip(spec, f"{group.replace('.', ' ')} {name}", ci_leaf, release, publishing, promoting,
                       aggregate=aggregate)
    ci = CiVariant() if release else _ci_variant(spec, f"{group.replace('.', ' ')} {name}")
    if ci_skip:
        # si#1098: `_ci_skip` has let `cadence:` stand beside `skip:` only as `tag`.
        ci = CiVariant(skip=ci_skip, cadence=ON_TAG if isinstance(spec.ci, Mapping) and "cadence" in spec.ci else "")
    if aggregate:
        planned: dict[str, Any] = {"depends_on": spec.depends_on, "passes": spec.passes,
                                   "stop_on_failure": spec.stop_on_failure, "parallel": spec.parallel,
                                   "keep_awake": spec.keep_awake}
        if not spec.produces:
            words = f"{group.replace('.', ' ')} {name}"
            ci_of: CiSection | None = _ci_matrix(spec, words)
            return AggregateTask(**common, **planned, ci=ci_of)
        # Rule 8 (spec C.4): a `ReleaseTask` holds ONE bundle by name, so a `produces:` it cannot hold is
        # refused here, where the written map is still in hand. Placement first: a misplaced aggregate's
        # fix is to drop `produces:`, and naming its shape first would send the reader to reshape it (final
        # review of 4d). What the bundle must be stays in `ports._check_bundles`.
        if (areas.get(top), top) != ("ci", "release"):
            raise ValueError(
                f"aggregate '{group} {name}' names an output, and only an aggregate under `ci: release:` does - "
                f"its one output is the release bundle")
        if list(spec.produces) != ["release"] or len(spec.produces["release"]) != 1:
            raise ValueError(
                f"aggregate '{group} {name}' names {', '.join(spec.produces)}: a release "
                f"aggregate names exactly one output, `produces: {{ release: <artifact> }}`")
        return ReleaseTask(**common, **planned, release=spec.produces["release"][0],
                           ci=_ci_release(spec, f"{group.replace('.', ' ')} {name}"))
    kind = Deploy if taxonomy.group_requires_env(group) else Task
    if spec.advisory and not aggregate and spec.publishes:
        # si#1248 point 5 (Marco, 2026-12-18): a release whose publish is tolerated is no release - the run would go
        # green past an act that cannot be taken back and did not happen, or happened half.
        raise ValueError(
            f"task '{group.replace('.', ' ')} {name}' publishes, and `advisory` would tolerate its red: a release "
            f"whose publish failed would end green. Take `advisory` off it")
    if spec.advisory and kind is Deploy:
        # Review of si#1248: si#1248's rule that a command which decides may not depend on an advisory one, reached
        # through the job rather than an artifact. A deploy prepares its job: every later leaf waits for its step's
        # success (si#861 decision 6), so a tolerated red deploy would skip every deciding leaf and end green.
        raise ValueError(
            f"task '{group.replace('.', ' ')} {name}' is a deploy, and every later leaf of its job waits for it: "
            f"`advisory` there would tolerate a failed deploy, skip every leaf after it and leave the job green. Take "
            f"`advisory` off it; mark the checks after it advisory instead")
    return kind(**common, impl=spec.impl, passthrough_args=spec.passthrough_args, with_=spec.with_,
                depends_on=spec.depends_on, passes=spec.passes, stop_on_failure=spec.stop_on_failure,
                parallel=spec.parallel, keep_awake=spec.keep_awake,
                publishes=bool(spec.publishes), publishes_said=spec.publishes is not None, after_all=spec.after_all, before_all=spec.before_all, advisory=spec.advisory, level=kind_of.level, type=kind_of.type, token=spec.token, token_reads=token_reads, env_pass=env_pass,
                ci=ci, command=spec.command, produces=spec.produces, consumes=spec.consumes,
                ports=ports.of(spec.command, product_commands) if spec.command else (),
                params={pname: ParamPresentation(help=p.help, short=p.short, argument=p.argument,
                                                 metavar=p.metavar, short_first=p.short_first)
                        for pname, p in spec.params.items()})


def _catalogue_tree(declared: dict[str, dict],
                    members: dict[str, tuple[str, ...]]) -> dict[str, TaxonomyNode]:
    """Build the NESTED part of the tree from a `taxonomy:` block, attaching each group's members.

    A group's members are declared under its dotted PATH in `groups:` (`support.git`), so a node's
    commands are looked up by the path this recursion has walked, not by its bare name.

    `help:` is carried onto the node rather than read and dropped (si#75). `merge` has always folded the
    product's tree onto the catalogue's before this runs, so this one line is the whole path for BOTH
    sources: a platform group's wording and - where no catalogue owns the group, the only case in which
    `merge` lets a manifest state its own shape - the product's.
    """
    def build(spec: dict[str, dict], prefix: str) -> dict[str, TaxonomyNode]:
        out: dict[str, TaxonomyNode] = {}
        for name, node in spec.items():
            here = f"{prefix}.{name}" if prefix else name
            out[name] = TaxonomyNode(name=name,
                                     tasks=members.get(here, ()),
                                     groups=build(node.get("groups", {}) or {}, here),
                                     env_first=bool(node.get("env_first", False)),
                                     help=str(node.get("help") or ""))
        return out

    return build(declared, "")


def _flat_tree(members: dict[str, tuple[str, ...]],
               declared: frozenset[str] = frozenset()) -> dict[str, TaxonomyNode]:
    """The depth-1 tree for every BARE `groups:` key that the manifest's own `taxonomy:` block does not
    already declare - the product's plain top-level groups.

    A DOTTED key (`support.git`) names members of a node the taxonomy block already built, so it is not a
    top-level group and is skipped here.

    `declared` is what makes a group with BOTH members and children expressible (netctl#1444, plan 5):
    `support` holds eight of its own commands under a bare `groups:` key AND parents `support.git`, so it
    must appear in the taxonomy block. Emitting it here as well produced two nodes of the same name and
    merge_trees() rejected them as a contradiction - reporting that "the catalogue owns it" when no
    catalogue was involved and both halves came from the same file. Its own members are not lost by the
    skip: `_catalogue_tree` attaches them by PATH, so `members["support"]` lands on the declared node.

    The merge rule still catches what it was written for, a group owned by the CATALOGUE and redeclared by
    the product, because that clash is between two files rather than two sections of one.
    """
    return {name: TaxonomyNode(name=name, tasks=cmds)
            for name, cmds in members.items() if "." not in name and name not in declared}


def _enforce_the_catalogue_owns_the_groups(members: dict[str, tuple[str, ...]],
                                           product_taxonomy: dict[str, dict],
                                           catalogue_taxonomy: dict[str, dict]) -> None:
    """Once the catalogue shapes the loop, it owns which groups EXIST - not merely what they look like.

    netctl#1444 moved the `taxonomy:` block onto the platform so every *ctl product runs the same
    build -> test -> release -> deploy -> monitor loop. It stopped one step short: a product could still
    invent a top-level group by writing a bare `groups:` key nobody had declared, and `_flat_tree` would
    dutifully emit a node for it. Shape without existence is most of the value gone - the promise is that
    a person moving between two products finds the same groups with the same general commands in them, and a
    product that can put `lint` beside `test` or `ci` beside `build` has broken exactly that promise.

    THE FOUR GROUPS THAT ARGUMENT NAMED ARE GONE, AND THAT IS NOT AN ARGUMENT AGAINST THE RULE (si#53).
    This paragraph used to end "biz-cockpit declares four such groups today (netctl#1462)", and it had
    stopped being true: measured 2026-09-08 through the GitHub API over every reachable manifest - this
    kernel's own and the five then in `surface.CONSUMERS` - not one declares a group the catalogue does not,
    biz-cockpit included (build, deploy, monitor, release, test, every one the catalogue's). A docstring
    that keeps
    citing a violation nobody can reproduce is a second source that lies, which is why it is corrected
    here rather than left as colour.

    Zero violations is what a STRUCTURAL PROMISE looks like when it is kept, not a guard with nothing
    left to guard. The owner weighed exactly that in si#53 and kept the rule: it is the sentence the
    fixed vocabulary rests on - the groups belong to the platform - and striking it would withdraw the
    promise rather than retire an idle watchman. The distinction is worth stating because CLAUDE.md's
    third question ("would deleting be cheaper than guarding?") reads the other way if you only look at
    the count.

    Two things are refused, and the second is what makes the first stick:

      - a bare `groups:` key the catalogue's taxonomy does not declare;
      - the product's OWN `taxonomy:` block, in full. It is the loophole: a product free to declare its
        own shape can declare anything and then pass a check that asks only whether SOME taxonomy knows
        the group. Refusing it outright is the only version of this rule that holds.

    What stays wide open is the thing products actually need - adding TASKS. A product contributes members
    to a platform group exactly as before, including commands the catalogue has never heard of, which is
    how a product-specific body lives in a shared group.

    Dotted keys are not checked here. `support.git` names members of a node the catalogue already built,
    and `load()` validates every dotted key against the finished tree straight after this - a check that
    predates the lock and is strictly stronger for that case.

    The whole rule is conditional on the catalogue declaring a taxonomy. A product on a commands-only
    catalogue, and every fixture that parses a manifest with no catalogue at all, keeps today's freedom -
    which is what lets a product adopt the shape in its own time rather than in one jump.
    """
    if product_taxonomy:
        raise ValueError(
            "a product manifest may not declare `taxonomy:` when the catalogue declares one: the platform "
            "owns the CI/CD loop's shape so every product runs the same one (declared here: "
            f"{', '.join(sorted(product_taxonomy))}). Contribute MEMBERS through `ci:`, `cd:` or "
            "`support:` instead, or add the group to the catalogue's `taxonomy:`, where every product "
            "gets it")

    unknown = sorted(name for name in members if "." not in name and name not in catalogue_taxonomy)
    if unknown:
        # Unreachable from a product since the tree form: `load` hands in the taxonomy LOWERED from the
        # merged tree whose `flat` gave `members`, and `merge`'s lock (`ci: x:` named where it is
        # written) refuses a group the catalogue lacks before this runs. Kept as the guard.
        raise ValueError(
            f"groups entry '{unknown[0]}' names a group the catalogue's `groups:` does not declare"
            + (f" (also: {', '.join(unknown[1:])})" if len(unknown) > 1 else "")
            + f". The platform owns which groups exist, so that the same groups and the same general "
              f"tasks are there in every product. Available: {', '.join(sorted(catalogue_taxonomy))}. "
              f"Either put these tasks in one of those, or declare the new group in the catalogue's "
              f"`groups:` - once, for everybody")


def _check_also(tasks: dict[str, dict[str, TaskBase]]) -> None:
    """Refuse a `with: also:` that is no list of tags (si#1163). A DIAGNOSIS: `also: latest` is a string, and the
    publish would go through it letter by letter and set the tags l, a, t, e and s, green. An empty list names no
    further tag, which is what it says."""
    for group, members in tasks.items():
        for name, spec in members.items():
            if not isinstance(spec, Task) or spec.command not in TAKES_ALSO or "also" not in (spec.with_ or {}):
                continue
            also = spec.with_["also"]
            if not isinstance(also, list) or not all(isinstance(tag, str) and tag.strip() for tag in also):
                raise ValueError(
                    f"`{group} {name}` declares `with: also: {json.dumps(also, default=str)}`, and `also:` is a list "
                    f"of tags, each a non-empty string - write `with: {{ also: [latest] }}`")


def _validate_param_bindings(tasks: dict[str, dict[str, TaskBase]]) -> None:
    """Reject a `with:` or `params:` key that is not a parameter of the command's impl.

    This is the check that makes both blocks worth having: without it a typo is a silently ignored
    override, or a help text the author wrote and no user will ever see - which is the failure mode the
    generator exists to remove. It costs an IMPORT of every impl that binds one, which is why it is
    opt-in - the pure-parse tests must stay import-free - and why the generator always turns it on.

    Both maps are checked against ONE walk of the signature rather than two, so they cannot come to
    disagree about what a parameter is.
    """
    from simplon.manifest import signatures      # lazy: taskgen/signatures must not be a load-time dependency

    for group, members in tasks.items():
        for name, spec in members.items():
            # si#863: a leaf's `ci: params:` names parameters too, and a typo there would fail a derived step.
            if not isinstance(spec, Task) or not (spec.with_ or spec.params or spec.ci.params):
                continue
            body = work.body_of(spec, where=f"{group} {name}")
            # BINDABLE parameters only, the same set the generator will substitute into. Using every
            # signature name accepted `with: {c: ...}` - binding the CLI context, the likeliest real
            # typo - and the generator then discarded it silently.
            params = {p.name for p in signatures.bindable(body)}
            unknown = sorted((set(spec.with_) | set(spec.params) | set(spec.ci.params)) - params)
            if unknown:
                raise ValueError(
                    f"`{group} {name}` binds key(s) {', '.join(unknown)} that are not parameters "
                    f"of {spec.impl} (it takes: {', '.join(sorted(params)) or 'none'})"
                    f"{signatures.instead(spec.impl, unknown)}")
            signatures.check_pinned_types(signatures.bindable(body), spec.with_ or {},
                                          where=f"`{group} {name}`", impl=spec.impl)


def resolve_impl(spec: Task) -> Callable[..., object]:
    """The callable the CLI runs for a leaf: its command class's `run` (si#400 4c, `work.body_of`) - where the
    manifest's declarative reference becomes real code. Raises a clear ValueError if the module cannot be
    imported, the attribute is missing, or it is no body at all (so a stale ref fails loudly, not silently).
    """
    return work.body_of(spec, where=f"impl '{spec.impl}'")
