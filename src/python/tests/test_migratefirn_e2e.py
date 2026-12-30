"""si#1422 against the real firn image: a model of 0.99.0 is migrated, and what the proof rests on is that release's metamodel.

The model holds every shape a manifest has (`test_deliverymodel.py`). AAA throughout.
"""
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
    # assert: and what it gives now is what the hand-written YAML of the same product says
    assert rc == 0 and path.read_text(encoding="utf-8") == modelwords.swap(OLD_MODEL)
    now = modelstart.generated("shapes", tmp_path)
    assert yaml.safe_load(now) == yaml.safe_load(SHAPES_OF_THEN)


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
    with pytest.raises(modelstart.ModelWrong, match="(?s)words of before si#1422, first on .*error.*simplon manifest migrate$") as said:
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


#: Each command that moved, on a task: one at its place, and the census where a derived workflow ran it.
MOVED = """\
product: shapes
words: 2
ci:
  build:
    tasks:
      site: { command: "build:site" }
      reference: { command: "build:cli-reference", with: { output: site/commands.md } }
      page: { command: "build:acceptance-page", with: { output: site/acceptance.md } }
      docs: { command: "build:documents" }
support:
  tasks:
    census: { command: "support:workflows-census", with: { output: census.json } }
"""


def _with_the_old_names() -> str:
    model = _export(MOVED).text
    for old, new in modelwords.NAMES.items():
        assert model.count(f"command = simplon.catalogue.{new}\n") == 1, new
        model = model.replace(f"simplon.catalogue.{new}\n", f"simplon.catalogue.{old}\n")
    return model


def test_a_model_in_the_new_words_has_its_coordinates_moved(tmp_path, capsys):
    # arrange
    path = _product(tmp_path, _with_the_old_names())
    with pytest.raises(modelstart.ModelWrong, match="(?s)words of before si#1422.*simplon manifest migrate"):
        modelstart.generated("shapes", tmp_path)
    # act
    rc = migratefirn.migrate(tmp_path)
    # assert
    assert rc == 0, capsys.readouterr().err
    assert path.read_text(encoding="utf-8") == _export(MOVED).text
    assert yaml.safe_load(modelstart.generated("shapes", tmp_path)) == yaml.safe_load(MOVED)
    capsys.readouterr()
    assert migratefirn.migrate(tmp_path) == 0 and "nothing to migrate" in capsys.readouterr().out


@pytest.mark.parametrize("name", sorted(modelwords.NAMES))
def test_a_model_with_one_name_that_moved_among_new_ones_is_migrated(name, tmp_path, capsys):
    """What a release that moved the others left: the metamodel it was written against has their new names (si#450)."""
    # arrange
    new = _export(MOVED).text
    path = _product(tmp_path, new.replace(f"simplon.catalogue.{modelwords.NAMES[name]}\n", f"simplon.catalogue.{name}\n"))
    assert path.read_text(encoding="utf-8") != new
    # act
    rc = migratefirn.migrate(tmp_path)
    # assert
    assert rc == 0, capsys.readouterr().err
    assert path.read_text(encoding="utf-8") == new


def test_a_task_in_a_group_its_new_name_does_not_allow_is_named_by_the_migration_of_a_model(tmp_path, capsys):
    # arrange: the census as a leaf of the tests
    elsewhere = MOVED.replace("support:\n", "  test:\n").replace("  tasks:\n    census", "    tasks:\n      census")
    model = _export(elsewhere).text
    for old, new in modelwords.NAMES.items():
        model = model.replace(f"simplon.catalogue.{new}\n", f"simplon.catalogue.{old}\n")
    _product(tmp_path, model)
    # act
    rc = migratefirn.migrate(tmp_path)
    # assert
    said = capsys.readouterr()
    text = " ".join((said.out + said.err).split())
    assert rc == 0 and "Move the task to `support: tasks: census:`" in text
    assert "typed `support census` and no longer `test census`" in text
