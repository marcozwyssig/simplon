"""si#1346 against the real firn image: the lines `support toolchain` prints for a product with a model are a model
firn accepts, and the workflow census reads another product's model through the kernel's own firn. AAA.
"""
from pathlib import Path

import pytest
import yaml

from conftest import docker_is_usable
from simplon.adapters import github, modelstart
from simplon.manifest import catalogue, context, load
from simplon.tasks import profiles, toolchain, workflowscensus

pytestmark = pytest.mark.skipif(not docker_is_usable(), reason="no docker daemon here to run firn in")

_MODEL = """package product.demo

demo typeOf simplon.manifest.Product {
  ci test {
    run unit {
      command = simplon.catalogue.test_suite
      level = "unit"
      type = "functional"
      with paths { texts = "tests" }
      with requirements { text = "requirements.txt" }
    }
  }
  toolchains { texts = "uv" }
  workflows {
    entry pub {
      entry exception { text = "it is typed by hand (#7)" }
    }
  }
}
"""


@pytest.fixture
def product(tmp_path, monkeypatch):
    # the variables are set first, so what a start exports is undone with the test
    monkeypatch.setenv(modelstart.RESULT_ENV, "")
    monkeypatch.setenv(modelstart.SAID_ENV, "")
    monkeypatch.setattr(modelstart, "_texts", {})
    monkeypatch.setattr(modelstart, "_refusals", {})
    model = tmp_path / "src" / "firn" / "delivery" / "demo.firn"
    model.parent.mkdir(parents=True)
    model.write_text(_MODEL, encoding="utf-8")
    (tmp_path / "demo.sh").write_text('LAUNCH_ORCH_DIR="$ROOT/src/python/orchestrator"\n', encoding="utf-8")
    monkeypatch.setattr(context, "_current", context.ProductContext.resolve("demo", tmp_path, tmp_path / "demo.yaml"))
    return tmp_path


@pytest.mark.parametrize("language, version", [*((language, "1.2") for language in sorted(profiles.PROFILES)),
                                               ("cpp", ""), ("dotnet", ""), ("java", ""), ("python", "")])
def test_the_printed_lines_are_a_model_that_gives_the_commands(product, tmp_path, capsys, language, version):
    # act
    with pytest.raises(SystemExit) as stopped:
        toolchain.scaffold(language, version)
    printed = capsys.readouterr().out

    # assert: firn makes the profile's commands of them, and the kernel loads the result
    assert stopped.value.code == 1
    again = tmp_path / "again"
    (again / "src" / "firn" / "delivery").mkdir(parents=True)
    (again / "src" / "firn" / "delivery" / "demo.firn").write_text(printed, encoding="utf-8")
    text = modelstart.generated("demo", again)
    data, prof = yaml.safe_load(text), profiles.profile(language, version=version)
    assert data["toolchains"] == ["uv", language]
    runs_in = {"toolchain": language if language in profiles.SETTINGS else None,     # si#345: a version is an image of the product's
               "image": prof.image if version else None}
    for key, body in prof.commands.items():
        node: object = data
        phase, name = prof.placement(key)
        for step in (*toolchain._path(phase), name):
            node = node[step]                                                       # type: ignore[index]
        wanted = {k: v for k, v in {**runs_in, **body}.items() if k != "command" and v is not None}
        told = {"level": "unit", "type": "functional"} if (phase, name) == ("build", "unit") else {}
        assert node == {"command": body.get("command", "toolchain:run"), **told, **({"with": wanted} if wanted else {})}
    load.load(text, catalogue=catalogue.load())


def test_the_census_reads_a_model_with_the_kernels_own_firn(tmp_path: Path):
    # act: no product context is needed for it, and nothing is handed to this process' children
    manifest, text = workflowscensus._from_model("me/demo", "demo", {"src/firn/delivery/demo.firn": _MODEL})

    # assert
    assert manifest == "src/firn/delivery/demo.firn"
    assert workflowscensus.classify(text, {".github/workflows/pub.yml": "name: pub"}, "me/demo") == (
        workflowscensus.Row(".github/workflows/pub.yml", "exception", "pub", "it is typed by hand (#7)", ("#7",)),)


def test_a_model_firn_refuses_is_red_with_firns_words():
    with pytest.raises(github.Unanswered, match=r"(?s)me/demo: its firn model gives no manifest.*error\[E"):
        workflowscensus._from_model("me/demo", "demo", {"src/firn/delivery/demo.firn": _MODEL.replace("ci test", "xx test")})
