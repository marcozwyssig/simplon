"""si#1268: `build:homebrew-binary-formula`, `test:homebrew-binary-formula` and the binary branch of
`release:homebrew-tap`. GitHub is the real-HTTP stand-in of si#535 (never a mock of PyGithub); brew is a fake script on
PATH for the host run and a stubbed `image_run` for the image run. The brew behaviour those stand for was measured in
the pinned brew image (the module docstring and the PRs say what; `test_homebrew_binary_e2e` runs the strategy there):
these tests check the kernel's own decisions around it."""
from __future__ import annotations

import hashlib
import json
import os
import stat
from pathlib import Path
from urllib.error import HTTPError

import pytest

import githubstandin
from simplon.adapters import fetch as transfer
from simplon.kernel.run import Result
from simplon.manifest import context, results
from simplon.manifest.context import TaskRefused
from simplon.tasks import homebrewbinary as hb
from simplon.tasks import homebrewtap, hostnative

BINARY = b"\x7fELF pretend firn v1.2.3\n"
BIN_SHA = hashlib.sha256(BINARY).hexdigest()
ASSET = "firn-v1.2.3-darwin-arm64"
FORMULA = "build/homebrew/firn.rb"
RECORD = "build/release/assets.json"
CHECKED = "build/results/brew.json"
MANIFEST = ("product: firn\nwords: 2\nartifacts:\n"
            "  firn-mac: { kind: binary, path: build/native/firn, platform: darwin/arm64, "
            "asset_name: \"firn-{tag}-darwin-arm64\" }\n"
            f"  assets: {{ kind: release-assets, path: {RECORD} }}\n"
            f"  formula: {{ kind: homebrew-formula, path: {FORMULA} }}\n"
            f"  checked: {{ kind: test-result, path: {CHECKED} }}\n")
REPO = hb.Repo("Model-driven development kernel", "https://github.com/o/n", "MIT")


def _api_url(asset_id: int = 7) -> str:
    return f"https://api.github.com/repos/o/n/releases/assets/{asset_id}"


@pytest.fixture
def product(tmp_path, monkeypatch):
    (tmp_path / "firn.yaml").write_text(MANIFEST, encoding="utf-8")
    monkeypatch.setattr(context, "_current", context.ProductContext("firn", tmp_path, tmp_path / "firn.yaml"))
    binary = tmp_path / "build" / "native" / "firn"
    binary.parent.mkdir(parents=True)
    binary.write_bytes(BINARY)
    return tmp_path


@pytest.fixture
def gh(monkeypatch):
    """The stand-in as the product's repository, with a description, a homepage and a license."""
    shared = githubstandin.state()
    shared["repo"] = {"full_name": githubstandin.REPO, "description": "Model-driven development kernel",
                      "html_url": "https://github.com/o/n", "license": {"key": "mit", "spdx_id": "MIT", "name": "MIT"}}
    base, stop = githubstandin.serve(shared)
    monkeypatch.setenv("GITHUB_API_URL", base)
    monkeypatch.setenv("GITHUB_REPOSITORY", githubstandin.REPO)
    monkeypatch.setenv("GITHUB_TOKEN", "run-token")
    try:
        yield shared
    finally:
        stop()


def _attached(root: Path, *, sha: str = BIN_SHA, api_url: str | None = None, name: str = ASSET) -> None:
    entry = {"name": name, "url_after_publish": f"https://github.com/o/n/releases/download/v1.2.3/{name}",
             "sha256": sha}
    if api_url != "":
        entry["api_url"] = api_url or _api_url()
    path = root / RECORD
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"tag": "v1.2.3", "assets": [entry]}), encoding="utf-8")


def _said(capsys) -> str:
    out = capsys.readouterr()
    return out.out + out.err


# --- render ---------------------------------------------------------------------------------------------------


def test_the_formula_downloads_the_asset_through_the_kernels_strategy():
    text = hb.render("firn", "firn", "1.2.3", _api_url(), BIN_SHA, ASSET, "darwin/arm64", REPO)
    lines = text.splitlines()
    assert lines[0] == f'require_relative "../lib/{hb.STRATEGY_FILE[:-3]}"'
    assert f'  url "{_api_url()}",' in lines and f"      using: {hb.STRATEGY_CLASS}" in lines
    assert '  version "1.2.3"' in lines and f'  sha256 "{BIN_SHA}"' in lines and '  license "MIT"' in lines
    assert ["  depends_on arch: :arm64", "  depends_on :macos"] == [ln for ln in lines if "depends_on" in ln]
    assert f'    bin.install "{ASSET}" => "firn"' in lines
    assert '    assert_match version.to_s, shell_output("#{bin}/firn --version")' in lines
    assert f"class {hb.STRATEGY_CLASS} < CurlDownloadStrategy" in hb.STRATEGY


def test_the_twin_is_the_formula_with_a_file_url_and_no_strategy():
    real = hb.render("firn", "firn", "1.2.3", _api_url(), BIN_SHA, ASSET, "darwin/arm64", REPO)
    twin = hb.render("firn", "firn", "1.2.3", "file:///tmp/x/" + ASSET, BIN_SHA, ASSET, "darwin/arm64", REPO, twin=True)
    assert "require_relative" not in twin and "using:" not in twin and '  url "file:///tmp/x/' + ASSET + '"' in twin
    # the install and test blocks are the same lines: what the host proves is what the tap serves
    assert real[real.index("  def install"):] == twin[twin.index("  def install"):]


def test_a_repository_without_a_license_renders_no_license_line():
    text = hb.render("firn", "firn", "1.2.3", _api_url(), BIN_SHA, ASSET, "linux/amd64", REPO._replace(license=""))
    assert "license" not in text and "depends_on :linux" in text and "arch: :x86_64" in text


#: Each class of brew 7.0.9's DescHelper, for the formula `firn`; `test_homebrew_binary_e2e` runs the real audit on
#: the same texts, so the two lists cannot drift apart.
DESC_CASES = [
    ("Command-line tool for firn", ""),
    ("Model-driven development kernel", ""),
    ("macOS helper for models", ""),
    ("Kernel for models, rules, etc.", ""),
    ("K" + "x" * 79, ""),
    ("Firn command-line tool", "formula's name"),
    ("F-irn kernel", "formula's name"),
    ("FIRN kernel", "formula's name"),
    ("model kernel", "lower case"),
    ("Command line kernel", "command-line"),
    ("A model kernel", "article"),
    ("Model kernel.", "full stop"),
    ("Model kernel \u2605", "symbol or emoji"),
    ("K" + "x" * 80, "at most 80"),
    (" Model kernel", "leading spaces"),
    ("Model kernel ", "trailing spaces"),
]


@pytest.mark.parametrize("text, said", DESC_CASES)
def test_brews_desc_rules_are_said(text, said):
    problems = hb.desc_problems(text, "firn")
    if said:
        assert any(said in p for p in problems), problems
    else:
        assert problems == []


def test_the_fallback_desc_passes_brews_rules_for_any_formula_name():
    for name in ("firn", "netctl", "cleon-firn", "smcctl"):
        assert hb.desc_problems(f"Command-line tool for {name}", name) == [], name


def test_the_version_is_the_tag_without_its_v():
    assert hb.version_of("v1.2.3") == "1.2.3" and hb.version_of("2026.12.1") == "2026.12.1"


# --- build ----------------------------------------------------------------------------------------------------


def _build() -> int:
    return hb.build(binary="firn-mac", assets="assets", formula="formula")


def test_build_renders_the_asset_url_and_the_repository_metadata(product, gh, capsys):
    _attached(product)
    assert _build() == 0
    text = (product / FORMULA).read_text(encoding="utf-8")
    assert text == hb.render("firn", "firn", "1.2.3", _api_url(), BIN_SHA, ASSET, "darwin/arm64", REPO)


def test_build_falls_back_to_a_derived_desc_when_brew_would_refuse_the_repositorys(product, gh, capsys):
    gh["repo"]["description"] = "A standalone kernel."
    _attached(product)
    assert _build() == 0
    assert '  desc "Command-line tool for firn"' in (product / FORMULA).read_text(encoding="utf-8")
    said = _said(capsys)
    assert "article" in said and "full stop" in said and "change the description" in said


def test_build_refuses_a_binary_for_a_platform_homebrew_does_not_run_on(product, gh):
    (product / "firn.yaml").write_text(MANIFEST.replace("darwin/arm64", "windows/amd64"), encoding="utf-8")
    _attached(product)
    with pytest.raises(TaskRefused, match="Homebrew does not run there"):
        _build()


def test_build_refuses_a_formula_path_that_is_no_formula_file_name(product, gh):
    (product / "firn.yaml").write_text(MANIFEST.replace(FORMULA, "build/homebrew/Firn.txt"), encoding="utf-8")
    _attached(product)
    with pytest.raises(TaskRefused, match="no formula file name"):
        _build()


def test_build_is_red_when_the_asset_is_another_build_and_writes_nothing(product, gh, capsys):
    (product / FORMULA).parent.mkdir(parents=True)
    (product / FORMULA).write_text("stale", encoding="utf-8")
    _attached(product, sha="ab" * 32)
    assert _build() == 1
    assert not (product / FORMULA).exists()
    assert "ab" * 32 in _said(capsys)


def test_build_refuses_a_record_without_the_api_url(product, gh):
    _attached(product, api_url="")
    with pytest.raises(TaskRefused, match="older than si#1268"):
        _build()


def test_build_refuses_a_record_that_does_not_list_the_asset(product, gh):
    _attached(product, name="firn-v1.2.3-linux-amd64")
    with pytest.raises(TaskRefused, match=f"0 asset\\(s\\) named {ASSET}"):
        _build()


def test_build_refuses_when_the_attach_wrote_no_record(product, gh):
    with pytest.raises(TaskRefused, match="release:github-attach writes it"):
        _build()


def test_build_refuses_when_the_repository_does_not_answer(product, gh):
    gh["repo"] = None
    _attached(product)
    with pytest.raises(TaskRefused, match="did not answer"):
        _build()
    assert not (product / FORMULA).exists()


# --- check, where: image -------------------------------------------------------------------------------------


def _formula(root: Path, text: str) -> str:
    path = root / FORMULA
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()


def _check(where: str = "image", **kw) -> int:
    return hb.check(binary="firn-mac", formula="formula", where=where, results="checked", **kw)


def _verdict(root: Path) -> dict:
    return json.loads((root / CHECKED).read_text(encoding="utf-8"))


@pytest.fixture
def image(request, monkeypatch):
    """`image_run` and the host's download stubbed: `rcs` is the container's answer, `asset` the bytes GitHub holds or
    the exception the download raises. `calls` and `downloads` are what they were asked."""
    answer = {"rcs": (0, 0, 0, False), "asset": BINARY, "calls": [], "downloads": []}

    def fake(text, name, url, asset):
        answer["calls"].append((text, name, url, asset))
        audit, style, fetched, differs = answer["rcs"]
        return audit, style, fetched if asset else None, differs and asset is not None

    def download(url, dest, *, label="", headers=None):
        answer["downloads"].append((url, headers))
        if isinstance(answer["asset"], Exception):
            raise answer["asset"]
        dest.write_bytes(answer["asset"])
        return dest
    monkeypatch.setattr(hb, "image_run", fake)
    monkeypatch.setattr(hb.transfer, "download", download)
    monkeypatch.setenv("GITHUB_TOKEN", "run-token")
    if "gh" not in request.fixturenames:   # which names its own
        monkeypatch.setenv("GITHUB_API_URL", "https://api.github.com")
    return answer


def _real_formula(root: Path) -> str:
    return _formula(root, hb.render("firn", "firn", "1.2.3", _api_url(), BIN_SHA, ASSET, "darwin/arm64", REPO))


def _http_error(code: int, reason: str) -> transfer.DownloadError:
    failed = transfer.DownloadError(f"could not download {_api_url()}: HTTPError: HTTP Error {code}: {reason}")
    failed.__cause__ = HTTPError(_api_url(), code, reason, None, None)
    return failed


def test_image_green_records_the_formulas_digest(product, image):
    digest = _formula(product, hb.render("firn", "firn", "1.2.3", _api_url(), BIN_SHA, ASSET, "darwin/arm64", REPO))
    assert _check() == 0
    record = _verdict(product)
    assert record["verdict"] == 0 and record["formula"] == "firn"
    [run] = record["runs"]
    assert run["reference"] == FORMULA and run["id"] == digest and run["where"] == "image"
    assert run["asset_sha256"] == BIN_SHA
    assert image["calls"][0][1:] == ("firn", _api_url(), product / "build/native/firn")
    assert image["downloads"] == [(_api_url(), {"Accept": "application/octet-stream",
                                                "Authorization": "Bearer run-token"})]


def test_image_an_asset_that_is_another_file_is_red_with_a_record(product, image, capsys):
    _real_formula(product)
    image["asset"] = b"another build"
    assert _check() == 1
    [run] = _verdict(product)["runs"]
    assert run["verdict"] == 1 and run["asset_sha256"] == hashlib.sha256(b"another build").hexdigest()
    assert run["fetch_rc"] is None and image["calls"][0][3] is None
    assert "another file than the one rendered" in _said(capsys)


@pytest.mark.parametrize("failed, said", [
    (_http_error(401, "Unauthorized"), "401.*does not accept the token"),
    (_http_error(404, "Not Found"), "404.*may not read the draft"),
    (transfer.DownloadError("could not download: timed out"), "timed out$")])
def test_image_an_asset_that_did_not_download_is_no_verdict_and_leaves_no_record(product, image, failed, said):
    _real_formula(product)
    (product / CHECKED).parent.mkdir(parents=True)
    (product / CHECKED).write_text("{}", encoding="utf-8")
    image["asset"] = failed
    with pytest.raises(TaskRefused, match=f"no verdict.*{said}"):
        _check()
    assert not (product / CHECKED).exists() and image["calls"] == []


def test_image_without_a_token_is_no_verdict(product, image, monkeypatch):
    _real_formula(product)

    def none():
        raise hb.githubpackages.PackageError("no token here")
    monkeypatch.setattr(hb.githubpackages, "token", none)
    with pytest.raises(TaskRefused, match="needs a token that may read it: no token here"):
        _check()
    assert image["downloads"] == [] and image["calls"] == []


def test_image_a_failed_download_prints_no_signed_link(product, image):
    _real_formula(product)
    image["asset"] = transfer.DownloadError("refusing to download http://h.example/a?sig=LEAK: only https")
    with pytest.raises(TaskRefused) as refused:
        _check()
    assert "LEAK" not in str(refused.value) and "signed query removed" in str(refused.value)


@pytest.mark.parametrize("api, host", [
    ("https://api.github.com.example", "api.github.com"),
    ("https://api.github.com", "api.github.com.example")])   # it merely begins with this run's API
def test_image_a_formula_on_another_api_is_red_and_gets_no_token(product, image, monkeypatch, capsys, api, host):
    url = _api_url().replace("api.github.com", host)
    _formula(product, hb.render("firn", "firn", "1.2.3", url, BIN_SHA, ASSET, "darwin/arm64", REPO))
    monkeypatch.setenv("GITHUB_API_URL", api)
    assert _check() == 1
    assert image["downloads"] == [] and "the token goes nowhere else" in _said(capsys)


@pytest.mark.parametrize("dry_run", [False, True])
@pytest.mark.parametrize("rcs, said", [((0, 0, 1, True), "other bytes than the asset's"),
                                       ((0, 0, 1, False), "brew fetch through the download strategy is red")])
def test_image_a_strategy_the_stand_in_refuses_is_red(product, gh, image, monkeypatch, capsys, rcs, said, dry_run):
    if dry_run:
        assert _rehearse_build(monkeypatch) == 0
    else:
        _real_formula(product)
        monkeypatch.setenv("GITHUB_API_URL", "https://api.github.com")
    image["rcs"] = rcs
    assert _check(dry_run=dry_run) == 1
    assert _verdict(product)["verdict"] == 1 and said in _said(capsys)


def test_image_a_formula_for_another_binary_is_red(product, image, capsys):
    _formula(product, hb.render("firn", "firn", "1.2.3", _api_url(), "cd" * 32, ASSET, "darwin/arm64", REPO))
    assert _check() == 1
    assert f"is not the binary's {BIN_SHA}" in _said(capsys)


def test_image_a_wheel_formula_is_red(product, image, capsys):
    _formula(product, 'class Firn < Formula\n  url "https://files.example/firn-1.whl"\n  sha256 "' + BIN_SHA + '"\nend\n')
    assert _check() == 1
    assert "no release asset's API URL" in _said(capsys)


def test_image_red_audit_or_style_is_red(product, image):
    _formula(product, hb.render("firn", "firn", "1.2.3", _api_url(), BIN_SHA, ASSET, "darwin/arm64", REPO))
    image["rcs"] = (1, 0, 0, False)
    assert _check() == 1
    image["rcs"] = (0, 1, 0, False)
    assert _check() == 1


def test_image_without_a_formula_bound_is_refused_and_leaves_no_record(product, image):
    (product / CHECKED).parent.mkdir(parents=True)
    (product / CHECKED).write_text("{}", encoding="utf-8")
    with pytest.raises(TaskRefused, match="which artifact"):
        hb.check(binary="firn-mac", formula="", where="image", results="checked")
    assert not (product / CHECKED).exists()


def test_a_where_that_is_neither_is_refused_and_leaves_no_record(product):
    (product / CHECKED).parent.mkdir(parents=True)
    (product / CHECKED).write_text("{}", encoding="utf-8")
    with pytest.raises(TaskRefused, match="where must be 'host'"):
        _check(where="macos")
    assert not (product / CHECKED).exists()


# --- si#1300: a dry run, with no asset attached ---------------------------------------------------------------


def _rehearse_build(monkeypatch, tag: str = "v1.2.3") -> int:
    monkeypatch.setattr(hostnative, "resolved_tag", lambda root, given: given or tag)
    return hb.build(binary="firn-mac", assets="assets", formula="formula", dry_run=True)


def test_a_dry_run_renders_the_formula_without_a_record(product, gh, monkeypatch, capsys):
    assert _rehearse_build(monkeypatch) == 0
    text = (product / FORMULA).read_text(encoding="utf-8")
    assert text == hb.render("firn", "firn", "1.2.3", hb.PLACEHOLDER, BIN_SHA, ASSET, "darwin/arm64", REPO)
    said = _said(capsys)
    assert all(each in said for each in hb.NOT_CHECKED) and "NOT CHECKED" in said


def test_a_dry_run_reads_no_record_an_earlier_attach_left(product, gh, monkeypatch):
    # its asset is another build's: read, it would be red
    _attached(product, sha="ab" * 32)
    assert _rehearse_build(monkeypatch) == 0
    assert _api_url() not in (product / FORMULA).read_text(encoding="utf-8")


def test_a_dry_run_with_no_version_to_name_is_refused_and_leaves_no_formula(product, gh, monkeypatch):
    _formula(product, "stale")
    with pytest.raises(TaskRefused, match="git checkout derives"):
        _rehearse_build(monkeypatch, tag="")
    assert not (product / FORMULA).exists()


def test_the_placeholder_is_no_asset_url():
    assert not hb.ASSET_URL.match(hb.PLACEHOLDER)


def test_a_dry_run_checks_the_placeholder_formula_with_no_token_and_records_what_it_did_not(
        product, gh, image, monkeypatch, capsys):
    assert _rehearse_build(monkeypatch) == 0
    monkeypatch.setattr(hb.githubpackages, "token", lambda: pytest.fail("a dry run asks GitHub nothing"))
    capsys.readouterr()
    assert _check(dry_run=True) == 0
    assert image["calls"][0][1:] == ("firn", hb.PLACEHOLDER, product / "build/native/firn")
    assert image["downloads"] == []
    [run] = _verdict(product)["runs"]
    assert run["dry_run"] is True and run["asset_sha256"] is None and run["not_checked"] == list(hb.NOT_CHECKED)
    assert run["fetch_rc"] == 0
    said = _said(capsys)
    assert all(each in said for each in hb.NOT_CHECKED) and "downloaded from GitHub" not in said


def test_a_real_check_records_that_nothing_was_left_out(product, image):
    _formula(product, hb.render("firn", "firn", "1.2.3", _api_url(), BIN_SHA, ASSET, "darwin/arm64", REPO))
    assert _check() == 0
    [run] = _verdict(product)["runs"]
    assert run["dry_run"] is False and run["fetch_rc"] == 0 and run["not_checked"] == []


def test_a_dry_run_over_a_real_formula_is_red(product, image, capsys):
    # green, its record would be a tap's evidence for an asset nobody fetched
    _formula(product, hb.render("firn", "firn", "1.2.3", _api_url(), BIN_SHA, ASSET, "darwin/arm64", REPO))
    assert _check(dry_run=True) == 1
    assert "is not the dry run's placeholder" in _said(capsys)


def test_a_real_check_of_the_placeholder_formula_is_red(product, gh, image, monkeypatch, capsys):
    assert _rehearse_build(monkeypatch) == 0
    assert _check() == 1
    assert image["downloads"] == []
    assert "no release asset's API URL" in _said(capsys)


@pytest.mark.parametrize("rcs", [(1, 0, 0, False), (0, 1, 0, False)])
def test_a_dry_run_is_red_on_a_red_audit_or_style(product, gh, image, monkeypatch, rcs):
    assert _rehearse_build(monkeypatch) == 0
    image["rcs"] = rcs
    assert _check(dry_run=True) == 1
    assert _verdict(product)["verdict"] == 1


def test_a_dry_run_of_a_formula_for_another_binary_is_red(product, gh, image, monkeypatch, capsys):
    assert _rehearse_build(monkeypatch) == 0
    (product / "build" / "native" / "firn").write_bytes(b"rebuilt since")
    assert _check(dry_run=True) == 1
    assert "is not the binary's" in _said(capsys)


def test_image_run_without_an_asset_fetches_nothing(monkeypatch):
    seen = _container(monkeypatch, _printed("f").split("--- simplon fetch")[0])
    assert hb.image_run("f", "firn", _api_url(), None) == (0, 0, None, False)
    argv, _ = seen[0]
    assert "brew fetch" not in argv[-1] and "brew audit --strict" in argv[-1] and "brew style" in argv[-1]
    assert "-v" not in argv


# --- image_run: what the container printed --------------------------------------------------------------------


def _container(monkeypatch, out: str, err: str = "", rc: int = 0) -> list:
    seen: list = []

    def fake_run(argv, **kw):
        seen.append((argv, kw))
        return Result(rc=rc, out=out, err=err)
    monkeypatch.setattr(hb, "run", fake_run)
    return seen


def _printed(text: str, audit: int = 0, style: int = 0, fetch: int = 0, served: int | None = 1) -> str:
    sha = hashlib.sha256(text.encode("utf-8")).hexdigest()
    return (f"--- simplon tapped sha256={sha} ---\n--- simplon audit rc={audit} ---\n"
            f"--- simplon style rc={style} ---\n--- simplon fetch rc={fetch} ---\n"
            + (f"--- simplon stand-in served={served} ---\n" if served is not None else ""))


def _run(monkeypatch, out: str, err: str = "") -> tuple:
    _container(monkeypatch, out, err)
    return hb.image_run("f", "firn", _api_url(), Path("/p/firn"))


def test_the_runs_token_reaches_neither_the_containers_command_line_nor_its_environment(
        product, gh, monkeypatch, tmp_path):
    # the whole of `check`, with only the two programs outside it replaced: the download and docker
    _real_formula(product)
    monkeypatch.setenv("GITHUB_TOKEN", "secret-token")
    monkeypatch.setenv("HOMEBREW_GITHUB_API_TOKEN", "secret-token")
    monkeypatch.setenv("GITHUB_API_URL", "https://api.github.com")
    asked = []

    def download(url, dest, *, label="", headers=None):
        asked.append(headers["Authorization"])
        dest.write_bytes(BINARY)
        return dest
    monkeypatch.setattr(hb.transfer, "download", download)
    seen = _container(monkeypatch, _printed((product / FORMULA).read_text(encoding="utf-8")))
    assert _check() == 0
    [(argv, kw)] = seen
    assert asked == ["Bearer secret-token"]
    assert "secret-token" not in " ".join(argv) and "secret-token" not in str(kw)
    assert not [each for each in argv if each in ("-e", "--env", "--env-file") or each.startswith(("-e", "--env"))]
    assert f"HOMEBREW_GITHUB_API_TOKEN={hb.STANDIN_TOKEN} brew fetch" in argv[-1]
    assert f"{product}/build/native/firn:{hb.STANDIN_ASSET}:ro" in argv


def test_image_run_hands_docker_the_hosts_side_of_the_binarys_path(monkeypatch):
    monkeypatch.setenv(hb.hostpath.HOST_ROOT_ENV, "/on/the/host")
    monkeypatch.setenv(hb.hostpath.MOUNT_ROOT_ENV, "/src")
    seen = _container(monkeypatch, _printed("f"))
    hb.image_run("f", "firn", _api_url(), Path("/src/build/firn"))
    assert f"/on/the/host/build/firn:{hb.STANDIN_ASSET}:ro" in seen[0][0]


def test_image_run_a_fetch_the_stand_in_refused_is_a_verdict(monkeypatch):
    err = "curl: (22) The requested URL returned error: 404\n"
    assert _run(monkeypatch, _printed("f", fetch=1, served=0), err) == (0, 0, 1, False)


def test_image_run_a_fetch_that_failed_after_the_asset_was_served_is_no_verdict(monkeypatch):
    # a full disk in the container, say: the strategy asked rightly and got the asset
    with pytest.raises(TaskRefused, match="(?s)handed out the asset.*no verdict.*File too large"):
        _run(monkeypatch, _printed("f", fetch=1, served=1), "curl: (23) File too large\n")


def test_image_run_a_differing_checksum_is_a_verdict(monkeypatch):
    assert _run(monkeypatch, _printed("f", fetch=1), "Error: Formula reports different checksum: 00\n") == (
        0, 0, 1, True)


@pytest.mark.parametrize("fetch", [0, 1])
def test_image_run_a_stand_in_that_was_gone_after_the_fetch_is_no_verdict(monkeypatch, fetch):
    with pytest.raises(TaskRefused, match="was gone after brew fetch"):
        _run(monkeypatch, _printed("f", fetch=fetch, served=None))


def test_image_run_a_green_fetch_the_stand_in_served_nothing_for_is_no_verdict(monkeypatch):
    with pytest.raises(TaskRefused, match="handed out no asset"):
        _run(monkeypatch, _printed("f", served=0))


def test_image_run_a_container_that_did_not_get_to_fetch_is_no_verdict(monkeypatch):
    with pytest.raises(TaskRefused, match="(?s)no fetch result line.*did not start"):
        _run(monkeypatch, _printed("f").split("--- simplon fetch")[0], "the stand-in for GitHub did not start\n")


def test_image_run_other_bytes_tapped_is_no_verdict(monkeypatch):
    with pytest.raises(TaskRefused, match="other bytes"):
        _run(monkeypatch, _printed("other"))


def test_the_image_script_styles_the_strategy_with_the_formula():
    script = hb.image_script("firn", _api_url())
    assert "brew audit --strict local/check/firn" in script
    assert f'brew style "$tapped" "$tap/lib/"{hb.STRATEGY_FILE}' in script
    assert "brew fetch --formula local/check/firn" in script and "--online" not in script


# --- check, where: host --------------------------------------------------------------------------------------


@pytest.fixture
def brew(tmp_path, monkeypatch):
    """A fake `brew` on PATH: `--repository` names a scratch prefix, every call is logged, `install` and `test` exit
    with the rc in a file beside it."""
    prefix = tmp_path / "brew-prefix"
    prefix.mkdir()
    bindir = tmp_path / "fakebin"
    bindir.mkdir()
    log_path = tmp_path / "brew.log"
    script = bindir / "brew"
    script.write_text(f"""#!/bin/sh
echo "$*" >> {log_path}
case "$1" in
  --repository) echo {prefix} ;;
  install) echo "==> Downloading from https://h.example/a?sig=HOSTLEAK"; cp "{prefix}/Library/Taps/simplon/homebrew-binary-check/Formula/firn.rb" {tmp_path}/seen.rb; exit $(cat {tmp_path}/install.rc 2>/dev/null || echo 0) ;;
  test) exit $(cat {tmp_path}/test.rc 2>/dev/null || echo 0) ;;
  list) cat {tmp_path}/installed 2>/dev/null ;;
  developer) [ "$2" = off ] || echo "Developer mode is disabled." ;;
esac
exit 0
""", encoding="utf-8")
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("PATH", f"{bindir}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setattr(hostnative, "host_platform", lambda: "darwin/arm64")
    return {"log": log_path, "prefix": prefix, "dir": tmp_path}


def test_host_installs_and_tests_the_twin_then_removes_it(product, brew):
    assert _check(where="host", tag="v1.2.3") == 0
    calls = brew["log"].read_text(encoding="utf-8").splitlines()
    install = calls.index("install --formula simplon/binary-check/firn")
    # a twin an interrupted run left is removed BEFORE the install, which would otherwise answer "already installed"
    assert calls[install - 1] == "uninstall --formula --force simplon/binary-check/firn"
    assert calls[install + 1] == "test simplon/binary-check/firn"
    # afterwards: the twin, its trust entry and the developer mode `brew test` switched on
    assert calls[install + 2:] == ["uninstall --formula --force simplon/binary-check/firn",
                                   "untrust --formula simplon/binary-check/firn", "developer off"]
    assert not (brew["prefix"] / "Library" / "Taps" / "simplon" / "homebrew-binary-check").exists()
    twin = (brew["dir"] / "seen.rb").read_text(encoding="utf-8")
    assert "using:" not in twin and f"/{ASSET}\"" in twin and '  version "1.2.3"' in twin
    [run] = _verdict(product)["runs"]
    assert run["where"] == "host" and run["id"] == "sha256:" + BIN_SHA and run["install_rc"] == 0
    assert run["test_rc"] == 0 and run["reference"] == "build/native/firn"


def test_host_says_that_a_dry_run_installs_for_real(product, brew, capsys):
    assert _check(where="host", tag="v1.2.3", dry_run=True) == 0
    assert "install --formula simplon/binary-check/firn" in brew["log"].read_text(encoding="utf-8")
    assert "--dry-run changes nothing with `where: host`" in _said(capsys)
    assert _check(where="host", tag="v1.2.3") == 0
    assert "--dry-run" not in _said(capsys)


def test_host_logs_no_signed_link(product, brew, capsys):
    assert _check(where="host", tag="v1.2.3") == 0
    said = _said(capsys)
    assert "https://h.example/a?<signed query removed>" in said and "HOSTLEAK" not in said


def test_host_a_red_install_runs_no_test_and_records_red(product, brew):
    (brew["dir"] / "install.rc").write_text("1", encoding="utf-8")
    assert _check(where="host", tag="v1.2.3") == 1
    calls = brew["log"].read_text(encoding="utf-8").splitlines()
    assert not any(c.startswith("test ") for c in calls) and "untrust --formula simplon/binary-check/firn" in calls
    [run] = _verdict(product)["runs"]
    assert run["install_rc"] == 1 and run["test_rc"] is None and run["verdict"] == 1


def test_host_a_red_test_records_red(product, brew):
    (brew["dir"] / "test.rc").write_text("1", encoding="utf-8")
    assert _check(where="host", tag="v1.2.3") == 1
    assert _verdict(product)["runs"][0]["test_rc"] == 1


def test_host_on_another_platform_is_refused_before_brew(product, brew, monkeypatch):
    monkeypatch.setattr(hostnative, "host_platform", lambda: "linux/amd64")
    with pytest.raises(TaskRefused, match="binary's own machine"):
        _check(where="host", tag="v1.2.3")
    assert not brew["log"].exists() and not (product / CHECKED).exists()


def test_host_leaves_developer_mode_on_when_it_was_on(product, brew):
    script = brew["dir"] / "fakebin" / "brew"
    script.write_text(script.read_text(encoding="utf-8").replace("Developer mode is disabled.",
                                                                 "Developer mode is enabled."), encoding="utf-8")
    assert _check(where="host", tag="v1.2.3") == 0
    assert "developer off" not in brew["log"].read_text(encoding="utf-8").splitlines()


def test_host_another_taps_formula_of_that_name_is_cannot_test_here_not_red(product, brew):
    (brew["dir"] / "installed").write_text("jq\nsomeone/tools/firn\n", encoding="utf-8")
    with pytest.raises(TaskRefused, match="cannot test on this machine: someone/tools/firn"):
        _check(where="host", tag="v1.2.3")
    calls = brew["log"].read_text(encoding="utf-8").splitlines()
    assert not any(c.startswith("install") for c in calls) and not (product / CHECKED).exists()
    assert not (brew["prefix"] / "Library" / "Taps" / "simplon" / "homebrew-binary-check").exists()


def test_host_its_own_leftover_twin_is_no_collision(product, brew):
    (brew["dir"] / "installed").write_text("simplon/binary-check/firn\n", encoding="utf-8")
    assert _check(where="host", tag="v1.2.3") == 0


def test_signed_download_links_are_masked_in_what_is_logged():
    line = ("==> Downloading from https://release-assets.githubusercontent.com/github-production-release-asset/1/x"
            "?sp=r&sv=2018-11-09&sr=b&sig=SECRETSIG%3D&se=2026 and https://s3.example/o?X-Amz-Signature=abc&x=1")
    out = hb.masked(line)
    assert "SECRETSIG" not in out and "abc" not in out
    assert "https://release-assets.githubusercontent.com/github-production-release-asset/1/x?<signed query removed>" in out
    assert hb.masked("https://api.github.com/repos/o/n/releases/assets/7") == "https://api.github.com/repos/o/n/releases/assets/7"


def test_image_run_logs_no_signed_link(monkeypatch, capsys):
    _container(monkeypatch, _printed("f") + "==> Downloading from https://h.example/a?sig=LEAK\n")
    hb.image_run("f", "firn", _api_url(), Path("/p/firn"))
    assert "LEAK" not in _said(capsys)


def test_host_without_brew_is_refused(product, monkeypatch):
    monkeypatch.setattr(hostnative, "host_platform", lambda: "darwin/arm64")
    monkeypatch.setattr(hb.shutil, "which", lambda name: None)
    with pytest.raises(TaskRefused, match="no `brew`"):
        _check(where="host", tag="v1.2.3")


# --- release:homebrew-tap, the binary branch ------------------------------------------------------------------


@pytest.fixture
def tap(product, monkeypatch):
    text = hb.render("firn", "firn", "1.2.3", _api_url(), BIN_SHA, ASSET, "darwin/arm64", REPO)
    digest = _formula(product, text)
    path = product / CHECKED
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"formula": "firn", "verdict": 0,
                                "runs": [{"reference": FORMULA, "id": digest, "verdict": 0}]}), encoding="utf-8")
    shared = githubstandin.state()
    base, stop = githubstandin.serve(shared)
    monkeypatch.setenv("GITHUB_API_URL", base)
    monkeypatch.setenv("GH_APP_TOKEN", "app-token")
    shared["text"] = text
    try:
        yield shared
    finally:
        stop()


def _tap() -> int:
    return results.guarded(("checked",), lambda: homebrewtap.tap(
        formula="formula", repository=githubstandin.REPO, branch="main"))


def test_tap_commits_the_strategy_then_the_formula_and_asks_no_pypi(tap, monkeypatch, capsys):
    def no_pypi(*a, **kw):
        raise AssertionError("a binary formula asks no PyPI")
    monkeypatch.setattr(homebrewtap.pypi, "files", no_pypi)
    assert _tap() == 0
    puts = [r for r in tap["requests"] if r[0] == "PUT"]
    assert [p[1].rsplit("/contents/", 1)[1] for p in puts] == [f"lib/{hb.STRATEGY_FILE}", "Formula/firn.rb"]
    assert all(p[2]["message"] == "firn 1.2.3" for p in puts)
    assert tap["files"] == {("main", f"lib/{hb.STRATEGY_FILE}"): hb.STRATEGY.encode("utf-8"),
                            ("main", "Formula/firn.rb"): tap["text"].encode("utf-8")}


def test_tap_a_second_run_is_already_current_twice(tap, capsys):
    assert _tap() == 0
    capsys.readouterr()
    assert _tap() == 0
    assert _said(capsys).count("already current") == 2


def test_tap_a_refused_strategy_write_commits_no_formula(tap, capsys):
    # only the strategy's PUT is refused: the formula's would land, and must not be asked
    tap["fail"][("PUT", f"/repos/{githubstandin.REPO}/contents/lib/")] = 403
    assert _tap() == 1
    assert ("main", "Formula/firn.rb") not in tap["files"]
    assert not [r for r in tap["requests"] if r[0] == "PUT" and r[1].endswith("Formula/firn.rb")]
    said = _said(capsys)
    assert "refused" in said and "forced 403" in said


def test_tap_a_refused_formula_write_says_the_strategy_landed(tap, capsys):
    tap["fail"][("PUT", f"/repos/{githubstandin.REPO}/contents/Formula/")] = 403
    assert _tap() == 1
    said = _said(capsys)
    assert f"lib/{hb.STRATEGY_FILE} landed in commit" in said and "the formula it had before" in said


def test_tap_an_untested_binary_formula_is_refused(tap, product, capsys):
    (product / FORMULA).write_text(tap["text"] + "# changed\n", encoding="utf-8")
    assert _tap() == 1
    assert tap["files"] == {}


def test_tap_refuses_the_dry_runs_formula_even_with_green_evidence(tap, product, capsys):
    text = hb.render("firn", "firn", "1.2.3", hb.PLACEHOLDER, BIN_SHA, ASSET, "darwin/arm64", REPO)
    digest = _formula(product, text)
    (product / CHECKED).write_text(json.dumps({"formula": "firn", "verdict": 0, "runs": [
        {"reference": FORMULA, "id": digest, "verdict": 0}]}), encoding="utf-8")
    assert _tap() == 1
    assert "dry-run placeholder url" in _said(capsys)
    assert tap["files"] == {} and tap["requests"] == []
