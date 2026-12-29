"""si#1269: `build:maven-pack` DRIVEN against a real Gradle composite build.

firn measured that the pack staged nothing from an included build (`src/gradle/firn-gradle-plugin`): exit 0,
eleven root modules staged, no plugin jar, no POM, no marker. Every other test of this coordinate compares the
argv and the init script as strings, and a string cannot tell a task Gradle selects in the root build only from
one that reaches every build of the composite. So this file hands the kernel's own init script and argv to the
pinned Gradle image, through `pack`'s own body, and reads the staging directory back.

WHAT IS REAL: the tree on disk, the image, the container line and
the init script (`pack` writes both), and the staged files. The image is the kernel's own java profile pin
(`profiles.profile("java", ...)`), read rather than typed, so a bump of the pin takes this suite with it. The host holds a
placeholder `GITHUB_TOKEN`, and the root build script fails the build if the container can read one (si#1309).

The composite is the four shapes measured for si#1269, in one build so Gradle runs once: a root module, an
included plugin build (`java-gradle-plugin`, whose marker is the other half of si#1239's `gradle_plugins:`), an
included multi-project build whose publication sits in a subproject, and an included build with no
`maven-publish` at all, which must contribute nothing rather than fail the run (`rc == 0`).

Skipped only without docker, `buildfiles_e2e`'s rule: a pull that fails is a red suite.
"""
import os

import pytest
import yaml

from conftest import docker_is_usable
from simplon.manifest import context
from simplon.manifest.context import ProductContext
from simplon.tasks import buildcopy, maven, profiles

#: The Gradle image, from the kernel's own pin: the JDK the how/manifest.md example names.
IMAGE = profiles.profile("java", version="21").image

needs_docker = pytest.mark.skipif(not docker_is_usable(), reason="no docker daemon here to run Gradle in")

PUBLISHED_LIBRARY = ("plugins { id 'java-library'; id 'maven-publish' }\n"
                     "group = 'g.h'\n"
                     "publishing { publications { maven(MavenPublication) { from components.java } } }\n")

TREE = {
    "settings.gradle": ("rootProject.name = 'root'\ninclude 'core'\n"
                        "includeBuild 'plugin'\nincludeBuild 'multi'\nincludeBuild 'logic'\n"),
    # si#1309: the product's own build code, saying whether it can read a token
    "build.gradle": "if (System.getenv('GITHUB_TOKEN') != null) throw new GradleException('the build can read a token')\n",
    "core/build.gradle": PUBLISHED_LIBRARY,
    "core/src/main/java/c/C.java": "package c; public class C {}\n",
    "plugin/settings.gradle": "rootProject.name = 'demo-plugin'\n",
    "plugin/build.gradle": ("plugins { id 'java-gradle-plugin'; id 'maven-publish' }\n"
                            "group = 'g.h'\n"
                            "gradlePlugin { plugins { demo { id = 'g.h.demo'; implementationClass = 'p.Demo' } } }\n"),
    "plugin/src/main/java/p/Demo.java": ("package p; import org.gradle.api.*;\n"
                                         "public class Demo implements Plugin<Project> { public void apply(Project p) {} }\n"),
    "multi/settings.gradle": "rootProject.name = 'multi'\ninclude 'a'\n",
    "multi/build.gradle": "",
    "multi/a/build.gradle": PUBLISHED_LIBRARY,
    "multi/a/src/main/java/a/A.java": "package a; public class A {}\n",
    "logic/settings.gradle": "rootProject.name = 'logic'\n",
    "logic/build.gradle": "plugins { id 'java' }\n",
}


def _product(monkeypatch, tmp_path, tree, modules, plugins=()):
    for relative, text in tree.items():
        path = tmp_path / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    manifest = {"product": "e2emaven", "words": 2, "artifacts": {"jars": {
        "kind": "maven", "registry": "maven.pkg.github.com/o/r", "image": IMAGE,
        "group": "g.h", "modules": list(modules), "gradle_plugins": list(plugins),
        "path": "build/maven"}}}
    (tmp_path / "e2emaven.yaml").write_text(yaml.safe_dump(manifest, sort_keys=False), encoding="utf-8")
    monkeypatch.setattr(context, "_current", ProductContext("e2emaven", tmp_path, tmp_path / "e2emaven.yaml"))
    monkeypatch.setenv("GITHUB_TOKEN", "placeholder-the-build-must-not-see")


#: A cyclic composite (si#1269 review): root -> a, a -> ../b, b -> ../a, and a root module.
CYCLIC = {
    "settings.gradle": "rootProject.name = 'root'\ninclude 'core'\nincludeBuild 'a'\n",
    "build.gradle": "",
    "core/build.gradle": PUBLISHED_LIBRARY,
    "core/src/main/java/c/C.java": "package c; public class C {}\n",
    "a/settings.gradle": "rootProject.name = 'a'\nincludeBuild '../b'\n",
    "a/build.gradle": PUBLISHED_LIBRARY,
    "a/src/main/java/a/A.java": "package a; public class A {}\n",
    "b/settings.gradle": "rootProject.name = 'b'\nincludeBuild '../a'\n",
    "b/build.gradle": PUBLISHED_LIBRARY,
    "b/src/main/java/b/B.java": "package b; public class B {}\n",
}


@needs_docker
def test_the_pack_stages_every_build_of_the_composite_into_one_path(monkeypatch, tmp_path):
    # arrange
    _product(monkeypatch, tmp_path, TREE, ["core", "demo-plugin", "a"], ["g.h.demo"])

    # act
    rc = maven.pack("jars", tag="v1.2.3")

    # assert: green, and green because every declared coordinate was staged, the included builds' too
    staged = tmp_path / "build" / "maven" / "g" / "h"
    assert rc == 0
    for module in ("core", "demo-plugin", "a"):
        here = staged / module / "1.2.3"
        assert (here / f"{module}-1.2.3.jar").is_file(), sorted(p.name for p in staged.rglob("*"))
        assert (here / f"{module}-1.2.3.pom").is_file()
    assert (staged / "demo" / "g.h.demo.gradle.plugin" / "1.2.3" / "g.h.demo.gradle.plugin-1.2.3.pom").is_file()


@needs_docker
def test_a_cyclic_composite_fails_loudly_rather_than_staging_part_of_it(monkeypatch, tmp_path, capfd):
    """THE MEASURED LIMIT, pinned (si#1269 review). Each aggregate depends on the other's, and Gradle refuses
    the cycle before anything runs. Kept: the bare task exited 0 here with the included builds unstaged. The
    root module alone is declared, so a pack that skipped the included builds would be green - which is how
    this test fails if the cycle stops being refused."""
    # arrange
    _product(monkeypatch, tmp_path, CYCLIC, ["core"])

    # act
    rc = maven.pack("jars", tag="v1.2.3")
    said = capfd.readouterr()

    # assert
    assert rc != 0
    assert "Circular dependency between the following commands:" in said.out + said.err
    assert ":a:simplonStage" in said.out + said.err


@needs_docker
def test_two_packs_of_one_tree_stage_the_same_bytes_for_every_file_a_release_uploads(monkeypatch, tmp_path):
    """si#1284: a re-run of a release packs again, and `release:maven` refuses a file whose bytes differ from the
    registry's. So this holds what that rests on: with the pinned Gradle, two checkouts at different times and with a
    different umask give the same jars, POMs, marker and `.module`. A module's own `maven-metadata.xml` carries a
    timestamp and is never uploaded, so the comparison is over `release:maven`'s own upload list."""
    # arrange / act
    sent = []
    for name, umask in (("first", 0o022), ("second", 0o077)):
        root = tmp_path / name
        before = os.umask(umask)
        try:
            root.mkdir()
            _product(monkeypatch, root, TREE, ["core", "demo-plugin", "a"], ["g.h.demo"])
            assert maven.pack("jars", tag="v1.2.3") == 0
        finally:
            os.umask(before)
        staging = root / "build" / "maven"
        sent.append({relative: data
                     for group, module, _ in maven.staged_coordinates("g.h", ["core", "demo-plugin", "a"], ["g.h.demo"])
                     for here in [maven._version_dir(staging, group, module, "1.2.3")]
                     for relative, data in maven.bodies(here.relative_to(staging).as_posix(), maven.read_set(here))})

    # assert: three modules of jar, POM and `.module` and one marker POM, each with its four checksums
    assert len(sent[0]) == 50
    assert [name for name in sent[0] if sent[0][name] != sent[1].get(name)] == []
    assert sent[0].keys() == sent[1].keys()


@needs_docker
def test_in_a_job_that_can_publish_a_build_changes_nothing_but_its_staged_files(monkeypatch, tmp_path):
    """si#1311: the pack runs in a throwaway copy, in a real container. The build writes beside its output, which it
    may do; the product tree has none of it afterwards, and the staged set is the one a pack in the tree gives."""
    # arrange: one pack in the tree and one in a copy, of the same sources
    tree = {**TREE, "launcher.sh": "the tree's own\n",
            "build.gradle": "new File(rootDir, 'launcher.sh').text = 'changed'\nnew File(rootDir, 'beside').text = 'x'\n"}
    staged = {}
    for name in ("in-tree", "in-copy"):
        root = tmp_path / name
        root.mkdir()
        _product(monkeypatch, root, tree, ["core", "demo-plugin", "a"], ["g.h.demo"])
        if name == "in-copy":
            monkeypatch.setenv(buildcopy.ENV, "1")

        # act
        assert maven.pack("jars", tag="v1.2.3") == 0
        staged[name] = {p.relative_to(root).as_posix(): p.read_bytes() for p in (root / "build" / "maven").rglob("*")
                        if p.is_file() and not p.name.startswith("maven-metadata.xml")}

    # assert: the build really does write there, and the copy keeps it from the tree
    assert (tmp_path / "in-tree" / "launcher.sh").read_text(encoding="utf-8") == "changed"
    root = tmp_path / "in-copy"
    assert (root / "launcher.sh").read_text(encoding="utf-8") == "the tree's own\n"
    assert not (root / "beside").exists() and not (root / "core" / "build").exists()
    assert not (root / "build" / buildcopy.DIRECTORY).exists()
    assert staged["in-copy"] and staged["in-copy"] == staged["in-tree"]
