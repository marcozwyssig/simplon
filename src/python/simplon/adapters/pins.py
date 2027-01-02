"""Every GitHub action and every image the kernel names itself, at one place, and what is newer than each (si#1399).

A TAG CAN BE MOVED, A COMMIT AND A DIGEST CANNOT. So an action is named by its commit with the version beside it, and an image by
its digest with the tag beside it. `BY_TAG` names the images that are not, each with its reason.

NOTHING MOVES BY ITSELF, but `simplon`, the kernel's own image: the pull request after a release moves it with
`deploy/image/image.pin` (`src/shell/image/repin.sh`). The command `support:pins` (`tasks.pinreport`) says what is newer and changes nothing; a person writes the new
line here. What an action's commit leads to is that action's: `actions/upload-pages-artifact` v3 starts upload-artifact by
its tag v4, and `pypa/gh-action-pypi-publish` starts its image by a tag that is this commit.

WHAT A PRODUCT NAMES (`image:` of a toolchain, `site:`) is not here: those are its pins. The images
behind `toolchain: java` and its like are here (si#345): `tasks.profiles.SETTINGS` has the names.
"""
from __future__ import annotations

import json
import re
import urllib.error
import urllib.parse
import urllib.request
from typing import Iterable, Mapping, NamedTuple

from simplon.adapters import docker


class Action(NamedTuple):
    commit: str
    version: str


#: The actions of the generated workflows. Before moving one, read what the place that uses it says about its version.
ACTIONS: Mapping[str, Action] = {
    "actions/checkout": Action("11d5960a326750d5838078e36cf38b85af677262", "v4.4.0"),
    "actions/setup-python": Action("a26af69be951a213d495a4c3e4e4022e16d87065", "v5.6.0"),
    "actions/upload-artifact": Action("ea165f8d65b6e75b540449e92b4886f43607fa02", "v4.6.2"),
    "actions/download-artifact": Action("9000827ccba6bdab643e8b6fd33ac0654aef8333", "v8.0.2"),
    "actions/cache": Action("0057852bfaa89a56745cba8c7296529d2fc39830", "v4.3.0"),
    "actions/upload-pages-artifact": Action("56afc609e74202658d3ffba0e8f6dda462b719fa", "v3.0.1"),
    "actions/configure-pages": Action("983d7736d9b0ae728b81ab479565c72886d7745b", "v5.0.0"),
    "actions/deploy-pages": Action("d6db90164ac5ed86f2b6aed7e0febac5b3c0c03e", "v4.0.5"),
    "actions/create-github-app-token": Action("bcd2ba49218906704ab6c1aa796996da409d3eb1", "v3.2.0"),
    "docker/setup-qemu-action": Action("99012661954931238ded8c8b007157a8430204e1", "v4.4.0"),
    "pypa/gh-action-pypi-publish": Action("7245906fb61fa33a13554f9d5fb856fe61758086", "v1.14.3"),
}

#: The images. Each digest is the index's, so every platform resolves to its own manifest.
IMAGES: Mapping[str, str] = {
    "allure": "frankescobar/allure-docker-service:2.44.0"
              "@sha256:dc171ec796d58e133f0258d4934066747434c99bc2e35ff561269b81b27285b1",
    "ansible": "alpine/ansible:2.21.0@sha256:18113340aa1a97b0d45d711377ca59c2677e1ca966d9fc8b24ed8e8fcddec21b",
    "binfmt": "tonistiigi/binfmt:qemu-v10.2.3@sha256:400a4873b838d1b89194d982c45e5fb3cda4593fbfd7e08a02e76b03b21166f0",
    "brew": "ghcr.io/homebrew/brew:7.0.9@sha256:00b643d72ab0ee27c64e3e552d08c66e1bb5272bdf4ed28964e27aa5764f2503",
    "buildkit": "moby/buildkit:v0.33.1@sha256:cec9f139f45e93c5c69c60f8b07cfad9f43f4ef6b6a6cd917527fea5ff2e3dea",
    "busybox": "busybox:1.37.0-musl@sha256:5cec3fc171c87218698e85a52af7087de727372aae264a787b8112901a5b0092",
    "cpp": "silkeh/clang:21@sha256:b1c84a041b1816d344bf3b58624e2daffaf3594374c0de2e11ab2f64d1076191",
    "curl": "curlimages/curl:8.24.0@sha256:7e4453d5b75226300a567e6b7b865d8c0da503d1550bbf5cd57849d69c8d9d4c",
    "documents": "ghcr.io/marcozwyssig/simplon-documents:3.5.0-d2-0.12.2@sha256:60dc825e9713478dab8afc7e639e678c39e210956f8579aa495af777cef40a95",
    "dotnet": "mcr.microsoft.com/dotnet/sdk:10.0@sha256:20ea3ff66cb468380b277c332b64cf816a385e44179a11f43fbd9385de4b0f60",
    "fedora": "fedora:43@sha256:f01112b9a1f1d0504ad962d9adfa401425033f8ab067e0a821904ebdde5b8ca5",
    "firn": "ghcr.io/marcozwyssig/firn:v0.32.0",
    "java": "gradle:9.7.1-jdk25@sha256:e06837018d077ee7f1218e53499425ca7615702ad58856d980c154caa17eb093",
    "mermaid": "minlag/mermaid-cli:11.17.0@sha256:a6fb0574dded4086888b5e38476899c9aff8963196f689f11a0f8fceee588ce1",
    "nexus": "sonatype/nexus3:3.99.2@sha256:a42004464801b1d873efade58fc8b9a974bd2855362b0fd034eed9102a92c94b",
    "node": "node:26.13.0-alpine@sha256:8996bb5821d62a8fd9bb27c1cb07462f3fdce6e47d640c6a881ead0b064ce216",
    "portainer": "portainer/portainer-ce:2.45.0",
    "postgres": "postgres:18-alpine@sha256:8b91ad9fee480dd9c050dd82285299bd6922db2a7cf19afb00fdb936ec561ce5",
    "pulumi": "pulumi/pulumi-python:3.284.0@sha256:1f59439005161ae8db0872a199a21674566398d594fc2fe347da949f22df6994",
    "python": "ghcr.io/astral-sh/uv:0.14.0-python3.14-trixie-slim"
              "@sha256:e77ac878fd4efce2e1def4c187ce5c96b81ad57ef7a744adb29e668650479e02",
    "simplon": "ghcr.io/marcozwyssig/simplon:v0.104.0@sha256:e5be85a266e9770d0536b6627b17079d9d3d949cb7f7a5ae05d944adc5063ed3",
    "traefik": "traefik:v3.8.3@sha256:1b619d8d1a5b81c0669c88bb131d09e8fbf578f5105e6d4bc516121ef7db0a09",
}

#: The images named by their tag alone, and why.
BY_TAG: Mapping[str, str] = {
    "firn": "a product names the same image by its tag, in `firn.pin` and in the `image:` of its commands, and the kernel "
            "compares the two; its releases come from the maintainer of this kernel",
    "portainer": "Ansible's docker module compares it with the container that runs, and how it does that with a digest is not "
                 "measured; it starts on the carrier and in no job",
}


def action(name: str, part: str = "") -> str:
    """The `uses:` of an action: `name`, or a `part` of its repository, at its commit."""
    return f"{name}{f'/{part}' if part else ''}@{ACTIONS[name].commit}"


def version_of(uses: str) -> str:
    """The version to write beside a `uses:`, or "" for one that is not the kernel's."""
    name, _, commit = uses.partition("@")
    pin = ACTIONS.get("/".join(name.split("/")[:2]))
    return pin.version if pin is not None and pin.commit == commit else ""


def image(name: str) -> str:
    return docker.pinned_image(IMAGES[name], "simplon.adapters.pins")


# --- what is newer ------------------------------------------------------------------------------------------------

_TIMEOUT_S = 30.0
#: A registry that names a next page for ever is not followed for ever.
_PAGES = 100
_MANIFESTS = ", ".join(("application/vnd.oci.image.index.v1+json", "application/vnd.docker.distribution.manifest.list.v2+json",
                        "application/vnd.oci.image.manifest.v1+json", "application/vnd.docker.distribution.manifest.v2+json"))


class NotAsked(RuntimeError):
    """The other side gave no answer to go by, which is not "nothing newer"."""


def newer(tag: str, tags: Iterable[str]) -> "str | None":
    """The highest of `tags` above `tag` that is written as `tag` is, with other numbers; so no `-rc.1` and no other base."""
    form = re.compile(r"(\d+)".join(re.escape(text) for text in re.split(r"\d+", tag)))
    found = {tuple(map(int, match.groups())): one for one in tags if (match := form.fullmatch(one))}
    top = max(found, default=())
    return found[top] if top > tuple(map(int, re.findall(r"\d+", tag))) else None


def commits(listed: str) -> "dict[str, str]":
    """Every tag of a `git ls-remote --tags` with the commit behind it."""
    found: "dict[str, str]" = {}
    for line in listed.splitlines():
        commit, _, ref = line.partition("\t")
        found[ref.removeprefix("refs/tags/").removesuffix("^{}")] = commit  # the `^{}` line follows its tag
    return found


def parts(image: str) -> "tuple[str, str, str]":
    """(registry, repository, tag) of an image, as docker reads its name."""
    name, _, tag = image.partition("@")[0].rpartition(":")
    first, slash, rest = name.partition("/")
    if slash and ("." in first or ":" in first or first == "localhost"):
        return first, rest, tag
    return "registry-1.docker.io", name if slash else f"library/{name}", tag


#: The images whose registry wants a login: their versions are asked of the repository that releases them.
RELEASED_BY = {IMAGES["firn"]: "marcozwyssig/firn"}


def _registry(url: str, token: str = "", method: str = "GET") -> "tuple[bytes, Mapping[str, str], str]":
    """(body, headers, the token used). A registry that wants a token names where a reader without an account gets one."""
    headers = {"Accept": _MANIFESTS, **({"Authorization": f"Bearer {token}"} if token else {})}
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=headers, method=method),  # noqa: S310
                                    timeout=_TIMEOUT_S) as answer:
            return answer.read(), answer.headers, token
    except urllib.error.HTTPError as error:
        wanted = dict(re.findall(r'(\w+)="([^"]*)"', error.headers.get("WWW-Authenticate") or ""))
        if error.code != 401 or token or "realm" not in wanted:
            raise NotAsked(f"HTTP {error.code}") from None
    except OSError as error:
        raise NotAsked(str(getattr(error, "reason", None) or error)) from None
    asked = urllib.parse.urlencode({key: wanted[key] for key in ("service", "scope") if key in wanted})
    try:
        with urllib.request.urlopen(urllib.request.Request(f"{wanted['realm']}?{asked}"),  # noqa: S310
                                    timeout=_TIMEOUT_S) as answer:
            given = json.load(answer)
        fresh = given.get("token") or given["access_token"]
    except (OSError, ValueError, KeyError) as error:
        raise NotAsked(f"no token for reading: {type(error).__name__}") from None
    return _registry(url, fresh, method)


def image_tags(image: str) -> "list[str]":
    """Every tag of an image's repository."""
    registry, repository, _ = parts(image)
    url, token = f"https://{registry}/v2/{repository}/tags/list?n=1000", ""
    found: "list[str]" = []
    for _page in range(_PAGES):
        body, headers, token = _registry(url, token)
        try:
            found += json.loads(body)["tags"] or []
        except (ValueError, KeyError, TypeError):
            raise NotAsked("the registry's answer is no list of tags") from None
        following = re.match(r'<([^>]+)>;\s*rel="next"', headers.get("Link") or "")
        if following is None:
            return found
        url = urllib.parse.urljoin(url, following[1])
    raise NotAsked(f"the registry's list has more than {_PAGES} pages")


def image_digest(image: str) -> str:
    """The digest an image's tag names now. A HEAD, which Docker Hub does not count as a pull."""
    registry, repository, tag = parts(image)
    _, headers, _ = _registry(f"https://{registry}/v2/{repository}/manifests/{tag}", method="HEAD")
    digest = headers.get("Docker-Content-Digest")
    if not digest:
        raise NotAsked("the registry names no digest")
    return digest
