# si#935: system packages as a declared requirement Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A top-level `system_packages:` section declares a product's run-time system packages once, per package manager. `support install` meets it on the host (or says in one line why it cannot and what to run), and `build:image` hands the same list to the Dockerfile as `SYSTEM_PACKAGES_<MANAGER>` build arguments.

**Architecture:**
- **Data:** one new adapter module, `simplon/adapters/systempackages.py`, holds the section reader (`declared`), the build-argument derivation (`build_arguments`), the probe and the host gate (`ensure`). It is the only place that reads the section.
- **Host:** `hosttools.install()` gains one gate, `system packages`, after brew and before oras. It reports through `hostinstall.report` and the six `hostinstall.State` outcomes; nothing new in the outcome vocabulary.
- **Image:** `image.declared(data, ...)` reads the section beside the image entry, and one function, `image.derived_arguments(cfg, root)`, replaces every direct `provenance(root)` call, so a local build, a multi-platform bake and a release derive the same arguments.
- **Registration:** `system_packages` joins `KERNEL_SECTIONS` and the firn `Product` (`manifest.firn`), its refusals are DIAGNOSIS in the census, and it is a key whose absence is silent by design.

**Tech Stack:** Python 3.12 locally and 3.14 in CI; firn model plus `./simplon.sh build model`; `dpkg-query`/`apt-get` and `brew` on the host; `docker build --build-arg` and buildx bake for images.

**Spec:** `docs/superpowers/specs/2026-12-02-si935-system-packages-design.md` (approved by Marco 2026-12-02)

## Global Constraints

**Working copy and gates**

- Work in a git worktree on a branch. Run `./simplon.sh help` once in the worktree first, so it gets its own `deploy/orchestrator/.venv`. Then check `deploy/orchestrator/.venv/bin/python -c 'import simplon; print(simplon.__file__)'` prints a path inside the worktree. The main checkout's venv imports the main checkout's `src/` (measured 2026-12-02), so a test run through it tests the wrong tree.
- Focused tests: `deploy/orchestrator/.venv/bin/python -m pytest src/tests/<file> -q`.
- Every task's verification includes `./simplon.sh test typecheck-python` (CI runs Python 3.14 and mypy; the local venv is 3.12).
- Tasks 3 and 4 also run every e2e file: `deploy/orchestrator/.venv/bin/python -m pytest src/tests/*e2e*.py -q` (docker needed). si#549 shipped a stale e2e count because e2e was left out.
- See every new assertion red once before it goes green. The census suite is red before its entries and green after (spec 10).
- Patch `os` functions only inside `monkeypatch.context()`, never a bare `monkeypatch.setattr(os, ...)`.

**Generation**

- Generated always through firn. The `Product` property is added in `src/firn/model/simplon/manifest/manifest.firn`; the new module is registered in `src/firn/model/simplon/components/components.firn`; then `./simplon.sh build model`. Commit what it regenerates (`src/tests/generated/architecture.py`, `src/site/content/with-what/architecture.md`) with the change. Never hand-edit a generated file outside its protected regions. `./simplon.sh test generated` must be green after each regeneration.
- `kinds.firn` and the `build_args:` shape do not change (spec 4.6, 9.2). No catalogue task is added.

**Code and text**

- No em dash (U+2014) anywhere. Code, docs and messages are in English.
- Every new load-time refusal is DIAGNOSIS with a census entry in `src/tests/test_refusal_census.py` (spec 5). No expression rule. The census counts on `src/site/content/with-what/rules.md` are the numbers the census test reports; no count is typed into prose.

**The section (spec 4.1, 9.1)**

- Name `system_packages`, product-wide, keys `apt`, `apk`, `brew`, each a list of package names. Run-time packages only.
- An apt or apk entry may pin `name=version`. A brew entry may not.
- An absent section, a null section, an absent key and an empty list each declare nothing. With nothing declared there is no gate, no build argument and no line.

**Build arguments (spec 4.3, 9.2)**

- One per declared manager: `SYSTEM_PACKAGES_APT`, `SYSTEM_PACKAGES_APK`, `SYSTEM_PACKAGES_BREW`, the entries joined by single spaces, a pinned entry as `name=version`.
- Passed on every image build exactly as VERSION and REVISION are. A declared `build_args:` entry of the same name wins. A manager not declared gets no argument at all (absent, not empty).
- The documented Dockerfile line uses the guard `${SYSTEM_PACKAGES_APT:?declared in system_packages.apt}`. The kernel never looks inside a Dockerfile.

**The host gate (spec 4.2, 6)**

- Gate name `system packages`, in `hosttools.install()` right after the brew gate and before oras. It adds `"system packages"` to `failed` on rc 1 or on a broken section.
- Route by platform:
  - macOS: brew.
  - Linux with `apt-get` and `dpkg-query` on PATH: apt.
  - Linux with `apk` and no apt: none run, NO_ROUTE naming `apk add <list>`.
  - Anything else: NO_ROUTE.
  - Linuxbrew is never used on Linux.
- Outcomes and rc, exactly the spec's table 6:
  - OFF 0: nothing declared.
  - SKIPPED 0: container route or `CI`/`GITHUB_ACTIONS=true`, through `machine_skip_reason(env, container, "system packages")`.
  - SKIPPED 0: nothing declared for this host's manager, `the manifest declares no <manager> packages; nothing installed for this platform`.
  - NO_ROUTE 1: no routed manager here while lists are declared; brew that does not run on macOS; missing packages with neither root nor sudo.
  - PRESENT 0: every package present.
  - FAILED 1: a probe with no answer; a failed or timed-out install; a manager that exited 0 and left a package absent.
  - INSTALLED 0: installed and confirmed by a second probe.
- A probe that cannot answer is never "missing" (si#740): FAILED `could not ask <tool>: <why>`, nothing installed over it.
- apt probe: `dpkg-query -W -f=${Package} ${db:Status-Status} ${Version}\n <names...>`, through `run` with the C locale (`env={"LC_ALL": "C"}`) and `PROBE_TIMEOUT_S = hostinstall.VERSION_TIMEOUT_S`.
  - Measured on this host (Debian 13.8) 2026-12-02: installed packages print `bash installed 5.2.37-2+b10`. Each absent name prints `dpkg-query: no packages found matching <name>` on stderr, and the run exits 1.
  - Present means status `installed` and, for a pinned entry, `${Version}` equal to the pin.
- A host that is already right runs no privileged command and prompts for no sudo.
- Installs go through `hostinstall.privileged` and `hostinstall.act` (uncaptured, 600 s):
  - apt: `apt-get update`, then `apt-get install -y <missing>`.
  - brew: `brew install <missing>`, never as root.
  - No `DEBIAN_FRONTEND` is passed, as gh's apt route passes none. A debconf question reaches the person on the terminal, which `support install` is run from.

## Review Focus

1. **A host whose locale is not English** (`LANG=de_CH.UTF-8`): dpkg-query translates "no packages found", so a probe read in the host's locale would call every missing package "could not ask". Expected: missing packages are found missing and installed. (Task 2 `test_the_probe_runs_in_the_c_locale_with_a_time_limit`.)
2. **A package dpkg still knows but has removed** (status `config-files`, rc 0): expected missing and installed, never PRESENT. (Task 2 `test_a_package_dpkg_knows_but_has_removed_is_missing`.)
3. **A pinned package installed at another version:** expected missing, and installed as `name=version`. (Task 2 `test_a_package_at_another_version_than_its_pin_is_missing`.)
4. **A machine that is already right, run by a user with sudo:** expected PRESENT with no `sudo` and no apt command run. (Task 2 `test_every_package_present_is_present_and_runs_nothing_as_root`.)
5. **A product that declares `build_args: { SYSTEM_PACKAGES_APT: ... }` itself, or declares no apk list:** expected the declared value to win, and no `SYSTEM_PACKAGES_APK` argument at all. The bake file of a multi-platform image carries the same arguments as a single-platform build. (Task 4 `test_a_declared_build_arg_of_the_same_name_wins`, `test_a_manager_not_declared_gets_no_build_argument`, `test_the_bake_file_carries_the_system_packages`.)

## Drift against the spec (verified on e4f13cc, after the rebase onto v0.53.0)

The spec was read on main 0c6348b. Every file:line above is from the rebased tree.

- Unchanged:
  - `hosttools.py:73,110-165`;
  - `hostinstall.py:39,54,90,129,145`;
  - `gh.py:107,127`, `brew.py:127-129`;
  - `image.py:46-47,577-586,606-608,1071,1342,1896,1957`.
- Moved or misnamed:
  - `KERNEL_SECTIONS` is `manifestmodel.py:76-81` (spec: 77-81).
  - "must be a scalar" is `artifactschema.py:329` (spec: 314).
  - The pip `requirements` param is `catalogue.yaml:170` (spec: 169).
  - `ciarm64.py:155` is `tasks/support_ci_arm64.py:155`.
- The quoted precedent "a duplicate has no second meaning" exists nowhere in `src/simplon`. The real wording is `names '<x>' twice` (`gh.py:250`, `profiles.py:599`), and Task 1 uses that.
- "Five merge sites" are four `provenance(root)` calls (:586 through `build_arguments`, :1070, :1895, :1956). :1342 merges the `derived` that :1956 hands to `bake_definition`. Replacing the four calls with one function covers all five merges.
- Not in the spec, needed by the tree:
  - A new adapter module must be registered in `components.firn` and `surface.INTERNAL` (si#921's nodetool did the same).
  - `test_manifest_top_level.py` needs a MODULES, DRIVERS and `SILENT_ON_ABSENCE` entry. A mistyped section is silent by the spec's own design (4.1, "no section, no gate").
  - dpkg-query's "no packages found" is translated by the host's locale, so the probe runs with `LC_ALL=C`; otherwise spec 6's "rc 1 without a no-packages-found line" check reads every missing package on a German host as "could not ask".
- si#923 has not landed, so there is no closing line to name the gate in (spec 8); the gate appends its name to `failed`, which that ticket will read.

---

### Task 1: the section reader

**Files:**
- Create: `src/simplon/adapters/systempackages.py`
- Modify: `src/firn/model/simplon/components/components.firn` (an `m_adapters_systempackages` module in `adapters`, beside `m_adapters_nodetool`), `src/simplon/cli/surface.py` (`"adapters.systempackages"` into `INTERNAL`, in order)
- Regenerate: `src/tests/generated/architecture.py`, `src/site/content/with-what/architecture.md`
- Test: `src/tests/test_systempackages_section.py`

**Interfaces:**
- Produces, in `simplon/adapters/systempackages.py`:
  - `SECTION = "system_packages"`, `MANAGERS = ("apt", "apk", "brew")`, `ARG_PREFIX = "SYSTEM_PACKAGES_"`.
  - `@dataclass(frozen=True) class Package: name: str; version: str = ""`, whose `__str__` is `name=version` when pinned, else `name`.
  - `declared(data: Mapping[str, object], source: str = "manifest") -> dict[str, tuple[Package, ...]]`: the declared lists in `MANAGERS` order, managers with an empty list left out; `{}` for no section or a null one.
  - `_package(manager: str, entry: object, source: str) -> Package`: one entry, validated.
  - `build_arguments(declared: Mapping[str, tuple[Package, ...]]) -> dict[str, str]`: `{ARG_PREFIX + manager.upper(): " ".join(str(p) for p in packages)}` per declared manager.

- [ ] **Step 1: Write the failing tests** in `src/tests/test_systempackages_section.py` (AAA)

  ```python
  def test_no_section_declares_nothing():
      assert systempackages.declared({}) == {}
      assert systempackages.declared({"system_packages": None}) == {}

  def test_each_manager_is_read_in_order_and_an_empty_list_is_nothing():
      got = systempackages.declared({"system_packages": {
          "brew": ["pango"], "apt": ["libpango-1.0-0", "fonts-liberation"], "apk": []}})
      assert list(got) == ["apt", "brew"]
      assert got["apt"] == (Package("libpango-1.0-0"), Package("fonts-liberation"))

  def test_a_pinned_entry_carries_its_version():
      got = systempackages.declared({"system_packages": {"apt": ["frr=10.7.1-0~deb13u1"]}})
      assert got["apt"] == (Package("frr", "10.7.1-0~deb13u1"),)
      assert str(got["apt"][0]) == "frr=10.7.1-0~deb13u1"

  def test_the_same_name_under_two_managers_is_no_duplicate(): ...   # apt [pango], brew [pango] -> both kept

  def test_build_arguments_are_one_per_declared_manager_space_joined():
      declared = systempackages.declared({"system_packages": {
          "apt": ["libpango-1.0-0", "frr=10.7.1-0~deb13u1"], "brew": ["pango"]}})
      assert systempackages.build_arguments(declared) == {
          "SYSTEM_PACKAGES_APT": "libpango-1.0-0 frr=10.7.1-0~deb13u1", "SYSTEM_PACKAGES_BREW": "pango"}

  def test_nothing_declared_derives_no_build_argument():
      assert systempackages.build_arguments({}) == {}

  @pytest.mark.parametrize("section, said", [
      ("libpango", "'system_packages:' must be a mapping of package manager to package list"),
      (["apt"], "'system_packages:' must be a mapping of package manager to package list"),
      ({"dnf": ["x"], "atp": ["y"]}, "declares unknown key(s) atp, dnf - it reads apt, apk, brew"),
      ({"apt": "libpango"}, "'system_packages.apt' must be a list of package names"),
      ({"apt": None}, "'system_packages.apt' must be a list of package names"),
      ({"apt": [""]}, "is not a package name or name=version"),
      ({"apt": [3]}, "is not a package name or name=version"),
      ({"apt": ["frr="]}, "is not a package name or name=version"),
      ({"apk": ["=1.0"]}, "is not a package name or name=version"),
      ({"apt": ["libpango 1.0"]}, "contains whitespace, which would split it into two arguments"),
      ({"apt": ["-y"]}, "starts with '-', which the package manager reads as an option"),
      ({"brew": ["pango=1.56"]}, "pins a version, and Homebrew has no name=version form"),
      ({"apt": ["frr", "frr=10.7.1-0~deb13u1"]}, "'system_packages.apt' names 'frr' twice"),
  ])
  def test_a_broken_section_is_refused_naming_where(section, said):
      with pytest.raises(ValueError) as raised:
          systempackages.declared({"system_packages": section}, source="biz-cockpit.yaml")
      assert said in str(raised.value)
      assert str(raised.value).startswith("biz-cockpit.yaml: ")
  ```

  Run: `deploy/orchestrator/.venv/bin/python -m pytest src/tests/test_systempackages_section.py -q`. Expected: FAIL (`ModuleNotFoundError: simplon.adapters.systempackages`).

- [ ] **Step 2: Implement the module.**

  The module docstring carries the spec's why:
  - run-time packages only;
  - product-wide;
  - one reader for host and image;
  - si#935 and biz-cockpit#395.

  The checks and their sentences:

  | where | when | sentence |
  | --- | --- | --- |
  | `declared` | not a mapping | `{source}: '{SECTION}:' must be a mapping of package manager to package list (apt, apk, brew), got {raw!r}` |
  | `declared` | unknown keys | `{source}: '{SECTION}:' declares unknown key(s) {sorted, comma-joined} - it reads apt, apk, brew` |
  | `declared` | a value that is not a list | `{source}: '{SECTION}.{manager}' must be a list of package names, got {value!r}` |
  | `declared` | a name twice | `{source}: '{SECTION}.{manager}' names '{package.name}' twice`, compared by name before `=` (the gh/toolchains wording, `gh.py:250`, `profiles.py:599`) |
  | `_package` | a non-string, empty, or empty on either side of the first `=` | `{source}: '{SECTION}.{manager}': {entry!r} is not a package name or name=version` |
  | `_package` | whitespace | `... {entry!r} contains whitespace, which would split it into two arguments` |
  | `_package` | a leading `-` | `... {entry!r} starts with '-', which the package manager reads as an option` |
  | `_package` | a brew entry with `=` | `{source}: '{SECTION}.brew': {entry!r} pins a version, and Homebrew has no name=version form - name the formula alone` |

  `_package` checks in that order. Nothing is stripped or case-folded (`profiles.declared_toolchains`' rule).

- [ ] **Step 3: Register the module.** Add the components entry and the `INTERNAL` name, then run `./simplon.sh build model`. Expected: rc 0, and the regenerated architecture data and page list `adapters.systempackages`.

- [ ] **Step 4: Run the tests and the gates**

  Run:
  - `deploy/orchestrator/.venv/bin/python -m pytest src/tests/test_systempackages_section.py src/tests/test_surface.py src/tests/test_architecture.py src/tests/test_architecture_page.py src/tests/test_refusal_census.py -q`
  - `./simplon.sh test generated`
  - `./simplon.sh test typecheck-python`

  Expected: all pass. The census is unchanged because nothing reaches the reader from `manifest_data()` yet.

- [ ] **Step 5: Commit** (`feat(si#935): read system_packages`), with the regenerated files.

### Task 2: the probe and the host gate

**Files:**
- Modify: `src/simplon/adapters/systempackages.py`
- Test: `src/tests/test_systempackages_gate.py`

**Interfaces:**
- Consumes: Task 1's `Package`, `MANAGERS`. From `hostinstall`: `Outcome`, `State`, `NoAnswer`, `machine_skip_reason`, `privileged`, `act`, `runs`, `VERSION_TIMEOUT_S`.
- Produces:
  - `GATE = "system packages"`.
  - `PROBE_TIMEOUT_S = hostinstall.VERSION_TIMEOUT_S`.
  - `route(system: str, have: Callable[[str], object]) -> str`: `"brew"` for Darwin; `"apt"` for Linux with `apt-get` and `dpkg-query`; `"apk"` for Linux with `apk` and no apt; `""` otherwise. Pure.
  - `missing_apt(packages: tuple[Package, ...], runner: Callable[..., Result]) -> tuple[Package, ...]`: the packages not present, in declared order.
  - `missing_brew(packages: tuple[Package, ...], runner: Callable[..., Result]) -> tuple[Package, ...]`: likewise.
  - Both raise `hostinstall.NoAnswer(<why>)` when the probe gives no answer.
  - `ensure(declared: Mapping[str, tuple[Package, ...]], *, env: Mapping[str, str] | None = None, container: bool = False, system: str | None = None, euid: int | None = None, have: Callable[[str], str | None] = shutil.which, runner: Callable[..., Result] | None = None) -> hostinstall.Outcome`. `runner` defaults to `simplon.kernel.run.run`, resolved when called. `act` and `runs` are called as `hostinstall.act` / `hostinstall.runs`, so a test patches the module attribute.

- [ ] **Step 1: Write the failing tests** in `src/tests/test_systempackages_gate.py`

  Fakes:
  - `Dpkg(installed: dict[str, tuple[str, str]])`, mapping name to `(status, version)`. A runner that records `(argv, kw)` and answers as measured: one stdout line per known name, `dpkg-query: no packages found matching <name>` on stderr per unknown name, rc 1 if any is unknown, else 0.
  - `Act`: records argv. It answers `""`, or a reason chosen per argv. On success it may move the named packages into `Dpkg.installed`.
  - `have` from a set of names.

  Defaults: `system="Linux"`, `euid=1000`, `env={}`, `have={"apt-get", "dpkg-query", "sudo"}`.

  ```python
  APT = {"apt": (Package("libpango-1.0-0"), Package("fonts-liberation"))}

  def test_nothing_declared_is_off_and_asks_nothing(dpkg): ...      # ensure({}) -> OFF, dpkg.calls == []
  def test_ci_is_skipped_in_the_shared_words(dpkg):
      out = systempackages.ensure(APT, env={"CI": "true"}, runner=dpkg, system="Linux", have=...)
      assert out == Outcome(State.SKIPPED, "CI=true: system packages are for a machine somebody develops on")
  def test_the_container_route_is_skipped(dpkg): ...                # detail == hostinstall.CONTAINER_ROUTE_SKIP

  @pytest.mark.parametrize("system, on_path, expected", [
      ("Darwin", set(), "brew"), ("Linux", {"apt-get", "dpkg-query"}, "apt"),
      ("Linux", {"apt-get", "dpkg-query", "brew"}, "apt"), ("Linux", {"apk"}, "apk"),
      ("Linux", {"brew"}, ""), ("Linux", {"apt-get"}, ""), ("Windows", {"choco", "winget"}, "")])
  def test_the_route_is_chosen_by_platform(system, on_path, expected): ...

  def test_macos_with_only_apt_declared_is_skipped_in_its_own_words(dpkg):
      out = systempackages.ensure(APT, system="Darwin", runner=dpkg, ...)
      assert out == Outcome(State.SKIPPED, "the manifest declares no brew packages; nothing installed for this platform")
  def test_debian_with_only_brew_declared_is_skipped_in_its_own_words(dpkg): ...   # "... no apt packages; ..."
  def test_windows_with_lists_declared_is_no_route_naming_them(dpkg): ...          # detail contains "apt: libpango-1.0-0 fonts-liberation"
  def test_an_apk_host_is_no_route_naming_apk_add(dpkg): ...                       # {"apk": (Package("graphviz"),)} -> "apk add graphviz"

  def test_every_package_present_is_present_and_runs_nothing_as_root(dpkg, act):
      dpkg.installed = {"libpango-1.0-0": ("installed", "1.56.3-1"), "fonts-liberation": ("installed", "1:2.1.5-3")}
      assert systempackages.ensure(APT, runner=dpkg, ...) == Outcome(State.PRESENT, "2 apt packages")
      assert act.calls == []
  def test_the_probe_runs_in_the_c_locale_with_a_time_limit(dpkg):
      systempackages.ensure(APT, runner=dpkg, ...)
      argv, kw = dpkg.calls[0]
      assert argv == ["dpkg-query", "-W", "-f=${Package} ${db:Status-Status} ${Version}\n",
                      "libpango-1.0-0", "fonts-liberation"]
      assert kw["env"] == {"LC_ALL": "C"} and kw["timeout"] == systempackages.PROBE_TIMEOUT_S
  def test_a_package_dpkg_knows_but_has_removed_is_missing(dpkg, act): ...   # ("config-files", "1.0") -> installed
  def test_a_package_at_another_version_than_its_pin_is_missing(dpkg, act): ...
      # frr at 10.6.0 installed, pin 10.7.1-0~deb13u1 -> act's install argv ends with "frr=10.7.1-0~deb13u1"

  @pytest.mark.parametrize("answer", [
      Result(1, "", "", timed_out=True), Result(127, "", "x", not_started="No such file"),
      Result(2, "", "dpkg-query: error: something"),
      Result(1, "", "dpkg-query: something else")])          # rc 1 that names no declared package
  def test_a_probe_with_no_answer_is_failed_and_installs_nothing(answer, act):
      out = systempackages.ensure(APT, runner=lambda argv, **kw: answer, ...)
      assert out.state is State.FAILED and out.detail.startswith("could not ask dpkg-query: ")
      assert act.calls == []

  def test_missing_without_root_or_sudo_is_no_route_with_the_root_command_line(dpkg, act):
      dpkg.installed = {"fonts-liberation": ("installed", "1:2.1.5-3")}
      out = systempackages.ensure(APT, runner=dpkg, have=_have("apt-get", "dpkg-query"), euid=1000, ...)
      assert out.state is State.NO_ROUTE
      assert out.detail.endswith("apt-get update && apt-get install -y libpango-1.0-0")
      assert act.calls == []
  def test_missing_with_sudo_runs_update_then_install_and_confirms(dpkg, act_installing):
      out = systempackages.ensure(APT, runner=dpkg, euid=1000, ...)
      assert act_installing.calls == [["sudo", "apt-get", "update"],
                                      ["sudo", "apt-get", "install", "-y", "libpango-1.0-0", "fonts-liberation"]]
      assert out == Outcome(State.INSTALLED, "apt: libpango-1.0-0, fonts-liberation")
  def test_as_root_nothing_goes_through_sudo(dpkg, act_installing): ...       # euid=0 -> argv starts "apt-get"
  def test_a_failed_update_is_failed_and_installs_nothing(dpkg, act): ...     # "`apt-get update`: sudo exited 1"; one call
  def test_a_failed_install_is_failed_naming_the_command(dpkg, act):
      # act answers "apt-get exited 100" for the install
      assert out == Outcome(State.FAILED, "`apt-get install -y libpango-1.0-0 fonts-liberation`: apt-get exited 100")
  def test_an_install_that_left_a_package_absent_is_failed(dpkg, act):        # act "" but nothing installed
      assert out == Outcome(State.FAILED, "apt-get exited 0 but libpango-1.0-0, fonts-liberation are not installed")
  def test_a_second_probe_with_no_answer_is_failed(...): ...                  # "could not ask dpkg-query: "

  BREW = {"brew": (Package("pango"),)}
  def test_macos_brew_that_does_not_run_is_no_route_naming_the_install(monkeypatch, dpkg): ...
      # hostinstall.runs -> False; detail contains "declare `brew` in `toolchains:`" and "brew install pango"
  def test_brew_that_cannot_be_asked_is_failed(monkeypatch): ...              # runs raises NoAnswer -> "could not ask brew: "
  def test_brew_missing_installs_without_sudo_and_confirms(monkeypatch, act): ...
      # probe argv == ["brew", "list", "--versions", "pango"]; act argv == [["brew", "install", "pango"]]; INSTALLED "brew: pango"
  def test_brew_as_root_is_no_route(monkeypatch, act): ...                    # euid=0, pango missing -> NO_ROUTE, no act call
  def test_a_brew_probe_rc_other_than_0_or_1_is_failed(monkeypatch, act): ... # rc 2 -> "could not ask brew: "
  ```

  Run the file. Expected: FAIL (`systempackages` has no attribute `ensure`).

- [ ] **Step 2: Implement `route`, `missing_apt`, `missing_brew` and `ensure`.**

  `missing_apt` reads each stdout line as `name status version`. A declared package is present when any line has its name, status `installed`, and (when pinned) a version equal to the pin. No answer, with the `why` NoAnswer carries:
  - timed out: `dpkg-query timed out after 30 s`;
  - not started: `dpkg-query could not be started: <why>`;
  - an rc other than 0 and 1: `dpkg-query exited <rc>: <last stderr line>`;
  - rc 1 where some declared name has neither a stdout line nor a `no packages found matching <name>` stderr line: `dpkg-query exited 1 without naming <name>`.

  `missing_brew` reads `brew list --versions <names>`, run with `timeout=PROBE_TIMEOUT_S`:
  - rc 0: every name with a line is present.
  - rc 1: names without a line are missing.
  - Timeout, not started, or any other rc: NoAnswer.
  - This reading is NOT measured (no Mac here; spec 8). The module docstring says so, and Task 5 lists the Mac measurement as open.

  `ensure` decides in this order:
  1. Nothing declared: OFF.
  2. `machine_skip_reason(env, container, "system packages")`: SKIPPED with it.
  3. The route:
     - `""` or `"apk"`: NO_ROUTE `no package manager this gate installs through on this host; the manifest declares <lists>`. Lists are `apt: a b; brew: pango`. When the route is `"apk"` and apk is declared, add `; as root, run: apk add <apk list>`.
     - brew or apt not declared for this route: SKIPPED `the manifest declares no <manager> packages; nothing installed for this platform`.
  4. brew only:
     - `hostinstall.runs("brew")` False: NO_ROUTE `Homebrew does not run here; install Homebrew (declare \`brew\` in \`toolchains:\`), then run: brew install <names>`.
     - NoAnswer: FAILED `could not ask brew: <why>`.
  5. Probe. NoAnswer: FAILED `could not ask <dpkg-query|brew>: <why>`. Nothing missing: PRESENT `<n> <manager> package(s)` (`1 apt package`, `2 apt packages`).
  6. apt, with `privileged(["true"], euid=euid, have=have) is None`: NO_ROUTE `installing needs root or sudo, and there is no sudo on PATH; as root, run: apt-get update && apt-get install -y <missing>`.
  7. brew as root (`euid == 0`): NO_ROUTE `Homebrew refuses to run as root; run support install as your own user (missing: <names>)`.
  8. Install:
     - apt: `apt-get update`, then `apt-get install -y <missing as str(p)>`, each `hostinstall.act(privileged(argv, ...))`.
     - brew: `hostinstall.act(["brew", "install", *names])`.
     - The first reason is FAILED `` `<argv joined>`: <reason> `` (the argv without the sudo prefix). Nothing after it runs.
  9. Probe again:
     - NoAnswer: FAILED `could not ask ...`.
     - Still missing: FAILED `<apt-get|brew> exited 0 but <names> is/are not installed`.
     - Otherwise: INSTALLED `<manager>: <names>`.

- [ ] **Step 3: Run the tests and the type gate** (`pytest src/tests/test_systempackages_gate.py src/tests/test_systempackages_section.py -q`, then `./simplon.sh test typecheck-python`). Expected: pass.

- [ ] **Step 4: Commit** (`feat(si#935): the system packages gate`).

### Task 3: `support install` runs the gate; the section is the kernel's

**Files:**
- Modify: `src/simplon/tasks/hosttools.py` (`install`, :110-165; a reader beside `_extensions`, :52)
- Modify: `src/simplon/manifest/manifestmodel.py` (`KERNEL_SECTIONS`, :76-81, `"system_packages"` in sorted position)
- Modify: `src/firn/model/simplon/manifest/manifest.firn` (`property system_packages typeOf firn.core.Composition { range = simplon.manifest.KernelSection; subjectCardinality = 0..1; objectCardinality = 0..1 }` in `Product`, after `support`)
- Modify: `src/tests/test_refusal_census.py`, `src/tests/test_manifest_top_level.py`, `src/tests/test_tasks_hosttools.py`, `src/tests/test_manifestmodel_e2e.py`
- Modify: `src/site/content/how/manifest.md` (table under `### The names the kernel has claimed`), `src/site/content/with-what/phases.md` (the `support install` bullets, :722-763), `src/site/content/with-what/rules.md` (the count table)

**Interfaces:**
- Consumes: `systempackages.declared`, `systempackages.ensure`, `systempackages.GATE` (Tasks 1 and 2).
- Produces, in `hosttools.py`: `_system_packages() -> dict[str, tuple[systempackages.Package, ...]] | None`, the section, or None (already reported with `log.error`) when it is broken or the manifest is unreadable. Same shape as `_extensions`.

- [ ] **Step 1: Write the failing tests** in `test_tasks_hosttools.py`. Fixture: `gates`, plus `systempackages.ensure` replaced by a recorder appending `"system packages"` and answering from `answers`.

  ```python
  def test_system_packages_run_after_brew_and_before_oras(gates, tmp_path): ...
      # toolchains [brew, gh], section apt [libpango-1.0-0] -> order[:3] == ["brew", "system packages", "oras"]
  def test_no_system_packages_section_says_nothing_and_asks_nothing(gates, tmp_path, capsys): ...
  @pytest.mark.parametrize("state", [State.NO_ROUTE, State.FAILED])
  def test_a_red_system_packages_gate_fails_install_and_the_later_gates_run(gates, tmp_path, state): ...
      # rc 1; "oras" and "gh" in order after "system packages"
  def test_a_skipped_system_packages_gate_fails_nothing(gates, tmp_path): ...
  def test_a_broken_system_packages_section_fails_install_naming_it_and_every_other_gate_runs(gates, tmp_path, capsys): ...
      # `system_packages: libpango` -> rc 1, stderr names 'system_packages:', ensure never called, oras and gh ran
  def test_on_the_container_route_system_packages_are_skipped_and_say_so(monkeypatch, tmp_path, capsys): ...
      # the REAL ensure, DELIVERY_ROUTE=inside: "system packages skipped: the container route installs nothing on the host"
  ```

  In `test_manifestmodel_e2e.py` (docker):

  ```python
  @needs_docker
  def test_a_manifest_with_system_packages_exports_to_a_model_firn_accepts(tmp_path): ...
      # biz-cockpit, migrated as the parametrised test does, its document given
      # system_packages: {apt: [libpango-1.0-0, fonts-liberation], brew: [pango]}, exported with KERNEL_SECTIONS,
      # `firn validate` rc 0
  ```

  Run `pytest src/tests/test_tasks_hosttools.py -q`. Expected: FAIL (order without `system packages`).

- [ ] **Step 2: Wire the gate.** `install` calls `_system_packages()` once, after the brew gate:
  - None: `failed.append("system packages")`.
  - Otherwise: `outcome = systempackages.ensure(packages, container=container)`, then `hostinstall.report(systempackages.GATE, outcome)`, and `failed.append("system packages")` when `hostinstall.rc(outcome)`.

  The docstring of `install` names the gate in its place. si#923 has not landed on e4f13cc, so there is no closing line to extend. When it lands, it reads `failed`, which already carries the name.

  Run the hosttools tests. Expected: PASS. Then run `pytest src/tests/test_refusal_census.py src/tests/test_firn_manifest_coverage.py src/tests/test_manifest_top_level.py -q`. Expected: RED:
  - the census names the eight unclassified `systempackages` refusals;
  - the coverage test says `system_packages` is read and not modelled;
  - the top-level test says `tasks.hosttools` reads a key MODULES does not declare, or that a key is driven by nothing.

  Record the red output for the PR.

- [ ] **Step 3: Register the section.**
  - Add `KERNEL_SECTIONS` and the `manifest.firn` property, then run `./simplon.sh build model` (expected: nothing else regenerated) and `./simplon.sh test generated`.
  - Census: a block `# --- adapters/systempackages.py: the system_packages: section (si#935) ---`, with one line on why each is diagnosis (spec 5's table), and eight entries, all `DIAGNOSIS`:
    - `("systempackages", "declared", "must be a mapping of package manager to package list")`
    - `("systempackages", "declared", "declares unknown key(s)")`
    - `("systempackages", "declared", "must be a list of package names")`
    - `("systempackages", "declared", "names '{package.name}' twice")`
    - `("systempackages", "_package", "is not a package name or name=version")`
    - `("systempackages", "_package", "contains whitespace, which would split it")`
    - `("systempackages", "_package", "starts with '-', which the package manager reads as an option")`
    - `("systempackages", "_package", "pins a version, and Homebrew has no name=version form")`

    If the census keys a substring differently (the f-string's source text), follow how the `gh` entries are keyed.
  - `test_manifest_top_level.py`:
    - `"tasks.hosttools": ("toolchains", "gh", "node", "system_packages")`.
    - A `DRIVERS` entry: `({"system_packages": {"apt": ["libpango-1.0-0"]}}, lambda: systempackages.declared(context.current().manifest_data(), "sample.yaml"))`.
    - A `SILENT_ON_ABSENCE` entry. Its reason: an absent section is the NORMAL case (spec 4.1, si#935): a product that needs no system package declares none, and `support install` and `build:image` say nothing. WHAT THAT COSTS: `system_packaegs:` is silent too and nothing is installed or passed. A Dockerfile using the documented `:?` guard then fails at its install line. A key mistyped INSIDE a correctly spelled section is refused.
  - `manifest.md`: a row `| \`system_packages:\` | \`support:install\`, \`build:image\` | ... |` after `support:`. It says:
    - the three keys and one list per package manager, run-time packages only;
    - `name=version` for apt and apk;
    - what `support install` does per platform, in the six outcomes' words;
    - the `SYSTEM_PACKAGES_<MANAGER>` build arguments;
    - silent when absent.
  - `phases.md`: a `system packages` bullet after brew, in the style of the `uv` and `node` bullet:
    - the route per platform;
    - PRESENT without sudo;
    - the root command line when there is no sudo;
    - "could not ask" is red and installs nothing.

    Add `system packages` to the container-route bullet's list.
  - `rules.md`: the counts the census test now reports (expected +8 diagnosis on 373/428; take the test's numbers, not these).

- [ ] **Step 4: Run the tests, the e2e files and the gates**

  Run:
  - `deploy/orchestrator/.venv/bin/python -m pytest src/tests/test_tasks_hosttools.py src/tests/test_refusal_census.py src/tests/test_firn_manifest_coverage.py src/tests/test_manifest_top_level.py src/tests/test_systempackages_section.py src/tests/test_systempackages_gate.py -q`
  - `deploy/orchestrator/.venv/bin/python -m pytest src/tests/*e2e*.py -q`
  - `./simplon.sh test generated`
  - `./simplon.sh test typecheck-python`

  Expected: all pass. The new e2e test went red before the `manifest.firn` property existed: check by running it once with the property removed.

- [ ] **Step 5: Commit** (`feat(si#935): support install meets system_packages`), with the regenerated files.

### Task 4: `build:image` hands the list to the Dockerfile

**Files:**
- Modify: `src/simplon/tasks/image.py`:
  - `Image`, :137-162;
  - `declared`, :298-321;
  - `build_arguments`, :577-586;
  - the `provenance(root)` calls in `release` (:1070), the archive release (:1895) and `_build_platforms` (:1956). `bake_definition` (:1319-1342) receives `derived` from `_build_platforms`, so it changes by that.
- Modify: `src/tests/test_manifest_top_level.py` (`"tasks.image": ("artifacts", "system_packages")`)
- Modify: `src/site/content/how/manifest.md` (the image block, :695-710: the arguments and the `ARG` + `:?` idiom)
- Test: `src/tests/test_tasks_image.py`, Create: `src/tests/test_system_packages_image_e2e.py`

**Interfaces:**
- Consumes: `systempackages.declared`, `systempackages.build_arguments` (Task 1).
- Produces, in `image.py`:
  - `Image.system_packages: dict[str, str] = field(default_factory=dict)`, the derived `SYSTEM_PACKAGES_<MANAGER>` arguments. Set only by `declared(data, ...)` (`dataclasses.replace` on `declared_image`'s result). An image built as a context of another (`declared_image` via `_contexts`) carries none of its own. The bake target gets them from the top image's `derived`.
  - `derived_arguments(cfg: Image, root: Path) -> dict[str, str]`: `{**provenance(root), **cfg.system_packages}`. The one derivation; every former `provenance(root)` call in `image.py` calls this instead.
  - `build_arguments(cfg, root)` stays `{**derived_arguments(cfg, root), **cfg.build_args}`.
  - `imagefile.py:277,379` and `walk.py:353` derive only a VERSION for a tag and build nothing; they stay as they are.

- [ ] **Step 1: Write the failing tests** in `test_tasks_image.py` (`_images(...)` helper, `_no_provenance` fixture)

  ```python
  def test_declared_system_packages_become_one_build_argument_per_manager():
      data = {**_images(app=APP), "system_packages": {"apt": ["libpango-1.0-0", "fonts-liberation"], "brew": ["pango"]}}
      assert image.declared(data, "app").system_packages == {
          "SYSTEM_PACKAGES_APT": "libpango-1.0-0 fonts-liberation", "SYSTEM_PACKAGES_BREW": "pango"}
  def test_a_manager_not_declared_gets_no_build_argument(_no_provenance): ...
      # apt only, apk: [] -> build_arguments has SYSTEM_PACKAGES_APT and no SYSTEM_PACKAGES_APK / _BREW key
  def test_a_declared_build_arg_of_the_same_name_wins(_no_provenance): ...
      # build_args {SYSTEM_PACKAGES_APT: "fonts-liberation"} -> build_arguments(...)["SYSTEM_PACKAGES_APT"] == "fonts-liberation"
  def test_the_build_line_passes_the_system_packages(cli, _no_provenance, ...): ...
      # a single-platform build: argv carries "--build-arg", "SYSTEM_PACKAGES_APT=libpango-1.0-0 fonts-liberation" (one element)
  def test_the_bake_file_carries_the_system_packages(_no_provenance): ...
      # bake_definition(cfg, ..., derived=image.derived_arguments(cfg, root), ...): every target's args has SYSTEM_PACKAGES_APT
  def test_no_section_derives_exactly_what_it_derived_before(monkeypatch): ...
      # provenance -> {"VERSION": "v1", "REVISION": "abc"}; no section -> derived_arguments == that dict
  def test_a_broken_system_packages_section_refuses_the_image_naming_it(): ...
      # system_packages: "libpango" -> ValueError naming 'system_packages:'
  def test_every_derivation_in_image_goes_through_derived_arguments(): ...
      # ast over src/simplon/tasks/image.py: every Call to `provenance` sits inside FunctionDef `derived_arguments`
  ```

  Run `pytest src/tests/test_tasks_image.py -q`. Expected: FAIL (`Image` has no `system_packages`).

- [ ] **Step 2: Implement.** Add the field, read the section in `declared`, add `derived_arguments`, and replace the four `provenance(root)` calls. Update the module head's VERSION/REVISION paragraph (:39-47) to name the third derived pair and spec 3.3's measurement: an argument the Dockerfile does not declare arrives empty, rc 0. Run the unit tests. Expected: PASS.

- [ ] **Step 3: Write the e2e test** `src/tests/test_system_packages_image_e2e.py` (docker; `pytestmark` skip when `docker_is_usable()` is false).

  The product sits under `tmp_path`, registered with `monkeypatch.setattr(context, "_current", ProductContext(...))`. It is not a git checkout, so `tag: e2e` is declared.

  The Dockerfile:

  ```dockerfile
  FROM alpine:3.22@sha256:2e0b81d60597f449baa56dc25d355367869d2dca4cd57e866f1e2b52af3eb55f
  ARG SYSTEM_PACKAGES_APK
  RUN echo "${SYSTEM_PACKAGES_APK:?declared in system_packages.apk}" > /packages
  ```

  The manifest declares image `probe` with registry `localhost/si935e2e-<run id>`, repository `probe`, dockerfile `Dockerfile`, context `.` and tag `e2e`. Each test removes its image in `finally`. No network install: the guard is under test here, the real apt install is Task 5's.

  ```python
  def test_the_declared_list_reaches_the_dockerfile(...): ...
      # apk: [graphviz, font-liberation=2.1.5-r1] -> image.build(name="probe") == 0;
      # `docker run --rm <ref> cat /packages` == "graphviz font-liberation=2.1.5-r1"
  def test_without_the_section_the_guard_turns_the_build_red(..., capfd): ...
      # no section -> rc != 0 and "declared in system_packages.apk" in the captured output
  def test_a_declared_build_arg_wins_in_the_built_image(...): ...
      # build_args {SYSTEM_PACKAGES_APK: graphviz} -> /packages == "graphviz"
  ```

  Run it. Expected: PASS. Then check it can go red: change `derived_arguments` to drop `cfg.system_packages`, see the first test go red with the guard's sentence, and restore it.

- [ ] **Step 4: Docs.** In the image block of `manifest.md`, after the VERSION/REVISION paragraph, add:
  - the `SYSTEM_PACKAGES_<MANAGER>` arguments, derived from `system_packages:`, with a declared `build_args:` entry winning and an undeclared manager getting no argument;
  - spec 4.3's Dockerfile example with the `:?` guard, and why: measured, an undeclared `ARG` arrives empty and `apt-get install -y` with no package exits 0;
  - that a builder other than `build:image` (a compose `build:`, a product's own `docker build`) gets no argument and fails at the guard (spec 4.4).

  Add `system_packages` to the `tasks.image` MODULES entry.

- [ ] **Step 5: Full suite and gates.**

  Run:
  - `deploy/orchestrator/.venv/bin/python -m pytest src/tests -q` (serial, about 12 min, e2e included)
  - `./simplon.sh test generated`
  - `./simplon.sh test typecheck-python`

  Expected: green except the known root-bound `test_tasks_docs` failures and the known flake #914. Fix what the new section broke.

- [ ] **Step 6: Commit** (`feat(si#935): build:image passes SYSTEM_PACKAGES_<MANAGER>`).

### Task 5: acceptance (controller, not a subagent)

Runs against real systems and runs against staged failures are reported apart (spec 10). No image is pushed, and no other repository is changed. Everything happens in the scratchpad.

- [ ] **Step 1: The host, real apt (this machine: Debian 13.8, root, docker 29).**
  1. Copy the branch's tree to the scratchpad and add `system_packages: { apt: [libpango-1.0-0, libpangoft2-1.0-0, libharfbuzz-subset0, fonts-liberation] }` to the copy's `simplon.yaml`.
  2. Record `dpkg-query -W` for the four packages before. Measured 2026-12-02: `libpango-1.0-0` not installed.
  3. Run `DELIVERY_ROUTE=venv ./simplon.sh support install`.
     - Expected: `system packages installed (apt: <the missing ones>)`.
     - A second run: `system packages is present (4 apt packages)`, and no apt-get process in the run.
  4. The other gates' lines are not this ticket's verdict; quote them only if they fail.
  5. After the measurement, remove the packages this run installed (`apt-get remove` exactly the ones step 2 found absent), so the host is as it was. Say so in the report.

- [ ] **Step 2: The host, a typo.** Add `libpango-1.0-00` to the copy's list and run `support install`. Expected:
  - apt's own `E: Unable to locate package libpango-1.0-00` on the terminal (uncaptured);
  - the gate line `system packages: install failed: \`apt-get install -y libpango-1.0-00\`: apt-get exited 100`;
  - rc 1.

- [ ] **Step 3: No root, no sudo (real apt, in a container).** Use `python:3.12-slim-trixie` (Debian 13, no sudo, no pango), with the branch's tree mounted read-only:
  1. Install the kernel's requirements as root.
  2. As a non-root user, drive the gate through `systempackages.ensure(systempackages.declared(<the scratch manifest's document>))` and `hostinstall.report`. This is not the launcher, and the report says so.

  Expected:
  - `system packages: no way to install it here: ... as root, run: apt-get update && apt-get install -y libpango-1.0-0 libpangoft2-1.0-0 libharfbuzz-subset0 fonts-liberation`, rc 1.
  - The same as root in the same container: INSTALLED, then PRESENT.

- [ ] **Step 4: Staged, reported separately.** In the same container, as root, put a `dpkg-query` first on PATH that:
  - (a) sleeps past `PROBE_TIMEOUT_S`;
  - (b) exits 2.

  Expected: each gives `system packages: install failed: could not ask dpkg-query: ...`. `dpkg -l` afterwards shows pango still absent, and no apt-get ran.

- [ ] **Step 5: `build:image` for real.** In the scratch copy, declare an image artifact `si935` (registry `localhost/si935`, a Dockerfile `FROM debian:trixie-slim@<current digest>` with spec 4.3's `ARG` and guarded `apt-get install --no-install-recommends -y ${SYSTEM_PACKAGES_APT:?declared in system_packages.apt}` line) and a command `task: build:image` producing it. Run it through the launcher. Expected:
  - The build is green.
  - `docker run --rm <ref> dpkg-query -W libpango-1.0-0` says `installed`.
  - Without the section, the build is red at the guard with `SYSTEM_PACKAGES_APT: declared in system_packages.apt`.
  - With `build_args: { SYSTEM_PACKAGES_APT: fonts-liberation }`, the image has fonts-liberation and no pango.
  - Remove the images afterwards.

- [ ] **Step 6: Open, not done.** The PR lists these items from spec 10 as open, each with who measures it:
  - the Mac (brew probe and install, spec 8);
  - biz-cockpit's branch (its manifest, its backend Dockerfile, its smoke test);
  - biz-cockpit's Proxmox LXC (`deploy dev` without "cannot load library");
  - `deploy/provision/ci/Dockerfile` (si#672).

  Record the measurements of steps 1-5 in the PR body.
