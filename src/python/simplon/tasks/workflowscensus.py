"""`docs:workflows-census` (si#1022): per reachable product, which workflows the kernel derives and which stay the
product's own, and why - measured over the GitHub API and written to a dated data file a site renders.

WHY A TASK AND NOT A PAGE. The 2026-12-08 consistency review computed this table once with a scratch script.
Typed into a page, it is wrong on the first day nobody checks it; computed here, the page renders whatever the
last run measured and says when that was.

THE POPULATION IS COMPUTED, NOT LISTED. A product is a repository of the owner of THIS product's repository that
carries a root `<stem>.sh` beside its manifest: a root `<stem>.yaml`, or a firn model below `src/firn/delivery/`
(si#1346). The stem is not the repository's name (secure-windows-images carries `swi.sh` and `swi.yaml`). Beside a
model the launcher is told from any other script by its `LAUNCH_PRODUCT=<stem>` line. A launcher with NEITHER form,
or a model without a launcher, is no product that can be measured: it is named, in the log and in the data file.
`surface.CONSUMERS` is not the population: it names who imports the kernel's Python surface, a different question,
and it was found short of two products for this one (si#1022).

WHAT EACH FILE IS. Every `*.yml`/`*.yaml` under `.github/workflows/` of a product, and every entry of its manifest's
`workflows:` section, gets one class:

  * `exception` - a `workflows:` entry that carries `exception: "<reason>"` (si#864), or `handwritten:`, the word
    si#864 folds into it. The reason is kept, with the tickets it names; a reason that names none says so.
  * `declared` - any other `workflows:` entry: the product wrote the jobs, the kernel renders them.
  * `derived` - a file no entry declares that carries the kernel's `# GENERATED from ` first line.
  * `foreign` - a file no entry declares and the kernel did not write: an undeclared foreign file.
  * `missing` - an entry whose file is not there, the mirror image of a foreign file.

AN ESTATE IS NO PRODUCT (si#1405). A repository that says where something runs and builds nothing itself is not in the
table; the log and the data file say how many there are and never which.

READ-ONLY, AND NO PRODUCT CODE RUNS. Only GET requests leave this module, and a fetched manifest is parsed with
`yaml.safe_load` as data; nothing of another product is imported or executed. A fetched MODEL becomes that manifest
in firn's container as at a start (`adapters.modelstart`): no network, no mount, the model on stdin. It is always THIS
kernel's firn and metamodel; an image a product names in `src/firn/delivery/firn.pin` is that product's choice for
its own runs and is not started here. A model they cannot read is red, like a YAML nobody can parse.

A FAILED FETCH IS RED, NEVER AN EMPTY TABLE (the recurring defect). Every request either answers 200 or raises
`github.Unanswered` with the status and GitHub's own message, and the task then writes NOTHING: the previous data
file stays as it was, with its own date, and the run is rc 1. A path is followed only once its parent listing has
named it, so a 404 is never read as "there is no such directory". The one refusal that is a result is GitHub's answer
for the root of a repository without a commit, 404 with the words of `_EMPTY`: it holds no product and is passed over
(si#1348). Every other 404 is red, and so is that one the day GitHub words it differently. And the token has to be the owner's own: GitHub
lists another user's private repositories to nobody, so a population read through somebody else's token would be
short by exactly the private products, without a word. The owner's own token without the `repo` scope is short
the same way, so a classic token's `X-OAuth-Scopes` has to name it. A fine-grained or App token carries no such
header, and what it may read cannot be told from the answer: such a token limited to some repositories still
yields a short population. That limit is unguarded here for a fine-grained token.

AN APP INSTALLATION TOKEN LISTS ITS OWN WAY (si#1026). A `token: app` leaf that binds `owner` is handed an
installation token in `GH_APP_TOKEN`, which is read before `GITHUB_TOKEN`; which ROUTE lists the population is
decided by what the token answers, never by which variable held it. `GET /user` answering 200 is a user's token
and takes the route above unchanged. Anything else is asked `GET /installation/repositories`, which answers 200
to an installation token alone (a user's token gets 403, "You must authenticate with an installation access
token", measured 2026-12-11); a token both refuse is red with both answers. The installation's list is the
population only when its `repository_selection` is `all`: then every repository of the owner is on it, the
private ones included. `selected` is red, because a private repository outside the selection is invisible to
the token and the population would be short by it without a word; the public repositories of the owner the
App is not installed on are named, which is as far as the token can see. An answer without the field is red
too: an unknown selection is not `all`.
"""
from __future__ import annotations

import base64
import datetime
import json
import re
import tempfile
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path
from typing import Any, Literal

import requests
import yaml

from simplon.adapters import github, githubpackages, modelstart
from simplon.kernel import log, secrets
from simplon.manifest import artifactsection, context, modelfiles
from simplon.manifest.context import TaskRefused
from simplon.manifest.layout import validate_relative_dir
from simplon.model import artifactschema
from simplon.tasks import gitops, workflowgen

COORDINATE = "docs:workflows-census"
ARTIFACTS = "artifacts"

#: One GET of the API, `path` relative to its base (`/user/repos?page=2`), answering the decoded JSON or raising
#: `github.Unanswered`. The seam the tests stand in for.
Get = Callable[[str], object]

Class = Literal["derived", "declared", "exception", "foreign", "missing"]

#: The order the page and the counts list the classes in: what the kernel owns first, what it does not last.
CLASSES: tuple[Class, ...] = ("derived", "declared", "exception", "foreign", "missing")

#: The line both launchers' template carries, and an older one with `export` and quotes: a product's `<stem>.sh`.
_LAUNCHER = re.compile(r"""^(?:export )?LAUNCH_PRODUCT=["']?(?P<product>[\w-]+)["']?\s*$""", re.MULTILINE)

#: `si#864`, `#916`, `netctl#1280`: a ticket a reason names.
_TICKET = re.compile(r"(?<![\w#/.-])(?:[\w.-]+/)?(?:[\w.-]+)?#\d+\b")

#: How long one request may take; the calls are small, and a hung connection must not hold the run.
TIMEOUT_S = 30
PER_PAGE = 100


#: GitHub's message for the contents of a repository without a commit, read 2026-12-24; a missing path or repository
#: says "Not Found".
_EMPTY = "This repository is empty."


class EmptyRepository(github.Unanswered):
    """The repository has no commit, so it has no contents: an answer about it, not a failed read (si#1348)."""


@dataclass(frozen=True)
class Row:
    """One workflow of one product, classified."""
    path: str
    cls: Class
    key: str = ""
    reason: str = ""
    tickets: tuple[str, ...] = ()
    #: There is a reason, and it stays in the private repository it was written in.
    withheld: bool = False


@dataclass(frozen=True)
class Product:
    repository: str
    manifest: str
    rows: tuple[Row, ...] = field(default_factory=tuple)


@dataclass(frozen=True)
class Census:
    """What `measure` found: the products, and in words each half of one that is not in the table."""
    products: tuple[Product, ...]
    left_out: tuple[str, ...] = ()
    estates: int = 0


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


def published(row: Row, private: bool) -> Row:
    """The row as everybody may read it."""
    return replace(row, reason="", tickets=(), withheld=True) if private and row.reason else row


def is_estate(manifest: str) -> bool:
    """Whether a manifest `classify` took says where something runs and nothing of its own: environments or carriers, and no
    artifact built here, no suite, no task and no command under `ci:`."""
    data = yaml.safe_load(manifest)
    artifacts = data.get("artifacts") or {}
    built = [one for one in artifacts.values()
             if not (isinstance(one, Mapping) and one.get("kind") == "image" and "dockerfile" not in one)]
    commands = [phase for phase in (data.get("ci") or {}).values() if isinstance(phase, Mapping) and phase.get("commands")]
    return bool(data.get("cd") or data.get("carriers")) and not (built or commands or data.get("suites") or data.get("tasks"))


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


def repositories(get: Get, owner: str) -> dict[str, bool]:
    """Every repository `owner` owns, as `owner/name`, sorted, with whether it is private. An answer that does not say so
    counts as private.

    The token's kind decides the route, probed and never guessed: `GET /user` answers a user's token, and an App
    installation's goes to `installed`. With a user's token the list is read through `/user/repos`, which lists
    the token holder's own repositories, so the token must be the owner's: `/users/<owner>/repos` answers another
    user's public repositories only, and a population read through it would lose every private product without a
    word."""
    try:
        login = get("/user")
    except github.Unanswered as as_user:
        return installed(get, owner, as_user)
    holder = str(login.get("login", "")) if isinstance(login, Mapping) else ""
    if holder.lower() != owner.lower():
        raise github.Unanswered(
            f"the token answers as '{holder or '?'}', not as '{owner}', the owner of this repository: GitHub lists "
            f"a user's private repositories to that user alone, so the population would be short by every private "
            f"product. Run it with {owner}'s own token")
    names: dict[str, bool] = {}
    page = 1
    while True:
        answer = get(f"/user/repos?affiliation=owner&per_page={PER_PAGE}&page={page}")
        if not isinstance(answer, list):
            raise github.Unanswered(f"/user/repos page {page} did not answer a list")
        names |= _visibility(answer)
        if len(answer) < PER_PAGE:
            return dict(sorted(names.items()))
        page += 1


def _visibility(listed: Sequence[object]) -> dict[str, bool]:
    return {str(repo["full_name"]): repo.get("private") is not False
            for repo in listed if isinstance(repo, Mapping) and "full_name" in repo}


def installed(get: Get, owner: str, as_user: github.Unanswered) -> dict[str, bool]:
    """si#1026: every repository `owner` owns, through an App installation token, as `repositories` answers.

    `as_user` is what `GET /user` answered; it is said with the installation's own answer when this token is not
    an installation's either. Red, never short: a selection other than `all`, a page that ends before
    `total_count` is reached, and a repository of another owner each raise with the reason."""
    names: dict[str, bool] = {}
    selections: set[str] = set()
    page = 1
    while True:
        path = f"/installation/repositories?per_page={PER_PAGE}&page={page}"
        try:
            answer = get(path)
        except github.Unanswered as as_app:
            if page > 1:
                raise
            raise github.Unanswered(
                f"no route lists {owner}'s repositories with this token: as a user's token, {as_user}; as an App "
                f"installation's, {as_app}") from None
        if not isinstance(answer, Mapping):
            raise github.Unanswered(f"{path} did not answer `total_count` and a `repositories` list")
        listed, total = answer.get("repositories"), answer.get("total_count")
        if not isinstance(listed, list) or not isinstance(total, int):
            raise github.Unanswered(f"{path} did not answer `total_count` and a `repositories` list")
        selections.add(str(answer.get("repository_selection") or "(absent)"))
        names |= _visibility(listed)
        if len(names) >= total:
            break
        if not listed:
            raise github.Unanswered(f"{path} ended the list at {len(names)} of the {total} repositories it counts")
        page += 1
    others = sorted(name for name in names if name.split("/", 1)[0].lower() != owner.lower())
    if others:
        raise github.Unanswered(
            f"the App installation's token reaches {', '.join(others)}, which {owner} does not own: it was minted "
            f"for another account's installation, so it cannot list {owner}'s repositories. Mint it with "
            f"`owner: {owner}`")
    if selections != {"all"}:
        said = ", ".join(sorted(selections))
        try:
            missing = sorted(set(_public(get, owner)) - set(names))
            seen = (f"the public repositories it is not installed on are {', '.join(missing)}" if missing else
                    "it is installed on every public one")
        except github.Unanswered as public_said:
            # The selection is the verdict; the list that would name what it lacks failing must not drop it.
            seen = f"which public ones it lacks could not be asked either ({public_said})"
        raise github.Unanswered(
            f"the App installation answers `repository_selection: {said}`, not `all`, so a private repository of "
            f"{owner} outside it is invisible to its token and the population would be short by it without a word; "
            f"{seen}, and which private ones it lacks this token cannot see. Install the App on all of {owner}'s "
            f"repositories")
    return dict(sorted(names.items()))


def _public(get: Get, owner: str) -> list[str]:
    """The public repositories `owner` owns, which any token may list."""
    names: list[str] = []
    page = 1
    while True:
        answer = get(f"/users/{owner}/repos?type=owner&per_page={PER_PAGE}&page={page}")
        if not isinstance(answer, list):
            raise github.Unanswered(f"/users/{owner}/repos page {page} did not answer a list")
        names += [str(repo["full_name"]) for repo in answer if isinstance(repo, Mapping) and "full_name" in repo]
        if len(answer) < PER_PAGE:
            return names
        page += 1


def _below(get: Get, repository: str, path: str) -> dict[str, str]:
    """Every `.firn` file below the directory `path`, by its path in the repository."""
    entries = _listing(get, repository, path)
    found = {f"{path}/{name}": _text(get, repository, f"{path}/{name}") for name in _names(entries, "file")
             if name.endswith(".firn")}
    for name in _names(entries, "dir"):
        found |= _below(get, repository, f"{path}/{name}")
    return found


def _model(get: Get, repository: str, root: Sequence[Mapping[str, object]]) -> dict[str, str]:
    """The firn model of `repository`, {} when it has none. A directory is followed only where its parent listed it."""
    above = ""
    for name in modelfiles.PROJECT_DIR.split("/"):
        if name not in _names(_listing(get, repository, above) if above else root, "dir"):
            return {}
        above = f"{above}/{name}".lstrip("/")
    return _below(get, repository, above)


def _from_model(repository: str, stem: str, model: Mapping[str, str]) -> tuple[str, str]:
    """The model file that stands for the manifest of `stem`, and the manifest firn makes of the model."""
    with tempfile.TemporaryDirectory(prefix="simplon-census-") as folder:
        root = Path(folder)
        for path, text in model.items():
            (root / path).parent.mkdir(parents=True, exist_ok=True)
            (root / path).write_text(text, encoding="utf-8")
        named = context.model_path(stem, root)
        assert named is not None      # `model` holds at least one file, or nobody asks
        try:
            return named.relative_to(root).as_posix(), modelstart.generated(stem, root)
        except context.ManifestUnreadable as refused:
            raise github.Unanswered(f"{repository}: its firn model gives no manifest, so its workflows cannot be "
                                    f"classified: {refused}") from None


def measure(get: Get, owner: str) -> Census:
    """The products of `owner` and each one's workflows, classified."""
    products: list[Product] = []
    left_out: list[str] = []
    estates = 0
    for repository, private in repositories(get, owner).items():
        try:
            root = _listing(get, repository, "")
        except EmptyRepository:
            continue
        names = _names(root, "file")
        written = stems(names)
        launchers = [name[:-3] for name in sorted(names) if name.endswith(".sh") and name[:-3] not in written
                     and name[:-3] in _LAUNCHER.findall(_text(get, repository, name))]
        model = _model(get, repository, root)
        if model and written:
            raise github.Unanswered(f"{repository} carries {written[0]}.yaml and a firn model below "
                                    f"{modelfiles.PROJECT_DIR}/, and a product has one of the "
                                    f"two, so its workflows cannot be classified")
        found = [(f"{stem}.yaml", _text(get, repository, f"{stem}.yaml")) for stem in written]
        if model:
            found += [_from_model(repository, stem, model) for stem in launchers]
            if not launchers:
                left_out.append(f"{repository} has a firn model below {modelfiles.PROJECT_DIR}/ "
                                f"and no launcher")
        else:
            left_out += [f"{repository} has the launcher {stem}.sh and neither {stem}.yaml nor a firn model "
                         f"below {modelfiles.PROJECT_DIR}/"
                         for stem in launchers]
        for manifest, text in found:
            rows = classify(text, _workflow_files(get, repository, root), f"{repository}/{manifest}")
            if is_estate(text):
                estates += 1
                continue
            products.append(Product(repository=repository, manifest=manifest,
                                    rows=tuple(published(row, private) for row in rows)))
    return Census(tuple(products), tuple(left_out), estates)


def document(found: Census, owner: str, measured: datetime.date) -> dict[str, object]:
    """The data file's content. The counts are computed here, so the page types none."""
    def counts(rows: Sequence[Row]) -> dict[str, int]:
        return {cls: sum(1 for row in rows if row.cls == cls) for cls in CLASSES}
    every = [row for product in found.products for row in product.rows]
    return {
        "measured": measured.isoformat(),
        "owner": owner,
        "population": (f"every repository {owner} owns with a root `<stem>.sh` beside a root `<stem>.yaml` or a "
                       f"firn model below `src/firn/delivery/`"),
        "classes": list(CLASSES),
        "counts": counts(every),
        "products": [{"repository": product.repository, "manifest": product.manifest,
                      "counts": counts(product.rows),
                      "workflows": [{**asdict(row), "tickets": list(row.tickets)} for row in product.rows]}
                     for product in found.products],
        "left_out": list(found.left_out),
        "estates": found.estates,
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
            refused = EmptyRepository if (response.status_code, said) == (404, _EMPTY) else github.Unanswered
            raise refused(f"GET {path} answered {response.status_code}: {said}")
        scopes = response.headers.get("X-OAuth-Scopes")
        if scopes is not None and "repo" not in {scope.strip() for scope in scopes.split(",")}:
            raise github.Unanswered(
                f"the token's scopes are '{scopes}', without the `repo` scope: GitHub lists such a token only the "
                f"public repositories, so the population would be short by every private product. Run it with a "
                f"token that carries `repo`")
        return response.json()
    return get


def _token() -> str:
    """`GH_APP_TOKEN`, the token a `token: app` step hands its leaf (si#1026), else `githubpackages.token()`."""
    minted = secrets.read(workflowgen.APP_TOKEN_ENV).strip()
    if minted:
        log.info(f"using the token in {workflowgen.APP_TOKEN_ENV}; what it answers decides how it lists")
        return minted
    return githubpackages.token()


def _same(path: Path, data: Mapping[str, object]) -> str:
    """The day the table at `path` was measured when it holds all of `data` but the day, else ""."""
    try:
        held = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    return str(held.get("measured")) if isinstance(held, dict) and {**held, "measured": data["measured"]} == data else ""


def _entry(document: Mapping[str, Any], name: str) -> artifactschema.FileEntry:
    """The `artifacts:` entry the port binds, validated as a file. Handed the DOCUMENT, so the refusal census walks it
    (si#928)."""
    if not name:
        raise TaskRefused(f"which file? bind `file` with `produces:` from the `{ARTIFACTS}:` section, or pass --file")
    ctx = context.current()
    section = document.get(ARTIFACTS) or {}
    if name not in section:
        raise TaskRefused(f"no artifact '{name}' in {ctx.manifest_path.name}'s `{ARTIFACTS}:` section; "
                          f"declared are: {', '.join(sorted(section)) or '(none)'}")
    return artifactsection.entry(section, name, artifactschema.FileEntry, ctx.manifest_path.name, COORDINATE, param="file")


def census(file: str, owner: str = "") -> int:
    """Measure every reachable product's workflows and write the dated data file to the artifact `file`.

    A table that says what the last one said stays as it is, with its day: a nightly that writes a new day every night
    would open a pull request every night (si#1022).

    `owner` is whose repositories the population is, the owner of this product's origin when unbound. A
    `token: app` leaf binds it so its token is minted owner-wide (si#1026)."""
    ctx = context.current()
    relative = validate_relative_dir(
        str(_entry(ctx.manifest_data(), file).path), "the census output path",
        "give a plain relative path under the product root, e.g. 'site/data/workflow-census.json'",
        inside="the product root")
    try:
        name, api = github.where(gitops.origin_url())
        token = _token()
        owner = owner or name.split("/", 1)[0]
        found = measure(_http(api, token), owner)
    except (github.Unanswered, githubpackages.PackageError) as failed:
        log.error(f"workflow census: {failed} - nothing written, {relative} keeps its last measurement")
        return 1
    for half in found.left_out:
        log.warn(f"workflow census: {half}, so it is not in the table")
    if found.estates:
        log.info(f"workflow census: {found.estates} repository(ies) hold an estate and build nothing, so they are not in the table")
    if not found.products:
        log.error(f"workflow census: no repository of {owner} carries a root `<stem>.sh` beside its manifest, "
                  f"not even this one - nothing written, {relative} keeps its last measurement")
        return 1
    data = document(found, owner, datetime.datetime.now(datetime.timezone.utc).date())
    path = ctx.root / relative
    since = _same(path, data)
    if since:
        log.ok(f"workflow census: {len(found.products)} product(s), and nothing changed since {since}: {relative} stays")
        return 0
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    every = [row for product in found.products for row in product.rows]
    said = ", ".join(f"{sum(1 for row in every if row.cls == cls)} {cls}" for cls in CLASSES)
    log.ok(f"workflow census: {len(found.products)} product(s), {said} -> {relative}")
    return 0
