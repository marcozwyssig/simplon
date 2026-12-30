"""si#1422 against the real firn image: a model of 0.99.0 is migrated, and what the proof rests on is that release's metamodel.

The model holds every shape a manifest has (`test_deliverymodel.py`). AAA throughout.
"""
import re

import pytest
import yaml

from conftest import docker_is_usable
from simplon.adapters import modelstart
from simplon.manifest import modelfiles, modelwords
from simplon.tasks import migratefirn
from test_deliverymodel import _export
from test_migratefirn import OLD_MODEL, SHAPES_OF_THEN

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
    # assert: the new words, and the one level a name says (si#450)
    text = path.read_text(encoding="utf-8")
    assert rc == 0 and [line.strip() for line in text.splitlines() if "level =" in line] == ['level = "unit"']
    assert re.sub(r'\n *level = "unit"', "", text) == modelwords.swap(OLD_MODEL)
    # and what it gives now is what the hand-written YAML of the same product says, with that level
    wanted = yaml.safe_load(SHAPES_OF_THEN)
    wanted["ci"]["test"]["tasks"]["unit"]["level"] = "unit"
    assert yaml.safe_load(modelstart.generated("shapes", tmp_path)) == wanted


def test_a_rewriting_that_says_something_else_writes_nothing(tmp_path, monkeypatch, capsys):
    # arrange: one help text is lost on the way
    path = _product(tmp_path, OLD_MODEL)
    swap = modelwords.swap
    monkeypatch.setattr(modelwords, "swap", lambda text, **how: swap(text, **how).replace('help = "', 'help = "x', 1))
    # act
    rc = migratefirn.migrate(tmp_path)
    # assert
    assert rc == 1 and "gives another manifest" in capsys.readouterr().err
    assert path.read_text(encoding="utf-8") == OLD_MODEL


def test_the_model_as_it_was_is_refused_with_the_command(tmp_path):
    _product(tmp_path, OLD_MODEL)
    with pytest.raises(modelstart.ModelWrong, match="(?s)words of an earlier simplon, first on .*error.*simplon manifest migrate$") as said:
        modelstart.generated("shapes", tmp_path)
    assert len(str(said.value).splitlines()) < 20, "one error of firn's, so the way out is on the screen"


def test_a_model_with_a_class_of_its_own_is_migrated(tmp_path, capsys):
    # arrange: what the model runs tasks with is a class of the product, over the kernel's
    own = "\nPack typeOf firn.core.Class extends simplon.pipeline.TaskCommand {\n}\n"
    before = OLD_MODEL.replace("run pack {", "run pack typeOf Pack {", 1) + own
    assert before.count("typeOf Pack {") == 1
    path = _product(tmp_path, before)
    # act
    rc = migratefirn.migrate(tmp_path)
    # assert
    assert rc == 0, capsys.readouterr().err
    assert "extends simplon.pipeline.Task {" in path.read_text(encoding="utf-8")


#: What si#450 renamed, among names that moved a release before, as that release left them.
SUITES = """\
product: shapes
words: 2
ci:
  build:
    tasks:
      site: { command: "build:site" }
  test:
    tasks:
      suite: { command: "test:suite", with: { name: suite } }
suites:
  runs:
    - { name: suite, suite: tests, results: clear }
"""


def _of_the_last_release() -> str:
    model = _export(SUITES).text
    for new, old in (("simplon.catalogue.test_suite\n", "simplon.catalogue.test_gate\n"), ("    runs suite {", "    gates suite typeOf simplon.manifest.SuiteGate {")):
        assert new in model, new
        model = model.replace(new, old)
    return model


def test_a_model_the_last_release_left_is_migrated(tmp_path, capsys):
    """Its words are the new ones and so are the names that moved with them; two names of its own release are old."""
    # arrange
    path = _product(tmp_path, _of_the_last_release())
    with pytest.raises(modelstart.ModelWrong, match="(?s)words of an earlier simplon.*simplon manifest migrate"):
        modelstart.generated("shapes", tmp_path)
    # act
    rc = migratefirn.migrate(tmp_path)
    # assert
    assert rc == 0, capsys.readouterr().err
    assert path.read_text(encoding="utf-8") == _export(SUITES).text.replace("runs suite {", "runs suite typeOf simplon.manifest.SuiteRun {")
    assert yaml.safe_load(modelstart.generated("shapes", tmp_path)) == yaml.safe_load(SUITES)
    capsys.readouterr()
    assert migratefirn.migrate(tmp_path) == 0 and "nothing to migrate" in capsys.readouterr().out


def test_a_task_in_a_group_its_new_name_does_not_allow_is_named_by_the_migration_of_a_model(tmp_path, capsys):
    # arrange: the census as a leaf of the tests, in the words of 0.99.0
    _product(tmp_path, _export("product: shapes\nwords: 2\nci:\n  test:\n    tasks:\n      census: { command: \"support:workflows-census\", "
                               "with: { output: census.json } }\n").text.replace(
        "command = simplon.catalogue.support_workflows_census", "task = simplon.catalogue.docs_workflows_census"))
    # act
    rc = migratefirn.migrate(tmp_path)
    # assert
    said = capsys.readouterr()
    text = " ".join((said.out + said.err).split())
    assert rc == 0 and "Move the task to `support: tasks: census:`" in text
    assert "typed `support census` and no longer `test census`" in text
