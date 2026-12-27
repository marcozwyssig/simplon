"""The network's package server on a carrier (si#1393): Nexus Repository Community Edition with a PostgreSQL beside it.

`deploy:carrier` puts the stack `simplon-nexus` on the carrier that declares `nexus:` and makes the server what the model
says. It holds copies of public packages and nothing of ours, so nothing in it is worth a backup.

A PERSON AGREES, never simplon. Everything but serving a file works before the licence is accepted (measured 2026-12-27 on
3.99.2), so the set-up is finished first and the run then ends red with what the person has to do.

HTTPS OR NOTHING. The server listens on the carrier's 127.0.0.1, and the carrier's shared proxy leads its name there, over HTTPS
and with a certificate it gets itself (`carrierproxy`, si#1408), the administrator's page included. The kernel's own requests are
made by curl inside the server's container, and reach it through Portainer's API.

POSTGRESQL AND NOT THE BUILT-IN DATABASE, which Sonatype does not support in a container. Nexus opens up to 100 connections
and PostgreSQL's own limit is 100, so without a higher one nobody else gets in (measured: `too many clients already`), the
dump before an upgrade included.
"""
from __future__ import annotations

import json
import re
import time
import urllib.error
import urllib.parse
import uuid
from dataclasses import replace
from secrets import token_urlsafe
from typing import Callable, Mapping, NamedTuple

import yaml

from simplon.adapters import carrierproxy, credentials, nexusapi, nexusclient, pins, portainer
from simplon.kernel import log, secrets
from simplon.manifest import context
from simplon.model import carrierspec
from simplon.model.carrierspec import NEXUS_REPOSITORIES, Nexus, NexusRepository

STACK = "simplon-nexus"
IMAGE = pins.image("nexus")
DATABASE_IMAGE = pins.image("postgres")
SERVER, DATABASE = "server", "database"

#: Measured at rest: 1.6 GiB with this heap and 0.26 GiB for the database.
HEAP_MB = 1536
SERVER_MEMORY = "4g"
DATABASE_MEMORY = "512m"
CONNECTIONS = 200

#: The value of the stack that holds the generated password.
DATABASE_PASSWORD = "NEXUS_DATABASE_PASSWORD"
#: Run once by the database's image, on an empty volume. psql reads the password from the environment, so it stands on no
#: command line; the image needs one for the superuser too, and it is taken away again here.
_ROLE_SQL = r"""\getenv given POSTGRES_PASSWORD
CREATE ROLE nexus LOGIN PASSWORD :'given';
CREATE DATABASE nexus OWNER nexus;
ALTER ROLE postgres PASSWORD NULL;
"""

BLOB_STORE = "simplon"
ROLE = "simplon-read"
#: What lets `docker pull` read without an account.
REALM = "DockerToken"
#: Below this much free disk Nexus' database only reads, and this full is where `status` turns red before that.
FULL_PERCENT = 80

PASSWORD_FILE = "/nexus-data/admin.password"
DUMP = "/dumps/before-upgrade.dump"
_INSIDE = "http://127.0.0.1:8081"
_UID = 200
#: How long the server may take until it takes writes. 30 s measured; a slow disk and a changed version take longer.
START_S = 600.0
STOP_S = 120
#: How long the dump before an upgrade may take. It is ended inside the container then, so nothing goes on without us.
DUMP_S = 3600
_POLL_S = 3.0


class NexusError(portainer.PortainerError):
    """What the package server of a carrier could not do, in a sentence."""


class Outcome(NamedTuple):
    """What a set-up run did, and what a person still has to agree to."""

    items: "list[nexusapi.Item]"
    waiting: "list[str]"
    notes: "list[str]" = []


# --- what is written ----------------------------------------------------------------------------------


def compose(nexus: Nexus) -> str:
    """The compose document of the stack.

    THE DATABASE TRUSTS NOBODY. Nexus signs in with the generated password, which stands here as a name only, as a role that
    owns its database and is no superuser. The superuser has no password, so it gets in through the container's own socket
    and not over a network. No port of the database is published."""
    java = (f"-Xms{HEAP_MB}m -Xmx{HEAP_MB}m -XX:MaxDirectMemorySize=1024m "
            f"-Djava.util.prefs.userRoot=/nexus-data/javaprefs")
    handed = f"${{{DATABASE_PASSWORD}:?}}"
    return yaml.safe_dump({
        "configs": {"role": {"content": _ROLE_SQL}},
        "services": {
            DATABASE: {
                "image": DATABASE_IMAGE, "restart": "unless-stopped", "mem_limit": DATABASE_MEMORY,
                "command": ["-c", f"max_connections={CONNECTIONS}"],
                "environment": {"POSTGRES_PASSWORD": handed,
                                "POSTGRES_INITDB_ARGS": "--auth-local=peer --auth-host=scram-sha-256"},
                "configs": [{"source": "role", "target": "/docker-entrypoint-initdb.d/role.sql"}],
                "volumes": ["database:/var/lib/postgresql", "dumps:/dumps"],
                "healthcheck": {"test": ["CMD", "pg_isready", "-h", "127.0.0.1"], "interval": "5s",
                                "timeout": "5s", "retries": 24}},
            SERVER: {
                "image": IMAGE, "restart": "unless-stopped", "mem_limit": SERVER_MEMORY,
                "stop_grace_period": f"{STOP_S}s", "depends_on": {DATABASE: {"condition": "service_healthy"}},
                "ports": [f"127.0.0.1:{nexus.port}:8081"], "volumes": ["data:/nexus-data"],
                "environment": {"NEXUS_DATASTORE_NEXUS_JDBCURL": f"jdbc:postgresql://{DATABASE}:5432/nexus",
                                "NEXUS_DATASTORE_NEXUS_USERNAME": "nexus", "NEXUS_DATASTORE_NEXUS_PASSWORD": handed,
                                "INSTALL4J_ADD_VM_PARAMS": java},
                "healthcheck": {"test": ["CMD", "curl", "-sf", "-m", "5", "-o", "/dev/null",
                                         f"{_INSIDE}{nexusapi.V1}/status/writable"], "interval": "30s", "timeout": "10s",
                                "retries": 3, "start_period": "300s"}}},
        "volumes": {name: {"name": f"{STACK}-{name}"} for name in ("data", "database", "dumps")}},
        sort_keys=False)


def route(nexus: Nexus) -> carrierproxy.Route:
    """The server's name on the carrier's proxy."""
    return carrierproxy.Route(nexus.host, context.current().name, "package server", STACK, nexus.port, certified=True)


def beside(target: portainer.PortainerTarget) -> portainer.PortainerTarget:
    """The proxy on the same carrier."""
    return replace(target, stack_name=carrierproxy.STACK)


def url(nexus: Nexus) -> str:
    """The address everybody uses."""
    return f"https://{nexus.host}"


def variable_roles(nexus: Nexus) -> dict[str, str]:
    """The variables a set-up reads, each with whether it is secret."""
    return {password_variable(nexus): secrets.SECRET}


def password_variable(nexus: Nexus) -> str:
    return credentials.variables(nexus.password_from)[1]


def password(nexus: Nexus) -> str:
    """The administrator's password; asked before anything is made."""
    name = password_variable(nexus)
    value = secrets.read(name).strip()
    if not value:
        raise NexusError(f"{name} is not set. It becomes the password of Nexus' administrator; the model names only the "
                         f"variable")
    return value


def _database_password(target: portainer.PortainerTarget) -> str:
    """The password Nexus reaches its database with, made at the first set-up and kept as a value of the stack in Portainer.

    A LOST ONE IS SAID. A new one would not open the database that is there, and the server would fail much later."""
    stack = portainer.find_stack(target)
    kept = portainer.stack_env(stack).get(DATABASE_PASSWORD, "") if stack is not None else ""
    if not kept:
        volume = f"{STACK}-database"
        listed = portainer._docker_json(target, "GET", "/volumes?filters=" + urllib.parse.quote(json.dumps({"name": [volume]})))
        if not isinstance(listed, dict):
            raise NexusError(f"Docker on endpoint {target.endpoint_id} did not list its volumes, so nothing was changed")
        if any(one.get("Name") == volume for one in listed.get("Volumes") or []):
            raise NexusError(f"the password of Nexus' database is lost: the volume {volume} is there, and Portainer holds no "
                             f"{DATABASE_PASSWORD} for the stack {target.stack_name}. Nothing was changed. The server holds "
                             f"copies only: remove the stack and the volumes {volume} and {STACK}-data in Portainer and run "
                             f"this again, and a person accepts the licence once more")
        kept = token_urlsafe(32)
    secrets.register("the password of Nexus' database", kept)
    return kept


# --- the containers -------------------------------------------------------------------------------------


def _container(target: portainer.PortainerTarget, service: str) -> "tuple[str, str, str] | None":
    """(id, state, image) of one service's container, or None when there is none."""
    filters = json.dumps({"label": [f"com.docker.compose.project={target.stack_name}",
                                    f"com.docker.compose.service={service}"]})
    listed = portainer._docker_json(target, "GET", "/containers/json?all=1&filters=" + urllib.parse.quote(filters))
    if not isinstance(listed, list):
        raise NexusError(f"Docker on endpoint {target.endpoint_id} did not list the containers of {target.stack_name}")
    if not listed:
        return None
    seen = portainer._docker_json(target, "GET", f"/containers/{listed[0]['Id']}/json")
    config = seen.get("Config") if isinstance(seen, dict) else None
    image = str(config.get("Image") or "") if isinstance(config, dict) else ""
    return str(listed[0]["Id"]), str(listed[0].get("State") or ""), image


def _running(target: portainer.PortainerTarget, service: str = SERVER) -> str:
    found = _container(target, service)
    if found is None:
        raise NexusError(f"there is no Nexus on this carrier (stack {target.stack_name}); `deploy:carrier` sets it up")
    if found[1] != "running":
        raise NexusError(f"the {service} of stack {target.stack_name} is not running ({found[1] or 'no state'}). Start the "
                         f"stack in Portainer, or run `deploy:carrier`")
    return found[0]


def _curl(target: portainer.PortainerTarget, container: str, config: str) -> nexusapi.Answer:
    """One request made inside the server's container. The file with the password is read once and removed."""
    name = f"simplon-{uuid.uuid4().hex}"
    portainer.write_inside(target, container, "/tmp", name, config, mode=0o600, owner=_UID)
    _, said = portainer.run_inside(target, container, ["sh", "-c", 'curl -K "$1" 2>&1; rm -f "$1"', "sh", f"/tmp/{name}"])
    return nexusapi.curl_answer(said)


def administrator(target: portainer.PortainerTarget, container: str, secret: str) -> nexusapi.Ask:
    def ask(method: str, path: str, body: "str | None", kind: str) -> nexusapi.Answer:
        return _curl(target, container, nexusapi.curl_config(f"{_INSIDE}{path}", method, password=secret, body=body,
                                                             kind=kind))
    return ask


def _anybody(target: portainer.PortainerTarget, container: str) -> nexusclient.Fetch:
    """A fetch without a login, made inside the server's container."""
    def fetch(url: str) -> "tuple[int | None, str]":
        answer = _curl(target, container, nexusapi.curl_config(url, "GET"))
        return answer.code, answer.body
    return fetch


def _until(done: Callable[[], bool], seconds: float) -> bool:
    deadline = time.monotonic() + seconds
    while not done():
        if time.monotonic() >= deadline:
            return False
        time.sleep(_POLL_S)
    return True


# --- bringing it up ---------------------------------------------------------------------------------------


def version(image: str) -> "tuple[int, ...] | None":
    """The version an image reference names, or None."""
    found = re.search(r":(\d+)\.(\d+)\.(\d+)", image)
    return tuple(int(part) for part in found.groups()) if found else None


def bring_up(target: portainer.PortainerTarget, nexus: Nexus) -> str:
    """The stack as the model says it, and the server taking writes: what happened.

    Before another version starts, the server is stopped and its database dumped, because there is no way back but the
    dump. An older version than the one that runs is refused."""
    handed = {DATABASE_PASSWORD: _database_password(target)}
    document, server, database = compose(nexus), _container(target, SERVER), _container(target, DATABASE)
    another, former = False, portainer.stack_text(target)
    held = portainer.stack_env(portainer.find_stack(target) or {})
    if [one and one[1:] for one in (server, database)] == [
            ("running", IMAGE), ("running", DATABASE_IMAGE)] and former == document and held == handed:
        message = f"stack {target.stack_name}: as declared"
    else:
        if server is not None and server[2] != IMAGE:
            another = _before_another_version(target, server[0], server[2])
        try:
            message = portainer.deploy(target, document, handed, pull=False)
            portainer._settled(target, portainer.find_stack(target), "brought up", timeout=portainer.SETTLE_TIMEOUT_S)
        except portainer.PortainerError as error:
            if not another:
                raise
            raise NexusError(f"{error}. {_back(target, former or '', held)}") from error

    def writable() -> bool:
        found = _container(target, SERVER)
        if found is None or found[1] != "running":
            return False
        try:
            return portainer.run_inside(target, found[0], ["curl", "-sf", "-m", "5", "-o", "/dev/null",
                                                           f"{_INSIDE}{nexusapi.V1}/status/writable"])[0] == 0
        except portainer.PortainerError:  # it went down between the two questions
            return False

    if not _until(writable, START_S):
        raise NexusError(f"Nexus takes no writes after {START_S:.0f} s. Its log is in Portainer, container {SERVER} of stack "
                         f"{target.stack_name}; a full disk is one reason, too little memory another"
                         + (f". {_DUMPED}" if another else ""))
    return message


_DUMPED = f"The database of the version before is in the volume {STACK}-dumps ({DUMP})"


def _back(target: portainer.PortainerTarget, former: str, held: "Mapping[str, str]") -> str:
    """After a deployment of another version that failed: the stack as it was, unless the new version has started and may have
    changed the database. What became of it, in a sentence.

    THE WHOLE STACK AND NOT THE CONTAINER: Portainer removes every container of a stack whose last deployment failed as soon
    as it is deployed again (measured on 2.45.0), so a container started by hand would be gone with the next run."""
    try:
        stack, now = portainer.find_stack(target), _container(target, SERVER)
        if stack is not None and stack.get("Status") == portainer.STATUS_DEPLOYING:
            return f"Portainer is still working on it, so nothing was put back. {_DUMPED}"
        if now is not None and now[2] == IMAGE and now[1] != "created":
            return f"The new version has started, so the one before was not put back. {_DUMPED}"
        portainer.deploy(target, former, dict(held), pull=False)
        portainer._settled(target, portainer.find_stack(target), "put back", timeout=portainer.SETTLE_TIMEOUT_S)
    except portainer.PortainerError as error:
        return f"The version before could not be put back: {error}. {_DUMPED}"
    return "The version before runs again"


def _before_another_version(target: portainer.PortainerTarget, server: str, image: str) -> bool:
    """Whether the server was stopped and dumped for the version that follows; refuses one it cannot follow."""
    there, ours = version(image), version(IMAGE)
    if there is None or ours is None:
        raise NexusError(f"the version of the running Nexus cannot be read from its image {image!r}, so nothing was changed")
    if there > ours:
        raise NexusError(f"Nexus {'.'.join(map(str, there))} runs here and this simplon brings {'.'.join(map(str, ours))}. "
                         f"Nexus cannot go back; use a simplon that is at least as new. Nothing was changed")
    if there < ours:
        _load(target, IMAGE)  # while the server still runs: an image that does not come is the likeliest failure
        dump(target, server)
    return there < ours


def _load(target: portainer.PortainerTarget, image: str) -> None:
    """Have the image on the carrier. Docker answers 200 before it loads, and a failure is a line of that answer."""
    try:
        with portainer._docker(target, "POST", "/images/create?fromImage=" + urllib.parse.quote(image, safe=""), b"") as answer:
            said = [json.loads(line) for line in answer if line.strip()]
        failed = [str(one["error"]) for one in said if isinstance(one, dict) and one.get("error")]
        why = failed[0] if failed else ""
    except (urllib.error.HTTPError, OSError, ValueError) as error:
        why = portainer._said(error)
    if why:
        raise NexusError(f"{image} could not be loaded, so nothing was changed and the server runs on: {why}")


def dump(target: portainer.PortainerTarget, server: str) -> None:
    """Stop the server and dump its database beside it, over the last dump. The server is started again when that fails."""
    database = _ready_database(target)
    log.info("another version of Nexus follows, so it is stopped and its database dumped first")
    _stop(target, server)
    try:
        code = portainer.run_detached(target, database, ["sh", "-c", (
            f"new={DUMP}.$$; if timeout {DUMP_S} gosu postgres pg_dump -Fc nexus > $new 2> {DUMP}.said; then "
            f"mv $new {DUMP}; else rc=$?; rm -f $new; exit $rc; fi")], DUMP_S + 60)
        if code != 0:
            _, said = portainer.run_inside(target, database, ["cat", f"{DUMP}.said"])
            why = f"it did not end within {DUMP_S} s" if code == 124 else said.strip()[:300] or f"pg_dump exited {code}"
            raise NexusError(f"the database could not be dumped, so the version was not changed: {why}")
    except portainer.PortainerError:
        _start(target, server)
        raise


def _ready_database(target: portainer.PortainerTarget) -> str:
    """The database's container, started when it is stopped: an earlier run may have ended in between."""
    found = _container(target, DATABASE)
    if found is None:
        raise NexusError(f"stack {target.stack_name} has a Nexus and no database beside it, so nothing was changed")
    if found[1] != "running":
        _start(target, found[0])
    if not _until(lambda: portainer.run_inside(target, found[0], ["pg_isready", "-h", "127.0.0.1"])[0] == 0, 120):
        raise NexusError("Nexus' database does not answer, so it was not dumped and nothing was changed. Its log is in "
                         f"Portainer, container {DATABASE} of stack {target.stack_name}")
    return found[0]


def _order(target: portainer.PortainerTarget, container: str, what: str) -> None:
    """`start` or `stop` one container. 304 IS NO FAILURE: Docker's word for one that is so already, and urllib's error."""
    try:
        portainer._docker(target, "POST", f"/containers/{container}/{what}", b"").close()
    except urllib.error.HTTPError as error:
        if error.code != 304:
            raise NexusError(f"Docker did not {what.partition('?')[0]} container {container[:12]}: "
                             f"{portainer._said(error)}") from error


def _start(target: portainer.PortainerTarget, container: str) -> None:
    try:
        _order(target, container, "start")
    except OSError as error:
        raise NexusError(f"container {container[:12]} could not be started: {portainer._said(error)}") from error


def _stop(target: portainer.PortainerTarget, server: str) -> None:
    """Stop it and wait. The call answers when the server has stopped, which may outlast the time one request gets; Docker
    goes on without the caller, so what counts is the state."""
    try:
        _order(target, server, f"stop?t={STOP_S}")
    except OSError:
        pass
    if not _until(lambda: (_container(target, SERVER) or ("", "", ""))[1] != "running", STOP_S + 30):
        raise NexusError(f"Nexus did not stop within {STOP_S} s, so its database was not dumped and nothing was changed")


# --- making it what the model says --------------------------------------------------------------------------


def sign_in(target: portainer.PortainerTarget, container: str, secret: str) -> "tuple[nexusapi.Ask, nexusapi.Item]":
    """The administrator's requests, after the password became the declared one. A new server made one of its own."""
    ours = administrator(target, container, secret)
    answer = nexusapi.asked(ours, "GET", nexusapi.LICENCE)
    if answer.code == 200:
        return ours, nexusapi.Item("administrator's password", "as declared")
    if answer.code != 401:
        raise NexusError(f"Nexus did not take the administrator's sign-in: {answer.said()}")
    code, said = portainer.run_inside(target, container, ["cat", PASSWORD_FILE])
    first = said.strip()
    if code != 0 or not first:
        raise NexusError("the declared password is not the administrator's, and Nexus no longer has the one it made at its "
                         "first start. Set the variable to the password that was set, or change it in the web page")
    secrets.register("the first password of Nexus", first)
    changed = nexusapi.asked(administrator(target, container, first), "PUT",
                             f"{nexusapi.V1}/security/users/admin/change-password", secret, nexusapi.TEXT)
    if changed.code != 204:
        raise NexusError(f"the administrator's password could not be set: {changed.said()}")
    return ours, nexusapi.Item("administrator's password", "changed", "from the one the server made")


def configure(ask: nexusapi.Ask, nexus: Nexus) -> Outcome:
    """Everything the model says, each item by comparison.

    NO UPSTREAM GETS A LOGIN. Everybody in the network reads what the server copies, and nothing in Nexus tells a public
    package from one that only the account may read: its rules know a path and a format. Without a login it copies only
    what an upstream gives everybody. The price is Docker Hub's limit for that, 100 pulls in 6 hours for the network's address.

    The repositories Nexus brings go before our blob store exists, so on the first set-up only; what somebody adds later
    is named and stays."""
    items = []
    if nexusapi._found(ask, f"{nexusapi.V1}/blobstores/file/{BLOB_STORE}") is None:
        items += [nexusapi.removed(ask, name) for name in nexusapi.others(ask, ())]
    if not nexusapi.failures(items):
        items.append(nexusapi.blob_store(ask, BLOB_STORE))
    if not nexusapi.failures(items):
        items.append(nexusapi.realms(ask, [REALM]))
        items += [nexusapi.repository(ask, one, BLOB_STORE) for one in nexus.repositories]
    if not nexusapi.failures(items):  # the role and the tasks name the repositories
        items.append(nexusapi.reader(ask, ROLE, nexus.repositories))
        items += nexusapi.cleanup(ask, [one.name for one in nexus.repositories], [BLOB_STORE], nexus.keep_days)
    if not nexusapi.failures(items):  # nobody reads before the role is right
        items += nexusapi.anonymous(ask, ROLE)
    strangers = nexusapi.others(ask, nexus.repositories)
    notes = [f"not declared and left alone: {', '.join(strangers)}"] if strangers else []
    return Outcome(items, nexusapi.waits_for(ask), notes)


def set_up(target: portainer.PortainerTarget, nexus: Nexus, secret: str) -> Outcome:
    container = _running(target)
    try:
        ask, signed = sign_in(target, container, secret)
        done = configure(ask, nexus)
    except nexusapi.NexusError as error:
        raise NexusError(str(error)) from error
    return done._replace(items=[signed, *done.items])


def please_agree(nexus: Nexus, waiting: "list[str]") -> str:
    """What the person has to do now."""
    what = {"licence": "the licence of Nexus Repository Community Edition "
                       "(https://links.sonatype.com/products/nxrm/ce-eula)",
            "telemetry": "the notice that it sends usage data to Sonatype"}
    return (f"Nexus is set up and serves no file yet: it waits for a person, and simplon does not agree in anybody's name. "
            f"Still open: {' and '.join(what[one] for one in waiting)}. Open {url(nexus)}, sign in as `admin` with the value "
            f"of {password_variable(nexus)}, read and decide, and run this command again")


def proven(target: portainer.PortainerTarget, repositories: "tuple[NexusRepository, ...]" = NEXUS_REPOSITORIES,
           ) -> "list[tuple[str, nexusclient.Verdict]]":
    """One file of each of the kernel's repositories, loaded as anybody."""
    fetch = _anybody(target, _running(target))
    return [(one.name, nexusclient.check(_INSIDE, one.name, fetch)) for one in repositories
            if one.name in nexusclient.PROBES]


# --- how it is doing ----------------------------------------------------------------------------------------


def _disk(target: portainer.PortainerTarget, container: str) -> "int | None":
    """How full the disk under the packages is, in percent, or None when nobody says."""
    code, said = portainer.run_inside(target, container, ["df", "-P", "/nexus-data"])
    found = re.search(r"\s(\d+)%\s", said) if code == 0 else None
    return int(found.group(1)) if found else None


def status(target: portainer.PortainerTarget, nexus: Nexus, secret: str) -> "tuple[list[str], bool]":
    """How the server is doing, and whether that is well: it serves, below its limits, on a disk with room. What could not be
    read is not well."""
    container = _running(target)
    ask = administrator(target, container, secret)
    try:
        waiting, usage = nexusapi.waits_for(ask), nexusapi.usage(ask)
        healthy, said = nexusapi.reports(ask)
    except nexusapi.NexusError as error:
        raise NexusError(str(error)) from error
    lines = [f"licence: {'NOT accepted' if 'licence' in waiting else 'accepted'}",
             f"telemetry notice: {'NOT acknowledged' if 'telemetry' in waiting else 'acknowledged'}"]
    if "telemetry" not in waiting:
        lines.append(f"telemetry: {'gets out' if healthy else f'{said}; after 30 days without, nothing new is stored'}")
    named, reached = carrierproxy.standing(beside(target), route(nexus))
    lines.append(f"name: {named}")
    lines += usage.lines()
    full = _disk(target, container)
    lines.append("disk: not known, `df` did not say" if full is None else
                 f"disk: {full} % used" + ("; a shorter `keep_days:` or a bigger disk is due" if full >= FULL_PERCENT else ""))
    served = proven(target)
    lines += [f"repository {name}: {verdict.said}" for name, verdict in served]
    unproven = [one.name for one in nexus.repositories if one.name not in nexusclient.PROBES]
    if unproven:
        lines.append(f"not checked, because no file of them is known: {', '.join(unproven)}")
    well = (reached and not waiting and healthy is True and usage.read and not usage.over
            and full is not None and full < FULL_PERCENT and all(verdict.serves is nexusclient.Serves.YES for _, verdict in served))
    return lines, well


# --- `support:nexus` without a service of the product's own ----------------------------------------------------


def status_roles(data: "Mapping[str, object]") -> dict[str, str]:
    """The variables `support:nexus status` reads for the declared package servers, each with whether it is secret."""
    roles: dict[str, str] = {}
    for one in carrierspec.declared(data).values():
        if one.nexus is not None and one.portainer is not None:
            roles.update({**portainer.target_roles(one.portainer.url_from), password_variable(one.nexus): secrets.SECRET})
    return roles


def dispatch(member: "str | None") -> int:
    """`status` is the one member: everything else about the server is `deploy:carrier`'s."""
    if not member:
        print("usage: nexus status")
        print("")
        print("  status  how the network's package server is doing; `deploy:carrier` sets it up and cleans it up")
        return 0
    if member != "status":
        log.die(f"nexus {member}: this product declares no `nexus:` section, so it has no Nexus of its own to run. The "
                f"network's package server is set up by `deploy:carrier`; here there is `status`")
    ctx = context.current()
    servers = [(one, one.nexus) for one in carrierspec.declared(ctx.manifest_data(), ctx.manifest_path.name).values()
               if one.nexus is not None]
    try:
        url, well = nexusclient.address(), True
    except nexusclient.AddressError as error:
        log.error(str(error))
        return 1
    if not servers and not url:
        log.error(f"no package server: no carrier here declares `nexus:`, and {nexusclient.VARIABLE} is not set on this "
                  f"machine, so everything is loaded from the internet")
        return 1
    for one, nexus in servers:
        try:
            target = replace(portainer.PortainerTarget.from_carrier(one, STACK), stack_name=STACK)
            lines, fine = status(target, nexus, password(nexus))
        except portainer.PortainerError as error:
            lines, fine = [str(error)], False
        well = well and fine
        for line in lines:
            print(f"{one.name}: {line}")
    if not url:
        print(f"this machine: {nexusclient.VARIABLE} is not set, so it loads from the internet")
        return 0 if well else 1
    if not url.startswith("https:"):
        print(f"this machine: {url} is plain HTTP, so only what a checkout verifies itself may come from it; the rest "
              f"{nexusclient.PLAIN_HTTP} and is loaded from the internet")
    for name in nexusclient.PROBES:
        verdict = nexusclient.check(url, name)
        well = well and verdict.serves is nexusclient.Serves.YES
        print(f"this machine: {name} at {url}: {verdict.said}")
    return 0 if well else 1
