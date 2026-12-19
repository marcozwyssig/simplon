"""si#1269: `build:maven-pack` DRIVEN against a real Gradle composite build.

firn measured that the pack staged nothing from an included build (`src/gradle/firn-gradle-plugin`): exit 0,
eleven root modules staged, no plugin jar, no POM, no marker. Every other test of this coordinate compares the
argv and the init script as strings, and a string cannot tell a task Gradle selects in the root build only from
one that reaches every build of the composite. So this file hands the kernel's own init script and argv to the
pinned Gradle image, through `pack`'s own body, and reads the staging directory back.

WHAT IS REAL: the tree on disk, the image (`gradle:9.7.1-jdk21`, the one the docs pin), the container line and
the init script (`pack` writes both), and the staged files. WHAT IS NOT: the token, which `pack` hands the
container for a private dependency registry this tree has none of; a placeholder stands in.

The composite is the four shapes measured for si#1269, in one build so Gradle runs once: a root module, an
included plugin build (`java-gradle-plugin`, whose marker is the other half of si#1239's `gradle_plugins:`), an
included multi-project build whose publication sits in a subproject, and an included build with no
`maven-publish` at all, which must contribute nothing rather than fail the run (`rc == 0`).

Skipped only without docker, `buildfiles_e2e`'s rule: a pull that fails is a red suite.
"""
import pytest
import yaml

from conftest import docker_is_usable
from simplon.manifest import context
from simplon.manifest.context import ProductContext
from simplon.tasks import maven

needs_docker = pytest.mark.skipif(not docker_is_usable(), reason="no docker daemon here to run Gradle in")

PUBLISHED_LIBRARY = ("plugins { id 'java-library'; id 'maven-publish' }\n"
                     "group = 'g.h'\n"
                     "publishing { publications { maven(MavenPublication) { from components.java } } }\n")

TREE = {
    "settings.gradle": ("rootProject.name = 'root'\ninclude 'core'\n"
                        "includeBuild 'plugin'\nincludeBuild 'multi'\nincludeBuild 'logic'\n"),
    "build.gradle": "",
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


def _composite(monkeypatch, tmp_path):
    for relative, text in TREE.items():
        path = tmp_path / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    manifest = {"product": "e2emaven", "artifacts": {"jars": {
        "kind": "maven", "registry": "maven.pkg.github.com/o/r", "image": "gradle:9.7.1-jdk21",
        "group": "g.h", "modules": ["core", "demo-plugin", "a"], "gradle_plugins": ["g.h.demo"],
        "path": "build/maven"}}}
    (tmp_path / "e2emaven.yaml").write_text(yaml.safe_dump(manifest, sort_keys=False), encoding="utf-8")
    monkeypatch.setattr(context, "_current", ProductContext("e2emaven", tmp_path, tmp_path / "e2emaven.yaml"))
    monkeypatch.setenv("GITHUB_TOKEN", "placeholder-no-registry-is-read")


@needs_docker
def test_the_pack_stages_every_build_of_the_composite_into_one_path(monkeypatch, tmp_path):
    # arrange
    _composite(monkeypatch, tmp_path)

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
