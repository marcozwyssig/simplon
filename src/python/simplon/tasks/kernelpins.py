"""`test:kernel-pins` - the product's two kernel pins name one simplon version (si#682).

A product's launcher reaches the kernel two ways: the venv route installs what the orchestrator's
`requirements.txt` pins (`simplon==X.Y.Z`), the container route runs the image `image.pin` names
(`...simplon:vX.Y.Z@sha256:...`). The launcher promises both give the same verdicts, which two kernels
cannot, and the drift is silent: on the container route the requirements.txt kernel is installed into
the user base and shadows the image's (firn#198). The launcher's own stale check (si#366) catches that
only on the container route, and only with docker up; this command is the text comparison for every route.

A TEXT CHECK AND NOTHING MORE: no docker, no network. It compares the version in the image's TAG with
the `simplon==` version; whether the tag still resolves to the digest beside it is the registry's business.
The wording mirrors firn's `kernelPinsAgree`, which this command replaces.

OPT-IN, and therefore never green over nothing. A product that placed this command and carries only one of
the two pins (no image.pin, no `simplon==` line, an editable install) has nothing for it to rule on;
"the pins agree" about a pin that does not exist would be the recurring defect, so that is red too and
says which pin is missing.

Both paths come from the launcher, which exports them on both routes (`LAUNCH_ORCH_DIR`,
`LAUNCH_IMAGE_PIN`); a run without them is red naming the variable rather than guessing a path.
"""
from __future__ import annotations

import os
import re
from pathlib import Path

from simplon.kernel import log
from simplon.manifest import context

_PINNED = re.compile(r"^simplon(\[[^\]]*\])?==(\S+)$")
_EDITABLE = re.compile(r"^(-e|--editable)\s+(\S+)")
_TAGGED = re.compile(r"^[^@]*:v([^:@/]+)(@\S*)?$")


def _lines(path: Path) -> list[str]:
    """The lines of `path` with comments and surrounding blanks taken off, empty lines dropped."""
    return [s for s in (line.split("#", 1)[0].strip() for line in path.read_text(encoding="utf-8").splitlines())
            if s]


def pinned_in(requirements: Path) -> tuple[str | None, str | None]:
    """The `simplon==` version a requirements file pins, extras allowed, and - when it pins none - the
    editable install line it carries instead, if any."""
    lines = _lines(requirements)
    for line in lines:
        if match := _PINNED.match(line):
            return match.group(2), None
    editable = next((m.group(0) for m in map(_EDITABLE.match, lines) if m), None)
    return None, editable


def tagged_in(image_pin: Path) -> str | None:
    """The version in the `:vX.Y.Z` tag of the reference the launcher reads from an image pin - its first
    line that is neither blank nor a comment - or None."""
    lines = [line.strip() for line in image_pin.read_text(encoding="utf-8").splitlines()]
    reference = next((line for line in lines if line and not line.startswith("#")), None)
    match = _TAGGED.match(reference) if reference else None
    return match.group(1) if match else None


def _name(path: Path, root: Path) -> str:
    try:
        return path.relative_to(root).as_posix()
    except ValueError:
        return str(path)


def check() -> int:
    """Fail unless the orchestrator's `simplon==` pin and image.pin's tag name the same simplon version."""
    for variable in ("LAUNCH_ORCH_DIR", "LAUNCH_IMAGE_PIN"):
        if not os.environ.get(variable, "").strip():
            log.error(f"{variable} is not set: test:kernel-pins reads the pins the launcher names, so run it "
                      f"through the product's launcher")
            return 1
    root = context.current().root
    requirements = Path(os.environ["LAUNCH_ORCH_DIR"].strip()) / "requirements.txt"
    image_pin = Path(os.environ["LAUNCH_IMAGE_PIN"].strip())
    req_name, pin_name = _name(requirements, root), _name(image_pin, root)

    missing = None
    pinned = tagged = None
    if not requirements.is_file():
        missing = f"{req_name} does not exist"
    elif not image_pin.is_file():
        missing = f"{pin_name} does not exist"
    else:
        pinned, editable = pinned_in(requirements)
        tagged = tagged_in(image_pin)
        if pinned is None:
            missing = (f"{req_name} installs simplon editable ({editable}), not a simplon==X.Y.Z pin" if editable
                       else f"{req_name} pins no simplon==X.Y.Z")
        elif tagged is None:
            missing = f"{pin_name} names no image tagged :vX.Y.Z"
    if missing:
        log.error(f"the kernel pins cannot be compared: {missing}. test:kernel-pins needs both pins; a "
                  f"product that carries only one has nothing for it to check and should not place it.")
        return 1
    if pinned != tagged:
        log.error(f"the kernel pins disagree: {req_name} pins simplon=={pinned} and {pin_name} pins v{tagged}. "
                  f"Both name the same simplon version and move in one commit.")
        return 1
    log.ok(f"the kernel pins agree: {req_name} and {pin_name} both name simplon {pinned}")
    return 0
