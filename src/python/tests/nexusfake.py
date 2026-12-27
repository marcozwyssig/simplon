"""A Nexus in memory for the unit tests of its set-up (si#1393).

ITS LIMIT: it answers as 3.99.2 was measured to on 2026-12-27 (codes, what a second POST says, what is given back), and it
confirms nothing about another version. `test_carriernexus_e2e.py` asks the real one the same questions.
"""
from __future__ import annotations

import json

from simplon.adapters import nexusapi
from simplon.adapters.nexusapi import V1, Answer


class FakeNexus:
    """One server. `writes` lists every request that is no GET; `refuse` answers a path with a code of its own."""

    def __init__(self, repositories: "list[str] | None" = None, stores: "list[str] | None" = None) -> None:
        self.things: dict[str, dict] = {}
        self.tasks: list[dict] = []
        self.repositories = {name: "maven" for name in repositories or []}
        self.stores = stores or ["default"]
        self.agreed = {nexusapi.LICENCE: {"accepted": False}, nexusapi.TELEMETRY: {"acknowledgement": False}}
        self.usage: dict[str, object] = {}
        self.checks: dict = {}
        self.realms: list[str] = ["NexusAuthenticatingRealm"]
        self.anonymous = {"enabled": False, "userId": "anonymous", "realmName": "NexusAuthorizingRealm"}
        self.user = {"userId": "anonymous", "firstName": "Anonymous", "lastName": "User", "status": "active",
                     "emailAddress": "anonymous@example.org", "source": "default", "roles": ["nx-anonymous"]}
        self.writes: list[str] = []
        self.refuse: dict[str, Answer] = {}

    def __call__(self, method: str, path: str, body: "str | None" = None, kind: str = nexusapi.JSON) -> Answer:
        said = json.loads(body) if body is not None and kind == nexusapi.JSON else None
        if method != "GET":
            self.writes.append(f"{method} {path}")
        for start, answer in self.refuse.items():
            if path.startswith(start):
                return answer
        return self._answer(method, path, said)

    def _answer(self, method: str, path: str, said: object) -> Answer:
        def given(value: object, code: int = 200) -> Answer:
            return Answer(code, json.dumps(value))

        bare, _, query = path.partition("?")
        if bare in self.agreed:
            return given(self.agreed[bare]) if method == "GET" else Answer(204)
        if bare == f"{V1}/security/realms/active":
            if method == "PUT":
                self.realms = list(said)
                return Answer(204)
            return given(self.realms)
        if bare == f"{V1}/security/anonymous":
            if method == "PUT":
                self.anonymous = dict(said)
            return given(self.anonymous)
        if bare.startswith(f"{V1}/security/users"):
            if method == "PUT":
                self.user = {**said, "externalRoles": []}
                return Answer(204)
            return given([self.user])
        if bare == f"{V1}/blobstores":
            return given([{"name": name, "blobCount": 1, "totalSizeInBytes": 2, "availableSpaceInBytes": 3}
                          for name in self.stores])
        if bare == f"{V1}/usage-history":
            metric = query.split("metric=")[1].split("&")[0]
            return given({"metric": metric, "period": "daily", "data": self.usage.get(metric, [])})
        if bare == f"{V1}/status/check":
            return given(self.checks)
        if bare == f"{V1}/repositories":
            return given([{"name": name, "format": fmt} for name, fmt in self.repositories.items()])
        if bare.startswith(f"{V1}/repositories/") and method == "DELETE":
            return Answer(204 if self.repositories.pop(bare.rsplit("/", 1)[1], None) else 404)
        if bare.startswith(f"{V1}/tasks"):
            return self._task(method, bare, said)
        return self._thing(method, bare, said)

    def _task(self, method: str, path: str, said: object) -> Answer:
        ident = path.removeprefix(f"{V1}/tasks").strip("/")
        if method == "GET":
            return Answer(200, json.dumps({"items": self.tasks, "continuationToken": None}))
        shown = {"name": said["name"], "enabled": said["enabled"], "properties": said["properties"],
                 "cronExpression": said["frequency"]["cronExpression"]}
        if method == "POST":
            self.tasks.append({"id": f"t{len(self.tasks)}", "type": said["type"], **shown})
            return Answer(201)
        next(task for task in self.tasks if task["id"] == ident).update(shown)
        return Answer(204)

    def _thing(self, method: str, path: str, said: object) -> Answer:
        """A role, a file blob store or a repository: read, created or changed under its own path."""
        if method == "GET":
            return Answer(200, json.dumps(self._shown(self.things[path]))) if path in self.things else Answer(404)
        if method == "PUT":
            if path not in self.things:
                return Answer(404)
            login = (said.get("httpClient") or {}).get("authentication")
            if login is not None and not login.get("password"):
                return Answer(400, "password must not be null")
            self.things[path].update(said)
            return Answer(204)
        path = f"{path}/{said.get('name') or said.get('id')}"
        if path in self.things:
            return Answer(400, "Name is already used")
        self.things[path] = said
        if "/repositories/" in path:
            self.repositories[said["name"]] = path.split("/repositories/")[1].split("/")[0]
        return Answer(201)

    @staticmethod
    def _shown(thing: dict) -> dict:
        shown = json.loads(json.dumps(thing))
        login = (shown.get("httpClient") or {}).get("authentication")
        if login:
            login.pop("password", None)
        return shown
