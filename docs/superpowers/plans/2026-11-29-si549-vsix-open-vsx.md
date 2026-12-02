# si#549: build, check and publish a VS Code extension (Open VSX) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Three catalogue tasks, `build:vsix-pack`, `test:vsix` and `release:open-vsx`. With them a product packages its VS Code extension into a `.vsix` stamped with the release version, checks it, and publishes exactly the checked bytes to Open VSX, reading them back. firn can then delete `orchestrator/extension.py`.

**Architecture:**
- **Data:** a new artifact kind `vsix` refines `file`, so `release:github-attach` still accepts the package. It carries the product's data: the source directory, the node image, the listing page, and the files placed beside `package.json`.
- **Tasks:** the three tasks are modelled in firn (`tasks.firn`) and generated. Their bodies live in one module, `simplon/tasks/vsix.py`. The Open VSX read-back is an adapter, `simplon/adapters/openvsx.py`, with a three-valued answer.
- **Release wiring:** comes free from si#789. A `build`/`test` CI leaf that produces what a release leaf consumes runs again on the tag in the derived `artifacts` job. A promotion job downloads its output.

**Tech Stack:** Python 3.12 locally and 3.14 in CI; firn model plus `./simplon.sh build model`; docker (`node` image) through `toolchain.docker_argv`; `npm ci`, the extension's pinned `@vscode/vsce` and `ovsx` via `npx --no-install`; the Open VSX REST API.

**Spec:** `docs/superpowers/specs/2026-11-29-si549-vsix-open-vsx-design.md`

## Global Constraints

**Generation and code style**

- Generated always through firn: kinds and tasks are edited in `src/firn/model/simplon/vocabulary/kinds.firn` and `src/firn/model/simplon/catalogue/tasks.firn`, then `./simplon.sh build model`. Never hand-edit `catalogue.yaml`, `artifactschema.py` or a generated `tasks/<coordinate>.py` outside its protected regions. Commit the regenerated files with the change.
- Every task's verification includes `./simplon.sh test typecheck-python` (CI runs Python 3.14 and mypy; the local venv is 3.12).
- Scope patches of `os` functions with `monkeypatch.context()`, never a bare `monkeypatch.setattr(os, ...)`.
- No em dash (U+2014) anywhere. Code, docs and messages are in English.
- Focused tests run with `deploy/orchestrator/.venv/bin/python -m pytest src/tests/<file> -q`.

**Versions and the publish tool**

- Version rule (spec 3): the version is the release tag without its `v`. Only `vX.Y.Z` (digits) is a tag. Any other non-empty tag is refused with `'<tag>' is no release tag vX.Y.Z, so the extension has no version to take from it`. No tag means the committed `package.json` version (packing and checking only). The committed `package.json` is never edited (`--no-update-package-json`).
- No development build reaches a registry: `release:open-vsx` refuses an empty tag.
- Tools are pinned by the extension: `npx --no-install vsce` and `npx --no-install ovsx`, both devDependencies of the extension. The kernel pins no npm tool version.
- Stdin is closed on every container line (no `-i`), so a tool that asks a question fails instead of waiting.

**Token**

- The token is `OVSX_PAT`. The body reads it with `simplon.kernel.secrets.read("OVSX_PAT")`. It reaches the container only BY NAME (`toolchain.docker_argv(..., passes=("OVSX_PAT",))`, which writes `-e OVSX_PAT`, never `-e OVSX_PAT=<value>`), and only on the `ovsx publish` line, never on `npm ci`. The product passes it with `env: { pass: [OVSX_PAT] }` on its publish command (si#492, si#836).

**Bytes, evidence and the read-back**

- Publish only checked bytes (si#553): `release:open-vsx` reads `results.tested()` and refuses unless a subject names the `.vsix`'s product-relative path with its current `sha256:<hex>`. Any stale subject for that path also refuses, naming both digests.
- Open VSX read-back, measured 2026-11-29 against `redhat/vscode-yaml`:
  - `GET https://open-vsx.org/api/{namespace}/{name}/{version}` answers 200 with JSON whose `files.sha256` is a URL; a missing version answers 404.
  - That URL redirects (302) to a file whose body is the bare 64-char hex sha256 of the `.vsix`.
  - `1.15.0` is `36194b35826bc8a291bfea8f58e8fdea94f6c1f92241ea848a9dbbaf39760b43`.
- "Nothing to do" is not "failed": a lookup that cannot reach Open VSX, or gets an unexpected answer, is a third state, never "absent".
- A read-back that does not see the version within its limit is red with exactly: `published (ovsx rc 0) but not visible after <N> s; rerun this job to confirm`.
- The first real publish to Open VSX happens only with Marco's yes. No task in this plan publishes for real.

## Review Focus

1. **Open VSX unreachable or answering 5xx before publishing:** red with the reason, nothing published. Never read as "absent" and published blind (Task 3 `test_an_unreachable_registry_is_unknown_not_absent`, Task 4 `test_publish_refuses_when_the_lookup_has_no_answer`).
2. **A `.vsix` repacked after `test:vsix` ran:** refused, naming both digests, nothing published (Task 4 `test_publish_refuses_bytes_the_evidence_did_not_check`).
3. **A rerun after `ovsx publish` succeeded but the read-back timed out:** the rerun finds the version with the same bytes and is green ("present"), never a second upload (Task 4 `test_a_version_already_there_with_these_bytes_is_present`).
4. **A near-miss tag (`v0.21`, `0.21.0`, `v0.21.0-rc1`):** refused by all three tasks with the same sentence, before any container starts (Task 1 `test_version_for_refuses_a_near_miss_tag`, Task 2 `test_pack_refuses_a_near_miss_tag_before_docker`).
5. **An empty or unset `OVSX_PAT` on a real run:** refused before `npm ci` starts; a dry run needs no token (Task 4 `test_a_real_publish_without_the_token_starts_nothing`, `test_a_dry_run_needs_no_token_and_publishes_nothing`).

---

### Task 1: the `vsix` kind and `test:vsix`

**Files:**
- Modify: `src/firn/model/simplon/vocabulary/kinds.firn` (after `homebrew_formula`)
- Modify: `src/firn/model/simplon/catalogue/tasks.firn` (after `test_file`)
- Regenerate: `src/simplon/catalogue.yaml`, `src/simplon/model/artifactschema.py`, `src/simplon/tasks/test_vsix.py` (fill its protected regions: `from simplon.tasks.vsix import check as _body`)
- Create: `src/simplon/tasks/vsix.py`
- Modify: `src/tests/test_catalogue_ports.py`, `src/tests/test_refusal_census.py` (`READS_INLINE["tasks.vsix"]`, same reason shape as `tasks.nuget`), and any catalogue key list the suite names
- Test: `src/tests/test_tasks_vsix_check.py`

**Interfaces:**
- Produces, in `simplon/tasks/vsix.py`:
  - `SECTION = "artifacts"`, `ENTRY = artifactschema.VsixEntry`.
  - `class VersionRefused(ValueError)`.
  - `version_for(tag: str, committed: str) -> str`: the Global Constraints' version rule.
  - `entry(name: str, coordinate: str) -> artifactschema.VsixEntry`: the declared entry or a refusal listing the declared ones. Wording as `nuget._declared`.
  - `source_manifest(root: Path, spec: VsixEntry) -> dict`: the committed `<source>/package.json`. A refusal names a missing file, invalid JSON, or missing `name`/`publisher`/`version`.
  - `inspect(vsix: Path, version: str, name: str, publisher: str) -> list[str]`: port of firn's `inspect` + `_identity` (scratchpad copy `firn549/extension.py:255-317`), same sentences.
  - `check(file: str = "", tag: str = "", results: str = "") -> int`: the body of `test:vsix`.
- Kind `vsix` refines `file` and adds `image` (text), `source` (text), `readme` (text) and `beside` (texts). The inherited `path` is the `.vsix` under the output root.

- [ ] **Step 1: Model the kind and the task**

  `vsix` refines `simplon.vocabulary.file`, with fields `f_image` "image", `f_source` "source", `f_readme` "readme" and `f_beside` "beside" (shape `texts`).

  `test_vsix`:
  - `key = "test:vsix"`, `body = "simplon.tasks.vsix:check"`, `unattended = true`.
  - help: "Check a .vsix the way VS Code reads it on install, at the version the tag names, and write the verdict record."
  - params `file` (required), `tag`, `results`. Help text in `test_file`'s style; `tag`: "the release tag vX.Y.Z whose version the package must carry; without it, the committed package.json's version".
  - `input vsix` accepts `simplon.vocabulary.vsix`, param `file`, needs `artifact.f_path`, `vsix.f_source`.
  - `output test_result` param `results`, needs `artifact.f_path`.

  Precede it with a comment block giving the ticket, the firn#197 decision, and why the record has `test:file`'s shape (si#553).

- [ ] **Step 2: Regenerate**

  Run: `./simplon.sh build model`. Expected: rc 0, with `src/simplon/tasks/test_vsix.py` and `VsixEntry` in `artifactschema.py`. Fill the protected regions as `release_nuget.py` does.

- [ ] **Step 3: Write the failing tests** in `src/tests/test_tasks_vsix_check.py`

  Fixture: a `ProductContext` over `tmp_path` with a manifest declaring
  `artifacts: { ext: { kind: vsix, path: build/ext.vsix, image: node:22.12.0@sha256:<64 hex>, source: src/ext }, checked: { kind: test-result, path: build/ext-check.json } }`.
  It also writes `src/ext/package.json` = `{"name": "firn", "publisher": "zwyssig", "version": "0.0.0-dev", "engines": {"vscode": "^1.90.0"}, "main": "./out/extension.js"}`.
  A helper `_vsix(path, version, *, main=True, engines=True, identity_version=None)` writes a real zip:
  - `[Content_Types].xml`;
  - `extension.vsixmanifest` with `<PackageManifest xmlns="http://schemas.microsoft.com/developer/vsx-schema/2011"><Metadata><Identity Id="firn" Publisher="zwyssig" Version="{identity_version or version}"/></Metadata></PackageManifest>`;
  - `extension/package.json`;
  - `extension/out/extension.js` when `main`.

  ```python
  def test_version_for_takes_the_tag_without_its_v():
      assert vsix.version_for("v0.21.0", "0.0.0-dev") == "0.21.0"

  def test_version_for_without_a_tag_is_the_committed_version():
      assert vsix.version_for("", "0.0.0-dev") == "0.0.0-dev"

  @pytest.mark.parametrize("tag", ["v0.21", "0.21.0", "v0.21.0-rc1", "v0.21.0 "])
  def test_version_for_refuses_a_near_miss_tag(tag):
      with pytest.raises(vsix.VersionRefused, match="is no release tag vX.Y.Z"):
          vsix.version_for(tag, "0.0.0-dev")

  def test_a_good_vsix_is_green_and_records_its_digest(product):
      _vsix(product / "build/ext.vsix", "0.21.0")
      assert vsix.check("ext", tag="v0.21.0", results="checked") == 0
      record = json.loads((product / "build/ext-check.json").read_text())
      assert record["verdict"] == 0
      assert record["runs"][0]["reference"] == "build/ext.vsix"
      assert record["runs"][0]["id"] == "sha256:" + hashlib.sha256((product / "build/ext.vsix").read_bytes()).hexdigest()

  def test_another_version_is_red_with_its_own_sentence(product, caplog): ...   # "says version '0.20.0', and '0.21.0' was expected"
  def test_a_vsix_without_main_is_red_with_its_own_sentence(product, caplog): ...  # "the `main` its package.json names"
  def test_a_file_that_is_no_zip_is_red_with_its_own_sentence(product, caplog): ...  # "is not a zip archive, so it is no VSIX"
  def test_an_identity_that_disagrees_is_red(product, caplog): ...  # identity_version="0.20.0" -> "Identity says Version"
  def test_a_missing_vsix_writes_no_record_and_says_what_builds_it(product, caplog): ...  # rc 1, no record, names build:vsix-pack
  def test_a_red_check_writes_its_verdict(product): ...  # record verdict 1, runs[0]["problems"] non-empty
  def test_an_earlier_record_is_removed_before_any_refusal(product): ...
  ```

  Run: `deploy/orchestrator/.venv/bin/python -m pytest src/tests/test_tasks_vsix_check.py -q`. Expected: FAIL (`vsix` has no attribute ...).

- [ ] **Step 4: Implement `simplon/tasks/vsix.py`** (module docstring: why the kernel's, firn#197, si#553) with the interfaces above.

  `check`:
  1. Unlinks the earlier record first.
  2. Resolves the entry and the version: `version_for(tag, source_manifest(...)["version"])`. A refusal is logged; rc 1; no record.
  3. A missing file is rc 1 with no record, naming `build:vsix-pack`.
  4. Otherwise it writes the record `{"file": file, "verdict": v, "runs": [{"reference": <path>, "id": "sha256:<hex>", "version": version, "verdict": v, "problems": problems}]}` and logs each problem.

  Use `checksum.sha256_of`.

- [ ] **Step 5: Run the tests and the gates**

  Run:
  - `deploy/orchestrator/.venv/bin/python -m pytest src/tests/test_tasks_vsix_check.py src/tests/test_catalogue_ports.py src/tests/test_catalogue.py src/tests/test_refusal_census.py src/tests/test_generated_schema.py -q`
  - `./simplon.sh test typecheck-python`

  Expected: all pass.

- [ ] **Step 6: Commit** (`feat(si#549): the vsix kind and test:vsix`), with the regenerated files.

### Task 2: `build:vsix-pack`

**Files:**
- Modify: `src/firn/model/simplon/catalogue/tasks.firn` (before `test_vsix`)
- Regenerate: `src/simplon/tasks/build_vsix_pack.py` (protected regions: `from simplon.tasks.vsix import pack as _body`), `catalogue.yaml`
- Modify: `src/simplon/tasks/vsix.py`
- Test: `src/tests/test_tasks_vsix_pack.py`

**Interfaces:**
- Consumes: `entry`, `version_for`, `source_manifest`, `VersionRefused` from Task 1.
- Produces, in `vsix.py`:
  - `node_line(spec: VsixEntry, argv: list[str], where: str, passes: tuple[str, ...] = ()) -> list[str]`: pure apart from `context.current()`. Builds the line from `toolchain.declared({"image": spec.image, "argv": argv, "workdir": WORKDIR, "cwd": spec.source}, where)` and `toolchain.docker_argv(..., home=outputs.home_in_container(WORKDIR), passes=passes, name=<given>)`, as firn's `_in_toolchain` does (scratchpad `firn549/extension.py:514-552`).
  - `run_node(spec, argv, where, passes=()) -> int`: runs it with `docker.run_container`, after `outputs.ensure_home()` and the `docker.ownership_fault` check.
  - `pack_argv(version: str, out: str, readme: str) -> list[str]`: `["npx", "--no-install", "vsce", "package", version, "--no-update-package-json", "--out", out, *(["--readme-path", readme] if readme else [])]`.
  - `pack(name: str = "", tag: str = "") -> int`.

- [ ] **Step 1: Model `build_vsix_pack`**

  - `key = "build:vsix-pack"`, `body = "simplon.tasks.vsix:pack"`, `unattended = true`.
  - help: "Package the extension's sources into the artifact's path, stamped with the version the tag names."
  - params `name` (required; "the vsix artifact to write (normally bound with `produces:`)"), `tag` ("the release tag vX.Y.Z to stamp; without it, the committed package.json's version").
  - `output vsix` accepts `vsix`, param `name`, needs `artifact.f_path`, `vsix.f_image`, `vsix.f_source`.

  Regenerate as in Task 1, Step 2.

- [ ] **Step 2: Write the failing tests** (fixture as Task 1; patch `vsix.docker.run_container` to record lines and write the `.vsix` where `--out` says; `docker.ensure_docker` and `docker.user_args` patched as in `test_tasks_nuget_publish.py`)

  ```python
  def test_pack_runs_npm_ci_then_the_pinned_vsce_with_the_stamped_version(lines):
      assert vsix.pack("ext", tag="v0.21.0") == 0
      ci, package = lines
      assert ci[-2:] == ["npm", "ci"]
      assert package[package.index("vsce"):][:4] == ["vsce", "package", "0.21.0", "--no-update-package-json"]
      assert "--no-install" in package

  def test_pack_never_passes_a_token(lines, monkeypatch):
      monkeypatch.setenv("OVSX_PAT", "RECOGNISABLE")
      vsix.pack("ext", tag="v0.21.0")
      assert not any("OVSX_PAT" in arg or "RECOGNISABLE" in arg for line in lines for arg in line)

  def test_pack_never_attaches_stdin(lines):
      vsix.pack("ext", tag="v0.21.0")
      assert all("-i" not in line and "--interactive" not in line for line in lines)

  def test_pack_copies_beside_files_next_to_package_json(lines, product): ...   # beside: [LICENSE] at root -> src/ext/LICENSE before the lines run
  def test_pack_refuses_a_missing_beside_file_naming_it(lines, product, caplog): ...  # rc 1, no line run
  def test_pack_refuses_a_missing_readme_naming_the_listing(lines, product, caplog): ...  # readme: LISTING.md absent -> "the page the listing shows"
  def test_pack_refuses_a_near_miss_tag_before_docker(lines, caplog): ...  # tag="v0.21" -> rc 1, lines == []
  def test_pack_refuses_an_unpinned_image(lines, product): ...  # image node:22 -> refusal from toolchain.declared
  def test_pack_that_wrote_nothing_is_red(lines_writing_nothing, caplog): ...  # rc 0 from both lines, no file -> rc 1 "a pack that made nothing is not a pack"
  def test_pack_removes_an_earlier_vsix_first(lines, product): ...
  def test_a_failed_vsce_names_the_closed_stdin(lines_failing, caplog): ...  # rc != 0 -> message names stdin being closed (firn #315)
  ```

  Run the file. Expected: FAIL.

- [ ] **Step 3: Implement `pack`**

  Order:
  1. entry, then the version, then the pinned image (all before docker);
  2. `path` must lie inside the output root (`nuget._inside_the_output_root`'s rule, reused by import rather than copied);
  3. copy each `beside` file (product-relative, must exist) to `<source>/<basename>`;
  4. `readme` must exist under `<source>`;
  5. remove the old `.vsix`;
  6. `docker.ensure_docker()`;
  7. `npm ci`, then `pack_argv` with `out = WORKDIR/<path>`;
  8. require the file;
  9. `log.ok` with the host path.

  No fingerprint skip. Ruling: the kernel task rebuilds every time. Producers on the tag run once (si#789), so the skip buys nothing there, and a cache is one more "nothing to do" that could pass for "packed".

- [ ] **Step 4: Run the tests and the type gate** (`pytest src/tests/test_tasks_vsix_pack.py src/tests/test_catalogue_ports.py -q`, then `./simplon.sh test typecheck-python`). Expected: pass.

- [ ] **Step 5: Commit** (`feat(si#549): build:vsix-pack`).

### Task 3: the Open VSX read-back adapter

**Files:**
- Create: `src/simplon/adapters/openvsx.py`
- Test: `src/tests/test_openvsx.py`

**Interfaces:**
- Produces:
  - `REGISTRY = "https://open-vsx.org"`.
  - `class State(Enum): ABSENT, PRESENT, UNKNOWN`.
  - `@dataclass(frozen=True) class Lookup: state: State; sha256: str = ""; reason: str = ""`.
  - `lookup(namespace: str, name: str, version: str, *, registry: str = REGISTRY, timeout: float = 20) -> Lookup`: 404 is ABSENT; 200 with a readable `files.sha256` whose body is 64 hex chars is PRESENT(sha256 lowercase); anything else (network error, other status, bad JSON, missing field, a body that is no digest) is UNKNOWN with a reason naming the URL and what came back.
  - `visible(namespace, name, version, *, registry=REGISTRY, limit: float = 300, every: float = 10, sleep=time.sleep, clock=time.monotonic) -> Lookup`: polls `lookup` until PRESENT or `limit`. It returns the last lookup, so the caller tells ABSENT/UNKNOWN at the limit apart.
- Uses `urllib.request` with redirects followed (the sha256 URL answers 302) and a `User-Agent` of `simplon`, no contact details.

- [ ] **Step 1: Write the failing tests** against a real local HTTP server (`http.server.ThreadingHTTPServer` on 127.0.0.1:0 in a fixture). It serves `/api/zwyssig/firn/0.21.0` (JSON pointing `files.sha256` at `/redirect`), `/redirect` → 302 → `/digest`, `/digest` → `"<64 hex>\n"`, and configurable 404/500/garbage routes.

  ```python
  def test_a_published_version_is_present_with_its_digest(server): ...
  def test_a_missing_version_is_absent(server): ...           # 404
  def test_an_unreachable_registry_is_unknown_not_absent():   # registry="http://127.0.0.1:1"
      found = openvsx.lookup("zwyssig", "firn", "0.21.0", registry="http://127.0.0.1:1", timeout=2)
      assert found.state is openvsx.State.UNKNOWN and "127.0.0.1:1" in found.reason
  def test_a_server_error_is_unknown(server): ...             # 500
  def test_a_digest_file_that_is_no_digest_is_unknown(server): ...
  def test_visible_stops_at_present(server): ...              # absent twice, then present; fake sleep/clock
  def test_visible_returns_the_last_answer_at_the_limit(server): ...

  @pytest.mark.network
  def test_the_real_registry_answers_a_known_version():
      found = openvsx.lookup("redhat", "vscode-yaml", "1.15.0")
      assert found.state is openvsx.State.PRESENT
      assert found.sha256 == "36194b35826bc8a291bfea8f58e8fdea94f6c1f92241ea848a9dbbaf39760b43"
  ```

  Use the marker the suite already uses for network-bound tests. If there is none, skip on `UNKNOWN` with the reason, never pass on it.

  Run the file. Expected: FAIL (no module).

- [ ] **Step 2: Implement `openvsx.py`** with a module docstring carrying the 2026-11-29 measurement (endpoint, the 302, the bare hex body, the 404).

- [ ] **Step 3: Run the tests, the network test once by hand, and the type gate.** Expected: pass, and the real registry answers PRESENT with the digest above.

- [ ] **Step 4: Commit** (`feat(si#549): read a version back from Open VSX`).

### Task 4: `release:open-vsx`

**Files:**
- Modify: `src/firn/model/simplon/catalogue/tasks.firn` (after `test_vsix`)
- Regenerate: `src/simplon/tasks/release_open_vsx.py` (protected regions: `from simplon.tasks.vsix import publish as _body`), `catalogue.yaml`
- Modify: `src/simplon/tasks/vsix.py`
- Test: `src/tests/test_tasks_vsix_publish.py`

**Interfaces:**
- Consumes: Task 1 (`entry`, `version_for`, `source_manifest`, `inspect`), Task 2 (`run_node`, `node_line`), Task 3 (`openvsx.lookup`, `openvsx.visible`, `State`), `results.tested()`.
- Produces:
  - `TOKEN_VAR = "OVSX_PAT"`.
  - `publish_argv(vsix_in_container: str) -> list[str]`: `["npx", "--no-install", "ovsx", "publish", "--packagePath", vsix_in_container]`.
  - `READBACK_LIMIT = 300`.
  - `publish(name: str = "", tag: str = "", dry_run: bool = False) -> int`.

- [ ] **Step 1: Model `release_open_vsx`**

  - `key = "release:open-vsx"`, `body = "simplon.tasks.vsix:publish"`, `unattended = true`, `publishes = true`, no `token`.
  - help: "Publish the checked .vsix to Open VSX and read it back. Needs OVSX_PAT."
  - params `name` ("the vsix artifact to publish (normally bound with `consumes:`)"), `tag` ("the release tag vX.Y.Z the package carries"), `dry_run` ("check everything a publish needs, ask Open VSX what it holds, and publish nothing").
  - `input vsix` accepts `vsix`, param `name`, needs `artifact.f_path`, `vsix.f_image`, `vsix.f_source`.
  - `input evidence` accepts `test_result`.

  Precede it with a comment: rule 6, rule 8 (publish member), why the read-back, and why the bytes stay the same across a rerun (si#789 producer on the tag, spec 4.3). Regenerate.

- [ ] **Step 2: Write the failing tests**

  Fixture: Task 2's, plus `vsix.openvsx.lookup` / `visible` replaced by callables returning chosen `Lookup`s. Those are real values of Task 3's type, and Task 3 tests the network side. Evidence comes from running `results.guarded(("checked",), lambda: vsix.publish(...))` over a record that `vsix.check` wrote, as `test_homebrew_tap.py` does.

  ```python
  def test_publish_refuses_bytes_the_evidence_did_not_check(...): ...  # repack after check -> rc 1, both digests named, no line run
  def test_publish_refuses_without_evidence_bound(...): ...           # called outside guarded -> rc 1 "no evidence bound"
  def test_publish_refuses_an_empty_tag(...): ...                     # "no development build reaches a registry"
  def test_publish_refuses_a_package_of_another_version(...): ...     # inspect problems -> rc 1
  def test_publish_refuses_when_the_lookup_has_no_answer(...): ...    # UNKNOWN -> rc 1, reason shown, no line run
  def test_a_version_already_there_with_these_bytes_is_present(...): ...   # PRESENT same digest -> rc 0 "present, nothing to do", no line run
  def test_a_version_already_there_with_other_bytes_is_refused(...): ...   # PRESENT other digest -> rc 1, both digests named
  def test_a_real_publish_without_the_token_starts_nothing(...): ...  # OVSX_PAT unset/"" -> rc 1 before npm ci
  def test_a_dry_run_needs_no_token_and_publishes_nothing(...): ...   # ABSENT, dry_run -> rc 0, "would publish zwyssig.firn 0.21.0", no `ovsx publish` line
  def test_the_token_reaches_only_the_publish_line_by_name(...): ...  # npm ci line has no OVSX_PAT; publish line has "-e","OVSX_PAT"; no "OVSX_PAT=" anywhere
  def test_a_missing_ovsx_names_the_devdependency(...): ...           # after npm ci, no <source>/node_modules/.bin/ovsx -> rc 1 naming "ovsx" as devDependency
  def test_a_publish_then_visible_with_the_digest_is_green(...): ...
  def test_a_publish_not_visible_in_time_is_red_with_its_sentence(...): ...  # visible -> ABSENT -> exact Global Constraints sentence with 300
  def test_a_publish_visible_with_other_bytes_is_red(...): ...
  def test_a_failed_ovsx_publish_is_red_and_skips_the_read_back(...): ...
  ```

  Run the file. Expected: FAIL.

- [ ] **Step 3: Implement `publish`**

  Order (every refusal before anything starts):
  1. Entry; a non-empty tag; the version; the `.vsix` exists.
  2. `inspect` is clean.
  3. The digest is in `results.tested()` with no stale subject (wording as `githubrelease._tested`).
  4. `lookup`: UNKNOWN is a refusal; PRESENT with the same digest is green "present"; PRESENT with another digest is a refusal naming both.
  5. Not a dry run: `secrets.read(TOKEN_VAR)` must be non-empty.
  6. `docker.ensure_docker()`; `npm ci` with no passes; `node_modules/.bin/ovsx` must exist.
  7. Dry run: log "would publish" and return 0.
  8. `publish_argv` with `passes=(TOKEN_VAR,)`; rc != 0 is red.
  9. `visible(..., limit=READBACK_LIMIT)`: PRESENT with the same digest is green; PRESENT with other bytes is red; anything else is red with the timeout sentence.

  Namespace and name come from the committed `package.json` (`publisher`, `name`).

- [ ] **Step 4: Run the tests and the type gate.** Expected: pass.

- [ ] **Step 5: Commit** (`feat(si#549): release:open-vsx with a read-back`).

### Task 5: release wiring, docs, census

**Files:**
- Test: `src/tests/test_vsix_release_wiring.py`
- Modify: `src/site/content/what/handing-a-package-over.md` (a section "A VS Code extension"), `src/site/content/with-what/kinds.md` (the `vsix` kind, if the page is hand-written; if a test generates or holds it, follow that test)
- Modify: whatever `test_tasks_docs`, `test_handing_a_package_over_page.py` and the census ask for once the full suite runs

**Interfaces:**
- Consumes: `releasepipeline.producers_on_tag(manifest, data)`, `manifest.load`, the three coordinates.

- [ ] **Step 1: Write the failing wiring test.** A fixture manifest, firn's shape, loaded against the real catalogue, with:
  - `build extension` (`task: build:vsix-pack`, `produces: { vsix: ext }`);
  - `test vsix` (`task: test:vsix`, `consumes: { vsix: ext }`, `produces: { test-result: ext-check }`);
  - a release aggregate whose member `release open-vsx` has `task: release:open-vsx`, `consumes: { vsix: ext, evidence: [ext-check] }`, `env: { pass: [OVSX_PAT] }`.

  ```python
  def test_the_extension_is_built_and_checked_on_the_tag():
      words = [leaf.words for leaf in releasepipeline.producers_on_tag(manifest, data)]
      assert words == ["build extension", "test vsix"]

  def test_the_publish_gets_ovsx_pat_from_the_secret_of_that_name(): ...  # derived release.yml: the open-vsx step's env OVSX_PAT: ${{ secrets.OVSX_PAT }}
  def test_open_vsx_is_a_publish_member_so_the_github_publish_comes_after(): ...  # aggregate with release:github-publish planned before open-vsx -> refused by ports (rule 8)
  ```

  If a test shows the derivation needs a kernel change, stop and report it with the measurement: that is outside this plan.

- [ ] **Step 2: Run it.** Expected: PASS without kernel changes (si#789/si#836 are generic). A red result here is a finding, not something to patch in passing.

- [ ] **Step 3: Docs.** A section in `handing-a-package-over.md`:
  - the `vsix` entry;
  - the three commands in firn's shape;
  - `ovsx` and `@vscode/vsce` as the extension's devDependencies;
  - `OVSX_PAT` as an Actions secret passed with `env: { pass: [OVSX_PAT] }`;
  - the read-back and its timeout sentence;
  - the Marketplace as a later task.

- [ ] **Step 4: Full suite and gates.**

  Run: `deploy/orchestrator/.venv/bin/python -m pytest src/tests -q` (serial, about 12 min), then `./simplon.sh test typecheck-python`.

  Expected: green except the known root-bound `test_tasks_docs` failures and the known flake #914. Fix what the new coordinates broke (catalogue counts, the census, the docs pages).

- [ ] **Step 5: Commit** (`docs(si#549): handing a VS Code extension over; release wiring test`).

### Task 6: acceptance against firn's tree (controller, not a subagent)

- [ ] **Step 1:** Clone `marcozwyssig/firn` at `v0.21.0` into the scratchpad. Add `ovsx` to `src/typescript/vscode` devDependencies locally (scratch only, `npm install --save-dev ovsx` in the node image). Add a `vsix` entry and the three commands to the scratch `firn.yaml`, pointing its simplon at this branch.
- [ ] **Step 2:** `build:vsix-pack --tag v0.21.0` writes the `.vsix`; `test:vsix --tag v0.21.0` is green. Repack with `--tag v0.20.0` and check against `v0.21.0`: red with its sentence. A copy without `main`: red. A text file renamed `.vsix`: red. Each has its own sentence.
- [ ] **Step 3:** `release:open-vsx --tag v0.21.0 --dry-run`, bound to the green record: says it would publish `zwyssig.firn 0.21.0`, publishes nothing (Open VSX: `Extension not found: zwyssig.firn`, measured 2026-11-29).
- [ ] **Step 4:** Read-back against a version already on Open VSX. Point the entry's `package.json` identity at `redhat.vscode-yaml` 1.15.0 in a scratch copy, with the downloaded `.vsix` (present), then a different file (refused, both digests named).
- [ ] **Step 5:** Record the measurements in the PR body. The first real publish waits for Marco's yes and firn's move.
