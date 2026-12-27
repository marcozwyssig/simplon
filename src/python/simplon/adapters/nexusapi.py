"""The administration of a Nexus through its public REST API (si#1393): what it should be, and the difference to what it is.

EVERY WRITE IS A COMPARISON FIRST. Each item is read, compared with what is declared and written only when it differs, so a
second run writes nothing. The one exception is an upstream's password, which Nexus never gives back.

TWO ADDRESSES ARE A PERSON'S. The licence and the telemetry notice are read here and never written: `asked` refuses
anything but a GET there. Whoever runs the server agrees to them in its web page.

ONLY THE PUBLIC API, because the licence rules the other one out. That is also why packages are removed by the "delete
unused components" task and not by a cleanup policy: the public API of 3.99.2 has no way to write a policy.

HOW a request gets there is the caller's: `Ask` is one request, and `carriernexus` and `nexusproxy` bring their own.
"""
from __future__ import annotations

import json
from typing import Callable, Iterable, Mapping, NamedTuple, Sequence

from simplon.model.carrierspec import NexusRepository

V1 = "/service/rest/v1"
LICENCE = f"{V1}/system/eula"
TELEMETRY = f"{V1}/system/mandatory-telemetry-acknowledgement"
A_PERSONS = (LICENCE, TELEMETRY)

#: What Community Edition holds, read 2026-12-27 on help.sonatype.com/en/usage-center.html. Above either nothing new is
#: stored until both are below again.
MAX_COMPONENTS = 40_000
MAX_REQUESTS_A_DAY = 100_000

PURGE_TASK = "repository.purge-unused"
COMPACT_TASK = "blobstore.compact"
#: Every night: first what nobody asked for is marked, then the disk is freed. Nexus' own cleanup runs at 01:00.
PURGE_AT = "0 30 1 * * ?"
COMPACT_AT = "0 0 3 * * ?"

#: How long Nexus remembers that an upstream does not have something. Its default is a day, and an upstream that limits
#: requests answers wrongly for minutes.
NOT_FOUND_MINUTES = 5
#: A file never changes under its name; a list is asked for again after a day.
FOREVER, LIST_MINUTES = -1, 1440


class NexusError(RuntimeError):
    """What the server did not do, in a sentence."""


class Answer(NamedTuple):
    """The answer to one request; no code when nothing answered."""

    code: "int | None"
    body: str = ""

    def json(self) -> object:
        try:
            return json.loads(self.body)
        except ValueError as error:
            raise NexusError(f"Nexus answered with something that is no JSON: {self.body[:200]!r}") from error

    def said(self) -> str:
        return "no answer" if self.code is None else f"HTTP {self.code} {self.body.strip()[:300]}".strip()


#: One request as the administrator: method, path, body or None, the body's type.
Ask = Callable[[str, str, "str | None", str], Answer]
JSON = "application/json"
TEXT = "text/plain"


class Item(NamedTuple):
    """What became of one declared thing. `outcome` is created, changed, as declared, written or failed."""

    what: str
    outcome: str
    why: str = ""

    @property
    def failed(self) -> bool:
        return self.outcome == "failed"

    @property
    def wrote(self) -> bool:
        return self.outcome in ("created", "changed", "removed")

    def line(self) -> str:
        return f"{self.what}: {self.outcome}" + (f" ({self.why})" if self.why else "")


def asked(ask: Ask, method: str, path: str, body: object = None, kind: str = JSON) -> Answer:
    """One request. The licence and the telemetry notice can be read this way and not answered."""
    if method != "GET" and path.partition("?")[0].rstrip("/") in A_PERSONS:
        raise NexusError(f"{path} is answered by a person in Nexus' web page and never by simplon")
    return ask(method, path, None if body is None else body if isinstance(body, str) else json.dumps(body), kind)


def _read(ask: Ask, path: str) -> object:
    answer = asked(ask, "GET", path)
    if answer.code != 200:
        raise NexusError(f"{path} could not be read: {answer.said()}")
    return answer.json()


def _holds(there: object, wanted: object) -> bool:
    """Whether `there` says everything `wanted` says; what it says beyond that is Nexus' own."""
    if isinstance(wanted, Mapping):
        return isinstance(there, Mapping) and all(_holds(there.get(key), value) for key, value in wanted.items())
    return there == wanted


def _settled(what: str, ask: Ask, path: str, wanted: Mapping[str, object], *, create: str, there: "object | None",
             ) -> Item:
    """Create or change one thing whose current state is `there`, None when it does not exist."""
    if there is not None and _holds(there, wanted):
        return Item(what, "as declared")
    answer = asked(ask, "PUT", path, wanted) if there is not None else asked(ask, "POST", create, wanted)
    if answer.code not in (200, 201, 204):
        return Item(what, "failed", answer.said())
    return Item(what, "changed" if there is not None else "created")


def _found(ask: Ask, path: str) -> "object | None":
    """What stands at `path`, None when there is nothing."""
    answer = asked(ask, "GET", path)
    if answer.code == 404:
        return None
    if answer.code != 200:
        raise NexusError(f"{path} could not be read: {answer.said()}")
    return answer.json()


# --- the parts ----------------------------------------------------------------------------------------


def blob_store(ask: Ask, name: str) -> Item:
    there = _found(ask, f"{V1}/blobstores/file/{name}")
    return _settled(f"blob store {name}", ask, f"{V1}/blobstores/file/{name}", {"path": name} if there else
                    {"name": name, "path": name}, create=f"{V1}/blobstores/file", there=there)


def realms(ask: Ask, wanted: Iterable[str]) -> Item:
    """Switch further ways of signing in on; the ones that are on stay on."""
    path = f"{V1}/security/realms/active"
    active = _read(ask, path)
    missing = [name for name in wanted if name not in active] if isinstance(active, list) else list(wanted)
    if not missing:
        return Item("sign-in", "as declared")
    answer = asked(ask, "PUT", path, [*(active if isinstance(active, list) else []), *missing])
    return Item("sign-in", "changed", ", ".join(missing)) if answer.code == 204 else Item("sign-in", "failed", answer.said())


#: `format:` as the model says it, as the API's path says it and as a privilege says it.
_PRIVILEGE = {"maven": "maven2"}


def _repository(one: NexusRepository, store: str, login: "tuple[str, str] | None") -> dict[str, object]:
    body: dict[str, object] = {
        "name": one.name, "online": True,
        "storage": {"blobStoreName": store, "strictContentTypeValidation": one.format in ("npm", "nuget", "pypi")},
        "proxy": {"remoteUrl": one.upstream, "contentMaxAge": FOREVER, "metadataMaxAge": LIST_MINUTES},
        "negativeCache": {"enabled": True, "timeToLive": NOT_FOUND_MINUTES},
        "httpClient": {"blocked": False, "autoBlock": True, "authentication": None if login is None else {
            "type": "username", "username": login[0]}}}
    if one.format == "docker":
        hub = one.upstream.rstrip("/") == "https://registry-1.docker.io"
        body["docker"] = {"v1Enabled": False, "forceBasicAuth": False, "pathEnabled": True}
        body["dockerProxy"] = {"indexType": "HUB" if hub else "REGISTRY", "cacheForeignLayers": False}
    if one.format == "maven":
        body["maven"] = {"versionPolicy": "MIXED", "layoutPolicy": "PERMISSIVE", "contentDisposition": "INLINE"}
    if one.format == "nuget":
        body["nugetProxy"] = {"queryCacheItemMaxAge": 3600, "nugetVersion": "V3"}
    return body


def repository(ask: Ask, one: NexusRepository, store: str, login: "tuple[str, str] | None" = None) -> Item:
    """One repository that copies from its upstream. With a login it is written every time, because nobody can see whether
    the password there is still the same."""
    what, path = f"repository {one.name}", f"{V1}/repositories/{one.format}/proxy"
    there, wanted = _found(ask, f"{path}/{one.name}"), _repository(one, store, login)
    if login is None:
        return _settled(what, ask, f"{path}/{one.name}", wanted, create=path, there=there)
    same = there is not None and _holds(there, wanted)
    client = wanted["httpClient"]
    assert isinstance(client, dict)
    client["authentication"] = {**client["authentication"], "password": login[1]}
    item = _settled(what, ask, f"{path}/{one.name}", wanted, create=path, there=there)
    return Item(what, "written", "with its login, which Nexus does not show") if same and item.outcome == "changed" else item


def others(ask: Ask, declared: Iterable[NexusRepository]) -> list[str]:
    """The repositories on the server that nobody declares."""
    known = {one.name for one in declared}
    listed = _read(ask, f"{V1}/repositories")
    return sorted(str(one["name"]) for one in listed if one["name"] not in known) if isinstance(listed, list) else []


def removed(ask: Ask, name: str) -> Item:
    answer = asked(ask, "DELETE", f"{V1}/repositories/{name}")
    what = f"repository {name}, which Nexus brings"
    return Item(what, "removed") if answer.code == 204 else Item(what, "failed", answer.said())


def reader(ask: Ask, name: str, repositories: Iterable[NexusRepository]) -> Item:
    """The role that may read exactly these repositories."""
    allowed = sorted(f"nx-repository-view-{_PRIVILEGE.get(one.format, one.format)}-{one.name}-{act}"
                     for one in repositories for act in ("browse", "read"))
    path = f"{V1}/security/roles/{name}"
    there = _found(ask, path)
    if isinstance(there, dict):
        there["privileges"] = sorted(there.get("privileges") or [])
    return _settled(f"role {name}", ask, path, {"id": name, "name": name, "description": "Reads the declared repositories",
                                                "privileges": allowed, "roles": []},
                    create=f"{V1}/security/roles", there=there)


def anonymous(ask: Ask, role: str) -> list[Item]:
    """Everybody may read what `role` may, without signing in.

    THE ROLE FIRST: as shipped, the anonymous user reads every repository, also one added later with a login."""
    found = _read(ask, f"{V1}/security/users?userId=anonymous")
    users = [one for one in found if isinstance(one, dict) and one.get("userId") == "anonymous"
             ] if isinstance(found, list) else []
    if not users:
        return [Item("anonymous reading", "failed", "the server has no user `anonymous`")]
    user = users[0]
    wanted = {**{key: user.get(key) for key in ("userId", "firstName", "lastName", "emailAddress", "source")},
              "status": "active", "roles": [role]}
    first = _settled("the anonymous user's role", ask, f"{V1}/security/users/anonymous", wanted,
                     create=f"{V1}/security/users", there=user)
    if first.failed:
        return [first]
    path = f"{V1}/security/anonymous"
    return [first, _settled("anonymous reading", ask, path, {"enabled": True, "userId": "anonymous",
                                                             "realmName": "NexusAuthorizingRealm"},
                            create=path, there=_read(ask, path))]


# --- removing what nobody asked for ---------------------------------------------------------------------


def _tasks(ask: Ask) -> list[dict]:
    found: list[dict] = []
    token = ""
    while True:
        page = _read(ask, f"{V1}/tasks" + (f"?continuationToken={token}" if token else ""))
        if not isinstance(page, dict) or not isinstance(page.get("items"), list):
            raise NexusError("Nexus did not list its tasks")
        found += page["items"]
        token = str(page.get("continuationToken") or "")
        if not token:
            return found


def cleanup(ask: Ask, repositories: Iterable[str], stores: Iterable[str], keep_days: int) -> list[Item]:
    """The nightly tasks: one per repository that removes what nobody asked for in `keep_days`, and one per blob store that
    gives the disk back. WITHOUT THE SECOND NOTHING GETS SMALLER: the first only marks, and a new server has none."""
    wanted = [(f"simplon: unused {name}", PURGE_TASK, PURGE_AT, {"repositoryName": name, "lastUsed": str(keep_days)})
              for name in repositories]
    wanted += [(f"simplon: free the disk of {name}", COMPACT_TASK, COMPACT_AT,
                {"blobstoreName": name, "blobsOlderThan": "0"}) for name in stores]
    there = {str(task.get("name")): task for task in _tasks(ask)}
    done = []
    for name, kind, at, properties in wanted:
        task = there.get(name)
        what = f"task `{name.removeprefix('simplon: ')}`"
        if task is not None and task.get("type") == kind and task.get("enabled") is True \
                and task.get("cronExpression") == at and _holds(task.get("properties"), properties):
            done.append(Item(what, "as declared"))
            continue
        body = {"name": name, "enabled": True, "notificationCondition": "FAILURE",
                "frequency": {"schedule": "cron", "cronExpression": at}, "properties": properties}
        answer = asked(ask, "PUT", f"{V1}/tasks/{task['id']}", body) if task is not None \
            else asked(ask, "POST", f"{V1}/tasks", {**body, "type": kind})
        done.append(Item(what, "failed", answer.said()) if answer.code not in (200, 201, 204)
                    else Item(what, "created" if task is None else "changed"))
    return done


# --- what a person has to do, and how full it is ----------------------------------------------------------


def waits_for(ask: Ask) -> list[str]:
    """What a person still has to agree to in the web page: `licence`, `telemetry`, both or none."""
    licence, notice = _read(ask, LICENCE), _read(ask, TELEMETRY)
    if not isinstance(licence, dict) or not isinstance(notice, dict):
        raise NexusError("Nexus does not say whether its licence is accepted")
    return [name for name, agreed in (("licence", licence.get("accepted")), ("telemetry", notice.get("acknowledgement")))
            if agreed is not True]


class Usage(NamedTuple):
    """What the server counted, None for what it does not say. NEVER 0 FOR AN UNKNOWN: that would read as "plenty of room"."""

    components: "int | None"
    requests: "int | None"
    day: str = ""

    @property
    def over(self) -> bool:
        return (self.components or 0) >= MAX_COMPONENTS or (self.requests or 0) >= MAX_REQUESTS_A_DAY

    def lines(self) -> list[str]:
        def one(what: str, number: "int | None", limit: int) -> str:
            if number is None:
                return f"{what}: not known, the server has not counted yet or does not say"
            full = "; ABOVE THE LIMIT, so nothing new is stored" if number >= limit else ""
            return f"{what}: {number} of {limit} ({number * 100 // limit} %){full}"
        return [one("components", self.components, MAX_COMPONENTS),
                one(f"requests on {self.day}" if self.day else "requests a day", self.requests, MAX_REQUESTS_A_DAY)]


def _latest(ask: Ask, metric: str) -> "tuple[int | None, str]":
    """The newest day's number. Nexus lists a day more than once, so the largest of that day counts."""
    answer = asked(ask, "GET", f"{V1}/usage-history?metric={metric}&period=daily")
    if answer.code != 200:
        return None, ""
    try:
        said = answer.json()
    except NexusError:
        return None, ""
    points = said.get("data") if isinstance(said, dict) else None
    days = [(str(point["date"]), point["value"]) for point in points or []
            if isinstance(point, dict) and isinstance(point.get("value"), int) and "date" in point]
    if not days:
        return None, ""
    day = max(days)[0]
    return max(value for date, value in days if date == day), day


def usage(ask: Ask) -> Usage:
    components, _ = _latest(ask, "components")
    requests, day = _latest(ask, "requests")
    return Usage(components, requests, day)


def reports(ask: Ask) -> "tuple[bool | None, str]":
    """Whether the server gets its telemetry out, and what it says. After 30 days without, it stores nothing any more."""
    answer = asked(ask, "GET", f"{V1}/status/check")
    try:
        said = answer.json()
    except NexusError:
        said = None
    check = said.get("Baseline Telemetry") if isinstance(said, dict) else None
    if not isinstance(check, dict) or not isinstance(check.get("healthy"), bool):
        return None, "the server does not say whether its telemetry gets out"
    return check["healthy"], str(check.get("message") or "")


# --- the request itself -----------------------------------------------------------------------------------

#: How curl marks the status code, because the body can be anything.
CODE_MARK = "simplon-http-code="


def curl_config(url: str, method: str, *, password: str = "", body: "str | None" = None, kind: str = JSON,
                seconds: float = 25) -> str:
    """The request as a config file for `curl -K`, so that neither the password nor the body is on a command line."""
    lines = [("url", url), ("request", method), ("max-time", f"{seconds:g}"), ("connect-timeout", "5"),
             ("write-out", f"\n{CODE_MARK}%{{http_code}}")]
    if password:
        lines.append(("user", f"admin:{password}"))
    if body is not None:
        lines += [("header", f"Content-Type: {kind}"), ("data-raw", body)]
    return "silent\nshow-error\ngloboff\n" + "".join(f'{key} = "{_quoted(value)}"\n' for key, value in lines)


def _quoted(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n").replace("\r", "\\r")


def curl_answer(text: str) -> Answer:
    """What curl printed for a request of `curl_config`."""
    body, mark, code = text.rpartition(CODE_MARK)
    if not mark or not code.strip().isdigit() or int(code) == 0:
        return Answer(None, text.strip()[:300])
    return Answer(int(code), body.removesuffix("\n"))


def failures(items: Sequence[Item]) -> list[Item]:
    return [item for item in items if item.failed]
