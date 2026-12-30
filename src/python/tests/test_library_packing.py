"""What `build:library` packs and what it refuses: only what git tracks and the packed commands need, and nothing that
belongs to an estate or could not run there (si#1149). AAA throughout.
"""
from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path

import pytest
import yaml

from simplon.adapters import portainer
from simplon.kernel import log
from simplon.manifest import context
from simplon.model import carrierspec
from simplon.tasks import image, workflowgen
from simplon.tasks import library as task
from test_library import RELEASE, build, document, packed, product, track     # noqa: F401 (a fixture)

OWN = {"commands": ["deploy greet"]}
EXACT = "simplon==0.93.0\n"
HEAD = "services: {app: {image: x, "


def _write(root: Path, files: dict[str, str]) -> None:
    for name, text in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text)
    track(root)


def _said(call) -> str:
    with pytest.raises(context.TaskRefused) as refused:
        call()
    return str(refused.value)


# --- the kernel's own files and the product's ------------------------------------------------------------------


@pytest.mark.parametrize("name", ["compose.yaml", "library.yaml", "manifest.yaml", "shop.yml"])
def test_a_compose_file_may_have_any_name(product, tmp_path, name):     # noqa: F811
    # arrange: the manifest and the description of the library lie where no file of the product does
    data = document(compose=name)
    folder = product(data)
    _write(tmp_path, {name: (tmp_path / "deploy/compose.yml").read_text()})
    # act
    rc = build(files=[name, "data"])
    # assert: the build has started the library once, so it is one that starts
    assert rc == 0 and packed(folder)[f"simplon_library/root/{name}"] == (tmp_path / name).read_bytes()


def test_a_library_that_does_not_start_is_not_left_behind(product, tmp_path):   # noqa: F811
    # arrange: the command's module fails when it is loaded, as every command of the library then does
    folder = product(requirements=EXACT)
    _write(tmp_path, {"deploy/orchestrator/shopcommands/greet.py": "raise RuntimeError('no such thing')\n"})
    # act
    said = _said(lambda: build(**OWN))
    # assert
    assert "does not start" in said and "no such thing" in said and not list(folder.glob("*"))


# --- the code of the product's own commands --------------------------------------------------------------------


def test_only_the_modules_a_command_imports_are_packed(product, tmp_path, monkeypatch):     # noqa: F811
    # arrange
    folder = product(requirements=EXACT)
    here = "deploy/orchestrator"
    _write(tmp_path, {
        f"{here}/shopcommands/greet.py": "from shopcommands import words\nfrom .tools.say import hello\n\n"
                                         "def run():\n    import shoptext.short\n    return 0\n",
        f"{here}/shopcommands/words.py": "", f"{here}/shopcommands/tools/__init__.py": "",
        f"{here}/shopcommands/tools/say.py": "from . import loud\ndef hello(): pass\n",
        f"{here}/shopcommands/tools/loud.py": "", f"{here}/shopcommands/lab.py": "", f"{here}/shopcommands/.env": "A=1",
        f"{here}/shopcommands/tests/test_greet.py": "", f"{here}/shoptext/__init__.py": "",
        f"{here}/shoptext/short.py": "", f"{here}/shoptext/long.py": ""})
    printed: list[str] = []
    monkeypatch.setattr(log, "info", printed.append)
    # act
    build(**OWN)
    # assert: a second package of the product comes along, and the build says what it packed
    code = {name for name in packed(folder) if name.startswith("shop")}
    assert code - {"shop_library-0.dist-info/METADATA", "shop_library-0.dist-info/WHEEL",
                   "shop_library-0.dist-info/RECORD"} == {
        "shopcommands/__init__.py", "shopcommands/greet.py", "shopcommands/words.py", "shopcommands/tools/__init__.py",
        "shopcommands/tools/say.py", "shopcommands/tools/loud.py", "shoptext/__init__.py", "shoptext/short.py"}
    assert "shopcommands/tools/loud.py" in "\n".join(printed) and "root/deploy/compose.yml" in "\n".join(printed)


def test_a_file_beside_the_code_is_packed_where_the_code_finds_it(product, tmp_path):   # noqa: F811
    # arrange
    folder = product(requirements=EXACT)
    at = "deploy/orchestrator/shopcommands/words.txt"
    _write(tmp_path, {at: "hello"})
    # act
    build(**OWN, files=[at])
    # assert: below the root, and beside the module that may read it through its own path
    assert {f"simplon_library/root/{at}", "shopcommands/words.txt"} <= set(packed(folder))


def test_a_folder_below_a_package_is_packed_below_the_package(product, tmp_path):   # noqa: F811
    # arrange: `Path(__file__).parent / "t/deep/x.sql"` in a module of the package
    folder = product(requirements=EXACT)
    at = "deploy/orchestrator/shopcommands/t"
    _write(tmp_path, {f"{at}/deep/x.sql": "select 1", f"{at}/y.sql": "select 2"})
    # act
    build(**OWN, files=[at])
    # assert
    assert {"shopcommands/t/deep/x.sql", "shopcommands/t/y.sql"} <= set(packed(folder))


@pytest.mark.parametrize("text, word, line", [
    ("from pathlib import Path\nHERE = Path(__file__)\ndef run(): pass\n", "__file__", 2),
    ("import importlib\ndef run():\n    importlib.import_module('a')\n", "import_module", 3),
    ("from importlib import import_module as load\ndef run(): pass\n", "import_module", 1),
    ("def run():\n    __import__('a')\n", "__import__", 2)])
def test_what_the_packing_cannot_follow_is_said_with_its_line(product, tmp_path, monkeypatch, text, word, line):  # noqa: F811
    # arrange
    product(requirements=EXACT)
    _write(tmp_path, {"deploy/orchestrator/shopcommands/greet.py": text})
    warned: list[str] = []
    monkeypatch.setattr(log, "warn", warned.append)
    # act
    rc = build(**OWN)
    # assert
    assert rc == 0 and [one for one in warned
                        if one.startswith(f"deploy/orchestrator/shopcommands/greet.py:{line}:") and word in one]


@pytest.mark.parametrize("which", ["file", "code", "compose"])
def test_what_git_does_not_track_is_not_packed(product, tmp_path, which):   # noqa: F811
    # arrange
    folder = product(document(compose="other.yml") if which == "compose" else None, requirements=EXACT)
    (tmp_path / "data/.env").write_text("SECRET=1")
    (tmp_path / "other.yml").write_text((tmp_path / "deploy/compose.yml").read_text())
    (tmp_path / "deploy/orchestrator/shopcommands/new.py").write_text("")
    if which == "code":
        _write(tmp_path, {})
        (tmp_path / "deploy/orchestrator/shopcommands/greet.py").write_text("import shopcommands.newer\ndef run(): pass\n")
        (tmp_path / "deploy/orchestrator/shopcommands/newer.py").write_text("")
    # act / assert
    if which == "file":
        build(files=["data"])
        assert [name for name in packed(folder) if "data/" in name] == ["simplon_library/root/data/greeting.txt"]
    else:
        said = _said(lambda: build(**(OWN if which == "code" else {})))
        assert "git" in said and ("newer.py" if which == "code" else "other.yml") in said


@pytest.mark.parametrize("target", ["outside", "directory"])
def test_a_link_out_of_the_product_is_refused(product, tmp_path, tmp_path_factory, target):     # noqa: F811
    # arrange
    product()
    outside = tmp_path_factory.mktemp("outside")
    (outside / "hosts").write_text("x")
    (tmp_path / "data/link").symlink_to(outside / "hosts" if target == "outside" else outside)
    track(tmp_path)
    # act / assert
    assert "data/link" in _said(lambda: build(files=["data"]))


# --- what belongs to an estate, or could not run there ---------------------------------------------------------


@pytest.mark.parametrize("compose, said", [
    (HEAD + "ports: ['192.0.2.7:80:80']}}", "192.0.2.7"),
    (HEAD + "ports: ['${SHOP_PLACE:-192.0.2.7}:80:80']}}", "192.0.2.7"),
    (HEAD + "ports: [{target: 80, published: 80, host_ip: 192.0.2.7}]}}", "192.0.2.7"),
    (HEAD + "volumes: ['/srv/shop:/data']}}", "/srv/shop"),
    (HEAD + "volumes: ['${SHOP_PLACE:-/srv/shop}:/data']}}", "/srv/shop"),
    (HEAD + "volumes: ['${SHOP_PLACE:-./data}:/data']}}", "./data"),
    (HEAD + "volumes: ['~/shop:/data']}}", "~/shop"),
    (HEAD + "volumes: [{type: bind, source: '~/shop', target: /data}]}}", "~/shop")])
def test_a_place_of_one_estate_in_the_compose_file_is_refused(product, compose, said):  # noqa: F811
    # arrange
    folder = product(compose=compose)
    # act
    refused = _said(build)
    # assert
    assert said in refused and "deployed" not in refused and not list(folder.glob("*"))


@pytest.mark.parametrize("compose", [
    HEAD + "ports: ['80:80', '127.0.0.1:81:81', '0.0.0.0:82:82', '${SHOP_NAME:?}:83:83', '[::1]:84:84', 85]}}",
    HEAD + "volumes: ['data:/data', '/anonymous', '${SHOP_NAME:?}:/srv', '/var/run/docker.sock:/var/run/docker.sock', "
           "'/etc/localtime:/etc/localtime:ro']}}\nvolumes: {data: {}}"])
def test_what_every_estate_can_run_is_packed(product, compose):     # noqa: F811
    # arrange
    product(compose=compose)
    # act / assert
    assert build() == 0


@pytest.mark.parametrize("environment, said", [
    ({"directories": [{"path": "/srv/shop", "owner": "1000"}]}, "/srv/shop"),
    ({"backend": "docker", "carrier": None, "stack": None, "compose": None,
      "container": {"name": "shop", "ports": ["192.0.2.7:80:80"]}}, "192.0.2.7"),
    ({"backend": "docker", "carrier": None, "stack": None, "compose": None,
      "container": {"name": "shop", "volumes": ["./data:/data"]}}, "./data"),
    ({"backend": "docker", "carrier": None, "stack": None, "compose": None,
      "container": {"name": "shop", "volumes": ["/srv/shop:/data"]}}, "/srv/shop")])
def test_a_place_of_one_estate_in_the_manifest_is_refused(product, environment, said):  # noqa: F811
    # arrange
    data = document()
    prod = data["cd"]["environments"]["prod"]
    prod.update(environment)
    data["cd"]["environments"]["prod"] = {key: value for key, value in prod.items() if value is not None}
    product(data)
    # act / assert
    assert said in _said(build)


def test_a_directory_whose_path_the_estate_gives_is_packed(product):    # noqa: F811
    # arrange
    product(document(directories=[{"path": "${SHOP_NAME}/data", "owner": "1000"}]))
    # act / assert
    assert build() == 0


# --- the Docker environment of the estate's Portainer ----------------------------------------------------------


def test_the_estate_says_which_docker_environment_and_nothing_falls_back(product):  # noqa: F811
    # arrange
    data = document()
    data["carriers"]["box"]["portainer"].update({"endpoint": 7, "insecure": True})
    folder = product(data)
    build()
    carrier = carrierspec.declared(yaml.safe_load(packed(folder)["simplon_library/manifest.yaml"]))["box"]
    given = {"BOX_URL": "https://portainer.example.org", "BOX_TOKEN": "x"}
    # act
    target = portainer.PortainerTarget.from_carrier(carrier, "shop", {**given, "BOX_ENDPOINT": "3", "BOX_INSECURE": "true"})
    checked = portainer.PortainerTarget.from_carrier(carrier, "shop", {**given, "BOX_ENDPOINT": "3"})
    # assert
    assert (target.endpoint_id, target.insecure, checked.insecure) == (3, True, False)
    for wrong, said in ({}, "BOX_ENDPOINT"), ({"BOX_ENDPOINT": "x"}, "BOX_ENDPOINT"), (
            {"BOX_ENDPOINT": "3", "BOX_INSECURE": "maybe"}, "BOX_INSECURE"):
        with pytest.raises(portainer.PortainerError, match=said):
            portainer.PortainerTarget.from_carrier(carrier, "shop", {**given, **wrong})


# --- the release ----------------------------------------------------------------------------------------------


def _release(text: str) -> str:
    from simplon.manifest import artifactsection, catalogue
    from simplon.manifest import load as manifest_load
    from simplon.tasks import cipipeline
    data, loaded = yaml.safe_load(text), manifest_load.load(text, catalogue=catalogue.load(), manifest_path="shop.yaml")
    entry = {one.key: one for one in cipipeline.workflows(loaded, data, product="shop")}["release"]
    return workflowgen.render(entry, manifest=loaded, product="shop", source="shop.yaml",
                              artifacts=artifactsection.declared(data))


def _with_image(order: str) -> str:
    return (RELEASE.replace("  build:\n    tasks:\n", "  build:\n    tasks:\n      image: { command: \"build:image\", "
                            "produces: { image: app } }\n")
            .replace("library-check: {", "app-check: { kind: test-result, path: build/test/app.json }\n  library-check: {")
            .replace("  test:\n    tasks:\n", "  test:\n    tasks:\n      image: { command: \"test:image\", level: system, "
                     "consumes: { image: app }, produces: { test-result: app-check } }\n")
            .replace("      library-push:", "      image-push: { command: \"release:image\", consumes: { image: app, "
                                            "evidence: [app-check] } }\n      library-push:")
            .replace("library-push, tag, gh", f"build image, test image, {order}, tag, gh"))


def test_a_release_that_pushes_the_library_before_its_image_is_refused():
    # act / assert
    assert "image-push" in _release(_with_image("image-push, library-push"))
    with pytest.raises(ValueError, match="library-push.*before.*image-push"):
        _release(_with_image("library-push, image-push"))


def test_a_library_is_not_published_before_the_image_it_deploys(product, monkeypatch):  # noqa: F811
    # arrange
    product()
    build()
    asked: list[str] = []
    monkeypatch.setattr(image, "published", lambda reference: bool(asked.append(reference)))
    monkeypatch.setattr(task.githubpackages, "push_files", lambda *_: pytest.fail("pushed"))
    # act
    said = _said(lambda: task.publish("shop-library", "v1.4.0"))
    # assert
    assert asked == ["registry.example.org/shop:v1.4.0"] and "v1.4.0" in said and "first" in said


@pytest.mark.parametrize("home, expected", [
    ("ghcr.io/example", ["scope", "login ghcr.io/example", "asked", "end", "pushed"]), ("registry.example.org", ["asked", "pushed"])])
def test_a_private_image_is_asked_for_with_its_own_login(product, monkeypatch, home, expected):    # noqa: F811
    # arrange: the image lies in another registry than the library, and a registry hides a private image without a login
    data = document()
    data["artifacts"]["app"]["registry"] = home
    product(data)
    build()
    done: list[str] = []

    @contextmanager
    def scope():
        done.append("scope")
        yield
        done.append("end")
    packages = task.githubpackages
    monkeypatch.setattr(packages, "scoped_credentials", scope)
    monkeypatch.setattr(packages, "login", lambda registry: done.append(f"login {registry}"))
    monkeypatch.setattr(packages, "push_files", lambda *_: done.append("pushed"))
    monkeypatch.setattr(image, "published", lambda _reference: not done.append("asked"))
    # act
    rc = task.publish("shop-library", "v1.4.0")
    # assert
    assert rc == 0 and done == expected


def test_the_example_of_the_page_loads_and_builds(product, tmp_path):   # noqa: F811
    # arrange
    page = (Path(__file__).resolve().parents[2] / "site/content/how/library.md").read_text()
    text = page.split("```yaml\n", 1)[1].split("```", 1)[0]
    data = yaml.safe_load(text)
    folder = product(data, compose=page.split("```yaml\n", 2)[2].split("```", 1)[0], requirements=EXACT)
    pinned = data["ci"]["build"]["tasks"]["library"]["with"]
    # act
    rendered = _release(text)
    rc = task.build(library="shop-library", **pinned)
    # assert
    assert rc == 0 and list(folder.glob("*.whl")) and "library-push" in rendered
