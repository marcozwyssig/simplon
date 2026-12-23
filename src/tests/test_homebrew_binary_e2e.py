"""si#1268: `homebrewbinary.desc_problems` against the real `brew audit --strict` in the pinned brew image. Needs docker
and the network (brew reads its API data before it audits).

The review of si#1268 found the first fallback desc, "<Product> command-line tool", red in the real audit: brew
refuses a desc that starts with the formula's name, and the kernel's own list of rules did not have that one. So each
class of brew 7.0.9's DescHelper (`test_homebrew_binary.DESC_CASES`) is rendered into a real binary formula, with the
kernel's download strategy in the tap's `lib/`, and audited: the audit must be red exactly where `desc_problems` names
a problem, and green on the fallback the build renders.
"""
from __future__ import annotations

import re

import pytest

from conftest import docker_is_usable
from retryonce import retry_once
from simplon.kernel.run import run
from simplon.tasks import homebrewbinary as hb
from test_homebrew_binary import DESC_CASES

needs_docker = pytest.mark.skipif(not docker_is_usable(), reason="no docker daemon here to run the brew image in")

_CASE = re.compile(r"^--- case (\d+) rc=(\d+) ---$")


def _script(texts: list[str]) -> str:
    """One container: a tap with the strategy, then each desc's formula written over `firn.rb` and audited."""
    lines = ["set -uo pipefail", "export HOMEBREW_NO_AUTO_UPDATE=1 HOMEBREW_NO_ANALYTICS=1",
             "brew tap-new --no-git local/check >&2", 'tap="$(brew --repository local/check)"', 'mkdir -p "$tap/lib"',
             f'cat > "$tap/lib/{hb.STRATEGY_FILE}" <<\'SIMPLON_EOF\'', hb.STRATEGY.rstrip("\n"), "SIMPLON_EOF"]
    for at, text in enumerate(texts):
        formula = hb.render("firn", "firn", "1.2.3", "https://api.github.com/repos/o/n/releases/assets/7", "a" * 64,
                            "firn-v1.2.3-darwin-arm64", "darwin/arm64", hb.Repo(text, "https://github.com/o/n", "MIT"))
        lines += [f'cat > "$tap/Formula/firn.rb" <<\'SIMPLON_EOF\'', formula.rstrip("\n"), "SIMPLON_EOF",
                  "brew audit --strict local/check/firn >&2", f'echo "--- case {at} rc=$? ---"']
    return "\n".join(lines)


@needs_docker
def test_desc_problems_names_a_problem_exactly_where_the_real_audit_is_red():
    from simplon.tasks.homebrewclosure import BREW_IMAGE
    texts = [text for text, _ in DESC_CASES]

    def attempt() -> dict[int, int]:
        result = run(["docker", "run", "--rm", "--network", "bridge", BREW_IMAGE, "bash", "-c", _script(texts)],
                     timeout=900)
        rcs = {int(m.group(1)): int(m.group(2)) for line in result.out.splitlines() if (m := _CASE.match(line))}
        assert sorted(rcs) == list(range(len(texts))), f"not every case was audited:\n{result.err[-3000:]}"
        return rcs

    rcs = retry_once(attempt)
    disagree = [(text, rcs[at], hb.desc_problems(text, "firn")) for at, text in enumerate(texts)
                if (rcs[at] != 0) != bool(hb.desc_problems(text, "firn"))]
    assert disagree == [], f"audit rc and desc_problems disagree (text, audit rc, problems): {disagree}"
    fallback = texts.index("Command-line tool for firn")
    assert rcs[fallback] == 0, "the fallback desc the build renders is red in the real audit"


@needs_docker
def test_the_formula_a_dry_run_renders_is_green_in_the_real_audit_and_style():
    """si#1300: the placeholder url, over the versions a checkout derives: a release tag, and `git describe` past one
    or on a dirty tree."""
    for version in ("1.2.3", "1.2.3-14-gbe986262-dirty"):
        text = hb.render("firn", "firn", version, hb.PLACEHOLDER, "a" * 64, f"firn-v{version}-darwin-arm64",
                         "darwin/arm64", hb.Repo("Command-line tool for firn", "https://github.com/o/n", "MIT"))
        assert retry_once(lambda: hb.image_run(text, "firn", "", fetch=False)) == (0, 0, None, False), version
