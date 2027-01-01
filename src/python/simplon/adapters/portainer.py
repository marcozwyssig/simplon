"""Put a compose stack into an existing Portainer (platform#155, from biz-cockpit#154; si#5 slice 3).

An operator who already runs Portainer does not want a second deployment path beside it. This module is
that path. Nothing here installs Portainer - `simplon.tasks.carrier` does that - and nothing here knows
which product is being deployed.

TWO ROUTES, AND THE SECOND ONE IS NOT A SECOND SOURCE. `deploy` sends a RESOLVED compose document as a
string; `deploy_from_repository` gives Portainer a repository and lets Portainer clone it. They are two
Portainer APIs for two different arrangements, not two ways of saying one thing:

  - the STRING route needs the caller to resolve the document and needs Portainer to have no read access
    to the source. It is what platform#155 built and what a consumer in this family calls today, through
    `PortainerTarget.from_env` and `deploy` - which is why those two are still here unchanged.
  - the GIT route is the owner's decision of 2026-09-15 for the kernel's own backend: Portainer holds the
    repository and re-clones it on every redeploy, so what ran is a commit rather than a string somebody's
    orchestrator assembled. It is also the only one of the two that survives an orchestrator that is not
    running - Portainer can redeploy the stack by itself.

The git route was MEASURED against a real Portainer before it was written (2026-09-15, carrier
`hausportainer`): a private repository with no credential answers *"Failed to download git repository:
authentication required: Repository not found."*, the same request with `repositoryAuthentication` and a
username and password answers 200 and creates the stack, a duplicate name answers 409 naming the
normalised name, and `PUT /stacks/{id}/git/redeploy` answers 200. Every one of those four is a branch
below.

NOTHING HERE IS AN ADDRESS (the kernel's rule 8 equivalent). Portainer URL, token, endpoint and stack
name arrive at runtime from the environment; the module knows only the mechanism. The one product-shaped
value, the DEFAULT stack name, is a parameter: a kernel that spelled a product's name would be the very
coupling this move removes.

Deliberately `urllib` from the standard library rather than httpx: the orchestrator must run without an
extra dependency, including on a host that has nothing but Python.
"""
from __future__ import annotations

import hashlib
import io
import http.client
import json
import os
import posixpath
import re
import ssl
import tarfile
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, replace
from typing import IO, TYPE_CHECKING, Callable, Iterable, Mapping

import yaml

from simplon.adapters import instancerecord, pins
from simplon.manifest import context, environments

if TYPE_CHECKING:  # local: keeps the module head free of the manifest layer, the way `backend` does
    from simplon.model.carrierspec import Carrier
    from simplon.manifest.deployment import Version
    from simplon.manifest.environments import Directory, Environment, Repository

# The registry Portainer pulls the images from. A private package needs credentials stored IN Portainer;
# without them the pull fails with "unauthorized", and it fails at START time - the kind of failure worth
# announcing beforehand. Overridable, because not every product publishes to GHCR.
GHCR_HOST = "ghcr.io"

#: The backend tag this module answers to - the value an environment writes as `backend: portainer`. A
#: constant rather than a literal in two files, because `tasks.deploy` registers under it and the class
#: below must answer to the same string or `backend.resolve` finds an instance that says it is something
#: else.
BACKEND = environments.PORTAINER

#: The resolved version, handed to the stack as ONE variable. A compose document writes
#: `image: ghcr.io/acme/app:${SIMPLON_VERSION}` and the deployment means what it says.
#:
#: IT IS THE KERNEL'S, and `environments` owns the name because that is the module a manifest is refused
#: by for claiming it: the resolved version and an operator's exported value are two answers to one
#: question. Without this variable `deploy up --version 1.4.0` would print "deploying 1.4.0" and deploy
#: whatever the compose document happened to name - the defect this repository hunts, one command earlier.
VERSION_VAR = environments.KERNEL_VARIABLE

_TIMEOUT_S = 30.0

#: What Portainer's `Status` means, MEASURED against the real carrier on 2026-09-16 rather than read off
#: a document, because the numbers decide whether a deployment is reported as having worked:
#:
#:   1  the stack is up - a container of it was really running when this was seen
#:   3  Portainer is still working on it; it sat here for roughly twenty seconds while an image pulled
#:   4  it failed, and the last `DeploymentStatus` entry carries the sentence saying why
#:
#: The one that cost something to find is 3. `POST .../repository` answers **200 before any of this**:
#: the 200 means Portainer accepted the stack, not that the stack runs. A first draft of this module
#: returned "created" on that 200 and would have exited 0 on a deployment that failed to pull its images
#: - the defect this repository hunts, found by driving the real API instead of a double.
STATUS_UP = 1
STATUS_DEPLOYING = 3
STATUS_FAILED = 4

#: How long a deployment may take before the run stops waiting, and how often it looks. Pulling several
#: images over a home line is minutes, not seconds, so the wait is generous; what matters is that running
#: out of it is its own outcome and not silently one of the other two.
SETTLE_TIMEOUT_S = 600.0
_POLL_S = 2.0


#: What a carrier's `url_from:` prefix gains to name Portainer's address and its API token: `url_from: HAUS`
#: means `HAUS_URL` and `HAUS_TOKEN`. Written once, because two readers spell them: `from_carrier`, which
#: reads them, and `variables_read`, which tells the launcher to forward them (si#810).
URL_SUFFIX = "_URL"
TOKEN_SUFFIX = "_TOKEN"
#: si#1149: what an estate says about its Portainer beside the address, for a carrier with `from_estate:`.
ENDPOINT_SUFFIX = "_ENDPOINT"
INSECURE_SUFFIX = "_INSECURE"


def target_variables(url_from: str) -> "tuple[str, str]":
    """The (url, token) variable NAMES a carrier's `url_from:` prefix stands for."""
    return f"{url_from}{URL_SUFFIX}", f"{url_from}{TOKEN_SUFFIX}"


class PortainerError(RuntimeError):
    """A failure the caller can print as a sentence, not as a traceback."""


class Refused(PortainerError):
    """A request to change something that did not begin: Portainer itself answered it with an error, or the kernel did not send it. An
    answer that did not come, or came from a gateway in between, is none: Portainer may still begin."""


@dataclass(frozen=True)
class PortainerTarget:
    """Where the delivery goes. All of it is environment, none of it is code."""

    url: str
    token: str
    endpoint_id: int
    stack_name: str
    insecure: bool = False
    #: The credential PREFIX the ghcr.io registry entry is created from (si#783), `<url_from>_GHCR`; empty
    #: on a target that no carrier described, which then has nothing to create the entry from.
    registry_from: str = ""

    @staticmethod
    def from_carrier(carrier: "Carrier", stack_name: str,
                     environ: "dict[str, str] | None" = None) -> "PortainerTarget":
        """The target a manifest describes: the carrier says where and how, the environment says what.

        The carrier carries a PREFIX and never a value, so this is where the prefix becomes the two
        variables `credentials.py`'s convention stands for. It goes through `from_env` rather than beside
        it, because the refusal that names the missing variable is the half worth not having twice.
        """
        if carrier.portainer is None:
            raise PortainerError(
                f"carrier '{carrier.name}' declares no `portainer:` block, so this backend has nowhere "
                f"to put the stack. A carrier without one is a machine the kernel creates and does not "
                f"configure (si#258); give it `portainer: url_from: ...` to have a Portainer installed, "
                f"or point this environment at a backend the product registers itself")
        from simplon.kernel import secrets

        source = dict(os.environ if environ is None else environ)
        prefix = carrier.portainer.url_from
        url_var, token_var = target_variables(prefix)
        secrets.read(token_var, source)
        for suffix in (URL_SUFFIX, TOKEN_SUFFIX):
            if source.get(f"{prefix}{suffix}") and not source.get(f"PORTAINER{suffix}"):
                source[f"PORTAINER{suffix}"] = source[f"{prefix}{suffix}"]
        target = PortainerTarget.from_env(
            carrier.name, stack_name, environ=source,
            secrets_hint=f"The carrier names `url_from: {prefix}`, so it is read from "
                         f"{url_var} and {token_var}.")
        endpoint, insecure = carrier.portainer.endpoint, carrier.portainer.insecure
        if carrier.portainer.from_estate:
            endpoint, insecure = _said_by_the_estate(prefix, source)
        return replace(target, endpoint_id=endpoint, insecure=insecure,
                       registry_from=registry_prefix(prefix))

    @staticmethod
    def from_env(
        env: str,
        default_stack: str,
        environ: dict[str, str] | None = None,
        secrets_hint: str = "",
    ) -> "PortainerTarget":
        """Read the target from the environment and say WHICH variable is missing.

        "PORTAINER_URL is not set" is an instruction; "None has no attribute rstrip" is an imposition.

        ``default_stack`` is the product's own name for this stack, used when PORTAINER_STACK is unset;
        ``secrets_hint`` is where the product keeps its secrets, appended to the error so the reader is
        told not only what is missing but where it belongs.
        """
        source = os.environ if environ is None else environ
        missing = [key for key in ("PORTAINER_URL", "PORTAINER_TOKEN") if not source.get(key)]
        if missing:
            hint = f" {secrets_hint}" if secrets_hint else ""
            raise PortainerError(
                f"Portainer is not configured for '{env}': {', '.join(missing)} missing.{hint}"
            )
        raw_endpoint = source.get("PORTAINER_ENDPOINT_ID", "1")
        try:
            endpoint_id = int(raw_endpoint)
        except ValueError as error:
            raise PortainerError(
                f"PORTAINER_ENDPOINT_ID must be a number, is {raw_endpoint!r}"
            ) from error
        from simplon.kernel import secrets

        return PortainerTarget(
            url=source["PORTAINER_URL"].rstrip("/"),
            token=secrets.read("PORTAINER_TOKEN", source),
            endpoint_id=endpoint_id,
            stack_name=source.get("PORTAINER_STACK") or default_stack,
        )


def _said_by_the_estate(prefix: str, source: "Mapping[str, str]") -> "tuple[int, bool]":
    """Which Docker environment of its Portainer an estate names, and whether the certificate goes unchecked (si#1149).
    Without a number there is no answer: 1 would put the stack on another docker host than the one meant."""
    endpoint, insecure = (str(source.get(prefix + end) or "").strip() for end in (ENDPOINT_SUFFIX, INSECURE_SUFFIX))
    if not endpoint.isdecimal():
        raise PortainerError(f"{prefix}{ENDPOINT_SUFFIX} is {endpoint or 'not set'!r}, and it is the number of the Docker "
                             f"environment in Portainer: Environments, and the number in the address of the one meant")
    if insecure not in ("", "true", "false"):
        raise PortainerError(f"{prefix}{INSECURE_SUFFIX} is {insecure!r}; it is `true` for a Portainer whose certificate "
                             f"nobody signed, or `false`")
    return int(endpoint), insecure == "true"


def _context(target: PortainerTarget) -> "ssl.SSLContext | None":
    """The TLS context a target needs, or None for the default verifying one.

    MEASURED, not assumed (2026-09-16, against the Portainer `deploy carrier` had built): a verifying
    request to https://10.0.0.124:9443 fails with `CERTIFICATE_VERIFY_FAILED: self-signed certificate`
    and the same request with verification off answers 200. Portainer generates its own certificate on
    first start, so a carrier the kernel installed and did not give a certificate to is unreachable
    without this - and the manifest has to SAY so, which is what `portainer: insecure:` is for.
    """
    return ssl._create_unverified_context() if target.insecure else None


def _request(target: PortainerTarget, method: str, path: str, body: dict | None = None, *,
             timeout: "float | None" = None) -> object:
    """One question to Portainer's own API. `timeout` for one that is answered only when the work is done; else `_TIMEOUT_S`."""
    try:
        request = urllib.request.Request(
            f"{target.url}/api{path}",
            method=method,
            data=None if body is None else json.dumps(body).encode(),
            headers={
                "X-API-Key": target.token,
                **({"Content-Type": "application/json"} if body is not None else {}),
            },
        )
        with urllib.request.urlopen(  # noqa: S310
                request, timeout=timeout or _TIMEOUT_S, context=_context(target)) as response:
            payload = response.read()
    except urllib.error.HTTPError as error:
        answer = error.read().decode(errors="replace")
        said = f"Portainer answered {error.code} to {method} {path}: {_shown(answer)[:400]}"
        raise Refused(said) if method != "GET" and _portainers_own(answer) else PortainerError(said)
    except (OSError, http.client.HTTPException, ValueError) as error:    # ValueError: the address has no scheme
        raise PortainerError(f"Portainer unreachable at {target.url}: {error}") from error
    try:
        return json.loads(payload) if payload else None
    except ValueError as error:
        raise PortainerError(f"{target.url} answered {method} {path} with something that is not Portainer's, so another "
                             f"service may stand at that address") from error


def _portainers_own(answer: str) -> bool:
    """Whether an error is Portainer's, by its two keys (measured on 2.45.0). A gateway that gave up waiting says something else."""
    try:
        said = json.loads(answer)
    except ValueError:
        return False
    return isinstance(said, dict) and {"message", "details"} <= said.keys()


def find_stack(target: PortainerTarget) -> dict | None:
    """The stack of this name on this endpoint, or None.

    Name AND endpoint: the same name can exist on two endpoints, and overwriting a foreign one would be
    the worst conceivable outcome.

    AN ANSWER THAT IS NOT A LIST IS NOT "NO STACK": read as None it made `describe` say "not deployed" and
    `deploy` create a stack beside one that may well be there. It raises, as `has_registry` does (si#785).
    """
    stacks = _request(target, "GET", "/stacks")
    if not isinstance(stacks, list):
        raise PortainerError(
            f"Portainer at {target.url} answered GET /stacks with {type(stacks).__name__} rather than a "
            f"list, so this run cannot tell whether stack {target.stack_name} is there")
    for stack in stacks:
        if stack.get("Name") == target.stack_name and stack.get("EndpointId") == target.endpoint_id:
            return stack
    return None


def has_registry(target: PortainerTarget, host: str = GHCR_HOST) -> bool:
    """Whether Portainer holds credentials for this registry.

    Without them a private package fails at start time with "unauthorized" - better said beforehand.

    AN ANSWER THAT IS NOT A LIST IS NOT "NO" (si#785). It used to come back as False, and a caller that
    refuses on False would send the operator to add an entry that may well be there. Portainer that
    could not be asked is neither "present" nor "missing", so it raises - as an unreachable one already
    does in `_request`.
    """
    registries = _request(target, "GET", "/registries")
    if not isinstance(registries, list):
        raise PortainerError(
            f"Portainer at {target.url} answered GET /registries with {type(registries).__name__} "
            f"rather than a list, so this run cannot tell whether it holds credentials for {host}")
    return any(host in str(registry.get("URL", "")) for registry in registries)


# --- the registry check before a deployment (si#785) -------------------------------------------------

#: What ghcr.io's anonymous token endpoint answered, MEASURED 2026-11-20 rather than read off a document,
#: because these three numbers are the whole of how the kernel tells a private package from a public one:
#:
#:   200  a public package: an anonymous pull token is handed out
#:   401  a private package: `UNAUTHORIZED`, "authentication required"
#:   403  a name ghcr.io does not serve: `DENIED`, "requested access to the resource is denied"
#:
#: Only the first two are verdicts. 403 is NOT "private" (the measured case was a repository that does not
#: exist), and a 5xx, a timeout or no connection says nothing at all; each of those is reported as "could
#: not tell" and refuses nothing - a failed probe is not a result.
GHCR_PUBLIC = "public"
GHCR_PRIVATE = "private"
_GHCR_ANSWERS = {200: GHCR_PUBLIC, 401: GHCR_PRIVATE}

#: The way out by hand. NOT "provider GitHub", which si#785 first wrote: Portainer CE 2.45.0 (the version
#: `tasks.carrier` installs) offers no GitHub registry type, neither in its UI (`registryTypes.js` ends at
#: 7, ECR) nor in `POST /registries` (`registry_create.go` validates 1-7). A custom registry is the form CE
#: has, and the one `create_registry` writes.
_REGISTRY_WAY_OUT = (
    "add one in Portainer under Registries (Custom registry, URL ghcr.io, authentication on, a GitHub "
    "token with read:packages)")

#: What `<url_from>` gains to name the ghcr.io credential (si#783): `url_from: HAUS` means `HAUS_GHCR_USER`
#: and `HAUS_GHCR_PASSWORD`, the latter a GitHub token with `read:packages`. `credentials.py`'s USER and
#: PASSWORD rather than a third spelling: the git clone credential (`credential_from:`) is a token in a
#: `_PASSWORD` already.
REGISTRY_SUFFIX = "_GHCR"


def registry_prefix(url_from: str) -> str:
    """The credential PREFIX the ghcr.io registry entry is created from, for a carrier's `url_from:`."""
    return f"{url_from}{REGISTRY_SUFFIX}"

#: Portainer's `RegistryType` for a custom registry: 3 in `api/portainer.go` and in the payload doc of
#: `api/http/handler/registries/registry_create.go`, both read at tag 2.45.0. `GithubRegistry` (8) exists
#: in the enum, and CE's create handler refuses it.
_PORTAINER_CUSTOM_REGISTRY = 3


def create_registry(target: PortainerTarget, username: str, token: str) -> dict:
    """Create Portainer's registry entry for ghcr.io from a read:packages token (si#783).

    The body is `registryCreatePayload` of Portainer CE 2.45.0. The token goes into the request body and
    nowhere else: not into a file, not into a message - `_request`'s error text carries the verb, the path
    and Portainer's answer, never the body. Portainer answers with the stored entry (`hideFields` drops
    the password); anything else is not "created" and raises, because the stack would then fail at start
    exactly as if nothing had been done.
    """
    created = _request(target, "POST", "/registries", {
        "Name": GHCR_HOST, "Type": _PORTAINER_CUSTOM_REGISTRY, "URL": GHCR_HOST,
        "Authentication": True, "Username": username, "Password": token})
    if not isinstance(created, dict) or "Id" not in created:
        raise PortainerError(
            f"Portainer at {target.url} answered POST /registries with {type(created).__name__} rather "
            f"than the entry it created, so this run cannot tell whether {GHCR_HOST} can be pulled from")
    return created


def _ensure_registry(target: PortainerTarget, private: "list[str]") -> None:
    """The ghcr.io entry the private images need: there, created from the environment, or refused.

    THE TOKEN IS READ HERE AND NOT EARLIER, and only when an entry is missing: a run whose Portainer
    already holds one is asked for nothing. Without it the entry stays absent and the run says which two
    variables would have created it - a missing capability is absent, never faked.
    """
    from simplon.adapters import credentials
    from simplon.kernel import log

    if has_registry(target):
        log.ok(f"Portainer holds a registry entry for {GHCR_HOST}, needed by {', '.join(private)}")
        return
    found = credentials.credential(target.registry_from, os.environ) if target.registry_from else None
    if found is None:
        refusal = (
            f"{', '.join(private)} {'is a private package' if len(private) == 1 else 'are private packages'}"
            f" on {GHCR_HOST} and the Portainer at {target.url} holds no registry entry for {GHCR_HOST}, "
            f"so the stack would fail at container start with 'unauthorized'.")
        if not target.registry_from:
            raise PortainerError(f"{refusal} To go on, {_REGISTRY_WAY_OUT}")
        user_var, password_var = credentials.variables(target.registry_from)
        unset = [name for name in (user_var, password_var) if not (os.environ.get(name) or "").strip()]
        raise PortainerError(
            f"{refusal} {' and '.join(unset)} {'is' if len(unset) == 1 else 'are'} not set: export "
            f"{user_var} (the GitHub account) and {password_var} (a token with read:packages) and the "
            f"entry is created on the next run, or {_REGISTRY_WAY_OUT}")
    username, token = found
    create_registry(target, username, token)
    log.ok(f"created Portainer's registry entry for {GHCR_HOST} as {username}, needed by "
           f"{', '.join(private)}")


def _ghcr_token_status(path: str) -> int:
    """The HTTP status ghcr.io's token endpoint gives an ANONYMOUS pull request for `owner/name`.

    Raises OSError when no answer came back at all, which the caller turns into "could not tell".
    """
    request = urllib.request.Request(
        f"https://{GHCR_HOST}/token?scope=repository:{path}:pull&service={GHCR_HOST}")
    try:
        with urllib.request.urlopen(request, timeout=_TIMEOUT_S) as response:  # noqa: S310
            return response.status
    except urllib.error.HTTPError as error:
        return error.code


def ghcr_visibility(path: str) -> "tuple[str | None, str]":
    """Whether the ghcr.io package `owner/name` is public or private, or None with the reason why not."""
    try:
        status = _ghcr_token_status(path)
    except OSError as error:
        return None, f"ghcr.io could not be asked ({error})"
    verdict = _GHCR_ANSWERS.get(status)
    return verdict, "" if verdict else f"ghcr.io answered {status} to an anonymous pull token request"


_VARIABLE = re.compile(r"\$(?:\{(?P<braced>[A-Za-z_][A-Za-z0-9_]*)(?P<op>:?[-?])?(?P<default>[^}]*)\}"
                       r"|(?P<bare>[A-Za-z_][A-Za-z0-9_]*)|(?P<dollar>\$))")


def _resolved(text: str, values: "Mapping[str, str]") -> str:
    """An image reference resolved the way compose resolves it against the values this deployment sends.

    `${X}`, `$X`, `${X:-default}` and `${X-default}` take the value or the default; a name with neither is
    left as written, so the caller sees a `$` and says it could not tell the registry rather than guessing
    one. Only the stack's own values are used - the kernel does not know what else Portainer holds.
    """
    def one(match: "re.Match[str]") -> str:
        if match.group("dollar"):
            return "$"
        name = match.group("braced") or match.group("bare")
        value = values.get(name, "")
        op = match.group("op") or ""
        if value or (name in values and op in ("-", "?")):
            return value
        if op in (":-", "-"):
            return _resolved(match.group("default"), values)
        return match.group(0)
    return _VARIABLE.sub(one, text)


def _ghcr_path(image: str) -> "str | None":
    """`owner/name` when `image` is on ghcr.io, otherwise None. The tag or digest is not part of it."""
    host, _, rest = image.partition("/")
    if host != GHCR_HOST or not rest:
        return None
    rest = rest.split("@", 1)[0]
    return rest.rsplit(":", 1)[0] if ":" in rest.rsplit("/", 1)[-1] else rest


def stack_images(compose: str, values: "Mapping[str, str]") -> "tuple[list[str], list[str]]":
    """The images a compose document names, resolved, and the ones whose reference stayed unresolved."""
    document = yaml.safe_load(compose) or {}
    services = document.get("services") if isinstance(document, dict) else None
    images: list[str] = []
    unresolved: list[str] = []
    for service in (services or {}).values():
        raw = service.get("image") if isinstance(service, dict) else None
        if not isinstance(raw, str) or not raw:
            continue
        image = _resolved(raw, values)
        (unresolved if "$" in image else images).append(image if "$" not in image else raw)
    return images, unresolved


def _compose_text(repository: "Repository") -> "str | None":
    """The compose document as THIS checkout holds it, or None when it is not here.

    A SECOND SOURCE, AND SAID SO. Portainer clones `repository.url` at `repository.ref`; this reads the
    file at the same path in the checkout the command runs in. For a product deploying its own repository
    that is the same document, give or take the ref; for one that is not, the file is absent and the
    caller says the check did not run rather than reading that as "no image".
    """
    from simplon.manifest import context  # was local for a leaf; si#808: `docker` loads it at import

    try:
        return (context.current().root / repository.compose).read_text(encoding="utf-8")
    except OSError:
        return None


#: What a service, or the document, takes from a file beside it (si#1149).
_BESIDE_SERVICE = ("build", "env_file", "extends")
_BESIDE_TOP = ("configs", "secrets")


#: `${NAME}` of a compose document with what stands after the name, `:-./data`; no other brace inside.
_BRACED = re.compile(r"\$\{([A-Za-z_]\w*)(?:(:?[-+?])([^{}]*))?\}")


def parts(entry: str) -> list[str]:
    """`entry` split at its colons, not at the ones inside a `${...}` or `[...]` (si#1149)."""
    return [part for part in re.split(r":(?![^{}]*\})(?![^\[\]]*\])", entry)]


def stands_for(text: str) -> str:
    """`text`, or for a variable alone the default written into the document, "" without one: what the document itself
    says a value is."""
    alone = _BRACED.match(text)
    return text if alone is None else (alone[3] or "") + text[alone.end():] if alone[2] in (":-", "-") else ""


def volume_place(volume: object) -> str:
    """What a `volumes:` entry names as its source, a default included; "" for one that names none."""
    if isinstance(volume, dict):
        return stands_for(str(volume.get("source") or ""))
    split = parts(str(volume))
    return stands_for(split[0]) if len(split) > 1 else ""


def sent_document(env: "Environment") -> str:
    """The compose document `compose:` names, read below the product root to be sent as text (si#1149).

    ONLY THE DOCUMENT IS SENT, so one that takes something from a file beside it is refused by name: Portainer would
    look for it in a directory of its own and fail there, or start with an empty directory in its place."""
    path = context.current().root / env.compose
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as error:
        raise PortainerError(f"environment '{env.name}': its `compose: {env.compose}` could not be read: "
                             f"{error}") from error
    try:
        document = yaml.safe_load(text)
    except yaml.YAMLError as error:
        raise PortainerError(f"{env.compose} is no YAML: {error}") from error
    services = document.get("services") if isinstance(document, dict) else None
    if not isinstance(services, dict):
        raise PortainerError(f"{env.compose} has no `services:`")
    found = ["`include:`"] if document.get("include") else []
    for name, spec in services.items():
        spec = spec if isinstance(spec, dict) else {}
        found += [f"`{key}:` of service {name}" for key in _BESIDE_SERVICE if spec.get(key)]
        for volume in spec.get("volumes") or []:
            if (source := volume_place(volume)).startswith((".", "~")):
                found.append(f"the volume {source} of service {name}")
    for key in _BESIDE_TOP:
        entries = document.get(key)
        found += [f"`{key}: {name}: file:`" for name, spec in (entries.items() if isinstance(entries, dict) else ())
                  if isinstance(spec, dict) and spec.get("file")]
    if found:
        raise PortainerError(f"{env.compose} takes {', '.join(found)} from beside it, and only the document itself is "
                             f"sent to Portainer. Name an image, write a config's text under "
                             f"`content:`, and give a volume a name or an absolute path")
    return text


def check_registry_access(target: PortainerTarget, repository: "Repository | None",
                          values: "Mapping[str, str]", document: "str | None" = None) -> None:
    """Refuse a stack naming a private ghcr.io image Portainer holds no registry entry for (si#785). `document` is the
    text the kernel sends (si#1149); without it the one in `repository` is read.

    WHY BEFORE AND NOT AFTER. Without the entry the stack is accepted, Portainer pulls, and the container
    fails at START with "unauthorized" - on the far side of the seam, after the stack exists. The facts
    that decide it are two calls away, so they are asked first.

    EVERY OUTCOME HAS ITS OWN VALUE, which is the point of the whole function:
      - no ghcr.io image, or only public ones: nothing to refuse, and Portainer is not asked;
      - a private one and Portainer holds a ghcr.io entry: deployed, and said;
      - a private one, Portainer holds none and `<url_from>_GHCR_USER`/`_PASSWORD` are set: the entry
        is created (si#783), and said;
      - a private one, Portainer holds none and the token is not set: refused, every such image named
        in one sentence, with the variables that would have created the entry;
      - Portainer could not say what it holds: `has_registry` raises - neither present nor missing;
      - ghcr.io could not say whether an image is private, its reference stayed unresolved, or the
        compose document is not in this checkout: said by name, refused on nothing.
    A PRESENT ENTRY IS NOT A PROVEN ONE: Portainer is not asked whether its token can read these packages.
    """
    from simplon.kernel import log

    compose = document if repository is None else _compose_text(repository)
    if compose is None:
        assert repository is not None
        log.warn(f"registry check did not run: {repository.compose} is not in this checkout, so the "
                 f"images Portainer will pull from {_shown(repository.url)} could not be read here")
        return
    images, unresolved = stack_images(compose, values)
    for image in unresolved:
        log.warn(f"registry check: could not tell which registry {image} is on - its reference uses a "
                 f"value this deployment does not send")
    private: list[str] = []
    for image in images:
        path = _ghcr_path(image)
        if path is None:
            continue
        verdict, why = ghcr_visibility(path)
        if verdict == GHCR_PRIVATE:
            private.append(image)
        elif verdict is None:
            log.warn(f"registry check: could not tell whether {image} is private: {why}. If it is, "
                     f"Portainer needs a registry entry for {GHCR_HOST}")
    if private:
        _ensure_registry(target, private)


def written(values: "Mapping[str, str]") -> dict[str, str]:
    """Values as Portainer needs them for a stack, sent as text (si#1408) or cloned (si#1412). `stack_env` is the way back.

    Portainer writes them into an env file as they are, and compose reads `$` there as the start of a variable. A line break, a
    quote at the start, a ` #` or a blank at either end ends or changes a value. So a `$` is doubled, and a value with one of the
    others goes in double quotes, in which compose reads `\\\\` and `\\"` back and takes everything else as it stands. Nothing else
    is quoted, so a value that needs none stays readable in Portainer."""
    def one(value: str) -> str:
        value = value.replace("$", "$$")
        if not re.search(r"""\n| #|^["']|^\s|\s$""", value):
            return value
        return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'
    return {name: one(value) for name, value in values.items()}


#: What is read back in double quotes: `$$`, and a `\` before one of `_ESCAPED`. Compose reads `\a`, `\b`, `\f`, `\v` and `\0nnn` there too;
#: `written` makes none of them, so here they stay as they are.
_QUOTED = re.compile(r"\$\$|\\(.)", re.DOTALL)
_ESCAPED = {"n": "\n", "r": "\r", "t": "\t", "\\": "\\", '"': '"', "$": "$"}


def _read(held: str) -> str:
    """A value as compose reads it from Portainer's env file: as `written` made it, or as a person quoted it before that did (si#1412)."""
    if re.fullmatch(r'"(?:[^"\\]|\\.)*"', held, re.DOTALL):
        return _QUOTED.sub(lambda found: _ESCAPED.get(found[1], found[0]) if found[1] else "$", held[1:-1])
    if re.fullmatch(r"'(?:[^'\\]|\\.)*'", held, re.DOTALL):
        return held[1:-1].replace("\\'", "'")
    return held.replace("$$", "$")


def deploy(target: PortainerTarget, compose_yaml: str, env_vars: dict[str, str], *, pull: bool = True,
           sends: "Callable[[], None] | None" = None) -> str:
    """Create or update the stack. Returns what happened. `sends` is called right before the first request that changes something.

    On update `pullImage` is set: the whole point of this path is that Portainer fetches the NEW image.
    Without it, it cheerfully keeps running the old one and the failure looks like "the deployment did
    nothing".

    `pull=False` is for a document whose images are all named by their digest. What is missing is loaded all the same, and an image
    that is there needs no registry. Pulled again, a registry that does not answer stops the deployment (measured, si#1393), and
    would stop the way back to a server's older version too.
    """
    payload_env = [{"name": name, "value": value} for name, value in sorted(written(env_vars).items())]
    existing = find_stack(target)
    if sends is not None:
        sends()
    if existing is None:
        _request(
            target,
            "POST",
            f"/stacks/create/standalone/string?endpointId={target.endpoint_id}",
            {
                "name": target.stack_name,
                "stackFileContent": compose_yaml,
                "env": payload_env,
            },
        )
        return f"stack {target.stack_name} created"
    stack_id = existing["Id"]
    _request(
        target,
        "PUT",
        f"/stacks/{stack_id}?endpointId={target.endpoint_id}",
        {
            "stackFileContent": compose_yaml,
            "env": payload_env,
            "prune": True,
            "pullImage": pull,
        },
    )
    return f"stack {target.stack_name} updated" + (" (images pulled again)" if pull else "")


# --- the git route: Portainer holds the repository and re-clones it (si#5) ---------------------------

def _repository_url(url: str) -> str:
    """The URL Portainer clones, from what a manifest writes.

    A manifest says `url: github.com/you/myctl` because that is how a person writes a repository, and
    Portainer needs a scheme. Adding it here rather than refusing the short form keeps the manifest
    reading like the thing it describes; anything that already carries a scheme is passed through, so an
    ssh:// or a self-hosted https:// URL is untouched.
    """
    return url if "://" in url else f"https://{url}"


#: What follows `://`, or stands at the start of a text without a scheme, up to a blank or a quote, with an `@` in it.
_WITH_AT = re.compile(r'(?:(?<=://)|^(?![a-zA-Z][\w+.-]*://))[^\s"]*@[^\s"]*')


def _shown(text: str) -> str:
    """`text`, a repository url or a sentence of Portainer's that quotes one, without a url's `user:password@`
    (si#1337). Every message that names a repository goes through here.

    ONLY WHAT READS ONE WAY IS SHOWN. Before the last `@` stands a user with or without a password, or, with a `/`
    and no `:`, a path. Anything else is not shown at all: what is left of it could be a part of the password, or a
    host that is not the one contacted. `host:8443/path@ref` pays for that rule."""
    def safe(found: "re.Match[str]") -> str:
        before, _, after = found[0].rpartition("@")
        if not any(mark in before for mark in "/?#\\"):
            return after
        first, _, rest = found[0].partition("/")
        if not any(mark in found[0] for mark in ":?#\\"):
            return f"{first.rpartition('@')[2]}/{rest}"
        return "<unreadable address>"
    return _WITH_AT.sub(safe, text)


def _reference(ref: str) -> str:
    """The full git reference Portainer wants, from the branch name a manifest writes.

    `main` becomes `refs/heads/main`; anything already spelled as a reference is passed through, which is
    what lets a product deploy from a TAG (`refs/tags/v1.4.0`) without a second manifest key for the kind
    of reference it is.
    """
    return ref if ref.startswith("refs/") else f"refs/heads/{ref}"


def _authentication(credential: "tuple[str, str] | None") -> dict:
    """The three fields that decide whether Portainer authenticates the clone, or none of them.

    A public repository must not be sent `repositoryAuthentication: true` with two empty strings: the
    clone then fails on a credential nobody meant to supply, which is the same "nothing to do read as
    failed" shape this repository hunts everywhere else.
    """
    if credential is None:
        return {}
    user, password = credential
    return {"repositoryAuthentication": True,
            "repositoryUsername": user,
            "repositoryPassword": password}


def deploy_from_repository(target: PortainerTarget, repository: "Repository",
                           credential: "tuple[str, str] | None" = None,
                           env_vars: "dict[str, str] | None" = None, *, sends: "Callable[[], None] | None" = None,
                           ended: "Callable[[object], None] | None" = None) -> str:
    """Create the stack from its repository, or redeploy the one that is there. Returns what happened. `sends` is called right before
    the first request that changes something.

    THE TWO CALLS ARE NOT THE SAME CALL with a different verb, which is why this is not `deploy`'s shape
    with a URL swapped in. Creating takes the whole description - where the repository is, which reference,
    which file in it. Redeploying takes the REFERENCE: MEASURED (si#1337) on Portainer 2.27.0, 2.33.0 and
    2.45.0, `PUT /stacks/{id}/git/redeploy` clones the reference it is sent; a url or a compose file sent with
    it was ignored behind a 200 (tried on 2.45.0). Sent no reference, 2.45 clones the stored one and the older two the
    repository's default branch. So the reference goes with every call, and `_described` moves the rest.

    THE ANSWER NAMES WHAT PORTAINER REPORTS, never what was asked for, and the two differing is red.

    The credential is sent with every deployment. Portainer keeps the one a stack is CREATED with, measured on all
    three versions; the redeploy stores none, and `_described` takes a kept one off the stack. That is accepted
    (owner decision, 2026-12-23).
    """
    payload_env = [{"name": name, "value": value}
                   for name, value in sorted(written(env_vars or {}).items())]
    existing = find_stack(target)
    if sends is not None:
        sends()
    if existing is None:
        _request(
            target,
            "POST",
            f"/stacks/create/standalone/repository?endpointId={target.endpoint_id}",
            {
                "name": target.stack_name,
                "repositoryURL": _repository_url(repository.url),
                "repositoryReferenceName": _reference(repository.ref),
                "composeFile": repository.compose,
                "env": payload_env,
                **_authentication(credential),
            },
        )
        return _deployed(target, repository, "created", ended)
    _described(target, existing, repository)
    _request(
        target,
        "PUT",
        f"/stacks/{existing['Id']}/git/redeploy?endpointId={target.endpoint_id}",
        {
            "repositoryReferenceName": _reference(repository.ref),
            "env": payload_env,
            "prune": True,
            "pullImage": True,
            **_authentication(credential),
        },
    )
    return _deployed(target, repository, "redeployed", ended)


def _same_url(one: str, other: str) -> bool:
    """Whether two URLs name one repository: scheme and host without case, port and path with it.

    MEASURED (si#1337): 2.45.0 stores `HTTP://u:p@Git.Lab:80/Acme/App.git/` as `http://git.lab:80/Acme/App`, 2.27.0
    and 2.33.0 as written but for the trailing `/`, and none of the three changes the case of the path. So a url's
    `user:password@` is left out as well: compared, it would differ on 2.45.0 at every deployment. A url that two
    readers could take for two hosts, or that is none, is the same only as itself.
    """
    def bare(url: str) -> object:
        try:
            parts = urllib.parse.urlsplit(url)
            host, port = parts.hostname, parts.port
        except ValueError:
            return url
        if not host or any(mark in url for mark in "?#\\"):
            return url
        return parts.scheme, host, port, parts.path.rstrip("/").removesuffix(".git")
    return bare(one) == bare(other)


def _held_elsewhere(stack: dict, repository: "Repository") -> str:
    """The url or compose file Portainer holds for a git stack where it is not the manifest's, or "" where both
    are (or the stack is no git stack, which Portainer's redeploy refuses itself)."""
    held = stack.get("GitConfig") or {}
    if not held:
        return ""
    wrong = []
    if not _same_url(str(held.get("URL") or ""), _repository_url(repository.url)):
        wrong.append(f"url {_shown(str(held.get('URL')))} (the manifest names {_shown(repository.url)})")
    if held.get("ConfigFilePath") != repository.compose:
        wrong.append(f"compose file {held.get('ConfigFilePath')} (the manifest names {repository.compose})")
    return " and ".join(wrong)


def _described(target: PortainerTarget, stack: dict, repository: "Repository") -> None:
    """Move an existing stack to the url and compose file the manifest names, or refuse (si#1337).

    `POST /stacks/{id}/git` takes both on Portainer 2.45.0. 2.27.0 and 2.33.0 answer the same 200 and keep the
    old ones, so the stack is READ BACK before anything is deployed. The call replaces the stack's stored
    variables and reference too: it is sent the ones Portainer holds, so a refusal leaves them as they were, and
    the redeploy brings the new. `repositoryAuthentication: false` stores no credential for the new address and
    takes a stored one off the stack; leaving the field out made 2.45 refuse the call on a private stack.
    """
    if not _held_elsewhere(stack, repository):
        return
    held = stack["GitConfig"]
    _request(
        target,
        "POST",
        f"/stacks/{stack['Id']}/git?endpointId={target.endpoint_id}",
        {
            "repositoryURL": _repository_url(repository.url),
            "configFilePath": repository.compose,
            "repositoryReferenceName": held.get("ReferenceName") or "",
            "repositoryAuthentication": False,
            "env": stack.get("Env") or [],
            "prune": True,
        },
    )
    still = _held_elsewhere(find_stack(target) or {}, repository)
    if still:
        raise Refused(
            f"stack {target.stack_name} exists with {still}, and this Portainer does not change that on an "
            f"existing stack (2.45.0 does, 2.33.0 does not). Nothing was deployed. Update Portainer, or remove "
            f"the stack (the command bound to `deploy:down`) and deploy it again")


def _names_no_repository(target: PortainerTarget, stack: dict) -> None:
    """A stack Portainer cloned before takes the text and drops its record of the repository (si#1149), measured on
    2.27.0, 2.33.0 and 2.45.0. One that keeps the record would name a source it does not run, so that is red."""
    held = stack.get("GitConfig")
    if held:
        raise PortainerError(
            f"stack {target.stack_name} runs the compose file this run sent, and Portainer still names "
            f"{_shown(str(held.get('URL') or 'a repository'))} for it. Take the stack down once and deploy it again: that "
            f"removes the containers; named volumes and the directories on the host stay")


def _say_what_ended(target: PortainerTarget, environment: str) -> None:
    """Name the containers that ended with an error or start again and again (si#1149): Portainer calls a stack up once
    they were started. A WARNING and not red: this is one look, right after the start."""
    from simplon.kernel import log

    filters = json.dumps({"label": [f"{_PROJECT_LABEL}={target.stack_name}"]})
    try:
        listed = _docker_json(target, "GET", "/containers/json?all=1&filters=" + urllib.parse.quote(filters))
    except PortainerError as error:
        log.warn(f"whether the containers of stack {target.stack_name} still run could not be read: {error}")
        return
    ended = [f"{str((one.get('Names') or ['?'])[0]).lstrip('/')} ({one.get('Status')})"
             for one in (listed if isinstance(listed, list) else [])
             if one.get("State") in ("restarting", "dead")
             or one.get("State") == "exited" and not str(one.get("Status")).startswith("Exited (0)")]
    if ended:
        logs = environments.bound_command("monitor:collect-logs", environment)
        log.warn(f"stack {target.stack_name} is deployed, and not everything in it runs: {', '.join(ended)}. "
                 + (f"`{logs}` writes their logs" if logs else "Portainer shows their logs"))


def _deployed(target: PortainerTarget, repository: "Repository", verb: str, ended: "Callable[[object], None] | None") -> str:
    """What Portainer reports it deployed, once the stack has settled; red where that is not the manifest's."""
    stack = _settled(target, find_stack(target), verb, ended=ended)
    used = stack.get("GitConfig") or {}
    if not used:
        raise PortainerError(f"stack {target.stack_name} was {verb}, and Portainer reports no repository for it, so "
                             f"this run cannot say what was deployed")
    commit = str(used.get("ConfigHash") or "")[:12]
    said = (f"stack {target.stack_name} {verb} from {_shown(str(used.get('URL')))} ({used.get('ReferenceName') or 'default branch'}"
            f"{f' at {commit}' if commit else ''}), {used.get('ConfigFilePath')}")
    if used.get("ReferenceName") != _reference(repository.ref) or _held_elsewhere(stack, repository):
        raise PortainerError(f"{said}, and the manifest names {_shown(repository.url)} ({_reference(repository.ref)}), "
                             f"{repository.compose}")
    return said


def _message(stack: dict) -> str:
    """The last thing Portainer said about this deployment, or nothing.

    The entries arrive oldest first and only the failing one carries a message, so the last non-empty one
    is the sentence a person needs. An empty answer is left empty rather than filled with "unknown error":
    a caller that invents a reason sends the reader looking for something that was never said.
    """
    said = [str(entry.get("Message") or "") for entry in (stack.get("DeploymentStatus") or [])]
    return _shown(next((message for message in reversed(said) if message), ""))


def _settled(target: PortainerTarget, stack: "dict | None", what: str,
             timeout: float = SETTLE_TIMEOUT_S, now: "Callable[[], float]" = time.monotonic,
             sleep: "Callable[[float], None]" = time.sleep, *, ended: "Callable[[object], None] | None" = None) -> dict:
    """Wait until the stack has stopped deploying, and refuse if it failed. `ended` is given the
    status it stopped with. One that is neither up nor failed is no proof that nothing comes after it, and is not refused here.

    WHY THIS EXISTS AT ALL, since the create call already answered 200. It answered 200 for accepting the
    stack. Against the real carrier a stack whose compose file did not exist was accepted with a 200 and
    then failed, and without this the command would have printed "created" and exited 0 over a deployment
    that pulled nothing - the recurring defect of this repository, at the last seam before the operator.

    THREE OUTCOMES, EACH WITH ITS OWN VALUE, which is the resolution this repository always reaches: up,
    failed with Portainer's own sentence, and still deploying when the wait ran out. The third is not
    folded into either of the others - a slow pull is not a failure, and an operator who is told the wait
    ended knows to look rather than to redeploy.
    """
    deadline = now() + timeout
    while stack is not None and stack.get("Status") == STATUS_DEPLOYING:
        if now() >= deadline:
            raise PortainerError(
                f"stack {target.stack_name} was {what} and is still deploying after {timeout:.0f}s, so "
                f"this run cannot say whether it came up. Portainer is still working on it - look there "
                f"rather than deploying again")
        sleep(_POLL_S)
        stack = find_stack(target)
    if stack is None:
        raise PortainerError(
            f"stack {target.stack_name} was {what} and is not there any more, so nothing of this "
            f"deployment survived to be reported on")
    if ended is not None:
        ended(stack.get("Status"))
    if stack.get("Status") == STATUS_FAILED:
        raise PortainerError(
            f"stack {target.stack_name} was {what}, and Portainer could not bring it up: "
            f"{_message(stack) or 'it reports no reason'}")
    return stack


def remove(target: PortainerTarget) -> str:
    """Remove the stack, or say that it was not there.

    REFUSES rather than reporting success on an absent stack, the same way the kernel's client `down`
    refuses a version it never installed. "Removed nothing" and "removed the stack" are two outcomes and
    an operator tearing an environment down has to be able to tell them apart - especially here, where
    the likely cause is a `stack:` that does not say what they think it says.

    PORTAINER ANSWERS WHEN THE WORK IS DONE, here, in `stop` and in `start` (measured on 2.45.0, si#1444): when every container has
    stopped, for which a stack may give one minutes (`stop_grace_period:`; the kernel's own Nexus has two), or when those that others
    wait for are healthy. So it is waited for as long as for a deployment.
    """
    existing = find_stack(target)
    if existing is None:
        raise PortainerError(
            f"there is no stack named '{target.stack_name}' on endpoint {target.endpoint_id}, so nothing "
            f"was removed. This Portainer carries: {_names(target) or '(no stacks)'}")
    _request(target, "DELETE", f"/stacks/{existing['Id']}?endpointId={target.endpoint_id}", timeout=SETTLE_TIMEOUT_S)
    return f"stack {target.stack_name} removed"


def _names(target: PortainerTarget) -> str:
    stacks = _request(target, "GET", "/stacks")
    return ", ".join(sorted(str(s.get("Name")) for s in stacks)) if isinstance(stacks, list) else ""


def describe(target: PortainerTarget) -> str:
    """What is deployed under this name, as a sentence a person reads.

    An absent stack is an ANSWER here and not a refusal, which is the opposite of `remove` on purpose:
    asking what is deployed and being told "nothing" is a complete answer to the question that was asked.
    """
    existing = find_stack(target)
    if existing is None:
        return (f"{target.stack_name}: not deployed on endpoint {target.endpoint_id} "
                f"({target.url} carries: {_names(target) or 'no stacks'})")
    origin = existing.get("GitConfig") or {}
    where = f" from {_shown(str(origin.get('URL')))} ({origin.get('ReferenceName')})" if origin else ""
    return f"{target.stack_name}: stack {existing.get('Id')} on endpoint {target.endpoint_id}{where}"


# --- operating a deployed stack: stop, start, its version, a one-off command (si#922) ----------------
#
# MEASURED 2026-12-08 against portainer-ce 2.45.0 (by digest) on Docker 29.1, with a string-route stack of
# two services, a bind mount and a named volume - before a line of this was written:
#
#   - `POST /stacks/{id}/stop` answers 200 and the stack's `Status` becomes 2. ITS CONTAINERS ARE REMOVED
#     (compose `down`, not compose `stop`): `docker ps -a` lists none of them, and the project's network
#     is gone. The stack's definition, its stored `Env` and its named volumes stay.
#   - a second stop answers 400 "Stack is already inactive"; `POST /stacks/{id}/start` answers 200 with
#     `Status` 1 and the containers already up; a second start answers 409 "Stack is already active".
#   - `GET /stacks/{id}/file` answers `StackFileContent`, the document Portainer deployed.
#   - the compose PROJECT is the stack's name even when the document says `name:` - the containers carry
#     `com.docker.compose.project=<stack>` and a named volume `cache` is `<stack>_cache`.
#
# The first finding is why a one-off cannot copy a container of the service: on a stopped stack - exactly
# when a restore runs - there is none. It is built from the document Portainer holds, resolved against the
# values Portainer holds, which is what `docker compose run --no-deps` does with the same two inputs.

#: `Status` of a stack Portainer stopped (see the measurement above).
STATUS_INACTIVE = 2

#: The labels compose writes on a service's containers; how "is service X running" is asked.
_PROJECT_LABEL = "com.docker.compose.project"
_SERVICE_LABEL = "com.docker.compose.service"
_ONEOFF_LABEL = "com.docker.compose.oneoff"
#: The label a one-off this module starts carries, so a container left by a killed run can be found.
ONEOFF_LABEL = "simplon.oneoff"

#: Service keys whose effect a one-off cannot reproduce from the document alone: their content lives in
#: files beside the document in Portainer's checkout, which the API does not hand out.
_UNREPRODUCIBLE = ("env_file", "secrets", "configs")

#: How long a one-off may run by default, in seconds; a run past it is killed, removed and red.
RUN_TIMEOUT_S = 900.0


def _existing(target: PortainerTarget) -> dict:
    """The stack, or the refusal `remove` gives: an absent stack is not "nothing to do"."""
    stack = find_stack(target)
    if stack is None:
        raise PortainerError(
            f"there is no stack named '{target.stack_name}' on endpoint {target.endpoint_id}. This Portainer "
            f"carries: {_names(target) or '(no stacks)'}")
    return stack


def stop(target: PortainerTarget) -> str:
    """Stop the stack without removing it. Portainer removes its containers and keeps the rest.

    "Was already stopped" is its own outcome and says so; it is not "stopped", and it is not a failure.
    """
    stack = _existing(target)
    if stack.get("Status") == STATUS_INACTIVE:
        return f"stack {target.stack_name} was already stopped; nothing was changed"
    _request(target, "POST", f"/stacks/{stack['Id']}/stop?endpointId={target.endpoint_id}", timeout=SETTLE_TIMEOUT_S)
    after = find_stack(target)
    if after is None or after.get("Status") != STATUS_INACTIVE:
        raise PortainerError(
            f"Portainer accepted the stop of stack {target.stack_name}, and it reports status "
            f"{(after or {}).get('Status')!r} rather than stopped ({STATUS_INACTIVE})")
    return (f"stack {target.stack_name} stopped: its containers are removed, its definition, values and "
            f"volumes are kept")


def start(target: PortainerTarget) -> str:
    """Start a stopped stack again, and wait until Portainer says whether it came up."""
    stack = _existing(target)
    if stack.get("Status") == STATUS_UP:
        return f"stack {target.stack_name} was already running; nothing was changed"
    _request(target, "POST", f"/stacks/{stack['Id']}/start?endpointId={target.endpoint_id}", timeout=SETTLE_TIMEOUT_S)
    _settled(target, find_stack(target), "started")
    return f"stack {target.stack_name} started"


def stack_env(stack: dict) -> dict[str, str]:
    """The values of the stack as its containers have them: Portainer holds them as `written` made them.

    A few forms that a person wrote by hand before `written` quoted (si#1412) are read as stored and not as the container has them, until
    the next deployment writes them anew: `\\a`, `\\b`, `\\f`, `\\v` and `\\0nnn` in double quotes, `a #b` without quotes, and a quoted
    value with ` #c` after it."""
    pairs = stack.get("Env") or []
    return {str(pair["name"]): _read(str(pair.get("value") or "")) for pair in pairs
            if isinstance(pair, dict) and pair.get("name")} if isinstance(pairs, list) else {}


def running_version(stack: dict, stack_name: str) -> str:
    """The version the stack carries in `VERSION_VAR`, or a refusal that says why there is none.

    NO FALLBACK. A stack that is still deploying or whose last deployment failed names a version that is not
    the one its containers run, and a stack deployed without the variable names none: each is said, never
    replaced with a guess - a one-off started from a guessed image could migrate a database to a schema the
    service does not know.
    """
    _refuse_unsettled(stack, stack_name)
    version = stack_env(stack).get(VERSION_VAR, "").strip()
    if not version:
        raise PortainerError(
            f"stack {stack_name} carries no {VERSION_VAR}, so Portainer cannot say which version it runs. "
            f"It was not deployed by the kernel's `deploy:up`; deploy a version once and it can")
    return version


def _refuse_unsettled(stack: dict, stack_name: str) -> None:
    """Refuse a stack whose stored document and values are not what its containers run: one still
    deploying, or one whose last deployment failed."""
    status = stack.get("Status")
    if status == STATUS_DEPLOYING:
        raise PortainerError(
            f"stack {stack_name} is being deployed right now; which version it runs afterwards is not "
            f"settled yet. Wait until Portainer is done, then ask again")
    if status == STATUS_FAILED:
        raise PortainerError(
            f"the last deployment of stack {stack_name} failed, so the version it names is not the one "
            f"that runs: {_message(stack) or 'Portainer reports no reason'}")


def _docker_json(target: PortainerTarget, method: str, path: str, body: "dict | None" = None) -> object:
    """One Docker API call through Portainer's proxy, its JSON answer, and a sentence when it fails."""
    try:
        with _docker(target, method, path, None if body is None else json.dumps(body).encode()) as answer:
            payload = answer.read()
            return json.loads(payload) if payload else None
    except (OSError, http.client.HTTPException, ValueError) as error:
        raise PortainerError(f"Docker on endpoint {target.endpoint_id} answered {method} {path.split('?')[0]}: "
                             f"{_said(error)}") from error


def _containers(target: PortainerTarget, *, running: bool) -> "list[dict]":
    """The containers of the stack, only the `running` ones or all (one-offs of `compose run` excluded).

    An answer that could not be had RAISES: "could not tell" read as "nothing runs" would let a restore
    replace a database under a running service.
    """
    filters = json.dumps({"label": [f"{_PROJECT_LABEL}={target.stack_name}"], **({"status": ["running"]} if running else {})})
    listed = _docker_json(target, "GET", f"/containers/json?{'' if running else 'all=true&'}filters=" + urllib.parse.quote(filters))
    if not isinstance(listed, list):
        raise PortainerError(f"Docker on endpoint {target.endpoint_id} did not list the containers of "
                             f"stack {target.stack_name}, so whether a service runs cannot be told")
    return [one for one in listed if (one.get("Labels") or {}).get(_ONEOFF_LABEL, "False") != "True"]


def running_services(target: PortainerTarget) -> set[str]:
    """The services of the stack that have a running container now."""
    return {str(labels[_SERVICE_LABEL]) for labels in (one.get("Labels") or {} for one in _containers(target, running=True))
            if labels.get(_SERVICE_LABEL)}


def _container_ids(target: PortainerTarget) -> "frozenset[str] | None":
    """The ids of all containers of the stack, running or not, or None when they could not be read. Docker gives an id when it makes
    a container, so one that ends or restarts keeps it, and a deployment that replaces one shows."""
    try:
        return frozenset(str(one["Id"]) for one in _containers(target, running=False))
    except PortainerError:
        return None


def _untouched(target: PortainerTarget, before: "frozenset[str] | None") -> bool:
    """Whether a request that Portainer refused left the stack as it was: it says what the stack is and not that it deploys, and it
    has the containers of `before`. What could not be read is no proof."""
    try:
        status = (find_stack(target) or {}).get("Status")
    except PortainerError:
        return False
    return status in (STATUS_UP, STATUS_FAILED) and before is not None and _container_ids(target) == before


def _server_version(target: PortainerTarget) -> str:
    """Portainer and its version, for a message."""
    try:
        said = _request(target, "GET", "/system/status")
    except PortainerError:
        said = None
    return f"Portainer {said['Version']}" if isinstance(said, dict) and said.get("Version") else "Portainer (its version could not be read)"


def stack_services(content: object) -> "set[str]":
    """The service names of the deployed document `GET /stacks/{id}/file` answered with."""
    document = content.get("StackFileContent") if isinstance(content, dict) else None
    if not isinstance(document, str):
        raise PortainerError("Portainer did not hand out the stack's document")
    parsed = yaml.safe_load(document) or {}
    services = parsed.get("services") if isinstance(parsed, dict) else None
    return {str(name) for name in services} if isinstance(services, dict) else set()


def _interpolated(text: str, values: "Mapping[str, str]", where: str) -> str:
    """`text` with compose's variables replaced from `values`, the way compose replaces them.

    `${X:?msg}`/`${X?msg}` with no value refuse, as compose does; an unset `${X}` is empty, as compose
    makes it. A form this does not read (`${X:+alt}`) is refused rather than half-read.
    """
    def one(match: "re.Match[str]") -> str:
        if match.group("dollar"):
            return "$"
        name = match.group("braced") or match.group("bare")
        op, default = match.group("op") or "", match.group("default") or ""
        present, value = name in values, values.get(name, "")
        if not op and default:
            raise PortainerError(f"{where}: `{match.group(0)}` is a compose interpolation this run does not "
                                 f"read")
        if op == ":-":
            return value if value else _interpolated(default, values, where)
        if op == "-":
            return value if present else _interpolated(default, values, where)
        if (op == ":?" and not value) or (op == "?" and not present):
            raise PortainerError(f"{where}: the stack carries no value for {name}: {default}")
        return value
    return _VARIABLE.sub(one, text)


def _resolved_tree(node: object, values: "Mapping[str, str]", where: str) -> object:
    if isinstance(node, str):
        return _interpolated(node, values, where)
    if isinstance(node, list):
        return [_resolved_tree(item, values, where) for item in node]
    if isinstance(node, dict):
        return {key: _resolved_tree(item, values, where) for key, item in node.items()}
    return node


def _volume_name(name: str, declared: "Mapping[str, object]", project: str) -> str:
    """The Docker volume a service's `name:/path` means: the declared `name:`, an external one as written,
    else `<project>_<name>` (measured: the project is the stack's name)."""
    entry = declared.get(name)
    entry = entry if isinstance(entry, dict) else {}
    if entry.get("name"):
        return str(entry["name"])
    return name if entry.get("external") else f"{project}_{name}"


def _mount(volume: object, declared: "Mapping[str, object]", project: str, where: str) -> "dict | None":
    """One `volumes:` entry of the service as a Docker `Mounts` entry, or None for an anonymous volume."""
    if isinstance(volume, str):
        parts = volume.split(":")
        if len(parts) == 1:
            return None
        source, target, mode = parts[0], parts[1], (parts[2] if len(parts) > 2 else "")
        kind = "bind" if source.startswith(("/", ".", "~")) else "volume"
        read_only = "ro" in mode.split(",")
    elif isinstance(volume, dict):
        kind, source, target = str(volume.get("type", "volume")), str(volume.get("source") or ""), \
            str(volume.get("target") or "")
        read_only = bool(volume.get("read_only"))
        if kind == "tmpfs":
            return {"Type": "tmpfs", "Target": target}
        if kind == "volume" and not source:
            return None
    else:
        raise PortainerError(f"{where}: a `volumes:` entry reads as {volume!r}")
    if kind not in ("bind", "volume"):
        raise PortainerError(f"{where}: a `{kind}` mount is not one this run reproduces")
    if kind == "bind" and not source.startswith("/"):
        raise PortainerError(
            f"{where}: `{source}` is relative to Portainer's own checkout of the document, which the "
            f"one-off cannot reach; write the source as an absolute path on the carrier")
    if kind == "volume":
        source = _volume_name(source, declared, project)
    return {"Type": kind, "Source": source, "Target": target, "ReadOnly": read_only}


def one_off_container(document: str, values: "Mapping[str, str]", service: str, project: str) -> dict:
    """The Docker `containers/create` body of a one-off in `service`: its image, environment, mounts, user,
    working directory and entrypoint, resolved from the deployed `document` against the stack's `values`.

    THE SHAPE OF `docker compose run --rm --no-deps <service>`, and only the part of it a one-off needs: no
    ports, no networks, no restart policy, no dependency started. A key whose effect lives in a file beside
    the document (`env_file:`, `secrets:`, `configs:`) is refused by name, because a run without it would
    run with less than the service has and could not say so.
    """
    where = f"service '{service}' of stack {project}"
    parsed = yaml.safe_load(document) or {}
    services = parsed.get("services") if isinstance(parsed, dict) else None
    services = services if isinstance(services, dict) else {}
    if service not in services or not isinstance(services[service], dict):
        raise PortainerError(f"stack {project} has no service '{service}'; its document declares: "
                             f"{', '.join(sorted(map(str, services))) or '(none)'}")
    spec = _resolved_tree(services[service], values, where)
    assert isinstance(spec, dict)
    declared = _resolved_tree(parsed.get("volumes") or {}, values, where)
    declared = declared if isinstance(declared, dict) else {}
    unreproducible = [key for key in _UNREPRODUCIBLE if key in spec]
    if unreproducible:
        raise PortainerError(
            f"{where} declares {', '.join(f'`{key}:`' for key in unreproducible)}, whose content lives beside "
            f"the document in Portainer's checkout; a one-off would run without it")
    image = spec.get("image")
    if not isinstance(image, str) or not image:
        raise PortainerError(f"{where} names no `image:`, so there is nothing deployed to run")
    environment = spec.get("environment") or {}
    if isinstance(environment, dict):
        pairs = [f"{key}={'' if value is None else value}" for key, value in environment.items()
                 if value is not None]
    else:
        pairs = [str(item) for item in environment if "=" in str(item)]
    mounts = [mount for volume in spec.get("volumes") or []
              if (mount := _mount(volume, declared, project, where)) is not None]
    body: dict = {"Image": image, "Env": pairs, "HostConfig": {"Mounts": mounts},
                  "Labels": {ONEOFF_LABEL: f"{project}/{service}"},
                  "AttachStdout": True, "AttachStderr": True, "Tty": False}
    if spec.get("user") is not None:
        body["User"] = str(spec["user"])
    if spec.get("working_dir"):
        body["WorkingDir"] = str(spec["working_dir"])
    if spec.get("entrypoint") is not None:
        entrypoint = spec["entrypoint"]
        body["Entrypoint"] = [str(part) for part in entrypoint] if isinstance(entrypoint, list) \
            else ["/bin/sh", "-c", str(entrypoint)]
    return body


def _ensure_volumes(target: PortainerTarget, body: dict, service: str) -> None:
    """Every named volume the one-off mounts is THERE. Docker creates a missing one, empty, without a
    word - and a backup of an empty volume reports a snapshot written."""
    for mount in body["HostConfig"]["Mounts"]:
        if mount["Type"] != "volume":
            continue
        try:
            with _docker(target, "GET", f"/volumes/{mount['Source']}"):
                pass
        except urllib.error.HTTPError as error:
            if error.code == 404:
                raise PortainerError(
                    f"service '{service}' mounts the volume {mount['Source']} and the carrier has none of that "
                    f"name; Docker would create it empty, so the one-off is not started") from error
            raise PortainerError(f"could not tell whether volume {mount['Source']} exists: "
                                 f"{_said(error)}") from error
        except OSError as error:
            raise PortainerError(f"could not tell whether volume {mount['Source']} exists: "
                                 f"{_said(error)}") from error


def _ensure_image(target: PortainerTarget, image: str) -> None:
    """The image is on the carrier, pulled through Portainer when it is not (a stopped stack keeps it)."""
    try:
        with _docker(target, "GET", f"/images/{image}/json"):
            return
    except urllib.error.HTTPError as error:
        if error.code != 404:
            raise PortainerError(f"could not tell whether {image} is on the carrier: {_said(error)}") from error
    except OSError as error:
        raise PortainerError(f"could not tell whether {image} is on the carrier: {_said(error)}") from error
    name, _, digest = image.partition("@")
    repository, tag = (name, digest) if digest else (name.rsplit(":", 1) if ":" in name.rsplit("/", 1)[-1]
                                                       else (name, "latest"))
    query = urllib.parse.urlencode({"fromImage": repository, "tag": tag})
    try:
        with _docker(target, "POST", f"/images/create?{query}", b"") as answer:
            said = [json.loads(line) for line in answer.read().splitlines() if line.strip()]
    except (urllib.error.HTTPError, OSError) as error:
        raise PortainerError(f"could not pull {image} on the carrier: {_said(error)}") from error
    failed = next((entry.get("error") for entry in said if isinstance(entry, dict) and entry.get("error")), None)
    if failed:
        raise PortainerError(f"could not pull {image} on the carrier: {failed}")


def _demuxed(raw: bytes) -> str:
    """The text of a non-TTY container's log stream: Docker frames it in 8-byte headers per chunk."""
    out = bytearray()
    while len(raw) >= 8:
        size = int.from_bytes(raw[4:8], "big")
        out += raw[8:8 + size]
        raw = raw[8 + size:]
    return out.decode(errors="replace")


def run_inside(target: PortainerTarget, container: str, argv: "list[str]") -> "tuple[int, str]":
    """Run one command inside a running container: its exit code and what it said on either stream."""
    made = _docker_json(target, "POST", f"/containers/{container}/exec",
                        {"AttachStdout": True, "AttachStderr": True, "Cmd": argv})
    ident = str(made["Id"]) if isinstance(made, dict) else ""
    try:
        with _docker(target, "POST", f"/exec/{ident}/start", b'{"Detach": false, "Tty": false}') as answer:
            said = _demuxed(answer.read())
    except (urllib.error.HTTPError, OSError) as error:
        raise PortainerError(f"{argv[0]} could not be run in container {container[:12]}: {_said(error)}") from error
    ended = _docker_json(target, "GET", f"/exec/{ident}/json")
    code = ended.get("ExitCode") if isinstance(ended, dict) else None
    if not isinstance(code, int):
        raise PortainerError(f"{argv[0]} was started in container {container[:12]}, and Docker does not say how it ended")
    return code, said


def run_detached(target: PortainerTarget, container: str, argv: "list[str]", seconds: float) -> int:
    """Run one command inside a running container that may be silent for longer than one request lasts: its exit code. What
    it says is lost. A question that gets no answer is asked again, since the command goes on without it."""
    made = _docker_json(target, "POST", f"/containers/{container}/exec", {"Cmd": argv})
    ident = str(made["Id"]) if isinstance(made, dict) else ""
    _docker_json(target, "POST", f"/exec/{ident}/start", {"Detach": True, "Tty": False})
    deadline = time.monotonic() + seconds
    while True:
        try:
            now = _docker_json(target, "GET", f"/exec/{ident}/json")
        except PortainerError:
            now = None
        if isinstance(now, dict) and now.get("Running") is False and isinstance(now.get("ExitCode"), int):
            return int(now["ExitCode"])
        if time.monotonic() >= deadline:
            raise PortainerError(f"{argv[0]} in container {container[:12]} did not end within {seconds:.0f} s")
        time.sleep(_POLL_S)


def write_inside(target: PortainerTarget, container: str, directory: str, name: str, text: str, *, mode: int = 0o644,
                 owner: int = 0) -> None:
    """Put one file into a directory of a container. Portainer loses its connection to Docker now and then and answers 500 (seen
    twice in CI, not reproduced in 6400 writes). The whole file is written each time, so it is written again, twice at most."""
    packed = io.BytesIO()
    with tarfile.open(fileobj=packed, mode="w") as archive:
        entry = tarfile.TarInfo(name)
        entry.size, entry.mode, entry.uid, entry.gid = len(text.encode()), mode, owner, owner
        archive.addfile(entry, io.BytesIO(text.encode()))
    for more in (2, 1, 0):
        try:
            with _docker(target, "PUT", f"/containers/{container}/archive?path={directory}", packed.getvalue(),
                         "application/x-tar") as answer:
                answer.read()
            return
        except (urllib.error.HTTPError, OSError) as error:
            if not more or not isinstance(error, urllib.error.HTTPError) or error.code < 500:
                raise PortainerError(f"{directory}/{name} could not be written: {_said(error)}") from error
        time.sleep(_POLL_S)


def stack_text(target: PortainerTarget) -> "str | None":
    """The compose document the stack was made from, or None when there is no such stack."""
    stack = find_stack(target)
    if stack is None:
        return None
    content = _request(target, "GET", f"/stacks/{stack['Id']}/file")
    return str(content.get("StackFileContent") or "") if isinstance(content, dict) else ""


def stack_instance(target: PortainerTarget, secret: "Iterable[str]" = ()) -> instancerecord.Found:
    """What the stack runs: its record, and its containers, stopped ones too and one-offs not (si#1015).

    A stack that is still deploying, or whose last deployment failed, holds the variables of a deployment its
    containers are not, so its record is left out and the note says why. The values the stack holds for the `secret`
    names are registered, so a log that prints one is masked."""
    stack = find_stack(target)
    if stack is None:
        return instancerecord.Found((), note=f"no stack named {target.stack_name}")
    instancerecord.hide(stack_env(stack), secret)
    filters = json.dumps({"label": [f"{_PROJECT_LABEL}={target.stack_name}"]})
    listed = _docker_json(target, "GET", "/containers/json?all=1&filters=" + urllib.parse.quote(filters))
    if not isinstance(listed, list):
        raise PortainerError(f"Docker on endpoint {target.endpoint_id} did not list the containers of "
                             f"stack {target.stack_name}")
    containers = tuple(
        instancerecord.Container(id=str(one["Id"]), name=str((one.get("Names") or [one["Id"]])[0]).lstrip("/"),
                                 state=str(one.get("Status") or one.get("State") or ""))
        for one in listed if (one.get("Labels") or {}).get(_ONEOFF_LABEL, "False") != "True")
    record, note, settled = None, "", True
    try:
        _refuse_unsettled(stack, target.stack_name)
        record = instancerecord.from_variables(stack_env(stack))
    except PortainerError as unsettled:
        note, settled = str(unsettled), False
    if stack.get("Status") == STATUS_INACTIVE:
        note = f"stack {target.stack_name} is stopped"
    return instancerecord.Found(containers, record, note, lambda container: _container_log(target, container.id, secret),
                                settled=settled)


def held(target: PortainerTarget) -> "instancerecord.Held | None":
    """Whose the stack `target` names is, None where there is none (si#1149). Its last deployment may have failed: the
    variables say who tried."""
    stack = find_stack(target)
    if stack is None:
        return None
    variables = stack_env(stack)
    return instancerecord.Held(f"stack {target.stack_name}", instancerecord.from_variables(variables),
                               VERSION_VAR in variables)


def _container_log(target: PortainerTarget, container: str, secret: "Iterable[str]" = ()) -> str:
    """A container's whole log through Portainer. Docker frames the stream only where there is no terminal.

    The container's own values for the `secret` names are registered beside the stack's: after a deployment that failed
    it still runs, and prints, the value from before, which the stack no longer holds."""
    seen = _docker_json(target, "GET", f"/containers/{container}/json")
    config = seen.get("Config") if isinstance(seen, dict) else None
    if not isinstance(config, dict):
        raise PortainerError(f"Docker did not describe container {container[:12]}")
    instancerecord.hide(instancerecord.environment(config), secret)
    try:
        with _docker(target, "GET", f"/containers/{container}/logs?stdout=1&stderr=1&timestamps=1") as answer:
            raw = answer.read()
    except (urllib.error.HTTPError, OSError) as error:
        raise PortainerError(_said(error)) from error
    return raw.decode(errors="replace") if config.get("Tty") else _demuxed(raw)


def run_once(target: PortainerTarget, service: str, argv: "list[str]", *, cwd: str = "",
             timeout: float = RUN_TIMEOUT_S, write: "Callable[[str], object]" = print,
             now: "Callable[[], float]" = time.monotonic,
             sleep: "Callable[[float], None]" = time.sleep) -> int:
    """Run `argv` once in a new container of `service`, with the image, environment and mounts the stack
    gives it, and remove the container afterwards whatever happened. Returns the command's exit code.

    The output is written when the command has ended, in one piece; a run past `timeout` is killed, its
    output written, and it is red with a sentence saying it ran out of time rather than that it failed.
    """
    stack = _existing(target)
    _refuse_unsettled(stack, target.stack_name)
    version = stack_env(stack).get(VERSION_VAR) or f"no {VERSION_VAR}"
    content = _request(target, "GET", f"/stacks/{stack['Id']}/file?endpointId={target.endpoint_id}")
    document = content.get("StackFileContent") if isinstance(content, dict) else None
    if not isinstance(document, str):
        raise PortainerError(f"Portainer did not hand out the document of stack {target.stack_name}")
    body = one_off_container(document, stack_env(stack), service, target.stack_name)
    body["Cmd"] = list(argv)
    if cwd:
        body["WorkingDir"] = cwd
    _ensure_volumes(target, body, service)
    _ensure_image(target, body["Image"])
    from simplon.kernel import log

    log.info(f"{target.stack_name} ({version}): running `{' '.join(argv)}` once in a new {service} container "
             f"off {body['Image']}")
    created = _docker_json(target, "POST", "/containers/create", body)
    container = str((created or {}).get("Id", "")) if isinstance(created, dict) else ""
    if not container:
        raise PortainerError(f"Docker did not say which container it created for the one-off in {service}")
    try:
        _docker_json(target, "POST", f"/containers/{container}/start")
        deadline = now() + timeout
        while True:
            state = (_docker_json(target, "GET", f"/containers/{container}/json") or {})
            state = state.get("State") or {} if isinstance(state, dict) else {}
            if not state.get("Running"):
                break
            if now() >= deadline:
                _docker_json(target, "POST", f"/containers/{container}/kill")
                with _docker(target, "GET", f"/containers/{container}/logs?stdout=1&stderr=1") as answer:
                    write(_demuxed(answer.read()))
                raise PortainerError(f"the one-off in {service} ran past {timeout:.0f}s and was killed; "
                                     f"what it wrote is above")
            sleep(_POLL_S / 2)
        with _docker(target, "GET", f"/containers/{container}/logs?stdout=1&stderr=1") as answer:
            text = _demuxed(answer.read())
        if text:
            write(text.rstrip("\n"))
        return int(state.get("ExitCode", 1))
    finally:
        try:
            with _docker(target, "DELETE", f"/containers/{container}?force=1"):
                pass
        except (urllib.error.HTTPError, OSError) as error:
            log.warn(f"the one-off container {container[:12]} could not be removed: {_said(error)}; it carries "
                     f"the label {ONEOFF_LABEL}")


# --- the backend the kernel ships (si#5 slice 3) -----------------------------------------------------

class PortainerBackend:
    """`backend: portainer` - a deployment the kernel itself can drive, with no product code at all.

    WHY THE KERNEL SHIPS THIS ONE AND NAMES NO OTHER. `simplon.adapters.backend` is the seam and stays what it is:
    a product registers an implementation per backend tag and nothing in that module names a backend. This
    class is not a hole in that design, it is the first thing the seam carries by default (owner decision,
    2026-09-15: "Backend im Kernel"). The reason is that the chain underneath it is already the kernel's:
    `deploy carrier` builds the Portainer, `carriers:` describes it, and `environments:` points at it. A
    product that had to write this class would be writing the far end of a pipe the kernel owns both ends
    of. A product that wants a DIFFERENT portainer backend still registers one and wins - see
    `tasks.deploy._backends`.

    WHAT IT PASSES TO THE DEPLOYMENT is `VERSION_VAR` plus whatever the environment's `required:` names,
    read out of the environment the command runs in. It carries NO COUNT of a consumer's variables here,
    and the omission is deliberate: this docstring used to say "~40, three of them secrets", taken off
    another repository's compose document on a day. The number was wrong within two days - a search for
    `[A-Z_]*` had stopped at a digit and missed four names - and nothing here could have noticed, because
    the truth lives in a repository this module cannot see. `surface.py` records the same lesson at
    length: a fact about somebody else's repository, copied into a comment, is a second source with no
    comparison. The ticket is biz-cockpit#263; read the count there, where it is measurable.
    """

    name = BACKEND

    def deploy(self, env: "Environment", version: "Version") -> int:
        from simplon.kernel import log
        from simplon.kernel.steps import Phase, run_phases

        target, repository = _target_for(env)
        if version.builds:
            raise ValueError(
                f"environment '{env.name}' is deployed by Portainer, which "
                + (f"clones {_shown(repository.url)} itself" if repository else "pulls its images itself")
                + f" - so there is nothing on this machine for it to deploy. Publish the version and "
                f"deploy that")
        values = {**stack_values(env), **instancerecord.current(env, version).variables()}
        document = "" if repository else sent_document(env)
        credential = _clone_credential(repository, env) if repository else None

        def directories() -> None:
            check_directories(target, env, create=not _built_by_kernel(env), values=values)

        touched = ended = False
        stopped_with: object = None

        def end(status: object) -> None:
            nonlocal ended, stopped_with
            ended, stopped_with = status in (STATUS_UP, STATUS_FAILED), status

        def sends() -> None:
            nonlocal touched
            touched = True

        def sent() -> str:
            if repository:
                log.info(f"{env.stack} <- {_shown(repository.url)} ({repository.ref}), {repository.compose}")
                return deploy_from_repository(target, repository, credential, env_vars=values, sends=sends, ended=end)
            log.info(f"{env.stack} <- {env.compose}, sent as text")
            message = deploy(target, document, values, sends=sends)
            _names_no_repository(target, _settled(target, find_stack(target), "sent", ended=end))
            return message

        def stack() -> None:
            nonlocal ended
            login = route.login if route is not None else None
            before = _container_ids(target) if login is not None else None
            try:
                message = sent()
            except Refused:
                ended = login is not None and _untouched(target, before)
                raise
            if login is not None and not ended:
                unproven = (f"{_server_version(target)} reports status {stopped_with!r} for stack {env.stack}, which is neither up "
                            f"({STATUS_UP}) nor failed ({STATUS_FAILED}), so this run cannot say that the version before is gone")
                if not login.may_be_off:
                    raise PortainerError(f"{unproven}, and {route.host if route else ''} needs that for its `login:`")
                log.warn(unproven)
            log.ok(f"{message}, {len(values)} value(s) incl. {VERSION_VAR}={version.tag}")
            _say_what_ended(target, env.name)
            check_stack_access(target, env)

        from simplon.adapters import carrierproxy

        proxy, route = _proxy_for(env, target), carrierproxy.of(env)

        def named() -> None:
            assert proxy is not None
            if route is None:
                try:
                    freed = carrierproxy.withdraw(proxy, context.current().name, env.name)
                except carrierproxy.NoProxy:
                    freed = ""
                log.ok(f"{freed} no longer leads to {env.name}" if freed else f"{env.name} has no name on this carrier")
                return
            carrierproxy.closed(target, route)
            carrierproxy.register(proxy, route)
            if not route.networks:
                log.warn(f"{route.host} names no `networks:`, so every client that reaches the carrier reaches it")
            log.ok(route.said())

        def closed_first() -> None:
            assert proxy is not None and route is not None
            if carrierproxy.tighten(proxy, route):
                log.info(f"{route.host}: what the manifest does not let in is kept out from now on")

        before = [Phase("name", lambda: carrierproxy.check(proxy, route), f"The name {route.host} is free on the carrier")
                  ] if proxy is not None and route is not None else []
        after = [Phase("route", named, "The proxy knows the environment's name")] if proxy is not None else []
        # si#782, si#808 - the carrier is only asked about when there is something to check
        phases = [Phase("directories", directories, "The directories the stack mounts are on the carrier")
                  ] if env.directories else []
        tight = [Phase("close", closed_first, "Nobody gets in meanwhile whom the manifest would not let in")
                 ] if proxy is not None and route is not None else []
        rc = 1
        try:
            rc = run_phases("deploy:up", [
                *before, *phases,
                Phase("registry", lambda: check_registry_access(target, repository, values, document),
                      "Portainer may pull the stack's images"),
                *tight, Phase("stack", stack, f"Portainer brings {env.stack} up from {'its repository' if repository else env.compose}"), *after])
        finally:
            if rc != 0 and proxy is not None and route is not None:
                log.error(f"what the name does now: {carrierproxy.after_red(proxy, route, touched=touched, ended=ended)}")
        return rc

    def destroy(self, env: "Environment") -> int:
        from simplon.adapters import carrierproxy
        from simplon.kernel import log

        target, _ = _target_for(env)
        proxy = _proxy_for(env, target)

        def free() -> None:
            if proxy is None:
                return
            try:
                freed = carrierproxy.withdraw(proxy, context.current().name, env.name)
            except carrierproxy.NoProxy as error:
                if env.proxy is not None:
                    log.warn(f"the name {env.proxy.host} could not be freed: {error}. If it was registered, its route is "
                             f"kept and leads to port {env.proxy.port} again after the next `deploy:carrier`; run "
                             f"`deploy:down` once more after that")
                return
            if freed:
                log.ok(f"the name {freed} is free")

        if proxy is not None and find_stack(target) is None:
            free()  # left by a run that removed the stack and stopped before this; `remove` still refuses below
        log.ok(remove(target))
        free()
        return 0

    def status(self, env: "Environment") -> str:
        from simplon.adapters import carrierproxy

        target, _ = _target_for(env)
        proxy, route = _proxy_for(env, target), carrierproxy.of(env)
        return describe(target) + (f"\n{carrierproxy.state(proxy, route)}" if proxy is not None and route is not None else "")

    def held(self, env: "Environment") -> "instancerecord.Held | None":
        """Whose the stack is that lies under this environment's name now (si#1149)."""
        return held(_target_for(env)[0])

    def instance(self, env: "Environment") -> instancerecord.Found:
        """The stack's containers, and the record its variables hold (si#1015)."""
        target, _ = _target_for(env)
        return stack_instance(target, env.secret)


def check_stack_access(target: PortainerTarget, env: "Environment") -> None:
    """Warn, once, when the stack's environment can be read by more than Portainer's administrators (si#840).

    PORTAINER KEEPS THE STACK'S ENVIRONMENT IN CLEAR, by design (biz-cockpit#263): `GET /api/stacks` hands
    it back, and `stack.env` and `portainer.db` hold it on the carrier. Measured on si#840 against
    Portainer CE 2.45.0: a stack created with the admin's API key is `AdministratorsOnly`, a standard user
    is denied it even with access to the endpoint, and once its resource control is made public that user
    reads every value. Marco accepted the store on `docker inspect`'s terms (3b): an administrator holds
    the endpoint's docker socket, so is root-equivalent on the carrier anyway. This says when those terms
    no longer hold - one GET and one line, refusing nothing.

    ONLY WHEN `secret:` NAMES SOMETHING: a stack of plain values opened to a team is nobody's leak.

    THREE OUTCOMES, never two: administrators-only is silent, opened is a warning that says to whom, and a
    GET that could not answer says it could not tell - it is not read as "fine"."""
    warn_of_readers(target, env.secret)


def warn_of_readers(target: PortainerTarget, names: "Iterable[str]") -> None:
    """`check_stack_access` for the values with these names."""
    from simplon.kernel import log

    if not names:
        return
    held = f"the value(s) of {', '.join(names)}"
    try:
        stack = find_stack(target)
    except PortainerError as error:
        log.warn(f"stack access: could not tell who can read stack {target.stack_name}'s environment, which "
                 f"holds {held}: {error}")
        return
    control = (stack or {}).get("ResourceControl")
    if not isinstance(control, dict):
        why = "it was not found" if stack is None else "Portainer reported no resource control for it"
        log.warn(f"stack access: could not tell who can read stack {target.stack_name}'s environment, which "
                 f"holds {held}: {why}")
        return
    if control.get("AdministratorsOnly") and not control.get("Public"):
        return
    readers = (["every Portainer user (the stack is public)"] if control.get("Public") else []) + [
        f"{len(control.get(key) or [])} {kind}(s)" for key, kind in
        (("UserAccesses", "user"), ("TeamAccesses", "team")) if control.get(key)]
    log.warn(f"stack access: stack {target.stack_name} on {target.url} is not administrators-only - "
             f"{', '.join(readers) or 'more than the administrators'} can read its environment, which "
             f"holds {held} in clear. Set its ownership back to administrators in Portainer; a reader "
             f"who is not root-equivalent on the carrier reopens si#840")


def stack_values(env: "Environment", environ: "Mapping[str, str] | None" = None) -> dict[str, str]:
    """The values this deployment is given, read out of the environment the command runs in.

    WHY THE COMMAND'S OWN ENVIRONMENT AND NOT PORTAINER'S STORED COPY (biz-cockpit#263, their answer):
    Portainer stores the stack's environment either way. The question is only whether its copy is an IMAGE
    that every deployment refreshes, or an ORIGINAL that nobody refreshes. Two sets of values, one in a
    repository and one maintained by hand in a web interface, are two masters of one thing - and once they
    drift the instance runs on values that are written down nowhere. So every deployment sends them again.

    AN EMPTY `required:` VALUE IS A FAILURE AND NOT A DEFAULT, and the consumer asked for this
    specifically, with the case that makes it worth the refusal. Their compose document writes
    `${COCKPIT_DATA_DIR:-${HOME}/.biz-cockpit}:/data`. If that variable does not arrive, compose does not
    fail - it falls back, and the bind mount lands in the CARRIER's `/root/.biz-cockpit` instead of
    `/srv/biz-cockpit/prod`. The container writes happily, the deployment looks green, and the database is
    outside everything `backup` knows about. An instance that runs and is not backed up is exactly this
    repository's recurring defect: green because nobody looks.

    AN ABSENT `optional:` VALUE IS NOT THE SAME THING AND MUST NOT BE MADE ONE. The same product writes
    `${SMALLINVOICE_CLIENT_SECRET:-}`, where empty is a STATEMENT - the integration is not connected, the
    composition root does not wire the port, and the route answers 409 with a reason. So an optional name
    with no value is left out of the payload entirely rather than sent as an empty string.

    THE CONDITION UNDER WHICH THAT CHOICE BECOMES VISIBLE IS WORTH NAMING, because it is this
    repository's own seam question - what meaning does a value carry on the far side that it did not carry
    on this side? Absent and `""` are the same to a consumer whose setting is a `str` defaulting to empty
    and whose decisions are truth tests. They stop being the same the moment a setting distinguishes "not
    said" from "explicitly empty" - a `None` beside a `""` - and that pattern is in deliberate use
    elsewhere in this family for exactly that distinction. Leaving the name out keeps the far side's
    two meanings two, where sending `""` would collapse them into one and nobody would have written down
    which.

    ALL OF THEM AT ONCE. An operator repairing eight variables one run at a time is being made to do the
    kernel's work; the refusal names every missing one.
    """
    from simplon.kernel import secrets

    source = os.environ if environ is None else environ

    def value(name: str) -> str:
        if name in env.secret:
            return secrets.read(name, source).strip()
        return (source.get(name) or "").strip()

    missing = [name for name in env.required if not value(name)]
    if missing:
        raise context.TaskRefused(
            f"environment '{env.name}' requires {len(env.required)} value(s) and "
            f"{len(missing)} of them {'is' if len(missing) == 1 else 'are'} not set: "
            f"{', '.join(missing)}. They are exported where the deploy command runs; a value that is "
            f"missing would let the deployed document fall back to its own default, which is how an "
            f"instance ends up running somewhere nobody is looking")
    return {name: value(name)
            for name in (*env.required, *env.optional) if value(name)}


def variables_read(env: "Environment", carriers: "Mapping[str, Carrier]", *,
                   deploying: bool) -> tuple[str, ...]:
    """Every variable NAME a deploy (`deploying`) or a destroy of `env` reads out of the environment the
    command runs in, derived from the manifest - the names the launcher has to forward for it (si#810).
    They are `variable_roles`' names: a reader that gains a name says in the same edit whether it is secret
    (si#833)."""
    return tuple(variable_roles(env, carriers, deploying=deploying))


def estate_roles(url_from: str) -> "dict[str, str]":
    """The two further names a carrier with `from_estate:` is read from, both plain (si#1149)."""
    from simplon.kernel import secrets

    return {url_from + ENDPOINT_SUFFIX: secrets.PLAIN, url_from + INSECURE_SUFFIX: secrets.PLAIN}


def target_roles(url_from: str) -> "dict[str, str]":
    """`target_variables`, each with its role (si#833): the address is plain, the API token is secret."""
    from simplon.kernel import secrets

    url_var, token_var = target_variables(url_from)
    return {url_var: secrets.PLAIN, token_var: secrets.SECRET}


def variable_roles(env: "Environment", carriers: "Mapping[str, Carrier]", *,
                   deploying: bool) -> "dict[str, str]":
    """Every variable NAME a deploy (`deploying`) or a destroy of `env` reads, each with its role (si#810,
    si#833).

    ONE ANSWER PER READER BELOW, each from the reader's own spelling, so a reader that gains a name gains
    it here by the same edit: `from_carrier` (`target_roles`), `_ensure_registry` (`registry_prefix`
    through `credentials.variable_roles`), `_clone_credential` (`credentials.variable_roles` of
    `credential_from:`) and `stack_values` (`required:` and `optional:`, plain unless the environment lists
    them under `secret:`). A destroy only finds the stack, so it reads the target and nothing else.

    NOT HERE, ON PURPOSE: `PORTAINER_URL`/`PORTAINER_TOKEN` as the fallback `from_env` reads when the
    prefixed names are unset, `PORTAINER_ENDPOINT_ID` and `PORTAINER_STACK`. No manifest names them, so
    nothing derives them; a carrier writing `url_from: PORTAINER` gets the first two by derivation anyway.
    """
    from simplon.adapters import credentials
    from simplon.kernel import secrets

    roles: dict[str, str] = {}
    carrier = carriers.get(env.carrier) if env.carrier else None
    if carrier is not None and carrier.portainer is not None:
        url_from = carrier.portainer.url_from
        roles.update(target_roles(url_from))
        if carrier.portainer.from_estate:
            roles.update(estate_roles(url_from))
        if deploying:
            roles.update(credentials.variable_roles(registry_prefix(url_from)))
    if deploying:
        if env.repository is not None and env.repository.credential_from:
            roles.update(credentials.variable_roles(env.repository.credential_from))
        for name in (*env.required, *env.optional):
            roles.setdefault(name, secrets.SECRET if name in env.secret else secrets.PLAIN)
    return roles


def may_be_unset(env: "Environment", carriers: "Mapping[str, Carrier]") -> set[str]:
    """The names of `variable_roles` this Portainer is reached without (si#1469): the login its registry entry is made
    from, which only a private image without an entry asks for (`_ensure_registry`), and whether the certificate goes
    unchecked, which an estate need not say (`_said_by_the_estate`)."""
    from simplon.adapters import credentials

    carrier = carriers.get(env.carrier) if env.carrier else None
    if carrier is None or carrier.portainer is None:
        return set()
    prefix = carrier.portainer.url_from
    return {*credentials.variables(registry_prefix(prefix)), prefix + INSECURE_SUFFIX}


def _target_for(env: "Environment") -> "tuple[PortainerTarget, Repository | None]":
    """The carrier and the repository this environment names, resolved against the manifest; no repository for one that
    names a `compose:` the kernel sends itself (si#1149).

    Each of the three refusals names the key that is missing, because an environment is half a chain until
    all three are there and "portainer backend failed" would send the reader through the whole file.
    """
    from simplon.model import carrierspec
    from simplon.manifest import context  # was local for a leaf; si#808: `docker` loads it at import

    if not env.carrier:
        raise ValueError(
            f"environment '{env.name}' has `backend: {BACKEND}` and no `carrier:`, so nothing says which "
            f"Portainer it is deployed to")
    if not env.stack:
        raise ValueError(
            f"environment '{env.name}' names a carrier and no `stack:`, so nothing says what the "
            f"deployment is called on it")
    if env.repository is None and not env.compose:
        raise ValueError(
            f"environment '{env.name}' names no `repository:` and no `compose:`, so nothing says what is deployed. "
            f"`compose:` is the compose file below the product root, which the kernel sends to Portainer; "
            f"`repository:` is one Portainer clones, with a `url:`, and a `compose:` when the document is not at "
            f"the repository root")
    from simplon.adapters import carrierproxy

    carrier = carrierspec.declared(context.current().manifest_data())[env.carrier]
    target = PortainerTarget.from_carrier(carrier, env.stack)
    if carrier.proxy and target.stack_name.lower() == carrierproxy.STACK:
        raise PortainerError(
            f"environment '{env.name}' would act on {carrierproxy.STACK}, the proxy's own stack, which every name on "
            f"carrier '{carrier.name}' runs through. Give it another `stack:`, or unset PORTAINER_STACK if that names it")
    return target, env.repository


def _proxy_for(env: "Environment", target: PortainerTarget) -> "PortainerTarget | None":
    """The proxy's stack beside `target` (si#1338), or None when the environment's carrier declares none."""
    from simplon.adapters import carrierproxy
    from simplon.model import carrierspec

    carrier = carrierspec.declared(context.current().manifest_data()).get(env.carrier)
    return replace(target, stack_name=carrierproxy.STACK) if carrier is not None and carrier.proxy else None


def _built_by_kernel(env: "Environment") -> bool:
    """True when `deploy carrier` builds this environment's carrier, which it does for one with `proxmox:`.

    That run creates the declared directories, so `deploy up` leaves them to it and only checks. On any
    other carrier nothing in the kernel would ever create them, so `deploy up` does (si#808).
    """
    from simplon.model import carrierspec
    from simplon.manifest import context  # was local for a leaf; si#808: `docker` loads it at import

    return carrierspec.declared(context.current().manifest_data())[str(env.carrier)].proxmox is not None


def _clone_credential(repository: "Repository", env: "Environment") -> "tuple[str, str] | None":
    """The read credential Portainer clones with, or None for a public repository.

    A prefix that is NAMED and not set is refused rather than silently dropped: the manifest saying
    `credential_from: GIT` is a statement that this repository needs one, and deploying without it would
    fail inside Portainer with *"authentication required: Repository not found"* - a message that blames
    the repository for a variable that was never exported.
    """
    from simplon.adapters import credentials

    if not repository.credential_from:
        return None
    found = credentials.credential(repository.credential_from, os.environ)
    if found is None:
        user_var, password_var = credentials.variables(repository.credential_from)
        raise ValueError(
            f"environment '{env.name}' says the compose document is cloned with `credential_from: "
            f"{repository.credential_from}`, so {user_var} and {password_var} have to be set. Without "
            f"them Portainer answers 'authentication required: Repository not found', which names the "
            f"repository for a missing variable")
    return found


# --- the carrier's directories, checked before the stack is touched (si#782) -------------------------
#
# HOW A CARRIER'S FILESYSTEM IS READ FROM HERE AT ALL. `deploy up` holds a Portainer URL and a token and
# nothing else: no ssh key, no address of the machine (a carrier with no `proxmox:` has none the manifest
# knows), and on a CI runner not even a shell near the carrier. What it CAN reach is the Docker daemon
# Portainer manages, through Portainer's own proxy - and that daemon is the very one that will resolve the
# stack's bind mounts, so it is the honest witness rather than a stand-in for one. An ssh probe could stat
# a different machine than the one Portainer deploys to and still come back green.
#
# THE PROBE, MEASURED 2026-11-20 against Docker 29.1 directly and through a Portainer 2.45 on the same
# host (not the real carrier - none is reachable from where this was written):
#
#   - a container is CREATED and never started, binding the path read-only with a `Mounts` entry of type
#     bind. A missing source is refused at create with 400 "bind source path does not exist: <path>", and
#     - the point - NOTHING IS CREATED: `Mounts` does not make the directory the way `-v` does, so the
#     probe cannot cause the defect it looks for;
#   - `GET /containers/{id}/archive?path=/probe` answers on a created container with a tar whose first
#     header is the bound directory itself: uid, gid, mode and type, as the host has them;
#   - the image it is created from is an EMPTY one the kernel carries as bytes and loads with
#     `POST /images/load` when the daemon does not have it, so the probe needs no registry and no pull. Its
#     platform is fixed; on another architecture Docker warns and creates it all the same (measured with
#     an arm64 config on amd64), and it never runs.
#
# Every outcome has its own value: ready, missing, wrong (owner, mode, not a directory), and COULD NOT
# TELL - which is said by name and refuses nothing, the way si#785 treats a registry it could not ask.

#: The image the probe container is created from, never pulled and never run. NOT declared through
#: `docker.pinned_image`, and the rule that asks for it does not apply: its reason is a registry tag that
#: means different bytes next month, and these bytes are `_probe_image()`'s own, loaded by this module and
#: by nothing else. Named `_REFERENCE` so the sweep for `*_IMAGE` constants does not read it as a pull
#: nobody pinned. (`INSTALL_IMAGE` below IS pulled, so it is pinned through `docker.pinned_image`, si#808.)
PROBE_REFERENCE = "simplon-dirprobe:empty"
PROBE_LABEL = "simplon.probe"
_PROBE_TARGET = "/probe"
_MISSING = "bind source path does not exist"


def _probe_image() -> bytes:
    """`docker save` of an image with one empty layer, built here so no registry is ever involved."""
    def tar(members: "dict[str, bytes]") -> bytes:
        out = io.BytesIO()
        with tarfile.open(fileobj=out, mode="w", format=tarfile.USTAR_FORMAT) as archive:
            for name, data in members.items():
                info = tarfile.TarInfo(name)
                info.size = len(data)
                archive.addfile(info, io.BytesIO(data))
        return out.getvalue()

    layer = tar({})
    config = json.dumps({"architecture": "amd64", "os": "linux", "config": {}, "rootfs": {
        "type": "layers", "diff_ids": ["sha256:" + hashlib.sha256(layer).hexdigest()]}},
        sort_keys=True).encode()
    name = hashlib.sha256(config).hexdigest() + ".json"
    manifest = json.dumps([{"Config": name, "RepoTags": [PROBE_REFERENCE], "Layers": ["layer.tar"]}])
    return tar({"layer.tar": layer, name: config, "manifest.json": manifest.encode()})


def _docker(target: PortainerTarget, method: str, path: str, body: "bytes | None" = None,
            content_type: str = "application/json") -> "IO[bytes]":
    """Open one call to the Docker API of the target's endpoint, through Portainer's proxy.

    Returns the open response, for the caller to read as much of as it needs: an archive of a data
    directory is the whole tree, and the probe wants its first header. Raises `urllib.error.HTTPError`
    for an answer that is not 2xx and `OSError` for none at all; the caller decides what each one means.
    """
    request = urllib.request.Request(
        f"{target.url}/api/endpoints/{target.endpoint_id}/docker{path}", method=method, data=body,
        headers={"X-API-Key": target.token,
                 **({"Content-Type": content_type} if body is not None else {})})
    return urllib.request.urlopen(  # noqa: S310
        request, timeout=_TIMEOUT_S, context=_context(target))


def _said(error: BaseException) -> str:
    """What a failed Docker call said - Docker's own `message` when it gave one. Portainer's is one sentence for every fault between it
    and Docker, and its `details` name the fault (si#1444): the text of an error of its HTTP client, which quotes an address at
    most and no header, so no token. An address is shown without its login (`_shown`)."""
    if isinstance(error, urllib.error.HTTPError):
        detail = answer = error.read().decode(errors="replace")
        try:
            said = json.loads(answer)
            detail = str(said.get("message", answer))
            why = str(said.get("details") or "")
            if why and why.lower() != detail.lower():
                detail = f"{detail[:300]}: {_shown(why)}"
        except (ValueError, AttributeError):
            pass
        return f"{error.code} {detail[:600]}".strip()
    return str(error) or type(error).__name__


def _ensure_probe_image(target: PortainerTarget) -> None:
    """Load the empty probe image when the endpoint's daemon does not have it. Raises when it cannot."""
    try:
        with _docker(target, "GET", f"/images/{PROBE_REFERENCE}/json"):
            return
    except urllib.error.HTTPError as error:
        if error.code != 404:
            raise
    with _docker(target, "POST", "/images/load?quiet=1", _probe_image(), "application/x-tar") as answer:
        answer.read()


def _stat(target: PortainerTarget, path: str) -> "tuple[tarfile.TarInfo | None, str]":
    """The carrier's own view of `path`: (its tar header, "") when it exists, (None, "") when it does
    not, and (None, why) when the probe could not tell - three values, never two."""
    from simplon.kernel import log

    spec = {"Image": PROBE_REFERENCE, "Cmd": ["probe"], "NetworkDisabled": True,
            "Labels": {PROBE_LABEL: "directories"},
            "HostConfig": {"Mounts": [{"Type": "bind", "Source": path, "Target": _PROBE_TARGET,
                                       "ReadOnly": True}]}}
    try:
        with _docker(target, "POST", "/containers/create", json.dumps(spec).encode()) as answer:
            container = str(json.loads(answer.read())["Id"])
    except urllib.error.HTTPError as error:
        said = _said(error)
        return (None, "") if error.code == 400 and _MISSING in said else (None, f"Docker answered {said}")
    except (OSError, ValueError, KeyError, TypeError) as error:
        return None, f"the probe container could not be created ({_said(error)})"
    try:
        with _docker(target, "GET", f"/containers/{container}/archive?path={_PROBE_TARGET}") as answer:
            with tarfile.open(fileobj=answer, mode="r|") as archive:
                header = archive.next()
        if header is None:
            return None, "Docker answered with an empty archive"
        return header, ""
    except (OSError, tarfile.TarError) as error:
        return None, f"its archive could not be read ({_said(error)})"
    finally:
        try:
            with _docker(target, "DELETE", f"/containers/{container}?force=1"):
                pass
        except OSError as error:
            log.warn(f"directory check: the probe container {container[:12]} (label {PROBE_LABEL}) "
                     f"could not be removed ({_said(error)}). It never ran and bound nothing writable")


def _wrong(directory: "Directory", seen: "tarfile.TarInfo", name: str = "") -> str:
    """What is wrong with a directory that exists, or "" when it is as declared. `name` is how the
    directory is said, when that is more than its path (`check_directories`, si#825)."""
    name = name or directory.path
    if not seen.isdir():
        return f"{name} is not a directory"
    found = []
    if (directory.uid is not None and seen.uid != directory.uid) or (
            directory.gid is not None and seen.gid != directory.gid):
        found.append(f"is owned by {seen.uid}:{seen.gid}, declared {directory.owner()}")
    mode = seen.mode & 0o7777
    if directory.mode is not None and mode != directory.mode:
        found.append(f"has mode 0{mode:o}, declared 0{directory.mode:o}")
    return f"{name} {' and '.join(found)}" if found else ""


def _install(directory: "Directory") -> str:
    """The one line that makes the directory as declared, for the refusal's way out."""
    owner = "" if directory.uid is None else f" -o {directory.uid}"
    group = "" if directory.gid is None else f" -g {directory.gid}"
    mode = "" if directory.mode is None else f" -m 0{directory.mode:o}"
    return f"install -d{owner}{group}{mode} {directory.path}"


# --- creating a missing one, on a carrier `deploy carrier` never builds (si#808) ---------------------
#
# A carrier with no `proxmox:` is a Portainer somebody else built, so `deploy carrier` never runs for it and
# nothing in the kernel would create its directories: si#782 left `deploy up` refusing with the
# `install -d` lines until somebody typed them on the host. Here `deploy up` runs that same line itself,
# through the same proxy. An existing directory with the wrong owner or mode is never touched: that stays a
# refusal, because rewriting it would change a tree somebody else may own.
#
# HOW. A short-lived container from `INSTALL_IMAGE` (busybox, pinned by digest, pulled through the proxy
# when the daemon lacks it) binds the deepest existing parent writable and runs `install -d [-o uid]
# [-g gid] [-m mode] <path below it>`, then is removed. The command is an argv list handed to Docker as
# JSON - no shell is involved anywhere - and every word of it is either a constant, a number the parser
# made (`Directory.uid`/`gid`/`mode` are ints), or the path, which has passed `environments.carrier_path`
# at load or, written as `${NAME}`, after resolution (si#809, `resolved_directories`). MEASURED 2026-11-21 with this image on Docker 29.10: `install -d -o 1000 -g 1000 -m 02770
# /probe/a/b/c` made `a` and `b` `0:0 755` and `c` `1000:1000 2770`, so one run makes the parents plainly,
# the way `deploy carrier`'s parents command does. The directory is then checked again, so a daemon that did
# something else (userns-remap, an Agent that proxies differently) is a refusal, not a "created".
#
# NOT `/`. When no parent below `/` exists, the helper would have to bind the carrier's root writable.
# That is refused instead, with the `install -d` line: a carrier without even `/srv` is not one a
# deployment should be laying out by itself.

#: What the directories are made with: `install` and nothing it needs from outside. The same pin as
#: `tasks.imagefile.FILE_TEST_IMAGE` (an adapter does not import a command); the index digest, so each
#: platform resolves to its own manifest.
INSTALL_IMAGE = pins.image("busybox")

#: The reference Docker's API is given: name and digest. The tag is for the reader; the digest is the pin.
_INSTALL_REFERENCE = INSTALL_IMAGE.split(":", 1)[0] + "@" + INSTALL_IMAGE.split("@", 1)[1]


def _nearest(target: PortainerTarget, path: str) -> "tuple[str | None, str]":
    """(the deepest existing ancestor of `path` below `/`, "") or (None, why) - never `/` itself.

    `path` is absolute, and that is checked HERE rather than trusted to `carrier_path` two calls up
    (si#825): the dirname of a relative path ends at "" and never at "/", so without it this loop would
    never end, and a run that hangs is neither green nor red. Reaching it is a kernel defect, not a
    refusal of the manifest, so it raises instead of answering a `why`.
    """
    if not path.startswith("/"):
        raise ValueError(f"internal error: the carrier directory {path!r} is not absolute, so its parents "
                         f"never reach / - `environments.carrier_path` should have refused it")
    parent = posixpath.dirname(path)
    while parent != "/":
        seen, why = _stat(target, parent)
        if why:
            return None, f"its parent {parent} could not be read: {why}"
        if seen is not None:
            return (parent, "") if seen.isdir() else (None, f"{parent} is not a directory")
        parent = posixpath.dirname(parent)
    return None, (f"no parent of it below / exists on the carrier, and `deploy up` does not bind the "
                  f"carrier's root writable to lay out a top-level tree")


def _install_argv(ancestor: str, directory: "Directory") -> "list[str]":
    """`install -d` for `directory`, as the helper sees it below `ancestor` - an argv, never a string.

    It becomes the helper container's command on the CARRIER, where `docker inspect` and `ps` show it, so
    a path templated from a secret is refused here rather than put there (si#833): a directory named after
    a secret cannot be created without exposing it. The one way a manifest gets here with one - a missing
    directory whose path names a `secret:` - is diagnosed first, by `_named_after_a_secret` (si#840), so
    this guard is left with what it says: a kernel defect."""
    from simplon.kernel import secrets

    argv = ["install", "-d"]
    if directory.uid is not None:
        argv += ["-o", str(directory.uid)]
    if directory.gid is not None:
        argv += ["-g", str(directory.gid)]
    if directory.mode is not None:
        argv += ["-m", f"0{directory.mode:o}"]
    argv.append(posixpath.join(_PROBE_TARGET, posixpath.relpath(directory.path, ancestor)))
    secrets.check_argv([*argv, ancestor])
    return argv


def _ensure_install_image(target: PortainerTarget) -> None:
    """Pull `INSTALL_IMAGE` through the proxy when the daemon lacks it. Raises when it cannot.

    Docker answers a pull 200 and streams its progress, and a failed pull is an `error` line INSIDE that
    200 - read as the status code alone it would be a pull that worked and an image that is not there.
    """
    from urllib.parse import quote

    try:
        with _docker(target, "GET", f"/images/{quote(_INSTALL_REFERENCE, safe='')}/json"):
            return
    except urllib.error.HTTPError as error:
        if error.code != 404:
            raise
    with _docker(target, "POST", f"/images/create?fromImage={quote(_INSTALL_REFERENCE, safe='')}",
                 b"") as answer:
        for line in answer.read().decode(errors="replace").splitlines():
            try:
                said = json.loads(line)
            except ValueError:
                continue
            if isinstance(said, dict) and said.get("error"):
                raise OSError(f"the pull of {INSTALL_IMAGE} said: {said['error']}")


def _create(target: PortainerTarget, directory: "Directory") -> str:
    """Make a missing `directory` on the carrier. "" when `install -d` exited 0, otherwise why not."""
    from simplon.kernel import log

    ancestor, why = _nearest(target, directory.path)
    if ancestor is None:
        return why
    try:
        _ensure_install_image(target)
    except OSError as error:
        return f"{INSTALL_IMAGE} could not be found or pulled on the carrier ({_said(error)})"
    spec = {"Image": _INSTALL_REFERENCE, "Cmd": _install_argv(ancestor, directory), "Entrypoint": [],
            "User": "0:0", "NetworkDisabled": True, "Labels": {PROBE_LABEL: "create"},
            "HostConfig": {"Mounts": [{"Type": "bind", "Source": ancestor, "Target": _PROBE_TARGET,
                                       "ReadOnly": False}]}}
    try:
        with _docker(target, "POST", "/containers/create", json.dumps(spec).encode()) as answer:
            container = str(json.loads(answer.read())["Id"])
    except (OSError, ValueError, KeyError, TypeError) as error:
        return f"the helper container could not be created ({_said(error)})"
    try:
        with _docker(target, "POST", f"/containers/{container}/start", b""):
            pass
        with _docker(target, "POST", f"/containers/{container}/wait", b"") as answer:
            code = json.loads(answer.read()).get("StatusCode")
        if code == 0:
            return ""
        with _docker(target, "GET", f"/containers/{container}/logs?stdout=1&stderr=1") as answer:
            said = answer.read().decode(errors="replace")
        return f"install -d exited {code}: {''.join(c for c in said if c.isprintable()).strip()[:300]}"
    except (OSError, ValueError, AttributeError) as error:
        return f"the helper container did not run to the end ({_said(error)})"
    finally:
        try:
            with _docker(target, "DELETE", f"/containers/{container}?force=1"):
                pass
        except OSError as error:
            log.warn(f"directory creation: the helper container {container[:12]} (label {PROBE_LABEL}) "
                     f"could not be removed ({_said(error)}). It binds {ancestor} writable")


def resolved_directories(env: "Environment", values: "Mapping[str, str]") -> "list[tuple[Directory, str]]":
    """Every declared directory with its path resolved against the values this deployment sends, each
    paired with the template it was written as, or "" when it was a literal path (si#809, si#825).
    Raises before the carrier is asked anything.

    THE SAME RESOLUTION AS A COMPOSE IMAGE (`_resolved`, si#785), over the same values - `stack_values`
    plus the version, exactly what Portainer is handed - so the directory checked and created is the one
    the stack's `${NAME}` bind mount will name, and not a second reading of the environment.

    THE RESOLVED STRING PASSES `carrier_path`, the rule a literal path passed at load: it reaches Docker
    as an argv word and the refusal's `install -d` line, and a value from the environment is no safer
    than one from the file. A name with no value is a refusal that names it, every one at once: the
    directory's place is not known, so there is nothing honest to check. Only an `optional:` name can get
    here empty; `stack_values` has already refused a missing `required:` one.

    THE RESOLVED PATH IS SAID, WITH ITS TEMPLATE BESIDE IT, AND NOT HIDDEN (si#825). The kernel has no
    notion of a secret value - `required:` and `optional:` are both values the deployment sends, and a
    compose image resolved from them is echoed the same way (si#785, `check_registry_access`). A value
    used as a path is written onto the carrier's filesystem and into the stack's bind mount, where
    `docker inspect` shows it to anyone who can reach the daemon, so masking it in this output would
    protect nothing and would leave the refusal's `install -d` line unrunnable. What the reader could not
    see was where the path came from; the template says it.
    """
    found: "list[tuple[Directory, str]]" = []
    unresolved: "dict[str, list[str]]" = {}
    for directory in env.directories:
        names = environments.path_variables(directory.path)
        if not names:
            found.append((directory, ""))
            continue
        missing = [name for name in names if not values.get(name)]
        if missing:
            for name in missing:
                unresolved.setdefault(name, []).append(directory.path)
            continue
        where = f"environment '{env.name}', `path: {directory.path}` resolved from the deployment's values"
        path = environments.carrier_path(_resolved(directory.path, values), where)
        found.append((directory._replace(path=path.rstrip("/") or "/"), directory.path))
    if unresolved:
        named = "; ".join(f"{name} in {', '.join(paths)}" for name, paths in unresolved.items())
        one = len(unresolved) == 1
        raise ValueError(
            f"environment '{env.name}': this deployment sends no value for {', '.join(unresolved)}, and "
            f"`directories:` names {'it' if one else 'them'} ({named}) - so where that directory is is "
            f"not known, and the carrier was asked about none. Export {'it' if one else 'them'} where "
            f"the deploy command runs")
    return found


def _named_after_a_secret(env: "Environment", resolved: "list[tuple[Directory, str]]",
                          missing: "list[Directory]") -> "list[str]":
    """One sentence per MISSING directory whose path takes its value from a `secret:` name (si#840).

    A diagnosis, decided by Marco on si#840 (1a): the manifest says this - nothing in the kernel went
    wrong - so it is said here, by template and name, before the helper's argv guard
    (`_install_argv`, `secrets.check_argv`) could call it a kernel defect. A directory that EXISTS is
    only bound, as the stack binds it too, and is accepted on `docker inspect`'s terms."""
    lost = {d.path for d in missing}
    said = []
    for directory, template in resolved:
        names = [name for name in environments.path_variables(template) if name in env.secret]
        if directory.path in lost and names:
            said.append(f"`path: {template}` takes its value from {', '.join(names)}, which `secret:` lists")
    return said


def check_directories(target: PortainerTarget, env: "Environment", create: bool = False,
                      values: "Mapping[str, str] | None" = None) -> None:
    """Refuse a deployment whose bind-mount directories are not on the carrier as declared (si#782), and
    with `create`, make the missing ones first (si#808).

    WHY BEFORE: Docker would create a missing one as root at stack start, and the service would die on
    the far side of the seam with "unable to open database file" - after the stack exists. Every
    directory is checked and every wrong one named in ONE refusal; an operator repairing eight
    directories one run at a time is being made to do the kernel's work.

    A path written as `${NAME}` is resolved from `values` first (si#809, `resolved_directories`), and a
    resolved one is created whatever `create` says: `deploy carrier` does not have the deployment's
    values and leaves it alone, so nothing but this would make it.

    `create` is for a carrier `deploy carrier` never builds. It makes a MISSING directory and nothing else:
    one that exists with the wrong owner, mode or type is refused exactly as without it, and while anything
    is refused nothing is created, so a refused run leaves the carrier as it found it. A directory it
    could not make is a refusal too - it is known to be missing, and Docker would make it as root.

    A directory the probe could not tell about is said by name and refuses nothing - it is neither ready
    nor missing - and when the probe image cannot be put on the endpoint at all, nothing is checked and
    that is said once, naming every directory that went unchecked.
    """
    from simplon.kernel import log

    if not env.directories:
        return
    resolved = resolved_directories(env, values or {})
    directories = [directory for directory, _ in resolved]
    creatable = {directory.path for directory, templated in resolved if create or templated}
    shown = {d.path: f"{d.path} (from `{template}`)" if template else d.path for d, template in resolved}
    try:
        _ensure_probe_image(target)
    except OSError as error:
        log.warn(f"directory check did not run: the probe image could not be found or loaded on endpoint "
                 f"{target.endpoint_id} of {target.url} ({_said(error)}), so none of "
                 f"{', '.join(shown[d.path] for d in directories)} was checked")
        return
    wrong: list[str] = []
    fixes: list[str] = []
    missing: "list[Directory]" = []
    unchecked = 0
    for directory in directories:
        seen, why = _stat(target, directory.path)
        if why:
            unchecked += 1
            log.warn(f"directory check: could not tell whether {shown[directory.path]} is ready on the "
                     f"carrier: {why}")
            continue
        if seen is None:
            missing.append(directory)
            continue
        problem = _wrong(directory, seen, shown[directory.path])
        if problem:
            wrong.append(problem)
            if seen.isdir():  # `install -d` fixes an existing directory, not a file
                fixes.append(_install(directory))
    unmakeable = _named_after_a_secret(env, resolved, missing)
    if unmakeable:
        raise PortainerError(
            f"environment '{env.name}': {'; '.join(unmakeable)}, and the directory is missing on the "
            f"carrier behind {target.url}. `deploy up` does not create it: the helper's `install -d` would "
            f"carry the secret on a command line that `docker inspect` shows on the carrier, and a way out printed "
            f"here could only show the path as ***. Create the directory on the carrier yourself, or take "
            f"the name out of `secret:` if its value is not a secret, and `deploy up` creates it. Nothing "
            f"was created and the stack was not touched")
    left = [d for d in missing if d.path not in creatable]
    if wrong or left:
        wrong = [f"{shown[d.path]} is missing" for d in missing] + wrong
        fixes = [_install(d) for d in missing] + fixes
        way = ("`deploy up` creates a missing one on this carrier, and created none because of the rest; "
               "it never rewrites one that exists, so run on the carrier: " if not left else
               "`deploy carrier` creates them on a carrier the kernel builds; on any other, run on the "
               "carrier: ")
        raise PortainerError(
            f"environment '{env.name}': {'; '.join(wrong)} on the carrier behind {target.url}, so the "
            f"stack was not touched - Docker would create a missing directory as root, and a service "
            f"running as another user fails at start. {way}"
            f"{'; '.join(fixes) or 'nothing until the file standing at that path is moved away'}")
    failed: "list[Directory]" = []
    for directory in missing:
        why = _create(target, directory)
        if not why:
            seen, why = _stat(target, directory.path)
            why = why or ("it is still missing afterwards" if seen is None else _wrong(directory, seen))
        if why:
            failed.append(directory)
            log.error(f"directory creation: {shown[directory.path]} was not made as declared: {why}")
            continue
        log.ok(f"created {shown[directory.path]} on the carrier"
               f"{f', owner {directory.owner()}' if directory.uid is not None else ''}"
               f"{f', mode 0{directory.mode:o}' if directory.mode is not None else ''}")
    if failed:
        raise PortainerError(
            f"environment '{env.name}': {', '.join(shown[d.path] for d in failed)} could not be made as "
            f"declared "
            f"through {target.url} (said above), so the stack was not touched - Docker would create a "
            f"missing directory as root. Run on the carrier: {'; '.join(_install(d) for d in failed)}")
    ready = len(directories) - unchecked
    if ready:
        log.ok(f"{ready} of {len(env.directories)} declared director"
               f"{'y' if len(env.directories) == 1 else 'ies'} ready on the carrier"
               f"{', nothing to create' if create and not missing else ''}")
