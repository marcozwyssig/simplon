"""One place for every action and image the kernel names itself, and the check for newer ones (si#1399)."""
from __future__ import annotations

import io
import json
import re
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from simplon.adapters import docker, pins
from simplon.kernel import run
from simplon.tasks import pinreport

ROOT = Path(__file__).resolve().parents[3]
_USES = re.compile(r"^\s*(?:- )?uses: (\S+)(?: # (\S+))?$")


def _uses(text: str) -> "list[tuple[str, str]]":
    return [(found[1], found[2] or "") for line in text.splitlines() if (found := _USES.match(line))]


# --- the pins ---------------------------------------------------------------------------------------------------


def test_every_action_of_the_own_workflows_is_a_commit_with_its_version_beside_it():
    # arrange
    known = {(pin.commit, pin.version) for pin in pins.ACTIONS.values()}

    # act
    found = [(path.name, *use) for path in sorted((ROOT / ".github" / "workflows").glob("*.yml"))
             for use in _uses(path.read_text(encoding="utf-8"))]

    # assert
    assert found
    assert [use for use in found if (use[1].partition("@")[2], use[2]) not in known] == []


def test_every_pinned_action_is_a_whole_commit_and_a_whole_version():
    # act / assert
    for name, pin in pins.ACTIONS.items():
        assert re.fullmatch(r"[0-9a-f]{40}", pin.commit), name
        assert re.fullmatch(r"v\d+\.\d+\.\d+", pin.version), name


def test_no_module_names_an_action_or_an_image_of_its_own():
    """The census: a second place would be one the check for newer versions never asks about."""
    # arrange
    action = re.compile(r"[\"'][\w-]+/[\w./-]+@(?:v\d|release/|[0-9a-f]{40})")
    pinned = re.compile(r"pinned_image\(\s*f?[\"']")

    # act
    found = [f"{path.relative_to(ROOT)}: {match[0]}" for path in sorted((ROOT / "src/python/simplon").rglob("*.py"))
             if path.name != "pins.py"
             for pattern in (action, pinned) for match in pattern.finditer(path.read_text(encoding="utf-8"))
             if "{IMAGE_REPOSITORY}" not in path.read_text(encoding="utf-8")[match.start():match.end() + 30]]

    # assert: `tasks/docs.py` puts the product's own version behind a name, which is the product's pin
    assert found == []


def test_every_image_is_pinned_by_digest_or_says_why_not():
    # act / assert
    for name, image in pins.IMAGES.items():
        assert docker.pinned_image(image, name) == image
        assert ("@sha256:" in image) != (name in pins.BY_TAG), name
        assert ":" in image.partition("@")[0].rpartition("/")[2], f"{name} names no version a reader can read"
    assert all(len(why) > 40 for why in pins.BY_TAG.values())


def test_the_image_a_workflow_registers_emulation_with_is_named_by_digest():
    # act
    images = [image for path in (ROOT / ".github" / "workflows").glob("*.yml")
              for image in re.findall(r"^\s+image: (\S+)$", path.read_text(encoding="utf-8"), re.M)]

    # assert
    assert images and set(images) == {pins.IMAGES["binfmt"]}


# --- which version is newer -------------------------------------------------------------------------------------


@pytest.mark.parametrize(("tag", "tags", "expected"), [
    ("v4.4.0", ["v4", "v4.4.0", "v7.0.1", "v10.0.0-rc.1", "main"], "v7.0.1"),
    ("v4.4.0", ["v4.3.9", "v4.4.0"], None),
    ("v0.9.0", ["v0.9.0", "v0.10.0"], "v0.10.0"),
    ("18-alpine", ["18-alpine", "19-bookworm", "19-alpine", "19rc1-alpine"], "19-alpine"),
    ("qemu-v10.2.3", ["qemu-v10.2.3", "qemu-v11.0.0-60", "qemu-v10.3.0", "buildkit-v12.0.0"], "qemu-v10.3.0"),
    ("43", ["rawhide", "43", "44", "43.1"], "44"),
])
def test_only_a_tag_of_the_same_form_counts_as_newer(tag, tags, expected):
    # act / assert
    assert pins.newer(tag, tags) == expected


# --- the check ----------------------------------------------------------------------------------------------------


COMMIT, OTHER = "a" * 40, "b" * 40
DIGEST, REBUILT = "sha256:" + "1" * 64, "sha256:" + "2" * 64


@pytest.fixture
def two(monkeypatch):
    """One action and one image, and what answers for them."""
    monkeypatch.setattr(pins, "ACTIONS", {"some/action": pins.Action(COMMIT, "v1.0.0")})
    monkeypatch.setattr(pins, "IMAGES", {"tool": f"some/tool:1.0@{DIGEST}"})
    answers = {"refs": {"v1.0.0": COMMIT}, "tags": ["1.0"], "digest": DIGEST}
    monkeypatch.setattr(pinreport, "_action_tags", lambda name: answers["refs"])
    monkeypatch.setattr(pins, "image_tags", lambda image: answers["tags"])
    monkeypatch.setattr(pins, "image_digest", lambda image: answers["digest"])
    return answers


def test_everything_up_to_date_is_green_and_says_so(two, capsys):
    # act
    rc = pinreport.report()

    # assert
    said = capsys.readouterr().out
    assert rc == 0
    assert "some/action v1.0.0: no newer version" in said and "some/tool:1.0: no newer version" in said


def test_a_newer_version_is_named_with_what_to_write_and_is_not_red(two, capsys):
    # arrange
    two.update(refs={"v1.0.0": COMMIT, "v2.0.0": OTHER}, tags=["1.0", "1.1"])

    # act
    rc = pinreport.report()

    # assert
    said = capsys.readouterr().out
    assert rc == 0
    assert f"some/action v1.0.0: v2.0.0 exists, {OTHER}" in said
    assert "some/tool:1.0: 1.1 exists" in said


def test_a_tag_that_now_names_something_else_is_said(two, capsys):
    # arrange
    two.update(refs={"v1.0.0": OTHER}, digest=REBUILT)

    # act
    rc = pinreport.report()

    # assert
    said = "".join(capsys.readouterr())
    assert rc == 0
    assert f"some/action v1.0.0: the tag now names {OTHER}" in said
    assert f"some/tool:1.0: the tag now names {REBUILT}" in said


def test_not_asked_is_red_and_never_no_newer_version(two, monkeypatch, capsys):
    # arrange
    def refused(_):
        raise pins.NotAsked("HTTP 429")
    monkeypatch.setattr(pins, "image_tags", refused)

    # act
    rc = pinreport.report()

    # assert: the other one is still asked
    said = "".join(capsys.readouterr())
    assert rc == 1
    assert "some/tool:1.0: could not ask: HTTP 429" in said
    assert "some/tool:1.0: no newer" not in said and "some/action v1.0.0: no newer version" in said


@pytest.mark.parametrize("listing", [{}, {"v0.9.0": OTHER}])
def test_a_list_without_the_pinned_version_is_not_an_answer(two, listing, capsys):
    """An empty list, or one of something else, must not read as up to date."""
    # arrange
    two.update(refs=listing)

    # act
    rc = pinreport.report()

    # assert
    assert rc == 1
    assert "some/action v1.0.0: could not ask: the list does not hold v1.0.0" in "".join(capsys.readouterr())


def test_the_tags_of_an_action_are_the_commits_behind_them(monkeypatch):
    # arrange: an annotated tag names a tag object first and its commit on the `^{}` line
    said = f"{'c' * 40}\trefs/tags/v1.0.0\n{COMMIT}\trefs/tags/v1.0.0^{{}}\n{OTHER}\trefs/tags/v2.0.0\n"
    monkeypatch.setattr(pinreport.gitops, "run", lambda argv, **_: run.Result(0, said, ""))

    # act / assert
    assert pinreport._action_tags("some/action") == {"v1.0.0": COMMIT, "v2.0.0": OTHER}


def test_a_git_that_fails_was_not_asked(monkeypatch):
    # arrange
    monkeypatch.setattr(pinreport.gitops, "run", lambda argv, **_: run.Result(128, "", "fatal: could not resolve host\n"))

    # act / assert
    with pytest.raises(pins.NotAsked, match="could not resolve host"):
        pinreport._action_tags("some/action")


class _Answer(io.BytesIO):
    def __init__(self, body: bytes, headers: "dict[str, str]"):
        super().__init__(body)
        self.headers = headers


def test_a_registry_is_asked_with_a_token_for_reading_and_page_by_page(monkeypatch):
    # arrange
    asked = []

    def answer(request, timeout):
        asked.append((request.full_url, request.get_header("Authorization")))
        if "/token" in request.full_url:
            return _Answer(json.dumps({"token": "t"}).encode(), {})
        if request.get_header("Authorization") is None:
            raise urllib.error.HTTPError(request.full_url, 401, "", {
                "WWW-Authenticate": 'Bearer realm="https://auth.example/token",service="s",scope="repository:some/tool:pull"',
            }, io.BytesIO())
        if "last=" in request.full_url:
            return _Answer(b'{"tags": ["1.1"]}', {})
        return _Answer(b'{"tags": ["1.0"]}', {"Link": '</v2/some/tool/tags/list?last=1.0&n=1000>; rel="next"'})
    monkeypatch.setattr(urllib.request, "urlopen", answer)

    # act
    tags = pins.image_tags("some/tool:1.0")

    # assert
    assert tags == ["1.0", "1.1"]
    assert asked[0][0] == "https://registry-1.docker.io/v2/some/tool/tags/list?n=1000"
    assert asked[1][0] == "https://auth.example/token?service=s&scope=repository%3Asome%2Ftool%3Apull"
    assert asked[-1] == ("https://registry-1.docker.io/v2/some/tool/tags/list?last=1.0&n=1000", "Bearer t")


@pytest.mark.parametrize(("image", "expected"), [
    ("busybox:1.36", ("registry-1.docker.io", "library/busybox", "1.36")),
    ("some/tool:1@sha256:00", ("registry-1.docker.io", "some/tool", "1")),
    ("ghcr.io/a/b/c:v1", ("ghcr.io", "a/b/c", "v1")),
    ("localhost:5000/a:v1", ("localhost:5000", "a", "v1")),
])
def test_where_an_image_is_asked_about(image, expected):
    # act / assert
    assert pins.parts(image) == expected


@pytest.mark.parametrize("broken", [urllib.error.URLError("no route"), TimeoutError("timed out"),
                                    urllib.error.HTTPError("https://x", 429, "", {}, io.BytesIO())])
def test_a_registry_that_does_not_answer_was_not_asked(broken, monkeypatch):
    # arrange
    def refuse(request, timeout):
        raise broken
    monkeypatch.setattr(urllib.request, "urlopen", refuse)

    # act / assert
    with pytest.raises(pins.NotAsked):
        pins.image_tags("some/tool:1.0")
