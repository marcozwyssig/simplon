"""si#1315: `build:nuget-pack`, `test:nuget` and `release:nuget` DRIVEN with a real `dotnet` against a real feed.

THE FEED IS BAGET, a NuGet v3 server in a container of its own, because no test pushes to GitHub Packages. So two things
stand in for GitHub's: the committed `nuget.config` names BaGet as its source `github`, which is what a restore reads, and
the push address is BaGet's, over plain http (si#1340); and the file GitHub serves under `/download/` is fetched from
BaGet's own path for it, as is its search. The answers (the file, 404, 409) are BaGet's; what GitHub answers was
measured by hand and stands in `tasks/nuget.py`'s head.

Skipped only without docker, `buildfiles_e2e`'s rule: a pull that fails is a red suite.
"""
import json
import subprocess
import time
import uuid
import zipfile

import pytest
import yaml

from conftest import docker_is_usable
from simplon.manifest import context, results
from simplon.manifest.context import ProductContext
from simplon.tasks import maven, nuget

pytestmark = pytest.mark.skipif(not docker_is_usable(), reason="no docker daemon here to run dotnet in")

SDK = "mcr.microsoft.com/dotnet/sdk:9.0"
BAGET = "loicsharma/baget@sha256:7ed7bdc3d29bb5145d69d1ca73b7c5fd4a34f72dd8b2810c907a6703b172b8ba"
VERSION = "1.2.3"
PROJECT = ('<Project Sdk="Microsoft.NET.Sdk"><PropertyGroup><TargetFramework>net9.0</TargetFramework>'
           "<PackageId>{id}</PackageId><AssemblyName>{id}</AssemblyName><Authors>a</Authors><Description>d</Description>"
           "</PropertyGroup><ItemGroup>{references}</ItemGroup></Project>\n")
GET = maven._get


def _docker(*argv: str) -> str:
    return subprocess.run(["docker", *argv], check=True, capture_output=True, text=True, timeout=300).stdout.strip()


@pytest.fixture(scope="module")
def baget():
    """The url of an empty BaGet, which this module starts and removes."""
    name = f"simplon-e2e-baget-{uuid.uuid4().hex[:8]}"
    _docker("run", "-d", "--rm", "--name", name, BAGET)
    try:
        address = _docker("inspect", "-f", "{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}", name)
        url = f"http://{address}"
        for _ in range(60):
            if GET(f"{url}/v3/index.json", "none")[0] == 200:
                break
            time.sleep(1)
        else:
            pytest.fail(f"BaGet did not answer at {url} within 60 s:\n{_docker('logs', name)}")
        yield url
    finally:
        subprocess.run(["docker", "rm", "-f", name], capture_output=True, timeout=60)


@pytest.fixture
def product(tmp_path, monkeypatch, baget):
    """A product with one library entry, its id fresh, so no test meets another's version on the feed."""
    id_ = f"Demo.L{uuid.uuid4().hex[:8]}"
    manifest = {"product": "e2enuget", "words": 2, "artifacts": {
        "lib": {"kind": "nuget", "registry": "nuget.pkg.github.com/o", "image": SDK, "project": "lib/lib.csproj",
                "path": "build/nuget"},
        "lib-check": {"kind": "test-result", "path": "build/test/lib.json"}}}
    (tmp_path / "e2enuget.yaml").write_text(yaml.safe_dump(manifest), encoding="utf-8")
    monkeypatch.setattr(context, "_current", ProductContext("e2enuget", tmp_path, tmp_path / "e2enuget.yaml"))
    monkeypatch.setenv("GITHUB_TOKEN", "placeholder")
    (tmp_path / "nuget.config").write_text(
        f'<configuration><packageSources><clear /><add key="github" value="{baget}/v3/index.json" '
        'allowInsecureConnections="true" /></packageSources><packageSourceCredentials><github>'
        '<add key="Username" value="o" /><add key="ClearTextPassword" value="%GITHUB_TOKEN%" />'
        "</github></packageSourceCredentials></configuration>\n", encoding="utf-8")
    monkeypatch.setattr(nuget, "index_url", lambda registry: f"{baget}/v3/index.json")
    monkeypatch.setattr(nuget, "_publish_address", lambda registry, token: (f"{baget}/api/v2/package/", ""))
    monkeypatch.setattr(maven, "_get", lambda url, token: GET(url.replace(
        "https://nuget.pkg.github.com/o/download", f"{baget}/v3/package").replace(
        "https://nuget.pkg.github.com/o/query", f"{baget}/v3/search"), token))
    _library(tmp_path, id_, "public class A { public int One() => 1; }")
    return tmp_path, id_


def _library(root, id_, source, references=""):
    (root / "lib").mkdir(exist_ok=True)
    (root / "lib" / "lib.csproj").write_text(PROJECT.format(id=id_, references=references), encoding="utf-8")
    (root / "lib" / "A.cs").write_text(source, encoding="utf-8")


def _packed_and_tested():
    assert nuget.pack("lib", tag=f"v{VERSION}") == 0
    return nuget.check("lib", tag=f"v{VERSION}", results="lib-check")


def _release(**kwargs):
    """`release:nuget` behind the guard a release puts around it."""
    return results.guarded(["lib-check"], lambda: nuget.push("lib", tag=f"v{VERSION}", **kwargs))


def test_a_release_is_pushed_once_done_on_a_second_pack_and_red_for_other_content(product, capfd, monkeypatch):
    root, id_ = product
    package = root / "build" / "nuget" / f"{id_}.{VERSION}.nupkg"

    # act / assert: rehearsed, then pushed
    assert _packed_and_tested() == 0
    assert _release(dry_run=True) == 0
    assert "would push" in capfd.readouterr().out
    assert _release() == 0
    assert "published 1.2.3" in capfd.readouterr().out

    # act / assert: a second pack has other bytes and the same content, so there is nothing to push
    first = package.read_bytes()
    assert _packed_and_tested() == 0
    assert package.read_bytes() != first
    assert _release() == 0
    assert "nothing to push" in capfd.readouterr().out

    # act / assert: another source under the same version, named by its entry
    _library(root, id_, "public class A { public int One() => 2; }")
    assert _packed_and_tested() == 0
    capfd.readouterr()
    assert _release() == 1
    assert f"lib/net9.0/{id_}.dll: other bytes" in capfd.readouterr().err

    # act / assert: where the feed may not be read, its 409 is red (it was exit code 0 with --skip-duplicate)
    monkeypatch.setattr(maven, "_get", lambda url, token: maven.askagain.Answer(401))
    assert _release() != 0
    said = capfd.readouterr()
    assert "409" in said.out + said.err


def test_a_dependency_is_restored_from_the_products_feed_and_the_package_from_its_file(product, capfd):
    """The feed holds the library's version already, with other content: the test must not take that one."""
    # arrange: the dependency, then a library of the same id and version, both on the feed
    root, id_ = product
    _library(root, f"{id_}.Dep", "public class D { }")
    assert _packed_and_tested() == 0 and _release() == 0
    _library(root, id_, "public class Old { }")
    assert _packed_and_tested() == 0 and _release() == 0

    # act
    _library(root, id_, "public class A : D { }", f'<PackageReference Include="{id_}.Dep" Version="{VERSION}" />')
    verdict = _packed_and_tested()

    # assert: green against the packed file (`_consumed` reads the restored bytes back)
    assert verdict == 0
    said = capfd.readouterr()
    assert f"depends on {id_}.Dep, resolved from nuget.config" in said.out + said.err
    assert "gives the project compile, dependencies, runtime" in said.out + said.err


def test_a_library_nothing_can_be_built_against_is_red(product, capfd):
    # arrange: what a pack never gives, a package whose assembly is no assembly
    from nugetpackage import nupkg
    root, id_ = product
    out = root / "build" / "nuget"
    out.mkdir(parents=True)
    (out / f"{id_}.{VERSION}.nupkg").write_bytes(nupkg(id_, VERSION, b"no assembly"))

    # act
    verdict = nuget.check("lib", tag=f"v{VERSION}", results="lib-check")

    # assert: the build, not the restore, found it
    assert verdict == 1
    assert "the build failed" in capfd.readouterr().err
    assert json.loads((root / "build" / "test" / "lib.json").read_text())["verdict"] == 1
    assert _release() == 1


def test_source_a_package_compiles_into_its_consumer_finds_the_packages_own_types(product):
    from nugetpackage import nupkg
    root, id_ = product
    assert nuget.pack("lib", tag=f"v{VERSION}") == 0
    package = root / "build" / "nuget" / f"{id_}.{VERSION}.nupkg"
    package.write_bytes(nupkg(id_, VERSION, _assembly(package, id_), extra=[
        (f"build/{id_}.targets", b'<Project><ItemGroup><Compile Include="$(MSBuildThisFileDirectory)Uses.cs" />'
                                 b"</ItemGroup></Project>"),
        ("build/Uses.cs", b"class FromThePackage { public object It = new global::A(); }")]))

    assert nuget.check("lib", tag=f"v{VERSION}") == 0


def _assembly(package, id_) -> bytes:
    with zipfile.ZipFile(package) as archive:
        return archive.read(f"lib/net9.0/{id_}.dll")


@pytest.mark.parametrize("where, said", [("analyzers/dotnet/cs/An.dll", "the build failed"),
                                         ("lib/net48/Old.dll", "NU1701")])
def test_an_analyzer_nobody_can_load_and_an_assembly_for_the_old_framework_are_red(product, capfd, where, said):
    from nugetpackage import nupkg
    root, id_ = product
    assert nuget.pack("lib", tag=f"v{VERSION}") == 0
    package = root / "build" / "nuget" / f"{id_}.{VERSION}.nupkg"
    dll = _assembly(package, id_) if "lib/" in where else b"no analyzer"
    package.write_bytes(nupkg(id_, VERSION, None, extra=[(where, dll)]))

    assert nuget.check("lib", tag=f"v{VERSION}") == 1
    assert said in capfd.readouterr().err


def test_a_package_that_gives_a_project_nothing_is_red(product, capfd):
    from nugetpackage import nupkg
    root, id_ = product
    out = root / "build" / "nuget"
    out.mkdir(parents=True)
    (out / f"{id_}.{VERSION}.nupkg").write_bytes(nupkg(id_, VERSION, None))

    assert nuget.check("lib", tag=f"v{VERSION}") == 1
    assert "gives a project nothing" in capfd.readouterr().err
