"""si#1422 against the real firn image: a model of 0.99.0 is migrated, and what the proof rests on is that release's metamodel.

The model holds every shape a manifest has (`test_deliverymodel.py`). AAA throughout.
"""
import pytest
import yaml

from conftest import docker_is_usable
from simplon.adapters import modelstart
from simplon.manifest import modelfiles, modelwords
from simplon.tasks import migratefirn
from test_deliverymodel import SHAPES
from test_migratefirn import OLD_MODEL

pytestmark = pytest.mark.skipif(not docker_is_usable(), reason="no docker daemon here to run firn in")


def _product(tmp_path, model: str):
    path = tmp_path / modelfiles.PROJECT_DIR / "shapes.firn"
    path.parent.mkdir(parents=True)
    path.write_text(model, encoding="utf-8")
    return path


def test_a_model_of_the_last_release_is_migrated_and_gives_the_migrated_manifest(tmp_path):
    # arrange
    path = _product(tmp_path, OLD_MODEL)
    # act
    rc = migratefirn.migrate(tmp_path)
    # assert: and what it gives now is what the hand-written YAML of the same product says
    assert rc == 0 and path.read_text(encoding="utf-8") == modelwords.swap(OLD_MODEL)
    now = modelstart.generated("shapes", tmp_path)
    assert yaml.safe_load(now) == yaml.safe_load(SHAPES)


def test_a_rewriting_that_says_something_else_writes_nothing(tmp_path, monkeypatch, capsys):
    # arrange: one help text is lost on the way
    path = _product(tmp_path, OLD_MODEL)
    swap = modelwords.swap
    monkeypatch.setattr(modelwords, "swap", lambda text: swap(text).replace('help = "', 'help = "x', 1))
    # act
    rc = migratefirn.migrate(tmp_path)
    # assert
    assert rc == 1 and "gives another manifest" in capsys.readouterr().err
    assert path.read_text(encoding="utf-8") == OLD_MODEL


def test_the_model_as_it_was_is_refused_with_the_command(tmp_path):
    _product(tmp_path, OLD_MODEL)
    with pytest.raises(modelstart.ModelWrong, match="(?s)words of before si#1422, first on .*simplon manifest migrate.*error"):
        modelstart.generated("shapes", tmp_path)
