"""The run of an image that starts products (si#1461), with the real firn and the stand-in starter of `starterimage`. AAA throughout."""
import subprocess

import pytest

import starterimage
from conftest import docker_is_usable
from simplon.adapters import modelstart, startimage
from simplon.manifest import startchoices
from simplon.manifest.startchoices import StartRefused

pytestmark = pytest.mark.skipif(not docker_is_usable(), reason="no docker answers here")

#: What would open something in a template, a shell or a firn string.
TITLE = 'K"a\\n $x ${y} <<z>> $(id) `id` üß \'q\' & # %s'


@pytest.fixture(scope="module")
def image():
    with starterimage.built(lambda choices: choices["combinations"][0]["questions"][0].update(text={"longest": 80})) as tag:
        startimage.get_ready(tag)
        yield tag


def _answers(image: str, product: str = "ledger", **replaced: str) -> str:
    choices = startchoices.read(startimage.choices(image))
    given = {"title": TITLE, "login": "gitlab", "owner": "acme"}
    return startchoices.answered(choices, product=product, image=image, given=given, replaced=replaced).firn


def test_the_answers_come_out_of_firn_as_they_were_given(image):
    # act
    files = startimage.product(image, _answers(image, libraryVersion="0.13.0.dev1"), "ledger")

    # assert
    assert sorted(files) == [".gitignore", "README.md", "src/firn/delivery/ledger.firn", "src/python/orchestrator/orchestrator/note.py",
                             "src/text/title.txt"]
    assert files["src/text/title.txt"].decode() == f"{TITLE}\n"
    assert files["README.md"].decode() == (f"# {TITLE}\n\nledger of acme, login GitLab, combination web, made by {image}\n"
                                           "library 0.13.0.dev1\n")


def test_a_rule_of_the_image_reaches_the_person_in_firns_words(image):
    # act: simplon takes the name, the stand-in's own rule does not
    with pytest.raises(StartRefused) as refused:
        startimage.product(image, _answers(image, product="led--ger"), "led--ger")

    # assert
    assert "error[E025]: a product's name has single hyphens only, and none at its end" in str(refused.value)
    assert 'product = "led--ger"' in str(refused.value)


@pytest.mark.parametrize("change, says", [
    (lambda text: text.replace('  owner = "acme"\n', ""), r"does not take these answers:(?s:.)*error\[E004\](?s:.)*owner"),
    (lambda text: text.replace("starter.GitLab", "starter.Okta"), r"does not take these answers:(?s:.)*error\[E200\](?s:.)*Okta"),
])
def test_firn_refuses_what_is_missing_or_unknown(image, change, says):
    with pytest.raises(StartRefused, match=says):
        startimage.product(image, change(_answers(image)), "ledger")


def test_an_image_that_cannot_start_a_product_is_named(image):
    with pytest.raises(StartRefused, match="cannot start a product: it has no /opt/start/choices.json"):
        startimage.choices(modelstart.FIRN_IMAGE)


def test_a_product_that_is_too_large_does_not_leave_the_container(image, monkeypatch):
    # arrange
    monkeypatch.setattr(startimage, "_START", startimage._START.replace(f"-le {startimage._MOST_TAR}", "-le 1000"))

    # act / assert
    with pytest.raises(StartRefused, match="is larger than 20 MB"):
        startimage.product(image, _answers(image), "ledger")


def test_a_run_leaves_no_container(image):
    # act
    startimage.product(image, _answers(image), "ledger")

    # assert
    left = subprocess.run(["docker", "ps", "-aq", "--filter", f"ancestor={image}"], capture_output=True, text=True, check=True)
    assert left.stdout == ""
