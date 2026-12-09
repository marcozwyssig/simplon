"""`docs:workflows-census` (si#1022): per reachable product, which workflows the kernel derives and which stay the
product's own, and why - measured over the GitHub API and written to a dated data file a site renders.

WHY A TASK AND NOT A PAGE. The 2026-12-08 consistency review computed this table once with a scratch script.
Typed into a page, it is wrong on the first day nobody checks it; computed here, the page renders whatever the
last run measured and says when that was.

THE POPULATION IS COMPUTED, NOT LISTED. A product is a repository of the owner of THIS product's repository that
carries a root `<stem>.sh` beside a root `<stem>.yaml` - the launcher and the manifest `init` writes. The stem is
not the repository's name (secure-windows-images carries `swi.sh` and `swi.yaml`). `surface.CONSUMERS` is not the
population: it names who imports the kernel's Python surface, a different question, and it was found short of two
products for this one (si#1022).

WHAT EACH FILE IS. Every `*.yml`/`*.yaml` under `.github/workflows/` of a product, and every entry of its manifest's
`workflows:` section, gets one class:

  * `exception` - a `workflows:` entry that carries `exception: "<reason>"` (si#864), or `handwritten:`, the word
    si#864 folds into it. The reason is kept, with the tickets it names; a reason that names none says so.
  * `declared` - any other `workflows:` entry: the product wrote the jobs, the kernel renders them.
  * `derived` - a file no entry declares that carries the kernel's `# GENERATED from ` first line.
  * `foreign` - a file no entry declares and the kernel did not write: an undeclared foreign file.
  * `missing` - an entry whose file is not there, the mirror image of a foreign file.

READ-ONLY, AND NO PRODUCT CODE RUNS. Only GET requests leave this module, and a fetched manifest is parsed with
`yaml.safe_load` as data; nothing of another product is imported or executed.

A FAILED FETCH IS RED, NEVER AN EMPTY TABLE (the recurring defect). Every request either answers 200 or raises
`github.Unanswered` with the status and GitHub's own message, and the task then writes NOTHING: the previous data
file stays as it was, with its own date, and the run is rc 1. A path is followed only once its parent listing has
named it, so a 404 is never read as "there is no such directory". And the token has to be the owner's own: GitHub
lists another user's private repositories to nobody, so a population read through somebody else's token would be
short by exactly the private products, without a word. The owner's own token without the `repo` scope is short
the same way, so a classic token's `X-OAuth-Scopes` has to name it. A fine-grained or App token carries no such
header, and what it may read cannot be told from the answer: such a token limited to some repositories still
yields a short population. That limit is unguarded here; the owner-wide App token is #1026.
"""
from __future__ import annotations

import base64
import datetime
import json
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, dataclass, field
from typing import Literal

import requests
import yaml

from simplon.adapters import github, githubpackages
from simplon.kernel import log
from simplon.manifest import context
from simplon.manifest.layout import validate_relative_dir
from simplon.tasks import gitops, workflowgen

#: One GET of the API, `path` relative to its base (`/user/repos?page=2`), answering the decoded JSON or raising
#: `github.Unanswered`. The seam the tests stand in for.
Get = Callable[[str], object]

Class = Literal["derived", "declared", "exception", "foreign", "missing"]

#: The order the page and the counts list the classes in: what the kernel owns first, what it does not last.
CLASSES: tuple[Class, ...] = ("derived", "declared", "exception", "foreign", "missing")

#: `si#864`, `#916`, `netctl#1280`: a ticket a reason names.
_TICKET = re.compile(r"(?<![\w#/.-])(?:[\w.-]+/)?(?:[\w.-]+)?#\d+\b")

#: How long one request may take; the calls are small, and a hung connection must not hold the run.
TIMEOUT_S = 30
PER_PAGE = 100


@dataclass(frozen=True)
class Row:
    """One workflow of one product, classified."""
    path: str
    cls: Class
    key: str = ""
    reason: str = ""
    tickets: tuple[str, ...] = ()


@dataclass(frozen=True)
class Product:
    repository: str
    manifest: str
    rows: tuple[Row, ...] = field(default_factory=tuple)


def stems(names: Sequence[str]) -> list[str]:
    """The stems with both a `<stem>.sh` and a `<stem>.yaml` among a repository's root file names."""
    shells = {name[:-3] for name in names if name.endswith(".sh")}
    return sorted(stem for stem in shells if f"{stem}.yaml" in names)


def tickets(reason: str) -> tuple[str, ...]:
    """The tickets a reason names, in the order it names them."""
    return tuple(dict.fromkeys(_TICKET.findall(reason)))


def classify(manifest: str, workflows: Mapping[str, str], where: str) -> tuple[Row, ...]:
    """Every workflow file and every `workflows:` entry of one product, classified.

    `manifest` is the manifest's text, `workflows` maps each file under the workflows directory to its first line,
    `where` names the manifest in a refusal. A manifest that is no mapping, or a `workflows:` entry that is none,
    cannot be classified and raises: a row guessed for it would be a table that looks measured."""
    try:
        data = yaml.safe_load(manifest)
    except yaml.YAMLError as broken:
        raise github.Unanswered(f"{where} is not YAML, so its workflows cannot be classified: {broken}") from None
    if not isinstance(data, Mapping):
        raise github.Unanswered(f"{where} is not a mapping, so its workflows cannot be classified")
    section = data.get("workflows") or {}
    if not isinstance(section, Mapping):
        raise github.Unanswered(f"{where}: `workflows:` is not a mapping, so its workflows cannot be classified")
    rows: list[Row] = []
    declared: set[str] = set()
    for key, body in section.items():
        if not isinstance(body, Mapping):
            raise github.Unanswered(f"{where}: `workflows: {key}:` is not a mapping, so it cannot be classified")
        path = str(body.get("path") or f"{workflowgen.DIRECTORY}/{key}.yml")
        declared.add(path)
        said = body.get("exception", body.get("handwritten"))
        reason = "" if said is None else str(said)
        cls: Class = "missing" if path not in workflows else "declared" if said is None else "exception"
        rows.append(Row(path=path, cls=cls, key=str(key), reason=reason, tickets=tickets(reason)))
    for path, first in workflows.items():
        if path in declared:
            continue
        rows.append(Row(path=path, cls="derived" if first.startswith(workflowgen.GENERATED_PREFIX) else "foreign"))
    return tuple(sorted(rows, key=lambda row: row.path))


def _listing(get: Get, repository: str, path: str) -> list[Mapping[str, object]]:
    answer = get(f"/repos/{repository}/contents/{path}")
    if not isinstance(answer, list):
        raise github.Unanswered(f"{repository}: `{path or '/'}` did not answer a directory listing")
    return [entry for entry in answer if isinstance(entry, Mapping)]


def _text(get: Get, repository: str, path: str) -> str:
    answer = get(f"/repos/{repository}/contents/{path}")
    if not isinstance(answer, Mapping) or answer.get("encoding") != "base64":
        raise github.Unanswered(f"{repository}: `{path}` did not answer a file's content")
    return base64.b64decode(str(answer.get("content", ""))).decode("utf-8")


def _names(entries: Sequence[Mapping[str, object]], kind: str) -> list[str]:
    return [str(entry.get("name")) for entry in entries if entry.get("type") == kind]


def _workflow_files(get: Get, repository: str, root: Sequence[Mapping[str, object]]) -> dict[str, str]:
    """Each workflow file to its first line. A directory is followed only where its parent listed it."""
    parent, child = workflowgen.DIRECTORY.split("/")
    if parent not in _names(root, "dir"):
        return {}
    if child not in _names(_listing(get, repository, parent), "dir"):
        return {}
    files = [name for name in _names(_listing(get, repository, workflowgen.DIRECTORY), "file")
             if name.endswith((".yml", ".yaml"))]
    return {f"{workflowgen.DIRECTORY}/{name}":
            (_text(get, repository, f"{workflowgen.DIRECTORY}/{name}").splitlines() or [""])[0]
            for name in sorted(files)}


def repositories(get: Get, owner: str) -> list[str]:
    """Every repository `owner` owns, private ones included, as `owner/name`, sorted.

    Read through `/user/repos`, which lists the token holder's own repositories, so the token must be the owner's:
    `/users/<owner>/repos` answers another user's public repositories only, and a population read through it would
    lose every private product without a word."""
    login = get("/user")
    holder = str(login.get("login", "")) if isinstance(login, Mapping) else ""
    if holder.lower() != owner.lower():
        raise github.Unanswered(
            f"the token answers as '{holder or '?'}', not as '{owner}', the owner of this repository: GitHub lists "
            f"a user's private repositories to that user alone, so the population would be short by every private "
            f"product. Run it with {owner}'s own token")
    names: list[str] = []
    page = 1
    while True:
        answer = get(f"/user/repos?affiliation=owner&per_page={PER_PAGE}&page={page}")
        if not isinstance(answer, list):
            raise github.Unanswered(f"/user/repos page {page} did not answer a list")
        names += [str(repo["full_name"]) for repo in answer if isinstance(repo, Mapping) and "full_name" in repo]
        if len(answer) < PER_PAGE:
            return sorted(names)
        page += 1


def measure(get: Get, owner: str) -> list[Product]:
    """The products of `owner` and each one's workflows, classified."""
    products: list[Product] = []
    for repository in repositories(get, owner):
        root = _listing(get, repository, "")
        for stem in stems(_names(root, "file")):
            manifest = f"{stem}.yaml"
            files = _workflow_files(get, repository, root)
            rows = classify(_text(get, repository, manifest), files, f"{repository}/{manifest}")
            products.append(Product(repository=repository, manifest=manifest, rows=rows))
    return products


def document(products: Sequence[Product], owner: str, measured: datetime.date) -> dict[str, object]:
    """The data file's content. The counts are computed here, so the page types none."""
    def counts(rows: Sequence[Row]) -> dict[str, int]:
        return {cls: sum(1 for row in rows if row.cls == cls) for cls in CLASSES}
    every = [row for product in products for row in product.rows]
    return {
        "measured": measured.isoformat(),
        "owner": owner,
        "population": (f"every repository {owner} owns with a root `<stem>.sh` beside a root `<stem>.yaml`"),
        "classes": list(CLASSES),
        "counts": counts(every),
        "products": [{"repository": product.repository, "manifest": product.manifest,
                      "counts": counts(product.rows),
                      "workflows": [{**asdict(row), "tickets": list(row.tickets)} for row in product.rows]}
                     for product in products],
    }


def _http(api: str, token: str) -> Get:
    session = requests.Session()
    session.headers.update({"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
                            "X-GitHub-Api-Version": "2022-11-28"})

    def get(path: str) -> object:
        try:
            response = session.get(f"{api}{path}", timeout=TIMEOUT_S)
        except requests.RequestException as failed:
            raise github.Unanswered(f"GET {path} did not answer: {failed}") from None
        if response.status_code != 200:
            try:
                said = response.json().get("message", "")
            except ValueError:
                said = response.text[:200]
            raise github.Unanswered(f"GET {path} answered {response.status_code}: {said}")
        scopes = response.headers.get("X-OAuth-Scopes")
        if scopes is not None and "repo" not in {scope.strip() for scope in scopes.split(",")}:
            raise github.Unanswered(
                f"the token's scopes are '{scopes}', without the `repo` scope: GitHub lists such a token only the "
                f"public repositories, so the population would be short by every private product. Run it with a "
                f"token that carries `repo`")
        return response.json()
    return get


def census(output: str) -> int:
    """Measure every reachable product's workflows and write the dated data file to `output`."""
    ctx = context.current()
    relative = validate_relative_dir(
        output, "the census output path",
        "give a plain relative path under the product root, e.g. 'site/data/workflow-census.json'",
        inside="the product root")
    try:
        name, api = github.where(gitops.origin_url())
        token = githubpackages.token()
        owner = name.split("/", 1)[0]
        products = measure(_http(api, token), owner)
    except (github.Unanswered, githubpackages.PackageError) as failed:
        log.error(f"workflow census: {failed} - nothing written, {relative} keeps its last measurement")
        return 1
    if not products:
        log.error(f"workflow census: no repository of {owner} carries a root `<stem>.sh` beside `<stem>.yaml`, "
                  f"not even this one - nothing written, {relative} keeps its last measurement")
        return 1
    data = document(products, owner, datetime.datetime.now(datetime.timezone.utc).date())
    path = ctx.root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    every = [row for product in products for row in product.rows]
    said = ", ".join(f"{sum(1 for row in every if row.cls == cls)} {cls}" for cls in CLASSES)
    log.ok(f"workflow census: {len(products)} product(s), {said} -> {relative}")
    return 0
