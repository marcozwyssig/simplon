"""WHERE A PRODUCT'S BUILD OUTPUT GOES - one directory, with one name, in every product (si#314).

THE GAP THIS CLOSES was not that `build/` was unsafe to clean. The kernel had already decided that and
written it down in three places - `tools.py` ("a fetched binary is a BUILD OUTPUT and must die with
`clean`"), `steplog.py` ("the same `build/` a product's `clean` removes") and the `.gitignore` rule
`bootstrap.py` scaffolds. The gap is that a product's own ARTEFACTS never arrived there at all: the
worked example is a product whose jars sit under `src/java/<module>/build/libs/` and whose native binary
sits under `firn-cli/build/native/`, each wherever its own tool happens to default to. Nobody could
clean a build with one directory, and nobody could find what a build produced without first knowing
which tool produced it.

A VALUE, NOT AN EXPRESSION RULE, and that is measured rather than preferred. Over all eight reachable
manifests, seven producing coordinates name a destination and TWO of them are outside `build/`: cleon
publishes out of `build-out/` (it keeps `build/` for what it FETCHES), and this repository's own two
documentation pages are written INTO the source tree, because hugo reads its content from
`src/site/content/`. A rule over "every producing coordinate" would therefore have refused the kernel's
own manifest first - and a rule that exempts the kernel from what it asks of a product is the kind si#53
struck. So a coordinate that names its destination gets exactly what it named, and this module answers
for the ones that do not. Nothing here refuses a manifest that could have worked; the refusals below are
diagnosis.

THE KINDS ARE WHAT THE PRODUCING COORDINATES ALREADY ARE, not a taxonomy invented up front. `site` is
its own kind beside `docs` because a built website is not a document, and `logs` is its own beside both:
on DISPOSAL a step log is a build output like everything else and needs no rule of its own, but on KIND
it is the record of what ran, and a split that omitted it would file run protocol with the artefacts.

THE ONE THAT IS NOT A FILE. A container image lives in a daemon rather than in a directory, so the rule
cannot simply extend to it. What is written instead is a POINTER - the reference and the digest, in
`<output>/docker/image.txt` - which is what a deployment redeems anyway, and the same shape as
`deploy/image/image.pin`. The alternative measured and rejected: `docker save` of a toolchain image is
about 1 GB written on every build, by something nobody reads.
"""
from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

from simplon.manifest import context, layout
from simplon.kernel import log
from simplon.manifest.layout import validate_relative_dir

#: The manifest key. A top-level SCALAR rather than a section: it carries one value, and a section would
#: invite a second key to grow beside it that says the same thing differently.
KEY = "output"

#: The default, and it is a convention rather than an invention: gradle, maven, cargo and the two
#: manifests in this family that already name a destination all say `build` or a sibling of it.
DEFAULT = "build"

#: The kinds a build actually has. Not a taxonomy invented up front: the four language kinds are
#: exactly the kernel's own toolchain profiles - a .NET build produces dlls and exes where a java build
#: produces jars, and filing both under one "code" would put two products' artefacts in one directory in
#: any tree that has both. `test_every_language_profile_has_a_kind` holds that correspondence from the
#: other side, so a fifth profile cannot arrive without a kind for what it produces.
#:
#: The four language kinds are stated here rather than imported from `tasks.profiles`, because this is a
#: LIBRARY module and that is a command body: the dependency would run the wrong way, and the test that
#: compares them is the honest way to keep one list from drifting from the other.
KINDS = ("cpp", "dotnet", "java", "python", "docker", "docs", "logs", "site")


def declared(data: Mapping[str, object], source: str = "manifest") -> str:
    """The relative output root the manifest states, or `DEFAULT` when it states none. Pure.

    A key that is ABSENT takes the convention. A key that carries a broken value is ruled on - the same
    line every optional key in this kernel draws, and here it matters more than most: the value is joined
    onto the product root and then handed to a clean, so an absolute path or a `..` would delete
    somewhere else entirely. `validate_relative_dir` is that check, shared with `--orch-dir` and the
    site build rather than restated.
    """
    value = data.get(KEY)
    if value is None:
        return DEFAULT
    if not isinstance(value, str):
        raise ValueError(
            f"{source}: '{KEY}' must be a relative directory, got {value!r} - it is joined onto the "
            f"product root and then cleaned, so it is read strictly rather than coerced")
    return validate_relative_dir(
        value, f"{source}: '{KEY}'",
        f"give a plain relative directory under the product root, e.g. '{DEFAULT}'",
        inside="the product root")


def root() -> Path:
    """The absolute output root of the registered product.

    The document is fetched and HANDED ON rather than read here, and that shape is not a style choice:
    the refusal census walks what the kernel passes `manifest_data()` to, so a reader that keeps the
    document to itself is one the census cannot follow and has to be excused by hand
    (`tests/test_refusal_census.py`). A caller that already holds the document calls `declared` instead.
    """
    ctx = context.current()
    return ctx.work / declared(ctx.manifest_data(), str(ctx.manifest_path))


def for_kind(kind: str, project: str | None = None) -> Path:
    """`<output>/<kind>/` for one of `KINDS`, or one PROJECT's output under a language kind (si#936).
    The directory is NOT created here - a caller that writes creates it, and a caller that only reports a
    path should not leave an empty directory behind as a side effect of being asked a question.

    With `project`, `kind` must be a technology of the directory template (`layout.TECHNOLOGIES`): a
    project is a `src/<technology>/<project>` thing, and `docs/x` or `logs/x` names nothing. The result is
    the `outputs: {"<kind>/<project>": ...}` entry the manifest declares (relative to the product root, so
    a tool that writes into its own tree keeps doing so), else `<output>/<kind>/<project>`. A project may be
    nested, `shop/orders` (si#1366).

    An unknown kind is refused rather than taken: the argument comes from a kernel command body, so a typo
    would otherwise write into `<output>/dokcer/` and report success - a build whose output nobody finds,
    which is the whole defect this module exists against.
    """
    if kind not in KINDS:
        raise ValueError(f"simplon: '{kind}' is not a kind of build output; the kinds are "
                         f"{', '.join(KINDS)}")
    if project is None:
        return root() / kind
    if kind not in layout.TECHNOLOGIES:
        raise ValueError(f"simplon: '{kind}' has no projects; a project sits under one of "
                         f"{', '.join(layout.TECHNOLOGIES)}")
    layout.validate_project_name(project)
    ctx = context.current()
    declared_dir = layout.declared(ctx.manifest_data(), str(ctx.manifest_path)).outputs.get(f"{kind}/{project}")
    if declared_dir is not None:
        return ctx.work / declared_dir
    return root() / kind / project


#: The HOME a containerised run gets, under the output root (si#319). NOT one of `KINDS`: it is tool
#: state rather than something a build produced, which is the same footing as `build/tools/bin`, which
#: already sits beside the kinds rather than among them. `tasks/nuget.py` uses it since si#325.
HOME = "home"


def ensure_home() -> Path:
    """`<output>/home`, created if it is not there, and returned.

    WHY THE KERNEL OWNS THIS AT ALL (si#319). A container started with `--user <uid>:<gid>` owns the bind
    mount and nothing else: `/` is not writable for that uid, so a tool that wants a home dies before it
    reads anything - measured twice in this family, `gradle` with "Could not initialize native services"
    and `dotnet` with `/.dotnet` denied. Both were answered by pointing the tool's own variable into the
    product's tree, once in a consumer's image and once in `tasks/nuget.py`. Two hand-made workarounds
    for one missing thing.

    WHERE IT DOES NOT REACH, measured rather than assumed (si#325). A JVM resolves `user.home` from the
    PASSWD DATABASE and falls back to `$HOME` only for a uid that is not in it:

        docker run --rm -e HOME=/tmp/xyz gradle:9.7.1-jdk25   ->  user.home = /root
        docker run --rm --user 4242:4242 -e HOME=/tmp/xyz ... ->  user.home = /tmp/xyz

    So this reaches a container run as an unmapped uid - which is what `--user <uid>` gives for an
    ordinary developer - and is a NO-OP for one running as root, where the passwd entry wins. On a host
    whose developer or CI job is root, `docker.user_args()` passes `--user 0:0` and a JVM tool writes its
    state to `/root/.gradle` inside the container, which `--rm` then throws away. A tool that reads
    `$HOME` itself (pip, npm, uv) is unaffected; one with a variable of its own needs that variable, and
    a consumer measured 16-20 s per run for the difference.

    CREATED HOST-SIDE, AS THE CALLER, and that is the half that matters: the directory then belongs to
    the uid the container runs as, whatever an earlier root run left around it. A directory the container
    creates itself inherits nothing and lands under a parent that may already be root's.
    """
    path = root() / HOME
    path.mkdir(parents=True, exist_ok=True)
    return path


def home_in_container(mount_point: str) -> str:
    """The same directory in CONTAINER coordinates: the mount point plus the output path. Pure.

    The host path does not exist inside the container, so `HOME=` cannot carry it - this is the one place
    the two coordinate systems have to be joined, and it is joined once rather than at each call site.
    """
    return in_container(mount_point, HOME)


def in_container(mount_point: str, *parts: str) -> str:
    """`<mount point>/<output>/<parts...>`: a path under the output root in CONTAINER coordinates. Pure."""
    ctx = context.current()
    relative = root().relative_to(ctx.work).as_posix()
    return "/".join([mount_point.rstrip('/'), relative, *parts])


#: Where `toolchain:run` points `UV_PROJECT_ENVIRONMENT` by default (si#933): `<output>/cache/venv/<command>`.
#: Tool state like HOME, and NOT one of `KINDS`.
UV_ENVIRONMENTS = ("cache", "venv")


#: Said once per process rather than once per step: a run has as many steps as it likes, and the same
#: sentence forty times is a way of not being read.
_SAID: set[str] = set()


def _warn_once(message: str) -> None:
    if message not in _SAID:
        _SAID.add(message)
        log.warn(message)


def log_directory() -> Path | None:
    """`<output>/logs`, or None when there is nowhere to put one. The step logs' and the run transcript's
    directory: the kernel's `steplog` asks for it through the run host `cli.main` registers (si#391),
    because the answer is read off the product's manifest and the kernel reads no manifest.

    NO PRODUCT REGISTERED IS NONE, and it is silent on purpose: the kernel is imported in places that
    never register one - a unit test, a scaffolder run - and writing a log there is a courtesy nobody
    asked for.

    A MANIFEST THAT IS NOT THERE takes the convention without a word - there is no declaration to
    honour, so there is nothing to report.

    A PRODUCT WHOSE MANIFEST IS BROKEN, or whose `output:` cannot be acted on, STILL GETS ITS LOGS, in the default root, and hears about
    it once. That direction is deliberate and it was found by breaking it: reading the manifest here is
    new (si#314), and the first version let an unreadable or impossible `output:` cost the run its whole
    record - the step logs AND the transcript, which is the one artefact somebody attaches to a ticket
    when a run goes wrong. Losing the account of a failure BECAUSE something else was already wrong is
    exactly backwards. The default needs no manifest to be known, so it is what a broken declaration
    falls back to, and the fallback says so rather than quietly writing somewhere the product did not
    name.
    """
    try:
        ctx = context.current()
    except RuntimeError:
        return None
    if not ctx.manifest_path.is_file():
        # NO MANIFEST AT ALL IS NOT A BROKEN DECLARATION, and it is silent for the same reason the
        # unregistered case is: there is nothing to honour, so the convention applies and nobody needs
        # telling. The kernel is registered against trees that carry no manifest - a scaffolder run
        # mid-write, a unit test - and a line of narration there would be noise on every step.
        return ctx.work / DEFAULT / "logs"
    try:
        return for_kind("logs")
    except (RuntimeError, ValueError) as broken:
        _warn_once(f"step logs and the run transcript go to '{DEFAULT}/logs' rather than where "
                   f"'{KEY}:' points: {broken}")
        return ctx.work / DEFAULT / "logs"
