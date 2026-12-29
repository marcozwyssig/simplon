"""What firn says about a file outside the product's root is counted and not shown (si#1418).

A firn project may build on a library that is not the product's: one inside the pinned image, say. Nobody can act on a
diagnostic about it here, because the file is not in the checkout, and its text is the library's, not this product's.

So every firn run of `firngen` goes through `screen` before anything reads or prints it. A warning whose file lies
outside is counted. An error keeps its code and the places of it that are the product's own. A place inside the root
is shown as firn writes it.

WHERE THE PROJECT BUILDS ON SUCH A LIBRARY (`builds_on_outside`), output that is no diagnostic firn places is not shown
either, only counted: a stack trace or a report this kernel cannot read may quote anything. For every other project it is
shown as before, because it is all there is to say what went wrong.

WHAT GETS THROUGH ON PURPOSE is a message of the library's about the product's own model: a rule the library defines is
broken at a place inside the root. Its text is the library author's, and it is the one line that says what to change here,
so it is shown whole. Who writes such a rule writes its message for the people who build on the library.

`DELIVERY_FIRN_DEPENDENCIES=show` shows all of it on a person's machine, and never in CI.
"""
from __future__ import annotations

import json
import os
import posixpath
import re
import tomllib
from collections import Counter
from collections.abc import Mapping
from dataclasses import replace
from pathlib import Path

from simplon.adapters import hostinstall
from simplon.kernel import log
from simplon.kernel.run import Result

SHOW_ENV = "DELIVERY_FIRN_DEPENDENCIES"
SHOW = "show"
#: What stands in an error's place.
WITHHELD = "in a dependency outside this product, so its text is not shown"
#: The warnings a verdict of the kernel's rests on: never dropped, whatever file they name.
RULED_ON = ("W105", "W300", "W301")
#: The codes a container ends with when docker never ran firn in it: what is on stderr is docker's then.
_DOCKERS = (125, 126, 127)

_HEAD = re.compile(r"^(error|warning)\[([A-Z]\d+)\]")
_PLACE = re.compile(r"^\s*(?:-->|:::) (.+?):(\d+):(\d+)\s*$")
_INSIDE_A_BLOCK = re.compile(r"^\s*(?:\d+ )?\s*\||^\s*= |^\s*$")
#: `E107: firn.toml:9:20: ...`, how firn says that it could not load the project.
_ONE_LINE = re.compile(r"^([EW]\d+): (.+?):(\d+)(?::(\d+))?: ")
_COUNT = re.compile(r"^\d+ output files?: ")
#: What firn says of an argument it does not know: it quotes the kernel's own command line, and no model.
_USAGE = re.compile(r"^Unmatched arguments? (?:at|from) index \d+: ")
#: The keys of firn's JSON reports that hold no text of a model.
_PLAIN_KEYS = ("run", "files", "report", "changed", "added", "removed", "moved", "regions", "usageError")


def _outside(file: str, cwd: str, root: str) -> bool:
    """Whether `file`, as firn names it from `cwd` below the mounted `root`, is no file of the product's."""
    path = posixpath.normpath(posixpath.join(root, cwd, file))
    return ".jar" in file or not (path == root or path.startswith(f"{root}/"))


def builds_on_outside(root: Path, cwd: str) -> bool:
    """Whether the firn project at `cwd` has a dependency outside `root`, at any depth. One that cannot be read counts
    as having one: the doubt costs a line here, and there a private text."""
    todo, seen = [os.path.normpath(root / cwd)], set()
    top = os.path.normpath(root)
    while todo:
        at = todo.pop()
        if at in seen:
            continue
        seen.add(at)
        if at != top and not at.startswith(top + os.sep):
            return True
        try:
            entries = tomllib.loads((Path(at) / "firn.toml").read_text(encoding="utf-8")).get("dependencies") or {}
            todo += [os.path.normpath(os.path.join(at, entry["path"])) for entry in entries.values()]
        except FileNotFoundError:
            continue            # firn says so itself, and there is nothing it could have loaded from there
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return True
    return False


class _Screen:
    """One run's output, and what of it was held back."""

    def __init__(self, cwd: str, workdir: str, base: Path, outside: bool) -> None:
        self.cwd, self.workdir, self.base, self.outside = cwd, workdir, base, outside
        self.held: Counter[str] = Counter()

    def _out(self, file: object) -> bool:
        return _outside(str(file), self.cwd, self.workdir) if file else self.outside

    # --- the text reports ---

    def text(self, text: str, *, dockers: bool = False) -> str:
        kept: list[str] = []
        block: list[str] = []

        def close() -> None:
            if block:
                kept.extend(self._block(block))
                block.clear()

        for line in text.splitlines(keepends=True):
            if _HEAD.match(line):
                close()
                block.append(line)
            elif block and not _COUNT.match(line) and (
                    _PLACE.match(line) or _INSIDE_A_BLOCK.match(line) or not any(map(_PLACE.match, block))):
                block.append(line)
            else:
                close()
                kept.extend(self._loose(line, dockers))
        close()
        return "".join(kept)

    def _block(self, block: list[str]) -> list[str]:
        """One diagnostic: its head, then one stretch for each place it names."""
        starts = [i for i, line in enumerate(block) if _PLACE.match(line)]
        places = [match for line in block if (match := _PLACE.match(line))]
        first = places[0][1] if places else ""
        if not self._out(first):
            shown = block[:starts[0]] if starts else list(block)
            for at, start in enumerate(starts):
                end = starts[at + 1] if at + 1 < len(starts) else len(block)
                if not self._out(places[at][1]):
                    shown += block[start:end]
                else:
                    self.held["place"] += 1
            return shown
        head = _HEAD.match(block[0])
        assert head is not None
        self.held[head[1]] += 1
        if head[1] == "warning" and head[2] not in RULED_ON:
            return []
        own = [f"  --> {p[1]}:{p[2]}:{p[3]}\n" for p in places if not self._out(p[1])]
        return [f"{head[1]}[{head[2]}]: {WITHHELD}\n", *own]

    def _loose(self, line: str, dockers: bool) -> list[str]:
        """A line that belongs to no diagnostic."""
        said = line.strip()
        one = _ONE_LINE.match(line)
        if one:
            if not self._out(one[2]):
                return [line]
            self.held["error" if one[1].startswith("E") else "warning"] += 1
            return [f"{one[1]}: {WITHHELD}\n"]
        if not self.outside or not said or dockers or _COUNT.match(line) or _USAGE.match(line) \
                or (not self._out(said) and os.path.isfile(self.base / said)):
            return [line]
        self.held["line"] += 1
        return []

    # --- the JSON reports ---

    def report(self, text: str) -> str:
        """`text` as firn's JSON report, or as text when it is none. Untouched when nothing in it is outside."""
        try:
            whole = json.loads(text)
        except ValueError:
            return self.text(text)
        if isinstance(whole, list):
            clean: object = self._diagnostics(whole)
        elif isinstance(whole, dict):
            clean = {key: value for key, value in ((k, self._part(k, v)) for k, v in whole.items()) if value is not None}
        else:
            return self.text(text)
        return text if clean == whole else json.dumps(clean, ensure_ascii=False) + "\n"

    def _part(self, key: str, value: object) -> object:
        if key == "diagnostics" and isinstance(value, list):
            return self._diagnostics(value)
        if key == "warnings" and isinstance(value, list):
            return self._warnings(value)
        if key in ("breaks", "unsettled") and isinstance(value, list):
            inside = [e for e in value if isinstance(e, Mapping) and not self._out(e.get("file"))]
            self.held["place"] += len(value) - len(inside)
            return inside
        if key == "ioError" and isinstance(value, Mapping):
            return {**value, "message": self.text(str(value.get("message"))).strip() or WITHHELD}
        if key == "error" and isinstance(value, Mapping):
            said = self._diagnostics([{"severity": "ERROR", **value}])[0]
            unsettled = self._part("unsettled", value.get("unsettled") or [])
            return {**{k: v for k, v in said.items() if k in value or k == "message"},
                    **({"unsettled": unsettled} if "unsettled" in value else {})}
        if self.outside and key not in _PLAIN_KEYS:
            self.held["line"] += 1
            return None
        return value

    def _diagnostics(self, found: list) -> list[dict]:
        kept = []
        for d in found:
            if not isinstance(d, Mapping):
                self.held["line"] += 1
                continue
            related = [r for r in d.get("related") or [] if not self._out(_file(r))]
            if not self._out(_file(d)):
                self.held["place"] += len(d.get("related") or []) - len(related)
                kept.append({**d, **({"related": related} if d.get("related") else {})})
                continue
            code, warning = str(d.get("code")), str(d.get("severity", "ERROR")).upper() == "WARNING"
            self.held["warning" if warning else "error"] += 1
            if warning and code not in RULED_ON:
                continue
            own = [f"{s.get('file')}:{s.get('line')}:{s.get('column')}" for r in related if (s := r.get("span"))]
            kept.append({**{k: d[k] for k in ("severity", "code") if k in d},
                         "message": WITHHELD + (f"; it is also about {', '.join(own)}" if own else "")})
        return kept

    def _warnings(self, found: list) -> list[dict]:
        kept = []
        for w in found:
            where = str(w.get("where") or "") if isinstance(w, Mapping) else ""
            if isinstance(w, Mapping) and not self._out(where):
                kept.append(dict(w))
                continue
            self.held["warning"] += 1
            code = str(w.get("sentence", ""))[:4] if isinstance(w, Mapping) else ""
            if code in RULED_ON:
                kept.append({"sentence": f"{code}: {WITHHELD}", "where": "a dependency"})
        return kept


def _file(entry: Mapping) -> object:
    """The file a diagnostic, or a place it is also about, names."""
    at = entry.get("primary") or entry.get("span") or entry
    return at.get("file") if isinstance(at, Mapping) else None


def screen(where: str, result: Result, cwd: str, workdir: str, root: Path, library: str,
           env: Mapping[str, str] | None = None) -> Result:
    """`result` without what firn said about files outside `root`, which is mounted at `workdir`; what was held back is
    counted on one line. `library`: the jar the run was given, whose text is not the product's either."""
    env = os.environ if env is None else env
    asked, ci = env.get(SHOW_ENV, "") == SHOW, hostinstall.ci_variable(env)
    if asked and not ci:
        return result
    held = _Screen(cwd, workdir, root / cwd, bool(library) or builds_on_outside(root, cwd))
    dockers = result.rc in _DOCKERS
    out, err = held.report(result.out), held.text(result.err, dockers=dockers)
    if held.held.total():
        words = {"error": "error", "warning": "warning", "place": "further place", "line": "line that is no diagnostic"}
        counts = [f"{n} {word if n == 1 else word.replace('line that is', 'lines that are') if key == 'line' else word + 's'}"
                  for key, word in words.items() if (n := held.held[key])]
        log.info(f"{where}: {', '.join(counts)} in dependencies outside this product, not shown"
                 + f"; on your own machine {SHOW_ENV}={SHOW} shows it")
        if asked:
            log.warn(f"{where}: {SHOW_ENV}={SHOW} is for a person's own machine and does nothing in CI ({ci}=true)")
    return replace(result, out=out, err=err)
