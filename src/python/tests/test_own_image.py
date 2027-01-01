"""simplon's OWN container image, held against simplon's own manifest (si#200).

WHY THIS FILE EXISTS SEPARATELY from test_tasks_image.py. That module proves the TASK works, against a
fixture manifest. This one proves it is USED - that the kernel which ships `build:image` and
`release:image` now points both at itself, that the Dockerfile and the context those coordinates name are
really on the disk, and that the pin si#201's launcher reads cannot drift away from the image the release
builds. It is the same split as test_workflowgen.py against test_own_workflows.py, and the same rule
underneath: a tool never used in its own house rots unseen.

WHAT IT CANNOT CLAIM. That an image exists in a registry. That takes a push, a credential and a network,
and nothing here can stand in for one - si#200 was driven end to end against a local `registry:2`
(built, pushed, read back, purged locally, pulled by version, run), and the Docker Hub half is unproven
because no account for it exists on the machine that did the work. What this file holds is everything
that would make such a push publish the wrong thing quietly: a pin naming an image nobody builds, a
moving tag under a launcher, a version that stops being derived, or a Dockerfile the manifest points past.

AAA throughout; nothing here builds, pushes or reaches a network.
"""
import inspect
import re
import subprocess

import pytest
import yaml

from simplon.adapters import docker, githubpackages
from simplon.manifest import catalogue as catalogue_mod, load as manifest_mod
from simplon.tasks import image, workflows

import ownmanifest
from conftest import ROOT

#: The product's own manifest and the pin beside its Dockerfile - the two files this module is about.
MANIFEST = ownmanifest.PATH
PIN = ROOT / "deploy" / "image" / "image.pin"

#: The name simplon's manifest gives its one image, and the string both commands pin with `with:`.
IMAGE = "kernel"


def _manifest() -> dict:
    return ownmanifest.document()


def _ci_steps() -> list:
    """Every step of simplon's ci.yml as the `support github workflows` verb assembles it (si#863): the file is
    derived from the command tree, so `workflows: ci:` is no longer where its steps are read."""
    text = ownmanifest.TEXT
    loaded = manifest_mod.load(text, catalogue=catalogue_mod.load())
    (ci,) = [w for w in workflows.assemble(loaded, yaml.safe_load(text), product="simplon", root=ROOT,
                                            start_image=ownmanifest.START_IMAGE)
             if w.key == "ci"]
    return [step for job in ci.jobs for step in job.steps]


def _reference(text: str) -> str:
    """The image reference a pin file states, or '' when it states that nothing is published.

    The rule is the one the file documents for bash - comments and blank lines are skipped, the first
    line left is the reference - and `test_the_pin_is_readable_by_a_shell_without_python` below holds
    this reading and the shell's against each other, because two readings of one file is exactly the
    drift si#201 would discover at runtime.
    """
    for line in text.splitlines():
        stripped = line.strip()
        if stripped and not stripped.startswith("#"):
            return stripped
    return ""


# --- the placement: the kernel points both coordinates at itself ----------------------------------------


def test_the_kernel_declares_the_image_it_ships_the_coordinates_for():
    # arrange / act
    cfg = image.declared(_manifest(), IMAGE, source=str(MANIFEST))

    # assert
    assert cfg.registry and cfg.repository
    assert cfg.dockerfile == "src/docker/simplon/Dockerfile" and cfg.context == "."


def test_the_declared_dockerfile_and_context_are_on_the_disk():
    # arrange: si#74's finding was a Dockerfile that moved and a manifest that did not, in another
    # product, discovered by a build. The kernel's own tree is checked here instead
    cfg = image.declared(_manifest(), IMAGE, source=str(MANIFEST))

    # act
    missing = image.missing_declared_paths(cfg, ROOT)

    # assert
    assert missing == []


@pytest.mark.parametrize("group", ["build", "release"])
def test_both_verbs_are_placed_and_pin_the_one_image(group):
    # arrange / act
    # si#344 C.3 renamed the release leaf `push-image`: an aggregate plans a leaf by a name one group owns
    command = _manifest()["ci"][group]["tasks"][{"build": "image", "release": "push-image"}[group]]

    # assert: the catalogue coordinate, not a body of its own, and the image bound to its port (si#344 C.2),
    # so the command line carries no argument a caller has to remember
    assert command["command"] == f"{group}:image"
    assert command[{"build": "produces", "release": "consumes"}[group]]["image"] == IMAGE
    assert "with" not in command


def test_the_image_declares_no_tag_so_there_is_one_source_for_the_version():
    # arrange: `git describe` is what stamps VERSION into the image, and since si#200 it is what tags it.
    # A `tag:` here would be a second place to keep one number - the arrangement #3 deleted from
    # pyproject.toml, where the version had been typed into three files
    cfg = image.declared(_manifest(), IMAGE, source=str(MANIFEST))

    # act / assert
    assert cfg.tag == ""



def test_the_kernels_own_registry_is_one_the_run_token_can_reach():
    """si#313: the deferral that kept this image unpublished was a CREDENTIAL, not a preference -
    `simplon.yaml` recorded that Docker Hub would mean a long-lived token standing in the repository's
    secrets between releases. ghcr.io needs none: `release:image` logs in with the token Actions issues
    per run, or with `gh auth token` locally, and `is_github_packages` is the check that decides whether
    the credential may go there at all.

    So this asserts the reason is gone rather than out-weighed. Move the registry to a host that needs a
    stored secret and the reason comes back - and this test says so before the workflow does.
    """
    # arrange / act
    cfg = image.declared(_manifest(), IMAGE, source=str(MANIFEST))

    # assert
    assert githubpackages.is_github_packages(cfg.registry), (
        f"the kernel publishes to '{cfg.registry}', which the per-run GitHub token may not be sent to "
        f"(simplon.adapters.githubpackages.is_github_packages). Publishing there needs a stored credential, "
        f"which is the reason si#200 deferred publishing at all.")


# --- the pin si#201 reads ------------------------------------------------------------------------------


#: Pins that must be refused, and the word the refusal has to carry. Written as data because the three
#: are the same defect at three depths: a tag that moves, no tag at all, and a tag on somebody else's
#: image - and a launcher that pulled any of them would run a kernel this checkout never chose.
_BAD_PINS = [
    ("ghcr.io/marcozwyssig/simplon:latest", "latest"),
    ("ghcr.io/marcozwyssig/simplon", "must pin a version"),
    ("ghcr.io/someone-else/simplon:v0.13.0", "not the image"),
]


def _pin_fault(text: str, cfg) -> str:
    """'' when the pin file `text` states something a launcher may act on, else the sentence saying why
    not.

    ONE CHECKER, USED TWICE, and that is the whole point of it existing rather than two assertions
    (si#200, on review). The committed pin carries no reference yet - nothing has been published - so a
    test that asserted the rule against the real file alone would be an assertion that cannot fail: this
    repository's oldest defect, a green verdict from a check that never ran. The rule therefore lives in
    one function, the bad cases below drive it red against synthetic pins, and the committed file is run
    through the SAME function. The day a reference lands in the file it is checked by code already proven
    to refuse, and no test has to be remembered and unguarded.

    An empty pin is a legitimate state rather than a fault: the file's own head says what a launcher must
    do with it, which is to say that this checkout has no published image and the venv route is the one
    that works.
    """
    reference = _reference(text)
    if not reference:
        return ""
    try:
        docker.pinned_image(reference, str(PIN))
    except ValueError as refusal:
        return str(refusal)
    if not reference.startswith(f"{cfg.registry}/{cfg.repository}:"):
        return (f"{PIN} names {reference}, which is not the image simplon.firn builds "
                f"({cfg.registry}/{cfg.repository})")
    return ""


@pytest.mark.parametrize("line, word", _BAD_PINS)
def test_a_pin_a_launcher_must_not_act_on_is_named_as_such(line, word):
    # arrange
    cfg = image.declared(_manifest(), IMAGE, source=str(MANIFEST))

    # act
    fault = _pin_fault(f"# the file's own comment\n{line}\n", cfg)

    # assert
    assert word in fault


def test_a_pin_naming_this_products_image_at_a_version_is_accepted():
    # arrange: the green case of the same checker, so the three reds above are not merely a function that
    # refuses everything
    cfg = image.declared(_manifest(), IMAGE, source=str(MANIFEST))

    # act / assert
    assert _pin_fault(f"# a comment\n{cfg.registry}/{cfg.repository}:v0.13.0\n", cfg) == ""


def test_the_committed_pin_passes_that_same_rule():
    # arrange
    cfg = image.declared(_manifest(), IMAGE, source=str(MANIFEST))

    # act
    fault = _pin_fault(PIN.read_text(encoding="utf-8"), cfg)

    # assert
    assert fault == "", fault


def test_the_pin_is_readable_by_a_shell_without_python():
    # arrange: the whole premise of si#201's second route is that bash knows the image reference before
    # any Python exists. The pipeline below is the one deploy/image/image.pin documents, run for real
    written = "# a comment\n\n   # an indented comment\nghcr.io/marcozwyssig/simplon:v0.13.0\n"
    pipeline = "grep -v '^[[:space:]]*#' | grep -v '^[[:space:]]*$' | head -n1"

    # act
    shell = subprocess.run(["bash", "-c", pipeline], input=written, capture_output=True, text=True,
                           check=True)

    # assert: and the two readings of one file agree, which is what keeps si#201 from discovering a
    # second parser at runtime
    assert shell.stdout.strip() == "ghcr.io/marcozwyssig/simplon:v0.13.0"
    assert shell.stdout.strip() == _reference(written)


def test_the_shell_reading_of_the_committed_pin_is_the_python_one():
    # arrange / act
    pipeline = f"grep -v '^[[:space:]]*#' {PIN} | grep -v '^[[:space:]]*$' | head -n1"
    shell = subprocess.run(["bash", "-c", pipeline], capture_output=True, text=True, check=True)

    # assert
    assert shell.stdout.strip() == _reference(PIN.read_text(encoding="utf-8"))


# --- what the image is, and what publishes it ----------------------------------------------------------


def test_the_context_keeps_the_git_directory_the_version_is_derived_from():
    # arrange: the silent failure this guard is for. Excluding `.git` is the usual advice and it is wrong
    # here - setuptools-scm would then derive its no-tag sentinel INSIDE the build, the image would carry
    # a version nobody chose, and every other artefact would still look correct
    ignored = (ROOT / ".dockerignore").read_text(encoding="utf-8")

    # act
    lines = [line.strip() for line in ignored.splitlines() if line.strip()
             and not line.strip().startswith("#")]

    # assert
    assert not any(line.strip("/*") == ".git" for line in lines)


def _ignored_paths() -> list[str]:
    ignored = (ROOT / ".dockerignore").read_text(encoding="utf-8")
    return [line.strip().strip("/") for line in ignored.splitlines()
            if line.strip() and not line.strip().startswith("#")]


def test_the_context_leaves_out_the_agent_worktrees():
    # arrange: si#915. A local `build image` on a checkout with agent worktrees streamed about 12 GB,
    # because every `.claude/worktrees/*` is a full checkout with its own venv. CI cannot see this: a
    # fresh checkout has no worktrees, so this file is the only place the exclusion is held
    lines = _ignored_paths()

    # act / assert
    assert ".claude/worktrees" in lines, lines


def test_the_context_keeps_the_tracked_claude_settings():
    # arrange: why the exclusion above is `.claude/worktrees` and not `.claude`. settings.json is tracked,
    # and a context without a tracked file is a dirty tree to `git describe` - measured: the same commit
    # reads `-dirty` once the file is gone, and setuptools-scm turns that into a local version
    assert (ROOT / ".claude" / "settings.json").is_file()
    lines = _ignored_paths()

    # act / assert
    assert not any(line.rstrip("/*") in {".claude", ".claude/settings.json"} for line in lines), lines


def test_the_image_carries_the_kernel_from_this_tree_rather_than_from_a_release():
    # arrange: a Dockerfile installing `simplon==<version>` off PyPI could only be built after a release,
    # so the ci.yml step that keeps it from rotting could not exist
    dockerfile = (ROOT / "src" / "docker" / "simplon" / "Dockerfile").read_text(encoding="utf-8")

    # act / assert
    assert "python -m build --wheel" in dockerfile
    assert "pip install --no-cache-dir simplon" not in dockerfile


def test_the_image_runs_the_python_the_suite_is_measured_on():
    """si#1474: the image ran 3.12 while CI had moved to 3.14, and the Dockerfile went on saying that the two are one."""
    # arrange
    dockerfile = (ROOT / "src" / "docker" / "simplon" / "Dockerfile").read_text(encoding="utf-8")
    suite = _manifest()["ci"]["test"]["tasks"]["simplon"]["ci"]["python"]

    # act: the stage that builds the wheel, and the image itself
    stages = re.findall(r"^FROM (?:--platform=\S+ )?python:(\S+)-slim(?: AS \w+)?$", dockerfile, re.MULTILINE)

    # assert
    assert len(suite) == 1 and stages == [suite[0], suite[0]], (suite, stages)


def test_the_docker_client_in_the_image_is_the_version_the_kernel_already_pins():
    """One source for the docker CLI version, two consumers (si#201).

    si#200 kept the client out of the image on the argument that a baked copy would be the version nobody
    bumps. si#201 measured that leaving it out costs 84 MB and 15.0 s on first use, needs egress from a
    container whose premise is "bash and docker", and changes four verdicts in simplon's own gate - so
    the client went in. This is the half that answers the original objection: the Dockerfile installs
    `simplon.adapters.docker.DOCKER_CLI_VERSION` and nothing else, so bumping the kernel's pin bumps the layer or
    this goes red.
    """
    # arrange
    dockerfile = (ROOT / "src" / "docker" / "simplon" / "Dockerfile").read_text(encoding="utf-8")

    # act
    declared = [line.split("=", 1)[1].strip() for line in dockerfile.splitlines()
                if line.startswith("ARG DOCKER_CLI_VERSION=")]

    # assert
    assert declared == [docker.DOCKER_CLI_VERSION], declared
    # and the CLIENT only: the static bundle also carries the engine binaries, which have nothing to do
    # in an image that talks to the host's daemon through a mounted socket
    assert "docker/docker" in dockerfile
    assert "dockerd" not in dockerfile


def test_gh_is_in_the_image_because_without_it_a_container_walk_files_nothing():
    """si#225, and the other half of the oras test below: an absence is what a reviewer cannot see, so a
    PRESENCE somebody argued for should be asserted too.

    si#206 shipped a walk that turns a customer's refusal into a ticket, and measured that on the
    container route it asked its questions, recorded its refusals and filed none of them, because the
    image carried `docker` and not `gh`. That is a difference between two routes si#200 requires to be
    indistinguishable, and it survived every gate: `simplon.adapters.tracker` is unreachable from `test simplon` by
    design, so no `test all` run through either route could move a verdict over it. This is the guard
    that would not have needed a human to notice it twice.
    """
    # arrange
    dockerfile = (ROOT / "src" / "docker" / "simplon" / "Dockerfile").read_text(encoding="utf-8")

    # act: the INSTRUCTIONS only, the same reading the oras test uses - this file argues in prose, and a
    # sweep over the comments would be asking whether the word appears rather than whether the tool is
    # there. `gh` is fetched by the release tarball the same way the docker client is.
    instructions = [line for line in dockerfile.splitlines()
                    if line.strip() and not line.strip().startswith("#")]

    # assert
    assert any("cli/cli/releases/download" in line for line in instructions), instructions
    assert any(line.strip() == "&& gh --version" for line in instructions), instructions


def test_the_gh_version_in_the_image_is_pinned_to_one_exact_release():
    """The "version nobody bumps" objection, answered the only way it can be here.

    docker's pin has two consumers - `simplon.adapters.docker.DOCKER_CLI_VERSION` and the layer - so the test
    above holds them against each other. `gh` has ONE: there is no bootstrap and no version expectation
    anywhere in the kernel, all four call sites reach it through a bare `shutil.which("gh")`, and a
    Python constant mirroring this ARG would be a second source with nothing reading it. So what can
    still be asserted is the property that actually matters - the number is an exact release and not a
    moving target, which is what would make two builds of one commit carry two different tools.
    """
    # arrange
    dockerfile = (ROOT / "src" / "docker" / "simplon" / "Dockerfile").read_text(encoding="utf-8")

    # act
    declared = [line.split("=", 1)[1].strip() for line in dockerfile.splitlines()
                if line.startswith("ARG GH_VERSION=")]

    # assert
    assert len(declared) == 1, declared
    assert re.fullmatch(r"\d+\.\d+\.\d+", declared[0]), declared
    # and nothing reaches for a moving one beside it: `latest` in a download URL is the same defect
    # wearing a different word
    assert "releases/latest" not in dockerfile


def test_oras_is_still_out_of_the_image_because_nothing_measured_asked_for_it():
    # arrange: the other half of si#201's split, asserted because an absence is what a reviewer cannot
    # see. oras is reached only by `release:artifact` and the read-back in `release:image`, it has a
    # provisioning gate that works (`simplon.adapters.oras.ensure_oras`), and it changed no verdict in the
    # both-routes gate run - so the argument si#200 made against baking a tool in still holds for it
    dockerfile = (ROOT / "src" / "docker" / "simplon" / "Dockerfile").read_text(encoding="utf-8")

    # act: the INSTRUCTIONS only - this file argues its decisions in prose, and a sweep that read
    # the comments would be asking whether the word appears rather than whether the tool is there
    instructions = [line for line in dockerfile.splitlines()
                    if line.strip() and not line.strip().startswith("#")]

    # assert
    assert not any("oras" in line.lower() for line in instructions), instructions


def test_the_image_is_built_on_every_push_so_the_dockerfile_cannot_rot():
    # arrange
    steps = _ci_steps()

    # act
    commands = [step.command for step in steps]

    # assert
    assert "build image" in commands


def _release_jobs() -> dict:
    return yaml.safe_load((ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8"))["jobs"]


def test_every_release_publishes_the_image_after_the_wheel_and_ci_never_does():
    """Marco, 2026-10-10: a release publishes the pip package AND the image. Until then the image went out
    on demand, and firn#198 found it four releases stale. CI still only BUILDS it: a push is not a release."""
    # arrange
    job = _release_jobs()["push-image"]
    ci_steps = [step.command for step in _ci_steps()]
    ci_text = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")

    # act
    runs = [step.get("run", "") for step in job["steps"]]

    # assert: after the wheel; since si#789 it builds nothing and pushes what `artifacts` built, and since
    # si#916 the job is derived and waits for `pypi` through the `published` record it consumes
    # si#1170: and every job with a checkout needs `release`, whose output names the commit it checks out
    assert job["needs"] == ["release", "artifacts", "pypi"]
    assert job["permissions"]["packages"] == "write"
    assert not any(r.startswith(("exec ./simplon.sh build image", "exec ./simplon.sh test image")) for r in runs)
    published = next(i for i, r in enumerate(runs)
                     if r.startswith("exec ./simplon.sh release push-image") and "--dry-run" not in r)
    assert job["steps"][published]["if"] == "${{ !inputs.dry_run }}"  # si#491: a rehearsal pushes nothing
    assert "release push-image" not in ci_steps and "release push-image" not in ci_text


def test_the_pin_moves_only_after_the_publish_and_only_through_a_pull_request():
    """si#916: the pin is `release pin-pr`'s, in a derived job of its own that needs the push. What the body does
    (repin.sh on a branch off main, the bot commit, the push, the pull request) is pinned on the body itself in
    `test_release_bodies_pypi_pin`; here, that the workflow runs it after the push and nothing pushes by hand."""
    # arrange
    jobs = _release_jobs()

    # act
    runs = [step.get("run", "") for step in jobs["pin-pr"]["steps"]]
    raw_pushes = [line.strip() for job in jobs.values() for step in job["steps"]
                  for line in str(step.get("run", "")).splitlines() if line.strip().startswith("git push")]

    # assert: after the read-back, on a real run only, from the record push-image hands on
    assert jobs["pin-pr"]["needs"] == ["release", "push-image"]   # si#1170: the commit `release` fixed
    assert 'exec ./simplon.sh release pin-pr --tag "$RELEASE_VERSION"' in runs
    real = runs.index('exec ./simplon.sh release pin-pr --tag "$RELEASE_VERSION"')
    # si#1322: and only where origin, asked again, still has no newer release
    assert jobs["pin-pr"]["steps"][real]["if"] == "${{ !inputs.dry_run && steps.newest.outputs.newest == 'true' }}"
    assert raw_pushes == []


def _repin(tmp_path, *args):
    pin = tmp_path / "image.pin"
    pin.write_text(PIN.read_text(encoding="utf-8"), encoding="utf-8")
    pins = tmp_path / "pins.py"   # a copy: `test_suite_image` says what happens to it
    pins.write_text((ROOT / "src/python/simplon/adapters/pins.py").read_text(encoding="utf-8"), encoding="utf-8")
    result = subprocess.run(["bash", str(ROOT / "src" / "shell" / "image" / "repin.sh"), *args, str(pin), str(pins)],
                            capture_output=True, text=True)
    return result, pin.read_text(encoding="utf-8")


def test_repin_moves_the_reference_and_appends_the_digest_record(tmp_path):
    # act
    result, text = _repin(tmp_path, "ghcr.io/marcozwyssig/simplon:v9.9.9", "sha256:" + "a" * 64)

    # assert: the pin is the new reference, and its record follows the last one and its continuation lines
    assert result.returncode == 0, result.stderr
    assert _reference(text) == "ghcr.io/marcozwyssig/simplon:v9.9.9"
    lines = text.splitlines()
    record = lines.index("#   v9.9.9: digest sha256:" + "a" * 64)
    assert not lines[record + 1].startswith("#     ")


def test_repin_finishes_a_move_that_reached_the_pin_file_alone(tmp_path):
    # arrange
    script = ["bash", str(ROOT / "src" / "shell" / "image" / "repin.sh"), "ghcr.io/marcozwyssig/simplon:v9.9.9", "sha256:" + "a" * 64,
              str(tmp_path / "image.pin"), str(tmp_path / "pins.py")]
    _repin(tmp_path, *script[2:4])
    (tmp_path / "pins.py").write_text((ROOT / "src/python/simplon/adapters/pins.py").read_text(encoding="utf-8"), encoding="utf-8")

    # act
    again = subprocess.run(script, capture_output=True, text=True)

    # assert
    assert again.returncode == 0, again.stderr
    assert '    "simplon": "ghcr.io/marcozwyssig/simplon:v9.9.9@sha256:' + "a" * 64 in (tmp_path / "pins.py").read_text(encoding="utf-8")


def test_repin_onto_what_is_already_pinned_writes_nothing_and_says_so(tmp_path):
    # arrange
    current = _reference(PIN.read_text(encoding="utf-8"))

    # act
    result, text = _repin(tmp_path, current, "sha256:" + "b" * 64)

    # assert: si#916 - "nothing to do" is told by the untouched file, which `release:pin-pr` reads off the
    # tree, and the exit is 0, because nothing failed
    assert result.returncode == 0
    assert "already pins" in result.stdout
    assert text == PIN.read_text(encoding="utf-8")


@pytest.mark.parametrize("ref, digest", [("ghcr.io/marcozwyssig/simplon:latest", "sha256:" + "c" * 64),
                                         ("ghcr.io/marcozwyssig/simplon:v1.0.0", "md5:abc")])
def test_repin_refuses_a_reference_or_digest_of_the_wrong_shape(tmp_path, ref, digest):
    # act
    result, text = _repin(tmp_path, ref, digest)

    # assert
    assert result.returncode == 2
    assert text == PIN.read_text(encoding="utf-8")


def test_the_pin_branch_gets_a_ci_run_because_nothing_a_github_token_pushes_starts_one():
    """si#365: #364, the first pin pull request, carried no `self-build` - a GITHUB_TOKEN push starts no
    workflow. `workflow_dispatch` is the exception, so ci.yml has to accept it and the job has to be allowed
    to use it; `release pin-pr` dispatches it (si#916, pinned on the body in `test_release_bodies_pypi_pin`)."""
    # arrange
    job = _release_jobs()["pin-pr"]

    # act
    ci = yaml.safe_load((ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8"))

    # assert: a job allowed to dispatch, into a workflow that accepts it
    assert job["permissions"]["actions"] == "write"
    # si#787: the manifest writes no `on:` any more, so the trigger is read where it lands - the generated file
    assert "workflow_dispatch" in ci[True]                             # YAML 1.1 reads a bare `on` as True


def test_the_kernel_image_is_published_for_arm64_too_and_ci_builds_amd64_only():
    """si#368: an amd64-only index left a Mac with Apple silicon unable to start the container route."""
    # arrange
    kernel = _manifest()["artifacts"]["kernel"]
    ci_steps = _ci_steps()
    jobs = _release_jobs()
    steps = jobs["artifacts"]["steps"]
    runs = [step.get("run", "") for step in steps]

    # act
    ci_build = next(s for s in ci_steps if s.command == "build image")
    emulator = next(i for i, s in enumerate(steps) if s.get("uses", "").startswith("docker/setup-qemu-action"))
    built = next(i for i, r in enumerate(runs) if r.startswith("exec ./simplon.sh build image"))

    # assert: both declared; CI stays native; the release's `artifacts` job (si#789) registers the emulator
    # before it builds, the `push-image` job needs none, and the pin is the INDEX digest read from the registry,
    # not a local image's (which holds one platform)
    assert kernel["platforms"] == ["linux/amd64", "linux/arm64"]
    assert ci_build.params == {"platform": "linux/amd64"}
    assert emulator < built
    assert steps[emulator]["with"]["image"] == image.BINFMT_IMAGE
    assert not any("setup-qemu-action" in str(s.get("uses", "")) for s in jobs["push-image"]["steps"])
    # si#916: the digest the pin records is the INDEX's, read back from the registry by `release push-image`
    assert "--descriptor" in inspect.getsource(image._read_back_digest)


def test_buildx_is_in_the_image_because_a_container_route_build_needs_buildkit():
    """si#441, from firn#957: on the container route `build toolchain` and `build image` failed with
    "the --mount option requires BuildKit", because the image carried the static docker client and no
    buildx plugin - so a host with docker and no python3 could not run firn's first Quickstart command.
    Earlier route measurements missed it because the toolchain image was already on the daemon. The
    plugin goes where the docker CLI looks for system-wide plugins, so it works for any `--user`.
    """
    # arrange
    dockerfile = (ROOT / "src" / "docker" / "simplon" / "Dockerfile").read_text(encoding="utf-8")

    # act: the INSTRUCTIONS only, as the gh and oras tests read them
    instructions = [line for line in dockerfile.splitlines()
                    if line.strip() and not line.strip().startswith("#")]

    # assert
    assert any("docker/buildx/releases/download" in line for line in instructions), instructions
    assert any("/usr/local/lib/docker/cli-plugins/docker-buildx" in line for line in instructions), \
        instructions
    assert any(line.strip() == "&& docker buildx version" for line in instructions), instructions


def test_the_buildx_version_in_the_image_is_pinned_to_one_exact_release():
    """`gh`'s reason, and not docker's: nothing in the kernel fetches or expects a buildx version, so a
    Python constant mirroring the ARG would be a second source with nothing reading it (si#46). What can
    be asserted is that the number is an exact release, so two builds of one commit carry one plugin."""
    # arrange
    dockerfile = (ROOT / "src" / "docker" / "simplon" / "Dockerfile").read_text(encoding="utf-8")

    # act
    declared = [line.split("=", 1)[1].strip() for line in dockerfile.splitlines()
                if line.startswith("ARG BUILDX_VERSION=")]

    # assert
    assert len(declared) == 1, declared
    assert re.fullmatch(r"\d+\.\d+\.\d+", declared[0]), declared
