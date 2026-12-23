"""si#1268: `homebrewbinary.desc_problems` against the real `brew audit --strict` in the pinned brew image. Needs docker
and the network (brew reads its API data before it audits).

The review of si#1268 found the first fallback desc, "<Product> command-line tool", red in the real audit: brew
refuses a desc that starts with the formula's name, and the kernel's own list of rules did not have that one. So each
class of brew 7.0.9's DescHelper (`test_homebrew_binary.DESC_CASES`) is rendered into a real binary formula, with the
kernel's download strategy in the tap's `lib/`, and audited: the audit must be red exactly where `desc_problems` names
a problem, and green on the fallback the build renders.

si#1316: the download strategy against `homebrewbinary.STANDIN` in the same image: green as the kernel renders it, red
with either header missing, with no token, and for other bytes. GitHub itself is not asked: what the stand-in answers
was measured once, and `homebrewbinary`'s docstring says what.
"""
from __future__ import annotations

import hashlib
import re
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest

from conftest import docker_is_usable
from retryonce import retry_once
from simplon.kernel.run import run
from simplon.manifest.context import TaskRefused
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


def _rendered(url: str, version: str, content: bytes) -> str:
    return hb.render("firn", "firn", version, url, hashlib.sha256(content).hexdigest(), f"firn-v{version}-darwin-arm64",
                     "darwin/arm64", hb.Repo("Command-line tool for firn", "https://github.com/o/n", "MIT"))


_ACCEPT = '    meta[:headers] << "Accept: application/octet-stream"\n'
_AUTHORIZATION = '    meta[:headers] << "Authorization: Bearer #{token}"\n'
_ASSET_URL = "https://api.github.com/repos/o/n/releases/assets/7"
_BYTES = b"the binary\n" * 30000

#: si#1316: `(url, version, strategy, the container's token, the bytes the stand-in serves)` and `image_run`'s answer.
STANDIN_CASES = {
    "the kernel's strategy": (_ASSET_URL, "1.2.3", hb.STRATEGY, hb.STANDIN_TOKEN, _BYTES, (0, 0, 0, False)),
    # si#1300: the placeholder url, over the versions a checkout derives: a release tag, and `git describe` past one or
    # on a dirty tree
    "a dry run": (hb.PLACEHOLDER, "1.2.3", hb.STRATEGY, hb.STANDIN_TOKEN, _BYTES, (0, 0, 0, False)),
    "a dry run past a tag": (hb.PLACEHOLDER, "1.2.3-14-gbe986262-dirty", hb.STRATEGY, hb.STANDIN_TOKEN, _BYTES,
                             (0, 0, 0, False)),
    # GitHub answers 200 with the asset's JSON, so brew sees other bytes and not a failed download
    "no Accept": (_ASSET_URL, "1.2.3", hb.STRATEGY.replace(_ACCEPT, ""), hb.STANDIN_TOKEN, _BYTES, (0, 0, 1, True)),
    "no Authorization": (_ASSET_URL, "1.2.3", hb.STRATEGY.replace(_AUTHORIZATION, ""), hb.STANDIN_TOKEN, _BYTES,
                         (0, 0, 1, False)),
    "no token set": (_ASSET_URL, "1.2.3", hb.STRATEGY, "", _BYTES, (0, 0, 1, False)),
    "other bytes": (_ASSET_URL, "1.2.3", hb.STRATEGY, hb.STANDIN_TOKEN, b"another build", (0, 0, 1, True)),
}


@needs_docker
def test_the_strategy_is_green_against_the_stand_in_and_a_broken_one_is_red(tmp_path, monkeypatch):
    """si#1316: the real `image_run`. The scripts are rendered first, one strategy and token each, and the containers
    run side by side, four at a time."""
    scripts = {}
    for case, (url, _, strategy, token, _, _) in STANDIN_CASES.items():
        with monkeypatch.context() as patched:
            patched.setattr(hb, "STRATEGY", strategy)
            script = hb.image_script("firn", url)
            given = f"HOMEBREW_GITHUB_API_TOKEN={hb.STANDIN_TOKEN} "
            assert given in script
            scripts[case] = script.replace(given, f"HOMEBREW_GITHUB_API_TOKEN={token} ")
    assert len({scripts[each] for each in ("the kernel's strategy", "no Accept", "no Authorization",
                                           "no token set")}) == 4, "a case breaks nothing"
    chosen = threading.local()
    monkeypatch.setattr(hb, "image_script", lambda name, url="": scripts[chosen.case])

    def answer(case: str) -> tuple:
        url, version, _, _, served, _ = STANDIN_CASES[case]
        chosen.case = case
        asset = tmp_path / str(list(STANDIN_CASES).index(case))
        asset.write_bytes(served)
        return retry_once(lambda: hb.image_run(_rendered(url, version, _BYTES), "firn", url, asset))

    with ThreadPoolExecutor(max_workers=4) as pool:
        got = dict(zip(STANDIN_CASES, pool.map(answer, STANDIN_CASES)))
    assert got == {case: each[-1] for case, each in STANDIN_CASES.items()}


@needs_docker
def test_a_stand_in_that_does_not_start_is_no_verdict(tmp_path, monkeypatch):
    asset = tmp_path / "asset"
    asset.write_bytes(_BYTES)
    monkeypatch.setattr(hb, "STANDIN", "raise 'no stand-in today'\n")
    with pytest.raises(TaskRefused, match="(?s)no fetch result line.*no stand-in today.*did not start"):
        hb.image_run(_rendered(_ASSET_URL, "1.2.3", _BYTES), "firn", _ASSET_URL, asset)


@needs_docker
@pytest.mark.parametrize("prelude, answer", [
    # docker's config.json `proxies` puts these into every container; port 9 is dead. For the fetch alone: brew's own
    # downloads before it need the network
    ("export HTTPS_PROXY=http://127.0.0.1:9 https_proxy=http://127.0.0.1:9 ALL_PROXY=http://127.0.0.1:9",
     (0, 0, 0, False)),
    # 1 KiB blocks: curl gives up in the middle of an asset larger than the socket's buffers
    ("ulimit -f 100", None)], ids=["a proxy", "a full disk"])
def test_what_the_container_is_run_in_does_not_turn_the_strategy_red(tmp_path, monkeypatch, prelude, answer):
    asset = tmp_path / "asset"
    content = _BYTES * 60
    asset.write_bytes(content)
    script = hb.image_script("firn", _ASSET_URL)
    at = 'if [ -e "$dir/ready" ]; then\n'
    assert script.count(at) == 1
    monkeypatch.setattr(hb, "image_script", lambda name, url="": script.replace(at, f"{at}{prelude}\n"))

    def ask() -> tuple:
        return hb.image_run(_rendered(_ASSET_URL, "1.2.3", content), "firn", _ASSET_URL, asset)
    if answer is not None:
        assert ask() == answer
        return
    with pytest.raises(TaskRefused, match="handed out the asset"):
        ask()
