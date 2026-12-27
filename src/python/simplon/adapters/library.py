"""A product's published library and the `estate.yaml` that names it (si#1149).

A LIBRARY is a wheel with a product's deploy and monitor commands: its manifest cut down to them, the compose files,
and one sentence per value an estate gives (`tasks.library` packs it). THE ESTATE is the operator's repository: a
launcher and `estate.yaml`, which pins the library and holds the values.

NO VALUE COMES OUT OF THE LIBRARY, not as a default either. What the library knows is which names a deployment reads;
a missing one ends the command before it starts, and every missing name is in the one message. A secret is handed in
through the environment of the call: one that stands in the file is refused with its line, and its value is never
printed.

THE TEXT OF A VALUE IS TAKEN AS IT IS WRITTEN. `estate.yaml` is read node by node and not loaded, since YAML would
make a number of `0755` and a truth value of `no`, and the deployment would get another text than the file shows.
"""
from __future__ import annotations

import os
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import NamedTuple

import yaml

from simplon.adapters import instancerecord, portainer
from simplon.kernel import secrets
from simplon.manifest import context, environments
from simplon.model import carrierspec

#: The estate's file, beside its launcher.
ESTATE_FILE = "estate.yaml"

#: The directory in the wheel that is the product's root in a run, and the description in it.
PACKAGE = "simplon_library"
DESCRIPTION = "library.yaml"

#: The file beside the wheel that a shell can read: one `key=value` a line.
NOTE = "library.txt"
#: What the launcher in an estate and `simplon.cli.library` agree on: the mounts, the variables, the note. A change one
#: of the two would misread gets the next number, and `estate.sh.j2` refuses a library that names another than its own.
LAUNCHER = "1"
MEDIA_TYPE = "application/vnd.simplon.library.v1"

_TOP = ("library", "estates")
_ESTATE = ("values", "file")


class Value(NamedTuple):
    text: str
    line: int


class Estate(NamedTuple):
    values: Mapping[str, Value]
    #: the product's own estate file, below the estate's repository, or "" for none
    file: str


def read(path: Path) -> dict[str, Estate]:
    """The estates `estate.yaml` declares, or a refusal that names the file and the line."""
    try:
        node = yaml.compose(path.read_text(encoding="utf-8"), Loader=yaml.SafeLoader)
    except OSError as error:
        raise context.TaskRefused(f"{path.name} could not be read: {error.strerror or error}") from error
    except yaml.MarkedYAMLError as error:
        # the parser's own text quotes the line, and the line may hold a value nobody should read in a log
        line = error.problem_mark.line + 1 if error.problem_mark else 0
        raise context.TaskRefused(f"{path.name}:{line}: this is no YAML: {error.problem}") from error
    out: dict[str, Estate] = {}
    for name, body in _mapping(_mapping(node, path, "the file", _TOP).get("estates"), path, "`estates:`").items():
        entry = _mapping(body, path, f"estate {name}", _ESTATE)
        values = {key: Value(_text(value, path, key), value.start_mark.line + 1)
                  for key, value in _mapping(entry.get("values"), path, f"the `values:` of estate {name}").items()}
        file = _text(entry["file"], path, "file") if "file" in entry else ""
        out[name] = Estate(values, file)
    return out


def _mapping(node: "yaml.Node | None", path: Path, what: str, keys: tuple[str, ...] = ()) -> dict[str, yaml.Node]:
    """The entries of a mapping node, {} for one left empty; with `keys`, any other key is refused."""
    if node is None or isinstance(node, yaml.ScalarNode) and node.tag == "tag:yaml.org,2002:null":
        return {}
    at = f"{path.name}:{node.start_mark.line + 1}"
    if not isinstance(node, yaml.MappingNode):
        raise context.TaskRefused(f"{at}: {what} is a list or a single value, and names with values belong there")
    out: dict[str, yaml.Node] = {}
    for key, value in node.value:
        at, name = f"{path.name}:{key.start_mark.line + 1}", str(key.value)
        if keys and name not in keys:
            raise context.TaskRefused(f"{at}: {what} does not take `{name}:`, it takes {', '.join(keys)}")
        if name in out:
            raise context.TaskRefused(f"{at}: `{name}` stands there twice, and nothing says which of the two is meant")
        out[name] = value
    return out


def _text(node: yaml.Node, path: Path, name: str) -> str:
    if not isinstance(node, yaml.ScalarNode):
        raise context.TaskRefused(f"{path.name}:{node.start_mark.line + 1}: `{name}` is a list or a mapping, and a "
                                  f"deployment takes one text")
    return "" if node.tag == "tag:yaml.org,2002:null" else node.value


def roles(data: Mapping[str, object], env: "environments.Environment | None" = None,
          *, deploying: bool = True) -> dict[str, str]:
    """Every name the deployment of `env` reads (of every environment without one), each `plain` or `secret`."""
    carriers = carrierspec.declared(data)
    found: dict[str, str] = {}
    for one in [env] if env is not None else environments.parse_data(data).environments.values():
        for name, role in portainer.variable_roles(one, carriers, deploying=deploying).items():
            if found.get(name) != secrets.SECRET:
                found[name] = role
    return found


def needed(data: Mapping[str, object], env: "environments.Environment", *, deploying: bool) -> list[str]:
    """The names a run on `env` cannot do without: how its carrier is reached, and to deploy its `required:` ones."""
    carrier = carrierspec.declared(data).get(env.carrier)
    target = portainer.target_variables(carrier.portainer.url_from) if carrier and carrier.portainer else ()
    return [*target, *(name for name in env.required if deploying and name not in target)]


def check(estate: Estate, name: str, known: Mapping[str, str]) -> None:
    """Refuse a secret in the file, and a name no deployment of this library reads."""
    for key, value in estate.values.items():
        at = f"{ESTATE_FILE}:{value.line}"
        if known.get(key) == secrets.SECRET:
            if value.text:
                secrets.register(key, value.text)
            raise context.TaskRefused(
                f"{at}: {key} of estate {name} is a secret, and a secret does not stand in this file: what was once "
                f"committed stays in the history. Take the line out and set {key} in the environment of the command. "
                f"If the file was pushed with it, replace the secret")
        if key not in known:
            raise context.TaskRefused(
                f"{at}: nothing in this library reads {key}, so its value would be ignored. It reads: "
                f"{', '.join(sorted(n for n, role in known.items() if role != secrets.SECRET)) or '(nothing)'}")


def missing(names: Iterable[str], estate: Estate, known: Mapping[str, str],
            environ: Mapping[str, str]) -> tuple[list[str], list[str]]:
    """The plain names the file gives no value for, and the secret ones the environment gives none for."""
    plain, hidden = [], []
    for name in names:
        if known.get(name) == secrets.SECRET:
            if not environ.get(name, "").strip():
                hidden.append(name)
        elif not (name in estate.values and estate.values[name].text.strip()):
            plain.append(name)
    return plain, hidden


# --- the version a run from a library deploys ---------------------------------------------------------------


def reference_tag(reference: str) -> str:
    """The version in `<registry>/<repository>:<version>@<digest>`, or ""."""
    return reference.split("@", 1)[0].rpartition("/")[2].partition(":")[2]


def version_to_deploy(asked: str) -> str:
    """What `deploy:up` deploys: `asked`, and in a run from a library the library's own version. Another one is
    refused: the names and the compose file of this library are the ones of its version."""
    held = reference_tag(os.environ.get(instancerecord.LIBRARY_ENV, "").strip())
    if not held:
        return asked
    if asked and asked != held:
        raise context.TaskRefused(
            f"this library deploys its own version {held}, not {asked}: the deployment itself can differ between the "
            f"two. Run `{context.launcher(context.current().name)} use {asked}` first, which changes the "
            f"version in {ESTATE_FILE}")
    return held
