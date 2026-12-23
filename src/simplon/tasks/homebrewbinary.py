"""A Homebrew formula for a native binary, from its release asset (si#1268).

`build` is the body of `build:homebrew-binary-formula`. It reads the `release-assets` record `release:github-attach`
wrote, finds the binary's asset in it by name (the entry's `asset_name`, `{tag}` the record's tag) and renders a
formula whose url is the asset's API URL (`api_url`) and whose sha256 is the asset's, which must be the local
binary's. THE API URL, NOT THE DOWNLOAD URL: the formula is rendered while the release is still a draft, and a
draft's asset is served by the API to a token (measured by main on 2026-12-19 against a throwaway draft on simplon:
200 with the sha256 equal, 404 without a token; the token was the maintainer's own, not a workflow GITHUB_TOKEN). That
publishing keeps an asset's id is NOT measured; GitHub documents the asset id as the asset's identity.

THE DOWNLOAD STRATEGY (`STRATEGY`) is the kernel's, rendered into the tap as `lib/<STRATEGY_FILE>` by
`release:homebrew-tap` and required by the formula with `require_relative`. Brew core ships no strategy for a
private release asset. This one is CurlDownloadStrategy with `Accept: application/octet-stream` and the
`HOMEBREW_GITHUB_API_TOKEN` as a Bearer header; brew itself drops the header on the redirect to the storage host.
Measured in the pinned brew image (7.0.9): `brew audit --strict` and `brew style` are green on it; `brew install` and
`brew test` of firn's private v0.28.1 asset through it are green; without a token it says so and fails.
`brew audit --online` is red by construction for a private repository (the homepage and the asset answer 404 to the
audit's unauthenticated reachability check), so it is never run.

The formula's `desc`, `homepage` and `license` come from the product's GitHub repository, so the manifest names
only the binary and the tap. A repository description brew's desc rules refuse (`desc_problems`, every rule of brew
7.0.9's DescHelper, held against the real audit by `test_homebrew_binary_e2e`) is replaced by `Command-line tool for
<product>`, said as a warning. Not "<Product> command-line tool": brew refuses a desc that starts with the formula's
name (the review of si#1268 found the first fallback red).

`check` is the body of `test:homebrew-binary-formula`, run in one of two places (Marco, 2026-12-19, topology A):

  `where: host`   on the binary's own machine (the macOS host job, before the release job): a TWIN of the formula,
                  the same text with a `file://` url to a copy of the binary named as its asset, installed and
                  tested with the host's brew in a throwaway tap. It proves the install and the test blocks on the
                  binary's own system. THE DOWNLOAD STRATEGY NEVER RUNS ON macOS: the twin has no `using:`. A twin
                  left installed is removed first; the twin, its tap-trust entry and the developer mode `brew test`
                  turns on are put back afterwards; another tap's formula of that name installed here is "cannot
                  test on this machine", a refusal.
  `where: image`  in the release job, after the build, in two halves (si#1316, Marco, 2026-12-23), so the run's token
                  never enters the container. ON THE HOST the kernel downloads the formula's url with the run's
                  GITHUB_TOKEN and compares the sha256. IN THE PINNED BREW IMAGE the formula itself gets `brew audit
                  --strict`, `brew style` (the formula and the strategy) and `brew fetch`, the fetch through the
                  strategy from `STANDIN`, a local server that serves the binary and answers as GitHub does, with
                  `STANDIN_TOKEN`. Its record names the formula's digest, and it is the evidence
                  `release:homebrew-tap` binds.

WHAT THE STAND-IN ANSWERS was measured on api.github.com (2026-12-23): no token 404, a bad token 401, a token without
`Accept: application/octet-stream` 200 with the asset's JSON, both 302 to release-assets.githubusercontent.com, for GET
and HEAD alike. That the storage host refuses a request that still carries the Authorization is the stand-in's own
strictness, not a measurement. The stand-in proves the strategy against these answers and no others: a change on
GitHub's side shows in the host's download, or at an install.

A DRY RUN (`dry_run`, si#1300): a rehearsal attaches nothing, so there is no asset and no record of one. `build` renders
the formula with `PLACEHOLDER` as its url, the local binary's sha256 and the version the checkout derives; `check`
(`where: image`) compares that sha256 with the local binary's and runs all of the container's half on it, the fetch from
the stand-in included, which needs no token. What only GitHub can answer is `NOT_CHECKED`: both say it, and the record
names it with an `asset_sha256` of null.
`release:homebrew-tap` refuses a formula with that url. `where: host` needs no asset, so a dry run of it is the real one.

The record is written for every verdict, red included, and for nothing else: a run that reaches no verdict (a bad
`where`, a missing input, no brew, a container or a download that did not get to an answer) writes none and removes
the one an earlier run left. A host download that fails (no token, a 401, a 404, the network) is no answer about the
formula. In the container a fetch that fails is a verdict, because the stand-in it asked is the kernel's own; a stand-in
that did not start or was gone after the fetch is none, and neither is a fetch that got the asset and failed with no
checksum compared.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import shlex
import shutil
import tempfile
import unicodedata
from collections.abc import Mapping
from pathlib import Path
from typing import Any, NamedTuple
from urllib.error import HTTPError
from urllib.parse import urlsplit

from simplon.adapters import checksum, docker, fetch as transfer, github, githubpackages, hostpath
from simplon.kernel import log
from simplon.kernel.run import run
from simplon.manifest import artifactsection, context, results as results_mod
from simplon.manifest.context import TaskRefused
from simplon.model import artifactschema
from simplon.tasks import gitops, homebrewformula, hostnative
from simplon.tasks.homebrewformula import _ruby, class_name

BUILD = "build:homebrew-binary-formula"
CHECK = "test:homebrew-binary-formula"
ARTIFACTS = "artifacts"
WHERE = ("host", "image")

#: The file the strategy lives in, under the tap's `lib/`, and the class the formula names in `using:`.
STRATEGY_FILE = "github_private_release_asset_download_strategy.rb"
STRATEGY_CLASS = "GitHubPrivateReleaseAssetDownloadStrategy"
STRATEGY = f'''# typed: false
# frozen_string_literal: true

require "download_strategy"

# Rendered by simplon (si#1268): downloads a release asset of a private GitHub repository through the API
# (the asset URL with `Accept: application/octet-stream`), authorised by HOMEBREW_GITHUB_API_TOKEN.
class {STRATEGY_CLASS} < CurlDownloadStrategy
  def initialize(url, name, version, **meta)
    token = Homebrew::EnvConfig.github_api_token
    if token.blank?
      raise CurlDownloadStrategyError, "#{{url}}: set HOMEBREW_GITHUB_API_TOKEN to a token that may read it"
    end

    meta[:headers] ||= []
    meta[:headers] << "Accept: application/octet-stream"
    meta[:headers] << "Authorization: Bearer #{{token}}"
    super
  end
end
'''

#: si#1316: the token the container gets. No secret: only `STANDIN` takes it.
STANDIN_TOKEN = "simplon-stand-in"
#: Where the container finds the binary the stand-in serves.
STANDIN_ASSET = "/simplon-asset"
_STORAGE_HOST = "release-assets.githubusercontent.com"
#: si#1316: GitHub's answers for one release asset, over TLS on 127.0.0.1:8443 (the module docstring says which were
#: measured). On brew's own ruby, because the image has no python3. Arguments: its directory (`cert.pem` and `key.pem`
#: in it; it writes `ready` once it listens, and `log`), the asset's API host and path, the token, the file to serve.
STANDIN = f'''require "socket"
require "openssl"

dir, api, asset, token, file = ARGV
bytes = File.binread(file)
context = OpenSSL::SSL::SSLContext.new
context.cert = OpenSSL::X509::Certificate.new(File.read("#{{dir}}/cert.pem"))
context.key = OpenSSL::PKey.read(File.read("#{{dir}}/key.pem"))
server = OpenSSL::SSL::SSLServer.new(TCPServer.new("127.0.0.1", 8443), context)
log = File.open("#{{dir}}/log", "a")
log.sync = true
File.write("#{{dir}}/ready", "")
loop do
  begin
    client = server.accept
  rescue OpenSSL::SSL::SSLError, SystemCallError => e
    log.puts "no connection: #{{e.message}}"
    next
  end
  begin
    method, path, = client.gets.to_s.split
    headers = {{}}
    while (line = client.gets) && line != "\\r\\n"
      key, value = line.chomp.split(": ", 2)
      headers[key.downcase] = value
    end
    host, auth, accept = headers.values_at("host", "authorization", "accept")
    status, extra, body =
      if host == api && path == asset
        if auth.nil? then ["404 Not Found", [], "{{}}"]
        elsif auth != "Bearer #{{token}}" then ["401 Unauthorized", [], "{{}}"]
        elsif accept != "application/octet-stream" then ["200 OK", ["Content-Type: application/json"], "{{}}"]
        else ["302 Found", ["Location: https://{_STORAGE_HOST}/asset"], ""]
        end
      elsif host == "{_STORAGE_HOST}" && path == "/asset"
        if auth then ["400 Bad Request", [], ""]
        else ["200 OK", ["Content-Type: application/octet-stream",
                         "Content-Disposition: attachment; filename=asset"], bytes]
        end
      else ["404 Not Found", [], ""]
      end
    client.write "HTTP/1.1 #{{status}}\\r\\n#{{extra.map {{ |each| "#{{each}}\\r\\n" }}.join}}" \\
                 "Content-Length: #{{body.bytesize}}\\r\\nConnection: close\\r\\n\\r\\n"
    # said before the bytes go: a client that gives up halfway was handed the asset too
    served = body.equal?(bytes) && method == "GET"
    log.puts "#{{method}} https://#{{host}}#{{path}} authorization: #{{auth ? "yes" : "no"}}, accept: #{{accept}} -> " \\
             "#{{status}}#{{" (the asset)" if served}}"
    client.write body if method != "HEAD"
  rescue OpenSSL::SSL::SSLError, SystemCallError => e
    log.puts "broken connection: #{{e.message}}"
  ensure
    client.close
  end
end
'''

#: The url `build` renders: a release asset's API URL. `release:homebrew-tap` branches on it.
ASSET_URL = re.compile(r"^https://[^/\s]+/repos/[^/\s]+/[^/\s]+/releases/assets/\d+$")

#: si#1300: the url a dry run renders, on a name that never resolves (`.invalid`). Not an `ASSET_URL`, and refused by
#: `release:homebrew-tap`.
PLACEHOLDER = "https://release-asset.invalid/dry-run/assets/0"
#: si#1300: what a dry run cannot check, because nothing was attached. Said in the log, in the record and
#: (`releasepipeline`) in the run's summary, so a rehearsal's green is not read as the release's. The strategy is not
#: in it (si#1316): a rehearsal runs it against the stand-in, as the release does.
NOT_CHECKED = ("that the release asset exists", "its API url", "its sha256 on GitHub",
               "the token's right to read it")

#: brew's `os`/`arch` requirement lines for each platform a binary can be declared for.
REQUIREMENTS: dict[str, tuple[str, ...]] = {
    "darwin/arm64": ("depends_on arch: :arm64", "depends_on :macos"),
    "darwin/amd64": ("depends_on arch: :x86_64", "depends_on :macos"),
    "linux/arm64": ("depends_on arch: :arm64", "depends_on :linux"),
    "linux/amd64": ("depends_on arch: :x86_64", "depends_on :linux"),
}

#: Seconds each brew run may take: the image's audit, style and fetch together, or one host install or test.
BREW_TIMEOUT_S = 900
#: The throwaway tap the host run installs the twin from.
HOST_TAP = "simplon/binary-check"
TAIL_LINES = 20
_RC = re.compile(r"^--- simplon (audit|style|fetch) rc=(\d+) ---$")
#: Printed after the fetch, and only while the stand-in still answers: how often it handed out the asset's bytes.
_SERVED = re.compile(r"^--- simplon stand-in served=(\d+) ---$")
_TAPPED = re.compile(r"^--- simplon tapped sha256=([0-9a-f]{64}) ---$")
_CHECKSUM_DIFFERS = "reports different checksum"
_QUOTED = r'"((?:[^"\\]|\\.)*)"'
_VERSION = re.compile(r"^  version " + _QUOTED, re.MULTILINE)
_NAME = re.compile(r"^[a-z0-9][a-z0-9+_.-]*$")


class Repo(NamedTuple):
    desc: str
    homepage: str
    license: str


def version_of(tag: str) -> str:
    """The formula's version for a release tag: `v1.2.3` is 1.2.3, any other tag as it is."""
    return tag[1:] if re.match(r"^v\d", tag) else tag


def command_of(entry: artifactschema.FileEntry) -> str:
    """The command the formula installs: the binary's file name, as the build wrote it."""
    return Path(str(entry.path)).name


#: brew's own exceptions to "starts with a capital letter" (DescHelper::VALID_LOWERCASE_WORDS).
VALID_LOWERCASE_WORDS = ("iOS", "iPhone", "macOS")
#: brew's DescHelper::MAX_DESC_LENGTH: a desc of exactly this many characters is accepted.
MAX_DESC_LENGTH = 80


def desc_problems(text: str, name: str) -> list[str]:
    """What `brew audit --strict` refuses in `text` as the desc of the formula `name`: every rule of brew 7.0.9's
    `rubocops/shared/desc_helper.rb` that applies to a formula, in its order, so a description is never rendered into
    a red audit. `test_homebrew_binary_e2e` holds this list against the real audit in the pinned image."""
    out = []
    if not text:
        return ["it is empty"]
    if re.search(r"^\s+", text, re.MULTILINE):
        out.append("it has leading spaces")
    if re.search(r"\s+$", text, re.MULTILINE):
        out.append("it has trailing spaces")
    if found := re.search(r"command ?line", text, re.IGNORECASE):
        out.append(f"it writes {found.group(0)!r}, and brew wants \"command-line\"")
    if re.search(r"^(?:the|an?)(?=\s)", text, re.IGNORECASE | re.MULTILINE):
        out.append("it starts with an article")
    words = text.split()
    if (words[0] if words else "") not in VALID_LOWERCASE_WORDS and re.search(r"^[a-z]", text, re.MULTILINE):
        out.append("it starts with a lower case letter")
    pattern = r"[\s\-]?".join(re.escape(c) for c in name.replace("-", ""))
    if name and re.search(rf"^{pattern}\b", text, re.IGNORECASE | re.MULTILINE):
        out.append(f"it starts with the formula's name {name!r}")
    if re.search(r"\.$", text, re.MULTILINE) and not text.endswith("etc."):
        out.append("it ends with a full stop")
    if any(unicodedata.category(c) == "So" for c in text):
        out.append("it contains a Unicode symbol or emoji")
    if len(text) > MAX_DESC_LENGTH:
        out.append(f"it is {len(text)} characters, and brew accepts at most {MAX_DESC_LENGTH}")
    return out


def render(name: str, command: str, version: str, url: str, sha256: str, asset: str, platform: str, repo: Repo,
           *, twin: bool = False) -> str:
    """The formula's text. A `twin` downloads from a `file://` url with brew's own strategy; the real one through
    the kernel's strategy in the tap's `lib/`."""
    lines = [] if twin else [f'require_relative "../lib/{STRATEGY_FILE.removesuffix(".rb")}"', ""]
    lines += [f"class {class_name(name)} < Formula",
              f'  desc "{_ruby(repo.desc)}"',
              f'  homepage "{_ruby(repo.homepage)}"']
    lines += ([f'  url "{_ruby(url)}"'] if twin else
              [f'  url "{_ruby(url)}",', f"      using: {STRATEGY_CLASS}"])
    lines += [f'  version "{_ruby(version)}"', f'  sha256 "{sha256}"']
    lines += [f'  license "{_ruby(repo.license)}"'] if repo.license else []
    lines += ["", *(f"  {line}" for line in REQUIREMENTS[platform]), "",
              "  def install",
              f'    bin.install "{_ruby(asset)}" => "{_ruby(command)}"',
              "  end", "",
              "  test do",
              f'    assert_match version.to_s, shell_output("#{{bin}}/{_ruby(command)} --version")',
              "  end", "end", ""]
    return "\n".join(lines)


def _not_checked() -> str:
    return f"NOT CHECKED, because a dry run attaches nothing: {', '.join(NOT_CHECKED)}"


def build(binary: str = "", assets: str = "", formula: str = "", dry_run: bool = False) -> int:
    """Render the formula for the binary's asset on the draft into the `formula` artifact's path; on a `dry_run` with
    the placeholder url and the local binary's sha256, reading no record."""
    ctx = context.current()
    document = ctx.manifest_data()
    out_rel, name = _formula(document, formula, BUILD)
    out = ctx.root / out_rel
    # An earlier run's formula goes before any refusal below, so the test and the tap never read it as this run's.
    out.unlink(missing_ok=True)
    entry = _binary(document, binary, BUILD)
    record_rel = Path(str(_entry(document, assets, "assets", artifactschema.Release_assetsEntry, BUILD).path))
    local = ctx.root / str(entry.path)
    if not local.is_file():
        raise TaskRefused(f"binary '{binary}' has nothing at {entry.path}; build it first")
    if dry_run:
        return _rehearsed_build(entry, local, out, out_rel, name)
    record = _record(ctx.root / record_rel, record_rel)
    tag = record["tag"]
    asset_name = str(entry.asset_name).replace("{tag}", tag)
    found = [a for a in record["assets"] if isinstance(a, Mapping) and a.get("name") == asset_name]
    if len(found) != 1:
        raise TaskRefused(f"{record_rel} lists {len(found)} asset(s) named {asset_name} (binary '{binary}'s "
                          f"`asset_name` with the tag {tag}); attach the binary with release:github-attach first")
    asset = found[0]
    api_url, sha256 = str(asset.get("api_url") or ""), str(asset.get("sha256") or "")
    if not ASSET_URL.match(api_url):
        raise TaskRefused(f"{record_rel} gives {asset_name} no API URL (api_url: {api_url!r}); it was written by a "
                          f"release:github-attach older than si#1268: attach again")
    have = checksum.sha256_of(local)
    if sha256 != have:
        log.error(f"no formula was written: the asset {asset_name} on the draft has sha256 {sha256 or '(none)'}, and "
                  f"the binary at {entry.path} is {have}; they are not the same build. Attach this binary again")
        return 1
    repo = _repo(name)
    text = render(name, command_of(entry), version_of(tag), api_url, sha256, asset_name, str(entry.platform), repo)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text, encoding="utf-8")
    log.ok(f"wrote {out_rel} for {asset_name} ({api_url}), version {version_of(tag)}")
    return 0


def _rehearsed_build(entry: artifactschema.FileEntry, local: Path, out: Path, out_rel: Path, name: str) -> int:
    """si#1300: the formula as a dry run renders it, for `check`'s dry run and for no tap."""
    tag = hostnative.resolved_tag(context.current().root, "")
    if not tag:
        raise TaskRefused(f"{BUILD}: a dry run reads no release-assets record, so the formula's version is the one the "
                          f"product's own git checkout derives, and none could be (the warning above says what git "
                          f"answered)")
    text = render(name, command_of(entry), version_of(tag), PLACEHOLDER, checksum.sha256_of(local),
                  str(entry.asset_name).replace("{tag}", tag), str(entry.platform), _repo(name))
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text, encoding="utf-8")
    log.ok(f"dry run: wrote {out_rel} with the placeholder url {PLACEHOLDER}, version {version_of(tag)} and the local "
           f"binary's sha256, to be audited and not published")
    log.info(_not_checked())
    return 0


def _repo(name: str) -> Repo:
    """desc, homepage and license from the product's GitHub repository. No answer is a refusal, never a guess."""
    gitops.configure(context.current().root)
    try:
        repo = github.repository(gitops.origin_url())
    except github.Unanswered as unanswered:
        raise TaskRefused(f"the formula's desc, homepage and license are read from the product's GitHub "
                          f"repository, which did not answer: {unanswered}") from None
    description = (repo.description or "").strip()
    product = context.current().name
    # not "<Product> command-line tool": brew refuses a desc that starts with the formula's name (si#1268 review)
    fallback = f"Command-line tool for {product}"
    problems = desc_problems(description, name)
    if problems and desc_problems(fallback, name):
        raise TaskRefused(f"neither the repository description of {repo.full_name} ({'; '.join(problems)}) nor the "
                          f"fallback {fallback!r} ({'; '.join(desc_problems(fallback, name))}) passes brew's desc "
                          f"rules; change the repository description")
    if problems:
        log.warn(f"the repository description of {repo.full_name} is not used as the formula's desc: "
                 f"{'; '.join(problems)}. It reads {fallback!r}; change the description to use it")
        description = fallback
    licence = repo.license.spdx_id if repo.license is not None else ""
    return Repo(description, repo.html_url, "" if licence in ("", None, "NOASSERTION") else str(licence))


def check(binary: str = "", formula: str = "", where: str = "", tag: str = "", results: str = "",
          dry_run: bool = False) -> int:
    """Install and test the twin on this host (`where: host`), or audit, style and fetch the formula in the brew image
    (`where: image`), and write the verdict record to `results`. A `dry_run` in the image asks GitHub nothing and says
    so; on the host it changes nothing."""
    record = results_mod.path_of(results) if results else None
    # An earlier run's record goes before any refusal below, so its verdict does not outlive this run.
    if record is not None:
        record.unlink(missing_ok=True)
    if where not in WHERE:
        raise TaskRefused(f"where must be 'host' (on the binary's own machine) or 'image' (in the release job, after "
                          f"build:homebrew-binary-formula), got {where!r}; bind it with `with:` on each command")
    ctx = context.current()
    document = ctx.manifest_data()
    entry = _binary(document, binary, CHECK)
    local = ctx.root / str(entry.path)
    if not local.is_file():
        raise TaskRefused(f"binary '{binary}' has nothing at {entry.path}; build it first")
    if where == "host":
        if dry_run:
            log.info("--dry-run changes nothing with `where: host`: it reads no release asset, so the twin is really "
                     "installed with this host's brew, tested and removed again")
        run_record = _host(entry, binary, local, tag)
    else:
        formula_rel, name = _formula(document, formula, CHECK)
        run_record = _image(formula_rel, name, local, dry_run)
    verdict = run_record["verdict"]
    if record is not None:
        record.parent.mkdir(parents=True, exist_ok=True)
        record.write_text(json.dumps({"formula": run_record.pop("formula"), "verdict": verdict,
                                      "runs": [run_record]}, indent=2) + "\n", encoding="utf-8")
    return int(verdict)


def _host(entry: artifactschema.FileEntry, binary: str, local: Path, tag: str) -> dict[str, Any]:
    """The twin, installed and tested with this host's brew in the throwaway tap `HOST_TAP`, then removed."""
    here = hostnative.host_platform()
    if entry.platform != here:
        raise TaskRefused(f"binary '{binary}' is for {entry.platform}, and this host is {here or 'one simplon cannot '
                          f'name'}: the twin is installed on the binary\'s own machine (a `runner:` of that system)")
    brew = shutil.which("brew")
    if brew is None:
        raise TaskRefused("there is no `brew` on this host's PATH, so the twin could not be installed; run it on a "
                          "machine with Homebrew (GitHub's macOS runners carry it)")
    resolved = hostnative.resolved_tag(context.current().root, tag)
    if not resolved:
        raise TaskRefused(f"{CHECK}: the twin's version is the release tag, and no tag was given and no version "
                          f"could be derived from the product's own git checkout; pass --tag, or `tag:` under `with:`")
    name = re.sub(r"\.exe$", "", Path(str(entry.path)).name).lower()
    asset = str(entry.asset_name).replace("{tag}", resolved)
    sha256 = checksum.sha256_of(local)
    env = {"HOMEBREW_NO_AUTO_UPDATE": "1", "HOMEBREW_NO_ANALYTICS": "1", "HOMEBREW_NO_INSTALL_CLEANUP": "1"}
    qualified = f"{HOST_TAP}/{name}"
    with tempfile.TemporaryDirectory(prefix="simplon-brew-twin-") as scratch:
        staged = Path(scratch) / asset
        shutil.copyfile(local, staged)
        twin = render(name, command_of(entry), version_of(resolved), staged.as_uri(), sha256, asset,
                      str(entry.platform), Repo(f"{name} twin checked by simplon", "https://example.com", ""),
                      twin=True)
        repository = run([brew, "--repository"], timeout=60, env=env)
        if repository.rc != 0 or not repository.out.strip():
            raise TaskRefused(f"`brew --repository` answered rc {repository.rc}: {repository.err.strip()}")
        _refuse_a_collision(brew, env, name, qualified)
        developer_was_off = "disabled" in run([brew, "developer"], timeout=60, env=env).out
        # A tap is a directory under Library/Taps; made by hand, so `brew tap-new` does not turn developer mode on.
        tap_dir = Path(repository.out.strip()) / "Library" / "Taps" / HOST_TAP.replace("/", "/homebrew-")
        shutil.rmtree(tap_dir, ignore_errors=True)
        (tap_dir / "Formula").mkdir(parents=True)
        (tap_dir / "Formula" / f"{name}.rb").write_text(twin, encoding="utf-8")
        try:
            # a twin an interrupted run left installed would make `brew install` answer "already installed", rc 0, and
            # the test would run the OLD binary (measured in the brew image): it goes first
            run([brew, "uninstall", "--formula", "--force", qualified], timeout=BREW_TIMEOUT_S, env=env)
            install = _brew(brew, ["install", "--formula", qualified], env, "the twin's install")
            tested = _brew(brew, ["test", qualified], env, "the twin's test") if install == 0 else None
        finally:
            run([brew, "uninstall", "--formula", "--force", qualified], timeout=BREW_TIMEOUT_S, env=env)
            # installing by the qualified name trusts the formula (brew 7's tap trust), and `brew test` is a developer
            # command that turns developer mode on for good (both measured): a persistent mac gets both back as it was
            run([brew, "untrust", "--formula", qualified], timeout=60, env=env)
            if developer_was_off:
                run([brew, "developer", "off"], timeout=60, env=env)
            shutil.rmtree(tap_dir, ignore_errors=True)
    verdict = 0 if install == 0 and tested == 0 else 1
    if verdict == 0:
        log.ok(f"{CHECK}: the twin of {name} {version_of(resolved)} installed and `brew test` ran `{name} --version` "
               f"green on {here}; the download strategy is not part of this run (it runs in the image, `where: image`)")
    else:
        log.error(f"{CHECK}: the twin of {name} is red on {here}: install rc {install}, test rc "
                  f"{'not run' if tested is None else tested}; brew's output is above")
    return {"formula": name, "reference": str(entry.path), "id": "sha256:" + sha256, "where": "host",
            "platform": entry.platform, "twin_sha256": hashlib.sha256(twin.encode("utf-8")).hexdigest(),
            "install_rc": install, "test_rc": tested, "verdict": verdict}


def _refuse_a_collision(brew: str, env: Mapping[str, str], name: str, qualified: str) -> None:
    """A formula named `name` from another tap installed here (the user's own) would stand in the twin's way: that
    is "cannot test on this machine", a refusal, never a red verdict on the formula."""
    listed = run([brew, "list", "--formula", "--full-name"], timeout=120, env=env)
    if listed.rc != 0:
        raise TaskRefused(f"`brew list --formula --full-name` answered rc {listed.rc}, so whether another {name} is "
                          f"installed here is unknown and the twin was not installed: {listed.err.strip()}")
    others = [line.strip() for line in listed.out.splitlines()
              if line.strip().rsplit("/", 1)[-1] == name and line.strip() != qualified]
    if others:
        raise TaskRefused(f"cannot test on this machine: {', '.join(others)} is installed here under the twin's name "
                          f"{name}, and installing the twin would collide with it. Run it on a machine without it "
                          f"(a GitHub runner), or uninstall it first")


#: A URL's query string, and the keys that make it a pre-signed link to the storage host.
_QUERY = re.compile(r"(https?://[^\s?\"']+)\?([^\s\"']*)")
_SIGNATURE = re.compile(r"(?:^|&)(?:x-amz-signature|x-amz-credential|sig|token|jwt)=", re.IGNORECASE)


def masked(text: str) -> str:
    """`text` with the query string of every signed URL replaced: brew prints the storage host's pre-signed link it
    was redirected to, which reads the asset without a token until it expires."""
    return _QUERY.sub(lambda m: f"{m.group(1)}?<signed query removed>" if _SIGNATURE.search(m.group(2))
                      else m.group(0), text)


def _brew(brew: str, args: list[str], env: Mapping[str, str], what: str) -> int:
    """One host brew run's rc, its output logged. A run past `BREW_TIMEOUT_S` or one that did not start is no
    verdict."""
    result = run([brew, *args], timeout=BREW_TIMEOUT_S, env=env)
    if result.timed_out:
        raise TaskRefused(f"{what} took longer than BREW_TIMEOUT_S ({BREW_TIMEOUT_S} s) and was stopped; rerun it")
    for stream in (result.out, result.err):
        if stream.strip():
            log.info(masked(stream.rstrip("\n")))
    return result.rc


def _image(formula_rel: Path, name: str, local: Path, dry_run: bool) -> dict[str, Any]:
    """The formula at `formula_rel`: its asset downloaded and compared on this host - but for a dry run - and the formula
    audited, styled and fetched from the stand-in in the pinned brew image. A dry run takes only the formula a dry run
    rendered: green over a real one, its record would be evidence for a tap of an asset nobody downloaded."""
    path = context.current().root / formula_rel
    if not path.is_file():
        raise TaskRefused(f"{formula_rel} does not exist; render it first with {BUILD}")
    raw = path.read_bytes()
    text = raw.decode("utf-8")
    from simplon.tasks import homebrewtap   # lazy: it imports this module for the tap's branch
    found = homebrewtap.digests(text)
    api = _api()
    problems = []
    if dry_run and found.url != PLACEHOLDER:
        problems.append(f"the formula's url {found.url} is not the dry run's placeholder; render it with {BUILD} "
                        f"--dry-run")
    elif not dry_run and not ASSET_URL.match(found.url):
        problems.append(f"the formula's url {found.url} is no release asset's API URL; render it with {BUILD}")
    elif not dry_run and not found.url.startswith(f"{api}/repos/"):
        problems.append(f"the formula's url {found.url} is not on this run's GitHub API {api}, so it was not "
                        f"downloaded: the token goes nowhere else")
    have = checksum.sha256_of(local)
    if found.sha256 != have:
        problems.append(f"the formula's sha256 {found.sha256} is not the binary's {have}; render it again from this "
                        f"binary's asset")
    asset_sha256 = None if dry_run or problems else _downloaded_sha256(found.url)
    if asset_sha256 not in (None, found.sha256):
        problems.append(f"the asset at {found.url} has sha256 {asset_sha256} and the formula's is {found.sha256}: the "
                        f"draft holds another file than the one rendered")
    # The stand-in serves the local binary, whose sha256 is the formula's: with a problem above there is nothing to fetch
    fetched = not problems
    audit_rc, style_rc, fetch_rc, checksum_differs = image_run(text, name, found.url, local if fetched else None)
    if checksum_differs:
        problems.append("through the download strategy brew fetch got other bytes than the asset's from the stand-in "
                        "that answers as GitHub does; its requests are above")
    elif fetch_rc:
        problems.append(f"brew fetch through the download strategy is red (rc {fetch_rc}) against the stand-in that "
                        f"answers as GitHub does; its output and requests are above")
    for line in problems:
        log.error(line)
    if audit_rc:
        log.error(f"brew audit --strict is red on {formula_rel} (rc {audit_rc}); its output is above")
    if style_rc:
        log.error(f"brew style is red on {formula_rel} or the download strategy (rc {style_rc}); its output is above")
    verdict = 1 if problems or audit_rc or style_rc else 0
    if dry_run:
        log.info(_not_checked())
    if verdict == 0:
        log.ok(f"{'dry run: ' if dry_run else ''}{formula_rel}: brew audit --strict, brew style and brew fetch through "
               f"the download strategy (from a local stand-in) are green, and the sha256 is the binary's"
               f"{'' if dry_run else ' and that of the asset downloaded from GitHub'}")
    return {"formula": name, "reference": formula_rel.as_posix(), "id": "sha256:" + hashlib.sha256(raw).hexdigest(),
            "where": "image", "audit_rc": audit_rc, "style_rc": style_rc, "fetch_rc": fetch_rc,
            "asset_sha256": asset_sha256, "dry_run": dry_run, "not_checked": list(NOT_CHECKED) if dry_run else [],
            "problems": problems, "verdict": verdict}


def _api() -> str:
    """This run's GitHub API, the one place the run's token may go: `GITHUB_API_URL`, else github.com's."""
    return os.environ.get("GITHUB_API_URL", "").strip().rstrip("/") or "https://api.github.com"


def _downloaded_sha256(url: str) -> str:
    """The sha256 of the release asset at `url`, downloaded on this host with the run's token (si#1316). No download is
    no verdict, a TaskRefused: GitHub answers 404 for an asset that is gone and for one the token may not read."""
    try:
        token = githubpackages.token()
    except githubpackages.PackageError as missing:
        raise TaskRefused(f"downloading the draft's asset needs a token that may read it: {missing}") from None
    with tempfile.TemporaryDirectory(prefix="simplon-brew-asset-") as scratch:
        try:
            asset = transfer.download(url, Path(scratch) / "asset", label="the draft's asset", headers={
                "Accept": "application/octet-stream", "Authorization": f"Bearer {token}"})
        except transfer.DownloadError as failed:
            cause = failed.__cause__
            why = {401: "; GitHub does not accept the token",
                   404: "; the asset is gone, or the token may not read the draft"}.get(
                       cause.code if isinstance(cause, HTTPError) else 0, "")
            raise TaskRefused(f"the formula's asset could not be downloaded, so there is no verdict on the formula: "
                              f"{masked(str(failed))}{why}") from None
        return checksum.sha256_of(asset)


def image_script(name: str, url: str = "") -> str:
    """The bash the image runs: a throwaway tap with the strategy in `lib/` and the formula from stdin, then audit,
    style (the formula and the strategy) and, where a `url` is to be fetched, the download from the stand-in."""
    quoted = shlex.quote(f"local/check/{name}")
    strategy = base64.b64encode(STRATEGY.encode("utf-8")).decode("ascii")
    return "\n".join([
        "set -euo pipefail",
        "export HOMEBREW_NO_AUTO_UPDATE=1 HOMEBREW_NO_ANALYTICS=1",
        "brew tap-new --no-git local/check >&2",
        'tap="$(brew --repository local/check)"',
        'mkdir -p "$tap/lib"',
        f'echo {strategy} | base64 -d > "$tap/lib/"{shlex.quote(STRATEGY_FILE)}',
        f'tapped="$tap/Formula/"{shlex.quote(name + ".rb")}',
        'cat > "$tapped"',
        'echo "--- simplon tapped sha256=$(sha256sum "$tapped" | cut -d" " -f1) ---"',
        "set +e",
        f"brew audit --strict {quoted}",
        'echo "--- simplon audit rc=$? ---"',
        f'brew style "$tapped" "$tap/lib/"{shlex.quote(STRATEGY_FILE)}',
        'echo "--- simplon style rc=$? ---"',
        *(_fetch_lines(quoted, url) if url else ()),
    ])


def _fetch_lines(quoted: str, url: str) -> tuple[str, ...]:
    """`brew fetch` from the stand-in. curl's configuration and the token are set here and not before: the audit needs
    the real network, and from here on EVERY connection curl makes goes to the stand-in, past any proxy docker's
    configuration puts into the container's environment. A stand-in that does not listen within 20 s leaves the fetch undone, with no result line."""
    parts = urlsplit(url)
    standin = base64.b64encode(STANDIN.encode("utf-8")).decode("ascii")
    names = shlex.quote(f"subjectAltName=DNS:{parts.hostname},DNS:{_STORAGE_HOST}")
    return (
        'dir="$(mktemp -d)"',
        f'echo {standin} | base64 -d > "$dir/standin.rb"',
        'openssl req -x509 -newkey rsa:2048 -nodes -days 1 -subj /CN=stand-in -keyout "$dir/key.pem" '
        f'-out "$dir/cert.pem" -addext {names} 2>"$dir/openssl" || cat "$dir/openssl" >&2',
        'printf \'connect-to = "::127.0.0.1:8443"\\nnoproxy = "*"\\ncacert = "%s"\\n\' "$dir/cert.pem" > "$dir/curlrc"',
        '"$(brew --repository)/Library/Homebrew/vendor/portable-ruby/current/bin/ruby" "$dir/standin.rb" "$dir" '
        f'{shlex.quote(parts.netloc)} {shlex.quote(parts.path)} {shlex.quote(STANDIN_TOKEN)} {STANDIN_ASSET} &',
        "standin=$!",
        'for _ in $(seq 200); do [ -e "$dir/ready" ] && break; kill -0 "$standin" 2>/dev/null || break; sleep 0.1; done',
        'if [ -e "$dir/ready" ]; then',
        f'  HOMEBREW_CURLRC="$dir/curlrc" HOMEBREW_GITHUB_API_TOKEN={shlex.quote(STANDIN_TOKEN)} '
        f'brew fetch --formula {quoted}',
        '  echo "--- simplon fetch rc=$? ---"',
        '  sed "s/^/stand-in: /" "$dir/log"',
        '  kill -0 "$standin" && echo "--- simplon stand-in served=$(grep -c "(the asset)$" "$dir/log") ---"',
        '  kill "$standin"',
        "else",
        '  echo "the stand-in for GitHub did not start in the container" >&2',
        "fi",
    )


def image_run(text: str, name: str, url: str, asset: Path | None) -> tuple[int, int, int | None, bool]:
    """`(audit rc, style rc, fetch rc, checksum differs)` for the formula `text` in the brew image. The fetch asks a
    stand-in in the container, which serves the file `asset` as the release asset at `url`; with no `asset` nothing is
    fetched and its rc is None. The container gets no token but `STANDIN_TOKEN` (si#1316)."""
    from simplon.tasks.homebrewclosure import BREW_IMAGE   # lazy: it validates its pinned image at import
    container, lifecycle = docker.lifecycle()
    mount = ("-v", f"{hostpath.translate(asset)}:{STANDIN_ASSET}:ro") if asset is not None else ()
    argv = ["docker", "run", "--rm", "-i", "--network", "bridge", *mount, *lifecycle,
            BREW_IMAGE, "bash", "-c", image_script(name, url if asset is not None else "")]
    with docker.stopped_on_interrupt(container):
        result = run(argv, timeout=BREW_TIMEOUT_S, input_text=text)
    if result.timed_out:
        docker.remove(container)
        raise TaskRefused(f"checking {name} in {BREW_IMAGE} took longer than BREW_TIMEOUT_S ({BREW_TIMEOUT_S} s) and "
                          f"was stopped; rerun it")
    out, err = masked(result.out), masked(result.err)
    if out:
        log.info(out.rstrip("\n"))
    rcs: dict[str, int] = {}
    for line in out.splitlines():
        if m := _RC.match(line):
            rcs[m.group(1)] = int(m.group(2))
    # stdout first: brew writes the fetch's own failure to stderr, and the tail must end with it
    tail = "\n".join((out.rstrip("\n") + "\n" + err).rstrip("\n").splitlines()[-TAIL_LINES:])
    missing = [step for step in ("audit", "style", *(("fetch",) if asset is not None else ())) if step not in rcs]
    if missing:
        raise TaskRefused(f"the brew run printed no {' and no '.join(missing)} result line, so it did not get to "
                          f"check the formula and there is no verdict. Last lines:\n{tail}")
    sent = hashlib.sha256(text.encode("utf-8")).hexdigest()
    tapped = [m.group(1) for line in out.splitlines() if (m := _TAPPED.match(line))]
    if tapped != [sent]:
        raise TaskRefused(f"the container tapped {tapped[0] if tapped else 'no file it reported'} as sha256, and the "
                          f"formula sent was {sent}: the verdict would be about other bytes, so there is none. Rerun it")
    if any(rcs.values()) and err.strip():
        log.info(err.rstrip("\n"))
    if asset is None:
        return rcs["audit"], rcs["style"], None, False
    served = [int(m.group(1)) for line in out.splitlines() if (m := _SERVED.match(line))]
    if not served:
        raise TaskRefused(f"the stand-in for GitHub was gone after brew fetch, so the fetch says nothing about the "
                          f"strategy and there is no verdict. Rerun it. Last lines:\n{tail}")
    if rcs["fetch"] == 0 and not served[0]:
        raise TaskRefused(f"brew fetch is green and the stand-in for GitHub handed out no asset, so the download did not "
                          f"go through it and there is no verdict on the strategy. Last lines:\n{tail}")
    differs = _CHECKSUM_DIFFERS in out + err
    if rcs["fetch"] and served[0] and not differs:
        raise TaskRefused(f"the stand-in for GitHub handed out the asset and brew fetch failed all the same, with no "
                          f"differing checksum: the strategy asked rightly and the container could not keep the file (a "
                          f"full disk, say), so there is no verdict. Last lines:\n{tail}")
    return rcs["audit"], rcs["style"], rcs["fetch"], differs


def version_line(text: str) -> str:
    """The formula's `version`, "" when it names none."""
    found = _VERSION.search(text)
    return found.group(1) if found else ""


def _formula(document: Mapping[str, Any], formula: str, coordinate: str) -> tuple[Path, str]:
    """The formula artifact's path and the formula's name: its file's stem, which brew requires to be the class's name
    in lower kebab case. Handed the DOCUMENT, so the refusal census walks it."""
    rel = Path(str(_entry(document, formula, "formula", artifactschema.Homebrew_formulaEntry, coordinate).path))
    if rel.suffix != ".rb" or not _NAME.match(rel.stem):
        raise TaskRefused(f"the formula artifact's path {rel} is no formula file name (<name>.rb, lower case letters, "
                          f"digits and + _ . -); name it for the command, e.g. firn.rb")
    return rel, rel.stem


def _record(path: Path, rel: Path) -> dict[str, Any]:
    """The `release-assets` record, read; one that is missing or not the attach's shape is a refusal."""
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise TaskRefused(f"{rel} does not exist; release:github-attach writes it when it attaches the binary") from None
    except (OSError, ValueError) as unreadable:
        raise TaskRefused(f"{rel} could not be read as the attach's record: {unreadable}") from None
    if not (isinstance(record, dict) and isinstance(record.get("tag"), str) and record["tag"]
            and isinstance(record.get("assets"), list)):
        raise TaskRefused(f"{rel} is not a record release:github-attach wrote (no `tag` and `assets`); attach again")
    return record


def _binary(document: Mapping[str, Any], name: str, coordinate: str) -> artifactschema.FileEntry:
    """The `binary` entry, for a platform Homebrew runs on. Handed the DOCUMENT, so the refusal census walks it."""
    entry = _entry(document, name, "binary", artifactschema.BinaryEntry, coordinate)
    assert isinstance(entry, artifactschema.FileEntry)
    if entry.platform not in REQUIREMENTS:
        raise TaskRefused(f"binary '{name}' is for {entry.platform!r}, and a Homebrew formula is rendered for "
                          f"{', '.join(REQUIREMENTS)} only: Homebrew does not run there")
    return entry


def _entry(document: Mapping[str, Any], name: str, param: str, wanted: type[artifactsection.Entry],
           coordinate: str) -> artifactsection.Entry:
    """The `artifacts:` entry the port binding `param` names, validated as `wanted`'s kind. Handed the DOCUMENT, so
    the refusal census walks it (si#928)."""
    if not name:
        raise TaskRefused(f"which artifact? bind `{param}` with `consumes:` or `produces:` from the `{ARTIFACTS}:` "
                          f"section, or pass --{param}")
    ctx = context.current()
    section = document.get(ARTIFACTS) or {}
    if name not in section:
        raise TaskRefused(f"no artifact '{name}' in {ctx.manifest_path.name}'s `{ARTIFACTS}:` section; declared are: "
                          f"{', '.join(sorted(section)) or '(none)'}")
    return artifactsection.entry(section, name, wanted, ctx.manifest_path.name, coordinate, param=param)
