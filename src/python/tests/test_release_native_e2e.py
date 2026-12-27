"""si#1321, end to end: the whole derived release of a product whose release command plans everything, one platform of it
on a machine of its own - every step of every job, in order, as rendered.

`Runner` plays what GitHub does: a fresh checkout and temp directory per job, `needs:`, `if:`, `env:`, outputs, and the
actions the workflow uses (checkout, artifact storage, the cache). Everything a `run:` step says is run as it stands.
Origin is a bare repository, the registry a `registry:2` on the loopback, GitHub's API `githubstandin`.

What this does not cover: a second machine. Both jobs run here, linux/arm64 emulated, on one docker daemon, so each job's
images are removed when it ends; BuildKit's cache stays. The runner is played as a GitHub-hosted one, so the steps that
clean a self-hosted machine do not run: they would stop containers this test does not own. AAA.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

import pytest
import yaml

import githubstandin
import test_release_native_platforms as derived
from conftest import docker_is_usable
from simplon.tasks import image, imagefile
from test_image_archive_push_e2e import registry  # noqa: F401  (a fixture)

FOREIGN = "linux/arm64"
pytestmark = pytest.mark.skipif(not docker_is_usable(), reason="no docker daemon here to build an image in")

VERSION = "v0.1.0"
SOURCES = Path(__file__).resolve().parents[1]
#: What the launcher does once it has provisioned: the kernel of this checkout, run on the product.
LAUNCHER = f"""#!/bin/sh
root="$(cd -- "$(dirname -- "$0")" && pwd)"
exec env PYTHONPATH={SOURCES}:{SOURCES}/tests PYTHONDONTWRITEBYTECODE=1 LAUNCH_PRODUCT=demo LAUNCH_ROOT="$root" {sys.executable} -u -m simplon.cli.product "$@"
"""
#: `gh api <path> --jq <one path>` against the stand-in; anything else, `auth token` included, is a `gh` with no login.
GH = f"""#!{sys.executable}
import json, os, sys, urllib.request
if sys.argv[1:2] != ["api"] or not os.environ.get("GH_TOKEN"):
    sys.exit("gh: not logged in")
if sys.argv[-1] == ".actions_caches[].id":    # the clean-up after a cache hand-off, which finds none here
    sys.exit(0)
answer = json.load(urllib.request.urlopen(os.environ["GITHUB_API_URL"] + "/" + sys.argv[2]))
assert sys.argv[3:] == ["--jq", ".workflow_runs[].head_sha"], sys.argv
print("\\n".join(run["head_sha"] for run in answer["workflow_runs"]))
"""
DOCKERFILE = f"""FROM {imagefile.FILE_TEST_IMAGE}
ARG VERSION
RUN printf '#!/bin/sh\\necho "demo %s on $(uname -m)"\\n' "$VERSION" > /app && chmod 0755 /app
"""


def _manifest(address: str, *, handoffs: str = "", red: bool = False) -> str:
    text = derived.PLANNED
    for before, after in (
            ("registry: ghcr.io,", f"registry: \"{address}\","),
            ("path: build/tools }", "path: build/prepared }"),
            ("argv: [make, tools]", "argv: [sh, -c, \"mkdir -p build/prepared && date > build/prepared/made\"]"),
            ("argv: [make]", "argv: [sh, -c, \"mkdir -p build/fixture && date > build/fixture/made\"]"),
            ("test-result: runs-amd64 }, with: { platform: linux/amd64 }",
             "test-result: runs-amd64 }, with: { platform: linux/amd64, argv: /app, expect: \"on x86_64\" }"),
            ("test-result: runs-arm64 }, with: { platform: linux/arm64 }",
             "test-result: runs-arm64 }, with: { platform: linux/arm64, argv: /app, expect: \"on "
             + ("nothing" if red else "aarch64") + "\" }"),
            ("test-result: bin-amd64-check }", "test-result: bin-amd64-check }, with: { expect: demo, timeout: 60 }"),
            ("test-result: bin-arm64-check }", "test-result: bin-arm64-check }, with: { expect: demo, timeout: 60 }")):
        assert before in text, before
        text = text.replace(before, after)
    text = text.replace("busybox:1", imagefile.FILE_TEST_IMAGE)
    return text.replace("runner: {", f"handoffs: {handoffs}\nrunner: {{", 1) if handoffs else text


@pytest.fixture(autouse=True)
def _foreign() -> None:
    verdict, said = image.host_runs(FOREIGN)
    if not verdict:
        pytest.skip(f"this host does not run {FOREIGN}: {said}")


class Nothing(dict):
    """GitHub's answer for a name that is not there: empty, at any depth."""

    def __missing__(self, key: str) -> "Nothing":
        return Nothing()

    def __eq__(self, other: object) -> bool:
        return other == "" if not self else dict.__eq__(self, other)

    def __ne__(self, other: object) -> bool:
        return not self == other

    __hash__ = None  # type: ignore[assignment]


def _nested(value: object) -> object:
    return Nothing({k: _nested(v) for k, v in value.items()}) if isinstance(value, dict) else value


class Runner:
    def __init__(self, workflow: str, tmp: Path, origin: Path, env: dict[str, str], inputs: dict[str, object]) -> None:
        self.jobs = yaml.safe_load(workflow)["jobs"]
        self.tmp, self.origin, self.env, self.inputs = tmp, origin, env, inputs
        self.results: dict[str, dict] = {}
        self.artifacts, self.cache = tmp / "artifacts", tmp / "cache"
        self.cache.mkdir()
        self.said: dict[str, str] = {}
        self.ran: dict[str, list[str]] = {}

    def run(self, after_each) -> dict[str, str]:
        left = dict(self.jobs)
        while left:
            key = next(k for k, job in left.items() if set(self._needs(job)) <= set(self.results))
            job = left.pop(key)
            needed = [self.results[n]["result"] for n in self._needs(job)]
            context = self._context(key)
            if not self._holds(job.get("if"), context, all(each == "success" for each in needed)):
                self.results[key] = {"result": "skipped", "outputs": {}}
                continue
            self.results[key] = self._job(key, job, context)
            after_each(key)
        return {key: each["result"] for key, each in self.results.items()}

    @staticmethod
    def _needs(job: dict) -> list[str]:
        needs = job.get("needs") or []
        return [needs] if isinstance(needs, str) else needs

    def _context(self, key: str) -> dict:
        return {"inputs": self.inputs, "needs": self.results, "steps": {}, "secrets": {"GITHUB_TOKEN": "run-token"},
                "github": {"token": "run-token", "run_id": "77", "run_attempt": "1", "repository_owner": "o", "job": key,
                           "event": {"repository": {"default_branch": "main", "name": "n"}}},
                "runner": {"temp": str(self.tmp / key / "temp"), "environment": "github-hosted", "os": "Linux"}}

    def _value(self, expression: str, context: dict, ok: bool = True) -> object:
        """One GitHub expression, of the few operators and functions a derived workflow writes."""
        known = {"format": lambda text, *a: re.sub(r"\{(\d+)\}", lambda m: str(a[int(m[1])]), text),
                 "always": lambda: True, "success": lambda: ok, "failure": lambda: not ok, "cancelled": lambda: False,
                 "contains": lambda whole, part: part in whole}
        words = {"&&": " and ", "||": " or ", "!": " not ", "true": "True", "false": "False"}
        out = []
        for part in re.findall(r"'(?:[^']|'')*'|&&|\|\||[!=]=|[!()\[\],]|[A-Za-z_][\w.*-]*|\d+|\S", expression):
            if part.startswith("'"):
                out.append(repr(part[1:-1].replace("''", "'")))
            elif part in words or part in known or not re.match(r"[A-Za-z_]", part):
                out.append(words.get(part, part))
            else:
                out.append(f"pick({part!r})")

        def pick(path: str) -> object:
            found = _nested(context)
            for at, name in enumerate(path.split(".")):
                if name == "*":
                    return [each[path.split(".")[at + 1]] for each in found.values()]
                found = found[name]
            return found
        return eval("".join(out), {**known, "pick": pick})  # noqa: S307  (our own rendered workflow)

    def _holds(self, condition: object, context: dict, ok: bool) -> bool:
        if condition is None:
            return ok
        text = str(condition).strip()
        text = text[3:-2] if text.startswith("${{") and text.endswith("}}") else text
        held = bool(self._value(text, context, ok))
        return held and (ok or bool(re.search(r"\b(always|failure|cancelled)\(\)", text)))

    def _filled(self, value: object, context: dict) -> str:
        def one(found: re.Match) -> str:
            got = self._value(found[1], context)
            return {True: "true", False: "false"}[got] if isinstance(got, bool) else "" if got == {} else str(got)
        plain = {True: "true", False: "false"}[value] if isinstance(value, bool) else str(value)
        return re.sub(r"\$\{\{(.*?)\}\}", one, plain, flags=re.S)

    def _job(self, key: str, job: dict, context: dict) -> dict:
        work, temp = self.tmp / key / "work", self.tmp / key / "temp"
        work.mkdir(parents=True)
        temp.mkdir()
        shared = {**self.env, "GITHUB_WORKSPACE": str(work), "RUNNER_TEMP": str(temp), "GITHUB_JOB": key,
                  "RUNNER_TOOL_CACHE": str(self.tmp / key / "tools"),
                  "RUNNER_OS": "Linux", "GITHUB_REPOSITORY": githubstandin.REPO, "GITHUB_RUN_ID": "77",
                  "GITHUB_STEP_SUMMARY": str(temp / "summary"), "GITHUB_ACTIONS": "true",
                  **{k: self._filled(v, context) for k, v in (job.get("env") or {}).items()}}
        ok, said = True, []
        self.ran[key] = []
        for step in job["steps"]:
            if not self._holds(step.get("if"), context, ok):
                context["steps"][step.get("id") or f"skipped {len(self.ran[key])}"] = {"outputs": {}, "outcome": "skipped"}
                continue
            name = str(step.get("name") or step.get("uses") or step.get("run"))
            self.ran[key].append(str(step.get("run") or step.get("uses")).strip())
            with_ = {k: self._filled(v, context) for k, v in (step.get("with") or {}).items()}
            if "uses" in step:
                outputs, code, text = self._action(step["uses"], with_, work, self._path(shared, temp)), 0, ""
            else:
                outputs, code, text = self._shell(step, context, shared, work, temp)
            context["steps"][step.get("id") or name] = {
                "outputs": outputs, "outcome": "success" if code == 0 else "failure"}
            said.append(f"=== {key}: {name} -> {code}\n{text}")
            ok = ok and (code == 0 or bool(step.get("continue-on-error")))
        self.said[key] = "\n".join(said)
        return {"result": "success" if ok else "failure",
                "outputs": {k: self._filled(v, context) for k, v in (job.get("outputs") or {}).items()}}

    def _shell(self, step: dict, context: dict, shared: dict, work: Path, temp: Path) -> tuple[dict, int, str]:
        out = temp / "output"
        out.write_text("", encoding="utf-8")
        env = {**shared, **{k: self._filled(v, context) for k, v in (step.get("env") or {}).items()},
               "GITHUB_OUTPUT": str(out), "GITHUB_PATH": str(temp / "path"), "PATH": self._path(shared, temp)}
        flags = ["-eo", "pipefail"] if step.get("shell") == "bash" else ["-e"]
        done = subprocess.run(["bash", "--noprofile", "--norc", *flags, "-c", self._filled(step["run"], context)],
                              cwd=work / step.get("working-directory", "."), env=env, text=True, timeout=600,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        return dict(line.split("=", 1) for line in out.read_text(encoding="utf-8").splitlines()), done.returncode, done.stdout

    @staticmethod
    def _path(shared: dict, temp: Path) -> str:
        """PATH with what earlier steps added, the last one first."""
        added = (temp / "path").read_text(encoding="utf-8").splitlines() if (temp / "path").exists() else []
        return ":".join([*reversed(added), shared["PATH"]])

    def _action(self, uses: str, with_: dict[str, str], work: Path, path: str) -> dict[str, str]:
        """The cache steps run the tar command of actions/cache on Linux, as test_workflow_cachehandoff.py's stand-in
        does, with the zstd this job has on PATH: what the entry holds is read by the steps after it."""
        action = uses.partition("@")[0]
        if action == "actions/checkout":
            assert not any(work.iterdir())
            subprocess.run(["git", "clone", "-q", str(self.origin), str(work)], check=True)
            subprocess.run(["git", "-C", str(work), "checkout", "-q", "--detach", with_.get("ref") or "origin/main"], check=True)
            return {}
        if action == "actions/upload-artifact":
            store = self.artifacts / with_["name"]
            store.mkdir(parents=True)
            shutil.copy(with_["path"], store)
            return {}
        if action == "actions/download-artifact":
            shutil.copytree(self.artifacts / with_["name"], with_["path"])
            return {}
        if action.startswith("actions/cache/"):
            entry = self.cache / hashlib.sha256((with_["key"] + "\n" + with_["path"]).encode()).hexdigest()
            env = {**os.environ, "PATH": path}
            if action == "actions/cache/save":
                subprocess.run(["tar", "--posix", "-cf", str(entry), "-P", "-C", str(work), with_["path"],
                                "--use-compress-program", "zstdmt"], env=env, check=True)
                return {}
            hit = entry.exists()
            if hit and with_.get("lookup-only") != "true":
                hit = subprocess.run(["tar", "-xf", str(entry), "-P", "-C", str(work), "--use-compress-program", "unzstd"],
                                     env=env).returncode == 0
                assert not (work / with_["path"]).exists(), "the action itself wrote the entry into the checkout"
            return {"cache-hit": "true" if hit else ""}
        raise AssertionError(f"the workflow uses {uses}, which this runner does not play")


def _git(at: Path, *argv: str) -> str:
    return subprocess.run(["git", "-C", str(at), "-c", "user.name=t", "-c", "user.email=t@example.invalid", *argv],
                          check=True, capture_output=True, text=True).stdout.strip()


class Release:
    """One release run: the runner after it, and what origin, the registry and GitHub hold."""

    def __init__(self, tmp: Path, address: str, *, dry_run: bool, handoffs: str = "", red: bool = False) -> None:
        text = _manifest(address, handoffs=handoffs, red=red)
        source, self.origin = tmp / "source", tmp / "origin.git"
        (source / ".github/workflows").mkdir(parents=True)
        workflow = derived._text(text)
        for name, content in {"demo.yaml": text, "demo.sh": LAUNCHER, "Dockerfile": DOCKERFILE, ".gitignore": "build/\n",
                              ".github/workflows/release.yml": workflow}.items():
            (source / name).write_text(content, encoding="utf-8")
        (source / "demo.sh").chmod(0o755)
        subprocess.run(["git", "init", "-q", "-b", "main", str(source)], check=True)
        _git(source, "add", "-A")
        _git(source, "commit", "-qm", "start")
        subprocess.run(["git", "clone", "-q", "--bare", str(source), str(self.origin)], check=True)
        self.head = _git(source, "rev-parse", "HEAD")
        programs, config, home = tmp / "bin", tmp / "docker-config", tmp / "home"
        for each in (programs, config, home):
            each.mkdir()
        (programs / "gh").write_text(GH, encoding="utf-8")
        (programs / "gh").chmod(0o755)
        (config / "config.json").write_text(json.dumps(
            {"auths": {address: {"auth": base64.b64encode(b"any:any").decode()}}}), encoding="utf-8")
        self.github = githubstandin.state(runs=[{
            "id": 1, "head_sha": self.head, "event": "push", "head_branch": "main", "status": "completed", "conclusion": "success",
            "html_url": "https://github.example/run/1"}])
        self.address = address
        api, stop = githubstandin.serve(self.github)
        real = Path(os.environ.get("DOCKER_CONFIG") or Path.home() / ".docker")
        self.runner = Runner(workflow, tmp, self.origin, {
            "PATH": f"{programs}:{os.environ['PATH']}", "HOME": str(home), "DOCKER_CONFIG": str(config),
            "BUILDX_CONFIG": os.environ.get("BUILDX_CONFIG") or str(real / "buildx"), "GITHUB_API_URL": api},
            {"version": VERSION, "dry_run": dry_run, "commit": ""})
        try:
            self.results = self.runner.run(self._another_machine)
        finally:
            stop()

    def _another_machine(self, _job: str) -> None:
        held = subprocess.run(["docker", "image", "ls", "--format", "{{.Repository}}:{{.Tag}}"], check=True,
                              capture_output=True, text=True).stdout.split()
        mine = [each for each in held if each.startswith(f"{self.address}/")]
        if mine:
            subprocess.run(["docker", "image", "rm", "-f", *mine], check=True, capture_output=True)

    @property
    def said(self) -> str:
        return "\n".join(self.runner.said.values())

    def tags(self) -> list[str]:
        return _git(self.origin, "tag", "--list").split()

    def branches(self) -> list[str]:
        return _git(self.origin, "for-each-ref", "--format=%(refname:short)", "refs/heads").split()

    def index(self) -> "dict | None":
        """What the registry serves under the version, None for nothing at all."""
        request = urllib.request.Request(f"http://{self.address}/v2/owner/app/manifests/{VERSION}",
                                         headers={"Accept": "application/vnd.oci.image.index.v1+json"})
        try:
            with urllib.request.urlopen(request, timeout=10) as answer:
                return json.load(answer)
        except urllib.error.HTTPError as absent:
            assert absent.code == 404
            return None

    def pushed(self) -> list[str]:
        with urllib.request.urlopen(f"http://{self.address}/v2/_catalog", timeout=10) as answer:
            return json.load(answer)["repositories"]


@pytest.mark.parametrize("handoffs", ["", "cache"], ids=["artifact-storage", "cache"])
def test_a_real_release_tags_once_and_publishes_both_platforms_under_one_tag(tmp_path, registry, handoffs):  # noqa: F811
    done = Release(tmp_path, registry, dry_run=False, handoffs=handoffs)

    assert set(done.results.values()) == {"success"}, done.said
    # The cache route names the artifact alone, because each job hands on under an output of its own.
    part = "app-oci" if handoffs else f"app-oci@{derived.BEFORE}"
    assert f"=== release: Take {part} into build/cells/{derived.BEFORE} -> 0" in done.said
    assert ("=== release: See that this machine keeps app-oci whole -> 0" in done.said) == bool(handoffs)
    assert done.tags() == [VERSION] and _git(done.origin, "rev-parse", f"{VERSION}^{{commit}}") == done.head
    index = done.index()
    assert index is not None and sorted(
        m["platform"]["architecture"] for m in index["manifests"] if m["platform"]["os"] != "unknown") == ["amd64", "arm64"]
    [released] = done.github["releases"]
    assert not released["draft"]
    assert {"app-amd64", "app-arm64"} <= {each["name"] for each in done.github["assets"]}
    order = [each for each in done.runner.ran["release"] if "release push" in each or "./demo.sh release tag" in each]
    assert ["--dry-run" in order[0], "release tag" in order[1], "--dry-run" in order[2]] == [True, True, False]


@pytest.mark.parametrize("handoffs", ["", "cache"], ids=["artifact-storage", "cache"])
def test_a_dry_run_joins_the_parts_and_leaves_nothing_anywhere(tmp_path, registry, handoffs):  # noqa: F811
    done = Release(tmp_path, registry, dry_run=True, handoffs=handoffs)

    assert set(done.results.values()) == {"success"}, done.said
    assert [each for each in done.runner.ran["release"] if "release push" in each] == [
        'exec ./demo.sh release push --tag "$RELEASE_VERSION" --dry-run']
    assert (done.tags(), done.branches(), done.pushed(), done.github["releases"]) == ([], ["main"], [], [])


def test_a_red_test_on_the_other_machine_stops_the_release_before_anything_is_out(tmp_path, registry):  # noqa: F811
    done = Release(tmp_path, registry, dry_run=False, red=True)

    assert done.results == {"commit": "success", derived.BEFORE: "failure", "release": "skipped"}, done.said
    assert (done.tags(), done.branches(), done.pushed(), done.github["releases"]) == ([], ["main"], [], [])
