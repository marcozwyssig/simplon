"""`test:image-provenance` (si#675): was this image built from the commit that is checked out?

A verdict from an image is worth as much as the answer to that question: a stale image under a constant tag passes or
fails for code nobody is looking at. `build:image` hands every build `REVISION` (`git rev-parse HEAD`), the product's
Dockerfile writes it into a label, and this body compares that label with the checkout.

THE PRODUCT NAMES THE LABELS. The standard `org.opencontainers.image.revision` and `.source` are inherited: an image
whose own Dockerfile sets neither carries its base image's, which speak about the base. And THE KERNEL SETS NONE BY
ITSELF, because a label with the commit in it gives every image a new digest at every commit, for every product.

THREE ANSWERS, two of them red. The label names this commit: green. It names another: red, with both. No label, no
commit to compare with, or a tree with uncommitted changes, which no commit describes: "cannot tell", red in words of
its own, because the image may well be right and the way out is another one.
"""
from __future__ import annotations

import json
from pathlib import Path
from urllib.parse import urlsplit

from simplon.adapters import docker
from simplon.kernel import log
from simplon.kernel.run import run
from simplon.tasks import gitops, image

COORDINATE = "test:image-provenance"
#: The section and the kind `name` is read from, by `image`'s reader.
SECTION = image.SECTION
ENTRY = image.ENTRY


def repository(url: str) -> str:
    """`host/owner/name` out of a repository's address, "" when it is none: no scheme, no credentials, no port, no
    `.git`, lower case, so `git@host:o/r.git` and `https://token@host/o/r` are one repository. Pure."""
    text = url.strip()
    if "://" not in text and ":" in text:    # git's scp form, which urlsplit reads as a scheme
        host, _, path = text.partition(":")
        text = f"ssh://{host}/{path}"
    try:
        parts = urlsplit(text if "://" in text else f"//{text}")
        host = parts.hostname or ""
    except ValueError:
        return ""
    path = parts.path.strip("/").removesuffix(".git").strip("/")
    return f"{host}/{path}".lower() if host and path else ""


def _labels(ref: str) -> dict[str, str] | None:
    """The labels of `ref` in the daemon, {} for an image with none, None when docker gave no readable answer."""
    asked = run(["docker", "image", "inspect", "--format", "{{json .Config.Labels}}", ref])
    if not asked.ok:
        return None
    try:
        found = json.loads(asked.out)
    except ValueError:
        return None
    return {str(k): str(v) for k, v in found.items()} if isinstance(found, dict) else {} if found is None else None


def _expected(root: Path, revision: str, source: str) -> dict[str, str] | None:
    """Each named label -> what this checkout says it holds, or None after saying why nothing can be compared."""
    here = image.provenance(root)
    head = here.get(image.REVISION_ARG, "")
    if not head:
        log.error(f"cannot tell whether the image was built from here: {root} gave no commit to compare it with")
        return None
    if here.get(image.VERSION_ARG, "").endswith("-dirty"):
        log.error(f"cannot tell whether the image was built from here: {root} has uncommitted changes, so {head} does "
                  f"not describe what is checked out. Commit or stash them, build again, then ask again")
        return None
    wanted = {revision: head}
    if source:
        origin = gitops.git(root, "remote", "get-url", "origin")
        named = repository(origin.out) if origin.ok else ""
        if not named:
            log.error(f"cannot tell which repository the image was built from: {root} has no remote `origin` whose "
                      f"address could be compared with the label `{source}`")
            return None
        wanted[source] = named
    return wanted


def check(name: str = "", tag: str = "", platform: str = "", revision: str = "", source: str = "") -> int:
    """Compare the labels of the image `name` declares with this checkout: `revision` names the label that holds the
    commit, `source` the one that holds the repository. Every declared platform is asked, or the one `platform` names.
    Nothing is run, built or pulled."""
    cfg, root = image._declared_for(name, COORDINATE)
    if not revision:
        raise ValueError(f"{COORDINATE}: name the label the Dockerfile writes `REVISION` into with "
                         f"`with: {{ revision: <label> }}`")
    docker.ensure_docker()
    chosen = image._said_platform(cfg, name, platform)
    if chosen is None or not image._platform_declared(cfg, name, chosen):
        return 1
    wanted = _expected(root, revision, source)
    if wanted is None:
        return 1
    derived = image.build_arguments(cfg, root, tag).get(image.VERSION_ARG, "")
    ref = image.reference(cfg, image.resolve_tag(cfg, tag, derived))
    refs = ([image.platform_reference(ref, each) for each in ((chosen,) if chosen else cfg.platforms)]
            if cfg.platforms else [ref])
    red = False
    for each in refs:
        found = _labels(each)
        if found is None:
            log.error(f"the daemon does not hold {each}, so there is no label to read: {image.run_first(name, 'build:image')}")
            red = True
            continue
        for label, expected in wanted.items():
            said = found.get(label, "").strip()
            holds = repository(said) if label == source and said else said
            if not said:
                log.error(f"cannot tell where {each} was built from: it has no label `{label}`. Its Dockerfile writes "
                          f"one with `ARG {image.REVISION_ARG}` and `LABEL {label}=...`")
            elif holds != expected:
                log.error(f"{each} was not built from this checkout: its label `{label}` says {holds or 'no repository'}"
                          f", and this is {expected}. Build it again here before trusting what it says")
            else:
                log.ok(f"{each}: `{label}` is {expected}, as checked out")
                continue
            red = True
    return 1 if red else 0
