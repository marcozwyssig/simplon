"""How a parameter's annotation is read, in both CLI mechanisms (si#1336).

`deploy restore backup.db` ran `... restore b a c k u p . d b`: the body's `"list[str] | None"` was quoted in a
module with `from __future__ import annotations`, arrived with its quotes, was not recognised, and the CLI
offered a text. So every case here goes through a built CLI, the reflective one and the generated one: what the
command line hands over is the claim, not what a helper answers. AAA throughout.
"""
import functools
import importlib.util
import inspect
import sys
import types
import typing
from collections.abc import Mapping, Sequence

import click
import pytest
import typer
from typer.testing import CliRunner

from simplon import cli
from simplon.adapters import portainer
from simplon.manifest import catalogue, context, environments, signatures
from simplon.manifest import load as manifest
from simplon.model import work
from simplon.tasks import deploy, taskgen


@pytest.fixture(params=["assembled", "generated"])
def build(request, tmp_path, monkeypatch):
    """The CLI of a manifest, by each of the two mechanisms: a body has to behave the same under both."""
    def built(text: str) -> typer.Typer:
        path = tmp_path / "demo.yaml"
        path.write_text(text)
        monkeypatch.setattr(context, "_current", context.ProductContext("demo", tmp_path, path))
        loaded = manifest.load(text, catalogue=catalogue.load())
        app = typer.Typer(add_completion=False, no_args_is_help=True, help="demo root")
        if request.param == "assembled":
            cli.assemble(app, loaded, product="demo", step_context=lambda *a, **k: None)
            return app
        path = tmp_path / "_generated_cli.py"
        path.write_text(taskgen.render(loaded, source="demo.yaml", product="demo"))
        spec = importlib.util.spec_from_file_location(f"_generated_{tmp_path.name}", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        module.register(app, aggregate=lambda name, group: 0)
        return app
    return built


@pytest.fixture
def product(monkeypatch):
    """A product's module of functions, importable under a name of its own."""
    def made(**functions):
        module = types.ModuleType("annotated_impls")
        for name, function in functions.items():
            setattr(module, name, function)
        monkeypatch.setitem(sys.modules, "annotated_impls", module)
        return ('product: demo\nwords: 2\ncommands:\n' + "".join(
            f'  {name}: {{ impl: "annotated_impls:{name}", help: "A function." }}\n' for name in functions)
            + "ci:\n  build:\n    tasks:\n" + "".join(f"      {n}: {{ command: \"{n}\" }}\n" for n in functions))
    return made


def _run(app, *words):
    return CliRunner().invoke(app, list(words))


# --- the reported command ---------------------------------------------------------------------------------

_RESTORE = """
product: demo
words: 2
cd:
  deploy:
    tasks:
      restore:
        command: "deploy:run"
        with: { service: backend, argv: [python, -m, app.backup, restore] }
"""


@pytest.mark.parametrize("typed, handed", [
    (["backup.db"], ["backup.db"]),
    (["backup.db", "today"], ["backup.db", "today"]),
    (["my backup.db"], ["my backup.db"]),
    ([], []),
])
def test_deploy_run_hands_the_callers_words_on_whole(build, monkeypatch, typed, handed) -> None:
    # arrange: only Portainer is replaced; the CLI and the body are the real ones
    env = environments.Environment(name="prod", backend=portainer.BACKEND, description="", stack="demo")
    monkeypatch.setattr(deploy, "_portainer_target", lambda where: (env, None))
    monkeypatch.setattr(portainer, "held", lambda target: None)
    seen: list = []
    monkeypatch.setattr(portainer, "run_once", lambda target, service, argv, **k: seen.append(argv) or 0)

    # act
    result = _run(build(_RESTORE), "deploy", "restore", *typed)

    # assert
    assert result.exit_code == 0, result.output
    assert seen == [["python", "-m", "app.backup", "restore", *handed]]


def _assembled(text: str, *, validate_with: bool) -> None:
    loaded = manifest.load(text, catalogue=catalogue.load(), validate_with=validate_with)
    cli.assemble(typer.Typer(), loaded, product="demo", step_context=lambda *a, **k: None)


@pytest.mark.parametrize("validate_with", [False, True], ids=["the CLI's assembly", "the generator's load"])
def test_a_text_pinned_to_the_tail_is_refused_before_a_command_runs(validate_with) -> None:
    # arrange: si#1347, the pinned side of the same parameter; the list form next to it loads
    pinned = _RESTORE.replace("restore] }", 'restore], extra: "x.db" }')
    _assembled(pinned.replace('"x.db"', "[x.db]"), validate_with=validate_with)

    # act / assert
    with pytest.raises(ValueError, match=r"deploy restore.* pins extra: 'x\.db', a str, but .* takes a list there - "
                                         r"write `extra: \[x\.db\]`"):
        _assembled(pinned, validate_with=validate_with)


#: Every catalogue parameter that takes a caller's tail: a positional list of words.
_TAILS = {"deploy:run": "extra", "toolchain:run": "extra", "vcs:commit": "message"}


def _bodies():
    for coordinate, spec in sorted(catalogue.load().commands.items()):
        yield coordinate, spec, work.command_class(spec["impl"], coordinate, where=coordinate)


def test_the_tails_are_the_catalogues_variadic_positionals() -> None:
    """The table above is checked against the catalogue, so a new tail joins the test below by failing here."""
    # arrange
    def positional(coordinate: str, spec: dict, name: str) -> bool:
        found = [spec.get("params") or {}]
        nodes = list(catalogue.load().groups.values())
        while nodes:
            node = nodes.pop()
            nodes += (node.get("groups") or {}).values()
            found += [each.get("params") or {} for each in (node.get("tasks") or {}).values()
                      if each["command"] == coordinate]
        return any((params.get(name) or {}).get("argument") for params in found)

    # act
    tails = {coordinate: param.name for coordinate, spec, cls in _bodies()
             for param in signatures.bindable(cls().run)
             if (signatures.annotation(param) or "").startswith("list[str]")
             and (param.required or positional(coordinate, spec, param.name))}

    # assert
    assert tails == _TAILS


@pytest.mark.parametrize("coordinate, name", sorted(_TAILS.items()))
def test_every_task_with_a_tail_gets_words_and_its_help_shows_a_list(build, monkeypatch, coordinate, name) -> None:
    # arrange: the real signature, over a body that only records
    cls = work.command_class(catalogue.load().commands[coordinate]["impl"], coordinate, where=coordinate)
    seen: list = []
    body = cls().run

    @functools.wraps(body)
    def record(*args, **kwargs):
        seen.append(kwargs[name])
        return 0
    monkeypatch.setattr(cls, "run", staticmethod(record))
    app = build(f'product: demo\nwords: 2\ncd:\n  deploy:\n    tasks:\n      it:\n        command: "{coordinate}"\n'
                f'        params: {{ {name}: {{ help: "The tail.", argument: true }} }}\n')

    # act
    ran = _run(app, "deploy", "it", "one word", "two")
    shown = _run(app, "deploy", "it", "--help")

    # assert
    assert ran.exit_code == 0, ran.output
    assert [list(words) for words in seen] == [["one word", "two"]]
    assert f"[{name.upper()}]..." in shown.output or f"{name.upper()}..." in shown.output, shown.output


# --- the reading itself -----------------------------------------------------------------------------------

@pytest.mark.parametrize("written, read", [
    (list[str], "list[str]"),
    ("list[str]", "list[str]"),
    ("'list[str] | None'", "list[str] | None"),
    ("\"'list[str] | None'\"", "list[str] | None"),
    ("list['str'] | None", "list[str] | None"),
    ("None | list[str]", "list[str] | None"),
    ("Optional[list[str]]", "list[str] | None"),
    ("Optional['list[str]']", "list[str] | None"),
    (typing.Optional["list[str]"], "list[str] | None"),
    (typing.Optional[list[str]], "list[str] | None"),
    (typing.Union[None, list[str]], "list[str] | None"),
    (typing.List[str], "list[str]"),
    ("typing.List[str]", "list[str]"),
    ("t.Optional[t.List[str]]", "list[str] | None"),
    (Sequence[str], "list[str]"),
    ("Sequence[str] | None", "list[str] | None"),
    ("'bool'", "bool"),
    (bool, "bool"),
    ("int | None", "int | None"),
    (str | None, "str | None"),
    ("Mapping[str, str]", None),
    (Mapping[str, str], None),
    ("list[int]", None),
    ("Sequence[str] | str", None),
    ("int | str", None),
    ("not python (", None),
])
def test_one_type_is_read_the_same_however_it_is_written(written, read) -> None:
    # arrange
    param = signatures.Parameter("it", inspect.Parameter.empty, True, written)

    # act / assert
    assert signatures.annotation(param) == read


def test_a_quoted_scalar_is_checked_against_a_pinned_value_like_an_unquoted_one() -> None:
    # arrange
    params = [signatures.Parameter("name", "", False, "'str'")]

    # act / assert
    with pytest.raises(ValueError, match="name: True, a bool, but demo:it takes a str there"):
        signatures.check_pinned_types(params, {"name": True}, where="build it", impl="demo:it")


@pytest.mark.parametrize("written", ["list[str] | None", "'list[str] | None'", list[str], Sequence[str] | None])
@pytest.mark.parametrize("value, got, way_out", [
    ("x.db", "a str", "write `extra: [x.db]`"),
    ("a b", "a str", "write `extra: [a b]`"),               # one word of two, not two
    ("", "a str", "write `extra: ['']`"),
    ("a: b", "a str", "write `extra: ['a: b']`"),           # quoted where YAML would read something else
    (7, "an int", "write `extra: ['7']`"),
    (True, "a bool", "write `extra: ['true']`"),
    ({"a": 1}, "a dict", "write a list, as `"),
])
def test_a_value_that_is_no_list_is_refused_where_the_body_takes_one(written, value, got, way_out) -> None:
    # arrange: si#1347
    params = [signatures.Parameter("extra", None, False, written)]

    # act
    with pytest.raises(ValueError) as refused:
        signatures.check_pinned_types(params, {"extra": value}, where="`deploy restore`", impl="demo:it")

    # assert
    said = str(refused.value)
    assert said.startswith(f"`deploy restore` pins extra: {value!r}, {got}, but demo:it takes a list there - ")
    assert way_out in said


@pytest.mark.parametrize("written", [list, "list[dict[str, str]] | None", "Sequence[Mapping[str, str]]"])
def test_a_text_for_a_list_of_anything_is_refused_with_the_annotation(written) -> None:
    # arrange
    params = [signatures.Parameter("extra", None, False, written)]

    # act / assert
    with pytest.raises(ValueError, match="takes a list there - write a list, as `.+` says"):
        signatures.check_pinned_types(params, {"extra": "x.db"}, where="it", impl="demo:it")


@pytest.mark.parametrize("written, value", [
    ("list[str] | None", ["x.db"]), ("list[str]", []), ("list[str] | None", None), ("list[dict[str, str]]", [{"a": "b"}]),
    ("Sequence[str] | str", "x.db"), ("object", "x.db"), (inspect.Parameter.empty, "x.db"), ("Mapping[str, str]", {}),
    ("not python (", "x.db"),
])
def test_what_the_annotation_takes_or_does_not_say_is_let_through(written, value) -> None:
    # arrange
    params = [signatures.Parameter("extra", None, False, written)]

    # act / assert
    signatures.check_pinned_types(params, {"extra": value}, where="it", impl="demo:it")


def test_a_products_own_quoted_annotations_are_options_of_their_types(build, product) -> None:
    # arrange: no `from __future__` here, so one layer of quotes; the other body carries two
    seen: list = []

    def once(words: "list[str] | None" = None, dry_run: "bool" = False, count: "int" = 1) -> int:
        return seen.append((words, dry_run, count)) or 0

    def twice(words: "'list[str] | None'" = None, dry_run: "'bool'" = False, count: "'int'" = 1) -> int:
        return seen.append((words, dry_run, count)) or 0
    app = build(product(once=once, twice=twice))

    # act
    for name in ("once", "twice"):
        result = _run(app, "build", name, "--words", "a b", "--words", "c", "--dry-run", "--count", "3")
        assert result.exit_code == 0, result.output
        assert _run(app, "build", name).exit_code == 0

    # assert
    assert seen == [(["a b", "c"], True, 3), (None, False, 1)] * 2


# --- what the command line cannot write ---------------------------------------------------------------------

#: The catalogue's parameters whose annotation the command line has no form for, and why each may stay.
_WITH_ONLY = {
    ("build:homebrew-formula", "env"): "a mapping, written in the manifest",
    ("build:homebrew-formula", "test"): "a mapping, written in the manifest",
    ("test:denylist", "needles"): "a list of texts and mappings, written in the manifest",
    ("test:denylist", "limits"): "a mapping of whole numbers, written in the manifest",
    ("test:denylist", "exclude"): "a list the body checks entry by entry, written in the manifest",
    ("test:image", "env"): "a mapping, written in the manifest",
    ("test:image", "caches"): "a list of mappings, written in the manifest",
    ("toolchain:run", "env"): "a mapping, written in the manifest",
    ("toolchain:run", "caches"): "a list of mappings, written in the manifest",
    ("toolchain:run", "prepare"): "a mapping of lists, written in the manifest",
}
#: And the one that takes a text as well as a list: it splits the text as a shell would.
_TEXT_TOO = {("release:pin-pr", "repin")}


def test_every_annotation_of_a_catalogue_task_is_one_the_kernel_recognises() -> None:
    # act
    unread = {(coordinate, param.name): signatures.unwritable(param)
              for coordinate, _, cls in _bodies() for param in signatures.bindable(cls().run)
              if param.annotation is not inspect.Parameter.empty and signatures.annotation(param) is None}

    # assert
    assert set(unread) == {*_WITH_ONLY, *_TEXT_TOO}, (
        "a catalogue task's parameter has an annotation `signatures` does not read: spell it as one of its types, "
        "or name it here with the reason it is only bound with `with:`")
    assert {key for key, declared in unread.items() if declared is None} == _TEXT_TOO


def test_a_text_for_a_parameter_that_takes_none_is_refused_by_name(build, product) -> None:
    # arrange
    seen: list = []

    def mapped(env: Mapping[str, str] | None = None) -> int:
        return seen.append(env) or 0
    app = build(product(mapped=mapped))

    # act
    refused = _run(app, "build", "mapped", "--env", "A=b")
    untouched = _run(app, "build", "mapped")

    # assert: the function and the parameter are named, and leaving it out still runs the body
    assert refused.exit_code == 2 and isinstance(refused.exception, SystemExit), "a message, not a traceback"
    said = " ".join(click.unstyle(refused.output).replace("│", " ").split())
    assert "`env` got the text 'A=b'" in said and "annotated_impls:mapped" in said and "with: { env: ... }" in said
    assert untouched.exit_code == 0 and seen == [None]


def test_a_text_for_a_parameter_that_also_takes_a_text_reaches_the_body(build, product) -> None:
    # arrange
    seen: list = []

    def repin(words: Sequence[str] | str = (), anything: object = None) -> int:
        return seen.append((words, anything)) or 0
    app = build(product(repin=repin))

    # act
    _run(app, "build", "repin", "--words", "a b", "--anything", "x")
    _run(app, "build", "repin")

    # assert: not typed is the body's own default, not Typer's text of it, which was "()"
    assert seen == [("a b", "x"), ((), None)]


@pytest.mark.parametrize("typed, own", [
    (["--image", "x", "one"], []), (["--image=x"], []), (["--no-push", "--push"], []), (["one", "two"], ["two"]),
    (["--", "-k"], ["-k"]), (["--tests", "X", "one"], ["--tests", "one"]), (["--push", "--tests"], ["--tests"])])
def test_what_is_typed_beyond_a_commands_own_options(typed, own):
    """A positional is one word, and what follows a flag is no value of it."""
    params = [signatures.Parameter("name", inspect.Parameter.empty, True, str), signatures.Parameter("image", "", False, str),
              signatures.Parameter("push", False, False, bool), signatures.Parameter("extra", None, False, list[str])]
    shown = {name: work.ParamPresentation(argument=True) for name in ("name", "extra")}
    assert signatures.typed_beyond(typed, params, shown) == own
