"""The `artifacts:` section, one reading for every reader (si#344 B2, spec B.1-B.3).

Every entry names its `kind:`, one of the catalogue's kinds, carries only that kind's keys, each in the shape
`simplon.model.artifactschema` - GENERATED from simplon's firn model - checks, and a reader finds there the keys
its coordinate NEEDS. Two functions, for the two moments the section is read:

  - `check(document, kinds, source)` at LOAD, from `orchestrator.manifest.load`: every entry is a mapping,
    names a kind the catalogue declares, and declares only its kind's keys, in their shapes;
  - `entry(section, name, wanted, source, coordinate)` at USE, from a command that reads one entry by name: the
    entry is of the kind the command reads or of one that refines it ("a port accepts a kind and every kind that
    refines it"), validated into its generated model, with every key `coordinate` needs.

A PRODUCT asks one question of it: `is_a(kind, wanted)` - "is this entry an image?" - so that its own code
never restates which kinds refine which (`kind == "image"` would miss every kind that refines `image`).

THE ONE IMPORTER OF THE GENERATED MODULE on the loader's path, and that is a guard, not a style. firn
deletes `artifactschema.py` or leaves only its id line with rc 0 (firn#966). The loader imports this module,
so a broken schema would otherwise stop every `./simplon.sh` command - `build model`, which would regenerate
it, included - with a traceback. Here it stops them with the way out.

THE CENSUS SEES ALL OF IT. Each refusal here is a `raise ValueError` the refusal census reaches from the
loader (`check`) and from `tasks.image.declared` (`entry`); a shape or unknown-key refusal is raised in the
generated root's validators, which the walk reaches through the model classes. `_validated` re-raises what a
model raised and carries `_validation_message`, the census's funnel: it refuses nothing of its own. The command
readers (`tasks.artifact`, `.conan`, `.nuget`, `.maven` and the rest) take the section out of a document they
are HANDED and give `entry` the SECTION; the census walks them from that hand-off (si#928), and the hole
`tasks/maven.py`'s `_declared` describes stays closed.
"""
from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import NamedTuple, TypeVar
from urllib.parse import unquote

from pydantic import ValidationError

from simplon.manifest.layout import validate_relative_dir

try:
    from simplon.model import artifactschema
    REFINES = artifactschema.REFINES
    READERS = artifactschema.READERS
    NEEDS = artifactschema.NEEDS
    _ROOT = artifactschema.ArtifactEntry
except Exception as exc:  # ImportError, SyntaxError, AttributeError: each is what firn#966 can leave behind
    raise ImportError(
        "simplon.model.artifactschema is missing, empty or broken - firn deletes or half-writes it with rc 0 "
        "(firn#966), and nothing that loads a manifest runs without it. In simplon's checkout: "
        "`git checkout -- src/python/simplon/model/artifactschema.py`, then `./simplon.sh build model` and read firn's "
        "own error; in an installed kernel, reinstall it") from exc

SECTION = "artifacts"

Entry = TypeVar("Entry", bound="artifactschema.ArtifactEntry")


def accepts(parents: Mapping[str, str], wanted: str, kind: str) -> bool:
    """Whether a reader of `wanted` accepts an entry of `kind`: `kind` IS `wanted`, or refines it at any
    distance. `parents` maps each kind to the one it refines, "" for the root (`Catalogue.kinds`, `REFINES`).
    A kind `parents` does not declare is accepted by nothing, and a circle - which `catalogue.loads` refuses -
    ends the walk rather than looping."""
    seen: set[str] = set()
    at = kind
    while at in parents and at not in seen:
        if at == wanted:
            return True
        seen.add(at)
        at = parents[at]
    return False


def is_a(kind: str, wanted: str) -> bool:
    """Whether an entry of `kind` is a `wanted` - the kind itself or one that refines it. The question a
    product's own code asks (`is_a(body["kind"], "image")`), answered from the kernel's vocabulary."""
    return accepts(REFINES, wanted, kind)


def _validation_message(error: ValidationError) -> str:
    """The first refusal's own sentence - the generated validators', verbatim - or `'<key>': <pydantic's
    message>` for a case they did not rule on (none is left, which `test_generated_schema.py` holds)."""
    details = error.errors(include_url=False)
    for detail in details:
        original = (detail.get("ctx") or {}).get("error")
        if isinstance(original, Exception):
            return str(original)
    detail = details[0]
    location = ".".join(str(part) for part in detail.get("loc", ()))
    return f"'{location}': {detail.get('msg', 'invalid')}"


def _validated(kind: str, body: Mapping[str, object], where: str) -> artifactschema.ArtifactEntry:
    try:
        return artifactschema.validate(kind, body)
    except ValidationError as error:
        raise ValueError(f"{where}: {_validation_message(error)}") from None


def check(document: Mapping[str, object], kinds: Mapping[str, str], source: str) -> None:
    """Every entry of `document`'s `artifacts:` is a mapping, names one of `kinds`, and declares only its
    kind's keys, in their shapes - or a ValueError naming the entry. `kinds` is the catalogue's, the authority
    at load; a load without a catalogue passes `REFINES`, the same model's output, so no load skips the
    check. What a READER needs is not asked here: an entry no placed command reads needs nothing."""
    raw = document.get(SECTION)
    if raw is None:
        return
    if not isinstance(raw, Mapping):
        raise ValueError(f"{source}: `{SECTION}:` must be a mapping of artifact name to its entry, "
                         f"found {type(raw).__name__}")
    for name, body in raw.items():
        where = f"{source}: '{SECTION}.{name}'"
        if not isinstance(body, Mapping):
            raise ValueError(f"{where} is not a mapping - an artifact declares its `kind:` and its keys")
        kind = body.get("kind")
        if kind is None:
            raise ValueError(f"{where} declares no `kind:`; every entry names one of the catalogue's kinds: "
                             f"{', '.join(kinds)}")
        if not isinstance(kind, str) or kind not in kinds:
            raise ValueError(f"{where} declares `kind: {kind}`, which the catalogue does not declare; the "
                             f"kinds are: {', '.join(kinds)}")
        entry_of = _validated(kind, body, where)
        tag_from(getattr(entry_of, "tag", None), getattr(entry_of, "tag_from", None), where)
        token_from(getattr(entry_of, "token_from", None), getattr(entry_of, "url", None), where)
        build_secret_names(getattr(entry_of, "secrets", None), where)
        if getattr(entry_of, "executable", None) is not None and not getattr(entry_of, "url", None):
            raise ValueError(f"{where}: `executable:` is read by `build:fetch`, which fetches `url:`, and the entry writes "
                             f"none, so the key does nothing - delete it")


def check_assets_tag_from(document: Mapping[str, object], source: str) -> None:
    """si#1286: every `assets:` entry's `tag_from:` as `check` holds an artifact's, at load. Nothing else of the section
    is asked here: its reader is `release:asset`."""
    section = document.get("assets")
    for name, body in (section.items() if isinstance(section, Mapping) else ()):
        if isinstance(body, Mapping):
            tag_from(body.get("tag"), body.get("tag_from"), f"{source}: 'assets.{name}'")


class Declared(NamedTuple):
    """What the port rules read of one `artifacts:` entry (si#344 C.2, C.3)."""

    kind: str
    registry: bool
    path: str
    #: si#1016: the `platforms:` the entry declares, () for none - an image without them has no index to archive.
    #: si#1094: the list itself, so a build pinned to one platform can be told from one that covers them all.
    platforms: tuple[str, ...] = ()
    #: si#1265: a `kind: file` entry's pinned `sha256:`, stripped and lower case, "" for none - the key a derived
    #: host job caches the download under (`workflowgen.dist_cache_steps`), the one statement about the bytes.
    sha256: str = ""
    #: si#1265: a `kind: file` entry's `url:` as written (a `{version}` left in), "" for none - with the file name, the
    #: rest of what a download cache entry must match (`fetchfile._restore`), so it is part of the cache key too.
    url: str = ""
    #: si#1299: a `kind: file` entry's `mirrors:` as written, () for none: a cache entry one of them delivered is
    #: recorded for it, so they are part of the cache key as the url is.
    mirrors: tuple[str, ...] = ()
    #: si#1321: the `platform:` a file entry says its bytes are for, "" for none.
    platform: str = ""
    #: si#1056: whether an image entry names a `local:` tag, which only the daemon that built it knows.
    local: bool = False


def _texts(kind: str, body: Mapping[str, object], key: str) -> tuple[str, ...]:
    """`key` (`platforms:`, `mirrors:`) as the kind's model reads it - stripped and deduplicated by the schema
    (`artifactschema`'s `texts` shape), the one rule `image.Image` reads too - () for none. si#1094: a raw list
    would tell `[linux/amd64, linux/amd64]` from the one platform it is. `check` validated the entry before this is
    asked."""
    if key not in body:
        return ()
    return tuple(getattr(artifactschema.validate(kind, body), key, None) or ())


def declared(document: Mapping[str, object]) -> dict[str, Declared]:
    """Each `artifacts:` entry -> its kind, whether it names a `registry:`, its `path:` ("" for none) and whether
    the `platforms:` it declares. `check` has refused an entry without a kind before this is asked."""
    section = document.get(SECTION)
    if not isinstance(section, Mapping):
        return {}
    return {str(name): Declared(str(body["kind"]), bool(body.get("registry")), str(body.get("path") or ""),
                                _texts(str(body["kind"]), body, "platforms"),
                                str(body.get("sha256") or "").strip().lower(),
                                str(body.get("url") or "").strip(), _texts(str(body["kind"]), body, "mirrors"),
                                str(body.get("platform") or "").strip(), bool(body.get("local")))
            for name, body in section.items() if isinstance(body, Mapping) and "kind" in body}


class ReleaseAsset(NamedTuple):
    """The release asset a browser url names (si#1299)."""

    repository: str
    tag: str
    name: str


#: The one form, as a person writes it.
RELEASE_ASSET_FORM = "https://github.com/<owner>/<repo>/releases/download/<tag>/<name>"

#: Nothing else as the host, no query; the case of scheme and host says nothing. `releases/latest/download/` is not it.
_RELEASE_ASSET = re.compile(r"(?i:https://github\.com)/(?P<repository>[A-Za-z0-9-]+/[A-Za-z0-9._-]+)/releases/download/"
                            r"(?P<tag>[^?#]+)/(?P<name>[^/?#]+)")


def release_asset(url: str) -> ReleaseAsset | None:
    """The GitHub release asset `url` names, or None for any other url. The parts become the path of a request that
    carries a token, so one that could climb out of the repository's own path (`..`) names no asset."""
    found = _RELEASE_ASSET.fullmatch(url)
    if found is None:
        return None
    asset = ReleaseAsset(found["repository"], unquote(found["tag"]), unquote(found["name"]))
    parts = (*asset.repository.split("/"), *asset.tag.split("/"), asset.name)
    return None if "/" in asset.name or any(part in ("", ".", "..") for part in parts) else asset


def mirrored_on_github(document: Mapping[str, object]) -> frozenset[str]:
    """si#1299: the entries with a mirror that is a GitHub release asset. A `build:fetch` of one is the only one whose
    step gets the run's token. WHOSE repository it is is not asked: a workflow rendered from the manifest may not differ
    by the checkout that renders it. The body asks (`fetchfile._not_ours`), before it reads the token."""
    return frozenset(name for name, entry in declared(document).items()
                     if any(release_asset(mirror) for mirror in entry.mirrors))


#: A secret's name, as GitHub and a POSIX shell both take one - and no token of GitHub's own, which is spelled like one.
_SECRET_NAME = re.compile(r"(?!gh[pousr]_|github_pat_)[A-Za-z_][A-Za-z0-9_]*")


def token_from(name: str | None, url: str | None, where: str) -> str:
    """The name of the secret a `kind: file` entry's `url:` is read with (si#1057), "" for none. Each refusal is a
    DIAGNOSIS: a token written in the name's place, which is not repeated here, and a url no token is ever sent to,
    where the key would do nothing. A GITHUB_* name works by hand and is refused where a workflow would have to fill it
    (`cipipeline.passed_secrets`)."""
    if name is None:
        return ""
    said = name.strip()
    if not _SECRET_NAME.fullmatch(said):
        raise ValueError(f"{where}: what `token_from:` holds is not the name of a variable (letters, digits and `_`, not "
                         f"starting with a digit). It names the secret, never the token itself: a token written into "
                         f"this file has to be revoked")
    if release_asset(url or "") is None:
        raise ValueError(f"{where}: `token_from:` is for a release asset on github.com, and `url:` is "
                         f"{url or 'not written'} - write it as {RELEASE_ASSET_FORM}, or delete `token_from:`")
    return said


def fetch_secrets(document: Mapping[str, object]) -> dict[str, str]:
    """si#1057: each entry with a `token_from:` -> the secret it names. `check` has ruled on each before this is asked."""
    section = document.get(SECTION)
    return {str(name): str(body["token_from"]).strip()
            for name, body in (section.items() if isinstance(section, Mapping) else ())
            if isinstance(body, Mapping) and body.get("token_from")}


def build_secret_names(names: Sequence[str] | None, where: str) -> tuple[str, ...]:
    """An image's `secrets:` (si#1360), () for none. A DIAGNOSIS, `token_from`'s: a token written in the name's place,
    which is not repeated here."""
    for name in names or ():
        if not _SECRET_NAME.fullmatch(name):
            raise ValueError(f"{where}: an entry of `secrets:` is not the name of a variable (letters, digits and `_`, "
                             f"not starting with a digit). It names the secret, never the token itself: a token "
                             f"written into this file has to be revoked")
    return tuple(names or ())


def baked_images(document: Mapping[str, object]) -> frozenset[str]:
    """The images with `platforms:`, whose push out of the builder runs their build again (si#1360)."""
    section = document.get(SECTION)
    return frozenset(str(name) for name, body in (section.items() if isinstance(section, Mapping) else ())
                     if isinstance(body, Mapping) and body.get("platforms"))


def build_secrets(document: Mapping[str, object]) -> dict[str, tuple[str, ...]]:
    """si#1360: each image whose build is handed secrets -> their names, its own first, then those of the images its
    `contexts:` name, which a build of several platforms bakes alongside. `check` has ruled on each name; a cycle or
    a context that is no image is the build's to refuse."""
    raw = document.get(SECTION)
    section = raw if isinstance(raw, Mapping) else {}

    def of(name: str, seen: tuple[str, ...]) -> tuple[str, ...]:
        body = section.get(name)
        if name in seen or not isinstance(body, Mapping):
            return ()
        beside = body.get("contexts") if body.get("platforms") or seen else ()
        own = tuple(str(each).strip() for each in body.get("secrets") or ())
        return own + tuple(each for dep in beside or () for each in of(str(dep), (*seen, name)))

    found = {str(name): tuple(dict.fromkeys(of(str(name), ()))) for name in section}
    return {name: names for name, names in found.items() if names}


# The hosts that ARE GitHub Packages, and therefore the only ones GitHub's credential may be sent
# to. A set rather than one string since si#127, because GitHub does not serve every package kind from
# one name: OCI artifacts and container images live on ghcr.io, NuGet packages on nuget.pkg.github.com.
# One credential reaches both, so the check WIDENS by a row rather than a caller opting out of it - and
# an opt-out is exactly the second token story `adapters.githubpackages` exists to prevent.
GITHUB_PACKAGE_HOSTS: frozenset = frozenset({"ghcr.io", "nuget.pkg.github.com",
                                             "maven.pkg.github.com"})


def registry_host(registry: str) -> str:
    """The host to log in to: `ghcr.io` out of `ghcr.io/owner`. Pure."""
    return registry.split("/")[0]


def is_github_packages(registry: str) -> bool:
    """Whether `registry` is GitHub's own, and therefore the only kind of host GitHub's credential
    may be sent to. Pure.

    Asked because `registry:` is a MANIFEST KEY. Without this, a product writing
    `registry: registry.example.com/team` would have a GitHub PAT minted and handed to a third party, and
    the resulting 401 answered with `gh auth refresh` - advice that means nothing there. `adapters.githubpackages`'
    own head records a token that leaked into a repository's history; posting one to whatever host a YAML
    file happens to name is the same mistake by a longer route.

    Membership, never a prefix or a suffix: `ghcr.io.evil.example` and `nuget.pkg.github.com.evil.example`
    are hosts somebody else owns, and either test would hand them the token.
    """
    return registry_host(registry).lower() in GITHUB_PACKAGE_HOSTS


def website_includes(document: Mapping[str, object]) -> tuple[str, ...]:
    """The `artifacts:` entries `website: include:` names, in the order written; () for none. The names only, for a
    question asked before the site is built: what an include must be is refused by its reader, `site.includes`."""
    website = document.get("website")
    include = website.get("include") if isinstance(website, Mapping) else None
    return tuple(name for name in include.values() if isinstance(name, str)) if isinstance(include, Mapping) else ()


def included_from_github(document: Mapping[str, object]) -> bool:
    """si#1298: whether the site declares an include that GitHub Packages serves. Only then does the step that builds
    the site read a package, and only then is it handed the run's token and `packages: read`."""
    return any(is_github_packages(image_coordinates(document, name)[0]) for name in website_includes(document))


def image_coordinates(document: Mapping[str, object], name: str) -> tuple[str, str, str]:
    """The `registry:`, `repository:` and `tag:` the `artifacts:` entry `name` writes, each "" where it writes
    none or no such entry is there (si#1153). The reader only; the joining is `githubpackages.reference`'s."""
    section = document.get(SECTION)
    body = section.get(name) if isinstance(section, Mapping) else None
    if not isinstance(body, Mapping):
        return "", "", ""
    registry, repository, tag = (body.get(key) for key in ("registry", "repository", "tag"))
    return (registry if isinstance(registry, str) else "", repository if isinstance(repository, str) else "",
            tag if isinstance(tag, str) else "")


class TagFrom(NamedTuple):
    """Where a build writes the tag it computed (si#1286): `tag_from: { file:, key: }`, the file under the product root
    and the name of one of its `KEY=value` lines. `where` names the entry, for the message."""

    file: str
    key: str
    where: str


def tag_from(tag: object, declared: object, where: str) -> TagFrom | None:
    """The `tag_from:` an `artifacts:` or `assets:` entry declares beside its `tag:`, None for none (si#1286, Marco,
    2026-12-23). Both refusals are DIAGNOSES: of a `tag:` and a `tag_from:` one would be ignored, and a value that is
    not exactly a file and a key names nothing to read."""
    if declared is None:
        return None
    if tag:
        raise ValueError(f"{where} declares `tag:` and `tag_from:`, and an entry has one tag: keep `tag:` for a constant "
                         f"one, or `tag_from:` for one a build writes")
    said = declared if isinstance(declared, Mapping) else {}
    if set(said) != {"file", "key"} or not all(isinstance(value, str) and value.strip() for value in said.values()):
        raise ValueError(f"{where}: `tag_from:` is exactly {{ file: <a file of KEY=value lines>, key: <KEY> }}, got "
                         f"{declared!r}")
    file = validate_relative_dir(said["file"], f"{where}: 'tag_from.file'",
                                 "give the file's path under the product root", inside="the product root")
    return TagFrom(file, said["key"].strip(), where)


def read_tag(spec: TagFrom, root: Path) -> str:
    """The tag `spec` names, read off the product tree when a command needs it: the value of the file's one `KEY=value` line.
    A file that is not there, one without the key, one that writes it twice, an empty value and one no tag can be are
    answers of their own, each red with the file and the key: none of them is "no tag declared", which would fall back
    to another one. `releasepipeline.TAG_FROM_SCRIPT` asks the same on a release's dry run, before the step that reads it,
    so both read bytes: a line ends at a newline, only blanks and tabs around the value are cut off, and a tag is
    printable ASCII with no quote. What else the file holds is not judged.
    One difference stays: a NUL byte in the value is red here, and the shell drops it."""
    asks = f"{spec.where}: `tag_from:` reads {spec.key} from {spec.file}, and"
    try:
        lines = (root / spec.file).read_bytes().decode("utf-8", "surrogateescape").split("\n")
    except (FileNotFoundError, IsADirectoryError, NotADirectoryError):
        raise ValueError(f"{asks} there is no such file: the build that writes it has not run here") from None
    except OSError as unread:
        raise ValueError(f"{asks} it could not be read: {unread}") from None
    values = [value.strip(" \t") for name, given, value in (line.removesuffix("\r").partition("=") for line in lines)
              if given and name.strip(" \t") == spec.key]
    if not values:
        raise ValueError(f"{asks} no line of it is `{spec.key}=<value>`")
    if len(values) > 1:
        raise ValueError(f"{asks} it writes {spec.key} {len(values)} times, so which one is the tag is not said")
    if not values[0]:
        raise ValueError(f"{asks} its value there is empty")
    if re.search(r"[^!-~]|[\"']", values[0]):
        raise ValueError(f"{asks} its value there is {values[0]!r}: a tag is printable ASCII, and a line is taken as "
                         f"written, so quotes and a comment behind the value would be part of the tag - write `{spec.key}=<value>` and nothing else")
    return values[0]


def entry(section: Mapping[str, object], name: str, wanted: type[Entry], source: str, coordinate: str,
          *, param: str = "name", port: str = "", spared: Sequence[str] = ()) -> Entry:
    """The entry `name`, validated as the generated model of its kind - `wanted`'s kind or one that refines
    it - and holding every key `coordinate` needs (`NEEDS`, in the model). A ValueError says which kind it is
    and which the command reads, or which key is missing and every key the coordinate reads.

    `param` is the body parameter the port binds. `READERS` and `NEEDS` hold only the ports that bind `name`;
    a coordinate with two artifact ports (`build:homebrew-formula`'s `wheel` and `formula`) names its port
    by its parameter, and that port's kind and needs are read off `PORTS` (si#536). `port` names the port
    instead, for a port whose parameter is "" (`release:github-attach`'s `files`): the first port with that
    parameter would be the right one only by declaration order (si#553). `spared` are the needs this one entry has no
    use for: the registry keys of an image that has only a `local:` name (si#1056)."""
    if param == "name" and not port:
        reads, needs = READERS.get(coordinate), NEEDS.get(coordinate, ())
    else:
        found = next((p for p in artifactschema.PORTS.get(coordinate, ())
                      if (p.name == port if port else p.param == param)), None)
        reads, needs = (found.accepts, found.needs) if found is not None else (None, ())
    if reads != wanted.KIND:
        # Not a refusal of the manifest: a body named a coordinate the model does not route to its kind.
        raise KeyError(f"{coordinate} is not a reader of '{wanted.KIND}' through `{param}` in the model "
                       f"(READERS, PORTS)")
    body = section[name]
    where = f"{source}: '{SECTION}.{name}'"
    if not isinstance(body, Mapping):
        raise ValueError(f"{where} is not a mapping - an artifact declares its `kind:` and its keys")
    kind = body.get("kind")
    if kind is None:
        raise ValueError(f"{where} declares no `kind:`; the kinds are: {', '.join(REFINES)}")
    if not isinstance(kind, str) or kind not in REFINES:
        raise ValueError(f"{where} names no kind this kernel knows ({kind!r}); the kinds are: "
                         f"{', '.join(REFINES)}")
    if not accepts(REFINES, wanted.KIND, kind):
        raise ValueError(f"{where} is of kind '{kind}', and this command reads a '{wanted.KIND}' or a kind that "
                         f"refines it - name an entry of that kind, or change the entry's `kind:`")
    validated = _validated(kind, body, where)
    if not isinstance(validated, wanted):
        # Not a refusal either: the generated classes and REFINES disagree, which
        # test_a_kind_that_refines_another_is_its_subclass holds at zero.
        raise TypeError(f"artifactschema.{type(validated).__name__} does not subclass {wanted.__name__} although "
                        f"REFINES says '{kind}' refines '{wanted.KIND}' - run `./simplon.sh build model`")
    needs = tuple(key for key in needs if key not in spared)
    for key in needs:
        if getattr(validated, key) is None:
            raise ValueError(f"{where} declares no `{key}:`, which {coordinate} needs - it reads "
                             f"{', '.join(needs)}")
    return validated
