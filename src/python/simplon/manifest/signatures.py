"""What a manifest may bind, and what may be embedded in generated source (netctl#1434).

Two questions the generator and the manifest validator must answer THE SAME WAY, which is why they live
here rather than in either caller: which of a body's parameters are real payload (as opposed to a CLI
context the wrapper supplies), and whether a default value can be written into Python source at all. When the two disagreed, `with: {c: ...}` passed validation and was then silently discarded.
"""
from __future__ import annotations

import ast
import inspect
import keyword
from typing import Callable, Mapping, NamedTuple, Sequence

import click
import yaml

# Parameter names a body uses for the CLI context (a `typer.Context`). Recognised BY NAME rather than
# by position: the kernel's own command bodies do not all take one (simplon.tasks.vcs:push takes
# nothing at all, and vcs:commit's first parameter is its payload), so dropping index 0 unconditionally
# handed a context object to a payload parameter.
CONTEXT_NAMES = frozenset({"c", "ctx", "context"})

# Types whose repr() is valid, stable Python source. Anything else - a datetime PyYAML produced from an
# unquoted date, an Enum, a typer.OptionInfo, any object with the default <... at 0x...> repr - either
# needs an import the generated module does not have or embeds a memory address, which would make the
# render non-deterministic and the drift gate meaningless.
_LITERAL_TYPES = (str, int, float, bool, type(None))


class Parameter(NamedTuple):
    name: str
    default: object          # inspect.Parameter.empty when the parameter is REQUIRED
    required: bool
    annotation: object = inspect.Parameter.empty


# The annotations the generator may write into a wrapper's signature, each alone or with `| None`. Narrow on
# purpose: anything wider would need an import the generated module does not have. Rendering NO annotation is
# not the safe fallback it looks like - Typer infers a parameter's type from its annotation, and an UNANNOTATED
# `dry_run=False` becomes a text option rather than a boolean flag, silently replacing `--dry-run` with
# `--dry-run TEXT`. `list[str]` is what makes Typer render `nargs=-1`; read as a text, `[*argv, *extra]` takes
# the caller's one word apart into letters (si#1336). What falls outside this set is refused where a caller
# hands it a text (`handed`), and turns netctl's CLI-surface golden red.
_ANNOTATIONS: dict[object, str] = {bool: "bool", int: "int", float: "float", str: "str"}
_TYPES: dict[str, object] = {"bool": bool, "int": int, "float": float, "str": str, "list[str]": list[str],
                             "bool | None": bool | None, "int | None": int | None, "float | None": float | None,
                             "str | None": str | None, "list[str] | None": list[str] | None}

# The spellings of a list of words, as the subscripted name reads once `typing.`/`collections.abc.` is off it.
# `Sequence[str]` is one of them: the list Typer hands over is a sequence.
_LISTS = frozenset({"list", "List", "Sequence"})
_MODULES = frozenset({"typing", "t", "abc", "collections.abc"})
# What a text satisfies by itself, so a caller's text is no mistake: `Sequence[str] | str` reads both.
_TAKES_TEXT = frozenset({"str", "object", "Any"})


def _name(node: ast.expr) -> str:
    if isinstance(node, ast.Attribute) and ast.unparse(node.value) in _MODULES:
        return node.attr
    return ast.unparse(node)


def _members(node: ast.expr) -> list[str]:
    """The members of the union `node` spells (one for a plain type), each in the spelling `_TYPES` uses where
    it has one. A quoted annotation, whole or in part and however often quoted, reads as what it quotes."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return _parsed(node.value)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr):
        return _members(node.left) + _members(node.right)
    if isinstance(node, ast.Call) and _name(node.func) == "ForwardRef" and node.args:   # the repr of a quoted part
        return _members(node.args[0])
    if isinstance(node, ast.Subscript):
        of, inside = _name(node.value), node.slice
        if of == "Optional":
            return [*_members(inside), "None"]
        if of == "Union":
            return [m for each in (inside.elts if isinstance(inside, ast.Tuple) else [inside]) for m in _members(each)]
        if of in _LISTS and _members(inside) == ["str"]:
            return ["list[str]"]
    return [_name(node)]


def _parsed(text: str) -> list[str]:
    try:
        return _members(ast.parse(text.strip(), mode="eval").body)
    except SyntaxError:
        return [text]


def source(annotation: object) -> str:
    """An annotation as its source text: a body under `from __future__ import annotations` hands
    `inspect.signature` a string, the others the type itself."""
    return annotation if isinstance(annotation, str) else inspect.formatannotation(annotation)


def _spelling(annotation: object) -> str | None:
    """The `_TYPES` spelling of an annotation however it is written - quoted, `Optional[...]`, `None | ...`,
    `typing.List[str]` - or None when it is none of them. The one reading every consumer shares (si#1336)."""
    if annotation is inspect.Parameter.empty:
        return None
    members = _parsed(source(annotation))
    kinds = sorted(set(members) - {"None"})
    text = " | ".join([*kinds, *(["None"] if "None" in members else [])])
    return text if len(kinds) == 1 and text in _TYPES else None


# The scalar annotations a pinned `with:` value is checked against (si#578). A list is checked for being one
# (`_takes_a_list`, si#1347). Anything else - an unannotated parameter, a type nobody spelt here - is not checked: a
# refusal that guesses is worse than none.
_SCALAR = frozenset({"str", "bool", "int", "float", "str | None", "bool | None"})
_ARTICLE = {"bool": "a bool", "int": "an int", "float": "a float", "str": "a str", "NoneType": "a null"}


def _scalar(annotation: object) -> str | None:
    """The `_SCALAR` spelling of an annotation, or None when it is not one this check rules on."""
    spelling = _spelling(annotation)
    return spelling if spelling in _SCALAR else None


def _takes_a_list(annotation: object) -> bool:
    """Whether an annotation takes a list and nothing else but None, whatever the list holds (si#1347)."""
    if annotation is inspect.Parameter.empty:
        return False
    kinds = {member.partition("[")[0].rpartition(".")[2] for member in _parsed(source(annotation))} - {"None"}
    return bool(kinds) and kinds <= _LISTS


def _list_fault(value: object, param: Parameter, impl: str) -> str | None:
    """Why `value` is no list for a parameter that takes one, with the way out, or None. A null is left to the
    body: many read it as "none given"."""
    if value is None or isinstance(value, (list, tuple)) or not _takes_a_list(param.annotation):
        return None
    got = _ARTICLE.get(type(value).__name__, f"a {type(value).__name__}")
    if annotation(param) is None or isinstance(value, Mapping):
        way_out = f"write a list, as `{source(param.annotation)}` says"
    else:
        text = str(value).lower() if isinstance(value, bool) else str(value)
        words = yaml.safe_dump([text], default_flow_style=True, width=float("inf")).strip()
        way_out = f"write `{param.name}: {words}`"
    return f"{param.name}: {value!r}, {got}, but {impl} takes a list there - {way_out}"


def _fits(value: object, want: str) -> bool:
    if want == "str | None":
        return value is None or isinstance(value, str)
    if want == "str":
        return isinstance(value, str)
    if want == "bool | None":
        return value is None or isinstance(value, bool)
    if want == "bool":
        return isinstance(value, bool)
    if want == "int":
        return isinstance(value, int) and not isinstance(value, bool)
    return isinstance(value, (int, float)) and not isinstance(value, bool)       # float


def check_pinned_types(params: list[Parameter], pinned: Mapping[str, object], *, where: str,
                       impl: str) -> None:
    """Refuse a pinned `with:` value whose type contradicts the body parameter's scalar annotation (si#578).

    A DIAGNOSIS. Nothing between the manifest and the body converts a value: PyYAML types an unquoted
    `true` as a bool, and `with: { bootstrap: true }` reached `bootstrap: str` as Python True and died in
    `.strip()` as a traceback naming neither the command nor the key. Every seam that checks a `with:` KEY
    calls this too, so the same manifest line gets the same answer wherever it is run.

    And a value that is no list where the body takes one (si#1347): `with: { extra: "x.db" }` reached `deploy:run`
    as a text, and `[*argv, *extra]` took it apart into letters.
    """
    by_name = {p.name: p for p in params}
    wrong = []
    for name, value in pinned.items():
        no_list = _list_fault(value, by_name[name], impl) if name in by_name else None
        if no_list:
            wrong.append(no_list)
            continue
        want = _scalar(by_name[name].annotation) if name in by_name else None
        if want is None or _fits(value, want):
            continue
        got = _ARTICLE.get(type(value).__name__, f"a {type(value).__name__}")
        if want.startswith("str"):
            text = str(value).lower() if isinstance(value, bool) else str(value)
            way_out = f'quote it in the manifest: `{name}: "{text}"`'
        elif want.startswith("bool"):
            way_out = "write true or false unquoted"
        else:
            way_out = "write the number unquoted"
        wrong.append(f"{name}: {value!r}, {got}, but {impl} takes {_ARTICLE[want.split(' ')[0]]} there - "
                     f"{way_out}")
    if wrong:
        raise ValueError(f"{where} pins {'; '.join(wrong)}")


def takes_context(body: Callable[..., object]) -> bool:
    """True iff the body's first parameter is named like a CLI context."""
    params = list(inspect.signature(body).parameters.values())
    return bool(params) and params[0].name in CONTEXT_NAMES


#: A parameter that went, by body, and what to write instead. Both refusals of an unknown `with:` key say it.
GONE = {("simplon.tasks.test_asciidoc:TestAsciidoc", "image"): "delete `image:`: since si#1499 simplon names the image, the one `build:documents` "
                                                   "renders in"}


def instead(impl: str, names: Sequence[str]) -> str:
    """What to write for those of `names` that went, as the end of a sentence; empty where none did."""
    return "".join(f" - {GONE[impl, name]}" for name in names if (impl, name) in GONE)


def bindable(body: Callable[..., object]) -> list[Parameter]:
    """The body's payload parameters: everything except a leading context and any *args / **kwargs.

    *args is dropped deliberately. Neither Click nor Typer binds a variadic to a parameter, so a variadic
    body yields a command with no declared parameters; such commands are `passthrough_args` and their raw
    tail reaches the body through `ctx.args`, which the per-command context settings allow.
    """
    out: list[Parameter] = []
    for index, param in enumerate(inspect.signature(body).parameters.values()):
        if index == 0 and param.name in CONTEXT_NAMES:
            continue
        if param.kind in (param.VAR_POSITIONAL, param.VAR_KEYWORD):
            continue
        out.append(Parameter(name=param.name, default=param.default,
                             required=param.default is param.empty,
                             annotation=param.annotation))
    return out


def literal(value: object, *, where: str) -> str:
    """`value` as Python source, or a ValueError naming why it cannot be written.

    Rejecting is the point. A value that cannot be rendered as a literal would otherwise produce a module
    that fails at import, or one whose text changes between processes - and `check()` compares text, so a
    non-deterministic render turns the drift gate into a permanent false green.
    """
    if isinstance(value, _LITERAL_TYPES):
        if isinstance(value, float) and (value != value or value in (float("inf"), float("-inf"))):
            raise ValueError(f"{where}: {value!r} has no literal form in Python source")
        return repr(value)
    if isinstance(value, (list, tuple)):
        inner = ", ".join(literal(item, where=where) for item in value)
        return f"[{inner}]" if isinstance(value, list) else f"({inner},)" if len(value) == 1 else f"({inner})"
    if isinstance(value, dict):
        pairs = ", ".join(f"{literal(k, where=where)}: {literal(v, where=where)}"
                          for k, v in value.items())
        return "{" + pairs + "}"
    raise ValueError(
        f"{where}: a value of type {type(value).__name__} cannot be written into generated source "
        f"({value!r}). Quote it in the manifest if YAML typed it for you - an unquoted date becomes a "
        f"datetime, which needs an import the generated module does not have")


def identifier(name: str, *, where: str) -> str:
    """`name` as a legal Python function name, or a ValueError. `disk-guard` -> `disk_guard`."""
    candidate = name.replace("-", "_")
    if not candidate.isidentifier() or keyword.iskeyword(candidate):
        raise ValueError(
            f"{where}: command name {name!r} does not yield a legal Python identifier "
            f"({candidate!r}) - the generated module would not parse")
    return candidate


def annotation(param: Parameter) -> str | None:
    """The wrapper's type annotation for `param`, or None when none can be written.

    Preferred source is the body's own annotation; a body without one is typed from the RUNTIME TYPE of
    its default, which is the same fact stated less explicitly.
    """
    spelling = _spelling(param.annotation)
    if spelling is None and not param.required:
        return _ANNOTATIONS.get(type(param.default))
    return spelling


def typed(param: Parameter) -> object:
    """`annotation` as the live type Typer is handed, or `Parameter.empty`. The type and not the body's own
    text: Typer evaluates a text once, and a quoted annotation is then still a text (si#1336). An annotation
    the generator cannot write but whose default types the parameter (`Literal["a"] = "a"`) stays the body's."""
    spelling = _spelling(param.annotation)
    if spelling is not None:
        return _TYPES[spelling]
    return param.annotation if annotation(param) is not None else inspect.Parameter.empty


def is_flag(param: Parameter) -> bool:
    """Whether the CLI reads `param` as a flag when it is an option."""
    return annotation(param) in ("bool", "bool | None")


def unwritable(param: Parameter) -> str | None:
    """The annotation of a parameter whose value a command line cannot write - a mapping, a list of mappings, a
    type nobody spelt in `_TYPES` - or None where it can: recognised, unannotated, or satisfied by a text."""
    if param.annotation is inspect.Parameter.empty or annotation(param) is not None:
        return None
    text = source(param.annotation)
    found = _parsed(text)
    if _TAKES_TEXT.intersection(found) or any(m.partition("[")[0].endswith("Annotated") for m in found):
        return None
    return text


def needs_handing(param: Parameter) -> bool:
    """Whether a value from the command line has to go through `handed` before the body gets it."""
    return unwritable(param) is not None or default_as_text(param)


def default_as_text(param: Parameter) -> bool:
    """Whether Typer would hand the body its own default as a TEXT, `"()"` for `()`, measured on 0.12.5: a
    container default on a parameter no type can be written for."""
    return isinstance(param.default, (list, tuple, dict, set, frozenset)) and annotation(param) is None


def handed(value: object, param: Parameter, *, impl: str) -> object:
    """What the body gets for a parameter the CLI can offer only as a text (si#1336).

    Not typed (None) is the body's own default where `default_as_text` holds. A typed text is REFUSED where
    the annotation does not take one. A DIAGNOSIS: the body would read it as what it declares - a list takes a
    word apart into letters - and nothing would say so. Click's own usage error, so it is a message and a red
    exit in every product's app, with or without `simplon.cli.run_app` above it.
    """
    if value is None and default_as_text(param):
        return param.default
    declared = unwritable(param)
    if declared is None or not isinstance(value, str):
        return value
    raise click.UsageError(f"`{param.name}` got the text {value!r} from the command line, and {impl} declares it "
                           f"`{declared}`, which a command line cannot write - bind it with `with: "
                           f"{{ {param.name}: ... }}` in the manifest, or, in a function of your own, annotate it "
                           f"as one of {', '.join(t for t in _TYPES if 'None' not in t)}",
                           ctx=click.get_current_context(silent=True))


class Shape(NamedTuple):
    """The declaration shape of one parameter: whether the manifest describes it at all, whether it lands
    as a positional, and the option decls in the order Click must see them."""

    declared: bool
    positional: bool
    decls: tuple[str, ...] = ()


def shape(name: str, *, required: bool, presentation) -> Shape:
    """The shape decision shared by BOTH renderings of a `params:` block (netctl#1444).

    `taskgen` renders a parameter as SOURCE for the generated module; `simplon.cli.assemble` builds the
    same declaration as a live Typer object at assembly time. They must agree exactly - a body is supposed
    to behave identically under either mechanism - so the decision lives here once instead of twice.
    """
    declared = presentation is not None and (presentation.help is not None
                                             or presentation.short is not None
                                             or getattr(presentation, "metavar", None) is not None
                                             or getattr(presentation, "argument", False))
    if not declared:
        return Shape(declared=False, positional=False)
    positional = required or getattr(presentation, "argument", False)
    if positional and presentation.short:
        # A positional has no flags, so a short decl on one renders nothing at all. The manifest model
        # already rejects `argument: true` + `short:`, but it cannot see the OTHER way a parameter becomes
        # positional - being REQUIRED in the body - so that pairing reached here and was silently dropped
        # while `help:` and `metavar:` beside it survived. "A flag that does nothing where it is written is
        # worse than no flag" is the rule this file's neighbours already follow.
        raise ValueError(
            f"parameter {name!r} declares short flag {presentation.short!r}, but it renders as a "
            f"POSITIONAL argument (it is required in the body, or declares `argument: true`) and a "
            f"positional has no flags - drop the `short:` or give the parameter a default")
    if positional:
        return Shape(declared=True, positional=True)
    # Click renders the decls in DECLARATION order, and netctl's surface uses both orders: `--watch -w` on
    # one command and `-f --follow` on the next. `short_first` is the one degree of freedom there is, since
    # the long decl is derived from the parameter name rather than declared.
    long_decl = f"--{name.replace('_', '-')}"
    short = presentation.short
    if short and getattr(presentation, "short_first", False):
        return Shape(declared=True, positional=False, decls=(short, long_decl))
    return Shape(declared=True, positional=False,
                 decls=(long_decl,) + ((short,) if short else ()))


def positional(param: Parameter, presentation) -> bool:
    """Whether the CLI reads `param` as a POSITIONAL argument rather than an option (si#471).

    The question every reader of a command line asks of a parameter it hands a value to - `assemble`
    and the generated module through `shape`, `cli.receivers` for an aggregate's `passes:`, and the
    workflow generator for a step's `params:` - so it is answered here once. A parameter the manifest
    does not describe is left to Typer, which makes a REQUIRED one an argument and anything with a
    default an option; a described one is positional when it is required or declares `argument: true`.

    The workflow generator used to decide from `argument:` alone, which is the manifest's half of the
    fact. `release:tag`'s `tag` is required in the body and declares no `argument:`, so the CLI read a
    positional while the generator wrote `--tag`, and the step failed with a usage error on a runner.
    """
    form = shape(param.name, required=param.required, presentation=presentation)
    return form.positional if form.declared else param.required


def typed_beyond(argv: Sequence[str], params: "list[Parameter]", presentation) -> list[str]:
    """Of `argv`, what is typed behind a command, the part none of its `params` takes: what a `passthrough_args` command hands on
    to its tool. A positional LIST is such a part too: `toolchain:run` appends it to the tool's own line."""
    options, places = {}, 0
    for param in params:
        shown = presentation.get(param.name)
        if positional(param, shown):
            places += not _takes_a_list(param.annotation)
            continue
        for decl in shape(param.name, required=param.required, presentation=shown).decls or (f"--{param.name.replace('_', '-')}",):
            options[decl] = param
            if is_flag(param) and decl.startswith("--"):
                options[f"--no-{decl[2:]}"] = param
    left, at = [], 0
    while at < len(argv):
        word, equals, _ = argv[at].partition("=")
        if word in options:
            at += 1 if equals or is_flag(options[word]) else 2
            continue
        if places and not argv[at].startswith("-"):
            places -= 1
        elif argv[at] != "--":
            left.append(argv[at])
        at += 1
    return left


def command_line(options: "list[str] | tuple[str, ...]",
                 positionals: "list[str] | tuple[str, ...]") -> tuple[str, ...]:
    """The argument list a command line is handed: its option tokens, then `--` and the positionals.

    The `--` is what keeps a positional a positional whatever its value starts with. Without it Click
    reads a value beginning with `-` as an option, measured on a bound command: `-x` is a usage error,
    `--mode=fast` silently sets another parameter, and `--help` prints help and exits 0 - a step that
    did nothing and reads green. Both writers of a command line for a leaf build it here: an aggregate
    handing on what it `passes:` (`cli.leaf_arguments`, si#433) and a generated workflow step (si#471).
    """
    return (*options, "--", *positionals) if positionals else tuple(options)


def option_decl(name: str, literal_default: str | None, presentation, type_hint: str | None = None) -> str:
    """One wrapper parameter as source, given its rendered default and its manifest presentation.

    Three shapes, and the choice between them is load-bearing rather than cosmetic:

      - `argument: true` -> `typer.Argument`, for a parameter that is POSITIONAL rather than a flag.
        Typer cannot infer that: a `list[str] | None = None` parameter becomes `--name TEXT` unless the
        declaration says otherwise, and that is a different command line from a variadic positional.
      - nothing declared -> `name=default`, so Typer derives everything exactly as it does today,
        including the `--no-x` secondary it gives a bare bool. Emitting an explicit decl for every
        parameter would suppress that secondary and silently delete a working flag from the surface;
      - anything declared -> `typer.Option(default, "--long"[, "-s"], help=...)`, or `"-s", "--long"`
        where `short_first:` says so. Naming the long decl
        explicitly is what SUPPRESSES the `--no-x` secondary Typer derives for a bare bool, and that is
        the shape netctl's whole surface has: not one of its parameters carries a `--no-x`. A bool that
        wanted one would therefore have to stay out of `params:` - which is consistent, since it wants
        Typer's derivation and `params:` is where a command departs from it.

    A REQUIRED parameter has no default to carry, so it renders as a `typer.Argument` - the shape the
    product's bodies already use for one.

    `type_hint` is written in every shape, including the undeclared one: without it Typer reads a bool
    default as a text option (see `annotation`).

    `metavar:` is carried through where the manifest declares one. It names the placeholder Click prints
    in the usage line, so `[up|down|status|repos|cleanup]` is the difference between a member argument
    that lists its members and a bare `[MEMBER]`. It is the one presentation key netctl's CLI-surface
    golden did NOT pin before this, which is exactly why it needs a home here rather than nowhere: a body
    losing it on the way into generated source degrades `--help` while every assertion stays green.

    The netctl CLI-surface golden is the oracle for all three: any of them changing an option's decls,
    its secondaries or its type turns it red.
    """
    # PEP 8 spaces the `=` of an ANNOTATED parameter and closes up an unannotated one; generated code
    # that a reviewer reads should not look like generated code.
    typed, eq = (f"{name}: {type_hint}", " = ") if type_hint else (name, "=")
    form = shape(name, required=literal_default is None, presentation=presentation)
    if not form.declared:
        return typed if literal_default is None else f"{typed}{eq}{literal_default}"
    args = ["..." if literal_default is None else literal_default]
    args += [f'"{decl}"' for decl in form.decls]
    if getattr(presentation, "metavar", None):
        args.append(f"metavar={presentation.metavar!r}")
    if presentation.help:
        args.append(f"help={presentation.help!r}")
    factory = "typer.Argument" if form.positional else "typer.Option"
    return f"{typed}{eq}{factory}({', '.join(args)})"
