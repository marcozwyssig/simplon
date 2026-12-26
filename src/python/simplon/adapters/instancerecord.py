"""The record of what runs: which product, environment, version and estate an instance is (si#1015).

IT LIVES AT THE TARGET (Marco, 2026-12-25): as labels on the containers, and for a Portainer stack as the stack's own
variables (2026-12-26), because its containers come from the product's compose document, which Portainer clones itself.
So every machine reads the same record, and it goes when the instance goes. Rejected: a file on the host that ran
`up` (another machine does not see it, and it ages), and both together (two sources that disagree).

`up` writes it, `monitor:status`, `deploy:down` and `monitor:collect-logs` read it. A product with a backend of its own
puts `current(env, version).labels()` on its containers, or hands the record to `clablifecycle.BringUpSpec`.

A SEARCH HAS FOUR ANSWERS, and each has its own value: containers with a record, containers without one (started before
this existed, or by a backend that writes none), no containers, and `Unreadable` when docker or Portainer did not
answer or a record is damaged. The last is never "nothing runs".

The estate is its NAME, never its path or content: everybody who may ask docker reads a label.
"""
from __future__ import annotations

import json
import os
import re
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, fields
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple

import yaml

from simplon.adapters import estates, healthgate, labinstance
from simplon.kernel.run import run
from simplon.manifest import context, environments

if TYPE_CHECKING:  # pragma: no cover - typing only
    from simplon.manifest.deployment import Version
    from simplon.manifest.environments import Environment

#: The label a search filters on, valued `<product>/<environment>[/<instance>]`; each field is `<LABEL>.<field>`.
#: Not `docker.RUN_LABEL`: that marks a container a finished run left behind, which is swept.
LABEL = "simplon.deployment"
#: The same fields as a Portainer stack's variables. The version is `SIMPLON_VERSION`, which was there before.
VARIABLE = "SIMPLON_DEPLOYMENT_"

#: Fields an instance need not have: the product declares no `instance:`, or no `cd: estates:`.
_OPTIONAL = ("instance", "estate")

#: How long docker may take to list containers, and to hand out one container's log.
_ASK_S = 60.0
_LOG_S = 300.0


class Unreadable(RuntimeError):
    """What runs could not be asked, or a record is there and damaged. Never the same as "nothing runs"."""


@dataclass(frozen=True)
class Record:
    """One instance, as `up` started it."""

    product: str
    environment: str
    backend: str
    version: str
    started: str
    instance: str = ""
    estate: str = ""

    @property
    def key(self) -> str:
        return "/".join(part for part in (self.product, self.environment, self.instance) if part)

    def labels(self) -> dict[str, str]:
        """The record as container labels."""
        return {LABEL: self.key, **{f"{LABEL}.{name}": value for name, value in self._set()}}

    def variables(self) -> dict[str, str]:
        """The record as a stack's variables, the version under the kernel's own name."""
        return {environments.KERNEL_VARIABLE if name == "version" else VARIABLE + name.upper(): value
                for name, value in self._set()}

    def said(self) -> str:
        """The record as a person reads it."""
        return (f"{self.version} since {self.started}, {self.backend}"
                + (f", instance {self.instance}" if self.instance else "")
                + (f", estate {self.estate}" if self.estate else ""))

    def _set(self) -> list[tuple[str, str]]:
        return [(field.name, value) for field in fields(self) if (value := getattr(self, field.name))]


@dataclass(frozen=True)
class Container:
    """One container of an instance, on whichever docker holds it."""

    id: str
    name: str
    state: str
    record: "Record | None" = None


class Found(NamedTuple):
    """What a search found. `note` says what a missing record or an empty list means on this backend; `log` reads one
    container's log where this machine's docker does not hold it."""

    containers: tuple[Container, ...]
    record: "Record | None" = None
    note: str = ""
    log: "Callable[[Container], str] | None" = None

    def read(self, container: Container) -> str:
        """One container's log, from where the container is."""
        return self.log(container) if self.log is not None else local_log(container)


# --- writing ----------------------------------------------------------------------------------------


def current(env: "Environment", version: "Version") -> Record:
    """The record of the deployment this run makes, started now."""
    return Record(product=context.current().name, environment=env.name, backend=env.backend,
                  version=version.tag or version.selector,
                  started=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                  instance=labinstance.declared(), estate=_estate(env.name))


def key(environment: str) -> str:
    """What `LABEL` carries for this product, environment and instance."""
    return "/".join(part for part in (context.current().name, environment, labinstance.declared()) if part)


def _estate(environment: str) -> str:
    """The name of the estate this run deploys, or "" for a product that declares none."""
    document = context.current().manifest_data()
    spec = estates.declared(document)
    return estates.named(document, spec, environment, os.environ)[0] if spec is not None else ""


def label_args(record: Record) -> list[str]:
    """The record as `docker run` arguments."""
    return [word for name, value in record.labels().items() for word in ("--label", f"{name}={value}")]


def label_topology(path: Path, record: Record) -> None:
    """Put the record on every container of a rendered containerlab topology, under `topology: defaults: labels:`.

    AS TEXT, AT THE PLACE THE PARSER NAMES, not by loading and dumping the file: YAML 1.1 reads an unquoted `8080:22`
    as a number, and a dump would write that number back into the lab's ports. containerlab merges the labels of
    defaults, kinds and nodes, and a node's own wins.
    """
    text = "".join(line for line in path.read_text(encoding="utf-8").splitlines(keepends=True)
                   if not re.match(rf"\s*[\"']?{re.escape(LABEL)}[.\"':]", line))
    at, indent, missing = _labels_place(text, path)
    block = [" " * (indent + 2 * depth) + f"{name}:" for depth, name in enumerate(missing)]
    inner = " " * (indent + 2 * len(missing))
    block += [f"{inner}{json.dumps(name)}: {json.dumps(value)}" for name, value in record.labels().items()]
    lines = text.splitlines(keepends=True)
    if at and lines and not lines[at - 1].endswith("\n"):
        lines[at - 1] += "\n"
    path.write_text("".join([*lines[:at], *(line + "\n" for line in block), *lines[at:]]), encoding="utf-8")


def _labels_place(text: str, path: Path) -> tuple[int, int, tuple[str, ...]]:
    """(line to insert before, its indentation, the keys still missing on the way) for `topology: defaults: labels:`."""
    node = yaml.compose(text, Loader=yaml.SafeLoader)
    way = ("topology", "defaults", "labels")
    line, column = 0, 0
    for depth, name in enumerate(way):
        if not isinstance(node, yaml.MappingNode) or node.flow_style:
            raise ValueError(f"{path}: `{': '.join(way[:depth]) or 'the file'}` is not a block mapping, so the "
                             f"record of what runs has no place in it")
        line, column = node.value[0][0].start_mark.line, node.value[0][0].start_mark.column
        pair = next(((k, v) for k, v in node.value if k.value == name), None)
        if pair is None:
            if depth == 0:
                raise ValueError(f"{path} has no `topology:`, so it is not a containerlab topology")
            return line, column, way[depth:]
        found, node = pair
        if isinstance(node, yaml.ScalarNode) and node.value in ("", "~", "null"):
            if node.value:
                raise ValueError(f"{path}: `{name}: {node.value}` is written out, so nothing can stand under it")
            return found.start_mark.line + 1, found.start_mark.column + 2, way[depth + 1:]
    if not isinstance(node, yaml.MappingNode) or node.flow_style:
        raise ValueError(f"{path}: `topology: defaults: labels:` is not a block mapping, so the record of what runs "
                         f"has no place in it")
    first = node.value[0][0].start_mark
    return first.line, first.column, ()


# --- reading ----------------------------------------------------------------------------------------


def from_labels(labels: Mapping[str, str]) -> "Record | None":
    """The record a container carries, or None for a container without one."""
    if LABEL not in labels:
        return None
    return _read(lambda name: labels.get(f"{LABEL}.{name}", ""), f"label {LABEL}={labels[LABEL]}")


def from_variables(variables: Mapping[str, str]) -> "Record | None":
    """The record a stack carries, or None for a stack deployed without one. `SIMPLON_VERSION` alone is no record:
    `up` wrote it before there was one."""
    if not any(name.startswith(VARIABLE) for name in variables):
        return None
    return _read(lambda name: variables.get(environments.KERNEL_VARIABLE if name == "version"
                                            else VARIABLE + name.upper(), ""), "the stack's variables")


def _read(value: Callable[[str], str], where: str) -> Record:
    held = {field.name: value(field.name).strip() for field in fields(Record)}
    lacking = [name for name, got in held.items() if not got and name not in _OPTIONAL]
    if lacking:
        raise Unreadable(f"the record of what runs is damaged: {where} is there without {', '.join(lacking)}")
    return Record(**held)


def newest(containers: Iterable[Container]) -> "Record | None":
    """The record of the last `up` among the containers, or None where none carries one."""
    return max((c.record for c in containers if c.record is not None), key=lambda record: record.started, default=None)


def find(env: "Environment", driver: object) -> Found:
    """What runs in `env`: the backend's own answer where it gives one (`instance(env)`), else this machine's docker,
    asked for the containers that carry this environment's record."""
    own = getattr(driver, "instance", None)
    if callable(own):
        return own(env)
    wanted = key(env.name)
    containers = local(f"label={LABEL}={wanted}")
    return Found(containers, newest(containers),
                 note="" if containers else f"this machine's docker holds no container labelled {LABEL}={wanted}. "
                                            f"Backend '{env.backend}' is the product's own: it is found once it puts "
                                            f"the record on its containers")


def local(*filters: str) -> tuple[Container, ...]:
    """The containers this machine's docker holds for `filters`, running or not."""
    listed = run(["docker", "ps", "--all", "--no-trunc", "--quiet",
                  *(word for one in filters for word in ("--filter", one))], timeout=_ASK_S)
    if not listed.ok:
        raise Unreadable(f"docker could not list containers: {(listed.err or listed.out).strip() or listed.rc}")
    return inspected(listed.out.split())


def inspected(names: "list[str]") -> tuple[Container, ...]:
    """The named containers on this machine's docker. One that is gone is left out; any other failure raises."""
    if not names:
        return ()
    asked = run(["docker", "container", "inspect", *names], timeout=_ASK_S)
    if not asked.ok and (asked.timed_out or asked.not_started or not healthgate.no_such(asked.err)):
        raise Unreadable(f"docker could not inspect containers: {(asked.err or asked.out).strip() or asked.rc}")
    try:
        return tuple(_container(one) for one in json.loads(asked.out or "[]"))
    except (ValueError, KeyError, TypeError) as error:
        raise Unreadable(f"docker's answer about the containers is not readable: {error}") from error


def _container(one: Mapping[str, object]) -> Container:
    config, state = one["Config"], one["State"]
    assert isinstance(config, dict) and isinstance(state, dict)
    health = (state.get("Health") or {}).get("Status", "")
    return Container(id=str(one["Id"]), name=str(one["Name"]).lstrip("/"),
                     state=f"{state['Status']}{f' {health}' if health else ''}",
                     record=from_labels(config.get("Labels") or {}))


def local_log(container: Container) -> str:
    """A container's whole log off this machine's docker, both streams in the order they were written."""
    asked = run(["docker", "logs", "--timestamps", container.id], timeout=_LOG_S)
    if not asked.ok:
        raise Unreadable((asked.err or asked.out).strip()[-300:] or f"docker logs ended with rc {asked.rc}")
    # docker hands the two streams out apart; the timestamps are of one width, so they sort as text
    lines = [*asked.out.splitlines(), *asked.err.splitlines()]
    return "".join(f"{line}\n" for line in sorted(lines, key=lambda line: line.split(" ", 1)[0]))
