# si#936 Directory Template Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `simplon init` scaffolds the `src/<technology>/<project>` template, existing products declare their deviations path by path in `layout:`, and a read-only `support:layout` report shows conformant / declared / undeclared.

**Architecture:** `simplon.manifest.layout` grows four keys and stays the one reader of the section. Three kernel defaults switch only behind `layout: { template: 1 }`; without it every product runs byte-for-byte what it ran before. A pure `survey()` function computes the report; `support:layout` prints it and always exits 0 on a readable manifest.

**Tech Stack:** Python 3.14, pytest (AAA, docstring per test), firn catalogue model (`src/firn/model/simplon/catalogue/tasks.firn`, generated `catalogue.yaml`).

**Spec:** netctl `docs/superpowers/specs/2026-12-02-directory-template-design.md` (copy it next to this plan as `docs/superpowers/specs/2026-12-02-si936-directory-template-design.md` in Task 1). Ticket si#936, requested by netctl#2174.

## Global Constraints

- Nothing refuses a TREE. A refusal is allowed only for a malformed `layout:` VALUE (same class as today's "does not take").
- A manifest WITHOUT `template: 1` must produce byte-identical paths everywhere (reports, venvs, docs, outputs, init with `--launchers-only`).
- `template` accepts only the integer `1`.
- Map keys of `projects` / `project_tests` / `outputs` have the form `<technology>/<project>`, `<technology>` in `("cpp", "dotnet", "java", "python", "site")` (the language kinds of `outputs.KINDS` plus `site`); values go through `validate_relative_dir` semantics (relative, no `..`, not empty).
- Every new load-time `raise ValueError` is classified in `src/tests/test_refusal_census.py` with a justifying comment.
- `catalogue.yaml` is generated: edit `tasks.firn`, run `./simplon.sh build model`; regenerate `deploy/completions/simplon.bash` with `./simplon.sh support completion`.
- Release notes: add `## 0.53.0` (prepared, untagged) to `src/site/content/when/releases.md`, starting with "**What a product has to do:**" and naming si#936.
- Tests live in `src/tests/`. Run all through the launcher: `./simplon.sh test suite`. For a fast single-file loop after one full run: `build/venvs/unit/*/bin/python -m pytest src/tests/<file> -q` (the venv dir name is `--`-joined from the suite path; `ls build/venvs/unit`).
- English in code and docs, Swiss spelling, no em/en dashes in prose.

## Review Focus

1. A product with `template: 1` but a suite still under its own dir: the venv moves to `build/venvs/suites/<suite path --joined>`, while `requirements.txt` is still read from the suite dir. Test in Task 3.
2. `projects` value naming a PARENT dir (cleon: `java/cleon: src`) must classify every child of `src/` under it as declared, not undeclared. Test in Task 6.
3. `init --launchers-only` on an existing product without the marker must not move the orchestrator default to `src/python/orchestrator`. Test in Task 7.
4. A product with no `src/` and no `tests/` (asbundle) yields an empty report and exit 0. Test in Task 6.
5. `template: 1` written as the string `"1"` or as `true` is refused with a message naming the only accepted value. Test in Task 1.

---

### Task 1: `layout:` vocabulary

**Files:**
- Modify: `src/simplon/manifest/layout.py` (`LAYOUT_KEYS` :56, `Layout` :65, `declared` :122, module docstring "WHY ONLY TWO KEYS" :26-30 rewritten to name the readers)
- Modify: `src/tests/test_layout.py`, `src/tests/test_refusal_census.py` (:625-680 block)
- Modify: `src/site/content/how/manifest.md` (:545, :571-574, :1953-1995), `src/site/content/with-what/rules.md` (:276)
- Create: `docs/superpowers/specs/2026-12-02-si936-directory-template-design.md` (copy of the netctl spec)

**Interfaces:**
- Produces:
  - `LAYOUT_KEYS = ("build_root", "tests", "template", "projects", "project_tests", "outputs")`
  - `LANGUAGES = ("cpp", "dotnet", "java", "python")`; `TECHNOLOGIES = LANGUAGES + ("site",)` (a hugo site is a project owned by hugo; `site` is already an outputs kind). Map keys use `TECHNOLOGIES`.
  - `Layout` gains fields `template: int = 0`, `projects: Mapping[str, str] = {}` (use `types.MappingProxyType({})` default), `project_tests`, `outputs` (same type). Property `templated: bool` (`template == 1`).
  - `Layout.reports` is NOT changed here: it cannot see `output:` (outputs.py imports layout, so the reverse import would cycle). Task 2 decides the templated reports path in `testrun.declared`, the one place that holds the whole document.

- [ ] **Step 1: Write failing tests** in `test_layout.py`:
  - `test_the_template_marker_is_read_and_only_one_is_accepted`: `declared({"layout": {"template": 1}}).templated is True`; parametrize `"1"`, `True`, `2`, `0` -> `ValueError` containing `"template: 1"`.
  - `test_a_project_map_is_read_key_by_key`: `{"projects": {"java/netctl": "src/netctl/src/java"}}` -> `declared(...).projects == {"java/netctl": "src/netctl/src/java"}`; same shape for `project_tests` and `outputs` (parametrize over the three keys).
  - `test_a_project_key_must_name_a_language_and_a_project`: parametrize `"netctl"`, `"docs/netctl"`, `"java/"`, `"java/a/b"` -> `ValueError` containing `"<technology>/<project>"`.
  - `test_a_project_path_that_leaves_the_root_is_refused`: value `"../x"` -> `ValueError` containing `"plain relative path"`.
  - `test_the_marker_alone_changes_nothing_layout_answers`: with `template: 1`, `reports == "tests/reports"`, `acceptance == "tests/acceptance"`, `workdir("/w") == "/w"` (the defaults move in Tasks 2 to 4, where the whole document is read).
  - Extend `test_a_product_that_declares_no_layout_runs_exactly_what_it_ran_before` to assert `templated is False` and the three maps empty.
- [ ] **Step 2: Run, expect FAIL** (`unknown key template` refusal).
- [ ] **Step 3: Implement** in `layout.py`: a `_project_map(value, key, where) -> Mapping[str, str]` helper reusing `_relative` for values; `template` check refuses anything that is not `int` exactly `1` (reject `bool`, since `True == 1`).
- [ ] **Step 4: Run test_layout.py, expect PASS; run test_refusal_census.py, expect FAIL** naming the new raises.
- [ ] **Step 5: Classify** each new raise in the census as EXPRESSION with a comment (a value that cannot be read, not a tree that is refused). Run census, expect PASS.
- [ ] **Step 6: Docs**: manifest.md section `### layout:` gets the four keys with one YAML example each and the sentence "nothing here refuses a tree"; rules.md row updated.
- [ ] **Step 7: Full gate** `./simplon.sh test suite` -> green. Commit `feat(si#936): layout declares the template marker and project maps`.

### Task 2: reports default behind the marker

**Files:**
- Modify: `src/simplon/tasks/testrun.py` (:155 `REPORTS`, :446)
- Test: `src/tests/test_tasks_testrun.py` (next to :192), `src/tests/test_cipipeline.py` (next to :799)

**Interfaces:**
- Consumes: `Layout.templated`, `Layout.reports` (Task 1); `outputs.declared(data, source) -> str`.
- Produces: `testrun.declared(data).reports` == `f"{outputs.declared(data)}/reports"` when templated and no explicit `suites.reports`; otherwise unchanged. `REPORTS` constant stays `"tests/reports"` (legacy default, still read by `test_init_gitignore.py`).

- [ ] **Step 1: Failing tests**: `test_a_templated_product_reports_under_its_output_root` (`{"layout": {"template": 1}, "output": "out"}` -> `reports == "out/reports"`); `test_an_explicit_reports_key_wins_over_the_template` (`suites.reports: x` + marker -> `"x"`); `test_cipipeline`: templated manifest -> `report_upload` path `build/reports/*.html`.
- [ ] **Step 2: Run, expect FAIL.**
- [ ] **Step 3: Implement** at testrun.py:446: when no explicit key and `layout.declared(...).templated`, use `posixpath.join(outputs.declared(data, source), "reports")`.
- [ ] **Step 4: Run both files, expect PASS**; full gate green; commit `feat(si#936): a templated product reports under its output root`.

### Task 3: suite venvs behind the marker

**Files:**
- Modify: `src/simplon/adapters/pyvenv.py` (`venv_python_pip` :151), `src/simplon/tasks/testrun.py` (:1007-1008)
- Test: `src/tests/test_pyvenv.py` (next to :106), `src/tests/test_tasks_testrun.py` (next to :65)

**Interfaces:**
- Produces: `venv_python_pip(directory: str | Path, venv: Path | None = None) -> tuple[str, str]`; `venv` defaults to `directory / ".venv"`; `requirements.txt` is always read from `directory`.
- testrun passes `venv=outputs.root() / "venvs" / "suites" / "--".join(Path(gate.suite).parts)` when templated, else nothing.

- [ ] **Step 1: Failing tests**: `test_the_venv_can_live_apart_from_its_requirements` (pyvenv, tmp_path, mocks as in :106); `test_a_templated_gate_builds_its_venv_under_the_output_root` (testrun, asserts the `venv=` argument equals `<root>/build/venvs/suites/tests--system--python` for `suite: tests/system/python`); and the untemplated twin asserting `venv` is not passed.
- [ ] **Step 2: Run, expect FAIL.** **Step 3: Implement.** **Step 4: PASS**, full gate, commit `feat(si#936): a templated suite builds its venv under build/`.

### Task 4: docs output behind the marker

**Files:**
- Modify: `src/simplon/tasks/docs.py` (`OUTPUT_DIR` :68, `WRITTEN_PATHS` :78, `render` :187-219)
- Test: `src/tests/test_tasks_docs.py` (next to :39)

**Interfaces:**
- Produces: `docs.output_dir(data: Mapping[str, object]) -> Path`: `outputs.declared(data)/docs` when templated, else `OUTPUT_DIR`. `render` uses it for the check, both log lines and the empty-tree message.
- The output path is the PRODUCT's `outputPath` in `docToolchainConfig.groovy`; the kernel only checks it. When templated and no HTML appears under `output_dir`, the `log.die` message must additionally say: `set outputPath = '<output_dir>' in docToolchainConfig.groovy`.

- [ ] **Step 1: Failing tests**: `test_a_templated_product_renders_docs_under_output_docs` (`output_dir({"layout": {"template": 1}}) == Path("build/docs")`); `test_an_empty_templated_render_names_the_config_key` (mock `run` rc 0, no html -> die message contains `outputPath`); untemplated twin returns `Path("build/docToolchain")`.
- [ ] **Step 2: FAIL. Step 3: Implement. Step 4: PASS**, full gate, commit `feat(si#936): a templated product renders docs under build/docs`.

### Task 5: per-project build output

**Files:**
- Modify: `src/simplon/manifest/outputs.py` (`for_kind` :96)
- Test: `src/tests/test_outputs.py` (next to :72)

**Interfaces:**
- Consumes: `layout.declared(...).outputs`.
- Produces: `for_kind(kind: str, project: str | None = None) -> Path`. With `project`, `kind` must be in `layout.TECHNOLOGIES`; result is the declared `outputs["<kind>/<project>"]` (relative to product root) if present, else `root() / kind / project`. Without `project`, unchanged.

- [ ] **Step 1: Failing tests**: `test_a_project_output_sits_under_its_kind` (`for_kind("java", "netctl") == tmp_path/"build"/"java"/"netctl"`); `test_a_declared_project_output_wins` (`outputs: {"java/netctl": "src/netctl/build"}` -> `tmp_path/"src/netctl/build"`); `test_a_project_under_a_non_language_kind_is_refused` (`for_kind("docs", "x")` -> `ValueError`).
- [ ] **Step 2: FAIL. Step 3: Implement. Step 4: PASS**, full gate, commit `feat(si#936): outputs resolve a project under its kind`.

### Task 6: `support:layout` report

**Files:**
- Create: `src/simplon/tasks/layoutreport.py`, `src/tests/test_layoutreport.py`
- Modify: `src/firn/model/simplon/catalogue/tasks.firn` (new `CatalogueTask` next to `support_environments` ~:484), regenerated `src/simplon/catalogue.yaml`, `deploy/completions/simplon.bash`; `simplon.yaml` `support: commands:` (:526) gets `layout: { task: "support:layout" }`; tests that count/list catalogue tasks (`test_refusal_census.py:3122`, `test_coordinate_placement.py`, `test_catalogue*.py`, `test_typer_contract.py`) as they fail.

**Interfaces:**
- Consumes: `layout.declared`, `layout.TECHNOLOGIES`, `outputs.declared`.
- Produces:
  - `class Finding(NamedTuple): path: str; state: Literal["conformant", "declared", "undeclared"]; detail: str`
  - `survey(root: Path, lay: layout.Layout, output: str) -> list[Finding]` (pure apart from listing dirs; sorted by path)
  - `report() -> int` (catalogue body `simplon.tasks.layoutreport:report`, `unattended = true`, help "Show where this product's tree follows the directory template and where it declares otherwise."). Prints one line per finding plus a summary `N conformant, N declared, N undeclared`; exit 0 always on a readable manifest (it is a REPORT).
- Rules `survey` applies, in this order:
  1. Every `projects` / `project_tests` / `outputs` entry -> `declared` (path = the declared value; detail = the template path it stands for). A declared path that does not exist -> `undeclared` with detail `declared but missing`.
  2. Each child `src/<x>`: if `src/<x>` is inside (or equal to) a declared `projects` value -> skip; if `x` in `TECHNOLOGIES`, each `src/<x>/<p>` -> `conformant`; else `undeclared` (detail `not src/<technology>/<project>`).
  3. Top-level `<lay.tests>/`: children other than `acceptance`, `system`, `reports` (only when not templated) -> `undeclared`. `lay.tests != "tests"` -> `declared`.
  4. `docs/`, `deploy/`, `lib/`, root files: never inspected.
  5. Only directories are inspected; hidden names, `__pycache__` and `*.egg-info` are skipped everywhere.
  6. Rule 2's conformant check uses `layout.TECHNOLOGIES` (so `src/site/<p>` is conformant).

- [ ] **Step 1: Failing tests** (tmp_path trees): `test_a_conformant_tree_reports_only_conformant`; `test_netctl_today_declared_has_no_undeclared` (tree `src/netctl/src/java/domain`, `src/sidecar/src/python`, `test/system`; layout declaring `tests: test`, both projects -> 0 undeclared); `test_an_undeclared_component_dir_is_reported`; `test_a_parent_projects_value_covers_all_children` (Review Focus 2); `test_a_tree_without_src_or_tests_reports_nothing` (Review Focus 4); `test_a_declared_path_that_is_missing_is_reported`; `test_report_exits_zero_even_with_undeclared` (through `report()` with a context fixture as other task tests do).
- [ ] **Step 2: FAIL. Step 3: Implement `survey` and `report`.** **Step 4: PASS.**
- [ ] **Step 5: Register**: tasks.firn block, `./simplon.sh build model`, place in `simplon.yaml`, `./simplon.sh support completion`; run `./simplon.sh support layout` on simplon itself and keep the output for Task 8.
- [ ] **Step 6: Full gate** (`./simplon.sh test all` covers `test generated`), fix counting tests, commit `feat(si#936): support layout reports the tree against the template`.

### Task 7: `simplon init` scaffolds the template

**Files:**
- Modify: `src/simplon/cli/bootstrap.py` (`DEFAULT_ORCH_DIR` :108, `_MANIFEST` :384 layout block :413-431 and the text at :399, `_TESTS_README` :938-960, `_templates` :963, `render` :981, `main` :1300)
- Test: `src/tests/test_bootstrap.py` (`_EXPECTED_FILES`), `src/tests/test_init_orch_dir.py`, `src/tests/test_init_launchers_only.py`, `src/tests/test_getting_started_scaffold.py` as affected

**Interfaces:**
- Produces: `TEMPLATE_ORCH_DIR = "src/python/orchestrator"`. A fresh `init` (not `--launchers-only`) without `--orch-dir` uses it; `--launchers-only` keeps resolving `DEFAULT_ORCH_DIR` as today. `DEFAULT_ORCH_DIR` is unchanged.
- The scaffolded manifest contains an active `layout:\n  template: 1` block (the commented `build_root`/`tests` lines stay as comments below it).
- New scaffolded files: `tests/acceptance/.gitkeep`, `tests/system/.gitkeep`, `src/README.md` (three lines: the template shape, a pointer to `support layout`).
- `_TESTS_README` names `tests/acceptance` and `tests/system`, and says reports go to `build/reports`.

- [ ] **Step 1: Failing tests**: `test_a_fresh_init_declares_the_template` (`"template: 1"` in `manifest_yaml("p")` and `layout.declared(yaml.safe_load(...)).templated`); `test_a_fresh_init_places_the_orchestrator_under_src_python`; `test_launchers_only_keeps_the_old_orchestrator_default` (Review Focus 3); update `_EXPECTED_FILES` for the new files; the existing `manifest.load(bootstrap.manifest_yaml(name), catalogue=...)` test must stay green.
- [ ] **Step 2: FAIL. Step 3: Implement. Step 4: PASS.**
- [ ] **Step 5: Smoke**: `python -m simplon.cli.bootstrap demo --dir <scratch>/demo` (or the documented entry), then in it `./demo.sh support layout` -> 0 undeclared.
- [ ] **Step 6: Full gate**, commit `feat(si#936): init scaffolds the directory template`.

### Task 8: simplon declares itself, release notes

**Files:**
- Modify: `simplon.yaml` (new `layout:` section), `src/site/content/when/releases.md`, `src/site/content/how/what-init-wrote.md` (:150), `src/site/content/with-what/test-levels.md` (:25, :169)

- [ ] **Step 1**: From the Task 6 output, declare simplon's own shape: `projects: { python/simplon: src/simplon, python/firn: src/firn }` and `site/simplon: src/site` (hugo-owned; adjust to what the report lists), `project_tests: { python/simplon: src/tests }`. No `template: 1` for simplon in this ticket (its reports/venvs stay where its CI uploads them).
- [ ] **Step 2**: `./simplon.sh support layout` -> 0 undeclared.
- [ ] **Step 3**: Release notes `## 0.53.0`: "**What a product has to do:** nothing. A product that wants the template sets `layout: { template: 1 }` and declares its deviations; `support layout` shows them." plus one paragraph per change, naming si#936. Docs pages updated for the init output.
- [ ] **Step 4**: `./simplon.sh test all` green. Commit `docs(si#936): simplon declares its tree, release notes for 0.53.0`.

## Parallelism

Task 1 first (everything consumes it). Then three parallel lanes in separate worktrees, disjoint files:
- lane A: Task 2 then Task 3 (both touch `testrun.py` and `test_tasks_testrun.py`, so one worker, in order);
- lane B: Task 4, then Task 5, then Task 6 (6 consumes 5; 6 also touches `test_refusal_census.py`, which no other lane does after Task 1);
- lane C: Task 7.
Merge the lanes onto the feature branch, then Task 8 last (it needs the report from Task 6 and touches the release notes all lanes would otherwise contend for).
