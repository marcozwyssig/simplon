"""What is newer than the actions and images the kernel names itself (si#1399), the body of `support:pins`.

A PROPOSAL AND NO GATE. It changes nothing, and a newer version is no failure. That a pin could not be asked about is one, because
"not asked" must not read as "nothing newer".
"""
from __future__ import annotations

from functools import partial
from typing import Callable, Iterable

from simplon.adapters import pins
from simplon.kernel import log
from simplon.tasks import gitops


def _said(tag: str, tags: Iterable[str]) -> "str | None":
    """The newer tag, or None; a list that lacks the pinned tag is no answer."""
    listed = list(tags)
    if tag not in listed:
        raise pins.NotAsked(f"the list does not hold {tag}")
    return pins.newer(tag, listed)


def _action_tags(name: str) -> "dict[str, str]":
    """The tags of an action's repository. Through git, which needs no login and counts against no limit of the API."""
    listed = gitops.git(gitops.ROOT, "ls-remote", "--tags", f"https://github.com/{name}")
    if not listed.ok:
        raise pins.NotAsked((listed.err.strip().splitlines() or ["git ls-remote said nothing"])[-1])
    return pins.commits(listed.out)


def _action_lines(name: str, pin: pins.Action) -> "list[str]":
    tags = _action_tags(name)
    found = _said(pin.version, tags)
    moved = [] if tags[pin.version] == pin.commit else [f"the tag now names {tags[pin.version]}"]
    return [*moved, f"{found} exists, {tags[found]}" if found else "no newer version"]


def _image_lines(image: str) -> "list[str]":
    named = image.partition("@")[2]
    tags = _action_tags(pins.RELEASED_BY[image]) if image in pins.RELEASED_BY else pins.image_tags(image)
    found = _said(pins.parts(image)[2], tags)
    now = pins.image_digest(image) if named else ""
    moved = [] if now == named else [f"the tag now names {now}, so it was built again"]
    return [*moved, f"{found} exists" if found else "no newer version"]


def report() -> int:
    """Say for every pin what is newer. 0 when each was asked, whatever is newer; 1 when one could not be."""
    asked: "list[tuple[str, Callable[[], list[str]]]]" = [
        *((f"{name} {pin.version}", partial(_action_lines, name, pin)) for name, pin in pins.ACTIONS.items()),
        *((image.partition("@")[0], partial(_image_lines, image)) for image in pins.IMAGES.values())]
    rc = 0
    for what, ask in asked:
        try:
            for line in ask():
                (log.ok if line.startswith("no newer") else log.info)(f"{what}: {line}")
        except pins.NotAsked as why:
            log.error(f"{what}: could not ask: {why}")
            rc = 1
    log.info("nothing was changed; the pins stand in simplon/adapters/pins.py")
    return rc
