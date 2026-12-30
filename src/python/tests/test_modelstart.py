"""si#1333: a product whose manifest is a firn model, started by `simplon.adapters.modelstart`.

`docker` is a script on PATH here, so each failure is staged in docker's own words (measured with docker 29.10.2)
and no test needs a daemon. What the real image does with a real model is `test_modelstart_e2e.py`.
"""
import hashlib
import json
import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest
import yaml

from simplon.adapters import docker, modelstart
from simplon.kernel import limits
from simplon.manifest import context, modelfiles
from simplon.tasks import manifestmodel

import ownmanifest

ROOT = Path(__file__).resolve().parents[3]
SRC = ROOT / "src" / "python"

#: The smallest manifest a kernel loads, and the one the fake firn answers with.
MANIFEST = """product: demo
words: 2
ci:
  test:
    tasks:
      unit: { command: "test:suite", level: unit, type: functional, with: { paths: [tests], requirements: r.txt } }
"""

#: What the fake client does, by the verb it was called with; `calls` records every line it got.
_CLIENT = """#!/bin/sh
echo "$*" >> "$FAKE/calls"
case "$1" in
  run) [ -t 0 ] || cat > "$FAKE/stdin"
       n=$(cat "$FAKE/runs" 2>/dev/null || echo 0); echo $((n + 1)) > "$FAKE/runs"
       [ -f "$FAKE/run.$n" ] && . "$FAKE/run.$n" || . "$FAKE/run" ;;
  version) . "$FAKE/version" ;;
  image) . "$FAKE/image" ;;
  pull) . "$FAKE/pull" ;;
  info|events) [ ! -f "$FAKE/$1" ] || . "$FAKE/$1" ;;
esac
exit 0
"""


class Client:
    """The staged docker: `says` sets what one verb does, `lines` is what it was asked."""

    def __init__(self, home: Path) -> None:
        self.home = home
        for verb in ("run", "version", "image", "pull"):
            self.says(verb, "exit 0")
        self.answers(MANIFEST)

    def says(self, verb: str, script: str) -> None:
        (self.home / verb).write_text(script + "\n", encoding="utf-8")

    def answers(self, manifest: str) -> None:
        (self.home / "answer").write_text(manifest, encoding="utf-8")
        self.says("run", 'cat "$FAKE/answer"; exit 0')

    def lines(self, verb: str) -> list[str]:
        calls = self.home / "calls"
        said = calls.read_text(encoding="utf-8").splitlines() if calls.exists() else []
        return [line for line in said if line.split()[0] == verb]


@pytest.fixture
def client(tmp_path, monkeypatch):
    home, tools = tmp_path / "fake", tmp_path / "bin"
    home.mkdir()
    tools.mkdir()
    (tools / "docker").write_text(_CLIENT, encoding="utf-8")
    (tools / "docker").chmod(0o755)
    monkeypatch.setenv("FAKE", str(home))
    monkeypatch.setenv("PATH", f"{tools}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.delenv(docker.DOCKER_BOOTSTRAP_ENV, raising=False)
    return Client(home)


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    """No result from outside, none left behind, and no signal handler or exit hook in the test process."""
    monkeypatch.setenv(modelstart.RESULT_ENV, "")
    monkeypatch.setenv(modelstart.SAID_ENV, "")
    for name in ("DELIVERY_HOST_ROOT", "DELIVERY_MOUNT_ROOT", context.ROOT_ENV, context.MANIFEST_ENV):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(modelstart, "_remove_at_the_end", lambda: None)
    monkeypatch.setattr(modelstart, "_texts", {})
    monkeypatch.setattr(modelstart, "_refusals", {})
    monkeypatch.setattr(modelstart, "_written", [])
    monkeypatch.setattr(modelfiles, "kernel_files",
                        lambda: modelfiles.KernelFiles({"firn.toml": b'name = "m"\n'}, "out/manifest.yaml"))


@pytest.fixture
def product(tmp_path):
    root = tmp_path / "demo"
    (root / "src" / "firn" / "delivery").mkdir(parents=True)
    (root / "src" / "firn" / "delivery" / "demo.firn").write_text("package demo\n", encoding="utf-8")
    (root / "demo.sh").write_text("", encoding="utf-8")
    return context.ProductContext.resolve("demo", root, root / "demo.yaml")


def _another_process() -> None:
    """Forget what this process knows, as a child of it knows nothing but the environment."""
    modelstart._texts.clear()
    modelstart._refusals.clear()


def _refusal(product) -> str:
    with pytest.raises(context.ManifestUnreadable) as refused:
        product.manifest_data()
    return str(refused.value)


# ---- one start, and what it is handed --------------------------------------------------------------


def test_the_manifest_comes_from_firn_and_one_process_starts_it_once(client, product):
    assert product.manifest_data() == yaml.safe_load(MANIFEST)
    assert product.manifest().argv_for("test unit") == ("test", "unit")
    assert product.manifest_text() == MANIFEST
    assert len(client.lines("run")) == 1
    assert client.lines("pull") == client.lines("version") == []       # a start that works asks nothing else


def test_firn_gets_the_model_and_the_kernels_files_on_stdin_and_nothing_is_mounted(client, product):
    import base64
    import io
    import tarfile

    (product.root / "src" / "firn" / "delivery" / "firn.toml").write_text("the editor's", encoding="utf-8")
    product.manifest_data()

    line = client.lines("run")[0]
    assert " -v" not in line and "--mount" not in line and "--network none" in line and "--pull never" in line
    sent = tarfile.open(fileobj=io.BytesIO(base64.b64decode((client.home / "stdin").read_bytes())))
    assert sent.getnames() == ["firn.toml", "src/firn/delivery/demo.firn"]
    assert sent.extractfile("firn.toml").read() == b'name = "m"\n'


def test_a_child_takes_its_parents_result_and_starts_nothing(client, product):
    product.manifest_data()
    client.answers("product: later\nwords: 2\n")
    _another_process()
    assert product.manifest_data()["product"] == "demo"
    assert len(client.lines("run")) == 1


def test_the_result_is_a_file_of_its_own_below_the_output_root_for_its_owner_alone(client, product):
    client.answers(MANIFEST + "output: made\n")
    product.manifest_data()
    said = json.loads(os.environ[modelstart.RESULT_ENV])
    first = product.root / said["path"]
    assert first.parent == product.root / "made" / "run"
    assert first.stat().st_mode & 0o777 == 0o600
    assert hashlib.sha256(first.read_bytes()).hexdigest() == said["sha256"]
    modelstart.hand_over("demo", product.root, MANIFEST + "output: made\n")
    assert json.loads(os.environ[modelstart.RESULT_ENV])["path"] != said["path"]


def test_an_altered_result_is_refused_and_firn_is_not_asked_instead(client, product):
    product.manifest_data()
    path = product.root / json.loads(os.environ[modelstart.RESULT_ENV])["path"]
    path.write_text(MANIFEST + "# another\n", encoding="utf-8")
    _another_process()
    said = _refusal(product)
    assert f"{path} is not the manifest this run began with" in said and "sha256" in said
    assert len(client.lines("run")) == 1


@pytest.mark.parametrize("value", ["{", "[]", '{"product": "demo"}'])
def test_a_result_variable_that_no_kernel_wrote_is_refused(client, product, monkeypatch, value):
    monkeypatch.setenv(modelstart.RESULT_ENV, value)
    assert "is not what a kernel hands its children" in _refusal(product)
    assert client.lines("run") == []


@pytest.mark.parametrize("other", ["another product", "another checkout"])
def test_another_product_or_checkout_starts_its_own(client, product, tmp_path, other):
    product.manifest_data()
    name = "other" if other == "another product" else "demo"
    root = tmp_path / "elsewhere"
    (root / "src" / "firn" / "delivery").mkdir(parents=True)
    (root / "src" / "firn" / "delivery" / "x.firn").write_text("package x\n", encoding="utf-8")
    client.answers("product: second\nwords: 2\n")
    _another_process()
    assert context.ProductContext.resolve(name, root, root / f"{name}.yaml").manifest_data() == {"product": "second", "words": 2}
    assert len(client.lines("run")) == 2


def test_a_step_that_cleans_the_output_root_costs_a_start_and_not_the_run(client, product):
    product.manifest_data()
    (product.root / json.loads(os.environ[modelstart.RESULT_ENV])["path"]).unlink()
    _another_process()
    assert product.manifest_data() == yaml.safe_load(MANIFEST)
    assert len(client.lines("run")) == 2


def test_a_model_that_changed_after_a_clean_step_is_not_mixed_into_the_run(client, product):
    product.manifest_data()
    (product.root / json.loads(os.environ[modelstart.RESULT_ENV])["path"]).unlink()
    client.answers("product: demo\nwords: 2\n")
    _another_process()
    assert "the model of demo changed while this run was going on" in _refusal(product)


# ---- the manifest from another job of the run (si#1458) ----------------------------------------------


def _committed(root: Path) -> None:
    for words in (("init", "-q"), ("add", "."), ("-c", "user.name=t", "-c", "user.email=t@t.invalid", "commit", "-qm", "c")):
        subprocess.run(["git", "-C", str(root), *words], check=True)


@pytest.fixture
def handed(client, product, tmp_path, monkeypatch):
    """The checkout of a job that takes the manifest: a clone of the one where another job wrote it, and nothing known here
    but what the workflow says. `client` answers another manifest from then on, so a start of firn would show."""
    _committed(product.root)
    path = modelstart.for_another_job("demo", product.root)
    there = tmp_path / "cell"
    subprocess.run(["git", "clone", "-q", str(product.root), str(there)], check=True)
    (there / modelstart.HANDED_DIR).mkdir(parents=True)
    shutil.copy2(path, there / modelstart.HANDED_FILE)
    monkeypatch.setenv(modelstart.RESULT_ENV, modelstart.from_job(
        "demo", "delivery-model", hashlib.sha256(path.read_bytes()).hexdigest()))
    client.answers("product: later\nwords: 2\n")
    (client.home / "calls").unlink()
    _another_process()
    return context.ProductContext.resolve("demo", there, there / "demo.yaml")


def test_a_job_takes_the_manifest_another_job_made_and_starts_no_firn(client, handed):
    # act
    first = handed.manifest_text()
    _another_process()
    of_a_child = handed.manifest_text()

    # assert
    assert first == of_a_child == MANIFEST
    assert client.lines("run") == []


@pytest.mark.parametrize("text", ["no json", "[]", "3", "{}", '{"manifest": 3}', "\udcff"])
def test_a_handed_file_of_another_form_is_refused_with_a_sentence(client, handed, monkeypatch, text):
    # arrange: the checksum is the one the other job says
    data = text.encode("utf-8", "surrogateescape")
    (handed.root / modelstart.HANDED_FILE).write_bytes(data)
    monkeypatch.setenv(modelstart.RESULT_ENV, modelstart.from_job("demo", "delivery-model", hashlib.sha256(data).hexdigest()))

    # act / assert
    with pytest.raises(context.ManifestUnreadable, match="is not the form a manifest is handed on in"):
        handed.manifest_text()
    assert client.lines("run") == []


def test_a_windows_checkout_of_the_same_commit_takes_it_too(client, handed):
    """core.autocrlf writes CRLF there, and the model is the same."""
    model = handed.root / "src" / "firn" / "delivery" / "demo.firn"
    model.write_bytes(model.read_bytes().replace(b"\n", b"\r\n"))

    # act / assert
    assert handed.manifest_text() == MANIFEST


def test_what_is_handed_on_leaves_the_tree_as_git_sees_it(product, client):
    """A file git shows would stamp a build of that tree as changed."""
    # arrange
    _committed(product.root)

    # act
    modelstart.for_another_job("demo", product.root)

    # assert
    shown = subprocess.run(["git", "-C", str(product.root), "status", "--porcelain", "--", modelstart.HANDED_DIR],
                           check=True, capture_output=True, text=True).stdout
    assert shown == ""


def _missing(product, monkeypatch):
    (product.root / modelstart.HANDED_FILE).unlink()


def _altered(product, monkeypatch):
    path = product.root / modelstart.HANDED_FILE
    path.write_text(path.read_text().replace("unit", "other"), encoding="utf-8")


def _no_checksum(product, monkeypatch):
    monkeypatch.setenv(modelstart.RESULT_ENV, modelstart.from_job("demo", "delivery-model", ""))


def _another_commit(product, monkeypatch):
    (product.root / "readme").write_text("x", encoding="utf-8")
    _committed(product.root)


def _another_model(product, monkeypatch):
    (product.root / "src" / "firn" / "delivery" / "more.firn").write_text("package more\n", encoding="utf-8")


def _another_kernel(product, monkeypatch):
    monkeypatch.setattr(modelfiles, "kernel_files",
                        lambda: modelfiles.KernelFiles({"firn.toml": b'name = "n"\n'}, "out/manifest.yaml"))


def _another_firn(product, monkeypatch):
    pin = product.root / context.IMAGE_PIN
    pin.write_text("ghcr.io/o/firn:v0.0.1\n", encoding="utf-8")


def _no_git(product, monkeypatch):
    shutil.rmtree(product.root / ".git")


@pytest.mark.parametrize("change, said", [
    (_missing, "the manifest of demo is not at"),
    (_altered, "is not the manifest the job 'delivery-model' made"),
    (_no_checksum, "and that job says none"),
    (_another_commit, "was made from another commit"),
    (_another_model, "was made from another model"),
    (_another_kernel, "was made from another simplon"),
    (_another_firn, "was made from another firn: " + modelstart.FIRN_IMAGE),
    (_no_git, "is at is not known"),
], ids=lambda value: getattr(value, "__name__", ""))
def test_a_manifest_that_is_not_this_checkouts_is_refused_and_firn_is_not_started(client, handed, monkeypatch, change, said):
    # arrange
    change(handed, monkeypatch)

    # act
    refused = _refusal(handed)

    # assert
    assert said in refused
    assert client.lines("run") == []


def test_only_a_product_with_a_model_hands_its_manifest_on(tmp_path, monkeypatch, capsys):
    # arrange
    (tmp_path / "demo.yaml").write_text(MANIFEST, encoding="utf-8")
    monkeypatch.setattr(context, "_current", context.ProductContext.resolve("demo", tmp_path, tmp_path / "demo.yaml"))

    # act
    rc = manifestmodel.show(hand_on=True)

    # assert
    assert rc == 1 and not (tmp_path / modelstart.HANDED_DIR).exists()
    assert "there is nothing to hand on" in "".join(capsys.readouterr())


def test_the_two_routes_name_one_checkout_the_same_way(product, monkeypatch):
    outside = modelstart._host_side(product.root)
    monkeypatch.setenv("DELIVERY_HOST_ROOT", str(product.root))
    monkeypatch.setenv("DELIVERY_MOUNT_ROOT", "/src")
    assert modelstart._host_side(Path("/src")) == outside


def test_an_output_root_nobody_can_write_is_said_and_the_command_still_runs(client, product, capsys):
    (product.root / "build").write_text("a file", encoding="utf-8")
    assert product.manifest_data() == yaml.safe_load(MANIFEST)
    assert "every command it starts runs firn again" in capsys.readouterr().err
    assert os.environ[modelstart.RESULT_ENV] == ""


def test_a_suite_hands_a_ready_result_over_and_starts_no_firn(client, product):
    modelstart.hand_over("demo", product.root, MANIFEST)
    assert product.manifest_data() == yaml.safe_load(MANIFEST)
    _another_process()                                              # and so does every command the suite starts
    assert product.manifest_data() == yaml.safe_load(MANIFEST)
    assert (client.home / "calls").exists() is False


# ---- every failure has its own message -------------------------------------------------------------

_ABSENT = 'echo "docker: Error response from daemon: No such image: x" >&2; exit 125'


def test_docker_missing(client, product, monkeypatch, tmp_path):
    empty = tmp_path / "empty"
    empty.mkdir()
    monkeypatch.setenv("PATH", str(empty))
    said = _refusal(product)
    assert "docker is missing" in said and "Install docker" in said and "src/firn/delivery" in said


def test_docker_not_running(client, product):
    client.says("run", 'echo "failed to connect to the docker API at unix:///nope" >&2; exit 1')
    client.says("version", "exit 1")
    said = _refusal(product)
    assert "docker is installed but not running" in said and "unix:///nope" in said


def test_a_docker_this_user_may_not_use_is_not_called_stopped(client, product):
    client.says("run", 'echo "permission denied while trying to connect to the docker API" >&2; exit 1')
    client.says("version", "exit 1")
    said = _refusal(product)
    assert "docker is running, but this user may not use it" in said and "not running" not in said


@pytest.mark.parametrize("words, expected", [
    ("Error response from daemon: error from registry: unauthorized", "ghcr.io refused the pull of ghcr.io/"),
    ('Error response from daemon: failed to resolve reference "x": x: not found', "does not exist; this version"),
    ('Error: failed to do request: Head "https://ghcr.io/v2/": dial tcp: lookup ghcr.io: no such host',
     "is not on this machine and its registry is not reachable; the first start needs the network"),
    ("Error: disk quota exceeded", "could not be pulled. docker says: Error: disk quota exceeded"),
])
def test_an_image_that_cannot_be_had(client, product, monkeypatch, tmp_path, words, expected):
    monkeypatch.setenv("DOCKER_CONFIG", str(tmp_path))
    client.says("run", _ABSENT)
    client.says("image", "exit 1")
    client.says("pull", f"echo '{words}' >&2; exit 1")
    said = _refusal(product)
    assert expected in said and modelstart.FIRN_IMAGE in said
    assert len(client.lines("pull")) == len(client.lines("run")) == 1


def test_a_missing_tag_names_the_products_own_pin(client, product):
    (product.root / context.IMAGE_PIN).write_text("ghcr.io/x/firn:v9\n", encoding="utf-8")
    client.says("run", _ABSENT)
    client.says("image", "exit 1")
    client.says("pull", "echo 'ghcr.io/x/firn:v9: not found' >&2; exit 1")
    assert f"the pin is in {product.root / context.IMAGE_PIN}" in _refusal(product)


def test_an_image_not_there_yet_is_pulled_once_and_said_on_stderr(client, product, capsys):
    (client.home / "run.0").write_text(_ABSENT + "\n", encoding="utf-8")
    client.says("image", "exit 1")
    assert product.manifest_data() == yaml.safe_load(MANIFEST)
    said = capsys.readouterr()
    assert "pulling" in said.err and said.out == ""
    assert client.lines("pull") == [f"pull --quiet {modelstart.FIRN_IMAGE}"] and len(client.lines("run")) == 2


def test_a_wrong_model_says_what_firn_says_with_the_path_in_the_checkout(client, product):
    client.says("run", "printf \"error[E200]: cannot resolve 'x'\\n --> src/firn/delivery/demo.firn:4:3\\n --> "
                       "m2/model/simplon/a.firn:1:1\\n\" >&2; exit 101")
    said = _refusal(product)
    assert "the model of demo is wrong" in said and "error[E200]: cannot resolve 'x'" in said
    assert "--> src/firn/delivery/demo.firn:4:3" in said and "--> m2/model/simplon/a.firn:1:1" in said


def test_a_firn_that_hangs_is_stopped_at_its_limit(client, product, monkeypatch):
    assert limits.FIRN_START <= 60 < limits.DOCKER_PULL
    monkeypatch.setattr(limits, "FIRN_START", 0.3)
    client.says("run", "exec sleep 30")
    began = time.monotonic()
    assert "firn gave no answer after 0.3 s and was stopped" in _refusal(product)
    assert time.monotonic() - began < 15
    name = client.lines("run")[0].split("--name ")[1].split()[0]
    assert client.lines("rm") == [f"rm -f {name}"]


@pytest.mark.parametrize("script, expected", [
    ("exit 99", "holds no simplon.manifest.Product"),
    ("exit 0", "holds no simplon.manifest.Product"),
    ("echo boom >&2; exit 107", "firn ended with exit code 7"),
    ("echo no-tar >&2; exit 98", "the container of firn ended with exit code 98"),
    ("echo killed >&2; exit 137", "the container of firn ended with exit code 137"),
    ("echo no-shell >&2; exit 127", "the container of firn ended with exit code 127"),
])
def test_any_other_end_is_a_failure_too(client, product, script, expected):
    client.says("run", script)
    assert expected in _refusal(product)


def test_a_failure_is_answered_the_same_way_again_and_no_older_result_is_used(client, product):
    client.says("run", "echo wrong >&2; exit 101")
    first = _refusal(product)
    client.answers(MANIFEST)
    assert _refusal(product) == first
    assert len(client.lines("run")) == 1 and os.environ[modelstart.RESULT_ENV] == ""


def test_a_kernel_without_the_files_for_firn_says_so(client, product, monkeypatch):
    def missing():
        raise RuntimeError("no metamodel in /somewhere")
    monkeypatch.setattr(modelfiles, "kernel_files", missing)
    assert "the model of demo cannot be read: no metamodel in /somewhere" in _refusal(product)


# ---- which form a product has, and which image -----------------------------------------------------


def test_a_product_on_yaml_starts_no_firn(client, tmp_path):
    (tmp_path / "demo.yaml").write_text(MANIFEST, encoding="utf-8")
    code = ("import sys; from pathlib import Path; from simplon.manifest import context\n"
            "ctx = context.bootstrap('demo', Path(sys.argv[1])); ctx.manifest(); ctx.manifest_data()\n"
            "assert ctx.start_image() is None and ctx.manifest_text()\n"
            "assert 'simplon.adapters.modelstart' not in sys.modules\n")
    subprocess.run([sys.executable, "-c", code, str(tmp_path)], check=True, env={**os.environ, "PYTHONPATH": str(SRC)})
    assert not (client.home / "calls").exists()


def test_a_yaml_and_a_model_together_are_refused_everywhere_with_both_paths(client, product):
    written = product.root / "demo.yaml"
    written.write_text(MANIFEST, encoding="utf-8")
    both = context.ProductContext.resolve("demo", product.root, written)
    for ask in (both.manifest_data, both.manifest, both.manifest_text, both.start_image, product.manifest_data):
        with pytest.raises(context.ManifestUnreadable) as refused:
            ask()
        assert str(written) in str(refused.value) and str(product.root / "src" / "firn" / "delivery") in str(refused.value)
    assert client.lines("run") == []


def test_delivery_manifest_still_names_another_file(client, product, monkeypatch, tmp_path):
    ready = tmp_path / "ready.yaml"
    ready.write_text("product: ready\nwords: 2\n", encoding="utf-8")
    monkeypatch.setenv(context.MANIFEST_ENV, str(ready))
    ctx = context.ProductContext.resolve("demo", product.root, product.root / "demo.yaml")
    assert ctx.manifest_data() == {"product": "ready", "words": 2} and client.lines("run") == []


def test_the_launcher_marks_the_root_where_there_is_no_yaml(product, monkeypatch):
    monkeypatch.setattr(context, "_current", None)
    deep = product.root / "deploy" / "orchestrator"
    deep.mkdir(parents=True)
    found = context.bootstrap("demo", deep)
    assert (found.root, found.manifest_path) == (product.root, product.root / "src" / "firn" / "delivery" / "demo.firn")


def test_a_launcher_with_neither_gets_the_message_it_always_got(tmp_path):
    (tmp_path / "demo.sh").write_text("", encoding="utf-8")
    with pytest.raises(RuntimeError) as refused:
        context.bootstrap("demo", tmp_path)
    assert str(refused.value) == (f"demo: cannot locate 'demo.yaml' walking up from {tmp_path}; "
                                  "is the checkout intact?")


def test_the_model_file_named_in_messages_is_one_that_exists(product):
    model = product.root / "src" / "firn" / "delivery"
    (model / "a.firn").write_text("", encoding="utf-8")
    assert context.model_path("demo", product.root) == model / "demo.firn"
    (model / "demo.firn").unlink()
    assert context.model_path("demo", product.root) == model / "a.firn"


def test_a_model_at_the_old_place_is_refused_with_the_new_one_named(client, product, monkeypatch):
    # si#1365: read as "no model" it would be a checkout with no manifest
    old = product.root / "delivery" / "model"
    old.parent.mkdir()
    (product.root / "src" / "firn" / "delivery").rename(old)
    monkeypatch.setattr(context, "_current", None)
    for ask in (lambda: context.bootstrap("demo", product.root), product.manifest_data,
                lambda: context.ProductContext.resolve("demo", product.root, product.root / "demo.yaml")):
        with pytest.raises(context.ManifestUnreadable) as refused:
            ask()
        assert "git mv delivery/model src/firn/delivery" in str(refused.value)
    assert client.lines("run") == []


def test_files_left_at_the_old_place_beside_a_model_are_refused_too(client, product):
    old = product.root / "delivery" / "model" / "more.firn"
    old.parent.mkdir(parents=True)
    old.write_text("package demo.more\n", encoding="utf-8")
    assert "delivery/model" in _refusal(product) and client.lines("run") == []


def test_a_product_on_yaml_keeps_a_firn_project_of_its_own_at_the_old_place(client, tmp_path):
    (tmp_path / "delivery" / "model").mkdir(parents=True)
    (tmp_path / "delivery" / "model" / "own.firn").write_text("package own\n", encoding="utf-8")
    (tmp_path / "demo.yaml").write_text(MANIFEST, encoding="utf-8")
    ctx = context.ProductContext.resolve("demo", tmp_path, tmp_path / "demo.yaml")
    assert ctx.manifest_data() == yaml.safe_load(MANIFEST) and client.lines("run") == []


def test_a_pin_at_the_old_place_is_refused_and_not_passed_over(client, product):
    # passed over, the start would run the kernel's firn in place of the one the product names
    old = product.root / "delivery" / "firn.pin"
    old.parent.mkdir()
    old.write_text("ghcr.io/x/firn:v2\n", encoding="utf-8")
    said = _refusal(product)
    assert str(old) in said and context.IMAGE_PIN in said and client.lines("run") == []


# ---- the metamodel for the editor ------------------------------------------------------------------


def _kernel_with(monkeypatch, content: bytes) -> None:
    monkeypatch.setattr(modelfiles, "kernel_files", lambda: modelfiles.KernelFiles(
        {"firn.toml": b"", "m2/firn.toml": content}, "out/manifest.yaml"))


def test_a_start_puts_the_metamodel_below_build_even_when_the_model_is_wrong(client, product, monkeypatch):
    _kernel_with(monkeypatch, b"the kernel's")
    client.says("run", "echo wrong >&2; exit 101")
    assert "is wrong" in _refusal(product)
    assert (product.root / modelfiles.STAGED / "m2" / "firn.toml").read_bytes() == b"the kernel's"


def test_a_metamodel_that_cannot_be_put_there_costs_a_line_and_not_the_run(client, product, monkeypatch, capsys):
    _kernel_with(monkeypatch, b"the kernel's")
    (product.root / "build" / "firn").mkdir(parents=True)
    (product.root / modelfiles.STAGED).write_text("a file in the way", encoding="utf-8")
    assert product.manifest_data() == yaml.safe_load(MANIFEST)
    assert "firn's editor" in capsys.readouterr().err


def test_another_products_model_is_read_without_writing_into_it(client, product):
    before = sorted(product.root.rglob("*"))
    modelstart.generated("demo", product.root)
    assert sorted(product.root.rglob("*")) == before


def test_the_kernels_firn_is_the_one_its_own_model_is_checked_with(client, product):
    pinned = {word.strip('",') for word in ownmanifest.TEXT.split()
              if word.strip('",').startswith("ghcr.io/marcozwyssig/firn:")}
    assert pinned == {modelstart.FIRN_IMAGE} == {product.start_image()}


def test_a_product_names_another_image_in_its_pin_file(client, product):
    (product.root / context.IMAGE_PIN).write_text("# why\n\nghcr.io/x/firn:v2\n", encoding="utf-8")
    assert product.start_image() == "ghcr.io/x/firn:v2"
    product.manifest_data()
    assert " ghcr.io/x/firn:v2 " in client.lines("run")[0]


@pytest.mark.parametrize("pin, expected", [("# only a comment\n", "names no image"), ("", "names no image"),
                                           ("ghcr.io/x/firn\n", "must pin a version"),
                                           ("ghcr.io/x/firn:latest\n", "not the moving tag 'latest'")])
def test_a_pin_file_without_a_version_is_refused_and_named(client, product, pin, expected):
    path = product.root / context.IMAGE_PIN
    path.write_text(pin, encoding="utf-8")
    with pytest.raises(context.ManifestUnreadable) as refused:
        product.start_image()
    assert expected in str(refused.value) and str(path) in str(refused.value)
    assert expected in _refusal(product) and client.lines("run") == []


# ---- what firn says about a model it accepts ----------------------------------------------------------------

#: firn v0.27.1's own words, measured: the warning on stdout, which the script sends to stderr, then the tally.
_WARNED = """warning[W200]: 'demo.old' is an old name of 'demo.new'
  --> src/firn/delivery/demo.firn:13:7
   |
13 |       depends_on = demo.old
   |       ^^^^^^^^^^^^^^^^^^^^^
   |
"""
_TALLY = ("1 output file: 1 written, 0 unchanged, 0 up to date; 0 deleted, 0 kept; 0 not overwritten, 0 not written, "
          "0 not deleted; 1 template run\n")


def _says(client, words: str) -> None:
    (client.home / "words").write_text(words, encoding="utf-8")
    client.says("run", 'cat "$FAKE/words" >&2; cat "$FAKE/answer"; exit 0')


def test_a_warning_is_shown_on_stderr_whole_with_the_path_in_the_checkout(client, product, capsys):
    _says(client, _WARNED + _TALLY)
    assert product.manifest_data() == yaml.safe_load(MANIFEST)
    said = capsys.readouterr()
    assert said.out == ""
    assert "firn accepts the model of demo and says" in said.err and "output file" not in said.err
    assert "warning[W200]" in said.err and "--> src/firn/delivery/demo.firn:13:7" in said.err
    assert "13 |       depends_on = demo.old" in said.err


def test_a_model_with_nothing_wrong_says_nothing(client, product, capsys):
    _says(client, _TALLY)
    product.manifest_data()
    assert capsys.readouterr().err == ""


def test_words_the_kernel_does_not_know_are_shown_rather_than_dropped(client, product, capsys):
    _says(client, "caution: another firn, another word\n" + _TALLY)
    product.manifest_data()
    assert "caution: another firn, another word" in capsys.readouterr().err


def test_a_child_repeats_no_warning_even_where_it_runs_firn_again(client, product, capsys):
    import shutil
    _says(client, _WARNED + _TALLY)
    product.manifest_data()
    assert capsys.readouterr().err.count("W200") == 1
    _another_process()
    product.manifest_data()
    shutil.rmtree(product.root / "build")          # a `clean` step
    _another_process()
    product.manifest_data()
    assert len(client.lines("run")) == 2 and "W200" not in capsys.readouterr().err


# ---- the commands that touch the manifest as a file ------------------------------------------------


def test_show_prints_the_manifest_and_nothing_else(client, product, monkeypatch, capsys):
    from simplon.tasks import manifestmodel
    monkeypatch.setattr(context, "_current", product)
    assert manifestmodel.show() == 0
    assert capsys.readouterr().out == MANIFEST


@pytest.mark.parametrize("limit, verb, answer, said", [
    (None, "info", f'echo "1048576 false {os.uname().release}"', "cannot limit"),
    (48 * 1024 * 1024, "events", "echo oom; echo die 137", "48 MiB")], ids=["docker cannot limit", "memory ran out"])
def test_show_prints_the_manifest_alone_when_the_memory_is_spoken_of(client, product, monkeypatch, capsys, limit, verb, answer, said):
    """si#1428: firn's container is started by every command of such a product, and both warnings came before the YAML."""
    from simplon.tasks import manifestmodel
    monkeypatch.setattr(context, "_current", product)
    monkeypatch.setattr(docker, "_memory", limit)
    client.says(verb, answer)
    assert manifestmodel.show() == 0
    printed = capsys.readouterr()
    assert printed.out == MANIFEST and said in printed.err


def test_a_model_whose_carrier_is_a_virtual_machine_is_refused(client, product):
    """si#1423: what firn makes is read by the same reader as a YAML."""
    from simplon.manifest import environments
    client.answers(MANIFEST + "carriers:\n  lab: { proxmox: { node: pve1, kind: vm } }\n")
    with pytest.raises(ValueError, match="A carrier is an LXC today"):
        environments.parse_data(product.manifest_data(), valid_backends=())


def test_a_re_render_of_the_launchers_reads_the_model(client, product):
    from simplon.tasks import launchers
    client.answers(MANIFEST.replace("with:", "env: { pass: [DEMO_TOKEN_X, OTHER] }, with:"))
    assert "OTHER" in launchers.launcher_env_pass("demo", product.root)


def test_commands_that_rewrite_yaml_leave_a_model_alone(client, product, monkeypatch, capsys):
    from simplon.tasks import migrate, toolchain
    monkeypatch.setattr(context, "_current", product)
    before = product.manifest_path.read_bytes()
    assert migrate.migrate() == 0          # its words are the current ones; `test_migratefirn.py` has the others
    with pytest.raises(SystemExit) as stopped:
        toolchain.scaffold("java", "25")
    assert stopped.value.code == 1 and product.manifest_path.read_bytes() == before
    got = capsys.readouterr()
    said = " ".join((got.out + got.err).split())
    assert "the model is already in the current words" in said and "does not edit a firn model" in said
    assert list(product.root.glob("*.yaml")) == []


def _scaffolded(capsys, language: str, version: str = "") -> tuple[int, str, str]:
    from simplon.tasks import toolchain
    try:
        rc = toolchain.scaffold(language, version)
    except SystemExit as stopped:
        rc = stopped.code
    got = capsys.readouterr()
    return rc, got.out, " ".join(got.err.split())


def test_toolchain_prints_the_lines_a_model_lacks_and_names_the_model(client, product, monkeypatch, capsys):
    monkeypatch.setattr(context, "_current", product)
    client.answers(MANIFEST + """  build:
    tasks:
      unit: { command: "toolchain:run", with: { image: "own:1", argv: [make] } }
toolchains: [python]
""")
    rc, out, err = _scaffolded(capsys, "java", "25")
    assert rc == 1 and str(product.manifest_path) in err and "nothing was written" in err
    assert "run compile {" in out and 'text = "gradle:9.7.1-jdk25"' in out
    assert 'texts = "python", "java"' in out and "takes the place of the one that is there" in err
    assert "run unit {" not in out and "own 'unit'" in out           # an edited command is the product's


def test_toolchain_is_green_where_the_model_has_it_all(client, product, monkeypatch, capsys):
    monkeypatch.setattr(context, "_current", product)
    client.answers(MANIFEST + "toolchains: [uv]\n")
    rc, out, err = _scaffolded(capsys, "uv")
    assert rc == 0 and "typeOf" not in out and "already in toolchains" in out + err


def test_toolchain_node_with_a_version_names_the_line_of_a_model(client, product, monkeypatch, capsys):
    monkeypatch.setattr(context, "_current", product)
    rc, _, err = _scaffolded(capsys, "node", "22")
    assert rc == 1 and 'node { version = "22" }' in err


def test_toolchain_refuses_an_unknown_language_by_name_for_a_model_too(client, product, monkeypatch, capsys):
    monkeypatch.setattr(context, "_current", product)
    rc, out, err = _scaffolded(capsys, "cobol", "1")
    assert rc == 1 and "no toolchain 'cobol'" in out + err


# ---- `simplon init` beside a model (si#1346) -------------------------------------------------------


@pytest.mark.parametrize("force", [[], ["--force"]])
def test_init_writes_what_is_missing_beside_a_model_and_no_yaml(client, product, capsys, force):
    from simplon.cli import bootstrap
    from simplon.tasks import launchers
    client.answers(MANIFEST.replace("with:", "env: { pass: [OF_THE_MODEL] }, with:"))
    (product.root / "demo.sh").unlink()
    model = product.manifest_path.read_bytes()
    rc = bootstrap.main(["init", "demo", "--dir", str(product.root), *force])
    said = capsys.readouterr()
    assert rc == 0, said.err
    assert not (product.root / "demo.yaml").exists() and product.manifest_path.read_bytes() == model
    assert "OF_THE_MODEL" in (product.root / "demo.sh").read_text(encoding="utf-8")
    block = launchers.launcher_orch_dir("demo", product.root, None)
    assert (product.root / block / "requirements.txt").is_file()
    readme = (product.root / "tests" / "README.md").read_text(encoding="utf-8")
    assert "demo.yaml" not in readme and "src/firn/delivery/" in readme and "@@" not in readme
    assert "src/firn/delivery/demo.firn" in said.out and "fill in" not in said.out
    # a second run with --force finds nothing that differs, and still writes no YAML
    assert bootstrap.main(["init", "demo", "--dir", str(product.root), "--force"]) == 0
    assert not (product.root / "demo.yaml").exists()


def test_init_refuses_a_product_that_has_both_and_writes_nothing(client, product, capsys):
    from simplon.cli import bootstrap
    (product.root / "demo.yaml").write_text(MANIFEST, encoding="utf-8")
    before = sorted(product.root.rglob("*"))
    assert bootstrap.main(["init", "demo", "--dir", str(product.root), "--force"]) == 2
    assert "one of the two" in capsys.readouterr().err and sorted(product.root.rglob("*")) == before


# ---- the file goes when the run ends ---------------------------------------------------------------

_RUN = """
import signal, sys, time
from pathlib import Path
from simplon.adapters import docker, modelstart
modelstart.hand_over("demo", Path(sys.argv[1]), "product: demo\\n")
how = sys.argv[2]
print("ready", flush=True)
if how == "container":
    with docker.stopped_on_interrupt("a-name"):
        time.sleep(30)
elif how == "raise":
    raise RuntimeError("a defect")
elif how == "wait":
    time.sleep(30)
"""


@pytest.mark.parametrize("how, signum, rc", [
    ("return", None, 0), ("raise", None, 1),
    ("wait", signal.SIGTERM, -signal.SIGTERM), ("wait", signal.SIGHUP, -signal.SIGHUP), ("wait", signal.SIGINT, None),
    ("container", signal.SIGTERM, -signal.SIGTERM),
])
def test_the_file_is_gone_when_its_process_has_ended(client, tmp_path, how, signum, rc):
    proc = subprocess.Popen([sys.executable, "-c", _RUN, str(tmp_path), how], stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL, text=True, env={**os.environ, "PYTHONPATH": str(SRC)})
    assert proc.stdout.readline() == "ready\n"
    if signum is not None:
        assert len(list((tmp_path / "build" / "run").iterdir())) == 1
        time.sleep(0.3)
        proc.send_signal(signum)
    ended = proc.wait(timeout=20)
    proc.stdout.close()
    assert rc is None and ended != 0 or ended == rc
    assert list((tmp_path / "build" / "run").iterdir()) == []
    assert client.lines("rm") == (["rm -f a-name"] if how == "container" else [])
